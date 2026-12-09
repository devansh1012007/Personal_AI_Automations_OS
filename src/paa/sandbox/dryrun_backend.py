"""A sandbox that executes nothing and records what would have run.

Two uses, both real:

**SUPERVISED planning-only mode.** ``PermissionMode.SUPERVISED`` grants
``PERM_SANDBOX_RUN`` but gates every mutation on a human. Planning a task end
to end and showing the operator the exact argv, limits and workspace *before*
anything executes is the point of that mode; this backend is what makes the
plan inspectable without a side effect.

**Deterministic tests.** Every other backend depends on a real process, real
timing and a real filesystem. Tests of the layers *above* the sandbox — policy,
orchestration, ledger — need none of that, and would otherwise be slow and
flaky in proportion to how much of the stack they touch.

Isolation level is :attr:`~paa.sandbox.base.IsolationLevel.NONE`: nothing runs,
so there is nothing to contain. That is the honest reading, and it also means a
policy layer that requires real containment will correctly refuse to accept
this backend for live work.
"""

from __future__ import annotations

from typing import Any

import structlog

from paa.core.errors import SandboxError
from paa.sandbox.base import (
    IsolationLevel,
    Sandbox,
    SandboxResult,
    SandboxSession,
    SandboxSpec,
    build_child_env,
)

__all__ = ["DryRunSandbox"]

log = structlog.get_logger(__name__)


class DryRunSandbox(Sandbox):
    """Records invocations and returns a canned success.

    The recorded environment is the *real* one
    :func:`~paa.sandbox.base.build_child_env` would construct — pointed at
    the workspace **as the execution backends resolve it** (expanduser plus
    resolve, what :func:`~paa.sandbox.base.resolve_workspace` yields), so a
    test can assert on env-isolation behaviour without spawning anything —
    the property under test is the env construction, not the process. The
    workspace itself is still neither validated nor required to exist: only
    the env's ``HOME``/``TEMP``/``TMPDIR`` values mirror the resolved form a
    run would actually deliver, because those values are exactly what such a
    test asserts against.
    """

    def __init__(
        self,
        *,
        exit_code: int = 0,
        stdout: str = "",
        stderr: str = "",
        duration_ms: float = 0.0,
    ) -> None:
        self._exit_code = exit_code
        self._stdout = stdout
        self._stderr = stderr
        self._duration_ms = duration_ms
        self.invocations: list[dict[str, Any]] = []

    @property
    def name(self) -> str:
        return "dryrun"

    @property
    def isolation_level(self) -> IsolationLevel:
        return IsolationLevel.NONE

    def describe(self) -> dict[str, Any]:
        """Backend identity, plus the network fact the doctor renders.

        Nothing executes here, so there is no network posture to assert — the
        honest tri-state value is ``None`` (unknown), not a fabricated
        "blocked". The row still renders, so an operator reading a dry-run
        deployment sees "network: unknown" rather than a missing row that
        implies confinement (SPEC §8.2.6).
        """
        described = super().describe()
        described["allow_network"] = None
        return described

    async def healthcheck(self) -> bool:
        """Always healthy — there is nothing that could be unhealthy."""
        return True

    async def run(self, spec: SandboxSpec) -> SandboxResult:
        """Record the invocation and return the canned result.

        The workspace is deliberately **not** resolved-validated or required
        to exist: planning happens before a workspace is provisioned, and
        refusing to plan against a not-yet-created directory would defeat the
        purpose. The recorded ``workspace_path`` is the raw spec value for the
        same reason — but the recorded *environment* is built the way a real
        backend builds it, with the workspace **resolved** (expanduser plus
        resolve) handed to :func:`~paa.sandbox.base.build_child_env`, because
        every execution backend passes a resolved workspace there and the
        recorded env is supposed to be the one a run would actually deliver.
        """
        # The command is held in a local so the log line below can slice it
        # without reaching back into the recorded mapping, whose values are
        # heterogeneous by construction and therefore untyped.
        command = list(spec.command)
        # The env a real backend would construct: same allowlist rules, with
        # the workspace in the resolved form ``resolve_workspace`` yields on
        # the execution paths. ``resolve()`` needs no existence check, so the
        # planning-before-provisioning use above is untouched.
        child_env = build_child_env(
            spec, workspace=spec.workspace_path.expanduser().resolve()
        )
        record = {
            "command": command,
            "workspace_path": str(spec.workspace_path),
            "read_only_mounts": [str(p) for p in spec.read_only_mounts],
            "env": child_env,
            "env_keys": sorted(child_env),
            "memory_mb": spec.memory_mb,
            "cpu_cores": spec.cpu_cores,
            "timeout_seconds": spec.timeout_seconds,
            "allow_network": spec.allow_network,
            "recursion_depth": spec.recursion_depth,
            "parent_task_id": spec.parent_task_id,
        }
        self.invocations.append(record)
        log.info(
            "sandbox.dryrun.recorded",
            command=command[:3],
            workspace=record["workspace_path"],
            depth=spec.recursion_depth,
        )
        return SandboxResult(
            exit_code=self._exit_code,
            stdout=self._stdout,
            stderr=self._stderr,
            duration_ms=self._duration_ms,
            peak_rss_mb=None,
            timed_out=False,
            killed_reason=None,
            truncated_output=False,
            backend=self.name,
            isolation_level=self.isolation_level,
            memory_enforcement="none",
        )

    @property
    def last_invocation(self) -> dict[str, Any] | None:
        return self.invocations[-1] if self.invocations else None

    async def open(self, spec: SandboxSpec) -> SandboxSession:
        """Refused: nothing executes here, so there is no child to talk to.

        A duplex session's entire point is a live child at the other end of
        the pipes. Faking one would hand the caller a session object whose
        every ``read`` reports a stream nobody is writing and whose
        ``close`` reports the death of a process that never existed —
        plausible-looking lies in both directions. The honest answer is the
        refusal, and a caller branching on it routes to a backend that can
        actually spawn the child, exactly as it already branches on this
        backend's ``IsolationLevel.NONE`` before trusting it with work.
        """
        raise SandboxError(
            "the dry-run backend executes nothing, so it cannot open a duplex session",
            backend=self.name,
            workspace_path=str(spec.workspace_path),
        )

    def reset(self) -> None:
        self.invocations.clear()
