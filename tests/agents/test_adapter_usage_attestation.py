"""The typed usage attestation the external adapters now fill (T-307).

INV-06 §(a)1's C4 root fix put a typed, provenance-labelled
:class:`~paa.agents.invocation.InvocationUsage` on
:class:`~paa.agents.invocation.InvocationResult`; wave 2 made the internal
adapter fill it and the settle read it as authority. What stayed open was
the external arms (W2-TREV-02 R-W2-003): the ACP and command adapters
constructed no attestation at all, so the settle's note-parse bridge — a
strict string parse that exists only as a compatibility bridge — carried
every real external child. This suite pins the adoption: both external
adapters attest the explicit ``unavailable`` claim on *every* exit path
(their wires carry no usage vocabulary — the ACP protocol defines none and
a vendor CLI's argv defines no usage line — so the honest claim is "no
usage attested", never an invented count), the claim the settle reads as
honest-unknown, and the malformed shapes INV-06 §(d) says the child
boundary must refuse loudly (a bool, a float NaN, a string) are refused at
construction, never coerced into a real-looking count.

Reversal: with the adapter adoption reverted (``usage=None`` again), every
attestation assertion below fails; with the shape validation reverted, the
malformed-construction tests fail (the bool/NaN counts were accepted).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from paa.acp.protocol import INVALID_PARAMS, AcpError
from paa.agents.acp_adapter import AcpSubagentAdapter
from paa.agents.command_adapter import CommandSubagentAdapter
from paa.agents.dispatch import DispatchMandate, EnforcementObligations
from paa.agents.invocation import (
    AdapterKind,
    InvocationContext,
    InvocationOutcome,
    InvocationUsage,
)
from paa.agents.manifest import SubagentManifest
from paa.agents.orchestrator import _attested_usage_steps
from paa.core.errors import SandboxError
from paa.sandbox.base import IsolationLevel, Sandbox, SandboxResult, SandboxSpec

_WS = "workspace"


class SteppedClock:
    """A clock each call advances by one step — deterministic time, no sleeps."""

    def __init__(self, start: float = 0.0, step: float = 1.0) -> None:
        self.now = start
        self.step = step

    def __call__(self) -> float:
        value = self.now
        self.now += self.step
        return value


# -- the shared scaffolding (the adapter suites' own shapes) ---------------


class _FakeAcpClient:
    """The AcpClient surface, faked at the protocol level (no process)."""

    def __init__(
        self,
        *,
        stop_reason: str = "end_turn",
        error_at: str | None = None,
        error: Exception | None = None,
    ) -> None:
        self.stop_reason = stop_reason
        self.error_at = error_at
        self.error = error
        self.calls: list[str] = []

    async def start(self, sandbox: Sandbox, *, workspace, env=None,
                    timeout_seconds=None, memory_mb=256, cpu_cores=0.5,
                    allow_network=False) -> None:
        self.calls.append("start")
        if self.error_at == "start":
            assert self.error is not None
            raise self.error

    async def initialize(self, *, timeout_seconds: float = 10.0) -> dict[str, Any]:
        self.calls.append("initialize")
        if self.error_at == "initialize":
            assert self.error is not None
            raise self.error
        return {"protocolVersion": 1}

    async def new_session(self, *, timeout_seconds: float = 10.0) -> str:
        self.calls.append("new_session")
        if self.error_at == "new_session":
            assert self.error is not None
            raise self.error
        return "session-1"

    async def prompt(self, session_id: str, text: str, *, on_update=None,
                     timeout_seconds: float = 60.0) -> str:
        self.calls.append("prompt")
        if self.error_at == "prompt":
            assert self.error is not None
            raise self.error
        return self.stop_reason

    async def cancel(self, session_id: str) -> None:
        self.calls.append("cancel")

    async def close(self) -> Any:
        self.calls.append("close")
        return None


class _RecordingSandbox(Sandbox):
    """A real Sandbox value for the ACP adapter's containment fact."""

    @property
    def name(self) -> str:
        return "fake"

    @property
    def isolation_level(self) -> IsolationLevel:
        return IsolationLevel.NONE

    async def run(self, spec: SandboxSpec) -> SandboxResult:
        raise AssertionError("the ACP adapter never runs one-shot sandboxes")

    async def open(self, spec: SandboxSpec) -> Any:
        raise AssertionError("the ACP adapter opens no duplex session itself")

    async def healthcheck(self) -> bool:
        return True


class _FakeRunSandbox(Sandbox):
    """A sandbox that records the spec and scripts a one-shot result."""

    def __init__(
        self,
        *,
        exit_code: int | None = 0,
        timed_out: bool = False,
        killed_reason: str | None = None,
        run_error: Exception | None = None,
    ) -> None:
        self._exit_code = exit_code
        self._timed_out = timed_out
        self._killed_reason = killed_reason
        self._run_error = run_error

    @property
    def name(self) -> str:
        return "fake"

    @property
    def isolation_level(self) -> IsolationLevel:
        return IsolationLevel.NONE

    async def run(self, spec: SandboxSpec) -> SandboxResult:
        if self._run_error is not None:
            raise self._run_error
        return SandboxResult(
            exit_code=self._exit_code,
            stdout="",
            stderr="",
            duration_ms=1.0,
            timed_out=self._timed_out,
            killed_reason=self._killed_reason,
        )

    async def open(self, spec: SandboxSpec) -> Any:
        raise SandboxError("the fake sandbox opens no duplex session")

    async def healthcheck(self) -> bool:
        return True


