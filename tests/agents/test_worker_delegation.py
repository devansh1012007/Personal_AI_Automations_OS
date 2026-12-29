"""The worker's delegation producer — the pipeline's one honest delegating caller.

Issue #402: :meth:`Agent.delegate` was the only entry to
``ChiefOrchestrator.mediate_delegation`` and no production code called it —
only tests did. ``WorkerCell`` held ``can_delegate = True`` (the only shipped
agent to) and its ``handle`` never once delegated, so the dispatcher, the
subagent registry, the ``BudgetLedger`` and the ``DelegationGraph`` were
unreachable from any wired run.

This file pins the producer from three sides, in the order a reader cares:

* the **call shape** — a step declaring ``subtasks`` routes each one through
  ``Agent.delegate`` with the declared target and goal, before the step's own
  sandbox command, and the context handed over is the worker's own (the
  mediator mints the child, occupying the depth the worker's ``child()``
  would);
* the **refusals** — a subtask that is unresolvable, refused by the mediator's
  guards, or failed by its child is *this step's* named failure, with the
  child's own error record riding verbatim under ``child_error``; a malformed
  declaration fails the step rather than being silently dropped, and the
  sandbox never runs for a step whose declared work was refused;
* the **mediated path itself** — through a real ``ChiefOrchestrator`` with a
  real ledger: the manifest dispatch (``SUBAGENT_DISPATCH_ASSIGNED``), the
  grant's ``BudgetLedger`` reservation and settle, and the depth and cycle
  guards, exactly as a wired run now reaches them.
"""

from __future__ import annotations

import uuid
from typing import Any

from paa.agents.base import Agent, AgentContext, AgentMessage, AgentResult, MessageType
from paa.agents.orchestrator import ChiefOrchestrator, TaskRequest
from paa.agents.reasoning import CriticReviewer, StrategicPlanner, WorkerCell
from paa.agents.specialists.coding import CodingSpecialist
from paa.core.types import AgentRole, ComplexityModality, PermissionMode
from paa.ledger.mandate import Mandate, MandateBasis, PolicyVersion, RequesterAsserted, Scope
from paa.ledger.replay import TaskPhase
from paa.ledger.store import LedgerStore
from paa.sandbox.dryrun_backend import DryRunSandbox


def _ctx(
    modality: ComplexityModality = ComplexityModality.COMPLEX,
    *,
    recursion_depth: int = 0,
    correlation_id: uuid.UUID | None = None,
) -> AgentContext:
    return AgentContext(
        correlation_id=correlation_id or uuid.uuid4(),
        modality=modality,
        permission_mode=PermissionMode.AUTO,
        recursion_depth=recursion_depth,
    )


def _msg(step: dict[str, Any], index: int = 0) -> AgentMessage:
    return AgentMessage(
        task_id=uuid.uuid4(),
        correlation_id=uuid.uuid4(),
        sender="test",
        recipient="worker",
        intent=MessageType.EXECUTION_REQUEST,
        payload={"step": step, "index": index},
    )


class _RecordingMediator:
    """A mediator-shaped stand-in that records every delegation it mediated.

    Satisfies :class:`~paa.agents.base.OrchestratorLike` — the one method an
    agent may ask of the orchestrator — so the worker under test runs with
    its real base class and its real ``delegate`` door, and the test sees
    exactly what the door was asked: sender, target, intent, payload, ctx.
    """

    def __init__(
        self,
        answer: AgentResult[Any] | None = None,
        events: list[str] | None = None,
    ) -> None:
        self.answer = answer or AgentResult.success({"delegated": True})
        self.mediations: list[dict[str, Any]] = []
        self._events = events

    async def mediate_delegation(
        self,
        *,
        sender: str,
        target: str,
        intent: MessageType,
        payload: dict[str, Any],
        ctx: AgentContext,
    ) -> AgentResult[Any]:
        self.mediations.append(
            {
                "sender": sender,
                "target": target,
                "intent": intent,
                "payload": dict(payload),
                "ctx": ctx,
            }
        )
        if self._events is not None:
            self._events.append("delegate")
        return self.answer


