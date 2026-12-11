"""The link layer: what the renderer emits as navigable, and how.

Two kinds of link live in the rendered pages, and each has one owner:

* **markdown links** (``[text](target)``) — retargeted here, at token level,
  after markdown-it-py has parsed the document: a target that resolves to a
  corpus page becomes a site-relative link (fragments preserved — rendered
  headings carry GitHub-style anchors, so a fragment checked by the
  markdown-link lock resolves on the site too); any other in-tree target
  becomes an external link to the file on GitHub. A target that resolves to
  nothing is a defect the render gate fails on — except the ADR index's own
  index-only rows, the one category the markdown-link lock sanctions
  (:data:`paa.docsgraph.INDEX_ONLY_ADR_FILES`, shared data), which are left
  exactly as written. A root-absolute destination — a leading ``/`` — is
  read the way the markdown-link lock reads it: repository-root absolute,
  never a path on the render machine's filesystem. A target that resolves
  *outside the repository* — one with enough ``..`` to climb out, or a
  symlink that leads out — is a defect too (``out-of-tree``), reported
  rather than crashed on, and also left as written.
* **citations** (``path:line``, extracted by :mod:`paa.docsgraph`) — rendered
  as cross-links by :class:`InlineLinker`, which defers to the same scanner
  the conventions lock asserts over: the linker locates occurrences in the
  parsed token stream and consumes their semantics from the scanner's
  output, so the site can never link a citation the lock has not already
  blessed. The accounting is structural, not re-verified: every link
  consumes a scanner-queued reference, every skip answers a scanner verdict
  at the site that records it, and :meth:`InlineLinker.finish` records
  anything the walk never met as the unsanctioned ``graph-gap`` class.

The rewriting happens on the token stream rather than on the markdown text
because code spans can span lines: a text-level replacement would have to
re-derive the exact backtick pairing the parser already knows.

Diagnostics are token-shaped (``no-such-target``), never sentences: the
no-prose boundary the render gate enforces over this package is a shape
rule, and an operator-facing message that reads like prose would fail it.
The message's words belong in a document under ``docs/`` if they need
saying; here they are codes with the data interpolated beside them.
"""

from __future__ import annotations

import posixpath
import re
from collections import deque
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote

from markdown_it.token import Token

from paa import docsgraph

#: Decorations inside a heading that do not belong to its anchor slug, and
#: everything that is not a word character, a space or a hyphen — the set
#: the markdown-link lock's slugger strips. The rule itself lives in
#: :func:`slugify_heading`.
_LINK_IN_HEADING = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_HTML_TAG = re.compile(r"<[^>]+>")
_NON_SLUG = re.compile(r"[^\w\s-]", re.UNICODE)

#: An external destination: a URI scheme, protocol-relative, or mailto.
_EXTERNAL = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.-]*:)?//|^[A-Za-z][A-Za-z0-9+.-]*:")

#: The skip classes the render suite sanctions. The gate does not re-derive
#: skips; the accounting is structural — every skip is recorded at the site
#: that answers the scanner's verdict for that occurrence — and the suite
#: holds the recorded reasons to these classes
#: (``tests/docssite/test_render.py``). A reason outside them fails the
#: suite.
SANCTIONED_SKIPS = frozenset({"embedded", "inside-link", "unresolved", "declined"})

#: The one sanctioned markdown-link skip class (kept apart from the citation
#: skips because it names a link destination, not a citation): the ADR
#: index's own index-only rows, the category the markdown-link lock
#: allowlists from the same shared data.
SANCTIONED_LINK_SKIPS = frozenset({"index-only"})


def slugify_heading(text: str) -> str:
    """The GitHub-style anchor slug for a heading's text.

    Mirrors the markdown-link lock's slug rule character for character: the
    same stripping, the same dropping, the same hyphenation — so a fragment
    the lock verifies against an in-tree heading resolves against the id the
    site renders for it.

    :param text: the heading's raw text.
    :return: the slug.
    """
    text = _LINK_IN_HEADING.sub(r"\1", text)
    text = _HTML_TAG.sub("", text)
    text = text.strip().lower()
    text = _NON_SLUG.sub("", text)
    return re.sub(r"[ \t]", "-", text)


