"""The ``paa`` CLI, driven through Typer's CliRunner.

These are synchronous tests: each command runs its own ``asyncio.run`` internally
and builds a real Runtime against an isolated PAA_HOME with the echo provider, so
they exercise the actual wiring end-to-end without a model server.
"""

from __future__ import annotations

import importlib.util
import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from paa.cli.main import app

runner = CliRunner()

#: The sandbox command the offline echo plan's step runs: a minimal,
#: well-formed new-file patch (``/dev/null`` source, one hunk, one
#: insertion). The honest validation engine refuses an artifact that
#: enables no check — a gate that checked nothing has not passed anything —
#: so the offline lifecycle test needs its one step to produce something
#: real to validate, exactly as a diff-producing step would.
_OFFLINE_PATCH_COMMAND = (
    "import sys; sys.stdout.write('--- /dev/null\\n"
    "+++ b/summary.txt\\n"
    "@@ -0,0 +1 @@\\n"
    "+notes: three items\\n"
    "')"
)


def _patch_offline_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the offline echo plan's one step a patch-producing command.

    The echo provider honours a schema offline by returning its *minimal
    instance* — valid, not meaningful — so its plan carries a step with no
    command and the WorkerCell runs the ``python3 -c pass`` default: an
    artifact with nothing to check. The honest validation engine refuses
    exactly that (a gate that checked nothing has not passed anything),
    so the offline lifecycle needs its step to emit a real, minimal,
    new-file patch — the same shape a diff-producing step would carry,
    over the same plumbing (sandbox, journal, ledger) the test exists to
    prove. Every other echo reply (critic verdict, and so on) is left on
    the provider's own defaults.

    The patch engages only on the planner path, so the lifecycle tests
    submit at ``--modality standard``: the SIMPLE bypass synthesises its
    step without a command (0 tokens, by design), and the honest engine
    refuses that step's empty artifact — the refusal is the rule, not a
    bug to monkeypatch around.
    """
    from paa.models.echo_provider import EchoProvider

    plan = {
        "execution_steps": [
            {
                "index": 0,
                "action": "write the summary file",
                "agent": "worker",
                "mutates": True,
                "command": ["python3", "-c", _OFFLINE_PATCH_COMMAND],
            }
        ],
        "step_requirements": {},
    }
    original_render = EchoProvider._render

    def _plan_then_echo(self: EchoProvider, request: object) -> str:
        schema = getattr(request, "json_schema", None)
        if isinstance(schema, dict) and "execution_steps" in schema.get("properties", {}):
            return json.dumps(plan, sort_keys=True, separators=(",", ":"))
        return original_render(self, request)  # type: ignore[arg-type]

    monkeypatch.setattr(EchoProvider, "_render", _plan_then_echo)

#: The serve-bind-host tests drive ``paa serve``, which needs the API stack
#: (fastapi + uvicorn) — the ``paa[api]`` extra. A minimal install has neither,
#: and the point of the gate is that the extra's absence is a *skip*, not a
#: failure: the serve path imports both distributions (uvicorn directly, and
#: fastapi via ``paa.api.app``), so either one missing alone is the ImportError
#: this gate exists to turn into a skip.
HAS_API_EXTRA = (
    importlib.util.find_spec("uvicorn") is not None
    and importlib.util.find_spec("fastapi") is not None
)


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every CLI test gets a throwaway home + offline echo provider."""
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "echo")
    monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
    monkeypatch.setenv("PAA_POLICY__MODE", "AUTO")
    monkeypatch.setenv("PAA_SANDBOX__BACKEND", "subprocess")
    from paa.config import reset_settings_cache

    reset_settings_cache()


class TestSimpleCommands:
    def test_version(self) -> None:
        result = runner.invoke(app, ["version"])
        assert result.exit_code == 0
        assert "paa" in result.stdout

    def test_help_lists_core_commands(self) -> None:
        result = runner.invoke(app, ["--help"])
        assert result.exit_code == 0
        for cmd in ("submit", "status", "ledger", "runs", "recover", "gate", "doctor", "serve"):
            assert cmd in result.stdout

    def test_mode_valid(self) -> None:
        result = runner.invoke(app, ["mode", "lockdown"])
        assert result.exit_code == 0
        assert "PAA_POLICY__MODE=LOCKDOWN" in result.stdout

    def test_mode_invalid(self) -> None:
        result = runner.invoke(app, ["mode", "nonsense"])
        assert result.exit_code == 1


