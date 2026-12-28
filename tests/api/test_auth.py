"""The ingestion API's bearer authentication (P2-5, D2).

The plan's rule: gate-clearing and task-submit endpoints require a bearer
token stored at ``PAA_HOME`` mode 0600, even on loopback, because any
local user can otherwise approve a gate — the loopback bind constrains the
*network* path, not the *principal*. With ``PAA_ALLOW_NON_LOOPBACK=1``,
the settings refuse to start without ``PAA_API_TOKEN``.
"""

from __future__ import annotations

import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from paa.api import create_app
from paa.api.app import API_TOKEN_FILENAME
from paa.config import Settings, reset_settings_cache


@pytest.fixture
def fresh_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    monkeypatch.delenv("PAA_API_TOKEN", raising=False)
    reset_settings_cache()
    return home


class TestTheBearerRequirement:
    def test_a_task_submit_without_the_token_is_refused(
        self, fresh_home: Path
    ) -> None:
        rt = _StubRuntime(Settings())
        with TestClient(create_app(rt)) as client:
            resp = client.post("/tasks", json={"goal": "x"})
            assert resp.status_code == 401
            assert "bearer token" in resp.json()["detail"].lower()

    def test_a_task_submit_with_the_wrong_token_is_refused(
        self, fresh_home: Path
    ) -> None:
        rt = _StubRuntime(Settings())
        with TestClient(create_app(rt)) as client:
            resp = client.post(
                "/tasks",
                json={"goal": "x"},
                headers={"Authorization": "Bearer not-the-token"},
            )
            assert resp.status_code == 401

    def test_a_task_submit_with_the_right_token_passes_the_auth(
        self, runtime: object
    ) -> None:
        app = create_app(runtime)
        with TestClient(
            app, headers={"Authorization": f"Bearer {app.state.api_token}"}
        ) as client:
            resp = client.post("/tasks", json={"goal": "x"})
            assert resp.status_code == 201

    def test_health_stays_open_without_the_token(self, runtime: object) -> None:
        """Read-only routes do not carry the dependency: the health probe
        a monitor pings every few seconds is not authenticated by a
        credential the monitor would have to hold."""
        with TestClient(create_app(runtime)) as client:
            resp = client.get("/health")
            assert resp.status_code == 200

    @pytest.mark.parametrize(
        "path",
        [
            "/tasks/00000000-0000-0000-0000-000000000000",
            "/ledger/00000000-0000-0000-0000-000000000000",
            "/memory/facts",
            "/memory/search?q=test",
            "/memory/signals",
        ],
    )
    def test_private_read_routes_refuse_missing_or_wrong_token(
        self, fresh_home: Path, path: str
    ) -> None:
        """Issue #291: every data-returning read route requires the bearer token."""
        rt = _StubRuntime(Settings())
        with TestClient(create_app(rt)) as client:
            missing = client.get(path)
            assert missing.status_code == 401, f"{path}: {missing.text}"
            assert "bearer token" in missing.json()["detail"].lower()

            wrong = client.get(path, headers={"Authorization": "Bearer not-the-token"})
            assert wrong.status_code == 401, f"{path}: {wrong.text}"

    @pytest.mark.parametrize(
        "path",
        [
            "/tasks/not-a-uuid",
            "/ledger/not-a-uuid",
            "/memory/search",
        ],
    )
    def test_private_read_routes_reject_before_param_validation(
        self, fresh_home: Path, path: str
    ) -> None:
        """Auth runs before UUID/query validation (401, not 400/422)."""
        rt = _StubRuntime(Settings())
        with TestClient(create_app(rt)) as client:
            resp = client.get(path)
            assert resp.status_code == 401, f"{path}: {resp.status_code} {resp.text}"

    @pytest.mark.parametrize(
        "path",
        [
            "/tasks/00000000-0000-0000-0000-000000000000",
            "/ledger/00000000-0000-0000-0000-000000000000",
            "/memory/facts",
            "/memory/search?q=test",
            "/memory/signals",
        ],
    )
    def test_private_read_routes_allow_valid_token(
        self, runtime: object, path: str
    ) -> None:
        app = create_app(runtime)
        with TestClient(
            app,
            headers={"Authorization": f"Bearer {app.state.api_token}"},
            raise_server_exceptions=False,
        ) as client:
            resp = client.get(path)
            assert resp.status_code != 401, f"{path}: {resp.text}"

    def test_a_gate_approval_without_the_token_is_refused(
        self, fresh_home: Path
    ) -> None:
        """The plan's headline acceptance: approving a gate without the
        token fails; with it, the request reaches the runtime (a 404 for a
        task that does not exist proves the auth layer let it through)."""
        rt = _StubRuntime(Settings())
        with TestClient(create_app(rt)) as client:
            resp = client.post(
                "/tasks/00000000-0000-0000-0000-000000000000/gate",
                json={"approved": True},
            )
            assert resp.status_code == 401

    def test_a_gate_approval_with_the_token_reaches_the_runtime(
        self, runtime: object
    ) -> None:
        app = create_app(runtime)
        # raise_server_exceptions=False: the stub cid has no ledger
        # history, so the runtime raises past the route — the test's
        # subject is the auth layer, not the runtime's own answer.
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post(
                "/tasks/00000000-0000-0000-0000-000000000000/gate",
                json={"approved": True},
                headers={"Authorization": f"Bearer {app.state.api_token}"},
            )
            # Any non-401 answer proves the auth layer let the approval reach
            # the runtime (this cid has no history to clear, so the runtime's
            # own refusal answers — not the auth layer's).
            assert resp.status_code != 401, resp.text


