"""The harness binding registry — the plug-in point for real harnesses (C7.5).

What is pinned here
-------------------
* The registry resolves both shipped fakes and lists exactly them.
* A binding is a value: given one segment context it yields a concrete argv
  (``sys.executable`` + the fixture script, never a bare ``python``) and the
  env markers a harness may attribute its stint by.
* An unknown name is a refusal that names the options — an operator typo
  should be one edit from corrected, not a dig through the registry.
* Both shipped fixture scripts actually run, standalone and offline: the
  swap demo's "harnesses" are real child processes, not mocks.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from paa.config import PolicySettings
from paa.core.types import EventType
from paa.ledger.store import LedgerStore
from paa.sandbox.base import IsolationLevel
from paa.thread.errors import ThreadError
from paa.thread.harness import (
    BindingContext,
    HarnessBinding,
    get_binding,
    known_harnesses,
)

_CONTEXT = BindingContext(
    workspace=Path("/tmp/ws"),
    thread_id="11111111-2222-3333-4444-555555555555",
    segment_id="seg-1",
)


class _StubSandbox:
    """Duck-typed backend for the boundary check: only the two facts the
    binding's refusal reads — its name and the containment it delivers."""

    def __init__(self, level: IsolationLevel) -> None:
        self._level = level

    @property
    def name(self) -> str:
        return f"stub-{self._level.name.lower()}"

    @property
    def isolation_level(self) -> IsolationLevel:
        return self._level


class TestTheRegistry:
    def test_ships_the_three_fakes_plus_the_three_verified_real_rows(self) -> None:
        assert known_harnesses() == (
            "claude-code",
            "codex",
            "fake-alpha",
            "fake-beta",
            "fake-recorded",
            "opencode",
        )

    def test_both_fakes_resolve(self) -> None:
        for name in known_harnesses():
            binding = get_binding(name)
            assert binding.name == name
            assert binding.description  # a binding that cannot say what it is

    def test_unknown_name_is_a_refusal_naming_the_options(self) -> None:
        with pytest.raises(ThreadError, match="unknown harness") as excinfo:
            get_binding("fake-omega")
        assert "fake-alpha" in str(excinfo.value)
        assert "fake-beta" in str(excinfo.value)
        assert "claude-code" in str(excinfo.value)
        assert "codex" in str(excinfo.value)
        assert "opencode" in str(excinfo.value)


class TestCommandConstruction:
    def test_the_argv_is_the_absolute_interpreter_plus_the_script(self) -> None:
        argv = get_binding("fake-alpha").command_for(_CONTEXT)
        assert argv[0] == sys.executable
        script = Path(argv[1])
        assert script.name == "fake_alpha.py"
        assert script.is_file()

    def test_codex_defaults_to_workspace_write_without_auto_approval(self, monkeypatch) -> None:
        import paa.thread.harness as harness_module

        monkeypatch.setattr(harness_module, "_vendor_bin", lambda name: "codex")
        argv = get_binding("codex").command_for(_CONTEXT)

        assert argv[0:2] == ("codex", "exec")
        assert "-s" in argv and "workspace-write" in argv
        assert "--approve-for-me" not in argv

    def test_codex_approve_for_me_fails_closed_until_verified(self, monkeypatch) -> None:
        from dataclasses import replace

        import paa.thread.harness as harness_module

        monkeypatch.setattr(harness_module, "_vendor_bin", lambda name: "codex")
        context = replace(_CONTEXT, approve_for_me=True)
        with pytest.raises(ThreadError, match="HARNESS_FACTS_UNVERIFIED") as excinfo:
            get_binding("codex").command_for(context)

        assert "--approve-for-me" in str(excinfo.value)
        assert excinfo.value.details["harness"] == "codex"
        assert excinfo.value.details["flag"] == "--approve-for-me"
        assert excinfo.value.details["verified"] is False
        assert excinfo.value.details["verified_at"] is None

    def test_each_fake_binds_its_own_script(self) -> None:
        alpha = get_binding("fake-alpha").command_for(_CONTEXT)
        beta = get_binding("fake-beta").command_for(_CONTEXT)
        assert alpha != beta

    def test_env_carries_the_thread_and_segment_markers(self) -> None:
        env = get_binding("fake-beta").env_for(_CONTEXT)
        assert env["PAA_THREAD_ID"] == _CONTEXT.thread_id
        assert env["PAA_THREAD_SEGMENT"] == _CONTEXT.segment_id


