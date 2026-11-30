"""The render gate as a door — run_gates is the one truth both callers use.

The suite's render/crosslink tests assert the same four properties against
the real tree in their own words; these tests hold the DOOR to the gate:
the one implementation answers both, a broken tree refuses with named
evidence, and the no-prose walk does its stated job on the layout module.
"""

from __future__ import annotations

from pathlib import Path

from paa.docssite import __main__ as door
from paa.docssite.render import render_site
from paa.docssite.render_gate import (
    _layout_literals,
    _sentence_shaped,
    run_gates,
)


def test_the_real_tree_holds_all_four_gates() -> None:
    held, lines = run_gates()
    assert held, lines
    names = [line.split("] ", 1)[1].split(":")[0] for line in lines]
    assert names == ["defects", "determinism", "citation-links", "no-prose"]
    assert all(line.startswith("[PASS]") for line in lines)


def test_a_broken_tree_refuses_with_named_evidence(tmp_path: Path) -> None:
    """A tree whose matrix document is gone defects, and the gate says so."""
    # A minimal in-scope corpus: the renderer's matrix document is what the
    # gate names first when it is missing — build a tree that has the docs
    # directory shape but not the matrix document.
    (tmp_path / "docs" / "modules").mkdir(parents=True)
    (tmp_path / "docs" / "modules" / "one.md").write_text(
        "# One\n\nA page.\n", encoding="utf-8"
    )
    held, lines = run_gates(root=tmp_path)
    assert not held
    defects = next(line for line in lines if line.startswith("[FAIL] defects"))
    assert "matrix" in defects.lower()


def test_the_layout_literals_are_walked_and_the_walk_is_honest() -> None:
    """The walk sees the module's constants, and a sentence shape refuses."""
    literals = _layout_literals()
    # The labels the renderer actually uses are all present in the walk.
    values = {text for _, text in literals}
    assert "Compatibility matrix" in values
    # And the shapes the boundary forbids, refused by the walker.
    assert _sentence_shaped("This is a full sentence with words.") is not None
    assert _sentence_shaped("word run of four plain words") is not None
    # The shapes the boundary allows, passed.
    assert _sentence_shaped("Compatibility matrix") is None
    assert _sentence_shaped("paa") is None


def test_the_door_runs_the_gate_and_exits_zero() -> None:
    rc = door.main(["--check"])
    assert rc == 0


def test_the_door_writes_the_site_and_names_the_page_count(tmp_path: Path) -> None:
    out = tmp_path / "site"
    rc = door.main(["--out", str(out)])
    assert rc == 0
    result = render_site()
    written = [p for p in out.rglob("*.html")]
    assert len(written) == len(result.pages)
    assert (out / "index.html").is_file()