def _acp_manifest() -> SubagentManifest:
    return SubagentManifest(
        id="acp-child",
        version="3",
        capabilities=frozenset({"refactor"}),
        harness_kind="acp",
        mediation_mode="mediated",
        evidence_tier="T2",
        resume="park",
        write_scope=frozenset({_WS}),
        env_allowlist=frozenset(),
        known_bypass_paths=frozenset(),
        expertise="labelled",
        binding_id="fake-alpha",
        wall_clock_limit_s=1800,
    )


def _cmd_manifest() -> SubagentManifest:
    return SubagentManifest(
        id="cmd-child",
        version="2",
        capabilities=frozenset({"refactor"}),
        harness_kind="command",
        mediation_mode="unmediated",
        evidence_tier="T1",
        resume="vendor-session",
        write_scope=frozenset({_WS}),
        env_allowlist=frozenset(),
        known_bypass_paths=frozenset(),
        expertise="labelled",
        binding_id="fake-alpha",
        wall_clock_limit_s=600,
    )


def _mandate() -> DispatchMandate:
    from paa.core.types import PolicyProfile

    return DispatchMandate(
        policy=PolicyProfile.WORKSPACE_WRITE,
        allowed_write_scope=frozenset({_WS}),
        budget_remaining=5,
        resume_policy="park",
    )


def _obligations() -> EnforcementObligations:
    return EnforcementObligations(
        wall_clock_limit_s=600,
        wall_clock_enforced_by="paa",
        spend_cap=None,
        spend_enforced_by="paa",
    )


def _acp_ctx(tmp_path: Path, *, timeout_s: int | None = 14) -> InvocationContext:
    return InvocationContext(
        invocation_id="inv-1",
        correlation_id="corr-1",
        parent_task_id="parent-1",
        child_task_id="child-1",
        manifest=_acp_manifest(),
        mandate=_mandate(),
        obligations=_obligations(),
        adapter_kind=AdapterKind.ACP,
        task_prompt="do the bounded thing",
        timeout_s=timeout_s,
        env_release={},
        task_context=str(tmp_path),
    )


def _cmd_ctx(tmp_path: Path) -> InvocationContext:
    return InvocationContext(
        invocation_id="inv-1",
        correlation_id="corr-1",
        parent_task_id="parent-1",
        child_task_id="child-1",
        manifest=_cmd_manifest(),
        mandate=_mandate(),
        obligations=_obligations(),
        adapter_kind=AdapterKind.COMMAND,
        task_prompt="read TASK.md and do the work",
        timeout_s=600,
        env_release={},
        task_context=str(tmp_path),
    )


def _acp_adapter(client: _FakeAcpClient) -> AcpSubagentAdapter:
    from paa.coder.permissions import ToolPermissionPolicy

    def factory(command: tuple[str, ...]) -> _FakeAcpClient:
        return client

    return AcpSubagentAdapter(
        sandbox=_RecordingSandbox(),
        policy=ToolPermissionPolicy(),
        ledger=None,
        client_factory=factory,
        clock=SteppedClock(step=1.0),
    )


def _assert_unavailable(usage: Any) -> None:
    """The explicit no-attestation claim, verbatim — never a zero."""
    assert isinstance(usage, InvocationUsage)
    assert usage.provenance == "unavailable"
    assert usage.prompt_tokens is None
    assert usage.completion_tokens is None
    assert usage.total_tokens is None
    assert usage.tokens_consumed is None


# -- the ACP adapter's adoption -------------------------------------------


class TestAcpUsageAttestation:
    async def test_every_exit_path_attests_unavailable(self, tmp_path) -> None:
        # COMPLETED, CANCELLED, OUTCOME_UNKNOWN (no stop reason), the lost
        # pipe, the agent error, the nested client timeout and the wall
        # clock's TIMEOUT all attest the same explicit claim — the wire
        # carries no usage vocabulary, so no exit path can attest a count.
        clients = (
            _FakeAcpClient(stop_reason="end_turn"),
            _FakeAcpClient(stop_reason="cancelled"),
            _FakeAcpClient(stop_reason=""),
            _FakeAcpClient(error_at="prompt", error=ConnectionError("lost")),
            _FakeAcpClient(
                error_at="initialize", error=AcpError(INVALID_PARAMS, "no")
            ),
            _FakeAcpClient(error_at="new_session", error=TimeoutError("stalled")),
        )
        for client in clients:
            result = await _acp_adapter(client).invoke(_acp_ctx(tmp_path))
            _assert_unavailable(result.usage)
            # The legacy rendering stays honest: no note is fabricated for a
            # child that attested nothing.
            assert result.usage_note is None

    async def test_the_wall_clock_timeout_attests_unavailable(self, tmp_path) -> None:
        adapter = AcpSubagentAdapter(
            sandbox=_RecordingSandbox(),
            policy=_ToolPermissionPolicy(),
            ledger=None,
            client_factory=lambda command: _FakeAcpClient(),
            clock=SteppedClock(step=100.0),
        )
        result = await adapter.invoke(_acp_ctx(tmp_path))
        assert result.outcome is InvocationOutcome.TIMEOUT
        _assert_unavailable(result.usage)

    async def test_the_unavailable_claim_settles_unknown_not_free(
        self,
    ) -> None:
        # The settle authority (INV-06 §(a)2): an ``unavailable`` attestation
        # is the explicit unknown — the reservation remains the charge, never
        # a zero released for free. This is the external arms' half of the
        # R-W2-002 gate: the bridge's job for ACP/command children is over.
        from paa.agents.invocation import InvocationResult

        result = InvocationResult(
            outcome=InvocationOutcome.COMPLETED,
            evidence_tier_achieved="T1",
            usage=InvocationUsage(provenance="unavailable"),
            usage_note=None,
        )
        assert _attested_usage_steps([result], reserved=5) is None


