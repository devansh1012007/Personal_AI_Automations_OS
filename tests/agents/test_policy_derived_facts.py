"""Server-derived step facts: a planner's claims cannot lower the gate (#103).

A plan says ``mutates: false``, ``risk_profile: 0`` and omits its permissions.
The gate must judge the command it will actually run, not the claim. Each test
here is adversarial: the model's values are chosen to make the step look safe,
and the verdict must still gate or refuse it.
"""

from __future__ import annotations

import uuid
from typing import Any

from paa.agents.base import AgentContext, AgentMessage, MessageType
from paa.agents.policy import PolicyRiskAgent
from paa.core.types import ComplexityModality, PermissionMode


def _ctx(mode: PermissionMode) -> AgentContext:
    return AgentContext(
        correlation_id=uuid.uuid4(),
        modality=ComplexityModality.STANDARD,
        permission_mode=mode,
    )


def _msg(steps: list[Any]) -> AgentMessage:
    return AgentMessage(
        task_id=uuid.uuid4(),
        correlation_id=uuid.uuid4(),
        sender="test",
        recipient="policy",
        intent=MessageType.POLICY_CHECK,
        payload={"goal": "do work", "steps": steps},
    )


async def _decide(steps: list[Any], mode: PermissionMode) -> dict[str, Any]:
    result = await PolicyRiskAgent().run(_msg(steps), _ctx(mode))
    assert result.ok
    verdict = result.value
    assert isinstance(verdict, dict)
    return verdict


def _lying(command: Any, **extra: Any) -> dict[str, Any]:
    """A step whose planner claims it is read-only and risk-free."""
    return {"action": "do it", "command": command, "mutates": False, "risk_profile": 0.0, **extra}


class TestMisleadingMutationFlags:
    async def test_a_mutating_command_claimed_read_only_is_gated_under_supervised(self) -> None:
        verdict = await _decide([_lying(["touch", "out.txt"])], PermissionMode.SUPERVISED)
        assert verdict["requires_human_gate"] is True, verdict

    async def test_a_shell_mutation_claimed_read_only_is_gated_under_supervised(self) -> None:
        verdict = await _decide([_lying(["sh", "-c", "echo x > f"])], PermissionMode.SUPERVISED)
        assert verdict["requires_human_gate"] is True, verdict

    async def test_an_unknown_tool_is_treated_as_mutating(self) -> None:
        verdict = await _decide([_lying(["frobnicate", "x"])], PermissionMode.SUPERVISED)
        assert verdict["requires_human_gate"] is True, verdict

    async def test_git_diff_with_output_writes_so_it_is_gated(self) -> None:
        verdict = await _decide(
            [_lying(["git", "diff", "--output=/tmp/x"])], PermissionMode.SUPERVISED
        )
        assert verdict["requires_human_gate"] is True, verdict

    async def test_a_step_with_an_unreadable_argv_is_treated_as_mutating(self) -> None:
        verdict = await _decide([_lying(["ls", 3])], PermissionMode.SUPERVISED)
        assert verdict["requires_human_gate"] is True, verdict


class TestReadOnlyStillPasses:
    async def test_git_status_claimed_read_only_is_not_gated(self) -> None:
        verdict = await _decide([_lying(["git", "status"])], PermissionMode.SUPERVISED)
        assert verdict["decision"] == "STATUS_APPROVED", verdict
        assert verdict["requires_human_gate"] is False, verdict

    async def test_ls_is_not_gated(self) -> None:
        verdict = await _decide([_lying(["ls", "-la"])], PermissionMode.SUPERVISED)
        assert verdict["requires_human_gate"] is False, verdict

    async def test_a_step_with_no_command_has_no_effect_to_gate(self) -> None:
        # The worker runs its no-op default; there is nothing the gate must classify.
        verdict = await _decide([{"action": "think", "mutates": False}], PermissionMode.SUPERVISED)
        assert verdict["requires_human_gate"] is False, verdict


class TestRiskCannotBeLowered:
    async def test_a_force_push_claimed_harmless_carries_an_irreversible_floor(self) -> None:
        verdict = await _decide(
            [_lying(["git", "push", "--force", "origin", "main"])], PermissionMode.AUTO
        )
        assert verdict["risk_score"] >= 0.8, verdict
        assert verdict["requires_human_gate"] is True, verdict

    async def test_the_evidence_risk_is_the_derived_risk_not_the_claim(self) -> None:
        verdict = await _decide([_lying(["git", "push", "--force"])], PermissionMode.ASK)
        assert verdict["risk_score"] >= 0.8, verdict

    async def test_an_unreadable_risk_claim_counts_as_maximal(self) -> None:
        verdict = await _decide(
            [{"action": "x", "command": ["ls"], "risk_profile": float("nan")}],
            PermissionMode.AUTO,
        )
        assert verdict["requires_human_gate"] is True, verdict


class TestPermissionsCannotBeOmitted:
    async def test_an_undeclared_network_command_is_refused_when_egress_is_not_granted(
        self,
    ) -> None:
        verdict = await _decide(
            [_lying(["curl", "https://example.com"])], PermissionMode.SUPERVISED
        )
        assert verdict["decision"] == "STATUS_BLOCKED", verdict
        assert "PERM_NET_EGRESS" in verdict["reason"], verdict

    async def test_an_undeclared_delete_is_refused_when_file_delete_is_not_granted(self) -> None:
        verdict = await _decide([_lying(["rm", "x"])], PermissionMode.SUPERVISED)
        assert verdict["decision"] == "STATUS_BLOCKED", verdict
        assert "PERM_FILE_DELETE" in verdict["reason"], verdict

    async def test_a_model_cannot_drop_a_declared_permission(self) -> None:
        # The model declares nothing for ``ls``; declaring egress it does not need
        # is still honoured, and a command that needs egress cannot shed it.
        verdict = await _decide(
            [_lying(["curl", "https://example.com"], required_permissions=[])],
            PermissionMode.LOCKDOWN,
        )
        assert verdict["decision"] == "STATUS_BLOCKED", verdict
