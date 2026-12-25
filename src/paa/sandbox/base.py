"""The containment contract every sandbox backend implements.

SPEC DEVIATION (docs/adr/0006): RFC §13/§14 specify gVisor (``runsc``) as *the*
containment substrate. gVisor is a Linux user-space kernel implemented against
the Linux syscall ABI; it does not exist on Windows and cannot be ported to it.
The target machine is Windows 11 with no Docker daemon.

Rather than pretend, this package defines a **pluggable** contract with an
:class:`IsolationLevel` that every backend must declare honestly, so a caller
can ask "what containment am I actually getting?" and branch on the answer
instead of assuming. The policy layer is expected to refuse high-risk skills
when the available level is below what the skill's risk profile demands.

The honest ranking on this hardware is::

    DryRunSandbox      NONE       nothing executes at all
    SubprocessSandbox  PROCESS    same kernel, same user, same network stack
    WslSandbox         NAMESPACE  separate kernel + PID/mount namespaces
    DockerSandbox      NAMESPACE  (VM when --runtime=runsc is present)

Nothing here is equivalent to gVisor's syscall interception. ``PROCESS`` in
particular means the workload runs as the *same OS user* with the *same*
filesystem and network reachability as the host runtime; its containment is a
workspace jail, a memory cap, a wall-clock kill switch and a mandatory AST
pre-scan (:mod:`paa.validation.ast_scanner`). A determined adversary with
arbitrary code execution defeats it. It is a guard against a *confused* agent,
not a *hostile* one.
"""

from __future__ import annotations

import abc
import enum
import os
import posixpath
import sys
from collections.abc import Mapping
from pathlib import Path, PurePath
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from paa.core.errors import SandboxError
from paa.core.types import ComplexityModality, ModalityProfile
from paa.sandbox._win32 import IS_WINDOWS

__all__ = [
    "IsolationLevel",
    "Sandbox",
    "SandboxResult",
    "SandboxSession",
    "SandboxSpec",
    "build_child_env",
    "collect_sandbox_facts",
    "resolve_workspace",
    "sandbox_report_rows",
]


class IsolationLevel(enum.IntEnum):
    """What containment a backend actually delivers.

    ``IntEnum`` so callers can write ``level >= IsolationLevel.NAMESPACE`` —
    the ordering is the whole point. Each member documents the *escape* it does
    NOT stop, because a security level is only meaningful in terms of what gets
    through it.
    """

    NONE = 0
    """Nothing executes. Planning-only / dry-run. No escape to prevent."""

    PROCESS = 1
    """A child process on the host kernel, same OS user, same network stack.

    Stops: runaway CPU/wall-clock, runaway memory (Job Object or watchdog),
    accidental writes outside the workspace cwd.
    Does NOT stop: reading any file the host user can read, opening sockets,
    ptrace-class tricks, or any syscall at all. There is no syscall boundary.
    """

    NAMESPACE = 2
    """Separate PID/mount/network namespaces, shared or peer kernel.

    Stops: everything PROCESS stops, plus filesystem visibility outside the
    mounted workspace and (with ``--network=none``) network reachability.
    Does NOT stop: kernel-level exploits — the host kernel is still reachable
    through the full syscall surface.
    """

    VM = 3
    """Syscall interception or hardware virtualisation (gVisor, Firecracker).

    The only level that interposes on the syscall boundary itself. This is what
    the RFC assumes everywhere it says "sandbox", and it is NOT available on
    the target hardware.
    """

    @property
    def is_real_containment(self) -> bool:
        """Whether this level survives deliberately hostile code.

        ``PROCESS`` does not, and saying so in one place stops every caller
        from having to re-derive it.
        """
        return self >= IsolationLevel.NAMESPACE


#: Container paths an ``exec_tmpfs`` mount must not shadow, **and everything
#: under them**.
#:
#: A tmpfs mount *replaces* whatever was at the path it is mounted on. Mounting
#: one over ``/usr`` does not give the workload a scratch directory — it gives
#: it an empty filesystem where the image's own binaries were, and the failure
#: that follows names the wrong cause entirely.
#:
#: The list is the set of paths a container cannot start without: the
#: kernel's pseudo-filesystems, the loader and the binary directories, the
#: configuration directory, and the workspace mount itself.
#:
#: The rule is **by prefix**, not by exact match. ``/usr/bin`` is just as
#: fatal as ``/usr`` — it holds the shell — and an exact-match list would
#: wave it through. On Debian (usrmerge) ``/bin`` is a symlink to
#: ``/usr/bin``, so refusing ``/bin`` protects nothing on its own; refusing
#: ``/usr`` covers the real location.
#:
#: ``/tmp`` is here for a different reason, and it matters: the backend
#: mounts ``/tmp`` ``noexec`` on purpose. A second ``--tmpfs /tmp`` with
#: ``exec`` would *win* — Docker takes the last one — and the ``noexec``
#: property would silently disappear. The invariant is stated in ADR-0024 and
#: in the deployment guide, so it is enforced here rather than assumed.
#:
#: ``/run`` and ``/var`` are deliberately *not* here: they are ordinary
#: scratch locations, and ``/run`` is exactly where the toolbox image puts
#: npm's cache — a path that has to be exec-capable.
_SHADOWED_CONTAINER_PATHS = frozenset(
    {
        "/",
        "/bin",
        "/sbin",
        "/lib",
        "/lib32",
        "/lib64",
        "/usr",
        "/etc",
        "/proc",
        "/sys",
        "/boot",
        "/root",
        "/tmp",  # noqa: S108 - a container path in a denylist, not a temp file
        "/workspace",
    }
)

