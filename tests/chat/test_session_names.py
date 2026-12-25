"""#62: session names — fold semantics, journal idempotency, and the cap.

A session has no table and no name column: the name is one more ledger row
(``CHAT_SESSION_NAMED``) on the session's own lineage, folded by
:func:`paa.chat.session.fold_session` like every other session field (ADR-0064,
the "ledger is the truth, no private session index" doctrine). What is pinned
here is that the event behaves like every other member of the chat vocabulary:

* **Fold semantics** — last usable name wins; a malformed naming row (an
  older schema, a torn write) must not un-name an already-named session;
  ``name_source`` rides the same row; an unnamed session folds to ``None``,
  never to a stored blank.
* **Journal idempotency** — the ADR-0008 key discriminates on the *bounded*
  name's digest (the recall precedent), so re-setting the same name dedupes
  while two different names are two distinct rows: the lineage keeps its
  naming history append-only, and "rename" is one more row, never a delete.
* **The bound** — a name is display metadata under this journal's own
  ``_MAX_NAME_CHARS`` cap, trimmed before it is capped, and the payload and
  the discriminator agree on the bounded value; an empty-after-trim name and
  an unknown source are refused before anything is written.
* **Classification** — a named chat lineage is still conversation to the
  recovery sweep, never resumable work: the member rides
  ``_CHAT_EVENT_TYPES`` (the blast-radius pin in ``test_chat_events.py``
  covers all four frozensets at once).
"""

from __future__ import annotations

import uuid

import pytest

from paa.chat.session import (
    _MAX_NAME_CHARS,
    ChatSessionJournal,
    fold_session,
    session_record,
    text_sha256,
)
from paa.core.types import EventType, new_correlation_id
from paa.ledger.events import LedgerEvent
from paa.ledger.store import LedgerStore


def _event(
    etype: EventType, cid: uuid.UUID, version: int, **payload: object
) -> LedgerEvent:
    """A sealed-looking chat event without touching the store."""
    base: dict[str, object] = {"v": 1, "session_id": str(cid)}
    base.update(payload)
    return LedgerEvent(
        correlation_id=cid, event_type=etype, state_version=version, payload=base
    )


def _started(cid: uuid.UUID) -> LedgerEvent:
    return _event(
        EventType.CHAT_SESSION_STARTED,
        cid,
        1,
        scope="personal",
        mandate_ref=None,
        model="echo",
        cross_session_episodic=False,
    )


# -- fold semantics ---------------------------------------------------------


class TestFoldNames:
    """The name is a folded field, last usable row wins, fold stays total."""

    def test_unnamed_session_folds_to_none(self) -> None:
        cid = new_correlation_id()
        record = fold_session([_started(cid)])
        assert record is not None
        assert record.name is None
        assert record.name_source is None

    def test_naming_row_names_the_session(self) -> None:
        cid = new_correlation_id()
        stream = [
            _started(cid),
            _event(
                EventType.CHAT_SESSION_NAMED, cid, 2, name="apollo", source="user"
            ),
        ]
        record = fold_session(stream)
        assert record is not None
        assert record.name == "apollo"
        assert record.name_source == "user"

    def test_last_name_wins_the_way_status_does(self) -> None:
        """The record is a view of the lineage: two renames, two rows, one
        current name — and the fold reads the last."""
        cid = new_correlation_id()
        stream = [
            _started(cid),
            _event(
                EventType.CHAT_SESSION_NAMED,
                cid,
                2,
                name="apollo planning",
                source="model",
            ),
            _event(
                EventType.CHAT_SESSION_NAMED, cid, 3, name="the launch", source="user"
            ),
        ]
        record = fold_session(stream)
        assert record is not None
        assert record.name == "the launch"
        assert record.name_source == "user"

    def test_malformed_naming_row_keeps_the_previous_name(self) -> None:
        """One torn row must not cost the well-formed rows beside it — the
        same defensive-reads rule the fold states for every other field."""
        cid = new_correlation_id()
        stream = [
            _started(cid),
            _event(
                EventType.CHAT_SESSION_NAMED, cid, 2, name="apollo", source="user"
            ),
            # A crash-written / older-schema row: name missing, source a list.
            _event(EventType.CHAT_SESSION_NAMED, cid, 3, source=["not-a-str"]),
            # An empty-string name is as absent as a missing one.
            _event(EventType.CHAT_SESSION_NAMED, cid, 4, name="", source="model"),
        ]
        record = fold_session(stream)
        assert record is not None
        assert record.name == "apollo"
        assert record.name_source == "user"

    def test_a_name_without_a_source_folds_the_name(self) -> None:
        """The provenance is provenance, not a precondition: a usable name
        lands, and an unusable source folds to ``None`` rather than
        un-naming the session."""
        cid = new_correlation_id()
        stream = [
            _started(cid),
            _event(EventType.CHAT_SESSION_NAMED, cid, 2, name="apollo"),
        ]
        record = fold_session(stream)
        assert record is not None
        assert record.name == "apollo"
        assert record.name_source is None

    def test_naming_rows_do_not_touch_the_counters(self) -> None:
        """A name is metadata: it must not read as activity the way a turn
        proposal does — the status/counter invariants are untouched."""
        cid = new_correlation_id()
        stream = [
            _started(cid),
            _event(
                EventType.CHAT_SESSION_NAMED, cid, 2, name="apollo", source="user"
            ),
        ]
        record = fold_session(stream)
        assert record is not None
        assert record.status == "active"
        assert record.turns_proposed == 0
        assert record.state_version == 2