@dataclass(frozen=True)
class CitationLink:
    """One citation the site rendered as a cross-link.

    :param page: the site page the link was emitted on — the source's own
        page, or the generated matrix page for citations inside the matrix
        section (they are attributed to their document but rendered twice).
    :param document: the repo-relative markdown file carrying the citation.
    :param line: the 1-based line the occurrence's paragraph starts at —
        the token stream's map, pointing at the document for the reader.
    :param line_end: the paragraph's last line, 1-based inclusive.
    :param citation: the citation as written (``path:first-last``, or the
        bare ``:first-last`` shorthand).
    :param path: the cited path as the citation graph names it — for a
        continuation, the file the shorthand resolved to in document
        context.
    :param target: the repo-relative file the citation resolved to.
    :param first: the first cited line.
    :param last: the last cited line.
    :param href: the emitted href — site-relative for a corpus page, an
        absolute GitHub line link otherwise.
    :param internal: whether ``href`` points inside the site tree.
    """

    page: str
    document: str
    line: int
    line_end: int
    citation: str
    path: str
    target: str
    first: int
    last: int
    href: str
    internal: bool


@dataclass(frozen=True)
class SkippedCitation:
    """One citation the renderer did not link, and the class of the skip.

    The classes, and what holds each to its word:

    * ``embedded`` — the citation sits inside a code span that says more
      than the citation (``[FACT src/paa/x.py:173]``); rewriting inside
      a literal code span would change what the code says. Recorded in
      :class:`InlineLinker.__init__`, from the scanner's own positions.
    * ``inside-link`` — the citation sits in the text of an existing
      markdown link; an anchor inside an anchor is not HTML the site may
      emit. Recorded at the walk site, and only for an occurrence the walk
      consumed from a scanner-filled queue — the queued reference is
      answered by this skip instead of a link.
    * ``unresolved`` — the citation graph could not resolve the path to
      exactly one file; the conventions lock fails the build on this, and
      the site records the skip rather than rendering a link to nowhere.
    * ``declined`` — the parser offered a bare ``:NNN`` occurrence the
      citation graph declined (a continuation with no resolution context:
      no citation or file-naming heading before it, so ``which file?`` has
      no answer). The scanner never blessed it, so the site renders the
      source text verbatim and records the decline.
    * ``graph-gap`` — renderer drift: the token walk and the scanner
      disagree (an occurrence the walk met that the scanner declined for
      no stated reason, or a scanner reference the walk never reached — a
      citation inside a raw HTML block, for instance). This class is NOT
      sanctioned — the render suite fails on it.

    :param page: the site page the skip was recorded on.
    :param document: the repo-relative markdown file carrying the citation.
    :param line: the 1-based line the occurrence (or its paragraph) starts
        at.
    :param line_end: the occurrence paragraph's last line, 1-based
        inclusive; equal to :attr:`line` for scanner-positioned skips.
    :param citation: the citation as written.
    :param path: the cited path where one is known — empty for a declined
        continuation (the graph declined it before naming a file).
    :param reason: the class of the skip.
    """

    page: str
    document: str
    line: int
    line_end: int
    citation: str
    path: str
    reason: str


@dataclass(frozen=True)
class LinkSkip:
    """One markdown link the renderer did not retarget, and the class.

    :param page: the site page the link was recorded on.
    :param document: the repo-relative markdown file carrying the link.
    :param line: the 1-based line the link's paragraph starts at.
    :param destination: the destination as written.
    :param reason: the class — ``index-only`` is the only sanctioned one.
    """

    page: str
    document: str
    line: int
    destination: str
    reason: str


