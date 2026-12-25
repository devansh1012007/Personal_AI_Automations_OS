#!/usr/bin/env python3
"""Generate the remediation progress document, and check it is unedited.

Usage:
    python scripts/remediation_progress.py            print the generated document
    python scripts/remediation_progress.py --write    rewrite docs/Audit/remediation/progress.md
    python scripts/remediation_progress.py --check    exit non-zero if the doc disagrees

The document reports the state of the audit remediation campaign. Until
issue #93 it was hand-written and appended in dated sections, so its
header date, its snapshot table and the campaign tables disagreed with
each other and with the ledger (105 "fixed" on paper while the ledger
carried 660+ terminal FIXED rows). This script replaces the hand-written
snapshot with output generated from ``findings-ledger.csv`` — the same
discipline ``scripts/status.py`` holds for the README status block: the
counts are computed, not typed, and a committed document that disagrees
with its source fails CI rather than waiting for a reader to notice.

Source
    What: every row of ``docs/Audit/remediation/findings-ledger.csv``,
    the findings ledger (673 rows at the time of writing).
    Method (pinned): ``csv.DictReader`` over the file read as UTF-8 with
    ``newline=""``; the ``status`` column is classified against the
    vocabulary table below; the ``severity`` column orders the table.
    Every count in the generated document is a pure function of the CSV
    bytes: no clock, no environment, no filesystem state beyond the two
    named files, and every counter is emitted through ``sorted`` keys — so
    the same ledger produces byte-identical output here and in CI.

    The document deliberately carries NO generation date. A timestamp
    would make ``--check`` fail spuriously at every midnight rollover and
    would reintroduce exactly the defect being fixed: a hand-typed date
    that goes stale ("snapshot (2026-12-08)" over tables reconciled
    2026-12-17). The dated material lives in the History sections, where
    each date is a fact about its own day, not a claim about today.

    The deliberate-non-fix list is rendered inside a fenced code block
    because the ledger rows' titles are the ledger's own prose — they
    carry the ledger's own internal coordinates (``app.py:353-365``) and
    backticks, which are not this document's citations. Keeping the rows
    inside a fence renders them as the data they are, and keeps the
    documentation-reference lock (``tests/conventions/
    test_docs_references.py``, which skips fences) from reading the
    ledger's coordinates as this document's promises.

Status vocabulary
    The ``status`` column is classified by an explicit table, and a value
    outside it is an ERROR (exit 2), never a silent default:
    ``FIXED-PR5``, ``FIXED-P1``, ``FIXED-ON-TOUCH``, ``FIXED-PR234`` and
    ``REOPENED-FIXED`` count as **fixed**; ``WONTFIX-DOCUMENTED`` is a
    **deliberate** non-fix (the rationale travels in the row); ``REMAINING``
    (the ledger's own open-row value, 362 rows when the ledger was
    seeded) counts as **remaining** open. Anything else is refused: the
    vocabulary is closed so a new status value forces a deliberate
    classification in the same commit that introduces it — a wrong count
    in the document is worse than a red check.

Scope of generation
    The WHOLE document is generated: the marker, the current-status
    tables, the deliberate-non-fix list, and the History sections. The
    History sections are static template parts below — the hand-written
    campaign record as it stood when the file became generated output,
    preserved verbatim (each dated table is the count as of its own day,
    a record, not the current count). Because the whole file is
    generated, ``--write`` replaces it entirely and ``--check`` compares
    it entirely: a hand edit anywhere — the counts, the prose, the
    history — fails the check. To amend history, amend the template in
    this script, where the change is reviewable as code.

Check semantics
    ``--check`` compares the committed document, byte for byte after
    normalising CRLF to LF, against a fresh generation. Exit codes
    mirror ``scripts/status.py``: 0 = ok (printed, written, or matched);
    1 = ``--check`` found a mismatch; 2 = error (bad arguments, missing
    ledger, missing document, unclassifiable status, unreadable file).

    Only the standard library is used, so the check runs under every
    install shape — the ``status`` CI job runs it beside the README
    block check, and ``tests/conventions/test_remediation_progress.py``
    runs it inside the suite so the gate fails on drift too.
"""

