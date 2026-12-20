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


class _SessionStub:
    """A provider-shaped stub holding one releasable session."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


class _FailingSessionStub(_SessionStub):
    """A session stub whose release fails — the dead endpoint."""

    async def aclose(self) -> None:
        raise RuntimeError("dead endpoint")


class _StubRouterWithoutAclose:
    """A router-shaped stub with no ``aclose`` — the old silent no-op.

    It exposes the known session-owning attributes the teardown's
    fallback closes: ``local`` and ``frontier``.
    """

    def __init__(self) -> None:
        self.local = _SessionStub("local")
        self.frontier = _SessionStub("frontier")


class _RaisingRouter:
    """A router whose ``aclose`` raises — teardown must contain it."""

    def __init__(self) -> None:
        self.local = _SessionStub("local")

    async def aclose(self) -> None:
        raise RuntimeError("router teardown exploded")


async def test_close_falls_back_to_the_known_session_owners_without_router_aclose(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A router without an ``aclose`` is no longer a silent no-op.

    The teardown entry used to be ``getattr(router, "aclose", None)`` —
    for any router without one, a permanent no-op that released
    nothing and said nothing. The fallback closes the known
    session-owning provider attributes through **their own** ``aclose``,
    so ``Runtime.close()`` still releases both sessions.
    """
    settings = _settings(tmp_path, monkeypatch)
    router = _StubRouterWithoutAclose()
    runtime = await Runtime.build(
        settings,
        model_router=router,
        run_recovery=False,
        enable_optional_backends=False,
    )
    try:
        assert runtime.model_router is router
        await runtime.close()
    finally:
        reset_settings_cache()

    assert router.local.closed
    assert router.frontier.closed


async def test_close_survives_a_router_aclose_that_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A raising router ``aclose`` cannot prevent the rest of teardown.

    The router's release is contained by ``close()``'s per-entry
    handler — warned, never raised — so ``close()`` completes. The
    fallback does not run behind a failed primary path: it exists for
    routers *without* an ``aclose``, and this router has one.
    """
    settings = _settings(tmp_path, monkeypatch)
    router = _RaisingRouter()
    runtime = await Runtime.build(
        settings,
        model_router=router,
        run_recovery=False,
        enable_optional_backends=False,
    )
    try:
        await runtime.close()  # the contained failure must not surface
    finally:
        reset_settings_cache()

    assert router.local.closed is False


async def test_close_releases_the_healthy_sessions_when_one_provider_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One dead endpoint does not mask the rest in the fallback.

    The fallback closes each known session-owning provider through its
    own ``aclose``; a failing one is warned about and the healthy one
    still releases — one dead endpoint cannot hold the others' pools
    hostage for the life of the process.
    """
    settings = _settings(tmp_path, monkeypatch)
    router = _StubRouterWithoutAclose()
    router.frontier = _FailingSessionStub("frontier")
    runtime = await Runtime.build(
        settings,
        model_router=router,
        run_recovery=False,
        enable_optional_backends=False,
    )
    try:
        await runtime.close()
    finally:
        reset_settings_cache()

    assert router.local.closed
    assert router.frontier.closed is False


class _QueueWithClose:
    """A queue-shaped stub recording its teardown — the Redis backend's shape.

    The Redis queue closes only a client it created (``_owns_client``), and
    the client exists after the first use; the runtime's teardown just has
    to call the queue's own ``close`` — which it used to never do, so any
    deployment with ``backend_queue="redis"`` leaked the client's socket at
    every runtime shutdown.
    """

    def __init__(self) -> None:
        self.closed = False

    async def close(self) -> None:
        self.closed = True


class _StubModel:
    """The leanest ``ModelLike``: the queue teardown never touches a model."""

    async def complete_structured(
        self, prompt: str, schema: dict, **kwargs: object
    ) -> dict:
        raise AssertionError("teardown must not reach a model")


async def test_close_releases_the_queue_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``Runtime.close()`` closes the queue's client, before the db."""
    settings = _settings(tmp_path, monkeypatch)
    runtime = await Runtime.build(
        settings,
        model_adapter=_StubModel(),
        run_recovery=False,
        enable_optional_backends=False,
    )
    queue = _QueueWithClose()
    runtime.queue = queue  # as _try_queue would have wired it
    try:
        await runtime.close()
        assert queue.closed is True
    finally:
        runtime.queue = None
        await runtime.close()


async def test_close_releases_every_component_in_reverse_dependency_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The teardown order holds with the queue in it: queue before db.

    The queue sits above the db (the SQLite queue keeps a db handle), so a
    queue closed after the db would tear down against a closed substrate.
    """
    settings = _settings(tmp_path, monkeypatch)
    runtime = await Runtime.build(
        settings,
        model_adapter=_StubModel(),
        run_recovery=False,
        enable_optional_backends=False,
    )
    order: list[str] = []

    class _Recorder:
        def __init__(self, name: str) -> None:
            self._name = name

        async def close(self) -> None:
            order.append(self._name)

    runtime.queue = _Recorder("queue")
    db_close = runtime.db.close

    async def recording_db_close() -> None:
        order.append("db")
        await db_close()

    monkeypatch.setattr(runtime.db, "close", recording_db_close)
    try:
        await runtime.close()
    finally:
        runtime.queue = None
        await runtime.close()
    assert order.index("queue") < order.index("db")


async def test_close_shuts_down_the_tracer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Runtime.close() owns the tracer's exporter worker lifecycle."""
    settings = _settings(tmp_path, monkeypatch)
    runtime = await Runtime.build(
        settings,
        model_adapter=_StubModel(),
        run_recovery=False,
        enable_optional_backends=False,
    )
    shutdown_calls: list[bool] = []
    monkeypatch.setattr(runtime.tracer, "shutdown", lambda: shutdown_calls.append(True))
    try:
        await runtime.close()
    finally:
        reset_settings_cache()

    assert shutdown_calls == [True]
