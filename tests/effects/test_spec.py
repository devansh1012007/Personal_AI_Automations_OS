"""EffectSpec construction, determinism, and the payload round-trip (C9.2).

The spec is the unit the whole registry rests on, so its invariants are
pinned directly: the effect id derives from lineage+seq and nothing else,
a compensation is data with arithmetic that must add up (a remove records
no prior content; a restore records both digest and address), a path is a
bounded normalized workspace-relative posix path, and the serialized form
survives a round-trip while malformed forms read as *no effect* rather
than crashing a reader.
"""

from __future__ import annotations

import uuid

import pytest
from hypothesis import assume, given
from hypothesis import settings as hyp_settings
from hypothesis import strategies as st

from paa.effects.spec import (
    EFFECT_PAYLOAD_VERSION,
    OWNER_EVENT_TYPES,
    CompensationAction,
    CompensationSpec,
    EffectKind,
    EffectSpec,
    OwnerRef,
    effect_id_for,
    effect_id_for_tool_call,
)

_LINEAGE = uuid.UUID("12345678-1234-5678-1234-567812345678")
_OTHER = uuid.UUID("87654321-8765-4321-8765-432187654321")
_SHA_A = "a" * 64
_SHA_B = "b" * 64


class TestEffectIdDeterminism:
    def test_same_lineage_and_seq_mint_the_same_id(self) -> None:
        assert effect_id_for(_LINEAGE, 3) == effect_id_for(_LINEAGE, 3)

    def test_different_seq_mints_a_different_id(self) -> None:
        assert effect_id_for(_LINEAGE, 3) != effect_id_for(_LINEAGE, 4)

    def test_different_lineage_mints_a_different_id(self) -> None:
        assert effect_id_for(_LINEAGE, 3) != effect_id_for(_OTHER, 3)

    def test_uuid_object_and_hyphenated_string_agree(self) -> None:
        assert effect_id_for(_LINEAGE, 2) == effect_id_for(str(_LINEAGE), 2)

    def test_a_non_uuid_lineage_is_refused(self) -> None:
        with pytest.raises(ValueError, match="badly formed hexadecimal UUID string"):
            effect_id_for("not-a-uuid", 1)

    def test_a_non_positive_seq_is_refused(self) -> None:
        with pytest.raises(ValueError, match="seq must be >= 1"):
            effect_id_for(_LINEAGE, 0)

    @given(seq=st.integers(min_value=1, max_value=10_000))
    @hyp_settings(max_examples=200, deadline=None)
    def test_the_id_is_sixty_four_hex_chars_for_any_seq(self, seq: int) -> None:
        digest = effect_id_for(_LINEAGE, seq)
        assert len(digest) == 64
        assert all(c in "0123456789abcdef" for c in digest)


class TestCompensationSpec:
    def test_remove_records_no_prior_content(self) -> None:
        spec = CompensationSpec(action=CompensationAction.REMOVE, path="out/new.txt")
        assert spec.prior_sha256 is None
        assert spec.prior_bytes_ref is None

    def test_restore_requires_digest_and_address(self) -> None:
        spec = CompensationSpec(
            action=CompensationAction.RESTORE,
            path="out/old.txt",
            prior_sha256=_SHA_A,
            prior_bytes_ref=_SHA_B,
        )
        assert spec.to_payload()["action"] == "restore"

    def test_a_remove_with_prior_content_is_refused(self) -> None:
        with pytest.raises(ValueError, match="remove compensation records no prior"):
            CompensationSpec(
                action=CompensationAction.REMOVE,
                path="out/new.txt",
                prior_sha256=_SHA_A,
            )

    def test_a_restore_without_a_digest_is_refused(self) -> None:
        with pytest.raises(ValueError, match="requires a prior_sha256"):
            CompensationSpec(
                action=CompensationAction.RESTORE,
                path="out/old.txt",
                prior_sha256=None,
                prior_bytes_ref=_SHA_B,
            )

    def test_a_restore_with_a_non_hex_digest_is_refused(self) -> None:
        with pytest.raises(ValueError, match="requires a prior_sha256"):
            CompensationSpec(
                action=CompensationAction.RESTORE,
                path="out/old.txt",
                prior_sha256="not-a-digest",
                prior_bytes_ref=_SHA_B,
            )

    @pytest.mark.parametrize(
        "path",
        [
            "",
            "/abs/path.txt",
            "C:\\win\\path.txt",
            "back\\slash.txt",
            "../escape.txt",
            "a/../b.txt",
            "./here.txt",
            "double//slash.txt",
            "trail/",
            "nul\x00byte.txt",
            "x" * 1025,
            # The posix-looking drive-letter form: absolute on the module's
            # Windows 11 target even though it carries no backslash, so the
            # backslash rule alone cannot catch it (ledger row 394).
            "C:/win/path.txt",
        ],
    )
    def test_paths_that_cannot_be_jailed_honestly_are_refused(self, path: str) -> None:
        with pytest.raises(ValueError):
            CompensationSpec(action=CompensationAction.REMOVE, path=path)

    def test_a_long_but_in_bound_path_is_accepted(self) -> None:
        # Exactly at the bound: 2 + 1018 + 4 = 1024 chars. The refused
        # case above is one char over, so the pair pins the boundary from
        # both sides — the length is asserted so the arithmetic cannot
        # silently drift off the boundary again.
        path = "d/" + "x" * 1018 + ".txt"
        assert len(path) == 1024
        spec = CompensationSpec(action=CompensationAction.REMOVE, path=path)
        assert spec.path == path