from __future__ import annotations

import argparse
import csv
import difflib
import io
import sys
from pathlib import Path

#: The ledger (the single source of truth for every generated count).
LEDGER_PATH = Path("docs/Audit/remediation/findings-ledger.csv")

#: The generated document.
DOC_PATH = Path("docs/Audit/remediation/progress.md")

#: The marker that opens the generated document. It is the file's first
#: line, so a reader (and a reviewer of any diff) sees provenance before
#: any claim. Compare README.md's STATUS:BEGIN/END markers.
GENERATED_MARKER = (
    "<!-- GENERATED: docs/Audit/remediation/progress.md is generated from "
    "docs/Audit/remediation/findings-ledger.csv by scripts/remediation_progress.py; "
    "hand edits are not supported. -->"
)

#: The severity order of the generated table (the ledger's own vocabulary;
#: the plan document's order, highest first).
SEVERITY_ORDER: tuple[str, ...] = ("CRITICAL", "HIGH", "MEDIUM", "LOW")

#: The status vocabulary, closed on purpose (see the module docstring). A
#: status outside this table is an error, not a guess.
_STATUS_BUCKETS: dict[str, str] = {
    "FIXED-PR5": "fixed",
    "FIXED-P1": "fixed",
    "FIXED-ON-TOUCH": "fixed",
    "FIXED-PR234": "fixed",
    "REOPENED-FIXED": "fixed",
    "WONTFIX-DOCUMENTED": "deliberate",
    "REMAINING": "remaining",
}

#: The bucket order of the current-status table.
_BUCKET_ORDER: tuple[str, ...] = ("fixed", "deliberate", "remaining")

#: The column headings the buckets render under.
_BUCKET_HEADINGS: dict[str, str] = {
    "fixed": "Fixed",
    "deliberate": "Wontfix-documented",
    "remaining": "Remaining",
}

#: The columns the ledger must carry for a row to be classifiable.
_REQUIRED_COLUMNS: tuple[str, ...] = ("severity", "path", "line_after_pull", "title", "status")


class RemediationError(RuntimeError):
    """A user-facing failure of this script (exit code 2)."""


def repo_root() -> Path:
    """The repository root: the parent of this script's ``scripts/`` directory."""
    return Path(__file__).resolve().parents[1]


def read_ledger(ledger_path: Path) -> list[dict[str, str]]:
    """Read the findings ledger and return its rows in file order.

    :param ledger_path: the CSV path.
    :return: the rows as dictionaries, in the ledger's own order.
    :raises RemediationError: when the ledger is missing, undecodable,
        missing a required column, or empty. An empty ledger would make
        every count zero and the document would claim a campaign that
        does not exist — a wrong document, so it is refused loudly.
    """
    try:
        data = ledger_path.read_bytes()
    except OSError as exc:
        raise RemediationError(f"cannot read {ledger_path}: {exc}") from exc
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RemediationError(f"cannot decode {ledger_path} as UTF-8: {exc}") from exc
    reader = csv.DictReader(io.StringIO(text, newline=""))
    fieldnames = reader.fieldnames or []
    missing = [column for column in _REQUIRED_COLUMNS if column not in fieldnames]
    if missing:
        raise RemediationError(
            f"{ledger_path}: missing required column(s): {', '.join(missing)}"
        )
    rows = list(reader)
    if not rows:
        raise RemediationError(f"{ledger_path}: the ledger has no rows")
    for number, row in enumerate(rows, start=2):
        if not row.get("status"):
            raise RemediationError(f"{ledger_path}: row {number} has an empty status")
        if row.get("severity") not in SEVERITY_ORDER:
            raise RemediationError(
                f"{ledger_path}: row {number} has unknown severity "
                f"{row.get('severity')!r} (severities known: "
                f"{', '.join(SEVERITY_ORDER)})"
            )
    return rows


