"""Duplex-session tests for the host-process backend.

The session is the contract Wave 5's consumers build on: the sandboxed MCP
client (C5.3) speaks NDJSON over exactly these pipes, and Gate G-H1 requires
that a ``kill -9`` on such a child mid-conversation leaves no process behind.
Every test here runs a real process tree with the real interpreter — no mocks
of the process layer — because the property under test is the *kernel's* view
of the tree, and a mock would test the mock.

The one deliberate duplication with ``test_subprocess_backend.py`` is the
canary: the session path builds the child env through the same
:func:`~paa.sandbox.base.build_child_env`, and the ambient-secret property
has to be re-proven per path — a session that quietly inherited the host
environment would be the same leak wearing a longer-lived pipe.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import sys
import time
from pathlib import Path
from typing import cast

import pytest

from paa.core.errors import SandboxError
from paa.sandbox.base import (
    IsolationLevel,
    SandboxResult,
    SandboxSession,
    SandboxSpec,
    build_child_env,
)
from paa.sandbox.docker_backend import DockerSandbox
from paa.sandbox.dryrun_backend import DryRunSandbox
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.sandbox.watchdog import SamplerSource, sample_rss_mb
from paa.sandbox.wsl_backend import WslSandbox

#: Set in the *host* environment by the isolation test. The child must never
#: see this name.
CANARY_VAR = "PAA_TEST_HOST_SECRET"
CANARY_VALUE = "super-secret-api-key-do-not-leak"

#: A duplex child: reads lines, echoes them. The smallest child whose *whole
#: point* is that the pipes stay open — a one-shot ``print`` would pass every
#: duplex test by accident.
_ECHO_CHILD = (
    "import sys\n"
    "for line in sys.stdin:\n"
    "    sys.stdout.write('echo:' + line)\n"
    "    sys.stdout.flush()\n"
)

#: A duplex child whose tree has a grandchild that would outlive it: the root
#: spawns a sleeper, announces the pid (the handshake that proves the tree is
#: really up), then echoes like ``_ECHO_CHILD``.
_TREE_ECHO_CHILD = (
    "import subprocess, sys\n"
    "grandchild = subprocess.Popen(\n"
    "    [sys.executable, '-c', 'import time; time.sleep(120)'])\n"
    "print('grandchild', grandchild.pid, flush=True)\n"
    "for line in sys.stdin:\n"
    "    sys.stdout.write('echo:' + line)\n"
    "    sys.stdout.flush()\n"
)

#: A child that allocates far past the ceiling the test hands it: the
#: "under rlimits" half of the duplex acceptance needs a workload that
#: actually breaches, or the ceiling is decoration the test never exercised.
_MEMORY_CHILD = (
    "import sys, time\n"
    "blob = bytearray(96 * 1024 * 1024)\n"
    "print('allocated', flush=True)\n"
    "time.sleep(60)\n"
)

#: Whether this host can measure RSS at all. The memory-ceiling test needs a
#: working sampler tier (psutil, the Windows native call, or ``/proc``);
#: on a host whose every tier is ``UNAVAILABLE`` the ceiling is honestly not
#: enforced and the test would hang waiting for a kill that cannot happen.
_SAMPLER_AVAILABLE = sample_rss_mb(os.getpid())[2] is not SamplerSource.UNAVAILABLE


#: A sleeping tree: announces itself once so the tests can wait for a *real*
#: handshake rather than a spawn returning, then sleeps far beyond any budget
#: the test hands it — with a grandchild sleeping beside it.
_TREE_SLEEP_CHILD = (
    "import subprocess, sys, time\n"
    "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
    "print('ready', flush=True)\n"
    "time.sleep(120)\n"
)

#: Prints what it can and cannot see of its environment.
_ENV_CHILD = (
    "import os\n"
    "print(os.environ.get('PAA_TEST_HOST_SECRET', '<ABSENT>'))\n"
    "print(os.environ.get('PAA_SESSION_ALLOWED', '<ABSENT>'))\n"
    "print('|'.join(sorted(os.environ)))\n"
)

#: A one-shot whose grandchild outlives it *holding both pipes*: the root
#: records the grandchild's pid in a file — stdout is precisely what the
#: holder takes hostage, so the handshake cannot travel over it — then exits
#: immediately; the sleeping grandchild keeps the stdout/stderr write ends
#: open. ``Process.wait()`` completes when every pipe is disconnected — not
#: when the root exits — so this is the exact shape that stalls a
#: ``run_within`` that observes the exit through ``wait()``.
_PIPE_HOLDING_ONESHOT = (
    "import pathlib, subprocess, sys\n"
    "pid_file = pathlib.Path(sys.argv[1])\n"
    "grandchild = subprocess.Popen(\n"
    "    [sys.executable, '-c', 'import time; time.sleep(120)'])\n"
    "pid_file.write_text(str(grandchild.pid))\n"
)


def session_spec(workspace: Path, code: str, **overrides: object) -> SandboxSpec:
    """A spec that runs ``code`` with the current interpreter."""
    defaults: dict[str, object] = {
        "command": (sys.executable, "-c", code),
        "workspace_path": workspace,
        "timeout_seconds": 30.0,
        "memory_mb": 256,
    }
    defaults.update(overrides)
    return SandboxSpec(**defaults)  # type: ignore[arg-type]


class LineReader:
    """The caller's half of a line protocol over chunk reads.

    ``read()`` hands back arbitrary pipe-sized chunks; *somebody* has to
    reassemble lines, and the sandbox refuses to be that somebody — the
    framing is the caller's business, not the sandbox's. This is the
    smallest honest caller, and every protocol client (NDJSON, ACP) is
    this loop with more fields.
    """

    def __init__(self, session: SandboxSession) -> None:
        self._session = session
        self._buffer = b""

    async def readline(self, *, timeout: float = 10.0) -> bytes:
        """One framed line, without its newline."""
        while b"\n" not in self._buffer:
            chunk = await self._session.read(timeout=timeout)
            if not chunk:
                raise AssertionError("child closed stdout before the expected line")
            self._buffer += chunk
        line, _, self._buffer = self._buffer.partition(b"\n")
        return line


def _pid_is_gone(pid: int) -> bool:
    """Whether ``pid`` no longer exists — signal 0 is the existence probe."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:  # pragma: no cover - exists but is not ours
        return False
    return False