class _OrderSandbox(DryRunSandbox):
    """A dry-run sandbox that timestamps its own run into a shared event log."""

    def __init__(self, events: list[str]) -> None:
        super().__init__()
        self._events = events

    async def run(self, spec: Any) -> Any:
        self._events.append("sandbox")
        return await super().run(spec)


def _scope(budget: int | None = 5) -> Scope:
    # The delegated authority expressed and covering the shipped manifests'
    # own capabilities (the dispatcher's scope gate): "refactor" fits the
    # coding specialist's required set and its manifest row alike.
    return Scope(
        budget=budget,
        delegated_write_domains=["workspace"],
        allowed_capabilities=["refactor", "test-fix", "research"],
        resume_policy="park",
    )


def _delegating_scope(budget: int = 5) -> Scope:
    """The same grant, affirmatively allowing a second delegation level.

    The end-to-end path runs the worker at depth 1 (the execute stage
    invokes it on ``agent_ctx.child()``), so its declared subtask's child
    runs at depth 2: the dispatch gate's master switch (``spawn_children``)
    must be on or the child is refused — a grant that did not
    affirmatively allow a second level does not beget one.
    """
    return Scope(
        budget=budget,
        delegated_write_domains=["workspace"],
        allowed_capabilities=["refactor", "test-fix", "research"],
        resume_policy="park",
        spawn_children=True,
    )


def _mandate(scope: Scope) -> Mandate:
    return Mandate(
        requester_asserted=RequesterAsserted(kind="cli", id="test"),
        basis=MandateBasis.EXPLICIT,
        policy_version=PolicyVersion(sha256="0" * 64, label="auto"),
        scope=scope,
    )


async def _mediated_worker(
    ledger: LedgerStore, *, budget: int | None = 5
) -> tuple[ChiefOrchestrator, WorkerCell, DryRunSandbox, uuid.UUID]:
    """A real orchestrator wiring a real worker and the coding specialist.

    The worker is the instance the orchestrator registered — the one whose
    ``_orchestrator`` seam ``Agent.delegate`` speaks through — and the
    lineage carries a budgeted mandate so the dispatched children reserve
    and settle against the grant's ``BudgetLedger``.
    """
    dry = DryRunSandbox()
    worker = WorkerCell(sandbox=dry)
    orchestrator = ChiefOrchestrator(
        ledger,
        worker=worker,
        coding=CodingSpecialist(),
        permission_mode=PermissionMode.AUTO,
    )
    request = TaskRequest(goal="delegate the subtask")
    request.mandate = _mandate(_scope(budget))
    correlation_id = await orchestrator.submit(request)
    return orchestrator, worker, dry, correlation_id


