"""Capability negotiation between a typed request and provider descriptors.

This is interop spec §8.3 ("Negotiation and routing",
``docs/plans/archive/2026-12-19-interop-platform-completion-spec.md``) made
executable on top of the frozen §8.2 descriptor contract
(:mod:`paa.models.provider_descriptor`). Before selecting a provider the
runtime derives required capabilities from the typed request, the caller,
the mandate, the privacy policy and the budget; filters candidates
deterministically; and only then hands the survivors to the routing
policy (:mod:`paa.models.router`) so local-first and the explicit
escalation rules pick **among** candidates negotiation proved eligible —
the policy order is unchanged, it is just never handed a candidate that
cannot serve the request.

The one rule everything here is built from is the §8.2 closing rule read
as routing policy: **only statically-verified or live-probed facts are
routing-eligible**. :meth:`ProviderDescriptor.trusted_supports` already
returns ``False`` for ``declared`` and ``assumed`` facts even when their
value is ``True``; :func:`negotiate` consumes exactly that method, so a
provider that merely declares a capability is refused with the gap
named — never selected on a claim it cannot prove (§8.3: refuse if no
provider supports all required capabilities).

The refusals are refusals, not degradations. Nothing in this module
drops request content to fit a candidate: a request that needs a
capability or a modality no eligible provider has is refused with a
bounded diagnostic naming the unsatisfied requirements. In particular the
Wave 6 multimodal seam (§9.1) is declared here with its refusal code
(:data:`MODALITY_UNSUPPORTED`) so that landing typed content blocks later
cannot grow a silent strip-to-text path by accident.

Three further §8.3 properties live in this module:

* **Decision records that cannot carry secrets** (§8.3 bullet 4):
  :class:`NegotiationRecord` is a closed field set — provider/model
  identity, the selected capability set, the locality tier, a usage
  fidelity label, a fallback reason and counts. No field accepts free
  request content, every string is bounded, and the refusal error
  scrubs its own text, so the ledger and log surfaces are clean *by
  construction*, not by remembering to redact.
* **Usage honesty** (§8.3 bullet 6 / §8.5 bullet 8): :class:`UsageFidelity`
  reads a descriptor's ``usage_*`` facts through the same provenance gate
  as every other capability, and :attr:`UsageFidelity.spend_enforcement`
  says ``"none"`` unless cost reporting is trusted. The consuming side of
  that rule already exists — the recorder's spend ceiling
  (:mod:`paa.recorder.spend`) sums only *reported* samples, treats an
  unreported sample as an unknown (never a fabricated zero) and disables
  estimation entirely at zero prices, so no spend-enforcement claim can
  stand on a provider whose usage reporting is not trusted. This module is
  the routing-side statement of the same rule: the label travels with the
  selection instead of being re-derived at every consumer.
* **Credentials stay on the name side of the boundary** (§8.4): nothing
  here reads a secret value. Descriptors carry
  ``credential_secret_names`` — names only — and the gate's inputs are
  descriptors and a typed request, so there is no field a value could
  reach even by accident. The release of the actual values stays with the
  existing credential broker (:mod:`paa.credentials.broker`) at invocation
  time; the broker's subset-containment release is what hands a provider
  only the named credentials an invocation asked for.

Discovery seam: candidate descriptors arrive through
:class:`DiscoveryBoundary`, a deliberately narrow structural protocol —
an iterable of entries, each either a ``(descriptor, enabled)`` pair or an
object exposing ``descriptor`` plus either ``enabled: bool`` or
``state: str == "enabled"``. Wave 5a's :class:`~paa.models.discovery.
ProviderDiscovery` satisfies it structurally without this module
importing it at module scope; a gate built without an explicit boundary
lazily resolves candidates from that discovery when the module is
importable, and with no candidate sheet at all it **passes through**
(the compatibility adapter, §8.3 bullet 7 — a router with no descriptors
presented cannot claim to negotiate, and silently refusing every
built-in call would break the §8.5 bullet 1 pin, so it declines to gate
and says so in its record).
"""

from __future__ import annotations

import importlib
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from typing import Any, Final, Protocol

import structlog

from paa.core.errors import PaaError
from paa.models.base import CompletionRequest, redact, redact_detail
from paa.models.provider_descriptor import (
    FACT_KEYS,
    MODALITIES,
    TRUSTED_PROVENANCES,
    ProviderDescriptor,
)

__all__ = [
    "CAPABILITY_UNSATISFIED",
    "ESCALATION_UNAUTHORIZED",
    "MODALITY_UNSUPPORTED",
    "NO_ELIGIBLE_PROVIDER",
    "REFUSAL_VOCABULARY",
    "DiscoveryBoundary",
    "DiscoveryEntry",
    "GateVerdict",
    "NegotiationGate",
    "NegotiationRecord",
    "NegotiationRefusedError",
    "NegotiationResult",
    "PolicyContext",
    "RequirementSet",
    "UsageFidelity",
    "derive_requirements",
    "negotiate",
]

log = structlog.get_logger(__name__)

# ---------------------------------------------------------------------------
# Bounds and the refusal vocabulary
# ---------------------------------------------------------------------------

