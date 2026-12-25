"""Post-crash boot sweep and workspace reconciliation.

Implements the RFC's "Sad Path": the machine dies mid-execution, and on the
next boot the runtime must rebuild exactly where it was without losing task
lineage or leaving half-applied edits on disk.

The sequence is:

1. Read open lineages from the head projection — **never** from the queue.
   Redis (or any queue) is volatile and may have lost messages; the ledger has
   not. This is RFC §17.4 made operational.
2. Replay each lineage to a :class:`~paa.ledger.replay.TaskProjection`.
3. Compare the projected workspace checkpoint against the live filesystem.
4. On drift, restore the checkpoint and record ``STATE_ROLLBACK_TRIGGERED``.
5. Re-queue what is safely resumable; park what is not. A re-queued
   workspace task is checkpointed first — the sweep is the last stop
   before execution may mutate the tree again, and the mark it leaves is
   the baseline the next crash's drift is measured against.

Design rule: recovery is **idempotent**. Running the sweep twice must produce
the same end state, because a crash *during* recovery is entirely possible.
That rule now has two legs, and both are enforced here rather than assumed:
the *ledger* side was always idempotent (appends dedupe by discriminator,
repeated sweeps suppress their own audit rows), and the *queue* side is made
idempotent by :meth:`RecoveryEngine._requeue`, which refuses to enqueue a
lineage a still-live queue message already drives — a re-queue of an
already-queued lineage is a no-op, not a second drive.

Single-flight rule (D1 / fault class 6): :meth:`RecoveryEngine.boot_sweep`
takes a cross-process TTL lease (``lock:sweep:boot`` in the shared
``queue_locks`` substrate) before scanning anything, so a ``paa serve``
daemon and a CLI command booting against the same home cannot both drive
the sweep — and cannot drive the same open task twice through it. A boot
that finds the lease held by a live holder *skips* the sweep visibly
(``skipped_reason`` on the report) instead of waiting: the CLI one-shot
cannot deadlock against the daemon, and the daemon's sweep (or the next
boot, after lease expiry) does the work either way.

Scope note (the Sad Path's filesystem half): steps 3-4 — the drift compare and
the rollback — run only when the host wires a :class:`WorkspaceSnapshotter`.
The shipped runtime does (``runtime.py`` builds one over
``paa.validation.workspace.WorkspaceSnapshot``); an engine constructed
without one cannot check the filesystem at all, and it says so instead of
pretending: a resume of a workspace-carrying lineage carries
``detail="workspace not checked: no snapshotter configured"`` in its
recovery record, so a report never presents an unchecked resume as a
verified one.
"""

from __future__ import annotations

import enum
import os
import uuid
from collections.abc import Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Protocol, runtime_checkable

import structlog

from paa.core.errors import PaaError
from paa.core.types import EventType
from paa.effects.spec import EffectSpec
from paa.ledger.events import (
    BlobStoreLike,
    LedgerEvent,
    is_blobbed_payload,
    resolve_blobbed_payload,
)
from paa.ledger.replay import TaskPhase, TaskProjection, project
from paa.ledger.store import CorrelationHead, LedgerStore
from paa.storage.relational.base import RelationalBackend
from paa.storage.relational.database import dumps, loads, to_iso, utc_now

__all__ = [
    "CorrelationRecovery",
    "InterruptedCall",
    "InterruptionState",
    "RecoveryEngine",
    "RecoveryOutcome",
    "RecoveryReport",
    "SweepLease",
    "WorkspaceSnapshotter",
    "classify_interrupted",
    "close_interrupted_calls",
    "close_interrupted_chat_turns",
    "close_interrupted_pipeline_calls",
    "find_interrupted_calls",
    "find_interrupted_calls_for_session",
    "find_interrupted_chat_turns",
    "find_interrupted_pipeline_calls",
]

log = structlog.get_logger(__name__)


@runtime_checkable
class WorkspaceSnapshotter(Protocol):
    """Filesystem integrity provider.

    Structural typing keeps recovery decoupled from
    ``paa.validation.workspace``: recovery only needs *some* way to hash a
    tree and put it back, and tests supply a trivial in-memory double.
    """

    def manifest(self, root: Path) -> dict[str, str]:
        """Map relative path -> sha256 for every file under ``root``."""
        ...

    def manifest_hash(self, manifest: dict[str, str]) -> str:
        """Stable digest over a manifest. Must be order-independent."""
        ...

    def restore(self, root: Path, manifest: dict[str, str]) -> list[str]:
        """Force ``root`` back to ``manifest``. Returns the paths changed."""
        ...


@runtime_checkable
class Requeuer(Protocol):
    """Anything that can put a recovered task back into flight."""

    async def enqueue(self, stream: Any, payload: dict[str, Any], **kwargs: Any) -> Any: ...


@runtime_checkable
class SweepLease(Protocol):
    """The cross-process TTL lease that makes ``boot_sweep`` single-flight.

    Structural typing, the same decoupling :class:`WorkspaceSnapshotter`
    and :class:`Requeuer` use: recovery needs *some* ownership-checked
    lease, and the shipped implementation is the queue substrate's
    ``SqliteDistributedLock`` over the shared ``queue_locks`` table (RFC
    §1.4 ``lock:entity:*`` — the row is written by the storage layer's own
    write serialisation, so it holds across processes sharing the database
    file, not merely across coroutines in one interpreter). The three
    methods are the ownership-checked subset; a lease without
    holder-verified release is unsafe to build on (a stalled holder whose
    lease expired would delete the *new* owner's lock on wake-up).
    """

    async def acquire(self, key: str, holder: str, ttl: float) -> bool:
        """Take the lease. Returns ``False`` if a live holder has it."""
        ...

    async def release(self, key: str, holder: str) -> bool:
        """Release only if ``holder`` still owns the lease."""
        ...

    async def refresh(self, key: str, holder: str, ttl: float) -> bool:
        """Extend a lease we hold. ``False`` once it lapsed or moved on."""
        ...


class RecoveryOutcome(str, enum.Enum):
    """What the sweep decided for one lineage."""

    RESUMED = "RESUMED"
    """Clean state; re-queued to continue where it left off."""

    ROLLED_BACK = "ROLLED_BACK"
    """Filesystem had drifted; restored to checkpoint, then re-queued."""

    PARKED_HUMAN = "PARKED_HUMAN"
    """Waiting on a human gate. Deliberately left waiting."""

    ABANDONED = "ABANDONED"
    """Exceeded the retry ceiling or is unrecoverable; closed out."""

    UNRECOVERABLE = "UNRECOVERABLE"
    """Checkpoint missing or corrupt — needs manual intervention."""

    ALREADY_TERMINAL = "ALREADY_TERMINAL"
    """Head projection was stale; the lineage had in fact finished."""

    SKIPPED_SYSTEM_LINEAGE = "SKIPPED_SYSTEM_LINEAGE"
    """The tier sweeper's deterministic TIER-only lineage.

    PLAN:integration-fix:P009 — the sweeper's one lineage carries only
    ``TIER_*`` events (non-terminal) by design, so it is permanently open
    and is never a resumable task. Recovery leaves it open without
    re-queuing and without a sweep audit event; it is skipped, not
    resumed, rolled back, abandoned or marked terminal (it must stay
    open to receive the next tick's moves)."""

    SKIPPED_CODER_LINEAGE = "SKIPPED_CODER_LINEAGE"
    """A coder-session / mandate-only lineage: audit, not a task.

    N2.3 (ADR-0046 open item) — a lineage carrying only coder-session
    and mandate audit events (``CODER_SESSION_*``, ``TOOL_CALL_*``,
    ``MANDATE_*``) projects to the initial phase and is never terminal,
    because all eight types are ``_NO_PHASE_CHANGE``. Without an
    exemption the sweep would find it as resumable work and re-queue it
    as a task on every boot. It is never re-queued and never folded into
    phase state; its only sweep work is closing ``PROPOSED`` tool calls
    that have no outcome (``TOOL_CALL_FAILED(reason=interrupted)``).
    A previous run's ``RECOVERY_REPLAY_COMPLETED`` audit row on such a
    lineage is ignored for this determination, because the pre-N2.3
    sweep could have written one onto a coder lineage it should never
    have resumed.
    """

    SKIPPED_CHAT_LINEAGE = "SKIPPED_CHAT_LINEAGE"
    """A chat-session-only lineage: conversation, not a task.

    W4 (the N2.3 exemption's mirror) — a lineage carrying only chat and
    memory-consult audit events (``CHAT_*``, ``MEMORY_RECALL_CONSULTED``,
    ``MEMORY_SIGNAL_EXTRACTED``) projects to the initial phase and is
    never terminal, because all nine types are ``_NO_PHASE_CHANGE``.
    Without the exemption the sweep would re-queue every open chat
    session as a task on every boot — and a session that ended still
    reads non-terminal, so it would be re-queued forever. It is never
    re-queued and never folded into phase state; its only sweep work is
    closing a ``CHAT_TURN_PROPOSED`` turn that has no outcome
    (``CHAT_TURN_FAILED(reason=interrupted)``), so a crash mid-turn
    reads as an interrupted turn and not as an eternally open one.
    """

    SKIPPED_PIPELINE_LINEAGE = "SKIPPED_PIPELINE_LINEAGE"
    """A pipeline-run-only lineage: the call journal, not a task.

    W6 (C6.2, the N2.3 exemption's second mirror) — a lineage carrying
    only the pipeline platform's own audit events
    (``PIPELINE_RUN_*``, ``PIPELINE_CALL_*``) projects to the initial
    phase and is never terminal, because all seven types are
    ``_NO_PHASE_CHANGE``. The registry's run driver (C6.5) journals one
    run per fresh lineage; without an exemption the boot sweep would
    read every open run as resumable task work and re-queue it — a
    pipeline run is re-driven by replaying its journal
    (``paa.pipeline.replay``), never by re-queuing it as a task. Its
    only sweep work is closing ``PIPELINE_CALL_PROPOSED`` calls that
    have no outcome (``PIPELINE_CALL_FAILED(reason=interrupted)``), so
    a crash mid-call reads as an interrupted call — which is exactly
    what the replay path then classifies as the unknown outcome it must
    never auto-repeat (ADR-0050's D-6 rule).
    """

    SKIPPED_THREAD_LINEAGE = "SKIPPED_THREAD_LINEAGE"
    """A thread-control-plane-only lineage: the control plane, not a task.

    W7 (C7.5, the N2.3 exemption's third mirror) — a lineage carrying
    only the thread control plane's audit events (``THREAD_*``, plus the
    ``MANDATE_GRANTED`` a thread's creation writes on its own lineage)
    projects to the initial phase and is never terminal, because every
    member is ``_NO_PHASE_CHANGE``. Without an exemption the boot sweep
    would read every open thread as resumable task work and re-queue it
    on every boot, forever — a thread is resumed by the operator (or
    the engine's next segment), never by re-queuing it as a task. The
    sweep writes nothing here in v1: a segment a crash left open is
    closed by the engine the next time the thread is touched
    (``THREAD_SEGMENT_ENDED(reason=interrupted)``), and a thread never
    touched again keeps that open segment visible in ``paa thread
    show`` — stated, not silently swept.
    """

    SKIPPED_EXTENSION_LINEAGE = "SKIPPED_EXTENSION_LINEAGE"
    """An extension-surface-only lineage: the install record, not a task.

    W8 (C8.4, the N2.3 exemption's fourth mirror) — a lineage carrying
    only the chat extension surface's audit events
    (``EXTENSION_INSTALLED`` / ``EXTENSION_REFUSED`` /
    ``EXTENSION_ACTIVATED``) projects to the initial phase and is never
    terminal, because all three types are ``_NO_PHASE_CHANGE``. The
    extension surface journals one install action per fresh lineage;
    without the exemption the boot sweep would read every recorded
    install as resumable task work and re-queue it on every boot,
    forever — an install is re-driven by the operator running the
    installer again, never by re-queuing it as a task. The sweep writes
    nothing here: an install has no interrupted call to close (the
    gates are atomic — the marketplace row and the staged files land
    only after all five pass, and a refusal leaves zero trace), and the
    skill invocations an activation serves journal their own
    ``TOOL_CALL_*`` lineages that the coder-lineage path already
    closes.
    """

    SKIPPED_PIPELINE_PACKAGE_LINEAGE = "SKIPPED_PIPELINE_PACKAGE_LINEAGE"
    """A pipeline-package-only lineage: the install record, not a task.

    W8 (C8.6, the N2.3 exemption's fifth mirror) — a lineage carrying
    only the `pipeline` package kind's audit events
    (``PIPELINE_PACKAGE_INSTALLED`` / ``PIPELINE_PACKAGE_REFUSED``)
    projects to the initial phase and is never terminal, because both
    types are ``_NO_PHASE_CHANGE``. The package installer journals one
    install action per fresh lineage; without the exemption the boot
    sweep would read every recorded install — and every recorded
    *refusal* — as resumable task work and re-queue it on every boot,
    forever. Like the extension surface, an install is re-driven by the
    operator running the installer again, never by re-queuing it as a
    task, and the sweep writes nothing here: the gates, the capability
    review and the conformance run are atomic — the staged directory
    and the registry row land only after every stage passes, and a
    refusal at any stage leaves zero trace. The conformance *runs* the
    install drives are real pipeline runs on their own fresh lineages,
    which the pipeline-lineage path above already treats exactly as it
    treats any other run.
    """


