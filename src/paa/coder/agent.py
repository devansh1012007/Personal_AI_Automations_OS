"""The composition root for the coder agent — the piece that was never wired.

Every other module in :mod:`paa.coder` is a capability in isolation: the loop
does not know what a tool is, the tools do not know what a model is, and neither
knows what a :class:`~paa.runtime.Runtime` is. That separation is what makes
them testable, and it is also why nothing runs. This module is the seam — one
place that builds a real runtime, hands the runtime's own ledger to the tools,
wraps the configured model router in a :class:`~paa.coder.loop.ToolCallingModel`,
and drops the result into an :class:`~paa.coder.loop.AgentLoop`.

It is deliberately thin. The interesting decisions — what a model may call, and
whether that is allowed — are not made here. They stay in the permission policy
and the router, so that swapping the model, adding a tool, or tightening the
mode changes configuration rather than this file.

**The escalation router is not bypassed.** The agent is built from
:class:`~paa.runtime.Runtime`, which constructs its router through
:func:`paa.models.get_model_router` with the ledger attached, so every model
call in the loop passes the same escalation policy as a planner call and writes
a ``MODEL_ESCALATED`` event when reasoning leaves the machine. An agent that
reached around the router for its own inference would be the one component in the
runtime whose egress is unlogged, which is exactly the property the ledger exists
to deny.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import structlog

from paa.coder.fs_read_tools import build_fs_read_tools
from paa.coder.fs_write_tools import build_fs_write_tools
from paa.coder.git_tools import build_git_tools
from paa.coder.hooks import HookRegistry
from paa.coder.journal import LedgerToolJournal
from paa.coder.loop import AgentLoop, LoopResult, ToolJournal
from paa.coder.model_adapter import RouterToolCallingModel
from paa.coder.permissions import DEFAULT_MUTATING_TOOLS, PermissionMode, ToolPermissionPolicy
from paa.coder.runtime_tools import READ_ONLY_TOOLS, build_runtime_tools
from paa.coder.session import Session, TurnRole
from paa.coder.shell_tools import build_shell_tools
from paa.coder.workspace import Workspace, WorkspaceViolation, assert_inside_workspace
from paa.core.errors import PaaError
from paa.core.types import ComplexityModality, new_correlation_id
from paa.ledger.recovery import InterruptedCall, InterruptionState, classify_interrupted

if TYPE_CHECKING:
    from collections.abc import Sequence

    from paa.coder.hooks import Hook, HookEvent
    from paa.coder.loop import ConfirmCallback
    from paa.config import Settings
    from paa.core.types import CorrelationId
    from paa.runtime import Runtime

__all__ = [
    "MUTATING_RUNTIME_TOOLS",
    "CoderAgent",
    "TranscriptDir",
    "build_work_tools",
]

log = structlog.get_logger(__name__)

TranscriptDir = str | Path

#: The runtime tools that change state. ``submit_task`` writes a lineage,
#: ``run_task`` executes work, and ``remember_fact`` files an assertion as
#: a ``cold_lake_signals`` row (the same front door every other channel
#: uses; the creator then materialises the facts from that row — see
#: :mod:`paa.coder.runtime_tools`) — but none of those names matches the
#: conventional filesystem/shell globs
#: in :data:`~paa.coder.permissions.DEFAULT_MUTATING_TOOLS`, so without this
#: the plan-mode guarantee would silently exempt exactly the tools that matter
#: most. ``--mode plan`` has to mean *this* runtime does not change, not just
#: *this runtime's files* do not change. A new mutating tool that escapes this
#: tuple becomes plan-mode-exempt by accident; add it here.
MUTATING_RUNTIME_TOOLS: tuple[str, ...] = ("submit_task", "run_task", "remember_fact")


@dataclass
class CoderAgent:
    """A runtime plus the tools to drive it plus a loop that calls them."""
    runtime: Runtime
    model: RouterToolCallingModel
    loop: AgentLoop
    session: Session
    tools: dict[str, Any] = field(default_factory=dict)
    binding: Any = None

    async def ask(self, prompt: str) -> LoopResult:
        """Run one user turn through the tool-use loop."""
        result = await self.loop.run(prompt)
        log.info(
            "coder_agent.turn_complete",
            session_id=self.session.session_id,
            steps=result.steps,
            tool_calls=result.tool_calls,
            denied_calls=result.denied_calls,
            stopped_reason=result.stopped_reason,
        )
        return result

    async def close(self) -> None:
        await _close_agent(self)

    async def __aenter__(self) -> CoderAgent:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    # -- construction ------------------------------------------------------

    @classmethod
    async def build(
        cls,
        settings: Settings | None = None,
        *,
        session: Session | None = None,
        model: Any | None = None,
        transcript_dir: TranscriptDir | None = None,
        instructions: str | None = None,
        mode: PermissionMode = PermissionMode.ASK,
        allow: list[str] | None = None,
        deny: list[str] | None = None,
        hooks: Sequence[tuple[HookEvent, Hook]] | None = None,
        hook_registry: HookRegistry | None = None,
        confirm: ConfirmCallback | None = None,
        max_steps: int = 25,
        max_tokens: int | None = None,
        modality: ComplexityModality = ComplexityModality.STANDARD,
        force_escalate: bool = False,
        correlation_id: CorrelationId | None = None,
        run_recovery: bool = False,
        model_max_tokens: int = 2048,
        workspace: Workspace | None = None,
        journal: ToolJournal | None = None, binding: Any = None,
    ) -> CoderAgent:
        """Build an agent over a fresh runtime.

        ``run_recovery`` defaults to ``False``, matching the CLI's other
        one-shot commands: a recovery sweep re-queues work, which is a decision
        an operator should make explicitly, not a side effect of asking a
        question.

        ``mode`` is the agent's standing posture and is enforced by
        :class:`~paa.coder.permissions.ToolPermissionPolicy` on every call —
        ``PermissionMode.PLAN`` makes the agent read-only, and an explicit deny
        rule wins even under ``BYPASS``. With no ``confirm`` callback the loop
        auto-*denies* rather than auto-approving, so an unattended run stops at
        the first gated call instead of quietly proceeding.

        ``model`` replaces the router-backed adapter with any
        ``ToolCallingModel``. It is the same seam
        :meth:`~paa.runtime.Runtime.build` offers as ``model_adapter``, kept
        here so this composition can be tested end-to-end without a provider —
        the loop, permissions, hooks and tools are all still real.

        ``hooks`` are ``(HookEvent, hook)`` pairs rather than bare hooks, so the
        signature matches :meth:`~paa.coder.hooks.HookRegistry.register`: a
        hook with no event has nowhere to fire. Pass ``hook_registry`` instead
        to hand in a pre-wired registry.

        ``workspace`` is the jailed working tree the filesystem, shell and
        git tools reach through. ``None`` (the default) builds only the
        ledger/memory catalogue — the work tools have nothing to jail to
        without an explicit workspace, so they are not offered rather than
        offered jailed to an implied directory.

        ``journal`` is the :class:`~paa.coder.loop.ToolJournal` the loop
        writes through (N2.2). When omitted, the agent builds a
        :class:`~paa.coder.journal.LedgerToolJournal` over the runtime's
        own ledger, journalled into ``correlation_id`` (minted fresh when
        not supplied) — so a built agent journals by default, and the
        caller that needs a different lineage or a test double passes
        one explicitly. The default journal is wired to the configured
        cold lake, so an oversized row is blobbed (N2.6) rather than
        failing the call closed. The name is explicit (not ``**kwargs``)
        so the wire is a known parameter, not a renamed one.
        """
        from paa.runtime import Runtime

        runtime = await Runtime.build(settings, run_recovery=run_recovery)
        try:
            # ``Runtime.build`` always constructs a router unless a model adapter was
            # injected instead; this agent cannot be handed one of those, because it
            # is the thing that adapts the router. Failing loudly beats an adapter
            # over ``None`` that would only surface on the first tool call.
            router = runtime.model_router
            if router is None:
                raise PaaError(
                    "runtime has no model router — build the runtime with "
                    "Runtime.build() rather than constructing it directly"
                )

            registry = hook_registry or HookRegistry()
            for event, hook in hooks or []:
                registry.register(event, hook)

            session = session or Session(
                transcript_dir=transcript_dir or (runtime.settings.home / "sessions")
            )

            model = model or RouterToolCallingModel(
                router,
                instructions=instructions,
                modality=modality,
                permission_mode=runtime.settings.policy.mode,
                correlation_id=_resolve_lineage_id(correlation_id, binding, mint=False),
                force_escalate=force_escalate,
                max_tokens=model_max_tokens,
            )
            tools = build_work_tools(runtime, workspace)
            # The default journal blobs oversized rows into the deployment's own
            # cold lake (N2.6) instead of failing the tool call closed: without a
            # store an oversized row raises before any append, which aborts a
            # call the ledger could have journalled. The store is the same one
            # the signal/intake path builds — ``get_blob_store`` over
            # ``settings.storage`` — so the blob a row pins is sha-addressed by
            # the CAS (or the configured S3 substrate) and resolves wherever the
            # cold lake is mounted. Imported lazily, mirroring
            # ``runtime_tools``: a caller-supplied journal (tests) brings its own
            # store and never pays for this.
            if journal is not None:
                active_journal: ToolJournal = journal
            else:
                from paa.storage.coldlake import get_blob_store

                active_journal = LedgerToolJournal(
                    runtime.ledger,
                    _resolve_lineage_id(correlation_id, binding, mint=True),
                    blob_store=get_blob_store(runtime.settings.storage),
                )
            loop = AgentLoop(
                model,
                tools,
                session=session,
                permissions=ToolPermissionPolicy(
                    mode=mode,
                    # Standing-allow the catalogue's read-only tools so ASK mode
                    # prompts for calls that *change state*, not for reads — a
                    # prompt for ``check_runtime({})`` is friction that trains the
                    # operator to approve everything, including the calls that
                    # matter. An explicit ``--deny`` still wins: deny is precedence
                    # step 1 in ToolPermissionPolicy and outranks any allow, and
                    # PLAN still refuses the mutating tools regardless.
                    allow=[*READ_ONLY_TOOLS, *(allow or [])],
                    deny=deny,
                    mutating_tools=(*DEFAULT_MUTATING_TOOLS, *MUTATING_RUNTIME_TOOLS),
                ),
                hooks=registry,
                confirm=confirm,
                max_steps=max_steps,
                max_tokens=max_tokens,
                journal=active_journal,
                workspace=workspace,
            )
            # A resumed session (``--resume`` / ``--continue`` with turns on
            # disk) re-enters a history a crash may have cut mid-call: close
            # the interrupted ledger calls and tell the model what happened
            # before it reasons from a transcript that omits them. A fresh
            # session has no turns, so it skips this entirely.
            if session.turns:
                await _inject_resume_recovery_note(runtime, session, workspace)
            return cls(
                runtime=runtime,
                model=model,
                loop=loop,
                session=session,
                tools=tools, binding=await _attach_binding(runtime, binding),
            )
        except BaseException:
            # Every composition failure after ``Runtime.build`` — the
            # router-None refusal above, ``build_work_tools``' duplicate-name
            # PaaError, ``get_blob_store`` on a misconfigured cold lake,
            # ``LedgerToolJournal`` construction, the session's ``mkdir``, a
            # mid-build cancel — must close the runtime that was just opened:
            # the CLI's ``finally`` never runs because ``build()`` returned
            # nothing, and a library caller that catches and retries would
            # leak one runtime per attempt. ``BaseException`` so a cancel
            # cleans up too; ``Runtime.close`` swallows per-component teardown
            # errors, so the cleanup cannot mask the original failure.
            await runtime.close()
            raise


async def _inject_resume_recovery_note(
    runtime: Runtime, session: Session, workspace: Workspace | None
) -> None:
    """Close interrupted calls on a resumed session and note them.

    The ledger scan is by payload ``session_id`` across lineages
    (:func:`paa.ledger.recovery.find_interrupted_calls_for_session`):
    the interrupted calls live on the correlation the *previous* build
    minted, not on the one this build mints, and the CLI passes no
    correlation on ``--resume`` — so a per-correlation read would never
    see them. Each call found is closed as ``FAILED(reason=
    "interrupted")`` on its own lineage (idempotent: a second resume
    finds the outcome and appends nothing), classified, and named in
    one ``SYSTEM`` turn via :meth:`Session.inject_recovery_note`.

    Classification joins the ledger row to the transcript: the record
    of which file a ``write_file`` / ``edit_file`` targeted exists only
    in the ``TOOL_CALL`` turn's arguments, so a call is matched by
    ``(tool, args_sha256)`` — the hash covers the pre-hook args the
    transcript recorded, and a hook-redacted call therefore (correctly)
    fails to match and reads ``UNKNOWN`` rather than guessing. The live
    file is then hashed through the workspace jail, exactly as the
    journal hashed it at PROPOSED time.
    """
    from paa.coder.journal import args_sha256_of
    from paa.ledger.recovery import (
        close_interrupted_calls,
        find_interrupted_calls_for_session,
    )

    interrupted = await find_interrupted_calls_for_session(
        runtime.ledger, session.session_id
    )
    if not interrupted:
        return
    await close_interrupted_calls(runtime.ledger, interrupted)
    transcript_args: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for turn in session.turns:
        if turn.role is TurnRole.TOOL_CALL and turn.tool_name is not None:
            transcript_args.setdefault(
                (turn.tool_name, args_sha256_of(turn.tool_arguments)), []
            ).append(turn.tool_arguments)
    entries = [
        _resume_entry(call, transcript_args, workspace) for call in interrupted
    ]
    session.inject_recovery_note(entries)


def _resume_entry(
    call: InterruptedCall,
    transcript_args: dict[tuple[str, str], list[dict[str, Any]]],
    workspace: Workspace | None,
) -> str:
    """One note line: which call, and what its classification forbids.

    File edits are hashed at the jailed target when the transcript
    names it; a named target with no file there is a checked absence
    (a creation whose file never landed reads ``NOT_APPLIED``); every
    other case without a checkable live hash (shell / git /
    ``apply_patch`` / a redacted or unrecorded path / no workspace /
    an unreadable file) reads ``UNKNOWN`` and the line says so — the
    model must inspect, never assume.
    """
    live_sha256: str | None = None
    live_checked = False
    candidates = transcript_args.get((call.tool, call.args_sha256 or ""))
    if workspace is not None and candidates:
        args = candidates.pop(0)
        raw_path = args.get("path")
        if isinstance(raw_path, str) and raw_path.strip():
            try:
                resolved = assert_inside_workspace(
                    workspace, workspace.root / Path(raw_path)
                )
            except (WorkspaceViolation, ValueError, OSError):
                resolved = None
            if resolved is not None:
                try:
                    resolved.stat()
                except FileNotFoundError:
                    # The jailed target is named and there is no file there:
                    # a checked absence. `classify_interrupted` decides from
                    # the recorded intent — a creation (no ``pre``) provably
                    # never landed; an edit whose file vanished stays
                    # ``UNKNOWN`` (something deleted it).
                    live_sha256 = None
                    live_checked = True
                except OSError:
                    # An existing-but-unstatable target is NOT a checked
                    # absence. The old ``resolved.is_file()`` swallowed the
                    # ENOENT/ENOTDIR/ELOOP/EBADF family into ``False`` (so a
                    # landed-but-unstatable creation read NOT_APPLIED — "safe
                    # to retry") and let every other ``OSError`` raise out of
                    # the note. Unchecked reads UNKNOWN, per this function's
                    # own docstring rule for an unreadable file.
                    live_sha256 = None
                    live_checked = False
                else:
                    try:
                        live_sha256 = hashlib.sha256(resolved.read_bytes()).hexdigest()
                        live_checked = True
                    except OSError:
                        live_checked = False
    state = classify_interrupted(
        call.tool,
        pre_sha256=call.pre_sha256,
        post_sha256=call.post_sha256,
        patch_sha256=call.patch_sha256,
        live_sha256=live_sha256,
        live_checked=live_checked,
    )
    if state is InterruptionState.APPLIED:
        guidance = "the edit landed before the crash — do not re-run"
    elif state is InterruptionState.NOT_APPLIED:
        guidance = "the call never landed — it is safe to retry"
    else:
        guidance = "outcome unknown — do not re-run; inspect the state first"
    return f"{call.tool} (call {call.call_id}): {state.value} — {guidance}"


def build_work_tools(runtime: Runtime, workspace: Workspace | None = None) -> dict[str, Any]:
    """The full coder catalogue: runtime tools plus the work tools.

    With ``workspace=None`` this is exactly :func:`build_runtime_tools` —
    the ledger/memory catalogue for a session with no jailed tree to
    work in. With a workspace it additionally merges the filesystem-read,
    filesystem-write, shell and git catalogues, each bound to that one
    workspace, into a single ``{name: Tool}`` dict for the loop. The shell
    tool runs on the runtime's own sandbox backend when one exists (so a
    ``NAMESPACE`` backend makes ``allow_network=False`` enforceable) and
    falls back to the subprocess default otherwise; the backend's actual
    isolation is what every call reports.

    Tool names must be disjoint across the catalogues: a name claimed by
    two factories would silently overwrite the first tool under the same
    key while its name stayed in the model's constrained enum — the loop
    would then dispatch it to the wrong tool. A collision therefore
    raises :class:`~paa.core.errors.PaaError` at composition time rather
    than being absorbed by ``dict.update``.
    """
    parts: list[dict[str, Any]] = [build_runtime_tools(runtime)]
    if workspace is not None:
        parts.append(build_fs_read_tools(workspace))
        parts.append(build_fs_write_tools(workspace))
        sandbox = runtime.sandbox if runtime.sandbox is not None else None
        parts.append(build_shell_tools(workspace, sandbox=sandbox))
        parts.append(build_git_tools(workspace))

    tools: dict[str, Any] = {}
    for part in parts:
        collisions = tools.keys() & part.keys()
        if collisions:
            raise PaaError(
                "duplicate tool name(s) across catalogues: "
                f"{sorted(collisions)} — a tool name must be claimed by "
                "exactly one factory"
            )
        tools.update(part)
    return tools

_CLOSED_BINDINGS: set[str] = set()


def _resolve_lineage_id(
    correlation_id: CorrelationId | None,
    binding: Any,
    *,
    mint: bool,
) -> Any:
    """Prefer explicit ``correlation_id``, else ``binding.correlation_id``, else mint."""
    if correlation_id is not None:
        return correlation_id
    if binding is not None:
        return binding.correlation_id
    return new_correlation_id() if mint else None


async def _attach_binding(runtime: Runtime, binding: Any) -> Any:
    """Emit participant attachment events on ``runtime.ledger`` when ``binding`` is set."""
    if binding is None:
        return None
    from paa.coder.binding import emit_binding_attached

    await emit_binding_attached(runtime.ledger, binding)
    return binding


async def _close_agent(agent: CoderAgent) -> None:
    """Emit terminal binding event (once) before closing ``agent.runtime``."""
    binding = agent.binding
    if binding is not None and binding.invocation_id not in _CLOSED_BINDINGS:
        _CLOSED_BINDINGS.add(binding.invocation_id)
        from paa.coder.binding import emit_binding_finished

        try:
            await emit_binding_finished(agent.runtime.ledger, binding, success=True)
        except Exception:
            log.warning("coder_agent.binding_close_failed", exc_info=True)
    await agent.runtime.close()
