"""The paa runs history and telemetry inspection commands."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

import paa.cli.main as main_mod
from paa.cli.main import app

runner = CliRunner()


class _RunRepository:
    def __init__(self, rows: list[Any]) -> None:
        self.rows = rows
        self.query: dict[str, Any] = {}

    async def query_runs(self, **kwargs: Any) -> list[Any]:
        self.query = kwargs
        return self.rows[: kwargs["limit"]]

    async def get_run(self, trace_id: str) -> Any | None:
        return next((row for row in self.rows if row.trace_id == trace_id), None)


class _Runtime:
    def __init__(self, rows: list[Any]) -> None:
        self.runs = _RunRepository(rows)
        self.closed = False

    async def close(self) -> None:
        self.closed = True


def _row() -> Any:
    trace_id = str(uuid.uuid4())
    correlation_id = uuid.uuid4()
    return SimpleNamespace(
        trace_id=trace_id,
        correlation_id=correlation_id,
        status="OK",
        started_at=datetime(2026, 12, 23, 12, 0, tzinfo=UTC),
        duration_ms=125,
        model_used="test-model",
        tokens_consumed=25,
        peak_rss_mb=32.5,
        telemetry={
            "schema": "paa-run-telemetry/1",
            "token_usage_status": "complete",
            "model_usage": {"reported_prompt_tokens": 10, "reported_completion_tokens": 15},
        },
        to_trace_json=lambda: {
            "trace_id": trace_id,
            "correlation_id": str(correlation_id),
            "telemetry": {
                "schema": "paa-run-telemetry/1",
                "token_usage_status": "complete",
            },
        },
    )


@pytest.fixture
def runtime_and_patch(monkeypatch: pytest.MonkeyPatch) -> tuple[_Runtime, Any]:
    runtime = _Runtime([_row()])

    async def build_runtime() -> _Runtime:
        return runtime

    monkeypatch.setattr(main_mod, "_build_runtime", build_runtime)
    return runtime, runtime.runs.rows[0]


def test_runs_list_renders_telemetry_summary_and_filters(
    runtime_and_patch: tuple[_Runtime, Any],
) -> None:
    runtime, row = runtime_and_patch
    result = runner.invoke(
        app,
        [
            "runs",
            "list",
            "--limit",
            "5",
            "--correlation-id",
            str(row.correlation_id),
            "--finished-only",
        ],
    )

    assert result.exit_code == 0, result.stdout
    assert row.trace_id[:12] in result.stdout
    assert "test-model" in result.stdout
    assert "32.5 MB" in result.stdout
    assert "125 ms" in result.stdout
    assert runtime.runs.query["limit"] == 5
    assert runtime.runs.query["correlation_id"] == row.correlation_id
    assert runtime.runs.query["only_finished"] is True
    assert runtime.closed is True


def test_runs_show_prints_full_telemetry(
    runtime_and_patch: tuple[_Runtime, Any],
) -> None:
    runtime, row = runtime_and_patch
    result = runner.invoke(app, ["runs", "show", row.trace_id])

    assert result.exit_code == 0, result.stdout
    assert "paa-run-telemetry/1" in result.stdout
    assert '"token_usage_status": "complete"' in result.stdout
    assert runtime.closed is True


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["runs", "list", "--limit", "101"], "--limit must be between 1 and 100"),
        (["runs", "list", "--correlation-id", "not-a-uuid"], "invalid correlation id"),
        (["runs", "show", "not-a-uuid"], "invalid trace id"),
    ],
)
def test_runs_cli_refuses_invalid_inputs(args: list[str], message: str) -> None:
    result = runner.invoke(app, args)
    assert result.exit_code == 2
    assert message in result.stdout