class InterruptionState(str, enum.Enum):
    """What an interrupted tool call did before the crash.

    The states ``applied`` / ``not_applied`` / ``unknown`` are the
    plan's (N2.3, T-N2-5) and the spec's (``docs/plans/archive/2026-11-09-next-spec``)
    vocabulary verbatim; the brief's ``pending`` names the same second
    state — the call never landed, so the work is still pending, and
    this member is that state under its plan name so a reader can grep
    one string across spec, plan and code.

    ``unknown`` is the D-6 state: the sweep must report it and must
    never auto-repeat the call. Repeating a shell or git effect whose
    outcome is unknown can duplicate a commit or a network call; asking
    is cheaper than duplicating.
    """

    APPLIED = "applied"
    """The tool ran far enough that its effect is on disk."""

    NOT_APPLIED = "not_applied"
    """The crash landed before the tool ran; the file still matches ``pre``."""

    UNKNOWN = "unknown"
    """Cannot decide from the persisted intent; never auto-repeat."""


@dataclass(slots=True)
class InterruptedCall:
    """One ``TOOL_CALL_PROPOSED`` with no outcome, and its classification.

    The identity fields are copied from the PROPOSED payload (the
    ledger's `session:call_id:kind` discriminator family — a redelivered
    close dedupes by the same key, so closing is idempotent). ``state``
    is :class:`InterruptionState`; at sweep time it is ``UNKNOWN`` for
    every tool, because the ledger carries hashes but never the target
    path (see :func:`classify_interrupted`), and the precise file-edit
    verdict is computed at resume time, when the session transcript
    names the path.
    """

    correlation_id: uuid.UUID
    session_id: str
    call_id: str
    tool: str
    state: InterruptionState = InterruptionState.UNKNOWN
    args_sha256: str | None = None
    isolation_level: str | None = None
    pre_sha256: str | None = None
    post_sha256: str | None = None
    patch_sha256: str | None = None
    effect: dict[str, Any] | None = None
    """The PROPOSED row's ``effect`` field, re-serialized (v2, the window-2
    carry): the sweep copies it onto the FAILED close so a mutation that
    landed before the crash stays compensable. It is NOT copied verbatim —
    it round-trips through ``EffectSpec.from_payload`` → ``to_payload``, so
    a malformed or fact-id-smuggling shape reads as absent, never rides."""


@dataclass(slots=True)
class CorrelationRecovery:
    """Result of recovering one lineage."""

    correlation_id: uuid.UUID
    outcome: RecoveryOutcome
    phase: TaskPhase
    drifted_paths: list[str] = field(default_factory=list)
    restored_paths: list[str] = field(default_factory=list)
    detail: str | None = None
    interrupted: list[InterruptedCall] = field(default_factory=list)
    """Coder tool calls the sweep closed on this lineage (possibly empty).

    Empty when the lineage held no interrupted call — the common case.
    Present on coder-only (``SKIPPED_CODER_LINEAGE``) and mixed lineages
    alike: a mixed lineage reports the calls it closed whatever the task
    outcome is, because "closed but unreported" is the exact gap the
    resume note exists to close.
    """


@dataclass(slots=True)
class RecoveryReport:
    """Aggregate result of one boot sweep."""

    started_at: datetime
    finished_at: datetime
    scanned: int = 0
    recoveries: list[CorrelationRecovery] = field(default_factory=list)
    chain_problems: dict[str, list[str]] = field(default_factory=dict)
    skipped_reason: str | None = None
    """Set when this sweep did not run at all because another live sweep
    owned the single-flight lease (D1 / fault class 6). Names the holder,
    so "someone else's sweep is running" is a fact a report can state —
    a CLI boot that deferred to the daemon's in-flight sweep says so here
    instead of presenting an empty scan as a completed one."""

    lease_lost: bool = False
    """True when this sweep stopped early because its lease lapsed or was
    taken over mid-sweep. The lineages already recovered stay recovered
    (the sweep is idempotent by design); the remainder is the next boot's
    work, and this flag is what keeps the report honest about that."""

    @property
    def duration_seconds(self) -> float:
        return (self.finished_at - self.started_at).total_seconds()

    def count(self, outcome: RecoveryOutcome) -> int:
        return sum(1 for r in self.recoveries if r.outcome is outcome)

    @property
    def interrupted_count(self) -> int:
        """Total interrupted coder calls closed across every lineage.

        Kept off :meth:`summary` so the logged dict keeps its frozen
        keys; observers that want the number read this property (or the
        per-lineage ``interrupted`` lists) instead.
        """
        return sum(len(r.interrupted) for r in self.recoveries)

    def summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "scanned": self.scanned,
            "duration_seconds": round(self.duration_seconds, 4),
            "outcomes": {o.value: self.count(o) for o in RecoveryOutcome if self.count(o)},
            "chain_problems": len(self.chain_problems),
        }
        # The deferred/lost-lease keys are added only when set, so a normal
        # sweep's logged dict keeps its frozen shape while a skipped or
        # truncated one cannot hide behind it.
        if self.skipped_reason is not None:
            out["skipped_reason"] = self.skipped_reason
        if self.lease_lost:
            out["lease_lost"] = True
        return out


# ---------------------------------------------------------------------------
# Coder interrupted-call classification (N2.3)
# ---------------------------------------------------------------------------

#: Tools whose calls touch one jailed file exactly: the persisted intent
#: (``pre`` / ``post`` hashes of that file) can decide what a crash did.
#: ``apply_patch`` is deliberately absent — a patch can touch many
#: files and its intent is only a digest, so no file hash can prove it
#: landed. Every other tool records three explicit nulls in its
#: PROPOSED payload for the same reason.
_CLASSIFIABLE_TOOLS = frozenset({"write_file", "edit_file"})

#: Event types that mark a lineage as coder/mandate audit rather than
#: task work. All eight ADR-0046 types are ``_NO_PHASE_CHANGE``: none
#: advances a phase, none is terminal, so a lineage carrying only these
#: projects to the initial phase exactly like a tier-only one did
#: (P009). The mandate types are included because a bare
#: ``MANDATE_GRANTED`` (what ``paa agent`` writes on its own lineage,
#: once per run) or a ``MANDATE_REFUSED`` refusal lineage is equally
#: not resumable task work. ``MODEL_ESCALATED`` is included for the
#: same reason: the router writes it onto the coder lineage whenever
#: reasoning crosses the privacy boundary, and an unattributed
#: escalation lands on a lineage of its own (the CLI's
#: ``correlation_id=None`` path). It is ``_NO_PHASE_CHANGE`` and can
#: never stand alone as task work — a lineage that holds only these
#: and escalation rows holds no ``TASK_*`` event, so there is no task
#: to resume — and task lineages still carry their lifecycle events,
#: so they stay non-exempt through the subset test below.
_CODER_EVENT_TYPES = frozenset(
    {
        EventType.CODER_SESSION_STARTED,
        EventType.TOOL_CALL_PROPOSED,
        EventType.TOOL_CALL_DENIED,
        EventType.TOOL_CALL_COMPLETED,
        EventType.TOOL_CALL_FAILED,
        EventType.CODER_SESSION_ENDED,
        EventType.MANDATE_GRANTED,
        EventType.MANDATE_REFUSED,
        EventType.MODEL_ESCALATED,
    }
)

#: The one type ignored when deciding whether a lineage is coder-only:
#: a pre-N2.3 sweep could have written a ``RECOVERY_REPLAY_COMPLETED``
#: onto a coder lineage it should never have resumed, and that stale
#: audit row must not flip the lineage back to "task work".
_CODER_NEUTRAL_TYPES = frozenset({EventType.RECOVERY_REPLAY_COMPLETED})

#: W4 — the chat-session / memory-consult audit vocabulary. A lineage of
#: only these is conversation, never task work (see
#: :attr:`RecoveryOutcome.SKIPPED_CHAT_LINEAGE`). CHAT_SESSION_NAMED (#62)
#: rides here too: a named chat lineage is still conversation, and a
#: missing member would reclassify a named session as resumable work.
_CHAT_EVENT_TYPES = frozenset(
    {
        EventType.CHAT_SESSION_STARTED,
        EventType.CHAT_SESSION_NAMED,
        EventType.CHAT_SESSION_ENDED,
        EventType.CHAT_SESSION_NAMED,
        EventType.CHAT_TURN_PROPOSED,
        EventType.CHAT_TURN_COMPLETED,
        EventType.CHAT_TURN_FAILED,
        EventType.CHAT_TURN_CANCELLED,
        EventType.MEMORY_RECALL_CONSULTED,
        EventType.MEMORY_SIGNAL_EXTRACTED,
    }
)

#: A pre-W4 sweep could never have written chat rows, but the neutral rule
#: is kept symmetric with the coder determination anyway: a stale recovery
#: audit row must not flip a chat lineage back to "task work".
_CHAT_NEUTRAL_TYPES = frozenset({EventType.RECOVERY_REPLAY_COMPLETED})

