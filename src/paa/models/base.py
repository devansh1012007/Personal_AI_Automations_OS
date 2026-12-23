"""The inference contract every model provider implements.

SPEC DEVIATION (docs/adr/0007): RFC §6.1 pins the reasoning layer to vLLM
serving ``Llama-3-8B-Instruct-Q8_0.gguf`` at 85% of VRAM, with a concurrent
``Mistral-7B`` critic. vLLM publishes Linux-only wheels and requires CUDA or
ROCm; the target machine is Windows 11 with a 2 GB AMD 660M iGPU and ~3.5 GB
free RAM, against which a Q8 8B model needs roughly 8.5 GB of weights. The
stack in the RFC cannot be installed, let alone run.

This module therefore defines a **provider-agnostic** contract. Per ADR-0015
the runtime is local-first with explicit, ledger-logged escalation, and
capability becomes a configuration choice rather than an architectural
commitment: swapping the model is a config change, not a rewrite.

Two things in here are load-bearing beyond plumbing:

:func:`validate_against_schema`
    Structured output is where small models fail most often, and they fail
    *plausibly* — well-formed JSON with a missing field or a string where an
    integer belongs. Every structured call is validated before the caller sees
    it, so a malformed generation becomes a retry (and then an escalation)
    rather than a ``KeyError`` three layers up.

:func:`redact`
    Provider errors routinely echo request material back. An API key must never
    reach a log line, a ledger payload or an exception message, so scrubbing
    happens at the boundary rather than being left to each call site to
    remember.

A third rule is stated once here and applied to the whole tree: **a malformed
keyword value in a schema is a schema error.** A schema whose ``minLength`` is
a string, or whose ``properties`` is a list, is a broken contract, and the
answer to a broken contract is an error the author can act on — not a
``TypeError`` out of the gate that decides whether an artifact may be
committed, and not a constraint silently dropped so that an instance is judged
"valid" against a schema nobody wrote.

There are **three** JSON-Schema validators in this tree — this module,
:mod:`paa.validation.schema_validator` and :mod:`paa.skills.contracts` — and
they ask **one** question about a keyword's value: *can this keyword use this
value?* They get the answer from **one** place: the table of keyword shapes
lives in :mod:`paa.core.json_schema`, a leaf module that imports nothing from
this project, and all three validators read it from there. So the definition
of "malformed" is stated once, and the three validators cannot drift apart on
it.

**Why the dependency points that way.** The table is *data*, and it sits
below every consumer of it: :mod:`paa.core.json_schema` imports nothing from
this project, so importing it costs the table and nothing else. The three
validators are peers — none of them imports another — and each of them keeps
its own **convention** for reporting a defect: this module raises
:class:`MalformedSchemaError`, :mod:`paa.skills.contracts` raises
``ValueError``, and :mod:`paa.validation.schema_validator` reports the defect
alongside the instance's own errors.

The alternative — the table living in :mod:`paa.validation.schema_validator`,
where it used to live — put the whole :mod:`paa.validation` package, and
through it the whole :mod:`paa.sandbox` package, into the model layer's
import graph: 16 extra modules and about 20 ms on a layer nearly everything
imports. The edge was safe (no cycle, no optional extra) and still not free.
The measurement is recorded once, in :mod:`paa.core.json_schema`, and this
module quotes it rather than measuring the same edge a second time.
"""

from __future__ import annotations

import abc
import enum
import json
import math
import re
from collections.abc import AsyncIterator
from typing import Any, Final, Literal

import structlog
from pydantic import BaseModel, ConfigDict, Field, model_serializer

from paa.core.errors import PaaError
from paa.core.json_schema import SchemaError, schema_shape_errors
from paa.models.content import (
    MAX_BLOCKS_PER_MESSAGE,
    MAX_ENCODED_BYTES,
    BlockType,
    ContentBlock,
    ContentProvenance,
)

__all__ = [
    "MAX_BLOCKS_PER_REQUEST",
    "MAX_TOTAL_ENCODED_BYTES",
    "CompletionRequest",
    "CompletionResponse",
    "MalformedSchemaError",
    "Message",
    "ModelProvider",
    "ModelTier",
    "ModelUnavailableError",
    "StructuredOutputError",
    "ToolCall",
    "TurnUsage",
    "extract_json_object",
    "minimal_instance_for_schema",
    "redact",
    "redact_detail",
    "refuse_malformed_schema",
    "validate_against_schema",
    "validate_blocks",
]

log = structlog.get_logger(__name__)

Role = Literal["system", "user", "assistant"]


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class ModelUnavailableError(PaaError):
    """A provider could not serve a request at all.

    This is the *routable* failure: it is what tells
    :class:`~paa.models.router.EscalatingModelRouter` that the local model is
    not going to produce an answer and escalation should be considered.
    Connection refused, HTTP 5xx, timeouts, and missing credentials all land
    here. A provider that answered but answered badly raises
    :class:`StructuredOutputError` instead — the distinction matters because
    only one of the two is worth retrying against the same provider.

    **The details are scrubbed here, at construction.** The message was
    always scrubbed; the ``**details`` were not, and they are built out of the
    provider's *own* output — a body excerpt, a response header, a decoded
    error payload — which is exactly where a credential lands. ``PaaError``
    merges ``details`` into a ledger payload **verbatim** and renders them in
    ``str(error)``, so an unscrubbed detail is a copy of the key in the
    ledger, in the log aggregator and in whatever the operator pastes into a
    bug report. The rule is the same one :class:`StructuredOutputError`
    applies to its ``schema_errors``, and it is applied to the sibling for
    the same reason: "remember to redact at the raise site" is a rule that
    holds right up until the one path nobody tested.
    """

    def __init__(self, message: str, *, provider: str, **details: Any) -> None:
        super().__init__(
            redact(message),
            provider=provider,
            **{key: redact_detail(value) for key, value in details.items()},
        )
        self.provider = provider


class StructuredOutputError(PaaError):
    """A provider answered, but the answer did not conform to the schema.

    Carries ``schema_errors`` so the ledger records *why* the generation was
    rejected — and carries them **redacted**, for the same reason
    ``raw_excerpt`` is: both are built out of the model's *own output*.

    :func:`validate_against_schema` quotes the offending instance into its
    message (``f"{path}: {instance!r} is not one of {allowed!r}"``), so a
    provider that echoes a credential back puts it straight into
    ``schema_errors``. Redacting the excerpt but not the errors left the same
    secret in the same exception twice — once scrubbed, once not — and
    ``PaaError`` merges ``details`` into a ledger payload **verbatim**, so the
    unscrubbed copy became a permanent record on the escalation path
    (``EscalatingModelRouter._record_escalation`` copies ``str(error)`` into
    the ``MODEL_ESCALATED`` payload and into the ``model.escalated`` log
    line). The scrub happens here, at construction, because "remember to
    redact at the raise site" is a rule that holds right up until the one
    path nobody tested.

    The free-form ``**details`` are scrubbed by the same rule and for the same
    reason: they are built out of the provider's output too, and a sibling
    class that scrubbed its message but not its details left the same hole
    one class over.
    """

    def __init__(
        self,
        message: str,
        *,
        provider: str,
        schema_errors: list[str] | None = None,
        attempts: int = 1,
        raw_excerpt: str | None = None,
        **details: Any,
    ) -> None:
        redacted_errors = [redact(error) for error in schema_errors or []]
        super().__init__(
            redact(message),
            provider=provider,
            schema_errors=redacted_errors,
            attempts=attempts,
            raw_excerpt=redact(raw_excerpt[:400]) if raw_excerpt else None,
            **{key: redact_detail(value) for key, value in details.items()},
        )
        self.provider = provider
        self.schema_errors = redacted_errors
        self.attempts = attempts


