"""Containment tests for the host-process backend.

These assert *security properties*, not merely that the happy path works. Each
test here corresponds to a specific claim made in
:mod:`paa.sandbox.subprocess_backend`'s docstring — the point is that the
docstring cannot drift away from the behaviour without a test going red.
"""

from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from paa.config import SandboxSettings
from paa.core.errors import SandboxError
from paa.sandbox import subprocess_backend
from paa.sandbox.base import IsolationLevel, SandboxSpec, assert_inside_workspace
from paa.sandbox.subprocess_backend import SubprocessSandbox

#: Set in the *host* environment by the isolation test. The child must never
#: see this name.
CANARY_VAR = "PAA_TEST_HOST_SECRET"
CANARY_VALUE = "super-secret-api-key-do-not-leak"

#: A one-shot whose grandchild outlives it *holding both pipes*: the root
#: spawns the grandchild, announces it, and exits immediately — the sleeping
#: grandchild keeps the stdout/stderr write ends open. ``Process.wait()``
#: completes when every pipe disconnects, not when the root exits, so this is
#: exactly the shape that used to stall ``run_within`` until the holder died
#: (and hangs it forever when the holder never dies and no budget is armed).
_PIPE_HOLDER_ONESHOT = (
    "import subprocess, sys\n"
    "grandchild = subprocess.Popen(\n"
    "    [sys.executable, '-c', 'import time; time.sleep(1.5)'])\n"
    "print('grandchild', grandchild.pid, flush=True)\n"
)


def python_spec(workspace: Path, code: str, **overrides: object) -> SandboxSpec:
    """A spec that runs ``code`` with the current interpreter."""
    defaults: dict[str, object] = {
        "command": (sys.executable, "-c", code),
        "workspace_path": workspace,
        "timeout_seconds": 30.0,
        "memory_mb": 256,
    }
    defaults.update(overrides)
    return SandboxSpec(**defaults)  # type: ignore[arg-type]


class TestBasicExecution:
    async def test_runs_a_real_command_and_captures_stdout(self, tmp_path: Path) -> None:
        sandbox = SubprocessSandbox()
        result = await sandbox.run(python_spec(tmp_path, "print('hello from the sandbox')"))

        assert result.exit_code == 0
        assert "hello from the sandbox" in result.stdout
        assert result.ok
        assert not result.timed_out
        assert result.backend == "subprocess"
        assert result.isolation_level is IsolationLevel.PROCESS

    async def test_captures_stderr_and_nonzero_exit(self, tmp_path: Path) -> None:
        sandbox = SubprocessSandbox()
        result = await sandbox.run(
            python_spec(tmp_path, "import sys; sys.stderr.write('boom'); sys.exit(3)")
        )

        assert result.exit_code == 3
        assert "boom" in result.stderr
        assert not result.ok

    async def test_cwd_is_the_workspace(self, tmp_path: Path) -> None:
        sandbox = SubprocessSandbox()
        result = await sandbox.run(python_spec(tmp_path, "import os; print(os.getcwd())"))

        assert result.exit_code == 0
        # resolve() both sides: tmp_path on macOS/Windows may be a symlink or
        # an 8.3 short name, and comparing unresolved would fail spuriously.
        assert Path(result.stdout.strip()).resolve() == tmp_path.resolve()

    async def test_healthcheck_is_always_true(self) -> None:
        assert await SubprocessSandbox().healthcheck() is True


