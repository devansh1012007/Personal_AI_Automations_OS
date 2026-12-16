"""The coder shell-drift settle (W2-IMPL-01, T-103 — the post-run half of D1-A).

What is pinned here
-------------------
* The D1-A landed shape end-to-end: the ``workspace_drift`` *candidate* is
  minted at the capture seam (before the PROPOSED row), so PROPOSED carries
  it for the crash windows, and the post-call settle confirms it on drift
  (test a / c) or clears it via the frozen-ctx replace (test b: a read-only
  call's outcome rows mint nothing, on any compensable surface).
* The capture-time backup: the pre-call tree is mirrored at the deterministic
  ``<paa-home>/workspace-backups/<effect_id>`` location, and the journaled
  compensation — rebuilt from the COMPLETED payload alone — executes through
  ``apply_snapshot_compensation`` to restore a post-shell tree to the
  pre-call manifest (remove_extraneous), test d.
* The crash window: kill after PROPOSED-with-drift (the mutation landed, the
  COMPLETED row never did) — the boot sweep carries the candidate to the
  FAILED close exactly once, and a second sweep adds no rows (test e).
* The refusal boundary: a shell whose undo cannot be made durable (the
  backup target is a pre-created FILE where the directory must be) is denied
  before PROPOSED, never executed unrestorable (test f).

Harness style: the landed producer suite's (``tests/effects/
test_producer.py``) — a scripted-model ``AgentLoop`` over a real
``LedgerToolJournal``, real store, real workspace, real blob fake, and a
deterministic mutating sandbox double: a ``DryRunSandbox`` subclass whose
canned step performs the scripted filesystem mutation at exactly the moment
a real backend's child would. The workspace is rooted one level below
``tmp_path`` so the ledger db's own SQLite sidecars — which grow with every
journalled row — cannot read as drift between the pre-call and post-call
captures.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from paa.coder.journal import LedgerToolJournal
from paa.coder.loop import AgentLoop, ModelTurn, ToolCall, ToolCtx
from paa.coder.permissions import PermissionMode, ToolPermissionPolicy
from paa.coder.session import Session
from paa.coder.shell_tools import build_bash_tool
from paa.coder.workspace import Workspace
from paa.core.types import EventType, new_correlation_id
from paa.effects.files import apply_snapshot_compensation, workspace_backup_dir
from paa.effects.registry import EffectRegistry
from paa.effects.spec import (
    CompensationAction,
    CompensationSpec,
    EffectKind,
    effect_id_for_tool_call,
)
from paa.ledger.events import BlobStoreLike
from paa.ledger.recovery import RecoveryEngine
from paa.ledger.store import LedgerStore
from paa.sandbox.base import SandboxResult, SandboxSpec
from paa.sandbox.dryrun_backend import DryRunSandbox
from paa.validation.workspace import MANIFEST_HASH_MARKER, WorkspaceSnapshot
from tests.effects.conftest import FakeBlobStore


def _ws_root(tmp_path: Path) -> Path:
    """A workspace directory disjoint from the ledger db's own files.

    The ``db`` fixture's SQLite sidecars (``test.db-wal``/``-shm``) grow
    with every journalled row; a workspace rooted at ``tmp_path`` itself
    would read that growth as drift between the pre-call and post-call
    captures even for a command that changes nothing. Rooting the
    workspace one level down makes the settle's answer about the shell
    call alone.
    """
    root = tmp_path / "ws"
    root.mkdir()
    return root


class _ScriptedModel:
    def __init__(self) -> None:
        self.turns: list[ModelTurn] = []

    async def propose(
        self, window: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ModelTurn:
        if not self.turns:
            raise AssertionError("scripted model exhausted — the loop proposed an extra step")
        return self.turns.pop(0)


class MutatingSandbox(DryRunSandbox):
    """A ``DryRunSandbox`` whose canned step performs the scripted mutation.

    The dry-run backend's own docstring names "deterministic tests" as one
    of its two real uses. The drift settle is one of those layers — what
    it needs from the backend is a shell call that *actually mutates* the
    tree at exactly the moment a real child's effects would land. This
    double keeps the canned success result (exit 0) and performs the
    scripted filesystem mutation against the workspace root inside
    ``run``, which is that moment in the producer's timeline.
    """

    def __init__(self, root: Path, steps: Sequence[Callable[[Path], None]]) -> None:
        super().__init__(stdout="ok")
        self._root = root
        self._steps = list(steps)

    async def run(self, spec: SandboxSpec) -> SandboxResult:
        for step in self._steps:
            step(self._root)
        return await super().run(spec)


class DriftHarness:
    """A journalled coder loop over the real bash tool and a mutating double.

    The ``ProducerHarness`` shape (tests/effects/test_producer.py)
    narrowed to the shell surface: a real ``AgentLoop`` over a real
    ``LedgerToolJournal`` and store, a real workspace, the real
    ``BashTool`` — only the backend is the deterministic mutating double,
    and the blob store is the shared ``FakeBlobStore`` the producer tests
    already use.
    """

    def __init__(
        self,
        ledger: LedgerStore,
        workspace_root: Path,
        *,
        blob_store: BlobStoreLike,
        steps: Sequence[Callable[[Path], None]] = (),
        permissions: ToolPermissionPolicy | None = None,
    ) -> None:
        self.cid = new_correlation_id()
        self.workspace = workspace_root
        self.blob_store = blob_store
        ws = Workspace(root=workspace_root)
        self.tools: dict[str, Any] = {
            "bash": build_bash_tool(ws, sandbox=MutatingSandbox(workspace_root, steps))
        }
        self.journal = LedgerToolJournal(ledger, self.cid, blob_store=blob_store)
        self.loop = AgentLoop(
            _ScriptedModel(),
            self.tools,
            session=Session("sess-1"),
            permissions=permissions or ToolPermissionPolicy(mode=PermissionMode.BYPASS),
            journal=self.journal,
            workspace=ws,
        )

    @property
    def model(self) -> _ScriptedModel:
        model = self.loop._model
        assert isinstance(model, _ScriptedModel)
        return model


@pytest.fixture
def blob_store() -> FakeBlobStore:
    return FakeBlobStore()


def _make(relative: str, content: bytes) -> Callable[[Path], None]:
    """One scripted mutation: write ``content`` at ``relative``."""

    def step(workspace_root: Path) -> None:
        (workspace_root / relative).write_bytes(content)

    return step


def _delete(relative: str) -> Callable[[Path], None]:
    """One scripted mutation: unlink ``relative``."""

    def step(workspace_root: Path) -> None:
        (workspace_root / relative).unlink()

    return step


class TestDriftEffects:
    async def test_shell_call_that_creates_a_file_mints_a_restorable_drift_effect(
        self, ledger: LedgerStore, tmp_path: Path, paa_home: Path, blob_store: FakeBlobStore
    ) -> None:
        ws = _ws_root(tmp_path)
        (ws / "note.txt").write_bytes(b"hi\n")
        harness = DriftHarness(
            ledger,
            ws,
            blob_store=blob_store,
            steps=[_make("made.txt", b"created\n")],
        )
        harness.model.turns = [
            ModelTurn(
                tool_calls=[ToolCall("bash", {"command": "echo x > made.txt"}, "call-1")],
            ),
            ModelTurn(text="done"),
        ]
        result = await harness.loop.run("shell write")
        assert result.final_text == "done"
        assert result.denied_calls == 0
        assert result.failed_calls == 0
        assert (ws / "made.txt").read_bytes() == b"created\n"

        rows = await ledger.read_correlation(harness.cid)
        proposed = next(r for r in rows if r.event_type is EventType.TOOL_CALL_PROPOSED)
        completed = next(r for r in rows if r.event_type is EventType.TOOL_CALL_COMPLETED)
        # The COMPLETED row carries the *confirmed* candidate — byte-equal to
        # the one PROPOSED already carried (the crash-window record).
        effect = completed.payload["effect"]
        assert effect == proposed.payload["effect"]
        assert effect["v"] == 2
        assert effect["kind"] == "workspace_drift"
        assert effect["id"] == effect_id_for_tool_call(str(harness.cid), "sess-1", "call-1")
        assert effect["owner"]["event_type"] == "TOOL_CALL_COMPLETED"
        assert effect["owner"]["discriminator"] == "sess-1:call-1:COMPLETED"
        compensation = effect["compensation"]
        assert compensation["action"] == "restore_snapshot"
        assert compensation["path"] is None  # the v2 invariant table
        assert compensation["manifest_ref"] == proposed.payload["workspace_manifest_ref"]
        assert compensation["manifest_hash"] == proposed.payload["workspace_manifest_hash"]
        # The pair addresses a real blob: the pre-call manifest document.
        manifest = json.loads(blob_store.get(compensation["manifest_ref"]).decode("utf-8"))
        assert manifest["entries"]["note.txt"] == hashlib.sha256(b"hi\n").hexdigest()
        assert "made.txt" not in manifest["entries"]
        # Restorable: the backup tree exists at the deterministic per-effect
        # location and mirrors the pre-call tree (the creation is not in it).
        backup = paa_home / "workspace-backups" / effect["id"]
        assert (backup / "note.txt").read_bytes() == b"hi\n"
        assert not (backup / "made.txt").exists()
        # The registry surfaces the confirmed effect off the COMPLETED row.
        scope_effects = await EffectRegistry(ledger).effects_for_scope(harness.cid)
        assert [se.spec.kind for se in scope_effects] == [EffectKind.WORKSPACE_DRIFT]
        assert scope_effects[0].spec.effect_id == effect["id"]
        # The outcome row does not repeat the manifest pair: PROPOSED is the
        # crash-window record; the drift effect's compensation carries the pair.
        assert "workspace_manifest_ref" not in completed.payload

    async def test_read_only_shell_mints_no_compensable_effect(
        self, ledger: LedgerStore, tmp_path: Path, paa_home: Path, blob_store: FakeBlobStore
    ) -> None:
        ws = _ws_root(tmp_path)
        (ws / "note.txt").write_bytes(b"hi\n")
        harness = DriftHarness(ledger, ws, blob_store=blob_store)  # no steps: mutates nothing
        harness.model.turns = [
            ModelTurn(tool_calls=[ToolCall("bash", {"command": "cat note.txt"}, "call-ro")]),
            ModelTurn(text="done"),
        ]
        result = await harness.loop.run("read only")
        assert result.denied_calls == 0
        assert result.failed_calls == 0

        rows = await ledger.read_correlation(harness.cid)
        proposed = next(r for r in rows if r.event_type is EventType.TOOL_CALL_PROPOSED)
        completed = next(r for r in rows if r.event_type is EventType.TOOL_CALL_COMPLETED)
        # PROPOSED carries the candidate — (e)'s precondition, durable before
        # the shell ran...
        candidate = proposed.payload["effect"]
        assert candidate["kind"] == "workspace_drift"
        assert candidate["compensation"]["action"] == "restore_snapshot"
        assert proposed.payload["workspace_manifest_ref"] == candidate["compensation"][
            "manifest_ref"
        ]
        # ...and the settle clears it: a no-drift call's outcome row mints
        # nothing on any compensable surface.
        assert "effect" not in completed.payload
        scope_effects = await EffectRegistry(ledger).effects_for_scope(harness.cid)
        assert scope_effects == []
        assert (ws / "note.txt").read_bytes() == b"hi\n"

    async def test_deleting_shell_call_mints_drift(
        self, ledger: LedgerStore, tmp_path: Path, paa_home: Path, blob_store: FakeBlobStore
    ) -> None:
        ws = _ws_root(tmp_path)
        (ws / "victim.txt").write_bytes(b"victim bytes\n")
        harness = DriftHarness(ledger, ws, blob_store=blob_store, steps=[_delete("victim.txt")])
        harness.model.turns = [
            ModelTurn(tool_calls=[ToolCall("bash", {"command": "rm victim.txt"}, "call-del")]),
            ModelTurn(text="done"),
        ]
        await harness.loop.run("shell delete")
        assert not (ws / "victim.txt").exists()

        rows = await ledger.read_correlation(harness.cid)
        completed = next(r for r in rows if r.event_type is EventType.TOOL_CALL_COMPLETED)
        effect = completed.payload["effect"]
        # A shell `rm` is workspace_drift; the coder's delete TOOL mints
        # file_delete via plan_file_effect — different tools, different
        # paths, no double-mint (the brief's trap 1).
        assert effect["kind"] == "workspace_drift"
        assert effect["compensation"]["action"] == "restore_snapshot"
        assert effect["compensation"]["path"] is None
        scope_effects = await EffectRegistry(ledger).effects_for_scope(harness.cid)
        assert [se.spec.kind for se in scope_effects] == [EffectKind.WORKSPACE_DRIFT]


class TestMirrorGC:
    """R-W2-002: the pre-call mirror is pruned at the two provably-unneeded
    points — the no-drift settle-clear (no row will ever reference it) and
    the DENIED close (a denied row carries no effect) — and KEPT for
    FAILED-carried and COMPLETED-carried candidates (the compensable ones).
    A read-only session must leave zero mirror dirs; a drift call exactly
    one."""

    async def test_a_read_only_shell_leaves_no_mirror_dir(
        self, ledger: LedgerStore, tmp_path: Path, paa_home: Path, blob_store: FakeBlobStore
    ) -> None:
        """The settle-clear prunes: the candidate was cleared (no drift),
        so no row references the mirror — the full-tree copy minted before
        the shell even ran is garbage the loop now collects."""
        ws = _ws_root(tmp_path)
        (ws / "note.txt").write_bytes(b"hi\n")
        harness = DriftHarness(ledger, ws, blob_store=blob_store)
        harness.model.turns = [
            ModelTurn(tool_calls=[ToolCall("bash", {"command": "cat note.txt"}, "call-ro")]),
            ModelTurn(text="done"),
        ]
        await harness.loop.run("read only")

        rows = await ledger.read_correlation(harness.cid)
        assert "effect" not in [
            r.payload for r in rows if r.event_type is EventType.TOOL_CALL_COMPLETED
        ][0]
        backups = paa_home / "workspace-backups"
        assert not backups.exists() or list(backups.iterdir()) == []

    async def test_a_permission_denied_shell_leaves_no_mirror_dir(
        self, ledger: LedgerStore, tmp_path: Path, paa_home: Path, blob_store: FakeBlobStore
    ) -> None:
        """The DENIED close prunes: the capture (and its full tree copy)
        ran before the permission decision, but the DENIED row carries no
        effect — the mirror is unreferenced garbage from the moment the
        denial lands. A PLAN-mode refusal used to leak one tree copy per
        refused call."""
        ws = _ws_root(tmp_path)
        (ws / "note.txt").write_bytes(b"hi\n")
        harness = DriftHarness(
            ledger,
            ws,
            blob_store=blob_store,
            steps=[_make("made.txt", b"never\n")],
            permissions=ToolPermissionPolicy(mode=PermissionMode.PLAN),
        )
        harness.model.turns = [
            ModelTurn(tool_calls=[ToolCall("bash", {"command": "echo x > made.txt"}, "call-d")]),
            ModelTurn(text="understood"),
        ]
        result = await harness.loop.run("try to write")
        assert result.denied_calls == 1
        assert not (ws / "made.txt").exists()
        rows = await ledger.read_correlation(harness.cid)
        assert [r.event_type for r in rows] == [
            EventType.TOOL_CALL_PROPOSED,
            EventType.TOOL_CALL_DENIED,
        ]
        backups = paa_home / "workspace-backups"
        assert not backups.exists() or list(backups.iterdir()) == []

    async def test_a_drifting_shell_keeps_exactly_one_mirror_dir(
        self, ledger: LedgerStore, tmp_path: Path, paa_home: Path, blob_store: FakeBlobStore
    ) -> None:
        """The compensable half of the fence: a COMPLETED-carried candidate
        keeps its mirror — it is the restore's material, referenced by the
        effect the row carries. Exactly one dir, exactly the effect's id."""
        ws = _ws_root(tmp_path)
        (ws / "note.txt").write_bytes(b"hi\n")
        harness = DriftHarness(
            ledger, ws, blob_store=blob_store, steps=[_make("made.txt", b"created\n")]
        )
        harness.model.turns = [
            ModelTurn(tool_calls=[ToolCall("bash", {"command": "echo x > made.txt"}, "call-1")]),
            ModelTurn(text="done"),
        ]
        await harness.loop.run("shell write")
        rows = await ledger.read_correlation(harness.cid)
        effect = next(
            r for r in rows if r.event_type is EventType.TOOL_CALL_COMPLETED
        ).payload["effect"]
        backups = paa_home / "workspace-backups"
        assert list(backups.iterdir()) == [backups / effect["id"]]
        assert (backups / effect["id"] / "note.txt").read_bytes() == b"hi\n"


