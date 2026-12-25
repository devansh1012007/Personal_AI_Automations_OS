"""The opt-in opencode integration test (issue #109, milestone M4).

This is the ONLY #109 test that needs the vendor: a real ``opencode`` 1.19.6
binary (``PAA_EVAL_HARNESS_BIN`` or ``opencode`` on PATH — the binary name is
thread-row-verified 2026-12-18) and a credentialed provider store. The
credential is deliberately NOT an env name: the recorded vendor fact is that
model credentials ride opencode's own provider store (``opencode providers``)
under the four XDG state roots this adapter allowlists, so there is no
credential env PAA could forward by name. The operator who logged the CLI in
attests it with ``PAA_EVAL_OPENCODE_CREDENTIALS=1`` (repo-owned name) and
exports the four XDG roots whose values the adapter's allowlist copies:

    export XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XDG_CACHE_HOME
    PAA_EVAL_OPENCODE_CREDENTIALS=1 pytest tests/evals/test_opencode_integration.py -q

Without both it SKIPS, by name, with the reason — a suite that skips says
nothing, and it says it quietly, so the skip states exactly what is missing
and who provides it. The opt-in integration run provides both; locally this
is a named skip. ``scripts/opencode_integration.py`` is the same run as an
evidence script (its machine-readable report lands under
``docs/agent-ops/reports/``); neither this test nor that script fabricates a
row — the live-run evidence can only come from a machine with the real
vendor. A vendor that fails an ASSUMED fact (the ``OPENCODE_CONFIG`` config
hand-off most of all) shows up here as a BREACHED row with the vendor's own
stderr in the capture — the honest place for it, never a silent fake.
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

OPENCODE_BIN = os.environ.get("PAA_EVAL_HARNESS_BIN") or shutil.which("opencode")
OPENCODE_CREDENTIALS = os.environ.get("PAA_EVAL_OPENCODE_CREDENTIALS", "")

pytestmark = [
    pytest.mark.requires_opencode,
    pytest.mark.skipif(
        not (OPENCODE_BIN and OPENCODE_CREDENTIALS),
        reason="needs an opencode binary (PAA_EVAL_HARNESS_BIN or 'opencode' on PATH) and "
        "PAA_EVAL_OPENCODE_CREDENTIALS=1 attesting the CLI's own provider store is "
        "credentialed (`opencode providers` rides the four XDG state roots the adapter "
        "allowlists — export them so their values reach the child) — the maintainer-run "
        "integration provides both; locally this is a named skip",
    ),
]


async def test_a_real_opencode_run_completes_a_mediated_pair(home: Path) -> None:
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
        get_adapter("opencode"),
        eval_id="opencode-integration",
        correlation_id=uuid.uuid4(),
        timeout_s=240.0,
    )
    assert result.verdict.harness == "opencode"
    assert result.verdict.mediation == "mediated"
    assert result.evidence.get("record_run_dir")
    checks = result.verdict.by_name()
    assert checks["bundle_verifies"].status is CheckStatus.HELD
    if result.verdict.overall is CheckStatus.HELD:
        assert result.refusal is None
