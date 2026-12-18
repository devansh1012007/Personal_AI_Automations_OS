"""Connector manifests — the read-before-write vocabulary dispatch consumes.

The registry's four v0 rows are stubs; these tests pin their shape (ids,
scope marks, rate limits, mandate entries, broker requirement, the
gmail-draft send lock) and every refusal :func:`validate_manifest` can
produce, including the two structural lines of ADR-0062: a ``-read`` id
never carries a write scope, and no manifest reaches credential material
without the broker.
"""

from __future__ import annotations

import dataclasses

import pytest

from paa.connectors.manifest import (
    PUBLIC_SCOPES,
    REFUSAL_VOCABULARY,
    ConnectorManifest,
    ManifestError,
    ScopeAccess,
    ScopeGrant,
    all_manifests,
    calendar_read,
    drive_read,
    get_manifest,
    gmail_draft,
    gmail_read,
    register,
    registered_ids,
    validate_manifest,
)


def _reason(exc: ManifestError) -> str:
    reason = exc.details.get("reason")
    assert isinstance(reason, str)
    assert reason in REFUSAL_VOCABULARY
    return reason


def _row(**overrides: object) -> ConnectorManifest:
    """A valid baseline row (a public-scope reader that needs no broker)."""
    base = ConnectorManifest(
        id="rss-read",
        scopes=(ScopeGrant("public.rss", ScopeAccess.READ),),
        rate_limit_per_minute=60,
        mandate_entry="rss.read",
        requires_broker=False,
    )
    return dataclasses.replace(base, **overrides)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# The four v0 rows
# ---------------------------------------------------------------------------


class TestTheFourRows:
    def test_the_registry_carries_exactly_the_four_stubs(self) -> None:
        assert registered_ids() == ("calendar-read", "drive-read", "gmail-draft", "gmail-read")
        assert [manifest.id for manifest in all_manifests()] == sorted(registered_ids())

    @pytest.mark.parametrize(
        "manifest",
        [calendar_read, drive_read, gmail_read],
    )
    def test_the_read_rows_are_read_marked_and_brokered(
        self, manifest: ConnectorManifest
    ) -> None:
        assert manifest.id.endswith("-read")
        assert manifest.transport == "mcp"
        assert manifest.requires_broker is True
        assert manifest.scopes
        assert all(grant.access is ScopeAccess.READ for grant in manifest.scopes)
        assert manifest.rate_limit_per_minute > 0
        assert manifest.mandate_entry
        validate_manifest(manifest)  # the row in the registry survives its own gate

    def test_calendar_row_shape(self) -> None:
        assert calendar_read.scopes == (ScopeGrant("calendar.events", ScopeAccess.READ),)
        assert calendar_read.mandate_entry == "calendar.read"
        assert calendar_read.rate_limit_per_minute == 60

    def test_drive_row_shape(self) -> None:
        assert drive_read.scopes == (ScopeGrant("drive.files", ScopeAccess.READ),)
        assert drive_read.mandate_entry == "drive.read"

    def test_gmail_read_row_shape(self) -> None:
        assert gmail_read.scopes == (ScopeGrant("gmail.messages", ScopeAccess.READ),)
        assert gmail_read.mandate_entry == "gmail.read"

    def test_gmail_draft_row_is_read_before_write_and_send_refused(self) -> None:
        assert gmail_draft.id == "gmail-draft"
        assert [grant.name for grant in gmail_draft.scopes if grant.access is ScopeAccess.READ] == [
            "gmail.messages"
        ]
        assert [
            grant.name for grant in gmail_draft.scopes if grant.access is ScopeAccess.WRITE
        ] == ["gmail.drafts"]
        assert gmail_draft.mandate_entry == "gmail.draft"
        assert gmail_draft.send_refused is True
        assert gmail_draft.requires_broker is True
        validate_manifest(gmail_draft)

    def test_get_manifest_round_trips_and_refuses_unknown(self) -> None:
        assert get_manifest("gmail-draft") is gmail_draft
        with pytest.raises(ManifestError) as excinfo:
            get_manifest("calendar-send")
        assert _reason(excinfo.value) == "MANIFEST_UNKNOWN"


# ---------------------------------------------------------------------------
# validate_manifest refusals
# ---------------------------------------------------------------------------


