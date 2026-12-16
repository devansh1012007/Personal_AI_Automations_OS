"""The coder file-tool effect producer (W1-IMPL-01, T-101, build spec §1).

What is pinned here
-------------------
* The producer ordering invariant, made structural: capture → PROPOSED(effect)
  → mutate → COMPLETED(same effect), driven through a real AgentLoop, a real
  LedgerToolJournal over a real store, and the real write tools on a real
  workspace. The effect is durable in the PROPOSED row *before* the applier
  touches the disk (probe: blob puts precede PatchApplier.apply).
* The end-to-end acceptance: write → edit → delete through the journal, then
  ``EffectRegistry.effects_for_scope`` returns the three effects newest-first
  (state_version order) and every compensation executes idempotently.
* ``apply_patch`` with a single-file DELETE hunk produces a ``file_delete``
  effect whose RECREATE compensation restores bytes AND mode.
* Refusals: a denied call never carries an effect on its DENIED row; a capture
  failure refuses the call instead of mutating without a prior.
* Crash windows: window 1 (capture landed, mutation never did) settles as a
  verified no-op; window 2 (mutation landed, COMPLETED lost) has its effect
  carried onto the sweep's FAILED close and compensates exactly once.
* The shell pre-call manifest capture (P-103) with the T-103 drift
  candidate: a ``bash`` PROPOSED row carries
  ``workspace_manifest_ref``/``workspace_manifest_hash`` durable before
  the shell runs, together with the ``workspace_drift`` candidate minted at
  capture time; the post-run settle confirms it on COMPLETED for a mutating
  call and clears it for a read-only one (W2-IMPL-01's T-103 half, landed).
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any

import pytest

from paa.coder.fs_write_tools import FsWriteSession, PatchApplier, build_fs_write_tools
from paa.coder.journal import LedgerToolJournal
from paa.coder.loop import AgentLoop, ModelTurn, ToolCall, ToolCtx
from paa.coder.permissions import PermissionMode, ToolPermissionPolicy
from paa.coder.session import Session
from paa.coder.shell_tools import build_bash_tool
from paa.coder.workspace import Workspace
from paa.core.types import EventType, new_correlation_id
from paa.effects.files import apply_compensation
from paa.effects.registry import EffectRegistry
from paa.effects.spec import EffectKind
from paa.ledger.events import BlobStoreLike
from paa.ledger.recovery import RecoveryEngine
from paa.ledger.store import LedgerStore
from paa.sandbox.base import IsolationLevel
from paa.sandbox.dryrun_backend import DryRunSandbox
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.validation.patch import PatchPlan
from paa.validation.workspace import DEFAULT_EXCLUDES, WorkspaceSnapshot
from tests.effects.conftest import FakeBlobStore, all_compensates_refs


def _sha_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _tree_hash(tmp_path: Path) -> str:
    """The manifest hash of the workspace files only.

    The ``db`` fixture's SQLite sidecars (``test.db-wal``/``-shm``) live in
    the same tmp_path and grow with every ledger write; they are test
    infrastructure, not workspace state, so the "tree is byte-for-byte the
    pre-run tree" assertions must not measure them.
    """
    return WorkspaceSnapshot.capture(
        tmp_path, excludes=frozenset(DEFAULT_EXCLUDES | {"test.db", "test.db-wal", "test.db-shm"})
    ).manifest_hash


class TraceBlobStore:
    """Blob store that records puts into a shared ordering trace.

    The trace is the ordering probe's clock: the prior bytes' put must land
    in it before the applier's apply marker.
    """

    def __init__(self, trace: list[tuple[str, str]]) -> None:
        self._inner = FakeBlobStore()
        self._trace = trace

    def put(self, data: bytes, *, compress: bool = True) -> Any:
        ref = self._inner.put(data, compress=compress)
        self._trace.append(("put", str(ref.sha256)))
        return ref

    def get(self, digest: str) -> bytes:
        return self._inner.get(digest)

    def corrupt(self, digest: str, data: bytes) -> None:
        self._inner.corrupt(digest, data)

    def __contains__(self, digest: object) -> bool:
        return digest in self._inner


class SpyApplier(PatchApplier):
    """PatchApplier that marks the shared trace when the disk is touched."""

    def __init__(self, trace: list[tuple[str, str]]) -> None:
        super().__init__()
        self._trace = trace

    def apply(self, plan: PatchPlan) -> Any:  # type: ignore[override]
        self._trace.append(("apply", plan.patch_sha256))
        return super().apply(plan)


def _delete_patch(path: str, content: str) -> str:
    """A single-file DELETE patch whose body matches ``content`` exactly."""
    lines = content.replace("\r\n", "\n").split("\n")
    if content.endswith("\n"):
        lines.pop()
    body = "".join(f"-{line}\n" for line in lines)
    return f"--- a/{path}\n+++ /dev/null\n@@ -1,{len(lines)} +0,0 @@\n{body}"


class _ScriptedModel:
    def __init__(self) -> None:
        self.turns: list[ModelTurn] = []

    async def propose(
        self, window: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ModelTurn:
        if not self.turns:
            raise AssertionError("scripted model exhausted — the loop proposed an extra step")
        return self.turns.pop(0)


class ProducerHarness:
    """A journalled coder loop over the real tools, store and workspace."""

    def __init__(
        self,
        ledger: LedgerStore,
        workspace: Path,
        *,
        blob_store: BlobStoreLike,
        trace: list[tuple[str, str]],
        permissions: ToolPermissionPolicy | None = None,
    ) -> None:
        self.cid = new_correlation_id()
        self.workspace = workspace
        self.blob_store = blob_store
        self.trace = trace
        ws = Workspace(root=workspace)
        session = FsWriteSession(ws, applier=SpyApplier(trace))
        tools = build_fs_write_tools(ws, session=session)
        tools["bash"] = build_bash_tool(ws, sandbox=DryRunSandbox(stdout="ok"))
        self.tools = tools
        self.journal = LedgerToolJournal(ledger, self.cid, blob_store=blob_store)
        self.loop = AgentLoop(
            _ScriptedModel(),
            tools,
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


def _shell_harness(ledger: LedgerStore, root: Path) -> ProducerHarness:
    """A ProducerHarness whose workspace root is NOT the ledger db's own
    directory.

    The shared ``harness`` fixture roots the workspace at ``tmp_path``
    itself, where the SQLite WAL sidecars grow with every journalled row —
    the T-103 drift settle reads that growth as drift even for a command
    that changes nothing. Rooting the shell surface at a subdirectory
    makes the settle's answer about the shell call alone.
    """
    trace: list[tuple[str, str]] = []
    return ProducerHarness(ledger, root, blob_store=TraceBlobStore(trace), trace=trace)


@pytest.fixture
def harness(ledger: LedgerStore, tmp_path: Path) -> ProducerHarness:
    trace: list[tuple[str, str]] = []
    return ProducerHarness(
        ledger, tmp_path, blob_store=TraceBlobStore(trace), trace=trace
    )


_WRITE_TURN = ModelTurn(
    tool_calls=[ToolCall("write_file", {"path": "a.txt", "content": "alpha\n"}, "call-w")]
)
_EDIT_TURN = ModelTurn(
    tool_calls=[
        ToolCall(
            "edit_file", {"path": "a.txt", "old_str": "alpha", "new_str": "alpha2"}, "call-e"
        )
    ]
)
_DELETE_TURN = ModelTurn(
    tool_calls=[
        ToolCall("apply_patch", {"patch": _delete_patch("b.txt", "beta bytes\n")}, "call-d")
    ]
)


class TestProducerOrderingAndEffects:
    async def test_write_edit_delete_produce_three_effects_newest_first(
        self, ledger: LedgerStore, harness: ProducerHarness, tmp_path: Path
    ) -> None:
        b = tmp_path / "b.txt"
        b.write_bytes(b"beta bytes\n")
        os.chmod(b, 0o640)
        harness.model.turns = [_WRITE_TURN, _EDIT_TURN, _DELETE_TURN, ModelTurn(text="done")]

        result = await harness.loop.run("mutate the tree")
        assert result.final_text == "done"
        assert result.denied_calls == 0
        assert result.failed_calls == 0

        registry = EffectRegistry(ledger)
        scope_effects = await registry.effects_for_scope(harness.cid)
        # Newest-first, state_version order: the delete (last call) walks first.
        assert [se.spec.kind for se in scope_effects] == [
            EffectKind.FILE_DELETE,
            EffectKind.FILE_EDIT,
            EffectKind.FILE_WRITE,
        ]
        for se in scope_effects:
            assert se.spec.owner.event_type == "TOOL_CALL_COMPLETED"
            assert se.spec.owner.lineage == str(harness.cid)
            assert se.spec.owner.discriminator.startswith("sess-1:")
            assert se.spec.owner.discriminator.endswith(":COMPLETED")
        # The delete's compensation carries bytes AND mode.
        delete_spec = scope_effects[0].spec.compensation
        assert delete_spec is not None
        assert delete_spec.action.value == "recreate"
        assert delete_spec.path == "b.txt"
        assert delete_spec.prior_mode == 0o640
        assert delete_spec.prior_sha256 == hashlib.sha256(b"beta bytes\n").hexdigest()
        # Newest-first is state_version order (the order the ledger wrote).
        svs = [se.state_version for se in scope_effects]
        assert svs == sorted(svs, reverse=True)
        assert all(sv is not None for sv in svs)

    async def test_compensations_execute_idempotently(
        self, ledger: LedgerStore, harness: ProducerHarness, tmp_path: Path
    ) -> None:
        b = tmp_path / "b.txt"
        b.write_bytes(b"beta bytes\n")
        os.chmod(b, 0o640)
        pre_run_hash = _tree_hash(tmp_path)
        harness.model.turns = [_WRITE_TURN, _EDIT_TURN, _DELETE_TURN, ModelTurn(text="done")]
        await harness.loop.run("mutate")
        assert (tmp_path / "a.txt").read_text() == "alpha2\n"
        assert not b.exists()

        registry = EffectRegistry(ledger)
        scope_effects = await registry.effects_for_scope(harness.cid)
        outcomes = []
        for se in scope_effects:  # newest-first is also the safe undo order
            spec = se.spec.compensation
            assert spec is not None
            outcomes.append(apply_compensation(tmp_path, spec, harness.blob_store).outcome)
        # delete → recreate; edit → restore (pre-edit bytes); write → remove (creation)
        assert outcomes == ["recreated", "restored", "removed"]
        assert (tmp_path / "b.txt").read_bytes() == b"beta bytes\n"
        assert stat.S_IMODE((tmp_path / "b.txt").stat().st_mode) == 0o640
        # The write's REMOVE compensation removes the creation itself: after
        # the full LIFO undo a.txt is gone again — the pre-run tree (the
        # pre_run_hash equality below proves that byte-for-byte).
        assert not (tmp_path / "a.txt").exists()
        # Re-running the compensations in the same LIFO order: the delete's
        # recreate is now a no-op (bytes AND mode match); the edit's restore
        # re-creates a.txt (the outer remove deleted it after restoring it —
        # dependent compensations re-execute against the CURRENT tree, which
        # is why exactly-once settlement lives in the ledger's compensates
        # oracle, not in the outcome words); the write's remove then removes
        # it again. The tree still ends byte-for-byte pre-run.
        again = [
            apply_compensation(tmp_path, se.spec.compensation, harness.blob_store).outcome
            for se in scope_effects
            if se.spec.compensation is not None
        ]
        assert again == ["already_prior", "restored", "removed"]
        # The workspace is byte-for-byte the pre-run tree.
        assert _tree_hash(tmp_path) == pre_run_hash

    async def test_proposed_and_completed_carry_the_same_effect(
        self, ledger: LedgerStore, harness: ProducerHarness
    ) -> None:
        harness.model.turns = [_WRITE_TURN, ModelTurn(text="done")]
        await harness.loop.run("write")
        rows = await ledger.read_correlation(harness.cid)
        proposed = next(r for r in rows if r.event_type is EventType.TOOL_CALL_PROPOSED)
        completed = next(
            r for r in rows if r.event_type is EventType.TOOL_CALL_COMPLETED
        )
        assert proposed.payload["v"] == 2
        assert completed.payload["v"] == 2
        assert proposed.payload["effect"] == completed.payload["effect"]
        effect_payload = proposed.payload["effect"]
        assert effect_payload["v"] == 2
        assert effect_payload["kind"] == "file_write"
        assert effect_payload["compensation"]["action"] == "remove"  # a creation
        assert effect_payload["owner"]["event_type"] == "TOOL_CALL_COMPLETED"
        assert effect_payload["owner"]["discriminator"] == "sess-1:call-w:COMPLETED"

    async def test_capture_precedes_apply(
        self, ledger: LedgerStore, harness: ProducerHarness, tmp_path: Path
    ) -> None:
        (tmp_path / "b.txt").write_bytes(b"beta bytes\n")
        harness.model.turns = [_DELETE_TURN, ModelTurn(text="done")]
        await harness.loop.run("delete")
        kinds = [kind for kind, _ in harness.trace]
        assert "apply" in kinds
        # The prior-bytes put (a delete captures bytes+mode) precedes the
        # applier's mark — the PROPOSED row carrying the effect is durable
        # before the mutation by construction.
        assert "put" in kinds[: kinds.index("apply")]

    async def test_denied_call_proposed_has_effect_denied_has_none(
        self, ledger: LedgerStore, tmp_path: Path
    ) -> None:
        trace: list[tuple[str, str]] = []
        h = ProducerHarness(
            ledger,
            tmp_path,
            blob_store=TraceBlobStore(trace),
            trace=trace,
            permissions=ToolPermissionPolicy(mode=PermissionMode.BYPASS, deny=["write_file(*)"]),
        )
        h.model.turns = [
            ModelTurn(
                tool_calls=[
                    ToolCall("write_file", {"path": "a.txt", "content": "x\n"}, "call-deny")
                ]
            ),
            ModelTurn(text="understood"),
        ]
        result = await h.loop.run("try to write")
        assert result.denied_calls == 1
        rows = await ledger.read_correlation(h.cid)
        proposed = next(r for r in rows if r.event_type is EventType.TOOL_CALL_PROPOSED)
        denied = next(r for r in rows if r.event_type is EventType.TOOL_CALL_DENIED)
        assert "effect" in proposed.payload  # captured before the gate
        assert "effect" not in denied.payload  # a denied call never executed
        assert "workspace_manifest_ref" not in denied.payload
        assert not (tmp_path / "a.txt").exists()

    async def test_capture_failure_refuses_not_mutates(
        self, ledger: LedgerStore, harness: ProducerHarness, tmp_path: Path
    ) -> None:
        (tmp_path / "adir").mkdir()
        marker = tmp_path / "adir" / "untouched.txt"
        marker.write_bytes(b"do not touch")
        harness.model.turns = [
            ModelTurn(
                tool_calls=[
                    ToolCall("write_file", {"path": "adir", "content": "nope"}, "call-dir")
                ]
            ),
            ModelTurn(text="ok"),
        ]
        result = await harness.loop.run("write onto a directory")
        assert result.denied_calls == 1
        assert result.failed_calls == 0
        rows = await ledger.read_correlation(harness.cid)
        # The refusal is a DENIED alone (the hook-block discipline): the call
        # is never proposed, never executed, and the directory is untouched.
        assert [r.event_type for r in rows] == [EventType.TOOL_CALL_DENIED]
        assert rows[0].payload["reason"].startswith("capture_failed")
        assert marker.read_bytes() == b"do not touch"

    async def test_multi_file_patch_produces_no_effect(
        self, ledger: LedgerStore, harness: ProducerHarness, tmp_path: Path
    ) -> None:
        # Disclosed boundary (report D-b): a multi-file patch carries no
        # per-file effect on this wave's single-effect payload; the tool
        # itself is unchanged and both files still land.
        (tmp_path / "x.txt").write_bytes(b"one\n")
        (tmp_path / "y.txt").write_bytes(b"two\n")
        patch = (
            "--- a/x.txt\n+++ b/x.txt\n@@ -1 +1 @@\n-one\n+ONE\n"
            "--- a/y.txt\n+++ b/y.txt\n@@ -1 +1 @@\n-two\n+TWO\n"
        )
        harness.model.turns = [
            ModelTurn(tool_calls=[ToolCall("apply_patch", {"patch": patch}, "call-multi")]),
            ModelTurn(text="done"),
        ]
        result = await harness.loop.run("two files")
        assert result.denied_calls == 0
        assert (tmp_path / "x.txt").read_text() == "ONE\n"
        assert (tmp_path / "y.txt").read_text() == "TWO\n"
        rows = await ledger.read_correlation(harness.cid)
        for row in rows:
            assert "effect" not in row.payload


class TestCapWiring:
    """The capture cap's two-branch decision, live at the producer seam
    (R-W2-001 / T-106's standing NEED): under the default posture an
    over-cap prior state no longer DENIES the mutation outright — the
    write proceeds and its effect is recorded ``irreversible`` carrying
    the decision's named reason (the mint log; the frozen v2 payload
    has no reason slot), while the prior bytes are still never read."""

    async def test_an_over_cap_prior_proceeds_recorded_irreversible(
        self, ledger: LedgerStore, harness: ProducerHarness, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """R-W2-001's first half at the producer seam: the interim
        deny-always is gone — over cap, under the default posture, the
        write proceeds and its effect is the honest ``irreversible``
        marker. The cap is configured low (1024 bytes, the same settings
        field the seam reads live) so a 2 KiB prior is over-cap for the
        decision while the write tool's own patch ceiling (256 KiB) —
        which refuses a full overwrite of a >256 KiB prior for reasons
        orthogonal to the capture cap — stays out of the pin's way."""
        import structlog

        from paa.config import reset_settings_cache

        monkeypatch.setenv("PAA_EFFECTS__MAX_CAPTURE_BYTES", "1024")
        reset_settings_cache()
        try:
            big = tmp_path / "big.bin"
            big.write_bytes(b"x" * 2048)  # over the configured 1024-byte cap
            harness.model.turns = [
                ModelTurn(
                    tool_calls=[
                        ToolCall(
                            "write_file",
                            {"path": "big.bin", "content": "small\n"},
                            "call-big",
                        )
                    ]
                ),
                ModelTurn(text="done"),
            ]
            with structlog.testing.capture_logs() as logs:
                result = await harness.loop.run("replace the big file")
            assert result.denied_calls == 0
            assert result.failed_calls == 0
            # The mutation happened: the small content is on disk.
            assert big.read_bytes() == b"small\n"

            rows = await ledger.read_correlation(harness.cid)
            completed = next(r for r in rows if r.event_type is EventType.TOOL_CALL_COMPLETED)
            effect = completed.payload["effect"]
            assert effect["kind"] == "irreversible"
            assert effect["compensation"] is None
            proposed = next(r for r in rows if r.event_type is EventType.TOOL_CALL_PROPOSED)
            assert proposed.payload["effect"] == effect  # the candidate, same shape

            # The prior was never read: no blob put at all (the tool's own
            # success path stores nothing — only the capture puts — and the
            # capture refused before reading), and the mint log carries the
            # decision's named reason verbatim.
            assert [kind for kind, _ in harness.trace if kind == "put"] == []
            irreversible = [e for e in logs if e["event"] == "coder.effect_irreversible"]
            assert irreversible, "the irreversible mint must log its named reason"
            assert "capture cap exceeded (2048 > 1024 bytes)" in irreversible[0]["reason"]

            # The registry surfaces it as the honest marker, not as compensable.
            scope_effects = await EffectRegistry(ledger).effects_for_scope(harness.cid)
            assert [se.spec.kind for se in scope_effects] == [EffectKind.IRREVERSIBLE]
        finally:
            reset_settings_cache()

    async def test_the_posture_parameter_refuses_a_required_rollback_run(
        self, ledger: LedgerStore, tmp_path: Path
    ) -> None:
        """``plan_file_effect``'s posture seam is live: a rollback-required
        posture over the cap REFUSES the mutation (the two-branch
        decision's other half — the future ProfileSpec.require_rollback
        field is the caller this parameter waits for)."""
        from paa.coder.fs_write_tools import plan_file_effect
        from paa.core.errors import SandboxError
        from paa.effects.files import CaptureCapExceeded

        big = tmp_path / "big.bin"
        big.write_bytes(b"x" * (1_048_576 + 5))
        with pytest.raises(CaptureCapExceeded, match="mutation refused"):
            plan_file_effect(
                Workspace(root=tmp_path),
                "write_file",
                {"path": "big.bin", "content": "small\n"},
                FakeBlobStore(),
                lineage=str(new_correlation_id()),
                session_id="sess-1",
                call_id="call-posture",
                seq=1,
                require_rollback=True,
            )
        # Sanity on the exception's own vocabulary: a SandboxError subclass
        # the loop's capture-failure arm already refuses with.
        assert issubclass(CaptureCapExceeded, SandboxError)


