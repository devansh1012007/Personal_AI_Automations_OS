"""The runtime wires the workspace snapshotter, and baselines before the run.

FX-12's PARTIAL: production built ``RecoveryEngine`` without a snapshotter and
nothing called ``checkpoint()`` on the execution path, so every recovery
reported ``RESUMED`` with no drift detection possible. These tests pin both
halves of the closure:

* :meth:`Runtime.build` hands the engine the real
  :class:`~paa.validation.workspace.WorkspaceSnapshotterAdapter`, backed by a
  content-addressed mirror area under ``<home>/state``;
* :meth:`Runtime.run` checkpoints the declared workspace *before* the
  dispatch — observable from inside a stubbed ``_dispatch``, i.e. at the
  earliest moment any sandbox could mutate the tree;
* a checkpoint failure never fails the run (degrade-never-raise), and a task
  that declared no workspace writes no mark.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from paa.config import Settings, reset_settings_cache
from paa.core.types import CorrelationId, EventType, PermissionMode, new_correlation_id
from paa.ledger.events import LedgerEvent
from paa.runtime import Runtime
from paa.validation.workspace import WorkspaceSnapshotterAdapter


class _SilentModel:
    """The leanest ``ModelLike``: these tests stub the dispatch, so a model
    call arriving here would mean the checkpoint wiring broke the drive."""

    async def complete_structured(
        self, prompt: str, schema: dict[str, Any], **kwargs: Any
    ) -> dict[str, Any]:
        raise AssertionError("the checkpoint tests must not reach a model")


@pytest.fixture
async def runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Runtime]:
    home = tmp_path / "paa_home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    reset_settings_cache()

    settings = Settings(home=home)
    settings.policy.mode = PermissionMode.AUTO
    settings.sandbox.backend = "subprocess"
    rt = await Runtime.build(
        settings,
        model_adapter=_SilentModel(),
        run_recovery=False,
        enable_optional_backends=False,
    )
    try:
        yield rt
    finally:
        await rt.close()
        reset_settings_cache()


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True)
    (ws / "src").mkdir()
    (ws / "src" / "auth.py").write_bytes(b"def login():\n    return True\n")
    return ws


async def _requested(
    runtime: Runtime, workspace_path: Path | None
) -> CorrelationId:
    """Record a TASK_REQUESTED lineage, shaped the way the orchestrator does."""
    cid = new_correlation_id()
    payload: dict[str, Any] = {"request": {"goal": "refactor"}}
    if workspace_path is not None:
        payload["workspace_path"] = str(workspace_path)
    await runtime.ledger.append(
        LedgerEvent.create(cid, EventType.TASK_REQUESTED, payload=payload)
    )
    return cid


def _stub_dispatch(runtime: Runtime, monkeypatch: pytest.MonkeyPatch, body: Any) -> None:
    """Replace the dispatch door, auto-restored, so the drive goes nowhere."""
    monkeypatch.setattr(runtime, "_dispatch", body)


async def test_build_wires_the_real_snapshotter_into_the_recovery_engine(
    tmp_path: Path, runtime: Runtime
) -> None:
    """The engine must hold an adapter, over the state-area backup root."""
    snapshotter = runtime.recovery._snapshotter

    assert isinstance(snapshotter, WorkspaceSnapshotterAdapter)
    assert snapshotter._backup_root == (
        tmp_path / "paa_home" / "state" / "workspace_restore_backups"
    )


async def test_run_baselines_the_workspace_before_the_dispatch(
    runtime: Runtime, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mark exists before the dispatch runs — before any sandbox could mutate.

    The stub replaces the dispatch itself, so the assertion inside it is the
    earliest observation point the execution path offers: by the time any
    sandbox, worker or pipeline could touch the workspace, the checkpoint
    mark is already in ``hot_serving_recovery_marks``.
    """
    engine = runtime.recovery
    cid = await _requested(runtime, workspace)

    async def spy_dispatch(correlation_id: Any) -> SimpleNamespace:
        mark = await engine._latest_mark(cid)
        assert mark is not None
        assert mark["workspace_path"] == str(workspace)
        return SimpleNamespace(ok=True)

    _stub_dispatch(runtime, monkeypatch, spy_dispatch)

    outcome = await runtime.run(cid)

    assert outcome.ok is True
    # The mark is real and describes the tree the run started from.
    mark = await engine._latest_mark(cid)
    assert mark is not None
    snapshotter = engine._snapshotter
    assert mark["manifest_hash"] == snapshotter.manifest_hash(
        snapshotter.manifest(workspace)
    )


async def test_a_task_without_a_declared_workspace_writes_no_mark(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scratch-jail tasks have nothing to baseline — and no mark is written."""

    async def noop_dispatch(correlation_id: Any) -> SimpleNamespace:
        return SimpleNamespace(ok=True)

    _stub_dispatch(runtime, monkeypatch, noop_dispatch)
    cid = await _requested(runtime, None)

    await runtime.run(cid)

    assert await runtime.recovery._latest_mark(cid) is None


async def test_a_checkpoint_failure_never_fails_the_run(
    runtime: Runtime, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The baseline is integrity sugar: losing it degrades, never crashes.

    The projection read is the checkpoint's first dependency; making it
    explode stands in for any snapshotter failure. The run must complete as
    if nothing happened — a recoverable crash must not be traded for a
    guaranteed one.
    """

    async def exploding_project(correlation_id: Any) -> Any:
        raise RuntimeError("simulated projection failure")

    async def noop_dispatch(correlation_id: Any) -> SimpleNamespace:
        return SimpleNamespace(ok=True)

    monkeypatch.setattr(runtime, "project", exploding_project)
    _stub_dispatch(runtime, monkeypatch, noop_dispatch)
    cid = await _requested(runtime, workspace)

    outcome = await runtime.run(cid)

    assert outcome.ok is True
    assert await runtime.recovery._latest_mark(cid) is None
