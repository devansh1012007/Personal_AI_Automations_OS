"""The link layer's contract: what becomes navigable, and what must not.

The linker is where the site's one rule lives — *the site may link only
what the citation graph blessed* — so these tests pin the rule from both
sides: every occurrence the scanner found is either linked or skipped with
a class the render gate can verify, and every occurrence the scanner
declined is rendered as the plain text the source already carries.
"""

from __future__ import annotations

import sys
from pathlib import Path, PurePosixPath
from urllib.parse import quote

import pytest
from markdown_it import MarkdownIt

from paa import docsgraph
from paa.docssite.links import (
    InlineLinker,
    heading_ids,
    site_href,
    site_path_for,
    slugify_heading,
)

REPO_ROOT = docsgraph.REPO_ROOT

#: Import the markdown-link lock's slugger for the parity test — the lock
#: is the authority on what a fragment in a document means, and the site's
#: rendered heading ids must agree with it character for character.
sys.path.insert(0, str(REPO_ROOT))
from tests.conventions.test_markdown_links import slugify_heading as lock_slug  # noqa: E402


def _link(
    text: str,
    *,
    page: str = "docs/note.html",
    document: str = "docs/note.md",
    corpus: frozenset[str] = frozenset({"docs/note.md"}),
    root: Path = REPO_ROOT,
    base: str = "https://example.org/owner/repo",
    ref: str = "main",
) -> tuple[InlineLinker, str]:
    """Run one document through a linker and render the rewritten tokens."""
    md = MarkdownIt("commonmark").enable("table")
    tokens = md.parse(text)
    linker = InlineLinker(page, document, text, corpus, root, base, ref)
    linker.process(tokens)
    linker.finish()
    heading_ids(tokens)
    return linker, md.renderer.render(tokens, md.options, {})


