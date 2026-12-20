"""The specialist package contract (interop spec §7.2): a request, not authority.

A ``specialist`` .paapkg carries a closed declaration describing the
implementation it ships and the authority it *requests*: identity, publisher,
runtime range, the SubagentManifest it would bind, declared capabilities and
evidence, limits with their enforcement authorities, evaluation evidence and
dependency pins. The host derives effective permissions from the current
mandate and policy — the declaration never grants anything by itself
(§7.2 closing rule). Every gate in §7.3 validates against this module; the
runtime loader (§7.4) resolves specialists by the digests it records.

Ed25519 is the trusted production signature algorithm (§7.1). The HMAC
fallback is explicitly not signing: a declaration whose signature metadata
claims anything else is never eligible for trusted installation — the
installer must fail closed when :func:`paa.marketplace.signing.signing_is_secure`
is false and a specialist requests trusted installation.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

__all__ = [
    "ENFORCEMENT_AUTHORITIES",
    "EVIDENCE_TIERS",
    "LIMIT_NAMES",
    "MANIFEST_SCHEMA_VERSION",
    "MEDIATION_MODES",
    "RESUME_POLICIES",
    "SPECIALIST_PACKAGE_KIND",
    "TRUSTED_SIGNATURE_ALGORITHM",
    "InstallGateEvidence",
    "SpecialistDeclaration",
]

#: The new package kind (§7.2). Existing kinds keep their meaning; this one
#: extends the set, it does not replace anything.
SPECIALIST_PACKAGE_KIND = "specialist"

#: The declaration schema this module defines. Bump on breaking change only.
MANIFEST_SCHEMA_VERSION = "1.0.0"

#: §7.1: the only signature algorithm trusted installation may accept.
TRUSTED_SIGNATURE_ALGORITHM = "ed25519"

EVIDENCE_TIERS: frozenset[str] = frozenset({"T1", "T2", "T3"})
MEDIATION_MODES: frozenset[str] = frozenset({"none", "acp", "record_proxy"})
RESUME_POLICIES: frozenset[str] = frozenset({"none", "park"})

#: Where each declared limit's enforcement authority lives (§3.4 honesty).
ENFORCEMENT_AUTHORITIES: frozenset[str] = frozenset(
    {"paa", "provider-side", "operator"}
)

_SEMVER = r"\d+\.\d+\.\d+"
_NAME = r"[a-z0-9][a-z0-9._-]{0,63}"
_DIGEST = r"[0-9a-f]{64}"
_KEY_ID = r"[A-Za-z0-9][A-Za-z0-9:@._-]{0,127}"

#: The most characters of a dependency pin spec. A pin is a version request,
#: not an URL: anything longer is a requirement's file line wearing a pin's
#: name, and it is refused rather than carried unbounded.
_PIN_SPEC_MAX_CHARS = 64

#: The limit names a ``limit_enforcement`` entry may speak of (§7.2). A key
#: outside this set is a typo'd limit name — it would silently carry no
#: authority, so it refuses instead.
LIMIT_NAMES: frozenset[str] = frozenset(
    {"wall_clock_limit_s", "concurrency_cap", "token_budget", "spend_ceiling_usd"}
)

_DECLARATION_KEYS = frozenset(
    {
        "package_name",
        "package_version",
        "content_digest",
        "publisher_key_id",
        "signature_algorithm",
        "manifest_schema_version",
        "implementation_entrypoint",
        "runtime_range",
        "subagent_manifest_id",
        "subagent_manifest_version",
        "declared_capabilities",
        "harness_kind",
        "mediation_mode",
        "evidence_tier_cap",
        "known_bypass_paths",
        "write_scope",
        "env_allowlist",
        "required_permissions",
        "wall_clock_limit_s",
        "concurrency_cap",
        "token_budget",
        "spend_ceiling_usd",
        "limit_enforcement",
        "input_schema_ref",
        "output_schema_ref",
        "resume_policy",
        "idempotency_semantics",
        "eval_corpus_version",
        "eval_min_score",
        "dependency_pins",
        "requires_paa",
    }
)

_REQUIRED_KEYS = frozenset(
    {
        "package_name",
        "package_version",
        "content_digest",
        "publisher_key_id",
        "signature_algorithm",
        "manifest_schema_version",
        "implementation_entrypoint",
        "runtime_range",
        "subagent_manifest_id",
        "subagent_manifest_version",
        "declared_capabilities",
        "harness_kind",
        "mediation_mode",
        "evidence_tier_cap",
        "write_scope",
        "env_allowlist",
        "resume_policy",
        "idempotency_semantics",
        "eval_corpus_version",
        "eval_min_score",
    }
)

_STR_FIELDS: tuple[tuple[str, str], ...] = (
    ("package_name", _NAME),
    ("package_version", _SEMVER),
    ("content_digest", _DIGEST),
    ("subagent_manifest_id", _NAME),
    ("subagent_manifest_version", _SEMVER),
    ("manifest_schema_version", _SEMVER),
    ("eval_corpus_version", _SEMVER),
    ("publisher_key_id", _KEY_ID),
)

_LIST_FIELDS: tuple[str, ...] = (
    "declared_capabilities",
    "known_bypass_paths",
    "write_scope",
    "env_allowlist",
    "required_permissions",
)


def _identifier_list(raw: Mapping[str, object], name: str) -> frozenset[str]:
    value = raw[name]
    if not isinstance(value, list) or not all(
        isinstance(item, str) and re.fullmatch(_NAME, item) for item in value
    ):
        raise ValueError(f"{name}: must be a list of identifier strings")
    return frozenset(item for item in value if isinstance(item, str))


@dataclass(frozen=True, slots=True)
class SpecialistDeclaration:
    """The closed §7.2 specialist package manifest.

    Limits (``wall_clock_limit_s``, ``concurrency_cap``, ``token_budget``,
    ``spend_ceiling_usd``) are requests: ``limit_enforcement`` names, per
    limit, who actually enforces it — a limit whose authority is unanswerable
    is recorded as operator-side, never silently as PAA-enforced (§3.4). A
    missing limit means "unbounded request", which the host treats as absent
    authority, not unlimited authority.
    """

    package_name: str
    package_version: str
    content_digest: str
    publisher_key_id: str
    signature_algorithm: str
    manifest_schema_version: str
    implementation_entrypoint: str
    runtime_range: str
    subagent_manifest_id: str
    subagent_manifest_version: str
    declared_capabilities: frozenset[str]
    harness_kind: str
    mediation_mode: str
    evidence_tier_cap: str
    known_bypass_paths: frozenset[str]
    write_scope: frozenset[str]
    env_allowlist: frozenset[str]
    required_permissions: frozenset[str]
    resume_policy: str
    idempotency_semantics: str
    eval_corpus_version: str
    eval_min_score: float
    dependency_pins: Mapping[str, str] = field(default_factory=dict)
    requires_paa: str = ""
    wall_clock_limit_s: int | None = None
    concurrency_cap: int | None = None
    token_budget: int | None = None
    spend_ceiling_usd: float | None = None
    limit_enforcement: Mapping[str, str] = field(default_factory=dict)
    input_schema_ref: str = ""
    output_schema_ref: str = ""

    @property
    def trusted_signature(self) -> bool:
        """True only when the declared algorithm is the trusted one (§7.1)."""
        return self.signature_algorithm == TRUSTED_SIGNATURE_ALGORITHM

    @classmethod
    def parse(cls, raw: Mapping[str, object]) -> SpecialistDeclaration:
        """Build from the package's ``specialist.json`` — closed and strict."""
        unknown = set(raw) - _DECLARATION_KEYS
        if unknown:
            raise ValueError(
                f"specialist declaration: unknown field(s) {sorted(unknown)}"
            )
        missing = _REQUIRED_KEYS - set(raw)
        if missing:
            raise ValueError(
                f"specialist declaration: missing field(s) {sorted(missing)}"
            )
        values: dict[str, str] = {}
        for name, pattern in _STR_FIELDS:
            value = raw[name]
            if not isinstance(value, str) or not re.fullmatch(pattern, value):
                raise ValueError(f"{name}: does not match the required shape")
            values[name] = value
        sig = raw["signature_algorithm"]
        if not isinstance(sig, str) or not re.fullmatch(r"[a-z0-9-]{3,32}", sig):
            raise ValueError("signature_algorithm: unsupported shape")
        entry = raw["implementation_entrypoint"]
        if (
            not isinstance(entry, str)
            or not entry
            or len(entry.encode("utf-8")) > 512
            or ".." in entry
            or entry.startswith("/")
        ):
            raise ValueError(
                "implementation_entrypoint: must be a bounded relative module path"
            )
        for name in _LIST_FIELDS:
            _identifier_list(raw, name)
        # Membership tests against closed vocabularies guard the type first:
        # an unhashable value (a list, a dict) would raise TypeError from the
        # ``in`` check itself, and parse raises ValueError for EVERY
        # malformed input — the archive never chooses the exception type.
        tier = raw["evidence_tier_cap"]
        if not isinstance(tier, str) or tier not in EVIDENCE_TIERS:
            raise ValueError("evidence_tier_cap: not an ADR-0060 tier")
        mode = raw["mediation_mode"]
        if not isinstance(mode, str) or mode not in MEDIATION_MODES:
            raise ValueError("mediation_mode: not a known mediation mode")
        policy = raw["resume_policy"]
        if not isinstance(policy, str) or policy not in RESUME_POLICIES:
            raise ValueError("resume_policy: not a v1 resume policy")
        harness = raw["harness_kind"]
        if not isinstance(harness, str) or not re.fullmatch(_NAME, harness):
            raise ValueError("harness_kind: must be an identifier string")
        score = raw["eval_min_score"]
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not (
            0.0 <= float(score) <= 1.0
        ):
            raise ValueError("eval_min_score: must be within [0.0, 1.0]")
        pins = raw.get("dependency_pins", {})
        if not isinstance(pins, dict) or not all(
            isinstance(key, str)
            and re.fullmatch(_NAME, key)
            and isinstance(spec, str)
            and spec
            and len(spec) <= _PIN_SPEC_MAX_CHARS
            for key, spec in pins.items()
        ):
            raise ValueError(
                "dependency_pins: must map names to bounded version specs "
                f"(at most {_PIN_SPEC_MAX_CHARS} characters)"
            )
        enforcement = raw.get("limit_enforcement", {})
        if not isinstance(enforcement, dict) or not all(
            isinstance(key, str) and key in LIMIT_NAMES for key in enforcement
        ) or not all(
            isinstance(value, str) and value in ENFORCEMENT_AUTHORITIES
            for value in enforcement.values()
        ):
            raise ValueError(
                "limit_enforcement: keys must be the known limit names "
                f"{sorted(LIMIT_NAMES)} and values must be in "
                f"{sorted(ENFORCEMENT_AUTHORITIES)}"
            )
        limits: dict[str, int | None] = {}
        for name in ("wall_clock_limit_s", "concurrency_cap", "token_budget"):
            value = raw.get(name)
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or value < 1
            ):
                raise ValueError(f"{name}: must be a positive integer when present")
            limits[name] = value
        spend = raw.get("spend_ceiling_usd")
        if spend is not None and (
            isinstance(spend, bool)
            or not isinstance(spend, (int, float))
            or float(spend) <= 0.0
        ):
            raise ValueError("spend_ceiling_usd: must be positive when present")
        schema_refs: dict[str, str] = {}
        for name in ("input_schema_ref", "output_schema_ref"):
            ref = raw.get(name, "")
            if not isinstance(ref, str) or len(ref) > 256:
                raise ValueError(f"{name}: must be a bounded reference string")
            schema_refs[name] = ref
        idem = raw["idempotency_semantics"]
        if not isinstance(idem, str) or len(idem) > 256:
            raise ValueError("idempotency_semantics: must be a bounded string")
        runtime_range = raw["runtime_range"]
        if not isinstance(runtime_range, str) or not runtime_range:
            raise ValueError("runtime_range: must be a non-empty range string")
        requires_paa = raw.get("requires_paa", "")
        if not isinstance(requires_paa, str):
            raise ValueError("requires_paa: must be a version-spec string")
        return cls(
            package_name=values["package_name"],
            package_version=values["package_version"],
            content_digest=values["content_digest"],
            publisher_key_id=values["publisher_key_id"],
            signature_algorithm=sig,
            manifest_schema_version=values["manifest_schema_version"],
            implementation_entrypoint=entry,
            runtime_range=runtime_range,
            subagent_manifest_id=values["subagent_manifest_id"],
            subagent_manifest_version=values["subagent_manifest_version"],
            declared_capabilities=_identifier_list(raw, "declared_capabilities"),
            harness_kind=harness,
            mediation_mode=mode,
            evidence_tier_cap=tier,
            known_bypass_paths=_identifier_list(raw, "known_bypass_paths"),
            write_scope=_identifier_list(raw, "write_scope"),
            env_allowlist=_identifier_list(raw, "env_allowlist"),
            required_permissions=_identifier_list(raw, "required_permissions"),
            resume_policy=policy,
            idempotency_semantics=idem,
            eval_corpus_version=values["eval_corpus_version"],
            eval_min_score=float(score),
            dependency_pins={
                key: spec
                for key, spec in pins.items()
                if isinstance(key, str) and isinstance(spec, str)
            },
            requires_paa=requires_paa,
            wall_clock_limit_s=limits["wall_clock_limit_s"],
            concurrency_cap=limits["concurrency_cap"],
            token_budget=limits["token_budget"],
            spend_ceiling_usd=None if spend is None else float(spend),
            limit_enforcement={
                key: value
                for key, value in enforcement.items()
                if isinstance(key, str) and isinstance(value, str)
            },
            input_schema_ref=schema_refs["input_schema_ref"],
            output_schema_ref=schema_refs["output_schema_ref"],
        )

    def canonical(self) -> bytes:
        """Deterministic canonical form; the manifest digest is computed over it."""
        payload = {
            "package_name": self.package_name,
            "package_version": self.package_version,
            "content_digest": self.content_digest,
            "publisher_key_id": self.publisher_key_id,
            "signature_algorithm": self.signature_algorithm,
            "manifest_schema_version": self.manifest_schema_version,
            "implementation_entrypoint": self.implementation_entrypoint,
            "runtime_range": self.runtime_range,
            "subagent_manifest_id": self.subagent_manifest_id,
            "subagent_manifest_version": self.subagent_manifest_version,
            "declared_capabilities": sorted(self.declared_capabilities),
            "harness_kind": self.harness_kind,
            "mediation_mode": self.mediation_mode,
            "evidence_tier_cap": self.evidence_tier_cap,
            "known_bypass_paths": sorted(self.known_bypass_paths),
            "write_scope": sorted(self.write_scope),
            "env_allowlist": sorted(self.env_allowlist),
            "required_permissions": sorted(self.required_permissions),
            "wall_clock_limit_s": self.wall_clock_limit_s,
            "concurrency_cap": self.concurrency_cap,
            "token_budget": self.token_budget,
            "spend_ceiling_usd": self.spend_ceiling_usd,
            "limit_enforcement": dict(sorted(self.limit_enforcement.items())),
            "input_schema_ref": self.input_schema_ref,
            "output_schema_ref": self.output_schema_ref,
            "resume_policy": self.resume_policy,
            "idempotency_semantics": self.idempotency_semantics,
            "eval_corpus_version": self.eval_corpus_version,
            "eval_min_score": self.eval_min_score,
            "dependency_pins": dict(sorted(self.dependency_pins.items())),
            "requires_paa": self.requires_paa,
        }
        return json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")


@dataclass(frozen=True, slots=True)
class InstallGateEvidence:
    """One §7.3 gate's recorded outcome for the registry's install evidence.

    ``gate`` names the gate (existing five plus the specialist gates);
    ``passed`` is the outcome; ``detail`` is bounded; ``digests`` carries the
    content/manifest digests the gate verified, so the registry row can prove
    what was checked without persisting package bodies.
    """

    gate: str
    passed: bool
    detail: str = ""
    digests: Mapping[str, str] = field(default_factory=dict)
