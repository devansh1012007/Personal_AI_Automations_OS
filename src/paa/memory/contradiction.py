"""Contradiction detection and quarantine.

Implements RFC §4.2. The runtime is hardcoded to *refuse* automatic
resolution: when two facts conflict above threshold, both are degraded and
quarantined, and a human is asked for the tie-break. That is the right call —
a memory system that silently picks a winner between two confident,
contradictory beliefs will confidently act on the wrong one.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import structlog

from paa.storage.relational.base import RelationalBackend

__all__ = [
    "ConflictAssessment",
    "ContradictionDetector",
    "conflict_score",
    "harmonic_confidence",
]

log = structlog.get_logger(__name__)


def harmonic_confidence(c_existing: float, c_new: float) -> float:
    """Harmonic mean of two confidences: ``2·c₁·c₂/(c₁+c₂)``.

    Harmonic rather than arithmetic because it is dominated by the *smaller*
    value: a confident fact conflicting with a shaky one is not a crisis, and
    should not page a human. Only two *mutually* confident facts produce a high
    score.

    Returns 0.0 when both are 0 (the arithmetic is undefined there).
    """
    for name, value in (("c_existing", c_existing), ("c_new", c_new)):
        if not 0.0 <= value <= 1.0:
            raise ValueError(f"{name} must be in [0,1], got {value}")
    total = c_existing + c_new
    return 0.0 if total == 0.0 else (2.0 * c_existing * c_new) / total


def conflict_score(
    similarity: float,
    c_existing: float,
    c_new: float,
    *,
    value_divergence: float | None = None,
) -> float:
    """Contradiction metric ``P_conflict``. RFC §4.2.

    .. math::

        P_{conflict} = \\text{Sim}(\\vec{F}_{new}, \\vec{F}_{existing})
                       \\cdot \\frac{2 C_e C_n}{C_e + C_n}

    **A caveat on the RFC's formula.** Candidates are pre-filtered to share an
    identical ``entity_id`` and ``predicate``, so the two fact statements
    already overlap in most of their tokens. Their embedding similarity is
    therefore high and roughly constant — "X's colour is blue" and "X's colour
    is red" score around 0.9 against each other because only one token differs.
    The similarity term does almost no discriminating work; the formula
    effectively reduces to the harmonic mean of the confidences.

    That is *conservative*, so it is safe: it over-flags rather than
    under-flags, and over-flagging costs a human prompt while under-flagging
    costs a wrong belief acted upon. We therefore keep the RFC's formula as the
    default.

    ``value_divergence`` is an optional improvement (SPEC EXTENSION): the
    cosine *distance* between the two **object values alone**, ignoring the
    shared entity/predicate framing. Low value similarity means the values
    genuinely disagree; high value similarity means one refines the other
    ("blue" vs "light blue"), which is not a contradiction. When supplied it
    scales the score, which suppresses false positives on refinements while
    leaving genuine conflicts untouched.
    """
    if not 0.0 <= similarity <= 1.0:
        raise ValueError(f"similarity must be in [0,1], got {similarity}")

    score = similarity * harmonic_confidence(c_existing, c_new)

    if value_divergence is not None:
        if not 0.0 <= value_divergence <= 1.0:
            raise ValueError(f"value_divergence must be in [0,1], got {value_divergence}")
        score *= value_divergence
    return score


@dataclass(slots=True)
class ConflictAssessment:
    """Verdict on one candidate fact pair."""

    is_conflict: bool
    score: float
    incumbent: dict[str, Any]
    challenger: dict[str, Any]
    threshold: float

    @property
    def reason(self) -> str:
        verb = "exceeds" if self.is_conflict else "is below"
        return (
            f"conflict score {self.score:.3f} {verb} threshold {self.threshold:.2f} "
            f"for {self.incumbent.get('entity_id')}/{self.incumbent.get('predicate')}"
        )


class ContradictionDetector:
    """Detects and quarantines mutually contradictory facts."""

    def __init__(
        self,
        db: RelationalBackend,
        *,
        threshold: float = 0.75,
        degraded_confidence: float = 0.20,
        use_value_divergence: bool = True,
    ) -> None:
        self._db = db
        self._threshold = threshold
        self._degraded = degraded_confidence
        self._use_divergence = use_value_divergence

    async def find_incumbents(
        self,
        entity_id: str,
        predicate: str,
        value: str,
        *,
        conn: Any = None,
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Live facts sharing the key but disagreeing on the value.

        RFC §4.2's "inverted predicate filter": same ``entity_id`` and
        ``predicate``, different ``object_value``.

        ``conn`` enlists the read in a transaction the caller already owns
        (same posture as ``FactRepository.add_fact``). The creator's
        commit-time re-check needs it: a detection that runs on a separate
        connection is exactly the check-then-write race it exists to
        close, so the re-check must read the same snapshot the writes land
        in.

        Each incumbent carries its parsed ``provenance`` because the
        creator's pair threshold keys on *which extractor rule wrote each
        side* of the pair — and the sentence fact may be the incumbent
        rather than the challenger. Without it the threshold only ever saw
        the challenger's half.
        """
        sql = (
            "SELECT id, entity_id, predicate, object_value, initial_confidence, "
            "       memory_domain, last_queried_at, provenance "
            "FROM hot_serving_active_facts "
            "WHERE entity_id = ? AND predicate = ? AND object_value != ? "
            "  AND superseded_by IS NULL"
        )
        params = (entity_id, predicate, value)
        if conn is not None:
            async with conn.execute(sql, params) as cur:
                rows = list(await cur.fetchall())
        else:
            rows = await self._db.fetch_all(sql, params)

        # Conflict risk must reflect the belief's current strength, not its
        # immutable-at-write C0. Otherwise a fact that has sat unused beyond
        # its domain decay horizon can still trigger a high-confidence human
        # quarantine. Parse timestamps through the shared substrate helper:
        # SQLite returns TEXT while PostgreSQL returns datetime objects. The
        # provenance column goes through the file's own ``_loads`` (it parses
        # either substrate's shape) so the incumbent's provenance arrives as
        # the dict the creator's pair threshold reads — the same shape the
        # challenger's carries.
        from paa.memory.decay import effective_confidence
        from paa.storage.relational.database import from_iso, utc_now

        reference = now or utc_now()
        incumbents: list[dict[str, Any]] = []
        for row in rows:
            fact = dict(row)
            fact["provenance"] = _loads(fact.get("provenance"))
            last_queried_at = fact.get("last_queried_at")
            initial = float(fact.get("initial_confidence", 1.0))
            if last_queried_at is None:
                fact["confidence"] = initial
            else:
                fact["confidence"] = effective_confidence(
                    initial,
                    from_iso(last_queried_at),
                    str(fact.get("memory_domain", "semantic")),
                    now=reference,
                )
            incumbents.append(fact)
        return incumbents

    def assess(
        self,
        incumbent: dict[str, Any],
        challenger: dict[str, Any],
        similarity: float,
        *,
        value_divergence: float | None = None,
        threshold: float | None = None,
    ) -> ConflictAssessment:
        effective_threshold = self._threshold if threshold is None else float(threshold)
        if not 0.0 <= effective_threshold <= 1.0:
            raise ValueError("threshold must be between 0 and 1")
        score = conflict_score(
            similarity,
            float(incumbent.get("confidence", incumbent.get("initial_confidence", 1.0))),
            float(challenger.get("confidence", challenger.get("initial_confidence", 1.0))),
            value_divergence=value_divergence if self._use_divergence else None,
        )
        return ConflictAssessment(
            is_conflict=score >= effective_threshold,
            score=score,
            incumbent=incumbent,
            challenger=challenger,
            threshold=effective_threshold,
        )

    async def quarantine(
        self,
        assessment: ConflictAssessment,
        *,
        correlation_id: str | None = None,
    ) -> str:
        """Apply the RFC §4.2 conflict protocol.

        1. Block the automated hot-table update (the caller must not upsert).
        2. Degrade both records' confidence to the configured floor.
        3. Move the pair into ``hot_serving_unresolved_buffer``.
        4. The caller parks the task on ``AWAITING_HUMAN_ATTESTATION``.

        Steps 2 and 3 run in one transaction: a crash between them would leave
        facts degraded with no quarantine record explaining why, which looks
        like silent memory corruption.
        """
        from paa.storage.relational.database import to_iso, utc_now

        buffer_id = str(uuid.uuid4())
        incumbent_id = assessment.incumbent.get("id")

        async with self._db.transaction() as conn:
            await conn.execute(
                "INSERT INTO hot_serving_unresolved_buffer "
                "(id, entity_id, predicate, incumbent_fact, challenger_fact, conflict_score,"
                " correlation_id, detected_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    buffer_id,
                    str(assessment.incumbent.get("entity_id")),
                    str(assessment.incumbent.get("predicate")),
                    _dumps(assessment.incumbent),
                    _dumps(assessment.challenger),
                    assessment.score,
                    correlation_id,
                    to_iso(utc_now()),
                ),
            )
            if incumbent_id:
                await conn.execute(
                    "UPDATE hot_serving_active_facts SET initial_confidence = ? WHERE id = ?",
                    (self._degraded, incumbent_id),
                )

        log.warning(
            "memory.contradiction_quarantined",
            buffer_id=buffer_id,
            entity_id=assessment.incumbent.get("entity_id"),
            predicate=assessment.incumbent.get("predicate"),
            score=round(assessment.score, 4),
        )
        return buffer_id

    async def open_conflicts(self, *, limit: int = 100) -> list[dict[str, Any]]:
        """Conflicts awaiting a human tie-break, for the dashboard."""
        rows = await self._db.fetch_all(
            "SELECT * FROM hot_serving_unresolved_buffer WHERE resolved_at IS NULL "
            "ORDER BY detected_at ASC LIMIT ?",
            (limit,),
        )
        return [dict(r) for r in rows]

    async def resolve(
        self, buffer_id: str, resolution: str, *, restore_confidence: float = 0.9
    ) -> None:
        """Record a human's tie-break — and *materialise* it.

        ``resolution`` is one of ``incumbent`` / ``challenger`` / ``both`` /
        ``neither``, matching the schema CHECK constraint.

        Recording the decision without applying it would leave the arbitrated
        memory state unchanged: the incumbent sits degraded at 0.2, and for
        ``challenger`` the winning belief would not exist at all (the
        challenger is never written until a human resolves the pair — see
        :meth:`quarantine`). So every outcome writes memory in the same
        transaction that stamps the buffer row resolved:

        - ``incumbent``: restore the incumbent's confidence. Nothing else.
        - ``challenger``: write the challenger snapshot into the hot table
          (:meth:`_materialise_challenger`) and supersede the incumbent —
          pointed at its replacement, never deleted, so the provenance
          chain keeps the belief the human rejected (facts.py's hard rule:
          a fact is never overwritten).
        - ``both``: restore the incumbent *and* write the challenger — the
          human attested that both statements are true.
        - ``neither``: delete the incumbent. The challenger stays unwritten.

        Everything here runs in one transaction: a crash between the buffer
        stamp and the memory write would leave a resolved row behind an
        unapplied decision, which is the same silent-loss shape this module
        exists to refuse.
        """
        from paa.storage.relational.database import to_iso, utc_now

        valid = {"incumbent", "challenger", "both", "neither"}
        if resolution not in valid:
            raise ValueError(f"resolution must be one of {sorted(valid)}, got {resolution!r}")

        async with self._db.transaction() as conn:
            # The existence read runs *inside* the transaction and is guarded
            # on ``resolved_at IS NULL``. Reading outside the transaction was
            # a check-then-act race: two concurrent resolvers both saw the row
            # unresolved and both applied, the second silently overwriting the
            # first human's decision.
            async with conn.execute(
                "SELECT incumbent_fact, challenger_fact "
                "FROM hot_serving_unresolved_buffer WHERE id = ? AND resolved_at IS NULL",
                (buffer_id,),
            ) as cur:
                row = await cur.fetchone()
            if row is None:
                raise KeyError(f"no unresolved conflict with id {buffer_id}")

            incumbent = _loads(row["incumbent_fact"])
            challenger = _loads(row["challenger_fact"])

            stamp = await conn.execute(
                "UPDATE hot_serving_unresolved_buffer SET resolved_at = ?, resolution = ? "
                "WHERE id = ? AND resolved_at IS NULL",
                (to_iso(utc_now()), resolution, buffer_id),
            )
            if stamp.rowcount == 0:
                # The row was resolved between the guarded read and this
                # write (a concurrent resolver won): raise rather than
                # silently overwrite the first human's decision or no-op
                # the incumbent delete while still stamping the row.
                raise KeyError(f"no unresolved conflict with id {buffer_id}")
            if resolution in ("incumbent", "both") and incumbent.get("id"):
                # The buffer row was written before quarantine degraded the
                # fact, so the incumbent snapshot carries the pre-quarantine
                # confidence: restore *that* value rather than the blanket
                # default, which would ratchet any fact to 0.9 across
                # repeated quarantine/resolve cycles no matter what evidence
                # the human attested to.
                original = incumbent.get("initial_confidence")
                await conn.execute(
                    "UPDATE hot_serving_active_facts SET initial_confidence = ? WHERE id = ?",
                    (
                        float(original) if original is not None else restore_confidence,
                        incumbent["id"],
                    ),
                )
            elif resolution == "neither" and incumbent.get("id"):
                await conn.execute(
                    "DELETE FROM hot_serving_active_facts WHERE id = ?", (incumbent["id"],)
                )

            if resolution in ("challenger", "both"):
                challenger_id = await self._materialise_challenger(challenger, conn)
                if resolution == "challenger" and incumbent.get("id"):
                    # The incumbent lost: point it at the fact that replaced
                    # it so the evidence chain stays walkable. Deleting it
                    # would answer "why did you think that?" with nothing.
                    await conn.execute(
                        "UPDATE hot_serving_active_facts SET superseded_by = ? WHERE id = ?",
                        (challenger_id, incumbent["id"]),
                    )

        log.info("memory.contradiction_resolved", buffer_id=buffer_id, resolution=resolution)

    async def _materialise_challenger(self, challenger: dict[str, Any], conn: Any) -> str:
        """Write the quarantined challenger snapshot into the hot fact table.

        Inside the caller's transaction, via :class:`~paa.memory.facts.
        FactRepository.add_fact` so the write clears the same validation
        every other fact write clears. A snapshot missing its key fields is
        refused loudly: silently recording an unapplied decision is the
        defect this method exists to close.
        """
        from paa.memory.domains import MemoryDomain
        from paa.memory.facts import FactRepository

        entity_id = challenger.get("entity_id")
        predicate = challenger.get("predicate")
        object_value = challenger.get("object_value")
        if not entity_id or not predicate or object_value is None:
            raise ValueError(
                "challenger snapshot is missing entity_id/predicate/object_value; "
                "the human's resolution cannot be materialised"
            )
        return await FactRepository(self._db).add_fact(
            str(entity_id),
            str(predicate),
            str(object_value),
            challenger.get("memory_domain") or MemoryDomain.SEMANTIC.value,
            float(challenger.get("confidence", challenger.get("initial_confidence", 1.0))),
            float(challenger.get("importance", 0.5)),
            challenger.get("source_signal_id"),
            dict(challenger.get("provenance") or {}),
            conn=conn,
        )


def _dumps(value: Any) -> str:
    from paa.storage.relational.database import dumps

    return dumps(value)


def _loads(value: Any) -> dict[str, Any]:
    """Read a JSON column, whichever shape the substrate hands back.

    ``Any`` rather than ``str`` because this is a column reader, not a
    string parser: SQLite returns TEXT, and a JSONB column (if one ever
    carries this data on PostgreSQL) comes back already parsed.
    """

    from paa.storage.relational.database import loads

    return loads(value, {}) or {}