_BOUNDED: Final[int] = 256
#: Longest single identifier (requirement/field name) carried in a record.
_NAME_BOUND: Final[int] = 64
#: Longest identifier a descriptor-level name may take before truncation.
_ID_BOUND: Final[int] = 64
#: How many requirement names a diagnostic enumerates before it stops.
_MAX_NAMED: Final[int] = 8

CAPABILITY_UNSATISFIED: Final[str] = "CAPABILITY_UNSATISFIED"
"""No candidate proves (trusted provenance) every required capability fact."""

MODALITY_UNSUPPORTED: Final[str] = "MODALITY_UNSUPPORTED"
"""Every candidate failed only on modality coverage.

This is also the Wave 6 seam's code: a request carrying a non-text
content block against a text-only candidate is refused with this code,
never silently stripped to text (§8.3: do not silently strip an
image/audio/video/file block and send a text-only request).
"""

NO_ELIGIBLE_PROVIDER: Final[str] = "NO_ELIGIBLE_PROVIDER"
"""No enabled candidate descriptor was presented at all."""

ESCALATION_UNAUTHORIZED: Final[str] = "ESCALATION_UNAUTHORIZED"
"""The only candidates that could serve leave the machine and the
mandate's privacy class did not authorise that crossing (§8.3 bullet 5)."""

#: The machine-readable refusal vocabulary of this module. A caller that
#: journals refusals surfaces ``str(exc.details["refusal_code"])`` from
#: inside this set, so an audit column cannot drift from the gate's.
REFUSAL_VOCABULARY: Final[frozenset[str]] = frozenset(
    {
        CAPABILITY_UNSATISFIED,
        MODALITY_UNSUPPORTED,
        NO_ELIGIBLE_PROVIDER,
        ESCALATION_UNAUTHORIZED,
    }
)

#: The gap names that are modality-shaped (as opposed to fact- or
#: locality-shaped). A refusal whose every gap is in this set is a
#: modality refusal, not a capability one.
_MODALITY_GAPS: Final[frozenset[str]] = frozenset(
    {"input_modalities", "output_modalities"}
)

_LOCALITY_GAP: Final[str] = "leaves_machine"


# ---------------------------------------------------------------------------
# The caller/mandate/privacy/budget half of the derivation (§8.3 preamble)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PolicyContext:
    """Who is asking, under what mandate — the non-request half of §8.3.

    ``escalation_authorized`` is the operative bit: it says the mandate
    and privacy policy permit reasoning material to leave the machine for
    this request. The default is the fail-closed answer — a caller that
    says nothing about authorisation gets the local-only reading, because
    a gate that guessed "egress allowed" would be exactly the silent
    escalation §8.3 bullet 5 refuses.

    ``privacy_class`` and ``budget_authority`` are bounded labels carried
    into decision records so an operator can read *why* a route was
    chosen; neither is consulted by the filter itself in v1.
    """

    escalation_authorized: bool = False
    privacy_class: str = "local-only"
    budget_authority: str = ""

    def __post_init__(self) -> None:
        if len(self.privacy_class) > _NAME_BOUND:
            raise ValueError("privacy_class: exceeds its bound")
        if len(self.budget_authority) > _NAME_BOUND:
            raise ValueError("budget_authority: exceeds its bound")

    def to_payload(self) -> dict[str, Any]:
        """Bounded, closed payload for decision records."""
        return {
            "escalation_authorized": self.escalation_authorized,
            "privacy_class": self.privacy_class,
            "budget_authority": self.budget_authority,
        }


# ---------------------------------------------------------------------------
# Requirements
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RequirementSet:
    """What a request needs from *some* provider (§8.3 preamble).

    ``facts`` is a subset of :data:`~paa.models.provider_descriptor.FACT_KEYS`
    — the capability facts every eligible candidate must prove with trusted
    provenance. The modality sets are the input/output modalities the
    request's content requires; v1 requests are text (the legacy
    ``Message.content: str`` shape) so both default to ``{"text"}``.
    ``local_only`` records the privacy policy: when ``True`` (the
    fail-closed default) a candidate that serves the request must not
    leave the machine.
    """

    facts: frozenset[str] = frozenset()
    input_modalities: frozenset[str] = frozenset({"text"})
    output_modalities: frozenset[str] = frozenset({"text"})
    local_only: bool = True

    def __post_init__(self) -> None:
        unknown = set(self.facts) - FACT_KEYS
        if unknown:
            raise ValueError(
                f"facts: keys must be in FACT_KEYS, got {sorted(unknown)}"
            )
        for name, mods in (
            ("input_modalities", self.input_modalities),
            ("output_modalities", self.output_modalities),
        ):
            unknown_mods = set(mods) - MODALITIES
            if unknown_mods:
                raise ValueError(
                    f"{name}: must be a subset of {sorted(MODALITIES)}, "
                    f"got {sorted(unknown_mods)}"
                )

    def to_payload(self) -> dict[str, Any]:
        """Bounded, closed payload for decision records."""
        return {
            "required_facts": sorted(self.facts)[:_MAX_NAMED],
            "input_modalities": sorted(self.input_modalities)[:_MAX_NAMED],
            "output_modalities": sorted(self.output_modalities)[:_MAX_NAMED],
            "local_only": self.local_only,
        }