#: W6 — the pipeline platform's own audit vocabulary: the run lifecycle
#: and the host-side call journal (C6.2, ADR-0050). A lineage of only
#: these is a journalled run, never task work (see
#: :attr:`RecoveryOutcome.SKIPPED_PIPELINE_LINEAGE`). The loops a run
#: drives journal their own vocabularies on their own lineages
#: (``CHAT_*`` on the session, ``TOOL_CALL_*`` on the coder session),
#: so a run lineage stays pipeline-only by construction; a lineage that
#: mixes these with ``TASK_*`` rows is a task lineage the ordinary path
#: recovers, and the phase-inert PIPELINE rows disturb nothing there.
_PIPELINE_EVENT_TYPES = frozenset(
    {
        EventType.PIPELINE_RUN_STARTED,
        EventType.PIPELINE_RUN_COMPLETED,
        EventType.PIPELINE_RUN_FAILED,
        EventType.PIPELINE_RUN_DIVERGED,
        EventType.PIPELINE_CALL_PROPOSED,
        EventType.PIPELINE_CALL_COMPLETED,
        EventType.PIPELINE_CALL_FAILED,
    }
)

#: Symmetric with the coder/chat neutral rule: a stale recovery audit
#: row must not flip a pipeline lineage back to "task work".
_PIPELINE_NEUTRAL_TYPES = frozenset({EventType.RECOVERY_REPLAY_COMPLETED})

#: W7 (C7.5) — the thread control plane's audit vocabulary. A lineage of
#: only these is the control plane's own record, never task work (see
#: :attr:`RecoveryOutcome.SKIPPED_THREAD_LINEAGE`). ``MANDATE_GRANTED`` /
#: ``MANDATE_REFUSED`` are included because a thread's creation writes its
#: grant on its own lineage (the ``paa agent`` rule, applied to the control
#: plane) — a lineage holding the grant and thread rows and no ``TASK_*``
#: event has no task to resume, exactly like a bare coder grant.
_THREAD_EVENT_TYPES = frozenset(
    {
        EventType.THREAD_CREATED,
        EventType.THREAD_SEGMENT_STARTED,
        EventType.THREAD_SEGMENT_ENDED,
        EventType.THREAD_HARNESS_SWAPPED,
        EventType.MANDATE_GRANTED,
        EventType.MANDATE_REFUSED,
    }
)

#: Symmetric with the coder/chat/pipeline neutral rule: a stale recovery
#: audit row must not flip a thread lineage back to "task work".
_THREAD_NEUTRAL_TYPES = frozenset({EventType.RECOVERY_REPLAY_COMPLETED})

#: W8 (C8.4) — the chat extension surface's audit vocabulary: the
#: install/refuse/activate record of a skill or MCP-tool capability that
#: went through the five-gate installer. A lineage of only these is an
#: operator action's record, never task work (see
#: :attr:`RecoveryOutcome.SKIPPED_EXTENSION_LINEAGE`).
_EXTENSION_EVENT_TYPES = frozenset(
    {
        EventType.EXTENSION_INSTALLED,
        EventType.EXTENSION_REFUSED,
        EventType.EXTENSION_ACTIVATED,
    }
)

#: Symmetric with the coder/chat/pipeline/thread neutral rule: a stale
#: recovery audit row must not flip an extension lineage back to "task
#: work".
_EXTENSION_NEUTRAL_TYPES = frozenset({EventType.RECOVERY_REPLAY_COMPLETED})

#: W8 (C8.6) — the `pipeline` package kind's audit vocabulary: the
#: install/refuse record of a pipeline package that went through the
#: five-gate installer, the capability review and the conformance run.
#: A lineage of only these is an operator action's record, never task
#: work (see :attr:`RecoveryOutcome.SKIPPED_PIPELINE_PACKAGE_LINEAGE`).
_PIPELINE_PACKAGE_EVENT_TYPES = frozenset(
    {
        EventType.PIPELINE_PACKAGE_INSTALLED,
        EventType.PIPELINE_PACKAGE_REFUSED,
    }
)

#: Symmetric with the coder/chat/pipeline/thread/extension neutral rule:
#: a stale recovery audit row must not flip a package lineage back to
#: "task work".
_PIPELINE_PACKAGE_NEUTRAL_TYPES = frozenset({EventType.RECOVERY_REPLAY_COMPLETED})

#: The call-row kinds the interrupted-call scan reads (proposal + its
#: two outcomes), for :func:`find_interrupted_pipeline_calls`.
_PIPELINE_CALL_KINDS = frozenset(
    {
        EventType.PIPELINE_CALL_PROPOSED,
        EventType.PIPELINE_CALL_COMPLETED,
        EventType.PIPELINE_CALL_FAILED,
    }
)

#: Call events that resolve a proposal, keyed by payload ``seq``.
_PIPELINE_CALL_OUTCOME_TYPES = frozenset(
    {
        EventType.PIPELINE_CALL_COMPLETED,
        EventType.PIPELINE_CALL_FAILED,
    }
)

#: Turn events that resolve a proposal, keyed by payload ``turn_id``.
_CHAT_TURN_OUTCOME_TYPES = frozenset(
    {
        EventType.CHAT_TURN_COMPLETED,
        EventType.CHAT_TURN_FAILED,
        EventType.CHAT_TURN_CANCELLED,
    }
)

#: Outcomes that resolve a tool call: a ``TOOL_CALL_*`` event that is
#: not ``PROPOSED``, keyed the same way (payload ``session_id`` +
#: ``call_id``). A ``DENIED`` without a ``PROPOSED`` is proof of
#: non-execution (the hook-block path journals DENIED alone), never an
#: interrupted call — it is simply absent from the proposed set, so it
#: is never reported.
_OUTCOME_TYPES = frozenset(
    {
        EventType.TOOL_CALL_DENIED,
        EventType.TOOL_CALL_COMPLETED,
        EventType.TOOL_CALL_FAILED,
    }
)


def classify_interrupted(
    tool: str,
    *,
    pre_sha256: str | None,
    post_sha256: str | None,
    patch_sha256: str | None,
    live_sha256: str | None = None,
    live_checked: bool = False,
) -> InterruptionState:
    """Classify an interrupted call from its persisted intent (N2.3).

    The verdict is decided by comparing the live file (``live_sha256``)
    against the hashes the journal persisted at PROPOSED time:

    * a file edit (``write_file`` / ``edit_file``) with a predicted
      ``post`` that the live file matches is ``APPLIED``; one matching
      ``pre`` is ``NOT_APPLIED`` (the brief's ``pending`` — the crash
      landed before the tool ran). A creation whose file is absent is
      ``NOT_APPLIED`` (``pre`` is ``None`` and nothing exists).
    * everything else is ``UNKNOWN``: shell / git / ``apply_patch`` /
      read-only tools (``patch_sha256`` alone can never prove a patch
      landed, and a null intent proves nothing), an edit whose ``post``
      was unmakeable (the journal predicts ``None`` when the tool would
      refuse anyway — a guess there would be a lie), and a live file
      that matches neither hash (a torn write, a CRLF prior the applier
      re-joined differently, or a later overwrite) — ``UNKNOWN``, never
      a guess in either direction, and by D-6 never auto-repeated.

    ``live_checked`` is the ledger-vs-resume distinction, stated once:
    the boot sweep holds hashes but never the target path (the PROPOSED
    payload carries no path — the preview is a shape summary by
    construction), so it passes ``live_checked=False`` and every
    interrupted call classifies ``UNKNOWN`` at sweep time. The precise
    file-edit verdict is computed at resume time, when the session
    transcript names the path and the live hash can actually be read.
    """
    if tool not in _CLASSIFIABLE_TOOLS or not live_checked:
        return InterruptionState.UNKNOWN
    if post_sha256 is None:
        # The prediction was unmakeable and the journal refused to
        # guess; the sweep must not guess either.
        return InterruptionState.UNKNOWN
    if live_sha256 is None:
        # No file at the target. For a creation (``pre`` is ``None``)
        # that proves the tool never landed. For an edit against an
        # existing file it proves something deleted the file — not a
        # verdict either way.
        return (
            InterruptionState.NOT_APPLIED if pre_sha256 is None else InterruptionState.UNKNOWN
        )
    if live_sha256 == post_sha256:
        return InterruptionState.APPLIED
    if pre_sha256 is not None and live_sha256 == pre_sha256:
        return InterruptionState.NOT_APPLIED
    return InterruptionState.UNKNOWN


def _payload_text(payload: dict[str, Any], key: str) -> str | None:
    """A payload field as text, or ``None`` when absent or not text.

    The fold is total: a malformed payload (missing keys, wrong types)
    must not stop the sweep from closing the well-formed calls beside
    it, so anything unusable reads as absent.
    """
    value = payload.get(key)
    return value if isinstance(value, str) and value else None


def _payload_int(payload: dict[str, Any], key: str) -> int | None:
    """A payload field as an int, or ``None`` when absent or not an int.

    ``True`` is not 1 and a float is not a seq: both read as absent,
    keeping the fold total the same way :func:`_payload_text` does.
    """
    value = payload.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _carried_effect(payload: dict[str, Any]) -> dict[str, Any] | None:
    """The PROPOSED payload's ``effect``, re-serialized for the close.

    The window-2 carry (build spec §1.6): a mutation that landed before
    its COMPLETED row did stays compensable through the sweep's FAILED
    close. The copy is NOT verbatim — it round-trips through
    ``EffectSpec.from_payload`` → ``to_payload``, so a malformed, unknown-
    version or fact-id-smuggling shape reads as absent (the total-reader
    rule); only a well-formed v1/v2 effect rides, and what rides is the
    closed-vocabulary serialisation, never the hostile input.
    """
    raw = payload.get("effect")
    if not isinstance(raw, dict):
        return None
    spec = EffectSpec.from_payload(raw)
    if spec is None:
        return None
    return spec.to_payload()


def find_interrupted_calls(events: list[LedgerEvent]) -> list[InterruptedCall]:
    """Every PROPOSED with no DENIED / COMPLETED / FAILED, in order.

    Keyed by payload ``(session_id, call_id)`` — the same discriminator
    family the journal writes — and order-independent by construction:
    the proposed set and the outcome set are collected first, then
    subtracted, so a stray outcome that sorts oddly cannot hide a
    genuinely unclosed call. Malformed rows (a PROPOSED without usable
    session/call/tool text) are skipped rather than raised: the sweep
    survives a bad lineage by design, and one bad row must not cost the
    lineage its well-formed closes.
    """
    proposed: dict[tuple[str, str], LedgerEvent] = {}
    resolved: set[tuple[str, str]] = set()
    for event in events:
        payload = event.payload
        if event.event_type is EventType.TOOL_CALL_PROPOSED:
            session_id = _payload_text(payload, "session_id")
            call_id = _payload_text(payload, "call_id")
            if session_id is None or call_id is None:
                continue
            proposed.setdefault((session_id, call_id), event)
        elif event.event_type in _OUTCOME_TYPES:
            session_id = _payload_text(payload, "session_id")
            call_id = _payload_text(payload, "call_id")
            if session_id is None or call_id is None:
                continue
            resolved.add((session_id, call_id))
    interrupted: list[InterruptedCall] = []
    for (session_id, call_id), event in proposed.items():
        if (session_id, call_id) in resolved:
            continue
        payload = event.payload
        tool = _payload_text(payload, "tool") or ""
        interrupted.append(
            InterruptedCall(
                correlation_id=event.correlation_id,
                session_id=session_id,
                call_id=call_id,
                tool=tool,
                args_sha256=_payload_text(payload, "args_sha256"),
                isolation_level=_payload_text(payload, "isolation_level"),
                pre_sha256=_payload_text(payload, "pre_sha256"),
                post_sha256=_payload_text(payload, "post_sha256"),
                patch_sha256=_payload_text(payload, "patch_sha256"),
                effect=_carried_effect(payload),
            )
        )
    return interrupted


