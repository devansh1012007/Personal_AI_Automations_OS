"""The coder agent as a composition: real loop, real runtime, scripted model.

Nothing here touches a provider. What is exercised is the wiring this repo was
missing — a :class:`~paa.runtime.Runtime` handed to the tools, the tool loop
driving them, and the CLI command that puts a human in front of it. The model is
the only seam that is doubled, and it is doubled exactly the way
:meth:`~paa.runtime.Runtime.build` allows.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from paa.cli.main import app
from paa.coder.agent import CoderAgent
from paa.coder.loop import LoopResult, ModelTurn, ToolCall
from paa.coder.permissions import PermissionMode
from paa.coder.session import Session, Turn, TurnRole
from paa.config import Settings


class ScriptedModel:
    """Emits a pre-programmed sequence of turns, one per propose() call."""

    def __init__(self, *turns: ModelTurn) -> None:
        self._turns = list(turns)
        self.calls = 0

    async def propose(
        self, window: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ModelTurn:
        self.calls += 1
        return self._turns.pop(0) if self._turns else ModelTurn(text="nothing left to do")


class LoopingModel:
    """Always proposes another tool call, so nothing but ``max_steps`` stops it."""

    async def propose(
        self, window: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ModelTurn:
        return ModelTurn(text="again", tool_calls=[ToolCall("check_runtime", {})])


@pytest.fixture
def home(tmp_path: Path) -> Path:
    """An isolated ``PAA_HOME`` so the agent's runtime never touches real state."""
    root = tmp_path / "paa_home"
    root.mkdir(parents=True, exist_ok=True)
    return root


@pytest.fixture
def agent_settings(home: Path) -> Settings:
    settings = Settings(home=home)
    settings.ensure_directories()
    return settings


class TestAgentTurn:
    async def test_runs_tools_then_finishes(self, agent_settings: Settings) -> None:
        model = ScriptedModel(
            ModelTurn(
                text="checking the runtime",
                tool_calls=[ToolCall("check_runtime", {})],
            ),
            ModelTurn(text="The ledger has no open tasks."),
        )
        agent = await CoderAgent.build(
            agent_settings, model=model, mode=PermissionMode.BYPASS
        )
        try:
            result = await agent.ask("what is live?")
        finally:
            await agent.close()

        assert result.stopped_reason == "model_finished"
        assert result.tool_calls == 1
        assert result.final_text == "The ledger has no open tasks."

    async def test_tool_result_reaches_the_transcript(
        self, agent_settings: Settings
    ) -> None:
        """The observation has to land in the session, or the next turn is blind."""

        model = ScriptedModel(ModelTurn(tool_calls=[ToolCall("check_runtime", {})]))
        agent = await CoderAgent.build(
            agent_settings, model=model, mode=PermissionMode.BYPASS
        )
        try:
            await agent.ask("what is live?")
            results = [
                t for t in agent.session.turns if t.role.value == "tool_result"
            ]
        finally:
            await agent.close()

        assert len(results) == 1
        assert "open_tasks" in results[0].content

    async def test_the_runtime_is_really_wired(self, agent_settings: Settings) -> None:
        agent = await CoderAgent.build(
            agent_settings, model=ScriptedModel(), mode=PermissionMode.BYPASS
        )
        try:
            assert agent.runtime.ledger is not None
            assert agent.runtime.orchestrator is not None
            assert set(agent.tools) >= {"check_runtime", "read_ledger", "run_task"}
        finally:
            await agent.close()

    async def test_transcript_is_written_under_paa_home(self, agent_settings: Settings) -> None:
        agent = await CoderAgent.build(
            agent_settings, model=ScriptedModel(), mode=PermissionMode.BYPASS
        )
        try:
            await agent.ask("hello")
            session_id = agent.session.session_id
        finally:
            await agent.close()

        assert (agent_settings.home / "sessions" / f"{session_id}.jsonl").exists()

    async def test_max_steps_bounds_an_endless_loop(self, agent_settings: Settings) -> None:
        """Every turn proposes another tool call; ``max_steps`` is the stop."""

        agent = await CoderAgent.build(
            agent_settings, model=LoopingModel(), mode=PermissionMode.BYPASS, max_steps=3
        )
        try:
            result = await agent.ask("loop forever")
        finally:
            await agent.close()

        assert result.stopped_reason == "max_steps_reached"
        assert result.steps == 3
        assert result.tool_calls == 3

    async def test_plan_mode_refuses_the_mutating_tools(self, agent_settings: Settings) -> None:
        model = ScriptedModel(
            ModelTurn(tool_calls=[ToolCall("submit_task", {"goal": "do a thing"})]),
            ModelTurn(text="I cannot submit in plan mode."),
        )
        agent = await CoderAgent.build(
            agent_settings, model=model, mode=PermissionMode.PLAN
        )
        try:
            result = await agent.ask("submit a task")
        finally:
            await agent.close()

        denied = [t for t in agent.session.turns if t.role.value == "tool_result"]
        assert result.denied_calls == 1
        assert "denied" in denied[0].content

    async def test_an_explicit_deny_wins_over_bypass(self, agent_settings: Settings) -> None:
        model = ScriptedModel(
            ModelTurn(tool_calls=[ToolCall("run_task", {"correlation_id": "x"})]),
            ModelTurn(text="stopped."),
        )
        agent = await CoderAgent.build(
            agent_settings,
            model=model,
            mode=PermissionMode.BYPASS,
            deny=["run_task"],
        )
        try:
            result = await agent.ask("run it")
        finally:
            await agent.close()

        assert result.denied_calls == 1

    async def test_no_confirm_callback_means_no_silent_approval(
        self, agent_settings: Settings
    ) -> None:
        """Default ASK posture with no UI must stop, not proceed."""

        model = ScriptedModel(
            ModelTurn(tool_calls=[ToolCall("submit_task", {"goal": "g"})]),
            ModelTurn(text="halted."),
        )
        agent = await CoderAgent.build(agent_settings, model=model)
        try:
            result = await agent.ask("submit a task")
        finally:
            await agent.close()

        assert result.denied_calls == 1