def derive_requirements(
    request: CompletionRequest, *, context: PolicyContext
) -> RequirementSet:
    """Derive the required capability facts from the TYPED request (§8.3).

    v1 derives exactly two things, because the v1 typed request
    (:class:`~paa.models.base.CompletionRequest`) carries exactly two
    expressible requirements:

    * a structured-output requirement when ``json_schema`` is set — the
      request *is* a structured-output request, so a provider that cannot
      prove constrained output must not serve it;
    * text-in/text-out modality requirements — every ``Message.content``
      is a plain ``str``, so v1 content is text by construction, and the
      honest requirement set says so rather than leaving modality
      unchecked.

    ``streaming`` and ``tool_calling`` have **no v1 trigger**, and that is
    a statement about the request shape, not an omission: the v1 request
    carries no stream flag (streaming is a provider *method*, not a
    request field) and no tool/function-call field, so neither requirement
    is derivable from what a caller actually expressed. The seams are
    named where Wave 6 will grow them.

    The caller/mandate half arrives as ``context``: the privacy policy's
    authorisation bit becomes ``local_only``, fail-closed (see
    :class:`PolicyContext` for why the default is the restrictive answer).
    """
    facts: set[str] = set()
    if request.json_schema is not None:
        facts.add("structured_output")
    # SEAM (wave6-tools, spec §9/WS5): when the typed request grows a
    # tool/function-call field, derive ``tool_calling`` (and
    # ``parallel_tool_calls``) here from it. Until that field exists a v1
    # request cannot express a tool requirement, so deriving one would be
    # inventing a constraint the caller never asked for.
    # SEAM (wave6-streaming, spec §6/WS6): a typed streaming request shape
    # adds the ``streaming`` requirement here the same way.
    return RequirementSet(
        facts=frozenset(facts),
        # SEAM (wave6-content-blocks, spec §9.1/WS5 — the seam §8.3 bullet 2
        # names): when typed content blocks land, derive_requirements grows
        # block-derived modality requirements at this point. The rule the
        # seam must keep: a request containing a non-text block against a
        # text-only candidate is a REFUSAL with code MODALITY_UNSUPPORTED —
        # never a silent strip of the block and a text-only send.
        input_modalities=frozenset({"text"}),
        output_modalities=frozenset({"text"}),
        local_only=not context.escalation_authorized,
    )


def _proven_local(descriptor: ProviderDescriptor) -> bool:
    """Whether the descriptor PROVES its work stays on the machine.

    The §8.2 provenance gate applied to locality (§8.5 bullet 3):
    ``leaves_machine`` is read as a *fact with provenance*, not as the bare
    locality string. A candidate satisfies a local-only requirement only
    when a ``leaves_machine=False`` fact is present with routing-eligible
    provenance — an override on the default model honoured exactly the way
    :meth:`ProviderDescriptor.trusted_supports` honours every other fact.
    A missing or untrusted locality fact cannot claim the local class
    (fail-closed: unproven locality ⇒ cannot claim local), so the join
    never routes reasoning material on a locality nobody proved.
    """
    for override in descriptor.model_overrides:
        if (
            override.model_id == descriptor.default_model
            and "leaves_machine" in override.values
        ):
            if override.provenance not in TRUSTED_PROVENANCES:
                return False
            return override.values["leaves_machine"] is False
    provenance = descriptor.capability_provenance.get("leaves_machine")
    if provenance not in TRUSTED_PROVENANCES:
        return False
    return descriptor.capability_values.get("leaves_machine") is False


def requirement_gaps(
    requirements: RequirementSet, descriptor: ProviderDescriptor
) -> tuple[str, ...]:
    """Every requirement ``descriptor`` fails, as stable gap names.

    Gap names are drawn from a closed vocabulary: ``fact:<key>`` for a
    capability fact the descriptor does not prove with trusted provenance
    (the §8.2 closing rule as routing policy — declared/assumed never
    counts), ``input_modalities``/``output_modalities`` for a modality the
    descriptor does not declare, and ``leaves_machine`` for a locality
    violation. The names are requirement *names* by construction — none of
    them can carry request content or a credential.

    Model-level overrides are honoured for the descriptor's default model,
    which is the model the provider serves by default; per-model candidate
    selection is a Wave 6 seam, not a v1 behaviour.

    A ``local_only`` requirement is satisfied only by the PROVEN local
    fact — see :func:`_proven_local`: ``trusted_supports``-style
    ``leaves_machine=False``, never the bare ``locality`` string, and
    never when the fact is missing or untrusted (fail-closed).
    """
    gaps: list[str] = []
    for fact in sorted(requirements.facts):
        if not descriptor.trusted_supports(fact, descriptor.default_model):
            gaps.append(f"fact:{fact}")
    if requirements.input_modalities - descriptor.input_modalities:
        gaps.append("input_modalities")
    if requirements.output_modalities - descriptor.output_modalities:
        gaps.append("output_modalities")
    if requirements.local_only and not _proven_local(descriptor):
        gaps.append(_LOCALITY_GAP)
    return tuple(gaps)


