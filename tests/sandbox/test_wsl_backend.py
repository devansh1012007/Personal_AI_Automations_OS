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
import re
import sys
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import structlog.testing

from paa.config import SandboxSettings
from paa.sandbox import wsl_backend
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
            _spec(tmp_path), "/mnt/c/workspaces/definitely-not-here"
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
        inner = sb._build_inner_command(_spec(tmp_path), str(tmp_path))

        exit_code, stdout, stderr = await _run_as_the_distro_would(inner)

        assert exit_code == 0, stderr.decode("utf-8", errors="replace")
        assert b"WORKLOAD-RAN" in stdout


# ---------------------------------------------------------------------------
# Fakes — the run path, answered by a scripted distro
# ---------------------------------------------------------------------------


class _FakeWslProcess:
    """A scripted ``wsl.exe`` child.

    Just enough of ``asyncio.subprocess.Process`` for the backend's probes
    and run path: a pid, an exit code, canned pipes, a kill that records
    itself. The ``events`` list is shared with the runner so ordering
    assertions ("the distro-side kill was issued *before* the client kill")
    can be made against one timeline.
    """

    def __init__(
        self,
        *args: str,
        pid: int = 4242,
        returncode: int = 0,
        stdout: bytes = b"",
        stderr: bytes = b"",
        communicate_hangs: bool = False,
        events: list[str] | None = None,
    ) -> None:
        self.pid = pid
        self.returncode = returncode
        self._stdout = stdout
        self._stderr = stderr
        self._communicate_hangs = communicate_hangs
        self._events = events if events is not None else []
        self.killed = False

    async def communicate(self) -> tuple[bytes, bytes]:
        if self._communicate_hangs:
            await asyncio.sleep(120.0)
        return self._stdout, self._stderr

    async def wait(self) -> int:
        return self.returncode

    def kill(self) -> None:
        self.killed = True
        self._events.append("client_kill")


class _FakeWslRunner:
    """Answers every ``asyncio.create_subprocess_exec`` the backend makes.

    The backend's only window into the distro is
    ``wsl.exe -d <distro> -- <argv...>``; answering those argvs with
    scripted processes fakes the distro faithfully enough to test the probe
    logic, the command assembly and the timeout ordering — on any host. The
    recognisable shapes are matched explicitly (the ``id -u`` probe, the
    ``unshare`` verification, the ``command -v`` tool probes, the
    ``kill -KILL`` teardown); everything else ``sh``/``setsid``-shaped is the
    run itself.
    """

    def __init__(self, distro: str = "Ubuntu-24.04") -> None:
        self.distro = distro
        #: Every argv the backend spawned, in order.
        self.calls: list[tuple[str, ...]] = []
        #: The spawn argvs that were the workload run itself, in order.
        self.run_calls: list[tuple[str, ...]] = []
        #: One shared, ordered timeline of labelled events.
        self.events: list[str] = []
        #: Scripted distro facts.
        self.tools: set[str] = {"sh", "unshare", "setsid"}
        self.distro_uid: int | None = 1000
        self.unshare_works: bool = True
        self.distro_kill_returncode: int = 0
        self.run_process: _FakeWslProcess | None = None
        #: Hook called with the wrapped command when the run spawns — the
        #: seam where the real distro-side supervisor writes its pgid file.
        #: A test plays that part by parsing the recorder redirect out of
        #: the command and writing the file it names.
        self.on_run_spawn: Callable[[str], None] | None = None

    # -- scripted answers ---------------------------------------------------

    def _new_process(self, **kwargs: object) -> _FakeWslProcess:
        return _FakeWslProcess(events=self.events, **kwargs)  # type: ignore[arg-type]

    async def create_subprocess_exec(self, *argv: str, **_kwargs: object) -> _FakeWslProcess:
        self.calls.append(argv)
        assert argv[:4] == ("wsl.exe", "-d", self.distro, "--"), f"unexpected spawn {argv!r}"
        tail = argv[4:]

        if tail == ("id", "-u"):  # the uid probe
            if self.distro_uid is None:
                return self._new_process(returncode=1)
            return self._new_process(stdout=f"{self.distro_uid}\n".encode())

        if tail[0] == "unshare":  # the capability verification
            return self._new_process(returncode=0 if self.unshare_works else 1)

        if (
            len(tail) == 3
            and tail[:2] == ("sh", "-c")
            and tail[2].startswith("command -v ")
        ):  # a tool probe
            tool = tail[2][len("command -v ") :].split()[0]
            return self._new_process(returncode=0 if tool in self.tools else 127)

        if (
            len(tail) == 3
            and tail[:2] == ("sh", "-c")
            and tail[2].startswith("kill -KILL")
        ):  # the distro-side teardown (the timeout path)
            self.events.append(f"distro_kill:{tail[2]}")
            return self._new_process(returncode=self.distro_kill_returncode)

        # Anything else the backend runs through a shell is the run itself,
        # optionally setsid-wrapped: ("setsid", "sh", "-c", wrapped) or
        # ("sh", "-c", wrapped).
        if tail[0] == "setsid" or tail[:2] == ("sh", "-c"):
            self.run_calls.append(argv)
            if self.on_run_spawn is not None:
                self.on_run_spawn(tail[-1])
            if self.run_process is not None:
                return self.run_process
            return self._new_process(stdout=b"ok\n")

        raise AssertionError(f"unrecognised spawn {argv!r}")

    # -- helpers for the assertions ------------------------------------------

    def run_wrapped_command(self) -> str:
        """The shell string of the (last) run spawn."""
        argv = self.run_calls[-1]
        return argv[argv.index("-c", 4) + 1]