class TestTheTokenResolution:
    def test_a_missing_token_file_is_generated_at_mode_0600(
        self, fresh_home: Path
    ) -> None:
        rt = _StubRuntime(Settings())
        app = create_app(rt)
        token_path = fresh_home / API_TOKEN_FILENAME
        assert token_path.is_file()
        mode = stat.S_IMODE(token_path.stat().st_mode)
        assert mode == 0o600
        assert token_path.read_text(encoding="utf-8") == app.state.api_token
        assert len(app.state.api_token) >= 32

    def test_an_existing_token_file_is_reused_verbatim(
        self, fresh_home: Path
    ) -> None:
        (fresh_home / API_TOKEN_FILENAME).write_text("an-existing-token", encoding="utf-8")
        rt = _StubRuntime(Settings())
        app = create_app(rt)
        assert app.state.api_token == "an-existing-token"

    def test_an_explicit_api_token_env_wins_and_writes_no_file(
        self, fresh_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PAA_API_TOKEN", "the-env-token")
        reset_settings_cache()
        rt = _StubRuntime(Settings())
        app = create_app(rt)
        assert app.state.api_token == "the-env-token"
        assert not (fresh_home / API_TOKEN_FILENAME).exists()

    def test_an_empty_token_file_is_a_startup_refusal(self, fresh_home: Path) -> None:
        (fresh_home / API_TOKEN_FILENAME).write_text("", encoding="utf-8")
        from paa.core.errors import PaaError

        rt = _StubRuntime(Settings())
        with pytest.raises(PaaError, match="empty"):
            create_app(rt)


class TestTheNonLoopbackRule:
    def test_non_loopback_without_the_explicit_token_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from pydantic import ValidationError

        monkeypatch.setenv("PAA_API_HOST", "0.0.0.0")
        monkeypatch.setenv("PAA_ALLOW_NON_LOOPBACK", "1")
        monkeypatch.delenv("PAA_API_TOKEN", raising=False)
        reset_settings_cache()
        with pytest.raises(ValidationError, match="PAA_API_TOKEN"):
            Settings()

    def test_non_loopback_with_the_explicit_token_constructs(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PAA_API_HOST", "0.0.0.0")
        monkeypatch.setenv("PAA_ALLOW_NON_LOOPBACK", "1")
        monkeypatch.setenv("PAA_API_TOKEN", "explicit")
        reset_settings_cache()
        settings = Settings()
        assert settings.api_token == "explicit"

    def test_loopback_needs_no_explicit_token(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("PAA_API_HOST", raising=False)
        monkeypatch.delenv("PAA_API_TOKEN", raising=False)
        reset_settings_cache()
        assert Settings().api_token is None


class _StubRuntime:
    """A runtime stub whose settings are real and whose orchestrator is
    absent: enough for ``create_app`` to resolve the token and mount the
    routes; the routes' own behaviour is tested by the main API suites."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def test_an_empty_explicit_api_token_is_a_startup_refusal(
        self, fresh_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """PAA_API_TOKEN= (empty) is a value, not an absence: authenticating
        against ``Bearer `` is a silent lockout or a bypass depending on the
        ASGI stack's whitespace handling — refuse it as loudly as the
        empty file (REV-1 MAJOR-3)."""
        from paa.core.errors import PaaError

        monkeypatch.setenv("PAA_API_TOKEN", "")
        reset_settings_cache()
        rt = _StubRuntime(Settings())
        with pytest.raises(PaaError, match="empty"):
            create_app(rt)