class MalformedSchemaError(PaaError):
    """The schema itself is broken, so no instance can be judged against it.

    A keyword whose value has the wrong shape — ``minLength: "abc"``,
    ``properties: []`` — is a broken contract, and the answer to a broken
    contract is an error the author can act on. It used to be a
    ``TypeError`` out of :func:`validate_against_schema`, which is neither a
    :class:`~paa.core.errors.PaaError` nor a routable failure: the
    orchestrator's ``except PaaError`` did not catch it, so no
    ``EXECUTION_FAILED`` was written and the run died unrecorded.

    **It is deliberately not a :class:`StructuredOutputError`.** That class
    means "the provider answered, and the answer was wrong", and the
    escalation router reads it as exactly that: it escalates, and the
    ``MODEL_ESCALATED`` audit record then says reasoning material left the
    machine. A malformed schema is the *caller's* mistake, a better model
    cannot repair it, and nothing left the machine — so the error must not
    travel the escalation path, and a class of its own is what keeps it off
    it. Being a :class:`~paa.core.errors.PaaError` is what makes the run
    record the failure.

    ``malformed_keywords`` carries one entry per defect, each located by the
    path of the **schema** node it sits at (``$.properties.a.minLength``),
    which is the same convention the runtime's output gate uses. The defects
    and the free-form details are scrubbed at construction, for the same
    reason the two classes above scrub theirs: the guarantee belongs at the
    boundary, not in the head of whoever raises it.
    """

    def __init__(
        self,
        message: str,
        *,
        malformed_keywords: list[SchemaError],
        **details: Any,
    ) -> None:
        defects = [_redacted_defect(error) for error in malformed_keywords]
        super().__init__(
            redact(message),
            malformed_keywords=defects,
            **{key: redact_detail(value) for key, value in details.items()},
        )
        self.malformed_keywords = defects


# ---------------------------------------------------------------------------
# Secret hygiene
# ---------------------------------------------------------------------------

_REDACTED: Final[str] = "***REDACTED***"

#: The marker, regex-escaped — the value part of the key-named pattern below
#: must not re-match a replacement an earlier pattern already made.
_REDACTED_RX: Final[str] = _REDACTED.replace("*", r"\*")

#: Token shapes that must never survive into a log line or an exception.
#: Deliberately generic: this has to catch a credential we were never handed —
#: one echoed back inside a provider's own error body, for instance — not only
#: the key this process happens to hold.
_SECRET_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(r"sk-[A-Za-z0-9_\-]{12,}"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{12,}", re.IGNORECASE),
    # Key-named credentials, in every shape a provider error body or an
    # upstream error message writes them:
    #
    # * ``api_key: value`` / ``x-api-key: value`` — the header and kwarg form;
    # * ``"api_key": "value"`` — the JSON form, which is the canonical shape
    #   of a provider error body. The closing quote intervenes between the
    #   key word and the separator, so the old ``\b...\b\s*[:=]`` shape —
    #   which required the separator to sit directly after the word — walked
    #   straight past it, and the secret reached ``str(error)`` verbatim;
    # * ``Invalid API key: value`` — the prose form upstream services use,
    #   where a space separates the words of the key name itself.
    #
    # The value is any non-whitespace run, quoted or bare; redaction
    # over-reach on an error line is the safe direction. One guard is not
    # optional: the patterns run in sequence over the whole text, and an
    # earlier pattern may already have replaced the value — without the
    # lookahead the key-named pattern consumed ``api key: ***REDACTED***``
    # whole, replacing the label *and* the marker with one blob and turning
    # ``invalid api key: ***REDACTED***`` into the unreadable ``invalid
    # ***REDACTED***``. A value an earlier pattern has scrubbed is left
    # exactly where it was put.
    re.compile(
        r"\b(?:api[_\s-]?key|x[_\s-]?api[_\s-]?key|authorization)\b"
        r"\s*[\"']?\s*[:=]\s*"
        rf"(?![\"']?{_REDACTED_RX})[\"']?\S+",
        re.IGNORECASE,
    ),
)

#: Below this length a "secret" is more likely to be a common substring than a
#: credential, and blind replacement would corrupt unrelated text.
_MIN_REDACTABLE_LENGTH: Final[int] = 8


def redact(text: str, *secrets: str | None) -> str:
    """Scrub credentials out of ``text``.

    Two passes, in this order. First the literal ``secrets`` the caller knows it
    is holding — this is exact and cannot miss. Then the generic patterns, which
    catch credentials that arrived from somewhere else.

    Applied unconditionally by :class:`ModelUnavailableError` and
    :class:`StructuredOutputError`, because "remember to redact at the raise
    site" is a rule that holds right up until the one path nobody tested.
    """
    if not text:
        return text
    out = text
    for secret in secrets:
        if secret and len(secret) >= _MIN_REDACTABLE_LENGTH:
            out = out.replace(secret, _REDACTED)
    for pattern in _SECRET_PATTERNS:
        out = pattern.sub(_REDACTED, out)
    return out


def redact_detail(value: Any) -> Any:
    """Scrub one detail value, recursively.

    **What "redacted" means for a free-form detail**, stated once so that
    every place that scrubs one cannot drift apart:

    * every **string value** is passed through :func:`redact`, at any depth —
      a string inside a list, a tuple or a nested mapping is scrubbed too;
    * the **keys** are not scrubbed. A key names a field; it is written by the
      code that raised the error rather than by the provider, and callers and
      ledger payloads are written against those names, so rewriting one would
      break the contract without removing a leak;
    * a value that is not a string, a list/tuple or a mapping — a number, a
      boolean, ``None`` — is passed through unchanged. It cannot carry a
      credential, and the details have to stay JSON-serialisable for the
      ledger.

    **This is the one copy of that rule.** The escalation router
    (:class:`~paa.models.router.EscalatingModelRouter`) used to carry a
    private copy of it — the same recursion, the same treatment of keys, the
    same pass-through of everything that is not a string — and two copies of
    one policy are two policies the day one of them is edited. The router now
    calls this function; there is no second implementation to keep in step.

    The rule itself is the one the whole model layer is built on: **a
    provider's own output never reaches a log line, a ledger payload, or an
    exception's message and details.** The details are where it used to
    escape, because ``PaaError`` merges them into a ledger payload
    *verbatim* — so the scrub belongs at the boundary that builds them, not
    in the head of whoever raises the error.
    """
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, (list, tuple)):
        return [redact_detail(item) for item in value]
    if isinstance(value, dict):
        return {key: redact_detail(item) for key, item in value.items()}
    return value



def _redacted_defect(error: SchemaError) -> SchemaError:
    """One schema defect, with its message scrubbed.

    A defect names the **keyword** and the **kind** of value it found — never
    the value itself — so nothing here is a secret in the ordinary case. It is
    scrubbed anyway, for the same reason the rest of this module scrubs: the
    guarantee belongs at the construction boundary, and a rule that holds
    "except for the one field nobody thought of" is not a rule.

    The **path** and the **keyword** are left alone. They name the place in
    the schema where the defect is, which is what the author needs in order to
    fix it, and a path is made of the schema's own structure rather than of
    anything the provider said.
    """
    extra = {key: value for key, value in error.items() if key not in ("path", "message")}
    return SchemaError(error.path, redact(error.message), **extra)


# ---------------------------------------------------------------------------
# The shape of a schema's keywords
# ---------------------------------------------------------------------------


def _malformed_keywords(schema: Any) -> list[SchemaError]:
    """Every keyword in ``schema`` whose value the keyword cannot use.

    **One table, for all three validators in this tree.** The shapes live in
    :mod:`paa.core.json_schema` — a leaf module that imports nothing from
    this project — and are read from there. That module is what says what each
    keyword's value must look like, and all three validators ask it the same
    question, so a keyword malformed in one is malformed in all three.

    **Why the table is not in :mod:`paa.validation`.** It used to be: the
    shapes lived in :mod:`paa.validation.schema_validator` and this module
    read them from there, which put the whole :mod:`paa.validation` package,
    and through it the whole :mod:`paa.sandbox` package, into the model
    layer's import graph. That is **16 extra modules and about 20 ms**, paid
    by every process that imports anything from :mod:`paa.models`, which is
    nearly all of them, in exchange for a table of data. The table is now in
    a leaf, and this module's import graph carries the table and nothing
    else.

    **The number is quoted once.** The measurement is recorded in
    :mod:`paa.core.json_schema`, which is where the table now lives and
    therefore where the edge's cost is explained. This module and the import
    lock quote that figure rather than measuring the edge a second time,
    because two measurements of one edge in one tree is how two numbers for
    one edge get into the record.

    The walk covers the **whole** schema, not only the node the instance
    reaches: a broken constraint in a branch this payload never touches is
    still a broken contract, and the author needs to hear about it before the
    payload that does touch it arrives.
    """
    return [error for error in schema_shape_errors(schema) if error.get("schema_error")]