class _AsyncioOverFakeWsl:
    """``wsl_backend.asyncio`` with one faked member: the spawn.

    Patching the module attribute — not the global ``asyncio`` — follows the
    conftest's ``WaitForRecorder`` precedent: a test that fakes the distro
    must not silently fake every other coroutine in the process, so
    ``wait_for`` and the ``subprocess`` constants stay real.
    """

    def __init__(self, real: Any, spawn: Any) -> None:
        self._real = real
        self._spawn = spawn

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    async def create_subprocess_exec(self, *argv: str, **kwargs: Any) -> Any:
        return await self._spawn(*argv, **kwargs)


@pytest.fixture
def fake_wsl(monkeypatch: pytest.MonkeyPatch) -> _FakeWslRunner:
    """A scripted distro behind the backend's only window into it.

    ``to_wsl_path`` needs a Windows drive letter, which a POSIX test host's
    tmp_path does not have — the fake keeps the *translation* honest for the
    assertions that need one ("/mnt/c/ws") while the workspace itself stays
    a real host directory. The health check is bypassed by setting the
    cached answer directly: these tests are about the run path, and the
    cache is the documented seam for it.
    """
    runner = _FakeWslRunner()
    monkeypatch.setattr(
        wsl_backend,
        "asyncio",
        _AsyncioOverFakeWsl(asyncio, runner.create_subprocess_exec),
    )
    monkeypatch.setattr(wsl_backend, "to_wsl_path", lambda _p: "/mnt/c/ws")
    return runner


def _ready_backend() -> WslSandbox:
    """A backend whose health check already answered yes."""
    sb = WslSandbox()
    sb._healthy = True
    return sb


def _run_spec(workspace: Path) -> SandboxSpec:
    """A one-shot run spec that finishes quickly when the distro lets it."""
    return SandboxSpec(
        command=("python", "-c", "print('ok')"),
        workspace_path=workspace,
        memory_mb=256,
        timeout_seconds=5.0,
    )