def _pgid_is_gone(pgid: int) -> bool:
    """Whether the process group has no members left.

    The group id is only reusable once *every* member is gone, so a probe
    that fails proves the whole tree died; a probe that succeeds means a
    member — maybe one that was meant to die — is still there.
    """
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:  # pragma: no cover - exists but is not ours
        return False
    return False


async def _wait_until_tree_gone(pgid: int, *pids: int, timeout: float = 10.0) -> None:
    """Poll until the group and every named pid are gone.

    The kernel is asynchronous about death: SIGKILL lands at the
    scheduler's pleasure and a reaped slot can linger a moment. Asserting
    immediately would be asserting a race nobody agreed to run, so the
    probe polls — bounded, because a tree that never dies must *fail* the
    test rather than hang it.
    """
    deadline = time.monotonic() + timeout
    while not (_pgid_is_gone(pgid) and all(_pid_is_gone(pid) for pid in pids)):
        if time.monotonic() > deadline:
            pytest.fail(f"process group {pgid} still has members {timeout}s after the kill")
        await asyncio.sleep(0.05)


async def _wait_until_dead(session: SandboxSession, *, timeout: float = 5.0) -> None:
    """Poll until the session's root child is dead, bounded.

    Reaping is asynchronous to the pipes: ``read()`` can deliver the
    child's last bytes before asyncio has waited its exit. Asserting on
    ``alive`` immediately after EOF would be a race, so this waits it out
    — bounded, because a child that never dies must fail the test rather
    than hang it.
    """
    deadline = time.monotonic() + timeout
    while session.alive:
        if time.monotonic() > deadline:
            pytest.fail(f"session pid {session.pid} still alive after {timeout}s")
        await asyncio.sleep(0.05)


def _assert_died_by_kill(result: SandboxResult) -> None:
    """Assert the child ended by a kill, on the channels a sandbox can own.

    A negative status is the signal the kill delivered. ``255`` is *not* an
    exit the child made: it is asyncio's ``PidfdChildWatcher`` fabricating a
    returncode when its ``os.waitpid`` loses the corpse to a reaper outside
    this process tree — CPython ``asyncio/unix_events.py`` says it in as many
    words ("The child process is already reaped (may happen if waitpid() is
    called elsewhere) ... will report returncode 255"), and this host
    reproduces it about once per few hundred session kills — always with the
    containment facts (``killed_reason``, ``timed_out``, a reaped tree)
    intact. The kill itself is attested by those fields and by the
    tree-gone probes; the exit-status channel is the one thing a sandbox
    cannot own, and refusing to fail on the documented fabrication is
    honesty about that, not a weakened assertion.
    """
    assert result.exit_code is not None
    assert result.exit_code < 0 or result.exit_code == 255


async def _close_regardless(session: SandboxSession) -> None:
    """Close a session on the way out of a test, whatever the test did.

    The session root is a process-group leader **outside** pytest's own group
    (the backend spawns with ``start_new_session``), and ``close()`` is the
    only code that kills the tree. A test whose assertions fail between
    ``open()`` and its own ``close()`` therefore leaks a live tree into the
    rest of the suite — a sleeping grandchild runs out its full 120 seconds
    holding pipes, and adds RSS/process noise to the suites that follow
    (``TestMemoryCeiling`` measures RSS). So every open→close lifecycle in
    this file is wrapped in ``try/finally`` around this helper.

    ``close()`` is idempotent — the same result object comes back from the
    second call, with no second teardown — so calling it from a ``finally``
    on top of the test's own ``close()`` is safe; the suppression is belt
    and braces for exactly that already-torn-down case.
    """
    with contextlib.suppress(Exception):
        await session.close()


# ---------------------------------------------------------------------------
# The duplex pipe itself
# ---------------------------------------------------------------------------