class InlineLinker:
    """Link the citations and retarget the markdown links of one page.

    One pass over the parsed token stream. Every citation-shaped
    ``code_inline`` or ``text`` fragment becomes an anchor whose semantics —
    which file, which lines — come from :func:`paa.docsgraph.reference_spans`
    run over the same text, so the rendered links and the lock's assertions
    are two views of one scan. A citation the walk cannot or may not link is
    recorded as a skip at the site that answers the scanner's verdict for
    it: links plus skips account for every reference the scanner found —
    the accounting is structural — and the render suite holds every recorded
    reason to the sanctioned classes (:data:`SANCTIONED_SKIPS`).

    :param page: the site path of the page being rendered.
    :param document: the repo-relative path of the markdown being rendered.
    :param text: the markdown the page renders — a whole document or a
        sliced section.
    :param corpus: the repo-relative paths of the corpus's markdown files —
        a citation to one of them links to its rendered page.
    :param root: the repository root.
    :param source_base: the GitHub base URL for external line links.
    :param source_ref: the git ref external links point at.
    """

    def __init__(
        self,
        page: str,
        document: str,
        text: str,
        corpus: frozenset[str],
        root: Path,
        source_base: str,
        source_ref: str,
    ) -> None:
        self._page = page
        self._document = document
        self._corpus = corpus
        self._root = root
        self._source_base = source_base.rstrip("/")
        self._source_ref = source_ref
        self.links: list[CitationLink] = []
        self.skips: list[SkippedCitation] = []
        self.link_skips: list[LinkSkip] = []
        self.defects: list[str] = []
        self._index = docsgraph.build_index(root)
        # The scanner's semantics, in the two shapes the walk consumes:
        # full citations are self-describing, so they queue by their quoted
        # text (a bare-text occurrence and an exact code-span occurrence of
        # the same citation are interchangeable); continuations are not —
        # their file comes from document context, so they queue in scan
        # order with their lines, and the walk meets them by text **and**
        # paragraph range: a same-text shorthand in a different paragraph
        # resolves to a different file, so position is part of the match.
        self._expected: dict[str, deque[tuple[str, int, int]]] = {}
        self._continuations: deque[tuple[str, str, int, int, int]] = deque()
        # The embedded skips, by quoted text: a citation the scanner hosted
        # in a code span that says more is recorded below, once, from the
        # scanner's own positions — and its text is counted here so the
        # walk can recognise an occurrence it nevertheless meets as bare
        # text (the parser cannot always pair the span the scanner saw:
        # a span carried across a table-row boundary never pairs).
        self._embedded_quoted: dict[str, int] = {}
        for citation in docsgraph.reference_spans(text):
            if citation.continuation:
                self._continuations.append(
                    (
                        citation.text,
                        citation.path,
                        citation.first,
                        citation.last,
                        citation.line,
                    )
                )
                continue
            if citation.code_span is not None and self._embedded(
                text, citation.code_span, citation.text, citation.line
            ):
                # Hosted in a code span that says more than the citation:
                # the walk will never meet it as an exact span, so the skip
                # is recorded here, once, from the scanner's own positions.
                self.skips.append(
                    SkippedCitation(
                        page=self._page,
                        document=self._document,
                        line=citation.line,
                        line_end=citation.line,
                        citation=citation.text,
                        path=citation.path,
                        reason="embedded",
                    )
                )
                self._embedded_quoted[citation.text] = (
                    self._embedded_quoted.get(citation.text, 0) + 1
                )
                continue
            self._expected.setdefault(citation.text, deque()).append(
                (citation.path, citation.first, citation.last)
            )

    @staticmethod
    def _embedded(
        text: str, span: tuple[int, int], quoted: str, line: int
    ) -> bool:
        """Whether a hosting code span says more than the citation it hosts.

        :param text: the page's markdown (the span is on :attr:`line`).
        :param span: the hosting span's columns, backticks included.
        :param quoted: the citation as matched.
        :param line: the citation's 1-based line.
        :return: ``True`` when the span content is not the citation alone.
        """
        source_line = text.splitlines()[line - 1]
        return source_line[span[0] + 1 : span[1] - 1].strip() != quoted

    def process(self, tokens: list[Token]) -> None:
        """Process a parsed token stream, in place.

        :param tokens: the tokens of one rendered text.
        """
        for token in tokens:
            if token.type == "inline" and token.children is not None:
                line, line_end = self._map(token)
                self._inline(token.children, line, line_end)

    @staticmethod
    def _map(token: Token) -> tuple[int, int]:
        """The token's 1-based inclusive line range, from its map."""
        if token.map is None:
            return 0, 0
        return token.map[0] + 1, token.map[1]

    def finish(self) -> None:
        """Account for every scanner reference the walk never met.

        A leftover is renderer drift — a citation the scanner found and the
        token walk could not reach — so it is recorded as a ``graph-gap``
        skip, the unsanctioned class the render suite fails on.
        """
        for quoted, queue in self._expected.items():
            for path, _first, _last in queue:
                self.skips.append(
                    SkippedCitation(
                        page=self._page,
                        document=self._document,
                        line=0,
                        line_end=0,
                        citation=quoted,
                        path=path,
                        reason="graph-gap",
                    )
                )
        self._expected = {}
        for quoted, path, _first, _last, _line in self._continuations:
            self.skips.append(
                SkippedCitation(
                    page=self._page,
                    document=self._document,
                    line=0,
                    line_end=0,
                    citation=quoted,
                    path=path,
                    reason="graph-gap",
                )
            )
        self._continuations = deque()

    def _inline(self, children: list[Token], line: int, line_end: int) -> None:
        """Rewrite one inline token list, in place.

        The list is flat: emphasis and links are open/close token pairs
        among the children, so the walk tracks link depth as it goes — a
        citation inside an open link is skipped, because the site may not
        nest anchors.

        :param children: an inline token's children — mutated in place.
        :param line: the paragraph's first line, 1-based.
        :param line_end: the paragraph's last line, 1-based inclusive.
        """
        rewritten: list[Token] = []
        depth = 0
        for token in children:
            if token.type == "link_open":
                depth += 1
                self._retarget(token, line)
                rewritten.append(token)
            elif token.type == "link_close":
                depth = max(0, depth - 1)
                rewritten.append(token)
            elif token.type == "image":
                self._retarget(token, line)
                rewritten.append(token)
            elif token.type == "code_inline":
                rewritten.extend(self._code(token, depth > 0, line, line_end))
            elif token.type == "text":
                rewritten.extend(self._text(token, depth > 0, line, line_end))
            else:
                rewritten.append(token)
        children[:] = rewritten

    def _code(self, token: Token, inside_link: bool, line: int, line_end: int) -> list[Token]:
        """Link a code span's citation, when the span is one citation alone.

        :param token: the ``code_inline`` token.
        :param inside_link: whether the span sits inside an open anchor.
        :param line: the paragraph's first line, 1-based.
        :param line_end: the paragraph's last line, 1-based inclusive.
        :return: the replacement tokens.
        """
        stripped = token.content.strip()
        continuation = docsgraph.continuation_lines(stripped)
        if continuation is not None:
            return self._consume_continuation(stripped, token, inside_link, line, line_end)
        full = docsgraph.full_citation(stripped)
        if full is not None:
            return self._consume_full(stripped, token, inside_link, line, line_end)
        return [token]

    def _text(self, token: Token, inside_link: bool, line: int, line_end: int) -> list[Token]:
        """Link the bare-text citations inside one text token.

        :param token: the ``text`` token.
        :param inside_link: whether the text sits inside an open anchor.
        :param line: the paragraph's first line, 1-based.
        :param line_end: the paragraph's last line, 1-based inclusive.
        :return: the replacement tokens.
        """
        content = token.content
        found = docsgraph.scan_full_citations(content)
        if not found:
            return [token]
        parts: list[Token] = []
        offset = 0
        for start, end, _path, _first, _last in found:
            quoted = content[start:end]
            if offset < start:
                parts.append(Token("text", "", 0, content=content[offset:start]))
            parts.extend(
                self._consume_full(
                    quoted,
                    Token("code_inline", "code", 0, content=quoted),
                    inside_link,
                    line,
                    line_end,
                )
            )
            offset = end
        if offset < len(content):
            parts.append(Token("text", "", 0, content=content[offset:]))
        return parts

    def _consume_full(
        self, quoted: str, token: Token, inside_link: bool, line: int, line_end: int
    ) -> list[Token]:
        """Consume one full-citation occurrence the walk met.

        :param quoted: the citation as written.
        :param token: the token that carries it.
        :param inside_link: whether it sits inside an open anchor.
        :param line: the paragraph's first line, 1-based.
        :param line_end: the paragraph's last line, 1-based inclusive.
        :return: the replacement tokens.
        """
        queue = self._expected.get(quoted)
        if not queue:
            if self._embedded_quoted.get(quoted, 0) > 0:
                # The scanner hosted this citation in a code span that says
                # more than it (the skip is already recorded, once, from
                # the scanner's own positions) — yet the walk met the
                # occurrence as bare text: the parser could not pair the
                # span the scanner paired. A span carried across a block
                # boundary (a table row) is the case the corpus carries:
                # the scanner spans lines; the parser's inline run ends at
                # the cell. The classification stands — the occurrence is
                # code-hosted, not linkable — so it renders exactly as
                # written, the outcome "embedded" promises, and the
                # quota keeps a genuinely unreferenced occurrence a
                # graph-gap still.
                self._embedded_quoted[quoted] -= 1
                return [token]
            self._skip(quoted, "", "graph-gap", line, line_end)
            return [token]
        path, first, last = queue.popleft()
        return self._wrap(quoted, path, first, last, token, inside_link, line, line_end)

    def _consume_continuation(
        self, quoted: str, token: Token, inside_link: bool, line: int, line_end: int
    ) -> list[Token]:
        """Consume one bare ``:NNN`` occurrence the walk met, by position.

        A blessed continuation is matched by its text **and** its
        paragraph's line range — a same-text shorthand in a different
        paragraph resolves to a different file, so position is part of the
        match, and an occurrence the scanner declined (no resolution
        context: no same-line citation, no file-naming heading, no earlier
        citation) never matches. A declined occurrence is rendered as the
        plain text the source already carries and recorded with its lines;
        a blessed occurrence the walk never meets is caught by
        :meth:`finish` as unsanctioned drift.

        :param quoted: the shorthand as written.
        :param token: the token that carries it.
        :param inside_link: whether it sits inside an open anchor.
        :param line: the paragraph's first line, 1-based.
        :param line_end: the paragraph's last line, 1-based inclusive.
        :return: the replacement tokens.
        """
        for index, (text, path, first, last, at) in enumerate(self._continuations):
            if at > line_end:
                break
            if text == quoted and at >= line:
                del self._continuations[index]
                return self._wrap(quoted, path, first, last, token, inside_link, line, line_end)
        self._skip(quoted, "", "declined", line, line_end)
        return [token]

    def _skip(
        self, quoted: str, path: str, reason: str, line: int, line_end: int
    ) -> None:
        """Record one skip from the walk side."""
        self.skips.append(
            SkippedCitation(
                page=self._page,
                document=self._document,
                line=line,
                line_end=line_end,
                citation=quoted,
                path=path,
                reason=reason,
            )
        )

    def _wrap(
        self,
        quoted: str,
        path: str,
        first: int,
        last: int,
        token: Token,
        inside_link: bool,
        line: int,
        line_end: int,
    ) -> list[Token]:
        """Wrap one citation occurrence in the anchor that makes it navigable.

        The resolution is the citation graph's own; a citation the graph
        cannot resolve to exactly one file is skipped as ``unresolved`` —
        the conventions lock fails the build on those, and the site refuses
        to render a link to nowhere. A resolved target is normalised before
        use, and one that escapes the repository tree (the graph returns a
        ``..``-bearing path when the file it names exists) is skipped as
        ``unresolved`` too: the href it would build does not point where the
        citation says, and a silently broken external link is worse than a
        recorded skip.

        :param quoted: the citation as written.
        :param path: the cited path as the graph names it.
        :param first: the first cited line.
        :param last: the last cited line.
        :param token: the token that carries the citation text.
        :param inside_link: whether it sits inside an open anchor.
        :param line: the paragraph's first line, 1-based.
        :param line_end: the paragraph's last line, 1-based inclusive.
        :return: the replacement tokens — the anchor around the original.
        """
        candidates = docsgraph.resolve(path, root=self._root, index=self._index)
        if len(candidates) != 1:
            self._skip(quoted, path, "unresolved", line, line_end)
            return [token]
        if inside_link:
            self._skip(quoted, path, "inside-link", line, line_end)
            return [token]
        # Normalise the resolved candidate: the graph returns a
        # ``..``-bearing path when the file it names exists — including a
        # file *outside* the repository tree. A normalised target that
        # escapes the tree would build an external href whose URL GitHub
        # normalises to a path that does not exist: a silently broken link
        # every gate passes. Refused here instead, as the ``unresolved``
        # skip (a sanctioned class) the site refuses to link on.
        try:
            target = posixpath.normpath(candidates[0].relative_to(self._root).as_posix())
        except ValueError:
            self._skip(quoted, path, "unresolved", line, line_end)
            return [token]
        if target.startswith(("..", "/")):
            self._skip(quoted, path, "unresolved", line, line_end)
            return [token]
        if target in self._corpus:
            href = site_href(site_path_for(target), PurePosixPath(self._page).parent)
            internal = True
        else:
            fragment = f"#L{first}" if first == last else f"#L{first}-L{last}"
            href = f"{self._source_base}/blob/{self._source_ref}/{quote(target)}{fragment}"
            internal = False
        self.links.append(
            CitationLink(
                page=self._page,
                document=self._document,
                line=line,
                line_end=line_end,
                citation=quoted,
                path=path,
                target=target,
                first=first,
                last=last,
                href=href,
                internal=internal,
            )
        )
        return [
            Token(
                "link_open",
                "a",
                1,
                attrs={
                    "href": href,
                    "class": "citation",
                    "title": quoted,
                    "data-citation": quoted,
                    "data-target": target,
                    "data-first": str(first),
                    "data-last": str(last),
                },
            ),
            token,
            Token("link_close", "a", -1),
        ]

    def _retarget(self, token: Token, line: int) -> None:
        """Point one markdown link or image at the right place.

        A relative target that resolves (against the document's directory,
        then the repository root — the markdown-link lock's resolution) to a
        corpus page becomes a link to that page, fragment preserved; any
        other in-tree target becomes an external link to it on GitHub.
        External and pure-fragment destinations are left alone. A target
        that resolves to nothing is a defect — except the ADR index's
        index-only rows, the one category the markdown-link lock sanctions
        from the same shared data, which are left exactly as written: the
        document's own prose says the body is still to be written, and the
        site neither adds nor removes the promise. A root-absolute
        destination — a leading ``/`` — resolves under the repository root
        the way the markdown-link lock resolves it, never against the
        render machine's filesystem. A target that resolves *outside the
        repository* — one with enough ``..`` to climb out, or a symlink
        that leads out — is a defect too, named ``out-of-tree`` rather
        than crashed on: the site has no page for it and GitHub no URL, so
        the destination is left exactly as written.

        :param token: a ``link_open`` or ``image`` token — mutated in place.
        :param line: the link's paragraph first line, 1-based.
        """
        key = "href" if token.type == "link_open" else "src"
        destination = token.attrs.get(key)
        if not isinstance(destination, str) or not destination:
            return
        if _EXTERNAL.match(destination) or destination.startswith("#"):
            return
        # The fragment is split off the *raw* destination, before any
        # percent-decoding — the markdown-link lock's own order
        # (:func:`tests.conventions.test_markdown_links.split_destination`).
        # Decoding first made ``%23`` (a literal ``#`` in a file name) a
        # fragment split: ``C%23.md`` became path ``C`` + fragment ``.md``,
        # a false ``no-such-target`` for a target that exists and that the
        # lock resolves.
        path_part, _, fragment = destination.partition("#")
        resolved = _resolve_target((self._root / self._document).parent, path_part, self._root)
        if resolved is None:
            if self._is_index_only(path_part, fragment):
                self.link_skips.append(
                    LinkSkip(
                        page=self._page,
                        document=self._document,
                        line=line,
                        destination=destination,
                        reason="index-only",
                    )
                )
                return
            self.defects.append(f"{self._document}:{line} {destination} — no-such-target")
            return
        if not resolved.is_relative_to(self._root):
            # The destination resolved, but to something outside the
            # repository the site renders — there is no site page for it
            # and no GitHub URL to send the reader to. The broken link is
            # named like every other; the subpath computation below would
            # otherwise raise, and a render must report, not crash.
            self.defects.append(f"{self._document}:{line} {destination} — out-of-tree")
            return
        relative = resolved.relative_to(self._root).as_posix()
        if relative in self._corpus and resolved.suffix == ".md":
            href = site_href(site_path_for(relative), PurePosixPath(self._page).parent)
            if fragment:
                # The fragment arrives raw; decode it once, then re-encode
                # for the href — the same single decode the lock gives it.
                href = f"{href}#{quote(unquote(fragment))}"
        elif resolved.is_dir():
            href = f"{self._source_base}/tree/{self._source_ref}/{quote(relative)}"
        else:
            href = f"{self._source_base}/blob/{self._source_ref}/{quote(relative)}"
        token.attrs[key] = href

    def _is_index_only(self, path_part: str, fragment: str) -> bool:
        """Whether a missing target is a sanctioned index-only ADR row.

        Mirrors the markdown-link lock's rule exactly, from the same shared
        data: scoped to the ADR index document, bare file names only, no
        fragment. The path part arrives raw (fragment stripped, still
        percent-encoded) and is decoded here — once, like the lock's
        ``_is_allowlisted`` does; comparing an already-decoded path against
        the shared allowlist under a different string than the lock's
        broke the "same rule on both sides" contract.

        :param path_part: the destination's raw path part, fragment
            stripped, still percent-encoded.
        :param fragment: the destination's fragment, when present.
        :return: ``True`` when the missing target is sanctioned.
        """
        if self._document != docsgraph.ADR_INDEX_DOCUMENT or not path_part:
            return False
        if fragment or "/" in path_part:
            return False
        return unquote(path_part) in docsgraph.INDEX_ONLY_ADR_FILES


