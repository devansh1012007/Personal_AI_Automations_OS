"""The ACP subagent adapter, driven by a protocol-level fake client.

No real processes, no real ACP agent: :class:`_FakeAcpClient` implements the
same async surface :class:`paa.acp.client.AcpClient` exposes (start /
initialize / new_session / prompt / cancel / close), records the calls it
received and the env it was started with, and is configured per test to end
the turn a given way. The properties under test are the adapter's contract,
not the wire protocol: the honest outcome mapping, the exact env forwarding,
the verified-binding and wall-clock gates, the teardown ladder, and the
evidence tier — with the clock injected (a stepped fake), so no test ever
sleeps.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from paa.acp.protocol import INVALID_PARAMS, AcpError
from paa.agents.acp_adapter import (
    ADAPTER_BINDING_REFUSED,
    ADAPTER_NO_WORKSPACE,
    ADAPTER_WALL_CLOCK_UNBOUNDED,
    AcpSubagentAdapter,
    make_acp_client_factory,
)
from paa.agents.dispatch import DispatchMandate, EnforcementObligations
from paa.agents.invocation import AdapterKind, InvocationContext, InvocationOutcome
from paa.agents.manifest import SubagentManifest
from paa.core.errors import PaaError
from paa.ledger.store import LedgerStore
from paa.sandbox.base import IsolationLevel, Sandbox, SandboxResult, SandboxSpec
from paa.thread.harness import FAKE_ALPHA, BindingContext, HarnessBinding, get_binding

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


class _FakeAcpClient:
    """The AcpClient surface, faked at the protocol level.

    ``stop_reason`` is what the prompt turn answers; ``updates`` are the
    streamed session/update payloads the sink receives; ``error_at`` names
    the phase that raises ``error`` — how a lost pipe, an agent error and a
    nested per-call timeout are scripted without any real timing.
    """

    def __init__(
        self,
        *,
        stop_reason: str = "end_turn",
        updates: tuple[dict[str, Any], ...] = (),
        error_at: str | None = None,
        error: Exception | None = None,
    ) -> None:
        self.stop_reason = stop_reason
        self.updates = updates
        self.error_at = error_at
        self.error = error
        self.calls: list[str] = []
        self.started_env: dict[str, str] | None = None

    async def start(
        self,
        sandbox: Sandbox,
        *,
        workspace: Path | str,
        env: dict[str, str] | None = None,
        timeout_seconds: float | None = None,
        memory_mb: int = 256,
        cpu_cores: float = 0.5,
        allow_network: bool = False,
    ) -> None:
        self.calls.append("start")
        self.started_env = dict(env or {})
        if self.error_at == "start":
            assert self.error is not None
            raise self.error

    async def initialize(self, *, timeout_seconds: float = 10.0) -> dict[str, Any]:
        self.calls.append("initialize")
        if self.error_at == "initialize":
            assert self.error is not None
            raise self.error
        return {"protocolVersion": 1, "agentCapabilities": {}}

    async def new_session(self, *, timeout_seconds: float = 10.0) -> str:
        self.calls.append("new_session")
        if self.error_at == "new_session":
            assert self.error is not None
            raise self.error
        return "session-1"

    async def prompt(
        self,
        session_id: str,
        text: str,
        *,
        on_update: Any = None,
        timeout_seconds: float = 60.0,
    ) -> str:
        self.calls.append("prompt")
        for update in self.updates:
            if on_update is not None:
                await on_update(update)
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
    """A sandbox the ACP adapter would contain the child in.

    Never used for execution — the fake client never spawns — but a real
    :class:`~paa.sandbox.base.Sandbox` value, because the adapter hands it
    to the client's ``start`` unchanged.
    """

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


def _manifest(evidence_tier: str = "T2") -> SubagentManifest:
    return SubagentManifest(
        id="acp-child",
        version="3",
        capabilities=frozenset({"refactor"}),
        harness_kind="acp",
        mediation_mode="mediated",
        evidence_tier=evidence_tier,
        resume="park",
        write_scope=frozenset({_WS}),
        env_allowlist=frozenset({"PAA_TEST_VAR", "PAA_TEST_ABSENT"}),
        known_bypass_paths=frozenset({"declared bypass"}),
        expertise="labelled",
        binding_id="fake-alpha",
        wall_clock_limit_s=1800,
    )


def _mandate() -> DispatchMandate:
    from paa.core.types import PolicyProfile

    return DispatchMandate(
        policy=PolicyProfile.WORKSPACE_WRITE,
        allowed_write_scope=frozenset({_WS}),
        budget_remaining=5,
        resume_policy="park",
    )


def _obligations(wall_clock: int | None) -> EnforcementObligations:
    return EnforcementObligations(
        wall_clock_limit_s=wall_clock,
        wall_clock_enforced_by="paa",
        spend_cap=None,
        spend_enforced_by="paa",
    )


def _ctx(
    tmp_path: Path,
    *,
    env_release: dict[str, str] | None = None,
    timeout_s: int | None = 14,
    evidence_tier: str = "T2",
) -> InvocationContext:
    return InvocationContext(
        invocation_id="inv-1",
        correlation_id="corr-1",
        parent_task_id="parent-1",
        child_task_id="child-1",
        manifest=_manifest(evidence_tier),
        mandate=_mandate(),
        obligations=_obligations(timeout_s),
        adapter_kind=AdapterKind.ACP,
        task_prompt="do the bounded thing",
        timeout_s=timeout_s,
        env_release=env_release if env_release is not None else {"PAA_TEST_VAR": "v"},
        task_context=str(tmp_path),
    )


def _adapter(
    client: _FakeAcpClient,
    ledger: LedgerStore | None,
    *,
    clock: SteppedClock | None = None,
) -> tuple[AcpSubagentAdapter, list[tuple[str, ...]]]:
    """The adapter over the fake client, plus the argv the factory received."""
    factory_argv: list[tuple[str, ...]] = []

    def factory(command: tuple[str, ...]) -> _FakeAcpClient:
        factory_argv.append(command)
        return client

    from paa.coder.permissions import ToolPermissionPolicy

    adapter = AcpSubagentAdapter(
        sandbox=_RecordingSandbox(),
        policy=ToolPermissionPolicy(),
        ledger=ledger,
        client_factory=factory,
        clock=clock or SteppedClock(step=1.0),
    )
    return adapter, factory_argv


class TestHappyPath:
    async def test_end_turn_completes_and_attests_the_turn(self, tmp_path, ledger) -> None:
        client = _FakeAcpClient(
            updates=({"update": {"content": {"type": "text", "text": "done"}}},)
        )
        adapter, _ = _adapter(client, ledger)
        result = await adapter.invoke(_ctx(tmp_path))

        assert result.outcome is InvocationOutcome.COMPLETED
        assert result.exit_state == "end_turn"
        assert result.evidence_tier_achieved == "T2"
        assert result.result_text == "done"
        assert result.result_digest is not None
        assert result.detail == ""
        assert client.calls == ["start", "initialize", "new_session", "prompt", "close"]

    async def test_the_child_gets_exactly_ctx_env_release(self, tmp_path, ledger) -> None:
        client = _FakeAcpClient()
        adapter, _ = _adapter(client, ledger)
        await adapter.invoke(_ctx(tmp_path, env_release={"PAA_TEST_VAR": "v"}))

        assert client.started_env == {"PAA_TEST_VAR": "v"}

    async def test_the_argv_comes_from_the_verified_binding(self, tmp_path, ledger) -> None:
        client = _FakeAcpClient()
        adapter, factory_argv = _adapter(client, ledger)
        ctx = _ctx(tmp_path)
        await adapter.invoke(ctx)

        expected = get_binding("fake-alpha").command_for(
            BindingContext(
                workspace=Path(ctx.task_context),
                thread_id="corr-1",
                segment_id="inv-1",
            )
        )
        assert factory_argv == [expected]

    async def test_tier_is_capped_by_the_manifest_declared_tier(
        self, tmp_path, ledger
    ) -> None:
        client = _FakeAcpClient()
        adapter, _ = _adapter(client, ledger)
        result = await adapter.invoke(_ctx(tmp_path, evidence_tier="T1"))

        assert result.evidence_tier_achieved == "T1"

    async def test_no_ledger_wire_is_observed_only_t1(self, tmp_path) -> None:
        client = _FakeAcpClient()
        adapter, _ = _adapter(client, None)
        result = await adapter.invoke(_ctx(tmp_path))

        assert result.outcome is InvocationOutcome.COMPLETED
        assert result.evidence_tier_achieved == "T1"

    async def test_declared_and_binding_bypasses_are_recorded(
        self, tmp_path, ledger
    ) -> None:
        client = _FakeAcpClient()
        adapter, _ = _adapter(client, ledger)
        result = await adapter.invoke(_ctx(tmp_path))

        assert "declared bypass" in result.bypass_paths
        for path in FAKE_ALPHA.known_bypass_paths:
            assert path in result.bypass_paths


class TestOutcomeMapping:
    async def test_a_cancelled_turn_maps_to_cancelled(self, tmp_path, ledger) -> None:
        adapter, _ = _adapter(_FakeAcpClient(stop_reason="cancelled"), ledger)
        result = await adapter.invoke(_ctx(tmp_path))

        assert result.outcome is InvocationOutcome.CANCELLED
        assert result.exit_state == "cancelled"

    async def test_a_turn_with_no_usable_stop_reason_is_unknown(
        self, tmp_path, ledger
    ) -> None:
        adapter, _ = _adapter(_FakeAcpClient(stop_reason=""), ledger)
        result = await adapter.invoke(_ctx(tmp_path))

        assert result.outcome is InvocationOutcome.OUTCOME_UNKNOWN
        assert result.exit_state is None

    async def test_a_lost_pipe_mid_run_is_unknown_not_a_completion(
        self, tmp_path, ledger
    ) -> None:
        adapter, _ = _adapter(
            _FakeAcpClient(error_at="prompt", error=ConnectionError("stream closed")),
            ledger,
        )
        result = await adapter.invoke(_ctx(tmp_path))

        assert result.outcome is InvocationOutcome.OUTCOME_UNKNOWN
        assert result.result_digest is None

    async def test_an_agent_error_maps_to_failed(self, tmp_path, ledger) -> None:
        adapter, _ = _adapter(
            _FakeAcpClient(
                error_at="initialize",
                error=AcpError(INVALID_PARAMS, "version mismatch"),
            ),
            ledger,
        )
        result = await adapter.invoke(_ctx(tmp_path))

        assert result.outcome is InvocationOutcome.FAILED

    async def test_a_nested_client_timeout_with_budget_left_is_failed(
        self, tmp_path, ledger
    ) -> None:
        adapter, _ = _adapter(
            _FakeAcpClient(error_at="new_session", error=TimeoutError("stalled")),
            ledger,
        )
        result = await adapter.invoke(_ctx(tmp_path))

        assert result.outcome is InvocationOutcome.FAILED
        assert "TimeoutError" in result.detail


class TestWallClock:
    async def test_expiry_at_a_phase_boundary_is_timeout_and_reaps(
        self, tmp_path, ledger
    ) -> None:
        # Budget 14, step 2: each phase consumes two clock calls (the
        # budget assert and the remaining computation), so the grant runs
        # out exactly at the prompt-phase boundary — with a live session,
        # so the teardown ladder is cancel-then-close.
        client = _FakeAcpClient()
        adapter, _ = _adapter(client, ledger, clock=SteppedClock(step=2.0))
        result = await adapter.invoke(_ctx(tmp_path, timeout_s=14))

        assert result.outcome is InvocationOutcome.TIMEOUT
        assert result.exit_state is None
        assert client.calls == [
            "start",
            "initialize",
            "new_session",
            "cancel",
            "close",
        ]

    async def test_expiry_before_any_phase_closes_the_never_started_child(
        self, tmp_path, ledger
    ) -> None:
        # One clock step larger than the whole budget: the first budget
        # assert already sees the grant gone, before any phase's coroutine
        # is built.
        client = _FakeAcpClient()
        adapter, _ = _adapter(client, ledger, clock=SteppedClock(step=100.0))
        result = await adapter.invoke(_ctx(tmp_path, timeout_s=14))

        assert result.outcome is InvocationOutcome.TIMEOUT
        assert client.calls == ["close"]

    async def test_an_unbounded_wall_clock_is_refused_before_any_spawn(
        self, tmp_path, ledger
    ) -> None:
        client = _FakeAcpClient()
        adapter, _ = _adapter(client, ledger)
        with pytest.raises(PaaError) as excinfo:
            await adapter.invoke(_ctx(tmp_path, timeout_s=None))
        assert excinfo.value.details["reason"] == ADAPTER_WALL_CLOCK_UNBOUNDED
        assert client.calls == []


class TestRefusalsBeforeSpawn:
    async def test_an_unknown_binding_is_refused(self, tmp_path, ledger) -> None:
        client = _FakeAcpClient()
        adapter, _ = _adapter(client, ledger)
        ctx = _ctx(tmp_path)
        bad = replace(ctx, manifest=replace(ctx.manifest, binding_id="no-such-binding"))
        with pytest.raises(PaaError) as excinfo:
            await adapter.invoke(bad)
        assert excinfo.value.details["reason"] == ADAPTER_BINDING_REFUSED
        assert client.calls == []

    async def test_an_unverified_binding_is_refused(
        self, tmp_path, ledger, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from paa.thread import harness as harness_module

        unverified = HarnessBinding(
            name="unverified-acp",
            description="a row whose facts carry no verification marker",
            argv_factory=lambda context: ("true",),
        )
        monkeypatch.setattr(
            harness_module,
            "_REGISTRY",
            {**dict(harness_module._REGISTRY), "unverified-acp": unverified},
        )
        client = _FakeAcpClient()
        adapter, _ = _adapter(client, ledger)
        ctx = _ctx(tmp_path)
        bad = replace(ctx, manifest=replace(ctx.manifest, binding_id="unverified-acp"))
        with pytest.raises(PaaError) as excinfo:
            await adapter.invoke(bad)
        assert excinfo.value.details["reason"] == ADAPTER_BINDING_REFUSED
        assert client.calls == []

    async def test_an_undeclared_workspace_is_refused(self, tmp_path, ledger) -> None:
        client = _FakeAcpClient()
        adapter, _ = _adapter(client, ledger)
        ctx = replace(_ctx(tmp_path), task_context="")
        with pytest.raises(PaaError) as excinfo:
            await adapter.invoke(ctx)
        assert excinfo.value.details["reason"] == ADAPTER_NO_WORKSPACE
        assert client.calls == []


class _StallingCancelClient(_FakeAcpClient):
    """A client whose ``cancel`` parks until released, so a second
    cancellation can be delivered while the ladder is mid-step."""

    def __init__(self) -> None:
        super().__init__(stop_reason="cancelled")
        self.cancel_entered = asyncio.Event()
        self.release = asyncio.Event()

    async def cancel(self, session_id: str) -> None:
        self.calls.append("cancel")
        self.cancel_entered.set()
        await self.release.wait()

    async def close(self) -> Any:
        self.calls.append("close")
        return None


class TestTeardown:
    async def test_the_teardown_runs_on_every_exit(self, tmp_path, ledger) -> None:
        clients = (
            _FakeAcpClient(),
            _FakeAcpClient(stop_reason="cancelled"),
            _FakeAcpClient(error_at="prompt", error=ConnectionError("lost")),
            _FakeAcpClient(error_at="initialize", error=AcpError(INVALID_PARAMS, "no")),
        )
        for client in clients:
            adapter, _ = _adapter(client, ledger)
            await adapter.invoke(_ctx(tmp_path))
            assert client.calls[-1] == "close", client.calls

    async def test_a_second_cancellation_during_the_ladder_still_closes(
        self, tmp_path, ledger
    ) -> None:
        # The parent cancels again while the ladder is parked inside
        # cancel() (the wall-clock path tears down with the turn still in
        # flight, so cancel-first runs): a bare suppress(Exception) does
        # not catch the CancelledError that lands on that await, so the
        # ladder used to abort halfway and the ACP process outlived the
        # run that owns it. Each step is shielded now: the second
        # cancellation is absorbed, the run's own fate stands, and
        # cancel→close completes.
        client = _StallingCancelClient()
        adapter, _ = _adapter(
            client, ledger, clock=SteppedClock(step=2.0)
        )
        task = asyncio.create_task(adapter.invoke(_ctx(tmp_path, timeout_s=14)))
        await asyncio.wait_for(client.cancel_entered.wait(), timeout=5)
        assert client.calls == ["start", "initialize", "new_session", "cancel"]

        task.cancel()
        # One loop pass delivers the cancellation at exactly the await the
        # ladder is suspended on; the fake's release then lets the
        # shielded cancel step finish.
        await asyncio.sleep(0)
        client.release.set()
        result = await asyncio.wait_for(task, timeout=5)

        assert result.outcome is InvocationOutcome.TIMEOUT
        assert result.exit_state is None
        assert client.calls == ["start", "initialize", "new_session", "cancel", "close"]


class TestClientFactorySeam:
    async def test_the_default_factory_wires_a_real_client(self, ledger) -> None:
        from paa.acp.client import AcpClient
        from paa.coder.permissions import ToolPermissionPolicy

        policy = ToolPermissionPolicy()
        client = make_acp_client_factory(policy, ledger)(("agent-binary",))
        assert isinstance(client, AcpClient)

    async def test_the_binding_gate_reuses_the_thread_registry(self, tmp_path) -> None:
        # The verified binding the manifest names is the thread harness
        # registry's own row — the same one ThreadEngine launches segments
        # under, require_verified and all.
        binding = get_binding("fake-alpha", require_verified=True)
        assert isinstance(binding, HarnessBinding)
