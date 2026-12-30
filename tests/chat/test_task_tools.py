"""Tests for the chat task-tools HTTP door and supporting API routes (#306).

The door's own contract (submit parks for approval, status reads, swap,
steering) plus the three idempotency/learning-signal fixes the PR review
pinned: every steering message after the first must land (distinct
idempotency keys), steering must never be recorded as a correction (the
reflection engine's friction signal), and repeat harness swaps must all
journal (distinct discriminators, plus the engine's closed/no-segment
refusals).
"""

from __future__ import annotations

import importlib.util
import json
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest

from paa.api.app import create_app
from paa.chat.task_tools import CHAT_TASK_TOOL_NAMES, ChatTaskTools
from paa.config import PolicySettings, Settings
from paa.core.types import EventType
from paa.runtime import Runtime
from paa.sandbox.base import IsolationLevel, SandboxResult, SandboxSpec
from paa.thread.engine import ThreadEngine
from paa.thread.record import ThreadStatus, load_thread, save_thread

#: The house pair for an API-exercising test that lives outside ``tests/api/``
#: (whose conftest guard covers that directory only) — the idiom of
#: ``tests/cli/test_cli.py``'s ``HAS_API_EXTRA``. The ``requires_api`` marker
#: is for the install-shape legs; the per-item skip turns the extra's absence
#: into a skip on a minimal install, where ``create_app`` itself raises
#: ``ModuleNotFoundError``. Per item, never a module-scope ``importorskip``: a
#: ``Skipped`` escaping an import is a ``BaseException`` nothing catches
#: (issue #97), and the door's pure tests below run on every shape.
needs_api = pytest.mark.skipif(
    importlib.util.find_spec("fastapi") is None,
    reason="fastapi is not installed (needs the api extra)",
)


class _NoopSandbox:
    @property
    def name(self) -> str:
        return "noop"

    @property
    def isolation_level(self) -> IsolationLevel:
        return IsolationLevel.NONE

    async def run(self, spec: SandboxSpec) -> SandboxResult:
        return SandboxResult(
            exit_code=0,
            stdout="",
            stderr="",
            duration_ms=1.0,
            timed_out=False,
            killed_reason=None,
        )


def test_chat_task_tools_never_exposes_gate_approval() -> None:
    assert "api_submit_task" in CHAT_TASK_TOOL_NAMES
    assert "api_task_status" in CHAT_TASK_TOOL_NAMES
    assert "api_swap_thread_harness" in CHAT_TASK_TOOL_NAMES
    assert "api_message_agent" in CHAT_TASK_TOOL_NAMES
    assert not any("gate" in name for name in CHAT_TASK_TOOL_NAMES)


@needs_api
@pytest.mark.requires_api
@pytest.mark.asyncio
async def test_chat_task_tools_end_to_end_over_asgi(
    settings: Settings, tmp_path: Path
) -> None:
    token = "test-bearer-token-306"
    settings = settings.model_copy(update={"api_token": token})
    runtime = await Runtime.build(settings, run_recovery=False)
    try:
        await _run_end_to_end(runtime, tmp_path, token)
    finally:
        await runtime.close()


