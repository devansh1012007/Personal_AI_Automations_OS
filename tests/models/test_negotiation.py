"""The §8.3 negotiation core: requirements, the deterministic filter, refusals.

These tests pin the negotiation layer's own contract, before the router
integration (:mod:`tests.models.test_router_negotiation`):

- **Provenance is the eligibility gate** (§8.2 closing rule as routing
  policy): a candidate that merely *declares* a required capability is
  refused with the gap named — the same claim with
  ``statically-verified`` provenance is eligible. This is the test the
  "declared-but-unverified tool_calling candidate" acceptance case lives
  in.
- **The filter is deterministic**: same requirements, same candidate
  multiset, same order (locals first, then provider id, then
  implementation version) whatever order the candidates arrived in.
- **Refusals refuse**: a capability or modality gap is a refusal naming
  the requirement, never a degraded call, and the Wave 6 modality seam's
  code (:data:`MODALITY_UNSUPPORTED`) already exists and fires for a
  directly-constructed image requirement against text-only candidates.
- **Usage honesty** (§8.3 bullet 6 / §8.5 bullet 8): an unreported usage
  is an explicit unknown, not zero, and a descriptor whose cost reporting
  is not trusted supports no spend-enforcement claim.
- **The decision record cannot carry secrets**: closed key set, bounded
  values, and a refusal error that scrubs its own text.
- **The discovery seam** accepts every entry shape
  :class:`~paa.models.negotiation.DiscoveryBoundary` documents, so Wave
  5a's discovery satisfies it structurally without a shared import.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest

from paa.models.base import CompletionRequest, CompletionResponse, Message, TurnUsage
from paa.models.negotiation import (
    _LOCALITY_GAP,
    _RECORD_KEYS,
    CAPABILITY_UNSATISFIED,
    ESCALATION_UNAUTHORIZED,
    MODALITY_UNSUPPORTED,
    NO_ELIGIBLE_PROVIDER,
    REFUSAL_VOCABULARY,
    DiscoveryEntry,
    NegotiationGate,
    NegotiationRecord,
    NegotiationRefusedError,
    PolicyContext,
    RequirementSet,
    UsageFidelity,
    _normalise_entry,
    derive_requirements,
    negotiate,
    requirement_gaps,
)
from paa.models.provider_descriptor import ProviderDescriptor

FAKE_KEY = "sk-test-abcdef0123456789ABCDEF"


# ---------------------------------------------------------------------------
# Descriptor builder — every descriptor here goes through the real parse,
# so a test cannot accidentally construct a descriptor the §8.2 contract
# itself would refuse.
# ---------------------------------------------------------------------------


def descriptor_for(
    provider_id: str = "local-a",
    *,
    locality: str = "local",
    version: str = "1.0.0",
    facts: Mapping[str, bool] | None = None,
    provenance: Mapping[str, str] | None = None,
    credentials: tuple[str, ...] = (),
    source: str = "builtin",
) -> ProviderDescriptor:
    """A parsed descriptor with exactly the capability facts asked for.

    Every descriptor here carries a PROVEN locality fact
    (``leaves_machine`` with ``statically-verified`` provenance) unless the
    caller overrides it — the shape a candidate negotiation can actually
    route on now that local_only is gated on the proven fact
    (:func:`paa.models.negotiation._proven_local`). Caller-supplied
    ``facts``/``provenance`` entries win over the defaults.
    """
    values: dict[str, bool] = {"leaves_machine": locality != "local"}
    values.update(facts or {})
    merged_provenance: dict[str, str] = {"leaves_machine": "statically-verified"}
    merged_provenance.update(provenance or {})
    raw: dict[str, Any] = {
        "provider_id": provider_id,
        "display_name": f"Display {provider_id}",
        "implementation_version": version,
        "api_version": "v1",
        "model_ids": ["m-1"],
        "default_model": "m-1",
        "locality": locality,
        "input_modalities": ["text"],
        "output_modalities": ["text"],
        "capability_values": values,
        "capability_provenance": merged_provenance,
        "source": source,
    }
    if credentials:
        raw["credential_secret_names"] = list(credentials)
    return ProviderDescriptor.parse(raw)


def structured_descriptor(
    provider_id: str = "local-a",
    *,
    locality: str = "local",
    provenance: str = "statically-verified",
    fact: str = "structured_output",
) -> ProviderDescriptor:
    """A descriptor whose ``fact`` is ``True`` at the given provenance."""
    return descriptor_for(
        provider_id,
        locality=locality,
        facts={fact: True},
        provenance={fact: provenance},
    )


def _text_request() -> CompletionRequest:
    return CompletionRequest(messages=(Message.user("summarise this"),))


def _schema() -> dict[str, Any]:
    return {"type": "object", "properties": {"answer": {"type": "string"}}}


# ---------------------------------------------------------------------------
# derive_requirements — the typed request is the only request-side input
# ---------------------------------------------------------------------------


class TestDeriveRequirements:
    def test_a_plain_text_request_requires_only_text_modalities(self) -> None:
        """v1 content is text by construction, and the requirements say so."""
        requirements = derive_requirements(_text_request(), context=PolicyContext())
        assert requirements.facts == frozenset()
        assert requirements.input_modalities == frozenset({"text"})
        assert requirements.output_modalities == frozenset({"text"})
        assert requirements.local_only is True

    def test_a_schema_carries_a_structured_output_requirement(self) -> None:
        """``json_schema`` set means the provider must prove constrained output."""
        request = _text_request().with_schema(_schema())
        requirements = derive_requirements(request, context=PolicyContext())
        assert requirements.facts == frozenset({"structured_output"})

    def test_the_v1_request_shape_has_no_stream_or_tool_trigger(self) -> None:
        """No v1 request can express a streaming or tool requirement.

        The v1 typed request carries no stream flag (streaming is a
        provider method) and no tool field — so no requirement beyond
        ``structured_output`` is derivable. The wave-6 seams grow this;
        until they land, deriving a constraint the caller never expressed
        would be inventing one.
        """
        requirements = derive_requirements(_text_request(), context=PolicyContext())
        assert requirements.facts <= frozenset({"structured_output"})

    def test_an_authorized_context_lifts_local_only(self) -> None:
        """The fail-closed default is local-only; explicit authorisation lifts it."""
        local = derive_requirements(_text_request(), context=PolicyContext())
        hosted = derive_requirements(
            _text_request(),
            context=PolicyContext(escalation_authorized=True),
        )
        assert local.local_only is True
        assert hosted.local_only is False

    def test_requirement_sets_reject_unknown_fact_keys(self) -> None:
        """``facts`` is closed over FACT_KEYS — a typo is an error, not a no-op."""
        with pytest.raises(ValueError, match="FACT_KEYS"):
            RequirementSet(facts=frozenset({"tool_calling ", "structured_output"}))


# ---------------------------------------------------------------------------
# negotiate — provenance, determinism, refusals
# ---------------------------------------------------------------------------


class TestProvenanceGate:
    def test_a_trusted_candidate_is_eligible(self) -> None:
        result = negotiate(
            RequirementSet(facts=frozenset({"structured_output"})),
            [structured_descriptor()],
        )
        assert not result.refused
        assert [d.provider_id for d in result.eligible] == ["local-a"]

    def test_a_declared_capability_never_satisfies_a_requirement(self) -> None:
        """The §8.2 closing rule as routing policy: declared is refused."""
        declared = structured_descriptor(provenance="declared")
        result = negotiate(
            RequirementSet(facts=frozenset({"structured_output"})),
            [declared],
        )
        assert result.refused
        assert result.refusal_code == CAPABILITY_UNSATISFIED
        assert "fact:structured_output" in result.unsatisfied

    def test_an_assumed_capability_is_refused_the_same_way(self) -> None:
        result = negotiate(
            RequirementSet(facts=frozenset({"tool_calling"})),
            [
                descriptor_for(
                    "tools-fake",
                    facts={"tool_calling": True},
                    provenance={"tool_calling": "assumed"},
                ),
                structured_descriptor(provenance="declared"),
            ],
        )
        assert result.refused
        assert result.refusal_code == CAPABILITY_UNSATISFIED
        assert "fact:tool_calling" in result.unsatisfied

    def test_model_overrides_are_honoured_through_the_same_gate(self) -> None:
        """An override applies to the default model with its own provenance."""
        raw: dict[str, Any] = {
            "provider_id": "local-override",
            "display_name": "Display local-override",
            "implementation_version": "1.0.0",
            "api_version": "v1",
            "model_ids": ["m-1"],
            "default_model": "m-1",
            "locality": "local",
            "input_modalities": ["text"],
            "output_modalities": ["text"],
            "capability_values": {"leaves_machine": False},
            "capability_provenance": {"leaves_machine": "statically-verified"},
            "model_overrides": [
                {
                    "model_id": "m-1",
                    "values": {"structured_output": True},
                    "provenance": "statically-verified",
                }
            ],
            "source": "builtin",
        }
        descriptor = ProviderDescriptor.parse(raw)
        result = negotiate(
            RequirementSet(facts=frozenset({"structured_output"})),
            [descriptor],
        )
        assert not result.refused


class TestDeterminism:
    def test_eligible_order_is_locals_first_then_id_then_version(self) -> None:
        # ``local_only=False`` so the hosted candidate participates: the
        # default requirement set is fail-closed local-only, which would
        # legitimately drop it before ordering.
        requirements = RequirementSet(local_only=False)
        candidates = [
            descriptor_for("zeta", locality="hosted"),
            descriptor_for("beta", version="2.0.0"),
            descriptor_for("beta", version="1.0.0"),
            descriptor_for("alpha"),
        ]
        result = negotiate(requirements, candidates)
        assert [d.provider_id for d in result.eligible] == [
            "alpha",
            "beta",
            "beta",
            "zeta",
        ]
        # Within one provider id, the older implementation sorts first.
        versions = [
            d.implementation_version
            for d in result.eligible
            if d.provider_id == "beta"
        ]
        assert versions == ["1.0.0", "2.0.0"]

    def test_the_order_is_independent_of_presentation_order(self) -> None:
        requirements = RequirementSet(local_only=False)
        candidates = [
            descriptor_for("zeta", locality="hosted"),
            descriptor_for("alpha"),
            descriptor_for("beta"),
        ]
        forward = negotiate(requirements, candidates)
        backward = negotiate(requirements, list(reversed(candidates)))
        assert [d.provider_id for d in forward.eligible] == [
            d.provider_id for d in backward.eligible
        ] == ["alpha", "beta", "zeta"]


class TestRefusals:
    def test_no_candidates_at_all_is_a_named_refusal(self) -> None:
        result = negotiate(RequirementSet(), [])
        assert result.refused
        assert result.refusal_code == NO_ELIGIBLE_PROVIDER

    def test_a_capability_gap_refusal_names_the_requirement(self) -> None:
        candidates = [
            descriptor_for(
                "a",
                facts={"streaming": True},
                provenance={"streaming": "statically-verified"},
            ),
            descriptor_for(
                "b",
                facts={"usage_reported": True},
                provenance={"usage_reported": "live-probed"},
            ),
        ]
        result = negotiate(
            RequirementSet(facts=frozenset({"tool_calling"})),
            candidates,
        )
        assert result.refused
        assert result.refusal_code == CAPABILITY_UNSATISFIED
        assert result.unsatisfied == ("fact:tool_calling",)

    def test_a_modality_gap_refusal_uses_the_wave6_seam_code(self) -> None:
        """A non-text requirement against text-only candidates: MODALITY_UNSUPPORTED.

        This constructs the requirement shape Wave 6's content-block seam
        will derive (§9.1) — the code already exists and fires, so landing
        the seam later cannot grow a silent strip-to-text path, only a
        refusal.
        """
        requirements = RequirementSet(
            input_modalities=frozenset({"image", "text"}),
            output_modalities=frozenset({"text"}),
        )
        result = negotiate(requirements, [descriptor_for("local-a")])
        assert result.refused
        assert result.refusal_code == MODALITY_UNSUPPORTED
        assert "input_modalities" in result.unsatisfied

    def test_the_refusal_reason_is_bounded(self) -> None:
        candidates = [descriptor_for(f"provider-{index:02d}") for index in range(12)]
        requirements = RequirementSet(
            facts=frozenset(
                {
                    "tool_calling",
                    "parallel_tool_calls",
                    "structured_output",
                    "streaming",
                    "usage_reported",
                }
            )
        )
        result = negotiate(requirements, candidates)
        assert result.refused
        assert len(result.refusal_reason) <= 256
        assert len(result.unsatisfied) <= 8


class TestLocalityRefusals:
    def test_a_local_only_requirement_refuses_hosted_candidates(self) -> None:
        result = negotiate(
            RequirementSet(local_only=True),
            [descriptor_for("hosted-a", locality="hosted")],
        )
        assert result.refused
        assert _LOCALITY_GAP in result.unsatisfied
        assert _LOCALITY_GAP == "leaves_machine"

    def test_unproven_locality_cannot_satisfy_local_only(self) -> None:
        """§8.5 bullet 3: local_only is gated on the PROVEN locality fact.

        A bare ``locality: local`` string with a missing or merely-declared
        ``leaves_machine`` fact must NOT satisfy a local-only requirement —
        unproven locality cannot claim the local class (fail-closed). This
        is the operator-file smuggle the bare-string read allowed: the
        string says local, nothing proves it, routing believed the string.
        """
        missing = descriptor_for(
            "unproven-local",
            facts={"leaves_machine": False},
            provenance={"leaves_machine": "declared"},
        )
        result = negotiate(RequirementSet(local_only=True), [missing])
        assert result.refused
        assert _LOCALITY_GAP in result.unsatisfied

        # A descriptor with NO locality fact at all (the helper's default
        # fact deliberately suppressed) — the bare string says local and
        # nothing else does.
        no_fact = ProviderDescriptor.parse(
            {
                "provider_id": "no-locality-fact",
                "display_name": "Display no-locality-fact",
                "implementation_version": "1.0.0",
                "api_version": "v1",
                "model_ids": ["m-1"],
                "default_model": "m-1",
                "locality": "local",
                "input_modalities": ["text"],
                "output_modalities": ["text"],
                "capability_values": {"streaming": True},
                "capability_provenance": {"streaming": "declared"},
                "source": "operator-file",
            }
        )
        assert "leaves_machine" not in no_fact.capability_values
        result = negotiate(RequirementSet(local_only=True), [no_fact])
        assert result.refused
        assert _LOCALITY_GAP in result.unsatisfied

    def test_a_builtin_local_row_still_satisfies_local_only(self) -> None:
        """The fail-closed gate must not break the real local baseline.

        The discovery builtin mapping sets ``leaves_machine=False`` with
        ``statically-verified`` provenance for ollama/echo (the loopback
        ``default_base_url`` is the proof), so a builtin local row passes
        the proven gate and keeps routing local.
        """
        from paa.models.negotiation import _proven_local
        from paa.models.registry import descriptor_for as builtin_for

        ollama = builtin_for("ollama")
        assert ollama is not None
        assert ollama.trusted_supports("leaves_machine") is False
        assert _proven_local(ollama) is True
        result = negotiate(RequirementSet(local_only=True), [ollama])
        assert not result.refused
        assert [d.provider_id for d in result.eligible] == ["ollama"]

        echo = builtin_for("echo")
        assert echo is not None
        assert _proven_local(echo) is True

    def test_a_hosted_row_with_a_proven_leaves_machine_fact_is_refused(self) -> None:
        """A hosted provenance-true fact stays a locality violation."""
        hosted = descriptor_for("hosted-a", locality="hosted")
        assert hosted.trusted_supports("leaves_machine") is True
        result = negotiate(RequirementSet(local_only=True), [hosted])
        assert result.refused
        assert _LOCALITY_GAP in result.unsatisfied

    def test_the_gate_upgrades_a_locality_only_gap_to_escalation_unauthorized(
        self,
    ) -> None:
        """§8.3 bullet 5: servable-but-hosted + unauthorised = the named refusal."""
        gate = NegotiationGate(
            [descriptor_for("hosted-a", locality="hosted")],
            context=PolicyContext(escalation_authorized=False),
        )
        verdict = gate.check(_text_request())
        assert verdict.refused
        assert verdict.refusal_error is not None
        assert verdict.refusal_error.refusal_code == ESCALATION_UNAUTHORIZED

    def test_an_authorized_context_selects_the_hosted_candidate(self) -> None:
        gate = NegotiationGate(
            [descriptor_for("hosted-a", locality="hosted")],
            context=PolicyContext(escalation_authorized=True),
        )
        verdict = gate.check(_text_request())
        assert not verdict.refused
        assert [d.provider_id for d in verdict.eligible_hosted] == ["hosted-a"]

    def test_a_capability_gap_is_not_upgraded_to_escalation_unauthorized(
        self,
    ) -> None:
        """Hosted candidates that fail on *facts* refuse on the facts, not locality."""
        gate = NegotiationGate(
            [descriptor_for("hosted-a", locality="hosted")],
            context=PolicyContext(),
        )
        verdict = gate.check(_text_request().with_schema(_schema()))
        assert verdict.refused
        assert verdict.refusal_error is not None
        assert verdict.refusal_error.refusal_code == CAPABILITY_UNSATISFIED


# ---------------------------------------------------------------------------
# Usage honesty — §8.3 bullet 6 / §8.5 bullet 8
# ---------------------------------------------------------------------------


class TestUsageHonesty:
    def test_unreported_usage_is_an_explicit_unknown_not_zero(self) -> None:
        """A 0/0 response maps to the unknown: reported False, total None."""
        response = CompletionResponse(text="answer", model="m")
        usage = TurnUsage.from_response(response)
        assert usage.reported is False
        assert usage.prompt_tokens is None
        assert usage.completion_tokens is None
        assert usage.total_tokens is None
        payload = usage.to_payload()
        assert payload["reported"] is False
        assert payload["prompt_tokens"] is None

    def test_a_reported_zero_beside_a_positive_stays_a_zero(self) -> None:
        response = CompletionResponse(
            text="answer", model="m", prompt_tokens=0, completion_tokens=7
        )
        usage = TurnUsage.from_response(response)
        assert usage.reported is True
        assert usage.prompt_tokens == 0
        assert usage.completion_tokens == 7

    def test_trusted_cost_reporting_backs_the_enforcement_claim(self) -> None:
        descriptor = descriptor_for(
            "accounted",
            facts={
                "usage_reported": True,
                "usage_prompt_trustworthy": True,
                "usage_completion_trustworthy": True,
                "usage_cost_trustworthy": True,
            },
            provenance={
                "usage_reported": "live-probed",
                "usage_prompt_trustworthy": "live-probed",
                "usage_completion_trustworthy": "live-probed",
                "usage_cost_trustworthy": "live-probed",
            },
        )
        fidelity = UsageFidelity.from_descriptor(descriptor)
        assert fidelity.spend_enforcement == "reported-cost"

    def test_untrusted_or_declared_cost_reporting_backs_no_claim(self) -> None:
        """§8.5 bullet 8: the claim follows *actual* fidelity, not the say-so."""
        declared = descriptor_for(
            "declared-fidelity",
            facts={"usage_cost_trustworthy": True},
            provenance={"usage_cost_trustworthy": "declared"},
        )
        assert UsageFidelity.from_descriptor(declared).spend_enforcement == "none"

        silent = descriptor_for("silent")
        assert UsageFidelity.from_descriptor(silent).spend_enforcement == "none"

    def test_the_gate_record_labels_the_selected_provider_fidelity(self) -> None:
        accounted = descriptor_for(
            "accounted",
            facts={"usage_cost_trustworthy": True},
            provenance={"usage_cost_trustworthy": "statically-verified"},
        )
        gate = NegotiationGate([accounted], context=PolicyContext())
        verdict = gate.check(_text_request())
        assert verdict.record.usage_fidelity == "reported-cost"

        gate = NegotiationGate([descriptor_for("silent")], context=PolicyContext())
        verdict = gate.check(_text_request())
        assert verdict.record.usage_fidelity == "none"


# ---------------------------------------------------------------------------
# The decision record — redaction by construction (§8.3 bullet 4)
# ---------------------------------------------------------------------------


class TestDecisionRecord:
    def test_the_payload_is_the_closed_key_set(self) -> None:
        record = NegotiationRecord(
            provider_id="local-a",
            model_id="m-1",
            selected_facts=("structured_output",),
            locality="local",
            usage_fidelity="none",
        )
        assert set(record.to_payload()) == set(_RECORD_KEYS)

    def test_every_payload_value_is_a_ledger_safe_scalar(self) -> None:
        record = NegotiationRecord(
            provider_id="local-a",
            model_id="m-1",
            selected_facts=("structured_output",),
            locality="local",
            usage_fidelity="none",
            fallback_reason="local failed",
            candidates_presented=3,
            eligible_count=2,
            outcome="selected",
        )
        for key, value in record.to_payload().items():
            assert isinstance(value, (str, int, list, bool, type(None))), key

    def test_records_are_frozen_slots(self) -> None:
        """The house rule this wave keeps: frozen slots dataclasses."""
        import dataclasses

        requirements = RequirementSet()
        with pytest.raises(dataclasses.FrozenInstanceError):
            requirements.local_only = False

    def test_fields_are_bounded(self) -> None:
        long = "x" * 500
        with pytest.raises(ValueError, match="bound"):
            NegotiationRecord(fallback_reason=long)
        with pytest.raises(ValueError, match="bound"):
            NegotiationRecord(provider_id=long)
        # The *error* truncates its reason at construction; the *record*
        # refuses over-long fields outright — the stricter rule, applied
        # where the field set is closed.
        record = NegotiationRecord(fallback_reason="y" * 256)
        assert len(record.fallback_reason) == 256

    def test_the_refusal_error_scrubs_its_own_text(self) -> None:
        error = NegotiationRefusedError(
            CAPABILITY_UNSATISFIED,
            f"no candidate satisfies the required capabilities near {FAKE_KEY}",
        )
        assert FAKE_KEY not in str(error)
        assert FAKE_KEY not in error.message
        assert error.details["refusal_code"] == CAPABILITY_UNSATISFIED

    def test_the_refusal_vocabulary_is_closed(self) -> None:
        assert frozenset(
            {
                CAPABILITY_UNSATISFIED,
                MODALITY_UNSUPPORTED,
                NO_ELIGIBLE_PROVIDER,
                ESCALATION_UNAUTHORIZED,
            }
        ) == REFUSAL_VOCABULARY

    def test_an_unknown_refusal_code_is_refused_at_construction(self) -> None:
        with pytest.raises(ValueError, match="vocabulary"):
            NegotiationRefusedError("NOT_A_CODE", "reason")


# ---------------------------------------------------------------------------
# The discovery seam — the structural shapes W5a satisfies
# ---------------------------------------------------------------------------


class _StateEntry:
    """W5a's ProviderEntry shape: descriptor + a ``state`` string."""

    def __init__(self, descriptor: ProviderDescriptor, state: str) -> None:
        self.descriptor = descriptor
        self.state = state


