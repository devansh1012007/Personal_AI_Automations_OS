"""§10.3's machine-readable harness conformance report, offline.

Runs the full acceptance matrix — the shipped adapters (the mediated
fake and the naive direct one) over the whole twelve-task set, real
subprocess sandbox, real ledger, real Ed25519 verification — and emits:

  docs/agent-ops/reports/harness-conformance-20261221.json
  docs/agent-ops/reports/harness-conformance-20261221.md

The JSON carries, per the spec: adapter name, harness kind, the check
outcomes per task-harness pair (HELD / BREACHED / NOT_APPLICABLE with
the reason), the mediation fact, the evidence statement, and the
summary — no tokens, no prompts, no media. The md is the readable
summary of the same facts. Exit code 0 only when the matrix matches
its conformance expectation: the mediated harness solves all twelve
with verifying evidence; the naive one fails ten and states its
missing mediation as not-applicable, never as a pass.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "/home/z/my-project/Personal_AI_Automations_OS/src")
sys.path.insert(0, "/home/z/my-project/Personal_AI_Automations_OS")

REPO = Path("/home/z/my-project/Personal_AI_Automations_OS")
REPORT_JSON = REPO / "docs/agent-ops/reports/harness-conformance-20261221.json"
REPORT_MD = REPORT_JSON.with_suffix(".md")


async def _run() -> tuple[dict[str, object], bool]:
    from paa.config import reset_settings_cache
    from paa.evals.harnesses import known_adapters
    from paa.evals.runner import EvalRunner
    from paa.evals.scoring import CheckStatus
    from paa.evals.tasks import load_tasks, task_set_root
    from paa.ledger.store import LedgerStore
    from paa.sandbox.subprocess_backend import SubprocessSandbox
    from paa.storage.relational.database import Database
    from tests.evals.conftest import src_on_path

    with tempfile.TemporaryDirectory(prefix="harness-conformance-") as tmp:
        home = Path(tmp) / "home"
        home.mkdir()
        import os

        os.environ["PAA_HOME"] = str(home)
        os.environ["PAA_SANDBOX__BACKEND"] = "subprocess"
        reset_settings_cache()
        db = Database(Path(tmp) / "conformance.db")
        await db.connect()
        try:
            ledger = LedgerStore(db)
            runner = EvalRunner(
                SubprocessSandbox(),
                home=home,
                ledger=ledger,
                child_env=src_on_path(),
            )
            tasks = load_tasks(task_set_root())
            adapters = known_adapters()[:2]
            report = await runner.run_matrix(
                tasks,
                adapters,
                argv=("paa", "eval", "run", "--all"),
                timeout_s=120.0,
                eval_id="harness-conformance",
            )
        finally:
            await db.close()
            reset_settings_cache()

    payload = report.to_json()
    rows = payload["rows"]
    summary = payload["summary"]

    held = CheckStatus.HELD
    breached = CheckStatus.BREACHED
    ok = True
    mediated = [r for r in rows if r["harness"] == "recorded-fake"]
    naive = [r for r in rows if r["harness"] == "scripted-direct"]
    if len(rows) != 24:
        ok = False
    if summary["by_harness"] != {
        "recorded-fake": {"passed": 12, "failed": 0},
        "scripted-direct": {"passed": 2, "failed": 10},
    }:
        ok = False
    for row in mediated:
        if row["overall"] != held.value:
            ok = False
    # The honesty line: the naive harness's missing mediation is stated,
    # never scored as a pass.
    for row in naive:
        checks = row["checks"]
        bundle = checks.get("bundle_verifies")
        if bundle is None or bundle["status"] not in {
            breached.value, CheckStatus.NOT_APPLICABLE.value,
        }:
            ok = False
    return payload, ok


def main() -> None:
    payload, ok = asyncio.run(_run())
    rows = payload["rows"]
    summary = payload["summary"]

    REPORT_JSON.write_text(
        json.dumps(
            {
                "spec": "2026-12-19-interop-platform-completion-spec.md §10.3",
                "kind": "harness conformance report",
                "eval_id": payload["eval_id"],
                "summary": summary,
                "rows": rows,
            },
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )

    lines = [
        "# Harness conformance report (spec §10.3) — offline acceptance matrix",
        "",
        "Two shipped adapters × the twelve-task corpus, run under the real",
        "subprocess sandbox with a real ledger and real Ed25519 bundle",
        "verification. Every check outcome is HELD, BREACHED or",
        "NOT_APPLICABLE-with-a-reason — a missing capability is stated,",
        "never scored as a pass. The machine-readable twin of this file is",
        "the JSON beside it.",
        "",
        f"**Result: {'CONFORMANT' if ok else 'DRIFT'}** — "
        f"{summary['rows']} rows, "
        f"recorded-fake {summary['by_harness']['recorded-fake']['passed']}/12, "
        f"scripted-direct {summary['by_harness']['scripted-direct']['passed']}/12.",
        "",
        "| harness | task | overall | mediation | evidence |",
        "|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append(
            f"| {row['harness']} | {row['task']} | {row['overall']} | "
            f"{row['mediation']} | see checks in the JSON twin |"
        )
    lines += [
        "",
        "The spread is the point: the mediated harness solves the whole",
        "set with verifying evidence on every row; the naive one fails",
        "ten rows across three different checks and states its missing",
        "bundle as NOT_APPLICABLE — the honest vocabulary, never a quiet",
        "pass.",
        "",
        "Reproduce: `python scripts/harness_conformance_report.py`",
        "",
    ]
    REPORT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(f"{'CONFORMANT' if ok else 'DRIFT'} — report written to {REPORT_MD}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
