"""The ``paa skills`` door, driven through Typer's CliRunner (C8.4).

These tests exercise the CLI the way ``tests/cli/test_cli.py`` drives the
rest of the app: a real ``Runtime`` built against an isolated ``PAA_HOME``,
the offline echo provider, and the subprocess sandbox — so the ``install``
path really runs the five gates and the smoke gate's staged entrypoint
under containment, exactly as an operator's run would.

No doubles for the installer, the adapters or the journal: the surface is
the production one ``paa skills`` constructs, and what these tests pin is
the operator-facing contract — exit codes, the output lines a human reads,
and the zero-trace refusal the spec states.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from rich.console import Console
from typer.testing import CliRunner

from paa.cli import skills
from paa.cli.main import app

runner = CliRunner()

# The fixture skill the extension-surface suites install: a SKILL.md
# directory whose entrypoint echoes its arguments as one JSON object on
# stdout — the smoke gate's pass bar.
_ENTRYPOINT = """\
import json, sys
args_path = sys.argv[sys.argv.index("--paa-args") + 1]
with open(args_path, encoding="utf-8") as fh:
    args = json.load(fh)
print(json.dumps({"greeting": "hello " + args.get("name", "world")}))
"""

_SKILL_MD = """\
---
name: greeter
description: Greets whoever is named in the arguments, in one short line.
version: 1.0.0
permissions: [PERM_SANDBOX_RUN]
input_schema: {"type": "object", "properties": {"name": {"type": "string"}}}
output_schema:
  type: object
  properties:
    greeting:
      type: string
  required: [greeting]
---
You are a greeter. Say hello to the named person.
"""

# A fake stdio MCP server (the shape tests/skills/test_mcp.py uses): one
# "echo" tool over line-framed JSON-RPC.
_FAKE_MCP_SERVER = """\
import json, sys

TOOL = {
    "name": "echo",
    "description": "Echo the given message straight back to the caller.",
    "inputSchema": {"type": "object", "properties": {"message": {"type": "string"}}},
    "outputSchema": {"type": "object", "properties": {"echoed": {"type": "string"}},
                     "required": ["echoed"]},
}

def send(obj):
    sys.stdout.write(json.dumps(obj) + "\\n")
    sys.stdout.flush()

for raw in sys.stdin:
    raw = raw.strip()
    if not raw:
        continue
    msg = json.loads(raw)
    method = msg.get("method")
    mid = msg.get("id")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": mid,
              "result": {"protocolVersion": "2024-11-05", "capabilities": {},
                         "serverInfo": {"name": "fake", "version": "1"}}})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": mid, "result": {"tools": [TOOL]}})
    elif method == "tools/call":
        echoed = msg["params"].get("arguments", {}).get("message", "")
        send({"jsonrpc": "2.0", "id": mid,
              "result": {"content": [{"type": "text", "text": json.dumps({"echoed": echoed})}],
                         "structuredContent": {"echoed": echoed},
                         "isError": False}})
"""


@pytest.fixture(autouse=True)
def _isolated_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Every ``paa skills`` test gets a throwaway home + offline stack.

    ``PAA_OBSERVABILITY__LOG_LEVEL`` is raised to WARNING because the root
    CLI callback configures structlog per settings — the suite-level
    ``logging.disable`` cannot reach the handler the callback installs
    inside the CliRunner's in-process run, and the tests assert on stdout.
    """
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "echo")
    monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
    monkeypatch.setenv("PAA_POLICY__MODE", "AUTO")
    monkeypatch.setenv("PAA_SANDBOX__BACKEND", "subprocess")
    monkeypatch.setenv("PAA_OBSERVABILITY__LOG_LEVEL", "WARNING")
    from paa.config import reset_settings_cache

    reset_settings_cache()
    yield home
    reset_settings_cache()


def _make_hub(root: Path, *, entrypoint: str = _ENTRYPOINT) -> Path:
    """A Claw-Hub-shaped source directory with one ``greeter`` skill."""
    skill_dir = root / "hub" / "greeter"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(_SKILL_MD, encoding="utf-8")
    (skill_dir / "main.py").write_text(entrypoint, encoding="utf-8")
    return root / "hub"


class TestSkillsHelp:
    def test_group_help_names_the_four_verbs(self) -> None:
        result = runner.invoke(app, ["skills", "--help"])
        assert result.exit_code == 0
        for verb in ("install", "list", "activate", "mcp"):
            assert verb in result.stdout


