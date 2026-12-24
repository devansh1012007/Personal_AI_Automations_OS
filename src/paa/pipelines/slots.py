"""Manifest-shaped declarations for the in-process pipelines (C6.4 / P1.5).

ADR-0052 fixes the manifest's parse contract for *installed* pipelines;
the in-process built-ins have no ``pipeline.toml`` to parse, but the
overlay loader (:mod:`paa.pipelines.overlay`) needs exactly the shapes
that contract fixes — the capability ask, the limits, the typed params,
the declared slots — to check an overlay against. This module states
those declarations in code, one per registered in-process pipeline, in
the manifest's own vocabulary, so "tighten-only" means the same thing
for a built-in configured by overlay and for an installed package
configured by overlay: the overlay is validated against the pipeline's
declared ask, never against what it happens to reach at runtime.

The declarations are deliberately *declarations*, not a second source of
truth about behaviour: ``builtin.chat``'s ``recall_k`` default restates
``ChatSettings.recall_k``'s, and a drift between them is a bug in this
file, pinned by the tests. What the declaration adds that the class
attributes (``capabilities``, ``limits``) cannot: the params schema with
ranges, the slot interfaces, and the manifest-shaped capability ask
(roles for ``think``, tool names for ``use_skill``) that an overlay
narrows.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from paa.pipelines.base import RunLimits

__all__ = [
    "BUILTIN_DECLARATIONS",
    "CONTEXT_PROVIDER_INTERFACE",
    "ParamSpec",
    "PipelineDeclaration",
    "SlotDeclaration",
    "builtin_context_provider",
    "declaration_for",
    "interface_for_ref",
    "register_context_provider",
    "resolve_context_provider",
]


# ---------------------------------------------------------------------------
# The declaration shapes
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ParamSpec:
    """One declared ``[params]`` entry: a typed, ranged knob.

    ``type`` is the manifest's closed set (``int``/``bool``/``str``);
    ``minimum``/``maximum`` bound the int range the way the manifest's
    ``min``/``max`` do. A param without a range accepts any value of its
    type — the declaration is the contract, and a knob the pipeline
    genuinely does not bound says so by leaving the bounds ``None``.
    """

    type: str
    default: Any
    minimum: int | None = None
    maximum: int | None = None
    description: str = ""


@dataclass(frozen=True, slots=True)
class SlotDeclaration:
    """One declared ``[slots]`` entry: a named, typed part to swap.

    ``interface`` is the contract the replacement must satisfy
    (``agent/1``, ``context-provider/1``); ``default`` is the ref the
    pipeline ships with, in the manifest's ref syntax (``builtin:packet``,
    ``agent:critic``, ``none``).
    """

    name: str
    interface: str
    default: str
    description: str = ""


@dataclass(frozen=True, slots=True)
class PipelineDeclaration:
    """One in-process pipeline's manifest-shaped ask.

    The closed vocabulary of ADR-0052's ``[pipeline]``/``[capabilities]``
    /``[limits]``/``[params]``/``[slots]`` sections, stated in code:
    the overlay loader validates against this and only this.

    ``resume`` and ``evidence_tier`` carry the two facts the external-
    harness spec (§6) adds to that vocabulary: whether the pipeline can
    honour the replay contract (``journal``) or honestly cannot
    (``none`` — the host refuses to mark such a run recoverable), and
    the honesty tier of the evidence it produces (``T1`` observed,
    ``T2`` mediated, ``T3`` contained; the in-process built-ins are
    ``in-process`` — they are not adapters over a foreign mind).

    ``goal_contract`` carries the one fact the vocabulary above has no
    section for: the grammar of the goal itself, for a pipeline whose
    goal is not free text. It is the single source for the shape —
    ``pipeline inspect`` renders it and both doors' parse refusals embed
    it — because a shape stated only in docstrings and refusal strings
    is a shape an operator cannot learn from any surface (#139). It is
    deliberately outside ADR-0052's manifest sections: the closed
    ``[...]`` set is an installed-package contract, and this field is
    stated in code by the in-process declarations only, so manifest
    parsing is untouched. ``None`` (the default) is the honest value
    for a free-text goal: there is no grammar to state.
    """

    name: str
    version: str
    requires_runtime: str
    description: str
    capabilities: Mapping[str, Any] = field(default_factory=dict)
    limits: RunLimits = field(default_factory=RunLimits)
    params: Mapping[str, ParamSpec] = field(default_factory=dict)
    slots: Mapping[str, SlotDeclaration] = field(default_factory=dict)
    trust: str = "builtin"
    resume: str = "journal"
    evidence_tier: str = "in-process"
    #: The goal's grammar (shape plus a concrete example) when the goal
    #: is not free text; ``None`` when it is. Rendered by ``pipeline
    #: inspect`` and embedded in the doors' parse refusals — one source.
    goal_contract: str | None = None


# ---------------------------------------------------------------------------
# The context-provider registry (chat's swappable slot, resolved by ref)
# ---------------------------------------------------------------------------

#: The provider signature chat's slot demands: the packet compiler the
#: loop hands candidates to. Same shape as
#: :func:`paa.chat.context_bundle.build_context_bundle`, stated as a
#: callable so an overlay's replacement is a function, not a subclass.
ContextProvider = Callable[..., Any]


def builtin_context_provider(
    *,
    persona: str,
    recalled_facts: list[dict[str, Any]],
    recent_turns: list[dict[str, Any]],
    token_ceiling: int,
    query: str | None = None,
) -> Any:
    """The default ``builtin:packet`` ref: the shipped bundle compiler.

    ``query`` (issue #142) is the question the turn is being answered for;
    the compiler scores each fact's relevance against it, and a ``None``
    query keeps the historical flat relevance.
    """
    from paa.chat.context_bundle import build_context_bundle

    return build_context_bundle(
        persona=persona,
        recalled_facts=recalled_facts,
        recent_turns=recent_turns,
        token_ceiling=token_ceiling,
        query=query,
    )


_PROVIDERS: dict[str, ContextProvider] = {"builtin:packet": builtin_context_provider}

#: The interface a context-provider ref implements, declared with the ref. A
#: callable's signature cannot say which slot interface it satisfies, and a
#: runtime check would be too late — ADR-0052 refuses a bad ref at load.
CONTEXT_PROVIDER_INTERFACE = "context-provider/1"
_AGENT_REF_INTERFACE = "agent/1"
_REF_INTERFACES: dict[str, str] = {"builtin:packet": CONTEXT_PROVIDER_INTERFACE}


def register_context_provider(ref: str, provider: ContextProvider) -> None:
    """Register a context provider under a manifest-shaped ref.

    The host (or a test) owns what a ref resolves to; the registry only
    holds the mapping. Registering an existing ref replaces it — the
    operator's later word wins, the same rule the settings cascade uses.
    """
    if not ref or ":" not in ref:
        raise ValueError(
            f"a context provider ref must be manifest-shaped ('prefix:name'), got {ref!r}"
        )
    _PROVIDERS[ref] = provider
    _REF_INTERFACES[ref] = CONTEXT_PROVIDER_INTERFACE


def interface_for_ref(ref: str) -> str | None:
    """The interface ``ref`` declares, or ``None`` when nobody declares one."""
    known = _REF_INTERFACES.get(ref)
    if known is not None:
        return known
    prefix, sep, name = ref.partition(":")
    if sep and prefix == "agent" and name:
        return _AGENT_REF_INTERFACE
    return None


def resolve_context_provider(ref: str) -> ContextProvider:
    """Resolve a ref, or raise naming the ref and the registered ones."""
    try:
        return _PROVIDERS[ref]
    except KeyError:
        known = ", ".join(sorted(_PROVIDERS)) or "(none)"
        raise ValueError(
            f"unknown context provider ref {ref!r}; registered: {known}"
        ) from None


# ---------------------------------------------------------------------------
# The declarations
# ---------------------------------------------------------------------------


def _builtin_declaration() -> PipelineDeclaration:
    """``builtin.plan-execute-critique``: five agent slots, no params.

    The five capabilities restate ``_BUILTIN_CAPABILITIES`` in the
    manifest's vocabulary; the slot defaults restate the orchestrator's
    construction wiring (``StageAgents``'s fields). A ``none`` default is
    the honest statement for a stage the shipped configuration disables.
    """

    def _agent_slot(role: str) -> SlotDeclaration:
        return SlotDeclaration(
            name=role,
            interface="agent/1",
            default=f"agent:{role}",
            description=f"the {role} stage agent",
        )

    return PipelineDeclaration(
        name="builtin.plan-execute-critique",
        version="4.1.0",
        requires_runtime=">=4.1,<5",
        description="hydrate, plan, policy, execute steps with critique and retry, commit",
        capabilities={
            "call_agent": ["context_builder", "planner", "policy", "worker", "critic"],
            "commit": True,
        },
        limits=RunLimits(),
        slots={
            "context_builder": _agent_slot("context_builder"),
            "planner": _agent_slot("planner"),
            "policy": _agent_slot("policy"),
            "worker": _agent_slot("worker"),
            "critic": _agent_slot("critic"),
        },
    )


def _chat_declaration() -> PipelineDeclaration:
    """``builtin.chat``: the context-provider slot and the turn knobs."""
    return PipelineDeclaration(
        name="builtin.chat",
        version="4.1.0",
        requires_runtime=">=4.1,<5",
        description="one conversational turn: recall, bundle, think, remember",
        capabilities={
            "think": {"roles": ["assistant"]},
            "recall": True,
            "remember": True,
            # C8.4: the extension surface's door. The loop honours the
            # ``@use-skill`` directive when the host mints the extended
            # grant set — an overlay may narrow this to False to forbid
            # skill calls on a chat pipeline, the same tighten-only rule
            # every other capability follows.
            "use_skill": True,
        },
        params={
            "recall_k": ParamSpec(
                type="int", default=5, minimum=0, maximum=50,
                description="semantic facts a turn's recall may consult",
            ),
            "last_k_turns": ParamSpec(
                type="int", default=6, minimum=0, maximum=100,
                description="how many of this session's recent turns the bundle carries",
            ),
            "tokens_budget": ParamSpec(
                type="int", default=0, minimum=0,
                description=(
                    "hard token ceiling for the context bundle; "
                    "0 = the context engine's planner ceiling"
                ),
            ),
        },
        slots={
            "context_provider": SlotDeclaration(
                name="context_provider",
                interface="context-provider/1",
                default="builtin:packet",
                description="assembles the turn's context packet from persona, facts and turns",
            ),
        },
    )


def _coder_declaration() -> PipelineDeclaration:
    """``coder.tool-loop``: the preliminary coding loop, re-scoped (C8.3).

    Position, per SPEC 2 Wave 8: this is **the fallback coding loop when
    no external harness is attached** — deliberately small, per the
    owner's direction ("not overkill, just enough to add features to the
    OS"). It is not a competitor to the coding harnesses the moat is
    built on: an external harness (Claude Code, Codex, Cursor, …) enters
    through :mod:`paa.recorder` (``paa record`` — the flight recorder
    mediating its tool calls) or :mod:`paa.thread` (``paa thread`` — the
    control plane that swaps harnesses mid-task), never by growing this
    loop. The declaration is where that position is machine-readable:
    ``paa pipeline inspect coder.tool-loop`` is the selection surface.

    The knobs themselves are unchanged by the re-scope: the step/token
    knobs, tool allowlist by host. The tool names an overlay may narrow
    are the coder loop's standard set; the host's per-run tool wiring is
    the superset an overlay trims.
    """
    return PipelineDeclaration(
        name="coder.tool-loop",
        version="4.1.0",
        requires_runtime=">=4.1,<5",
        description=(
            "the preliminary coding loop: the in-process fallback when no "
            "external harness is attached — deliberately small; external "
            "harnesses arrive via paa record / paa thread, not by growing "
            "this loop"
        ),
        capabilities={
            "think": {"roles": ["worker"]},
            "use_skill": [
                "read_file", "glob", "grep", "write_file", "edit_file",
                "bash", "git_commit",
            ],
        },
        params={
            "max_steps": ParamSpec(
                type="int", default=25, minimum=1, maximum=100,
                description="the step ceiling per run",
            ),
            "max_tokens": ParamSpec(
                type="int", default=0, minimum=0,
                description="the token budget per run; 0 = unbounded at this layer",
            ),
        },
    )


def _observe_declaration() -> PipelineDeclaration:
    """``builtin.observe``: the T1 observer adapter, pipeline #4 (P1.4/C7.1).

    The external-harness spec's honesty row, in manifest vocabulary: an
    observed CLI is a pipeline whose mind PAA does not control, so the
    declaration asks for **no** capabilities (there is nothing to grant —
    the host runs the child and records what it sees), the evidence tier
    is the adapter's own ``T1``, and ``resume = "none"`` is the honest
    statement the spec §6 requires: the host refuses to mark such a run
    recoverable, and the crash classifier's job is to *name the state the
    workspace was left in*, never to promise a resume.
    """
    return PipelineDeclaration(
        name="builtin.observe",
        version="4.1.0",
        requires_runtime=">=4.1,<5",
        description=(
            "the T1 observer: run any CLI in a workspace, record the manifest "
            "diff, git changes and transcript, classify the state after a crash"
        ),
        capabilities={},
        params={
            "timeout_s": ParamSpec(
                type="int", default=600, minimum=1, maximum=86400,
                description="the observed run's wall-clock budget in seconds",
            ),
            "memory_mb": ParamSpec(
                type="int", default=512, minimum=16, maximum=65536,
                description="the observed child's memory ceiling in MB",
            ),
            "transcript_cap_kb": ParamSpec(
                type="int", default=2048, minimum=1, maximum=65536,
                description=(
                    "per-stream transcript cap in KiB; beyond it the bundle "
                    "carries the head and says it was truncated"
                ),
            ),
        },
        resume="none",
        evidence_tier="T1",
    )


def _improve_declaration() -> PipelineDeclaration:
    """``improve.reflection-loop``: the guarded self-improvement cycle (C8.1).

    SPEC 2 Wave 8's flagship row, stated in manifest vocabulary. The
    capability ask is the design's own honesty line made
    machine-readable: **``commit`` and nothing else** — no ``think``, no
    ``use_skill``, no ``recall`` — because the loop is model-free end to
    end (reflection is the Weekly Reflection Engine's own analysis over
    the ledger; validation is gate-command exit codes; the gate is a
    human's answer). A loop that grew a model-opinionated gate would have
    to widen this ask, and the determinism rule (SPEC 2 §9: "no gate is
    ever model-decided") forbids exactly that widening.

    The two declared knobs bound the deterministic halves: the
    reflection window the engine reads, and the per-command wall budget
    the validator grants. The honesty line the module docstrings carry
    rides here too: prototypical few-shot classification ≠ gradient
    meta-learning (ADR-0017) — this loop is not meta-learning at all.
    """
    return PipelineDeclaration(
        name="improve.reflection-loop",
        version="4.1.0",
        requires_runtime=">=4.1,<5",
        description=(
            "the guarded self-improvement cycle: reflection over the real "
            "ledger, a deterministic patch proposal, validation by the "
            "repository's own gate commands, a human gate, and a commit "
            "that lands only as an attested change bundle (C7.2) behind "
            "the host-git integrity gate"
        ),
        capabilities={"commit": True},
        params={
            "window_days": ParamSpec(
                type="int", default=7, minimum=1, maximum=366,
                description="the reflection window the engine analyses, in days",
            ),
            "validation_timeout_s": ParamSpec(
                type="int", default=300, minimum=1, maximum=86400,
                description="per-command wall budget for the validation gates, in seconds",
            ),
        },
    )


def _manager_declaration() -> PipelineDeclaration:
    """``builtin.manager``: the composition manager, layer 4 (C8.2).

    The manager decomposes a task into delegations and runs each on its
    worker pipeline through ``ctx.sub_run`` — budget halving, recursion
    guard, journalled child results. The ``sub_run`` ask lists the
    built-in workers it is intended to delegate to (the ask's detail,
    the same way ``think``'s roles are); the *enforced* boundaries are
    the grant, the registry, the mandate's pipeline scope and the
    host-minted runners, in that order. The limits restate
    ``ManagerPipeline.limits`` — the spec's own example manifest values
    (``max_sub_runs = 2`` foremost: a manager may delegate twice, and
    each delegation halves into the child) — and a drift between the two
    statements is a bug in this file, pinned by the tests.

    ``goal_contract`` is the manager's third restated fact: the goal is
    the operator's decomposition as JSON, and the field carries the
    one operator-facing statement of that grammar — shape and a
    concrete example — that ``pipeline inspect`` renders and both
    doors' parse refusals embed. The prose shape in
    :class:`~paa.pipelines.compose.ManagerPipeline`'s docstring and
    ``_delegations_of``'s field checks are the behavioural halves; this
    field is the surface half, and they are kept one fact by the tests.
    """
    return PipelineDeclaration(
        name="builtin.manager",
        version="4.1.0",
        requires_runtime=">=4.1,<5",
        description=(
            "the composition manager: decompose a task into delegations and "
            "run each on its worker pipeline — budget halving, recursion "
            "guard, journalled child results (layer 4)"
        ),
        goal_contract=(
            # The one statement of the goal grammar — shape plus an
            # example — that inspect and both doors' refusals render;
            # the example's goal echoes issue #139's own repro so the
            # operator who hit the refusal recognises theirs in it.
            '{"delegations": [{"pipeline": ..., "goal": ..., '
            '"input"?: ...}]} '
            '(example: {"delegations": [{"pipeline": "builtin.chat", '
            '"goal": "answer two questions"}]})'
        ),
        capabilities={
            "sub_run": [
                "builtin.plan-execute-critique",
                "builtin.chat",
                "coder.tool-loop",
                "builtin.observe",
            ],
        },
        limits=RunLimits(
            max_tokens=200_000, max_wall_s=1800, max_calls=400, max_sub_runs=2
        ),
    )


def _mcp_host_declaration() -> PipelineDeclaration:
    """``builtin.mcp-host``: the externally-driven MCP session (W9-C9.4).

    P6's last adapter, pipeline #7: when an external harness drives PAA
    through ``paa mcp serve``, that session **is** a pipeline run — it
    gets a lineage and ``PIPELINE_RUN_*`` rows through the accounting
    wrapper in :mod:`paa.mcp.host`, which serves the six policy-checked
    tools of :mod:`paa.mcp.server` UNCHANGED. The two declared facts
    follow the spec §6 row for ``mcp-host``: ``resume = "none"`` (an
    MCP session is not journalled for replay — each turn is its own
    request/response — and the host refuses to mark such a run
    recoverable), and the tier is the honest one for an adapter whose
    evidence is the operator's transcript: **T2 for the mediated tool
    calls only** — every call the harness makes crosses the server's
    per-call policy gate and is journalled, while the session's outer
    shape is whatever the harness did and PAA does not control it.

    The capability ask restates the union of the six tools' own
    ``TOOL_MANIFEST`` rows (``think``/``recall``/``remember``, the chat
    turn's full set — ``sessions_list`` asks for nothing), pinned
    against the manifest by test so a tool whose row grows a capability
    widens this ask as a review conversation, not a drift. The limits
    are unbounded because the session is externally paced: the
    disciplines that actually bind are the server's own per-call policy
    gate and tool caps, and declaring numbers here would be a ceiling
    nothing enforces. No params, no slots — the session has no knobs
    this facade can honour.
    """
    return PipelineDeclaration(
        name="builtin.mcp-host",
        version="4.1.0",
        requires_runtime=">=4.1,<5",
        description=(
            "the externally-driven MCP session: serve the six "
            "policy-checked tools to an external harness over stdio and "
            "journal the session boundary (T2 for the mediated tool calls "
            "only; resume='none' — an MCP session is not replayable)"
        ),
        capabilities={
            "think": {"roles": ["assistant"]},
            "recall": True,
            "remember": True,
        },
        resume="none",
        evidence_tier="T2",
    )


def _acp_client_declaration() -> PipelineDeclaration:
    """``builtin.acp-client``: the T2 ACP mediator, pipeline #8 (spec §6 P6).

    PAA spawns an external ACP agent behind a :class:`~paa.sandbox.base.
    SandboxSession` and mediates the two things the agent can ask of its
    client — ``session/request_permission`` (answered by the deterministic
    :class:`~paa.coder.permissions.ToolPermissionPolicy`, never a model)
    and ``fs/read_text_file`` (answered from the jailed workspace) —
    journaling every mediated ask and read (the T2 evidence the
    ADR-0060 vocabulary names). The three declared facts follow the
    spec §6 row for ``acp-client``:

    * the capability ask is **empty** — there is nothing to grant. The
      adapter's boundary work (mediation, journalling) is its own; an
      agent's *mind* is foreign and PAA does not think, recall or commit
      on its behalf (ADR-0051: declare, never widen);
    * ``resume = "none"`` — PAA does not control the agent's loop, so
      the run cannot honour the replay contract and the host refuses to
      mark it recoverable;
    * the tier is **T2 for the mediated actions only** — every permission
      ask and file read the agent makes crosses the mediated boundary and
      is journalled, while whatever the agent does natively inside its own
      process is unobserved, and the declaration does not pretend
      otherwise.

    The knobs bound the exchange: the agent command to spawn (required —
    an unconfigured run refuses by name, it does not guess an agent),
    the one exchange's wall budget and the child's memory ceiling.
    """
    return PipelineDeclaration(
        name="builtin.acp-client",
        version="4.1.0",
        requires_runtime=">=4.1,<5",
        description=(
            "the T2 ACP-client mediator: spawn a configured external ACP "
            "agent in the sandbox for one exchange, mediate its permission "
            "asks and file reads, journal the boundary (T2 for the "
            "mediated actions only; resume='none' — the agent's loop is "
            "not PAA's to replay)"
        ),
        capabilities={},
        params={
            "agent_command": ParamSpec(
                type="str", default="",
                description=(
                    "the ACP agent's command line to spawn in the sandbox "
                    "(shlex-split); a run without it refuses"
                ),
            ),
            "timeout_s": ParamSpec(
                type="int", default=600, minimum=1, maximum=86400,
                description="the one exchange's wall-clock budget in seconds",
            ),
            "memory_mb": ParamSpec(
                type="int", default=512, minimum=16, maximum=65536,
                description="the spawned agent's memory ceiling in MB",
            ),
        },
        resume="none",
        evidence_tier="T2",
    )


BUILTIN_DECLARATIONS: dict[str, PipelineDeclaration] = {
    _builtin_declaration().name: _builtin_declaration(),
    _chat_declaration().name: _chat_declaration(),
    _coder_declaration().name: _coder_declaration(),
    _observe_declaration().name: _observe_declaration(),
    _manager_declaration().name: _manager_declaration(),
    _improve_declaration().name: _improve_declaration(),
    _mcp_host_declaration().name: _mcp_host_declaration(),
    _acp_client_declaration().name: _acp_client_declaration(),
}


def declaration_for(name: str) -> PipelineDeclaration | None:
    """The declaration of a registered in-process pipeline, or ``None``."""
    return BUILTIN_DECLARATIONS.get(name)
