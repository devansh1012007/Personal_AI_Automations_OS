"""The chat work-tools door (issue #64, M3): the coder catalogue on chat turns.

M2 closed the read-only gap — the coder runtime catalogue's ledger/memory
reads as ``native``-provider skills through the skills door. What chat
still could not do is the *work* half: file edits, the shell, git. The
primitives all exist, tested, and jailed — :func:`build_fs_read_tools`,
:func:`build_fs_write_tools` (workspace jail, size ceilings,
``plan_file_effect``), :class:`~paa.coder.shell_tools.BashTool` (sandboxed
argv-only one-shot, protected-path window, drift backstop), and the git
catalogue — composed by :func:`~paa.coder.agent.build_work_tools` when a
workspace is bound. This module is the *chat-shaped door* onto that
catalogue, never a second implementation: the factories build the tools,
this door only runs the gate order around them.

The gate order is the coder's own (``CoderLoopFacade.use_skill``,
``coder/pipeline.py`` — the closest precedent for a chat-shaped tool
door): journal ``TOOL_CALL_PROPOSED`` (with persisted intent, before any
permission decision or execution) → :class:`ToolPermissionPolicy` evaluate
(**deny-wins**, PLAN refuses every mutating tool, ASK prompts) → the
``ConfirmCallback`` on ASK → execute → ``TOOL_CALL_COMPLETED`` /
``TOOL_CALL_FAILED`` / ``TOOL_CALL_DENIED``. A denial at any gate is a
*result* the model reads back, not an exception — the chat must learn it
cannot do that and try another way, exactly as the coder loop's model
does. Cancellation is the one exception: the FAILED row is written
shielded, then the cancel propagates.

Two vocabularies, stated once (the investigation's open question): the
skills door (M2 + skills + MCP) runs the **core** permission legs through
the USA; this door runs the **coder** ``ToolPermissionPolicy`` — the
vocabulary built for exactly these tools. The CLI's ``--mode`` flag on
``paa chat --workspace`` names the coder mode; the runtime-wide
``PAA_POLICY__MODE`` stays untouched, governing the skills door.

The door exists only when the host bound a workspace (``paa chat
--workspace <dir>``): no workspace → no work tools offered, exactly the
``build_work_tools`` precedent (the fs/shell/git catalogues are bound to
a jailed tree or absent). No new event types: every call journals the
existing ``TOOL_CALL_*`` vocabulary on a fresh per-call lineage, with
``ToolCtx.session_id`` set to the chat session's id, so the tool-call
audit is correlated to the conversation that caused it.
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from typing import TYPE_CHECKING, Any

import structlog

from paa.chat.extensions import _MAX_RESULT_CHARS
from paa.coder.journal import (
    LedgerToolJournal,
    args_preview_redacted,
    args_sha256_of,
    compute_persisted_intent,
)
from paa.coder.loop import ConfirmCallback, Tool, ToolCtx, _deny_confirm, isolation_level_of
from paa.coder.permissions import PermissionOutcome, ToolPermissionPolicy

if TYPE_CHECKING:
    from collections.abc import Mapping

    from paa.coder.workspace import Workspace
    from paa.ledger.events import BlobStoreLike
    from paa.ledger.store import LedgerStore
    from paa.sandbox.base import Sandbox

__all__ = ["ChatWorkTools", "build_work_catalogue"]

log = structlog.get_logger(__name__)


class ChatWorkTools:
    """One workspace-bound coder catalogue, dispatchable from a chat turn.

    Constructed by the host (the chat wiring) with the resolved
    :class:`~paa.coder.workspace.Workspace`, a
    :class:`~paa.coder.permissions.ToolPermissionPolicy`, and — optionally
    — a :data:`~paa.coder.loop.ConfirmCallback`. The tools themselves are
    built by the coder factories exactly as ``build_work_tools`` builds
    them (the same four workspace catalogues; the ledger/memory runtime
    half stays behind the M2 native door, so the two doors never offer one
    name twice).

    ``confirm`` is the host's late-binding point: the door is built at
    wiring time, but the TUI/plain prompt that should answer an ASK only
    exists once the surface is running, so the surface calls
    :meth:`bind_confirm` on the door it finds on the wiring. Until then
    the door denies (``_deny_confirm`` — the coder loop's own default: a
    door with no UI must not silently auto-approve an ASK).
    """

    def __init__(
        self,
        ledger: LedgerStore,
        workspace: Workspace,
        *,
        policy: ToolPermissionPolicy,
        sandbox: Sandbox | None = None,
        confirm: ConfirmCallback | None = None,
        blob_store: BlobStoreLike | None = None,
    ) -> None:
        self._ledger = ledger
        self._workspace = workspace
        self._policy = policy
        self._confirm = confirm or _deny_confirm
        self._blob_store = blob_store
        self._tools = build_work_catalogue(workspace, sandbox=sandbox)

    # -- the catalogue the prompt renders ---------------------------------------

    @property
    def tool_names(self) -> frozenset[str]:
        """Every tool this door could dispatch, by name."""
        return frozenset(self._tools)

    @property
    def workspace_root(self) -> Workspace:
        """The jailed tree this door's tools work in (display/introspection)."""
        return self._workspace

    @property
    def policy(self) -> ToolPermissionPolicy:
        """The coder policy every call runs under (deny-wins, PLAN-refuses)."""
        return self._policy

    def bind_confirm(self, confirm: ConfirmCallback) -> None:
        """Bind the host's ASK prompt (the surface's late-binding point).

        Built at wiring time, prompted at surface time: the TUI's modal
        and the plain loop's y/N read both arrive here after the surface
        is running. Binding replaces the deny-by-default, so an
        interactive surface can actually approve; an unbound door (ACP, a
        script) keeps the honest default.
        """
        self._confirm = confirm

    def capability_lines(self) -> list[str]:
        """One prompt line per work tool: ``name — description``.

        Same shape and cap as the skills door's
        :func:`~paa.chat.extensions.render_capability_lines` (the 120-char
        description cap, first line only), without a version — these are
        shipped tools, not registry contracts. The ``@use-skill``
        directive section they render into dispatches them through the
        same rounds.
        """
        lines: list[str] = []
        for name, tool in sorted(self._tools.items()):
            stripped = tool.description.strip()
            description = stripped.splitlines()[0] if stripped else ""
            if len(description) > 120:
                description = description[:119] + "…"
            lines.append(f"{name} — {description}")
        return lines

    # -- the dispatch door ------------------------------------------------------

    async def dispatch(
        self,
        name: str,
        arguments: Mapping[str, Any],
        *,
        session_id: uuid.UUID,
    ) -> str:
        """Run one coder tool for one chat turn through the coder gate order.

        The order (the facade's own, ``coder/pipeline.py``'s
        ``use_skill``): ``TOOL_CALL_PROPOSED`` — with persisted intent, on
        a fresh lineage, before any permission decision or execution — →
        policy evaluate (deny wins, PLAN refuses mutating) → ASK confirm →
        execute → the outcome row. Every refusal is a rendered *result*
        the model reads, never an exception; the only raise is
        cancellation, after the shielded FAILED row.

        An unknown name is also a result (the facade's rule), not an
        exception: the model was told the catalogue, so an unknown name is
        its mistake to learn from, not the turn's to die on.
        """
        tool = self._tools.get(name)
        if tool is None:
            return f"{name} failed: no such tool '{name}'"

        args = dict(arguments)
        pre_sha, post_sha, patch_sha = compute_persisted_intent(
            self._workspace, name, args
        )
        ctx = ToolCtx(
            session_id=str(session_id),
            call_id=uuid.uuid4().hex,
            tool=name,
            args_sha256=args_sha256_of(args),
            args_preview_redacted=args_preview_redacted(name, args),
            isolation_level=isolation_level_of(tool),
            pre_sha256=pre_sha,
            post_sha256=post_sha,
            patch_sha256=patch_sha,
        )
        journal = LedgerToolJournal(self._ledger, uuid.uuid4(), blob_store=self._blob_store)
        await journal.before(ctx)  # PROPOSED — before gate and effect

        try:
            decision = self._policy.evaluate(name, args)
            if decision.outcome is PermissionOutcome.DENY:
                await journal.denied(ctx, decision.reason or "permission denied")
                return _render(name, False, f"permission denied: {decision.reason}")

            if decision.outcome is PermissionOutcome.ASK:
                approved = await self._confirm(name, args, decision.reason or "")
                if not approved:
                    await journal.denied(ctx, "declined by user")
                    return _render(name, False, "declined by user")

            try:
                result = await tool.run(arguments)
            except Exception as exc:  # a tool may raise anything; the row is FAILED
                await journal.after(ctx, ok=False, result_sha=None)
                return _render(name, False, f"error: {exc}")
        except asyncio.CancelledError:
            # The one exception-shaped outcome (the facade's contract): the
            # FAILED row is shielded — the cancel must not also lose the
            # audit row — then the cancel propagates (a cancelled turn is
            # not a completed one).
            await asyncio.shield(journal.after(ctx, ok=False, result_sha=None))
            raise

        await journal.after(
            ctx, ok=True, result_sha=hashlib.sha256(result.encode("utf-8")).hexdigest()
        )
        return _render(name, True, result)