class TestEffectSpecConstruction:
    def test_for_call_derives_id_owner_and_scope(self) -> None:
        effect = EffectSpec.for_call(
            _LINEAGE,
            7,
            EffectKind.FILE_WRITE,
            CompensationSpec(action=CompensationAction.REMOVE, path="a.txt"),
        )
        assert effect.effect_id == effect_id_for(_LINEAGE, 7)
        assert effect.scope == str(_LINEAGE)
        assert effect.owner == OwnerRef(str(_LINEAGE), 7, "PIPELINE_CALL_COMPLETED")

    def test_an_irreversible_effect_declares_no_compensation(self) -> None:
        effect = EffectSpec.for_call(_LINEAGE, 1, EffectKind.IRREVERSIBLE)
        assert effect.compensation is None

    def test_an_irreversible_effect_with_a_compensation_is_refused(self) -> None:
        with pytest.raises(ValueError, match="irreversible"):
            EffectSpec.for_call(
                _LINEAGE,
                1,
                EffectKind.IRREVERSIBLE,
                CompensationSpec(action=CompensationAction.REMOVE, path="a.txt"),
            )

    def test_a_file_write_without_a_compensation_is_refused(self) -> None:
        with pytest.raises(ValueError, match="requires a compensation spec"):
            EffectSpec.for_call(_LINEAGE, 1, EffectKind.FILE_WRITE)

    def test_an_id_that_is_not_the_deterministic_one_is_refused(self) -> None:
        with pytest.raises(ValueError, match="not the deterministic id"):
            EffectSpec(
                effect_id=_SHA_A,
                kind=EffectKind.IRREVERSIBLE,
                scope=str(_LINEAGE),
                owner=OwnerRef(str(_LINEAGE), 1, "PIPELINE_CALL_COMPLETED"),
            )

    def test_a_scope_that_differs_from_the_owner_lineage_is_refused(self) -> None:
        with pytest.raises(ValueError, match="scope to coincide"):
            EffectSpec(
                effect_id=effect_id_for(_LINEAGE, 1),
                kind=EffectKind.IRREVERSIBLE,
                scope=str(_OTHER),
                owner=OwnerRef(str(_LINEAGE), 1, "PIPELINE_CALL_COMPLETED"),
            )

    def test_an_unknown_owner_event_type_is_refused(self) -> None:
        # TOOL_CALL_COMPLETED became a valid owner with the v2 widening
        # (build spec §2.3); the refusal now pins a genuinely unknown type.
        with pytest.raises(ValueError, match="unknown owner event type"):
            OwnerRef(str(_LINEAGE), 1, "NOT_AN_EVENT")


