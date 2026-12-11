"""The renderer: the in-tree markdown corpus as HTML pages, verbatim.

The site is a *view* — every sentence on a rendered page comes from the
in-tree documents, rendered by markdown-it-py with two site-only additions:
citations become cross-links (:mod:`paa.docssite.links`), and the document's
own markdown links are retargeted at the page they name. The pages the
roadmap names as the site's justification are generated from the corpus
itself: the compatibility matrix is the matrix section of
``docs/modules/authoring.md`` rendered as its own page, and the ADR index is
``docs/adr/README.md``'s own index table rendered as its page.

Generated pages: ``index.html`` (the corpus grouped by directory) and
``compatibility-matrix.html``. Every other page mirrors its source's
repository-relative path with the suffix swapped (``docs/modules/ledger.md``
renders at ``docs/modules/ledger.html``) — the site is a view of the tree,
not a reorganisation of it.

Determinism is a gate requirement, not a nicety: the render gate diffs two
renders, so every list is sorted and nothing carries a timestamp.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from markdown_it import MarkdownIt

from paa import docsgraph
from paa.docssite import layout
from paa.docssite.links import (
    CitationLink,
    InlineLinker,
    LinkSkip,
    SkippedCitation,
    heading_ids,
    site_href,
    site_path_for,
)

#: The GitHub repository the external links point at by default.
DEFAULT_SOURCE_BASE = "https://github.com/devansh1012007/Personal_AI_Automations_OS"

#: The git ref external links point at by default.
DEFAULT_SOURCE_REF = "main"

#: A fenced code block. An ATX-heading-shaped line inside an open fence is
#: the fence's content, not a heading — the same rule the citation graph
#: walks by (:data:`paa.docsgraph._FENCE`).
_FENCE = re.compile(r"^\s*(?:```|~~~)")

#: The document that carries the protocol compatibility matrix, and the
#: heading of the section the matrix page renders.
MATRIX_DOCUMENT = "docs/modules/authoring.md"
MATRIX_HEADING = "## The protocol compatibility matrix"

#: The document whose own index table is the ADR index — shared data from
#: the citation graph (:data:`paa.docsgraph.ADR_INDEX_DOCUMENT`), which the
#: markdown-link lock allowlists against too.
ADR_INDEX_DOCUMENT = docsgraph.ADR_INDEX_DOCUMENT

#: The generated pages' site paths.
INDEX_SITE_PATH = "index.html"
MATRIX_SITE_PATH = "compatibility-matrix.html"

#: The page kinds a rendered site carries.
KIND_DOC = "doc"
KIND_MATRIX = "matrix"
KIND_INDEX = "index"


@dataclass(frozen=True)
class RenderOptions:
    """What the renderer may be configured to vary — nothing about content.

    :param source_base: the GitHub base URL for external line links.
    :param source_ref: the git ref external links point at.
    """

    source_base: str = DEFAULT_SOURCE_BASE
    source_ref: str = DEFAULT_SOURCE_REF


@dataclass(frozen=True)
class Page:
    """One rendered page.

    :param site_path: the page's path in the site tree.
    :param title: the page title — the source document's own first heading,
        or a layout label for the generated pages.
    :param source: the repo-relative markdown the page renders; the empty
        string for the generated index.
    :param kind: :data:`KIND_DOC`, :data:`KIND_MATRIX` or :data:`KIND_INDEX`.
    :param html: the full HTML document.
    """

    site_path: str
    title: str
    source: str
    kind: str
    html: str


@dataclass(frozen=True)
class RenderResult:
    """Everything one render produced, in memory.

    :param pages: the rendered pages, sorted by site path.
    :param citations: every citation link the site emitted.
    :param skips: every citation the renderer did not link, with the class
        of the skip — the render suite holds these to the sanctioned classes
        (:data:`paa.docssite.links.SANCTIONED_SKIPS`); the accounting that
        keeps the classes honest is structural, in :mod:`paa.docssite.links`.
    :param link_skips: every markdown link the renderer did not retarget,
        with the class — the ADR index's sanctioned index-only rows.
    :param defects: things the renderer could not do — a markdown link that
        resolves to nothing, a missing matrix section. The gate fails on
        these.
    :param corpus: the repo-relative markdown paths the site rendered.
    """

    pages: list[Page]
    citations: list[CitationLink]
    skips: list[SkippedCitation]
    link_skips: list[LinkSkip]
    defects: list[str]
    corpus: frozenset[str]


@dataclass(frozen=True)
class _NavEntry:
    """One navigation anchor: a label and where it points.

    :param label: the anchor text — a layout label or a corpus-derived name.
    :param target_page: the target page's site path.
    :param fragment: an optional ``#fragment`` on the target page.
    """

    label: str
    target_page: str
    fragment: str = ""


def extract_matrix_section(text: str) -> str:
    """The compatibility matrix section, sliced out of its document.

    The slice runs from the matrix heading to the next heading of the same
    or a higher level — the section the document itself dedicates to the
    matrix, verbatim. The render gate re-runs this same function when it
    re-derives what the matrix page should have rendered.

    :param text: ``docs/modules/authoring.md``'s text.
    :return: the section's markdown, or the empty string when the document
        does not carry the heading (a defect the gate reports).
    """
    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        if line.strip() == MATRIX_HEADING:
            start = index
            break
    if start is None:
        return ""
    # The next heading ends the section — but an ATX-heading-shaped line
    # inside an open fence is the fence's content, not a heading. Ending
    # the slice there cut the section mid-fence, and the matrix page then
    # rendered the rest of the section inside an unterminated code block,
    # silently dropping its prose from the page. Fence state is tracked
    # exactly as the citation graph tracks it.
    end = len(lines)
    in_fence = False
    for index in range(start + 1, len(lines)):
        if _FENCE.match(lines[index]):
            in_fence = not in_fence
        elif not in_fence and re.match(r"^#{1,2} ", lines[index]):
            end = index
            break
    return "\n".join(lines[start:end]).rstrip() + "\n"


def page_title(text: str, fallback: str) -> str:
    """A document's page title: its own first ``#`` heading, or a fallback.

    Backticks do not travel into a title; the text between them does.

    :param text: the document's markdown.
    :param fallback: the title when the document carries no heading.
    :return: the title text.
    """
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip().replace("`", "").strip()
    return fallback


def _section_label(group: str) -> str:
    """The index-group label for a directory group.

    :param group: the group's key — ``""`` for the root files,
        ``docs`` for the tree's loose documentation, ``docs/modules`` for a
        documentation section.
    :return: the label the index page renders for the group.
    """
    if group == "":
        return layout.LABEL_ROOT_FILES
    return group.removeprefix("docs/")


def _group_for(source: str) -> str:
    """The index-group key a corpus document belongs to.

    :param source: a repo-relative markdown path.
    :return: the parent directory's repo-relative path (``""`` for the root
        files).
    """
    parent = PurePosixPath(source).parent.as_posix()
    return "" if parent == "." else parent


def _group_fragment(label: str) -> str:
    """The anchor fragment for one index-group label.

    The same derivation the index page's section ids use, so a navigation
    anchor and the section it names cannot drift apart.

    :param label: the group's label.
    :return: the fragment — word characters and hyphens, lowercased.
    """
    return re.sub(r"[^\w-]", "", label.replace(" ", "-")).lower()


def _nav_entries(groups: list[str]) -> list[_NavEntry]:
    """The site-wide navigation: the generated pages, then every group.

    :param groups: the sorted group keys present in the corpus.
    :return: the navigation entries, in display order.
    """
    entries = [
        _NavEntry(layout.LABEL_INDEX, INDEX_SITE_PATH),
        _NavEntry(layout.LABEL_MATRIX, MATRIX_SITE_PATH),
        _NavEntry(layout.LABEL_ADR_INDEX, site_path_for(ADR_INDEX_DOCUMENT)),
    ]
    entries.extend(
        _NavEntry(
            _section_label(group),
            INDEX_SITE_PATH,
            fragment=_group_fragment(_section_label(group)),
        )
        for group in groups
    )
    return entries


def _nav_html(entries: list[_NavEntry], from_dir: PurePosixPath) -> str:
    """The rendered navigation anchors, relative to one page.

    :param entries: the site-wide navigation entries.
    :param from_dir: the directory of the page being rendered.
    :return: the concatenated ``<a>`` elements.
    """
    parts = []
    for entry in entries:
        href = site_href(entry.target_page, from_dir)
        if entry.fragment:
            href = f"{href}#{entry.fragment}"
        parts.append(layout.anchor(href, entry.label))
    return "".join(parts)


def _source_link(source: str, options: RenderOptions) -> str:
    """The per-page anchor to the page's in-tree source file on GitHub.

    :param source: the page's repo-relative markdown source.
    :param options: the render options (the external base and ref).
    :return: the rendered anchor, or the empty string for generated pages.
    """
    if not source:
        return ""
    base = options.source_base.rstrip("/")
    href = f"{base}/blob/{options.source_ref}/{quote(source)}"
    return layout.anchor(href, layout.LABEL_SOURCE, css_class="source-link")


def _markdown() -> MarkdownIt:
    """The markdown engine: CommonMark plus the tables the corpus is full of.

    Linkify stays off — it is a separate package, and the corpus carries no
    bare URLs that need it.
    """
    return MarkdownIt("commonmark").enable("table").enable("strikethrough")


def _render_document(
    md: MarkdownIt,
    document: str,
    text: str,
    site_path: str,
    kind: str,
    fallback_title: str,
    corpus: frozenset[str],
    root: Path,
    options: RenderOptions,
    nav: list[_NavEntry],
) -> tuple[Page, InlineLinker]:
    """Render one document to one page.

    :param md: the markdown engine.
    :param document: the repo-relative markdown source (the page's provenance
        and the citation graph's key, also for a sliced section).
    :param text: the markdown the page renders — a whole document, or the
        matrix section.
    :param site_path: the page's site path.
    :param kind: the page kind.
    :param fallback_title: the title when the text carries no heading.
    :param corpus: the corpus's repo-relative markdown paths.
    :param root: the repository root.
    :param options: the render options.
    :param nav: the site-wide navigation entries.
    :return: the page and its linker (for the render result's accounting).
    """
    tokens = md.parse(text)
    linker = InlineLinker(
        site_path,
        document,
        text,
        corpus,
        root,
        options.source_base,
        options.source_ref,
    )
    linker.process(tokens)
    linker.finish()
    heading_ids(tokens)
    body = md.renderer.render(tokens, md.options, {})
    title = page_title(text, fallback_title)
    page_dir = PurePosixPath(site_path).parent
    home = site_href(INDEX_SITE_PATH, page_dir)
    html_document = layout.page(
        title=html.escape(title),
        body=body,
        nav_links=_nav_html(nav, page_dir),
        home=home,
        source_link=_source_link(document, options),
    )
    page = Page(
        site_path=site_path,
        title=title,
        source=document,
        kind=kind,
        html=html_document,
    )
    return page, linker


def _render_index(
    corpus: list[str],
    sources: dict[str, str],
    nav: list[_NavEntry],
) -> Page:
    """Render the generated index page: the corpus grouped by directory.

    :param corpus: the corpus's repo-relative markdown paths, sorted.
    :param sources: the corpus's texts, keyed by repo-relative path.
    :param nav: the site-wide navigation entries.
    :return: the index page.
    """
    groups: dict[str, list[str]] = {}
    for source in corpus:
        groups.setdefault(_group_for(source), []).append(source)
    titles = {source: page_title(sources[source], source) for source in corpus}
    sections = []
    for group in sorted(groups):
        label = _section_label(group)
        fragment = _group_fragment(label)
        items = []
        for source in groups[group]:
            href = site_href(site_path_for(source), PurePosixPath(INDEX_SITE_PATH).parent)
            text = html.escape(titles[source])
            items.append(f'<li><a href="{href}">{text}</a></li>')
        sections.append(
            f'<li><section><h2 class="index-group-label" id="{fragment}">'
            f"{html.escape(label)}</h2>"
            f'<ul class="index-pages">{"".join(items)}</ul></section></li>'
        )
    body = f'<ul class="index-groups">{"".join(sections)}</ul>'
    html_document = layout.page(
        title=html.escape(layout.LABEL_INDEX),
        body=body,
        nav_links=_nav_html(nav, PurePosixPath(INDEX_SITE_PATH).parent),
        home=INDEX_SITE_PATH,
        source_link="",
    )
    return Page(
        site_path=INDEX_SITE_PATH,
        title=layout.LABEL_INDEX,
        source="",
        kind=KIND_INDEX,
        html=html_document,
    )


_ROOT = docsgraph.REPO_ROOT


def render_site(root: Path = _ROOT, options: RenderOptions | None = None) -> RenderResult:
    """Render the whole in-scope corpus to pages, in memory.

    :param root: the repository root to render from.
    :param options: the render options; defaults when omitted.
    :return: the render result — pages, emitted citation links, skips and
        defects, and the corpus that was rendered.
    """
    if options is None:
        options = RenderOptions()
    corpus_files = docsgraph.scope_files(root)
    corpus_list = sorted(
        path.relative_to(root).as_posix() for path in corpus_files
    )
    corpus = frozenset(corpus_list)
    md = _markdown()

    sources: dict[str, str] = {
        source: (root / source).read_text(encoding="utf-8") for source in corpus_list
    }

    groups = sorted({_group_for(source) for source in corpus_list})
    nav = _nav_entries(groups)

    pages: list[Page] = []
    citations: list[CitationLink] = []
    skips: list[SkippedCitation] = []
    link_skips: list[LinkSkip] = []
    defects: list[str] = []

    for source in corpus_list:
        page, linker = _render_document(
            md,
            source,
            sources[source],
            site_path_for(source),
            KIND_DOC,
            PurePosixPath(source).stem,
            corpus,
            root,
            options,
            nav,
        )
        pages.append(page)
        citations.extend(linker.links)
        skips.extend(linker.skips)
        link_skips.extend(linker.link_skips)
        defects.extend(linker.defects)

    if MATRIX_DOCUMENT not in sources:
        defects.append(f"{MATRIX_DOCUMENT} — matrix-document-missing")
    else:
        section = extract_matrix_section(sources[MATRIX_DOCUMENT])
        if not section:
            defects.append(f"{MATRIX_DOCUMENT} — matrix-section-missing")
        else:
            page, linker = _render_document(
                md,
                MATRIX_DOCUMENT,
                section,
                MATRIX_SITE_PATH,
                KIND_MATRIX,
                layout.LABEL_MATRIX,
                corpus,
                root,
                options,
                nav,
            )
            pages.append(page)
            citations.extend(linker.links)
            skips.extend(linker.skips)
            link_skips.extend(linker.link_skips)
            defects.extend(linker.defects)

    if ADR_INDEX_DOCUMENT not in corpus:
        defects.append(f"{ADR_INDEX_DOCUMENT} — adr-index-missing")

    pages.append(_render_index(corpus_list, sources, nav))

    pages.sort(key=lambda page: page.site_path)
    return RenderResult(
        pages=pages,
        citations=citations,
        skips=skips,
        link_skips=link_skips,
        defects=defects,
        corpus=corpus,
    )


def write_site(result: RenderResult, out: Path) -> None:
    """Write a render result's pages to a directory tree.

    :param result: the render result.
    :param out: the output directory; created when absent.
    """
    for page in result.pages:
        target = out / page.site_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(page.html, encoding="utf-8")
