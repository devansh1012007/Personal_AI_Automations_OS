"""Tests for the control-plane REST router, WS stream, CLI dispatch & discovery."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from paa.api import create_app
from paa.core.types import EventType
from paa.ledger.events import LedgerEvent
from paa.runtime import Runtime


def _unauth_client(runtime: Runtime) -> TestClient:
    return TestClient(create_app(runtime))


class TestControlPlaneAuth:
    @pytest.mark.parametrize(
        "path",
        [
            "/control-plane/status",
            "/control-plane/dashboard",
            "/chat/sessions",
            "/workspace/files",
            "/skills/catalog",
        ],
    )
    def test_rest_get_routes_require_bearer_token(self, runtime: Runtime, path: str) -> None:
        with _unauth_client(runtime) as client:
            resp = client.get(path)
            assert resp.status_code == 401

    def test_cli_dispatch_requires_bearer_token(self, runtime: Runtime) -> None:
        with _unauth_client(runtime) as client:
            resp = client.post("/cli/dispatch", json={"argv": ["version"]})
            assert resp.status_code == 401

    def test_ws_rejects_unauthenticated_with_4401(self, runtime: Runtime) -> None:
        with (
            _unauth_client(runtime) as client,
            pytest.raises(WebSocketDisconnect) as exc_info,
            client.websocket_connect("/ws/control-plane"),
        ):
            pass
        assert exc_info.value.code == 4401

    def test_ws_rejects_wrong_token_with_4401(self, runtime: Runtime) -> None:
        with (
            _unauth_client(runtime) as client,
            pytest.raises(WebSocketDisconnect) as exc_info,
            client.websocket_connect("/ws/control-plane?token=wrong-token"),
        ):
            pass
        assert exc_info.value.code == 4401


class TestControlPlaneWebSocket:
    def test_ws_ping_pong_with_header_auth(self, runtime: Runtime) -> None:
        app = create_app(runtime)
        token = str(app.state.api_token)
        with (
            TestClient(app) as client,
            client.websocket_connect(
                "/ws/control-plane",
                headers={"Authorization": f"Bearer {token}"},
            ) as ws,
        ):
            ws.send_text(json.dumps({"type": "ping"}))
            msg = ws.receive_json()
            assert msg == {"type": "pong"}

    async def test_ws_since_seq_replays_events(self, runtime: Runtime) -> None:
        cid = uuid.uuid4()
        ev1 = await runtime.ledger.append(
            LedgerEvent.create(
                cid,
                EventType.TASK_REQUESTED,
                agent_role="operator",
                payload={"goal": "replay test one"},
            )
        )
        ev2 = await runtime.ledger.append(
            LedgerEvent.create(
                cid,
                EventType.TASK_STEERING_MESSAGE,
                agent_role="planner",
                attempt=0,
                payload={"v": 1, "target": "planner", "content": "keep going"},
            )
        )
        assert ev1.sequence_id is not None
        assert ev2.sequence_id is not None

        app = create_app(runtime)
        token = str(app.state.api_token)
        with (
            TestClient(app) as client,
            client.websocket_connect(
                f"/ws/control-plane?since_seq={ev1.sequence_id}&token={token}"
            ) as ws,
        ):
            replayed = ws.receive_json()
            assert replayed["type"] == "ledger.event"
            assert replayed["sequence_id"] == ev2.sequence_id
            assert replayed["correlation_id"] == str(cid)
            assert replayed["event_type"] == EventType.TASK_STEERING_MESSAGE.value
            ws.send_text(json.dumps({"type": "ping"}))
            assert ws.receive_json() == {"type": "pong"}


class TestControlPlaneStatusAndDashboard:
    def test_status_returns_chrome_metadata(self, client: TestClient) -> None:
        resp = client.get("/control-plane/status")
        assert resp.status_code == 200
        data: dict[str, Any] = resp.json()
        assert data["app_name"] == "PAA OS"
        assert data["connection_status"] == "connected"
        assert "version" in data
        assert "project_name" in data
        assert "repo_root" in data
        assert data["active_model"] == "echo"
        assert data["active_provider"] == "echo"
        assert data["permission_policy"] == "AUTO"
        assert data["context_tokens_limit"] > 0
        assert isinstance(data["pending_gates_count"], int)
        assert isinstance(data["active_tasks_count"], int)

    async def test_dashboard_includes_tasks_and_open_gates(
        self, client: TestClient, runtime: Runtime
    ) -> None:
        resp_create = client.post(
            "/tasks",
            json={"goal": "audit control plane", "pending_approval": True},
        )
        assert resp_create.status_code == 201
        cid = resp_create.json()["correlation_id"]

        resp = client.get("/control-plane/dashboard")
        assert resp.status_code == 200
        data: dict[str, Any] = resp.json()
        assert data["total_tasks"] >= 1
        assert data["active_tasks_count"] >= 1
        assert data["pending_gates_count"] >= 1
        matching = [t for t in data["tasks"] if t["task_id"] == cid]
        assert len(matching) == 1
        assert matching[0]["goal"] == "audit control plane"
        assert matching[0]["phase"] == "AWAITING_HUMAN"
        assert isinstance(matching[0]["pending_questions"], list)
        assert runtime.ledger is not None


class TestCliDispatch:
    @pytest.mark.parametrize(
        "argv",
        [
            ["chat"],
            ["serve"],
            ["tui"],
            ["dashboard"],
            ["mcp", "serve"],
            ["init", "--interactive"],
            ["status", "--help-interactive"],
        ],
    )
    def test_blocks_interactive_commands(self, client: TestClient, argv: list[str]) -> None:
        resp = client.post("/cli/dispatch", json={"argv": argv})
        assert resp.status_code == 400
        assert "not allowed" in resp.json()["detail"].lower()

    def test_executes_safe_version_command(self, client: TestClient) -> None:
        resp = client.post("/cli/dispatch", json={"argv": ["version"], "timeout_seconds": 15.0})
        assert resp.status_code == 200
        data: dict[str, Any] = resp.json()
        assert data["argv"] == ["version"]
        assert data["exit_code"] == 0
        assert "paa" in data["stdout"].lower()
        assert data["truncated"] is False
        assert data["duration_ms"] >= 0.0


class TestWorkspaceFilesAndSkillsCatalog:
    def test_workspace_files_filters_and_skips_noise(
        self, client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ws_root = tmp_path / "ws"
        ws_root.mkdir()
        (ws_root / "alpha.py").write_text("print('hi')\n", encoding="utf-8")
        (ws_root / "beta.txt").write_text("hello\n", encoding="utf-8")
        git_dir = ws_root / ".git"
        git_dir.mkdir()
        (git_dir / "config").write_text("secret\n", encoding="utf-8")
        cache_dir = ws_root / "__pycache__"
        cache_dir.mkdir()
        (cache_dir / "alpha.cpython-312.pyc").write_bytes(b"\x00")
        monkeypatch.setenv("PAA_WORKSPACE", str(ws_root))

        resp = client.get("/workspace/files", params={"limit": 50})
        assert resp.status_code == 200
        data = resp.json()
        paths = [entry["path"] for entry in data["entries"]]
        assert "alpha.py" in paths
        assert "beta.txt" in paths
        assert all(".git" not in p for p in paths)
        assert all("__pycache__" not in p for p in paths)

        filtered = client.get("/workspace/files", params={"q": "alpha", "limit": 50})
        assert filtered.status_code == 200
        assert [e["path"] for e in filtered.json()["entries"]] == ["alpha.py"]

    def test_skills_catalog_discovers_workspace_skill_md(
        self, client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ws_root = tmp_path / "ws_skills"
        skill_dir = ws_root / ".claude" / "skills" / "demo-skill"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            "---\nname: demo-skill\ndescription: A demo skill for testing\n---\n",
            encoding="utf-8",
        )
        monkeypatch.setenv("PAA_WORKSPACE", str(ws_root))

        resp = client.get("/skills/catalog")
        assert resp.status_code == 200
        skills = resp.json()["skills"]
        match = [s for s in skills if s["name"] == "demo-skill"]
        assert len(match) == 1
        assert match[0]["description"] == "A demo skill for testing"


class TestChatSessionsRest:
    def test_create_list_detail_and_turn(self, client: TestClient) -> None:
        created = client.post("/chat/sessions", json={"scope": "personal", "name": "Control test"})
        assert created.status_code == 201
        session = created.json()
        sid = session["session_id"]
        assert session["name"] == "Control test"
        assert session["status"] == "active"

        listed = client.get("/chat/sessions")
        assert listed.status_code == 200
        ids = [s["session_id"] for s in listed.json()]
        assert sid in ids

        detail = client.get(f"/chat/sessions/{sid}")
        assert detail.status_code == 200
        assert detail.json()["session"]["session_id"] == sid
        assert len(detail.json()["events"]) >= 1

        turn = client.post(
            f"/chat/sessions/{sid}/turns",
            json={"message": "hello control plane"},
        )
        assert turn.status_code == 200
        turn_data = turn.json()
        assert turn_data["session_id"] == sid
        assert turn_data["status"] == "completed"
        assert isinstance(turn_data["reply"], str)