def _record_pgid_as_the_distro_would(workspace: Path, pgid: int) -> Callable[[str], None]:
    """A spawn hook that plays the distro-side supervisor's recorder role.

    The real supervisor's first statement records its own pgid —
    ``printf %s $$ >'…/.paa-wsl-pgid-…'`` — the one file both sides of the
    Windows/WSL boundary can see. The fake runner cannot execute shell, so a
    test plays that one part of the distro itself: the returned hook parses
    the recorder redirect out of the wrapped command and writes the pgid file
    it names into the *host-side* workspace (the wrapped command names the
    ``/mnt/c`` translation, so only the basename is kept — the workspace is
    the same directory seen from both sides).
    """

    def record(wrapped: str) -> None:
        match = re.search(r"printf %s \$\$ >'([^']+)'", wrapped)
        assert match is not None, (
            "the run does not record a distro-side pgid: " f"{wrapped!r}"
        )
        name = match.group(1).rsplit("/", 1)[-1]
        (workspace / name).write_text(f"{pgid}\n", encoding="utf-8")

    return record


# ---------------------------------------------------------------------------
# The unshare capability probe — non-root distros must run, not EPERM
# ---------------------------------------------------------------------------


class TestTheUnshareCapabilityProbe:
    async def test_a_non_root_distro_gets_the_user_namespace_escape_hatch(
        self, tmp_path: Path, fake_wsl: _FakeWslRunner
    ) -> None:
        """``unshare --pid`` as a non-root user needs ``--user --map-root-user``.

        On a stock Ubuntu-24.04 distro the runtime's user is not root, and a
        bare ``unshare --pid --fork --mount-proc`` answers EPERM — every run
        would fail instead of degrading. The probed command shape must carry
        the user-namespace flags whenever the distro's uid is not 0.
        """
        fake_wsl.distro_uid = 1000
        result = await _ready_backend().run(_run_spec(tmp_path))

        wrapped = fake_wsl.run_wrapped_command()
        assert (
            "unshare --user --map-root-user --pid --fork --mount-proc" in wrapped
        ), f"user-namespace flags missing from the probed shape: {wrapped!r}"
        assert result.exit_code == 0
        assert result.memory_enforcement == "ulimit"

    async def test_a_root_distro_does_not_get_the_user_flags(
        self, tmp_path: Path, fake_wsl: _FakeWslRunner
    ) -> None:
        """Root already holds CAP_SYS_ADMIN; the escape hatch is not for it.

        The guard against over-application: a root distro must keep the bare
        flag set, because ``--map-root-user`` there would needlessly map the
        real root onto a namespace-local one.
        """
        fake_wsl.distro_uid = 0
        await _ready_backend().run(_run_spec(tmp_path))

        wrapped = fake_wsl.run_wrapped_command()
        assert "unshare --pid --fork --mount-proc" in wrapped
        assert "--user" not in wrapped

    async def test_a_probe_that_fails_degrades_with_an_honest_result(
        self, tmp_path: Path, fake_wsl: _FakeWslRunner
    ) -> None:
        """When the distro refuses the namespaces, the run degrades and says so.

        A distro can have the binary and still refuse the namespaces (user
        namespaces disabled, a seccomp policy). The run must not fail —
        degrading to the plain ``sh -c`` form is the documented trade — and
        the result must record the degradation instead of silently carrying
        the probed path's claim.
        """
        fake_wsl.distro_uid = 1000
        fake_wsl.unshare_works = False
        result = await _ready_backend().run(_run_spec(tmp_path))

        wrapped = fake_wsl.run_wrapped_command()
        assert "unshare" not in wrapped, "must degrade to the plain sh -c form"
        assert result.exit_code == 0, "the degraded run still runs the workload"
        assert result.memory_enforcement == "none", "the degradation is recorded"

    async def test_the_capability_is_probed_once_not_per_run(
        self, tmp_path: Path, fake_wsl: _FakeWslRunner
    ) -> None:
        """The probe is a backend-level fact, cached like the health check.

        Each probe is a ``wsl.exe`` roundtrip — the health check's own
        caching rationale — and the answer cannot change between runs of the
        same backend instance, so two runs must ask the distro once.
        """
        sb = _ready_backend()
        await sb.run(_run_spec(tmp_path))
        await sb.run(_run_spec(tmp_path))

        uid_probes = [c for c in fake_wsl.calls if c[4:] == ("id", "-u")]
        verifications = [c for c in fake_wsl.calls if c[4:5] == ("unshare",)]
        tool_probes = [
            c
            for c in fake_wsl.calls
            if len(c) == 7 and c[4:6] == ("sh", "-c") and "command -v unshare" in c[6]
        ]
        assert len(uid_probes) == 1
        assert len(verifications) == 1
        assert len(tool_probes) == 1

    async def test_an_unreadable_uid_is_treated_as_non_root(
        self, tmp_path: Path, fake_wsl: _FakeWslRunner
    ) -> None:
        """An ``id -u`` that cannot be answered keeps the escape hatch.

        ``wsl.exe`` can fail to report the distro's uid (the VM busy starting,
        a transient spawn failure). Reading that failure as root would drop
        the ``--user --map-root-user`` prefix and put an EPERM into *every*
        run of a stock distro — the exact failure the probe exists to
        prevent — so the conservative reading (non-root) is the only honest
        one. The capability verification still decides what actually runs.
        """
        fake_wsl.distro_uid = None
        result = await _ready_backend().run(_run_spec(tmp_path))

        wrapped = fake_wsl.run_wrapped_command()
        assert (
            "unshare --user --map-root-user --pid --fork --mount-proc" in wrapped
        ), f"an unreadable uid must keep the escape hatch: {wrapped!r}"
        assert result.exit_code == 0
        assert result.memory_enforcement == "ulimit"

    async def test_a_distro_without_the_unshare_binary_degrades_too(
        self, tmp_path: Path, fake_wsl: _FakeWslRunner
    ) -> None:
        """Binary absence must degrade exactly like a capability refusal.

        A minimal image without util-linux has no ``unshare`` at all — the
        probe's first gate. The run must not fail: it degrades to the plain
        ``sh -c`` form and records the same honest ``none`` a distro that
        *refuses* the namespaces records, so "no namespaces" has one answer
        regardless of why.
        """
        fake_wsl.tools.discard("unshare")
        result = await _ready_backend().run(_run_spec(tmp_path))

        wrapped = fake_wsl.run_wrapped_command()
        assert "unshare" not in wrapped, "must degrade to the plain sh -c form"
        assert result.exit_code == 0, "the degraded run still runs the workload"
        assert result.memory_enforcement == "none", "the degradation is recorded"