class TestTheProducerCallShape:
    """A declared subtask rides ``Agent.delegate`` with the declared target+goal."""

    async def test_a_subtask_is_delegated_to_the_agent_it_names_with_its_goal(
        self,
    ) -> None:
        mediator = _RecordingMediator()
        worker = WorkerCell(sandbox=DryRunSandbox(), orchestrator=mediator)
        ctx = _ctx()

        result = await worker.run(
            _msg(
                {
                    "action": "tidy the module",
                    "command": ["python3", "-c", "pass"],
                    "subtasks": [{"agent": "coding", "goal": "refactor the module"}],
                }
            ),
            ctx,
        )

        assert result.ok, result
        assert len(mediator.mediations) == 1
        call = mediator.mediations[0]
        assert call["sender"] == "worker", "the delegation is the worker's own"
        assert call["target"] == "coding"
        assert call["intent"] is MessageType.DELEGATION
        # The subtask is the work order: its goal rides verbatim, and the
        # extra keys a declaration carries ride with it, like the planner's
        # step passthrough.
        assert call["payload"]["goal"] == "refactor the module"
        assert call["payload"]["agent"] == "coding"
        # The receipt the step's own telemetry merges: one delegation ran.
        assert result.telemetry["delegated_subtasks"] == 1

    async def test_two_subtasks_delegate_in_declaration_order(self) -> None:
        mediator = _RecordingMediator()
        worker = WorkerCell(sandbox=DryRunSandbox(), orchestrator=mediator)

        result = await worker.run(
            _msg(
                {
                    "action": "two-handed step",
                    "command": ["python3", "-c", "pass"],
                    "subtasks": [
                        {"agent": "coding", "goal": "first"},
                        {"agent": "critic", "goal": "second"},
                    ],
                }
            ),
            _ctx(),
        )

        assert result.ok, result
        assert [call["target"] for call in mediator.mediations] == ["coding", "critic"]
        assert [call["payload"]["goal"] for call in mediator.mediations] == ["first", "second"]
        assert result.telemetry["delegated_subtasks"] == 2

    async def test_the_worker_passes_the_mediator_its_own_context(self) -> None:
        """The mediator mints the child, not the worker.

        ``mediate_delegation`` derives ``ctx.child()`` itself, so a producer
        that pre-derived a child would hand the mediator a grandchild and
        the depth guard would refuse a legal delegation. The worker hands
        over the context it was invoked under, unmodified.
        """
        mediator = _RecordingMediator()
        worker = WorkerCell(sandbox=DryRunSandbox(), orchestrator=mediator)
        ctx = _ctx()

        await worker.run(
            _msg({"action": "a", "subtasks": [{"agent": "coding", "goal": "g"}]}), ctx
        )

        assert mediator.mediations[0]["ctx"] is ctx

    async def test_the_delegation_is_produced_before_the_step_s_own_command(self) -> None:
        events: list[str] = []
        # Both the mediator and the sandbox append to the same shared log,
        # so the ordering assertion is about real execution order, not
        # about which object was inspected first.
        mediator = _RecordingMediator(events=events)
        worker = WorkerCell(sandbox=_OrderSandbox(events), orchestrator=mediator)

        result = await worker.run(
            _msg(
                {
                    "action": "delegate then run",
                    "command": ["python3", "-c", "pass"],
                    "subtasks": [{"agent": "coding", "goal": "g"}],
                }
            ),
            _ctx(),
        )

        assert result.ok, result
        # The subtask refusal window is before any local work: a refused
        # delegation must not have spent a sandbox run.
        assert events == ["delegate", "sandbox"]

    async def test_the_step_s_own_command_still_runs_alongside_the_subtask(self) -> None:
        dry = DryRunSandbox()
        worker = WorkerCell(sandbox=dry, orchestrator=_RecordingMediator())

        result = await worker.run(
            _msg(
                {
                    "action": "run and delegate",
                    "command": ["python3", "-c", "print('step')"],
                    "subtasks": [{"agent": "coding", "goal": "g"}],
                }
            ),
            _ctx(),
        )

        assert result.ok, result
        assert len(dry.invocations) == 1, "the step's own command still runs"
        assert result.telemetry["delegated_subtasks"] == 1