def refuse_malformed_schema(schema: Any, *, provider: str | None = None) -> None:
    """Refuse a schema whose keyword values cannot be used. Raises otherwise.

    **One rule, one implementation.** The rule is *"a malformed keyword value
    is a schema error"*, and it has to hold wherever a schema enters the model
    layer — including on the paths that do not go through
    :func:`validate_against_schema` first. A provider that overrides
    :meth:`ModelProvider.complete_structured` (the Anthropic provider forces a
    tool call rather than parsing prose) must not be able to answer the
    question differently from the base class: a schema the base class refuses
    is a schema the override must refuse too, or "one rule, in all three
    validators" is false on that path.

    So the check lives here, and every implementation of the method calls it.
    It is a module-level function rather than a method because the rule is
    about the **schema**, not about the provider: the provider's name is
    carried for the audit trail, and nothing else about the provider decides
    whether the schema is usable.

    The schema is the caller's, it is broken, and no answer can satisfy it —
    so a retry would not help, and asking a frontier model to satisfy it would
    carry a broken contract off the machine and record an escalation that
    never happened.
    """
    if defects := _malformed_keywords(schema):
        raise MalformedSchemaError(
            "the schema carries a keyword whose value cannot be used",
            malformed_keywords=defects,
            **({"provider": provider} if provider is not None else {}),
        )


# ---------------------------------------------------------------------------
# Wire types
# ---------------------------------------------------------------------------


class ModelTier(enum.IntEnum):
    """Capability class of a provider.

    ``IntEnum`` so ``provider.tier > ModelTier.LOCAL`` reads naturally — the
    ordering is the point, and it is what the router's escalation decision and
    the ledger's ``MODEL_ESCALATED`` payload are both expressed in terms of.
    """

    LOCAL = 0
    """Runs on this machine. No egress, no per-token cost, limited reasoning."""

    FRONTIER = 1
    """A hosted model. Reasoning calls leave the machine — see ADR-0015."""


#: Most blocks one **whole request** may carry across all its messages
#: (§9.2, the request-side half of the bounds enforced before provider
#: invocation). The per-message cap alone —
#: ``MAX_BLOCKS_PER_MESSAGE * len(messages)`` — is not a bound at all: a
#: request grows messages freely, so the product grows with it and an
#: unbounded request rides in through the "one bounded message at a time"
#: door. The pick: **twice the per-message cap**, independent of message
#: count. A conversation of a few turns can carry a rich multimodal
#: payload (32 blocks x 2 = 64, three times what a single full message
#: holds), while a caller that needs *unbounded* blocks is refusing by
#: shape, whatever its message count says. The constant lives here rather
#: than in :mod:`paa.models.content` because the per-*block* bounds are
#: the frozen contract's, and the per-*request* bound is the request
#: shape's own.
MAX_BLOCKS_PER_REQUEST: Final[int] = 2 * MAX_BLOCKS_PER_MESSAGE

#: Most encoded payload bytes one **whole request** may carry, summed
#: across every block of every message. A per-block cap alone is not
#: §9.2's "total bytes" bound: 64 blocks at the per-block cap would
#: ride half a gigabyte through a request that passes every count
#: check. The pick is one block's worth — a request that needs more
#: inline bytes is a request asking for a reference, not a payload
#: (W6r1 P1-2).
MAX_TOTAL_ENCODED_BYTES: Final[int] = MAX_ENCODED_BYTES


def validate_blocks(messages: tuple[Message, ...]) -> None:
    """Enforce the §9.2 request-side block bounds. Raises, never mutates.

    Runs at :class:`CompletionRequest` construction — the earliest layer
    a request passes through, ahead of every provider, credential and
    network path — and is also the check the adapter side calls before
    handing a request to a provider, so the two layers enforce one rule
    rather than two copies of it.

    Three checks, in order:

    * **per message**: at most ``MAX_BLOCKS_PER_MESSAGE`` blocks *and*
      the ``content``/``blocks`` join rule — already refused by
      :meth:`Message.model_post_init` when each message was built,
      restated here because ``model_copy`` skips ``model_post_init``,
      so a message that bypassed that path must not slip past the
      request boundary (W6r1 P1-1);
    * **per request**: at most :data:`MAX_BLOCKS_PER_REQUEST` blocks
      summed across *all* messages — the bound the per-message cap
      cannot give (see its comment for why the product with the message
      count was the wrong pick);
    * **per request, bytes**: at most :data:`MAX_TOTAL_ENCODED_BYTES`
      summed over every block's ``encoded`` payload — §9.2 bounds
      *total* bytes, and a per-block cap alone lets a full request
      carry half a gigabyte (W6r1 P1-2).
    """
    total = 0
    total_bytes = 0
    for index, message in enumerate(messages):
        if len(message.blocks) > MAX_BLOCKS_PER_MESSAGE:
            raise ValueError(
                f"message {index} carries {len(message.blocks)} blocks; "
                f"MAX_BLOCKS_PER_MESSAGE={MAX_BLOCKS_PER_MESSAGE}"
            )
        total += len(message.blocks)
        if message.blocks:
            texts = [
                block.text
                for block in message.blocks
                if block.type == BlockType.TEXT and block.text is not None
            ]
            if message.content != "\n".join(texts):
                raise ValueError(
                    f"message {index}: content is not the '\\n'-join of "
                    "its text blocks — the two views must agree at the "
                    "request boundary"
                )
        for block in message.blocks:
            if block.encoded is not None:
                # BYTES, measured so: len() on a str counts code points,
                # and multibyte content inflates the real payload ~3x
                # over a character count.
                total_bytes += len(block.encoded.encode("utf-8"))
    if total > MAX_BLOCKS_PER_REQUEST:
        raise ValueError(
            f"request carries {total} blocks across {len(messages)} messages; "
            f"MAX_BLOCKS_PER_REQUEST={MAX_BLOCKS_PER_REQUEST}"
        )
    if total_bytes > MAX_TOTAL_ENCODED_BYTES:
        raise ValueError(
            f"request carries {total_bytes} encoded bytes; "
            f"MAX_TOTAL_ENCODED_BYTES={MAX_TOTAL_ENCODED_BYTES}"
        )


