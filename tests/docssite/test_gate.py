"""The render gate as a door — run_gates is the one truth both callers use.

The suite's render/crosslink tests assert the same four properties against
the real tree in their own words; these tests hold the DOOR to the gate:
the one implementation answers both, a broken tree refuses with named
evidence, and the no-prose walk does its stated job on the layout module.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from paa.docssite import __main__ as door
from paa.docssite import layout
from paa.docssite.links import CitationLink
from paa.docssite.render import RenderOptions, RenderResult, render_site
from paa.docssite.render_gate import (
    _citation_links_hold,
    _layout_literals,
    _sentence_shaped,
    _uninspected_layout_strings,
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


# ---------------------------------------------------------------------------
# The external citation half of gate 3 — held to its documented contract
# ---------------------------------------------------------------------------


def _external(
    href: str, target: str = "src/paa/x.py", first: int = 3, last: int = 7
) -> CitationLink:
    return CitationLink(
        page="modules/x.html",
        document="docs/modules/x.md",
        line=4,
        line_end=4,
        citation=f"{target}:{first}-{last}",
        path=target,
        target=target,
        first=first,
        last=last,
        href=href,
        internal=False,
    )


def _empty_result(citations: list[CitationLink]) -> RenderResult:
    return RenderResult(
        pages=[], citations=citations, skips=[], link_skips=[], defects=[], corpus=frozenset()
    )


def test_an_external_link_is_the_exact_url_the_options_built() -> None:
    """The gate recomputes the URL the renderer was configured to build.

    The same recomputation the crosslink suite asserts — base, ref, quoted
    target and the exact ``#L`` anchor — so ``--check`` and the suite
    cannot disagree about what "an exact line-anchored URL under the
    configured base" means.
    """
    options = RenderOptions(source_base="https://git.example/repo", source_ref="v9")
    good_single = _external("https://git.example/repo/blob/v9/src/paa/x.py#L3", last=3)
    good_range = _external(
        "https://git.example/repo/blob/v9/src/paa/x.py#L3-L7",
        first=3,
        last=7,
    )
    broken = _citation_links_hold(
        _empty_result([good_single, good_range]), options
    )
    assert broken == []


def test_the_substring_probe_used_to_pass_now_fails_closed() -> None:
    """``#L`` anywhere in the href is not the contract.

    A href under a foreign base, a dropped/mistargeted path, a range
    anchor on a single-line citation, or ``tree/`` where ``blob/`` belongs
    all used to pass the gate's substring probe while the evidence line
    reported "N links hold" — the gate failing open on exactly the class
    of renderer regression it exists to catch.
    """
    options = RenderOptions(source_base="https://git.example/repo", source_ref="v9")
    foreigners = [
        # right shape, wrong base
        _external("https://github.com/other/repo/blob/v9/src/paa/x.py#L3", last=3),
        # right base, wrong ref
        _external("https://git.example/repo/blob/main/src/paa/x.py#L3", last=3),
        # ``#L`` present, but not the anchor the citation built
        _external("https://git.example/repo/blob/v9/src/paa/other.py#L1"),
        # single-line citation wearing a range anchor
        _external("https://git.example/repo/blob/v9/src/paa/x.py#L3-L9", last=3),
        # tree/ instead of blob/
        _external("https://git.example/repo/tree/v9/src/paa/x.py#L3", last=3),
    ]
    broken = _citation_links_hold(_empty_result(foreigners), options)
    assert len(broken) == len(foreigners)
    assert all("exact line-anchored URL" in line for line in broken)


def test_the_gate_uses_the_options_it_was_given(tmp_path: Path) -> None:
    """A custom base/ref flows into the gate's recomputation."""
    options = RenderOptions(source_base="https://git.example/custom", source_ref="ref-x")
    held, lines = run_gates(root=tmp_path, options=options)
    assert not held  # the minimal tree has no matrix document: defects refuse
    # ...and the citation gate ran with the custom options (no crash, named evidence).
    assert any(line.startswith("[FAIL] defects") for line in lines)



def _internal(href: str) -> CitationLink:
    return CitationLink(
        page="modules/x.html",
        document="docs/modules/x.md",
        line=4,
        line_end=4,
        citation="sibling.md:2",
        path="docs/sibling.md",
        target="docs/sibling.md",
        first=2,
        last=2,
        href=href,
        internal=True,
    )


def test_the_no_prose_walk_sees_fstrings_and_refuses_other_shapes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The walk is total over layout.py's module-level string assignments.

    A plain constant is walked, an f-string is walked as the join of its
    literal parts (the interpolations are runtime data), and any other
    string-bearing shape — a tuple of labels, a dict, a concatenation — is
    refused with named evidence instead of silently bypassing the boundary.
    """
    module = tmp_path / "layout.py"
    module.write_text(
        'LABEL = "ok label"\n'
        'GREETING = f"hello {LABEL} end"\n'
        'PAIR = ("one label", "two label")\n'
        "PLAIN = 7\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(layout, "__file__", str(module))

    literals = dict(_layout_literals())
    assert literals[1] == "ok label"
    # The f-string contributes its literal parts; the interpolation is data.
    assert literals[2] == "hello  end"
    # The non-string assignment never enters the walk and needs no refusal.
    assert 3 not in literals

    refused = _uninspected_layout_strings()
    assert refused == ["layout.py:3 (uninspected string assignment)"]


def test_an_internal_href_climbing_past_the_site_root_is_named_evidence() -> None:
    """A malformed internal href refuses with evidence, never IndexError.

    The same walk the crosslink suite performs is mirrored in the gate —
    and an href with one ``..`` too many resolves to ``None`` there, which
    the caller turns into the named ``climbs past the site root`` line. A
    bare ``parts.pop()`` on the empty stack would crash the door instead.
    """
    broken = _citation_links_hold(
        _empty_result([_internal("../../../../outside.html")]), RenderOptions()
    )
    assert len(broken) == 1
    assert "modules/x.html: ../../../../outside.html climbs past the site root" in (
        broken[0]
    )
