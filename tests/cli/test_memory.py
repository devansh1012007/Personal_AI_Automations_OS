"""The ``paa memory`` command group, driven through Typer's CliRunner.

Each command builds a real :class:`~paa.runtime.Runtime` against an isolated
``PAA_HOME`` (sqlite, echo provider, subprocess sandbox) so the tests exercise
the actual wiring end-to-end without a model server or a shared DB.
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from paa.cli.main import app
from paa.config import PermissionMode, Settings, get_settings, reset_settings_cache
from paa.memory.facts import FactRepository
from paa.runtime import Runtime
from paa.storage.relational.database import Database, dumps, to_iso, utc_now

runner = CliRunner()


@pytest.fixture
def paa_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Isolated PAA_HOME + offline model/sandbox settings for CLI commands."""
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "echo")
    monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
    monkeypatch.setenv("PAA_POLICY__MODE", "AUTO")
    monkeypatch.setenv("PAA_SANDBOX__BACKEND", "subprocess")
    reset_settings_cache()
    yield home
    # R-W1-09: teardown reset so a failing test cannot leak cached settings.
    reset_settings_cache()


async def _connect_db(home: Path) -> Database:
    """Open the relational DB the CLI's Runtime will use (same PAA_HOME path)."""
    settings = get_settings()
    db = Database(settings.storage.sqlite_path)
    await db.connect()
    return db


async def _seed_entity_fact(home: Path, name: str, predicate: str, obj: str) -> str:
    db = await _connect_db(home)
    try:
        repo = FactRepository(db)
        eid = await repo.upsert_entity("concept", name)
        await repo.add_fact(eid, predicate, obj)
        return eid
    finally:
        await db.close()


async def _seed_entity(home: Path, name: str) -> str:
    """Create a real, resolvable entity with no facts of its own."""
    db = await _connect_db(home)
    try:
        return await FactRepository(db).upsert_entity("concept", name)
    finally:
        await db.close()


async def _seed_signal(home: Path, payload: object) -> str:
    signal_id = str(uuid.uuid4())
    db = await _connect_db(home)
    try:
        await db.execute(
            "INSERT INTO cold_lake_signals "
            "(id, received_at, channel, raw_payload, content_hash, sync_status) "
            "VALUES (?,?,?,?,?, 'unprocessed')",
            (
                signal_id,
                to_iso(utc_now()),
                "test",
                dumps(payload),
                "h" + uuid.uuid4().hex[:20],
            ),
        )
    finally:
        await db.close()
    return signal_id


async def _seed_signal_row(
    home: Path,
    *,
    received_at: str,
    processed_at: str | None = None,
    external_id: str | None = None,
    sync_status: str = "unprocessed",
) -> str:
    """Seed a cold-lake signal with EXPLICIT column values (issue #143 fixture).

    ``_seed_signal`` stamps ``utc_now()``, so it cannot pin a timestamp the
    compact-render and JSON assertions below can match exactly; the issue is
    about the *stored* 32-char ISO shape, so the fixture writes that shape
    verbatim. Same direct-SQL pattern as the other seed helpers here.
    """
    signal_id = str(uuid.uuid4())
    db = await _connect_db(home)
    try:
        await db.execute(
            "INSERT INTO cold_lake_signals "
            "(id, received_at, channel, external_id, raw_payload, content_hash, "
            "sync_status, processed_at) VALUES (?,?,?,?,?,?,?,?)",
            (
                signal_id,
                received_at,
                "test",
                external_id,
                dumps({"facts": []}),
                "h" + uuid.uuid4().hex[:20],
                sync_status,
                processed_at,
            ),
        )
    finally:
        await db.close()
    return signal_id


async def _seed_world_model(home: Path, doc: str, section_text: str) -> None:
    vault = home / "vault"
    vault.mkdir(parents=True, exist_ok=True)
    (vault / doc).write_text(
        "# title\n\nhuman text\n\n"
        "<!-- paa:managed:BEGIN state -->\n"
        f"{section_text}\n"
        "<!-- paa:managed:END state -->\n",
        encoding="utf-8",
    )


def _invoke(args: list[str]):
    return runner.invoke(app, ["memory", *args])


