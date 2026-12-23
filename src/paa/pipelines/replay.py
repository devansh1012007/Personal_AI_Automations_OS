"""Host-side call-journal replay for in-process pipelines (C6.3 / P2.2-P2.3).

ADR-0050's R3, the production half: a crashed run's journal is folded
into a :class:`ReplayView`, and the re-run pipeline's calls are answered
from the record — completed calls are **served**, never re-executed —
while a call whose fingerprint differs from the record **diverges** the
run (the host never resyncs) and a mutating call whose outcome cannot be
classified is reported as ``-32008 OutcomeUnknown`` (D-6: the pipeline
decides, the host never auto-repeats).

The decision table (:meth:`ReplayView.check`), one proposed call at a
time::

    seq not in the record            -> EXECUTE      (a new call)
    fingerprint differs              -> DIVERGED     (PIPELINE_RUN_DIVERGED, stop)
    outcome COMPLETED                -> SERVE        (the recorded result, no execution;
                                                       a present result_sha256 the folded
                                                       value cannot reproduce is a corrupt
                                                       or hand-edited row -> OUTCOME_UNKNOWN,
                                                       never a forged null)
    outcome FAILED, reason interrupted
      and the method is pure         -> EXECUTE      (a model call has no effect
                                                       outside the journal; re-invoking
                                                       it is safe and costs only tokens)
    outcome FAILED, reason interrupted
      and the method is mutating     -> OUTCOME_UNKNOWN  (-32008; never auto-repeat)
    outcome FAILED, a real error     -> FAIL         (the recorded failure stands)
    outcome PROPOSED (no outcome row)
      and the method is pure         -> EXECUTE      (the sweep has not closed it
                                                       yet; same reasoning)
      and the method is mutating     -> OUTCOME_UNKNOWN  (D-6)

``interrupted`` is the sweep's stable close marker
(:data:`INTERRUPTED_REASON`, ``ledger/recovery.py``'s golden v1 shape),
not a heuristic: the sweep writes it, this module reads it, and a real
provider failure carries a different recorded reason. Purity is a
property of the *capability*, declared once
(:data:`PURE_METHODS): ``think`` writes nothing outside its journal
rows, so its unknown outcome is safe to resolve by re-execution — the
same reasoning the coder journal applies to read-only tools. A
``use_skill`` call never reaches this table: it journals through the
existing ``TOOL_CALL_*`` vocabulary (ADR-0051) and is classified by the
coder recovery engine's own decision table, unchanged.

What this module deliberately does **not** do: re-append served calls.
The ADR's cost model — "replaying N completed calls is N cheap
round-trips against the host's in-memory view" — is implemented by
answering from the folded record and touching the ledger only for new
calls, so the replay's zero-re-execution property is visible in the
journal itself: the record's row count does not grow while calls are
served.

The same fold powers one more rebuilt view: :class:`IdempotencyView`,
the §6.4 idempotency registry a restarted RPC host deduplicates
reshaped retries by (call id → journalled fingerprint + recorded
outcome). It is the companion to :class:`ReplayView` — the seq-stream
view answers same-seq redelivery, the idempotency view answers
new-seq retries of an id the prior process already completed — and a
driver folds both from one ``read_call_journal`` pass.
"""

from __future__ import annotations

import enum
import hashlib
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from paa.ledger.events import canonical_json
from paa.pipelines.base import PipelineError
from paa.pipelines.journal import (
    CallOutcome,
    CallRecord,
    fingerprint,
    read_call_journal,
)

__all__ = [
    "INTERRUPTED_REASON",
    "PURE_METHODS",
    "IdempotencyView",
    "RecordedOutcome",
    "ReplayAction",
    "ReplayDecision",
    "ReplayView",
    "ReplayedCallFailedError",
    "ServedToolResults",
    "ToolSequenceDivergedError",
    "load_replay_view",
    "serve_or_execute",
]

#: The sweep's close marker for a call the crash interrupted
#: (``ledger/recovery.py::close_interrupted_pipeline_calls`` writes this
#: exact reason; the replay table reads it back).
INTERRUPTED_REASON = "interrupted"

