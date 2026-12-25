"""Containment: pluggable sandbox backends and delegation limits.

RFC §13/§14 assume gVisor everywhere. gVisor cannot run on Windows, so this
package makes the containment substrate a *choice* with an honestly declared
:class:`~paa.sandbox.base.IsolationLevel`, rather than a single assumed
implementation whose absence would be silent.

Read :mod:`paa.sandbox.subprocess_backend` before deploying on Windows. Its
isolation is materially weaker than gVisor's and the docstring says exactly
where the gaps are. The comparison of the three backends that *can* run on
Windows — and the one to point untrusted skills at — is the table in
``docs/modules/sandbox.md`` (#88).

SPEC DEVIATION (docs/adr/0006, docs/adr/0009).
"""

from __future__ import annotations

import structlog

from paa.config import SandboxSettings
from paa.sandbox._win32 import IS_WINDOWS
from paa.sandbox.base import (
    IsolationLevel,
    Sandbox,
    SandboxResult,
    SandboxSession,
    SandboxSpec,
    assert_inside_workspace,
    build_child_env,
    resolve_workspace,
)
from paa.sandbox.docker_backend import DockerSandbox
from paa.sandbox.dryrun_backend import DryRunSandbox
from paa.sandbox.recursion import DelegationGraph, RecursionGuard
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.sandbox.watchdog import (
    HeartbeatTracker,
    ResourceSample,
    ResourceWatchdog,
    SamplerSource,
    WorkerLiveness,
    sample_rss_mb,
)
from paa.sandbox.wsl_backend import WslSandbox, to_wsl_path

__all__ = [
    "DelegationGraph",
    "DockerSandbox",
    "DryRunSandbox",
    "HeartbeatTracker",
    "IsolationLevel",
    "ProcessSandboxRefused",
    "RecursionGuard",
    "ResourceSample",
    "ResourceWatchdog",
    "SamplerSource",
    "Sandbox",
    "SandboxResult",
    "SandboxSession",
    "SandboxSpec",
    "SubprocessSandbox",
    "WorkerLiveness",
    "WslSandbox",
    "assert_inside_workspace",
    "build_backend",
    "build_child_env",
    "get_sandbox",
    "resolve_workspace",
    "sample_rss_mb",
    "to_wsl_path",
]

log = structlog.get_logger(__name__)

#: Preference order for ``backend="auto"``, strongest containment first.
#: Docker (possibly gVisor) beats WSL2 namespaces beats a bare host process.
_AUTO_ORDER = ("docker", "wsl", "subprocess")

#: The resource caps the process backend actually enforces on this host, as
#: the fallback warning names them (#88). ``PROCESS`` is one isolation level
#: with two different mechanisms under it — the Windows Job Object is a
#: kernel-enforced ceiling, the sampled watchdog is best-effort between
#: samples — and an operator reading that the walk degraded to ``PROCESS``
#: is deciding whether to install WSL2 or Docker, so the warning must say
#: *which* caps landed, not just the level. A function, not a module-level
#: constant, so it reads the platform constant at warning time and the
#: suite's Windows contract tests (which flip the constant) see the Windows
#: answer.
_JOB_OBJECT_CAPS = "Windows Job Object caps (kernel-enforced memory, kill-on-job-close)"
_WATCHDOG_CAPS = "sampled-RSS watchdog caps (best-effort memory only)"

#: What the fallback warning tells the operator to do about it: the remediation
#: is a *configured* backend, and the table in the module doc is the one place
#: that says which. Pointing the warning at ``docs/adr/0006`` pointed at a file
#: that does not exist in this tree — a remediation the reader cannot open.
_WEAK_ISOLATION_IMPACT = (
    "weaker than the WSL2 or Docker backends: the workload runs on the host "
    "kernel as the host user with the host network stack — safe against a "
    "confused agent, not a hostile one. For untrusted skills configure "
    "backend=wsl or backend=docker; see the Windows backend comparison "
    "table in docs/modules/sandbox.md"
)


def _process_caps() -> str:
    """The caps string for the fallback warning on *this* platform."""
    return _JOB_OBJECT_CAPS if IS_WINDOWS else _WATCHDOG_CAPS


class ProcessSandboxRefused(Exception):
    """An unattended door was offered advisory containment (P2-1).

    Raised by :func:`get_sandbox` when ``unattended=True``, the ``auto``
    walk can only land on a backend without real containment, and the
    ``PAA_ALLOW_PROCESS_SANDBOX`` escape hatch is unset. The message names
    the backend and the hatch; callers render it as their own named
    refusal. A ``PaaError`` subclass would import the core error module
    into the sandbox package at module scope — this module deliberately
    imports nothing from ``paa.core`` — so the class stands alone and the
    CLI doors translate it.
    """

    def __init__(self, *, backend: str, isolation: str) -> None:
        self.backend = backend
        self.isolation = isolation
        super().__init__(
            f"auto can only select the {backend!r} backend ({isolation} isolation — "
            "advisory containment: a workspace jail, same kernel, user and "
            "network stack as the host, docs/adr/0006) and this run is "
            "unattended; nobody is watching the degradation. Set "
            "PAA_ALLOW_PROCESS_SANDBOX=1 to accept advisory containment "
            "explicitly, or configure a real backend (docker/wsl)"
        )


