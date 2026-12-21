"""Mandate v0 — who requested this work, and under which policy (N2.4).

A **mandate** is the recorded authority for one task or coder session: who
asserted the request, on what basis, and which effective policy it was
granted under. Tasks used to be submitted with none of that written down,
which made two questions unanswerable: "who asked for this?" and "under
which policy did it run?".

Three properties shape the design, and all three exist to keep the record
honest:

**The identity is asserted, never authority.** ``requester_asserted`` carries
the ``-asserted`` suffix on purpose: the whole value is what the caller
*claims*, recorded so the ledger can say who claimed it — not so a reader
can quote it as provenance. ``identity_assurance`` is ``"asserted"`` for
the same reason. The day a second principal exists, authentication makes
this an authority record; until then it is a claim with a permanent name.

**Basis is never collapsed.** ``explicit`` (a caller asserted a mandate),
``inferred`` (derived from an earlier grant), and ``implicit`` (the runtime
proceeded with no mandate at all) are three different facts. ``paa doctor``
prints them as three separate counts and never as one coverage percentage —
folding implicit into coverage would report "everything is authorised"
about a ledger in which nothing was.

**The policy version is content-addressed.** ``policy_version`` is the
SHA-256 of the canonical effective policy (mode, risk thresholds, strict
flag) plus a human label. A policy change cannot drift silently: an event
written under an older hash is visibly an older policy, and a mandate whose
hash no longer matches the effective policy is refused at submit time
rather than applied.

The persisted form is the ADR-0046 v1 payload (``MANDATE_GRANTED`` /
``MANDATE_REFUSED``), not a column: the mandate travels in the ledger
payload so the schema-parity lock is not engaged and the record is
hash-chained like every other event. Every mandate payload carries ``v=1``
per ADR-0046's forward-compatibility policy.

**Retry after a policy change (spec §6.3 class 3).** A grant is pinned at
submit and replay-safe: the head event's bytes are the authority trail, and
they never rewrite — a resumed or redelivered lineage continues under the
grant it was minted with, bounded by the grant's own scope (delegated
authority, budget, pipeline selection — re-read from the ledger on every
dispatch and only ever narrowed by the current profile ceiling). No code
path re-validates ``policy_version`` at resume or redelivery: that refusal
belongs to the submit door alone (``reason=policy_changed``), because
re-refusing a grant the OLD policy already authorised would rewrite the
authority decision mid-flight. The CURRENT effective policy still governs
every per-call check on the resumed run — an effect the live policy denies
is refused at the enforcement boundary (``POLICY_BLOCKED``), never silently
re-authorised under the stale grant. The reverse bound holds at the run
context mint: a lineage whose live policy is LOOSER than its grant's
recorded ``permission_mode`` still runs at the stricter-of the two postures
(``ChiefOrchestrator._context_for`` mints it via ``_grant_bounded_mode``,
T-309), so the grant's recorded posture is a ceiling, never widened by a
later loosening — the promoted class-3 pin for it lives in
``tests/ledger/test_mandate.py``.
"""

from __future__ import annotations

import enum
import hashlib
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from paa.config import PolicySettings
from paa.core.types import EventType, PermissionMode
from paa.ledger.events import LedgerEvent, canonical_json
from paa.models.base import redact

__all__ = [
    "MANDATE_SCHEMA_VERSION",
    "Mandate",
    "MandateBasis",
    "MandateCounts",
    "PolicyVersion",
    "RequesterAsserted",
    "Scope",
    "count_bases",
    "effective_policy_version",
    "explicit_mandate",
    "head_mandate_summary",
    "implicit_mandate",
    "require_explicit_mandate",
]

#: Schema version stamped as ``v`` on every mandate payload (ADR-0046).
#: Bumping it is a change of record: readers branch on ``v``, and the golden
#: tests pin the v1 shape under it.
MANDATE_SCHEMA_VERSION: int = 1

#: The shape of a delegated write-domain or capability token (W1, the
#: delegated-authority scope). Lowercase identifier tokens — the vocabulary
#: the workspace/coder/sandbox enforcement and the subagent manifests'
#: ``write_scope`` already speak (``"workspace"``) and the manifest
#: capability vocabulary already speaks (``"test-fix"``; hyphens are part
#: of the shipped tokens, so they are allowed here). A validated token is
#: not free-form text: there is no credential shape for it to carry, which
#: is why these fields need no scrub through :func:`redact` — unlike
#: ``workspace`` and the requester strings, which are paths and prose and
#: get scrubbed at payload time.
_DELEGATED_TOKEN_RE: re.Pattern[str] = re.compile(r"^[a-z][a-z0-9_-]*$")

