"""The live-server pass harness, driven against fakes (W9B-3).

This sandbox (and CI) have no Docker; the pass itself is the operator's to
run on the deployment host — that division is the point, and it is stated in
the script's own docstring: CI proves the tests, the pass proves the
deployment. What CAN be proven here is everything about the pass except the
deployment itself: every check's green path, every refusal shape, the
fail-closed sequencing (a refused loop never silently skips its dependent
read), and the loopback audit at the script's own edge.

The seams are the two the script was built around: the ``Fetcher`` (HTTP)
and the ``ComposeRunner`` (compose/doctor argv). The fakes below are
scripted, not recorded — they answer with the shapes the real surfaces
produce (the API's own schemas; compose v2's ps JSON; the doctor's Rich
table), because a fake that drifted from the real shape would prove the
harness wrong about the thing it checks.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "live_server_pass.py"


def _load_pass_module():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("live_server_pass", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def mod():  # type: ignore[no-untyped-def]
    return _load_pass_module()


# ---------------------------------------------------------------------------
# The fakes
# ---------------------------------------------------------------------------


class FakeAPI:
    """A scripted ingestion API answering with the real schemas' shapes."""

    def __init__(
        self,
        *,
        health_status: str = "ok",
        backends: dict[str, Any] | None = None,
        signal_final_status: str = "processed",
        signal_error_detail: str | None = None,
        facts: list[dict[str, Any]] | None = None,
        task_phase: str = "COMMITTED",
        duplicate_signal: bool = False,
    ) -> None:
        self.health_status = health_status
        self.backends = (
            backends
            if backends is not None
            else {
                "relational": "PostgresDatabase",
                "vector": "QdrantVectorStore",
                "graph": None,
                "queue": "RedisMessageQueue",
                "model_router": "RouterModelAdapter",
            }
        )
        self.signal_final_status = signal_final_status
        self.signal_error_detail = signal_error_detail
        self.facts = facts
        self.task_phase = task_phase
        self.duplicate_signal = duplicate_signal
        self.signal_id = "sig-0001"
        self.created_signals: list[dict[str, Any]] = []
        self.written_fact = None

    def __call__(self, method: str, path: str, body: dict[str, Any] | None = None):  # type: ignore[no-untyped-def]
        if method == "GET" and path == "/health":
            return 200, {
                "status": self.health_status,
                "version": "test",
                "backends": self.backends,
            }
        if method == "POST" and path == "/signals":
            self.created_signals.append(body or {})
            # The real MemoryCreator turns this payload into one fact about
            # the subject; the fake records it so /memory/facts can serve it.
            subject = body["payload"]["facts"][0]["subject"]  # type: ignore[index]
            self.written_fact = {
                "id": "fact-1",
                "entity_id": subject,
                "predicate": body["payload"]["facts"][0]["predicate"],  # type: ignore[index]
                "object_value": body["payload"]["facts"][0]["object"],  # type: ignore[index]
                "confidence": 0.9,
                "domain": "general",
                "source_signal_id": self.signal_id,
            }
            return 201, {
                "signal_id": self.signal_id,
                "channel": body["channel"],  # type: ignore[index]
                "duplicate": self.duplicate_signal,
            }
        if method == "GET" and path.startswith("/memory/signals"):
            return 200, [
                {
                    "id": self.signal_id,
                    "channel": "live-server-pass",
                    "external_id": "pass-x",
                    "sync_status": self.signal_final_status,
                    "received_at": "2026-11-30T00:00:00",
                    "processed_at": "2026-11-30T00:00:01",
                    "error_detail": self.signal_error_detail,
                }
            ]
        if method == "GET" and path.startswith("/memory/facts"):
            if self.facts is not None:
                return 200, self.facts
            if self.written_fact is None:
                return 200, []
            entity = path.split("entity=")[-1]
            return 200, (
                [self.written_fact] if self.written_fact["entity_id"] == entity else []
            )
        if method == "POST" and path == "/tasks":
            return 201, {
                "correlation_id": "cid-1",
                "phase": self.task_phase,
                "queued": False,
            }
        if method == "GET" and path.startswith("/tasks/"):
            return 200, {"correlation_id": "cid-1", "phase": self.task_phase}
        if method == "GET" and path.startswith("/ledger/"):
            return 200, [
                {"event_type": "TASK_REQUESTED"},
                {"event_type": "PLAN_RECORDED"},
                {"event_type": "STEP_EXECUTED"},
            ]
        raise AssertionError(f"the fake API does not route {method} {path}")


def healthy_compose_ps() -> str:
    """compose v2 ``ps --format json`` shape, all services running."""
    return json.dumps(
        [
            {"name": "paa", "State": "running", "Health": "healthy"},
            {"name": "postgres", "State": "running", "Health": "healthy"},
            {"name": "redis", "State": "running", "Health": "healthy"},
            {"name": "qdrant", "State": "running", "Health": ""},
            {"name": "seaweedfs", "State": "running", "Health": "healthy"},
        ]
    )


