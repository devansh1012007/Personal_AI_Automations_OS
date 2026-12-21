"""The provider descriptor contract (interop spec §8.2): typed, versioned facts.

A :class:`ProviderDescriptor` is one provider's capability sheet: identity,
model list, locality, modalities, limits, feature support with *provenance*,
credential secret NAMES (never values), operational facts and pricing only
when sourced and timestamped. The static :data:`paa.models.registry.KNOWN_PROVIDERS`
table stays the trusted built-in baseline (§8.1); descriptors are the additive
discovery layer on top — a package's self-description is never proof of its
capabilities (§8.1 closing rule), so every fact carries where it came from.

Provenance ordering (§8.2 closing rule): a runtime must not advertise a
stronger capability than it can prove. Only :data:`STATICALLY_VERIFIED` and
:data:`LIVE_PROBED` facts are routing-eligible (:data:`TRUSTED_PROVENANCES`);
:data:`DECLARED` and :data:`ASSUMED` facts are diagnostic-only and must never
satisfy a negotiation requirement.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Final

__all__ = [
    "ASSUMED",
    "DECLARED",
    "FACT_KEYS",
    "LIVE_PROBED",
    "MODALITIES",
    "STATICALLY_VERIFIED",
    "TRUSTED_PROVENANCES",
    "CapabilityOverride",
    "DescriptorProvenance",
    "PricingFact",
    "ProviderDescriptor",
]

_SEMVER = r"\d+\.\d+\.\d+"
_ID = r"[a-z0-9][a-z0-9._-]{0,63}"
_BOUNDED = 256

#: §8.1: discovery is additive over the static table; a descriptor names its
#: source so an operator can see builtin vs package vs operator-file facts.
_SOURCES = frozenset({"builtin", "operator-file"})


class DescriptorProvenance(str, Enum):
    """Where a capability fact's truth came from (§8.2)."""

    DECLARED = "declared"
    STATICALLY_VERIFIED = "statically-verified"
    LIVE_PROBED = "live-probed"
    ASSUMED = "assumed"


DECLARED = DescriptorProvenance.DECLARED
STATICALLY_VERIFIED = DescriptorProvenance.STATICALLY_VERIFIED
LIVE_PROBED = DescriptorProvenance.LIVE_PROBED
ASSUMED = DescriptorProvenance.ASSUMED

#: Facts routing may rely on (§8.2: never advertise stronger than provable).
TRUSTED_PROVENANCES: frozenset[DescriptorProvenance] = frozenset(
    {STATICALLY_VERIFIED, LIVE_PROBED}
)

#: The modalities a descriptor can declare for input or output (§9 aligns).
MODALITIES: frozenset[str] = frozenset(
    {"text", "image", "audio", "video", "file"}
)

#: The closed fact-key vocabulary (:data:`FACT_KEYS`).
FACT_KEYS: frozenset[str] = frozenset(
    {
        "streaming",
        "structured_output",
        "tool_calling",
        "parallel_tool_calls",
        "usage_reported",
        "usage_prompt_trustworthy",
        "usage_completion_trustworthy",
        "usage_cost_trustworthy",
        "leaves_machine",
    }
)

_DESCRIPTOR_KEYS = frozenset(
    {
        "provider_id",
        "display_name",
        "implementation_version",
        "api_version",
        "model_ids",
        "default_model",
        "locality",
        "input_modalities",
        "output_modalities",
        "context_window_tokens",
        "max_output_tokens",
        "capability_values",
        "capability_provenance",
        "model_overrides",
        "credential_secret_names",
        "credential_scopes",
        "rate_limit_facts",
        "retry_policy",
        "timeout_s",
        "pricing",
        "source",
        "last_verified",
    }
)

_REQUIRED_KEYS = frozenset(
    {
        "provider_id",
        "display_name",
        "implementation_version",
        "api_version",
        "model_ids",
        "default_model",
        "locality",
        "input_modalities",
        "output_modalities",
        "capability_values",
        "capability_provenance",
        "source",
    }
)


@dataclass(frozen=True, slots=True)
class PricingFact:
    """Spend metadata — only ever present when sourced and timestamped (§8.2)."""

    amount_usd_per_1k_input_tokens: float
    amount_usd_per_1k_output_tokens: float
    source: str
    verified_at: str  # ISO-8601 date; empty is refused by parse


