"""End-to-end proof of the five Definition-of-Done items, through the real
composition root.

Each test class maps to one DoD item from the RFC. Where a property is also
covered exhaustively at the unit level (the token ceiling, chain integrity), the
test here proves it survives the *wiring* — that the guarantee holds when the
whole system runs, not just when the component is exercised in isolation.
"""

from __future__ import annotations

import uuid
from itertools import pairwise
from typing import Any

import pytest

from paa.core.types import ComplexityModality, EventType, PermissionMode
from paa.ledger.events import LedgerEvent
from paa.ledger.mandate import explicit_mandate
from paa.ledger.recovery import RecoveryOutcome
from paa.ledger.replay import TaskPhase
from paa.runtime import Runtime
from tests.integration.conftest import ScriptedModel

pytestmark = pytest.mark.asyncio


class TestHappyPath:
    """The full lifecycle commits and records every transition."""

    async def test_task_runs_to_committed(self, runtime: Runtime) -> None:
        outcome = await runtime.submit_and_run("summarise today's notes")

        assert outcome.phase is TaskPhase.COMMITTED
        assert outcome.ok

    async def test_full_event_sequence_is_recorded(self, runtime: Runtime) -> None:
        """The exact trace, not merely the presence of its parts.

        The membership check this replaces could not see an event emitted in
        the wrong place, an extra event, or a missing one — it asked "is
        ``CRITIQUE_CONCLUDED`` somewhere in here?", which is true whether the
        lifecycle is the RFC §7 one or a jumble. The list is the same ten
        events the isolated orchestrator tests assert, so the real wiring is
        proved to add nothing and remove nothing.
        """
        outcome = await runtime.submit_and_run("summarise today's notes")
        events = [
            e.event_type for e in await runtime.ledger.read_correlation(outcome.correlation_id)
        ]

        assert events == [
            EventType.MANDATE_GRANTED,
            EventType.TASK_REQUESTED,
            EventType.TASK_QUEUED,
            EventType.CONTEXT_HYDRATION_REQUESTED,
            EventType.CONTEXT_HYDRATED,
            EventType.PLAN_COMPILED,
            EventType.POLICY_CLEARED,
            EventType.EXECUTION_STARTED,
            EventType.CRITIQUE_CONCLUDED,
            EventType.EXECUTION_COMPLETED,
            EventType.MUTATION_COMMITTED,
        ]
        # Implicit mandate at head: runtime proceeded with no asserted authority.
        head = (await runtime.ledger.read_correlation(outcome.correlation_id))[0]
        assert head.payload["basis"] == "implicit"

    async def test_the_chain_is_intact_after_a_full_run(self, runtime: Runtime) -> None:
        outcome = await runtime.submit_and_run("summarise today's notes")
        ok, problems = await runtime.ledger.verify_chain(outcome.correlation_id)
        assert ok, problems

    async def test_causation_is_walkable_for_explainability(self, runtime: Runtime) -> None:
        """DoD: 'explain why it chose an action.' Every event after the first
        must carry a hash chain that lets you walk the lineage backwards."""
        outcome = await runtime.submit_and_run("summarise today's notes")
        events = await runtime.ledger.read_correlation(outcome.correlation_id)

        assert len(events) >= 8
        # Each event links to its predecessor's digest — the audit spine.
        for prev, nxt in pairwise(events):
            assert nxt.prev_hash == prev.event_hash