def _ToolPermissionPolicy() -> Any:
    from paa.coder.permissions import ToolPermissionPolicy

    return ToolPermissionPolicy()


# -- the command adapter's adoption ----------------------------------------


class TestCommandUsageAttestation:
    async def test_every_exit_path_attests_unavailable(self, tmp_path) -> None:
        # COMPLETED (exit 0), FAILED (non-zero exit, kill), TIMEOUT, the
        # spawn refusal (SandboxError → FAILED) and the post-spawn surprise
        # (OUTCOME_UNKNOWN) all funnel through the one construction site,
        # so the claim rides every fate alike.
        sandboxes = (
            _FakeRunSandbox(exit_code=0),
            _FakeRunSandbox(exit_code=3),
            _FakeRunSandbox(killed_reason="oom"),
            _FakeRunSandbox(timed_out=True),
            _FakeRunSandbox(run_error=SandboxError("no sandbox")),
            _FakeRunSandbox(run_error=RuntimeError("post-spawn surprise")),
        )
        for sandbox in sandboxes:
            adapter = CommandSubagentAdapter(
                sandbox=sandbox, clock=SteppedClock(step=1.0)
            )
            result = await adapter.invoke(_cmd_ctx(tmp_path))
            _assert_unavailable(result.usage)
            assert result.usage_note is None

    async def test_the_spawn_refused_child_still_attests_unavailable(
        self, tmp_path
    ) -> None:
        # Nothing ran, so nothing was spent — and the attestation still
        # says "no usage attested", not a zero: the adapter never observed
        # a count, and a zero would read to the settle as a free release.
        adapter = CommandSubagentAdapter(
            sandbox=_FakeRunSandbox(run_error=SandboxError("refused")),
            clock=SteppedClock(step=1.0),
        )
        result = await adapter.invoke(_cmd_ctx(tmp_path))
        assert result.outcome is InvocationOutcome.FAILED
        assert result.exit_state == "spawn_refused"
        _assert_unavailable(result.usage)


# -- the malformed child-boundary shapes (INV-06 §(d)) ---------------------


class TestInvocationUsageMalformedShapes:
    @pytest.mark.parametrize(
        "field", ["prompt_tokens", "completion_tokens", "total_tokens"]
    )
    def test_a_bool_count_is_refused(self, field: str) -> None:
        # A bool is an int in Python but never a count vocabulary value:
        # ``True`` arriving where a child's attested token count belongs
        # is a shape error, refused loudly rather than coerced to 1.
        with pytest.raises(ValueError, match="must be a non-negative integer count"):
            InvocationUsage(**{field: True})

    @pytest.mark.parametrize(
        "field", ["prompt_tokens", "completion_tokens", "total_tokens"]
    )
    def test_a_float_count_is_refused_nan_included(self, field: str) -> None:
        # NaN would poison every sum it enters (comparisons are always
        # False), and infinity is not a count; both are shape errors.
        for bad in (1.5, math.inf, math.nan):
            with pytest.raises(ValueError, match="must be a non-negative integer count"):
                InvocationUsage(**{field: bad})

    @pytest.mark.parametrize(
        "field", ["prompt_tokens", "completion_tokens", "total_tokens"]
    )
    def test_a_string_count_is_refused(self, field: str) -> None:
        with pytest.raises(ValueError, match="must be a non-negative integer count"):
            InvocationUsage(**{field: "12"})

    def test_negative_counts_stay_refused(self) -> None:
        # The wave-2 rule, unchanged: a negative is not a discount.
        with pytest.raises(ValueError, match="must be a non-negative count"):
            InvocationUsage(prompt_tokens=-1)

    def test_honest_constructions_still_construct(self) -> None:
        # The refusal must not over-reach: every honest shape constructs —
        # counts, the split, the total, the unknowns and the claims.
        usage = InvocationUsage(prompt_tokens=3, completion_tokens=9)
        assert usage.tokens_consumed == 12
        assert InvocationUsage(total_tokens=7).tokens_consumed == 7
        _assert_unavailable(InvocationUsage(provenance="unavailable"))