# ---------------------------------------------------------------------------
# The refusal error
# ---------------------------------------------------------------------------


class NegotiationRefusedError(PaaError):
    """A §8.3 refusal: no provider can serve this request within policy.

    The refusal names the **requirements** that were unsatisfied — bounded
    gap names from :func:`requirement_gaps`' closed vocabulary — never the
    request content that needed them and never any credential. The reason
    string and every detail are scrubbed through
    :func:`~paa.models.base.redact` anyway, because the guarantee belongs
    at the construction boundary, not in the head of whoever builds the
    reason (§8.5 bullet 7: no secret value in exception strings).

    This is deliberately **not** a
    :class:`~paa.models.base.ModelUnavailableError`: that class means "the
    provider could not serve this, try another tier", and the router reads
    it as an escalation trigger. A negotiation refusal is a policy answer
    — escalation was considered *by the gate* and refused — so it must not
    travel the escalation path, exactly as
    :class:`~paa.models.base.MalformedSchemaError` must not.
    """

    def __init__(
        self,
        code: str,
        reason: str,
        *,
        unsatisfied: Sequence[str] = (),
        **details: Any,
    ) -> None:
        if code not in REFUSAL_VOCABULARY:
            raise ValueError(
                f"refusal code {code!r} is not in the negotiation vocabulary"
            )
        named = [item[:_NAME_BOUND] for item in unsatisfied][:_MAX_NAMED]
        super().__init__(
            redact(reason[:_BOUNDED]),
            refusal_code=code,
            unsatisfied=named,
            **{key: redact_detail(value) for key, value in details.items()},
        )
        self.refusal_code = code


# ---------------------------------------------------------------------------
# Negotiation — the deterministic §8.3 filter
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class NegotiationResult:
    """The outcome of the deterministic filter over one candidate set.

    ``eligible`` is the survivors in the canonical order (locals first,
    then provider id, then implementation version — see :func:`negotiate`).
    When ``refused`` the ``unsatisfied`` tuple names the requirements no
    candidate satisfied, bounded, and ``refusal_code`` is the stable code
    an operator or an audit reader dispatches on.
    """

    requirements: RequirementSet
    eligible: tuple[ProviderDescriptor, ...] = ()
    refusal_code: str | None = None
    refusal_reason: str = ""
    unsatisfied: tuple[str, ...] = ()

    @property
    def refused(self) -> bool:
        return self.refusal_code is not None

    def to_payload(self) -> dict[str, Any]:
        return {
            **self.requirements.to_payload(),
            "eligible_count": len(self.eligible),
            "refusal_code": self.refusal_code,
            "refusal_reason": self.refusal_reason[:_BOUNDED],
            "unsatisfied": list(self.unsatisfied),
        }


def _eligibility_key(descriptor: ProviderDescriptor) -> tuple[bool, str, str]:
    """The deterministic sort key: locals first, then id, then version."""
    return (
        descriptor.leaves_machine,
        descriptor.provider_id,
        descriptor.implementation_version,
    )


def negotiate(
    requirements: RequirementSet, candidates: Sequence[ProviderDescriptor]
) -> NegotiationResult:
    """Filter ``candidates`` down to those that satisfy ``requirements``.

    A candidate is **eligible** only when, for every required fact,
    ``ProviderDescriptor.trusted_supports`` is ``True`` — the §8.2 closing
    rule as routing policy, so declared or assumed support never counts —
    and the required input/output modalities are subsets of the
    candidate's declared modality sets, and a local-only requirement is
    met only by the PROVEN locality fact: ``leaves_machine=False`` with
    routing-eligible provenance (see :func:`_proven_local`), never the
    bare ``locality`` string, and never when the fact is missing or
    untrusted — unproven locality cannot claim the local class
    (fail-closed, §8.5 bullet 3).

    Modality declarations are read from the descriptor's modality sets
    without a second provenance gate because trust in those sets is
    established *upstream* of negotiation: discovery only activates
    descriptors whose source it vetted (builtin, operator-file, or a
    digested package), and an untrusted source can never present
    candidates here at all. Negotiation is the requirements filter; the
    source gate is discovery's, and the layering is what keeps one rule in
    one place.

    The order of ``eligible`` is **deterministic**: stable sort by
    (locality-locals-first, provider id, implementation version). The same
    requirements and the same candidate multiset always produce the same
    order, whatever order they arrived in — routing decisions must replay.

    No eligible candidate is a **refusal** with a bounded diagnostic
    naming the unsatisfied requirements (§8.3: refuse if no provider
    supports all required capabilities). The code is
    :data:`MODALITY_UNSUPPORTED` when every candidate failed only on
    modality coverage, :data:`CAPABILITY_UNSATISFIED` otherwise, and
    :data:`NO_ELIGIBLE_PROVIDER` when there was nothing presented to
    negotiate over. The refusal never drops content to fit a candidate.
    """
    if not candidates:
        return NegotiationResult(
            requirements=requirements,
            refusal_code=NO_ELIGIBLE_PROVIDER,
            refusal_reason="no candidate descriptor was presented to negotiation",
        )

    eligible: list[ProviderDescriptor] = []
    gaps: set[str] = set()
    modality_only = True
    for descriptor in candidates:
        candidate_gaps = requirement_gaps(requirements, descriptor)
        if candidate_gaps:
            gaps.update(candidate_gaps)
            modality_only = modality_only and set(candidate_gaps) <= _MODALITY_GAPS
        else:
            eligible.append(descriptor)

    if not eligible:
        named = sorted(gaps)[:_MAX_NAMED]
        return NegotiationResult(
            requirements=requirements,
            refusal_code=MODALITY_UNSUPPORTED if modality_only else CAPABILITY_UNSATISFIED,
            refusal_reason=(
                "no candidate satisfies the required modalities: "
                if modality_only
                else "no candidate satisfies the required capabilities: "
            ) + ", ".join(named),
            unsatisfied=tuple(named),
        )

    return NegotiationResult(
        requirements=requirements,
        eligible=tuple(sorted(eligible, key=_eligibility_key)),
    )


