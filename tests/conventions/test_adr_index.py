"""The ADR index lock: every record on disk has a row, and every row names a record.

The index in ``docs/adr/README.md`` is the ADR system's front door: a reader
trusts it to be the complete list of decisions taken. That trust rots silently
in both directions, and the repository has now been bitten by one of them
(issue #263): six records -- 0057 through 0062 -- landed in ``docs/adr/`` with
substantive bodies, while the index jumped from 0056 straight to 0063. Nothing
noticed. A file that exists without a row is invisible from the index; a row
that links a file that does not exist is a promise the reader cannot redeem.
The first failure is not covered by the markdown-link lock (it checks
destinations, not orphans), and the second is covered only for the fifteen
sanctioned index-only rows it allowlists.

This file is the lock for both directions:

* **(a) every record on disk has a row** -- not just a number that matches,
  but a row that links exactly that file, so a mislinked or duplicated row is
  the same defect as a missing one;
* **(b) every row links a record that exists** -- the target is a bare name
  inside ``docs/adr/`` whose number agrees with the row's label, and it is a
  file on disk, with one sanctioned exception: the index-only rows
  (:data:`paa.docsgraph.INDEX_ONLY_ADR_FILES`, the same shared list the
  markdown-link lock allowlists), whose bodies are documented as still to be
  written. A sanctioned name that grows a body is reported too -- the row
  stops being index-only the moment the file exists.

It is a lock, not a report: it runs in the suite, so the next record that
lands without a row -- or the next row that links a missing file -- fails the
build instead of waiting for the next reader to trip over it. The self-test at
the bottom builds a synthetic tree with both failure modes in it and turns
the lock red on each, so the lock cannot quietly become a no-op.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import NamedTuple

import pytest

# The sanctioned index-only set is shared data from the citation graph
# (:mod:`paa.docsgraph`) -- the same list the markdown-link lock allowlists --
# so this lock and that one can never disagree about which missing bodies are
# sanctioned. The import is under the local name this lock was written against
# so the self-test can pin it to a controlled set for its duration.
from paa.docsgraph import ADR_INDEX_DOCUMENT as ADR_INDEX
from paa.docsgraph import INDEX_ONLY_ADR_FILES as SANCTIONED_INDEX_ONLY

#: The repository root, derived from this file's own location; the suite runs
#: from wherever pytest was started.
REPO_ROOT = Path(__file__).resolve().parents[2]
ADR_DIR = REPO_ROOT / "docs" / "adr"

#: An index row's leading cell: ``| [0057](0057-repository-policy-file.md) |``.
#: The pipe anchors the match to table rows, so the reservation note's
#: ``[0024](...)`` link and the class table cannot be mistaken for rows.
_ROW = re.compile(r"^\|\s*\[(?P<number>\d{4})\]\((?P<target>[^)\s]+)\)")


class Row(NamedTuple):
    """One index row: the ADR number, the link target, and the line it sits on."""

    number: str
    target: str
    line: int


def _index_rows(text: str) -> list[Row]:
    """Extract every ADR row from the index document's text."""
    rows: list[Row] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if (match := _ROW.match(line)) is not None:
            rows.append(Row(match.group("number"), match.group("target"), number))
    return rows


def _record_files(adr_dir: Path = ADR_DIR) -> list[str]:
    """Every numbered record on disk, sorted -- ``README.md`` is not one."""
    return sorted(path.name for path in adr_dir.glob("[0-9][0-9][0-9][0-9]-*.md"))


def _file_defect(name: str, rows: list[Row]) -> str | None:
    """The defect for one record on disk, if any.

    A record needs exactly one row whose number is the record's and whose
    link targets the record's own file: no row, two rows, or a row that links
    a different file all leave the reader unable to reach the record from
    the index.
    """
    number = name[:4]
    matching = [row for row in rows if row.number == number]
    if not matching:
        return f"no index row for ADR-{number} (the failure mode of issue #263)"
    if len(matching) > 1:
        return f"{len(matching)} index rows for ADR-{number}"
    if matching[0].target != name:
        return f"the row for ADR-{number} links {matching[0].target!r}, not {name!r}"
    return None


def _row_defect(row: Row, adr_dir: Path = ADR_DIR) -> str | None:
    """The defect for one index row, if any.

    A row must link a bare file in ``docs/adr/`` whose number agrees with the
    row's label, and that file must exist -- unless the name is a sanctioned
    index-only body, in which case the file must *not* exist yet, because the
    row's claim is precisely that the body is still to be written.
    """
    if "/" in row.target:
        return f"links {row.target!r} out of docs/adr/ -- a row links its own directory"
    if not row.target.startswith(f"{row.number}-"):
        return (
            f"links {row.target!r}: the row's number and the file's number disagree"
        )
    if row.target in SANCTIONED_INDEX_ONLY:
        if (adr_dir / row.target).exists():
            return (
                f"{row.target} is sanctioned index-only, but a body exists -- "
                "retire the sanction and re-describe the row"
            )
        return None
    if not (adr_dir / row.target).is_file():
        return (
            f"links {row.target!r}, which does not exist in docs/adr/ and is "
            "not a sanctioned index-only body"
        )
    return None