def classify(status: str) -> str:
    """Classify a ledger status into its bucket.

    :param status: the raw ``status`` column value.
    :return: ``"fixed"``, ``"deliberate"`` or ``"remaining"``.
    :raises RemediationError: when the status is not in the vocabulary —
        the classification of a new status value is a decision, and it
        must be made in the code, not defaulted silently.
    """
    bucket = _STATUS_BUCKETS.get(status)
    if bucket is None:
        raise RemediationError(
            f"unclassifiable ledger status {status!r}: classify it in "
            f"{Path(__file__).name} (statuses known: "
            f"{', '.join(sorted(_STATUS_BUCKETS))})"
        )
    return bucket


def tally(rows: list[dict[str, str]]) -> dict[str, dict[str, int]]:
    """Count rows by bucket, per severity and overall.

    :param rows: the ledger rows.
    :return: a mapping ``bucket -> {scope -> count}`` where the scopes are
        the severities in :data:`SEVERITY_ORDER` order plus ``"total"``.
        The mapping is built by iterating the rows in ledger order, so the
        result depends only on the ledger bytes.
    """
    tallies = {
        bucket: {scope: 0 for scope in (*SEVERITY_ORDER, "total")}
        for bucket in _BUCKET_ORDER
    }
    for row in rows:
        bucket = classify(row["status"])
        tallies[bucket][row["severity"]] += 1
        tallies[bucket]["total"] += 1
    return tallies


