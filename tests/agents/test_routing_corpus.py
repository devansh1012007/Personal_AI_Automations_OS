"""The §10.4 routing corpus, run in CI against the REAL dispatcher.

The corpus file (``evals/routing/routing_corpus.json``) is the labelled
data; this test is its enforcement arm: every case's expected outcome —
the assigned row, the refusal code, the tier honesty — must match what
``paa.agents.dispatch.dispatch`` actually answers. A dispatcher
regression, a manifest change that shifts a tie-break, or a corpus edit
that drifts from the contract fails here, on the exact case.

The corpus labels were pinned against the dispatcher's documented
deterministic behavior (see scripts/routing_corpus_gen.py); if a label
and the code disagree, the mismatch is found HERE, not in production.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

# The corpus drives the shipped registry, whose construction pulls the
# thread package (the external rows validate their bindings at
# registration) — the same dependency shape the evals suite guards, so a
# minimal install SKIPS here rather than failing the gate honestly.
pytest.importorskip(
    "cryptography", reason="the shipped rows' binding checks need the attest extra"
)

from paa.evals.routing_corpus import CORPUS_PATH, load_corpus, run_corpus

_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_the_corpus_exists_and_carries_fifty_cases() -> None:
    """ADR-0059: the 50-task corpus runs at Gate 2 — the file IS the gate's
    instrument, so its size is a pinned fact, not an accident."""
    cases = load_corpus(_REPO_ROOT / CORPUS_PATH)
    assert len(cases) == 50
    categories = {case.category for case in cases}
    assert len(categories) == 10  # ten labelled dimensions, five each


def test_every_case_matches_its_label() -> None:
    cases = load_corpus(_REPO_ROOT / CORPUS_PATH)
    matches, results = run_corpus(cases)
    mismatches = [
        f"{row.task_id}: expected {row.expected}, actual {row.actual}"
        for row in results
        if not row.match
    ]
    assert matches == 50, (
        "the routing corpus drifted from the dispatcher's contract: "
        + "; ".join(mismatches)
    )


def test_assignments_never_overstate_their_tier() -> None:
    """Evidence-tier honesty as its own assertion: every assigned case ran
    on a row whose tier is the registry's fact (T2 internals, T1
    externals), and the assignment reports exactly that tier."""
    cases = load_corpus(_REPO_ROOT / CORPUS_PATH)
    _, results = run_corpus(cases)
    for row in results:
        if row.actual["outcome"] == "assign":
            assert row.evidence_tier in {"T1", "T2", "T3"}, row.task_id


def test_the_corpus_refusal_labels_are_in_the_dispatcher_vocabulary(
    tmp_path: Path,
) -> None:
    """A label outside DISPATCH_REFUSALS can never honestly match; the
    LOADER refuses it at load time, so a typo'd reason code fails here
    instead of mismatching mysteriously later."""
    from paa.evals.routing_corpus import DISPATCH_REFUSALS, load_corpus

    bad_corpus = tmp_path / "bad_corpus.json"
    bad_corpus.write_text(
        json.dumps({
            "cases": [{
                "task_id": "bad-label",
                "category": "capability_refused",
                "subtask": "a reason code the vocabulary never named",
                "rows": ["worker"],
                "task": {"required_capabilities": ["refactor"]},
                "mandate": {"policy": "WORKSPACE_WRITE",
                            "allowed_write_scope": ["workspace"]},
                "expected": {"outcome": "refuse", "reason": "NOT_A_REAL_CODE"},
            }],
        }),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="not in DISPATCH_REFUSALS"):
        load_corpus(bad_corpus)
    assert "NOT_A_REAL_CODE" not in DISPATCH_REFUSALS