class TestShellPreManifest:
    async def test_bash_proposed_carries_pre_manifest_fields(
        self, ledger: LedgerStore, paa_home: Path, tmp_path: Path
    ) -> None:
        ws = tmp_path / "shell-ws"
        ws.mkdir()
        (ws / "note.txt").write_bytes(b"hi\n")
        harness = _shell_harness(ledger, ws)
        harness.model.turns = [
            ModelTurn(tool_calls=[ToolCall("bash", {"command": "echo hi"}, "call-b1")]),
            ModelTurn(text="done"),
        ]
        await harness.loop.run("shell it")
        rows = await ledger.read_correlation(harness.cid)
        proposed = next(r for r in rows if r.event_type is EventType.TOOL_CALL_PROPOSED)
        completed = next(
            r for r in rows if r.event_type is EventType.TOOL_CALL_COMPLETED
        )
        ref = proposed.payload.get("workspace_manifest_ref")
        pre_hash = proposed.payload.get("workspace_manifest_hash")
        assert isinstance(ref, str) and len(ref) == 64
        assert isinstance(pre_hash, str) and len(pre_hash) == 64
        # The referenced blob holds the canonical manifest and matches the tree.
        manifest = json.loads(harness.blob_store.get(ref).decode("utf-8"))
        assert set(manifest) == {"entries", "manifest_hash"}
        assert manifest["manifest_hash"] == pre_hash
        assert manifest["entries"]["note.txt"] == hashlib.sha256(b"hi\n").hexdigest()
        assert pre_hash == WorkspaceSnapshot.hash_manifest(manifest["entries"])
        # T-103 (W2-IMPL-01's half, landed): the PROPOSED row is the
        # crash-window record and carries the workspace_drift candidate
        # minted at capture time; the post-run settle then clears a
        # no-drift call's COMPLETED row, which stays effect-free.
        assert "effect" not in completed.payload
        candidate = proposed.payload["effect"]
        assert candidate["kind"] == "workspace_drift"
        assert candidate["compensation"]["action"] == "restore_snapshot"
        # COMPLETED does not repeat the manifest fields (PROPOSED is the
        # crash-window record; the drift effect's compensation carries the
        # pair).
        assert "workspace_manifest_ref" not in completed.payload

    async def test_bash_row_still_keyed_when_manifest_rides(
        self, ledger: LedgerStore, harness: ProducerHarness, paa_home: Path
    ) -> None:
        harness.model.turns = [
            ModelTurn(tool_calls=[ToolCall("bash", {"command": "echo hi"}, "call-b2")]),
            ModelTurn(text="done"),
        ]
        await harness.loop.run("shell it")
        rows = await ledger.read_correlation(harness.cid)
        proposed = next(r for r in rows if r.event_type is EventType.TOOL_CALL_PROPOSED)
        # The identity fields the recovery sweep reads stay top-level (the
        # row stays inline: the manifest rides by 64-hex reference only).
        assert proposed.payload["session_id"] == "sess-1"
        assert proposed.payload["call_id"] == "call-b2"
        assert proposed.discriminator == "sess-1:call-b2:PROPOSED"

    async def test_bash_write_via_shell_mints_drift_effect(
        self, ledger: LedgerStore, paa_home: Path, tmp_path: Path
    ) -> None:
        # T-103 (W2-IMPL-01's half, landed) flipped this pin's polarity: a
        # mutating shell call's post-run settle confirms the capture-time
        # candidate, so the COMPLETED row carries the workspace_drift effect.
        # The bash tool runs on a real subprocess backend so the drift being
        # confirmed is the shell's own mutation (made.txt), not the harness's
        # bookkeeping (the sibling's tests/coder/test_shell_drift.py pins the
        # full shape end-to-end; this is the TestShellPreManifest surface).
        ws = tmp_path / "shell-ws"
        ws.mkdir()
        harness = _shell_harness(ledger, ws)
        harness.tools["bash"] = build_bash_tool(
            Workspace(root=ws), sandbox=SubprocessSandbox()
        )
        harness.model.turns = [
            ModelTurn(
                tool_calls=[ToolCall("bash", {"command": "echo x > made.txt"}, "call-b3")]
            ),
            ModelTurn(text="done"),
        ]
        await harness.loop.run("shell write")
        # The mutation is real — the confirmed drift is the shell's work.
        assert (ws / "made.txt").read_bytes() == b"x\n"
        rows = await ledger.read_correlation(harness.cid)
        proposed = next(r for r in rows if r.event_type is EventType.TOOL_CALL_PROPOSED)
        completed = next(
            r for r in rows if r.event_type is EventType.TOOL_CALL_COMPLETED
        )
        effect = completed.payload["effect"]
        assert effect["kind"] == "workspace_drift"
        assert effect["compensation"]["action"] == "restore_snapshot"
        # The confirmed effect IS the capture-time candidate (byte-equal
        # payload: same id, same pre-call manifest pair).
        assert effect == proposed.payload["effect"]


