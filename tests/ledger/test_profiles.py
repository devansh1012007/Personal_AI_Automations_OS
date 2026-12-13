"""The policy-profile vocabulary (T-005, P0.4, ADR-0056).

Four names — ``read_only``, ``workspace_write``, ``ask_on_sensitive``,
``ci_verify_only`` — are a public contract (NEW_PRODUCT_SPEC.md:245-249), and
"a string label that does not map to enforcement is not a policy profile"
(:252). What this file pins:

* the vocabulary itself: exactly four members, values byte-equal to the spec
  strings, in spec order;
* strict resolution: hostile label shapes are refused, never normalised;
* every profile implies exactly one permission-mode row (total, injective),
  and no profile's grant set widens its mode's own intent;
* the recorder-mode mapping mirrors the recorder's ``POLICY_MODES``
  vocabulary — validated here, in a test, because ``profiles.py`` must not
  import the recorder for one constant;
* the digest: content address over the canonical payload, deterministic and
  pairwise distinct.

Golden-shape discipline: the four names are a golden too — adding a fifth
member is a five-file change (spec row, mapping test row, ``paa profile
list`` golden, digest payload, this file), which is what makes a silent
fifth label unshippable.
"""

from __future__ import annotations

import hashlib
from typing import ClassVar

import pytest

from paa.core.errors import PaaError
from paa.core.types import Permission, PermissionMode
from paa.ledger.events import canonical_json
from paa.ledger.profiles import (
    PROFILE_DIGESTS,
    PROFILE_SPECS,
    PROFILE_VERSION,
    PolicyProfile,
    profile_payload,
    resolve,
)

#: The spec's own strings, in spec order (NEW_PRODUCT_SPEC.md:245-249). The
#: order is part of the contract ``paa profile list`` renders.
SPEC_ORDER = ["read_only", "workspace_write", "ask_on_sensitive", "ci_verify_only"]


class TestTheVocabulary:
    def test_four_profiles_resolve(self) -> None:
        """The vocabulary is exactly the four spec strings, in spec order."""
        assert [p.value for p in PolicyProfile] == SPEC_ORDER

    @pytest.mark.parametrize(
        "hostile",
        [
            "READ_ONLY",
            " read_only",
            "read_only ",
            "read-only",
            "../read_only",
            "",
            "read_only; rm -rf",
        ],
    )
    def test_unknown_profile_refused_not_normalized(self, hostile: str) -> None:
        """No normalization anywhere — the vocabulary is the spec strings."""
        with pytest.raises(PaaError) as excinfo:
            resolve(hostile)
        # The refusal names the whole vocabulary: a labeller that refuses
        # without saying what is valid is a labeller that teaches nothing.
        assert "read_only, workspace_write, ask_on_sensitive, ci_verify_only" in str(
            excinfo.value
        )
        assert repr(hostile) in str(excinfo.value)


class TestProfileImpliesItsMode:
    """D1.3's four bindings — the mode row *is* the profile's grant truth."""

    def test_the_four_bindings(self) -> None:
        assert PROFILE_SPECS[PolicyProfile.READ_ONLY].mode is PermissionMode.READ_ONLY
        assert PROFILE_SPECS[PolicyProfile.WORKSPACE_WRITE].mode is PermissionMode.SAFE
        assert PROFILE_SPECS[PolicyProfile.ASK_ON_SENSITIVE].mode is PermissionMode.ASK
        assert PROFILE_SPECS[PolicyProfile.CI_VERIFY_ONLY].mode is PermissionMode.LOCKDOWN

    def test_total_and_injective(self) -> None:
        """Four profiles, four distinct modes — no two share a posture."""
        modes = {spec.mode for spec in PROFILE_SPECS.values()}
        assert len(modes) == len(PROFILE_SPECS) == 4


