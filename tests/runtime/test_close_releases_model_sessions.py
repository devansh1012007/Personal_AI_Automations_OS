"""Runtime.close() releases the model layer's HTTP sessions.

The router is the model layer's owner: it holds the local and frontier
providers, and each HTTP-backed provider owns the httpx client it lazily
created (only the client it created — one a caller injected stays the
caller's). ``Runtime.close()`` always *looked* for an ``aclose`` on the
router, but the router never had one, so the teardown entry was a
permanent no-op and every client the providers created leaked its
connection pool for the life of the process. These tests pin the door
shut: closing the runtime closes the sessions, and a provider with
nothing to release never breaks teardown.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from paa.config import Settings, reset_settings_cache
from paa.core.types import PermissionMode
from paa.models.anthropic_provider import AnthropicProvider
from paa.models.echo_provider import EchoProvider
from paa.models.ollama_provider import OllamaProvider
from paa.models.router import EscalatingModelRouter
from paa.runtime import Runtime


def _settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    home = tmp_path / "paa_home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    reset_settings_cache()
    settings = Settings(home=home)
    settings.policy.mode = PermissionMode.AUTO
    settings.sandbox.backend = "subprocess"
    return settings


async def test_close_releases_the_model_layers_http_sessions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The providers' lazily-created clients are closed by Runtime.close()."""
    settings = _settings(tmp_path, monkeypatch)
    router = EscalatingModelRouter(
        OllamaProvider(base_url="http://127.0.0.1:11434"),
        AnthropicProvider(base_url="http://127.0.0.1:1"),
        settings=settings,
    )
    runtime = await Runtime.build(
        settings,
        model_router=router,
        run_recovery=False,
        enable_optional_backends=False,
    )
    try:
        assert runtime.model_router is router
        # Force the lazy client creation the leak lives on: constructing a
        # provider opens no connection, so the clients exist only after a
        # first use. No request is made — the endpoint is never contacted.
        local_client = await router.local._http()
        frontier_client = await router.frontier._http()
        assert local_client is not None and not local_client.is_closed
        assert frontier_client is not None and not frontier_client.is_closed
    finally:
        await runtime.close()
        reset_settings_cache()

    # The leak, pinned: both HTTP sessions are released by the teardown.
    assert local_client.is_closed
    assert frontier_client.is_closed


async def test_aclose_skips_providers_with_nothing_to_release() -> None:
    """A provider without an ``aclose`` (the in-process echo) is skipped.

    Teardown must not depend on which seam a test or a deployment
    injected: the echo provider holds no session, and the router's
    ``aclose`` simply moves past it.
    """
    router = EscalatingModelRouter(EchoProvider())
    await router.aclose()  # no error, nothing leaked, nothing closed