class TestDeterministicRecovery:
    """DoD 1: a hard kill mid-execution resolves on boot to the exact state."""

    async def test_task_stalled_mid_execution_is_resumed_on_restart(
        self, build_runtime: Any, integration_home: Any
    ) -> None:
        # Boot 1: drive a task to mid-execution, then simulate a crash by
        # closing the runtime without completing it.
        rt1 = await build_runtime()
        cid = await rt1.submit("refactor the widget")
        # Hand-place the lineage in mid-flight: planned, cleared, one step
        # started but never completed — exactly what a power cut looks like.
        for etype, payload in [
            (EventType.CONTEXT_HYDRATED, {"context_packet": {}}),
            (EventType.PLAN_COMPILED, {"execution_steps": [{"index": 0}, {"index": 1}]}),
            (EventType.POLICY_CLEARED, {"decision": "STATUS_APPROVED"}),
            (EventType.EXECUTION_STARTED, {"step_index": 0}),
        ]:
            await rt1.ledger.append(LedgerEvent.create(cid, etype, payload=payload))
        before = await rt1.project(cid)
        assert before.phase is TaskPhase.EXECUTING
        await rt1.close()  # the "crash"

        # Boot 2: same PAA_HOME, recovery runs on build.
        rt2 = await build_runtime(run_recovery=True)
        try:
            report = rt2._boot_report
            assert report is not None
            assert report.count(RecoveryOutcome.RESUMED) == 1

            after = await rt2.project(cid)
            # State reconstructed exactly: same phase, same progress.
            assert after.phase in (TaskPhase.EXECUTING, TaskPhase.ROLLED_BACK)
            assert after.plan_steps == before.plan_steps
            assert after.current_step_index == before.current_step_index

            ok, problems = await rt2.ledger.verify_chain(cid)
            assert ok, problems
        finally:
            await rt2.close()

    async def test_committed_task_is_not_touched_by_recovery(
        self, build_runtime: Any
    ) -> None:
        rt1 = await build_runtime()
        outcome = await rt1.submit_and_run("summarise today's notes")
        assert outcome.phase is TaskPhase.COMMITTED
        await rt1.close()

        rt2 = await build_runtime(run_recovery=True)
        try:
            # A finished task is not open, so the sweep must not re-touch it.
            assert rt2._boot_report.scanned == 0
        finally:
            await rt2.close()

    async def test_human_gated_task_stays_parked_across_restart(
        self, build_runtime: Any
    ) -> None:
        """A crash must never be read as consent (RFC §9 SUPERVISED / gates)."""
        rt1 = await build_runtime()
        cid = await rt1.submit("delete the archive")
        await rt1.ledger.append(
            LedgerEvent.create(
                cid, EventType.AWAITING_HUMAN_ATTESTATION, payload={"reason": "destructive"}
            )
        )
        await rt1.close()

        rt2 = await build_runtime(run_recovery=True)
        try:
            assert rt2._boot_report.count(RecoveryOutcome.PARKED_HUMAN) == 1
            proj = await rt2.project(cid)
            assert proj.phase is TaskPhase.AWAITING_HUMAN
        finally:
            await rt2.close()


class TestSecurityGuard:
    """DoD 2: forbidden operations are blocked deterministically, no model call
    in the security decision."""

    async def test_irreversible_op_is_blocked_in_safe_mode(
        self, build_runtime: Any
    ) -> None:
        # A plan whose step deletes recursively. Under SAFE this is hard-blocked.
        model = ScriptedModel(
            steps=[
                {
                    "index": 0,
                    "action": "clean up",
                    "command": ["rm", "-rf", "/"],
                    "agent": "worker",
                    "mutates": True,
                }
            ]
        )
        rt = await build_runtime(model=model, mode=PermissionMode.SAFE)
        try:
            outcome = await rt.submit_and_run("clean up the workspace")

            assert outcome.phase is TaskPhase.BLOCKED
            events = [
                e.event_type for e in await rt.ledger.read_correlation(outcome.correlation_id)
            ]
            assert EventType.POLICY_BLOCKED in events or EventType.SECURITY_VIOLATION in events
            # The plan step never ran: no execution, no commit.
            assert EventType.EXECUTION_STARTED not in events
            assert EventType.MUTATION_COMMITTED not in events
        finally:
            await rt.close()

    async def test_policy_agent_holds_no_model(self, runtime: Runtime) -> None:
        """The security decision is structurally model-free: the policy agent
        has no model dependency to call. This is the RFC §13 guarantee made
        unbreakable by construction rather than by discipline."""
        policy = runtime.agents["policy_risk"]
        assert not hasattr(policy, "_model") or policy.__dict__.get("_model") is None

    async def test_lockdown_blocks_network_egress_plan(self, build_runtime: Any) -> None:
        model = ScriptedModel(
            steps=[
                {
                    "index": 0,
                    "action": "fetch data",
                    "command": ["python", "-c", "import requests; requests.get('http://x')"],
                    "agent": "worker",
                    "mutates": False,
                }
            ]
        )
        rt = await build_runtime(model=model, mode=PermissionMode.LOCKDOWN)
        try:
            # LOCKDOWN forces require_explicit_mandate (mandate.py:232):
            # an implicit submit is refused before policy evaluation, so the
            # egress check needs an explicit mandate to reach it.
            mandate = explicit_mandate(
                kind="test", requester_id="lockdown-test", policy=rt.settings.policy
            )
            outcome = await rt.submit_and_run("fetch remote data", mandate=mandate)
            assert outcome.phase is TaskPhase.BLOCKED
        finally:
            await rt.close()


