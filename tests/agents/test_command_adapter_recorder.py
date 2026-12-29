"""The command adapter's recorder seam — T3 contained command evidence (C5).

Unit half: a duck-typed ``RecorderCore`` seam pins the exact ``record()``
contract the adapter rides (the binding's own argv, the declared workspace,
the invocation's wall clock, the same memory ceiling the one-shot path uses,
**exactly** ``ctx.env_release`` as the child env handed the recorder, no
attest, no operator window) and the tier rules: T3 only when the seam ran
AND the observe bundle actually landed AND the binding row's own cap allows
— everything else stays T1.

Integration half — the ``fake-recorded`` row's proof (ADR-0060 §5: "the
gate for upgrading a tier is an integration test, not a docstring"): a real
:class:`~paa.sandbox.subprocess_backend.SubprocessSandbox`, a real
:class:`~paa.recorder.core.RecorderCore` over a real home, and a real child
process (the fake-alpha fixture script) executing inside a live
SandboxSession. The flight record and observe bundle land on disk, and the
result attests T3 citing them by pointer and digest. Reverting the seam (or
the row's cap) fails these tests — that is the reversal property.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from paa.agents.command_adapter import CommandSubagentAdapter
from paa.agents.dispatch import DispatchMandate, EnforcementObligations
from paa.agents.invocation import AdapterKind, InvocationContext, InvocationOutcome
from paa.agents.manifest import SubagentManifest, SubagentRegistry
from paa.core.errors import PaaError
from paa.recorder.core import RecorderCore
from paa.sandbox.base import IsolationLevel, Sandbox, SandboxResult, SandboxSpec
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.thread.harness import FAKE_ALPHA, BindingContext, get_binding

_WS = "workspace"


class SteppedClock:
    """A clock each call advances by one step — deterministic time, no sleeps."""

    def __init__(self, start: float = 0.0, step: float = 1.0) -> None:
        self.now = start
        self.step = step

    def __call__(self) -> float:
        value = self.now
        self.now += self.step
        return value


class _FakeSandbox(Sandbox):
    """Records the spec, scripts the result — the one-shot T1 path's fake."""

    def __init__(self, *, stdout: str = "") -> None:
        self._stdout = stdout
        self.specs: list[SandboxSpec] = []

    @property
    def name(self) -> str:
        return "fake"

    @property
    def isolation_level(self) -> IsolationLevel:
        return IsolationLevel.NONE

    async def run(self, spec: SandboxSpec) -> SandboxResult:
        self.specs.append(spec)
        return SandboxResult(
            exit_code=0,
            stdout=self._stdout,
            stderr="",
            duration_ms=1.0,
            timed_out=False,
            killed_reason=None,
        )

    async def open(self, spec: SandboxSpec) -> Any:
        raise AssertionError("the fake sandbox opens no duplex session itself")

    async def healthcheck(self) -> bool:
        return True


class _FakeRecorder:
    """Duck-typed ``RecorderCore``: captures the ``record()`` call and
    returns scripted artifacts. ``bundle`` writes a real observe-bundle file
    (the tier's evidence names real bytes on disk); ``bundle=False`` answers
    a path that never landed."""

    def __init__(self, tmp: Path, *, bundle: bool = True) -> None:
        self._tmp = tmp
        self._bundle = bundle
        self.calls: list[dict[str, Any]] = []

    def run_dir_for(self, run_id: str) -> Path:
        # The seam allocates the run dir before launch (#415) and asks the
        # recorder where — the same contract RecorderCore honours.
        return self._tmp / "record" / run_id

    async def record(
        self,
        command: Any,
        *,
        workspace: Path,
        timeout_s: float,
        memory_mb: int,
        child_env: dict[str, str],
        attest: bool,
        quiet: bool,
        run_id: str | None = None,
        goal: str | None = None,
    ) -> Any:
        self.calls.append(
            {
                "command": tuple(command),
                "workspace": workspace,
                "timeout_s": timeout_s,
                "memory_mb": memory_mb,
                "child_env": dict(child_env),
                "attest": attest,
                "quiet": quiet,
                "run_id": run_id,
                "goal": goal,
            }
        )
        run_dir = self.run_dir_for(run_id or "fake-run")
        run_dir.mkdir(parents=True, exist_ok=True)
        observe = run_dir / "observe-bundle.json"
        if self._bundle:
            observe.write_text('{"child": {"backend": "fake"}}', encoding="utf-8")
        return SimpleNamespace(
            run_dir=run_dir,
            observe_bundle_path=observe,
            result=SandboxResult(
                exit_code=0,
                stdout="contained",
                stderr="",
                duration_ms=1.0,
                timed_out=False,
                killed_reason=None,
            ),
        )


