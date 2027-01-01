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

    def test_invalid_uuid_and_missing_session_errors(self, client: TestClient) -> None:
        bad_detail = client.get("/chat/sessions/not-a-uuid")
        assert bad_detail.status_code == 400

        bad_turn = client.post(
            "/chat/sessions/not-a-uuid/turns",
            json={"message": "hello"},
        )
        assert bad_turn.status_code == 400

        missing_id = str(uuid.uuid4())
        missing_detail = client.get(f"/chat/sessions/{missing_id}")
        assert missing_detail.status_code == 404

        missing_turn = client.post(
            f"/chat/sessions/{missing_id}/turns",
            json={"message": "hello"},
        )
        assert missing_turn.status_code == 404


class TestControlPlaneSecurityAndHardening:
    @pytest.mark.parametrize(
        ("argv", "expected_status"),
        [
            ([], 422),
            (["--verbose", "chat"], 400),
            (["--interactive=true"], 400),
            (["--help-interactive=1"], 400),
            (["mcp", "--transport", "stdio", "serve"], 400),
        ],
    )
    def test_cli_blocks_bypass_attempts(
        self, client: TestClient, argv: list[str], expected_status: int
    ) -> None:
        resp = client.post("/cli/dispatch", json={"argv": argv})
        assert resp.status_code == expected_status

    def test_workspace_files_excludes_symlink_escape(
        self, client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ws_root = tmp_path / "ws_sym"
        ws_root.mkdir()
        outside = tmp_path / "outside.txt"
        outside.write_text("top secret\n", encoding="utf-8")
        (ws_root / "safe.txt").write_text("ok\n", encoding="utf-8")
        (ws_root / "escape_link.txt").symlink_to(outside)
        monkeypatch.setenv("PAA_WORKSPACE", str(ws_root))

        resp = client.get("/workspace/files", params={"limit": 50})
        assert resp.status_code == 200
        paths = [entry["path"] for entry in resp.json()["entries"]]
        assert "safe.txt" in paths
        assert "escape_link.txt" not in paths

    def test_ws_fails_closed_when_api_token_empty(self, runtime: Runtime) -> None:
        app = create_app(runtime)
        app.state.api_token = ""
        with (
            TestClient(app) as client,
            pytest.raises(WebSocketDisconnect) as exc_info,
            client.websocket_connect("/ws/control-plane"),
        ):
            pass
        assert exc_info.value.code == 4401

    async def test_ws_live_push_no_duplicates(self, runtime: Runtime) -> None:
        cid = uuid.uuid4()
        ev1 = await runtime.ledger.append(
            LedgerEvent.create(
                cid,
                EventType.TASK_REQUESTED,
                agent_role="operator",
                payload={"goal": "live push baseline"},
            )
        )
        assert ev1.sequence_id is not None

        app = create_app(runtime)
        token = str(app.state.api_token)
        with (
            TestClient(app) as client,
            client.websocket_connect(
                f"/ws/control-plane?since_seq={ev1.sequence_id - 1}&token={token}"
            ) as ws,
        ):
            replayed = ws.receive_json()
            assert replayed["type"] == "ledger.event"
            assert replayed["sequence_id"] == ev1.sequence_id

            ev2 = await runtime.ledger.append(
                LedgerEvent.create(
                    cid,
                    EventType.TASK_STEERING_MESSAGE,
                    agent_role="planner",
                    attempt=0,
                    payload={"v": 1, "target": "planner", "content": "live push"},
                )
            )
            assert ev2.sequence_id is not None
            live = ws.receive_json()
            assert live["type"] == "ledger.event"
            assert live["sequence_id"] == ev2.sequence_id
            assert live["correlation_id"] == str(cid)

            ws.send_text(json.dumps({"type": "ping"}))
            assert ws.receive_json() == {"type": "pong"}

    @pytest.mark.parametrize(
        ("method", "path", "payload"),
        [
            ("GET", "/settings/schema", None),
            ("POST", "/settings/preview", {"updates": {}}),
            ("PATCH", "/settings", {"updates": {}, "persist": False}),
            ("DELETE", "/settings/chat.model", None),
            ("GET", "/providers", None),
            ("POST", "/providers", {"id": "acme"}),
            ("DELETE", "/providers/acme", None),
            ("POST", "/providers/acme/probe", None),
            ("POST", "/providers/select-model", {"provider_id": "acme", "model_id": "m"}),
        ],
    )
    def test_settings_and_provider_routes_require_bearer_token(
        self,
        runtime: Runtime,
        method: str,
        path: str,
        payload: dict[str, Any] | None,
    ) -> None:
        with _unauth_client(runtime) as client:
            if payload is not None:
                resp = client.request(method, path, json=payload)
            else:
                resp = client.request(method, path)
            assert resp.status_code == 401


class TestSettingsAndProvidersEndpoints:
    def test_settings_schema_preview_patch_and_reset(
        self,
        client: TestClient,
        runtime: Runtime,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from paa.config import reset_dotenv_cache, reset_settings_cache

        monkeypatch.chdir(tmp_path)
        reset_dotenv_cache()
        reset_settings_cache()
        try:
            schema = client.get("/settings/schema")
            assert schema.status_code == 200
            schema_data = schema.json()
            assert schema_data["total_count"] > 0
            assert len(schema_data["topics"]) > 0

            preview = client.post(
                "/settings/preview",
                json={"updates": {"chat.model": "echo-preview"}},
            )
            assert preview.status_code == 200
            assert preview.json()["valid"] is True
            assert preview.json()["diffs"][0]["new_value"] == "echo-preview"

            # Session-only patch updates runtime.settings in memory without writing .env
            session_patch = client.patch(
                "/settings",
                json={"updates": {"chat.model": "echo-session"}, "persist": False},
            )
            assert session_patch.status_code == 200
            assert session_patch.json()["persisted"] is False
            assert session_patch.json()["applied"] == ["chat.model"]
            assert runtime.settings.chat.model == "echo-session"
            assert not (tmp_path / ".env").exists()

            # Persisted patch writes .env and refreshes runtime.settings
            persist_patch = client.patch(
                "/settings",
                json={"updates": {"chat.model": "echo-persisted"}, "persist": True},
            )
            assert persist_patch.status_code == 200
            assert persist_patch.json()["persisted"] is True
            assert (tmp_path / ".env").exists()
            assert "PAA_CHAT__MODEL" in (tmp_path / ".env").read_text(encoding="utf-8")
            assert runtime.settings.chat.model == "echo-persisted"

            # Reset valid key returns 200 and removes from .env
            deleted = client.delete("/settings/chat.model")
            assert deleted.status_code == 200
            assert deleted.json()["field_name"] == "chat.model"
            assert deleted.json()["reset"] is True

            # Reset unknown key returns 404
            missing = client.delete("/settings/does.not.exist")
            assert missing.status_code == 404
        finally:
            reset_dotenv_cache()
            reset_settings_cache()

    def test_providers_crud_probe_and_select_model(
        self,
        client: TestClient,
        runtime: Runtime,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from paa.config import reset_dotenv_cache, reset_settings_cache

        monkeypatch.chdir(tmp_path)
        reset_dotenv_cache()
        reset_settings_cache()
        try:
            catalog = client.get("/providers")
            assert catalog.status_code == 200
            assert isinstance(catalog.json()["providers"], list)

            # Invalid provider slug -> 400
            bad = client.post("/providers", json={"id": "INVALID SLUG!"})
            assert bad.status_code == 400

            # Valid custom provider upsert -> 200
            upserted = client.post(
                "/providers",
                json={
                    "id": "acme",
                    "name": "Acme LLM",
                    "kind": "openai_compat",
                    "api_key": "sk-test-12345",
                    "base_url": "http://127.0.0.1:9",
                    "default_model": "acme-1",
                    "models": ["acme-1"],
                },
            )
            assert upserted.status_code == 200
            assert upserted.json()["id"] == "acme"
            assert upserted.json()["configured"] is True

            # Selecting unconfigured provider -> 400
            bad_select = client.post(
                "/providers/select-model",
                json={"provider_id": "nonexistent", "model_id": "m", "persist": False},
            )
            assert bad_select.status_code == 400

            # Selecting configured provider -> 200
            good_select = client.post(
                "/providers/select-model",
                json={"provider_id": "acme", "model_id": "acme-1", "persist": True},
            )
            assert good_select.status_code == 200
            assert good_select.json()["active_provider"] == "acme"
            assert good_select.json()["active_model"] == "acme-1"

            # Probe unreachable local endpoint -> 200 with reachable=False
            probed = client.post("/providers/acme/probe")
            assert probed.status_code == 200
            assert probed.json()["provider_id"] == "acme"
            assert probed.json()["reachable"] is False

            # Remove custom provider -> 200
            removed = client.delete("/providers/acme")
            assert removed.status_code == 200
            assert removed.json()["provider_id"] == "acme"
            assert removed.json()["removed"] is True

            # Invalid session-only patch returns errors without modifying runtime.settings
            invalid_patch = client.patch(
                "/settings",
                json={"updates": {"unknown.field": "x"}, "persist": False},
            )
            assert invalid_patch.status_code == 200
            assert invalid_patch.json()["applied"] == []
            assert invalid_patch.json()["persisted"] is False
            assert "unknown.field" in invalid_patch.json()["errors"]
        finally:
            reset_dotenv_cache()
            reset_settings_cache()

    def test_scan_workspace_files_truncation_and_max_visited(
        self, tmp_path: Path
    ) -> None:
        from paa.api.control_plane import (
            _scan_workspace_files,
            _split_model_and_provider,
            _validate_cli_argv,
        )

        (tmp_path / "dir_a").mkdir()
        (tmp_path / "dir_a" / "f1.txt").write_text("1", encoding="utf-8")
        (tmp_path / "f2.txt").write_text("2", encoding="utf-8")
        (tmp_path / "f3.txt").write_text("3", encoding="utf-8")

        limited = _scan_workspace_files(tmp_path, "", limit=1)
        assert limited.truncated is True
        assert len(limited.entries) == 1

        capped = _scan_workspace_files(tmp_path, "", limit=50, max_visited=1)
        assert capped.truncated is True

        assert _validate_cli_argv([]) is not None

        class _StubChat:
            model = "openai/gpt-4o-mini"

        class _StubModels:
            local_provider = "ollama"

        class _StubSettings:
            chat = _StubChat()
            models = _StubModels()

        class _StubRuntime:
            settings = _StubSettings()

        assert _split_model_and_provider(_StubRuntime()) == ("openai", "gpt-4o-mini")
        _StubChat.model = "qwen3:8b"
        assert _split_model_and_provider(_StubRuntime()) == ("ollama", "qwen3:8b")


class TestChatTurnAttachmentsAndStreaming:
    def test_stream_endpoint_requires_bearer_token(self, runtime: Runtime) -> None:
        sid = str(uuid.uuid4())
        with _unauth_client(runtime) as client:
            resp = client.post(f"/chat/sessions/{sid}/turns/stream", json={"message": "hi"})
            assert resp.status_code == 401

    def test_send_turn_with_valid_attachment_and_duration(
        self,
        client: TestClient,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        ws_root = tmp_path / "ws_att"
        ws_root.mkdir()
        note = ws_root / "notes.txt"
        note.write_text("attachment-sentinel-content", encoding="utf-8")
        monkeypatch.setenv("PAA_WORKSPACE", str(ws_root))

        created = client.post("/chat/sessions", json={"scope": "personal", "name": "Attach test"})
        assert created.status_code == 201
        sid = created.json()["session_id"]

        captured_prompts: list[str] = []
        from paa.chat.service import ChatService

        orig_send = ChatService.send

        async def _spy_send(
            self: ChatService,
            session_id: uuid.UUID,
            message: str,
            *args: Any,
            **kwargs: Any,
        ) -> Any:
            captured_prompts.append(message)
            return await orig_send(self, session_id, message, *args, **kwargs)

        monkeypatch.setattr(ChatService, "send", _spy_send)

        turn = client.post(
            f"/chat/sessions/{sid}/turns",
            json={"message": "summarize this", "attachments": ["notes.txt"]},
        )
        assert turn.status_code == 200
        data = turn.json()
        assert data["status"] == "completed"
        assert data["attachments_applied"] == ["notes.txt"]
        assert data["attachment_warnings"] == []
        assert isinstance(data["duration_ms"], float)
        assert data["duration_ms"] >= 0.0
        assert len(captured_prompts) == 1
        assert "attachment-sentinel-content" in captured_prompts[0]
        assert captured_prompts[0].endswith("summarize this")

    def test_send_turn_rejects_traversal_and_missing_files_without_failing(
        self,
        client: TestClient,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        ws_root = tmp_path / "ws_safe"
        ws_root.mkdir()
        outside = tmp_path / "outside.txt"
        outside.write_text("secret outside", encoding="utf-8")
        (ws_root / "subdir").mkdir()
        (ws_root / "bin.dat").write_bytes(b"\x00\x01\x02")
        (ws_root / "ok.txt").write_text("valid file", encoding="utf-8")
        monkeypatch.setenv("PAA_WORKSPACE", str(ws_root))

        created = client.post("/chat/sessions", json={"scope": "personal", "name": "Warn test"})
        assert created.status_code == 201
        sid = created.json()["session_id"]

        turn = client.post(
            f"/chat/sessions/{sid}/turns",
            json={
                "message": "proceed anyway",
                "attachments": [
                    "../outside.txt",
                    str(outside),
                    "missing.txt",
                    "subdir",
                    "bin.dat",
                    "ok.txt",
                ],
            },
        )
        assert turn.status_code == 200
        data = turn.json()
        assert data["status"] == "completed"
        assert data["attachments_applied"] == ["ok.txt"]
        assert len(data["attachment_warnings"]) == 5
        assert any("outside workspace" in w for w in data["attachment_warnings"])
        assert any("missing" in w for w in data["attachment_warnings"])
        assert any("not a regular file" in w for w in data["attachment_warnings"])
        assert any("binary" in w for w in data["attachment_warnings"])

    def test_resolve_turn_attachments_truncates_per_file_and_total(self, tmp_path: Path) -> None:
        from paa.api.control_plane import _resolve_turn_attachments

        big = "a" * (20 * 1024)
        for idx in range(4):
            (tmp_path / f"f{idx}.txt").write_text(big, encoding="utf-8")

        prefix, applied, warnings = _resolve_turn_attachments(
            tmp_path,
            ["f0.txt", "f1.txt", "f2.txt", "f3.txt"],
        )
        assert applied == ["f0.txt", "f1.txt", "f2.txt"]
        assert "[truncated]" in prefix
        assert len(warnings) == 4
        assert any("16 KB" in w for w in warnings)
        assert any("48 KB" in w for w in warnings)

    def test_stream_turn_ndjson_sequence(
        self,
        client: TestClient,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        ws_root = tmp_path / "ws_stream"
        ws_root.mkdir()
        (ws_root / "ctx.txt").write_text("stream-context-123", encoding="utf-8")
        monkeypatch.setenv("PAA_WORKSPACE", str(ws_root))

        created = client.post("/chat/sessions", json={"scope": "personal", "name": "Stream test"})
        assert created.status_code == 201
        sid = created.json()["session_id"]

        with client.stream(
            "POST",
            f"/chat/sessions/{sid}/turns/stream",
            json={"message": "hello stream", "attachments": ["ctx.txt", "nope.txt"]},
        ) as resp:
            assert resp.status_code == 200
            assert "application/x-ndjson" in resp.headers.get("content-type", "")
            frames = [json.loads(line) for line in resp.iter_lines() if line.strip()]

        assert frames[0]["type"] == "turn.started"
        assert frames[0]["session_id"] == sid
        assert frames[0]["attachments_applied"] == ["ctx.txt"]
        assert any("nope.txt" in w for w in frames[0]["attachment_warnings"])

        assert frames[1]["type"] == "turn.state"
        assert frames[1]["state"] == "thinking"

        deltas = [f for f in frames if f["type"] == "turn.delta"]
        assert len(deltas) >= 1
        assert frames[-1]["type"] == "turn.completed"
        assert frames[-1]["session_id"] == sid
        assert "".join(d["delta"] for d in deltas) == frames[-1]["reply"]
        assert isinstance(frames[-1]["duration_ms"], float)
        assert frames[-1]["duration_ms"] >= 0.0

    def test_stream_turn_error_frame_redacts_secrets(
        self,
        client: TestClient,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        created = client.post("/chat/sessions", json={"scope": "personal", "name": "Err test"})
        assert created.status_code == 201
        sid = created.json()["session_id"]

        from paa.chat.service import ChatService

        secret = "sk-proj-supersecretvalue1234567890"

        async def _boom(
            self: ChatService,
            session_id: uuid.UUID,
            message: str,
            *args: Any,
            **kwargs: Any,
        ) -> Any:
            raise RuntimeError(f"upstream auth failed with api_key={secret}")

        monkeypatch.setattr(ChatService, "send", _boom)

        with client.stream(
            "POST",
            f"/chat/sessions/{sid}/turns/stream",
            json={"message": "trigger failure"},
        ) as resp:
            assert resp.status_code == 200
            frames = [json.loads(line) for line in resp.iter_lines() if line.strip()]

        assert [f["type"] for f in frames] == ["turn.started", "turn.state", "turn.error"]
        assert secret not in frames[-1]["error"]
        assert isinstance(frames[-1]["duration_ms"], float)
        assert frames[-1]["duration_ms"] >= 0.0
