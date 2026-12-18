"""The renderer's contract: the corpus as pages, and nothing else.

The site is a *view* — these tests pin the three facts that make it one:
every in-scope document renders to exactly one page that mirrors its tree
address, the generated pages (index, compatibility matrix) are derived
from the corpus rather than authored, and the render is deterministic —
the render gate's idempotence check depends on it.
"""

from __future__ import annotations

import tempfile
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from paa import docsgraph
from paa.docssite import layout
from paa.docssite.links import SANCTIONED_LINK_SKIPS, SANCTIONED_SKIPS
from paa.docssite.render import (
    ADR_INDEX_DOCUMENT,
    INDEX_SITE_PATH,
    KIND_DOC,
    KIND_INDEX,
    KIND_MATRIX,
    MATRIX_DOCUMENT,
    MATRIX_HEADING,
    MATRIX_SITE_PATH,
    RenderOptions,
    RenderResult,
    extract_matrix_section,
    page_title,
    render_site,
    site_path_for,
    write_site,
)

REPO_ROOT = docsgraph.REPO_ROOT


@lru_cache(maxsize=1)
def _result() -> RenderResult:
    """One full render of the real corpus, shared by the tests below.

    The render is a pure function of the tree, so a module-scoped result
    is safe and keeps the suite fast — each uncached render parses and
    links all ~100 in-scope documents.
    """
    return render_site()


def test_the_rendered_corpus_is_the_graphs_scope() -> None:
    """The site renders exactly the documents the citation graph covers.

    The lock and the site share one scope (:mod:`paa.docsgraph`) — a
    document the lock checks but the site does not render would be a
    reader-facing hole, and a rendered document the lock does not check
    would escape the honesty lock entirely.
    """
    result = _result()
    expected = {
        path.relative_to(REPO_ROOT).as_posix() for path in docsgraph.scope_files()
    }
    assert result.corpus == expected
    assert len(expected) > 50


def test_every_document_renders_to_a_page_at_its_own_address() -> None:
    """A page's address is its document's address, suffix swapped."""
    result = _result()
    doc_pages = {page.site_path: page for page in result.pages if page.kind == KIND_DOC}
    assert set(doc_pages) == {site_path_for(source) for source in result.corpus}
    for source in result.corpus:
        page = doc_pages[site_path_for(source)]
        assert page.source == source


def test_page_titles_come_from_the_documents_own_headings() -> None:
    result = _result()
    pages = {page.site_path: page for page in result.pages}
    agents = pages[site_path_for("AGENTS.md")]
    assert agents.title == "AGENTS.md — PAA runtime"
    # A document whose first heading carries code keeps the words only.
    ledger = pages[site_path_for("docs/modules/ledger.md")]
    text = (REPO_ROOT / "docs/modules/ledger.md").read_text(encoding="utf-8")
    assert ledger.title == page_title(text, "ledger")


def test_the_generated_index_page_lists_every_document() -> None:
    result = _result()
    index = next(page for page in result.pages if page.kind == KIND_INDEX)
    assert index.site_path == INDEX_SITE_PATH
    assert index.source == ""
    for source in sorted(result.corpus):
        # The href is the encoded site path — the tree's own file names
        # carry spaces, which a URL must quote.
        assert f'href="{quote(site_path_for(source), safe="/")}"' in index.html


def test_the_matrix_page_is_the_matrix_section_of_its_document() -> None:
    """The compatibility matrix is a slice of ``docs/modules/authoring.md``.

    The page renders the section the document itself dedicates to the
    matrix — never a second copy of the table — from the first line of the
    heading to the next heading of the same or a higher level.
    """
    result = _result()
    matrix = next(page for page in result.pages if page.kind == KIND_MATRIX)
    assert matrix.site_path == MATRIX_SITE_PATH
    assert matrix.source == MATRIX_DOCUMENT
    assert matrix.title == layout.LABEL_MATRIX
    document = (REPO_ROOT / MATRIX_DOCUMENT).read_text(encoding="utf-8")
    section = extract_matrix_section(document)
    assert section.startswith(MATRIX_HEADING)
    assert "<table>" in matrix.html
    # The section slice ends before the next same-or-higher heading.
    rest = section.splitlines()
    assert not any(
        line.startswith("## ") and index > 0 for index, line in enumerate(rest)
    )


def test_a_heading_shaped_line_inside_a_fence_does_not_end_the_section() -> None:
    """An ATX-heading-shaped line inside an open fence is fence content.

    The scan used to end the slice at any ``# ``/``## `` line, so a matrix
    section containing a bash snippet whose comment starts with ``#`` was
    cut mid-fence: the matrix page then rendered the rest of the section —
    its prose and its closing fence — inside an unterminated code block,
    silently dropping content from the page. The slice is deterministic
    and defect-free, so no gate caught it; the fence rule is the citation
    graph's own.
    """
    text = "\n".join(
        [
            "## The protocol compatibility matrix",
            "",
            "| v1 | v2 |",
            "|----|----|",
            "| yes | no |",
            "",
            "```bash",
            "# not a heading — the comment a snippet starts with",
            "paa run --flag",
            "```",
            "",
            "Prose after the fence, still part of the section.",
            "",
            "## The next section",
            "",
            "Body of the next section.",
        ]
    )
    section = extract_matrix_section(text)
    assert section.startswith(MATRIX_HEADING)
    # The fence closed inside the section; the section runs to the real heading.
    assert "# not a heading" in section
    assert "```" in section
    assert "Prose after the fence" in section
    assert section.rstrip().endswith("still part of the section.")
    assert "## The next section" not in section