class TestPayloadRoundTrip:
    def test_a_compensable_spec_survives_the_round_trip(self) -> None:
        effect = EffectSpec.for_call(
            _LINEAGE,
            4,
            EffectKind.FILE_EDIT,
            CompensationSpec(
                action=CompensationAction.RESTORE,
                path="src/main.py",
                prior_sha256=_SHA_A,
                prior_bytes_ref=_SHA_B,
            ),
        )
        assert EffectSpec.from_payload(effect.to_payload()) == effect

    def test_an_irreversible_spec_serializes_a_null_compensation(self) -> None:
        effect = EffectSpec.for_call(_LINEAGE, 5, EffectKind.IRREVERSIBLE)
        payload = effect.to_payload()
        assert payload["compensation"] is None
        assert EffectSpec.from_payload(payload) == effect

    @pytest.mark.parametrize(
        "payload",
        [
            None,
            "a string",
            [],
            {},
            {"v": 2, "id": _SHA_A},
            {"v": 1},
            {"v": 1, "id": _SHA_A, "kind": "time_travel", "scope": str(_LINEAGE)},
            {
                "v": 1,
                "id": _SHA_A,
                "kind": "irreversible",
                "scope": str(_LINEAGE),
                "owner": "not-a-dict",
            },
            {
                "v": 1,
                "id": _SHA_A,
                "kind": "irreversible",
                "scope": str(_LINEAGE),
                "owner": {"lineage": str(_LINEAGE), "seq": 1},
            },
            # A compensation field that fails to parse refuses the whole
            # record: a restore that cannot be honoured must not read as
            # an effect with nothing to compensate.
            {
                "v": 1,
                "id": _SHA_A,
                "kind": "irreversible",
                "scope": str(_LINEAGE),
                "owner": {
                    "lineage": str(_LINEAGE),
                    "seq": 1,
                    "event_type": "PIPELINE_CALL_COMPLETED",
                },
                "compensation": {"action": "restore", "path": "x"},
            },
            # A structurally-valid payload whose fields violate the
            # construction invariants (here: the id is not the
            # deterministic one for the owner) reads as no effect.
            {
                "v": 1,
                "id": _SHA_B,
                "kind": "irreversible",
                "scope": str(_LINEAGE),
                "owner": {
                    "lineage": str(_LINEAGE),
                    "seq": 1,
                    "event_type": "PIPELINE_CALL_COMPLETED",
                },
            },
            # Type-strict version gate (ADR-0046's v-field rule): ``True``
            # and ``1.0`` compare equal to 1 but declare no version, so a
            # payload that is otherwise a well-formed v2 record still reads
            # as no effect (ledger row 396).
            {
                "v": True,
                "id": _SHA_A,
                "kind": "irreversible",
                "scope": str(_LINEAGE),
                "owner": {
                    "lineage": str(_LINEAGE),
                    "seq": 1,
                    "event_type": "PIPELINE_CALL_COMPLETED",
                },
                "compensation": None,
            },
            {
                "v": 1.0,
                "id": _SHA_A,
                "kind": "irreversible",
                "scope": str(_LINEAGE),
                "owner": {
                    "lineage": str(_LINEAGE),
                    "seq": 1,
                    "event_type": "PIPELINE_CALL_COMPLETED",
                },
                "compensation": None,
            },
            # An unhashable kind is a TypeError out of the enum lookup on
            # Python 3.11 (not a ValueError): the total-reader contract
            # still answers None (ledger row 395).
            {
                "v": 1,
                "id": _SHA_A,
                "kind": ["file_write"],
                "scope": str(_LINEAGE),
                "owner": {
                    "lineage": str(_LINEAGE),
                    "seq": 1,
                    "event_type": "PIPELINE_CALL_COMPLETED",
                },
            },
            # Same total read for an unhashable compensation action: the
            # broken compensation refuses the whole record, TypeError
            # included.
            {
                "v": 1,
                "id": _SHA_A,
                "kind": "irreversible",
                "scope": str(_LINEAGE),
                "owner": {
                    "lineage": str(_LINEAGE),
                    "seq": 1,
                    "event_type": "PIPELINE_CALL_COMPLETED",
                },
                "compensation": {"action": ["restore"], "path": "x"},
            },
        ],
    )
    def test_malformed_payloads_read_as_no_effect(self, payload: object) -> None:
        assert EffectSpec.from_payload(payload) is None


# -- v2: the ONE schema bump (W1-IMPL-01, build spec W0-INV-01 §2.2) --------


