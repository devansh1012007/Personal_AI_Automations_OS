"""The ACP subagent adapter — one mediated external harness run (spec §5.2).

One layer above :mod:`paa.acp.client`: that client already mediates a
contained ACP agent (permission asks answered by the deterministic
tool-permission policy, file reads jailed to the spawn workspace, every
mediated call journalled); this adapter turns the client into a
:class:`~paa.agents.invocation.SubagentAdapter` — the *how* half of the
host's dispatch decision, executing exactly one host-minted
:class:`~paa.agents.invocation.InvocationContext`.

The authority-bearing facts are the context's, never the adapter's: the child
runs the argv of the **verified thread-harness binding** the manifest names
(:func:`paa.thread.harness.get_binding` with ``require_verified=True`` — an
unknown or unverified row refuses before anything spawns), in the workspace
the host declared on the context (``task_context`` carries the jailed path;
the host mints it, the adapter only resolves and refuses its absence), with
the binding's own ``env_for(context)`` (thread markers plus the binding's
allowlisted vendor state roots) merged with ``ctx.env_release`` as the child
environment — the binding's validated form winning for any name both
allowlist, never inheriting unrelated host variables. The adapter owns
only the mechanics: negotiate protocol version + capabilities, open one
session, drive one prompt turn, stream updates, honour the wall clock, and
tear the process down (``cancel()`` → ``close()`` → whole-tree kill) on every
exit.

The outcome vocabulary is the protocol's own, mapped honestly — never invent
a completion:

- the turn answered ``end_turn`` → ``COMPLETED``;
- the turn answered ``cancelled`` → ``CANCELLED``;
- the invocation's own wall clock expired → ``TIMEOUT`` (the turn is
  cancelled, then the process tree killed and reaped);
- the pipe broke mid-turn, the agent stream closed under a live turn, or a
  turn ended with no usable stop reason → ``OUTCOME_UNKNOWN`` — the child's
  fate is genuinely not known, and the caller parks it, never retries it;
- every other exception (handshake refused, version mismatch, agent error,
  a nested per-call client timeout, an adapter bug) → ``FAILED``.

Evidence is recorded at the tier the adapter can actually attest, never
above the manifest's declared cap: **T2** only when the journalled mediation
boundary was wired (the adapter's own construction carries the ledger that
makes every permission ask and file read an auditable row) *and* the run
reached an answer inside it — a session was created and a prompt came back.
Anything shorter is **T1** observed.

v1 deferrals, stated plainly: one turn per invocation on a fresh session
(the adapter's own rule — the client speaks ``session/load``, but this
adapter does not yet thread a segment's recorded id into it; the resume
doors today are ``paa acp client --session-id`` and the ``builtin.acp-client``
pipeline's ``session_id`` param), no modes, no elicitation; the
child's streamed transcript is observed as a bounded preview and never
persisted (the recorder's job) — but the *whole observed stream* is
attested by a running digest: one sha256 over ``canonical_json`` of every
``session/update`` params object received, in arrival order, hashed before
any shape filtering, so the transcript attestation covers malformed frames
the bounded preview deliberately skips (INV-07 Option A). Usage is attested
as the explicit ``unavailable`` claim (T-307, INV-06 §(a)1): the v1-minimal
ACP wire carries no usage vocabulary at all — ``session/update`` streams
``agent_message_chunk`` frames only, and nothing in the protocol names a
token or cost count — so the honest attestation is "no usage attested",
never an invented count; the orchestrator still reconciles the reservation
as the charge (the unknown-usage rule), and the typed claim retires this
adapter's leg of the settle's note-parse bridge: ``usage`` is read first,
and it says ``unavailable`` on every exit path alike.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Protocol

from paa.agents.invocation import (
    InvocationContext,
    InvocationOutcome,
    InvocationResult,
    InvocationUsage,
)
from paa.core.errors import PaaError
from paa.ledger.events import canonical_json

if TYPE_CHECKING:  # pragma: no cover - import for type checking only
    from paa.coder.permissions import ToolPermissionPolicy
    from paa.ledger.store import LedgerStore
    from paa.sandbox.base import Sandbox
    from paa.thread.harness import BindingContext, HarnessBinding
    from paa.thread.harness_runner import HarnessRunner

__all__ = [
    "ADAPTER_BINDING_REFUSED",
    "ADAPTER_NO_WORKSPACE",
    "ADAPTER_WALL_CLOCK_UNBOUNDED",
    "AcpClientFactory",
    "AcpClientLike",
    "AcpSubagentAdapter",
    "make_acp_client_factory",
]

#: The named adapter refusals. They ride the raised :class:`PaaError`'s
#: ``details['reason']`` so the host — and the journal — can match on the
#: reason without parsing prose. A refusal raises: unlike the dispatcher's
#: refusals, these are boundary conditions behind an admitted dispatch, and
#: the caller's own finally-block releases the reservation.
ADAPTER_BINDING_REFUSED: Final = "ADAPTER_BINDING_REFUSED"
ADAPTER_NO_WORKSPACE: Final = "ADAPTER_NO_WORKSPACE"
ADAPTER_WALL_CLOCK_UNBOUNDED: Final = "ADAPTER_WALL_CLOCK_UNBOUNDED"

#: Evidence tiers, weakest first — the same ordered vocabulary the manifest
#: registry and the thread harness registry compare caps with.
_TIERS: Final = ("T1", "T2", "T3")

#: The cap on the child's collected streamed text, and on the detail string.
#: Full transcripts are the recorder's job; the adapter keeps a bounded
#: preview and attests two digests over it and over the whole observed
#: stream — ``result_digest`` over exactly the bytes it kept,
#: ``transcript_digest`` over every frame it observed (kept or not).
_MAX_RESULT_CHARS: Final = 4000
_MAX_DETAIL_CHARS: Final = 300

#: The stop reasons ACP defines for a turn's end: the model finished on its
#: own, or the client cancelled. Any other value (or none at all) is not a
#: fate this adapter guesses at.
_END_TURN: Final = "end_turn"
_CANCELLED: Final = "cancelled"


def _default_clock() -> float:
    return time.monotonic()


class AcpClientLike(Protocol):
    """The async surface of :class:`paa.acp.client.AcpClient` this adapter drives.

    Structural, so a test's protocol-level fake needs no inheritance; the
    real client satisfies it as-is. Each method is awaited at most once per
    invocation — the client's own one-turn-at-a-time rule backs this up.
    """

    async def start(
        self,
        sandbox: Sandbox,
        *,
        workspace: Path | str,
        env: dict[str, str] | None = None,
        timeout_seconds: float | None = None,
        memory_mb: int = 256,
        cpu_cores: float = 0.5,
        allow_network: bool = False,
    ) -> None: ...

    async def initialize(self, *, timeout_seconds: float = 10.0) -> dict[str, Any]: ...

    async def new_session(self, *, timeout_seconds: float = 10.0) -> str: ...

    async def prompt(
        self,
        session_id: str,
        text: str,
        *,
        on_update: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        timeout_seconds: float = 60.0,
    ) -> str: ...

    async def cancel(self, session_id: str) -> None: ...

    async def close(self) -> Any: ...


#: Builds one client for the resolved binding argv. The default factory
#: (:func:`make_acp_client_factory`) wires the deterministic permission
#: policy and the ledger that make a run a journalled-mediation run; a test
#: fake is injected here instead.
AcpClientFactory = Callable[[tuple[str, ...]], AcpClientLike]


def make_acp_client_factory(
    policy: ToolPermissionPolicy,
    ledger: LedgerStore | None,
) -> AcpClientFactory:
    """The production client factory: a real :class:`AcpClient` per invocation.

    ``policy`` is the deterministic :class:`~paa.coder.permissions.ToolPermissionPolicy`
    the mediated boundary answers permission asks with, and ``ledger`` the
    store every mediated call is journalled to — the pair that arms the
    boundary the evidence tier is attested from. A factory, not a bare
    client, because a client is per-invocation state: one process, one
    conversation, torn down at the end of the run that started it.
    """
    from paa.acp.client import AcpClient

    def factory(command: tuple[str, ...]) -> AcpClientLike:
        return AcpClient(command, policy=policy, ledger=ledger)

    return factory


@dataclass(frozen=True, slots=True)
class AcpSubagentAdapter:
    """Start a supported ACP process and normalize its outcome.

    All collaborators are injected at construction and treated as read-only
    facts: the sandbox the child process is contained in, the permission
    policy its asks are answered by, the ledger its mediated calls are
    journalled to (``None`` = the boundary is armed but not journalled, and
    the run attests T1), the client factory (``None`` = the real
    :class:`AcpClient`), and the clock its wall clock is measured on — an
    injectable seam, so tests step time instead of sleeping.
    """

    sandbox: Sandbox
    policy: ToolPermissionPolicy
    ledger: LedgerStore | None = None
    client_factory: AcpClientFactory | None = None
    clock: Callable[[], float] = _default_clock
    #: The child process's memory cap, in megabytes. The recorded OpenCode
    #: evidence (interop spec §10.5, 2026-12-18 thread run) is that 512 MB
    #: OOM-killed a real task and 2048 MB let it complete, so the default is
    #: the observed-sufficient figure — a host that knows its agent needs
    #: less can lower it; nothing here raises it past the sandbox's own limit.
    memory_mb: int = 2048
    runner: HarnessRunner | None = None

    def _harness_runner(self) -> HarnessRunner:
        if self.runner is not None:
            return self.runner
        from paa.thread.harness_runner import HarnessRunner

        return HarnessRunner(sandbox=self.sandbox)

    async def invoke(self, ctx: InvocationContext) -> InvocationResult:
        """Run the ACP child the host-minted context describes.

        The lifecycle, in the order the journal needs: refuse the unrunnable
        (unverified binding, undeclared workspace, unbounded wall clock)
        before anything spawns, start the contained process, negotiate,
        open one session, drive the turn under the deadline, and tear the
        process down on every path. The result is total: an outcome is
        always named, ``None`` digests are honest-absent, and a killed child
        is never reported as a completion.
        """
        runner = self._harness_runner()
        binding = self._verified_binding(ctx)
        workspace = self._workspace_of(ctx)
        budget_s = self._wall_clock_of(ctx)
        # The child env is built here, not read raw from ``ctx.env_release``:
        # the release rides first and the binding's validated resolution
        # overlays it (see ``_child_env_for``), and the runner uses the
        # override verbatim — so the form the binding validated is the form
        # that rides the version probe and the child alike. Building it
        # before ``prepare`` keeps a binding refusal (a relative XDG host
        # path, say) ahead of any spawn, the probe included.
        child_env = self._child_env_for(
            binding, self._binding_context_for(ctx, workspace), ctx
        )
        from paa.thread.harness_runner import HarnessLaunchRequest

        prepared = await runner.prepare(
            HarnessLaunchRequest(
                harness_name=binding.name,
                workspace=workspace,
                # #300: the thread slot carries the ThreadEngine thread the
                # orchestrator linked under the parent task when one exists — a
                # minted thread id the harness markers attribute the run to — else
                # the correlation id, an attribution marker with no thread record.
                thread_id=ctx.thread_id or ctx.correlation_id,
                segment_id=ctx.invocation_id,
                timeout_s=budget_s,
                memory_mb=self.memory_mb,
                env_override=child_env,
            )
        )
        started_at = self.clock()
        # The mediation boundary this adapter can attest from its own
        # construction: a wired ledger makes every mediated call auditable.
        # The client factory is construction-time, host-injected wiring (the
        # injectable seam tests and the composition root use), so the
        # attestation is the ledger wire — a run with no wired ledger is
        # observed-only T1, whatever client produced it.
        journalled_boundary = self.ledger is not None
        factory = self.client_factory
        if factory is None:
            factory = make_acp_client_factory(self.policy, self.ledger)
        from paa.acp.client import AcpClient

        client = factory(prepared.argv)
        if isinstance(client, AcpClient) and client.correlation_id is None:
            client.bind_correlation_id(_invocation_correlation_uuid(ctx.correlation_id))
        session_id: str | None = None
        turn_in_flight = False
        turn_answered = False
        result_text_parts: list[str] = []
        transcript = _TranscriptAttestation()
        outcome = InvocationOutcome.OUTCOME_UNKNOWN
        exit_state: str | None = None
        detail = ""
        try:
            self._assert_budget_left(budget_s, started_at)
            await self._within_budget(
                lambda: client.start(
                    runner.sandbox,
                    workspace=workspace,
                    env=prepared.env,
                    timeout_seconds=None,
                    memory_mb=self.memory_mb,
                ),
                budget_s,
                started_at,
            )
            self._assert_budget_left(budget_s, started_at)
            await self._within_budget(client.initialize, budget_s, started_at)
            self._assert_budget_left(budget_s, started_at)
            requested_session = (ctx.acp_session_id or "").strip()
            if requested_session:
                load_fn = getattr(client, "load_session", None)
                if not callable(load_fn):
                    raise RuntimeError("ACP client does not support session/load")
                session_id = await self._within_budget(
                    lambda: load_fn(requested_session), budget_s, started_at
                )
            else:
                session_id = await self._within_budget(
                    client.new_session, budget_s, started_at
                )
            turn_in_flight = True
            self._assert_budget_left(budget_s, started_at)
            stop_reason = await self._within_budget(
                lambda: client.prompt(
                    session_id,
                    ctx.task_prompt,
                    on_update=_text_collector(result_text_parts, transcript),
                    timeout_seconds=max(0.0, budget_s - (self.clock() - started_at)),
                ),
                budget_s,
                started_at,
            )
            turn_in_flight = False
            turn_answered = True
            exit_state = stop_reason or None
            outcome, detail = _outcome_of_stop_reason(stop_reason)
        except _BudgetExceeded:
            outcome = InvocationOutcome.TIMEOUT
            exit_state = None
            detail = (
                "the child exceeded its wall clock; the turn was cancelled and "
                "the process tree killed and reaped"
            )
        except asyncio.CancelledError:
            # Parent cancellation: the child must not outlive the run that
            # owns it. The teardown below kills and reaps; the cancellation
            # still propagates so the host records the CANCELLED fate.
            raise
        except ConnectionError as exc:
            # Lost pipe mid-conversation: the agent's fate is genuinely
            # unknown — never a completion, never a retry.
            outcome = InvocationOutcome.OUTCOME_UNKNOWN
            exit_state = None
            detail = _bounded(f"the ACP process was lost mid-run: {exc}")
        except Exception as exc:
            outcome = InvocationOutcome.FAILED
            exit_state = None
            detail = _bounded(f"{type(exc).__name__}: {exc}")
        finally:
            await self._teardown(client, session_id, cancel_first=turn_in_flight)
        ended_at = self.clock()
        result_text = _bounded_text("".join(result_text_parts))
        return InvocationResult(
            outcome=outcome,
            evidence_tier_achieved=_achieved_tier(
                journalled_boundary=journalled_boundary,
                turn_answered=turn_answered,
                manifest_tier=ctx.manifest.evidence_tier,
            ),
            result_digest=(
                hashlib.sha256(result_text.encode("utf-8")).hexdigest()
                if result_text
                else None
            ),
            result_text=result_text,
            transcript_digest=transcript.digest,
            bypass_paths=frozenset(ctx.manifest.known_bypass_paths)
            | frozenset(binding.known_bypass_paths),
            exit_state=exit_state,
            # The typed usage attestation (T-307): the ACP wire carries no
            # usage vocabulary, so the claim is the explicit no-attestation
            # one — identical in behaviour to the pre-field ``usage_note=None``
            # (the settle charges the reservation as unknown usage), but the
            # typed vocabulary now says so instead of saying nothing, and the
            # note-parse bridge no longer carries this adapter's traffic.
            usage=InvocationUsage(provenance="unavailable"),
            started_at=started_at,
            ended_at=ended_at,
            detail=detail,
            acp_session_id=session_id,
        )

    # -- the runnable facts --------------------------------------------------

    def _verified_binding(self, ctx: InvocationContext) -> HarnessBinding:
        """The binding the manifest names, refused unless its facts verified.

        The one launch gate that makes a manifest's ``binding_id`` mean
        something at runtime: an unknown or unverified row raises the named
        refusal before any child process exists.
        """
        from paa.thread.harness import get_binding

        binding_id = ctx.manifest.binding_id or ""
        try:
            return get_binding(binding_id, require_verified=True)
        except PaaError as exc:
            raise PaaError(
                "the ACP manifest's harness binding does not resolve to a "
                "verified row",
                reason=ADAPTER_BINDING_REFUSED,
                manifest_id=ctx.manifest.id,
                binding_id=binding_id,
                original=exc.message,
            ) from exc

    def _workspace_of(self, ctx: InvocationContext) -> Path:
        """The jailed workspace the host declared on the context.

        An external child without a declared workspace is refused: scoping a
        mediated agent to no workspace is not a run this adapter can attest
        anything about.
        """
        from paa.sandbox.base import resolve_workspace

        declared = (ctx.task_context or "").strip()
        if not declared:
            raise PaaError(
                "the invocation context declares no workspace for the external child",
                reason=ADAPTER_NO_WORKSPACE,
                invocation_id=ctx.invocation_id,
                manifest_id=ctx.manifest.id,
            )
        return resolve_workspace(Path(declared))

    @staticmethod
    def _wall_clock_of(ctx: InvocationContext) -> float:
        """The wall-clock bound the host minted, or the named refusal.

        Spec §3.4: PAA enforces wall-clock deadlines. A missing bound is not
        silently read as unlimited authority for an external child.
        """
        if ctx.timeout_s is None or ctx.timeout_s <= 0:
            raise PaaError(
                "an external child requires a wall-clock bound the host did not mint",
                reason=ADAPTER_WALL_CLOCK_UNBOUNDED,
                invocation_id=ctx.invocation_id,
                manifest_id=ctx.manifest.id,
            )
        return float(ctx.timeout_s)

    @staticmethod
    def _binding_context_for(ctx: InvocationContext, workspace: Path) -> BindingContext:
        """Build the binding context carrying the invocation's identities.

        The thread slot carries the ThreadEngine thread the orchestrator linked
        under the parent task when one exists — the id the harness markers
        attribute the run to — and else the correlation id, an attribution
        marker with no thread record; the invocation id rides the segment
        slot. The runner fills its own context's thread slot from the same
        identities for the argv (#300), so the markers and the argv never
        name different threads for one launch.
        """
        from paa.thread.harness import BindingContext

        return BindingContext(
            workspace=workspace,
            thread_id=ctx.thread_id or ctx.correlation_id,
            segment_id=ctx.invocation_id,
        )

    @staticmethod
    def _child_env_for(
        binding: HarnessBinding,
        binding_context: BindingContext,
        ctx: InvocationContext,
    ) -> dict[str, str]:
        """Build the child env with authoritative binding attribution markers.

        ``binding.env_for`` supplies the binding-allowlisted vendor state
        roots and attribution markers (``PAA_THREAD_ID`` /
        ``PAA_THREAD_SEGMENT``). ``ctx.env_release`` may supply
        manifest-allowlisted values, but the binding's own resolution is
        overlaid after it — a name both the manifest releases and the binding
        allowlists (the opencode XDG state roots, say) rides the validated
        form ``env_for`` built (expanded, absolute, vendor-defaulted), never
        the raw host string the release carries — and the binding's
        ``env_factory`` markers are overlaid last of all so
        ``ctx.env_release`` cannot overwrite attribution. A ``ThreadError``
        from ``binding.env_for`` (for example, a relative ``XDG_*`` host
        path) refuses before spawn with ``ADAPTER_BINDING_REFUSED``.
        """
        from paa.thread.errors import ThreadError

        try:
            env = binding.env_for(binding_context)
        except ThreadError as exc:
            raise PaaError(
                "the ACP manifest's harness binding refused its child environment",
                reason=ADAPTER_BINDING_REFUSED,
                manifest_id=ctx.manifest.id,
                binding_id=binding.name,
                original=exc.message,
            ) from exc
        markers = (
            dict(binding.env_factory(binding_context))
            if binding.env_factory is not None
            else {}
        )
        # The release rides first: names only the manifest allowlists keep
        # the released value, while every name the binding itself allowlists
        # is re-overlaid with the form ``env_for`` validated (a host
        # ``~/.config`` literal expanded, a set-but-blank root replaced by
        # the vendor default) instead of the raw host string the release
        # carried. The markers ride last of all, so attribution stays
        # authoritative over both.
        return {**ctx.env_release, **env, **markers}

    # -- the wall clock --------------------------------------------------------

    def _assert_budget_left(self, budget_s: float, started_at: float) -> None:
        """Refuse before the next phase when the wall clock is already gone.

        Checked *before* the phase's coroutine is built, so a dead budget
        never leaves an un-awaited coroutine behind.
        """
        if self.clock() - started_at >= budget_s:
            raise _BudgetExceeded()

    async def _within_budget(
        self, make: Callable[[], Any], budget_s: float, started_at: float
    ) -> Any:
        """Await one phase under the invocation's remaining wall clock.

        The phase's awaitable is built by ``make`` only after the remaining
        budget is checked, so a dead budget never leaves an un-awaited
        coroutine behind. A phase that outlives the budget raises
        :class:`_BudgetExceeded` — deliberately not a bare
        :class:`TimeoutError`, so the two are distinguishable: the host's own
        deadline expiry (the budget is gone when the timeout fires) maps to
        TIMEOUT, while a nested per-call client timeout that fires with
        budget still left (a stalled handshake, say) maps to FAILED.
        """
        remaining = budget_s - (self.clock() - started_at)
        if remaining <= 0:
            raise _BudgetExceeded()
        try:
            return await asyncio.wait_for(make(), timeout=remaining)
        except TimeoutError:
            if self.clock() - started_at >= budget_s:
                raise _BudgetExceeded() from None
            raise

    async def _teardown(
        self, client: AcpClientLike, session_id: str | None, *, cancel_first: bool
    ) -> None:
        """The teardown ladder: cancel the turn (when one is in flight), then
        close — the whole-tree kill. Best-effort by contract: a teardown
        failure must not replace the outcome the caller is about to record.

        Each await is shielded: a second cancellation delivered *during* the
        ladder — the parent cancelling again while ``cancel`` is in flight —
        must not abort the ladder halfway, or the ACP process outlives the
        run that owns it (exactly the leak the finally-block exists to
        close). :func:`asyncio.shield` keeps the step running; the
        ``CancelledError`` the awaiting task sees is suppressed alongside
        the ordinary failures, so cancel→close always completes.
        """
        if session_id is not None and cancel_first:
            with contextlib.suppress(Exception, asyncio.CancelledError):
                await asyncio.shield(client.cancel(session_id))
        with contextlib.suppress(Exception, asyncio.CancelledError):
            await asyncio.shield(client.close())


class _BudgetExceeded(Exception):
    """The invocation's own wall clock expired."""


def _outcome_of_stop_reason(stop_reason: str) -> tuple[InvocationOutcome, str]:
    """Map the agent's own stop reason onto the outcome vocabulary.

    ``end_turn`` is the one completion ACP names; ``cancelled`` is a fate we
    know; anything else — including a turn that ended with no reason at all —
    is honestly unknown rather than a guessed completion.
    """
    if stop_reason == _END_TURN:
        return InvocationOutcome.COMPLETED, ""
    if stop_reason == _CANCELLED:
        return InvocationOutcome.CANCELLED, "the agent reported the turn as cancelled"
    return (
        InvocationOutcome.OUTCOME_UNKNOWN,
        _bounded(f"the turn ended with stopReason {stop_reason!r}"),
    )


def _achieved_tier(
    *, journalled_boundary: bool, turn_answered: bool, manifest_tier: str
) -> str:
    """The tier the adapter can attest, never above the manifest's cap.

    T2 (mediated) is claimed only when both facts hold: the run went through
    a client whose mediated surface was journalled (the adapter's own ledger
    wire), and the turn reached an answer inside that surface — a session
    was created and a prompt came back. A run that died before the mediated
    surface existed is observed-only T1, whatever the manifest declares.
    """
    achieved = "T2" if (journalled_boundary and turn_answered) else "T1"
    if achieved not in _TIERS or manifest_tier not in _TIERS:
        return "T1"
    return _TIERS[min(_TIERS.index(achieved), _TIERS.index(manifest_tier))]


class _TranscriptAttestation:
    """The running digest over the *observed* update stream (INV-07 Option A).

    Every received ``session/update`` params object is fed to a sha256 as
    ``canonical_json(params) + b"\\n"`` in arrival order — **before** any
    shape filtering — so the digest attests the whole observed stream, not
    just the usable text the bounded preview keeps (the collector's
    tolerance skips malformed updates; the digest must not). O(1) memory:
    one hasher plus a frame count, never a list of frames — a hostile child
    streaming unbounded updates grows nothing. Honest-None when zero frames
    were observed, and the digest of exactly the frames observed when the
    run died mid-stream (timeout, lost pipe, agent error alike): a partial
    stream is attested as the partial stream it was.
    """

    __slots__ = ("_frames", "_hasher")

    def __init__(self) -> None:
        self._hasher = hashlib.sha256()
        self._frames = 0

    def observe(self, params: dict[str, Any]) -> None:
        """Fold one observed frame into the running digest."""
        self._hasher.update(_frame_bytes(params))
        self._frames += 1

    @property
    def digest(self) -> str | None:
        """Hex when at least one frame was observed, else honest-absent."""
        return self._hasher.hexdigest() if self._frames else None


def _frame_bytes(params: dict[str, Any]) -> bytes:
    """The bytes one observed update frame contributes to the digest.

    ``canonical_json`` (the payload-hashing vocabulary the ledger's own
    chain uses) makes structurally equal frames byte-identical, and the
    trailing newline delimits adjacent frames so two short frames can never
    concatenate into a third, different frame. Not reachable from the wire
    — the client hands the sink JSON-decoded params — but a caller that
    hands the sink a non-JSON-native object still gets a deterministic,
    honest fold: the frame is counted and its container's type named, never
    its uncanonicalizable content guessed (``repr`` would embed addresses
    and break replay determinism).
    """
    try:
        return canonical_json(params).encode("utf-8") + b"\n"
    except TypeError:
        return f'{{"unserializable_frame": {type(params).__name__!r}}}\n'.encode()


def _text_collector(
    parts: list[str], transcript: _TranscriptAttestation
) -> Callable[[dict[str, Any]], Awaitable[None]]:
    """A streaming-update sink that keeps the agent's text chunks, bounded.

    The attestation fold happens first, on the whole params object, before
    any shape filtering — the digest attests the observed stream; the
    preview below is tolerant by shape, not by trust: only string text on
    the update's content object is kept, the total is capped, and a
    malformed update is skipped from the *preview* — a renderer must not
    kill the mediation (the client's own sink rule), and the result keeps a
    bounded preview, not a transcript.
    """

    async def sink(params: dict[str, Any]) -> None:
        transcript.observe(params)
        kept = "".join(parts)
        if len(kept) >= _MAX_RESULT_CHARS:
            return
        update = params.get("update")
        if not isinstance(update, dict):
            return
        content = update.get("content")
        if not isinstance(content, dict):
            return
        text = content.get("text")
        if isinstance(text, str) and text:
            parts.append(text[: _MAX_RESULT_CHARS - len(kept)])

    return sink


def _bounded(text: str) -> str:
    """One bounded line for the ledger-safe detail field."""
    return text[:_MAX_DETAIL_CHARS]


def _bounded_text(text: str) -> str:
    return text[:_MAX_RESULT_CHARS]


def _invocation_correlation_uuid(raw: str) -> uuid.UUID:
    """Turn an invocation correlation string into a stable ledger UUID.

    Valid UUID strings round-trip verbatim so ledger queries by the
    spawning invocation's UUID match directly; arbitrary string labels
    derive deterministically via UUIDv5 in a dedicated ACP namespace.
    """
    try:
        return uuid.UUID(raw)
    except ValueError:
        return uuid.uuid5(uuid.NAMESPACE_URL, f"paa:acp-invocation:{raw}")