#: Where a delegated spend ceiling is enforced (spec §5.1: "PAA,
#: provider-side or unavailable"). The ledger records the enforcement
#: *place* because a ceiling whose enforcer cannot see the spend is a wish,
#: not a limit; ``"unavailable"`` is the honest row for a harness PAA sees
#: no usage from.
_SPEND_ENFORCEMENT_AUTHORITIES: frozenset[str] = frozenset(
    {"paa", "provider_side", "unavailable"}
)

#: What happens to a delegated child when it is interrupted (W1). The
#: thread engine's ``RESUME_WORKSPACE_{DRIFTED,UNKNOWN}`` refusals
#: establish that a resume is never silent — "there is no resume as if
#: nothing happened", an interrupted stint needs an explicit acknowledge —
#: and the ledger's park vocabulary (``PARKED_HUMAN``, "parked awaiting
#: human attestation") is where interrupted work waits. ``"none"`` is the
#: first half of that honesty (no resume without a fresh explicit grant),
#: ``"park"`` is the second (park the child for a later explicit resume).
#: The subagent manifests' ``resume`` field names a different fact — how a
#: *finished* child's result is recoverable ("ledger-replay",
#: "vendor-session") — not this interruption policy, so it is not borrowed.
_RESUME_POLICIES: frozenset[str] = frozenset({"none", "park"})


class MandateBasis(str, enum.Enum):
    """How a mandate came to exist.

    The three values are three different facts and are counted separately
    everywhere they are reported (:func:`count_bases`, ``paa doctor``). An
    ``implicit`` mandate is not a weaker ``explicit`` one; it is evidence
    that no authority was recorded at all.
    """

    EXPLICIT = "explicit"
    INFERRED = "inferred"
    IMPLICIT = "implicit"


@dataclass(frozen=True, slots=True)
class RequesterAsserted:
    """The claimed requester of a task — an assertion, not provenance.

    ``kind`` names the asserting surface (``cli``, ``api``, ``coder``,
    ``runtime`` for an implicit mandate); ``id`` names who the surface
    claims asked. Neither value is authenticated, and neither may be quoted
    as authority — see the module docstring.
    """

    kind: str
    id: str

    def __post_init__(self) -> None:
        if not self.kind.strip() or not self.id.strip():
            raise ValueError(
                "requester_asserted needs a non-empty kind and id; "
                "an anonymous requester is an implicit mandate, not an asserted one"
            )


@dataclass(frozen=True, slots=True)
class PolicyVersion:
    """One effective policy, identified by content.

    ``sha256`` is the SHA-256 of the canonical effective policy (sorted
    keys, no whitespace — :func:`paa.ledger.events.canonical_json`, frozen
    for the same reason every payload digest trusts it); ``label`` is the
    human-readable mode name it was computed under.
    """

    sha256: str
    label: str


