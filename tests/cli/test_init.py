"""``paa init`` — the onboarding wizard (W9 C9.6; roadmap §1, the tested path).

The wizard's contract, pinned end to end. The writer half is tested pure
(against a file, no runtime); the walk half drives the real ``run_wizard``
core, which builds a real Runtime against an isolated ``PAA_HOME`` — the
same wiring every CLI test exercises:

* the checklist walks the doctor's own order (home directory, storage
  backend, sandbox backend probe, model provider, permission mode) and
  ends at the harness-and-repository probe — §6.1 step 3, PROBES-ONLY:
  it reports the supported harnesses and the repository and writes no
  key;
* the ``.env`` it writes teaches while it configures — every key carries its
  why as comments directly beside it, and the file parses for the layer that
  reads it (a real ``Settings`` resolves from it);
* idempotency: a second run reports every key as already set and writes
  nothing — the file is byte-identical, every key appears exactly once;
* the boundary: a pre-set key, in the environment or in ``.env``, is
  reported with its value and source and never rewritten;
* the echo default says the no-key truth out loud; the sandbox step states
  the degradation the doctor's own probe reports — never silent;
* the exit contract: 0 configured, 1 a step refused with the reason named.

The ``--interactive`` half (``typer.prompt``/``typer.confirm``) is
deliberately NOT the tested path: the design pins the non-interactive
default because it is the one CI can drive.
"""

from __future__ import annotations

import io
import re
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import TextIO

import pytest
from rich.console import Console
from typer.testing import CliRunner

from paa.cli.init_wizard import (
    _FILE_HEADER,
    SettingEntry,
    _apply_entry,
    append_setting,
    env_file_values,
    replace_setting,
    run_wizard,
)
from paa.cli.main import app
from paa.core.types import PermissionMode

runner = CliRunner()

#: The real ``shutil.which``, kept by the missing-git probe test so every
#: other lookup keeps answering for real.
_real_which = shutil.which

#: Every key the wizard owns, in checklist order. A "fresh machine" is one
#: where none of these is set anywhere — the first-run scenario the wizard
#: exists for.
_WIZARD_KEYS = (
    "PAA_HOME",
    "PAA_STORAGE__BACKEND_RELATIONAL",
    "PAA_SANDBOX__BACKEND",
    "PAA_MODELS__LOCAL_PROVIDER",
    "PAA_MODELS__ESCALATION_PROVIDER",
    "PAA_POLICY__MODE",
)

_ANSI = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")


def _plain(output: str) -> str:
    """Rendered console output as wrap-tolerant content.

    Rich wraps a long line at a word boundary and leaves the space at the
    break as a trailing space on the first line, so joining lines and then
    collapsing whitespace puts a wrapped phrase back together (``same
    truth`` must read ``same truth`` for a phrase assertion to find it).
    The assertions here are about content, not wrapping — the same lesson
    the pipeline-new tests learned.
    """
    stripped = _ANSI.sub("", output).replace("\r", "")
    return re.sub(r"\s+", " ", stripped)


def _console() -> tuple[Console, TextIO]:
    """A wide console writing into a buffer, so the walk's report is
    assertable without going through the process stdout."""
    buf = io.StringIO()
    return Console(file=buf, width=200), buf