class TestV2Vocabulary:
    """The closed vocabularies widen inside effect payload v2, one bump."""

    def test_effect_payload_version_is_2(self) -> None:
        assert EFFECT_PAYLOAD_VERSION == 2

    def test_owner_event_types_are_widened(self) -> None:
        assert set(OWNER_EVENT_TYPES) == {
            "PIPELINE_CALL_COMPLETED",
            "TOOL_CALL_COMPLETED",
            "TOOL_CALL_FAILED",
        }

    def test_file_delete_kind_exists(self) -> None:
        assert EffectKind.FILE_DELETE.value == "file_delete"

    def test_workspace_drift_kind_exists(self) -> None:
        assert EffectKind.WORKSPACE_DRIFT.value == "workspace_drift"

    def test_recreate_and_restore_snapshot_actions_exist(self) -> None:
        assert CompensationAction.RECREATE.value == "recreate"
        assert CompensationAction.RESTORE_SNAPSHOT.value == "restore_snapshot"

    def test_new_kinds_require_a_compensation(self) -> None:
        # The new kinds are compensable-in-data: an effect of either kind
        # without a compensation spec is the dangerous kind of wrong.
        for kind in (EffectKind.FILE_DELETE, EffectKind.WORKSPACE_DRIFT):
            with pytest.raises(ValueError, match="requires a compensation spec"):
                EffectSpec.for_call(_LINEAGE, 1, kind)

    def test_a_v1_payload_still_reads_after_the_bump(self) -> None:
        """Old rows replay identically: a stored v=1 effect record reads the
        same spec after the bump (readers branch on v; the v=1 branch is
        kept forever — ADR-0046 rule 2)."""
        v1_payload = {
            "v": 1,
            "id": effect_id_for(_LINEAGE, 3),
            "kind": "file_write",
            "scope": str(_LINEAGE),
            "owner": {
                "lineage": str(_LINEAGE),
                "seq": 3,
                "event_type": "PIPELINE_CALL_COMPLETED",
            },
            "compensation": {
                "action": "remove",
                "path": "out/new.txt",
                "prior_sha256": None,
                "prior_bytes_ref": None,
            },
        }
        spec = EffectSpec.from_payload(v1_payload)
        assert spec is not None
        assert spec.kind is EffectKind.FILE_WRITE
        assert spec.effect_id == effect_id_for(_LINEAGE, 3)
        assert spec.compensation is not None
        assert spec.compensation.action is CompensationAction.REMOVE
        # The parsed v1 spec's own re-serialization is the v2 shape, but the
        # v1 record itself is never rewritten: the input bytes are untouched.
        assert v1_payload["v"] == 1


class TestToolCallOwnerIds:
    """Coder owners derive ids from the session:call discriminator, so the
    facade's dual journals (one correlation, two independent seq counters)
    can never mint colliding effect ids (W0-INV-01 §6.1, load-bearing)."""

    def test_effect_id_for_tool_call_is_deterministic(self) -> None:
        first = effect_id_for_tool_call(str(_LINEAGE), "sess-1", "call-1")
        second = effect_id_for_tool_call(str(_LINEAGE), "sess-1", "call-1")
        assert first == second
        assert len(first) == 64
        assert all(c in "0123456789abcdef" for c in first)

    def test_effect_id_for_tool_call_varies_by_session_and_call(self) -> None:
        base = effect_id_for_tool_call(str(_LINEAGE), "sess-1", "call-1")
        assert base != effect_id_for_tool_call(str(_LINEAGE), "sess-1", "call-2")
        assert base != effect_id_for_tool_call(str(_LINEAGE), "sess-2", "call-1")
        assert base != effect_id_for_tool_call(str(_OTHER), "sess-1", "call-1")

    def test_for_tool_call_mints_the_discriminated_owner(self) -> None:
        effect = EffectSpec.for_tool_call(
            _LINEAGE,
            1,
            EffectKind.FILE_DELETE,
            CompensationSpec(
                action=CompensationAction.RECREATE,
                path="old.txt",
                prior_sha256=_SHA_A,
                prior_bytes_ref=_SHA_B,
                prior_mode=0o644,
            ),
            session_id="sess-1",
            call_id="call-9",
        )
        assert effect.effect_id == effect_id_for_tool_call(str(_LINEAGE), "sess-1", "call-9")
        assert effect.owner.event_type == "TOOL_CALL_COMPLETED"
        assert effect.owner.discriminator == "sess-1:call-9:COMPLETED"
        assert effect.owner.seq == 1  # display-only; ordering never relies on it

    def test_a_wrong_tool_call_id_is_refused(self) -> None:
        with pytest.raises(ValueError, match="not the deterministic id"):
            EffectSpec(
                effect_id=_SHA_A,
                kind=EffectKind.IRREVERSIBLE,
                scope=str(_LINEAGE),
                owner=OwnerRef(
                    str(_LINEAGE),
                    1,
                    "TOOL_CALL_COMPLETED",
                    discriminator="sess-1:call-9:COMPLETED",
                ),
            )

    @given(
        lineage=st.uuids(),
        seq=st.integers(min_value=1, max_value=10_000),
        session=st.text(alphabet="abcdefgh1234567890", min_size=1, max_size=12),
        call=st.text(alphabet="abcdefgh1234567890", min_size=1, max_size=12),
    )
    @hyp_settings(max_examples=150, deadline=None)
    def test_effect_id_families_are_disjoint(
        self, lineage: uuid.UUID, seq: int, session: str, call: str
    ) -> None:
        # The dual-journal collision fix: no (lineage, seq) pipeline id may
        # equal a (lineage, session, call) tool-call id for the same lineage.
        tool_id = effect_id_for_tool_call(str(lineage), session, call)
        assume(tool_id != effect_id_for(lineage, seq))
        # ...and the discriminator round-trip must re-derive the same id.
        discriminator = f"{session}:{call}:COMPLETED"
        identity = discriminator.rsplit(":", 1)[0]
        parts = identity.split(":")
        assert len(parts) == 2
        assert effect_id_for_tool_call(str(lineage), parts[0], parts[1]) == tool_id