class Message(BaseModel):
    """One turn of a conversation.

    **Typed content (§9.1), added as a tail so the legacy shape is the
    default.** ``content`` stays exactly what it always was — the string
    every provider, ``system_prompt`` and ``conversation`` reads — and a
    message constructed without ``blocks`` is byte-for-byte the message
    this class has always produced. ``blocks`` is the *typed view* of the
    same content: when it is present, ``content`` is required to be the
    ``"\\n"``-join of the text blocks' text, so a consumer that reads
    ``content`` (every provider today) and one that reads ``blocks`` (the
    multimodal adapters Wave 6 adds) see the same conversation rather
    than two that can drift apart. Media blocks contribute no text, so a
    media-only message carries ``content=""`` and its substance lives in
    the blocks — the join rule is a consistency *refusal*, not a
    convenience: a mismatch is rejected at construction, before any
    provider or credential path could be reached (§9.2).

    Per-message and per-request block bounds are enforced at
    construction too (see :func:`validate_blocks`); the empty-``blocks``
    legacy serialization is pinned by dropping the field from dumps when
    it is empty, so old fixtures replay byte-identically (§9.4 bullet 1).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    role: Role
    content: str
    blocks: tuple[ContentBlock, ...] = ()
    """The typed content blocks (§9.1). Empty = the legacy string shape."""

    # -- §9.1/§9.2 request-side invariants, at construction ----------------
    #
    # Runs on every construction path (``Message(...)``, ``model_validate``,
    # round-trips) — the earliest layer there is — and never mutates: it
    # only refuses. Per-block closed shapes and per-type bounds are
    # already enforced by :class:`ContentBlock` itself; what belongs here
    # is the *message-level* shape: how many blocks, and that ``content``
    # is the honest join of them.

    def model_post_init(self, __context: object) -> None:
        if not self.blocks:
            return
        if len(self.blocks) > MAX_BLOCKS_PER_MESSAGE:
            raise ValueError(
                f"message carries {len(self.blocks)} blocks; "
                f"MAX_BLOCKS_PER_MESSAGE={MAX_BLOCKS_PER_MESSAGE}"
            )
        texts = [
            block.text
            for block in self.blocks
            if block.type == BlockType.TEXT and block.text is not None
        ]
        joined = "\n".join(texts)
        if self.content != joined:
            raise ValueError(
                "content must be the '\\n'-join of the text blocks' text "
                f"(got {len(self.content)} content chars vs {len(joined)} "
                "joined) — a blocks-carrying message must not say one thing "
                "in content and another in blocks"
            )

    @model_serializer(mode="wrap")
    def _omit_empty_blocks(
        self, handler: Any, info: Any
    ) -> Any:  # pragma: no cover - trivial delegation
        """Serialize ``blocks`` only when the message actually has some.

        The legacy string message *is* the shape every existing fixture,
        provider body and replay file was written against, so a message
        with no blocks must keep dumping to the bytes it always dumped to
        (§9.1 "without changing existing provider behavior"). A message
        that carries blocks serializes them — the field is additive, so
        old readers that never knew it simply ignore it. ``mode="wrap"``
        is the one hook that applies to *nested* serialization too: an
        overridden ``model_dump`` is bypassed by the pydantic core when
        this model is a field of :class:`CompletionRequest`, which would
        make a direct dump and a nested dump disagree.
        """
        data = handler(self)
        if isinstance(data, dict) and not data.get("blocks"):
            data.pop("blocks", None)
        return data

    @property
    def text_blocks(self) -> tuple[ContentBlock, ...]:
        """The text blocks, in order — what ``content`` is the join of.

        The accessor the adapter side (W6b) reads blocks through: it is
        the honest typed view of the text that *is* in ``content``, with
        no re-joining and no recomputing.
        """
        return tuple(block for block in self.blocks if block.type == BlockType.TEXT)

    def ledger_view(self) -> dict[str, Any]:
        """What a ledger/journal event may carry about this message (§9.2).

        The untrusted-content boundary's projection: per-block
        ``block_digest``, type, access class and declared size — the
        identity facts — and **never** raw media, encoded payloads, or
        text beyond what the existing string convention already carries
        (``content`` itself is the caller's decision; this projection
        adds only block-level facts the ledger needs to name content,
        which is what ``ContentBlock.block_digest`` exists for).

        Keys are the closed set a ledger consumer can be written
        against; a blocks-free message returns the empty summary so the
        two shapes are indistinguishable at this boundary, exactly as
        they are indistinguishable in serialization.
        """
        return {
            "block_count": len(self.blocks),
            "blocks": [
                {
                    "block_digest": block.block_digest,
                    "type": block.type,
                    "access": (block.metadata or {}).get("access"),
                    "size": (block.metadata or {}).get("size"),
                }
                for block in self.blocks
            ],
        }

    @classmethod
    def system(cls, content: str) -> Message:
        return cls(role="system", content=content)

    @classmethod
    def user(cls, content: str) -> Message:
        return cls(role="user", content=content)

    @classmethod
    def assistant(cls, content: str) -> Message:
        return cls(role="assistant", content=content)

    @classmethod
    def with_blocks(cls, role: Role, *blocks: ContentBlock) -> Message:
        """A message whose content is derived from its blocks.

        The one construction path that cannot get the join rule wrong:
        the caller supplies the blocks and the content is the honest
        join, so ``content`` and ``blocks`` cannot disagree by
        construction. Media blocks contribute no text, so a media-only
        message reads ``content=""`` here — an honest empty string, not
        a description nobody asked the model to trust.
        """
        texts = [
            b.text for b in blocks if b.type == BlockType.TEXT and b.text is not None
        ]
        return cls(role=role, content="\n".join(texts), blocks=blocks)


class CompletionRequest(BaseModel):
    """One inference request, in provider-neutral form.

    ``temperature`` defaults to ``0.0``. This is an agent runtime whose outputs
    gate filesystem mutations and whose failures are replayed from a ledger;
    sampling variance would make a replay diverge from the run it is supposed to
    reproduce. Callers that genuinely want diversity (plan branch expansion)
    raise it deliberately.

    §9.2 bounds are enforced here, at construction — the earliest layer
    a request passes through and the one that never mutates — via
    :func:`validate_blocks`, so malformed or over-limit block content is
    refused before any provider, credential or network path could be
    reached.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    messages: tuple[Message, ...]
    max_tokens: int = Field(default=1024, gt=0)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    stop: tuple[str, ...] = ()

    json_schema: dict[str, Any] | None = None
    """JSON Schema the response must satisfy. When set, providers use their
    native constrained-decoding path (Ollama ``format``, OpenAI
    ``response_format``, Anthropic tool-call) rather than asking politely."""

    timeout: float | None = None
    """Per-request wall clock. ``None`` defers to the provider's default."""

    def model_post_init(self, __context: object) -> None:
        validate_blocks(self.messages)

    @property
    def system_prompt(self) -> str | None:
        """System messages joined, or ``None``.

        Extracted rather than passed through because the Anthropic Messages API
        takes ``system`` as a *top-level* parameter and rejects ``"system"`` as
        a message role. Doing the split here means every provider agrees on what
        the system prompt is, instead of each one re-deriving it.

        A system turn with empty content — the media-only typed turn —
        contributes nothing, and a system section with no content at
        all is ``None``, the omission shape every provider was built
        against, rather than the empty string Anthropic would send
        as a prompt (W6r1 P2-1).
        """
        parts = [
            m.content
            for m in self.messages
            if m.role == "system" and m.content
        ]
        return "\n\n".join(parts) if parts else None

    @property
    def conversation(self) -> tuple[Message, ...]:
        """Messages with the system turns removed."""
        return tuple(m for m in self.messages if m.role != "system")

    def with_schema(self, schema: dict[str, Any] | None) -> CompletionRequest:
        # Rebuilt, not ``model_copy``-ied: the copy path skips
        # ``model_post_init``, so the block bounds and the join rule
        # would not re-run. Constructing through ``model_validate``
        # re-runs every check on the new request (W6r1 P1-1).
        return self.model_validate(
            {
                **self.model_dump(exclude={"json_schema"}),
                "json_schema": schema,
            }
        )

    def with_messages(self, messages: tuple[Message, ...]) -> CompletionRequest:
        # The same re-validation rule as ``with_schema``: a copy would
        # skip the block bounds and the join rule (W6r1 P1-1).
        return self.model_validate(
            {
                **self.model_dump(exclude={"messages"}),
                "messages": [m.model_dump() for m in messages],
            }
        )