def _resolve_target(doc_dir: Path, path_part: str, root: Path) -> Path | None:
    """Resolve a link's path part the way the markdown-link lock does.

    A leading ``/`` is repository-root absolute: it is stripped and the
    rest joined to the repository root — one candidate, never the render
    machine's filesystem root, which a bare ``doc_dir / "/x"`` or
    ``root / "/x"`` join would silently name instead (pathlib discards
    everything before an absolute right operand). A relative path keeps
    the documented order: the linking document's directory first, then
    the repository root. The path part arrives raw — fragment stripped,
    still percent-encoded — and is decoded here, once, exactly the lock's
    ``resolve`` (a ``%23`` is a literal ``#`` in a file name, never a
    fragment split). Every candidate is ``resolve()``d before the
    existence check, so ``..``-climbing and symlinked-out destinations
    land on their real location — the one the ``out-of-tree`` guard in
    :meth:`InlineLinker._retarget` sees — and the first existing
    candidate wins.

    :param doc_dir: the directory of the linking document.
    :param path_part: the destination's raw path part, fragment stripped,
        still percent-encoded.
    :param root: the repository root.
    :return: the file or directory the destination names, or ``None``.
    """
    if not path_part:
        return None
    decoded = unquote(path_part)
    if decoded.startswith("/"):
        candidates = [root / decoded[1:]]
    else:
        candidates = [doc_dir / decoded, root / decoded]
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved.exists():
            return resolved
    return None