#: Paths that are protected **exactly**, but whose subdirectories are not.
#:
#: ``/dev`` holds the device nodes a container cannot start without — no
#: ``/dev/null``, no ``/dev/urandom``. But everything *under* it is a mount
#: point the runtime already manages (``/dev/shm``, ``/dev/pts``), and
#: replacing one of those with a scratch tmpfs is a normal thing to do.
_SHADOWED_CONTAINER_EXACT = frozenset({"/dev"})


def _shadows_a_container_path(path: str) -> str | None:
    """The protected root ``path`` sits under, or ``None`` if it is safe.

    ``/usr/bin`` sits under ``/usr``; ``/usr`` *is* ``/usr``; ``/usrlocal``
    sits under neither, because the match is on a path boundary.
    """
    for protected in _SHADOWED_CONTAINER_PATHS:
        if path == protected or path.startswith(protected + "/"):
            return protected
    for protected in _SHADOWED_CONTAINER_EXACT:
        if path == protected:
            return protected
    return None


def _normalise_container_path(raw: str) -> str:
    """Collapse a container path to the form the container will see.

    ``posixpath.normpath`` is lexical — it does not touch the filesystem, so
    it works for paths that do not exist yet, which is the normal case for a
    scratch directory. The one thing it does not do on its own is collapse a
    leading ``//``, which POSIX keeps as a distinct, implementation-defined
    root; a container has one root, so it is collapsed here.
    """
    path = posixpath.normpath(raw.strip())
    while path.startswith("//"):
        path = path[1:]
    return path