class TestSubtasklessStepsAreUnchanged:
    """A step without ``subtasks`` behaves exactly as it always did.

    The byte-identity pin is this: a worker with **no orchestrator wired at
    all** — the shape every standalone and mis-wired construction has — runs
    a subtask-less step to the same success it always did. The producer's
    door is entered only by a declaration.
    """

    async def test_a_step_without_subtasks_never_enters_the_delegation_path(self) -> None:
        dry = DryRunSandbox()
        worker = WorkerCell(sandbox=dry)  # no orchestrator: delegate would raise

        result = await worker.run(
            _msg({"action": "plain", "command": ["python3", "-c", "pass"]}), _ctx()
        )

        assert result.ok, result
        assert "delegated_subtasks" not in result.telemetry
        assert len(dry.invocations) == 1

    async def test_an_empty_subtasks_list_is_no_declaration(self) -> None:
        dry = DryRunSandbox()
        worker = WorkerCell(sandbox=dry)

        result = await worker.run(
            _msg(
                {
                    "action": "plain",
                    "command": ["python3", "-c", "pass"],
                    "subtasks": [],
                }
            ),
            _ctx(),
        )

        assert result.ok, result
        assert "delegated_subtasks" not in result.telemetry

    async def test_an_explicit_none_is_no_declaration(self) -> None:
        """``None`` spelled out is the same as the key being absent.

        The absent key, ``None`` and ``[]`` are the only spellings that
        mean "no declaration"; everything else falsy is malformed (the
        refused-subtask suite below), so the honest-negative set is pinned
        on both sides of that line.
        """
        dry = DryRunSandbox()
        worker = WorkerCell(sandbox=dry)

        result = await worker.run(
            _msg(
                {
                    "action": "plain",
                    "command": ["python3", "-c", "pass"],
                    "subtasks": None,
                }
            ),
            _ctx(),
        )

        assert result.ok, result
        assert "delegated_subtasks" not in result.telemetry
        assert len(dry.invocations) == 1


class TestRefusedSubtasksAreTheStepFailure:
    """A refused or failed subtask is the step's own named failure."""

    async def test_no_orchestrator_wired_fails_the_step_by_name(self) -> None:
        """The guard's raise, converted to the step's failure.

        ``Agent.delegate`` raises instead of returning when the agent may
        not delegate at all; the worker fails the step naming the subtask,
        the guard's refusal riding verbatim under ``child_error``.
        """
        dry = DryRunSandbox()
        worker = WorkerCell(sandbox=dry)  # never registered: no mediator

        result = await worker.run(
            _msg(
                {
                    "action": "a",
                    "command": ["python3", "-c", "pass"],
                    "subtasks": [{"agent": "coding", "goal": "g"}],
                }
            ),
            _ctx(),
        )

        assert not result.ok
        error = result.error or {}
        assert error["error_type"] == "PaaError"
        assert error["step_index"] == 0
        assert error["subtask_index"] == 0
        assert error["subtask_agent"] == "coding"
        assert "no orchestrator" in str(error["child_error"]["message"])
        # The refused step never spent a sandbox run.
        assert dry.invocations == []

    async def test_a_worker_not_permitted_to_delegate_fails_the_step_by_name(self) -> None:
        """``can_delegate`` is honored: a non-delegating worker refuses its own subtask."""
        worker = WorkerCell(sandbox=DryRunSandbox(), orchestrator=_RecordingMediator())
        worker.can_delegate = False

        result = await worker.run(
            _msg({"action": "a", "subtasks": [{"agent": "coding", "goal": "g"}]}), _ctx()
        )

        assert not result.ok
        error = result.error or {}
        assert "not permitted to delegate" in str(error["child_error"]["message"])

    async def test_an_unresolvable_target_is_the_step_s_named_failure(self) -> None:
        mediator = _RecordingMediator(
            AgentResult.failure("no agent registered under 'ghost'")
        )
        dry = DryRunSandbox()
        worker = WorkerCell(sandbox=dry, orchestrator=mediator)

        result = await worker.run(
            _msg(
                {
                    "action": "a",
                    "command": ["python3", "-c", "pass"],
                    "subtasks": [{"agent": "ghost", "goal": "g"}],
                }
            ),
            _ctx(),
        )

        assert not result.ok
        error = result.error or {}
        assert error["subtask_agent"] == "ghost"
        assert error["child_error"]["message"] == "no agent registered under 'ghost'"
        assert dry.invocations == [], "a refused subtask never reaches the sandbox"

    async def test_a_failed_child_is_the_step_s_failure_never_swallowed(self) -> None:
        child_error = {"error_type": "PaaError", "message": "child exploded"}
        mediator = _RecordingMediator(AgentResult(error=child_error, ok=False))
        worker = WorkerCell(sandbox=DryRunSandbox(), orchestrator=mediator)

        result = await worker.run(
            _msg({"action": "a", "subtasks": [{"agent": "coding", "goal": "g"}]}), _ctx()
        )

        assert not result.ok
        error = result.error or {}
        assert error["child_error"] == child_error, "the child's record rides verbatim"

    async def test_malformed_declarations_fail_the_step_instead_of_dropping_work(self) -> None:
        """A subtask that cannot be routed is named, not silently skipped.

        A dropped subtask is delegated work that never happens — the exact
        silence issue #402 exists to remove — so every malformed shape fails
        the step, and none of them runs the sandbox on the way out. The
        falsy spellings are the shapes the old guard used to drop as "no
        declaration" (``""``, ``0``, ``False``, ``{}``): the step ran its
        sandbox command and the declared work never happened, so they sit
        in this matrix now, failing by name like the truthy non-lists.
        """
        bad_steps = [
            "coding",  # subtasks itself is not a list
            ["coding"],  # entry is not an object
            [{"goal": "g"}],  # no agent
            [{"agent": "  ", "goal": "g"}],  # blank agent
            [{"agent": "coding"}],  # no goal
            [{"agent": "coding", "goal": "  "}],  # blank goal
            [{"agent": "coding", "goal": 7}],  # goal is not a string
            "",  # falsy: an empty string is a malformed declaration, not an absence
            0,  # falsy: zero is likewise
            False,  # falsy: so is a bare false
            {},  # falsy: and an empty mapping
        ]
        for declared in bad_steps:
            dry = DryRunSandbox()
            worker = WorkerCell(sandbox=dry, orchestrator=_RecordingMediator())
            step: dict[str, Any] = {
                "action": "a",
                "command": ["python3", "-c", "pass"],
                "subtasks": declared,
            }

            result = await worker.run(_msg(step), _ctx())

            assert not result.ok, declared
            error = result.error or {}
            assert error["error_type"] == "PaaError"
            assert "malformed" in error["message"]
            assert dry.invocations == [], declared
            assert "subtask" in error, declared


