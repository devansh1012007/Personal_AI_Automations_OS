"""TREV R-W3-006: the grant-posture bound's pure-function pins.

T-309 landed the reverse bound as a pure function
(:func:`paa.agents.orchestrator._grant_bounded_mode` — decidable without I/O,
stated where it can be read and tested alone). The class-3 suite pins the
*composed* behaviour through the run door; these are the direct unit pins of
the set-inclusion rule over ``_MODE_GRANTS`` — including the tolerant-parse
arm (a recorded posture outside the closed vocabulary degrades to the live
mode, the legacy shape), which had no direct pin.
"""

from __future__ import annotations

import pytest

from paa.agents.orchestrator import _grant_bounded_mode
from paa.core.types import PermissionMode


class TestGrantBoundedMode:
    @pytest.mark.parametrize("recorded", ["banana", "read_only", "READ-ONLY", ""])
    def test_an_unparseable_recorded_posture_degrades_to_the_live_mode(
        self, recorded: str
    ) -> None:
        """A recorded posture outside the closed vocabulary reads as no
        bound — the tolerant-parse discipline the persisted-mandate
        reader applies to every field. The vocabulary is the enum's own
        value strings; a lowercased or hyphenated spelling of a real mode
        is as unparseable as "banana" and degrades the same way."""
        assert _grant_bounded_mode(PermissionMode.AUTO, recorded) is PermissionMode.AUTO

    def test_an_absent_recorded_posture_degrades_to_the_live_mode(self) -> None:
        """No mandate record (a pre-mandate lineage): nothing to bound."""
        assert _grant_bounded_mode(PermissionMode.AUTO, None) is PermissionMode.AUTO

    def test_a_loosening_live_policy_is_bounded_by_the_recorded_posture(self) -> None:
        """The reverse bound itself: SAFE's row strictly contains
        READ_ONLY's, so a live policy that loosened past the grant's
        recorded posture must not widen the run past its mandate."""
        assert (
            _grant_bounded_mode(PermissionMode.SAFE, "READ_ONLY")
            is PermissionMode.READ_ONLY
        )

    def test_a_shared_matrix_row_passes_the_live_mode_through(self) -> None:
        """AUTO and ASK grant the identical permission set — the same
        authority under a different gate policy — so the live mode wins."""
        assert _grant_bounded_mode(PermissionMode.ASK, "auto") is PermissionMode.ASK

    def test_a_tightened_live_policy_wins_over_the_grant(self) -> None:
        """The CURRENT policy governs per-call enforcement: a live posture
        at or below the grant's row is minted as-is — the grant never
        loosens the gate."""
        assert (
            _grant_bounded_mode(PermissionMode.READ_ONLY, "auto")
            is PermissionMode.READ_ONLY
        )
