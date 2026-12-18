"""The dev extra's ruff floor covers every version-sensitive ignored selector.

Ledger row 77 (w3_a38). The lint config's ``ignore`` list carries
``ASYNC240``, and the dev extra's ruff pin used to read ``ruff>=0.8`` —
a floor the selector predates (ASYNC240 landed in ruff 0.14, the fact the
comment above the landed pin states). An environment resolving ruff into
[0.8, 0.14) could not *parse* the config at all — "Unknown rule selector:
'ASYNC240'" — so the lint gate hard-failed before it linted anything.

The fix pins the floor at ``ruff>=0.14`` with the reasoning as a comment
above the pin. Nothing joined the two halves, though: the pin and the
selector sit ~90 lines apart in ``pyproject.toml``, and neither an edit
that lowers the floor (a "ruff is fine on 0.9 now" tidy-up) nor one that
adds a selector newer than the floor re-raises the coupling. This file is
that lock: **the dev extra's ruff floor must be at least the introduction
version of every ignored selector the floor table below carries**, and the
table itself must stay in sync with the live ignore list — a selector the
config stops ignoring must be removed from the table deliberately, never
left as a dead row. A new version-sensitive selector must be added there;
the docstring comment in ``pyproject.toml`` travels with the pin for the
same reason.

Fail-before discipline: with the floor restored to the pre-fix
``ruff>=0.8``, the floor assertion fails; with the landed ``ruff>=0.14``
it passes. The comment-adjacency assertion pins the *documented* contract
(a cheap doc-reference check): the pin's justification must stay readable
where the pin is.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PYPROJECT = REPO_ROOT / "pyproject.toml"

#: The ruff release each version-sensitive ignored selector first shipped in.
#: ASYNC240 (blocking-path-call-in-async-function) landed in ruff 0.14.0 —
#: the fact the comment above the dev extra's pin states. Every entry here
#: must still be present in the live ``ignore`` list (the sync assertion
#: below), and the dev extra's ruff floor must be at least each version.
SELECTOR_INTRODUCED_IN: dict[str, tuple[int, int]] = {
    "ASYNC240": (0, 14),
}


def _ruff_floor() -> tuple[int, int]:
    """The dev extra's ruff floor, parsed from ``pyproject.toml``.

    Refuses to guess: a specifier this parser does not understand (a range,
    a wildcard, an exclusion) fails loudly with the text it choked on, so a
    future re-spelling updates this test rather than silently exempting the
    floor from the invariant.
    """
    with PYPROJECT.open("rb") as handle:
        raw = tomllib.load(handle)
    dev = raw["project"]["optional-dependencies"]["dev"]
    pins = [
        entry
        for entry in dev
        if re.split(r"[>=<~!;\[]", str(entry), maxsplit=1)[0].strip() == "ruff"
    ]
    assert pins, "pyproject.toml's dev extra carries no ruff dependency"
    assert len(pins) == 1, f"the dev extra pins ruff more than once: {pins}"
    pin = str(pins[0])
    specifier = pin[len("ruff") :].strip()
    match = re.fullmatch(r">=\s*(\d+)\.(\d+)(?:\.(\d+))?", specifier)
    assert match is not None, (
        f"the ruff pin {pin!r} is not a plain floor (>=major.minor); update "
        "this test's parser rather than leaving the floor unpinned"
    )
    return (int(match.group(1)), int(match.group(2)))


def test_the_ruff_floor_covers_its_ignored_selectors() -> None:
    """Every version-sensitive ignored selector predates the dev extra's floor.

    A floor below a selector's introduction re-creates the row-77 failure:
    an environment resolving ruff below the selector's introduction cannot
    parse the lint config at all, so the gate dies before linting.
    """
    floor = _ruff_floor()
    for selector, introduced in SELECTOR_INTRODUCED_IN.items():
        assert floor >= introduced, (
            f"the dev extra's ruff floor {floor} predates {selector} "
            f"(introduced in {introduced}): an environment resolving ruff "
            "below the selector's introduction fails to parse the lint "
            "config instead of linting — raise the floor or drop the "
            "selector deliberately"
        )


def test_the_floor_table_stays_in_sync_with_the_ignore_list() -> None:
    """A selector the config stops ignoring must leave the table deliberately.

    A dead row would keep pinning a floor for a selector nobody ignores —
    friction with no payoff — and, worse, let the table rot into decoration
    nobody reads. The sync check keeps the table exactly the set of
    version-sensitive selectors the live config actually ignores.
    """
    with PYPROJECT.open("rb") as handle:
        raw = tomllib.load(handle)
    ignored = raw["tool"]["ruff"]["lint"]["ignore"]
    stale = sorted(set(SELECTOR_INTRODUCED_IN) - set(ignored))
    assert stale == [], (
        f"selector(s) {stale} are no longer in ruff's ignore list; remove "
        "them from SELECTOR_INTRODUCED_IN so the table stays the honest map "
        "of version-sensitive selectors"
    )


def test_the_pin_comment_travels_with_the_floor() -> None:
    """The pin's justification (which selector forced the floor) stays adjacent.

    The floor number alone reads as superstition; the comment above it names
    the selector that forces it, so the next edit that wants a lower floor
    meets the reasoning before it meets this test.
    """
    text = PYPROJECT.read_text(encoding="utf-8")
    pin_match = re.search(r'^\s*"ruff>=[\d.]+",\s*$', text, re.MULTILINE)
    assert pin_match is not None, "the dev extra's ruff pin line vanished"
    block_above = "\n".join(text[: pin_match.start()].splitlines()[-10:])
    assert "ASYNC240" in block_above, (
        "the comment naming the selector that forces the ruff floor no "
        "longer sits above the pin; the floor reads as superstition without it"
    )
