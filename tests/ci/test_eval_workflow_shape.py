"""The eval workflow's vendor step is pinned: a dispatch cannot pull a moving binary.

P0-4 / T-102. ``eval-integration.yml`` installed the Claude Code harness with a
bare ``npm install -g @anthropic-ai/claude-code`` — no version, no tag, no
digest — so every operator-dispatched evidence run resolved whatever ``latest``
pointed at that day, while the same repository digest-pins every action
(ci.yml:251 style) and every container. The workflow is dispatch-only, so the
gate never saw this; the pin's absence was invisible until an eval run's
vendor binary silently changed under it.

The fix pins the install to an exact semver chosen from the npm registry's
publish-time data — the newest version at least two weeks old at the pin date
(2.1.333, published 2026-11-30T19:04:51Z; selected 2026-12-15) — with an
adjacent comment naming the pin date and the re-derivation rule, so the next
bump is a deliberate act with a paper trail.

These are the house structural-grep assertions over the raw workflow text (the
``test_workflow_shape.py`` pattern — the repository pins no yaml library, so
the lock reads the file the way CI reads it). Fail-before discipline: the pin
assertions failed against the pre-fix tree (verbatim RED runs in the T-102
report); the scope guards — dispatch-only trigger surface, and the deferred
``pip install`` site that P-003/T-202 owns — were green before and after, and
exist so the pin cannot silently "fix" anything else while landing.

Bump procedure (the friction is the control): re-derive the newest version
published at least fourteen days before the bump date from the registry's
``time`` data, then change ``PINNED_VERSION`` and the workflow line + pin-date
comment in one commit. Exact npm versions are immutable, so the pin itself is
durable; only the *choice* of version ages.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "eval-integration.yml"

# The locked pin. Selected 2026-12-15 from the live registry's time data:
# newest version published >= 2 weeks before the pin date. 2.1.334 was also
# published on the brief's fence date (2026-12-01T18:55:49Z) but is only
# 13d19h old at implementation time, so 2.1.333 (2026-11-30T19:04:51Z,
# 14d19h) is the newest version that satisfies every reading of P0-4.
PINNED_VERSION = "2.1.333"
PINNED_SPEC = f"@anthropic-ai/claude-code@{PINNED_VERSION}"

# The install command with an exact-version spec. The version literal must be
# bare semver: a range (``@^2.1``), a tag (``@latest``/``@stable``) or a bare
# spec all resolve at install time, which is the property being locked out.
PINNED_INSTALL = re.compile(
    r"npm install -g @anthropic-ai/claude-code@(\d+\.\d+\.\d+)(?:\s|$)"
)
BARE_OR_RANGED_SPEC = re.compile(r"@anthropic-ai/claude-code(?!@\d+\.\d+\.\d+)")
PIN_DATE_COMMENT = re.compile(r"^\s*#\s*pinned \d{4}-\d{2}-\d{2}", re.MULTILINE)


def _workflow_text() -> str:
    return WORKFLOW.read_text()


class TestTheVendorStepIsPinned:
    """The install line carries an exact semver, and it is the locked one."""

    def test_the_install_is_pinned_to_exact_semver(self):
        match = PINNED_INSTALL.search(_workflow_text())
        assert match, (
            "eval-integration.yml lost the pinned install: "
            "`npm install -g @anthropic-ai/claude-code@<exact-semver>` is required"
        )

    def test_the_pinned_spec_is_the_locked_literal(self):
        # Bumping the pin must touch this constant in the same commit, so the
        # change is reviewed as the deliberate act P0-4 makes it.
        assert PINNED_SPEC in _workflow_text(), (
            f"the workflow's pin drifted from the locked {PINNED_SPEC!r}; "
            "update PINNED_VERSION (with fresh registry data) and the pin-date "
            "comment in the same commit"
        )

    def test_the_bare_unversioned_spec_is_absent(self):
        text = _workflow_text()
        drift = BARE_OR_RANGED_SPEC.findall(text)
        assert not drift, (
            f"an unversioned/ranged @anthropic-ai/claude-code spec crept back "
            f"into the workflow ({len(drift)} occurrence(s)) — every mention "
            "must carry an exact semver"
        )

    def test_the_pin_comment_names_the_date(self):
        # The pin's provenance (when it was chosen, under which fence) lives in
        # the file next to the line it governs, so a reader can re-derive.
        assert PIN_DATE_COMMENT.search(_workflow_text()), (
            "the pin-date comment (`# pinned YYYY-MM-DD ...`) is missing — "
            "P0-4's re-derivation rule must be stated next to the pin"
        )


class TestTheScopeGuards:
    """The pin rides alone: dispatch-only triggers and the deferred pip site.

    Both guards were green before the fix and must stay green after — they lock
    what this change must NOT do (fix the workflow's triggers or secrets, or
    silently lock the ``pip install`` site that P-003/T-202 owns).
    """

    def test_the_workflow_stays_dispatch_only(self):
        text = _workflow_text()
        assert "workflow_dispatch:" in text, "the dispatch trigger vanished"
        for forbidden_trigger in ("push:", "pull_request:", "schedule:"):
            assert forbidden_trigger not in text, (
                f"a `{forbidden_trigger}` trigger appeared; the dispatch-only "
                "property is why the unpinned install never touched the gate"
            )
        # Set-equality, not a substring (R-W1-102 / TREV mutation E6: adding
        # `contents: write` beside the floor kept the old substring check
        # green). The workflow must carry exactly one `contents:` permission
        # token and it must be `read`, so a widened floor, an extra token or
        # an upgraded token all fail.
        contents_tokens = re.findall(r"contents:\s*(\S+)", text)
        assert contents_tokens == ["read"], (
            f"the permission floor changed: contents tokens are "
            f"{contents_tokens!r}; exactly ['read'] is required — an opt-in "
            "dispatch job needs no write access to the repo"
        )

    def test_the_deferred_pip_install_site_is_untouched(self):
        # P-003's deferred site: the floating `pip install -e ".[dev]"` is
        # T-202's to lock (uv.lock), not this pin's. Its presence here proves
        # the pin did not quietly expand into it.
        assert 'python -m pip install -e ".[dev]"' in _workflow_text(), (
            "the deferred pip install site changed; that is P-003/T-202 scope "
            "and needs its own fail-first evidence"
        )
