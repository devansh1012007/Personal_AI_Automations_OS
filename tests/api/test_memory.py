"""Memory API routes — facts, search, signals, drain.

Reversal check: every route returns 200/202 with shaped JSON here, and would
return 404 without the four routes registered in ``src/paa/api/app.py``.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

    from paa.runtime import Runtime

pytestmark = pytest.mark.requires_api

ENTITY_ID = str(uuid4())
OTHER_ENTITY = str(uuid4())


def _iso() -> str:
    return datetime.now(UTC).isoformat()


def _tz_now() -> datetime:
    """A tz-aware now — the head projection's cursor stamps are datetimes."""
    return datetime.now(UTC)


async def _seed_fact(
    runtime: Runtime,
    *,
    entity_id: str,
    predicate: str,
    object_value: str,
    fact_id: str | None = None,
    domain: str = "semantic",
) -> str:
    """Insert one entity + one fact row into the hot-serving tables."""
    fact_id = fact_id or str(uuid4())
    now = _iso()
    await runtime.db.execute(
        "INSERT INTO hot_serving_entity_index "
        "(id, class, canonical_name, aliases, attributes, created_at, updated_at) "
        "VALUES (?, 'concept', ?, '[]', '{}', ?, ?) "
        "ON CONFLICT(id) DO NOTHING",
        (entity_id, entity_id, now, now),
    )
    await runtime.db.execute(
        "INSERT INTO hot_serving_active_facts "
        "(id, entity_id, predicate, object_value, memory_domain, memory_scope, "
        "initial_confidence, importance, use_count, provenance, embedding_status, "
        "created_at, last_queried_at) "
        "VALUES (?, ?, ?, ?, ?, 'global', 1.0, 0.5, 0, '{}', 'pending', ?, ?)",
        (fact_id, entity_id, predicate, object_value, domain, now, now),
    )
    return fact_id


async def _seed_signal(
    runtime: Runtime,
    *,
    channel: str = "test",
    sync_status: str = "unprocessed",
    payload: dict[str, Any] | None = None,
    external_id: str | None = None,
    processed_at: str | None = None,
    error_detail: str | None = None,
) -> str:
    """Insert one cold-lake signal row (inline payload, no CAS).

    ``processed_at`` and ``error_detail`` default to NULL so existing callers
    (which seed unprocessed signals) keep their current shape; pass concrete
    values to seed a processed/failed signal and assert its round-trip.
    """
    signal_id = str(uuid4())
    now = _iso()
    raw = json.dumps(payload or {"k": "v"})
    await runtime.db.execute(
        "INSERT INTO cold_lake_signals "
        "(id, received_at, channel, external_id, raw_payload, content_hash, "
        "blob_uri, sync_status, processed_at, error_detail) "
        "VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)",
        (
            signal_id,
            now,
            channel,
            external_id,
            raw,
            sha256(raw.encode()).hexdigest(),
            sync_status,
            processed_at,
            error_detail,
        ),
    )
    return signal_id


FACT_FIELDS = {
    "id",
    "entity_id",
    "predicate",
    "object_value",
    "confidence",
    "domain",
    "source_signal_id",
}
SIGNAL_FIELDS = {
    "id",
    "channel",
    "external_id",
    "sync_status",
    "received_at",
    "processed_at",
    "error_detail",
}
REPORT_FIELDS = {
    "claimed",
    "processed",
    "ignored",
    "malformed",
    "quarantined",
    "errors",
    "facts_written",
}


class TestFacts:
    async def test_facts_returns_shaped_list(self, client: TestClient, runtime: Runtime) -> None:
        await _seed_fact(runtime, entity_id=ENTITY_ID, predicate="knows", object_value="Bob")
        await _seed_fact(runtime, entity_id=ENTITY_ID, predicate="works_at", object_value="Acme")
        await _seed_fact(runtime, entity_id=OTHER_ENTITY, predicate="knows", object_value="Ann")

        resp = client.get("/memory/facts", params={"entity": ENTITY_ID})
        assert resp.status_code == 200
        body = resp.json()
        assert isinstance(body, list)
        assert len(body) == 2
        for fact in body:
            assert set(fact) == FACT_FIELDS
            assert fact["entity_id"] == ENTITY_ID
        assert {f["predicate"] for f in body} == {"knows", "works_at"}

    async def test_facts_empty_when_no_match(self, client: TestClient) -> None:
        resp = client.get("/memory/facts", params={"entity": str(uuid4())})
        assert resp.status_code == 200
        assert resp.json() == []

    async def test_facts_without_entity_returns_all(
        self, client: TestClient, runtime: Runtime
    ) -> None:
        await _seed_fact(runtime, entity_id=ENTITY_ID, predicate="p", object_value="v")
        resp = client.get("/memory/facts")
        assert resp.status_code == 200
        assert len(resp.json()) >= 1