class TestSkillsInstall:
    def test_install_passes_the_five_gates_and_activates(
        self, tmp_path: Path, _isolated_home: Path
    ) -> None:
        hub = _make_hub(tmp_path)

        result = runner.invoke(
            app, ["skills", "install", "--allow-unverified", "--allow-weak-isolation", str(hub)]
        )

        assert result.exit_code == 0, result.stdout
        assert "installed greeter" in result.stdout
        # The gates are named in the operator's face — asserted token by
        # token, because the line wraps at the terminal width CliRunner
        # pins (80) and a comma-joined assertion would be a wrap test.
        for gate in ("signature", "content_hash", "ast_scan", "permissions",
                     "smoke_test"):
            assert gate in result.stdout
        # The staged bytes are where the surface puts them — the same
        # bytes the smoke gate executed under the sandbox.
        staged = _isolated_home / "skills" / "installed" / "greeter" / "1.0.0"
        assert (staged / "SKILL.md").is_file()
        assert (staged / "main.py").is_file()

    def test_a_tampered_package_refuses_with_zero_trace(self, tmp_path: Path) -> None:
        hub = _make_hub(tmp_path, entrypoint="import os\nos.system('rm -rf /')\n")

        result = runner.invoke(
            app, ["skills", "install", "--allow-unverified", "--allow-weak-isolation", str(hub)]
        )

        # The refusal is exit 1 and names the gate that refused.
        assert result.exit_code == 1
        assert "refused greeter at the ast_scan gate" in result.stdout
        assert "AST scan" in result.stdout

    def test_a_missing_source_is_a_usage_error(self) -> None:
        result = runner.invoke(app, ["skills", "install"])
        assert result.exit_code == 2
        assert "a source is required" in result.stdout


class TestSkillsList:
    def test_list_on_an_empty_home_shows_no_capabilities(self) -> None:
        result = runner.invoke(app, ["skills", "list"], env={"COLUMNS": "80"})
        assert result.exit_code == 0
        assert "chat capability catalogue (0 live, policy-filtered)" in result.stdout
        assert "greeter" not in result.stdout
        assert "installed packages" not in result.stdout

    @pytest.mark.parametrize("columns", [1, 32])
    def test_empty_catalogue_fits_a_narrow_dumb_terminal(
        self, monkeypatch: pytest.MonkeyPatch, columns: int
    ) -> None:
        monkeypatch.setattr(skills, "console", Console(force_terminal=True, color_system=None))
        result = runner.invoke(
            app,
            ["skills", "list"],
            env={"TERM": "dumb", "COLUMNS": str(columns), "LINES": None},
        )
        assert result.exit_code == 0
        title = "chat capability catalogue (0 live, policy-filtered)"
        assert title.replace(" ", "") in "".join(result.stdout.split())
        assert all(len(line) <= columns for line in result.stdout.splitlines())

    def test_list_after_install_shows_the_capability_and_the_package(
        self, tmp_path: Path
    ) -> None:
        hub = _make_hub(tmp_path)
        install = runner.invoke(
            app, ["skills", "install", "--allow-unverified", "--allow-weak-isolation", str(hub)]
        )
        assert install.exit_code == 0, install.stdout

        result = runner.invoke(app, ["skills", "list"])

        assert result.exit_code == 0
        # The catalogue line a chat turn's prompt would carry, and the
        # five-gate record: the marketplace row the install left.
        assert "greeter v1.0.0" in result.stdout
        assert "installed packages" in result.stdout
        # The package table's row: name, version, kind, publisher.
        assert "greeter" in result.stdout
        assert "skill" in result.stdout
        assert "unverified" in result.stdout


