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


class _StubProvider:
    """A provider seam holding a session the teardown must release."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


class _StubRouter:
    """A router without ``aclose``: the generic fallback's seam.

    Shaped like the object the runtime's close path must survive when
    the model layer is not the configured ``EscalatingModelRouter`` —
    the shape that made the original teardown entry a permanent no-op,
    which is why the fallback exists.
    """

    def __init__(
        self,
        local: _StubProvider | None = None,
        frontier: _StubProvider | None = None,
    ) -> None:
        self.local = local
        self.frontier = frontier

    async def complete_structured(self, request: object, routing_context: object):
        raise AssertionError("the stub router must not be driven by close()")


async def test_close_falls_back_to_the_known_session_owners_without_router_aclose(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A router without ``aclose`` still gets its sessions released.

    The model-layer teardown entry must never be a silent no-op: when the
    wired router exposes no ``aclose`` — a test stub, an older wiring —
    the runtime closes the known session-owning provider attributes
    (``local``, ``frontier``) directly, through each provider's own
    ``aclose``.
    """
    settings = _settings(tmp_path, monkeypatch)
    router = _StubRouter(_StubProvider("stub-local"), _StubProvider("stub-frontier"))
    runtime = await Runtime.build(
        settings,
        model_router=router,  # type: ignore[arg-type]
        run_recovery=False,
        enable_optional_backends=False,
    )
    try:
        assert runtime.model_router is router
    finally:
        await runtime.close()
        reset_settings_cache()

    assert router.local is not None and router.local.closed
    assert router.frontier is not None and router.frontier.closed


async def test_close_survives_a_router_aclose_that_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A router teardown that raises is contained: close() still finishes.

    Teardown must not mask the real error and must not strand the rest of
    the release sequence (the db still closes) because the model layer
    exploded.
    """
    settings = _settings(tmp_path, monkeypatch)

    class _ExplodingRouter(_StubRouter):
        async def aclose(self) -> None:
            raise RuntimeError("the model layer refuses to die")

    router = _ExplodingRouter(_StubProvider("stub-local"), _StubProvider("stub-frontier"))
    runtime = await Runtime.build(
        settings,
        model_router=router,  # type: ignore[arg-type]
        run_recovery=False,
        enable_optional_backends=False,
    )
    try:
        await runtime.close()  # must not raise
    finally:
        reset_settings_cache()

    # The fallback never ran (an ``aclose`` existed); the db closed anyway
    # because the raising closer was contained, not fatal.
    assert router.local is not None and not router.local.closed


async def test_close_releases_the_healthy_sessions_when_one_provider_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One dead endpoint must not mask the closing of the rest.

    In the no-``aclose`` fallback, a provider whose release raises is
    warned about and the remaining provider is still closed — the same
    containment the router's own ``aclose`` applies.
    """
    settings = _settings(tmp_path, monkeypatch)

    class _DyingProvider(_StubProvider):
        async def aclose(self) -> None:
            raise RuntimeError("endpoint already gone")

    router = _StubRouter(_StubProvider("stub-local"), _DyingProvider("stub-frontier"))
    runtime = await Runtime.build(
        settings,
        model_router=router,  # type: ignore[arg-type]
        run_recovery=False,
        enable_optional_backends=False,
    )
    try:
        await runtime.close()  # must not raise
    finally:
        reset_settings_cache()

    assert router.local is not None and router.local.closed
