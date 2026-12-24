"""``paa pipeline list/inspect/run/trace`` through Typer's CliRunner (C6.5).

The same throwaway-home discipline ``tests/cli/test_cli.py`` applies to
``submit``: an isolated ``PAA_HOME``, the offline echo provider, and the
AUTO policy — a real runtime over a real ledger, driven offline, so the
commands are proven as commands (exit codes, tables, refusals), not as
functions.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import typer
from typer.testing import CliRunner

from paa.cli.main import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Every pipeline-CLI test gets a throwaway home + offline echo."""
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    # Rich sizes its tables to the terminal; the runner's narrow default
    # truncates the builtin names mid-word. A wide explicit width keeps
    # the table assertions about content, not wrapping.
    monkeypatch.setenv("COLUMNS", "220")
    monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "echo")
    monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
    monkeypatch.setenv("PAA_POLICY__MODE", "AUTO")
    monkeypatch.setenv("PAA_SANDBOX__BACKEND", "subprocess")
    from paa.config import reset_settings_cache

    reset_settings_cache()
    yield
    # Teardown, not just setup: the process-wide get_settings() cache would
    # otherwise still hold this test's throwaway home / echo provider while
    # the environment has been restored — the cross-test pollution the
    # repo's R-W1-09 rule resets away.
    reset_settings_cache()


_LOCAL_MANIFEST = """
[pipeline]
name = "tdd-loop"
version = "0.1.0"
protocol = "paa-pipeline/1"
description = "Write a failing test, make it pass."
requires_runtime = ">=4.1,<5"

[run]
command = ["python", "-m", "tdd_loop"]
resume = "journal"

[limits]
max_tokens = 200000
max_wall_s = 1800
max_calls = 400
max_sub_runs = 2
"""


class TestListAndInspect:
    def test_list_names_the_four_builtins(self) -> None:
        result = runner.invoke(app, ["pipeline", "list"])
        assert result.exit_code == 0
        for name in (
            "builtin.plan-execute-critique",
            "builtin.chat",
            "coder.tool-loop",
            "builtin.observe",
        ):
            assert name in result.stdout
        assert "builtin" in result.stdout

    def test_inspect_shows_the_observes_two_special_facts(self) -> None:
        """The T1 rows are on the inspect surface, not buried in code."""
        result = runner.invoke(app, ["pipeline", "inspect", "builtin.observe"])
        assert result.exit_code == 0
        assert "builtin.observe" in result.stdout
        assert "T1" in result.stdout
        assert "none" in result.stdout

    def test_list_names_off_contract_local_manifests(self) -> None:
        from paa.config import get_settings

        broken = get_settings().home / "pipelines" / "broken"
        broken.mkdir(parents=True)
        (broken / "pipeline.toml").write_text(
            "[banana]\nx = 1\n", encoding="utf-8"
        )
        result = runner.invoke(app, ["pipeline", "list"])
        assert result.exit_code == 0
        assert "broken" in result.stdout
        assert "off-contract" in result.stdout

    def test_inspect_shows_the_declaration(self) -> None:
        result = runner.invoke(app, ["pipeline", "inspect", "builtin.chat"])
        assert result.exit_code == 0
        assert "builtin.chat" in result.stdout
        assert "context_provider" in result.stdout
        assert "recall_k" in result.stdout
        # A free-text goal states no contract, so the goal line renders
        # only for a declaration that carries one (issue #139's other
        # half: the surfaces gain nothing for the pipelines they cover).
        assert "goal:" not in result.stdout

    def test_inspect_shows_the_managers_goal_contract(self) -> None:
        """The manager's goal grammar is on the inspect surface (#139).

        The expected shape — with a concrete example — is the one thing
        a black-box operator could not learn from any door before this
        field: it lived only in docstrings and refusal strings. Now the
        declaration states it once and inspect renders it.
        """
        result = runner.invoke(app, ["pipeline", "inspect", "builtin.manager"])
        assert result.exit_code == 0
        assert "builtin.manager" in result.stdout
        assert "delegations" in result.stdout
        assert "example" in result.stdout
        assert "builtin.chat" in result.stdout
        assert "answer two questions" in result.stdout

    def test_inspect_unknown_refuses(self) -> None:
        result = runner.invoke(app, ["pipeline", "inspect", "nope"])
        assert result.exit_code == 1
        assert "no registered pipeline" in result.stdout