class TestNoProfileGrantWidensItsMode:
    """A profile may not grant what its own intent forbids (D1.10's rule)."""

    #: Everything a read-only posture must never grant, by name.
    _WRITES_AND_ESCAPES = frozenset(
        {
            Permission.WRITE_HOT,
            Permission.WRITE_COLD,
            Permission.EXTERNAL_WRITE,
            Permission.FILE_DELETE,
            Permission.SCHEMA_MIGRATE,
            Permission.NET_EGRESS,
            Permission.MODEL_ESCALATE,
            Permission.CROSS_SESSION_READ,
        }
    )

    def test_read_only_grants_exclude_every_write_permission(self) -> None:
        granted = PROFILE_SPECS[PolicyProfile.READ_ONLY].mode.granted
        assert granted & self._WRITES_AND_ESCAPES == frozenset()
        assert granted == frozenset({Permission.SANDBOX_RUN, Permission.SECRET_READ})

    def test_workspace_write_allows_workspace_writes_and_denies_external(self) -> None:
        granted = PROFILE_SPECS[PolicyProfile.WORKSPACE_WRITE].mode.granted
        assert Permission.WRITE_HOT in granted
        assert Permission.WRITE_COLD in granted
        # "deny writes outside the workspace": the external-write token, and
        # the two permissions SAFE has always withheld beside it.
        assert Permission.EXTERNAL_WRITE not in granted
        assert Permission.FILE_DELETE not in granted
        assert Permission.SCHEMA_MIGRATE not in granted

    def test_ask_on_sensitive_sensitive_set_gates(self) -> None:
        """Q4's set, verbatim — the gate reads this frozenset, not a threshold."""
        assert PROFILE_SPECS[PolicyProfile.ASK_ON_SENSITIVE].sensitive_permissions == frozenset(
            {
                Permission.NET_EGRESS,
                Permission.EXTERNAL_WRITE,
                Permission.FILE_DELETE,
                Permission.SCHEMA_MIGRATE,
            }
        )

    def test_sensitive_set_is_empty_elsewhere(self) -> None:
        for profile in (
            PolicyProfile.READ_ONLY,
            PolicyProfile.WORKSPACE_WRITE,
            PolicyProfile.CI_VERIFY_ONLY,
        ):
            assert PROFILE_SPECS[profile].sensitive_permissions == frozenset()

    def test_ci_verify_only_refuses_agent_exec(self) -> None:
        spec = PROFILE_SPECS[PolicyProfile.CI_VERIFY_ONLY]
        assert spec.allow_agent_exec is False
        assert spec.recorder_mode is None, "no harness may be wrapped"

    def test_every_profile_is_network_closed(self) -> None:
        """``allow_network=False`` is the SandboxSpec default, made explicit."""
        assert all(spec.allow_network is False for spec in PROFILE_SPECS.values())


class TestTheRecorderMirror:
    def test_recorder_modes_mirror_policy_modes(self) -> None:
        """The recorder strings name real recorder modes — by test, not import.

        ``profiles.py`` must not import ``paa.recorder.core`` (the ledger does
        not depend on the recorder), so the mirror is kept honest here: every
        mapped recorder mode is a mode the recorder's own vocabulary accepts.
        """
        from paa.recorder.core import POLICY_MODES

        mapped = {
            spec.recorder_mode for spec in PROFILE_SPECS.values() if spec.recorder_mode
        }
        assert mapped == {"plan", "accept_edits", "ask"}
        assert mapped <= set(POLICY_MODES)