class ToolCall(BaseModel):
    """One structured tool invocation a provider asked the runtime to run.

    The honest form of what the Anthropic adapter renders as opaque text
    today (agent-13 F-13-10: a ``tool_use`` block whose input never reaches
    the caller as data): a typed row the caller can execute or refuse,
    not a string to parse by eye. ``arguments_json`` is validated to parse
    at construction — a tool call whose arguments are not JSON is refused
    by shape here, at the earliest layer, rather than failing in the
    executor's ``json.loads`` where the row's provenance is gone.

    ``id`` and ``name`` are bounded: an unbounded provider string here is
    the same unbounded-prompt risk the request side refuses.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=128)
    arguments_json: str = Field(min_length=2, max_length=65_536)

    def model_post_init(self, __context: object) -> None:
        try:
            parsed = json.loads(self.arguments_json)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"tool call {self.name!r}: arguments_json does not parse "
                f"as JSON ({exc.msg})"
            ) from exc
        if not isinstance(parsed, dict):
            raise ValueError(
                f"tool call {self.name!r}: arguments_json must be a JSON "
                f"object, not {type(parsed).__name__} — arguments are a "
                "named-parameter payload, not any parsed value"
            )


class CompletionResponse(BaseModel):
    """One inference result.

    Token counts are ``0`` when a provider does not report them. That is a
    deliberate under-count rather than an estimate: the observability layer sums
    these into a budget, and a fabricated number would be indistinguishable from
    a measured one at the point where it mattered. The under-count is *the
    wire shape's* honesty bound, not the layer's last word on truth:
    :attr:`usage_reported` distinguishes "the provider said nothing" from a
    measured count without changing this contract's shape, and the honest
    unknown itself lives one seam up — :meth:`TurnUsage.from_response`
    (and :meth:`ModelProvider.complete_structured_with_usage`, which carries
    it) maps the ``0``/``0`` pair to ``None``/``None``, an unknown, so the
    accounting surfaces that must not sum a default as though it were data
    consume usage through those instead.

    **Typed output (§9.3), added as a tail so the text-only response is
    the shape every existing consumer was written against.** ``text``
    stays exactly what it always was; ``output_blocks`` is the typed view
    of the same content when the provider reports it in parts (media
    output blocks carry ``provenance=model_generated``), and
    ``tool_calls`` carries provider-requested tool invocations as data
    (§9.4 bullet 7: round-trip, never flattened into the text). A
    response constructed with neither tail serialises byte-identically
    to the pre-change response — both are omitted when empty, the same
    way :attr:`Message.blocks` is.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str
    model: str
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    finish_reason: str | None = None
    latency_ms: float = Field(default=0.0, ge=0.0)
    provider: str = "unknown"
    output_blocks: tuple[ContentBlock, ...] = ()
    tool_calls: tuple[ToolCall, ...] = ()

    def model_post_init(self, __context: object) -> None:
        """Output media blocks are model-generated (§9.3).

        The response contract says an output media block's provenance
        is ``model_generated`` — a block that came from anywhere else
        is not the model's output wearing the model's name, so it is
        refused here, at the earliest layer the response has.
        """
        for block in self.output_blocks:
            if block.type == BlockType.TEXT:
                continue
            provenance = (block.metadata or {}).get("provenance")
            if provenance != ContentProvenance.MODEL_GENERATED:
                raise ValueError(
                    "output media blocks must carry "
                    f"provenance=model_generated (got {provenance!r})"
                )
    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    @property
    def usage_reported(self) -> bool:
        """Whether the provider reported any token usage for this response.

        The legacy ``complete()`` path's zero-fidelity seam (INV-06 §(b),
        T-307): the ``0``/``0`` pair *together* is this layer's documented
        under-count default — indistinguishable from a measured zero here —
        so any accounting surface that reads the int counts must ask this
        first: a response that reported nothing contributes **unknown
        usage, never a zero**, to whatever it feeds. A zero beside a
        positive count is a real report (``from_response`` keeps it
        verbatim). This is the read-side twin of the write-side rule the
        router's aggregate enforces with ``ProviderUsage.unreported_calls``.
        """
        return self.prompt_tokens > 0 or self.completion_tokens > 0

    @property
    def truncated(self) -> bool:
        """Whether generation stopped because it hit ``max_tokens``.

        Worth checking before parsing: a truncated response is the usual cause
        of "valid-looking JSON that ends mid-object".
        """
        return self.finish_reason in {"length", "max_tokens", "max_output_tokens"}

    def to_payload(self) -> dict[str, Any]:
        """Ledger-safe summary. Excludes the generated text, which can be large.

        The typed tails contribute **counts and digests only** (§9.4
        bullet 8): a tool call's ``arguments_json`` is provider-shaped
        executable content, and an output media block's payload is media
        — neither belongs in a ledger row, which is queryable surface.
        The digests are enough to correlate a row with the payload the
        caller actually received, without carrying it.
        """
        payload: dict[str, Any] = {
            "provider": self.provider,
            "model": self.model,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "finish_reason": self.finish_reason,
            "latency_ms": round(self.latency_ms, 3),
        }
        if self.tool_calls:
            payload["tool_call_count"] = len(self.tool_calls)
            payload["tool_call_names"] = [call.name for call in self.tool_calls]
        if self.output_blocks:
            payload["output_block_count"] = len(self.output_blocks)
            payload["output_block_digests"] = [
                block.block_digest for block in self.output_blocks
            ]
        return payload

    @model_serializer(mode="wrap")
    def _omit_empty_tails(
        self, handler: Any, info: Any
    ) -> Any:  # pragma: no cover - trivial delegation
        """Serialize the typed tails only when the response carries some.

        The text-only response is the shape every existing fixture and
        replay was written against, so a response with neither tail must
        keep dumping to the bytes it always dumped to (§9.4 bullet 1's
        response-side twin).
        """
        data = handler(self)
        if "output_blocks" in data and not data["output_blocks"]:
            del data["output_blocks"]
        if "tool_calls" in data and not data["tool_calls"]:
            del data["tool_calls"]
        return data


class TurnUsage(BaseModel):
    """Provider-reported token usage for one structured call.

    This is the honest form of the numbers :class:`CompletionResponse`
    flattens. A provider that reports nothing leaves both fields ``None``
    — an **unknown**, never a fabricated ``0`` — so a caller that sums
    usage for a spend ceiling can tell "the provider said nothing" apart
    from "the provider said zero". A zero beside a positive count is kept
    verbatim: that is the provider's own report, not the under-count
    default (which is ``0``/``0`` *together*, see :meth:`from_response`).

    The zero/None boundary matters downstream: the recorder's spend
    ceiling estimates cost from reported tokens only, so an unknown must
    contribute nothing rather than a plausible-looking zero.
    """

    model_config = ConfigDict(frozen=True)

    prompt_tokens: int | None = Field(default=None, ge=0)
    """Reported prompt (input) tokens; ``None`` = the provider reported nothing."""

    completion_tokens: int | None = Field(default=None, ge=0)
    """Reported completion (output) tokens; ``None`` = the provider reported nothing."""

    provider: str | None = None
    """Provider selected for this call, when the router can identify it."""

    model: str | None = None
    """Model selected for this call, when the router can identify it."""

    escalated: bool = False
    """Whether the request crossed from the local provider to the frontier tier."""

    @property
    def reported(self) -> bool:
        """Whether the provider reported any usage at all."""
        return self.prompt_tokens is not None or self.completion_tokens is not None

    @property
    def total_tokens(self) -> int | None:
        """The sum when both sides are known; ``None`` when either is unknown."""
        if self.prompt_tokens is None or self.completion_tokens is None:
            return None
        return self.prompt_tokens + self.completion_tokens

    def to_payload(self) -> dict[str, Any]:
        """Ledger-safe summary, ``None``s preserved (an unknown stays unknown)."""
        payload: dict[str, Any] = {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "reported": self.reported,
        }
        if self.provider is not None:
            payload["provider"] = self.provider
        if self.model is not None:
            payload["model"] = self.model
        if self.escalated:
            payload["escalated"] = True
        return payload

    def merge(self, other: TurnUsage | None) -> TurnUsage:
        """The cumulative usage across the attempts of one structured call.

        Structured output can burn repair attempts before one answer
        conforms; every one of those is spend the caller actually paid for,
        so the usage carried to the caller (and from there into a spend
        ceiling) is the **sum over the reported numbers**, never just the
        final attempt's. An attempt whose provider reported nothing
        contributes nothing to the sum — the floor stays a floor, and the
        merge never invents a zero for a side that was never counted.
        """
        if other is None or not other.reported:
            return self
        if not self.reported:
            return other
        prompt = (
            self.prompt_tokens if self.prompt_tokens is not None else 0
        ) + (other.prompt_tokens if other.prompt_tokens is not None else 0)
        completion = (
            self.completion_tokens if self.completion_tokens is not None else 0
        ) + (other.completion_tokens if other.completion_tokens is not None else 0)
        return TurnUsage(prompt_tokens=prompt, completion_tokens=completion)

    @classmethod
    def from_response(cls, response: CompletionResponse) -> TurnUsage:
        """The honest mapping from a :class:`CompletionResponse`.

        ``CompletionResponse``'s counts are ``0`` when the provider reported
        nothing — the provider layer's documented under-count, indistinguishable
        at that layer from a measured zero. At this boundary the ``0``/``0``
        pair maps to the unknown (``None``/``None``): no real prompt generates
        zero prompt tokens, and a fabricated zero here would flow into a spend
        estimate as if it were data. When either count is positive both are
        carried verbatim — a zero beside a positive is the provider's own
        report, not the under-count default.
        """
        if response.prompt_tokens <= 0 and response.completion_tokens <= 0:
            return cls()
        return cls(
            prompt_tokens=response.prompt_tokens,
            completion_tokens=response.completion_tokens,
        )


class StructuredTurn(BaseModel):
    """One structured result plus the usage it cost — the usage surfacing seam.

    ``ModelProvider.complete_structured`` returns a bare ``dict`` and has to
    keep doing so: it is the contract every provider override and every
    caller implements. :meth:`complete_structured_with_usage` is the same
    call with the provider's own usage numbers and routing identity carried
    beside the payload, so a caller can attribute the selected provider/model
    without guessing whether the provider reported token usage. Routing
    identity is separate from `usage`: an absent usage remains an honest
    unknown, never a fabricated zero.

    ``usage`` is ``None`` when the provider reported nothing across *all*
    attempts of the call — the honest unknown, never a fake zero. When it
    is present the counts are cumulative across the repair attempts (see
    :meth:`TurnUsage.merge`): the burned attempts are spend the caller
    paid for even though their answers were discarded.
    """

    model_config = ConfigDict(frozen=True)

    payload: dict[str, Any]
    """The schema-conforming answer — the same value ``complete_structured`` returns."""

    usage: TurnUsage | None = None
    """Cumulative reported usage across the call's attempts; ``None`` = nothing reported."""

    attempts: int = 1
    """How many provider calls the answer took, repair attempts included."""

    provider: str | None = Field(default=None, exclude=True)
    """Selected provider identity, even when the provider reported no token usage."""

    model: str | None = Field(default=None, exclude=True)
    """Selected model identity, kept separate from the token-usage report."""

    escalated: bool = Field(default=False, exclude=True)
    """Whether this structured call was served after escalation."""