def test_a_tilde_fence_hides_headings_too() -> None:
    text = "\n".join(
        [
            "## The protocol compatibility matrix",
            "",
            "~~~",
            "## not a heading inside a tilde fence",
            "~~~",
            "",
            "## Next",
        ]
    )
    section = extract_matrix_section(text)
    assert "not a heading inside a tilde fence" in section
    assert "## Next" not in section


def test_the_adr_index_page_is_the_adr_readme() -> None:
    """The ADR index is the ADR directory's own README, rendered."""
    result = _result()
    pages = {page.site_path: page for page in result.pages}
    adr_page = pages[site_path_for(ADR_INDEX_DOCUMENT)]
    assert adr_page.source == ADR_INDEX_DOCUMENT
    # The index table's own rows are on the page — the links to the bodies
    # that exist are retargeted at their pages — and the navigation names
    # it.
    assert 'href="0008-idempotency-key-with-attempt.html"' in adr_page.html
    for page in result.pages:
        assert "ADR index" in page.html
    assert site_path_for(ADR_INDEX_DOCUMENT) in pages


def test_the_navigation_is_on_every_page_and_relative() -> None:
    result = _result()
    for page in result.pages:
        assert f">{layout.LABEL_MATRIX}</a>" in page.html
        assert 'class="nav-home"' in page.html
    deep = next(
        page for page in result.pages if page.site_path == "docs/modules/ledger.html"
    )
    assert f'href="../../{MATRIX_SITE_PATH}"' in deep.html


def test_each_page_links_to_its_source_on_github() -> None:
    options = RenderOptions()
    result = render_site(options=options)
    ledger = next(
        page for page in result.pages if page.site_path == "docs/modules/ledger.html"
    )
    expected = (
        f'{options.source_base.rstrip("/")}/blob/{options.source_ref}/'
        "docs/modules/ledger.md"
    )
    assert f'<a class="source-link" href="{expected}">{layout.LABEL_SOURCE}</a>' in (
        ledger.html
    )
    # Generated pages carry no source link (the stylesheet's class rule
    # is not a link).
    index = next(page for page in result.pages if page.kind == KIND_INDEX)
    assert 'class="source-link" href' not in index.html


def test_the_whole_corpus_renders_without_defects() -> None:
    """Generation succeeds for the whole in-scope corpus.

    Every skip must be of a sanctioned class — the render gate verifies
    each class mechanically; ``graph-gap`` (renderer drift) is not
    sanctioned and fails here already.
    """
    result = render_site()
    assert result.defects == [], result.defects
    assert result.citations, "the corpus carries citations; none were linked"
    assert {skip.reason for skip in result.skips} <= SANCTIONED_SKIPS
    assert {skip.reason for skip in result.link_skips} <= SANCTIONED_LINK_SKIPS


def test_two_renders_produce_identical_trees() -> None:
    """Idempotence: nothing in a render depends on when it ran."""
    first = render_site()
    second = render_site()
    assert [page.html for page in first.pages] == [page.html for page in second.pages]
    with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two:
        write_site(first, Path(one))
        write_site(second, Path(two))
        tree_one = {
            str(path.relative_to(one)): path.read_bytes()
            for path in sorted(Path(one).rglob("*"))
            if path.is_file()
        }
        tree_two = {
            str(path.relative_to(two)): path.read_bytes()
            for path in sorted(Path(two).rglob("*"))
            if path.is_file()
        }
        assert tree_one == tree_two
        assert len(tree_one) == len(first.pages)


def test_write_site_creates_the_tree(tmp_path: Path) -> None:
    result = render_site()
    out = tmp_path / "site"
    write_site(result, out)
    written = {
        str(path.relative_to(out)) for path in out.rglob("*") if path.is_file()
    }
    assert written == {page.site_path for page in result.pages}
    assert (out / "docs" / "modules" / "ledger.html").is_file()


def _synthetic_repo(tmp_path: Path) -> Path:
    """A minimal tree in the real corpus's shape."""
    root = tmp_path / "repo"
    (root / "src" / "paa").mkdir(parents=True)
    (root / "src" / "paa" / "thing.py").write_text(
        "def thing():\n    return 1\n", encoding="utf-8"
    )
    (root / "docs" / "modules").mkdir(parents=True)
    (root / "docs" / "adr").mkdir(parents=True)
    (root / "README.md").write_text("# Root\n\nSee `src/paa/thing.py:1`.\n", encoding="utf-8")
    (root / "docs" / "README.md").write_text("# Docs\n", encoding="utf-8")
    (root / "docs" / "modules" / "authoring.md").write_text(
        "# Authoring\n\n## The protocol compatibility matrix\n\n"
        "| protocol | status |\n|---|---|\n| `paa-pipeline/1` | draft |\n\n"
        "## After\n",
        encoding="utf-8",
    )
    (root / "docs" / "adr" / "README.md").write_text(
        "# ADRs\n\n| ADR |\n|---|\n| [0008](0008-idempotency-key-with-attempt.md) |\n",
        encoding="utf-8",
    )
    (root / "docs" / "adr" / "0008-idempotency-key-with-attempt.md").write_text(
        "# ADR-0008\n", encoding="utf-8"
    )
    return root