class TestCrashWindows:
    """The two crash windows against the boot sweep (build spec §1.6)."""

    async def _capture_ctx(
        self,
        harness: ProducerHarness,
        tool: str,
        arguments: dict[str, Any],
        call_id: str,
    ) -> ToolCtx:
        """Build the journal ctx exactly as the loop's seam does, so the
        drill replays the producer's own code path."""
        from paa.coder.fs_write_tools import plan_file_effect
        from paa.coder.journal import (
            args_preview_redacted,
            args_sha256_of,
            compute_persisted_intent,
        )

        ws = Workspace(root=harness.workspace)
        pre, post, patch = compute_persisted_intent(ws, tool, arguments)
        lineage = harness.journal.correlation_id
        effect = plan_file_effect(
            ws,
            tool,
            arguments,
            harness.blob_store,
            lineage=str(lineage),
            session_id="sess-1",
            call_id=call_id,
            seq=1,
        )
        return ToolCtx(
            session_id="sess-1",
            call_id=call_id,
            tool=tool,
            args_sha256=args_sha256_of(arguments),
            args_preview_redacted=args_preview_redacted(tool, arguments),
            isolation_level=IsolationLevel.NONE,
            pre_sha256=pre,
            post_sha256=post,
            patch_sha256=patch,
            effect=effect,
        )

    async def test_window_2_sweep_carries_effect_and_rollback_compensates_once(
        self, ledger: LedgerStore, harness: ProducerHarness, tmp_path: Path, db: Any
    ) -> None:
        b = tmp_path / "b.txt"
        b.write_bytes(b"beta bytes\n")
        os.chmod(b, 0o640)
        ctx = await self._capture_ctx(
            harness, "apply_patch", {"patch": _delete_patch("b.txt", "beta bytes\n")}, "call-crash"
        )
        assert ctx.effect is not None and ctx.effect.kind is EffectKind.FILE_DELETE
        await harness.journal.before(ctx)
        (tmp_path / "b.txt").unlink()  # the mutation landed; COMPLETED never did

        report = await RecoveryEngine(ledger, db).boot_sweep()
        assert report.interrupted_count == 1
        rows = await ledger.read_correlation(harness.cid)
        failed = [r for r in rows if r.event_type is EventType.TOOL_CALL_FAILED]
        assert len(failed) == 1
        assert failed[0].payload["v"] == 2
        carried = failed[0].payload.get("effect")
        assert carried is not None
        assert carried["kind"] == "file_delete"
        assert carried["compensation"]["prior_mode"] == 0o640
        assert carried["id"] == ctx.effect.effect_id
        ok, problems = await ledger.verify_chain(harness.cid)
        assert ok, problems

        # The rollback machinery compensates exactly once, across re-runs.
        from paa.effects.rollback import rollback_scope

        first = await rollback_scope(
            ledger, harness.cid, workspace_root=tmp_path, blob_store=harness.blob_store
        )
        assert first.exit_code == 0
        assert [e.status for e in first.entries] == ["compensated"]
        assert (tmp_path / "b.txt").read_bytes() == b"beta bytes\n"
        assert stat.S_IMODE((tmp_path / "b.txt").stat().st_mode) == 0o640
        second = await rollback_scope(
            ledger, harness.cid, workspace_root=tmp_path, blob_store=harness.blob_store
        )
        assert second.exit_code == 1  # nothing left to compensate
        assert [e.status for e in second.entries] == ["already_compensated"]
        refs = await all_compensates_refs(ledger)
        assert refs.count(ctx.effect.effect_id) == 1

    async def test_window_1_no_phantom_mutation_settles_as_noop(
        self, ledger: LedgerStore, harness: ProducerHarness, tmp_path: Path, db: Any
    ) -> None:
        """Kill between capture and mutation: the PROPOSED effect is carried
        onto the FAILED close (truthful), the registry surfaces it, and the
        compensation executes as a verified no-op — never a phantom write."""
        pre_run_hash = _tree_hash(tmp_path)
        ctx = await self._capture_ctx(
            harness, "write_file", {"path": "never.txt", "content": "x\n"}, "call-w1"
        )
        assert ctx.effect is not None
        await harness.journal.before(ctx)
        # No mutation, no outcome: the crash landed before tool.run.

        report = await RecoveryEngine(ledger, db).boot_sweep()
        assert report.interrupted_count == 1
        # The registry reads the sweep-carried FAILED effect (never the
        # PROPOSED-only row): one effect, whose compensation is a no-op.
        registry = EffectRegistry(ledger)
        scope_effects = await registry.effects_for_scope(harness.cid)
        assert [se.spec.kind for se in scope_effects] == [EffectKind.FILE_WRITE]
        assert not (tmp_path / "never.txt").exists()

        from paa.effects.rollback import rollback_scope

        report_rb = await rollback_scope(
            ledger, harness.cid, workspace_root=tmp_path, blob_store=harness.blob_store
        )
        assert report_rb.exit_code == 0
        assert [e.status for e in report_rb.entries] == ["compensated"]
        assert "absent" in report_rb.entries[0].detail
        assert not (tmp_path / "never.txt").exists()
        assert _tree_hash(tmp_path) == pre_run_hash
        # Exactly once across re-runs.
        refs = await all_compensates_refs(ledger)
        assert refs.count(ctx.effect.effect_id) == 1