async def find_interrupted_calls_for_session(
    store: LedgerStore, session_id: str, *, limit: int = 10_000
) -> list[InterruptedCall]:
    """Interrupted calls for one coder session, across every lineage.

    A resumed session's calls do not live on the correlation the new
    agent build mints (`CoderAgent.build` journalises into one, and the
    CLI passes none on ``--resume`` — see ``cli/coder.py``), so this
    scans the ledger's tool-call events and keeps the rows whose
    payload names ``session_id``. Session ids are uuid hex; a payload
    from another session cannot collide. The scan fetches newest-first
    (``descending=True``) so the ``limit`` cut evicts the oldest tool
    events, never the newest: an ascending scan filtered by session
    here would silently strand the most recent (most resumable)
    sessions once the ledger passes the bound. The newest-first rows
    are reversed back to chronological order so the returned calls
    keep their ledger order. On a local-first home the tool-call set
    is small and the bound is a safety net, not a path.
    """
    since = datetime(1970, 1, 1, tzinfo=UTC)
    events = await store.events_since(
        since,
        event_types=[
            EventType.TOOL_CALL_PROPOSED,
            EventType.TOOL_CALL_DENIED,
            EventType.TOOL_CALL_COMPLETED,
            EventType.TOOL_CALL_FAILED,
        ],
        limit=limit,
        descending=True,
    )
    events.reverse()
    return [
        call
        for call in find_interrupted_calls(
            [e for e in events if _payload_text(e.payload, "session_id") == session_id]
        )
    ]


async def close_interrupted_calls(
    store: LedgerStore, calls: list[InterruptedCall]
) -> list[InterruptedCall]:
    """Close each interrupted call as ``FAILED(reason="interrupted")``.

    The row is the golden v2 FAILED shape, field for field (ADR-0046):
    ``v``, ``session_id``, ``call_id``, ``tool``, ``reason``,
    ``result_sha256`` (always ``None`` — a failed call attests no
    partial result), ``args_sha256`` and ``isolation_level``, copied
    from the PROPOSED row. The classification travels in the recovery
    report and the resume note, not in the payload. The discriminator is
    ``session:call_id:FAILED`` with ``attempt=0``, so a redelivered close
    dedupes in the store's own transaction and a second sweep is a no-op
    (each call is also found at most once: the sweep only reports calls
    with no outcome).

    v2 adds the window-2 carry: an interrupted PROPOSED row's ``effect``
    (re-serialized through the effect spec's total reader) rides the
    close, so a mutation that landed before its COMPLETED row did stays
    compensable — and a not-yet-applied one settles as a verified no-op
    when the rollback eventually executes it. An effect-less PROPOSED
    closes with the key absent, not null; a broken effect reads as
    absent and is never copied verbatim.
    """
    for call in calls:
        payload: dict[str, Any] = {
            "v": 2,
            "session_id": call.session_id,
            "call_id": call.call_id,
            "tool": call.tool,
            "reason": "interrupted",
            "result_sha256": None,
            "args_sha256": call.args_sha256,
            "isolation_level": call.isolation_level or "NONE",
        }
        if call.effect is not None:
            payload["effect"] = call.effect
        await store.append(
            LedgerEvent.create(
                call.correlation_id,
                EventType.TOOL_CALL_FAILED,
                attempt=0,
                discriminator=f"{call.session_id}:{call.call_id}:FAILED",
                payload=payload,
            )
        )
    return calls


def _is_coder_only_lineage(kinds: AbstractSet[EventType]) -> bool:
    """Whether a lineage is coder/mandate audit, never task work.

    ``kinds`` is the lineage's kind set — the distinct event types in
    its history — and it is all the determination ever reads, so a
    caller can answer this from the store's bounded DISTINCT-kind
    query instead of selecting and deserialising every event row of
    the lineage. Every non-neutral kind must be in
    :data:`_CODER_EVENT_TYPES` and there must be at least one: an empty
    history (a stale head whose rows were never written) is not
    evidence of anything, and a pure ``RECOVERY_REPLAY_COMPLETED``
    history is not a coder lineage.
    """
    non_neutral = kinds - _CODER_NEUTRAL_TYPES
    return bool(non_neutral) and non_neutral <= _CODER_EVENT_TYPES


def _is_chat_only_lineage(kinds: AbstractSet[EventType]) -> bool:
    """Whether a lineage is chat/memory-consult audit, never task work.

    Same shape as :func:`_is_coder_only_lineage`, deliberately: one rule
    per audit vocabulary, both readable at a glance, neither clever. A
    lineage mixing chat rows with task rows is *not* exempt — the task
    half decides, and the ordinary path recovers it.
    """
    non_neutral = kinds - _CHAT_NEUTRAL_TYPES
    return bool(non_neutral) and non_neutral <= _CHAT_EVENT_TYPES


def _is_pipeline_only_lineage(kinds: AbstractSet[EventType]) -> bool:
    """Whether a lineage is pipeline-platform audit, never task work.

    Same shape as the coder/chat determinations, deliberately. A run's
    lineage carries the call journal; a lineage mixing these rows with
    ``TASK_*`` rows is a task lineage the ordinary path recovers, and
    the phase-inert PIPELINE rows disturb nothing there.
    """
    non_neutral = kinds - _PIPELINE_NEUTRAL_TYPES
    return bool(non_neutral) and non_neutral <= _PIPELINE_EVENT_TYPES


def _is_thread_only_lineage(kinds: AbstractSet[EventType]) -> bool:
    """Whether a lineage is thread control-plane audit, never task work.

    Same shape as the coder/chat/pipeline determinations, deliberately. A
    thread's lineage carries its lifecycle and its mandate grant; a lineage
    mixing these rows with ``TASK_*`` rows is a task lineage the ordinary
    path recovers, and the phase-inert THREAD rows disturb nothing there.
    """
    non_neutral = kinds - _THREAD_NEUTRAL_TYPES
    return bool(non_neutral) and non_neutral <= _THREAD_EVENT_TYPES


def _is_extension_only_lineage(kinds: AbstractSet[EventType]) -> bool:
    """Whether a lineage is extension-surface audit, never task work.

    Same shape as the coder/chat/pipeline/thread determinations,
    deliberately. An install's lineage carries its gates and its
    activation; a lineage mixing these rows with ``TASK_*`` rows is a
    task lineage the ordinary path recovers, and the phase-inert
    EXTENSION rows disturb nothing there.
    """
    non_neutral = kinds - _EXTENSION_NEUTRAL_TYPES
    return bool(non_neutral) and non_neutral <= _EXTENSION_EVENT_TYPES


def _is_pipeline_package_only_lineage(kinds: AbstractSet[EventType]) -> bool:
    """Whether a lineage is pipeline-package audit, never task work.

    The fifth mirror of the same determination (W8, C8.6): a package
    install's lineage carries its stages' verdict; a lineage mixing
    these rows with ``TASK_*`` rows is a task lineage the ordinary path
    recovers, and the phase-inert package rows disturb nothing there.
    """
    non_neutral = kinds - _PIPELINE_PACKAGE_NEUTRAL_TYPES
    return bool(non_neutral) and non_neutral <= _PIPELINE_PACKAGE_EVENT_TYPES


def _discriminator_call_seq(event: LedgerEvent) -> int | None:
    """A call row's ``seq`` from its sealed ADR-0008 discriminator.

    The journal writes ``call:<seq>:<KIND>`` into a *column* of its own,
    so the identity survives the N2.6 blob stub replacing the payload —
    the same fallback ``fold_call_journal`` uses for the fold.
    """
    parts = (event.discriminator or "").split(":")
    if len(parts) != 3 or parts[0] != "call":
        return None
    try:
        return int(parts[1])
    except ValueError:
        return None


def _pipeline_call_seq(
    event: LedgerEvent, *, blob_store: BlobStoreLike | None
) -> int | None:
    """One pipeline call row's ``seq``, visible through a blob stub.

    A COMPLETED row whose ``result_json`` pushed the payload past the
    inline limit is stored as a stub carrying none of the original
    fields, ``seq`` included. When a blob store is supplied the stub is
    resolved and verified first; whatever resolution left behind (no
    store, an unresolvable blob, a malformed descriptor), the seq falls
    back to the discriminator rather than letting the row vanish from
    the scan — an invisible outcome row reads as an interrupted call,
    and the sweep would append a false FAILED for a call that finished.
    """
    payload: dict[str, Any] = event.payload
    if is_blobbed_payload(dict(payload)):
        if blob_store is not None:
            try:
                payload = resolve_blobbed_payload(dict(payload), blob_store)
            except (ValueError, PaaError):
                # An unresolvable blob degrades to the stub; the
                # discriminator below still carries the seq.
                payload = event.payload
        if is_blobbed_payload(dict(payload)):
            return _discriminator_call_seq(event)
    return _payload_int(payload, "seq")


def find_interrupted_pipeline_calls(
    events: list[LedgerEvent], *, blob_store: BlobStoreLike | None = None
) -> list[LedgerEvent]:
    """Every ``PIPELINE_CALL_PROPOSED`` with no outcome, in ledger order.

    Keyed by payload ``seq`` — the journal's own call identity — and
    collected set-against-set exactly like
    :func:`find_interrupted_chat_turns`, so ordering cannot hide a
    genuinely unclosed call. Malformed rows (a proposal without a usable
    integer seq) are skipped, never raised: the sweep survives a bad
    lineage. ``PIPELINE_RUN_DIVERGED`` is a run-level row, not a call
    outcome, so it resolves nothing here.

    Blob-backed rows count (N2.6): an oversized outcome payload is
    stored as a stub that carries none of the original fields, ``seq``
    included, and a row the scan cannot see reads as an interrupted
    call. ``blob_store``, when supplied, resolves the stub (verified —
    :func:`paa.ledger.events.resolve_blobbed_payload` checks the digest
    and the canonical bytes); with or without a store, the seq falls
    back to the sealed discriminator ``call:<seq>:<KIND>``, the identity
    that survives blobbing by design.
    """
    proposed: dict[int, LedgerEvent] = {}
    resolved: set[int] = set()
    for event in events:
        if event.event_type not in _PIPELINE_CALL_KINDS:
            continue
        seq = _pipeline_call_seq(event, blob_store=blob_store)
        if seq is None:
            continue
        if event.event_type is EventType.PIPELINE_CALL_PROPOSED:
            proposed.setdefault(seq, event)
        elif event.event_type in _PIPELINE_CALL_OUTCOME_TYPES:
            resolved.add(seq)
    return [proposed[seq] for seq in proposed if seq not in resolved]


async def close_interrupted_pipeline_calls(
    store: LedgerStore, calls: list[LedgerEvent]
) -> list[LedgerEvent]:
    """Close each interrupted call as ``PIPELINE_CALL_FAILED(reason="interrupted")``.

    The row is the golden v1 FAILED shape, field for field: ``v``,
    ``run_id``, ``seq``, ``method``, ``reason``. The discriminator is
    ``call:<seq>:FAILED`` with ``attempt=0``, so a redelivered close
    dedupes in the store's own transaction and a second sweep is a
    no-op — and a call the driver already closed as FAILED is in the
    resolved set and never reaches here, which is what makes the sweep
    safe to run beside a live run.
    """
    for event in calls:
        seq = _payload_int(event.payload, "seq")
        method = _payload_text(event.payload, "method")
        run_text = _payload_text(event.payload, "run_id")
        if seq is None:  # pragma: no cover — find_* already filtered
            continue
        await store.append(
            LedgerEvent.create(
                event.correlation_id,
                EventType.PIPELINE_CALL_FAILED,
                session_id=_session_uuid_of(run_text),
                attempt=0,
                discriminator=f"call:{seq}:FAILED",
                payload={
                    "v": 1,
                    "run_id": run_text,
                    "seq": seq,
                    "method": method or "",
                    "reason": "interrupted",
                },
            )
        )
    return calls