def build_work_catalogue(
    workspace: Workspace, *, sandbox: Sandbox | None = None
) -> dict[str, Tool]:
    """The four workspace catalogues, composed exactly as ``build_work_tools``.

    The runtime ledger/memory half is deliberately absent: it is offered
    through the M2 native door (``ChatSettings.tools_enabled``), so the
    two doors never offer one name twice — this helper is precisely the
    workspace-bound parts of :func:`paa.coder.agent.build_work_tools`
    (fs read + fs write + shell + git), built by the same factories with
    the same disjointness refusal: a name claimed by two factories raises
    at composition time rather than silently overwriting a tool while its
    name stays in the prompt's catalogue.
    """
    from paa.coder.fs_read_tools import build_fs_read_tools
    from paa.coder.fs_write_tools import build_fs_write_tools
    from paa.coder.git_tools import build_git_tools
    from paa.coder.shell_tools import build_shell_tools

    parts: list[dict[str, Any]] = [
        build_fs_read_tools(workspace),
        build_fs_write_tools(workspace),
        build_shell_tools(workspace, sandbox=sandbox),
        build_git_tools(workspace),
    ]
    tools: dict[str, Tool] = {}
    for part in parts:
        collisions = tools.keys() & part.keys()
        if collisions:
            from paa.core.errors import PaaError

            raise PaaError(
                "duplicate tool name(s) across catalogues: "
                f"{sorted(collisions)} — a tool name must be claimed by "
                "exactly one factory"
            )
        tools.update(part)
    return tools


def _render(name: str, ok: bool, body: str) -> str:
    """One bounded dispatch result in the shape ``skill_call_outcome`` reads.

    Same two shapes and the same cap as
    :func:`~paa.chat.extensions.render_skill_result` (the skills door's
    render), so the loop's outcome parser and both status surfaces treat
    the two doors identically: ``"<name> ok: …"`` /
    ``"<name> failed: …"``, never longer than the shared bound.
    """
    text = f"{name} ok: {body}" if ok else f"{name} failed: {body}"
    if len(text) > _MAX_RESULT_CHARS:
        text = text[: _MAX_RESULT_CHARS - 1] + "…"
    return text