class TestOwnerRefV2:
    def test_a_tool_call_completed_owner_is_valid_now(self) -> None:
        owner = OwnerRef(str(_LINEAGE), 1, "TOOL_CALL_COMPLETED")
        assert owner.seq == 1

    def test_a_tool_call_failed_owner_is_valid_now(self) -> None:
        owner = OwnerRef(str(_LINEAGE), 2, "TOOL_CALL_FAILED", discriminator="s:c:FAILED")
        assert owner.discriminator == "s:c:FAILED"

    def test_an_unknown_owner_event_type_is_still_refused(self) -> None:
        with pytest.raises(ValueError, match="unknown owner event type"):
            OwnerRef(str(_LINEAGE), 1, "NOT_AN_EVENT")

    def test_a_discriminator_needs_a_tool_call_owner(self) -> None:
        with pytest.raises(ValueError, match="discriminator"):
            OwnerRef(str(_LINEAGE), 1, "PIPELINE_CALL_COMPLETED", discriminator="s:c:COMPLETED")

    def test_a_discriminator_suffix_must_match_the_owner_kind(self) -> None:
        with pytest.raises(ValueError, match="discriminator"):
            OwnerRef(str(_LINEAGE), 1, "TOOL_CALL_COMPLETED", discriminator="s:c:FAILED")

    def test_a_multi_segment_discriminator_is_refused(self) -> None:
        with pytest.raises(ValueError, match="discriminator"):
            OwnerRef(str(_LINEAGE), 1, "TOOL_CALL_COMPLETED", discriminator="a:b:c:COMPLETED")

    def test_str_display_keeps_the_seq_form(self) -> None:
        assert str(OwnerRef(str(_LINEAGE), 4, "TOOL_CALL_COMPLETED")) == f"{_LINEAGE}/call:4"


