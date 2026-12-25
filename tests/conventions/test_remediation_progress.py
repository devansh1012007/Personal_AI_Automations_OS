"""The remediation-progress lock: the committed doc is the ledger, computed.

Issue #93. ``docs/Audit/remediation/progress.md`` was hand-written and
appended in dated sections, so its header date (2026-12-08), its snapshot
table (105 fixed, 568 remaining — "last reconciled 2026-12-17") and the
campaign tables disagreed with each other and with the ledger, which even
then carried 660+ terminal FIXED rows. A stale count reads exactly like a
current one — the failure is silent until a reader trusts it.

The lock is the same discipline the README status block holds
(``scripts/status.py``, its ``--check`` and the CI ``status`` job): the
document is **generated** from its source by
``scripts/remediation_progress.py``, and a committed document that
disagrees with a fresh generation is a red build, not a stale doc. The
generator is deliberately deterministic — no clock, no environment, no
filesystem state beyond the ledger — so the same ledger bytes must give
the same document bytes here, in the CI ``status`` job step, and anywhere
else the check runs.

This module runs the generator's ``--check`` against the committed
document inside the suite (the gate catches drift even before the
dedicated CI job does), and proves the failure directions on synthetic
trees so the lock cannot rot into a vacuous pass: a tampered count fails
with a diff, an absent document is an operational error, and a ledger
status outside the generator's closed vocabulary is refused loudly
rather than silently mis-bucketed.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "remediation_progress.py"
LEDGER = REPO_ROOT / "docs" / "Audit" / "remediation" / "findings-ledger.csv"
DOC = REPO_ROOT / "docs" / "Audit" / "remediation" / "progress.md"

#: The synthetic ledger's header, matching the real ledger's columns.
_HEADER = (
    "severity,path,line,line_after_pull,title,agents,cluster_count,status,fix_commits\n"
)

#: A small ledger with one row per bucket: the fixed, the deliberate
#: non-fix, and the still-open (``REMAINING`` — the ledger's own open-row
#: value, 362 rows when the ledger was seeded).
_LEDGER_ROWS = (
    "HIGH,src/one.py,10,10,one high fixed,a1,1,FIXED-PR5,abc1234\n"
    "MEDIUM,src/two.py,20,22,one medium wontfix,a2,1,WONTFIX-DOCUMENTED,\n"
    "LOW,src/three.py,30,30,one low remaining,a3,1,REMAINING,\n"
)


@pytest.fixture(scope="module")
def generator() -> Any:
    """The generator script, loaded as a module (import-standalone, stdlib only)."""
    spec = importlib.util.spec_from_file_location("remediation_progress_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_ledger(tmp_path: Path, rows: str) -> Path:
    ledger = tmp_path / "findings-ledger.csv"
    ledger.write_text(_HEADER + rows, encoding="utf-8")
    return ledger


def test_the_committed_document_matches_the_ledger(generator: Any) -> None:
    """``--check`` on the real checkout exits 0: the doc is the ledger, computed.

    This is the lock itself. Any hand edit to the document, or any ledger
    row flipped without regenerating, turns this (and the CI step that
    runs the same command) red.
    """
    assert generator.main(["--check"]) == 0


def test_the_document_is_generated_output(generator: Any) -> None:
    """The doc's first line is the provenance marker, not prose.

    The marker is the contract a reader sees before any claim: this file
    is generated from the ledger and hand edits are not supported. A doc
    whose marker is gone (or reordered) fails ``--check`` byte-for-byte
    anyway; pinning it here names the failure for the next reader.
    """
    text = DOC.read_text(encoding="utf-8")
    assert text.splitlines()[0] == generator.GENERATED_MARKER


def test_the_generator_is_deterministic(generator: Any) -> None:
    """Two generations from the same ledger bytes are byte-identical.

    Determinism is what makes ``--check`` mean anything: if the output
    moved between runs on the same input, the check would flap instead of
    measuring drift. The generator pins no clock and reads nothing but
    the ledger, so this must hold for the real 673-row ledger.
    """
    first = generator.generate_document(generator.read_ledger(LEDGER))
    second = generator.generate_document(generator.read_ledger(LEDGER))
    assert first == second
    # The committed document is exactly that generation.
    assert DOC.read_text(encoding="utf-8") == first


def test_every_row_lands_in_exactly_one_bucket(generator: Any) -> None:
    """The severity table's buckets sum to the ledger's real row count.

    The invariant the generated counts must never violate: each severity
    row is fixed + deliberate + remaining, and the total is the number of
    ledger rows. It holds for any ledger, so it pins the arithmetic, not
    today's numbers (which ``--check`` already pins).
    """
    rows = generator.read_ledger(LEDGER)
    tallies = generator.tally(rows)
    for severity in generator.SEVERITY_ORDER:
        row_total = sum(tallies[bucket][severity] for bucket in generator._BUCKET_ORDER)
        assert row_total == sum(1 for row in rows if row["severity"] == severity), severity
    for bucket in generator._BUCKET_ORDER:
        assert tallies[bucket]["total"] == sum(
            1 for row in rows if generator.classify(row["status"]) == bucket
        )


def test_a_tampered_document_fails_the_check(
    generator: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A hand-edited count is a red check with a diff, not a silent stale doc.

    The exact failure mode of issue #93, reproduced under control: the
    committed document says one number, the ledger computes another, and
    ``--check`` exits 1 printing a unified diff that names the document.
    """
    ledger = _write_ledger(tmp_path, _LEDGER_ROWS)
    doc = tmp_path / "progress.md"
    doc.write_text(generator.generate_document(generator.read_ledger(ledger)), encoding="utf-8")
    tampered = doc.read_text(encoding="utf-8").replace(
        "| MEDIUM | 1 | 0 | 1 | 0 |", "| MEDIUM | 1 | 1 | 0 | 0 |"
    )
    assert tampered != doc.read_text(encoding="utf-8"), "the tamper must take hold"
    doc.write_text(tampered, encoding="utf-8")
    exit_code = generator.main(["--check", "--ledger", str(ledger), "--doc", str(doc)])
    assert exit_code == 1
    out = capsys.readouterr()
    assert "differs from the generated document" in out.err
    assert "--- generated" in out.out and f"+++ {doc}" in out.out
    assert "regenerate" in out.err