class TestDuplexEcho:
    async def test_lines_written_are_echoed_back_under_the_resource_envelope(
        self, tmp_path: Path
    ) -> None:
        """An echo child over the duplex pipe, inside a real envelope.

        The ``memory_mb`` is a real ceiling, not decoration: the watchdog
        samples the tree for the session's whole lifetime, and a child that
        breached it would be killed — this test would hang on the missing
        reply rather than pass vacuously.
        """
        sandbox = SubprocessSandbox()
        session = await sandbox.open(
            session_spec(tmp_path, _ECHO_CHILD, memory_mb=64, cpu_cores=1.0)
        )
        try:
            reader = LineReader(session)
            for i in range(5):
                await session.write(f"line-{i}\n".encode())
            replies = [await reader.readline() for _ in range(5)]

            assert replies == [f"echo:line-{i}".encode() for i in range(5)]

            result = await session.close()
            # Closing a live session is a kill, and the result says so.
            assert result.killed_reason == "closed"
            _assert_died_by_kill(result)
            assert result.timed_out is False
            # The transcript the ledger gets is the conversation the caller
            # consumed through read() — not a separate capture the caller never
            # could have seen.
            assert "echo:line-4" in result.stdout
            assert result.truncated_output is False
            assert result.backend == "subprocess"
            assert result.isolation_level is IsolationLevel.PROCESS
        finally:
            await _close_regardless(session)


class TestReadSemantics:
    async def test_an_empty_read_within_the_budget_raises_timeout_error(
        self, tmp_path: Path
    ) -> None:
        """The empty read is the caller's clock, and it says so loudly."""
        session = await SubprocessSandbox().open(
            session_spec(tmp_path, "import time; time.sleep(60)")
        )
        try:
            with pytest.raises(TimeoutError):
                await session.read(timeout=0.2)
            await session.close()
        finally:
            await _close_regardless(session)

    async def test_eof_is_reported_as_an_empty_chunk(self, tmp_path: Path) -> None:
        """``b""`` is end-of-stream, a value the duplex caller consumes."""
        session = await SubprocessSandbox().open(
            session_spec(tmp_path, "print('bye')")
        )
        try:
            got = bytearray()
            while chunk := await session.read(timeout=10.0):
                got += chunk
            assert b"bye" in got

            await _wait_until_dead(session)
            assert session.alive is False

            result = await session.close()
            assert result.exit_code == 0
            assert result.killed_reason is None
            assert result.timed_out is False
            assert "bye" in result.stdout
        finally:
            await _close_regardless(session)

    async def test_the_pipes_are_gone_after_close(self, tmp_path: Path) -> None:
        """read/write on a closed session raise the typed error, not a hang."""
        session = await SubprocessSandbox().open(
            session_spec(tmp_path, "import time; time.sleep(60)")
        )
        try:
            await session.close()
            with pytest.raises(SandboxError):
                await session.read(timeout=1.0)
            with pytest.raises(SandboxError):
                await session.write(b"x")
        finally:
            await _close_regardless(session)

    async def test_writing_to_a_dead_child_raises_the_typed_error(
        self, tmp_path: Path
    ) -> None:
        """A dead child's stdin is gone: writing into the void must refuse."""
        session = await SubprocessSandbox().open(
            session_spec(tmp_path, "print('dying now')")
        )
        try:
            while await session.read(timeout=10.0):
                pass
            await _wait_until_dead(session)
            assert session.alive is False

            with pytest.raises(SandboxError):
                await session.write(b"too late\n")
            await session.close()
        finally:
            await _close_regardless(session)


# ---------------------------------------------------------------------------
# The kill label's honesty — "closed" must mean a kill happened
# ---------------------------------------------------------------------------


class TestCloseLabelsAKilledSession:
    """The label is decided from the exit *observation*, not its absence.

    The production recorder posture (``RecorderCore.record`` drains
    stdout to EOF and then calls ``close()`` —
    src/paa/recorder/core.py:400-420) decides the label from
    ``proc.returncode`` while the watcher's delivery of that code is still
    in flight: the exit arrives as a loop callback that can land *after*
    the EOF the drain already consumed, so an exit-0 child could be
    journalled ``killed_reason="closed"`` — a kill claim its own observe
    bundle contradicts with ``exit_code: 0``. The first test makes the
    delivery timing a fact the test owns instead of a scheduler race
    (the deterministic gate); the second keeps the un-instrumented posture
    as the documented invariant.
    """

    #: How long the deterministic gate holds the exit delivery open —
    #: comfortably past ``_EXIT_POLL_SECONDS`` (the poll that resolves the
    #: exit future once the code lands) and well under the bounded
    #: observation ``close()`` itself performs.
    _DELIVERED_EXIT_DELAY_SECONDS = 0.05

    async def test_a_deferred_exit_delivery_is_not_labeled_a_kill(
        self, tmp_path: Path
    ) -> None:
        session = await SubprocessSandbox().open(
            # The child outlives the shim installation by a wide margin,
            # then exits cleanly: printed bytes, exit 0.
            session_spec(tmp_path, "import time; time.sleep(0.5); print('x')")
        )
        try:
            transport = session._proc._transport
            real_exited = transport._process_exited
            loop = asyncio.get_running_loop()
            delivered: list[int] = []

            def _defer_exited(returncode: int) -> None:
                # The watcher has handed the exit to the transport's own
                # delivery point; hold the record of it for a delay this
                # test owns — the exact shape of the recorder posture when
                # the watcher's callback lands after the drain's EOF. Both
                # watcher kinds (threaded and pidfd) deliver through this
                # one method, so the shim owns the interleaving either way.
                delivered.append(returncode)
                loop.call_later(
                    self._DELIVERED_EXIT_DELAY_SECONDS, real_exited, returncode
                )

            transport._process_exited = _defer_exited

            # The recorder posture verbatim: drain stdout to EOF, close.
            while await session.read(timeout=10.0):
                pass
            result = await session.close()

            # The delivery was deferred by the test and the child still
            # exited 0 — the close may not claim a kill that never happened.
            assert delivered == [0]
            assert result.exit_code == 0
            assert result.killed_reason is None
            assert result.timed_out is False
        finally:
            await _close_regardless(session)

    async def test_the_uninstrumented_drain_to_eof_posture_is_not_a_kill(
        self, tmp_path: Path
    ) -> None:
        """The same posture with the host's own delivery timing.

        Pre-fix this is the environment-dependent half — a watcher that
        delivers through a thread loses it almost always; an in-loop
        pidfd watcher can win it — which is why the deferred-delivery
        test is the gate. Post-fix it is deterministic either way: the
        bounded observation inside ``close()`` owns the wait.
        """
        session = await SubprocessSandbox().open(
            session_spec(tmp_path, "print('bye bye')")
        )
        try:
            while await session.read(timeout=10.0):
                pass
            result = await session.close()
            assert result.exit_code == 0
            assert result.killed_reason is None
            assert result.timed_out is False
        finally:
            await _close_regardless(session)


