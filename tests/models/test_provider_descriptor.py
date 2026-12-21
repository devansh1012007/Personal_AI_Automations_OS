"""The frozen §8.2 descriptor contract: closed parse, provenance-gated trust.

These tests pin :mod:`paa.models.provider_descriptor` as a *contract*: the
vocabulary is closed (unknown fields and unknown facts are parse errors), a
value without provenance is a parse error rather than a silent ``declared``,
and :meth:`ProviderDescriptor.trusted_supports` is where "must not advertise a
stronger capability than it can prove" (§8.2 closing rule) becomes code — a
``declared``/``assumed`` true is never routing-eligible.

Discovery-level honesty (untrusted sources, locality contradictions) lives in
:mod:`tests.models.test_discovery`; this file pins what the descriptor itself
guarantees.
"""

from __future__ import annotations

from typing import Any

import pytest

from paa.models.provider_descriptor import (
    ASSUMED,
    DECLARED,
    FACT_KEYS,
    STATICALLY_VERIFIED,
    TRUSTED_PROVENANCES,
    DescriptorProvenance,
    ProviderDescriptor,
)


def _raw(**overrides: Any) -> dict[str, Any]:
    """A minimal valid descriptor payload; tests override the interesting bits."""
    payload: dict[str, Any] = {
        "provider_id": "acme",
        "display_name": "Acme",
        "implementation_version": "1.2.3",
        "api_version": "chat-completions.v1",
        "model_ids": ["acme-mini"],
        "default_model": "acme-mini",
        "locality": "hosted",
        "input_modalities": ["text"],
        "output_modalities": ["text"],
        "capability_values": {
            "streaming": True,
            "leaves_machine": True,
        },
        "capability_provenance": {
            "streaming": "declared",
            "leaves_machine": "declared",
        },
        "source": "operator-file",
    }
    payload.update(overrides)
    return payload


def test_parse_builds_a_frozen_descriptor_with_defaults() -> None:
    descriptor = ProviderDescriptor.parse(_raw())

    assert descriptor.provider_id == "acme"
    assert descriptor.model_ids == ("acme-mini",)
    assert descriptor.source == "operator-file"
    # The contract type is frozen slots: immutable, no __dict__.
    with pytest.raises((AttributeError, TypeError)):
        descriptor.provider_id = "other"  # type-checkers refuse; runtime must too
    assert descriptor.leaves_machine is True


def test_parse_refuses_fields_outside_the_closed_vocabulary() -> None:
    with pytest.raises(ValueError, match="unknown field"):
        ProviderDescriptor.parse(_raw(negotiation_notes="trust me"))


def test_parse_refuses_a_fact_value_without_provenance() -> None:
    raw = _raw()
    raw["capability_values"] = {**raw["capability_values"], "tool_calling": True}

    with pytest.raises(ValueError, match="missing provenance"):
        ProviderDescriptor.parse(raw)


def test_parse_refuses_unknown_fact_keys_and_provenances() -> None:
    with pytest.raises(ValueError, match="must be in FACT_KEYS"):
        ProviderDescriptor.parse(
            _raw(capability_values={"telepathy": True},
                 capability_provenance={"telepathy": "declared"})
        )
    with pytest.raises(ValueError, match="not a known provenance"):
        ProviderDescriptor.parse(
            _raw(capability_values={"streaming": True},
                 capability_provenance={"streaming": "vibes"})
        )


def test_parse_refuses_a_credential_value_in_place_of_a_name() -> None:
    # §8.4: descriptors carry secret NAMES. A payload that looks like it is
    # carrying a value is refused outright, not sanitised — wherever in the
    # descriptor it hides (shape-legal string fields included).
    with pytest.raises(ValueError, match="credential VALUE"):
        ProviderDescriptor.parse(_raw(retry_policy="auth: api_key=sk-live-1"))
    with pytest.raises(ValueError, match="credential VALUE"):
        ProviderDescriptor.parse(_raw(display_name="Acme (Bearer sk-live-1)"))
    with pytest.raises(ValueError, match="credential VALUE"):
        ProviderDescriptor.parse(
            _raw(
                pricing={
                    "amount_usd_per_1k_input_tokens": 0.0,
                    "amount_usd_per_1k_output_tokens": 0.0,
                    "source": "api_key=sk-live-1",
                    "verified_at": "2026-01-01",
                },
            )
        )


