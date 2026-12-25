"""The deterministic risk gate: floors, effective risk, the always-gate verdict.

Issue #104. The declared ``risk_profile`` is publisher-supplied (frontmatter,
or a hardcoded constant for MCP tools), so the gate derives a floor from the
parsed contract's permissions and provider and takes the ``max``. These tests
pin the floor tables, the "at or above" boundary, and the property the
acceptance criteria name: missing, malformed or untrusted risk metadata can
never lower the effective risk.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from paa.core.errors import SkillContractError
from paa.core.types import Permission
from paa.skills.adapters.claw_hub import ClawHubAdapter
from paa.skills.contracts import SkillContract
from paa.skills.risk_gate import (
    PERMISSION_RISK_FLOORS,
    PROVIDER_RISK_FLOORS,
    UNKNOWN_PROVIDER_FLOOR,
    effective_risk,
    evaluate_risk_gate,
)

_CLAW_MD = """\
---
name: gate-probe
description: A staged probe skill used to pin risk-gate floor behaviour.
version: 1.0.0
permissions: [PERM_SANDBOX_RUN, PERM_NET_EGRESS]
risk_profile: {risk}
input_schema: {{"type": "object"}}
output_schema: {{"type": "object"}}
---
You are a probe skill used by the risk-gate tests.
"""


def _raw(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "skill_name": "gate-probe",
        "provider": "native",
        "version": "1.0.0",
        "description": "A probe contract used to pin the risk gate's behaviour.",
        "input_schema": {"type": "object"},
        "output_schema": {"type": "object"},
        "risk_profile": 0.2,
        "invocation": {"kind": "native_callable", "target": "gate-probe"},
    }
    base.update(overrides)
    return base


def _contract(
    risk: float,
    permissions: tuple[Permission, ...] = (),
    provider: str = "native",
) -> SkillContract:
    return SkillContract.parse(
        {
            **_raw(),
            "risk_profile": risk,
            "provider": provider,
            "required_permissions": [p.value for p in permissions],
        }
    )


def _stage_claw(root: Path, *, risk: str) -> Path:
    skill_dir = root / "gate-probe"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(_CLAW_MD.format(risk=risk), encoding="utf-8")
    (skill_dir / "main.py").write_text(
        "import json, sys\nprint(json.dumps({}))\n", encoding="utf-8"
    )
    return skill_dir


@dataclass(frozen=True)
class _ForeignContract:
    """A minimal stand-in satisfying the structural SkillRiskSurface shape."""

    provider: str
    risk_profile: float
    required_permissions: tuple[Permission, ...] = ()


class TestPermissionFloorTable:
    def test_table_covers_exactly_the_flagged_permissions(self) -> None:
        assert set(PERMISSION_RISK_FLOORS) == {
            Permission.FILE_DELETE,
            Permission.SCHEMA_MIGRATE,
            Permission.EXTERNAL_WRITE,
            Permission.NET_EGRESS,
            Permission.SECRET_READ,
        }

    @pytest.mark.parametrize(
        ("permission", "expected"),
        [
            (Permission.FILE_DELETE, 0.90),
            (Permission.SCHEMA_MIGRATE, 0.90),
            (Permission.EXTERNAL_WRITE, 0.90),
            (Permission.NET_EGRESS, 0.75),
            (Permission.SECRET_READ, 0.75),
        ],
    )
    def test_declared_zero_cannot_lower_a_flagged_permission(
        self, permission: Permission, expected: float
    ) -> None:
        contract = _contract(0.05, (permission,))
        assert effective_risk(contract) == pytest.approx(expected)

    def test_benign_permissions_contribute_nothing(self) -> None:
        for permission in (
            Permission.SANDBOX_RUN,
            Permission.WRITE_HOT,
            Permission.WRITE_COLD,
            Permission.MODEL_ESCALATE,
            Permission.CROSS_SESSION_READ,
        ):
            assert effective_risk(_contract(0.10, (permission,))) == pytest.approx(0.10)


class TestProviderFloorTable:
    @pytest.mark.parametrize(
        ("provider", "expected"),
        [
            ("claw_hub", 0.60),
            ("marketplace", 0.60),
            ("mcp_server", 0.60),
            ("native", 0.00),
        ],
    )
    def test_each_provider_row(self, provider: str, expected: float) -> None:
        assert PROVIDER_RISK_FLOORS[provider] == expected
        # A zero declaration isolates the row: max(0.0, floor) == floor.
        assert effective_risk(_contract(0.0, (), provider)) == pytest.approx(expected)

    def test_unknown_provider_fails_closed_at_maximum_risk(self) -> None:
        foreign = _ForeignContract(provider="friend_skill", risk_profile=0.10)
        assert effective_risk(foreign) == UNKNOWN_PROVIDER_FLOOR == 1.0
        assert evaluate_risk_gate(foreign, 0.99).gate_demanded


class TestEffectiveRiskMaxSemantics:
    def test_declared_risk_dominates_when_the_floors_are_low(self) -> None:
        assert effective_risk(_contract(0.95)) == pytest.approx(0.95)

    def test_permission_floor_raises_a_modest_declaration(self) -> None:
        assert effective_risk(_contract(0.10, (Permission.FILE_DELETE,))) == pytest.approx(0.90)

    def test_provider_floor_raises_a_modest_declaration(self) -> None:
        assert effective_risk(_contract(0.10, (), "claw_hub")) == pytest.approx(0.60)


class TestVerdictBoundary:
    def test_effective_at_threshold_gates(self) -> None:
        contract = _contract(0.0, (Permission.NET_EGRESS,))
        verdict = evaluate_risk_gate(contract, 0.75)
        assert verdict.effective_risk == pytest.approx(0.75)
        assert verdict.gate_demanded

    def test_effective_below_threshold_passes(self) -> None:
        contract = _contract(0.0, (Permission.NET_EGRESS,))
        assert not evaluate_risk_gate(contract, 0.75 + 0.01).gate_demanded

    def test_today_s_low_risk_native_passes_the_default(self) -> None:
        assert not evaluate_risk_gate(_contract(0.2), 0.90).gate_demanded


class TestMetadataCannotLower:
    def test_publisher_zero_cannot_lower_a_destructive_skill(self) -> None:
        contract = _contract(0.05, (Permission.FILE_DELETE,))
        assert evaluate_risk_gate(contract, 0.90).gate_demanded

    def test_claw_hub_malformed_frontmatter_defaults_and_floors_still_apply(
        self, tmp_path: Path
    ) -> None:
        contract = ClawHubAdapter(tmp_path).build_contract(
            _stage_claw(tmp_path, risk="not-a-number")
        )
        # _opt_float's silent fallback, documented here on purpose:
        assert contract.risk_profile == 0.5
        # ...and the floor holds anyway — the default cannot slip under it.
        assert effective_risk(contract) == pytest.approx(0.75)

    def test_claw_hub_publisher_zero_cannot_slip_under_the_floor(
        self, tmp_path: Path
    ) -> None:
        contract = ClawHubAdapter(tmp_path).build_contract(
            _stage_claw(tmp_path, risk="0.05")
        )
        assert contract.risk_profile == pytest.approx(0.05)
        assert effective_risk(contract) == pytest.approx(0.75)
        assert evaluate_risk_gate(contract, 0.75).gate_demanded

    def test_out_of_range_declared_risk_refused_at_parse(self) -> None:
        with pytest.raises(SkillContractError):
            SkillContract.parse(_raw(risk_profile=1.5))


def test_usa_default_threshold_tracks_the_policy_default() -> None:
    """The bare-USA default is the PolicySettings default — a drift guard."""
    from paa.config import PolicySettings
    from paa.skills.usa import _DEFAULT_ALWAYS_GATE_RISK_PROFILE

    assert _DEFAULT_ALWAYS_GATE_RISK_PROFILE == 0.90
    assert PolicySettings().always_gate_risk_profile == 0.90
