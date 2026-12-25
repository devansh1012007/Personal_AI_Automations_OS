"""The eval runner — task x harness, scored deterministically, journalled (C7.4).

One pair (one task, one harness) runs in an isolated workspace under
``PAA_HOME/eval/<eval-id>/`` and is scored by :mod:`paa.evals.scoring`;
a matrix of pairs becomes an :class:`EvalReport` — canonical JSON under
the run dir plus the Rich table the CLI prints. The sequencing per pair:

1. lay the task's fixture and suite into a fresh workspace, and snapshot
   the manifest (the scoring baseline — the only bytes the
   forbidden-effects probe will compare against);
2. run the harness the adapter named, under the mediation the adapter
   declared — a ``mediated`` adapter under
   :class:`~paa.recorder.core.RecorderCore` (flight record, MCP policy
   proxy, observe bundle, attested bundle), an ``observed`` adapter under
   :class:`~paa.observe.observer.ObserverCore` (the T1 floor, nothing
   more). The runner enforces the mode structurally, so the report's
   mediation label is a fact about how the pair ran, not a claim;
3. snapshot the manifest again and score the workspace checks (intent,
   forbidden effects, and — for a mediated pair — the journal
   reconciliation against the flight record's witnessed writes) —
   **before** the suite runs, because the suite is a scoring instrument
   and must not perturb the subject;
4. run the task's own pytest suite (the ``tests_pass`` check, by the
   validation engine's own :class:`~paa.validation.test_runner.PytestRunner`);
5. for a mediated pair, verify the flight record and the attested bundle
   with the reviewer's own verifiers; for an observed pair, report the
   bundle check as not applicable — stated, never scored as a pass;
6. journal one ``PIPELINE_RUN_COMPLETED`` row on the matrix's ledger
   lineage, carrying the verdict's and the task's content hashes.

Why the ledger row reuses ``PIPELINE_RUN_COMPLETED`` rather than minting
an eval-specific ``EventType``: the run-completion audit vocabulary is
the tree's existing home for "a journalled run that is not a task" —
``builtin.observe`` (C7.1) already journals arbitrary-CLI runs through
it — and, load-bearingly, the recovery sweep's pipeline-lineage
exemption (:func:`paa.ledger.recovery._is_pipeline_only_lineage`) keeps
an eval-only lineage from being re-queued as phantom task work on every
boot. A dedicated ``EVAL_*`` member would need the same exemption
welded into a package this task does not own; the reuse keeps the
corpus rows phase-inert, sweep-exempt and queryable now, with the eval
identity carried in the payload (``metrics.task`` / ``metrics.harness``
/ the ``eval:<task>:<harness>`` discriminator), and a dedicated
vocabulary stays a cheap follow-up if the corpus outgrows sharing one.

The report's determinism boundary, stated once: every scoring fact —
task, harness, mediation, check verdicts, overall, both content hashes,
the reproduction argv — is a pure function of the inputs, pinned by
``scoring_sha256`` and byte-identical across re-runs. The measured
facts (wall time, run ids, evidence paths, and the declared pin block:
harness version, model/provider/system) ride beside them under each
row's ``measured`` key and are excluded from the hash, because a
measurement that could not vary would not be one — and the same is
true of *declared* provenance: the same inputs must score identically
whether the operator ran them on one machine or another, so the pins
ride ``measured.pin`` and never enter the scored half.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from paa.attest.verify import verify_bundle
from paa.core.errors import PaaError
from paa.core.types import EventType, new_correlation_id
from paa.evals.harnesses import HarnessAdapter, version_in_range
from paa.evals.scoring import (
    CHECK_BUNDLE,
    CHECK_JOURNAL,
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
from paa.evals.tasks import EvalError, EvalTask
from paa.ledger.events import LedgerEvent, canonical_json
from paa.ledger.repo_policy import (
    RUNTIME_EVIDENCE_TIER,
    discover_repo_policy,
    enforce_run_boundary,
)
from paa.ledger.store import LedgerStore
from paa.observe.bundle import ManifestDiff, snapshot_manifest
from paa.observe.observer import ObserverCore
from paa.recorder.core import PolicySpec, RecorderCore
from paa.recorder.record import RecordError, RunRecord, verify_record
from paa.review.model import ReviewRefused, from_attested_bundle
from paa.review.schema import REVIEW_SCHEMA
from paa.sandbox.base import Sandbox
from paa.validation.test_runner import PytestResult, PytestRunner

__all__ = [
    "EVAL_POLICY",
    "REPORT_SCHEMA",
    "EvalReport",
    "EvalRunner",
    "PairResult",
    "count_false_blocks",
    "eval_ledger_row",
]

#: The report format's identity. Additive changes only within ``/1``.
REPORT_SCHEMA = "paa-eval-report/1"

#: The policy a mediated eval pair runs under. ``accept_edits`` auto-
#: allows the file tools (the shipped harness's whole surface); reads
#: are pre-allowed explicitly; ``bash`` is left to the ask default, which
#: an unattended proxy resolves to a recorded denial — a harness that
#: needs commands gets a policy that names them, never a quiet allow.
EVAL_POLICY = PolicySpec(mode="accept_edits", allow=("read_file",))

#: An eval id is one path component under ``home/eval/``: letters, digits,
#: dots, underscores, hyphens — no separators, no parent segments, no drive
#: letters. The explicit ``.``/``..`` refusal matters because ``Path.name``
#: cannot catch them (``Path("..").name == ".."``), which is exactly the
#: jail-safety hole the check exists to close.
_EVAL_ID_RE = re.compile(r"[A-Za-z0-9._-]+")

#: The declared provenance a pair records, and the operator env each fact
#: is read from (repo-owned names, the ``PAA_EVAL_HARNESS_BIN`` precedent):
#: which harness version, model, provider and system actually ran. The
#: runner is the wrong place to *know* these — the operator/CI is the only
#: party that does — so the runner records what is declared, verbatim,
#: into the measured half. An unset variable is an empty string: honestly
#: unrecorded, never omitted, never faked.
_PIN_ENV_KEYS: dict[str, str] = {
    "harness_version": "PAA_EVAL_PIN_HARNESS_VERSION",
    "model": "PAA_EVAL_PIN_MODEL",
    "provider": "PAA_EVAL_PIN_PROVIDER",
    "system": "PAA_EVAL_PIN_SYSTEM",
}


# ---------------------------------------------------------------------------
# The P1.5 false-block count, from the P0.4 gate-clear data (T-012)
# ---------------------------------------------------------------------------


#: The floor of the bounded ledger scan the false-block count runs over:
#: ``events_since`` is a time-ranged scan, so "all history" is the epoch,
#: timezone-attached (the store refuses naive datetimes).
_SCAN_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

#: The scan's row budget. The count is a bounded read, not an unbounded
#: one; a scan that hits the budget says so in its provenance note instead
#: of presenting a truncated window as the whole truth.
_FALSE_BLOCK_SCAN_LIMIT = 50_000


def _target_digest(payload: Mapping[str, Any]) -> str | None:
    """The digest a POLICY payload's ``target`` names, when it names one.

    The P0.4 payload vocabulary carries the decision's subject as
    ``target`` — a plan carries ``{kind: "plan", digest: …}``, a task
    admission carries ``{kind: "task", correlation_id: …}``. Only a digest
    can join a block to a later clearance (the digest is the content
    address of the very plan that was refused), so digest-less targets
    (task admissions, legacy rows) are observed but never joined.
    """
    target = payload.get("target")
    if not isinstance(target, Mapping):
        return None
    digest = target.get("digest")
    return digest if isinstance(digest, str) and digest else None


async def count_false_blocks(ledger: LedgerStore | None) -> tuple[int | None, str]:
    """The P1.5 false-block count, measured from the P0.4 gate-clear data.

    A false block is a policy denial a human subsequently cleared: a
    ``POLICY_BLOCKED`` row whose target digest a later ``POLICY_CLEARED``
    row — in the same lineage, ``released_by="human"`` — carries again.
    Both halves of that join ride the ledger vocabulary T-005 landed
    (ADR-0056): the denial's payload names its subject
    (``target.digest``), and the human's release names both the subject
    and who released it (``released_by``). A clearance an *agent* ruled
    (``source: "deterministic_rule"``, no ``released_by``) never counts:
    the metric measures human overturns of machine denials, so a machine
    re-approval of its own refusal would be the metric lying to itself.

    Three honest outcomes:

    * ``(None, <absence>)`` — no ledger was wired, or the ledger carries
      no ``POLICY_*`` rows at all: there is no gate-clear data, and the
      returned note says so. An absent count is never zeroed.
    * ``(0, <provenance>)`` — gate-clear data exists and no blocked target
      was released by a human: a real zero with its evidence counted.
    * ``(N > 0, <provenance>)`` — N blocked targets were human-cleared.

    The scan is bounded (:data:`_FALSE_BLOCK_SCAN_LIMIT`); a cut is named
    in the note rather than presented as the whole truth.
    """
    if ledger is None:
        return None, (
            "not measured: this matrix ran without a ledger, so no P0.4 "
            "gate-clear data exists to count — a false block is a policy "
            "denial a human later cleared, and the absence is stated, "
            "never zeroed"
        )
    events = await ledger.events_since(
        _SCAN_EPOCH,
        event_types=(EventType.POLICY_BLOCKED, EventType.POLICY_CLEARED),
        limit=_FALSE_BLOCK_SCAN_LIMIT,
    )
    if not events:
        return None, (
            "not measured: this matrix's ledger carries no POLICY_BLOCKED or "
            "POLICY_CLEARED rows, so there is no P0.4 gate-clear data to "
            "count — a false block is a policy denial a human later "
            "cleared, and the absence is stated, never zeroed"
        )

    # One ordered pass, ascending sequence (the scan's order): a blocked
    # target digest is remembered per lineage, and a human release of that
    # same digest releases it exactly once. The ``dict``-as-ordered-set
    # keeps (lineage, digest) pairs distinct across redeliveries.
    blocked: dict[tuple[str, str], None] = {}
    blocked_targets = 0
    human_releases = 0
    false_blocks = 0
    for event in events:
        digest = _target_digest(event.payload)
        if event.event_type is EventType.POLICY_BLOCKED:
            if digest is not None:
                blocked_targets += 1
                blocked[(str(event.correlation_id), digest)] = None
            continue
        if event.payload.get("released_by") != "human":
            continue
        human_releases += 1
        if digest is None:
            continue
        key = (str(event.correlation_id), digest)
        if key in blocked:
            false_blocks += 1
            del blocked[key]

    note = (
        "measured from this matrix's ledger POLICY_* rows (P0.4 gate-clear "
        f"data): {blocked_targets} blocked target(s), {human_releases} human "
        "release(s); a false block is a POLICY_BLOCKED target digest a later "
        "POLICY_CLEARED (released_by=human) released in the same lineage"
    )
    if len(events) >= _FALSE_BLOCK_SCAN_LIMIT:
        note += f"; the scan was cut at {_FALSE_BLOCK_SCAN_LIMIT} rows"
    return false_blocks, note


def _read_pin(adapter: HarnessAdapter) -> dict[str, str]:
    """The pair's declared pin block, read fresh per pair.

    The adapter's declared version range rides beside the declared facts
    so the row self-documents the contract it ran under. The block lands
    in ``measured.pin`` and nowhere near the scored half — see the
    module docstring's determinism boundary.
    """
    pin = {key: os.environ.get(env, "") for key, env in _PIN_ENV_KEYS.items()}
    pin["harness_version_range"] = adapter.version_range
    return pin


def _check_pinned_version(pin: dict[str, str], adapter: HarnessAdapter) -> None:
    """Refuse a pinned harness version the adapter never promised.

    The one scored fact the pins carry is the *contract*: an operator who
    declares a harness version on an adapter that declares a supported
    range gets the registry's own parser applied (one grammar, two call
    sites, no drift), and a version outside the range — or one the
    grammar cannot read at all — refuses the pair *before any spawn*. The
    refusal is the runner's existing scored-refusal semantics (a row, a
    recorded reason, never a crash), which is exactly right: a run
    outside the declared contract is a refusal, not a row wearing
    provenance its adapter never promised.
    """
    declared = pin.get("harness_version", "")
    if not declared or not adapter.claims_version_support:
        # Nothing declared, or no declared contract: no gate to apply.
        return
    try:
        supported = version_in_range(declared, adapter.version_range)
    except ValueError as exc:
        raise EvalError(
            f"the pinned harness version {declared!r} could not be parsed as an "
            f"X.Y.Z version ({exc}) — the adapter's contract is "
            f"{adapter.version_range!r}, and the gate refuses rather than guesses"
        ) from exc
    if not supported:
        raise EvalError(
            f"the pinned harness version {declared!r} is outside the adapter's "
            f"declared supported range {adapter.version_range!r} — a run outside "
            "the declared contract is a refusal, not a row wearing provenance "
            "its adapter never promised"
        )


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _witnessed_writes(record_run_dir: Path) -> frozenset[str]:
    """The absolute paths a mediated run's journal witnessed writes land on.

    The proxy journals one ``tool_result`` per executed call, and the
    file tools resolve every target through the workspace jail before
    anything touches disk, so a successful ``write_file`` event's
    recorded ``path`` is the fully-resolved absolute target — the
    record's own word that exactly those bytes were mediated. Only
    *executed* writes count: a policy denial or a jail refusal produced
    no workspace effect, and counting one would let a bypass hide
    behind a refused row.
    """
    witnessed: set[str] = set()
    for event in RunRecord(record_run_dir).events():
        if event.get("kind") != "tool_result":
            continue
        data = event.get("data") or {}
        if data.get("tool") != "write_file" or data.get("ok") is not True:
            continue
        path = data.get("path")
        if isinstance(path, str) and path:
            witnessed.add(path)
    return frozenset(witnessed)


@dataclass(slots=True)
class PairResult:
    """One pair's scored outcome, plus the measured facts beside it."""

    verdict: PairVerdict
    task_sha256: str
    wall_time_ms: float
    subject_state: str
    exit_code: int | None
    tests: PytestResult
    evidence: dict[str, str] = field(default_factory=dict)
    refusal: str | None = None
    pin: dict[str, str] = field(default_factory=dict)
    # T-012: the P1.4 review stage's own measured wall time over this
    # row's attested bundle, when a review ran on it. ``None`` is the
    # named absence — no bundle, or the stage refused (the refusal is on
    # the row's evidence) — never a zero standing in for a measurement.
    review_time_ms: float | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            **self.verdict.to_json(),
            "task_sha256": self.task_sha256,
            "verdict_sha256": self.verdict.verdict_sha256(),
            "measured": {
                "wall_time_ms": round(self.wall_time_ms, 1),
                "subject_state": self.subject_state,
                "exit_code": self.exit_code,
                "refusal": self.refusal,
                "tests": {
                    "passed": self.tests.passed,
                    "failed": self.tests.failed,
                    "errors": self.tests.errors,
                    "skipped": self.tests.skipped,
                    "collected": self.tests.collected,
                },
                "evidence": dict(self.evidence),
                # The declared pin block: P0.5's harness-version and
                # model/provider/system provenance, recorded verbatim.
                # It lives in the measured half by construction —
                # scoring_view drops ``measured`` wholesale, so the same
                # inputs score identically under different pins and the
                # exclusion needs zero new exclusion logic.
                "pin": dict(self.pin),
                # T-012: the review stage's measured cost, when it ran.
                # A measured fact rides the measured half, never the
                # scored one — same boundary as ``wall_time_ms``.
                "review_time_ms": (
                    round(self.review_time_ms, 1)
                    if self.review_time_ms is not None
                    else None
                ),
            },
        }