def test_the_leak_scan_catches_provider_key_shapes_in_free_text() -> None:
    """A bare ``sk-`` key needs no ``api_key=`` around it to be a value.

    ``display_name="sk-live-SECRET987..."`` and a rate-limit note quoting
    ``sk-proj-abc123...`` both parsed clean before the scan widened: the
    old two-literal check saw neither.
    """
    # A key in the display name: refused, and the diagnostic names the field.
    with pytest.raises(ValueError, match="display_name") as caught:
        ProviderDescriptor.parse(_raw(display_name="sk-live-SECRET987abcdef012"))
    assert "credential VALUE" in str(caught.value)

    # The same key in a rate-limit note: refused through the flattened scan.
    with pytest.raises(ValueError, match="credential VALUE"):
        ProviderDescriptor.parse(
            _raw(
                rate_limit_facts={
                    "note": "rotates like sk-proj-abc123def456ghi789jkl"
                }
            )
        )

    # The header form with a tab after the scheme word.
    with pytest.raises(ValueError, match="credential VALUE"):
        ProviderDescriptor.parse(_raw(retry_policy="Bearer\tsk-anything-long"))


def test_the_leak_scan_spares_digests_and_secret_names() -> None:
    """The heuristic refuses values, not the long hex and names it sits beside.

    A sha256 digest in a pricing source is legitimate content (and a
    package ``source`` carries one by construction); an UPPER_SNAKE secret
    name is the contract's own shape. Neither may the widened scan refuse.
    """
    digest = "a" * 64  # pure hex, sha256-shaped
    priced = ProviderDescriptor.parse(
        _raw(
            pricing={
                "amount_usd_per_1k_input_tokens": 0.5,
                "amount_usd_per_1k_output_tokens": 1.5,
                "source": f"verified tariff sheet sha256:{digest}",
                "verified_at": "2026-12-01",
            },
        )
    )
    assert priced.pricing is not None
    assert digest in priced.pricing.source

    # A package source is digest-bearing by construction and must parse.
    packaged = ProviderDescriptor.parse(
        _raw(source=f"package:acme@{digest}")
    )
    assert packaged.source.endswith(digest)

    # UPPER_SNAKE secret names are names, even long ones.
    named = ProviderDescriptor.parse(
        _raw(credential_secret_names=["ACME_PROVIDER_LONG_SECRET_NAME"])
    )
    assert named.credential_secret_names == ("ACME_PROVIDER_LONG_SECRET_NAME",)


def test_parse_refuses_a_bad_source_shape() -> None:
    for source in ("builtin-forge", "package:acme@deadbeef", "acme", 7):
        with pytest.raises(ValueError, match="source"):
            ProviderDescriptor.parse(_raw(source=source))


def test_parse_refuses_default_model_outside_model_ids() -> None:
    with pytest.raises(ValueError, match="default_model"):
        ProviderDescriptor.parse(_raw(default_model="acme-max"))


def test_parse_refuses_modalities_outside_the_vocabulary() -> None:
    with pytest.raises(ValueError, match="input_modalities"):
        ProviderDescriptor.parse(_raw(input_modalities=["smell"]))


def test_parse_refuses_a_missing_required_field() -> None:
    raw = _raw()
    del raw["capability_provenance"]
    with pytest.raises(ValueError, match="missing field"):
        ProviderDescriptor.parse(raw)


def test_parse_refuses_a_bad_semver_implementation_version() -> None:
    for version in ("1.2", "v1.2.3", "1.2.3.4", "1.2.x"):
        with pytest.raises(ValueError, match="implementation_version"):
            ProviderDescriptor.parse(_raw(implementation_version=version))


def test_parse_refuses_a_bad_api_version_shape() -> None:
    for api in ("", "-leading", "UPPER.V1", "a" * 80, "spaced v1"):
        with pytest.raises(ValueError, match="api_version"):
            ProviderDescriptor.parse(_raw(api_version=api))


def test_parse_refuses_lowercase_credential_secret_names() -> None:
    with pytest.raises(ValueError, match="UPPER_SNAKE"):
        ProviderDescriptor.parse(
            _raw(credential_secret_names=["openai_api_key"])
        )


def test_parse_refuses_bad_timeout_shapes() -> None:
    # bool is an int subclass — it must still be refused as a timeout.
    with pytest.raises(ValueError, match="timeout_s"):
        ProviderDescriptor.parse(_raw(timeout_s=True))
    with pytest.raises(ValueError, match="timeout_s"):
        ProviderDescriptor.parse(_raw(timeout_s=0))
    with pytest.raises(ValueError, match="timeout_s"):
        ProviderDescriptor.parse(_raw(timeout_s=1.5))
    assert ProviderDescriptor.parse(_raw(timeout_s=30)).timeout_s == 30


def test_parse_refuses_a_malformed_last_verified() -> None:
    # The contract is a *shape* check (ISO ``YYYY-MM-DD``), not calendar
    # validation: ``2026-13-99`` matches the shape and parses — pinned
    # here so the shape-only rule is a stated fact, not an accident.
    with pytest.raises(ValueError, match="last_verified"):
        ProviderDescriptor.parse(_raw(last_verified="yesterday"))
    with pytest.raises(ValueError, match="last_verified"):
        ProviderDescriptor.parse(_raw(last_verified="2026-1-1"))
    assert ProviderDescriptor.parse(
        _raw(last_verified="2026-13-99")
    ).last_verified == "2026-13-99"
    # Empty (the default) and an ISO date parse.
    assert ProviderDescriptor.parse(_raw()).last_verified == ""
    assert ProviderDescriptor.parse(_raw(last_verified="2026-12-01"))