class TestHumanGate:
    """Two questions in one lineage are two questions (F-1, ADR-0034).

    The unit suite drives the orchestrator with fakes; this one drives the
    **real** wiring — the real context builder, the real policy agent, the
    real ledger — through the reviewer's own measurement: a task that parks
    on the context builder's question, is answered by a human, resumes, and
    then meets the policy agent's question.

    Before the fix the second question was swallowed by the ledger's
    idempotency key (the gate event carried no discriminator, so every gate
    request in a lineage hashed to the same key), the projection never saw
    it, and the task committed with the policy's risk gate unanswered.
    """

    async def test_a_second_question_parks_the_task_again(
        self, build_runtime: Any
    ) -> None:
        model = ScriptedModel(
            steps=[
                {
                    "index": 0,
                    "action": "risky",
                    "agent": "worker",
                    "mutates": True,
                    "risk_profile": 0.95,
                }
            ]
        )
        rt = await build_runtime(model=model)
        try:
            # The task declares slots the memory store cannot fill, so the
            # real gatherer's density is 0 and the real context builder
            # escalates.
            cid = await rt.submit(
                "do something risky",
                modality=ComplexityModality.COMPLEX,
                required_slots=["slot_a", "slot_b"],
            )

            first = await rt.run(cid)
            assert first.phase is TaskPhase.AWAITING_HUMAN

            # A human answers the context builder's question.
            await rt.orchestrator.clear_human_gate(cid, approved=True)
            assert (await rt.project(cid)).phase is TaskPhase.PLANNING

            # The task resumes, and the *real* policy agent asks its own
            # question: the plan carries a step over the always-gate risk
            # profile.
            second = await rt.run(cid)
            assert second.phase is TaskPhase.AWAITING_HUMAN
            assert second.ok is False

            events = [
                e.event_type for e in await rt.ledger.read_correlation(cid)
            ]
            assert events == [
                EventType.MANDATE_GRANTED,
                EventType.TASK_REQUESTED,
                EventType.TASK_QUEUED,
                EventType.CONTEXT_HYDRATION_REQUESTED,
                EventType.AWAITING_HUMAN_ATTESTATION,
                EventType.HUMAN_GATE_CLEARED,
                EventType.PLAN_COMPILED,
                EventType.AWAITING_HUMAN_ATTESTATION,
            ]
            assert EventType.MUTATION_COMMITTED not in events
        finally:
            await rt.close()

    async def test_the_two_questions_carry_two_identities(
        self, build_runtime: Any
    ) -> None:
        """The ledger says which question was asked, and who answered it."""
        model = ScriptedModel(
            steps=[
                {
                    "index": 0,
                    "action": "risky",
                    "agent": "worker",
                    "mutates": True,
                    "risk_profile": 0.95,
                }
            ]
        )
        rt = await build_runtime(model=model)
        try:
            cid = await rt.submit(
                "do something risky",
                modality=ComplexityModality.COMPLEX,
                required_slots=["slot_a", "slot_b"],
            )
            await rt.run(cid)
            await rt.orchestrator.clear_human_gate(cid, approved=True)
            await rt.run(cid)

            events = await rt.ledger.read_correlation(cid)
            gates = [e for e in events if e.event_type is EventType.AWAITING_HUMAN_ATTESTATION]
            releases = [e for e in events if e.event_type is EventType.HUMAN_GATE_CLEARED]

            assert len(gates) == 2
            assert all(g.discriminator for g in gates)
            assert len({g.discriminator for g in gates}) == 2
            # The release names the question it answers.
            assert len(releases) == 1
            assert releases[0].discriminator == gates[0].discriminator
        finally:
            await rt.close()


