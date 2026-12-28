"""Issue #107 scale guards: the two per-turn reads stay bounded.

What is pinned here
-------------------
* **A send does not fold the lineage.** ``send()`` used to prove the session
  exists by folding the whole lineage (``resume_session`` → ``session_record``
  → ``read_correlation``) and discarding the result — a single send to an
  N-turn session read ~1+6N ledger rows to answer a one-row question, and the
  cumulative cost over a session's life was quadratic. The guard: with a
  long lineage standing, one more ``send()`` reads at most a couple of rows
  through the fold's own read.
* **The episodic read is bounded by the session filter, not the channel.**
  ``_read_episodic`` used to walk ``iter_by_channel(CHAT_CHANNEL,
  newest_first=True)`` with no limit and no session predicate, parsing every
  row of every session to find this session's k newest. The guard: sessions
  A (3 turns) and B (200 newer turns) interleaved in the channel, one
  episodic read of A touches at most k cold-lake rows regardless of B —
  own-session and fence-allowed cross-session reads alike.
* **Ties read byte-identically.** Same-``received_at`` rows order by the
  unique ``id`` tiebreak, so the ``LIMIT`` cut is reproducible and repeated
  reads return the same sequence.

The row counts are measured at the storage boundary (``fetch_all`` rows
returned, ``read_correlation`` rows returned), not inferred from which method
was called — the bound is the property the issue asks for, whichever layer
delivers it.

The ``slow``-marked growth guard (wall time over a 500-turn run) is the
runtime half of the issue's acceptance criteria; these are the fast,
deterministic halves of the same contract.
"""

from __future__ import annotations

import gc
import json
import statistics
import time
import uuid
from typing import Any

import pytest

from paa.chat.session import CHAT_CHANNEL, ChatSessionJournal
from paa.config import ChatSettings
from paa.pipelines.base import PipelineStatus

#: Long enough that a full fold reads > 1 000 rows (the issue's own bar for
#: the pre-fix behavior) and cheap enough to build with journal appends.
_LONG_SESSION_TURNS = 200

#: Unrelated-signal volume for the episodic guard: far more than any honest
#: read of 3 turns should ever touch.
_NOISE_ROWS = 200


async def _journal_turns(journal: ChatSessionJournal, count: int) -> None:
    """Grow a lineage cheaply — no model, no cold lake, just ledger rows.

    The fold's cost scales with lineage rows, and a ``turn_proposed`` plus a
    ``turn_completed`` per turn is the cheapest legal way to add two of them
    (a real ``send()`` adds six); building the session through the service
    would spend model calls to prove a storage property.
    """
    for index in range(count):
        turn = f"t-{index:04d}"
        await journal.turn_proposed(turn, f"message {index}")
        await journal.turn_completed(
            turn,
            reply=f"reply {index}",
            tokens_consumed=1,
            recalled_fact_ids=[],
            signal_ids=[],
            facts_written=[],
        )