def find_interrupted_chat_turns(events: list[LedgerEvent]) -> list[LedgerEvent]:
    """Every ``CHAT_TURN_PROPOSED`` with no outcome, in ledger order.

    Keyed by payload ``turn_id`` — the same discriminator family the chat
    journal writes — and collected set-against-set like
    :func:`find_interrupted_calls`, so ordering cannot hide a genuinely
    unclosed turn. Malformed rows (a proposal without a usable turn id)
    are skipped, never raised: the sweep survives a bad lineage.
    """
    proposed: dict[str, LedgerEvent] = {}
    resolved: set[str] = set()
    for event in events:
        turn_id = _payload_text(event.payload, "turn_id")
        if turn_id is None:
            continue
        if event.event_type is EventType.CHAT_TURN_PROPOSED:
            proposed.setdefault(turn_id, event)
        elif event.event_type in _CHAT_TURN_OUTCOME_TYPES:
            resolved.add(turn_id)
    return [proposed[turn_id] for turn_id in proposed if turn_id not in resolved]


async def close_interrupted_chat_turns(
    store: LedgerStore, turns: list[LedgerEvent]
) -> list[LedgerEvent]:
    """Close each interrupted turn as ``CHAT_TURN_FAILED(reason="interrupted")``.

    The row is the golden v1 FAILED shape, field for field: ``v``,
    ``session_id``, ``turn_id``, ``reason``. The discriminator is
    ``<turn_id>:FAILED`` with ``attempt=0``, so a redelivered close dedupes
    in the store's own transaction, a second sweep is a no-op, and — the
    subtlety that makes the sweep safe to run beside a live session — a
    turn the *loop* already closed as FAILED is in the resolved set and
    never reaches here.
    """
    for event in turns:
        turn_id = _payload_text(event.payload, "turn_id")
        session_text = _payload_text(event.payload, "session_id")
        if turn_id is None:  # pragma: no cover — find_* already filtered
            continue
        await store.append(
            LedgerEvent.create(
                event.correlation_id,
                EventType.CHAT_TURN_FAILED,
                session_id=_session_uuid_of(session_text),
                attempt=0,
                discriminator=f"{turn_id}:FAILED",
                payload={
                    "v": 1,
                    "session_id": session_text,
                    "turn_id": turn_id,
                    "reason": "interrupted",
                },
            )
        )
    return turns


def _session_uuid_of(value: str | None) -> uuid.UUID | None:
    """Parse a payload session id back to a uuid, or ``None``.

    The chat journal writes ``str(uuid4)`` into every payload, so this
    round-trips for anything this tree wrote; a malformed row degrades to
    ``None`` instead of aborting the sweep — one corrupt payload must not
    cost the well-formed closes beside it.
    """
    if value is None:
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