class TestSearch:
    async def test_search_returns_matching_facts(
        self, client: TestClient, runtime: Runtime
    ) -> None:
        await _seed_fact(
            runtime,
            entity_id=ENTITY_ID,
            predicate="likes",
            object_value="dark chocolate",
        )

        resp = client.get("/memory/search", params={"q": "chocolate"})
        assert resp.status_code == 200
        body = resp.json()
        assert isinstance(body, list)
        assert len(body) >= 1
        assert any(f["object_value"] == "dark chocolate" for f in body)

    async def test_search_empty_when_none_match(
        self, client: TestClient, runtime: Runtime
    ) -> None:
        await _seed_fact(
            runtime,
            entity_id=ENTITY_ID,
            predicate="likes",
            object_value="dark chocolate",
        )

        resp = client.get("/memory/search", params={"q": "zzznothingzzz"})
        assert resp.status_code == 200
        assert resp.json() == []

    async def test_search_empty_term_returns_empty(self, client: TestClient) -> None:
        resp = client.get("/memory/search", params={"q": ""})
        assert resp.status_code == 200
        assert resp.json() == []

    async def test_search_missing_query_is_rejected(self, client: TestClient) -> None:
        assert client.get("/memory/search").status_code == 422


class TestSignals:
    async def test_signals_list_includes_sync_status(
        self, client: TestClient, runtime: Runtime
    ) -> None:
        await _seed_signal(runtime, sync_status="processed")
        await _seed_signal(runtime, sync_status="unprocessed")

        resp = client.get("/memory/signals")
        assert resp.status_code == 200
        body = resp.json()
        assert isinstance(body, list)
        assert len(body) >= 2
        for signal in body:
            assert set(signal) == SIGNAL_FIELDS
            assert "sync_status" in signal

    async def test_signals_status_filter(self, client: TestClient, runtime: Runtime) -> None:
        await _seed_signal(runtime, sync_status="processed")
        await _seed_signal(runtime, sync_status="unprocessed")
        await _seed_signal(runtime, sync_status="processing")

        resp = client.get("/memory/signals", params={"status": "processed"})
        assert resp.status_code == 200
        body = resp.json()
        assert len(body) == 1
        assert body[0]["sync_status"] == "processed"

    async def test_signals_invalid_status_returns_400(
        self, client: TestClient, runtime: Runtime
    ) -> None:
        """An unknown sync_status is rejected with HTTP 400, not a 500."""
        resp = client.get("/memory/signals", params={"status": "bogus-status"})
        assert resp.status_code == 400, resp.text

    async def test_signals_processed_at_and_error_detail_round_trip(
        self, client: TestClient, runtime: Runtime
    ) -> None:
        """A processed signal's processed_at and error_detail round-trip non-null.

        Seeds a signal with a concrete processed_at timestamp and error_detail
        string, then asserts both come back through GET /memory/signals exactly
        as stored (not NULL). Reversal: without the route populating
        processed_at/error_detail from the row, these would be null.
        """
        processed_at = "2026-01-15T09:30:00+00:00"
        error_detail = "provider returned 429; retry scheduled"
        signal_id = await _seed_signal(
            runtime,
            sync_status="processed",
            processed_at=processed_at,
            error_detail=error_detail,
        )

        resp = client.get("/memory/signals")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert isinstance(body, list)
        ids = {s["id"] for s in body}
        assert signal_id in ids, f"seeded signal not in response: {ids}"
        returned = next(s for s in body if s["id"] == signal_id)
        assert returned["processed_at"] == processed_at
        assert returned["error_detail"] == error_detail
        assert returned["processed_at"] is not None
        assert returned["error_detail"] is not None


