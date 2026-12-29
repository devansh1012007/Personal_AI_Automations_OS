"""Core domain types for the cognitive runtime.

This module is the vocabulary every other subsystem imports. It has no
dependencies beyond the standard library and pydantic so that it can be
imported from anywhere without creating cycles.

Deviations from the v4.0 RFC are recorded inline and in ``docs/adr/``.
"""

from __future__ import annotations

import enum
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, NewType, cast

__all__ = [
    "AMBIENT_CHANNELS",
    "AMBIENT_CONTENT_PREVIEW_CHARS",
    "AMBIENT_DECISIONS",
    "AMBIENT_PAYLOAD_SCHEMA_VERSION",
    "MODALITY_PROFILES",
    "TERMINAL_EVENTS",
    "AgentRole",
    "ComplexityModality",
    "CorrelationId",
    "EligibilityDecidedPayload",
    "EventType",
    "ModalityProfile",
    "Permission", "PermissionMode",
    "PolicyProfile",
    "SessionId",
    "TaskId",
    "TriggerReceivedPayload",
    "as_text",
    "as_uuid",
    "new_correlation_id",
    "new_session_id",
    "new_task_id",
]

# ---------------------------------------------------------------------------
# Identifiers
#
# These are NewTypes over UUID rather than bare strings. The runtime threads a
# lot of different ids through the same call signatures (correlation, session,
# task, event); making them distinct types means mypy catches transposed
# arguments, which is the single most common bug class in event-sourced code.
# ---------------------------------------------------------------------------

CorrelationId = NewType("CorrelationId", uuid.UUID)
SessionId = NewType("SessionId", uuid.UUID)
TaskId = NewType("TaskId", uuid.UUID)


def new_correlation_id() -> CorrelationId:
    """Mint a correlation id — the lineage key for one task from request to commit."""
    return CorrelationId(uuid.uuid4())


def new_session_id() -> SessionId:
    """Mint a session id — the isolation boundary for one workspace."""
    return SessionId(uuid.uuid4())


def new_task_id() -> TaskId:
    return TaskId(uuid.uuid4())


def as_uuid(value: str | uuid.UUID) -> uuid.UUID:
    """Coerce a stored identifier to a :class:`uuid.UUID`.

    The same row is read through two substrates. SQLite stores an id as TEXT
    and hands back a ``str``; a Postgres ``UUID`` column hands back a
    :class:`uuid.UUID`. ``uuid.UUID(existing_uuid)`` is a ``TypeError`` — it
    accepts a string and nothing else — so a repository that re-wraps the
    value it just read works on one substrate and raises on the other. The
    coercion belongs here, next to the id vocabulary, so that no repository
    has to know which substrate produced the row.

    A malformed string raises :class:`ValueError` from :func:`uuid.UUID`,
    which is the same failure the caller would have seen from the direct
    call — this widens the accepted *type*, it does not soften the check.
    """
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(value)


def as_text(value: str | uuid.UUID) -> str:
    """Coerce a stored identifier to its canonical text form.

    The mirror of :func:`as_uuid`, for the other direction. A Postgres
    ``UUID`` column hands back a :class:`uuid.UUID`, and the models that
    carry an id declare it as a ``str`` — the ledger's events, the cold
    lake's signals, the queue's messages. The model is the contract, so
    the *reader* coerces, and the two substrates produce the same value.

    The text form is the canonical hyphenated lowercase form, which is
    what SQLite stores, so the two agree byte for byte.

    A value that is neither a ``str`` nor a :class:`uuid.UUID` raises
    :class:`TypeError`, exactly as :func:`as_uuid` does for the same
    mistake. This used to return whatever it was handed — ``as_text(5)``
    produced the integer ``5`` under a signature that promised a string —
    and a silent pass-through is how a value that arrived as something
    else entirely reaches a model that declares it as text.

    ``None`` is **not** accepted, and a NULL is never turned into the
    string ``"None"`` or ``""``. A nullable column is guarded at the call
    site — ``as_text(row["x"]) if row["x"] else None`` — which is the
    same pattern :func:`as_uuid` is used with everywhere else.
    """
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, str):
        return value
    raise TypeError(
        f"cannot coerce a {type(value).__name__} to text: expected str or UUID"
    )


# ---------------------------------------------------------------------------
# Ledger event vocabulary
# ---------------------------------------------------------------------------