# ---------------------------------------------------------------------------
# JSON Schema — a deliberate subset
#
# `jsonschema` is not a dependency and is not being added: the core dependency
# list is kept small on purpose (see pyproject), and the schemas this runtime
# emits are ones it also authors. The supported keyword set below covers every
# construct a skill contract or a planner output actually uses. Anything
# unrecognised is *ignored*, never guessed at — a validator that invents
# semantics for a keyword it does not implement is worse than one that admits
# the gap, because the caller cannot tell which happened.
# ---------------------------------------------------------------------------

_TYPE_CHECKS: Final[dict[str, Any]] = {
    "string": lambda v: isinstance(v, str),
    # bool is a subclass of int in Python, so `isinstance(True, int)` is True.
    # Left unguarded, `{"type": "integer"}` would happily accept `true`.
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "null": lambda v: v is None,
}


def _json_equal(a: Any, b: Any) -> bool:
    """JSON Schema equality: type-strict at the bool boundary, recursive.

    ``1`` and ``true`` are different JSON values, but Python's ``==`` calls
    them equal — so without this comparator ``{"const": 1}`` is satisfied by
    ``true`` (and vice versa), and ``1 in [True]`` slips past ``enum`` too.
    Numbers are one JSON type, so ``1`` and ``1.0`` stay equal; containers
    recurse so ``[1]`` cannot equal ``[True]``. Same semantics as
    ``paa.validation.schema_validator.json_equal`` (kept local so the models
    layer stays import-light).
    """
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    if isinstance(a, dict):
        if not isinstance(b, dict) or a.keys() != b.keys():
            return False
        return all(_json_equal(a[key], b[key]) for key in a)
    if isinstance(a, (list, tuple)):
        if not isinstance(b, (list, tuple)) or len(a) != len(b):
            return False
        return all(_json_equal(x, y) for x, y in zip(a, b, strict=False))
    return bool(a == b)


def validate_against_schema(
    instance: Any, schema: dict[str, Any], *, path: str = "$"
) -> list[str]:
    """Validate ``instance`` against ``schema``. Returns human-readable errors.

    Returns a *list* rather than raising so that a retry prompt can quote every
    problem at once. Feeding a model one error at a time makes it fix that one
    and break another; showing all of them converges in a single retry far more
    often.

    **A malformed keyword in ``schema`` is a schema error, and it is raised —
    as :class:`MalformedSchemaError`, never as a ``TypeError``.** The list
    above is for the problems with the *instance*: a retry can fix those,
    because the model can produce a different answer. A schema whose
    ``minLength`` is a string is a different thing — a broken contract that no
    amount of retrying can repair, and one that a validator must not paper
    over by dropping the constraint and answering "valid" against a schema
    nobody wrote. So the two are kept apart: the instance's problems are
    returned, and the schema's are raised.

    Supported: ``type`` (single or list), ``enum``, ``const``, ``properties``,
    ``required``, ``additionalProperties`` (boolean form), ``items``,
    ``prefixItems``, ``additionalItems`` (it constrains the items at or
    beyond ``prefixItems`` that ``items`` does not),
    ``minItems``/``maxItems``, ``minLength``/``maxLength``,
    ``minimum``/``maximum``, ``anyOf``/``oneOf``/``allOf`` — and, anywhere a
    schema is expected, the two boolean schemas: ``true`` accepts every value
    and ``false`` refuses every one. Everything else is ignored; see the
    module comment above.
    """
    if defects := _malformed_keywords(schema):
        raise MalformedSchemaError(
            "the schema carries a keyword whose value cannot be used",
            malformed_keywords=defects,
        )
    return _validate_against_schema(instance, schema, path=path)


def _validate_against_schema(
    instance: Any, schema: dict[str, Any] | bool, *, path: str = "$"
) -> list[str]:
    """The recursive half of :func:`validate_against_schema`.

    It does not re-check the schema's shape: the shape is a property of the
    schema, and the entry point has already walked the whole tree once.
    """
    errors: list[str] = []
    # A boolean schema is legal JSON Schema and it carries the half of the
    # language that decides *rejection*: ``false`` refuses every value. The
    # check has to come before the shape guard below, because
    # ``isinstance(False, dict)`` is False — a shape guard ahead of it would
    # swallow the forbidding schema on its way out and accept the very value
    # the schema exists to reject. The sibling validators
    # (:mod:`paa.skills.contracts`, :mod:`paa.validation.schema_validator`)
    # state the same rule in the same words.
    if schema is False:
        errors.append(f"{path}: schema forbids any value here")
        return errors
    if not isinstance(schema, dict) or not schema:
        # A boolean ``true`` schema accepts anything, and a node that is
        # neither a mapping nor a boolean is not ours to interpret.
        return errors

    declared = schema.get("type")
    if declared is not None:
        options = declared if isinstance(declared, list) else [declared]
        if not any(_TYPE_CHECKS.get(name, lambda _: True)(instance) for name in options):
            actual = "null" if instance is None else type(instance).__name__
            errors.append(f"{path}: expected type {'|'.join(options)}, got {actual}")
            # A type mismatch invalidates every other keyword at this level, and
            # continuing would emit a cascade of derived noise.
            return errors

    if "const" in schema and not _json_equal(instance, schema["const"]):
        errors.append(f"{path}: expected the constant {schema['const']!r}, got {instance!r}")

    if (allowed := schema.get("enum")) is not None and not any(
        _json_equal(instance, item) for item in allowed
    ):
        errors.append(f"{path}: {instance!r} is not one of {allowed!r}")

    for keyword in ("allOf", "anyOf", "oneOf"):
        if (branches := schema.get(keyword)) is not None:
            errors.extend(_validate_combinator(instance, branches, keyword, path))

    if isinstance(instance, dict):
        errors.extend(_validate_object(instance, schema, path))
    elif isinstance(instance, list):
        errors.extend(_validate_array(instance, schema, path))
    elif isinstance(instance, str):
        errors.extend(_validate_string(instance, schema, path))
    elif isinstance(instance, (int, float)) and not isinstance(instance, bool):
        errors.extend(_validate_number(instance, schema, path))

    return errors


def _validate_combinator(
    instance: Any, branches: Any, keyword: str, path: str
) -> list[str]:
    if not isinstance(branches, list):
        return []
    # Every branch counts, the boolean ones included: the shape walk has
    # already guaranteed each element is a schema, and filtering the
    # booleans out here made ``anyOf: [false]`` — a schema that permits
    # nothing — validate everything, because the branch was dropped rather
    # than checked.
    results = [_validate_against_schema(instance, b, path=path) for b in branches]
    # No short-circuit on an empty branch list: an empty combinator is the
    # degenerate case of ``anyOf: [false]`` — a schema that permits nothing —
    # and reading "no results" as "no errors" made ``anyOf: []`` validate
    # everything while the runtime gate rejects the same schema. Falling
    # through gives ``anyOf: []`` "matched none of the 0 anyOf branches" and
    # ``oneOf: []`` "matched 0 oneOf branches, expected exactly 1" — both
    # reject every instance — while ``allOf: []`` (all zero branches pass)
    # still accepts, exactly the gate's verdicts.
    passing = sum(1 for r in results if not r)
    if keyword == "allOf" and passing != len(results):
        return [e for r in results for e in r]
    if keyword == "anyOf" and passing == 0:
        return [f"{path}: matched none of the {len(results)} anyOf branches"]
    if keyword == "oneOf" and passing != 1:
        return [f"{path}: matched {passing} oneOf branches, expected exactly 1"]
    return []