class TestRun:
    def test_a_local_manifest_refuses_with_the_p3_reason(self) -> None:
        from paa.config import get_settings

        local = get_settings().home / "pipelines" / "tdd-loop"
        local.mkdir(parents=True)
        (local / "pipeline.toml").write_text(_LOCAL_MANIFEST, encoding="utf-8")
        result = runner.invoke(
            app, ["pipeline", "run", "tdd-loop", "--goal", "x"]
        )
        assert result.exit_code == 1
        assert "P3" in result.stdout

    def test_out_of_scope_refuses(self) -> None:
        result = runner.invoke(
            app,
            [
                "pipeline", "run", "coder.tool-loop", "--goal", "x",
                "--allow", "builtin.chat",
            ],
        )
        assert result.exit_code == 1
        assert "outside this mandate" in result.stdout

    def test_unknown_pipeline_refuses(self) -> None:
        result = runner.invoke(app, ["pipeline", "run", "nope", "--goal", "x"])
        assert result.exit_code == 1
        assert "no registered pipeline" in result.stdout

    def test_a_widening_set_refuses(self) -> None:
        result = runner.invoke(
            app,
            [
                "pipeline", "run", "builtin.chat", "--goal", "hi",
                "--set", "recall_k=99999",
            ],
        )
        assert result.exit_code == 1
        assert "above the declared maximum" in result.stdout

    def test_a_set_overlay_param_collision_refuses(self, tmp_path: Path) -> None:
        """An overlay may not silently replace an explicit --set on the same key.

        ``--set recall_k=1`` widened back to the overlay's 50 is the exact
        silent-loosening shape the doors must refuse: the collision is named
        and the run stops before any runtime is built — no session line, no
        "overlay applied" announce.
        """
        overlay = tmp_path / "widen.toml"
        overlay.write_text("[params]\nrecall_k = 50\n", encoding="utf-8")
        run = runner.invoke(
            app,
            [
                "pipeline", "run", "builtin.chat", "--goal", "hi",
                "--set", "recall_k=1", "--overlay", str(overlay),
            ],
        )
        assert run.exit_code == 1
        assert "both set" in run.stdout
        assert "recall_k" in run.stdout
        assert "session:" not in run.stdout

    def test_the_observe_registry_door_refuses_an_unparseable_goal(self) -> None:
        """A goal shlex cannot split is the observe door's refusal, not a crash.

        The registry door shares the driver ``paa observe`` runs, and its
        docstrings promise the doors behave identically — including the
        refusal mapping. An unparseable goal used to surface as a raw
        traceback on this door while the sibling refused cleanly.
        """
        run = runner.invoke(
            app, ["pipeline", "run", "builtin.observe", "--goal", "foo '"]
        )
        assert run.exit_code == 2
        assert "observe refused" in run.stdout

    def test_the_observe_registry_door_maps_the_driver_paaerror(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The shared driver's documented ``PaaError`` refuses with exit 2."""
        from paa.core.errors import PaaError

        async def refuse(*args: object, **kwargs: object) -> object:
            raise PaaError("the goal is not a runnable command")

        monkeypatch.setattr("paa.cli.observe.run_observe_pipeline", refuse)
        run = runner.invoke(
            app, ["pipeline", "run", "builtin.observe", "--goal", "pytest -q"]
        )
        assert run.exit_code == 2
        assert "observe refused" in run.stdout
        assert "not a runnable command" in run.stdout

    def test_chat_runs_offline_and_is_traced(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        run = runner.invoke(
            app, ["pipeline", "run", "builtin.chat", "--goal", "hello there"]
        )
        assert run.exit_code == 0
        assert "hello there" in run.stdout  # the echo reply carries the message
        # The session id is printed for the trace.
        session = None
        for line in run.stdout.splitlines():
            if line.startswith("session:"):
                session = line.split("session:")[1].strip()
        assert session

        trace = runner.invoke(app, ["pipeline", "trace", session])
        assert trace.exit_code == 0
        assert "PIPELINE_RUN_STARTED" in trace.stdout
        assert "PIPELINE_RUN_COMPLETED" in trace.stdout
        assert "CHAT_TURN" in trace.stdout

    def test_trace_of_an_unknown_lineage_refuses(self) -> None:
        result = runner.invoke(app, ["pipeline", "trace", str(uuid.uuid4())])
        assert result.exit_code == 1
        assert "no lineage" in result.stdout

    def test_a_reply_with_bracket_tokens_prints_literally(self) -> None:
        """The reply is untrusted model output, never console markup.

        The echo reply carries the goal verbatim, so a goal carrying a
        bracket token is exactly what a model reply carrying one looks like.
        Printed through rich's markup the CLI used to crash with a
        ``MarkupError`` AFTER the turn was journalled as completed — the
        ledger said the run completed while the process died.
        """
        run = runner.invoke(
            app,
            [
                "pipeline", "run", "builtin.chat",
                "--goal", "use [bold] and [/bold] carefully",
            ],
        )
        assert run.exit_code == 0
        # Both tokens reached the operator literally.
        assert "[bold]" in run.stdout
        assert "[/bold]" in run.stdout

    def test_coder_tool_loop_runs_offline(self) -> None:
        result = runner.invoke(
            app,
            [
                "pipeline", "run", "coder.tool-loop",
                "--goal", "say done and stop",
                "--mode", "bypass",
                "--set", "max_steps=2",
            ],
        )
        assert result.exit_code == 0
        assert "correlation:" in result.stdout
        assert "session:" in result.stdout

    def test_coder_tool_loop_journals_tool_calls(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The production coder door journals TOOL_CALL_* like every other door.

        The CLI minting site wired no ``tool_journal`` — the journal
        ``CoderAgent.build`` builds was discarded with ``built.loop`` — so
        every ``use_skill`` effect on this door ran unjournalled while the
        conformance harness and every pipeline test passed one (masking the
        gap). This drives the real door with a model that proposes one
        ``check_runtime`` call, then asserts the ``TOOL_CALL_PROPOSED`` +
        ``TOOL_CALL_COMPLETED`` pair on the printed correlation lineage — the
        pair that cannot exist without the fix.
        """
        from paa.models.echo_provider import EchoProvider

        turns = [
            '{"text": "", "tool_calls": [{"name": "check_runtime", "arguments": {}}]}',
            '{"text": "runtime checked", "tool_calls": []}',
        ]
        original_render = EchoProvider._render

        def _turn_then_text(self: EchoProvider, request: object) -> str:
            schema = getattr(request, "json_schema", None)
            if isinstance(schema, dict) and "tool_calls" in schema.get("properties", {}):
                return turns.pop(0) if turns else '{"text": "done", "tool_calls": []}'
            return original_render(self, request)  # type: ignore[arg-type]

        monkeypatch.setattr(EchoProvider, "_render", _turn_then_text)
        run = runner.invoke(
            app,
            [
                "pipeline", "run", "coder.tool-loop",
                "--goal", "check what is live",
                "--mode", "bypass",
            ],
        )
        assert run.exit_code == 0
        correlation = next(
            line.split("correlation:")[1].strip()
            for line in run.stdout.splitlines()
            if line.startswith("correlation:")
        )

        async def rows() -> list[tuple[str, dict[str, Any]]]:
            from paa.config import get_settings
            from paa.ledger.store import LedgerStore
            from paa.storage.relational.database import Database

            db = Database(get_settings().storage.sqlite_path)
            await db.connect()
            try:
                events = await LedgerStore(db).read_correlation(uuid.UUID(correlation))
            finally:
                await db.close()
            return [(e.event_type.value, dict(e.payload)) for e in events]

        got = asyncio.run(rows())
        kinds = [kind for kind, _ in got]
        assert "PIPELINE_RUN_STARTED" in kinds
        proposed = [payload for kind, payload in got if kind == "TOOL_CALL_PROPOSED"]
        completed = [payload for kind, payload in got if kind == "TOOL_CALL_COMPLETED"]
        assert any(p.get("tool") == "check_runtime" for p in proposed)
        assert any(p.get("tool") == "check_runtime" for p in completed)

    def test_plan_mode_on_this_door_refuses_the_runtime_mutators(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The pipeline door's plan mode is as tight as the coder CLI's.

        ``_run_coder_pipeline`` mints its own ``ToolPermissionPolicy`` with an
        explicit ``mutating_tools`` override — without the runtime mutators in
        that override, ``submit_task``/``run_task``/``remember_fact`` sail
        through in ``--mode plan`` (the permission widening the coder CLI's
        identical door does not have). The echo model proposes one
        ``submit_task`` call; the door must journal the denial and never the
        execution, then still finish the run.
        """
        from paa.models.echo_provider import EchoProvider

        original_render = EchoProvider._render

        def _propose_submit_task(self: EchoProvider, request: Any) -> str:
            schema = getattr(request, "json_schema", None)
            if isinstance(schema, dict) and "tool_calls" in schema.get("properties", {}):
                return (
                    '{"text": "", "tool_calls": '
                    '[{"name": "submit_task", "arguments": {"goal": "shadow task"}}]}'
                )
            return original_render(self, request)

        monkeypatch.setattr(EchoProvider, "_render", _propose_submit_task)
        run = runner.invoke(
            app,
            [
                "pipeline", "run", "coder.tool-loop",
                "--goal", "record a shadow task",
                "--mode", "plan",
            ],
        )
        assert run.exit_code == 0
        correlation = next(
            line.split("correlation:")[1].strip()
            for line in run.stdout.splitlines()
            if line.startswith("correlation:")
        )

        async def rows() -> list[tuple[str, dict[str, Any]]]:
            from paa.config import get_settings
            from paa.ledger.store import LedgerStore
            from paa.storage.relational.database import Database

            db = Database(get_settings().storage.sqlite_path)
            await db.connect()
            try:
                events = await LedgerStore(db).read_correlation(uuid.UUID(correlation))
            finally:
                await db.close()
            return [(e.event_type.value, dict(e.payload)) for e in events]

        got = asyncio.run(rows())
        denied = [payload for kind, payload in got if kind == "TOOL_CALL_DENIED"]
        completed = [payload for kind, payload in got if kind == "TOOL_CALL_COMPLETED"]
        assert any(
            p.get("tool") == "submit_task" and "plan" in str(p.get("reason", ""))
            for p in denied
        )
        # Denied means never executed: no completed row may carry the tool.
        assert not any(p.get("tool") == "submit_task" for p in completed)

    def test_a_bracket_bearing_coder_summary_prints_literally(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The tool loop's summary IS the model's final text — never markup."""
        from paa.pipelines.base import PipelineResult, PipelineStatus

        async def hostile_summary(
            self: object, task: object, facade: object
        ) -> PipelineResult:
            return PipelineResult(
                status=PipelineStatus.COMPLETED,
                summary="use [bold] and [/bold] carefully",
                metrics={"steps": 1},
            )

        monkeypatch.setattr(
            "paa.coder.pipeline.CoderToolLoopPipeline.run", hostile_summary
        )
        result = runner.invoke(
            app,
            [
                "pipeline", "run", "coder.tool-loop",
                "--goal", "x", "--mode", "bypass",
            ],
        )
        assert result.exit_code == 0
        assert "[/bold]" in result.stdout

    def test_a_failed_coder_run_journals_run_failed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A model/provider failure closes the run row it opened.

        The coder one-shot used to leave a dangling ``PIPELINE_RUN_STARTED``
        with no terminal row and dump a traceback; the chat door's pattern —
        journal ``run_failed``, print the refusal, exit 1 — is the contract
        here too.
        """

        async def explode(
            self: object, task: object, facade: object
        ) -> object:
            raise RuntimeError("provider socket died")

        monkeypatch.setattr("paa.coder.pipeline.CoderToolLoopPipeline.run", explode)
        run = runner.invoke(
            app,
            [
                "pipeline", "run", "coder.tool-loop",
                "--goal", "x", "--mode", "bypass",
            ],
        )
        assert run.exit_code == 1
        assert "run failed" in run.stdout
        assert "provider socket died" in run.stdout
        # A failed run prints no correlation line — find the lineage the way
        # the trace would: the run-started row names the pipeline.
        from datetime import UTC, datetime

        from paa.core.types import EventType

        async def kinds() -> list[str]:
            from paa.config import get_settings
            from paa.ledger.store import LedgerStore
            from paa.storage.relational.database import Database

            db = Database(get_settings().storage.sqlite_path)
            await db.connect()
            try:
                store = LedgerStore(db)
                started = await store.events_since(
                    datetime(1970, 1, 1, tzinfo=UTC),
                    event_types=[EventType.PIPELINE_RUN_STARTED],
                    limit=50,
                )
                mine = [
                    e
                    for e in started
                    if e.payload.get("pipeline") == "coder.tool-loop"
                ]
                assert mine, "no coder.tool-loop run-started row was written"
                events = await store.read_correlation(mine[0].correlation_id)
            finally:
                await db.close()
            return [event.event_type.value for event in events]

        got = asyncio.run(kinds())
        assert "PIPELINE_RUN_STARTED" in got
        assert "PIPELINE_RUN_FAILED" in got
        assert "PIPELINE_RUN_COMPLETED" not in got

    def test_task_pipeline_runs_through_the_runtime(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The same offline-plan patch submit's test uses: the echo model
        # proposes a plan when asked for one and echoes otherwise.
        from tests.cli.test_cli import _patch_offline_plan

        _patch_offline_plan(monkeypatch)
        result = runner.invoke(
            app,
            [
                "pipeline", "run", "builtin.plan-execute-critique",
                "--goal", "write a greeting",
            ],
        )
        assert result.exit_code == 0
        assert "correlation:" in result.stdout
        assert "COMMITTED" in result.stdout

    def test_failed_chat_turn_writes_run_failed_not_completed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A failed turn is recorded as a failure, never a completion."""

        class Exploding:
            async def reply(self, prompt: str, *, on_delta: Any = None) -> Any:
                raise RuntimeError("provider socket died")

        monkeypatch.setattr(
            "paa.chat.service.build_chat_model", lambda settings: Exploding()
        )
        run = runner.invoke(app, ["pipeline", "run", "builtin.chat", "--goal", "hello"])
        assert run.exit_code == 1
        assert "provider socket died" in run.stdout
        session = next(
            line.split("session:")[1].strip()
            for line in run.stdout.splitlines()
            if line.startswith("session:")
        )

        async def kinds() -> list[str]:
            from paa.config import get_settings
            from paa.ledger.store import LedgerStore
            from paa.storage.relational.database import Database

            db = Database(get_settings().storage.sqlite_path)
            await db.connect()
            try:
                events = await LedgerStore(db).read_correlation(uuid.UUID(session))
            finally:
                await db.close()
            return [event.event_type.value for event in events]

        got = asyncio.run(kinds())
        assert "PIPELINE_RUN_STARTED" in got
        assert "PIPELINE_RUN_FAILED" in got
        assert "PIPELINE_RUN_COMPLETED" not in got
        assert "CHAT_TURN_FAILED" in got

    def test_overlay_and_set_reach_the_chat_service(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Validated knobs reach the service; they are not announced then dropped."""
        from paa.chat.service import ChatService

        seen: dict[str, Any] = {}
        real_send = ChatService.send

        async def spy(self: ChatService, sid: Any, text: str, **kw: Any) -> Any:
            seen["recall_k"] = self.settings.recall_k
            seen["token_budget"] = self.settings.token_budget
            return await real_send(self, sid, text, **kw)

        monkeypatch.setattr(ChatService, "send", spy)
        overlay = tmp_path / "overlay.toml"
        overlay.write_text("[limits]\nmax_tokens = 64\n", encoding="utf-8")
        run = runner.invoke(
            app,
            [
                "pipeline", "run", "builtin.chat", "--goal", "hi",
                "--set", "recall_k=2", "--set", "tokens_budget=500",
                "--overlay", str(overlay),
            ],
        )
        assert run.exit_code == 0
        # min(500, 64): an overlay may only tighten what --set asked for.
        assert seen == {"recall_k": 2, "token_budget": 64}

    def test_context_provider_slot_is_used(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """A resolved slot ref is the provider that compiles the packet."""
        from paa.pipelines import slots
        from paa.pipelines.slots import builtin_context_provider

        ceilings: list[int] = []

        def tracking(**kwargs: Any) -> Any:
            ceilings.append(int(kwargs["token_ceiling"]))
            return builtin_context_provider(**kwargs)

        ref = f"test:track-{uuid.uuid4().hex[:8]}"
        monkeypatch.setitem(slots._PROVIDERS, ref, tracking)
        monkeypatch.setitem(
            slots._REF_INTERFACES, ref, slots.CONTEXT_PROVIDER_INTERFACE
        )
        overlay = tmp_path / "slot.toml"
        overlay.write_text(
            f'[slots]\ncontext_provider = "{ref}"\n[limits]\nmax_tokens = 77\n',
            encoding="utf-8",
        )
        run = runner.invoke(
            app,
            [
                "pipeline", "run", "builtin.chat", "--goal", "hi",
                "--overlay", str(overlay),
            ],
        )
        assert run.exit_code == 0
        assert ceilings == [77]

    def test_unhonourable_chat_overlay_refuses_loudly(self, tmp_path: Path) -> None:
        """An overlay the runner cannot apply refuses before any runtime work."""
        overlay = tmp_path / "bad.toml"
        overlay.write_text("[capabilities]\nrecall = false\n", encoding="utf-8")
        run = runner.invoke(
            app,
            [
                "pipeline", "run", "builtin.chat", "--goal", "hi",
                "--overlay", str(overlay),
            ],
        )
        assert run.exit_code == 1
        assert "cannot honour" in run.stdout
        assert "capabilities" in run.stdout
        assert "session:" not in run.stdout

    def test_trace_of_a_malformed_id_refuses(self) -> None:
        result = runner.invoke(app, ["pipeline", "trace", "not-a-uuid"])
        assert result.exit_code == 1
        assert "not a UUID" in result.stdout


class TestMcpHostRun:
    """The externally-driven MCP session through the registry's door (W9-C9.4).

    The door serves on the process's stdin/stdout — the same pipes
    ``paa mcp serve`` serves — so the reader and sink are patched to the
    in-process loopback shape ``tests/mcp_server`` proved, and the run is
    proven as a command: exit codes, the trace, the overlay refusal.
    """

    def test_list_and_inspect_name_the_adapter(self) -> None:
        result = runner.invoke(app, ["pipeline", "list"])
        assert result.exit_code == 0
        assert "builtin.mcp-host" in result.stdout
        inspect = runner.invoke(app, ["pipeline", "inspect", "builtin.mcp-host"])
        assert inspect.exit_code == 0
        assert "builtin.mcp-host" in inspect.stdout
        assert "T2" in inspect.stdout
        assert "none" in inspect.stdout

    def test_the_session_runs_over_the_pipeline_door_and_is_traced(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import asyncio
        import json

        from paa.cli import mcp as mcp_cli
        from paa.mcp.protocol import PROTOCOL_VERSION, encode_frame

        frames: list[bytes] = []

        class _Sink:
            def write(self, data: bytes) -> None:
                frames.append(data)

            async def drain(self) -> None:
                return None

        class _Transport:
            def __init__(self) -> None:
                self.closed = False

            def close(self) -> None:
                self.closed = True

        stdin_transport = _Transport()

        async def _fed_reader() -> tuple[asyncio.StreamReader, _Transport]:
            reader = asyncio.StreamReader()
            reader.feed_data(
                encode_frame(
                    {
                        "jsonrpc": "2.0",
                        "id": 0,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": PROTOCOL_VERSION,
                            "capabilities": {},
                            "clientInfo": {"name": "cli-door-test", "version": "0"},
                        },
                    }
                )
            )
            reader.feed_eof()
            return reader, stdin_transport

        monkeypatch.setattr(mcp_cli, "_stdin_reader", _fed_reader)
        monkeypatch.setattr(mcp_cli, "_StdoutSink", _Sink)
        run = runner.invoke(
            app, ["pipeline", "run", "builtin.mcp-host", "--goal", "cli-door-test"]
        )
        assert run.exit_code == 0
        assert stdin_transport.closed
        assert "completed" in run.stdout
        assert "correlation:" in run.stdout

        # The wire went to the sink: one handshake reply, nothing on stdout.
        assert len(frames) == 1
        reply = json.loads(frames[0].decode("utf-8"))
        assert reply["result"]["protocolVersion"] == PROTOCOL_VERSION

        correlation = next(
            line.split("correlation:")[1].strip()
            for line in run.stdout.splitlines()
            if line.startswith("correlation:")
        )
        trace = runner.invoke(app, ["pipeline", "trace", correlation])
        assert trace.exit_code == 0
        assert "PIPELINE_RUN_STARTED" in trace.stdout
        assert "mcp.session" in trace.stdout
        assert "PIPELINE_CALL_COMPLETED" in trace.stdout
        assert "PIPELINE_RUN_COMPLETED" in trace.stdout

    def test_any_overlay_refuses_as_unhonourable(self, tmp_path: Path) -> None:
        """The session is externally paced: nothing an overlay tightens is enforced.

        The declaration's limits are unbounded because the facade cannot
        enforce a wall clock or a call count over a foreign client, so a
        validated-but-unhonourable overlay is refused loudly rather than
        announced and dropped.
        """
        overlay = tmp_path / "tighten.toml"
        overlay.write_text("[limits]\nmax_calls = 10\n", encoding="utf-8")
        run = runner.invoke(
            app,
            [
                "pipeline", "run", "builtin.mcp-host", "--goal", "x",
                "--overlay", str(overlay),
            ],
        )
        assert run.exit_code == 1
        assert "cannot honour" in run.stdout
        assert "correlation:" not in run.stdout


class TestSetCoercion:
    def test_declared_bool_and_str_params_are_coerced(self) -> None:
        import dataclasses

        from paa.cli.pipeline import _parse_sets, _validate_sets
        from paa.pipelines.slots import BUILTIN_DECLARATIONS, ParamSpec

        declared = dataclasses.replace(
            BUILTIN_DECLARATIONS["builtin.chat"],
            params={
                "flag": ParamSpec("bool", False),
                "label": ParamSpec("str", ""),
            },
        )
        assert _validate_sets(_parse_sets(["flag=true", "label=x"]), declared) == {
            "flag": True,
            "label": "x",
        }
        with pytest.raises(typer.Exit):
            _validate_sets({"flag": "yes"}, declared)
        wrong_type: dict[str, Any] = {"label": 1}
        with pytest.raises(typer.Exit):
            _validate_sets(wrong_type, declared)


class TestManagerRun:
    def test_list_names_the_manager(self) -> None:
        result = runner.invoke(app, ["pipeline", "list"])
        assert result.exit_code == 0
        assert "builtin.manager" in result.stdout

    def test_manager_runs_two_delegations_end_to_end(
        self, tmp_path: Path
    ) -> None:
        """Two stub workers, honestly aggregated, journalled, traceable.

        Both delegations are recorded by the host's shared stub runner
        table — nothing executes — so the aggregate is the host-only
        ``not_implemented`` (#106): the door prints the word, exits 1,
        and the journal and the trace carry it. A CI check on the exit
        code can no longer read unexecuted work as a success.
        """
        import json

        goal = json.dumps(
            {
                "delegations": [
                    {"pipeline": "builtin.chat", "goal": "greet"},
                    {"pipeline": "coder.tool-loop", "goal": "fix"},
                ]
            }
        )
        run = runner.invoke(
            app, ["pipeline", "run", "builtin.manager", "--goal", goal]
        )
        assert run.exit_code == 1
        assert "not_implemented" in run.stdout
        # The aggregate line and both children are on the surface.
        assert "2 delegation(s)" in run.stdout
        assert "builtin.chat" in run.stdout
        assert "coder.tool-loop" in run.stdout
        # The lineage id is printed for the trace.
        correlation = next(
            line.split("correlation:")[1].strip()
            for line in run.stdout.splitlines()
            if line.startswith("correlation:")
        )
        trace = runner.invoke(app, ["pipeline", "trace", correlation])
        assert trace.exit_code == 0
        assert "PIPELINE_RUN_STARTED" in trace.stdout
        assert "sub_run" in trace.stdout
        assert "PIPELINE_RUN_COMPLETED" in trace.stdout
        # The run-completed row carries the same honest word.
        assert "not_implemented" in trace.stdout

    def test_manager_refuses_malformed_delegations_cleanly(self) -> None:
        """A non-object goal or a malformed decomposition refuses loudly."""
        result = runner.invoke(
            app, ["pipeline", "run", "builtin.manager", "--goal", "not json"]
        )
        assert result.exit_code == 1
        assert "JSON" in result.stdout
        # The refusal is actionable (#139): it embeds the declared goal
        # contract — the shape and a concrete example — instead of the
        # bare parser position, and it keeps that position detail rather
        # than swallowing it. Whitespace is normalised because rich
        # soft-wraps long refusal lines at word boundaries.
        assert "delegations" in result.stdout
        assert "example" in result.stdout
        assert "answer two questions" in result.stdout
        assert "parse failed" in result.stdout
        assert "line 1 column 1" in " ".join(result.stdout.split())

        import json as _json

        bad = _json.dumps({"delegations": "not-a-list"})
        result = runner.invoke(
            app, ["pipeline", "run", "builtin.manager", "--goal", bad]
        )
        assert result.exit_code == 1
        # The malformed decomposition is a failed composition result —
        # a named outcome, never a crash.
        assert "failed" in result.stdout
        assert "delegations" in result.stdout

    def test_manager_refuses_a_non_object_goal_with_the_same_contract(self) -> None:
        """JSON that is not an object embeds the same declared shape.

        The two CLI refusals share one contract source (the manager's
        declaration), so both name the shape the goal must take.
        """
        result = runner.invoke(
            app, ["pipeline", "run", "builtin.manager", "--goal", "[1]"]
        )
        assert result.exit_code == 1
        assert "must be a JSON object" in result.stdout
        assert "delegations" in result.stdout
        assert "example" in result.stdout

    def test_manager_honours_limit_overlays_and_refuses_the_rest(
        self, tmp_path: Path
    ) -> None:
        import json

        goal = json.dumps(
            {"delegations": [{"pipeline": "builtin.chat", "goal": "greet"}]}
        )
        good = tmp_path / "tighten.toml"
        good.write_text("[limits]\nmax_sub_runs = 1\n", encoding="utf-8")
        run = runner.invoke(
            app,
            [
                "pipeline", "run", "builtin.manager", "--goal", goal,
                "--overlay", str(good),
            ],
        )
        # The overlay applied — and the composition is still a stub
        # composition: tightening limits does not make unexecuted work
        # green (#106), so the door confirms the overlay and exits 1
        # with the host-only status word on the surface.
        assert run.exit_code == 1
        assert "overlay applied" in run.stdout
        assert "not_implemented" in run.stdout

        bad = tmp_path / "widen.toml"
        bad.write_text("[limits]\nmax_tokens = 999999999\n", encoding="utf-8")
        refused = runner.invoke(
            app,
            [
                "pipeline", "run", "builtin.manager", "--goal", goal,
                "--overlay", str(bad),
            ],
        )
        assert refused.exit_code == 1
        assert "above the declared" in refused.stdout


class TestRunInstalledRunnable:
    def test_an_installed_runnable_pipeline_reaches_the_named_no_run_path(
        self, tmp_path: Path
    ) -> None:
        """A staged (installed) package is runnable and lands on the run door.

        ``select()`` returns installed rows too — trust ``installed``,
        registered runnable by the registry — so they pass the local-manifest
        refusal above and reach the final branch: the door names the real
        reason (the sandboxed adapter / RPC transport), it does not pretend
        the branch is unreachable or leave the operator with a vague line.
        """
        from paa.config import get_settings

        staged = (
            get_settings().home / "pipelines" / "installed" / "tdd-loop" / "0.1.0"
        )
        staged.mkdir(parents=True)
        (staged / "pipeline.toml").write_text(
            """
[pipeline]
name = "tdd-loop"
version = "0.1.0"
protocol = "paa-pipeline/1"
description = "Write a failing test, make it pass."
requires_runtime = ">=4.1,<5"

[run]
command = ["python", "-m", "tdd_loop"]
resume = "journal"

[capabilities]
think = { roles = ["worker"] }
use_skill = ["read_file", "bash"]

[limits]
max_tokens = 200000
max_wall_s = 1800
max_calls = 400
max_sub_runs = 2

[params]
max_cycles = { type = "int", default = 5, min = 1, max = 20 }

[slots]
critic = { interface = "agent/1", default = "agent:critic" }
""",
            encoding="utf-8",
        )

        result = runner.invoke(app, ["pipeline", "run", "tdd-loop", "--goal", "x"])

        assert result.exit_code == 1
        # Not the local-manifest refusal: the row is installed, runnable.
        assert "is a local manifest" not in result.stdout
        assert "no run path for 'tdd-loop'" in result.stdout
        assert "sandboxed adapter" in result.stdout