def _fresh_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """A machine with nothing configured: every wizard key unset everywhere.

    ``HOME`` and ``USERPROFILE`` are pointed at a throwaway directory so the
    default-home resolution lands inside the test's ``tmp_path`` on every
    platform: ``Path.home()`` is ``Path("~").expanduser()`` and the
    platform expanduser's disagree about which variable is ``~`` —
    posixpath reads ``HOME`` while ntpath reads ``USERPROFILE`` (with
    ``HOMEDRIVE``+``HOMEPATH`` only as its fallback) and never consults
    ``HOME``. Pinning ``HOME`` alone therefore moved the home on POSIX but
    left a Windows run resolving the real profile — the wizard's default
    ``~/.paa`` landed on the runner's ``C:\\Users\\<user>\\.paa`` and the
    tests met it in the written ``.env``. Pinning both makes the answer
    identical everywhere (on POSIX ``USERPROFILE`` is inert; on Windows it
    is the authoritative one), the same belt-and-braces the suite already
    uses for home-sensitive isolation (``tests/coder/test_git_tools.py``
    pins the same variable family). The model keys stay unset because
    constructing the default providers performs no I/O
    (``models/__init__.py``): the probe runs on the honest defaults a real
    first-run machine has.
    """
    real_home = tmp_path / "realhome"
    monkeypatch.setenv("HOME", str(real_home))
    # The Windows half of the pin: ~ resolves from the profile, not HOME.
    monkeypatch.setenv("USERPROFILE", str(real_home))
    for key in _WIZARD_KEYS:
        monkeypatch.delenv(key, raising=False)
    return real_home


