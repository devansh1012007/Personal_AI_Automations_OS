"""The render gate — the same checks the suite runs, callable as a door.

The polish roadmap (§3) calls for "a CI gate renders and diffs". The suite
implements it as tests; this module is the same truth as a function, so
``python -m paa.docssite --check`` and the tests cannot drift apart — the
tests import :func:`run_gates` too, and one implementation answers both.

The four checks, each returning its evidence line:

1. **defects** — the renderer reports what it could not do (a markdown link
   that resolves to nothing, a missing matrix section); any defect refuses.
2. **determinism** — two renders must produce identical trees; a generator
   with nondeterministic output cannot be gated by diff, which is the whole
   point of the diff half of "renders and diffs".
3. **citation links** — every citation link the site emitted must hold:
   internal links point at rendered pages, external links are exact
   line-anchored URLs under the configured base.
4. **the no-prose boundary** — the layout module's own string literals are
   walked and any sentence-shaped one refuses; the site's fixed text comes
   from that module alone (the render tests assert the drawn-from part).

Honest limits of check 4, stated rather than papered: it walks only
:mod:`paa.docssite.layout`'s module-level constants (the one module that
owns fixed text); it cannot catch a three-word fragment, prose smuggled
into an HTML comment, or a "sentence" written without sentence punctuation
— it catches the natural ways prose appears, not all conceivable ones.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from paa.docssite import layout
from paa.docssite.render import RenderOptions, RenderResult, render_site

#: The longest run of plain words a label may carry before it reads as a
#: sentence. "Compatibility matrix" is two words; four is already a phrase
#: with a verb's cadence. Chosen for the labels this file actually carries,
#: which top out at two.
_MAX_WORD_RUN = 3

#: Sentence-final punctuation followed by more text on the same line — the
#: shape of a second sentence. CSS selectors (``.nav {``) put the period at
#: a line start, never mid-line after a word, so the pattern does not fire
#: on the stylesheet.
_SENTENCE_BREAK = re.compile(r"[a-z]>?\. [A-Z]")

_WORD_RUN = re.compile(r"[A-Za-z]{2,}(?: [A-Za-z]{2,}){" + str(_MAX_WORD_RUN) + r",}")


def _layout_assignments(tree: ast.Module) -> list[tuple[int, ast.expr]]:
    """The value expression of every module-level assignment, with its line.

    Docstrings are not assignments and never enter this list; only the
    strings a page can reach are held to the no-prose rule. Both consumers
    (:func:`_layout_literals`, :func:`_uninspected_layout_strings`) walk
    this one list, so the walked set and the refused set partition it and
    nothing module-level can fall between them.
    """
    assignments: list[tuple[int, ast.expr]] = []
    for node in tree.body:  # module level only: the fixed text is module constants
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        value = node.value
        if value is None:  # an AnnAssign without a value binds nothing
            continue
        assignments.append((node.lineno, value))
    return assignments


def _layout_literals() -> list[tuple[int, str]]:
    """Every module-level string constant in :mod:`paa.docssite.layout`.

    Docstrings are excluded — the module's own documentation is allowed to
    be prose; only the strings that reach a rendered page are held to the
    no-prose rule. An f-string (``ast.JoinedStr``) is walked as the join of
    its literal parts — the interpolated values are runtime data, not fixed
    text — and a string-bearing assignment the walk cannot see is refused
    separately by :func:`_uninspected_layout_strings`.
    """
    tree = ast.parse(Path(layout.__file__).read_text(encoding="utf-8"))
    literals: list[tuple[int, str]] = []
    for lineno, value in _layout_assignments(tree):
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            literals.append((lineno, value.value))
        elif isinstance(value, ast.JoinedStr):
            literals.append(
                (
                    lineno,
                    "".join(
                        part.value
                        for part in value.values
                        if isinstance(part, ast.Constant) and isinstance(part.value, str)
                    ),
                )
            )
    return literals


def _uninspected_layout_strings() -> list[str]:
    """Evidence lines for string-bearing layout.py assignments the walk missed.

    The literal walk inspects plain string constants and f-strings bound at
    module level. Any *other* module-level assignment that carries string
    data — a tuple or dict of labels, a concatenation, a call, a non-``Name``
    target — would bypass the boundary silently, so gate 4 refuses it with
    a named evidence line instead of skipping it.
    """
    tree = ast.parse(Path(layout.__file__).read_text(encoding="utf-8"))
    uninspected: list[str] = []
    for lineno, value in _layout_assignments(tree):
        if isinstance(value, (ast.Constant, ast.JoinedStr)):
            continue  # the literal walk saw this one
        if any(
            (isinstance(node, ast.Constant) and isinstance(node.value, str))
            or isinstance(node, ast.JoinedStr)
            for node in ast.walk(value)
        ):
            uninspected.append(f"layout.py:{lineno} (uninspected string assignment)")
    return uninspected


def _sentence_shaped(text: str) -> str | None:
    """Why ``text`` reads as a sentence, or ``None`` if it does not.

    Two shapes, either enough to refuse: a long plain-word run (natural
    language), or sentence punctuation mid-string (a second sentence
    following a first).
    """
    run = _WORD_RUN.search(text)
    if run is not None:
        return f"word run {run.group(0)!r}"
    if _SENTENCE_BREAK.search(text) is not None:
        return "sentence punctuation"
    return None


def _resolve_internal(href: str, from_page: str) -> str | None:
    """Resolve a page-relative internal href to its site path, or ``None``.

    The same walk the crosslink suite performs — mirrored here so the door
    and the suite cannot disagree about what "resolves" means. An href that
    climbs past the site root resolves to ``None`` — the caller refuses
    with named evidence instead of crashing on a bare ``IndexError`` — and
    a leading-``/`` href is site-root absolute: it resolves from the site
    root explicitly, never against the linking page.
    """
    from urllib.parse import unquote

    base = PurePosixPath(".") if href.startswith("/") else PurePosixPath(from_page).parent
    parts = list(base.parts)
    for segment in href.split("/"):
        if segment == "..":
            if not parts:
                return None
            parts.pop()
        elif segment in (".", ""):
            continue
        else:
            parts.append(unquote(segment))
    return "/".join(parts)


def _citation_links_hold(result: RenderResult, options: RenderOptions) -> list[str]:
    """Every citation-link refusal the site's own links produce.

    The external half is held to its documented contract *exactly*: the
    href must equal the URL the renderer was configured to build for the
    cited lines — under ``options.source_base``/``source_ref``, with the
    exact ``#L`` anchor (single line, or ``#Lfirst-Llast``) — the same
    recomputation the crosslink suite asserts. A substring probe for
    ``#L`` fails open on every other kind of renderer regression
    (mistargeted path, wrong base or ref, ``#L0``, ``tree/`` vs ``blob/``)
    while still reporting "N links hold".
    """
    broken: list[str] = []
    page_paths = {p.site_path for p in result.pages}
    base = options.source_base.rstrip("/")
    ref = options.source_ref
    for link in result.citations:
        if link.internal:
            resolved = _resolve_internal(link.href, link.page)
            if resolved is None:
                broken.append(f"{link.page}: {link.href} climbs past the site root")
            elif resolved not in page_paths:
                broken.append(
                    f"{link.page}: internal citation link {link.href} resolves nowhere"
                )
            continue
        if link.first == link.last:
            expected = f"{base}/blob/{ref}/{quote(link.target)}#L{link.first}"
        else:
            expected = (
                f"{base}/blob/{ref}/{quote(link.target)}#L{link.first}-L{link.last}"
            )
        if link.href != expected:
            broken.append(
                f"external citation link is not the exact line-anchored URL "
                f"under {base}/blob/{ref}: {link.href}"
            )
    return broken


def run_gates(
    root: Path | None = None,
    options: RenderOptions | None = None,
) -> tuple[bool, list[str]]:
    """Run the four render gates; ``(held, report_lines)``.

    :param root: the repository root to render from (the real tree when
        omitted — the door and the suite both want the real tree).
    :param options: render options; defaults when omitted.
    :return: whether every gate held, and one evidence line per gate.
    """
    lines: list[str] = []
    held = True

    def record(name: str, ok: bool, evidence: str) -> None:
        nonlocal held
        held = held and ok
        lines.append(f"[{'PASS' if ok else 'FAIL'}] {name}: {evidence}")

    render_root = root
    if render_root is not None:
        first = render_site(root=render_root, options=options)
        second = render_site(root=render_root, options=options)
    else:
        first = render_site(options=options)
        second = render_site(options=options)

    record(
        "defects",
        not first.defects,
        "none" if not first.defects else "; ".join(first.defects[:5]),
    )

    same_pages = [(p.site_path, p.html) for p in first.pages] == [
        (p.site_path, p.html) for p in second.pages
    ]
    record(
        "determinism",
        same_pages,
        f"{len(first.pages)} pages identical across two renders"
        if same_pages
        else "two renders differ",
    )

    broken_links = _citation_links_hold(
        first, options if options is not None else RenderOptions()
    )
    record(
        "citation-links",
        not broken_links,
        f"{len(first.citations)} links hold" if not broken_links else "; ".join(broken_links[:5]),
    )

    prose: list[str] = []
    for lineno, text in _layout_literals():
        why = _sentence_shaped(text)
        if why is not None:
            prose.append(f"layout.py:{lineno} ({why})")
    prose.extend(_uninspected_layout_strings())
    record(
        "no-prose",
        not prose,
        "layout literals are labels and markup"
        if not prose
        else "; ".join(prose[:5]),
    )

    return held, lines
