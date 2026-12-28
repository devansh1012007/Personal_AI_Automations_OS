"""The layer-4 composition contract (C8.2): halving, guards, isolation, replay.

What these tests pin, in the house style of ``tests/pipelines/test_journal.py``:

* **budget halving, measured** — a child's limits are half of the parent's
  *remaining* budget per key (1000 → 500 → 250), the grant leaves the
  wallet, ``max(1, n // 2)`` floors the metered keys, ``max_sub_runs``
  halves with no floor, and ``None`` stays ``None``;
* **the recursion guards** — a direct cycle (A→A) and an indirect cycle
  (A→B→A) refuse by name-stack membership, the depth ceiling
  (``MAX_COMPOSITION_DEPTH``) refuses a chain of distinct names, and a
  run that spent its ``max_sub_runs`` count refuses before the ledger;
* **capability discipline** — a facade without the SUB_RUN grant refuses
  with ``CapabilityNotGrantedError``; the child's grants come from its
  own declaration, never the parent's (the anti-laundering rule);
* **child isolation** — a worker's failure (result or crash) is the
  child's outcome, returned to the parent without crashing the run,
  while the composition's own control errors propagate to the root;
  ``CancelledError`` is journalled then re-raised;
* **the manager demo** — ``builtin.manager`` delegates to two different
  workers through the real facade door and aggregates their results;
* **the delegation fan-out (#405)** — the manager's independent
  delegations run concurrently: slow children overlap in flight and the
  wall-clock beats the sequential loop, each child's grant is the grant
  the sequential halving computed, the semaphore bounds in-flight
  breadth, a refused delegation drains its in-flight siblings to their
  journalled outcomes before its control error propagates to the root,
  and the PROPOSED rows keep the operator's order whatever the
  completion order is;
* **replay** — a re-run is served the recorded child results with zero
  re-execution, and a changed call diverges the run;
* **journal row shapes** — ``sub_run`` rows carry the v=1 golden shape:
  params only as sha + shape preview, results attested by sha, FAILED
  rows never attesting a result;
* **the goal contract's drift pin** — the manager's declared goal grammar
  (``goal_contract``: shape plus a runnable example) is the grammar
  ``_delegations_of`` enforces: the example parses through the real
  validator and the shape's field names equal the enforced set, so a
  rename on either side fails (#139).
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Mapping
from typing import Any

import pytest

from paa.core.errors import BudgetExceededError, RecursionGuardError
from paa.ledger.store import LedgerStore
from paa.pipelines.base import (
    Capability,
    CapabilityNotGrantedError,
    InvalidCallParamsError,
    PipelineDivergedError,
    PipelineResult,
    PipelineStatus,
    PipelineTask,
    RunLimits,
)
from paa.pipelines.builtin import (
    BuiltinPipelineFacade,
    CapabilityNotServedError,
    PipelineHost,
    StageAgents,
)
from paa.pipelines.compose import (
    MAX_COMPOSITION_DEPTH,
    ChildRun,
    SubRunComposer,
    declared_capabilities,
    halve_budget,
    run_composition,
)
from paa.pipelines.journal import CallJournal, CallOutcome, read_call_journal
from paa.pipelines.registry import PipelineRegistry
from paa.pipelines.replay import ReplayView
from paa.pipelines.slots import PipelineDeclaration, declaration_for

# ---------------------------------------------------------------------------
# Shared scripted building blocks
# ---------------------------------------------------------------------------


class ScriptedWorker:
    """A host-minted runner: records the ChildRun it received, answers fixed.

    The counts and the received grants/limits are what the halving and the
    anti-laundering assertions read; ``raise_exc`` / ``fail`` script the
    isolation cases; ``slow`` parks inside the runner so a cancel lands
    mid-child.
    """

    def __init__(
        self,
        summary: str = "worker done",
        *,
        fail: bool = False,
        crash: type[Exception] | None = None,
        slow: bool = False,
        needs_human: bool = False,
    ) -> None:
        self.summary = summary
        self.fail = fail
        self.crash = crash
        self.slow = slow
        self.needs_human = needs_human
        self.executions = 0
        self.seen: list[ChildRun] = []

    async def __call__(self, run: ChildRun) -> PipelineResult:
        self.executions += 1
        self.seen.append(run)
        if self.crash is not None:
            raise self.crash("worker exploded")
        if self.slow:
            await asyncio.sleep(0.05)
        status = (
            PipelineStatus.NEEDS_HUMAN
            if self.needs_human
            else PipelineStatus.FAILED
            if self.fail
            else PipelineStatus.COMPLETED
        )
        return PipelineResult(
            status=status,
            summary=self.summary,
            metrics={"worker": run.name, "depth": run.depth},
            artifacts=[],
        )


def _declaration(
    name: str,
    *,
    capabilities: Mapping[str, Any] | None = None,
    limits: RunLimits | None = None,
) -> PipelineDeclaration:
    return PipelineDeclaration(
        name=name,
        version="4.1.0",
        requires_runtime=">=4.1,<5",
        description=f"scripted worker {name}",
        capabilities=dict(capabilities or {}),
        limits=limits if limits is not None else RunLimits(),
    )


def _task(request: Mapping[str, Any] | None = None) -> PipelineTask:
    return PipelineTask(
        correlation_id=uuid.uuid4(),
        session_id=None,
        goal="compose",
        request=dict(request or {}),
    )


class _Runner:
    """A ChildRunner whose behaviour a test scripts per pipeline name."""

    def __init__(self) -> None:
        self.workers: dict[str, ScriptedWorker] = {}

    def add(self, name: str, worker: ScriptedWorker) -> ScriptedWorker:
        self.workers[name] = worker
        return worker

    async def __call__(self, run: ChildRun) -> PipelineResult:
        worker = self.workers[run.name]
        return await worker(run)


# ---------------------------------------------------------------------------
# 1. Budget halving, measured per key
# ---------------------------------------------------------------------------


class TestHalving:
    def test_meters_floor_at_one_and_leave_the_wallet(self) -> None:
        parent = RunLimits(max_tokens=1000, max_wall_s=100, max_calls=100)
        child, rest = halve_budget(parent)
        assert child.max_tokens == 500
        assert child.max_wall_s == 50
        assert child.max_calls == 50
        assert (rest.max_tokens, rest.max_wall_s, rest.max_calls) == (500, 50, 50)

    def test_odd_grants_round_down_parent_keeps_the_rest(self) -> None:
        child, rest = halve_budget(RunLimits(max_tokens=7, max_calls=7))
        assert child.max_tokens == 3
        assert rest.max_tokens == 4
        assert child.max_calls == 3
        assert rest.max_calls == 4

    def test_one_unit_floors_at_one_and_empties_the_wallet(self) -> None:
        child, rest = halve_budget(RunLimits(max_tokens=1))
        assert child.max_tokens == 1
        assert rest.max_tokens == 0

    def test_sub_run_count_halves_with_no_floor(self) -> None:
        child, rest = halve_budget(RunLimits(max_sub_runs=2))
        assert child.max_sub_runs == 1
        assert rest.max_sub_runs == 1  # the delegation itself is spent
        child1, rest1 = halve_budget(RunLimits(max_sub_runs=1))
        assert child1.max_sub_runs == 0  # zero is "may not compose"
        assert rest1.max_sub_runs == 0  # and the parent has none left
        child0, _ = halve_budget(RunLimits(max_sub_runs=0))
        assert child0.max_sub_runs == 0

    async def test_max_sub_run_grants_track_the_remaining_count(
        self, ledger: LedgerStore
    ) -> None:
        """The grant halves the parent's *remaining* count, not its limit.

        The call-path invariant the module docstring claims: a parent
        given 2 delegates to a child that may compose (1), then to a leaf
        (0); a parent given 4 grants 2+1+1+0 across four delegations —
        never 2 to each child, the static-limit reading an undebited
        wallet produced. The wallet spends itself with the run, so the
        delegation after the last is refused before the ledger sees it.
        """
        from paa.pipelines.compose import _CompositionState

        seen: list[ChildRun] = []

        async def recording(run: ChildRun) -> PipelineResult:
            seen.append(run)
            return PipelineResult(
                status=PipelineStatus.COMPLETED, summary="child done"
            )

        def _state() -> _CompositionState:
            return _CompositionState(
                journal=CallJournal(ledger, uuid.uuid4()),
                registry=PipelineRegistry(local_dir=None),
                runners={"builtin.chat": recording},
            )

        composer = SubRunComposer(
            _state(),
            name="builtin.manager",
            stack=("builtin.manager",),
            limits=RunLimits(max_sub_runs=2),
            sub_runs_left=2,
        )
        await composer.run_child("builtin.chat", {"goal": "first"})
        await composer.run_child("builtin.chat", {"goal": "second"})
        assert [run.limits.max_sub_runs for run in seen] == [1, 0]
        with pytest.raises(BudgetExceededError):
            await composer.run_child("builtin.chat", {"goal": "third"})

        # Four delegations against a budget of 4 grant 2, 1, 1 and 0:
        # the sum granted down the branch never exceeds the root's count.
        seen.clear()
        composer = SubRunComposer(
            _state(),
            name="builtin.manager",
            stack=("builtin.manager",),
            limits=RunLimits(max_sub_runs=4),
            sub_runs_left=4,
        )
        for index in range(4):
            await composer.run_child("builtin.chat", {"goal": str(index)})
        assert [run.limits.max_sub_runs for run in seen] == [2, 1, 1, 0]

    def test_unbounded_keys_stay_unbounded(self) -> None:
        child, rest = halve_budget(RunLimits())
        assert child.max_tokens is None
        assert child.max_wall_s is None
        assert child.max_calls is None
        assert child.max_sub_runs is None
        assert rest.max_tokens is None

    async def test_measured_through_the_composition(self, ledger: LedgerStore) -> None:
        """Parent 1000 → child 500 → grandchild 250, read off the ChildRuns.

        A manager delegates to a middle pipeline that delegates once more;
        both delegations go through the real composer, so the halving is
        measured at the seam the host actually uses. The middle/grandchild
        names enter through a monkeypatched ``registry.BUILTIN_DECLARATIONS``
        (the same seam ``test_conformance.py`` patches — the registry reads
        its own module binding, not ``slots``'), so the registry answers
        them while the shipped builtins stay untouched.
        """
        from paa.pipelines import registry as registry_module
        from paa.pipelines.compose import _CompositionState

        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setattr(
            registry_module,
            "BUILTIN_DECLARATIONS",
            {
                **registry_module.BUILTIN_DECLARATIONS,
                "builtin.middle": _declaration(
                    "builtin.middle", limits=RunLimits(max_sub_runs=2)
                ),
                "builtin.grandchild": _declaration("builtin.grandchild"),
            },
        )
        try:
            journal = CallJournal(ledger, uuid.uuid4())
            grandchild = ScriptedWorker("grandchild done")
            middle_runs: list[ChildRun] = []

            async def middle_runner(run: ChildRun) -> PipelineResult:
                middle_runs.append(run)
                if run.name == "builtin.middle" and len(middle_runs) == 1:
                    # The middle pipeline immediately delegates once more.
                    return await run.composer.run_child(
                        "builtin.grandchild", {"goal": "go deeper"}
                    )
                return PipelineResult(
                    status=PipelineStatus.COMPLETED,
                    summary="middle done",
                    metrics={"worker": run.name},
                )

            runners: dict[str, Any] = {
                "builtin.middle": middle_runner,
                "builtin.grandchild": grandchild,
            }
            state = _CompositionState(
                journal=journal,
                registry=PipelineRegistry(local_dir=None),
                runners=runners,
            )
            composer = SubRunComposer(
                state,
                name="builtin.manager",
                stack=("builtin.manager",),
                limits=RunLimits(max_tokens=1000, max_sub_runs=2),
            )
            child_result = await composer.run_child(
                "builtin.middle", {"goal": "halve me"}
            )
            assert child_result.status is PipelineStatus.COMPLETED
            assert grandchild.seen[0].limits.max_tokens == 250
            # The middle run's own limits were the halved grant (500); its
            # delegation halved that again out of its wallet (250).
            assert middle_runs[0].limits.max_tokens == 500
            assert grandchild.seen[0].stack == (
                "builtin.manager",
                "builtin.middle",
                "builtin.grandchild",
            )
        finally:
            monkeypatch.undo()


# ---------------------------------------------------------------------------
# 2. The recursion guards
# ---------------------------------------------------------------------------


class TestRecursionGuards:
    def _composer(
        self,
        ledger: LedgerStore,
        runners: Mapping[str, Any],
        *,
        stack: tuple[str, ...],
        sub_runs_left: int | None = 8,
    ) -> SubRunComposer:
        from paa.pipelines.compose import _CompositionState

        state = _CompositionState(
            journal=CallJournal(ledger, uuid.uuid4()),
            registry=PipelineRegistry(local_dir=None),
            runners=dict(runners),
        )
        return SubRunComposer(
            state,
            name=stack[-1],
            stack=stack,
            limits=RunLimits(max_sub_runs=sub_runs_left),
            sub_runs_left=sub_runs_left,
        )

    async def test_direct_cycle_refuses(self, ledger: LedgerStore) -> None:
        runner = _Runner()
        runner.add("builtin.chat", ScriptedWorker())
        composer = self._composer(ledger, runner.workers, stack=("builtin.chat",))
        with pytest.raises(RecursionGuardError, match="cycle") as excinfo:
            await composer.run_child("builtin.chat", {"goal": "self"})
        assert excinfo.value.cycle == ["builtin.chat", "builtin.chat"]
        assert all(w.executions == 0 for w in runner.workers.values())

    async def test_indirect_cycle_refuses(self, ledger: LedgerStore) -> None:
        """A→B→A is refused by stack membership, not by depth."""

        async def b_runner(run: ChildRun) -> PipelineResult:
            return await run.composer.run_child("builtin.chat", {"goal": "back"})

        runner = _Runner()
        runner.add("builtin.chat", ScriptedWorker())
        composer = self._composer(
            ledger,
            {"builtin.chat": runner.workers["builtin.chat"], "coder.tool-loop": b_runner},
            stack=("builtin.chat",),
        )
        with pytest.raises(RecursionGuardError, match="cycle"):
            await composer.run_child("coder.tool-loop", {"goal": "to B"})
        assert all(w.executions == 0 for w in runner.workers.values())

    async def test_depth_ceiling_refuses_a_chain_of_distinct_names(
        self, ledger: LedgerStore, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Distinct names dodge the cycle guard; the ceiling still stops it."""

        async def chain_runner(run: ChildRun) -> PipelineResult:
            seen.append(run)
            return await run.composer.run_child(
                f"builtin.p{run.depth + 1}", {"goal": "deeper"}
            )

        seen: list[ChildRun] = []

        from paa.pipelines import registry as registry_module

        monkeypatch.setattr(
            registry_module,
            "BUILTIN_DECLARATIONS",
            {
                **registry_module.BUILTIN_DECLARATIONS,
                **{
                    f"builtin.p{i}": _declaration(f"builtin.p{i}")
                    for i in range(1, MAX_COMPOSITION_DEPTH + 2)
                },
            },
        )
        composer = self._composer(
            ledger,
            {f"builtin.p{i}": chain_runner for i in range(1, MAX_COMPOSITION_DEPTH + 2)},
            stack=("builtin.manager",),
            sub_runs_left=None,
        )
        with pytest.raises(RecursionGuardError, match="ceiling") as excinfo:
            await composer.run_child("builtin.p1", {"goal": "descend"})
        assert excinfo.value.ceiling == MAX_COMPOSITION_DEPTH

    async def test_spent_sub_run_count_refuses_before_the_ledger(
        self, ledger: LedgerStore
    ) -> None:
        runner = _Runner()
        worker = runner.add("builtin.chat", ScriptedWorker())
        run_id = uuid.uuid4()
        from paa.pipelines.compose import _CompositionState

        state = _CompositionState(
            journal=CallJournal(ledger, run_id),
            registry=PipelineRegistry(local_dir=None),
            runners=dict(runner.workers),
        )
        composer = SubRunComposer(
            state,
            name="builtin.manager",
            stack=("builtin.manager",),
            limits=RunLimits(max_sub_runs=1),
            sub_runs_left=0,
        )
        before = await ledger.read_correlation(run_id)
        with pytest.raises(BudgetExceededError) as excinfo:
            await composer.run_child("builtin.chat", {"goal": "one too many"})
        assert excinfo.value.budget_kind == "sub_run"
        assert worker.executions == 0
        assert await ledger.read_correlation(run_id) == before


# ---------------------------------------------------------------------------
# 3. Capability discipline
# ---------------------------------------------------------------------------


class TestCapabilityDiscipline:
    async def test_ungranted_sub_run_refuses(self, ledger: LedgerStore) -> None:
        """The default facade (no SUB_RUN in its ask) refuses with -32006."""

        from paa.agents.base import AgentContext

        class _Host(PipelineHost):
            pass

        facade = BuiltinPipelineFacade(
            _Host(), StageAgents(), AgentContext(correlation_id=uuid.uuid4())
        )
        with pytest.raises(CapabilityNotGrantedError) as excinfo:
            await facade.sub_run("builtin.chat", {"goal": "no"})
        assert excinfo.value.wire_code == -32006

    async def test_granted_facade_without_executor_still_refuses(
        self, ledger: LedgerStore
    ) -> None:
        """The door without the key: a SUB_RUN grant with no host executor."""

        from paa.agents.base import AgentContext

        class _Host(PipelineHost):
            pass

        facade = BuiltinPipelineFacade(
            _Host(),
            StageAgents(),
            AgentContext(correlation_id=uuid.uuid4()),
            capabilities=frozenset({Capability.SUB_RUN}),
        )
        with pytest.raises(CapabilityNotGrantedError):
            await facade.sub_run("builtin.chat", {"goal": "no executor"})

    def test_child_grants_come_from_its_own_declaration(self) -> None:
        """A parent cannot launder a capability into a non-asking child."""

        asks_nothing = _declaration("asks.nothing")
        asks_everything = _declaration(
            "asks.everything",
            capabilities={
                "think": {"roles": ["planner"]},
                "use_skill": ["read_file"],
                "sub_run": [],
                "recall": True,
                "commit": True,
            },
        )
        asks_empty_sub_run = _declaration(
            "asks.empty", capabilities={"sub_run": []}
        )
        assert declared_capabilities(asks_nothing) == frozenset()
        # sub_run=[] is a falsy ask: present in the manifest, absent from
        # the grant — the spec's own example shape.
        assert Capability.SUB_RUN not in declared_capabilities(asks_everything)
        assert Capability.THINK in declared_capabilities(asks_everything)
        assert Capability.USE_SKILL in declared_capabilities(asks_everything)
        assert Capability.COMMIT in declared_capabilities(asks_everything)
        assert declared_capabilities(asks_empty_sub_run) == frozenset()


# ---------------------------------------------------------------------------
# 3b. Granted-but-unserved doors: -32017, never -32006
# ---------------------------------------------------------------------------


class TestGrantedButUnservedDoors:
    """A capability the grant set covers but the facade does not serve.

    The four stub doors refuse with ``CapabilityNotServedError``
    (wire code -32017) AFTER ``require()`` passes — never with -32006,
    which would misreport a granted capability as an absent one — and
    the refusal names the capability and the real granted set, the same
    shape the grant refusal carries.
    """

    def _facade(self, *capabilities: Capability) -> BuiltinPipelineFacade:
        from paa.agents.base import AgentContext

        class _Host(PipelineHost):
            pass

        return BuiltinPipelineFacade(
            _Host(),
            StageAgents(),
            AgentContext(correlation_id=uuid.uuid4()),
            capabilities=frozenset(capabilities),
        )

    async def test_think_refuses_as_unserved_with_the_real_granted_set(self) -> None:
        facade = self._facade(Capability.THINK, Capability.SUB_RUN)
        with pytest.raises(CapabilityNotServedError) as excinfo:
            await facade.think("hello")
        assert excinfo.value.wire_code == -32017
        assert excinfo.value.capability == "think"
        # The refusal carries the real granted set, sorted — never the
        # empty default an unconditional raise would report.
        assert excinfo.value.details["granted"] == ["sub_run", "think"]

    async def test_use_skill_refuses_as_unserved_with_the_real_granted_set(self) -> None:
        facade = self._facade(Capability.USE_SKILL, Capability.CALL_AGENT)
        with pytest.raises(CapabilityNotServedError) as excinfo:
            await facade.use_skill("read_file", {})
        assert excinfo.value.wire_code == -32017
        assert excinfo.value.capability == "use_skill"
        assert excinfo.value.details["granted"] == ["call_agent", "use_skill"]

    async def test_recall_refuses_as_unserved_with_the_real_granted_set(self) -> None:
        facade = self._facade(Capability.RECALL)
        with pytest.raises(CapabilityNotServedError) as excinfo:
            await facade.recall("needle")
        assert excinfo.value.wire_code == -32017
        assert excinfo.value.capability == "recall"
        assert excinfo.value.details["granted"] == ["recall"]

    async def test_remember_refuses_as_unserved_with_the_real_granted_set(self) -> None:
        facade = self._facade(Capability.REMEMBER)
        with pytest.raises(CapabilityNotServedError) as excinfo:
            await facade.remember({"fact": True})
        assert excinfo.value.wire_code == -32017
        assert excinfo.value.capability == "remember"
        assert excinfo.value.details["granted"] == ["remember"]


# ---------------------------------------------------------------------------
# 4. Child isolation
# ---------------------------------------------------------------------------


class TestChildIsolation:
    async def _manager_run(
        self,
        ledger: LedgerStore,
        runners: Mapping[str, Any],
        request: Mapping[str, Any] | None = None,
    ) -> tuple[uuid.UUID, PipelineResult]:
        return await run_composition(
            ledger, _task(request), runners=runners, registry=PipelineRegistry(local_dir=None)
        )

    async def test_failed_child_result_is_returned_not_raised(
        self, ledger: LedgerStore
    ) -> None:
        runner = _Runner()
        runner.add("builtin.chat", ScriptedWorker("child failed", fail=True))
        _, result = await self._manager_run(
            ledger, runner.workers, {"delegations": [{"pipeline": "builtin.chat", "goal": "g"}]}
        )
        assert result.status is PipelineStatus.FAILED
        assert result.metrics["children"][0]["status"] == "failed"
        assert result.metrics["children"][0]["summary"] == "child failed"

    async def test_crashed_child_is_isolated_into_a_failed_result(
        self, ledger: LedgerStore
    ) -> None:
        runner = _Runner()
        runner.add(
            "builtin.chat", ScriptedWorker(crash=RuntimeError)
        )
        runner.add("coder.tool-loop", ScriptedWorker("healthy sibling"))
        _, result = await self._manager_run(
            ledger,
            runner.workers,
            {
                "delegations": [
                    {"pipeline": "builtin.chat", "goal": "explode"},
                    {"pipeline": "coder.tool-loop", "goal": "survive"},
                ]
            },
        )
        children = result.metrics["children"]
        assert children[0]["status"] == "failed"
        assert "RuntimeError" in children[0]["summary"]
        # The healthy sibling still ran and completed.
        assert children[1]["status"] == "completed"
        assert result.metrics["completed"] == 1

    async def test_needs_human_child_aggregates_to_needs_human(
        self, ledger: LedgerStore
    ) -> None:
        runner = _Runner()
        runner.add("builtin.chat", ScriptedWorker(needs_human=True))
        _, result = await self._manager_run(
            ledger, runner.workers, {"delegations": [{"pipeline": "builtin.chat", "goal": "g"}]}
        )
        assert result.status is PipelineStatus.NEEDS_HUMAN

    async def test_control_errors_propagate_to_the_root(self, ledger: LedgerStore) -> None:
        """A guard refusal is the composition's, not the child's."""

        async def cycling(run: ChildRun) -> PipelineResult:
            return await run.composer.run_child("builtin.manager", {"goal": "cycle"})

        runner = _Runner()
        runner.add("builtin.chat", cycling)
        with pytest.raises(RecursionGuardError):
            await self._manager_run(
                ledger,
                runner.workers,
                {"delegations": [{"pipeline": "builtin.chat", "goal": "g"}]},
            )

    async def test_cancel_is_journalled_then_reraised(self, ledger: LedgerStore) -> None:
        runner = _Runner()
        runner.add("builtin.chat", ScriptedWorker(slow=True))
        run_id = _task().correlation_id
        task = asyncio.create_task(
            run_composition(
                ledger,
                PipelineTask(
                    correlation_id=run_id, session_id=None, goal="compose", request={
                        "delegations": [{"pipeline": "builtin.chat", "goal": "slow"}]
                    },
                ),
                runners=runner.workers,
                registry=PipelineRegistry(local_dir=None),
            )
        )
        await asyncio.sleep(0.02)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        rows = await ledger.read_correlation(run_id)
        kinds = [e.event_type.value for e in rows]
        assert "PIPELINE_CALL_FAILED" in kinds
        assert "PIPELINE_RUN_FAILED" in kinds
        assert "PIPELINE_RUN_COMPLETED" not in kinds


# ---------------------------------------------------------------------------
# 5. The manager demo: two different workers, aggregated
# ---------------------------------------------------------------------------


class TestTheManagerDemo:
    async def test_two_different_workers_aggregate(self, ledger: LedgerStore) -> None:
        runner = _Runner()
        chat = runner.add("builtin.chat", ScriptedWorker("chat says hello"))
        coder = runner.add("coder.tool-loop", ScriptedWorker("coder closed the test"))
        run_id, result = await run_composition(
            ledger,
            _task(
                {
                    "delegations": [
                        {"pipeline": "builtin.chat", "goal": "greet"},
                        {
                            "pipeline": "coder.tool-loop",
                            "goal": "fix",
                            "input": {"focus": "tests"},
                        },
                    ]
                }
            ),
            runners=runner.workers,
            registry=PipelineRegistry(local_dir=None),
        )
        assert result.status is PipelineStatus.COMPLETED
        assert result.metrics["delegations"] == 2
        assert result.metrics["completed"] == 2
        assert [c["pipeline"] for c in result.metrics["children"]] == [
            "builtin.chat",
            "coder.tool-loop",
        ]
        # Both workers executed exactly once, through the facade door.
        assert chat.executions == 1 and coder.executions == 1
        # The child inputs carry the operator's goal (and input table).
        assert chat.seen[0].task_input == {"goal": "greet"}
        assert coder.seen[0].task_input == {"goal": "fix", "focus": "tests"}
        # The run's own journal rows: started, two sub_run calls, completed.
        fold = await read_call_journal(ledger, run_id)
        assert [r.method for r in fold] == ["sub_run", "sub_run"]
        assert all(r.outcome is CallOutcome.COMPLETED for r in fold)

    async def test_malformed_decomposition_fails_by_result(self, ledger: LedgerStore) -> None:
        runner = _Runner()
        # A real worker behind the refusal: the malformed decomposition
        # must fail BY RESULT without ever dispatching to the runner it
        # was handed — the zero-execution guard below is meaningful only
        # against a runner that could have run.
        runner.add("builtin.chat", ScriptedWorker())
        _, result = await run_composition(
            ledger,
            _task({"delegations": "not-a-list"}),
            runners=runner.workers,
            registry=PipelineRegistry(local_dir=None),
        )
        assert result.status is PipelineStatus.FAILED
        assert "delegations" in result.summary
        assert all(w.executions == 0 for w in runner.workers.values())


# ---------------------------------------------------------------------------
# 5b. The shared stub runner table: marked, never mistaken for work
# ---------------------------------------------------------------------------


class TestDefaultHostRunners:
    async def test_the_stub_marks_itself_so_a_delegation_is_never_mistaken_for_work(
        self, ledger: LedgerStore
    ) -> None:
        """The v1 runner records the delegation — and never as success.

        The stub executes nothing: its result carries the host-only
        ``not_implemented`` status (#106), ``metrics["stub"]`` and a
        summary that says "recorded, not executed", so the aggregate, the
        per-child lines and the journalled row are never indistinguishable
        from real child work — the status word itself is a non-success, so
        every door that reads it (the CLI exit code, the run row) refuses
        to call the composition green.
        """
        from paa.pipelines.compose import default_host_runners

        registry = PipelineRegistry(local_dir=None)
        run_id, result = await run_composition(
            ledger,
            _task(
                {"delegations": [{"pipeline": "builtin.chat", "goal": "greet"}]}
            ),
            runners=default_host_runners(registry),
            registry=registry,
        )
        # A stub-only composition is never COMPLETED (#106's acceptance).
        assert result.status is PipelineStatus.NOT_IMPLEMENTED
        assert result.metrics["not_implemented"] == 1
        assert result.metrics["completed"] == 0
        child = result.metrics["children"][0]
        assert child["status"] == "not_implemented"
        assert child["summary"].startswith(
            "delegation recorded, not executed (stub runner)"
        )
        # The journalled row records the same marked result, so a trace
        # reader sees the stub for what it is.
        rows = await ledger.read_correlation(run_id)
        completed = [
            e
            for e in rows
            if e.event_type.value == "PIPELINE_CALL_COMPLETED"
        ]
        served = json.loads(completed[0].payload["result_json"])
        assert served["status"] == "not_implemented"
        assert served["metrics"]["stub"] is True
        assert served["metrics"]["worker"] == "builtin.chat"
        assert "not executed" in served["summary"]

    async def test_a_stub_child_keeps_a_mixed_composition_off_green(
        self, ledger: LedgerStore
    ) -> None:
        """One real green worker cannot mask one recorded-not-executed child.

        A mixed composition — a scripted worker that genuinely completes
        beside a host-minted stub — aggregates to ``not_implemented``: the
        executed child's success is real and counted, but the composition
        did not do all of its work, so the aggregate names the gap and no
        door (CLI exit, run row) may read it as green.
        """
        from paa.pipelines.compose import default_host_runners

        registry = PipelineRegistry(local_dir=None)
        runners = default_host_runners(registry)
        chat = ScriptedWorker("real chat work")
        runners["builtin.chat"] = chat
        _, result = await run_composition(
            ledger,
            _task(
                {
                    "delegations": [
                        {"pipeline": "builtin.chat", "goal": "greet"},
                        {"pipeline": "coder.tool-loop", "goal": "fix"},
                    ]
                }
            ),
            runners=runners,
            registry=registry,
        )
        assert result.status is PipelineStatus.NOT_IMPLEMENTED
        assert result.metrics["completed"] == 1
        assert result.metrics["not_implemented"] == 1
        statuses = {c["pipeline"]: c["status"] for c in result.metrics["children"]}
        assert statuses == {
            "builtin.chat": "completed",
            "coder.tool-loop": "not_implemented",
        }
        assert chat.executions == 1  # the real worker really ran

    async def test_real_outcomes_outrank_the_stub_word_in_the_aggregate(
        self, ledger: LedgerStore
    ) -> None:
        """``needs_human`` > ``failed`` > ``not_implemented`` > ``completed``.

        A parked child outranks a recorded one (the operator's gate is the
        strongest need), and a failed child outranks it too (a real
        failure is the actionable signal; the stub word is the known
        structural gap) — but any stub child outranks ``completed``: a
        composition that recorded a delegation without executing it is
        never a success (#106).
        """
        from paa.pipelines.compose import default_host_runners

        registry = PipelineRegistry(local_dir=None)
        stub = default_host_runners(registry)["builtin.chat"]

        async def run_mixed(worker: ScriptedWorker) -> PipelineResult:
            _, result = await run_composition(
                ledger,
                _task(
                    {
                        "delegations": [
                            {"pipeline": "builtin.chat", "goal": "greet"},
                            {"pipeline": "coder.tool-loop", "goal": "fix"},
                        ]
                    }
                ),
                runners={"builtin.chat": stub, "coder.tool-loop": worker},
                registry=registry,
            )
            return result

        parked = await run_mixed(ScriptedWorker("parked", needs_human=True))
        assert parked.status is PipelineStatus.NEEDS_HUMAN
        assert parked.metrics["needs_human"] == 1
        assert parked.metrics["not_implemented"] == 1

        failed = await run_mixed(ScriptedWorker("boom", fail=True))
        assert failed.status is PipelineStatus.FAILED
        assert failed.metrics["failed"] == 1
        assert failed.metrics["not_implemented"] == 1

        green = await run_mixed(ScriptedWorker("done"))
        assert green.status is PipelineStatus.NOT_IMPLEMENTED
        assert green.metrics["completed"] == 1
        assert green.metrics["not_implemented"] == 1


# ---------------------------------------------------------------------------
# 5c. Guards before the ledger: a refused delegation spends nothing
# ---------------------------------------------------------------------------


class TestGuardsBeforeTheLedger:
    async def test_a_refused_delegation_halves_nothing(self, ledger: LedgerStore) -> None:
        """A delegation refused by a parameter guard spends no budget.

        The canonical-JSON serialisability guard is a parameter guard like
        the cycle and budget ones — it runs before the halving and the
        sub-run decrement, so a call refused with no journal row leaves
        the wallet and the count exactly as it found them, and the next
        valid delegation halves the FULL wallet (500 of 1000, not 250 of
        an already-halved rest).
        """
        from paa.pipelines.compose import _CompositionState

        seen: list[ChildRun] = []

        async def recording(run: ChildRun) -> PipelineResult:
            seen.append(run)
            return PipelineResult(status=PipelineStatus.COMPLETED, summary="ok")

        state = _CompositionState(
            journal=CallJournal(ledger, uuid.uuid4()),
            registry=PipelineRegistry(local_dir=None),
            runners={"builtin.chat": recording},
        )
        composer = SubRunComposer(
            state,
            name="builtin.manager",
            stack=("builtin.manager",),
            limits=RunLimits(max_tokens=1000, max_sub_runs=4),
            sub_runs_left=4,
        )
        with pytest.raises(InvalidCallParamsError, match="canonical-JSON"):
            # A bare ``object()`` is not JSON-serialisable under any
            # fallback the ledger's canonical_json carries.
            await composer.run_child("builtin.chat", {"goal": object()})
        # The refused call never reached a runner and never journalled a
        # row; the wallet never halved.
        assert seen == []
        await composer.run_child("builtin.chat", {"goal": "valid"})
        assert seen[0].limits.max_tokens == 500


# ---------------------------------------------------------------------------
# 5d. The delegation fan-out (#405): concurrent, bounded, unchanged budgets
# ---------------------------------------------------------------------------


class TestDelegationFanOut:
    """The manager's delegations run concurrently without moving the
    composer's arithmetic, its guards or its journal contract.

    The fan-out is the manager's alone: ``run_child`` is untouched, and
    everything it owns still holds because its guards, halving and seq
    assignment run synchronously before its first ``await`` — so tasks
    launched in delegation order spend the wallet in that order, and
    each child's grant is the grant the sequential loop computed. What
    concurrency may reorder (completion order) is exactly what the
    journal identifies by seq and the fold reads order-free.
    """

    async def _drive(
        self,
        ledger: LedgerStore,
        runners: Mapping[str, Any],
        delegations: list[dict[str, Any]],
        *,
        limits: RunLimits | None = None,
    ) -> tuple[uuid.UUID, PipelineResult]:
        return await run_composition(
            ledger,
            _task({"delegations": delegations}),
            runners=runners,
            registry=PipelineRegistry(local_dir=None),
            limits=limits,
        )

    async def test_slow_delegations_overlap_and_beat_the_sequential_clock(
        self, ledger: LedgerStore
    ) -> None:
        """Two slow children are in flight together, not one after another.

        The in-flight counter is the proof that does not depend on a
        scheduler's timing: the second child enters while the first is
        still parked inside its sleep. The wall-clock bound is the
        human-facing half — the sequential loop could not finish two
        0.1 s children in under 0.18 s — and the PROPOSED rows keep the
        operator's order while the children complete concurrently.
        """
        in_flight = {"now": 0, "peak": 0}

        async def tracking(run: ChildRun) -> PipelineResult:
            in_flight["now"] += 1
            in_flight["peak"] = max(in_flight["peak"], in_flight["now"])
            await asyncio.sleep(0.1)
            in_flight["now"] -= 1
            return PipelineResult(
                status=PipelineStatus.COMPLETED, summary=f"{run.name} done"
            )

        delegations = [
            {"pipeline": "builtin.chat", "goal": "greet"},
            {"pipeline": "coder.tool-loop", "goal": "fix"},
        ]
        loop = asyncio.get_running_loop()
        started = loop.time()
        run_id, result = await self._drive(
            ledger,
            {"builtin.chat": tracking, "coder.tool-loop": tracking},
            delegations,
        )
        elapsed = loop.time() - started
        assert result.status is PipelineStatus.COMPLETED
        assert result.metrics["completed"] == 2
        assert in_flight["peak"] == 2  # they genuinely overlapped
        assert elapsed < 2 * 0.1 - 0.02  # and beat the sequential floor
        rows = await ledger.read_correlation(run_id)
        proposed = [e for e in rows if e.event_type.value == "PIPELINE_CALL_PROPOSED"]
        assert [e.payload["seq"] for e in proposed] == [1, 2]

    async def test_the_wallet_is_spent_in_launch_order_not_completion_order(
        self, ledger: LedgerStore
    ) -> None:
        """Each child's grant is the grant the sequential loop computed.

        The first child parks 0.09 s inside its runner while the second
        sleeps only 0.05 s, so the second completes first — completion is
        the reverse of delegation order — and the halvings still land
        1000 -> 500 -> 250, exactly what a sequential ``SubRunComposer``
        spends on the same two calls: the grant arithmetic runs at launch,
        before the first ``await``, so out-of-order completion cannot move
        it. The gate (test below) re-proves the arithmetic when a slot is
        held back, so ordering under concurrency and ordering under gating
        are both pinned.
        """
        seen: list[ChildRun] = []
        finished: list[str] = []

        async def slow_first(run: ChildRun) -> PipelineResult:
            seen.append(run)
            await asyncio.sleep(0.09)
            finished.append(run.name)
            return PipelineResult(status=PipelineStatus.COMPLETED, summary="done")

        async def quick_second(run: ChildRun) -> PipelineResult:
            seen.append(run)
            await asyncio.sleep(0.05)
            finished.append(run.name)
            return PipelineResult(status=PipelineStatus.COMPLETED, summary="done")

        run_id, result = await self._drive(
            ledger,
            {"builtin.chat": slow_first, "coder.tool-loop": quick_second},
            [
                {"pipeline": "builtin.chat", "goal": "slow one"},
                {"pipeline": "coder.tool-loop", "goal": "quick two"},
            ],
            limits=RunLimits(max_tokens=1000, max_wall_s=60, max_calls=100, max_sub_runs=2),
        )
        assert result.status is PipelineStatus.COMPLETED
        assert [run.limits.max_tokens for run in seen] == [500, 250]
        # The completion order is genuinely reversed (the slower first
        # child finished second); the journal's PROPOSED rows still name
        # the operator's order.
        assert finished == ["coder.tool-loop", "builtin.chat"]
        rows = await ledger.read_correlation(run_id)
        proposed = [e for e in rows if e.event_type.value == "PIPELINE_CALL_PROPOSED"]
        assert [e.payload["seq"] for e in proposed] == [1, 2]

        # The sequential reference: the same wallet, spent call by call.
        from paa.pipelines.compose import _CompositionState

        reference: list[ChildRun] = []

        async def recording(run: ChildRun) -> PipelineResult:
            reference.append(run)
            return PipelineResult(status=PipelineStatus.COMPLETED, summary="done")

        composer = SubRunComposer(
            _CompositionState(
                journal=CallJournal(ledger, uuid.uuid4()),
                registry=PipelineRegistry(local_dir=None),
                runners={"builtin.chat": recording},
            ),
            name="builtin.manager",
            stack=("builtin.manager",),
            limits=RunLimits(max_tokens=1000, max_sub_runs=2),
            sub_runs_left=2,
        )
        await composer.run_child("builtin.chat", {"goal": "a"})
        await composer.run_child("builtin.chat", {"goal": "b"})
        assert [run.limits.max_tokens for run in reference] == [
            run.limits.max_tokens for run in seen
        ]

    async def test_the_semaphore_bounds_in_flight_delegations(
        self, ledger: LedgerStore, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """One slot: the delegations serialise through the gate, in order.

        The cap is patched to one (the un-patched default is four, and the
        manager's own manifest allows two delegations, so the gate only
        binds in this pinned shape). The run still completes both
        children — the gate bounds breadth, never outcome — and no child
        is ever in flight beside another.
        """
        from paa.pipelines import compose as compose_module

        monkeypatch.setattr(compose_module, "MAX_DELEGATION_CONCURRENCY", 1)
        in_flight = {"now": 0, "peak": 0}
        seen: list[ChildRun] = []

        async def tracking(run: ChildRun) -> PipelineResult:
            seen.append(run)
            in_flight["now"] += 1
            in_flight["peak"] = max(in_flight["peak"], in_flight["now"])
            await asyncio.sleep(0.03)
            in_flight["now"] -= 1
            return PipelineResult(
                status=PipelineStatus.COMPLETED, summary=f"{run.name} done"
            )

        _, result = await self._drive(
            ledger,
            {"builtin.chat": tracking, "coder.tool-loop": tracking},
            [
                {"pipeline": "builtin.chat", "goal": "greet"},
                {"pipeline": "coder.tool-loop", "goal": "fix"},
            ],
            limits=RunLimits(max_tokens=1000, max_wall_s=60, max_calls=100, max_sub_runs=2),
        )
        assert result.status is PipelineStatus.COMPLETED
        assert result.metrics["completed"] == 2
        assert in_flight["peak"] == 1  # the gate held them apart
        # Gated or not, the wallet is spent in launch order.
        assert [run.limits.max_tokens for run in seen] == [500, 250]

    async def test_the_aggregate_counts_each_childs_own_outcome(
        self, ledger: LedgerStore
    ) -> None:
        """A failing child surfaces its own failure; the sibling is unharmed.

        The first delegation fails late (after a 0.05 s sleep) so the
        second child completes first — the children list still reports
        delegation order, and the aggregate names the strongest need.
        """
        runner = _Runner()
        runner.add("builtin.chat", ScriptedWorker("child failed", fail=True, slow=True))
        runner.add("coder.tool-loop", ScriptedWorker(needs_human=True))
        _, result = await self._drive(
            ledger,
            runner.workers,
            [
                {"pipeline": "builtin.chat", "goal": "explode late"},
                {"pipeline": "coder.tool-loop", "goal": "park"},
            ],
        )
        assert result.status is PipelineStatus.NEEDS_HUMAN
        children = result.metrics["children"]
        assert [c["pipeline"] for c in children] == [
            "builtin.chat",
            "coder.tool-loop",
        ]
        assert children[0]["status"] == "failed"
        assert children[1]["status"] == "needs_human"
        assert result.metrics["failed"] == 1
        assert result.metrics["needs_human"] == 1

    async def test_a_refused_delegation_drains_then_raises(
        self, ledger: LedgerStore
    ) -> None:
        """The spent-count refusal arrives while a sibling is in flight.

        ``max_sub_runs=1``: the second delegation's prepare refuses
        immediately, but the first child is already executing — the
        drain-then-raise rule lets it finish and journal its COMPLETED
        row (no dangling PROPOSED), then the ``BudgetExceededError``
        propagates to the root exactly as the sequential loop propagated
        it, with the second child never proposed and never run.
        """
        runner = _Runner()
        slow = runner.add("builtin.chat", ScriptedWorker(slow=True))
        runner.add("coder.tool-loop", ScriptedWorker("never reached"))
        run_id = _task().correlation_id
        with pytest.raises(BudgetExceededError) as excinfo:
            await run_composition(
                ledger,
                PipelineTask(
                    correlation_id=run_id,
                    session_id=None,
                    goal="compose",
                    request={
                        "delegations": [
                            {"pipeline": "builtin.chat", "goal": "in flight"},
                            {"pipeline": "coder.tool-loop", "goal": "refused"},
                        ]
                    },
                ),
                runners=runner.workers,
                registry=PipelineRegistry(local_dir=None),
                limits=RunLimits(max_tokens=1000, max_wall_s=60, max_calls=100, max_sub_runs=1),
            )
        assert excinfo.value.budget_kind == "sub_run"
        # The in-flight sibling drained: it ran once and its row closed.
        assert slow.executions == 1
        fold = await read_call_journal(ledger, run_id)
        assert [(r.seq, r.outcome) for r in fold] == [(1, CallOutcome.COMPLETED)]
        # The refused sibling: no PROPOSED row, no execution, no row
        # left dangling by a cancellation wearing a refusal's clothes.
        rows = await ledger.read_correlation(run_id)
        assert not any(
            e.event_type.value == "PIPELINE_CALL_FAILED" for e in rows
        )

    async def test_a_control_error_mid_batch_drains_its_in_flight_sibling(
        self, ledger: LedgerStore
    ) -> None:
        """An execution-time control error propagates after the drain.

        The second delegation's runner raises the composition contract's
        own error (a nested cycle) while the first child is parked in
        its sleep. The first child still completes and journals its
        COMPLETED row — the batch drains, nothing dangles — and then the
        ``RecursionGuardError`` reaches the root and the run row fails.
        """
        async def cycling(run: ChildRun) -> PipelineResult:
            return await run.composer.run_child("builtin.manager", {"goal": "cycle"})

        runner = _Runner()
        slow = runner.add("builtin.chat", ScriptedWorker(slow=True))
        run_id = _task().correlation_id
        with pytest.raises(RecursionGuardError):
            await run_composition(
                ledger,
                PipelineTask(
                    correlation_id=run_id,
                    session_id=None,
                    goal="compose",
                    request={
                        "delegations": [
                            {"pipeline": "builtin.chat", "goal": "in flight"},
                            {"pipeline": "coder.tool-loop", "goal": "cycle"},
                        ]
                    },
                ),
                runners={**runner.workers, "coder.tool-loop": cycling},
                registry=PipelineRegistry(local_dir=None),
            )
        # The in-flight sibling drained to a closed row before the raise.
        assert slow.executions == 1
        fold = await read_call_journal(ledger, run_id)
        by_seq = {r.seq: r.outcome for r in fold}
        assert by_seq[1] is CallOutcome.COMPLETED
        assert by_seq[2] is CallOutcome.FAILED
        rows = await ledger.read_correlation(run_id)
        assert any(e.event_type.value == "PIPELINE_RUN_FAILED" for e in rows)


# ---------------------------------------------------------------------------
# 6. Replay: serve with zero re-execution, diverge on change
# ---------------------------------------------------------------------------


class TestReplay:
    async def test_replay_serves_recorded_results_with_zero_reexecution(
        self, ledger: LedgerStore
    ) -> None:
        runner = _Runner()
        runner.add("builtin.chat", ScriptedWorker("served chat"))
        runner.add("coder.tool-loop", ScriptedWorker("served coder"))
        request = {
            "delegations": [
                {"pipeline": "builtin.chat", "goal": "greet"},
                {"pipeline": "coder.tool-loop", "goal": "fix"},
            ]
        }
        run_id, first = await run_composition(
            ledger, _task(request), runners=runner.workers,
            registry=PipelineRegistry(local_dir=None),
        )
        assert first.status is PipelineStatus.COMPLETED

        fresh = _Runner()
        fresh.add("builtin.chat", ScriptedWorker("would re-execute"))
        fresh.add("coder.tool-loop", ScriptedWorker("would re-execute"))
        replay_task = PipelineTask(correlation_id=run_id, session_id=None, goal="compose")
        replay_task.request.update(request)
        _, second = await run_composition(
            ledger,
            replay_task,
            runners=fresh.workers,
            registry=PipelineRegistry(local_dir=None),
            replay=await ReplayView.load(ledger, run_id),
        )
        assert second.status is PipelineStatus.COMPLETED
        assert second.metrics == first.metrics
        assert all(w.executions == 0 for w in fresh.workers.values())
        # No new call rows on the lineage: the served run appended nothing.
        fold_after_first = await read_call_journal(ledger, run_id)
        rows_after_second = await ledger.read_correlation(run_id)
        call_rows = [
            e
            for e in rows_after_second
            if e.event_type.value.startswith("PIPELINE_CALL_")
        ]
        assert len(call_rows) == 2 * len(fold_after_first)

    async def test_replay_serves_a_recorded_stub_result_without_reexecution(
        self, ledger: LedgerStore
    ) -> None:
        """A re-run of a stub-decomposition lineage is served, not re-run.

        The recorded child result carries the host-only ``not_implemented``
        status (#106); the re-run must serve exactly that word — the
        replay fold resolves it rather than degrading it — and the runner
        table handed the re-run is never called: a runner that would
        explode proves the serve path by not exploding.
        """
        from paa.pipelines.compose import default_host_runners

        registry = PipelineRegistry(local_dir=None)
        request = {"delegations": [{"pipeline": "builtin.chat", "goal": "greet"}]}
        run_id, first = await run_composition(
            ledger,
            _task(request),
            runners=default_host_runners(registry),
            registry=registry,
        )
        assert first.status is PipelineStatus.NOT_IMPLEMENTED

        async def exploding(run: ChildRun) -> PipelineResult:
            raise AssertionError("the replay must serve, never re-execute")

        replay_task = PipelineTask(correlation_id=run_id, session_id=None, goal="compose")
        replay_task.request.update(request)
        _, second = await run_composition(
            ledger,
            replay_task,
            runners={"builtin.chat": exploding},
            registry=registry,
            replay=await ReplayView.load(ledger, run_id),
        )
        assert second.status is PipelineStatus.NOT_IMPLEMENTED
        assert second.metrics == first.metrics
        child = second.metrics["children"][0]
        assert child["status"] == "not_implemented"
        assert child["summary"].startswith("delegation recorded, not executed")

    async def test_changed_call_diverges_the_run(self, ledger: LedgerStore) -> None:
        runner = _Runner()
        runner.add("builtin.chat", ScriptedWorker("first"))
        request = {"delegations": [{"pipeline": "builtin.chat", "goal": "original"}]}
        run_id, _ = await run_composition(
            ledger, _task(request), runners=runner.workers,
            registry=PipelineRegistry(local_dir=None),
        )
        changed = PipelineTask(correlation_id=run_id, session_id=None, goal="compose")
        changed.request.update(
            {"delegations": [{"pipeline": "builtin.chat", "goal": "rewritten"}]}
        )
        fresh = _Runner()
        fresh.add("builtin.chat", ScriptedWorker("never reached"))
        with pytest.raises(PipelineDivergedError):
            await run_composition(
                ledger,
                changed,
                runners=fresh.workers,
                registry=PipelineRegistry(local_dir=None),
                replay=await ReplayView.load(ledger, run_id),
            )
        assert all(w.executions == 0 for w in fresh.workers.values())
        rows = await ledger.read_correlation(run_id)
        assert any(e.event_type.value == "PIPELINE_RUN_DIVERGED" for e in rows)

    async def test_a_served_subtree_does_not_shift_a_sibling_seq(
        self, ledger: LedgerStore
    ) -> None:
        """Per-frame seq namespaces: a SERVEd composing child cannot shift
        its sibling's replay alignment.

        The manager delegates to a composing ``middle``, then to ``chat``.
        The first run records middle at seq 1 (the root frame's first
        call), the nested grandchild at seq 4 (the middle frame's own
        namespace: base 1 x radix 3 + local 1), and chat at seq 2 — the
        sibling is numbered by the ROOT's frame, not by global call
        order. On the re-run, middle is SERVEd at seq 1 and its subtree
        never runs, so seq 4 is never issued — and chat still aligns at
        seq 2, because 2 is chat's number in the root frame's namespace
        either way. Under a single global counter this exact shape
        diverged an unchanged call: the served subtree skipped its nested
        seq, and the sibling was proposed at the grandchild's recorded
        seq.
        """
        from paa.pipelines import registry as registry_module

        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setattr(
            registry_module,
            "BUILTIN_DECLARATIONS",
            {
                **registry_module.BUILTIN_DECLARATIONS,
                "builtin.middle": _declaration(
                    "builtin.middle", limits=RunLimits(max_sub_runs=2)
                ),
                "builtin.grandchild": _declaration("builtin.grandchild"),
            },
        )
        try:
            grandchild = ScriptedWorker("grandchild done")
            middle_runs = 0

            async def middle_runner(run: ChildRun) -> PipelineResult:
                nonlocal middle_runs
                middle_runs += 1
                return await run.composer.run_child("builtin.grandchild", {"goal": "deep"})

            chat = ScriptedWorker("chat done")
            runners: dict[str, Any] = {
                "builtin.middle": middle_runner,
                "builtin.grandchild": grandchild,
                "builtin.chat": chat,
            }
            request = {
                "delegations": [
                    {"pipeline": "builtin.middle", "goal": "compose"},
                    {"pipeline": "builtin.chat", "goal": "sibling"},
                ]
            }
            run_id, first = await run_composition(
                ledger, _task(request), runners=runners,
                registry=PipelineRegistry(local_dir=None),
            )
            assert first.status is PipelineStatus.COMPLETED
            # The first run's PROPOSED rows: middle (the root frame's
            # local 1) and chat (the root frame's local 2) both land in
            # the fan-out's launch loop (#405), and only then does
            # middle's nested grandchild land (the middle frame's local 1,
            # proposed while middle executes). Root radix is 3 (the
            # manager's max_sub_runs 2 + 1), so the grandchild lands at
            # 1*3+1 = 4 and the recorded seqs are {1, 2, 4} — the nested
            # call did NOT consume the sibling's slot. The sibling's row
            # now precedes the subtree's (the sequential loop proposed
            # chat only after middle completed, ordering the rows
            # [1, 4, 2]); the seqs themselves — the namespace invariant
            # this test exists for — are the same either way.
            rows = await ledger.read_correlation(run_id)
            proposed = [
                e for e in rows if e.event_type.value == "PIPELINE_CALL_PROPOSED"
            ]
            assert [e.payload["seq"] for e in proposed] == [1, 2, 4]
            assert sorted(e.payload["seq"] for e in proposed) == [1, 2, 4]

            # The re-run over the SAME lineage: middle is SERVEd at seq 1
            # with zero re-execution, its nested grandchild never runs,
            # and chat is SERVEd at its own recorded seq 2 — no
            # divergence, no new call rows.
            fresh_grandchild = ScriptedWorker("would re-execute")
            fresh_middle_runs = 0

            async def fresh_middle(run: ChildRun) -> PipelineResult:
                nonlocal fresh_middle_runs
                fresh_middle_runs += 1
                return await run.composer.run_child("builtin.grandchild", {"goal": "deep"})

            fresh_chat = ScriptedWorker("would re-execute")
            fresh_runners: dict[str, Any] = {
                "builtin.middle": fresh_middle,
                "builtin.grandchild": fresh_grandchild,
                "builtin.chat": fresh_chat,
            }
            replay_task = PipelineTask(correlation_id=run_id, session_id=None, goal="compose")
            replay_task.request.update(request)
            _, second = await run_composition(
                ledger,
                replay_task,
                runners=fresh_runners,
                registry=PipelineRegistry(local_dir=None),
                replay=await ReplayView.load(ledger, run_id),
            )
            assert second.status is PipelineStatus.COMPLETED
            assert middle_runs == 1  # only the first run ever executed it
            assert fresh_middle_runs == 0 and fresh_grandchild.executions == 0
            assert fresh_chat.executions == 0
            rows_after = await ledger.read_correlation(run_id)
            assert not any(
                e.event_type.value == "PIPELINE_RUN_DIVERGED" for e in rows_after
            )
            call_rows = [
                e
                for e in rows_after
                if e.event_type.value.startswith("PIPELINE_CALL_")
            ]
            assert len(call_rows) == 2 * len(proposed)
        finally:
            monkeypatch.undo()


# ---------------------------------------------------------------------------
# 7. Journal row shapes (v=1, method="sub_run")
# ---------------------------------------------------------------------------


class TestJournalRows:
    async def test_proposed_and_completed_shapes(self, ledger: LedgerStore) -> None:
        import hashlib

        from paa.ledger.events import canonical_json

        runner = _Runner()
        runner.add("builtin.chat", ScriptedWorker("shaped"))
        params = {"pipeline": "builtin.chat", "task_input": {"goal": "shape me"}}
        run_id, _ = await run_composition(
            ledger,
            _task({"delegations": [{"pipeline": "builtin.chat", "goal": "shape me"}]}),
            runners=runner.workers,
            registry=PipelineRegistry(local_dir=None),
        )
        rows = await ledger.read_correlation(run_id)
        proposed = [
            e for e in rows if e.event_type.value == "PIPELINE_CALL_PROPOSED"
        ]
        completed = [
            e for e in rows if e.event_type.value == "PIPELINE_CALL_COMPLETED"
        ]
        assert len(proposed) == 1 and len(completed) == 1
        p = proposed[0].payload
        assert p["v"] == 1
        assert p["seq"] == 1
        assert p["method"] == "sub_run"
        assert p["run_id"] == str(run_id)
        # Params never enter the payload: only the sha and the shape.
        assert "params" not in p
        assert p["params_sha256"] == hashlib.sha256(
            canonical_json(params).encode("utf-8")
        ).hexdigest()
        # The shape renders the goal only as length+hash, never as text —
        # the key name appears, its value does not.
        assert f"{params['task_input']['goal']}" not in str(p["params_shape"])
        c = completed[0].payload
        assert c["v"] == 1
        assert c["seq"] == 1
        assert c["method"] == "sub_run"
        # The attestation is over the stored canonical text, exactly as
        # the row wrote it (canonical_json of the child result).
        assert c["result_sha256"] == hashlib.sha256(
            c["result_json"].encode("utf-8")
        ).hexdigest()
        assert c["result_json"] == canonical_json(
            {
                "status": "completed",
                "summary": "shaped",
                "metrics": {"worker": "builtin.chat", "depth": 2},
                "artifacts": [],
            }
        )
        served = __import__("json").loads(c["result_json"])
        assert served["status"] == "completed"
        assert served["summary"] == "shaped"

    async def test_failed_row_never_attests_a_result(self, ledger: LedgerStore) -> None:
        """A control error mid-composition closes the row without a result."""

        async def cycling(run: ChildRun) -> PipelineResult:
            return await run.composer.run_child("builtin.manager", {"goal": "cycle"})

        runner = _Runner()
        runner.add("builtin.chat", cycling)
        run_id = _task().correlation_id
        with pytest.raises(RecursionGuardError):
            await run_composition(
                ledger,
                PipelineTask(
                    correlation_id=run_id,
                    session_id=None,
                    goal="compose",
                    request={"delegations": [{"pipeline": "builtin.chat", "goal": "g"}]},
                ),
                runners=runner.workers,
                registry=PipelineRegistry(local_dir=None),
            )
        rows = await ledger.read_correlation(run_id)
        failed = [e for e in rows if e.event_type.value == "PIPELINE_CALL_FAILED"]
        assert len(failed) == 1
        f = failed[0].payload
        assert f["v"] == 1
        assert f["method"] == "sub_run"
        assert "result_json" not in f
        assert "result_sha256" not in f
        assert "cycle" in f["reason"]


# ---------------------------------------------------------------------------
# 8. The goal contract's drift pin (#139): stated shape == enforced shape
# ---------------------------------------------------------------------------


class TestGoalContractDriftPin:
    def test_the_goal_contract_matches_the_decomposition_validator(self) -> None:
        """The grammar the doors render is the grammar the manager enforces.

        ``builtin.manager``'s ``goal_contract`` (``slots.py``) states the
        operator-facing grammar — shape plus a runnable example — and the
        doors' refusals interpolate it; ``_delegations_of`` is the
        behavioural half. This pin keeps the two one fact, mechanically:
        the example is extracted from the contract itself, parsed as JSON
        and run through the real validator (a refusal fails the pin), then
        the shape half's quoted field names are asserted to equal the
        enforced set — the top-level key the parse proved the model reads
        plus the keys it normalizes every entry to — so a rename on either
        side (validator field or contract text) fails here, and the
        contract cannot silently lie (#139).
        """
        import re

        from paa.pipelines.compose import _delegations_of

        declaration = declaration_for("builtin.manager")
        assert declaration is not None
        contract = declaration.goal_contract
        assert contract is not None
        shape, sep, example_text = contract.partition("(example: ")
        assert sep and example_text.endswith(")")
        example: Mapping[str, Any] = json.loads(example_text[:-1])

        parsed = _delegations_of(example)
        assert isinstance(parsed, list)  # a refusal (a str) fails the pin
        entries: list[Mapping[str, Any]] = example["delegations"]
        # The example half is genuinely runnable: the validator returns
        # exactly the example's entries, the optional ``input`` defaulted.
        assert parsed == [{**entry, "input": {}} for entry in entries]
        # The shape half documents exactly the field names the model enforces.
        documented = set(re.findall(r'"(\w+)"', shape))
        enforced = set(example) | set(parsed[0])
        assert documented == enforced
