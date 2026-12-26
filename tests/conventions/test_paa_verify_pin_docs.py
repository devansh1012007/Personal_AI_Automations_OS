"""The paa-verify pin doc-contract: the README's default is the manifest's.

Issue #269. The composite action's README documented ``paa_pin``'s default as
the movable ``v4.2.0`` tag while ``action.yml`` — the manifest a consumer
actually installs from when the input is omitted — defaults to the immutable
commit digest ``75de5d641595d24dae74d772cdff961c5bb9d528`` (P4-1's
hardening, the stronger pin the action's own tag-vs-digest note names). The
split is silent: a README default that disagrees with the manifest reads
exactly like an agreeing one, and the reader it misleads is precisely the one
reviewing supply-chain provenance or deciding whether to override the pin.

The lock: parse the README inputs-table row for ``paa_pin`` and the
manifest's ``paa_pin`` ``default:`` line with the same no-yaml structural
grep ``tests/ci/test_workflow_shape.py`` set for these files (pyproject pins
no yaml library), then assert the two are byte-equal. The two workflow-side
defaults join the contract — ``bundle-verify.yml``'s ``workflow_dispatch``
input default and its uses-call fallback (the value an omitted pin takes on
``pull_request``, where dispatch inputs do not exist) — making the issue's
closing clause mechanical: a future default change must move the README, the
manifest and the workflow together, never leave the contract split.

The lock is deliberately shape-agnostic (a tag default moved through all four
places together passes it): whether the default must stay a 40-hex digest is
the *shape* lock's question, held where it already lives —
``tests/ci/test_workflow_shape.py::TestThePins``. This file owns only the
equality the issue filed.

Fail-before discipline: the README-vs-manifest equality failed against the
pre-fix tree (documented ``v4.2.0`` vs the manifest digest) [RAN: pytest
tests/conventions/test_paa_verify_pin_docs.py → 1 failed before the README
row edit, all green after]. The synthetic directions below prove the parsers
cannot rot into a vacuous pass: the pre-fix drift, an absent row, an absent
``default:`` line and an absent fallback each fail the lock by name rather
than lazily comparing ``None``.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ACTION = REPO_ROOT / ".github" / "actions" / "paa-verify" / "action.yml"
ACTION_README = REPO_ROOT / ".github" / "actions" / "paa-verify" / "README.md"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "bundle-verify.yml"

# The README inputs-table row: ``| `paa_pin` | `default` | meaning |``. The
# default cell is the first backticked span after the input-name cell.
_README_ROW = re.compile(r"^\|\s*`paa_pin`\s*\|\s*`([^`]*)`\s*\|", re.M)

# The manifest's input default — the house pattern
# (tests/ci/test_workflow_shape.py::TestThePins): a two-space ``paa_pin:``
# key, then the first exactly-four-space ``default: "…"`` line in its block.
_ACTION_DEFAULT = re.compile(r'^  paa_pin:\n(?:.*\n)*?    default: "([^"]+)"$', re.M)

# bundle-verify.yml's workflow_dispatch input default — the same shape the
# strict lock pins (TestTheStrictDefaultIsFailClosed), at dispatch depth.
_DISPATCH_DEFAULT = re.compile(r'^      paa_pin:\n(?:.*\n)*?        default: "([^"]+)"$', re.M)

# The uses-call fallback ``paa_pin: ${{ inputs.paa_pin || '…' }}`` — the
# effective default on pull_request, where the dispatch input does not exist.
_FALLBACK = re.compile(r"paa_pin: \$\{\{ inputs\.paa_pin \|\| '([^']+)' \}\}")


def _readme_documented_pin(text: str) -> str | None:
    """The default cell of the README inputs-table row for ``paa_pin``."""
    match = _README_ROW.search(text)
    return match.group(1) if match else None


def _manifest_default_pin(text: str) -> str | None:
    """The ``default:`` value of the manifest's ``paa_pin`` input."""
    match = _ACTION_DEFAULT.search(text)
    return match.group(1) if match else None


def _dispatch_default_pin(text: str) -> str | None:
    """The ``default:`` value of bundle-verify.yml's dispatch ``paa_pin``."""
    match = _DISPATCH_DEFAULT.search(text)
    return match.group(1) if match else None