class TestTheProfileDigest:
    def test_digest_is_deterministic_and_distinct(self) -> None:
        """Recompute twice -> identical; four profiles -> four distinct digests."""
        recomputed = {
            profile: hashlib.sha256(
                canonical_json(profile_payload(profile)).encode("utf-8")
            ).hexdigest()
            for profile in PolicyProfile
        }
        assert recomputed == dict(PROFILE_DIGESTS)
        assert len(set(PROFILE_DIGESTS.values())) == 4

    def test_digest_covers_the_effective_grants(self) -> None:
        """The payload hashes the *effective* grant set, not the name alone.

        A matrix-row change under a profile changes its digest — the digest
        is the rules' identity, which is what NPS:255-260 buys.
        """
        payload = profile_payload(PolicyProfile.READ_ONLY)
        assert payload["profile"] == "read_only"
        assert payload["permission_mode"] == "READ_ONLY"
        assert payload["grants"] == sorted(
            m.value for m in PROFILE_SPECS[PolicyProfile.READ_ONLY].mode.granted
        )
        assert payload["v"] == 1
        assert PROFILE_VERSION == "paa-profile/1"

    def test_ci_verify_only_payload_names_the_absent_harness(self) -> None:
        assert profile_payload(PolicyProfile.CI_VERIFY_ONLY)["recorder_mode"] is None

    #: The four payloads, frozen byte-complete — one row per profile, every
    #: key the digest is taken over (W2-TREV-01 §6 P1-2 / §3 M4). The rows
    #: below were captured from the shipped implementation and hand-checked
    #: field by field against PROFILE_SPECS and the mode matrix rows; a
    #: mismatch would have failed this comment's claim, not the golden.
    EXPECTED_PAYLOADS: ClassVar[dict[PolicyProfile, dict[str, object]]] = {
        PolicyProfile.READ_ONLY: {
            "v": 1,
            "profile": "read_only",
            "permission_mode": "READ_ONLY",
            "grants": ["PERM_SANDBOX_RUN", "PERM_SECRET_READ"],
            "recorder_mode": "plan",
            "allow_network": False,
            "allow_agent_exec": True,
            "sensitive_permissions": None,
        },
        PolicyProfile.WORKSPACE_WRITE: {
            "v": 1,
            "profile": "workspace_write",
            "permission_mode": "SAFE",
            "grants": [
                "PERM_CROSS_SESSION_READ",
                "PERM_MODEL_ESCALATE",
                "PERM_NET_EGRESS",
                "PERM_SANDBOX_RUN",
                "PERM_SECRET_READ",
                "PERM_WRITE_COLD",
                "PERM_WRITE_HOT",
            ],
            "recorder_mode": "accept_edits",
            "allow_network": False,
            "allow_agent_exec": True,
            "sensitive_permissions": None,
        },
        PolicyProfile.ASK_ON_SENSITIVE: {
            "v": 1,
            "profile": "ask_on_sensitive",
            "permission_mode": "ASK",
            "grants": [
                "PERM_CROSS_SESSION_READ",
                "PERM_EXTERNAL_WRITE",
                "PERM_FILE_DELETE",
                "PERM_MODEL_ESCALATE",
                "PERM_NET_EGRESS",
                "PERM_SANDBOX_RUN",
                "PERM_SECRET_READ",
                "PERM_WRITE_COLD",
                "PERM_WRITE_HOT",
            ],
            "recorder_mode": "ask",
            "allow_network": False,
            "allow_agent_exec": True,
            "sensitive_permissions": [
                "PERM_EXTERNAL_WRITE",
                "PERM_FILE_DELETE",
                "PERM_NET_EGRESS",
                "PERM_SCHEMA_MIGRATE",
            ],
        },
        PolicyProfile.CI_VERIFY_ONLY: {
            "v": 1,
            "profile": "ci_verify_only",
            "permission_mode": "LOCKDOWN",
            "grants": ["PERM_SANDBOX_RUN"],
            "recorder_mode": None,
            "allow_network": False,
            "allow_agent_exec": False,
            "sensitive_permissions": None,
        },
    }

    def test_payload_golden_is_complete(self) -> None:
        """Each profile's payload is exactly this dict — no key more, no key less.

        ``test_digest_is_deterministic_and_distinct`` above is self-consistent
        by construction (PROFILE_DIGESTS is recomputed from the same dict), so
        a dropped or added payload field drifts every stored digest between
        builds without failing anything. This golden is the deliberate edit:
        any digest-visible payload change — a field added, dropped, renamed,
        or a matrix row moved under a profile — forces a byte-level edit here
        and, with it, a PROFILE_VERSION decision.
        """
        assert set(self.EXPECTED_PAYLOADS) == set(PolicyProfile)
        for profile, expected in self.EXPECTED_PAYLOADS.items():
            assert profile_payload(profile) == expected, profile