class EventType(str, enum.Enum):
    """Every state transition the runtime can record.

    SPEC DEVIATION (docs/adr/0008): the RFC's ``system_state.transition_event``
    ENUM declares 10 members, but the RFC's own "Main User Flow" and
    self-improvement sections reference ``POLICY_CLEARED``,
    ``CRITIQUE_CONCLUDED``, ``MUTATION_COMMITTED`` and ``USER_CORRECTION``,
    none of which are in that ENUM. A ledger that cannot record the events its
    own happy path emits is not a ledger, so the vocabulary is completed here.

    Members are ordered along the canonical task lifecycle.
    """

    # -- intake ------------------------------------------------------------
    TASK_REQUESTED = "TASK_REQUESTED"
    TASK_QUEUED = "TASK_QUEUED"

    # -- context + planning ------------------------------------------------
    CONTEXT_HYDRATION_REQUESTED = "CONTEXT_HYDRATION_REQUESTED"
    CONTEXT_HYDRATED = "CONTEXT_HYDRATED"
    PLAN_COMPILED = "PLAN_COMPILED"

    # -- policy ------------------------------------------------------------
    POLICY_CLEARED = "POLICY_CLEARED"
    POLICY_BLOCKED = "POLICY_BLOCKED"
    SECURITY_VIOLATION = "SECURITY_VIOLATION"

    # -- execution ---------------------------------------------------------
    EXECUTION_STARTED = "EXECUTION_STARTED"
    EXECUTION_COMPLETED = "EXECUTION_COMPLETED"
    EXECUTION_FAILED = "EXECUTION_FAILED"

    # -- human gates -------------------------------------------------------
    AWAITING_HUMAN_ATTESTATION = "AWAITING_HUMAN_ATTESTATION"
    HUMAN_GATE_CLEARED = "HUMAN_GATE_CLEARED"
    HUMAN_GATE_REJECTED = "HUMAN_GATE_REJECTED"

    # -- validation + commit ----------------------------------------------
    CRITIQUE_CONCLUDED = "CRITIQUE_CONCLUDED"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    MUTATION_COMMITTED = "MUTATION_COMMITTED"

    # -- recovery ----------------------------------------------------------
    STATE_ROLLBACK_TRIGGERED = "STATE_ROLLBACK_TRIGGERED"
    RECOVERY_REPLAY_COMPLETED = "RECOVERY_REPLAY_COMPLETED"

    # -- learning signals --------------------------------------------------
    USER_CORRECTION = "USER_CORRECTION"
    MODEL_ESCALATED = "MODEL_ESCALATED"

    # -- operator steering (#306) ------------------------------------------
    # A steering message from the operator to a running task's planner or
    # executor (the API's POST /tasks/{id}/message). Deliberately NOT
    # USER_CORRECTION: that type is the reflection engine's friction signal
    # (improvement/reflection.py tallies one per domain per event, and
    # observability/runs.py joins it into the correction rate), and guidance
    # mid-flight is not friction — recording steering as corrections would
    # push every steered domain toward the high-friction classification the
    # self-improvement loop acts on. It maps to `_NO_PHASE_CHANGE` in
    # ledger/replay.py (never `_PHASE_MAP`) and is not in TERMINAL_EVENTS:
    # a message neither closes a lineage nor advances its phase. Idempotency
    # (ADR-0008): the message's ordinal within the lineage rides the
    # `attempt` slot — the record_correction house pattern — so every
    # message after the first mints a distinct key and lands, where the
    # discriminator-less shape suppressed all but the first.
    TASK_STEERING_MESSAGE = "TASK_STEERING_MESSAGE"

    # -- lifecycle ---------------------------------------------------------
    TASK_ABANDONED = "TASK_ABANDONED"

    # -- memory tiers (PLAN:integration-fix:P009) --------------------------
    # Fact-scoped lifecycle, NOT task lifecycle (ADR-0037). Tier state is
    # folded by the tier-dict helper `apply_tier_event` in ledger/replay.py,
    # never by TaskProjection. Payload contract for both members:
    #   {fact_id: str, from_tier: str, to_tier: str, reason: str}
    # where tiers are "T0".."T4" and `from_tier` is the tier before the move
    # (informational; the fold trusts `to_tier`).
    #
    # ADR-0008 idempotency (docs/adr/0037-tier-layer-and-replay.md): the
    # sweeper (W3) MUST construct the event with
    #   discriminator = fact_id + to_tier
    # so `compute_idempotency_key(correlation_id, event_type, attempt,
    # discriminator)` in ledger/events.py dedupes a double emit of the same
    # tier move into one logical event. No new dedupe mechanism is
    # introduced here; the sweeper passes `discriminator` on the
    # LedgerEvent it appends before its hot-row move.
    TIER_DEMOTED = "TIER_DEMOTED"
    TIER_ARCHIVED = "TIER_ARCHIVED"

    # -- attention allocator (PLAN:integration-fix:P007) -------------------
    # ADR-0036: allocator decisions are ledger events, not side effects. An
    # allocation decision is information about a task, not a move of the
    # task's lifecycle, so both members map to `_NO_PHASE_CHANGE` in
    # ledger/replay.py (never `_PHASE_MAP`) and sit outside
    # TERMINAL_EVENTS: neither closes a lineage nor advances its phase.
    #
    # ATTENTION_ALLOCATED is emitted by the allocator (context/allocator.py)
    # BEFORE the controller notify, under the full ADR-0008 key
    # (docs/adr/0008): `correlation_id` is the queue message's lineage,
    # `attempt` is always 0 (re-claims dedupe by discriminator, never by
    # bumping), and `discriminator` is the scored `item_id` — so a
    # visibility-lapse redelivery of the same message produces the same key
    # and the store's dedupe makes the decision exactly-once.
    # Payload contract:
    #   {item_id: str, score: float, inputs: {K, I, F, P, R},
    #    message_id: str, top_n: [str, ...]}
    # `inputs` records the ADR-0036 derivation of the five score inputs (K
    # default 0.5, I from density else relevance*confidence, F from
    # planning_cost else 1.0, P from the packet's pollution_ratio else 0.0,
    # R default 0.0), so the answer to "why was this retrieved?" is in the
    # ledger even after the queue message is acked. The gatherer is never
    # gated on these events; it compiles packets with or without them.
    #
    # DRAIN_THROTTLED is the drain-throttle telemetry member. The throttle
    # itself lives in MemoryCreator.drain_pending_embeddings (windowed
    # `drain_max_per_second` cap, ADR-0036); on breach the creator emits
    # this event through its ledger handle, alongside the
    # `memory.embedding_drain_throttled` log line. The emit is breach-only
    # and deduped per process window and cap (ADR-0008 key); a missing
    # ledger handle emits nothing and a failed emit is logged, never
    # raised — telemetry must never break the drain. Replay stays total
    # for any lineage carrying it (`_NO_PHASE_CHANGE`, never terminal).
    ATTENTION_ALLOCATED = "ATTENTION_ALLOCATED"
    DRAIN_THROTTLED = "DRAIN_THROTTLED"

    # -- coder session + mandate (ADR-0046) --------------------------------
    # Coder-session events are the audit record of what the coder agent did
    # (N2.1, wave 2a of run 20261109-next-spec). They are *informational*,
    # never lifecycle: all eight map to `_NO_PHASE_CHANGE` in
    # ledger/replay.py and none of them enters TERMINAL_EVENTS. A coder
    # session is not a task lineage — it moves no phase, closes nothing,
    # and must not let the boot sweep requeue it as a task.
    #
    # ADR-0046 idempotency: the ledger journal (N2.2, coder/journal.py)
    # MUST construct each tool-call event with attempt=0 and
    # discriminator = f"{session_id}:{call_id}:{kind}", where kind is one
    # of PROPOSED / DENIED / COMPLETED / FAILED — so a redelivered append
    # of the same logical event dedupes under the ADR-0008 key and the
    # four outcomes of one call are four distinct events.
    #
    # Every payload carries `v` (schema version, currently 1); see ADR-0046
    # for the forward-compatibility policy and the `_row_to_event` one-way
    # door. Persisted intent goes in TOOL_CALL_PROPOSED (pre_sha256,
    # post_sha256, patch_sha256) so recovery (N2.3) can classify an
    # interrupted call as applied / not_applied / unknown; the COMPLETED /
    # FAILED / DENIED payloads inherit the call identity
    # (session_id, call_id, tool) and the intent hashes by reference.
    CODER_SESSION_STARTED = "CODER_SESSION_STARTED"
    TOOL_CALL_PROPOSED = "TOOL_CALL_PROPOSED"
    TOOL_CALL_DENIED = "TOOL_CALL_DENIED"
    TOOL_CALL_COMPLETED = "TOOL_CALL_COMPLETED"
    TOOL_CALL_FAILED = "TOOL_CALL_FAILED"
    CODER_SESSION_ENDED = "CODER_SESSION_ENDED"
    MANDATE_GRANTED = "MANDATE_GRANTED"
    MANDATE_REFUSED = "MANDATE_REFUSED"

    # -- chat sessions + memory consults (W4, ADR-0046 pattern) ------------
    # Chat-session events are the audit record of what the conversational
    # loop did (SPEC 2 §3.1 C4.2). They are *informational*, never
    # lifecycle: all nine map to `_NO_PHASE_CHANGE` in ledger/replay.py
    # and none of them enters TERMINAL_EVENTS. A chat session is not a
    # task lineage — it moves no phase, closes nothing, and the boot
    # sweep skips a chat-only lineage the way it skips a coder-only one
    # (ledger/recovery.py, the N2.3 exemption's mirror).
    #
    # One chat session IS one correlation lineage: the session id is the
    # lineage key, so a session's events project independently and
    # `read_correlation(session_id)` is the whole session history. Turns
    # are distinguished inside the lineage by the ADR-0008 discriminator
    # (`<turn_id>:<KIND>` for turn events), never by a second lineage.
    #
    # Every payload carries `v` (schema version, currently 1). Message
    # text never enters a payload — only its SHA-256, its length and a
    # shape-only preview, per the coder journal's preview discipline
    # (coder/journal.py): the ledger must never carry a credential an
    # opaque secret pattern would miss, and a chat message is exactly
    # such an opaque input. The verbatim text lives in the cold lake
    # (`cold_lake_signals`, channel `chat.turn`), the substrate designed
    # to hold raw input verbatim. No payload carries the exact key
    # `fact_id` (plural `fact_ids` only): `apply_tier_event` folds any
    # event naming a scalar `fact_id` into tier state.
    #
    # CHAT_SESSION_NAMED (#62) is the session *name*, not a turn and never
    # message text: display metadata the way `scope`/`mandate_ref` are —
    # bounded free text, capped by the chat journal's own name budget —
    # plus a `source` of "user" (an operator set or renamed it) or
    # "model" (the auto-title path named it). A session still has no
    # table of its own (ADR-0064): the name is one more event on the
    # session's own lineage, folded by the session fold, last name wins.
    # Idempotency: attempt 0 and discriminator `session-named:<sha12>`, so
    # re-setting the same name dedupes while distinct names are distinct
    # rows — the lineage keeps the naming history, append-only.
    CHAT_SESSION_STARTED = "CHAT_SESSION_STARTED"
    # Session naming (#62, ADR-0064): a session's display name is one more row
    # on the session's own lineage, not a column on a second store. The row is
    # informational like every other chat row (no phase moves, never terminal,
    # the sweep still skips the lineage); its payload carries the bounded name
    # and its source ("user" or "model"); the fold's last-wins read makes a
    # rename the append it has to be. The discriminator names the rename
    # (``named:<name_id>``), never the name's text — the caller mints the id
    # the way the service mints a turn id, so two renames are two rows and a
    # re-delivered append of one rename dedupes under the ADR-0008 key.
    CHAT_SESSION_NAMED = "CHAT_SESSION_NAMED"
    CHAT_SESSION_ENDED = "CHAT_SESSION_ENDED"
    CHAT_TURN_PROPOSED = "CHAT_TURN_PROPOSED"
    CHAT_TURN_COMPLETED = "CHAT_TURN_COMPLETED"
    CHAT_TURN_FAILED = "CHAT_TURN_FAILED"
    CHAT_TURN_CANCELLED = "CHAT_TURN_CANCELLED"
    MEMORY_RECALL_CONSULTED = "MEMORY_RECALL_CONSULTED"
    MEMORY_SIGNAL_EXTRACTED = "MEMORY_SIGNAL_EXTRACTED"

    # -- pipeline runs + capability calls (W6, ADR-0046/0050) --------------
    # Pipeline-platform events are the audit record of one pipeline run and
    # the host-side call journal that makes it resumable (SPEC 2 Wave 6,
    # C6.2 = the pipeline spec's P2.1). They are *informational*, never
    # lifecycle: all seven map to `_NO_PHASE_CHANGE` in ledger/replay.py
    # and none of them enters TERMINAL_EVENTS. A pipeline run is not a task
    # lineage — the built-in orchestrator pipeline rides a task lineage and
    # emits that lineage's TASK_* events through its host; these rows are
    # the platform's own record of the door, and they must never move a
    # phase, close a task, or let the boot sweep requeue a pipeline-only
    # lineage as resumable work.
    #
    # ADR-0050's journal contract, in event form:
    #   PIPELINE_RUN_STARTED   {v, pipeline, version, run_kind
    #                           [, resume, evidence_tier]}   # spec §6 adapters
    #   PIPELINE_CALL_PROPOSED {v, seq, method, fingerprint, params_shape}
    #   PIPELINE_CALL_COMPLETED{v, seq, method, result_sha256, result_json?}
    #   PIPELINE_CALL_FAILED   {v, seq, method, error}
    #   PIPELINE_RUN_COMPLETED {v, status, summary_shape, metrics}
    #   PIPELINE_RUN_FAILED    {v, reason}
    #   PIPELINE_RUN_DIVERGED  {v, seq, expected_fingerprint, actual_fingerprint}
    #
    # Idempotency is the full ADR-0008 key: attempt=0 and discriminator
    # `run:<kind>` / `call:<seq>:<kind>`, so a redelivered append dedupes in
    # the store while one call's PROPOSED and COMPLETED stay distinct rows.
    # Payload discipline (ADR-0046): every payload carries `v` (currently 1);
    # free-text params and results never enter a payload — only their
    # SHA-256 and a shape-only preview (`<str len=N sha256=xxxxxxxx>`),
    # with one deliberate exception: `result_json` on COMPLETED, the
    # recorded result replay serves back (a sha alone cannot reconstruct a
    # servable value; the blob store takes anything past the inline limit,
    # exactly as the coder journal does).
    PIPELINE_RUN_STARTED = "PIPELINE_RUN_STARTED"
    PIPELINE_RUN_COMPLETED = "PIPELINE_RUN_COMPLETED"
    PIPELINE_RUN_FAILED = "PIPELINE_RUN_FAILED"
    PIPELINE_RUN_DIVERGED = "PIPELINE_RUN_DIVERGED"
    PIPELINE_CALL_PROPOSED = "PIPELINE_CALL_PROPOSED"
    PIPELINE_CALL_COMPLETED = "PIPELINE_CALL_COMPLETED"
    PIPELINE_CALL_FAILED = "PIPELINE_CALL_FAILED"

    # -- chat extension surface (W8 C8.4, ADR-0046 pattern) -----------------
    # Extension events are the audit record of the chat extension surface:
    # a skill discovered from a Claw-Hub/OpenClaw-shaped source or the
    # personal skills dir, installed through the five-gate installer,
    # activated into the skills registry as a chat capability (SPEC 2
    # Wave 8, C8.4). They are *informational*, never lifecycle: all three
    # map to `_NO_PHASE_CHANGE` in ledger/replay.py and none enters
    # TERMINAL_EVENTS. An install is an operator action, not a task —
    # it moves no phase, closes nothing, and must not let the boot sweep
    # requeue an extension lineage as task work (ledger/recovery.py's
    # extension-only-lineage exemption is the sweep's half of this rule).
    #
    # One install action is one fresh lineage (the journal mints the
    # correlation id), so each install's rows project independently and
    # `read_correlation(<lineage>)` is the whole install's story. The
    # skill *invocations* an activated capability serves do not ride this
    # lineage: they are tool calls, journalled as TOOL_CALL_* on their
    # own per-call lineages through the coder journal — the same shape
    # the MCP server gives its mediated tool calls.
    #
    # ADR-0008 idempotency: attempt=0 and the discriminators
    # `install:<package>:<version>` / `refused:<package>:<gate>` /
    # `activate:<skill>:<version>`, so a redelivered append dedupes under
    # the standard key while an install and its activation stay distinct
    # rows (and a re-activation after a deactivate is a new lineage's
    # row, not a dedupe hit).
    #
    # Every payload carries `v` (schema version, currently 1). Payload
    # discipline (ADR-0046): identifiers are closed-vocabulary or uuids;
    # the refusal reason is bounded and ledger-safe (a redacted
    # classification, never a raw exception); no payload carries the
    # exact key `fact_id` (the coder/chat/pipeline rule — the tier fold
    # must ignore an extension row). EXTENSION_ACTIVATED carries
    # `pipeline` — the coding loop the activation selected through the
    # pipeline registry when the skill declares it needs one
    # (CODING_FALLBACK_PIPELINE when no external harness is attached) —
    # which is what makes "the fallback was selected here" a checkable
    # fact rather than a docstring claim.
    EXTENSION_INSTALLED = "EXTENSION_INSTALLED"
    EXTENSION_REFUSED = "EXTENSION_REFUSED"
    EXTENSION_ACTIVATED = "EXTENSION_ACTIVATED"

    # -- pipeline packages (W8 C8.6, ADR-0046 pattern) -----------------------
    # Pipeline-package events are the audit record of the `pipeline` package
    # kind (SPEC 2 Wave 8, C8.6 / the pipeline spec's P5-lite): a pipeline
    # package installed from a local directory, a pinned git URL or a signed
    # ``.paapkg``, through the five-gate installer plus the two stages the
    # kind adds — the capability review (a human rules on the declaration's
    # ask; refusal-by-default, never model-decided) and the conformance run.
    # Like the extension events they are *informational*, never lifecycle:
    # both map to `_NO_PHASE_CHANGE` in ledger/replay.py and neither enters
    # TERMINAL_EVENTS. An install is an operator action, not a task — it
    # moves no phase, closes nothing, and must not let the boot sweep requeue
    # a package lineage as task work (ledger/recovery.py's
    # pipeline-package-only-lineage exemption is the sweep's half of this
    # same rule). The conformance *runs* an install drives are real pipeline
    # runs on their own fresh lineages (PIPELINE_RUN_*/PIPELINE_CALL_*), so
    # the evidence is traceable with `paa pipeline trace` — only the install
    # decision itself rides these rows.
    #
    # One install action is one fresh lineage (the journal mints the
    # correlation id), so a refused install's rows are the whole story of
    # what was tried and why it stopped. ADR-0008 idempotency: attempt=0
    # and the discriminators `install:<package>:<version>` /
    # `refused:<package>:<stage>`, so a redelivered append dedupes under the
    # standard key.
    #
    # Every payload carries `v` (schema version, currently 1). Payload
    # discipline (ADR-0046): identifiers are closed-vocabulary or uuids —
    # `source` is one of {local_dir, git_pinned, paapkg}, `stage` is one of
    # {source, declaration, signature, content_hash, ast_scan, permissions,
    # smoke_test, capability_review, conformance}, and the declaration's
    # capability ask rides as the manifest's own closed-vocabulary mapping,
    # never as prose. The review decision is the C8.1 human-gate artifact's
    # vocabulary (approver kind/id asserted, note bounded); the refusal
    # reason is bounded and ledger-safe. No payload carries the exact key
    # `fact_id` — the tier fold must ignore a package row.
    #
    #   PIPELINE_PACKAGE_INSTALLED {v, lineage, package_name, version,
    #                               source, source_ref, content_hash,
    #                               gates, signature_state, capabilities,
    #                               review, conformance}
    #   PIPELINE_PACKAGE_REFUSED   {v, lineage, package_name, version,
    #                               source, stage, reason}
    PIPELINE_PACKAGE_INSTALLED = "PIPELINE_PACKAGE_INSTALLED"
    PIPELINE_PACKAGE_REFUSED = "PIPELINE_PACKAGE_REFUSED"

    # -- subagent dispatch & ACP tool-call observations (#417) ---------------
    SUBAGENT_DISPATCH_ASSIGNED = "SUBAGENT_DISPATCH_ASSIGNED"
    SUBAGENT_DISPATCH_REFUSED = "SUBAGENT_DISPATCH_REFUSED"
    ACP_TOOL_CALL_OBSERVED = "ACP_TOOL_CALL_OBSERVED"

    # -- delegated child lifecycle (interop spec §5.4) -----------------------
    # The child-start/child-finished evidence the external invocation adapters
    # write around one adapter-mediated child run. Like the dispatch pair
    # above they are *informational*, never lifecycle: a delegated child runs
    # on its parent's correlation, moves no task phase, closes nothing, and
    # all four belong to `_NO_PHASE_CHANGE` in ledger/replay.py — none enters
    # TERMINAL_EVENTS. The orchestrator journals SUBAGENT_CHILD_STARTED
    # BEFORE the adapter launches the child (ledger-before-side-effect) and
    # exactly one terminal row after it — FINISHED, FAILED or
    # OUTCOME_UNKNOWN; CANCELLED and TIMEOUT are *known* fates and journal as
    # FAILED with their exit_state, so OUTCOME_UNKNOWN is reserved for the
    # one case that honestly is unknown (a lost external process). The
    # OUTCOME_UNKNOWN is reserved for the
    # one case that honestly is unknown (a lost external process). The
    # THREAD_* rows a delegated run may also produce are inspected and kept
    # for what they carry — the harness stint's own fate — but they are not
    # substitutes: these child-level rows exist because they bind the
    # invocation and mandate facts (which manifest, which invocation id,
    # what the child was granted) that a THREAD_SEGMENT_* row does not
    # carry. The payload contract (v = schema version, currently 1;
    # identifiers not prose; digests over the adapter's own artifacts or
    # absent when it genuinely cannot attest — never a placeholder for
    # unknown):
    #
    #   SUBAGENT_CHILD_STARTED          {v, invocation_id, correlation_id,
    #     parent_task_id, child_task_id, manifest_id, manifest_version,
    #     binding_id, adapter_kind, granted_capabilities,
    #     delegated_write_domain_digest, manifest_digest, evidence_tier_cap,
    #     bypass_paths, budget_reservation_key, timeout_s, started_at,
    #     thread_id?}
    #   SUBAGENT_CHILD_FINISHED         {…the STARTED identity keys…,
    #     thread_id?, evidence_tier_achieved, result_digest?, transcript_digest?,
    #     record_run_dir?, record_bundle_digest?, worktree_before_digest?,
    #     worktree_after_digest?, bypass_paths, budget_authority, usage_note?,
    #     usage?, started_at, ended_at, timed_out, cancelled, exit_state, detail}
    #   SUBAGENT_CHILD_FAILED           {…, evidence_tier_achieved?,
    #     transcript_digest?, budget_authority, resume_policy, parked, detail}
    #   SUBAGENT_CHILD_OUTCOME_UNKNOWN  {…, transcript_digest?,
    #     budget_authority, resume_policy, parked, detail}
    #   SUBAGENT_CHILD_USAGE_LATE       {…the STARTED identity keys…,
    #     usage, usage_digest, received_at}
    #
    # The §5.4 invocation-record bindings (additive keys over the v1 rows):
    # granted_capabilities and delegated_write_domain_digest journal the
    # ASSIGNED row's exercised authority — `_exercised_child_authority`,
    # one derivation journaled twice, never a second set-difference; the
    # domain digest is inline hex sha256 over newline-joined sorted domains;
    # manifest_digest is inline hex sha256 over the manifest's canonical
    # JSON (sorted declared fields, frozensets as sorted lists —
    # recomputable from the registry's row). The terminal rows repeat the
    # STARTED identity keys and add budget_authority — the obligations'
    # spend_enforced_by (ADR-0060 §4) — usage_note when reported;
    # thread_id? (#300) rides the STARTED row when the orchestrator opened
    # or reused a ThreadEngine thread under the task lineage for that
    # child, and every terminal row for that child repeats it: the link is
    # one of the child's journaled facts, and the last row a reader
    # replays must not silently drop it. Honest-absent when no thread was
    # linked (no engine wired, or the link degraded — a refusal the engine
    # raised is logged and the child runs unlinked, the pre-#300 shape),
    # so a row written without the key replays unchanged (payload-only,
    # no phase change); usage? (T-307, INV-06 §(c)) — the typed
    # attestation's verbatim rendering (prompt/completion/total tokens,
    # None preserved per side, plus the reported/estimated/unavailable
    # provenance label);
    # transcript_digest? (C5, INV-07 Option A) and record_run_dir?/
    # record_bundle_digest? (T3) ride any result-bearing row — all
    # additive, honest-absent.
    #
    # An unknown external outcome is recorded, never retried: the FAILED and
    # OUTCOME_UNKNOWN rows carry the grant's ``resume_policy`` (none|park)
    # and the ``parked`` fact, and no code path automatically re-executes a
    # parked invocation (spec §5.5).
    #
    # SUBAGENT_CHILD_USAGE_LATE (T-307's design; the member is T-309's
    # half, the emission site is the orchestrator owner's) is the
    # late-usage correction row: a usage record arriving AFTER the child's
    # terminal row is evidence, never a charge — the settle is settle-once
    # (reconcile is idempotent; re-opening it would double count), so the
    # row journals the attested usage verbatim under the same ``usage``
    # rendering the terminal row uses, plus the canonical-JSON digest of
    # that rendering (usage_digest) and the arrival instant (received_at).
    # Its discriminator embeds the usage digest —
    # ``subagent-child:<child_task_id>:usage-late:<digest>`` — so an
    # identical redelivery appends the same discriminator and dedupes
    # under the ADR-0008 key, while a *different* late record for one
    # invocation journals as its own row (distinct evidence). Like its
    # four siblings it is informational, never lifecycle, and never in
    # TERMINAL_EVENTS; ledger/replay.py's _NO_PHASE_CHANGE claims it, so
    # the fold projects the row silently — no TaskProjection.unknown_events
    # entry, no per-row warning; replay never aborts.
    SUBAGENT_CHILD_STARTED = "SUBAGENT_CHILD_STARTED"
    SUBAGENT_CHILD_FINISHED = "SUBAGENT_CHILD_FINISHED"
    SUBAGENT_CHILD_FAILED = "SUBAGENT_CHILD_FAILED"
    SUBAGENT_CHILD_OUTCOME_UNKNOWN = "SUBAGENT_CHILD_OUTCOME_UNKNOWN"
    SUBAGENT_CHILD_USAGE_LATE = "SUBAGENT_CHILD_USAGE_LATE"

    # -- thread control plane (W7 C7.5, ADR-0046 pattern) -------------------
    # Thread events are the audit record of the local-first control plane:
    # one coding thread across harnesses, journalled under the thread id
    # AS the correlation id (one thread, one lineage — the chat session's
    # own rule). They are *informational*, never lifecycle: all four map
    # to `_NO_PHASE_CHANGE` in ledger/replay.py and none enters
    # TERMINAL_EVENTS. A thread is not a task lineage — it moves no phase,
    # closes nothing, and must not let the boot sweep requeue it as task
    # work (ledger/recovery.py's thread-only-lineage exemption is the
    # sweep's half of this same rule).
    #
    # ADR-0008 idempotency: the journal (thread/journal.py) constructs
    # each event with attempt=0 and a per-fact discriminator — `created`,
    # `segment:<segment_id>:STARTED`, `segment:<segment_id>:ENDED`,
    # `swap:<after_segment>:<to_harness>` — so a redelivered append of the
    # same logical event dedupes under the standard key while one
    # segment's STARTED and ENDED stay distinct rows.
    #
    # Every payload carries `v` (schema version, currently 1). Operator
    # free text never enters a payload — the thread title is attested
    # (sha256 + char count + shape-only preview) and the workspace path is
    # redacted, the coder/chat preview discipline verbatim; harness names
    # and segment ids are closed-vocabulary identifiers, not prose.
    # THREAD_SEGMENT_STARTED carries `packet_sha256`, the content address
    # of the handoff packet the stint started from — the fact that makes
    # "context intact across a swap" checkable rather than asserted.
    # THREAD_SEGMENT_ENDED carries the harness's own fate (exit_code,
    # timed_out, duration_ms), the reason vocabulary {completed,
    # interrupted}, and `record_run_dir` — the recorder's run directory
    # when the stint ran under `paa thread run --record`, None for a plainly
    # contained stint; the two containment stories are named, never collapsed.
    THREAD_CREATED = "THREAD_CREATED"
    THREAD_SEGMENT_STARTED = "THREAD_SEGMENT_STARTED"
    THREAD_SEGMENT_ENDED = "THREAD_SEGMENT_ENDED"
    THREAD_HARNESS_SWAPPED = "THREAD_HARNESS_SWAPPED"
    THREAD_LINKED_TO_TASK = "THREAD_LINKED_TO_TASK"

    # -- ambient intake (ADR-0061) -----------------------------------------
    # The ambient layer — schedules, channel messages, file/git watchers — is
    # the producer decision D-1 of the 11-09 spec deferred ``TRIGGER_RECEIVED``
    # for: an inbox is the most hostile input PAA will ever hold, so the
    # moment a real producer exists the intake must be typed and journalled.
    # ADR-0061 closes the deferral: every ambient trigger is recorded as
    # ``TRIGGER_RECEIVED`` and its deterministic eligibility outcome as
    # ``ELIGIBILITY_DECIDED``, so an injection attempt is visible as a
    # refused ``ELIGIBILITY_DECIDED`` row and the module is auditable
    # event-by-event.
    #
    # They are *informational*, never lifecycle: neither moves a task phase,
    # closes a lineage, nor enters TERMINAL_EVENTS — an intake decision is a
    # fact about a trigger, not a move of a task's state. The ledger fold's
    # documented forward-compatibility path (``unknown_events`` + a warning,
    # replay never aborts) carries them until the fold claims the ambient
    # vocabulary; the producer journals both events back-to-back per trigger
    # under the ADR-0008 key (attempt=0, discriminator ``trigger:<id>:<kind>``)
    # so a redelivered append dedupes and a received-without-decided row is
    # exactly the crash-between marker the digest surfaces.
    #
    # Payload contract (ADR-0046 discipline; every payload carries ``v``,
    # currently 1; closed vocabularies; identifiers not prose):
    #
    #   TRIGGER_RECEIVED    {v, trigger_id, channel, sender, sender_known,
    #                        content_digest, content_preview, received_at,
    #                        untrusted_source}
    #   ELIGIBILITY_DECIDED {v, trigger_id, decision, reason,
    #                        mandate_id?, requires_approval, decided_at}
    #
    # ``channel`` is one of {schedule, telegram, file-watch, git-watch, api}
    # and ``decision`` one of {task_created, refused_unknown_sender,
    # refused_no_matching_rule, refused_policy} — both closed here, enforced
    # by the payload dataclasses below and by the intake guard
    # (``paa/ambient/intake.py``, the reference producer). ``content_digest``
    # is the SHA-256 of the exact received bytes — the attestation of what
    # arrived; ``content_preview`` is a bounded, control-character-stripped
    # excerpt for the operator digest ONLY. Neither ever becomes an
    # instruction: inbound content is typed data carried beside its digest,
    # never string-interpolated into a prompt as an instruction and never
    # executed (ADR-0061 §1) — a task exists only if the deterministic
    # eligibility policy creates it under a mandate, and unknown senders
    # surface in the digest, never as tasks. No payload carries the exact
    # key ``fact_id`` (the coder/chat/pipeline rule — the tier fold must
    # ignore an ambient row).
    TRIGGER_RECEIVED = "TRIGGER_RECEIVED"
    ELIGIBILITY_DECIDED = "ELIGIBILITY_DECIDED"