# -- journal idempotency + the bound -----------------------------------------


class TestJournalNamed:
    """session_named: the ADR-0008 key, the cap, and the refusals."""

    async def test_redelivered_name_dedupes_in_the_store(
        self, ledger: LedgerStore
    ) -> None:
        cid = uuid.uuid4()
        journal = ChatSessionJournal(ledger, cid)
        first = await journal.session_named(name="apollo", source="user")
        again = await journal.session_named(name="apollo", source="user")
        assert again.event_id == first.event_id
        assert await ledger.count() == 1

    async def test_different_names_are_distinct_rows(
        self, ledger: LedgerStore
    ) -> None:
        """Rename is append-only: the lineage keeps every distinct name, and
        the fold's last-wins reads the newest one."""
        cid = uuid.uuid4()
        journal = ChatSessionJournal(ledger, cid)
        await journal.session_named(name="apollo", source="user")
        second = await journal.session_named(name="the launch", source="user")
        assert await ledger.count() == 2
        record = await session_record(ledger, cid)
        assert record is not None
        assert record.name == "the launch"
        assert second.payload["name"] == "the launch"

    async def test_discriminator_hashes_the_bounded_name(
        self, ledger: LedgerStore
    ) -> None:
        """Payload and discriminator agree on the bounded value (the
        ``signal_extracted`` rule): a re-set of the same bounded name dedupes
        even when the caller padded it differently."""
        cid = uuid.uuid4()
        journal = ChatSessionJournal(ledger, cid)
        first = await journal.session_named(name="  apollo  ", source="user")
        again = await journal.session_named(name="apollo", source="user")
        assert again.event_id == first.event_id
        assert first.payload["name"] == "apollo"
        assert first.discriminator == f"session-named:{text_sha256('apollo')[:12]}"

    async def test_long_name_is_capped_in_the_payload(
        self, ledger: LedgerStore
    ) -> None:
        cid = uuid.uuid4()
        journal = ChatSessionJournal(ledger, cid)
        event = await journal.session_named(name="x" * (_MAX_NAME_CHARS + 50),
                                             source="user")
        assert len(event.payload["name"]) == _MAX_NAME_CHARS
        record = await session_record(ledger, cid)
        assert record is not None
        assert record.name == "x" * _MAX_NAME_CHARS

    async def test_blank_and_whitespace_names_are_refused(
        self, ledger: LedgerStore
    ) -> None:
        """A refusal before any write: the row that would carry no name is
        worth no ledger space, and the caller must hear it."""
        cid = uuid.uuid4()
        journal = ChatSessionJournal(ledger, cid)
        for bad in ("", "   ", " \t "):
            with pytest.raises(ValueError, match="session name"):
                await journal.session_named(name=bad, source="user")
        assert await ledger.count() == 0

    async def test_unknown_source_is_refused(self, ledger: LedgerStore) -> None:
        cid = uuid.uuid4()
        journal = ChatSessionJournal(ledger, cid)
        with pytest.raises(ValueError, match="session name source"):
            await journal.session_named(name="apollo", source="third-party")
        assert await ledger.count() == 0