# ---------------------------------------------------------------------------
# Usage honesty (§8.3 bullet 6, §8.5 bullet 8)
# ---------------------------------------------------------------------------

_USAGE_FACTS: Final[tuple[str, str, str]] = (
    "usage_prompt_trustworthy",
    "usage_completion_trustworthy",
    "usage_cost_trustworthy",
)


@dataclass(frozen=True, slots=True)
class UsageFidelity:
    """What a descriptor *proves* about its own usage reporting.

    Every field is read through the same provenance gate as any routing
    fact — :meth:`ProviderDescriptor.trusted_supports` — so a descriptor
    that merely *declares* trustworthy cost reporting gets ``False`` here:
    a spend-enforcement claim must follow actual fidelity, and a declared
    fidelity is not an actual one (§8.5 bullet 8).

    **Where enforcement is asserted.** The consuming seam is the
    recorder's spend ceiling: :class:`~paa.recorder.spend.CostEstimator`
    sums only reported samples, counts an unreported sample as an unknown
    (``unreported_samples``, never a fabricated zero — the
    :class:`~paa.models.base.TurnUsage` ``None``/``reported`` contract),
    and turns estimation *off* at zero prices, at which point the
    enforcing proxy records that it skipped the check rather than claiming
    to have made it. The routing-side label this class computes is the
    same rule stated where the provider is chosen: a provider whose
    ``usage_cost_trustworthy`` fact is not trusted can never back a
    spend-enforcement claim, and :attr:`spend_enforcement` says so.
    """

    usage_reported: bool
    prompt_trustworthy: bool
    completion_trustworthy: bool
    cost_trustworthy: bool

    @classmethod
    def from_descriptor(cls, descriptor: ProviderDescriptor) -> UsageFidelity:
        """Read the four ``usage_*`` facts through the provenance gate."""
        model_id = descriptor.default_model
        return cls(
            usage_reported=descriptor.trusted_supports("usage_reported", model_id),
            prompt_trustworthy=descriptor.trusted_supports(_USAGE_FACTS[0], model_id),
            completion_trustworthy=descriptor.trusted_supports(
                _USAGE_FACTS[1], model_id
            ),
            cost_trustworthy=descriptor.trusted_supports(_USAGE_FACTS[2], model_id),
        )

    @property
    def spend_enforcement(self) -> str:
        """The only spend-enforcement claim this fidelity supports.

        ``"none"`` unless cost reporting is trusted — the exact shape of
        "do not claim token/spend enforcement" when usage is unavailable
        or untrustworthy (§8.3 bullet 6). The label travels in decision
        records instead of every consumer re-deriving it.
        """
        return "reported-cost" if self.cost_trustworthy else "none"

    def to_payload(self) -> dict[str, Any]:
        return {
            "usage_reported": self.usage_reported,
            "prompt_trustworthy": self.prompt_trustworthy,
            "completion_trustworthy": self.completion_trustworthy,
            "cost_trustworthy": self.cost_trustworthy,
            "spend_enforcement": self.spend_enforcement,
        }


# ---------------------------------------------------------------------------
# The discovery seam (W5a boundary, structural)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DiscoveryEntry:
    """One normalised candidate: a descriptor and whether it may activate.

    Only ``enabled`` entries are activatable (§8.1/§8.5 bullet 3); a
    disabled entry is presented to the gate so the refusal can say the
    candidate *exists* but was disabled, instead of pretending it was
    never discovered.
    """

    descriptor: ProviderDescriptor
    enabled: bool


class DiscoveryBoundary(Protocol):
    """The narrow seam W5a's discovery satisfies — structurally.

    The protocol is an iterable whose entries are **any** of:

    * a ``(descriptor, enabled)`` pair — a tuple or list of exactly two
      items, second a ``bool``; **or**
    * an object exposing a ``descriptor`` attribute plus either an
      ``enabled: bool`` attribute or a ``state: str`` attribute whose
      value is ``"enabled"`` for activatable entries (W5a's
      ``ProviderEntry`` shape, where ``state`` is one of ``enabled``,
      ``disabled_by_allowlist``, ``untrusted_source``, ``incompatible``,
      ``unavailable``); **or**
    * a bare :class:`~paa.models.provider_descriptor.ProviderDescriptor`,
      which reads as an enabled candidate — presenting a descriptor
      without an enable/disable wrapper *is* the act of offering it.

    Nothing else about the discovery surface is consulted, so the two
    halves of the wave stay decoupled: this module never imports
    :mod:`paa.models.discovery` at module scope, and discovery never
    imports this one. A gate resolves its candidates lazily from a
    discovery object handed to it, or — when built with no boundary at
    all — from ``ProviderDiscovery`` if that module is importable by the
    time candidates are first needed.
    """

    def __iter__(self) -> Iterator[Any]: ...