# Typer renders ``--help`` through Rich, and what Rich writes depends on the
# environment it renders into: with colour enabled a styled word can carry
# its escape sequences inside the word, and in a narrow options cell Rich
# folds a long flag across lines. Both are rendering facts, not content
# facts, and these assertions are about content — so they read the help with
# the escape sequences stripped and the line breaks removed, which restores
# any word Rich split. Measured on a GitHub ubuntu-26.04 runner (the minimal
# gate shape): ``'--max-steps' in result.output`` is False there and True on
# every terminal-less host, for the same command.
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _plain(output: str) -> str:
    """Rendered CLI output as content: no escape sequences, no line breaks."""
    return _ANSI.sub("", output).replace("\r", "").replace("\n", "")


class TestCli:
    def test_command_is_registered(self) -> None:
        result = CliRunner().invoke(app, ["agent", "--help"])

        assert result.exit_code == 0
        assert "--max-steps" in _plain(result.output)

    def test_unknown_mode_is_rejected_before_building_anything(self) -> None:
        result = CliRunner().invoke(app, ["agent", "hi", "--mode", "yolo"])

        assert result.exit_code == 1
        assert "unknown mode" in result.output

    def test_unknown_modality_is_rejected_before_settings_are_loaded(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A bad flag must not cost a runtime build.

        The settings are what the runtime is built from, so a validation that
        happens after they are loaded has already paid for the thing it was
        meant to prevent.
        """
        import paa.config

        def _boom() -> Settings:  # pragma: no cover - must never be reached
            raise AssertionError("settings were loaded before the modality was validated")

        monkeypatch.setattr(paa.config, "get_settings", _boom)

        result = CliRunner().invoke(app, ["agent", "hi", "--modality", "bogus"])

        assert result.exit_code == 1
        assert "unknown modality" in result.output

    def test_resume_and_continue_are_mutually_exclusive(self) -> None:
        result = CliRunner().invoke(app, ["agent", "hi", "--resume", "abc", "--continue"])

        assert result.exit_code == 1
        assert "mutually exclusive" in result.output

    def test_help_lists_the_session_and_modality_flags(self) -> None:
        result = CliRunner().invoke(app, ["agent", "--help"])

        assert result.exit_code == 0
        plain = _plain(result.output)
        assert "--continue" in plain
        assert "--modality" in plain


class TestLatestSession:
    """Which transcript is the most recent one.

    The ordering is by the transcript's own last-turn ``created_at``, and
    only falls back to the file's mtime for a transcript whose turns cannot
    be read. Session ids are UUID hex, so the lexicographic order
    :meth:`Session.list_sessions` returns says nothing about time — which is
    exactly why ``--continue`` cannot use it. The mtime is not enough on its
    own either: it has one-second granularity on ext3, HFS+ and exFAT, so two
    runs in the same second tie and the id breaks the tie at random.
    """

    def test_the_newest_transcript_wins(self, tmp_path: Path) -> None:
        older = tmp_path / "zzz.jsonl"
        newer = tmp_path / "aaa.jsonl"
        older.write_text("{}\n", encoding="utf-8")
        newer.write_text("{}\n", encoding="utf-8")
        os.utime(older, (1_000_000, 1_000_000))
        os.utime(newer, (2_000_000, 2_000_000))

        # The newest is the one that sorts *first* by id, so a lexicographic
        # "latest" would answer "zzz" and be wrong.
        assert Session.latest_session(tmp_path) == "aaa"

    def test_a_missing_directory_has_no_latest_session(self, tmp_path: Path) -> None:
        assert Session.latest_session(tmp_path / "does-not-exist") is None

    def test_an_empty_directory_has_no_latest_session(self, tmp_path: Path) -> None:
        assert Session.latest_session(tmp_path) is None

    def test_files_that_are_not_transcripts_are_ignored(self, tmp_path: Path) -> None:
        (tmp_path / "notes.txt").write_text("hello", encoding="utf-8")
        (tmp_path / "transcript.jsonl.bak").write_text("{}\n", encoding="utf-8")

        assert Session.latest_session(tmp_path) is None

    def test_the_turn_timestamp_beats_the_mtime(self, tmp_path: Path) -> None:
        """Same mtime, different turn timestamps — the newer turn wins.

        This is the bug the mtime-only ordering had: the filesystem's mtime
        has one-second granularity on ext3, HFS+ and exFAT, so two runs in
        the same second tie, and the tie-break is the session id — a random
        UUID hex. The transcript's own ``created_at`` is microsecond
        resolution and already on disk, so it is the signal that can tell
        the two runs apart.
        """
        # The ids are chosen so the mtime-only tie-break answers "zzz" —
        # the *older* transcript — and the correct answer is "aaa".
        older = _transcript(tmp_path, "zzz", "2026-01-01T00:00:00.000000+00:00")
        newer = _transcript(tmp_path, "aaa", "2026-02-02T00:00:00.000000+00:00")
        for path in (older, newer):
            os.utime(path, (1_000_000, 1_000_000))

        assert Session.latest_session(tmp_path) == "aaa"

    def test_a_torn_last_line_still_yields_the_session(self, tmp_path: Path) -> None:
        """A crash mid-write must not hide the session.

        The final line is a partial JSON object — the write was interrupted
        — so the last *good* turn is the one that says when the session was
        active. The file's own mtime is older than the other transcript's,
        so a mtime-only ordering would pick the wrong file.
        """
        torn = _transcript(tmp_path, "torn", "2026-03-03T00:00:00.000000+00:00")
        with torn.open("a", encoding="utf-8") as fh:
            fh.write('{"role": "user", "content": "half a tur')
        other = _transcript(tmp_path, "other", "2026-01-01T00:00:00.000000+00:00")
        os.utime(torn, (1_000_000, 1_000_000))
        os.utime(other, (2_000_000, 2_000_000))

        assert Session.latest_session(tmp_path) == "torn"

    def test_a_full_tie_breaks_on_the_id_not_the_glob_order(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Identical mtime *and* identical timestamp: still one answer.

        The tie-break is the session id, so the answer is the same on every
        call and does not depend on the order the filesystem hands the
        directory back.
        """
        _transcript(tmp_path, "aaa", "2026-04-04T00:00:00.000000+00:00")
        _transcript(tmp_path, "zzz", "2026-04-04T00:00:00.000000+00:00")
        for path in tmp_path.glob("*.jsonl"):
            os.utime(path, (1_000_000, 1_000_000))

        first = Session.latest_session(tmp_path)
        assert first == "zzz"  # the id breaks the tie, and it is deterministic

        original_glob = Path.glob

        def _reversed(self: Path, pattern: str) -> list[Path]:
            return list(reversed(list(original_glob(self, pattern))))

        monkeypatch.setattr(Path, "glob", _reversed)

        assert Session.latest_session(tmp_path) == first


def _transcript(directory: Path, session_id: str, created_at: str) -> Path:
    """A one-turn transcript whose turn carries an explicit timestamp."""
    session = Session(session_id, transcript_dir=directory)
    session.append(
        Turn(TurnRole.USER, "hello", created_at=created_at),
    )
    return directory / f"{session_id}.jsonl"


class TestCompositionFailureClosesTheRuntime:
    async def test_a_failure_after_runtime_build_closes_the_runtime(
        self, agent_settings: Settings, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Every composition failure after ``Runtime.build`` closes it.

        A transcript dir that is an existing *file* makes the session's
        ``mkdir`` raise inside ``build`` — after the runtime is open and
        before ``build()`` returns anything. The caller's ``finally`` never
        runs (there is no agent to close), so ``build`` itself must close
        the runtime it opened, or every failed build leaks one.
        """
        from paa.runtime import Runtime

        blocker = tmp_path / "not-a-dir"
        blocker.write_text("a file where a transcript dir must be", encoding="utf-8")

        real_close = Runtime.close
        closed: list[bool] = []

        async def spy_close(self: Runtime) -> None:
            closed.append(True)
            await real_close(self)

        monkeypatch.setattr(Runtime, "close", spy_close)

        with pytest.raises(FileExistsError):
            await CoderAgent.build(
                agent_settings,
                model=ScriptedModel(),
                transcript_dir=blocker,
            )

        assert closed == [True]


class TestArtifactCompletionCli:
    def test_missing_explicit_deliverable_returns_nonzero_and_shows_trace(
        self,
        agent_settings: Settings,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import paa.config

        workspace_root = tmp_path / "workspace"
        workspace_root.mkdir()
        monkeypatch.setattr(paa.config, "get_settings", lambda: agent_settings)

        class FakeLedger:
            async def append(self, _event: object) -> None:
                return None

        class FakeAgent:
            def __init__(self, session: Session, workspace: Any) -> None:
                self.session = session
                self.workspace = workspace
                self.runtime = type(
                    "RuntimeStub", (), {"ledger": FakeLedger(), "model_router": None}
                )()
                self.tools: dict[str, object] = {}

            async def ask(self, prompt: str) -> LoopResult:
                (self.workspace.root / "notes.md").write_text(
                    "three requested notes", encoding="utf-8"
                )
                self.session.user(prompt)
                self.session.tool_call("write_file", {"path": "notes.md"})
                self.session.tool_result("write_file", "wrote notes.md")
                self.session.assistant("I finished the request.")
                return LoopResult(
                    final_text="I finished the request.",
                    steps=2,
                    tool_calls=2,
                    denied_calls=0,
                    stopped_reason="model_finished",
                )

            async def close(self) -> None:
                return None

        async def fake_build(
            _cls: type,
            settings: Settings,
            *,
            session: Session | None = None,
            workspace: Any = None,
            **_kwargs: Any,
        ) -> FakeAgent:
            return FakeAgent(
                session or Session(transcript_dir=settings.home / "sessions"),
                workspace,
            )

        monkeypatch.setattr(CoderAgent, "build", classmethod(fake_build))
        prompt = (
            "Create notes.md containing three items. Read it back and then "
            "create summary.md containing just the word count."
        )
        result = CliRunner().invoke(
            app,
            [
                "agent",
                prompt,
                "--workspace",
                str(workspace_root),
                "--mode",
                "bypass",
                "--verbose",
            ],
        )

        assert result.exit_code == 1
        assert "deliverables: 1/2 requested files present" in result.output
        assert "missing: summary.md" in result.output
        assert "tool -> write_file" in result.output
        assert "task_completion" not in result.output

    def test_plan_mode_run_is_not_incomplete_when_deliverables_are_absent(
        self,
        agent_settings: Settings,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """``--mode plan`` is read-only by design; missing files are expected.

        PLAN mode refuses every mutating tool, so a prompt that names a file
        deliverable cannot end with that file on disk. Treating the absence
        as an incomplete request would report the mode working as designed
        as a failure and exit non-zero; the verification is therefore
        downgraded to a note instead of a refusal.
        """
        import paa.config

        workspace_root = tmp_path / "workspace"
        workspace_root.mkdir()
        monkeypatch.setattr(paa.config, "get_settings", lambda: agent_settings)

        class FakeLedger:
            async def append(self, _event: object) -> None:
                return None

        class FakeAgent:
            def __init__(self, session: Session, workspace: Any) -> None:
                self.session = session
                self.workspace = workspace
                self.runtime = type(
                    "RuntimeStub", (), {"ledger": FakeLedger(), "model_router": None}
                )()
                self.tools: dict[str, object] = {}

            async def ask(self, prompt: str) -> LoopResult:
                # PLAN refuses the mutating tools, so nothing is written: the
                # deliverable named in the prompt legitimately does not exist.
                self.session.user(prompt)
                self.session.assistant("Here is the plan; nothing was written.")
                return LoopResult(
                    final_text="Here is the plan; nothing was written.",
                    steps=1,
                    tool_calls=0,
                    denied_calls=0,
                    stopped_reason="model_finished",
                )

            async def close(self) -> None:
                return None

        async def fake_build(
            _cls: type,
            settings: Settings,
            *,
            session: Session | None = None,
            workspace: Any = None,
            **_kwargs: Any,
        ) -> FakeAgent:
            return FakeAgent(
                session or Session(transcript_dir=settings.home / "sessions"),
                workspace,
            )

        monkeypatch.setattr(CoderAgent, "build", classmethod(fake_build))
        result = CliRunner().invoke(
            app,
            [
                "agent",
                "Create notes.md containing three items.",
                "--workspace",
                str(workspace_root),
                "--mode",
                "plan",
            ],
        )

        assert result.exit_code == 0
        assert "incomplete request" not in result.output
        assert "plan mode is read-only" in result.output

    def test_plan_mode_note_is_not_printed_when_deliverables_are_present(
        self,
        agent_settings: Settings,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The plan note must not overclaim a verified presence as absent.

        ``--mode plan`` refuses writes, but the presence check runs in the
        operator's process in every mode, so a requested file that already
        existed before the plan run *was* verified present. The blanket
        "not created or verified" note printed there was factually wrong;
        it is only truthful when a requested file is actually missing, and
        the truthful count line is printed instead when they are all there.
        """
        import paa.config

        workspace_root = tmp_path / "workspace"
        workspace_root.mkdir()
        # The deliverable pre-exists: the operator-side check will find it
        # present even though plan mode refused to write anything.
        (workspace_root / "notes.md").write_text(
            "pre-existing", encoding="utf-8"
        )
        monkeypatch.setattr(paa.config, "get_settings", lambda: agent_settings)

        class FakeLedger:
            async def append(self, _event: object) -> None:
                return None

        class FakeAgent:
            def __init__(self, session: Session, workspace: Any) -> None:
                self.session = session
                self.workspace = workspace
                self.runtime = type(
                    "RuntimeStub", (), {"ledger": FakeLedger(), "model_router": None}
                )()
                self.tools: dict[str, object] = {}

            async def ask(self, prompt: str) -> LoopResult:
                self.session.user(prompt)
                self.session.assistant("Here is the plan; nothing was written.")
                return LoopResult(
                    final_text="Here is the plan; nothing was written.",
                    steps=1,
                    tool_calls=0,
                    denied_calls=0,
                    stopped_reason="model_finished",
                )

            async def close(self) -> None:
                return None

        async def fake_build(
            _cls: type,
            settings: Settings,
            *,
            session: Session | None = None,
            workspace: Any = None,
            **_kwargs: Any,
        ) -> FakeAgent:
            return FakeAgent(
                session or Session(transcript_dir=settings.home / "sessions"),
                workspace,
            )

        monkeypatch.setattr(CoderAgent, "build", classmethod(fake_build))
        result = CliRunner().invoke(
            app,
            [
                "agent",
                "Create notes.md containing three items.",
                "--workspace",
                str(workspace_root),
                "--mode",
                "plan",
            ],
        )

        assert result.exit_code == 0
        assert "plan mode is read-only" not in result.output
        assert "deliverables: 1/1 requested files present" in result.output
