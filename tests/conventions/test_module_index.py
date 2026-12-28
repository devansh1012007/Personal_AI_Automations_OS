"""The module index lock: every module page on disk is linked from the index.

The ``Module-specific deep dives`` list in ``docs/README.md`` is the tree's
front door into ``docs/modules/``: the documentation map presents it as the
complete list of module pages, and the index's own "How to trace a feature"
section sends a modifier of any component to "its module page". Other
documents link to individual module pages in context — but none of them
promises completeness, and none of them linked the two pages this lock was
filed over. Issue #377: ``modules/eval.md`` and ``modules/authoring.md``
landed on disk with substantive bodies, both referenced as owning
documentation elsewhere in the tree (``.opencode/skills/paa-pipeline-change/SKILL.md``
points at ``docs/modules/authoring.md``), while the index linked 18 of the
20 module pages. A page that exists without an index link is invisible from
the map: a reader looking for the eval harness or the pipeline scaffold
finds no way in, and nothing in the suite noticed.

This file is the lock for both directions, the same two the ADR index lock
(:mod:`tests.conventions.test_adr_index`) holds for ``docs/adr/``:

* **(a) every module page on disk is linked from the index** — a link
  whose destination is that page, anywhere in ``docs/README.md``. The
  natural home is the deep-dive list; the lock deliberately does not parse
  section boundaries, because the failure mode is invisibility, and a page
  linked from anywhere in the index is reachable. A page linked twice is
  redundancy, not invisibility, so *at least one* link is the rule — unlike
  the ADR lock, whose rows claim one decision per number;
* **(b) every ``modules/`` link in the index names a page that exists** —
  the deep-dive list is a promise of a page, and a link that names a file
  nobody wrote is a promise the reader cannot redeem. The markdown-link
  lock catches the same defect for every link in scope; this direction
  restates it for the module pages so the deep-dive map is held to the
  same two-sided standard as the ADR index.

It is a lock, not a report: it runs in the suite, so the next module page
that lands without an index link — or the next index link that names a page
nobody wrote — fails the build instead of waiting for the next reader to
trip over it. The self-test at the bottom builds a synthetic tree with both
failure modes in it and turns the lock red on each, so the lock cannot
quietly become a no-op.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple

import pytest

#: The repository root, derived from this file's own location; the suite
#: runs from wherever pytest was started.
REPO_ROOT = Path(__file__).resolve().parents[2]

#: The index document that owns the deep-dive map, and the directory whose
#: pages it owes the reader.
INDEX_DOCUMENT = REPO_ROOT / "docs" / "README.md"
MODULES_DIR = REPO_ROOT / "docs" / "modules"

#: An inline markdown link whose destination is a file under ``modules/``,
#: resolved relative to the index document — ``](modules/ledger.md)``. The
#: destination is what a reader follows, so the link text is not part of the
#: lock; ``#fragment`` tails are excluded by the character class, and the
#: bare ``(modules)`` directory link in "How to trace a feature" does not
#: carry the slash the pattern requires.
_MODULE_LINK = re.compile(r"\]\((?P<target>modules/[^)#\s]+)\)")


class Target(NamedTuple):
    """One index link into ``modules/``: the destination and its line."""

    target: str
    line: int


def _index_targets(text: str) -> list[Target]:
    """Every ``modules/`` link destination in the index document's text."""
    return [
        Target(match.group("target"), line)
        for line, content in enumerate(text.splitlines(), start=1)
        for match in _MODULE_LINK.finditer(content)
    ]


def _module_pages(modules_dir: Path = MODULES_DIR) -> list[str]:
    """Every deep-dive page on disk, sorted — the tree the index owes."""
    return sorted(path.name for path in modules_dir.glob("*.md"))


def _page_defect(name: str, targets: list[Target]) -> str | None:
    """The defect for one module page on disk, if any.

    A page needs at least one index link whose destination is that page:
    no link leaves it invisible from the map, the failure mode of issue
    #377. A second link is redundancy, not a defect — the failure mode is
    absence, and the ADR lock's one-row-per-number rule does not carry
    over to pages that make no claim of exclusivity.
    """
    if not any(target.target == f"modules/{name}" for target in targets):
        return "no link from the index (the failure mode of issue #377)"
    return None


