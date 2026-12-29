"""The thread engine — and the C7.5 acceptance line, played back for real.

The spec's verification is *"a thread starts on harness A, swaps to B
mid-task, continues with context intact and the ledger unbroken"*. The
first test below is exactly that, with nothing mocked: a real ledger, the
real subprocess sandbox, the two shipped fake harnesses as real children,
and a real git repository as the workspace — so "context intact" is
asserted from the workspace's own files, the packets' own hashes and the
ledger's own chain, not from the engine's return values alone.

Around it: the lifecycle's honest edges — the recorded containment story
(``--record``), the interrupted close of a crash-dangled segment, the
worktree option, and every refusal the verbs can make.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest

from paa.config import PolicySettings
from paa.context.gatherer import ContextElement
from paa.core.types import EventType
from paa.ledger.store import LedgerStore
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.thread import engine as thread_engine_module
from paa.thread.engine import ThreadEngine, _owner_alive
from paa.thread.errors import ThreadError
from paa.thread.handoff import read_packet
from paa.thread.journal import ThreadJournal
from paa.thread.record import Segment, ThreadStatus, load_thread, save_thread
from tests.thread.conftest import FakeMemorySource

EXPECTED_CHAIN = [
    EventType.MANDATE_GRANTED,
    EventType.THREAD_CREATED,
    EventType.THREAD_SEGMENT_STARTED,
    EventType.THREAD_SEGMENT_ENDED,
    EventType.THREAD_HARNESS_SWAPPED,
    EventType.THREAD_SEGMENT_STARTED,
    EventType.THREAD_SEGMENT_ENDED,
]


def _sha256_of_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class TestTheSwapAcceptance:
    """The spec's verification: A → work → swap to B → work, context intact."""

    async def test_the_full_swap_line(
        self,
        engine: ThreadEngine,
        ledger: LedgerStore,
        paa_home: Path,
        git_repo: Path,
        policy: PolicySettings,
    ) -> None:
        record = await engine.create_thread(
            title="continue the notes across a swap",
            workspace=git_repo,
            policy=policy,
            default_harness="fake-alpha",
        )
        first = await engine.run_segment(record.id)
        second = await engine.swap(record.id, harness="fake-beta")

        # One thread, one mandate — the swap changed the hand, not the work.
        assert second.thread.id == record.id
        assert second.thread.mandate == record.mandate
        assert second.thread.title == record.title
        assert [s.harness for s in second.thread.segments] == [
            "fake-alpha",
            "fake-beta",
        ]
        assert first.exit_code == 0 and second.exit_code == 0
        assert not first.timed_out and not second.timed_out

        # Context intact, visible in the workspace's own files: beta's notes
        # line counts alpha's, and the work file carries both stints.
        notes = (git_repo / "thread-notes.md").read_text(encoding="utf-8").splitlines()
        assert len(notes) == 2
        assert notes[0].startswith("fake-alpha:") and "0 note line" in notes[0]
        assert notes[1].startswith("fake-beta:") and "1 note line" in notes[1]
        work = (git_repo / "alpha-work.txt").read_text(encoding="utf-8")
        assert "fake-alpha did a unit of work" in work
        assert "fake-beta continued the same unit of work" in work

        # The second stint's packet includes the first stint's effects: the
        # git summary hands beta the tree alpha left behind.
        packet_two = json.loads(second.packet_path.read_text(encoding="utf-8"))
        assert packet_two["git"]["available"] is True
        assert packet_two["git"]["dirty"] is True
        assert any("thread-notes.md" in line for line in packet_two["git"]["status"])
        assert any("alpha-work.txt" in line for line in packet_two["git"]["status"])
        # ... and the ledger tail hands beta the rows alpha's stint wrote.
        tail_types = [row["event_type"] for row in packet_two["ledger_tail"]]
        assert EventType.THREAD_SEGMENT_ENDED.value in tail_types
        assert EventType.THREAD_HARNESS_SWAPPED.value in tail_types

        # The packet-hash chain: each segment's recorded hash recomputes from
        # the persisted packet, and the two stints started from different
        # packets (the second one grew the context the first one produced).
        for segment in second.thread.segments:
            reread = read_packet(Path(segment.packet_path))
            assert reread.sha256() == segment.packet_sha256
        assert first.segment.packet_sha256 != second.segment.packet_sha256

        # The ledger: ordered, unbroken, one lineage under the thread id.
        events = await ledger.read_correlation(record.correlation_id())
        assert [e.event_type for e in events] == EXPECTED_CHAIN
        assert [e.state_version for e in events] == list(range(1, len(EXPECTED_CHAIN) + 1))
        ok, problems = await ledger.verify_chain(record.correlation_id())
        assert ok, problems
        # The swap row sits between the stints, by construction.
        assert events[4].payload["from_harness"] == "fake-alpha"
        assert events[4].payload["to_harness"] == "fake-beta"
        assert events[4].payload["after_segment"] == first.segment.segment_id

        # The fast handle agrees with the chain: reload from disk, no drift.
        reread_thread = engine.load(record.id)
        assert reread_thread == second.thread

    async def test_codex_approval_flag_refuses_non_codex_swap_before_journaling(
        self,
        engine: ThreadEngine,
        ledger: LedgerStore,
        workspace: Path,
        policy: PolicySettings,
    ) -> None:
        record = await engine.create_thread(
            title="refuse a mismatched approval override",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        await engine.run_segment(record.id)
        before = await ledger.read_correlation(record.correlation_id())

        with pytest.raises(ThreadError, match="supported only by the codex harness"):
            await engine.swap(record.id, harness="fake-beta", approve_for_me=True)

        after = await ledger.read_correlation(record.correlation_id())
        assert [row.event_type for row in after] == [row.event_type for row in before]
        assert engine.load(record.id).segments[-1].harness == "fake-alpha"

    async def test_swap_to_the_same_harness_is_a_fresh_stint(
        self, engine: ThreadEngine, workspace: Path, policy: PolicySettings
    ) -> None:
        record = await engine.create_thread(
            title="same hand twice",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        await engine.run_segment(record.id)
        outcome = await engine.swap(record.id, harness="fake-alpha")
        assert [s.harness for s in outcome.thread.segments] == [
            "fake-alpha",
            "fake-alpha",
        ]


class TestTheApprovalOptInIsOnTheEvidenceChain:
    """The ``--approve-for-me`` posture decision is a recorded fact: the
    STARTED row carries it as an additive key and the segment is stamped
    with it — the ``resume_acknowledged`` precedent, applied to the
    approval posture.

    The codex row is stubbed with the offline fake fixture's argv (and no
    version range to probe): this environment has no ``codex`` binary, so
    the pin is the engine's wiring, not the vendor's behaviour.
    """

    @staticmethod
    def _codex_row_stubbed_to_the_fake_fixture(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import dataclasses

        from paa.thread import harness as harness_module

        stub = dataclasses.replace(
            harness_module.CODEX,
            argv_factory=lambda context: harness_module._fake_argv("fake-alpha"),
            version_range="",  # nothing to probe: no codex binary here
        )
        monkeypatch.setitem(harness_module._REGISTRY, stub.name, stub)

    async def test_the_opt_in_rides_the_started_row_and_the_segment(
        self,
        engine: ThreadEngine,
        ledger: LedgerStore,
        workspace: Path,
        policy: PolicySettings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        self._codex_row_stubbed_to_the_fake_fixture(monkeypatch)
        record = await engine.create_thread(
            title="the approval posture is journalled",
            workspace=workspace,
            policy=policy,
            default_harness="codex",
        )

        outcome = await engine.run_segment(record.id, approve_for_me=True)

        assert outcome.exit_code == 0
        assert outcome.segment.approve_for_me is True
        events = await ledger.read_correlation(record.correlation_id())
        started = next(
            row for row in events if row.event_type is EventType.THREAD_SEGMENT_STARTED
        )
        assert started.payload["approve_for_me"] is True
        # The fast handle agrees with the chain after the reload.
        assert engine.load(record.id).segments[0].approve_for_me is True

    async def test_without_the_opt_in_neither_row_nor_segment_carries_it(
        self,
        engine: ThreadEngine,
        ledger: LedgerStore,
        workspace: Path,
        policy: PolicySettings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        self._codex_row_stubbed_to_the_fake_fixture(monkeypatch)
        record = await engine.create_thread(
            title="the default posture is journalled by its absence",
            workspace=workspace,
            policy=policy,
            default_harness="codex",
        )

        outcome = await engine.run_segment(record.id)

        assert outcome.exit_code == 0
        assert outcome.segment.approve_for_me is False
        events = await ledger.read_correlation(record.correlation_id())
        started = next(
            row for row in events if row.event_type is EventType.THREAD_SEGMENT_STARTED
        )
        assert "approve_for_me" not in started.payload


class TestLedgerBeforeEffect:
    async def test_create_journals_the_grant_and_birth_before_the_file(
        self, engine: ThreadEngine, ledger: LedgerStore, paa_home: Path,
        workspace: Path, policy: PolicySettings,
    ) -> None:
        record = await engine.create_thread(
            title="born on the chain", workspace=workspace, policy=policy
        )
        events = await ledger.read_correlation(record.correlation_id())
        assert [e.event_type for e in events] == [
            EventType.MANDATE_GRANTED,
            EventType.THREAD_CREATED,
        ]
        # The grant row carries exactly the mandate the record holds.
        assert events[0].payload == record.mandate
        # The birth row attests the title without disclosing it.
        assert record.title not in json.dumps(events[1].payload)
        assert events[1].payload["title_sha256"] == _sha256_of_text(record.title)


class TestTheRecordedStory:
    async def test_a_recorded_segment_carries_its_evidence_pointer(
        self, engine: ThreadEngine, ledger: LedgerStore, workspace: Path,
        policy: PolicySettings,
    ) -> None:
        record = await engine.create_thread(
            title="recorded stint",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        outcome = await engine.run_segment(record.id, record=True, timeout_s=60)
        assert outcome.exit_code == 0
        assert outcome.record_run_dir is not None
        assert outcome.record_run_dir.is_dir()

        segment = engine.load(record.id).segments[-1]
        assert segment.record_run_dir == str(outcome.record_run_dir)
        assert segment.exit_code == 0

        events = await ledger.read_correlation(record.correlation_id())
        ended = events[-1]
        assert ended.event_type is EventType.THREAD_SEGMENT_ENDED
        assert ended.payload["record_run_dir"] == str(outcome.record_run_dir)

        # Issue #415: mcp-servers.json lands inside the run dir (never the
        # workspace) and names this exact run's record proxy command.
        cfg_path = outcome.record_run_dir / "mcp-servers.json"
        assert cfg_path.is_file()
        assert not (workspace / "mcp-servers.json").exists()
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        server = cfg["mcpServers"]["paa-record"]
        assert server["args"][-4:] == [
            "record",
            "proxy",
            "--run-dir",
            str(outcome.record_run_dir),
        ]
        # Non-opencode harnesses must not receive opencode-mcp.json.
        assert not (outcome.record_run_dir / "opencode-mcp.json").exists()

    async def test_recorded_opencode_segment_writes_opencode_mcp_config(
        self, engine: ThreadEngine, workspace: Path,
        policy: PolicySettings, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Issue #415: ``opencode`` under ``--record`` writes ``opencode-mcp.json``
        into the run dir (never the workspace) with the unbuffered proxy argv."""
        import sys

        from paa.thread import harness as harness_module
        from paa.thread.harness import (
            BindingContext,
            HarnessBinding,
            _fake_argv,
            _opencode_env,
        )

        captured_env: list[dict[str, str]] = []

        def _fake_opencode_env(ctx: BindingContext) -> dict[str, str]:
            env = _opencode_env(ctx)
            captured_env.append(env)
            return env

        fake_opencode = HarnessBinding(
            name="opencode",
            description="offline fake standing in for opencode",
            argv_factory=lambda ctx: _fake_argv("fake-alpha"),
            env_factory=_fake_opencode_env,
            host_path_argv=True,
            verified=True,
        )
        # #301 resolves the binding twice — the engine's preflight and the
        # shared ``HarnessRunner.prepare``, each through ``paa.thread.harness``'s
        # own ``get_binding`` — so the fake is registered in the registry both
        # read, not patched onto the engine module's name alone.
        monkeypatch.setitem(harness_module._REGISTRY, "opencode", fake_opencode)

        record = await engine.create_thread(
            title="recorded opencode stint",
            workspace=workspace,
            policy=policy,
            default_harness="opencode",
        )
        outcome = await engine.run_segment(record.id, record=True, timeout_s=60)
        assert outcome.exit_code == 0
        assert outcome.record_run_dir is not None

        oc_path = outcome.record_run_dir / "opencode-mcp.json"
        assert oc_path.is_file()
        assert not (workspace / "opencode-mcp.json").exists()
        oc_cfg = json.loads(oc_path.read_text(encoding="utf-8"))
        oc_server = oc_cfg["mcp"]["paa-record"]
        assert oc_server["enabled"] is True
        assert oc_server["command"][0] == sys.executable
        assert oc_server["command"][1] == "-u"
        assert oc_server["command"][-4:] == [
            "record",
            "proxy",
            "--run-dir",
            str(outcome.record_run_dir),
        ]
        assert captured_env[-1]["OPENCODE_CONFIG"] == str(oc_path)

    async def test_a_plain_segment_names_its_lesser_evidence_honestly(
        self, engine: ThreadEngine, ledger: LedgerStore, workspace: Path,
        policy: PolicySettings,
    ) -> None:
        record = await engine.create_thread(
            title="plain stint",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        outcome = await engine.run_segment(record.id)
        assert outcome.record_run_dir is None
        assert not (workspace / "mcp-servers.json").exists()
        events = await ledger.read_correlation(record.correlation_id())
        assert events[-1].payload["record_run_dir"] is None


class TestTheInterruptedClose:
    async def test_a_crash_dangled_segment_is_closed_as_interrupted(
        self, engine: ThreadEngine, ledger: LedgerStore, paa_home: Path,
        workspace: Path, policy: PolicySettings,
    ) -> None:
        record = await engine.create_thread(
            title="a crash mid-stint",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        await engine.run_segment(record.id)

        # A crash: a segment opened and never closed, the file saved under it.
        # A hand-opened stint predates crash-truth recording (no start
        # manifest), so its close is UNKNOWN and its resume needs the explicit
        # acknowledge — see tests/thread/test_crash_truth.py for the full
        # verdict behaviour.
        thread = engine.load(record.id)
        thread.open_segment(
            Segment(
                segment_id="seg-crash",
                harness="fake-alpha",
                started_at=datetime.now(UTC).isoformat(timespec="milliseconds"),
                packet_sha256="b" * 64,
            )
        )
        save_thread(paa_home, thread)

        outcome = await engine.run_segment(record.id, acknowledge_workspace=True)
        segments = outcome.thread.segments
        assert [s.ended_reason for s in segments] == [
            "completed",
            "interrupted",
            "completed",
        ]
        assert segments[1].exit_code is None

        events = await ledger.read_correlation(record.correlation_id())
        # The interrupted close is journalled before the new stint starts.
        types = [e.event_type for e in events]
        assert types[4] is EventType.THREAD_SEGMENT_ENDED
        assert events[4].payload["reason"] == "interrupted"
        assert events[4].payload["segment_id"] == "seg-crash"
        assert types[5] is EventType.THREAD_SEGMENT_STARTED


class TestWorktrees:
    async def test_a_worktree_thread_runs_on_its_own_branch(
        self, engine: ThreadEngine, ledger: LedgerStore, paa_home: Path,
        git_repo: Path, policy: PolicySettings,
    ) -> None:
        record = await engine.create_thread(
            title="isolated tree",
            workspace=git_repo,
            policy=policy,
            default_harness="fake-alpha",
            worktree=True,
        )
        assert record.workspace == str(
            paa_home / "threads" / "worktrees" / record.id
        )
        outcome = await engine.run_segment(record.id)
        assert outcome.exit_code == 0
        # The harness's effects landed in the worktree, not the operator's tree.
        assert (Path(record.workspace) / "thread-notes.md").is_file()
        assert not (git_repo / "thread-notes.md").exists()

        branch = await asyncio.to_thread(
            lambda: subprocess.run(
                ["git", "-C", record.workspace, "branch", "--show-current"],
                capture_output=True,
                text=True,
            )
        )
        assert branch.stdout.strip() == f"paa-thread/{record.id}"
        status = await asyncio.to_thread(
            lambda: subprocess.run(
                ["git", "-C", str(git_repo), "status", "--porcelain"],
                capture_output=True,
                text=True,
            )
        )
        assert status.stdout.strip() == ""  # the operator's checkout stays clean


class TestMemoryHalf:
    async def test_recalled_facts_reach_the_packet(
        self, ledger: LedgerStore, paa_home: Path, workspace: Path,
        policy: PolicySettings,
    ) -> None:
        recalled = ContextElement(
            id="fact:1",
            content="the flaky test is order-dependent",
            relevance=0.9,
            confidence=0.8,
            importance=0.5,
            memory_domain="semantic",
        )
        engine = ThreadEngine(
            ledger=ledger,
            home=paa_home,
            sandbox=SubprocessSandbox(),
            memory_source=FakeMemorySource([recalled]),
        )
        record = await engine.create_thread(
            title="with memory", workspace=workspace, policy=policy,
            default_harness="fake-alpha",
        )
        outcome = await engine.run_segment(record.id)
        packet = json.loads(outcome.packet_path.read_text(encoding="utf-8"))
        contents = [element["content"] for element in packet["memory"]["elements"]]
        assert "the flaky test is order-dependent" in contents
        assert any(content.startswith("objective: ") for content in contents)


class TestRefusals:
    async def test_create_refuses_a_missing_workspace(
        self, engine: ThreadEngine, tmp_path: Path, policy: PolicySettings
    ) -> None:
        with pytest.raises(ThreadError, match="existing directory"):
            await engine.create_thread(
                title="nowhere", workspace=tmp_path / "nope", policy=policy
            )

    async def test_create_refuses_an_empty_title(
        self, engine: ThreadEngine, workspace: Path, policy: PolicySettings
    ) -> None:
        with pytest.raises(ThreadError, match="non-empty title"):
            await engine.create_thread(title="   ", workspace=workspace, policy=policy)

    async def test_create_refuses_an_unknown_default_harness(
        self, engine: ThreadEngine, workspace: Path, policy: PolicySettings
    ) -> None:
        with pytest.raises(ThreadError, match="unknown harness"):
            await engine.create_thread(
                title="x", workspace=workspace, policy=policy, default_harness="cursor"
            )

    async def test_run_refuses_an_unknown_harness(
        self, engine: ThreadEngine, workspace: Path, policy: PolicySettings
    ) -> None:
        record = await engine.create_thread(
            title="x", workspace=workspace, policy=policy, default_harness="fake-alpha"
        )
        with pytest.raises(ThreadError, match="unknown harness"):
            await engine.run_segment(record.id, harness="fake-omega")

    async def test_run_refuses_when_no_harness_is_resolvable(
        self, engine: ThreadEngine, workspace: Path, policy: PolicySettings
    ) -> None:
        record = await engine.create_thread(title="x", workspace=workspace, policy=policy)
        with pytest.raises(ThreadError, match="no harness to run"):
            await engine.run_segment(record.id)

    async def test_swap_refuses_before_any_segment_exists(
        self, engine: ThreadEngine, workspace: Path, policy: PolicySettings
    ) -> None:
        record = await engine.create_thread(
            title="x", workspace=workspace, policy=policy, default_harness="fake-alpha"
        )
        with pytest.raises(ThreadError, match="nothing to swap from"):
            await engine.swap(record.id, harness="fake-beta")

    async def test_a_closed_thread_refuses_further_segments(
        self, engine: ThreadEngine, paa_home: Path, workspace: Path,
        policy: PolicySettings,
    ) -> None:
        record = await engine.create_thread(
            title="done", workspace=workspace, policy=policy,
            default_harness="fake-alpha",
        )
        thread = engine.load(record.id)
        thread.status = ThreadStatus.CLOSED
        save_thread(paa_home, thread)
        with pytest.raises(ThreadError, match="closed"):
            await engine.run_segment(record.id)

    async def test_run_refuses_an_unknown_thread(self, engine: ThreadEngine) -> None:
        with pytest.raises(ThreadError, match="no readable thread record"):
            await engine.run_segment(str(uuid.uuid4()))

    async def test_load_refuses_an_unknown_thread(self, engine: ThreadEngine) -> None:
        with pytest.raises(ThreadError):
            engine.load(str(uuid.uuid4()))


class TestTheTwoProcessContract:
    """A second writer may journal and save its own stint while this call's
    harness runs. The write-back must close this stint on the bytes as the
    shared record now holds them — never on the stale copy this call
    loaded at its start, whose save would erase the rival's stint from the
    fast handle while the ledger (the serialised truth) keeps it."""

    def _rival_writer(
        self,
        sandbox: SubprocessSandbox,
        ledger: LedgerStore,
        paa_home: Path,
        thread_id: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Schedule a rival writer to save its own closed stint while this
        call's harness runs — the exact window the stale write-back used
        to clobber. Fires only on the harness run itself, not on the git
        probes the packet assembly runs through the same sandbox."""
        real_run = sandbox.run

        async def rival_writer(spec: object) -> object:
            if spec.command[0] != sys.executable:  # type: ignore[attr-defined]
                return await real_run(spec)  # type: ignore[arg-type]
            rival = load_thread(paa_home, thread_id)
            rival.open_segment(
                Segment(
                    segment_id="seg-rival",
                    harness="fake-alpha",
                    started_at=datetime.now(UTC).isoformat(timespec="milliseconds"),
                    packet_sha256="c" * 64,
                    owner_pid=os.getpid(),
                )
            )
            rival.close_segment(
                "seg-rival",
                ended_at=datetime.now(UTC).isoformat(timespec="milliseconds"),
                reason="completed",
                exit_code=0,
                timed_out=False,
                duration_ms=1.0,
                record_run_dir=None,
            )
            save_thread(paa_home, rival)
            # The rival journals its stint too — a real second engine does,
            # and the ledger is the serialised truth either process reads.
            journal = ThreadJournal(ledger, rival.correlation_id())
            await journal.segment_started(
                "seg-rival",
                harness="fake-alpha",
                packet_sha256="c" * 64,
                workspace=rival.workspace,
            )
            await journal.segment_ended(
                "seg-rival",
                harness="fake-alpha",
                reason="completed",
                exit_code=0,
                timed_out=False,
                duration_ms=1.0,
                record_run_dir=None,
            )
            return await real_run(spec)  # type: ignore[arg-type]

        monkeypatch.setattr(sandbox, "run", rival_writer)

    async def test_a_rival_stint_saved_mid_flight_is_not_erased(
        self,
        engine: ThreadEngine,
        sandbox: SubprocessSandbox,
        ledger: LedgerStore,
        paa_home: Path,
        workspace: Path,
        policy: PolicySettings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        record = await engine.create_thread(
            title="two processes, one thread",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        self._rival_writer(sandbox, ledger, paa_home, record.id, monkeypatch)

        outcome = await engine.run_segment(record.id)

        # The rival's stint survived the write-back on the shared record…
        on_disk = load_thread(paa_home, record.id)
        ids = [s.segment_id for s in on_disk.segments]
        assert "seg-rival" in ids
        # …and this stint closed "completed" on those same shared bytes.
        assert outcome.segment is not None
        mine = next(
            s for s in on_disk.segments if s.segment_id == outcome.segment.segment_id
        )
        assert mine.ended_reason == "completed"
        assert outcome.segment.ended_reason == "completed"
        # The returned handle is the shared record's state, not the stale copy.
        assert "seg-rival" in [s.segment_id for s in outcome.thread.segments]
        # The ledger carries both stints' outcomes: the rival's stint ended
        # while this call's harness ran, so its row precedes ours.
        events = await ledger.read_correlation(record.correlation_id())
        ended = [
            e for e in events if e.event_type is EventType.THREAD_SEGMENT_ENDED
        ]
        assert [e.payload["segment_id"] for e in ended] == [
            "seg-rival",
            outcome.segment.segment_id,
        ]

    async def test_a_rival_close_of_this_stint_is_not_rewritten(
        self,
        engine: ThreadEngine,
        sandbox: SubprocessSandbox,
        paa_home: Path,
        workspace: Path,
        policy: PolicySettings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A crash-recovery sweep in another process closed this stint
        while the harness ran: history is not rewritten — the outcome
        reports the segment as the shared record already holds it, and the
        write-back raises no double-close."""
        record = await engine.create_thread(
            title="closed by the recovery sweep",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        real_run = sandbox.run

        async def rival_closer(spec: object) -> object:
            if spec.command[0] != sys.executable:  # type: ignore[attr-defined]
                return await real_run(spec)  # type: ignore[arg-type]
            rival = load_thread(paa_home, record.id)
            dangling = rival.last_open_segment()
            assert dangling is not None
            rival.close_segment(
                dangling.segment_id,
                ended_at=datetime.now(UTC).isoformat(timespec="milliseconds"),
                reason="interrupted",
                exit_code=None,
                timed_out=False,
                duration_ms=5.0,
                record_run_dir=None,
            )
            save_thread(paa_home, rival)
            return await real_run(spec)  # type: ignore[arg-type]

        monkeypatch.setattr(sandbox, "run", rival_closer)

        outcome = await engine.run_segment(record.id)
        assert outcome.segment is not None
        assert outcome.segment.ended_reason == "interrupted"

    async def test_a_vanished_stint_still_reports_its_outcome(
        self,
        engine: ThreadEngine,
        sandbox: SubprocessSandbox,
        paa_home: Path,
        workspace: Path,
        policy: PolicySettings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A writer holding a pre-segment copy saved over the shared file,
        and this stint vanished from it. The write-back neither raises nor
        resurrects: the outcome reports the stint this call opened, and the
        on-disk record keeps the state its last writer left it in."""
        record = await engine.create_thread(
            title="stale writer over the shared file",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        real_run = sandbox.run

        async def stale_overwriter(spec: object) -> object:
            if spec.command[0] != sys.executable:  # type: ignore[attr-defined]
                return await real_run(spec)  # type: ignore[arg-type]
            stale = load_thread(paa_home, record.id)
            stale.segments.clear()  # a copy taken before this stint opened
            save_thread(paa_home, stale)
            return await real_run(spec)  # type: ignore[arg-type]

        monkeypatch.setattr(sandbox, "run", stale_overwriter)

        outcome = await engine.run_segment(record.id)
        assert outcome.segment is not None
        assert outcome.segment.is_open  # never closed anywhere: stated as-is
        assert load_thread(paa_home, record.id).segments == []

    async def test_a_stint_in_flight_in_this_process_is_never_interrupted(
        self,
        engine: ThreadEngine,
        ledger: LedgerStore,
        paa_home: Path,
        workspace: Path,
        policy: PolicySettings,
    ) -> None:
        """Two concurrent calls in one process: the second call must not
        mislabel the first's live stint as ``interrupted`` — the in-flight
        registry is the guard."""
        record = await engine.create_thread(
            title="concurrent in one interpreter",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        await engine.run_segment(record.id)

        # A dangled stint this process is (nominally) running right now.
        thread = engine.load(record.id)
        thread.open_segment(
            Segment(
                segment_id="seg-live",
                harness="fake-alpha",
                started_at=datetime.now(UTC).isoformat(timespec="milliseconds"),
                packet_sha256="b" * 64,
                owner_pid=os.getpid(),
            )
        )
        save_thread(paa_home, thread)
        thread_engine_module._INFLIGHT_SEGMENTS.add("seg-live")
        try:
            outcome = await engine.run_segment(record.id)
        finally:
            thread_engine_module._INFLIGHT_SEGMENTS.discard("seg-live")

        reasons = [s.ended_reason for s in outcome.thread.segments]
        assert reasons == ["completed", None, "completed"]

    async def test_a_dead_coroutine_stint_in_this_process_is_still_interrupted(
        self,
        engine: ThreadEngine,
        paa_home: Path,
        workspace: Path,
        policy: PolicySettings,
    ) -> None:
        """The mirror case: a stint owned by *this* process but no longer
        in flight is a crashed coroutine's debris — closed on touch, as
        before. The in-flight guard does not shield it."""
        record = await engine.create_thread(
            title="a coroutine that died",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        await engine.run_segment(record.id)
        thread = engine.load(record.id)
        thread.open_segment(
            Segment(
                segment_id="seg-dead-coroutine",
                harness="fake-alpha",
                started_at=datetime.now(UTC).isoformat(timespec="milliseconds"),
                packet_sha256="b" * 64,
                owner_pid=os.getpid(),
            )
        )
        save_thread(paa_home, thread)

        # A hand-opened stint carries no crash truth, so the resume after its
        # interrupted close needs the explicit acknowledge (UNKNOWN verdict).
        outcome = await engine.run_segment(record.id, acknowledge_workspace=True)
        reasons = [s.ended_reason for s in outcome.thread.segments]
        assert reasons == ["completed", "interrupted", "completed"]

    async def test_a_live_foreign_owner_is_not_interrupted_by_a_touch(
        self,
        engine: ThreadEngine,
        paa_home: Path,
        workspace: Path,
        policy: PolicySettings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A dangled stint owned by a *different, live* process is a stint
        in flight on another host: closing it would mislabel a running
        harness and collide its eventual ``completed`` row with this
        ``interrupted`` row. It stays visible instead."""
        record = await engine.create_thread(
            title="owned by another live process",
            workspace=workspace,
            policy=policy,
            default_harness="fake-alpha",
        )
        await engine.run_segment(record.id)
        thread = engine.load(record.id)
        thread.open_segment(
            Segment(
                segment_id="seg-foreign",
                harness="fake-alpha",
                started_at=datetime.now(UTC).isoformat(timespec="milliseconds"),
                packet_sha256="b" * 64,
                owner_pid=999_999_999,  # not this process
            )
        )
        save_thread(paa_home, thread)
        monkeypatch.setattr(thread_engine_module, "_owner_alive", lambda pid: True)

        outcome = await engine.run_segment(record.id)
        reasons = [s.ended_reason for s in outcome.thread.segments]
        assert reasons == ["completed", None, "completed"]


class TestOwnerLiveness:
    """The pid probe behind the foreign-owner guard: it must answer for a
    dead owner and refuse to guess when it cannot answer at all."""

    def test_a_dead_pid_is_not_alive(self) -> None:
        proc = subprocess.Popen([sys.executable, "-c", "pass"])
        proc.wait()
        assert _owner_alive(proc.pid) is False

    def test_an_unanswerable_probe_is_conservatively_alive(self) -> None:
        """``pid <= 0`` cannot be probed: the conservative direction keeps
        the stint visible rather than closing it on a guess."""
        assert _owner_alive(0) is True
        assert _owner_alive(-1) is True


# -- the worktree is a host-side effect with its own failure modes ------------


class TestCreateWorktreeRefusals:
    """``create_worktree`` execs git directly; each failure mode is refused
    as a ``ThreadError`` that says what actually went wrong (row 546).

    A missing or broken ``git`` used to escape as the raw ``OSError`` the
    spawn raised, and neither git spawn had a timeout — a hung git wedged
    ``paa thread new --worktree`` for good.
    """

    async def test_a_target_that_is_not_a_repository_is_refused(
        self, workspace: Path, tmp_path: Path
    ) -> None:
        with pytest.raises(ThreadError, match="not a git repository"):
            await thread_engine_module.create_worktree(
                workspace, branch="paa-thread/x", path=tmp_path / "wt"
            )

    async def test_a_missing_git_binary_is_a_thread_error(
        self, git_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        empty = tmp_path / "bin"
        empty.mkdir()
        monkeypatch.setenv("PATH", str(empty))
        with pytest.raises(ThreadError, match="git is unavailable"):
            await thread_engine_module.create_worktree(
                git_repo, branch="paa-thread/x", path=tmp_path / "wt"
            )

    async def test_a_git_that_answers_nothing_is_killed_and_refused(
        self, git_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake = tmp_path / "bin"
        fake.mkdir()
        (fake / "git").write_text("#!/bin/sh\nwhile :; do :; done\n")
        (fake / "git").chmod(0o755)
        monkeypatch.setenv("PATH", str(fake))
        monkeypatch.setattr(thread_engine_module, "_GIT_TIMEOUT_S", 0.3)

        with pytest.raises(ThreadError, match="did not answer within"):
            await thread_engine_module.create_worktree(
                git_repo, branch="paa-thread/x", path=tmp_path / "wt"
            )


async def test_a_failed_worktree_leaves_the_grant_and_birth_rows(
    engine: ThreadEngine,
    ledger: LedgerStore,
    paa_home: Path,
    workspace: Path,
    policy: PolicySettings,
) -> None:
    """The ledger rows precede the checkout they describe (row 547).

    A ``git worktree add`` failure used to abort *before* any ledger row —
    a real host-side effect (or its refusal) with nothing on the chain to
    vouch for it, against the package's "journalled before the effects
    they describe" invariant. The grant and the birth land first now, so a
    git failure leaves an attributable lineage: the rows name the workspace
    the thread was about to get, and neither the worktree nor the record
    file exists.
    """
    with pytest.raises(ThreadError, match="not a git repository"):
        await engine.create_thread(
            title="the worktree cannot be added",
            workspace=workspace,  # a plain directory, not a repository
            policy=policy,
            default_harness="fake-alpha",
            worktree=True,
        )

    events = await ledger.events_since(datetime(2000, 1, 1, tzinfo=UTC))
    assert [e.event_type for e in events] == [
        EventType.MANDATE_GRANTED,
        EventType.THREAD_CREATED,
    ]
    thread_id = events[0].correlation_id
    # The rows point at the workspace the thread was *about* to get — and
    # the effect itself never happened.
    mandate_workspace = events[0].payload["scope"]["workspace"]
    assert "threads/worktrees" in str(mandate_workspace)
    assert not Path(mandate_workspace).exists()
    assert not (paa_home / "threads" / f"{thread_id}.json").exists()


async def test_swap_refuses_an_unverified_binding_before_journaling(
    engine: ThreadEngine,
    ledger: LedgerStore,
    workspace: Path,
    policy: PolicySettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issue #299: a refused swap leaves no transition row and closes nothing.

    swap() used to check the binding without requiring verification, write the
    harness_swapped row, and only then have run_segment refuse the unverified
    target. The ledger ended with a transition over a segment that never ran.
    """
    from paa.thread import harness as harness_module
    from paa.thread.harness import HarnessBinding

    unverified = HarnessBinding(
        name="assumed-vendor",
        description="a row whose facts are still assumed",
        argv_factory=lambda context: ("assumed-vendor",),
    )
    monkeypatch.setitem(harness_module._REGISTRY, unverified.name, unverified)

    record = await engine.create_thread(
        title="refuse an unverified swap target",
        workspace=workspace,
        policy=policy,
        default_harness="fake-alpha",
    )
    await engine.run_segment(record.id)
    before = await ledger.read_correlation(record.correlation_id())
    segments_before = len(engine.load(record.id).segments)

    with pytest.raises(ThreadError, match="HARNESS_FACTS_UNVERIFIED"):
        await engine.swap(record.id, harness="assumed-vendor")

    after = await ledger.read_correlation(record.correlation_id())
    assert [row.event_type for row in after] == [row.event_type for row in before]
    assert len(engine.load(record.id).segments) == segments_before