#: Capabilities whose execution has no effect outside the journal: an
#: unknown outcome is safe to resolve by re-execution. ``think`` is a
#: model call — it reads the window and returns a proposal; it writes
#: nothing. Everything else the facade offers can mutate (a skill, a
#: commit, a sub-run), so its unknown outcome is the pipeline's to
#: decide, never the host's to repeat.
PURE_METHODS = frozenset({"think"})


def _recorded_result_digest(result: Any) -> str:
    """The attestation ``CallJournal.call_completed`` wrote for ``result``.

    SHA-256 over the canonical JSON — the exact digest the journal's own
    COMPLETED row carries, so a value the fold returns must reproduce it
    or the row is not the record the run wrote.
    """
    return hashlib.sha256(canonical_json(result).encode("utf-8")).hexdigest()


class ReplayAction(enum.Enum):
    """What the host does with a call a replaying pipeline proposed."""

    SERVE = "SERVE"
    EXECUTE = "EXECUTE"
    DIVERGED = "DIVERGED"
    OUTCOME_UNKNOWN = "OUTCOME_UNKNOWN"
    FAIL = "FAIL"


@dataclass(frozen=True, slots=True)
class ReplayDecision:
    """One row of the replay decision table.

    ``result`` carries the recorded value on SERVE; ``reason`` carries
    the recorded failure text on FAIL and the offending fingerprints on
    DIVERGED (for the audit row the caller appends).
    """

    action: ReplayAction
    seq: int
    result: Any = None
    reason: str | None = None
    expected_fingerprint: str | None = None
    actual_fingerprint: str | None = None


class ReplayView:
    """The host's folded view of one run's recorded calls.

    Built once, before the re-run starts, from the ledger — the
    in-memory map the ADR's cost model names. Immutable afterwards: a
    call the re-run executes appends to the *journal*, and the next
    replay (after the next crash) folds a fresh view. Serving therefore
    never mutates this object, which is what keeps the zero-re-execution
    property checkable from the outside (the ledger's row count for the
    served seqs does not move).
    """

    def __init__(self, records: Mapping[int, CallRecord]) -> None:
        self._records = dict(records)

    @classmethod
    async def load(
        cls,
        ledger: Any,
        run_id: uuid.UUID,
        *,
        blob_store: Any = None,
    ) -> ReplayView:
        """Fold a run's call journal into a view (one read, one map)."""
        records = await read_call_journal(ledger, run_id, blob_store=blob_store)
        return cls({record.seq: record for record in records})

    def __len__(self) -> int:
        return len(self._records)

    def record_at(self, seq: int) -> CallRecord | None:
        return self._records.get(seq)

    def check(self, seq: int, method: str, params: Mapping[str, Any]) -> ReplayDecision:
        """The decision table row for one proposed call."""
        record = self._records.get(seq)
        if record is None:
            return ReplayDecision(action=ReplayAction.EXECUTE, seq=seq)

        actual = fingerprint(method, params)
        if actual != record.fingerprint:
            return ReplayDecision(
                action=ReplayAction.DIVERGED,
                seq=seq,
                reason="fingerprint mismatch",
                expected_fingerprint=record.fingerprint,
                actual_fingerprint=actual,
            )

        if record.outcome is CallOutcome.COMPLETED:
            if record.result is None and record.result_sha256 is None:
                # A blobbed result whose store was unavailable folds to a
                # COMPLETED row with no value and no attestation. Serving
                # that as a real result would forge a null outcome; D-6
                # says the pipeline must decide instead.
                return ReplayDecision(
                    action=ReplayAction.OUTCOME_UNKNOWN,
                    seq=seq,
                    reason="recorded result unavailable",
                )
            if (
                record.result_sha256 is not None
                and record.result_sha256 != _recorded_result_digest(record.result)
            ):
                # A present attestation the folded value cannot reproduce:
                # the row was corrupted or hand-edited after the fact (an
                # undecodable result_json folds to None while the sha
                # survives). Serving it would forge a null; the pipeline
                # decides instead. A genuinely attested null still serves —
                # the digest of canonical "null" matches.
                return ReplayDecision(
                    action=ReplayAction.OUTCOME_UNKNOWN,
                    seq=seq,
                    reason="recorded result does not match its attestation",
                )
            return ReplayDecision(
                action=ReplayAction.SERVE, seq=seq, result=record.result
            )

        if record.outcome is CallOutcome.PROPOSED or (
            record.outcome is CallOutcome.FAILED and record.error == INTERRUPTED_REASON
        ):
            if method in PURE_METHODS:
                return ReplayDecision(action=ReplayAction.EXECUTE, seq=seq)
            return ReplayDecision(
                action=ReplayAction.OUTCOME_UNKNOWN,
                seq=seq,
                reason=record.error or INTERRUPTED_REASON,
            )

        # A real recorded failure: the outcome is known and it is "no".
        return ReplayDecision(
            action=ReplayAction.FAIL, seq=seq, reason=record.error or "failed"
        )


