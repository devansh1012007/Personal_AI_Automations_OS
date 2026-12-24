"""The Memory Creator — real-time ETL from the cold lake into hot serving.

RFC §2.1 agent 8. A raw signal lands in ``cold_lake_signals``; this agent turns
it into entities and facts, or refuses to and says why. Its budget line in the
RFC is the design constraint that matters most: *"shallow token classifiers on
the local CPU, zero VRAM"*. Extraction is therefore rule-based and
deterministic — no model call on the ingest path, so ingestion cannot stall
behind an inference queue, cannot hallucinate a fact, and produces the same
output for the same input on every replay. Replay determinism is not a nicety
here: the ledger is the source of truth, and a non-deterministic ETL would make
a replayed memory state differ from the original one with nothing to reconcile
against.

:class:`FactExtractor` is the seam where an LLM extractor can be substituted
later without touching this class. It is declared ``async`` purely for that
reason — the rule-based implementation never awaits, but a protocol that was
sync could not accommodate the thing it exists to accommodate.

Failure containment
-------------------
RFC §2.1 agent 8 requires that malformed input be contained rather than
partially absorbed. Two rules implement it:

1. **Stop on first suspicion.** A parse failure or a suspicious pattern aborts
   extraction for the whole signal. Nothing partial is written, the signal is
   marked ``malformed``, and the raw string is archived so the failure can be
   diagnosed from evidence rather than reconstructed from a log line.
2. **One transaction per signal.** Entity creation, every fact and the signal's
   status change commit together. A crash mid-signal therefore leaves the
   signal ``processing`` and zero facts — a state the next batch simply redoes
   (via :meth:`MemoryCreator.requeue_stranded`, the sweep that returns expired
   ``processing`` claims to ``unprocessed``) — instead of ``processed`` with
   half its facts, which nothing could detect.

On contradiction the creator writes **nothing**. Both records are quarantined by
:class:`~paa.memory.contradiction.ContradictionDetector` and the result asks the
caller to park the task on ``AWAITING_HUMAN_ATTESTATION``. Absorbing the
non-conflicting half of a contradictory signal would leave memory in a state no
human ever attested to.

Two throttle facts are worth stating once here rather than rediscovering
per call site. A drain-throttle breach appends one ``DRAIN_THROTTLED``
telemetry event per window when a ledger handle was supplied (the handle
is threaded from ``Runtime.build``; without one the breach stays log-only).
Idempotency on that event is *per-process*: the discriminator mixes a
process nonce (``_DRAIN_PROCESS_ID``) with the window and cap, so a
restarted process records its own breach rather than colliding with the
previous process's monotonic-relative window stamps. The cost is a bounded
number of duplicate telemetry events — one per process per window — never a
lost breach.
"""

from __future__ import annotations

import asyncio
import enum
import hashlib
import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, Protocol, runtime_checkable

import structlog

from paa.agents.reasoning import ModelLike
from paa.core.errors import PaaError
from paa.ledger.events import LedgerEvent, canonical_json
from paa.memory.domains import MemoryDomain
from paa.memory.facts import Entity, Fact, FactRepository, trigram_similarity
from paa.models.base import ModelUnavailableError, redact
from paa.storage.relational.base import RelationalBackend
from paa.storage.relational.errors import SerializationFailure

if TYPE_CHECKING:
    from paa.memory.contradiction import ContradictionDetector
    
__all__ = [
    "CandidateFact",
    "EmbeddingSink",
    "ExtractionDropCounts",
    "FactExtractor",
    "LLMFactExtractor",
    "MalformedSignalError",
    "MemoryCreator",
    "ProcessingOutcome",
    "ProcessingResult",
    "RuleBasedExtractor",
    "SignalEnvelope",
    "VectorEmbeddingSink",
]

log = structlog.get_logger(__name__)


# ---------------------------------------------------------------------------
# Containment limits
#
# Every one of these is a *containment* bound, not a performance tuning knob:
# breaching one means the payload is not the shape this ETL was built for, and
# the correct response is to stop rather than to truncate. Truncating would
# absorb the prefix of a hostile or corrupt payload and call it memory.
# ---------------------------------------------------------------------------

#: Nesting depth beyond which a payload is treated as an attack or a bug.
MAX_PAYLOAD_DEPTH = 6

#: Longest single object value accepted. A fact is an assertion, not a blob.
MAX_VALUE_CHARS = 8_192

#: Fan-out ceiling for one signal. A payload that yields hundreds of facts is
#: a document, and documents belong in the cold lake, not the fact table.
MAX_CANDIDATES = 200

#: C0 control characters, excluding tab/newline/carriage-return.
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

#: The world model's managed-block markers. Their appearance in ingested text is
#: an attempt to have the ETL write a marker into a belief-state document, which
#: would let a signal capture the region the curator is allowed to overwrite.
_MARKER_INJECTION = re.compile(r"<!--\s*paa:managed:", re.IGNORECASE)

_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

#: The CAS stub key ``SignalRepository.record`` leaves in ``raw_payload`` when a
#: payload is offloaded to the blob store (>64 KB): the row's ``raw_payload``
#: holds ``{"_cas_uri": ..., "_raw_bytes": N}`` and the real bytes live behind
#: ``blob_uri``. Mirrored locally (the storage layer names it ``_STUB_URI_KEY``
#: too) so the memory layer keeps importing only from ``storage.relational``;
#: see :func:`_reject_offloaded` for why the stub must never be extracted.
_STUB_URI_KEY = "_cas_uri"

#: How old a ``processing`` claim must be before the requeue sweep
#: (:meth:`MemoryCreator.requeue_stranded`) hands the signal back to the
#: queue. The claim transaction is atomic across creators, but the
#: processing after it is not: a live creator holds its claimed signals for
#: the duration of one batch, and the lease must outlive that window —
#: including an LLM extractor's retries — so the sweep never steals a signal
#: a live creator is still working on. Five minutes is orders of magnitude
#: above the worst legitimate in-flight time and still bounded for crash
#: recovery.
STRANDED_CLAIM_LEASE = timedelta(minutes=5)


class MalformedSignalError(PaaError):
    """A signal cannot be parsed, or looks hostile. Nothing is written."""

    def __init__(self, reason: str, *, signal_id: str | None = None, **details: Any) -> None:
        super().__init__(reason, signal_id=signal_id, **details)
        self.reason = reason
        self.signal_id = signal_id