@dataclass(frozen=True, slots=True)
class Scope:
    """What the mandate covers.

    ``workspace`` is the jailed tree the work may touch (``None`` when no
    single tree bounds it); ``permission_mode`` is the coder/task policy
    posture the grant was made under; ``budget`` is the step budget the
    grant covers (``None`` when unbounded); ``pipelines`` is the closed
    set of pipelines the grant selects (``None`` when unconstrained —
    any registered pipeline; a non-empty tuple is the operator's
    explicit selection list, and a run asking for a pipeline outside it
    is refused, per the C6.5 rule: authority limits pipelines, an
    overlay never widens them, and nothing auto-scores); ``tool_call_limit``
    is the per-run tool-call quota the grant covers (``None`` when
    unbounded — P2-4: enforced as a deterministic refusal at the
    recorder proxy seam, where every mediated call is counted);
    ``cost_ceiling_usd`` is the optional spend ceiling the grant covers
    (``None`` when unlimited — P2-4: enforced at the same recorder proxy
    seam, refused deterministically as ``COST_CEILING_EXCEEDED`` when the
    run's cumulative *estimated* cost crosses it; the estimate is usage
    tokens at the configured per-token prices, a floor over reported
    usage, never the bill — an external CLI that reports nothing keeps
    the ceiling from ever tripping, and the record says so).

    The delegated-authority half (W1, the interop completion spec §5.1)
    describes what the grant may hand *down* to a delegated child. Every
    field defaults to its neutral value, so a mandate granted before
    delegation existed reads back delegating nothing:

    - ``delegated_write_domains`` is the tuple of write-domain tokens the
      child may write through — the same vocabulary the workspace/coder/
      sandbox enforcement and the subagent manifests' ``write_scope``
      already speak (e.g. ``"workspace"``). The empty tuple is the
      back-compat default and means *no* delegated domains: an older
      mandate must never read back as "delegates everything", and the
      spec's intersection rule (a child may narrow, never broaden) makes
      an empty set the safe neutral. Members are validated lowercase
      identifier tokens, not free-form text.
    - ``allowed_capabilities`` is the tuple of capability identifier tokens
      the child may hold (the subagent manifest capability vocabulary,
      e.g. ``"test-fix"``); same token validation, same empty-means-none
      default.
    - ``max_delegated_children`` and ``max_delegation_depth`` bound the
      child's own fan-out and recursion (each ``>= 1`` when set; ``None``
      means this field sets no bound — the delegation itself is what gates
      the authority, and the bounds only matter once it is granted).
    - ``child_wall_clock_seconds`` and ``child_token_budget`` are the
      child's wall-clock and token budgets (``>= 1`` when set; ``None``
      means unbounded by this field).
    - ``spend_ceiling_usd`` is the child's spend ceiling (``> 0`` when
      set; the child half of the P2-4 discipline). ``spend_enforcement``
      names *where* it is enforced — ``"paa"``, ``"provider_side"`` or
      ``"unavailable"`` — and may only be set when a ceiling is: an
      enforcement authority without a ceiling enforces nothing, so
      construction refuses the orphan.
    - ``spawn_children`` says whether the child may spawn children of its
      own (default ``False`` — delegation does not beget delegation by
      default; granting it is a written-down decision, not an omission).
    - ``max_retries`` is how many retries the child may spend (``>= 0``
      when set; ``None`` means unbounded by this field).
    - ``resume_policy`` is what happens to an interrupted child —
      ``"none"`` (no resume without a fresh explicit grant) or ``"park"``
      (park it for a later explicit resume). The vocabulary follows the
      honesty the thread engine already enforces (see
      ``_RESUME_POLICIES`` for the derivation); only these two values are
      accepted because a silent auto-resume is exactly what the engine's
      ``RESUME_WORKSPACE_*`` gate refuses.
    - ``expires_at`` is an ISO-8601 timezone-aware datetime string after
      which the grant no longer binds (``None`` when it does not expire);
      construction refuses a string that does not parse, or parses naive —
      a wall-clock time with no zone is not an instant and a mandate
      boundary cannot be one.

    **The additive-only rule.** Every delegated field defaults to empty/
    ``None``/``False``, the payload version stays ``v=1``, and the
    payload emits a key only when its field is set — so golden v1
    payloads are byte-identical before and after this change, payloads
    written by an older binary read back with the defaults, and the new
    keys are additive within v1 per ADR-0046's forward-compatibility
    policy (readers ``.get``; producers never null-widen). Anything
    narrower than the work it describes is a claim the ledger cannot
    defend — these fields are all of it.
    """

    workspace: str | None = None
    permission_mode: str | None = None
    budget: int | None = None
    pipelines: tuple[str, ...] | None = None
    tool_call_limit: int | None = None
    cost_ceiling_usd: float | None = None
    # -- delegated authority (W1, spec §5.1): additive, neutral defaults ---
    delegated_write_domains: tuple[str, ...] = ()
    allowed_capabilities: tuple[str, ...] = ()
    max_delegated_children: int | None = None
    max_delegation_depth: int | None = None
    child_wall_clock_seconds: int | None = None
    child_token_budget: int | None = None
    spend_ceiling_usd: float | None = None
    spend_enforcement: str | None = None
    spawn_children: bool = False
    max_retries: int | None = None
    resume_policy: str | None = None
    expires_at: str | None = None

    def __post_init__(self) -> None:
        if self.budget is not None and self.budget < 0:
            raise ValueError(f"mandate budget must be non-negative, got {self.budget}")
        if self.tool_call_limit is not None and self.tool_call_limit < 0:
            raise ValueError(
                "mandate tool_call_limit must be non-negative, "
                f"got {self.tool_call_limit}"
            )
        if self.cost_ceiling_usd is not None and self.cost_ceiling_usd < 0:
            raise ValueError(
                "mandate cost_ceiling_usd must be non-negative, "
                f"got {self.cost_ceiling_usd}"
            )
        if self.cost_ceiling_usd is not None and not math.isfinite(self.cost_ceiling_usd):
            raise ValueError(
                "mandate cost_ceiling_usd must be a finite number; "
                f"got {self.cost_ceiling_usd!r}"
            )
        if self.pipelines is not None and not self.pipelines:
            raise ValueError(
                "mandate pipeline scope must name at least one pipeline; "
                "an empty list grants nothing and is almost certainly a typo"
            )
        if self.pipelines is not None and any(
            not name.strip() for name in self.pipelines
        ):
            raise ValueError("mandate pipeline scope entries must be non-empty")
        # -- delegated authority (W1, spec §5.1) ----------------------------
        # Domains and capabilities are validated tokens, not free-form text:
        # the enforcement layer's own vocabulary, lowercased, no whitespace,
        # no path or shell metacharacters. That validation is also what makes
        # them safe to persist unredacted (see _DELEGATED_TOKEN_RE).
        if self.delegated_write_domains:
            bad_domains = [
                domain
                for domain in self.delegated_write_domains
                if not _DELEGATED_TOKEN_RE.fullmatch(domain)
            ]
            if bad_domains:
                raise ValueError(
                    "mandate delegated_write_domains entries must be lowercase "
                    "identifier tokens (the workspace/coder/sandbox enforcement "
                    f"vocabulary), got {bad_domains!r}"
                )
        if self.allowed_capabilities:
            bad_capabilities = [
                capability
                for capability in self.allowed_capabilities
                if not _DELEGATED_TOKEN_RE.fullmatch(capability)
            ]
            if bad_capabilities:
                raise ValueError(
                    "mandate allowed_capabilities entries must be lowercase "
                    f"identifier tokens (the manifest capability vocabulary), "
                    f"got {bad_capabilities!r}"
                )
        if self.max_delegated_children is not None and self.max_delegated_children < 1:
            raise ValueError(
                "mandate max_delegated_children must be at least 1 when set, "
                f"got {self.max_delegated_children}"
            )
        if self.max_delegation_depth is not None and self.max_delegation_depth < 1:
            raise ValueError(
                "mandate max_delegation_depth must be at least 1 when set, "
                f"got {self.max_delegation_depth}"
            )
        if self.child_wall_clock_seconds is not None and self.child_wall_clock_seconds < 1:
            raise ValueError(
                "mandate child_wall_clock_seconds must be at least 1 when set, "
                f"got {self.child_wall_clock_seconds}"
            )
        if self.child_token_budget is not None and self.child_token_budget < 1:
            raise ValueError(
                "mandate child_token_budget must be at least 1 when set, "
                f"got {self.child_token_budget}"
            )
        if self.spend_ceiling_usd is not None and self.spend_ceiling_usd <= 0:
            raise ValueError(
                "mandate spend_ceiling_usd must be positive when set; "
                f"a zero ceiling grants nothing, got {self.spend_ceiling_usd}"
            )
        if self.spend_ceiling_usd is not None and not math.isfinite(self.spend_ceiling_usd):
            raise ValueError(
                "mandate spend_ceiling_usd must be a finite number; "
                f"got {self.spend_ceiling_usd!r}"
            )
        if self.spend_enforcement is not None:
            if self.spend_ceiling_usd is None:
                raise ValueError(
                    "mandate spend_enforcement without a spend_ceiling_usd is "
                    "an enforcement authority for a limit that does not exist; "
                    "name the ceiling first"
                )
            if self.spend_enforcement not in _SPEND_ENFORCEMENT_AUTHORITIES:
                raise ValueError(
                    "mandate spend_enforcement must be one of "
                    f"{sorted(_SPEND_ENFORCEMENT_AUTHORITIES)}, "
                    f"got {self.spend_enforcement!r}"
                )
        if self.max_retries is not None and self.max_retries < 0:
            raise ValueError(
                f"mandate max_retries must be non-negative, got {self.max_retries}"
            )
        if self.resume_policy is not None and self.resume_policy not in _RESUME_POLICIES:
            raise ValueError(
                "mandate resume_policy must be one of "
                f"{sorted(_RESUME_POLICIES)}, got {self.resume_policy!r}"
            )
        if self.expires_at is not None:
            try:
                parsed = datetime.fromisoformat(self.expires_at)
            except ValueError:
                raise ValueError(
                    "mandate expires_at must be an ISO-8601 datetime string, "
                    f"got {self.expires_at!r}"
                ) from None
            if parsed.tzinfo is None or parsed.tzinfo.utcoffset(parsed) is None:
                raise ValueError(
                    "mandate expires_at must be timezone-aware (an instant, not "
                    f"a wall-clock time), got {self.expires_at!r}"
                )


