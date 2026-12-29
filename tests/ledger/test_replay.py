"""Left-associative replay: determinism, purity, and phase derivation.

Replay is the mathematical core of recovery (RFC §1.5). If the fold is not
deterministic and total, every DoD guarantee that rests on it is void.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from hypothesis import given
from hypothesis import settings as hyp_settings
from hypothesis import strategies as st

from paa.core.types import ComplexityModality, EventType, new_correlation_id, new_session_id
from paa.ledger.events import LedgerEvent
from paa.ledger.replay import TaskPhase, TaskProjection, apply_event, project, replay
from paa.ledger.store import LedgerStore


def make(cid, etype: EventType, version: int = 1, **payload) -> LedgerEvent:
    """Build a sealed-looking event without touching the store."""
    return LedgerEvent(
        correlation_id=cid,
        event_type=etype,
        state_version=version,
        payload=payload,
    )


HAPPY_PATH = [
    (EventType.TASK_REQUESTED, {"request": {"goal": "refactor auth"}}),
    (EventType.TASK_QUEUED, {}),
    (EventType.CONTEXT_HYDRATED, {"context_packet": {"density": 0.92}}),
    (EventType.PLAN_COMPILED, {"execution_steps": [{"id": 0}, {"id": 1}]}),
    (EventType.POLICY_CLEARED, {"decision": "STATUS_APPROVED"}),
    (EventType.EXECUTION_STARTED, {"step_index": 0}),
    (EventType.EXECUTION_COMPLETED, {"step_index": 0, "tokens_consumed": 400}),
    (EventType.EXECUTION_STARTED, {"step_index": 1}),
    (EventType.EXECUTION_COMPLETED, {"step_index": 1, "tokens_consumed": 350}),
    (EventType.CRITIQUE_CONCLUDED, {"verdict": "PASS"}),
    (EventType.MUTATION_COMMITTED, {"applied_patch_sha256": "a" * 64}),
]


def build(cid, spec) -> list[LedgerEvent]:
    return [make(cid, et, i + 1, **pl) for i, (et, pl) in enumerate(spec)]


class TestPurity:
    def test_apply_event_does_not_mutate_input(self) -> None:
        cid = new_correlation_id()
        state = TaskProjection(correlation_id=str(cid))
        before = state.model_dump()

        apply_event(state, make(cid, EventType.PLAN_COMPILED, 1, execution_steps=[{"id": 0}]))

        assert state.model_dump() == before

    def test_replay_is_deterministic(self) -> None:
        cid = new_correlation_id()
        events = build(cid, HAPPY_PATH)
        assert replay(events).model_dump() == replay(events).model_dump()

    def test_replay_is_associative_over_prefixes(self) -> None:
        """Folding all at once equals folding a prefix then the remainder.

        This is what makes snapshotting sound: a snapshot at version k plus
        events k+1..n must equal a full replay.
        """
        cid = new_correlation_id()
        events = build(cid, HAPPY_PATH)
        full = replay(events)
        staged = replay(events[6:], initial=replay(events[:6]))
        assert staged.model_dump() == full.model_dump()

    def test_unknown_event_does_not_abort(self) -> None:
        """Forward compatibility: an unrecognised type is recorded, not fatal."""
        cid = new_correlation_id()
        events = build(cid, HAPPY_PATH[:3])
        # RECOVERY_REPLAY_COMPLETED carries no phase mapping by design.
        events.append(make(cid, EventType.RECOVERY_REPLAY_COMPLETED, 4))
        state = replay(events)
        assert state.phase is TaskPhase.PLANNING  # unchanged by the extra event

    def test_empty_history_requires_initial(self) -> None:
        with pytest.raises(ValueError, match="empty history"):
            replay([])


class TestPhaseDerivation:
    def test_happy_path_reaches_committed(self) -> None:
        state = replay(build(new_correlation_id(), HAPPY_PATH))
        assert state.phase is TaskPhase.COMMITTED
        assert state.is_terminal
        assert state.completed_steps == [0, 1]
        assert state.tokens_consumed == 750
        assert state.applied_patch_sha256 == "a" * 64

    def test_partial_plan_stays_executing(self) -> None:
        """One of two steps done must NOT read as finished.

        Getting this wrong would make recovery skip the remaining work.
        """
        cid = new_correlation_id()
        state = replay(build(cid, HAPPY_PATH[:7]))
        assert state.phase is TaskPhase.EXECUTING
        assert state.completed_steps == [0]
        assert state.current_step_index == 1
        assert state.needs_recovery

    def test_policy_block_is_terminal_and_not_resumable(self) -> None:
        cid = new_correlation_id()
        events = build(cid, HAPPY_PATH[:4])
        events.append(make(cid, EventType.POLICY_BLOCKED, 5, reason="anti-goal match"))
        state = replay(events)

        assert state.phase is TaskPhase.BLOCKED
        assert state.is_terminal
        assert not state.needs_recovery
        assert state.policy_reason == "anti-goal match"

    def test_awaiting_human_is_not_resumable(self) -> None:
        """A crash must never be interpretable as consent."""
        cid = new_correlation_id()
        events = build(cid, HAPPY_PATH[:5])
        events.append(make(cid, EventType.AWAITING_HUMAN_ATTESTATION, 6, reason="deletes files"))
        state = replay(events)

        assert state.phase is TaskPhase.AWAITING_HUMAN
        assert not state.phase.is_resumable
        assert state.awaiting_reason == "deletes files"

    def test_human_gate_clearing_resumes(self) -> None:
        cid = new_correlation_id()
        events = build(cid, HAPPY_PATH[:5])
        events += [
            make(cid, EventType.AWAITING_HUMAN_ATTESTATION, 6, reason="x"),
            make(cid, EventType.HUMAN_GATE_CLEARED, 7),
        ]
        state = replay(events)
        assert state.phase is TaskPhase.EXECUTING
        assert state.awaiting_reason is None

    def test_validation_failure_is_retryable_not_fatal(self) -> None:
        cid = new_correlation_id()
        events = build(cid, HAPPY_PATH[:7])
        events.append(make(cid, EventType.VALIDATION_FAILED, 8, verdict="FAIL_REJECT_RETRY"))
        state = replay(events)

        assert state.phase is TaskPhase.EXECUTING
        assert not state.is_terminal
        assert state.validation_verdict == "FAIL_REJECT_RETRY"
        assert len(state.errors) == 1


class TestRollbackSemantics:
    def test_rollback_rewinds_completed_steps(self) -> None:
        cid = new_correlation_id()
        events = build(cid, HAPPY_PATH[:9])  # both steps complete
        events.append(
            make(
                cid,
                EventType.STATE_ROLLBACK_TRIGGERED,
                10,
                restored_step_index=1,
                restored_manifest_hash="b" * 64,
            )
        )
        state = replay(events)

        assert state.phase is TaskPhase.ROLLED_BACK
        assert state.completed_steps == [0]  # step 1 undone
        assert state.current_step_index == 1
        assert state.rollback_count == 1
        assert state.checkpoint_manifest_hash == "b" * 64

    def test_rollback_is_counted(self) -> None:
        cid = new_correlation_id()
        events = build(cid, HAPPY_PATH[:6])
        for v in (7, 8):
            events.append(make(cid, EventType.STATE_ROLLBACK_TRIGGERED, v, restored_step_index=0))
        assert replay(events).rollback_count == 2


class TestCounters:
    def test_attempts_increment_per_execution_start(self) -> None:
        cid = new_correlation_id()
        events = build(cid, HAPPY_PATH[:5])
        for v in (6, 7, 8):
            events.append(make(cid, EventType.EXECUTION_STARTED, v, step_index=0))
        assert replay(events).attempts == 3

    def test_user_corrections_and_escalations_counted(self) -> None:
        cid = new_correlation_id()
        events = build(cid, HAPPY_PATH[:4])
        events += [
            make(cid, EventType.USER_CORRECTION, 5),
            make(cid, EventType.USER_CORRECTION, 6),
            make(cid, EventType.MODEL_ESCALATED, 7, to="claude-sonnet-5"),
        ]
        state = replay(events)
        assert state.user_corrections == 2
        assert state.escalation_count == 1

    def test_session_captured_from_first_event_carrying_one(self) -> None:
        cid, sid = new_correlation_id(), new_session_id()
        events = [
            LedgerEvent(
                correlation_id=cid,
                event_type=EventType.TASK_REQUESTED,
                state_version=1,
                session_id=sid,
            )
        ]
        assert replay(events).session_id == str(sid)


class TestSnapshotIntegration:
    async def test_project_uses_snapshot(self, ledger: LedgerStore) -> None:
        cid = new_correlation_id()
        for etype, payload in HAPPY_PATH:
            await ledger.append(LedgerEvent.create(cid, etype, payload=payload))

        full = await project(ledger, cid, use_snapshot=False)
        await ledger.save_snapshot(cid, full.state_version, full.model_dump(mode="json"))

        from_snapshot = await project(ledger, cid, use_snapshot=True)
        assert from_snapshot.phase is full.phase
        assert from_snapshot.completed_steps == full.completed_steps

    async def test_corrupt_snapshot_falls_back_to_full_replay(self, ledger: LedgerStore) -> None:
        """A snapshot is a cache. An unreadable one must not break recovery."""
        cid = new_correlation_id()
        for etype, payload in HAPPY_PATH:
            await ledger.append(LedgerEvent.create(cid, etype, payload=payload))

        await ledger.save_snapshot(cid, 5, {"not_a": "valid projection", "phase": 12345})

        state = await project(ledger, cid, use_snapshot=True)
        assert state.phase is TaskPhase.COMMITTED  # full replay still correct


class TestProperties:
    @given(
        seq=st.lists(
            st.sampled_from(
                [
                    EventType.TASK_REQUESTED,
                    EventType.TASK_QUEUED,
                    EventType.CONTEXT_HYDRATED,
                    EventType.PLAN_COMPILED,
                    EventType.POLICY_CLEARED,
                    EventType.EXECUTION_STARTED,
                    EventType.EXECUTION_COMPLETED,
                    EventType.VALIDATION_FAILED,
                    EventType.USER_CORRECTION,
                    EventType.STATE_ROLLBACK_TRIGGERED,
                    EventType.MUTATION_COMMITTED,
                    # N2.1 (ADR-0046): coder-session / mandate events are
                    # phase-inert, so replay must stay total over any
                    # ordering that includes them.
                    EventType.CODER_SESSION_STARTED,
                    EventType.TOOL_CALL_PROPOSED,
                    EventType.TOOL_CALL_DENIED,
                    EventType.TOOL_CALL_COMPLETED,
                    EventType.TOOL_CALL_FAILED,
                    EventType.CODER_SESSION_ENDED,
                    EventType.MANDATE_GRANTED,
                    EventType.MANDATE_REFUSED,
                    # W6 (C6.2, ADR-0050): the pipeline-platform rows are
                    # phase-inert too, so replay must stay total over any
                    # ordering that includes them — "all orderings
                    # including the new types" is this strategy's job.
                    EventType.PIPELINE_RUN_STARTED,
                    EventType.PIPELINE_RUN_COMPLETED,
                    EventType.PIPELINE_RUN_FAILED,
                    EventType.PIPELINE_RUN_DIVERGED,
                    EventType.PIPELINE_CALL_PROPOSED,
                    EventType.PIPELINE_CALL_COMPLETED,
                    EventType.PIPELINE_CALL_FAILED,
                ]
            ),
            min_size=1,
            max_size=25,
        )
    )
    @hyp_settings(max_examples=150, deadline=None)
    def test_replay_never_raises_on_any_ordering(self, seq: list[EventType]) -> None:
        """Total function: recovery meets malformed histories after crashes."""
        cid = uuid.uuid4()
        events = [make(cid, et, i + 1) for i, et in enumerate(seq)]
        state = replay(events)
        assert isinstance(state.phase, TaskPhase)
        assert state.attempts >= 0
        assert state.tokens_consumed >= 0

    @given(st.integers(min_value=1, max_value=30))
    @hyp_settings(max_examples=40, deadline=None)
    def test_state_version_tracks_last_event(self, n: int) -> None:
        cid = uuid.uuid4()
        events = [make(cid, EventType.EXECUTION_STARTED, i + 1) for i in range(n)]
        assert replay(events).state_version == n

    def test_modality_is_carried_from_events(self) -> None:
        cid = new_correlation_id()
        ev = LedgerEvent(
            correlation_id=cid,
            event_type=EventType.TASK_REQUESTED,
            state_version=1,
            execution_mode=ComplexityModality.MAX,
        )
        assert replay([ev]).modality is ComplexityModality.MAX


# ---------------------------------------------------------------------------
# W1-IMPL-01 (T-101): effect-bearing TOOL_CALL_* payload shapes must be
# replay-total — no payload the v2 producers (or a hostile writer) can put
# on a TOOL_CALL row may crash the fold or move a phase.
# ---------------------------------------------------------------------------

_LINEAGE = str(uuid.uuid4())
_SHA_A = "a" * 64


def _effect_payload(kind: str, compensation: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "v": 2,
        "id": _SHA_A,
        "kind": kind,
        "scope": _LINEAGE,
        "owner": {
            "lineage": _LINEAGE,
            "seq": 1,
            "event_type": "TOOL_CALL_COMPLETED",
            "discriminator": "sess-1:call-1:COMPLETED",
        },
        "compensation": compensation,
    }


def _v2_tool_payload(**extra: object) -> dict[str, Any]:
    payload = {
        "v": 2,
        "session_id": "sess-1",
        "call_id": "call-1",
        "tool": "write_file",
        "args_sha256": _SHA_A,
        "args_preview_redacted": "write_file(path=...)",
        "isolation_level": "PROCESS",
        "pre_sha256": None,
        "post_sha256": None,
        "patch_sha256": None,
    }
    payload.update(extra)
    return payload


_TOOL_CALL_PAYLOAD_SHAPES: list[dict[str, Any]] = [
    {},
    _v2_tool_payload(),
    _v2_tool_payload(effect=None),
    _v2_tool_payload(
        effect=_effect_payload(
            "file_write",
            {"action": "remove", "path": "a.txt", "prior_sha256": None,
             "prior_bytes_ref": None, "prior_mode": None, "manifest_ref": None,
             "manifest_hash": None},
        )
    ),
    _v2_tool_payload(
        effect=_effect_payload(
            "file_edit",
            {"action": "restore", "path": "a.txt", "prior_sha256": _SHA_A,
             "prior_bytes_ref": _SHA_A, "prior_mode": None, "manifest_ref": None,
             "manifest_hash": None},
        )
    ),
    _v2_tool_payload(
        effect=_effect_payload(
            "file_delete",
            {"action": "recreate", "path": "a.txt", "prior_sha256": _SHA_A,
             "prior_bytes_ref": _SHA_A, "prior_mode": 0o644, "manifest_ref": None,
             "manifest_hash": None},
        )
    ),
    _v2_tool_payload(
        effect=_effect_payload(
            "workspace_drift",
            {"action": "restore_snapshot", "path": None, "prior_sha256": None,
             "prior_bytes_ref": None, "prior_mode": None,
             "manifest_ref": _SHA_A, "manifest_hash": _SHA_A},
        )
    ),
    _v2_tool_payload(effect=_effect_payload("irreversible", None)),
    # Hostile shapes: junk kinds, malformed records, wrong types, unknown
    # versions — a fold that raises on any of these is not total.
    _v2_tool_payload(effect="junk"),
    _v2_tool_payload(effect={"v": 2}),
    _v2_tool_payload(effect={"v": 3, "id": _SHA_A}),
    _v2_tool_payload(effect=_effect_payload("time_travel", None)),
    _v2_tool_payload(effect=_effect_payload("file_delete", {"action": "explode"})),
    _v2_tool_payload(effect={"v": 2, "kind": ["file_delete"]}),
    _v2_tool_payload(effect={"fact_id": "f-1", "v": 2}),
    _v2_tool_payload(effect=42),
    _v2_tool_payload(effect=[{"v": 2}]),
    _v2_tool_payload(workspace_manifest_ref=_SHA_A, workspace_manifest_hash=_SHA_A),
    _v2_tool_payload(workspace_manifest_ref="not-a-hash"),
]


class TestReplayTotalOverEffectBearingPayloads:
    @given(
        etype=st.sampled_from(
            [
                EventType.TOOL_CALL_PROPOSED,
                EventType.TOOL_CALL_COMPLETED,
                EventType.TOOL_CALL_FAILED,
                EventType.TOOL_CALL_DENIED,
            ]
        ),
        payload=st.sampled_from(_TOOL_CALL_PAYLOAD_SHAPES),
    )
    @hyp_settings(max_examples=150, deadline=None)
    def test_replay_never_raises_on_effect_bearing_tool_call_payloads(
        self, etype: EventType, payload: dict[str, Any]
    ) -> None:
        cid = uuid.uuid4()
        events = [make(cid, etype, 1, **dict(payload))]
        state = replay(events)
        assert state.unknown_events == []
        assert state.attempts == 0

    @pytest.mark.parametrize("payload", _TOOL_CALL_PAYLOAD_SHAPES)
    def test_effect_payloads_never_reach_tier_state(self, payload: dict[str, Any]) -> None:
        """The tier fold must ignore TOOL_CALL rows whatever they carry —
        an effect field (or any other key) must not smuggle state in."""
        from paa.ledger.replay import apply_tier_event

        state: dict[str, Any] = {}
        folded = apply_tier_event(
            state,
            make(uuid.uuid4(), EventType.TOOL_CALL_COMPLETED, 1, **dict(payload)),
        )
        assert folded == state == {}


#: The event types whose fold reads a step (#323): the four the pipeline
#: emits step-scoped, plus the task-wide failure that can name a step in its
#: payload. Every one of them must stay total over the three fields.
_STEP_SCOPED_EVENT_TYPES = (
    EventType.EXECUTION_STARTED,
    EventType.EXECUTION_COMPLETED,
    EventType.EXECUTION_FAILED,
    EventType.VALIDATION_FAILED,
    EventType.CRITIQUE_CONCLUDED,
)

#: A ``step-N`` discriminator past the interpreter's int-conversion limit
#: (4300 digits by default): ``int()`` raises ValueError on it, and it is a
#: string Python's ``json`` round-trips.
_OVERLONG_DISCRIMINATOR = "step-" + "1" * 5000


class TestStepAttemptsProjection:
    """Issue #323: per-step attempt counters survive replay and rollbacks."""

    def test_step_attempts_tracks_each_step_monotonically(self) -> None:
        cid = uuid.uuid4()
        events = [
            make(cid, EventType.TASK_REQUESTED, version=1),
            make(
                cid,
                EventType.EXECUTION_STARTED,
                version=2,
                step_index=0,
            ).model_copy(update={"attempt": 0, "discriminator": "step-0"}),
            make(
                cid,
                EventType.VALIDATION_FAILED,
                version=3,
                step_index=0,
                verdict="FAIL_REJECT_RETRY",
            ).model_copy(update={"attempt": 0, "discriminator": "step-0"}),
            make(
                cid,
                EventType.EXECUTION_STARTED,
                version=4,
                step_index=0,
            ).model_copy(update={"attempt": 1, "discriminator": "step-0"}),
            make(
                cid,
                EventType.EXECUTION_COMPLETED,
                version=5,
                step_index=0,
            ).model_copy(update={"attempt": 1, "discriminator": "step-0"}),
            make(
                cid,
                EventType.EXECUTION_STARTED,
                version=6,
                step_index=1,
            ).model_copy(update={"attempt": 0, "discriminator": "step-1"}),
        ]
        proj = replay(events)
        assert proj.step_attempts == {0: 2, 1: 1}
        assert proj.attempts == 3

    def test_rollback_preserves_step_attempts(self) -> None:
        cid = uuid.uuid4()
        events = [
            make(cid, EventType.TASK_REQUESTED, version=1),
            make(
                cid,
                EventType.EXECUTION_STARTED,
                version=2,
                step_index=0,
            ).model_copy(update={"attempt": 0, "discriminator": "step-0"}),
            make(
                cid,
                EventType.EXECUTION_COMPLETED,
                version=3,
                step_index=0,
            ).model_copy(update={"attempt": 0, "discriminator": "step-0"}),
            make(
                cid,
                EventType.STATE_ROLLBACK_TRIGGERED,
                version=4,
                restored_step_index=0,
            ),
        ]
        proj = replay(events)
        assert 0 not in proj.completed_steps
        assert proj.step_attempts == {0: 1}

    async def test_legacy_snapshot_without_step_attempts_replays_from_genesis(
        self, ledger
    ) -> None:
        from paa.ledger.replay import project

        cid = uuid.uuid4()
        await ledger.append(
            make(cid, EventType.TASK_REQUESTED, version=1, request={"goal": "test"})
        )
        await ledger.append(
            make(cid, EventType.EXECUTION_STARTED, version=2, step_index=0).model_copy(
                update={"attempt": 0, "discriminator": "step-0"}
            )
        )
        full = await project(ledger, cid, use_snapshot=False)
        stale_dump = full.model_dump(mode="json")
        stale_dump.pop("step_attempts")
        await ledger.save_snapshot(cid, full.state_version, stale_dump)
        rebuilt = await project(ledger, cid, use_snapshot=True)
        assert rebuilt.step_attempts == {0: 1}

    def test_discriminator_fallback_and_non_decreasing(self) -> None:
        cid = uuid.uuid4()
        events = [
            make(cid, EventType.TASK_REQUESTED, version=1),
            make(cid, EventType.EXECUTION_STARTED, version=2).model_copy(
                update={"attempt": 2, "discriminator": "step-3"}
            ),
            # Out-of-order lower attempt must not decrement step_attempts[3].
            make(cid, EventType.VALIDATION_FAILED, version=3).model_copy(
                update={"attempt": 0, "discriminator": "step-3"}
            ),
            # Non-ASCII digit, bool, and negative attempts must not raise or record.
            make(cid, EventType.EXECUTION_STARTED, version=4).model_copy(
                update={"attempt": 0, "discriminator": "step-²"}
            ),
            make(cid, EventType.EXECUTION_STARTED, version=5, step_index=True).model_copy(
                update={"attempt": 0}
            ),
            make(cid, EventType.EXECUTION_STARTED, version=6, step_index=4).model_copy(
                update={"attempt": True}
            ),
            make(cid, EventType.EXECUTION_STARTED, version=7, step_index=4).model_copy(
                update={"attempt": -1}
            ),
            # Step-scoped EXECUTION_FAILED advances step_attempts too.
            make(cid, EventType.EXECUTION_FAILED, version=8, step_index=5).model_copy(
                update={"attempt": 1, "discriminator": "step-5"}
            ),
        ]
        proj = replay(events)
        assert proj.step_attempts == {3: 3, 5: 2}

    def test_a_task_wide_execution_failure_does_not_fold_step_attempts(self) -> None:
        """The orchestrator's task-wide ``EXECUTION_FAILED`` is not step-scoped.

        It carries the task-level ``EXECUTION_STARTED`` count as its
        ``attempt`` and no discriminator, while its payload can still name
        the failing step (``PaaError.to_payload`` keeps ``step_index``) —
        folding that row would write the task's count into the step's
        budget: here ``step_attempts[2]`` would read 7, not the 3 the step
        actually used. Only a row carrying the ``step-N`` discriminator
        moves the map.
        """
        cid = uuid.uuid4()
        events = [
            make(cid, EventType.TASK_REQUESTED, version=1),
            *[
                make(cid, EventType.EXECUTION_STARTED, version=v, step_index=2).model_copy(
                    update={"attempt": n, "discriminator": "step-2"}
                )
                for v, n in ((2, 0), (3, 1), (4, 2))
            ],
            make(cid, EventType.EXECUTION_FAILED, version=5, step_index=2).model_copy(
                update={"attempt": 6}
            ),
        ]
        proj = replay(events)
        assert proj.step_attempts == {2: 3}
        assert proj.attempts == 3

    def test_json_snapshot_string_keys_round_trip(self) -> None:
        from paa.ledger.replay import TaskProjection

        cid = uuid.uuid4()
        proj = TaskProjection.model_validate(
            {
                "correlation_id": str(cid),
                "step_attempts": {"0": 2, "3": 1},
            }
        )
        assert proj.step_attempts == {0: 2, 3: 1}

    @pytest.mark.parametrize("etype", _STEP_SCOPED_EVENT_TYPES)
    @pytest.mark.parametrize(
        "payload, discriminator",
        [
            # ``int()`` raises OverflowError on an infinite float — not the
            # ValueError the fold used to catch — and Python's ``json`` both
            # writes and reads ``Infinity``.
            ({"step_index": float("inf")}, "step-0"),
            ({"step_index": float("-inf")}, None),
            # A digit string past the interpreter's int-conversion limit
            # raises ValueError, and the discriminator fallback used to
            # convert it outside its guard.
            ({}, _OVERLONG_DISCRIMINATOR),
        ],
    )
    def test_an_unconvertible_step_folds_to_no_attempt(
        self, etype: EventType, payload: dict[str, Any], discriminator: str | None
    ) -> None:
        """A row whose step is an unconvertible number names no step (#323).

        Each of these used to raise on every step-scoped event type: the
        fold aborted ``project()``, and the sweep reported the lineage
        UNRECOVERABLE on every boot. The value names no step, so the right
        reading is "no step" — record nothing, move nothing, never raise.
        """
        cid = uuid.uuid4()
        state = TaskProjection(correlation_id=str(cid), step_attempts={0: 1})
        before = state.model_dump()
        event = make(cid, etype, version=1, **payload).model_copy(
            update={"attempt": 0, "discriminator": discriminator}
        )

        folded = apply_event(state, event)

        assert folded.step_attempts == {0: 1}
        assert state.model_dump() == before

    @given(
        fields=st.one_of(
            # The rows that make ``int()`` raise, every field of them: an
            # infinite ``step_index`` (OverflowError) and a digit-string
            # discriminator past the int-conversion limit (ValueError), with
            # an ``attempt`` the fold accepts so the conversion is reached at
            # all. Half the examples come from here, so these turn up on the
            # first few draws rather than when a float strategy happens to
            # land on an edge — a strategy that might produce the raising
            # input makes the test a coin flip.
            st.fixed_dictionaries(
                {
                    "etype": st.sampled_from(_STEP_SCOPED_EVENT_TYPES),
                    "attempt": st.integers(min_value=0, max_value=4),
                    "step_index": st.sampled_from(
                        [float("inf"), float("-inf"), float("nan"), None]
                    ),
                    "discriminator": st.sampled_from([_OVERLONG_DISCRIMINATOR, "step-0", None]),
                }
            ),
            # The other half: anything at all in the three fields.
            st.fixed_dictionaries(
                {
                    "etype": st.sampled_from(_STEP_SCOPED_EVENT_TYPES),
                    "attempt": st.one_of(
                        st.integers(min_value=0, max_value=4),
                        st.integers(min_value=-4, max_value=-1),
                        st.booleans(),
                        st.none(),
                        st.floats(allow_nan=True, allow_infinity=True),
                        st.text(max_size=3),
                    ),
                    "step_index": st.one_of(
                        st.none(),
                        st.integers(min_value=-3, max_value=3),
                        st.booleans(),
                        st.floats(allow_nan=True, allow_infinity=True),
                        st.text(max_size=6),
                        st.lists(st.integers(), max_size=2),
                    ),
                    "discriminator": st.one_of(
                        st.none(),
                        st.sampled_from(
                            [
                                "step-",
                                "step-0",
                                "step-12",
                                _OVERLONG_DISCRIMINATOR,
                                "step-٣",
                                "step-²",
                                "step--1",
                                "step- 1",
                                "step-1e3",
                                "task",
                            ]
                        ),
                        st.text(max_size=5),
                    ),
                }
            ),
        )
    )
    @hyp_settings(max_examples=300, deadline=None)
    def test_the_step_attempt_fold_is_total_over_adversarial_fields(
        self, fields: dict[str, Any]
    ) -> None:
        """The step-attempt fold never raises and never misrecords (#323).

        ``model_copy`` bypasses the ``ge=0`` guard on ``attempt`` on purpose,
        so a bool, a negative, a None and a float all reach the fold, and so
        do both conversions' raising inputs. Whatever the row carries, the
        fold is pure, every recorded attempt is a positive int under a
        non-negative int key, and nothing it already knew is lowered.
        """
        cid = uuid.uuid4()
        step_index = fields["step_index"]
        payload = {} if step_index is None else {"step_index": step_index}
        event = (
            make(cid, fields["etype"], version=1, **payload)
            .model_copy(update={"attempt": fields["attempt"]})
            .model_copy(update={"discriminator": fields["discriminator"]})
        )
        state = TaskProjection(correlation_id=str(cid), step_attempts={0: 2})
        before = state.model_dump()

        folded = apply_event(state, event)

        assert state.model_dump() == before
        assert folded.step_attempts.get(0, 0) >= 2
        for key, value in folded.step_attempts.items():
            # A real int, not the bool ``int()`` would have admitted.
            assert isinstance(key, int) and not isinstance(key, bool) and key >= 0
            assert isinstance(value, int) and not isinstance(value, bool) and value >= 1