def compose_runner_with(ps_json: str = "", doctor_stdout: str = ""):  # type: ignore[no-untyped-def]
    """A compose runner scripted for ps and exec doctor answers."""

    def run(argv: list[str]) -> str:
        if argv[:2] == ["ps", "--format"]:
            return ps_json
        if argv[:2] == ["exec", "-T"]:
            return doctor_stdout
        raise AssertionError(f"unexpected compose argv {argv}")

    return run


DOCKER_DOCTOR = """
│ sandbox             docker (VM)                                  │
│ docker daemon       reachable                                    │
"""

DEGRADED_DOCTOR = """
│ sandbox             subprocess (PROCESS)                         │
"""


# ---------------------------------------------------------------------------
# The green path
# ---------------------------------------------------------------------------


class TestTheGreenPath:
    def test_every_check_passes_and_names_itself(self, mod, monkeypatch):  # type: ignore[no-untyped-def]
        monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
        api = FakeAPI()
        held, lines = mod.run_pass(
            api, compose_runner_with(healthy_compose_ps(), DOCKER_DOCTOR)
        )
        assert held, lines
        names = [line.split("] ", 1)[1].split(":")[0] for line in lines]
        assert names == [
            "compose-up", "health", "backends", "daemon-loop", "memory-read", "sandbox",
        ]
        assert all(line.startswith("[PASS]") for line in lines)

    def test_the_full_report_is_evidence_not_summary(self, mod, monkeypatch):  # type: ignore[no-untyped-def]
        """The backends line carries the whole live map, not just the pins."""
        monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
        held, lines = mod.run_pass(
            FakeAPI(), compose_runner_with(healthy_compose_ps(), DOCKER_DOCTOR)
        )
        assert held
        backends_line = next(line for line in lines if "backends" in line)
        # The unpinned surfaces appear too — model_router, graph — because a
        # pass that printed only what it asserted would be a summary.
        assert "model_router=RouterModelAdapter" in backends_line
        assert "relational=PostgresDatabase" in backends_line

    def test_task_check_opt_in(self, mod, monkeypatch):  # type: ignore[no-untyped-def]
        monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
        held, lines = mod.run_pass(
            FakeAPI(task_phase="COMMITTED"),
            compose_runner_with(healthy_compose_ps(), DOCKER_DOCTOR),
            with_task="prove the deployment",
        )
        assert held, lines
        assert any(line.startswith("[PASS] task:") for line in lines)


# ---------------------------------------------------------------------------
# The refusal shapes — a check that cannot run refuses, never passes
# ---------------------------------------------------------------------------


class TestRefusals:
    def test_a_down_service_is_named(self, mod, monkeypatch):  # type: ignore[no-untyped-def]
        monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
        ps = json.dumps(
            [
                {"name": "paa", "State": "running", "Health": "healthy"},
                {"name": "postgres", "State": "exited", "Health": ""},
            ]
        )
        held, lines = mod.run_pass(FakeAPI(), compose_runner_with(ps, ""))
        assert not held
        compose_line = next(line for line in lines if line.startswith("[FAIL] compose-up"))
        assert "postgres" in compose_line

    def test_empty_compose_ps_refuses(self, mod, monkeypatch):  # type: ignore[no-untyped-def]
        monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
        held, lines = mod.run_pass(FakeAPI(), compose_runner_with("[]", ""))
        assert not held
        assert any("no services" in line for line in lines)

    def test_health_not_ok_refuses(self, mod, monkeypatch):  # type: ignore[no-untyped-def]
        monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
        held, lines = mod.run_pass(
            FakeAPI(health_status="degraded"),
            compose_runner_with(healthy_compose_ps(), ""),
        )
        assert not held
        assert any(line.startswith("[FAIL] health:") for line in lines)

    def test_the_laptop_fallback_is_named_as_the_laptop_fallback(self, mod, monkeypatch):  # type: ignore[no-untyped-def]
        """A runtime on the embedded substrate is the exact lie this catches."""
        monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
        laptop = FakeAPI(
            backends={
                "relational": "Database",
                "vector": "NumpyVectorStore",
                "graph": None,
                "queue": "SqliteMessageQueue",
                "model_router": None,
            }
        )
        held, lines = mod.run_pass(laptop, compose_runner_with(healthy_compose_ps(), ""))
        assert not held
        backends_line = next(line for line in lines if line.startswith("[FAIL] backends"))
        assert "LAPTOP fallback" in backends_line
        assert "Database" in backends_line  # which fallback it saw

    def test_a_quarantined_signal_names_its_error(self, mod, monkeypatch):  # type: ignore[no-untyped-def]
        monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
        api = FakeAPI(
            signal_final_status="quarantined",
            signal_error_detail="payload breached the nesting ceiling",
        )
        held, lines = mod.run_pass(api, compose_runner_with(healthy_compose_ps(), ""))
        assert not held
        loop_line = next(line for line in lines if line.startswith("[FAIL] daemon-loop"))
        assert "quarantined" in loop_line
        assert "nesting ceiling" in loop_line

    def test_a_stuck_signal_times_out_and_says_why(self, mod, monkeypatch):  # type: ignore[no-untyped-def]
        monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
        api = FakeAPI(signal_final_status="unprocessed")
        held, lines = mod.run_pass(
            api,
            compose_runner_with(healthy_compose_ps(), ""),
            daemon_timeout_s=0.0,
        )
        assert not held
        loop_line = next(line for line in lines if line.startswith("[FAIL] daemon-loop"))
        assert "ingestion loop did not drain" in loop_line

    def test_a_duplicate_signal_refuses_rather_than_trusting(self, mod, monkeypatch):  # type: ignore[no-untyped-def]
        monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
        api = FakeAPI(duplicate_signal=True)
        held, lines = mod.run_pass(api, compose_runner_with(healthy_compose_ps(), ""))
        assert not held
        assert any("duplicate" in line for line in lines)

    def test_no_facts_refuses_the_memory_read(self, mod, monkeypatch):  # type: ignore[no-untyped-def]
        monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
        api = FakeAPI(facts=[])
        held, lines = mod.run_pass(api, compose_runner_with(healthy_compose_ps(), ""))
        assert not held
        assert any(line.startswith("[FAIL] memory-read:") for line in lines)

    def test_the_degraded_sandbox_is_the_refusal_it_exists_for(self, mod, monkeypatch):  # type: ignore[no-untyped-def]
        """The deployment running subprocess isolation while looking healthy."""
        monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
        held, lines = mod.run_pass(
            FakeAPI(),
            compose_runner_with(healthy_compose_ps(), DEGRADED_DOCTOR),
        )
        assert not held
        sandbox_line = next(line for line in lines if line.startswith("[FAIL] sandbox"))
        assert "degraded" in sandbox_line

    def test_a_failed_task_carries_its_ledger_tail(self, mod, monkeypatch):  # type: ignore[no-untyped-def]
        monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
        held, lines = mod.run_pass(
            FakeAPI(task_phase="FAILED"),
            compose_runner_with(healthy_compose_ps(), DOCKER_DOCTOR),
            with_task="prove it",
        )
        assert not held
        task_line = next(line for line in lines if line.startswith("[FAIL] task"))
        assert "FAILED" in task_line
        assert "TASK_REQUESTED" in task_line  # the ledger tail rode the refusal