#: Events after which a correlation is closed and needs no recovery sweep.
#: Used by the recovery engine to decide which lineages are still in flight.
#:
#: SPEC DEVIATION (docs/adr/0010): the RFC's recovery index excludes
#: ``EXECUTION_COMPLETED`` as though it closed a lineage, yet the RFC's own
#: happy path continues past it through ``CRITIQUE_CONCLUDED`` to
#: ``MUTATION_COMMITTED``. Both cannot be true. ``EXECUTION_COMPLETED`` is a
#: *step*-scoped event: on a multi-step plan it fires once per step, so
#: treating it as terminal would close the lineage after step 1 and make
#: recovery silently skip every remaining step. Only ``MUTATION_COMMITTED``
#: closes a successful lineage.
TERMINAL_EVENTS: Final[frozenset[EventType]] = frozenset(
    {
        EventType.MUTATION_COMMITTED,
        EventType.EXECUTION_FAILED,
        EventType.POLICY_BLOCKED,
        EventType.SECURITY_VIOLATION,
        EventType.HUMAN_GATE_REJECTED,
        EventType.TASK_ABANDONED,
    }
)


# ---------------------------------------------------------------------------
# Ambient intake payload contracts (ADR-0061)
#
# The typed form of the two ambient ledger payloads. They are *contracts*,
# not storage: frozen (a decision is a fact, never an in-place edit) and
# hashable (two records for the same trigger dedupe by value), and each
# carries ``v`` so the payload dict :meth:`to_payload` renders leads with
# the schema version, per the ADR-0046 forward-compatibility policy. The
# reference producer is the intake guard (``paa/ambient/intake.py``); the
# dataclasses live here so the ledger, the digest and the intake gate name
# one vocabulary without importing each other.
# ---------------------------------------------------------------------------