#: The live corpus, read once at collection so the parametrizations below are
#: the real tree, the same way the gitignore-hygiene lock parameterizes the
#: patterns it asserts over.
_INDEX_TEXT = (REPO_ROOT / ADR_INDEX).read_text(encoding="utf-8")
_ROWS = _index_rows(_INDEX_TEXT)
_FILES = _record_files()


@pytest.mark.parametrize("name", _FILES)
def test_every_record_on_disk_has_exactly_one_row(name: str) -> None:
    """Direction (a): a file under docs/adr/ is reachable from the index."""
    defect = _file_defect(name, _ROWS)
    assert defect is None, f"docs/adr/{name}: {defect}"


@pytest.mark.parametrize("index", range(len(_ROWS)), ids=[r.number for r in _ROWS])
def test_every_row_links_a_record_that_exists(index: int) -> None:
    """Direction (b): an index row's link is a file, or a sanctioned body."""
    row = _ROWS[index]
    defect = _row_defect(row)
    assert defect is None, f"{ADR_INDEX}:{row.line}: ADR-{row.number} {defect}"


def test_the_lock_is_not_vacuous() -> None:
    """The lock reads a real index and a real tree, in number order.

    A lock that found nothing would pass. This pins the corpus shape the two
    directions depend on: many rows, many files, one row per number, rows in
    ascending number order, the six records the stale index missed (issue
    #263) now present, and the newest record on disk -- so a change to the
    extraction or the tree cannot quietly turn the lock into a no-op.
    """
    assert len(_ROWS) > 50, f"the lock found only {len(_ROWS)} rows"
    assert len(_FILES) > 40, f"the lock found only {len(_FILES)} records"
    numbers = [row.number for row in _ROWS]
    assert numbers == sorted(numbers), "the index rows are out of number order"
    assert len(numbers) == len(set(numbers)), "an ADR number has two rows"
    for number in ("0057", "0058", "0059", "0060", "0061", "0062"):
        assert number in numbers, f"ADR-{number} lost its row again"
    assert "0064-compose-defaults-embeddings-image.md" in _FILES


def test_the_lock_catches_both_failure_classes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A synthetic tree with both failure modes in it turns the lock red.

    Mirrors the other locks' self-tests: build the shape of a small ADR
    directory and break it three ways -- a record on disk with no row (the
    0057 of issue #263), a row that links a file that does not exist and is
    not sanctioned, and a row whose label and file number disagree -- and
    prove the healthy pair and the sanctioned index-only row are the only
    ones not reported. The sanctioned set is pinned to a controlled name for
    the duration so the self-test cannot depend on the live corpus shrinking.
    """
    monkeypatch.setattr(
        sys.modules[__name__],
        "SANCTIONED_INDEX_ONLY",
        frozenset({"0016-friction-score-denominator.md"}),
    )
    adr_dir = tmp_path / "docs" / "adr"
    adr_dir.mkdir(parents=True)
    (adr_dir / "0008-idempotency-key-with-attempt.md").write_text(
        "# ADR-0008\n", encoding="utf-8"
    )
    (adr_dir / "0057-repository-policy-file.md").write_text(
        "# ADR-0057\n", encoding="utf-8"
    )
    rows = _index_rows(
        "| ADR | Title | Class |\n"
        "|---|---|---|\n"
        "| [0008](0008-idempotency-key-with-attempt.md) | t | Correctness |\n"
        "| [0016](0016-friction-score-denominator.md) | t | Correctness |\n"
        "| [0063](0063-signal-session-column.md) | t | Direction |\n"
        "| [0065](0064-compose-defaults-embeddings-image.md) | t | Direction |\n",
    )
    assert len(rows) == 4, rows
    # Direction (a): the unindexed record is reported, the indexed one is not.
    files = _record_files(adr_dir)
    assert files == [
        "0008-idempotency-key-with-attempt.md",
        "0057-repository-policy-file.md",
    ]
    unindexed = {name: _file_defect(name, rows) for name in files}
    assert unindexed["0057-repository-policy-file.md"] is not None
    assert "ADR-0057" in unindexed["0057-repository-policy-file.md"]
    assert unindexed["0008-idempotency-key-with-attempt.md"] is None
    # Direction (b): the dangling row and the misnumbered row are reported;
    # the sanctioned index-only row and the healthy row are not.
    defects = {row.number: _row_defect(row, adr_dir) for row in rows}
    assert "does not exist" in defects["0063"]
    assert "number disagree" in defects["0065"]
    assert defects["0016"] is None
    assert defects["0008"] is None