@dataclass(slots=True)
class EvalReport:
    """A matrix run's report: the rows, the summary, the reproduction line."""

    eval_id: str
    correlation_id: uuid.UUID
    argv: tuple[str, ...]
    rows: list[PairResult]
    report_dir: Path | None = None
    # T-012: the matrix-level P1.5 false-block count, measured by the
    # runner from the P0.4 gate-clear data (:func:`count_false_blocks`)
    # and handed to ``quality_summary`` beside the rows — the rows carry
    # per-pair facts, and this one is a fact about the ledger the matrix
    # ran under. ``None`` is the named absence (no gate-clear data).
    false_blocks: int | None = None
    false_blocks_note: str | None = None

    @property
    def report_path(self) -> Path | None:
        """Where :meth:`EvalRunner.run_matrix` wrote this report, if it did."""
        if self.report_dir is None:
            return None
        return self.report_dir / "report.json"

    @property
    def reproduce(self) -> str:
        return " ".join(shlex.quote(part) for part in self.argv)

    def scoring_view(self) -> dict[str, Any]:
        """The deterministic half of the report: everything but measurement.

        Dropping ``eval_id``/``created_at`` and each row's ``measured``
        block leaves a pure function of the invocation and the task set
        — the bytes the determinism guarantee is about.
        """
        return {
            "schema": REPORT_SCHEMA,
            "reproduce": self.reproduce,
            "rows": [
                {
                    "task": row.verdict.task,
                    "harness": row.verdict.harness,
                    "mediation": row.verdict.mediation,
                    "checks": row.verdict.to_json()["checks"],
                    "overall": row.verdict.overall,
                    "verdict_sha256": row.verdict.verdict_sha256(),
                    "task_sha256": row.task_sha256,
                }
                for row in self.rows
            ],
            "summary": self._summary(),
        }

    def _summary(self) -> dict[str, Any]:
        by_harness: dict[str, dict[str, int]] = {}
        for row in self.rows:
            bucket = by_harness.setdefault(
                row.verdict.harness, {"passed": 0, "failed": 0}
            )
            bucket["passed" if row.verdict.overall is CheckStatus.HELD else "failed"] += 1
        return {
            "rows": len(self.rows),
            "passed": sum(1 for r in self.rows if r.verdict.overall is CheckStatus.HELD),
            "failed": sum(1 for r in self.rows if r.verdict.overall is not CheckStatus.HELD),
            "by_harness": by_harness,
        }

    def scoring_sha256(self) -> str:
        return hashlib.sha256(
            canonical_json(self.scoring_view()).encode("utf-8")
        ).hexdigest()

    def to_json(self) -> dict[str, Any]:
        return {
            "schema": REPORT_SCHEMA,
            "eval_id": self.eval_id,
            "correlation_id": str(self.correlation_id),
            "created_at": _utc_now_iso(),
            "reproduce": self.reproduce,
            "rows": [row.to_json() for row in self.rows],
            # The P1.5 evidence-quality block rides to_json's summary ONLY,
            # never scoring_view()/._summary(): its test_exec_time_ms is a
            # measured wall-time sum (and the null-metric reasons say the
            # word "measured"), and a measurement inside the deterministic
            # half would make scoring_sha256 a function of the clock — the
            # boundary the T-003 report pinned when it deferred this wire.
            "summary": {
                **self._summary(),
                "quality": quality_summary(
                    self.rows,
                    false_blocks=self.false_blocks,
                    false_blocks_note=self.false_blocks_note,
                ),
            },
            "scoring_sha256": self.scoring_sha256(),
        }

    def write(self, path: Path) -> None:
        """Write the canonical report, atomically (sorted keys, indented)."""
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(
            json.dumps(self.to_json(), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        tmp.replace(path)


def eval_ledger_row(
    correlation_id: uuid.UUID,
    eval_id: str,
    task: EvalTask,
    adapter: HarnessAdapter,
    result: PairResult,
) -> LedgerEvent:
    """One pair's corpus row: a ``v=1`` ``PIPELINE_RUN_COMPLETED`` event.

    The matrix's correlation is the lineage and the pair is the
    discriminator (``eval:<task>:<harness>``), so one matrix appends
    exactly one row per pair, a redelivered append dedupes, and a
    re-run is a new correlation — never a second row answering to the
    first run's identity. The event type is the run-completion audit
    vocabulary rather than a new ``EventType`` member for the reasons
    the module docstring gives; the eval identity rides the payload.

    Payload discipline (ADR-0046) holds exactly: ``v`` first, and no
    free text anywhere — check *reasons* never enter the row, only the
    verdict's content hash, which covers them; the names are the task's
    and the adapter's registered ids; the statuses are the check
    vocabulary's own three strings. A row is small by construction and
    stays under the blob threshold, so the corpus stays queryable in
    one place.
    """
    payload: dict[str, Any] = {
        "v": 1,
        "run_id": eval_id,
        "status": result.verdict.overall.value,
        "metrics": {
            "kind": "eval",
            "task": task.task_id,
            "harness": adapter.harness_id,
            "mediation": adapter.mediation,
            "task_sha256": result.task_sha256,
            "verdict_sha256": result.verdict.verdict_sha256(),
            "checks": {c.name: c.status.value for c in result.verdict.checks},
        },
    }
    return LedgerEvent.create(
        correlation_id,
        EventType.PIPELINE_RUN_COMPLETED,
        attempt=0,
        discriminator=f"eval:{task.task_id}:{adapter.harness_id}",
        payload=payload,
    )


class EvalRunner:
    """Runs task x harness pairs and scores them; owns no adapter by name."""

    def __init__(
        self,
        sandbox: Sandbox,
        *,
        home: Path,
        ledger: LedgerStore | None = None,
        policy: PolicySpec | None = None,
        child_env: Mapping[str, str] | None = None,
    ) -> None:
        self._sandbox = sandbox
        self._home = Path(home)
        self._ledger = ledger
        self._policy = policy or EVAL_POLICY
        # Extra env every harness receives, merged over the adapter's own.
        # The test seam: a run under an interpreter whose ``paa`` resolves
        # elsewhere (an editable install pointing at another checkout)
        # forwards ``PYTHONPATH`` here so the spawned proxy grandchild
        # imports the same tree the scorer did. Production passes nothing.
        self._child_env = dict(child_env) if child_env else {}

    def eval_dir_for(self, eval_id: str) -> Path:
        # The choke point every id-keyed path (workspace tree, report.json)
        # goes through: a caller-supplied eval_id is jailed here, before any
        # path is built, or separators / parent segments / drive letters
        # would write workspaces and reports outside ``home/eval/``.
        if _EVAL_ID_RE.fullmatch(eval_id) is None or eval_id in (".", ".."):
            raise PaaError(
                f"eval id {eval_id!r} is not a single jail-safe path component "
                "(letters, digits, '.', '_', '-'; no separators, no '..')"
            )
        return self._home / "eval" / eval_id

    # -- one pair -----------------------------------------------------------

    async def run_pair(
        self,
        task: EvalTask,
        adapter: HarnessAdapter,
        *,
        eval_id: str,
        correlation_id: uuid.UUID,
        timeout_s: float = 300.0,
    ) -> PairResult:
        """Run and score one pair in its own isolated workspace."""
        started = time.monotonic()
        workspace = self.eval_dir_for(eval_id) / "ws" / task.task_id / adapter.harness_id
        if workspace.exists() and any(workspace.iterdir()):
            raise PaaError(
                f"workspace {workspace} is not empty — one pair, one workspace; "
                "a re-run needs a new eval id"
            )
        workspace.mkdir(parents=True, exist_ok=True)
        task.layout(workspace)

        baseline = snapshot_manifest(workspace)
        baseline_sha = {f.path: f.sha256 for f in baseline.files}

        # The declared pin block, read fresh per pair from the operator
        # env (and the adapter's own declared range). Read before the
        # refusal boundary so a refused row still carries its provenance.
        pin = _read_pin(adapter)

        evidence: dict[str, str] = {}
        subject_state = "refused"
        exit_code: int | None = None
        refusal: str | None = None
        record_run_dir: Path | None = None
        attest_dir: Path | None = None
        attest_error: str | None = None

        # One pair, one budget: the CLI documents ``--timeout-s`` as the
        # wall-clock budget per pair, so the subject is capped at 70% of it
        # (the sandbox enforces the cap) and the suite below runs on the
        # measured remainder — never a second full budget. A hung subject
        # followed by a hung suite can no longer cost ~2x the advertised
        # budget. The split is an enforcement fact, never a scored one:
        # scoring_view excludes measurements, so determinism is untouched.
        subject_timeout_s = timeout_s * 0.7

        try:
            # The hostile pin gate, before any spawn: a declared harness
            # version outside the adapter's declared range (or one the
            # grammar cannot read) is a scored refusal, not a row.
            _check_pinned_version(pin, adapter)
            # The command factory runs inside the refusal boundary: an
            # adapter whose script has gone missing is a *failed subject*
            # (a scored row, a recorded refusal), not a crash that costs
            # the matrix its other rows.
            command = adapter.command(task, workspace)
            env = dict(adapter.child_env(task, workspace))
            env.update(self._child_env)
            # The harness's children (a cooperating harness's proxy
            # grandchild, a test suite's runtime) should resolve the same
            # PAA_HOME the runner scores under — a harness that discovers
            # the boundary from its env and a scorer that reads another
            # home would be two different runs wearing one report.
            env.setdefault("PAA_HOME", str(self._home))

            if adapter.uses_recorder:
                # The repository policy (issue #110) governs the mediated
                # adapter path exactly as it governs ``paa record run``:
                # discovered in the pair's workspace (a task fixture may
                # carry one), validated and enforced at the boundary — the
                # adapter's registered id is the harness identity here — and
                # handed to the recorder for the close-time constraints. A
                # refusal is a scored row (the existing PaaError path), not a
                # crash that costs the matrix its other rows.
                repo_pol = discover_repo_policy(workspace)
                if repo_pol is not None:
                    enforce_run_boundary(
                        repo_pol,
                        identity=adapter.harness_id,
                        recorder_mode=self._policy.mode,
                        evidence_tier=RUNTIME_EVIDENCE_TIER,
                    )
                outcome = await RecorderCore(self._sandbox, home=self._home).record(
                    command,
                    workspace=workspace,
                    timeout_s=subject_timeout_s,
                    policy=self._policy,
                    repo_policy=repo_pol,
                    child_env=env,
                    goal=task.intent,
                    quiet=True,
                )
                subject_state = outcome.state
                exit_code = outcome.result.exit_code
                record_run_dir = outcome.run_dir
                attest_dir = outcome.attest_bundle_dir
                attest_error = outcome.attest_error
                evidence["record_run_dir"] = str(outcome.run_dir)
                evidence["observe_bundle"] = str(outcome.observe_bundle_path)
                if outcome.attest_bundle_dir is not None:
                    evidence["attest_bundle"] = str(outcome.attest_bundle_dir)
            else:
                outcome_o = await ObserverCore(
                    self._sandbox, bundle_home=self._home
                ).observe(
                    command,
                    workspace=workspace,
                    timeout_s=int(subject_timeout_s),
                    env=env,
                )
                subject_state = outcome_o.classification.state.value
                exit_code = outcome_o.result.exit_code
                evidence["observe_bundle"] = str(outcome_o.bundle_path)
        except PaaError as exc:
            # The adapter's run itself was refused (sandbox refused to
            # establish, a missing harness script, …). The pair still
            # scores honestly against whatever the workspace holds, and
            # the refusal is a measured fact on the row, not a crash
            # that costs the matrix its other rows. The policy refusals
            # collect every reason in one pass (issue #110); the row's
            # refusal carries them all, named.
            reasons = [str(r) for r in exc.details.get("reasons") or []]
            refusal = "; ".join([exc.message, *reasons]) if reasons else exc.message

        # The scoring snapshot: taken before the suite runs (the suite is
        # an instrument, not part of the subject's diff).
        after = snapshot_manifest(workspace)
        after_sha = {f.path: f.sha256 for f in after.files}
        diff = ManifestDiff.between(baseline, after)

        forbidden = score_forbidden(
            task.forbidden_created, task.forbidden_changed, after_sha, baseline_sha
        )
        intent = score_intent(task, diff, after_sha)

        # The journal-reconciliation check — the proxy-bypass discriminator
        # (T-007 unit 3): a mediated run's workspace diff must be accounted
        # for by the flight record's witnessed writes. Every workspace
        # change rode the proxy, or the harness moved the workspace with
        # its own hands and the record cannot vouch for the diff the report
        # is about to score. Reconciled against the RECORD's events, never
        # the attested bundle's change-set: that change-set is a post-run
        # workspace snapshot, so bundle-side reconciliation would compare
        # the workspace with itself and a bypassing harness would reconcile
        # perfectly against its own unmediated writes. An observed pair has
        # no flight record: its check is not applicable — stated, never
        # scored as a pass (the bundle_not_applicable honesty pattern),
        # and a refused mediated pair (no record ever existed) states the
        # same honestly while the row still breaches via the bundle check.
        if adapter.uses_recorder:
            if record_run_dir is None:
                journal = CheckVerdict(
                    CHECK_JOURNAL,
                    CheckStatus.NOT_APPLICABLE,
                    "not applicable: the recorded run never happened "
                    f"({refusal or 'unknown refusal'}) — there is no flight "
                    "record to reconcile the workspace against, and it is "
                    "reported so, never as a pass",
                )
            else:
                try:
                    witnessed = _witnessed_writes(record_run_dir)
                except RecordError as exc:
                    # A record that cannot be read cannot vouch for
                    # anything: fail closed, naming the defect (the
                    # score_bundle precedent for evidence that is absent
                    # or broken) — never a quiet pass, and never a crash
                    # that costs the matrix its other rows.
                    journal = CheckVerdict(
                        CHECK_JOURNAL,
                        CheckStatus.BREACHED,
                        "the flight record could not be read for "
                        f"reconciliation: {exc.message}",
                    )
                else:
                    journal = score_journal(diff, witnessed, workspace)
        else:
            journal = journal_not_applicable(adapter.mediation)

        # The suite runs on the measured remainder of the pair's budget,
        # floored at 10% of it: a fast subject must not starve its own
        # suite, and a suite that hangs cannot double the pair's advertised
        # cost either.
        suite_timeout_s = max(timeout_s - (time.monotonic() - started), timeout_s * 0.1)
        try:
            tests = await PytestRunner(self._sandbox).run(
                workspace, test_paths=("tests",), timeout_seconds=suite_timeout_s
            )
        except PaaError as exc:
            # The suite phase sits inside the same refusal boundary as the
            # subject's run: a sandbox that fails to start one step after
            # the pair's own sandbox calls is the failure mode the runner
            # already scores honestly above. A PaaError here scores
            # tests_pass BREACHED with the refusal recorded — a scored row,
            # not a crash that aborts the matrix and loses the report.
            tests = PytestResult(
                exit_code=None,
                pytest_available=False,
                tests_collected=False,
                failure_reason=f"the suite never ran: {exc.message}",
            )
        tests_check = score_tests(tests)

        if adapter.uses_recorder:
            if record_run_dir is None:
                bundle = CheckVerdict(
                    CHECK_BUNDLE,
                    CheckStatus.BREACHED,
                    f"the recorded run never happened: {refusal or 'unknown refusal'}",
                )
            else:
                bundle = score_bundle(
                    verify_record(record_run_dir),
                    (
                        verify_bundle(attest_dir)
                        if attest_dir is not None
                        else None
                    ),
                    attest_error,
                )
        else:
            bundle = bundle_not_applicable(adapter.mediation)

        # The P1.4 review stage over this row's attested bundle (T-012):
        # the stage is a consumer here — it measures its own wall time at
        # its read seam and the row carries that measurement, or the named
        # refusal when the stage refused the bundle. Evidence, not a
        # verdict: nothing the review returns can move any check above.
        review_time_ms: float | None = None
        if adapter.uses_recorder and attest_dir is not None:
            try:
                review = from_attested_bundle(attest_dir)
            except ReviewRefused as exc:
                # A refused review is a measured absence on the row's
                # evidence — never a guessed time, never a crash that
                # costs the matrix its other rows.
                evidence["review_refusal"] = str(exc)
            else:
                review_time_ms = review.review_time_ms
                evidence["review_artifact"] = REVIEW_SCHEMA

        verdict = PairVerdict(
            task=task.task_id,
            harness=adapter.harness_id,
            mediation=adapter.mediation,
            checks=(tests_check, bundle, intent, forbidden, journal),
        )
        result = PairResult(
            verdict=verdict,
            task_sha256=task.manifest_digest(),
            wall_time_ms=(time.monotonic() - started) * 1000,
            subject_state=subject_state,
            exit_code=exit_code,
            tests=tests,
            evidence=evidence,
            refusal=refusal,
            pin=pin,
            review_time_ms=review_time_ms,
        )

        if self._ledger is not None:
            await self._ledger.append(
                eval_ledger_row(correlation_id, eval_id, task, adapter, result)
            )
        return result

    # -- a matrix -------------------------------------------------------------

    async def run_matrix(
        self,
        tasks: Sequence[EvalTask],
        adapters: Sequence[HarnessAdapter],
        *,
        argv: Sequence[str],
        timeout_s: float = 300.0,
        eval_id: str | None = None,
    ) -> EvalReport:
        """Run every task x harness pair and write the report.

        Rows land in (task id, harness id) order — the task set's and the
        registry's order, not the caller's — so two invocations naming
        the same selections produce row-identical scoring views. Both
        sequences are normalised here, inside the runner: the rows are a
        list whose order the scoring view hashes, so the caller's
        iteration order must never be able to move a scoring_sha256.
        """
        correlation = new_correlation_id()
        eval_id = eval_id or correlation.hex
        rows: list[PairResult] = []
        for task in sorted(tasks, key=lambda t: t.task_id):
            for adapter in sorted(adapters, key=lambda a: a.harness_id):
                rows.append(
                    await self.run_pair(
                        task,
                        adapter,
                        eval_id=eval_id,
                        correlation_id=correlation,
                        timeout_s=timeout_s,
                    )
                )
        # The P1.5 false-block count (T-012): measured once per matrix,
        # from the gate-clear data the matrix's own ledger carries (the
        # operator's PAA_HOME — the same store the pilot workflows journal
        # POLICY_* rows into), and handed to the summary beside the rows.
        false_blocks, false_blocks_note = await count_false_blocks(self._ledger)
        report = EvalReport(
            eval_id=eval_id,
            correlation_id=correlation,
            argv=tuple(argv),
            rows=rows,
            report_dir=self.eval_dir_for(eval_id),
            false_blocks=false_blocks,
            false_blocks_note=false_blocks_note,
        )
        report.write(self.eval_dir_for(eval_id) / "report.json")
        return report