#: Schema version stamped as ``v`` on every ambient payload (ADR-0046).
AMBIENT_PAYLOAD_SCHEMA_VERSION: Final = 1

#: The closed channel vocabulary of ``TRIGGER_RECEIVED`` (ADR-0061 §7: many
#: channels, one operator). A channel outside this set is a producer bug,
#: not a record.
AMBIENT_CHANNELS: Final[frozenset[str]] = frozenset(
    {"schedule", "telegram", "file-watch", "git-watch", "api"}
)

#: The closed decision vocabulary of ``ELIGIBILITY_DECIDED``. Three refusals
#: name the gate that refused (an unknown sender, no matching rule, the
#: policy profile); ``task_created`` is the only grant, and it is never
#: decided by the content — only by sender + rule + policy.
AMBIENT_DECISIONS: Final[frozenset[str]] = frozenset(
    {
        "task_created",
        "refused_unknown_sender",
        "refused_no_matching_rule",
        "refused_policy",
    }
)

#: The preview cap, in characters. Tight by design: the preview is operator
#: display data over the most hostile input the runtime holds, and every
#: character of it is a character of an untrusted payload.
AMBIENT_CONTENT_PREVIEW_CHARS: Final = 120


def _is_sha256_hex(value: str) -> bool:
    return len(value) == 64 and all(c in "0123456789abcdef" for c in value)


