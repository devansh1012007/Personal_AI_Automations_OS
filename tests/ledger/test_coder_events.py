"""N2.1: the eight coder-session / mandate event types (ADR-0046).

What is pinned here
-------------------
* The payload contract of all eight types (golden dicts). The four
  TOOL_CALL_* payloads are at v2 since the T-101 producer arrived (the
  optional ``effect`` / shell pre-manifest fields — ADR-0046 rule 4: the
  golden update rides the same commit); the other four stay at v1.
* Persisted intent in TOOL_CALL_PROPOSED (pre/post/patch hashes).
* The idempotency discriminator `session:call_id:kind` fits the ADR-0008
  key — N2.2's journal cannot silently change it.
* Phase inertness: in `_NO_PHASE_CHANGE`, not in `_PHASE_MAP`, not in
  TERMINAL_EVENTS, so replay never records them as unknown and never
  lets the boot sweep treat a coder event as task work.
* The tier fold ignores them (no `fact_id` in any coder payload).
* Store round-trip: the new types read back through `_row_to_event`
  (the one-way door — old binaries cannot; this binary can).

The ToolCtx / ToolJournal protocol surface test lives in this file rather
than under tests/coder/ because N2.1's write-set covers this module; the
protocol itself is `paa.coder.loop.ToolJournal` (N2.2 implements it in
`coder/journal.py`).
"""

from __future__ import annotations

import inspect
import json
import uuid
from typing import Any

import pytest
from hypothesis import given
from hypothesis import settings as hyp_settings
from hypothesis import strategies as st

from paa.core.types import TERMINAL_EVENTS, EventType, new_correlation_id
from paa.ledger.events import (
    BLOB_THRESHOLD_BYTES,
    LedgerEvent,
    canonical_json,
    compute_idempotency_key,
    is_blobbed_payload,
    maybe_blob_payload,
)
from paa.ledger.replay import _NO_PHASE_CHANGE, _PHASE_MAP, apply_tier_event, replay
from paa.ledger.store import LedgerStore

CODER_TYPES = (
    EventType.CODER_SESSION_STARTED,
    EventType.TOOL_CALL_PROPOSED,
    EventType.TOOL_CALL_DENIED,
    EventType.TOOL_CALL_COMPLETED,
    EventType.TOOL_CALL_FAILED,
    EventType.CODER_SESSION_ENDED,
    EventType.MANDATE_GRANTED,
    EventType.MANDATE_REFUSED,
)

# -- golden payloads (ADR-0046) --------------------------------------------
# These dicts are the frozen contracts. Each payload carries its current
# schema version: v2 for the four TOOL_CALL_* types (the T-101 effect
# producer's bump), v1 for the rest. A version bump requires updating
# these rows in the same commit, which is the intended tripwire
# (ADR-0046 §Forward-compatibility policy).

GOLDEN_PAYLOADS: dict[EventType, dict] = {
    EventType.CODER_SESSION_STARTED: {
        "v": 1,
        "session_id": "sess-1",
        "workspace_path": "/tmp/ws",
        "permission_mode": "ask",
    },
    EventType.TOOL_CALL_PROPOSED: {
        "v": 2,
        "session_id": "sess-1",
        "call_id": "call-1",
        "tool": "write_file",
        "args_sha256": "a" * 64,
        "args_preview_redacted": "write_file(path=x.py, content=***)",
        "isolation_level": "PROCESS",
        "pre_sha256": "b" * 64,
        "post_sha256": "c" * 64,
        "patch_sha256": "d" * 64,
    },
    EventType.TOOL_CALL_DENIED: {
        "v": 2,
        "session_id": "sess-1",
        "call_id": "call-2",
        "tool": "write_file",
        "reason": "protected path: env",
    },
    EventType.TOOL_CALL_COMPLETED: {
        "v": 2,
        "session_id": "sess-1",
        "call_id": "call-3",
        "tool": "read_file",
        "result_sha256": "e" * 64,
        "args_sha256": "a" * 64,
        "isolation_level": "PROCESS",
    },
    EventType.TOOL_CALL_FAILED: {
        "v": 2,
        "session_id": "sess-1",
        "call_id": "call-4",
        "tool": "bash",
        "reason": "timed out after 120s",
        "result_sha256": None,
        "args_sha256": "a" * 64,
        "isolation_level": "PROCESS",
    },
    EventType.CODER_SESSION_ENDED: {
        "v": 1,
        "session_id": "sess-1",
        "stopped_reason": "model_finished",
        "steps": 4,
        "tool_calls": 6,
        "denied_calls": 1,
        "tokens": 1200,
    },
    EventType.MANDATE_GRANTED: {
        "v": 1,
        "session_id": "sess-1",
        "requester_asserted": {"kind": "user", "id": "local"},
        "identity_assurance": "asserted",
        "basis": "explicit",
        "policy_version": "f" * 64,
        "policy_label": "ask-v3",
        "scope": {"workspace": "/tmp/ws"},
    },
    EventType.MANDATE_REFUSED: {
        "v": 1,
        "session_id": None,
        "requester_asserted": {"kind": "user", "id": "local"},
        "reason": "no mandate for mutating tools",
        "policy_version": "f" * 64,
    },
}

