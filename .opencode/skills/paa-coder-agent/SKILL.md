---
name: paa-coder-agent
description: Use when working on src/paa/coder, the agent loop, the coder's tool policy, or the `paa agent` command in this repository.
---

# The coder agent

Read `src/paa/coder/__init__.py` first: the pieces are deliberately decoupled, and
`coder/agent.py::CoderAgent.build()` is what wires them: a real `Runtime` +
`coder/runtime_tools.py` + `RouterToolCallingModel` + `AgentLoop`.

## Position: the preliminary loop

The coder is the fallback coding loop a run reaches for when **no external harness is
attached**. It stays deliberately small. External harnesses arrive through `paa record`
(the flight recorder mediating their tool calls) and `paa thread` (the control plane
that swaps them mid-task), never by growing this loop.
`CODING_FALLBACK_PIPELINE = "coder.tool-loop"` in `pipelines/registry.py` is the
machine-readable statement, pinned by `tests/pipelines/test_registry.py`.

## The model seam is constrained JSON, not native tool calls

`coder/model_adapter.py` asks the router for a `{text, tool_calls[]}` object conforming
to a schema whose tool names are an `enum`; `ModelProvider.complete_structured` does the
validate-and-repair. No provider surface accepts a catalogue of callable tools - the
only `tools` payload in `models/` is Anthropic's single synthetic structured-output
tool. Native tool calling, if added, belongs inside `RouterToolCallingModel`.

`ModelTurn.tokens` is always 0 on this path (`complete_structured` returns a dict and
drops usage numbers), so `AgentLoop(max_tokens=...)` never trips. Bound runs with
`max_steps`.

## Policy and memory rules

- **Tool names must match the policy globs.** `submit_task`/`run_task`/`remember_fact`
  match none of `DEFAULT_MUTATING_TOOLS`, which is why `CoderAgent.build` passes
  `mutating_tools=(*DEFAULT_MUTATING_TOOLS, *MUTATING_RUNTIME_TOOLS)`. A new mutating
  tool must be added to that tuple or it is read-only by accident.
- ASK mode standing-allows `READ_ONLY_TOOLS`; only state-changing calls prompt. An
  explicit deny still wins (precedence step 1), and PLAN refuses the mutating tools.
- **Memory writes go through the cold lake** (ADR-0022): `remember_fact` files the
  assertion as a `cold_lake_signals` row, and whichever of the tool or the daemon claims
  it first writes the facts in the transaction that marks it processed. Never write
  `hot_serving_active_facts` directly - that is not rebuildable by replay.

## Testing

Inject a scripted model rather than a provider. `tests/integration/conftest.py`'s
`ScriptedModel` answers by schema shape and records calls (the reference for
agent-shaped tests); `tests/coder/test_agent.py` has a different scripted model that
emits `ModelTurn`s. `EchoProvider` cannot drive a plan.

Provider choice is entirely `PAA_MODELS__*`; the command names no vendor. `paa agent
--list-tools` gives the catalogue without spending a token, and without `--yes` an
ASK-ed call auto-denies when there is no confirm callback.