class UnsupportedAssertionError(Exception):
    """A clear assertion form the current memory model cannot represent."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class _CommitConflict(Exception):
    """A conflict re-detected inside the commit transaction.

    The pre-commit detection (:meth:`MemoryCreator._detect_conflicts`) runs
    outside any write transaction, so two concurrent creators can both see
    "no incumbent" and both commit a contradictory pair — a TOCTOU race
    that ``BEGIN IMMEDIATE`` cannot help because the detection happens
    outside it. The commit therefore re-checks under its own write
    transaction (:meth:`MemoryCreator._commit`) and raises this before any
    fact of the racing signal is written; the transaction rolls back
    (zero facts, zero entities) and :meth:`MemoryCreator.process_signal`
    quarantines the pair exactly as the pre-commit path would have.
    """

    def __init__(self, assessment: Any) -> None:
        super().__init__(assessment.reason)
        self.assessment = assessment


# ---------------------------------------------------------------------------
# Wire types
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SignalEnvelope:
    """A ``cold_lake_signals`` row, parsed and ready to extract from."""

    id: str
    channel: str
    payload: Any
    raw: str
    external_id: str | None = None
    received_at: datetime | None = None
    blob_uri: str | None = None
    """Set when the payload was offloaded to the blob store (>64 KB CAS stub)."""
    persisted: bool = True
    """False when the signal is not (yet) a row — status updates are then no-ops."""


@dataclass(frozen=True, slots=True)
class CandidateFact:
    """One extracted assertion, before entity resolution.

    ``entity_name`` is a *name*, not an id: resolution is the creator's job, and
    an extractor that had to resolve ids could not be swapped for an LLM one
    without also handing it database access.
    """

    entity_name: str
    predicate: str
    object_value: str
    entity_class: str = "concept"
    domain: str = MemoryDomain.SEMANTIC.value
    confidence: float = 0.8
    importance: float = 0.5
    provenance: Mapping[str, Any] = field(default_factory=dict)


class ProcessingOutcome(str, enum.Enum):
    """What became of one signal."""

    PROCESSED = "processed"
    """Facts were written."""

    IGNORED = "ignored"
    """Parsed cleanly, but contained no assertion worth storing."""

    MALFORMED = "malformed"
    """Unparseable or suspicious. Zero facts written, raw payload archived."""

    QUARANTINED = "quarantined"
    """Contradicted an incumbent belief. Zero facts written; a human must decide."""

    ERROR = "error"
    """An unexpected failure. Isolated to this signal."""


@dataclass(slots=True)
class ExtractionDropCounts:
    """How many inputs an extraction silently discarded, by cause (C05).

    Deterministic and replay-stable: every field is a pure function of the
    signal payload -- no wall-clock, no randomness -- so a replayed signal
    reports the same counts as the original. ``total`` sums the fields;
    ``as_dict`` is the structlog/``summary()`` shape.

    Counting design (no double-counting): the extractor counts only drops
    that happen *before* a candidate exists (questions, hedges, pronouns,
    noise, no-match sentences, subjectless structured payloads, skipped
    malformed entries). ``non_storable`` is different in kind: it counts
    candidates the extractor *did* return that :meth:`MemoryCreator.
    process_signal` then discarded via ``_is_storable`` -- those never
    passed through the extractor's counters, so adding them cannot
    double-count. Empty text chunks between sentence splits and
    schema-reserved keys are *not* drops and are never counted.

    Attribution order for a sentence that is both a question and hedged:
    question first (``endswith("?")`` is its own branch), then hedge. One
    dropped line increments exactly one field.
    """

    questions: int = 0
    hedges: int = 0
    pronouns: int = 0
    noise: int = 0
    no_match: int = 0
    subjectless: int = 0
    malformed_skipped: int = 0
    non_storable: int = 0

    @property
    def total(self) -> int:
        """Inputs dropped for any counted reason."""
        return (
            self.questions
            + self.hedges
            + self.pronouns
            + self.noise
            + self.no_match
            + self.subjectless
            + self.malformed_skipped
            + self.non_storable
        )

    def as_dict(self) -> dict[str, int]:
        """The eight counters as a plain dict (log / summary shape)."""
        return {
            "questions": self.questions,
            "hedges": self.hedges,
            "pronouns": self.pronouns,
            "noise": self.noise,
            "no_match": self.no_match,
            "subjectless": self.subjectless,
            "malformed_skipped": self.malformed_skipped,
            "non_storable": self.non_storable,
        }


@dataclass(slots=True)
class ProcessingResult:
    """Outcome of one :meth:`MemoryCreator.process_signal` call.

    ``drop_counts`` is additive (C05): existing consumers reading the
    original fields see no change; new consumers can surface the drop
    counters instead of discovering silence after the fact.
    """

    signal_id: str
    outcome: ProcessingOutcome
    candidates: int = 0
    facts_written: list[str] = field(default_factory=list)
    entities_touched: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    error: str | None = None
    drop_counts: ExtractionDropCounts = field(default_factory=ExtractionDropCounts)

    @property
    def requires_human_attestation(self) -> bool:
        """Whether the caller must park the task on ``AWAITING_HUMAN_ATTESTATION``.

        RFC §4.2: the runtime never picks a winner between contradictory
        beliefs, so the task cannot proceed on memory it has not been given.
        """
        return self.outcome is ProcessingOutcome.QUARANTINED

    def summary(self) -> dict[str, Any]:
        return {
            "signal_id": self.signal_id,
            "outcome": self.outcome.value,
            "candidates": self.candidates,
            "facts_written": len(self.facts_written),
            "conflicts": len(self.conflicts),
            "error": self.error,
            "dropped": self.drop_counts.total,
            "drop_counts": self.drop_counts.as_dict(),
        }


@dataclass(slots=True)
class BatchReport:
    """Outcome of one :meth:`MemoryCreator.run_batch` pass.

    ``dropped`` / ``drop_counts`` are additive aggregates over the batch's
    per-signal counts (C05). They are deliberately *not* part of
    :meth:`summary`: ``BatchReportView(**report.summary())`` unpacks that
    dict in ``api/app.py`` and the CLI table reads its keys by name, so
    the summary shape stays exactly as existing consumers expect.
    """

    claimed: int = 0
    processed: int = 0
    ignored: int = 0
    malformed: int = 0
    quarantined: int = 0
    errors: int = 0
    facts_written: int = 0
    dropped: int = 0
    drop_counts: ExtractionDropCounts = field(default_factory=ExtractionDropCounts)
    results: list[ProcessingResult] = field(default_factory=list)

    def summary(self) -> dict[str, int]:
        return {
            "claimed": self.claimed,
            "processed": self.processed,
            "ignored": self.ignored,
            "malformed": self.malformed,
            "quarantined": self.quarantined,
            "errors": self.errors,
            "facts_written": self.facts_written,
        }


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------


@runtime_checkable
class FactExtractor(Protocol):
    """Turns a signal into candidate facts.

    Async so that an LLM-backed extractor is a drop-in replacement; the default
    implementation is pure CPU and never awaits.
    """

    async def extract(self, envelope: SignalEnvelope) -> list[CandidateFact]:
        """Candidates from one signal.

        Raises :class:`MalformedSignalError` to abort the signal entirely. That
        is the contract: an extractor must never return a partial result for a
        payload it distrusts, because the caller cannot tell a short answer from
        a truncated one.
        """
        ...


#: Keys whose value names the subject of every other key in the payload.
_ENTITY_KEYS = ("entity", "subject", "entity_name", "canonical_name", "name", "title")
_CLASS_KEYS = ("entity_class", "class", "kind", "entity_type")
_DOMAIN_KEYS = ("memory_domain", "domain")
_TEXT_KEYS = ("text", "body", "content", "message", "note", "summary", "description")
#: Sub-objects that describe the primary entity rather than a nested one, so
#: their keys are flattened without a prefix.
_ATTRIBUTE_KEYS = ("metadata", "meta", "attributes", "attrs", "properties", "fields")
_TRIPLE_KEYS = ("facts", "triples", "assertions")

#: Predicate lexicon for the shallow sentence classifier, longest first so that
#: "depends on" is not shredded into "depends" + a dangling "on".
_PREDICATES = (
    "is responsible for",
    "is blocked by",
    "is owned by",
    "is part of",
    "depends on",
    "reports to",
    "belongs to",
    "works with",
    "works for",
    "works at",
    "works on",
    "lives in",
    "based in",
    "consists of",
    "maintains",
    "replaces",
    "produces",
    "requires",
    "contains",
    "supports",
    "manages",
    "freezes",
    "blocks",
    "causes",
    "freeze",
    "owns",
    "uses",
    "has",
    "was",
    "were",
    "are",
    "is",
)
#: The lexicon as a regex alternation, built once so the sentence pattern
#: below reads as a pattern and the lexicon itself stays in one place.
_PREDICATE_ALTERNATION = "|".join(_PREDICATES)

#: Leading memory imperatives — how an operator *asks* for a fact to be kept.
#:
#: ``"remember that deploys freeze on Fridays"`` is the documented smoke
#: sentence (:mod:`paa.chat`'s whole pitch is "say it once, recall it forever"),
#: but the SVO matcher sees ``"remember that deploys"`` as the subject and the
#: fact lands about an entity nobody will ever query for. Stripping the
#: imperative recovers the sentence the operator actually asserted.
#:
#: Only the ``that``-connected forms are stripped. A bare ``"note ..."`` or
#: ``"remember ..."`` is left alone on purpose: ``"note contains the answer"``
#: is a sentence about a subject literally named "note", and stripping the
#: verb without its "that" would silently destroy it. The connector is what
#: marks the sentence as an imperative rather than an assertion.
_MEMORY_IMPERATIVE_RE = re.compile(
    r"^(?:please\s+)?(?:don'?t\s+forget\s+that|remember\s+that|note\s+that)\s+",
    re.IGNORECASE,
)

#: Explicit negative prose cannot be represented by the current positive-only
#: subject/predicate/object schema. Refuse it before either the rule-based or
#: optional LLM extractor can silently turn it into an empty candidate set.
#:
#: The two verb branches match a closed negated-verb lexicon, so a match is
#: already an assertion about a world entity. The ``copular`` branch has no
#: lexicon — ``<subject> is not <anything>`` accepts any complement — so it
#: alone also catches the hedged chat ("We are not sure it will last.") and
#: the non-first-person pronoun aside ("It is not working.") that the
#: extractor *refuses to store at all* (hedge drop / pronoun drop). Those
#: sentences are drops, not unsupported negations of storable facts, so
#: ``_unsupported_negation`` re-applies the extractor's guards before a
#: copular-branch match is accepted — see ``_copular_match_is_assertion``.
_NEGATED_VERBS = (
    "depend on", "depends on", "belong to", "belongs to", "report to", "reports to",
    "work with", "works with", "work for", "works for", "work at", "works at",
    "work on", "works on", "live in", "lives in", "own", "owns", "use", "uses",
    "have", "has", "require", "requires", "contain", "contains", "support",
    "supports", "manage", "manages", "block", "blocks", "cause", "causes",
    "produce", "produces", "maintain", "maintains", "freeze", "freezes",
)
_NEGATED_VERB_ALTERNATION = "|".join(
    re.escape(verb) for verb in sorted(_NEGATED_VERBS, key=len, reverse=True)
)
#: ``subject`` and ``copular`` are captured so the classifier can tell which
#: alternative matched and re-run the extractor's subject guards on it.
_NEGATED_ASSERTION_RE = re.compile(
    r"^(?P<subject>.{2,80}?)\s+(?:(?:does\s+not|do\s+not|did\s+not|doesn't|don't|didn't)"
    r"\s+(?:" + _NEGATED_VERB_ALTERNATION + r")\s+.{2,200}|"
    r"never\s+(?:" + _NEGATED_VERB_ALTERNATION + r")\s+.{2,200}|"
    r"(?P<copular>(?:is\s+not|are\s+not|was\s+not|were\s+not|isn't|aren't|wasn't|weren't)"
    r"\s+.{2,200}))$",
    re.IGNORECASE,
)

_SENTENCE_RE = re.compile(
    r"^(?P<subject>.{2,80}?)\s+"
    rf"(?P<predicate>{_PREDICATE_ALTERNATION})"
    r"\s+(?P<object>.{2,200})$",
    re.IGNORECASE,
)
_KEY_VALUE_RE = re.compile(r"^(?P<key>[A-Za-z][\w \-/]{1,40})\s*:\s*(?P<value>\S.*)$")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|[\r\n]+")

#: Subjects that refer to the conversation rather than to anything in the world.
_PRONOUN_SUBJECTS = frozenset(
    {
        "i", "we", "you", "he", "she", "it", "they", "them", "us", "me",
        "this", "that", "these", "those", "there", "here", "who", "what",
        "which", "everyone", "someone", "anyone", "nobody", "everything",
    }
)

#: First-person subjects resolve to the ``user`` entity (C05). Case-folded
#: at use, so "I", "We" and "WE" all map -- never assume lowercase input.
_FIRST_PERSON_SUBJECTS = frozenset({"i", "we"})

#: The canonical entity name + ranking importance for first-person facts.
#: The name is deliberately reserved to first-person facts: a literal
#: entity named "user" (a system account, a test fixture) shares this
#: exact row, because upsert_entity is idempotent on canonical_name. In
#: this single-user local-first design the operator *is* the user, so
#: the merge is intended, not a collision. Consequence, pinned by test:
#: importance merges max(), so a non-first-person writer storing > 0.3
#: for an entity named "user" raises the entity importance of every
#: first-person fact on that row; the fact-level importance stays 0.3.
#: Do not rename to "@self" (or any other name) without an operator
#: decision -- that would fork every existing "user" row.
_USER_ENTITY_NAME = "user"
_USER_IMPORTANCE = 0.3

#: Whole lines that are social protocol, not information.
_NOISE_LINE_RE = re.compile(
    r"^\W*(hi|hey|hello|yo|thanks|thank you|ta|ok|okay|k|sure|yep|yes|yeah|nope|no|"
    r"lol|haha|hmm|huh|got it|will do|sounds good|makes sense|cool|nice|great|awesome|"
    r"morning|afternoon|evening|good morning|good night|bye|cheers|brb|ttyl|np|fyi)\W*$",
    re.IGNORECASE,
)

#: Hedges that make a sentence an opinion rather than an assertion. RFC §4.2
#: scores contradictions on confidence, so admitting hedged text as a fact would
#: manufacture conflicts between two guesses and page a human about them.
_HEDGE_RE = re.compile(
    r"\b(maybe|perhaps|probably|possibly|might|could be|i think|i guess|i believe|"
    r"not sure|unsure|apparently|allegedly|seems|sounds like|rumou?r)\b",
    re.IGNORECASE,
)

_LEADING_ARTICLE_RE = re.compile(r"^(the|a|an|our|their|its|his|her)\s+", re.IGNORECASE)

#: Extraction confidence by rule, ordered by how much interpretation each does.
#: An explicit triple states its own structure. The sentence path uses a closed
#: predicate lexicon and rejects questions and hedges, so a direct assertion is
#: still meaningful evidence. Keep it below structured/key-value facts, but
#: above the contradiction threshold so two clearly divergent direct statements
#: reach human quarantine instead of silently coexisting.
_CONFIDENCE_TRIPLE = 0.95
_CONFIDENCE_STRUCTURED = 0.90
_CONFIDENCE_KEY_VALUE = 0.85
_CONFIDENCE_METADATA = 0.80
_CONFIDENCE_SENTENCE = 0.60


class RuleBasedExtractor:
    """The default, deterministic extractor. No model, no network, no VRAM.

    Four rules, in descending order of how much they assume:

    ``triples``
        ``{"facts": [{"subject": ..., "predicate": ..., "object": ...}]}`` — the
        payload states its own structure.
    ``structured``
        Scalar key/value pairs of a JSON object, subject taken from an entity
        key. Nested objects recurse with a dotted predicate; ``metadata``-like
        objects flatten without one, because they describe the same subject.
    ``key_value``
        ``key: value`` lines inside free text.
    ``sentence``
        ``<subject> <predicate> <object>`` against a closed predicate lexicon.

    Everything else is discarded as conversational noise.
    """

    def __init__(self, *, default_class: str = "concept") -> None:
        self._default_class = default_class
        # Per-call diagnostics, reset at the head of every extract(),
        # stored in a per-instance ContextVar so each asyncio task sees
        # (and resets) only its own counters (R-W3-004).
        # INVARIANT: counters are per-task locals, never shared mutable
        # state. Two concurrent drains on one shared instance previously
        # interleaved between the LLM await and the snapshot; now each
        # task's reset/snapshot pair is invisible to the other, so drops
        # can never attach to the wrong signal. The var is per instance
        # (two extractors never share one), and every extract() sets a
        # fresh object at its head before any increment, so a task copied
        # from the construction context never mutates a shared object.
        # Scope: asyncio tasks (contextvars copy per task at creation).
        self._drops_var: ContextVar[ExtractionDropCounts | None] = ContextVar(
            "paa_rule_extractor_drops", default=None
        )
        self._drops = ExtractionDropCounts()

    @property
    def _drops(self) -> ExtractionDropCounts:
        counts = self._drops_var.get()
        if counts is None:
            # A task that never ran extract() (e.g. drop_counts read
            # before any signal): materialise this task's own counters.
            counts = ExtractionDropCounts()
            self._drops_var.set(counts)
        return counts

    @_drops.setter
    def _drops(self, counts: ExtractionDropCounts) -> None:
        self._drops_var.set(counts)

    @property
    def drop_counts(self) -> ExtractionDropCounts:
        """A copy of the drop counters for the most recent :meth:`extract`.

        Copied (not shared) so a later signal cannot mutate the counts an
        earlier result already surfaced.
        """
        return replace(self._drops)

    async def extract(self, envelope: SignalEnvelope) -> list[CandidateFact]:
        self._drops = ExtractionDropCounts()
        _reject_suspicious(envelope.raw, signal_id=envelope.id)
        _unparseable_guard(envelope.payload, envelope.id)
        payload = envelope.payload

        if isinstance(payload, str):
            candidates = self._from_text(payload, None, self._default_class, envelope)
        elif isinstance(payload, Mapping):
            candidates = self._from_mapping(payload, envelope)
        elif isinstance(payload, list):
            candidates = []
            for item in payload:
                if isinstance(item, Mapping):
                    candidates.extend(self._from_mapping(item, envelope))
                elif isinstance(item, str):
                    candidates.extend(self._from_text(item, None, self._default_class, envelope))
        else:
            # A bare number, bool or null carries no assertion and no subject.
            # There is nothing to extract and nothing to diagnose — that is a
            # malformed signal, not an empty one.
            raise MalformedSignalError(
                f"payload is a bare {type(payload).__name__}, which asserts nothing",
                signal_id=envelope.id,
            )

        if len(candidates) > MAX_CANDIDATES:
            raise MalformedSignalError(
                "payload fans out past the candidate ceiling",
                signal_id=envelope.id,
                candidates=len(candidates),
                ceiling=MAX_CANDIDATES,
            )
        return candidates

    # -- mapping paths -----------------------------------------------------

    def _from_mapping(self, payload: Mapping[str, Any], env: SignalEnvelope) -> list[CandidateFact]:
        subject = _first_string(payload, _ENTITY_KEYS)
        entity_class = _first_string(payload, _CLASS_KEYS) or self._default_class
        domain = self._domain_of(payload, env)

        out: list[CandidateFact] = []
        for key in _TRIPLE_KEYS:
            out.extend(self._from_triples(payload.get(key), entity_class, domain, env))

        out.extend(
            self._walk(payload, subject, entity_class, domain, env, prefix="", depth=0)
        )
        return out

    def _from_triples(
        self, raw: Any, entity_class: str, domain: str, env: SignalEnvelope
    ) -> list[CandidateFact]:
        if not isinstance(raw, list):
            return []
        out: list[CandidateFact] = []
        for item in raw:
            if not isinstance(item, Mapping):
                raise MalformedSignalError(
                    "triple list contains a non-object entry", signal_id=env.id
                )
            subject = _first_string(item, ("subject", "entity", "s", "from"))
            predicate = _first_string(item, ("predicate", "p", "relation", "rel"))
            obj = item.get("object", item.get("o", item.get("value")))
            if not subject or not predicate or obj is None:
                raise MalformedSignalError(
                    "triple is missing subject, predicate or object", signal_id=env.id
                )
            value = _scalar_to_text(obj, signal_id=env.id)
            if value is None:
                # An empty object value asserts nothing; the entry is
                # skipped (missing subject/predicate above is malformed).
                self._drops.malformed_skipped += 1
                continue
            entity_name, importance = _first_person_parts(_strip_article(subject))
            out.append(
                CandidateFact(
                    entity_name=entity_name,
                    predicate=_normalise_predicate(predicate),
                    object_value=value,
                    entity_class=_first_string(item, _CLASS_KEYS) or entity_class,
                    domain=domain,
                    confidence=_as_confidence(item.get("confidence"), _CONFIDENCE_TRIPLE),
                    importance=importance,
                    provenance=_provenance(env, "triple"),
                )
            )
        return out

    def _walk(
        self,
        payload: Mapping[str, Any],
        subject: str | None,
        entity_class: str,
        domain: str,
        env: SignalEnvelope,
        *,
        prefix: str,
        depth: int,
    ) -> list[CandidateFact]:
        if depth > MAX_PAYLOAD_DEPTH:
            raise MalformedSignalError(
                "payload nests deeper than the containment ceiling",
                signal_id=env.id,
                depth=depth,
                ceiling=MAX_PAYLOAD_DEPTH,
            )

        out: list[CandidateFact] = []
        for key, value in payload.items():
            name = str(key)
            if not prefix and name.lower() in _RESERVED_KEYS:
                continue

            if name.lower() in _TEXT_KEYS and isinstance(value, str):
                out.extend(self._from_text(value, subject, entity_class, env, domain=domain))
                continue

            if isinstance(value, Mapping):
                nested_prefix = "" if name.lower() in _ATTRIBUTE_KEYS else f"{prefix}{name}."
                out.extend(
                    self._walk(
                        value, subject, entity_class, domain, env,
                        prefix=nested_prefix, depth=depth + 1,
                    )
                )
                continue

            if subject is None:
                # A predicate with no subject is not a fact. Inventing a
                # synthetic entity per orphaned payload would fill the entity
                # index with rows nothing can ever resolve against.
                self._drops.subjectless += 1
                continue

            confidence = (
                _CONFIDENCE_METADATA if depth > 0 or prefix else _CONFIDENCE_STRUCTURED
            )
            for item in _iter_scalars(value, signal_id=env.id):
                text = _scalar_to_text(item, signal_id=env.id)
                if text is None or _is_noise(text):
                    self._drops.noise += 1
                    continue
                entity_name, importance = _first_person_parts(subject)
                out.append(
                    CandidateFact(
                        entity_name=entity_name,
                        predicate=_normalise_predicate(f"{prefix}{name}"),
                        object_value=text,
                        entity_class=entity_class,
                        domain=domain,
                        confidence=confidence,
                        importance=importance,
                        provenance=_provenance(env, "structured"),
                    )
                )
        return out

    # -- text paths --------------------------------------------------------

    def _from_text(
        self,
        text: str,
        subject: str | None,
        entity_class: str,
        env: SignalEnvelope,
        *,
        domain: str | None = None,
    ) -> list[CandidateFact]:
        resolved_domain = domain or MemoryDomain.SEMANTIC.value
        out: list[CandidateFact] = []

        for chunk in _SENTENCE_SPLIT.split(text):
            line = chunk.strip()
            if not line:
                # Splitting "a\n\nb" yields an empty chunk; that is not a
                # drop and is never counted.
                continue
            if _is_noise(line):
                self._drops.noise += 1
                continue

            if (
                (kv := _KEY_VALUE_RE.match(line))
                and not _looks_like_url(line)
                and not _mid_line_url(kv)
            ):
                value = kv.group("value").strip().rstrip(".")
                if subject is None:
                    # "key: value" with no entity to attach it to.
                    self._drops.subjectless += 1
                elif not value or _is_noise(value):
                    self._drops.noise += 1
                else:
                    entity_name, importance = _first_person_parts(subject)
                    out.append(
                        CandidateFact(
                            entity_name=entity_name,
                            predicate=_normalise_predicate(kv.group("key")),
                            object_value=value,
                            entity_class=entity_class,
                            domain=resolved_domain,
                            confidence=_CONFIDENCE_KEY_VALUE,
                            importance=importance,
                            provenance=_provenance(env, "key_value"),
                        )
                    )
                continue

            candidate = self._from_sentence(line, entity_class, resolved_domain, env)
            if candidate is not None:
                out.append(candidate)
        return out

    def _from_sentence(
        self, line: str, entity_class: str, domain: str, env: SignalEnvelope
    ) -> CandidateFact | None:
        """One ``<subject> <predicate> <object>`` match, or nothing.

        Questions and hedges are rejected before matching: "is the pipeline
        green?" would otherwise parse as a perfectly well-formed assertion that
        the pipeline *is* "green?".

        A leading memory imperative ("remember that …") is stripped before
        matching — see ``_MEMORY_IMPERATIVE_RE`` for why the ``that``-connected
        forms are the only ones stripped.
        """
        line = _MEMORY_IMPERATIVE_RE.sub("", line, count=1)
        if line.endswith("?"):
            self._drops.questions += 1
            return None
        if _HEDGE_RE.search(line):
            self._drops.hedges += 1
            return None

        match = _SENTENCE_RE.match(line.rstrip(".!"))
        if match is None:
            self._drops.no_match += 1
            return None

        subject = _strip_article(match.group("subject"))
        if not subject:
            self._drops.subjectless += 1
            return None

        # First-person subjects map to ``user`` (not a drop, so no pronoun
        # count); every other pronoun subject is still dropped. The
        # first-person check must run first: _PRONOUN_SUBJECTS contains
        # "i"/"we" exactly.
        mapped = _first_person_mapping(subject)
        if mapped is not None:
            entity_name, importance = mapped
        elif subject.lower() in _PRONOUN_SUBJECTS:
            self._drops.pronouns += 1
            return None
        else:
            entity_name, importance = subject, 0.5

        obj = _strip_article(match.group("object"))
        if not obj or _is_noise(obj):
            self._drops.noise += 1
            return None

        return CandidateFact(
            entity_name=entity_name,
            predicate=_normalise_predicate(match.group("predicate")),
            object_value=obj,
            entity_class=entity_class,
            domain=domain,
            confidence=_CONFIDENCE_SENTENCE,
            importance=importance,
            provenance=_provenance(env, "sentence"),
        )

    def _domain_of(self, payload: Mapping[str, Any], env: SignalEnvelope) -> str:
        """The payload's declared memory domain, validated.

        An unrecognised domain is malformed rather than coerced to a default.
        The decay sweep refuses to touch facts whose domain it cannot resolve,
        so a typo here would create rows that never decay and never get evicted
        — memory that grows without any error ever being raised.
        """
        declared = _first_string(payload, _DOMAIN_KEYS)
        if declared is None:
            return MemoryDomain.SEMANTIC.value
        try:
            return MemoryDomain(declared.strip().lower()).value
        except ValueError as exc:
            raise MalformedSignalError(
                f"payload declares unknown memory domain {declared!r}", signal_id=env.id
            ) from exc


#: JSON schema the model must return: a single ``facts`` array of
#: ``{"subject", "predicate", "object"}`` triples, nothing else.
_FACT_TRIPLE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["facts"],
    "additionalProperties": False,
    "properties": {
        "facts": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["subject", "predicate", "object"],
                "additionalProperties": False,
                "properties": {
                    "subject": {"type": "string"},
                    "predicate": {"type": "string"},
                    "object": {"type": "string"},
                },
            },
        },
    },
}

#: Confidence for LLM-extracted triples. Below every rule-based confidence
#: (_CONFIDENCE_TRIPLE = 0.95 is the highest): a model guess is less reliable
#: than a payload that states its own structure, and the contradiction scorer
#: ranks on confidence, so a shaky extraction must lose to an attested one.
_LLM_CONFIDENCE = 0.70


class LLMFactExtractor:
    """Model-backed :class:`FactExtractor`.

    Sends the signal's raw payload to ``model.complete_structured`` with the
    structured-output schema above, then validates each triple with the same
    containment bounds the rule-based extractor enforces. The rule-based
    default is never touched: this class is used only when
    ``settings.memory.extraction_model`` is non-empty, and
    :func:`paa.runtime._build_memory_creator` degrades to rule-based
    extraction when the class or the model is unavailable.
    """

    def __init__(
        self,
        *,
        model: ModelLike,
        max_retries: int = 0,
        timeout: float | None = None,
        retry_backoff_base: float = 0.5,
        retry_backoff_cap: float = 5.0,
    ) -> None:
        self._model = model
        self._max_retries = max(0, int(max_retries))
        self._timeout = timeout
        self._retry_backoff_base = max(0.0, retry_backoff_base)
        self._retry_backoff_cap = max(0.0, retry_backoff_cap)
        # Same per-task diagnostics contract as RuleBasedExtractor
        # (R-W3-004): counters live in a per-instance ContextVar, so a
        # model await inside extract() cannot let a concurrent drain
        # steal or reset this call's counts.
        self._drops_var: ContextVar[ExtractionDropCounts | None] = ContextVar(
            "paa_llm_extractor_drops", default=None
        )
        self._drops = ExtractionDropCounts()

    @property
    def _drops(self) -> ExtractionDropCounts:
        counts = self._drops_var.get()
        if counts is None:
            counts = ExtractionDropCounts()
            self._drops_var.set(counts)
        return counts

    @_drops.setter
    def _drops(self, counts: ExtractionDropCounts) -> None:
        self._drops_var.set(counts)

    @property
    def drop_counts(self) -> ExtractionDropCounts:
        """A copy of the skipped-entry counters for the last :meth:`extract`."""
        return replace(self._drops)

    async def extract(self, envelope: SignalEnvelope) -> list[CandidateFact]:
        """Triples the model asserts for this signal, or an empty list.

        The raw payload is containment-checked *before* the model is consulted
        (C0 controls including NUL, ANSI escapes, managed-block markers), so a
        hostile signal never reaches inference. A failed model call raises
        :class:`MalformedSignalError` and the signal is quarantined with zero
        facts written; a clean response with no facts yields an empty list and
        the signal is ignored, not errored.
        """
        self._drops = ExtractionDropCounts()
        _reject_suspicious(envelope.raw, signal_id=envelope.id)

        prompt = (
            "Extract subject-predicate-object facts from the signal below.\n"
            "Return exactly one JSON object whose ``facts`` key holds an array "
            "of triples with keys ``subject``, ``predicate`` and ``object``. "
            "Assert only what the text states; never invent facts. With no "
            "facts, return ``{\"facts\": []}``.\n\n"
            "Signal:\n"
            f"{envelope.raw}"
        )
        try:
            response = await self._complete_structured_with_retry(prompt)
        except Exception as exc:  # model failure quarantines the signal
            raise MalformedSignalError(
                f"LLM fact extraction failed: {redact(str(exc))}", signal_id=envelope.id
            ) from exc

        facts = response.get("facts")
        if not isinstance(facts, list):
            # The whole response is unusable, not just one entry.
            self._drops.malformed_skipped += 1
            return []

        candidates: list[CandidateFact] = []
        for entry in facts:
            if not isinstance(entry, Mapping):
                self._drops.malformed_skipped += 1
                continue
            subject = entry.get("subject")
            predicate = entry.get("predicate")
            obj = entry.get("object")
            if not isinstance(subject, str) or not subject.strip():
                self._drops.malformed_skipped += 1
                continue
            if not isinstance(predicate, str) or not predicate.strip():
                self._drops.malformed_skipped += 1
                continue
            if obj is None:
                self._drops.malformed_skipped += 1
                continue
            value = _scalar_to_text(obj, signal_id=envelope.id)
            if value is None:
                self._drops.malformed_skipped += 1
                continue
            # Cross-path parity with the rule extractor. First-person parity
            # is R-W3-003 ("_first_person_parts" maps "I"/"we" subjects to
            # user @0.3); the other two normalisations the rule paths run on
            # every candidate matter just as much for detection: without
            # _strip_article the LLM's "The Eiffel Tower" fragments the entity
            # the rule path stores as "Eiffel Tower" (canonical_name is
            # case-fold-only), and without _normalise_predicate "Owns" and
            # "owns" are two predicates — and the contradiction detector,
            # which filters on an exact predicate match, never sees a
            # cross-path pair as talking about the same thing.
            entity_name, importance = _first_person_parts(_strip_article(subject))
            candidates.append(
                CandidateFact(
                    entity_name=entity_name,
                    predicate=_normalise_predicate(predicate),
                    object_value=value,
                    confidence=_LLM_CONFIDENCE,
                    importance=importance,
                    provenance={
                        "extractor": "llm",
                        "rule": "triple",
                        "channel": envelope.channel,
                        "signal_id": envelope.id,
                    },
                )
            )

        if len(candidates) > MAX_CANDIDATES:
            raise MalformedSignalError(
                "LLM extraction fans out past the candidate ceiling",
                signal_id=envelope.id,
                candidates=len(candidates),
                ceiling=MAX_CANDIDATES,
            )
        return candidates

    def _is_transient(self, exc: BaseException) -> bool:
        """Whether ``exc`` is a transient failure worth retrying."""
        if isinstance(exc, TimeoutError):
            return True
        if isinstance(exc, ModelUnavailableError):
            status = exc.details.get("status_code")
            if isinstance(status, int):
                return status in (408, 429) or status >= 500
        return False

    async def _complete_structured_with_retry(self, prompt: str) -> dict[str, Any]:
        """Call ``complete_structured`` with a per-call timeout and bounded retries.

        Transient failures (timeouts, HTTP 408/429/5xx) are retried with capped
        exponential backoff up to ``self._max_retries`` additional attempts;
        anything else is raised on the first attempt. On exhaustion the last
        exception is re-raised so :meth:`extract` quarantines the signal with a
        redacted message instead of crashing the batch.
        """
        for attempt in range(self._max_retries + 1):
            try:
                call = self._model.complete_structured(prompt, _FACT_TRIPLE_SCHEMA)
                response: dict[str, Any]
                if self._timeout is not None:
                    response = await asyncio.wait_for(call, timeout=self._timeout)
                else:
                    response = await call
                return response
            except Exception as exc:
                if attempt == self._max_retries or not self._is_transient(exc):
                    raise
                delay = min(
                    self._retry_backoff_base * (2.0**attempt), self._retry_backoff_cap
                )
                await asyncio.sleep(delay)
        raise AssertionError("unreachable: the retry loop always returns or raises")


_RESERVED_KEYS = frozenset(
    {k.lower() for k in (*_ENTITY_KEYS, *_CLASS_KEYS, *_DOMAIN_KEYS, *_TRIPLE_KEYS)}
)


# ---------------------------------------------------------------------------
# Embedding hand-off
# ---------------------------------------------------------------------------


@runtime_checkable
class EmbeddingSink(Protocol):
    """Where newly written facts go to be embedded.

    Narrow by design: the creator must not need to know whether the vector
    substrate is Qdrant, numpy or absent. ``embedding_status = 'pending'`` in
    the fact table is the durable queue, so a sink that is missing or broken
    costs recall latency, never data.
    """

    async def enqueue(self, facts: Sequence[Fact]) -> Sequence[str]:
        """Index these facts. Returns the ids that were successfully indexed."""
        ...


class VectorEmbeddingSink:
    """Adapter onto :mod:`paa.storage.vector`.

    Imports are deferred to call time so this module stays importable — and
    testable — on a machine where the vector extra, or the vector package
    itself, is unavailable.
    """

    def __init__(self, store: Any, embedder: Any, *, collection: str | None = None) -> None:
        self._store = store
        self._embedder = embedder
        self._collection = collection

    async def enqueue(self, facts: Sequence[Fact]) -> Sequence[str]:
        if not facts:
            return []
        try:
            from paa.storage.vector import ACTIVE_FACTS, VectorPoint
        except Exception as exc:
            log.warning("memory.vector_sink_unavailable", error=str(exc))
            return []

        collection = self._collection or ACTIVE_FACTS.name
        vectors = await self._embedder.embed([f.statement for f in facts])
        if len(vectors) != len(facts):
            # Short-return defence: zip(..., strict=False) would silently drop
            # overflow facts (they stay pending, but silently). Surface it.
            log.warning(
                "memory.embedding_batch_short",
                facts=len(facts),
                vectors=len(vectors),
            )
        # DECISION (C01b): payload carries the reader's keys (object_value /
        # confidence / importance) alongside the original writer keys
        # (statement etc.). The _semantic reader in
        # paa.agents.context_agents reads object_value for content and
        # confidence/importance for ranking; without them every hit returned
        # empty content. Old points without the new keys still read with
        # reader defaults (0.8/0.5).
        # PLAN:integration-fix:P002 (D13: derive at query, never store): the
        # `confidence` written here is an enqueue-time provenance snapshot only
        # (the decayed value at ingest) and is never ranking truth — _semantic
        # batch-hydrates the live row and derives with live `last_queried_at`
        # via `effective_confidence`. Do not enrich this payload with
        # `last_queried_at` (INV-01 Fix B rejected): every touch advances that
        # clock, so any frozen timestamp goes stale on the first recall.
        points = [
            VectorPoint(
                id=fact.id,
                vector=vector,
                payload={
                    "entity_id": fact.entity_id,
                    "predicate": fact.predicate,
                    "memory_domain": fact.domain,
                    "memory_scope": fact.scope,
                    "statement": fact.statement,
                    "object_value": fact.object_value,
                    "confidence": fact.confidence,
                    "importance": fact.importance,
                },
            )
            for fact, vector in zip(facts, vectors, strict=False)
        ]
        await self._store.upsert(collection, points)
        return [p.id for p in points]


# ---------------------------------------------------------------------------
# The agent
# ---------------------------------------------------------------------------


class SimilarityFn(Protocol):
    """Similarity between two object values, in [0,1]."""

    def __call__(self, left: str, right: str) -> float: ...


class MemoryCreator:
    """RFC §2.1 agent 8: cold lake -> hot serving, in real time."""

    def __init__(
        self,
        db: RelationalBackend,
        *,
        repository: FactRepository | None = None,
        detector: ContradictionDetector | None = None,
        extractor: FactExtractor | None = None,
        embedding_sink: EmbeddingSink | None = None,
        similarity_fn: SimilarityFn | None = None,
        max_write_retries: int = 3,
        retry_backoff_seconds: float = 0.05,
        drain_max_per_second: int | None = None,
        ledger: _LedgerAppender | None = None,
    ) -> None:
        from paa.memory.contradiction import ContradictionDetector as _Detector

        self._db = db
        self._facts = repository or FactRepository(db)
        self._detector = detector or _Detector(db)
        self._extractor = extractor or RuleBasedExtractor()
        self._sink = embedding_sink
        self._similarity = similarity_fn or trigram_similarity
        self._max_retries = max(0, max_write_retries)
        self._backoff = retry_backoff_seconds
        # PLAN:integration-fix:P007 (ADR-0036): windowed drain-rate cap.
        # `None` resolves from `MemorySettings.drain_max_per_second` (default
        # 100 = the old batch size at the daemon's ~1 Hz cadence, so a
        # deployment that never sets the field sees today's throughput); an
        # explicit value wins for tests and embedders that know their budget.
        # A rate below one would wedge the backlog, so it is rejected here
        # rather than silently accepted. Lazy import (same posture as the
        # detector import above) keeps the module surface unchanged.
        if drain_max_per_second is None:
            from paa.config import get_settings

            drain_max_per_second = get_settings().memory.drain_max_per_second
        if drain_max_per_second < 1:
            raise ValueError(f"drain_max_per_second must be >= 1, got {drain_max_per_second}")
        self._drain_max_per_second = drain_max_per_second
        # PLAN:integration-fix:P007b (R-W4-006): the DRAIN_THROTTLED emitter
        # needs a ledger handle the creator never had. Optional so every
        # existing default construction keeps the pre-emit behaviour (the
        # log line alone); when a store is supplied, a breach appends one
        # DRAIN_THROTTLED event per window (see _emit_drain_throttled_event).
        self._ledger = ledger
        self._drain_window_started = 0.0
        self._drain_window_indexed = 0

    # -- single signal -----------------------------------------------------

    async def process_signal(
        self,
        signal: Mapping[str, Any] | str | SignalEnvelope,
        *,
        correlation_id: str | None = None,
        now: datetime | None = None,
    ) -> ProcessingResult:
        """Parse, filter, resolve, check for contradiction, and commit.

        The phases are ordered so that every read happens before any write. That
        ordering is what makes "never partially commit" achievable rather than
        merely intended: by the time the transaction opens, every decision has
        already been made.
        """
        envelope = await self._load(signal)

        try:
            _reject_offloaded(envelope)
            unsupported = _unsupported_negation(envelope.payload)
            if unsupported is not None:
                raise UnsupportedAssertionError(
                    "unsupported explicit negation: the memory store currently "
                    "supports positive assertions only; no facts were written. "
                    "Resolve or retract the existing fact through the human "
                    "memory-conflict workflow."
                )
            candidates = await self._extractor.extract(envelope)
        except UnsupportedAssertionError as exc:
            # Preserve the original signal for audit, but do not pretend that
            # unsupported polarity was ordinary conversational noise.
            await self._set_status(
                envelope, "processed", now=now, error_detail=exc.reason
            )
            log.warning(
                "memory.signal_unsupported_assertion",
                signal_id=envelope.id,
                reason=exc.reason,
            )
            return ProcessingResult(
                envelope.id,
                ProcessingOutcome.IGNORED,
                error=exc.reason,
                drop_counts=_snapshot_drop_counts(self._extractor),
            )
        except MalformedSignalError as exc:
            await self._quarantine_malformed(envelope, str(exc))
            return ProcessingResult(
                envelope.id,
                ProcessingOutcome.MALFORMED,
                error=exc.reason,
                drop_counts=_snapshot_drop_counts(self._extractor),
            )

        # Snapshot synchronously, before any further await (per-task
        # counters). _is_storable discards are counted here, in the step
        # that discards them -- never in the extractor -- so the two
        # never double-count the same input.
        drop_counts = _snapshot_drop_counts(self._extractor)
        storable = [c for c in candidates if _is_storable(c)]
        drop_counts.non_storable += len(candidates) - len(storable)
        candidates = storable
        _log_drops(envelope, drop_counts)
        if not candidates:
            await self._set_status(envelope, "processed", now=now)
            log.info(
                "memory.signal_processed",
                signal_id=envelope.id,
                outcome="ignored",
                facts=0,
                entities=0,
                dropped=drop_counts.total,
                drop_counts=drop_counts.as_dict(),
            )
            return ProcessingResult(
                envelope.id, ProcessingOutcome.IGNORED, drop_counts=drop_counts
            )

        resolved = await self._resolve_entities(candidates)
        conflicts = await self._detect_conflicts(
            resolved, correlation_id=correlation_id, now=now
        )
        if conflicts:
            await self._set_status(envelope, "quarantined", now=now)
            log.warning(
                "memory.signal_quarantined",
                signal_id=envelope.id,
                conflicts=len(conflicts),
                candidates=len(candidates),
            )
            return ProcessingResult(
                envelope.id,
                ProcessingOutcome.QUARANTINED,
                candidates=len(candidates),
                conflicts=conflicts,
                drop_counts=drop_counts,
            )

        try:
            fact_ids, entity_ids = await self._commit_with_retry(envelope, resolved, now=now)
        except _CommitConflict as exc:
            # The commit-transaction re-check caught a raced conflict (the
            # TOCTOU guard in _commit): the transaction rolled back, so
            # nothing of this signal was written. Quarantine the pair exactly
            # as the pre-commit path does and mark the signal quarantined —
            # the RFC §4.2 human protocol, not a silent overwrite of
            # whichever fact lost the race.
            buffer_ids = [
                await self._detector.quarantine(exc.assessment, correlation_id=correlation_id)
            ]
            await self._set_status(envelope, "quarantined", now=now)
            log.warning(
                "memory.signal_quarantined",
                signal_id=envelope.id,
                conflicts=len(buffer_ids),
                candidates=len(candidates),
                phase="commit",
            )
            return ProcessingResult(
                envelope.id,
                ProcessingOutcome.QUARANTINED,
                candidates=len(candidates),
                conflicts=buffer_ids,
                drop_counts=drop_counts,
            )
        await self._enqueue_embeddings(fact_ids)

        log.info(
            "memory.signal_processed",
            signal_id=envelope.id,
            outcome="processed",
            facts=len(fact_ids),
            entities=len(entity_ids),
            dropped=drop_counts.total,
            drop_counts=drop_counts.as_dict(),
        )
        return ProcessingResult(
            envelope.id,
            ProcessingOutcome.PROCESSED,
            candidates=len(candidates),
            facts_written=fact_ids,
            entities_touched=entity_ids,
            drop_counts=drop_counts,
        )

    # -- batch -------------------------------------------------------------

    async def run_batch(self, limit: int = 50, *, now: datetime | None = None) -> BatchReport:
        """Claim and process unprocessed signals, isolating failures per signal.

        One poison signal must not abort the batch. Anything that escapes
        :meth:`process_signal` is caught, recorded against *that* signal, and
        the pass continues — otherwise a single bad row at the head of the
        backlog would stall ingestion permanently and look like an idle system.

        The pass opens with the stranded-claim sweep
        (:meth:`requeue_stranded`): crash-stranded ``processing`` signals whose
        claim lease has expired go back to ``unprocessed`` first, so this
        batch — not some future one — is "the next batch" that redoes them.
        """
        report = BatchReport()
        await self.requeue_stranded()
        for envelope in await self._claim(limit):
            report.claimed += 1
            try:
                # Pass the envelope itself, not ``envelope.__dict__``:
                # SignalEnvelope is a slotted frozen dataclass and has no
                # __dict__, so the attribute access raised AttributeError for
                # *every* claimed signal — the whole batch path silently failed.
                # ``_load`` accepts a SignalEnvelope directly and preserves its
                # ``persisted`` flag, so status updates actually take effect.
                result = await self.process_signal(envelope, now=now)
            except MalformedSignalError as exc:
                # Genuinely unparseable or hostile input: mark malformed and
                # archive the raw payload. (Extraction's own
                # MalformedSignalError is already handled inside
                # process_signal; this catch is the escape hatch so hostile
                # input still lands in the archive.)
                log.error("memory.signal_failed", signal_id=envelope.id, error=str(exc))
                await self._quarantine_malformed(envelope, str(exc))
                result = ProcessingResult(envelope.id, ProcessingOutcome.ERROR, error=str(exc))
            except Exception as exc:
                # Transient/system failure (write-contention exhaustion, a
                # DB outage mid-signal): the signal is *not* malformed input.
                # Quarantining here would mislabel valid input as hostile,
                # lose its facts silently, and make them unrecoverable.
                # Return the claim to ``unprocessed`` instead so a later
                # batch redoes it (the same recovery rule 2 grants a crash).
                log.error("memory.signal_failed", signal_id=envelope.id, error=str(exc))
                await self._release_claim(envelope)
                result = ProcessingResult(envelope.id, ProcessingOutcome.ERROR, error=str(exc))

            report.results.append(result)
            report.facts_written += len(result.facts_written)
            report.dropped += result.drop_counts.total
            # Field-by-field (not summary()): see BatchReport docstring.
            counts = report.drop_counts
            counts.questions += result.drop_counts.questions
            counts.hedges += result.drop_counts.hedges
            counts.pronouns += result.drop_counts.pronouns
            counts.noise += result.drop_counts.noise
            counts.no_match += result.drop_counts.no_match
            counts.subjectless += result.drop_counts.subjectless
            counts.malformed_skipped += result.drop_counts.malformed_skipped
            counts.non_storable += result.drop_counts.non_storable
            match result.outcome:
                case ProcessingOutcome.PROCESSED:
                    report.processed += 1
                case ProcessingOutcome.IGNORED:
                    report.ignored += 1
                case ProcessingOutcome.MALFORMED:
                    report.malformed += 1
                case ProcessingOutcome.QUARANTINED:
                    report.quarantined += 1
                case ProcessingOutcome.ERROR:
                    report.errors += 1

        log.info(
            "memory.batch_completed",
            **report.summary(),
            dropped=report.dropped,
            drop_counts=report.drop_counts.as_dict(),
        )
        return report

    async def _release_claim(self, envelope: SignalEnvelope) -> None:
        """Return a failed claim to ``unprocessed`` for a later batch.

        Conditional on the row still sitting at ``processing``: a signal
        whose commit already succeeded is ``processed``, and resurrecting
        it would write its facts a second time. (A failure *after* a
        successful commit — an embedding hand-off hiccup — therefore
        leaves the row alone, which is correct: the facts are durable and
        the backlog drain retries the sink.) If the substrate is too
        broken to run the requeue either, the row stays ``processing`` and
        :meth:`requeue_stranded` recovers it after the claim lease — the
        same path a crashed process takes; this handler must not abort the
        batch on top of the failure it is containing.
        """
        if not envelope.persisted:
            return
        try:
            requeued = await self._db.execute(
                "UPDATE cold_lake_signals SET sync_status = 'unprocessed' "
                "WHERE id = ? AND sync_status = 'processing'",
                (envelope.id,),
            )
        except Exception as exc:
            log.error("memory.signal_requeue_failed", signal_id=envelope.id, error=str(exc))
            return
        if requeued:
            log.warning("memory.signal_requeued", signal_id=envelope.id)

    async def _claim(self, limit: int) -> list[SignalEnvelope]:
        """Move up to ``limit`` unprocessed signals to ``processing``.

        Candidate selection and conditional updates share one transaction.
        SQLite serialises writers with ``BEGIN IMMEDIATE``; on PostgreSQL,
        concurrent transactions may select the same candidates, but only the
        transaction whose conditional update reports one affected row owns
        that signal. Losing candidates are never returned for extraction.
        """
        from paa.storage.relational.database import to_iso, utc_now

        rows: list[Any] = []
        claimed_rows: list[Any] = []
        async with self._db.transaction() as conn:
            async with conn.execute(
                # The dialect's fragment is a constant column name, never
                # caller input; the values are bound with ``?``. ``blob_uri``
                # rides along so :func:`_reject_offloaded` can refuse a CAS
                # stub before any extractor walks it.
                "SELECT id, channel, external_id, raw_payload, received_at, blob_uri "  # noqa: S608
                "FROM cold_lake_signals WHERE sync_status = 'unprocessed' "
                f"ORDER BY received_at ASC, {self._db.dialect.arrival_seq()} ASC LIMIT ?",
                (limit,),
            ) as cur:
                rows = list(await cur.fetchall())
            if rows:
                stamp = to_iso(utc_now())
                # The SELECT is only a candidate list. SQLite's BEGIN
                # IMMEDIATE serialises writers, but PostgreSQL READ COMMITTED
                # can let two creators select the same rows before either
                # updates them. The conditional UPDATE is the actual claim;
                # only rows whose status transition affected exactly one row
                # may be returned to the caller for extraction.
                for row in rows:
                    claimed = await conn.execute(
                        "UPDATE cold_lake_signals SET sync_status = 'processing', processed_at = ? "
                        "WHERE id = ? AND sync_status = 'unprocessed'",
                        (stamp, row["id"]),
                    )
                    if claimed.rowcount == 1:
                        claimed_rows.append(row)

        return [self._envelope_from_row(row) for row in claimed_rows]

    async def requeue_stranded(self, *, older_than: timedelta | None = None) -> int:
        """Return crash-stranded ``processing`` signals to ``unprocessed``.

        Failure containment rule 2 (module docstring) promises that a crash
        mid-signal leaves the row ``processing`` with zero facts — "a state
        the next batch simply redoes". :meth:`_claim` only ever selects
        ``unprocessed`` rows, so without this sweep that promise was false:
        the crashed claim stranded the signal in ``processing`` forever.

        ``older_than`` is the claim lease (default
        :data:`STRANDED_CLAIM_LEASE`). A claim younger than it may still
        belong to a live creator mid-batch — the claim transaction is
        atomic, the processing after it is not — so it is left alone; a
        claim whose stamp is older, or missing (a stamp-less claim can
        never age past a lease), goes back to ``unprocessed`` for the next
        :meth:`_claim` to redo. Idempotent; returns the number requeued.
        """
        from paa.storage.relational.database import to_iso, utc_now

        lease = STRANDED_CLAIM_LEASE if older_than is None else older_than
        cutoff = to_iso(utc_now() - lease)
        # One statement in its own transaction: the WHERE re-checks
        # ``processing`` so a row that finished between the cutoff
        # computation and this write is left untouched, and the rowcount
        # is the answer without a second query.
        requeued = await self._db.execute(
            "UPDATE cold_lake_signals SET sync_status = 'unprocessed' "
            "WHERE sync_status = 'processing' "
            "AND (processed_at IS NULL OR processed_at <= ?)",
            (cutoff,),
        )
        if requeued:
            log.info("memory.stranded_claims_requeued", count=requeued)
        return requeued

    # -- phases ------------------------------------------------------------

    async def _resolve_entities(
        self, candidates: Sequence[CandidateFact]
    ) -> list[tuple[CandidateFact, str | None]]:
        """Attach an existing entity id to each candidate, or ``None`` to create.

        Read-only. Creation is deferred into the commit transaction so a
        contradiction discovered afterwards leaves no orphaned entity behind.
        """
        cache: dict[str, Entity | None] = {}
        out: list[tuple[CandidateFact, str | None]] = []
        for candidate in candidates:
            key = candidate.entity_name.lower()
            if key not in cache:
                cache[key] = await self._facts.resolve_entity(candidate.entity_name)
            entity = cache[key]
            if entity is None:
                out.append((candidate, None))
                continue
            if entity.match == "fuzzy":
                # A trigram hit is a *guess*. Persisting the guess onto the
                # fact's provenance keeps a fuzzy link from silently looking
                # identical to an exact one (Entity's own docstring warning):
                # the link stays auditable without changing linkage
                # semantics — exact/alias resolutions are unannotated.
                candidate = replace(
                    candidate,
                    provenance={
                        **candidate.provenance,
                        "entity_match": entity.match,
                        "entity_match_score": entity.score,
                    },
                )
            out.append((candidate, entity.id))
        return out

    async def _detect_conflicts(
        self,
        resolved: Sequence[tuple[CandidateFact, str | None]],
        *,
        correlation_id: str | None,
        now: datetime | None = None,
    ) -> list[str]:
        """Quarantine every candidate that contradicts a live incumbent.

        ``similarity`` is 1.0 rather than an embedding cosine. The contradiction
        module explains why that term does almost no work once candidates are
        pre-filtered to a shared entity and predicate; passing 1.0 keeps the
        metric conservative, and conservative means over-flagging, which costs a
        human prompt instead of a wrong belief acted upon. Value divergence is
        the term that actually discriminates, and it is computed from trigram
        overlap so the deterministic path needs no embedder.
        """
        buffer_ids: list[str] = []
        for candidate, entity_id in resolved:
            if entity_id is None:
                continue  # a brand-new entity has no incumbent to contradict
            incumbents = await self._detector.find_incumbents(
                entity_id, candidate.predicate, candidate.object_value, now=now
            )
            for incumbent in incumbents:
                assessment = self._assessment_for(incumbent, candidate, entity_id)
                if assessment.is_conflict:
                    buffer_ids.append(
                        await self._detector.quarantine(
                            assessment, correlation_id=correlation_id
                        )
                    )
        return buffer_ids

    def _assessment_for(
        self, incumbent: dict[str, Any], candidate: CandidateFact, entity_id: str
    ) -> Any:
        """The conflict assessment for one (incumbent, candidate) pair.

        Shared by the pre-commit detection (:meth:`_detect_conflicts`) and
        the commit-time re-check (:meth:`_commit`) so both paths score a
        pair identically — a pair the pre-check passed but the re-check
        flags must flag for the *same* reason, not a different formula.
        """
        divergence = 1.0 - self._similarity(
            str(incumbent.get("object_value", "")), candidate.object_value
        )
        # Rule-based sentence assertions retain their calibrated 0.60
        # confidence in storage and recall. For this direct-assertion path,
        # a highly divergent conflicting value should still reach a human:
        # lower the pair threshold rather than inflating every sentence fact.
        # EITHER side of the pair counts: the sentence fact may be the
        # incumbent (written first at 0.60, then challenged by a 0.95
        # triple), and the direction the sentence arrived in must not
        # decide whether a materially divergent pair quarantines — which is
        # why find_incumbents fetches the incumbent's provenance at all.
        direct_sentence = _is_sentence_fact(candidate.provenance) or _is_sentence_fact(
            incumbent.get("provenance")
        )
        return self._detector.assess(
            incumbent,
            _challenger_of(candidate, entity_id),
            similarity=1.0,
            value_divergence=divergence,
            threshold=0.50 if direct_sentence else None,
        )

    async def _commit_with_retry(
        self,
        envelope: SignalEnvelope,
        resolved: Sequence[tuple[CandidateFact, str | None]],
        *,
        now: datetime | None,
    ) -> tuple[list[str], list[str]]:
        """Commit the signal, retrying on write contention.

        RFC §2.1 agent 8 caps this at three retries. The cap matters: SQLite
        reports contention as ``SQLITE_BUSY`` and an unbounded retry loop turns a
        deadlock into a hang, which is strictly harder to diagnose than a
        failure. The transaction is all-or-nothing, so a retry re-runs it from
        a clean slate rather than resuming a half-written signal.
        """
        attempt = 0
        while True:
            try:
                return await self._commit(envelope, resolved, now=now)
            except SerializationFailure:
                # Contention is a *type*, not a message match: the substrate
                # translates "locked" / "busy" / a deadlock detection into it,
                # so there is no risk of retrying a real fault three times.
                if attempt >= self._max_retries:
                    raise
                delay = self._backoff * (2**attempt)
                attempt += 1
                log.warning(
                    "memory.write_contention_retry",
                    signal_id=envelope.id,
                    attempt=attempt,
                    max_retries=self._max_retries,
                    delay=round(delay, 4),
                )
                await asyncio.sleep(delay)

    async def _commit(
        self,
        envelope: SignalEnvelope,
        resolved: Sequence[tuple[CandidateFact, str | None]],
        *,
        now: datetime | None,
    ) -> tuple[list[str], list[str]]:
        from paa.storage.relational.database import to_iso, utc_now

        stamp = to_iso(now or utc_now())
        fact_ids: list[str] = []
        entity_ids: list[str] = []

        async with self._db.transaction() as conn:
            created: dict[str, str] = {}
            for candidate, existing_id in resolved:
                key = candidate.entity_name.lower()
                entity_id = existing_id or created.get(key)
                if entity_id is None:
                    entity_id = await self._facts.upsert_entity(
                        candidate.entity_class,
                        candidate.entity_name,
                        importance=candidate.importance,
                        now=now,
                        conn=conn,
                    )
                    created[key] = entity_id
                if entity_id not in entity_ids:
                    entity_ids.append(entity_id)

                # TOCTOU re-check (WS-M10): the pre-commit detection ran
                # outside any write transaction, so a concurrent creator's
                # conflicting fact could land between the two phases and
                # both writers would commit a contradictory pair. Re-checked
                # here, under the commit's own write transaction (BEGIN
                # IMMEDIATE serialises writers on the embedded substrate,
                # so anything committed before us is visible to this read
                # and nothing can commit between it and our facts), before
                # this candidate's fact is bound. A raced conflict raises
                # _CommitConflict: the transaction rolls back — zero facts,
                # zero entities, no half-signal — and process_signal
                # quarantines the pair exactly as the pre-commit path does.
                for incumbent in await self._detector.find_incumbents(
                    entity_id, candidate.predicate, candidate.object_value, conn=conn, now=now
                ):
                    assessment = self._assessment_for(incumbent, candidate, entity_id)
                    if assessment.is_conflict:
                        raise _CommitConflict(assessment)

                fact_id = await self._facts.add_fact(
                    entity_id,
                    candidate.predicate,
                    candidate.object_value,
                    candidate.domain,
                    candidate.confidence,
                    candidate.importance,
                    envelope.id if envelope.persisted else None,
                    dict(candidate.provenance),
                    now=now,
                    conn=conn,
                )
                # The same triple twice in ONE signal (a duplicated line in
                # the payload, or an extractor that repeats itself)
                # collapses into one row — the second candidate returns the
                # first's id — so ``facts_written`` names each written fact
                # once. No consumer assumed uniqueness, but the embedding
                # hand-off and the journal read the list as "the facts this
                # signal left behind", and a fact named twice is not two
                # facts.
                if fact_id not in fact_ids:
                    fact_ids.append(fact_id)

            if envelope.persisted:
                await conn.execute(
                    "UPDATE cold_lake_signals SET sync_status = 'processed', processed_at = ?, "
                    "error_detail = NULL WHERE id = ?",
                    (stamp, envelope.id),
                )
        return fact_ids, entity_ids

    async def _enqueue_embeddings(self, fact_ids: Sequence[str]) -> None:
        """Hand new facts to the vector substrate, if one is attached.

        A sink failure leaves the rows ``pending`` rather than marking them
        ``failed``: ``failed`` is a terminal state and a transient Qdrant hiccup
        must not permanently exclude a fact from semantic recall.
        """
        if self._sink is None or not fact_ids:
            return
        # A plain loop, not a generator expression: an ``await`` inside one
        # makes it an *async* generator, and a synchronous comprehension over
        # an async generator raises ``TypeError: 'async_generator' object is
        # not iterable``. The hand-off therefore failed on every signal that
        # wrote a fact — but only once a sink was attached, and nothing
        # attaches one yet, so the defect was latent rather than loud.
        facts: list[Fact] = []
        for fid in fact_ids:
            fact = await self._facts.get_fact(fid)
            if fact is not None:
                facts.append(fact)
        try:
            indexed = await self._sink.enqueue(facts)
        except Exception as exc:
            log.error("memory.embedding_enqueue_failed", error=str(exc), facts=len(facts))
            return
        if indexed:
            await self._facts.mark_embedded(list(indexed))

    async def drain_pending_embeddings(self, limit: int = 100) -> int:
        """Embed the head of the ``pending`` backlog, oldest first.

        C02 backlog path: facts written while the sink was absent or
        erroring stay ``pending`` (``_enqueue_embeddings`` is write-path
        only). Draining calls :meth:`FactRepository.pending_embeddings`
        (drained, not paginated — ``mark_embedded`` moves rows out of the
        partial index), hands the batch to the sink, then marks the
        returned ids ``indexed``.

        INVARIANT: a sink failure never flips a fact to ``failed``
        (terminal). The batch stays ``pending`` for the next drain and the
        error is logged. Idempotent: with nothing pending, returns 0.
        Returns the number of facts newly indexed.

        Log honesty (R-W1-002): ``batch_size`` is the size of the batch
        attempted in *this* call, never the total backlog. ``backlog_remaining``
        is True when rows remain pending after this call, and
        ``pending_count`` is their exact number: one bounded ``COUNT(*)``
        over the ``embedding_status = 'pending'`` partial index, via
        :meth:`_pending_embedding_count` (facts.py is read-only, so the
        probe lives here). The idle ``not pending`` branch skips the COUNT
        (R-W4-003): the same-predicate LIMIT fetch already returned nothing,
        so the count is 0 by definition and a query would buy nothing at
        the daemon's ~1 Hz drain cadence. No unbounded loop: one batch per
        call, daemon cadence drains progress iteratively.

        Throttle (PLAN:integration-fix:P007, ADR-0036): a windowed rate
        check runs *before* the pending fetch. The budget left in the
        current window caps the fetch (`min(limit, remaining)`), and the
        budget counts newly *indexed* facts — a failed batch consumed no
        budget, so the next drain retries it immediately at the daemon's
        cadence. On breach the drain defers and logs backpressure
        (``memory.embedding_drain_throttled``); deferred facts stay
        ``pending`` — the throttle never drops silently. At the default
        cap of 100 the daemon's ~1 Hz batch of 100 never trips the check,
        so default throughput is exactly the pre-throttle behaviour.
        """
        if limit <= 0:
            return 0
        now = asyncio.get_running_loop().time()
        if now - self._drain_window_started >= _DRAIN_WINDOW_SECONDS:
            self._drain_window_started = now
            self._drain_window_indexed = 0
        budget = self._drain_max_per_second - self._drain_window_indexed
        if budget <= 0:
            log.warning(
                "memory.embedding_drain_throttled",
                drain_max_per_second=self._drain_max_per_second,
                indexed_this_window=self._drain_window_indexed,
                window_seconds=_DRAIN_WINDOW_SECONDS,
                limit=limit,
                deferred=True,
            )
            await _emit_drain_throttled_event(
                self._ledger,
                drain_max_per_second=self._drain_max_per_second,
                indexed_this_window=self._drain_window_indexed,
                window_started=self._drain_window_started,
                limit=limit,
                effective_limit=0,
            )
            return 0
        effective_limit = min(limit, budget)
        if effective_limit < limit:
            log.warning(
                "memory.embedding_drain_throttled",
                drain_max_per_second=self._drain_max_per_second,
                indexed_this_window=self._drain_window_indexed,
                window_seconds=_DRAIN_WINDOW_SECONDS,
                limit=limit,
                deferred=True,
                effective_limit=effective_limit,
            )
            await _emit_drain_throttled_event(
                self._ledger,
                drain_max_per_second=self._drain_max_per_second,
                indexed_this_window=self._drain_window_indexed,
                window_started=self._drain_window_started,
                limit=limit,
                effective_limit=effective_limit,
            )
        pending = await self._facts.pending_embeddings(effective_limit)
        batch_size = len(pending)
        if self._sink is None or not pending:
            # R-W4-003: ``pending_embeddings`` and ``_pending_embedding_count``
            # share one predicate, so an empty fetch means the count is 0
            # by definition — skip the indexed COUNT on idle ticks.
            pending_count = 0 if not pending else await self._pending_embedding_count()
            log.info(
                "memory.embedding_drain",
                batch_size=batch_size,
                indexed=0,
                backlog_remaining=pending_count > 0,
                pending_count=pending_count,
            )
            return 0
        try:
            indexed = await self._sink.enqueue(pending)
        except Exception as exc:
            # R-W4-006: carry the gauge on the failure line too — the error
            # path is cold (never per-idle-tick), so one indexed COUNT buys
            # operator parity where it matters most.
            pending_count = await self._pending_embedding_count()
            log.error(
                "memory.embedding_drain_failed",
                error=redact(str(exc)),
                batch_size=batch_size,
                indexed=0,
                backlog_remaining=pending_count > 0,
                pending_count=pending_count,
            )
            return 0
        indexed_ids = list(indexed)
        if indexed_ids:
            await self._facts.mark_embedded(indexed_ids)
        self._drain_window_indexed += len(indexed_ids)
        # Exact remaining-backlog gauge (bounded COUNT, see docstring).
        pending_count = await self._pending_embedding_count()
        backlog_remaining = pending_count > 0
        log.info(
            "memory.embedding_drain",
            batch_size=batch_size,
            indexed=len(indexed_ids),
            backlog_remaining=backlog_remaining,
            pending_count=pending_count,
        )
        return len(indexed_ids)

    async def _pending_embedding_count(self) -> int:
        """Exact pending-embedding backlog size (one bounded COUNT)."""
        value = await self._db.fetch_value(
            "SELECT COUNT(*) FROM hot_serving_active_facts "
            "WHERE embedding_status = 'pending' AND superseded_by IS NULL"
        )
        return int(value or 0)

    # -- signal bookkeeping ------------------------------------------------

    async def _load(self, signal: Mapping[str, Any] | str | SignalEnvelope) -> SignalEnvelope:
        if isinstance(signal, str):
            row = await self._db.fetch_one(
                "SELECT id, channel, external_id, raw_payload, received_at, blob_uri "
                "FROM cold_lake_signals WHERE id = ?",
                (signal,),
            )
            if row is None:
                raise KeyError(f"no cold-lake signal with id {signal}")
            return self._envelope_from_row(row)

        if isinstance(signal, SignalEnvelope):  # pragma: no cover - defensive
            return signal
        return self._envelope_from_row(signal)

    def _envelope_from_row(self, row: Any) -> SignalEnvelope:
        from paa.storage.relational.database import from_iso, loads

        if isinstance(row, SignalEnvelope):
            return row

        keys = row.keys() if hasattr(row, "keys") else ()
        if isinstance(row, Mapping) and "id" not in keys and "raw_payload" not in keys:
            # A payload-shaped Mapping — neither a cold-lake row nor a row
            # snapshot. The public ``process_signal`` contract admits any
            # Mapping, and the documented chat degrade path passes exactly
            # this shape, so crashing ``row["id"]`` here broke a reachable
            # caller. Wrap it as the unpersisted envelope the MCP path
            # builds by hand: extraction and the containment rules apply
            # unchanged, and ``_set_status`` stays a no-op.
            return SignalEnvelope(
                id=uuid.uuid4().hex,
                channel=str(row.get("channel", "unknown")),
                payload=row,
                raw=canonical_json(row),
                persisted=False,
            )
        stored = row["raw_payload"] if "raw_payload" in keys else row.get("raw", "null")
        # The raw payload is the *bytes* the signal arrived as, and the
        # scanner below reads them for control characters and escape
        # sequences. A substrate that stores a document rather than text
        # cannot hand the bytes back — it hands back a parsed value — so the
        # text is re-serialised canonically. That is lossy for a payload
        # carrying an escape sequence (the re-serialised form escapes it
        # rather than reproducing it), which is why the raw payload is
        # stored as TEXT on every substrate: the scanner must see what
        # actually arrived.
        raw = stored if isinstance(stored, str) else canonical_json(stored)
        signal_id = str(row["id"])
        received = row["received_at"] if "received_at" in keys else None

        payload = loads(stored, _UNPARSEABLE)
        if payload is _UNPARSEABLE:
            # Deliberately *not* raised here. Parse failure is an extraction
            # outcome, and routing it through the extractor keeps every
            # malformed path — bad JSON, hostile bytes, bad shape — converging
            # on one containment routine instead of three.
            payload = _Unparseable(raw)

        return SignalEnvelope(
            id=signal_id,
            channel=str(row["channel"] if "channel" in keys else "unknown"),
            payload=payload,
            raw=raw,
            external_id=row["external_id"] if "external_id" in keys else None,
            received_at=from_iso(received) if received is not None else None,
            blob_uri=row["blob_uri"] if "blob_uri" in keys else None,
            persisted=bool(row["persisted"]) if "persisted" in keys else True,
        )

    async def _set_status(
        self,
        envelope: SignalEnvelope,
        status: str,
        *,
        now: datetime | None = None,
        error_detail: str | None = None,
    ) -> None:
        from paa.storage.relational.database import to_iso, utc_now

        if not envelope.persisted:
            return
        await self._db.execute(
            "UPDATE cold_lake_signals SET sync_status = ?, processed_at = ?, "
            "error_detail = ? WHERE id = ?",
            (status, to_iso(now or utc_now()), error_detail, envelope.id),
        )

    async def _quarantine_malformed(self, envelope: SignalEnvelope, reason: str) -> None:
        """Mark the signal malformed and archive its raw string, atomically.

        The archive is the point. ``cold_lake_signals.raw_payload`` is immutable
        and already holds the bytes, but a malformed signal is exactly the case
        where someone needs the payload *and* the verdict together, addressable
        by a stable URI, without re-deriving which of thousands of rows failed.
        """
        from paa.storage.relational.database import to_iso, utc_now

        raw = envelope.raw
        digest = hashlib.sha256(raw.encode("utf-8", errors="replace")).hexdigest()
        stamp = to_iso(utc_now())

        async with self._db.transaction() as conn:
            await conn.execute(
                "INSERT INTO cold_lake_artifacts_archive "
                "(id, signal_id, virtual_uri, absolute_host_path, sha256_checksum, size_bytes,"
                " compression, payload_content, archived_at) VALUES (?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(virtual_uri) DO NOTHING",
                (
                    str(uuid.uuid4()),
                    envelope.id if envelope.persisted else None,
                    f"paa://malformed/{envelope.id}",
                    "",  # no host file: the payload is inline in payload_content
                    digest,
                    len(raw.encode("utf-8", errors="replace")),
                    "none",
                    raw,
                    stamp,
                ),
            )
            if envelope.persisted:
                await conn.execute(
                    "UPDATE cold_lake_signals SET sync_status = 'malformed', "
                    "processed_at = ?, error_detail = ? WHERE id = ?",
                    (stamp, reason[:2000], envelope.id),
                )

        log.warning("memory.signal_malformed", signal_id=envelope.id, reason=reason)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class _Unparseable:
    """Marker for a payload that is not JSON. Rejected by the extractor."""

    __slots__ = ("raw",)

    def __init__(self, raw: str) -> None:
        self.raw = raw


_UNPARSEABLE = object()


def _reject_suspicious(raw: str, *, signal_id: str | None) -> None:
    """Stop before parsing anything that looks hostile or corrupt."""
    if _CONTROL_CHARS.search(raw):
        raise MalformedSignalError(
            "payload contains C0 control characters", signal_id=signal_id
        )
    if _ANSI_ESCAPE.search(raw):
        raise MalformedSignalError("payload contains ANSI escape sequences", signal_id=signal_id)
    if _MARKER_INJECTION.search(raw):
        raise MalformedSignalError(
            "payload contains paa managed-block markers", signal_id=signal_id
        )


def _snapshot_drop_counts(extractor: FactExtractor) -> ExtractionDropCounts:
    """The extractor's drop counters for the signal it just processed.

    Probed, not required: the :class:`FactExtractor` protocol is unchanged
    (``extract`` still returns a bare list), and extractors that predate
    C05 expose no ``drop_counts`` attribute -- those yield zero counts.
    The built-in extractors' property returns a copy, so the snapshot a
    result carries cannot be mutated by the next signal.
    """
    probe: Any = getattr(extractor, "drop_counts", None)
    if isinstance(probe, ExtractionDropCounts):
        return probe
    return ExtractionDropCounts()


def _log_drops(envelope: SignalEnvelope, counts: ExtractionDropCounts) -> None:
    """One batched line per signal with drops -- never one per dropped line."""
    if counts.total:
        log.debug(
            "memory.extraction_dropped",
            signal_id=envelope.id,
            channel=envelope.channel,
            dropped=counts.total,
            **counts.as_dict(),
        )


def _unsupported_negation(payload: Any) -> str | None:
    """Find explicit negative prose the positive-only fact schema cannot store.

    Inspect the free-form text/statement fields used by chat and MCP, plus a
    bare string payload. Structured triples are not rewritten or interpreted
    here. The returned sentence is diagnostic only and never stored as fact.
    """
    candidates: list[str] = []
    if isinstance(payload, str):
        candidates.append(payload)
    elif isinstance(payload, Mapping):
        for key in ("text", "statement"):
            value = payload.get(key)
            if isinstance(value, str):
                candidates.append(value)
    for raw in candidates:
        for chunk in _SENTENCE_SPLIT.split(raw):
            sentence = chunk.strip().rstrip(".!")
            # A negative question is still a question, not an attempted
            # assertion. Leave it to the extractor's question/noise handling.
            if sentence.endswith("?"):
                continue
            match = _NEGATED_ASSERTION_RE.fullmatch(sentence)
            if match is None:
                continue
            # The copular branch is the one without a lexicon, so it is the
            # one that needs the extractor's guards re-applied; the verb
            # branches matched a closed lexicon and need none of them.
            if match.group("copular") is not None and not _copular_match_is_assertion(
                sentence, match.group("subject")
            ):
                continue
            return sentence
    return None


def _copular_match_is_assertion(sentence: str, subject: str) -> bool:
    """Whether a copular-negation match asserts something the schema could store.

    The verb branches match a closed negated-verb lexicon, so a match is
    already an assertion about a world entity. The copular branch accepts
    any complement, and that complement includes the sentences the
    extractor *refuses to store at all* — a hedge makes a sentence an
    opinion rather than an assertion, and a pronoun subject the extractor
    would drop resolves to no entity. Either of those is a drop, not an
    unsupported negation of a storable fact, and classifying it as one
    refused the whole signal fail-closed, discarding the storable facts in
    the same message. The extractor's own guards are therefore re-applied
    here, on the same sentence, in the same posture:

    * ``_HEDGE_RE`` anywhere in the sentence — the extractor searches the
      whole line, not just the complement;
    * a subject that is a pronoun the extractor would drop — but never one
      it maps to ``user``: the positive form of "we are X" is storable, so
      its negation is a real unsupported negation and still refuses.

    No noise guard is needed: a whole-line noise match cannot also carry
    the copular branch's two-plus-character complement.
    """
    if _HEDGE_RE.search(sentence):
        return False
    stripped = _strip_article(subject)
    # A pronoun subject the extractor would drop — never the first-person
    # one it maps to ``user``: the positive form of "we are X" is storable,
    # so its negation is a real unsupported negation and still refuses.
    dropped_pronoun = (
        stripped.lower() in _PRONOUN_SUBJECTS and _first_person_mapping(stripped) is None
    )
    return not dropped_pronoun


def _is_storable(candidate: CandidateFact) -> bool:
    if not candidate.entity_name.strip() or not candidate.predicate.strip():
        return False
    value = candidate.object_value.strip()
    return bool(value) and not _is_noise(value)


def _is_noise(text: str) -> bool:
    """Conversational filler, not information."""
    stripped = text.strip()
    return not stripped or bool(_NOISE_LINE_RE.match(stripped))


def _looks_like_url(line: str) -> bool:
    return bool(re.match(r"^\s*[a-z][a-z0-9+.\-]*://", line, re.IGNORECASE))


def _mid_line_url(kv: re.Match[str]) -> bool:
    """A ``key: value`` match whose key swallowed a URL's scheme.

    The key character class includes ``/`` and spaces, so "Docs at
    https://example.com are good" matches with key ``"Docs at https"`` and
    value ``"//example.com are good"`` — ``_looks_like_url`` only guards a
    scheme at line *start*. Rejecting the match lets the line fall through
    to sentence extraction instead of committing a junk assertion and
    discarding the sentence it came from.
    """
    return bool(
        re.search(r"[a-z][a-z0-9+.\-]*$", kv.group("key"), re.IGNORECASE)
        and kv.group("value").startswith("//")
    )


def _first_person_mapping(name: str) -> tuple[str, float] | None:
    """``("user", 0.3)`` for first-person subjects, else ``None``.

    The sentence regex lazily absorbs auxiliaries into the subject group
    ("I am based in Berlin" parses with subject ``"I am"``, because "am"
    is not in the predicate lexicon), so a first word check is required
    for the natural corpus to map at all -- an exact-match check alone
    maps none of it. The check is on the first word only, case-folded, so
    "I", "We" and "WE" map while whole words merely containing them
    ("Ikea", "Weave") do not. Tradeoff (documented): a multi-word name
    whose first word is "we"/"i" also maps -- rarer than the natural
    first-person corpus it fixes.
    """
    tokens = name.split()
    if tokens and tokens[0].lower() in _FIRST_PERSON_SUBJECTS:
        return _USER_ENTITY_NAME, _USER_IMPORTANCE
    return None


def _first_person_parts(name: str) -> tuple[str, float]:
    """``(entity_name, importance)`` with first-person mapped to ``user``.

    Unmapped names keep ``0.5`` -- the ``CandidateFact`` default -- so
    passing this explicitly changes nothing for non-first-person subjects.
    """
    mapped = _first_person_mapping(name)
    return mapped if mapped is not None else (name, 0.5)


def _strip_article(value: str) -> str:
    return " ".join(_LEADING_ARTICLE_RE.sub("", value.strip()).split()).rstrip(".,;:")


def _normalise_predicate(value: str) -> str:
    """Predicates are keys, so they are folded to a single canonical form.

    Without this, "Owns", "owns" and "owned_by " would be three predicates and
    the contradiction detector — which filters on an exact predicate match —
    would never see them as talking about the same thing.
    """
    cleaned = re.sub(r"[^\w.]+", "_", value.strip().lower()).strip("_")
    return cleaned or "value"


def _first_string(payload: Mapping[str, Any], keys: Sequence[str]) -> str | None:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())
    return None


def _iter_scalars(value: Any, *, signal_id: str | None) -> Iterable[Any]:
    if isinstance(value, list):
        for item in value:
            if isinstance(item, list | dict):
                # A list of containers under a scalar key is a shape this ETL
                # does not model. Flattening it would invent structure.
                raise MalformedSignalError(
                    "list values must be scalars", signal_id=signal_id
                )
            yield item
    else:
        yield value


def _scalar_to_text(value: Any, *, signal_id: str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, int | float | str):
        text = str(value)
    else:
        raise MalformedSignalError(
            f"unsupported value type {type(value).__name__}", signal_id=signal_id
        )
    text = text.strip()
    if len(text) > MAX_VALUE_CHARS:
        raise MalformedSignalError(
            "object value exceeds the containment ceiling",
            signal_id=signal_id,
            length=len(text),
            ceiling=MAX_VALUE_CHARS,
        )
    return text or None


def _as_confidence(value: Any, default: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return min(1.0, max(0.0, parsed))


def _provenance(env: SignalEnvelope, rule: str) -> dict[str, Any]:
    return {
        "extractor": "rule_based",
        "rule": rule,
        "channel": env.channel,
        "signal_id": env.id,
    }


def _is_sentence_fact(provenance: Any) -> bool:
    """Whether a fact came from the rule-based sentence extractor.

    Takes the two shapes a conflicting pair's two halves carry: the
    challenger's in-memory provenance mapping and the incumbent's column
    value, parsed by ``find_incumbents``. Anything else — another
    extractor's rule, a repository-written fact with no provenance, a
    malformed column — is not a sentence fact, and its pairs are scored at
    the ordinary threshold.
    """
    if not isinstance(provenance, Mapping):
        return False
    return (
        provenance.get("extractor") == "rule_based"
        and provenance.get("rule") == "sentence"
    )


def _challenger_of(candidate: CandidateFact, entity_id: str) -> dict[str, Any]:
    return {
        "id": None,
        "entity_id": entity_id,
        "predicate": candidate.predicate,
        "object_value": candidate.object_value,
        "memory_domain": candidate.domain,
        "confidence": candidate.confidence,
        "initial_confidence": candidate.confidence,
        # Carried so the human tie-break (ContradictionDetector.resolve)
        # can materialise the challenger with the importance the extractor
        # gave it, not the repository default; snapshots written before
        # this field existed fall back to 0.5 at resolve time.
        "importance": candidate.importance,
        "provenance": dict(candidate.provenance),
    }


def _unparseable_guard(payload: Any, signal_id: str) -> None:
    if isinstance(payload, _Unparseable):
        raise MalformedSignalError("payload is not valid JSON", signal_id=signal_id)


def _reject_offloaded(envelope: SignalEnvelope) -> None:
    """Refuse to extract from an offloaded (>64 KB) CAS stub.

    ``SignalRepository.record`` offloads any payload over
    ``DEFAULT_INLINE_THRESHOLD_BYTES`` and leaves the stub
    ``{"_cas_uri": ..., "_raw_bytes": N}`` in ``raw_payload`` with the real
    bytes in the blob store. Walking the stub finds no assertion, so the
    signal used to be terminally ``processed`` with zero facts — silent data
    loss on the ingest path, with no archive row and only a DEBUG drop line
    as a trace. Raising here routes the row through the one containment
    routine instead: archived, marked ``malformed``, and visible in the
    batch report.

    Detection is belt-and-braces: the row's ``blob_uri`` column *or* the
    ``_cas_uri`` stub key in the payload (for hand-built envelopes). The
    full repair — resolving the real bytes through the CAS — needs a
    blob-store handle threaded into the creator and stays the documented
    seam; until one lands, the offloaded payload is refuse-and-archive, not
    partially absorbed.
    """
    stubbed = isinstance(envelope.payload, Mapping) and _STUB_URI_KEY in envelope.payload
    if envelope.blob_uri is None and not stubbed:
        return
    raise MalformedSignalError(
        "payload offloaded to blob store; not extractable", signal_id=envelope.id
    )


#: PLAN:integration-fix:P007 (ADR-0036) — the drain-throttle window.
#: `MemorySettings.drain_max_per_second` is the rate: the cap is how many
#: facts may be newly embedded per second, and the window is the second
#: the budget is counted in. A per-instance window is enough here: the
#: daemon paces drains at ~1 Hz per process, and a *best-effort* window
#: (no lock) prefers a brief overshoot on concurrent drains over
#: serialising them. At end of file, not module top: see the
#: documentation-reference lock — a constant above the classes would shift
#: every line citation below it, and Python resolves module globals at
#: call time, so end placement costs nothing.
_DRAIN_WINDOW_SECONDS: float = 1.0


class _LedgerAppender(Protocol):
    """The single store capability the throttle emitter needs: append one event.

    Structural (not the concrete :class:`~paa.ledger.store.LedgerStore`),
    mirroring the allocator's seam, so the creator keeps its no-ledger-
    import posture: :meth:`MemoryCreator.__init__` accepts any object with
    an ``append`` coroutine, and a creator built without one stays
    log-only exactly as before this wave. Dedupe by full ADR-0008 key is
    the store's contract, not the emitter's to re-implement.
    """

    async def append(self, event: LedgerEvent) -> LedgerEvent: ...


#: All drain-throttle telemetry shares one deterministic lineage, mirroring
#: ``TIER_SWEEPER_CORRELATION_ID`` in :mod:`paa.memory.tier`: ADR-0008
#: idempotency needs the key stable across ticks, and the throttle is a
#: daemon-global fact, not a task-lineage one. Breaches within one window
#: are distinguished by the discriminator (window + cap), so the store
#: returns the existing event instead of a duplicate.
_DRAIN_THROTTLED_CORRELATION_ID: Final[uuid.UUID] = uuid.uuid5(
    uuid.NAMESPACE_URL, "paa:memory:drain-throttled"
)

#: Payload `reason` for every throttle event (tier uses `"ttl"` the same
#: way): one reason keeps the payload shape fixed for every event emitted.
_REASON_DRAIN_THROTTLE: Final[str] = "drain_throttle"

#: Process-unique nonce mixed into the ``DRAIN_THROTTLED`` discriminator
#: (REV R-W5-004). The window half of the key is process-relative monotonic
#: time, so a restarted process's early windows collided with the previous
#: process's and a genuinely new breach could dedupe against a pre-restart
#: event; two processes sharing one ledger suppressed each other the same
#: way. With this nonce idempotency is per-process: breaches within one
#: process and window still dedupe exactly as before, while a breach in a
#: fresh process records its own event instead of being silently dropped.
#: (INVARIANT: the nonce is constant for the life of the process.)
_DRAIN_PROCESS_ID: Final[str] = uuid.uuid4().hex


async def _emit_drain_throttled_event(
    ledger: _LedgerAppender | None,
    *,
    drain_max_per_second: int,
    indexed_this_window: int,
    window_started: float,
    limit: int,
    effective_limit: int,
) -> None:
    """Append one ``DRAIN_THROTTLED`` event for a throttle breach (R-W4-006).

    PLAN:integration-fix:P007b — emitted only on breach (the two throttle
    log sites in :meth:`MemoryCreator.drain_pending_embeddings`), never on
    the log-only/idle paths, and only when a ledger handle was supplied
    (``None`` preserves the pre-emit behaviour exactly). The payload mirrors
    the tier-throttle shape (``{fact/threshold}`` + ``reason``,
    ADR-0008 discriminator) because ADR-0036 is silent on its fields; the
    ADR-0008 key is ``(correlation_id, event_type, attempt=0,
    discriminator=process+window+cap)``, so a second breach inside the same
    window dedupes in the store — but only within one process: the
    discriminator mixes :data:`_DRAIN_PROCESS_ID` so a fresh process (or a
    restart) records its own event instead of colliding with a previous
    process's monotonic-relative window stamps. An emitter failure is logged
    and swallowed — telemetry must never break the drain's defer semantics.
    """

    if ledger is None:
        return
    from paa.core.types import EventType

    try:
        await ledger.append(
            LedgerEvent.create(
                _DRAIN_THROTTLED_CORRELATION_ID,
                EventType.DRAIN_THROTTLED,
                payload={
                    "fact": "embedding_drain",
                    "threshold": drain_max_per_second,
                    "drain_max_per_second": drain_max_per_second,
                    "indexed_this_window": indexed_this_window,
                    "window_seconds": _DRAIN_WINDOW_SECONDS,
                    "limit": limit,
                    "effective_limit": effective_limit,
                    "reason": _REASON_DRAIN_THROTTLE,
                },
                discriminator=(
                    f"drain_throttled:{_DRAIN_PROCESS_ID}:"
                    f"{int(window_started * 1000)}:{drain_max_per_second}"
                ),
                attempt=0,
            )
        )
    except Exception as exc:
        log.error(
            "memory.drain_throttled_emit_failed",
            error=redact(str(exc)),
            drain_max_per_second=drain_max_per_second,
            indexed_this_window=indexed_this_window,
        )
