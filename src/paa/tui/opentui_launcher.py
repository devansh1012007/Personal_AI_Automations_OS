"""OpenTUI supervisor launcher for ``paa chat``.

Starts an ephemeral loopback FastAPI control-plane server secured with a
per-session bearer token, spawns the Bun/OpenTUI front-end subprocess with
``PAA_CP_URL`` and ``PAA_CP_TOKEN`` passed exclusively via environment
variables, waits for the UI to exit, and cleanly shuts down the server.

This module MUST stay free of Textual and FastAPI imports at module scope so
it can be imported cheaply on minimal installs and tested without optional
UI extras.
"""

from __future__ import annotations

import asyncio
import contextlib
import http.client
import os
import secrets
import shutil
import socket
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Final

__all__ = [
    "allocate_loopback_port",
    "find_bun_binary",
    "find_tui_workspace",
    "is_opentui_available",
    "launch_opentui_chat",
]

_HEALTH_TIMEOUT_SECONDS: Final[float] = 10.0
_HEALTH_POLL_INTERVAL_SECONDS: Final[float] = 0.05
_SERVER_JOIN_TIMEOUT_SECONDS: Final[float] = 5.0
_LOOPBACK_HOST: Final[str] = "127.0.0.1"


class _RuntimeWithToken:
    """Read-only proxy exposing an ephemeral API token on ``settings``."""

    def __init__(self, base: Any, settings: Any) -> None:
        self._base = base
        self.settings = settings

    def __getattr__(self, name: str) -> Any:
        return getattr(self._base, name)


def _is_valid_tui_workspace(candidate: Path) -> bool:
    """Return True when ``candidate`` holds the OpenTUI package entrypoint."""
    return (
        candidate.is_dir()
        and (candidate / "package.json").is_file()
        and (candidate / "src" / "index.tsx").is_file()
    )


def find_bun_binary() -> str | None:
    """Locate the ``bun`` executable on ``PATH`` or under ``~/.bun/bin``."""
    on_path = shutil.which("bun")
    if on_path:
        return on_path
    home_bun = Path.home() / ".bun" / "bin" / "bun"
    if home_bun.is_file() and os.access(home_bun, os.X_OK):
        return str(home_bun)
    return None


def find_tui_workspace() -> Path | None:
    """Locate the ``tui/`` directory containing ``package.json`` and ``src/index.tsx``."""
    candidates: list[Path] = []
    override = os.environ.get("PAA_TUI_DIR")
    if override:
        candidates.append(Path(override).expanduser())
    candidates.append(Path.cwd() / "tui")
    candidates.append(Path(__file__).resolve().parents[3] / "tui")

    for candidate in candidates:
        if _is_valid_tui_workspace(candidate):
            return candidate
    return None


def _resolve_opentui_env() -> tuple[str | None, Path | None, str | None]:
    """Resolve ``(bun_bin, tui_dir, error_reason)`` in a single pass."""
    bun_bin = find_bun_binary()
    if bun_bin is None:
        return (None, None, "bun binary not found on PATH or ~/.bun/bin/bun")

    tui_dir = find_tui_workspace()
    if tui_dir is None:
        return (
            None,
            None,
            "OpenTUI workspace (tui/package.json + tui/src/index.tsx) not found",
        )

    if not (tui_dir / "node_modules").is_dir():
        return (None, None, f"OpenTUI dependencies missing in {tui_dir / 'node_modules'}")

    return (bun_bin, tui_dir, None)


def is_opentui_available() -> tuple[bool, str | None]:
    """Return ``(True, None)`` if OpenTUI can launch, else ``(False, reason)``."""
    bun_bin, tui_dir, reason = _resolve_opentui_env()
    if bun_bin is None or tui_dir is None:
        return (False, reason)
    return (True, None)


