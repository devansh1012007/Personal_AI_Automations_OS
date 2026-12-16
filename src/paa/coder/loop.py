"""The agentic tool-use loop — think → act → observe, under permissions & hooks.

Clean-room implementation of the core interactive-coding-agent capability: give
a model a set of tools and a goal, and let it call tools in a loop until it
produces a final answer — with every call gated by the permission policy, run
through the hook chain, and recorded in the session transcript.

The loop is model-agnostic. It talks to a narrow :class:`ToolCallingModel`
protocol (``propose(window, tools) -> ModelTurn``); a real provider adapter or a
scripted test double both satisfy it. That is what lets the whole loop —
including the permission and hook behaviour that carries the safety guarantees —
be tested deterministically without a model server.

Safety ordering per tool call, and why (step 2 is the N2.2 journal point):

1. **Hook PRE_TOOL_USE** — may modify args or block. Runs first so a hook can
   redact a secret out of the args *before* anything else sees them.
2. **Journal PROPOSED** — ledger-before-side-effect, attesting the post-hook
   (redacted) args + persisted intent; on a hook block, journal DENIED here.
3. **Permission check** — allow / deny / ask. The deny here is authoritative.
4. **Human prompt** (only on ASK) — via an injected async callback, so the
   loop has no opinion about the UI; a decline journals DENIED. **Execute.**
5. **Journal COMPLETED/FAILED**, then **Hook POST_TOOL_USE** — observe the result.

A denied or refused call feeds an explanatory tool-result back to the model
rather than aborting: the agent should learn it cannot do that and try another
way, exactly as a human collaborator would on being told "no".
"""

from __future__ import annotations

import asyncio
import enum
import hashlib
import json
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Protocol

import structlog

from paa.coder.hooks import HookContext, HookEvent, HookRegistry
from paa.coder.permissions import PermissionOutcome, ToolPermissionPolicy
from paa.coder.session import Session, Turn, TurnRole
from paa.coder.workspace import Workspace
from paa.core.errors import PaaError, SandboxError
from paa.effects.spec import (
    CompensationAction,
    CompensationSpec,
    EffectKind,
    EffectSpec,
    effect_id_for_tool_call,
)
from paa.sandbox.base import IsolationLevel

__all__ = [
    "AgentLoop",
    "CallOutcome",
    "LoopResult",
    "ModelTurn",
    "Tool",
    "ToolCall",
    "ToolCallingModel",
    "ToolCtx",
    "ToolJournal",
]

log = structlog.get_logger(__name__)


@dataclass(slots=True)
class ToolCall:
    """A tool invocation the model wants."""

    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    call_id: str = ""


@dataclass(slots=True)
class ModelTurn:
    """One model step: either final text, or tool calls to run (or both)."""

    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tokens: int = 0

    @property
    def is_final(self) -> bool:
        return not self.tool_calls


