"""The in-process adapter: today's reviewed ``AgentMessage.run`` path, protocol-shaped.

Spec §5.2's INTERNAL kind. The orchestrator's :meth:`mediate_delegation`
runs a selected child exactly one way today — it mints an
:class:`~paa.agents.base.AgentMessage` from the child's
:class:`~paa.agents.base.AgentContext` and awaits ``agent.run(message,
child_ctx)`` (orchestrator.py's delegation tail). This adapter wraps that
path — field for field, no behavior change — behind the frozen
:class:`~paa.agents.invocation.SubagentAdapter` protocol, so the *how* of
an invocation stops being welded to the *whether* of dispatch.

The host-minted boundary
------------------------

Every authority-bearing field arrives in the
:class:`~paa.agents.invocation.InvocationContext` the host built from the
persisted mandate, the winning manifest and the active policy. The
adapter treats the context as read-only fact and never widens it:

* the message identity comes from the host-minted child
  :class:`~paa.agents.base.AgentContext` — the same source
  ``mediate_delegation`` uses today — and the adapter *refuses* (a
  :class:`ValueError`, a host-contract breach, not a child outcome) when
  the invocation context and the child context disagree about the task,
  the correlation or the parent: two identities for one child is a host
  bug, and running on either of them would be a lie about which child
  ran;
* ``sender``, ``intent`` and ``payload`` are constructor arguments, minted
  by the host exactly as ``mediate_delegation`` receives them from the
  delegating call today — the adapter never accepts a caller-supplied
  correlation ID, manifest ID or authority claim;
* ``env_release`` must be empty for an internal invocation: an in-process
  child shares the host's own process and environment, so there is no
  boundary to release through — a non-empty release is a host contract
  breach (``ValueError``), not a dial the adapter pretends to turn;
* ``timeout_s`` is observed here, with :func:`asyncio.timeout` — the
  protocol's rule that the adapter owns its wall clock. A
  :class:`TimeoutError` at this boundary is always the wall clock: an
  in-process child cannot surface its own ``TimeoutError`` past
  ``Agent.run`` (the base class converts every ``Exception`` into a
  structured failure), so mapping the escape to
  :data:`InvocationOutcome.TIMEOUT` is exact, not a guess.

The outcome mapping is the protocol's small vocabulary: a completed
:class:`~paa.agents.base.AgentResult` is ``COMPLETED``; a failed one, or
any exception the run itself raises, is ``FAILED``; the wall-clock expiry
is ``TIMEOUT``; an external cancellation — absorbed here so the caller
gets a journalable result instead of an interrupted await — is
``CANCELLED``.

What the adapter honestly attests
---------------------------------

``evidence_tier_achieved`` follows ADR-0060, and it is capped twice. An
in-process child runs inside PAA's own process, where its file effects
cross the journaled effects boundary — the mediated tier, T2, and the
same tier every shipped internal manifest declares. The adapter cannot
attest T3 (contained under ``SandboxSession``): it performs no containment
check, so it never claims one. And it never claims above the manifest's
own declared tier. The achieved tier is therefore the *weaker* of the
manifest's cap and T2, computed, not asserted.

``result_digest`` is the hex sha256 of the adapter's own ``result_text`` —
the repo hashes text inline at each boundary (no shared helper exists;
checked before writing this one), so the convention is repeated here
rather than invented. ``transcript_digest`` and the worktree digests are
``None`` and mean it: the in-process path keeps no separate transcript
artifact — the ledger's own journal is the transcript record — and the
worktree diff is the effects journal's artifact, not this adapter's.
``bypass_paths`` repeats the manifest's declared bypasses; an in-process
run crosses no new boundary the adapter could observe.

v1 deferrals, named
-------------------

* ``task_prompt`` is carried on the invocation context but not consumed
  here: the delegation ``payload`` is the task content, exactly what
  ``mediate_delegation`` forwards today — synthesizing a prompt key into
  the message would be a behavior change, and wiring ``task_prompt``
  into the internal payload is deferred with the orchestrator's adapter
  wiring (the external adapters are its consumers in v1).
* There is no kill/reap seam for an in-process child: the asyncio
  cancellation at the await boundary *is* the teardown, and the child
  holds no process to reap. The protocol's reaping rule bites the
  external adapters.
* Usage is visible in-process (tokens, latency, model), so the note
  reports what the child actually reported and the same count rides the
  typed attestation (C4, INV-06 §(a)1): a positive ``tokens_consumed``
  attests as ``total_tokens`` — the settle consumes it without parsing
  the string — while the legacy default-0 attests the explicit
  ``unavailable`` claim instead, because the int seam's documented
  under-count (INV-06 §(b)) cannot distinguish an attested zero from an
  unattested one and a "0 reported" claim would release the child's
  reservation for free (the settle gates release-on-zero on this field).
  A timed-out or cancelled run reports ``None`` — usage unknown is
  recorded, never invented.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
import uuid
from collections.abc import Mapping
from typing import Any, Final

from paa.agents.base import Agent, AgentContext, AgentMessage, AgentResult, MessageType
from paa.agents.invocation import (
    AdapterKind,
    InvocationContext,
    InvocationOutcome,
    InvocationResult,
    InvocationUsage,
)

__all__ = ["InternalPythonAgentAdapter"]

#: The evidence tiers, weakest first — the vocabulary
#: :mod:`paa.agents.manifest` registers rows with (ADR-0060).
_TIERS: Final = ("T1", "T2", "T3")

#: The strongest tier an in-process run can honestly attest (ADR-0060):
#: the child's effects cross PAA's own journaled boundary — mediated, T2 —
#: and the adapter performs no containment check, so it never claims T3.
_INTERNAL_ATTESTED_CEILING: Final = "T2"


def _achieved_tier(manifest_cap: str) -> str:
    """The honest tier: the weaker of the manifest's cap and T2 (ADR-0060)."""
    return _TIERS[min(_TIERS.index(manifest_cap), _TIERS.index(_INTERNAL_ATTESTED_CEILING))]