# ---------------------------------------------------------------------------
# Tree kills — the containment the session exists to hold
# ---------------------------------------------------------------------------


class TestKillNineMidStream:
    @pytest.mark.slow
    async def test_kill_nine_reaps_the_tree_and_close_is_a_no_op(
        self, tmp_path: Path
    ) -> None:
        """``kill -9`` the child mid-conversation: the session reaps the tree.

        The SIGKILL comes from *outside* the sandbox — the one death the
        session did not cause and cannot have pre-reaped — so this is the
        honest test of the watcher: the root's group dies with it, the
        grandchild included, and the caller's later ``close()`` has nothing
        left to do. Gate G-H1's requirement in the concrete.
        """
        sandbox = SubprocessSandbox()
        session = await sandbox.open(session_spec(tmp_path, _TREE_ECHO_CHILD))
        try:
            reader = LineReader(session)

            announcement = await reader.readline()
            grandchild_pid = int(announcement.split()[1])
            await session.write(b"mid-stream\n")
            assert await reader.readline() == b"echo:mid-stream"

            # Non-vacuous guard: the tree is really up right now.
            os.kill(grandchild_pid, 0)
            os.killpg(session.pid, 0)

            os.kill(session.pid, signal.SIGKILL)
            await _wait_until_tree_gone(session.pid, grandchild_pid)
            assert session.alive is False

            result = await session.close()
            # -SIGKILL is the status our test's own kill delivered; the 255
            # alternative is asyncio's fabricated "reaped elsewhere" status —
            # see _assert_died_by_kill for the mechanism and why it is tolerated.
            assert result.exit_code == -signal.SIGKILL or result.exit_code == 255
            assert result.killed_reason is None
            assert result.timed_out is False

            # And close() is a no-op from here on: the same result object, no
            # second teardown, nothing left to kill.
            assert await session.close() is result
            with pytest.raises(SandboxError):
                await session.read(timeout=1.0)
            with pytest.raises(SandboxError):
                await session.write(b"x")
        finally:
            await _close_regardless(session)


class TestCloseCancels:
    @pytest.mark.slow
    async def test_close_returns_promptly_and_kills_the_tree(
        self, tmp_path: Path
    ) -> None:
        """close() while a grandchild is mid-sleep: prompt, total.

        The 5-second bound is the contract the coder loop's cancel seam
        depends on — a teardown that lingers past it would hold the caller
        hostage to a workload it already gave up on.
        """
        sandbox = SubprocessSandbox()
        session = await sandbox.open(session_spec(tmp_path, _TREE_SLEEP_CHILD))
        try:
            assert await LineReader(session).readline() == b"ready"

            started = time.monotonic()
            result = await session.close()
            elapsed = time.monotonic() - started

            assert elapsed < 5.0, (
                f"close took {elapsed:.1f}s — the tree was not killed promptly"
            )
            assert result.killed_reason == "closed"
            _assert_died_by_kill(result)
            assert result.timed_out is False
            assert session.alive is False
            await _wait_until_tree_gone(session.pid)
        finally:
            await _close_regardless(session)


class TestWallClockDeadline:
    @pytest.mark.slow
    async def test_an_idle_session_tree_times_out(self, tmp_path: Path) -> None:
        """``timeout_seconds`` on a session is a lifetime budget.

        An idle child and its idle grandchild, closed by nobody: the
        deadline is the only actor, so it must kill the *tree*, not just the
        root — a surviving grandchild would be an orphan the budget was
        promised to prevent.
        """
        sandbox = SubprocessSandbox()
        session = await sandbox.open(
            session_spec(tmp_path, _TREE_SLEEP_CHILD, timeout_seconds=1.5)
        )
        try:
            assert await LineReader(session).readline() == b"ready"

            await _wait_until_dead(session, timeout=15.0)
            assert session.alive is False

            result = await session.close()
            assert result.timed_out is True
            assert result.killed_reason == "timeout"
            _assert_died_by_kill(result)
            await _wait_until_tree_gone(session.pid)
        finally:
            await _close_regardless(session)


# ---------------------------------------------------------------------------
# The resource envelope — the "under rlimits" half of the acceptance
# ---------------------------------------------------------------------------