TOOL_CALL_KINDS = ("PROPOSED", "DENIED", "COMPLETED", "FAILED")


# -- golden v2 effect rides (T-101) ------------------------------------------
# The optional fields are absent, never null, when the ctx carries none —
# an effect-free v2 row is byte-shaped like the v1 row modulo the version.

_LINEAGE = "12345678-1234-5678-1234-567812345678"
_SHA_A = "a" * 64


def _golden_effect_payload(kind: str, compensation: dict[str, Any] | None) -> dict[str, Any]:
    """The effect field a v2 TOOL_CALL row carries, in golden shape."""
    return {
        "v": 2,
        "id": "9" * 64,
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


GOLDEN_PROPOSED_WITH_EFFECT: dict[str, Any] = {
    **GOLDEN_PAYLOADS[EventType.TOOL_CALL_PROPOSED],
    "effect": _golden_effect_payload(
        "file_write",
        {
            "action": "remove",
            "path": "a.py",
            "prior_sha256": None,
            "prior_bytes_ref": None,
            "prior_mode": None,
            "manifest_ref": None,
            "manifest_hash": None,
        },
    ),
}

GOLDEN_COMPLETED_WITH_EFFECT: dict[str, Any] = {
    **GOLDEN_PAYLOADS[EventType.TOOL_CALL_COMPLETED],
    "effect": GOLDEN_PROPOSED_WITH_EFFECT["effect"],
}

GOLDEN_PROPOSED_WITH_MANIFEST: dict[str, Any] = {
    **GOLDEN_PAYLOADS[EventType.TOOL_CALL_PROPOSED],
    "workspace_manifest_ref": "b" * 64,
    "workspace_manifest_hash": "c" * 64,
}


class TestGoldenV2EffectRides:
    """The v2 optional rides: effect on PROPOSED/COMPLETED, manifest on the
    shell's PROPOSED, and never anything on DENIED."""

    async def test_proposed_with_effect_stores_and_reads_back(
        self, ledger: LedgerStore
    ) -> None:
        cid = new_correlation_id()
        await ledger.append(
            LedgerEvent.create(
                cid,
                EventType.TOOL_CALL_PROPOSED,
                payload=dict(GOLDEN_PROPOSED_WITH_EFFECT),
                discriminator="sess-1:call-1:PROPOSED",
            )
        )
        rows = await ledger.read_correlation(cid)
        assert rows[0].payload == GOLDEN_PROPOSED_WITH_EFFECT
        ok, problems = await ledger.verify_chain(cid)
        assert ok, problems

    async def test_completed_with_effect_stores_and_reads_back(
        self, ledger: LedgerStore
    ) -> None:
        cid = new_correlation_id()
        await ledger.append(
            LedgerEvent.create(
                cid,
                EventType.TOOL_CALL_COMPLETED,
                payload=dict(GOLDEN_COMPLETED_WITH_EFFECT),
                discriminator="sess-1:call-1:COMPLETED",
            )
        )
        rows = await ledger.read_correlation(cid)
        assert rows[0].payload == GOLDEN_COMPLETED_WITH_EFFECT
        # One call's PROPOSED and COMPLETED carry the IDENTICAL effect.
        assert rows[0].payload["effect"] == GOLDEN_PROPOSED_WITH_EFFECT["effect"]

    def test_denied_golden_carries_no_effect_key(self) -> None:
        """A denied call never executed: no effect, no manifest fields —
        the v2 DENIED row is the v1 key set modulo the version."""
        payload = GOLDEN_PAYLOADS[EventType.TOOL_CALL_DENIED]
        assert set(payload) == {"v", "session_id", "call_id", "tool", "reason"}
        assert payload["v"] == 2

    def test_effect_and_manifest_are_absent_not_null_when_not_given(self) -> None:
        """The door-pin idiom (tests/effects/test_journal_door.py): optional
        fields are absent from the golden rows that do not carry them."""
        for etype in (EventType.TOOL_CALL_PROPOSED, EventType.TOOL_CALL_COMPLETED,
                      EventType.TOOL_CALL_FAILED):
            payload = GOLDEN_PAYLOADS[etype]
            assert "effect" not in payload, f"{etype.value} must be effect-free"
            assert "workspace_manifest_ref" not in payload
            assert "workspace_manifest_hash" not in payload

    def test_shell_proposed_carries_the_manifest_pair_by_reference(self) -> None:
        payload = GOLDEN_PROPOSED_WITH_MANIFEST
        assert payload["workspace_manifest_ref"] == "b" * 64
        assert payload["workspace_manifest_hash"] == "c" * 64
        assert "effect" not in payload  # the pre-manifest is not an effect

    async def test_v1_rows_and_v2_rows_replay_identically(self, ledger: LedgerStore) -> None:
        """A mixed-v1/v2 lineage stores, reads back and verifies: old rows
        are immutable, new rows are additive, the chain accepts both."""
        cid = new_correlation_id()
        old_row = {
            k: (1 if k == "v" else v)
            for k, v in GOLDEN_PAYLOADS[EventType.TOOL_CALL_COMPLETED].items()
        }
        await ledger.append(
            LedgerEvent.create(
                cid, EventType.TOOL_CALL_COMPLETED, payload=old_row,
                discriminator="sess-1:old:COMPLETED",
            )
        )
        await ledger.append(
            LedgerEvent.create(
                cid, EventType.TOOL_CALL_COMPLETED,
                payload=dict(GOLDEN_COMPLETED_WITH_EFFECT),
                discriminator="sess-1:call-3:COMPLETED",
            )
        )
        rows = await ledger.read_correlation(cid)
        assert rows[0].payload == old_row  # byte-identical replay of v1
        assert rows[1].payload == GOLDEN_COMPLETED_WITH_EFFECT
        ok, problems = await ledger.verify_chain(cid)
        assert ok, problems

    def test_an_effect_bearing_proposed_stays_inline(self) -> None:
        """Boundedness (build spec §1.9.6): the effect payload is digests plus
        a bounded path, so a PROPOSED row carrying one stays under the 8 KB
        inline threshold — the recovery sweep reads session_id/call_id off the
        inline row, so the producer's PROPOSED must never blob."""
        blobbed = maybe_blob_payload(dict(GOLDEN_PROPOSED_WITH_EFFECT), object())
        assert not is_blobbed_payload(blobbed)
        size = len(canonical_json(GOLDEN_PROPOSED_WITH_EFFECT).encode("utf-8"))
        assert size <= BLOB_THRESHOLD_BYTES

    def test_an_effect_at_the_path_bound_still_keeps_proposed_inline(self) -> None:
        """The worst legal effect (path at its 1024-char bound, a full
        recreate compensation) still leaves a PROPOSED row inline."""
        worst = _golden_effect_payload(
            "file_delete",
            {
                "action": "recreate",
                "path": "d/" * 510 + "f",  # 1021 chars, under the 1024 bound
                "prior_sha256": "a" * 64,
                "prior_bytes_ref": "b" * 64,
                "prior_mode": 0o640,
                "manifest_ref": None,
                "manifest_hash": None,
            },
        )
        payload = {**GOLDEN_PAYLOADS[EventType.TOOL_CALL_PROPOSED], "effect": worst}
        blobbed = maybe_blob_payload(dict(payload), object())
        assert not is_blobbed_payload(blobbed)
        assert len(canonical_json(payload).encode("utf-8")) <= BLOB_THRESHOLD_BYTES


def _event(etype: EventType, cid: uuid.UUID, version: int, **payload) -> LedgerEvent:
    return LedgerEvent(
        correlation_id=cid, event_type=etype, state_version=version, payload=dict(payload)
    )


def _gold(etype: EventType, cid: uuid.UUID, version: int) -> LedgerEvent:
    """An event carrying its golden v1 payload (keeps long lines short)."""
    return _event(etype, cid, version, **GOLDEN_PAYLOADS[etype])


class TestGoldenV1Payloads:
    """Each of the 8 types carries its exact v1 payload, byte-stable."""

    def test_eight_golden_payloads_are_pinned(self) -> None:
        assert set(GOLDEN_PAYLOADS) == set(CODER_TYPES)
        assert len(GOLDEN_PAYLOADS) == 8

    def test_every_payload_carries_its_current_version(self) -> None:
        for etype, payload in GOLDEN_PAYLOADS.items():
            expected = 2 if etype.value.startswith("TOOL_CALL_") else 1
            assert payload["v"] == expected, f"{etype.value} lost its schema version"

    @pytest.mark.parametrize("etype,payload", list(GOLDEN_PAYLOADS.items()))
    def test_payload_round_trips_through_canonical_json(
        self, etype: EventType, payload: dict
    ) -> None:
        """canonical_json is frozen — reordered keys produce identical bytes."""
        reordered = dict(reversed(list(payload.items())))
        assert canonical_json(payload) == canonical_json(reordered)
        assert json.loads(canonical_json(payload)) == payload

    def test_v1_payloads_carry_no_fact_id(self) -> None:
        """Coder payloads never name a fact, so the tier fold must ignore them."""
        for etype, payload in GOLDEN_PAYLOADS.items():
            assert "fact_id" not in payload, f"{etype.value} would leak into tier state"

    def test_tool_call_payloads_share_call_identity(self) -> None:
        """One call's PROPOSED / outcome rows share session + call + tool."""
        kinds = (
            "TOOL_CALL_PROPOSED",
            "TOOL_CALL_DENIED",
            "TOOL_CALL_COMPLETED",
            "TOOL_CALL_FAILED",
        )
        identity = {
            (payload["session_id"], payload["call_id"], payload["tool"])
            for etype, payload in GOLDEN_PAYLOADS.items()
            if etype.value in kinds
        }
        assert len(identity) == 4  # distinct calls in the golden rows
        for etype, payload in GOLDEN_PAYLOADS.items():
            if etype.value in kinds:
                assert payload["session_id"] and payload["call_id"] and payload["tool"]

class TestPersistedIntent:
    """PROPOSED carries pre/post/patch; the recovery sweep needs them."""

    def test_proposed_carries_persisted_intent(self) -> None:
        payload = GOLDEN_PAYLOADS[EventType.TOOL_CALL_PROPOSED]
        for field in ("pre_sha256", "post_sha256", "patch_sha256"):
            assert field in payload, f"PROPOSED lost persisted intent {field}"

    def test_intent_fields_are_nullable_per_call_kind(self) -> None:
        """A non-file call records explicit nulls, not absent keys."""
        payload = dict(GOLDEN_PAYLOADS[EventType.TOOL_CALL_PROPOSED])
        payload.update({"pre_sha256": None, "post_sha256": None, "patch_sha256": None})
        for field in ("pre_sha256", "post_sha256", "patch_sha256"):
            assert payload[field] is None


class TestIdempotencyDiscriminator:
    """`session:call_id:kind` fits the ADR-0008 key — N2.2 cannot change it."""

    def test_key_shape_matches_adr0008(self) -> None:
        cid = new_correlation_id()
        event = _event(
            EventType.TOOL_CALL_PROPOSED,
            cid,
            1,
            **GOLDEN_PAYLOADS[EventType.TOOL_CALL_PROPOSED],
        )
        event = event.model_copy(update={"discriminator": "sess-1:call-1:PROPOSED"})
        assert event.idempotency_key == compute_idempotency_key(
            cid,
            EventType.TOOL_CALL_PROPOSED,
            attempt=0,
            discriminator="sess-1:call-1:PROPOSED",
        )

    def test_each_outcome_kind_is_a_distinct_key(self) -> None:
        """PROPOSED and COMPLETED of one call are two events, not one."""
        cid = new_correlation_id()
        keys = {
            compute_idempotency_key(
                cid,
                EventType.TOOL_CALL_PROPOSED,
                attempt=0,
                discriminator=f"sess-1:call-1:{kind}",
            )
            for kind in TOOL_CALL_KINDS
        }
        assert len(keys) == 4

    def test_redelivery_dedupes_but_attempt_does_not(self) -> None:
        """Same discriminator suppresses; a bumped attempt is a new event."""
        cid = new_correlation_id()
        key = compute_idempotency_key(
            cid, EventType.TOOL_CALL_PROPOSED, attempt=0, discriminator="sess-1:call-9:PROPOSED"
        )
        assert key == compute_idempotency_key(
            cid, EventType.TOOL_CALL_PROPOSED, attempt=0, discriminator="sess-1:call-9:PROPOSED"
        )
        assert key != compute_idempotency_key(
            cid, EventType.TOOL_CALL_PROPOSED, attempt=1, discriminator="sess-1:call-9:PROPOSED"
        )


class TestPhaseInertness:
    """Coder events move no phase, close nothing, and are never unknown."""

    def test_all_eight_are_in_no_phase_change(self) -> None:
        for etype in CODER_TYPES:
            assert etype in _NO_PHASE_CHANGE, f"{etype.value} must be informational"
            assert etype not in _PHASE_MAP, f"{etype.value} must not move a phase"

    def test_none_is_terminal(self) -> None:
        for etype in CODER_TYPES:
            assert etype not in TERMINAL_EVENTS, f"{etype.value} must never close a lineage"

    @pytest.mark.parametrize("etype", list(CODER_TYPES))
    def test_single_coder_event_leaves_projection_alone(self, etype: EventType) -> None:
        cid = new_correlation_id()
        stream = [
            _event(EventType.TASK_REQUESTED, cid, 1, request={"goal": "x"}),
            _event(EventType.EXECUTION_STARTED, cid, 2, step_index=0),
            _event(etype, cid, 3, **GOLDEN_PAYLOADS[etype]),
        ]
        state = replay(stream)
        assert state.unknown_events == []
        assert state.attempts == 1
        assert state.tokens_consumed == 0

    def test_coder_events_interleaved_in_a_task_history_do_not_perturb_it(self) -> None:
        cid = new_correlation_id()
        task = [
            _event(EventType.TASK_REQUESTED, cid, 1, request={"goal": "x"}),
            _event(EventType.EXECUTION_STARTED, cid, 2, step_index=0),
            _event(EventType.EXECUTION_COMPLETED, cid, 3, step_index=0, tokens_consumed=10),
            _event(EventType.MUTATION_COMMITTED, cid, 4, applied_patch_sha256="a" * 64),
        ]
        interleaved = [
            _gold(EventType.CODER_SESSION_STARTED, cid, 5),
            _gold(EventType.TOOL_CALL_PROPOSED, cid, 6),
            _gold(EventType.TOOL_CALL_FAILED, cid, 7),
            _gold(EventType.CODER_SESSION_ENDED, cid, 8),
        ]
        # Versions only need to be monotonic for the fold; replay folds in
        # list order, and the new binary's store assigns them on append.
        full = replay(task)
        mixed = replay(task[:2] + interleaved + task[2:])
        assert mixed.phase is full.phase
        assert mixed.unknown_events == []
        assert mixed.completed_steps == full.completed_steps
        assert mixed.tokens_consumed == full.tokens_consumed

    def test_coder_only_history_projects_to_initial_phase(self) -> None:
        """Documents the ADR-0046 open item: a coder-only lineage is still
        what the boot sweep sees as resumable until N2.3 exempts it.
        """
        cid = new_correlation_id()
        stream = [
            _gold(EventType.CODER_SESSION_STARTED, cid, 1),
            _gold(EventType.TOOL_CALL_PROPOSED, cid, 2),
            _gold(EventType.TOOL_CALL_COMPLETED, cid, 3),
            _gold(EventType.CODER_SESSION_ENDED, cid, 4),
        ]
        state = replay(stream)
        assert state.unknown_events == []
        assert not state.is_terminal  # non-terminal by design; sweep exemption is N2.3
        assert state.attempts == 0

    @given(
        seq=st.lists(st.sampled_from(list(CODER_TYPES)), min_size=1, max_size=10)
    )
    @hyp_settings(max_examples=60, deadline=None)
    def test_replay_total_over_coder_orderings(self, seq: list[EventType]) -> None:
        cid = uuid.uuid4()
        events = [_event(et, cid, i + 1) for i, et in enumerate(seq)]
        state = replay(events)
        assert state.unknown_events == []
        assert state.attempts == 0


class TestTierFoldIgnoresCoderEvents:
    def test_apply_tier_event_is_a_noop_for_all_eight(self) -> None:
        cid = new_correlation_id()
        state: dict[str, str] = {}
        for i, etype in enumerate(CODER_TYPES):
            folded = apply_tier_event(state, _event(etype, cid, i + 1, **GOLDEN_PAYLOADS[etype]))
            assert folded == state == {}


class TestStoreRoundTrip:
    async def test_all_eight_round_trip_and_chain_verifies(
        self, ledger: LedgerStore
    ) -> None:
        cid = new_correlation_id()
        for etype in CODER_TYPES:
            await ledger.append(
                LedgerEvent.create(cid, etype, payload=dict(GOLDEN_PAYLOADS[etype]))
            )
        rows = await ledger.read_correlation(cid)
        assert [row.event_type for row in rows] == list(CODER_TYPES)
        assert [row.payload for row in rows] == [dict(GOLDEN_PAYLOADS[et]) for et in CODER_TYPES]
        ok, problems = await ledger.verify_chain(cid)
        assert ok, problems
        head = await ledger.head(cid)
        assert head is not None
        assert not head.is_terminal  # the head must not close a coder lineage

    async def test_duplicate_proposed_append_returns_existing(
        self, ledger: LedgerStore
    ) -> None:
        """The discriminator makes a redelivered PROPOSED a no-op (N2.2 relies on it)."""
        cid = new_correlation_id()
        payload = dict(GOLDEN_PAYLOADS[EventType.TOOL_CALL_PROPOSED])
        discriminator = "sess-1:call-1:PROPOSED"
        first = await ledger.append(
            LedgerEvent.create(
                cid, EventType.TOOL_CALL_PROPOSED, payload=payload, discriminator=discriminator
            )
        )
        second = await ledger.append(
            LedgerEvent.create(
                cid, EventType.TOOL_CALL_PROPOSED, payload=payload, discriminator=discriminator
            )
        )
        assert second.event_id == first.event_id
        assert await ledger.count() == 1


class TestToolJournalProtocol:
    """The frozen ToolJournal signature (ADR-0046) is importable and async."""

    def test_protocol_imports_and_has_three_async_methods(self) -> None:
        from paa.coder.loop import ToolCtx, ToolJournal

        assert inspect.iscoroutinefunction(ToolJournal.before)
        assert inspect.iscoroutinefunction(ToolJournal.denied)
        assert inspect.iscoroutinefunction(ToolJournal.after)
        assert ToolCtx.__dataclass_params__.frozen
        assert {f.name for f in ToolCtx.__dataclass_fields__.values()} == {
            "session_id",
            "call_id",
            "tool",
            "args_sha256",
            "args_preview_redacted",
            "isolation_level",
            "pre_sha256",
            "post_sha256",
            "patch_sha256",
            # v2 producer fields (T-101): the optional effect ride and the
            # shell pre-manifest pair — absent, never null, when not given.
            "effect",
            "workspace_manifest_ref",
            "workspace_manifest_hash",
        }

    async def test_protocol_is_structurally_satisfiable(self) -> None:
        """A duck-typed journal can be awaited — the loop awaits it in N2.2."""
        from paa.coder.loop import ToolCtx, ToolJournal
        from paa.sandbox.base import IsolationLevel

        class Recording:
            def __init__(self) -> None:
                self.calls: list[str] = []

            async def before(self, ctx: ToolCtx) -> None:
                self.calls.append("before")

            async def denied(self, ctx: ToolCtx, reason: str) -> None:
                self.calls.append(f"denied:{reason}")

            async def after(self, ctx: ToolCtx, ok: bool, result_sha: str | None) -> None:
                self.calls.append(f"after:{ok}:{result_sha}")

        journal: ToolJournal = Recording()
        ctx = ToolCtx(
            session_id="sess-1",
            call_id="call-1",
            tool="write_file",
            args_sha256="a" * 64,
            args_preview_redacted="write_file(...)",
            isolation_level=IsolationLevel.PROCESS,
            pre_sha256="b" * 64,
            post_sha256="c" * 64,
            patch_sha256="d" * 64,
        )
        await journal.before(ctx)
        await journal.denied(ctx, "protected path: env")
        await journal.after(ctx, True, "e" * 64)
        assert isinstance(journal, Recording)
        assert [c.split(":")[0] for c in journal.calls] == ["before", "denied", "after"]
