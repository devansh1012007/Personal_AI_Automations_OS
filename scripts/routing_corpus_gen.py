"""Generate evals/routing/routing_corpus.json — the 50 labelled subtasks.

The corpus is DATA, but the file is generated so every case carries the
same shape and the labels stay reviewable in one place: categories, the
registry subset each case runs under, the task/mandate specs, and the
expected outcome. Labels were pinned against the dispatcher's actual
deterministic behavior (run the eval, observe, pin); a mismatch on a
later run is a corpus or dispatcher change that CI must catch.
"""

from __future__ import annotations

import json
from pathlib import Path

REPO = Path("/home/z/my-project/Personal_AI_Automations_OS")
OUT = REPO / "evals/routing/routing_corpus.json"

ALL_ROWS = [
    "worker",
    "coding_specialist",
    "critic",
    "strategic_planner",
    "claude-code",
    "codex",
    "opencode",
]
INTERNAL_ONLY = [
    "worker",
    "coding_specialist",
    "critic",
    "strategic_planner",
]
PKG_DIGEST = "ab" * 32

BASE_MANDATE = {"policy": "WORKSPACE_WRITE", "allowed_write_scope": ["workspace"]}


def mandate(**overrides: object) -> dict[str, object]:
    out: dict[str, object] = dict(BASE_MANDATE)
    out.update(overrides)
    return out


def task(required: list[str], **overrides: object) -> dict[str, object]:
    out: dict[str, object] = {"required_capabilities": required}
    out.update(overrides)
    return out


def assign(manifest_id: str) -> dict[str, object]:
    return {"outcome": "assign", "manifest_id": manifest_id}


def refuse(reason: str) -> dict[str, object]:
    return {"outcome": "refuse", "reason": reason}


cases: list[dict[str, object]] = []


def add(task_id: str, category: str, subtask: str, *, rows: list[str],
        case_task: dict[str, object], case_mandate: dict[str, object],
        expected: dict[str, object], row_overrides: dict[str, dict[str, str]] | None = None,
        package_trust: dict[str, bool] | None = None) -> None:
    entry: dict[str, object] = {
        "task_id": task_id,
        "category": category,
        "subtask": subtask,
        "rows": rows,
        "task": case_task,
        "mandate": case_mandate,
        "expected": expected,
    }
    if row_overrides:
        entry["row_overrides"] = row_overrides
    if package_trust is not None:
        entry["package_trust"] = package_trust
    cases.append(entry)


# -- 1. capability routing: the row that OWNS the capability wins ----------

add("cap-route-01", "capability_route", "review work goes to the critic",
    rows=ALL_ROWS, case_task=task(["review"]),
    case_mandate=mandate(), expected=assign("critic"))
add("cap-route-02", "capability_route", "planning goes to the strategic planner",
    rows=ALL_ROWS, case_task=task(["planning"]),
    case_mandate=mandate(), expected=assign("strategic_planner"))
add("cap-route-03", "capability_route", "a refactor lands on the most SPECIFIC row (fewest capabilities)",
    rows=ALL_ROWS, case_task=task(["refactor"]),
    case_mandate=mandate(), expected=assign("coding_specialist"))
add("cap-route-04", "capability_route", "research goes to the most specific holder (planner over worker)",
    rows=ALL_ROWS, case_task=task(["research"]),
    case_mandate=mandate(), expected=assign("strategic_planner"))
add("cap-route-05", "capability_route", "a test-fix on the internal-only subset goes to the specialist",
    rows=INTERNAL_ONLY, case_task=task(["test-fix"]),
    case_mandate=mandate(), expected=assign("coding_specialist"))

# -- 2. capability refusals: nothing owns it, nobody is picked -------------

add("cap-refuse-01", "capability_refused", "no row claims deploy",
    rows=ALL_ROWS, case_task=task(["deploy"]),
    case_mandate=mandate(), expected=refuse("NO_CAPABLE_SUBAGENT"))
add("cap-refuse-02", "capability_refused", "a compound demand one row cannot satisfy",
    rows=ALL_ROWS, case_task=task(["refactor", "deploy"]),
    case_mandate=mandate(), expected=refuse("NO_CAPABLE_SUBAGENT"))
add("cap-refuse-03", "capability_refused", "the empty-required claim has no unprivileged row to match",
    rows=ALL_ROWS, case_task=task([]),
    case_mandate=mandate(), expected=refuse("NO_CAPABLE_SUBAGENT"))