class RecoveryEngine:
    """Rebuilds runtime state from the ledger after an unclean shutdown."""

    #: The lineage length at which the sweep checkpoints the projection so
    #: the next sweep can skip the replay from genesis. Short lineages are
    #: cheaper to fold than to store, so they write nothing.
    _SNAPSHOT_MIN_VERSION: Final = 50

    #: The single-flight lease key (D1 / fault class 6). RFC §1.4's
    #: ``lock:entity:*`` family: one row in the shared ``queue_locks``
    #: substrate stands for "the boot sweep", and every process that boots
    #: against the same database contends for the same row.
    _SWEEP_LOCK_KEY: Final = "lock:sweep:boot"

    #: Default lease TTL, seconds. Sized to dominate one lineage's sweep
    #: work (the fold, the appends, the checkpoint) by an order of
    #: magnitude, because the lease is refreshed before *every* lineage
    #: and again after the chain-verification phase — the TTL is the
    #: crash-recovery bound for a holder that died without releasing, so
    #: a longer TTL buys mid-sweep exclusivity at the cost of a longer
    #: wedge after a holder crash. 120 s keeps both sides honest for a
    #: sweep whose per-lineage work is milliseconds.
    _SWEEP_LOCK_TTL_SECONDS: Final = 120.0

    def __init__(
        self,
        store: LedgerStore,
        db: RelationalBackend,
        *,
        snapshotter: WorkspaceSnapshotter | None = None,
        requeuer: Requeuer | None = None,
        max_attempts: int = 3,
        verify_chains: bool = True,
        blob_store: BlobStoreLike | None = None,
        sweep_lock_ttl: float = _SWEEP_LOCK_TTL_SECONDS,
    ) -> None:
        self._store = store
        self._db = db
        self._snapshotter = snapshotter
        self._requeuer = requeuer
        self._max_attempts = max_attempts
        self._verify_chains = verify_chains
        # Optional N2.6 plumbing: resolves blobbed call rows for the
        # interrupted-call scan. Without it the scan still sees every
        # row's seq through the sealed discriminator, so an unwired
        # runtime loses resolution fidelity, never correctness.
        self._blob_store = blob_store
        self._sweep_lock_ttl = sweep_lock_ttl
        # The single-flight lease, taken from the queue substrate's
        # ownership-checked lock over the shared ``queue_locks`` table.
        # Deferred import for the same reason :meth:`_requeue` defers
        # ``StreamName``: ``ledger.recovery`` must stay importable in an
        # install without the queue package — and in that install there is
        # no requeuer either, so there is no queue-side double-drive for a
        # lease to prevent; the ledger side is idempotent by design.
        # Degrade (lease unavailable) is a loud one-time warning, not a
        # silent lock-less sweep.
        lease: SweepLease | None = None
        try:
            from paa.storage.queue.sqlite_backend import SqliteDistributedLock

            lease = SqliteDistributedLock(db)
        except Exception as exc:
            log.warning(
                "recovery.sweep_lock_unavailable",
                detail="boot sweep will run without cross-process mutual exclusion",
                error=str(exc),
            )
        self._lease = lease

    # -- checkpointing -----------------------------------------------------

    async def checkpoint(
        self,
        correlation_id: uuid.UUID,
        state_version: int,
        workspace_path: Path,
    ) -> str:
        """Record a verified filesystem checkpoint. Returns the manifest hash.

        Called before a sandbox is allowed to mutate a workspace — by the
        boot sweep at re-queue time (:meth:`_checkpoint_for_resume`), the
        last stop before execution resumes — so there is always a
        known-good state to fall back to. Without a snapshotter this
        degrades to a no-op marker rather than failing — a runtime with no
        workspace mutation still needs recovery to work.
        """
        if self._snapshotter is None:
            log.warning("recovery.checkpoint_skipped", reason="no snapshotter configured")
            return ""

        manifest = self._snapshotter.manifest(workspace_path)
        manifest_hash = self._snapshotter.manifest_hash(manifest)

        await self._db.execute(
            "INSERT INTO hot_serving_recovery_marks "
            "(id, correlation_id, state_version, workspace_path, manifest, manifest_hash, "
            " created_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(correlation_id, state_version) DO UPDATE SET "
            "workspace_path = excluded.workspace_path, manifest = excluded.manifest, "
            "manifest_hash = excluded.manifest_hash, created_at = excluded.created_at",
            (
                str(uuid.uuid4()),
                str(correlation_id),
                state_version,
                str(workspace_path),
                dumps(manifest),
                manifest_hash,
                to_iso(utc_now()),
            ),
        )
        log.debug(
            "recovery.checkpointed",
            correlation_id=str(correlation_id),
            state_version=state_version,
            files=len(manifest),
            manifest_hash=manifest_hash[:12],
        )
        return manifest_hash

    async def _latest_mark(self, correlation_id: uuid.UUID) -> dict[str, Any] | None:
        row = await self._db.fetch_one(
            "SELECT state_version, workspace_path, manifest, manifest_hash "
            "FROM hot_serving_recovery_marks WHERE correlation_id = ? "
            "ORDER BY state_version DESC LIMIT 1",
            (str(correlation_id),),
        )
        if row is None:
            return None
        return {
            "state_version": row["state_version"],
            "workspace_path": row["workspace_path"],
            "manifest": loads(row["manifest"], {}),
            "manifest_hash": row["manifest_hash"],
        }

    # -- the sweep ---------------------------------------------------------

    async def _sweep_holder(self) -> str | None:
        """Who currently holds the single-flight lease row, if anyone.

        Read straight off the substrate (not through the lock API) because
        the losing boot wants to *name* the winner in its skip reason —
        "another sweep owns the boot lease" is observability, and a row
        read cannot fail the sweep.
        """
        try:
            row = await self._db.fetch_one(
                "SELECT holder FROM queue_locks WHERE lock_key = ?", (self._SWEEP_LOCK_KEY,)
            )
        except Exception:
            return None
        return str(row["holder"]) if row is not None else None

    async def boot_sweep(self, *, limit: int = 1000) -> RecoveryReport:
        """Scan every open lineage and bring the runtime back to a sane state.

        Single-flight (D1 / fault class 6): the whole method runs under the
        cross-process lease above, so a daemon boot and a CLI boot against
        the same home cannot both drive the sweep — the loser returns a
        report that says so (``skipped_reason`` names the live holder)
        instead of waiting, so the CLI one-shot can never deadlock against
        the daemon, and it can never re-queue a task the daemon's sweep is
        already re-queuing.
        """
        started = utc_now()
        report = RecoveryReport(started_at=started, finished_at=started)
        # The pagination bound is minted *before* anything runs (chain
        # verification included): a lineage the live system touches from
        # here on is later in the ordering than the bound and drops out of
        # the scan, becoming the next boot's work instead of being swept
        # while it is being written.
        before = to_iso(started)

        lease = self._lease
        holder: str | None = None
        if lease is not None:
            holder = f"sweep:{os.getpid()}:{uuid.uuid4().hex[:8]}"
            if not await lease.acquire(self._SWEEP_LOCK_KEY, holder, self._sweep_lock_ttl):
                other = await self._sweep_holder()
                report.skipped_reason = (
                    "another live sweep owns the boot lease "
                    f"(holder={other!r}); this boot deferred to it"
                )
                log.info(
                    "recovery.sweep_deferred",
                    lock_key=self._SWEEP_LOCK_KEY,
                    holder=other,
                )
                return report
        try:
            await self._sweep_under_lease(
                report, limit=limit, lease=lease, holder=holder, before=before
            )
        finally:
            if lease is not None and holder is not None:
                # Ownership-checked: a lease that lapsed mid-sweep and was
                # taken over is *not* deleted here — only one we still own.
                await lease.release(self._SWEEP_LOCK_KEY, holder)
        report.finished_at = utc_now()
        log.info("recovery.sweep_completed", **report.summary())
        return report

    async def _sweep_under_lease(
        self,
        report: RecoveryReport,
        *,
        limit: int,
        lease: SweepLease | None,
        holder: str | None,
        before: str,
    ) -> None:
        """The sweep body, already holding the single-flight lease.

        The lease is refreshed before *every* lineage (one UPDATE on the
        lock row, negligible next to that lineage's fold and appends), and
        once more at the phase boundary — after chain verification, before
        the first page fetch — so the TTL bounds a crash *between* work
        units, never one slow unit: the acquire's first window otherwise
        has to cover ``verify_all_chains`` too, and a verification phase
        that eats it aborts every boot's sweep at lineage 0, recovering
        nothing. If the refresh ever fails — the lease lapsed, or someone
        took the key over — the sweep stops where it is: continuing would
        break the single-flight rule the lease exists to enforce, and the
        sweep's own idempotence means the next boot finishes the remainder.
        """
        if self._verify_chains:
            # A broken hash chain means history was edited or truncated. That
            # is reported, never auto-repaired — silently "fixing" tampered
            # audit history would defeat the point of having it.
            report.chain_problems = await self._store.verify_all_chains()
            if report.chain_problems:
                log.error(
                    "recovery.chain_integrity_failure",
                    affected=len(report.chain_problems),
                    detail={k[:8]: v[:2] for k, v in list(report.chain_problems.items())[:5]},
                )

        # The phase boundary: whatever of the acquire's TTL window the
        # verification phase consumed, the page-and-recovery phase starts
        # from a full one. A failed refresh here is the same honest stop
        # the per-lineage refresh performs.
        if (
            lease is not None
            and holder is not None
            and not await lease.refresh(self._SWEEP_LOCK_KEY, holder, self._sweep_lock_ttl)
        ):
            report.lease_lost = True
            log.warning(
                "recovery.sweep_lease_lost",
                lock_key=self._SWEEP_LOCK_KEY,
                scanned_so_far=report.scanned,
            )
            return

        # Keyset pagination over the *whole* open set (RFC §17.4): none of
        # the audit vocabularies is terminal, and every SKIPPED_* branch
        # writes no ledger event, so a skipped lineage freezes at its last
        # append and keeps its position in the ordering forever. A single
        # ``limit``-bounded window is therefore permanently occupied by
        # lineages the sweep skips, and any task lineage created after them
        # would never be scanned, never re-queued, never rolled back, never
        # abandoned — silently, on every boot. Paging with the
        # ``(updated_at, correlation_id)`` cursor walks past them all:
        # ``limit`` sizes a page, it does not cap the scan.
        # (``before`` arrives from the caller — see its minting site for the
        # ordering rationale.)
        seen: set[uuid.UUID] = set()
        page = await self._store.open_correlations(
            limit=limit, newest_first=True, before=before
        )
        while page:
            report.scanned += len(page)
            log.info("recovery.sweep_started", open_correlations=len(page))
            lease_lost = False
            for index, head in enumerate(page):
                # Belt-and-braces double-visit guard: the ordering is now
                # deterministic (the store tie-breaks on correlation_id), but
                # a clock with zero resolution could otherwise re-serve a
                # bumped head on the next page, and one lineage recovered
                # twice is one lineage whose report lies.
                if head.correlation_id in seen:
                    continue
                if (
                    lease is not None
                    and holder is not None
                    and not await lease.refresh(
                        self._SWEEP_LOCK_KEY, holder, self._sweep_lock_ttl
                    )
                ):
                    # Lease lapsed or was taken over: stop, honestly. The
                    # page was counted whole above, so subtract the lineages
                    # this early stop never reached — a report must state
                    # the scan it did, not the scan it intended.
                    report.scanned -= len(page) - index
                    report.lease_lost = True
                    lease_lost = True
                    log.warning(
                        "recovery.sweep_lease_lost",
                        lock_key=self._SWEEP_LOCK_KEY,
                        scanned_so_far=report.scanned,
                    )
                    break
                seen.add(head.correlation_id)
                try:
                    report.recoveries.append(await self.recover_correlation(head))
                except Exception as exc:  # one bad lineage must not abort the sweep
                    log.exception(
                        "recovery.correlation_failed", correlation_id=str(head.correlation_id)
                    )
                    report.recoveries.append(
                        CorrelationRecovery(
                            correlation_id=head.correlation_id,
                            outcome=RecoveryOutcome.UNRECOVERABLE,
                            phase=TaskPhase.FAILED,
                            detail=f"{type(exc).__name__}: {exc}",
                        )
                    )
            if lease_lost or len(page) < limit:
                break
            last = page[-1]
            # ``before`` stays pinned to the sweep's own start, so a lineage
            # the live system touches mid-sweep (its ``updated_at`` moves to
            # the tip, beyond the bound) drops out of the remaining pages and
            # becomes the next boot's work instead of being swept twice.
            page = await self._store.open_correlations(
                limit=limit,
                newest_first=True,
                before=before,
                after=(to_iso(last.updated_at), str(last.correlation_id)),
            )

    async def recover_correlation(self, head: CorrelationHead) -> CorrelationRecovery:
        """Recover one lineage. Idempotent.

        Coder sessions enter through the dedicated branch below
        (N2.3): a lineage of only coder/mandate audit events is never
        re-queued as a task, and its unclosed ``TOOL_CALL_PROPOSED``
        calls are closed as ``FAILED(reason=interrupted)``. A *mixed*
        lineage (task lifecycle plus coder audit) closes its interrupted
        coder calls too, then follows the ordinary task path — the
        closures are phase-neutral audit rows, so they disturb nothing
        downstream, and every return path below carries them for the
        operator and the resume note.
        """
        cid = head.correlation_id
        projection = await project(self._store, cid)

        if projection.state_version >= self._SNAPSHOT_MIN_VERSION:
            # The replay-snapshot path finally has a writer: a lineage this
            # long cost the sweep a full fold from genesis, and every later
            # sweep would pay it again. Checkpoint the projection at the
            # current tip so the next sweep's replay skips the history below
            # it (``project(use_snapshot=True)`` treats a missing or
            # incompatible snapshot as a cache miss, so the write is a pure
            # optimisation — a failure here is a warning, never a sweep
            # abort).
            try:
                await self._store.save_snapshot(
                    cid,
                    projection.state_version,
                    projection.model_dump(mode="json"),
                )
            except Exception as exc:
                log.warning(
                    "recovery.snapshot_save_failed",
                    correlation_id=str(cid),
                    state_version=projection.state_version,
                    error=str(exc),
                )

        if projection.is_terminal:
            # The head projection can lag if a crash landed between the ledger
            # insert and the head upsert. Repair it rather than reprocessing.
            await self._mark_head_terminal(cid)
            return CorrelationRecovery(cid, RecoveryOutcome.ALREADY_TERMINAL, projection.phase)

        if await _is_system_tier_lineage(self._store, cid):
            # PLAN:integration-fix:P009 (R-W3-002): the tier sweeper's one
            # deterministic lineage is permanently open by design and is
            # never a resumable task. Leave it open without re-queuing and
            # without a sweep audit event (an audit event would grow the
            # ledger by one per boot on a lineage that never progresses).
            log.info("recovery.skipped_system_lineage", correlation_id=str(cid))
            return CorrelationRecovery(
                cid, RecoveryOutcome.SKIPPED_SYSTEM_LINEAGE, projection.phase
            )

        events = await self._store.read_correlation(cid)
        # The sweep holds the events anyway (the interrupted-call scan
        # needs them), so the kind set is derived in place; the
        # classifiers take only that set, which is the same answer the
        # bounded store query hands a /health poll or TUI rebuild.
        kinds = {e.event_type for e in events}
        interrupted = find_interrupted_calls(events)
        if _is_coder_only_lineage(kinds):
            # Coder/mandate audit only (ADR-0046): never task work. No
            # workspace reconcile — a blanket rollback would discard
            # applied edits the model must be told about (D-6) — no
            # requeue, no sweep audit event; the closes below are the
            # only rows this sweep writes here.
            await close_interrupted_calls(self._store, interrupted)
            log.info(
                "recovery.skipped_coder_lineage",
                correlation_id=str(cid),
                interrupted=len(interrupted),
            )
            return CorrelationRecovery(
                cid,
                RecoveryOutcome.SKIPPED_CODER_LINEAGE,
                projection.phase,
                interrupted=interrupted,
            )

        if _is_chat_only_lineage(kinds):
            # Chat/memory-consult audit only (W4): never task work, for the
            # same reason a coder lineage is not — all nine types are
            # phase-inert, so without the exemption every open session
            # would be re-queued as a task on every boot, forever. No
            # workspace reconcile (a conversation never had one), no
            # requeue, no sweep audit event; the only rows written here
            # close turns a crash left proposed-but-outcome-less.
            interrupted_turns = find_interrupted_chat_turns(events)
            await close_interrupted_chat_turns(self._store, interrupted_turns)
            log.info(
                "recovery.skipped_chat_lineage",
                correlation_id=str(cid),
                interrupted_turns=len(interrupted_turns),
            )
            return CorrelationRecovery(
                cid,
                RecoveryOutcome.SKIPPED_CHAT_LINEAGE,
                projection.phase,
                interrupted=interrupted,
            )

        if _is_pipeline_only_lineage(kinds):
            # Pipeline-platform audit only (W6, C6.2): never task work. A
            # journalled run resumes by replaying its call journal
            # (paa.pipelines.replay), never by re-queuing it as a task;
            # no workspace reconcile, no requeue, no sweep audit event.
            # The only rows written here close calls a crash left
            # proposed-but-outcome-less, so the replay path sees a FAILED
            # row it can classify instead of an eternal proposal.
            interrupted_calls = find_interrupted_pipeline_calls(
                events, blob_store=self._blob_store
            )
            await close_interrupted_pipeline_calls(self._store, interrupted_calls)
            log.info(
                "recovery.skipped_pipeline_lineage",
                correlation_id=str(cid),
                interrupted_calls=len(interrupted_calls),
            )
            return CorrelationRecovery(
                cid,
                RecoveryOutcome.SKIPPED_PIPELINE_LINEAGE,
                projection.phase,
                interrupted=interrupted,
            )

        if _is_thread_only_lineage(kinds):
            # Thread control-plane audit only (W7, C7.5): never task work.
            # A thread is resumed by opening the next segment under it,
            # never by re-queuing it as a task; no workspace reconcile (a
            # crashed segment's half-written tree is the operator's to
            # inspect with the chain, not something this sweep quietly
            # reverts), no requeue, no sweep audit event. The sweep also
            # writes nothing to close an open segment in v1: the engine
            # closes it as interrupted the next time the thread is touched,
            # and until then `paa thread show` states it as open.
            log.info("recovery.skipped_thread_lineage", correlation_id=str(cid))
            return CorrelationRecovery(
                cid,
                RecoveryOutcome.SKIPPED_THREAD_LINEAGE,
                projection.phase,
                interrupted=interrupted,
            )

        if _is_extension_only_lineage(kinds):
            # Chat extension-surface audit only (W8, C8.4): never task
            # work. An install is re-driven by the operator running the
            # installer again, never by re-queuing it as a task; the
            # gates are atomic so there is no half-install to reconcile,
            # and a skill's invocations journal their own TOOL_CALL_*
            # lineages the coder path above already closes. No workspace
            # reconcile, no requeue, no sweep audit event.
            log.info("recovery.skipped_extension_lineage", correlation_id=str(cid))
            return CorrelationRecovery(
                cid,
                RecoveryOutcome.SKIPPED_EXTENSION_LINEAGE,
                projection.phase,
                interrupted=interrupted,
            )

        if _is_pipeline_package_only_lineage(kinds):
            # Pipeline-package audit only (W8, C8.6): never task work.
            # The same operator-action rule the extension surface states,
            # for the kind that carries a capability review and a
            # conformance run: a refused install is a decision, not a
            # crash to recover from, and the conformance runs it drove
            # before the refusal are closed runs on their own lineages.
            # No workspace reconcile, no requeue, no sweep audit event.
            log.info("recovery.skipped_pipeline_package_lineage", correlation_id=str(cid))
            return CorrelationRecovery(
                cid,
                RecoveryOutcome.SKIPPED_PIPELINE_PACKAGE_LINEAGE,
                projection.phase,
                interrupted=interrupted,
            )

        await close_interrupted_calls(self._store, interrupted)

        if projection.phase is TaskPhase.AWAITING_HUMAN:
            # Never auto-clear a human gate. A crash must not be interpretable
            # as consent.
            log.info("recovery.parked_on_human_gate", correlation_id=str(cid))
            return CorrelationRecovery(
                cid,
                RecoveryOutcome.PARKED_HUMAN,
                projection.phase,
                detail=projection.awaiting_reason,
                interrupted=interrupted,
            )

        if projection.attempts >= self._max_attempts:
            await self._abandon(projection, reason="retry ceiling exceeded during recovery")
            return CorrelationRecovery(
                cid,
                RecoveryOutcome.ABANDONED,
                projection.phase,
                detail=f"attempts={projection.attempts} >= max={self._max_attempts}",
                interrupted=interrupted,
            )

        drifted, restored, residual = await self._reconcile_workspace(projection)

        if drifted:
            await self._record_rollback(projection, drifted, restored)
            outcome = RecoveryOutcome.ROLLED_BACK
        else:
            outcome = RecoveryOutcome.RESUMED

        # Before the re-queue hands the lineage back into flight: the
        # sandbox may mutate the workspace the moment execution resumes,
        # and without a mark the next crash's drift has no baseline to be
        # measured against (see _checkpoint_for_resume).
        if residual:
            # A raced restore must NOT become the new baseline. The
            # checkpoint is taken after *successful* reconciliation for the
            # same reason it is taken after reconciliation at all: a mark
            # over the raced tree would launder the concurrent writer's
            # surviving write into "known-good", and the drift the next
            # sweep should have measured would have vanished into the
            # baseline. The old mark stands, the residual is named above,
            # and the next sweep settles it against that same mark.
            log.warning(
                "recovery.checkpoint_skipped_after_raced_restore",
                correlation_id=str(cid),
                residual=len(residual),
            )
        else:
            await self._checkpoint_for_resume(projection)
        await self._requeue(projection)
        await self._record_sweep(projection, outcome, drifted)
        detail: str | None = None
        if residual:
            # A concurrent writer raced the restore (D3 / fault class 7):
            # name it, never absorb it. The paths listed are the ones the
            # *next* sweep will measure against the same mark and roll
            # back, so the operator reading this record can tell a
            # completed rollback from a raced one.
            detail = (
                "workspace restore raced a concurrent writer; "
                f"{len(residual)} path(s) still drift from the checkpoint: "
                f"{', '.join(residual[:5])}"
            )
        elif (
            outcome is RecoveryOutcome.RESUMED
            and projection.workspace_path
            and self._snapshotter is None
        ):
            # The workspace was not checked — ``_reconcile_workspace``
            # returned empty by construction, because there is no snapshotter
            # to compare against — so this resume is not a verified one.
            # Carrying the fact in the record (rather than minting a new
            # outcome, which would break every consumer of ``RESUMED``) keeps
            # the sweep's report from asserting a check that did not run.
            detail = "workspace not checked: no snapshotter configured"
        return CorrelationRecovery(
            cid,
            outcome,
            projection.phase,
            drifted,
            restored,
            detail=detail,
            interrupted=interrupted,
        )

    async def _record_sweep(
        self,
        projection: TaskProjection,
        outcome: RecoveryOutcome,
        drifted: Sequence[str],
    ) -> None:
        """Append the recovery audit event, unless nothing has changed since
        the last sweep.

        Idempotency subtlety: keying the event on ``state_version`` does not
        work, because appending the audit event *itself* bumps that version.
        Sweep N would write ``sweep-vK``, leaving the lineage at ``K+1``, and
        sweep N+1 would then write a distinct ``sweep-v(K+1)`` — the ledger
        would grow by one event per boot forever on a task that never
        progresses.

        Instead: if the newest event in the lineage is already a recovery
        audit event, no real work has happened in between, so there is nothing
        new to record. Suppressing it here keeps repeated sweeps genuinely
        no-op while still recording every sweep that follows real progress.
        """
        cid = uuid.UUID(projection.correlation_id)
        latest = await self._store.latest_event(cid)
        if latest is not None and latest.event_type is EventType.RECOVERY_REPLAY_COMPLETED:
            log.debug("recovery.sweep_event_suppressed", correlation_id=str(cid))
            return

        await self._store.append(
            LedgerEvent.create(
                cid,
                EventType.RECOVERY_REPLAY_COMPLETED,
                session_id=_session_uuid(projection),
                payload={
                    "outcome": outcome.value,
                    "phase": projection.phase.value,
                    "replayed_to_version": projection.state_version,
                    "drifted_paths": list(drifted)[:50],
                },
                discriminator=f"sweep-v{projection.state_version}",
            )
        )

    # -- workspace reconciliation -----------------------------------------

    async def _checkpoint_for_resume(self, projection: TaskProjection) -> None:
        """Checkpoint the workspace a resumed task is about to mutate.

        This is the write that was missing: ``checkpoint`` existed but
        nothing called it, so no mark ever landed in
        ``hot_serving_recovery_marks`` and :meth:`_reconcile_workspace`
        always took its "no mark" branch — the restore/rollback path
        could never fire outside tests.

        The re-queue below is the last stop before a sandbox may mutate
        the tree again, so the mark taken here is the known-good state
        the *next* crash falls back to. It is taken **after**
        reconciliation, never before: a pre-reconcile mark would overwrite
        the existing baseline with the drifted tree it is about to fix,
        and after a restore the re-written manifest is the restored one,
        so the baseline survives intact. A restore that a concurrent
        writer *raced* (residual drift in :meth:`_reconcile_workspace`'s
        return) is the one case the caller must not checkpoint at all —
        see the raced-restore note at the call site. Tasks with no
        workspace (the common case) and engines with no snapshotter
        checkpoint nothing, exactly as :meth:`checkpoint`'s own
        degradation rules say. The first sweep of a lineage cannot detect
        drift — no baseline exists yet — and this call is what
        establishes it.
        """
        if self._snapshotter is None or not projection.workspace_path:
            return
        await self.checkpoint(
            uuid.UUID(projection.correlation_id),
            projection.state_version,
            Path(projection.workspace_path),
        )

    async def _reconcile_workspace(
        self, projection: TaskProjection
    ) -> tuple[list[str], list[str], list[str]]:
        """Compare disk against the last checkpoint; restore on divergence.

        Returns ``(drifted_paths, restored_paths, residual_paths)``. Both of
        the first two empty means the filesystem matched the ledger's view
        and nothing was touched; ``residual_paths`` is non-empty only when a
        writer raced the restore (see below) and names what still differs
        from the checkpoint after it.
        """
        cid = uuid.UUID(projection.correlation_id)
        if self._snapshotter is None or not projection.workspace_path:
            return [], [], []

        mark = await self._latest_mark(cid)
        if mark is None:
            # Nothing was ever checkpointed, so nothing can have drifted from
            # a checkpoint. Not an error — tasks that never touched disk are
            # the common case.
            return [], [], []

        root = Path(mark["workspace_path"])
        if not root.exists():
            log.warning("recovery.workspace_missing", correlation_id=str(cid), path=str(root))
            return [], [], []

        expected: dict[str, str] = mark["manifest"]
        actual = self._snapshotter.manifest(root)

        if self._snapshotter.manifest_hash(actual) == mark["manifest_hash"]:
            return [], [], []

        drifted = sorted(
            set(expected) ^ set(actual)
            | {p for p in set(expected) & set(actual) if expected[p] != actual[p]}
        )
        log.warning(
            "recovery.workspace_drift_detected",
            correlation_id=str(cid),
            drifted=len(drifted),
            sample=drifted[:5],
        )
        restored = self._snapshotter.restore(root, expected)
        log.info("recovery.workspace_restored", correlation_id=str(cid), restored=len(restored))

        # Post-restore verification (D3 / fault class 7): the sweep reports
        # the tree it actually left, never the tree it intended to leave. A
        # concurrent writer that lands during or right after the restore
        # survives it — the restore only rewrites what the *pre-restore*
        # manifest read saw — and without this re-read the sweep would
        # claim a rollback that did not hold, silently absorbing the
        # racing write. Single-writer-per-lineage during the reconcile
        # window is a documented precondition; violating it is *detected*
        # here (the residual is named, logged, and carried on the recovery
        # record) and settled by the next sweep, which measures the drift
        # against the same mark and rolls it back with a ledger row. One
        # verification, no retry loop: a writer that keeps writing is
        # unbounded, and the honest reconcile is detect-name-settle-next.
        post = self._snapshotter.manifest(root)
        if self._snapshotter.manifest_hash(post) == mark["manifest_hash"]:
            return drifted, restored, []
        residual = sorted(
            set(expected) ^ set(post)
            | {p for p in set(expected) & set(post) if expected[p] != post[p]}
        )
        log.warning(
            "recovery.workspace_restore_raced",
            correlation_id=str(cid),
            residual=len(residual),
            sample=residual[:5],
        )
        return drifted, restored, residual

    async def _record_rollback(
        self, projection: TaskProjection, drifted: Sequence[str], restored: Sequence[str]
    ) -> None:
        cid = uuid.UUID(projection.correlation_id)
        mark = await self._latest_mark(cid)
        if (
            mark is not None
            and projection.checkpoint_manifest_hash is not None
            and mark["manifest_hash"] != projection.checkpoint_manifest_hash
        ):
            # The mark is what was actually restored (the reconciliation above
            # restored the tree from it), so the event below records the mark's
            # hash — but a projection whose checkpoint hash disagrees with it
            # is carrying stale checkpoint metadata, and saying so beats
            # recording two hashes as if they agreed.
            log.warning(
                "recovery.rollback_mark_disagrees_with_projection",
                correlation_id=projection.correlation_id,
                mark_hash=str(mark["manifest_hash"])[:12],
                projection_hash=str(projection.checkpoint_manifest_hash)[:12],
            )
        await self._store.append(
            LedgerEvent.create(
                cid,
                EventType.STATE_ROLLBACK_TRIGGERED,
                session_id=_session_uuid(projection),
                payload={
                    "reason": "post_crash_workspace_drift",
                    "drifted_paths": list(drifted)[:100],
                    "restored_paths": list(restored)[:100],
                    "restored_manifest_hash": mark["manifest_hash"] if mark else None,
                    # The restore point is the step the workspace was actually
                    # restored to. Under the documented checkpoint cadence — a
                    # mark is taken before the in-flight step is allowed to
                    # mutate the tree — the latest checkpoint already contains
                    # every completed step's effect, so the consistent boundary
                    # is the in-flight step: steps below ``current_step_index``
                    # are done and their effects are on disk. The old
                    # ``min(completed_steps)`` was 0 in every normal run (steps
                    # are 0-indexed), which marked already-restored steps
                    # not-done and resumed at step 0 — re-executing effects
                    # that are already on disk, the duplication the D-6 rule
                    # warns about. The replay fold consumes this value as the
                    # step boundary (``completed_steps`` keeps ``s <
                    # restored_to``), so this value must describe the restored
                    # workspace, not the projection's oldest completed step.
                    "restored_step_index": projection.current_step_index,
                },
                attempt=projection.rollback_count,
                discriminator=f"recovery-v{projection.state_version}",
            )
        )

    async def _abandon(self, projection: TaskProjection, *, reason: str) -> None:
        await self._store.append(
            LedgerEvent.create(
                uuid.UUID(projection.correlation_id),
                EventType.TASK_ABANDONED,
                session_id=_session_uuid(projection),
                payload={"reason": reason, "attempts": projection.attempts},
                discriminator=f"recovery-v{projection.state_version}",
            )
        )
        log.warning(
            "recovery.abandoned", correlation_id=projection.correlation_id, reason=reason
        )

    async def _mark_head_terminal(self, correlation_id: uuid.UUID) -> None:
        await self._db.execute(
            "UPDATE system_state_correlation_head SET is_terminal = 1, updated_at = ? "
            "WHERE correlation_id = ?",
            (to_iso(utc_now()), str(correlation_id)),
        )

    async def _requeue(self, projection: TaskProjection) -> None:
        """Put a recovered lineage back into flight.

        Enqueue failure is logged but non-fatal: the ledger already records the
        task as open, so a later sweep will retry. Losing the queue message is
        recoverable; losing the sweep is not.

        The re-queue is idempotent (D2 / fault class 6, the sequential leg):
        the call goes through the queue layer's ``requeue_if_absent``
        (T-306's primitive, both backends), which suppresses the enqueue
        when a *still-live* message for this lineage already drives it — a
        ``status IN ('ready', 'claimed')`` row on the sqlite substrate, a
        scan of the still-present stream entries plus the delayed side
        table on the redis topology. The queue's plain ``enqueue`` has no
        correlation dedupe of its own, so this guarded form is the only
        thing standing between a re-sweep and a task driven twice; without
        it every fresh boot of any process re-enqueued every open lineage,
        in direct violation of this module's own idempotence design rule.

        A requeuer without the guarded method — a test double; the
        ``Requeuer`` protocol only promises ``enqueue`` — keeps the raw
        enqueue contract, and the single-flight lease remains its
        mutual-exclusion story. The guarded form's own admission is atomic
        (one write transaction on the sqlite substrate, a ``SET NX``
        marker on redis), so *concurrent requeues* cannot double-enqueue;
        repeated *boots* are what this door makes idempotent.
        """
        if self._requeuer is None:
            return
        try:
            from paa.storage.queue.base import StreamName

            stream = StreamName.ORCHESTRATOR_CORE
        except Exception:  # queue package not present in a minimal install
            stream = "orchestrator:core"  # type: ignore[assignment]

        payload = {
            "correlation_id": projection.correlation_id,
            "session_id": projection.session_id,
            "resume_phase": projection.phase.value,
            "resume_step_index": projection.current_step_index,
            "recovered": True,
        }
        # ``Any`` on purpose: the declared attribute type is the broad
        # ``Requeuer`` protocol (enqueue-only), and the guarded form is an
        # optional capability resolved at the call site — the runtime wires
        # the real queue here, and a ``getattr`` keeps the fallback
        # structural instead of an isinstance against a queue class this
        # module must stay importable without (the substrate-neutral probe
        # this replaces was exactly that coupling, and answered "no live
        # message" for every non-sqlite requeuer — the redis re-sweep
        # double-enqueue R-W3-001 named).
        requeuer: Any = self._requeuer
        requeue_if_absent: Any = getattr(requeuer, "requeue_if_absent", None)
        try:
            if requeue_if_absent is not None:
                message = await requeue_if_absent(
                    stream, payload, correlation_id=projection.correlation_id
                )
                if message is None:
                    log.info(
                        "recovery.requeue_suppressed",
                        correlation_id=projection.correlation_id,
                        reason="a live queue message already drives this lineage",
                    )
                return
            await requeuer.enqueue(
                stream, payload, correlation_id=projection.correlation_id
            )
        except Exception as exc:
            log.error(
                "recovery.requeue_failed",
                correlation_id=projection.correlation_id,
                error=str(exc),
            )


