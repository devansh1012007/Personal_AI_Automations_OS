"""The SPAN-to-EVENT correspondence — the claim observability makes.

Why this file exists
--------------------
``docs/plans/2026-11-27-polish-roadmap.md`` §4 row 1 (C5.5) names
observability *validated* as "a real end-to-end pass — a run whose spans
arrive at a collector, asserted against the ledger's own rows. The
assertion target should be the SPAN-to-EVENT correspondence, because that
correspondence is the claim observability makes."

A correspondence is only as good as its direction, and the direction here
is fixed: **the ledger is the truth and the spans are asserted against
it** — never the other way round. The ledger is hash-chained, replayable
and the substrate every other guarantee in this runtime is built on; a
span is a diagnostic aid whose own module rule is that it must never be
able to break the work it observes. A test that asserted the ledger from
the spans would let a telemetry bug rewrite what counts as truth.

So each test reads the ledger's own rows first, then asks whether the
spans agree with what the ledger already said: a lineage that journalled
events has spans carrying its correlation identity; the span tree's
structure (one trace, parents that resolve) does not contradict the
event chain; the span's recorded outcome does not contradict the
ledger's terminal event; and the execution-run row joins the whole way —
``hot_serving_execution_runs.trace_id`` → span → ``correlation_id`` →
the ledger lineage that caused it.

The runtime is real — a full :meth:`Runtime.build` with the integration
suite's scripted model, a real ledger, a real subprocess sandbox and the
real validation engine; no network, no collector. The standalone ring is
the span source here. The OTLP wire proof lives in
``test_otlp_wire.py`` and runs where the ``otel`` extra is installed.

The wiring this file exercises was itself the finding: until the
correspondence row was attempted, no span was ever created and no run row
ever written outside the observability package's own unit tests — the
correspondence was unassertable because the runtime path had no traced
call sites. :meth:`Runtime.run` and the orchestrator's pipeline drive are
those call sites.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from paa.config import Settings, reset_settings_cache
from paa.core.errors import PaaError
from paa.core.types import TERMINAL_EVENTS, EventType, PermissionMode
from paa.ledger.replay import TaskPhase
from paa.observability.tracing import Span, SpanStatus
from paa.pipelines.base import PipelineStatus
from paa.runtime import Runtime

#: The sandbox command the scripted step runs — the same minimal new-file
#: patch the integration conftest uses, so the run reaches a real
#: ``MUTATION_COMMITTED`` through the same mutating-step path a real
#: diff-producing step takes instead of riding an empty artifact to a
#: vacuous pass (the honest validation engine refuses one).
_SUMMARY_PATCH_COMMAND = (
    "import sys; sys.stdout.write('--- /dev/null\\n"
    "+++ b/summary.txt\\n"
    "@@ -0,0 +1 @@\\n"
    "+notes: three items\\n"
    "')"
)


class ScriptedModel:
    """A deterministic ``ModelLike``: a real plan, a real PASS verdict.

    The integration suite's shape (``tests/integration/conftest.py``): one
    instance answers by inspecting the requested schema, so a full
    hydrate → plan → policy → execute → critique → commit sequence runs
    with no model server — and the *wiring*, which is what a
    correspondence test is about, is exercised end to end.
    """

    def __init__(self) -> None:
        self.calls = 0

    async def complete_structured(
        self, prompt: str, schema: dict[str, Any], **kw: Any
    ) -> dict[str, Any]:
        self.calls += 1
        props = schema.get("properties", {})
        if "execution_steps" in props:
            return {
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
        if "verdict" in props:
            return {"verdict": "PASS", "findings": []}
        if "sub_requests" in props:
            return {"modality": "STANDARD", "sub_requests": [prompt], "candidate_agents": []}
        return {}


@pytest.fixture
async def runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Runtime]:
    """A real Runtime on a throwaway home — the api/integration wiring shape."""
    home = tmp_path / "paa_home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    reset_settings_cache()

    settings = Settings(home=home)
    settings.policy.mode = PermissionMode.AUTO
    settings.sandbox.backend = "subprocess"
    rt = await Runtime.build(
        settings,
        model_adapter=ScriptedModel(),
        run_recovery=False,
        enable_optional_backends=False,
    )
    try:
        yield rt
    finally:
        await rt.close()
        reset_settings_cache()


def _spans_for(rt: Runtime, correlation_id: Any) -> list[Span]:
    """The spans a lineage owns, found by the identity they carry.

    Grouping by the ``correlation_id`` attribute — rather than by position
    in the ring, or by trace id alone — is the join the run row makes,
    written as a read: a span belongs to this lineage if and only if it
    says so.
    """
    return [
        s
        for s in rt.tracer.finished_spans
        if s.attributes.get("correlation_id") == str(correlation_id)
    ]


class TestACommittedRun:
    """The correspondence, end to end, on a run that committed."""

    async def test_the_spans_join_the_ledger_lineage_that_journalled(
        self, runtime: Runtime
    ) -> None:
        cid = await runtime.submit("summarise the notes")
        outcome = await runtime.run(cid)

        # -- the ledger first: it is the assertion target ------------------
        assert outcome.phase is TaskPhase.COMMITTED
        events = await runtime.ledger.read_correlation(cid)
        chain = [e.event_type for e in events]
        assert EventType.TASK_REQUESTED in chain
        # The lineage really is terminal, and the ledger says which way:
        # the last event the chain carries is the commit.
        assert chain[-1] is EventType.MUTATION_COMMITTED

        # -- the spans: a lineage that journalled has spans carrying its
        # identity --------------------------------------------------------
        spans = _spans_for(runtime, cid)
        assert {s.name for s in spans} == {"task.run", "task.execute"}
        root = next(s for s in spans if s.name == "task.run")
        drive = next(s for s in spans if s.name == "task.execute")

        # The tree structure does not contradict the event chain: one
        # trace for one run, the drive nested under the door that opened
        # it, and every parent link resolving inside the trace — a parent
        # that points outside would splice another run's work into this
        # lineage's trace.
        assert root.parent_span_id is None
        assert drive.parent_span_id == root.span_id
        assert {s.trace_id for s in spans} == {root.trace_id}
        span_ids = {s.span_id for s in spans}
        assert all(s.parent_span_id in span_ids for s in spans if s.parent_span_id is not None)

        # The recorded outcome does not contradict the ledger's terminal
        # event: a lineage whose chain ends in MUTATION_COMMITTED is a
        # span-OK run, on both spans, with the phase named.
        assert root.status is SpanStatus.OK
        assert drive.status is SpanStatus.OK
        assert root.attributes["outcome.phase"] == TaskPhase.COMMITTED.value

        # -- the run row joins the whole way --------------------------------
        # hot_serving_execution_runs.trace_id -> span -> correlation_id ->
        # the ledger lineage that caused it.
        rows = await runtime.runs.query_runs(correlation_id=cid)
        assert len(rows) == 1
        row = rows[0]
        assert row.trace_id == root.trace_id
        assert row.is_finished
        assert row.exit_code == 0

        joined = runtime.tracer.spans_for_trace(row.trace_id)
        assert joined
        assert all(s.attributes.get("correlation_id") == str(cid) for s in joined)

        # The far end of the join is real: the lineage the row names is
        # the lineage the ledger read above — same rows, same order.
        lineage = await runtime.ledger.read_correlation(row.correlation_id)
        assert [e.event_type for e in lineage] == chain

    async def test_each_run_through_the_door_is_its_own_run_row(
        self, runtime: Runtime
    ) -> None:
        """A run row is the *run's* record, not the task's.

        The trace id is minted per run through :meth:`Runtime.run`, so a
        task driven twice leaves two rows joined to one lineage — and a
        re-drive of an already-terminal task is still a run through the
        door (a read-only one), still recorded, never silently absorbed.
        """
        cid = await runtime.submit("summarise the notes")
        first = await runtime.run(cid)
        assert first.phase is TaskPhase.COMMITTED

        second = await runtime.run(cid)
        assert second.phase is TaskPhase.COMMITTED

        rows = await runtime.runs.query_runs(correlation_id=cid)
        assert len(rows) == 2
        assert len({r.trace_id for r in rows}) == 2

        # Every row's trace id is a trace the ring actually holds, and
        # every span of this lineage belongs to one of them.
        assert {s.trace_id for s in _spans_for(runtime, cid)} == {r.trace_id for r in rows}
        for row in rows:
            assert runtime.tracer.spans_for_trace(row.trace_id)


class TestAFailedRun:
    """The other half: failure recorded on all three records, consistently."""

    async def test_a_refused_dispatch_is_error_on_span_row_and_nothing_in_the_chain(
        self, runtime: Runtime
    ) -> None:
        """The cheapest honest failure that reaches the run door.

        A ``builtin.manager`` task's goal must *be* the JSON
        decomposition; a plain-text goal is refused loudly before the
        orchestrator drives anything. The refusal is the
        correspondence's error half: the ledger journalled a request and
        never reached a terminal event, and the span and the row must say
        the same thing rather than inventing a commit the ledger lacks.
        """
        cid = await runtime.submit("not json at all", pipeline="builtin.manager")

        with pytest.raises(PaaError, match="must be the JSON decomposition"):
            await runtime.run(cid)

        # -- the ledger: requested, never terminal -------------------------
        chain = [e.event_type for e in await runtime.ledger.read_correlation(cid)]
        assert EventType.TASK_REQUESTED in chain
        assert not any(event in TERMINAL_EVENTS for event in chain)

        # -- the span: ERROR, with the failure the row will carry ----------
        spans = _spans_for(runtime, cid)
        # The orchestrator never drove: the door's span is the whole trace.
        assert [s.name for s in spans] == ["task.run"]
        assert spans[0].status is SpanStatus.ERROR
        assert spans[0].attributes["error.type"] == "PaaError"
        assert spans[0].attributes["outcome.phase"] == "FAILED"

        # -- the row: closed, failed, joined by the same trace id ----------
        rows = await runtime.runs.query_runs(correlation_id=cid)
        assert len(rows) == 1
        row = rows[0]
        assert row.trace_id == spans[0].trace_id
        assert row.is_finished
        assert row.exit_code == 1
        assert row.error_detail is not None
        assert "PaaError" in row.error_detail

    async def test_a_folded_failed_composition_is_not_a_clean_success_row(
        self, runtime: Runtime
    ) -> None:
        """A composition that folds to FAILED without raising is a failed row.

        ``run_composition`` returns FAILED and NEEDS_HUMAN results *without
        raising* — the dispatch's ``except``-walk never sees them — so the
        run row used to close with ``exit_code=0`` and the span carried no
        ``outcome.phase`` at all: a failed ``builtin.manager`` composition
        recorded in ``hot_serving_execution_runs`` as a clean success. The
        terminal word on that door is the status enum itself, and only
        COMPLETED closes the row as a success; here the malformed
        decomposition folds to a named FAILED result, and the span and the
        row must say so.
        """
        cid = await runtime.submit(
            json.dumps({"delegations": "must be a list of {pipeline, goal} tables"}),
            pipeline="builtin.manager",
        )

        result = await runtime.run(cid)
        assert result.status is PipelineStatus.FAILED

        # -- the span: the folded failure is named, not blank ---------------
        spans = _spans_for(runtime, cid)
        assert [s.name for s in spans] == ["task.run"]
        assert spans[0].attributes["outcome.phase"] == "failed"

        # -- the row: closed as a failure, joined by the same trace id ------
        rows = await runtime.runs.query_runs(correlation_id=cid)
        assert len(rows) == 1
        row = rows[0]
        assert row.trace_id == spans[0].trace_id
        assert row.is_finished
        assert row.exit_code == 1

    async def test_a_stub_composition_is_not_a_clean_success_row(
        self, runtime: Runtime
    ) -> None:
        """A recorded-not-executed composition closes the row as a failure.

        A well-formed manager decomposition whose every child is served by
        the host's shared stub runner table returns *without raising* —
        the dispatch's except-walk never sees it — and only COMPLETED
        closes the row as a success on this door. The stub's word is the
        host-only ``not_implemented`` (#106): the span names it and the
        run row closes ``exit_code=1``. Before the honest word existed
        the stub reported ``completed`` and this row closed 0 — the exact
        "unexecuted work read as success" the issue names, on the
        run-record door.
        """
        cid = await runtime.submit(
            json.dumps(
                {"delegations": [{"pipeline": "builtin.chat", "goal": "say hi"}]}
            ),
            pipeline="builtin.manager",
        )

        result = await runtime.run(cid)
        assert result.status is PipelineStatus.NOT_IMPLEMENTED

        # -- the span: the aggregate's own honest word ----------------------
        spans = _spans_for(runtime, cid)
        assert [s.name for s in spans] == ["task.run"]
        assert spans[0].attributes["outcome.phase"] == "not_implemented"

        # -- the row: closed as a failure, joined by the same trace id ------
        rows = await runtime.runs.query_runs(correlation_id=cid)
        assert len(rows) == 1
        row = rows[0]
        assert row.trace_id == spans[0].trace_id
        assert row.is_finished
        assert row.exit_code == 1