async def _run_end_to_end(runtime: Runtime, tmp_path: Path, token: str) -> None:
    app = create_app(runtime)
    transport = httpx.ASGITransport(app=app)

    door = ChatTaskTools(
        runtime.ledger,
        base_url="http://testserver",
        api_token=token,
        client_factory=lambda: httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ),
    )
    session_id = uuid.uuid4()

    # 1. Submit task: hardcoded run=False, pending_approval=True -> AWAITING_HUMAN
    submit_raw = await door.dispatch(
        "api_submit_task",
        {"goal": "refactor auth module", "run": True},
        session_id=session_id,
    )
    submit_data = json.loads(submit_raw)
    assert submit_data["phase"] == "AWAITING_HUMAN"
    assert submit_data["queued"] is False
    cid = submit_data["correlation_id"]

    # 2. Task status
    status_raw = await door.dispatch(
        "api_task_status",
        {"correlation_id": cid},
        session_id=session_id,
    )
    status_data = json.loads(status_raw)
    assert status_data["correlation_id"] == cid
    assert status_data["phase"] == "AWAITING_HUMAN"

    # 3. Message agent (planner)
    msg_raw = await door.dispatch(
        "api_message_agent",
        {"correlation_id": cid, "target": "planner", "content": "prioritize unit tests"},
        session_id=session_id,
    )
    msg_data = json.loads(msg_raw)
    assert msg_data == {"correlation_id": cid, "recorded": True, "target": "planner"}

    # 4. Swap thread harness — on a thread that has run a segment, the shape
    # the route exists for (the engine's own "nothing to swap from" refusal
    # guards the no-segment case; see the swap tests below).
    ws = tmp_path / "ws"
    ws.mkdir()
    engine = ThreadEngine(
        ledger=runtime.ledger,
        home=runtime.settings.home,
        sandbox=_NoopSandbox(),  # type: ignore[arg-type]
    )
    thread = await engine.create_thread(
        title="swap target",
        workspace=ws,
        policy=PolicySettings(),
        default_harness="fake-alpha",
    )
    await engine.run_segment(thread.id, harness="fake-alpha")
    swap_raw = await door.dispatch(
        "api_swap_thread_harness",
        {"thread_id": thread.id, "to_harness": "fake-beta"},
        session_id=session_id,
    )
    swap_data = json.loads(swap_raw)
    assert swap_data["from_harness"] == "fake-alpha"
    assert swap_data["to_harness"] == "fake-beta"

    # 5. Verify LedgerToolJournal recorded calls on the chat session lineage
    session_events = await runtime.ledger.read_correlation(session_id)
    proposed = [e for e in session_events if e.event_type == EventType.TOOL_CALL_PROPOSED]
    completed = [e for e in session_events if e.event_type == EventType.TOOL_CALL_COMPLETED]
    assert len(proposed) == 4
    assert len(completed) == 4