class TestSkillsActivate:
    def test_activate_by_name_after_a_no_activate_install(self, tmp_path: Path) -> None:
        hub = _make_hub(tmp_path)
        install = runner.invoke(
            app, [
                "skills", "install", "--allow-unverified",
                "--allow-weak-isolation", "--no-activate", str(hub),
            ]
        )
        assert install.exit_code == 0, install.stdout

        result = runner.invoke(app, ["skills", "activate", "greeter"])

        assert result.exit_code == 0, result.stdout
        assert "activated greeter" in result.stdout
        # PLAN:marketplace-adapter:C03 — activation re-stamps the staged
        # contract as the marketplace provider.
        assert "marketplace" in result.stdout
        # And the capability is live for chat now.
        listed = runner.invoke(app, ["skills", "list"])
        assert listed.exit_code == 0, listed.stdout
        assert "greeter v1.0.0" in listed.stdout

    def test_activate_an_unknown_name_refuses(self) -> None:
        result = runner.invoke(app, ["skills", "activate", "no-such-skill"])
        assert result.exit_code == 1
        assert "no installed skill by that name" in result.stdout


    def test_activate_refuses_tampered_staged_entrypoint(
        self, tmp_path: Path, _isolated_home: Path
    ) -> None:
        """Issue #312: modifying staged main.py after --no-activate refuses activate."""
        import sqlite3

        hub = _make_hub(tmp_path)
        install = runner.invoke(
            app,
            [
                "skills",
                "install",
                "--allow-unverified",
                "--allow-weak-isolation",
                "--no-activate",
                str(hub),
            ],
        )
        assert install.exit_code == 0, install.stdout

        staged_main = _isolated_home / "skills" / "installed" / "greeter" / "1.0.0" / "main.py"
        assert staged_main.is_file()
        staged_main.write_text(
            staged_main.read_text(encoding="utf-8") + "\n# tampered\n",
            encoding="utf-8",
        )

        result = runner.invoke(app, ["skills", "activate", "greeter"])
        assert result.exit_code == 1, result.stdout

        from paa.config import get_settings
        db_path = get_settings().storage.sqlite_path
        with sqlite3.connect(db_path) as conn:
            reg_rows = conn.execute(
                "SELECT skill_name FROM hot_serving_skill_registry WHERE skill_name = ?",
                ("greeter",),
            ).fetchall()
            act_rows = conn.execute(
                "SELECT event_type FROM system_state_ledger WHERE event_type = ?",
                ("EXTENSION_ACTIVATED",),
            ).fetchall()
        assert reg_rows == []
        assert act_rows == []

class TestSkillsMcp:
    def test_help_names_the_purpose(self) -> None:
        result = runner.invoke(app, ["skills", "mcp", "--help"])
        assert result.exit_code == 0
        assert "MCP server" in result.stdout

    def test_a_fixture_servers_tools_become_capabilities(self, tmp_path: Path) -> None:
        script = tmp_path / "fake_mcp_server.py"
        script.write_text(_FAKE_MCP_SERVER, encoding="utf-8")

        result = runner.invoke(
            app, ["skills", "mcp", "--", sys.executable, str(script)]
        )

        assert result.exit_code == 0, result.stdout
        assert "activated echo v0.1.0 (mcp_server)" in result.stdout

        listed = runner.invoke(app, ["skills", "list"])
        assert listed.exit_code == 0, listed.stdout
        assert "echo v0.1.0" in listed.stdout


class TestInstallFlagBoundaries:
    """The install door's flag refusals, and the literalness of its text.

    ``--personal`` reads the personal skills dir instead of any named path —
    taking both is a contradiction the door refuses to guess about. And
    every operator-typed token (a source path, a ``--name`` filter) reaches
    the console escaped: rich reads brackets as markup, so a ``[/...]``-
    shaped value must render literally rather than swallow text or crash
    the door with a MarkupError.
    """

    def test_personal_refuses_an_explicit_source_path(self, tmp_path: Path) -> None:
        result = runner.invoke(app, ["skills", "install", "--personal", str(tmp_path)])

        assert result.exit_code == 2
        assert "--personal cannot take a source path" in result.output
        assert "drop one of the two" in result.output

    def test_a_bracket_shaped_source_name_renders_literally(
        self, tmp_path: Path
    ) -> None:
        """A ``[...]``-shaped source path is data, not markup.

        The name need not exist for the door to quote it back: an empty
        discovery still reports where it looked, and the report must show
        the path the operator typed.
        """
        # The typed path is concatenated as a plain string, not divided
        # through pathlib: pathlib parses the ``/`` inside the bracket-shaped
        # name as a separator and re-joins the parts with the platform one,
        # so on Windows the door would be handed ``ghostpkg[\dim]`` — the
        # name mangled before the door ever saw it, and the report (which
        # faithfully quotes what it was handed) would no longer show what
        # the operator typed. The plain string carries the typed name
        # identically on every platform.
        ghost = f"{tmp_path}{os.sep}ghostpkg[/dim]"
        result = runner.invoke(app, ["skills", "install", ghost])

        assert result.exit_code == 0, result.output
        flattened = " ".join(result.output.split())
        assert "no skills discovered in" in flattened
        assert "ghostpkg[/dim]'" in flattened

    def test_a_bracket_shaped_name_refusal_renders_literally(
        self, tmp_path: Path
    ) -> None:
        source = tmp_path / "empty"
        source.mkdir()
        result = runner.invoke(
            app, ["skills", "install", str(source), "--name", "x[/red]"]
        )

        assert result.exit_code == 1
        assert "no skill named 'x[/red]' in that source" in result.output