def _tree(tmp_path: Path) -> Path:
    """A synthetic repository the linker can resolve against."""
    root = tmp_path / "repo"
    (root / "src" / "paa").mkdir(parents=True)
    (root / "src" / "paa" / "thing.py").write_text(
        "def thing():\n    return 1\n    return 2\n    return 3\n", encoding="utf-8"
    )
    (root / "other.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
    (root / "docs").mkdir()
    (root / "docs" / "note.md").write_text("# Note\n", encoding="utf-8")
    (root / "docs" / "sibling.md").write_text("# Sibling\n", encoding="utf-8")
    return root


def test_full_citation_in_a_code_span_links_to_the_exact_line(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    linker, html = _link(
        "See `src/paa/thing.py:2` for the thing.", root=root
    )
    assert len(linker.links) == 1
    link = linker.links[0]
    assert link.citation == "src/paa/thing.py:2"
    assert link.target == "src/paa/thing.py"
    assert link.first == 2 and link.last == 2
    assert link.internal is False
    assert link.href == "https://example.org/owner/repo/blob/main/src/paa/thing.py#L2"
    assert "https://example.org/owner/repo/blob/main/src/paa/thing.py#L2" in html


def test_a_range_citation_links_to_the_whole_range(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    linker, _ = _link("See `src/paa/thing.py:2-4`.", root=root)
    assert linker.links[0].href.endswith("#L2-L4")
    assert linker.links[0].last == 4


def test_a_citation_to_a_corpus_document_links_inside_the_site(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    linker, html = _link(
        "See `sibling.md:1`.", root=root, corpus=frozenset({"docs/note.md", "docs/sibling.md"})
    )
    link = linker.links[0]
    assert link.internal is True
    assert link.target == "docs/sibling.md"
    # The href is relative to the *page*, not the source document.
    assert link.href == "sibling.html"
    assert '<a href="sibling.html"' in html


def test_a_bare_text_citation_is_linked_in_place(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    linker, html = _link("See src/paa/thing.py:2 for the thing.", root=root)
    assert len(linker.links) == 1
    assert linker.skips == []
    # The wrapped occurrence renders as code inside the anchor, verbatim.
    assert ">src/paa/thing.py:2</code>" in html


def test_a_continuation_resolves_from_the_same_line_citation(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    linker, _ = _link("See `src/paa/thing.py:2`, and `:3` too.", root=root)
    assert len(linker.links) == 2
    assert linker.links[1].citation == ":3"
    assert linker.links[1].target == "src/paa/thing.py"
    assert linker.links[1].href.endswith("#L3")


def test_a_continuation_resolves_from_a_file_naming_heading(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    text = "## `src/paa/thing.py` — the thing\n\nIt returns at `:2`.\n"
    linker, _ = _link(text, root=root)
    assert len(linker.links) == 1
    assert linker.links[0].target == "src/paa/thing.py"


def test_a_continuation_resolves_from_the_carried_citation(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    text = "See `src/paa/thing.py:2`.\n\nLater, `:4` again.\n"
    linker, _ = _link(text, root=root)
    assert len(linker.links) == 2
    assert linker.links[1].target == "src/paa/thing.py"


def test_a_declined_continuation_renders_as_plain_text(tmp_path: Path) -> None:
    """A shorthand with no resolution context is not a citation.

    The scanner declines it (``which file?`` has no answer), so the site
    renders the source text verbatim and records the decline with its
    lines — it may not invent the answer a human would guess.
    """
    root = _tree(tmp_path)
    linker, html = _link("It fails at `:2` sometimes.", root=root)
    assert linker.links == []
    assert [skip.reason for skip in linker.skips] == ["declined"]
    skip = linker.skips[0]
    assert skip.citation == ":2"
    assert skip.path == ""
    assert skip.line == 1 and skip.line_end == 1
    assert "<code>:2</code>" in html
    assert "<a" not in html


def test_a_same_text_continuation_in_another_paragraph_is_position_matched(
    tmp_path: Path,
) -> None:
    """``:2`` in two paragraphs names two different files.

    The first paragraph's carries its own citation; the second paragraph's
    carries a different one. Matching by text alone would link the second
    occurrence to the first paragraph's file — position is part of the
    match.
    """
    root = _tree(tmp_path)
    text = (
        "See `src/paa/thing.py:1`, then `:2`.\n"
        "\n"
        "And `other.py:1`, then `:2`.\n"
    )
    linker, _ = _link(text, root=root)
    assert len(linker.links) == 4
    assert linker.links[1].target == "src/paa/thing.py"
    assert linker.links[3].target == "other.py"
    assert linker.skips == []


def test_an_embedded_citation_is_skipped_not_rewritten(tmp_path: Path) -> None:
    """A code span that says more than the citation is literal code."""
    root = _tree(tmp_path)
    linker, html = _link("The fact `[FACT src/paa/thing.py:2]` holds.", root=root)
    assert linker.links == []
    assert [skip.reason for skip in linker.skips] == ["embedded"]
    assert linker.skips[0].citation == "src/paa/thing.py:2"
    assert "<a" not in html
    assert "[FACT src/paa/thing.py:2]" in html


def test_a_citation_inside_a_link_is_skipped(tmp_path: Path) -> None:
    """The site may not nest an anchor inside an anchor."""
    root = _tree(tmp_path)
    linker, html = _link(
        "See [the thing at `src/paa/thing.py:2`](sibling.md).", root=root
    )
    assert linker.links == []
    assert [skip.reason for skip in linker.skips] == ["inside-link"]
    assert linker.skips[0].citation == "src/paa/thing.py:2"
    # Exactly one anchor: the markdown link, retargeted at the tree, with
    # the citation still inside it as plain code.
    assert html.count("<a ") == 1
    anchor = html.split("<a ")[1].split("</a>")[0]
    assert 'href="https://example.org/owner/repo/blob/main/docs/sibling.md"' in anchor
    assert "<code>src/paa/thing.py:2</code>" in anchor


def test_an_unresolvable_citation_is_skipped(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    linker, html = _link("See `src/paa/missing.py:2`.", root=root)
    assert linker.links == []
    assert [skip.reason for skip in linker.skips] == ["unresolved"]
    assert "<a" not in html


def test_a_citation_inside_a_fence_is_never_linked(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    linker, html = _link(
        "```\nsrc/paa/thing.py:2\n```\n", root=root
    )
    assert linker.links == [] and linker.skips == []
    assert "<a" not in html


def test_a_scanner_reference_the_walk_cannot_reach_is_a_graph_gap(
    tmp_path: Path,
) -> None:
    """A citation inside raw HTML is drift, and the class is not sanctioned.

    The scanner reads the raw line and blesses the citation; the token walk
    cannot reach inside an ``html_inline`` token, so the reference is left
    over — the ``graph-gap`` class the render gate fails on.
    """
    root = _tree(tmp_path)
    linker, _ = _link('See <img src="x" alt="src/paa/thing.py:2">.', root=root)
    assert linker.links == []
    assert [skip.reason for skip in linker.skips] == ["graph-gap"]


def test_a_carried_span_across_a_table_row_is_embedded_not_a_graph_gap(
    tmp_path: Path,
) -> None:
    """A citation the scanner hosts in a carried span stays unlinked — quietly.

    The scanner's spans run line to line (a backtick that opens in one
    table row may close in the next); the parser's inline run ends at the
    cell, so the span never pairs and the walk meets the citation as bare
    text. The embedded classification — recorded once, from the scanner's
    own positions — stands: the occurrence renders exactly as written, and
    the meeting is not renderer drift. A genuine gap (nothing embedded
    behind it) stays a ``graph-gap``.
    """
    root = _tree(tmp_path)
    text = (
        "| k | v |\n"
        "|---|---|\n"
        "| a | `unclosed |\n"
        "| b | see src/paa/thing.py:2` tail |\n"
    )
    linker, html = _link(text, root=root)
    assert linker.links == []
    assert [skip.reason for skip in linker.skips] == ["embedded"]
    assert "<a" not in html
    assert "src/paa/thing.py:2" in html  # rendered as written


def test_a_markdown_link_to_a_corpus_page_is_retargeted(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    corpus = frozenset({"docs/note.md", "docs/sibling.md"})
    linker, html = _link(
        "See [the sibling](sibling.md).", root=root, corpus=corpus
    )
    assert linker.defects == [] and linker.link_skips == []
    assert '<a href="sibling.html">' in html


def test_a_markdown_link_with_a_fragment_keeps_it(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    corpus = frozenset({"docs/note.md", "docs/sibling.md"})
    (root / "docs" / "sibling.md").write_text("# Sibling\n\n## Detail\n", encoding="utf-8")
    _, html = _link("See [the detail](sibling.md#detail).", root=root, corpus=corpus)
    assert '<a href="sibling.html#detail">' in html


def test_a_percent_23_in_a_destination_names_the_file_not_a_fragment(
    tmp_path: Path,
) -> None:
    """``%23`` is a literal ``#`` in a file name, never a fragment split.

    The lock partitions the raw destination on ``#`` first and decodes
    once (``split_destination`` then ``resolve``); decoding first turned
    ``C%23.md`` into path ``C`` + fragment ``.md`` — a false
    ``no-such-target`` for a target that exists and that the lock
    resolves. The same rule must hold on both sides.
    """
    root = _tree(tmp_path)
    (root / "docs" / "C#.md").write_text("# C sharp\n", encoding="utf-8")
    linker, html = _link("See [hash](C%23.md).", root=root)
    assert linker.defects == [] and linker.link_skips == []
    assert 'href="https://example.org/owner/repo/blob/main/docs/C%23.md"' in html


def test_a_percent_23_destination_with_a_fragment_splits_on_the_real_hash(
    tmp_path: Path,
) -> None:
    """The split lands on the literal ``#``, and the fragment rides along."""
    root = _tree(tmp_path)
    corpus = frozenset({"docs/note.md", "docs/C#.md"})
    (root / "docs" / "C#.md").write_text("# C sharp\n\n## Detail\n", encoding="utf-8")
    linker, html = _link("See [hash](C%23.md#detail).", root=root, corpus=corpus)
    assert linker.defects == []
    assert '<a href="C%23.html#detail">' in html


def test_the_index_only_allowlist_compares_the_once_decoded_name(
    tmp_path: Path,
) -> None:
    """A raw-encoded allowlisted ADR name is sanctioned like the lock's.

    ``_is_index_only`` decodes the raw path part exactly once — the lock
    decodes the raw path once in ``_is_allowlisted``; a double decode
    compared the allowlist under a string the lock never compares.
    """
    root = _tree(tmp_path)
    from paa import docsgraph as dg

    allowed = sorted(dg.INDEX_ONLY_ADR_FILES)[0]
    encoded = quote(allowed)
    linker = InlineLinker(
        "docs/adr/README.html",
        "docs/adr/README.md",
        "text",
        frozenset({"docs/adr/README.md"}),
        root,
        "https://example.org/owner/repo",
        "main",
    )
    assert allowed in dg.INDEX_ONLY_ADR_FILES
    assert linker._is_index_only(allowed, "") is True
    if encoded != allowed:  # an encoded spelling names the same file once decoded
        assert linker._is_index_only(encoded, "") is True
    assert linker._is_index_only(allowed, "frag") is False
    assert linker._is_index_only(f"sub/{allowed}", "") is False


def test_a_markdown_link_to_a_non_corpus_file_goes_to_github(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    _, html = _link("See [the code](../src/paa/thing.py).", root=root)
    assert (
        '<a href="https://example.org/owner/repo/blob/main/src/paa/thing.py">' in html
    )


def test_a_markdown_link_to_a_directory_goes_to_the_tree_view(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    _, html = _link("See [the docs](../docs).", root=root)
    assert 'href="https://example.org/owner/repo/tree/main/docs"' in html


def test_an_external_link_and_a_fragment_link_are_left_alone(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    _, html = _link(
        "See [the web](https://example.org/x) and [the top](#note).", root=root
    )
    assert '<a href="https://example.org/x">' in html
    assert '<a href="#note">' in html


def test_a_missing_target_is_a_defect(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    linker, _ = _link("See [the ghost](missing.md).", root=root)
    assert len(linker.defects) == 1
    assert "no-such-target" in linker.defects[0]


def test_a_root_escaping_destination_is_a_named_broken_link(tmp_path: Path) -> None:
    """A destination that resolves outside the repository is broken, named.

    A ``..``-chain that climbs out of the repository can resolve to a
    file that really exists beside it — but it is not in the tree the
    site renders: there is no site page for it and no GitHub URL to send
    the reader to. The render says so with the same token-shaped
    diagnostic every other broken link gets — it does not crash on the
    subpath computation — and the destination is left exactly as
    written. A raw-filesystem-absolute destination is not read against
    the machine at all: per the markdown-link lock a leading ``/`` is
    repository-root absolute, so it names nothing in the tree and gets
    the ordinary ``no-such-target`` defect — named, left as written, no
    crash.
    """
    root = _tree(tmp_path)
    outside = tmp_path / "outside.md"
    outside.write_text("# Outside\n", encoding="utf-8")
    absolute = outside.as_posix()
    linker, html = _link(
        f"See [the escape](../../outside.md) and [the absolute]({absolute}).",
        root=root,
    )
    assert len(linker.defects) == 2
    assert "docs/note.md:1 ../../outside.md — out-of-tree" in linker.defects
    assert f"docs/note.md:1 {absolute} — no-such-target" in linker.defects
    assert linker.link_skips == []
    # Nothing to retarget them to: both destinations render as written.
    assert '<a href="../../outside.md">' in html
    assert f'<a href="{absolute}">' in html


def test_a_root_absolute_destination_resolves_like_the_lock(tmp_path: Path) -> None:
    """A leading ``/`` is repository-root absolute, as the lock reads it.

    The markdown-link lock resolves a root-absolute destination under the
    repository root; the site must read it the same way, or a
    lock-sanctioned link to an existing in-tree file becomes a false
    ``no-such-target`` from a join against the render machine's
    filesystem (pathlib silently discards everything before an absolute
    right operand). In the corpus it renders the in-site page, out of it
    a GitHub URL, missing it the ordinary named defect — left as written.
    """
    root = _tree(tmp_path)
    corpus = frozenset({"docs/note.md", "docs/sibling.md"})
    linker, html = _link(
        "See [the sibling](/docs/sibling.md), [the code](/src/paa/thing.py), "
        "and [the ghost](/docs/missing.md).",
        root=root,
        corpus=corpus,
    )
    assert linker.link_skips == []
    assert '<a href="sibling.html">' in html
    assert (
        '<a href="https://example.org/owner/repo/blob/main/src/paa/thing.py">' in html
    )
    assert linker.defects == ["docs/note.md:1 /docs/missing.md — no-such-target"]
    assert '<a href="/docs/missing.md">' in html


def test_an_index_only_adr_row_is_left_as_written(tmp_path: Path) -> None:
    """The ADR index's not-yet-written bodies are sanctioned, not defects.

    The allowlist is the citation graph's shared data — the same rows the
    markdown-link lock sanctions — scoped to the index document alone.
    """
    root = _tree(tmp_path)
    adr = root / "docs" / "adr"
    adr.mkdir(parents=True)
    (adr / "README.md").write_text(
        "# ADRs\n\n| ADR | Title |\n|---|---|\n"
        "| [0001](0001-sqlite-over-postgres.md) | SQLite |\n",
        encoding="utf-8",
    )
    linker, html = _link(
        "| [0001](0001-sqlite-over-postgres.md) | SQLite |",
        page="docs/adr/README.html",
        document="docs/adr/README.md",
        root=root,
    )
    assert linker.defects == []
    assert [skip.reason for skip in linker.link_skips] == ["index-only"]
    # The destination is exactly what the document wrote — no retargeting.
    assert '<a href="0001-sqlite-over-postgres.md">' in html


def test_the_index_only_allowlist_is_scoped_to_the_index_document(
    tmp_path: Path,
) -> None:
    root = _tree(tmp_path)
    linker, _ = _link(
        "See [the ghost](0001-sqlite-over-postgres.md).", root=root
    )
    assert linker.link_skips == []
    assert "no-such-target" in linker.defects[0]


def test_heading_ids_are_github_style_and_deduplicated() -> None:
    md = MarkdownIt("commonmark")
    tokens = md.parse("## The Detail\n\n## The Detail\n\n## Other\n")
    heading_ids(tokens)
    ids = [
        token.attrs["id"]
        for token in tokens
        if token.type == "heading_open" and "id" in token.attrs
    ]
    assert ids == ["the-detail", "the-detail-1", "other"]


def test_slugify_heading_matches_the_markdown_link_lock() -> None:
    """The site's heading ids and the lock's fragments are one rule.

    The lock is the authority on what a document's fragment means; if the
    site's slugger ever drifted from it, a link the lock blessed would
    break on the site.
    """
    headings = [
        "The Detail",
        "The `ledger/store.py` contract",
        "What's in a name?",
        "ADR-0032 — the blob error vocabulary",
        "Setup & verification",
        "A [linked](target.md) heading",
        "Ünïcödé headings too",
        "   Spaced   out   ",
        "Tabs\tand  spaces",
    ]
    for heading in headings:
        assert slugify_heading(heading) == lock_slug(heading), heading


def test_site_href_is_relative_to_the_linking_page() -> None:
    assert site_href("index.html", PurePosixPath(".")) == "index.html"
    assert site_href("docs/adr/README.html", PurePosixPath(".")) == "docs/adr/README.html"
    assert site_href("compatibility-matrix.html", PurePosixPath("docs/adr")) == (
        "../../compatibility-matrix.html"
    )
    assert site_href("docs/modules/ledger.html", PurePosixPath("docs/adr")) == (
        "../modules/ledger.html"
    )


def test_site_path_for_is_the_identity_with_the_suffix_swapped() -> None:
    assert site_path_for("README.md") == "README.html"
    assert site_path_for("docs/modules/ledger.md") == "docs/modules/ledger.html"
    with pytest.raises(ValueError, match="not-a-markdown-source"):
        site_path_for("docs/modules/ledger.txt")


def test_a_citation_that_resolves_outside_the_tree_is_skipped(
    tmp_path: Path,
) -> None:
    """A ``..``-bearing citation naming a real out-of-tree file is refused.

    The graph resolves it (the file exists beside the tree), but the
    external href it would build is a GitHub URL GitHub normalises to a
    path that does not exist — the silently broken link every gate passes.
    The site refuses it as the sanctioned ``unresolved`` skip instead, and
    renders the citation as plain code.
    """
    root = _tree(tmp_path)
    (tmp_path / "outside.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
    linker, html = _link("See `../outside.py:1`.", root=root)

    assert linker.links == []
    assert [skip.reason for skip in linker.skips] == ["unresolved"]
    assert linker.skips[0].citation == "../outside.py:1"
    assert "<a" not in html