def _fallback_pin(text: str) -> str | None:
    """The pin the uses-call falls back to when the input is omitted."""
    match = _FALLBACK.search(text)
    return match.group(1) if match else None


class TestTheDocumentedPinIsTheManifestPin:
    """The four places the default lives must name the same pin (issue #269)."""

    def test_the_readme_row_states_the_manifest_default(self):
        documented = _readme_documented_pin(ACTION_README.read_text(encoding="utf-8"))
        manifest = _manifest_default_pin(ACTION.read_text(encoding="utf-8"))
        assert documented is not None, (
            ".github/actions/paa-verify/README.md lost its paa_pin inputs-table "
            "row — the documented-default contract can no longer be checked"
        )
        assert manifest is not None, (
            ".github/actions/paa-verify/action.yml lost its paa_pin default: "
            "line — the documented-default contract can no longer be checked"
        )
        assert documented == manifest, (
            f".github/actions/paa-verify/README.md documents paa_pin default "
            f"{documented!r} but action.yml sets {manifest!r}: a consumer that "
            "omits the input installs the MANIFEST default, so the README must "
            "state exactly that (issue #269)"
        )

    def test_the_dispatch_input_default_matches_the_manifest(self):
        # The issue's closing clause, made mechanical: the manifest default
        # and the workflow's dispatch default move together, never split.
        manifest = _manifest_default_pin(ACTION.read_text(encoding="utf-8"))
        dispatch = _dispatch_default_pin(WORKFLOW.read_text(encoding="utf-8"))
        assert manifest is not None and dispatch is not None, (
            "a paa_pin default went missing from action.yml or from "
            "bundle-verify.yml's workflow_dispatch inputs"
        )
        assert dispatch == manifest, (
            f"bundle-verify.yml dispatch default {dispatch!r} disagrees with "
            f"the action manifest default {manifest!r} — move them together"
        )

    def test_the_uses_call_fallback_matches_the_manifest(self):
        # On pull_request the dispatch input does not exist, so the fallback
        # literal is the default an omitted pin actually takes there.
        manifest = _manifest_default_pin(ACTION.read_text(encoding="utf-8"))
        fallback = _fallback_pin(WORKFLOW.read_text(encoding="utf-8"))
        assert manifest is not None and fallback is not None, (
            "the paa_pin uses-call fallback went missing from bundle-verify.yml"
        )
        assert fallback == manifest, (
            f"bundle-verify.yml fallback {fallback!r} disagrees with the "
            f"action manifest default {manifest!r} — move them together"
        )


class TestTheLockFailsWhenItMust:
    """Synthetic directions: drift and absence each fail, never pass lazily."""

    def test_the_pre_fix_drift_is_detected(self):
        # The pre-fix shape verbatim (issue #269 evidence): a v4.2.0 README
        # row against the digest manifest — the exact comparison the main
        # lock runs, proven unequal here so the equality above is not
        # vacuous.
        readme_row = "| `paa_pin` | `v4.2.0` | the documented default |\n"
        manifest_block = (
            "  paa_pin:\n    description: >-\n      the pinned verifier\n"
            "    required: false\n"
            '    default: "75de5d641595d24dae74d772cdff961c5bb9d528"\n'
        )
        assert _readme_documented_pin(readme_row) == "v4.2.0"
        assert _manifest_default_pin(manifest_block) == (
            "75de5d641595d24dae74d772cdff961c5bb9d528"
        )
        assert _readme_documented_pin(readme_row) != _manifest_default_pin(manifest_block)

    def test_an_absent_readme_row_parses_to_none(self):
        # A README whose table lost the paa_pin row must fail the main lock
        # by name (the is-not-None assertion), not silently compare Nones.
        assert _readme_documented_pin("| `strict` | `\"true\"` | fail closed |\n") is None

    def test_an_absent_manifest_default_parses_to_none(self):
        assert _manifest_default_pin("  paa_pin:\n    required: false\n") is None

    def test_an_absent_dispatch_default_parses_to_none(self):
        assert _dispatch_default_pin("      strict:\n        default: \"true\"\n") is None

    def test_an_absent_fallback_parses_to_none(self):
        assert _fallback_pin("strict: ${{ inputs.strict || 'true' }}") is None
