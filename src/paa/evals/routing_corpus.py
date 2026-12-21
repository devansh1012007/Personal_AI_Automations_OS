"""The §10.4 routing corpus: 50 labelled subtasks scored against the REAL
§5.3 dispatcher (``paa.agents.dispatch.dispatch``).

ADR-0059's line — a manifest may list a capability, but routing to it is
trusted only after the routing eval — needs a corpus with three honest
dimensions per case: routing correctness (the row the dispatcher picked
is the row the label says a correct selection picks), refusal correctness
(the reason code is the one the contract names for that shape), and
evidence-tier honesty (every assignment carries the manifest's own tier,
never a wished-for one).

The corpus is DATA (``evals/routing/routing_corpus.json``): each case
names a registry subset (shipped rows by id, with optional additive
overrides), the task, the mandate, an optional package-trust boundary
answer, and the expected outcome. The runner builds the registry, runs
the one function production runs, and compares. Nothing here is a mock
of dispatch — selection, refusal codes, tier caps are all the real
contract, so a dispatcher regression shows up as corpus mismatches.

Label discipline: expected values were pinned against the dispatcher's
actual deterministic behavior (run, observe, pin), so the corpus
documents the contract as it IS; where a label disagrees with the code,
the mismatch is a corpus bug to fix, not a dispatch bug to paper over.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, cast

from paa.agents.dispatch import (
    DISPATCH_REFUSALS,
    SubagentAssignment,
    dispatch,
)
from paa.agents.manifest import SubagentManifest, SubagentRegistry
from paa.core.types import PolicyProfile

#: The corpus file, relative to the repository root.
CORPUS_PATH = Path("evals/routing/routing_corpus.json")

_OVERRIDEABLE_FIELDS = frozenset({
    "source_package_digest",
    "source_package_version",
    "evidence_tier",
    "mediation_mode",
})


@dataclass(frozen=True)
class RoutingCase:
    """One labelled subtask, exactly as the corpus file carries it."""

    task_id: str
    category: str
    subtask: str
    rows: tuple[str, ...]
    row_overrides: dict[str, dict[str, str]]
    task: dict[str, Any]
    mandate: dict[str, Any]
    package_trust: dict[str, bool] | None
    expected: dict[str, Any]


@dataclass(frozen=True)
class CaseResult:
    """One case's actual outcome beside its expectation."""

    task_id: str
    category: str
    expected: dict[str, Any]
    actual: dict[str, Any]
    evidence_tier: str | None
    match: bool

    def as_row(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "category": self.category,
            "expected": self.expected,
            "actual": self.actual,
            "evidence_tier": self.evidence_tier,
            "match": self.match,
        }


def load_corpus(path: Path | None = None) -> list[RoutingCase]:
    """Load and structurally validate the corpus file.

    Structural, not behavioral: every case must name a task id, at least
    one registry row, an expected outcome in the closed shapes (assign /
    refuse), and a refusal label that is IN the dispatcher's vocabulary —
    a typo'd reason code must fail the load, not silently mismatch later.
    """
    corpus_path = path or _repo_root() / CORPUS_PATH
    raw = json.loads(corpus_path.read_text(encoding="utf-8"))
    cases: list[RoutingCase] = []
    for entry in raw["cases"]:
        expected = entry["expected"]
        if (
            expected["outcome"] == "refuse"
            and expected["reason"] not in DISPATCH_REFUSALS
        ):
            raise ValueError(
                f"{entry['task_id']}: reason {expected['reason']!r} is "
                "not in DISPATCH_REFUSALS — a label outside the "
                "vocabulary can never honestly match"
            )
        cases.append(
            RoutingCase(
                task_id=entry["task_id"],
                category=entry["category"],
                subtask=entry["subtask"],
                rows=tuple(entry["rows"]),
                row_overrides=entry.get("row_overrides") or {},
                task=entry["task"],
                mandate=entry["mandate"],
                package_trust=entry.get("package_trust"),
                expected=expected,
            )
        )
    if len({case.task_id for case in cases}) != len(cases):
        raise ValueError("the corpus carries duplicate task ids")
    return cases


