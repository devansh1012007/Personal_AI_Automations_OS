"""Crash recovery: boot sweep, workspace reconciliation, rollback.

This file covers DoD item 1 — "forcing a hard system termination mid-execution
resolves perfectly on boot to the exact pre-crash state through ledger replay".

Crashes are simulated by closing the Database mid-lineage and reopening it,
which is exactly what a power cut looks like to SQLite in WAL mode: committed
transactions survive, uncommitted ones vanish.
"""

from __future__ import annotations

import hashlib
import types
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
import structlog.testing

from paa.core.types import EventType, new_correlation_id, new_session_id
from paa.ledger.events import LedgerEvent, is_blobbed_payload, maybe_blob_payload
from paa.ledger.recovery import (
    RecoveryEngine,
    RecoveryOutcome,
    _session_uuid,
    find_interrupted_pipeline_calls,
)
from paa.ledger.replay import TaskPhase, TaskProjection, apply_event, project
from paa.ledger.store import LedgerStore
from paa.pipelines.journal import CallJournal
from paa.storage.relational.database import Database
from paa.validation.workspace import WorkspaceSnapshotterAdapter
from tests.conftest import FakeSnapshotter, RecordingRequeuer


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """A small source tree.

    Written as bytes so the on-disk content is exactly what the manifest
    hashes — Windows text-mode newline translation would otherwise make every
    file look drifted.
    """
    ws = tmp_path / "workspace"
    (ws / "src").mkdir(parents=True)
    (ws / "src" / "auth.py").write_bytes(b"def login():\n    return True\n")
    (ws / "README.md").write_bytes(b"# project\n")
    return ws


def engine(
    ledger: LedgerStore,
    db: Database,
    snapshotter: FakeSnapshotter | None = None,
    requeuer: RecordingRequeuer | None = None,
    **kw,
) -> RecoveryEngine:
    return RecoveryEngine(ledger, db, snapshotter=snapshotter, requeuer=requeuer, **kw)


async def start_task(ledger: LedgerStore, *, workspace: Path | None = None):
    """Drive a lineage up to mid-execution, where a crash would hurt most."""
    cid = new_correlation_id()
    sid = new_session_id()
    payload = {"request": {"goal": "refactor"}}
    if workspace:
        payload["workspace_path"] = str(workspace)

    for etype, pl in [
        (EventType.TASK_REQUESTED, payload),
        (EventType.CONTEXT_HYDRATED, {"context_packet": {"density": 0.9}}),
        (EventType.PLAN_COMPILED, {"execution_steps": [{"id": 0}, {"id": 1}]}),
        (EventType.POLICY_CLEARED, {"decision": "STATUS_APPROVED"}),
    ]:
        await ledger.append(LedgerEvent.create(cid, etype, session_id=sid, payload=pl))
    return cid, sid


