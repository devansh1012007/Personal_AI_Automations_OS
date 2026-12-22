"""The deterministic skill risk floor and the always-gate verdict (RFC §8.2 step 3.5).

:attr:`~paa.config.PolicySettings.always_gate_risk_profile` promises that a
skill at or above the threshold always demands a human decision, *regardless of
mode*. That promise cannot be kept off the skill's own declaration alone: the
declared ``risk_profile`` arrives from the skill's publisher (frontmatter for
``claw_hub``/``marketplace``, a hardcoded constant for ``mcp_server``), so a
silent default or a self-serving ``0.05`` would defeat the gate exactly when it
matters. The fix is the same one the grant matrix uses — a readable, diffable
constant table, evaluated by a pure function, consulted by the dispatch state
machine *before* anything runs.

Three floors, one ``max``::

    effective_risk = max(declared, permission_floor, provider_floor)

``max`` is the security property: a floor can only raise the risk, never lower
it, so missing, malformed or untrusted metadata cannot slip a skill under the
threshold (issue #104's second acceptance criterion). Out-of-range *declared*
values never reach this module — ``SkillContract`` bounds ``risk_profile`` to
``[0, 1]`` at parse time.

The floor tables (maintainer-owned security parameters; see
:attr:`~paa.config.PolicySettings.always_gate_risk_profile` for the threshold
they are measured against, default ``0.90``):

``PERMISSION_RISK_FLOORS``
    What a skill *asks to be able to do* bounds how bad its worst run can be,
    whatever its author claims:

    - ``0.90`` — irreversible destruction: ``FILE_DELETE``, ``SCHEMA_MIGRATE``,
      ``EXTERNAL_WRITE``. At the default threshold these alone gate;
    - ``0.75`` — outward reach: ``NET_EGRESS`` (exfiltration channel),
      ``SECRET_READ`` (credential exposure). Below the default threshold on
      their own, but they defeat any publisher-declared sub-0.75 risk.

    Permissions outside the table contribute nothing — ``SANDBOX_RUN`` and the
    read/workspace permissions are the baseline every skill runs under.

``PROVIDER_RISK_FLOORS``
    Who shipped the code bounds how much its metadata can be trusted:

    - ``0.60`` — third-party code the runtime did not author and executes as
      a foreign process: ``claw_hub``, ``marketplace``, ``mcp_server``;
    - ``0.00`` — ``native``: first-party callables registered in-process;
    - any unknown provider value fails closed at ``1.0``
      (:data:`UNKNOWN_PROVIDER_FLOOR`) — a provider the table does not know is
      one whose containment is unproven.

The plan-step side of the same concept (model-authored ``risk_profile`` fields
scored by :class:`~paa.agents.policy.PolicyRiskAgent`) is issue #103's module
(``agents/policy.py``); the two consume the same *concept* of a permission→risk
floor but keep separate code paths — this module derives its floors from the
parsed :class:`~paa.skills.contracts.SkillContract` only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Protocol

from paa.core.types import Permission

__all__ = [
    "PERMISSION_RISK_FLOORS",
    "PROVIDER_RISK_FLOORS",
    "UNKNOWN_PROVIDER_FLOOR",
    "RiskGateVerdict",
    "SkillRiskSurface",
    "effective_risk",
    "evaluate_risk_gate",
    "permission_floor",
    "provider_floor",
]


# ---------------------------------------------------------------------------
# The floor tables — the security parameters of the always-gate
# ---------------------------------------------------------------------------

#: Minimum effective risk a skill's *declared permissions* imply, regardless
#: of what its metadata claims. Written out in full rather than derived,
#: because a security boundary should be readable at a glance and diffable in
#: review — the same rule ``_MODE_GRANTS`` (core/types.py) follows.
PERMISSION_RISK_FLOORS: Final[dict[Permission, float]] = {
    # Irreversible destruction: at the default always-gate threshold (0.90)
    # these alone demand a human decision.
    Permission.FILE_DELETE: 0.90,
    Permission.SCHEMA_MIGRATE: 0.90,
    Permission.EXTERNAL_WRITE: 0.90,
    # Outward reach: an exfiltration channel and a credential window. Below
    # the default threshold alone, but they defeat any declared risk beneath
    # them — the publisher's metadata cannot argue them away.
    Permission.NET_EGRESS: 0.75,
    Permission.SECRET_READ: 0.75,
}

#: Minimum effective risk a skill's *provenance* implies. Third-party code the
#: runtime did not author floors at 0.60 even when its manifest is modest;
#: ``native`` skills are first-party callables and floor at zero.
PROVIDER_RISK_FLOORS: Final[dict[str, float]] = {
    "claw_hub": 0.60,
    "marketplace": 0.60,
    "mcp_server": 0.60,
    "native": 0.00,
}

#: A provider the table does not know is a provider whose containment is
#: unproven: fail closed at maximum risk (which always gates at any
#: threshold < 1.0) rather than assume benign.
UNKNOWN_PROVIDER_FLOOR: Final[float] = 1.0


class SkillRiskSurface(Protocol):
    """The contract surface the gate reads.

    Structural, deliberately: :class:`~paa.skills.contracts.SkillContract`
    satisfies it, and the gate stays a leaf module that imports no contracts —
    the plan-side consumer (#103's successor) can feed the same shape without
    a dependency on the skills package.
    """

    @property
    def provider(self) -> str: ...

    @property
    def risk_profile(self) -> float: ...

    @property
    def required_permissions(self) -> tuple[Permission, ...]: ...


# ---------------------------------------------------------------------------
# The pure gate
# ---------------------------------------------------------------------------


def permission_floor(permissions: tuple[Permission, ...]) -> float:
    """The highest floor any *declared* permission carries (``0.0`` if none)."""
    return max(
        (PERMISSION_RISK_FLOORS.get(p, 0.0) for p in permissions), default=0.0
    )


def provider_floor(provider: str) -> float:
    """The floor the provider's provenance carries (unknown → fail closed)."""
    return PROVIDER_RISK_FLOORS.get(provider, UNKNOWN_PROVIDER_FLOOR)


def effective_risk(contract: SkillRiskSurface) -> float:
    """``max(declared, permission_floor, provider_floor)`` — the risk to gate on.

    ``max`` is the whole point: floors can only *raise* the risk, so missing,
    malformed or untrusted metadata can never lower it below what the skill's
    capabilities and provenance demand.
    """
    return max(
        contract.risk_profile,
        permission_floor(contract.required_permissions),
        provider_floor(contract.provider),
    )


@dataclass(frozen=True)
class RiskGateVerdict:
    """The gate's deterministic outcome for one contract at one threshold.

    ``gate_demanded`` is "at or above" (:meth:`float` ``>=``), matching the
    wording of :attr:`~paa.config.PolicySettings.always_gate_risk_profile` and
    the plan-side precedent in ``agents/policy.py``.
    """

    effective_risk: float
    threshold: float

    @property
    def gate_demanded(self) -> bool:
        return self.effective_risk >= self.threshold


def evaluate_risk_gate(contract: SkillRiskSurface, threshold: float) -> RiskGateVerdict:
    """Evaluate the always-gate for ``contract`` against ``threshold``.

    Pure and deterministic — the same contract and threshold always produce
    the same verdict, which is what makes the refusal auditable from the
    ledger row alone.
    """
    return RiskGateVerdict(
        effective_risk=effective_risk(contract), threshold=threshold
    )