@dataclass(frozen=True, slots=True)
class CapabilityOverride:
    """Model-specific capability overrides over the provider-level facts.

    ``values`` may only use :data:`FACT_KEYS` keys; the override's provenance
    applies to the whole override set (documented honesty: a mixed-provenance
    override must be split into separate override entries).
    """

    model_id: str
    values: Mapping[str, bool]
    provenance: DescriptorProvenance


def _identifier_list(raw: Mapping[str, object], name: str) -> tuple[str, ...]:
    value = raw[name]
    if not isinstance(value, list) or not all(
        isinstance(item, str) and re.fullmatch(_ID, item) for item in value
    ):
        raise ValueError(f"{name}: must be a list of identifier strings")
    return tuple(dict.fromkeys(item for item in value if isinstance(item, str)))


#: Credential-VALUE shapes the leak scan refuses (§8.4). Deliberately a
#: *heuristic*, not a proof: it must catch the shapes real providers write
#: keys in, while leaving alone the long non-secrets a descriptor
#: legitimately carries (sha256 digests, UPPER_SNAKE secret names).
_LEAK_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    # Provider key material (``sk-proj-...``, ``sk-ant-...``) — 16+ payload
    # chars so an ``sk-``-prefixed model name stays parseable.
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),
    # The header form, with any whitespace after the scheme word.
    re.compile(r"Bearer\s", re.IGNORECASE),
    # The key-named assignment forms: ``api_key=`` / ``API-KEY:`` / ... .
    re.compile(r"api[_-]?key\s*[:=]", re.IGNORECASE),
    # Base64-ish runs of 40+ chars. A *pure-hex* run that long is a digest
    # (sha256 and friends), which a descriptor's ``source`` or
    # ``pricing.source`` legitimately carries — the exclusion is applied in
    # :func:`_looks_like_leak`, not by weakening the pattern here, so the
    # check stays restricted to alnum-with-symbols shapes that are not hex.
    re.compile(r"[A-Za-z0-9+/=_-]{40,}"),
)

#: Pure hex, the digest exemption for the last pattern above.
_PURE_HEX: Final[re.Pattern[str]] = re.compile(r"[0-9a-fA-F]+")


def _looks_like_leak(text: str) -> bool:
    """Whether one free-text string carries a credential VALUE (§8.4)."""
    for index, pattern in enumerate(_LEAK_PATTERNS):
        for match in pattern.finditer(text):
            if index == len(_LEAK_PATTERNS) - 1 and _PURE_HEX.fullmatch(
                match.group()
            ):
                continue  # a digest, not a secret
            return True
    return False


def _free_text_fields(raw: Mapping[str, object]) -> dict[str, str]:
    """The descriptor's free-text fields, flattened for the leak scan.

    Only operator-authored prose is scanned — the places a pasted
    credential could hide. Deliberately **not** included:

    * ``credential_secret_names`` — UPPER_SNAKE names are the contract's
      own shape, and a name that happens to trip a pattern is a name,
      not a value;
    * the ``source`` field and digest-bearing text — a package source is
      ``package:<id>@<sha256>``, and refusing a 64-char hex digest would
      refuse every correctly-derived package source;
    * capability maps, model ids and versions — closed vocabularies with
      their own parse rules, not free text.
    """
    fields: dict[str, str] = {
        "display_name": str(raw.get("display_name", "")),
        "retry_policy": str(raw.get("retry_policy", "")),
    }
    rate = raw.get("rate_limit_facts", {})
    if isinstance(rate, Mapping):
        for key, value in rate.items():
            fields[f"rate_limit_facts.{key}"] = str(value)
    pricing = raw.get("pricing")
    if isinstance(pricing, Mapping):
        fields["pricing.source"] = str(pricing.get("source", ""))
    return {name: text for name, text in fields.items() if text}


