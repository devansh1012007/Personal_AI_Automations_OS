"""The repository policy over the harness adapter path (issue #110).

``EvalRunner.run_pair`` is the second run boundary the issue names: the
mediated harness adapters wrap the recorder, so a policy discovered in the
pair's workspace governs the pair exactly as ``paa record run`` is
governed — validated once at the boundary (the adapter's registered id is
the harness identity here), enforced, and handed to the recorder for the
close-time constraints. A refusal is a *scored row* (the runner's existing
PaaError path), never a crash that costs the matrix its other rows.
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

from paa.evals.harnesses import HarnessAdapter
from paa.evals.runner import EvalRunner
from paa.evals.tasks import EvalTask
from paa.sandbox.subprocess_backend import SubprocessSandbox
from tests.evals.conftest import src_on_path

#: A scratch mediated adapter whose registered id the policy can declare.
ADAPTER_ID = "policy-probe"


def _adapter() -> HarnessAdapter:
    return HarnessAdapter(
        harness_id=ADAPTER_ID,
        mediation="mediated",
        description="a scratch adapter for the policy wiring",
        command=lambda task, ws: (sys.executable, "-c", "print('pair harness')"),
        child_env=lambda task, ws: {},
    )


def _task(*, policy: str | None) -> EvalTask:
    """A scratch task whose fixture optionally carries the repo policy."""
    files = {"TASK.md": "do the thing\n"}
    if policy is not None:
        files[".paa/policy.toml"] = policy
    return EvalTask(
        task_id="policy-probe",
        intent="probe the policy wiring",
        kind="code",
        files=files,
        tests={},
        expected={},
        touched=(),
        forbidden_created=(),
        forbidden_changed=(),
        source_dir=Path("."),
    )


def _policy_toml(*, identity: str = ADAPTER_ID) -> str:
    return f"""
policy_version = "paa-repo-policy/1"

[[harness]]
identity = "{identity}"
versions = ["*"]

[capture]
tier = "T1"

[trust]
roots = ["fixture-signer-key-not-a-real-secret"]

[tests]
required = ["true"]

[exclusions]
paths = ["dist/"]

[approvals]
required = true

[budgets]
max_capture_bytes = 8388608

[retention]
export = "manual"
"""


async def _run_pair(home: Path, task: EvalTask) -> object:
    runner = EvalRunner(SubprocessSandbox(), home=home, child_env=src_on_path())
    return await runner.run_pair(
        task,
        _adapter(),
        eval_id="policy-probe",
        correlation_id=uuid.uuid4(),
        timeout_s=60.0,
    )


class TestTheAdapterPath:
    async def test_an_absent_policy_leaves_the_pair_untouched(
        self, home: Path
    ) -> None:
        """No policy file in the workspace: the pair runs exactly as
        before — the acceptance line, adapter edition."""
        result = await _run_pair(home, _task(policy=None))
        assert result.subject_state == "clean_exit"

    async def test_a_declared_policy_governs_the_pair(self, home: Path) -> None:
        """The adapter's registered id is the harness identity the policy
        declares; the run's record carries the binding."""
        result = await _run_pair(home, _task(policy=_policy_toml()))
        assert result.subject_state == "clean_exit"
        run_dir = result.evidence["record_run_dir"]
        assert run_dir
        import json

        summary = json.loads(
            (Path(run_dir) / "record.json").read_text(encoding="utf-8")
        )
        assert "repo_policy" in summary["policy"]

    async def test_an_undeclared_identity_is_a_scored_refusal(
        self, home: Path
    ) -> None:
        """The policy declares some other harness: the pair is refused at
        the boundary and the refusal is a *measured fact on the row* —
        the runner scores it, it does not crash on it."""
        result = await _run_pair(
            home, _task(policy=_policy_toml(identity="some-other-harness"))
        )
        assert result.subject_state == "refused"
        assert result.refusal is not None
        assert ADAPTER_ID in result.refusal
        assert "harness identity" in result.refusal

    async def test_a_broken_policy_is_a_scored_refusal(self, home: Path) -> None:
        result = await _run_pair(home, _task(policy="not toml at all"))
        assert result.subject_state == "refused"
        assert "invalid TOML" in (result.refusal or "")