class TestMemoryCeiling:
    @pytest.mark.slow
    @pytest.mark.skipif(
        not _SAMPLER_AVAILABLE,
        reason="no RSS sampler tier works on this host, so the session's "
        "memory ceiling is honestly not enforced (see SamplerSource "
        "tiers) and a breach-kill test would hang waiting for it",
    )
    async def test_a_breaching_child_is_killed_by_the_envelope_not_the_clock(
        self, tmp_path: Path
    ) -> None:
        """The session's ``memory_mb`` is enforced while the pipes are open.

        The duplex acceptance is "echo child over duplex pipe under
        rlimits"; this is the second half making the "under" real: a child
        that runs away past the ceiling is killed by the session's
        watchdog with ``killed_reason="memory"`` — not by the wall clock
        (which is set far beyond what the breach needs), so the kill is
        attributable to the envelope and not to a budget racing it. The
        peak that justified the kill is reported, and the tree dies with
        the child. Without the watchdog actually running — an earlier
        revision of this machinery claimed
        ``memory_enforcement="watchdog"`` while the sampler never started —
        this test is the one that hangs: a session that merely recorded the
        ceiling would never notice the breach, and the child would sit in
        its 60-second sleep until the wall clock killed it instead.
        """
        sandbox = SubprocessSandbox()
        session = await sandbox.open(
            session_spec(tmp_path, _MEMORY_CHILD, memory_mb=32, timeout_seconds=30.0)
        )
        try:
            assert await LineReader(session).readline() == b"allocated"

            # The watchdog kills the tree on its own cadence; waiting for the
            # death before close() means the result attributes the kill to the
            # breach rather than to "closed".
            await _wait_until_dead(session, timeout=15.0)
            result = await session.close()

            assert result.killed_reason == "memory"
            assert result.timed_out is False
            _assert_died_by_kill(result)
            assert result.peak_rss_mb is not None and result.peak_rss_mb > 32
            await _wait_until_tree_gone(session.pid)
        finally:
            await _close_regardless(session)


# ---------------------------------------------------------------------------
# The env allowlist, on the session path
# ---------------------------------------------------------------------------