class TestDrain:
    async def test_drain_returns_batch_report(self, client: TestClient, runtime: Runtime) -> None:
        await _seed_signal(
            runtime,
            sync_status="unprocessed",
            payload={"facts": [{"subject": "Alpha", "predicate": "status", "object": "live"}]},
        )

        resp = client.post("/memory/drain")
        assert resp.status_code == 200
        body = resp.json()
        assert set(body) == REPORT_FIELDS
        assert body["claimed"] >= 1
        assert body["facts_written"] >= 1
        assert body["claimed"] == (
            body["processed"]
            + body["ignored"]
            + body["malformed"]
            + body["quarantined"]
            + body["errors"]
        )

    async def test_drain_no_unprocessed_returns_zeros(self, client: TestClient) -> None:
        resp = client.post("/memory/drain")
        assert resp.status_code == 200
        body = resp.json()
        assert set(body) == REPORT_FIELDS
        assert body["claimed"] == 0
        assert body["facts_written"] == 0

    async def test_drain_also_indexes_pending_embeddings(
        self, client: TestClient, runtime: Runtime
    ) -> None:
        """C02: POST /memory/drain drains pending embeddings after run_batch.

        Reversal: without the drain call the seeded pending fact stays
        pending.
        """
        from paa.memory.facts import FactRepository

        fact_id = await _seed_fact(
            runtime, entity_id=ENTITY_ID, predicate="likes", object_value="espresso"
        )

        class _RecordingSink:
            async def enqueue(self, facts: Any) -> list[str]:
                return [f.id for f in facts]

        runtime.memory_creator._sink = _RecordingSink()

        resp = client.post("/memory/drain")
        assert resp.status_code == 200, resp.text
        pending = await FactRepository(runtime.db).pending_embeddings()
        assert fact_id not in [f.id for f in pending]
        status = await runtime.db.fetch_value(
            "SELECT embedding_status FROM hot_serving_active_facts WHERE id = ?",
            (fact_id,),
        )
        assert status == "indexed"

    async def test_drain_failure_isolated_when_mark_embedded_raises(
        self, client: TestClient, runtime: Runtime, monkeypatch: Any
    ) -> None:
        """P2-8 (R-W1-05): a ``mark_embedded`` DB failure does not fail the drain report.

        Seeds a pending fact, attaches a recording sink, then makes
        ``FactRepository.mark_embedded`` raise. The route must still return
        200 with the batch report (the drain except block is the only
        thing standing between a vector hiccup and a 500).
        """
        fact_id = await _seed_fact(
            runtime, entity_id=OTHER_ENTITY, predicate="likes", object_value="decaf"
        )
        assert fact_id

        class _RecordingSink:
            async def enqueue(self, facts: Any) -> list[str]:
                return [f.id for f in facts]

        runtime.memory_creator._sink = _RecordingSink()

        from paa.memory.facts import FactRepository

        async def _boom(self: Any, ids: Any, **kw: Any) -> None:
            raise RuntimeError("db locked")

        monkeypatch.setattr(FactRepository, "mark_embedded", _boom)
        resp = client.post("/memory/drain")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert set(body) == REPORT_FIELDS

    async def test_drain_uses_llm_creator_when_extraction_model_set(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """POST /memory/drain consumes runtime.memory_creator when extraction_model
        is set, so the LLM extractor writes llm-provenance facts (confidence 0.70).

        Reversal: reverting the route to MemoryCreator(runtime.db) yields the
        rule-based extractor (confidence 0.95) and zero facts for a payload with
        no rule-extractable triples, so this test fails without the fix.
        """
        from fastapi.testclient import TestClient

        from paa.api import create_app
        from paa.config import PermissionMode, Settings, reset_settings_cache
        from paa.runtime import Runtime

        home = tmp_path / "paa_home"
        home.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv("PAA_HOME", str(home))
        monkeypatch.setenv("PAA_MEMORY__EXTRACTION_MODEL", "echo-llm")
        monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "echo")
        monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
        monkeypatch.setenv("PAA_POLICY__MODE", "AUTO")
        monkeypatch.setenv("PAA_SANDBOX__BACKEND", "subprocess")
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

        settings = Settings(home=home)
        settings.policy.mode = PermissionMode.AUTO
        settings.sandbox.backend = "subprocess"
        rt = await Runtime.build(
            settings,
            model_adapter=TripleModel(),
            run_recovery=False,
            enable_optional_backends=False,
        )
        try:
            await rt.db.execute(
                "INSERT INTO cold_lake_signals "
                "(id, received_at, channel, external_id, raw_payload, content_hash, "
                "blob_uri, sync_status, processed_at, error_detail) "
                "VALUES (?, ?, ?, ?, ?, ?, NULL, 'unprocessed', NULL, NULL)",
                (
                    str(uuid4()),
                    _iso(),
                    "test",
                    None,
                    json.dumps({"k": "v"}),
                    sha256(json.dumps({"k": "v"}).encode()).hexdigest(),
                ),
            )

            app = create_app(rt)
            with TestClient(
                app, headers={"Authorization": f"Bearer {app.state.api_token}"}
            ) as client:
                resp = client.post("/memory/drain")
                assert resp.status_code == 200, resp.text
                body = resp.json()
                assert body["claimed"] >= 1
                assert body["facts_written"] >= 1

            rows = await rt.db.fetch_all(
                "SELECT initial_confidence FROM hot_serving_active_facts "
                "WHERE object_value = 'live'"
            )
            assert rows, "no facts written — LLM creator not consulted"
            assert all(r["initial_confidence"] == 0.70 for r in rows), rows
        finally:
            await rt.close()
            reset_settings_cache()


