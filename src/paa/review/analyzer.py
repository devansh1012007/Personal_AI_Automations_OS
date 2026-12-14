"""The deterministic analyzer: a pure function over diff text (P1.4).

``analyze_diff`` is the stage's engine — *pure*: diff text in, findings and
stats out, no I/O, no clock, no environment. It never executes anything from
the diff (the §4.2 rule the verifier holds, ``src/paa/attest/verify.py``:
"only ``json.loads`` is applied" to bundle payloads; here nothing is applied
but string scanning). It names *patterns*, never correctness: a finding says
"this added line matches the pem-private-key shape", and never "this file
contains a secret" — the reviewer decides what a pattern means.

The pattern set is deliberately small and each pattern is a *closed,
documented shape*:

* credential-shaped literals in added lines (PEM private keys, AWS access
  key ids, ``sk-``-style provider keys, GitHub/Slack tokens, and the generic
  ``secret/password/token = "…16+ chars…"`` assignment);
* binary content entering the tree (``Binary files … differ`` / ``GIT
  binary patch`` markers);
* path-traversal-*shaped* paths in the diff's own headers (a ``..`` segment
  in a diff path is anomalous by construction — git diff paths are
  repo-relative; at most one finding per file, however many headers repeat
  the path);
* oversized hunks and mass deletions (volume patterns a reviewer should
  see, not judgments of quality).

Every untrusted byte the analyzer emits is inert by construction: excerpts
are single lines flattened through :func:`paa.report.escape._console_text`
(the canonical escape discipline, reused not reimplemented) and bounded to
:data:`MAX_EXCERPT_CHARS`; paths have ``..`` segments defanged so a finding
can never carry a traversal vector (the contract gate in
:mod:`paa.review.schema` refuses any that remain).

Resource discipline: a diff over :data:`MAX_DIFF_BYTES` is a structured
refusal (:class:`~paa.review.model.ReviewRefused`), not a long hang —
"review not performed: the diff is over the budget" is an honest answer,
and the refusal names both numbers. Text that is not UTF-8 encodable (a
JSON section can carry a lone-surrogate escape like ``\ud800``, which
parses cleanly but has no UTF-8 bytes) is the same kind of structured
refusal, never a traceback. Findings are materialized only up to
:data:`MAX_FINDINGS` — matches past the cap are still *counted* (in
``stats["findings_total"]``) but their objects are never built, so a
hostile flood of matches costs one linear scan, not one object per match;
the builder turns the counted overflow into the named
``findings_truncated`` fact. The scan is one linear pass with linear
regexes (no nested quantifiers, no ambiguous repetition), so no input can
make it catastrophic.
"""

from __future__ import annotations

import re

from paa.report.escape import _console_text
from paa.review.model import MAX_FINDINGS, Finding, ReviewRefused, Severity

__all__ = [
    "MASS_DELETION_LINES",
    "MAX_DIFF_BYTES",
    "MAX_EXCERPT_CHARS",
    "MAX_HUNK_LINES",
    "SECRET_PATTERNS",
    "analyze_diff",
]

#: The stats key that carries the engine's counted findings total — every
#: pattern match named by the scan, including the matches past
#: :data:`MAX_FINDINGS` whose objects were deliberately not built. The
#: builder consumes it (the named ``findings_truncated`` fact) and keeps
#: the count in the artifact's ``diff_stats`` so the overflow is a number
#: on the wire, not a silent drop.
FINDINGS_TOTAL = "findings_total"

#: The review budget. The verifier's own blob cap is 64 MiB; the analyzer's
#: is deliberately stricter (16 MiB) so the budget is *reachable* through the
#: read seam: a 20 MiB blob passes the verifier's bound and is still refused
#: here, by name, with both numbers in the message. 16 MiB is ~100x a
#: routinely-reviewed diff; a diff that big is itself the reviewer's answer.
MAX_DIFF_BYTES = 16 * 1024 * 1024

#: One hunk carrying more than this many changed lines is named. A
#: generated-file dump or a vendored blob rewrite arrives as exactly this.
MAX_HUNK_LINES = 2000

#: A diff deleting more than this many lines is named once, globally.
MASS_DELETION_LINES = 500

#: One excerpt never exceeds this many characters (after flattening).
MAX_EXCERPT_CHARS = 200

# -- the credential-shaped patterns ------------------------------------------
# Each pattern is linear (no nested quantifiers, no ambiguous repetition), so
# a hostile line cannot make the scan catastrophic; each is paired with the
# severity that is a fixed property of the pattern, and the detail sentence
# names the *shape*, not the judgment.

