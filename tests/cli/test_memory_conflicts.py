"""End-to-end tests for the human memory-conflict operator commands."""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from paa.cli.main import app
from paa.config import get_settings, reset_settings_cache
from paa.memory.contradiction import ConflictAssessment, ContradictionDetector
from paa.memory.facts import FactRepository
from paa.storage.relational.database import Database

runner = CliRunner()


@pytest.fixture
def paa_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "echo")
    monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
    monkeypatch.setenv("PAA_POLICY__MODE", "AUTO")
    monkeypatch.setenv("PAA_SANDBOX__BACKEND", "subprocess")
    reset_settings_cache()
    yield home
    reset_settings_cache()


async def _connect_db() -> Database:
    settings = get_settings()
    db = Database(settings.storage.sqlite_path)
    await db.connect()
    return db


async def _seed_conflict() -> str:
    db = await _connect_db()
    try:
        facts = FactRepository(db)
        entity_id = await facts.upsert_entity("project", "Conflict CLI Fixture")
        incumbent_id = await facts.add_fact(entity_id, "status", "active")
        row = await db.fetch_one(
            "SELECT * FROM hot_serving_active_facts WHERE id = ?", (incumbent_id,)
        )
        assert row is not None
        incumbent = dict(row)
        challenger: dict[str, Any] = {
            "id": str(uuid.uuid4()),
            "entity_id": entity_id,
            "predicate": "status",
            "object_value": "inactive",
            "initial_confidence": 0.92,
            "confidence": 0.92,
            "importance": 0.7,
            "memory_domain": "semantic",
            "source_signal_id": None,
            "provenance": {"source": "cli-test"},
        }
        assessment = ConflictAssessment(
            is_conflict=True,
            score=0.91,
            incumbent=incumbent,
            challenger=challenger,
            threshold=0.75,
        )
        return await ContradictionDetector(db).quarantine(assessment)
    finally:
        await db.close()


def test_conflicts_list_handles_empty_queue(paa_home: Path) -> None:
    result = runner.invoke(app, ["memory", "conflicts", "list"])
    assert result.exit_code == 0, result.output
    assert "no unresolved conflicts" in result.stdout


def test_conflicts_list_and_resolve_challenger(paa_home: Path) -> None:
    conflict_id = asyncio.run(_seed_conflict())

    listed = runner.invoke(app, ["memory", "conflicts", "list"])
    assert listed.exit_code == 0, listed.output
    assert conflict_id in listed.stdout
    assert "inactive" in listed.stdout

    resolved = runner.invoke(
        app, ["memory", "conflicts", "resolve", conflict_id, "challenger"]
    )
    assert resolved.exit_code == 0, resolved.output
    assert "resolved conflict" in resolved.stdout
    assert "challenger" in resolved.stdout

    async def _state() -> tuple[list[Any], list[Any]]:
        db = await _connect_db()
        try:
            buffer = await db.fetch_one(
                "SELECT entity_id FROM hot_serving_unresolved_buffer WHERE id = ?",
                (conflict_id,),
            )
            assert buffer is not None
            facts = await db.fetch_all(
                "SELECT id, object_value, superseded_by "
                "FROM hot_serving_active_facts "
                "WHERE entity_id = ? ORDER BY object_value",
                (str(buffer["entity_id"]),),
            )
            open_rows = await ContradictionDetector(db).open_conflicts()
            return facts, open_rows
        finally:
            await db.close()

    facts, open_rows = asyncio.run(_state())
    assert len(facts) == 2
    incumbent = next(row for row in facts if row["object_value"] == "active")
    challenger = next(row for row in facts if row["object_value"] == "inactive")
    assert incumbent["superseded_by"] == challenger["id"]
    assert challenger["superseded_by"] is None
    assert open_rows == []


def test_conflicts_resolve_rejects_unknown_choice(paa_home: Path) -> None:
    result = runner.invoke(
        app,
        ["memory", "conflicts", "resolve", str(uuid.uuid4()), "automatic"],
    )
    assert result.exit_code == 2
    assert "invalid choice" in result.stdout