# ---------------------------------------------------------------------------
# The timeout — the distro-side tree dies before the wsl.exe client
# ---------------------------------------------------------------------------


class TestTheTimeoutKillsTheDistroSide:
    async def test_the_distro_side_tree_dies_before_the_wsl_exe_client(
        self, tmp_path: Path, fake_wsl: _FakeWslRunner
    ) -> None:
        """A timeout must kill the Linux workload, not just its Windows relay.

        ``proc.kill()`` reaches only the ``wsl.exe`` client; the distro-side
        process it launched keeps running — with the workspace open — while
        the result claims it was killed. The run therefore makes the
        distro-side supervisor a session leader of its own (``setsid``),
        has it record its pgid in the workspace (a directory both sides of
        the boundary can see), and on timeout kills that group through a
        fresh ``wsl.exe`` invocation *before* killing the client.
        """
        pgid = 31337
        # The workload outlives its budget: the run's communicate() hangs
        # until the (real) wait_for fires the timeout.
        fake_wsl.run_process = _FakeWslProcess(
            pid=4242, communicate_hangs=True, events=fake_wsl.events
        )

        def play_the_distro_side_supervisor(wrapped: str) -> None:
            """Do what the setsid'd supervisor does: record the pgid.

            The fake cannot execute shell, so the test plays the one part of
            the distro the ordering depends on: parse the recorder redirect
            out of the wrapped command and write the pgid file it names.
            """
            match = re.search(r"printf %s \$\$ >'([^']+)'", wrapped)
            assert match is not None, (
                "the run does not record a distro-side pgid: " f"{wrapped!r}"
            )
            name = match.group(1).rsplit("/", 1)[-1]
            (tmp_path / name).write_text(f"{pgid}\n", encoding="utf-8")

        fake_wsl.on_run_spawn = play_the_distro_side_supervisor

        result = await _ready_backend().run(
            SandboxSpec(
                command=("python", "-c", "import time; time.sleep(120)"),
                workspace_path=tmp_path,
                memory_mb=256,
                timeout_seconds=0.5,
            )
        )

        # The run reports the timeout it enforced...
        assert result.timed_out is True
        assert result.killed_reason == "timeout"
        # ...and the client was launched through a setsid'd supervisor...
        assert fake_wsl.run_calls[-1][4] == "setsid"
        # ...whose distro-side group was killed *before* the client was:
        # one timeline, two events, in exactly that order. (The kill spells
        # the pgid the way dash accepts: ``kill -KILL -<pgid>``, no ``--``.)
        assert fake_wsl.events == [
            f"distro_kill:kill -KILL -{pgid}",
            "client_kill",
        ]
        # The pgid file does not linger in the workspace after the run.
        assert not list(tmp_path.glob(".paa-wsl-pgid-*"))

    async def test_a_timeout_without_a_recorded_pgid_degrades_to_the_client_kill(
        self, tmp_path: Path, fake_wsl: _FakeWslRunner
    ) -> None:
        """Without ``setsid`` there is no pgid — and no guessed distro kill.

        A distro without ``setsid`` cannot make the supervisor a session
        leader, so nothing records a pgid and the timeout cannot know which
        distro-side group is the run's. Guessing would risk killing an
        unrelated group, so the honest degradation is the client-only kill —
        warned, not silent — and the result still reports the timeout it
        enforced.
        """
        fake_wsl.tools.discard("setsid")
        fake_wsl.run_process = _FakeWslProcess(
            pid=4242, communicate_hangs=True, events=fake_wsl.events
        )

        with structlog.testing.capture_logs() as captured:
            result = await _ready_backend().run(
                SandboxSpec(
                    command=("python", "-c", "import time; time.sleep(120)"),
                    workspace_path=tmp_path,
                    memory_mb=256,
                    timeout_seconds=0.5,
                )
            )

        assert result.timed_out is True
        assert result.killed_reason == "timeout"
        # The run was not setsid-wrapped, so nothing was ever recorded...
        assert fake_wsl.run_calls[-1][4] == "sh"
        assert not list(tmp_path.glob(".paa-wsl-pgid-*"))
        # ...and no distro-side group was guessed at: the only kill on the
        # timeline is the wsl.exe client's, and the degradation said so.
        assert fake_wsl.events == ["client_kill"]
        assert [
            e for e in captured if e.get("event") == "sandbox.wsl.timeout_no_pgid"
        ], "the missing pgid must be a visible warning, not a silent guess"

    async def test_a_failed_distro_kill_does_not_break_the_timeout_path(
        self, tmp_path: Path, fake_wsl: _FakeWslRunner
    ) -> None:
        """A distro kill that answers failure must not wedge the timeout.

        The kill is a fresh ``wsl.exe`` invocation, and it can fail (the
        group already gone, the distro mid-teardown). The timeout path must
        still finish: the kill is attempted *before* the client kill, the
        failure is a warning rather than an exception, the result reports
        the timeout either way, and the pgid file is still cleaned up.
        """
        pgid = 31337
        fake_wsl.run_process = _FakeWslProcess(
            pid=4242, communicate_hangs=True, events=fake_wsl.events
        )
        fake_wsl.on_run_spawn = _record_pgid_as_the_distro_would(tmp_path, pgid)
        fake_wsl.distro_kill_returncode = 1

        with structlog.testing.capture_logs() as captured:
            result = await _ready_backend().run(
                SandboxSpec(
                    command=("python", "-c", "import time; time.sleep(120)"),
                    workspace_path=tmp_path,
                    memory_mb=256,
                    timeout_seconds=0.5,
                )
            )

        # The kill was attempted — and answered failure — *before* the client
        # was killed: one timeline, still in exactly that order.
        assert fake_wsl.events == [
            f"distro_kill:kill -KILL -{pgid}",
            "client_kill",
        ]
        # The failure cost a warning, not the timeout's own enforcement...
        assert result.timed_out is True
        assert result.killed_reason == "timeout"
        assert [
            e for e in captured if e.get("event") == "sandbox.wsl.distro_kill_failed"
        ], "a failed distro kill must be reported, not swallowed"
        # ...and the pgid file does not linger after the run.
        assert not list(tmp_path.glob(".paa-wsl-pgid-*"))


