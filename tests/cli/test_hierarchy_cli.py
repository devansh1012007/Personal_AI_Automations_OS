"""CLI tests for `paa hierarchy <correlation_id>` (#383)."""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path

import pytest
from typer.testing import CliRunner

from paa.cli.main import app
from paa.config import Settings, reset_settings_cache
from paa.core.types import EventType
from paa.ledger.events import LedgerEvent
from paa.runtime import Runtime

runner = CliRunner()


def _seed_lineage(home: Path) -> uuid.UUID:
    cid = uuid.uuid4()

    async def _populate() -> None:
        settings = Settings(home=home)
        rt = await Runtime.build(settings, run_recovery=False, enable_optional_backends=False)
        try:
            await rt.ledger.append(
                LedgerEvent(
                    correlation_id=cid,
                    event_type=EventType.TASK_REQUESTED,
                    payload={"goal": "cli hierarchy check"},
                    agent_role="orchestrator",
                )
            )
            await rt.ledger.append(
                LedgerEvent(
                    correlation_id=cid,
                    event_type=EventType.SUBAGENT_DISPATCH_ASSIGNED,
                    payload={
                        "task_id": "child-exec",
                        "manifest_id": "executor-v1",
                        "expertise": "executor",
                    },
                    agent_role="orchestrator",
                )
            )
            await rt.ledger.append(
                LedgerEvent(
                    correlation_id=cid,
                    event_type=EventType.SUBAGENT_CHILD_STARTED,
                    payload={
                        "invocation_id": "inv-1",
                        "parent_task_id": str(cid),
                        "child_task_id": "child-exec",
                        "manifest_id": "executor-v1",
                        "adapter_kind": "subprocess",
                    },
                    agent_role="orchestrator",
                )
            )
        finally:
            await rt.close()

    asyncio.run(_populate())
    return cid


def test_cli_hierarchy_tree_and_role_and_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "paa_home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    reset_settings_cache()

    cid = _seed_lineage(home)

    res = runner.invoke(app, ["hierarchy", str(cid)])
    assert res.exit_code == 0, res.output
    assert "[orchestrator]" in res.output
    assert "[executor] child-exec" in res.output
    assert "children=1" in res.output
    assert "Handoff history" in res.output

    res_role = runner.invoke(app, ["hierarchy", str(cid), "--role", "executor"])
    assert res_role.exit_code == 0, res_role.output
    assert "Role filter: executor" in res_role.output
    assert "child-exec" in res_role.output

    res_json = runner.invoke(app, ["hierarchy", str(cid), "--role", "executor", "--json"])
    assert res_json.exit_code == 0, res_json.output
    data = json.loads(res_json.output)
    assert data["correlation_id"] == str(cid)
    assert data["child_count"] == 1
    assert data["role_filter"] == "executor"
    assert data["matched_node_ids"] == ["child-exec"]

    reset_settings_cache()


def test_cli_hierarchy_invalid_and_missing_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "paa_home_err"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    reset_settings_cache()

    bad = runner.invoke(app, ["hierarchy", "not-a-uuid"])
    assert bad.exit_code == 1
    assert "invalid correlation id" in bad.output

    missing = runner.invoke(app, ["hierarchy", str(uuid.uuid4())])
    assert missing.exit_code == 1
    assert "no such task" in missing.output

    reset_settings_cache()