@dataclass(frozen=True, slots=True)
class TriggerReceivedPayload:
    """The ``TRIGGER_RECEIVED`` record: what arrived, from whom, as data.

    ``content_digest`` is the SHA-256 of the exact received bytes — the
    attestation of what arrived. ``content_preview`` is a bounded,
    control-character-stripped excerpt whose only consumer is the operator
    digest; it is display data, never an instruction, and the digest — not
    the preview — is the identity of the content. ``untrusted_source`` is
    the ADR-0061 §1 provenance tag: ambient inbound is untrusted by
    default, and the flag must travel with the content wherever it goes.
    """

    trigger_id: str
    channel: str
    sender: str
    sender_known: bool
    content_digest: str
    content_preview: str
    received_at: datetime
    untrusted_source: bool = True
    v: int = AMBIENT_PAYLOAD_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if not self.trigger_id or not self.sender:
            raise ValueError(
                "a trigger record names its id and its sender: an anonymous "
                "trigger cannot be audited or refused by name"
            )
        if self.channel not in AMBIENT_CHANNELS:
            raise ValueError(
                f"unknown ambient channel {self.channel!r}; the vocabulary "
                f"is {sorted(AMBIENT_CHANNELS)}"
            )
        if not _is_sha256_hex(self.content_digest):
            raise ValueError(
                "content_digest must be the lowercase sha256 hex of the "
                "exact received bytes; anything else is not an attestation"
            )
        if len(self.content_preview) > AMBIENT_CONTENT_PREVIEW_CHARS:
            raise ValueError(
                "content_preview exceeds the operator-display cap; the "
                "producer truncates, the contract refuses"
            )
        if self.received_at.tzinfo is None:
            raise ValueError(
                "received_at must be timezone-aware: a naive timestamp would "
                "make the record depend on the host's local-time rules"
            )
        if self.v != AMBIENT_PAYLOAD_SCHEMA_VERSION:
            raise ValueError(
                f"unknown ambient payload schema version {self.v!r}; this "
                f"build speaks v{AMBIENT_PAYLOAD_SCHEMA_VERSION}"
            )

    def to_payload(self) -> dict[str, Any]:
        """The ADR-0046 ledger dict for a ``TRIGGER_RECEIVED`` append.

        JSON-safe scalars only: the datetime travels as its UTC ISO form so
        the canonical bytes the hash chain commits to do not depend on a
        serialiser's datetime branch.
        """
        return {
            "v": self.v,
            "trigger_id": self.trigger_id,
            "channel": self.channel,
            "sender": self.sender,
            "sender_known": self.sender_known,
            "content_digest": self.content_digest,
            "content_preview": self.content_preview,
            "received_at": self.received_at.isoformat(),
            "untrusted_source": self.untrusted_source,
        }


