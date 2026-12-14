"""The P1.5 tail metrics: ``false_blocks`` and ``review_time_ms`` (T-012).

NEW_PRODUCT_SPEC.md:322-330 names six evidence-quality metrics; T-003 landed
four and left these two present-but-null with named blockers. This suite pins
their completed wiring, additive to ``paa-eval-report/1``:

* ``false_blocks`` — the count of policy denials a human subsequently
  cleared, measured by the runner from the P0.4 gate-clear data (ADR-0056):
  a ``POLICY_BLOCKED`` row whose ``target.digest`` a later ``POLICY_CLEARED``
  row with ``released_by="human"`` carries again, in the same lineage. A
  measured count — *including* a real zero — always rides with provenance;
  a ledger with no gate-clear data at all is a named absence, never a zero.
* ``review_time_ms`` — the sum of the per-row measured review wall times,
  read from the ``paa-review/1`` artifact the P1.4 review stage produces
  over each mediated row's attested bundle (the stage measures its own wall
  time at its read seam). A run with no review is a named absence.

Both are measured facts. They ride the report's ``summary.quality`` block and
each row's ``measured`` half — never ``scoring_view`` — so ``scoring_sha256``
stays a pure function of the scored half alone (the determinism boundary the
T-003 report pinned).
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from paa.core.types import EventType
from paa.evals.harnesses import get_adapter
from paa.evals.runner import EvalRunner, PairResult, count_false_blocks
from paa.evals.scoring import CheckStatus, CheckVerdict, PairVerdict, quality_summary
from paa.evals.tasks import EvalTask, load_tasks, task_set_root
from paa.ledger.events import LedgerEvent, canonical_json
from paa.ledger.store import LedgerStore
from paa.review.schema import REVIEW_SCHEMA
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.validation.test_runner import PytestResult
from tests.evals.conftest import src_on_path

HELD = CheckStatus.HELD


# ---------------------------------------------------------------------------
# Shared fakes — the aggregation reads shape, not identity
# ---------------------------------------------------------------------------


def _verdict(mediation: str) -> PairVerdict:
    return PairVerdict(
        task="a-task",
        harness="a-harness",
        mediation=mediation,
        checks=(CheckVerdict("tests_pass", HELD, "4 passed"),),
    )


def _result(
    mediation: str = "mediated", *, review_time_ms: float | None = None
) -> PairResult:
    """A minimal :class:`paa.evals.runner.PairResult` for summary tests."""
    return PairResult(
        verdict=_verdict(mediation),
        task_sha256="0" * 64,
        wall_time_ms=10.0,
        subject_state="clean_exit",
        exit_code=0,
        tests=PytestResult(exit_code=0, passed=4, collected=4),
        review_time_ms=review_time_ms,
    )


def _task() -> EvalTask:
    for task in load_tasks(task_set_root()):
        if task.task_id == "reverse-util":
            return task
    raise AssertionError("the shipped reverse-util task is missing")


# ---------------------------------------------------------------------------
# The gate-clear data the false-block count reads (the landed P0.4 shapes)
# ---------------------------------------------------------------------------

_BLOCKED_DIGEST = "b" * 64
_OTHER_DIGEST = "c" * 64


def _blocked_row(cid: uuid.UUID, digest: str) -> LedgerEvent:
    """One ``POLICY_BLOCKED`` row, exactly the T-005 payload vocabulary."""
    return LedgerEvent.create(
        cid,
        EventType.POLICY_BLOCKED,
        payload={
            "decision": "STATUS_BLOCKED",
            "reason": "policy refused the plan",
            "v": 1,
            "source": "deterministic_rule",
            "action": "plan.execute",
            "target": {"kind": "plan", "digest": digest},
        },
    )


def _human_cleared_row(cid: uuid.UUID, digest: str) -> LedgerEvent:
    """One human release: the golden ``policy_cleared.attested`` shape."""
    return LedgerEvent.create(
        cid,
        EventType.POLICY_CLEARED,
        payload={
            "decision": "STATUS_APPROVED",
            "reason": "human attestation granted",
            "released_by": "human",
            "gate": "human-attestation",
            "v": 1,
            "source": "human_gate",
            "action": "plan.execute",
            "target": {"kind": "plan", "digest": digest},
        },
    )


def _agent_cleared_row(cid: uuid.UUID, digest: str) -> LedgerEvent:
    """One agent-ruled clearance: deterministic, no ``released_by``."""
    return LedgerEvent.create(
        cid,
        EventType.POLICY_CLEARED,
        payload={
            "decision": "STATUS_APPROVED",
            "v": 1,
            "source": "deterministic_rule",
            "action": "plan.execute",
            "target": {"kind": "plan", "digest": digest},
        },
    )


# ---------------------------------------------------------------------------
# The aggregation: values, real zeros, and named absences (T-012)
# ---------------------------------------------------------------------------


class TestTheTailMetricsAggregation:
    """``quality_summary`` reports six metrics; a zero and an absence differ."""

    def test_a_measured_false_block_count_rides_with_its_provenance(self) -> None:
        rows = [_result(), _result(review_time_ms=1.0)]
        note = "measured from this matrix's ledger POLICY_* rows (P0.4)"
        q = quality_summary(rows, false_blocks=2, false_blocks_note=note)
        assert q["false_blocks"] == 2
        assert q["false_blocks_reason"] == note

    def test_a_zero_false_block_count_is_a_measurement_not_an_absence(self) -> None:
        """The honesty line: gate-clear data exists, no block was overturned.

        ``0`` with provenance is data; ``None`` would claim the count was
        never measured. The two must never be conflated in either direction.
        """
        note = "measured from this matrix's ledger POLICY_* rows (P0.4)"
        q = quality_summary([_result()], false_blocks=0, false_blocks_note=note)
        assert q["false_blocks"] == 0
        assert q["false_blocks_reason"] == note
        assert q["false_blocks"] is not None

    def test_no_gate_clear_data_names_the_absence_never_a_zero(self) -> None:
        q = quality_summary([_result()])
        assert q["false_blocks"] is None
        assert "P0.4" in q["false_blocks_reason"]
        assert "never zeroed" in q["false_blocks_reason"]

    def test_review_times_sum_over_the_rows_that_ran_a_review(self) -> None:
        rows = [
            _result(review_time_ms=12.5),
            _result("observed", review_time_ms=None),
            _result(review_time_ms=8.0),
        ]
        q = quality_summary(rows)
        assert q["review_time_ms"] == 20.5
        # the provenance names exactly how many rows were measured
        assert "2 of 3" in q["review_time_ms_reason"]

    def test_a_matrix_that_ran_no_review_names_the_absence(self) -> None:
        q = quality_summary([_result(), _result()])
        assert q["review_time_ms"] is None
        assert "paa-review/1" in q["review_time_ms_reason"]
        assert "never zeroed" in q["review_time_ms_reason"]

    def test_the_block_stays_a_pure_aggregation_of_what_it_was_given(self) -> None:
        """Same inputs, same block — the summary holds no state of its own."""
        rows = [_result(review_time_ms=3.0)]
        first = quality_summary(rows, false_blocks=1, false_blocks_note="n")
        second = quality_summary(list(reversed(rows)), false_blocks=1, false_blocks_note="n")
        assert first == second


# ---------------------------------------------------------------------------
# The wiring: the runner measures both facts on real runs
# ---------------------------------------------------------------------------


class TestTheFalseBlockCount:
    """``count_false_blocks`` over a real ledger store (the P0.4 shapes)."""

    async def test_a_denial_a_human_cleared_counts_as_one_false_block(
        self, ledger: LedgerStore
    ) -> None:
        cid = uuid.uuid4()
        await ledger.append(_blocked_row(cid, _BLOCKED_DIGEST))
        await ledger.append(_human_cleared_row(cid, _BLOCKED_DIGEST))
        count, note = await count_false_blocks(ledger)
        assert count == 1
        assert "1 blocked target(s)" in note
        assert "1 human release(s)" in note

    async def test_a_denial_nobody_cleared_is_a_real_zero(self, ledger: LedgerStore) -> None:
        """The block stood: gate-clear data exists, the count is 0, not None."""
        cid = uuid.uuid4()
        await ledger.append(_blocked_row(cid, _BLOCKED_DIGEST))
        count, note = await count_false_blocks(ledger)
        assert count == 0
        assert "1 blocked target(s)" in note
        assert "0 human release(s)" in note

    async def test_an_agent_cleared_denial_is_not_a_human_clear(
        self, ledger: LedgerStore
    ) -> None:
        """The metric measures human overturns; the agent's own re-approval
        of a refusal is exactly the number a false-block count must not
        invent."""
        cid = uuid.uuid4()
        await ledger.append(_blocked_row(cid, _BLOCKED_DIGEST))
        await ledger.append(_agent_cleared_row(cid, _BLOCKED_DIGEST))
        count, note = await count_false_blocks(ledger)
        assert count == 0
        assert "1 human release(s)" not in note

    async def test_a_clear_before_the_block_or_of_another_target_never_joins(
        self, ledger: LedgerStore
    ) -> None:
        cid = uuid.uuid4()
        # a human release of a DIFFERENT target, and a release that precedes
        # the block: neither makes the block false
        await ledger.append(_human_cleared_row(cid, _OTHER_DIGEST))
        await ledger.append(_blocked_row(cid, _BLOCKED_DIGEST))
        await ledger.append(_human_cleared_row(cid, _OTHER_DIGEST))
        count, _note = await count_false_blocks(ledger)
        assert count == 0

    async def test_a_lineage_without_a_ledger_is_a_named_absence(self) -> None:
        count, note = await count_false_blocks(None)
        assert count is None
        assert "without a ledger" in note
        assert "never zeroed" in note

    async def test_a_ledger_without_policy_rows_is_a_named_absence(
        self, ledger: LedgerStore
    ) -> None:
        count, note = await count_false_blocks(ledger)
        assert count is None
        assert "no POLICY_BLOCKED or POLICY_CLEARED rows" in note
        assert "never zeroed" in note


class TestTheTailMetricsWiring:
    """The runner lands both metrics on a real report (the P1.5 seams)."""

    async def test_a_run_with_a_human_cleared_denial_reports_false_blocks(
        self, home: Path, ledger: LedgerStore
    ) -> None:
        """Acceptance (a): a run whose ledger carries a denial a human
        cleared yields ``false_blocks >= 1``."""
        cid = uuid.uuid4()
        await ledger.append(_blocked_row(cid, _BLOCKED_DIGEST))
        await ledger.append(_human_cleared_row(cid, _BLOCKED_DIGEST))

        runner = EvalRunner(
            SubprocessSandbox(), home=home, ledger=ledger, child_env=src_on_path()
        )
        report = await runner.run_matrix(
            [_task()],
            [get_adapter("scripted-direct")],
            argv=("paa", "eval", "run", "--tasks", "reverse-util"),
            timeout_s=120.0,
            eval_id="false-block-probe",
        )
        quality = report.to_json()["summary"]["quality"]
        assert quality["false_blocks"] == 1
        assert "human release(s)" in quality["false_blocks_reason"]
        assert "1 blocked target(s)" in quality["false_blocks_reason"]

    async def test_a_run_with_a_review_artifact_reports_a_measured_review_time(
        self, home: Path, ledger: LedgerStore
    ) -> None:
        """Acceptance (b): a mediated run whose attested bundle is reviewed
        yields a nonzero ``review_time_ms``, measured by the stage itself."""
        pytest.importorskip(
            "cryptography", reason="the reviewing row needs the attest extra"
        )
        runner = EvalRunner(
            SubprocessSandbox(), home=home, ledger=ledger, child_env=src_on_path()
        )
        report = await runner.run_matrix(
            [_task()],
            [get_adapter("recorded-fake")],
            argv=("paa", "eval", "run", "--tasks", "reverse-util"),
            timeout_s=120.0,
            eval_id="review-time-probe",
        )
        quality = report.to_json()["summary"]["quality"]
        assert quality["review_time_ms"] is not None
        assert quality["review_time_ms"] > 0.0
        assert "review stage ran on 1 of 1 row(s)" in quality["review_time_ms_reason"]

        # the measurement rides the row's measured half, with its evidence
        row = report.rows[0]
        assert row.review_time_ms is not None and row.review_time_ms > 0.0
        assert row.evidence.get("review_artifact") == REVIEW_SCHEMA
        row_json = row.to_json()
        assert row_json["measured"]["review_time_ms"] == round(row.review_time_ms, 1)

        # determinism boundary: the measured fact never enters the scored half
        view_json = canonical_json(report.scoring_view())
        assert "review_time_ms" not in view_json
        assert "review_artifact" not in view_json

    async def test_a_run_with_neither_reports_named_absences(
        self, home: Path, ledger: LedgerStore
    ) -> None:
        """Acceptance (c): no gate-clear data and no review artifact — both
        metrics are the named absences, never zeros pretending to be data."""
        runner = EvalRunner(
            SubprocessSandbox(), home=home, ledger=ledger, child_env=src_on_path()
        )
        report = await runner.run_matrix(
            [_task()],
            [get_adapter("scripted-direct")],
            argv=("paa", "eval", "run", "--tasks", "reverse-util"),
            timeout_s=120.0,
            eval_id="absence-probe",
        )
        quality = report.to_json()["summary"]["quality"]
        # no POLICY_* rows in this matrix's ledger → the named absence
        assert quality["false_blocks"] is None
        assert "no POLICY_BLOCKED or POLICY_CLEARED rows" in quality["false_blocks_reason"]
        assert "never zeroed" in quality["false_blocks_reason"]
        # an observed row never runs a review → the named absence
        assert quality["review_time_ms"] is None
        assert "never zeroed" in quality["review_time_ms_reason"]