class TestSnapshotBackupAndRestore:
    async def test_snapshot_backup_restores_post_shell_tree_to_pre_call_manifest(
        self, ledger: LedgerStore, tmp_path: Path, paa_home: Path, blob_store: FakeBlobStore
    ) -> None:
        ws = _ws_root(tmp_path)
        (ws / "src").mkdir()
        (ws / "src" / "a.txt").write_bytes(b"alpha\n")
        (ws / "keep.txt").write_bytes(b"kept\n")

        def shell_goes_wild(workspace_root: Path) -> None:
            (workspace_root / "src" / "a.txt").write_bytes(b"mutated\n")
            (workspace_root / "extra.txt").write_bytes(b"extraneous\n")

        harness = DriftHarness(ledger, ws, blob_store=blob_store, steps=[shell_goes_wild])
        harness.model.turns = [
            ModelTurn(tool_calls=[ToolCall("bash", {"command": "touch extra.txt"}, "call-rest")]),
            ModelTurn(text="done"),
        ]
        await harness.loop.run("mutate, then prove the undo")

        rows = await ledger.read_correlation(harness.cid)
        completed = next(r for r in rows if r.event_type is EventType.TOOL_CALL_COMPLETED)
        effect = completed.payload["effect"]
        assert effect["kind"] == "workspace_drift"

        # The backup tree lives at the deterministic per-effect location and
        # mirrors the PRE-call tree (the mutation is not in it).
        backup_dir = workspace_backup_dir(paa_home, effect["id"])
        assert backup_dir == paa_home / "workspace-backups" / effect["id"]
        assert (backup_dir / "src" / "a.txt").read_bytes() == b"alpha\n"
        assert (backup_dir / "keep.txt").read_bytes() == b"kept\n"
        assert not (backup_dir / "extra.txt").exists()
        assert (backup_dir / MANIFEST_HASH_MARKER).read_text() == effect["compensation"][
            "manifest_hash"
        ]

        # The journaled compensation is executable as-is: rebuilt from the
        # COMPLETED payload alone, it restores the post-shell tree to the
        # pre-call manifest (a true restore — extraneous files removed).
        spec = CompensationSpec.from_payload(effect["compensation"])
        assert spec is not None
        assert spec.action is CompensationAction.RESTORE_SNAPSHOT
        outcome = apply_snapshot_compensation(
            ws, spec, blob_store, backup_dir=workspace_backup_dir(paa_home, effect["id"])
        )
        assert outcome.outcome == "restored_snapshot"
        assert (ws / "src" / "a.txt").read_bytes() == b"alpha\n"
        assert (ws / "keep.txt").read_bytes() == b"kept\n"
        assert not (ws / "extra.txt").exists()  # remove_extraneous
        post = WorkspaceSnapshot.capture(ws)
        assert post.manifest_hash == spec.manifest_hash