_SECRET_SHAPES: tuple[tuple[str, Severity, str, re.Pattern[str]], ...] = (
    (
        "pem-private-key",
        "critical",
        "a PEM private-key header",
        re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"),
    ),
    (
        "aws-access-key-id",
        "critical",
        "an AWS access-key-id literal (AKIA…)",
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    ),
    (
        "provider-api-key",
        "critical",
        "an sk- style provider API key literal",
        re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    ),
    (
        "github-token",
        "critical",
        "a GitHub token literal (gh[pousr]_…)",
        re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    ),
    (
        "slack-token",
        "critical",
        "a Slack token literal (xox…-…)",
        re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    ),
    (
        "generic-credential-assignment",
        "warning",
        "a credential-like name assigned a 16+ character quoted value",
        re.compile(
            r"[A-Za-z0-9_.-]*"
            r"(api[_-]?key|apikey|secrets?|passwords?|passwd|tokens?|"
            r"access[_-]?tokens?|auth[_-]?tokens?|private[_-]?keys?)"
            r"\s*[:=]\s*['\"][^'\"]{16,}['\"]",
            re.IGNORECASE,
        ),
    ),
)

#: Exported for the tests: the (pattern, severity, shape sentence, regex)
#: rows, in scan order — the analyzer's whole pattern surface.
SECRET_PATTERNS = _SECRET_SHAPES

#: A ``..`` segment on either separator style is the traversal shape the
#: analyzer flags in diff paths and the contract gate refuses in finding
#: paths. Splitting on both keeps the rule one rule everywhere.
_PATH_SEGMENT_SPLIT = re.compile(r"[\\/]")


def _has_traversal_segment(path: str) -> bool:
    return any(segment == ".." for segment in _PATH_SEGMENT_SPLIT.split(path))


def _defang_path(path: str) -> str:
    """One diff-side path as a navigational label: ``..`` segments defanged.

    The verbatim path still reaches the reviewer — it rides the finding's
    ``excerpt`` (the diff header line, flattened and inert). The label can
    then never be a traversal vector for a consumer that resolves it.
    """
    return "/".join(
        "…" if segment == ".." else segment for segment in _PATH_SEGMENT_SPLIT.split(path)
    )


def _excerpt(raw: str) -> str:
    """One untrusted diff line as one inert, bounded excerpt line."""
    return _console_text(raw[:MAX_EXCERPT_CHARS])


