"""Unit tests for the Textual-free OpenTUI supervisor launcher."""

from __future__ import annotations

import os
import stat
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from paa.tui import opentui_launcher as launcher


def _make_tui_workspace(root: Path, *, with_node_modules: bool = True) -> Path:
    tui_dir = root / "tui"
    (tui_dir / "src").mkdir(parents=True, exist_ok=True)
    (tui_dir / "package.json").write_text('{"name": "@paa/chat-tui"}', encoding="utf-8")
    (tui_dir / "src" / "index.tsx").write_text("export {};\n", encoding="utf-8")
    if with_node_modules:
        (tui_dir / "node_modules").mkdir(exist_ok=True)
    return tui_dir


def test_find_bun_binary_prefers_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(launcher.shutil, "which", lambda name: "/usr/local/bin/bun")
    assert launcher.find_bun_binary() == "/usr/local/bin/bun"


def test_find_bun_binary_falls_back_to_home_bun(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bun_path = tmp_path / ".bun" / "bin" / "bun"
    bun_path.parent.mkdir(parents=True)
    bun_path.write_text("#!/bin/sh\n", encoding="utf-8")
    bun_path.chmod(bun_path.stat().st_mode | stat.S_IXUSR)

    monkeypatch.setattr(launcher.shutil, "which", lambda name: None)
    monkeypatch.setattr(launcher.Path, "home", lambda: tmp_path)

    assert launcher.find_bun_binary() == str(bun_path)


def test_find_bun_binary_returns_none_when_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(launcher.shutil, "which", lambda name: None)
    monkeypatch.setattr(launcher.Path, "home", lambda: tmp_path)
    assert launcher.find_bun_binary() is None


def test_find_tui_workspace_uses_env_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tui_dir = _make_tui_workspace(tmp_path)
    monkeypatch.setenv("PAA_TUI_DIR", str(tui_dir))
    assert launcher.find_tui_workspace() == tui_dir


def test_find_tui_workspace_rejects_incomplete_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad_dir = tmp_path / "incomplete"
    bad_dir.mkdir()
    (bad_dir / "package.json").write_text("{}", encoding="utf-8")
    fake_file = tmp_path / "src" / "paa" / "tui" / "opentui_launcher.py"
    monkeypatch.setattr(launcher, "__file__", str(fake_file))
    monkeypatch.setenv("PAA_TUI_DIR", str(bad_dir))
    monkeypatch.chdir(tmp_path)
    assert launcher.find_tui_workspace() is None


def test_is_opentui_available_missing_bun(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tui_dir = _make_tui_workspace(tmp_path)
    monkeypatch.setenv("PAA_TUI_DIR", str(tui_dir))
    monkeypatch.setattr(launcher, "find_bun_binary", lambda: None)

    ok, reason = launcher.is_opentui_available()
    assert not ok
    assert reason is not None
    assert "bun" in reason.lower()


def test_is_opentui_available_missing_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(launcher, "find_bun_binary", lambda: "/usr/local/bin/bun")
    monkeypatch.setattr(launcher, "find_tui_workspace", lambda: None)

    ok, reason = launcher.is_opentui_available()
    assert not ok
    assert reason is not None
    assert "workspace" in reason.lower()


def test_is_opentui_available_missing_node_modules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tui_dir = _make_tui_workspace(tmp_path, with_node_modules=False)
    monkeypatch.setattr(launcher, "find_bun_binary", lambda: "/usr/local/bin/bun")
    monkeypatch.setattr(launcher, "find_tui_workspace", lambda: tui_dir)

    ok, reason = launcher.is_opentui_available()
    assert not ok
    assert reason is not None
    assert "node_modules" in reason


def test_is_opentui_available_ready_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tui_dir = _make_tui_workspace(tmp_path, with_node_modules=True)
    monkeypatch.setattr(launcher, "find_bun_binary", lambda: "/usr/local/bin/bun")
    monkeypatch.setattr(launcher, "find_tui_workspace", lambda: tui_dir)

    assert launcher.is_opentui_available() == (True, None)


def test_allocate_loopback_port_returns_ephemeral_port() -> None:
    port = launcher.allocate_loopback_port()
    assert isinstance(port, int)
    assert 1 <= port <= 65535


def test_launch_opentui_chat_passes_token_via_env_and_shuts_down(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tui_dir = _make_tui_workspace(tmp_path, with_node_modules=True)
    monkeypatch.setattr(launcher, "find_bun_binary", lambda: "/fake/bin/bun")
    monkeypatch.setattr(launcher, "find_tui_workspace", lambda: tui_dir)
    monkeypatch.setattr(launcher, "allocate_loopback_port", lambda: 43210)
    monkeypatch.setattr(launcher, "_wait_for_health", lambda port, **kwargs: True)

    captured: dict[str, Any] = {}

    class FakeSettings:
        def __init__(self, api_token: str | None = None) -> None:
            self.api_token = api_token

        def model_copy(self, *, update: dict[str, Any]) -> FakeSettings:
            return FakeSettings(api_token=update.get("api_token", self.api_token))

    class FakeRuntime:
        def __init__(self) -> None:
            self.settings = FakeSettings(api_token=None)

    fake_server_state: dict[str, Any] = {"should_exit": False, "ran": False}

    class FakeConfig:
        def __init__(self, app: Any, *, host: str, port: int, log_level: str) -> None:
            captured["server_host"] = host
            captured["server_port"] = port
            captured["log_level"] = log_level

    class FakeServer:
        def __init__(self, config: FakeConfig) -> None:
            self.config = config
            self.should_exit = False
            fake_server_state["instance"] = self

        def run(self) -> None:
            fake_server_state["ran"] = True

    fake_uvicorn = types.SimpleNamespace(Config=FakeConfig, Server=FakeServer)

    def fake_create_app(runtime_arg: Any) -> object:
        captured["app_token"] = runtime_arg.settings.api_token
        return object()

    fake_app_module = types.SimpleNamespace(create_app=fake_create_app)
    monkeypatch.setitem(sys.modules, "uvicorn", fake_uvicorn)
    monkeypatch.setitem(sys.modules, "paa.api.app", fake_app_module)

    class FakeProc:
        async def wait(self) -> int:
            return 7

    async def fake_create_subprocess_exec(
        *args: str, cwd: str, env: dict[str, str]
    ) -> FakeProc:
        captured["cmd"] = list(args)
        captured["cwd"] = cwd
        captured["env"] = env
        return FakeProc()

    monkeypatch.setattr(launcher.asyncio, "create_subprocess_exec", fake_create_subprocess_exec)

    runtime = FakeRuntime()
    exit_code = launcher.launch_opentui_chat(
        runtime,
        session_id="00000000-0000-0000-0000-000000000001",
        model="echo",
        extra_env={"PAA_EXTRA_FLAG": "1"},
    )

    assert exit_code == 7
    assert captured["cmd"] == ["/fake/bin/bun", "run", "src/index.tsx"]
    assert captured["cwd"] == str(tui_dir)
    assert captured["server_host"] == "127.0.0.1"
    assert captured["server_port"] == 43210
    assert captured["log_level"] == "warning"

    env = captured["env"]
    assert env["PAA_CP_URL"] == "http://127.0.0.1:43210"
    assert env["PAA_CP_TOKEN"]
    assert env["PAA_CP_TOKEN"] == captured["app_token"]
    assert env["PAA_CP_TOKEN"] not in " ".join(captured["cmd"])
    assert env["PAA_SESSION_ID"] == "00000000-0000-0000-0000-000000000001"
    assert env["PAA_MODEL"] == "echo"
    assert env["PAA_EXTRA_FLAG"] == "1"

    assert runtime.settings.api_token is None
    assert fake_server_state["ran"] is True
    assert fake_server_state["instance"].should_exit is True
    assert "PAA_CP_TOKEN" not in os.environ


def test_launch_opentui_chat_raises_when_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(launcher, "find_bun_binary", lambda: None)
    with pytest.raises(RuntimeError, match="bun binary not found"):
        launcher.launch_opentui_chat(object())


def test_launch_opentui_chat_raises_on_health_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tui_dir = _make_tui_workspace(tmp_path, with_node_modules=True)
    monkeypatch.setattr(launcher, "find_bun_binary", lambda: "/fake/bin/bun")
    monkeypatch.setattr(launcher, "find_tui_workspace", lambda: tui_dir)
    monkeypatch.setattr(launcher, "allocate_loopback_port", lambda: 43211)

    captured_kwargs: dict[str, Any] = {}

    def fake_wait_for_health(port: int, **kwargs: Any) -> bool:
        captured_kwargs.update(kwargs)
        return False

    monkeypatch.setattr(launcher, "_wait_for_health", fake_wait_for_health)

    server_state: dict[str, Any] = {}

    class FakeConfig:
        def __init__(self, app: Any, *, host: str, port: int, log_level: str) -> None:
            pass

    class FakeServer:
        def __init__(self, config: FakeConfig) -> None:
            self.should_exit = False
            server_state["instance"] = self

        def run(self) -> None:
            pass

    monkeypatch.setitem(
        sys.modules,
        "uvicorn",
        types.SimpleNamespace(Config=FakeConfig, Server=FakeServer),
    )
    monkeypatch.setitem(
        sys.modules,
        "paa.api.app",
        types.SimpleNamespace(create_app=lambda rt: object()),
    )

    with pytest.raises(RuntimeError, match="did not respond"):
        launcher.launch_opentui_chat(object())

    assert callable(captured_kwargs.get("is_alive"))
    assert server_state["instance"].should_exit is True


def test_wait_for_health_succeeds_after_oserror(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = {"count": 0}
    closed = {"count": 0}

    class FakeResponse:
        status = 200

        def read(self) -> bytes:
            return b"ok"

    class FakeConn:
        def __init__(self, host: str, port: int, timeout: float) -> None:
            pass

        def request(self, method: str, path: str) -> None:
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise OSError("connection refused")

        def getresponse(self) -> FakeResponse:
            return FakeResponse()

        def close(self) -> None:
            closed["count"] += 1

    monkeypatch.setattr(launcher.http.client, "HTTPConnection", FakeConn)
    monkeypatch.setattr(launcher.time, "sleep", lambda _: None)

    assert launcher._wait_for_health(43210, timeout=1.0, is_alive=lambda: True) is True
    assert attempts["count"] == 2
    assert closed["count"] == 2


def test_wait_for_health_returns_false_immediately_when_dead(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called = {"conn": False}

    class FakeConn:
        def __init__(self, host: str, port: int, timeout: float) -> None:
            called["conn"] = True

    monkeypatch.setattr(launcher.http.client, "HTTPConnection", FakeConn)

    assert launcher._wait_for_health(43210, timeout=10.0, is_alive=lambda: False) is False
    assert called["conn"] is False


def test_wait_for_health_returns_false_on_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = {"now": 0.0}

    def fake_monotonic() -> float:
        clock["now"] += 0.6
        return clock["now"]

    class FakeResponse:
        status = 503

        def read(self) -> bytes:
            return b"starting"

    class FakeConn:
        def __init__(self, host: str, port: int, timeout: float) -> None:
            pass

        def request(self, method: str, path: str) -> None:
            pass

        def getresponse(self) -> FakeResponse:
            return FakeResponse()

        def close(self) -> None:
            pass

    monkeypatch.setattr(launcher.time, "monotonic", fake_monotonic)
    monkeypatch.setattr(launcher.http.client, "HTTPConnection", FakeConn)
    monkeypatch.setattr(launcher.time, "sleep", lambda _: None)

    assert launcher._wait_for_health(43210, timeout=1.0) is False


def test_runtime_with_token_proxy_delegates_attributes() -> None:
    base = types.SimpleNamespace(extra_attr="hello", settings=types.SimpleNamespace(api_token=None))
    patched = types.SimpleNamespace(api_token="secret")
    proxy = launcher._RuntimeWithToken(base, patched)

    assert proxy.settings is patched
    assert proxy.extra_attr == "hello"


def test_runtime_with_token_fallback_without_model_copy() -> None:
    no_settings = types.SimpleNamespace()
    assert launcher._runtime_with_token(no_settings, "tok") is no_settings

    plain_settings = types.SimpleNamespace(settings=types.SimpleNamespace(api_token=None))
    assert launcher._runtime_with_token(plain_settings, "tok") is plain_settings


def test_launcher_module_stays_textual_and_fastapi_free() -> None:
    import subprocess

    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys, paa.tui.opentui_launcher; "
                "bad = [m for m in ('textual', 'fastapi') if m in sys.modules]; "
                "assert not bad, f'leaked imports: {bad}'"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_launch_opentui_chat_reports_server_thread_exception(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tui_dir = _make_tui_workspace(tmp_path, with_node_modules=True)
    monkeypatch.setattr(launcher, "find_bun_binary", lambda: "/fake/bin/bun")
    monkeypatch.setattr(launcher, "find_tui_workspace", lambda: tui_dir)
    monkeypatch.setattr(launcher, "allocate_loopback_port", lambda: 43212)

    def fake_wait_for_health(port: int, **kwargs: Any) -> bool:
        import time

        time.sleep(0.05)
        return False

    monkeypatch.setattr(launcher, "_wait_for_health", fake_wait_for_health)

    class FakeConfig:
        def __init__(self, app: Any, *, host: str, port: int, log_level: str) -> None:
            pass

    class CrashingServer:
        def __init__(self, config: FakeConfig) -> None:
            self.should_exit = False

        def run(self) -> None:
            raise OSError("port already bound")

    monkeypatch.setitem(
        sys.modules,
        "uvicorn",
        types.SimpleNamespace(Config=FakeConfig, Server=CrashingServer),
    )
    monkeypatch.setitem(
        sys.modules,
        "paa.api.app",
        types.SimpleNamespace(create_app=lambda rt: object()),
    )

    with pytest.raises(RuntimeError, match="port already bound"):
        launcher.launch_opentui_chat(object())


def test_launch_opentui_chat_terminates_proc_on_base_exception(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tui_dir = _make_tui_workspace(tmp_path, with_node_modules=True)
    monkeypatch.setattr(launcher, "find_bun_binary", lambda: "/fake/bin/bun")
    monkeypatch.setattr(launcher, "find_tui_workspace", lambda: tui_dir)
    monkeypatch.setattr(launcher, "allocate_loopback_port", lambda: 43213)
    monkeypatch.setattr(launcher, "_wait_for_health", lambda port, **kwargs: True)

    class FakeConfig:
        def __init__(self, app: Any, *, host: str, port: int, log_level: str) -> None:
            pass

    class FakeServer:
        def __init__(self, config: FakeConfig) -> None:
            self.should_exit = False

        def run(self) -> None:
            pass

    monkeypatch.setitem(
        sys.modules,
        "uvicorn",
        types.SimpleNamespace(Config=FakeConfig, Server=FakeServer),
    )
    monkeypatch.setitem(
        sys.modules,
        "paa.api.app",
        types.SimpleNamespace(create_app=lambda rt: object()),
    )

    events: list[str] = []

    class FakeProc:
        def __init__(self) -> None:
            self.returncode: int | None = None
            self._first = True

        async def wait(self) -> int:
            if self._first:
                self._first = False
                raise KeyboardInterrupt("user cancelled")
            return -15

        def terminate(self) -> None:
            events.append("terminated")

        def kill(self) -> None:
            events.append("killed")

    async def fake_create_subprocess_exec(
        *args: str, cwd: str, env: dict[str, str]
    ) -> FakeProc:
        return FakeProc()

    monkeypatch.setattr(
        launcher.asyncio, "create_subprocess_exec", fake_create_subprocess_exec
    )

    with pytest.raises(KeyboardInterrupt):
        launcher.launch_opentui_chat(object())

    assert events == ["terminated"]