def scope_payload(scope: Scope) -> dict[str, Any]:
    """The mandate payload's ``scope`` block.

    The golden v1 shape (workspace, permission_mode, budget) is emitted
    byte-for-byte for an unconstrained scope; a pipeline scope adds its
    key only when it exists, so payloads without one — every mandate
    granted before C6.5 — read back unchanged. Readers use ``.get``;
    writers never widen the golden shape by adding nulls. The delegated
    authority keys (W1, spec §5.1) follow the same additive discipline,
    appended after the golden keys in field order, present only when set,
    ``v`` staying 1 (additive-only within v1 per ADR-0046).

    Redaction: ``workspace`` is a free-form path and the requester strings
    are prose, so they are scrubbed through :func:`redact`. The delegated
    domains and capabilities are *not*: they are validated lowercase
    identifier tokens (:class:`Scope.__post_init__` refuses anything else),
    and the other delegated fields are closed-vocabulary strings, parsed
    datetimes or numbers — none of them is free-form text, so there is no
    credential shape for :func:`redact` to catch and none is scrubbed.
    """
    payload: dict[str, Any] = {
        "workspace": redact(scope.workspace) if scope.workspace is not None else None,
        "permission_mode": scope.permission_mode,
        "budget": scope.budget,
    }
    if scope.pipelines is not None:
        payload["pipelines"] = list(scope.pipelines)
    if scope.tool_call_limit is not None:
        # P2-4: additive like ``pipelines`` — present when the grant set it,
        # absent otherwise, never a null widening the golden shape.
        payload["tool_call_limit"] = scope.tool_call_limit
    if scope.cost_ceiling_usd is not None:
        # P2-4 (the cost half): the same additive discipline. The float is
        # rounded to a stable precision before it is hashed, so a ceiling
        # spelled ``10.0`` and one spelled ``10.0000000001`` — the same
        # operator intent, differing only in float noise — stamp as one
        # value and hash to one payload.
        payload["cost_ceiling_usd"] = round(scope.cost_ceiling_usd, 6)
    if scope.delegated_write_domains:
        # Delegated authority (W1, spec §5.1), additive like the three keys
        # above: present when the grant delegated it, absent otherwise,
        # never a null widening the golden shape.
        payload["delegated_write_domains"] = list(scope.delegated_write_domains)
    if scope.allowed_capabilities:
        payload["allowed_capabilities"] = list(scope.allowed_capabilities)
    if scope.max_delegated_children is not None:
        payload["max_delegated_children"] = scope.max_delegated_children
    if scope.max_delegation_depth is not None:
        payload["max_delegation_depth"] = scope.max_delegation_depth
    if scope.child_wall_clock_seconds is not None:
        payload["child_wall_clock_seconds"] = scope.child_wall_clock_seconds
    if scope.child_token_budget is not None:
        payload["child_token_budget"] = scope.child_token_budget
    if scope.spend_ceiling_usd is not None:
        # The same stable-precision rounding as ``cost_ceiling_usd`` above:
        # one operator intent, one hash.
        payload["spend_ceiling_usd"] = round(scope.spend_ceiling_usd, 6)
    if scope.spend_enforcement is not None:
        payload["spend_enforcement"] = scope.spend_enforcement
    if scope.spawn_children:
        # ``False`` is the neutral default and the safe back-compat read
        # (an older mandate never read back as "may spawn"), so only the
        # affirmative decision rides the payload.
        payload["spawn_children"] = scope.spawn_children
    if scope.max_retries is not None:
        payload["max_retries"] = scope.max_retries
    if scope.resume_policy is not None:
        payload["resume_policy"] = scope.resume_policy
    if scope.expires_at is not None:
        payload["expires_at"] = scope.expires_at
    return payload


