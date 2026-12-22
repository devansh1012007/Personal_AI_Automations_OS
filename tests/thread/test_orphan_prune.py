"""The worktree orphan sweep — fault class 2's thread half (INV-08, T-303).

The crash window the engine's own sequencing leaves open:
``create_thread`` journals the mandate and the birth rows, then runs
``git worktree add``, then writes the thread record — a death between the
last two steps (or a git killed mid-add) leaves a tree under
``<home>/threads/worktrees/`` that no registration vouches for, and
nothing anywhere pruned it. These tests pin
:meth:`paa.thread.engine.ThreadEngine.prune_orphan_worktrees` against
that window and its hostile shapes, with the C6 specialist sweep's
discipline:

* a planted orphan (no record, no lineage) is removed;
* a record-backed worktree — the live thread's own tree — is never
  touched, drifted bytes or not;
* the *real* crash window (ledger rows landed, registration lost) is
  parked and logged, never deleted — v1 has no terminal state that marks
  a workspace disposable, and the sweep does not guess (the decision the
  T-303 report documents for T-308);
* the second sweep is a no-op, and an interrupted removal re-runs
  cleanly;
* hostile names cannot make the sweep reach outside the layout, a
  symlink is never followed, an unreadable ledger deletes nothing, and
  no shape makes the sweep raise — it rides the resume door
  (``run_segment``), where a cleanup must never refuse the segment it
  serves.

Everything runs offline: the shipped fake harnesses, the real subprocess
sandbox, a throwaway ledger, real host-side git.
"""

from __future__ import annotations

import shutil
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import structlog

from paa.config import PolicySettings
from paa.core.types import EventType
from paa.ledger.store import LedgerStore
from paa.thread import engine as thread_engine_module
from paa.thread.engine import ThreadEngine
from paa.thread.errors import ThreadError
from paa.thread.record import save_thread
from tests.thread.conftest import make_thread


def _plant(paa_home: Path, name: str) -> Path:
    """One orphan-shaped tree: bytes on disk, no record, no lineage."""
    target = paa_home / "threads" / "worktrees" / name
    target.mkdir(parents=True, exist_ok=True)
    (target / "notes.txt").write_text("planted\n", encoding="utf-8")
    return target


def _parked(logs: Sequence[Mapping[str, Any]], name: str) -> Mapping[str, Any]:
    """The one parked-orphan log row for ``name``, or a failing lookup."""
    rows = [
        row
        for row in logs
        if row.get("event") == "thread_engine.worktree_orphan_parked"
        and row.get("name") == name
    ]
    assert len(rows) == 1, f"expected exactly one park row for {name!r}, got {rows}"
    return rows[0]