@pytest.fixture(autouse=True)
def _isolated_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Every wizard test gets a throwaway home and a throwaway cwd.

    The cwd is the thing the wizard writes: the ``.env`` it configures is
    read from the current working directory by both config layers, so the
    tests chdir into ``tmp_path`` and reset the dotenv cache on the way in
    and out — the cache is process-global, and without the reset a later
    test would read this one's file.
    """
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("COLUMNS", "200")
    from paa.config import reset_dotenv_cache, reset_settings_cache

    reset_settings_cache()
    reset_dotenv_cache()
    yield tmp_path
    reset_settings_cache()
    reset_dotenv_cache()


class TestTheEnvWriter:
    """The writer: writes only unset keys, each with its why beside it."""

    def test_writes_the_key_with_the_why_directly_beside_it(self, tmp_path: Path) -> None:
        target = tmp_path / ".env"
        outcome = append_setting(
            target, "PAA_HOME", "/tmp/elsewhere/.paa", ("line one", "line two")
        )
        assert outcome.written
        lines = target.read_text().splitlines()
        assert "PAA_HOME=/tmp/elsewhere/.paa" in lines
        # The why sits directly above its key — the file teaches while it
        # configures, and a comment elsewhere teaches nothing.
        at = lines.index("PAA_HOME=/tmp/elsewhere/.paa")
        assert lines[at - 1] == "# line two"
        assert lines[at - 2] == "# line one"

    def test_a_set_key_is_reported_not_rewritten(self, tmp_path: Path) -> None:
        target = tmp_path / ".env"
        append_setting(target, "PAA_HOME", "/a/.paa", ("why",))
        before = target.read_text()
        outcome = append_setting(target, "PAA_HOME", "/b/.paa", ("a different why",))
        assert not outcome.written
        assert outcome.value == "/a/.paa"  # the old value, named — never silent
        assert target.read_text() == before  # and the file is untouched

    def test_a_value_dotenv_would_misread_is_quoted_and_round_trips(
        self, tmp_path: Path
    ) -> None:
        target = tmp_path / ".env"
        spacy = "/opt/my paa state/.paa"
        append_setting(target, "PAA_HOME", spacy, ("why",))
        # The parse the config layer performs must read the value whole — an
        # unquoted space would truncate it into a misconfigured runtime.
        assert env_file_values(target)["PAA_HOME"] == spacy

    def test_a_new_file_carries_the_contract_header(self, tmp_path: Path) -> None:
        target = tmp_path / ".env"
        append_setting(target, "PAA_POLICY__MODE", "ASK", ("why",))
        text = target.read_text()
        assert text.startswith("# paa init wrote the unset keys below")
        assert "never changed" in text

    def test_an_existing_file_gains_a_block_without_a_leading_blank(
        self, tmp_path: Path
    ) -> None:
        target = tmp_path / ".env"
        target.write_text("# the operator's own file\nPAA_MCP_TOKEN=\n")
        append_setting(target, "PAA_POLICY__MODE", "ASK", ("why",))
        text = target.read_text()
        # Their block first, untouched; the wizard's block after it,
        # separated — never a leading blank line at the top of the file.
        assert text.startswith("# the operator's own file\n")
        assert "PAA_POLICY__MODE=ASK" in text
        assert "\n\n# why\n" in text


class TestReplaceSetting:
    """The interactive replace: located the way dotenv parses, reported honestly."""

    def test_matches_the_spellings_dotenv_parses(self, tmp_path: Path) -> None:
        """``export KEY = value`` and an indented line name the key to dotenv.

        The locator must find the key the same way the module's own
        ``env_file_values`` parses it. A canonical-spelling-only lookup fell
        through to the append path, was declined by its already-set check,
        and the caller reported a replace that never happened — the file
        kept the old value under a green "replaced" line.
        """
        target = tmp_path / ".env"
        target.write_text(
            "export PAA_POLICY__MODE = ASK\n  OTHER_INDENTED=1\n",
            encoding="utf-8",
        )

        outcome = replace_setting(target, "PAA_POLICY__MODE", "AUTO", ("why",))

        assert outcome.written is True
        assert outcome.key == "PAA_POLICY__MODE"
        assert env_file_values(target)["PAA_POLICY__MODE"] == "AUTO"

    def test_the_replaced_line_keeps_the_new_comment_block(
        self, tmp_path: Path
    ) -> None:
        target = tmp_path / ".env"
        target.write_text("# old why\nPAA_POLICY__MODE=ASK\n", encoding="utf-8")

        replace_setting(target, "PAA_POLICY__MODE", "AUTO", ("new why",))

        text = target.read_text(encoding="utf-8")
        assert "# new why" in text
        assert "# old why" not in text
        assert "PAA_POLICY__MODE=AUTO" in text

    def test_an_absent_key_reports_the_append_fallback(self, tmp_path: Path) -> None:
        """A key the caller believed present but is not falls back to append.

        The outcome says what actually happened, so a caller can never print
        "replaced" over a silent no-op.
        """
        target = tmp_path / ".env"
        target.write_text("# not the key\nOTHER=1\n", encoding="utf-8")

        outcome = replace_setting(target, "PAA_POLICY__MODE", "ASK", ("why",))

        assert outcome.written is True
        assert env_file_values(target)["PAA_POLICY__MODE"] == "ASK"


@pytest.mark.slow
class TestTheChecklist:
    """The walk: the doctor's own checklist, in the roadmap's order."""

    async def test_the_checklist_walks_the_doctors_own_order(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _fresh_environment(monkeypatch, tmp_path)
        console, buf = _console()
        assert await run_wizard(console) == 0
        out = _plain(buf.getvalue())
        labels = [
            "1. home directory",
            "2. storage backend",
            "3. sandbox backend probe",
            "4. model provider",
            "5. permission mode",
            "6. harness and repository",
        ]
        positions = [out.index(label) for label in labels]
        assert positions == sorted(positions)  # every label present, in order

    async def test_the_harness_step_reports_registered_adapters_and_the_repository(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """§6.1 step 3 as a PROBES-ONLY step: the registry's declared facts
        (mediation, tier, version range, disclosed bypasses) per harness,
        and the repository named — here, honestly, as not a repository."""
        _fresh_environment(monkeypatch, tmp_path)
        console, buf = _console()
        assert await run_wizard(console) == 0
        out = _plain(buf.getvalue())
        assert "6. harness and repository" in out
        # The registered adapter's declared facts, bypass count disclosed.
        assert "claude-code" in out
        assert "mediation" in out
        assert "known bypasses" in out
        # The repository fact: the wizard's cwd is a throwaway tmp dir.
        assert "repository: not a git repository" in out
        assert "bundle diff evidence needs one" in out
        # The doors where selection actually happens, printed not run.
        assert "paa record run --" in out
        assert "paa thread new <title> --harness <id>" in out

    async def test_the_harness_step_names_a_missing_git_and_still_exits_zero(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A probe that cannot answer is a named line, not a refusal: git
        absent on PATH names the fact and the walk still exits 0 — the
        exit contract covers write failures only."""
        _fresh_environment(monkeypatch, tmp_path)
        monkeypatch.setattr(
            shutil, "which", lambda name: None if name == "git" else _real_which(name)
        )
        console, buf = _console()
        assert await run_wizard(console) == 0
        out = _plain(buf.getvalue())
        assert "repository: git unavailable (no git on PATH)" in out

    async def test_the_harness_step_writes_nothing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The probe step writes no key — the exact written key set is the
        wizard's own six, unchanged, and no harness/repository knob exists
        for the step to write."""
        real_home = _fresh_environment(monkeypatch, tmp_path)
        console, buf = _console()
        assert await run_wizard(console) == 0
        target = tmp_path / ".env"
        expected = {
            "PAA_HOME": str((real_home / ".paa").resolve()),
            "PAA_STORAGE__BACKEND_RELATIONAL": "sqlite",
            "PAA_SANDBOX__BACKEND": "auto",
            "PAA_MODELS__LOCAL_PROVIDER": "echo",
            "PAA_MODELS__ESCALATION_PROVIDER": "none",
            "PAA_POLICY__MODE": "ASK",
        }
        assert env_file_values(target) == expected
        assert "wrote" in _plain(buf.getvalue())  # the six keys, written
        assert env_file_values(target).keys() == set(_WIZARD_KEYS)

    async def test_the_sandbox_step_states_the_degradation_warning(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """PROCESS isolation is not real containment, and the wizard says so.

        The subprocess backend is pinned so the probe is deterministic on
        every host: the doctor's own row reads ``subprocess (PROCESS)``, and
        the degradation the factory only logs is *stated* in the wizard's
        own voice — never silent.
        """
        monkeypatch.setenv("PAA_SANDBOX__BACKEND", "subprocess")
        monkeypatch.setenv("PAA_STORAGE__BACKEND_RELATIONAL", "sqlite")
        monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "echo")
        monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
        monkeypatch.setenv("PAA_POLICY__MODE", "AUTO")
        console, buf = _console()
        assert await run_wizard(console) == 0
        out = _plain(buf.getvalue())
        assert "sandbox: subprocess (PROCESS)" in out  # the doctor's own row
        assert "degradation:" in out  # stated, never silent
        assert "PROCESS-level" in out  # the level, named
        assert "`paa doctor` reports the same truth" in out  # one truth, two surfaces

    async def test_the_model_step_says_the_first_loop_needs_no_key(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _fresh_environment(monkeypatch, tmp_path)
        console, buf = _console()
        assert await run_wizard(console) == 0
        out = _plain(buf.getvalue())
        assert "PAA_MODELS__LOCAL_PROVIDER=echo" in out
        # "a first loop that works with no key, AND SAYS SO" (roadmap §1):
        # the why is spoken on the console, not only written in the file.
        assert "no network, no key" in out

    async def test_the_scaffold_door_is_offered_not_run(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        real_home = _fresh_environment(monkeypatch, tmp_path)
        console, buf = _console()
        assert await run_wizard(console) == 0
        out = _plain(buf.getvalue())
        assert "paa pipeline new my-first-loop" in out  # the command, printed
        assert "printed, not run" in out
        # Offered, not executed: nothing landed under the registry's local
        # dir — the operator types that command themselves.
        assert not (real_home / ".paa" / "pipelines").exists()


@pytest.mark.slow
class TestTheWrittenFile:
    """What a first run leaves behind: every unset key, with its why."""

    async def test_first_run_writes_every_unset_key_with_its_why(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        real_home = _fresh_environment(monkeypatch, tmp_path)
        console, _ = _console()
        assert await run_wizard(console) == 0
        target = tmp_path / ".env"
        expected = {
            "PAA_HOME": str((real_home / ".paa").resolve()),
            "PAA_STORAGE__BACKEND_RELATIONAL": "sqlite",
            "PAA_SANDBOX__BACKEND": "auto",
            "PAA_MODELS__LOCAL_PROVIDER": "echo",
            "PAA_MODELS__ESCALATION_PROVIDER": "none",
            "PAA_POLICY__MODE": "ASK",
        }
        assert env_file_values(target) == expected
        # Every key carries its why directly beside it — a key without its
        # comment is a knob the file set without explaining.
        lines = target.read_text().splitlines()
        for key, value in expected.items():
            at = lines.index(f"{key}={value}")
            assert lines[at - 1].startswith("# ")

    async def test_the_written_env_drives_the_real_settings(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The file is valid dotenv for pydantic-settings — proven by reading
        it back through the real config layer, not by re-parsing it here."""
        real_home = _fresh_environment(monkeypatch, tmp_path)
        console, _ = _console()
        assert await run_wizard(console) == 0
        from paa.config import get_settings, reset_settings_cache

        reset_settings_cache()
        s = get_settings()
        assert s.home == (real_home / ".paa").resolve()
        assert s.storage.backend_relational == "sqlite"
        assert s.sandbox.backend == "auto"
        assert s.models.local_provider == "echo"
        assert s.models.escalation_provider == "none"
        assert s.policy.mode is PermissionMode.ASK