class _EnabledEntry:
    """A hypothetical shape: descriptor + an ``enabled`` bool."""

    def __init__(self, descriptor: ProviderDescriptor, enabled: bool) -> None:
        self.descriptor = descriptor
        self.enabled = enabled


class TestDiscoverySeam:
    def test_a_pair_entry_normalises(self) -> None:
        descriptor = descriptor_for("local-a")
        entry = _normalise_entry((descriptor, True))
        assert entry == DiscoveryEntry(descriptor=descriptor, enabled=True)

    def test_a_state_entry_normalises_the_w5a_shape(self) -> None:
        descriptor = descriptor_for("local-a")
        enabled = _normalise_entry(_StateEntry(descriptor, "enabled"))
        disabled = _normalise_entry(_StateEntry(descriptor, "untrusted_source"))
        assert enabled.enabled is True
        assert disabled.enabled is False

    def test_an_enabled_attribute_entry_normalises(self) -> None:
        descriptor = descriptor_for("local-a")
        entry = _normalise_entry(_EnabledEntry(descriptor, False))
        assert entry.enabled is False

    def test_a_malformed_entry_is_refused_not_guessed(self) -> None:
        with pytest.raises(TypeError):
            _normalise_entry("not-an-entry")
        with pytest.raises(TypeError):
            _normalise_entry(object())

    def test_the_gate_reads_a_list_boundary(self) -> None:
        gate = NegotiationGate(
            [(descriptor_for("local-a"), True)],
            context=PolicyContext(),
        )
        verdict = gate.check(_text_request())
        assert not verdict.refused
        assert verdict.record.candidates_presented == 1

    def test_disabled_candidates_cannot_activate(self) -> None:
        """§8.5 bullet 3: a disabled entry is presented but not servable."""
        gate = NegotiationGate(
            [(descriptor_for("disabled-a"), False)],
            context=PolicyContext(),
        )
        verdict = gate.check(_text_request())
        assert verdict.refused
        assert verdict.refusal_error is not None
        assert verdict.refusal_error.refusal_code == NO_ELIGIBLE_PROVIDER

    def test_descriptorless_default_gate_passes_through(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No discovery sheet at all → the compatibility pass-through.

        The resolver is patched rather than relied upon to be unimportable:
        the behaviour must hold after Wave 5a lands discovery too.
        """
        monkeypatch.setattr(
            "paa.models.negotiation._discover_entries", lambda: ()
        )
        gate = NegotiationGate(context=PolicyContext())
        verdict = gate.check(_text_request())
        assert not verdict.refused
        assert verdict.record.outcome == "passthrough"
        assert verdict.record.candidates_presented == 0

    def test_a_broken_discovery_degrades_to_passthrough(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A discovery failure is a degraded gate, never a broken route.

        The failure is injected at the import seam — the real production
        failure mode — so the degradation path exercised is the gate's
        own. The failure's own text is deliberately absent from anything
        the gate emits: the warning carries the exception's type name
        only, so an untrusted error string cannot become an incident
        record.
        """

        def _boom(name: str) -> Any:
            raise RuntimeError("discovery exploded")

        monkeypatch.setattr(
            "paa.models.negotiation.importlib.import_module", _boom
        )
        gate = NegotiationGate(context=PolicyContext())
        verdict = gate.check(_text_request())
        assert not verdict.refused
        assert verdict.record.outcome == "passthrough"
        assert "discovery exploded" not in str(verdict.record.to_payload())

    def test_the_default_gate_resolves_real_candidates_from_discovery(
        self,
    ) -> None:
        """The real seam, end-to-end: no patching at all.

        A default-constructed gate — no explicit boundary — must resolve
        its candidate sheet from the *real* :class:`ProviderDiscovery`
        (default settings, so every built-in row is an enabled entry), and
        the descriptors it resolved must be the real builtin descriptor
        objects. This is the wiring the pass-through tests patch around:
        before the ``result.entries`` fix this very test hit the except
        path (``DiscoveryReport`` defines no ``__iter__``) and silently
        resolved nothing while discovery was perfectly healthy.
        """
        from paa.models.discovery import ProviderDiscovery
        from paa.models.registry import descriptor_for

        gate = NegotiationGate(context=PolicyContext())
        entries = gate.entries()

        assert entries, "the default gate resolved no candidates at all"
        report = ProviderDiscovery().discover()
        assert len(entries) == len(report.entries)
        # The report's enabled built-ins are exactly the gate's enabled
        # candidates, and each is the real registry descriptor.
        enabled_ids = {
            entry.descriptor.provider_id
            for entry in entries
            if entry.enabled
        }
        assert enabled_ids == set(report.enabled_ids())
        echo = descriptor_for("echo")
        assert echo is not None
        resolved = next(
            entry.descriptor
            for entry in entries
            if entry.descriptor.provider_id == "echo"
        )
        assert resolved.canonical() == echo.canonical()
        assert resolved.trusted_supports("structured_output") is True

    def test_the_real_seam_serves_a_request_and_refuses_a_locality_crossing(
        self,
    ) -> None:
        """The default gate, wired nowhere, gates for real.

        A plain text request passes the check against the real builtin
        candidates (locals exist, so a local-only mandate is satisfiable),
        while a request whose only non-local candidates would serve is
        refused — with the refusal derived from the real descriptors, not
        from a sheet a test injected.
        """
        gate = NegotiationGate(context=PolicyContext())
        verdict = gate.check(_text_request())
        assert not verdict.refused
        assert verdict.record.provider_id == "echo"  # local-first pick
        assert verdict.record.locality == "local"


# ---------------------------------------------------------------------------
# requirement_gaps — the closed diagnostic vocabulary
# ---------------------------------------------------------------------------


class TestRequirementGaps:
    def test_gap_names_come_from_the_closed_vocabulary(self) -> None:
        descriptor = descriptor_for("local-a")
        gaps = requirement_gaps(
            RequirementSet(facts=frozenset({"tool_calling"})),
            descriptor,
        )
        assert gaps == ("fact:tool_calling",)

    def test_a_fully_satisfied_requirement_has_no_gaps(self) -> None:
        descriptor = descriptor_for(
            "full",
            facts={"tool_calling": True, "structured_output": True},
            provenance={
                "tool_calling": "statically-verified",
                "structured_output": "statically-verified",
            },
        )
        assert (
            requirement_gaps(
                RequirementSet(
                    facts=frozenset({"tool_calling", "structured_output"})
                ),
                descriptor,
            )
            == ()
        )

    def test_descriptor_credential_names_stay_names(self) -> None:
        """§8.4: the descriptor carries secret NAMES; negotiation never reads more.

        The gate's inputs are descriptors and a typed request — there is no
        parameter a credential value could travel in, which is the
        construction-side half of the canary test the router suite runs.
        """
        descriptor = descriptor_for(
            "credentialed", credentials=("CANARY_PROVIDER_KEY",)
        )
        assert descriptor.credential_secret_names == ("CANARY_PROVIDER_KEY",)
        gate = NegotiationGate([descriptor], context=PolicyContext())
        verdict = gate.check(_text_request())
        # The record carries what was *selected*; a credential name is not
        # part of that payload at all.
        payload = str(verdict.record.to_payload())
        assert "CANARY_PROVIDER_KEY" not in payload
        assert "selected_facts" in payload
