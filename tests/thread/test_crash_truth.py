"""Crash truth — what an interrupted segment records, and what a resume owes.

The ambient-orchestrator spec (§1 item 2) sentence, made checkable: *an
interrupted segment records the workspace manifest truth (drift named,
auto-resume refusal claims corrected)*. The tests below run the engine's
real interrupt path — a crash simulated exactly where it lands (the
harness's ``run`` dies mid-stint, after the engine opened the segment and
before it could journal its end) — and then assert the crash truth from
the record and the ledger, not from the engine's return values:

* every segment start carries the workspace manifest digest it began
  from, persisted as a digest-verified artifact;
* an interrupted close carries the digest pair and a verdict —
  ``CLEAN`` (nothing survived as unowned work), ``DRIFTED`` (the drift is
  named, bounded), ``UNKNOWN`` (surfaced with its reason, never
  swallowed);
* a resume onto a blocking verdict refuses without the explicit
  ``acknowledge_workspace`` decision, and with it, the acknowledgement is
  journaled on the resuming stint's STARTED row — no silent
  resume-as-if-nothing-happened.

Everything runs offline: the two shipped fake harnesses, the real
subprocess sandbox, a throwaway ledger, a plain temp-directory workspace.
"""

from __future__ import annotations

import json
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from paa.config import PolicySettings
from paa.core.errors import SandboxError
from paa.core.types import EventType
from paa.ledger.store import LedgerStore
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.thread.engine import (
    VERDICT_CLEAN,
    VERDICT_DRIFTED,
    VERDICT_UNKNOWN,
    ThreadEngine,
    manifest_artifact_path,
)
from paa.thread.errors import ThreadError
from paa.thread.record import Segment, load_thread, save_thread
from paa.validation.workspace import WorkspaceSnapshot


async def _crash_mid_stint(
    engine: ThreadEngine,
    sandbox: SubprocessSandbox,
    monkeypatch: pytest.MonkeyPatch,
    thread_id: str,
    *,
    crash_write: Path | None,
) -> None:
    """Run one segment that crashes mid-stint; the segment stays open.

    Git queries (the handoff's git summary) still go through the real
    backend — only the harness's own spawn (``sys.executable`` argv, the
    fake bindings' shape) writes its half-finished work and dies. That is
    the crash this suite must tell the truth about: bytes hit the disk,
    the stint never closed. The sandbox is restored afterwards so the
    test's later resumes run the real harness.
    """
    original_run = sandbox.run

    async def crashing_run(spec: object) -> object:
        command = getattr(spec, "command", ())  # type: ignore[attr-defined]
        if command and command[0] == sys.executable:
            if crash_write is not None:
                crash_write.write_text("half-finished work\n", encoding="utf-8")
            raise SandboxError("the harness died mid-run", exit_code=None)
        return await original_run(spec)  # type: ignore[arg-type]

    monkeypatch.setattr(sandbox, "run", crashing_run)
    with pytest.raises(SandboxError):
        await engine.run_segment(thread_id)
    monkeypatch.setattr(sandbox, "run", original_run)
    thread = engine.load(thread_id)
    assert thread.last_open_segment() is not None  # a crash-dangled stint


async def _close_interrupted(engine: ThreadEngine, thread_id: str):
    """The close/interrupt path, called directly; returns the closed segment."""
    thread = engine.load(thread_id)
    await engine._close_dangling(thread)
    closed = thread.segments[-1]
    assert closed.ended_reason == "interrupted"
    return closed


def _started_rows(events: list) -> list:
    return [e for e in events if e.event_type is EventType.THREAD_SEGMENT_STARTED]