@dataclass(frozen=True, slots=True)
class EligibilityDecidedPayload:
    """The ``ELIGIBILITY_DECIDED`` record: what the intake gate did, and why.

    ``decision`` is the closed four-value vocabulary in
    :data:`AMBIENT_DECISIONS`; ``reason`` is the bounded, ledger-safe name
    of the gate that decided (a classification, never a raw exception or a
    quote of the content). ``mandate_id`` names the mandate template the
    created task runs under — present only when ``decision`` is
    ``task_created``, because a refusal is evidence of a boundary, not of
    authority (``ledger/mandate.py``'s rule, applied to intake).
    ``requires_approval`` is the additive v1 flag marking a created task
    that waits on the operator before it runs.
    """

    trigger_id: str
    decision: str
    reason: str | None
    decided_at: datetime
    mandate_id: str | None = None
    requires_approval: bool = False
    v: int = AMBIENT_PAYLOAD_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if not self.trigger_id:
            raise ValueError(
                "a decision names the trigger it decided: a refusal without "
                "a trigger id audits nothing"
            )
        if self.decision not in AMBIENT_DECISIONS:
            raise ValueError(
                f"unknown eligibility decision {self.decision!r}; the "
                f"vocabulary is {sorted(AMBIENT_DECISIONS)}"
            )
        if self.decision == "task_created" and not self.mandate_id:
            raise ValueError(
                "a task_created decision names its mandate: an eligibility "
                "grant without a mandate reference is not a record the "
                "ledger can defend"
            )
        if self.decision != "task_created" and self.mandate_id is not None:
            raise ValueError(
                "a refused decision carries no mandate: a refusal is a "
                "boundary, not a grant"
            )
        if self.decided_at.tzinfo is None:
            raise ValueError(
                "decided_at must be timezone-aware: a naive timestamp would "
                "make the record depend on the host's local-time rules"
            )
        if self.v != AMBIENT_PAYLOAD_SCHEMA_VERSION:
            raise ValueError(
                f"unknown ambient payload schema version {self.v!r}; this "
                f"build speaks v{AMBIENT_PAYLOAD_SCHEMA_VERSION}"
            )

    def to_payload(self) -> dict[str, Any]:
        """The ADR-0046 ledger dict for an ``ELIGIBILITY_DECIDED`` append.

        ``mandate_id`` is emitted only when a task was created — a refusal
        renders without the key rather than with a null widening it, the
        same shape rule ``scope_payload`` applies to mandate scopes.
        """
        payload: dict[str, Any] = {
            "v": self.v,
            "trigger_id": self.trigger_id,
            "decision": self.decision,
            "reason": self.reason,
            "decided_at": self.decided_at.isoformat(),
            "requires_approval": self.requires_approval,
        }
        if self.mandate_id is not None:
            payload["mandate_id"] = self.mandate_id
        return payload