@dataclass(frozen=True, slots=True)
class Mandate:
    """The authority record for one task or coder session.

    Frozen: the same value must describe the grant at ``MANDATE_GRANTED``
    time and any later refusal of it; a change is a new mandate, never an
    in-place edit after the fact.
    """

    requester_asserted: RequesterAsserted
    basis: MandateBasis
    policy_version: PolicyVersion
    scope: Scope = Scope()
    identity_assurance: Literal["asserted"] = "asserted"
    """Always ``"asserted"`` in v0 — see the module docstring. There is no
    other value to offer: without a second principal, authentication has
    nothing to authenticate, and a v0 claim otherwise would be a lie the
    ledger cannot defend."""

    def __post_init__(self) -> None:
        if self.identity_assurance != "asserted":
            raise ValueError(
                "identity_assurance must be 'asserted' in mandate v0 "
                "(assertions only, never authority); got "
                f"{self.identity_assurance!r}"
            )

    def granted_payload(self, *, session_id: str | None = None) -> dict[str, Any]:
        """The ADR-0046 v1 ``MANDATE_GRANTED`` payload for this mandate.

        ``session_id`` is the coder session's id, or ``None`` for a
        task-level mandate. Free-form strings are scrubbed through
        :func:`paa.models.base.redact` before they reach the ledger: a
        requester id or workspace string that happens to be secret-shaped
        must not be persisted raw.
        """
        return {
            "v": MANDATE_SCHEMA_VERSION,
            "session_id": session_id,
            "requester_asserted": {
                "kind": redact(self.requester_asserted.kind),
                "id": redact(self.requester_asserted.id),
            },
            "identity_assurance": self.identity_assurance,
            "basis": self.basis.value,
            "policy_version": self.policy_version.sha256,
            "policy_label": self.policy_version.label,
            "scope": scope_payload(self.scope),
        }

    def refused_payload(self, *, session_id: str | None, reason: str) -> dict[str, Any]:
        """The ADR-0046 v1 ``MANDATE_REFUSED`` payload for this mandate.

        A refusal names who was refused and why; it carries no scope and no
        basis, because no work proceeded under it — a refused mandate is
        evidence of a boundary, not of authority.
        """
        return {
            "v": MANDATE_SCHEMA_VERSION,
            "session_id": session_id,
            "requester_asserted": {
                "kind": redact(self.requester_asserted.kind),
                "id": redact(self.requester_asserted.id),
            },
            "reason": reason,
            "policy_version": self.policy_version.sha256,
        }