def test_an_absent_document_is_an_error_not_a_pass(generator: Any, tmp_path: Path) -> None:
    """A missing document exits 2 — the check never mistakes absence for agreement."""
    ledger = _write_ledger(tmp_path, _LEDGER_ROWS)
    exit_code = generator.main(
        ["--check", "--ledger", str(ledger), "--doc", str(tmp_path / "absent.md")]
    )
    assert exit_code == 2


def test_an_unclassifiable_status_is_refused_loudly(
    generator: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A status outside the closed vocabulary is an error, not a guessed bucket.

    A new status value is a decision: which column of the table it feeds
    must be made in the generator's vocabulary table, in the commit that
    introduces the value — never defaulted silently into "fixed".
    """
    ledger = _write_ledger(
        tmp_path, "HIGH,src/four.py,40,40,mystery,a4,1,FIXED-SOMEHOW-NOW,\n"
    )
    exit_code = generator.main(
        ["--check", "--ledger", str(ledger), "--doc", str(tmp_path / "progress.md")]
    )
    assert exit_code == 2
    assert "unclassifiable ledger status" in capsys.readouterr().err


def test_a_ledger_with_remaining_rows_reports_them_as_remaining(
    generator: Any, tmp_path: Path
) -> None:
    """``REMAINING`` rows are counted as remaining open, not erased.

    The vocabulary supports the ledger's own open-row value, so the
    document stays truthful the day a row is reopened: the remaining
    column moves, the closing sentence names it, and nothing silently
    counts an open row as fixed.
    """
    ledger = _write_ledger(tmp_path, _LEDGER_ROWS)
    document = generator.generate_document(generator.read_ledger(ledger))
    assert "| LOW | 1 | 0 | 0 | 1 |" in document
    assert "Of the 3 findings: 1 fixed, 1 wontfix-documented, 1 remaining open." in document
    assert "| REMAINING | 1 |" in document
    assert "| FIXED-PR5 | 1 |" in document
    assert "| WONTFIX-DOCUMENTED | 1 |" in document