async def _is_system_tier_lineage(store: LedgerStore, cid: uuid.UUID) -> bool:
    """Whether ``cid`` is the sweeper's deterministic TIER-only lineage.

    The match is **exact** — one UUID, never a prefix or pattern — so no
    real task can be exempted by a near-miss id. The TIER-only half
    guards the other direction: the sweeper CID with any non-``TIER_*``
    event is not exempted (that history would mean the id was reused
    for task work, which must stay recoverable).

    The CID constant is imported function-locally: ``memory.tier`` writes
    through ``ledger.store``, and keeping ``ledger.recovery`` importable
    without the tier module on the path mirrors the deferred-import
    precedent in :meth:`RecoveryEngine._requeue` (``StreamName``). The
    constant is a leaf ``uuid5`` of a fixed namespace, so deferring the
    import costs nothing at call time.
    """
    from paa.memory.tier import TIER_SWEEPER_CORRELATION_ID

    if cid != TIER_SWEEPER_CORRELATION_ID:
        return False
    kinds = await store.read_correlation_event_types(cid)
    return bool(kinds) and kinds <= _TIER_SWEEP_KINDS


def _session_uuid(projection: TaskProjection) -> uuid.UUID | None:
    """The projection's session id as a UUID, or ``None`` when it has none.

    The projection carries the session id as *text* — it is a replayed field
    and the projection has to stay JSON-serialisable — while the ledger event
    carries it as a UUID. The two are not the same value type, and the
    conversion has to be explicit.

    An empty string is not a session id: a projection carrying one is a
    projection with no session. The ``and`` idiom that used to stand here
    returned the empty string *itself* — neither a UUID nor ``None`` — which
    the event's validation then rejected. The rejection did not stop the
    sweep, which survives a bad lineage by design, but it cost that lineage
    its recovery record: no ``RECOVERY_REPLAY_COMPLETED`` was written, and the
    lineage was reported as UNRECOVERABLE — a request for a human to look at
    it. Guarding on the value rather than on its truth keeps the two cases
    apart: no session is ``None``, and a session is a UUID.

    A value that is neither empty nor a UUID is *corruption* rather than an
    absent session, and it is left to raise: ``uuid.UUID`` rejects it, and
    the sweep reports that lineage as unrecoverable rather than writing an
    audit event that claims a session the projection cannot name. The
    ``NewType`` discipline over ``CorrelationId``/``SessionId``/``TaskId``
    exists to catch a transposed id, and a value that is not a UUID at all is
    the same class of mistake.
    """
    return uuid.UUID(projection.session_id) if projection.session_id else None