# ---------------------------------------------------------------------------
# The healthcheck cache — a transient negative must not outlive the moment
# ---------------------------------------------------------------------------


class TestTheHealthcheckCache:
    """Only a *positive* probe is cached; a negative one is re-probed.

    The probe's 15 s budget sits exactly on top of the cold-start cost the
    project itself documents ("a cold WSL VM can take 10-15s to answer its
    healthcheck"). One slow start caching ``False`` for the backend
    instance's lifetime would downgrade ``auto`` mode to the process-level
    sandbox forever and make explicit ``backend="wsl"`` answer "not
    available" until restart — a transient availability failure read as a
    permanent one. The positive answer *is* cached: the factory probes every
    backend on every ``auto`` selection, and a distro that answered once
    need not be asked again per run.
    """

    async def test_a_negative_answer_is_reprobed_and_a_positive_one_is_cached(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        sb = WslSandbox()
        probes: list[bool] = []

        async def scripted_probe() -> bool:
            # One wedged cold start, then the VM is up.
            answer = [False, True, True][len(probes)]
            probes.append(answer)
            return answer

        monkeypatch.setattr(sb, "_probe", scripted_probe)

        # The wedged start answers False — and is NOT remembered...
        assert await sb.healthcheck() is False
        # ...the next call probes again and finds the distro up...
        assert await sb.healthcheck() is True
        assert len(probes) == 2
        # ...and the positive answer now holds without another roundtrip.
        assert await sb.healthcheck() is True
        assert await sb.healthcheck() is True
        assert len(probes) == 2


# ---------------------------------------------------------------------------
# The probe clients — a wedged wsl.exe must not leak
# ---------------------------------------------------------------------------


class _HungWslClient:
    """A ``wsl.exe`` that never answers until it is killed.

    ``kill()`` is what flips ``wait()`` from spinning to answering — the real
    child dies on the signal, and the fake models exactly that coupling so
    the test stays fast without pretending the kill did not happen.
    """

    def __init__(self) -> None:
        self.pid = 9999
        self.returncode: int | None = None
        self.killed = False

    async def communicate(self) -> tuple[bytes, bytes]:
        await asyncio.sleep(120.0)
        return b"", b""

    async def wait(self) -> int:
        # ASYNC110: the fake has no event to await — ``killed`` is a plain
        # attribute the backend's kill sets, and the spin answers only
        # after it, mirroring the real child's death-on-signal coupling.
        while not self.killed:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
        self.returncode = -9
        return self.returncode

    def kill(self) -> None:
        self.killed = True


class _ProbeSpawnProxy:
    """``wsl_backend.asyncio`` with the spawn answered by one scripted child.

    The ``fake_wsl`` fixture asserts the ``-d <distro> --`` argv shape, which
    the host-side probes (``wsl.exe --status``-shaped invocations) do not
    carry; the probe tests need a proxy of their own. Everything but the
    spawn stays the real module ``asyncio``, per the conftest precedent.
    """

    def __init__(self, real: Any, proc: _HungWslClient) -> None:
        self._real = real
        self._proc = proc
        self.spawned: list[tuple[str, ...]] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    async def create_subprocess_exec(self, *argv: str, **_kwargs: Any) -> _HungWslClient:
        self.spawned.append(argv)
        return self._proc


@pytest.fixture
def wedged_probe(monkeypatch: pytest.MonkeyPatch) -> _ProbeSpawnProxy:
    """A probe environment where ``wsl.exe`` exists but never answers.

    ``IS_WINDOWS`` and the ``wsl.exe`` lookup are faked at the module seam —
    the probe's own first gate — so the spawn path is exercised on this POSIX
    host, and the healthcheck budget is shrunk to keep the test fast without
    a fake clock.
    """
    proc = _HungWslClient()
    proxy = _ProbeSpawnProxy(asyncio, proc)
    monkeypatch.setattr(wsl_backend, "asyncio", proxy)
    monkeypatch.setattr(wsl_backend, "IS_WINDOWS", True)
    monkeypatch.setattr(wsl_backend, "shutil", SimpleNamespace(which=lambda _name: "/fake/wsl.exe"))
    monkeypatch.setattr(wsl_backend, "_HEALTHCHECK_TIMEOUT_SECONDS", 0.05)
    return proxy


class TestAWedgedProbeDoesNotLeakItsClient:
    """A probe that gives up on its ``wsl.exe`` must kill and reap it.

    On the timeout and cancellation paths the child is *still running* when
    the await gives up — nothing else reaps it. A leaked ``wsl.exe`` per
    wedged probe holds the event loop's transport table (and, on the
    PIPE-bearing probes, an unread pipe) open; a healthcheck that fires per
    backend per ``auto`` selection can accumulate them for the life of the
    process.
    """

    async def test_a_timed_out_probe_kills_its_client(self, wedged_probe: _ProbeSpawnProxy) -> None:
        proc = wedged_probe._proc
        sb = WslSandbox()

        assert await sb._probe() is False
        assert proc.killed is True, "the hung client must be killed, not leaked"
        # And the reaping wait answered: the client is not left to the watcher.
        assert proc.returncode == -9

    async def test_a_timed_out_tool_probe_kills_its_client(
        self, wedged_probe: _ProbeSpawnProxy
    ) -> None:
        proc = wedged_probe._proc
        sb = WslSandbox()

        assert await sb._has_tool("unshare") is False
        assert proc.killed is True

    async def test_a_cancelled_probe_kills_its_client_and_reraises(
        self, wedged_probe: _ProbeSpawnProxy
    ) -> None:
        proc = wedged_probe._proc
        sb = WslSandbox()

        task = asyncio.create_task(sb._probe())
        await asyncio.sleep(0.02)
        assert not task.done()
        task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await task
        assert proc.killed is True, "the caller's cancel still owns the child"


# ---------------------------------------------------------------------------
# The `env -i` assembly — env *keys* are unquoted interpolation
# ---------------------------------------------------------------------------


class TestTheEnvAssignmentsAreIdentifierChecked:
    """``spec.env`` keys must be POSIX names before they reach the shell string.

    The assignments are assembled as ``env -i NAME=value ...`` — the *values*
    go through ``_shell_quote``, but the keys are interpolated raw, and
    ``SandboxSpec.env`` has no key-name validator while its keys come from
    caller code (skill manifests included). A key with a space, ``;``,
    ``$(`` — or even a harmless ``=`` — breaks out of the assignment and
    injects into the command line. Quoting the key is not an answer either:
    ``env`` cannot parse ``'A B'=x`` as an assignment. So non-identifier keys
    are **dropped loudly** — the identifier keys the workload was actually
    promised still travel.
    """

    async def test_non_identifier_keys_are_dropped_and_identifier_keys_travel(
        self, tmp_path: Path, fake_wsl: _FakeWslRunner
    ) -> None:
        spec = SandboxSpec(
            command=("python", "-c", "print('ok')"),
            workspace_path=tmp_path,
            memory_mb=256,
            timeout_seconds=5.0,
            env={
                "GOOD_KEY": "value",
                "OK_2": "fine",
                "A B": "injected",
                "A=B": "corrupt",
                "$(evil)": "boom",
                "9KEY": "digit-led",
            },
        )

        with structlog.testing.capture_logs() as captured:
            result = await _ready_backend().run(spec)

        wrapped = fake_wsl.run_wrapped_command()
        assert result.ok
        # The names a shell accepts as an assignment travel, values quoted.
        assert "GOOD_KEY='value'" in wrapped
        assert "OK_2='fine'" in wrapped
        # Every key outside ^[A-Za-z_][A-Za-z0-9_]*$ is gone — payload and all.
        assert "injected" not in wrapped
        assert "corrupt" not in wrapped
        assert "boom" not in wrapped
        assert "digit-led" not in wrapped
        # The loss is a warning that names what was dropped, not silence.
        dropped = [e for e in captured if e.get("event") == "sandbox.wsl.env_keys_dropped"]
        assert dropped, "dropping env keys must be visible, not silent"
        assert dropped[0]["keys"] == sorted(["9KEY", "A B", "A=B", "$(evil)"])

    async def test_a_spec_with_clean_env_keys_drops_nothing(
        self, tmp_path: Path, fake_wsl: _FakeWslRunner
    ) -> None:
        spec = SandboxSpec(
            command=("python", "-c", "print('ok')"),
            workspace_path=tmp_path,
            memory_mb=256,
            timeout_seconds=5.0,
            env={"GOOD_KEY": "value"},
        )

        with structlog.testing.capture_logs() as captured:
            await _ready_backend().run(spec)

        assert fake_wsl.run_wrapped_command().find("GOOD_KEY='value'") != -1
        assert not [e for e in captured if e.get("event") == "sandbox.wsl.env_keys_dropped"]

    async def test_windows_bootstrap_keys_never_reach_the_distro_env(
        self, tmp_path: Path, fake_wsl: _FakeWslRunner
    ) -> None:
        """The Windows-host bootstrap vars are filtered, not shipped.

        ``NUMBER_OF_PROCESSORS`` is the finding that named this class of
        leak: a Windows host's core count, which inside the distro would
        have anything sizing parallelism from it (``make -j
        $NUMBER_OF_PROCESSORS``) read a fact about the *host*, not the VM.
        ``build_child_env`` writes it (and ``SYSTEMROOT``/``WINDIR``/
        ``PATHEXT``/``TEMP``/``TMP``) on a Windows host, and a caller can
        also set them through ``spec.env`` — so the ``env -i`` assembly
        excludes them by name (``_RESERVED_ENV_KEYS``) the same way the
        docker backend's ``_WINDOWS_ONLY_ENV_KEYS`` does.
        """
        spec = SandboxSpec(
            command=("python", "-c", "print('ok')"),
            workspace_path=tmp_path,
            memory_mb=256,
            timeout_seconds=5.0,
            env={
                "NUMBER_OF_PROCESSORS": "64",
                "SYSTEMROOT": r"C:\Windows",
                "WINDIR": r"C:\Windows",
                "PATHEXT": ".COM;.EXE;.BAT",
                "TEMP": r"C:\Temp",
                "TMP": r"C:\Temp",
                "GOOD_KEY": "travels",
            },
        )

        await _ready_backend().run(spec)

        wrapped = fake_wsl.run_wrapped_command()
        # The values are distinctive on purpose: a value in the wrapped
        # string means the key shipped. The keys are checked as whole
        # assignments, not as bare values: an env-assignment is atomic
        # (``KEY=VALUE``), so a missing assignment proves both halves —
        # while a bare value probe ("64") false-positives on any host
        # fragment that happens to embed the same digits (a pytest tmp
        # counter, a CPU count in a runner env).
        for key in (
            "NUMBER_OF_PROCESSORS",
            "SYSTEMROOT",
            "WINDIR",
            "PATHEXT",
            "TEMP",
            "TMP",
        ):
            assert f"{key}=" not in wrapped, f"the bootstrap key {key} reached the distro"
        # The distinctive payloads did not ship either.
        for value in ("C:\\Windows", ".COM;.EXE;.BAT", "C:\\Temp"):
            assert value not in wrapped, f"the bootstrap value {value!r} reached the distro"
        # The ordinary name beside them still travels, so the filter is not
        # a blanket silence.
        assert "GOOD_KEY='travels'" in wrapped