def site_href(target_page: str, from_dir: PurePosixPath) -> str:
    """The site-relative href of a site page, from a page's directory.

    The canonical relative path: the longest common directory prefix is
    kept, the rest of the linking page's directory is climbed with ``..``,
    and the remainder is the target's path — ``ledger.html`` from a
    sibling, ``../adr/README.html`` from a cousin.

    :param target_page: the target page's site path, e.g.
        ``docs/modules/ledger.html``.
    :param from_dir: the directory of the linking page, e.g.
        ``PurePosixPath("docs/modules")`` — ``PurePosixPath(".")`` for a
        page at the site root.
    :return: the relative href, URL-encoded.
    """
    target = PurePosixPath(target_page)
    common = 0
    for here, there in zip(from_dir.parts, target.parts, strict=False):
        if here != there:
            break
        common += 1
    ups = len(from_dir.parts) - common
    rest = target.parts[common:]
    href = "/".join(("..",) * ups + rest)
    return quote(href, safe="/")


def heading_ids(tokens: list[Token]) -> None:
    """Give every rendered heading a GitHub-style anchor id, in place.

    Repeated headings take the deduplicated forms (``name-1``, ``name-2``),
    the way GitHub and the markdown-link lock both read them. The token
    stream is flat — a heading is an ``heading_open`` token followed by an
    ``inline`` sibling that carries the children — so the id is set on the
    opener from the inline sibling beside it.

    :param tokens: the parsed token stream — mutated in place.
    """
    counts: dict[str, int] = {}
    for index, token in enumerate(tokens):
        if token.type != "heading_open":
            continue
        inline = tokens[index + 1] if index + 1 < len(tokens) else None
        if inline is None or inline.type != "inline" or inline.children is None:
            continue
        text = "".join(
            child.content
            for child in inline.children
            if child.type in ("text", "code_inline")
        )
        slug = slugify_heading(text)
        if not slug:
            continue
        seen = counts.get(slug, 0)
        counts[slug] = seen + 1
        token.attrs["id"] = slug if seen == 0 else f"{slug}-{seen}"


def site_path_for(source: str) -> str:
    """The site path a corpus markdown file renders to.

    The mapping is the identity with the suffix swapped: the in-tree path is
    the site path. A page's address is its document's address — the site is
    a view of the tree, not a reorganisation of it.

    :param source: a repo-relative markdown path.
    :return: the page's site path.
    :raises ValueError: when the source is not a markdown path.
    """
    if not source.endswith(".md"):
        raise ValueError(f"not-a-markdown-source: {source!r}")
    return source[: -len(".md")] + ".html"