class TestMemoryHelp:
    def test_help_lists_all_subcommands(self, paa_home: Path) -> None:
        result = _invoke(["--help"])
        assert result.exit_code == 0, result.output
        for sub in ("facts", "search", "signals", "drain", "world-model"):
            assert sub in result.stdout, result.stdout


class TestFacts:
    def test_prints_table_for_known_entity(self, paa_home: Path) -> None:
        asyncio.run(_seed_entity_fact(paa_home, "Acme Corp", "status", "active"))
        result = _invoke(["facts", "Acme Corp"])
        assert result.exit_code == 0, result.output
        assert "Acme Corp" in result.stdout
        assert "status" in result.stdout
        assert "active" in result.stdout

    def test_prints_no_facts_when_entity_unknown(self, paa_home: Path) -> None:
        result = _invoke(["facts", "Does Not Exist"])
        assert result.exit_code == 0, result.output
        assert "no facts" in result.stdout

    def test_prints_no_facts_when_entity_has_none(self, paa_home: Path) -> None:
        asyncio.run(_seed_entity_fact(paa_home, "Acme Corp", "status", "active"))
        # A different, REAL entity with no facts of its own — the resolved-
        # entity-with-zero-facts branch ("no facts" after a successful
        # resolve), which is a different door from the unknown-entity one.
        asyncio.run(_seed_entity(paa_home, "Other Corp"))
        result = _invoke(["facts", "Other Corp"])
        assert result.exit_code == 0, result.output
        assert "no facts" in result.stdout
        # Entity-scoped: the zero-facts answer renders no fact table at all.
        # A cross-entity leak (query_facts returning other entities' rows)
        # would render a "facts for Other Corp" table with Acme's row in it —
        # the regression this test's name promises to catch.
        assert "facts for Other Corp" not in result.stdout


class TestSearch:
    def test_prints_matching_facts(self, paa_home: Path) -> None:
        asyncio.run(_seed_entity_fact(paa_home, "Acme Corp", "owner", "Ada Lovelace"))
        result = _invoke(["search", "Ada"])
        assert result.exit_code == 0, result.output
        assert "Ada Lovelace" in result.stdout
        assert "owner" in result.stdout

    def test_prints_no_matches_gracefully(self, paa_home: Path) -> None:
        result = _invoke(["search", "zzz-no-such-term-zzz"])
        assert result.exit_code == 0, result.output
        assert "no matches" in result.stdout

    def test_nul_byte_is_refused_cleanly(self, paa_home: Path) -> None:
        result = _invoke(["search", "x\x00y"])
        assert result.exit_code == 1, result.output
        assert "invalid search text" in result.output
        assert result.exception is not None


