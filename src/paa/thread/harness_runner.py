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
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from paa.recorder.core import RecorderCore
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

    async def prepare(self, request: HarnessLaunchRequest) -> PreparedHarness:
        """Resolve a verified binding, check backend compatibility, and probe version."""
        binding = get_binding(request.harness_name, require_verified=True)
        binding.ensure_backend_can_run(self.sandbox)
        context = BindingContext(
            workspace=request.workspace,
            thread_id=request.thread_id,
            segment_id=request.segment_id,
            task_prompt=request.task_prompt,
            approve_for_me=request.approve_for_me,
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
        return PreparedHarness(binding=binding, argv=argv, env=env, context=context)

    async def execute(
        self, prepared: PreparedHarness, request: HarnessLaunchRequest
    ) -> HarnessRunOutcome:
        """Run an already-prepared harness through RecorderCore or Sandbox.run."""
        if request.record and (self.recorder is not None or self.home is not None):
            recorder = self.recorder
            if recorder is None:
                assert self.home is not None
                recorder = RecorderCore(self.sandbox, home=self.home)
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
