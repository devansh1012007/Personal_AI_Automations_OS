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
registry's own construction-time breaches, which are operator-facing
boundary conditions, not dispatch outcomes.

**Authority is mandate-derived and narrowed, never invented (spec §5.1).**
The :class:`DispatchMandate` the orchestrator hands in is built from the
*authoritative persisted mandate* — the lineage's ``MANDATE_GRANTED``
record — intersected with the policy profile's ceiling and narrowed by the
candidate manifest: a child may narrow, never broaden. The extension
gates (``BUDGET_MISSING``, ``SCOPE_EXPIRED``,
``DELEGATION_DEPTH_EXCEEDED``) and the capability side of the scope gate
make that intersection deterministic and journalable.

**Budgets are reserved, not checked after the fact.** When a
:class:`~paa.agents.budget.BudgetLedger` is supplied, the task's allowance
is reserved *before* the per-candidate gates run (the enforcement point:
remaining strictly decreases at commitment), released when the candidate
is refused for any other gate, and held by the assignment for the
orchestrator to reconcile at completion. The ledger answers granted or
not; naming the refusal stays here.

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
from typing import Final

from paa.agents.budget import BudgetLedger
from paa.agents.manifest import EXTERNAL_HARNESS_KINDS, SubagentManifest, SubagentRegistry
from paa.core.types import PolicyProfile

__all__ = [
    "BUDGET_EXCEEDED",
    "BUDGET_MISSING",
    "CONCURRENCY_EXCEEDED",
    "DELEGATION_DEPTH_EXCEEDED",
    "DISPATCH_REFUSALS",
    "ENVELOPE_EXCEEDED",
    "NO_CAPABLE_SUBAGENT",
    "POLICY_REFUSED",
    "SCOPE_EXCEEDED",
    "SCOPE_EXPIRED",
    "DelegatedAuthority",
    "DispatchMandate",
    "DispatchRefusal",
    "DispatchTask",
    "EnforcementObligations",
    "SpendAuthority",
    "SubagentAssignment",
    "dispatch",
    "intersect_authority",
]

#: The named refusal reasons. They ride the returned
#: :class:`DispatchRefusal`'s ``reason`` field so the caller journals the
#: reason itself, without parsing prose.
NO_CAPABLE_SUBAGENT: Final = "NO_CAPABLE_SUBAGENT"
SCOPE_EXCEEDED: Final = "SCOPE_EXCEEDED"
POLICY_REFUSED: Final = "POLICY_REFUSED"
CONCURRENCY_EXCEEDED: Final = "CONCURRENCY_EXCEEDED"
BUDGET_EXCEEDED: Final = "BUDGET_EXCEEDED"
BUDGET_MISSING: Final = "BUDGET_MISSING"
SCOPE_EXPIRED: Final = "SCOPE_EXPIRED"
DELEGATION_DEPTH_EXCEEDED: Final = "DELEGATION_DEPTH_EXCEEDED"
ENVELOPE_EXCEEDED: Final = "ENVELOPE_EXCEEDED"

#: Every refusal reason the dispatcher can produce, in gate order. A new
#: gate means a new name here and a new branch in :func:`_gate_refusal` —
#: never a free-form detail string standing in for a reason.
DISPATCH_REFUSALS: tuple[str, ...] = (
    NO_CAPABLE_SUBAGENT,
    SCOPE_EXCEEDED,
    POLICY_REFUSED,
    CONCURRENCY_EXCEEDED,
    BUDGET_EXCEEDED,
    BUDGET_MISSING,
    SCOPE_EXPIRED,
    DELEGATION_DEPTH_EXCEEDED,
    ENVELOPE_EXCEEDED,
)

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
    it against registered rows. ``steps_needed`` is the budget the subtask
    will consume from the grant; one step is the default because a
    dispatch that cannot say what it costs should assume the least it can
    defend. ``delegation_depth`` is the depth the dispatched child will
    occupy (1 for a first-level delegation) and ``delegated_children_so_far``
    is how many children are live under the grant already — both default
    to 0, which keeps the delegation-shape gate inactive for callers that
    do not track them.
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