# ---------------------------------------------------------------------------
# Fail-closed sequencing
# ---------------------------------------------------------------------------


class TestFailClosedSequencing:
    def test_a_refused_loop_never_silently_skips_the_read(self, mod, monkeypatch):  # type: ignore[no-untyped-def]
        """The dependent read is recorded FAIL with its reason, not omitted."""
        monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
        api = FakeAPI(signal_final_status="unprocessed")
        held, lines = mod.run_pass(
            api, compose_runner_with(healthy_compose_ps(), ""), daemon_timeout_s=0.0
        )
        assert not held
        read_line = next(line for line in lines if "memory-read" in line)
        assert read_line.startswith("[FAIL]")
        assert "skipped" in read_line

    def test_no_compose_runner_records_the_sandbox_refusal(self, mod, monkeypatch):  # type: ignore[no-untyped-def]
        """--no-compose must not turn into a silent sandbox pass."""
        monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
        held, lines = mod.run_pass(FakeAPI(), None)
        assert not held
        sandbox_line = next(line for line in lines if "sandbox" in line)
        assert sandbox_line.startswith("[FAIL]")
        assert "no compose runner" in sandbox_line

    def test_sandbox_opt_out_is_recorded_not_smuggled(self, mod, monkeypatch):  # type: ignore[no-untyped-def]
        """--no-sandbox drops the check from the report entirely — visibly."""
        monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
        held, lines = mod.run_pass(
            FakeAPI(),
            compose_runner_with(healthy_compose_ps(), DOCKER_DOCTOR),
            with_sandbox=False,
        )
        assert held
        assert not any("sandbox" in line for line in lines)


# ---------------------------------------------------------------------------
# The script's own edge
# ---------------------------------------------------------------------------


class TestMainEdge:
    def test_a_non_loopback_base_url_is_refused_with_exit_2(self, mod, capsys):  # type: ignore[no-untyped-def]
        rc = mod.main(["--base-url", "http://paa.example.com:8787", "--no-compose"])
        assert rc == 2
        err = capsys.readouterr().err
        assert "loopback" in err

    def test_the_json_report_shape(self, mod, monkeypatch, capsys):  # type: ignore[no-untyped-def]
        monkeypatch.setattr(mod.time, "sleep", lambda _s: None)
        monkeypatch.setattr(mod, "_real_fetcher", lambda _url: FakeAPI())
        rc = mod.main(["--no-compose", "--no-sandbox", "--json"])
        # --no-compose + --no-sandbox: both opt-outs are visible in the
        # report's shape (no compose-up row, no sandbox row) and the rest
        # of the pass held, so the exit is 0 — the honest opt-out exit.
        assert rc == 0
        out = capsys.readouterr().out
        report = json.loads(out)
        assert report["held"] is True
        assert isinstance(report["report"], list)
        assert not any("sandbox" in line for line in report["report"])