def test_descriptor_for_unknown_is_none() -> None:
    from paa.models.registry import descriptor_for

    assert descriptor_for("unknown") is None
    assert descriptor_for("") is None


def test_fact_keys_cover_every_trust_gated_feature() -> None:
    # The negotiation vocabulary and the descriptor vocabulary cannot drift.
    for fact in (
        "streaming",
        "structured_output",
        "tool_calling",
        "leaves_machine",
        "usage_reported",
    ):
        assert fact in FACT_KEYS


def test_trusted_supports_refuses_declared_true() -> None:
    # §8.2 closing rule as code: a declared-true fact satisfies no requirement.
    descriptor = ProviderDescriptor.parse(_raw())

    assert descriptor.capability_values["streaming"] is True
    assert descriptor.capability_provenance["streaming"] is DECLARED
    assert descriptor.trusted_supports("streaming") is False


def test_trusted_supports_accepts_statically_verified_true() -> None:
    descriptor = ProviderDescriptor.parse(
        _raw(
            capability_values={"streaming": True, "leaves_machine": True},
            capability_provenance={
                "streaming": "statically-verified",
                "leaves_machine": "declared",
            },
        )
    )

    assert descriptor.trusted_supports("streaming") is True
    assert descriptor.trusted_supports("leaves_machine") is False
    assert descriptor.trusted_supports("tool_calling") is False  # absent fact


def test_trusted_supports_honours_override_provenance() -> None:
    values = {"streaming": True, "leaves_machine": True}
    provenance = {"streaming": "declared", "leaves_machine": "declared"}
    declared_only = ProviderDescriptor.parse(
        _raw(
            capability_values=values,
            capability_provenance=provenance,
            model_overrides=[
                {
                    "model_id": "acme-mini",
                    "values": {"streaming": True},
                    "provenance": "declared",
                }
            ],
        )
    )
    verified_override = ProviderDescriptor.parse(
        _raw(
            capability_values=values,
            capability_provenance=provenance,
            model_overrides=[
                {
                    "model_id": "acme-mini",
                    "values": {"streaming": True},
                    "provenance": "live-probed",
                }
            ],
        )
    )

    # An override's provenance gates it exactly like a provider-level fact.
    assert declared_only.trusted_supports("streaming", "acme-mini") is False
    assert verified_override.trusted_supports("streaming", "acme-mini") is True
    # A model without an override falls through to the provider-level fact.
    assert verified_override.trusted_supports("streaming", "acme-max") is False


def test_assumed_provenance_is_never_routing_eligible() -> None:
    descriptor = ProviderDescriptor.parse(
        _raw(
            capability_values={"streaming": True, "leaves_machine": True},
            capability_provenance={"streaming": "assumed", "leaves_machine": "assumed"},
        )
    )

    assert descriptor.capability_provenance["streaming"] is ASSUMED
    assert descriptor.trusted_supports("streaming") is False


def test_trusted_provenances_are_exactly_the_provable_ones() -> None:
    assert frozenset(
        {STATICALLY_VERIFIED, DescriptorProvenance.LIVE_PROBED}
    ) == TRUSTED_PROVENANCES
    assert DECLARED not in TRUSTED_PROVENANCES
    assert ASSUMED not in TRUSTED_PROVENANCES


def test_canonical_form_is_deterministic_and_content_addressed() -> None:
    base = ProviderDescriptor.parse(_raw())
    reordered = ProviderDescriptor.parse(
        _raw(input_modalities=["text"], output_modalities=["text"])
    )
    different = ProviderDescriptor.parse(_raw(display_name="Acme Corp"))

    # Key order and set order do not matter; content does.
    assert base.canonical() == reordered.canonical()
    assert base.canonical() != different.canonical()
    assert base.canonical() == base.canonical()  # stable across calls


def test_parse_requires_pricing_to_be_sourced_and_timestamped() -> None:
    # §8.2: pricing only when sourced and timestamped — both are enforced.
    with pytest.raises(ValueError, match="verified_at"):
        ProviderDescriptor.parse(
            _raw(
                pricing={
                    "amount_usd_per_1k_input_tokens": 0.5,
                    "amount_usd_per_1k_output_tokens": 1.5,
                    "source": "acme price page",
                    "verified_at": "sometime",
                }
            )
        )
    priced = ProviderDescriptor.parse(
        _raw(
            pricing={
                "amount_usd_per_1k_input_tokens": 0.5,
                "amount_usd_per_1k_output_tokens": 1.5,
                "source": "acme price page",
                "verified_at": "2026-12-01",
            },
            last_verified="2026-12-01",
        )
    )

    assert priced.pricing is not None
    assert priced.pricing.verified_at == "2026-12-01"