class TestEnvironmentIsolation:
    async def test_the_child_sees_only_the_allowlisted_env(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The session path builds the env the same way ``run()`` does.

        A duplex child inherits nothing either: a canary in the host's
        ``os.environ`` must not reach a child that now lives *longer* than
        the call that spawned it — the leak would be worse here, not
        better, because the child holds the pipe open while it reads the
        secret.
        """
        monkeypatch.setenv(CANARY_VAR, CANARY_VALUE)
        assert os.environ[CANARY_VAR] == CANARY_VALUE

        sandbox = SubprocessSandbox()
        session = await sandbox.open(
            session_spec(
                tmp_path,
                _ENV_CHILD,
                env={"PAA_SESSION_ALLOWED": "passed-deliberately"},
            )
        )
        try:
            reader = LineReader(session)

            assert await reader.readline() == b"<ABSENT>"
            assert await reader.readline() == b"passed-deliberately"
            keys = (await reader.readline()).decode().split("|")

            assert CANARY_VAR not in keys
            # The close is its own statement, not the payload of an assert:
            # a failing assertion used to skip the only teardown this tree
            # had, and an assert wrapping close() is exactly that shape.
            result = await session.close()
            assert CANARY_VALUE not in result.stdout
            # A whole-environment splat would be dozens of variables; the
            # bootstrap set is a handful.
            assert len(keys) < 20, (
                f"child environment is suspiciously large: {sorted(keys)}"
            )
        finally:
            await _close_regardless(session)


# ---------------------------------------------------------------------------
# One-shots inside the envelope
# ---------------------------------------------------------------------------


class TestRunWithin:
    async def test_a_one_shot_runs_inside_the_envelope_and_returns_a_result(
        self, tmp_path: Path
    ) -> None:
        """``run_within`` is a normal one-shot under the session's jail.

        The command's cwd is the session's workspace — the envelope's jail
        is the session's, and the child of the envelope cannot be somewhere
        the session never agreed to be — and the session itself stays
        duplex-usable afterwards, because the envelope is a fact of the
        session, not a single exchange.
        """
        sandbox = SubprocessSandbox()
        session = await sandbox.open(session_spec(tmp_path, _ECHO_CHILD))
        try:
            one_shot = SandboxSpec(
                command=(
                    sys.executable,
                    "-c",
                    "import os\nprint(os.getcwd())\nprint('one-shot-ok')",
                ),
                workspace_path=tmp_path,
                timeout_seconds=10.0,
                memory_mb=128,
            )
            result = await sandbox.run_within(session, one_shot)

            assert isinstance(result, SandboxResult)
            assert result.ok
            assert result.exit_code == 0
            assert "one-shot-ok" in result.stdout
            assert result.backend == "subprocess"
            assert result.isolation_level is IsolationLevel.PROCESS
            assert Path(result.stdout.splitlines()[0]).resolve() == tmp_path.resolve()

            await session.write(b"still-alive\n")
            assert await LineReader(session).readline() == b"echo:still-alive"
            await session.close()
        finally:
            await _close_regardless(session)

    async def test_a_workspace_outside_the_envelope_is_refused(
        self, tmp_path: Path
    ) -> None:
        """The envelope's jail is the session's workspace, full stop."""
        sandbox = SubprocessSandbox()
        session = await sandbox.open(session_spec(tmp_path, _ECHO_CHILD))
        try:
            outside = tmp_path.parent / "elsewhere-sessions"
            outside.mkdir()

            with pytest.raises(SandboxError) as exc_info:
                await sandbox.run_within(
                    session,
                    SandboxSpec(
                        command=(sys.executable, "-c", "print('x')"),
                        workspace_path=outside,
                        timeout_seconds=10.0,
                    ),
                )
            assert "escapes the workspace jail" in str(exc_info.value)
            await session.close()
        finally:
            await _close_regardless(session)

    async def test_a_closed_session_has_no_envelope(self, tmp_path: Path) -> None:
        """``run_within`` after ``close()`` refuses rather than resurrects."""
        sandbox = SubprocessSandbox()
        session = await sandbox.open(session_spec(tmp_path, _ECHO_CHILD))
        try:
            await session.close()

            with pytest.raises(SandboxError, match="envelope is gone"):
                await sandbox.run_within(
                    session,
                    SandboxSpec(
                        command=(sys.executable, "-c", "print('x')"),
                        workspace_path=tmp_path,
                        timeout_seconds=10.0,
                    ),
                )
        finally:
            await _close_regardless(session)

    async def test_a_foreign_session_is_refused(self, tmp_path: Path) -> None:
        """The envelope must be one this backend opened."""

        class _ForeignSession(SandboxSession):
            """A session from no backend at all.

            Only the identity matters: ``run_within`` must refuse an
            envelope it never established, and the cheapest honest way to
            prove that is an object that is definitely not this backend's.
            """

            @property
            def pid(self) -> int | None:
                return None

            @property
            def alive(self) -> bool:
                return False

            async def read(self, *, timeout: float | None = None) -> bytes:
                raise AssertionError("never reached")

            async def write(self, data: bytes) -> None:
                raise AssertionError("never reached")

            async def close(self) -> SandboxResult:
                raise AssertionError("never reached")

        with pytest.raises(SandboxError, match="session opened by the subprocess backend"):
            await SubprocessSandbox().run_within(
                _ForeignSession(),
                SandboxSpec(
                    command=(sys.executable, "-c", "print('x')"),
                    workspace_path=tmp_path,
                    timeout_seconds=10.0,
                ),
            )

    @pytest.mark.slow
    async def test_a_grandchild_holding_the_pipes_does_not_delay_or_escape_the_envelope(
        self, tmp_path: Path
    ) -> None:
        """A surviving grandchild delays neither the result nor the reap.

        ``run_within`` observes the one-shot root's death by polling its
        returncode — never by ``proc.wait()``, which completes on pipe EOF,
        not process exit, and would park on the write ends this fixture's
        grandchild inherited: an unbounded run would never return, and a
        bounded one would expire on the pipes and report a phantom timeout
        for a root that died inside its budget. The contract now: the root's
        own exit code is reported, the surviving write ends cost only the
        bounded drain and are reported via ``truncated_output``, and the
        holder cannot escape the envelope — the run's child stays registered
        with the session, whose teardown SIGKILLs every registered group, so
        the holder is dead by the time ``close()`` returns.
        """
        sandbox = SubprocessSandbox()
        session = await sandbox.open(session_spec(tmp_path, _ECHO_CHILD))
        try:
            pid_file = tmp_path / "grandchild.pid"
            one_shot = SandboxSpec(
                command=(sys.executable, "-c", _PIPE_HOLDING_ONESHOT, str(pid_file)),
                workspace_path=tmp_path,
                # Far above two interpreter startups — the root must die *inside*
                # its budget, so any ``timed_out`` below would be the real thing,
                # not the phantom this test exists to disprove.
                timeout_seconds=2.0,
                memory_mb=256,
            )

            started = time.monotonic()
            result = await sandbox.run_within(session, one_shot)
            elapsed = time.monotonic() - started

            # The root's own exit code, not a phantom timeout invented by pipes
            # it left behind.
            assert result.exit_code == 0
            assert result.timed_out is False
            assert result.killed_reason is None
            assert result.ok
            # What the run did lose is the *drain*: the holder keeps the write
            # ends open past the root's death, the readers hit their bound, and
            # the loss is reported as the flag — not as silent bytes.
            assert result.truncated_output is True
            # The run returns promptly after the root's death: two drain bounds
            # (one per stream) plus margin — never the holder's 120 s.
            assert elapsed < 13.0, (
                f"run_within stalled {elapsed:.1f}s past the root's own death"
            )

            # Containment is preserved. The holder was registered with the
            # session at spawn (the run records the whole group), so the
            # session's teardown SIGKILLs it even though the run itself no
            # longer kills survivors. (Death is asynchronous to the kill, so
            # the probe polls — bounded, because a survivor that never dies
            # must fail the test rather than hang it.)
            grandchild_pid = int(pid_file.read_text())
            await session.close()
            deadline = time.monotonic() + 5.0
            while not _pid_is_gone(grandchild_pid):
                if time.monotonic() > deadline:
                    pytest.fail(
                        f"grandchild {grandchild_pid} escaped the session's envelope"
                    )
                await asyncio.sleep(0.05)
        finally:
            await _close_regardless(session)


# ---------------------------------------------------------------------------
# Honest refusals
# ---------------------------------------------------------------------------


class TestHonestRefusals:
    """Backends that cannot deliver a duplex child must say so loudly.

    A session is a longer-lived containment commitment than a one-shot; a
    backend that silently degraded it would be worse than the quiet
    downgrade ``IsolationLevel`` exists to prevent, so the refusal — not a
    fake session, not a silent fall-back to one-shot — is the contract.
    """

    async def test_dryrun_refuses_to_open(self, tmp_path: Path) -> None:
        with pytest.raises(SandboxError, match="executes nothing"):
            await DryRunSandbox().open(session_spec(tmp_path, "print(1)"))

    async def test_wsl_refuses_to_open(self, tmp_path: Path) -> None:
        with pytest.raises(SandboxError, match="not implemented for the WSL backend"):
            await WslSandbox().open(session_spec(tmp_path, "print(1)"))

    async def test_docker_refuses_to_open(self, tmp_path: Path) -> None:
        with pytest.raises(SandboxError, match="not implemented for the Docker backend"):
            await DockerSandbox().open(session_spec(tmp_path, "print(1)"))

    async def test_refusing_backends_refuse_run_within(self, tmp_path: Path) -> None:
        """The base ``run_within`` refusal: no session, no envelope."""
        spec = session_spec(tmp_path, "print('x')")
        # The session argument is never touched — the refusal fires on the
        # backend's own inability, which is exactly what is being pinned.
        with pytest.raises(SandboxError, match="run_within is not implemented"):
            await DryRunSandbox().run_within(cast(SandboxSession, None), spec)

    def test_the_session_contract_is_abstract(self) -> None:
        """The contract cannot be satisfied by instantiating the ABC itself."""
        with pytest.raises(TypeError):
            SandboxSession()  # type: ignore[abstract]


# ---------------------------------------------------------------------------
# Spawn-failure guidance (issue #133)
# ---------------------------------------------------------------------------


class TestSpawnFailureGuidance:
    """A child that never started must explain itself (issue #133).

    A bare name that resolves on the *host* PATH but not the sandbox
    child's deliberately minimal PATH used to refuse with a one-liner whose
    ``reason``/``command`` details the CLI doors drop — the exact dead end
    the issue's reporter spent a debugging session on. The wording is now
    the house style (what happened, why, next action) at the one raise
    site every duplex consumer shares, and the sibling one-shot site inside
    an envelope says the same thing.
    """

    async def test_a_bare_name_off_the_child_path_is_explained(
        self, tmp_path: Path
    ) -> None:
        sandbox = SubprocessSandbox()
        spec = SandboxSpec(
            command=("definitely-not-a-binary-t133",),
            workspace_path=tmp_path,
            timeout_seconds=5.0,
        )

        with pytest.raises(SandboxError) as exc_info:
            await sandbox.open(spec)

        # The child PATH the guidance names is the one actually built for
        # this child — derived, never a second hardcoded copy that could
        # drift on the Windows branch of build_child_env.
        child_path = build_child_env(spec, workspace=tmp_path)["PATH"]
        message = exc_info.value.message
        assert "definitely-not-a-binary-t133" in message
        assert child_path in message
        assert "deliberately minimal" in message
        assert "absolute path" in message

    async def test_the_guidance_never_echoes_argv_past_the_command_name(
        self, tmp_path: Path
    ) -> None:
        """Secret safety: argv[0] only, never the rest of the argv.

        The argv past the command name may carry a secret meant only for
        the observed process — the observer's own documented rule for
        sandbox-start failures — and the CLI doors render this message
        verbatim, so it cannot be the place the argv leaks.
        """
        sandbox = SubprocessSandbox()
        spec = SandboxSpec(
            command=("definitely-not-a-binary-t133", "T133-SECRET-ARGUMENT"),
            workspace_path=tmp_path,
            timeout_seconds=5.0,
        )

        with pytest.raises(SandboxError) as exc_info:
            await sandbox.open(spec)

        assert "T133-SECRET-ARGUMENT" not in exc_info.value.message
        # The ledger-payload contract survives the microcopy fix: the full
        # command and the OS reason still ride the exception's details for
        # the callers that read them.
        assert exc_info.value.details["command"] == [
            "definitely-not-a-binary-t133",
            "T133-SECRET-ARGUMENT",
        ]
        assert exc_info.value.details["reason"]

    async def test_the_one_shot_site_shares_the_vocabulary(
        self, tmp_path: Path
    ) -> None:
        """``run_within``'s sibling raise site explains itself identically."""
        sandbox = SubprocessSandbox()
        session = await sandbox.open(session_spec(tmp_path, _ECHO_CHILD))
        try:
            with pytest.raises(SandboxError) as exc_info:
                await sandbox.run_within(
                    session,
                    SandboxSpec(
                        command=("definitely-not-a-binary-t133",),
                        workspace_path=tmp_path,
                        timeout_seconds=5.0,
                    ),
                )
            message = exc_info.value.message
            assert "definitely-not-a-binary-t133" in message
            assert "deliberately minimal" in message
            assert "absolute path" in message
        finally:
            await _close_regardless(session)

    async def test_a_non_bare_name_failure_is_not_told_the_path_story(
        self, tmp_path: Path
    ) -> None:
        """A non-executable absolute path is a different failure class.

        The PATH story would be a lie for it — a path is resolved against
        the filesystem, not searched for — so the wording must not claim
        it, while still carrying the OS reason in the message itself (the
        doors drop the details, and this half must not be a dead end
        either).
        """
        non_executable = tmp_path / "not-a-program-t133"
        non_executable.write_text("data", encoding="utf-8")

        with pytest.raises(SandboxError) as exc_info:
            await SubprocessSandbox().open(
                SandboxSpec(
                    command=(str(non_executable),),
                    workspace_path=tmp_path,
                    timeout_seconds=5.0,
                )
            )
        message = exc_info.value.message
        assert "deliberately minimal" not in message
        assert "absolute path" not in message
        assert exc_info.value.details["reason"] in message

    async def test_a_missing_absolute_path_is_not_told_the_path_story(
        self, tmp_path: Path
    ) -> None:
        """ENOENT on a *path* spelling: the guidance is for bare names only."""
        missing = tmp_path / "definitely-not-here-t133"

        with pytest.raises(SandboxError) as exc_info:
            await SubprocessSandbox().open(
                SandboxSpec(
                    command=(str(missing),),
                    workspace_path=tmp_path,
                    timeout_seconds=5.0,
                )
            )
        message = exc_info.value.message
        assert "deliberately minimal" not in message
        assert "absolute path" not in message
        assert exc_info.value.details["reason"] in message

    async def test_a_found_program_with_a_missing_interpreter_keeps_the_reason_inline(
        self, tmp_path: Path
    ) -> None:
        """A bare ENOENT is also what a *found* program reports.

        A script whose shebang interpreter does not exist dies with the same
        FileNotFoundError a never-found name does, so the guidance branch
        fires for it too — and the PATH story (hedged "may not resolve") is
        then not the cause. The OS reason must ride the printed message as
        well, so the operator who follows the advice and re-runs by absolute
        path can see the errno survive the retry: that is the trail that
        says the name was never the problem.
        """
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        script = bin_dir / "bad-shebang-t133"
        script.write_text("#!/nonexistent-interpreter-t133\n", encoding="utf-8")
        script.chmod(0o755)

        sandbox = SubprocessSandbox()
        spec = SandboxSpec(
            command=("bad-shebang-t133",),
            workspace_path=tmp_path,
            timeout_seconds=5.0,
            # The caller allowlist (base.py) lets the Python API point the
            # child PATH at the script's directory — the supported way to
            # make the name resolvable while the interpreter is not.
            env={"PATH": str(bin_dir)},
        )

        with pytest.raises(SandboxError) as exc_info:
            await sandbox.open(spec)

        message = exc_info.value.message
        # The PATH guidance stays (the common cause), and the reason the
        # doors drop from details arrives inline too.
        assert "bad-shebang-t133" in message
        assert str(bin_dir) in message
        assert "deliberately minimal" in message
        assert "absolute path" in message
        assert exc_info.value.details["reason"] in message


# ---------------------------------------------------------------------------
# The one-shot wrapper kept its old contract
# ---------------------------------------------------------------------------


class TestRunIsStillASessionWrapper:
    async def test_run_behaves_as_the_one_shot_it_always_was(
        self, tmp_path: Path
    ) -> None:
        """``run()`` is a thin wrapper over ``open()`` — and stays one-shot.

        The full byte-compatibility witness is the existing
        ``test_subprocess_backend.py`` suite (it runs against this same
        wrapper); what is pinned here is the property that motivated the
        wrapper: a stdin-*reading* child still sees EOF, because the wrapper
        seals the pipe the session opened — a session-fed child would
        otherwise block on a pipe nobody writes to, and a one-shot that
        changed its stdin contract would be anything but thin.
        """
        sandbox = SubprocessSandbox()
        result = await sandbox.run(
            session_spec(
                tmp_path,
                "import sys\n"
                "print('read', sys.stdin.read(16))\n"
                "print('done')\n",
            )
        )
        assert result.exit_code == 0
        assert result.stdout == "read \ndone\n"
        assert result.ok
        assert result.timed_out is False
        assert result.killed_reason is None

    async def test_run_with_no_wall_clock_waits_for_the_work(
        self, tmp_path: Path
    ) -> None:
        """``timeout_seconds=None`` means wait forever, not wait zero.

        The session's deadline is armed by the same field and must inherit
        the same semantics — an un-armed deadline is the whole difference
        between "no budget" and "zero budget".
        """
        sandbox = SubprocessSandbox()
        session = await sandbox.open(
            session_spec(tmp_path, _ECHO_CHILD, timeout_seconds=None)
        )
        try:
            await session.write(b"unbounded\n")
            assert await LineReader(session).readline() == b"echo:unbounded"
            result = await session.close()
            assert result.killed_reason == "closed"
            assert result.timed_out is False

            # And the one-shot path with no budget finishes its work rather than
            # dying at a default: a 0.5-second worker under no deadline must
            # complete.
            done = await sandbox.run(
                session_spec(
                    tmp_path, "import time; time.sleep(0.5)", timeout_seconds=None
                )
            )
            assert done.exit_code == 0
            assert done.ok
        finally:
            await _close_regardless(session)


# ---------------------------------------------------------------------------
# Windows-only behaviour follows the existing skip pattern (tests/sandbox/
# test_win32.py): nothing here is Windows-gated because every assertion runs
# on the POSIX session path this host exercises; the Windows branches in the
# backend (Job Object, taskkill) are pinned by test_win32.py instead.
# ---------------------------------------------------------------------------