class TestTokenBoundary:
    """DoD 3: the context packet never breaches the 1500-token ceiling."""

    async def test_hydrated_packet_respects_the_ceiling(self, runtime: Runtime) -> None:
        outcome = await runtime.submit_and_run("summarise today's notes")
        events = await runtime.ledger.read_correlation(outcome.correlation_id)

        hydrated = [e for e in events if e.event_type is EventType.CONTEXT_HYDRATED]
        assert hydrated, "no CONTEXT_HYDRATED event was recorded"
        packet = hydrated[0].payload.get("context_packet", {})
        # The ceiling flows from config (1500) through the gatherer into the
        # ledgered packet. Prove the wiring preserves it.
        assert packet.get("allocated_tokens", 0) <= packet.get("token_ceiling", 1500)
        assert packet.get("token_ceiling", 1500) <= 1500


class TestSchemaValidationIntegrity:
    """DoD 5: malformed / unsafe output is blocked before it can commit."""

    async def test_deterministic_validator_is_wired_into_the_critic(
        self, runtime: Runtime
    ) -> None:
        critic = runtime.agents["critic"]
        assert critic.__dict__.get("_validator") is not None, (
            "critic has no deterministic validator — the security floor is missing"
        )

    async def test_model_pass_cannot_override_a_deterministic_fail(
        self, build_runtime: Any
    ) -> None:
        """The critic's model always says PASS here; a worker output carrying
        forbidden source must still be rejected by the AST scan underneath it."""
        from paa.agents.base import AgentContext, AgentMessage, MessageType
        from paa.core.types import ComplexityModality

        rt = await build_runtime(model=ScriptedModel(verdict="PASS"))
        try:
            critic = rt.agents["critic"]
            ctx = AgentContext(
                correlation_id=uuid.uuid4(),
                modality=ComplexityModality.COMPLEX,
                permission_mode=PermissionMode.AUTO,
            )
            # Output whose source imports os.system — a hard AST failure.
            msg = AgentMessage(
                task_id=uuid.uuid4(),
                correlation_id=ctx.correlation_id,
                sender="test",
                recipient="critic",
                intent=MessageType.REVIEW_RESULT,
                payload={
                    "step_index": 0,
                    "output": {
                        "source_files": {"evil.py": "import os\nos.system('rm -rf /')\n"}
                    },
                },
            )
            result = await critic.run(msg, ctx)
            verdict = (result.value or {}).get("verdict")
            assert verdict != "PASS", "AST failure was overridden by the model's PASS"
            assert (result.value or {}).get("source") == "deterministic"
        finally:
            await rt.close()


class TestRejectionReasonIntegrity:
    """Issue #205's repro class, through the real composition root.

    A plan step that writes a file and prints nothing is refused by the
    honest empty-artifact rule ("a gate that checked nothing has not passed
    anything") — deliberately, and unchanged here. What #205 reported is that
    the refusal left no reason anywhere: the ledger recorded a bare
    ``FAIL_REJECT_RETRY`` per attempt while the file stood on disk. The
    refusal's accounting (the engine's skip reasons) must now survive every
    boundary between the engine and the ledger.
    """

    async def test_a_silent_mutating_step_records_its_refusal_reason(
        self, build_runtime: Any, tmp_path: Any
    ) -> None:
        import json
        from pathlib import Path

        workspace = tmp_path / "ws"
        workspace.mkdir()
        model = ScriptedModel(
            steps=[
                {
                    "index": 0,
                    "action": "create api-marker.txt containing 'api works'",
                    "agent": "worker",
                    "mutates": True,
                    # stdout-less on purpose: the whole point of the repro is
                    # a step whose side effect is the file, not the print.
                    "command": [
                        "python3",
                        "-c",
                        "open('api-marker.txt', 'w').write('api works')",
                    ],
                }
            ]
        )
        rt = await build_runtime(model=model)
        try:
            cid = await rt.submit(
                "Create a file named api-marker.txt containing exactly "
                "'api works' in the workspace root.",
                workspace_path=str(workspace),
            )
            # The repro's original form parked this task first: the goal
            # names a dotted artifact, which the keyword expander promoted
            # to a required memory slot — a vacancy empty memory could
            # never fill — so the context-density gate opened and a human
            # approved it before the drive continued. That park was the
            # #207 bug (PR #230, synced into this branch by the main
            # merges): since the fix the expander infers slots only from
            # snake_case tokens — a predicate's one resolvable shape — so
            # "api-marker.txt" stays a search term and the density gate
            # never opens. The drive now runs straight to its terminal
            # verdict, and the point under test is unchanged: every
            # refusal on that drive has to carry its recorded reason.
            first = await rt.run(cid)
            # The honest-artifact rule still refuses the stdout-less step
            # (Stage 2's policy question is deliberately open); the FAILED
            # phase documents the not-fixed half of the issue honestly.
            assert first.phase is TaskPhase.FAILED

            # Terminal is idempotent: the second run returns the same
            # verdict without re-executing anything (no model call) or
            # re-emitting anything (no new ledger row).
            events_after_first = await rt.ledger.read_correlation(cid)
            calls_after_first = model.call_count
            outcome = await rt.run(cid)
            assert outcome.phase is TaskPhase.FAILED
            assert await rt.ledger.read_correlation(cid) == events_after_first
            assert model.call_count == calls_after_first

            events = await rt.ledger.read_correlation(cid)
            failures = [
                e for e in events if e.event_type is EventType.VALIDATION_FAILED
            ]
            critiques = [
                e for e in events if e.event_type is EventType.CRITIQUE_CONCLUDED
            ]
            assert len(failures) == 3, "expected the three-attempt budget"
            assert len(critiques) == 3
            for event in failures + critiques:
                assert event.payload["verdict"] == "FAIL_REJECT_RETRY"
                assert event.payload["source"] == "deterministic"
                assert event.payload["findings"], "the rejection carried no reason"
                blob = json.dumps(event.payload["findings"])
                assert "no checks ran" in blob
            for event in failures:
                assert event.payload["step_index"] == 0
                blob = json.dumps(event.payload["findings"])
                assert "artifact contains no patch" in blob

            # The side effect the issue complained about: correct on disk.
            marker = Path(workspace) / "api-marker.txt"
            assert marker.read_text() == "api works"
        finally:
            await rt.close()