def _validate_object(instance: dict[str, Any], schema: dict[str, Any], path: str) -> list[str]:
    errors: list[str] = []
    properties = schema.get("properties") or {}

    for name in schema.get("required") or []:
        if name not in instance:
            errors.append(f"{path}: missing required property {name!r}")

    # No ``and properties`` guard: with no declared properties, *every* key
    # is an additional one, and the only object that satisfies the schema is
    # the empty one. Skipping the check when ``properties`` was empty made
    # ``{"additionalProperties": false}`` accept any object at all.
    if schema.get("additionalProperties") is False:
        for name in instance:
            if name not in properties:
                errors.append(f"{path}: unexpected property {name!r}")

    for name, sub_schema in properties.items():
        # No ``isinstance(sub_schema, dict)`` guard either: a boolean
        # property schema is a schema — ``false`` refuses the value, ``true``
        # accepts it — and the recursive half is where that is decided.
        if name in instance:
            errors.extend(
                _validate_against_schema(instance[name], sub_schema, path=f"{path}.{name}")
            )
    return errors


def _validate_array(instance: list[Any], schema: dict[str, Any], path: str) -> list[str]:
    errors: list[str] = []
    if (minimum := schema.get("minItems")) is not None and len(instance) < minimum:
        errors.append(f"{path}: expected at least {minimum} items, got {len(instance)}")
    if (maximum := schema.get("maxItems")) is not None and len(instance) > maximum:
        errors.append(f"{path}: expected at most {maximum} items, got {len(instance)}")

    prefix = schema.get("prefixItems")
    prefix = prefix if isinstance(prefix, list) else []
    for index, sub_schema in enumerate(prefix):
        if index < len(instance):
            errors.extend(
                _validate_against_schema(instance[index], sub_schema, path=f"{path}[{index}]")
            )

    # "Is there an item schema", not "is it a mapping": a boolean ``items``
    # schema is a schema, and ``items: false`` forbids every item it covers.
    # It covers the items beyond the positional prefix — all of them when
    # there is no prefix — which is the 2020-12 reading of the keyword.
    if (item_schema := schema.get("items")) is not None:
        for index in range(len(prefix), len(instance)):
            errors.extend(
                _validate_against_schema(instance[index], item_schema, path=f"{path}[{index}]")
            )
    elif (additional := schema.get("additionalItems")) is not None:
        # ``additionalItems`` is the array-side sibling of
        # ``additionalProperties``: it constrains the items the schema does
        # not account for — those at or beyond ``prefixItems`` — and it has
        # nothing to add where ``items`` already governs them, which is
        # draft-07's own rule for the keyword. The keyword carries no entry
        # in the shared shape table, so a value that is not a schema is
        # ignored rather than guessed at.
        for index in range(len(prefix), len(instance)):
            errors.extend(
                _validate_against_schema(instance[index], additional, path=f"{path}[{index}]")
            )
    return errors


def _validate_string(instance: str, schema: dict[str, Any], path: str) -> list[str]:
    errors: list[str] = []
    if (minimum := schema.get("minLength")) is not None and len(instance) < minimum:
        errors.append(f"{path}: shorter than minLength {minimum}")
    if (maximum := schema.get("maxLength")) is not None and len(instance) > maximum:
        errors.append(f"{path}: longer than maxLength {maximum}")
    return errors


def _validate_number(instance: float, schema: dict[str, Any], path: str) -> list[str]:
    errors: list[str] = []
    if (minimum := schema.get("minimum")) is not None and instance < minimum:
        errors.append(f"{path}: {instance} is below minimum {minimum}")
    if (maximum := schema.get("maximum")) is not None and instance > maximum:
        errors.append(f"{path}: {instance} is above maximum {maximum}")
    return errors


def minimal_instance_for_schema(schema: dict[str, Any], *, name: str | None = None) -> Any:
    """Build the smallest value that satisfies ``schema``.

    Used by :class:`~paa.models.echo_provider.EchoProvider` to honour a schema
    offline, and by the retry path as a shape hint. The output is *valid*, not
    *meaningful* — every string is a placeholder.

    When ``required`` is present only those properties are emitted, which is
    the literal minimum. When it is absent, ``{}`` would technically satisfy
    the schema but would make the echo provider useless as a stand-in, so every
    declared property is filled instead. Extra declared properties never
    invalidate an object, so both branches are correct. A property whose
    schema is ``false`` is never emitted at all: nothing can satisfy it, so
    the smallest valid instance is the one that leaves it out.

    **A malformed keyword in ``schema`` is raised as
    :class:`MalformedSchemaError`,** for the same reason
    :func:`validate_against_schema` raises it: the keyword's own value says
    what the smallest value is (``int(schema["minItems"])`` for an array,
    ``len(value) >= schema["minLength"]`` for a string), and a value of the
    wrong shape cannot be read as one. It used to be a ``ValueError`` out of
    ``int()`` or a ``TypeError`` out of a slice.
    """
    if defects := _malformed_keywords(schema):
        raise MalformedSchemaError(
            "the schema carries a keyword whose value cannot be used",
            malformed_keywords=defects,
        )
    return _minimal_instance_for_schema(schema, name=name)


def _minimal_instance_for_schema(schema: dict[str, Any], *, name: str | None = None) -> Any:
    """The recursive half of :func:`minimal_instance_for_schema`.

    It does not re-check the schema's shape: the shape is a property of the
    schema, and the entry point has already walked the whole tree once.
    """
    if not isinstance(schema, dict) or not schema:
        return {}

    if "const" in schema:
        return schema["const"]
    if (allowed := schema.get("enum")):
        return allowed[0]
    for keyword in ("anyOf", "oneOf", "allOf"):
        branches = schema.get(keyword)
        if not isinstance(branches, list):
            continue
        # The first *dict* branch, not the first branch: a leading ``false``
        # can never be satisfied and a leading ``true`` constrains nothing,
        # so the smallest instance comes from the first branch that says
        # something. Skipping past the booleans used to drop the caller's
        # only satisfiable alternative and fall through to a default string.
        for branch in branches:
            if isinstance(branch, dict):
                return _minimal_instance_for_schema(branch, name=name)

    declared = schema.get("type")
    if isinstance(declared, list):
        declared = declared[0] if declared else None
    if declared is None:
        declared = "object" if "properties" in schema else "string"

    if declared == "object":
        properties = schema.get("properties") or {}
        required = schema.get("required")
        wanted = list(required) if required else list(properties)
        # A ``false`` property schema forbids the key's value outright, so the
        # key is left out — emitting a placeholder for it was the builder's
        # own copy of the dropped-constraint bug this module's validator half
        # carries the fix for.
        return {
            key: _minimal_instance_for_schema(properties.get(key) or {}, name=key)
            for key in wanted
            if properties.get(key) is not False
        }
    if declared == "array":
        prefix = schema.get("prefixItems")
        prefix = prefix if isinstance(prefix, list) else []
        # The schema for the items beyond the positional prefix: ``items``
        # where it is present, else ``additionalItems`` (draft-07's name for
        # the same role), else the empty schema.
        tail = schema.get("items")
        if tail is None:
            tail = schema.get("additionalItems")
        if not isinstance(tail, (dict, bool)):
            tail = {}
        items: list[Any] = []
        # One item per positional schema — a stand-in that omits every
        # declared position is useless — then as many more as ``minItems``
        # demands, stopping where a ``false`` schema forbids the next item.
        while len(items) < max(len(prefix), int(schema.get("minItems") or 0)):
            index = len(items)
            sub = prefix[index] if index < len(prefix) else tail
            if sub is False:
                break
            items.append(_minimal_instance_for_schema(sub if isinstance(sub, dict) else {}))
        return items
    if declared == "integer":
        # Ceil, not truncate: a fractional ``minimum`` (``1.5``) must yield the
        # smallest integer that actually satisfies the bound (``2``) — an
        # ``int()`` truncation would emit an instance below the minimum and
        # fail the very validation this builder feeds. Ceil is the identity on
        # integer minimums, so the pinned integral cases are unchanged.
        return math.ceil(schema.get("minimum") or 0)
    if declared == "number":
        return float(schema.get("minimum") or 0.0)
    if declared == "boolean":
        return False
    if declared == "null":
        return None

    value = name or "echo"
    minimum = int(schema.get("minLength") or 0)
    while len(value) < minimum:
        value += "x"
    maximum = schema.get("maxLength")
    return value[:maximum] if maximum is not None else value


# ---------------------------------------------------------------------------
# JSON extraction
# ---------------------------------------------------------------------------

_FENCE_RE: Final[re.Pattern[str]] = re.compile(
    r"```(?:json)?\s*(?P<body>.*?)```", re.DOTALL | re.IGNORECASE
)


