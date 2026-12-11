"""The runtime threads the cold-lake blob store into the recovery engine.

RX-12B's leftover (fidelity-only, N2.6): ``Runtime.build`` constructed
``RecoveryEngine`` without ``blob_store``, so the interrupted-call scan
resolved oversized (blobbed) pipeline-call outcome rows only through the
sealed-discriminator fallback. These tests pin the closure:

* :meth:`Runtime.build` hands the engine the real cold-lake store —
  ``get_blob_store(settings.storage)``, the content-addressed filesystem
  store on the default ``backend_coldlake="filesystem"`` deployment;
* a store that cannot be built degrades to ``None`` and never fails the
  boot. The loss is fidelity only: the scan still reads every row's seq
  through the sealed discriminator, so correctness was never on the table
  — but the wiring must not regress into a crash the moment an S3
  deployment boots without its server.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from paa.config import Settings, reset_settings_cache
from paa.core.types import PermissionMode
from paa.runtime import Runtime
from paa.storage.coldlake.cas import ContentAddressedStore


class _SilentModel:
    """The leanest ``ModelLike``: these tests never drive a task, so a model
    call arriving here would mean the wiring changed the boot path."""

    async def complete_structured(
        self, prompt: str, schema: dict[str, Any], **kwargs: Any
    ) -> dict[str, Any]:
        raise AssertionError("the blob-store wiring tests must not reach a model")


async def _build(
    home: Path, monkeypatch: pytest.MonkeyPatch, *, backend_coldlake: str | None = None
) -> Runtime:
    """Build the leanest runtime, optionally on a non-default cold lake.

    ``PAA_HOME`` is pinned before ``Settings`` (auto-restored by the patcher)
    so the storage paths remap under ``home`` the way production derives
    them, and the backend override happens on the config object *before* the
    build — exactly the seam a deployment edits, never a private attribute
    of the built runtime.
    """
    monkeypatch.setenv("PAA_HOME", str(home))
    reset_settings_cache()
    settings = Settings(home=home)
    settings.policy.mode = PermissionMode.AUTO
    settings.sandbox.backend = "subprocess"
    if backend_coldlake is not None:
        settings.storage.backend_coldlake = backend_coldlake
    return await Runtime.build(
        settings,
        model_adapter=_SilentModel(),
        run_recovery=False,
        enable_optional_backends=False,
    )


@pytest.fixture
async def runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Runtime]:
    home = tmp_path / "paa_home"
    home.mkdir(parents=True, exist_ok=True)
    rt = await _build(home, monkeypatch)
    try:
        yield rt
    finally:
        await rt.close()
        reset_settings_cache()


async def test_build_wires_the_real_coldlake_store_into_the_recovery_engine(
    tmp_path: Path, runtime: Runtime
) -> None:
    """The engine must hold the content-addressed store over the home root."""
    store = runtime.recovery._blob_store

    assert isinstance(store, ContentAddressedStore)
    assert store._root == tmp_path / "paa_home" / "cold_lake"
    # The store the sweep will resolve stubs against is the same substrate the
    # pipelines journal writes them to — one factory, one root.
    assert store._blobs == store._root / "blobs"


async def test_a_store_that_cannot_be_built_never_fails_the_boot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An S3 backend without its endpoint degrades to ``None``, not a crash.

    ``get_blob_store`` raises ``NotSupported`` for ``backend_coldlake="s3"``
    with no ``s3_endpoint`` — the deterministic stand-in for any deployment
    whose cold lake is misconfigured or unreachable at boot. The engine runs
    unwired exactly as before this wiring existed; the boot must not.
    """
    home = tmp_path / "paa_home_s3"
    home.mkdir(parents=True, exist_ok=True)
    rt = await _build(home, monkeypatch, backend_coldlake="s3")
    try:
        assert rt.recovery._blob_store is None
    finally:
        await rt.close()
        reset_settings_cache()


async def test_an_arbitrary_construction_failure_degrades_to_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Any raise out of the factory — not just a known one — costs fidelity.

    A monkeypatched factory stands in for the failure modes that cannot be
    reproduced deterministically (an unreachable S3 server, an unwritable
    root). The contract is breadth: every ``Exception`` degrades, and the
    sweep answers through the sealed discriminator either way.
    """

    def exploding_factory(settings: Any) -> Any:
        raise RuntimeError("simulated cold-lake construction failure")

    import paa.storage.coldlake as coldlake

    monkeypatch.setattr(coldlake, "get_blob_store", exploding_factory)

    home = tmp_path / "paa_home_broken"
    home.mkdir(parents=True, exist_ok=True)
    rt = await _build(home, monkeypatch)
    try:
        assert rt.recovery._blob_store is None
        # The boot survived with the rest of its wiring intact.
        assert rt.recovery._max_attempts == rt.settings.queue.max_delivery_attempts
    finally:
        await rt.close()
        reset_settings_cache()


def test_the_degrade_path_logs_its_own_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``runtime.blob_store_unavailable`` is the degrade contract's observable.

    The suite silences structlog (``tests/conftest.py`` swaps in
    ``ReturnLoggerFactory``), so a capture-based assertion would test the
    silencing, not the code — the same reason ``test_memory_creator`` spies
    the method directly. A recorder on the module logger pins that the
    failure named itself and carried the error, rather than vanishing into
    a bare ``None``. The S3-backend-without-endpoint settings is the same
    deterministic raise the boot test above leans on.
    """
    import paa.runtime as runtime_module

    recorded: list[tuple[str, dict[str, Any]]] = []

    def spy(event: str, **kwargs: Any) -> None:
        recorded.append((event, kwargs))

    monkeypatch.setattr(runtime_module.log, "warning", spy)

    settings = Settings(home=tmp_path / "no_such_home")
    settings.storage.backend_coldlake = "s3"
    store = runtime_module._try_blob_store(settings)

    assert store is None
    assert len(recorded) == 1
    event, kwargs = recorded[0]
    assert event == "runtime.blob_store_unavailable"
    # ``str(exc)`` of a ``PaaError`` carries its context suffix; the message
    # is the load-bearing half — the operator's search key.
    assert kwargs["error"].startswith(
        "backend_coldlake='s3' requires storage.s3_endpoint to be set"
    )
    assert "endpoint_missing" in kwargs["error"]