class _ColdLakeRowCounter:
    """Wraps a ``Database`` and counts cold-lake rows its reads return."""

    def __init__(self, db: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        self.rows_read = 0
        original = db.fetch_all

        async def counting(sql: str, params: Any = ()) -> list[Any]:
            out = await original(sql, params)
            if "cold_lake_signals" in sql:
                self.rows_read += len(out)
            return out

        monkeypatch.setattr(db, "fetch_all", counting)


async def _record_turn(
    signals: Any, session_id: uuid.UUID, turn_id: str, text: str
) -> None:
    """File one chat signal the way the loop's writer files one."""
    await signals.record(
        CHAT_CHANNEL,
        {"session_id": str(session_id), "turn_id": turn_id, "role": "user", "text": text},
        external_id=f"{session_id}:{turn_id}:user",
    )


class TestSendDoesNotFoldFromGenesis:
    """One send, one existence question, one bounded read."""

    async def test_send_reads_a_bounded_number_of_ledger_rows(
        self, chat, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        h = chat()
        sid = await h.service.create_session()
        await _journal_turns(ChatSessionJournal(h.ledger, sid), _LONG_SESSION_TURNS)

        rows_read = 0
        original = h.ledger.read_correlation

        async def counting(correlation_id: Any, *, from_version: int = 0) -> list[Any]:
            nonlocal rows_read
            events = await original(correlation_id, from_version=from_version)
            rows_read += len(events)
            return events

        monkeypatch.setattr(h.ledger, "read_correlation", counting)

        result = await h.service.send(sid, "one more turn on a long session")

        assert result.status == PipelineStatus.COMPLETED.value
        # The pre-fix send folded 1 + 2*200 = 401 rows to decide the session
        # exists. The bound is generous (a couple of rows), not exact-zero,
        # so a future caller that legitimately needs one small read of the
        # lineage does not break the contract the issue asks for.
        assert rows_read <= 2, (
            f"send() read {rows_read} lineage rows for one turn "
            f"on a {_LONG_SESSION_TURNS}-turn session"
        )

    async def test_unknown_session_still_fails_loudly(self, chat) -> None:
        """The probe answers the same question the fold answered: existence."""
        from paa.chat.session import SessionNotFoundError

        h = chat()
        ghost = uuid.uuid4()
        with pytest.raises(SessionNotFoundError, match="no chat session lineage"):
            await h.service.send(ghost, "hello")


class TestEpisodicReadIsBounded:
    """The session filter happens in storage; the channel is not walked."""

    async def test_rows_read_do_not_grow_with_unrelated_traffic(
        self, chat, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        h = chat()
        sid_a = await h.service.create_session()
        sid_b = await h.service.create_session()
        # A's three turns are the oldest rows in the channel.
        for index in range(3):
            await _record_turn(h.signals, sid_a, f"a-{index}", f"a-turn-{index}")
        # B's traffic is newer and far larger — exactly the shape that made
        # the channel walk read all of B to find A's few turns.
        for index in range(_NOISE_ROWS):
            await _record_turn(h.signals, sid_b, f"b-{index}", f"b-turn-{index}")

        counter = _ColdLakeRowCounter(h.db, monkeypatch)
        turns = await h.facade_for(sid_a).episodic_turns(sid_a, k=6)

        assert [t["text"] for t in turns] == ["a-turn-0", "a-turn-1", "a-turn-2"]
        # Pre-fix: the channel walk read all 3 + 200 rows (and parsed each)
        # to serve A's three turns. Post-fix: the read is the answer.
        assert counter.rows_read <= 6, (
            f"episodic read touched {counter.rows_read} cold-lake rows with "
            f"{_NOISE_ROWS} unrelated signals in the channel"
        )

    async def test_flagged_cross_session_read_is_bounded(
        self, chat, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The fence-allowed read of B's turns is the same bounded query."""
        h = chat(settings=ChatSettings(cross_session_episodic=True))
        sid_a = await h.service.create_session()
        sid_b = await h.service.create_session()
        for index in range(3):
            await _record_turn(h.signals, sid_b, f"b-{index}", f"b-turn-{index}")
        for index in range(_NOISE_ROWS):
            await _record_turn(h.signals, sid_a, f"a-{index}", f"a-turn-{index}")

        counter = _ColdLakeRowCounter(h.db, monkeypatch)
        turns = await h.facade_for(sid_a).episodic_turns(sid_b, k=6)

        assert [t["text"] for t in turns] == ["b-turn-0", "b-turn-1", "b-turn-2"]
        assert counter.rows_read <= 6

    async def test_null_session_rows_never_match_a_session(self, chat) -> None:
        """Rows without a session identity are invisible to the filter."""
        h = chat()
        sid = await h.service.create_session()
        await _record_turn(h.signals, sid, "t-0", "mine")
        # No session in payload and no session-bearing external id: the row
        # is unattributable and must not surface for any session.
        await h.signals.record(CHAT_CHANNEL, {"role": "user", "text": "anonymous"})

        turns = await h.facade_for(sid).episodic_turns(sid, k=6)

        assert [t["text"] for t in turns] == ["mine"]

    async def test_malformed_payload_is_skipped_not_fatal(self, chat) -> None:
        """A hostile row inside the window is skipped; the read survives."""
        h = chat()
        sid = await h.service.create_session()
        await _record_turn(h.signals, sid, "t-0", "good")
        # Written behind the repository's back: raw text that is valid JSON
        # (the CHECK demands that) but not an object, attributed to the
        # session through the external id the way a foreign writer would.
        await h.db.execute(
            "INSERT INTO cold_lake_signals "
            "(id, received_at, channel, external_id, raw_payload, content_hash, "
            "sync_status, arrival_seq) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(uuid.uuid4()),
                "2026-01-01T00:00:00+00:00",
                CHAT_CHANNEL,
                f"{sid}:bad:role",
                '"just a string"',
                "0" * 64,
                "unprocessed",
                1,
            ),
        )

        turns = await h.facade_for(sid).episodic_turns(sid, k=6)

        assert [t["text"] for t in turns] == ["good"]


class TestDeterministicTies:
    """Same-instant rows cut reproducibly by the unique-id tiebreak."""

    async def test_same_received_at_reads_identically_twice(self, chat) -> None:
        h = chat()
        sid = await h.service.create_session()
        recorded = [
            await h.signals.record(
                CHAT_CHANNEL,
                {
                    "session_id": str(sid),
                    "turn_id": f"t-{index:02d}",
                    "role": "user",
                    "text": f"message {index}",
                },
                external_id=f"{sid}:t-{index:02d}:user",
            )
            for index in range(12)
        ]
        # Every row onto one instant: received_at stops discriminating and
        # the tiebreak is all the order there is.
        await h.db.execute(
            "UPDATE cold_lake_signals SET received_at = ? WHERE channel = ?",
            ("2026-01-01T00:00:00+00:00", CHAT_CHANNEL),
        )

        facade = h.facade_for(sid)
        first = await facade.episodic_turns(sid, k=6)
        second = await facade.episodic_turns(sid, k=6)

        assert first == second  # byte-identical, not merely same-length
        assert len(first) == 6
        # The six served are the six the total order picks: sorting the ids
        # in Python is an independent implementation of the ``id DESC``
        # tiebreak the SQL promises, so a reader that dropped the tiebreak
        # (or cut on ``received_at`` alone) would disagree with it.
        text_by_id = {s.signal.id: str(json.loads(s.signal.raw_payload)["text"]) for s in recorded}
        # The reader serves oldest-first, so the expected presentation is
        # the six highest ids ascending — the same six, the same order.
        expected_ids = sorted(text_by_id)[-6:]
        assert [t["text"] for t in first] == [text_by_id[i] for i in expected_ids]


@pytest.mark.slow
class TestPerTurnWallTimeStaysFlat:
    """The runtime half: per-turn cost does not grow with session size.

    The row-count guards above prove the mechanism — the reads stay
    bounded — and this is the same claim measured as time, the shape the
    issue itself asks for ("stable latency growth"): the last turns of a
    long session with heavy unrelated channel traffic take no more than
    twice the first turns'. Pre-fix, every turn re-folded the whole
    lineage and re-scanned the whole channel, so the tail turns grew with
    everything the session and the channel had accumulated.

    Wall clocks on a shared host are the demoted half of the claim, so the
    measurement is calibrated the way ``test_chat_startup.py`` calibrates
    its smoke: a *control* — the same ``send`` on a fresh, tiny session
    that never grows — is measured in both windows, and when the control
    itself drifts by more than the bound allows, the host is too loaded
    for a wall clock to mean anything and the test skips, leaving the
    row-count guards above as the load-independent contract. And each
    window opens with ``gc.collect()`` so the untimed middle's garbage is
    not billed to the late turns — the growth axis under test is the
    session's, not the allocator's.
    """

    #: Timed sends per window, and control sends per window. Ten samples
    #: under a median is enough to eat a scheduling hiccup or two.
    _TIMED = 10
    _CONTROL = 6
    #: The bound: the late window's median may be at most twice the early
    #: window's. Pre-fix the late turns re-folded a 120-turn lineage and
    #: re-scanned a channel holding 1 200 unrelated signals every turn, so
    #: the pre-fix ratio is an order of magnitude past this, not near it.
    _BOUND = 2

    async def test_late_turns_are_not_slower_than_early_ones(self, chat) -> None:
        turns = 120
        noise = 1200
        h = chat()
        sid = await h.service.create_session()
        noise_sid = await h.service.create_session()

        async def _timed_send(target: uuid.UUID, text: str) -> float:
            started = time.perf_counter()
            result = await h.service.send(target, text)
            if result.status != PipelineStatus.COMPLETED.value:
                pytest.fail(f"turn failed: {result.error}")
            return time.perf_counter() - started

        async def _control_window() -> float:
            """The same send on a fresh session — the drift-only baseline."""
            control_sid = await h.service.create_session()
            return statistics.median(
                [
                    await _timed_send(control_sid, f"control turn {i}")
                    for i in range(self._CONTROL)
                ]
            )

        gc.collect()
        control_early = await _control_window()
        early = [
            await _timed_send(sid, f"early turn {i} of a growing session")
            for i in range(self._TIMED)
        ]
        # Unrelated traffic lands *between* the early and late turns, so a
        # channel-walking reader pays for it and a session-filtered one
        # does not.
        for i in range(noise):
            await h.signals.record(
                CHAT_CHANNEL,
                {
                    "session_id": str(noise_sid),
                    "turn_id": f"n-{i}",
                    "role": "user",
                    "text": f"another session's noise {i}",
                },
                external_id=f"{noise_sid}:n-{i}:user",
            )
        # The untimed middle: the session itself grows to full size, which
        # is the axis the per-turn fold used to pay for.
        for i in range(self._TIMED, turns - self._TIMED):
            await h.service.send(sid, f"middle turn {i} of a growing session")
        gc.collect()
        late = [
            await _timed_send(sid, f"late turn {i} of a grown session")
            for i in range(turns - self._TIMED, turns)
        ]
        control_late = await _control_window()

        if control_late > self._BOUND * control_early:
            pytest.skip(
                f"the control itself drifted {control_early * 1000:.1f} ms -> "
                f"{control_late * 1000:.1f} ms (> {self._BOUND}x), so the host "
                "is too loaded for the wall-clock half to mean anything; the "
                "row-count guards above carry the contract"
            )

        # The last turns of a 120-turn session with 1 200 unrelated signals
        # in the channel: no slower than twice the first ten turns.
        assert statistics.median(late) <= self._BOUND * statistics.median(early)