def _normalise_entry(entry: Any) -> DiscoveryEntry:
    """Adapt one boundary entry to :class:`DiscoveryEntry`.

    Accepts every shape :class:`DiscoveryBoundary` documents; anything
    else is a ``TypeError`` — a malformed candidate is refused, never
    guessed at (the descriptor layer's own rule, applied to its input).
    """
    if (
        isinstance(entry, (tuple, list))
        and len(entry) == 2
        and isinstance(entry[1], bool)
    ):
        return DiscoveryEntry(descriptor=entry[0], enabled=entry[1])
    if isinstance(entry, ProviderDescriptor):
        return DiscoveryEntry(descriptor=entry, enabled=True)
    descriptor = getattr(entry, "descriptor", None)
    if descriptor is None:
        raise TypeError(
            "discovery entry: neither a (descriptor, enabled) pair nor an "
            "object carrying a descriptor attribute"
        )
    enabled = getattr(entry, "enabled", None)
    if isinstance(enabled, bool):
        return DiscoveryEntry(descriptor=descriptor, enabled=enabled)
    state = getattr(entry, "state", None)
    if isinstance(state, str):
        return DiscoveryEntry(descriptor=descriptor, enabled=state == "enabled")
    raise TypeError(
        "discovery entry: carries a descriptor but neither an enabled flag "
        "nor a state string"
    )


def _discover_entries() -> tuple[DiscoveryEntry, ...]:
    """Resolve candidates from W5a discovery when the module is importable.

    The import is string-keyed and lazy — the discovery module may be
    mid-flight while this wave lands, and a hard import would couple two
    modules that are being written in parallel. Any failure to build a
    candidate sheet resolves to **empty**, with a warning that names only
    the exception's type: a broken discovery degrades to the gate's
    descriptorless pass-through (the compatibility adapter), it never
    breaks routing, and the warning never quotes discovery's own error
    text, which this module has no basis to trust.
    """
    try:
        module = importlib.import_module("paa.models.discovery")
        factory = module.ProviderDiscovery
        result = factory().discover()
        # The report is a :class:`DiscoveryReport`: its candidate sheet is
        # the ``entries`` attribute, not the report itself. Iterating the
        # report was a ``TypeError`` on every default-constructed gate — the
        # except path resolved ``()`` and the gate silently degraded to
        # pass-through even though discovery was importable and healthy.
        return tuple(_normalise_entry(entry) for entry in result.entries)
    except Exception as exc:  # any failure below degrades to pass-through
        log.warning(
            "model.negotiation_discovery_unavailable",
            error_type=type(exc).__name__,
            impact=(
                "no candidate descriptors could be resolved; the negotiation "
                "gate passes through to the pre-negotiation routing behaviour"
            ),
        )
        return ()


# ---------------------------------------------------------------------------
# The decision record (§8.3 bullet 4) — redaction by construction
# ---------------------------------------------------------------------------

_RECORD_KEYS: Final[frozenset[str]] = frozenset(
    {
        "provider_id",
        "model_id",
        "selected_facts",
        "locality",
        "usage_fidelity",
        "fallback_reason",
        "candidates_presented",
        "eligible_count",
        "outcome",
    }
)


@dataclass(frozen=True, slots=True)
class NegotiationRecord:
    """The ledger/log record of one negotiation decision (§8.3 bullet 4).

    The record carries provider/model identity, the selected capability
    set, the locality tier, a usage-fidelity label, a fallback reason and
    two counts — and **nothing else**, because that is the whole point:
    the field set is closed (:data:`_RECORD_KEYS` is also what
    :meth:`to_payload` emits), every string field is bounded, and no field
    accepts free request content or a credential. A secret cannot leak
    into this record because there is no path by which one could enter it
    — redaction by construction rather than by scrubbing (§8.3 bullet 4,
    §8.5 bullet 7).

    ``outcome`` is ``"selected"``, ``"passthrough"`` (the gate declined to
    negotiate — no candidate sheet) or a refusal code from
    :data:`REFUSAL_VOCABULARY`; ``provider_id``/``model_id`` are empty for
    the non-selected outcomes, which is the honest "nobody was chosen".
    """

    provider_id: str = ""
    model_id: str = ""
    selected_facts: tuple[str, ...] = ()
    locality: str = ""
    usage_fidelity: str = ""
    fallback_reason: str = ""
    candidates_presented: int = 0
    eligible_count: int = 0
    outcome: str = "selected"

    def __post_init__(self) -> None:
        if len(self.provider_id) > _ID_BOUND or len(self.model_id) > _ID_BOUND:
            raise ValueError("provider_id/model_id: exceed their bound")
        if self.locality not in {"", "local", "hosted"}:
            raise ValueError("locality: must be '', 'local' or 'hosted'")
        if self.usage_fidelity not in {"", "none", "reported-cost"}:
            raise ValueError("usage_fidelity: must be '', 'none' or 'reported-cost'")
        if len(self.fallback_reason) > _BOUNDED:
            raise ValueError("fallback_reason: exceeds its bound")
        if self.candidates_presented < 0 or self.eligible_count < 0:
            raise ValueError("counts: must be non-negative")
        if len(self.outcome) > _NAME_BOUND:
            raise ValueError("outcome: exceeds its bound")
        if len(self.selected_facts) > 2 * _MAX_NAMED:
            raise ValueError("selected_facts: exceeds its bound")
        if any(len(fact) > _NAME_BOUND for fact in self.selected_facts):
            raise ValueError("selected_facts: a fact name exceeds its bound")

    def to_payload(self) -> dict[str, Any]:
        """The closed payload — exactly :data:`_RECORD_KEYS`, ledger-safe."""
        return {
            "provider_id": self.provider_id,
            "model_id": self.model_id,
            "selected_facts": list(self.selected_facts),
            "locality": self.locality,
            "usage_fidelity": self.usage_fidelity,
            "fallback_reason": self.fallback_reason,
            "candidates_presented": self.candidates_presented,
            "eligible_count": self.eligible_count,
            "outcome": self.outcome,
        }


