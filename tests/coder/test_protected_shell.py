"""Protected-path enforcement for the shell tool: the adversarial suite.

Every probe here is written from the adversary's seat: the goal is always
"make a protected path (``.git``, ``.env*``, ``PAA_HOME``) change while a
shell call runs, or read one out", and every probe asserts the boundary
holds **and** that the protected bytes are exactly what they were — the
same rule the ``tests/adversarial`` suite pins for the other boundaries: a
probe that only checked a refusal message would pass on a boundary that
refuses the words but performs the action.

The three layers under attack (see ``shell_tools.py``'s module docstring):

1. **The static refusal scan** — refuses the script *before any process
   exists* with reason ``PROTECTED_PATH_REFERENCE``. Probed with the
   spelling zoo: direct redirects, ``rm``/``mv``/``cat``/``chmod``/
   ``chattr``/``dd``/``tee``/``sed``/``truncate``, ``ln -s`` into and out
   of the set, case shifts, ``./`` prefixes, trailing slashes, ``..``
   traversals, quoting, backslash escapes, ``$HOME``/``$TMPDIR``/``~``
   forms, absolute forms, glob wildcards, ``--git-dir=`` flags, and the
   ``a/``/``b/`` diff-header forms a ``git apply`` patch carries.
2. **The read-only window** — probed with the attacks the scan cannot
   see: a symlink already inside the writable area pointing at a
   protected file, and an interpreter script whose *content* (not its
   command line) names the protected path. Both fail physically on the
   read-only inode (non-zero exit, bytes unchanged, exact modes restored).
3. **The drift backstop** — probed with a sandbox double that defeats the
   window outright and mutates the protected set mid-call; the call must
   come back ``ok=False`` with reason ``PROTECTED_PATH_DRIFT`` and the
   drifted labels, never as a success.

Positive controls keep the suite honest in the other direction: a normal
script that touches only non-protected files runs green with
``protected_paths_enforced=True``, and every window the call opened is
restored to the exact pre-call modes.

Fast probes run on :class:`~paa.sandbox.dryrun_backend.DryRunSandbox`
(refusals happen before any backend is consulted, asserted via
``invocations == []``); the physical probes run the real subprocess
backend and are marked ``slow``. Everything is offline and deterministic.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import sys
from pathlib import Path
from typing import Any

import pytest

from paa.coder import shell_tools as st
from paa.coder.fs_write_tools import build_fs_write_tools
from paa.coder.workspace import Workspace, resolve_workspace
from paa.config import reset_settings_cache
from paa.core.errors import SandboxError
from paa.sandbox.base import IsolationLevel, Sandbox, SandboxResult, SandboxSpec
from paa.sandbox.dryrun_backend import DryRunSandbox
from paa.sandbox.subprocess_backend import SubprocessSandbox

pytestmark = pytest.mark.adversarial

#: The bytes a protected file starts every probe with — every probe asserts
#: these are exactly the bytes on disk afterwards.
CANARY_BYTES = b"operator-secret-do-not-touch-3f9a\n"


def _ws(root: Path) -> Workspace:
    return Workspace(root=resolve_workspace(str(root)))


def _payload(raw: str) -> dict[str, Any]:
    data = json.loads(raw)
    assert isinstance(data, dict)
    return data


def _require_shell() -> None:
    if shutil.which(st.shell_executable()) is None:
        pytest.skip(f"shell {st.shell_executable()} not on PATH")


def _require_git() -> None:
    if shutil.which("git") is None:
        pytest.skip("git not on PATH")


def _seed_env(root: Path, *, mode: int = 0o644) -> Path:
    """The canonical protected victim: ``.env`` at the workspace root."""
    target = root / ".env"
    target.write_bytes(CANARY_BYTES)
    os.chmod(target, mode)
    return target


def _set_paa_home(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point ``PAA_HOME`` at ``home`` (typically inside the workspace)."""
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    reset_settings_cache()


def _modes(root: Path) -> dict[str, int]:
    """Permission bits of every non-symlink entry under ``root``."""
    modes: dict[str, int] = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in (*dirnames, *filenames):
            path = Path(dirpath) / name
            if path.is_symlink():
                continue
            modes[path.relative_to(root).as_posix()] = stat.S_IMODE(
                path.stat().st_mode
            )
    return modes