def dispatch(
    task: DispatchTask,
    manifest_registry: SubagentRegistry,
    mandate: DispatchMandate,
    *,
    budget_ledger: BudgetLedger | None = None,
    invocation_key: str | None = None,
    now: datetime | None = None,
) -> SubagentAssignment | DispatchRefusal:
    """Match one subtask to one subagent manifest — Python only, no model.

    The gates, in order and all deterministic: capability (the task's
    required capabilities must be a subset of the manifest's), then per
    candidate — **reserve** (when a budget ledger is supplied, the task's
    allowance is taken before the gates, per
    :mod:`paa.agents.budget`'s reserve-before-launch rule), **scope**
    (the grant's write domains must cover the manifest's write scope,
    and an expressed delegated authority must cover its capabilities),
    **policy** (the posture must admit the work the manifest would do),
    **concurrency** (a slot must be free in the registry's in-process
    counter), **budget** (``BUDGET_EXCEEDED`` when the grant's remaining
    steps cannot cover the task's; ``BUDGET_MISSING`` when an *external*
    row is dispatched with no budget at all — ``None`` is unbounded only
    for internal rows, the named ``internal-unbudgeted-compat-v1`` rule),
    **expiry** (``SCOPE_EXPIRED`` once ``expires_at`` has passed), and
    **delegation shape** (``DELEGATION_DEPTH_EXCEEDED`` when the grant's
    spawn/depth/children bounds refuse this depth or fan-out). A refused
    candidate releases the reservation it took, so a refusal never leaks
    an allowance. Candidates are tried in registry order — sorted by id,
    so the decision is reproducible — and the first manifest to pass
    every gate wins, holding its concurrency slot and its budget
    reservation until the caller releases or reconciles them. If none
    passes, the first candidate's first failed gate is the recorded
    refusal.

    ``now`` pins the clock the expiry gate compares against; ``None``
    uses the current UTC time. Supply it wherever the decision must be
    reproducible (tests, replay).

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
        candidates = (
            [preferred]
            if task.required_capabilities <= preferred.capabilities
            else []
        )
    else:
        candidates = [
            manifest
            for manifest in rows
            if task.required_capabilities <= manifest.capabilities
        ]
    if not candidates:
        return DispatchRefusal(
            task_id=task.task_id,
            reason=NO_CAPABLE_SUBAGENT,
            detail=(
                "no manifest holds the required capabilities "
                f"{sorted(task.required_capabilities)}"
            ),
            manifest_id=task.preferred_manifest_id,
        )
    refusals: list[DispatchRefusal] = []
    for manifest in candidates:
        if budget_ledger is not None:
            reservation = budget_ledger.reserve(
                invocation_key or "", task.steps_needed
            )
            if not reservation.granted:
                refusals.append(
                    DispatchRefusal(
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
                )
                continue
        refusal = _gate_refusal(task, manifest, mandate, manifest_registry, now)
        if refusal is None:
            manifest_registry.acquire(manifest.id)
            return _assignment(task, manifest, mandate, manifest_registry)
        if budget_ledger is not None:
            # A refusal after a reservation must release the reservation:
            # the allowance belongs to an invocation that did not launch.
            budget_ledger.release(invocation_key or "")
        refusals.append(refusal)
    return refusals[0]


def _gate_refusal(
    task: DispatchTask,
    manifest: SubagentManifest,
    mandate: DispatchMandate,
    manifest_registry: SubagentRegistry,
    now: datetime | None = None,
) -> DispatchRefusal | None:
    """The first failed gate for one candidate, or ``None`` if it passes all.

    The gate order is the module's contract — scope, policy, concurrency,
    budget-exceeded, budget-missing, expiry, delegation shape, envelope,
    after capability was checked by the caller and the budget reservation
    was taken before this runs — and a refusal names the *first* gate that
    failed, because that is the gate the caller's journal should show.
    """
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
    if manifest_registry.live_count(manifest.id) >= manifest.concurrency_cap:
        return DispatchRefusal(
            task_id=task.task_id,
            reason=CONCURRENCY_EXCEEDED,
            detail=(
                f"manifest {manifest.id} is at its concurrency cap "
                f"({manifest.concurrency_cap})"
            ),
            manifest_id=manifest.id,
        )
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
    return SubagentAssignment(
        manifest_id=manifest.id,
        task_id=task.task_id,
        reasons=(
            f"capability match: {sorted(task.required_capabilities)}",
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