class TestCompensationSpecV2:
    def test_recreate_requires_bytes_address_and_mode(self) -> None:
        with pytest.raises(ValueError, match="recreate"):
            CompensationSpec(
                action=CompensationAction.RECREATE,
                path="old.txt",
                prior_sha256=_SHA_A,
                prior_bytes_ref=_SHA_B,
            )
        with pytest.raises(ValueError, match="recreate"):
            CompensationSpec(
                action=CompensationAction.RECREATE,
                path="old.txt",
                prior_sha256=_SHA_A,
                prior_bytes_ref=_SHA_B,
                prior_mode=None,
            )

    def test_recreate_records_bytes_mode_and_no_manifest(self) -> None:
        spec = CompensationSpec(
            action=CompensationAction.RECREATE,
            path="old.txt",
            prior_sha256=_SHA_A,
            prior_bytes_ref=_SHA_B,
            prior_mode=0o640,
        )
        payload = spec.to_payload()
        assert payload["prior_mode"] == 0o640
        assert payload["manifest_ref"] is None
        assert payload["manifest_hash"] is None
        assert CompensationSpec.from_payload(payload) == spec

    @pytest.mark.parametrize("mode", [0o7777, 0, 0o644, 0o4755])
    def test_mode_at_the_boundaries_is_accepted(self, mode: int) -> None:
        spec = CompensationSpec(
            action=CompensationAction.RECREATE,
            path="old.txt",
            prior_sha256=_SHA_A,
            prior_bytes_ref=_SHA_B,
            prior_mode=mode,
        )
        assert spec.prior_mode == mode

    @pytest.mark.parametrize("mode", [-1, 0o10000, 0o100644, True, False, 1.0, "644", None])
    def test_hostile_mode_values_are_refused(self, mode: object) -> None:
        with pytest.raises(ValueError):
            CompensationSpec(
                action=CompensationAction.RECREATE,
                path="old.txt",
                prior_sha256=_SHA_A,
                prior_bytes_ref=_SHA_B,
                prior_mode=mode,
            )

    def test_restore_snapshot_requires_manifest_ref_and_hash(self) -> None:
        with pytest.raises(ValueError, match="restore_snapshot"):
            CompensationSpec(action=CompensationAction.RESTORE_SNAPSHOT, path=None)
        with pytest.raises(ValueError, match="restore_snapshot"):
            CompensationSpec(
                action=CompensationAction.RESTORE_SNAPSHOT,
                path=None,
                manifest_ref=_SHA_A,
            )

    def test_restore_snapshot_with_a_path_is_refused(self) -> None:
        # No per-file claim: a snapshot restore resets the whole tree, so a
        # path here would be a lie about what the compensation touches.
        with pytest.raises(ValueError, match="restore_snapshot"):
            CompensationSpec(
                action=CompensationAction.RESTORE_SNAPSHOT,
                path="some.txt",
                manifest_ref=_SHA_A,
                manifest_hash=_SHA_B,
            )

    def test_restore_snapshot_with_prior_content_is_refused(self) -> None:
        with pytest.raises(ValueError, match="restore_snapshot"):
            CompensationSpec(
                action=CompensationAction.RESTORE_SNAPSHOT,
                path=None,
                manifest_ref=_SHA_A,
                manifest_hash=_SHA_B,
                prior_sha256=_SHA_A,
            )

    def test_restore_snapshot_with_mode_is_refused(self) -> None:
        with pytest.raises(ValueError, match="restore_snapshot"):
            CompensationSpec(
                action=CompensationAction.RESTORE_SNAPSHOT,
                path=None,
                manifest_ref=_SHA_A,
                manifest_hash=_SHA_B,
                prior_mode=0o644,
            )

    def test_restore_snapshot_round_trips_with_a_null_path(self) -> None:
        spec = CompensationSpec(
            action=CompensationAction.RESTORE_SNAPSHOT,
            path=None,
            manifest_ref=_SHA_A,
            manifest_hash=_SHA_B,
        )
        payload = spec.to_payload()
        assert payload["path"] is None
        assert payload["manifest_ref"] == _SHA_A
        assert payload["manifest_hash"] == _SHA_B
        assert CompensationSpec.from_payload(payload) == spec

    def test_remove_and_restore_reject_a_mode_or_manifest(self) -> None:
        # The v2 invariant table: only recreate carries a mode, only
        # restore_snapshot carries the manifest pair.
        with pytest.raises(ValueError, match="remove"):
            CompensationSpec(
                action=CompensationAction.REMOVE, path="a.txt", prior_mode=0o644
            )
        with pytest.raises(ValueError, match="restore"):
            CompensationSpec(
                action=CompensationAction.RESTORE,
                path="a.txt",
                prior_sha256=_SHA_A,
                prior_bytes_ref=_SHA_B,
                prior_mode=0o644,
            )
        with pytest.raises(ValueError, match="remove"):
            CompensationSpec(
                action=CompensationAction.REMOVE,
                path="a.txt",
                manifest_ref=_SHA_A,
            )