def require_explicit_mandate(policy: PolicySettings) -> bool:
    """Whether this policy refuses every non-explicit mandate.

    The configured flag (``PAA_POLICY__REQUIRE_EXPLICIT_MANDATE``, default
    false) requests strictness; ``LOCKDOWN`` forces it — an air-gap posture
    cannot proceed on an implicit grant whatever the flag says.
    """
    if policy.mode is PermissionMode.LOCKDOWN:
        return True
    return policy.require_explicit_mandate


def _effective_policy(policy: PolicySettings) -> dict[str, Any]:
    """The canonical effective policy the version hashes over.

    Canonical means JSON-deterministic: sorted keys and no whitespace (see
    :func:`canonical_json`), so two equal policies hash equal regardless of
    how either was constructed. The *effective* values are hashed, not the
    raw settings — strictness is the forced-or-configured value, because
    that is what actually gates work.
    """
    return {
        "mode": policy.mode.value,
        "anti_goal_threshold": policy.anti_goal_threshold,
        "auto_confidence_floor": policy.auto_confidence_floor,
        "always_gate_risk_profile": policy.always_gate_risk_profile,
        "latency_budget_ms": policy.latency_budget_ms,
        "require_explicit_mandate": require_explicit_mandate(policy),
    }


def effective_policy_version(policy: PolicySettings) -> PolicyVersion:
    """The content address of the effective policy."""
    digest = hashlib.sha256(canonical_json(_effective_policy(policy)).encode()).hexdigest()
    return PolicyVersion(sha256=digest, label=policy.mode.value)