def deliberate_rows(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """The WONTFIX-DOCUMENTED rows, in ledger order.

    :param rows: the ledger rows.
    :return: the subset whose status classifies as deliberate.
    """
    return [row for row in rows if classify(row["status"]) == "deliberate"]


def _current_status_section(rows: list[dict[str, str]]) -> str:
    """Render the current-status section: the severity table, the closing
    sentence, the status-vocabulary table, and the deliberate-non-fix list."""
    tallies = tally(rows)
    counts = {status: 0 for status in _STATUS_BUCKETS}
    for row in rows:
        counts[row["status"]] += 1
    total = len(rows)
    fixed = tallies["fixed"]["total"]
    deliberate = tallies["deliberate"]["total"]
    remaining = tallies["remaining"]["total"]

    lines: list[str] = ["## Current status", ""]
    lines.append("| Severity | Total | Fixed | Wontfix-documented | Remaining |")
    lines.append("|---|---|---|---|---|")
    for severity in SEVERITY_ORDER:
        severity_total = sum(tallies[bucket][severity] for bucket in _BUCKET_ORDER)
        cells = [severity, str(severity_total)]
        for bucket in _BUCKET_ORDER:
            cells.append(str(tallies[bucket][severity]))
        lines.append("| " + " | ".join(cells) + " |")
    cells = ["**Total**", f"**{total}**"]
    for bucket in _BUCKET_ORDER:
        cells.append(f"**{tallies[bucket]['total']}**")
    lines.append("| " + " | ".join(cells) + " |")
    lines.append("")

    closing: list[str] = []
    if remaining == 0:
        closing.append(
            f"Every one of the {total} findings carries a terminal status: {fixed} "
            f"fixed, {deliberate} wontfix-documented, 0 remaining open."
        )
    else:
        closing.append(
            f"Of the {total} findings: {fixed} fixed, {deliberate} "
            f"wontfix-documented, {remaining} remaining open."
        )
    lines.extend(closing)
    lines.append("")

    lines.append("By status (the ledger's own vocabulary):")
    lines.append("")
    lines.append("| Status | Rows |")
    lines.append("|---|---|")
    for status, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        if count:
            lines.append(f"| {status} | {count} |")
    lines.append("")

    deliberate = deliberate_rows(rows)
    lines.append("## Deliberate non-fixes (WONTFIX-DOCUMENTED)")
    lines.append("")
    if deliberate:
        lines.append(
            f"The {len(deliberate)} deliberate non-fixes — each closed with its "
            "rationale in the ledger row — are (path, current line, the row's "
            "title):"
        )
        lines.append("")
        lines.append("```text")
        for row in deliberate:
            lines.append(f"{row['path']}:{row['line_after_pull']} — {row['title']}")
        lines.append("```")
    else:
        lines.append("The ledger currently carries no WONTFIX-DOCUMENTED rows.")
    lines.append("")
    return "\n".join(lines)


#: The History sections: the hand-written campaign record, preserved verbatim
#: from the file as it stood before generation (issue #93). Every date and
#: every table below is a fact about its own day — the counts here are the
#: historical snapshots, not the current count (which is generated above).
#: To amend this record, amend this template; the whole file is generated,
#: so a hand edit to the document itself fails ``--check``.
_HISTORY_TEMPLATE = """\
## History

The dated sections below are the hand-written campaign record, preserved
verbatim from the file as it stood before generation (issue #93). Each is
dated, and each table is the count as of its own date — a historical
record, not the current count. The current count is the generated one
above; it moves when the ledger moves.

Branch state: main @ bb0be34 (post-pull), fix branch `audit/automated-fixes` @ 1338fb9
(38 commits: 36 fix/test + 2 docs), PR #5 open. Re-validation of 44 pull-affected
findings: 0 fixed upstream, 0 new CRITICAL/HIGH.

### Snapshot 2026-12-08 (the header table of the hand-written file)

| Severity | Total | Fixed | Remaining |
|---|---|---|---|
| CRITICAL | 4 | 4 | 0 |
| HIGH | 69 | 69 | 0 |
| MEDIUM | 211 | 1 | 210 |
| LOW | 389 | 0 | 389 |
| **Total** | **673** | **74** | **599** |

### P1 completion (2026-12-08)

All 33 remaining HIGH findings are fixed (12 workstreams, WS-H1..WS-H12,
one branch each, merged as merge commits preserving per-finding history;
ledger rows annotated FIXED-P1 with the fix commit). The full suite on
merged main: 5773 passed, 245 skipped, 0 failed; coverage 86% (floor 84
in CI). Wave 3 additionally cleared the 11 known pre-existing failures
(evidence chain x4, docs conventions x4 + docssite x2, TUI x1) that
surfaced after the upstream evidence-runtime merge and the audit-docs
corpus. Strict CI now gates every push: lint/type/tests x3 install
shapes, coverage floor, pip-audit, packaging (build + twine), README
status lock, embed-image parity. Deployment (deploy.yml) publishes the
docssite to GitHub Pages on main, and on v* tags: dist + SBOM + GitHub
Release, and GHCR images with pinned-tag parity assertions.

### Track B rule-2 reconciliation (2026-12-17)

Campaign `docs/agent-ops/archive/20261217-trackb-boundary-mediums/` (W0-INV + ledger flip):
all 30 open boundary-module MEDIUMs (sandbox, policy, ledger, attest/verify, recorder —
`effects` had none) — plus the LOW sharing the dryrun site — verified fixed in the live
tree with row-by-row file:line evidence and covering tests (see the campaign's W0-INV
report; fix commits blame-cited per row). Rows flipped to `FIXED-ON-TOUCH` with
`line_after_pull` re-anchored to the handling code's current lines.

| Severity | Total | Fixed | Remaining |
|---|---|---|---|
| CRITICAL | 4 | 4 | 0 |
| HIGH | 69 | 69 | 0 |
| MEDIUM | 211 | 31 | 180 |
| LOW | 389 | 1 | 388 |
| **Total** | **673** | **105** | **568** |

**Boundary MEDIUMs remaining: zero** — the plan §9 rule-2 target, now measured against
live code instead of stale rows. The 180 open MEDIUMs sit outside the security boundary
modules; the 388 open LOWs stay for the P3 themed sweeps / judgement triage.

### P2 wave-1 reconciliation (2026-12-18)

Campaign `docs/agent-ops/archive/20261218-p2m-verify/` (wave 1: storage, tui, coder —
three isolated-worktree subagent verifications, row-by-row evidence in
`reports/W1-*.md`): all 51 open MEDIUM rows in those modules (storage 222-241,
tui 246-262, coder 116-129) verified fixed in the live tree by the earlier P2
wave series (WS-M1 `ff05510`, WS-M2 `036ac0a`, WS-M4 `ec66b76`); every covering
test run and passing; rows flipped to `FIXED-ON-TOUCH`. No production or test
file changed — the reconciliation is the deliverable.

| Severity | Total | Fixed | Remaining |
|---|---|---|---|
| CRITICAL | 4 | 4 | 0 |
| HIGH | 69 | 69 | 0 |
| MEDIUM | 211 | 82 | 129 |
| LOW | 389 | 1 | 388 |
| **Total** | **673** | **156** | **517** |

### P2 waves 2-4 reconciliation (2026-12-18) — MEDIUMs closed

The same campaign continued the sweep: wave 2 (cli 12, pipelines 11, skills 10),
wave 3 (models+memory 15, validation+marketplace 13, agents+improvement 12),
wave 4 (tests 14, chat/evals/thread/acp/api 16, small modules 26) — 129 rows.
All but two verified ALREADY-FIXED live (the WS-M5..M15 series and the recovery
re-applies had closed them; the ledger had not been flipped). The two real gaps:

- **row 88 (agents/reasoning.py):** `StrategicPlanner.plan` read a `_tokens` key
  no provider sets — planning calls were never charged against the context
  budget. Fixed test-first (`bb7d502`, PR audit/p2m-agents-improvement): the
  planner now charges the shared CharEstimator over prompt sent + plan received.
- **four missing covering-test pins** (rows 75, 77, 134's contract statement,
  202) landed on `audit/p2m-small`, plus row 111's door-level pin
  (`audit/p2m-cli`, merged PR #38) and row 149's newest-window pin.

Row 82 (WorkerContextBuilder available-but-unwired) was reopened by issue
#82 and closed `FIXED-ON-TOUCH` by the docs reconciliation (`5a351cc9` +
`b1367045`, branch `fix/82-worker-context-builder`): the module docstring and
the five docs that restated the enforcement claim now say the builder is
available-but-unwired — the worker receives no retrieved-context packet at
all — and a wiring-disclosure test pins the disclosure. The wiring itself
stays deferred to its owners (the `pipelines/builtin.py` execute stage).

| Severity | Total | Fixed | Remaining |
|---|---|---|---|
| CRITICAL | 4 | 4 | 0 |
| HIGH | 69 | 69 | 0 |
| MEDIUM | 211 | 211 | 0 |
| LOW | 389 | 1 | 388 |
| **Total** | **673** | **285** | **388** |

**MEDIUMs remaining: zero.** The open ledger is the 388 LOWs for the P3 themed
sweeps (doc drift, error-message quality, dead code, judgement triage).

### P3 LOW sweep (2026-12-18) — campaign complete

Twelve worktree batches (L01-L12, PRs #42/#43/#44) dispositioned all 388 open
LOW rows: 369 verified fixed live (≈84 covering-test pins added, test-only
commits), 6 REAL fixed in the sweep, 12 `WONTFIX-DOCUMENTED` with rationale
(row 288 carries the `--host-uds` narrowing recipe as backlog). Row-level
disposition: `docs/agent-ops/archive/20261218-p2m-verify/reports/W5-low.md`.

| Severity | Total | Fixed | Remaining |
|---|---|---|---|
| CRITICAL | 4 | 4 | 0 |
| HIGH | 69 | 69 | 0 |
| MEDIUM | 211 | 211 | 0 |
| LOW | 389 | 377 | 0 (12 wontfix-documented) |
| **Total** | **673** | **661** | **0 (12 wontfix-documented)** |

**Every one of the 673 audit findings now carries a terminal status. The
remediation campaign is complete** — the plan's remaining work is operator-gated
by its own rules (G1 real-model run, the P6 pilot, recruitment), not by findings.
"""


def generate_document(rows: list[dict[str, str]]) -> str:
    """Generate the whole document from the ledger rows.

    :param rows: the ledger rows, in ledger order.
    :return: the document text with ``\\n`` line endings and one trailing
        newline. Deterministic: the same rows yield the same bytes.
    """
    parts = [
        GENERATED_MARKER,
        "",
        "# Remediation progress",
        "",
        (
            "Generated from the findings ledger (`findings-ledger.csv`); "
            "hand edits are not supported. The counts below are computed from "
            "the ledger, not typed, and the document deliberately carries no "
            "generation date — the numbers move when the ledger moves. "
            "Regenerate with `python scripts/remediation_progress.py --write`; "
            "`--check` fails CI when the committed document drifts from the "
            "ledger."
        ),
        "",
        _current_status_section(rows),
        _HISTORY_TEMPLATE,
    ]
    return "\n".join(parts)


def read_doc(doc_path: Path) -> str:
    """Read the committed document, preserving its line endings.

    :param doc_path: the document path.
    :return: the file text.
    :raises RemediationError: when the file cannot be read or decoded.
    """
    try:
        data = doc_path.read_bytes()
    except OSError as exc:
        raise RemediationError(f"cannot read {doc_path}: {exc}") from exc
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RemediationError(f"cannot decode {doc_path} as UTF-8: {exc}") from exc


def _resolve(root: Path, path: Path | None, default: Path) -> Path:
    """Resolve a user-supplied path against the repo root, or the default."""
    if path is None:
        return root / default
    return path if path.is_absolute() else root / path


def check_doc(root: Path, ledger_path: Path, doc_path: Path) -> int:
    """Compare the committed document against a fresh generation.

    :param root: the repository root (unused for counting; the ledger is
        the only input).
    :param ledger_path: the findings ledger to generate from.
    :param doc_path: the document to compare.
    :return: 0 when the document matches, 1 when it differs.
    :raises RemediationError: when the ledger or document cannot be read
        (exit 2).
    """
    del root  # the ledger is the only input; kept for symmetry with status.py
    rows = read_ledger(ledger_path)
    expected = generate_document(rows)
    actual = read_doc(doc_path).replace("\r\n", "\n")
    if actual == expected:
        print(f"remediation: {doc_path} matches the generated document")
        return 0
    print(
        f"remediation: {doc_path} differs from the generated document",
        file=sys.stderr,
    )
    diff = difflib.unified_diff(
        expected.splitlines(keepends=True),
        actual.splitlines(keepends=True),
        fromfile="generated",
        tofile=str(doc_path),
    )
    sys.stdout.writelines(diff)
    print(
        "remediation: regenerate with `python scripts/remediation_progress.py --write`",
        file=sys.stderr,
    )
    return 1


def write_doc(doc_path: Path, rows: list[dict[str, str]]) -> int:
    """Rewrite the document with a fresh generation (``--write``).

    :param doc_path: the document to rewrite.
    :param rows: the ledger rows to generate from.
    :return: 0.
    :raises RemediationError: when writing fails (exit 2).
    """
    expected = generate_document(rows)
    try:
        tmp_path = doc_path.parent / (doc_path.name + ".tmp")
        tmp_path.write_bytes(expected.encode("utf-8"))
        tmp_path.replace(doc_path)
    except OSError as exc:
        raise RemediationError(f"cannot write {doc_path}: {exc}") from exc
    print(f"remediation: wrote generated document to {doc_path}")
    return 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse this script's arguments.

    :param argv: argument vector, or ``None`` for ``sys.argv[1:]``.
    :return: the parsed arguments.
    """
    parser = argparse.ArgumentParser(
        description="Generate the remediation progress document, or check it is unedited."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check",
        action="store_true",
        help="exit 1 if the committed document differs from a fresh generation",
    )
    mode.add_argument(
        "--write",
        action="store_true",
        help="rewrite the committed document with a fresh generation",
    )
    parser.add_argument(
        "--ledger",
        type=Path,
        default=None,
        help=f"findings ledger path (default: {LEDGER_PATH.as_posix()})",
    )
    parser.add_argument(
        "--doc",
        type=Path,
        default=None,
        help=f"progress document path (default: {DOC_PATH.as_posix()})",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Entry point.

    :param argv: argument vector, or ``None`` for ``sys.argv[1:]``.
    :return: the process exit code.
    """
    args = parse_args(argv)
    root = repo_root()
    ledger_path = _resolve(root, args.ledger, LEDGER_PATH)
    doc_path = _resolve(root, args.doc, DOC_PATH)
    try:
        rows = read_ledger(ledger_path)
        if args.check:
            return check_doc(root, ledger_path, doc_path)
        if args.write:
            return write_doc(doc_path, rows)
        sys.stdout.write(generate_document(rows))
        return 0
    except RemediationError as exc:
        print(f"remediation: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