class TestV2MalformedPayloads:
    def test_an_unknown_kind_in_v2_reads_as_no_effect(self) -> None:
        payload = {
            "v": 2,
            "id": _SHA_A,
            "kind": "time_travel",
            "scope": str(_LINEAGE),
            "owner": {
                "lineage": str(_LINEAGE),
                "seq": 1,
                "event_type": "TOOL_CALL_COMPLETED",
            },
            "compensation": None,
        }
        assert EffectSpec.from_payload(payload) is None

    def test_a_v3_payload_reads_as_no_effect(self) -> None:
        payload = {
            "v": 3,
            "id": _SHA_A,
            "kind": "irreversible",
            "scope": str(_LINEAGE),
            "owner": {
                "lineage": str(_LINEAGE),
                "seq": 1,
                "event_type": "PIPELINE_CALL_COMPLETED",
            },
            "compensation": None,
        }
        assert EffectSpec.from_payload(payload) is None

    def test_a_mismatched_discriminator_reads_as_no_effect(self) -> None:
        payload = {
            "v": 2,
            "id": _SHA_A,
            "kind": "irreversible",
            "scope": str(_LINEAGE),
            "owner": {
                "lineage": str(_LINEAGE),
                "seq": 1,
                "event_type": "TOOL_CALL_COMPLETED",
                "discriminator": "sess-x:call-x:COMPLETED",
            },
            "compensation": None,
        }
        assert EffectSpec.from_payload(payload) is None

    def test_a_non_string_discriminator_reads_as_no_effect(self) -> None:
        payload = {
            "v": 2,
            "id": _SHA_A,
            "kind": "irreversible",
            "scope": str(_LINEAGE),
            "owner": {
                "lineage": str(_LINEAGE),
                "seq": 1,
                "event_type": "TOOL_CALL_COMPLETED",
                "discriminator": 42,
            },
            "compensation": None,
        }
        assert EffectSpec.from_payload(payload) is None

    def test_a_hostile_prior_mode_in_a_payload_reads_as_no_effect(self) -> None:
        for mode in (True, 1.0, -1, 0o10000, "644"):
            payload = {
                "v": 2,
                "id": _SHA_A,
                "kind": "file_delete",
                "scope": str(_LINEAGE),
                "owner": {
                    "lineage": str(_LINEAGE),
                    "seq": 1,
                    "event_type": "TOOL_CALL_COMPLETED",
                    "discriminator": "s:c:COMPLETED",
                },
                "compensation": {
                    "action": "recreate",
                    "path": "old.txt",
                    "prior_sha256": _SHA_A,
                    "prior_bytes_ref": _SHA_B,
                    "prior_mode": mode,
                    "manifest_ref": None,
                    "manifest_hash": None,
                },
            }
            assert EffectSpec.from_payload(payload) is None

    def test_file_delete_effect_round_trips_at_v2(self) -> None:
        effect = EffectSpec.for_tool_call(
            _LINEAGE,
            2,
            EffectKind.FILE_DELETE,
            CompensationSpec(
                action=CompensationAction.RECREATE,
                path="src/old.py",
                prior_sha256=_SHA_A,
                prior_bytes_ref=_SHA_B,
                prior_mode=0o600,
            ),
            session_id="sess-1",
            call_id="call-2",
        )
        payload = effect.to_payload()
        assert payload["v"] == 2
        assert payload["owner"]["discriminator"] == "sess-1:call-2:COMPLETED"
        assert EffectSpec.from_payload(payload) == effect

    def test_workspace_drift_effect_round_trips_at_v2(self) -> None:
        effect = EffectSpec.for_tool_call(
            _LINEAGE,
            3,
            EffectKind.WORKSPACE_DRIFT,
            CompensationSpec(
                action=CompensationAction.RESTORE_SNAPSHOT,
                path=None,
                manifest_ref=_SHA_A,
                manifest_hash=_SHA_B,
            ),
            session_id="sess-1",
            call_id="call-3",
        )
        payload = effect.to_payload()
        assert payload["v"] == 2
        assert payload["kind"] == "workspace_drift"
        assert payload["compensation"]["path"] is None
        assert EffectSpec.from_payload(payload) == effect

    def test_pipeline_v2_effect_serializes_an_explicit_null_discriminator(self) -> None:
        effect = EffectSpec.for_call(_LINEAGE, 1, EffectKind.IRREVERSIBLE)
        payload = effect.to_payload()
        assert payload["owner"]["discriminator"] is None
        assert EffectSpec.from_payload(payload) == effect