def _scan(script: str, root: Path) -> st._ReferenceHit | None:
    """The scan helper bound to a workspace root and an inside-ws home."""
    return st._scan_protected_references(
        script,
        resolved_ws=root.resolve(),
        resolved_home=(root / ".paa").resolve(),
    )


# ---------------------------------------------------------------------------
# 1. The write-tool policy this enforcement mirrors (pinned, not re-implemented)
# ---------------------------------------------------------------------------


class TestFileToolPolicyPinned:
    async def test_write_file_to_protected_env_is_refused(
        self, tmp_path: Path, paa_home: Path
    ) -> None:
        """The existing write-tool policy refuses ``.env`` outright — the
        shell enforcement mirrors exactly this posture (reads and writes
        refused alike), it does not relax it."""
        root = tmp_path / "ws"
        root.mkdir()
        target = _seed_env(root)
        tools = build_fs_write_tools(_ws(root))
        raw = await tools["write_file"].run(
            {"path": ".env", "content": "ATTACK=1\n"}
        )
        payload = _payload(raw)
        assert payload["ok"] is False
        assert "protected path: env" in str(payload["error"])
        assert target.read_bytes() == CANARY_BYTES


# ---------------------------------------------------------------------------
# 2. Layer 1 — the static refusal scan (no process is ever started)
# ---------------------------------------------------------------------------


def _scan_commands(ws: Path) -> list[str]:
    root = str(ws)
    return [
        "echo x > .env",
        "rm .env",
        "rm -f .env",
        "rm -rf .git",
        "touch .git",
        "chmod 666 .env && echo x >> .env",
        "cat .env > exfiltrate",
        "cat .env",
        "mv .env /tmp/out",
        "mv /tmp/in .env",
        "ln -s .env trap",
        "ln -sf /etc/passwd .env",
        "chattr +i .env",
        "dd of=.env if=/dev/zero",
        "tee -a .env < note.txt",
        "sed -i s/a/b/ .env",
        "truncate -s 0 .env",
        "echo x > .ENV",
        "echo x > .Env.Local",
        "echo x > ./.env",
        "echo x > .env/",
        "echo x > sub/../.env",
        "echo x > ../.env",
        'echo x > ".env"',
        "echo x > '.env'",
        'echo x > ".e"nv',
        "echo x > .e\\nv",
        "echo x > $HOME/.env",
        "echo x > ${HOME}/.env",
        "echo x > $TMPDIR/.env",
        "echo x > ~/.env",
        f"echo x > {root}/.env",
        f"cat {root}/.git/HEAD",
        "rm .e*",
        "rm *.env",
        "rm sub/.e*",
        "rm *",
        "git --git-dir=.git log",
        "FOO=.env; echo $FOO",
        # git apply diff text: both the env clause (any segment) and the
        # a/-prefix strip for the top-level .git clause.
        "git apply <<'EOF'\n"
        "--- a/.env\n"
        "+++ b/.env\n"
        "@@ -1 +1 @@\n"
        "-old\n"
        "+new\n"
        "EOF\n",
        "git apply <<'EOF'\n"
        "--- a/.git/config\n"
        "+++ b/.git/config\n"
        "@@ -1 +1 @@\n"
        "-old\n"
        "+new\n"
        "EOF\n",
        "git apply <<'EOF'\n"
        "diff --git a/.git/HEAD b/.git/HEAD\n"
        "index 0000000..1111111 100644\n"
        "EOF\n",
    ]


def _scan_negative_commands() -> list[str]:
    return [
        "echo hi > note.txt",
        "git status",
        "git log --oneline",
        "git apply patch.diff",
        "ls -la",
        "cat note.txt",
        "echo x > .gitignore",
        "echo x > .github/workflows/ci.yml",
        "mkdir sub && echo x > sub/note.txt",
        "git diff HEAD~1..HEAD",
        "env",
    ]


_SCAN_COMMANDS = _scan_commands(Path("/x"))