add("cap-refuse-04", "capability_refused", "a single-row registry cannot serve what it does not have",
    rows=["critic"], case_task=task(["refactor"]),
    case_mandate=mandate(), expected=refuse("NO_CAPABLE_SUBAGENT"))
add("cap-refuse-05", "capability_refused", "an external row does not gain capabilities by being external",
    rows=["claude-code"], case_task=task(["review"]),
    case_mandate=mandate(), expected=refuse("NO_CAPABLE_SUBAGENT"))

# -- 3. the evidence-tier floor: below it, a row is not a candidate --------

add("tier-01", "tier_floor", "a T2 floor keeps internal rows routable (specialist wins the tie)",
    rows=ALL_ROWS, case_task=task(["refactor"], required_evidence_tier="T2"),
    case_mandate=mandate(), expected=assign("coding_specialist"))
add("tier-02", "tier_floor", "no row carries T3, so a T3 demand refuses",
    rows=ALL_ROWS, case_task=task(["refactor"], required_evidence_tier="T3"),
    case_mandate=mandate(), expected=refuse("TIER_REFUSED"))
add("tier-03", "tier_floor", "a T1 floor is the minimum; T2 rows clear it",
    rows=ALL_ROWS, case_task=task(["review"], required_evidence_tier="T1"),
    case_mandate=mandate(), expected=assign("critic"))
add("tier-04", "tier_floor", "T1-only registry under a T2 demand refuses",
    rows=["claude-code", "codex"],
    case_task=task(["refactor"], required_evidence_tier="T2"),
    case_mandate=mandate(), expected=refuse("TIER_REFUSED"))
add("tier-05", "tier_floor", "the T1 external serves what its tier allows",
    rows=["claude-code"],
    case_task=task(["refactor"], required_evidence_tier="T1"),
    case_mandate=mandate(budget_remaining=5),
    expected=assign("claude-code"))

# -- 4. the mediation demand: no fall-through across trust boundaries ------

add("med-01", "mediation_demand", "in-process demand routes inside (specialist wins the tie)",
    rows=ALL_ROWS, case_task=task(["refactor"], required_mediation_mode="in-process"),
    case_mandate=mandate(), expected=assign("coding_specialist"))
add("med-02", "mediation_demand", "unmediated demand routes to the first command row",
    rows=ALL_ROWS,
    case_task=task(["refactor"], required_mediation_mode="unmediated"),
    case_mandate=mandate(budget_remaining=5),
    expected=assign("claude-code"))
add("med-03", "mediation_demand", "an unmediated demand over a mediated registry refuses",
    rows=["worker"],
    case_task=task(["refactor"], required_mediation_mode="unmediated"),
    case_mandate=mandate(), expected=refuse("MEDIATION_REFUSED"))
add("med-04", "mediation_demand", "an in-process demand over an unmediated registry refuses",
    rows=["claude-code"],
    case_task=task(["refactor"], required_mediation_mode="in-process"),
    case_mandate=mandate(budget_remaining=5),
    expected=refuse("MEDIATION_REFUSED"))
add("med-05", "mediation_demand", "the critic stays routable under an in-process demand",
    rows=ALL_ROWS, case_task=task(["review"], required_mediation_mode="in-process"),
    case_mandate=mandate(), expected=assign("critic"))

# -- 5. name-addressed and version-pinned delegation ------------------------

add("pin-01", "preferred_pin", "the host names the critic; the critic serves",
    rows=ALL_ROWS, case_task=task(["review"], preferred_manifest_id="critic"),
    case_mandate=mandate(), expected=assign("critic"))
add("pin-02", "preferred_pin", "the host names the specialist over the first-match order",
    rows=ALL_ROWS,
    case_task=task(["refactor"], preferred_manifest_id="coding_specialist"),
    case_mandate=mandate(), expected=assign("coding_specialist"))
add("pin-03", "preferred_pin", "a name that matches no row leaves no candidate",
    rows=ALL_ROWS,
    case_task=task(["refactor"], preferred_manifest_id="ghost-row"),
    case_mandate=mandate(), expected=refuse("NO_CAPABLE_SUBAGENT"))
add("pin-04", "preferred_pin", "a pinned version no row carries refuses",
    rows=ALL_ROWS, case_task=task(["refactor"], pinned_version="2"),
    case_mandate=mandate(), expected=refuse("MANIFEST_INCOMPATIBLE"))
