"""The ingestion API — endpoints, the human-gate flow, and signal dedup."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

pytestmark = pytest.mark.requires_api


class TestHealth:
    async def test_open_task_count_excludes_chat_audit_lineages(
        self, client: TestClient, runtime: Any
    ) -> None:
        import uuid

        from paa.core.types import EventType
        from paa.ledger.events import LedgerEvent

        cid = uuid.uuid4()
        await runtime.ledger.append(
            LedgerEvent.create(
                cid,
                EventType.CHAT_SESSION_STARTED,
                payload={"v": 1, "session_id": str(cid), "scope": "personal"},
            )
        )

        response = client.get("/health")

        assert response.status_code == 200
        assert response.json()["open_tasks"] == 0

    def test_health_reports_ok_and_backends(self, client: TestClient) -> None:
        resp = client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert "queue" in body["backends"]


class TestTasks:
    async def test_status_does_not_expose_a_chat_session_as_a_task(
        self, client: TestClient, runtime: Any
    ) -> None:
        import uuid

        from paa.core.types import EventType
        from paa.ledger.events import LedgerEvent

        cid = uuid.uuid4()
        await runtime.ledger.append(
            LedgerEvent.create(
                cid,
                EventType.CHAT_SESSION_STARTED,
                payload={"v": 1, "session_id": str(cid), "scope": "personal"},
            )
        )

        assert client.get(f"/tasks/{cid}").status_code == 404

    async def test_gate_and_correction_reject_a_chat_audit_lineage(
        self, client: TestClient, runtime: Any
    ) -> None:
        import uuid

        from paa.core.types import EventType
        from paa.ledger.events import LedgerEvent

        cid = uuid.uuid4()
        await runtime.ledger.append(
            LedgerEvent.create(
                cid,
                EventType.CHAT_SESSION_STARTED,
                payload={"v": 1, "session_id": str(cid), "scope": "personal"},
            )
        )

        gate = client.post(
            f"/tasks/{cid}/gate",
            json={"approved": True, "approver": {"kind": "os-user", "id": "ci"}},
        )
        correction = client.post(
            f"/tasks/{cid}/correction", json={"correction": "this is not a task"}
        )

        assert gate.status_code == 404
        assert correction.status_code == 404

    def test_submit_and_run_reaches_committed(self, client: TestClient) -> None:
        resp = client.post("/tasks", json={"goal": "summarise the notes", "run": True})
        assert resp.status_code == 201
        body = resp.json()
        assert body["phase"] == "COMMITTED"
        assert not body["queued"]

    def test_submit_without_run_is_queued(self, client: TestClient) -> None:
        resp = client.post("/tasks", json={"goal": "later task", "run": False})
        assert resp.status_code == 201
        assert resp.json()["queued"] is True

    def test_status_round_trip(self, client: TestClient) -> None:
        cid = client.post("/tasks", json={"goal": "do a thing", "run": True}).json()[
            "correlation_id"
        ]
        resp = client.get(f"/tasks/{cid}")
        assert resp.status_code == 200
        assert resp.json()["is_terminal"] is True

    def test_status_unknown_task_404(self, client: TestClient) -> None:
        import uuid

        resp = client.get(f"/tasks/{uuid.uuid4()}")
        assert resp.status_code == 404

    def test_invalid_correlation_id_400(self, client: TestClient) -> None:
        assert client.get("/tasks/not-a-uuid").status_code == 400

    def test_empty_goal_rejected(self, client: TestClient) -> None:
        assert client.post("/tasks", json={"goal": ""}).status_code == 422


class TestLedger:
    def test_ledger_returns_event_chain(self, client: TestClient) -> None:
        cid = client.post("/tasks", json={"goal": "trace me", "run": True}).json()[
            "correlation_id"
        ]
        resp = client.get(f"/ledger/{cid}")
        assert resp.status_code == 200
        events = resp.json()
        types = [e["event_type"] for e in events]
        assert "TASK_REQUESTED" in types
        assert "MUTATION_COMMITTED" in types

    def test_ledger_unknown_404(self, client: TestClient) -> None:
        import uuid

        assert client.get(f"/ledger/{uuid.uuid4()}").status_code == 404


class TestHumanGate:
    def test_clearing_a_non_gated_task_conflicts(self, client: TestClient) -> None:
        cid = client.post("/tasks", json={"goal": "x", "run": True}).json()["correlation_id"]
        resp = client.post(
            f"/tasks/{cid}/gate",
            json={"approved": True, "approver": {"kind": "user", "id": "t"}},
        )
        # A committed task is not awaiting attestation -> 409.
        assert resp.status_code == 409

    @pytest.mark.parametrize("approver", [None, {"kind": "user", "id": "  "}])
    def test_gate_requires_an_asserted_approver(
        self, client: TestClient, approver: dict[str, str] | None
    ) -> None:
        body: dict[str, object] = {"approved": True}
        if approver is not None:
            body["approver"] = approver
        resp = client.post("/tasks/00000000-0000-0000-0000-000000000000/gate", json=body)
        assert resp.status_code == 422


class TestSignalIngestion:
    def test_ingest_signal(self, client: TestClient) -> None:
        resp = client.post(
            "/signals",
            json={
                "channel": "email",
                "payload": {"facts": [{"subject": "A", "predicate": "p", "object": "v"}]},
            },
        )
        assert resp.status_code == 201
        assert resp.json()["channel"] == "email"
        assert resp.json()["duplicate"] is False

    def test_duplicate_external_id_is_deduped(self, client: TestClient) -> None:
        payload = {"channel": "telegram", "payload": {"m": 1}, "external_id": "msg-42"}
        first = client.post("/signals", json=payload)
        second = client.post("/signals", json=payload)
        assert first.status_code == 201
        assert first.json()["duplicate"] is False  # the insert winner
        assert second.json()["duplicate"] is True  # idempotent on (channel, external_id)
        assert first.json()["signal_id"] == second.json()["signal_id"]

    async def test_concurrent_deliveries_split_the_duplicate_flag(
        self, runtime: Any
    ) -> None:
        """Two racing requests on one (channel, external_id) — #292.

        The contract under the race: exactly one response says
        ``duplicate=false`` (the insert winner) and one says ``duplicate=true``
        (the redelivery that lost), both name the same signal id, and the row
        count stays one. The flag is built from the atomic insert-vs-incumbent
        outcome ``record`` reports — a pre-read would let both requests see
        "no row yet" and both answer false, over-counting accepted signals
        exactly during retry bursts.
        """
        import asyncio

        import httpx

        from paa.api import create_app

        app = create_app(runtime)
        headers = {"Authorization": f"Bearer {app.state.api_token}"}
        payload = {"channel": "telegram", "payload": {"m": 1}, "external_id": "race-42"}
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
            headers=headers,
        ) as async_client:
            first, second = await asyncio.gather(
                async_client.post("/signals", json=payload),
                async_client.post("/signals", json=payload),
            )

        assert first.status_code == second.status_code == 201
        first_body, second_body = first.json(), second.json()
        assert sorted((first_body["duplicate"], second_body["duplicate"])) == [False, True]
        assert first_body["signal_id"] == second_body["signal_id"]
        # Storage stayed idempotent under the race: one row, not two.
        assert (
            await runtime.db.fetch_value("SELECT COUNT(*) FROM cold_lake_signals") == 1
        )

    def test_a_non_json_string_payload_is_a_400_not_a_500(self, client: TestClient) -> None:
        """A client error stays a client error.

        ``SignalRequest.payload`` admits a raw string; a string that does
        not parse as JSON is refused by the repository with
        ``StorageError`` — a 4xx-shaped client input failure, mapped here
        like every other one in this file (redacted detail, 400), never an
        unhandled 500.
        """
        resp = client.post("/signals", json={"channel": "email", "payload": "hello world"})
        assert resp.status_code == 400
        assert "not valid JSON" in resp.json()["detail"]

    def test_a_valid_json_string_payload_is_still_accepted(self, client: TestClient) -> None:
        resp = client.post("/signals", json={"channel": "email", "payload": '{"a": 1}'})
        assert resp.status_code == 201

    def test_the_signal_repository_is_built_once_per_app(
        self, runtime: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The blob store (and an S3 client with it) is not rebuilt per request.

        ``get_blob_store`` for an S3 cold lake opens a boto3 client and
        performs a synchronous ``_ensure_bucket()`` round trip; doing that
        per request was a blocking network call on the event loop and an
        unclosed heavyweight client, once per ingest and once per list.
        The app builds the repository once at ``create_app`` and reuses it.
        """
        from fastapi.testclient import TestClient

        from paa.api import app as app_module

        builds: list[int] = []
        real = app_module._signal_repo

        def counting(rt: Any) -> Any:
            builds.append(1)
            return real(rt)

        monkeypatch.setattr(app_module, "_signal_repo", counting)
        _app = app_module.create_app(runtime)
        with TestClient(
            _app, headers={"Authorization": f"Bearer {_app.state.api_token}"}
        ) as client:
            assert builds == [1]  # built at create_app, before any request
            client.post("/signals", json={"channel": "x", "payload": {"a": 1}})
            client.get("/memory/signals")
            client.post("/signals", json={"channel": "x", "payload": {"a": 2}})
        assert builds == [1]  # no rebuild across three requests

    def test_correction_recorded(self, client: TestClient) -> None:
        cid = client.post("/tasks", json={"goal": "x", "run": True}).json()["correlation_id"]
        resp = client.post(f"/tasks/{cid}/correction", json={"correction": "wrong output"})
        assert resp.status_code == 202