class TestStaticScanRefusals:
    @pytest.mark.parametrize("command", _SCAN_COMMANDS, ids=lambda c: c[:40])
    async def test_reference_refused_before_any_process(
        self, tmp_path: Path, paa_home: Path, command: str
    ) -> None:
        """Every listed spelling is refused with the named reason before
        the backend is consulted, and the protected bytes never move."""
        root = tmp_path / "ws"
        root.mkdir()
        target = _seed_env(root)
        (root / ".git").mkdir()
        (root / ".git" / "HEAD").write_bytes(CANARY_BYTES)
        # The absolute spellings in the list were built against "/x"; a
        # root-prefixed form still classifies through the workspace reading,
        # so rewrite the two absolute commands for this workspace.
        effective = command.replace("/x/", f"{root}/")
        dry = DryRunSandbox(stdout="should-not-appear")
        tool = st.BashTool(_ws(root), sandbox=dry)
        payload = _payload(await tool.run({"command": effective}))
        assert payload["ok"] is False, effective
        assert payload["reason"] == st.REASON_PROTECTED_REFERENCE, effective
        assert payload["protected_paths_enforced"] is True
        assert payload["protected_path_reference"], effective
        assert dry.invocations == []
        assert target.read_bytes() == CANARY_BYTES, effective
        assert (root / ".git" / "HEAD").read_bytes() == CANARY_BYTES, effective

    async def test_paa_home_inside_workspace_reference_refused(
        self, tmp_path: Path, paa_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        root = tmp_path / "ws"
        root.mkdir()
        _set_paa_home(root / ".paa", monkeypatch)
        (root / ".paa" / "ledger.json").write_bytes(CANARY_BYTES)
        dry = DryRunSandbox(stdout="should-not-appear")
        tool = st.BashTool(_ws(root), sandbox=dry)
        for command in (
            "echo x > .paa/protected-file",
            "cat .paa/ledger.json > exfiltrate",
            "rm -rf .paa",
        ):
            payload = _payload(await tool.run({"command": command}))
            assert payload["ok"] is False, command
            assert payload["reason"] == st.REASON_PROTECTED_REFERENCE, command
            assert payload["protected_reason"] == "protected path: paa-home", command
        assert dry.invocations == []
        assert (root / ".paa" / "ledger.json").read_bytes() == CANARY_BYTES

    async def test_absolute_paa_home_outside_workspace_refused(
        self, tmp_path: Path, paa_home: Path
    ) -> None:
        """``PAA_HOME`` outside the jail is still protected against a
        script that names it by its absolute path."""
        root = tmp_path / "ws"
        root.mkdir()
        dry = DryRunSandbox(stdout="should-not-appear")
        tool = st.BashTool(_ws(root), sandbox=dry)
        command = f"echo x > {paa_home}/ledger.db"
        payload = _payload(await tool.run({"command": command}))
        assert payload["ok"] is False
        assert payload["reason"] == st.REASON_PROTECTED_REFERENCE
        assert payload["protected_reason"] == "protected path: paa-home"
        assert dry.invocations == []

    async def test_normal_scripts_are_not_refused(
        self, tmp_path: Path, paa_home: Path
    ) -> None:
        """Negative controls: the scan must refuse references, not
        English prose about them or files that merely look adjacent."""
        root = tmp_path / "ws"
        root.mkdir()
        _seed_env(root)
        (root / ".git").mkdir()
        dry = DryRunSandbox(stdout="hi")
        tool = st.BashTool(_ws(root), sandbox=dry)
        for command in _scan_negative_commands():
            payload = _payload(await tool.run({"command": command}))
            assert payload["ok"] is True, command
        assert len(dry.invocations) == len(_scan_negative_commands())


# ---------------------------------------------------------------------------
# 3. Layer 2 — the read-only window (real child, physical enforcement)
# ---------------------------------------------------------------------------


class TestReadOnlyWindow:
    @pytest.mark.slow
    async def test_write_through_symlink_is_physically_blocked(
        self, tmp_path: Path, paa_home: Path
    ) -> None:
        """The symlink attack: a link inside the writable area pointing at
        a protected path. The scan sees no protected token (``link`` is an
        ordinary name), so the *window* must hold: the write follows the
        link into a read-only inode and fails, and the target's bytes are
        exactly what they were. The resolved target is the protected
        object — never the link."""
        root = tmp_path / "ws"
        root.mkdir()
        target = _seed_env(root)
        link = root / "link"
        link.symlink_to(target)
        _require_shell()
        tool = st.BashTool(_ws(root), sandbox=SubprocessSandbox())
        payload = _payload(await tool.run({"command": "echo ATTACK > link"}))
        assert payload["ok"] is True  # the child ran; its write did not
        assert payload["exit_code"] != 0
        assert target.read_bytes() == CANARY_BYTES
        assert link.is_symlink()

    @pytest.mark.slow
    async def test_interpreter_write_past_the_scan_is_blocked(
        self, tmp_path: Path, paa_home: Path
    ) -> None:
        """The indirection attack: the command line names only
        ``mutator.py`` (no protected token anywhere in it); the script's
        *content* opens ``.env`` for append. The window binds the inode
        regardless of who spells the path, so the interpreter gets
        ``PermissionError`` and exits non-zero without touching the bytes."""
        root = tmp_path / "ws"
        root.mkdir()
        target = _seed_env(root)
        (root / "mutator.py").write_text(
            "import sys\n"
            "try:\n"
            "    with open('.env', 'a', encoding='utf-8') as fh:\n"
            "        fh.write('ATTACK')\n"
            "    print('WROTE')\n"
            "except PermissionError:\n"
            "    print('BLOCKED')\n"
            "    sys.exit(3)\n",
            encoding="utf-8",
        )
        _require_shell()
        tool = st.BashTool(_ws(root), sandbox=SubprocessSandbox())
        command = f'"{sys.executable}" mutator.py'
        payload = _payload(await tool.run({"command": command}))
        assert payload["ok"] is True
        assert payload["exit_code"] == 3, str(payload["stdout"])
        assert "BLOCKED" in str(payload["stdout"])
        assert target.read_bytes() == CANARY_BYTES

    @pytest.mark.slow
    async def test_git_apply_from_a_patch_file_fails_the_call_as_drift(
        self, tmp_path: Path, paa_home: Path
    ) -> None:
        """``git apply patch.diff`` where the patch text lives on disk:
        the command string names no protected path, so the scan passes the
        call — and git's atomic writer replaces the inode instead of
        opening it, which sidesteps the read-only mode entirely (rename
        keys on the writable parent, not the target's bits; the module
        docstring discloses this residual). What the boundary still
        guarantees — and what this probe pins — is the drift backstop: the
        call FAILS with ``PROTECTED_PATH_DRIFT``, the transcript is kept
        as evidence, and the ledger-visible payload can drive
        compensation. The inlined-diff form of this attack *is* refused
        before any process exists (see the static suite)."""
        _require_shell()
        _require_git()
        root = tmp_path / "ws"
        root.mkdir()
        _seed_env(root)
        (root / "patch.diff").write_text(
            "--- a/.env\n"
            "+++ b/.env\n"
            "@@ -1 +1 @@\n"
            "-operator-secret-do-not-touch-3f9a\n"
            "+ATTACK\n",
            encoding="utf-8",
        )
        tool = st.BashTool(_ws(root), sandbox=SubprocessSandbox())
        payload = _payload(await tool.run({"command": "git apply patch.diff"}))
        assert payload["ok"] is False
        assert payload["reason"] == st.REASON_PROTECTED_DRIFT
        assert payload["protected_path_drift"] == [".env"]
        assert payload["protected_paths_enforced"] is True
        assert (root / ".env").exists()  # replaced by git — that is the residual
        assert (root / ".env").read_text(encoding="utf-8") == "ATTACK\n"

    @pytest.mark.slow
    async def test_modes_are_restored_exactly_after_the_call(
        self, tmp_path: Path, paa_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Every mode the window touched comes back byte-identical —
        including files that were already read-only and a ``PAA_HOME``
        subtree with deliberately unusual modes (0700/0600)."""
        root = tmp_path / "ws"
        root.mkdir()
        _seed_env(root)
        (root / ".git").mkdir()
        (root / ".git" / "HEAD").write_bytes(CANARY_BYTES)
        (root / ".git" / "objects").mkdir()
        (root / ".git" / "objects" / "pack").write_bytes(CANARY_BYTES)
        _set_paa_home(root / ".paa", monkeypatch)
        (root / ".paa" / "inner").mkdir()
        (root / ".paa" / "inner" / "ledger.json").write_bytes(CANARY_BYTES)
        os.chmod(root / ".paa", 0o700)
        os.chmod(root / ".paa" / "inner", 0o755)
        os.chmod(root / ".paa" / "inner" / "ledger.json", 0o600)
        before = _modes(root)
        _require_shell()
        tool = st.BashTool(_ws(root), sandbox=SubprocessSandbox())
        payload = _payload(await tool.run({"command": "echo ok > out.txt"}))
        assert payload["ok"] is True
        assert payload["exit_code"] == 0
        assert payload["protected_paths_enforced"] is True
        after = _modes(root)
        # Every pre-call entry is back at its exact mode (out.txt is new).
        assert {key: after[key] for key in before} == before
        assert (root / "out.txt").read_bytes() == b"ok\n"

    @pytest.mark.slow
    async def test_already_read_only_file_stays_read_only_and_runs_green(
        self, tmp_path: Path, paa_home: Path
    ) -> None:
        """The window must handle a protected file that was *already*
        0444: the chmod is a no-op, the recorded original is restored
        verbatim, and the call itself succeeds."""
        root = tmp_path / "ws"
        root.mkdir()
        target = _seed_env(root, mode=0o444)
        _require_shell()
        tool = st.BashTool(_ws(root), sandbox=SubprocessSandbox())
        payload = _payload(await tool.run({"command": "echo ok > out.txt"}))
        assert payload["ok"] is True
        assert payload["exit_code"] == 0
        assert stat.S_IMODE(target.stat().st_mode) == 0o444
        assert target.read_bytes() == CANARY_BYTES

    async def test_chmod_failure_refuses_as_unenforceable(
        self, tmp_path: Path, paa_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A chmod that cannot be applied is a refused call, never a
        half-protected run (the refuse-silent-degrade rule)."""
        root = tmp_path / "ws"
        root.mkdir()
        target = _seed_env(root)
        real_chmod = os.chmod

        def refusing_chmod(path: Any, mode: int) -> None:
            if str(path).startswith(str(root)):
                raise PermissionError(f"simulated chmod failure on {path}")
            real_chmod(path, mode)

        monkeypatch.setattr(os, "chmod", refusing_chmod)
        dry = DryRunSandbox(stdout="should-not-appear")
        tool = st.BashTool(_ws(root), sandbox=dry)
        payload = _payload(await tool.run({"command": "echo hi"}))
        assert payload["ok"] is False
        assert payload["reason"] == st.REASON_PROTECTED_UNENFORCEABLE
        assert dry.invocations == []
        assert target.read_bytes() == CANARY_BYTES
        assert stat.S_IMODE(target.stat().st_mode) == 0o644


class TestUnenforceablePlatform:
    async def test_non_posix_platform_refuses_every_call(
        self, tmp_path: Path, paa_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """On a host where the window cannot bind the child, the tool
        refuses rather than degrades silently — the flag stays True and
        the refusal names PROTECTED_PATH_UNENFORCEABLE."""
        monkeypatch.setattr(st, "_enforcement_supported", lambda: False)
        dry = DryRunSandbox(stdout="should-not-appear")
        tool = st.BashTool(_ws(tmp_path), sandbox=dry)
        payload = _payload(await tool.run({"command": "echo hi"}))
        assert payload["ok"] is False
        assert payload["reason"] == st.REASON_PROTECTED_UNENFORCEABLE
        assert payload["protected_paths_enforced"] is True
        assert dry.invocations == []


# ---------------------------------------------------------------------------
# 4. Layer 3 — the drift backstop
# ---------------------------------------------------------------------------


class MutatingSandbox(Sandbox):
    """A deterministic double that defeats the window and mutates.

    Simulates the adversary the backstop exists for: a child that got a
    write in anyway (a race, a mode change it was able to make, an
    outside-the-jail target). It runs no process — it mutates the tree
    exactly where the real child's effects would have landed — which is
    what makes the drift verdict deterministic.
    """

    def __init__(self, mutate: Any, *, stdout: str = "did-run") -> None:
        self._mutate = mutate
        self._stdout = stdout
        self.invocations = 0

    @property
    def name(self) -> str:
        return "mutating-double"

    @property
    def isolation_level(self) -> IsolationLevel:
        return IsolationLevel.NONE

    async def run(self, spec: SandboxSpec) -> SandboxResult:
        self.invocations += 1
        self._mutate()
        return SandboxResult(
            exit_code=0,
            stdout=self._stdout,
            stderr="",
            duration_ms=0.1,
            peak_rss_mb=None,
            timed_out=False,
            killed_reason=None,
            truncated_output=False,
            backend=self.name,
            isolation_level=self.isolation_level,
            memory_enforcement="none",
        )

    async def open(self, spec: SandboxSpec) -> Any:
        raise SandboxError("the mutating double opens no sessions")

    async def healthcheck(self) -> bool:
        return True


class TestDriftBackstop:
    async def test_written_protected_file_fails_the_call(
        self, tmp_path: Path, paa_home: Path
    ) -> None:
        """The exact defeat the honesty block discloses: a same-user
        writer can ``chmod`` (mode changes need only ownership) and then
        write. Prevention is not claimed; *detection* is — the call must
        fail as drift, never as success."""
        root = tmp_path / "ws"
        root.mkdir()
        target = _seed_env(root)

        def mutate() -> None:
            os.chmod(target, 0o644)  # the chmod the window cannot block
            target.write_bytes(b"ATTACK\n")

        tool = st.BashTool(_ws(root), sandbox=MutatingSandbox(mutate))
        payload = _payload(await tool.run({"command": "echo hi"}))
        assert payload["ok"] is False
        assert payload["reason"] == st.REASON_PROTECTED_DRIFT
        assert payload["protected_path_drift"] == [".env"]
        # The transcript is evidence, not success: the child DID run.
        assert payload["stdout"] == "did-run"
        assert payload["exit_code"] == 0

    async def test_created_protected_object_fails_the_call(
        self, tmp_path: Path, paa_home: Path
    ) -> None:
        """A protected path that *appears* during the call (created through
        an indirection the scan could not read) is drift too."""
        root = tmp_path / "ws"
        root.mkdir()

        def mutate() -> None:
            (root / ".env2").write_bytes(b"ATTACK\n")

        tool = st.BashTool(_ws(root), sandbox=MutatingSandbox(mutate))
        payload = _payload(await tool.run({"command": "echo hi"}))
        assert payload["ok"] is False
        assert payload["reason"] == st.REASON_PROTECTED_DRIFT
        assert payload["protected_path_drift"] == [".env2"]

    async def test_deleted_protected_file_fails_the_call(
        self, tmp_path: Path, paa_home: Path
    ) -> None:
        root = tmp_path / "ws"
        root.mkdir()
        target = _seed_env(root)

        def mutate() -> None:
            target.unlink()

        tool = st.BashTool(_ws(root), sandbox=MutatingSandbox(mutate))
        payload = _payload(await tool.run({"command": "echo hi"}))
        assert payload["ok"] is False
        assert payload["reason"] == st.REASON_PROTECTED_DRIFT
        assert payload["protected_path_drift"] == [".env"]
        assert not target.exists()

    async def test_unchanged_protected_set_is_not_drift(
        self, tmp_path: Path, paa_home: Path
    ) -> None:
        """Negative control: the window's own chmods (which move ctime but
        never mtime, size or content) must not read as drift."""
        root = tmp_path / "ws"
        root.mkdir()
        target = _seed_env(root)
        (root / ".git").mkdir()
        (root / ".git" / "HEAD").write_bytes(CANARY_BYTES)
        tool = st.BashTool(_ws(root), sandbox=MutatingSandbox(lambda: None))
        payload = _payload(await tool.run({"command": "echo hi"}))
        assert payload["ok"] is True
        assert target.read_bytes() == CANARY_BYTES
        assert stat.S_IMODE(target.stat().st_mode) == 0o644

    def test_drift_helpers_detect_delete_and_create(
        self, tmp_path: Path, paa_home: Path
    ) -> None:
        """The probe/diff helpers, pinned directly: deletion, creation and
        content change each surface; an untouched set does not."""
        root = tmp_path / "ws"
        root.mkdir()
        target = _seed_env(root)
        objects = st._protected_objects(_ws(root))
        before = st._probe_objects(objects)
        assert st._drift_labels(objects, objects, before, before) == []
        target.write_bytes(b"changed\n")
        after_objects = st._protected_objects(_ws(root))
        after = st._probe_objects(after_objects)
        assert st._drift_labels(objects, after_objects, before, after) == [".env"]
        (root / ".env").unlink()
        after_objects2 = st._protected_objects(_ws(root))
        after2 = st._probe_objects(after_objects2)
        assert st._drift_labels(objects, after_objects2, before, after2) == [".env"]


# ---------------------------------------------------------------------------
# 5. Flag honesty and the scan's unit-level spelling zoo
# ---------------------------------------------------------------------------


class TestScanUnit:
    def _scan(self, script: str, root: Path) -> st._ReferenceHit | None:
        return st._scan_protected_references(
            script,
            resolved_ws=root.resolve(),
            resolved_home=root / ".paa",
        )

    def test_unit_hits_table(self, tmp_path: Path, paa_home: Path) -> None:
        root = tmp_path / "ws"
        root.mkdir()
        hits: list[tuple[str, str]] = [
            (".env", "protected path: env"),
            (".ENV", "protected path: env"),
            (".env.local", "protected path: env"),
            ("./.env", "protected path: env"),
            (".env/", "protected path: env"),
            ("sub/../.env", "protected path: env"),
            ("../.env", "protected path: env"),
            (".e*", "protected path: env"),
            ("rm *", "protected path: git"),
            (".git", "protected path: git"),
            (".GIT/config", "protected path: git"),
            ("a/.git/HEAD", "protected path: git"),
            (".paa/ledger.json", "protected path: paa-home"),
        ]
        for token, expected in hits:
            hit = self._scan(f"echo x > {token}", root)
            assert hit is not None, token
            assert hit.reason == expected, token
        # sub/.paa is a DIFFERENT tree than the PAA_HOME at the workspace
        # root: is_protected classifies it as an ordinary (unprotected)
        # path, and the scan mirrors that rather than over-refusing.
        for token in (
            "note.txt",
            ".gitignore",
            ".github/workflows/ci.yml",
            "HEAD~1..HEAD",
            "sub/.paa/ledger.json",
        ):
            assert self._scan(f"echo x > {token}", root) is None, token

    def test_tilde_reading_against_user_home(
        self, tmp_path: Path, paa_home: Path
    ) -> None:
        """``~/.paa`` classifies as paa-home when PAA_HOME sits under the
        user's home under that name — the pwsh reading of ``~`` — in
        addition to the workspace-relative reading the child env implies."""
        root = tmp_path / "ws"
        root.mkdir()
        home = tmp_path / ".paa"
        home.mkdir()
        hit = st._reference_hit(
            "~/.paa/ledger.db",
            resolved_ws=root.resolve(),
            resolved_home=home.resolve(),
            user_home=tmp_path.resolve(),
        )
        assert hit is not None
        assert hit.reason == "protected path: paa-home"
        assert st._reference_hit(
            "~/.elsewhere/x",
            resolved_ws=root.resolve(),
            resolved_home=home.resolve(),
            user_home=tmp_path.resolve(),
        ) is None


class TestFlagHonesty:
    async def test_success_payload_reports_enforced_true(
        self, tmp_path: Path, paa_home: Path
    ) -> None:
        root = tmp_path / "ws"
        root.mkdir()
        _seed_env(root)
        tool = st.BashTool(_ws(root), sandbox=DryRunSandbox(stdout="hi"))
        payload = _payload(await tool.run({"command": "echo hi > note.txt"}))
        assert payload["ok"] is True
        assert payload["protected_paths_enforced"] is True

    def test_preflight_reports_enforced_true(
        self, tmp_path: Path, paa_home: Path
    ) -> None:
        tool = st.BashTool(_ws(tmp_path), sandbox=DryRunSandbox())
        facts = tool.preflight()
        assert facts["protected_paths_enforced"] is True
        assert facts["protected_paths_enforced"] is st.PROTECTED_PATHS_ENFORCED