async def load_replay_view(
    ledger: Any, run_id: uuid.UUID, *, blob_store: Any = None
) -> ReplayView:
    """Convenience awaitable (:meth:`ReplayView.load`)."""
    return await ReplayView.load(ledger, run_id, blob_store=blob_store)


@dataclass(frozen=True, slots=True)
class RecordedOutcome:
    """One reshaped call's recorded outcome: the journal fingerprint and result.

    ``fingerprint`` is the *journalled* identity — the row's own digest
    over the redacted params, the computation both record time and retry
    time derive from the same request through the host's redaction, so a
    cross-restart comparison cannot drift with the in-run digest's
    canonical form. ``result`` is the recorded wire outcome the retry is
    served.
    """

    fingerprint: str
    result: Mapping[str, Any]


class IdempotencyView:
    """The §6.4 idempotency registry, rebuilt from the journal fold.

    The RPC host's in-memory ``_reshaped_outcomes`` dies with the
    process, so a restart followed by a *new-seq* retry of the same call
    id re-entered execution — the exact double-execution of a mutating
    delegation the idempotency key exists to prevent. This view is the
    rebuilt registry: the same fold a driver already makes for
    :class:`ReplayView` also yields, per COMPLETED reshaped row that
    carries a ``call_id``, the pair ``(journal fingerprint, recorded
    result)`` — and the host consults it exactly where the in-memory
    registry is consulted, so the serve/diverge decision spans restarts.

    Total over imperfect rows, never weaker than the pre-fold state: a
    row without a ``call_id`` (legacy journals, the untouched capability
    methods), a FAILED or PROPOSED row (an unfinished or refused call — a
    retry re-executes, the D-6 pipeline-decides rule), a result that does
    not decode to a mapping, or a result the row's own ``result_sha256``
    cannot reproduce (the sibling view's corrupt-row rule — serving a
    hand-edited value here would re-attest the forgery) is skipped, and
    the retry executes as it always did. The map is immutable once built,
    like :class:`ReplayView`: serving from it appends to the journal, and
    the next crash's next fold builds a fresh view.
    """

    def __init__(self, outcomes: Mapping[str, RecordedOutcome]) -> None:
        self._outcomes = dict(outcomes)

    @classmethod
    def from_call_records(cls, records: Iterable[CallRecord]) -> IdempotencyView:
        """Fold a run's call records into the idempotency view.

        One entry per COMPLETED reshaped row that carries a ``call_id``;
        the last row for a repeated id wins (the in-run duplicate path
        journals its own row with the identical fingerprint, so there is
        nothing for the overwrite to disagree with).
        """
        outcomes: dict[str, RecordedOutcome] = {}
        for record in records:
            if record.outcome is not CallOutcome.COMPLETED or not record.call_id:
                continue
            if not isinstance(record.result, Mapping):
                continue  # unserveable: skipped, fail-open to today's behavior
            if (
                record.result_sha256 is not None
                and record.result_sha256 != _recorded_result_digest(record.result)
            ):
                # The sibling view's corrupt-row rule, mirrored here: a
                # result the row's own attestation disowns is a corrupted
                # or hand-edited value, and serving it without execution
                # would forge — worse, the serve's call_completed row
                # would mint a fresh attestation over the tampered value.
                # Skipped, fail-open to the execute path, never raised.
                continue
            outcomes[record.call_id] = RecordedOutcome(
                fingerprint=record.fingerprint,
                result=dict(record.result),
            )
        return cls(outcomes)

    def __len__(self) -> int:
        return len(self._outcomes)

    def get(self, call_id: str) -> RecordedOutcome | None:
        """The recorded outcome for ``call_id``, or ``None`` (execute path)."""
        return self._outcomes.get(call_id)