class TestCorrectionValidation:
    """``record_correction`` hand-validates the raw body (the schemas module
    is not this file's to edit): a missing, null, non-string or empty
    ``correction`` is a 422 — a coercion here would store ``"None"`` or a
    repr into the ``USER_CORRECTION`` payload the reflection engine consumes
    — and an unknown correlation id is a 404, not a 202 that journals a
    correction for a task that does not exist.
    """

    @pytest.mark.parametrize(
        "body",
        [
            {},  # missing
            {"correction": None},  # null
            {"correction": 123},  # non-string
            {"correction": ""},  # empty
            {"correction": ["wrong"]},  # a list is not a correction
        ],
    )
    def test_a_malformed_correction_is_a_422(self, client: TestClient, body: Any) -> None:
        cid = client.post("/tasks", json={"goal": "x", "run": True}).json()[
            "correlation_id"
        ]
        resp = client.post(f"/tasks/{cid}/correction", json=body)
        assert resp.status_code == 422
        assert "non-empty string" in resp.json()["detail"]

    def test_a_correction_for_an_unknown_task_is_a_404(self, client: TestClient) -> None:
        import uuid

        resp = client.post(
            f"/tasks/{uuid.uuid4()}/correction", json={"correction": "wrong output"}
        )
        assert resp.status_code == 404
