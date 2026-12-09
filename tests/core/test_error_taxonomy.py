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

from paa.core.errors import LedgerError, PaaError, ReplayIntegrityError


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
