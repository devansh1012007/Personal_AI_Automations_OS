"""The exception taxonomy's own contract.

Each class takes explicit structured fields rather than a formatted
message (the module docstring's design rule), so a ledger event payload can
be written without the caller reconstructing context. ``ReplayIntegrityError``
is the one whose *documentation* drifted from the tree's behaviour: it
claimed to be raised on checkpoint drift, but no code path raises it — the
recovery sweep heals drift and records a rollback event instead. The
docstring now says so; this file pins the class's structured contract so a
future producer (or consumer) keeps the fields the taxonomy promises.
"""

from __future__ import annotations

import re
from pathlib import Path

import paa
from paa.core.errors import (
    LedgerError,
    PaaError,
    PermissionDeniedError,
    RecursionGuardError,
    ReplayIntegrityError,
    SecurityScanError,
)


class TestReplayIntegrityError:
    def test_it_is_part_of_the_ledger_taxonomy(self) -> None:
        assert issubclass(ReplayIntegrityError, LedgerError)
        assert issubclass(ReplayIntegrityError, PaaError)

    def test_it_carries_the_structured_drift_context(self) -> None:
        exc = ReplayIntegrityError(
            "cid-123", expected_checksum="a" * 64, actual_checksum="b" * 64, path="src/x.py"
        )
        assert exc.details["correlation_id"] == "cid-123"
        assert exc.details["expected_checksum"] == "a" * 64
        assert exc.details["actual_checksum"] == "b" * 64
        assert exc.details["path"] == "src/x.py"
        assert "correlation_id='cid-123'" in str(exc)

    def test_the_docstring_states_what_the_tree_actually_does(self) -> None:
        """No silent contract: the class admits it has no producer today.

        Two modules used to assert a raise/catch contract nothing
        implemented — a caller wrapping recovery expecting this error would
        never see it while drift was healed (and recorded) silently. The
        docstring is the taxonomy's word; it must match the tree.
        """
        assert ReplayIntegrityError.__doc__ is not None
        assert "No code path raises this today" in ReplayIntegrityError.__doc__
        assert "paa.ledger.recovery" in ReplayIntegrityError.__doc__

    def test_no_module_promises_the_raise_any_more(self) -> None:
        """The raise promise is out of the whole tree, not just the class.

        Fixing the class docstring was not the end of it: the promise
        migrated — the workspace-manifest module docstring kept saying "a
        mismatch raises ``ReplayIntegrityError``" while the sweep healed
        and recorded a rollback instead. A sentence that promises the raise
        anywhere under ``src/`` is the same lie, so a scan refuses it:
        adding a real producer is a code change that lands together with
        the docstring that announces it, never with a stale promise.
        """
        promise = re.compile(
            r"\braise(?:s|d)?\b[^\n]{0,80}\bReplayIntegrityError\b", re.IGNORECASE
        )
        src = Path(paa.__file__).resolve().parent
        stale = [
            str(path.relative_to(src.parent))
            for path in sorted(src.rglob("*.py"))
            if promise.search(path.read_text(encoding="utf-8"))
        ]
        assert not stale, (
            f"{stale} promise a ReplayIntegrityError raise; the recovery sweep "
            "heals drift and records STATE_ROLLBACK_TRIGGERED, and no module "
            "may claim otherwise until a producer actually exists"
        )


class TestRecursionGuardCycleRendering:
    def test_a_cycleless_refusal_renders_an_empty_cycle_everywhere(self) -> None:
        """``cycle=[]`` is one shape in every rendering, not two.

        ``.cycle`` has always been a list (empty when no cycle closed), but
        the payload and the string used to render ``cycle=None`` for a
        depth refusal — reading as "not applicable" in one rendering and
        "empty" in another. The constructor normalises before the base
        call, so all three views agree.
        """
        exc = RecursionGuardError("the delegation went one floor too deep", depth=4, ceiling=3)
        assert exc.cycle == []
        assert exc.to_payload()["cycle"] == []
        assert "cycle=[]" in str(exc)

    def test_a_cycle_carries_into_every_rendering(self) -> None:
        exc = RecursionGuardError("cycle", cycle=["a", "b"])
        assert exc.cycle == ["a", "b"]
        assert exc.to_payload()["cycle"] == ["a", "b"]
        assert "cycle=['a', 'b']" in str(exc)


class TestPolicySubclassesCarryTheirRule:
    """``rule`` is the one field every policy refusal shares, so it must
    ride the structured payload even for the subclasses that bypass
    ``PolicyViolation.__init__``."""

    def test_a_permission_refusal_records_its_rule(self) -> None:
        exc = PermissionDeniedError(missing=["write_files"], mode="AUTO")
        assert exc.rule == "permission_grant"
        payload = exc.to_payload()
        assert payload["rule"] == "permission_grant"
        assert payload["missing"] == ["write_files"]
        assert payload["mode"] == "AUTO"

    def test_a_scan_refusal_records_its_rule(self) -> None:
        exc = SecurityScanError([{"rule": "denied_import"}])
        assert exc.rule == "ast_security_scan"
        payload = exc.to_payload()
        assert payload["rule"] == "ast_security_scan"
        assert payload["finding_count"] == 1