def _sha256_text(text: str) -> str:
    """Hex sha256 over the utf-8 bytes — the repo's inline hashing convention.

    No shared text-digest helper exists in the package (each boundary
    hashes inline — the ledger's digest helpers are event-specific), so
    the convention is repeated here rather than invented or imported.
    """
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class InternalPythonAgentAdapter:
    """Execute one host-minted internal invocation on the wrapped agent.

    Implements the :class:`~paa.agents.invocation.SubagentAdapter`
    protocol. One adapter wraps one agent under one host-minted child
    context — the pieces ``mediate_delegation`` holds at the moment it
    would have called ``agent.run`` itself — and is awaitable exactly
    once per invocation context.
    """

    def __init__(
        self,
        agent: Agent,
        child_ctx: AgentContext,
        *,
        sender: str,
        intent: MessageType,
        payload: Mapping[str, Any],
    ) -> None:
        self._agent = agent
        self._child_ctx = child_ctx
        self._sender = sender
        self._intent = intent
        self._payload = dict(payload)

    @property
    def adapter_kind(self) -> AdapterKind:
        """The kind this adapter executes — always INTERNAL."""
        return AdapterKind.INTERNAL

    @property
    def agent_name(self) -> str:
        """The wrapped agent's registered name — the message's recipient."""
        return self._agent.name

    async def invoke(self, ctx: InvocationContext) -> InvocationResult:
        """Run the wrapped child exactly as the orchestrator does today.

        The message is minted field for field from the child context (the
        same source ``mediate_delegation`` uses), the wall clock is
        observed here, and every terminal path returns a normalized
        :class:`InvocationResult` — nothing raises into the caller except
        the host-contract breaches checked before the child starts.
        """
        self._check_host_contract(ctx)
        message = self._mint_message(ctx)
        started = time.time()
        try:
            if ctx.timeout_s is not None:
                async with asyncio.timeout(ctx.timeout_s):
                    result = await self._agent.run(message, self._child_ctx)
            else:
                result = await self._agent.run(message, self._child_ctx)
        except TimeoutError:
            # A TimeoutError here is always the wall clock: Agent.run
            # converts the child's own exceptions into structured
            # failures, so nothing but asyncio.timeout's expiry can
            # surface this one. There is no usage to attest.
            return InvocationResult(
                outcome=InvocationOutcome.TIMEOUT,
                evidence_tier_achieved=_achieved_tier(ctx.manifest.evidence_tier),
                bypass_paths=frozenset(ctx.manifest.known_bypass_paths),
                exit_state="timeout",
                started_at=started,
                ended_at=time.time(),
                detail=(
                    f"the child exceeded the {ctx.timeout_s}s wall clock and "
                    "was cancelled at its await boundary; usage unknown"
                ),
            )
        except asyncio.CancelledError:
            # The cancellation is absorbed so the caller receives a
            # journalable CANCELLED result instead of an interrupted
            # await — the protocol's normalized-outcome rule. Partial
            # work is not attested, and usage is unknown, not invented.
            return InvocationResult(
                outcome=InvocationOutcome.CANCELLED,
                evidence_tier_achieved=_achieved_tier(ctx.manifest.evidence_tier),
                bypass_paths=frozenset(ctx.manifest.known_bypass_paths),
                exit_state="cancelled",
                started_at=started,
                ended_at=time.time(),
                detail=(
                    "the invocation was cancelled before completion; partial "
                    "work is not attested and usage is unknown"
                ),
            )
        except Exception as exc:
            # The run itself broke without producing a structured result.
            # The detail names the exception; no result artifact exists.
            return InvocationResult(
                outcome=InvocationOutcome.FAILED,
                evidence_tier_achieved=_achieved_tier(ctx.manifest.evidence_tier),
                bypass_paths=frozenset(ctx.manifest.known_bypass_paths),
                exit_state="error",
                started_at=started,
                ended_at=time.time(),
                detail=f"{type(exc).__name__}: {exc}",
            )
        return self._result_from(ctx, result, started)

    def _check_host_contract(self, ctx: InvocationContext) -> None:
        """The host-minted boundary, enforced before the child starts.

        A breach here is a host bug, not a child outcome — it raises
        instead of inventing an invocation result the journal would then
        have to believe.
        """
        if ctx.adapter_kind is not AdapterKind.INTERNAL:
            raise ValueError(
                "an internal adapter executes AdapterKind.INTERNAL only; "
                f"the context names {ctx.adapter_kind.value!r}"
            )
        if ctx.env_release:
            raise ValueError(
                "an internal invocation has no environment boundary to release "
                "through: the child shares the host process, so env_release must "
                "be empty — a non-empty release is a host contract breach"
            )
        if str(self._child_ctx.task_id) != ctx.child_task_id:
            raise ValueError(
                "the invocation context and the child context disagree about "
                f"the child task: {ctx.child_task_id!r} vs "
                f"{str(self._child_ctx.task_id)!r} — two identities for one "
                "child is a host bug"
            )
        if str(self._child_ctx.correlation_id) != ctx.correlation_id:
            raise ValueError(
                "the invocation context and the child context disagree about "
                f"the correlation: {ctx.correlation_id!r} vs "
                f"{str(self._child_ctx.correlation_id)!r}"
            )
        if (
            self._child_ctx.parent_task_id is not None
            and str(self._child_ctx.parent_task_id) != ctx.parent_task_id
        ):
            raise ValueError(
                "the invocation context and the child context disagree about "
                f"the parent task: {ctx.parent_task_id!r} vs "
                f"{str(self._child_ctx.parent_task_id)!r}"
            )

    def _mint_message(self, ctx: InvocationContext) -> AgentMessage:
        """The message, field for field as ``mediate_delegation`` mints it.

        The identity source is the child context — today's source, so the
        wrapped path is behavior-identical. A bare child context without a
        parent task takes the parent from the host-minted invocation
        context instead (never invented: the context is the host's own
        fact). ``session_id`` comes from the child context too; the
        mandate's ``session_id`` is the mandate's evidence identity, a
        different artifact the orchestrator journals separately.
        """
        parent_task_id = self._child_ctx.parent_task_id
        if parent_task_id is None and ctx.parent_task_id:
            parent_task_id = uuid.UUID(ctx.parent_task_id)
        return AgentMessage(
            task_id=self._child_ctx.task_id,
            parent_task_id=parent_task_id,
            correlation_id=self._child_ctx.correlation_id,
            session_id=self._child_ctx.session_id,
            sender=self._sender,
            recipient=self._agent.name,
            intent=self._intent,
            payload=dict(self._payload),
            recursion_depth=self._child_ctx.recursion_depth,
        )

    def _result_from(
        self, ctx: InvocationContext, result: AgentResult[Any], started: float
    ) -> InvocationResult:
        """The structured child result, normalized into the protocol's shape.

        The typed usage attestation (C4) rides both arms — ok and error
        alike: the settle consumes it without parsing the note, and the
        note stays the journal's byte-identical legacy rendering (the two
        read the same ``AgentResult`` count, so they cannot disagree).
        """
        if result.ok:
            result_text = "" if result.value is None else str(result.value)
            return InvocationResult(
                outcome=InvocationOutcome.COMPLETED,
                evidence_tier_achieved=_achieved_tier(ctx.manifest.evidence_tier),
                # The digest attests the result text the adapter carried,
                # whatever it contains — even the honest empty string.
                result_digest=_sha256_text(result_text),
                result_text=result_text,
                bypass_paths=frozenset(ctx.manifest.known_bypass_paths),
                exit_state="ok",
                usage=self._attested_usage(result),
                usage_note=self._usage_note(result),
                started_at=started,
                ended_at=time.time(),
            )
        error = result.error or {}
        message = str(error.get("message") or error) if error else ""
        return InvocationResult(
            outcome=InvocationOutcome.FAILED,
            evidence_tier_achieved=_achieved_tier(ctx.manifest.evidence_tier),
            bypass_paths=frozenset(ctx.manifest.known_bypass_paths),
            exit_state="error",
            usage=self._attested_usage(result),
            usage_note=self._usage_note(result),
            started_at=started,
            ended_at=time.time(),
            detail=(
                message
                if message
                else "the child reported failure without an error payload"
            ),
            # The child's own structured failure record rides verbatim
            # (§5.5's parent-visible error shape): a refusal raised deep in
            # a delegation chain keeps its identity — type, cycle, depth —
            # for the delegating caller, exactly as the direct
            # ``agent.run`` path this adapter mirrors delivered it.
            child_error=dict(error) if error else None,
        )

    @staticmethod
    def _attested_usage(result: AgentResult[Any]) -> InvocationUsage:
        """The child's token count as the typed attestation the settle reads.

        C4's honesty rule (INV-06 §(b)): ``AgentResult.tokens_consumed`` is
        an int that defaults to 0 — the legacy seam's documented
        under-count — so a positive count is a report the child actually
        made, while the 0 is indistinguishable from "never attested" at
        this seam. The typed fill attests exactly that: a positive count
        rides as ``total_tokens`` (provenance "reported"), and the legacy
        zero becomes the explicit ``unavailable`` claim — never a "0
        reported" fabrication, which the settle would read as a genuine
        zero and release the reservation for free (the worker cell's
        default, the most common internal child, would settle free and
        the grant would stop drawing down — R-W2-002).
        """
        if result.tokens_consumed == 0:
            return InvocationUsage(provenance="unavailable")
        return InvocationUsage(total_tokens=result.tokens_consumed)

    @staticmethod
    def _usage_note(result: AgentResult[Any]) -> str:
        """What the in-process child reported — visible here, unlike a vendor CLI."""
        return (
            f"tokens_consumed={result.tokens_consumed} "
            f"latency_ms={result.latency_ms:.3f} "
            f"model_used={result.model_used}"
        )
