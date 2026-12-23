"""Containment inside a WSL2 distribution.

WSL2 runs a real Linux kernel in a lightweight VM, so this is a genuine step up
from :class:`~paa.sandbox.subprocess_backend.SubprocessSandbox`: the workload
lands on a *different kernel* than the host Windows one, and Linux's own
containment primitives become available.

Where it lands relative to the RFC's gVisor requirement:

* **Better than the subprocess backend.** ``unshare`` gives PID/mount/network
  namespaces; ``ulimit -v`` gives an address-space cap the process cannot
  exceed; the Windows host filesystem is only reachable through ``/mnt/c``.
* **Still not gVisor.** Namespaces are a *kernel* feature enforced *by* the
  kernel being escaped from; a kernel exploit inside WSL2 defeats them. gVisor
  interposes a user-space kernel so the guest never issues a host syscall at
  all. Declared as :attr:`~paa.sandbox.base.IsolationLevel.NAMESPACE`, not VM,
  even though WSL2 technically runs in a Hyper-V VM — because the VM boundary
  here protects the *host* from the distro, not the *distro* from the workload,
  and it is the latter that this class is being asked to guarantee.

A specific WSL2 caveat worth stating: work under ``/mnt/c`` crosses the 9p/
virtio-fs bridge and is roughly an order of magnitude slower than the distro's
native ext4. Correct, but slow enough that callers doing IO-heavy work should
stage into the Linux filesystem first.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import shutil
import time
import uuid
from pathlib import Path, PureWindowsPath
from typing import Any

import structlog

from paa.config import SandboxSettings
from paa.core.errors import SandboxError
from paa.sandbox._win32 import IS_WINDOWS
from paa.sandbox.base import (
    IsolationLevel,
    Sandbox,
    SandboxResult,
    SandboxSession,
    SandboxSpec,
    build_child_env,
    resolve_workspace,
)

__all__ = ["WslSandbox", "to_wsl_path"]

log = structlog.get_logger(__name__)

_HEALTHCHECK_TIMEOUT_SECONDS = 15.0
_DRAIN_TIMEOUT_SECONDS = 5.0

#: How long the timeout path waits for the distro-side kill command to
#: answer. The kill is issued through a fresh ``wsl.exe`` invocation, and it
#: must not stall the timeout it exists to enforce — the client kill and the
#: drain follow it regardless.
_DISTRO_KILL_TIMEOUT_SECONDS = 5.0

#: Shell metacharacters that must never reach the ``bash -lc`` string we build.
#: The command itself is quoted, but a workspace path containing a quote would
#: otherwise break out of the quoting — so paths are validated, not trusted.
_UNSAFE_PATH_CHARS = re.compile(r"""['"$`\\\n\r]""")

#: The unshare flags that make namespace creation work for an unprivileged
#: user: a user namespace with the caller mapped to uid 0 *inside* it, which
#: is the only way ``--pid``/``--mount-proc``/``--net`` succeed without root
#: on a stock distro. Harmless for root, so the uid probe may default to
#: adding them when it cannot read the answer — the capability verification
#: decides what actually runs.
_UNSHARE_USER_FLAGS: tuple[str, ...] = ("--user", "--map-root-user")

#: Prefix of the per-run file, inside the workspace, in which the
#: distro-side supervisor records its process-group id — see
#: :meth:`WslSandbox._kill_distro_tree` for why the timeout needs it. The
#: workspace is the one directory both sides of the Windows/WSL boundary can
#: see, so the distro writes and the host reads the same file.
_PGID_FILE_PREFIX = ".paa-wsl-pgid-"

#: The ``env -i`` assignments the run's ``HOME``-pointed shell string carries
#: that are built here rather than passed through from the child env.
#:
#: ``NUMBER_OF_PROCESSORS`` is the fourth member of
#: ``paa.sandbox.base``'s ``_WINDOWS_BOOTSTRAP_KEYS`` — the Windows-host core
#: count, which inside the distro would have anything sizing parallelism from
#: it (``make -j $NUMBER_OF_PROCESSORS``) read a fact about the *host*, not
#: the VM. The docker backend excludes it for the same reason (its
#: ``_WINDOWS_ONLY_ENV_KEYS``); the same Linux child deserves the same
#: filtering here.
_RESERVED_ENV_KEYS = frozenset(
    {"PATH", "TEMP", "TMP", "SYSTEMROOT", "WINDIR", "PATHEXT", "NUMBER_OF_PROCESSORS"}
)

#: A POSIX environment-variable NAME. ``spec.env`` is ``dict[str, str]`` with
#: no key-name validator, and its keys come from caller code — skill
#: manifests included. The assignments are assembled as a **shell string**
#: (``env -i NAME=value ...``), so a key outside the identifier shape — a
#: space, ``;``, ``$(``, even a harmless ``=`` — interpolated verbatim breaks
#: out of the assignment and injects into the command line: the exact
#: injection site :func:`_shell_quote` exists for, on the other side of the
#: ``=``. Quoting the key is not an answer either — ``env`` cannot parse
#: ``'A B'=x`` as an assignment, and the shell would treat it as the command —
#: so such keys are **dropped**, with a warning naming what was lost.
_ENV_KEY_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def to_wsl_path(windows_path: Path | str) -> str:
    """Translate a Windows path to its ``/mnt/<drive>/...`` form.

    Raises :class:`~paa.core.errors.SandboxError` for UNC paths: they have no
    ``/mnt`` equivalent, and silently mangling one would mount the *wrong*
    directory into the sandbox — a containment failure that presents as a
    confusing file-not-found.
    """
    raw = str(windows_path)
    if raw.startswith("\\\\") or raw.startswith("//"):
        raise SandboxError("UNC paths cannot be translated into WSL", path=raw)

    pure = PureWindowsPath(raw)
    drive = pure.drive  # e.g. "C:"
    if not drive or len(drive) != 2 or not drive[0].isalpha():
        raise SandboxError("path has no drive letter to translate", path=raw)

    tail = raw[len(drive) :].replace("\\", "/").lstrip("/")
    return f"/mnt/{drive[0].lower()}/{tail}" if tail else f"/mnt/{drive[0].lower()}"


def _decode_wsl(raw: bytes) -> str:
    """Decode ``wsl.exe`` output, which is inconsistently encoded.

    ``wsl.exe``'s *own* messages (``--status``, ``--list``, error text) are
    UTF-16LE, while bytes produced by the Linux process it launched pass
    through as-is and are normally UTF-8. Decoding one as the other yields
    either mojibake or NUL-interleaved text, and a healthcheck that greps that
    text will silently decide WSL is unavailable.

    Heuristic: a high proportion of NUL bytes means UTF-16LE.
    """
    if not raw:
        return ""
    sample = raw[:512]
    if sample.count(0) > len(sample) // 4:
        return raw.decode("utf-16-le", errors="replace").replace("\x00", "")
    return raw.decode("utf-8", errors="replace")


async def _read_capped(
    stream: asyncio.StreamReader | None,
    max_bytes: int,
    accumulator: list[bytes] | None = None,
) -> tuple[bytes, bool]:
    """Read one ``wsl.exe`` pipe, keeping at most ``max_bytes``.

    The port of
    :meth:`paa.sandbox.subprocess_backend.SubprocessSandbox._read_capped` —
    same discipline, different pipe. Past the cap keep *draining* but stop
    *storing*, and report the loss through the ``truncated`` flag. The
    asymmetry is the whole design: storing without bound lets a workload
    that prints in a loop exhaust host RAM through the pipe buffer — the
    failure the capture cap exists for — while *not* draining would fill the
    OS pipe buffer (~64 KB) and block the child on ``write()``. That would
    look like containment but is a deadlock: the workload freezes mid-run
    and only the wall-clock timeout unwedges it.

    ``accumulator`` is the caller-owned list each stored chunk is also
    appended to, so the bytes read so far survive the reader's own
    cancellation.
    """
    if stream is None:
        return b"", False
    chunks: list[bytes] = []
    total = 0
    truncated = False
    while True:
        try:
            chunk = await stream.read(65536)
        except (ValueError, asyncio.LimitOverrunError):  # pragma: no cover - defensive
            truncated = True
            break
        if not chunk:
            break
        if total < max_bytes:
            room = max_bytes - total
            stored = chunk[:room]
            chunks.append(stored)
            if accumulator is not None:
                accumulator.append(stored)
            if len(chunk) > room:
                truncated = True
            total += len(chunk)
        else:
            truncated = True
    return b"".join(chunks), truncated


async def _read_output_capped(
    proc: asyncio.subprocess.Process, max_bytes: int
) -> tuple[bytes, bytes, bool]:
    """Both of the client's pipes, read concurrently and capped as they stream.

    ``communicate()`` buffers the workload's *entire* output in host RAM
    before any slice could apply the cap — ``max_capture_bytes`` is
    documented as the bound on capture, and a workload that prints in a
    loop can allocate gigabytes during the run's window, unbounded in time
    as well when ``timeout_seconds`` is ``None``. This is the same failure
    the subprocess backend's bounded reader exists to prevent, one
    transport over, so the same discipline is applied here: each pipe is
    read chunk-wise, at most ``max_bytes`` are stored, everything past the
    cap is drained but discarded, and the third return value reports the
    loss. The two reads run **concurrently** — a sequential
    stdout-then-stderr drain can deadlock in the pipe buffer, the client
    blocking on a full stderr pipe while the stdout reader waits for an EOF
    the blocked client will never reach.

    Both pipes reaching EOF is the client saying everything it will say, so
    the client's exit is awaited — bounded — before returning, the way
    ``communicate()`` implicitly reaped it.

    A stand-in without real :class:`asyncio.StreamReader` pipes (the fake
    daemons the committed suite runs) has no pipes to read, so it falls
    back to ``communicate()`` with the cap applied post hoc — the volume
    those fakes produce is bounded by construction.

    The caller wraps this in a timeout or cancels it; either unwind cancels
    and awaits both readers here, so no read task is left behind holding a
    pipe.
    """
    # The stand-ins the fake-daemon suite runs carry no ``stdout``/``stderr``
    # attributes at all, so the pipes are probed defensively rather than
    # assumed.
    stdout_pipe = getattr(proc, "stdout", None)
    stderr_pipe = getattr(proc, "stderr", None)
    if not isinstance(stdout_pipe, asyncio.StreamReader) or not isinstance(
        stderr_pipe, asyncio.StreamReader
    ):
        stdout_raw, stderr_raw = await proc.communicate()
        return (
            stdout_raw[:max_bytes],
            stderr_raw[:max_bytes],
            len(stdout_raw) > max_bytes or len(stderr_raw) > max_bytes,
        )

    stdout_acc: list[bytes] = []
    stderr_acc: list[bytes] = []
    readers = (
        asyncio.create_task(_read_capped(stdout_pipe, max_bytes, stdout_acc)),
        asyncio.create_task(_read_capped(stderr_pipe, max_bytes, stderr_acc)),
    )
    try:
        (stdout, out_truncated), (stderr, err_truncated) = await asyncio.gather(*readers)
    finally:
        # Timeout or cancellation unwinds here: the readers must not be left
        # running against pipes the caller is about to kill from the other
        # end. (On the success path both tasks are already done and this is
        # a no-op.)
        for reader in readers:
            reader.cancel()
        for reader in readers:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await reader
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(proc.wait(), timeout=_DRAIN_TIMEOUT_SECONDS)
    return stdout, stderr, out_truncated or err_truncated


class WslSandbox(Sandbox):
    """Execute inside a WSL2 distribution with namespace isolation.

    Availability is probed lazily: ``wsl.exe --status`` takes a noticeable
    moment (it may have to start the VM), and the factory calls
    :meth:`healthcheck` on every backend during ``auto`` selection. A
    **positive** probe is cached for the backend's lifetime; a **negative**
    one is not — see :meth:`healthcheck` for why a transient failure must not
    read as a permanent one.
    """

    def __init__(
        self,
        settings: SandboxSettings | None = None,
        *,
        distro: str = "Ubuntu-24.04",
    ) -> None:
        self._settings = settings or SandboxSettings()
        self._distro = distro
        self._healthy: bool | None = None
        #: The cached unshare capability probe. ``_unshare_extra`` is the
        #: probed flag prefix (``()`` for a root distro), and ``None`` means
        #: namespaces are unavailable — a probe *answer*, which is why the
        #: ``_unshare_probed`` flag exists separately: "not asked yet" must
        #: not be readable as "cannot".
        self._unshare_probed = False
        self._unshare_extra: tuple[str, ...] | None = None

    @property
    def name(self) -> str:
        return "wsl"

    @property
    def isolation_level(self) -> IsolationLevel:
        return IsolationLevel.NAMESPACE

    @property
    def distro(self) -> str:
        return self._distro

    def describe(self) -> dict[str, Any]:
        """Backend identity for the ledger and the ``paa doctor`` command.

        It also says, in as many words, that this backend **ignores**
        ``container_start_grace_seconds``. The setting is the *container*
        backend's start budget: the WSL2 VM's own start happens in the
        (cached) health check, not per run, and a command inside the distro
        starts in milliseconds. There is no start phase here to budget, so
        the setting is neither spent nor folded into the work budget
        (ADR-0031).
        """
        described = super().describe()
        described.update(
            {
                "distro": self._distro,
                "container_start_grace_seconds": 0,
                "container_start_budget": "not applicable — this backend has no start phase",
                # Network posture is *conditional* here, so it is reported as
                # unknown rather than asserted: ``unshare --net`` severs egress
                # only when the distro actually has ``unshare`` (probed at run
                # time) and the spec denies the network. ``describe()`` has
                # neither the probe result nor a spec, so the honest tri-state
                # value is ``None`` (unknown) — the same vocabulary
                # :meth:`preflight` uses, where ``None`` is the third state and
                # not a "no". Understating containment is safe; overstating it
                # is not.
                "network_severed": None,
            }
        )
        return described

    async def healthcheck(self) -> bool:
        """Whether ``wsl.exe`` exists and the distro responds. Never raises.

        A **positive** answer is cached for the backend instance's lifetime —
        the ``auto`` factory calls this on every backend, and a distro that
        answered once does not need to be asked again per run.

        A **negative** answer is deliberately **not** cached. The probe's
        budget sits exactly on top of the cold-start cost this project itself
        documents ("a cold WSL VM can take 10-15s to answer its healthcheck"),
        so one slow start — or one wedged moment — is a *transient* failure,
        and caching it would downgrade containment for the rest of the
        process: in ``auto`` mode silently to the process-level sandbox, with
        an explicit ``backend="wsl"`` answering "not available" until
        restart. Re-probing costs one ``wsl.exe`` roundtrip on the hosts where
        it fires and nothing where ``wsl.exe`` is absent (the CLI check
        answers before anything spawns).
        """
        if self._healthy:
            return True
        self._healthy = await self._probe()
        return self._healthy

    async def _stop_probe(self, proc: asyncio.subprocess.Process) -> None:
        """Kill a probe client that outlived its await, then reap it, bounded.

        The probes spawn ``wsl.exe`` — with PIPEs (``_probe``, ``_distro_uid``)
        or a plain ``wait()`` (``_has_tool``, the unshare verification) — and
        on the timeout and cancellation paths the child is *still running*
        when the await gives up. Nothing else reaps it: a leaked ``wsl.exe``
        holding the event loop's transport table open, once per wedged probe,
        with an unread PIPE on top. The kill is the host-side answer — the
        distro-side command behind it is trivial (``true``, ``command -v``,
        ``id -u``, the unshare verification) and dies with the relay or exits
        on its own moments later.
        """
        with contextlib.suppress(ProcessLookupError, OSError):
            proc.kill()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(proc.wait(), timeout=_DRAIN_TIMEOUT_SECONDS)

    async def _probe(self) -> bool:
        if not IS_WINDOWS or shutil.which("wsl.exe") is None:
            log.debug("sandbox.wsl.unavailable", reason="wsl.exe not on PATH")
            return False
        try:
            proc = await asyncio.create_subprocess_exec(
                "wsl.exe",
                "-d",
                self._distro,
                "--",
                "true",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            log.debug("sandbox.wsl.unavailable", reason=str(exc))
            return False
        try:
            _, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=_HEALTHCHECK_TIMEOUT_SECONDS
            )
        except TimeoutError:
            # The client is still running: kill it, or it outlives the probe
            # holding the event loop's transport table open.
            await self._stop_probe(proc)
            log.debug("sandbox.wsl.unavailable", reason="healthcheck timed out")
            return False
        except asyncio.CancelledError:
            # The one path that arrives with no timeout of its own: the caller
            # gave up on the probe and the child is still running.
            await self._stop_probe(proc)
            raise
        except OSError as exc:
            await self._stop_probe(proc)
            log.debug("sandbox.wsl.unavailable", reason=str(exc))
            return False

        if proc.returncode != 0:
            log.debug(
                "sandbox.wsl.unavailable",
                reason=_decode_wsl(stderr).strip()[:200],
                distro=self._distro,
                returncode=proc.returncode,
            )
            return False
        return True

    async def _has_tool(self, tool: str) -> bool:
        """Whether ``tool`` exists inside the distro.

        Probed rather than assumed: ``unshare`` needs util-linux and is absent
        from minimal images. Building a command around a missing binary would
        fail the *workload* with a confusing error instead of degrading the
        *containment*, which is the wrong trade — a weaker sandbox that runs
        beats a stronger one that does not exist.
        """
        try:
            proc = await asyncio.create_subprocess_exec(
                "wsl.exe",
                "-d",
                self._distro,
                "--",
                "sh",
                "-c",
                f"command -v {tool} >/dev/null 2>&1",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError:
            return False
        try:
            await asyncio.wait_for(proc.wait(), timeout=_HEALTHCHECK_TIMEOUT_SECONDS)
        except TimeoutError:
            await self._stop_probe(proc)
            return False
        except asyncio.CancelledError:
            await self._stop_probe(proc)
            raise
        except OSError:
            await self._stop_probe(proc)
            return False
        return proc.returncode == 0

    async def _distro_uid(self) -> int | None:
        """The uid the distro runs commands as, or ``None`` when unreadable.

        ``wsl.exe`` runs the distro's default user unless ``-u`` says
        otherwise; that uid decides whether ``unshare`` needs the
        user-namespace escape hatch. ``None`` is treated as non-root by the
        caller — the conservative spelling, verified by the capability probe
        that follows it.
        """
        try:
            proc = await asyncio.create_subprocess_exec(
                "wsl.exe",
                "-d",
                self._distro,
                "--",
                "id",
                "-u",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError:
            return None
        try:
            stdout, _ = await asyncio.wait_for(
                proc.communicate(), timeout=_HEALTHCHECK_TIMEOUT_SECONDS
            )
        except TimeoutError:
            await self._stop_probe(proc)
            return None
        except asyncio.CancelledError:
            await self._stop_probe(proc)
            raise
        except OSError:
            await self._stop_probe(proc)
            return None
        if proc.returncode != 0:
            return None
        try:
            return int(_decode_wsl(stdout).strip())
        except ValueError:
            return None

    async def _unshare_capability(self) -> tuple[str, ...] | None:
        """The unshare flag prefix the distro can actually run, probed once.

        ``None`` means namespaces are unavailable and the run must degrade
        to the plain ``sh -c`` form — an answer the result then records
        honestly instead of silently degrading. Probing once per backend
        instance follows the health check's own caching rationale: each
        probe is a ``wsl.exe`` roundtrip, and the answer cannot change
        between runs of the same instance. Two concurrent first runs may
        race the probe; it is idempotent, and both callers get the same
        answer.
        """
        if not self._unshare_probed:
            self._unshare_extra = await self._probe_unshare_capability()
            self._unshare_probed = True
        return self._unshare_extra

    async def _probe_unshare_capability(self) -> tuple[str, ...] | None:
        """Determine which unshare shape the distro will run — and verify it.

        ``unshare --pid --fork --mount-proc`` needs CAP_SYS_ADMIN when run
        as-is; on a stock distro an unprivileged user gets EPERM and *every*
        run fails — the failure this probe exists to prevent. The
        user-namespace escape hatch (:data:`_UNSHARE_USER_FLAGS`) makes the
        same flags work unprivileged, so it is prepended whenever the
        distro's uid is not 0. The chosen shape is then verified once by
        running it, because having the binary is not the same as being
        allowed the namespaces (``kernel.unprivileged_userns_clone=0``, a
        seccomp policy, ...): a flag set that was never tested would put an
        EPERM into every run, which is exactly what the probe prevents.
        """
        if not await self._has_tool("unshare"):
            return None
        extra = _UNSHARE_USER_FLAGS if await self._distro_uid() != 0 else ()
        verify = ("unshare", *extra, "--pid", "--fork", "--mount-proc", "true")
        try:
            proc = await asyncio.create_subprocess_exec(
                "wsl.exe",
                "-d",
                self._distro,
                "--",
                *verify,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError:
            return None
        try:
            await asyncio.wait_for(proc.wait(), timeout=_HEALTHCHECK_TIMEOUT_SECONDS)
        except TimeoutError:
            await self._stop_probe(proc)
            return None
        except asyncio.CancelledError:
            await self._stop_probe(proc)
            raise
        except OSError:
            await self._stop_probe(proc)
            return None
        return extra if proc.returncode == 0 else None

    async def _kill_distro_tree(self, pgid_file: Path) -> None:
        """Kill the distro-side process group recorded in ``pgid_file``.

        ``proc.kill()`` on the run's child reaches only the Windows
        ``wsl.exe`` client; the Linux workload it relayed keeps running —
        with the workspace open — while the result would claim it was
        killed. The run's distro-side supervisor (see ``run``) records its
        own pgid in the workspace, and this reads it back and kills the
        whole group through a fresh ``wsl.exe`` invocation, *before* the
        caller kills the client.

        Every failure is a warning, never a raise: this runs inside the
        timeout path, whose job is to end the run, and a kill that could not
        be targeted degrades to the client-only kill rather than to an
        exception. The recorded pgid is digits-only by validation — a
        workload that overwrote the file with another pid gains nothing it
        did not already have, since it runs as the same distro user and
        could have issued the same kill itself.
        """
        try:
            raw = pgid_file.read_text(encoding="utf-8").strip()
        except OSError:
            log.warning(
                "sandbox.wsl.timeout_no_pgid",
                pid_file=str(pgid_file),
                detail=(
                    "the distro-side process group could not be identified, so "
                    "only the wsl.exe client can be killed"
                ),
            )
            return
        if not raw.isdigit():
            log.warning(
                "sandbox.wsl.timeout_bad_pgid", pid_file=str(pgid_file), value=raw[:64]
            )
            return
        pgid = int(raw)
        try:
            killer = await asyncio.create_subprocess_exec(
                "wsl.exe",
                "-d",
                self._distro,
                "--",
                "sh",
                "-c",
                # No ``--`` separator: dash (Ubuntu's /bin/sh) rejects it
                # ("Illegal number: -") while accepting the negative pgid
                # directly, and the pgid is digits-only by validation anyway.
                f"kill -KILL -{pgid}",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(killer.wait(), timeout=_DISTRO_KILL_TIMEOUT_SECONDS)
        except (OSError, TimeoutError) as exc:
            log.warning("sandbox.wsl.distro_kill_failed", pgid=pgid, reason=str(exc))
            return
        if killer.returncode != 0:
            log.warning(
                "sandbox.wsl.distro_kill_failed", pgid=pgid, returncode=killer.returncode
            )

    def _build_inner_command(
        self,
        spec: SandboxSpec,
        wsl_workspace: str,
        *,
        unshare_extra: tuple[str, ...] | None = None,
    ) -> str:
        """Compose the shell string executed inside the distro.

        Layered, weakest assumption first, so that a distro missing a tool
        loses only that tool's guarantee:

        ``cd <workspace> || exit 127``
            The gate everything else stands behind, and it is **fatal**:
            ``resolve_workspace`` validates the *Windows* side of the path,
            while the distro sees the ``/mnt/<drive>/...`` translation, which
            can be missing over there even though the host path exists. A
            ``cd ... && limits; exec`` shape would short-circuit only the
            limit chain and still exec the workload — in the wrong directory,
            with the ``ulimit -v`` cap silently skipped: a fail-open jail.
            Exit 127 is the shell's own "could not get there" code.

        ``ulimit -v``
            Address-space cap in KB. Enforced by the kernel at ``brk``/``mmap``
            time, so unlike a sampling watchdog it cannot be outrun by a spike.
            Note it bounds *virtual* address space, which for a workload that
            reserves large sparse mappings (the JVM, some allocators) is
            stricter than RSS — a deliberate choice, since over-restriction
            fails loudly and under-restriction fails silently.

        ``ulimit -t``
            CPU-seconds. Complements the host-side wall-clock timeout: a
            process that spins is killed by the kernel even if the host-side
            waiter is somehow starved.

        ``unshare --net``
            Real network severance when ``allow_network`` is false. This is
            the guarantee the subprocess backend cannot make.

        ``unshare [--user --map-root-user] --pid --fork --mount-proc``
            A private PID namespace, so the workload cannot see or signal host
            processes, and every descendant dies with the namespace — closing
            the orphan-survivor hole by construction. The bracketed flags are
            the probed prefix for a non-root distro
            (:meth:`_unshare_capability`); without them a stock distro answers
            EPERM and *every* run fails instead of degrading.

        ``unshare_extra`` is that probed prefix. ``None`` means the distro
        cannot run the namespaces at all, and the plain ``sh -c`` form this
        method then returns is the degradation the *result* must record —
        never a silent one.
        """
        limits = [f"ulimit -v {spec.memory_mb * 1024}"]
        if spec.timeout_seconds is not None:
            limits.append(f"ulimit -t {max(1, int(spec.timeout_seconds) + 1)}")
        # No core dumps: a 512 MB core written into the workspace on crash is a
        # denial of service against the host disk.
        limits.append("ulimit -c 0")

        quoted_cmd = " ".join(_shell_quote(part) for part in spec.command)
        # The `|| exit 127` (not `&&`) is what makes the gate fatal — see the
        # ``cd`` entry in the docstring above.
        inner = (
            f"cd {_shell_quote(wsl_workspace)} || exit 127; "
            f"{'; '.join(limits)}; exec {quoted_cmd}"
        )

        if unshare_extra is not None:
            unshare_flags = [*unshare_extra, "--pid", "--fork", "--mount-proc"]
            if not spec.allow_network:
                unshare_flags.append("--net")
            flags = " ".join(unshare_flags)
            return f"unshare {flags} sh -c {_shell_quote(inner)}"
        return f"sh -c {_shell_quote(inner)}"

    async def open(self, spec: SandboxSpec) -> SandboxSession:
        """Refused, honestly, for now: duplex over ``wsl.exe`` is unshippable here.

        The plumbing would plausibly work — ``wsl.exe`` forwards a Linux
        child's stdio, and the whole-tree kill this contract requires would
        become a process-group kill inside the distro — but every line of
        it would ship untested: this backend's hosts are Windows without
        WSL (the dev box) and Linux without ``wsl.exe`` (the suite's), so
        there is no machine on which the session path could ever run once.
        A containment claim with no evidence behind it is exactly what
        this package refuses to make — the refusal is the implementation
        until a WSL host exists to test against, and the subprocess
        backend (:meth:`paa.sandbox.subprocess_backend.SubprocessSandbox.open`)
        is the session implementation to use instead.
        """
        raise SandboxError(
            "duplex sessions are not implemented for the WSL backend yet",
            backend=self.name,
            distro=self._distro,
            duplex_unsupported=True,
        )

    async def run(self, spec: SandboxSpec) -> SandboxResult:
        """Execute ``spec`` inside the WSL2 distro."""
        if not await self.healthcheck():
            raise SandboxError(
                "WSL backend is not available",
                distro=self._distro,
                hint="run `wsl.exe --install -d Ubuntu-24.04` or select another backend",
            )

        workspace = resolve_workspace(spec.workspace_path)
        if _UNSAFE_PATH_CHARS.search(str(workspace).replace("\\", "")):
            raise SandboxError(
                "workspace path contains characters unsafe for shell interpolation",
                workspace_path=str(workspace),
            )
        wsl_workspace = to_wsl_path(workspace)

        unshare_extra = await self._unshare_capability()
        if unshare_extra is None:
            log.warning(
                "sandbox.wsl.unshare_missing",
                detail=(
                    "namespace isolation unavailable (unshare missing, or the "
                    "distro refused its flags); falling back to ulimit only"
                ),
                distro=self._distro,
            )
        if not spec.allow_network and unshare_extra is None:
            log.warning(
                "sandbox.wsl.network_not_severed",
                detail="unshare unusable, so --net could not be applied",
            )

        inner = self._build_inner_command(spec, wsl_workspace, unshare_extra=unshare_extra)

        # The child env is passed through WSLENV-free explicit assignment via
        # `env -i`, so the distro's own environment is not inherited either.
        # Same rule as the host backend: build from empty, never subtract.
        child_env = build_child_env(
            spec,
            workspace=workspace,
            # P2-3: the operator's cross-process recursion ceiling.
            recursion_ceiling=self._settings.absolute_recursion_ceiling,
        )
        # A NAME that is not a POSIX identifier cannot be passed through the
        # `env -i` command line safely (see _ENV_KEY_PATTERN): drop it loudly
        # rather than interpolate it unquoted into the shell string.
        dropped_env_keys = sorted(
            k
            for k in child_env
            if k not in _RESERVED_ENV_KEYS and not _ENV_KEY_PATTERN.match(k)
        )
        if dropped_env_keys:
            log.warning(
                "sandbox.wsl.env_keys_dropped",
                keys=dropped_env_keys,
                detail=(
                    "env names must match ^[A-Za-z_][A-Za-z0-9_]*$ to be passed "
                    "through the `env -i` command line; these were dropped"
                ),
            )
        env_assignments = " ".join(
            f"{k}={_shell_quote(v)}"
            for k, v in sorted(child_env.items())
            if k not in _RESERVED_ENV_KEYS and _ENV_KEY_PATTERN.match(k)
        )
        wrapped = f"env -i PATH=/usr/local/bin:/usr/bin:/bin HOME={_shell_quote(wsl_workspace)} "
        wrapped += f"{env_assignments} {inner}" if env_assignments else inner

        # The distro-side tree is made killable from the host: the supervisor
        # shell is a session leader of its own (``setsid``, probed like any
        # other tool) and records its pgid — its pid — in the workspace, the
        # one directory both sides of the boundary can see. ``proc.kill()``
        # reaches only the Windows ``wsl.exe`` client; on timeout the recorded
        # group is what the host can actually kill (see
        # :meth:`_kill_distro_tree`). The recorder runs *before* the env
        # chain so ``$$`` is the setsid'd shell itself, and every process the
        # chain spawns — env, unshare, the workload, its descendants —
        # inherits that group. Without setsid the group cannot be identified
        # precisely, so no file is recorded and the timeout honestly
        # degrades to the client-only kill (with a warning) rather than
        # guessing at a group it might share with unrelated distro processes.
        have_setsid = await self._has_tool("setsid")
        pgid_name = f"{_PGID_FILE_PREFIX}{uuid.uuid4().hex[:12]}"
        pgid_file = workspace / pgid_name
        if have_setsid:
            recorder_path = _shell_quote(f"{wsl_workspace}/{pgid_name}")
            wrapped = f"printf %s $$ >{recorder_path}; {wrapped}"
        launch: list[str] = (
            ["setsid", "sh", "-c", wrapped] if have_setsid else ["sh", "-c", wrapped]
        )

        started = time.perf_counter()
        try:
            proc = await asyncio.create_subprocess_exec(
                "wsl.exe",
                "-d",
                self._distro,
                "--",
                *launch,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                stdin=asyncio.subprocess.DEVNULL,
            )
        except OSError as exc:
            raise SandboxError(
                "failed to launch wsl.exe", distro=self._distro, reason=str(exc)
            ) from exc

        timed_out = False
        killed_reason: str | None = None
        read_truncated = False
        cap = self._settings.max_capture_bytes

        try:
            # The capture is bounded *while the bytes stream*, not after the
            # fact — :func:`_read_output_capped` replaces an unbounded
            # ``communicate()`` and answers the ``truncated`` question
            # itself. The timeout wrapper keeps its old meaning: the whole
            # combined wait (both pipes to EOF plus the client's exit) is
            # the work's budget.
            if spec.timeout_seconds is None:
                stdout_raw, stderr_raw, read_truncated = await _read_output_capped(
                    proc, cap
                )
            else:
                stdout_raw, stderr_raw, read_truncated = await asyncio.wait_for(
                    _read_output_capped(proc, cap), timeout=spec.timeout_seconds
                )
        except TimeoutError:
            timed_out = True
            killed_reason = "timeout"
            stdout_raw, stderr_raw = b"", b""
            # The distro-side tree dies FIRST: proc.kill() below reaches only
            # the Windows wsl.exe client, and the Linux workload would keep
            # running — with the workspace open — while the result claimed it
            # was killed. Killing the recorded group also closes the client's
            # pipes from the far end, so the drain that follows is not held
            # hostage by a survivor.
            await self._kill_distro_tree(pgid_file)
            with contextlib.suppress(ProcessLookupError, OSError):
                proc.kill()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(proc.wait(), timeout=_DRAIN_TIMEOUT_SECONDS)
            log.warning(
                "sandbox.wsl.timeout", distro=self._distro, timeout=spec.timeout_seconds
            )

        # The pgid file served its purpose — the run is over, killed or not —
        # and must not linger in the workspace the next run inherits.
        with contextlib.suppress(OSError):
            pgid_file.unlink(missing_ok=True)

        # The reader's answer is the loss report; the length check stays as
        # belt and braces (a fallback path can still return an uncapped
        # payload whose first ``cap`` bytes are all the result keeps).
        truncated = read_truncated or len(stdout_raw) > cap or len(stderr_raw) > cap
        duration_ms = (time.perf_counter() - started) * 1000.0

        return SandboxResult(
            exit_code=proc.returncode,
            stdout=_decode_wsl(stdout_raw[:cap]),
            stderr=_decode_wsl(stderr_raw[:cap]),
            duration_ms=duration_ms,
            # ulimit -v enforces at the kernel; we get no reading back from it,
            # and reporting a fabricated number would be worse than None.
            peak_rss_mb=None,
            timed_out=timed_out,
            killed_reason=killed_reason,
            truncated_output=truncated,
            backend=self.name,
            isolation_level=self.isolation_level,
            # The enforcement claim follows the *probed* containment: "ulimit"
            # is the label for the namespace-wrapped limit chain the probe
            # verified would run. When the probe failed, the run degraded to
            # a bare ``sh -c`` and the result must not carry the probed-path
            # claim — "none" is the honest recording of the degradation, in
            # the field the ledger reads for exactly this question.
            memory_enforcement="ulimit" if unshare_extra is not None else "none",
        )


def _shell_quote(value: str) -> str:
    """POSIX single-quote a value for safe interpolation.

    ``shlex.quote`` is the obvious answer, and this is exactly it — spelled out
    because the WSL command is assembled as a string and every unquoted
    interpolation into it is a command-injection site. Agent-authored argv is
    attacker-influenced input by definition.
    """
    if not value:
        return "''"
    return "'" + value.replace("'", "'\"'\"'") + "'"