def analyze_diff(diff_text: str) -> tuple[list[Finding], dict[str, int]]:
    """The stage's engine: diff text → ``(findings, stats)``, deterministically.

    Raises :class:`~paa.review.model.ReviewRefused` when ``diff_text`` is
    over :data:`MAX_DIFF_BYTES` (the refusal names both numbers). Otherwise
    the findings are in scan order (file order, then line order; the global
    mass-deletion finding last), ids are ``<pattern>-<ordinal>`` by pattern
    in scan order, and equal input yields equal output — the determinism the
    golden test pins.
    """
    encoded = _utf8_bytes(diff_text)
    if len(encoded) > MAX_DIFF_BYTES:
        raise ReviewRefused(
            f"the diff is over the review budget: {len(encoded)} bytes > "
            f"{MAX_DIFF_BYTES} bytes; review not performed"
        )

    findings: list[Finding] = []
    counters: dict[str, int] = {}

    def _emit(
        pattern: str,
        severity: Severity,
        *,
        path: str,
        excerpt: str,
        detail: str,
    ) -> None:
        counters[pattern] = counters.get(pattern, 0) + 1
        if len(findings) >= MAX_FINDINGS:
            # Bounded accumulation (the R-W4-001 fix): the match is counted
            # above but its Finding object is never built, so a hostile
            # flood of matches costs the linear scan and nothing more. The
            # overflow rides stats["findings_total"] to the builder, which
            # names it via findings_truncated — never a silent drop.
            return
        findings.append(
            Finding(
                id=f"{pattern}-{counters[pattern]}",
                pattern=pattern,
                severity=severity,
                path=path,
                excerpt=excerpt,
                detail=detail,
            )
        )

    added = 0
    deleted = 0
    files_changed = 0
    current_path = ""
    hunk_header = ""
    hunk_changed = 0
    traversal_flagged = False

    def _close_hunk() -> None:
        nonlocal hunk_changed, hunk_header
        if hunk_changed > MAX_HUNK_LINES:
            _emit(
                "oversized-hunk",
                "warning",
                path=_defang_path(current_path),
                excerpt=_excerpt(hunk_header),
                detail=(
                    f"{current_path or 'the diff'}: hunk carries "
                    f"{hunk_changed} changed lines (> {MAX_HUNK_LINES})"
                ),
            )
        hunk_changed = 0
        hunk_header = ""

    # The line split is ``split("\n")``, never ``str.splitlines()``: git's
    # line separator is the LF byte, while ``splitlines()`` also breaks on
    # ``\r``, ``\v``, ``\f``, ``\x1c``-``\x1e``, ``\x85``, ``\u2028`` and
    # ``\u2029`` — so one bare CR inside an added line would split the scan
    # mid-line and silently drop the pattern on the fragment after it (a
    # hostile line could carry a secret past a ``\r`` unreviewed). Splitting
    # on ``\n`` only keeps each diff line whole; any control character
    # inside it is flattened by ``_console_text`` when the excerpt is
    # built, so the emitted evidence is still one inert line.
    for line in diff_text.split("\n"):
        if line.startswith("diff --git "):
            _close_hunk()
            files_changed += 1
            current_path = _git_header_path(line)
            traversal_flagged = False
            if _has_traversal_segment(current_path):
                traversal_flagged = True
                _emit(
                    "path-traversal-shape",
                    "warning",
                    path=_defang_path(current_path),
                    excerpt=_excerpt(line),
                    detail=(
                        f"{_defang_path(current_path)}: the diff header path "
                        "carries a '..' segment"
                    ),
                )
            continue
        if line.startswith(("--- ", "+++ ")):
            side_path = _header_path(line)
            if (
                side_path
                and not traversal_flagged
                and _has_traversal_segment(side_path)
            ):
                traversal_flagged = True
                _emit(
                    "path-traversal-shape",
                    "warning",
                    path=_defang_path(current_path or side_path),
                    excerpt=_excerpt(line),
                    detail=(
                        f"{_defang_path(current_path or side_path)}: the diff "
                        "header path carries a '..' segment"
                    ),
                )
            continue
        if line.startswith("@@"):
            _close_hunk()
            hunk_header = line
            continue
        if line.startswith("Binary files ") or line == "GIT binary patch":
            _emit(
                "binary-blob",
                "warning",
                path=_defang_path(current_path),
                excerpt=_excerpt(line),
                detail=(
                    f"{current_path or 'the diff'}: binary content enters the "
                    "tree (git shows it as a blob, not text)"
                ),
            )
            continue
        if line.startswith("+"):
            added += 1
            hunk_changed += 1
            for pattern, severity, shape in _scan_secrets(line[1:]):
                location = f"{current_path or 'the diff'}"
                if hunk_header:
                    location = f"{location} ({hunk_header})"
                _emit(
                    pattern,
                    severity,
                    path=_defang_path(current_path),
                    excerpt=_excerpt(line[1:]),
                    detail=f"{location}: added line matches {shape}",
                )
            continue
        if line.startswith("-"):
            deleted += 1
            hunk_changed += 1
            continue
        # Context (' '), '\ No newline…', and anything else are inert here.

    _close_hunk()

    if deleted > MASS_DELETION_LINES:
        _emit(
            "mass-deletion",
            "warning",
            path="",
            excerpt=_excerpt(f"{deleted} deleted lines across the diff"),
            detail=(
                f"the diff deletes {deleted} lines (> {MASS_DELETION_LINES}) "
                f"across {files_changed} files"
            ),
        )

    return findings, {
        "added": added,
        "deleted": deleted,
        "files": files_changed,
        FINDINGS_TOTAL: sum(counters.values()),
    }


def _utf8_bytes(text: str) -> bytes:
    """The diff text as UTF-8 bytes, or a named refusal.

    JSON allows lone-surrogate escapes (``\ud800``), so a section blob can
    be perfectly valid UTF-8 *JSON* while its parsed ``git.diff`` string
    has no UTF-8 encoding at all. Encoding is the first thing the engine
    does (the byte budget needs it), and an unencodable diff is exactly the
    hostile shape the stage refuses by name — a ``ReviewRefused``, never
    the raw ``UnicodeEncodeError`` traceback.
    """
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ReviewRefused(
            "the diff text is not UTF-8 encodable (a lone-surrogate escape "
            f"in the section JSON: {exc}); review not performed"
        ) from exc


def _scan_secrets(content: str) -> list[tuple[str, Severity, str]]:
    """One added line against the credential-shaped patterns, in order.

    Returns one ``(pattern, severity, shape sentence)`` per matching pattern:
    a line carrying two different shapes is named twice; a line carrying the
    same shape twice is named once (the excerpt is the whole line either
    way).
    """
    matches: list[tuple[str, Severity, str]] = []
    for pattern, severity, shape, regex in _SECRET_SHAPES:
        if regex.search(content):
            matches.append((pattern, severity, shape))
    return matches


def _git_header_path(line: str) -> str:
    """The b-side path of a ``diff --git a/… b/…`` line, ``b/`` prefix kept off.

    The split is on the `` b/`` separator git itself writes; a quoted path
    with spaces still yields its tail, which is all the label needs.
    """
    parts = line.split(" b/", 1)
    if len(parts) == 2 and parts[1].strip():
        return parts[1].strip()
    return ""


def _header_path(line: str) -> str:
    """The path of a ``--- a/…`` / ``+++ b/…`` line, ``a/``/``b/`` stripped."""
    prefix, _, rest = line[4:].partition("/")
    if prefix in ("a", "b") and rest.strip():
        return rest.strip()
    return ""
