"""The citation graph: every ``path:line`` reference in the docs, as data.

A ``path:line`` reference in a document is a **promise to a reader**: *"go
there and this is what you will find."* This module extracts those promises
from the tree's markdown and resolves them against the tree — the graph the
conventions lock (:mod:`tests.conventions.test_docs_references`) asserts
over, and the graph the docs site renders as cross-links. One implementation,
two consumers: the lock and the site must never disagree about what a
citation is, or the site would render links the lock never blessed.

The extraction rules (scope, exclusions, resolution order) are documented in
the lock's own file; they are restated here only where the code needs them
beside it.

Scope
-----

In scope: every markdown file under ``docs/``, plus ``README.md`` and
``AGENTS.md`` at the repository root. Out of scope, with the reason carried
in :data:`EXCLUDED_DIRECTORIES`: ``docs/agent-ops/`` (the run trail — a
reference in it was true when written and is allowed to have rotted) and
``docs/plans/`` (dated proposals discuss references as findings rather than
citing them).

Resolution
----------

A cited path is resolved against the repository root, in this order:

1. a path **containing a slash** is repository-relative (``src/paa/x.py``,
   ``tests/conventions/y.py``, ``docs/z.md``);
2. a path **containing a slash** that does not resolve at the root is also
   tried under ``src/paa/`` — the docs' standing shorthand for "a module in
   the package" (``ledger/store.py``, ``cli/main.py``);
3. a path **without a slash** is a file name: the root of the repository
   first (``README.md``, ``pyproject.toml``), and otherwise the unique file
   in the tree with that name. The "unique" is the point: a bare ``base.py``
   names eight files in this tree, and a reference that names eight possible
   files names no file at all.

Positioned citations
--------------------

:func:`find_references` returns what the lock asserts over — plain tuples.
:func:`reference_spans` returns the same citations with their character
spans and their enclosing code spans; the docs site consumes those to turn
each citation into a link at the exact place it was written.
``find_references`` is a thin wrapper over ``reference_spans`` so the two
views cannot drift: there is one scanner, not two.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

#: The repository root. Every cited path is resolved against it. Derived
#: from this file's own location (the editable install keeps ``src/paa``
#: inside the tree) rather than from the working directory, so the graph is
#: the same from wherever a consumer starts.
REPO_ROOT = Path(__file__).resolve().parents[2]

#: The directories whose markdown the graph covers, repository-relative.
SCOPE_DIRECTORIES: tuple[str, ...] = ("docs",)

#: The individual markdown files the graph covers, repository-relative.
SCOPE_FILES: tuple[str, ...] = ("README.md", "AGENTS.md")

#: Directories excluded from the scope, and the reason for each exclusion.
#:
#: The reason is part of the rule: an exclusion without one is a hole, and a
#: hole in the graph is where the next stale reference goes to hide. Every
#: exclusion is a *category* of document, not a document that happened to
#: fail.
EXCLUDED_DIRECTORIES: dict[str, str] = {
    "docs/agent-ops": (
        "the run trail — a record of what a run found, not a description of "
        "the tree; a reference in it was true when it was written and is allowed to "
        "have rotted since, and a run-scoped report is 'a directory the next run "
        "will not read'"
    ),
    "docs/plans": (
        "dated proposals — a plan discusses references as findings rather than "
        "citing them (this task's own plan quotes 'cli/main.py:208' and "
        "'daemon.py:61' as the blank-line references it found), and a plan "
        "belongs to the run that wrote it"
    ),
}

#: Directories that are never part of the tree the graph reasons about: build
#: artefacts, caches and version-control metadata. A file in one of them is
#: not something a document can point a reader at.
IGNORED_DIRECTORIES: frozenset[str] = frozenset(
    {
        ".git",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".venv",
        "__pycache__",
        "node_modules",
    }
)

#: The ADR index document — the one whose own index table is the ADR index
#: the docs site renders as a page. Shared data, not a site-layer fact: the
#: markdown-link lock allowlists its index-only rows against it too.
ADR_INDEX_DOCUMENT = "docs/adr/README.md"

#: The ADR index rows whose record body is not yet written. Every one names
#: a file the index itself says does not exist yet — the document's own text
#: (``docs/adr/README.md``:74-81) states that a row is a claim that a
#: decision was taken, not that a document exists, and that the body is
#: still to be written. A link from the index to one of these names is a
#: sanctioned reference to a file that is expected to be absent; a link to
#: any other missing file, or from any other document, is a defect.
#:
#: The markdown-link lock asserts over this set (every name is missing on
#: disk and linked from the index) and the docs site declines to retarget
#: it — one implementation, two consumers, the same rule on both sides.
INDEX_ONLY_ADR_FILES: frozenset[str] = frozenset(
    {
        "0001-sqlite-over-postgres.md",
        "0002-embedded-vector-store.md",
        "0003-graph-engine.md",
        "0004-content-addressed-cold-lake.md",
        "0005-durable-queue-over-redis.md",
        "0006-sandbox-without-gvisor.md",
        "0007-model-provider-abstraction.md",
        "0009-peak-rss-not-integral.md",
        "0011-optional-router.md",
        "0012-attention-score-division.md",
        "0013-hybrid-retrieval-decay.md",
        "0014-memory-domains-consolidated.md",
        "0016-friction-score-denominator.md",
        "0017-meta-learning-what-is-real.md",
        "0018-mediated-delegation.md",
    }
)

#: A ``path:line`` reference: a file path, a colon, and a line or a line
#: range. The path must carry a **file extension**, and the extension must be
#: alphabetic — a numeric one is a port or a version, not a file
#: (``127.0.0.1:8787``, ``qwen2.5:3``).
_REFERENCE = re.compile(
    r"(?P<path>(?:[A-Za-z0-9_.\-]+/)*[A-Za-z0-9_.\-]+\.[A-Za-z0-9_]+)"
    r":(?P<first>\d+)(?:\s*-\s*(?P<last>\d+))?"
)

#: A fenced code block. Its contents are examples, not citations — a shell
#: snippet in a document contains plenty of colons and numbers.
_FENCE = re.compile(r"^\s*(?:```|~~~)")

#: A heading. A heading that names a file scopes the citations under it: the
#: bare ``:NNN`` shorthand means a line in *that* file.
_HEADING = re.compile(r"^\s*#{1,6}\s")

#: A backtick — the delimiter of an inline code span. Spans pair the way
#: the parser pairs them (see :func:`reference_spans`): a backtick may
#: close a span that opened on an earlier line, because a code span in
#: CommonMark may cross a soft line break.
_TICK = re.compile(r"`")

#: A **continuation**: a bare ``:NNN`` that names a line in the file the
#: surrounding citation named — the shorthand the module documents use for
#: "the same file, further down". The colon must not follow a path character,
#: or it would be the line half of a full citation.
_CONTINUATION = re.compile(r"^:(?P<first>\d+)(?:\s*-\s*(?P<last>\d+))?$")

#: A backticked token that names a file: a path with an alphabetic extension,
#: and not a directory (``src/paa/agents/`` is a package, not a file).
_FILE_NAME = re.compile(
    r"^(?P<path>(?:[A-Za-z0-9_.\-]+/)*[A-Za-z0-9_.\-]+\.[A-Za-z0-9_]+)$"
)


@dataclass(frozen=True)
class Reference:
    """One citation found in a document.

    :param document: the markdown file the citation is in, repository-relative.
    :param document_line: the 1-based line of the markdown that carries it.
    :param path: the cited path. For a full citation, exactly as written; for
        a continuation, the file the shorthand resolved to.
    :param first: the first cited line.
    :param last: the last cited line — equal to :attr:`first` for a single line.
    :param continuation: whether the citation is the bare ``:NNN`` shorthand.
    """

    document: str
    document_line: int
    path: str
    first: int
    last: int
    continuation: bool = False

    @property
    def quoted(self) -> str:
        """The citation as a reader would write it: ``path:first``."""
        if self.continuation:
            if self.last == self.first:
                return f":{self.first}"
            return f":{self.first}-{self.last}"
        if self.last == self.first:
            return f"{self.path}:{self.first}"
        return f"{self.path}:{self.first}-{self.last}"


@dataclass(frozen=True)
class Citation:
    """One citation occurrence, with where it sits in its document's text.

    :func:`find_references` answers *what* the citations are; this answers
    *where they are* — the character span on the line, the text as matched,
    and the code span that hosts it, if any. The docs site consumes these to
    rewrite each citation into a link at the exact place it was written.

    :param line: the 1-based line of the document carrying the citation.
    :param start: the column the citation text starts at, 0-based.
    :param end: the column the citation text ends at, exclusive.
    :param text: the citation as matched (``path:first-last`` for a full
        citation, ``:first-last`` for a continuation).
    :param path: the cited path. For a full citation, exactly as written;
        for a continuation, the file the shorthand resolved to.
    :param first: the first cited line.
    :param last: the last cited line — equal to :attr:`first` for a single line.
    :param continuation: whether the citation is the bare ``:NNN`` shorthand.
    :param code_span: the ``(start, end)`` columns of the inline code span
        hosting the citation, **backticks included**, when the citation sits
        inside one on the same line — ``None`` for a bare-text citation. A
        hosting span whose content says more than the citation (``[FACT
        src/paa/x.py:173]``) still carries the span; whether that counts as
        linkable is the consumer's policy, not the graph's.
    """

    line: int
    start: int
    end: int
    text: str
    path: str
    first: int
    last: int
    continuation: bool = False
    code_span: tuple[int, int] | None = None


def _is_excluded(relative: str) -> bool:
    """Whether a repository-relative path is inside an excluded directory."""
    return any(
        relative == excluded or relative.startswith(f"{excluded}/")
        for excluded in EXCLUDED_DIRECTORIES
    )


def scope_files(root: Path = REPO_ROOT) -> list[Path]:
    """Every markdown file in the graph's scope, in a stable order.

    :param root: the repository root to scan.
    :return: the files, sorted by their repository-relative path.
    """
    found: list[Path] = []
    for directory in SCOPE_DIRECTORIES:
        base = root / directory
        if not base.is_dir():
            continue
        for path in base.rglob("*.md"):
            relative = path.relative_to(root).as_posix()
            if _is_excluded(relative):
                continue
            found.append(path)
    for name in SCOPE_FILES:
        path = root / name
        if path.is_file():
            found.append(path)
    return sorted(found, key=lambda p: p.relative_to(root).as_posix())


def reference_spans(text: str) -> list[Citation]:
    """Extract every citation from a document's text, with its position.

    Fenced code blocks are skipped: a shell snippet contains colons and
    numbers that are not citations.

    Inline code spans pair the way a CommonMark parser pairs them — a
    backtick may close a span that opened on an earlier line (``​`required_permissions =``
    across a soft break), so a shorthand that lives in the second half of
    such a span is extracted exactly when a reader's renderer would show
    it as code. The pairing resets at blank lines and fences, where a
    block boundary makes a carried backtick literal again; a span carried
    across a tighter block boundary (two adjacent list items) would pair
    one span too many — an approximation, measured invisible on this
    corpus (zero continuation differences against the parser over every
    in-scope document when it was adopted).

    The bare ``:NNN`` shorthand is extracted too, and resolved to the file it
    refers to. The resolution is the one a reader uses:

    1. a full citation **on the same line** wins;
    2. otherwise the file named by the **nearest preceding heading** that
       names one — a module document's ``### `orchestrator.py` — Chief
       Orchestrator`` scopes every shorthand under it;
    3. otherwise the **most recent full citation** earlier in the document.

    :param text: the document's text.
    :return: the citations in document order — full citations on a line
        first, then that line's continuations — each carrying its character
        span and hosting code span.
    """
    found: list[Citation] = []
    in_fence = False
    span_open = False
    section_path = ""
    carried_path = ""
    for number, line in enumerate(text.splitlines(), 1):
        if _FENCE.match(line):
            in_fence = not in_fence
            span_open = False
            continue
        if in_fence:
            continue
        if not line.strip():
            span_open = False
            continue
        spans: list[tuple[int, int]] = []
        carried_spans: list[tuple[int, int]] = []
        open_start: int | None = None
        closing_carried = span_open
        for tick in _TICK.finditer(line):
            if closing_carried:
                # This backtick closes a span that opened on an earlier
                # line. The text before it on this line is that span's
                # second half — a reader's renderer shows it as code — so
                # it registers as this line's portion of the carried span:
                # columns [0, tick.end()), closing backtick included (there
                # is no opening backtick on this line to include). Without
                # this registration a shorthand living in the second half
                # would be silently dropped, contradicting the contract the
                # docstring states.
                carried_spans.append((0, tick.end()))
                closing_carried = False
                continue
            if open_start is None:
                open_start = tick.start()
            else:
                spans.append((open_start, tick.end()))
                open_start = None
        span_open = open_start is not None
        is_heading = bool(_HEADING.match(line))
        line_path = ""
        heading_path = ""
        for match in _REFERENCE.finditer(line):
            extension = match.group("path").rsplit(".", 1)[-1]
            if not extension.isalpha():
                continue
            first = int(match.group("first"))
            last = int(match.group("last")) if match.group("last") else first
            found.append(
                Citation(
                    line=number,
                    start=match.start(),
                    end=match.end(),
                    text=match.group(0),
                    path=match.group("path"),
                    first=first,
                    last=last,
                    continuation=False,
                    code_span=_hosting_span(match.start(), match.end(), spans + carried_spans),
                )
            )
            line_path = match.group("path")
            carried_path = match.group("path")
        if is_heading:
            heading_path = line_path
            if not heading_path:
                for start, end in spans:
                    text_in_span = line[start + 1 : end - 1].strip()
                    if _FILE_NAME.match(text_in_span):
                        heading_path = text_in_span
                        break
                for start, end in carried_spans:
                    text_in_span = line[start : end - 1].strip()
                    if _FILE_NAME.match(text_in_span):
                        heading_path = text_in_span
                        break
            if heading_path:
                section_path = heading_path
        # Document order, left to right: a carried span always starts at
        # column 0, so a stable sort on the start column interleaves it
        # correctly with the line's same-line spans (a same-line span can
        # never share column 0 — the first tick of the line was consumed
        # closing the carried span).
        line_spans = sorted(
            [*((False, span) for span in spans), *((True, span) for span in carried_spans)],
            key=lambda item: item[1][0],
        )
        for carried, (start, end) in line_spans:
            # A same-line span's content starts after its opening
            # backtick; a carried span's opening backtick was on an
            # earlier line, so its on-line content begins at the span's
            # own start.
            text_in_span = line[start : end - 1] if carried else line[start + 1 : end - 1]
            shorthand = _CONTINUATION.match(text_in_span.strip())
            if shorthand is None:
                continue
            resolved = line_path or section_path or carried_path
            if not resolved:
                continue
            first = int(shorthand.group("first"))
            last = int(shorthand.group("last")) if shorthand.group("last") else first
            found.append(
                Citation(
                    line=number,
                    start=start,
                    end=end,
                    text=shorthand.group(0),
                    path=resolved,
                    first=first,
                    last=last,
                    continuation=True,
                    code_span=(start, end),
                )
            )
    return found


def _hosting_span(
    start: int, end: int, spans: list[tuple[int, int]]
) -> tuple[int, int] | None:
    """The code span hosting a citation, when there is one on the same line.

    :param start: the column the citation starts at.
    :param end: the column the citation ends at, exclusive.
    :param spans: the ``(start, end)`` pairs of the line's code spans,
        backticks included.
    :return: the hosting span, backticks included, or ``None`` when the
        citation sits in no code span on its line. The span is reported as a
        fact; whether its content is the citation alone is for the consumer
        to decide.
    """
    for span_start, span_end in spans:
        if span_start <= start and end <= span_end:
            return (span_start, span_end)
    return None


def find_references(text: str) -> list[tuple[int, str, int, int, bool]]:
    """Extract every ``path:line`` reference from a document's text.

    A thin wrapper over :func:`reference_spans` — one scanner, two views —
    so the tuples the lock asserts over and the positioned citations the
    site renders can never disagree.

    :param text: the document's text.
    :return: a list of ``(line number, path, first line, last line, is
        continuation)`` tuples, where a continuation's path is the file it
        resolved to.
    """
    return [
        (citation.line, citation.path, citation.first, citation.last, citation.continuation)
        for citation in reference_spans(text)
    ]


def full_citation(text: str) -> tuple[str, int, int] | None:
    """Parse ``text`` as one exact full citation.

    :param text: a candidate, stripped — typically an inline code span's
        content.
    :return: ``(path, first, last)``, or ``None`` when the text is not
        exactly a ``path:line`` citation (the extension rule included: a
        numeric extension is a port or a version, not a file).
    """
    match = _REFERENCE.fullmatch(text)
    if match is None:
        return None
    if not match.group("path").rsplit(".", 1)[-1].isalpha():
        return None
    first = int(match.group("first"))
    last = int(match.group("last")) if match.group("last") else first
    return match.group("path"), first, last


def continuation_lines(text: str) -> tuple[int, int] | None:
    """Parse ``text`` as one exact bare ``:NNN`` continuation.

    :param text: a candidate, stripped.
    :return: ``(first, last)``, or ``None`` when the text is not exactly the
        shorthand.
    """
    match = _CONTINUATION.fullmatch(text)
    if match is None:
        return None
    first = int(match.group("first"))
    last = int(match.group("last")) if match.group("last") else first
    return first, last


def scan_full_citations(text: str) -> list[tuple[int, int, str, int, int]]:
    """Every full citation in ``text``, with its span.

    :param text: the text to scan — typically one inline text token's
        content, not a whole document (fences and headings are not handled
        here; :func:`reference_spans` is the document-level scanner).
    :return: ``(start, end, path, first, last)`` tuples in text order.
    """
    found: list[tuple[int, int, str, int, int]] = []
    for match in _REFERENCE.finditer(text):
        if not match.group("path").rsplit(".", 1)[-1].isalpha():
            continue
        first = int(match.group("first"))
        last = int(match.group("last")) if match.group("last") else first
        found.append((match.start(), match.end(), match.group("path"), first, last))
    return found


def build_index(root: Path = REPO_ROOT) -> dict[str, list[Path]]:
    """Map every file name in the tree to the files that carry it.

    The result is cached: the graph resolves a thousand references, and
    walking the tree once per reference would be slow for no reason.

    :param root: the repository root to walk.
    :return: a mapping of file name to the files with that name.
    """
    return _build_index(str(root))


@lru_cache(maxsize=4)
def _build_index(root: str) -> dict[str, list[Path]]:
    index: dict[str, list[Path]] = {}
    base = Path(root)
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(base)
        if relative.parts[0] in IGNORED_DIRECTORIES:
            continue
        if any(part in IGNORED_DIRECTORIES for part in relative.parts):
            continue
        index.setdefault(path.name, []).append(path)
    return index


@lru_cache(maxsize=4096)
def _file_lines(path: str) -> tuple[str, ...]:
    """The lines of a file, read once and kept.

    :param path: the file to read.
    :return: the file's lines, as a tuple.
    """
    return tuple(Path(path).read_text(encoding="utf-8", errors="replace").splitlines())


def resolve(
    path: str,
    root: Path = REPO_ROOT,
    index: dict[str, list[Path]] | None = None,
) -> list[Path]:
    """Resolve a cited path to the files it could name.

    An empty list means *no such file*. More than one means the reference
    does not name a file a reader can find.

    :param path: the cited path, exactly as written.
    :param root: the repository root to resolve against.
    :param index: the file-name index; built on demand when omitted.
    :return: the candidate files, in resolution order.
    """
    if index is None:
        index = build_index(root)
    if "/" in path:
        for prefix in ("", "src/paa"):
            candidate = root / prefix / path if prefix else root / path
            if candidate.exists():
                return [candidate]
        return []
    at_root = root / path
    if at_root.exists():
        return [at_root]
    return [found for found in index.get(path, []) if found.parent != root]


def _line_text(path: Path, number: int) -> str:
    """The text of a 1-based line, or the empty string when out of range."""
    lines = _file_lines(str(path))
    if number < 1 or number > len(lines):
        return ""
    return lines[number - 1]


def check_reference(
    reference: Reference,
    root: Path = REPO_ROOT,
    index: dict[str, list[Path]] | None = None,
) -> str | None:
    """Check one reference against the tree.

    :param reference: the citation to check.
    :param root: the repository root to resolve against.
    :param index: the file-name index; built on demand when omitted.
    :return: a description of the defect, or ``None`` when the reference holds.
    """
    candidates = resolve(reference.path, root=root, index=index)
    if not candidates:
        return (
            f"{reference.document}:{reference.document_line}: "
            f"{reference.quoted!r} — no such file in the repository"
        )
    if len(candidates) > 1:
        names = ", ".join(
            candidate.relative_to(root).as_posix() for candidate in candidates
        )
        return (
            f"{reference.document}:{reference.document_line}: "
            f"{reference.quoted!r} — the name is ambiguous; it could be {names}"
        )
    target = candidates[0]
    total = len(_file_lines(str(target)))
    if reference.first < 1 or reference.first > total or reference.last > total:
        # ``:0`` is out of range, not "blank" — a zero-based citation names
        # no line this file can have, and saying so keeps the defect honest.
        return (
            f"{reference.document}:{reference.document_line}: "
            f"{reference.quoted!r} — {target.relative_to(root).as_posix()} has "
            f"{total} lines"
        )
    if reference.first > reference.last:
        return (
            f"{reference.document}:{reference.document_line}: "
            f"{reference.quoted!r} — the line range is inverted (no line can "
            f"be both line {reference.first} and line {reference.last})"
        )
    if not _line_text(target, reference.first).strip():
        return (
            f"{reference.document}:{reference.document_line}: "
            f"{reference.quoted!r} — the cited line of "
            f"{target.relative_to(root).as_posix()} is blank"
        )
    return None


def all_references(root: Path = REPO_ROOT) -> list[Reference]:
    """Every reference in the graph's scope.

    :param root: the repository root to scan.
    :return: the references, in document and line order.
    """
    build_index(root)
    found: list[Reference] = []
    for document in scope_files(root):
        relative = document.relative_to(root).as_posix()
        text = document.read_text(encoding="utf-8")
        for number, path, first, last, continuation in find_references(text):
            found.append(
                Reference(
                    document=relative,
                    document_line=number,
                    path=path,
                    first=first,
                    last=last,
                    continuation=continuation,
                )
            )
    return found