class TestStartManifestTruth:
    async def test_every_segment_start_records_its_workspace_manifest(
        self,
        engine: ThreadEngine,
        ledger: LedgerStore,
        paa_home: Path,
        workspace: Path,
        policy: PolicySettings,
    ) -> None:
        record = await engine.create_thread(
            title="a stint with a baseline",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        (workspace / "baseline.txt").write_text("here before the stint\n", encoding="utf-8")

        outcome = await engine.run_segment(record.id)

        state = outcome.segment.workspace_state
        assert state is not None
        start = state["start"]
        digest = start["manifest_sha256"]
        assert isinstance(digest, str) and len(digest) == 64
        # The baseline is captured *before* the spawn: exactly the one file
        # the test planted — what the stint starts from, not what it leaves.
        assert start["file_count"] == 1
        assert start["error"] is None

        # The artifact exists, is tagged, and its entries hash back to the
        # digest the record carries — the diff a later interrupt close would
        # run is against verified bytes, not a promise.
        artifact = manifest_artifact_path(paa_home, record.id, outcome.segment.segment_id)
        assert artifact.is_file()
        raw = json.loads(artifact.read_text(encoding="utf-8"))
        assert raw["schema"] == "paa-thread-manifest/1"
        assert WorkspaceSnapshot.hash_manifest(raw["entries"]) == digest
        assert start["manifest_path"] == str(artifact)

        # The ledger row names the digest too: the chain, not just the handle.
        events = await ledger.read_correlation(record.correlation_id())
        started = _started_rows(events)
        assert started[-1].payload["workspace_manifest"]["manifest_sha256"] == digest


class TestTheDriftedClose:
    async def test_a_crash_that_wrote_bytes_closes_drifted_and_names_the_drift(
        self,
        engine: ThreadEngine,
        ledger: LedgerStore,
        sandbox: SubprocessSandbox,
        workspace: Path,
        policy: PolicySettings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        record = await engine.create_thread(
            title="a crash that half-wrote the tree",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        (workspace / "baseline.txt").write_text("here before the stint\n", encoding="utf-8")
        await _crash_mid_stint(
            engine,
            sandbox,
            monkeypatch,
            record.id,
            crash_write=workspace / "crash-work.txt",
        )

        closed = await _close_interrupted(engine, record.id)

        state = closed.workspace_state
        assert state is not None
        assert state["verdict"] == VERDICT_DRIFTED
        assert state["start"]["manifest_sha256"] != state["interrupt"]["manifest_sha256"]
        assert state["drift"]["added"] == ["crash-work.txt"]
        assert state["drift"]["total"] == 1
        assert state["drift"]["truncated"] is False
        assert state["unknown_reason"] is None

        # The verdict rides the interrupted close's own ledger row.
        events = await ledger.read_correlation(record.correlation_id())
        ended = [e for e in events if e.event_type is EventType.THREAD_SEGMENT_ENDED]
        assert ended[-1].payload["workspace_state"]["verdict"] == VERDICT_DRIFTED
        assert ended[-1].payload["workspace_state"]["drift"]["added"] == ["crash-work.txt"]

    async def test_resuming_onto_drifted_refuses_without_the_explicit_acknowledge(
        self,
        engine: ThreadEngine,
        ledger: LedgerStore,
        sandbox: SubprocessSandbox,
        workspace: Path,
        policy: PolicySettings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        record = await engine.create_thread(
            title="no silent resume over unowned work",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        (workspace / "baseline.txt").write_text("x\n", encoding="utf-8")
        await _crash_mid_stint(
            engine,
            sandbox,
            monkeypatch,
            record.id,
            crash_write=workspace / "crash-work.txt",
        )
        before = await ledger.read_correlation(record.correlation_id())

        with pytest.raises(ThreadError) as refused:
            await engine.run_segment(record.id)

        details = refused.value.details
        assert details["reason"] == "RESUME_WORKSPACE_DRIFTED"
        assert details["verdict"] == VERDICT_DRIFTED
        # The caller reads what they are being asked to acknowledge: both
        # digests and the named drift ride the refusal.
        assert details["drift"]["added"] == ["crash-work.txt"]
        assert isinstance(details["start_manifest_sha256"], str)
        assert isinstance(details["interrupt_manifest_sha256"], str)

        # The refusal left no new stint: the record's segments are unchanged
        # and no STARTED row follows. The interrupted close itself *is* on
        # the chain — crash truth is written regardless of the resume
        # decision, which is what makes the refusal reviewable.
        thread = engine.load(record.id)
        assert len(thread.segments) == 1
        assert thread.segments[-1].ended_reason == "interrupted"
        after = await ledger.read_correlation(record.correlation_id())
        assert len(after) == len(before) + 1
        assert after[-1].event_type is EventType.THREAD_SEGMENT_ENDED
        assert after[-1].payload["reason"] == "interrupted"
        assert after[-1].payload["workspace_state"]["verdict"] == VERDICT_DRIFTED

    async def test_resuming_onto_drifted_with_the_acknowledge_is_journalled(
        self,
        engine: ThreadEngine,
        ledger: LedgerStore,
        sandbox: SubprocessSandbox,
        workspace: Path,
        policy: PolicySettings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        record = await engine.create_thread(
            title="the acknowledged resume",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        (workspace / "baseline.txt").write_text("x\n", encoding="utf-8")
        await _crash_mid_stint(
            engine,
            sandbox,
            monkeypatch,
            record.id,
            crash_write=workspace / "crash-work.txt",
        )

        outcome = await engine.run_segment(record.id, acknowledge_workspace=True)

        assert outcome.exit_code == 0
        assert outcome.segment.resume_acknowledged_workspace == VERDICT_DRIFTED
        events = await ledger.read_correlation(record.correlation_id())
        assert _started_rows(events)[-1].payload["resume_acknowledged"] == VERDICT_DRIFTED

    async def test_a_tampered_start_manifest_is_unknown_not_a_fabricated_diff(
        self,
        engine: ThreadEngine,
        sandbox: SubprocessSandbox,
        paa_home: Path,
        workspace: Path,
        policy: PolicySettings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Drift named against a baseline that no longer hashes to the digest
        the stint recorded would be fabricated truth — the one thing crash
        truth must never be. It lands as UNKNOWN, reason stated."""
        record = await engine.create_thread(
            title="a baseline someone rewrote",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        (workspace / "baseline.txt").write_text("x\n", encoding="utf-8")
        await _crash_mid_stint(
            engine,
            sandbox,
            monkeypatch,
            record.id,
            crash_write=workspace / "crash-work.txt",
        )

        thread = engine.load(record.id)
        dangling = thread.last_open_segment()
        assert dangling is not None
        artifact = manifest_artifact_path(paa_home, record.id, dangling.segment_id)
        raw = json.loads(artifact.read_text(encoding="utf-8"))
        first_key = next(iter(raw["entries"]))
        raw["entries"][first_key] = "0" * 64  # the bytes were changed under us
        artifact.write_text(json.dumps(raw), encoding="utf-8")

        closed = await _close_interrupted(engine, record.id)

        assert closed.workspace_state is not None
        assert closed.workspace_state["verdict"] == VERDICT_UNKNOWN
        assert "could not be diffed" in closed.workspace_state["unknown_reason"]


class TestTheCleanClose:
    async def test_a_clean_crash_resumes_without_an_acknowledge(
        self,
        engine: ThreadEngine,
        ledger: LedgerStore,
        sandbox: SubprocessSandbox,
        workspace: Path,
        policy: PolicySettings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        record = await engine.create_thread(
            title="a crash that wrote nothing",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        (workspace / "baseline.txt").write_text("x\n", encoding="utf-8")
        await _crash_mid_stint(engine, sandbox, monkeypatch, record.id, crash_write=None)

        closed = await _close_interrupted(engine, record.id)
        assert closed.workspace_state is not None
        assert closed.workspace_state["verdict"] == VERDICT_CLEAN
        assert closed.workspace_state["drift"] is None
        assert (
            closed.workspace_state["start"]["manifest_sha256"]
            == closed.workspace_state["interrupt"]["manifest_sha256"]
        )

        # The resumed stint needs no acknowledge: nothing survived unowned.
        outcome = await engine.run_segment(record.id)
        assert outcome.exit_code == 0
        assert outcome.segment.resume_acknowledged_workspace is None
        events = await ledger.read_correlation(record.correlation_id())
        assert "resume_acknowledged" not in _started_rows(events)[-1].payload


class TestTheUnknownClose:
    async def test_an_unreadable_workspace_is_unknown_and_blocks_until_acknowledged(
        self,
        engine: ThreadEngine,
        ledger: LedgerStore,
        sandbox: SubprocessSandbox,
        workspace: Path,
        policy: PolicySettings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        record = await engine.create_thread(
            title="a tree nobody can see anymore",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        (workspace / "baseline.txt").write_text("x\n", encoding="utf-8")
        await _crash_mid_stint(
            engine,
            sandbox,
            monkeypatch,
            record.id,
            crash_write=workspace / "crash-work.txt",
        )
        # The workspace is gone by the time the stint is closed: truth
        # cannot be computed, and the refusal must say so, not guess.
        shutil.rmtree(workspace)

        closed = await _close_interrupted(engine, record.id)
        state = closed.workspace_state
        assert state is not None
        assert state["verdict"] == VERDICT_UNKNOWN
        assert state["interrupt"]["manifest_sha256"] is None
        assert "manifest capture failed" in state["unknown_reason"]

        with pytest.raises(ThreadError) as refused:
            await engine.run_segment(record.id)
        assert refused.value.details["reason"] == "RESUME_WORKSPACE_UNKNOWN"
        assert "manifest capture failed" in refused.value.details["unknown_reason"]

        # The acknowledged resume happens after the operator restored the
        # workspace — the acknowledge covers resuming onto a tree nobody
        # could vouch for, and the record says exactly that.
        workspace.mkdir()
        outcome = await engine.run_segment(record.id, acknowledge_workspace=True)
        assert outcome.segment.resume_acknowledged_workspace == VERDICT_UNKNOWN
        events = await ledger.read_correlation(record.correlation_id())
        assert _started_rows(events)[-1].payload["resume_acknowledged"] == VERDICT_UNKNOWN


class TestLegacyRecords:
    async def test_a_stint_from_before_crash_truth_closes_unknown_and_gates(
        self,
        engine: ThreadEngine,
        paa_home: Path,
        workspace: Path,
        policy: PolicySettings,
    ) -> None:
        """A record written before crash-truth recording existed carries no
        start manifest. Its close is honestly UNKNOWN, and its resume is
        gated like any other tree nobody can vouch for — history is never
        rewritten to invent it a baseline."""
        record = await engine.create_thread(
            title="a pre-crash-truth record",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        await engine.run_segment(record.id)

        thread = engine.load(record.id)
        thread.open_segment(
            Segment(
                segment_id="seg-legacy",
                harness="fake-alpha",
                started_at=datetime.now(UTC).isoformat(timespec="milliseconds"),
                packet_sha256="b" * 64,
            )
        )
        save_thread(paa_home, thread)

        closed = await _close_interrupted(engine, record.id)
        assert closed.workspace_state is not None
        assert closed.workspace_state["verdict"] == VERDICT_UNKNOWN
        assert "no start workspace manifest" in closed.workspace_state["unknown_reason"]

        with pytest.raises(ThreadError) as refused:
            await engine.run_segment(record.id)
        assert refused.value.details["reason"] == "RESUME_WORKSPACE_UNKNOWN"

        outcome = await engine.run_segment(record.id, acknowledge_workspace=True)
        assert outcome.exit_code == 0
        assert outcome.segment.resume_acknowledged_workspace == VERDICT_UNKNOWN


class TestTheSwapDoor:
    async def test_a_swap_onto_drifted_refuses_before_its_transition_row(
        self,
        engine: ThreadEngine,
        ledger: LedgerStore,
        sandbox: SubprocessSandbox,
        workspace: Path,
        policy: PolicySettings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The swap gate runs before THREAD_HARNESS_SWAPPED is journaled: a
        refused swap leaves no transition row dangling over a stint that
        never started — the interrupted close is the only new fact."""
        record = await engine.create_thread(
            title="a swap the gate refuses",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        (workspace / "baseline.txt").write_text("x\n", encoding="utf-8")
        await _crash_mid_stint(
            engine,
            sandbox,
            monkeypatch,
            record.id,
            crash_write=workspace / "crash-work.txt",
        )

        with pytest.raises(ThreadError) as refused:
            await engine.swap(record.id, harness="fake-beta")
        assert refused.value.details["reason"] == "RESUME_WORKSPACE_DRIFTED"

        after = await ledger.read_correlation(record.correlation_id())
        assert not any(
            e.event_type is EventType.THREAD_HARNESS_SWAPPED for e in after
        )
        assert after[-1].event_type is EventType.THREAD_SEGMENT_ENDED
        assert after[-1].payload["reason"] == "interrupted"
        thread = engine.load(record.id)
        assert len(thread.segments) == 1

        outcome = await engine.swap(
            record.id, harness="fake-beta", acknowledge_workspace=True
        )
        assert outcome.exit_code == 0
        assert outcome.segment.harness == "fake-beta"
        assert outcome.segment.resume_acknowledged_workspace == VERDICT_DRIFTED


class TestTrailingStintOnly:
    async def test_a_completed_stint_after_the_interrupt_unblocks_the_resume(
        self,
        engine: ThreadEngine,
        sandbox: SubprocessSandbox,
        workspace: Path,
        policy: PolicySettings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Only the *trailing* interrupted stint gates a resume: a stint
        completed after it means the thread already moved on deliberately
        (someone resumed — and acknowledged — once before)."""
        record = await engine.create_thread(
            title="moved on after the crash",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        (workspace / "baseline.txt").write_text("x\n", encoding="utf-8")
        await _crash_mid_stint(
            engine,
            sandbox,
            monkeypatch,
            record.id,
            crash_write=workspace / "crash-work.txt",
        )
        await engine.run_segment(record.id, acknowledge_workspace=True)

        # The interrupted stint is no longer trailing: the next resume is free.
        outcome = await engine.run_segment(record.id)
        assert outcome.exit_code == 0
        assert outcome.segment.resume_acknowledged_workspace is None


def test_record_round_trip_keeps_the_crash_truth(
    paa_home: Path, workspace: Path
) -> None:
    """The workspace_state dict survives the JSON round trip intact — the
    fast handle carries the truth the ledger row names."""
    from tests.thread.conftest import make_thread

    thread = make_thread(workspace=str(workspace))
    thread.open_segment(
        Segment(
            segment_id="seg-rt",
            harness="fake-alpha",
            started_at="2026-11-09T00:00:01.000+00:00",
            packet_sha256="a" * 64,
            workspace_state={
                "start": {"manifest_sha256": "c" * 64},
                "interrupt": {"manifest_sha256": "d" * 64},
                "verdict": "DRIFTED",
                "drift": {"added": ["x"], "total": 1, "truncated": False},
                "unknown_reason": None,
            },
            resume_acknowledged_workspace="DRIFTED",
        )
    )
    save_thread(paa_home, thread)
    loaded = load_thread(paa_home, thread.id)
    state = loaded.segments[0].workspace_state
    assert state is not None
    assert state["verdict"] == "DRIFTED"
    assert state["drift"]["added"] == ["x"]
    assert loaded.segments[0].resume_acknowledged_workspace == "DRIFTED"