# ---------------------------------------------------------------------------
# Permission model
# ---------------------------------------------------------------------------


class Permission(str, enum.Enum):
    """Capability tokens a skill or agent may require.

    Permissions are *requested* by skills (in their contract) and *granted* by
    the active :class:`PermissionMode`. A skill whose required set is not a
    subset of the granted set is refused before any sandbox boots.
    """

    SANDBOX_RUN = "PERM_SANDBOX_RUN"
    WRITE_HOT = "PERM_WRITE_HOT"
    WRITE_COLD = "PERM_WRITE_COLD"
    NET_EGRESS = "PERM_NET_EGRESS"
    EXTERNAL_WRITE = "PERM_EXTERNAL_WRITE"
    FILE_DELETE = "PERM_FILE_DELETE"
    SCHEMA_MIGRATE = "PERM_SCHEMA_MIGRATE"
    SECRET_READ = "PERM_SECRET_READ"
    MODEL_ESCALATE = "PERM_MODEL_ESCALATE"
    CROSS_SESSION_READ = "PERM_CROSS_SESSION_READ"


class PermissionMode(str, enum.Enum):
    """System-wide autonomy posture. See RFC §9.1."""

    AUTO = "AUTO"
    ASK = "ASK"
    SUPERVISED = "SUPERVISED"
    LOCKDOWN = "LOCKDOWN"
    SAFE = "SAFE"
    HIGH_RISK = "HIGH_RISK"
    # SPEC DEVIATION (docs/adr/0056): READ_ONLY is not an RFC §9.1 mode; it
    # is the grant-matrix row the P0.4 profile vocabulary selects (profile
    # ``read_only`` implies it — see paa/ledger/profiles.py).
    READ_ONLY = "READ_ONLY"

    @property
    def granted(self) -> frozenset[Permission]:
        """Permissions this mode grants without a human gate."""
        return _MODE_GRANTS[self]

    def grants(self, permission: Permission) -> bool:
        return permission in _MODE_GRANTS[self]


_ALL_PERMS: Final[frozenset[Permission]] = frozenset(Permission)

#: Explicit grant matrix. Written out in full rather than derived, because a
#: security boundary should be readable at a glance and diffable in review.
_MODE_GRANTS: Final[dict[PermissionMode, frozenset[Permission]]] = {
    PermissionMode.AUTO: _ALL_PERMS - {Permission.SCHEMA_MIGRATE},
    PermissionMode.ASK: _ALL_PERMS - {Permission.SCHEMA_MIGRATE},
    PermissionMode.SUPERVISED: frozenset(
        {
            Permission.SANDBOX_RUN,
            Permission.SECRET_READ,
            Permission.MODEL_ESCALATE,
            Permission.CROSS_SESSION_READ,
        }
    ),
    # LOCKDOWN drops every egress and external-write path at the policy layer;
    # the sandbox additionally severs the network namespace as defence in depth.
    PermissionMode.LOCKDOWN: frozenset({Permission.SANDBOX_RUN}),
    # SAFE permits workspace mutation but hard-blocks irreversible operations.
    PermissionMode.SAFE: _ALL_PERMS
    - {Permission.FILE_DELETE, Permission.SCHEMA_MIGRATE, Permission.EXTERNAL_WRITE},
    PermissionMode.HIGH_RISK: _ALL_PERMS,
    # READ_ONLY serves the ``read_only`` profile (ADR-0056): runs inspect in
    # a sandbox and may read the vault; every write, egress, delete, DDL,
    # escalation and cross-session read is denied. SECRET_READ cannot
    # exfiltrate — the sandbox network is default-deny — which is what keeps
    # this row one readable delta from LOCKDOWN's, not a second air-gap.
    PermissionMode.READ_ONLY: frozenset(
        {Permission.SANDBOX_RUN, Permission.SECRET_READ}
    ),
}


# ---------------------------------------------------------------------------
# Complexity modalities
# ---------------------------------------------------------------------------


class ComplexityModality(str, enum.Enum):
    """Cognitive depth allocated to a task. See RFC §9.2."""

    SIMPLE = "SIMPLE"
    STANDARD = "STANDARD"
    COMPLEX = "COMPLEX"
    MAX = "MAX"


@dataclass(frozen=True, slots=True)
class ModalityProfile:
    """Hard resource envelope for one complexity modality.

    Every field here is enforced somewhere concrete: ``token_ceiling`` by the
    context gatherer, ``recursion_ceiling`` by the recursion guard,
    ``memory_mb``/``cpu_cores``/``timeout_seconds`` by the sandbox backend.
    Nothing in this struct is advisory.
    """

    modality: ComplexityModality
    graph_hops: int
    recursion_ceiling: int
    token_ceiling: int
    memory_mb: int
    cpu_cores: float
    timeout_seconds: float | None
    """``None`` means "block until a human decides" — used only by MAX."""

    branch_factor: int
    """Tree-of-thought branch expansion coefficient (``B`` in RFC §11.1)."""

    def max_plan_nodes(self) -> int:
        """Maximum reasoning nodes a planner may expand: ``(B^(D+1) - 1)/(B - 1)``.

        This is the closed form of the geometric series in RFC §11.1 and bounds
        tree-of-thought expansion. ``B == 1`` degenerates to a linear chain, so
        the series formula is undefined and we return ``D + 1`` instead.

        A negative recursion ceiling is refused, exactly as
        :meth:`token_quota_at_depth` refuses a negative depth: the ceiling is a
        *depth*, and a depth below zero has no meaning. The refusal is also
        what keeps the return type honest. Python's ``**`` returns a ``float``
        for a negative exponent, so ``B ** (D + 1)`` with ``D == -2`` is
        ``0.5`` — and the closed form would hand a *float* back from a method
        that promises an ``int``. A node budget that is not an integer is not a
        budget; the guard turns that from a silent lie into a loud error at the
        boundary, where the profile that carries it can be fixed.
        """
        b, d = self.branch_factor, self.recursion_ceiling
        if d < 0:
            raise ValueError(f"recursion_ceiling must be non-negative, got {d}")
        if b <= 1:
            return d + 1
        # ``int.__pow__`` is typed ``Any`` for a non-literal exponent: the
        # result is an ``int`` for a non-negative exponent and a ``float`` for
        # a negative one, and typeshed declines to choose between them. The
        # guard above makes the exponent ``D + 1 >= 1``, so the power is an
        # exact integer and the division below is exact too. The cast states
        # an invariant this method now *enforces* rather than assumes; it
        # asserts a fact about the domain, it does not widen a type.
        power = cast(int, b ** (d + 1))
        return (power - 1) // (b - 1)

    def token_quota_at_depth(self, depth: int) -> int:
        """Token budget for a sub-agent at nesting ``depth``: ``ceiling / 2^depth``.

        RFC §15.7. Halving per level keeps a depth-2 recursion from consuming
        4x the parent's budget, which is what makes deep plans affordable on
        constrained hardware.
        """
        if depth < 0:
            raise ValueError(f"depth must be non-negative, got {depth}")
        return self.token_ceiling >> depth if depth < 32 else 0


