"""Shared harness launcher unifying thread segments and delegated subagents (#301).

Both ``ThreadEngine.run_segment`` and the orchestrator's external subagent
adapters (``CommandSubagentAdapter`` and ``AcpSubagentAdapter``) resolve
bindings from ``paa.thread.harness``, check backend compatibility, verify
the installed binary version against the binding's declared range, and
launch contained processes (either directly through ``Sandbox.run`` or
through ``RecorderCore.record``).

``HarnessRunner`` is the single execution seam for that shared lifecycle so
preflight checks, env handling, sandbox specs, and recorder wiring cannot
drift across control planes.

A recorded thread segment (``paa thread run --record``) routes the vendor's
tool calls through ``paa record proxy`` (#415): ``prepare`` allocates the run
dir *before* the argv/env are built — so a binding can point the vendor's
MCP door at a config inside it — and ``execute`` writes that config there and
records under the same run id, so the evidence and the door share one dir.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from paa.recorder.core import (
    MCP_SERVERS_CONFIG_NAME,
    OPENCODE_MCP_CONFIG_NAME,
    RecorderCore,
    mcp_servers_config_json,
    opencode_mcp_config_json,
)
from paa.sandbox.base import Sandbox, SandboxResult, SandboxSpec
from paa.thread.harness import BindingContext, HarnessBinding, get_binding


@dataclass(frozen=True, slots=True)
class HarnessLaunchRequest:
    """Parameters describing one verified harness launch."""

    harness_name: str
    workspace: Path
    thread_id: str
    segment_id: str
    timeout_s: float
    memory_mb: int = 512
    cpu_cores: float | None = None
    allow_network: bool = False
    task_prompt: str = ""
    approve_for_me: bool = False
    env_override: Mapping[str, str] | None = None
    parent_task_id: str | None = None
    record: bool = False
    goal: str = ""
    quiet: bool = False
    verify_version: bool = True


@dataclass(frozen=True, slots=True)
class PreparedHarness:
    """Verified binding, resolved argv, and child environment ready to launch."""

    binding: HarnessBinding
    argv: tuple[str, ...]
    env: dict[str, str]
    context: BindingContext
    record_run_id: str | None = None
    """The run a recorded launch records under — ``context.record_run_dir``'s id."""


@dataclass(frozen=True, slots=True)
class HarnessRunOutcome:
    """Result of executing a prepared harness launch."""

    binding: HarnessBinding
    result: SandboxResult
    record_run_dir: Path | None = None
    observe_bundle_path: Path | None = None


@dataclass(frozen=True, slots=True)
class HarnessRunner:
    """Single owner for verified harness preflight, version probe, and launch."""

    sandbox: Sandbox
    recorder: RecorderCore | None = None
    home: Path | None = None

    def _recorder(self) -> RecorderCore | None:
        """The recorder a recorded launch runs under, or ``None`` when there is none.

        ``prepare`` and ``execute`` each need it — one to name the run dir,
        the other to record — and must agree on whether it exists, so the
        decision is made here once rather than in both halves.
        """
        if self.recorder is not None:
            return self.recorder
        if self.home is not None:
            return RecorderCore(self.sandbox, home=self.home)
        return None

    async def prepare(self, request: HarnessLaunchRequest) -> PreparedHarness:
        """Resolve a verified binding, check backend compatibility, and probe version."""
        binding = get_binding(request.harness_name, require_verified=True)
        binding.ensure_backend_can_run(self.sandbox)
        # A recorded launch's run dir is allocated before the argv/env are
        # built, so the binding can point the vendor's MCP door at the config
        # the execute half writes there; the same id is carried so the
        # recorder lands in that dir and nowhere else (#415).
        record_run_id: str | None = None
        record_run_dir: Path | None = None
        if request.record:
            recorder = self._recorder()
            if recorder is not None:
                record_run_id = uuid.uuid4().hex
                record_run_dir = recorder.run_dir_for(record_run_id)
        context = BindingContext(
            workspace=request.workspace,
            thread_id=request.thread_id,
            segment_id=request.segment_id,
            task_prompt=request.task_prompt,
            approve_for_me=request.approve_for_me,
            record_run_dir=record_run_dir,
        )
        argv = binding.command_for(context)
        env = (
            dict(request.env_override)
            if request.env_override is not None
            else binding.env_for(context)
        )
        if request.verify_version:
            await binding.verify_installed_version(
                self.sandbox, binary=argv[0], env=env
            )
        return PreparedHarness(
            binding=binding,
            argv=argv,
            env=env,
            context=context,
            record_run_id=record_run_id,
        )

    async def execute(
        self, prepared: PreparedHarness, request: HarnessLaunchRequest
    ) -> HarnessRunOutcome:
        """Run an already-prepared harness through RecorderCore or Sandbox.run."""
        if request.record and (self.recorder is not None or self.home is not None):
            recorder = self._recorder()
            assert recorder is not None
            record_kwargs: dict[str, Any] = {
                "workspace": request.workspace,
                "timeout_s": request.timeout_s,
                "memory_mb": request.memory_mb,
                "child_env": prepared.env,
                "attest": False,
                "quiet": request.quiet,
            }
            if request.goal:
                record_kwargs["goal"] = request.goal
            record_run_dir = prepared.context.record_run_dir
            record_run_id = prepared.record_run_id
            if record_run_dir is not None and record_run_id is not None:
                # The config the argv/env name must exist before the vendor
                # launches, and the recorder must record under the id the dir
                # was allocated for — else the evidence lands in a run dir the
                # vendor was never pointed at (#415). ``opencode`` reads its
                # config through ``OPENCODE_CONFIG`` rather than an argv flag,
                # so it gets its own file; no other harness does.
                record_run_dir.mkdir(parents=True, exist_ok=True)
                (record_run_dir / MCP_SERVERS_CONFIG_NAME).write_text(
                    mcp_servers_config_json(record_run_dir),
                    encoding="utf-8",
                )
                if request.harness_name == "opencode":
                    (record_run_dir / OPENCODE_MCP_CONFIG_NAME).write_text(
                        opencode_mcp_config_json(record_run_dir),
                        encoding="utf-8",
                    )
                record_kwargs["run_id"] = record_run_id
            recorded = await recorder.record(
                prepared.argv,
                **record_kwargs,
            )
            return HarnessRunOutcome(
                binding=prepared.binding,
                result=recorded.result,
                record_run_dir=recorded.run_dir,
                observe_bundle_path=recorded.observe_bundle_path,
            )

        spec_kwargs: dict[str, Any] = {
            "command": prepared.argv,
            "workspace_path": request.workspace,
            "env": prepared.env,
            "timeout_seconds": request.timeout_s,
            "memory_mb": request.memory_mb,
            "allow_network": request.allow_network,
        }
        if request.cpu_cores is not None:
            spec_kwargs["cpu_cores"] = request.cpu_cores
        if request.parent_task_id is not None:
            spec_kwargs["parent_task_id"] = request.parent_task_id
        result = await self.sandbox.run(SandboxSpec(**spec_kwargs))
        return HarnessRunOutcome(binding=prepared.binding, result=result)

    async def run(self, request: HarnessLaunchRequest) -> HarnessRunOutcome:
        """Prepare and execute a verified harness launch in one call."""
        prepared = await self.prepare(request)
        return await self.execute(prepared, request)


__all__ = [
    "HarnessLaunchRequest",
    "HarnessRunOutcome",
    "HarnessRunner",
    "PreparedHarness",
]