def build_backend(name: str, settings: SandboxSettings | None = None) -> Sandbox:
    """Construct one named backend without probing its health.

    Synchronous, so callers that already know what they want (tests, an
    explicit config) do not have to be async just to build an object.
    """
    settings = settings or SandboxSettings()
    match name:
        case "subprocess":
            return SubprocessSandbox(settings)
        case "wsl":
            return WslSandbox(settings)
        case "docker":
            return DockerSandbox(settings)
        case "dryrun":
            return DryRunSandbox()
        case _:
            # "auto" is deliberately absent from this list: it is a value of
            # ``SandboxSettings.backend``, resolved by :func:`get_sandbox` —
            # which is the only entry point that can *probe* it. Naming it
            # here sent a caller who passed the setting straight through in
            # a circle, rejecting the very value the message claimed to
            # expect.
            raise ValueError(
                f"unknown sandbox backend {name!r}; "
                f"expected one of subprocess, wsl, docker, dryrun "
                f"(use get_sandbox() for backend='auto')"
            )


async def get_sandbox(
    settings: SandboxSettings | None = None,
    *,
    unattended: bool = False,
    allow_process_sandbox: bool = False,
) -> Sandbox:
    """Select a backend per :attr:`SandboxSettings.backend`.

    Async because ``"auto"`` must actually *probe* — asking whether Docker is
    running means talking to the daemon. Selecting on ``shutil.which`` alone
    would hand work to a CLI whose daemon is stopped, which on a Windows dev
    machine is the common case rather than the edge case.

    ``"auto"`` walks :data:`_AUTO_ORDER` strongest-first and takes the first
    healthy backend. ``SubprocessSandbox`` is always healthy, so the walk
    terminates — but note what that means: **auto never fails, it degrades**.
    A caller that requires real containment must check
    ``sandbox.isolation_level.is_real_containment`` rather than assume the
    factory would have refused. The factory logs a warning when it lands on
    PROCESS-level isolation precisely because that silence would otherwise be
    the dangerous part. The warning is specific enough to act on (#88): it
    names the caps that actually landed — Job Objects on Windows, the sampled
    watchdog elsewhere — states they are weaker than the WSL2/Docker
    backends, and points at the Windows backend comparison table in
    ``docs/modules/sandbox.md``.

    **Unattended doors do not get the silent degrade (P2-1).** When
    ``unattended=True`` — the ``paa serve`` daemon, a CI-shaped
    ``paa record run --unattended`` — and the walk can only land on a
    backend without real containment, the factory *refuses* with
    :class:`ProcessSandboxRefused` (naming the backend and the
    ``PAA_ALLOW_PROCESS_SANDBOX`` escape hatch) instead of returning
    advisory containment nobody is watching. The signal is an explicit
    entry-point declaration, never an environment sniff (plan-review F-007).

    An explicitly named backend is returned **without** a healthcheck: an
    operator who wrote ``backend="docker"`` wants a loud failure at run time,
    not a silent downgrade to something weaker than they asked for — and the
    unattended refusal never fires for an explicitly named backend either:
    ``backend="subprocess"`` is the operator's own explicit choice.
    """
    settings = settings or SandboxSettings()

    if settings.backend != "auto":
        backend = build_backend(settings.backend, settings)
        log.info(
            "sandbox.backend_selected",
            backend=backend.name,
            isolation=backend.isolation_level.name,
            mode="explicit",
        )
        return backend

    for candidate in _AUTO_ORDER:
        backend = build_backend(candidate, settings)
        try:
            healthy = await backend.healthcheck()
        except Exception as exc:  # pragma: no cover - healthchecks must not raise
            log.warning("sandbox.healthcheck_raised", backend=candidate, error=str(exc))
            continue
        if not healthy:
            continue

        if not backend.isolation_level.is_real_containment:
            if unattended and not allow_process_sandbox:
                # P2-1: the unattended refusal — nobody is watching to see
                # the warning, so the degrade stops here, by name, with the
                # escape hatch named. Interactive callers keep the warning.
                raise ProcessSandboxRefused(
                    backend=backend.name,
                    isolation=backend.isolation_level.name,
                )
            log.warning(
                "sandbox.weak_isolation_selected",
                backend=backend.name,
                isolation=backend.isolation_level.name,
                caps=_process_caps(),
                detail=(
                    "no namespace-or-better backend is available; containment is "
                    "a workspace jail, the caps above and an AST pre-scan only"
                ),
                impact=_WEAK_ISOLATION_IMPACT,
            )
        else:
            log.info(
                "sandbox.backend_selected",
                backend=backend.name,
                isolation=backend.isolation_level.name,
                mode="auto",
            )
        return backend

    # Unreachable: SubprocessSandbox.healthcheck() is unconditionally True.
    raise RuntimeError("no sandbox backend is available")  # pragma: no cover