class TestTheMediatedPathThroughARealOrchestrator:
    """The producer drives the real mediation machinery end to end."""

    async def test_a_declared_subtask_dispatches_under_the_grant_s_budget(
        self, ledger: LedgerStore
    ) -> None:
        """The centerpiece: the reservation, the dispatch, the child, the settle.

        The worker's one declared subtask travels the whole mediated path —
        graph admission, manifest dispatch (``SUBAGENT_DISPATCH_ASSIGNED``
        journaled), the grant's ``BudgetLedger`` reservation, the internal
        adapter running the coding specialist, and the settle — and the
        step still runs its own sandbox command to the same success it
        always had.
        """
        orchestrator, worker, dry, cid = await _mediated_worker(ledger, budget=5)

        result = await worker.run(
            _msg(
                {
                    "action": "tidy the module",
                    "command": ["python3", "-c", "pass"],
                    "subtasks": [{"agent": "coding", "goal": "refactor the module"}],
                }
            ),
            _ctx(correlation_id=cid),
        )

        assert result.ok, result
        assert result.telemetry["delegated_subtasks"] == 1
        assert len(dry.invocations) == 1, "the step's own command still ran"
        # The dispatch machinery ran for the child, journalled by the
        # mediator as it always is.
        kinds = await ledger.read_correlation_event_types(cid)
        assert "SUBAGENT_DISPATCH_ASSIGNED" in {kind.value for kind in kinds}
        # The grant's step budget was reserved and settled: the coding
        # specialist reports no token usage on this seam, so the settle
        # charges the unknown-usage rule — the reservation is the charge.
        budget_ledger = orchestrator._budget_ledgers[cid]
        rows = budget_ledger.invocations
        assert len(rows) == 1
        assert rows[0].status == "reconciled"
        assert rows[0].reserved_steps == 1
        assert budget_ledger.committed == 1

    async def test_a_grant_too_small_for_the_subtasks_fails_the_overflow_by_name(
        self, ledger: LedgerStore
    ) -> None:
        """Two subtasks against a one-step grant: the second is refused, named.

        The first subtask's dispatch consumes the grant's last step; the
        second reservation does not fit and the dispatcher refuses it, and
        the refusal surfaces as *this step's* failure naming subtask 1 —
        never a silent skip of the overflow work.
        """
        orchestrator, worker, dry, cid = await _mediated_worker(ledger, budget=1)

        result = await worker.run(
            _msg(
                {
                    "action": "two subtasks, one step of grant",
                    "command": ["python3", "-c", "pass"],
                    "subtasks": [
                        {"agent": "coding", "goal": "first"},
                        {"agent": "coding", "goal": "second"},
                    ],
                }
            ),
            _ctx(correlation_id=cid),
        )

        assert not result.ok
        error = result.error or {}
        assert error["subtask_index"] == 1, "the overflow subtask is the named failure"
        assert error["subtask_agent"] == "coding"
        assert error["child_error"]["reason"] == "BUDGET_EXCEEDED"
        # The first subtask ran and settled against the grant before the
        # overflow was refused.
        assert orchestrator._budget_ledgers[cid].committed == 1
        # The step failed: its own sandbox command never ran.
        assert dry.invocations == []

    async def test_the_depth_guard_refuses_the_delegation_at_the_staged_depth(
        self, ledger: LedgerStore
    ) -> None:
        """STANDARD's ceiling of 1 refuses the worker's child at the staged depth.

        The execute stage invokes the worker on ``agent_ctx.child()`` —
        depth 1 — so a subtask it delegates would run at depth 2, past the
        STANDARD ceiling of 1. The refusal is the step's named failure with
        the depth guard's own record riding verbatim, and the sandbox never
        runs for a step whose declared work was refused.
        """
        _, worker, dry, cid = await _mediated_worker(ledger)

        result = await worker.run(
            _msg(
                {
                    "action": "a",
                    "command": ["python3", "-c", "pass"],
                    "subtasks": [{"agent": "coding", "goal": "g"}],
                }
            ),
            _ctx(ComplexityModality.STANDARD, recursion_depth=1, correlation_id=cid),
        )

        assert not result.ok
        error = result.error or {}
        child = error["child_error"]
        assert child["error_type"] == "RecursionGuardError"
        assert child["depth"] == 2
        assert child["ceiling"] == 1
        assert not child.get("cycle"), "the depth guard fired, not the cycle guard"
        assert dry.invocations == [], "the refused step never reached the sandbox"

    async def test_a_subtask_targeting_the_worker_itself_is_the_cycle_guard(
        self, ledger: LedgerStore
    ) -> None:
        """worker→worker is a cycle of length one: refused, journalled, the step's failure."""
        _, worker, dry, cid = await _mediated_worker(ledger)

        result = await worker.run(
            _msg(
                {
                    "action": "a",
                    "command": ["python3", "-c", "pass"],
                    "subtasks": [{"agent": "worker", "goal": "g"}],
                }
            ),
            _ctx(correlation_id=cid),
        )

        assert not result.ok
        error = result.error or {}
        child = error["child_error"]
        assert child["error_type"] == "RecursionGuardError"
        assert child["cycle"] == ["worker", "worker"]
        # ADR-0041: the mediated refusal emits the resumable rollback event
        # before returning the failure — ledger before side effect.
        kinds = await ledger.read_correlation_event_types(cid)
        assert "STATE_ROLLBACK_TRIGGERED" in {kind.value for kind in kinds}
        assert dry.invocations == [], "the refused step never reached the sandbox"


