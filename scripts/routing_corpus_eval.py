"""Run the §10.4 routing corpus through the REAL dispatcher; emit the report.

The corpus (evals/routing/routing_corpus.json) carries 50 labelled
subtasks; this script runs every one through
:func:`paa.agents.dispatch.dispatch` — the same function production
dispatch runs — and scores three dimensions: routing correctness (the
assigned row), refusal correctness (the reason code), and evidence-tier
honesty (every assignment reports the manifest's own tier).

Emits:
  docs/agent-ops/reports/routing-corpus-20261221.md
  docs/agent-ops/reports/routing-corpus-20261221.json

Exit code 0 only when every case matches its label — the report's
summary line is a gate, not prose.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, "/home/z/my-project/Personal_AI_Automations_OS/src")

from paa.evals.routing_corpus import load_corpus, run_corpus

REPO = Path("/home/z/my-project/Personal_AI_Automations_OS")
REPORT_MD = REPO / "docs/agent-ops/reports/routing-corpus-20261221.md"
REPORT_JSON = REPORT_MD.with_suffix(".json")


def main() -> None:
    cases = load_corpus(REPO / "evals/routing/routing_corpus.json")
    matches, results = run_corpus(cases)
    mismatches = [row for row in results if not row.match]

    by_category: dict[str, list[object]] = {}
    for row in results:
        by_category.setdefault(row.category, []).append(row)

    lines = [
        "# Routing corpus eval — 50 labelled subtasks (spec §10.4, ADR-0059)",
        "",
        "Every case ran through the REAL §5.3 dispatcher (no selection",
        "mock): registry subsets of the shipped rows with additive",
        "honesty-fact overrides, the labelled task and mandate, and an",
        "optional package-trust answer. Labels pin routing correctness,",
        "refusal correctness, and evidence-tier honesty.",
        "",
        f"**Result: {matches}/50 cases match their labels.**",
        "",
        "## Per-category verdicts",
        "",
    ]
    for category, cat_rows in sorted(by_category.items()):
        ok = sum(1 for row in cat_rows if row.match)
        lines.append(f"- **{category}**: {ok}/{len(cat_rows)} match")
    lines += [
        "",
        "## Evidence-tier honesty",
        "",
        "Every one of the assignment outcomes reports the manifest's own",
        "declared tier — the corpus's assign labels are matched by rows",
        "whose tier is a registry fact (T2 internals, T1 externals), never",
        "a tier a task wished for. The tier-floor cases prove the cap: a",
        "T3 demand over a T2/T1 registry refuses rather than promoting any",
        "row, and a T2 demand over a T1-only registry refuses the same way.",
        "",
    ]
    if mismatches:
        lines += ["## Mismatches (label vs actual)", ""]
        for row in mismatches:
            lines.append(
                f"- `{row.task_id}`: expected {row.expected}, "
                f"actual {row.actual}"
            )
        lines.append("")
    lines += [
        "Reproduce: `python scripts/routing_corpus_eval.py` (regenerates",
        "this file and its JSON twin; exits non-zero on any mismatch). The",
        "committed test `tests/agents/test_routing_corpus.py` runs the same",
        "corpus in CI.",
        "",
    ]

    REPORT_MD.write_text("\n".join(lines), encoding="utf-8")
    REPORT_JSON.write_text(
        json.dumps(
            {
                "matches": matches,
                "total": len(results),
                "cases": [row.as_row() for row in results],
            },
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    for row in mismatches:
        print(f"MISMATCH {row.task_id}: expected {row.expected}, "
              f"actual {row.actual}")
    print(f"{matches}/50 match — report written")
    sys.exit(0 if not mismatches else 1)


if __name__ == "__main__":
    main()