class TestDrain:
    @pytest.fixture(autouse=True)
    def _wide_console(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Pin the render width for the drain batch report.

        The report is a seven-column rich table; at a narrow console (an
        80-column fallback on a host without COLUMNS set) the trailing
        ``facts_written`` header truncates and the literal-counter
        assertions below fail — a machine-dependent render, not a product
        behavior. Pinning the width makes the report deterministic.
        """
        monkeypatch.setenv("COLUMNS", "120")

    def test_prints_all_counters_on_empty_backlog(self, paa_home: Path) -> None:
        result = _invoke(["drain"])
        assert result.exit_code == 0, result.output
        for counter in (
            "claimed",
            "processed",
            "ignored",
            "malformed",
            "quarantined",
            "errors",
            "facts_written",
        ):
            assert counter in result.stdout, result.stdout
        # All counters should be zero on an empty backlog; each counter column
        # prints its cell value, so at least seven "0" digits must appear.
        assert result.stdout.count("0") >= 7, result.stdout

    def test_drain_also_indexes_pending_embeddings(
        self, paa_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """C02: `paa memory drain` drains pending embeddings after run_batch.

        Reversal: without the drain call the seeded pending fact stays
        pending.
        """
        asyncio.run(_seed_entity_fact(paa_home, "Drain Corp", "status", "active"))

        class _RecordingSink:
            async def enqueue(self, facts: Any) -> list[str]:
                return [f.id for f in facts]

        async def fake_build_runtime(*, run_recovery: bool = False) -> Runtime:
            settings = Settings(home=paa_home)
            settings.policy.mode = PermissionMode.AUTO
            settings.sandbox.backend = "subprocess"
            rt = await Runtime.build(
                settings,
                run_recovery=False,
                enable_optional_backends=False,
            )
            rt.memory_creator._sink = _RecordingSink()
            return rt

        monkeypatch.setattr("paa.cli.main._build_runtime", fake_build_runtime)
        result = _invoke(["drain", "--limit", "25"])
        assert result.exit_code == 0, result.output

        async def _pending() -> list[Any]:
            db = await _connect_db(paa_home)
            try:
                return await db.fetch_all(
                    "SELECT id FROM hot_serving_active_facts "
                    "WHERE embedding_status = 'pending'"
                )
            finally:
                await db.close()

        assert asyncio.run(_pending()) == []
        # R-W1-09: no trailing reset here — the fixture teardown unconditionally resets.

    def test_drain_failure_isolated_when_mark_embedded_raises(
        self, paa_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """P2-8 (R-W1-05): a ``mark_embedded`` failure does not fail the CLI drain.

        Seeds a pending fact, attaches a recording sink, makes
        ``mark_embedded`` raise. The CLI must still exit 0 and print the
        batch report table (the except block is the isolation).
        """
        asyncio.run(_seed_entity_fact(paa_home, "DrainFail Corp", "status", "active"))

        from paa.memory.facts import FactRepository

        async def _boom(self: Any, ids: Any, **kw: Any) -> None:
            raise RuntimeError("db locked")

        monkeypatch.setattr(FactRepository, "mark_embedded", _boom)

        class _RecordingSink:
            async def enqueue(self, facts: Any) -> list[str]:
                return [f.id for f in facts]

        async def fake_build_runtime(*, run_recovery: bool = False) -> Runtime:
            settings = Settings(home=paa_home)
            settings.policy.mode = PermissionMode.AUTO
            settings.sandbox.backend = "subprocess"
            rt = await Runtime.build(
                settings,
                run_recovery=False,
                enable_optional_backends=False,
            )
            rt.memory_creator._sink = _RecordingSink()
            return rt

        monkeypatch.setattr("paa.cli.main._build_runtime", fake_build_runtime)
        result = _invoke(["drain", "--limit", "25"])
        assert result.exit_code == 0, result.output
        for counter in ("claimed", "processed", "facts_written"):
            assert counter in result.stdout, result.stdout

    def test_processes_a_seeded_signal(self, paa_home: Path) -> None:
        signal_id = asyncio.run(
            _seed_signal(
                paa_home,
                {
                    "facts": [
                        {
                            "subject": "Project Alpha",
                            "predicate": "status",
                            "object": "active",
                        }
                    ]
                },
            )
        )
        result = _invoke(["drain", "--limit", "25"])
        assert result.exit_code == 0, result.output

        async def _query() -> list[Any]:
            db = await _connect_db(paa_home)
            try:
                return await db.fetch_all(
                    "SELECT id, source_signal_id "
                    "FROM hot_serving_active_facts "
                    "WHERE object_value = 'active'"
                )
            finally:
                await db.close()

        rows = asyncio.run(_query())
        assert len(rows) == 1, f"expected exactly 1 fact, got {len(rows)}: {rows}"
        assert rows[0]["source_signal_id"] == signal_id, (
            f"fact source_signal_id {rows[0]['source_signal_id']!r} does not "
            f"match seeded signal {signal_id!r}"
        )

        async def _signal_status() -> str | None:
            db = await _connect_db(paa_home)
            try:
                return await db.fetch_value(
                    "SELECT sync_status FROM cold_lake_signals WHERE id = ?",
                    (signal_id,),
                )
            finally:
                await db.close()

        status = asyncio.run(_signal_status())
        assert status == "processed", f"signal sync_status is {status!r}, expected 'processed'"

    def test_drain_uses_llm_creator_when_extraction_model_set(
        self, paa_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """paa memory drain consumes rt.memory_creator when extraction_model is
        set, so the LLM extractor writes llm-provenance facts (confidence 0.70).

        Reversal: reverting the command to MemoryCreator(rt.db) yields the
        rule-based extractor (confidence 0.95) and zero facts for a payload with
        no rule-extractable triples, so this test fails without the fix.
        """
        monkeypatch.setenv("PAA_MEMORY__EXTRACTION_MODEL", "echo-llm")
        reset_settings_cache()

        class TripleModel:
            async def complete_structured(
                self, prompt: str, schema: dict[str, Any], **kw: Any
            ) -> dict[str, Any]:
                if "facts" in schema.get("properties", {}):
                    return {
                        "facts": [
                            {
                                "subject": "Alpha",
                                "predicate": "status",
                                "object": "live",
                            }
                        ]
                    }
                return {}

        async def _setup() -> None:
            async def fake_build_runtime(
                *, run_recovery: bool = False
            ) -> Runtime:
                settings = Settings(home=paa_home)
                settings.policy.mode = PermissionMode.AUTO
                settings.sandbox.backend = "subprocess"
                return await Runtime.build(
                    settings,
                    model_adapter=TripleModel(),
                    run_recovery=False,
                    enable_optional_backends=False,
                )

            monkeypatch.setattr("paa.cli.main._build_runtime", fake_build_runtime)
            await _seed_signal(paa_home, {"k": "v"})

        asyncio.run(_setup())

        result = _invoke(["drain", "--limit", "25"])
        assert result.exit_code == 0, result.output

        async def _query() -> list[Any]:
            db = await _connect_db(paa_home)
            try:
                return await db.fetch_all(
                    "SELECT initial_confidence FROM hot_serving_active_facts "
                    "WHERE object_value = 'live'"
                )
            finally:
                await db.close()

        rows = asyncio.run(_query())
        assert rows, "no facts written — LLM creator not consulted"
        assert all(r["initial_confidence"] == 0.70 for r in rows), rows

        reset_settings_cache()


class TestSignals:
    #: The issue #143 fixture: canonical ``to_iso`` stamps — microseconds plus
    #: ``+00:00``, 32 chars — the exact stored shape that used to render raw.
    _RECEIVED = "2026-12-21T13:45:12.345678+00:00"
    _PROCESSED = "2026-12-21T13:46:02.123456+00:00"
    #: A chat-shaped external id (session uuid + turn + role, ~60 chars) — the
    #: width that made the old 6-column table unusable at 80 columns.
    _EXTERNAL_ID = "3f2c1e64-7712-4c90-9a5e-0d3a12a1b2c3:turn-7:assistant"

    def test_prints_no_signals_gracefully(self, paa_home: Path) -> None:
        result = _invoke(["signals"])
        assert result.exit_code == 0, result.output
        assert "no signals" in result.stdout

    def test_filters_by_status(self, paa_home: Path) -> None:
        signal_id = asyncio.run(_seed_signal(paa_home, {"facts": []}))
        result = _invoke(["signals", "--status", "unprocessed"])
        assert result.exit_code == 0, result.output
        assert "unprocessed" in result.stdout
        # Exactly one row: the seeded signal's short id appears once.
        assert signal_id[:8] in result.stdout, result.stdout
        assert result.stdout.count(signal_id[:8]) == 1, result.stdout

        # Direct DB assertion: exactly one row with this id and sync_status='unprocessed'
        async def _count() -> int:
            db = await _connect_db(paa_home)
            try:
                row = await db.fetch_one(
                    "SELECT COUNT(*) AS n FROM cold_lake_signals "
                    "WHERE id = ? AND sync_status = 'unprocessed'",
                    (signal_id,),
                )
                return int(row["n"]) if row is not None else 0
            finally:
                await db.close()

        count = asyncio.run(_count())
        assert count == 1, f"expected exactly 1 unprocessed signal with id {signal_id}, got {count}"

    def test_compact_timestamps_fit_80_columns(
        self, paa_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """#143: the default table is readable at 80 columns.

        Fail-before: with the raw 32-char ISO stamps, rich crops the header to
        ``processed_…`` and the timestamp cells to ``2026-12-21T…`` — no
        ``MM-DD HH:MM`` stamp exists to match, the T-delimited ISO form is what
        the cells carry, and ``processed_`` (the cropped header) is present.
        """
        monkeypatch.setenv("COLUMNS", "80")
        asyncio.run(
            _seed_signal_row(
                paa_home,
                received_at=self._RECEIVED,
                processed_at=None,
                external_id=self._EXTERNAL_ID,
            )
        )
        result = _invoke(["signals"])
        assert result.exit_code == 0, result.output
        # Rendered width: the table fits the 80-column console it is printed at.
        assert all(len(line) <= 80 for line in result.stdout.splitlines()), result.stdout
        # Headers intact — not ellipsized to ``processed_…`` / ``received_…``.
        assert "processed" in result.stdout
        assert "received" in result.stdout
        assert "processed_" not in result.stdout
        assert "received_" not in result.stdout
        # The exact compact stamp for the seeded received_at (MM-DD HH:MM).
        assert "12-21 13:45" in result.stdout, result.stdout
        # The T-delimited full ISO form is gone from the default table.
        assert not re.search(r"\d{4}-\d{2}-\d{2}T", result.stdout), result.stdout
        # NULL processed_at keeps rendering the empty marker "-".
        row = [line for line in result.stdout.splitlines() if "12-21 13:45" in line]
        assert len(row) == 1, result.stdout
        assert re.search(r"12-21 13:45\s+│\s+-\s+│$", row[0]), row[0]

    def test_json_flag_emits_full_timestamps(self, paa_home: Path) -> None:
        """#143: ``--json`` is the full-fidelity surface.

        Fail-before: the option does not exist, so typer refuses with exit 2
        ("no such option"). With it, every column carries exactly what is
        stored — the 32-char ISO stamps, the full external id, the full id —
        no cropping, no compacting.
        """
        signal_id = asyncio.run(
            _seed_signal_row(
                paa_home,
                received_at=self._RECEIVED,
                processed_at=self._PROCESSED,
                external_id=self._EXTERNAL_ID,
            )
        )
        result = _invoke(["signals", "--json"])
        assert result.exit_code == 0, result.output
        data = json.loads(result.stdout)
        assert data == [
            {
                "id": signal_id,
                "channel": "test",
                "external_id": self._EXTERNAL_ID,
                "sync_status": "unprocessed",
                "received_at": self._RECEIVED,
                "processed_at": self._PROCESSED,
            }
        ]

    def test_json_flag_honours_status_filter(self, paa_home: Path) -> None:
        """``--json`` and ``--status`` compose: the filter stays in the SQL,
        the output stays a parseable array of full-fidelity rows.

        The fixture stamps use nonzero microseconds because that is the shape
        ``to_iso`` stores — ``isoformat`` drops a zero-microsecond field, so
        "…:00.000000+00:00" is a hand-written spelling of the same instant,
        not a stored one.
        """
        asyncio.run(_seed_signal_row(paa_home, received_at=self._RECEIVED))
        asyncio.run(
            _seed_signal_row(
                paa_home,
                received_at="2026-12-22T09:10:11.222222+00:00",
                processed_at="2026-12-22T09:11:00.345678+00:00",
                sync_status="processed",
            )
        )
        result = _invoke(["signals", "--json", "--status", "processed"])
        assert result.exit_code == 0, result.output
        data = json.loads(result.stdout)
        assert len(data) == 1, data
        assert data[0]["sync_status"] == "processed"
        assert data[0]["received_at"] == "2026-12-22T09:10:11.222222+00:00"
        assert data[0]["processed_at"] == "2026-12-22T09:11:00.345678+00:00"

    def test_json_flag_on_empty_backlog_prints_empty_array(self, paa_home: Path) -> None:
        """``--json`` with no rows is a parseable ``[]``, not prose — a
        scripting consumer reads a list either way."""
        result = _invoke(["signals", "--json"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout) == []

    def test_malformed_timestamp_is_a_named_refusal(self, paa_home: Path) -> None:
        """A corrupt stored timestamp is operator-visible data damage: the
        command names it and refuses (exit 2) instead of a traceback — the
        compact renderer parses, and the parse failure is the data's."""
        asyncio.run(_seed_signal_row(paa_home, received_at="not-a-timestamp"))
        result = _invoke(["signals"])
        assert result.exit_code == 2, result.output
        assert "signals refused" in result.output
        assert result.exception is not None


class TestWorldModel:
    def test_prints_managed_section(self, paa_home: Path) -> None:
        asyncio.run(_seed_world_model(paa_home, "current_focus.md", "ship the memory CLI"))
        result = _invoke(["world-model", "current_focus.md"])
        assert result.exit_code == 0, result.output
        assert "ship the memory CLI" in result.stdout

    def test_prints_no_managed_section_on_empty_vault(self, paa_home: Path) -> None:
        result = _invoke(["world-model", "current_focus.md"])
        assert result.exit_code == 0, result.output
        assert "no managed section" in result.stdout

    def test_unknown_document_is_refused_cleanly(self, paa_home: Path) -> None:
        result = _invoke(["world-model", "not-a-real-doc.md"])
        assert result.exit_code == 1, result.output
        assert "no such belief document" in result.output
        assert result.exception is not None


class TestRecallTouch:
    """C03/T04: `memory facts`/`memory search` advance retention clocks.

    Reversal: removing the touch calls from the ``facts``/``search`` inner
    ``_do`` functions leaves use_count at 0, so the first two tests fail
    without the fix.
    """

    def _age_facts(self, paa_home: Path) -> str:
        """Pin every fact's idle clock 60 days back; return the old stamp."""
        from datetime import UTC, datetime, timedelta

        old = (datetime.now(UTC) - timedelta(days=60)).isoformat()

        async def _age() -> None:
            db = await _connect_db(paa_home)
            try:
                await db.execute(
                    "UPDATE hot_serving_active_facts SET last_queried_at = ?", (old,)
                )
            finally:
                await db.close()

        asyncio.run(_age())
        return old

    def _fact_row(self, paa_home: Path) -> Any:
        async def _row() -> Any:
            db = await _connect_db(paa_home)
            try:
                return await db.fetch_one(
                    "SELECT use_count, last_queried_at FROM hot_serving_active_facts LIMIT 1"
                )
            finally:
                await db.close()

        return asyncio.run(_row())

    def test_facts_command_touches_returned_facts(self, paa_home: Path) -> None:
        asyncio.run(_seed_entity_fact(paa_home, "Acme Corp", "status", "active"))
        old = self._age_facts(paa_home)

        result = _invoke(["facts", "Acme Corp"])

        assert result.exit_code == 0, result.output
        row = self._fact_row(paa_home)
        assert row is not None
        assert row["use_count"] == 1
        assert row["last_queried_at"] > old

    def test_search_command_touches_returned_facts(self, paa_home: Path) -> None:
        asyncio.run(_seed_entity_fact(paa_home, "Acme Corp", "owner", "Ada Lovelace"))
        old = self._age_facts(paa_home)

        result = _invoke(["search", "Ada"])

        assert result.exit_code == 0, result.output
        row = self._fact_row(paa_home)
        assert row is not None
        assert row["use_count"] == 1
        assert row["last_queried_at"] > old

    def test_touch_failure_does_not_fail_the_command(
        self, paa_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from paa.memory.decay import DecaySweeper

        async def _boom(self: Any, ids: Any, **kw: Any) -> None:
            raise RuntimeError("db locked")

        monkeypatch.setattr(DecaySweeper, "touch_many", _boom)
        asyncio.run(_seed_entity_fact(paa_home, "Acme Corp", "status", "active"))

        result = _invoke(["facts", "Acme Corp"])

        assert result.exit_code == 0, result.output
        assert "Acme Corp" in result.stdout

    def test_empty_search_touches_nothing(self, paa_home: Path) -> None:
        """An empty CLI search performs no touch."""
        asyncio.run(_seed_entity_fact(paa_home, "Acme Corp", "owner", "Ada Lovelace"))
        result = _invoke(["search", "zzz-no-such-term-zzz"])
        assert result.exit_code == 0, result.output
        assert "no matches" in result.stdout
        row = self._fact_row(paa_home)
        assert row is not None
        assert row["use_count"] == 0

    def test_failed_search_touches_nothing(self, paa_home: Path) -> None:
        """A refused NUL search exits 1 and touches nothing."""
        asyncio.run(_seed_entity_fact(paa_home, "Acme Corp", "owner", "Ada Lovelace"))
        result = _invoke(["search", "x\x00y"])
        assert result.exit_code == 1, result.output
        row = self._fact_row(paa_home)
        assert row is not None
        assert row["use_count"] == 0