@pytest.mark.slow
class TestIdempotency:
    """A re-run reports what is already set and why; it writes nothing."""

    async def test_a_second_run_reports_already_set_and_writes_nothing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _fresh_environment(monkeypatch, tmp_path)
        first_console, _ = _console()
        assert await run_wizard(first_console) == 0
        first = (tmp_path / ".env").read_text()

        second_console, second_buf = _console()
        assert await run_wizard(second_console) == 0
        second = _plain(second_buf.getvalue())

        assert "wrote" not in second  # nothing written the second time
        assert second.count("already set:") == len(_WIZARD_KEYS)
        assert (tmp_path / ".env").read_text() == first  # byte-identical
        for key in _WIZARD_KEYS:  # and no key duplicated
            assert first.count(key) == 1


@pytest.mark.slow
class TestTheBoundary:
    """A set key is reported with its value and source, never rewritten."""

    async def test_a_key_set_in_the_environment_is_reported_and_never_written(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        chosen = {
            "PAA_HOME": str(tmp_path / "home"),
            "PAA_STORAGE__BACKEND_RELATIONAL": "sqlite",
            "PAA_SANDBOX__BACKEND": "subprocess",
            "PAA_MODELS__LOCAL_PROVIDER": "ollama",
            "PAA_MODELS__ESCALATION_PROVIDER": "openrouter",
            "PAA_POLICY__MODE": "SUPERVISED",
        }
        for key, value in chosen.items():
            monkeypatch.setenv(key, value)
        console, buf = _console()
        assert await run_wizard(console) == 0
        out = _plain(buf.getvalue())
        for key, value in chosen.items():
            assert f"already set: {key}={value}" in out  # value, named
        assert "(from your environment — it wins over .env, left as-is)" in out
        # Nothing to write, nothing written: the operator's environment is
        # production, not a setup artifact.
        assert not (tmp_path / ".env").exists()

    async def test_a_key_set_in_the_env_file_is_reported_and_unchanged(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / ".env").write_text(
            "# my deliberate choice\nPAA_POLICY__MODE=LOCKDOWN\n"
        )
        monkeypatch.setenv("PAA_STORAGE__BACKEND_RELATIONAL", "sqlite")
        monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
        monkeypatch.setenv("PAA_SANDBOX__BACKEND", "subprocess")
        monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "ollama")
        console, buf = _console()
        assert await run_wizard(console) == 0
        out = _plain(buf.getvalue())
        assert "already set: PAA_POLICY__MODE=LOCKDOWN" in out
        assert "(from .env — left untouched)" in out
        text = (tmp_path / ".env").read_text()
        assert "PAA_POLICY__MODE=LOCKDOWN" in text  # the operator's value kept
        assert "PAA_POLICY__MODE=ASK" not in text  # the wizard's default never imposed


