"""The policy-profile vocabulary (P0.4, ADR-0056).

Four names — ``read_only``, ``workspace_write``, ``ask_on_sensitive``,
``ci_verify_only`` (NEW_PRODUCT_SPEC.md:245-249) — are the public vocabulary
over the permission-mode taxonomy. A profile *is* a reviewed bundle of
posture choices: the permission mode it implies (the mode's
:class:`~paa.core.types._MODE_GRANTS` row is the one grant truth), the
recorder ``PolicySpec.mode`` a mediated run maps to, the sandbox network
posture, whether agent execution may happen at all, and — for
``ask_on_sensitive`` — the capability set that gates a human
deterministically.

"A string label that does not map to enforcement is not a policy profile"
(NPS:252). Three doors refuse anything that is not one of the four names:
pydantic enum validation at settings load (``PAA_POLICY__PROFILE``), the
CLI's ``paa profile`` verbs, and :func:`resolve` here — and none of the
three normalises. Adding a fifth member requires, in one commit: a
:class:`ProfileSpec` row, the mapping-table test row
(``tests/ledger/test_profiles.py``), the ``paa profile list`` golden, a
digest payload row, and the ADR.

SPEC DEVIATION (docs/adr/0056): profiles are a vocabulary *over* the RFC
§9.1 mode taxonomy, not a replacement for it; ``READ_ONLY`` is not an RFC
mode but the grant-matrix row the profile layer selects. This module is
data, frozen at import: ``PROFILE_SPECS`` and ``PROFILE_DIGESTS`` are
module-level constants, resolution and digesting cost no I/O and no locks.

SPEC DEVIATION (docs/adr/0056, wave-2 fix): the ``PolicyProfile`` enum
itself lives in :mod:`paa.core.types` — the leaf every subsystem imports
without cycles — and is re-exported here unchanged, so every existing
``from paa.ledger.profiles import PolicyProfile`` keeps working and the
digests are untouched. It was defined here first; that placement forced
``paa.agents.base`` to import the ledger at import time, whose init chain
re-enters ``paa.agents.reasoning`` mid-initialization (a cycle invisible to
a warm interpreter, fatal to a fresh one).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Final

from paa.core.errors import PaaError
from paa.core.types import Permission, PermissionMode, PolicyProfile
from paa.ledger.events import canonical_json

__all__ = [
    "PROFILE_DIGESTS",
    "PROFILE_SPECS",
    "PROFILE_VERSION",
    "SENSITIVE_PERMISSIONS",
    "PolicyProfile",
    "ProfileSpec",
    "profile_digest",
    "profile_payload",
    "resolve",
]

#: The vocabulary/schema version, stamped into payloads beside the digest
#: (NPS:255-260's "rule/profile version and digest" — version is the
#: schema's name, digest is its content address).
PROFILE_VERSION: Final[str] = "paa-profile/1"


#: The refusal text names the whole vocabulary — a labeller that refuses
#: without saying what is valid teaches nothing.
_VOCABULARY: Final[str] = (
    "read_only, workspace_write, ask_on_sensitive, ci_verify_only"
)


def resolve(name: str) -> PolicyProfile:
    """Strict resolution — the vocabulary is the NPS strings, never normalized.

    No ``.lower()``, no ``.strip()``: ``"READ_ONLY"`` and ``" read_only"``
    are not profiles, and a normalization here is a label that maps to
    different enforcement than the one the operator typed.
    """
    try:
        return PolicyProfile(name)
    except ValueError:
        raise PaaError(
            f"unknown policy profile {name!r} — one of: {_VOCABULARY}"
        ) from None


#: ``ask_on_sensitive``'s deterministic gate set (ORCH Q4, approved
#: 2026-12-13T16:57:51Z). A plan step declaring any of these gates a human
#: *before* the risk threshold in ``_needs_gate`` is even consulted —
#: "configured high-impact capabilities" in v1 is this reviewed-in-code
#: frozenset, diffable like ``_MODE_GRANTS``, not an operator file (T-013's).
SENSITIVE_PERMISSIONS: Final[frozenset[Permission]] = frozenset(
    {
        Permission.NET_EGRESS,
        Permission.EXTERNAL_WRITE,
        Permission.FILE_DELETE,
        Permission.SCHEMA_MIGRATE,
    }
)


@dataclass(frozen=True, slots=True)
class ProfileSpec:
    """The frozen spec one profile resolves to (the whole mapping in data).

    ``mode`` is the :class:`~paa.core.types.PermissionMode` the profile
    implies — the mode's matrix row IS the profile's grant ceiling, so a
    matrix-row change changes the profile's behavior *and* its digest (the
    digest hashes the effective grants, D1.9.2 of the design record).
    ``recorder_mode`` is the second taxonomy's vocabulary
    (``paa.recorder.core.POLICY_MODES``) — mirrored, never imported, and
    pinned by ``test_recorder_modes_mirror_policy_modes``; ``None`` means no
    harness may be wrapped. ``sensitive_permissions`` is empty everywhere
    except ``ask_on_sensitive``.
    """

    mode: PermissionMode
    recorder_mode: str | None
    allow_network: bool
    allow_agent_exec: bool
    sensitive_permissions: frozenset[Permission]


PROFILE_SPECS: Final[dict[PolicyProfile, ProfileSpec]] = {
    PolicyProfile.READ_ONLY: ProfileSpec(
        mode=PermissionMode.READ_ONLY,
        recorder_mode="plan",
        allow_network=False,
        allow_agent_exec=True,
        sensitive_permissions=frozenset(),
    ),
    PolicyProfile.WORKSPACE_WRITE: ProfileSpec(
        mode=PermissionMode.SAFE,
        recorder_mode="accept_edits",
        allow_network=False,
        allow_agent_exec=True,
        sensitive_permissions=frozenset(),
    ),
    PolicyProfile.ASK_ON_SENSITIVE: ProfileSpec(
        mode=PermissionMode.ASK,
        recorder_mode="ask",
        allow_network=False,
        allow_agent_exec=True,
        sensitive_permissions=SENSITIVE_PERMISSIONS,
    ),
    PolicyProfile.CI_VERIFY_ONLY: ProfileSpec(
        mode=PermissionMode.LOCKDOWN,
        recorder_mode=None,
        allow_network=False,
        allow_agent_exec=False,
        sensitive_permissions=frozenset(),
    ),
}


def profile_payload(profile: PolicyProfile) -> dict[str, Any]:
    """The canonical payload a profile's digest is taken over.

    Hashes the *effective* spec, not the code and not the name alone: the
    grants column is read from ``mode.granted`` — the matrix row — so the
    digest cannot drift from enforcement, because they are the same data.
    The payload is NOT stamped into events (digest + name + version only,
    the mandate's ``policy_version`` precedent); the full mapping is pinned
    by the golden tests.
    """
    spec = PROFILE_SPECS[profile]
    return {
        "v": 1,
        "profile": profile.value,
        "permission_mode": spec.mode.value,
        "grants": sorted(m.value for m in spec.mode.granted),
        "recorder_mode": spec.recorder_mode,
        "allow_network": spec.allow_network,
        "allow_agent_exec": spec.allow_agent_exec,
        "sensitive_permissions": (
            sorted(m.value for m in spec.sensitive_permissions) or None
        ),
    }


def profile_digest(profile: PolicyProfile) -> str:
    """The profile's content address: SHA-256 over its canonical payload.

    ``canonical_json`` is the ledger's own (sorted keys, no whitespace) —
    the same construction ``effective_policy_version`` (mandate) and
    ``policy_digest`` (record) use, so the three digests compose. Identity,
    not authenticity: a modified ``profiles.py`` produces self-consistent
    digests; the ledger hash chain remains the integrity layer (ADR-0056
    Consequences).
    """
    return hashlib.sha256(
        canonical_json(profile_payload(profile)).encode("utf-8")
    ).hexdigest()


#: Precomputed at import — the four digests are frozen constants, so every
#: emitter stamp and CLI render is a dict lookup, never a re-hash.
PROFILE_DIGESTS: Final[dict[PolicyProfile, str]] = {
    profile: profile_digest(profile) for profile in PolicyProfile
}
