"""The §7.2 specialist package contract, parsed.

The declaration (:class:`~paa.marketplace.specialist_package.
SpecialistDeclaration`) is the closed manifest every specialist gate
validates against, so these tests pin its edges: what parses, what is
refused, what the canonical manifest digest covers, and the honesty
properties (the signature-algorithm trust flag, the frozen evidence
record) the installer leans on.
"""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import pytest

from paa.marketplace.specialist_package import (
    MANIFEST_SCHEMA_VERSION,
    SPECIALIST_PACKAGE_KIND,
    TRUSTED_SIGNATURE_ALGORITHM,
    InstallGateEvidence,
    SpecialistDeclaration,
)


def _raw(**over: object) -> dict[str, Any]:
    """A minimal valid declaration, as ``specialist.json`` would carry it."""
    base: dict[str, Any] = {
        "package_name": "demo.specialist",
        "package_version": "1.0.0",
        "content_digest": "a" * 64,
        "publisher_key_id": "test-key-1",
        "signature_algorithm": TRUSTED_SIGNATURE_ALGORITHM,
        "manifest_schema_version": MANIFEST_SCHEMA_VERSION,
        "implementation_entrypoint": "main.py",
        "runtime_range": ">=3.11",
        "subagent_manifest_id": "demo.specialist",
        "subagent_manifest_version": "1.0.0",
        "declared_capabilities": ["echo"],
        "harness_kind": "internal",
        "mediation_mode": "none",
        "evidence_tier_cap": "T1",
        "known_bypass_paths": [],
        "write_scope": [],
        "env_allowlist": [],
        "required_permissions": [],
        "resume_policy": "none",
        "idempotency_semantics": "at-most-once per invocation id",
        "eval_corpus_version": "0.1.0",
        "eval_min_score": 0.95,
    }
    base.update(over)
    return base