class TestTheSweep:
    async def test_a_planted_orphan_is_removed(
        self, engine: ThreadEngine, paa_home: Path
    ) -> None:
        orphan = _plant(paa_home, str(uuid.uuid4()))
        assert await engine.prune_orphan_worktrees() == 1
        assert not orphan.exists()

    async def test_a_record_backed_worktree_survives_even_with_drifted_bytes(
        self,
        engine: ThreadEngine,
        paa_home: Path,
        git_repo: Path,
        policy: PolicySettings,
    ) -> None:
        record = await engine.create_thread(
            title="isolated tree",
            workspace=git_repo,
            policy=policy,
            default_harness="fake-alpha",
            worktree=True,
        )
        # The tree drifted (a stray file): drift on a record-backed tree is
        # the thread's business at its next checkpoint, not the sweep's.
        (Path(record.workspace) / "stray.txt").write_text("drifted\n")
        assert await engine.prune_orphan_worktrees() == 0
        assert Path(record.workspace).is_dir()
        assert (Path(record.workspace) / "stray.txt").is_file()
        assert (paa_home / "threads" / f"{record.id}.json").is_file()

    async def test_the_real_crash_window_is_parked_not_deleted(
        self,
        engine: ThreadEngine,
        ledger: LedgerStore,
        paa_home: Path,
        git_repo: Path,
        policy: PolicySettings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The exact crash product: the tree landed, the registration didn't.

        The engine writes the ledger rows, then the worktree, then the
        record file; killing the process between the last two steps (the
        INV-08 window) is simulated here by refusing the record write —
        the rows and the tree are real, produced by the real path.
        """

        def _die_before_registration(
            home: Path, record: object
        ) -> Path:  # pragma: no cover - raises before returning
            raise ThreadError("simulated death before the record file")

        monkeypatch.setattr(
            thread_engine_module, "save_thread", _die_before_registration
        )
        with pytest.raises(ThreadError, match="simulated death"):
            await engine.create_thread(
                title="the crash window",
                workspace=git_repo,
                policy=policy,
                default_harness="fake-alpha",
                worktree=True,
            )

        events = await ledger.events_since(datetime(2000, 1, 1, tzinfo=UTC))
        assert [e.event_type for e in events] == [
            EventType.MANDATE_GRANTED,
            EventType.THREAD_CREATED,
        ]
        thread_id = str(events[0].correlation_id)
        worktree = paa_home / "threads" / "worktrees" / thread_id
        assert worktree.is_dir()  # the tree is real
        assert not (paa_home / "threads" / f"{thread_id}.json").exists()

        with structlog.testing.capture_logs() as logs:
            assert await engine.prune_orphan_worktrees() == 0
        # Parked, not deleted: a birth row is not a terminal state that
        # marks the workspace disposable, and the sweep never guesses.
        assert worktree.is_dir()
        row = _parked(logs, thread_id)
        assert row["events"] == 2
        assert "no v1 terminal state" in row["reason"]

    async def test_the_second_sweep_finds_nothing(
        self, engine: ThreadEngine, paa_home: Path
    ) -> None:
        _plant(paa_home, str(uuid.uuid4()))
        _plant(paa_home, str(uuid.uuid4()))
        assert await engine.prune_orphan_worktrees() == 2
        assert await engine.prune_orphan_worktrees() == 0

    async def test_a_missing_worktrees_root_is_not_an_orphan_situation(
        self, engine: ThreadEngine, paa_home: Path
    ) -> None:
        # A fresh home with no --worktree thread ever: no tree, no rows.
        assert await engine.prune_orphan_worktrees() == 0


class TestHostileShapes:
    async def test_files_and_non_uuid_names_are_not_the_layouts_product(
        self, engine: ThreadEngine, paa_home: Path
    ) -> None:
        root = paa_home / "threads" / "worktrees"
        root.mkdir(parents=True)
        (root / "stray.txt").write_text("not a worktree")
        (root / "not-a-thread-id").mkdir()
        # Neither shape is a thread id's own (a uuid) — the sweep deletes
        # only the layout's own product, never everything it finds.
        assert await engine.prune_orphan_worktrees() == 0
        assert (root / "stray.txt").exists()
        assert (root / "not-a-thread-id").is_dir()

    async def test_a_traversal_spelling_name_stays_inside_the_root(
        self, engine: ThreadEngine, paa_home: Path, tmp_path: Path
    ) -> None:
        # A hostile *name component*: the sweep's paths come from listing
        # the root, so the name is a literal child — and not a uuid, so it
        # is not even the layout's product. Nothing is removed, and no
        # shape of the name can reach outside the root.
        planted = _plant(paa_home, "..%2f..%2fescape")
        outside = tmp_path / "outside"
        outside.mkdir()
        assert await engine.prune_orphan_worktrees() == 0
        assert planted.is_dir()
        assert outside.is_dir() and list(outside.iterdir()) == []

    async def test_a_symlinked_worktree_is_never_followed_out(
        self, engine: ThreadEngine, paa_home: Path, tmp_path: Path
    ) -> None:
        target = tmp_path / "secret-tree"
        target.mkdir()
        (target / "keep.txt").write_text("outside the root")
        root = paa_home / "threads" / "worktrees"
        root.mkdir(parents=True)
        (root / str(uuid.uuid4())).symlink_to(target, target_is_directory=True)
        # The sweep neither follows the link (the secret tree is untouched)
        # nor deletes through it — its reach ends at the layout's root.
        assert await engine.prune_orphan_worktrees() == 0
        assert (target / "keep.txt").exists()
        assert next(iter(root.iterdir())).is_symlink()

    async def test_a_record_backed_non_uuid_name_survives(
        self, engine: ThreadEngine, paa_home: Path
    ) -> None:
        # A hand-edited record with a non-uuid id: the registration check
        # precedes the shape check, so its tree is never the sweep's.
        record = make_thread().model_copy(update={"id": "hand-named-thread"})
        save_thread(paa_home, record)
        tree = _plant(paa_home, "hand-named-thread")
        assert await engine.prune_orphan_worktrees() == 0
        assert tree.is_dir()

    @pytest.mark.skipif(
        __import__("os").geteuid() == 0,
        reason="root removes through mode-000 directories, so the refusal "
        "under test cannot be produced as root",
    )
    async def test_an_unremovable_orphan_is_logged_not_raised(
        self, engine: ThreadEngine, paa_home: Path
    ) -> None:
        orphan = _plant(paa_home, str(uuid.uuid4()))
        orphan.chmod(0o000)
        # A tree the sweep cannot remove is a warning and a survivor —
        # never a raised exception out of a sweep that rides the resume.
        with structlog.testing.capture_logs() as logs:
            assert await engine.prune_orphan_worktrees() == 0
        assert orphan.exists()
        assert any(
            row.get("event") == "thread_engine.worktree_removal_failed"
            for row in logs
        )
        orphan.chmod(0o700)


class TestTheDegrade:
    async def test_an_unreadable_ledger_deletes_nothing_and_raises_nothing(
        self,
        engine: ThreadEngine,
        ledger: LedgerStore,
        paa_home: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # A ledger that cannot answer: the sweep cannot positively say
        # "no lineage", so it deletes nothing — unknown is not an orphan
        # verdict — and raises nothing.
        orphan = _plant(paa_home, str(uuid.uuid4()))

        async def _dead_store(*args: object, **kwargs: object) -> list[object]:
            raise RuntimeError("the store is down")

        monkeypatch.setattr(ledger, "read_correlation", _dead_store)
        with structlog.testing.capture_logs() as logs:
            assert await engine.prune_orphan_worktrees() == 0
        assert orphan.is_dir()
        assert any(
            row.get("event") == "thread_engine.worktree_sweep_read_failed"
            for row in logs
        )

    async def test_an_interrupted_cleanup_reruns_cleanly(
        self,
        engine: ThreadEngine,
        paa_home: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A removal that died partway is finished by the next sweep.

        The interruption is a process death mid-``rmtree`` — half the
        tree gone, the sweep itself dead. Simulated here by a removal
        that takes one file and then fails; the sweep that follows (the
        next resume) completes it, which is the re-run discipline the
        sweep must have to be safe at its wiring point.
        """
        orphan = _plant(paa_home, str(uuid.uuid4()))
        (orphan / "second.txt").write_text("also planted\n", encoding="utf-8")

        def _dies_mid_removal(path: str, *args: object, **kwargs: object) -> None:
            (Path(path) / "notes.txt").unlink(missing_ok=True)
            raise OSError("simulated death mid-removal")

        monkeypatch.setattr(shutil, "rmtree", _dies_mid_removal)
        with structlog.testing.capture_logs() as logs:
            assert await engine.prune_orphan_worktrees() == 0
        assert orphan.is_dir()  # the half-removed tree survives the failure
        assert not (orphan / "notes.txt").exists()  # the death was real
        assert any(
            row.get("event") == "thread_engine.worktree_removal_failed"
            for row in logs
        )

        monkeypatch.undo()
        assert await engine.prune_orphan_worktrees() == 1
        assert not orphan.exists()


class TestTheWiring:
    """The sweep rides the resume door — and never blocks it."""

    async def test_a_segment_run_sweeps_the_orphans(
        self,
        engine: ThreadEngine,
        paa_home: Path,
        workspace: Path,
        policy: PolicySettings,
    ) -> None:
        record = await engine.create_thread(
            title="the sweep rides the resume",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        orphan = _plant(paa_home, str(uuid.uuid4()))
        outcome = await engine.run_segment(record.id)
        assert outcome.exit_code == 0
        assert not orphan.exists()

    async def test_a_sweep_that_raises_never_blocks_the_segment(
        self,
        engine: ThreadEngine,
        paa_home: Path,
        workspace: Path,
        policy: PolicySettings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        record = await engine.create_thread(
            title="the sweep degrades",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )

        async def _explodes(*args: object, **kwargs: object) -> int:
            raise RuntimeError("the sweep exploded")

        monkeypatch.setattr(engine, "prune_orphan_worktrees", _explodes)
        with structlog.testing.capture_logs() as logs:
            outcome = await engine.run_segment(record.id)
        assert outcome.exit_code == 0
        assert any(
            row.get("event") == "thread_engine.worktree_prune_failed"
            for row in logs
        )