@pytest.mark.slow
class TestTaskLifecycle:
    def test_doctor_reports_backends(self) -> None:
        result = runner.invoke(app, ["doctor"])
        assert result.exit_code == 0
        # The relational row renders ``type(rt.db).__name__`` — "Database"
        # for the SQLite backend. Asserting on the row's own rendered fact
        # (not on lowercase "sqlite", which only ever appeared here through
        # unconfigured structlog boot lines that land on stdout because the
        # CLI's logging callback skips under the test runner) keeps this a
        # pin on the doctor's report rather than on boot-log plumbing.
        assert "Database" in result.stdout
        assert "sandbox" in result.stdout

    def test_doctor_reports_the_container_facts(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The container facts decide the containment, so the doctor must show them.

        A backend asking for ``runsc`` that the daemon does not have still
        reports NAMESPACE isolation, and the isolation level alone cannot say
        why. The rows exist so the operator can tell "runsc, and the daemon
        has it" from "runsc was asked for and is not there".

        The daemon is faked rather than reached for: a test that shells out to
        whatever Docker the host happens to have is a test whose result
        depends on the machine, and a wedged daemon turns it into a 20-second
        test.

        The fake is installed on ``DockerSandbox._exec`` — the backend's
        single seam for every ``docker`` call — rather than on
        ``asyncio.create_subprocess_exec``. The latter is the *global*
        asyncio module, so faking it there fakes it for every other
        coroutine in the process, including the ones the runtime under test
        spawns.
        """
        from paa.sandbox import docker_backend

        monkeypatch.setenv("PAA_SANDBOX__BACKEND", "docker")
        monkeypatch.setenv("PAA_SANDBOX__CONTAINER_RUNTIME", "runsc")
        from paa.config import reset_settings_cache

        reset_settings_cache()

        class _FakeProc:
            def __init__(self, stdout: bytes = b"", returncode: int = 0) -> None:
                self._stdout = stdout
                self.returncode = returncode

            async def communicate(self) -> tuple[bytes, bytes]:
                return self._stdout, b""

            async def wait(self) -> int:
                return self.returncode

        async def fake_exec(*args: object, **_kwargs: object) -> _FakeProc:
            if "info" in args:
                # The daemon has runsc registered.
                return _FakeProc(b'{"runc":{"path":"runc"},"runsc":{"path":"/usr/bin/runsc"}}')
            if "inspect" in args:
                return _FakeProc(b"[]", returncode=0)
            return _FakeProc(b"29.9.0")

        monkeypatch.setattr(docker_backend.DockerSandbox, "_exec", fake_exec)
        monkeypatch.setattr(docker_backend.shutil, "which", lambda _n: "/usr/bin/docker")

        result = runner.invoke(app, ["doctor"])
        assert result.exit_code == 0
        assert "docker daemon" in result.stdout
        assert "oci runtime" in result.stdout
        assert "sandbox image" in result.stdout
        # The values, not just the labels: runsc is registered, so the
        # isolation level must be VM — the row above the facts must not
        # contradict the row below it.
        assert "runsc (registered)" in result.stdout
        assert "docker (VM)" in result.stdout
        assert "paa/base_worker:v4.1" in result.stdout

    def test_doctor_names_the_backend_it_is_actually_using(self) -> None:
        """The doctor must not say "dry-run" when a sandbox is configured.

        A backend that reports nothing beyond its identity would render as
        "none (dry-run)" — which is not merely unhelpful, it is *false*: the
        subprocess backend really does run the workload, on the host, at
        PROCESS isolation. An operator reading that row has to be able to
        tell what containment a run will get.
        """
        result = runner.invoke(app, ["doctor"])
        assert result.exit_code == 0
        assert "subprocess (PROCESS)" in result.stdout
        assert "dry-run" not in result.stdout

    def test_submit_runs_to_committed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _patch_offline_plan(monkeypatch)
        result = runner.invoke(
            app,
            ["submit", "write a greeting", "--agent", "worker", "--modality", "standard"],
        )
        assert result.exit_code == 0
        assert "correlation:" in result.stdout
        assert "COMMITTED" in result.stdout

    def test_submit_then_status_and_ledger(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _patch_offline_plan(monkeypatch)
        submit = runner.invoke(
            app,
            ["submit", "do a thing", "--agent", "worker", "--modality", "standard"],
        )
        assert submit.exit_code == 0
        cid = _extract_cid(submit.stdout)

        status = runner.invoke(app, ["status", cid])
        assert status.exit_code == 0
        assert "phase" in status.stdout

        ledger = runner.invoke(app, ["ledger", cid])
        assert ledger.exit_code == 0
        assert "TASK_REQUESTED" in ledger.stdout
        assert "MUTATION_COMMITTED" in ledger.stdout
        assert "ok" in ledger.stdout  # chain integrity

    def test_recover_on_clean_home(self) -> None:
        result = runner.invoke(app, ["recover"])
        assert result.exit_code == 0
        assert "scanned" in result.stdout


def _patch_silent_step_plan(
    monkeypatch: pytest.MonkeyPatch, command: list[str]
) -> None:
    """Give the offline echo plan's one step a stdout-less mutating command.

    The mirror of ``_patch_offline_plan``: instead of a step that prints a
    patch, the step writes its artifact to the workspace and prints nothing
    — issue #205's repro shape. The honest validation engine refuses the
    resulting empty artifact on every attempt (that rule is deliberate and
    out of scope), so the task ends FAILED with the file on disk, and the
    CLI tests here pin that the *reason* is surfaced rather than the phase
    alone.
    """
    from paa.models.echo_provider import EchoProvider

    plan = {
        "execution_steps": [
            {
                "index": 0,
                "action": "create the marker file",
                "agent": "worker",
                "mutates": True,
                "command": command,
            }
        ],
        "step_requirements": {},
    }
    original_render = EchoProvider._render

    def _plan_then_echo(self: EchoProvider, request: object) -> str:
        schema = getattr(request, "json_schema", None)
        if isinstance(schema, dict) and "execution_steps" in schema.get("properties", {}):
            return json.dumps(plan, sort_keys=True, separators=(",", ":"))
        return original_render(self, request)  # type: ignore[arg-type]

    monkeypatch.setattr(EchoProvider, "_render", _plan_then_echo)


_SILENT_STEP_COMMAND = [
    "python3",
    "-c",
    "open('api-marker.txt', 'w').write('api works')",
]


class TestFailureReasonSurfacing:
    """Issue #205's CLI half: a FAILED task must say why.

    ``paa run`` printed ``phase: FAILED`` and nothing else; ``paa status``
    had no validation row; ``paa ledger show`` walked the event chain
    without naming a rejection reason — a user who cannot tell what to fix
    re-runs work that already succeeded.
    """

    def _failed_task(self, monkeypatch: pytest.MonkeyPatch) -> str:
        _patch_silent_step_plan(monkeypatch, _SILENT_STEP_COMMAND)
        submit = runner.invoke(
            app,
            ["submit", "create the marker", "--agent", "worker", "--modality", "standard"],
        )
        assert submit.exit_code == 0
        return _extract_cid(submit.stdout)

    def test_run_prints_the_rejection_reason(self, monkeypatch: pytest.MonkeyPatch) -> None:
        cid = self._failed_task(monkeypatch)

        result = runner.invoke(app, ["run", cid])

        assert result.exit_code == 0, result.output
        assert "phase: FAILED" in result.stdout
        assert "reason:" in result.stdout
        assert "no checks ran" in result.stdout
        assert "artifact contains no patch" in result.stdout

    def test_status_shows_the_validation_row(self, monkeypatch: pytest.MonkeyPatch) -> None:
        cid = self._failed_task(monkeypatch)
        run = runner.invoke(app, ["run", cid])
        assert run.exit_code == 0

        result = runner.invoke(app, ["status", cid])

        assert result.exit_code == 0, result.output
        assert "validation" in result.stdout
        assert "FAIL_REJECT_RETRY" in result.stdout
        assert "no checks ran" in result.stdout

    def test_ledger_show_names_the_rejection_reason(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        cid = self._failed_task(monkeypatch)
        run = runner.invoke(app, ["run", cid])
        assert run.exit_code == 0

        result = runner.invoke(app, ["ledger", cid])

        assert result.exit_code == 0, result.output
        assert "rejection:" in result.stdout
        assert "no checks ran" in result.stdout


class TestCorrelationIdSpelling:
    """A UUID has two spellings, and every command must accept both.

    The ledger stores the hyphenated form. A command that handed its raw
    argument to one lookup and the canonical one to another therefore found
    the task's head and then failed to replay it — the same id, two
    different answers, and an unhandled replay error rather than a message.
    """

    def test_status_accepts_the_hex_spelling(self) -> None:
        submit = runner.invoke(app, ["submit", "do a thing", "--agent", "worker"])
        hexed = uuid.UUID(_extract_cid(submit.stdout)).hex

        result = runner.invoke(app, ["status", hexed])

        assert result.exit_code == 0, result.output
        assert "phase" in result.stdout

    def test_run_accepts_the_hex_spelling(self) -> None:
        submit = runner.invoke(app, ["submit", "do a thing", "--agent", "worker"])
        hexed = uuid.UUID(_extract_cid(submit.stdout)).hex

        result = runner.invoke(app, ["run", hexed])

        assert result.exit_code == 0, result.output
        assert "phase" in result.stdout

    def test_ledger_accepts_the_hex_spelling(self) -> None:
        """The third id-taking command, and the one that read the id twice."""
        submit = runner.invoke(app, ["submit", "do a thing", "--agent", "worker"])
        hexed = uuid.UUID(_extract_cid(submit.stdout)).hex

        result = runner.invoke(app, ["ledger", hexed])

        assert result.exit_code == 0, result.output
        assert "TASK_REQUESTED" in result.stdout
        assert "chain integrity" in result.stdout

    def test_gate_accepts_the_hex_spelling(self) -> None:
        """The fourth id-taking command.

        A task that is not parked on a gate says so — which is the answer
        that proves the id was *found* rather than merely well-formed.
        """
        submit = runner.invoke(app, ["submit", "do a thing", "--agent", "worker"])
        hexed = uuid.UUID(_extract_cid(submit.stdout)).hex

        result = runner.invoke(app, ["gate", hexed])

        assert result.exit_code == 1, result.output
        assert "not awaiting human attestation" in result.stdout
        assert "no such task" not in result.stdout

    def test_run_reports_an_unusable_id_cleanly(self) -> None:
        """A value that is not a UUID is a message, not a traceback."""
        result = runner.invoke(app, ["run", "not-a-uuid"])

        assert result.exit_code == 1
        assert "invalid correlation id" in result.stdout

    def test_run_reports_an_unknown_task_cleanly(self) -> None:
        """A well-formed id for a task that does not exist is a message too.

        The replay's own refusal — "cannot replay an empty history without
        an initial projection" — is an invariant, not something an operator
        can act on. ``paa status`` already answers this case with "no such
        task"; ``paa run`` used to raise.
        """
        result = runner.invoke(app, ["run", "11111111-1111-1111-1111-111111111111"])

        assert result.exit_code == 1
        assert "no such task" in result.stdout

    @pytest.mark.parametrize("command", ["status", "run", "ledger", "gate"])
    def test_every_command_answers_an_unusable_id_the_same_way(
        self, command: str
    ) -> None:
        """One rule for every command that takes a task id.

        The commands differ in what they do with a task; they must not
        differ in what they say about an argument that is not one.
        """
        result = runner.invoke(app, [command, "not-a-uuid"])

        assert result.exit_code == 1
        assert "invalid correlation id" in result.stdout
        assert result.exception is not None
        assert isinstance(result.exception, SystemExit)

    @pytest.mark.parametrize("command", ["status", "run", "ledger", "gate"])
    def test_every_command_answers_an_unknown_id_the_same_way(
        self, command: str
    ) -> None:
        """A well-formed id for a task that does not exist.

        ``paa gate`` used to answer this case with an unhandled
        ``ValueError`` from the replay — the same traceback ``paa run``
        used to raise — because it went straight to the projection without
        asking whether the lineage was there.
        """
        result = runner.invoke(app, [command, "11111111-1111-1111-1111-111111111111"])

        assert result.exit_code == 1
        assert "no such task" in result.stdout
        assert result.exception is not None
        assert isinstance(result.exception, SystemExit)


@pytest.mark.requires_api
@pytest.mark.skipif(
    not HAS_API_EXTRA,
    reason="fastapi/uvicorn is not installed (needs the api extra)",
)
class TestServeBindHost:
    """``paa serve`` may not open a public listener by accident.

    The RFC's "no public edge ingestion" rule is a property of the *bind*,
    not of the field the bind was spelled in: ``Settings.api_host`` is
    validated to be loopback, and ``--host`` reached the same socket
    without ever passing that validator. A flag is the easier path to
    reach, so the unguarded path was the one an operator was most likely
    to take by accident.
    """

    @staticmethod
    def _no_server(monkeypatch: pytest.MonkeyPatch) -> list[str]:
        """Stop the command from actually serving; report what it tried."""
        import uvicorn

        from paa.daemon import Daemon

        served: list[str] = []

        # The stub replaces a bound method, so ``self`` is the instance the
        # real method would have received. Annotating it as ``object`` would
        # hide ``self.config`` from the type checker, and a stub that cannot
        # read the host it was about to serve is a stub that proves nothing.
        async def fake_serve(self: uvicorn.Server) -> None:
            served.append(str(self.config.host))

        async def fake_start(self: Daemon) -> None:
            return None

        async def fake_stop(self: Daemon) -> None:
            return None

        monkeypatch.setattr(uvicorn.Server, "serve", fake_serve)
        monkeypatch.setattr(Daemon, "start", fake_start)
        monkeypatch.setattr(Daemon, "stop", fake_stop)
        return served

    def test_a_public_host_is_refused(self, monkeypatch: pytest.MonkeyPatch) -> None:
        served = self._no_server(monkeypatch)

        result = runner.invoke(app, ["serve", "--host", "0.0.0.0"])

        assert result.exit_code == 1, result.output
        assert "refusing to bind" in result.stdout
        assert "0.0.0.0" in result.stdout
        # The refusal names the way out, or it is just an obstacle.
        assert "PAA_ALLOW_NON_LOOPBACK=1" in result.stdout
        assert served == []
        # A clean refusal, not an exception the operator has to read a
        # traceback for.
        assert result.exception is not None
        assert isinstance(result.exception, SystemExit)

    def test_a_public_host_is_refused_before_anything_is_built(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A refused bind must not have opened the database first.

        The check belongs *before* the runtime is built: a refusal that
        arrives after the ledger is open and the daemon is running leaves
        the operator with a half-started server to clean up.
        """
        self._no_server(monkeypatch)
        built: list[str] = []

        async def fake_build(**_kwargs: object) -> object:
            built.append("built")
            raise AssertionError("the runtime must not be built for a refused bind")

        monkeypatch.setattr("paa.cli.main._build_runtime", fake_build)

        result = runner.invoke(app, ["serve", "--host", "0.0.0.0"])

        assert result.exit_code == 1, result.output
        assert built == []
        assert result.exception is not None
        assert isinstance(result.exception, SystemExit)

    def test_the_escape_hatch_permits_it(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A deliberate non-loopback bind stays possible.

        A containerised runtime *has* to bind something other than
        loopback — Docker rewrites the destination to the container's
        address — so the escape hatch is a real feature, and the flag has
        to be able to reach it.
        """
        served = self._no_server(monkeypatch)
        monkeypatch.setenv("PAA_ALLOW_NON_LOOPBACK", "1")
        # P2-5: the non-loopback posture now also requires the explicit
        # API token — an edge reachable off-host must authenticate against
        # a token the operator set, not a generated file token they never
        # read (the plan's D2 rule, enforced by the settings validator).
        monkeypatch.setenv("PAA_API_TOKEN", "the-explicit-token")
        from paa.config import reset_settings_cache

        reset_settings_cache()

        result = runner.invoke(app, ["serve", "--host", "0.0.0.0"])

        assert result.exit_code == 0, result.output
        assert served == ["0.0.0.0"]
        assert "http://0.0.0.0" in result.stdout

    def test_a_loopback_host_is_served(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The flag still works for the address it is for."""
        served = self._no_server(monkeypatch)

        result = runner.invoke(app, ["serve", "--host", "127.0.0.1"])

        assert result.exit_code == 0, result.output
        assert served == ["127.0.0.1"]

    def test_a_public_host_in_the_setting_is_refused_cleanly(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The setting's own refusal, without the traceback.

        The validator already refuses a non-loopback ``PAA_API_HOST``; it
        does so by raising, and a configuration error the operator caused
        is not a crash.
        """
        self._no_server(monkeypatch)
        monkeypatch.setenv("PAA_API_HOST", "0.0.0.0")
        from paa.config import reset_settings_cache

        reset_settings_cache()

        result = runner.invoke(app, ["serve"])

        assert result.exit_code == 1, result.output
        assert "invalid configuration" in result.stdout
        assert "not loopback" in result.stdout
        assert result.exception is not None
        assert isinstance(result.exception, SystemExit)


class TestErrorHandling:
    def test_status_invalid_uuid(self) -> None:
        result = runner.invoke(app, ["status", "not-a-uuid"])
        assert result.exit_code == 1

    @pytest.mark.slow
    def test_status_unknown_task(self) -> None:
        import uuid

        result = runner.invoke(app, ["status", str(uuid.uuid4())])
        assert result.exit_code == 1
        assert "no such task" in result.stdout

    def test_agent_handles_model_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A timed-out or unavailable model must not dump a traceback.

        The agent still records every attempt in its transcript; this only
        cleans up the CLI output the operator sees. The run against a real
        provider is exercised separately.
        """
        from paa.models.base import ModelUnavailableError
        from paa.models.router import EscalatingModelRouter

        async def boom(*_args: object, **_kwargs: object) -> None:  # pragma: no cover
            raise ModelUnavailableError(
                "request to the model endpoint timed out", provider="echo"
            )

        monkeypatch.setattr(EscalatingModelRouter, "complete_structured", boom)

        result = runner.invoke(app, ["agent", "tell me something"])
        assert result.exit_code == 1
        # The rendered clean-error line and the provider detail bullet — not a
        # bare substring that tmp-path log noise could satisfy.
        assert "error: request to the model endpoint timed out" in result.stdout
        assert "provider: echo" in result.stdout

    def test_agent_catches_generic_paa_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A raised PaaError must be reported cleanly, not dumped."""
        from paa.coder.agent import CoderAgent
        from paa.core.errors import PaaError

        def boom(self: object, _prompt: str) -> None:  # pragma: no cover
            raise PaaError("boom: something went wrong")

        monkeypatch.setattr(CoderAgent, "ask", boom)

        result = runner.invoke(app, ["agent", "hello"])
        assert result.exit_code == 1
        assert "error" in result.stdout.lower()

    def test_agent_renders_a_blocked_escalation_readably(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The escalation failure has to read as a diagnosis, not a dict dump.

        The router now carries the whole diagnosis on the error — which rule
        blocked the escalation, whether a frontier provider exists at all, and
        what the provider said when it failed. Rendering it as one flat
        ``key='value'`` line buries all three.
        """
        from paa.models.base import ModelUnavailableError
        from paa.models.router import EscalatingModelRouter

        monkeypatch.setenv("COLUMNS", "200")

        async def boom(*_args: object, **_kwargs: object) -> None:  # pragma: no cover
            raise ModelUnavailableError(
                "local provider failed and escalation is not permitted",
                provider="openrouter",
                escalation_block_reason="modality_below_escalation_floor:COMPLEX",
                escalation_block_reasons=["modality_below_escalation_floor:COMPLEX"],
                underlying_error="ModelUnavailableError",
                underlying_message="model endpoint returned HTTP 429",
                underlying_status_code=429,
                # The shape the router actually raises: the underlying error
                # names the provider it was calling, which is the same
                # provider the router was calling.
                underlying_provider="openrouter",
                underlying_url="https://api.openrouter.ai/api/v1/chat/completions",
                underlying_body_excerpt="rate limited, retry in 20s",
                frontier_configured=False,
                escalation_unavailable_reason="no_frontier_configured",
                modality="STANDARD",
                permission_mode="ASK",
                policy_reason="modality_below_escalation_floor:COMPLEX",
                escalation_allowed=False,
            )

        monkeypatch.setattr(EscalatingModelRouter, "complete_structured", boom)

        result = runner.invoke(app, ["agent", "hello"])

        assert result.exit_code == 1
        assert "escalation blocked: modality_below_escalation_floor:COMPLEX" in result.stdout
        assert "escalation unavailable: no_frontier_configured" in result.stdout
        assert "provider failure: model endpoint returned HTTP 429" in result.stdout
        assert "modality STANDARD (floor COMPLEX)" in result.stdout
        assert "permission mode ASK" in result.stdout
        # The noise keys are implied by the block; repeating them is noise.
        assert "policy_reason" not in result.stdout
        # The provider is named once. The underlying error names it too, and
        # that is the same fact — the local provider the router was calling —
        # so it must not show up a second time as "provider provider: ...".
        assert "provider provider:" not in result.stdout
        assert "provider: openrouter" in result.stdout
        # The details that are *not* a repetition of the provider still
        # belong on the screen: they carry what the endpoint said.
        assert "provider url: https://api.openrouter.ai/api/v1/chat/completions" in result.stdout
        assert "provider body_excerpt: rate limited, retry in 20s" in result.stdout


class TestAgentModality:
    def test_the_modality_flag_reaches_the_router(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The flag is only worth having if it changes what the router is told.

        ``CoderAgent.build`` forwards the modality to the router adapter, and
        the router compares it against the escalation floor. A CLI that
        accepted the flag and dropped it would look like it worked.
        """
        from paa.core.types import ComplexityModality
        from paa.models.router import EscalatingModelRouter

        seen: list[object] = []

        async def capture(
            self: object, *args: object, **kwargs: object
        ) -> dict[str, object]:
            seen.append(kwargs.get("modality"))
            return {"text": "ok", "tool_calls": []}

        monkeypatch.setattr(EscalatingModelRouter, "complete_structured", capture)

        result = runner.invoke(app, ["agent", "--modality", "COMPLEX", "hello"])

        assert result.exit_code == 0
        assert seen == [ComplexityModality.COMPLEX]


class TestAgentCallTimeout:
    """``paa agent --timeout`` (issue #136): the flag maps onto the settings.

    The flag is an invocation-scoped override of the durable
    ``PAA_MODELS__CALL_TIMEOUT_SECONDS`` setting: the providers the run
    builds read one knob either way. These tests capture what the router's
    providers were actually built with, because a CLI that accepted the flag
    and dropped it would look like it worked — the stall would just come
    back.
    """

    def _recording_local_builder(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> list[float | None]:
        """Record the ``call_timeout_seconds`` each local provider is built with."""
        import paa.models as models_module
        from paa.config import ModelSettings
        from paa.models.base import ModelProvider

        original = models_module.build_local_provider
        seen: list[float | None] = []

        def recorder(settings: ModelSettings) -> ModelProvider:
            seen.append(settings.call_timeout_seconds)
            return original(settings)

        monkeypatch.setattr(models_module, "build_local_provider", recorder)
        return seen

    def test_the_timeout_flag_threads_into_the_model_settings(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = self._recording_local_builder(monkeypatch)

        result = runner.invoke(app, ["agent", "--timeout", "7", "--list-tools"])

        assert result.exit_code == 0, result.stdout
        assert seen == [7.0]
        # The bound is announced on stdout before the first model call: a
        # stall is only observable as "still nothing", so the operator has
        # to know a bound exists before it fires, not after.
        assert "call timeout: 7s" in result.stdout
        assert "PAA_MODELS__CALL_TIMEOUT_SECONDS / --timeout" in result.stdout

    def test_without_the_flag_no_timeout_is_introduced(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The binding opt-in decision, at the CLI's own construction path.

        Without the flag *and* without the env setting, the providers are
        built with the knob unset — no default timeout appears — and no
        bound is announced.
        """
        seen = self._recording_local_builder(monkeypatch)

        result = runner.invoke(app, ["agent", "--list-tools"])

        assert result.exit_code == 0, result.stdout
        assert seen == [None]
        assert "call timeout" not in result.stdout

    def test_the_env_spelling_reaches_the_agent_s_providers(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The daemon's half of the knob: the durable env setting.

        No flag involved — the deployment-level ``PAA_MODELS__*`` setting
        is what the daemon path (which has no CLI flags) will read, and it
        must reach the same providers and be announced the same way.
        """
        seen = self._recording_local_builder(monkeypatch)
        monkeypatch.setenv("PAA_MODELS__CALL_TIMEOUT_SECONDS", "9")
        from paa.config import reset_settings_cache

        reset_settings_cache()

        result = runner.invoke(app, ["agent", "--list-tools"])

        assert result.exit_code == 0, result.stdout
        assert seen == [9.0]
        assert "call timeout: 9s" in result.stdout

    def test_the_flag_overrides_the_env_setting_for_this_invocation(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An explicit flag beats the ambient setting, the way any flag does."""
        seen = self._recording_local_builder(monkeypatch)
        monkeypatch.setenv("PAA_MODELS__CALL_TIMEOUT_SECONDS", "9")
        from paa.config import reset_settings_cache

        reset_settings_cache()

        result = runner.invoke(app, ["agent", "--timeout", "7", "--list-tools"])

        assert result.exit_code == 0, result.stdout
        assert seen == [7.0]
        assert "call timeout: 7s" in result.stdout

    def test_a_non_positive_timeout_is_refused_before_anything_is_built(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A wall clock of zero or less is a mistake, not the tightest bound.

        Refused with the other flag checks, before any runtime is built —
        the same guard ``--max-steps`` has, for the same reason: the error
        must be a message, not a traceback out of a half-built agent.
        """
        seen = self._recording_local_builder(monkeypatch)

        result = runner.invoke(app, ["agent", "--timeout", "0", "--list-tools"])

        assert result.exit_code == 1
        assert "--timeout must be a positive number of seconds" in result.stdout
        # Nothing was built — the refusal precedes the runtime.
        assert seen == []

    @pytest.mark.parametrize("raw", ["nan", "inf", "1e400"])
    def test_a_non_finite_timeout_is_refused_before_anything_is_built(
        self, monkeypatch: pytest.MonkeyPatch, raw: str
    ) -> None:
        """``nan``/``inf`` are nonsense bounds, and they slip past the guard.

        Every comparison with ``nan`` is False, so ``nan <= 0`` passes the
        non-positive guard; ``inf`` (and spellings that overflow to it, like
        ``1e400``) compares positive. Arming either is a defeat of the
        guard's own intent: ``nan`` cuts every attempt instantly, ``inf``
        never fires at all. Refused with the other flag checks, before any
        runtime is built.
        """
        seen = self._recording_local_builder(monkeypatch)

        result = runner.invoke(app, ["agent", "--timeout", raw, "--list-tools"])

        assert result.exit_code == 1
        assert "--timeout must be a finite number of seconds" in result.stdout
        # Nothing was built — the refusal precedes the runtime.
        assert seen == []

    def test_the_rendered_timeout_failure_names_the_bound(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A fired bound renders as a timeout diagnosis, not a detail dump.

        The error reaches the CLI shaped the way the router wraps a
        provider failure (``underlying_*`` details); the renderer must turn
        the timeout detail into a bullet that names the fired bound *and*
        the knob's two spellings, so the operator reading the failure knows
        both what happened and what to change.
        """
        from paa.models.base import ModelUnavailableError
        from paa.models.router import EscalatingModelRouter

        async def boom(*_args: object, **_kwargs: object) -> None:  # pragma: no cover
            raise ModelUnavailableError(
                "local provider failed and escalation is not permitted",
                provider="echo",
                underlying_error="ModelUnavailableError",
                underlying_message="model call exceeded the opt-in call timeout",
                underlying_provider="echo",
                underlying_timeout_seconds=0.5,
                escalation_block_reason="modality_below_escalation_floor:COMPLEX",
                frontier_configured=False,
            )

        monkeypatch.setattr(EscalatingModelRouter, "complete_structured", boom)

        result = runner.invoke(app, ["agent", "hello"])

        assert result.exit_code == 1
        assert "error: local provider failed" in result.stdout
        assert (
            "call timed out after 0.5s (PAA_MODELS__CALL_TIMEOUT_SECONDS / --timeout)"
            in result.stdout
        )
        # The detail itself is consumed by that bullet rather than repeated
        # in the generic leftover rendering.
        assert "timeout_seconds=0.5" not in result.stdout

    def test_a_legacy_request_timeout_renders_the_request_timeout_knob(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The remediation hint names the timeout that actually fired.

        A provider timing out under the *legacy per-attempt* httpx timeout
        (the knob unset) carries the same ``timeout_seconds`` detail the
        opt-in bound does — but those seconds are the request timeout's, and
        pointing that failure at ``PAA_MODELS__CALL_TIMEOUT_SECONDS`` would
        name a setting that cannot change it. The bullet follows the
        failure's own message, not the mere presence of the detail.
        """
        from paa.models.base import ModelUnavailableError
        from paa.models.router import EscalatingModelRouter

        async def boom(*_args: object, **_kwargs: object) -> None:  # pragma: no cover
            raise ModelUnavailableError(
                "local provider failed and escalation is not permitted",
                provider="echo",
                underlying_error="ModelUnavailableError",
                underlying_message="request to the model endpoint timed out",
                underlying_provider="echo",
                underlying_timeout_seconds=120.0,
                escalation_block_reason="modality_below_escalation_floor:COMPLEX",
                frontier_configured=False,
            )

        monkeypatch.setattr(EscalatingModelRouter, "complete_structured", boom)

        result = runner.invoke(app, ["agent", "hello"])

        assert result.exit_code == 1
        assert (
            "request timed out after 120.0s (PAA_MODELS__REQUEST_TIMEOUT_SECONDS)"
            in result.stdout
        )
        # The call-timeout knob is NOT named: those seconds are not its.
        assert "PAA_MODELS__CALL_TIMEOUT_SECONDS" not in result.stdout
        # The detail is consumed by the bullet, not repeated in the leftover.
        assert "timeout_seconds=120.0" not in result.stdout


def _restamp_last_turn(path: Path, stamp: str) -> None:
    """Rewrite a transcript's last-turn ``created_at`` (the recency signal).

    ``Session.latest_session`` orders by the last turn's ``created_at`` stamp
    first and falls back to the file's mtime only when no readable stamp
    exists. The helper pins the primary signal so a test can align or
    anti-align the two deliberately instead of riding on write order.
    """
    lines = path.read_text(encoding="utf-8").splitlines()
    last = json.loads(lines[-1])
    last["created_at"] = stamp
    lines[-1] = json.dumps(last, separators=(",", ":"))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class TestAgentSessions:
    """Continuity between invocations.

    Every ``paa agent`` run used to start a brand-new session, so the model
    had no memory of the previous conversation: "my name is what?" was a
    question with no context to answer it from.
    """

    def test_list_tools_has_no_session_to_resume(self, tmp_path: Path) -> None:
        result = runner.invoke(app, ["agent", "--list-tools"])

        assert result.exit_code == 0
        assert "list_tasks" in result.stdout
        assert not any(line.startswith("session ") for line in result.stdout.splitlines())
        assert "paa agent --resume" not in result.stdout
        assert "paa agent --continue" not in result.stdout
        assert not list((tmp_path / "home" / "sessions").glob("*.jsonl"))

    def test_continue_without_a_previous_session_fails_cleanly(self) -> None:
        result = runner.invoke(app, ["agent", "--continue", "hello"])

        assert result.exit_code == 1
        assert "no previous session" in result.stdout

    def test_continue_resumes_the_most_recent_transcript(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import os

        from paa.coder.session import Session

        monkeypatch.setenv("COLUMNS", "200")
        sessions = Path(os.environ["PAA_HOME"]) / "sessions"
        older = Session("zzz-older", transcript_dir=sessions)
        older.user("the older conversation")
        # The newest transcript is the one that sorts *first* by id, so a
        # lexicographic "latest" would pick the wrong file.
        #
        # The recency signal is the transcript's own last-turn stamp, so it
        # is pinned explicitly: the older transcript is stamped years back,
        # and its mtime is forced NEWER than the newer transcript's — if a
        # regression made the selection mtime-only, zzz-older would win and
        # this test would fail. (The old setup set both mtimes and relied on
        # neither: the natural write order of the stamps decided.)
        _restamp_last_turn(sessions / "zzz-older.jsonl", "2020-01-01T00:00:00+00:00")
        newer = Session("aaa-newer", transcript_dir=sessions)
        newer.user("the newer conversation")
        os.utime(sessions / "zzz-older.jsonl", (9_000_000, 9_000_000))
        os.utime(sessions / "aaa-newer.jsonl", (3_000_000, 3_000_000))
        transcript = sessions / "aaa-newer.jsonl"
        before = transcript.stat().st_size

        result = runner.invoke(app, ["agent", "--continue", "what did we discuss?"])

        assert result.exit_code == 0
        assert "continued session aaa-newer" in result.stdout
        assert "paa agent --resume aaa-newer" in result.stdout
        # The resumed run appended to the same transcript.
        assert transcript.stat().st_size > before
        assert len(Session.resume("aaa-newer", sessions).turns) == 3

    def test_continue_falls_back_to_mtime_for_a_transcript_without_a_stamp(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The mtime fallback is real: a stamp-less transcript competes on mtime.

        A transcript whose turns carry no readable ``created_at`` is ordered
        by its file mtime — ``Session.latest_session``'s documented fallback.
        An mtime newer than any turn stamp must win, so this test and the
        stamp-decides test above together pin both signals.
        """
        import os

        from paa.coder.session import Session

        monkeypatch.setenv("COLUMNS", "200")
        sessions = Path(os.environ["PAA_HOME"]) / "sessions"
        stamped = Session("aaa-stamped", transcript_dir=sessions)
        stamped.user("the stamped conversation")
        stampless = sessions / "zzz-stampless.jsonl"
        # Parses as a turn (so a resume replays it) but carries no
        # ``created_at`` — the fallback's own precondition.
        stampless.write_text(
            json.dumps({"role": "user", "content": "the stampless conversation"})
            + "\n",
            encoding="utf-8",
        )
        os.utime(stampless, (4_000_000_000, 4_000_000_000))

        result = runner.invoke(app, ["agent", "--continue", "what did we discuss?"])

        assert result.exit_code == 0
        assert "continued session zzz-stampless" in result.stdout

    def test_resume_of_an_unknown_session_refuses_and_names_the_known_ones(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An unknown ``--resume`` id must not "resume" an empty session.

        ``Session.resume`` returns a fresh *empty* session for a missing
        transcript; the CLI refuses instead and names the sessions that do
        exist — the same guard ``--continue`` applies. Without it, a typo'd
        id prints "resumed session <id>", hands the model zero prior turns,
        and creates a brand-new ``<typo-id>.jsonl`` on the first turn.
        """
        import os

        from paa.coder.session import Session

        monkeypatch.setenv("COLUMNS", "200")
        sessions = Path(os.environ["PAA_HOME"]) / "sessions"
        known = Session("aaaa-known", transcript_dir=sessions)
        known.user("the known conversation")

        result = runner.invoke(app, ["agent", "--resume", "ffff-typo", "hello"])

        assert result.exit_code == 1
        assert "no session" in result.stdout
        assert "ffff-typo" in result.stdout
        assert "aaaa-known" in result.stdout
        # No phantom transcript was created for the typo'd id.
        assert not (sessions / "ffff-typo.jsonl").exists()

    def test_resume_of_a_torn_transcript_keeps_the_intact_turns(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A crash-torn final line never blocks a resume (crash-recovery door).

        The transcript is append-only and the session module documents a torn
        final line as the crash shape it tolerates on read — the replay
        skips a line that does not parse (``session.resume_skipped_line``)
        instead of raising, so resuming after exactly the mid-write crash
        this exists to survive works: the intact turns are there, the torn
        residue is not, and the run proceeds on the same transcript.
        """
        import os

        from paa.coder.session import Session

        monkeypatch.setenv("COLUMNS", "200")
        sessions = Path(os.environ["PAA_HOME"]) / "sessions"
        sessions.mkdir(parents=True, exist_ok=True)
        (sessions / "torn-session.jsonl").write_text(
            json.dumps({"role": "user", "content": "the first turn"})
            + "\n"
            + '{"role": "user", "content": "torn',  # no closing brace, no newline
            encoding="utf-8",
        )

        result = runner.invoke(app, ["agent", "--resume", "torn-session", "hello"])

        assert result.exit_code == 0, result.stdout
        assert "resumed session torn-session" in result.stdout
        # The intact turn survived the crash residue; the resumed run
        # appended to the same transcript.
        turns = Session.resume("torn-session", sessions).turns
        assert [t.content for t in turns][:1] == ["the first turn"]
        assert len(turns) >= 2


def _extract_cid(text: str) -> str:
    for line in text.splitlines():
        if "correlation:" in line:
            return line.split("correlation:")[1].strip().split()[-1]
    raise AssertionError(f"no correlation id in output:\n{text}")


class TestMcpServePipeline:
    """``paa mcp serve`` journals the session as a ``builtin.mcp-host`` run (W9-C9.4).

    The command's own door: the same shared driver ``paa pipeline run
    builtin.mcp-host`` uses, so an attach from Claude Code/Codex/Cursor
    leaves the pipeline-shaped rows on the ledger even though the
    operator never typed a pipeline command. The reader and sink are
    patched to the in-process loopback shape ``tests/mcp_server`` proved
    (the real door reads a spawn pipe this runner cannot provide);
    everything else — the runtime, the server, the journal — is real.
    """

    def test_a_served_session_leaves_the_pipeline_rows(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import asyncio
        from datetime import UTC, datetime

        from paa.cli import mcp as mcp_cli
        from paa.mcp.protocol import PROTOCOL_VERSION, encode_frame

        frames: list[bytes] = []

        class _Sink:
            def write(self, data: bytes) -> None:
                frames.append(data)

            async def drain(self) -> None:
                return None

        class _Transport:
            def __init__(self) -> None:
                self.closed = False

            def close(self) -> None:
                self.closed = True

        stdin_transport = _Transport()

        async def _fed_reader() -> tuple[asyncio.StreamReader, _Transport]:
            reader = asyncio.StreamReader()
            reader.feed_data(
                encode_frame(
                    {
                        "jsonrpc": "2.0",
                        "id": 0,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": PROTOCOL_VERSION,
                            "capabilities": {},
                            "clientInfo": {"name": "serve-door-test", "version": "0"},
                        },
                    }
                )
            )
            reader.feed_eof()
            return reader, stdin_transport

        monkeypatch.setattr(mcp_cli, "_stdin_reader", _fed_reader)
        monkeypatch.setattr(mcp_cli, "_StdoutSink", _Sink)
        result = runner.invoke(app, ["mcp", "serve"])
        assert result.exit_code == 0
        assert stdin_transport.closed
        # Stdout discipline held: the wire went to the sink alone.
        assert len(frames) == 1

        from paa.core.types import EventType
        from paa.ledger.store import LedgerStore
        from paa.storage.relational.database import Database

        async def kinds() -> list[str]:
            from paa.config import get_settings

            db = Database(get_settings().storage.sqlite_path)
            await db.connect()
            try:
                store = LedgerStore(db)
                events = await store.events_since(
                    datetime(1970, 1, 1, tzinfo=UTC),
                    event_types=[EventType.PIPELINE_RUN_STARTED],
                    limit=50,
                )
                started = [
                    e for e in events if e.payload.get("pipeline") == "builtin.mcp-host"
                ]
                assert started, "no builtin.mcp-host run row was written"
                return [
                    e.event_type.value
                    for e in await store.read_correlation(started[0].correlation_id)
                ]
            finally:
                await db.close()

        got = asyncio.run(kinds())
        assert got == [
            "PIPELINE_RUN_STARTED",
            "PIPELINE_CALL_PROPOSED",
            "PIPELINE_CALL_COMPLETED",
            "PIPELINE_RUN_COMPLETED",
        ]


class TestChatRefusalsStayClean:
    """User-controlled refusal text is data, never Rich markup.

    ``--session``, ``--model`` and ``--theme`` values are interpolated into
    the refusals that name them; a bracket token that Rich read as markup
    would replace the clean refusal with a ``MarkupError`` traceback — or
    silently swallow the offending value the message claims to echo.
    """

    def test_a_session_id_with_bracket_tokens_refuses_without_a_markup_crash(
        self,
    ) -> None:
        result = runner.invoke(app, ["chat", "--session", "x[/red]y"])

        assert result.exit_code == 1
        assert "not a session id" in result.stdout
        # The offending value is echoed literally, not eaten as a tag.
        assert "x[/red]y" in result.stdout

    def test_an_unknown_model_with_bracket_tokens_refuses_without_a_markup_crash(
        self,
    ) -> None:
        result = runner.invoke(app, ["chat", "--model", "no-such[/red]model"])

        assert result.exit_code == 1
        assert "unknown model" in result.stdout
        assert "no-such[/red]model" in result.stdout


class TestAttestRefusalsStayClean:
    """The attest doors refuse operator mistakes as named lines, not tracebacks."""

    def test_build_refuses_a_bad_key_file_before_anything_is_built(self) -> None:
        """A corrupt signing key file is an ``attest refused`` line, exit 2.

        Key loading used to run before the command's refusal boundary
        started, so its ``PaaError`` escaped as a raw traceback; the load
        now sits inside the same boundary as the build itself.
        """
        import os

        key = Path(os.environ["PAA_HOME"]) / "attest" / "bad-key.json"
        key.parent.mkdir(parents=True, exist_ok=True)
        key.write_text("not json at all", encoding="utf-8")

        result = runner.invoke(
            app, ["attest", "build", "--goal", "x", "--key", str(key)]
        )

        assert result.exit_code == 2
        assert "attest refused" in result.stdout
        # The refusal echoes the key's *path*, and the line hard-wraps at the
        # console width — on macOS the long /private/var/folders/... temp
        # paths push the wrap into the phrase itself ('not a readable \n
        # attestation key file'). Compare against whitespace-collapsed stdout
        # so the assert is about the wording, not the platform's path length.
        collapsed = " ".join(result.stdout.split())
        assert "not a readable attestation key file" in collapsed

    def test_pr_survives_a_manifest_swapped_under_the_renderer(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The anti-swap re-check refuses a hostile swapped shape, not a crash.

        The renderer's manifest reader only schema-checks, so a manifest
        swapped between the two reads into a JSON array raises
        ``AttributeError`` inside ``_pr_body`` — the exact tamper the
        re-verification exists to survive. It must refuse with exit 2.
        """
        import paa.attest.verify as verify_module
        from paa.attest.verify import CheckResult, VerificationResult

        hostile = tmp_path / "hostile"
        hostile.mkdir()
        (hostile / "manifest.json").write_text("[1, 2, 3]", encoding="utf-8")

        def _pretends_clean(
            directory: Path, **kwargs: object
        ) -> VerificationResult:
            return VerificationResult(
                ok=True, checks=(CheckResult("manifest", True, "clean"),)
            )

        monkeypatch.setattr(verify_module, "verify_bundle", _pretends_clean)

        result = runner.invoke(app, ["attest", "pr", str(hostile)])

        assert result.exit_code == 2
        assert "pr refused" in result.stdout


class TestEvalReproduceLine:
    """The report's reproduce line must re-run what the report scored."""

    def _invoke_run_capturing_argv(
        self, monkeypatch: pytest.MonkeyPatch, *args: str
    ) -> tuple[Any, list[str]]:
        import paa.evals.runner as evals_runner
        from paa.evals.runner import EvalReport

        seen: dict[str, list[str]] = {}

        async def fake_run_matrix(
            self: object,
            selected: object,
            adapters: object,
            *,
            argv: list[str],
            timeout_s: float,
        ) -> EvalReport:
            seen["argv"] = list(argv)
            return EvalReport(
                eval_id="eval-test",
                correlation_id=uuid.uuid4(),
                argv=tuple(argv),
                rows=[],
            )

        monkeypatch.setattr(evals_runner.EvalRunner, "run_matrix", fake_run_matrix)
        result = runner.invoke(app, ["eval", "run", *args])
        return result, seen["argv"]

    def test_all_names_all_alone(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """``--all`` must not append the selections the command itself refuses.

        The argv used to append ``--tasks``/``--harnesses`` for every task
        and adapter AFTER ``--all`` — a reproduce line that exits 2 on every
        re-run ("--all refuses company"), so the determinism guarantee's
        entry point never worked for the explicit form.
        """
        result, argv = self._invoke_run_capturing_argv(monkeypatch, "--all")

        assert result.exit_code == 0, result.output
        assert argv == ["paa", "eval", "run", "--all"]
        assert "reproduce: paa eval run --all" in result.stdout

    def test_selections_expand_without_all(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The selection form keeps its spelled-out expansion, never --all."""
        result, argv = self._invoke_run_capturing_argv(
            monkeypatch, "--tasks", "reverse-util"
        )

        assert result.exit_code == 0, result.output
        assert argv[:3] == ["paa", "eval", "run"]
        assert "--all" not in argv
        assert "--tasks" in argv and "reverse-util" in argv
        assert "--harnesses" in argv


class TestRecordVerifyUnreadable:
    """A record whose bytes cannot be decoded still gets a verdict.

    ``verify_record`` → ``read_summary`` catches OSError and
    JSONDecodeError, but a non-UTF-8 ``record.json`` raises
    ``UnicodeDecodeError`` past both — exactly the damaged-input class the
    reviewer door exists to judge, which used to surface as a traceback.
    """

    def test_a_non_utf8_summary_is_a_failed_verdict_not_a_traceback(
        self, tmp_path: Path
    ) -> None:
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        (run_dir / "record.json").write_bytes(b'{"schema": "paa-record/1", "\xff\xfe')

        result = runner.invoke(app, ["record", "verify", str(run_dir)])

        assert result.exit_code == 2
        assert "FAILED" in result.stdout
        assert "record unreadable" in result.stdout

    def test_the_json_door_reports_the_unreadable_record(self, tmp_path: Path) -> None:
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        (run_dir / "record.json").write_bytes(b"\xff\xfe not json")

        result = runner.invoke(app, ["record", "verify", str(run_dir), "--json"])

        assert result.exit_code == 2
        payload = json.loads(result.stdout[result.stdout.index("{"):])
        assert payload["ok"] is False
        assert any("record unreadable" in problem for problem in payload["problems"])


class TestThreadSurfaceHardening:
    """The thread doors treat captured output and foreign files as data."""

    def test_outcome_streams_with_bracket_tokens_print_without_a_markup_crash(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Captured harness stdout/stderr must never be read as markup.

        A harness that prints ``[/dim]`` to stderr used to crash the human
        door with a raw ``MarkupError`` — after the segment had already been
        journalled and closed — so the operator never saw the outcome block.
        """
        import io
        from types import SimpleNamespace

        from rich.console import Console

        from paa.cli import thread as thread_cli

        buf = io.StringIO()
        monkeypatch.setattr(thread_cli, "console", Console(file=buf, width=200))
        outcome = SimpleNamespace(
            stdout="out has a [/foo] token",
            stderr="err has a [/dim] token",
            exit_code=0,
            timed_out=False,
            duration_ms=12.0,
            record_run_dir=None,
            packet_path=Path("/tmp/packet.json"),
            segment=SimpleNamespace(harness="fake", packet_sha256="a" * 64),
        )

        thread_cli._print_outcome(outcome, as_json=False, verb="run")

        out = buf.getvalue()
        # No MarkupError was raised, and both tokens rendered literally.
        assert "[/foo]" in out
        assert "[/dim]" in out

    def test_a_corrupt_foreign_file_in_threads_refuses_the_listing(self) -> None:
        """One stray .json in <home>/threads/ is a refusal, not a traceback.

        Every sibling thread verb holds the ``thread refused:`` + exit 2
        boundary; ``list`` used to be the one verb without it, so a single
        corrupt or foreign file made every subsequent listing die.
        """
        import os

        threads = Path(os.environ["PAA_HOME"]) / "threads"
        threads.mkdir(parents=True, exist_ok=True)
        (threads / "stray.json").write_text("{not json", encoding="utf-8")

        result = runner.invoke(app, ["thread", "list"])

        assert result.exit_code == 2
        assert "thread refused" in result.stdout


@pytest.mark.requires_api
@pytest.mark.skipif(
    not HAS_API_EXTRA,
    reason="fastapi/uvicorn is not installed (needs the api extra)",
)
class TestServeUnattendedSandbox:
    """P2-1 through the serve door: the daemon boot refuses the degrade.

    ``paa serve`` is unattended by definition — nobody watches a daemon —
    so the runtime it builds is acquired with ``unattended=True``: with
    only the process backend available and the escape hatch unset, the
    boot refuses by name, nothing is started, and the exit is 1 (the
    serve door's own refusal code).
    """

    def test_serve_refuses_the_silent_subprocess_degrade(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import uvicorn

        monkeypatch.delenv("PAA_SANDBOX__BACKEND", raising=False)
        monkeypatch.delenv("PAA_ALLOW_PROCESS_SANDBOX", raising=False)
        # Pin the walk's probes (REV-1 M-10): no docker, no WSL — the
        # refusal is deterministic whatever the host runs.
        from paa.sandbox.docker_backend import DockerSandbox
        from paa.sandbox.wsl_backend import WslSandbox

        async def _unhealthy(self: object) -> bool:
            return False

        monkeypatch.setattr(DockerSandbox, "healthcheck", _unhealthy)
        monkeypatch.setattr(WslSandbox, "healthcheck", _unhealthy)
        from paa.config import reset_settings_cache

        reset_settings_cache()

        served: list[str] = []

        async def fake_serve(self: uvicorn.Server) -> None:  # pragma: no cover
            served.append(str(self.config.host))

        monkeypatch.setattr(uvicorn.Server, "serve", fake_serve)

        result = runner.invoke(app, ["serve"])

        assert result.exit_code == 1, result.output
        assert "serve refused" in result.output
        assert "PAA_ALLOW_PROCESS_SANDBOX=1" in result.output
        assert served == []

    def test_serve_with_the_escape_hatch_boots(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import uvicorn

        monkeypatch.delenv("PAA_SANDBOX__BACKEND", raising=False)
        monkeypatch.setenv("PAA_ALLOW_PROCESS_SANDBOX", "1")
        from paa.sandbox.docker_backend import DockerSandbox
        from paa.sandbox.wsl_backend import WslSandbox

        async def _unhealthy(self: object) -> bool:
            return False

        monkeypatch.setattr(DockerSandbox, "healthcheck", _unhealthy)
        monkeypatch.setattr(WslSandbox, "healthcheck", _unhealthy)
        from paa.config import reset_settings_cache

        reset_settings_cache()

        async def fake_serve(self: uvicorn.Server) -> None:
            return None

        monkeypatch.setattr(uvicorn.Server, "serve", fake_serve)

        result = runner.invoke(app, ["serve"])

        assert result.exit_code == 0, result.output


class TestAttestDefaultBundleNaming:
    """The default bundle directory names the build to microsecond precision.

    A per-second stamp made two same-second builds silently clobber the
    first bundle's signed manifest — the second ``attest build`` wrote into
    the directory the first already signed. The microseconds in the stamp
    are the fix; this pin holds the default path to them.
    """

    def test_two_same_second_builds_get_two_directories(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import paa.attest.bundle as bundle_module
        from paa.attest.bundle import BuildResult

        seen: list[Path] = []

        def _stub_key(path: Path, allow_insecure: bool = False) -> object:
            return object()

        def _stub_build(out_dir: Path, **kwargs: object) -> BuildResult:
            seen.append(out_dir)
            return BuildResult(
                bundle_dir=out_dir,
                bundle_id="b-1",
                chain_root="r-1",
                key_id="0123456789abcdef",
                algorithm="ed25519",
                section_sizes={"manifest": 1},
                evidence_count=0,
                observed_tests=0,
                asserted_tests=0,
                warnings=(),
            )

        monkeypatch.setattr(bundle_module, "load_or_generate_key", _stub_key)
        monkeypatch.setattr(bundle_module, "build_bundle", _stub_build)

        first = runner.invoke(app, ["attest", "build", "--goal", "x"])
        assert first.exit_code == 0, first.output
        second = runner.invoke(app, ["attest", "build", "--goal", "x"])
        assert second.exit_code == 0, second.output

        assert len(seen) == 2
        first_dir, second_dir = seen
        # Distinct even back to back: the stamp carries microseconds, so a
        # same-second default-path build cannot reuse — and overwrite — the
        # first bundle's directory.
        assert first_dir != second_dir
        # The leaf is the stamp: date, T, clock, microseconds (%f) — 21 chars.
        assert len(first_dir.name) == 21, first_dir.name


class TestAttestPrOutWrite:
    """An unwritable ``--out`` is a named refusal, not a traceback.

    Verification has already run by the time the body is written; an
    unwritable path must not replace the completed work with a bare
    OSError traceback.
    """

    def test_an_unwritable_out_path_refuses_named(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import paa.attest.verify as verify_module
        import paa.cli.attest as attest_module
        from paa.attest.verify import CheckResult, VerificationResult

        def _pretends_clean(
            directory: Path, **kwargs: object
        ) -> VerificationResult:
            return VerificationResult(
                ok=True, checks=(CheckResult("manifest", True, "clean"),)
            )

        monkeypatch.setattr(verify_module, "verify_bundle", _pretends_clean)
        monkeypatch.setattr(attest_module, "_pr_body", lambda *a, **k: "body")

        # A file where the --out parent directory should be: the write
        # cannot succeed on any platform.
        blocker = tmp_path / "blocker.txt"
        blocker.write_text("a file, not a directory", encoding="utf-8")

        result = runner.invoke(
            app,
            ["attest", "pr", str(tmp_path), "--out", str(blocker / "sub" / "body.md")],
        )

        assert result.exit_code == 2, result.output
        assert "pr refused" in result.stdout
        assert "cannot write body" in result.stdout


class TestEvalDuplicateHarnesses:
    """A repeated ``--harnesses`` value dedupes instead of dying misleadingly.

    The matrix runs one adapter per distinct harness id; handing it the same
    adapter twice tripped the one-pair-one-workspace guard and blamed a
    re-run that never happened. The door dedupes order-preservingly, and
    the reproduce line inherits the dedup.
    """

    def test_a_repeated_harness_runs_once_and_reproduces_once(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from collections.abc import Sequence

        import paa.evals.runner as evals_runner
        from paa.evals.harnesses import HarnessAdapter
        from paa.evals.runner import EvalReport
        from paa.evals.tasks import EvalTask

        seen: dict[str, object] = {}

        async def fake_run_matrix(
            self: object,
            selected: Sequence[EvalTask],
            adapters: Sequence[HarnessAdapter],
            *,
            argv: Sequence[str],
            timeout_s: float,
        ) -> EvalReport:
            seen["adapters"] = list(adapters)
            seen["argv"] = list(argv)
            return EvalReport(
                eval_id="eval-test",
                correlation_id=uuid.uuid4(),
                argv=tuple(argv),
                rows=[],
            )

        monkeypatch.setattr(evals_runner.EvalRunner, "run_matrix", fake_run_matrix)

        result = runner.invoke(
            app,
            [
                "eval", "run",
                "--tasks", "reverse-util",
                "--harnesses", "claude-code",
                "--harnesses", "claude-code",
            ],
        )

        assert result.exit_code == 0, result.output
        adapters = seen["adapters"]
        assert isinstance(adapters, list)
        assert len(adapters) == 1  # one pair, not a duplicated workspace
        argv = seen["argv"]
        assert isinstance(argv, list)
        assert argv.count("--harnesses") == 1  # the reproduce line inherits the dedup
        assert argv.count("claude-code") == 1


class TestFlagRefusalsBeforeAnythingIsBuilt:
    """Bad flag values refuse at the door with a named line, no traceback.

    A validation that happens after the settings are loaded or the runtime
    is built has already paid for the thing it was meant to prevent — the
    same lesson the modality guard on ``paa agent`` pins.
    """

    def test_a_negative_max_steps_refuses_before_anything_is_built(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import paa.config

        def _boom() -> object:  # pragma: no cover - must never be reached
            raise AssertionError("settings were loaded before --max-steps was checked")

        monkeypatch.setattr(paa.config, "get_settings", _boom)
        result = runner.invoke(app, ["agent", "hi", "--max-steps", "-3"])

        assert result.exit_code == 1
        assert "--max-steps must be non-negative" in result.output
        assert not isinstance(result.exception, ValueError)

    def test_an_unknown_submit_modality_refuses_without_a_traceback(self) -> None:
        result = runner.invoke(app, ["submit", "hi", "--modality", "bogus"])

        assert result.exit_code == 1
        assert "unknown modality 'bogus'" in result.output
        assert "SIMPLE, STANDARD, COMPLEX, MAX" in result.output
        assert not isinstance(result.exception, ValueError)

    def test_a_zero_or_negative_memory_ceiling_is_a_usage_error(self) -> None:
        """``--memory-mb 0`` is refused by the flag itself: no traceback.

        The recorder's MemoryCap model would raise a bare pydantic
        ValidationError after the flag was parsed; ``min=1`` moves the
        refusal to the usage door, where a bad flag belongs.

        The refusal is rendered through typer's rich error panel, whose
        wrap points depend on the effective console width of the host
        (the flag name can wrap inside the box). The assertion strips
        the ANSI codes and the box chrome, collapses the whitespace and
        re-joins a hyphen wrap, so the wording is checked, not the
        renderer's line breaks.
        """
        result = runner.invoke(app, ["record", "run", "--memory-mb", "0", "--", "echo"])

        import re

        plain = re.sub(r"\x1b\[[0-9;]*m", "", result.output)
        plain = re.sub(r"[│╭─╮╰╯]+", " ", plain)
        flat = " ".join(plain.split()).replace("- ", "-")

        assert result.exit_code == 2
        assert "Invalid value for '--memory-mb'" in flat
        assert "greater than or equal to 1" in flat


@pytest.mark.requires_api
@pytest.mark.skipif(
    not HAS_API_EXTRA,
    reason="fastapi/uvicorn is not installed (needs the api extra)",
)
class TestServePortPrecedence:
    """``--port 0`` is a real choice (OS-assigned), never the configured port.

    ``port or settings.api_port`` cannot tell an unset flag from an explicit
    zero — the None sentinel is the fix, and this pin holds both sides of
    the precedence: unset means configured, explicit means explicit.
    """

    def _invoke_serve(self, monkeypatch: pytest.MonkeyPatch, *args: str) -> list[int]:
        import uvicorn

        from paa.sandbox.docker_backend import DockerSandbox
        from paa.sandbox.wsl_backend import WslSandbox

        async def _unhealthy(self: object) -> bool:
            return False

        monkeypatch.setattr(DockerSandbox, "healthcheck", _unhealthy)
        monkeypatch.setattr(WslSandbox, "healthcheck", _unhealthy)

        ports: list[int] = []

        async def fake_serve(self: uvicorn.Server) -> None:
            ports.append(int(self.config.port))

        monkeypatch.setattr(uvicorn.Server, "serve", fake_serve)

        result = runner.invoke(app, ["serve", *args])
        assert result.exit_code == 0, result.output
        return ports

    def test_an_explicit_port_zero_survives(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("PAA_SANDBOX__BACKEND", raising=False)
        monkeypatch.setenv("PAA_ALLOW_PROCESS_SANDBOX", "1")
        from paa.config import reset_settings_cache

        reset_settings_cache()

        assert self._invoke_serve(monkeypatch, "--port", "0") == [0]

    def test_an_unset_port_still_means_the_configured_port(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("PAA_SANDBOX__BACKEND", raising=False)
        monkeypatch.setenv("PAA_ALLOW_PROCESS_SANDBOX", "1")
        monkeypatch.delenv("PAA_API__PORT", raising=False)
        from paa.config import reset_settings_cache

        reset_settings_cache()

        assert self._invoke_serve(monkeypatch) == [8787]


class TestAttestMdFenceFlattening:
    """The verify fence's path goes through the canonical flattener.

    ``_plain_text`` and ``_console_text`` are one discipline with two
    halves: the markdown-bound half flattens every C0 control, DEL **and
    the C1 range** (U+0080-U+009F) before the value reaches a template —
    the same coverage the console-bound half applies. A C1 byte in a
    bundle path used to survive the plain half while the console half
    stripped it; the parity holds both ways now.
    """

    def test_the_md_verify_fence_flattens_c0_del_and_c1(self) -> None:
        from paa.cli.attest import _md_command

        hostile = "a\u0000b\u007fc\u0085d\u009fe"
        block = _md_command(Path(f"bundles/{hostile}"))

        # Every control became a space; nothing terminal- or template-
        # shaping survives into the pasted command.
        assert "paa verify bundles/a b c d e" in block
        for char in ("\u0000", "\u007f", "\u0085", "\u009f"):
            assert char not in block


class TestObserveReservedLoaderKeys:
    """The observe door's ``--env`` refuses the loader-injection names.

    ``LD_AUDIT`` and the macOS ``DYLD_LIBRARY_PATH`` / ``DYLD_FRAMEWORK_PATH``
    pair sit in the canonical reserved set beside ``LD_PRELOAD`` and
    ``DYLD_INSERT_LIBRARIES`` — the set every ``--env`` door shares, so an
    observed child cannot be handed a preload or a library redirect under a
    name the older set missed.
    """

    @pytest.mark.parametrize(
        "assignment",
        [
            "LD_AUDIT=/tmp/evil.so",
            "ld_audit=/tmp/evil.so",
            "DYLD_LIBRARY_PATH=/tmp/evil",
            "DYLD_FRAMEWORK_PATH=/tmp/evil",
        ],
    )
    def test_the_loader_names_are_refused(self, assignment: str) -> None:
        result = runner.invoke(app, ["observe", "--env", assignment, "--", "true"])
        assert result.exit_code == 2
        assert "reserved child key" in result.output
        assert "/tmp/evil" not in result.output


class TestRunRollupVisibility:
    """#87: the run-level rollup rides the phase/status word on the task doors.

    A plain COMMITTED run prints no suffix — ``COMMITTED (completed)`` would
    be the phase vocabulary restated, not information. The dry-run caveat
    (a task whose steps ran on the dry-run backend) is pinned in the same
    suite by ``tests/cli/test_cli.py::TestTaskRollupDryRun`` once the
    telemetry fact rides the step rows.
    """

    def test_a_plain_committed_run_prints_no_rollup_suffix(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _patch_offline_plan(monkeypatch)
        result = runner.invoke(
            app,
            ["submit", "write a greeting", "--agent", "worker", "--modality", "standard"],
        )
        assert result.exit_code == 0
        assert "phase: COMMITTED" in result.stdout
        assert "phase: COMMITTED (" not in result.stdout

    def test_a_plain_run_door_prints_no_rollup_suffix(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _patch_offline_plan(monkeypatch)
        submit = runner.invoke(
            app,
            ["submit", "do a thing", "--agent", "worker", "--modality", "standard", "--run"],
        )
        assert submit.exit_code == 0
        cid = _extract_cid(submit.stdout)
        result = runner.invoke(app, ["run", cid])
        assert result.exit_code == 0
        assert "phase: COMMITTED" in result.stdout
        assert "phase: COMMITTED (" not in result.stdout


class TestTaskRollupDryRun:
    """#87, the task door: a dry-run-backend run says so beside the phase.

    The offline plan's step normally runs on the subprocess backend and
    prints the patch; on the dry-run backend nothing executes and the
    canned success carries the same patch text, so the run reaches
    COMMITTED through the same validation — and the rollup word
    ``dry-run`` beside the phase is the only thing distinguishing it from
    real execution. That is exactly the silent failure #87 names.
    """

    def test_a_dry_run_backend_task_commits_with_the_rollup_word(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from paa.sandbox.dryrun_backend import DryRunSandbox

        _patch_offline_plan(monkeypatch)
        monkeypatch.setenv("PAA_SANDBOX__BACKEND", "dryrun")
        from paa.config import reset_settings_cache

        reset_settings_cache()
        # The canned stdout is what the real step would print, so the
        # validator sees the same artifact the subprocess run produces.
        canned = (
            "--- /dev/null\n"
            "+++ b/summary.txt\n"
            "@@ -0,0 +1 @@\n"
            "+notes: three items\n"
        )
        original_init = DryRunSandbox.__init__

        def _init(self: DryRunSandbox, **kwargs: Any) -> None:
            kwargs.setdefault("stdout", canned)
            original_init(self, **kwargs)

        monkeypatch.setattr(DryRunSandbox, "__init__", _init)

        submit = runner.invoke(
            app,
            ["submit", "do a thing", "--agent", "worker", "--modality", "standard"],
        )
        assert submit.exit_code == 0, submit.stdout
        cid = _extract_cid(submit.stdout)
        result = runner.invoke(app, ["run", cid])
        assert result.exit_code == 0, result.stdout
        assert "phase: COMMITTED (dry-run)" in result.stdout

    def test_the_status_door_carries_the_same_rollup_word(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``paa status`` replays the run's state — the caveat rides there too.

        The status door prints the phase word as its summary of the run, so
        a dry-run-backend run must show ``COMMITTED (dry-run)`` there as
        well: every surface that names a completed run names its caveat, or
        the honest door becomes the place a silent failure hides.
        """
        from paa.sandbox.dryrun_backend import DryRunSandbox

        _patch_offline_plan(monkeypatch)
        monkeypatch.setenv("PAA_SANDBOX__BACKEND", "dryrun")
        from paa.config import reset_settings_cache

        reset_settings_cache()
        canned = (
            "--- /dev/null\n"
            "+++ b/summary.txt\n"
            "@@ -0,0 +1 @@\n"
            "+notes: three items\n"
        )
        original_init = DryRunSandbox.__init__

        def _init(self: DryRunSandbox, **kwargs: Any) -> None:
            kwargs.setdefault("stdout", canned)
            original_init(self, **kwargs)

        monkeypatch.setattr(DryRunSandbox, "__init__", _init)

        submit = runner.invoke(
            app,
            ["submit", "do a thing", "--agent", "worker", "--modality", "standard"],
        )
        assert submit.exit_code == 0, submit.stdout
        cid = _extract_cid(submit.stdout)
        result = runner.invoke(app, ["run", cid])
        assert result.exit_code == 0, result.stdout
        status = runner.invoke(app, ["status", cid])
        assert status.exit_code == 0, status.stdout
        assert "COMMITTED (dry-run)" in status.stdout
        assert "COMMITTED (dry-run)" in result.stdout
