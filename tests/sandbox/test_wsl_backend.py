"""The WSL backend's self-report and command assembly.

The WSL backend cannot run on a POSIX host — ``wsl.exe`` does not exist
there — so nothing here starts a distribution. Two things *can* be checked
on any host:

* the backend's **report**, whose one job in this file is to say, out loud,
  that the container backend's start budget is not this backend's money;
* the **command assembly** — ``_build_inner_command`` is pure string logic
  that the distro would run through ``sh -c``, so the same interpreter on
  this host can execute what the distro would have executed and observe the
  containment behaviour directly.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from paa.config import SandboxSettings
from paa.sandbox.base import IsolationLevel, SandboxSpec
from paa.sandbox.wsl_backend import WslSandbox


def test_the_wsl_backend_says_it_has_no_start_phase() -> None:
    """The grace is the *container* backend's start budget.

    The WSL2 VM's own start happens in the (cached) health check, not per
    run, and a command inside the distro starts in milliseconds. There is no
    start phase here to budget, so the setting is neither spent nor folded
    into the work's timeout — and the report says so, because a setting that
    only one backend honours must not be applied to the others silently
    (ADR-0031).
    """
    sandbox = WslSandbox(SandboxSettings(container_start_grace_seconds=30.0))
    described = sandbox.describe()
    assert described["container_start_grace_seconds"] == 0
    assert "no start phase" in described["container_start_budget"]
    # And the backend still says what it is.
    assert described["backend"] == "wsl"
    assert described["isolation_level"] == IsolationLevel.NAMESPACE.name
    # Network posture is conditional (unshare probed at run time, spec-dependent),
    # so describe() reports it as unknown (None) — never a fabricated blocked.
    assert described["network_severed"] is None


def _spec(workspace: Path) -> SandboxSpec:
    """A one-shot spec whose workload announces itself when it runs."""
    return SandboxSpec(
        command=(sys.executable, "-c", "print('WORKLOAD-RAN')"),
        workspace_path=workspace,
        memory_mb=256,
        timeout_seconds=10.0,
    )


async def _run_as_the_distro_would(command: str) -> tuple[int, bytes, bytes]:
    """Execute the assembled command exactly as the distro would: ``sh -c``.

    The string ``_build_inner_command`` returns is the argument the backend
    hands to ``sh -c`` inside the distro; running it under this host's
    ``sh`` exercises the same shell semantics (the ``cd`` gate, the ulimit
    chain, the exec) without needing a WSL2 VM.
    """
    proc = await asyncio.create_subprocess_exec(
        "sh",
        "-c",
        command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=15.0)
    return (proc.returncode if proc.returncode is not None else -1), stdout, stderr


# ---------------------------------------------------------------------------
# The workspace gate — a cd the distro cannot make must fail CLOSED
# ---------------------------------------------------------------------------


class TestTheWorkspaceGateFailsClosed:
    async def test_a_cd_failure_is_fatal_not_an_open_jail(self, tmp_path: Path) -> None:
        """A workspace the distro cannot enter must fail the run, not move it.

        ``resolve_workspace`` validates the *Windows* side; the distro sees
        the workspace at its ``/mnt/<drive>/...`` translation, which can be
        missing over there (no drive mount, a directory moved on the host)
        even though the host path exists. The old ``cd <dir> && ulimit ...;
        exec ...`` shape short-circuited only the first ulimit when ``cd``
        failed — the ``ulimit -v`` memory cap — and still exec'd the
        workload: it ran in the wrong directory with no address-space cap,
        the textbook fail-open containment hole.
        """
        sb = WslSandbox()
        inner = sb._build_inner_command(
            _spec(tmp_path), "/mnt/c/workspaces/definitely-not-here", have_unshare=False
        )

        exit_code, stdout, _stderr = await _run_as_the_distro_would(inner)

        assert exit_code == 127, "a failed cd must fail the run, not move it"
        assert b"WORKLOAD-RAN" not in stdout, "the workload must not exec at all"

    async def test_a_workspace_the_distro_can_enter_still_runs(self, tmp_path: Path) -> None:
        """The fatal cd is not a hair trigger: an enterable workspace runs.

        The companion to the fail-closed test, so the fix cannot "pass" by
        refusing to run anything: with a directory that exists, the workload
        execs under the full limit chain and succeeds.
        """
        sb = WslSandbox()
        inner = sb._build_inner_command(_spec(tmp_path), str(tmp_path), have_unshare=False)

        exit_code, stdout, stderr = await _run_as_the_distro_would(inner)

        assert exit_code == 0, stderr.decode("utf-8", errors="replace")
        assert b"WORKLOAD-RAN" in stdout