def serve_or_execute(
    view: ReplayView, seq: int, method: str, params: Mapping[str, Any]
) -> ReplayDecision:
    """Synchronous table lookup for callers that already hold the view."""
    return view.check(seq, method, params)


class ReplayedCallFailedError(PipelineError):
    """A replayed call's recorded outcome is a real failure; it stands.

    The re-run hits the same wall the original run hit — same call, same
    fingerprint, same recorded reason — and fails there, deterministically,
    rather than re-attempting an effect whose record already says "no".
    """

    #: The wire rendering of "the recorded failure stands" — the first
    #: free slot after the frozen spec table's ``-32001..-32008`` run and
    #: the platform codes already taken (-32009 MCP auth, -32012 manifest,
    #: -32013 selection, -32014 sandboxed, -32015 the RPC transport), per
    #: the in-tree convention for platform errors the spec table predates.
    wire_code = -32010


class ToolSequenceDivergedError(PipelineError):
    """The re-run's tool calls do not follow the recorded transcript's order.

    The served-tool queue is position-indexed against the crashed run's
    transcript: the determinism contract says a replaying pipeline re-issues
    the same calls in the same order. A tool name that does not match the
    next recorded result is the tool-path equivalent of a fingerprint
    mismatch — the record can no longer speak for this run — and the host
    stops rather than guess which effect to serve.
    """

    wire_code = -32004


class ServedToolResults:
    """The recorded tool results of a crashed run, in transcript order.

    Built from the crashed run's durable session transcript: every
    ``TOOL_RESULT`` turn, in order, paired with the tool name the result
    answered. On replay the facade pops the next entry for each
    redelivered ``use_skill`` and serves the recorded text without
    executing the tool — the tool journal attests hashes, never values
    (ADR-0046), so the transcript is the only place the answer text
    lives, and the deterministic re-issue order is what makes the
    position-indexed queue sound.

    An empty queue means "nothing left to serve": every call after it
    executes through the ordinary gated path.
    """

    def __init__(self, entries: list[tuple[str, str]]) -> None:
        self._entries = list(entries)
        # The served log — what this queue answered, for the caller's
        # zero-re-execution assertions.
        self.served: list[tuple[str, str]] = []

    @classmethod
    def from_transcript(cls, path: Any) -> ServedToolResults:
        """Read a session transcript (JSONL) and collect its tool results.

        Total over what a crash leaves behind: the documented input is the
        *durable* tail of a run that may have died mid-write (the session
        writer's own rule — a crash loses at most the turn in flight), so
        a torn final line and any non-object JSON row are skipped, never
        a crash wearing a recovery costume — the same total-over-malformed-
        rows fold the journal implements. A path that cannot be read at
        all is a named :class:`PipelineError`, not a bare ``OSError``.
        """
        import json as _json
        from pathlib import Path as _Path

        try:
            text = _Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise PipelineError(
                f"the session transcript could not be read: {exc}",
                path=str(path),
            ) from exc
        entries: list[tuple[str, str]] = []
        for line in text.splitlines():
            if not line.strip():
                continue
            try:
                row = _json.loads(line)
            except _json.JSONDecodeError:
                # A torn (crash-truncated) line — often the final one, the
                # turn that was in flight. Skip it and keep the record.
                continue
            if not isinstance(row, dict):
                continue
            if row.get("role") == "tool_result":
                entries.append((str(row.get("tool_name") or ""), str(row.get("content") or "")))
        return cls(entries)

    def __len__(self) -> int:
        return len(self._entries)

    def pop_next(self, tool: str) -> str | None:
        """Serve the next recorded result if it answers ``tool``.

        Returns the recorded text and consumes the entry, or ``None`` when
        the queue is empty. Raises :class:`ToolSequenceDivergedError` when
        the next recorded entry answers a different tool — a re-run that
        swaps call order is diverging, and serving the wrong result would
        forge history.
        """
        if not self._entries:
            return None
        name, result = self._entries[0]
        if name != tool:
            raise ToolSequenceDivergedError(
                "the replaying run's next tool call does not match the "
                "recorded transcript's next result",
                expected_tool=name,
                actual_tool=tool,
            )
        self._entries.pop(0)
        self.served.append((tool, result))
        return result