def test_a_synthetic_tree_renders_end_to_end(tmp_path: Path) -> None:
    root = _synthetic_repo(tmp_path)
    result = render_site(root=root)
    assert result.defects == []
    pages = {page.site_path: page for page in result.pages}
    assert set(pages) == {
        "README.html",
        "docs/README.html",
        "docs/modules/authoring.html",
        "docs/adr/README.html",
        "docs/adr/0008-idempotency-key-with-attempt.html",
        INDEX_SITE_PATH,
        MATRIX_SITE_PATH,
    }
    # The README's citation is a cross-link on its page.
    readme_links = [link for link in result.citations if link.page == "README.html"]
    assert [link.citation for link in readme_links] == ["src/paa/thing.py:1"]
    # The ADR index's own link to the existing ADR body is a site link.
    adr_page = pages["docs/adr/README.html"]
    assert 'href="0008-idempotency-key-with-attempt.html"' in adr_page.html


def test_a_missing_matrix_section_is_a_defect(tmp_path: Path) -> None:
    root = _synthetic_repo(tmp_path)
    (root / "docs" / "modules" / "authoring.md").write_text(
        "# Authoring\n\nNo matrix here.\n", encoding="utf-8"
    )
    result = render_site(root=root)
    assert result.defects == [f"{MATRIX_DOCUMENT} — matrix-section-missing"]
    assert not any(page.kind == KIND_MATRIX for page in result.pages)


def test_a_missing_adr_index_is_a_defect(tmp_path: Path) -> None:
    root = _synthetic_repo(tmp_path)
    (root / "docs" / "adr" / "README.md").unlink()
    result = render_site(root=root)
    assert result.defects == [f"{ADR_INDEX_DOCUMENT} — adr-index-missing"]


def test_extract_matrix_section_slices_to_the_next_heading() -> None:
    document = (
        "# Title\n\n## The protocol compatibility matrix\n\nrow one\n\n"
        "### deeper\n\nrow two\n\n## Next section\n\nafter\n"
    )
    section = extract_matrix_section(document)
    assert section == (
        "## The protocol compatibility matrix\n\nrow one\n\n### deeper\n\nrow two\n"
    )
    assert extract_matrix_section("# No matrix\n") == ""


def test_page_title_falls_back_when_no_heading() -> None:
    assert page_title("# The Title\n", "fallback") == "The Title"
    assert page_title("## Not an h1\n", "fallback") == "fallback"
    assert page_title("no heading at all\n", "fallback") == "fallback"
    assert page_title("# `code` in title\n", "fallback") == "code in title"


def test_every_page_title_names_the_site() -> None:
    """The ``<title>`` carries the site name placeholder, not a hardcode.

    ``{site_name}`` flows from the one constant the nav and the home link
    already read, so the page title cannot drift from the site's own name
    the way a hardcoded "paa" would if the site were ever named otherwise.
    """
    index = next(page for page in _result().pages if page.kind == KIND_INDEX)
    assert f"<title>Index — {layout.SITE_NAME}</title>" in index.html


def test_the_anchor_escapes_its_text_and_takes_the_href_as_given() -> None:
    """The anchor contract's asymmetry is the documented one.

    ``text`` is caller-supplied document data: escaped here, so a title
    with ``&`` or ``<`` renders literally and a call-site escape would
    double-escape. ``href`` is the caller's already-encoded target:
    interpolated verbatim, because escaping it would corrupt the URL.
    """
    element = layout.anchor("a%20b.html?q=1&amp;x", "A & B <tag>")
    assert element == '<a href="a%20b.html?q=1&amp;x">A &amp; B &lt;tag&gt;</a>'


def test_the_index_groups_markup_matches_the_layout_rules() -> None:
    """The index page's nesting keeps the layout's selectors live.

    The corpus groups render as ``<li><section>`` inside
    ``<ul class="index-groups">`` — valid HTML, and the shape the layout's
    ``.index-groups > li`` and ``.index-group-label`` rules were written
    for. A bare ``<section>`` under the ``<ul>`` (the old shape) would
    leave both rules dead.
    """
    index = next(page for page in _result().pages if page.kind == KIND_INDEX)
    assert '<ul class="index-groups"><li><section>' in index.html
    assert '<h2 class="index-group-label" id=' in index.html
    # The CSS rules the shape feeds are present in the stylesheet itself.
    assert ".index-groups > li" in layout._CSS
    assert ".index-group-label" in layout._CSS