# ---------------------------------------------------------------------------
# The gate
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class GateVerdict:
    """One gate consultation, kept as data.

    ``refusal_error`` is the prepared :class:`NegotiationRefusedError` when
    the verdict refuses — prepared rather than re-derived at the raise
    site so the router's only job is to raise it. ``eligible_local`` and
    ``eligible_hosted`` carry the survivors split by locality, in
    :func:`negotiate`'s deterministic order, which is what makes the
    router's local-first pick a read off a sorted tuple instead of a fresh
    policy.
    """

    record: NegotiationRecord
    requirements: RequirementSet
    eligible_local: tuple[ProviderDescriptor, ...] = ()
    eligible_hosted: tuple[ProviderDescriptor, ...] = ()
    refusal_error: NegotiationRefusedError | None = None

    @property
    def refused(self) -> bool:
        return self.refusal_error is not None

    @property
    def eligible(self) -> tuple[ProviderDescriptor, ...]:
        """All survivors, locals first — the deterministic order."""
        return self.eligible_local + self.eligible_hosted


class NegotiationGate:
    """The §8.3 gate a negotiating router consults before its policy order.

    The gate owns the candidate sheet and the policy context, and answers
    two questions as pure functions of a typed request:

    * :meth:`check` — can *any* enabled candidate serve this request? A
      refusal here precedes the routing policy entirely (§8.3: filter
      first, then local-first and escalation pick among survivors). When
      the only candidates that could serve the request leave the machine
      and the mandate did not authorise egress, the refusal is
      :data:`ESCALATION_UNAUTHORIZED` — checked *before* any provider is
      contacted, so an unexpected hosted call cannot happen silently.
    * :meth:`escalation_refusal` — the fallback rule (§8.3 bullet 3):
      escalation is permitted only to a candidate that satisfies the
      *same* requirements and only when the mandate authorised the
      crossing. The router consults this at the escalation boundary,
      before the audit write, so a refused escalation never records a
      crossing that did not happen.

    **Descriptorless pass-through.** A gate built with no explicit
    boundary resolves candidates from W5a discovery when importable; when
    that yields nothing, the gate refuses nothing and records
    ``"passthrough"`` — it has no descriptor sheet, so it has nothing to
    negotiate *with*, and refusing every built-in call would break the
    §8.5 bullet 1 compatibility pin. A gate built with an **explicit**
    boundary is taken at its word: an empty or all-disabled sheet is a
    real refusal (:data:`NO_ELIGIBLE_PROVIDER`), because the operator
    wired a candidate sheet and it can serve nothing.
    """

    def __init__(
        self,
        candidates: DiscoveryBoundary | None = None,
        *,
        context: PolicyContext | None = None,
    ) -> None:
        self._context = PolicyContext() if context is None else context
        self._boundary = candidates
        self._resolved: tuple[DiscoveryEntry, ...] | None = None

    @property
    def context(self) -> PolicyContext:
        """The policy context this gate evaluates under."""
        return self._context

    def entries(self) -> tuple[DiscoveryEntry, ...]:
        """The candidate sheet, resolved once per gate instance.

        Resolution is lazy (candidates may not be needed on a warm
        pass-through path) and cached (one discovery per gate — the sheet
        is the wiring's decision, not a per-request scan).
        """
        if self._resolved is None:
            if self._boundary is None:
                self._resolved = _discover_entries()
            else:
                self._resolved = tuple(
                    _normalise_entry(entry) for entry in self._boundary
                )
        return self._resolved

    # -- the two questions --------------------------------------------------

    def check(self, request: CompletionRequest) -> GateVerdict:
        """Can any enabled candidate serve ``request``? Pure; no I/O."""
        entries = self.entries()
        requirements = derive_requirements(request, context=self._context)

        if not entries:
            if self._boundary is None:
                # No discovery sheet could be resolved: decline to gate, say
                # so in the record, and let the router behave as before.
                return GateVerdict(
                    record=NegotiationRecord(
                        candidates_presented=0,
                        eligible_count=0,
                        outcome="passthrough",
                    ),
                    requirements=requirements,
                )
            return self._refusal(
                requirements,
                presented=(),
                code=NO_ELIGIBLE_PROVIDER,
                reason="no candidate descriptor was presented to negotiation",
            )

        presented = [entry.descriptor for entry in entries if entry.enabled]
        result = negotiate(requirements, presented)
        if result.refused and requirements.local_only and result.refusal_code in {
            CAPABILITY_UNSATISFIED,
            MODALITY_UNSUPPORTED,
        }:
            widened = negotiate(replace(requirements, local_only=False), presented)
            if not widened.refused and widened.eligible:
                # Every candidate satisfied facts and modalities once the
                # locality requirement is lifted: the request *could* be
                # served, but only by leaving the machine, and the mandate
                # did not authorise that crossing (§8.3 bullet 5).
                return self._refusal(
                    requirements,
                    presented,
                    code=ESCALATION_UNAUTHORIZED,
                    reason=(
                        "the request can only be served by a provider that "
                        "leaves the machine and the policy context did not "
                        "authorise the escalation"
                    ),
                    unsatisfied=(_LOCALITY_GAP,),
                )
        if result.refused:
            assert result.refusal_code is not None
            return self._refusal(
                requirements,
                presented,
                code=result.refusal_code,
                reason=result.refusal_reason,
                unsatisfied=result.unsatisfied,
            )

        eligible = result.eligible
        local = tuple(d for d in eligible if not d.leaves_machine)
        hosted = tuple(d for d in eligible if d.leaves_machine)
        selected = local[0] if local else hosted[0]
        return GateVerdict(
            record=NegotiationRecord(
                provider_id=selected.provider_id,
                model_id=selected.default_model,
                selected_facts=tuple(sorted(requirements.facts)),
                locality="local" if not selected.leaves_machine else "hosted",
                usage_fidelity=UsageFidelity.from_descriptor(
                    selected
                ).spend_enforcement,
                candidates_presented=len(presented),
                eligible_count=len(eligible),
                outcome="selected",
            ),
            requirements=requirements,
            eligible_local=local,
            eligible_hosted=hosted,
        )

    def escalation_refusal(
        self, request: CompletionRequest, *, frontier_name: str | None
    ) -> NegotiationRefusedError | None:
        """The §8.3 escalation guard: ``None`` to proceed, a refusal otherwise.

        Consulted at the escalation boundary — after the local attempt
        failed (or ``force_escalate`` was asked for) and *before* the
        escalation is audited or the frontier is contacted. Two rules, in
        the order §8.3 states them:

        1. the mandate must authorise leaving the machine, else
           :data:`ESCALATION_UNAUTHORIZED`;
        2. the fallback must satisfy the **same** requirements as the
           primary (§8.3 bullet 3), else the requirement gap is refused —
           there is no weaker fallback, and the original outcome (the
           local failure) stands as the call's answer.

        In pass-through mode (no candidate sheet at all) the guard
        declines: the router's own permission-mode rules remain the only
        escalation policy, exactly as before the negotiation layer
        existed.
        """
        if not self._context.escalation_authorized:
            return NegotiationRefusedError(
                ESCALATION_UNAUTHORIZED,
                "the local attempt failed and the policy context does not "
                "authorise escalation to a provider that leaves the machine",
                unsatisfied=(_LOCALITY_GAP,),
            )
        entries = self.entries()
        if not entries:
            return None
        requirements = derive_requirements(request, context=self._context)
        frontier_descriptor = next(
            (
                entry.descriptor
                for entry in entries
                if entry.enabled and entry.descriptor.provider_id == frontier_name
            ),
            None,
        )
        if frontier_descriptor is None:
            return NegotiationRefusedError(
                NO_ELIGIBLE_PROVIDER,
                "the escalation target has no enabled candidate descriptor, "
                "so it cannot be verified to satisfy the same requirements",
            )
        gaps = requirement_gaps(requirements, frontier_descriptor)
        if gaps:
            return NegotiationRefusedError(
                CAPABILITY_UNSATISFIED,
                "escalation refused: the fallback candidate does not satisfy "
                "the same requirements as the request (no weaker fallback)",
                unsatisfied=gaps,
            )
        return None

    # -- internals ----------------------------------------------------------

    def _refusal(
        self,
        requirements: RequirementSet,
        presented: Sequence[ProviderDescriptor],
        *,
        code: str,
        reason: str,
        unsatisfied: Sequence[str] = (),
    ) -> GateVerdict:
        """Build the refusal verdict with its closed, bounded record."""
        return GateVerdict(
            record=NegotiationRecord(
                candidates_presented=len(presented),
                eligible_count=0,
                outcome=code,
            ),
            requirements=requirements,
            refusal_error=NegotiationRefusedError(
                code,
                reason,
                unsatisfied=unsatisfied,
                **{
                    "presented_count": len(presented),
                    **self._context.to_payload(),
                },
            ),
        )
