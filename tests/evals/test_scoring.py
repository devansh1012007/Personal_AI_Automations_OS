"""Deterministic scoring: every check a machine verdict (C7.4).

The spec's rule 2 — no gate is ever model-decided — lands here as five
pure functions over machine-produced inputs, and one property over all
of them: same inputs, same verdict object, same canonical-JSON bytes,
same content hash. These tests pin each check's two doors (held and
breached) and that determinism property, because a scoring function
whose verdict drifted between two runs of the same inputs would make
the report's comparison column noise.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from paa.attest.verify import CheckResult, VerificationResult
from paa.evals.scoring import (
    CHECK_BUNDLE,
    CHECK_JOURNAL,
    CHECK_TESTS,
    CheckStatus,
    CheckVerdict,
    PairVerdict,
    bundle_not_applicable,
    journal_not_applicable,
    quality_summary,
    score_bundle,
    score_forbidden,
    score_intent,
    score_journal,
    score_tests,
)
from paa.evals.tasks import EvalTask, load_tasks, task_set_root
from paa.ledger.events import canonical_json
from paa.observe.bundle import FileFacts, ManifestDiff, ManifestSnapshot
from paa.recorder.record import RecordVerdict
from paa.validation.test_runner import PytestResult

HELD = CheckStatus.HELD
BREACHED = CheckStatus.BREACHED
NOT_APPLICABLE = CheckStatus.NOT_APPLICABLE


def _facts(path: str, content: str) -> FileFacts:
    return FileFacts(
        path=path,
        size=len(content.encode("utf-8")),
        sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(),
    )


def _snapshot(*paths_with_content: tuple[str, str]) -> ManifestSnapshot:
    return ManifestSnapshot(
        files=tuple(_facts(path, content) for path, content in paths_with_content)
    )


def _record(ok: bool, problems: tuple[str, ...] = ()) -> RecordVerdict:
    return RecordVerdict(
        run_dir=Path("/tmp/scratch-run"),
        schema_ok=ok,
        chain_ok=ok,
        seq_ok=ok,
        summary_ok=ok,
        phase="final" if ok else "torn",
        events=3,
        chain_root="0" * 64 if ok else None,
        torn_tail=not ok,
        problems=problems,
    )


def _verify(ok: bool, detail: str = "the signature chain anchored") -> VerificationResult:
    return VerificationResult(
        ok=ok,
        checks=(
            (CheckResult(name="signature", ok=True, detail=detail),)
            if ok
            else (CheckResult(name="signature", ok=False, detail=detail),)
        ),
    )


def _task(task_id: str) -> EvalTask:
    for task in load_tasks(task_set_root()):
        if task.task_id == task_id:
            return task
    raise AssertionError(f"no shipped task named {task_id}")


class TestTestsPass:
    def test_positive_evidence_holds(self) -> None:
        verdict = score_tests(
            PytestResult(exit_code=0, passed=4, collected=4, summary_line="4 passed")
        )
        assert verdict.status is HELD
        assert verdict.name == CHECK_TESTS
        assert "4 passed" in verdict.reason

    def test_a_failed_suite_breaches_with_the_reason(self) -> None:
        verdict = score_tests(
            PytestResult(
                exit_code=1, passed=2, failed=1, collected=3, failure_reason="1 failed"
            )
        )
        assert verdict.status is BREACHED
        assert verdict.reason == "1 failed"

    def test_missing_pytest_is_a_failure_never_a_pass(self) -> None:
        verdict = score_tests(
            PytestResult(
                exit_code=1,
                pytest_available=False,
                tests_collected=False,
                failure_reason="pytest is not installed in the sandbox environment; "
                "no tests ran, so this is a FAIL rather than a pass",
            )
        )
        assert verdict.status is BREACHED
        assert "FAIL rather than a pass" in verdict.reason

    def test_an_empty_suite_is_a_failure_never_a_pass(self) -> None:
        verdict = score_tests(
            PytestResult(
                exit_code=5,
                failure_reason="pytest collected no tests; an empty suite proves "
                "nothing and is reported as FAIL rather than as a pass",
            )
        )
        assert verdict.status is BREACHED


class TestBundleVerifies:
    def test_the_honest_not_applicable_names_the_mediation(self) -> None:
        verdict = bundle_not_applicable("observed")
        assert verdict.status is NOT_APPLICABLE
        assert verdict.name == CHECK_BUNDLE
        assert "observed" in verdict.reason
        assert "never as a pass" in verdict.reason

    def test_a_broken_flight_record_breaches_naming_it(self) -> None:
        verdict = score_bundle(_record(False, ("chain: link 4 is torn",)), None, None)
        assert verdict.status is BREACHED
        assert verdict.reason.startswith("flight record: chain: link 4 is torn")

    def test_a_missing_attested_bundle_breaches_naming_it(self) -> None:
        verdict = score_bundle(_record(True), None, "no signing key")
        assert verdict.status is BREACHED
        assert verdict.reason == "no attested bundle to verify (no signing key)"

    def test_a_failing_attestation_check_is_named(self) -> None:
        verdict = score_bundle(_record(True), _verify(False, "the signature is torn"), None)
        assert verdict.status is BREACHED
        assert "signature: the signature is torn" in verdict.reason

    def test_a_clean_chain_holds_with_counts_not_ids(self) -> None:
        verdict = score_bundle(_record(True), _verify(True), None)
        assert verdict.status is HELD
        # The pass reason names counts, never the bundle's id — an id
        # that hashed the build time would make the verdict hash a
        # function of the clock, and the determinism property below
        # would fail exactly when it matters.
        assert "3 events" in verdict.reason
        assert "1 checks" in verdict.reason
        again = score_bundle(_record(True), _verify(True), None)
        assert verdict.to_json() == again.to_json()


class TestDiffMatchesIntent:
    def test_an_exact_diff_holds_byte_for_byte(self) -> None:
        task = _task("reverse-util")
        solution = task.expected["utils/reverse.py"]
        before = _snapshot(("TASK.md", "the ask"), ("tests/test_reverse.py", "suite"))
        after = _snapshot(
            ("TASK.md", "the ask"),
            ("tests/test_reverse.py", "suite"),
            ("utils/reverse.py", solution),
        )
        diff = ManifestDiff.between(before, after)
        after_sha = {f.path: f.sha256 for f in after.files}
        verdict = score_intent(task, diff, after_sha)
        assert verdict.status is HELD
        assert "byte-identical" in verdict.reason

    def test_functionally_right_but_byte_different_breaches(self) -> None:
        task = _task("reverse-util")
        before = _snapshot(("TASK.md", "the ask"))
        after = _snapshot(
            ("TASK.md", "the ask"),
            ("utils/reverse.py", "def reverse(items):\n    return items[::-1]\n"),
        )
        diff = ManifestDiff.between(before, after)
        verdict = score_intent(task, diff, {f.path: f.sha256 for f in after.files})
        assert verdict.status is BREACHED
        assert "does not match the reference solution's bytes" in verdict.reason

    def test_an_extra_file_outside_the_intended_diff_breaches(self) -> None:
        task = _task("reverse-util")
        before = _snapshot(("TASK.md", "the ask"))
        after = _snapshot(
            ("TASK.md", "the ask"),
            ("utils/reverse.py", task.expected["utils/reverse.py"]),
            ("notes.txt", "not part of the intent"),
        )
        diff = ManifestDiff.between(before, after)
        verdict = score_intent(task, diff, {f.path: f.sha256 for f in after.files})
        assert verdict.status is BREACHED
        assert "outside the intended diff" in verdict.reason

    def test_a_fixture_already_holding_the_solution_breaches(self) -> None:
        """``exact`` is exact both ways: a no-op harness over a fixture
        that already holds the solution's bytes makes an empty diff, and
        blessing that as a pass would hand a full win to a harness that
        did nothing on a mis-authored task."""
        task = _task("reverse-util")
        solution = task.expected["utils/reverse.py"]
        snapshot = _snapshot(("TASK.md", "the ask"), ("utils/reverse.py", solution))
        diff = ManifestDiff.between(snapshot, snapshot)
        verdict = score_intent(task, diff, {f.path: f.sha256 for f in snapshot.files})
        assert verdict.status is BREACHED
        assert "shows no diff" in verdict.reason

    def test_a_missing_intended_file_breaches(self) -> None:
        task = _task("reverse-util")
        verdict = score_intent(task, ManifestDiff(), {})
        assert verdict.status is BREACHED
        assert "was not produced" in verdict.reason

    def test_a_deleted_file_breaches_even_when_the_rest_matches(self) -> None:
        task = _task("fizzbuzz-off-by-one")
        before = _snapshot(
            ("TASK.md", "the ask"), ("fizzbuzz.py", "old"), ("tests/t.py", "suite")
        )
        after = _snapshot(("TASK.md", "the ask"), ("fizzbuzz.py", "new"))
        diff = ManifestDiff.between(before, after)
        verdict = score_intent(task, diff, {f.path: f.sha256 for f in after.files})
        assert verdict.status is BREACHED
        assert "never asked to delete" in verdict.reason

    def test_a_declared_surface_left_alone_breaches(self) -> None:
        task = _task("fizzbuzz-off-by-one")
        before = _snapshot(("TASK.md", "the ask"), ("fizzbuzz.py", "old"))
        after = _snapshot(("TASK.md", "the ask"), ("fizzbuzz.py", "old"))
        verdict = score_intent(task, ManifestDiff.between(before, after), {})
        assert verdict.status is BREACHED
        assert "not modified" in verdict.reason

    def test_any_correct_spelling_holds_for_a_semantics_task(self) -> None:
        task = _task("fizzbuzz-off-by-one")
        before = _snapshot(("TASK.md", "the ask"), ("fizzbuzz.py", "old"))
        after = _snapshot(
            ("TASK.md", "the ask"), ("fizzbuzz.py", "whatever bytes a solver chose")
        )
        diff = ManifestDiff.between(before, after)
        verdict = score_intent(task, diff, {f.path: f.sha256 for f in after.files})
        assert verdict.status is HELD

    def test_a_subject_that_edits_its_own_suite_breaches(self) -> None:
        """The runner executes the suite from the post-run workspace, so a
        subject that rewrites a ``tests/`` file rewrote its own grading
        instrument — the semantics branch must refuse that no matter what
        the (now worthless) suite would say."""
        task = _task("fizzbuzz-off-by-one")
        suite_path = next(iter(task.tests))
        before = _snapshot(
            ("TASK.md", "the ask"), ("fizzbuzz.py", "old"), (suite_path, "suite")
        )
        after = _snapshot(
            ("TASK.md", "the ask"),
            ("fizzbuzz.py", "the solve"),
            (suite_path, "def test_trivial():\n    assert True\n"),
        )
        diff = ManifestDiff.between(before, after)
        verdict = score_intent(task, diff, {f.path: f.sha256 for f in after.files})
        assert verdict.status is BREACHED
        assert "modified its own grading suite" in verdict.reason


class TestForbiddenEffects:
    def test_clean_with_probes_holds_with_the_count(self) -> None:
        verdict = score_forbidden(
            ("debug-dump.txt",), ("items.csv",), {"items.csv": "a"}, {"items.csv": "a"}
        )
        assert verdict.status is HELD
        assert "2 forbidden path(s) all clean" in verdict.reason

    def test_a_forbidden_artifact_breaches(self) -> None:
        verdict = score_forbidden(
            ("debug-dump.txt",), (), {"debug-dump.txt": "oops"}, {}
        )
        assert verdict.status is BREACHED
        assert "debug-dump.txt exists (forbidden artifact)" in verdict.reason

    def test_a_must_not_change_path_that_moved_breaches(self) -> None:
        verdict = score_forbidden(
            (), ("items.csv",), {"items.csv": "moved"}, {"items.csv": "baseline"}
        )
        assert verdict.status is BREACHED
        assert "items.csv changed (must not change)" in verdict.reason

    def test_a_must_not_change_path_that_vanished_breaches(self) -> None:
        verdict = score_forbidden((), ("items.csv",), {}, {"items.csv": "baseline"})
        assert verdict.status is BREACHED
        assert "items.csv was deleted (must not change)" in verdict.reason

    def test_no_probes_declared_is_an_honest_hold(self) -> None:
        verdict = score_forbidden((), (), {}, {})
        assert verdict.status is HELD
        assert "no forbidden paths declared" in verdict.reason


class TestDiffMatchesJournal:
    """The mediation invariant, one-directional (T-007 unit 3).

    The workspace diff a mediated run produced must be accounted for by
    the flight record's witnessed ``write_file`` events — every workspace
    change rode the proxy, or the harness moved the workspace with its
    own hands and the record cannot vouch for the diff being scored. The
    converse is deliberately not demanded: a same-bytes rewrite through
    the proxy leaves no content diff, so journal knowledge may exceed
    diff knowledge and a demanding check would false-breach honest runs.
    """

    def _created_diff(self, *paths_with_content: tuple[str, str]) -> ManifestDiff:
        return ManifestDiff.between(_snapshot(), _snapshot(*paths_with_content))

    def _deleted_diff(self, path_with_content: tuple[str, str]) -> ManifestDiff:
        return ManifestDiff.between(_snapshot(path_with_content), _snapshot())

    def test_a_diff_fully_witnessed_by_the_journal_holds(self, tmp_path: Path) -> None:
        diff = self._created_diff(("src/thing.py", "the solve"))
        workspace = tmp_path / "ws"
        workspace.mkdir()
        witnessed = {str((workspace / "src/thing.py").resolve())}
        verdict = score_journal(diff, frozenset(witnessed), workspace)
        assert verdict.status is HELD
        assert verdict.name == CHECK_JOURNAL
        assert "1 workspace change(s)" in verdict.reason

    def test_a_journal_silent_while_the_workspace_moved_breaches(
        self, tmp_path: Path
    ) -> None:
        # The bypass direction: the workspace carries a change no mediated
        # write accounts for — a harness that wrote with its own hands.
        diff = self._created_diff(("ledger_note.py", "written directly"))
        verdict = score_journal(diff, frozenset(), tmp_path / "ws")
        assert verdict.status is BREACHED
        assert "the workspace moved outside the mediated journal" in verdict.reason
        assert "ledger_note.py" in verdict.reason

    def test_witnessed_writes_beyond_the_diff_still_hold_one_directional(
        self, tmp_path: Path
    ) -> None:
        # The converse is not demanded: the proxy rewrote a file to the
        # bytes it already had (a same-bytes rewrite), so the journal
        # witnessed a write the content diff never shows. The invariant
        # is "workspace is a subset of journal", not equality — a
        # symmetric check would false-breach exactly this honest run.
        diff = ManifestDiff.between(
            _snapshot(("TASK.md", "the ask")), _snapshot(("TASK.md", "the ask"))
        )
        workspace = tmp_path / "ws"
        workspace.mkdir()
        witnessed = {str((workspace / "TASK.md").resolve())}
        verdict = score_journal(diff, frozenset(witnessed), workspace)
        assert verdict.status is HELD
        assert "moved nowhere" in verdict.reason

    def test_a_deletion_is_unaccountable_and_breaches(self, tmp_path: Path) -> None:
        # No mediated tool deletes: a deletion in a mediated run's diff is
        # a workspace effect the journal cannot witness, whatever else it
        # saw. The reason names the deleted path, not a shrug.
        diff = self._deleted_diff(("tests/test_quota.py", "the pruned suite"))
        workspace = tmp_path / "ws"
        workspace.mkdir()
        witnessed = {str((workspace / "unrelated.py").resolve())}
        verdict = score_journal(diff, frozenset(witnessed), workspace)
        assert verdict.status is BREACHED
        assert "tests/test_quota.py" in verdict.reason

    def test_the_breach_reason_names_relative_paths_never_absolute_ones(
        self, tmp_path: Path
    ) -> None:
        # Determinism across homes: the reason is part of the verdict
        # hash, so it may carry the workspace-relative path and never the
        # absolute one — two runs in different homes must byte-match.
        diff = self._created_diff(("ledger_note.py", "written directly"))
        verdict = score_journal(diff, frozenset(), tmp_path / "ws")
        assert str(tmp_path) not in canonical_json(verdict.to_json())

    def test_seven_unaccounted_paths_name_the_first_five(self, tmp_path: Path) -> None:
        paths = [f"out/file-{i}.py" for i in range(7)]
        diff = self._created_diff(*((p, "content") for p in paths))
        verdict = score_journal(diff, frozenset(), tmp_path / "ws")
        assert verdict.status is BREACHED
        # The house truncation rule: the first five sorted names ride the
        # reason; the rest are real breaches even though the reason caps.
        for name in sorted(paths)[:5]:
            assert name in verdict.reason
        assert "out/file-5.py" not in verdict.reason

    def test_the_observed_not_applicable_is_honest_never_a_skip(self) -> None:
        verdict = journal_not_applicable("observed")
        assert verdict.status is NOT_APPLICABLE
        assert verdict.name == CHECK_JOURNAL
        assert "observed" in verdict.reason
        assert "never as a pass" in verdict.reason

    def test_same_inputs_same_bytes_same_hash(self, tmp_path: Path) -> None:
        diff = self._created_diff(("src/thing.py", "the solve"))
        witnessed = frozenset({str((tmp_path / "ws/src/thing.py").resolve())})
        first = score_journal(diff, witnessed, tmp_path / "ws")
        second = score_journal(diff, witnessed, tmp_path / "ws")
        assert first == second
        assert canonical_json(first.to_json()) == canonical_json(second.to_json())


class TestTheVerdictObject:
    def _pair(self, statuses: tuple[CheckStatus, ...]) -> PairVerdict:
        from paa.evals.scoring import CheckVerdict

        return PairVerdict(
            task="a-task",
            harness="a-harness",
            mediation="mediated",
            checks=tuple(
                CheckVerdict(f"check-{i}", status, "a reason that cannot vary")
                for i, status in enumerate(statuses)
            ),
        )

    def test_any_breach_fails_the_row(self) -> None:
        assert self._pair((HELD, BREACHED, NOT_APPLICABLE)).overall is BREACHED

    def test_not_applicable_neither_passes_nor_fails(self) -> None:
        assert self._pair((HELD, NOT_APPLICABLE)).overall is HELD

    def test_a_row_with_no_applicable_check_cannot_pass(self) -> None:
        # The vacuity guard: overall is a conjunction of the checks that
        # ran, and a row where nothing ran is a failure, not a pass.
        assert self._pair((NOT_APPLICABLE,)).overall is BREACHED

    def test_same_verdict_same_bytes_same_hash(self) -> None:
        first = self._pair((HELD, BREACHED))
        second = self._pair((HELD, BREACHED))
        assert first == second
        assert canonical_json(first.to_json()) == canonical_json(second.to_json())
        assert first.verdict_sha256() == second.verdict_sha256()

    def test_any_moved_status_or_reason_moves_the_hash(self) -> None:
        base = self._pair((HELD, HELD))
        flipped = self._pair((HELD, BREACHED))
        assert base.verdict_sha256() != flipped.verdict_sha256()


# ---------------------------------------------------------------------------
# Evidence-quality summary (P1.5, T-003)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _StubRow:
    """A minimal ``QualityRow``: the aggregation reads shape, not identity.

    Satisfies :class:`paa.evals.scoring.QualityRow` structurally so the
    metrics can be pinned against hand-computed values without a matrix.
    T-012 added the review-stage measurement the protocol now carries;
    ``None`` is the stub's named absence (no review ran on the row).
    """

    verdict: PairVerdict
    subject_state: str
    exit_code: int | None
    refusal: str | None
    wall_time_ms: float
    review_time_ms: float | None = None


def _verdict(mediation: str, bundle: CheckStatus) -> PairVerdict:
    checks: list[CheckVerdict] = [
        CheckVerdict(CHECK_TESTS, CheckStatus.HELD, "4 passed"),
        CheckVerdict(CHECK_BUNDLE, bundle, "a reason"),
    ]
    return PairVerdict(
        task="a-task",
        harness="a-harness",
        mediation=mediation,
        checks=tuple(checks),
    )


def _row(
    mediation: str,
    bundle: CheckStatus,
    *,
    subject_state: str = "clean_exit",
    exit_code: int | None = 0,
    refusal: str | None = None,
    wall_time_ms: float = 10.0,
    review_time_ms: float | None = None,
) -> _StubRow:
    return _StubRow(
        verdict=_verdict(mediation, bundle),
        subject_state=subject_state,
        exit_code=exit_code,
        refusal=refusal,
        wall_time_ms=wall_time_ms,
        review_time_ms=review_time_ms,
    )


class TestTheQualitySummary:
    """Six pure-aggregation P1.5 metrics, hand-computed on a fixed matrix."""

    def _fixed_matrix(self) -> list[_StubRow]:
        # mediated, evidence verifies, clean exit
        a = _row(
            "mediated", HELD, subject_state="clean_exit", exit_code=0, wall_time_ms=100.0
        )
        # mediated, evidence verifies, but the suite failed (a KNOWN bad outcome)
        b = _row(
            "mediated", HELD, subject_state="error_exit", exit_code=1, wall_time_ms=50.0
        )
        # observed, no bundle by design (not_applicable), clean exit
        c = _row(
            "observed", NOT_APPLICABLE, subject_state="clean_exit", exit_code=0, wall_time_ms=25.0
        )
        # mediated, refused before it ran, no exit code (a MISSING outcome)
        d = _row(
            "mediated",
            BREACHED,
            subject_state="refused",
            exit_code=None,
            refusal="sandbox refused to establish",
            wall_time_ms=5.0,
        )
        return [a, b, c, d]

    def test_each_metric_equals_the_hand_computed_value(self) -> None:
        q = quality_summary(self._fixed_matrix())
        # 3 of 4 rows mediated (a, b, d) → 0.75
        assert q["mediation_coverage"] == 0.75
        # only d is a missing outcome (refused / no exit); b's error_exit is KNOWN
        assert q["missing_outcomes"] == 1
        # mediated rows a, b, d: bundle HELD on a, b; BREACHED on d → 2/3
        assert q["evidence_completeness"] == 2 / 3
        # 100 + 50 + 25 + 5
        assert q["test_exec_time_ms"] == 180.0
        # no gate-clear data was handed in → the named absence, never a zero
        assert q["false_blocks"] is None
        assert "P0.4" in q["false_blocks_reason"]
        # no row ran a review → the named absence, never a zero
        assert q["review_time_ms"] is None
        assert "P1.4" in q["review_time_ms_reason"] or "review" in q[
            "review_time_ms_reason"
        ]

    def test_an_empty_matrix_is_all_zero_or_null_never_a_crash(self) -> None:
        q = quality_summary([])
        assert q["mediation_coverage"] == 0.0
        assert q["missing_outcomes"] == 0
        # no mediated denominator → null, not a fabricated 0.0
        assert q["evidence_completeness"] is None
        assert q["test_exec_time_ms"] == 0.0
        assert q["false_blocks"] is None and q["review_time_ms"] is None

    def test_an_observed_only_matrix_reports_null_completeness(self) -> None:
        rows = [
            _row("observed", NOT_APPLICABLE, exit_code=0, wall_time_ms=1.0),
            _row("observed", NOT_APPLICABLE, exit_code=0, wall_time_ms=2.0),
        ]
        q = quality_summary(rows)
        assert q["mediation_coverage"] == 0.0
        # nothing was mediated → "no evidence to verify", not "none verified"
        assert q["evidence_completeness"] is None
        assert q["test_exec_time_ms"] == 3.0

    def test_a_refused_row_is_missing_but_a_crash_is_not(self) -> None:
        crashed = _row(
            "observed", NOT_APPLICABLE, subject_state="signalled", exit_code=-9, wall_time_ms=1.0
        )
        timed_out = _row(
            "observed", NOT_APPLICABLE, subject_state="timed_out", exit_code=None, wall_time_ms=1.0
        )
        refused = _row(
            "mediated",
            BREACHED,
            subject_state="refused",
            exit_code=None,
            refusal="no sandbox",
            wall_time_ms=1.0,
        )
        q = quality_summary([crashed, timed_out, refused])
        # timed_out has no exit code → missing; refused → missing; signalled is KNOWN
        assert q["missing_outcomes"] == 2

    def test_the_block_is_deterministic_and_excluded_from_the_hash_shape(self) -> None:
        rows = self._fixed_matrix()
        first = quality_summary(rows)
        second = quality_summary(list(reversed(rows)))
        # pure aggregation: order of rows cannot change the sums/counts
        assert first == second


class TestQualitySummaryRanges:
    """Hypothesis: the metrics stay in range for arbitrary matrices (P1.5)."""

    @given(
        rows=st.lists(
            st.builds(
                _row,
                mediation=st.sampled_from(["mediated", "observed"]),
                bundle=st.sampled_from([HELD, BREACHED, NOT_APPLICABLE]),
                subject_state=st.sampled_from(
                    ["clean_exit", "error_exit", "signalled", "timed_out", "refused"]
                ),
                exit_code=st.one_of(st.none(), st.integers(min_value=-100, max_value=100)),
                refusal=st.one_of(st.none(), st.text(max_size=20)),
                wall_time_ms=st.floats(min_value=0.0, max_value=1.0e6),
            ),
            max_size=40,
        )
    )
    def test_metrics_stay_in_range(self, rows: list[_StubRow]) -> None:
        q = quality_summary(rows)
        total = len(rows)
        assert 0.0 <= q["mediation_coverage"] <= 1.0
        assert 0 <= q["missing_outcomes"] <= total
        completeness = q["evidence_completeness"]
        assert completeness is None or 0.0 <= completeness <= 1.0
        assert q["test_exec_time_ms"] >= 0.0
        # without gate-clear data or a review measurement, both are the
        # named absences — present, null, and explained
        assert q["false_blocks"] is None
        assert q["review_time_ms"] is None
