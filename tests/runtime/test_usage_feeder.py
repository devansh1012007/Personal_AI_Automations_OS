"""The runtime's usage feeder — T-309's half of INV-06's usage truth.

Three units are pinned here:

* **The adapter switch**: ``RouterModelAdapter.complete_structured`` calls
  the router's usage-surfacing method (``complete_structured_with_usage``)
  and forwards the surfaced :class:`~paa.models.base.TurnUsage` to a
  recorder keyed by the correlation id the caller already threads — the
  one production caller :meth:`paa.recorder.spend.CostEstimator.record_usage`
  never had (INV-06 §(c); the NEED W3-IMPL-07 posted).
* **The recorder**: per-run estimators, one feed per surfaced turn, the
  honest-unknown rule (a provider that reported nothing feeds the
  ``(None, None)`` sample, never a fabricated zero), and the unattributed
  counter for samples no run door can price (INV-06 §(d)).
* **The run door**: :meth:`Runtime._run_recorded` opens the run's estimate
  before the dispatch, logs its honesty block when the run ends — on the
  failure path too — and detaches it, so the recorder's memory is bounded
  to the in-flight runs.

Plus the composition neither side could pin alone: a queue-dispatched run
(the daemon's claim loop handing the payload's JSON ``correlation_id``
string straight through ``Runtime.run``) attributed against the default
model seam's recorder — the ambient path every ``paa serve`` deployment
runs on.

Plus the vocabulary half T-309 owes core/types.py: the additive
``SUBAGENT_CHILD_USAGE_LATE`` member (T-307's design) is closed
vocabulary, never terminal, and replay never aborts on it.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest
import structlog.testing

from paa.config import Settings
from paa.core.types import TERMINAL_EVENTS, CorrelationId, EventType, PermissionMode
from paa.daemon import Daemon
from paa.ledger.events import LedgerEvent
from paa.ledger.replay import TaskPhase, replay
from paa.models.base import StructuredTurn, TurnUsage
from paa.observability.metrics import MetricsRegistry
from paa.runtime import RouterModelAdapter, Runtime, TurnUsageRecorder, _token_usage_status

# ---------------------------------------------------------------------------
# The additive event member (T-307's design, landed by T-309)
# ---------------------------------------------------------------------------


class TestSubagentChildUsageLateMember:
    def test_the_member_is_closed_vocabulary(self) -> None:
        member = EventType.SUBAGENT_CHILD_USAGE_LATE
        assert member.value == "SUBAGENT_CHILD_USAGE_LATE"
        assert EventType("SUBAGENT_CHILD_USAGE_LATE") is member

    def test_the_member_never_closes_a_lineage(self) -> None:
        assert EventType.SUBAGENT_CHILD_USAGE_LATE not in TERMINAL_EVENTS

    def test_replay_never_aborts_on_a_late_usage_row(self) -> None:
        """The fold claims the member via `_NO_PHASE_CHANGE`, so the row rides
        no forward-compatibility path.

        The row journals on a parent lineage (a delegated child runs on its
        parent's correlation); the fold must project that lineage's task state
        without aborting — and, the member being claimed, without an
        unknown_events entry or a per-row warning either.
        """
        cid = uuid.uuid4()
        events = [
            LedgerEvent(
                correlation_id=cid,
                event_type=EventType.SUBAGENT_CHILD_USAGE_LATE,
                payload={
                    "v": 1,
                    "invocation_id": str(uuid.uuid4()),
                    "correlation_id": str(cid),
                    "parent_task_id": str(uuid.uuid4()),
                    "child_task_id": str(uuid.uuid4()),
                    "usage": {
                        "prompt_tokens": 10,
                        "completion_tokens": 5,
                        "total_tokens": 15,
                        "provenance": "reported",
                    },
                    "usage_digest": "0" * 64,
                    "received_at": "2026-12-21T00:00:00Z",
                },
                discriminator=f"subagent-child:{uuid.uuid4()}:usage-late:{'0' * 64}",
            )
        ]
        projection = replay(events)
        assert projection.phase is not None  # a late usage row moves no phase
        assert projection.unknown_events == []  # the member is _NO_PHASE_CHANGE-claimed


# ---------------------------------------------------------------------------
# The adapter feeder
# ---------------------------------------------------------------------------


class _StubRouter:
    """A router that surfaces one deterministic ``StructuredTurn``.

    ``complete_structured`` (the payload-only method) raises: the adapter
    under test must call the usage-surfacing method, and a fall back to the
    old seam is exactly the drop this task closes.
    """

    def __init__(self, turn: StructuredTurn) -> None:
        self.turn = turn
        self.calls: list[dict[str, Any]] = []

    async def complete_structured_with_usage(
        self, request: Any, schema: dict[str, Any], **kwargs: Any
    ) -> StructuredTurn:
        self.calls.append({"request": request, "schema": schema, "kwargs": kwargs})
        return self.turn

    async def complete_structured(
        self, request: Any, schema: dict[str, Any], **kwargs: Any
    ) -> dict[str, Any]:
        raise AssertionError("the adapter must call complete_structured_with_usage")


class TestRouterModelAdapterFeeder:
    async def test_surfaced_usage_reaches_the_recorder(self) -> None:
        """The feed INV-06 §(c) was missing: turn usage, once, keyed by run."""
        turn = StructuredTurn(
            payload={"answer": 42},
            usage=TurnUsage(prompt_tokens=100, completion_tokens=50),
        )
        router = _StubRouter(turn)
        recorder = TurnUsageRecorder(prompt_usd_per_mtok=1.0, completion_usd_per_mtok=2.0)
        cid = uuid.uuid4()
        adapter = RouterModelAdapter(router, usage_recorder=recorder)
        recorder.attach(cid)

        result = await adapter.complete_structured(
            "plan", {"type": "object"}, correlation_id=cid
        )

        assert result == {"answer": 42}, "the agents' dict contract is unchanged"
        assert len(router.calls) == 1
        assert recorder._estimators[cid].estimated_usd == pytest.approx(0.0002)

    async def test_a_turn_with_no_reported_usage_feeds_the_honest_unknown(self) -> None:
        turn = StructuredTurn(payload={"answer": 1}, usage=None)
        recorder = TurnUsageRecorder()
        cid = uuid.uuid4()
        adapter = RouterModelAdapter(_StubRouter(turn), usage_recorder=recorder)
        recorder.attach(cid)

        await adapter.complete_structured("p", {}, correlation_id=cid)

        estimator = recorder._estimators[cid]
        assert estimator.estimated_usd == 0.0
        assert estimator.unreported_samples == 1
        assert estimator.reported_samples == 0

    async def test_one_side_unknown_keeps_the_reported_side(self) -> None:
        turn = StructuredTurn(
            payload={"answer": 1},
            usage=TurnUsage(prompt_tokens=None, completion_tokens=50),
        )
        recorder = TurnUsageRecorder(completion_usd_per_mtok=1.0)
        cid = uuid.uuid4()
        adapter = RouterModelAdapter(_StubRouter(turn), usage_recorder=recorder)
        recorder.attach(cid)

        await adapter.complete_structured("p", {}, correlation_id=cid)

        estimator = recorder._estimators[cid]
        assert estimator.reported_samples == 1
        assert estimator.estimated_usd == pytest.approx(50 / 1_000_000)

    async def test_routing_kwargs_pass_through_unchanged(self) -> None:
        from paa.core.types import ComplexityModality, PermissionMode

        turn = StructuredTurn(payload={"answer": 1}, usage=None)
        router = _StubRouter(turn)
        adapter = RouterModelAdapter(router, usage_recorder=None)
        cid = uuid.uuid4()

        await adapter.complete_structured(
            "p",
            {"type": "object"},
            modality=ComplexityModality.COMPLEX,
            permission_mode=PermissionMode.AUTO,
            correlation_id=cid,
            reason="escalation probe",
        )

        (call,) = router.calls
        assert call["kwargs"]["modality"] is ComplexityModality.COMPLEX
        assert call["kwargs"]["permission_mode"] is PermissionMode.AUTO
        assert call["kwargs"]["correlation_id"] == cid
        assert call["kwargs"]["reason"] == "escalation probe"

    async def test_without_a_recorder_the_adapter_is_the_pure_bridge(self) -> None:
        turn = StructuredTurn(
            payload={"answer": 1}, usage=TurnUsage(prompt_tokens=5, completion_tokens=5)
        )
        adapter = RouterModelAdapter(_StubRouter(turn))

        assert await adapter.complete_structured("p", {}) == {"answer": 1}

    async def test_the_string_and_typed_correlation_forms_key_one_run(self) -> None:
        """Agents thread either the typed id or its string form (reasoning.py)."""
        turn = StructuredTurn(payload={}, usage=TurnUsage(prompt_tokens=10, completion_tokens=10))
        recorder = TurnUsageRecorder()
        cid = uuid.uuid4()
        adapter = RouterModelAdapter(_StubRouter(turn), usage_recorder=recorder)
        recorder.attach(cid)

        await adapter.complete_structured("p", {}, correlation_id=CorrelationId(cid))
        await adapter.complete_structured("p", {}, correlation_id=str(cid))

        assert recorder._estimators[cid].reported_samples == 2


# ---------------------------------------------------------------------------
# The recorder
# ---------------------------------------------------------------------------


class TestTurnUsageRecorder:
    def test_the_estimate_uses_reported_tokens_at_the_configured_prices(self) -> None:
        recorder = TurnUsageRecorder(prompt_usd_per_mtok=1.0, completion_usd_per_mtok=2.0)
        cid = uuid.uuid4()
        recorder.attach(cid)
        recorder.record(cid, TurnUsage(prompt_tokens=1_000_000, completion_tokens=500_000))

        block = recorder.detach(cid)

        assert block["cost_estimated_usd"] == pytest.approx(2.0)
        assert block["cost_reported_samples"] == 1
        assert block["cost_unreported_samples"] == 0
        assert block["cost_estimation_active"] is True

    def test_unknown_samples_contribute_nothing_and_are_counted(self) -> None:
        recorder = TurnUsageRecorder(prompt_usd_per_mtok=1.0)
        cid = uuid.uuid4()
        recorder.attach(cid)
        recorder.record(cid, None)
        recorder.record(cid, TurnUsage(prompt_tokens=5, completion_tokens=5))

        block = recorder.detach(cid)

        assert block["cost_unreported_samples"] == 1
        assert block["cost_reported_samples"] == 1
        assert block["cost_estimated_usd"] == pytest.approx(5 / 1_000_000)

    def test_two_identical_samples_are_two_genuine_calls(self) -> None:
        """The echo provider's deterministic numbers must not be deduped.

        INV-06 §(d) wants repeated-sample dedup at the feeder; the feeder
        here is structural — one call, one feed — so two calls whose usage
        bytes are identical are two burned turns, and content-digest dedup
        would *drop* a genuine second charge.
        """
        recorder = TurnUsageRecorder(prompt_usd_per_mtok=1.0)
        cid = uuid.uuid4()
        recorder.attach(cid)
        recorder.record(cid, TurnUsage(prompt_tokens=50, completion_tokens=25))
        recorder.record(cid, TurnUsage(prompt_tokens=50, completion_tokens=25))

        block = recorder.detach(cid)

        assert block["cost_reported_samples"] == 2
        assert block["cost_estimated_usd"] == pytest.approx(100 / 1_000_000)

    def test_unattributed_samples_are_counted_not_guessed(self) -> None:
        recorder = TurnUsageRecorder(prompt_usd_per_mtok=1.0)
        cid = uuid.uuid4()
        recorder.attach(cid)

        recorder.record(None, TurnUsage(prompt_tokens=5, completion_tokens=5))
        recorder.record("not-a-uuid", TurnUsage(prompt_tokens=5, completion_tokens=5))
        unattached = uuid.uuid4()
        recorder.record(unattached, TurnUsage(prompt_tokens=5, completion_tokens=5))

        block = recorder.detach(cid)

        assert block["samples_unattributed"] == 3
        assert recorder.unattributed_samples == 3
        assert block["cost_reported_samples"] == 0
        assert block["cost_estimated_usd"] == 0.0

    def test_attach_is_idempotent_within_one_run(self) -> None:
        recorder = TurnUsageRecorder(prompt_usd_per_mtok=1.0)
        cid = uuid.uuid4()
        recorder.attach(cid)
        recorder.record(cid, TurnUsage(prompt_tokens=5, completion_tokens=5))
        recorder.attach(cid)  # a mid-run second attach must not reset the estimate
        recorder.record(cid, TurnUsage(prompt_tokens=5, completion_tokens=5))

        assert recorder.detach(cid)["cost_reported_samples"] == 2

    def test_detach_bounds_the_memory_to_in_flight_runs(self) -> None:
        recorder = TurnUsageRecorder(prompt_usd_per_mtok=1.0)
        cid = uuid.uuid4()
        recorder.attach(cid)
        recorder.detach(cid)

        # After the run closed, its samples are unattributable by design:
        # no estimator exists to price a finished run's late arrival.
        recorder.record(cid, TurnUsage(prompt_tokens=5, completion_tokens=5))

        assert recorder.unattributed_samples == 1

        cid2 = uuid.uuid4()
        recorder.attach(cid2)
        recorder.record(cid2, TurnUsage(prompt_tokens=5, completion_tokens=5))
        assert recorder.detach(cid2)["cost_estimated_usd"] == pytest.approx(
            5 / 1_000_000
        )

    def test_zero_prices_keep_estimation_honestly_off(self) -> None:
        recorder = TurnUsageRecorder()
        cid = uuid.uuid4()
        recorder.attach(cid)
        recorder.record(cid, TurnUsage(prompt_tokens=100, completion_tokens=100))

        block = recorder.detach(cid)

        assert block["cost_estimation_active"] is False
        assert block["cost_estimated_usd"] == 0.0

    def test_negative_prices_are_refused_at_wiring_time(self) -> None:
        with pytest.raises(ValueError, match="non-negative"):
            TurnUsageRecorder(prompt_usd_per_mtok=-1.0)


# ---------------------------------------------------------------------------
# The run door (Runtime._run_recorded) and the build wiring
# ---------------------------------------------------------------------------


class _StubLedger:
    """One lineage carrying one TASK_REQUESTED row — the leanest truth."""

    def __init__(self, cid: uuid.UUID) -> None:
        self._cid = cid

    async def read_correlation(
        self, correlation_id: Any, from_version: int | None = None
    ) -> list[Any]:
        return [
            LedgerEvent(
                correlation_id=self._cid,
                event_type=EventType.TASK_REQUESTED,
                payload={"request": {}},
            )
        ]


class _OneCallOrchestrator:
    """One drive that burns exactly one model call through the adapter."""

    def __init__(self, model: Any) -> None:
        self._model = model

    async def run(self, correlation_id: Any) -> Any:
        await self._model.complete_structured(
            "plan", {"type": "object"}, correlation_id=correlation_id
        )
        return SimpleNamespace(phase=TaskPhase.COMMITTED, ok=True)


def _stub_runtime(
    *, recorder: TurnUsageRecorder | None, adapter: RouterModelAdapter
) -> Runtime:
    ledger = _StubLedger(uuid.uuid4())
    return Runtime(
        settings=Settings(),
        db=SimpleNamespace(),
        ledger=ledger,
        orchestrator=_OneCallOrchestrator(adapter),
        recovery=SimpleNamespace(),
        usage_recorder=recorder,
    )


class TestRunDoorFeeder:
    async def test_a_driven_run_feeds_its_own_estimate_and_logs_the_block(self) -> None:
        turn = StructuredTurn(
            payload={"answer": 1},
            usage=TurnUsage(prompt_tokens=1_000_000, completion_tokens=500_000),
        )
        recorder = TurnUsageRecorder(prompt_usd_per_mtok=1.0, completion_usd_per_mtok=2.0)
        adapter = RouterModelAdapter(_StubRouter(turn), usage_recorder=recorder)
        rt = _stub_runtime(recorder=recorder, adapter=adapter)
        cid = CorrelationId(uuid.uuid4())

        with structlog.testing.capture_logs() as logs:
            await rt.run(cid)

        usage = [e for e in logs if e["event"] == "runtime.usage"]
        assert len(usage) == 1, "the run's spend honesty block is logged exactly once"
        assert usage[0]["cost_estimated_usd"] == pytest.approx(2.0)
        assert usage[0]["cost_reported_samples"] == 1
        assert usage[0]["cost_unreported_samples"] == 0
        assert usage[0]["samples_unattributed"] == 0
        # And the run's estimator is gone — the recorder's memory is bounded.
        assert recorder._estimators == {}

    async def test_the_failure_path_still_closes_and_logs_the_estimate(self) -> None:
        turn = StructuredTurn(payload={}, usage=None)
        recorder = TurnUsageRecorder()
        adapter = RouterModelAdapter(_StubRouter(turn), usage_recorder=recorder)

        class _FailingOrchestrator(_OneCallOrchestrator):
            async def run(self, correlation_id: Any) -> Any:
                await self._model.complete_structured(
                    "plan", {}, correlation_id=correlation_id
                )
                raise RuntimeError("the drive died")

        ledger = _StubLedger(uuid.uuid4())
        rt = Runtime(
            settings=Settings(),
            db=SimpleNamespace(),
            ledger=ledger,
            orchestrator=_FailingOrchestrator(adapter),
            recovery=SimpleNamespace(),
            usage_recorder=recorder,
        )

        with (
            pytest.raises(RuntimeError, match="the drive died"),
            structlog.testing.capture_logs() as logs,
        ):
            await rt.run(CorrelationId(uuid.uuid4()))

        usage = [e for e in logs if e["event"] == "runtime.usage"]
        assert len(usage) == 1, "a crashed drive still closes its run's estimate"
        assert usage[0]["cost_unreported_samples"] == 1
        assert recorder._estimators == {}

    async def test_a_second_drive_opens_a_fresh_floor(self) -> None:
        """The runtime-side twin of the proxy's no-seeding rule."""
        turn = StructuredTurn(
            payload={}, usage=TurnUsage(prompt_tokens=10, completion_tokens=10)
        )
        recorder = TurnUsageRecorder(prompt_usd_per_mtok=1.0)
        adapter = RouterModelAdapter(_StubRouter(turn), usage_recorder=recorder)
        rt = _stub_runtime(recorder=recorder, adapter=adapter)
        cid = CorrelationId(uuid.uuid4())

        with structlog.testing.capture_logs() as logs:
            await rt.run(cid)
            await rt.run(cid)

        blocks = [e for e in logs if e["event"] == "runtime.usage"]
        assert [b["cost_reported_samples"] for b in blocks] == [1, 1]
        assert all(b["cost_estimated_usd"] == pytest.approx(10 / 1_000_000) for b in blocks)

    async def test_no_recorder_leaves_the_run_door_unchanged(self) -> None:
        turn = StructuredTurn(payload={"answer": 1}, usage=None)
        adapter = RouterModelAdapter(_StubRouter(turn))
        rt = _stub_runtime(recorder=None, adapter=adapter)

        with structlog.testing.capture_logs() as logs:
            await rt.run(CorrelationId(uuid.uuid4()))

        assert not [e for e in logs if e["event"] == "runtime.usage"]


class _OneRouteOrchestrator:
    """A submit door whose intake burns exactly one model call.

    The router's intake consult (#404) is the only model call a submit can
    make; this stub is that call without the classifier — the subject here
    is the submit door's usage window, not the routing semantics (those
    live in ``tests/agents/test_orchestrator.py::TestRouterIntake``).
    """

    def __init__(self, model: Any) -> None:
        self._model = model

    async def submit(
        self, request: Any, *, pending_approval: bool = False, correlation_id: Any = None
    ) -> Any:
        await self._model.complete_structured(
            "route", {"type": "object"}, correlation_id=correlation_id
        )
        return correlation_id

    async def run(self, correlation_id: Any) -> Any:
        return SimpleNamespace(phase=TaskPhase.COMMITTED, ok=True)


def _submit_stub_runtime(
    *, recorder: TurnUsageRecorder | None, adapter: RouterModelAdapter
) -> Runtime:
    ledger = _StubLedger(uuid.uuid4())
    return Runtime(
        settings=Settings(),
        db=SimpleNamespace(),
        ledger=ledger,
        orchestrator=_OneRouteOrchestrator(adapter),
        recovery=SimpleNamespace(),
        usage_recorder=recorder,
    )


class TestSubmitDoorFeeder:
    """The submit door's own usage window — the run door's twin (#404).

    The intake consult burns a model call before any run door exists to
    attribute it to; without a window the sample falls to the unattributed
    counter, which is the honest answer for a call with no run to price —
    but this call has a lineage, minted by the submit door and handed to
    the orchestrator precisely so the window can open under it.
    """

    async def test_the_intake_call_is_priced_at_the_door_that_burned_it(self) -> None:
        """One submit-side model call: one estimator, one block, no leak."""
        turn = StructuredTurn(
            payload={"modality": "STANDARD"},
            usage=TurnUsage(prompt_tokens=100, completion_tokens=50),
        )
        recorder = TurnUsageRecorder(prompt_usd_per_mtok=1.0, completion_usd_per_mtok=2.0)
        adapter = RouterModelAdapter(_StubRouter(turn), usage_recorder=recorder)
        rt = _submit_stub_runtime(recorder=recorder, adapter=adapter)

        with structlog.testing.capture_logs() as logs:
            cid = await rt.submit("route me")

        assert cid is not None
        blocks = [e for e in logs if e["event"] == "runtime.submit_usage"]
        assert len(blocks) == 1, "the submit door logs its honesty block exactly once"
        assert blocks[0]["cost_reported_samples"] == 1
        assert blocks[0]["cost_estimated_usd"] == pytest.approx(200 / 1_000_000)
        assert blocks[0]["samples_unattributed"] == 0
        # And the window is gone: the recorder holds no estimator past submit,
        # so the run door opens a floor of its own — no seeding, ever.
        assert recorder._estimators == {}

    async def test_a_declined_consult_still_closes_its_empty_window(self) -> None:
        """No router call, no samples — the block still says so honestly.

        The run door's own rule: a door that released nothing says so
        instead of passing silently, and the detach bounds the recorder's
        memory either way.
        """
        turn = StructuredTurn(payload={}, usage=None)
        recorder = TurnUsageRecorder()
        adapter = RouterModelAdapter(_StubRouter(turn), usage_recorder=recorder)
        rt = _submit_stub_runtime(recorder=recorder, adapter=adapter)

        with structlog.testing.capture_logs() as logs:
            await rt.submit("route me")

        blocks = [e for e in logs if e["event"] == "runtime.submit_usage"]
        assert len(blocks) == 1
        assert blocks[0]["cost_reported_samples"] == 0
        assert blocks[0]["samples_unattributed"] == 0
        assert recorder._estimators == {}

    async def test_no_recorder_leaves_the_submit_door_unchanged(self) -> None:
        """An injected model adapter owns its own usage story — no window, no block."""
        turn = StructuredTurn(payload={"answer": 1}, usage=None)
        adapter = RouterModelAdapter(_StubRouter(turn))
        rt = _submit_stub_runtime(recorder=None, adapter=adapter)

        with structlog.testing.capture_logs() as logs:
            await rt.submit("route me")

        assert not [e for e in logs if e["event"] == "runtime.submit_usage"]

    async def test_a_failed_submit_still_closes_its_window(self) -> None:
        """The window closes on the failure path too, exactly like the run door."""

        class _DyingOrchestrator(_OneRouteOrchestrator):
            async def submit(
                self, request: Any, *, pending_approval: bool = False, correlation_id: Any = None
            ) -> Any:
                await self._model.complete_structured(
                    "route", {"type": "object"}, correlation_id=correlation_id
                )
                raise RuntimeError("the ledger append died")

        turn = StructuredTurn(payload={}, usage=TurnUsage(prompt_tokens=10, completion_tokens=5))
        recorder = TurnUsageRecorder(prompt_usd_per_mtok=1.0)
        adapter = RouterModelAdapter(_StubRouter(turn), usage_recorder=recorder)
        ledger = _StubLedger(uuid.uuid4())
        rt = Runtime(
            settings=Settings(),
            db=SimpleNamespace(),
            ledger=ledger,
            orchestrator=_DyingOrchestrator(adapter),
            recovery=SimpleNamespace(),
            usage_recorder=recorder,
        )

        with (
            pytest.raises(RuntimeError, match="the ledger append died"),
            structlog.testing.capture_logs() as logs,
        ):
            await rt.submit("route me")

        blocks = [e for e in logs if e["event"] == "runtime.submit_usage"]
        assert len(blocks) == 1, "a failed submit still closes its estimate"
        assert blocks[0]["cost_reported_samples"] == 1
        assert recorder._estimators == {}


# ---------------------------------------------------------------------------
# The queue-dispatched run door — the daemon composition
# ---------------------------------------------------------------------------


#: The sandbox command the dispatched step runs. The same minimal, well-formed
#: new-file patch ``tests/daemon/test_intake_exactly_once.py`` drives its
#: genuine ``MUTATION_COMMITTED`` lineage with (kept local for the same reason
#: that file keeps it: the ``tests/api`` conftest twin is import-guarded
#: behind the api extra).
_SUMMARY_PATCH_COMMAND = (
    "import sys; sys.stdout.write('--- /dev/null\\n"
    "+++ b/summary.txt\\n"
    "@@ -0,0 +1 @@\\n"
    "+notes: three items\\n"
    "')"
)


class _ScriptedUsageRouter:
    """The default model seam's router, scripted with reported usage.

    The daemon-suite ``_ScriptedModel``'s shape — the same schema-dispatched
    payloads that drive a real one-step plan to a terminal phase — but each
    answer rides a :class:`StructuredTurn` whose :class:`TurnUsage` is
    reported, so every call the drive makes is a sample the feeder must
    attribute. ``complete_structured`` (the payload-only method) raises: the
    wired adapter must call the usage-surfacing seam or there is no feeder
    to compose at all.
    """

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def complete_structured_with_usage(
        self, request: Any, schema: dict[str, Any], **kwargs: Any
    ) -> StructuredTurn:
        self.calls.append({"request": request, "schema": schema, "kwargs": kwargs})
        props = schema.get("properties", {})
        if "execution_steps" in props:
            payload: dict[str, Any] = {
                "execution_steps": [
                    {
                        "index": 0,
                        "action": "write the summary file",
                        "agent": "worker",
                        "mutates": True,
                        "command": ["python3", "-c", _SUMMARY_PATCH_COMMAND],
                    }
                ],
                "step_requirements": {},
            }
        elif "verdict" in props:
            payload = {"verdict": "PASS", "findings": []}
        elif "sub_requests" in props:
            payload = {
                "modality": "STANDARD",
                "sub_requests": [request.messages[-1].content],
                "candidate_agents": [],
            }
        else:
            payload = {}
        return StructuredTurn(
            payload=payload,
            usage=TurnUsage(prompt_tokens=10, completion_tokens=10),
        )

    async def complete_structured(
        self, request: Any, schema: dict[str, Any], **kwargs: Any
    ) -> dict[str, Any]:
        raise AssertionError("the wired adapter must call complete_structured_with_usage")


class TestQueueDispatchedRunsAttributeUsage:
    """The composition the run door alone could not pin: daemon → run door.

    The daemon's claim loop hands the queue payload's JSON ``correlation_id``
    — a *string* — straight through ``Runtime.run``, while the adapter feeds
    ``record`` with the agents' id normalised through ``_usage_key``: the run
    door must open and close the run's estimator under that one normalised
    key, or every queue-driven deployment (paa serve, API intake, recovery
    redelivery) files all of its usage as unattributed and reports zero
    reported samples.
    """

    async def test_a_daemon_dispatched_run_attributes_its_samples(
        self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        home = tmp_path / "paa_home_queued"
        home.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv("PAA_HOME", str(home))
        # Pin the hash-embedding fallback for the same reason the daemon
        # suite's queue leg does: the subject is attribution, not the
        # encoder, and a lazy first embed must not race a model load.
        monkeypatch.setattr(
            "paa.storage.vector.embeddings._sentence_transformers_available",
            lambda: False,
        )
        from paa.config import reset_settings_cache

        reset_settings_cache()
        settings = Settings(home=home)
        settings.policy.mode = PermissionMode.AUTO
        settings.sandbox.backend = "subprocess"
        # Non-zero prices so the block's own ``cost_estimation_active`` word
        # is exercised, not just the sample counts.
        settings.cost.prompt_usd_per_mtok = 1.0
        settings.cost.completion_usd_per_mtok = 2.0
        router = _ScriptedUsageRouter()
        rt = await Runtime.build(
            settings,
            model_router=router,
            run_recovery=False,
            enable_optional_backends=True,
        )
        try:
            assert rt.queue is not None, "the dispatch leg's queue substrate is wired"
            assert rt.usage_recorder is not None, "the default model seam carries the feeder"
            # Submit without running: the durable lineage exists and the
            # message waits on ORCHESTRATOR_CORE carrying the correlation id
            # as the JSON string the daemon hands straight through.
            cid = await rt.submit("summarise today's signals")

            daemon = Daemon(rt)
            with structlog.testing.capture_logs() as logs:
                assert await daemon._claim_and_run() == 1

            # The drive was a real one: the lineage reached a terminal phase,
            # and every scripted call it made fed a reported sample.
            projection = await rt.project(cid)
            assert projection.phase is not None and projection.phase.value == "COMMITTED"
            assert len(router.calls) >= 1

            (usage,) = [e for e in logs if e["event"] == "runtime.usage"]
            assert usage["cost_reported_samples"] >= 1, (
                "the queue-dispatched run's usage was attributed to its run: "
                f"the block says {usage}"
            )
            assert usage["cost_estimation_active"] is True
            assert usage["cost_estimated_usd"] > 0
            assert usage["samples_unattributed"] == 0
            # And the run's estimator is gone — the memory bound held for a
            # string-threaded correlation id too.
            assert rt.usage_recorder._estimators == {}
            assert rt.usage_recorder.unattributed_samples == 0
        finally:
            await rt.close()
            reset_settings_cache()


class TestBuildWiring:
    async def test_build_wires_the_recorder_into_the_default_adapter(
        self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The default model seam carries the feeder; prices from settings.cost."""
        home = tmp_path / "paa_home"
        home.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv("PAA_HOME", str(home))
        from paa.config import reset_settings_cache

        reset_settings_cache()
        settings = Settings(home=home)
        settings.sandbox.backend = "subprocess"
        settings.cost.prompt_usd_per_mtok = 1.5
        turn = StructuredTurn(payload={}, usage=None)
        try:
            rt = await Runtime.build(
                settings,
                model_router=_StubRouter(turn),
                run_recovery=False,
                enable_optional_backends=False,
            )
            assert rt.usage_recorder is not None
            assert rt.usage_recorder._prompt_usd_per_mtok == 1.5
        finally:
            await rt.close()
            reset_settings_cache()

    async def test_an_injected_model_adapter_owns_its_own_usage_story(
        self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        home = tmp_path / "paa_home"
        home.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv("PAA_HOME", str(home))
        from paa.config import reset_settings_cache

        reset_settings_cache()
        settings = Settings(home=home)
        settings.sandbox.backend = "subprocess"

        class _ScriptedModel:
            async def complete_structured(
                self, prompt: str, schema: dict[str, Any], **kwargs: Any
            ) -> dict[str, Any]:
                return {"answer": 1}

        rt = await Runtime.build(
            settings,
            model_adapter=_ScriptedModel(),
            run_recovery=False,
            enable_optional_backends=False,
        )
        try:
            assert rt.usage_recorder is None
        finally:
            await rt.close()
            reset_settings_cache()


class TestRunUsageTelemetry:
    def test_reported_usage_is_scoped_to_the_run_and_emitted_as_metrics(self) -> None:
        metrics = MetricsRegistry()
        recorder = TurnUsageRecorder(
            prompt_usd_per_mtok=1.0,
            completion_usd_per_mtok=2.0,
            metrics=metrics,
        )
        cid = uuid.uuid4()
        recorder.attach(cid)
        recorder.record(
            cid,
            TurnUsage(
                prompt_tokens=100,
                completion_tokens=50,
                provider="local",
                model="test-model",
            ),
        )
        recorder.record(
            cid,
            TurnUsage(
                prompt_tokens=20,
                completion_tokens=None,
                provider="frontier",
                model="frontier-model",
                escalated=True,
            ),
        )

        usage = recorder.detach(cid)
        assert usage["reported_prompt_tokens"] == 120
        assert usage["reported_completion_tokens"] == 50
        assert usage["reported_samples"] == 2
        assert usage["partial_samples"] == 1
        assert usage["escalated_calls"] == 1
        assert usage["provider_usage"]["local/test-model"]["prompt_tokens"] == 100
        assert usage["provider_usage"]["frontier/frontier-model"]["escalated_calls"] == 1
        assert metrics.get_counter("model_calls", provider="local", model="test-model") == 1
        assert metrics.get_counter(
            "model_prompt_tokens", provider="frontier", model="frontier-model"
        ) == 20
        assert metrics.get_counter(
            "model_escalations", provider="frontier", model="frontier-model"
        ) == 1

    def test_missing_usage_remains_unknown_and_is_counted(self) -> None:
        metrics = MetricsRegistry()
        recorder = TurnUsageRecorder(metrics=metrics)
        cid = uuid.uuid4()
        recorder.attach(cid)
        recorder.record(cid, None)

        usage = recorder.detach(cid)
        assert usage["reported_samples"] == 0
        assert usage["unreported_samples"] == 1
        assert usage["reported_prompt_tokens"] == 0
        assert usage["reported_completion_tokens"] == 0
        assert metrics.get_counter(
            "model_unreported_calls", provider="unknown", model="unknown"
        ) == 1


    def test_failed_calls_are_not_counted_as_unreported_usage(self) -> None:
        metrics = MetricsRegistry()
        recorder = TurnUsageRecorder(metrics=metrics)
        cid = uuid.uuid4()
        recorder.attach(cid)

        recorder.record_failure(cid)
        usage = recorder.detach(cid)

        assert usage["failed_calls"] == 1
        assert usage["unreported_samples"] == 0
        assert metrics.get_counter(
            "model_failures", provider="unknown", model="unknown"
        ) == 1



    def test_unreported_sample_can_be_attributed_without_fabricating_tokens(self) -> None:
        metrics = MetricsRegistry()
        recorder = TurnUsageRecorder(metrics=metrics)
        cid = uuid.uuid4()
        recorder.attach(cid)

        recorder.record(
            cid,
            TurnUsage(provider="local", model="local-small"),
        )

        usage = recorder.detach(cid)
        provider_usage = usage["provider_usage"]["local/local-small"]
        assert provider_usage["calls"] == 1
        assert provider_usage["unreported_samples"] == 1
        assert provider_usage["prompt_tokens"] == 0
        assert provider_usage["completion_tokens"] == 0
        assert usage["reported_samples"] == 0
        assert usage["unreported_samples"] == 1
        assert metrics.get_counter(
            "model_unreported_calls", provider="local", model="local-small"
        ) == 1



@pytest.mark.parametrize(
    ("usage", "expected"),
    [
        ({}, "not_observed"),
        ({"unreported_samples": 1}, "unreported"),
        ({"failed_calls": 1}, "failed_without_usage"),
        ({"reported_samples": 2}, "complete"),
        ({"reported_samples": 1, "unreported_samples": 1}, "partial"),
        ({"reported_samples": 1, "partial_samples": 1}, "partial"),
        ({"reported_samples": 1, "failed_calls": 1}, "partial"),
    ],
)
def test_token_usage_status_keeps_unknown_and_partial_states_distinct(
    usage: dict[str, int], expected: str
) -> None:
    assert _token_usage_status(usage) == expected
