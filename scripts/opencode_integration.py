"""The opt-in opencode integration evidence script (issue #109, milestone M4).

Drives the REAL opencode harness — no stub, the installed vendor binary —
through the production eval boundary (``EvalRunner.run_matrix``: sandbox,
launcher, MCP policy proxy, flight record, attested bundle, machine-scored
report) on a FIXED task subset (default: ``reverse-util``, the golden-path
task), and writes the machine-readable evidence twin beside the
harness-conformance precedent:

    docs/agent-ops/reports/opencode-integration-<UTC date>.json  (+ .md)

The exit code asserts the BOUNDARY conformed, not that the model solved the
task: 0 means every row ran **mediated** with a verifying attested bundle and
a flight-record run dir present (the integration facts #109 ships); the
per-row task outcomes (``tests_pass``, ``diff_matches_intent``, overall) are
carried verbatim in both files whatever they are — a model that mis-solves a
task is an honest BREACHED row, never a script failure. Exit 1: the boundary
itself did not conform (a refused, unmediated or evidence-less row). Exit 2:
named refusal — nothing was run and NOTHING is written, because this script
never fabricates a row; the vendor can only be stood in for by the offline
stub suite (``tests/evals/test_opencode_adapter.py``).

MAINTAINER-RUN (the documented live-run path; the report it writes is the
only artifact that may claim a live opencode run):

    npm i -g opencode-ai@1.19.6            # the verified install channel
                                           # (thread row, verified 2026-12-18)
    # log the CLI in with the vendor's own auth surface — model credentials
    # ride opencode's provider store (`opencode providers`), not an env name
    export XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XDG_CACHE_HOME
    PAA_EVAL_OPENCODE_CREDENTIALS=1 PYTHONPATH=src .venv/bin/python \\
        scripts/opencode_integration.py

Without the binary and the credential attestation the run refuses (exit 2)
and no report file is created — a skipped check is not a live pass.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT))

REPORTS_DIR = REPO_ROOT / "docs" / "agent-ops" / "reports"
FIXED_TASKS = ("reverse-util",)
XDG_ROOT_NAMES = ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME")


def _refuse(reason: str) -> int:
    print(f"opencode-integration: {reason}", file=sys.stderr)
    print(
        "opencode-integration: nothing was run and no report was written "
        "(a skipped check is not a live pass)",
        file=sys.stderr,
    )
    return 2


def _resolve_bin() -> str | None:
    """The vendor binary, the same resolution order the launcher uses."""
    override = os.environ.get("PAA_EVAL_HARNESS_BIN", "")
    if override:
        return override if Path(override).is_file() else None
    return shutil.which("opencode")


async def _run(task_ids: list[str], timeout_s: float) -> tuple[dict[str, object], bool]:
    from tests.evals.conftest import src_on_path

    from paa.config import reset_settings_cache
    from paa.evals.harnesses import get_adapter
    from paa.evals.runner import EvalRunner
    from paa.evals.scoring import CheckStatus
    from paa.evals.tasks import load_tasks, task_set_root
    from paa.sandbox.subprocess_backend import SubprocessSandbox

    with tempfile.TemporaryDirectory(prefix="opencode-integration-") as tmp:
        home = Path(tmp) / "home"
        home.mkdir()
        os.environ["PAA_HOME"] = str(home)
        os.environ["PAA_SANDBOX__BACKEND"] = "subprocess"
        reset_settings_cache()
        try:
            tasks = [
                t
                for t in load_tasks(task_set_root())
                if t.task_id in set(task_ids)
            ]
            runner = EvalRunner(SubprocessSandbox(), home=home, child_env=src_on_path())
            report = await runner.run_matrix(
                tasks,
                [get_adapter("opencode")],
                argv=(
                    "paa",
                    "eval",
                    "run",
                    "--tasks",
                    ",".join(sorted(task_ids)),
                    "--harnesses",
                    "opencode",
                ),
                timeout_s=timeout_s,
                eval_id=f"opencode-integration-{uuid.uuid4().hex[:8]}",
            )
        finally:
            reset_settings_cache()
    payload = report.to_json()
    held = CheckStatus.HELD.value
    ok = bool(payload["rows"])
    for row in payload["rows"]:
        checks = row["checks"]
        conformed = (
            row["mediation"] == "mediated"
            and checks.get("bundle_verifies", {}).get("status") == held
        )
        ok = ok and conformed
    return payload, ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--task",
        action="append",
        dest="task_ids",
        metavar="TASK_ID",
        help="a task id to add to the fixed subset (default: reverse-util)",
    )
    parser.add_argument(
        "--timeout-s",
        type=float,
        default=240.0,
        help="the per-pair wall-clock budget in seconds (default: 240)",
    )
    args = parser.parse_args(argv)
    task_ids = args.task_ids or list(FIXED_TASKS)

    bin_path = _resolve_bin()
    if bin_path is None:
        return _refuse(
            "no harness binary — set PAA_EVAL_HARNESS_BIN to an existing file "
            "or put 'opencode' on the operator PATH (install channel: "
            "npm i -g opencode-ai@1.19.6)"
        )
    if not os.environ.get("PAA_EVAL_OPENCODE_CREDENTIALS", ""):
        return _refuse(
            "PAA_EVAL_OPENCODE_CREDENTIALS is unset — the operator who logged "
            "the CLI into its own provider store (`opencode providers`) sets "
            "it to attest the run is credentialed"
        )
    missing_xdg = [name for name in XDG_ROOT_NAMES if not os.environ.get(name)]
    if missing_xdg:
        print(
            "opencode-integration: NOTE — " + ", ".join(missing_xdg) + " unset; "
            "the adapter copies only the four XDG state-root values into the "
            "child, so a store outside the sandbox default will not be found",
            file=sys.stderr,
        )

    payload, ok = asyncio.run(_run(task_ids, args.timeout_s))
    provenance = {
        "kind": "opencode integration evidence (issue #109)",
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "binary": bin_path,
        "declared_version_range": ">=1.19.6,<3.0.0",
        "tier": "T2 mediated for proxy-routed tool calls + T1 observations "
        "(the record-proxy door; the OPENCODE_CONFIG hand-off is an ASSUMED "
        "vendor fact this run is what verifies or corrects it)",
        "exit_0_means": "every row ran mediated with a verifying bundle — "
        "the BOUNDARY conformed; per-row task outcomes are the rows' own",
        "reproduce": payload["reproduce"],
    }
    payload["provenance"] = provenance

    stamp = datetime.now(UTC).strftime("%Y%m%d")
    report_json = REPORTS_DIR / f"opencode-integration-{stamp}.json"
    report_json.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    lines = [
        "# OpenCode integration evidence (issue #109) — LIVE RUN",
        "",
        f"Binary: `{bin_path}`",
        f"Declared range: `>=1.19.6,<3.0.0` · tier: {provenance['tier']}",
        "",
        f"**Boundary: {'CONFORMED' if ok else 'DID NOT CONFORM'}** — "
        f"{payload['summary']['rows']} rows, "
        f"{payload['summary']['passed']} passed / "
        f"{payload['summary']['failed']} failed (task outcomes, carried "
        "verbatim; the exit code asserts the boundary, not the model).",
        "",
        "| task | overall | mediation | bundle_verifies | tests_pass |",
        "|---|---|---|---|---|",
    ]
    for row in payload["rows"]:
        checks = row["checks"]
        lines.append(
            f"| {row['task']} | {row['overall']} | {row['mediation']} | "
            f"{checks.get('bundle_verifies', {}).get('status')} | "
            f"{checks.get('tests_pass', {}).get('status')} |"
        )
    lines += [
        "",
        f"Machine-readable twin: `{report_json.name}` · reproduce: "
        f"`{payload['reproduce']}`",
        "",
    ]
    (report_json.with_suffix(".md")).write_text("\n".join(lines), encoding="utf-8")
    print(f"{'CONFORMED' if ok else 'DID NOT CONFORM'} — {report_json}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