class TestBootSweep:
    async def test_clean_system_sweeps_empty(self, ledger: LedgerStore, db: Database) -> None:
        report = await engine(ledger, db).boot_sweep()
        assert report.scanned == 0
        assert report.recoveries == []

    async def test_in_flight_task_is_resumed(
        self, ledger: LedgerStore, db: Database, requeuer: RecordingRequeuer
    ) -> None:
        cid, _ = await start_task(ledger)
        await ledger.append(
            LedgerEvent.create(cid, EventType.EXECUTION_STARTED, payload={"step_index": 0})
        )

        report = await engine(ledger, db, requeuer=requeuer).boot_sweep()

        assert report.scanned == 1
        assert report.count(RecoveryOutcome.RESUMED) == 1
        assert len(requeuer.calls) == 1
        assert requeuer.calls[0]["payload"]["recovered"] is True
        assert requeuer.calls[0]["payload"]["resume_phase"] == TaskPhase.EXECUTING.value

    async def test_completed_task_is_not_swept(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        cid, _ = await start_task(ledger)
        await ledger.append(LedgerEvent.create(cid, EventType.MUTATION_COMMITTED))
        report = await engine(ledger, db).boot_sweep()
        assert report.scanned == 0

    async def test_human_gate_stays_parked(
        self, ledger: LedgerStore, db: Database, requeuer: RecordingRequeuer
    ) -> None:
        """A crash must never be treated as approval."""
        cid, _ = await start_task(ledger)
        await ledger.append(
            LedgerEvent.create(
                cid,
                EventType.AWAITING_HUMAN_ATTESTATION,
                payload={"reason": "deletes production files"},
            )
        )

        report = await engine(ledger, db, requeuer=requeuer).boot_sweep()

        assert report.count(RecoveryOutcome.PARKED_HUMAN) == 1
        assert requeuer.calls == [], "a parked task must not be re-queued"

    async def test_retry_ceiling_abandons(
        self, ledger: LedgerStore, db: Database, requeuer: RecordingRequeuer
    ) -> None:
        cid, _ = await start_task(ledger)
        for attempt in range(4):
            await ledger.append(
                LedgerEvent.create(
                    cid, EventType.EXECUTION_STARTED, attempt=attempt, payload={"step_index": 0}
                )
            )

        report = await engine(ledger, db, requeuer=requeuer, max_attempts=3).boot_sweep()

        assert report.count(RecoveryOutcome.ABANDONED) == 1
        assert requeuer.calls == []
        assert (await project(ledger, cid)).phase is TaskPhase.ABANDONED

    async def test_sweep_is_idempotent(
        self, ledger: LedgerStore, db: Database, requeuer: RecordingRequeuer
    ) -> None:
        """A crash during recovery is possible; running it twice must be safe."""
        cid, _ = await start_task(ledger)
        await ledger.append(
            LedgerEvent.create(cid, EventType.EXECUTION_STARTED, payload={"step_index": 0})
        )

        eng = engine(ledger, db, requeuer=requeuer)
        first = await eng.boot_sweep()
        count_after_first = await ledger.count()
        second = await eng.boot_sweep()

        assert first.count(RecoveryOutcome.RESUMED) == 1
        assert second.count(RecoveryOutcome.RESUMED) == 1
        # A re-sweep writes nothing: _record_sweep suppresses the audit event
        # when the newest event in the lineage is already
        # RECOVERY_REPLAY_COMPLETED. Discriminator dedupe cannot do this —
        # appending the sweep event itself bumps state_version, so the next
        # sweep's "sweep-vN" discriminator is always new and would dedupe
        # nothing.
        assert await ledger.count() == count_after_first

    async def test_one_bad_lineage_does_not_abort_the_sweep(
        self, ledger: LedgerStore, db: Database, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # `_good_a`/`_good_b` exist to be *scanned*: only `bad` is referenced, and
        # the sweep must survive it. The leading underscore marks them as
        # deliberately unused.
        _good_a, _ = await start_task(ledger)
        bad, _ = await start_task(ledger)
        _good_b, _ = await start_task(ledger)

        eng = engine(ledger, db)
        original = eng.recover_correlation

        async def explode(head):
            if head.correlation_id == bad:
                raise RuntimeError("simulated corruption")
            return await original(head)

        monkeypatch.setattr(eng, "recover_correlation", explode)
        report = await eng.boot_sweep()

        assert report.scanned == 3
        assert report.count(RecoveryOutcome.UNRECOVERABLE) == 1
        assert report.count(RecoveryOutcome.RESUMED) == 2

    async def test_chain_problems_are_reported(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        cid, _ = await start_task(ledger)
        await db.execute(
            "UPDATE system_state_ledger SET payload='{\"tampered\":1}' "
            "WHERE correlation_id = ? AND state_version = 2",
            (str(cid),),
        )
        report = await engine(ledger, db).boot_sweep()
        assert str(cid) in report.chain_problems


class TestTheSweepEventSession:
    """The sweep event names the session the lineage was running under.

    The projection carries the session id as *text* and the event carries it
    as a UUID, so the conversion happens at the boundary. The case worth
    pinning is the one where there is no session at all: an empty string is
    not a session id, and handing it to the event's validation used to cost
    the lineage its recovery record.
    """

    async def test_the_sweep_event_carries_the_session_id(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        cid, sid = await start_task(ledger)
        await ledger.append(
            LedgerEvent.create(cid, EventType.EXECUTION_STARTED, payload={"step_index": 0})
        )

        await engine(ledger, db).boot_sweep()

        sweep = [
            e
            for e in await ledger.read_correlation(cid)
            if e.event_type is EventType.RECOVERY_REPLAY_COMPLETED
        ]
        assert len(sweep) == 1
        assert sweep[0].session_id == sid

    async def test_a_lineage_without_a_session_is_still_swept(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        """No session must not mean "no sweep".

        A projection whose session id is the empty string is a projection
        with no session. The sweep event it produces must say so — by
        carrying no session — rather than carrying a value that is not one.
        """
        cid, _ = await start_task(ledger)
        await ledger.append(
            LedgerEvent.create(cid, EventType.EXECUTION_STARTED, payload={"step_index": 0})
        )
        # The snapshot is how a projection reaches the sweep with a session
        # id that was never set: it is replayed as-is, empty string and all.
        # The empty ``step_attempts`` map is the new-format contract (#323):
        # a snapshot whose dump lacks the field is a legacy cache miss and
        # replays from genesis, so a fixture that wants the as-is replay
        # must carry the field — empty, which is the truth for this lineage.
        await ledger.save_snapshot(
            cid,
            5,
            {
                "correlation_id": str(cid),
                "session_id": "",
                "phase": "EXECUTING",
                "step_attempts": {},
            },
        )

        report = await engine(ledger, db).boot_sweep()

        assert report.count(RecoveryOutcome.RESUMED) == 1
        sweep = [
            e
            for e in await ledger.read_correlation(cid)
            if e.event_type is EventType.RECOVERY_REPLAY_COMPLETED
        ]
        assert len(sweep) == 1
        assert sweep[0].session_id is None

    async def test_a_session_less_sweep_event_survives_replay(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        """The event has to be one the ledger *understands*, not just accepts.

        Appending it is the easy half. The other half is that replay folds it
        without complaint: a sweep event carries no phase change and no
        session, so the lineage it lands on is exactly the lineage the sweep
        found.
        """
        cid, _ = await start_task(ledger)
        await ledger.append(
            LedgerEvent.create(cid, EventType.EXECUTION_STARTED, payload={"step_index": 0})
        )
        # The new-format snapshot contract (#323): the empty ``step_attempts``
        # map makes this a current-format snapshot, replayed as-is — the
        # empty string and all of the pin below.
        await ledger.save_snapshot(
            cid,
            5,
            {
                "correlation_id": str(cid),
                "session_id": "",
                "phase": "EXECUTING",
                "step_attempts": {},
            },
        )

        await engine(ledger, db).boot_sweep()

        (sweep,) = [
            e
            for e in await ledger.read_correlation(cid)
            if e.event_type is EventType.RECOVERY_REPLAY_COMPLETED
        ]

        projection = await project(ledger, cid)
        # The sweep event was folded in: the projection is at its version.
        assert projection.state_version == sweep.state_version
        # It is a known, phase-neutral event — not one this build failed to
        # interpret, and not one that moved the lifecycle.
        assert projection.unknown_events == []
        assert projection.phase is TaskPhase.EXECUTING
        # And it invented no session: the projection still has none.
        assert projection.session_id == ""

    async def test_a_session_less_sweep_event_does_not_erase_the_sessions_session(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        """The head's session belongs to the lineage, not to the last event.

        The head upsert coalesces a null session away, so an event that
        carries no session cannot take the lineage's session with it.
        """
        cid, sid = await start_task(ledger)
        await ledger.append(
            LedgerEvent.create(cid, EventType.EXECUTION_STARTED, payload={"step_index": 0})
        )
        # Same new-format contract as the two pins above: the field is
        # present and empty, so the snapshot is a hit and the head's session
        # — not the last event's — is what the sweep reads.
        await ledger.save_snapshot(
            cid,
            5,
            {
                "correlation_id": str(cid),
                "session_id": "",
                "phase": "EXECUTING",
                "step_attempts": {},
            },
        )

        await engine(ledger, db).boot_sweep()

        (sweep,) = [
            e
            for e in await ledger.read_correlation(cid)
            if e.event_type is EventType.RECOVERY_REPLAY_COMPLETED
        ]
        assert sweep.session_id is None

        head = await ledger.head(cid)
        assert head is not None
        assert head.session_id == sid


class TestTheSessionConversion:
    """The text-to-UUID conversion at the boundary, on its own terms.

    ``TaskProjection.session_id`` is typed ``str | None`` — it is a replayed
    field and the projection has to stay JSON-serialisable — so the value
    that reaches the conversion is *text*, and the conversion has to decide
    what a given text means. These are the decisions, stated once.
    """

    def test_a_session_id_becomes_a_uuid(self) -> None:
        sid = new_session_id()
        projection = TaskProjection(correlation_id=str(new_correlation_id()), session_id=str(sid))
        assert _session_uuid(projection) == sid

    def test_no_session_is_none(self) -> None:
        projection = TaskProjection(correlation_id=str(new_correlation_id()))
        assert _session_uuid(projection) is None

    def test_an_empty_session_is_none(self) -> None:
        """Not a session id — so not a session.

        The empty string is a degenerate spelling of "no session", and it is
        the one value the old ``and`` idiom got wrong: it passed the empty
        string straight through to the event, where the validation rejected
        it and the lineage lost its recovery record.
        """
        projection = TaskProjection(correlation_id=str(new_correlation_id()), session_id="")
        assert _session_uuid(projection) is None

    def test_a_malformed_session_is_refused_rather_than_dropped(self) -> None:
        """Corruption is not an absent session.

        A value that is neither empty nor a UUID cannot be named, and an
        audit event that claims "no session" for it would be a lie. The
        conversion raises instead, and the sweep reports the lineage as
        unrecoverable.
        """
        projection = TaskProjection(
            correlation_id=str(new_correlation_id()), session_id="not-a-uuid"
        )
        with pytest.raises(ValueError):
            _session_uuid(projection)


class TestWorkspaceReconciliation:
    async def test_untouched_workspace_reports_no_drift(
        self,
        ledger: LedgerStore,
        db: Database,
        workspace: Path,
        snapshotter: FakeSnapshotter,
        requeuer: RecordingRequeuer,
    ) -> None:
        cid, _ = await start_task(ledger, workspace=workspace)
        eng = engine(ledger, db, snapshotter, requeuer)
        await eng.checkpoint(cid, 4, workspace)
        await ledger.append(
            LedgerEvent.create(cid, EventType.EXECUTION_STARTED, payload={"step_index": 0})
        )

        report = await eng.boot_sweep()

        assert report.count(RecoveryOutcome.RESUMED) == 1
        assert report.recoveries[0].drifted_paths == []

    async def test_drift_triggers_rollback(
        self,
        ledger: LedgerStore,
        db: Database,
        workspace: Path,
        snapshotter: FakeSnapshotter,
        requeuer: RecordingRequeuer,
    ) -> None:
        """The core sad-path: a crash left a half-written file on disk."""
        cid, _ = await start_task(ledger, workspace=workspace)
        original = (workspace / "src" / "auth.py").read_bytes()
        snapshotter.remember_tree(workspace)

        eng = engine(ledger, db, snapshotter, requeuer)
        await eng.checkpoint(cid, 4, workspace)
        await ledger.append(
            LedgerEvent.create(cid, EventType.EXECUTION_STARTED, payload={"step_index": 0})
        )

        # Simulate the crash: a partial write plus an orphaned temp file.
        (workspace / "src" / "auth.py").write_bytes(b"def login(:\n  # truncated")
        (workspace / "src" / ".tmp_partial").write_bytes(b"garbage")

        report = await eng.boot_sweep()
        recovery = report.recoveries[0]

        assert recovery.outcome is RecoveryOutcome.ROLLED_BACK
        assert "src/auth.py" in recovery.drifted_paths
        assert "src/.tmp_partial" in recovery.drifted_paths
        # Orphan removed, original bytes restored exactly.
        assert not (workspace / "src" / ".tmp_partial").exists()
        assert (workspace / "src" / "auth.py").read_bytes() == original

    async def test_rollback_is_recorded_in_the_ledger(
        self,
        ledger: LedgerStore,
        db: Database,
        workspace: Path,
        snapshotter: FakeSnapshotter,
    ) -> None:
        cid, _ = await start_task(ledger, workspace=workspace)
        snapshotter.remember_tree(workspace)

        eng = engine(ledger, db, snapshotter)
        await eng.checkpoint(cid, 4, workspace)
        await ledger.append(LedgerEvent.create(cid, EventType.EXECUTION_STARTED))
        (workspace / "README.md").write_bytes(b"corrupted")

        await eng.boot_sweep()

        types = [e.event_type for e in await ledger.read_correlation(cid)]
        assert EventType.STATE_ROLLBACK_TRIGGERED in types
        assert EventType.RECOVERY_REPLAY_COMPLETED in types

    async def test_missing_checkpoint_is_not_an_error(
        self, ledger: LedgerStore, db: Database, workspace: Path, snapshotter: FakeSnapshotter
    ) -> None:
        """Tasks that never touched disk are the common case."""
        cid, _ = await start_task(ledger, workspace=workspace)
        await ledger.append(LedgerEvent.create(cid, EventType.EXECUTION_STARTED))

        report = await engine(ledger, db, snapshotter).boot_sweep()
        assert report.count(RecoveryOutcome.RESUMED) == 1

    async def test_deleted_workspace_is_survivable(
        self, ledger: LedgerStore, db: Database, workspace: Path, snapshotter: FakeSnapshotter
    ) -> None:
        import shutil

        cid, _ = await start_task(ledger, workspace=workspace)
        eng = engine(ledger, db, snapshotter)
        await eng.checkpoint(cid, 4, workspace)
        await ledger.append(LedgerEvent.create(cid, EventType.EXECUTION_STARTED))
        shutil.rmtree(workspace)

        report = await eng.boot_sweep()
        assert report.scanned == 1  # reported, not crashed


class TestResumeCheckpointsTheWorkspace:
    """The restore path was dead wiring in production.

    Nothing outside tests ever called :meth:`RecoveryEngine.checkpoint`,
    so ``_reconcile_workspace`` always saw "no mark" and drift could
    never be detected — the tests above had to write the mark by hand.
    The sweep now checkpoints the workspace of every lineage it
    re-queues: the re-queue is the last stop before a sandbox may mutate
    the tree again, and the mark it leaves is the baseline the *next*
    crash's drift is measured against. The first sweep of a lineage
    cannot detect drift (no baseline exists yet); it establishes one.
    """

    async def test_resume_writes_the_checkpoint_the_next_crash_needs(
        self,
        ledger: LedgerStore,
        db: Database,
        workspace: Path,
        snapshotter: FakeSnapshotter,
        requeuer: RecordingRequeuer,
    ) -> None:
        original = (workspace / "src" / "auth.py").read_bytes()
        snapshotter.remember_tree(workspace)
        cid, _ = await start_task(ledger, workspace=workspace)
        await ledger.append(
            LedgerEvent.create(cid, EventType.EXECUTION_STARTED, payload={"step_index": 0})
        )

        # First boot: the sweep resumes the task and — the fix — records
        # the baseline the next crash will be measured against.
        report = await engine(ledger, db, snapshotter, requeuer).boot_sweep()
        assert report.count(RecoveryOutcome.RESUMED) == 1
        assert (
            await db.fetch_value(
                "SELECT COUNT(*) FROM hot_serving_recovery_marks WHERE correlation_id = ?",
                (str(cid),),
            )
            == 1
        )

        # Second crash, this time with half-applied edits on disk.
        (workspace / "src" / "auth.py").write_bytes(b"def login(:\n  # truncated")
        (workspace / "src" / ".tmp_partial").write_bytes(b"garbage")

        second = await engine(ledger, db, snapshotter, requeuer).boot_sweep()
        recovery = second.recoveries[0]

        # The restore path fires without any hand-written checkpoint.
        assert recovery.outcome is RecoveryOutcome.ROLLED_BACK
        assert "src/auth.py" in recovery.drifted_paths
        assert "src/.tmp_partial" in recovery.drifted_paths
        assert (workspace / "src" / ".tmp_partial").exists() is False
        assert (workspace / "src" / "auth.py").read_bytes() == original
        types = [e.event_type for e in await ledger.read_correlation(cid)]
        assert EventType.STATE_ROLLBACK_TRIGGERED in types

    async def test_parked_task_is_not_checkpointed(
        self,
        ledger: LedgerStore,
        db: Database,
        workspace: Path,
        snapshotter: FakeSnapshotter,
    ) -> None:
        """A parked task is not re-queued, so nothing may mutate its tree:
        checkpointing it would only pin state the human has not yet seen."""
        cid, _ = await start_task(ledger, workspace=workspace)
        await ledger.append(
            LedgerEvent.create(
                cid, EventType.AWAITING_HUMAN_ATTESTATION, payload={"reason": "gate"}
            )
        )

        report = await engine(ledger, db, snapshotter).boot_sweep()

        assert report.count(RecoveryOutcome.PARKED_HUMAN) == 1
        assert (
            await db.fetch_value(
                "SELECT COUNT(*) FROM hot_serving_recovery_marks WHERE correlation_id = ?",
                (str(cid),),
            )
            == 0
        )

    async def test_the_baseline_after_a_rollback_is_the_restored_tree(
        self,
        ledger: LedgerStore,
        db: Database,
        workspace: Path,
        snapshotter: FakeSnapshotter,
        requeuer: RecordingRequeuer,
    ) -> None:
        """The mark that follows a rollback pins the *restored* tree.

        ``_checkpoint_for_resume`` runs after ``_reconcile_workspace`` and
        before ``_requeue``: the mark a resumed lineage leaves is the
        baseline the next crash's drift is measured against. The ordering
        is the whole claim — taken pre-restore, that same call would
        overwrite the baseline with the drifted tree it is about to fix,
        and every later sweep would roll the restored tree back to the
        drifted one, forever. The full lifecycle is the tripwire:
        resume, crash, rollback, resume — and the third sweep is clean,
        with the latest mark equal to the restored tree's actual hash.
        """
        original = (workspace / "src" / "auth.py").read_bytes()
        snapshotter.remember_tree(workspace)
        cid, _ = await start_task(ledger, workspace=workspace)
        await ledger.append(
            LedgerEvent.create(cid, EventType.EXECUTION_STARTED, payload={"step_index": 0})
        )

        eng = engine(ledger, db, snapshotter, requeuer)
        first = await eng.boot_sweep()
        assert first.count(RecoveryOutcome.RESUMED) == 1

        # The crash: half-applied edits on disk.
        (workspace / "src" / "auth.py").write_bytes(b"def login(:\n  # truncated")
        (workspace / "src" / ".tmp_partial").write_bytes(b"garbage")
        second = await eng.boot_sweep()
        assert second.recoveries[0].outcome is RecoveryOutcome.ROLLED_BACK
        assert (workspace / "src" / "auth.py").read_bytes() == original

        # The third sweep reads the baseline the second one left behind:
        # no drift, because that mark was taken *after* the restore.
        third = await eng.boot_sweep()
        assert third.recoveries[0].outcome is RecoveryOutcome.RESUMED
        assert third.recoveries[0].drifted_paths == []

        mark = await eng._latest_mark(cid)
        assert mark is not None
        restored_hash = snapshotter.manifest_hash(snapshotter.manifest(workspace))
        assert mark["manifest_hash"] == restored_hash


class TestHardCrashSimulation:
    """Kill the process, reopen the database, prove nothing was lost."""

    @pytest.mark.chaos
    async def test_state_survives_process_death(self, tmp_path: Path) -> None:
        db_path = tmp_path / "crash.db"
        cid = new_correlation_id()

        db1 = Database(db_path)
        await db1.connect()
        ledger1 = LedgerStore(db1)
        # Per-step events share an event type, so they need a discriminator to
        # avoid being deduplicated into one another.
        for etype, pl, disc in [
            (EventType.TASK_REQUESTED, {"request": {"goal": "x"}}, None),
            (EventType.CONTEXT_HYDRATED, {"context_packet": {}}, None),
            (EventType.PLAN_COMPILED, {"execution_steps": [{"id": 0}, {"id": 1}]}, None),
            (EventType.EXECUTION_STARTED, {"step_index": 0}, "step-0"),
            (EventType.EXECUTION_COMPLETED, {"step_index": 0, "tokens_consumed": 99}, "step-0"),
            (EventType.EXECUTION_STARTED, {"step_index": 1}, "step-1"),
        ]:
            await ledger1.append(
                LedgerEvent.create(cid, etype, payload=pl, discriminator=disc)
            )
        before = await project(ledger1, cid)
        await db1.close()  # <-- the "crash"

        db2 = Database(db_path)
        await db2.connect()
        ledger2 = LedgerStore(db2)
        try:
            after = await project(ledger2, cid)

            assert after.model_dump() == before.model_dump()
            assert after.phase is TaskPhase.EXECUTING
            assert after.completed_steps == [0]
            assert after.current_step_index == 1
            assert after.tokens_consumed == 99

            ok, problems = await ledger2.verify_chain(cid)
            assert ok, problems

            report = await RecoveryEngine(ledger2, db2).boot_sweep()
            assert report.count(RecoveryOutcome.RESUMED) == 1
        finally:
            await db2.close()

    @pytest.mark.chaos
    async def test_many_lineages_recover_independently(self, tmp_path: Path) -> None:
        db_path = tmp_path / "multi.db"
        db1 = Database(db_path)
        await db1.connect()
        ledger1 = LedgerStore(db1)

        committed, in_flight, gated = [], [], []
        for i in range(15):
            cid = new_correlation_id()
            await ledger1.append(
                LedgerEvent.create(cid, EventType.TASK_REQUESTED, payload={"i": i})
            )
            await ledger1.append(LedgerEvent.create(cid, EventType.EXECUTION_STARTED))
            if i % 3 == 0:
                await ledger1.append(LedgerEvent.create(cid, EventType.MUTATION_COMMITTED))
                committed.append(cid)
            elif i % 3 == 1:
                await ledger1.append(
                    LedgerEvent.create(cid, EventType.AWAITING_HUMAN_ATTESTATION)
                )
                gated.append(cid)
            else:
                in_flight.append(cid)
        await db1.close()

        db2 = Database(db_path)
        await db2.connect()
        try:
            requeuer = RecordingRequeuer()
            report = await RecoveryEngine(
                LedgerStore(db2), db2, requeuer=requeuer
            ).boot_sweep()

            assert report.scanned == len(in_flight) + len(gated)
            assert report.count(RecoveryOutcome.RESUMED) == len(in_flight)
            assert report.count(RecoveryOutcome.PARKED_HUMAN) == len(gated)
            requeued = {uuid.UUID(c["payload"]["correlation_id"]) for c in requeuer.calls}
            assert requeued == set(in_flight)
        finally:
            await db2.close()

    @pytest.mark.chaos
    async def test_uncommitted_transaction_leaves_no_trace(self, tmp_path: Path) -> None:
        """A crash mid-transaction must not leave a partial event."""
        db_path = tmp_path / "partial.db"
        cid = new_correlation_id()

        db1 = Database(db_path)
        await db1.connect()
        ledger1 = LedgerStore(db1)
        await ledger1.append(LedgerEvent.create(cid, EventType.TASK_REQUESTED))

        with pytest.raises(RuntimeError, match="power loss"):
            async with db1.transaction() as conn:
                await conn.execute(
                    "INSERT INTO system_state_ledger (event_id, correlation_id, state_version,"
                    " idempotency_key, event_type, execution_mode, payload, prev_hash,"
                    " event_hash, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        str(uuid.uuid4()), str(cid), 2, "half-written",
                        EventType.PLAN_COMPILED.value, "STANDARD", "{}",
                        "0" * 64, "f" * 64, "2026-01-01T00:00:00+00:00",
                    ),
                )
                raise RuntimeError("power loss")
        await db1.close()

        db2 = Database(db_path)
        await db2.connect()
        try:
            ledger2 = LedgerStore(db2)
            assert await ledger2.count() == 1
            ok, problems = await ledger2.verify_chain(cid)
            assert ok, problems
        finally:
            await db2.close()


class TestCheckpointing:
    async def test_checkpoint_records_a_mark(
        self, ledger: LedgerStore, db: Database, workspace: Path, snapshotter: FakeSnapshotter
    ) -> None:
        cid = new_correlation_id()
        digest = await engine(ledger, db, snapshotter).checkpoint(cid, 1, workspace)

        assert len(digest) == 64
        stored = await db.fetch_value(
            "SELECT manifest_hash FROM hot_serving_recovery_marks WHERE correlation_id = ?",
            (str(cid),),
        )
        assert stored == digest

    async def test_checkpoint_without_snapshotter_degrades(
        self, ledger: LedgerStore, db: Database, workspace: Path
    ) -> None:
        assert await engine(ledger, db).checkpoint(new_correlation_id(), 1, workspace) == ""

    async def test_latest_checkpoint_wins(
        self, ledger: LedgerStore, db: Database, workspace: Path, snapshotter: FakeSnapshotter
    ) -> None:
        cid = new_correlation_id()
        eng = engine(ledger, db, snapshotter)
        await eng.checkpoint(cid, 1, workspace)
        (workspace / "new.txt").write_text("added", encoding="utf-8")
        second = await eng.checkpoint(cid, 5, workspace)

        mark = await eng._latest_mark(cid)
        assert mark["state_version"] == 5
        assert mark["manifest_hash"] == second


class _MemoryBlobStore:
    """The two-method blob contract over a dict (the effects suite's double).

    Content-addressed and in-memory; ``get`` raises the cold lake's own
    ``NotFound`` so the resolution paths see the real error vocabulary
    rather than a ``KeyError`` no production store raises.
    """

    def __init__(self) -> None:
        self._blobs: dict[str, bytes] = {}

    def put(self, data: bytes, *, compress: bool = True) -> object:
        digest = hashlib.sha256(data).hexdigest()
        self._blobs[digest] = data
        return types.SimpleNamespace(sha256=digest)

    def get(self, digest: str) -> bytes:
        from paa.storage.coldlake.errors import NotFound

        if digest not in self._blobs:
            raise NotFound("blob not found", substrate="memory")
        return self._blobs[digest]


class _TamperingBlobStore:
    """A seeded store whose read-backs lie about their own bytes.

    ``put`` seeds it with the real bytes and mints the honest digest;
    ``get`` serves *different* bytes of the same length, so the size
    check inside :func:`read_blob_bytes` passes and the sha256
    recomputation fails — the one corruption a size check cannot catch,
    and the reason the resolver re-hashes before returning anything.
    The ``get_attempts`` counter is what makes the sweep-threading
    regression below observable: an engine that accepted ``blob_store=``
    and then dropped it on the floor would never consult the store at
    all, and the suite could not tell.
    """

    def __init__(self) -> None:
        self._blobs: dict[str, bytes] = {}
        self.get_attempts = 0

    def put(self, data: bytes, *, compress: bool = True) -> object:
        digest = hashlib.sha256(data).hexdigest()
        self._blobs[digest] = data
        return types.SimpleNamespace(sha256=digest)

    def get(self, digest: str) -> bytes:
        self.get_attempts += 1
        data = self._blobs[digest]
        # Same length, different content: bit-flipped bytes the
        # descriptor's size_bytes cannot tell apart from the truth.
        return bytes(b ^ 0xFF for b in data)


async def _run_with_blobbed_outcome(ledger: LedgerStore) -> tuple[uuid.UUID, _MemoryBlobStore]:
    """One journalled run whose only call completed with an oversized result.

    The COMPLETED row's ``result_json`` pushes the payload past the inline
    limit (N2.6), so the row keeps only the blob stub — none of the
    original payload fields, ``seq`` included.
    """
    blobs = _MemoryBlobStore()
    run_id = new_correlation_id()
    journal = CallJournal(ledger, run_id, blob_store=blobs)
    await journal.run_started("demo", "1.0.0")
    await journal.call_proposed(1, "tool.render", {"a": 1})
    await journal.call_completed(1, "tool.render", {"report": "x" * 9_000})
    return run_id, blobs


class TestBlobbedCallRowsAreVisibleToTheSweep:
    """N2.6: a blobbed outcome row still counts as an outcome.

    ``find_interrupted_pipeline_calls`` keyed rows by payload ``seq`` only,
    so a ``PIPELINE_CALL_COMPLETED`` row whose payload had been offloaded
    to the blob store was invisible to the scan: its PROPOSED looked
    unclosed, and the boot sweep appended a false
    ``PIPELINE_CALL_FAILED`` for a call that had in fact finished.
    """

    async def test_blobbed_completed_row_resolves_its_proposal(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        run_id, blobs = await _run_with_blobbed_outcome(ledger)
        events = await ledger.read_correlation(run_id)

        # The outcome row really is a stub — the defect's precondition.
        assert any(
            e.event_type is EventType.PIPELINE_CALL_COMPLETED
            and is_blobbed_payload(dict(e.payload))
            for e in events
        )

        # Without a store: the seq falls back to the sealed discriminator.
        assert find_interrupted_pipeline_calls(events) == []
        # With the store wired: the payload itself resolves, same answer.
        assert find_interrupted_pipeline_calls(events, blob_store=blobs) == []

    async def test_unresolvable_blob_degrades_to_the_discriminator(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        run_id, _ = await _run_with_blobbed_outcome(ledger)
        events = await ledger.read_correlation(run_id)

        # A store that cannot serve the blob must degrade to the
        # discriminator, not raise and not re-close the call.
        empty = _MemoryBlobStore()
        assert find_interrupted_pipeline_calls(events, blob_store=empty) == []

    async def test_boot_sweep_writes_no_false_failed_for_a_blobbed_call(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        run_id, _ = await _run_with_blobbed_outcome(ledger)

        report = await engine(ledger, db).boot_sweep()

        assert report.count(RecoveryOutcome.SKIPPED_PIPELINE_LINEAGE) == 1
        events = await ledger.read_correlation(run_id)
        assert not any(e.event_type is EventType.PIPELINE_CALL_FAILED for e in events)
        assert find_interrupted_pipeline_calls(events) == []

    async def test_blobbed_failed_outcome_also_resolves_its_proposal(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        """The scan's contract is per-kind, not per-shape.

        ``call_failed`` bounds its reason, so a journal-written FAILED
        row can never blob — the mirror case is unreachable through the
        journal. But the contract the blobbed-COMPLETED fix states is
        about the *kind* of row, and this locks the other outcome kind to
        the same rule: a stub-shaped FAILED resolves its proposal with no
        store, with a working store, and with a store that cannot serve
        the blob. A future outcome field that grows unbounded cannot
        resurrect the defect in the other direction.
        """
        run_id = new_correlation_id()
        blobs = _MemoryBlobStore()
        journal = CallJournal(ledger, run_id, blob_store=blobs)
        await journal.run_started("demo", "1.0.0")
        await journal.call_proposed(7, "tool.render", {"a": 1})
        # A stub-shaped FAILED outcome, built the only way it can arise
        # outside the journal's own bounded shape: an oversized payload,
        # blobbed deliberately, sealed with the journal's discriminator.
        oversized = {
            "v": 1,
            "run_id": str(run_id),
            "seq": 7,
            "method": "tool.render",
            "reason": "x" * 9_000,
        }
        await ledger.append(
            LedgerEvent.create(
                run_id,
                EventType.PIPELINE_CALL_FAILED,
                attempt=0,
                discriminator="call:7:FAILED",
                payload=maybe_blob_payload(oversized, blobs),
            )
        )

        events = await ledger.read_correlation(run_id)
        # The outcome row really is a stub — the precondition the rule guards.
        assert any(
            e.event_type is EventType.PIPELINE_CALL_FAILED
            and is_blobbed_payload(dict(e.payload))
            for e in events
        )
        # No store: the seq falls back to the sealed discriminator.
        assert find_interrupted_pipeline_calls(events) == []
        # A working store resolves the payload itself — the same answer.
        assert find_interrupted_pipeline_calls(events, blob_store=blobs) == []
        # A store that cannot serve the blob degrades to the discriminator.
        assert find_interrupted_pipeline_calls(events, blob_store=_MemoryBlobStore()) == []

    async def test_a_blobbed_completed_does_not_hide_a_genuinely_open_call(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        """The discriminator fallback resolves identities, not blanket rules.

        One run, two calls: seq 1 crashes before any outcome, seq 2's
        COMPLETED row blobbed. The sweep must close exactly
        ``call:1:FAILED`` — a fallback that blanket-resolved would hide
        the genuinely open call, and one that blanket-skipped would
        false-close it; on the pre-fix tree this was the case that
        demonstrably double-closed both proposals.
        """
        blobs = _MemoryBlobStore()
        run_id = new_correlation_id()
        journal = CallJournal(ledger, run_id, blob_store=blobs)
        await journal.run_started("demo", "1.0.0")
        await journal.call_proposed(1, "tool.render", {"a": 1})
        await journal.call_proposed(2, "tool.render", {"b": 2})
        await journal.call_completed(2, "tool.render", {"report": "x" * 9_000})

        report = await engine(ledger, db).boot_sweep()

        assert report.count(RecoveryOutcome.SKIPPED_PIPELINE_LINEAGE) == 1
        failed = [
            e
            for e in await ledger.read_correlation(run_id)
            if e.event_type is EventType.PIPELINE_CALL_FAILED
        ]
        # Exactly the genuinely open call was closed — not the one whose
        # outcome row was hiding behind a blob stub.
        assert [e.discriminator for e in failed] == ["call:1:FAILED"]
        # And the sweep is a finished story: nothing left interrupted.
        assert find_interrupted_pipeline_calls(await ledger.read_correlation(run_id)) == []

    async def test_sweep_threads_its_blob_store_into_the_scan(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        """``RecoveryEngine(blob_store=...)`` must reach the scan itself.

        The constructor argument had zero coverage: a refactor that
        stopped ``recover_correlation`` from passing ``self._blob_store``
        into ``find_interrupted_pipeline_calls`` would have been
        invisible. The tampering store is the observable: the sweep
        writes no false FAILED (the lying bytes fail the digest check and
        the scan degrades to the discriminator, exactly as an
        unresolvable blob must) *and* the attempt counter moved, so the
        store was consulted, not merely accepted.
        """
        tampered = _TamperingBlobStore()
        run_id = new_correlation_id()
        journal = CallJournal(ledger, run_id, blob_store=tampered)
        await journal.run_started("demo", "1.0.0")
        await journal.call_proposed(1, "tool.render", {"a": 1})
        await journal.call_completed(1, "tool.render", {"report": "x" * 9_000})
        assert tampered.get_attempts == 0  # journaling only writes blobs

        report = await engine(ledger, db, blob_store=tampered).boot_sweep()

        assert report.count(RecoveryOutcome.SKIPPED_PIPELINE_LINEAGE) == 1
        events = await ledger.read_correlation(run_id)
        assert not any(e.event_type is EventType.PIPELINE_CALL_FAILED for e in events)
        # The scan consulted the store and degraded to the discriminator
        # when its bytes failed verification — threaded, not dropped.
        assert tampered.get_attempts >= 1
        assert find_interrupted_pipeline_calls(events) == []


class TestTheProductionSnapshotterReconcilesDrift:
    """FX-12's remaining gap, closed: the real adapter wired into the sweep.

    Every reconciliation test above uses the conftest double, because ledger
    tests should not depend on the validation package — but the production
    gap FX-12 named was precisely that *no* real snapshotter existed, so the
    drift machinery was only ever proven against a stand-in. These tests run
    the sweep against
    :class:`~paa.validation.workspace.WorkspaceSnapshotterAdapter` end to
    end: capture, content-addressed mirror, checkpoint, drift detection,
    verified restore — the chain production now actually has.
    """

    @pytest.fixture
    def snapshotter(self, tmp_path: Path) -> WorkspaceSnapshotterAdapter:
        """The real adapter, over the backup root runtime.py derives.

        ``<home>/state/workspace_restore_backups`` — the runtime state area,
        never inside a workspace, so the restore's extraneous sweep can never
        reach the backups it restores from.
        """
        return WorkspaceSnapshotterAdapter(
            backup_root=tmp_path / "paa_home" / "state" / "workspace_restore_backups"
        )

    async def test_a_drifted_tree_is_rolled_back_and_the_next_sweep_is_clean(
        self,
        ledger: LedgerStore,
        db: Database,
        workspace: Path,
        snapshotter: WorkspaceSnapshotterAdapter,
        requeuer: RecordingRequeuer,
    ) -> None:
        """The FX-12 demonstration, now on the production snapshotter.

        A crash left a half-written file and an orphaned temp file; the sweep
        must detect both as drift, restore the checkpointed bytes exactly,
        and leave behind (via ``_checkpoint_for_resume``) a baseline whose
        next measurement is clean — the mark a resumed lineage leaves is the
        restored tree, re-mirrored on demand because the clean restore
        retired the previous mirror.
        """
        cid, _ = await start_task(ledger, workspace=workspace)
        original_auth = (workspace / "src" / "auth.py").read_bytes()
        original_readme = (workspace / "README.md").read_bytes()

        eng = engine(ledger, db, snapshotter, requeuer)
        await eng.checkpoint(cid, 4, workspace)
        await ledger.append(
            LedgerEvent.create(cid, EventType.EXECUTION_STARTED, payload={"step_index": 0})
        )

        # Simulate the crash: a partial write plus an orphaned temp file.
        (workspace / "src" / "auth.py").write_bytes(b"def login(:\n  # truncated")
        (workspace / "src" / ".tmp_partial").write_bytes(b"garbage")

        first = await eng.boot_sweep()
        recovery = first.recoveries[0]

        assert recovery.outcome is RecoveryOutcome.ROLLED_BACK
        assert "src/auth.py" in recovery.drifted_paths
        assert "src/.tmp_partial" in recovery.drifted_paths
        assert "src/auth.py" in recovery.restored_paths
        assert (workspace / "src" / "auth.py").read_bytes() == original_auth
        assert (workspace / "README.md").read_bytes() == original_readme
        assert not (workspace / "src" / ".tmp_partial").exists()

        second = await eng.boot_sweep()
        assert second.recoveries[0].outcome is RecoveryOutcome.RESUMED
        assert second.recoveries[0].drifted_paths == []


# -- WS-M12 (P2 wave) -------------------------------------------------------


async def _mid_execution_lineage(
    ledger: LedgerStore, workspace: Path | None = None, *, steps: int = 4
) -> uuid.UUID:
    """A lineage whose steps 0 and 1 completed and whose step 2 is in flight.

    ``steps`` plan steps, so the crash story is the finding's own: steps 0-1
    are done and their effects are in the checkpointed tree; step 2 started
    and the process died.
    """
    cid = new_correlation_id()
    payload: dict[str, object] = {"request": {"goal": "refactor"}}
    if workspace is not None:
        payload["workspace_path"] = str(workspace)
    for etype, pl in [
        (EventType.TASK_REQUESTED, payload),
        (EventType.PLAN_COMPILED, {"execution_steps": [{"id": i} for i in range(steps)]}),
        (EventType.POLICY_CLEARED, {"decision": "STATUS_APPROVED"}),
    ]:
        await ledger.append(LedgerEvent.create(cid, etype, payload=pl))
    for step in (0, 1):
        await ledger.append(
            LedgerEvent.create(
                cid,
                EventType.EXECUTION_STARTED,
                payload={"step_index": step},
                discriminator=f"step:{step}",
            )
        )
        await ledger.append(
            LedgerEvent.create(
                cid,
                EventType.EXECUTION_COMPLETED,
                payload={"step_index": step},
                discriminator=f"step:{step}",
            )
        )
    await ledger.append(
        LedgerEvent.create(
            cid,
            EventType.EXECUTION_STARTED,
            payload={"step_index": 2},
            discriminator="step:2",
        )
    )
    return cid


class TestTheRollbackRestorePointTracksTheRestoredMark:
    """The rollback event's step boundary must describe the restored tree.

    Under the documented checkpoint cadence the latest mark is taken before
    the in-flight step mutates the tree, so it already contains every
    completed step's effect. ``min(completed_steps)`` was 0 in every normal
    run (steps are 0-indexed), which told the replay fold that *no* step was
    done — a crash mid-step-2 of a plan whose steps 0-1 completed restored
    the workspace WITH steps 0-1's effects while resuming at step 0,
    re-executing non-idempotent effects that are already on disk.
    """

    async def test_the_restore_point_is_the_in_flight_step(
        self,
        ledger: LedgerStore,
        db: Database,
        workspace: Path,
        snapshotter: FakeSnapshotter,
    ) -> None:
        cid = await _mid_execution_lineage(ledger, workspace)
        snapshotter.remember_tree(workspace)
        eng = engine(ledger, db, snapshotter, max_attempts=10)
        await eng.checkpoint(cid, 3, workspace)  # the pre-execution baseline
        (workspace / "README.md").write_bytes(b"corrupted by the crashed step")

        await eng.boot_sweep()

        rollback = next(
            e
            for e in await ledger.read_correlation(cid)
            if e.event_type is EventType.STATE_ROLLBACK_TRIGGERED
        )
        assert rollback.payload["restored_step_index"] == 2

    async def test_replay_of_the_rolled_back_lineage_keeps_the_completed_steps(
        self,
        ledger: LedgerStore,
        db: Database,
        workspace: Path,
        snapshotter: FakeSnapshotter,
    ) -> None:
        """The fold consumes the boundary: steps below it stay done.

        Replaying the full lineage after the sweep must land where the
        restored tree is — steps 0-1 done, resuming at step 2 — and not
        re-execute them.
        """
        cid = await _mid_execution_lineage(ledger, workspace)
        snapshotter.remember_tree(workspace)
        eng = engine(ledger, db, snapshotter, max_attempts=10)
        await eng.checkpoint(cid, 3, workspace)
        (workspace / "README.md").write_bytes(b"corrupted by the crashed step")

        await eng.boot_sweep()

        projection = await project(ledger, cid)
        assert projection.completed_steps == [0, 1]
        assert projection.current_step_index == 2

    async def test_a_mark_that_disagrees_with_the_projection_is_named(
        self,
        ledger: LedgerStore,
        db: Database,
        workspace: Path,
        snapshotter: FakeSnapshotter,
    ) -> None:
        """A projection carrying a stale checkpoint hash says so in the log.

        The event records the mark's hash — the mark is what was actually
        restored — but a disagreement between the two sources of "what was
        checkpointed" is exactly the kind of thing that must be visible
        rather than recorded as if it were agreement.
        """
        cid = await _mid_execution_lineage(ledger, workspace)
        await ledger.append(
            LedgerEvent.create(
                cid,
                EventType.EXECUTION_STARTED,
                payload={"step_index": 2, "checkpoint_manifest_hash": "f" * 64},
            )
        )
        snapshotter.remember_tree(workspace)
        eng = engine(ledger, db, snapshotter, max_attempts=10)
        await eng.checkpoint(cid, 3, workspace)
        (workspace / "README.md").write_bytes(b"corrupted")

        with structlog.testing.capture_logs() as logs:
            await eng.boot_sweep()

        disagreements = [
            e
            for e in logs
            if e["event"] == "recovery.rollback_mark_disagrees_with_projection"
        ]
        assert len(disagreements) == 1
        assert disagreements[0]["projection_hash"].startswith("ffffffff")


class TestTheSweepSurvivesAHeadFromANewerBinary:
    """One unreadable head row must not abort the boot sweep.

    The head projection's event-type vocabulary is additive; a database
    written by a newer binary can carry a value this build has no
    :class:`EventType` for. The strict parse used to raise out of
    ``open_correlations`` — outside the per-lineage guard — so the whole
    sweep died and recovered nothing. Tolerated now: the unknown head is one
    degraded value, and every healthy lineage is still rescued.
    """

    async def test_an_unknown_head_event_type_does_not_abort_the_sweep(
        self, ledger: LedgerStore, db: Database, requeuer: RecordingRequeuer
    ) -> None:
        healthy, poisoned = new_correlation_id(), new_correlation_id()
        for cid in (healthy, poisoned):
            await ledger.append(
                LedgerEvent.create(
                    cid, EventType.EXECUTION_STARTED, payload={"step_index": 0}
                )
            )
        await db.execute(
            "UPDATE system_state_correlation_head SET latest_event_type = ? "
            "WHERE correlation_id = ?",
            ("EVENT_FROM_A_NEWER_BUILD", str(poisoned)),
        )

        report = await engine(ledger, db, requeuer=requeuer).boot_sweep()

        assert report.scanned == 2
        assert report.count(RecoveryOutcome.RESUMED) == 2
        assert {r.correlation_id for r in report.recoveries} == {healthy, poisoned}


class TestTheSweepCoversTheWholeOpenSet:
    """A page boundary is not the end of the open set.

    The P2 window-cut test this class replaces pinned the sweep's budget to
    the freshest page — the right instinct against the oldest-first cut, but
    the premise dies under pagination: none of the audit vocabularies is
    terminal and every SKIPPED_* branch writes no ledger event, so a skipped
    lineage freezes at its last append and keeps its position in the
    ordering forever. Once ``limit`` frozen lineages existed, a window —
    whichever end it kept — was permanently occupied by lineages the sweep
    skips, and a task created after them was never scanned, never re-queued,
    never rolled back, never abandoned. The sweep now keyset-paginates the
    whole open set with an ``(updated_at, correlation_id)`` cursor, so the
    limit is a page size, not a ceiling.
    """

    async def test_a_page_boundary_is_not_the_end_of_the_open_set(
        self, ledger: LedgerStore, db: Database, requeuer: RecordingRequeuer
    ) -> None:
        """A task lineage beyond a full page of frozen chat lineages is
        still scanned and re-queued: the sweep pages past the frozen set."""
        frozen = [new_correlation_id() for _ in range(12)]
        for cid in frozen:
            # A frozen chat lineage: written once, never bumped again — the
            # sweep's skip branch writes no event, which is exactly what
            # makes it occupy the head's position forever.
            await ledger.append(
                LedgerEvent.create(
                    cid,
                    EventType.CHAT_SESSION_STARTED,
                    payload={"v": 1, "session_id": str(cid)},
                    recorded_at=datetime(2020, 1, 1, tzinfo=UTC),
                )
            )
        cid, _ = await start_task(ledger)
        await ledger.append(
            LedgerEvent.create(cid, EventType.EXECUTION_STARTED, payload={"step_index": 0})
        )

        report = await engine(ledger, db, requeuer=requeuer).boot_sweep(limit=10)

        assert report.scanned == 13, "the sweep must page past the first full window"
        assert report.count(RecoveryOutcome.SKIPPED_CHAT_LINEAGE) == 12
        assert report.count(RecoveryOutcome.RESUMED) == 1
        assert len(requeuer.calls) == 1, "the task beyond the window is re-queued"
        assert requeuer.calls[0]["payload"]["correlation_id"] == str(cid)


class TestAnUncheckedResumeSaysSo:
    """A resume the sweep could not verify says so (F01).

    With no snapshotter wired, ``_reconcile_workspace`` returns empty by
    construction: nothing was compared, so nothing drifted, so the outcome
    is RESUMED. The report must not present that as a checked resume — the
    record carries the fact that the filesystem half of the Sad Path did
    not run.
    """

    async def _mid_execution_task(self, ledger: LedgerStore, cid: uuid.UUID) -> None:
        await ledger.append(
            LedgerEvent.create(cid, EventType.EXECUTION_STARTED, payload={"step_index": 0})
        )

    async def test_an_unchecked_resume_of_a_workspace_lineage_names_the_gap(
        self,
        ledger: LedgerStore,
        db: Database,
        requeuer: RecordingRequeuer,
        workspace: Path,
    ) -> None:
        cid, _ = await start_task(ledger, workspace=workspace)
        await self._mid_execution_task(ledger, cid)

        report = await engine(ledger, db, requeuer=requeuer).boot_sweep()

        assert report.count(RecoveryOutcome.RESUMED) == 1
        (recovery,) = report.recoveries
        assert recovery.detail == "workspace not checked: no snapshotter configured"

    async def test_a_checked_resume_carries_no_such_detail(
        self,
        ledger: LedgerStore,
        db: Database,
        requeuer: RecordingRequeuer,
        workspace: Path,
    ) -> None:
        cid, _ = await start_task(ledger, workspace=workspace)
        await self._mid_execution_task(ledger, cid)

        report = await engine(
            ledger, db, snapshotter=FakeSnapshotter(), requeuer=requeuer
        ).boot_sweep()

        assert report.count(RecoveryOutcome.RESUMED) == 1
        (recovery,) = report.recoveries
        assert recovery.detail is None

    async def test_a_workspace_less_resume_has_nothing_to_check(
        self, ledger: LedgerStore, db: Database, requeuer: RecordingRequeuer
    ) -> None:
        cid, _ = await start_task(ledger)
        await self._mid_execution_task(ledger, cid)

        report = await engine(ledger, db, requeuer=requeuer).boot_sweep()

        assert report.count(RecoveryOutcome.RESUMED) == 1
        (recovery,) = report.recoveries
        assert recovery.detail is None


class TestTheFoldSurvivesAMalformedPayload:
    """A malformed (but recognised) payload folds instead of raising (F10).

    Recovery runs the fold over histories it did not write. ``int(None)`` /
    ``int("abc")`` / a ``TaskPhase`` that does not exist used to abort the
    fold, and the sweep reported the whole lineage UNRECOVERABLE — a
    crash-induced gate-clear with one bad row would wedge a resumable task.
    """

    def _projection(self, cid: uuid.UUID) -> TaskProjection:
        return TaskProjection(correlation_id=str(cid))

    def _event(self, cid: uuid.UUID, etype: EventType, payload: dict) -> LedgerEvent:
        return LedgerEvent.create(cid, etype, payload=payload)

    def test_malformed_integers_fold_to_their_defaults(self) -> None:
        cid = new_correlation_id()
        state = self._projection(cid)

        # step_index=None (int(None) used to raise TypeError) ...
        started = apply_event(
            state, self._event(cid, EventType.EXECUTION_STARTED, {"step_index": None})
        )
        assert started.current_step_index == 0
        # ... tokens_consumed="abc" (used to raise ValueError) ...
        done = apply_event(
            started,
            self._event(cid, EventType.EXECUTION_COMPLETED, {"tokens_consumed": "abc"}),
        )
        assert done.tokens_consumed == 0
        # ... restored_step_index="abc" (used to raise ValueError) ...
        rolled = apply_event(
            done,
            self._event(cid, EventType.STATE_ROLLBACK_TRIGGERED, {"restored_step_index": "abc"}),
        )
        assert rolled.completed_steps == done.completed_steps
        # String numerics still coerce, the way the old fold accepted them.
        coerced = apply_event(
            rolled,
            self._event(cid, EventType.EXECUTION_STARTED, {"step_index": "3"}),
        )
        assert coerced.current_step_index == 3
        gained = apply_event(
            coerced,
            self._event(cid, EventType.EXECUTION_COMPLETED, {"tokens_consumed": "7"}),
        )
        assert gained.tokens_consumed == 7

    def test_a_bogus_resume_phase_folds_to_executing(self) -> None:
        cid = new_correlation_id()
        state = self._projection(cid).model_copy(update={"phase": TaskPhase.AWAITING_HUMAN})

        cleared = apply_event(
            state, self._event(cid, EventType.HUMAN_GATE_CLEARED, {"resume_phase": "bogus"})
        )
        assert cleared.phase is TaskPhase.EXECUTING

        still_clears = apply_event(
            cleared, self._event(cid, EventType.HUMAN_GATE_CLEARED, {})
        )
        assert still_clears.phase is TaskPhase.EXECUTING


class TestTheSweepLeavesAReplaySnapshot:
    """The sweep checkpoints long lineages so the next boot skips the fold.

    ``save_snapshot`` existed and ``project`` optimised on it, but nothing
    in src ever wrote one — every boot sweep replayed every lineage from
    genesis, forever. The sweep now writes the projection at the tip of any
    lineage it had to fold at ``_SNAPSHOT_MIN_VERSION`` events or more.
    """

    async def test_a_long_lineage_leaves_a_replay_snapshot(
        self, ledger: LedgerStore, db: Database, requeuer: RecordingRequeuer
    ) -> None:
        cid, _ = await start_task(ledger)
        # A true-but-stale checkpoint the sweep's write must supersede: the
        # projection as it stood after the lineage's first four events. (It
        # must be a *true* projection, not junk: the sweep replays forward
        # from whatever snapshot it finds, and a poisoned one would reach the
        # tip with degraded state — the cache is trusted once it validates.)
        stale = await project(ledger, cid, use_snapshot=False)
        await ledger.save_snapshot(cid, stale.state_version, stale.model_dump(mode="json"))
        for step in range(24):
            await ledger.append(
                LedgerEvent.create(
                    cid,
                    EventType.EXECUTION_STARTED,
                    payload={"step_index": step},
                    discriminator=f"step-{step}",
                )
            )
            await ledger.append(
                LedgerEvent.create(
                    cid,
                    EventType.EXECUTION_COMPLETED,
                    payload={"step_index": step, "tokens_consumed": 10},
                    discriminator=f"step-{step}",
                )
            )
        tip = await ledger.load_snapshot(cid)
        assert tip is not None and tip[0] == stale.state_version, (
            "the pre-seeded stale checkpoint"
        )

        report = await engine(
            ledger, db, requeuer=requeuer, max_attempts=30
        ).boot_sweep()
        assert report.count(RecoveryOutcome.RESUMED) == 1

        rows = await db.fetch_all(
            "SELECT state_version FROM system_state_snapshots WHERE correlation_id = ?",
            (str(cid),),
        )
        assert [r["state_version"] for r in rows] == [52], (
            "one snapshot row per lineage, at the tip, superseding the old one"
        )

        from_snapshot = await project(ledger, cid)
        full = await project(ledger, cid, use_snapshot=False)
        assert from_snapshot.model_dump() == full.model_dump(), (
            "snapshot-assisted replay must equal a full replay"
        )

    async def test_a_short_lineage_leaves_no_snapshot(
        self, ledger: LedgerStore, db: Database, requeuer: RecordingRequeuer
    ) -> None:
        cid, _ = await start_task(ledger)
        await ledger.append(
            LedgerEvent.create(cid, EventType.EXECUTION_STARTED, payload={"step_index": 0})
        )

        report = await engine(ledger, db, requeuer=requeuer).boot_sweep()

        assert report.count(RecoveryOutcome.RESUMED) == 1
        assert await ledger.load_snapshot(cid) is None, (
            "folding a short lineage is cheaper than storing it"
        )