class TestParse:
    def test_a_minimal_declaration_parses_with_its_defaults(self) -> None:
        d = SpecialistDeclaration.parse(_raw())
        assert d.package_name == "demo.specialist"
        assert d.package_version == "1.0.0"
        assert d.dependency_pins == {}
        assert d.requires_paa == ""
        assert d.wall_clock_limit_s is None
        assert d.concurrency_cap is None
        assert d.token_budget is None
        assert d.spend_ceiling_usd is None
        assert d.limit_enforcement == {}
        assert d.input_schema_ref == ""
        assert d.output_schema_ref == ""
        assert d.declared_capabilities == frozenset({"echo"})

    def test_the_kind_constant_is_the_specialist_kind(self) -> None:
        assert SPECIALIST_PACKAGE_KIND == "specialist"

    def test_unknown_fields_are_refused_closed(self) -> None:
        with pytest.raises(ValueError, match="unknown field"):
            SpecialistDeclaration.parse(_raw(sneaky_grant="all-the-authority"))

    def test_missing_required_fields_are_refused(self) -> None:
        raw = _raw()
        del raw["eval_min_score"]
        with pytest.raises(ValueError, match="missing field"):
            SpecialistDeclaration.parse(raw)

    def test_identity_shapes_are_closed(self) -> None:
        for field, bad in (
            ("package_name", "../evil"),
            ("package_name", "UpperCase"),
            ("package_version", "1.0"),
            ("content_digest", "not-a-digest"),
            ("subagent_manifest_version", "one"),
            ("manifest_schema_version", "1"),
            ("eval_corpus_version", ""),
        ):
            with pytest.raises(ValueError):
                SpecialistDeclaration.parse(_raw(**{field: bad}))

    def test_the_entrypoint_may_not_traverse_or_anchor(self) -> None:
        for entry in ("../evil.py", "/abs/main.py", "a/../../b.py"):
            with pytest.raises(ValueError, match="implementation_entrypoint"):
                SpecialistDeclaration.parse(_raw(implementation_entrypoint=entry))

    def test_vocabularies_are_closed(self) -> None:
        for field, bad in (
            ("evidence_tier_cap", "T9"),
            ("mediation_mode", "unmediated"),  # the manifests' word, not the contract's
            ("resume_policy", "rewind"),
        ):
            with pytest.raises(ValueError):
                SpecialistDeclaration.parse(_raw(**{field: bad}))

    def test_unhashable_vocabulary_values_raise_value_error(self) -> None:
        """A list or dict in a vocabulary field is malformed input, so parse
        raises ValueError — never the TypeError a raw membership test would
        raise for an unhashable value (parse raises ValueError for EVERY
        malformed input; the archive never chooses the exception type)."""
        for field in ("evidence_tier_cap", "mediation_mode", "resume_policy"):
            for bad in (["T1"], {"tier": "T1"}):
                with pytest.raises(ValueError, match=field):
                    SpecialistDeclaration.parse(_raw(**{field: bad}))

    def test_the_score_is_a_probability(self) -> None:
        for bad in (1.5, -0.1, True, "0.9"):
            with pytest.raises(ValueError, match="eval_min_score"):
                SpecialistDeclaration.parse(_raw(eval_min_score=bad))
        parsed = SpecialistDeclaration.parse(_raw(eval_min_score=0))
        assert parsed.eval_min_score == 0.0

    def test_identifier_lists_must_be_identifiers(self) -> None:
        with pytest.raises(ValueError, match="write_scope"):
            SpecialistDeclaration.parse(_raw(write_scope=["../ledger"]))

    def test_limit_enforcement_authorities_are_closed(self) -> None:
        with pytest.raises(ValueError, match="limit_enforcement"):
            SpecialistDeclaration.parse(
                _raw(limit_enforcement={"token_budget": "the-model"})
            )

    def test_positive_limits_and_a_positive_spend_ceiling(self) -> None:
        with pytest.raises(ValueError, match="concurrency_cap"):
            SpecialistDeclaration.parse(_raw(concurrency_cap=0))
        with pytest.raises(ValueError, match="spend_ceiling_usd"):
            SpecialistDeclaration.parse(_raw(spend_ceiling_usd=0))

    def test_dependency_pins_map_names_to_nonempty_specs(self) -> None:
        with pytest.raises(ValueError, match="dependency_pins"):
            SpecialistDeclaration.parse(_raw(dependency_pins={"x": ""}))

    def test_dependency_pin_specs_are_bounded(self) -> None:
        with pytest.raises(ValueError, match="dependency_pins"):
            SpecialistDeclaration.parse(_raw(dependency_pins={"x": "=" + "9" * 64}))
        parsed = SpecialistDeclaration.parse(
            _raw(dependency_pins={"x": "=" + "9" * 63})  # exactly 64 chars
        )
        assert parsed.dependency_pins == {"x": "=" + "9" * 63}

    def test_limit_enforcement_keys_are_known_limit_names(self) -> None:
        # A typo'd limit name ("tokon_budget") would silently carry no
        # authority, so an unknown key refuses like an unknown value.
        with pytest.raises(ValueError, match="limit_enforcement"):
            SpecialistDeclaration.parse(
                _raw(limit_enforcement={"tokon_budget": "operator"})
            )
        parsed = SpecialistDeclaration.parse(
            _raw(limit_enforcement={"token_budget": "provider-side"})
        )
        assert parsed.limit_enforcement == {"token_budget": "provider-side"}
        for name in ("wall_clock_limit_s", "concurrency_cap", "spend_ceiling_usd"):
            assert SpecialistDeclaration.parse(
                _raw(limit_enforcement={name: "paa"})
            ).limit_enforcement == {name: "paa"}

    def test_runtime_range_must_be_a_nonempty_range_string(self) -> None:
        with pytest.raises(ValueError, match="runtime_range"):
            SpecialistDeclaration.parse(_raw(runtime_range=""))

    def test_signature_algorithm_takes_a_bounded_word(self) -> None:
        with pytest.raises(ValueError, match="signature_algorithm"):
            SpecialistDeclaration.parse(_raw(signature_algorithm="Ed25519!"))

    def test_the_signature_trust_flag_holds_only_for_ed25519(self) -> None:
        assert SpecialistDeclaration.parse(_raw()).trusted_signature is True
        hmac_decl = SpecialistDeclaration.parse(_raw(signature_algorithm="hmac-sha256"))
        assert hmac_decl.trusted_signature is False


class TestCanonical:
    def test_the_canonical_form_is_order_independent(self) -> None:
        a = SpecialistDeclaration.parse(_raw())
        shuffled = _raw()
        items = list(shuffled.items())[::-1]
        b = SpecialistDeclaration.parse(dict(items))
        assert a.canonical() == b.canonical()

    def test_the_canonical_form_binds_every_field(self) -> None:
        a = SpecialistDeclaration.parse(_raw())
        b = SpecialistDeclaration.parse(_raw(eval_min_score=0.5))
        c = SpecialistDeclaration.parse(_raw(write_scope=["ledger"]))
        assert len({a.canonical(), b.canonical(), c.canonical()}) == 3

    def test_the_canonical_form_is_deterministic_json(self) -> None:
        d = SpecialistDeclaration.parse(_raw())
        payload = json.loads(d.canonical().decode("utf-8"))
        assert payload["package_name"] == "demo.specialist"
        assert payload["declared_capabilities"] == ["echo"]  # sorted


class TestInstallGateEvidence:
    def test_the_evidence_record_is_frozen_and_slotted(self) -> None:
        e = InstallGateEvidence(gate="signature", passed=True, detail="ok")
        assert e.digests == {}
        with pytest.raises(dataclasses.FrozenInstanceError):
            e.passed = False  # type: ignore[misc]
        # Slotted: the record carries no per-instance dict, so nothing a
        # caller does can grow fields onto it after the fact.
        assert not hasattr(e, "__dict__")