@dataclass(frozen=True, slots=True)
class ProviderDescriptor:
    """One provider's closed, versioned capability sheet (§8.2).

    ``capability_values`` maps :data:`FACT_KEYS` keys to booleans;
    ``capability_provenance`` must cover every key in ``capability_values`` —
    a value without provenance is a parse error, not a silent ``declared``.
    ``credential_secret_names`` are secret NAMES/scopes only; the free-text
    fields are leak-scanned by heuristic (:func:`_looks_like_leak`) and a
    match refuses the parse (§8.4) — a heuristic that catches the shapes
    keys are actually written in, not a proof no value slipped through.
    """

    provider_id: str
    display_name: str
    implementation_version: str
    api_version: str
    model_ids: tuple[str, ...]
    default_model: str
    locality: str
    input_modalities: frozenset[str]
    output_modalities: frozenset[str]
    capability_values: Mapping[str, bool]
    capability_provenance: Mapping[str, DescriptorProvenance]
    source: str
    context_window_tokens: int | None = None
    max_output_tokens: int | None = None
    model_overrides: tuple[CapabilityOverride, ...] = ()
    credential_secret_names: tuple[str, ...] = ()
    credential_scopes: tuple[str, ...] = ()
    rate_limit_facts: Mapping[str, str] = field(default_factory=dict)
    retry_policy: str = ""
    timeout_s: int | None = None
    pricing: PricingFact | None = None
    last_verified: str = ""

    @property
    def leaves_machine(self) -> bool:
        """Locality honesty: hosted providers leave the machine (§8.2)."""
        return self.locality != "local"

    def trusted_supports(self, fact: str, model_id: str | None = None) -> bool:
        """True only when a routing-eligible fact says the feature is supported.

        Model overrides apply first; an override's provenance gates it the
        same way. ``declared``/``assumed`` facts return False here even when
        their value is True — that is the §8.2 closing rule as code.
        """
        provenance = self.capability_provenance.get(fact)
        if model_id is not None:
            for override in self.model_overrides:
                if override.model_id == model_id and fact in override.values:
                    value = override.values[fact]
                    return (
                        bool(value) and override.provenance in TRUSTED_PROVENANCES
                    )
        return bool(
            provenance in TRUSTED_PROVENANCES and self.capability_values.get(fact)
        )

    def canonical(self) -> bytes:
        """Deterministic canonical form for discovery caching (§8.1)."""
        payload = {
            "provider_id": self.provider_id,
            "display_name": self.display_name,
            "implementation_version": self.implementation_version,
            "api_version": self.api_version,
            "model_ids": list(self.model_ids),
            "default_model": self.default_model,
            "locality": self.locality,
            "input_modalities": sorted(self.input_modalities),
            "output_modalities": sorted(self.output_modalities),
            "context_window_tokens": self.context_window_tokens,
            "max_output_tokens": self.max_output_tokens,
            "capability_values": dict(sorted(self.capability_values.items())),
            "capability_provenance": {
                key: value.value
                for key, value in sorted(self.capability_provenance.items())
            },
            "model_overrides": [
                {
                    "model_id": override.model_id,
                    "values": dict(sorted(override.values.items())),
                    "provenance": override.provenance.value,
                }
                for override in self.model_overrides
            ],
            "credential_secret_names": list(self.credential_secret_names),
            "credential_scopes": list(self.credential_scopes),
            "rate_limit_facts": dict(sorted(self.rate_limit_facts.items())),
            "retry_policy": self.retry_policy,
            "timeout_s": self.timeout_s,
            "pricing": None
            if self.pricing is None
            else {
                "amount_usd_per_1k_input_tokens": self.pricing.amount_usd_per_1k_input_tokens,
                "amount_usd_per_1k_output_tokens": self.pricing.amount_usd_per_1k_output_tokens,
                "source": self.pricing.source,
                "verified_at": self.pricing.verified_at,
            },
            "source": self.source,
            "last_verified": self.last_verified,
        }
        return json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")

    @classmethod
    def parse(cls, raw: Mapping[str, object]) -> ProviderDescriptor:
        """Build from discovery metadata — closed and strict (§8.1/§8.2).

        Never touches the environment: §8.4 puts discovery on the secret-name
        side of the boundary, and this parse is where that is enforced.
        """
        unknown = set(raw) - _DESCRIPTOR_KEYS
        if unknown:
            raise ValueError(
                f"provider descriptor: unknown field(s) {sorted(unknown)}"
            )
        missing = _REQUIRED_KEYS - set(raw)
        if missing:
            raise ValueError(
                f"provider descriptor: missing field(s) {sorted(missing)}"
            )
        provider_id = raw["provider_id"]
        if not isinstance(provider_id, str) or not re.fullmatch(_ID, provider_id):
            raise ValueError("provider_id: does not match the required shape")
        display_name = raw["display_name"]
        if not isinstance(display_name, str) or not display_name or len(
            display_name
        ) > _BOUNDED:
            raise ValueError("display_name: must be a bounded non-empty string")
        values: dict[str, str] = {}
        for name, pattern in (
            ("implementation_version", _SEMVER),
            ("default_model", _ID),
        ):
            value = raw[name]
            if not isinstance(value, str) or not re.fullmatch(pattern, value):
                raise ValueError(f"{name}: does not match the required shape")
            values[name] = value
        api_version = raw["api_version"]
        if not isinstance(api_version, str) or not re.fullmatch(
            r"[a-z0-9][a-z0-9./_-]{0,63}", api_version
        ):
            raise ValueError("api_version: does not match the required shape")
        model_ids = _identifier_list(raw, "model_ids")
        if not model_ids:
            raise ValueError("model_ids: at least one model id is required")
        if values["default_model"] not in model_ids:
            raise ValueError("default_model: must be one of model_ids")
        locality = raw["locality"]
        if not isinstance(locality, str) or locality not in {"local", "hosted"}:
            raise ValueError("locality: must be 'local' or 'hosted'")
        input_modalities = _identifier_list(raw, "input_modalities")
        output_modalities = _identifier_list(raw, "output_modalities")
        for name, mods in (
            ("input_modalities", input_modalities),
            ("output_modalities", output_modalities),
        ):
            if not mods or not set(mods) <= MODALITIES:
                raise ValueError(
                    f"{name}: must be a non-empty subset of {sorted(MODALITIES)}"
                )
        cap_values_raw = raw["capability_values"]
        if not isinstance(cap_values_raw, dict) or not all(
            isinstance(key, str) and key in FACT_KEYS and isinstance(val, bool)
            for key, val in cap_values_raw.items()
        ):
            raise ValueError(
                "capability_values: keys must be in FACT_KEYS with bool values"
            )
        prov_raw = raw["capability_provenance"]
        if not isinstance(prov_raw, dict):
            raise ValueError("capability_provenance: must be a mapping")
        known_provenances = {item.value for item in DescriptorProvenance}
        provenance: dict[str, DescriptorProvenance] = {}
        for key, value in prov_raw.items():
            if not isinstance(key, str) or key not in FACT_KEYS:
                raise ValueError(f"capability_provenance: unknown fact {key!r}")
            if (
                not isinstance(value, str) or value not in known_provenances
            ):
                raise ValueError(
                    f"capability_provenance[{key}]: not a known provenance"
                )
            provenance[key] = DescriptorProvenance(value)
        unprovved = set(cap_values_raw) - set(provenance)
        if unprovved:
            raise ValueError(
                f"capability_provenance: missing provenance for {sorted(unprovved)}"
            )
        overrides_raw = raw.get("model_overrides", [])
        if not isinstance(overrides_raw, list):
            raise ValueError("model_overrides: must be a list")
        overrides: list[CapabilityOverride] = []
        for entry in overrides_raw:
            if not isinstance(entry, dict):
                raise ValueError("model_overrides: entries must be mappings")
            model_id = entry.get("model_id")
            if (
                not isinstance(model_id, str)
                or not re.fullmatch(_ID, model_id)
                or model_id not in model_ids
            ):
                raise ValueError("model_overrides[].model_id: must be a listed model")
            override_values = entry.get("values")
            if not isinstance(override_values, dict) or not all(
                isinstance(key, str)
                and key in FACT_KEYS
                and isinstance(val, bool)
                for key, val in override_values.items()
            ):
                raise ValueError(
                    "model_overrides[].values: keys must be in FACT_KEYS, bool values"
                )
            raw_provenance = entry.get("provenance")
            if (
                not isinstance(raw_provenance, str)
                or raw_provenance not in known_provenances
            ):
                raise ValueError(
                    "model_overrides[].provenance: not a known provenance"
                )
            override_prov = DescriptorProvenance(raw_provenance)
            overrides.append(
                CapabilityOverride(
                    model_id=model_id,
                    values=dict(override_values),
                    provenance=override_prov,
                )
            )
        secrets = raw.get("credential_secret_names", [])
        if not isinstance(secrets, list) or not all(
            isinstance(item, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{1,63}", item)
            for item in secrets
        ):
            raise ValueError(
                "credential_secret_names: must be UPPER_SNAKE secret names"
            )
        scopes = raw.get("credential_scopes", [])
        if not isinstance(scopes, list) or not all(
            isinstance(item, str) and re.fullmatch(_ID, item) for item in scopes
        ):
            raise ValueError("credential_scopes: must be identifier strings")
        rate = raw.get("rate_limit_facts", {})
        if not isinstance(rate, dict) or not all(
            isinstance(key, str)
            and re.fullmatch(_ID, key)
            and isinstance(value, str)
            and value
            and len(value) <= 128
            for key, value in rate.items()
        ):
            raise ValueError("rate_limit_facts: must map names to bounded strings")
        retry = raw.get("retry_policy", "")
        if not isinstance(retry, str) or len(retry) > _BOUNDED:
            raise ValueError("retry_policy: must be a bounded string")
        timeout = raw.get("timeout_s")
        if timeout is not None and (
            isinstance(timeout, bool) or not isinstance(timeout, int) or timeout < 1
        ):
            raise ValueError("timeout_s: must be a positive integer when present")
        ctx_window = raw.get("context_window_tokens")
        max_out = raw.get("max_output_tokens")
        for name, value in (
            ("context_window_tokens", ctx_window),
            ("max_output_tokens", max_out),
        ):
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or value < 1
            ):
                raise ValueError(f"{name}: must be a positive integer when present")
        ctx_tokens: int | None = (
            ctx_window if isinstance(ctx_window, int) else None
        )
        out_tokens: int | None = max_out if isinstance(max_out, int) else None
        pricing_raw = raw.get("pricing")
        pricing: PricingFact | None = None
        if pricing_raw is not None:
            if not isinstance(pricing_raw, dict):
                raise ValueError("pricing: must be a mapping when present")
            needed = {
                "amount_usd_per_1k_input_tokens",
                "amount_usd_per_1k_output_tokens",
                "source",
                "verified_at",
            }
            if set(pricing_raw) != needed:
                raise ValueError(f"pricing: requires exactly {sorted(needed)}")
            amounts = []
            for key in (
                "amount_usd_per_1k_input_tokens",
                "amount_usd_per_1k_output_tokens",
            ):
                amount = pricing_raw[key]
                if isinstance(amount, bool) or not isinstance(amount, (int, float)) or (
                    float(amount) < 0.0
                ):
                    raise ValueError(f"pricing.{key}: must be a non-negative number")
                amounts.append(float(amount))
            pricing_source = pricing_raw["source"]
            pricing_at = pricing_raw["verified_at"]
            if not isinstance(pricing_source, str) or not pricing_source or len(
                pricing_source
            ) > _BOUNDED:
                raise ValueError("pricing.source: must be a bounded non-empty string")
            if not isinstance(pricing_at, str) or not re.fullmatch(
                r"\d{4}-\d{2}-\d{2}", pricing_at
            ):
                raise ValueError(
                    "pricing.verified_at: must be an ISO-8601 date (YYYY-MM-DD)"
                )
            pricing = PricingFact(
                amount_usd_per_1k_input_tokens=amounts[0],
                amount_usd_per_1k_output_tokens=amounts[1],
                source=pricing_source,
                verified_at=pricing_at,
            )
        source = raw["source"]
        if not isinstance(source, str) or not (
            source in _SOURCES
            or re.fullmatch(r"package:[a-z0-9][a-z0-9._-]{0,63}@[0-9a-f]{64}", source)
        ):
            raise ValueError(
                "source: must be 'builtin', 'operator-file' or 'package:<name>@<sha256>'"
            )
        last_verified = raw.get("last_verified", "")
        if not isinstance(last_verified, str) or (
            last_verified and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", last_verified)
        ):
            raise ValueError("last_verified: must be an ISO-8601 date or empty")
        for name, text in _free_text_fields(raw).items():
            if _looks_like_leak(text):
                raise ValueError(
                    "provider descriptor: field "
                    f"{name!r} looks like it carries a credential VALUE "
                    "(§8.4 — descriptors carry secret names only)"
                )
        return cls(
            provider_id=provider_id,
            display_name=display_name,
            implementation_version=values["implementation_version"],
            api_version=api_version,
            model_ids=model_ids,
            default_model=values["default_model"],
            locality=str(locality),
            input_modalities=frozenset(input_modalities),
            output_modalities=frozenset(output_modalities),
            capability_values={
                key: val
                for key, val in cap_values_raw.items()
                if isinstance(key, str) and isinstance(val, bool)
            },
            capability_provenance=provenance,
            source=source,
            context_window_tokens=ctx_tokens,
            max_output_tokens=out_tokens,
            model_overrides=tuple(overrides),
            credential_secret_names=tuple(
                item for item in secrets if isinstance(item, str)
            ),
            credential_scopes=tuple(
                item for item in scopes if isinstance(item, str)
            ),
            rate_limit_facts={
                key: value
                for key, value in rate.items()
                if isinstance(key, str) and isinstance(value, str)
            },
            retry_policy=retry,
            timeout_s=timeout,
            pricing=pricing,
            last_verified=last_verified,
        )