class TestTheFixtureScriptsRun:
    """The fakes are the demo's hands; here they run as plain children."""

    def _run(
        self, name: str, cwd: Path, *, extra_env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        argv = get_binding(name).command_for(_CONTEXT)
        return subprocess.run(
            argv,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=60,
            env={**os.environ, **extra_env} if extra_env else None,
        )

    def test_fake_alpha_opens_the_work(self, tmp_path: Path) -> None:
        result = self._run("fake-alpha", tmp_path)
        assert result.returncode == 0, result.stderr
        notes = (tmp_path / "thread-notes.md").read_text(encoding="utf-8")
        assert "fake-alpha" in notes
        assert "standalone" in notes  # no segment marker in a bare run
        assert (tmp_path / "alpha-work.txt").read_text(
            encoding="utf-8"
        ) == "fake-alpha did a unit of work\n"

    def test_fake_beta_continues_the_work(self, tmp_path: Path) -> None:
        """Beta appends to alpha's files — the visible half of context intact."""
        self._run("fake-alpha", tmp_path)
        result = self._run("fake-beta", tmp_path)
        assert result.returncode == 0, result.stderr
        notes = (tmp_path / "thread-notes.md").read_text(encoding="utf-8")
        assert "1 note line(s) went before" in notes
        work = (tmp_path / "alpha-work.txt").read_text(encoding="utf-8")
        assert "fake-alpha did a unit of work" in work
        assert "fake-beta continued the same unit of work" in work

    def test_the_thread_marker_reaches_the_notes(self, tmp_path: Path) -> None:
        """The docstring's claim is true: the script reads ``PAA_THREAD_ID``.

        The env markers the engine sets are what make the note attribute its
        stint; a bare run can only say "standalone". (row 548)
        """
        result = self._run(
            "fake-alpha",
            tmp_path,
            extra_env={
                "PAA_THREAD_ID": "11111111-2222-3333-4444-555555555555",
                "PAA_THREAD_SEGMENT": "seg-9",
            },
        )
        assert result.returncode == 0, result.stderr
        notes = (tmp_path / "thread-notes.md").read_text(encoding="utf-8")
        assert "thread 11111111-2222-3333-4444-555555555555" in notes
        assert "segment seg-9" in notes

    def test_interior_blank_lines_in_the_notes_are_kept(self, tmp_path: Path) -> None:
        """``_notes_lines`` only drops *trailing* blanks, as its docstring says.

        Dropping interior blanks made the "N note line(s) went before" count
        undercount hand-authored notes with a deliberate empty line between
        entries — and the file the next stint read was not the file the
        operator wrote. (row 549)
        """
        (tmp_path / "thread-notes.md").write_text("one\n\nthree\n", encoding="utf-8")
        result = self._run("fake-alpha", tmp_path)
        assert result.returncode == 0, result.stderr
        notes = (tmp_path / "thread-notes.md").read_text(encoding="utf-8")
        assert "3 note line(s) went before" in notes
        assert "one\n\nthree\n" in notes  # the interior blank survived

    def test_a_notes_file_without_a_trailing_newline_stays_two_lines(
        self, tmp_path: Path
    ) -> None:
        """A hand-authored last line without its newline does not merge.

        Blind append assumed the file ended with ``\n``; a hand-authored
        last line merged with the stint's note into one unparseable line in
        both fakes. One separator keeps them two lines. (row 550)
        """
        (tmp_path / "thread-notes.md").write_text(
            "hand-authored last line", encoding="utf-8"
        )
        for name in ("fake-alpha", "fake-beta"):
            result = self._run(name, tmp_path)
            assert result.returncode == 0, result.stderr

        lines = (tmp_path / "thread-notes.md").read_text(encoding="utf-8").splitlines()
        assert lines[0] == "hand-authored last line"
        assert lines[1].startswith("fake-alpha:")
        assert lines[2].startswith("fake-beta:")

    def test_fake_beta_without_alpha_says_so_in_the_work_file(
        self, tmp_path: Path
    ) -> None:
        """A missing work file is recorded *in the file itself*, as the
        comment claims — a distinct line, not the continuation line with a
        comment saying it should be different. (row 551)
        """
        result = self._run("fake-beta", tmp_path)
        assert result.returncode == 0, result.stderr
        work = (tmp_path / "alpha-work.txt").read_text(encoding="utf-8")
        assert work == "fake-beta started the work (no prior alpha stint found)\n"

class TestContainmentAwareBindings:
    """The shipped fakes run from the host interpreter and this install's
    own directory — a backend that executes the child inside another
    filesystem view (a container mounting only the workspace) can neither
    see those paths nor exec the host interpreter. Such a backend is
    refused at the boundary, loudly, instead of failing every segment at
    container start with a child that could not begin."""

    def test_a_host_path_binding_refuses_a_real_containment_backend(self) -> None:
        binding = get_binding("fake-alpha")
        assert binding.host_path_argv is True
        with pytest.raises(ThreadError, match="fake-alpha") as excinfo:
            binding.ensure_backend_can_run(_StubSandbox(IsolationLevel.NAMESPACE))
        # The refusal names the backend and the supported way to retry.
        assert "stub-namespace" in str(excinfo.value)
        assert "PAA_SANDBOX__BACKEND=subprocess" in str(excinfo.value)

    def test_the_refusal_covers_the_strongest_backend_too(self) -> None:
        with pytest.raises(ThreadError):
            get_binding("fake-beta").ensure_backend_can_run(
                _StubSandbox(IsolationLevel.VM)
            )

    def test_a_process_backend_still_runs_the_host_path_bindings(self) -> None:
        """The default-preferred fallback (subprocess) *is* the host
        filesystem view: the fakes run there, as the swap demo promises."""
        get_binding("fake-alpha").ensure_backend_can_run(
            _StubSandbox(IsolationLevel.PROCESS)
        )

    def test_a_binding_without_host_paths_runs_on_any_backend(self) -> None:
        binding = HarnessBinding(
            name="in-workspace",
            description="staged inside the workspace, container-visible",
            argv_factory=lambda context: ("python3", "main.py"),
            host_path_argv=False,
        )
        binding.ensure_backend_can_run(_StubSandbox(IsolationLevel.VM))

    async def test_run_segment_refuses_before_any_child_spawns(
        self,
        ledger: LedgerStore,
        paa_home: Path,
        workspace: Path,
        policy: PolicySettings,
    ) -> None:
        """The engine checks the binding at the run boundary, before a
        segment opens — a refused backend leaves no stint behind."""
        from paa.thread.engine import ThreadEngine

        engine = ThreadEngine(
            ledger=ledger, home=paa_home, sandbox=_StubSandbox(IsolationLevel.NAMESPACE)
        )
        record = await engine.create_thread(
            title="the docker-hosted demo",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        with pytest.raises(ThreadError, match="host install"):
            await engine.run_segment(record.id)
        # No segment was opened, no ledger row written: the refusal is a
        # boundary refusal, not a half-run.
        assert engine.load(record.id).segments == []
        events = await ledger.read_correlation(record.correlation_id())
        assert [e.event_type for e in events] == [
            EventType.MANDATE_GRANTED,
            EventType.THREAD_CREATED,
        ]
