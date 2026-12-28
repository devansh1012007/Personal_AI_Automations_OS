"""Planner, critic, router — the model-using agents and their fallbacks.

Two properties here are load-bearing for safety and were regressions caught by
the integration suite: the planner must preserve a step's ``command`` through
normalisation (or the policy gate scans nothing), and the critic's deterministic
verdict must be un-overridable by the model.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from paa.agents.base import AgentContext, AgentMessage, MessageType
from paa.agents.reasoning import CriticReviewer, StrategicPlanner, TaskRouter, WorkerCell
from paa.core.types import ComplexityModality, Permission, PermissionMode
from paa.sandbox.dryrun_backend import DryRunSandbox


def _ctx(modality: ComplexityModality = ComplexityModality.COMPLEX) -> AgentContext:
    return AgentContext(
        correlation_id=uuid.uuid4(),
        modality=modality,
        permission_mode=PermissionMode.AUTO,
        tokens_budget=modality_ceiling(modality),
    )


def modality_ceiling(m: ComplexityModality) -> int:
    from paa.core.types import MODALITY_PROFILES

    return MODALITY_PROFILES[m].token_ceiling


def _msg(intent: MessageType, payload: dict[str, Any]) -> AgentMessage:
    return AgentMessage(
        task_id=uuid.uuid4(),
        correlation_id=uuid.uuid4(),
        sender="test",
        recipient="agent",
        intent=intent,
        payload=payload,
    )


class ScriptedModel:
    def __init__(self, response: dict[str, Any]) -> None:
        self.response = response
        self.calls = 0

    async def complete_structured(self, prompt: str, schema: dict, **kw: Any) -> dict:
        self.calls += 1
        return self.response


class _PromptRecordingModel:
    """A ``ModelLike`` that records the prompts it was shown."""

    def __init__(self, response: dict[str, Any]) -> None:
        self.response = response
        self.prompts: list[str] = []

    async def complete_structured(self, prompt: str, schema: dict, **kw: Any) -> dict:
        self.prompts.append(prompt)
        return self.response


class TestPlannerNormalisation:
    """The command-preservation fix: unknown execution keys must survive."""

    async def test_command_field_is_preserved(self) -> None:
        model = ScriptedModel(
            {
                "execution_steps": [
                    {"index": 0, "action": "run", "command": ["rm", "-rf", "/"], "mutates": True}
                ],
                "step_requirements": {},
            }
        )
        planner = StrategicPlanner(model=model)
        result = await planner.run(_msg(MessageType.PLAN_PROPOSAL, {"goal": "x"}), _ctx())

        assert result.ok
        step = result.value["execution_steps"][0]
        assert step["command"] == ["rm", "-rf", "/"], "command was stripped in normalisation"

    async def test_required_permissions_survive_normalisation(self) -> None:
        model = ScriptedModel(
            {
                "execution_steps": [
                    {
                        "index": 0,
                        "action": "call api",
                        "required_permissions": ["PERM_NET_EGRESS"],
                    }
                ]
            }
        )
        planner = StrategicPlanner(model=model)
        result = await planner.run(_msg(MessageType.PLAN_PROPOSAL, {"goal": "x"}), _ctx())
        assert result.value["execution_steps"][0]["required_permissions"] == ["PERM_NET_EGRESS"]

    async def test_known_fields_are_coerced(self) -> None:
        model = ScriptedModel(
            {
                "execution_steps": [
                    {"index": "0", "action": "go", "mutates": 1, "risk_profile": "0.5"}
                ]
            }
        )
        planner = StrategicPlanner(model=model)
        step = (await planner.run(_msg(MessageType.PLAN_PROPOSAL, {"goal": "x"}), _ctx())).value[
            "execution_steps"
        ][0]
        assert step["index"] == 0 and step["mutates"] is True and step["risk_profile"] == 0.5

    async def test_a_string_requires_is_dropped_not_char_split(self) -> None:
        """``requires`` is validated, not coerced.

        The old coercion, ``list(step.get("requires", []))``, turned the string
        ``"db"`` into ``['d', 'b']`` — two garbage slot names the context
        builder then matched against, silently corrupting which primitives a
        step is judged to need. Only a real list of strings passes; anything
        else is dropped with a named warning.
        """
        model = ScriptedModel(
            {
                "execution_steps": [
                    {"index": 0, "action": "go", "requires": "db"},
                    {"index": 1, "action": "go again", "requires": ["db", 3]},
                ]
            }
        )
        planner = StrategicPlanner(model=model)
        result = await planner.run(_msg(MessageType.PLAN_PROPOSAL, {"goal": "x"}), _ctx())

        steps = result.value["execution_steps"]
        assert steps[0]["requires"] == []
        assert steps[1]["requires"] == [], "a list with a non-string item is not validated"

    async def test_a_non_bool_mutates_fails_safe_true(self) -> None:
        """``bool("false")`` is True by luck, but ``bool(0)`` is the unsafe
        direction: only a real bool passes, anything else gets the fail-safe
        ``True`` (treat the step as mutating)."""
        model = ScriptedModel(
            {
                "execution_steps": [
                    {"index": 0, "action": "go", "mutates": "false"},
                    {"index": 1, "action": "go again", "mutates": 0},
                ]
            }
        )
        planner = StrategicPlanner(model=model)
        result = await planner.run(_msg(MessageType.PLAN_PROPOSAL, {"goal": "x"}), _ctx())

        assert all(step["mutates"] is True for step in result.value["execution_steps"])


class TestPlannerBounds:
    async def test_plan_exceeding_node_ceiling_fails(self) -> None:
        # COMPLEX allows max_plan_nodes() == 7; return 20 steps.
        steps = [{"index": i, "action": f"s{i}"} for i in range(20)]
        planner = StrategicPlanner(model=ScriptedModel({"execution_steps": steps}))
        result = await planner.run(_msg(MessageType.PLAN_PROPOSAL, {"goal": "x"}), _ctx())
        assert not result.ok

    async def test_empty_plan_fails(self) -> None:
        planner = StrategicPlanner(model=ScriptedModel({"execution_steps": []}))
        result = await planner.run(_msg(MessageType.PLAN_PROPOSAL, {"goal": "x"}), _ctx())
        assert not result.ok

    async def test_simple_modality_is_refused(self) -> None:
        """SIMPLE bypasses the planner entirely; running it there is a bug."""
        planner = StrategicPlanner(model=ScriptedModel({"execution_steps": [{"action": "a"}]}))
        result = await planner.run(
            _msg(MessageType.PLAN_PROPOSAL, {"goal": "x"}), _ctx(ComplexityModality.SIMPLE)
        )
        assert not result.ok

    async def test_no_model_falls_back_deterministically(self) -> None:
        planner = StrategicPlanner(model=None)
        result = await planner.run(
            _msg(MessageType.PLAN_PROPOSAL, {"goal": "do A then do B"}), _ctx()
        )
        assert result.ok
        assert len(result.value["execution_steps"]) == 2  # split on "then"
        assert result.confidence < 0.5  # low confidence flags the weak fallback


class TestPlannerAsksForCommands:
    """The worker executes only ``step["command"]``, so a planner that never
    asks the model for an argv list plans work that can never happen: every
    step ran the worker's ``python3 -c pass`` no-op, the validator refused
    the empty artifact, and the task died burning its retry budget.

    The schema and the prompt are the two halves of the ask; the normaliser's
    command preservation is pinned separately (``TestPlannerNormalisation``).
    """

    def test_the_plan_schema_declares_the_command_field(self) -> None:
        from paa.agents.reasoning import _PLAN_SCHEMA

        step_schema = _PLAN_SCHEMA["properties"]["execution_steps"]["items"]
        assert step_schema["properties"].get("command") == {
            "type": "array",
            "items": {"type": "string"},
        }

    def test_the_prompt_asks_the_model_for_an_argv_per_step(self) -> None:
        planner = StrategicPlanner(model=None)
        prompt = planner._prompt("fix the login bug", {}, 7)
        assert "command" in prompt, "the prompt never asks for an argv list"


class TestPlannerTokenAccounting:
    """A model-backed plan must cost something the budget can see.

    The result used to carry ``tokens_consumed=int(raw.get("_tokens", 0))``,
    and ``_tokens`` is a key no model-layer component ever writes — the
    router returns the parsed plan, the providers return the parsed plan,
    and neither stamps usage into it. So every planning call was free: the
    context budget never moved, and a modality's token ceiling could not
    stop a planner, however large the prompt and the plan it produced.

    The charge now comes from the two things the planner actually holds —
    the prompt it sent and the plan it got back — measured with the shared
    character estimator, the same honest approximation the gatherer uses to
    hold packets under their ceiling. Budget enforcement then happens in
    ``Agent.run`` exactly as for any other agent.
    """

    async def test_a_model_backed_plan_charges_the_budget(self) -> None:
        model = ScriptedModel(
            {
                "execution_steps": [
                    {
                        "index": 0,
                        "action": "write the file",
                        "command": ["python3", "-c", "pass"],
                    }
                ],
                "step_requirements": {},
            }
        )
        planner = StrategicPlanner(model=model)
        ctx = _ctx()

        result = await planner.run(_msg(MessageType.PLAN_PROPOSAL, {"goal": "x"}), ctx)

        assert result.ok
        assert result.tokens_consumed > 0, "a model-backed plan must cost tokens"
        assert ctx.tokens_spent == result.tokens_consumed, "the charge must reach the budget"

    async def test_the_charge_grows_with_the_plan_received(self) -> None:
        def model(steps: int) -> ScriptedModel:
            return ScriptedModel(
                {
                    "execution_steps": [
                        {"index": i, "action": f"step {i}: " + "detail " * 40}
                        for i in range(steps)
                    ],
                    "step_requirements": {},
                }
            )

        small = await StrategicPlanner(model=model(1)).run(
            _msg(MessageType.PLAN_PROPOSAL, {"goal": "x"}), _ctx()
        )
        # COMPLEX's node ceiling is 7 (TestPlannerBounds), so six steps is
        # the largest plan this modality will accept.
        large = await StrategicPlanner(model=model(6)).run(
            _msg(MessageType.PLAN_PROPOSAL, {"goal": "x"}), _ctx()
        )

        assert small.ok and large.ok
        assert large.tokens_consumed > small.tokens_consumed, (
            "the charge must track the plan the model actually produced"
        )

    async def test_planning_past_the_budget_fails_structured(self) -> None:
        """With the charge live, a token-starved context yields a structured
        failure — the very enforcement the zero-charge read made dead."""
        planner = StrategicPlanner(
            model=ScriptedModel(
                {
                    "execution_steps": [{"index": 0, "action": "a"}],
                    "step_requirements": {},
                }
            )
        )
        ctx = AgentContext(
            correlation_id=uuid.uuid4(),
            modality=ComplexityModality.COMPLEX,
            permission_mode=PermissionMode.AUTO,
            tokens_budget=1,  # the planning prompt alone costs far more than one token
        )

        result = await planner.run(_msg(MessageType.PLAN_PROPOSAL, {"goal": "x"}), ctx)

        assert not result.ok
        assert (result.error or {}).get("error_type") == "BudgetExceededError"

    async def test_the_deterministic_fallback_costs_nothing(self) -> None:
        """No model call, no charge — the budget line stays honest."""
        planner = StrategicPlanner(model=None)
        ctx = _ctx()

        result = await planner.run(
            _msg(MessageType.PLAN_PROPOSAL, {"goal": "do A then do B"}), ctx
        )

        assert result.ok
        assert result.tokens_consumed == 0
        assert ctx.tokens_spent == 0


class TestCriticOverride:
    """The deterministic verdict is authoritative and can only downgrade."""

    async def test_deterministic_fail_beats_model_pass(self) -> None:
        class FailValidator:
            async def validate(self, output: dict) -> Any:
                return SimpleNamespace(
                    passed=False,
                    findings=[{"rule": "ast", "message": "os.system"}],
                )

        critic = CriticReviewer(
            model=ScriptedModel({"verdict": "PASS"}), validation_engine=FailValidator()
        )
        result = await critic.run(
            _msg(MessageType.REVIEW_RESULT, {"output": {"source_files": {"x.py": "bad"}}}), _ctx()
        )
        assert result.value["verdict"] == "FAIL_REJECT_RETRY"
        assert result.value["source"] == "deterministic"

    async def test_model_is_not_even_consulted_on_deterministic_fail(self) -> None:
        class FailValidator:
            async def validate(self, output: dict) -> Any:
                return SimpleNamespace(passed=False, findings=[])

        model = ScriptedModel({"verdict": "PASS"})
        critic = CriticReviewer(model=model, validation_engine=FailValidator())
        await critic.run(_msg(MessageType.REVIEW_RESULT, {"output": {}}), _ctx())
        assert model.calls == 0, "model was consulted despite a deterministic failure"

    async def test_pass_when_deterministic_ok_and_no_model(self) -> None:
        critic = CriticReviewer(model=None, validation_engine=None)
        result = await critic.run(_msg(MessageType.REVIEW_RESULT, {"output": {}}), _ctx())
        assert result.value["verdict"] == "PASS"

    async def test_unusable_validator_fails_closed(self) -> None:
        class Broken:
            async def validate(self, output: dict) -> Any:
                raise RuntimeError("validator crashed")

        critic = CriticReviewer(model=None, validation_engine=Broken())
        result = await critic.run(_msg(MessageType.REVIEW_RESULT, {"output": {}}), _ctx())
        assert result.value["verdict"] == "FAIL_REJECT_RETRY"


class TestCriticDowngrade:
    """The other half of the critic's ordering constraint.

    "A deterministic FAIL cannot be overturned by a model PASS" is one half,
    and it was covered twice. The mirror half was uncovered: a deterministic
    **PASS** *can* be downgraded by the model, and an unparseable model
    verdict is coerced to a failure rather than read as a pass.

    Both matter because the model's verdict is the only thing standing
    between a deterministically-valid output and a commit when the
    deterministic checks found nothing to object to. A critic that read an
    unknown verdict as "PASS" would be a gate with a hole in it, and a hole
    in the shape of "anything I do not understand is fine".
    """

    class _PassingValidator:
        """A validator that finds nothing wrong."""

        async def validate(self, output: dict) -> Any:
            return SimpleNamespace(passed=True, findings=[])

    async def test_the_model_can_downgrade_a_deterministic_pass(self) -> None:
        """The deterministic verdict is authoritative, not the final word.

        The deterministic checks passed; the model looked at the output and
        did not like it. The model's answer wins, because the ordering
        constraint is about the *deterministic* checks being un-overridable,
        not about the model being ignored.
        """
        critic = CriticReviewer(
            model=ScriptedModel({"verdict": "FAIL_REJECT_RETRY"}),
            validation_engine=TestCriticDowngrade._PassingValidator(),
        )
        result = await critic.run(_msg(MessageType.REVIEW_RESULT, {"output": {}}), _ctx())

        assert result.value["verdict"] == "FAIL_REJECT_RETRY"
        assert result.value["source"] == "hybrid"

    async def test_an_unparseable_model_verdict_is_coerced_to_a_failure(self) -> None:
        """A verdict the critic does not understand is not a pass.

        The model said something outside the vocabulary ("looks fine to me").
        Reading that as a pass would make the critic's gate open on any
        answer it did not recognise, which is the wrong default for a check
        whose whole job is to stop something.
        """
        critic = CriticReviewer(
            model=ScriptedModel({"verdict": "looks fine to me"}),
            validation_engine=TestCriticDowngrade._PassingValidator(),
        )
        result = await critic.run(_msg(MessageType.REVIEW_RESULT, {"output": {}}), _ctx())

        assert result.value["verdict"] == "FAIL_REJECT_RETRY"
        assert result.value["source"] == "hybrid"

    async def test_the_model_is_consulted_only_after_the_deterministic_pass(self) -> None:
        """The mirror of "the model is not consulted on a deterministic fail".

        On a deterministic pass the model *is* consulted — the ordering
        constraint is a sequence, not a veto.
        """
        model = ScriptedModel({"verdict": "PASS"})
        critic = CriticReviewer(
            model=model, validation_engine=TestCriticDowngrade._PassingValidator()
        )
        result = await critic.run(_msg(MessageType.REVIEW_RESULT, {"output": {}}), _ctx())

        assert model.calls == 1
        assert result.value["verdict"] == "PASS"


class TestCriticPromptShowsTheStep:
    """The critic's model used to review output against a step it never saw.

    The prompt rendered ``STEP: {step_index}`` — a number — while the
    instruction asked it to check the output "against the step it was meant
    to satisfy". Even a strong model cannot compare output to intent it
    cannot read; the prompt now carries the step's action and command.
    """

    async def test_the_prompt_names_the_steps_action_and_command(self) -> None:
        model = _PromptRecordingModel({"verdict": "PASS", "findings": []})
        critic = CriticReviewer(
            model=model, validation_engine=TestCriticDowngrade._PassingValidator()
        )
        step = {
            "index": 0,
            "action": "create api-marker.txt",
            "command": ["bash", "-c", "printf 'api works' > api-marker.txt"],
        }
        result = await critic.run(
            _msg(
                MessageType.REVIEW_RESULT,
                {"step_index": 0, "output": {"stdout": ""}, "step": step},
            ),
            _ctx(),
        )

        assert result.value["verdict"] == "PASS"
        assert len(model.prompts) == 1
        prompt = model.prompts[0]
        assert "create api-marker.txt" in prompt
        assert "printf 'api works' > api-marker.txt" in prompt


class TestCriticValidatorAdapterRefusalReason:
    """The adapter used to drop the engine's skip-reason accounting.

    The honest empty-artifact rule fails an artifact that enables no check —
    ``failed_checks`` is empty because the refusal *is* the absence — and the
    adapter forwarded only failed checks' payloads, so the one refusal whose
    reason lives in the skip reasons reached the critic with ``findings=[]``:
    a rejection with no recorded cause, one boundary before the ledger.
    """

    async def test_the_empty_artifact_refusal_carries_its_skip_reasons(
        self, tmp_path: Path
    ) -> None:
        from paa.runtime import CriticValidatorAdapter
        from paa.validation.engine import DeterministicValidationEngine

        adapter = CriticValidatorAdapter(
            DeterministicValidationEngine(), workspace_root=tmp_path
        )
        verdict = await adapter.validate(
            {
                "step_index": 0,
                "patch": "",
                "stdout": "",
                "exit_code": 0,
                "workspace_path": str(tmp_path),
            }
        )

        assert verdict.passed is False
        assert verdict.findings, "the refusal recorded no reason"
        blob = json.dumps(verdict.findings)
        assert "no checks ran" in blob
        # the skip reasons are the operator's diagnostic; they must survive
        assert "artifact contains no patch" in blob

    async def test_the_reason_reaches_the_critics_own_answer(
        self, tmp_path: Path
    ) -> None:
        """The adapter's findings are what the critic records — the
        short-circuit answer must carry the refusal reason, not ``[]``."""
        from paa.runtime import CriticValidatorAdapter
        from paa.validation.engine import DeterministicValidationEngine

        adapter = CriticValidatorAdapter(
            DeterministicValidationEngine(), workspace_root=tmp_path
        )
        critic = CriticReviewer(model=None, validation_engine=adapter)
        result = await critic.run(
            _msg(
                MessageType.REVIEW_RESULT,
                {"step_index": 0, "output": {"patch": "", "stdout": ""}},
            ),
            _ctx(),
        )

        assert result.value["verdict"] == "FAIL_REJECT_RETRY"
        assert result.value["source"] == "deterministic"
        assert result.value["findings"], "the critic's answer dropped the refusal reason"


class TestRouterOptionality:
    """The router is optional by design (ADR-0011)."""

    def test_named_target_bypasses_routing(self) -> None:
        router = TaskRouter(model=None, min_agents=3)
        assert router.should_route(target_agent="coding_agent", eligible_agents=10) is False

    def test_too_few_agents_bypasses_routing(self) -> None:
        router = TaskRouter(model=None, min_agents=3)
        assert router.should_route(target_agent=None, eligible_agents=2) is False

    def test_many_agents_and_no_target_enables_routing(self) -> None:
        router = TaskRouter(model=None, min_agents=3)
        assert router.should_route(target_agent=None, eligible_agents=5) is True

    def test_decompose_splits_a_compound_goal(self) -> None:
        parts = TaskRouter.decompose_deterministic("first do X then do Y and then Z")
        assert len(parts) == 3


class TestWorkerTimeoutPassesThrough:
    """The profile's timeout is the sandbox's timeout — verbatim.

    ``ModalityProfile.timeout_seconds`` documents ``None`` as "block until a
    human decides — used only by MAX", and ``SandboxSpec.timeout_seconds``
    documents ``None`` as "no wall-clock kill". The ``or 30.0`` that used to
    sit between them silently armed a 30-second kill on every MAX worker
    step: the one modality the contract says must not be wall-clock-killed
    was silently killed. The ``or`` idiom would also have remapped any
    future ``0.0`` profile value to 30.0.
    """

    async def test_max_profile_s_unbounded_timeout_reaches_the_spec_unchanged(self) -> None:
        dry = DryRunSandbox()
        worker = WorkerCell(sandbox=dry)

        result = await worker.run(
            _msg(
                MessageType.EXECUTION_REQUEST,
                {"step": {"action": "run", "command": ["python3", "-c", "pass"]}, "index": 0},
            ),
            _ctx(ComplexityModality.MAX),
        )

        assert result.ok, result
        assert dry.last_invocation["timeout_seconds"] is None, (
            "MAX must not be wall-clock-killed: the profile's None was overridden"
        )

    async def test_a_bounded_profile_timeout_reaches_the_spec_unchanged(self) -> None:
        dry = DryRunSandbox()
        worker = WorkerCell(sandbox=dry)

        result = await worker.run(
            _msg(
                MessageType.EXECUTION_REQUEST,
                {"step": {"action": "run", "command": ["python3", "-c", "pass"]}, "index": 0},
            ),
            _ctx(ComplexityModality.COMPLEX),
        )

        assert result.ok, result
        assert dry.last_invocation["timeout_seconds"] == 30.0


class TestWorkerCommandNormalisation:
    """A string ``command`` is shlex-split into argv, never char-split.

    The bare ``list(str)`` this replaces turned ``"rm -rf /"`` into eight
    single-character argv tokens — exit-127 garbage in the sandbox, or worse,
    whatever single-character binary the PATH happened to hold. The policy
    scanner's contract is to see the same command whether the plan carried it
    as a string or a list, so the sandbox must receive exactly that argv.
    """

    async def test_a_string_command_reaches_the_sandbox_as_argv(self) -> None:
        dry = DryRunSandbox()
        worker = WorkerCell(sandbox=dry)

        result = await worker.run(
            _msg(
                MessageType.EXECUTION_REQUEST,
                {"step": {"action": "run", "command": "echo hello world"}, "index": 0},
            ),
            _ctx(),
        )

        assert result.ok, result
        assert dry.last_invocation["command"] == ["echo", "hello", "world"]

    async def test_a_list_command_is_taken_as_is(self) -> None:
        dry = DryRunSandbox()
        worker = WorkerCell(sandbox=dry)

        result = await worker.run(
            _msg(
                MessageType.EXECUTION_REQUEST,
                {"step": {"action": "run", "command": ["echo", "one"]}, "index": 0},
            ),
            _ctx(),
        )

        assert result.ok, result
        assert dry.last_invocation["command"] == ["echo", "one"]


class TestWorkerContextPacket:
    """The hydrated worker packet is consumed — it reaches the sandbox step.

    The built-in execute stage attaches the ``WorkerContextBuilder`` packet
    to the ``EXECUTION_REQUEST`` payload (#413); ``WorkerCell.handle`` is the
    consumer — the worker analogue of the planner hand-off's
    ``{"goal", "context"}``. The packet rides the env allowlist as
    ``PAA_WORKER_CONTEXT`` (JSON), so the step's command reads its compiled
    context from the environment without the host environment leaking.
    """

    async def test_the_packet_rides_the_env_allowlist_as_json(self) -> None:
        dry = DryRunSandbox()
        worker = WorkerCell(sandbox=dry)
        packet = {
            "elements": [
                {
                    "id": "fact:1",
                    "content": "reports/q3.md",
                    "relevance": 0.9,
                    "confidence": 0.95,
                    "importance": 0.5,
                    "memory_domain": "operational",
                }
            ],
            "vacant_slots": [],
        }

        result = await worker.run(
            _msg(
                MessageType.EXECUTION_REQUEST,
                {
                    "step": {
                        "action": "write the report output_path",
                        "command": ["python3", "-c", "pass"],
                    },
                    "index": 0,
                    "context_packet": packet,
                },
            ),
            _ctx(),
        )

        assert result.ok, result
        child_env = dry.last_invocation["env"]
        assert child_env["PAA_WORKER_CONTEXT"] == json.dumps(packet)
        assert json.loads(child_env["PAA_WORKER_CONTEXT"]) == packet

    async def test_a_step_without_a_packet_keeps_the_env_without_the_var(self) -> None:
        dry = DryRunSandbox()
        worker = WorkerCell(sandbox=dry)

        result = await worker.run(
            _msg(
                MessageType.EXECUTION_REQUEST,
                {"step": {"action": "run", "command": ["python3", "-c", "pass"]}, "index": 0},
            ),
            _ctx(),
        )

        assert result.ok, result
        assert "PAA_WORKER_CONTEXT" not in dry.last_invocation["env"]


class TestWorkerPermissions:
    async def test_worker_requires_sandbox_run_permission(self) -> None:
        worker = WorkerCell(sandbox=None)
        assert Permission.SANDBOX_RUN in worker.required_permissions

    async def test_worker_without_sandbox_fails_closed_without_running_step(self) -> None:
        worker = WorkerCell(sandbox=None)
        result = await worker.run(
            _msg(
                MessageType.EXECUTION_REQUEST,
                {
                    "step": {
                        "action": "write a file",
                        "command": ["python3", "-c", "raise SystemExit(99)"],
                    },
                    "index": 0,
                },
            ),
            _ctx(),
        )

        assert not result.ok
        assert result.value is None
        assert "sandbox is not configured" in result.error["message"]
        assert result.telemetry == {
            "no_sandbox_configured": True,
            "step_executed": False,
        }


class TestWorkerSandboxWorkspace:
    """The jail a step runs in is a workspace — never the process CWD.

    The worker used to default its ``SandboxSpec.workspace_path`` to ``"."``,
    which resolves to whatever directory the server process happened to
    start in. That is not a workspace anybody authorised: it can be the
    repository, ``$HOME`` or ``/``, and a mutating step wrote there while
    the policy gate believed the work was contained.
    """

    @staticmethod
    def _step() -> dict[str, Any]:
        return {"action": "run", "command": ["python3", "-c", "pass"]}

    async def test_a_step_runs_with_the_threaded_workspace_as_its_cwd(
        self, tmp_path: Path
    ) -> None:
        """The finding's contract, end to end: the workspace is the cwd.

        A real subprocess backend, a real child, and a step that prints its
        own working directory — so the assertion is about where the step
        *ran*, not about the spec the worker built on the way there.
        """
        from paa.sandbox.subprocess_backend import SubprocessSandbox

        worker = WorkerCell(sandbox=SubprocessSandbox(), workspace=str(tmp_path))
        result = await worker.run(
            _msg(
                MessageType.EXECUTION_REQUEST,
                {
                    "step": {
                        "action": "where am i",
                        "command": ["python3", "-c", "import os; print(os.getcwd())"],
                    },
                    "index": 0,
                },
            ),
            _ctx(),
        )

        assert result.ok, result
        assert Path(result.value["stdout"].strip()).resolve() == tmp_path.resolve()

    async def test_without_any_workspace_the_jail_is_not_the_process_cwd(self) -> None:
        """A task that declares nothing gets an empty jail, not the CWD.

        Refusing outright would take down every runtime whose composition
        root has not yet been taught to thread a workspace, so the
        fail-closed posture is the *smallest* jail available: a fresh
        scratch directory with nothing in it to read and nowhere in it that
        matters to write. The one thing it must never be is ``.``.
        """
        dry = DryRunSandbox()
        worker = WorkerCell(sandbox=dry)

        result = await worker.run(
            _msg(MessageType.EXECUTION_REQUEST, {"step": self._step(), "index": 0}), _ctx()
        )

        assert result.ok, result
        jail = Path(dry.last_invocation["workspace_path"])
        assert jail.is_dir()
        assert jail.resolve() != Path.cwd().resolve(), (
            "a workspace-less step was jailed in the server process's CWD"
        )

    async def test_the_scratch_jail_is_per_task_and_shared_by_that_task_s_steps(self) -> None:
        """One task's steps see one jail; the next task gets its own.

        Steps of a plan can legitimately build on each other's files, so the
        fallback must not hand every step a fresh directory — but tasks must
        not see each other's scratch either.
        """
        dry = DryRunSandbox()
        worker = WorkerCell(sandbox=dry)
        first, second = _ctx(), _ctx()

        for ctx in (first, first, second):
            result = await worker.run(
                _msg(MessageType.EXECUTION_REQUEST, {"step": self._step(), "index": 0}), ctx
            )
            assert result.ok, result

        jails = [Path(invocation["workspace_path"]) for invocation in dry.invocations]
        assert jails[0] == jails[1], "steps of one task must share that task's jail"
        assert jails[0] != jails[2], "two tasks must not share a scratch jail"


class TestWorkerWorkspaceMetadataKey:
    """The metadata key is a contract between two modules, so it has one name.

    A producer (an orchestrator's run context, a pipeline facade) sets
    ``AgentContext.metadata[WORKSPACE_METADATA_KEY]``; the worker reads it.
    Written as two independent string literals — one per side — the key is
    free to drift the day one side is renamed, and the jail silently falls
    back to scratch while both sides still look correct in a diff. The
    constant is the single source of truth; this test imports it and drives
    the worker through it, so the worker is pinned to reading *exactly* the
    key the constant names, no private spelling of its own.
    """

    def test_the_key_is_on_the_module_s_public_surface(self) -> None:
        """The constant stays public, with its pinned value.

        The producer wiring this contract still needs (orchestrator/runtime,
        FX-05 Risks §1) can then only import the one shared name — it cannot
        reintroduce a drifting private literal that the worker stops reading.
        """
        import paa.agents.reasoning as reasoning_module
        from paa.agents.reasoning import WORKSPACE_METADATA_KEY

        assert "WORKSPACE_METADATA_KEY" in reasoning_module.__all__
        assert WORKSPACE_METADATA_KEY == "workspace_path"

    async def test_the_workspace_under_the_documented_key_reaches_the_sandbox(
        self, tmp_path: Path
    ) -> None:
        from paa.agents.reasoning import WORKSPACE_METADATA_KEY

        assert WORKSPACE_METADATA_KEY == "workspace_path"

        dry = DryRunSandbox()
        worker = WorkerCell(sandbox=dry)
        ctx = AgentContext(
            correlation_id=uuid.uuid4(),
            modality=ComplexityModality.COMPLEX,
            permission_mode=PermissionMode.AUTO,
            metadata={WORKSPACE_METADATA_KEY: str(tmp_path)},
        )

        result = await worker.run(
            _msg(
                MessageType.EXECUTION_REQUEST,
                {"step": {"action": "run", "command": ["python3", "-c", "pass"]}, "index": 0},
            ),
            ctx,
        )

        assert result.ok, result
        assert dry.last_invocation["workspace_path"] == str(tmp_path)

    async def test_the_declared_workspace_wins_over_the_constructor_default(
        self, tmp_path: Path
    ) -> None:
        """The task's own declaration is more specific than the root's default."""
        from paa.agents.reasoning import WORKSPACE_METADATA_KEY

        dry = DryRunSandbox()
        default = tmp_path / "default"
        default.mkdir()
        worker = WorkerCell(sandbox=dry, workspace=str(default))
        ctx = AgentContext(
            correlation_id=uuid.uuid4(),
            modality=ComplexityModality.COMPLEX,
            permission_mode=PermissionMode.AUTO,
            metadata={WORKSPACE_METADATA_KEY: str(tmp_path)},
        )

        result = await worker.run(
            _msg(
                MessageType.EXECUTION_REQUEST,
                {"step": {"action": "run", "command": ["python3", "-c", "pass"]}, "index": 0},
            ),
            ctx,
        )

        assert result.ok, result
        assert dry.last_invocation["workspace_path"] == str(tmp_path)


class TestWorkerBackendFact:
    """#87: the success path carries the backend it actually ran on.

    The dry-run sandbox answers a canned ``exit_code=0`` — the success path
    is exactly where a planning-only step is indistinguishable from real
    execution, so the backend/isolation facts must survive the result's
    telemetry for the ledger's step rows to make ``dry-run`` derivable.
    """

    async def test_the_dry_run_success_carries_backend_and_isolation(self) -> None:
        dry = DryRunSandbox()
        worker = WorkerCell(sandbox=dry)

        result = await worker.run(
            _msg(
                MessageType.EXECUTION_REQUEST,
                {"step": {"action": "run", "command": ["python3", "-c", "pass"]},
                 "index": 0},
            ),
            _ctx(ComplexityModality.STANDARD),
        )

        assert result.ok, result
        assert result.telemetry["backend"] == "dryrun"
        assert result.telemetry["isolation_level"] == "NONE"