class TestEnvironmentIsolation:
    """The child must NOT inherit the host environment. RFC §13 / ADR-0006.

    This is a real security property: a developer machine's environment holds
    API keys and database credentials, and ``subprocess`` inherits ``os.environ``
    by default. Regressing this would silently hand every secret on the host to
    agent-authored code.
    """

    async def test_child_cannot_see_a_host_environment_variable(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(CANARY_VAR, CANARY_VALUE)
        # Sanity: the canary really is in the parent's environment, so a pass
        # below means isolation worked rather than that the setup no-oped.
        assert os.environ[CANARY_VAR] == CANARY_VALUE

        sandbox = SubprocessSandbox()
        result = await sandbox.run(
            python_spec(
                tmp_path,
                f"import os; print(os.environ.get({CANARY_VAR!r}, '<ABSENT>'))",
            )
        )

        assert result.exit_code == 0
        assert "<ABSENT>" in result.stdout
        assert CANARY_VALUE not in result.stdout
        assert CANARY_VALUE not in result.stderr

    async def test_child_environment_is_small_and_explicit(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(CANARY_VAR, CANARY_VALUE)
        sandbox = SubprocessSandbox()
        result = await sandbox.run(
            python_spec(
                tmp_path,
                "import os; print('|'.join(sorted(os.environ)))",
            )
        )

        keys = set(result.stdout.strip().split("|"))
        assert CANARY_VAR not in keys
        # A whole-environment splat would be dozens of variables; the
        # bootstrap set is a handful.
        assert len(keys) < 20, f"child environment is suspiciously large: {sorted(keys)}"

    async def test_allowlisted_variables_do_reach_the_child(self, tmp_path: Path) -> None:
        """The allowlist is a gate, not a wall — deliberate passing must work."""
        sandbox = SubprocessSandbox()
        result = await sandbox.run(
            python_spec(
                tmp_path,
                "import os; print(os.environ.get('PAA_ALLOWED', '<ABSENT>'))",
                env={"PAA_ALLOWED": "explicitly-passed"},
            )
        )

        assert "explicitly-passed" in result.stdout

    async def test_the_child_path_is_the_system_path_not_the_hosts(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The child's ``PATH`` is a fixed system path, not the host's.

        The host's ``PATH`` is the *shape of the developer's toolchain*: it
        says which package managers were used, which private checkouts are on
        the machine, and — worse — it can put a directory the user can write
        to ahead of the system ones. A workload that resolves ``python`` or
        ``git`` through it is resolving it through something the operator
        never agreed to expose.

        So the child gets a fixed system path instead. This is the property
        that makes the difference between "the sandbox ran my command" and
        "the sandbox ran *a* command I found on a writable directory".
        """
        if sys.platform == "win32":  # pragma: no cover - the POSIX contract
            pytest.skip("the fixed system PATH is the POSIX contract")

        monkeypatch.setenv("PATH", "/home/developer/bin:/opt/private/tools")
        sandbox = SubprocessSandbox()
        result = await sandbox.run(
            python_spec(tmp_path, "import os; print(os.environ.get('PATH', '<ABSENT>'))")
        )

        assert result.exit_code == 0
        assert result.stdout.strip() == "/usr/local/bin:/usr/bin:/bin"
        assert "/home/developer/bin" not in result.stdout
        assert "/opt/private/tools" not in result.stdout


class TestTimeout:
    @pytest.mark.slow
    async def test_timeout_actually_kills_the_process(self, tmp_path: Path) -> None:
        """A sleep far longer than the timeout must return promptly, killed."""
        sandbox = SubprocessSandbox()
        started = time.monotonic()
        result = await sandbox.run(
            python_spec(tmp_path, "import time; time.sleep(60)", timeout_seconds=2.0)
        )
        elapsed = time.monotonic() - started

        assert result.timed_out is True
        assert result.killed_reason == "timeout"
        assert not result.ok
        # The value of the timeout is that it returns *promptly*. A generous
        # bound still fails loudly if the kill path is broken and we actually
        # waited out the full 60s sleep.
        assert elapsed < 30.0, f"timeout took {elapsed:.1f}s — the kill path is not working"

    @pytest.mark.slow
    async def test_process_tree_is_killed_leaving_no_orphan(self, tmp_path: Path) -> None:
        """An orphaned grandchild keeps running and holds the workspace open.

        The parent spawns a grandchild that appends to a heartbeat file, then
        sleeps past the timeout. After the sandbox kills the tree, the file
        must stop growing — if it keeps growing, the grandchild survived.
        """
        heartbeat = tmp_path / "heartbeat.bin"
        grandchild = tmp_path / "grandchild.py"
        parent = tmp_path / "parent.py"

        grandchild.write_text(
            "import sys, time\n"
            "path = sys.argv[1]\n"
            "while True:\n"
            "    with open(path, 'ab') as fh:\n"
            "        fh.write(b'x')\n"
            "    time.sleep(0.05)\n",
            encoding="utf-8",
        )
        # The parent waits for the grandchild to prove it is alive before going
        # to sleep. Without this handshake the test is racy: two nested Python
        # interpreter startups on Windows can easily exceed the sandbox timeout
        # under parallel test load, and the run would then be killed before the
        # grandchild ever wrote a byte — making the assertion below vacuous
        # rather than failing honestly.
        parent.write_text(
            "import os, subprocess, sys, time\n"
            "script, beat = sys.argv[1], sys.argv[2]\n"
            "subprocess.Popen([sys.executable, script, beat])\n"
            "deadline = time.time() + 20\n"
            "while time.time() < deadline:\n"
            "    if os.path.exists(beat) and os.path.getsize(beat) > 0:\n"
            "        break\n"
            "    time.sleep(0.02)\n"
            "time.sleep(60)\n",
            encoding="utf-8",
        )

        sandbox = SubprocessSandbox()
        result = await sandbox.run(
            SandboxSpec(
                command=(sys.executable, str(parent), str(grandchild), str(heartbeat)),
                workspace_path=tmp_path,
                # Generous enough to cover two interpreter startups plus the
                # handshake, while still far below the parent's 60s sleep so the
                # timeout path is unambiguously what ends the run.
                timeout_seconds=25.0,
            )
        )
        assert result.timed_out is True

        # Let any in-flight write land, then sample twice. asyncio.sleep, not
        # time.sleep: blocking the event loop here would also stall the
        # sandbox's own watchdog task, so a surviving orphan could go unnoticed
        # precisely because the test froze the machinery meant to catch it.
        await asyncio.sleep(1.5)
        first = heartbeat.stat().st_size if heartbeat.exists() else 0
        await asyncio.sleep(1.5)
        second = heartbeat.stat().st_size if heartbeat.exists() else 0

        # Guard against a vacuous pass: the grandchild must actually have run.
        assert first > 0, "grandchild never started — the test proves nothing"
        assert second == first, (
            f"heartbeat grew from {first} to {second} bytes after the kill — "
            "an orphaned grandchild survived the process-tree kill"
        )


class TestOutputCapture:
    async def test_output_is_capped_and_flagged_as_truncated(self, tmp_path: Path) -> None:
        """A runaway printer must not exhaust host RAM through the pipe."""
        settings = SandboxSettings(max_capture_bytes=4096)
        sandbox = SubprocessSandbox(settings)

        result = await sandbox.run(
            python_spec(
                tmp_path,
                "import sys\n"
                "for _ in range(4000):\n"
                "    sys.stdout.write('A' * 100)\n"
                "sys.stdout.flush()\n",
                timeout_seconds=30.0,
            )
        )

        assert result.truncated_output is True
        assert len(result.stdout) <= 4096, (
            f"captured {len(result.stdout)} bytes despite a 4096-byte cap"
        )
        # Draining continues past the cap, so the child still finishes cleanly
        # rather than deadlocking on a full pipe.
        assert result.exit_code == 0
        assert not result.timed_out

    async def test_normal_output_is_not_flagged(self, tmp_path: Path) -> None:
        sandbox = SubprocessSandbox(SandboxSettings(max_capture_bytes=4096))
        result = await sandbox.run(python_spec(tmp_path, "print('short')"))

        assert result.truncated_output is False
        assert "short" in result.stdout


class TestWorkspaceJail:
    async def test_missing_workspace_is_refused(self, tmp_path: Path) -> None:
        sandbox = SubprocessSandbox()
        missing = tmp_path / "does-not-exist"

        with pytest.raises(SandboxError) as exc_info:
            await sandbox.run(python_spec(missing, "print(1)"))
        assert "workspace does not exist" in str(exc_info.value)

    async def test_workspace_that_is_a_file_is_refused(self, tmp_path: Path) -> None:
        not_a_dir = tmp_path / "file.txt"
        not_a_dir.write_bytes(b"data")

        with pytest.raises(SandboxError):
            await SubprocessSandbox().run(python_spec(not_a_dir, "print(1)"))

    def test_assert_inside_workspace_rejects_an_outside_path(self, tmp_path: Path) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        outside = tmp_path / "elsewhere"
        outside.mkdir()

        with pytest.raises(SandboxError) as exc_info:
            assert_inside_workspace(outside, workspace)
        assert "escapes the workspace jail" in str(exc_info.value)

    def test_assert_inside_workspace_rejects_dotdot_traversal(self, tmp_path: Path) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()

        with pytest.raises(SandboxError):
            assert_inside_workspace(workspace / ".." / ".." / "etc", workspace)

    def test_assert_inside_workspace_accepts_a_nested_path(self, tmp_path: Path) -> None:
        workspace = tmp_path / "ws"
        (workspace / "sub").mkdir(parents=True)

        resolved = assert_inside_workspace(workspace / "sub" / "file.txt", workspace)
        assert resolved.is_relative_to(workspace.resolve())


class TestSpecValidation:
    def test_empty_command_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="at least one element"):
            SandboxSpec(command=(), workspace_path=tmp_path)

    def test_whole_environment_splat_is_refused(self, tmp_path: Path) -> None:
        """The tripwire for ``env=dict(os.environ)``."""
        fake_host_env = {f"VAR_{i}": "x" for i in range(45)}
        fake_host_env["SystemRoot"] = r"C:\Windows"
        fake_host_env["USERPROFILE"] = r"C:\Users\dev"

        with pytest.raises(ValueError, match="copy of the host environment"):
            SandboxSpec(
                command=("echo", "hi"), workspace_path=tmp_path, env=fake_host_env
            )

    def test_negative_timeout_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="positive or None"):
            SandboxSpec(command=("echo",), workspace_path=tmp_path, timeout_seconds=-1.0)


class TestStartBudget:
    """This backend has no container to start, so the grace is not its money.

    ``container_start_grace_seconds`` is the *container* backend's start
    budget (ADR-0031). A ``fork``/``exec`` is milliseconds, there is no
    daemon to ask, and there is nothing between the caller's budget and the
    work. So the setting is **ignored** — neither spent nor folded into the
    work's timeout, which is the additive contract this change replaces.
    """

    async def test_the_wait_is_bounded_by_the_work_budget_alone(
        self, tmp_path: Path, record_wait_for: Any
    ) -> None:
        """The wait gets ``timeout_seconds`` and not the sum of both.

        This is a **forward-looking guard**, not a pin on a defect that was
        ever here: the additive budget — ``timeout_seconds +
        container_start_grace_seconds`` — only ever existed on the *container*
        backend, because only that backend has a container to start. This
        backend never applied the grace, so there was no bug to reproduce
        here.

        It is worth keeping anyway, because the two budgets were separated
        by an ADR and a *rule* that only one backend honours is a rule that
        quietly comes back: a future change that folds the grace into the
        work budget on this backend would be a work timeout that reports
        itself as a success, and this is the test that would say so.
        """
        recorder = record_wait_for(subprocess_backend)
        sandbox = SubprocessSandbox(
            SandboxSettings(container_start_grace_seconds=30.0)
        )

        result = await sandbox.run(
            python_spec(tmp_path, "import time; time.sleep(30)", timeout_seconds=0.5)
        )

        # The work's wait is bounded by the work's budget alone.
        assert recorder.timeouts[0] == 0.5
        # And the sum appears nowhere at all.
        assert 30.5 not in recorder.timeouts
        # Sanity: the budget really is the work's, and it really did bite.
        assert result.timed_out is True
        assert result.killed_reason == "timeout"

    async def test_the_preflight_says_the_grace_is_not_applied(
        self, tmp_path: Path
    ) -> None:
        """A setting only one backend honours must not be applied silently.

        The report says the budget is zero *and* says why, so an operator
        reading the doctor is not left to wonder why the number they set had
        no effect.
        """
        sandbox = SubprocessSandbox(
            SandboxSettings(container_start_grace_seconds=30.0)
        )
        spec = python_spec(tmp_path, "print(1)")
        preflight = sandbox.preflight(spec)
        assert preflight["container_start_grace_seconds"] == 0
        assert "no start phase" in preflight["container_start_budget"]

    async def test_the_describe_says_the_grace_is_not_applied(self) -> None:
        sandbox = SubprocessSandbox(
            SandboxSettings(container_start_grace_seconds=30.0)
        )
        described = sandbox.describe()
        assert described["container_start_grace_seconds"] == 0
        assert "no start phase" in described["container_start_budget"]
        # The network fact the doctor renders as its own row: this backend
        # cannot sever egress, so it is always False (allowed) — the same
        # vocabulary preflight() reports.
        assert described["network_severed"] is False


class TestRunWithinExitObservation:
    """``run_within`` must observe the child's death, not the pipes' EOF.

    The one-shot child is spawned with stdout/stderr pipes, and
    ``Process.wait()`` completes only when *every pipe to it* is
    disconnected (``BaseSubprocessTransport._try_finish`` →
    ``_call_connection_lost``) — so a grandchild that inherited the write
    ends keeps a dead child's wait pending forever. The one-shot ``run()``
    path polls the transport's returncode for exactly this reason
    (``SubprocessSandboxSession._watch_exit``); these tests pin the same
    discipline onto ``run_within``, whose ``timeout_seconds=None`` path
    previously had no bound on that hang at all.
    """

    @pytest.mark.slow
    async def test_exit_observation_resolves_at_process_exit_not_pipe_eof(
        self, tmp_path: Path
    ) -> None:
        """The poller returns while a grandchild still holds the write ends.

        The grandchild sleeps 1.5 s on inherited pipes; the child exits in
        well under a second. A cold ``await proc.wait()`` — the pre-fix
        ``run_within`` wait — is parked on pipe EOF until the grandchild
        dies, so a 0.8 s bound on it fails; the poller, like ``_watch_exit``
        for the session root, must see the returncode the child watcher set
        and return the same exit code without waiting for that death.
        """
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            _PIPE_HOLDER_ONESHOT,
            cwd=str(tmp_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            stdin=asyncio.subprocess.DEVNULL,
        )

        exit_code = await asyncio.wait_for(SubprocessSandbox._await_exit_by_poll(proc), timeout=0.8)

        assert exit_code == 0
        assert proc.returncode == 0
        # The grandchild is still asleep on the write ends at this point —
        # the drain below can only complete at its death, so this bound
        # proves the wait above was resolved by the exit, not by pipe EOF.
        announcement = await asyncio.wait_for(proc.stdout.read(), timeout=2.0)
        assert b"grandchild" in announcement

    @pytest.mark.slow
    async def test_run_within_without_a_budget_returns_at_the_childs_death(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``timeout_seconds=None`` + a pipe-holding grandchild must not hang.

        Pre-fix this run returned only when the grandchild died — with a
        daemonising workload (this backend's own recurring example: an MCP
        server spawning helpers) it would never return at all, because no
        bound exists anywhere on the wait before the drain. The exit must be
        observed at the child's death; the surviving write end costs only
        the *drain*, which ``_collect`` bounds separately.
        """
        sandbox = SubprocessSandbox()
        session = await sandbox.open(
            python_spec(tmp_path, "import time; time.sleep(30)", timeout_seconds=60.0)
        )

        real_collect = SubprocessSandbox._collect
        first_drain: list[float] = []

        async def stamped_collect(reader: Any) -> tuple[bytes, bool]:
            first_drain.append(time.monotonic())
            return await real_collect(reader)

        monkeypatch.setattr(SubprocessSandbox, "_collect", staticmethod(stamped_collect))

        started = time.monotonic()
        result = await sandbox.run_within(
            session,
            SandboxSpec(
                command=(sys.executable, "-c", _PIPE_HOLDER_ONESHOT),
                workspace_path=tmp_path,
                timeout_seconds=None,
                memory_mb=256,
            ),
        )

        assert result.exit_code == 0
        assert not result.timed_out
        assert "grandchild" in result.stdout
        # The drain — reached only once the exit wait is done — started well
        # before the 1.5 s holder dies. On the pre-fix code the first drain
        # could only start after ``proc.wait()`` resolved on the holder's
        # EOF, i.e. after its full sleep.
        assert first_drain, "the output drain never ran"
        assert first_drain[0] - started < 1.0, (
            "run_within reached the drain only after the pipe holder died — "
            "the exit is still observed via pipe EOF, not process exit"
        )
        await session.close()

    @pytest.mark.slow
    async def test_run_within_honours_a_timely_exit_despite_a_surviving_grandchild(
        self, tmp_path: Path
    ) -> None:
        """A root that exits inside its budget is a success, not a timeout.

        Pre-fix, the expired budget fired on pipes a grandchild held: the
        run was labelled ``timeout`` and the whole tree killed even though
        the root had finished its work in time. With the exit observed by
        poll, the root's death ends the wait and the result reports the
        child's own exit code; the lingering write end costs only the
        bounded drain, and the grandchild dies its own natural death.
        """
        sandbox = SubprocessSandbox()
        session = await sandbox.open(
            python_spec(tmp_path, "import time; time.sleep(30)", timeout_seconds=60.0)
        )

        result = await sandbox.run_within(
            session,
            SandboxSpec(
                command=(sys.executable, "-c", _PIPE_HOLDER_ONESHOT),
                workspace_path=tmp_path,
                timeout_seconds=1.0,
                memory_mb=256,
            ),
        )

        assert result.exit_code == 0
        assert result.timed_out is False
        assert result.killed_reason is None
        assert "grandchild" in result.stdout
        # The holder's death is the drain's EOF, not a kill: every captured
        # byte arrived, so nothing is flagged truncated.
        assert result.truncated_output is False
        await session.close()

    @pytest.mark.slow
    async def test_run_within_still_times_out_a_root_that_overshoots_the_budget(
        self, tmp_path: Path
    ) -> None:
        """The poll under ``wait_for`` must still fire the timeout path.

        The budget now binds the *exit observation* rather than the pipes:
        a root genuinely still running when the budget expires is killed,
        the result reports the timeout, and the run returns promptly — the
        historical one-shot contract, kept by the new observer.
        """
        sandbox = SubprocessSandbox()
        session = await sandbox.open(
            python_spec(tmp_path, "import time; time.sleep(30)", timeout_seconds=60.0)
        )

        started = time.monotonic()
        result = await sandbox.run_within(
            session,
            SandboxSpec(
                command=(sys.executable, "-c", "import time; time.sleep(60)"),
                workspace_path=tmp_path,
                timeout_seconds=1.0,
                memory_mb=256,
            ),
        )
        elapsed = time.monotonic() - started

        assert result.exit_code is not None
        assert result.exit_code < 0  # SIGKILLed, not a clean exit
        assert result.timed_out is True
        assert result.killed_reason == "timeout"
        # Prompt return is the whole point of a budget: the 60 s sleeper
        # must not appear in the elapsed time.
        assert elapsed < 3.0, f"timeout took {elapsed:.1f}s — the kill path is broken"
        await session.close()
