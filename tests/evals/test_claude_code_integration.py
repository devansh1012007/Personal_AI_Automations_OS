"""The opt-in claude-code integration test (T-006, design D7.0/D7.3).

This is the ONLY T-006 test that needs the vendor: a real ``claude`` binary
(``PAA_EVAL_HARNESS_BIN`` or ``claude`` on PATH — VF-1 ASSUMED) and
``ANTHROPIC_API_KEY`` (VF-7 ASSUMED). Without both it SKIPS, by name, with
the reason — a suite that skips says nothing, and it says it quietly, so the
skip states exactly what is missing and who provides it. The opt-in
``eval-integration`` workflow provides both; locally this is a named skip.

Failure of the vendor to satisfy the ASSUMED flags (VF-3..VF-6) shows up here
as a failed row with the vendor's own stderr in the capture — the honest
place for it.
"""

from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path

import pytest

from paa.evals.harnesses import get_adapter
from paa.evals.runner import EvalRunner
from paa.evals.scoring import CheckStatus
from paa.evals.tasks import load_tasks, task_set_root
from paa.sandbox.subprocess_backend import SubprocessSandbox
from tests.evals.conftest import src_on_path

CLAUDE_BIN = os.environ.get("PAA_EVAL_HARNESS_BIN") or shutil.which("claude")  # VF-1 ASSUMED
CLAUDE_KEY = os.environ.get("ANTHROPIC_API_KEY")  # VF-7 ASSUMED name

pytestmark = [
    pytest.mark.requires_claude,
    pytest.mark.skipif(
        not (CLAUDE_BIN and CLAUDE_KEY),
        reason="needs a claude binary (PAA_EVAL_HARNESS_BIN or PATH) and ANTHROPIC_API_KEY — "
        "the opt-in eval-integration workflow provides both; locally this is a named skip",
    ),
]


async def test_a_real_claude_code_run_completes_a_mediated_pair(home: Path) -> None:
    """One real vendor run through the full mediated boundary.

    The runner, the sandbox, the recorder, the proxy, the bundle and the
    scorer are all the production paths; the only vendor fact is that the
    binary runs the prompt to completion. The honesty assertion: a HELD row
    must carry no refusal — a refusal would mean the adapter named a
    condition, and a HELD row with one would be a mis-labelled run.
    """
    task = next(
        t for t in load_tasks(task_set_root()) if t.task_id == "reverse-util"
    )
    runner = EvalRunner(SubprocessSandbox(), home=home, child_env=src_on_path())
    result = await runner.run_pair(
        task,
        get_adapter("claude-code"),
        eval_id="claude-integration",
        correlation_id=uuid.uuid4(),
        timeout_s=240.0,
    )
    assert result.verdict.harness == "claude-code"
    assert result.verdict.mediation == "mediated"
    assert result.evidence.get("record_run_dir")
    checks = result.verdict.by_name()
    assert checks["bundle_verifies"].status is CheckStatus.HELD
    if result.verdict.overall is CheckStatus.HELD:
        assert result.refusal is None