class TestValidationRefusals:
    def test_a_write_scope_on_a_read_id_refuses(self) -> None:
        bad = dataclasses.replace(
            calendar_read,
            scopes=(ScopeGrant("calendar.events", ScopeAccess.WRITE),),
        )
        with pytest.raises(ManifestError) as excinfo:
            validate_manifest(bad)
        assert _reason(excinfo.value) == "WRITE_SCOPE_ON_READ_ID"
        assert excinfo.value.details["write_scopes"] == ["calendar.events"]

    def test_a_write_scope_never_travels_without_a_read(self) -> None:
        bad = _row(
            id="rss-draft",
            scopes=(ScopeGrant("rss.items", ScopeAccess.WRITE),),
            mandate_entry="rss.draft",
        )
        with pytest.raises(ManifestError) as excinfo:
            validate_manifest(bad)
        assert _reason(excinfo.value) == "WRITE_WITHOUT_READ"

    def test_non_public_scopes_require_the_broker(self) -> None:
        bad = _row(scopes=(ScopeGrant("calendar.events", ScopeAccess.READ),))
        with pytest.raises(ManifestError) as excinfo:
            validate_manifest(bad)
        assert _reason(excinfo.value) == "BROKER_REQUIRED"
        assert excinfo.value.details["non_public_scopes"] == ["calendar.events"]

    def test_public_scopes_may_decline_the_broker(self) -> None:
        assert validate_manifest(_row()) is None
        assert "public.rss" in PUBLIC_SCOPES

    def test_transport_is_mcp_only_in_v0(self) -> None:
        with pytest.raises(ManifestError) as excinfo:
            validate_manifest(_row(transport="http"))
        assert _reason(excinfo.value) == "TRANSPORT_UNKNOWN"

    def test_the_rate_limit_must_be_positive(self) -> None:
        with pytest.raises(ManifestError) as excinfo:
            validate_manifest(_row(rate_limit_per_minute=0))
        assert _reason(excinfo.value) == "RATE_LIMIT_INVALID"

    def test_the_id_is_a_lowercase_hyphen_bound_token(self) -> None:
        with pytest.raises(ManifestError) as excinfo:
            validate_manifest(_row(id="Calendar Read"))
        assert _reason(excinfo.value) == "MANIFEST_ID_INVALID"

    def test_the_mandate_entry_is_required(self) -> None:
        with pytest.raises(ManifestError) as excinfo:
            validate_manifest(_row(mandate_entry="   "))
        assert _reason(excinfo.value) == "MANDATE_ENTRY_REQUIRED"

    def test_scopes_may_not_be_empty(self) -> None:
        with pytest.raises(ManifestError) as excinfo:
            validate_manifest(_row(scopes=()))
        assert _reason(excinfo.value) == "SCOPE_EMPTY"

    def test_scope_names_are_dotted_lowercase_tokens(self) -> None:
        with pytest.raises(ManifestError) as excinfo:
            validate_manifest(_row(scopes=(ScopeGrant("NOT A SCOPE", ScopeAccess.READ),)))
        assert _reason(excinfo.value) == "SCOPE_NAME_INVALID"


# ---------------------------------------------------------------------------
# The gmail-draft send lock — invariant 4
# ---------------------------------------------------------------------------


class TestTheSendLock:
    def test_the_registered_vocabulary_can_never_produce_a_send(self) -> None:
        vocabulary: set[str] = set()
        for manifest in all_manifests():
            vocabulary.add(manifest.id)
            vocabulary.add(manifest.mandate_entry)
            vocabulary.update(grant.name for grant in manifest.scopes)
        assert vocabulary == {
            "calendar-read",
            "calendar.events",
            "calendar.read",
            "drive-read",
            "drive.files",
            "drive.read",
            "gmail-read",
            "gmail.messages",
            "gmail.read",
            "gmail-draft",
            "gmail.drafts",
            "gmail.draft",
        }
        assert not any("send" in token.casefold() for token in vocabulary)

    def test_a_send_scope_on_a_send_refused_row_is_refused(self) -> None:
        bad = dataclasses.replace(
            gmail_draft,
            scopes=(
                ScopeGrant("gmail.messages", ScopeAccess.READ),
                ScopeGrant("gmail.drafts", ScopeAccess.WRITE),
                ScopeGrant("gmail.send", ScopeAccess.WRITE),
            ),
        )
        with pytest.raises(ManifestError) as excinfo:
            validate_manifest(bad)
        assert _reason(excinfo.value) == "SEND_REFUSED_CONTRADICTION"
        assert excinfo.value.details["send_vocabulary"] == ["gmail.send"]

    def test_a_generic_message_write_is_a_send_by_another_name(self) -> None:
        # A send_refused row whose write scope is not draft-scoped could
        # send through the message API — the lock refuses it.
        bad = dataclasses.replace(
            gmail_draft,
            scopes=(
                ScopeGrant("gmail.messages", ScopeAccess.READ),
                ScopeGrant("gmail.messages", ScopeAccess.WRITE),
            ),
        )
        with pytest.raises(ManifestError) as excinfo:
            validate_manifest(bad)
        assert _reason(excinfo.value) == "SEND_REFUSED_CONTRADICTION"

    def test_a_send_mandate_on_a_send_refused_row_is_refused(self) -> None:
        bad = dataclasses.replace(gmail_draft, mandate_entry="gmail.send")
        with pytest.raises(ManifestError) as excinfo:
            validate_manifest(bad)
        assert _reason(excinfo.value) == "SEND_REFUSED_CONTRADICTION"

    def test_send_refused_rows_without_send_vocabulary_pass(self) -> None:
        assert validate_manifest(gmail_draft) is None


# ---------------------------------------------------------------------------
# The registry
# ---------------------------------------------------------------------------


class TestRegistry:
    def test_registration_validates_before_storing(self) -> None:
        bad = dataclasses.replace(
            calendar_read,
            id="calendar-write",
            scopes=(ScopeGrant("calendar.events", ScopeAccess.WRITE),),
            mandate_entry="calendar.write",
        )
        with pytest.raises(ManifestError) as excinfo:
            register(bad)
        assert _reason(excinfo.value) == "WRITE_WITHOUT_READ"
        assert "calendar-write" not in registered_ids()

    def test_duplicate_registration_refuses(self) -> None:
        with pytest.raises(ManifestError) as excinfo:
            register(calendar_read)
        assert _reason(excinfo.value) == "MANIFEST_DUPLICATE"