def _manifest(evidence_tier: str, binding_id: str) -> SubagentManifest:
    return SubagentManifest(
        id="cmd-child",
        version="2",
        capabilities=frozenset({"refactor"}),
        harness_kind="command",
        mediation_mode="unmediated",
        evidence_tier=evidence_tier,
        resume="vendor-session",
        write_scope=frozenset({_WS}),
        env_allowlist=frozenset({"PAA_TEST_VAR"}),
        known_bypass_paths=frozenset(),
        expertise="labelled",
        binding_id=binding_id,
        wall_clock_limit_s=600,
    )


def _ctx(
    tmp_path: Path,
    *,
    evidence_tier: str = "T3",
    binding_id: str = "fake-recorded",
    timeout_s: int = 600,
) -> InvocationContext:
    from paa.core.types import PolicyProfile

    return InvocationContext(
        invocation_id="inv-1",
        correlation_id="corr-1",
        parent_task_id="parent-1",
        child_task_id="child-1",
        manifest=_manifest(evidence_tier, binding_id),
        mandate=DispatchMandate(
            policy=PolicyProfile.WORKSPACE_WRITE,
            allowed_write_scope=frozenset({_WS}),
            budget_remaining=5,
            resume_policy="park",
        ),
        obligations=EnforcementObligations(
            wall_clock_limit_s=timeout_s,
            wall_clock_enforced_by="paa",
            spend_cap=None,
            spend_enforced_by="provider",
        ),
        adapter_kind=AdapterKind.COMMAND,
        task_prompt="read TASK.md and do the work",
        timeout_s=timeout_s,
        env_release={"PAA_TEST_VAR": "v"},
        task_context=str(tmp_path),
    )


class TestTheSeamContract:
    async def test_the_recorder_gets_the_binding_argv_and_exactly_the_release(
        self, tmp_path
    ) -> None:
        recorder = _FakeRecorder(tmp_path)
        adapter = CommandSubagentAdapter(
            sandbox=_FakeSandbox(), clock=SteppedClock(), recorder=recorder
        )
        ctx = _ctx(tmp_path)
        result = await adapter.invoke(ctx)

        call = recorder.calls[0]
        assert call["command"] == get_binding("fake-recorded").command_for(
            BindingContext(
                workspace=Path(ctx.task_context),
                thread_id="corr-1",
                segment_id="inv-1",
                task_prompt="read TASK.md and do the work",
            )
        )
        # The release is handed to the recorder verbatim — never widened;
        # the recorder adds its own PAA_RECORD_* door around it, the same
        # bootstrap-set arrangement the one-shot sandbox path has.
        assert call["child_env"] == {"PAA_TEST_VAR": "v"}
        assert call["timeout_s"] == 600.0
        assert call["memory_mb"] == 512  # the one-shot path's own ceiling, mirrored
        assert call["attest"] is False  # run_segment's record branch's own choice
        assert call["quiet"] is True  # a delegated child's stdout is evidence, not a window
        assert result.outcome is InvocationOutcome.COMPLETED
        assert result.exit_state == "exit_0"

    async def test_the_one_shot_path_never_reaches_the_recorder(self, tmp_path) -> None:
        recorder = _FakeRecorder(tmp_path)
        sandbox = _FakeSandbox()
        adapter = CommandSubagentAdapter(sandbox=sandbox, clock=SteppedClock())
        await adapter.invoke(_ctx(tmp_path))

        assert recorder.calls == []  # no seam wired, no recorder run
        assert len(sandbox.specs) == 1  # the one-shot sandbox path ran instead