class TestBackpressure:
    async def test_429_under_queue_overload(self, runtime_full: Runtime) -> None:
        from fastapi.testclient import TestClient

        from paa.api import create_app
        from paa.storage.queue.base import StreamName

        assert runtime_full.queue is not None
        app = create_app(runtime_full)
        for _ in range(60):
            await runtime_full.queue.enqueue(StreamName.ORCHESTRATOR_CORE, {"k": "v"})
        with TestClient(
            app, headers={"Authorization": f"Bearer {app.state.api_token}"}
        ) as client:
            resp = client.get("/memory/facts", params={"entity": ENTITY_ID})
            assert resp.status_code == 429


class TestRecallTouch:
    """C03/T04: the fact/search endpoints advance retention clocks.

    Reversal: removing the touch calls from ``list_facts``/``search_facts``
    leaves use_count at 0, so the first two tests fail without the fix.
    """

    async def test_facts_endpoint_touches_returned_facts(
        self, client: TestClient, runtime: Runtime
    ) -> None:
        from datetime import timedelta

        fact_id = await _seed_fact(
            runtime, entity_id=ENTITY_ID, predicate="knows", object_value="Bob"
        )
        old = (datetime.now(UTC) - timedelta(days=60)).isoformat()
        await runtime.db.execute(
            "UPDATE hot_serving_active_facts SET last_queried_at = ? WHERE id = ?",
            (old, fact_id),
        )

        resp = client.get("/memory/facts", params={"entity": ENTITY_ID})

        assert resp.status_code == 200
        row = await runtime.db.fetch_one(
            "SELECT use_count, last_queried_at FROM hot_serving_active_facts WHERE id = ?",
            (fact_id,),
        )
        assert row is not None
        assert row["use_count"] == 1
        assert row["last_queried_at"] > old

    async def test_search_endpoint_touches_returned_facts(
        self, client: TestClient, runtime: Runtime
    ) -> None:
        fact_id = await _seed_fact(
            runtime,
            entity_id=ENTITY_ID,
            predicate="likes",
            object_value="dark chocolate",
        )

        resp = client.get("/memory/search", params={"q": "chocolate"})

        assert resp.status_code == 200
        use_count = await runtime.db.fetch_value(
            "SELECT use_count FROM hot_serving_active_facts WHERE id = ?",
            (fact_id,),
        )
        assert use_count == 1

    async def test_touch_failure_does_not_fail_the_endpoint(
        self, client: TestClient, runtime: Runtime, monkeypatch: Any
    ) -> None:
        from paa.memory.decay import DecaySweeper

        async def _boom(self: Any, ids: Any, **kw: Any) -> None:
            raise RuntimeError("db locked")

        monkeypatch.setattr(DecaySweeper, "touch_many", _boom)
        await _seed_fact(
            runtime, entity_id=ENTITY_ID, predicate="knows", object_value="Bob"
        )

        resp = client.get("/memory/facts", params={"entity": ENTITY_ID})

        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    async def test_search_400_touches_nothing(
        self, client: TestClient, runtime: Runtime
    ) -> None:
        """A NUL query is refused with 400 before any touch (failed recall)."""
        fact_id = await _seed_fact(
            runtime, entity_id=ENTITY_ID, predicate="likes", object_value="dark chocolate"
        )
        resp = client.get("/memory/search", params={"q": "x\x00y"})
        assert resp.status_code == 400
        use_count = await runtime.db.fetch_value(
            "SELECT use_count FROM hot_serving_active_facts WHERE id = ?", (fact_id,)
        )
        assert use_count == 0

    async def test_facts_429_touches_nothing(
        self, client: TestClient, runtime: Runtime, monkeypatch: Any
    ) -> None:
        """A backpressured (429) facts read touches nothing."""
        import paa.api.app as app_mod

        async def _never_admit(rt: Any, *, essential: bool) -> bool:
            return False

        monkeypatch.setattr(app_mod, "_admit", _never_admit)
        fact_id = await _seed_fact(
            runtime, entity_id=ENTITY_ID, predicate="knows", object_value="Bob"
        )
        resp = client.get("/memory/facts", params={"entity": ENTITY_ID})
        assert resp.status_code == 429
        use_count = await runtime.db.fetch_value(
            "SELECT use_count FROM hot_serving_active_facts WHERE id = ?", (fact_id,)
        )
        assert use_count == 0

    async def test_empty_search_touches_nothing(
        self, client: TestClient, runtime: Runtime
    ) -> None:
        """An empty search result performs no touch."""
        fact_id = await _seed_fact(
            runtime, entity_id=ENTITY_ID, predicate="likes", object_value="dark chocolate"
        )
        resp = client.get("/memory/search", params={"q": "zzz-no-such-term-zzz"})
        assert resp.status_code == 200
        assert resp.json() == []
        use_count = await runtime.db.fetch_value(
            "SELECT use_count FROM hot_serving_active_facts WHERE id = ?", (fact_id,)
        )
        assert use_count == 0