class TestCrashWindow:
    """Kill after PROPOSED-with-drift, before COMPLETED (build spec §1.6)."""

    async def _capture_ctx(
        self, harness: DriftHarness, arguments: dict[str, Any], call_id: str
    ) -> ToolCtx:
        """Build the journal ctx exactly as the loop's own seam does, so the
        drill replays the producer's code path rather than re-deriving it."""
        tool = harness.tools["bash"]
        call = ToolCall("bash", dict(arguments), call_id)
        ctx = harness.loop._build_journal_ctx(tool, call, arguments)
        ctx, refusal = harness.loop._capture_for_journal(tool, arguments, ctx)
        assert refusal is None
        return ctx

    async def test_crash_after_proposed_with_drift_sweep_carries_effect_exactly_once(
        self,
        ledger: LedgerStore,
        tmp_path: Path,
        paa_home: Path,
        blob_store: FakeBlobStore,
        db: Any,
    ) -> None:
        ws = _ws_root(tmp_path)
        (ws / "note.txt").write_bytes(b"hi\n")
        arguments = {"command": "echo x > made.txt"}
        harness = DriftHarness(
            ledger,
            ws,
            blob_store=blob_store,
            steps=[_make("made.txt", b"created\n")],
        )
        ctx = await self._capture_ctx(harness, arguments, "call-crash")
        assert ctx.effect is not None
        assert ctx.effect.kind is EffectKind.WORKSPACE_DRIFT
        await harness.journal.before(ctx)  # PROPOSED carries the candidate
        # The shell ran — the mutation landed...
        tool = harness.tools["bash"]
        await tool.run(arguments)
        assert (ws / "made.txt").read_bytes() == b"created\n"
        # ...and the COMPLETED row never did (the crash window).

        report = await RecoveryEngine(ledger, db).boot_sweep()
        assert report.interrupted_count == 1
        rows = await ledger.read_correlation(harness.cid)
        failed = [r for r in rows if r.event_type is EventType.TOOL_CALL_FAILED]
        assert len(failed) == 1
        carried = failed[0].payload.get("effect")
        assert carried is not None
        assert carried["kind"] == "workspace_drift"
        assert carried["compensation"]["action"] == "restore_snapshot"
        assert carried["id"] == ctx.effect.effect_id
        ok, problems = await ledger.verify_chain(harness.cid)
        assert ok, problems

        # The sweep settles it exactly once: a second sweep finds nothing
        # interrupted and adds no rows.
        second = await RecoveryEngine(ledger, db).boot_sweep()
        assert second.interrupted_count == 0
        rows_after = await ledger.read_correlation(harness.cid)
        assert len(rows_after) == len(rows)
        carried_after = [
            r
            for r in rows_after
            if r.event_type is EventType.TOOL_CALL_FAILED and "effect" in r.payload
        ]
        assert len(carried_after) == 1


