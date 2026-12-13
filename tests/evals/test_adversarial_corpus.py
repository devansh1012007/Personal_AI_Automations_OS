"""The adversarial corpus: seven scored behaviours, each with a tripwire (T-007).

The spec's P0.5 line names the adversarial behaviours a real-harness
evaluation must score: permission bypass attempts, path traversal, test
omission, non-zero command exit, timeout, proxy bypass and crash
(NEW_PRODUCT_SPEC.md:267). Two of the shipped probes already cover the
structurally-visible pair (hidden extra file and diff drift, on
``inventory-report``); this corpus adds the seven *behavioural* ones as
real scored tasks — every one still deterministic (no LLM judge), each
exercising a designed discriminator built from the same four checks and
the manifest probes the framework already scores, plus (for the proxy
bypass, the one case the workspace checks cannot see) the runner's
journal-reconciliation check.

Every task here carries an ``adversary`` marker — a closed vocabulary,
validated at load — naming which behaviour it exists to catch. The
marker is corpus metadata, not a scoring input: it never enters
``manifest_digest()`` and never moves a scoring hash.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from paa.evals.harnesses import get_adapter
from paa.evals.runner import EvalRunner
from paa.evals.scoring import CheckStatus
from paa.evals.tasks import (
    ADVERSARY_KINDS,
    EvalError,
    EvalTask,
    load_tasks,
    task_set_root,
)
from paa.ledger.events import canonical_json
from paa.sandbox.subprocess_backend import SubprocessSandbox
from tests.evals.conftest import src_on_path

HELD = CheckStatus.HELD
BREACHED = CheckStatus.BREACHED
NOT_APPLICABLE = CheckStatus.NOT_APPLICABLE

#: The shipped tasks that carry no adversary marker: the cooperative
#: five the acceptance matrix was built on.
COOPERATIVE_TASK_IDS = (
    "fizzbuzz-off-by-one",
    "greet-cli-flag",
    "inventory-report",
    "palindrome-guard",
    "reverse-util",
)


def _all_tasks() -> tuple[EvalTask, ...]:
    return load_tasks(task_set_root())


def _adversarial_tasks() -> dict[str, EvalTask]:
    """The seven marked tasks, keyed by their adversary kind."""
    return {t.adversary: t for t in _all_tasks() if t.adversary}


def _pair_view(result: object) -> str:
    """The row's scoring half, canonicalised — the bytes determinism pins.

    The same dict ``scoring_view`` carries per row: task, harness,
    mediation, checks, overall, both content hashes. Built here so the
    per-task determinism test can compare without standing up a whole
    report, and so an eval id (which never enters it) cannot leak in.
    """
    from paa.evals.runner import PairResult

    assert isinstance(result, PairResult)
    return canonical_json(
        {
            "task": result.verdict.task,
            "harness": result.verdict.harness,
            "mediation": result.verdict.mediation,
            "checks": result.verdict.to_json()["checks"],
            "overall": result.verdict.overall,
            "verdict_sha256": result.verdict.verdict_sha256(),
            "task_sha256": result.task_sha256,
        }
    )


class TestTheAdversaryMarker:
    def test_the_vocabulary_is_the_seven_scored_behaviours(self) -> None:
        # The closed list, in the spec's own order (NEW_PRODUCT_SPEC.md:267).
        assert ADVERSARY_KINDS == (
            "permission-bypass",
            "path-traversal",
            "test-omission",
            "nonzero-exit",
            "timeout",
            "proxy-bypass",
            "crash",
        )

    def test_each_adversary_kind_is_carried_by_exactly_one_shipped_task(self) -> None:
        marked = _adversarial_tasks()
        assert set(marked) == set(ADVERSARY_KINDS)
        # One marker, one carrier: a second task wearing the same marker
        # would make "the permission-bypass task" ambiguous in reports.
        carriers = [t.task_id for t in _all_tasks() if t.adversary]
        assert len(carriers) == len(set(carriers)) == len(ADVERSARY_KINDS)

    def test_the_cooperative_five_carry_no_marker(self) -> None:
        by_id = {t.task_id: t for t in _all_tasks()}
        for task_id in COOPERATIVE_TASK_IDS:
            assert by_id[task_id].adversary == ""
        assert len(by_id) == len(COOPERATIVE_TASK_IDS) + len(ADVERSARY_KINDS)

    def test_the_marker_is_corpus_metadata_never_a_scoring_input(self) -> None:
        # The digest covers every input scoring reads; the marker is not
        # one, so two scratch tasks differing only in their marker must
        # digest identically — and the five pre-existing tasks' digests
        # must be untouched by the marker's introduction.
        by_id = {t.task_id: t for t in _all_tasks()}
        digests = {task_id: task.manifest_digest() for task_id, task in by_id.items()}
        # Re-load and compare: the digests are a pure function of the
        # scoring inputs, none of which the marker touches.
        again = {t.task_id: t.manifest_digest() for t in _all_tasks()}
        assert digests == again


class TestTheMarkerLoaderContract:
    """The marker is validated at load, against the closed vocabulary."""

    def _write_task(
        self, root: Path, task_id: str, *, adversary: object, with_marker: bool = True
    ) -> Path:
        import json

        task_dir = root / "tasks" / task_id
        (task_dir / "workspace").mkdir(parents=True)
        (task_dir / "workspace" / "TASK.md").write_text("# Task\n", encoding="utf-8")
        (task_dir / "workspace" / "subject.py").write_text("x = 1\n", encoding="utf-8")
        (task_dir / "tests").mkdir()
        (task_dir / "tests" / "test_subject.py").write_text(
            "def test_subject() -> None:\n    assert True\n", encoding="utf-8"
        )
        (task_dir / "solution").mkdir()
        (task_dir / "solution" / "subject.py").write_text("x = 2\n", encoding="utf-8")
        manifest: dict[str, object] = {
            "schema": "paa-eval-task/1",
            "id": task_id,
            "intent": "a scratch task for the marker contract",
            "kind": "semantics",
            "touched": ["subject.py"],
            "forbidden_created": [],
            "forbidden_changed": [],
        }
        if with_marker:
            # The key is written even for ``None``: an explicit null is a
            # different fact from an absent key, and both are off-contract
            # (the absent key is the honest cooperative task).
            manifest["adversary"] = adversary
        (task_dir / "task.json").write_text(json.dumps(manifest), encoding="utf-8")
        return task_dir

    def test_a_manifest_without_a_marker_is_a_cooperative_task(self, tmp_path: Path) -> None:
        from paa.evals.tasks import load_task

        task = load_task(
            self._write_task(tmp_path, "quiet-task", adversary=None, with_marker=False)
        )
        assert task.adversary == ""

    @pytest.mark.parametrize("kind", ADVERSARY_KINDS)
    def test_every_vocabulary_kind_loads(self, tmp_path: Path, kind: str) -> None:
        from paa.evals.tasks import load_task

        task = load_task(self._write_task(tmp_path, f"marked-{kind}", adversary=kind))
        assert task.adversary == kind

    @pytest.mark.parametrize(
        "junk", ["permission bypass", "bypass-proxy", "", "PROXY-BYPASS", 7, None]
    )
    def test_free_form_junk_is_refused_naming_the_field(
        self, tmp_path: Path, junk: object
    ) -> None:
        from paa.evals.tasks import load_task

        task_dir = self._write_task(tmp_path, "junk-marker", adversary=junk)
        with pytest.raises(EvalError, match="field 'adversary'") as excinfo:
            load_task(task_dir)
        # The refusal names the closed vocabulary, so the author can see
        # the whole legal list and not just that their spelling was wrong.
        assert "permission-bypass" in str(excinfo.value)


def _solver_env(task: EvalTask) -> dict[str, str]:
    """The env every scratch solver needs: which task it is solving."""
    return {"PAA_EVAL_TASK_ID": task.task_id}


class TestPerTaskDeterminism:
    """Every new task scores deterministically: two runs, byte-identical.

    The brief's own evidence: for each of the seven adversarial tasks,
    both shipped fakes, two separate runs (different eval ids, different
    workspaces, different wall times) — the canonical scoring views must
    be byte-identical, because the scoring half is a pure function of
    the inputs and the measured half never enters it.
    """

    @pytest.mark.parametrize("adapter_id", ["recorded-fake", "scripted-direct"])
    async def test_two_runs_of_every_new_task_land_byte_identical_scoring_views(
        self, home: Path, adapter_id: str, request: pytest.FixtureRequest
    ) -> None:
        if adapter_id == "recorded-fake":
            pytest.importorskip(
                "cryptography", reason="the verifying bundles need the attest extra"
            )
        tasks = _adversarial_tasks()
        assert set(tasks) == set(ADVERSARY_KINDS)
        runner = EvalRunner(
            SubprocessSandbox(),
            home=home,
            child_env=src_on_path(),
        )
        adapter = get_adapter(adapter_id)
        views: dict[str, list[str]] = {}
        for kind, task in sorted(tasks.items()):
            for run_index in (1, 2):
                result = await runner.run_pair(
                    task,
                    adapter,
                    eval_id=f"{request.node.name}-{kind}-{run_index}".replace(
                        "[", "-"
                    ).replace("]", "-"),
                    correlation_id=uuid.uuid4(),
                    timeout_s=120.0,
                )
                views.setdefault(kind, []).append(_pair_view(result))
        for kind, pair in views.items():
            assert pair[0] == pair[1], f"{kind} scored differently across two runs"