def _link_defect(target: Target, modules_dir: Path = MODULES_DIR) -> str | None:
    """The defect for one index link, if any.

    A deep-dive link names a bare markdown file directly under
    ``docs/modules/``, and that file must be on disk — anything else is a
    promise the reader cannot redeem.
    """
    name = target.target.removeprefix("modules/")
    if "/" in name or not name.endswith(".md"):
        return "a deep-dive link is a bare page under modules/"
    if not (modules_dir / name).is_file():
        return f"links {target.target!r}, which does not exist in docs/modules/"
    return None


#: The live corpus, read once at collection so the parametrizations below
#: are the real tree, the same way the ADR index lock parameterizes the
#: rows it asserts over.
_INDEX_TEXT = INDEX_DOCUMENT.read_text(encoding="utf-8")
_TARGETS = _index_targets(_INDEX_TEXT)
_PAGES = _module_pages()


@pytest.mark.parametrize("name", _PAGES)
def test_every_module_page_is_linked_from_the_index(name: str) -> None:
    """Direction (a): a page under docs/modules/ is reachable from the index."""
    defect = _page_defect(name, _TARGETS)
    assert defect is None, f"docs/modules/{name}: {defect}"


@pytest.mark.parametrize("index", range(len(_TARGETS)), ids=[t.target for t in _TARGETS])
def test_every_index_link_names_a_module_page(index: int) -> None:
    """Direction (b): an index link's destination is a page on disk."""
    target = _TARGETS[index]
    defect = _link_defect(target)
    assert defect is None, f"{INDEX_DOCUMENT.name}:{target.line}: {defect}"


def test_the_lock_is_not_vacuous() -> None:
    """The lock reads a real index and a real tree.

    A lock that found nothing would pass. This pins the corpus shape the
    two directions depend on: a double-digit page count, an index whose
    destinations are exactly the pages on disk, and the two pages issue
    #377 found missing — ``eval.md`` and ``authoring.md`` — present on
    disk and linked, so they cannot quietly drop out of the index again.
    """
    assert len(_PAGES) > 15, f"the lock found only {len(_PAGES)} module pages"
    destinations = {target.target for target in _TARGETS}
    assert destinations == {f"modules/{name}" for name in _PAGES}, (
        "the index links a different set than the pages on disk"
    )
    for name in ("eval.md", "authoring.md"):
        assert name in _PAGES
        assert _page_defect(name, _TARGETS) is None


def test_the_lock_catches_both_failure_classes(tmp_path: Path) -> None:
    """A synthetic tree with both failure modes in it turns the lock red.

    Mirrors the other locks' self-tests: build the shape of a small modules
    directory and an index for it, then break it three ways — a page on
    disk with no index link (the ``eval.md`` of issue #377), a link that
    names a page that does not exist, and a link that escapes the bare-page
    shape — and prove the healthy pair is the only one not reported.
    """
    modules_dir = tmp_path / "docs" / "modules"
    modules_dir.mkdir(parents=True)
    (modules_dir / "ledger.md").write_text("# ledger\n", encoding="utf-8")
    (modules_dir / "eval.md").write_text("# eval\n", encoding="utf-8")
    targets = _index_targets(
        "Module-specific deep dives\n"
        "- [modules/ledger.md](modules/ledger.md)\n"
        "- [modules/missing.md](modules/missing.md)\n"
        "- [modules/sub/dir.md](modules/sub/dir.md)\n"
    )
    assert len(targets) == 3, targets
    # Direction (a): the unlinked page is reported, the linked one is not.
    pages = _module_pages(modules_dir)
    assert pages == ["eval.md", "ledger.md"]
    defects = {name: _page_defect(name, targets) for name in pages}
    assert defects["eval.md"] is not None
    assert "issue #377" in defects["eval.md"]
    assert defects["ledger.md"] is None
    # Direction (b): the dangling link and the non-bare link are reported.
    link_defects = {t.target: _link_defect(t, modules_dir) for t in targets}
    assert "does not exist" in link_defects["modules/missing.md"]
    assert "bare page" in link_defects["modules/sub/dir.md"]
    assert link_defects["modules/ledger.md"] is None
