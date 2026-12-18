"""The citation graph as cross-links: every citation becomes navigable.

A ``path:line`` citation is a promise; on the site it is also a *door*.
These tests pin the door's shape on the real corpus: a citation to a
rendered document links to that page inside the site, everything else
links to the exact line on GitHub (base and ref configurable), and the
anchor carries its own semantics as data so the render gate can re-verify
what the site emitted.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import PurePosixPath
from urllib.parse import quote, unquote

from paa import docsgraph
from paa.docsgraph import Reference, check_reference
from paa.docssite.links import site_path_for
from paa.docssite.render import (
    MATRIX_SITE_PATH,
    RenderOptions,
    RenderResult,
    render_site,
)

REPO_ROOT = docsgraph.REPO_ROOT


@lru_cache(maxsize=1)
def _result() -> RenderResult:
    return render_site()


def _page_tree(result: RenderResult) -> set[str]:
    return {page.site_path for page in result.pages}


def _resolve_internal(href: str, page: str) -> str:
    """Resolve a site-relative href from its page, as a browser would."""
    base = PurePosixPath(page).parent
    parts = list(base.parts)
    for segment in href.split("/"):
        if segment == "..":
            assert parts, f"{href} climbs past the site root"
            parts.pop()
        elif segment in (".", ""):
            continue
        else:
            parts.append(unquote(segment))
    return "/".join(parts)


def test_every_citation_link_is_internal_or_an_exact_github_line_link() -> None:
    result = _result()
    pages = _page_tree(result)
    assert result.citations, "the corpus carries citations; none were linked"
    for link in result.citations:
        if link.internal:
            resolved = _resolve_internal(link.href, link.page)
            assert resolved in pages, f"{link.page}: {link.href} resolves nowhere"
        else:
            base = RenderOptions().source_base.rstrip("/")
            ref = RenderOptions().source_ref
            if link.first == link.last:
                expected = (
                    f"{base}/blob/{ref}/{quote(link.target)}#L{link.first}"
                )
            else:
                expected = (
                    f"{base}/blob/{ref}/{quote(link.target)}"
                    f"#L{link.first}-L{link.last}"
                )
            assert link.href == expected, (link.citation, link.href)


def test_internal_links_are_relative_to_the_linking_page() -> None:
    result = _result()
    pages = _page_tree(result)
    internals = [link for link in result.citations if link.internal]
    assert internals, "the corpus cites its own documents; none linked in-site"
    for link in internals:
        resolved = _resolve_internal(link.href, link.page)
        assert resolved in pages
        assert not link.href.startswith(("http:", "https:"))


def test_external_links_point_at_the_cited_lines_exactly() -> None:
    result = _result()
    externals = [link for link in result.citations if not link.internal]
    assert externals, "the corpus cites source files; none linked externally"
    for link in externals:
        path = REPO_ROOT / link.target
        assert path.is_file(), f"{link.citation} resolved to nothing"
        lines = path.read_text(encoding="utf-8").splitlines()
        assert 1 <= link.first <= link.last <= len(lines), (
            f"{link.citation} cites lines outside {link.target}"
        )


def test_the_base_url_and_ref_are_configurable() -> None:
    """The external links follow the configured base and ref, verbatim."""
    options = RenderOptions(
        source_base="https://git.example.org/mirror/paa", source_ref="wave-9b"
    )
    result = render_site(options=options)
    external = next(link for link in result.citations if not link.internal)
    assert external.href.startswith(
        "https://git.example.org/mirror/paa/blob/wave-9b/"
    ), external.href
    internal = next(link for link in result.citations if link.internal)
    assert not internal.href.startswith("http"), internal.href
    # The per-page source links follow the same configuration.
    ledger = next(
        page for page in result.pages if page.site_path == "docs/modules/ledger.html"
    )
    assert (
        'href="https://git.example.org/mirror/paa/blob/wave-9b/docs/modules/ledger.md"'
        in ledger.html
    )


def test_citation_anchors_carry_their_semantics_as_data() -> None:
    """The rendered anchor says what it cites, for the gate and the reader."""
    result = _result()
    pages = {page.site_path: page for page in result.pages}
    checked = 0
    for link in result.citations:
        page = pages[link.page]
        # The renderer emits the href first, then the anchor's own attrs.
        expected = (
            f'<a href="{link.href}" class="citation" '
            f'title="{link.citation}" '
            f'data-citation="{link.citation}" data-target="{link.target}" '
            f'data-first="{link.first}" data-last="{link.last}">'
        )
        assert expected in page.html, (link.page, link.citation)
        checked += 1
    assert checked == len(result.citations)


def test_the_matrix_page_relinks_its_own_citations() -> None:
    """Citations inside the matrix section are doors on the matrix page too.

    The section is part of its document, so its citations render on both
    pages — each page links its own occurrences, relative to itself.
    """
    result = _result()
    matrix_links = [link for link in result.citations if link.page == MATRIX_SITE_PATH]
    assert matrix_links, "the matrix section carries citations; none linked"
    for link in matrix_links:
        assert link.document == "docs/modules/authoring.md"
        if link.internal:
            resolved = _resolve_internal(link.href, MATRIX_SITE_PATH)
            assert resolved in _page_tree(result)


def test_a_known_continuation_links_to_its_file_and_line() -> None:
    """Spot-check one real shorthand against the corpus's own semantics."""
    result = _result()
    document = REPO_ROOT / "docs/modules/agents.md"
    text = document.read_text(encoding="utf-8")
    spans = [
        citation
        for citation in docsgraph.reference_spans(text)
        if citation.continuation
    ]
    assert spans, "agents.md carries continuations; none were found"
    first = spans[0]
    page_links = [
        link
        for link in result.citations
        if link.page == site_path_for("docs/modules/agents.md")
        and link.citation == first.text
    ]
    assert page_links, f"{first.text} was not linked on its page"
    link = page_links[0]
    candidates = docsgraph.resolve(first.path)
    assert link.target == candidates[0].relative_to(REPO_ROOT).as_posix()
    assert (link.first, link.last) == (first.first, first.last)


def test_an_inverted_citation_range_is_refused_not_blessed() -> None:
    """``file.py:10-5`` names no line — the checker says so, named.

    ``first > last`` used to fall through the range checks and bless the
    citation; the inverted range is its own defect now, distinct from the
    past-the-end one, so the document author can tell the two apart.
    """
    reference = Reference(
        document="docs/x.md",
        document_line=1,
        path="src/paa/docsgraph.py",
        first=10,
        last=5,
    )
    defect = check_reference(reference)
    assert defect is not None
    assert "the line range is inverted" in defect


def test_a_zero_citation_is_out_of_range_not_blank() -> None:
    """``file.py:0`` names no line this file can have.

    A zero first line is out of range — the honest "has N lines" defect —
    not the "blank" verdict a line-1 lookup would have produced for it.
    """
    reference = Reference(
        document="docs/x.md",
        document_line=2,
        path="src/paa/docsgraph.py",
        first=0,
        last=0,
    )
    defect = check_reference(reference)
    assert defect is not None
    assert "has" in defect
    assert "lines" in defect
    assert "blank" not in defect