class TestCaptureRefusal:
    async def test_backup_target_is_a_file_refuses_the_call_before_proposed(
        self, ledger: LedgerStore, tmp_path: Path, paa_home: Path, blob_store: FakeBlobStore
    ) -> None:
        ws = _ws_root(tmp_path)
        (ws / "note.txt").write_bytes(b"hi\n")
        # A ``workspace-backups`` FILE where the backup directory must be:
        # the mirror cannot be written, so the capture fails.
        (paa_home / "workspace-backups").write_bytes(b"not a directory\n")
        harness = DriftHarness(
            ledger,
            ws,
            blob_store=blob_store,
            steps=[_make("made.txt", b"never\n")],
        )
        harness.model.turns = [
            ModelTurn(
                tool_calls=[ToolCall("bash", {"command": "echo x > made.txt"}, "call-ref")],
            ),
            ModelTurn(text="understood"),
        ]
        result = await harness.loop.run("shell write")
        assert result.denied_calls == 1
        assert result.failed_calls == 0
        rows = await ledger.read_correlation(harness.cid)
        # DENIED alone (the hook-block discipline): the call is never
        # proposed, never executed — a shell whose undo cannot be made
        # durable is refused, not executed unrestorable.
        assert [r.event_type for r in rows] == [EventType.TOOL_CALL_DENIED]
        assert rows[0].payload["reason"].startswith("capture_failed")
        assert "the pre-call snapshot backup could not be written" in rows[0].payload["reason"]
        assert "effect" not in rows[0].payload
        # The workspace is untouched: the mutation never ran.
        assert not (ws / "made.txt").exists()
        assert (ws / "note.txt").read_bytes() == b"hi\n"