class TestTierHonesty:
    async def test_a_t3_capped_row_through_the_seam_attests_t3(self, tmp_path) -> None:
        recorder = _FakeRecorder(tmp_path)
        adapter = CommandSubagentAdapter(
            sandbox=_FakeSandbox(), clock=SteppedClock(), recorder=recorder
        )
        result = await adapter.invoke(_ctx(tmp_path))

        assert result.evidence_tier_achieved == "T3"
        # The seam allocates a fresh run id per launch (#415) and the recorder
        # records under exactly that id: the cited dir is the one the
        # recorder was asked for, and the digest is that bundle's bytes.
        assert recorder.calls[-1]["run_id"] is not None
        assert result.record_run_dir == str(
            recorder.run_dir_for(recorder.calls[-1]["run_id"])
        )
        assert result.record_bundle_digest == hashlib.sha256(
            (Path(result.record_run_dir) / "observe-bundle.json").read_bytes()
        ).hexdigest()

    async def test_a_t1_capped_row_through_the_same_seam_stays_t1(
        self, tmp_path
    ) -> None:
        # fake-alpha's facts were never proven at T3, so even a fully
        # recorder-mediated run of it attests its T1 floor — the binding
        # row's cap is authoritative, not the seam's presence.
        recorder = _FakeRecorder(tmp_path)
        adapter = CommandSubagentAdapter(
            sandbox=_FakeSandbox(), clock=SteppedClock(), recorder=recorder
        )
        result = await adapter.invoke(_ctx(tmp_path, binding_id="fake-alpha"))

        assert result.evidence_tier_achieved == "T1"
        assert result.record_run_dir is not None  # the run still cites its artifacts
        assert result.record_bundle_digest is not None

    async def test_a_manifest_below_t3_caps_the_attestation(self, tmp_path) -> None:
        recorder = _FakeRecorder(tmp_path)
        adapter = CommandSubagentAdapter(
            sandbox=_FakeSandbox(), clock=SteppedClock(), recorder=recorder
        )
        result = await adapter.invoke(_ctx(tmp_path, evidence_tier="T1"))

        assert result.evidence_tier_achieved == "T1"  # never above the manifest's claim

    async def test_no_artifacts_on_disk_is_t1_even_through_the_seam(
        self, tmp_path
    ) -> None:
        # The seam answered, but the observe bundle never landed: the T3
        # claim keys on real bytes on disk, not on the seam being wired.
        recorder = _FakeRecorder(tmp_path, bundle=False)
        adapter = CommandSubagentAdapter(
            sandbox=_FakeSandbox(), clock=SteppedClock(), recorder=recorder
        )
        result = await adapter.invoke(_ctx(tmp_path))

        assert result.evidence_tier_achieved == "T1"
        assert result.record_bundle_digest is None

    async def test_an_unreadable_observe_bundle_is_honest_absent(
        self, tmp_path, monkeypatch
    ) -> None:
        # The read of a landed bundle races the disk, not the run: a bundle
        # that exists but cannot be read (vanished or unreadable between
        # the is_file() check and read_bytes) must leave the T3 fields
        # honest-absent — invoke()'s total-result contract holds, the tier
        # falls back to T1, and a raw OSError never escapes the adapter
        # (the same guard _workspace_digest gives its own walk).
        recorder = _FakeRecorder(tmp_path)
        adapter = CommandSubagentAdapter(
            sandbox=_FakeSandbox(), clock=SteppedClock(), recorder=recorder
        )
        # the run id is the seam's to choose (#415): vanish whichever
        # observe bundle lands under this recorder's record root
        record_root = tmp_path / "record"
        real_read_bytes = Path.read_bytes

        def _vanishing(self: Path) -> bytes:
            if self.name == "observe-bundle.json" and self.is_relative_to(record_root):
                raise OSError("the observe bundle vanished before its read")
            return real_read_bytes(self)

        monkeypatch.setattr(Path, "read_bytes", _vanishing)
        result = await adapter.invoke(_ctx(tmp_path))

        assert result.outcome is InvocationOutcome.COMPLETED
        assert result.record_bundle_digest is None
        assert result.evidence_tier_achieved == "T1"

    async def test_no_seam_leaves_the_record_fields_absent(self, tmp_path) -> None:
        adapter = CommandSubagentAdapter(
            sandbox=_FakeSandbox(), clock=SteppedClock()
        )
        result = await adapter.invoke(_ctx(tmp_path))

        assert result.evidence_tier_achieved == "T1"
        assert result.record_run_dir is None
        assert result.record_bundle_digest is None