class _ScriptedPlanModel:
    """A ``ModelLike`` that answers the planner's structured call.

    The wired declaration source is the schema the planner hands this seam:
    the model follows ``_PLAN_SCHEMA``, so a schema that never named
    ``subtasks`` could not author them. The double records the schema it
    was handed so the end-to-end test can assert the wired call itself
    carries the declaration vocabulary.
    """

    def __init__(self, response: dict[str, Any]) -> None:
        self.response = response
        self.calls = 0
        self.schema: dict[str, Any] | None = None

    async def complete_structured(self, prompt: str, schema: dict, **kw: Any) -> dict:
        self.calls += 1
        self.schema = schema
        return self.response


class _StageAgent(Agent):
    """A stage-shaped stand-in returning a canned value (the pipeline suite's fake)."""

    def __init__(self, role: AgentRole, value: Any) -> None:
        super().__init__(name=role.value)
        self.role = role
        self._value = value

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[Any]:
        return AgentResult.success(self._value)


class TestTheWiredPlanPathDeclaresSubtasks:
    """A plan carrying the declaration rides the delegation path end to end.

    The classes above pin the producer from the worker down — the call
    shape, the refusals, the mediated path through a real orchestrator —
    but every one of them hands the worker a hand-built step. This one pins
    the half above it: the planner's schema and prompt now name
    ``subtasks`` (the declaration source, issue #402), the normaliser
    passes the key through, and the full built-in pipeline — hydrate →
    plan → policy → execute — drives the model-declared subtask through
    ``Agent.delegate`` to a dispatched, budget-reserving child, with the
    task still committing.
    """

    async def test_a_planned_subtask_rides_the_delegation_path_end_to_end(
        self, ledger: LedgerStore
    ) -> None:
        declared = [{"agent": "coding", "goal": "refactor the module"}]
        model = _ScriptedPlanModel(
            {
                "execution_steps": [
                    {
                        "index": 0,
                        "action": "tidy the module",
                        "command": ["python3", "-c", "pass"],
                        "subtasks": declared,
                    }
                ],
                "step_requirements": {},
            }
        )
        dry = DryRunSandbox()
        worker = WorkerCell(sandbox=dry)
        orchestrator = ChiefOrchestrator(
            ledger,
            context_builder=_StageAgent(
                AgentRole.CONTEXT_BUILDER_PLANNER,
                {"routing_directive": "PROCEED_TO_PLANNER"},
            ),
            planner=StrategicPlanner(model=model),
            policy=_StageAgent(
                AgentRole.POLICY_RISK,
                {"decision": "STATUS_APPROVED", "requires_human_gate": False},
            ),
            worker=worker,
            critic=CriticReviewer(),  # no model, no validator: deterministic PASS
            coding=CodingSpecialist(),
            permission_mode=PermissionMode.AUTO,
        )
        # COMPLEX, not STANDARD: the execute stage invokes the worker on
        # ``agent_ctx.child()`` (depth 1), so the subtask's child runs at
        # depth 2 — past STANDARD's ceiling of 1, inside COMPLEX's 2.
        request = TaskRequest(goal="tidy the module", modality=ComplexityModality.COMPLEX)
        request.mandate = _mandate(_delegating_scope(budget=5))
        cid = await orchestrator.submit(request)
        outcome = await orchestrator.run(cid)

        assert outcome.phase is TaskPhase.COMMITTED, outcome
        # The plan came from the model-backed planner — the wired
        # declaration source was consulted, not bypassed — and the schema
        # it was handed names the field the step declared.
        assert model.calls == 1
        assert "subtasks" in (model.schema or {}).get("properties", {}).get(
            "execution_steps", {}
        ).get("items", {}).get("properties", {})
        # The declared subtask rode the whole mediated path. The
        # SUBAGENT_DISPATCH_ASSIGNED payload's remaining-steps fact (4 of
        # the grant's 5, taken after this child's reservation) is the
        # journaled evidence the reservation happened before launch — the
        # in-memory per-lineage ledger the worker-level tests read is
        # discarded with the finished lineage's dispatch state, but the
        # journal keeps it.
        events = await ledger.read_correlation(cid)
        assigned = [
            e for e in events if e.event_type.value == "SUBAGENT_DISPATCH_ASSIGNED"
        ]
        assert len(assigned) == 1
        assert assigned[0].payload["manifest_id"] == "coding_specialist"
        assert assigned[0].payload["budget_remaining_steps"] == 4
        # The step's own sandbox command still ran after the delegation.
        assert len(dry.invocations) == 1
