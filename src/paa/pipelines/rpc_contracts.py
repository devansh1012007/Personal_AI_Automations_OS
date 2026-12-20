"""Closed wire contracts for the reshaped pipeline RPC methods (spec §6.2-6.3).

One shared contract module used by both the host (:mod:`paa.pipelines.rpc_host`)
and the SDK client (:mod:`paa_pipeline.client`). Every request is a closed,
typed shape: unknown fields are rejected, enums are controlled vocabularies,
payloads are size-bounded and identifiers are validated — a package cannot
grow a parameter past its contract.

Authority is host-derived (§6.2): none of these requests accepts a caller
supplied sender, parent correlation id, mandate, permission mode, write scope,
policy profile or human identity — the host binds those from the run, the
manifest and the mandate when it serves the call.

The run-scoped capability token (:class:`RunScopedTokenClaims` +
:class:`RunScopedToken`) is the §6.3 host-minted, per-package/per-run opaque
token. Its claims bind package identity/digest, declaration digest, run and
correlation ids, granted capabilities, allowed effects, allowed subagent
manifests, expiry and a request-rate limit. Only the token's *digest* is ever
persisted as evidence — never the bearer secret — and the host verifies the
bearer on every request. The token is not a general credential: per-method
policy checks still apply.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

__all__ = [
    "CALL_AGENT_INTENTS",
    "EVIDENCE_MAX_BYTES",
    "GATE_QUESTION_MAX_BYTES",
    "IDEMPOTENCY_KEY_MAX_CHARS",
    "IDENTIFIER_PATTERN",
    "INTENT_MAX_CHARS",
    "PAYLOAD_MAX_BYTES",
    "RATE_LIMIT_MAX_PER_MIN",
    "CallAgentRequest",
    "CallAgentResult",
    "GateRequest",
    "GateRequestResult",
    "PolicyCheckRequest",
    "PolicyCheckResult",
    "RunScopedToken",
    "RunScopedTokenClaims",
    "invalid_contracts_error",
]

#: Bounded sizes (§6.4 "request size ... limits"). Chosen v1 values; raising
#: one is a contract change, never a caller's option.
PAYLOAD_MAX_BYTES = 32768
GATE_QUESTION_MAX_BYTES = 4096
EVIDENCE_MAX_BYTES = 8192
IDEMPOTENCY_KEY_MAX_CHARS = 128

#: The length bound applied to the intent field BEFORE its value is
#: ever quoted in a refusal (§6.4's bounded-refusal rule): a caller-
#: controlled string must not ride an error message into the journal
#: or the wire. A non-string or over-long intent is refused without
#: its content; only a value inside this bound is quoted, truncated
#: to it, in the vocabulary error.
INTENT_MAX_CHARS = 32
RATE_LIMIT_MAX_PER_MIN = 60

#: Controlled intent vocabulary for ``ctx.call_agent`` — the typed intents the
#: orchestrator's built-in roles express. A manifest whose capabilities do not
#: cover the intent is refused by the dispatcher, not by this contract.
CALL_AGENT_INTENTS: frozenset[str] = frozenset(
    {"research", "review", "planning", "refactor", "coding"}
)

#: Manifest/agent identifiers: lowercase, dotted/dashed, short. A package's
#: target must be a manifest id or an approved agent identity — never free text.
IDENTIFIER_PATTERN = r"[a-z0-9][a-z0-9._-]{0,63}"

_CALL_AGENT_KEYS = frozenset({"target", "intent", "payload", "idempotency_key"})
_GATE_KEYS = frozenset({"question", "evidence"})
_POLICY_KEYS = frozenset({"action", "resource"})
_TOKEN_KEYS = frozenset({"token", "token_digest"})


class TokenVerificationError(ValueError):
    """A bearer token failed verification.

    ``reason`` is one of the controlled strings: ``expired``, ``revoked``,
    ``unknown``, ``cross_run``, ``rate_limited``. Hosts map it to a wire
    refusal; packages see only the reason, never which check failed inside
    the authority store.
    """

    def __init__(self, reason: str, detail: str = "") -> None:
        reasons = {"expired", "revoked", "unknown", "cross_run", "rate_limited"}
        if reason not in reasons:
            raise invalid_contracts_error(
                "token.verify", f"reason {reason!r} not in {sorted(reasons)}"
            )
        super().__init__(detail or reason)
        self.reason = reason


class TokenVerifier(Protocol):
    """The host-side authority over run-scoped tokens (spec §6.3).

    Implementations own the issued-token registry, the revocation set, expiry
    and per-token request-rate state, and persist only token *digests* — the
    bearer secret never touches durable evidence. The host calls ``verify``
    on every request that presents a token; a token scoped to another run is
    refused with the ``cross_run`` reason even if the bearer is otherwise
    valid.
    """

    def verify(
        self, bearer: str, serving_run_id: uuid.UUID
    ) -> RunScopedTokenClaims:
        """Return the claims when the bearer is valid for ``serving_run_id``."""
        ...


def invalid_contracts_error(method: str, reason: str) -> ValueError:
    """The one ValueError shape hosts and clients raise for contract refusals."""
    return ValueError(f"{method}: {reason}")


def _closed_params(
    method: str, params: Mapping[str, Any], allowed: frozenset[str]
) -> dict[str, Any]:
    unknown = set(params) - allowed
    if unknown:
        raise invalid_contracts_error(
            method, f"unknown field(s) {sorted(unknown)}; allowed: {sorted(allowed)}"
        )
    missing = allowed - set(params)
    if missing:
        raise invalid_contracts_error(method, f"missing field(s) {sorted(missing)}")
    return dict(params)


def _bounded_text(
    method: str, key: str, value: Any, max_bytes: int
) -> str:
    if not isinstance(value, str) or not value:
        raise invalid_contracts_error(method, f"{key} must be a non-empty string")
    if len(value.encode("utf-8")) > max_bytes:
        raise invalid_contracts_error(
            method, f"{key} exceeds the {max_bytes}-byte bound"
        )
    return value


def _bounded_payload(
    method: str, key: str, value: Any, max_bytes: int
) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise invalid_contracts_error(method, f"{key} must be a JSON object")
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    if len(encoded) > max_bytes:
        raise invalid_contracts_error(
            method, f"{key} exceeds the {max_bytes}-byte bound"
        )
    return value


def _identifier(method: str, key: str, value: Any) -> str:
    import re

    if not isinstance(value, str) or not re.fullmatch(IDENTIFIER_PATTERN, value):
        raise invalid_contracts_error(
            method, f"{key} is not a valid identifier (pattern {IDENTIFIER_PATTERN})"
        )
    return value


@dataclass(frozen=True, slots=True)
class CallAgentRequest:
    """``ctx.call_agent``: request a subagent invocation through Workstream 1.

    ``target`` is a manifest id or approved agent identity; ``intent`` is one
    of :data:`CALL_AGENT_INTENTS`; ``payload`` is the bounded task content.
    ``idempotency_key`` lets a retried request resolve to the same invocation
    instead of double-executing (§6.4); it is an **identifier** — it must
    match :data:`IDENTIFIER_PATTERN` — because it rides journal rows in
    clear and free text does not. Everything authority-bearing — sender,
    parent correlation, mandate, scope — is minted by the host, never sent.
    """

    target: str
    intent: str
    payload: Mapping[str, Any]
    idempotency_key: str

    @classmethod
    def parse(cls, params: Mapping[str, Any]) -> CallAgentRequest:
        p = _closed_params("ctx.call_agent", params, _CALL_AGENT_KEYS)
        # Bound the intent BEFORE it is ever quoted (§6.4's bounded-refusal
        # rule): a caller-controlled string must not ride an error message
        # into the journal or the wire. Non-strings and over-long values are
        # refused WITHOUT their content; only a value inside the length bound
        # is quoted (truncated to INTENT_MAX_CHARS) by the vocabulary error.
        intent = p["intent"]
        if (
            not isinstance(intent, str)
            or not intent
            or len(intent) > INTENT_MAX_CHARS
        ):
            raise invalid_contracts_error(
                "ctx.call_agent",
                f"intent must be a 1..{INTENT_MAX_CHARS}-char string from "
                f"the controlled vocabulary {sorted(CALL_AGENT_INTENTS)}",
            )
        if intent not in CALL_AGENT_INTENTS:
            raise invalid_contracts_error(
                "ctx.call_agent",
                f"intent {intent[:INTENT_MAX_CHARS]!r} is not in the "
                f"controlled vocabulary {sorted(CALL_AGENT_INTENTS)}",
            )
        key = p["idempotency_key"]
        if (
            not isinstance(key, str)
            or not key
            or len(key) > IDEMPOTENCY_KEY_MAX_CHARS
        ):
            raise invalid_contracts_error(
                "ctx.call_agent",
                f"idempotency_key must be 1..{IDEMPOTENCY_KEY_MAX_CHARS} chars",
            )
        # The key is an identifier, not free text (§6.4): it is the one
        # inline field that rides journal rows in clear by name, so it must
        # match the same closed pattern as every other identifier.
        key = _identifier("ctx.call_agent", "idempotency_key", key)
        return cls(
            target=_identifier("ctx.call_agent", "target", p["target"]),
            intent=intent,
            payload=_bounded_payload(
                "ctx.call_agent", "payload", p["payload"], PAYLOAD_MAX_BYTES
            ),
            idempotency_key=key,
        )


@dataclass(frozen=True, slots=True)
class CallAgentResult:
    """Host result for one ``ctx.call_agent`` request.

    ``state`` is the honest terminal view: ``dispatched`` (child launched,
    ``child_task_id`` set), ``refused`` (deterministic refusal, ``refusal_code``
    set) or ``parked`` (unknown outcome under the mandate's resume policy —
    never automatically reissued, §6.4). A result is never both.
    """

    state: str
    child_task_id: str | None = None
    refusal_code: str | None = None
    detail: str = ""

    def as_wire(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "child_task_id": self.child_task_id,
            "refusal_code": self.refusal_code,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class GateRequest:
    """``ctx.gate``: ask a human. Question plus bounded evidence, nothing else.

    A package may create the gate request; it can never mark the gate
    approved, reject it, fabricate a human identity or clear it — the answer
    arrives only through the operator-facing gate path (§6.2), whose journal
    rows this request does not touch.
    """

    question: str
    evidence: Mapping[str, Any]

    @classmethod
    def parse(cls, params: Mapping[str, Any]) -> GateRequest:
        p = _closed_params("ctx.gate", params, _GATE_KEYS)
        return cls(
            question=_bounded_text(
                "ctx.gate", "question", p["question"], GATE_QUESTION_MAX_BYTES
            ),
            evidence=_bounded_payload(
                "ctx.gate", "evidence", p["evidence"], EVIDENCE_MAX_BYTES
            ),
        )


@dataclass(frozen=True, slots=True)
class GateRequestResult:
    """Host result for one ``ctx.gate`` request: the gate id and its state.

    ``state`` is always ``"parked"`` at creation — the run parks until the
    operator path answers. There is no package-visible ``approved`` result
    shape, by contract: clearing is not a wire outcome of this request.
    """

    gate_id: str
    state: str = "parked"

    def as_wire(self) -> dict[str, Any]:
        return {"gate_id": self.gate_id, "state": self.state}


@dataclass(frozen=True, slots=True)
class PolicyCheckRequest:
    """``ctx.policy.check``: ask whether a proposed operation is allowed.

    The package names the ``action`` (controlled host vocabulary) and the
    ``resource`` (a domain identifier). It cannot pass a more permissive
    profile or self-assert granted permissions — the host derives the policy
    context from the current run, manifest and mandate (§6.2) and answers with
    the same deterministic result its native policy path would produce.
    """

    action: str
    resource: str

    @classmethod
    def parse(cls, params: Mapping[str, Any]) -> PolicyCheckRequest:
        p = _closed_params("ctx.policy.check", params, _POLICY_KEYS)
        return cls(
            action=_identifier("ctx.policy.check", "action", p["action"]),
            resource=_identifier("ctx.policy.check", "resource", p["resource"]),
        )


@dataclass(frozen=True, slots=True)
class PolicyCheckResult:
    """Host result for one ``ctx.policy.check`` request.

    ``allowed`` plus the ``matched_policy`` that decided it and a bounded
    ``reason`` — the same triple the host's native policy path journals, so
    the wire answer and the native answer cannot disagree.
    """

    allowed: bool
    matched_policy: str
    reason: str

    def as_wire(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "matched_policy": self.matched_policy,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class RunScopedTokenClaims:
    """The §6.3 claims one host-minted token binds for one package run.

    Every field is host-derived fact about *this* run of *this* package:
    identity, digests, ids, the granted capability set and allowed effects,
    the subagent manifests the package may call, expiry (epoch seconds) and
    the per-minute request-rate limit. ``Revoked`` state is carried by the
    host's revocation set, not inside the token — a token cannot un-revoke
    itself.
    """

    package_id: str
    package_version: str
    package_digest: str
    declaration_digest: str
    run_id: uuid.UUID
    correlation_id: str
    capabilities: frozenset[str]
    allowed_effects: frozenset[str]
    allowed_subagent_manifests: frozenset[str]
    expires_at: float
    rate_limit_per_min: int = RATE_LIMIT_MAX_PER_MIN

    def canonical(self) -> bytes:
        """Deterministic canonical form the digest is computed over."""
        payload = {
            "package_id": self.package_id,
            "package_version": self.package_version,
            "package_digest": self.package_digest,
            "declaration_digest": self.declaration_digest,
            "run_id": str(self.run_id),
            "correlation_id": self.correlation_id,
            "capabilities": sorted(self.capabilities),
            "allowed_effects": sorted(self.allowed_effects),
            "allowed_subagent_manifests": sorted(self.allowed_subagent_manifests),
            "expires_at": self.expires_at,
            "rate_limit_per_min": self.rate_limit_per_min,
        }
        return json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")


@dataclass(frozen=True, slots=True)
class RunScopedToken:
    """Bearer secret plus claims; evidence stores only :attr:`digest`.

    The bearer is 32 random bytes (hex) minted once by the host. ``digest``
    is sha256 over canonical claims **and** the secret, so a persisted digest
    attests both what the token claimed and which secret was issued without
    ever persisting the secret itself. A copied-to-another-run token fails
    verification because its claims' run id disagrees with the serving run.
    """

    claims: RunScopedTokenClaims
    bearer: str = field(default_factory=lambda: secrets.token_hex(32))
    digest: str = ""

    def __post_init__(self) -> None:
        if not self.digest:
            object.__setattr__(
                self,
                "digest",
                hashlib.sha256(self.claims.canonical() + self.bearer.encode())
                .hexdigest(),
            )

    def verify_digest(self, digest: str) -> bool:
        return secrets.compare_digest(self.digest, digest)
