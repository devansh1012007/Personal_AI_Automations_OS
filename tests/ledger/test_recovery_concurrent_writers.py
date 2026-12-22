"""Fault class 7 (spec §6.3): concurrent workspace writers vs the rollback.

INV-08 named the most dangerous interaction in the matrix: the rollback is a
full-tree restore, and a concurrent writer landing during (or right after)
the restore survived it silently — the sweep reported the tree it *intended*
to restore, never the tree it actually left. The post-restore verification
(``recovery.workspace_restore_raced``) makes the race *named* instead of
absorbed, and the next sweep settles the named residual against the same mark.

The writer interleave is injected through a snapshotter double whose
``restore`` runs hooks before and after its own convergence steps — the
mutation lands deterministically mid-restore, no sleeps, no threads.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import structlog.testing

from paa.core.types import EventType, new_correlation_id, new_session_id
from paa.ledger.events import LedgerEvent
from paa.ledger.recovery import RecoveryEngine, RecoveryOutcome
from paa.ledger.store import LedgerStore
from paa.storage.relational.database import Database
from tests.conftest import FakeSnapshotter


class RacingSnapshotter(FakeSnapshotter):
    """The shared fake plus injectable writer hooks around the restore steps.

    ``pre_restore_hooks`` run *before* the restore's own convergence steps
    (a writer whose file the restore then deletes — the tree converges);
    ``post_restore_hooks`` run *after* them (a writer whose file survives
    the restore — the race the post-restore verification exists to catch).
    Both take no arguments and write into the tree directly.
    """

    def __init__(self) -> None:
        super().__init__()
        self.pre_restore_hooks: list[Callable[[Path], None]] = []
        self.post_restore_hooks: list[Callable[[Path], None]] = []

    def restore(self, root: Path, manifest: dict[str, str]) -> list[str]:
        for hook in self.pre_restore_hooks:
            hook(root)
        changed = super().restore(root, manifest)
        for hook in self.post_restore_hooks:
            hook(root)
        return changed


async def start_task_with_workspace(
    ledger: LedgerStore, workspace: Path
) -> tuple[object, object]:
    """One mid-execution lineage whose task declared ``workspace``."""
    cid = new_correlation_id()
    sid = new_session_id()
    for etype, pl in [
        (
            EventType.TASK_REQUESTED,
            {"request": {"goal": "refactor"}, "workspace_path": str(workspace)},
        ),
        (EventType.EXECUTION_STARTED, {"step_index": 0}),
    ]:
        await ledger.append(LedgerEvent.create(cid, etype, session_id=sid, payload=pl))
    return cid, sid


class TestConcurrentWritersAgainstRollback:
    async def _seed(
        self, ledger: LedgerStore, db: Database, workspace: Path, snapshotter: RacingSnapshotter
    ) -> object:
        """Baseline the workspace the way a running task would have."""
        snapshotter.remember_tree(workspace)
        cid, _ = await start_task_with_workspace(ledger, workspace)
        eng = RecoveryEngine(ledger, db, snapshotter=snapshotter)
        await eng.checkpoint(cid, 2, workspace)
        return cid

    async def test_a_writer_landing_mid_restore_is_converged_away(
        self, ledger: LedgerStore, db: Database, tmp_path: Path
    ) -> None:
        """Writer A's half-applied edit plus writer B's mid-restore file:

        the restore is the *full-tree* convergence, so B's file written
        before the restore's steps is deleted by them, the tree ends exactly
        at the checkpoint, and the sweep reports a rollback that held.
        """
        workspace = tmp_path / "ws"
        (workspace / "src").mkdir(parents=True)
        (workspace / "src" / "auth.py").write_bytes(b"def login():\n    return True\n")
        (workspace / "README.md").write_bytes(b"# project\n")
        baseline = (workspace / "src" / "auth.py").read_bytes()
        snapshotter = RacingSnapshotter()
        await self._seed(ledger, db, workspace, snapshotter)

        # Writer A: the crash's half-applied edit (the drift that triggers
        # the restore). Writer B: a file landing mid-restore, before the
        # restore's own convergence steps reach it.
        (workspace / "src" / "auth.py").write_bytes(b"def login(:\n  # truncated")
        snapshotter.pre_restore_hooks.append(
            lambda root: (root / "rogue.tmp").write_bytes(b"written mid-restore")
        )

        report = await RecoveryEngine(ledger, db, snapshotter=snapshotter).boot_sweep()
        recovery = report.recoveries[0]

        assert recovery.outcome is RecoveryOutcome.ROLLED_BACK
        assert (workspace / "src" / "auth.py").read_bytes() == baseline
        assert not (workspace / "rogue.tmp").exists(), (
            "the restore is a full-tree convergence: a mid-restore write on "
            "its working set is reverted, and that is the machinery's contract"
        )
        assert recovery.detail is None, "a rollback that held must not claim a race"

    async def test_a_writer_racing_the_restore_is_named_not_absorbed(
        self, ledger: LedgerStore, db: Database, tmp_path: Path
    ) -> None:
        """The fail-first for class 7's post-restore verification.

        Writer B's file lands *after* the restore's steps, so the restore
        cannot converge it away. Before the fix, the sweep reported a
        completed rollback and the racing write was silently absorbed; after,
        the race is named (log + record detail + residual paths) and the
        *next* sweep settles it against the same mark with a ledger row.
        """
        workspace = tmp_path / "ws"
        (workspace / "src").mkdir(parents=True)
        (workspace / "src" / "auth.py").write_bytes(b"def login():\n    return True\n")
        (workspace / "README.md").write_bytes(b"# project\n")
        baseline = (workspace / "src" / "auth.py").read_bytes()
        snapshotter = RacingSnapshotter()
        cid = await self._seed(ledger, db, workspace, snapshotter)

        (workspace / "src" / "auth.py").write_bytes(b"def login(:\n  # truncated")
        snapshotter.post_restore_hooks.append(
            lambda root: (root / "late-writer.txt").write_bytes(b"written after restore")
        )

        with structlog.testing.capture_logs() as logs:
            first = await RecoveryEngine(ledger, db, snapshotter=snapshotter).boot_sweep()
        recovery = first.recoveries[0]

        assert recovery.outcome is RecoveryOutcome.ROLLED_BACK
        assert (workspace / "src" / "auth.py").read_bytes() == baseline
        assert (workspace / "late-writer.txt").exists(), "the race is settled later, not here"
        assert any(event["event"] == "recovery.workspace_restore_raced" for event in logs)
        assert recovery.detail is not None
        assert "raced a concurrent writer" in recovery.detail
        assert "late-writer.txt" in recovery.detail, "the residual must be named"

        # The next sweep measures the same mark, names the surviving write as
        # drift, rolls it back, and records it in the ledger: detect → name →
        # settle, never silently clobbered-and-forgotten. Writer B wrote once
        # (a one-shot race), so the hooks are cleared for the settling sweep.
        snapshotter.post_restore_hooks.clear()
        second = await RecoveryEngine(ledger, db, snapshotter=snapshotter).boot_sweep()
        settled = second.recoveries[0]
        assert settled.outcome is RecoveryOutcome.ROLLED_BACK
        assert "late-writer.txt" in settled.drifted_paths
        assert not (workspace / "late-writer.txt").exists()
        types = [e.event_type for e in await ledger.read_correlation(cid)]
        assert EventType.STATE_ROLLBACK_TRIGGERED in types