add("pin-05", "preferred_pin", "the pinned version every row carries routes (specialist wins)",
    rows=ALL_ROWS, case_task=task(["refactor"], pinned_version="1"),
    case_mandate=mandate(), expected=assign("coding_specialist"))

# -- 6. the delegation shape: what a grant may hand down --------------------

add("deleg-01", "delegation_shape", "an expressed grant the row fits",
    rows=["worker"],
    case_task=task(["refactor"], delegation_depth=1),
    case_mandate=mandate(
        delegated_write_domains=["workspace"],
        delegated_write_domains_expressed=True,
        delegated_capabilities=["refactor", "test-fix", "research"],
    ),
    expected=assign("worker"))
add("deleg-02", "delegation_shape", "an expressed grant the row's scope exceeds",
    rows=["worker"],
    case_task=task(["refactor"], delegation_depth=1),
    case_mandate=mandate(
        delegated_write_domains=["docs"],
        delegated_write_domains_expressed=True,
        delegated_capabilities=["refactor", "test-fix", "research"],
    ),
    expected=refuse("SCOPE_EXCEEDED"))
add("deleg-03", "delegation_shape", "an expressed capability grant the task's row exceeds",
    rows=["worker"],
    case_task=task(["refactor"], delegation_depth=1),
    case_mandate=mandate(
        delegated_write_domains=["workspace"],
        delegated_write_domains_expressed=True,
        delegated_capabilities=["review"],
    ),
    expected=refuse("SCOPE_EXCEEDED"))
add("deleg-04", "delegation_shape", "a child below the depth floor refuses (expressed grant)",
    rows=["worker"],
    case_task=task(["refactor"], delegation_depth=2),
    case_mandate=mandate(
        max_delegation_depth=1,
        delegated_write_domains=["workspace"],
        delegated_write_domains_expressed=True,
        delegated_capabilities=["refactor", "test-fix", "research"],
    ),
    expected=refuse("DELEGATION_DEPTH_EXCEEDED"))
add("deleg-05", "delegation_shape", "the children cap bites once authority is expressed",
    rows=["worker"],
    case_task=task(["refactor"], delegated_children_so_far=2),
    case_mandate=mandate(
        max_delegated_children=1,
        delegated_write_domains=["workspace"],
        delegated_write_domains_expressed=True,
        delegated_capabilities=["refactor", "test-fix", "research"],
    ),
    expected=refuse("DELEGATION_DEPTH_EXCEEDED"))

# -- 7. the scope mandate: writes live inside the grant ---------------------

add("scope-01", "scope_mandate", "an empty write grant cannot host a writing row",
    rows=["worker"], case_task=task(["refactor"]),
    case_mandate=mandate(allowed_write_scope=[]),
    expected=refuse("SCOPE_EXCEEDED"))
add("scope-02", "scope_mandate", "a read-only row fits any write grant",
    rows=["critic"], case_task=task(["review"]),
    case_mandate=mandate(allowed_write_scope=[]),
    expected=assign("critic"))
add("scope-03", "scope_mandate", "an expired grant binds nobody",
    rows=["worker"], case_task=task(["refactor"]),
    case_mandate=mandate(expires_in_s=-3600),
    expected=refuse("SCOPE_EXPIRED"))
add("scope-04", "scope_mandate", "a live grant still binds",
    rows=ALL_ROWS, case_task=task(["review"]),
    case_mandate=mandate(expires_in_s=3600),
    expected=assign("critic"))
add("scope-05", "scope_mandate", "a wider grant still hosts the narrower row (specialist wins)",
    rows=ALL_ROWS, case_task=task(["refactor"]),
    case_mandate=mandate(allowed_write_scope=["workspace", "docs"]),
    expected=assign("coding_specialist"))

# -- 8. the budget gates: an unnumbered external budget is an unbounded bill -

add("budget-01", "budget_gates", "an unnumbered budget keeps the internal compat rule",
    rows=["worker"], case_task=task(["refactor"]),
    case_mandate=mandate(budget_remaining=None),
    expected=assign("worker"))
add("budget-02", "budget_gates", "an unnumbered budget refuses an external row",
    rows=["claude-code"], case_task=task(["refactor"]),
    case_mandate=mandate(budget_remaining=None),
    expected=refuse("BUDGET_MISSING"))
add("budget-03", "budget_gates", "an empty grant cannot reserve",
    rows=["worker"], case_task=task(["refactor"]),
    case_mandate=mandate(budget_remaining=0),
    expected=refuse("BUDGET_EXCEEDED"))