def run_case(case: RoutingCase) -> CaseResult:
    """Run one case through the REAL dispatcher and score it."""
    registry = _registry_for(case)
    decision = dispatch(
        _task_for(case),
        registry,
        _mandate_for(case),
        package_trust=_boundary_for(case),
    )
    if isinstance(decision, SubagentAssignment):
        actual = {"outcome": "assign", "manifest_id": decision.manifest_id}
        evidence_tier: str | None = decision.evidence_tier
    else:
        actual = {"outcome": "refuse", "reason": decision.reason}
        evidence_tier = None
    return CaseResult(
        task_id=case.task_id,
        category=case.category,
        expected=case.expected,
        actual=actual,
        evidence_tier=evidence_tier,
        match=actual == case.expected,
    )


def run_corpus(cases: list[RoutingCase]) -> tuple[int, list[CaseResult]]:
    """Run every case; returns (match count, per-case results)."""
    results = [run_case(case) for case in cases]
    matches = sum(1 for result in results if result.match)
    return matches, results


def _registry_for(case: RoutingCase) -> SubagentRegistry:
    shipped = {row.id: row for row in _shipped_rows()}
    unknown = [row_id for row_id in case.rows if row_id not in shipped]
    if unknown:
        raise ValueError(
            f"{case.task_id}: rows {unknown} are not shipped manifest ids"
        )
    rows: list[SubagentManifest] = []
    for row_id in case.rows:
        row = shipped[row_id]
        overrides = case.row_overrides.get(row_id) or {}
        bad = set(overrides) - _OVERRIDEABLE_FIELDS
        if bad:
            raise ValueError(
                f"{case.task_id}: row override keys {sorted(bad)} are not "
                f"overrideable on {row_id} — the corpus mutates honesty "
                "facts, not authority facts"
            )
        if overrides:
            # The keys are whitelist-checked against _OVERRIDEABLE_FIELDS
            # above (str-typed honesty facts), so the spread is safe; the
            # cast pins that for mypy, which cannot see the whitelist.
            row = replace(row, **cast(dict[str, Any], overrides))
        rows.append(row)
    return SubagentRegistry(rows=rows)


def _task_for(case: RoutingCase) -> Any:
    from paa.agents.dispatch import DispatchTask

    spec = case.task
    return DispatchTask(
        task_id=case.task_id,
        required_capabilities=frozenset(spec["required_capabilities"]),
        steps_needed=spec.get("steps_needed", 1),
        preferred_manifest_id=spec.get("preferred_manifest_id"),
        pinned_version=spec.get("pinned_version"),
        required_evidence_tier=spec.get("required_evidence_tier"),
        required_mediation_mode=spec.get("required_mediation_mode"),
        delegation_depth=spec.get("delegation_depth", 0),
        delegated_children_so_far=spec.get("delegated_children_so_far", 0),
    )


def _mandate_for(case: RoutingCase) -> Any:
    from paa.agents.dispatch import DispatchMandate

    spec = case.mandate
    return DispatchMandate(
        policy=PolicyProfile[spec["policy"]],
        allowed_write_scope=frozenset(spec["allowed_write_scope"]),
        budget_remaining=spec.get("budget_remaining"),
        delegated_write_domains=frozenset(
            spec.get("delegated_write_domains", [])
        ),
        delegated_write_domains_expressed=bool(
            spec.get("delegated_write_domains_expressed", False)
        ),
        delegated_capabilities=frozenset(
            spec.get("delegated_capabilities", [])
        ),
        max_delegated_children=spec.get("max_delegated_children"),
        max_delegation_depth=spec.get("max_delegation_depth"),
        spawn_children=bool(spec.get("spawn_children", False)),
        expires_at=_expires_at(spec),
    )


def _expires_at(spec: dict[str, Any]) -> Any:
    from datetime import UTC, datetime, timedelta

    expires_in_s = spec.get("expires_in_s")
    if expires_in_s is None:
        return None
    return datetime.now(tz=UTC) + timedelta(seconds=expires_in_s)


def _boundary_for(case: RoutingCase) -> Any:
    if case.package_trust is None:
        return None
    from paa.agents.dispatch import PackageTrustVerdict

    verdict = PackageTrustVerdict(
        known=case.package_trust["known"],
        revoked=case.package_trust.get("revoked", False),
        manifest_binding_matches=bool(
            case.package_trust.get("manifest_binding_matches", False)
        ),
    )

    class _FixedBoundary:
        def package_trust(
            self, package_digest: str, manifest_id: str, manifest_version: str
        ) -> Any:
            return verdict

    return _FixedBoundary()


def _shipped_rows() -> tuple[SubagentManifest, ...]:
    from paa.agents.manifest import shipped_registry

    return shipped_registry().list()


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]