class ToolCallingModel(Protocol):
    """The narrow model surface the loop needs."""

    async def propose(
        self, window: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ModelTurn:
        """Given the conversation window and tool schemas, propose the next step."""
        ...


class CallOutcome(enum.Enum):
    """How one gated tool call ended — what ``AgentLoop._handle_call`` returns.

    ``EXECUTED``: the tool ran and its result was observed. ``DENIED``: the
    call never executed because a gate refused it — a hook block, a
    permission deny, an ASK decline — or because it named no known tool.
    ``FAILED``: the call was allowed but the tool itself raised.

    ``LoopResult.denied_calls`` deliberately keeps its aggregate meaning —
    every call that did not execute, ``DENIED`` or ``FAILED`` alike — because
    the pipeline facade computes the identical aggregate independently and
    existing consumers pin it; ``LoopResult.failed_calls`` splits the
    crash/refusal pair out so an operator reading the counters can tell a
    tool crash from a permission refusal.
    """

    EXECUTED = enum.auto()
    DENIED = enum.auto()
    FAILED = enum.auto()


class Tool(Protocol):
    """An executable tool. The USA skill registry adapts onto this."""

    name: str
    description: str

    def schema(self) -> dict[str, Any]:
        """JSON-schema describing the tool's arguments, for the model."""
        ...

    async def run(self, arguments: Mapping[str, Any]) -> str:
        """Execute and return a string result for the transcript."""
        ...


#: Called when a tool needs human confirmation. Returns True to allow.
ConfirmCallback = Callable[[str, dict[str, Any], str], Awaitable[bool]]


@dataclass(slots=True)
class LoopResult:
    """Outcome of running the loop to completion."""

    final_text: str
    steps: int
    tool_calls: int
    denied_calls: int
    stopped_reason: str
    tokens: int = 0
    #: Calls that were permitted but whose tool raised — the split the
    #: aggregate ``denied_calls`` (every call that did not execute) cannot
    #: show. An operator reading ``denied_calls=1`` after a crash should
    #: look here before diagnosing a permission refusal.
    failed_calls: int = 0


class AgentLoop:
    """Runs the think→act→observe cycle for one user request."""

    def __init__(
        self,
        model: ToolCallingModel,
        tools: dict[str, Tool],
        *,
        session: Session,
        permissions: ToolPermissionPolicy | None = None,
        hooks: HookRegistry | None = None,
        confirm: ConfirmCallback | None = None,
        max_steps: int = 25,
        max_tokens: int | None = None,
        journal: ToolJournal | None = None,
        workspace: Workspace | None = None,
    ) -> None:
        self._model = model
        self._tools = tools
        self._session = session
        self._perms = permissions or ToolPermissionPolicy()
        self._hooks = hooks or HookRegistry()
        # Default confirm callback denies — a loop with no UI must not silently
        # auto-approve an ASK. An interactive caller injects a real prompt.
        self._confirm = confirm or _deny_confirm
        self._max_steps = max_steps
        self._max_tokens = max_tokens
        # The ledger journal (N2.2): None means journalling is off, which is
        # the loop's pre-N2.2 behaviour and what every test that builds a
        # loop without one still gets. A non-None journal is consulted at
        # the step-2 point of _handle_call, always after the PRE hook.
        self._journal = journal
        # The jailed tree file intent is hashed from. None means the session
        # has no workspace, so every call's persisted intent is (None,)*3.
        self._workspace = workspace
        # Display-only seq for the producer's effect owners (the journal's
        # per-lineage call counter stand-in): ordering never relies on it
        # (the registry sorts by state_version), it only renders in
        # ``{lineage}/call:{seq}``.
        self._journalled_seq = 0

    async def run(self, user_message: str) -> LoopResult:
        """Drive the loop for one user turn."""
        self._session.user(user_message)
        # USER_PROMPT_SUBMIT is an enforcement point, not an observer: a
        # hook that returns block=True must keep the prompt from reaching
        # the model (a discarded result would fail the turn open), and
        # injected context is surfaced into the window as a SYSTEM turn.
        prompt_result = await self._hooks.fire(
            HookContext(
                event=HookEvent.USER_PROMPT_SUBMIT,
                session_id=self._session.session_id,
                prompt=user_message,
            )
        )
        if prompt_result.injected_context:
            self._session.append(
                Turn(
                    TurnRole.SYSTEM,
                    prompt_result.injected_context,
                    metadata={"injected_by": "user_prompt_submit_hook"},
                )
            )
        if prompt_result.block:
            reason = prompt_result.reason or "blocked by hook"
            refusal = f"prompt blocked by hook: {reason}"
            self._session.append(
                Turn(
                    TurnRole.SYSTEM,
                    refusal,
                    metadata={"prompt_blocked_by_hook": True},
                )
            )
            return LoopResult(
                final_text=refusal,
                steps=0,
                tool_calls=0,
                denied_calls=0,
                stopped_reason="prompt_blocked_by_hook",
                tokens=self._session.total_tokens(),
            )

        tool_schemas = [
            {"name": t.name, "description": t.description, "input_schema": t.schema()}
            for t in self._tools.values()
        ]
        tool_calls = denied = failed = 0

        for step in range(self._max_steps):
            turn = await self._model.propose(self._to_window(), tool_schemas)

            if turn.text:
                self._session.assistant(turn.text, tokens=turn.tokens)

            if turn.is_final:
                return LoopResult(
                    final_text=turn.text,
                    steps=step + 1,
                    tool_calls=tool_calls,
                    denied_calls=denied,
                    failed_calls=failed,
                    stopped_reason="model_finished",
                    tokens=self._session.total_tokens(),
                )

            for call in turn.tool_calls:
                tool_calls += 1
                outcome = await self._handle_call(call)
                # ``denied`` keeps its aggregate meaning — every call that
                # did not execute, whether refused or crashed — exactly as
                # before; ``failed`` splits the crash arm out of it.
                if outcome is not CallOutcome.EXECUTED:
                    denied += 1
                if outcome is CallOutcome.FAILED:
                    failed += 1

            if self._max_tokens and self._session.total_tokens() >= self._max_tokens:
                return LoopResult(
                    final_text=turn.text,
                    steps=step + 1,
                    tool_calls=tool_calls,
                    denied_calls=denied,
                    failed_calls=failed,
                    stopped_reason="token_budget_exhausted",
                    tokens=self._session.total_tokens(),
                )

        return LoopResult(
            final_text="",
            steps=self._max_steps,
            tool_calls=tool_calls,
            denied_calls=denied,
            failed_calls=failed,
            stopped_reason="max_steps_reached",
            tokens=self._session.total_tokens(),
        )

    async def _handle_call(self, call: ToolCall) -> CallOutcome:
        """Run one tool call through the full gate; report its :class:`CallOutcome`."""
        tool = self._tools.get(call.name)
        if tool is None:
            # No hook ever sees an unknown tool, so the raw args carry no
            # redaction risk the hook chain was there to scrub; the turn
            # pair is recorded exactly as before the record moved below.
            self._session.tool_call(call.name, call.arguments)
            self._session.tool_result(call.name, f"error: no such tool '{call.name}'")
            # An unknown tool is a refusal, not a crash: it counts in the
            # aggregate ``denied_calls`` (it did not execute) but not in
            # ``failed_calls``.
            return CallOutcome.DENIED

        # 1. PRE hook — may modify args or block.
        ctx = HookContext(
            event=HookEvent.PRE_TOOL_USE,
            session_id=self._session.session_id,
            tool_name=call.name,
            arguments=dict(call.arguments),
            mutable_arguments=dict(call.arguments),
        )
        hook_result = await self._hooks.fire(ctx)
        arguments = ctx.mutable_arguments

        # The transcript records the call only now, with the post-hook args:
        # the PRE hook runs first precisely so a hook can redact a secret
        # out of the args *before* anything else sees them, and the session
        # turn is persisted to the append-only transcript immediately and
        # replayed into the model window on every later step — recording
        # the raw args would write the secret to disk forever and re-send
        # it to the model each step. The ledger attests these same post-hook
        # args (``args_sha256``), so recovery matching joins the ledger row
        # to the transcript on the args the tool actually executed with.
        self._session.tool_call(call.name, arguments)
        journal_ctx: ToolCtx | None = None
        if self._journal is not None:
            # The journal context is built from the post-hook args in
            # every case below — including a block — so a DENIED row
            # attests the same redacted call the permission check saw.
            journal_ctx = self._build_journal_ctx(tool, call, arguments)
        if hook_result.block:
            if self._journal is not None and journal_ctx is not None:
                await self._journal.denied(
                    journal_ctx, hook_result.reason or "blocked by hook"
                )
            self._session.tool_result(call.name, f"blocked by hook: {hook_result.reason}")
            return CallOutcome.DENIED

        # 2. Producer capture (T-101): capture the state the call is about
        #    to overwrite — the file tools' prior bytes/mode, or the shell's
        #    pre-call manifest — BEFORE the PROPOSED row is written, so the
        #    effect is durable before permission, ASK and execution
        #    (ledger-before-side-effect by construction). A capture failure
        #    is a refusal, not a proceed: DENIED alone (the hook-block
        #    discipline — no PROPOSED row exists yet), disk untouched.
        #    T-103: for the shell, the capture seam also mints the
        #    workspace_drift *candidate* (its pre-call compensation data is
        #    exactly what the capture produced) — durable on PROPOSED for the
        #    crash windows; the post-call settle (step 7) confirms it on drift
        #    or clears it, so a no-drift outcome row mints nothing.
        capture_refusal: str | None = None
        if self._journal is not None and journal_ctx is not None:
            journal_ctx, capture_refusal = self._capture_for_journal(
                tool, arguments, journal_ctx
            )
            if capture_refusal is not None:
                await self._journal.denied(journal_ctx, capture_refusal)
                # R-W2-002: a capture that failed mid-write can leave a
                # partial mirror on disk; nothing will ever reference it
                # (the DENIED row carries no effect), so it is collected
                # here rather than leaked.
                self._prune_call_mirror(tool, journal_ctx)
                self._session.tool_result(call.name, capture_refusal)
                return CallOutcome.DENIED

        # 3. Journal PROPOSED (post-hook args + persisted intent + effect),
        #    before any permission decision or execution. If the journal
        #    refuses the call's ids it raises and the tool does not execute
        #    — there is no execute-without-a-row outcome.
        if self._journal is not None and journal_ctx is not None:
            await self._journal.before(journal_ctx)

        # 4. Permission check. Steps 4-7 sit inside one CancelledError arm:
        #    a cancel anywhere after PROPOSED exists must close the call as
        #    FAILED before propagating, or the recovery sweep later records
        #    the outcome-less PROPOSED as a crash ("interrupted") rather than
        #    the operator's cancel. The FAILED row is the frozen-vocabulary
        #    cancel record — ADR-0046 names no cancel event type, and the
        #    FAILED discriminator distinctness is what excludes this call
        #    from the sweep's interrupted set. Step 7 — the COMPLETED write —
        #    is inside the arm for the same reason: a cancel torn mid-write
        #    would otherwise leave the PROPOSED row outcome-less after all.
        try:
            decision = self._perms.evaluate(call.name, arguments)
            if decision.outcome is PermissionOutcome.DENY:
                if self._journal is not None and journal_ctx is not None:
                    await self._journal.denied(
                        journal_ctx, decision.reason or "permission denied"
                    )
                    # R-W2-002: the mirror was minted before this decision
                    # (capture precedes permission), and a DENIED row carries
                    # no effect — the mirror is unreferenced from this moment.
                    self._prune_call_mirror(tool, journal_ctx)
                self._session.tool_result(call.name, f"permission denied: {decision.reason}")
                return CallOutcome.DENIED

            # 5. Human prompt on ASK.
            if decision.outcome is PermissionOutcome.ASK:
                approved = await self._confirm(call.name, arguments, decision.reason)
                if not approved:
                    if self._journal is not None and journal_ctx is not None:
                        await self._journal.denied(journal_ctx, "declined by user")
                        # Same R-W2-002 prune as the deny: a declined call
                        # never executes, so its mirror is unreferenced.
                        self._prune_call_mirror(tool, journal_ctx)
                    self._session.tool_result(call.name, "declined by user")
                    return CallOutcome.DENIED

            # 6. Execute.
            try:
                result = await tool.run(arguments)
            except Exception as exc:
                if self._journal is not None and journal_ctx is not None:
                    await self._journal.after(journal_ctx, False, None)
                self._session.tool_result(call.name, f"error: {exc}")
                # A permitted call whose tool raised is a failure, not a
                # refusal: it counts in the aggregate ``denied_calls`` (it
                # did not execute) and in ``failed_calls``.
                return CallOutcome.FAILED

            # 7. Drift settle (T-103), then journal COMPLETED. The settle
            #    re-hashes the workspace once the tool has returned and, before
            #    the outcome row lands, confirms the drift candidate on drift
            #    or clears it (a read-only call's outcome row mints nothing).
            #    Inside the arm (see step 4): a cancel torn mid-write must fall
            #    into the shielded FAILED close below instead of leaving the
            #    PROPOSED row outcome-less.
            if self._journal is not None and journal_ctx is not None:
                journal_ctx = self._settle_workspace_drift(tool, journal_ctx)
                await self._journal.after(
                    journal_ctx,
                    True,
                    hashlib.sha256(result.encode("utf-8")).hexdigest(),
                )
        except asyncio.CancelledError:
            # The journal write is shielded: the task is already unwinding,
            # and a second cancel (a second Ctrl-C) mid-write must not drop
            # the FAILED row and leave the PROPOSED outcome-less again.
            # The CancelledError is then re-raised — swallowing it would
            # report a cancelled run as a completed one to the caller.
            if self._journal is not None and journal_ctx is not None:
                await asyncio.shield(self._journal.after(journal_ctx, False, None))
            self._session.tool_result(call.name, "cancelled by user")
            raise

        self._session.tool_result(call.name, result)

        # 7. POST hook — observe. The one await that stays outside the
        #    CancelledError arm: by this point the COMPLETED row has already
        #    landed, so the call can never be left outcome-less here.
        await self._hooks.fire(
            HookContext(
                event=HookEvent.POST_TOOL_USE,
                session_id=self._session.session_id,
                tool_name=call.name,
                arguments=arguments,
                result=result,
            )
        )
        return CallOutcome.EXECUTED

    def _build_journal_ctx(
        self, tool: Tool, call: ToolCall, arguments: Mapping[str, Any]
    ) -> ToolCtx:
        """Build the frozen journal context for one call, post-hook.

        The args hash and preview are computed from ``arguments`` as the
        PRE hook left them, so the ledger attests the redacted call, and
        the persisted intent is hashed from the actual jailed files by
        the journal module (the loop stays tool-agnostic). An empty
        legacy ``call_id`` is minted fresh here — an empty id would
        collapse every journalled call in the session to one
        discriminator, so the journal could never be handed "".
        """
        # Local import: journal.py imports ToolCtx from this module, so a
        # module-scope import here would be a cycle (class-A proof in
        # the import-conventions lock is about RelationalBackend; this
        # one is the same shape one level down).
        from paa.coder.journal import (
            args_preview_redacted,
            args_sha256_of,
            compute_persisted_intent,
        )

        pre_sha, post_sha, patch_sha = compute_persisted_intent(
            self._workspace, call.name, arguments
        )
        return ToolCtx(
            session_id=self._session.session_id,
            call_id=call.call_id or uuid.uuid4().hex,
            tool=call.name,
            args_sha256=args_sha256_of(arguments),
            args_preview_redacted=args_preview_redacted(call.name, arguments),
            isolation_level=self._isolation_for(tool),
            pre_sha256=pre_sha,
            post_sha256=post_sha,
            patch_sha256=patch_sha,
        )

    def _capture_for_journal(
        self, tool: Tool, arguments: Mapping[str, Any], journal_ctx: ToolCtx
    ) -> tuple[ToolCtx, str | None]:
        """The producer seam (T-101): capture, then return the ctx to journal.

        Runs strictly between the PRE hook and ``journal.before`` — the
        ordering that makes ``PROPOSED(effect)`` durable before the
        mutation by construction (build spec §1.5 Option B). Returns the
        frozen ``ToolCtx`` carrying the effect / pre-manifest pair (a new
        value via ``dataclasses.replace`` — never an in-place edit) and a
        refusal reason when the capture failed; the caller denies the call
        rather than executing an un-capturable mutation.

        The blob store and lineage are read duck-typed off the journal the
        loop already holds (the journal exposes them as properties; a
        custom journal without them simply produces no effects — the
        pre-bump behavior), so the ``ToolJournal`` protocol is unchanged.
        """
        blob_store = getattr(self._journal, "blob_store", None)
        lineage = getattr(self._journal, "correlation_id", None)
        if blob_store is None or lineage is None or self._workspace is None:
            # A custom journal without the properties, or a loop without a
            # workspace (nothing capturable), produces no effects — the
            # pre-bump behavior, duck-typed by construction.
            return journal_ctx, None
        self._journalled_seq += 1
        effect: EffectSpec | None = None
        manifest_ref: str | None = None
        manifest_hash: str | None = None
        try:
            # P-103 pre-capture + T-103 candidate, via the tool's own optional
            # capability (the duck-typed pattern isolation_level_of
            # established): the pre-call manifest is mirrored, stored, and
            # referenced, and the workspace_drift *candidate* is minted here —
            # BEFORE the PROPOSED row — because the sweep's window-2 carry
            # reads exactly that row's effect field: a kill between the shell
            # mutation and the COMPLETED write must leave the effect durable
            # for the sweep to carry (fail-first (e) of T-103). The candidate
            # is never compensable from PROPOSED (the registry reads
            # COMPLETED/FAILED rows only); the post-call settle (step 7)
            # confirms it on drift or clears it, so a no-drift call's outcome
            # row mints nothing.
            pre_manifest = getattr(tool, "capture_pre_manifest", None)
            if callable(pre_manifest):
                # The candidate's id is derivable pre-call: it is a pure
                # function of the call's identity, so the capture can write
                # the snapshot backup tree at the deterministic per-effect
                # location before the shell runs.
                effect_id = effect_id_for_tool_call(
                    str(lineage), journal_ctx.session_id, journal_ctx.call_id
                )
                manifest_ref, manifest_hash = pre_manifest(
                    blob_store, effect_id=effect_id
                )
                effect = EffectSpec.for_tool_call(
                    str(lineage),
                    self._journalled_seq,
                    EffectKind.WORKSPACE_DRIFT,
                    CompensationSpec(
                        action=CompensationAction.RESTORE_SNAPSHOT,
                        manifest_ref=manifest_ref,
                        manifest_hash=manifest_hash,
                    ),
                    session_id=journal_ctx.session_id,
                    call_id=journal_ctx.call_id,
                )
            else:
                # P-101: the file tools' prior capture. A target whose state no
                # effect can capture honestly (a directory, an unreadable
                # prior) raises — the refusal below keeps the disk untouched.
                # (Exclusive by capability: a tool advertising the shell
                # capability is drift-instrumented — shell calls carry exactly
                # the one effect field, never both vocabularies.)
                from paa.coder.fs_write_tools import plan_file_effect

                effect = plan_file_effect(
                    self._workspace,
                    tool.name,
                    arguments,
                    blob_store,
                    lineage=str(lineage),
                    session_id=journal_ctx.session_id,
                    call_id=journal_ctx.call_id,
                    seq=self._journalled_seq,
                )
        except (SandboxError, OSError, ValueError) as exc:
            # A blob store that fails, a prior that cannot be read, a
            # target that cannot be captured: refuse the call with a
            # bounded reason. The exception text can carry a path — the
            # DENIED reason is bounded by the journal, and a refusal
            # reason naming a path is the tool-refusal norm already.
            reason = f"capture_failed: {exc}"
            log.warning(
                "coder.effect_capture_refused",
                tool=tool.name,
                reason=reason[:300],
            )
            return journal_ctx, reason
        ctx = replace(
            journal_ctx,
            effect=effect,
            workspace_manifest_ref=manifest_ref,
            workspace_manifest_hash=manifest_hash,
        )
        if effect is not None:
            log.debug(
                "coder.effect_captured",
                tool=tool.name,
                kind=effect.kind.value,
            )
        return ctx, None

    def _prune_call_mirror(self, tool: Tool, journal_ctx: ToolCtx) -> None:
        """Remove this call's drift mirror when nothing references it (R-W2-002).

        The prune the loop performs at the two provably-unneeded points:
        the DENIED close (a denied row carries no effect, so its mirror is
        unreferenced the moment the denial lands) and the settle-clear (a
        no-drift call's candidate is cleared, so no row will ever point
        at it). FAILED-carried and COMPLETED-carried candidates keep their
        mirrors — they are the restore's material. The id is re-derived
        from the call's identity (the same derivation the capture used),
        so a partial mirror left by a failed capture is collected too.

        Cleanup discipline: missing-dir tolerant and never raises — a GC
        failure must not fail the call it cleans up after; a mirror that
        survives a failed prune lingers until the retention policy
        (R-W2-002's DO-LATER) decides otherwise.
        """
        if not callable(getattr(tool, "capture_pre_manifest", None)):
            return
        blob_store = getattr(self._journal, "blob_store", None)
        lineage = getattr(self._journal, "correlation_id", None)
        if blob_store is None or lineage is None or self._workspace is None:
            return
        try:
            from paa.config import get_settings

            home = get_settings().home
        except Exception:  # cleanup must never fail the call it follows
            log.debug("coder.bash.mirror_prune_settings_failed", tool=tool.name)
            return
        from paa.effects.files import prune_workspace_backup

        effect_id = effect_id_for_tool_call(
            str(lineage), journal_ctx.session_id, journal_ctx.call_id
        )
        prune_workspace_backup(home, effect_id)

    def _settle_workspace_drift(self, tool: Tool, journal_ctx: ToolCtx) -> ToolCtx:
        """The T-103 drift settle: confirm or clear the PROPOSED-time candidate.

        Runs after the tool returned and before the outcome row is written —
        the post-call half of D1 option A (build spec §3.5). Only a ctx that
        carries the shell's pre-call manifest pair can settle; everything else
        passes through unchanged.

        The decision is content, not syntax: a post-call capture through the
        tool's symmetric ``capture_post_manifest`` capability, compared by
        manifest hash. Equal → the candidate is cleared via ``dataclasses.replace``
        (a read-only call's outcome rows mint nothing — the brief's "read-only
        shells mint nothing", honored on every compensable surface). Different →
        the candidate is confirmed: it already carries exactly the drift effect's
        shape (owner = this call, ``RESTORE_SNAPSHOT`` referencing the pre-call
        manifest pair, ``path=None``), so it rides the COMPLETED row as-is.

        Failure policy — refuse-don't-guess, never the reverse: a post-capture
        that raises (the only thing ``WorkspaceSnapshot.capture`` raises is a
        vanished root; unreadable files are skipped-and-surfaced) or a tool
        that somehow advertises the pre-capability without the post one leaves
        the mutation state unverified, and an unverified state never reads as
        verified-clean — the candidate stays, with a warning. The same policy
        governs the raise/cancel arms in ``_handle_call`` (no post-capture is
        attempted there): the candidate rides FAILED, and the compensation is
        idempotent-in-outcome if the world turns out to be already-prior.

        Drift-detection boundary, disclosed (R-W2-003): "the workspace" here
        is the manifest's *included* universe — the manifest-excluded paths
        (:data:`paa.validation.workspace.DEFAULT_EXCLUDES`: ``.git``,
        ``__pycache__``, ``.venv``, caches, …) never enter the hash, so a
        shell mutating only there settles as no-drift (the mutation stands,
        no effect mints, the log's ``no_drift`` is about the hashed universe
        only), and a mode-only change (chmod) is invisible too — the
        manifest digests content, not modes. An operator reading the settle
        log should weigh it against that named boundary.
        """
        pre_ref = journal_ctx.workspace_manifest_ref
        pre_hash = journal_ctx.workspace_manifest_hash
        if pre_ref is None or pre_hash is None:
            # Not drift-instrumented: file tools and capability-less tools
            # carry no manifest pair, so there is no candidate to settle.
            return journal_ctx
        post_capture = getattr(tool, "capture_post_manifest", None)
        if not callable(post_capture):
            log.warning(
                "coder.drift_settle_unavailable",
                tool=tool.name,
                detail="pre-manifest captured but no post-capture capability",
            )
            return journal_ctx
        try:
            post = post_capture()
        except (SandboxError, OSError, ValueError) as exc:
            log.warning(
                "coder.bash.post_manifest_failed",
                tool=tool.name,
                reason=str(exc)[:300],
            )
            return journal_ctx
        if post.manifest_hash == pre_hash:
            log.debug(
                "coder.bash.no_drift",
                tool=tool.name,
                manifest_hash=pre_hash[:12],
            )
            # R-W2-002: the candidate is cleared, so its mirror is
            # unreferenced from this moment — a read-only shell call must
            # not leave a full workspace copy on disk.
            self._prune_call_mirror(tool, journal_ctx)
            return replace(journal_ctx, effect=None)
        detail = self._drift_detail(pre_ref, post.entries)
        log.info(
            "coder.bash.drift",
            tool=tool.name,
            pre_manifest_hash=pre_hash[:12],
            post_manifest_hash=post.manifest_hash[:12],
            post_files=len(post.entries),
            added=detail["added"] if detail is not None else None,
            removed=detail["removed"] if detail is not None else None,
            modified=detail["modified"] if detail is not None else None,
        )
        return journal_ctx

    def _drift_detail(
        self, pre_ref: str, post_entries: Mapping[str, str]
    ) -> dict[str, int] | None:
        """The pre/post added/removed/modified counts for the drift log.

        A drift-only blob get (the report's settle seam): the pre-call
        manifest blob the candidate's compensation references is fetched
        only once drift was already detected on the manifest hashes, and
        diffed against the post-capture's entries so the drift log says
        what actually moved — added, removed, modified counts over the
        entry keys, the same material :meth:`WorkspaceSnapshot.diff`
        computes for the recovery engine. Any failure — a missing blob,
        unreadable JSON, a malformed document — is logged and returns
        ``None``: the drift decision is already made on the hashes, and a
        detail failure never changes it (the log degrades, the row does
        not).
        """
        blob_store = getattr(self._journal, "blob_store", None)
        if blob_store is None:
            return None
        try:
            raw = blob_store.get(pre_ref)
            document = json.loads(raw.decode("utf-8"))
            entries = document["entries"]
            if not isinstance(entries, dict):
                return None
        except (PaaError, OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("coder.bash.drift_detail_failed", reason=str(exc)[:300])
            return None
        pre_keys = set(entries)
        post_keys = set(post_entries)
        return {
            "added": len(post_keys - pre_keys),
            "removed": len(pre_keys - post_keys),
            "modified": sum(
                1 for key in pre_keys & post_keys if entries[key] != post_entries[key]
            ),
        }

    @staticmethod
    def _isolation_for(tool: Tool) -> IsolationLevel:
        """Delegate to :func:`isolation_level_of` (shared with the pipeline facade)."""
        return isolation_level_of(tool)

    def _to_window(self) -> list[dict[str, Any]]:
        """Render the session window into the model's message shape."""
        window = []
        for turn in self._session.window():
            if turn.role is TurnRole.TOOL_CALL:
                window.append(
                    {"role": "tool_call", "name": turn.tool_name, "arguments": turn.tool_arguments}
                )
            elif turn.role is TurnRole.TOOL_RESULT:
                window.append(
                    {"role": "tool_result", "name": turn.tool_name, "content": turn.content}
                )
            else:
                window.append({"role": turn.role.value, "content": turn.content})
        return window


async def _deny_confirm(tool: str, arguments: dict[str, Any], reason: str) -> bool:
    log.warning("agent_loop.ask_auto_denied", tool=tool, reason="no confirm callback provided")
    return False


def isolation_level_of(tool: Tool) -> IsolationLevel:
    """The containment a tool's execution actually runs under.

    Read-only and in-process tools run under ``NONE``. A tool that
    executes elsewhere declares it — either as an ``isolation_level``
    attribute holding an :class:`IsolationLevel`, or through a
    no-argument ``preflight()`` returning a mapping with an
    ``"isolation_level"`` member name (the shell tool's shape). The
    ledger must attest the actual level, never a guess, so a tool that
    declares neither is ``NONE`` only because it never leaves the
    process — anything that does leave must use one of the two declared
    shapes. Shared by :class:`AgentLoop` and the pipeline facade
    (coder/pipeline.py) so the two paths can never attest differently.
    """
    level = getattr(tool, "isolation_level", None)
    if isinstance(level, IsolationLevel):
        return level
    preflight = getattr(tool, "preflight", None)
    if callable(preflight):
        info = preflight()
        if isinstance(info, Mapping):
            name = info.get("isolation_level")
            if isinstance(name, str) and name in IsolationLevel.__members__:
                return IsolationLevel[name]
    return IsolationLevel.NONE


# ---------------------------------------------------------------------------
# ToolJournal protocol (N2.1 frozen; implemented by N2.2)
#
# The journal is the ledger-before-side-effect record of every tool call.
# N2.1 freezes this protocol — it does not implement it. The implementation
# lives in coder/journal.py (LedgerToolJournal, N2.2), which translates
# these three calls into the eight ADR-0046 coder/mandate events:
#
#     before(ctx)        -> TOOL_CALL_PROPOSED  (step 1 of the protocol)
#     denied(ctx, reason)-> TOOL_CALL_DENIED    (permission / ASK refusal)
#     after(ctx, ok, sha)-> TOOL_CALL_COMPLETED | TOOL_CALL_FAILED
#
# The ordering contract mirrors _handle_call's safety ordering: `before`
# is called after the PRE hook (so args_sha256 and args_preview_redacted
# attest the post-hook, redacted args, never the pre-hook originals) and
# before any permission decision or execution; `after` is called after
# the tool has run (or failed), with `result_sha` the SHA-256 of the
# tool's result — None when the tool raised, so a FAILED event never
# attests a partial result hash.
#
# Session start/end and mandate grant/refusal are not journal calls: they
# are emitted by the composition root that builds the agent and the policy
# that refuses a task, and are not shaped per tool call (see ADR-0046).
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ToolCtx:
    """The per-call context a ToolJournal records.

    Frozen: the journal handed a ToolCtx must not mutate it — the same
    value must describe the call at PROPOSED time and at outcome time, so
    any redaction or correction is a new value the caller constructs, not
    an in-place edit after the fact.

    Field contracts (ADR-0046):

    * ``session_id`` — the coder Session id; together with ``call_id`` it
      is the idempotency discriminator (`session:call_id:kind`).
    * ``call_id`` — the model's stable id for this invocation; an empty
      string is the loop's legacy "no id" and is allowed here only so a
      hybrid caller can still journal, but the journal MUST NOT dedupe on
      an empty call_id (a real call_id is required before execution).
    * ``tool`` — the tool name as dispatched (`ToolCall.name`).
    * ``args_sha256`` — SHA-256 of the canonical JSON of the post-hook
      arguments (what the journal attests, always post-redaction).
    * ``args_preview_redacted`` — a human-readable preview of the args
      (secret-shaped values already masked); kept short so the ledger
      stays readable. Never contains a raw secret (N2.5 canary test).
    * ``isolation_level`` — the containment the execution *actually* ran
      under (sandbox IsolationLevel actual, never requested); NONE for
      read-only tools that never leave the process.
    * ``pre_sha256`` — persisted intent: hash of the target file's bytes
      before the call, when the call touches a file; None otherwise.
    * ``post_sha256`` — persisted intent: hash of the target file's bytes
      after the call as computed *before* execution (the intended result),
      when the call is a file edit; None otherwise. Recovery (N2.3)
      compares the live file against pre/post to classify applied /
      not_applied / unknown.
    * ``patch_sha256`` — persisted intent: the patch digest
      (`compute_patch_sha256`) for an apply_patch edit; None otherwise.
    * ``effect`` — (v2 producer) the EffectSpec captured BEFORE the
      mutation by the loop's producer seam (prior bytes / mode / the
      pre-call manifest reference, already in the blob store); None for
      calls that touch nothing capturable. The journal serialises it
      onto PROPOSED and copies it onto COMPLETED/FAILED; DENIED never
      carries one (a denied call never executed).
    * ``workspace_manifest_ref`` / ``workspace_manifest_hash`` — (v2, P-103 +
      T-103) the pre-call workspace manifest blob the shell's capability
      captured and its hash, durable in PROPOSED before the shell runs —
      together with the ``workspace_drift`` *candidate* effect minted at
      capture time (T-103 D1-A: candidate-at-capture, settle-at-outcome).
      PROPOSED is the crash-window record — the sweep's window-2 carry reads
      exactly its ``effect`` field — and the candidate is never compensable
      from PROPOSED (the registry reads COMPLETED/FAILED rows only). The
      post-call settle confirms the candidate onto COMPLETED on drift or
      clears it (``dataclasses.replace(..., effect=None)``), so a read-only
      call's outcome rows mint nothing; on the raise/cancel arms the
      unverified candidate rides FAILED (refuse-don't-guess). The manifest
      fields themselves are never repeated on outcome rows: the drift
      effect's compensation carries the pair.
    """

    session_id: str
    call_id: str
    tool: str
    args_sha256: str
    args_preview_redacted: str
    isolation_level: IsolationLevel
    pre_sha256: str | None = None
    post_sha256: str | None = None
    patch_sha256: str | None = None
    effect: EffectSpec | None = None
    workspace_manifest_ref: str | None = None
    workspace_manifest_hash: str | None = None


class ToolJournal(Protocol):
    """Ledger-before-side-effect journal for tool calls (N2.1 freeze).

    Implementations are async because the journal performs ledger I/O;
    the loop's `_handle_call` awaits each hook. An implementation that
    needs to signal "do not execute" raises, it does not return a flag —
    there is no third outcome between PROPOSED and DENIED.
    """

    async def before(self, ctx: ToolCtx) -> None:
        """Record the PROPOSED event. Called once per call, before execution."""
        ...

    async def denied(self, ctx: ToolCtx, reason: str) -> None:
        """Record the DENIED event. Never executes the tool."""
        ...

    async def after(self, ctx: ToolCtx, ok: bool, result_sha: str | None) -> None:
        """Record COMPLETED (ok=True) or FAILED (ok=False)."""
        ...


# ``IsolationLevel`` is imported at runtime now (N2.2, W2-REV-01 MINOR-1):
# the loop resolves it — ``ToolCtx`` construction and the isinstance in
# ``_isolation_for`` — so a TYPE_CHECKING-only binding left the annotation
# unresolvable by ``get_type_hints`` (a frozen protocol whose annotation
# cannot be read at runtime is the wrong thing to freeze). Importing
# ``paa.coder.loop`` already loads ``paa.sandbox.base`` through
# ``paa.coder.__init__``, so the runtime import costs its importers
# nothing they did not already pay.