class TestTheRecordedRowsRegistration:
    def test_a_t3_manifest_on_the_recorded_row_registers(self) -> None:
        row = _manifest("T3", "fake-recorded")
        registry = SubagentRegistry(rows=[row])
        assert "cmd-child" in registry.ids()

    def test_a_t3_manifest_on_a_t1_capped_row_still_refuses_tier_overclaim(
        self,
    ) -> None:
        # The new row does not loosen the old rule: TIER_OVERCLAIM stays
        # authoritative for every row whose cap the claim exceeds.
        overclaiming = _manifest("T3", "fake-alpha")
        with pytest.raises(PaaError) as excinfo:
            SubagentRegistry(rows=[overclaiming])
        assert excinfo.value.details["reason"] == "TIER_OVERCLAIM"
        assert excinfo.value.details["evidence_tier_cap"] == "T1"


class TestTheIntegrationProof:
    """The ``fake-recorded`` row's own evidence: a real recorder-mediated
    child, real artifacts, T3 attested — the test that upgrades the row."""

    async def test_a_recorder_mediated_run_attests_t3_with_the_artifacts(
        self, tmp_path
    ) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        home = tmp_path / "home"
        home.mkdir()
        sandbox = SubprocessSandbox()
        recorder = RecorderCore(sandbox, home=home)
        adapter = CommandSubagentAdapter(
            sandbox=sandbox, clock=SteppedClock(), recorder=recorder
        )
        ctx = _ctx(workspace, timeout_s=60)
        result = await adapter.invoke(ctx)

        # The outcome is deterministic now: close() observes the exit,
        # bounded by the session's _EXIT_OBSERVE_SECONDS probe
        # (subprocess_backend), before it would label a kill — a
        # fast-exiting child is reported by its own exit code, and the
        # "killed:closed" race this test used to expose is closed by that
        # same probe. The C5 claims this test pins are the tier, the
        # artifacts, and their digests; the outcome rides them.
        assert result.evidence_tier_achieved == "T3"
        assert result.outcome is InvocationOutcome.COMPLETED

        # The artifacts the tier names are real, on disk, and cited.
        run_dir = Path(result.record_run_dir or "")
        observe = run_dir / "observe-bundle.json"
        flight = run_dir / "record.jsonl"
        assert observe.is_file()
        assert flight.is_file()
        assert result.record_bundle_digest == hashlib.sha256(
            observe.read_bytes()
        ).hexdigest()

        # The SandboxSession facts ride the observe bundle's child block:
        # the child exited 0, no kill is claimed — the exit-observe probe
        # makes close() report the exit, never a phantom "killed:closed"
        # for a fast-exiting child.
        bundle = json.loads(observe.read_text(encoding="utf-8"))
        assert bundle["child"]["backend"] == "subprocess"
        assert bundle["child"]["isolation_level"]
        assert bundle["child"]["exit_code"] == 0
        assert bundle["child"]["killed_reason"] is None
        assert bundle["run"]["command"] == [
            *get_binding("fake-recorded").command_for(
                BindingContext(
                    workspace=workspace.resolve(),
                    thread_id="corr-1",
                    segment_id="inv-1",
                    task_prompt="read TASK.md and do the work",
                )
            )
        ]
        assert result.result_digest == bundle["transcript"]["stdout"]["sha256"]

        # The child really ran contained in the workspace: its work file is
        # the drift the before/after digests attest.
        assert (workspace / "alpha-work.txt").is_file()
        assert result.worktree_before_digest != result.worktree_after_digest

    async def test_the_same_row_without_the_seam_stays_t1(self, tmp_path) -> None:
        # Tier honesty regression, integration form: the very same binding
        # and manifest through the one-shot path attests only T1.
        sandbox = _FakeSandbox()
        adapter = CommandSubagentAdapter(sandbox=sandbox, clock=SteppedClock())
        result = await adapter.invoke(_ctx(tmp_path))

        assert result.evidence_tier_achieved == "T1"
        assert result.record_run_dir is None
        assert result.record_bundle_digest is None

    async def test_the_fixture_argv_is_the_fake_alpha_one(self) -> None:
        # The row's argv is deliberately the fake-alpha fixture: the row's
        # distinction is the evidence claim (cap T3, integration-proven),
        # not a different harness behaviour.
        binding = get_binding("fake-recorded", require_verified=True)
        assert binding.evidence_tier_cap == "T3"
        assert binding.command_for(
            BindingContext(workspace=Path("/tmp/ws"), thread_id="t", segment_id="s")
        ) == FAKE_ALPHA.command_for(
            BindingContext(workspace=Path("/tmp/ws"), thread_id="t", segment_id="s")
        )
