"""The profile leg of the grant intersection (T-005, D1.8).

``compute_grants`` is tighten-only: every constraint can only shrink the
ask. ``PROFILE_CAPABILITY_CEILING`` adds the profile as one more authority
source — with exactly one binding: ``ci_verify_only`` refuses agent
execution, so its ceiling is the empty set and every ``require()`` at the
only door (ADR-0051) fails closed with -32006. Every other profile imposes
no capability constraint of its own (its teeth are the mode it selects), so
its key is absent and ``.get()`` returns ``None`` — the same
"absent means unconstrained" convention the mandate leg already documents.
"""

from __future__ import annotations

import pytest

from paa.core.types import Permission, PermissionMode
from paa.ledger.profiles import PolicyProfile
from paa.pipelines.base import (
    PROFILE_CAPABILITY_CEILING,
    Capability,
    CapabilityNotGrantedError,
    CapabilitySet,
    compute_grants,
)

#: The builtin pipeline's own ask, restated here so the test cannot silently
#: pass on an empty request (an empty ask ∩ an empty ceiling is empty twice).
_BUILTIN_ASK = frozenset(
    {
        Capability.CALL_AGENT,
        Capability.GATE,
        Capability.PLAN_SUBMIT,
        Capability.POLICY_CHECK,
        Capability.COMMIT,
    }
)


class TestTheProfileCeiling:
    def test_ci_verify_only_ceiling_is_empty(self) -> None:
        assert PROFILE_CAPABILITY_CEILING[PolicyProfile.CI_VERIFY_ONLY] == frozenset()

    def test_other_profiles_constraint_is_none(self) -> None:
        for profile in (
            PolicyProfile.READ_ONLY,
            PolicyProfile.WORKSPACE_WRITE,
            PolicyProfile.ASK_ON_SENSITIVE,
        ):
            assert PROFILE_CAPABILITY_CEILING.get(profile) is None, profile

    def test_unknown_profile_is_unconstrained(self) -> None:
        """The ceiling is keyed by the enum; a non-member has no row."""
        assert PROFILE_CAPABILITY_CEILING.get("read_only") is None  # type: ignore[arg-type]


class TestTheFacadeRefusal:
    def test_require_raises_32006_on_empty_ceiling(self) -> None:
        """Empty ceiling -> empty mint -> every require() refuses with -32006."""
        ceiling = PROFILE_CAPABILITY_CEILING[PolicyProfile.CI_VERIFY_ONLY]
        grants = compute_grants(_BUILTIN_ASK, ceiling)
        assert grants == frozenset()
        facade = CapabilitySet.mint(grants)
        with pytest.raises(CapabilityNotGrantedError) as excinfo:
            facade.require(Capability.POLICY_CHECK)
        assert excinfo.value.wire_code == -32006

    def test_other_profiles_keep_the_full_ask(self) -> None:
        """A profile without a ceiling row constrains nothing (tighten-only)."""
        grants = compute_grants(
            _BUILTIN_ASK, PROFILE_CAPABILITY_CEILING.get(PolicyProfile.READ_ONLY)
        )
        assert grants == _BUILTIN_ASK
        facade = CapabilitySet.mint(grants)
        assert facade.require(Capability.GATE) is not None


class TestTheModeRowBackstop:
    def test_read_only_mode_row_exists_and_denies_writes(self) -> None:
        """The matrix row the profile selects (D1.3) — defence in depth."""
        assert PermissionMode.READ_ONLY.value == "READ_ONLY"
        assert PermissionMode.READ_ONLY.granted == frozenset(
            {Permission.SANDBOX_RUN, Permission.SECRET_READ}
        )