def extract_json_object(text: str) -> Any:
    """Pull a JSON value out of a model response.

    Small models wrap JSON in markdown fences or prefix it with "Here is the
    JSON:" no matter how firmly the prompt says not to. Refusing those responses
    would burn a retry (and eventually an escalation) on a formatting habit
    rather than a reasoning failure, so three strategies are tried in order of
    decreasing confidence: parse the whole string, parse the contents of a
    fenced block, then parse the outermost balanced ``{}``/``[]`` span.

    Raises :class:`ValueError` when none of them yield JSON.
    """
    stripped = text.strip()
    if not stripped:
        raise ValueError("response was empty")

    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass

    if (fenced := _FENCE_RE.search(stripped)) is not None:
        try:
            return json.loads(fenced.group("body").strip())
        except json.JSONDecodeError:
            pass

    for opener, closer in (("{", "}"), ("[", "]")):
        start = stripped.find(opener)
        end = stripped.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(stripped[start : end + 1])
            except json.JSONDecodeError:
                continue

    raise ValueError("no parseable JSON value found in the response")


# ---------------------------------------------------------------------------
# Provider contract
# ---------------------------------------------------------------------------


class ModelProvider(abc.ABC):
    """Contract for anything that can turn a prompt into text.

    Implementations must be safe to call concurrently — the router fans several
    requests at one provider under a semaphore — and must hold no per-request
    state on the instance.
    """

    def __init__(self, *, max_retries: int = 2) -> None:
        self._max_retries = max(0, int(max_retries))

    @property
    @abc.abstractmethod
    def name(self) -> str:
        """Stable identifier written into ledger payloads (``"ollama"``, ...)."""

    @property
    @abc.abstractmethod
    def tier(self) -> ModelTier:
        """Capability class. Must be honest — the router's privacy decision
        (does this call leave the machine?) is made from it."""

    @property
    @abc.abstractmethod
    def model(self) -> str:
        """Model identifier this provider is configured to call."""

    @property
    def max_retries(self) -> int:
        """Structured-output repair attempts before giving up."""
        return self._max_retries

    @abc.abstractmethod
    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        """Generate a completion.

        Raises :class:`ModelUnavailableError` when the provider could not serve
        the request at all. Must not raise for a *poor* answer — that is the
        caller's judgement to make.
        """

    @abc.abstractmethod
    async def healthcheck(self) -> bool:
        """Whether this provider can serve work *right now*.

        Must never raise. Startup wiring and ``paa doctor`` both call it to
        choose between providers, and a healthcheck that throws would take down
        provider selection itself — the exact moment a truthful ``False`` is
        most useful.
        """

    async def complete_structured(
        self, request: CompletionRequest, schema: dict[str, Any]
    ) -> dict[str, Any]:
        """Generate a completion that conforms to ``schema``.

        The generic implementation: ask with the schema attached (so the
        provider's own constrained-decoding path engages), parse, validate, and
        on failure re-ask with the errors quoted back. Up to
        :attr:`max_retries` repairs, then :class:`StructuredOutputError`.

        Providers with a stronger native mechanism override this —
        :class:`~paa.models.anthropic_provider.AnthropicProvider` uses a forced
        tool call, which conforms far more reliably than any amount of asking.

        Validation is *not* skipped when a provider claims constrained
        decoding. Every one of them is best-effort in practice, and an unchecked
        claim is exactly the failure this method exists to stop.

        **A malformed schema is refused before the provider is called**, as
        :class:`MalformedSchemaError`. The schema is the caller's, it is
        broken, and no answer can satisfy it — so a retry would not help, and
        asking a frontier model to satisfy it would carry a broken contract
        off the machine and record an escalation that never happened.

        The refusal itself is :func:`refuse_malformed_schema`, so an override
        of this method applies the **same** rule rather than a second copy of
        it.

        This method returns the payload only, exactly as it always has — the
        dict contract every override and caller implements. The same call
        with the provider's usage carried beside the answer is
        :meth:`complete_structured_with_usage`, which is what this method
        delegates to; an override that replaces *this* method keeps working
        but its usage stays unsurfaced, which is the honest under-count the
        module has always reported rather than a guessed number.
        """
        turn = await self.complete_structured_with_usage(request, schema)
        return turn.payload

    async def complete_structured_with_usage(
        self, request: CompletionRequest, schema: dict[str, Any]
    ) -> StructuredTurn:
        """As :meth:`complete_structured`, carrying the provider's usage.

        The parse-validate-repair loop is the same one the payload-only
        method has always run; the difference is that every attempt's
        ``CompletionResponse`` is read into a :class:`TurnUsage` before it is
        discarded, and the *cumulative* reported usage rides the returned
        :class:`StructuredTurn` beside the schema-conforming answer. The
        burned repair attempts are spend the caller paid for even though
        their answers were thrown away, so the ceiling that estimates from
        this number must see them.

        ``StructuredTurn.usage`` is ``None`` when no attempt reported any
        usage — an unknown stays unknown. Overrides that replace
        :meth:`complete_structured` alone (the Anthropic provider's forced
        tool call used to be one) keep working unchanged, but their usage
        stays unsurfaced; this module's own overrides implement *this*
        method, which is the contract the router's per-call accounting
        reads.
        """
        refuse_malformed_schema(schema, provider=self.name)

        attempt_request = request.with_schema(schema)
        errors: list[str] = []
        raw = ""
        cumulative = TurnUsage()

        for attempt in range(self.max_retries + 1):
            if attempt > 0:
                attempt_request = _repair_request(attempt_request, raw, errors)

            response = await self.complete(attempt_request)
            raw = response.text
            cumulative = cumulative.merge(TurnUsage.from_response(response))
            try:
                candidate = extract_json_object(raw)
            except ValueError as exc:
                errors = [str(exc)]
                log.debug(
                    "model.structured_parse_failed",
                    provider=self.name,
                    attempt=attempt,
                    error=str(exc),
                )
                continue

            errors = validate_against_schema(candidate, schema)
            if not errors:
                usage = cumulative if cumulative.reported else None
                return StructuredTurn(
                    payload=candidate if isinstance(candidate, dict) else {"value": candidate},
                    usage=usage,
                    attempts=attempt + 1,
                )

            log.debug(
                "model.structured_invalid",
                provider=self.name,
                attempt=attempt,
                error_count=len(errors),
            )

        raise StructuredOutputError(
            "provider could not produce output conforming to the schema",
            provider=self.name,
            schema_errors=errors,
            attempts=self.max_retries + 1,
            raw_excerpt=raw,
        )

    async def stream(self, request: CompletionRequest) -> AsyncIterator[str]:
        """Yield the completion as a sequence of text deltas.

        The default implementation is non-streaming: it awaits
        :meth:`complete` and yields the whole body as one chunk. This keeps
        ``stream`` callable on *every* provider — including
        :class:`~paa.models.echo_provider.EchoProvider` and any backend whose
        server does not support incremental delivery — so a caller can write to
        the streaming contract without branching on provider capability.

        Providers backed by a token-streaming endpoint override this to yield
        real deltas as they arrive; the neutral contract is only that the
        concatenation of the chunks equals the completion text. Errors surface
        exactly as in :meth:`complete` — :class:`ModelUnavailableError` for a
        provider that could not answer at all.
        """
        response = await self.complete(request)
        if response.text:
            yield response.text

    def describe(self) -> dict[str, Any]:
        """Provider identity for the ledger and ``paa doctor``."""
        return {
            "provider": self.name,
            "model": self.model,
            "tier": self.tier.name,
            "leaves_machine": self.tier >= ModelTier.FRONTIER,
        }

    def __repr__(self) -> str:
        return f"{type(self).__name__}(model={self.model!r}, tier={self.tier.name})"


def _repair_request(
    request: CompletionRequest, raw: str, errors: list[str]
) -> CompletionRequest:
    """Append the failed generation and its errors as a repair turn.

    Showing the model its own bad output alongside the specific complaints is
    markedly more effective than re-sending the original prompt, which mostly
    reproduces the same mistake. The excerpt is capped so a runaway generation
    cannot blow the context window on the retry.
    """
    complaint = "\n".join(f"- {e}" for e in errors[:10]) or "- output was not valid JSON"
    return request.with_messages(
        (
            *request.messages,
            Message.assistant(raw[:2000]),
            Message.user(
                "That response did not satisfy the required JSON schema:\n"
                f"{complaint}\n\n"
                "Reply with the corrected JSON object only. No prose, no markdown fences."
            ),
        )
    )