#: The RFC §9.2 matrix, made executable.
#:
#: SPEC NOTE: the RFC gives SIMPLE a "0 token" ceiling meaning "LLM bypassed
#: entirely". We keep 0 as the sentinel — the planner refuses to run at SIMPLE
#: and the orchestrator dispatches straight to a deterministic handler.
#:
#: SPEC DEVIATION (docs/adr/0031): SIMPLE's wall-clock budget is **1.0 s**,
#: not the RFC's 0.25 s. The budget is on the step's **work**, and the
#: container backend's work includes the container's own fixed cost — the
#: runtime's setup and teardown, inside the container's lifetime, before and
#: after the workload's own execution. That fixed cost is **~200 ms**
#: (measured: a ``sh -c true`` container's lifetime is 186-225 ms; 114-130 ms
#: on the host this was re-measured on), so a 0.25 s budget cannot
#: accommodate even a trivial container step, and a 0.25 s *workload* needs a
#: ~450 ms lifetime. 1.0 s is five times the measured fixed cost.
#:
#: The trade-off, stated plainly: a SIMPLE step's blast radius grows from
#: 0.25 s of container time to 1.0 s. The *wall clock* barely changes,
#: because the container's start (~550 ms, measured) dominates it — and that
#: start is no longer charged to the work. The alternative — leaving the
#: profile alone — makes every SIMPLE step fail on the container backend,
#: because the fixed cost alone exceeds the budget.
MODALITY_PROFILES: Final[dict[ComplexityModality, ModalityProfile]] = {
    ComplexityModality.SIMPLE: ModalityProfile(
        modality=ComplexityModality.SIMPLE,
        graph_hops=0,
        recursion_ceiling=0,
        token_ceiling=0,
        memory_mb=64,
        cpu_cores=0.1,
        timeout_seconds=1.0,
        branch_factor=1,
    ),
    ComplexityModality.STANDARD: ModalityProfile(
        modality=ComplexityModality.STANDARD,
        graph_hops=1,
        recursion_ceiling=1,
        token_ceiling=2048,
        memory_mb=256,
        cpu_cores=0.25,
        timeout_seconds=10.0,
        branch_factor=2,
    ),
    ComplexityModality.COMPLEX: ModalityProfile(
        modality=ComplexityModality.COMPLEX,
        graph_hops=2,
        recursion_ceiling=2,
        token_ceiling=4096,
        memory_mb=512,
        cpu_cores=0.5,
        timeout_seconds=30.0,
        branch_factor=2,
    ),
    ComplexityModality.MAX: ModalityProfile(
        modality=ComplexityModality.MAX,
        graph_hops=3,
        recursion_ceiling=4,
        token_ceiling=16384,
        memory_mb=1024,
        cpu_cores=1.0,
        timeout_seconds=None,  # blocks on human attestation
        branch_factor=2,
    ),
}


# ---------------------------------------------------------------------------
# Agent roles
# ---------------------------------------------------------------------------


class AcceptMode(str, enum.Enum):
    """How an unattended surface resolves an *ask* (H3.2).

    This is deliberately **not** a second :class:`PermissionMode`. The
    permission taxonomy governs which capabilities a run is *granted*
    (the `_MODE_GRANTS` matrix above, consulted by the skill/capability
    gates); an accept mode governs what a surface does when the policy
    asks for a *human decision* nobody on the surface can give — the
    recorder proxy's ask path today, where an ask has always resolved to
    a recorded denial because there is no human on a stdio pipe.

    The three values are a thin deterministic gate over that one
    resolution point, not new authority machinery:

    * ``off`` — refuse every ask. The surface's asks resolve to a denial
      that *names the mode* (``denied_accept_off``), so a reviewer reads
      "asks were refused by configuration", not "a human was absent".
    * ``observe`` — record every ask, never auto-approve. The denial rides
      the same ``policy_denied`` row the proxy has always written, with the
      mode named beside it: the record keeps proving a human was needed
      and absent.
    * ``auto`` — the existing behaviour: the ask still resolves to a
      recorded denial on an unattended surface, because "auto" cannot mean
      "approve without a human" anywhere a human is structurally absent.
      The value exists so a run can *declare* the mode explicitly and the
      record can pin what the ask policy was.

    Scoping note (H3.2): the interactive ask resolver — the coder loop's
    confirm callback, which a live operator answers — is a deeper change
    across protected modules and is deliberately out of this wave; the
    enum and the off/observe gate land at the recorder proxy's ask path
    only, where the machinery makes the gate a one-branch check.
    """

    OFF = "off"
    OBSERVE = "observe"
    AUTO = "auto"


class AgentRole(str, enum.Enum):
    """The nine core hierarchy roles, the optional router, and the pilot
    coding specialist (ADR-0041).

    SPEC DEVIATION (docs/adr/0011): the RFC hardcodes a router into every task.
    Per explicit user direction the router is *optional* — it exists to
    decompose and dispatch when many agents are eligible, and is bypassed when
    the caller names a target agent directly.
    """

    ORCHESTRATOR = "chief_orchestrator"
    ROUTER = "router"  # optional; see ADR-0011
    CONTEXT_BUILDER_PLANNER = "context_builder_planner"
    STRATEGIC_PLANNER = "strategic_planner"
    POLICY_RISK = "policy_risk"
    CONTEXT_BUILDER_WORKER = "context_builder_worker"
    WORKER = "worker"
    CRITIC = "critic"
    MEMORY_CREATOR = "memory_creator"
    MEMORY_CURATOR = "memory_curator"
    CODING_SPECIALIST = "coding_specialist"  # pilot specialist, ADR-0041


# ---------------------------------------------------------------------------
# Policy profiles
# ---------------------------------------------------------------------------


class PolicyProfile(str, enum.Enum):
    """The four shipped operator postures (P0.4, ADR-0056). Values are
    EXACTLY the NPS strings.

    Home note: the enum lives here — the leaf every subsystem imports
    without cycles — while its spec rows, resolution and digests stay in
    :mod:`paa.ledger.profiles`. Wave 2 originally defined it beside the
    specs; that placement made ``paa.agents.base`` import the ledger at
    import time, and the ledger's init chain (``replay`` → ``paa.memory``
    → ``creator``) re-enters ``paa.agents.reasoning`` while it is only
    partially initialized — a cycle invisible to a warm interpreter and
    fatal to a fresh one. A vocabulary type that config, agents, ledger,
    pipelines, MCP and the CLI all name belongs in the vocabulary module.
    """

    READ_ONLY = "read_only"
    WORKSPACE_WRITE = "workspace_write"
    ASK_ON_SENSITIVE = "ask_on_sensitive"
    CI_VERIFY_ONLY = "ci_verify_only"