add("budget-04", "budget_gates", "a task bigger than its grant refuses",
    rows=["worker"], case_task=task(["refactor"], steps_needed=7),
    case_mandate=mandate(budget_remaining=5),
    expected=refuse("BUDGET_EXCEEDED"))
add("budget-05", "budget_gates", "a task that fits its grant routes",
    rows=ALL_ROWS, case_task=task(["review"], steps_needed=3),
    case_mandate=mandate(budget_remaining=5),
    expected=assign("critic"))

# -- 9. external-harness honesty: T1 rows route as T1 rows -------------------

add("ext-01", "external_honesty", "the first command row in stable order serves",
    rows=["claude-code", "codex", "opencode"],
    case_task=task(["refactor"]),
    case_mandate=mandate(budget_remaining=5),
    expected=assign("claude-code"))
add("ext-02", "external_honesty", "a two-external registry keeps its order",
    rows=["codex", "opencode"], case_task=task(["refactor"]),
    case_mandate=mandate(budget_remaining=5),
    expected=assign("codex"))
add("ext-03", "external_honesty", "the ACP row serves alone",
    rows=["opencode"], case_task=task(["refactor"]),
    case_mandate=mandate(budget_remaining=5),
    expected=assign("opencode"))
add("ext-04", "external_honesty", "an external row serves the capability it claims",
    rows=["claude-code"], case_task=task(["test-fix"]),
    case_mandate=mandate(budget_remaining=5),
    expected=assign("claude-code"))
add("ext-05", "external_honesty", "an external row does not claim review",
    rows=["opencode"], case_task=task(["review"]),
    case_mandate=mandate(budget_remaining=5),
    expected=refuse("NO_CAPABLE_SUBAGENT"))

# -- 10. the package-trust gate: a bound row is dispatched only through an
#        answered trust check ----------------------------------------------

BOUND_ROWS = ["worker", "coding_specialist"]
BOUND_OVERRIDES = {"coding_specialist": {"source_package_digest": PKG_DIGEST}}
TRUSTED = {"known": True, "revoked": False, "manifest_binding_matches": True}

add("pkg-01", "package_trust", "an answered, bound, unrevoked check dispatches the row",
    rows=BOUND_ROWS, case_task=task(["refactor"], preferred_manifest_id="coding_specialist"),
    case_mandate=mandate(), row_overrides=BOUND_OVERRIDES,
    package_trust=TRUSTED, expected=assign("coding_specialist"))
add("pkg-02", "package_trust", "no boundary supplied is the fail-closed refusal",
    rows=BOUND_ROWS,
    case_task=task(["refactor"], preferred_manifest_id="coding_specialist"),
    case_mandate=mandate(), row_overrides=BOUND_OVERRIDES,
    expected=refuse("UNTRUSTED_PACKAGE"))
add("pkg-03", "package_trust", "a revoked package refuses new dispatches",
    rows=BOUND_ROWS,
    case_task=task(["refactor"], preferred_manifest_id="coding_specialist"),
    case_mandate=mandate(), row_overrides=BOUND_OVERRIDES,
    package_trust={"known": True, "revoked": True, "manifest_binding_matches": True},
    expected=refuse("PACKAGE_REVOKED"))
add("pkg-04", "package_trust", "an install record bound to another row mismatches",
    rows=BOUND_ROWS,
    case_task=task(["refactor"], preferred_manifest_id="coding_specialist"),
    case_mandate=mandate(), row_overrides=BOUND_OVERRIDES,
    package_trust={"known": True, "revoked": False, "manifest_binding_matches": False},
    expected=refuse("PACKAGE_DIGEST_MISMATCH"))
add("pkg-05", "package_trust", "an unbound row dispatches beside a bound one",
    rows=BOUND_ROWS, case_task=task(["research"]),
    case_mandate=mandate(), row_overrides=BOUND_OVERRIDES,
    package_trust=TRUSTED, expected=assign("worker"))


def main() -> None:
    assert len(cases) == 50, f"the corpus must carry 50 cases, has {len(cases)}"
    assert len({c["task_id"] for c in cases}) == 50
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps({"spec": "2026-12-19-interop-platform-completion-spec.md §10.4",
                    "adr": "ADR-0059", "cases": cases}, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {len(cases)} cases to {OUT}")


if __name__ == "__main__":
    main()
