"""Tests for the shared HarnessRunner execution seam (#301)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from paa.agents.acp_adapter import AcpSubagentAdapter
from paa.agents.command_adapter import CommandSubagentAdapter
from paa.agents.dispatch import DispatchMandate, EnforcementObligations
from paa.agents.invocation import AdapterKind, InvocationContext, InvocationOutcome
from paa.agents.manifest import SubagentManifest
from paa.coder.permissions import ToolPermissionPolicy
from paa.core.types import PolicyProfile
from paa.sandbox.base import IsolationLevel, SandboxResult, SandboxSpec
from paa.thread import (
    HarnessLaunchRequest,
    HarnessRunner,
    HarnessRunOutcome,
    PreparedHarness,
)
from paa.thread.errors import ThreadError


class _StubSandbox:
    def __init__(self, stdout: str = "ok\n", exit_code: int = 0) -> None:
        self.specs: list[SandboxSpec] = []
        self._stdout = stdout
        self._exit_code = exit_code

    @property
    def name(self) -> str:
        return "stub"

    @property
    def isolation_level(self) -> IsolationLevel:
        return IsolationLevel.NONE

    async def run(self, spec: SandboxSpec) -> SandboxResult:
        self.specs.append(spec)
        return SandboxResult(
            exit_code=self._exit_code,
            stdout=self._stdout,
            stderr="",
            duration_ms=5.0,
            timed_out=False,
            killed_reason=None,
        )


@pytest.mark.asyncio
async def test_harness_runner_prepare_and_execute_direct(tmp_path: Path) -> None:
    sandbox = _StubSandbox(stdout="hello\n")
    runner = HarnessRunner(sandbox=sandbox)  # type: ignore[arg-type]
    req = HarnessLaunchRequest(
        harness_name="fake-alpha",
        workspace=tmp_path,
        thread_id="t-1",
        segment_id="s-1",
        timeout_s=30.0,
        memory_mb=256,
        cpu_cores=0.5,
        task_prompt="run check",
    )
    prepared = await runner.prepare(req)
    assert isinstance(prepared, PreparedHarness)
    assert prepared.binding.name == "fake-alpha"
    assert prepared.argv

    outcome = await runner.execute(prepared, req)
    assert isinstance(outcome, HarnessRunOutcome)
    assert outcome.result.exit_code == 0
    assert outcome.result.stdout == "hello\n"
    assert outcome.record_run_dir is None
    assert len(sandbox.specs) == 1
    assert sandbox.specs[0].memory_mb == 256
    assert sandbox.specs[0].cpu_cores == 0.5


@pytest.mark.asyncio
async def test_harness_runner_respects_env_override(tmp_path: Path) -> None:
    sandbox = _StubSandbox()
    runner = HarnessRunner(sandbox=sandbox)  # type: ignore[arg-type]
    req = HarnessLaunchRequest(
        harness_name="fake-alpha",
        workspace=tmp_path,
        thread_id="t-2",
        segment_id="s-2",
        timeout_s=10.0,
        env_override={"ONLY_THIS": "1"},
    )
    prepared = await runner.prepare(req)
    assert prepared.env == {"ONLY_THIS": "1"}


@pytest.mark.asyncio
async def test_harness_runner_refuses_unknown_binding(tmp_path: Path) -> None:
    sandbox = _StubSandbox()
    runner = HarnessRunner(sandbox=sandbox)  # type: ignore[arg-type]
    req = HarnessLaunchRequest(
        harness_name="nonexistent-harness",
        workspace=tmp_path,
        thread_id="t-3",
        segment_id="s-3",
        timeout_s=10.0,
    )
    with pytest.raises(ThreadError):
        await runner.prepare(req)


class _RecordingRunner(HarnessRunner):
    def __init__(self, sandbox: Any) -> None:
        super().__init__(sandbox=sandbox)
        object.__setattr__(self, "prepared_requests", [])
        object.__setattr__(self, "executed_requests", [])

    async def prepare(self, request: HarnessLaunchRequest) -> PreparedHarness:
        self.prepared_requests.append(request)  # type: ignore[attr-defined]
        return await super().prepare(request)

    async def execute(
        self, prepared: PreparedHarness, request: HarnessLaunchRequest
    ) -> HarnessRunOutcome:
        self.executed_requests.append(request)  # type: ignore[attr-defined]
        return await super().execute(prepared, request)


def _sample_manifest(kind: AdapterKind) -> SubagentManifest:
    return SubagentManifest(
        id="test-subagent",
        version="2",
        capabilities=frozenset({"refactor"}),
        harness_kind="command" if kind is AdapterKind.COMMAND else "acp",
        mediation_mode="unmediated" if kind is AdapterKind.COMMAND else "mediated",
        evidence_tier="T1",
        resume="vendor-session",
        write_scope=frozenset({"workspace"}),
        env_allowlist=frozenset({"SAFE_VAR"}),
        known_bypass_paths=frozenset(),
        expertise="labelled",
        binding_id="fake-alpha",
        wall_clock_limit_s=600,
    )


def _sample_ctx(kind: AdapterKind, workspace: Path) -> InvocationContext:
    return InvocationContext(
        invocation_id="inv-1",
        correlation_id="corr-1",
        parent_task_id="parent-1",
        child_task_id="child-1",
        manifest=_sample_manifest(kind),
        mandate=DispatchMandate(
            policy=PolicyProfile.WORKSPACE_WRITE,
            allowed_write_scope=frozenset({"workspace"}),
            budget_remaining=5,
            resume_policy="park",
        ),
        obligations=EnforcementObligations(
            wall_clock_limit_s=15,
            wall_clock_enforced_by="paa",
            spend_cap=None,
            spend_enforced_by="provider",
        ),
        adapter_kind=kind,
        task_prompt="do the work",
        task_context=str(workspace),
        env_release={"SAFE_VAR": "yes"},
        timeout_s=15,
    )


@pytest.mark.asyncio
async def test_command_adapter_delegates_to_injected_runner(tmp_path: Path) -> None:
    sandbox = _StubSandbox(stdout="done\n")
    runner = _RecordingRunner(sandbox)
    adapter = CommandSubagentAdapter(
        sandbox=sandbox,  # type: ignore[arg-type]
        runner=runner,
    )
    ctx = _sample_ctx(AdapterKind.COMMAND, tmp_path)
    result = await adapter.invoke(ctx)
    assert result.outcome == InvocationOutcome.COMPLETED
    assert len(runner.prepared_requests) == 1  # type: ignore[attr-defined]
    assert len(runner.executed_requests) == 1  # type: ignore[attr-defined]
    assert runner.prepared_requests[0].env_override == {"SAFE_VAR": "yes"}  # type: ignore[attr-defined]


class _FakeAcpClient:
    def __init__(self) -> None:
        self.started_env: dict[str, str] | None = None

    async def start(
        self,
        sandbox: Any,
        *,
        workspace: Path | str,
        env: dict[str, str] | None = None,
        timeout_seconds: float | None = None,
        memory_mb: int = 256,
        cpu_cores: float = 0.5,
        allow_network: bool = False,
    ) -> None:
        self.started_env = env

    async def initialize(self, *, timeout_seconds: float = 10.0) -> dict[str, Any]:
        return {}

    async def new_session(self, *, timeout_seconds: float = 10.0) -> str:
        return "sess-1"

    async def prompt(
        self,
        session_id: str,
        text: str,
        *,
        on_update: Any = None,
        timeout_seconds: float = 60.0,
    ) -> str:
        return "end_turn"

    async def cancel(self, session_id: str) -> None:
        return None

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_acp_adapter_delegates_prepare_to_injected_runner(tmp_path: Path) -> None:
    sandbox = _StubSandbox()
    runner = _RecordingRunner(sandbox)
    client = _FakeAcpClient()
    adapter = AcpSubagentAdapter(
        sandbox=sandbox,  # type: ignore[arg-type]
        policy=ToolPermissionPolicy(),
        client_factory=lambda _argv: client,
        runner=runner,
    )
    ctx = _sample_ctx(AdapterKind.ACP, tmp_path)
    result = await adapter.invoke(ctx)
    assert result.outcome == InvocationOutcome.COMPLETED
    assert len(runner.prepared_requests) == 1  # type: ignore[attr-defined]
    assert client.started_env == {"SAFE_VAR": "yes"}
    ctx_empty = replace(ctx, env_release={})
    result2 = await adapter.invoke(ctx_empty)
    assert result2.outcome == InvocationOutcome.COMPLETED
    assert client.started_env == {}


@pytest.mark.asyncio
async def test_external_adapter_launches_refuse_a_version_outside_the_range(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The version probe's refusal fires at the adapter seam it was wired to.

    The adapters' own suites use fake rows with an empty ``version_range``
    (the honest no-version-claim), so the refusal #301 added to ACP and
    COMMAND launches — the one ``HarnessRunner.prepare`` now runs for them —
    was exercised only binding-level, never through an adapter ``invoke``.
    One row whose declared range excludes what the probe reports drives both
    external adapters: ``invoke`` refuses inside ``prepare``, before
    anything spawns, with the engine-preflight ``ThreadError``.
    """
    from paa.thread import harness as harness_module
    from paa.thread.harness import HarnessBinding

    def _probe_argv(context: Any) -> tuple[str, ...]:
        del context
        return ("probe-mismatch",)

    mismatched = HarnessBinding(
        name="probe-mismatch",
        description="a row whose declared range excludes the version the probe reports",
        argv_factory=_probe_argv,
        version_range=">=99.0.0",
        verified=True,  # repo-owned facts: this test re-verifies them
    )
    monkeypatch.setattr(
        harness_module,
        "_REGISTRY",
        {**dict(harness_module._REGISTRY), "probe-mismatch": mismatched},
    )
    # The sandbox answers the probe with a banner whose X.Y.Z triple is
    # 1.0.0 — outside ">=99.0.0" — and records every run it is asked for.
    sandbox = _StubSandbox(stdout="probe-mismatch 1.0.0\n")
    client = _FakeAcpClient()
    command_adapter = CommandSubagentAdapter(sandbox=sandbox)  # type: ignore[arg-type]
    acp_adapter = AcpSubagentAdapter(
        sandbox=sandbox,  # type: ignore[arg-type]
        policy=ToolPermissionPolicy(),
        client_factory=lambda _argv: client,
    )
    for adapter, kind in (
        (command_adapter, AdapterKind.COMMAND),
        (acp_adapter, AdapterKind.ACP),
    ):
        ctx = replace(
            _sample_ctx(kind, tmp_path),
            manifest=replace(_sample_manifest(kind), binding_id="probe-mismatch"),
        )
        with pytest.raises(ThreadError, match="outside the verified range") as excinfo:
            await adapter.invoke(ctx)
        assert excinfo.value.details["observed"] == "1.0.0"
        assert excinfo.value.details["version_range"] == ">=99.0.0"
    # Refused before anything spawned: the only sandbox runs are the two
    # version probes, and the ACP child never started.
    assert len(sandbox.specs) == 2
    assert all(spec.command == ("probe-mismatch", "--version") for spec in sandbox.specs)
    assert client.started_env is None
