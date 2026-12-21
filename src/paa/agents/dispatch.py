"""The deterministic dispatcher — assignment is code, refusal is data (ADR-0059).

The dispatcher matches one subtask to one subagent manifest and returns a
decision. Two properties shape it, and both are the orchestrator's own
invariants applied one layer down:

**No generative reasoning in the control path.** The gates are comparisons:
capability subset, scope coverage, policy posture, a concurrency counter,
a step budget. A model deciding "should this run on this subagent?" is a
model that can be prompt-injected into running it; here nothing in the
decision is a conversation, so nothing can be talked past a gate.

**Refusals never raise.** A refusal is a journal row the caller records —
named, deterministic, carrying the manifest it relates to — never an
exception into a negotiation. The only errors this module raises are the
registry's own construction-time breaches and malformed caller demands
(a tier floor outside the vocabulary, a ledger without a key), which are
operator-facing boundary conditions, not dispatch outcomes.

**Authority is mandate-derived and narrowed, never invented (spec §5.1).**
The :class:`DispatchMandate` the orchestrator hands in is built from the
*authoritative persisted mandate* — the lineage's ``MANDATE_GRANTED``
record — intersected with the policy profile's ceiling and narrowed by the
candidate manifest: a child may narrow, never broaden. The extension
gates (``BUDGET_MISSING``, ``SCOPE_EXPIRED``,
``DELEGATION_DEPTH_EXCEEDED``) and the capability side of the scope gate
make that intersection deterministic and journalable.

**The selection order is the spec's (§5.3).** The numbered checks run in
two phases, and the split is stated rather than implied:

* *The candidate set* — checks (1)-(3) and (5), the caller's exact
  demands: exact manifest identity when a target was pinned, manifest
  version compatibility (an exact match when the caller pins a version,
  any registry row's version when it pins none — v1 knows exactly one
  manifest schema, the :class:`~paa.agents.manifest.SubagentManifest` row
  the registry admits, so "known schema" is the row shape itself), the
  required-capability subset, and the evidence-tier floor and mediation
  mode when the task demands them. A demand the caller made exactly is a
  demand no candidate silently sidesteps: a manifest below a required
  tier, or outside a pinned version, is not a candidate at all — there is
  no fall-through to lower-trust evidence (spec §5.3's no-fallthrough
  rule), and the refusal names the demand that emptied the set.
* *The per-candidate walk* — checks (4) and (6)-(10), in spec order:
  harness kind and verified runtime binding (re-verified at dispatch
  time, because a binding can be uninstalled, unmarked or re-capped after
  registration), the parent mandate's delegated capabilities and write
  domains with the grant's own bounds riding the same mandate block (the
  expiry instant, the delegation shape and the envelope — all "the grant
  over this child"), the policy posture, budget availability and
  enforcement authority, the manifest's concurrency slot, and the
  installed implementation/package digest and trust state — real since
  WS3 (interop spec §7.4): a manifest bound to an installed specialist
  package (``source_package_digest``) is dispatched only when the
  injected :class:`PackageTrustBoundary` answers that the package is
  registered, not revoked, and still binds that manifest id and version;
  an unbound row passes the gate as the documented pass-through it has
  always been, so the built-ins are unaffected.

Walking the surviving candidates in registry order (sorted by id, so the
decision is reproducible) and letting the first to pass every gate win is
the module's one *explicit, deterministic* fallback policy: a candidate
that fails a walk gate is skipped, never silently — the walk is this
documented rule, and when every candidate fails, the first candidate's
first failed gate is the recorded refusal. The two-phase split is also the
refusal's *attribution* rule: a candidate a set filter removed never
reaches the walk, so a candidate that would fail both a set filter and a
walk gate journals the set filter's reason — a manifest below the required
tier whose binding would also fail verification refuses ``TIER_REFUSED``,
never ``BINDING_UNVERIFIED``, because the tier floor emptied the candidate
set before the per-candidate walk ran. What is forbidden is the
lower-trust fall-through: no candidate that the caller's exact demand
excluded can win by being tried later, because it was never in the set.

**Capabilities are meaningful on both sides (§5.3 tail).** The built-in
roles' required-capability vocabulary is :data:`BUILTIN_ROLE_REQUIRED_CAPABILITIES`
— every built-in role names what its privileged work needs, and a role
mapped to the empty set is a role *without* privileged capabilities. An
empty required-capability set on a task is that same claim, and it does
not bypass the capability check — the named rule
``empty-required-unprivileged-v1``: a task that requires no capabilities
matches only manifests that hold none, or, when the mandate expresses a
delegated authority, only manifests whose capabilities fit inside the
delegated grant. A manifest declaring nothing can never be handed
privileged work by a task that asked for nothing; a custom agent that
may do privileged work must declare the capabilities in its manifest
*and* be dispatched with a task requiring a subset of them.

**Budgets are reserved, not checked after the fact.** When a
:class:`~paa.agents.budget.BudgetLedger` is supplied, the task's allowance
is reserved *at the budget gate* (spec §5.3 check 8) — after the mandate
and policy gates, before the concurrency slot acquire, exactly the
"between its gates and the slot acquire" placement
:mod:`paa.agents.budget` documents — released when the candidate is
refused at a later gate, and held by the assignment for the orchestrator
to reconcile at completion. A candidate refused earlier never touches the
grant. The ledger answers granted or not; naming the refusal stays here.

The envelope limits (wall clock, spend, tokens) are *recorded*, not
pretended: wall-clock is enforced in PAA, and spend for external rows is
enforced at the provider where PAA cannot see token counts — the
assignment carries both as enforcement obligations, per ADR-0060 §4, so a
report can say who enforces what instead of implying PAA holds a dial it
does not have. And the grant's envelope bounds the manifest, never the
reverse (spec §5.1: a manifest cannot widen the grant): the assignment's
wall clock is the intersection of the manifest's own limit and the
mandate's ``child_wall_clock_seconds``, a manifest that *declares* beyond
the grant's bound is an overclaim refused with ``ENVELOPE_EXCEEDED``, and
``child_token_budget`` is v1-carried-and-journaled with enforcement
deferred (no v1 dial reads it) — said plainly, not implied.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, Protocol, runtime_checkable

from paa.agents.budget import BudgetLedger
from paa.agents.manifest import EXTERNAL_HARNESS_KINDS, SubagentManifest, SubagentRegistry
from paa.core.types import PolicyProfile

__all__ = [
    "BINDING_UNVERIFIED",
    "BUDGET_EXCEEDED",
    "BUDGET_MISSING",
    "BUILTIN_ROLE_REQUIRED_CAPABILITIES",
    "CONCURRENCY_EXCEEDED",
    "DELEGATION_DEPTH_EXCEEDED",
    "DISPATCH_REFUSALS",
    "ENVELOPE_EXCEEDED",
    "MANIFEST_INCOMPATIBLE",
    "MEDIATION_REFUSED",
    "NO_CAPABLE_SUBAGENT",
    "PACKAGE_DIGEST_MISMATCH",
    "PACKAGE_REVOKED",
    "POLICY_REFUSED",
    "SCOPE_EXCEEDED",
    "SCOPE_EXPIRED",
    "TIER_REFUSED",
    "UNTRUSTED_PACKAGE",
    "DelegatedAuthority",
    "DispatchMandate",
    "DispatchRefusal",
    "DispatchTask",
    "EnforcementObligations",
    "PackageTrustBoundary",
    "PackageTrustVerdict",
    "SpendAuthority",
    "SubagentAssignment",
    "dispatch",
    "intersect_authority",
]

#: The named refusal reasons. They ride the returned
#: :class:`DispatchRefusal`'s ``reason`` field so the caller journals the
#: reason itself, without parsing prose.
NO_CAPABLE_SUBAGENT: Final = "NO_CAPABLE_SUBAGENT"
MANIFEST_INCOMPATIBLE: Final = "MANIFEST_INCOMPATIBLE"
BINDING_UNVERIFIED: Final = "BINDING_UNVERIFIED"
TIER_REFUSED: Final = "TIER_REFUSED"
MEDIATION_REFUSED: Final = "MEDIATION_REFUSED"
SCOPE_EXCEEDED: Final = "SCOPE_EXCEEDED"
POLICY_REFUSED: Final = "POLICY_REFUSED"
CONCURRENCY_EXCEEDED: Final = "CONCURRENCY_EXCEEDED"
BUDGET_EXCEEDED: Final = "BUDGET_EXCEEDED"
BUDGET_MISSING: Final = "BUDGET_MISSING"
SCOPE_EXPIRED: Final = "SCOPE_EXPIRED"
DELEGATION_DEPTH_EXCEEDED: Final = "DELEGATION_DEPTH_EXCEEDED"
ENVELOPE_EXCEEDED: Final = "ENVELOPE_EXCEEDED"
UNTRUSTED_PACKAGE: Final = "UNTRUSTED_PACKAGE"
PACKAGE_REVOKED: Final = "PACKAGE_REVOKED"
PACKAGE_DIGEST_MISMATCH: Final = "PACKAGE_DIGEST_MISMATCH"

#: Every refusal reason the dispatcher can produce, in gate order — spec
#: §5.3's numbered checks: identity and capability (1, 3), schema/version
#: (2), verified binding (4), the tier/mediation trust floor (5), the
#: mandate block with its own bounds (6), policy (7), budget (8) and
#: concurrency (9); check (10) names the package-trust codes the §7.4
#: workstream added when manifests grew a package binding. A new gate
#: means a new name here and a new branch in
#: :func:`_gate_refusal` — never a free-form detail string standing in
#: for a reason.
DISPATCH_REFUSALS: tuple[str, ...] = (
    NO_CAPABLE_SUBAGENT,
    MANIFEST_INCOMPATIBLE,
    BINDING_UNVERIFIED,
    TIER_REFUSED,
    MEDIATION_REFUSED,
    SCOPE_EXCEEDED,
    SCOPE_EXPIRED,
    DELEGATION_DEPTH_EXCEEDED,
    ENVELOPE_EXCEEDED,
    POLICY_REFUSED,
    BUDGET_EXCEEDED,
    BUDGET_MISSING,
    CONCURRENCY_EXCEEDED,
    UNTRUSTED_PACKAGE,
    PACKAGE_REVOKED,
    PACKAGE_DIGEST_MISMATCH,
)

#: The evidence tiers, weakest first — the same vocabulary
#: :mod:`paa.agents.manifest` registers rows with (ADR-0060). Ordered, so
#: "at or above the required tier" is a comparison, not a judgement call.
_EVIDENCE_TIERS: tuple[str, ...] = ("T1", "T2", "T3")

#: The named compat rule that keeps an empty required-capability set from
#: bypassing the capability check: a task that requires no capabilities
#: is a task claiming no privileged capability, so it matches only
#: unprivileged manifests — or, under an expressed delegated authority,
#: only manifests whose capabilities fit the delegated grant.
_EMPTY_REQUIRED_RULE: Final = "empty-required-unprivileged-v1"

#: The built-in roles' required-capability vocabulary (spec §5.3 tail:
#: "explicit required-capability mappings for every built-in role").
#: Keys are the delegation-target names the orchestrator registers — the
#: agent ``name`` (``Agent.role.value`` for every built-in except the
#: coding specialist, whose agent name is ``"coding"`` and whose manifest
#: row is ``"coding_specialist"``; both spellings are mapped). A role
#: whose value is the empty set is a role *without* privileged
#: capabilities: it takes delegated work that needs no capability grant,
#: and the empty set is exactly what ``empty-required-unprivileged-v1``
#: reads a capability-less task as claiming. Custom agents are not here:
#: they must declare capabilities in their manifest and be dispatched
#: with a task requiring a subset of them.
BUILTIN_ROLE_REQUIRED_CAPABILITIES: Final[dict[str, frozenset[str]]] = {
    "chief_orchestrator": frozenset(),
    "router": frozenset(),
    "context_builder_planner": frozenset(),
    "strategic_planner": frozenset({"planning"}),
    "policy_risk": frozenset(),
    "context_builder_worker": frozenset(),
    "worker": frozenset({"refactor"}),
    "critic": frozenset({"review"}),
    "memory_creator": frozenset(),
    "memory_curator": frozenset(),
    "coding_specialist": frozenset({"refactor"}),
    "coding": frozenset({"refactor"}),
}

#: The postures that admit work which writes. ``READ_ONLY`` and
#: ``CI_VERIFY_ONLY`` admit only manifests whose write scope is empty — a
#: read-only posture handing work to a workspace-writing subagent would be
#: the posture promising something the dispatch then breaks.
_WRITE_ADMITTING_PROFILES: frozenset[PolicyProfile] = frozenset(
    {PolicyProfile.WORKSPACE_WRITE, PolicyProfile.ASK_ON_SENSITIVE}
)


class SpendAuthority(str, enum.Enum):
    """Where a mandate's spend ceiling is actually enforced (spec §5.1).

    The vocabulary is the persisted mandate's own (``paa``, ``provider_side``,
    ``unavailable``): ``PAA`` means PAA sees the usage and holds the dial;
    ``PROVIDER_SIDE`` means the ceiling is a note the provider enforces where
    PAA cannot see token counts (ADR-0060 §4); ``UNAVAILABLE`` means no
    enforcement authority was named — recorded as such, never dressed up as
    one. An assignment that claims an enforcer it does not have is the same
    lie a manifest's tier overclaim is.
    """

    PAA = "paa"
    PROVIDER_SIDE = "provider_side"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class DelegatedAuthority:
    """The effective child authority after the §5.1 intersection.

    ``write_domains`` and ``capabilities`` are the *gate* sets — what a
    child manifest must fit inside. ``child_write_domains`` and
    ``child_capabilities`` are the *exercised* sets — the gate sets
    narrowed by the candidate manifest, i.e. what the child actually
    holds and may hand down. The gate sets are what the dispatcher
    refuses against; the exercised sets are what the journal records.
    """

    write_domains: frozenset[str]
    capabilities: frozenset[str]
    child_write_domains: frozenset[str]
    child_capabilities: frozenset[str]


def intersect_authority(
    *,
    parent_write_domains: frozenset[str] | None,
    parent_capabilities: frozenset[str] | None,
    ceiling_write_domains: frozenset[str],
    ceiling_capabilities: frozenset[str] | None = None,
    manifest_write_scope: frozenset[str] = frozenset(),
    manifest_capabilities: frozenset[str] = frozenset(),
) -> DelegatedAuthority:
    """Intersect one child's authority: parent grant ∩ policy ceiling ∩ manifest.

    The §5.1 rule in one pure function: a child may narrow, never broaden.

    * ``parent_write_domains`` / ``parent_capabilities`` come from the
      persisted mandate's delegated-authority scope. ``None`` means no
      delegated restriction was expressed, so the ceiling governs; a set
      (including the empty set — an expressed "delegates nothing") is
      intersected with the ceiling, so the result is always a subset of
      the parent.
    * The ceilings are the policy profile's own grant — the posture's
      write domains, and optionally a capability ceiling when the caller
      has one. ``ceiling_capabilities=None`` means the posture speaks no
      capability vocabulary, so the parent's set governs as-is.
    * The manifest sets narrow the gate sets into the exercised sets: the
      child holds only what its own row declares, inside what the grant
      allows.

    Deterministic and side-effect free, so the orchestrator's mandate
    build is reproducible from its inputs alone.
    """
    if parent_write_domains is None:
        gate_domains = ceiling_write_domains
    else:
        gate_domains = parent_write_domains & ceiling_write_domains
    if parent_capabilities is None:
        gate_capabilities = (
            ceiling_capabilities if ceiling_capabilities is not None else frozenset()
        )
    elif ceiling_capabilities is None:
        gate_capabilities = parent_capabilities
    else:
        gate_capabilities = parent_capabilities & ceiling_capabilities
    return DelegatedAuthority(
        write_domains=gate_domains,
        capabilities=gate_capabilities,
        child_write_domains=gate_domains & manifest_write_scope,
        child_capabilities=gate_capabilities & manifest_capabilities,
    )


@dataclass(frozen=True, slots=True)
class DispatchTask:
    """One subtask awaiting a subagent.

    ``required_capabilities`` is the task's own claim about what it needs —
    the planner produces this content, and the dispatcher only ever checks
    it against registered rows. An empty set is a claim too, and it is
    checked as one (``empty-required-unprivileged-v1``): a task that
    requires no capabilities matches only unprivileged manifests, or —
    under an expressed delegated authority — only manifests whose
    capabilities fit the delegated grant. It never bypasses the
    capability gate.

    ``steps_needed`` is the budget the subtask will consume from the
    grant; one step is the default because a dispatch that cannot say
    what it costs should assume the least it can defend.
    ``delegation_depth`` is the depth the dispatched child will occupy
    (1 for a first-level delegation) and ``delegated_children_so_far``
    is how many children are live under the grant already — both default
    to 0, which keeps the delegation-shape gate inactive for callers that
    do not track them.

    ``pinned_version`` is the manifest version the caller demands — an
    exact match is required *only* when it is set; without it the
    known-schema rule accepts any registry row's version (v1 knows one
    manifest schema, the row shape itself, so "known schema" is what
    registration already guarantees). ``required_evidence_tier`` and
    ``required_mediation_mode`` are the task's trust demands (spec §5.3
    check 5): a candidate whose evidence tier sits below the required
    floor — tiers compare ``T1`` < ``T2`` < ``T3`` — or whose mediation
    mode does not match the demanded one is not a candidate at all, so no
    lower-trust row can win by falling through.
    """

    task_id: str
    required_capabilities: frozenset[str]
    steps_needed: int = 1
    preferred_manifest_id: str | None = None
    """Optional exact manifest selected by the host for a name-addressed delegation.

    Without this selector the dispatcher remains capability-first and walks
    the registry in stable order. The orchestrator supplies it when an API
    names a target agent, so another matching manifest cannot win the tie.
    """

    pinned_version: str | None = None
    """Optional exact manifest version the caller demands (spec §5.3 check 2).

    An exact match is required only when this is set; otherwise the
    known-schema rule accepts every registry row — the rows are all the
    one v1 schema by construction. A pinned version that matches no
    candidate refuses with ``MANIFEST_INCOMPATIBLE``; it never falls
    through to a row at another version.
    """

    required_evidence_tier: str | None = None
    """The evidence tier the task demands as a floor (spec §5.3 check 5).

    ``T1`` < ``T2`` < ``T3``; a candidate below the floor is excluded
    from the candidate set entirely — the no-fallthrough rule — and an
    empty surviving set refuses with ``TIER_REFUSED``. A value outside
    the tier vocabulary is a malformed caller demand and raises.
    """

    required_mediation_mode: str | None = None
    """The mediation mode the task demands, matched exactly (spec §5.3 check 5).

    A candidate running any other mode is excluded from the candidate set
    — no fall-through from mediated work to unmediated rows — and an
    empty surviving set refuses with ``MEDIATION_REFUSED``.
    """

    delegation_depth: int = 0
    delegated_children_so_far: int = 0


@dataclass(frozen=True, slots=True)
class DispatchMandate:
    """The dispatcher's view of one grant (ADR-0059: "checks mandate").

    This is *not* :class:`paa.ledger.mandate.Mandate` — the ledger's
    ``Scope`` is the persisted authority record; this is the dispatch-side
    view the orchestrator builds from it (spec §5.1): the policy posture,
    the write grant (the mandate's delegated domains intersected with the
    profile ceiling), the delegated-authority bounds, and the remaining
    step budget. The orchestrator owns the adaptation; the dispatcher owns
    the gates.

    ``budget_remaining`` is the grant's unspent step budget; ``None`` is
    the honest "unbounded", not a zero a caller forgot to set. ``None``
    is accepted for **internal** rows under the named compatibility rule
    ``internal-unbudgeted-compat-v1`` (spec §3.1.4: legacy in-process
    dispatch keeps today's behaviour, behind a tested rule) — for any
    external row an absent budget is ``BUDGET_MISSING``, because an
    external harness is exactly where an unnumbered budget becomes an
    unbounded bill.

    The delegated-authority fields carry what the grant may hand down.
    The expression rule: ``delegated_write_domains_expressed`` is the
    grant's own word — ``True`` when the grant expressed delegated write
    domains at all, *even if the profile ceiling's intersection later
    emptied them* (an expressed grant stays fail-closed; the gates below
    never go to sleep because an intersection came out empty). Alongside
    it: when ``delegated_write_domains`` and ``delegated_capabilities``
    are both empty and nothing was expressed, no delegated authority is
    in force and the stricter gates below are inactive (a mandate that
    predates delegation must not read back as delegating everything, nor
    as delegating nothing it never spoke about); when either is non-empty,
    or the expressed marker is set, a candidate manifest's write scope
    must fit inside ``delegated_write_domains`` *and* its capabilities
    inside ``delegated_capabilities`` — an expressed grant with no
    capabilities delegates to nothing capable, fail-closed.

    ``max_delegation_depth``, ``max_delegated_children`` and
    ``spawn_children`` bound the delegation shape (only active once
    delegated authority is expressed); ``child_wall_clock_seconds``,
    ``child_token_budget`` and ``spend_ceiling_usd`` are the child
    envelope bounds the grant carries — a manifest cannot widen them
    (spec §5.1): the assignment carries the intersection of the
    manifest's own limit and these bounds, and a manifest declaring
    beyond a grant bound refuses with ``ENVELOPE_EXCEEDED``.
    ``child_token_budget`` is v1-carried-and-journaled with enforcement
    deferred (no v1 dial reads it; the manifest rows carry no token
    vocabulary to intersect). ``spend_ceiling_usd`` with
    ``spend_enforcement`` names where spend is enforced (recorded, never
    pretended — ADR-0060 §4); ``max_retries`` and ``resume_policy`` carry
    the child's retry and resume vocabulary; ``expires_at`` is the
    instant after which the grant no longer binds (``SCOPE_EXPIRED``);
    ``session_id`` is the mandate's own identity for evidence.
    """

    policy: PolicyProfile
    allowed_write_scope: frozenset[str]
    budget_remaining: int | None = None
    delegated_write_domains: frozenset[str] = frozenset()
    delegated_write_domains_expressed: bool = False
    """The grant expressed delegated write domains, even if the ceiling
    intersection emptied them — the delegation gates stay active on
    expressed facts (spec §5.1), regardless of the intersected result."""
    delegated_capabilities: frozenset[str] = frozenset()
    max_delegated_children: int | None = None
    max_delegation_depth: int | None = None
    child_wall_clock_seconds: int | None = None
    child_token_budget: int | None = None
    spend_ceiling_usd: float | None = None
    spend_enforcement: SpendAuthority = SpendAuthority.UNAVAILABLE
    spawn_children: bool = False
    max_retries: int | None = None
    resume_policy: str | None = None
    expires_at: datetime | None = None
    session_id: str | None = None


@dataclass(frozen=True, slots=True)
class EnforcementObligations:
    """Where each envelope limit is actually enforced (ADR-0060 §4).

    Wall-clock is enforced in PAA — the sandbox's own wall clock, for any
    binding. Spend is enforced at the provider for external rows (PAA sees
    no token counts from a vendor CLI) and in PAA for internal ones, where
    usage is visible. Recording the enforcement *place* is the honesty
    rule: an obligation without a named enforcer is a wish.

    ``wall_clock_limit_s`` is the *intersection* of the manifest's own
    declared limit and the grant's ``child_wall_clock_seconds`` — the
    tighter bound, ``None`` staying unbounded on either side — because a
    manifest cannot widen the grant's envelope (spec §5.1); a manifest
    that declares *beyond* the grant's bound is refused, not clamped.
    ``token_budget`` carries the grant's ``child_token_budget``:
    v1-carried-and-journaled with enforcement deferred — no v1 dial reads
    it, and the journal still says the grant named one. ``spend_ceiling_usd``
    is the grant's numeric spend ceiling, the binding cap wherever the
    manifest's ``spend_cap`` (a note, not a number) carries no ceiling of
    its own.
    """

    wall_clock_limit_s: int | None
    wall_clock_enforced_by: str
    spend_cap: str | None
    spend_enforced_by: str
    token_budget: int | None = None
    spend_ceiling_usd: float | None = None


@dataclass(frozen=True, slots=True)
class SubagentAssignment:
    """One dispatch decision that says yes — with the reasons recorded.

    ``reasons`` is the journal's half of the contract: every gate that
    passed, as data the caller can write to the ledger without
    reconstructing why the dispatch went the way it did.
    """

    manifest_id: str
    task_id: str
    reasons: tuple[str, ...]
    harness_kind: str
    mediation_mode: str
    evidence_tier: str
    binding_id: str | None
    expertise: str
    enforcement: EnforcementObligations


@dataclass(frozen=True, slots=True)
class DispatchRefusal:
    """One dispatch decision that says no — deterministic, named, journalable.

    ``manifest_id`` names the candidate the refusal is about when there
    was one; ``None`` for the case where no manifest matched the required
    capabilities at all, which is a property of the registry, not of any
    row.
    """

    task_id: str
    reason: str
    detail: str
    manifest_id: str | None = None


@dataclass(frozen=True, slots=True)
class PackageTrustVerdict:
    """What the trust boundary answers about one bound package (check 10).

    Three facts, all deterministic reads of the install registry:

    * ``known`` — the digest is a registered install record (gate 10 of
      the §7.3 installation flow persisted it);
    * ``revoked`` — the package has been revoked since (revocation is
      additive evidence, never a rewritten record);
    * ``manifest_binding_matches`` — the record still binds the manifest
      id and version the row being dispatched declares.

    An unknown package is ``known=False`` with the other fields False —
    there is nothing to be revoked or bound about a package the registry
    does not hold, and the dispatcher refuses ``UNTRUSTED_PACKAGE`` on
    the ``known`` fact alone.
    """

    known: bool
    revoked: bool
    manifest_binding_matches: bool


@runtime_checkable
class PackageTrustBoundary(Protocol):
    """The check-(10) trust authority over package-bound manifests (§7.4).

    Defined *here*, dispatch-side, on purpose: ``paa.agents`` must not
    import ``paa.marketplace`` (the package layer is built on the agent
    contracts, never the reverse), so the dispatcher names the one narrow
    question it needs answered and the §7.4 specialist runtime
    (:class:`paa.marketplace.specialist_runtime.RegistryPackageTrustBoundary`)
    implements this Protocol structurally over the install registry. A
    caller that dispatches only unbound rows never needs one; a bound row
    dispatched with no boundary at all refuses fail-closed
    (``UNTRUSTED_PACKAGE``) — a package binding without a trust authority
    is not a pass-through, it is an unanswerable question.
    """

    def package_trust(
        self, package_digest: str, manifest_id: str, manifest_version: str
    ) -> PackageTrustVerdict:
        """The trust facts for one bound package digest, exactly."""
        ...


def dispatch(
    task: DispatchTask,
    manifest_registry: SubagentRegistry,
    mandate: DispatchMandate,
    *,
    budget_ledger: BudgetLedger | None = None,
    invocation_key: str | None = None,
    now: datetime | None = None,
    package_trust: PackageTrustBoundary | None = None,
) -> SubagentAssignment | DispatchRefusal:
    """Match one subtask to one subagent manifest — Python only, no model.

    The selection order is spec §5.3's, in two phases:

    *The candidate set* — the caller's exact demands, each a filter that
    refuses (never falls through) when it empties the set:

    1. exact manifest identity, when ``preferred_manifest_id`` pinned a
       name-addressed target — the pin is then the whole candidate set;
    2. manifest schema and version compatibility — an exact version match
       when ``pinned_version`` demands one, any registry row otherwise
       (the known-schema rule: every row is the one v1 manifest schema by
       construction);
    3. the required-capability subset, with the empty set read as the
       named claim it is (``empty-required-unprivileged-v1``: only
       unprivileged manifests match a capability-less task, or — under an
       expressed delegated authority — only manifests inside the
       delegated grant);
    5. the evidence-tier floor and the mediation mode the task demands,
       each excluding every candidate below or beside the demand — no
       candidate the caller's trust demand excluded can win by being
       tried later, because it was never in the set.

    *The per-candidate walk* — the surviving candidates, in registry
    order (sorted by id, so the decision is reproducible), each run
    through the remaining checks in spec order:

    4. harness kind and verified runtime binding — internal rows name no
       binding by construction; an external row's binding is re-verified
       at dispatch time (present, verified, and still covering the
       manifest's evidence tier), because a binding can be uninstalled or
       re-capped after registration;
    6. the parent mandate's delegated capabilities and write domains,
       with the grant's own bounds riding the same mandate block — the
       expiry instant (``SCOPE_EXPIRED``), the delegation shape
       (``DELEGATION_DEPTH_EXCEEDED``) and the envelope
       (``ENVELOPE_EXCEEDED``);
    7. the active policy profile (``POLICY_REFUSED``);
    8. budget availability and enforcement authority — the grant's
       remaining steps (``BUDGET_EXCEEDED``), the named
       ``internal-unbudgeted-compat-v1`` rule for internal rows with no
       budget at all (``BUDGET_MISSING`` for external rows: an unnumbered
       budget is an unbounded bill), and the ledger reservation, taken
       here between the gates and the slot acquire;
    9. the manifest's concurrency reservation (``CONCURRENCY_EXCEEDED``);
    10. the installed implementation/package digest and trust state: a
        manifest bound to a specialist package (``source_package_digest``,
        WS3, interop spec §7.4) is dispatched only when ``package_trust``
        answers known, unrevoked and manifest-bound — refused
        ``UNTRUSTED_PACKAGE`` / ``PACKAGE_REVOKED`` / ``PACKAGE_DIGEST_MISMATCH``
        deterministically otherwise, fail-closed when a bound row arrives
        with no boundary at all. An unbound row (every built-in) passes
        here as the documented pass-through it has always been.

    A candidate that fails a walk gate is skipped — the walk itself is
    the explicit deterministic fallback policy stated in this module's
    docstring — and a refused candidate releases the reservation it took,
    so a refusal never leaks an allowance. The first manifest to pass
    every gate wins, holding its concurrency slot and its budget
    reservation until the caller releases or reconciles them. If none
    passes, the first candidate's first failed gate is the recorded
    refusal.

    ``now`` pins the clock the expiry gate compares against; ``None``
    uses the current UTC time. Supply it wherever the decision must be
    reproducible (tests, replay). ``package_trust`` is the check-(10)
    authority over bound rows; supply it whenever the registry may hold
    package-bound manifests (the orchestrator wires the specialist
    runtime's boundary).

    Everything here is pure except the two deliberate state touches: the
    winning manifest's concurrency slot is acquired in the registry's
    counter, and a supplied budget ledger's reservation is taken and
    held (the seams ADR-0059 and spec §5.1 name). The caller releases
    the slot when the subagent finishes and reconciles the reservation
    with the invocation's usage.
    """
    if budget_ledger is not None and invocation_key is None:
        raise ValueError(
            "a budget_ledger needs an invocation_key to reserve against; "
            "a reservation without a stable key cannot be reconciled"
        )
    rows = manifest_registry.list()
    delegated_any = (
        mandate.delegated_write_domains_expressed
        or bool(mandate.delegated_write_domains)
        or bool(mandate.delegated_capabilities)
    )

    # -- (1) exact manifest identity: the pin is the whole candidate set --
    preferred: SubagentManifest | None = None
    if task.preferred_manifest_id is not None:
        preferred = next(
            (row for row in rows if row.id == task.preferred_manifest_id), None
        )
        if preferred is None:
            return DispatchRefusal(
                task_id=task.task_id,
                reason=NO_CAPABLE_SUBAGENT,
                detail=f"preferred manifest {task.preferred_manifest_id!r} is not registered",
                manifest_id=task.preferred_manifest_id,
            )
        pool: tuple[SubagentManifest, ...] = (preferred,)
    else:
        pool = rows

    # -- (2) schema/version compatibility: exact match only when pinned --
    if task.pinned_version is not None:
        available = sorted({manifest.version for manifest in pool})
        pool = tuple(
            manifest for manifest in pool if manifest.version == task.pinned_version
        )
        if not pool:
            return DispatchRefusal(
                task_id=task.task_id,
                reason=MANIFEST_INCOMPATIBLE,
                detail=(
                    f"no candidate manifest is at the pinned version "
                    f"{task.pinned_version!r} (the candidates carry {available}); "
                    "the schema/version rule accepts any registry row's version "
                    "when the caller pins none and demands an exact match when "
                    "one is pinned — a pinned version never falls through to a "
                    "row at another version"
                ),
                manifest_id=task.preferred_manifest_id,
            )

    # -- (3) the required-capability subset, meaningful in both directions --
    pool = tuple(
        manifest
        for manifest in pool
        if _capability_eligible(task.required_capabilities, manifest, mandate, delegated_any)
    )
    if not pool:
        return DispatchRefusal(
            task_id=task.task_id,
            reason=NO_CAPABLE_SUBAGENT,
            detail=_capability_refusal_detail(task, rows, preferred, mandate, delegated_any),
            manifest_id=task.preferred_manifest_id,
        )

    # -- (5) the trust demands: tier floor, then mediation mode; each a
    #    filter, so no candidate the demand excluded can fall through --
    if task.required_evidence_tier is not None:
        if task.required_evidence_tier not in _EVIDENCE_TIERS:
            raise ValueError(
                f"required_evidence_tier {task.required_evidence_tier!r} is not one "
                f"of {_EVIDENCE_TIERS}; a tier floor outside the vocabulary cannot "
                "be compared"
            )
        floor = _EVIDENCE_TIERS.index(task.required_evidence_tier)
        held_tiers = sorted({manifest.evidence_tier for manifest in pool})
        pool = tuple(
            manifest
            for manifest in pool
            if _EVIDENCE_TIERS.index(manifest.evidence_tier) >= floor
        )
        if not pool:
            return DispatchRefusal(
                task_id=task.task_id,
                reason=TIER_REFUSED,
                detail=(
                    f"no candidate manifest reaches the required evidence tier "
                    f"{task.required_evidence_tier} (the candidates sit at "
                    f"{held_tiers}); a tier floor is a trust demand — no candidate "
                    "below it is tried, so none falls through to lower-trust "
                    "evidence (spec §5.3)"
                ),
                manifest_id=task.preferred_manifest_id,
            )
    if task.required_mediation_mode is not None:
        held_modes = sorted({manifest.mediation_mode for manifest in pool})
        pool = tuple(
            manifest
            for manifest in pool
            if manifest.mediation_mode == task.required_mediation_mode
        )
        if not pool:
            return DispatchRefusal(
                task_id=task.task_id,
                reason=MEDIATION_REFUSED,
                detail=(
                    f"no candidate manifest mediates the required way "
                    f"{task.required_mediation_mode!r} (the candidates run "
                    f"{held_modes}); the required mode is a trust demand — no "
                    "candidate beside it is tried, so none falls through to a "
                    "weaker-mediated row (spec §5.3)"
                ),
                manifest_id=task.preferred_manifest_id,
            )

    refusals: list[DispatchRefusal] = []
    for manifest in pool:
        refusal = _gate_refusal(
            task,
            manifest,
            mandate,
            manifest_registry,
            now,
            budget_ledger=budget_ledger,
            invocation_key=invocation_key or "",
            package_trust=package_trust,
        )
        if refusal is None:
            manifest_registry.acquire(manifest.id)
            return _assignment(task, manifest, mandate, manifest_registry)
        refusals.append(refusal)
    return refusals[0]


def _capability_eligible(
    required: frozenset[str],
    manifest: SubagentManifest,
    mandate: DispatchMandate,
    delegated_any: bool,
) -> bool:
    """Whether one candidate satisfies the capability gate for this task.

    A non-empty required set is the plain subset check it always was. An
    *empty* required set is the named claim ``empty-required-unprivileged-v1``
    (spec §5.3 tail: an empty set must not bypass the check): the task
    asserts it needs no privileged capability, so the gate requires the
    manifest to hold none — or, when the mandate expresses a delegated
    authority, to hold only what the delegated grant covers. The
    delegated gate stays fail-closed exactly like the expressed-grant
    rule: an expressed grant with no capabilities admits no capable
    manifest at all.
    """
    if required:
        return required <= manifest.capabilities
    if delegated_any:
        return manifest.capabilities <= mandate.delegated_capabilities
    return not manifest.capabilities


def _capability_refusal_detail(
    task: DispatchTask,
    rows: tuple[SubagentManifest, ...],
    preferred: SubagentManifest | None,
    mandate: DispatchMandate,
    delegated_any: bool,
) -> str:
    """The capability refusal's reason, naming which side of the rule bit."""
    if task.required_capabilities:
        return (
            "no manifest holds the required capabilities "
            f"{sorted(task.required_capabilities)}"
        )
    candidates = (preferred,) if preferred is not None else rows
    held = sorted({capability for m in candidates for capability in m.capabilities})
    if delegated_any:
        return (
            "the task requires no capabilities, so only manifests inside the "
            f"delegated capability grant {sorted(mandate.delegated_capabilities)} "
            f"match ({_EMPTY_REQUIRED_RULE}); the candidates held {held}"
        )
    return (
        "the task requires no capabilities, so only unprivileged manifests match "
        f"({_EMPTY_REQUIRED_RULE}); the candidates held capabilities {held}"
    )


def _binding_refusal(
    task: DispatchTask,
    manifest: SubagentManifest,
) -> DispatchRefusal | None:
    """Spec §5.3 check (4): the harness kind and the verified runtime binding.

    An internal row runs in PAA's own process — there is no binding to
    verify, and the row's shape guarantees it names none. An external row
    was bound and tier-capped at registration; this gate re-verifies, at
    dispatch time, that the binding still resolves, still carries
    verified facts, and still covers the manifest's evidence tier — a
    harness can be uninstalled, unmarked or re-capped between
    registration and dispatch, and §5.5's rule is that a missing,
    unverified or out-of-range binding is refused *before a child process
    starts*. Function-level import, deliberately: the same lazy
    discipline :mod:`paa.agents.manifest` documents for the thread
    package, so a dispatch that never sees an external row never pays for
    the import.
    """
    if manifest.harness_kind not in EXTERNAL_HARNESS_KINDS:
        return None
    from paa.thread.errors import ThreadError
    from paa.thread.harness import get_binding

    binding_id = manifest.binding_id or ""
    try:
        binding = get_binding(binding_id, require_verified=True)
    except ThreadError as exc:
        return DispatchRefusal(
            task_id=task.task_id,
            reason=BINDING_UNVERIFIED,
            detail=(
                f"the external {manifest.harness_kind} manifest {manifest.id} "
                f"binds {binding_id!r}, which is not a verified runtime binding "
                f"at dispatch time: {exc.message} — a missing, unverified or "
                "out-of-range binding is refused before a child process starts "
                "(spec §5.5)"
            ),
            manifest_id=manifest.id,
        )
    if (
        _EVIDENCE_TIERS.index(manifest.evidence_tier)
        > _EVIDENCE_TIERS.index(binding.evidence_tier_cap)
    ):
        return DispatchRefusal(
            task_id=task.task_id,
            reason=BINDING_UNVERIFIED,
            detail=(
                f"the external manifest {manifest.id} claims evidence tier "
                f"{manifest.evidence_tier}, above the verified binding "
                f"{binding_id!r}'s cap {binding.evidence_tier_cap} at dispatch "
                "time — an out-of-range binding is refused before a child "
                "process starts (spec §5.5)"
            ),
            manifest_id=manifest.id,
        )
    return None


def _gate_refusal(
    task: DispatchTask,
    manifest: SubagentManifest,
    mandate: DispatchMandate,
    manifest_registry: SubagentRegistry,
    now: datetime | None = None,
    *,
    budget_ledger: BudgetLedger | None = None,
    invocation_key: str = "",
    package_trust: PackageTrustBoundary | None = None,
) -> DispatchRefusal | None:
    """The first failed gate for one candidate, or ``None`` if it passes all.

    The gate order is the module's contract and follows spec §5.3's
    numbered checks for everything the walk owns: verified binding (4),
    the mandate block — delegated domains and capabilities, then the
    grant's own bounds (expiry, delegation shape, envelope) riding it —
    (6), policy (7), budget availability and enforcement authority (8,
    where the ledger reservation is taken: after the mandate and policy
    gates, before the slot acquire, exactly the placement
    :mod:`paa.agents.budget` documents), concurrency (9), and the
    installed-digest-and-trust check (10), real for package-bound rows
    since WS3 and the documented pass-through for unbound ones. Checks
    (1)-(3) and (5) filtered the candidate set before this walk (see
    :func:`dispatch`). A refusal names the *first* gate that failed,
    because that is the gate the caller's journal should show.
    """
    # -- (4) harness kind and verified runtime binding --
    binding_refusal = _binding_refusal(task, manifest)
    if binding_refusal is not None:
        return binding_refusal

    # -- (6) the parent mandate: delegated write domains and capabilities --
    delegated_any = (
        mandate.delegated_write_domains_expressed
        or bool(mandate.delegated_write_domains)
        or bool(mandate.delegated_capabilities)
    )
    over_scope = manifest.write_scope - mandate.allowed_write_scope
    over_delegated: frozenset[str] = frozenset()
    if delegated_any:
        # An expressed delegated authority is the tighter grant: the
        # manifest must fit inside it too, so a manifest can neither
        # write outside the delegated domains nor hold capabilities the
        # grant did not hand down.
        over_delegated = manifest.write_scope - mandate.delegated_write_domains
        over_scope |= over_delegated
    if over_scope:
        detail = (
            "manifest write scope exceeds the mandate's: "
            f"{sorted(manifest.write_scope)} requested, "
            f"{sorted(mandate.allowed_write_scope)} granted"
        )
        if over_delegated:
            # The delegated intersection is what refused this candidate,
            # so the detail names the delegated set too — the journal
            # must show which bound bit, not just the profile ceiling's.
            detail += (
                f", {sorted(mandate.delegated_write_domains)} delegated "
                "(the delegated grant is the tighter bound here)"
            )
        return DispatchRefusal(
            task_id=task.task_id,
            reason=SCOPE_EXCEEDED,
            detail=detail,
            manifest_id=manifest.id,
        )
    over_capabilities: frozenset[str] = frozenset()
    if delegated_any:
        over_capabilities = (
            manifest.capabilities - mandate.delegated_capabilities
        )
    if over_capabilities:
        return DispatchRefusal(
            task_id=task.task_id,
            reason=SCOPE_EXCEEDED,
            detail=(
                "manifest capabilities exceed the delegated grant's: "
                f"{sorted(manifest.capabilities)} requested, "
                f"{sorted(mandate.delegated_capabilities)} delegated"
            ),
            manifest_id=manifest.id,
        )

    # -- (6, riding) the grant's own bounds: expiry, delegation shape,
    #    envelope — all "the grant over this child", so they sit in the
    #    mandate block, ahead of the posture --
    if mandate.expires_at is not None:
        expires_at = (
            mandate.expires_at
            if mandate.expires_at.tzinfo
            else mandate.expires_at.replace(tzinfo=UTC)
        )
        observed = now if now is not None else datetime.now(UTC)
        if observed >= expires_at:
            return DispatchRefusal(
                task_id=task.task_id,
                reason=SCOPE_EXPIRED,
                detail=(
                    f"the mandate expired at {expires_at.isoformat()}, "
                    f"which is not after the observed {observed.isoformat()}"
                ),
                manifest_id=manifest.id,
            )
    if delegated_any:
        depth_refusal = _delegation_shape_refusal(task, manifest, mandate)
        if depth_refusal is not None:
            return depth_refusal
    envelope_refusal = _envelope_refusal(task, manifest, mandate)
    if envelope_refusal is not None:
        return envelope_refusal

    # -- (7) the active policy profile --
    if manifest.write_scope and mandate.policy not in _WRITE_ADMITTING_PROFILES:
        return DispatchRefusal(
            task_id=task.task_id,
            reason=POLICY_REFUSED,
            detail=(
                f"policy {mandate.policy.value} does not admit the "
                f"workspace-writing {manifest.harness_kind} work "
                f"{manifest.id} would do"
            ),
            manifest_id=manifest.id,
        )

    # -- (8) budget availability and enforcement authority --
    if (
        mandate.budget_remaining is not None
        and task.steps_needed > mandate.budget_remaining
    ):
        return DispatchRefusal(
            task_id=task.task_id,
            reason=BUDGET_EXCEEDED,
            detail=(
                f"the task needs {task.steps_needed} steps, the mandate has "
                f"{mandate.budget_remaining} remaining"
            ),
            manifest_id=manifest.id,
        )
    if mandate.budget_remaining is None and manifest.harness_kind != "internal":
        # internal-unbudgeted-compat-v1 covers internal rows only: an
        # external harness without a budget is not unbounded, it is
        # unnumbered — and an unnumbered budget is an unbounded bill.
        return DispatchRefusal(
            task_id=task.task_id,
            reason=BUDGET_MISSING,
            detail=(
                f"the external {manifest.harness_kind} manifest {manifest.id} "
                "requires a budget the mandate does not carry "
                "(budget_remaining is None)"
            ),
            manifest_id=manifest.id,
        )
    reserved = False
    if budget_ledger is not None:
        # The reservation is the enforcement point (paa.agents.budget's
        # reserve-before-launch rule), taken here — between the gates and
        # the slot acquire — so a candidate refused above never touched
        # the grant, and a redelivered decision re-taking the same key
        # never double-spends.
        reservation = budget_ledger.reserve(invocation_key, task.steps_needed)
        if not reservation.granted:
            return DispatchRefusal(
                task_id=task.task_id,
                reason=BUDGET_EXCEEDED,
                detail=(
                    f"the grant could not reserve {task.steps_needed} steps "
                    f"for manifest {manifest.id}: "
                    f"{budget_ledger.remaining} remain after earlier "
                    "reservations and charges"
                ),
                manifest_id=manifest.id,
            )
        reserved = True

    def _release_unused_reservation() -> None:
        # A refusal after the reservation must hand the allowance back: it
        # belongs to an invocation that did not launch. Check (9) inlines
        # the same rule; the package-trust gates below share this helper so
        # no post-reserve refusal leaks the grant.
        if budget_ledger is not None and reserved:
            budget_ledger.release(invocation_key)

    # -- (9) the manifest's concurrency reservation --
    if manifest_registry.live_count(manifest.id) >= manifest.concurrency_cap:
        _release_unused_reservation()
        return DispatchRefusal(
            task_id=task.task_id,
            reason=CONCURRENCY_EXCEEDED,
            detail=(
                f"manifest {manifest.id} is at its concurrency cap "
                f"({manifest.concurrency_cap})"
            ),
            manifest_id=manifest.id,
        )

    # -- (10) installed implementation/package digest and trust state. Real
    #    for package-bound rows since WS3 (interop spec §7.4): a manifest
    #    carrying ``source_package_digest`` is dispatched only when the
    #    trust boundary answers that the package is a registered install
    #    record (``UNTRUSTED_PACKAGE`` otherwise), not revoked since
    #    (``PACKAGE_REVOKED`` — revocation blocks new dispatches, never
    #    rewriting past evidence), and still bound to *this* manifest id
    #    and version (``PACKAGE_DIGEST_MISMATCH`` — the digest is the
    #    identity, and a record bound to another row is not this row's
    #    backing). The comparison is over the exact digest string, never a
    #    package name. A bound row with no boundary at all refuses
    #    fail-closed: an unanswerable trust question is not a pass. An
    #    unbound row — every built-in — passes here as the documented
    #    pass-through it has always been: there is nothing to consult.
    if manifest.source_package_digest is None:
        return None
    if package_trust is None:
        _release_unused_reservation()
        return DispatchRefusal(
            task_id=task.task_id,
            reason=UNTRUSTED_PACKAGE,
            detail=(
                f"manifest {manifest.id} binds package digest "
                f"{manifest.source_package_digest[:12]}… but no package "
                "trust boundary was supplied — a package-bound row is "
                "dispatched only through an answered trust check, never "
                "as an unchecked pass"
            ),
            manifest_id=manifest.id,
        )
    verdict = package_trust.package_trust(
        manifest.source_package_digest, manifest.id, manifest.version
    )
    if not verdict.known:
        _release_unused_reservation()
        return DispatchRefusal(
            task_id=task.task_id,
            reason=UNTRUSTED_PACKAGE,
            detail=(
                f"manifest {manifest.id} binds package digest "
                f"{manifest.source_package_digest[:12]}… which is not a "
                "registered install record — only packages that passed "
                "every installation gate (spec §7.3) back a dispatchable row"
            ),
            manifest_id=manifest.id,
        )
    if verdict.revoked:
        _release_unused_reservation()
        return DispatchRefusal(
            task_id=task.task_id,
            reason=PACKAGE_REVOKED,
            detail=(
                f"manifest {manifest.id}'s backing package "
                f"{manifest.source_package_digest[:12]}… is revoked — "
                "revocation makes a package ineligible for new dispatches "
                "(spec §7.4); existing invocation evidence is untouched"
            ),
            manifest_id=manifest.id,
        )
    if not verdict.manifest_binding_matches:
        _release_unused_reservation()
        return DispatchRefusal(
            task_id=task.task_id,
            reason=PACKAGE_DIGEST_MISMATCH,
            detail=(
                f"the install record for {manifest.source_package_digest[:12]}… "
                f"does not bind manifest {manifest.id} at version "
                f"{manifest.version} — the row's declared binding disagrees "
                "with the record the registry approved"
            ),
            manifest_id=manifest.id,
        )
    return None


def _envelope_refusal(
    task: DispatchTask,
    manifest: SubagentManifest,
    mandate: DispatchMandate,
) -> DispatchRefusal | None:
    """The grant's envelope bounds against the manifest's declared limits.

    The grant's envelope cannot be widened by a manifest (spec §5.1): a
    row that declares a wall-clock limit *beyond* the grant's
    ``child_wall_clock_seconds`` is an overclaim, refused — the same lie a
    tier overclaim is, one layer up. Spend is not compared numerically
    here because the manifest's ``spend_cap`` is a note, not a number; the
    grant's ``spend_ceiling_usd`` is the binding cap and rides the
    assignment's obligations beside the note. ``child_token_budget`` is
    v1-carried-and-journaled with enforcement deferred — there is no v1
    dial to compare against, and this gate refuses to pretend otherwise.
    """
    if (
        mandate.child_wall_clock_seconds is not None
        and manifest.wall_clock_limit_s is not None
        and manifest.wall_clock_limit_s > mandate.child_wall_clock_seconds
    ):
        return DispatchRefusal(
            task_id=task.task_id,
            reason=ENVELOPE_EXCEEDED,
            detail=(
                f"manifest {manifest.id} declares wall_clock_limit_s "
                f"{manifest.wall_clock_limit_s}, beyond the grant's "
                f"child_wall_clock_seconds "
                f"{mandate.child_wall_clock_seconds}; a manifest cannot "
                "widen the grant's envelope (spec §5.1)"
            ),
            manifest_id=manifest.id,
        )
    return None


def _delegation_shape_refusal(
    task: DispatchTask,
    manifest: SubagentManifest,
    mandate: DispatchMandate,
) -> DispatchRefusal | None:
    """The grant's delegation-shape bounds, once delegated authority is expressed.

    ``spawn_children`` is the master switch for a second level (a grant
    that did not affirmatively allow it does not beget delegation);
    ``max_delegation_depth`` caps the depth the grant tolerates;
    ``max_delegated_children`` caps the live fan-out already charged to
    it. All three are the grant's own words — the modality profile's
    recursion ceiling still applies above them, in the delegation graph.
    """
    if task.delegation_depth > 1 and not mandate.spawn_children:
        return DispatchRefusal(
            task_id=task.task_id,
            reason=DELEGATION_DEPTH_EXCEEDED,
            detail=(
                f"the grant did not allow children to spawn children "
                f"(spawn_children is false), and manifest {manifest.id} "
                f"was asked for delegation depth {task.delegation_depth}"
            ),
            manifest_id=manifest.id,
        )
    if (
        mandate.max_delegation_depth is not None
        and task.delegation_depth > mandate.max_delegation_depth
    ):
        return DispatchRefusal(
            task_id=task.task_id,
            reason=DELEGATION_DEPTH_EXCEEDED,
            detail=(
                f"delegation depth {task.delegation_depth} exceeds the "
                f"grant's max_delegation_depth {mandate.max_delegation_depth} "
                f"for manifest {manifest.id}"
            ),
            manifest_id=manifest.id,
        )
    if (
        mandate.max_delegated_children is not None
        and task.delegated_children_so_far >= mandate.max_delegated_children
    ):
        return DispatchRefusal(
            task_id=task.task_id,
            reason=DELEGATION_DEPTH_EXCEEDED,
            detail=(
                f"the grant already holds {task.delegated_children_so_far} "
                "live delegated children, at its max_delegated_children "
                f"{mandate.max_delegated_children}, so manifest {manifest.id} "
                "cannot take another"
            ),
            manifest_id=manifest.id,
        )
    return None


def _intersect_bound(first: int | None, second: int | None) -> int | None:
    """The tighter of two bounds; ``None`` is unbounded on either side."""
    if first is None:
        return second
    if second is None:
        return first
    return min(first, second)


def _assignment(
    task: DispatchTask,
    manifest: SubagentManifest,
    mandate: DispatchMandate,
    manifest_registry: SubagentRegistry,
) -> SubagentAssignment:
    """Build the assignment, with every passed gate recorded as a reason."""
    if task.required_capabilities:
        capability_reason = (
            f"capability match: {sorted(task.required_capabilities)}"
        )
    else:
        capability_reason = (
            "capability match: none required "
            f"({_EMPTY_REQUIRED_RULE}: the task claims no privileged capability)"
        )
    if manifest.write_scope:
        scope_reason = (
            f"write scope {sorted(manifest.write_scope)} covered by the mandate"
        )
    else:
        scope_reason = "write scope: none requested"
    budget_reason = (
        "budget: unbounded"
        if mandate.budget_remaining is None
        else (
            f"budget: {task.steps_needed} of {mandate.budget_remaining} "
            "remaining steps"
        )
    )
    expertise_reason = (
        "expertise: evaluated (earned by the routing eval)"
        if manifest.expertise == "evaluated"
        else "expertise: labelled (a claim until the routing eval earns it)"
    )
    trust_reasons: list[str] = []
    if task.required_evidence_tier is not None:
        trust_reasons.append(
            f"evidence tier {manifest.evidence_tier} meets the required "
            f"floor {task.required_evidence_tier}"
        )
    if task.required_mediation_mode is not None:
        trust_reasons.append(
            f"mediation mode {manifest.mediation_mode} matches the required "
            f"{task.required_mediation_mode}"
        )
    if manifest.source_package_digest is not None:
        # Check (10) passed for this candidate — the assignment records it,
        # so the journal shows the package-trust fact beside the others.
        trust_reasons.append(
            "package trust: the bound digest "
            f"{manifest.source_package_digest[:12]}… is a registered, "
            "unrevoked install record still bound to this manifest (check 10)"
        )
    return SubagentAssignment(
        manifest_id=manifest.id,
        task_id=task.task_id,
        reasons=(
            capability_reason,
            *trust_reasons,
            scope_reason,
            f"policy {mandate.policy.value} admits this manifest",
            (
                f"concurrency slot {manifest_registry.live_count(manifest.id)} "
                f"of {manifest.concurrency_cap}"
            ),
            budget_reason,
            expertise_reason,
        ),
        harness_kind=manifest.harness_kind,
        mediation_mode=manifest.mediation_mode,
        evidence_tier=manifest.evidence_tier,
        binding_id=manifest.binding_id,
        expertise=manifest.expertise,
        enforcement=EnforcementObligations(
            wall_clock_limit_s=_intersect_bound(
                manifest.wall_clock_limit_s, mandate.child_wall_clock_seconds
            ),
            wall_clock_enforced_by="paa",
            spend_cap=manifest.spend_cap,
            spend_ceiling_usd=mandate.spend_ceiling_usd,
            spend_enforced_by=(
                "provider"
                if manifest.harness_kind in EXTERNAL_HARNESS_KINDS
                else "paa"
            ),
            token_budget=mandate.child_token_budget,
        ),
    )
