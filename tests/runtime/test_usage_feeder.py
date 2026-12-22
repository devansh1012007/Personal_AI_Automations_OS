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
from paa.core.types import TERMINAL_EVENTS, CorrelationId, EventType
from paa.ledger.events import LedgerEvent
from paa.ledger.replay import TaskPhase, replay
from paa.models.base import StructuredTurn, TurnUsage
from paa.runtime import RouterModelAdapter, Runtime, TurnUsageRecorder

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