def allocate_loopback_port() -> int:
    """Bind ``127.0.0.1:0`` briefly to reserve an ephemeral loopback port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((_LOOPBACK_HOST, 0))
        address = sock.getsockname()
        return int(address[1])


def _wait_for_health(
    port: int,
    *,
    timeout: float = _HEALTH_TIMEOUT_SECONDS,
    is_alive: Callable[[], bool] | None = None,
) -> bool:
    """Poll ``GET /health`` on loopback until it answers HTTP 200 or times out."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if is_alive is not None and not is_alive():
            return False
        conn: http.client.HTTPConnection | None = None
        try:
            conn = http.client.HTTPConnection(_LOOPBACK_HOST, port, timeout=0.5)
            conn.request("GET", "/health")
            response = conn.getresponse()
            response.read()
            if response.status == 200:
                return True
        except OSError:
            pass
        finally:
            if conn is not None:
                conn.close()
        if is_alive is not None and not is_alive():
            return False
        time.sleep(_HEALTH_POLL_INTERVAL_SECONDS)
    return False


def _runtime_with_token(runtime: Any, token: str) -> Any:
    """Return a runtime proxy carrying ``token`` without mutating ``runtime``."""
    settings = getattr(runtime, "settings", None)
    if settings is not None and hasattr(settings, "model_copy"):
        patched_settings = settings.model_copy(update={"api_token": token})
        return _RuntimeWithToken(runtime, patched_settings)
    return runtime


def launch_opentui_chat(
    runtime: Any,
    *,
    session_id: str | None = None,
    model: str | None = None,
    extra_env: Mapping[str, str] | None = None,
) -> int:
    """Launch the OpenTUI chat subprocess backed by an ephemeral loopback API.

    The bearer token is passed exclusively through ``PAA_CP_TOKEN`` in the
    subprocess environment and never on the command line.
    """
    bun_bin, tui_dir, reason = _resolve_opentui_env()
    if bun_bin is None or tui_dir is None:
        raise RuntimeError(reason or "OpenTUI is not available")

    import uvicorn

    from paa.api.app import create_app

    token = secrets.token_urlsafe(32)
    port = allocate_loopback_port()

    api_app = create_app(_runtime_with_token(runtime, token))
    config = uvicorn.Config(
        api_app,
        host=_LOOPBACK_HOST,
        port=port,
        log_level="warning",
    )
    server = uvicorn.Server(config)

    server_error: list[BaseException] = []

    def _run_server() -> None:
        try:
            server.run()
        except BaseException as exc:
            server_error.append(exc)

    thread = threading.Thread(
        target=_run_server,
        name="paa-opentui-cp",
        daemon=True,
    )
    thread.start()

    try:
        if not _wait_for_health(port, is_alive=thread.is_alive):
            detail = f": {server_error[0]}" if server_error else ""
            raise RuntimeError(
                f"control-plane server on http://{_LOOPBACK_HOST}:{port}/health "
                f"did not respond{detail}"
            )

        env = dict(os.environ)
        env["PAA_CP_URL"] = f"http://{_LOOPBACK_HOST}:{port}"
        env["PAA_CP_TOKEN"] = token
        if session_id is not None:
            env["PAA_SESSION_ID"] = session_id
        if model is not None:
            env["PAA_MODEL"] = model
        if extra_env:
            env.update(extra_env)

        async def _spawn_and_wait() -> int:
            proc = await asyncio.create_subprocess_exec(
                bun_bin,
                "run",
                "src/index.tsx",
                cwd=str(tui_dir),
                env=env,
            )
            try:
                return int(await proc.wait())
            except BaseException:
                if proc.returncode is None:
                    with_suppress = False
                    try:
                        proc.terminate()
                    except ProcessLookupError:
                        with_suppress = True
                    if not with_suppress:
                        try:
                            await asyncio.wait_for(proc.wait(), timeout=2.0)
                        except TimeoutError:
                            with contextlib.suppress(ProcessLookupError):
                                proc.kill()
                            await proc.wait()
                        except ProcessLookupError:
                            pass
                raise

        return asyncio.run(_spawn_and_wait())
    finally:
        server.should_exit = True
        thread.join(timeout=_SERVER_JOIN_TIMEOUT_SECONDS)
