"""Adapter-side seam for typed content blocks (interop spec §9.3/§9.4).

Workstream 5's adapter contract, stated once for every provider: **an
adapter declares which block types it accepts and produces, and the shared
layer refuses — before credential release or network I/O — any request
whose messages carry a block type the adapter never declared.**

Three pieces live here, and none of them knows a provider dialect:

* :class:`AdapterBlockDeclaration` — the frozen declaration read off an
  adapter's class-level ``ACCEPTS_INPUT_BLOCKS`` / ``PRODUCES_OUTPUT_BLOCKS``
  sets (§9.3 bullet 1: adapters declare honestly — v1 every adapter
  serialises text and nothing else, and *that* is the declaration, not a
  wish list).
* :func:`request_block_types` — the block types a request's messages
  carry, read off the request-side ``Message.blocks`` tail field.
* :func:`validate_blocks_for_adapter` — the §9.2/§9.3 refusal: a request
  with an undeclared block type raises :class:`BlocksUnsupportedError`,
  whose ``refusal_code`` is :data:`~paa.models.negotiation.
  MODALITY_UNSUPPORTED` — the code Wave 5 pre-defined for exactly this
  seam. The refusal never strips the block and sends a text-only request
  (§8.3: no silent strip-to-text path).

**The wiring point.** Every adapter calls
:func:`validate_blocks_for_adapter` as the **first** statement of its
``complete`` — before ``_api_key()`` (§9.2: no credential release) and
before any HTTP client is touched (§9.4 bullet 3: refused before the HTTP
request is sent). The error is deliberately neither
:class:`~paa.models.base.ModelUnavailableError` (that class means "try
another tier" and the router escalates on it) nor a bare ``ValueError``:
it is a typed :class:`~paa.core.errors.PaaError` the router propagates
to the caller as a policy refusal, exactly as
:class:`~paa.models.base.MalformedSchemaError` and
:class:`~paa.models.negotiation.NegotiationRefusedError` travel — a
request the adapter refused is not a provider failure, so nothing is
escalated and no crossing is recorded.

**Conversion isolation (§9.3 bullet 3).** The per-adapter
``blocks_to_provider_payload(blocks, media_type)`` seam is *not* defined
here: each provider owns its own dialect (the Messages-API content
parts, the chat-completions parts, Gemini ``parts``, Ollama's plain
content string), and the shared layer must never learn a provider
dialect. The seam's contract is only: *serialise the blocks into this
provider's payload fragment, or return ``None`` when the adapter cannot
honestly serialise them* — and a type the adapter converts is a type it
must declare, which is the invariant :func:`declaration_gaps`-style
tests in ``tests/models/test_adapter_blocks.py`` pin.

Dependency (Wave 6 request side): ``Message.blocks`` is the optional
typed-content tail field being added to
:class:`paa.models.base.Message` by the parallel request-side
implementer. This module reads it as ``getattr(message, "blocks", ())``
so the adapter side lands whether or not that field has merged yet; the
moment it exists, every adapter's validation sees the blocks with no
further change here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from paa.core.errors import PaaError
from paa.models.base import redact
from paa.models.content import BLOCK_TYPES, BlockType
from paa.models.negotiation import MODALITY_UNSUPPORTED

if TYPE_CHECKING:
    from paa.models.base import CompletionRequest

__all__ = [
    "AdapterBlockDeclaration",
    "BlocksUnsupportedError",
    "request_block_types",
    "validate_blocks_for_adapter",
]

#: Most block types a refusal diagnostic enumerates. The vocabulary is
#: closed (five types), so the bound is a guard against a future
#: vocabulary growing without the diagnostic growing with it.
_MAX_NAMED_TYPES: Final[int] = 8


def request_block_types(request: CompletionRequest) -> frozenset[str]:
    """The block types ``request``'s messages carry, as a closed set.

    Reads ``Message.blocks`` through ``getattr`` with a ``()`` default —
    the request-side tail field is a Wave 6 parallel deliverable, and
    the adapter side must refuse correctly the moment it lands without
    depending on its merge order. A message with no ``blocks`` attribute
    carries only its legacy string content, which is text by
    construction (§9.1: the legacy string maps to a single text block),
    so it contributes nothing to the refusal set.
    """
    types: set[str] = set()
    for message in request.messages:
        # DEPENDENCY (wave6 request side, W6a): ``Message.blocks`` is the
        # optional tuple[ContentBlock, ...] tail field on Message. Until
        # it lands, messages carry no blocks and this returns an empty
        # set — the adapters' text-only declarations then refuse nothing,
        # which is exactly the pre-change behaviour.
        for block in getattr(message, "blocks", ()):
            types.add(block.type)
    return frozenset(types)


@dataclass(frozen=True, slots=True)
class AdapterBlockDeclaration:
    """One adapter's honest accepted/produced block-type sets (§9.3).

    ``accepts_input_blocks`` is what the adapter's request-building code
    can genuinely serialise **today** — for v1 that is text alone on
    every adapter, and declaring image support without the
    serialisation code would be a capability claim the §8.2 closing rule
    refuses on the descriptor side and this seam refuses on the adapter
    side. ``produces_output_blocks`` is what the adapter's response code
    can emit as a typed block; v1 adapters report text in
    :attr:`CompletionResponse.text` and produce no generated media.
    """

    accepts_input_blocks: frozenset[str]
    produces_output_blocks: frozenset[str]

    def __post_init__(self) -> None:
        for name, declared in (
            ("accepts_input_blocks", self.accepts_input_blocks),
            ("produces_output_blocks", self.produces_output_blocks),
        ):
            unknown = set(declared) - BLOCK_TYPES
            if unknown:
                raise ValueError(
                    f"{name}: {sorted(unknown)} are not block types "
                    f"(vocabulary: {sorted(BLOCK_TYPES)})"
                )

    @classmethod
    def from_adapter(cls, adapter: Any) -> AdapterBlockDeclaration:
        """Read the declaration off an adapter class or instance.

        The attributes are class-level constants on the provider
        (``ACCEPTS_INPUT_BLOCKS`` / ``PRODUCES_OUTPUT_BLOCKS``); a missing
        attribute is a :class:`TypeError`, not an empty declaration — an
        adapter that forgot to declare supports nothing only by saying so.
        """
        try:
            return cls(
                accepts_input_blocks=frozenset(adapter.ACCEPTS_INPUT_BLOCKS),
                produces_output_blocks=frozenset(adapter.PRODUCES_OUTPUT_BLOCKS),
            )
        except AttributeError as exc:
            raise TypeError(
                f"{type(adapter).__name__}: adapters must declare "
                "ACCEPTS_INPUT_BLOCKS and PRODUCES_OUTPUT_BLOCKS (spec 9.3)"
            ) from exc

    def to_payload(self) -> dict[str, Any]:
        """Closed, bounded payload for decision records."""
        return {
            "accepts_input_blocks": sorted(self.accepts_input_blocks),
            "produces_output_blocks": sorted(self.produces_output_blocks),
        }


class BlocksUnsupportedError(PaaError):
    """A request carries a block type this adapter never declared.

    The typed refusal behind §9.4 bullet 3 ("a provider that does not
    support a block is refused before the HTTP request is sent") and the
    §8.3 no-silent-strip rule. ``refusal_code`` is
    :data:`~paa.models.negotiation.MODALITY_UNSUPPORTED` — the code Wave
    5 pre-defined in the negotiation module for exactly this seam — so a
    caller that journals refusals dispatches adapter-side and
    routing-side modality refusals on one stable code.

    The message names the *block types* and the adapter's declared set —
    requirement names, never request content — and is scrubbed through
    :func:`~paa.models.base.redact` anyway, because the guarantee belongs
    at the construction boundary (§8.5 bullet 7).
    """

    def __init__(
        self,
        *,
        provider: str,
        unsupported: frozenset[str],
        accepts: frozenset[str],
    ) -> None:
        named = sorted(unsupported)[:_MAX_NAMED_TYPES]
        super().__init__(
            redact(
                f"the request carries block types the provider does not "
                f"accept: {', '.join(named)} (accepts: "
                f"{', '.join(sorted(accepts)) or 'nothing'})"
            ),
            provider=provider,
            refusal_code=MODALITY_UNSUPPORTED,
            unsupported_blocks=named,
            accepts_input_blocks=sorted(accepts)[:_MAX_NAMED_TYPES],
        )
        self.refusal_code = MODALITY_UNSUPPORTED
        self.unsupported_blocks = tuple(named)


def validate_blocks_for_adapter(
    request: CompletionRequest, declaration: AdapterBlockDeclaration
) -> None:
    """Refuse a request whose blocks the adapter never declared. No-op otherwise.

    §9.2's "before credential release or network I/O" is a *call-site*
    property: every adapter invokes this as the first statement of its
    ``complete``, ahead of its credential lookup and its HTTP client,
    so the refusal fires at request-validation time — the tests prove it
    by handing the adapter a recording fake client and asserting the
    fake was never called.

    A request whose messages carry only text blocks (or no blocks at
    all) validates on every adapter: text is the one type all five
    adapters honestly serialise today, through the unchanged
    ``Message.content`` path — the §9.4 bullet 1 compatibility pin.

    The provider's name is deliberately not taken here:
    :class:`BlocksUnsupportedError` carries it, and the only honest
    source is the adapter itself, so callers use
    :func:`validate_request_blocks` — a refusal constructed without a
    provider name would journal an unattributable decision.
    """
    unsupported = request_block_types(request) - declaration.accepts_input_blocks
    if unsupported:
        raise BlocksUnsupportedError(
            provider=declaration_missing_provider(declaration),
            unsupported=unsupported,
            accepts=declaration.accepts_input_blocks,
        )


def validate_request_blocks(request: CompletionRequest, adapter: Any) -> None:
    """Resolve ``adapter``'s declaration, then validate ``request`` against it.

    The one-liner every adapter's ``complete`` opens with — kept here so
    the wiring point is one implementation, not five copies that can
    drift. The provider's name rides the refusal, which is the one part
    the shared layer cannot know from a declaration alone.
    """
    declaration = AdapterBlockDeclaration.from_adapter(adapter)
    unsupported = request_block_types(request) - declaration.accepts_input_blocks
    if unsupported:
        raise BlocksUnsupportedError(
            provider=str(getattr(adapter, "name", type(adapter).__name__)),
            unsupported=unsupported,
            accepts=declaration.accepts_input_blocks,
        )


def declaration_missing_provider(
    declaration: AdapterBlockDeclaration,
) -> str:
    """The name a declaration-only refusal is attributed to.

    A bare declaration carries no provider identity, so the refusal is
    attributed to the declaration's own shape rather than silently to an
    empty name — the diagnostic still names the declared sets, which is
    what the caller needs to route the refusal.
    """
    return "undeclared-adapter"


def text_blocks_only(request: CompletionRequest) -> bool:
    """Whether every block on ``request`` is a text block (or none are).

    The v1 compatibility predicate: an all-text blocks message is the
    typed view of the legacy string content, and every adapter's
    existing serialisation path already carries it byte-identically.
    """
    return request_block_types(request) <= {BlockType.TEXT}