@needs_api
@pytest.mark.requires_api
@pytest.mark.asyncio
async def test_api_refuses_pending_approval_with_run_true(settings: Settings) -> None:
    token = "test-bearer-token-306"
    settings = settings.model_copy(update={"api_token": token})
    runtime = await Runtime.build(settings, run_recovery=False)
    try:
        app = create_app(runtime)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            resp = await client.post(
                "/tasks",
                json={"goal": "bad combo", "run": True, "pending_approval": True},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert resp.status_code == 422
            # Refused before submit: the combination leaves zero trace — no
            # lineage minted, no parked task the caller was told nothing about.
            from paa.ledger.recovery import open_task_correlations

            assert await open_task_correlations(runtime.ledger, limit=None) == []
    finally:
        await runtime.close()


@needs_api
@pytest.mark.requires_api
@pytest.mark.asyncio
async def test_every_steering_message_after_the_first_lands(settings: Settings) -> None:
    """Two POSTs, two rows — the distinct-key fix for the review's finding 4.

    The discriminator-less shape minted one idempotency key for the whole
    lineage, so the store silently suppressed every message after the first
    while the route still answered ``recorded: true``.
    """
    token = "test-bearer-token-306"
    settings = settings.model_copy(update={"api_token": token})
    runtime = await Runtime.build(settings, run_recovery=False)
    try:
        app = create_app(runtime)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            resp = await client.post(
                "/tasks",
                json={"goal": "steerable task", "run": True},
                headers={"Authorization": f"Bearer {token}"},
            )
            cid = resp.json()["correlation_id"]
            for content in ("first nudge", "second nudge"):
                resp = await client.post(
                    f"/tasks/{cid}/message",
                    json={"target": "planner", "content": content},
                    headers={"Authorization": f"Bearer {token}"},
                )
                assert resp.status_code == 200
                assert resp.json()["recorded"] is True
        events = await runtime.ledger.read_correlation(uuid.UUID(cid))
        messages = [e for e in events if e.event_type is EventType.TASK_STEERING_MESSAGE]
        assert len(messages) == 2
        # Both contents survive (the second used to be lost to the dedupe),
        # and the ordinals ride the attempt slot: distinct keys by construction.
        assert [m.payload["content"] for m in messages] == ["first nudge", "second nudge"]
        assert [m.attempt for m in messages] == [0, 1]
    finally:
        await runtime.close()


@needs_api
@pytest.mark.requires_api
@pytest.mark.asyncio
async def test_steering_messages_are_not_corrections(settings: Settings) -> None:
    """Guidance is not friction — the reflection signal stays clean (finding 6).

    USER_CORRECTION is what improvement/reflection.py tallies per domain and
    observability joins into the correction rate; a steering message must be
    its own event type, never a correction row.
    """
    from paa.improvement.reflection import ReflectionEngine

    token = "test-bearer-token-306"
    settings = settings.model_copy(update={"api_token": token})
    runtime = await Runtime.build(settings, run_recovery=False)
    try:
        app = create_app(runtime)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            resp = await client.post(
                "/tasks",
                json={"goal": "steered domain", "run": True},
                headers={"Authorization": f"Bearer {token}"},
            )
            cid = resp.json()["correlation_id"]
            for target in ("planner", "executor"):
                await client.post(
                    f"/tasks/{cid}/message",
                    json={"target": target, "content": f"nudge the {target}"},
                    headers={"Authorization": f"Bearer {token}"},
                )
        events = await runtime.ledger.read_correlation(uuid.UUID(cid))
        assert not any(e.event_type is EventType.USER_CORRECTION for e in events)
        # The projection the TUI reads agrees: corrections stayed at zero.
        projection = await runtime.project(uuid.UUID(cid))
        assert projection.user_corrections == 0
        # And the reflection engine's own query (event-type-scoped) sees none:
        # a steered domain is not a high-friction domain.
        engine = ReflectionEngine(runtime.ledger)
        report = await engine.analyze_window(
            since=events[0].recorded_at, until=events[-1].recorded_at
        )
        assert all(df.corrections == 0 for df in report.domains)
    finally:
        await runtime.close()


async def _make_thread_with_segment(runtime: Runtime, tmp_path: Path, *, title: str) -> Any:
    ws = tmp_path / f"ws-{title.replace(' ', '-')}"
    ws.mkdir()
    engine = ThreadEngine(
        ledger=runtime.ledger,
        home=runtime.settings.home,
        sandbox=_NoopSandbox(),  # type: ignore[arg-type]
    )
    thread = await engine.create_thread(
        title=title,
        workspace=ws,
        policy=PolicySettings(),
        default_harness="fake-alpha",
    )
    await engine.run_segment(thread.id, harness="fake-alpha")
    return engine, thread


@needs_api
@pytest.mark.requires_api
@pytest.mark.asyncio
async def test_repeat_harness_swaps_all_journal(settings: Settings, tmp_path: Path) -> None:
    """A→B, B→A, A→B: three rows on the chain (the review's finding 5).

    The route swaps without running a segment, so ``after_segment`` stays
    frozen and the third swap used to collide with the first's idempotency
    key — the thread's ``default_harness`` changed on disk with no ledger
    row for it.
    """
    token = "test-bearer-token-306"
    settings = settings.model_copy(update={"api_token": token})
    runtime = await Runtime.build(settings, run_recovery=False)
    try:
        app = create_app(runtime)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            headers = {"Authorization": f"Bearer {token}"}
            _engine, thread = await _make_thread_with_segment(
                runtime, tmp_path, title="repeat swaps"
            )
            # A→B, B→A, A→B — the third used to collide with the first's key.
            expected_from = "fake-alpha"
            for to_harness in ("fake-beta", "fake-alpha", "fake-beta"):
                resp = await client.post(
                    f"/threads/{thread.id}/swap",
                    json={"to_harness": to_harness},
                    headers=headers,
                )
                assert resp.status_code == 200
                body = resp.json()
                assert body["from_harness"] == expected_from
                assert body["to_harness"] == to_harness
                expected_from = to_harness
        events = await runtime.ledger.read_correlation(thread.correlation_id())
        swaps_logged = [
            e for e in events if e.event_type is EventType.THREAD_HARNESS_SWAPPED
        ]
        assert len(swaps_logged) == 3
        # Distinct keys, distinct discriminators — the third is its own row,
        # not a suppressed duplicate of the first.
        assert len({e.idempotency_key for e in swaps_logged}) == 3
        assert len({e.discriminator for e in swaps_logged}) == 3
        # The disk state agrees with the last journal row.
        reloaded = load_thread(runtime.settings.home, thread.id)
        assert reloaded.default_harness == "fake-beta"
    finally:
        await runtime.close()


@needs_api
@pytest.mark.requires_api
@pytest.mark.asyncio
async def test_swap_refuses_closed_and_segmentless_threads(
    settings: Settings, tmp_path: Path
) -> None:
    """The engine's two refusals, at the API edge (409, not a silent swap)."""
    token = "test-bearer-token-306"
    settings = settings.model_copy(update={"api_token": token})
    runtime = await Runtime.build(settings, run_recovery=False)
    try:
        app = create_app(runtime)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            headers = {"Authorization": f"Bearer {token}"}

            # No segments: nothing to swap from.
            ws = tmp_path / "empty-ws"
            ws.mkdir()
            engine = ThreadEngine(
                ledger=runtime.ledger,
                home=runtime.settings.home,
                sandbox=_NoopSandbox(),  # type: ignore[arg-type]
            )
            empty = await engine.create_thread(
                title="empty",
                workspace=ws,
                policy=PolicySettings(),
                default_harness="fake-alpha",
            )
            resp = await client.post(
                f"/threads/{empty.id}/swap", json={"to_harness": "fake-beta"}, headers=headers
            )
            assert resp.status_code == 409
            assert "nothing to swap from" in resp.json()["detail"]

            # Closed: no further segments, and no journal row for the refusal.
            _engine, closed = await _make_thread_with_segment(
                runtime, tmp_path, title="closed thread"
            )
            closed.status = ThreadStatus.CLOSED
            save_thread(runtime.settings.home, closed)
            resp = await client.post(
                f"/threads/{closed.id}/swap", json={"to_harness": "fake-beta"}, headers=headers
            )
            assert resp.status_code == 409
            assert "closed" in resp.json()["detail"]
            events = await runtime.ledger.read_correlation(closed.correlation_id())
            assert not [
                e for e in events if e.event_type is EventType.THREAD_HARNESS_SWAPPED
            ]
            # The on-disk default harness did not move behind the refusal.
            reloaded = load_thread(runtime.settings.home, closed.id)
            assert reloaded.default_harness == "fake-alpha"
    finally:
        await runtime.close()


@pytest.mark.asyncio
async def test_an_invalid_uuid_argument_refuses_before_any_request(
    settings: Settings,
) -> None:
    """A non-UUID id is the door's own named refusal, with no client built.

    The id reaches a path segment, so it is validated (and normalised) before
    a request exists — never handed to the API as a 400 to be relayed back.
    """
    runtime = await Runtime.build(settings, run_recovery=False)
    built = 0

    def factory() -> httpx.AsyncClient:
        nonlocal built
        built += 1
        raise AssertionError("no request may be built for an invalid id")

    try:
        session_id = uuid.uuid4()
        door = ChatTaskTools(
            runtime.ledger,
            base_url="http://127.0.0.1:9",
            api_token="test-bearer-token-306",
            client_factory=factory,
        )
        out = await door.dispatch(
            "api_task_status", {"correlation_id": "not-a-uuid"}, session_id=session_id
        )
        assert out == "error: ValueError: correlation_id must be a UUID"
        assert built == 0
        rows = await runtime.ledger.read_correlation(session_id)
        assert [e.event_type for e in rows] == [
            EventType.TOOL_CALL_PROPOSED,
            EventType.TOOL_CALL_FAILED,
        ]
    finally:
        await runtime.close()


@pytest.mark.asyncio
async def test_list_tasks_and_open_approvals_plan_and_validate_limit(
    settings: Settings,
) -> None:
    """``api_list_tasks`` and ``api_list_open_approvals`` hit GET /tasks and GET /gates (#307)."""
    runtime = await Runtime.build(settings, run_recovery=False)
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url.raw_path.decode("ascii"))))
        return httpx.Response(200, json={"items": []})

    try:
        session_id = uuid.uuid4()
        door = ChatTaskTools(
            runtime.ledger,
            base_url="http://127.0.0.1:9",
            api_token="test-bearer-token-307",
            client_factory=lambda: httpx.AsyncClient(
                base_url="http://127.0.0.1:9",
                transport=httpx.MockTransport(handler),
            ),
        )
        out_tasks = await door.dispatch(
            "api_list_tasks",
            {"phase": "awaiting_human", "requester": "alice", "limit": 25},
            session_id=session_id,
        )
        assert out_tasks == '{"items": []}'
        out_gates = await door.dispatch(
            "api_list_open_approvals",
            {"limit": 10},
            session_id=session_id,
        )
        assert out_gates == '{"items": []}'
        assert seen == [
            ("GET", "/tasks?phase=awaiting_human&requester=alice&limit=25"),
            ("GET", "/gates?limit=10"),
        ]

        bad = await door.dispatch(
            "api_list_tasks",
            {"limit": 999},
            session_id=session_id,
        )
        assert bad == "error: ValueError: limit must be an integer between 1 and 500"
        bad_bool = await door.dispatch(
            "api_list_open_approvals",
            {"limit": True},
            session_id=session_id,
        )
        assert bad_bool == "error: ValueError: limit must be an integer between 1 and 500"
    finally:
        await runtime.close()