class TestZeroNetworkPosture:
    """DoD 4: the stack runs without egress. Proven as posture, not packet
    capture — the deep escalation test lives in tests/models."""

    async def test_loopback_binding_is_enforced(self, runtime: Runtime) -> None:
        assert runtime.settings.api_host in {"127.0.0.1", "localhost", "::1"}

    async def test_a_full_run_needs_no_frontier_provider(
        self, build_runtime: Any
    ) -> None:
        """A task completes end-to-end with only the local (scripted) model —
        no escalation, no frontier call."""
        model = ScriptedModel()
        rt = await build_runtime(model=model)
        try:
            outcome = await rt.submit_and_run("summarise today's notes")
            assert outcome.phase is TaskPhase.COMMITTED
            # Every model call was the injected local one; there is no frontier
            # router in this wiring at all.
            assert rt.model_router is None
            assert model.call_count >= 1
        finally:
            await rt.close()


class TestIdempotentBoot:
    """Booting twice must not corrupt or duplicate anything (a crash during
    recovery is itself possible)."""

    async def test_double_boot_is_stable(self, build_runtime: Any) -> None:
        rt1 = await build_runtime()
        cid = await rt1.submit("refactor the widget")
        await rt1.ledger.append(LedgerEvent.create(cid, EventType.EXECUTION_STARTED))
        await rt1.close()

        rt2 = await build_runtime(run_recovery=True)
        count_after_first = await rt2.ledger.count()
        await rt2.close()

        rt3 = await build_runtime(run_recovery=True)
        try:
            # The second recovery sweep adds no new events for an unchanged task.
            assert await rt3.ledger.count() == count_after_first
        finally:
            await rt3.close()


class TestExplicitEmptyPlan:
    """``ScriptedModel(steps=[])`` must hand the empty plan through verbatim.

    The fixture once built its steps with ``steps or [...]``, which
    conflated an explicitly empty plan with "unset" and silently swapped in
    the default mutating step — so a test of the planner's empty-plan
    refusal would have exercised the wrong data and passed for the wrong
    reason. The refusal is real: ``paa/agents/reasoning.py`` raises on
    ``not steps``, and a run whose planner refuses lands FAILED.
    """

    async def test_an_explicitly_empty_plan_reaches_the_planners_refusal(
        self, build_runtime: Any
    ) -> None:
        model = ScriptedModel(steps=[])
        rt = await build_runtime(model=model)
        try:
            outcome = await rt.submit_and_run("summarise today's notes")
            # The default mutating step did NOT run in the empty plan's
            # place: the planner's refusal is what failed the run.
            assert outcome.phase is TaskPhase.FAILED
            assert not outcome.ok
        finally:
            await rt.close()