def explicit_mandate(
    *,
    kind: str,
    requester_id: str,
    policy: PolicySettings,
    workspace: str | None = None,
    permission_mode: str | None = None,
    budget: int | None = None,
    pipelines: list[str] | None = None,
    tool_call_limit: int | None = None,
    cost_ceiling_usd: float | None = None,
) -> Mandate:
    """An explicitly asserted mandate, stamped with the effective policy.

    Used by the CLI, the API and ``paa agent``: the caller asserts who
    requested the work, and the *server* (never the caller) stamps the
    effective policy version, so a caller cannot forge which policy a
    mandate was granted under.
    """
    return Mandate(
        requester_asserted=RequesterAsserted(kind=kind, id=requester_id),
        basis=MandateBasis.EXPLICIT,
        policy_version=effective_policy_version(policy),
        scope=Scope(
            workspace=workspace,
            permission_mode=permission_mode or policy.mode.value,
            budget=budget,
            pipelines=tuple(pipelines) if pipelines is not None else None,
            tool_call_limit=tool_call_limit,
            cost_ceiling_usd=cost_ceiling_usd,
        ),
    )


def implicit_mandate(policy: PolicySettings) -> Mandate:
    """The mandate a submission runs under when none was asserted.

    The runtime proceeds, but the ledger says so in the basis: an implicit
    mandate is counted separately from explicit grants and is never
    backfilled as one. The requester is the runtime itself — the only
    honest assertion available.
    """
    return Mandate(
        requester_asserted=RequesterAsserted(kind="runtime", id="implicit"),
        basis=MandateBasis.IMPLICIT,
        policy_version=effective_policy_version(policy),
        scope=Scope(permission_mode=policy.mode.value),
    )


@dataclass(frozen=True, slots=True)
class MandateCounts:
    """Mandate basis counts, reported as three facts and never folded.

    ``explicit`` + ``inferred`` + ``implicit`` is the number of granted
    mandates whose basis could be read; a granted mandate whose payload
    carries no recognised basis is no evidence under v1 and is counted
    nowhere — inventing a bucket for it would greenwash the three real
    ones. ``refused`` counts refusals, which are evidence of a boundary,
    not of coverage.
    """

    explicit: int = 0
    inferred: int = 0
    implicit: int = 0
    refused: int = 0


def count_bases(events: Iterable[LedgerEvent]) -> MandateCounts:
    """Count mandate bases over ledger events, separately per basis."""
    explicit = inferred = implicit = refused = 0
    for event in events:
        if event.event_type is EventType.MANDATE_REFUSED:
            refused += 1
        elif event.event_type is EventType.MANDATE_GRANTED:
            basis = event.payload.get("basis")
            if basis == MandateBasis.EXPLICIT.value:
                explicit += 1
            elif basis == MandateBasis.INFERRED.value:
                inferred += 1
            elif basis == MandateBasis.IMPLICIT.value:
                implicit += 1
            # No recognised basis: not evidence under v1, counted nowhere.
    return MandateCounts(
        explicit=explicit, inferred=inferred, implicit=implicit, refused=refused
    )


def head_mandate_summary(events: Iterable[LedgerEvent]) -> str | None:
    """A one-line summary of the first granted mandate, for ``paa ledger``.

    ``None`` when the lineage carries no grant — a lineage without a
    mandate is reported as such by the caller, never summarised as one.
    Reads the v1 payload's fields with tolerant defaults: this is a display
    of a record written by this or a newer binary, and a missing field must
    degrade the line, not crash the command.
    """
    for event in events:
        if event.event_type is not EventType.MANDATE_GRANTED:
            continue
        payload = event.payload
        asserted = payload.get("requester_asserted")
        if not isinstance(asserted, dict):
            asserted = {}
        scope = payload.get("scope")
        if not isinstance(scope, dict):
            scope = {}
        workspace = scope.get("workspace") or "-"
        return (
            f"basis={payload.get('basis', '?')} "
            f"requester={asserted.get('kind', '?')}:{asserted.get('id', '?')} "
            f"policy={payload.get('policy_label', '?')} workspace={workspace}"
        )
    return None
