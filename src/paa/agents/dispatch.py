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

The envelope limits (wall clock, spend) are *recorded*, not pretended:
wall-clock is enforced in PAA, and spend for external rows is enforced at
the provider where PAA cannot see token counts — the assignment carries
both as enforcement obligations, per ADR-0060 §4, so a report can say who
enforces what instead of implying PAA holds a dial it does not have.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from paa.agents.manifest import EXTERNAL_HARNESS_KINDS, SubagentManifest, SubagentRegistry
from paa.core.types import PolicyProfile

__all__ = [
    "BUDGET_EXCEEDED",
    "CONCURRENCY_EXCEEDED",
    "DISPATCH_REFUSALS",
    "NO_CAPABLE_SUBAGENT",
    "POLICY_REFUSED",
    "SCOPE_EXCEEDED",
    "DispatchMandate",
    "DispatchRefusal",
    "DispatchTask",
    "EnforcementObligations",
    "SubagentAssignment",
    "dispatch",
]

#: The named refusal reasons. They ride the returned
#: :class:`DispatchRefusal`'s ``reason`` field so the caller journals the
#: reason itself, without parsing prose.
NO_CAPABLE_SUBAGENT: Final = "NO_CAPABLE_SUBAGENT"
SCOPE_EXCEEDED: Final = "SCOPE_EXCEEDED"
POLICY_REFUSED: Final = "POLICY_REFUSED"
CONCURRENCY_EXCEEDED: Final = "CONCURRENCY_EXCEEDED"
BUDGET_EXCEEDED: Final = "BUDGET_EXCEEDED"

#: Every refusal reason the dispatcher can produce, in gate order. A new
#: gate means a new name here and a new branch in :func:`_gate_refusal` —
#: never a free-form detail string standing in for a reason.
DISPATCH_REFUSALS: tuple[str, ...] = (
    NO_CAPABLE_SUBAGENT,
    SCOPE_EXCEEDED,
    POLICY_REFUSED,
    CONCURRENCY_EXCEEDED,
    BUDGET_EXCEEDED,
)

#: The postures that admit work which writes. ``READ_ONLY`` and
#: ``CI_VERIFY_ONLY`` admit only manifests whose write scope is empty — a
#: read-only posture handing work to a workspace-writing subagent would be
#: the posture promising something the dispatch then breaks.
_WRITE_ADMITTING_PROFILES: frozenset[PolicyProfile] = frozenset(
    {PolicyProfile.WORKSPACE_WRITE, PolicyProfile.ASK_ON_SENSITIVE}
)


@dataclass(frozen=True, slots=True)
class DispatchTask:
    """One subtask awaiting a subagent.

    ``required_capabilities`` is the task's own claim about what it needs —
    the planner produces this content, and the dispatcher only ever checks
    it against registered rows. ``steps_needed`` is the budget the subtask
    will consume from the grant; one step is the default because a
    dispatch that cannot say what it costs should assume the least it can
    defend.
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


@dataclass(frozen=True, slots=True)
class DispatchMandate:
    """The dispatcher's view of one grant (ADR-0059: "checks mandate").

    This is *not* :class:`paa.ledger.mandate.Mandate` — the ledger's
    ``Scope`` carries a workspace path and a step budget but no write-domain
    set, and the dispatcher's scope gate needs the domain set. The
    orchestrator owns the adaptation (policy posture, allowed write
    domains, remaining steps) and hands the dispatcher the result, the way
    it hands the delegation graph its bounds.

    ``budget_remaining`` is the grant's unspent step budget; ``None`` is
    the honest "unbounded", not a zero a caller forgot to set.
    """

    policy: PolicyProfile
    allowed_write_scope: frozenset[str]
    budget_remaining: int | None = None


@dataclass(frozen=True, slots=True)
class EnforcementObligations:
    """Where each envelope limit is actually enforced (ADR-0060 §4).

    Wall-clock is enforced in PAA — the sandbox's own wall clock, for any
    binding. Spend is enforced at the provider for external rows (PAA sees
    no token counts from a vendor CLI) and in PAA for internal ones, where
    usage is visible. Recording the enforcement *place* is the honesty
    rule: an obligation without a named enforcer is a wish.
    """

    wall_clock_limit_s: int | None
    wall_clock_enforced_by: str
    spend_cap: str | None
    spend_enforced_by: str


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
) -> SubagentAssignment | DispatchRefusal:
    """Match one subtask to one subagent manifest — Python only, no model.

    The gates, in ADR-0059's order: capability (the task's required
    capabilities must be a subset of the manifest's), mandate scope (the
    grant's write domains must cover the manifest's write scope), policy
    (the posture must admit the work the manifest would do), concurrency
    (a slot must be free in the registry's in-process counter), budget
    (the grant's remaining steps must cover the task's). Candidates are
    tried in registry order — sorted by id, so the decision is
    reproducible — and the first manifest to pass every gate wins. If none
    passes, the first candidate's first failed gate is the recorded
    refusal.

    Everything here is pure except the one deliberate state touch: the
    winning manifest's concurrency slot is acquired in the registry's
    counter (the seam ADR-0059 names), and the caller releases it when the
    subagent finishes.
    """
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
        refusal = _gate_refusal(task, manifest, mandate, manifest_registry)
        if refusal is None:
            manifest_registry.acquire(manifest.id)
            return _assignment(task, manifest, mandate, manifest_registry)
        refusals.append(refusal)
    return refusals[0]


def _gate_refusal(
    task: DispatchTask,
    manifest: SubagentManifest,
    mandate: DispatchMandate,
    manifest_registry: SubagentRegistry,
) -> DispatchRefusal | None:
    """The first failed gate for one candidate, or ``None`` if it passes all.

    The gate order is the module's contract (scope, policy, concurrency,
    budget, after capability was checked by the caller) — a refusal names
    the *first* gate that failed, because that is the gate the caller's
    journal should show.
    """
    over_scope = manifest.write_scope - mandate.allowed_write_scope
    if over_scope:
        return DispatchRefusal(
            task_id=task.task_id,
            reason=SCOPE_EXCEEDED,
            detail=(
                "manifest write scope exceeds the mandate's: "
                f"{sorted(manifest.write_scope)} requested, "
                f"{sorted(mandate.allowed_write_scope)} granted"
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
    return None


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
            wall_clock_limit_s=manifest.wall_clock_limit_s,
            wall_clock_enforced_by="paa",
            spend_cap=manifest.spend_cap,
            spend_enforced_by=(
                "provider"
                if manifest.harness_kind in EXTERNAL_HARNESS_KINDS
                else "paa"
            ),
        ),
    )
