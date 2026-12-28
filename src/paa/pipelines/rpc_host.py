"""The RPC pipeline host — ``paa-pipeline/1`` over a contained child's stdio.

P3 of docs/plans/2026-11-21-pipeline-platform-spec.md §5, and the third
user of the frozen protocol (ADR-0055): the in-process facade speaks it as
typed calls, the C8.6 sandboxed runner speaks its result vocabulary, and
this module speaks it **as a wire** — newline-delimited JSON-RPC 2.0 on
the child's stdin/stdout, UTF-8, one message per line, stderr reserved
for the child's free-form logging.

What is reused, and why
-----------------------
* **The framing kit, imported** (``encode_frame`` / ``read_frame`` /
  ``result_response`` / ``error_response`` from :mod:`paa.mcp.protocol`)
  — the C7.6 ACP precedent: a third encoder would be the drift the SPEC 2
  §10 mitigation exists to prevent. The child's raw chunks are fed into a
  bare :class:`asyncio.StreamReader` so the kit's own ``read_frame`` does
  the line reassembly and blank-line skipping; nothing about framing is
  restated here.
* **The sandbox session, not a private subprocess** —
  :meth:`paa.sandbox.base.Sandbox.open` returns the duplex child the C5.2
  contract built for exactly this shape (its docstring names the pipeline
  RPC host as a consumer): the env is the allowlist builder's, the cwd is
  the workspace jail, the wall clock is the session's lifetime deadline,
  stderr is drained by the session's own capped capture (a chatty child
  cannot wedge on a full pipe), and ``close()`` is the **whole-tree kill**
  — SIGTERM with a short grace, then SIGKILL, grandchildren included.
  Cancel's "grace then process-tree kill" is therefore this machinery,
  reused rather than rebuilt; the host adds only the protocol-level
  courtesy (send ``pipeline.cancel`` and wait) before it takes the kill.
* **The call journal and the replay table** — every journalled call is
  PROPOSED before the facade effect and COMPLETED/FAILED after
  (:class:`~paa.pipelines.journal.CallJournal`), and a replaying run is
  served from the record through :class:`~paa.pipelines.replay.ReplayView`
  with divergence, never resync (ADR-0050), exactly as the in-process
  facades do. The journal's method names are the facade's (``think``),
  not the wire's (``ctx.think``): a call's identity is
  transport-independent, which is what makes the frozen protocol's three
  users one population.

The wire's own rules (spec §5), restated as this module's contract:

* the capability tokens travel **out of band** — one JSON object in the
  ``PAA_PIPELINE_TOKENS`` environment variable, granted capabilities only
  — and every call carries ``{seq, token}``; a call whose token is absent
  or wrong is refused ``-32006``. The token is stripped from the params
  before anything is journalled: a fingerprint that included it would
  differ run-to-run (defeating divergence detection) and the token would
  ride the ledger (the one thing ADR-0051 forbids);
* ``ctx.use_skill`` is served but **not** journalled here — the spec's
  §3.2 table sends it through the existing ``TOOL_CALL_*`` vocabulary,
  which is the facade implementation's own journaling, not the
  transport's;
* ``ctx.now`` / ``ctx.random`` are journalled (they are the determinism
  aids — a resumed run must be served its recorded clock and entropy) and
  ``ctx.progress`` is not (the heartbeat is never journalled, and it
  carries no ``seq``);
* host-side budgets: ``max_calls`` and ``max_sub_runs`` are enforced per
  call (``-32001``), ``max_wall_s`` is the session's lifetime clock (an
  exhausted clock kills the tree and fails the run with
  :class:`~paa.core.errors.BudgetExceededError` — the error table's own
  "wall time" row); ``max_tokens`` is *not* enforceable at this layer
  because the transport never sees token counts — the facade's ``think``
  budget owns it, and a driver that needs the guarantee tightens it there;
* the v1 surface is the wire-shaped subset of the facade:
  ``think``, ``use_skill``, ``recall``, ``remember``, ``commit``,
  ``sub_run``, ``plan.submit``, ``now``, ``random``, ``progress`` — plus,
  since the interop wave (spec §6.1-§6.5), the three reshaped methods
  ``ctx.call_agent`` / ``ctx.gate`` / ``ctx.policy.check``, served as
  closed typed requests built from the frozen contract module
  (:mod:`paa.pipelines.rpc_contracts`). The protocol string is unchanged
  (``paa-pipeline/1``, ADR-0055): the new methods are additive vocabulary
  inside the frozen major, and an existing pipeline that never calls them
  is unaffected — the frames it always sent get the same answers.

The reshaped methods' own contract (spec §6.2-§6.4), as this module
implements it:

* **authority is host-derived** — the requests are closed (unknown
  fields, invalid enums, over-sized payloads and malformed identifiers
  are refused by the contract classes' ``parse``), and none of them
  accepts a caller-supplied sender, parent correlation id, mandate,
  permission mode, write scope, policy profile or human identity. The
  host binds what a dispatch needs into :class:`DispatchAuthority` /
  :class:`PolicyCheckContext` from the serving run, the declaration and
  the verified token's claims;
* **every reshaped call presents the §6.3 run-scoped bearer** in the
  same ``token`` param the capability nonces ride, verified through the
  :class:`~paa.pipelines.rpc_contracts.TokenVerifier` Protocol. With no
  verifier configured the host refuses ``-32019`` rather than serve an
  unauthenticated call; a verifier refusal maps to ``-32018`` with the
  controlled reason (``expired``/``revoked``/``unknown``/``cross_run``/
  ``rate_limited``) named — never the authority store's internals;
* **the dispatch seam** — the host has no orchestrator instance in its
  current wiring, so ``call_agent``'s dispatch goes through the
  host-owned :class:`CallAgentDispatcher` Protocol. The documented real
  wiring is the Workstream 1 dispatcher (``paa.agents.dispatch`` via the
  orchestrator's ``mediate_delegation`` path): the seam hands it the
  host-derived authority, and the manifest capability checks and
  delegation gates stay the dispatcher's — the package path cannot
  bypass them because it never leaves the dispatcher. The default
  refuses ``CALL_AGENT_UNAVAILABLE`` rather than improvise an authority
  it does not have;
* **the gate seam** — a package may open a gate; the answer arrives only
  through the operator path (the orchestrator's ``open_gate`` /
  ``clear_human_gate`` machinery). There is no wire method, param or
  result shape that approves, rejects or clears a gate, and the wire
  result is always ``parked``. The default sink mints a run-scoped gate
  id; emitting the operator-facing ``AWAITING_HUMAN_ATTESTATION`` row is
  the facade-adapter integration's wiring — a gate identity minted
  anywhere else would be a second gate authority, and the orchestrator
  owns that identity;
* **policy parity** — ``ctx.policy.check`` routes through
  ``compute_grants`` (the same grant policy function the run's own mint
  applied) in the default engine, so the wire answer and the native
  path's answer cannot disagree on identical input;
* **journal and limits** — the three are journalled calls: PROPOSED
  before execution, outcome after, params redacted first (bounded
  identifiers in clear; free-text bodies as digest + length only;
  credential-ish keys as digest only — and the bearer never reaches a
  row at all, it is a transport param stripped beside ``seq``). A
  repeated call id (the ``idempotency_key`` for ``call_agent``, the
  question digest for ``gate``, the ``action``+``resource`` pair for
  ``policy.check``) with a *different* request digest is a divergence:
  ``-32016`` and the run stops, like every divergence the host never
  resyncs. The same id with the *same* digest is served the recorded
  outcome without re-executing. An unknown outcome on resume is never
  auto-reissued (the D-6 rule, mirrored). Per-call limits: the contracts
  bound the request size, the host bounds the reply (``-32020``), a
  per-call wall clock (injectable clock) refuses a call that overruns
  it, the shared call-count budget counts the new methods, the call
  lock serialises them, and a nested ``call_agent`` on the same host is
  refused as the named ``recursion_depth`` budget — the delegation-depth
  authority itself is the dispatcher's own gate, reached through the
  seam. The wave's two remaining honest v1 deferrals, each stated where
  it lives: the Workstream 1 dispatch wiring (the default dispatcher
  refuses by name) and the operator-facing gate-row emission (the
  default sink mints a run-scoped id; ``AWAITING_HUMAN_ATTESTATION`` is
  the orchestrator's identity to mint). The gate-row deferral's host
  *acceptance* has nonetheless landed: the orchestrator-backed sink
  (``paa.agents.orchestrator.OrchestratorGateSink``, written in its own
  layer without importing this module) is pinned conformant to the
  runtime-checkable :class:`GateSink` seam and proven end-to-end over the
  real serving stack in ``tests/pipelines/test_rpc_gate_wiring.py`` —
  production emission activates the day a real caller constructs this
  host with that sink (the facade-adapter run door). Cross-restart
  idempotency-key
  dedup is closed: the PROPOSED row carries the call id, the driver
  folds an ``IdempotencyView`` from the journal beside the replay view,
  and a new-seq retry of a completed call is served from the record —
  with the same divergence halt for a same-id/different-request retry.

Declared effects (P-104 — an ADR-0055 §2-compliant additive extension:
new methods may be added within the frozen major): the child may serve
``ctx.effects.declare`` during the run — one journalled call with its
own ``seq``, params ``{"effects": [{"path", "action"}, ...]}`` — and
the host validates the whole declare through the shared validator
(:mod:`paa.pipelines.effects_declare`) against its own workspace jail,
mints the :class:`~paa.effects.spec.EffectSpec` itself (the child never
supplies ids or owners) and rides it on the declare row's own
``call_completed``, so the owner-must-be-call invariant holds trivially.
The v1 multiplicity is one effect per declare call (the seq stream is
the child's; a child declaring K effects pipelines K declare calls); a
larger list refuses the whole call by name. The final ``pipeline.run``
reply stays effect-free — enforced, not assumed: a reply carrying
declared effects fails the run with a reason naming the method, because
silently folding them away is exactly the pre-P-104 bug. The
blind spot is honest and by construction: a declare whose host died
before the wire carried it is unrecorded, and the coarse
workspace-manifest layer is the backstop that still sees that drift.

The child's stderr is captured by the session (capped, the same bound the
one-shot path applies) and surfaced on the host (:attr:`child_stderr`)
for the run's transcript consumers. It is deliberately **never
journalled**: a child's log can hold anything, the ledger's payloads are
pattern-scanned by the no-secrets conformance check, and "captured to the
transcript" must not become "written where a secret would fail the run".
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import time
import uuid
from collections.abc import Callable, Coroutine, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol, TypeVar, runtime_checkable

import structlog

from paa.core.errors import BudgetExceededError, SandboxError
from paa.effects.spec import EffectSpec
from paa.ledger.events import canonical_json
from paa.mcp.protocol import (
    encode_frame,
    error_response,
    read_frame,
    result_response,
    wire_code_for,
)
from paa.pipelines.base import (
    FACADE_RUNTIME_VERSION,
    PIPELINE_PROTOCOL,
    Capability,
    CapabilityNotGrantedError,
    CapabilitySet,
    InvalidCallParamsError,
    PipelineArtifact,
    PipelineCancelledError,
    PipelineDivergedError,
    PipelineError,
    PipelineResult,
    PipelineStatus,
    RunLimits,
    compute_grants,
)
from paa.pipelines.effects_declare import (
    DECLARE_METHOD,
    DeclaredEffectRefused,
    mint_declared_effect,
    parse_declared_effects,
    validate_against_jail,
)
from paa.pipelines.journal import CallJournal, fingerprint
from paa.pipelines.registry import _parse_runtime_range
from paa.pipelines.replay import (
    IdempotencyView,
    RecordedOutcome,
    ReplayAction,
    ReplayedCallFailedError,
    ReplayView,
)
from paa.pipelines.rpc_contracts import (
    CallAgentRequest,
    CallAgentResult,
    GateRequest,
    GateRequestResult,
    PolicyCheckRequest,
    PolicyCheckResult,
    RunScopedTokenClaims,
    TokenVerificationError,
    TokenVerifier,
)
from paa.pipelines.sandboxed import _RESULT_STATUSES, _bounded_summary, _metrics_of
from paa.pipelines.slots import PipelineDeclaration
from paa.sandbox.base import (
    Sandbox,
    SandboxResult,
    SandboxSession,
    SandboxSpec,
)

__all__ = [
    "BEARER_ENV",
    "CANCEL_GRACE_SECONDS",
    "HANDSHAKE_TIMEOUT_SECONDS",
    "RUN_TIMEOUT_SECONDS",
    "TOKENS_ENV",
    "CallAgentDispatcher",
    "DispatchAuthority",
    "DivergentRepeatError",
    "GateSink",
    "OutputTooLargeError",
    "PolicyCheckContext",
    "PolicyCheckEngine",
    "RpcCapabilityFacade",
    "RpcPipelineError",
    "RpcPipelineHost",
    "TokenAuthUnavailableError",
    "TokenRefusedError",
]

log = structlog.get_logger(__name__)

#: The wall-clock budget one RPC run grants the child when neither the
#: declaration's ``max_wall_s`` nor the constructor names one — the same
#: role and the same number the sandboxed adapter grants an installed run,
#: so "what a run may expect" does not depend on which transport launched it.
RUN_TIMEOUT_SECONDS = 120.0

#: How long the handshake waits for ``pipeline.initialize``'s reply before
#: the child is declared unresponsive. Generous on purpose: a cold-starting
#: pipeline (an interpreter importing its own dependencies) is slow, not
#: broken, and refusing it here would punish exactly the heavyweight
#: out-of-process pipelines the wire exists to serve.
HANDSHAKE_TIMEOUT_SECONDS = 30.0

#: The courtesy window ``cancel`` gives the child to stop itself after
#: ``pipeline.cancel`` before the process-tree kill lands. The spec's own
#: grace rule: a well-behaved child flushes and exits; the rest is SIGKILL.
CANCEL_GRACE_SECONDS = 5.0

#: The single-frame ceiling the reassembly buffer enforces. A frame is one
#: NDJSON line (the child SDK's ``json.dumps(...) + "\n"`` reply shape,
#: unbounded on the writing side), and a legitimate payload — a large
#: recall batch, a metrics blob — stays far under this. A frame past it is
#: the child breaking the wire contract, and it is named as such (see the
#: read loop) instead of being folded into "the child exited".
_MAX_FRAME_BYTES = 1024 * 1024

#: The named reason the read loop records when a frame blows the ceiling:
#: the run's verdict, not a generic dead-stream fold.
_FRAME_OVERFLOW_REASON = (
    "the child wrote a frame larger than the "
    f"{_MAX_FRAME_BYTES}-byte frame ceiling; the run stops at the "
    "transport, not the pipeline"
)

#: The environment variable the tokens ride — the child SDK's own constant
#: (``paa_pipeline.TOKENS_ENV``), restated by name because the host must
#: not import the child SDK: the no-``paa`` boundary runs both directions.
TOKENS_ENV = "PAA_PIPELINE_TOKENS"

#: The environment variable the §6.3 run-scoped bearer rides (the child
#: SDK's own ``paa_pipeline.BEARER_ENV``, restated by name for the same
#: boundary reason). A different credential from ``TOKENS_ENV``: that one
#: maps capability name → nonce for the legacy methods; this one is the
#: single bearer the three reshaped methods present. The host does not
#: mint it — minting is the integration's ``TokenLedger`` work, handed
#: here as the ``run_bearer`` launch fact — and the value never reaches a
#: log, a journal row or this module's code paths beyond the launch env.
BEARER_ENV = "PAA_RUN_BEARER"

#: The pipeline-platform wire code the JSON-RPC reserved table does not
#: name: a transport-level fault of the RPC host itself (a child that
#: died, answered out of contract, or never answered). Follows the
#: in-tree convention of extending past the spec's frozen
#: ``-32001..-32008`` run for platform errors (-32009 MCP auth,
#: -32012/-32013/-32014 manifest/selection/sandboxed).
_RPC_TRANSPORT_WIRE_CODE = -32015


class RpcPipelineError(PipelineError):
    """The RPC transport could not drive the pipeline as contracted."""

    wire_code = _RPC_TRANSPORT_WIRE_CODE


#: The wire codes the reshaped methods (spec §6.2-§6.4) refuse with. They
#: continue the in-tree convention of extending past the spec's frozen
#: ``-32001..-32008`` run for platform errors: ``-32009`` (MCP auth),
#: ``-32010`` (recorder frame), ``-32011`` (publish), ``-32012..-32015``
#: (manifest/selection/sandboxed/this transport) are taken, so the reshaped
#: surface takes the next free slots. Why these classes live here and not in
#: :mod:`paa.pipelines.base`: the base error table is coordinator-owned and
#: frozen for the duration of the interop wave (two parallel agents build
#: against it), and all three refusals are transport-specific facts —
#: idempotency-key divergence, bearer verification and reply bounding exist
#: only on the wire — so the wave's own module is the honest home, the same
#: precedent ``-32015`` set.
_DIVERGENT_REPEAT_WIRE_CODE = -32016
_TOKEN_REFUSED_WIRE_CODE = -32018
_TOKEN_AUTH_UNAVAILABLE_WIRE_CODE = -32019
_OUTPUT_TOO_LARGE_WIRE_CODE = -32020


class DivergentRepeatError(PipelineError):
    """A repeated call id arrived with a different request digest (-32016).

    Spec §6.4: a repeated call id (the ``idempotency_key`` for
    ``ctx.call_agent``, the question digest for ``ctx.gate``, the
    ``action``+``resource`` pair for ``ctx.policy.check``) whose request
    digest differs from the one already recorded under that id is a
    divergence — the record can no longer speak for which request the
    outcome belongs to — and it halts the run, the same never-resync rule
    the replay table enforces for transport-level divergence (ADR-0050).
    """

    wire_code = _DIVERGENT_REPEAT_WIRE_CODE

    def __init__(self, call_id: str, recorded_digest: str, actual_digest: str) -> None:
        super().__init__(
            "a repeated call id carries a different request digest; the run "
            "stops and never resyncs (the record cannot say which request "
            "the recorded outcome belongs to)",
            call_id=call_id,
            recorded_digest=recorded_digest,
            actual_digest=actual_digest,
        )
        self.call_id = call_id
        self.recorded_digest = recorded_digest
        self.actual_digest = actual_digest


class TokenRefusedError(PipelineError):
    """The presented run-scoped bearer failed verification (-32018).

    Every :class:`~paa.pipelines.rpc_contracts.TokenVerificationError`
    reason maps to this one code — the reason (``expired``, ``revoked``,
    ``unknown``, ``cross_run``, ``rate_limited``) rides the message and
    the error details, and nothing else about the authority store's
    decision crosses the wire. A call that presents no bearer at all is
    the ``unknown`` reason: there is nothing to distinguish it from a
    forged one, and the wire must not teach the difference.
    """

    wire_code = _TOKEN_REFUSED_WIRE_CODE

    def __init__(self, reason: str) -> None:
        super().__init__(
            f"the run-scoped token was refused: {reason}", reason=reason
        )
        self.reason = reason


class TokenAuthUnavailableError(PipelineError):
    """No TokenVerifier is configured; the host cannot authenticate (-32019).

    Fail-closed by design: a host without the §6.3 authority must not
    serve the reshaped methods on trust, because the run-scoped token is
    the only thing binding a wire call to one package and one run.
    """

    wire_code = _TOKEN_AUTH_UNAVAILABLE_WIRE_CODE


class OutputTooLargeError(PipelineError):
    """A call's wire result exceeded the host's output bound (-32020).

    Spec §6.4's output-size limit: the request size is the contracts'
    bound, the reply size is the host's — a result past the bound is
    refused (and journalled FAILED) rather than truncated, because a
    silently truncated result is a lie the replay table would serve back
    forever.
    """

    wire_code = _OUTPUT_TOO_LARGE_WIRE_CODE


class _FrameOverflowError(Exception):
    """One frame past the host's ceiling, upgraded from the kit's skip.

    The shared framing kit answers an oversized line by skipping it and
    resyncing — the right resilience rule for an MCP session's chatty
    stream, wrong for a run's one reply per request: a dropped frame here
    is the answer, silently lost, and the run would stall to the wall
    clock instead. The host's reader re-raises the overflow as this fault
    so the run's verdict names the frame that broke the wire.
    """


class _CeilingReader:
    """The readline surface the framing kit reads, with the ceiling armed.

    Wraps the reassembly buffer so the kit's own overflow-skip never
    engages on this transport: a ``readline`` past :data:`_MAX_FRAME_BYTES`
    re-raises as :class:`_FrameOverflowError` (not a ``ValueError``, which
    the kit is contractually allowed to swallow) and the read loop turns
    it into the run's named verdict. Every other read — EOF, blank lines,
    header framing — passes through untouched.
    """

    def __init__(self, reader: asyncio.StreamReader) -> None:
        self._reader = reader

    async def readline(self) -> bytes:
        try:
            return await self._reader.readline()
        except ValueError as exc:
            raise _FrameOverflowError(str(exc)) from exc


def _range_satisfied(range_text: str, version: str) -> bool:
    """Whether ``version`` satisfies a ``>=4.1,<5``-shaped range.

    The clause parser is the registry's own (imported, not restated, so
    the two cannot disagree about what a range *is*); the comparison is
    the padded tuple comparison the install/publish doors give the same
    declared bounds (a bound of ``4.1`` means ``4.1.*`` — both sides are
    padded to the longer shape before comparing, so a 2-part
    :data:`FACADE_RUNTIME_VERSION` satisfies a 3-part bound instead of
    losing to tuple shape alone). The spec's rule: the host refuses a
    pipeline whose declared range excludes the facade version — at run
    time, before any child is launched, because launching a child the
    host must immediately refuse is a waste of the launch and a lie about
    the handshake.
    """
    try:
        clauses = _parse_runtime_range(range_text)
        have = tuple(int(part) for part in version.split("."))
    except ValueError:
        return False
    for op, bound in clauses:
        size = max(len(have), len(bound))
        have_p = have + (0,) * (size - len(have))
        bound_p = bound + (0,) * (size - len(bound))
        cmp = (have_p > bound_p) - (have_p < bound_p)
        if op == ">=" and cmp < 0:
            return False
        if op == "<=" and cmp > 0:
            return False
        if op == ">" and cmp <= 0:
            return False
        if op == "<" and cmp >= 0:
            return False
        if op == "==" and cmp != 0:
            return False
    return True


class RpcCapabilityFacade(Protocol):
    """The wire-shaped subset of the facade the RPC host forwards to.

    A structural subset of
    :class:`~paa.pipelines.base.CapabilityFacade` — every in-process
    facade implementation satisfies it — carrying exactly the operations
    whose parameters and results are JSON-shaped today (the module
    docstring names the three that are not, and why they answer
    ``-32601`` until the facade-adapter integration reshapes them).
    """

    async def think(
        self,
        prompt: str,
        *,
        schema: Mapping[str, Any] | None = None,
        role: str = "worker",
        budget: int | None = None,
    ) -> dict[str, Any]: ...

    async def use_skill(self, name: str, args: Mapping[str, Any]) -> str:
        """Execute one skill — the ADR-0051 classification exception.

        The transport journals no ``PIPELINE_CALL_*`` row for this call
        and consults no replay table for it: the implementation's
        ``TOOL_CALL_*`` vocabulary and its fold own both the record and
        the recovery classification (replay.py's purity statement agrees).
        The body stays ``...`` — the protocol's return contract is what
        the strict-mypy gate pins.
        """
        ...

    async def recall(self, query: str, *, k: int = 10) -> list[dict[str, Any]]: ...

    async def remember(self, fact: Mapping[str, Any]) -> None: ...

    async def submit_plan(self, steps: Sequence[Mapping[str, Any]]) -> None: ...

    async def commit(self, *, steps_completed: int, tokens_consumed: int) -> None: ...

    async def sub_run(self, name: str, task_input: Mapping[str, Any]) -> PipelineResult: ...

    async def now(self) -> datetime: ...

    async def random(self) -> float: ...

    async def progress(self, status: str) -> None: ...


# ---------------------------------------------------------------------------
# The reshaped methods' seams (spec §6.2-§6.4): authority the host derives,
# work the host hands to the one component that owns it.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DispatchAuthority:
    """The host-derived authority one ``ctx.call_agent`` dispatch carries.

    Spec §6.2: the request never carries sender, parent correlation,
    mandate, permission mode or write scope — the host binds them. This
    is that binding, as far as the host's current wiring can derive it:
    the serving run's ids, the launching package's identity, the granted
    capability names, the approved subagent manifests (from the verified
    token's claims — the §6.3 scoping the host enforces again here so a
    dispatcher implementation cannot miss it) and the delegation depth.

    ``delegation_depth`` is the depth the dispatched child occupies
    relative to the serving run (1 for a first-level delegation). The
    multi-level depth *authority* is the dispatcher's own gate —
    ``DispatchTask.delegation_depth`` against
    ``DispatchMandate.max_delegation_depth`` — which the real dispatcher
    wiring feeds from the run's mandate; this host cannot see deeper
    lineage through its current seams and does not pretend to.
    """

    serving_run_id: uuid.UUID
    correlation_id: str
    package_name: str
    package_version: str
    granted_capabilities: frozenset[str]
    allowed_subagent_manifests: frozenset[str]
    delegation_depth: int


class CallAgentDispatcher(Protocol):
    """The host-owned seam to the Workstream 1 dispatch path (spec §6.2).

    The real wiring is ``paa.agents.dispatch.dispatch`` reached through
    the orchestrator's ``mediate_delegation`` path — the seam exists
    because the RPC host's current wiring holds no orchestrator instance,
    and improvising one would mean minting authority the host does not
    have. An implementation translates :class:`DispatchAuthority` into
    the dispatcher's own task/mandate shapes (building the
    ``DispatchTask`` with the authority's depth and target, and the
    ``DispatchMandate`` from the run's real mandate), so the manifest
    capability checks and the delegation gates are the dispatcher's own —
    the package path cannot bypass them because it never leaves the
    dispatcher.

    Implementations must be cancellation-safe: the host enforces the
    per-call wall clock by cancelling the awaited dispatch, and a
    cancelled dispatch is journalled FAILED like any refused call. The
    returned :class:`~paa.pipelines.rpc_contracts.CallAgentResult` must
    be a honest terminal state (``dispatched`` with a child task id,
    ``refused`` with a refusal code, or ``parked``) — the host validates
    the state vocabulary before journalling or replying.
    """

    async def dispatch_call_agent(
        self, request: CallAgentRequest, authority: DispatchAuthority
    ) -> CallAgentResult: ...


class _UnavailableCallAgentDispatcher:
    """The default dispatcher: refuse, name the missing wiring.

    v1 deferral, documented where it lives: wiring the real Workstream 1
    dispatch path (orchestrator ``mediate_delegation`` /
    ``paa.agents.dispatch.dispatch``) is the facade-adapter integration's
    work — the host must not synthesize a mandate or an orchestrator to
    fake it. Until that wiring lands, a package's ``call_agent`` gets a
    deterministic refusal result, not a hang and not an improvised
    dispatch.
    """

    async def dispatch_call_agent(
        self, request: CallAgentRequest, authority: DispatchAuthority
    ) -> CallAgentResult:
        return CallAgentResult(
            state="refused",
            refusal_code="CALL_AGENT_UNAVAILABLE",
            detail=(
                "no dispatcher is wired into this host; the Workstream 1 "
                "dispatch path is the facade-adapter integration's wiring"
            ),
        )


@dataclass(frozen=True, slots=True)
class PolicyCheckContext:
    """The host-derived policy context one ``ctx.policy.check`` answers in.

    Spec §6.2: the package cannot pass a more permissive profile or
    self-assert granted permissions — the context carries what the host
    knows (run ids, package identity, the granted capability names the
    mint produced) and nothing the caller said.
    """

    serving_run_id: uuid.UUID
    correlation_id: str
    package_name: str
    package_version: str
    granted_capabilities: frozenset[str]


class PolicyCheckEngine(Protocol):
    """The policy seam ``ctx.policy.check`` answers through (spec §6.2).

    The engine receives the host-derived :class:`PolicyCheckContext` and
    the closed request; it returns the contract's
    :class:`~paa.pipelines.rpc_contracts.PolicyCheckResult` — the same
    triple (allowed, matched policy, bounded reason) the native policy
    path journals, so the wire answer and the native answer cannot
    disagree.
    """

    async def check_policy(
        self, request: PolicyCheckRequest, context: PolicyCheckContext
    ) -> PolicyCheckResult: ...


class _GrantCeilingPolicyEngine:
    """The default policy engine: the host's own grant policy, reused.

    The host's native policy path for a capability call *is* the grant
    intersection — :func:`paa.pipelines.base.compute_grants`, the function
    the run's mint applied (requested capabilities intersected with every
    authority ceiling, tighten-only). This engine routes the wire question
    through that same function with the run's granted set as the
    constraint, so ``ctx.policy.check`` answers exactly what a real call
    of that capability would have been granted: no reimplementation, no
    second vocabulary, no permissive drift.
    """

    def __init__(self, grants: CapabilitySet) -> None:
        self._grants = grants

    async def check_policy(
        self, request: PolicyCheckRequest, context: PolicyCheckContext
    ) -> PolicyCheckResult:
        del context  # the context rides the journal row; the grant set decides
        try:
            requested = Capability(request.action)
        except ValueError:
            return PolicyCheckResult(
                allowed=False,
                matched_policy="capability-vocabulary",
                reason=(
                    f"action {request.action!r} is not in the host "
                    "capability vocabulary"
                ),
            )
        granted = compute_grants((requested,), self._grants)
        allowed = bool(granted)
        reason = (
            "granted to this run "
            f"for resource {request.resource}"
            if allowed
            else "capability is not granted to this run "
            f"for resource {request.resource}"
        )
        return PolicyCheckResult(
            allowed=allowed,
            matched_policy="capability-grant-intersection-v1",
            reason=reason,
        )


@runtime_checkable
class GateSink(Protocol):
    """The gate seam a package's ``ctx.gate`` opens through (spec §6.2).

    The real wiring is the orchestrator's ``open_gate`` — the one place a
    gate is opened, whose ``AWAITING_HUMAN_ATTESTATION`` row is what the
    operator path reads and whose ``clear_human_gate`` is the only path
    that answers one. Routing package gates through it makes a
    package-created gate indistinguishable from any other gate request
    in the operator path, except for the recorded origin. The sink
    receives the parsed request and the origin facts; it returns the
    gate id the caller may reference. There is deliberately no answer,
    approve or clear method on this seam: the human decision never
    flows back through the wire.

    ``runtime_checkable`` on purpose: the orchestrator-backed
    implementer (:class:`paa.agents.orchestrator.OrchestratorGateSink`)
    lives in the agents layer and deliberately does *not* import this
    module — importing the wire transport into that layer would buy a
    protocol it already satisfies by shape — so the acceptance that the
    two shapes cannot drift apart belongs here, at the seam: an
    ``isinstance`` check pins the out-of-layer class to this protocol,
    and the end-to-end wiring test
    (``tests/pipelines/test_rpc_gate_wiring.py``) drives the real host
    serving stack through it. Runtime checkability checks method
    presence, not signatures; the signature is the wire contract's own
    (the same test's end-to-end call is the signature's proof).
    """

    async def open_gate(
        self, request: GateRequest, *, origin: Mapping[str, Any]
    ) -> str: ...


class _RunScopedGateSink:
    """The default gate sink: a run-scoped id, honestly short of the operator row.

    v1 deferral, documented where it lives: emitting the operator-facing
    ``AWAITING_HUMAN_ATTESTATION`` event is the facade-adapter
    integration's wiring (the gate identity — the discriminator the
    operator path answers — is the orchestrator's to mint, and minting a
    look-alike here would be exactly the second gate authority the spec
    forbids). Until that wiring lands, the sink mints a deterministic,
    run-scoped id from the origin facts and the gate lives as its
    journalled call row, state ``parked``.
    """

    async def open_gate(
        self, request: GateRequest, *, origin: Mapping[str, Any]
    ) -> str:
        del request  # the question rides the journal row as a digest
        return f"gate:{origin.get('run_id', 'unknown-run')}:{origin.get('seq', 0)}"


@dataclass(frozen=True, slots=True)
class _WireMethod:
    """One dispatchable wire method: its journal name, grant, journaling."""

    #: The journal/facade name (``think``). The wire says ``ctx.think``;
    #: the journal has never carried the prefix, and a call's fingerprint
    #: must not depend on which transport issued it.
    method: str
    #: The capability a valid token must name, or ``None`` for the
    #: always-served determinism aids.
    capability: Capability | None
    #: Whether the transport journals this call in ``PIPELINE_CALL_*``.
    #: ``use_skill`` is the spec §3.2 exception: its journaling is the
    #: facade implementation's ``TOOL_CALL_*`` vocabulary, not the
    #: transport's; ``progress`` is never journalled and carries no seq.
    journalled: bool


_WIRE_METHODS: dict[str, _WireMethod] = {
    "ctx.think": _WireMethod("think", Capability.THINK, True),
    "ctx.use_skill": _WireMethod("use_skill", Capability.USE_SKILL, False),
    "ctx.recall": _WireMethod("recall", Capability.RECALL, True),
    "ctx.remember": _WireMethod("remember", Capability.REMEMBER, True),
    "ctx.commit": _WireMethod("commit", Capability.COMMIT, True),
    "ctx.sub_run": _WireMethod("sub_run", Capability.SUB_RUN, True),
    "ctx.plan.submit": _WireMethod("plan_submit", Capability.PLAN_SUBMIT, True),
    "ctx.effects.declare": _WireMethod(DECLARE_METHOD, None, True),
    "ctx.now": _WireMethod("now", None, True),
    "ctx.random": _WireMethod("random", None, True),
    "ctx.progress": _WireMethod("progress", None, False),
}

#: The reshaped methods (spec §6.2), servable as closed typed requests.
#: Their journal names follow the facade convention (``plan.submit`` →
#: ``plan_submit``): a call's identity is transport-independent. All three
#: are journalled; their authority is the §6.3 run-scoped bearer verified
#: through the :class:`TokenVerifier` Protocol, not the per-capability
#: nonce (they are not facade capabilities). Additive within the frozen
#: major: a pipeline that never sends them sees no difference.
_RESHAPED_WIRE_METHODS: dict[str, _WireMethod] = {
    "ctx.call_agent": _WireMethod("call_agent", None, True),
    "ctx.gate": _WireMethod("gate", None, True),
    "ctx.policy.check": _WireMethod("policy_check", None, True),
}

#: The two params that are the transport's, not the call's: ``seq`` rides
#: the journal row's own key, and ``token`` is the out-of-band secret that
#: must never reach a fingerprint, a shape preview or a payload. The
#: reshaped methods ride the same channel: their ``token`` is the §6.3
#: bearer, stripped the same way so it can never reach a journal row.
_TRANSPORT_PARAMS = frozenset({"seq", "token"})

#: The per-call wall clock the reshaped methods get (§6.4's deadline
#: limit). The session's lifetime clock still bounds the whole run; this
#: bounds one call's serving window so one slow dispatch cannot hold the
#: serialized call lock (and the run's heartbeat flow) indefinitely.
CALL_DEADLINE_SECONDS = 60.0

#: The output bound (§6.4's output-size limit): the reply a reshaped call
#: may carry. The request side is the contracts' bound (``rpc_contracts``
#: owns the numbers); the reply side is the host's.
MAX_RESULT_BYTES = 32768

#: Bounded identifiers ride the journal row in clear (they are the closed
#: vocabulary — a manifest id, an intent, an action); longer strings never
#: do. The bound is generous against the contract's own identifier cap.
_JOURNAL_INLINE_CHARS = 128

#: Substrings that make a params key credential-ish (§6.4: never put
#: credentials in RPC journals). A field whose key matches rides only as
#: a digest, whatever its size — the redaction rule is over the KEY, not
#: the value, so a "password" that happens to be short is still not
#: written in clear.
_CREDENTIALISH_MARKERS = frozenset(
    {
        "token",
        "bearer",
        "secret",
        "password",
        "passwd",
        "credential",
        "authorization",
        "api_key",
        "apikey",
        "access_key",
        "private_key",
        "cookie",
    }
)

#: The bounded identifiers each reshaped request may journal in clear.
_RESHAPED_INLINE_FIELDS: dict[str, frozenset[str]] = {
    "ctx.call_agent": frozenset({"target", "intent", "idempotency_key"}),
    "ctx.gate": frozenset(),
    "ctx.policy.check": frozenset({"action", "resource"}),
}

#: The fields each reshaped request's closed contract knows — the rest are
#: unknown keys, recorded by name only.
_RESHAPED_KNOWN_FIELDS: dict[str, frozenset[str]] = {
    "ctx.call_agent": frozenset({"target", "intent", "payload", "idempotency_key"}),
    "ctx.gate": frozenset({"question", "evidence"}),
    "ctx.policy.check": frozenset({"action", "resource"}),
}


def _credentialish(key: str) -> bool:
    lowered = key.lower()
    return any(marker in lowered for marker in _CREDENTIALISH_MARKERS)


def _body_ref(value: Any) -> dict[str, Any]:
    """The journal-safe reference to one body: length and digest only.

    Free-text and object bodies never ride the ledger — a prompt body can
    carry a credential and a question body can carry an operator's
    private context, and neither belongs in durable evidence (§6.4). The
    reference is enough to orient a reader and to make the row's
    fingerprint injective: two different bodies produce two different
    digests, so divergence detection never loses its teeth to redaction.
    """

    def _digest(raw: bytes) -> str:
        return hashlib.sha256(raw).hexdigest()

    if isinstance(value, str):
        encoded = value.encode("utf-8")
        return {"len_bytes": len(encoded), "sha256": _digest(encoded)}
    try:
        encoded = canonical_json(value).encode("utf-8")
    except (TypeError, ValueError):
        encoded = repr(value).encode("utf-8")
    return {"len_bytes": len(encoded), "sha256": _digest(encoded)}


def _redacted_reshaped_params(
    wire_method: str, params: Mapping[str, Any]
) -> dict[str, Any]:
    """The journal-safe projection of a reshaped call's params (§6.4).

    The redaction rule, stated once: **bounded identifiers ride in clear**
    (``target``, ``intent``, ``idempotency_key``, ``action``, ``resource``
    — the closed vocabulary the contracts validate, never free text);
    **every other field rides as a digest + length** (:func:`_body_ref`),
    so no prompt body, question body or evidence blob reaches a row;
    **any field whose key looks credential-ish** (:func:`_credentialish`)
    rides as a digest whatever its size; **unknown keys are listed by
    name** (in ``unknown_keys``, their values as digest references — a
    refused call's shape is still worth recording, its content is not);
    and the bearer token never reaches this function at all — it
    is a transport param, stripped beside ``seq`` before anything is
    journalled. Total over arbitrary JSON-shaped params: a malformed call
    is redacted and refused, never crashed on.
    """
    inline = _RESHAPED_INLINE_FIELDS.get(wire_method, frozenset())
    known = _RESHAPED_KNOWN_FIELDS.get(wire_method, frozenset())
    fields: dict[str, Any] = {}
    unknown: list[str] = []
    for key in sorted(params):
        value = params[key]
        if key in _TRANSPORT_PARAMS:
            continue  # the seq rides the row's discriminator; the token never rides
        if key not in known:
            unknown.append(key)
            fields[key] = _body_ref(value)
            continue
        if key not in inline or _credentialish(key):
            # A known free-text body (payload, question, evidence) or any
            # credential-ish key: digest + length only, never the content.
            fields[key] = _body_ref(value)
            continue
        if isinstance(value, str) and len(value) <= _JOURNAL_INLINE_CHARS:
            fields[key] = value
        else:
            fields[key] = _body_ref(value)
    return {
        "schema": "reshaped-v1",
        "method": wire_method,
        "fields": fields,
        "unknown_keys": sorted(unknown),
    }


def _reshaped_call_id_from_params(
    wire_method: str, params: Mapping[str, Any]
) -> str | None:
    """The §6.4 call id derived from the raw wire params, pre-parse.

    The PROPOSED row must carry the call id for a restarted host's fold to
    rebuild the cross-restart registry, but the closed contract's parse
    happens after that row lands (the documented order: the record sees a
    refused call too). This derivation uses exactly the three fields the
    parse derives the id from — ``idempotency_key`` verbatim, the sha256
    over the question's bytes (the same digest ``_body_ref`` journals),
    the ``action``+``resource`` pair — so for every request that parses,
    it agrees with :meth:`RpcPipelineHost._reshaped_call_id` (held equal
    by test). A request that cannot yield an id (malformed shapes) writes
    no id on the row; such a call never completes, so the registry never
    sees it either.
    """
    if wire_method == "ctx.call_agent":
        key = params.get("idempotency_key")
        return f"call_agent:{key}" if isinstance(key, str) and key else None
    if wire_method == "ctx.gate":
        question = params.get("question")
        if not isinstance(question, str) or not question:
            return None
        digest = hashlib.sha256(question.encode("utf-8")).hexdigest()
        return f"gate:{digest}"
    action = params.get("action")
    resource = params.get("resource")
    if not isinstance(action, str) or not action:
        return None
    if not isinstance(resource, str) or not resource:
        return None
    return f"policy_check:{action}:{resource}"


_T = TypeVar("_T")


def _validated_call_agent_result(result: CallAgentResult) -> CallAgentResult:
    """A dispatcher answer must be an honest terminal state, or the host refuses it.

    The seam's return value is journalled and served verbatim, so a result
    outside the contract's vocabulary (an unknown state, a ``refused``
    without a refusal code, a ``dispatched`` without a child task id) is a
    seam fault — refused by name, never folded into a plausible-looking
    answer.
    """
    if result.state not in ("dispatched", "refused", "parked"):
        raise RpcPipelineError(
            "the dispatcher returned a call_agent result outside the "
            "contract's state vocabulary",
            state=result.state,
        )
    if result.state == "refused" and not result.refusal_code:
        raise RpcPipelineError("a refused call_agent result must name its refusal code")
    if result.state == "dispatched" and not result.child_task_id:
        raise RpcPipelineError("a dispatched call_agent result must name its child task")
    return result


def _wire_code(exc: Exception) -> int:
    """The JSON-RPC code for an exception raised while serving a call.

    The pipeline vocabulary's frozen ``wire_code`` attributes win; the
    shared map (:func:`paa.mcp.protocol.wire_code_for`, imported) covers
    the core errors the pipeline table reuses (``-32001``/``-32002``);
    everything else is the reserved internal error with a redacted
    message — the same fallback the MCP server applies to a ``PaaError``
    the table does not name.
    """
    if isinstance(exc, PipelineError):
        code = getattr(exc, "wire_code", None)
        if code is not None:
            return int(code)
    return wire_code_for(exc)


def _call_reason(exc: Exception) -> str:
    """The journalled reason for a failed call: a message or a type name.

    A :class:`PipelineError`'s message is the platform's own vocabulary
    (``capability is not granted to this run``) and names the refusing
    rule, so it rides; so does the budget refusal's
    (:class:`~paa.core.errors.BudgetExceededError`'s message names which
    budget, built from the host's own constants, never the child's
    words). Anything else is reduced to its type — an arbitrary
    exception's text can echo the child's own words back into the
    ledger, and the observe driver's rule (argv and secrets never in
    a failed-journal reason) applies to a child-supplied prompt too.
    """
    if isinstance(exc, (PipelineError, BudgetExceededError)):
        return exc.message
    return type(exc).__name__


def _req_str(params: Mapping[str, Any], key: str) -> str:
    value = params.get(key)
    if not isinstance(value, str) or not value:
        raise InvalidCallParamsError(
            f"the call's {key!r} param must be a non-empty string",
            param=key,
        )
    return value


def _opt_int(params: Mapping[str, Any], key: str) -> int | None:
    value = params.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidCallParamsError(
            f"the call's {key!r} param must be an int", param=key
        )
    return value


def _fold_run_result(raw: Any) -> PipelineResult:
    """The ``pipeline.run`` result as a :class:`PipelineResult`.

    The bounds are the sandboxed adapter's own (summary at the journal's
    reason budget, metrics as bounded scalars — imported, not restated,
    so a wire result and a subprocess result fold under the same rules).
    Artifacts pass shape-checked: the wire carries
    ``[{"kind", "sha256"}]`` and the fold keeps exactly that.

    The status vocabulary is the sandboxed adapter's own too: the frozen
    three (ADR-0055 §5), not whatever :class:`PipelineStatus` knows — the
    enum carries host-only members (``not_implemented``, #106) that a
    child may not emit, and a reply carrying one folds to FAILED by the
    closed-vocabulary rule below, same as an unknown word.

    The reply stays effect-free — enforced: a reply that carries declared
    effects fails the run with the reason naming the journalled declare
    method, because silently folding them away is the pre-P-104 bug this
    door exists to fix (an effect can only ride a journalled call, and
    the run reply is not one).
    """
    if not isinstance(raw, Mapping):
        return PipelineResult(
            status=PipelineStatus.FAILED,
            summary="pipeline.run carried no result object",
        )
    status = raw.get("status")
    try:
        resolved = PipelineStatus(str(status))
    except ValueError:
        return PipelineResult(
            status=PipelineStatus.FAILED,
            summary="pipeline.run result carries an unknown status; the "
            "vocabulary is closed",
        )
    if resolved.value not in _RESULT_STATUSES:
        # The word resolved because the enum knows it — but the wire is
        # not the enum: the frozen final-result vocabulary is the three
        # (ADR-0055 §5 and its #106 amendment), and a host-only status is
        # host-minted by definition, so a child emitting one is a child
        # reaching for a word it was never given. The refusal names the
        # word it tried and the vocabulary that stays closed.
        return PipelineResult(
            status=PipelineStatus.FAILED,
            summary=(
                "pipeline.run result carries the host-only status "
                f"'{resolved.value}'; the child-facing vocabulary is the "
                "frozen three (completed/failed/needs_human)"
            ),
        )
    if raw.get("effects") is not None:
        return PipelineResult(
            status=PipelineStatus.FAILED,
            summary=(
                "the run reply cannot carry declared effects; declare them "
                "with ctx.effects.declare before completing"
            ),
        )
    artifacts: list[PipelineArtifact] = []
    raw_artifacts = raw.get("artifacts")
    if isinstance(raw_artifacts, list):
        for entry in raw_artifacts:
            if not isinstance(entry, Mapping):
                continue
            kind = entry.get("kind")
            sha = entry.get("sha256")
            if not isinstance(kind, str) or not kind:
                continue
            artifacts.append(
                PipelineArtifact(
                    kind=kind, sha256=sha if isinstance(sha, str) else None
                )
            )
    return PipelineResult(
        status=resolved,
        summary=_bounded_summary(raw.get("summary")),
        metrics=_metrics_of(raw.get("metrics")),
        artifacts=artifacts,
    )


class RpcPipelineHost:
    """Drives one pipeline child through the ``paa-pipeline/1`` wire.

    One instance, one run: the constructor takes the launch facts (the
    argv the declaration's entrypoint resolved to, the workspace jail,
    the sandbox backend, the minted grant set, the journal the driver
    minted for this run's lineage) and :meth:`run` performs the whole
    conversation — initialize, run, the calls in between, shutdown. The
    driver owns the run's lifecycle rows (``PIPELINE_RUN_*``), exactly as
    it does for the sandboxed adapter; this host owns the call rows and
    the divergence audit row.
    """

    def __init__(
        self,
        *,
        sandbox: Sandbox,
        journal: CallJournal,
        facade: RpcCapabilityFacade,
        grants: CapabilitySet,
        declaration: PipelineDeclaration,
        command: Sequence[str],
        workspace: Path,
        limits: RunLimits | None = None,
        timeout_s: float | None = RUN_TIMEOUT_SECONDS,
        handshake_timeout_s: float = HANDSHAKE_TIMEOUT_SECONDS,
        cancel_grace_s: float = CANCEL_GRACE_SECONDS,
        memory_mb: int = 256,
        dispatcher: CallAgentDispatcher | None = None,
        gate_sink: GateSink | None = None,
        policy_engine: PolicyCheckEngine | None = None,
        token_verifier: TokenVerifier | None = None,
        run_bearer: str | None = None,
        call_deadline_s: float | None = CALL_DEADLINE_SECONDS,
        max_result_bytes: int = MAX_RESULT_BYTES,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if not command or any(not part for part in command):
            raise RpcPipelineError(
                "the launch argv must name an executable and its arguments",
                command=list(command[:3]),
            )
        self._sandbox = sandbox
        self._journal = journal
        self._facade = facade
        self._grants = grants
        self._declaration = declaration
        self._command = tuple(command)
        self._workspace = Path(workspace)
        self._limits = limits if limits is not None else declaration.limits
        self._timeout_s = timeout_s
        self._handshake_timeout_s = handshake_timeout_s
        self._cancel_grace_s = cancel_grace_s
        self._memory_mb = memory_mb
        # -- the reshaped methods' seams and limits (spec §6.2-§6.4) ------
        # Defaults are fail-closed or honest: no dispatcher wired → the
        # dispatch refuses by name; no gate sink wired → a run-scoped id,
        # the operator-row emission deferred to the integration; the
        # policy engine defaults to the host's own grant intersection; no
        # verifier wired → every reshaped call refuses until one is.
        self._dispatcher = (
            dispatcher if dispatcher is not None else _UnavailableCallAgentDispatcher()
        )
        self._gate_sink = gate_sink if gate_sink is not None else _RunScopedGateSink()
        self._policy_engine = (
            policy_engine
            if policy_engine is not None
            else _GrantCeilingPolicyEngine(grants)
        )
        self._token_verifier = token_verifier
        # The §6.3 bearer the integration minted and asked this host to
        # deliver: a launch fact, not a host-minted credential (the host
        # takes a verifier, never a mint). Delivered out-of-band through
        # ``BEARER_ENV`` beside the capability nonces in ``_launch``; the
        # child fails the handshake closed when it is absent, which is the
        # spec §6.3 rule (every installed package process must receive a
        # host-minted token) enforced at the one place the two sides meet.
        if run_bearer is not None and (not isinstance(run_bearer, str) or not run_bearer):
            raise RpcPipelineError(
                "the run_bearer launch fact must be a non-empty bearer string "
                "(a blank bearer would fail the child handshake closed)"
            )
        self._run_bearer = run_bearer
        self._call_deadline_s = call_deadline_s
        self._max_result_bytes = max_result_bytes
        self._clock: Callable[[], float] = (
            clock if clock is not None else time.monotonic
        )
        # -- per-run state (one run per instance; run() sets the rest) --
        self._session: SandboxSession | None = None
        self._reader: asyncio.StreamReader | None = None
        self._pump_task: asyncio.Task[None] | None = None
        self._read_task: asyncio.Task[None] | None = None
        self._serve_tasks: set[asyncio.Task[None]] = set()
        self._pending: dict[Any, asyncio.Future[dict[str, Any]]] = {}
        self._run_future: asyncio.Future[dict[str, Any]] | None = None
        self._stream_fault: str | None = None
        self._cancelled = False
        self._call_lock = asyncio.Lock()
        self._write_lock = asyncio.Lock()
        self._close_lock = asyncio.Lock()
        self._closed = False
        self._next_id = 0
        self._last_seq = 0
        self._calls_made = 0
        self._sub_runs_made = 0
        self._replay: ReplayView | None = None
        self._idempotency: IdempotencyView | None = None
        self._child_name: str | None = None
        self._child_version: str | None = None
        self._stderr_tail: str | None = None
        self._ran = False
        # -- reshaped-call state: the idempotency registry (call id →
        # (request digest, recorded wire result)) and the re-entrancy
        # flag the same-host depth guard reads.
        self._reshaped_outcomes: dict[str, tuple[str, dict[str, Any]]] = {}
        self._dispatch_in_flight = False

    @property
    def journal(self) -> CallJournal:
        """The run's call journal — the driver's own run rows land on it."""
        return self._journal

    # -- post-run reads ---------------------------------------------------

    @property
    def child_name(self) -> str | None:
        """The name the child's initialize reply claimed, if it answered."""
        return self._child_name

    @property
    def child_version(self) -> str | None:
        """The version the child's initialize reply claimed, if it answered."""
        return self._child_version

    @property
    def child_stderr(self) -> str | None:
        """The child's captured stderr (capped), once the session closed.

        Surface this to the run's transcript consumers; it is deliberately
        not journalled (the module docstring's no-secrets rule).
        """
        return self._stderr_tail

    # -- the run ----------------------------------------------------------

    async def run(
        self,
        goal: str,
        *,
        params: Mapping[str, Any] | None = None,
        replay: ReplayView | None = None,
        idempotency: IdempotencyView | None = None,
    ) -> PipelineResult:
        """One run: launch, initialize, ``pipeline.run``, shutdown.

        :raises RpcPipelineError: the declaration's runtime range excludes
            the facade version, or the child broke the handshake contract
            (no reply, an error reply, or an identity that is not the
            declaration's).
        :raises PipelineDivergedError: a replayed call's fingerprint
            differs from the journal; the run stops, the divergence row is
            the audit record, and the child's tree is killed.
        :raises BudgetExceededError: the wall clock ran out (the session
            killed the tree) — the error table's own "wall time" row.
        :raises PipelineCancelledError: :meth:`cancel` stopped the run,
            within the grace period or by the process-tree kill after it.
        """
        if self._ran:
            raise RpcPipelineError("one run per RpcPipelineHost instance")
        self._ran = True

        declared = self._declaration.requires_runtime
        if not _range_satisfied(declared, FACADE_RUNTIME_VERSION):
            raise RpcPipelineError(
                "the declaration's requires_runtime range excludes this "
                f"facade version ({FACADE_RUNTIME_VERSION}); the host refuses "
                "a pipeline it cannot speak for",
                declared_range=declared,
                facade_version=FACADE_RUNTIME_VERSION,
            )
        self._replay = replay
        self._idempotency = idempotency
        await self._launch()
        try:
            await self._initialize(goal, params or {})
            reply = await self._await_run_reply()
        except TimeoutError as exc:
            await self._close()
            raise RpcPipelineError(
                "the handshake did not complete", reason=str(exc)
            ) from exc
        except ConnectionError as exc:
            # A dead stream during the handshake or the run send. When
            # cancel() landed first, its verdict is the run's — the
            # documented cancelled refusal — never a raw transport error.
            await self._close()
            if self._cancelled:
                raise PipelineCancelledError(
                    "the run was cancelled before the child answered"
                ) from exc
            raise
        except BaseException:
            await self._close()
            raise
        if "error" in reply:
            await self._close()
            return self._run_error(reply)
        result = _fold_run_result(reply.get("result"))
        await self._shutdown()
        return result

    async def _launch(self) -> None:
        """Open the duplex child under the sandbox, tokens in the env."""
        tokens = {}
        for capability in self._grants:
            token = self._grants.token_for(capability)
            if token is not None:
                tokens[capability.value] = token.nonce
        # Two credentials, two reserved variables, both out-of-band: the
        # capability nonces for the legacy methods and the §6.3 run-scoped
        # bearer for the reshaped three. The bearer is omitted only when
        # the integration minted none — in which case the child fails the
        # handshake closed with a refusal naming the variable, the
        # fail-closed posture the spec's "every installed package process
        # must receive a host-minted token" rule demands.
        env: dict[str, str] = {
            TOKENS_ENV: json.dumps(tokens, separators=(",", ":"))
        }
        if self._run_bearer is not None:
            env[BEARER_ENV] = self._run_bearer
        wall = (
            self._limits.max_wall_s
            if self._limits.max_wall_s is not None
            else self._timeout_s
        )
        spec = SandboxSpec(
            command=self._command,
            workspace_path=self._workspace,
            env=env,
            timeout_seconds=wall,
            memory_mb=self._memory_mb,
        )
        self._session = await self._sandbox.open(spec)
        # The reassembly buffer: the pump feeds the session's raw chunks
        # in, the framing kit's read_frame drains lines out — the kit owns
        # the framing, this host owns only the frame ceiling (a line past
        # it is named by the read loop, never folded into "child exited").
        self._reader = asyncio.StreamReader(limit=_MAX_FRAME_BYTES)
        self._pump_task = asyncio.create_task(self._pump())
        self._read_task = asyncio.create_task(self._read_loop())

    # -- the stream --------------------------------------------------------

    async def _pump(self) -> None:
        """Feed the session's stdout chunks into the framing reader."""
        reader = self._reader
        session = self._session
        assert reader is not None and session is not None
        try:
            while True:
                chunk = await session.read()
                if not chunk:
                    break  # EOF: the child closed stdout (crash or exit)
                read_task = self._read_task
                if read_task is not None and read_task.done():
                    # The consumer is gone (a stream fault or an early
                    # exit of the read loop): stop feeding rather than
                    # buffer the child's remaining output without bound.
                    break
                reader.feed_data(chunk)
        except asyncio.CancelledError:
            raise
        except (SandboxError, OSError) as exc:
            log.warning("pipeline.rpc.read_pump_error", error=str(exc))
        finally:
            reader.feed_eof()

    async def _read_loop(self) -> None:
        """The framing kit's reader over the session, dispatching frames."""
        reader = self._reader
        assert reader is not None
        framing = _CeilingReader(reader)
        try:
            while True:
                # _CeilingReader implements the readline surface read_frame
                # needs (its docstring); the kit only ever calls readline.
                text = await read_frame(framing)  # type: ignore[arg-type]
                if text is None:
                    break
                if text:
                    self._dispatch(text)
        except asyncio.CancelledError:
            raise
        except _FrameOverflowError:
            # One frame past the ceiling: the child wrote a reply the
            # wire refuses to carry. Name the fault — the run's verdict
            # is the oversized frame, not a misleading "child exited".
            self._stream_fault = _FRAME_OVERFLOW_REASON
            log.warning("pipeline.rpc.frame_limit")
        except Exception as exc:  # a dead stream must not orphan callers
            log.warning("pipeline.rpc.read_loop_error", error=str(exc))
        finally:
            self._fail_pending()

    def _dispatch(self, text: str) -> None:
        """Route one decoded frame: a reply, or a child request to serve."""
        try:
            message: Any = json.loads(text)
        except (ValueError, RecursionError):
            # JSONDecodeError is a ValueError. An oversized integer raises
            # ValueError and deeply nested input raises RecursionError; either
            # escaping here would end the read loop and fail every run.
            log.warning("pipeline.rpc.malformed_frame", preview=text[:120])
            return
        if not isinstance(message, dict):
            log.warning("pipeline.rpc.non_object_frame")
            return
        if message.get("method") is None:
            raw_id = message.get("id")
            # Only scalar ids can key _pending. A list or dict id is a
            # malformed reply; hashing it would raise TypeError and end the loop.
            message_id = raw_id if isinstance(raw_id, (int, str)) else None
            future = (
                self._pending.pop(message_id, None)
                if message_id is not None
                else None
            )
            if future is not None and not future.done():
                future.set_result(message)
            elif message_id is not None:
                log.warning("pipeline.rpc.unknown_response_id", id=message_id)
            elif raw_id is not None:
                log.warning("pipeline.rpc.malformed_response_id")
            return
        if "id" in message:
            # A child→host request: served as its own task so the read
            # loop keeps flowing — a long think must not stall the stream
            # that carries the progress heartbeats riding beside it.
            task = asyncio.create_task(self._serve(message))
            self._serve_tasks.add(task)
            task.add_done_callback(self._serve_tasks.discard)

    def _fail_pending(self) -> None:
        """Resolve every outstanding host request as a dead stream.

        A named stream fault (the read loop's frame-ceiling verdict)
        becomes the run's own refusal instead of the generic death — the
        child answered nothing, but the reason is the frame it wrote. The
        run future carries the fault as the transport error itself: a
        ``ConnectionError`` would be folded into "child exited" by the
        run reply's own dead-stream handling, and the point of the fault
        is that the child did not exit — it broke the frame ceiling.
        """
        fault = self._stream_fault
        for future in self._pending.values():
            if future.done():
                continue
            if fault is not None and future is self._run_future:
                continue  # handled below, with the fault as the verdict
            future.set_exception(
                ConnectionError(fault)
                if fault is not None
                else ConnectionError("the pipeline child's stream closed")
            )
        self._pending.clear()
        if self._run_future is not None and not self._run_future.done():
            if fault is not None:
                self._run_future.set_exception(
                    RpcPipelineError(fault, frame_limit_bytes=_MAX_FRAME_BYTES)
                )
            else:
                self._run_future.set_exception(
                    ConnectionError("the pipeline child exited before answering")
                )

    async def _send(self, message: Mapping[str, Any]) -> None:
        """Write one frame under the write lock (the ACP client's rule)."""
        session = self._session
        if session is None:
            raise ConnectionError("the pipeline child has not been launched")
        async with self._write_lock:
            try:
                await session.write(encode_frame(dict(message)))
            except SandboxError as exc:
                raise ConnectionError(
                    "the pipeline child's pipe is broken"
                ) from exc

    async def _request(
        self,
        method: str,
        params: Mapping[str, Any],
        *,
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]:
        """One host→child request, awaiting its correlated reply."""
        message_id = self._next_id
        self._next_id += 1
        future: asyncio.Future[dict[str, Any]] = (
            asyncio.get_running_loop().create_future()
        )
        # Registered before the send: a reply cannot precede its request
        # on a serial stream, and registering first makes that a fact of
        # the code rather than a fact of the scheduling.
        self._pending[message_id] = future
        await self._send(
            {
                "jsonrpc": "2.0",
                "id": message_id,
                "method": method,
                "params": dict(params),
            }
        )
        try:
            if timeout_seconds is None:
                return await future
            return await asyncio.wait_for(future, timeout=timeout_seconds)
        except TimeoutError:
            self._pending.pop(message_id, None)
            raise TimeoutError(
                f"the child did not answer {method!r} within {timeout_seconds}s"
            ) from None

    # -- the handshake and the run request ---------------------------------

    async def _initialize(self, goal: str, params: Mapping[str, Any]) -> None:
        """The handshake: pinned protocol, facade version, granted names."""
        limits = {
            key: value
            for key in ("max_tokens", "max_wall_s", "max_calls", "max_sub_runs")
            if (value := getattr(self._limits, key)) is not None
        }
        init_params: dict[str, Any] = {
            "protocol": PIPELINE_PROTOCOL,
            "runtime_version": FACADE_RUNTIME_VERSION,
            "run_id": str(self._journal.run_id),
            "task": {"goal": goal},
            "params": dict(params),
            # Names, never tokens: the token's channel is the env var, and
            # the initialize frame is the one place a lazy implementation
            # would be tempted to inline them.
            "granted": sorted(capability.value for capability in self._grants),
            "limits": limits,
            "resume": {
                "recorded_calls": len(self._replay) if self._replay else 0
            },
        }
        try:
            reply = await self._request(
                "pipeline.initialize",
                init_params,
                timeout_seconds=self._handshake_timeout_s,
            )
        except TimeoutError as exc:
            raise RpcPipelineError(
                "the child did not complete the pipeline.initialize handshake",
                timeout_s=self._handshake_timeout_s,
            ) from exc
        if "error" in reply:
            error = reply["error"]
            raise RpcPipelineError(
                "the child refused the handshake",
                code=error.get("code") if isinstance(error, dict) else None,
                detail=str(error.get("message")) if isinstance(error, dict) else "",
            )
        result = reply.get("result")
        if not isinstance(result, dict) or not result.get("ok"):
            raise RpcPipelineError("the child's initialize reply is not an ok result")
        name = result.get("name")
        version = result.get("version")
        if not isinstance(name, str) or not isinstance(version, str):
            raise RpcPipelineError(
                "the child's initialize reply carries no string name/version",
            )
        if name != self._declaration.name or version != self._declaration.version:
            raise RpcPipelineError(
                "the child that answered is not the pipeline the host launched",
                replied=f"{name}/{version}",
                declared=(
                    f"{self._declaration.name}/{self._declaration.version}"
                ),
            )
        self._child_name = name
        self._child_version = version

    async def _await_run_reply(self) -> dict[str, Any]:
        """Send ``pipeline.run`` and await the answer.

        No request-level timeout: the session's wall clock is the bound
        (an exhausted clock kills the tree, the pump sees EOF, and the
        run future resolves as a dead stream the caller folds into the
        budget refusal).
        """
        self._run_future = asyncio.get_running_loop().create_future()
        message_id = self._next_id
        self._next_id += 1
        self._pending[message_id] = self._run_future
        await self._send(
            {"jsonrpc": "2.0", "id": message_id, "method": "pipeline.run"}
        )
        try:
            reply = await self._run_future
        except ConnectionError:
            return await self._child_died()
        finally:
            self._pending.pop(message_id, None)
        return reply

    async def _child_died(self) -> dict[str, Any]:
        """Fold a dead child into the run's named refusal.

        The close is what collects the facts (exit code, timeout flag,
        stderr); the wall-clock kill is the budget refusal the error table
        names, and every other death is a transport fault.
        """
        result = await self._close()
        if result is not None and (
            result.timed_out or result.killed_reason == "timeout"
        ):
            raise BudgetExceededError(
                "max_wall_s",
                float(self._limits.max_wall_s or self._timeout_s or 0.0),
                0.0,
                detail="the wall clock ran out and the child's tree was killed",
            )
        raise RpcPipelineError(
            "the pipeline child exited before answering pipeline.run",
            exit_code=result.exit_code if result is not None else None,
        )

    def _run_error(self, reply: Mapping[str, Any]) -> PipelineResult:
        """Interpret a ``pipeline.run`` error reply as the run's outcome."""
        error = reply.get("error")
        code = error.get("code") if isinstance(error, dict) else None
        if code == -32005:
            raise PipelineCancelledError(
                "the pipeline stopped itself within the grace period"
            )
        detail = str(error.get("message")) if isinstance(error, dict) else ""
        raise RpcPipelineError(
            "pipeline.run answered an error", code=code, detail=detail
        )

    async def _shutdown(self) -> None:
        """The courtesy close: ``pipeline.shutdown``, then reap the tree."""
        # The child is exiting or gone; either way the close below reaps.
        with contextlib.suppress(TimeoutError, ConnectionError):
            await self._request(
                "pipeline.shutdown", {}, timeout_seconds=self._cancel_grace_s
            )
        await self._close()

    async def _close(self) -> SandboxResult | None:
        """Close the session (whole-tree kill if still live) and drain.

        Idempotent, and it never awaits the task that called it — the
        divergence stop runs *inside* a serve task, and a close that
        waited on its own caller would be a deadlock wearing a timeout.
        """
        async with self._close_lock:
            if self._closed:
                return None
            self._closed = True
            result: SandboxResult | None = None
            session = self._session
            if session is not None:
                result = await session.close()
                self._stderr_tail = result.stderr
            current = asyncio.current_task()
            for task in (self._pump_task, self._read_task, *self._serve_tasks):
                if task is None or task.done() or task is current:
                    continue
                try:
                    await asyncio.wait_for(asyncio.shield(task), timeout=5.0)
                except TimeoutError:
                    task.cancel()
                except asyncio.CancelledError:
                    # Reaping the child task is not permission to absorb
                    # the close's own cancellation: it propagates.
                    task.cancel()
                    raise
            return result

    # -- serving the child's calls -----------------------------------------

    async def _serve(self, message: Mapping[str, Any]) -> None:
        """Serve one child→host request: a capability call or a heartbeat."""
        request_id = message.get("id")
        wire_method = str(message.get("method"))
        params = message.get("params")
        if not isinstance(params, dict):
            params = {}
        try:
            spec = _WIRE_METHODS.get(wire_method)
            if spec is None:
                reshaped = _RESHAPED_WIRE_METHODS.get(wire_method)
                if reshaped is None:
                    await self._send(
                        error_response(
                            request_id, -32601, f"unknown method {wire_method!r}"
                        )
                    )
                    return
                # The reshaped surface (spec §6.2): served under the same
                # outer handling as every call — the error reply and the
                # dead-pipe suppression below are the shared tail.
                await self._serve_reshaped(request_id, wire_method, reshaped, params)
                return
            if spec.method == "progress":
                # The heartbeat: no seq, no journal, no lock — a long
                # think must never stall the heartbeat riding beside it.
                status = _req_str(params, "status")
                await self._facade.progress(status)
                await self._send(result_response(request_id, {"ok": True}))
                return
            await self._serve_call(request_id, spec, params)
        except asyncio.CancelledError:
            raise
        except ConnectionError:
            # The pipe is gone: there is nobody to answer, and an unwind
            # here would be noise on top of the exit already happening
            # (the SDK child's own reply() rule, restated host-side).
            pass
        except Exception as exc:
            code = _wire_code(exc)
            with contextlib.suppress(ConnectionError):
                await self._send(
                    error_response(request_id, code, _call_reason(exc))
                )

    async def _serve_call(
        self, request_id: Any, spec: _WireMethod, params: Mapping[str, Any]
    ) -> None:
        """One seq-carrying call: sequence, replay, journal, budget, grant.

        The lock serialises journalled calls so the ledger's row order is
        the arrival order even against a child that pipelines requests —
        the journal's meaning ("seq N is the Nth call") must not depend on
        the child's scheduling. The spec §3.3 pseudocode's order is kept
        exactly: the PROPOSED row lands before the token, budget and mode
        checks, so a refused call is still a call the record saw.
        """
        async with self._call_lock:
            seq = params.get("seq")
            if isinstance(seq, bool) or not isinstance(seq, int) or seq < 1:
                raise InvalidCallParamsError(
                    "the call's 'seq' param must be a positive int", param="seq"
                )
            if seq != self._last_seq + 1:
                # Monotonicity is the journal's addressing: a skipped or
                # repeated seq is a call the record cannot speak for.
                raise InvalidCallParamsError(
                    "the call's 'seq' must be exactly one past the previous "
                    f"call's (expected {self._last_seq + 1}, got {seq})",
                    param="seq",
                )
            self._last_seq = seq
            journal_params = {
                key: value
                for key, value in params.items()
                if key not in _TRANSPORT_PARAMS
            }
            if self._replay is not None and spec.journalled:
                # The replay table answers PIPELINE_CALL_* rows, which this
                # transport writes only for journalled methods (ADR-0051's
                # classification: use_skill journals TOOL_CALL_* through
                # the facade implementation instead). A use_skill check
                # against this table could only ever answer EXECUTE —
                # silently re-running a mutating call it owes nothing to.
                decision = self._replay.check(seq, spec.method, journal_params)
                if decision.action is ReplayAction.SERVE:
                    await self._send(result_response(request_id, decision.result))
                    return
                if decision.action is ReplayAction.DIVERGED:
                    await self._journal.run_diverged(
                        seq,
                        decision.expected_fingerprint or "",
                        decision.actual_fingerprint or "",
                    )
                    await self._send(
                        error_response(
                            request_id,
                            PipelineDivergedError.wire_code,
                            "the call sequence diverged from the journal; "
                            "the run stops and never resyncs",
                        )
                    )
                    await self._stop_the_run(
                        PipelineDivergedError(
                            seq,
                            decision.expected_fingerprint or "",
                            decision.actual_fingerprint or "",
                        )
                    )
                    return
                if decision.action is ReplayAction.OUTCOME_UNKNOWN:
                    await self._send(
                        error_response(
                            request_id,
                            -32008,
                            "the recorded outcome of this call cannot be "
                            "classified; the pipeline decides (D-6)",
                        )
                    )
                    return
                if decision.action is ReplayAction.FAIL:
                    await self._send(
                        error_response(
                            request_id,
                            ReplayedCallFailedError.wire_code,
                            "the recorded outcome of this call is a real "
                            f"failure and it stands: {decision.reason}",
                        )
                    )
                    return
                # EXECUTE: a new call, or a pure call whose interrupted
                # outcome is safe to resolve by re-execution. Fall through.
            if spec.journalled:
                try:
                    await self._journal.call_proposed(seq, spec.method, journal_params)
                except BaseException:
                    # The PROPOSED append failed before it landed: the seq
                    # burn is rolled back (safe under the call lock — the
                    # monotonicity check above proved _last_seq was seq - 1
                    # on entry) so the child's retry of the same seq
                    # re-passes instead of dying on a burned, unjournalled
                    # gap. Replay-answered paths never reach this append.
                    self._last_seq = seq - 1
                    raise
            declared_effect: EffectSpec | None = None
            try:
                if spec.capability is not None:
                    self._require_token(spec.capability, params.get("token"))
                self._calls_made += 1
                if (
                    self._limits.max_calls is not None
                    and self._calls_made > self._limits.max_calls
                ):
                    raise BudgetExceededError(
                        "max_calls",
                        float(self._limits.max_calls),
                        float(self._calls_made - 1),
                    )
                if spec.method == "sub_run":
                    self._sub_runs_made += 1
                    if (
                        self._limits.max_sub_runs is not None
                        and self._sub_runs_made > self._limits.max_sub_runs
                    ):
                        raise BudgetExceededError(
                            "max_sub_runs",
                            float(self._limits.max_sub_runs),
                            float(self._sub_runs_made - 1),
                        )
                if spec.method == DECLARE_METHOD:
                    # The declared-effects door: the handler validates the
                    # whole declare (one bad entry refuses the whole call)
                    # and returns the minted spec to ride this row — the
                    # declare call IS the owner, so the journal's
                    # owner-must-be-call invariant holds trivially.
                    result, declared_effect = await self._execute_declare(
                        seq, journal_params
                    )
                else:
                    result = await self._execute(spec.method, journal_params)
            except asyncio.CancelledError:
                if spec.journalled:
                    await asyncio.shield(
                        self._journal.call_failed(seq, spec.method, "cancelled")
                    )
                raise
            except Exception as exc:
                if spec.journalled:
                    await asyncio.shield(
                        self._journal.call_failed(seq, spec.method, _call_reason(exc))
                    )
                raise
            if spec.journalled:
                await self._journal.call_completed(
                    seq, spec.method, result, effect=declared_effect
                )
            await self._send(result_response(request_id, result))

    # -- serving the reshaped methods (spec §6.2-§6.4) ----------------------

    async def _serve_reshaped(
        self,
        request_id: Any,
        wire_method: str,
        spec: _WireMethod,
        params: Mapping[str, Any],
    ) -> None:
        """Serve one reshaped call: the §6.3 token, the closed contract, the seam.

        The same-host depth guard runs *before* the call lock: a dispatch
        that is executing on this host and tries to serve another reshaped
        call would otherwise deadlock on the serialized call lock. The
        nested call is refused deterministically as the named recursion
        budget (the error table's ``-32001``, the same refusal shape the
        call-count limit uses) and the outer dispatch continues. That is
        this host's half of the §6.4 recursion limit; the delegation-depth
        authority itself is the dispatcher's own gate, reached through the
        seam.
        """
        if self._dispatch_in_flight:
            refusal = BudgetExceededError(
                "recursion_depth",
                1,
                2,
                detail=(
                    "a call_agent dispatch is already executing on this "
                    "host; nested delegation depth is the dispatcher's own "
                    "gate, and a same-host nest cannot be served"
                ),
            )
            # A real SDK client increments its sequence counter BEFORE it
            # sends (the strict seq check is what keeps the stream aligned),
            # so a plain refusal here would burn nothing host-side: every
            # later call of that client would then fail the seq check with
            # no journal record, wedging the run until the wall clock. When
            # the refused request carries the next seq, burn it and journal
            # the refusal as the FAILED row it is — then refuse.
            seq = params.get("seq")
            if (
                not isinstance(seq, bool)
                and isinstance(seq, int)
                and seq > 0
                and seq == self._last_seq + 1
            ):
                self._last_seq = seq
                await self._journal.call_failed(
                    seq, spec.method, _call_reason(refusal)
                )
            raise refusal
        await self._serve_reshaped_call(request_id, wire_method, spec, params)

    async def _serve_reshaped_call(
        self,
        request_id: Any,
        wire_method: str,
        spec: _WireMethod,
        params: Mapping[str, Any],
    ) -> None:
        """One reshaped call under the call lock: the §6.4 machinery in order.

        The order mirrors :meth:`_serve_call` exactly: the seq burn, the
        replay decision (an unknown outcome on a resumed run is answered
        ``-32008`` — the D-6 rule, never auto-reissued), the PROPOSED row
        over the *redacted* params (carrying the call id, so the fold can
        rebuild the idempotency registry), then — token, contract,
        budget, idempotency, execution. A refused call is still a call the
        record saw; the bearer never reaches a row because it never
        reaches ``journal_params``.

        Idempotency spans restarts: the in-memory registry covers one
        live run, and the driver-built :class:`~paa.pipelines.replay.IdempotencyView`
        (folded from this run's journal before the re-run) covers the
        calls a prior process already completed — same call id plus a
        different journalled fingerprint is the same divergence halt,
        same id plus same fingerprint is the recorded outcome served
        without re-execution. A call with no view entry executes as it
        always did.
        """
        async with self._call_lock:
            seq = params.get("seq")
            if isinstance(seq, bool) or not isinstance(seq, int) or seq < 1:
                raise InvalidCallParamsError(
                    "the call's 'seq' param must be a positive int", param="seq"
                )
            if seq != self._last_seq + 1:
                raise InvalidCallParamsError(
                    "the call's 'seq' must be exactly one past the previous "
                    f"call's (expected {self._last_seq + 1}, got {seq})",
                    param="seq",
                )
            self._last_seq = seq
            bearer = params.get("token")
            journal_params = _redacted_reshaped_params(wire_method, params)
            # The journalled identity — the same fingerprint the row's
            # PROPOSED payload will carry, and the digest the restarted
            # fold's idempotency view compared the retry against. Computing
            # it here keeps the dedup identity and the journalled identity
            # one and the same computation.
            journal_digest = fingerprint(spec.method, journal_params)
            call_id = _reshaped_call_id_from_params(wire_method, params)
            if self._replay is not None:
                decision = self._replay.check(seq, spec.method, journal_params)
                if decision.action is ReplayAction.SERVE:
                    await self._send(result_response(request_id, decision.result))
                    return
                if decision.action is ReplayAction.DIVERGED:
                    await self._journal.run_diverged(
                        seq,
                        decision.expected_fingerprint or "",
                        decision.actual_fingerprint or "",
                    )
                    await self._send(
                        error_response(
                            request_id,
                            PipelineDivergedError.wire_code,
                            "the call sequence diverged from the journal; "
                            "the run stops and never resyncs",
                        )
                    )
                    await self._stop_the_run(
                        PipelineDivergedError(
                            seq,
                            decision.expected_fingerprint or "",
                            decision.actual_fingerprint or "",
                        )
                    )
                    return
                if decision.action is ReplayAction.OUTCOME_UNKNOWN:
                    await self._send(
                        error_response(
                            request_id,
                            -32008,
                            "the recorded outcome of this call cannot be "
                            "classified; the pipeline decides (D-6)",
                        )
                    )
                    return
                if decision.action is ReplayAction.FAIL:
                    await self._send(
                        error_response(
                            request_id,
                            ReplayedCallFailedError.wire_code,
                            "the recorded outcome of this call is a real "
                            f"failure and it stands: {decision.reason}",
                        )
                    )
                    return
                # EXECUTE: a new call, or a pure call whose interrupted
                # outcome is safe to resolve by re-execution. Fall through.
            try:
                await self._journal.call_proposed(
                    seq, spec.method, journal_params, call_id=call_id
                )
            except BaseException:
                # The PROPOSED append failed before it landed: the seq burn
                # rolls back (same rule, same safety window as _serve_call).
                self._last_seq = seq - 1
                raise
            try:
                # Flood-defence ORDER: the call-count increment lands BEFORE
                # bearer verification, so a flood of refused bearers consumes
                # the same max_calls budget any other flood does — a refused
                # verification is not a free call (the ledger's own rate
                # window counts only successful verifications, so this
                # counter is the host's flood defence for invalid attempts).
                self._calls_made += 1
                if (
                    self._limits.max_calls is not None
                    and self._calls_made > self._limits.max_calls
                ):
                    raise BudgetExceededError(
                        "max_calls",
                        float(self._limits.max_calls),
                        float(self._calls_made - 1),
                    )
                claims = self._verify_bearer(bearer)
                request, canonical = self._parse_reshaped(wire_method, params)
                call_id, digest = self._reshaped_call_id(spec.method, request, canonical)
                recorded = self._reshaped_outcomes.get(call_id)
                prior: RecordedOutcome | None = None
                if recorded is None and self._idempotency is not None:
                    # Cross-restart dedup (§6.4): a call a prior process of
                    # this run already completed. The comparison digest is
                    # the journalled one — the same fingerprint the row
                    # carries — so a restarted fold and a live retry agree
                    # by construction.
                    prior = self._idempotency.get(call_id)
                    if prior is not None and prior.fingerprint != journal_digest:
                        raise DivergentRepeatError(
                            call_id, prior.fingerprint, journal_digest
                        )
                if recorded is not None and recorded[0] != digest:
                    raise DivergentRepeatError(call_id, recorded[0], digest)
                if recorded is not None:
                    # Idempotent duplicate (§6.4): the recorded outcome is
                    # the answer — no seam call, no second execution, no
                    # second dispatch. The duplicate still journals its own
                    # row so the seq stream stays complete for replay.
                    result = recorded[1]
                elif prior is not None:
                    # The restarted registry's answer: the recorded outcome
                    # served without re-execution, and the in-memory
                    # registry learns it so a later duplicate inside this
                    # live run never re-consults the fold.
                    result = dict(prior.result)
                    self._reshaped_outcomes[call_id] = (digest, result)
                else:
                    result = await self._execute_reshaped(request, claims, seq)
                    self._reshaped_outcomes[call_id] = (digest, result)
                self._check_result_bound(result)
            except DivergentRepeatError as exc:
                # §6.4's divergence halt, in the replay table's own order:
                # the FAILED row, the divergence audit row, the wire
                # refusal, then the run stops — the record cannot say
                # which request the recorded outcome belongs to.
                await asyncio.shield(
                    self._journal.call_failed(seq, spec.method, _call_reason(exc))
                )
                await self._journal.run_diverged(seq, exc.recorded_digest, exc.actual_digest)
                await self._send(
                    error_response(
                        request_id, DivergentRepeatError.wire_code, _call_reason(exc)
                    )
                )
                await self._stop_the_run(exc)
                return
            except asyncio.CancelledError:
                await asyncio.shield(
                    self._journal.call_failed(seq, spec.method, "cancelled")
                )
                raise
            except Exception as exc:
                await asyncio.shield(
                    self._journal.call_failed(seq, spec.method, _call_reason(exc))
                )
                raise
            await self._journal.call_completed(seq, spec.method, result)
            await self._send(result_response(request_id, result))

    def _verify_bearer(self, bearer: Any) -> RunScopedTokenClaims:
        """The §6.3 token gate: verify the bearer against the serving run.

        No verifier configured is fail-closed (``-32019``); a missing or
        forged bearer is the ``unknown`` reason (``-32018``) — the wire
        must not teach a caller the difference between absent and wrong;
        a verifier refusal maps its controlled reason onto the one token
        refusal code, and the authority store's own detail (which may name
        internal registry state) does not cross the wire.
        """
        if self._token_verifier is None:
            raise TokenAuthUnavailableError(
                "no run-token verifier is configured for this host; the "
                "reshaped methods are refused rather than served "
                "unauthenticated"
            )
        if not isinstance(bearer, str) or not bearer:
            raise TokenRefusedError("unknown")
        try:
            return self._token_verifier.verify(bearer, self._journal.run_id)
        except TokenVerificationError as exc:
            raise TokenRefusedError(exc.reason) from exc

    def _parse_reshaped(
        self, wire_method: str, params: Mapping[str, Any]
    ) -> tuple[CallAgentRequest | GateRequest | PolicyCheckRequest, dict[str, Any]]:
        """Parse the closed contract; return the request and its canonical form.

        The transport params are stripped first — the contracts' closed
        parse would (correctly) refuse them as unknown fields. A
        ``ValueError`` from ``parse`` is the contract module's one refusal
        shape; it maps onto the frozen invalid-params wire error with the
        contract's own message (which names the rule, never a value's
        content).
        """
        fields = {
            key: value
            for key, value in params.items()
            if key not in _TRANSPORT_PARAMS
        }
        try:
            if wire_method == "ctx.call_agent":
                call = CallAgentRequest.parse(fields)
                parsed: CallAgentRequest | GateRequest | PolicyCheckRequest = call
                canonical = {
                    "target": call.target,
                    "intent": call.intent,
                    "payload": dict(call.payload),
                    "idempotency_key": call.idempotency_key,
                }
            elif wire_method == "ctx.gate":
                gate = GateRequest.parse(fields)
                parsed = gate
                canonical = {"question": gate.question, "evidence": dict(gate.evidence)}
            elif wire_method == "ctx.policy.check":
                check = PolicyCheckRequest.parse(fields)
                parsed = check
                canonical = {"action": check.action, "resource": check.resource}
            else:  # pragma: no cover - the reshaped table is closed
                raise RpcPipelineError(f"no reshaped contract for {wire_method!r}")
        except ValueError as exc:
            raise InvalidCallParamsError(str(exc)) from exc
        return parsed, canonical

    @staticmethod
    def _reshaped_call_id(
        method: str,
        request: CallAgentRequest | GateRequest | PolicyCheckRequest,
        canonical: dict[str, Any],
    ) -> tuple[str, str]:
        """The call id and request digest one reshaped call is deduped by.

        §6.4's repeated-call-id rule, per method: the caller's
        ``idempotency_key`` for ``call_agent``; the question digest for
        ``gate`` (so the same question with different evidence is a
        different request under the same id — exactly the divergence
        case); the ``action``+``resource`` pair for ``policy.check``. The
        digest is the journal's own fingerprint over the canonical
        request fields, so the dedup identity and the journalled identity
        are one and the same computation.
        """
        if isinstance(request, CallAgentRequest):
            call_id = f"call_agent:{request.idempotency_key}"
        elif isinstance(request, GateRequest):
            question_digest = hashlib.sha256(request.question.encode("utf-8")).hexdigest()
            call_id = f"gate:{question_digest}"
        else:
            call_id = f"policy_check:{request.action}:{request.resource}"
        return call_id, fingerprint(method, canonical)

    async def _execute_reshaped(
        self,
        request: CallAgentRequest | GateRequest | PolicyCheckRequest,
        claims: RunScopedTokenClaims,
        seq: int,
    ) -> dict[str, Any]:
        """Dispatch one parsed reshaped request to its seam, under the deadline."""
        started = self._clock()
        if isinstance(request, CallAgentRequest):
            return await self._dispatch_call_agent(request, claims, seq, started)
        if isinstance(request, GateRequest):
            return await self._open_package_gate(request, seq, started)
        return await self._check_package_policy(request, claims, started)

    async def _within_deadline(
        self, work: Coroutine[Any, Any, _T], started: float
    ) -> _T:
        """Await one reshaped call's work under the per-call wall clock (§6.4).

        The clock is injectable (tests pin it); the budget is computed
        from it and the enforcement is the loop's own timeout, so a call
        that overruns is cancelled and refused as the named budget
        refusal — the wire code is the error table's ``-32001``, the same
        refusal any wall clock in the platform carries. The outcome of
        work cancelled mid-flight is its FAILED row, never a fabricated
        result; a seam whose work cannot tolerate cancellation must say
        so in its own contract.
        """
        remaining: float | None = None
        if self._call_deadline_s is not None:
            elapsed = self._clock() - started
            remaining = self._call_deadline_s - elapsed
            if remaining <= 0:
                # The budget was spent before the work began: refuse without
                # executing — and close the not-yet-awaited coroutine so the
                # refusal leaves no dangling work behind it.
                work.close()
                raise BudgetExceededError(
                    "call_deadline_s",
                    self._call_deadline_s,
                    elapsed,
                    detail=(
                        "the per-call wall clock was exhausted before the "
                        "call executed"
                    ),
                )
        try:
            if remaining is None:
                return await work
            return await asyncio.wait_for(work, timeout=remaining)
        except TimeoutError as exc:
            raise BudgetExceededError(
                "call_deadline_s",
                self._call_deadline_s if self._call_deadline_s is not None else 0.0,
                self._clock() - started,
                detail=(
                    "the per-call wall clock ran out mid-execution; the "
                    "call's FAILED row is the record"
                ),
            ) from exc

    async def _dispatch_call_agent(
        self,
        request: CallAgentRequest,
        claims: RunScopedTokenClaims,
        seq: int,
        started: float,
    ) -> dict[str, Any]:
        """Serve ``ctx.call_agent``: approve the target, bind the authority, dispatch.

        The target must be one of the verified token's approved subagent
        manifests — the §6.3 scoping enforced host-side before the
        dispatcher is reached, so a package cannot even hand the
        dispatcher a target its token does not name. Everything
        authority-bearing is derived here (the run's ids, the
        declaration's package identity, the granted capabilities, the
        approved manifests) and handed to the seam as
        :class:`DispatchAuthority`; nothing caller-supplied beyond the
        closed request itself crosses into the dispatch.
        """
        if request.target not in claims.allowed_subagent_manifests:
            return CallAgentResult(
                state="refused",
                refusal_code="CALL_AGENT_TARGET_NOT_APPROVED",
                detail=(
                    f"target {request.target!r} is not in the run token's "
                    "approved subagent manifests"
                ),
            ).as_wire()
        authority = DispatchAuthority(
            serving_run_id=self._journal.run_id,
            correlation_id=claims.correlation_id,
            package_name=self._declaration.name,
            package_version=self._declaration.version,
            granted_capabilities=frozenset(capability.value for capability in self._grants),
            allowed_subagent_manifests=frozenset(claims.allowed_subagent_manifests),
            delegation_depth=1,
        )
        self._dispatch_in_flight = True
        try:
            result = await self._within_deadline(
                self._dispatcher.dispatch_call_agent(request, authority), started
            )
        finally:
            self._dispatch_in_flight = False
        _validated_call_agent_result(result)
        return result.as_wire()

    async def _open_package_gate(
        self, request: GateRequest, seq: int, started: float
    ) -> dict[str, Any]:
        """Serve ``ctx.gate``: open the gate through the sink, answer parked.

        The result is always the contract's creation state (``parked``):
        there is no package-visible approved shape and no wire path that
        approves, rejects or clears a gate — the human answer continues
        through the operator-facing gate machinery the sink is wired to.
        The origin facts ride the sink call (package identity from the
        declaration, run and seq from the journal — host-derived, never
        caller-supplied) so the operator row can record where the gate
        came from; that origin is the only thing that distinguishes a
        package-created gate in the operator path.
        """
        origin = {
            "kind": "package",
            "run_id": str(self._journal.run_id),
            "seq": seq,
            "package": self._declaration.name,
            "package_version": self._declaration.version,
        }
        gate_id = await self._within_deadline(
            self._gate_sink.open_gate(request, origin=origin), started
        )
        if not isinstance(gate_id, str) or not gate_id:
            raise RpcPipelineError("the gate sink returned no gate id")
        return GateRequestResult(gate_id=gate_id).as_wire()

    async def _check_package_policy(
        self,
        request: PolicyCheckRequest,
        claims: RunScopedTokenClaims,
        started: float,
    ) -> dict[str, Any]:
        """Serve ``ctx.policy.check``: the host's policy path, host-derived context.

        The engine is the host's own — by default
        :func:`paa.pipelines.base.compute_grants`, the same grant policy
        function the run's mint applied — and it is given a
        :class:`PolicyCheckContext` derived from the serving run. The
        caller names only the action and the resource, so there is
        nothing on the wire that could make the answer more permissive
        than the native path's answer to the identical question.
        """
        context = PolicyCheckContext(
            serving_run_id=self._journal.run_id,
            correlation_id=claims.correlation_id,
            package_name=self._declaration.name,
            package_version=self._declaration.version,
            granted_capabilities=frozenset(capability.value for capability in self._grants),
        )
        verdict = await self._within_deadline(
            self._policy_engine.check_policy(request, context), started
        )
        if not isinstance(verdict, PolicyCheckResult):
            raise RpcPipelineError(
                "the policy engine returned a result outside the contract"
            )
        return verdict.as_wire()

    def _check_result_bound(self, result: dict[str, Any]) -> None:
        """The §6.4 output-size limit: the reply the wire may carry."""
        encoded = canonical_json(result).encode("utf-8")
        if len(encoded) > self._max_result_bytes:
            raise OutputTooLargeError(
                "the call's wire result exceeds the host's output bound",
                limit_bytes=self._max_result_bytes,
                actual_bytes=len(encoded),
            )

    async def _execute_declare(
        self, seq: int, params: Mapping[str, Any]
    ) -> tuple[dict[str, Any], EffectSpec | None]:
        """Serve ``ctx.effects.declare``: validate, mint, name the reply.

        The door's order is the wire's own: the PROPOSED row has landed
        (the generic path above), the whole declare is validated now (one
        bad entry refuses the whole call — nothing half-recorded), and the
        minted effect rides this call's own ``call_completed`` (the caller
        passes it through, so the owner is the declare call itself). The
        v1 multiplicity is one effect per journalled call: the seq stream
        is the child's, so a child declaring K effects pipelines K declare
        calls, and a larger list refuses by name rather than silently
        under-record. The reply is bounded vocabulary only — status,
        count, kind — never the declared paths (they ride the effect
        record, whose compensation field is the ledger's designed home
        for them).
        """
        raw = params.get("effects")
        if not isinstance(raw, list):
            raise InvalidCallParamsError(
                "the call's 'effects' param must be a list", param="effects"
            )
        declared = parse_declared_effects(raw)
        if len(declared) > 1:
            raise DeclaredEffectRefused(
                "one declared effect per declare call; pipeline one declare "
                "call per effect"
            )
        validate_against_jail(declared, self._workspace)
        if not declared:
            return {"status": "completed", "declared": 0}, None
        spec = mint_declared_effect(declared[0], self._journal.run_id, seq)
        return (
            {"status": "completed", "declared": 1, "kind": spec.kind.value},
            spec,
        )

    def _require_token(self, capability: Capability, token: Any) -> None:
        """The grant check: the wire token must be this run's minted nonce.

        An ungranted capability has no token in the child's env at all
        (the mint only covers the granted set), so the absent-token and
        forged-token cases are the same refusal — which is the point of
        delivering tokens out of band: there is nothing to guess.
        """
        minted = self._grants.token_for(capability)
        expected = minted.nonce if minted is not None else None
        if not isinstance(token, str) or token != expected:
            raise CapabilityNotGrantedError(
                capability.value, (cap.value for cap in self._grants)
            )

    async def _execute(self, method: str, params: Mapping[str, Any]) -> Any:
        """Dispatch one validated call to the facade, JSON in, JSON out."""
        if method == "think":
            schema = params.get("schema")
            if schema is not None and not isinstance(schema, Mapping):
                raise InvalidCallParamsError(
                    "the call's 'schema' param must be an object", param="schema"
                )
            budget = _opt_int(params, "budget")
            role = params.get("role", "worker")
            if not isinstance(role, str) or not role:
                raise InvalidCallParamsError(
                    "the call's 'role' param must be a non-empty string",
                    param="role",
                )
            return await self._facade.think(
                _req_str(params, "prompt"),
                schema=dict(schema) if schema is not None else None,
                role=role,
                budget=budget,
            )
        if method == "use_skill":
            args = params.get("args")
            if not isinstance(args, Mapping):
                raise InvalidCallParamsError(
                    "the call's 'args' param must be an object", param="args"
                )
            return await self._facade.use_skill(_req_str(params, "skill"), dict(args))
        if method == "recall":
            k = params.get("k", 10)
            if isinstance(k, bool) or not isinstance(k, int) or k < 1:
                raise InvalidCallParamsError(
                    "the call's 'k' param must be a positive int", param="k"
                )
            return await self._facade.recall(_req_str(params, "query"), k=k)
        if method == "remember":
            fact = params.get("fact")
            if not isinstance(fact, Mapping):
                raise InvalidCallParamsError(
                    "the call's 'fact' param must be an object", param="fact"
                )
            await self._facade.remember(dict(fact))
            return None
        if method == "commit":
            steps = _opt_int(params, "steps_completed")
            tokens_consumed = _opt_int(params, "tokens_consumed")
            if steps is None or tokens_consumed is None:
                raise InvalidCallParamsError(
                    "ctx.commit needs int 'steps_completed' and 'tokens_consumed'",
                )
            await self._facade.commit(
                steps_completed=steps, tokens_consumed=tokens_consumed
            )
            return None
        if method == "sub_run":
            task_input = params.get("input")
            if not isinstance(task_input, Mapping):
                raise InvalidCallParamsError(
                    "the call's 'input' param must be an object", param="input"
                )
            child = await self._facade.sub_run(
                _req_str(params, "name"), dict(task_input)
            )
            return {
                "status": child.status.value,
                "summary": child.summary,
                "metrics": dict(child.metrics),
            }
        if method == "plan_submit":
            steps = params.get("steps")
            if not isinstance(steps, list):
                raise InvalidCallParamsError(
                    "the call's 'steps' param must be an array", param="steps"
                )
            await self._facade.submit_plan(steps)
            return None
        if method == "now":
            return (await self._facade.now()).isoformat()
        if method == "random":
            return await self._facade.random()
        raise RpcPipelineError(  # pragma: no cover - the table is closed
            f"no handler for journal method {method!r}"
        )

    # -- cancellation -------------------------------------------------------

    async def cancel(self, reason: str = "cancelled") -> None:
        """Stop the run: the courtesy window, then the process-tree kill.

        Sends ``pipeline.cancel`` and waits one grace period for the child
        to stop itself (the SDK answers ``pipeline.run`` with ``-32005``
        and exits); a child that does not is killed as a whole tree — the
        sandbox session's own SIGTERM-grace-then-SIGKILL — and the run
        resolves as cancelled with the kill named. Safe to call before,
        during or after :meth:`run`; a run that already resolved is a
        no-op, and this method never raises in place of cancelling: a run
        future that resolves during the grace window (a dead stream, a
        divergence that raced the cancel) keeps its own verdict, and the
        close below still happens.
        """
        if self._session is None or self._closed:
            return
        run_future = self._run_future
        if run_future is not None and run_future.done():
            return
        # The cancel landed: from here the run's exception path converts a
        # handshake-era dead stream into the cancelled verdict instead of
        # surfacing a raw ConnectionError.
        self._cancelled = True
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._cancel_grace_s
        # The grace is spent or the child is gone; the kill decides.
        with contextlib.suppress(TimeoutError, ConnectionError):
            await self._request(
                "pipeline.cancel",
                {"reason": reason},
                timeout_seconds=self._cancel_grace_s,
            )
        if run_future is not None:
            remaining = deadline - loop.time()
            if remaining > 0 and not run_future.done():
                try:
                    await asyncio.wait_for(
                        asyncio.shield(run_future), timeout=remaining
                    )
                    return  # the child answered within the grace period
                except asyncio.CancelledError:
                    raise
                except Exception:
                    # The grace expired (TimeoutError), or the run future
                    # resolved with an exception while the grace was
                    # running — a dead stream (ConnectionError) or a
                    # divergence stop that raced this cancel. Either way
                    # the tail owns the close, and the resolved future's
                    # own verdict stands: a cancel unwinds with neither.
                    log.debug(
                        "pipeline.rpc.cancel_grace_suppressed",
                        grace_seconds=remaining,
                    )
        # The grace is spent: resolve the run as cancelled *before* the
        # kill, so the read loop's EOF handling cannot race this verdict.
        if run_future is not None and not run_future.done():
            run_future.set_exception(
                PipelineCancelledError(
                    "the pipeline did not stop within the grace period; "
                    "its process tree was killed"
                )
            )
        await self._close()

    async def _stop_the_run(self, error: Exception) -> None:
        """Fail the run and kill the tree — the divergence stop."""
        if self._run_future is not None and not self._run_future.done():
            self._run_future.set_exception(error)
        await self._close()