class SandboxSpec(BaseModel):
    """One unit of contained work.

    ``env`` is the security-critical field. It is an **explicit allowlist**: the
    child receives exactly these variables plus the minimal OS bootstrap set
    (``PATH``/``SystemRoot``) that a process needs to start at all. The host
    environment is *never* inherited.

    That is not paranoia about a hypothetical. A developer machine's
    environment routinely holds ``ANTHROPIC_API_KEY``, ``AWS_SECRET_ACCESS_KEY``,
    ``GITHUB_TOKEN`` and database DSNs. ``subprocess`` inherits ``os.environ``
    *by default*, so the safe behaviour has to be the one we write down —
    ambient secret leakage into agent-authored code is the threat here, and it
    is silent when it happens.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    command: tuple[str, ...]
    """argv. Never a shell string — no backend passes this through a shell, so
    shell metacharacters in agent-authored arguments are inert."""

    workspace_path: Path
    """The one writable directory. Resolved to a real absolute path and used as
    the child's cwd; :func:`resolve_workspace` enforces the jail."""

    read_only_mounts: tuple[Path, ...] = ()
    """Extra paths exposed read-only. Honoured by the container backends; the
    subprocess backend cannot enforce this and says so in its docstring."""

    env: dict[str, str] = Field(default_factory=dict)
    """Allowlisted child environment. See the class docstring."""

    memory_mb: int = Field(default=256, gt=0)
    cpu_cores: float = Field(default=0.5, gt=0)

    timeout_seconds: float | None = Field(default=30.0)
    """The wall-clock budget on the step's **work**.

    ``None`` means "no wall-clock kill" — only MAX modality, which blocks on
    human attestation instead. Backends must treat ``None`` as "wait forever"
    rather than as zero.

    This is the budget on the work, and on the work **alone** (ADR-0031).
    The cost of *starting* a container is the backend's own overhead, it has
    its own budget
    (:attr:`paa.config.SandboxSettings.container_start_grace_seconds`), and a
    backend that adds the two together hands the caller a budget the caller
    did not ask for: a 0.25-second step that may run its workload for five
    and a quarter seconds, and be told it had not timed out.
    """

    allow_network: bool = False
    """Default-deny. Read :meth:`SubprocessSandbox.run` before trusting this on
    the subprocess backend — it cannot enforce it and does not claim to."""

    network: str | None = None
    """An explicit Docker network to attach the container to.

    ``None`` means the backend's default: ``--network none`` when the network
    is denied, and the Docker daemon's *default bridge* when it is allowed.
    The default bridge has full host and internet reachability — including
    the host's gateway address — so a caller that wants a networked container
    to be reachable from the runtime but not from the substrate services must
    name the network explicitly. The tool layer pins ``paa_tools`` (no
    external routing at all) or ``paa_tools_egress`` here.
    """

    exec_tmpfs: tuple[str, ...] = ()
    """Extra tmpfs mounts that are **exec**-capable, by container path.

    ``/tmp`` is mounted ``noexec`` on purpose: a binary dropped there by a
    workload should not be executable. Some runtimes need the opposite — npm's
    cache holds the executable shims that ``npx`` installs, and a server
    started through ``npx`` fails with ``Permission denied`` (exit 126) when
    the cache is on a ``noexec`` mount. Those workloads get their own
    exec-capable scratch path here rather than the whole image losing the
    ``noexec`` property.

    The paths are validated: they must be absolute, must not be ``/``, and
    must not shadow a path the container's own filesystem needs. A tmpfs
    mount replaces whatever was at that path, so ``("/etc",)`` would hand the
    workload an empty ``/etc`` — not a scratch directory, a broken image.
    """

    recursion_depth: int = Field(default=0, ge=0)
    """Delegation depth that produced this spec, carried here so the ledger
    and the watchdog can attribute resource use to a nesting level. Enforced
    in production by :mod:`paa.agents.delegation` (its own ``DelegationGraph``
    /``DelegationRegistry``) and ``paa.pipelines.compose`` — while
    :class:`paa.sandbox.recursion.RecursionGuard` enforces the *cross-process*
    boundary (P2-3): the ``PAA_RECURSION_DEPTH`` child-env count that refuses
    a chain of PAA-wrapped processes nesting past the operator's
    ``absolute_recursion_ceiling`` (see :func:`build_child_env`; the count
    guards the *confused* chain — a hostile child can rewrite its own env,
    which is the PROCESS threat model's honest boundary)."""

    parent_task_id: str | None = None

    @field_validator("command")
    @classmethod
    def _non_empty_command(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        if not v:
            raise ValueError("command must have at least one element (the executable)")
        if any(not part for part in v):
            raise ValueError("command must not contain empty arguments")
        return v

    @field_validator("timeout_seconds")
    @classmethod
    def _positive_timeout(cls, v: float | None) -> float | None:
        if v is not None and v <= 0:
            raise ValueError(f"timeout_seconds must be positive or None, got {v}")
        return v

    @field_validator("exec_tmpfs")
    @classmethod
    def _safe_exec_tmpfs(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        """Refuse exec tmpfs paths that would break the container.

        A tmpfs mount *replaces* the path it is mounted on. ``/etc`` or
        ``/usr`` would not be a scratch directory — they would be an empty
        filesystem where the image's own configuration lived, and the
        workload would fail with errors that name the wrong cause. The
        container's root is worse than useless for the same reason.

        The paths are **normalised before they are judged**, because the
        comparison is against the path the container will actually see.
        ``/run/../etc`` resolves to ``/etc``, and a validator that compared
        the literal string would wave it through — and the tmpfs would then
        replace the container's ``/etc`` with an empty, exec-capable
        filesystem, which is the exact failure this check exists to prevent.
        """
        normalised: list[str] = []
        for raw in v:
            path = _normalise_container_path(raw)
            if not path.startswith("/"):
                raise ValueError(
                    f"exec_tmpfs paths must be absolute container paths, got {raw!r}"
                )
            if path == "/":
                raise ValueError("exec_tmpfs must not be the container root")
            protected = _shadows_a_container_path(path)
            if protected is not None:
                raise ValueError(
                    f"exec_tmpfs must not shadow {path!r}: a tmpfs mount replaces "
                    f"the path, so the workload would lose the image's own files "
                    f"under {protected!r}"
                )
            normalised.append(path)
        return tuple(normalised)

    @model_validator(mode="after")
    def _reject_ambient_env_smell(self) -> Self:
        """Catch the obvious ``env=dict(os.environ)`` mistake at construction.

        This cannot be airtight — a caller can always copy secrets in by hand,
        and sometimes should. It is a tripwire for the *accidental* whole-
        environment splat, which is the failure mode that actually happens in
        review-passed code.
        """
        upper = {key.upper() for key in self.env}
        if len(self.env) > 40 and "SYSTEMROOT" in upper and "USERPROFILE" in upper:
            raise ValueError(
                "env looks like a copy of the host environment "
                f"({len(self.env)} vars incl. USERPROFILE/SystemRoot). "
                "SandboxSpec.env is an explicit allowlist — pass only what the "
                "workload needs. See docs/adr/0006."
            )
        return self

    @classmethod
    def from_profile(
        cls,
        command: tuple[str, ...] | list[str],
        workspace_path: Path | str,
        profile: ModalityProfile | ComplexityModality,
        **overrides: Any,
    ) -> SandboxSpec:
        """Build a spec whose limits come from the modality matrix (RFC §9.2).

        Keeps the resource envelope in one place — a caller that hand-rolls
        ``memory_mb`` will eventually disagree with ``MODALITY_PROFILES`` and
        the disagreement will be invisible.
        """
        from paa.core.types import MODALITY_PROFILES

        if isinstance(profile, ComplexityModality):
            profile = MODALITY_PROFILES[profile]
        return cls(
            command=tuple(command),
            workspace_path=Path(workspace_path),
            memory_mb=profile.memory_mb,
            cpu_cores=profile.cpu_cores,
            timeout_seconds=profile.timeout_seconds,
            **overrides,
        )


class SandboxResult(BaseModel):
    """Outcome of one contained run.

    Deliberately total: a run that was killed still produces a result rather
    than an exception, because the ledger needs to record *how* it died. Only
    failures to *start* a sandbox raise :class:`~paa.core.errors.SandboxError`.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    exit_code: int | None
    """``None`` when the process was killed before an exit status existed."""

    stdout: str = ""
    stderr: str = ""
    duration_ms: float = 0.0
    """The **total** wall clock of the run — the backend's start phase included.

    It keeps that meaning on purpose. This field is the sandbox's *own*
    measurement of the two phases together, and the start phase is reported
    separately, in :attr:`start_duration_ms`, so the two say what the caller
    actually paid for.

    The skill-ranking signal is a **different** field with the same name.
    The improvement loop (:mod:`paa.improvement.optimizer`) reads
    ``duration_ms`` from the *run record*
    (``hot_serving_execution_runs``), which
    :mod:`paa.observability.runs` computes from the run's own
    ``started_at``/``ended_at`` and never from this one — the two only
    share a name. So redefining *this* field would not change a ranking
    signal; it is left alone because a total that silently stops counting
    the start is not a total.
    """

    start_duration_ms: float = 0.0
    """How long the backend's **start** phase took, in milliseconds.

    Zero for a backend that has no start phase: the subprocess backend's
    ``fork``/``exec`` is milliseconds and is not worth a field, and the WSL2
    VM's start happens in the (cached) health check rather than per run. For
    the container backend it is the ``docker create`` + ``docker start``
    calls — the *daemon's* work, which the caller's ``timeout_seconds`` does
    not pay for (ADR-0031).
    """

    peak_rss_mb: float | None = None
    """``None`` means "not measured" — NOT "used no memory". The distinction
    matters: the subprocess backend degrades to no measurement when neither
    psutil nor the native API is reachable, and a caller must not read that as
    a clean bill of health."""

    timed_out: bool = False
    killed_reason: str | None = None
    """``"timeout"`` | ``"start_timeout"`` | ``"memory"`` | ``"heartbeat"`` | backend-specific.

    ``"timeout"`` and ``"start_timeout"`` are **different failures** and they
    demand opposite responses: the first is the *workload* overrunning the
    budget it was given, the second is the *host* failing to start the
    container inside the start grace. A container that never started is a
    host problem — a slow daemon, a missing image, a runtime that is not
    registered — and retrying it identically will fail identically, so the
    two are reported apart (ADR-0031).
    """

    truncated_output: bool = False
    """Output exceeded the capture cap; ``stdout``/``stderr`` are prefixes."""

    backend: str = "unknown"
    isolation_level: IsolationLevel = IsolationLevel.NONE
    """Recorded per-run so the ledger shows what containment was in force when
    the work happened, not what is configured now."""

    memory_enforcement: str = "none"
    """How ``memory_mb`` was actually enforced: ``"cgroup"`` (the kernel's own
    limit on the container's cgroup — which is what the Docker backend's
    ``--memory`` is, under *either* OCI runtime, measured), ``"job_object"``
    (the Windows kernel), ``"ulimit"`` (the WSL backend's ``ulimit -v``
    address-space cap, enforced by the distro's kernel inside the probed
    namespace chain), ``"watchdog"`` (sampled, best-effort), or
    ``"none"``.

    Which runtime ran the container is a separate fact, and it is recorded
    separately: ``isolation_level`` says ``VM`` under gVisor and
    ``NAMESPACE`` under runc. The two are not the same question — the
    isolation level is about the syscall boundary, this is about the
    ceiling."""

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and self.killed_reason is None

    def to_payload(self) -> dict[str, Any]:
        """Ledger-safe summary. Output is capped — full text lives in the lake."""
        return {
            "exit_code": self.exit_code,
            "duration_ms": round(self.duration_ms, 3),
            "start_duration_ms": round(self.start_duration_ms, 3),
            "peak_rss_mb": self.peak_rss_mb,
            "timed_out": self.timed_out,
            "killed_reason": self.killed_reason,
            "truncated_output": self.truncated_output,
            "backend": self.backend,
            "isolation_level": self.isolation_level.name,
            "memory_enforcement": self.memory_enforcement,
            "stdout_tail": self.stdout[-2000:],
            "stderr_tail": self.stderr[-2000:],
        }


class SandboxSession(abc.ABC):
    """A long-lived, **duplex** contained child — the ``open(spec)`` contract.

    ``run(spec)`` is a one-shot: the caller hands over a command and gets the
    whole transcript back at the end. That contract cannot express Wave 5's
    first consumer — a sandboxed MCP client (C5.3) that spawns an MCP server
    and speaks NDJSON over its stdio, staying up for the length of a
    conversation — and the pipeline RPC host (W6/P3) and the ACP client (W7)
    want the same shape. One contract, three consumers, so the contract lives
    here rather than in any one of them.

    What a session guarantees is *the one-shot path's containment, held open*:

    * the child env is the :func:`build_child_env` allowlist — never ambient
      ``os.environ``;
    * the cwd is the resolved workspace jail;
    * the resource envelope is whatever that backend's ``run`` enforces
      (kernel Job Object or sampled watchdog — there is no quieter deal);
    * the whole process **tree** dies with the session, however it ends:
      caller close, wall-clock overrun, resource breach, or the root's own
      death. A grandchild that outlives the session is exactly the orphan
      the tree-kill exists to prevent.

    And what it does not guarantee: an *idle* timeout. ``timeout_seconds``
    on a session is a **lifetime** budget — silence from the child is not
    idleness (an MCP server legitimately waits minutes between requests), so
    detecting "stopped making progress" stays the heartbeat layer's job.
    ``None`` means no deadline: the session waits forever, exactly as
    ``run()`` would.

    A backend that cannot honestly deliver a duplex child refuses at
    :meth:`Sandbox.open` rather than opening something weaker — a session
    is a longer-lived commitment than a one-shot, so degrading it silently
    would be a worse lie than the one ``IsolationLevel`` already prevents.
    """

    @property
    @abc.abstractmethod
    def pid(self) -> int | None:
        """The root child's PID, or ``None`` before one exists.

        Stays readable after the session ends, deliberately: the callers
        that most need it are the post-mortem ones ("is anything from that
        tree still running?"), and on POSIX the PID *is* the process-group
        ID for a session whose root is a session leader.
        """

    @property
    @abc.abstractmethod
    def alive(self) -> bool:
        """Whether the root child has not yet exited."""

    @abc.abstractmethod
    async def read(self, *, timeout: float | None = None) -> bytes:
        """One chunk of stdout bytes, as soon as any is available.

        Returns a single pipe-read of raw bytes the moment data exists; a
        **line-framing protocol is the caller's business**, not the
        sandbox's — the sandbox transports bytes, the caller's NDJSON (or
        ACP, or pipeline RPC) framing reassembles them. ``timeout`` bounds
        the *empty* wait and raises ``TimeoutError`` when no bytes arrive
        within it; ``None`` waits indefinitely (the session's own wall-clock
        deadline remains the outer bound).

        ``b""`` is end-of-stream, not an error: the child closed stdout and
        everything it wrote has been delivered. Making it a value rather
        than an exception is what lets a duplex caller detect child exit
        the same way every stdio protocol does. Reading after
        :meth:`close` — pipes actually gone — raises
        :class:`~paa.core.errors.SandboxError`.
        """

    @abc.abstractmethod
    async def write(self, data: bytes) -> None:
        """Write ``data`` to the child's stdin.

        Raises :class:`~paa.core.errors.SandboxError` when the pipe is gone
        — the session is closed, or the child has exited so nothing can
        consume what is written. Backpressure is real and deliberate: a
        child that never reads will eventually block the writer, and the
        session's wall-clock deadline is the backstop that unwedges it
        (dropping bytes mid-stream instead would corrupt the caller's
        framing protocol silently, which is a worse failure than slow).
        """

    @abc.abstractmethod
    async def close(self) -> SandboxResult:
        """Terminate the session's whole tree, idempotently, and report it.

        Killing only the root is the bug this exists to prevent: the child
        may have children of its own — an MCP server spawning helpers is
        the concrete case — and an orphan keeps running with the workspace
        open after the ledger says the work ended. The kill is therefore
        whole-tree, SIGKILL after a short SIGTERM grace on platforms that
        have process groups, so a well-behaved child can flush first.

        Idempotent: every call after the first returns the same final
        result. The result carries ``killed_reason`` when the *session*
        ended by a kill — ``"timeout"`` for the wall-clock deadline,
        ``"memory"`` for a resource breach, ``"closed"`` when the caller
        closed a still-live tree — and ``killed_reason=None`` when the root
        exited on its own; a root killed by something *outside* the session
        says so through its signal exit code instead.
        """

    def __repr__(self) -> str:
        return f"{type(self).__name__}(pid={self.pid})"


# ---------------------------------------------------------------------------
# Shared helpers — every backend needs these and they must not drift apart.
# ---------------------------------------------------------------------------


def resolve_workspace(workspace_path: Path | str) -> Path:
    """Resolve a workspace to a real absolute path, or refuse.

    ``Path.resolve()`` is what makes this a jail rather than a suggestion: it
    collapses ``..`` segments *and* follows symlinks, so a workspace handed in
    as ``C:/ws/../../Windows`` or as a symlink pointing at ``/etc`` becomes its
    true target before anything is compared against it. Comparing unresolved
    paths is the classic way a path check passes while the write lands
    somewhere else entirely.

    Raises :class:`~paa.core.errors.SandboxError` when the directory does not
    exist — booting a sandbox against a missing workspace means the caller's
    model of the filesystem is already wrong, and inventing the directory here
    would hide that.
    """
    resolved = Path(workspace_path).expanduser().resolve()
    if not resolved.exists():
        raise SandboxError("workspace does not exist", workspace_path=str(resolved))
    if not resolved.is_dir():
        raise SandboxError("workspace is not a directory", workspace_path=str(resolved))
    return resolved


def assert_inside_workspace(candidate: Path | str, workspace: Path) -> Path:
    """Assert ``candidate`` resolves to somewhere inside ``workspace``.

    The workspace jail. Both sides are fully resolved first — see
    :func:`resolve_workspace` for why that ordering is load-bearing.
    """
    resolved_ws = workspace.resolve()
    resolved = Path(candidate).expanduser().resolve()
    if resolved != resolved_ws and not resolved.is_relative_to(resolved_ws):
        raise SandboxError(
            "path escapes the workspace jail",
            path=str(resolved),
            workspace_path=str(resolved_ws),
        )
    return resolved


#: Host variables the child may inherit *by value* when present, because a
#: process cannot reliably start without them. Everything else is dropped.
#:
#: ``SystemRoot`` is not optional on Windows: without it the CRT cannot locate
#: ``system32`` and socket/crypto initialisation fails with errors that look
#: nothing like "missing environment variable", which makes this a genuinely
#: expensive thing to omit.
#:
#: Spelled uppercase because ``os.environ`` on Windows upper-cases every key at
#: import; looking up ``"SystemRoot"`` happens to work only because the mapping
#: also upper-cases the lookup. Windows itself treats variable names
#: case-insensitively, so the child sees the same variable either way.
_WINDOWS_BOOTSTRAP_KEYS = ("SYSTEMROOT", "WINDIR", "PATHEXT", "NUMBER_OF_PROCESSORS")

#: The child-environment keys no allowlist door may set: the sandbox owns
#: PATH, HOME, temp and loader variables, and a child env is built from
#: scratch (:func:`build_child_env`) — an allowlist can only ADD ordinary
#: names, never recover these. One canonical set, one home (T-006, design
#: record D1-B1): the observe door refuses these names on ``--env``
#: (:mod:`paa.cli.observe` holds ``_RESERVED_CHILD_ENV`` as an alias of this
#: set, byte-identical to the literal it carried before the promotion), and
#: the eval harness adapters refuse them in a declared ``env_allowlist`` at
#: registration (:mod:`paa.evals.harnesses`) — so a fourth divergent env door
#: cannot grow its own idea of "reserved".
RESERVED_CHILD_ENV: frozenset[str] = frozenset(
    {
        "PATH",
        "HOME",
        "TMPDIR",
        "TEMP",
        "TMP",
        # Loader injection and redirect vectors, Linux and macOS: LD_AUDIT
        # is the dynamic loader's audit-library hook; the DYLD_LIBRARY_PATH
        # / DYLD_FRAMEWORK_PATH pair is the macOS library-path form beside
        # DYLD_INSERT_LIBRARIES.
        "LD_PRELOAD",
        "LD_AUDIT",
        "LD_LIBRARY_PATH",
        "DYLD_INSERT_LIBRARIES",
        "DYLD_LIBRARY_PATH",
        "DYLD_FRAMEWORK_PATH",
        "PYTHONPATH",
        "PYTHONHOME",
        "PYTHONSTARTUP",
        "SYSTEMROOT",
        "COMSPEC",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        # The cross-process recursion depth (P2-3): the sandbox owns it
        # exclusively — it *writes* it for every child and every env door
        # (observe --env, record run --env, the eval harness allowlist)
        # refuses it, so a harness cannot forge the depth it runs at.
        "PAA_RECURSION_DEPTH",
    }
)


def child_search_path() -> str:
    """The ``PATH`` every sandboxed child gets, built without reading the host's.

    On Windows it is derived from ``SystemRoot``; elsewhere it is fixed.
    """
    if IS_WINDOWS:
        system_root = os.environ.get("SYSTEMROOT") or r"C:\Windows"
        return os.pathsep.join(
            [
                f"{system_root}\\system32",
                system_root,
                f"{system_root}\\System32\\Wbem",
            ]
        )
    return "/usr/local/bin:/usr/bin:/bin"


def build_child_env(
    spec: SandboxSpec,
    *,
    workspace: Path | PurePath | None = None,
    recursion_ceiling: int = 4,
) -> dict[str, str]:
    """Construct the child environment from scratch.

    Never derived from ``os.environ`` by copy-and-delete — that pattern fails
    open, because a secret whose name nobody thought to add to the deny list
    survives. This builds up from empty instead, so an unlisted variable is
    absent by construction rather than by vigilance.

    ``TEMP``/``TMPDIR`` are pointed at the workspace so a workload that writes
    scratch files keeps them inside the jail instead of scattering them through
    the host temp directory, where they outlive the sandbox.

    **The cross-process recursion depth (P2-3).** Every child env carries
    ``PAA_RECURSION_DEPTH`` = this process's own depth + 1, and a spawn that
    would cross ``recursion_ceiling`` is refused by
    :class:`paa.sandbox.recursion.RecursionGuard` — the wiring this module's
    docstring asked for, at the one boundary every backend shares (the env
    builder). The depth is read from *this* process's environment, so it
    accumulates down a chain of PAA-wrapped processes: a harness this sandbox
    spawned that invokes ``paa`` again inherits the count, and *its* sandbox
    refuses the next hop past the ceiling. The in-process guards are the other
    two homes: :class:`paa.agents.delegation.DelegationRegistry` for agent
    delegation and ``paa.pipelines.compose.MAX_COMPOSITION_DEPTH`` for
    pipeline composition — this check covers the cross-process seam they
    cannot see.
    """
    env: dict[str, str] = {}
    ws = str(workspace) if workspace is not None else str(spec.workspace_path)

    # ``IS_WINDOWS`` rather than a bare ``sys.platform == "win32"``: a direct
    # comparison is folded against the platform the checker runs on, so the
    # Windows branch below would read as dead code and never be type-checked
    # at all. The constant keeps the branch live — see ``paa.sandbox._win32``.
    if IS_WINDOWS:
        system_root = os.environ.get("SYSTEMROOT") or r"C:\Windows"
        for key in _WINDOWS_BOOTSTRAP_KEYS:
            if (value := os.environ.get(key)) is not None:
                env[key] = value
        env.setdefault("SYSTEMROOT", system_root)
        # A minimal PATH derived from SystemRoot rather than the host PATH.
        # The host PATH leaks the shape of the developer's toolchain and can
        # place attacker-writable directories ahead of system ones.
        env["PATH"] = child_search_path()
        env["TEMP"] = ws
        env["TMP"] = ws
    else:
        env["PATH"] = child_search_path()
        env["HOME"] = ws
        env["TMPDIR"] = ws
        env["LANG"] = "C.UTF-8"

    # Deterministic, quiet Python children. Unbuffered output matters for the
    # capture cap: a buffered child that is killed on timeout would otherwise
    # lose everything it had printed.
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    # -- the cross-process recursion depth (P2-3) ---------------------------
    from paa.core.errors import RecursionGuardError
    from paa.core.types import ComplexityModality
    from paa.sandbox.recursion import RecursionGuard

    parent_depth = _own_recursion_depth()
    child_depth = parent_depth + 1
    # The boundary carries no task modality, so the guard runs on the MAX
    # profile — the least-lowering profile — and the binding limit is the
    # operator's ``recursion_ceiling`` (the guard's ``min`` still applies,
    # per its own rule that a profile may only lower, never raise).
    guard = RecursionGuard(
        modality=ComplexityModality.MAX, absolute_ceiling=recursion_ceiling
    )
    try:
        guard.check_depth(child_depth)
    except RecursionGuardError as exc:
        raise SandboxError(
            "the cross-process recursion ceiling is exhausted; this spawn is "
            "refused — a chain of PAA-wrapped processes has nested deeper "
            "than the operator's ceiling allows",
            depth=child_depth,
            ceiling=guard.depth_ceiling,
            env_var=RECURSION_DEPTH_ENV,
        ) from exc
    env[RECURSION_DEPTH_ENV] = str(child_depth)

    # Caller allowlist wins — passing a secret deliberately is the supported
    # way to give a workload a credential it genuinely needs. The recursion
    # depth is the one exception that re-asserts afterwards: it is a
    # sandbox-owned fact (RESERVED_CHILD_ENV), and a caller that forged it
    # through the Python API would hand the next PAA process a lie about
    # where it sits in the chain.
    env.update(spec.env)
    env[RECURSION_DEPTH_ENV] = str(child_depth)
    return env


#: The env var carrying the cross-process recursion depth (P2-3). The value
#: is the depth the CHILD occupies in a chain of PAA-wrapped processes; a
#: process at depth 0 is one an operator started directly. Reserved
#: (``RESERVED_CHILD_ENV``): only the sandbox writes it, every env door
#: refuses it by name.
RECURSION_DEPTH_ENV = "PAA_RECURSION_DEPTH"


def _own_recursion_depth() -> int:
    """This process's own depth in the cross-process chain.

    Read from the environment the process was handed: an operator-run
    ``paa`` has none (depth 0); a ``paa`` invoked *inside* a sandboxed child
    inherits the count the spawning sandbox wrote. A malformed value is
    refused rather than guessed — the name is reserved, so only a forge or
    a bug can produce one, and both deserve a named error over a shrug.
    """
    raw = os.environ.get(RECURSION_DEPTH_ENV)
    if raw is None:
        return 0
    try:
        depth = int(raw)
    except ValueError as exc:
        raise SandboxError(
            f"the environment carries a malformed {RECURSION_DEPTH_ENV}="
            f"{raw!r}; the name is sandbox-owned and a well-formed value is "
            "the only thing that can be there",
            env_var=RECURSION_DEPTH_ENV,
        ) from exc
    if depth < 0:
        raise SandboxError(
            f"the environment carries a negative {RECURSION_DEPTH_ENV}={raw!r}; "
            "depths start at zero and the name is sandbox-owned",
            env_var=RECURSION_DEPTH_ENV,
        )
    return depth


class Sandbox(abc.ABC):
    """Contract for a containment backend.

    Implementations must be safe to reuse across runs and safe to call
    concurrently; nothing here holds per-run state on the instance.

    There are two execution contracts, one shape: :meth:`run` for one-shots
    (hand a command over, get a finished result back) and :meth:`open` for
    long-lived duplex children (:class:`SandboxSession`). A backend
    implements both or refuses :meth:`open` loudly — there is no third
    answer, because a session that silently offered less containment than
    the one-shot path would be exactly the quiet downgrade
    :class:`IsolationLevel` exists to prevent.
    """

    @property
    @abc.abstractmethod
    def name(self) -> str:
        """Stable identifier recorded in the ledger (``"subprocess"``, ...)."""

    @property
    @abc.abstractmethod
    def isolation_level(self) -> IsolationLevel:
        """What this backend actually delivers. Must not be aspirational."""

    @abc.abstractmethod
    async def run(self, spec: SandboxSpec) -> SandboxResult:
        """Execute ``spec`` under containment.

        Returns a result for *any* completed execution including failures,
        timeouts and kills. Raises :class:`~paa.core.errors.SandboxError` only
        when the sandbox could not be established — a distinction the caller
        needs, because "the workload failed" and "containment failed" demand
        opposite responses.
        """

    @abc.abstractmethod
    async def open(self, spec: SandboxSpec) -> SandboxSession:
        """Open a long-lived duplex child under ``spec``'s containment.

        The session carries the same containment facts as :meth:`run` —
        env allowlist, workspace jail, resource envelope, whole-tree kill —
        held open for as long as the caller talks to the child. See
        :class:`SandboxSession` for the contract and its honest limits.

        A backend that cannot deliver that must *refuse here* with
        :class:`~paa.core.errors.SandboxError` naming itself: a caller
        branching on the refusal routes to a backend that can, which only
        works if the refusal is loud.
        """

    async def run_within(self, session: SandboxSession, spec: SandboxSpec) -> SandboxResult:
        """Run ``spec`` as a one-shot inside an open session's envelope.

        The base implementation refuses, on purpose: a backend that cannot
        :meth:`open` a session has no envelope to run within, and accepting
        the call would be the same silent downgrade :meth:`open`'s refusal
        exists to prevent. Backends with real sessions override this.
        """
        raise SandboxError(
            "run_within is not implemented for this backend yet: it cannot open "
            "duplex sessions, so there is no session envelope to run within",
            backend=self.name,
        )

    @abc.abstractmethod
    async def healthcheck(self) -> bool:
        """Whether this backend can run work *right now*.

        Must never raise: the factory calls it to choose a backend, and a
        healthcheck that throws would take down backend selection itself.
        """

    def python_interpreter(self) -> str:
        """The Python interpreter a skill entrypoint runs under in this backend.

        The default is the host interpreter, which is right for every backend
        that executes on the host. A backend that runs commands inside its own
        image must return an interpreter that exists in that image: the host's
        ``sys.executable`` is a path the container cannot see, so every run
        fails before the entrypoint starts.
        """
        return sys.executable

    async def diagnose(self) -> dict[str, Any]:
        """What the backend can say about itself, for ``paa doctor``.

        The base implementation returns :meth:`describe` — the backend's
        identity and its isolation level. A backend with nothing *extra* to
        report says so by saying nothing extra, and every caller can render
        the result unconditionally.

        Returning the identity rather than an empty dict matters: the
        operator's question is "what is my sandbox, and what does it actually
        contain me?", and a doctor that answers "none (dry-run)" for a
        subprocess backend is not merely unhelpful — it is false, because the
        workload *does* run, on the host, at ``PROCESS`` isolation.

        Implementations **must not raise**. This is a diagnostic, and a
        diagnostic that throws is a diagnostic that lies — a `paa doctor` that
        crashes on the one host where the backend is broken is exactly the run
        whose output the operator needs. Swallow the failure and report it.
        """
        return self.describe()

    def describe(self) -> dict[str, Any]:
        """Backend identity for the ledger and the ``paa doctor`` command."""
        return {
            "backend": self.name,
            "isolation_level": self.isolation_level.name,
            "isolation_rank": int(self.isolation_level),
            "real_containment": self.isolation_level.is_real_containment,
        }

    def __repr__(self) -> str:
        return f"{type(self).__name__}(isolation={self.isolation_level.name})"


async def collect_sandbox_facts(backend: Sandbox) -> dict[str, Any]:
    """Collect a backend's self-report, normalising every failure mode.

    One collector, so every surface that shows a sandbox's facts handles the
    failures the same way. There are three ways this can go wrong and all
    three have to be *reported* rather than crashed on:

    * ``diagnose()`` raises — a diagnostic that throws is a diagnostic that
      lies, and the doctor is exactly the run whose output the operator needs
      on the one host where the backend is broken;
    * ``diagnose()`` returns something that is not a mapping — a backend
      that breaks its own contract should not take the doctor down with it;
    * it returns a mapping that is missing the identity — the collector
      fills in what it can, so the row is never blank.

    The failure becomes a ``diagnostic_error`` fact, which
    :func:`sandbox_report_rows` renders as its own row. A failure that is
    swallowed here is a failure the operator never hears about.
    """
    name = "sandbox"
    try:
        # Inside the try on purpose: a backend whose ``name`` property
        # raises must not take the doctor down either. The function's whole
        # contract is that it reports the failure rather than propagating
        # it, and that has to hold for *every* step of the collection, not
        # just the call to ``diagnose()``.
        name = getattr(backend, "name", "sandbox")
        facts = await backend.diagnose()
        if not isinstance(facts, Mapping):
            raise TypeError(f"diagnose() returned {type(facts).__name__}, not a mapping")
        collected = dict(facts)
    except Exception as exc:
        return {"backend": name, "diagnostic_error": str(exc)}
    collected.setdefault("backend", name)
    return collected


def _network_posture(facts: Mapping[str, Any]) -> str:
    """Render the §8.2.6 network tri-state from a backend's own fact.

    The value always *begins* with one of ``allowed`` / ``blocked`` / ``unknown``
    so a caller can branch on the leading word, and carries a short reason after
    it. The fact is read from the backend, never guessed:

    * ``network_severed`` (the ``preflight`` vocabulary): ``True`` -> blocked,
      ``False`` -> allowed, ``None`` -> unknown.
    * ``allow_network`` (docker/dryrun): ``True`` -> allowed, ``False`` ->
      blocked, ``None`` -> unknown.
    * neither present -> unknown (the safe default — a backend that says nothing
      about the network is not a backend that blocks it).

    This is a diagnostic-surface reading only; it is not a ledger fact and does
    not gate any policy decision.
    """
    if "network_severed" in facts:
        severed = facts.get("network_severed")
        if severed is True:
            return "blocked (network severed)"
        if severed is False:
            return "allowed (process-level — same network stack as the host; not isolated)"
        return "unknown (network severance is conditional and was not probed)"

    if "allow_network" in facts:
        allowed = facts.get("allow_network")
        if allowed is True:
            name = facts.get("network")
            target = f"network: {name}" if name else "the daemon's default bridge"
            return f"allowed ({target})"
        if allowed is False:
            return "blocked (--network none by default)"
        return "unknown (nothing executes; no network posture to assert)"

    return "unknown"


def sandbox_report_rows(facts: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Render a backend's self-report as ``(label, value)`` rows.

    This lives here, in the package that *produces* the facts, rather than in
    each surface that displays them. The facts are part of the backend
    contract — the vocabulary of "daemon", "oci runtime", "sandbox image" and
    the meaning of a tri-state ``runtime_available`` are all defined by the
    backends that report them. Two renderers, each with its own copy of that
    vocabulary, drift: and when they do, the same runtime tells the operator
    two different things about the same host depending on which surface they
    happened to open. A disagreement between the CLI and the TUI is worse
    than either of them being wrong on its own, because the operator has no
    way to tell which one to believe.

    Returns an empty list for a backend with nothing to report, which the
    caller renders as its own "no sandbox" row.
    """
    backend = facts.get("backend")
    if not backend:
        return []

    # A diagnostic that failed is the most important thing there is to say.
    # The doctor exists to report the broken thing, and a failure that is
    # swallowed here is a failure the operator never hears about.
    diagnostic_error = facts.get("diagnostic_error")
    if diagnostic_error:
        return [
            ("sandbox", f"{backend} (diagnostics failed)"),
            ("diagnostics", f"unavailable — {diagnostic_error}"),
        ]

    level = str(facts.get("isolation_level", "?"))
    rows: list[tuple[str, str]] = [("sandbox", f"{backend} ({level})")]

    # P2-2: the containment *class* is its own row — "advisory containment"
    # for the process backend, "real containment" for namespace isolation —
    # because "subprocess (PROCESS)" alone asks the operator to remember what
    # ADR-0006 says. Rendered from the backend's own ``real_containment``
    # fact; a backend whose self-report omits it gets no row rather than a
    # guessed one.
    real_containment = facts.get("real_containment")
    if isinstance(real_containment, bool):
        if real_containment:
            rows.append(("containment", "real containment — namespace isolation engaged"))
        else:
            rows.append(
                (
                    "containment",
                    "advisory containment — workspace jail only; same kernel, "
                    "user and network stack as the host (docs/adr/0006)",
                )
            )

    # Network posture is its own row, separate from the isolation level,
    # because a process-level sandbox is not network isolation (SPEC §8.2.6):
    # an operator reading "subprocess (PROCESS)" must not infer that egress is
    # blocked. The value is the spec's tri-state — allowed / blocked / unknown
    # — derived from the backend's own fact (``network_severed`` from the
    # preflight vocabulary, or ``allow_network``), defaulting to *unknown* when
    # a backend reports neither, which is the safe reading.
    rows.append(("network", _network_posture(facts)))

    daemon = facts.get("daemon")
    if daemon is not None:
        rows.append(("docker daemon", str(daemon)))

    runtime = facts.get("container_runtime")
    if runtime is not None:
        available = facts.get("runtime_available")
        if available is True:
            state = "registered"
        elif available is False:
            # The runtime that was asked for is not the runtime that will be
            # used, so the fallback is named — and the isolation level it
            # implies, because that is the number the policy layer reads.
            state = f"NOT registered — falling back to runc, isolation is {level}"
        else:
            state = "could not determine"
        rows.append(("oci runtime", f"{runtime} ({state})"))

    image = facts.get("image")
    if image is not None:
        present = facts.get("image_present")
        if present is True:
            suffix = " (present)"
        elif present is False:
            suffix = " (NOT present on the daemon — the run will fail)"
        else:
            suffix = ""
        rows.append(("sandbox image", f"{image}{suffix}"))

    # A backend that cannot translate host paths is a backend whose mounts go
    # to the wrong place. It is reported as its own row because the fix is a
    # configuration change, not a code change.
    map_error = facts.get("host_path_map_error")
    if map_error:
        rows.append(("host path map", f"MISCONFIGURED — {map_error}"))

    return rows