#: The tier sweeper's whole vocabulary, in one place: its single
#: deterministic lineage is exempted from task surfaces and from the
#: sweep only while it holds TIER rows and nothing else.
_TIER_SWEEP_KINDS = frozenset({EventType.TIER_DEMOTED, EventType.TIER_ARCHIVED})


_TASK_AUDIT_CANDIDATE_TYPES = (
    _CODER_EVENT_TYPES
    | _CHAT_EVENT_TYPES
    | _PIPELINE_EVENT_TYPES
    | _THREAD_EVENT_TYPES
    | _EXTENSION_EVENT_TYPES
    | _PIPELINE_PACKAGE_EVENT_TYPES
    | _CODER_NEUTRAL_TYPES
    | _CHAT_NEUTRAL_TYPES
    | _PIPELINE_NEUTRAL_TYPES
    | _THREAD_NEUTRAL_TYPES
    | _EXTENSION_NEUTRAL_TYPES
    | _PIPELINE_PACKAGE_NEUTRAL_TYPES
    | _TIER_SWEEP_KINDS
)


def is_task_lineage(correlation_id: uuid.UUID, kinds: AbstractSet[EventType]) -> bool:
    """Return whether an open lineage represents task work.

    ``kinds`` is the lineage's kind set — the distinct event types in its
    history — and classification never needs more than that: the caller
    reads it from the store's bounded DISTINCT-kind query
    (:meth:`LedgerStore.read_correlation_event_types`) instead of
    selecting and deserialising every event row of the lineage, so a
    /health poll, a TUI rebuild or a watchdog check classifies audit
    heads without an O(events) read per head.

    Only the audit-only vocabularies already used by the recovery sweep are
    exempted. Mixed histories and unknown future event types remain visible
    as tasks (fail closed against hiding real work). Empty histories also
    remain visible because a stale/corrupt head is not proof of audit.
    """
    if not kinds:
        return True
    if (
        _is_coder_only_lineage(kinds)
        or _is_chat_only_lineage(kinds)
        or _is_pipeline_only_lineage(kinds)
        or _is_thread_only_lineage(kinds)
        or _is_extension_only_lineage(kinds)
        or _is_pipeline_package_only_lineage(kinds)
    ):
        return False

    # The tier sweeper has one stable UUID and a TIER-only vocabulary. Do
    # not exempt a near-match or a lineage reused for ordinary task work.
    from paa.memory.tier import TIER_SWEEPER_CORRELATION_ID

    return not (
        correlation_id == TIER_SWEEPER_CORRELATION_ID and kinds <= _TIER_SWEEP_KINDS
    )


async def open_task_correlations(
    store: LedgerStore,
    *,
    limit: int | None = None,
    newest_first: bool = False,
    page_size: int = 10_000,
    max_scanned: int | None = None,
) -> list[CorrelationHead]:
    """Page non-terminal heads and return only actual task lineages.

    Audit-only histories remain in the append-only ledger for inspection, but
    are excluded from task dashboards and watchdogs. ``limit`` applies to
    returned tasks rather than scanned heads, so thousands of old audit rows
    cannot hide newer real tasks.

    Classification of an audit-candidate head reads only the lineage's
    distinct event kinds (one bounded ``SELECT DISTINCT`` per head), never
    its events — a poll must not deserialise every audit row in the ledger
    to decide that none of them is a task.

    Unknown, mixed, empty or unreadable histories are retained in the result.
    A classification failure must never hide potentially real task work.
    """
    if limit is not None and limit <= 0:
        return []
    if page_size <= 0:
        raise ValueError(f"page_size must be positive, got {page_size}")
    if max_scanned is not None and max_scanned <= 0:
        return []

    task_heads: list[CorrelationHead] = []
    scanned = 0
    after: tuple[str, str] | None = None
    seen: set[str] = set()
    while True:
        page = await store.open_correlations(
            limit=page_size, newest_first=newest_first, after=after
        )
        if not page:
            break
        for head in page:
            if max_scanned is not None and scanned >= max_scanned:
                return task_heads
            scanned += 1
            cid = head.correlation_id
            key = str(cid)
            if key in seen:
                continue
            seen.add(key)
            latest = getattr(head, "latest_event_type", None)
            if latest is None:
                # Older projections and unknown head shapes are uncertain;
                # keep them visible rather than hiding task work.
                task_heads.append(head)
            else:
                latest_kind = getattr(latest, "value", latest)
                if latest_kind not in _TASK_AUDIT_CANDIDATE_TYPES:
                    task_heads.append(head)
                else:
                    try:
                        kinds = await store.read_correlation_event_types(cid)
                    except Exception as exc:  # keep uncertain lineages visible
                        log.warning(
                            "recovery.task_lineage_classification_failed",
                            correlation_id=key,
                            error=type(exc).__name__,
                        )
                        task_heads.append(head)
                    else:
                        if is_task_lineage(cid, kinds):
                            task_heads.append(head)
            if limit is not None and len(task_heads) >= limit:
                return task_heads
        last = page[-1]
        after = (to_iso(last.updated_at), str(last.correlation_id))
        if len(page) < page_size:
            break
    return task_heads