class TestHealthOpenTasksArePaged:
    """/health sums every page of the ledger's keyset cursor, so the
    open-lineage count is exact above the store's page size — the old
    one-shot read silently capped the panel at 10 000.
    """

    async def test_open_tasks_pages_past_a_full_page(
        self, runtime: Runtime, monkeypatch: Any
    ) -> None:
        from types import SimpleNamespace

        from fastapi.testclient import TestClient

        from paa.api import create_app

        async def paged(
            *, limit: int, after: Any = None, newest_first: bool = False
        ) -> list[Any]:
            count = limit if after is None else 2
            return [
                SimpleNamespace(updated_at=_tz_now(), correlation_id=uuid4())
                for _ in range(count)
            ]

        monkeypatch.setattr(runtime.ledger, "open_correlations", paged)
        app = create_app(runtime)
        with TestClient(
            app, headers={"Authorization": f"Bearer {app.state.api_token}"}
        ) as client:
            resp = client.get("/health")
            assert resp.status_code == 200, resp.text
            # One full page plus the two-row tail: the pages are summed, not capped.
            assert resp.json()["open_tasks"] == 10_002


class _LimitRecordingCreator:
    """Stands in for the MemoryCreator and records the limit the route passed."""

    def __init__(self) -> None:
        self.limits: list[int] = []

    async def run_batch(self, limit: int = 25) -> Any:
        self.limits.append(limit)
        return _ZeroBatchReport()

    async def drain_pending_embeddings(self) -> None:
        return None


class _ZeroBatchReport:
    """The batch report shape BatchReportView folds, with nothing in it."""

    def summary(self) -> dict[str, int]:
        return {
            "claimed": 0,
            "processed": 0,
            "ignored": 0,
            "malformed": 0,
            "quarantined": 0,
            "errors": 0,
            "facts_written": 0,
        }


class TestDrainLimitIsClamped:
    """POST /memory/drain clamps the query param server-side.

    The substrate does no range validation either: on SQLite ``LIMIT -1``
    means *unbounded*, so a negative or huge limit claims the whole
    unprocessed backlog in one request — against the endpoint's one-batch
    semantics, with no visibility timeout on its claim.
    """

    async def test_a_negative_limit_clamps_to_one_not_unbounded(
        self, client: TestClient, runtime: Runtime
    ) -> None:
        recorder = _LimitRecordingCreator()
        runtime.memory_creator = recorder
        resp = client.post("/memory/drain", params={"limit": -5})
        assert resp.status_code == 200, resp.text
        assert set(resp.json()) == REPORT_FIELDS
        assert recorder.limits == [1]

    async def test_an_oversized_limit_is_capped_at_500(
        self, client: TestClient, runtime: Runtime
    ) -> None:
        recorder = _LimitRecordingCreator()
        runtime.memory_creator = recorder
        resp = client.post("/memory/drain", params={"limit": 100_000})
        assert resp.status_code == 200, resp.text
        assert recorder.limits == [500]