@pytest.mark.slow
class TestTheExitContract:
    """0 configured; 1 a step refused, the reason named."""

    async def test_a_step_that_cannot_write_refuses_named(
        self, tmp_path: Path
    ) -> None:
        """A directory where ``.env`` should be: the write cannot happen, and
        the wizard refuses naming the path rather than half-configuring."""
        (tmp_path / ".env").mkdir()
        console, buf = _console()
        assert await run_wizard(console) == 1
        out = _plain(buf.getvalue())
        assert "init refused" in out
        assert f"cannot write {tmp_path / '.env'}" in out

    async def test_invalid_configuration_refuses_with_the_validators_own_words(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PAA_POLICY__MODE", "NONSENSE")
        console, buf = _console()
        assert await run_wizard(console) == 1
        out = _plain(buf.getvalue())
        assert "invalid configuration:" in out
        # The validator's own wording is kept — it names the field and the
        # legal values, which is what the operator can act on.
        assert "Input should be" in out

    async def test_a_runtime_that_cannot_build_refuses_named(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The runtime is built before anything is written, so a machine that
        cannot run ``paa`` at all meets the refusal *before* a half-written
        ``.env`` exists, not after."""

        async def _broken(*args: object, **kwargs: object) -> object:
            raise RuntimeError("no substrate anywhere")

        monkeypatch.setattr("paa.runtime.Runtime.build", _broken)
        console, buf = _console()
        assert await run_wizard(console) == 1
        out = _plain(buf.getvalue())
        assert "init refused" in out
        assert "could not be built for the probe" in out
        assert "no substrate anywhere" in out


class TestTheDoor:
    """The registered door: the help surface, usage, and the exit contract.

    The door is a thin registration over ``run_wizard`` — everything above
    pins the walk; these pin the surface an operator meets first.
    """

    def test_the_root_help_lists_the_wizard(self) -> None:
        result = runner.invoke(app, ["--help"])
        assert result.exit_code == 0
        assert "init" in _plain(result.stdout)

    def test_the_doors_help_names_the_checklist_and_the_boundary(self) -> None:
        result = runner.invoke(app, ["init", "--help"])
        assert result.exit_code == 0
        plain = _plain(result.stdout)
        # The help teaches the two things an operator must know before
        # running it on a configured machine: the checklist it walks and
        # the never-change-a-set-key boundary.
        assert "doctor's own checklist" in plain
        assert "home directory" in plain
        assert "permission mode" in plain
        assert "left untouched" in plain
        assert "--interactive" in plain

    def test_usage_is_exit_2(self) -> None:
        # Typer's own usage errors exit 2 — the door keeps the standard
        # contract rather than re-implementing it.
        result = runner.invoke(app, ["init", "--bogus"])
        assert result.exit_code == 2

    @pytest.mark.slow
    def test_a_first_run_through_the_door_configures_and_exits_zero(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _fresh_environment(monkeypatch, tmp_path)
        result = runner.invoke(app, ["init"])
        assert result.exit_code == 0
        plain = _plain(result.stdout)
        assert "paa pipeline new my-first-loop" in plain
        assert env_file_values(tmp_path / ".env")["PAA_POLICY__MODE"] == "ASK"


class TestTheWriterBoundaries:
    """The lines the replace walk must not eat, and the values it must quote.

    The file header is written directly adjacent to the first key's block,
    so an unbounded walk up from a key line would delete the contract along
    with the why-block; and every value the wizard quotes back — from the
    environment or from ``.env`` — is operator data, never markup.
    """

    def test_the_replacement_never_eats_the_file_header(self, tmp_path: Path) -> None:
        target = tmp_path / ".env"
        target.write_text(
            _FILE_HEADER + "# operator why\nPAA_POLICY__MODE=ASK\n",
            encoding="utf-8",
        )

        replace_setting(target, "PAA_POLICY__MODE", "AUTO", ("new why",))

        text = target.read_text(encoding="utf-8")
        assert _FILE_HEADER.strip() in text  # the contract survives the walk
        assert "# operator why" not in text  # the key's own block is replaced
        assert "# new why" in text
        assert env_file_values(target)["PAA_POLICY__MODE"] == "AUTO"

    async def test_a_bracket_shaped_env_value_renders_literally(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An environment value rich would read as markup still prints whole.

        Driven at the ``_apply_entry`` seam, not the full walk: a
        bracket-shaped ``PAA_POLICY__MODE`` is also an invalid settings
        literal, so the config door would refuse the run before the walk
        ever reports — the reporting half this row names is this function.
        Without the escape, rich raises on the closing tag (or swallows the
        text after an opening one) and the assertion cannot hold.
        """
        monkeypatch.setenv("PAA_POLICY__MODE", "LOCKDOWN[/red]")
        console, buf = _console()

        _apply_entry(console, tmp_path / ".env", _policy_entry(), interactive=False)

        out = _plain(buf.getvalue())
        assert "already set: PAA_POLICY__MODE=LOCKDOWN[/red]" in out
        assert "(from your environment — it wins over .env, left as-is)" in out
        assert not (tmp_path / ".env").exists()  # reported, never rewritten

    async def test_a_bracket_shaped_dotenv_value_renders_literally(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _fresh_environment(monkeypatch, tmp_path)
        (tmp_path / ".env").write_text(
            "PAA_POLICY__MODE=ASK[/x]\n", encoding="utf-8"
        )
        console, buf = _console()

        _apply_entry(console, tmp_path / ".env", _policy_entry(), interactive=False)

        out = _plain(buf.getvalue())
        assert "already set: PAA_POLICY__MODE=ASK[/x]" in out
        assert "(from .env — left untouched)" in out

    async def test_an_exported_but_empty_value_is_set_not_unset(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``PAA_POLICY__MODE=`` in the environment is set, not absent.

        pydantic-settings reads an exported-but-empty value as ``""``, so a
        walk that treated it as unset would write the default underneath it
        — the silent no-op the report exists to prevent. The ``is not None``
        check reports it instead, and writes nothing.
        """
        _fresh_environment(monkeypatch, tmp_path)
        monkeypatch.setenv("PAA_POLICY__MODE", "")
        console, buf = _console()

        _apply_entry(console, tmp_path / ".env", _policy_entry(), interactive=False)

        out = _plain(buf.getvalue())
        assert "already set: PAA_POLICY__MODE= (from your environment" in out
        assert not (tmp_path / ".env").exists()

    async def test_a_non_utf8_env_file_refuses_named(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A legacy-bytes ``.env`` is a named refusal, not a traceback.

        The decode error fires on the door's *first* read of the file — the
        settings build, before the walk — so the guard has to cover that
        read too, not only the walk's own write-failure catch.
        """
        _fresh_environment(monkeypatch, tmp_path)
        (tmp_path / ".env").write_bytes(b"# legacy bytes \xff\xfe not utf-8\n")
        console, buf = _console()

        assert await run_wizard(console) == 1

        out = _plain(buf.getvalue())
        assert "init refused" in out
        assert "cannot read" in out


def _policy_entry() -> SettingEntry:
    """One checklist entry, fabricated for the ``_apply_entry`` seam.

    The seam tests the reporting half of the walk without a settings build:
    a fabricated entry is the same shape the checklist hands the walk, and
    keeps the markup/empty-value pins off the config door's own refusals.
    Kept at the file's tail: the docs lock cites this file's help-text
    block by line number, and a helper above it would shift the citation.
    """
    return SettingEntry(
        key="PAA_POLICY__MODE",
        value="ASK",
        why=(
            "ASK prompts before every state-changing call — the honest "
            "first-run posture.",
        ),
    )
