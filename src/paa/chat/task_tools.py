"""Chat task-tools door (#306): narrow, bearer-authenticated API tools for chat.

This door lets a chat turn interact with the PAA API server over HTTP without
widening ``CHAT_CAPABILITIES`` or exposing human-only gate approval
(``POST /tasks/{id}/gate`` is deliberately absent).

Exposed tools (exact set, disjoint from work tools and extensions):
- ``api_submit_task``: submits a task with ``run=False`` and
  ``pending_approval=True`` hardcoded so chat can never auto-execute or
  self-approve work.
- ``api_task_status``: reads ``GET /tasks/{correlation_id}``.
- ``api_swap_thread_harness``: posts ``POST /threads/{thread_id}/swap``.
- ``api_message_agent``: posts ``POST /tasks/{correlation_id}/message`` targeting
  ``"planner"`` or ``"executor"``. The row lands on the task's lineage as
  ``TASK_STEERING_MESSAGE``; nothing injects it into a live prompt, so the
  tool's promise is "recorded", never "delivered".

Every call is journalled through :class:`~paa.coder.journal.LedgerToolJournal`
(``TOOL_CALL_PROPOSED`` -> ``TOOL_CALL_COMPLETED`` / ``TOOL_CALL_FAILED``),
secrets are scrubbed via :func:`~paa.models.base.redact`, and ``CancelledError``
writes a shielded failure row before propagating.

The door only ever calls the base URL the settings named, and only ever
with the API's own bearer token; the paths are built from validated UUIDs and
fixed literals, so a chat turn cannot steer a call to another route — the
gate-approval route in particular is not reachable through this door.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from collections.abc import Callable, Mapping
from typing import Any, Final
from urllib.parse import urlencode

import httpx

from paa.chat.extensions import _MAX_RESULT_CHARS
from paa.coder.journal import (
    LedgerToolJournal,
    args_preview_redacted,
    args_sha256_of,
)
from paa.coder.loop import ToolCtx
from paa.ledger.events import BlobStoreLike
from paa.ledger.store import LedgerStore
from paa.models.base import redact
from paa.sandbox.base import IsolationLevel

__all__ = ["CHAT_TASK_TOOL_NAMES", "ChatTaskTools"]

CHAT_TASK_TOOL_NAMES: Final[frozenset[str]] = frozenset(
    {
        "api_submit_task",
        "api_task_status",
        "api_list_tasks",
        "api_list_open_approvals",
        "api_swap_thread_harness",
        "api_message_agent",
    }
)

_TOOL_DESCRIPTIONS: Final[dict[str, str]] = {
    "api_submit_task": (
        "Submit a task to the PAA API parked for human approval "
        "(args: goal, optional modality, workspace_path, target_agent)."
    ),
    "api_task_status": "Read status of a PAA task by correlation_id.",
    "api_list_tasks": (
        "List open PAA tasks (optional args: phase, requester, limit 1..500)."
    ),
    "api_list_open_approvals": (
        "List open human approval prompts waiting on a decision (optional arg: limit 1..500)."
    ),
    "api_swap_thread_harness": (
        "Swap the harness of an existing PAA thread "
        "(args: thread_id, to_harness, optional reason)."
    ),
    "api_message_agent": (
        "Record a steering message on a task's lineage for its planner or "
        "executor (args: correlation_id, target='planner'|'executor', content "
        "up to 4000 chars). Journaled, not injected into a live prompt."
    ),
}


def _uuid_arg(args: Mapping[str, Any], key: str) -> str:
    """The argument as a canonical UUID string, or a refusal naming it.

    ``str`` of the parsed UUID, never the caller's spelling: ``uuid.UUID``
    also accepts braces and a ``urn:uuid:`` prefix, and those characters
    have no business in a path segment.
    """
    raw = str(args.get(key, "")).strip()
    if not raw:
        raise ValueError(f"{key} is required")
    try:
        return str(uuid.UUID(raw))
    except ValueError as exc:
        raise ValueError(f"{key} must be a UUID") from exc


class ChatTaskTools:
    """Narrow HTTP door from chat turns to the local PAA API (#306)."""

    def __init__(
        self,
        ledger: LedgerStore,
        *,
        base_url: str,
        api_token: str,
        timeout_s: float = 15.0,
        blob_store: BlobStoreLike | None = None,
        client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._ledger = ledger
        self._base_url = base_url.rstrip("/")
        self._api_token = api_token
        self._timeout_s = timeout_s
        self._blob_store = blob_store
        self._client_factory = client_factory

    @property
    def tool_names(self) -> frozenset[str]:
        return CHAT_TASK_TOOL_NAMES

    def capability_lines(self) -> list[str]:
        return [
            f"{name} — {_TOOL_DESCRIPTIONS[name][:120]}"
            for name in sorted(CHAT_TASK_TOOL_NAMES)
        ]

    def _build_client(self) -> httpx.AsyncClient:
        # Redirects are never followed: a 3xx would carry the bearer to a
        # host the settings never named. The door reports the status as-is.
        if self._client_factory is not None:
            return self._client_factory()
        return httpx.AsyncClient(
            base_url=self._base_url, timeout=self._timeout_s, follow_redirects=False
        )

    async def dispatch(
        self,
        name: str,
        arguments: Mapping[str, Any],
        *,
        session_id: uuid.UUID,
    ) -> str:
        if name not in CHAT_TASK_TOOL_NAMES:
            return f"error: unknown chat task tool {name!r}"

        args_dict = dict(arguments)
        ctx = ToolCtx(
            session_id=str(session_id),
            call_id=uuid.uuid4().hex,
            tool=name,
            args_sha256=args_sha256_of(args_dict),
            args_preview_redacted=args_preview_redacted(name, args_dict),
            isolation_level=IsolationLevel.NONE,
        )
        journal = LedgerToolJournal(
            self._ledger, session_id, blob_store=self._blob_store
        )
        await journal.before(ctx)
        try:
            output = await self._execute(name, args_dict)
        except asyncio.CancelledError:
            await asyncio.shield(journal.after(ctx, ok=False, result_sha=None))
            raise
        except Exception as exc:
            safe_err = redact(f"{type(exc).__name__}: {exc}")[:500]
            await journal.after(ctx, ok=False, result_sha=None)
            return f"error: {safe_err}"

        safe_out = redact(output)[:_MAX_RESULT_CHARS]
        await journal.after(
            ctx,
            ok=True,
            result_sha=hashlib.sha256(safe_out.encode("utf-8")).hexdigest(),
        )
        return safe_out

    async def _execute(self, name: str, args: dict[str, Any]) -> str:
        # The one place the bearer is attached — per request, so a
        # ``client_factory`` (tests, alternate transports) needs to know
        # nothing about the credential and the token is never held by a
        # client that outlives the call.
        method, path, json_body = _plan(name, args)
        headers = {"Authorization": f"Bearer {self._api_token}"}
        async with self._build_client() as client:
            resp = await client.request(method, path, json=json_body, headers=headers)

        if resp.status_code >= 400:
            raise RuntimeError(f"API returned {resp.status_code}: {redact(resp.text[:300])}")
        try:
            return json.dumps(resp.json(), sort_keys=True)
        except Exception:
            return resp.text


def _plan(name: str, args: dict[str, Any]) -> tuple[str, str, dict[str, Any] | None]:
    """``(method, path, json body)`` for one call — or a ``ValueError`` naming the bad argument.

    Decided before a client exists: every path segment is a validated UUID
    and a refused argument never builds the object that carries the bearer.
    The door's own hardening lives here too — ``run=False`` and
    ``pending_approval=True`` on submit are not arguments the caller can
    set, which is the whole of "chat cannot self-approve".
    """
    if name == "api_submit_task":
        goal = str(args.get("goal", "")).strip()
        if not goal:
            raise ValueError("goal is required")
        body: dict[str, Any] = {
            "goal": goal,
            "run": False,
            "pending_approval": True,
        }
        for key in ("modality", "workspace_path", "target_agent"):
            val = args.get(key)
            if isinstance(val, str) and val.strip():
                body[key] = val.strip()
        return "POST", "/tasks", body
    if name == "api_task_status":
        return "GET", f"/tasks/{_uuid_arg(args, 'correlation_id')}", None
    if name == "api_list_tasks":
        params: dict[str, str] = {}
        phase = args.get("phase")
        if isinstance(phase, str) and phase.strip():
            params["phase"] = phase.strip()
        requester = args.get("requester")
        if isinstance(requester, str) and requester.strip():
            params["requester"] = requester.strip()
        limit = args.get("limit")
        if limit is not None:
            if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= 500):
                raise ValueError("limit must be an integer between 1 and 500")
            params["limit"] = str(limit)
        qs = f"?{urlencode(params)}" if params else ""
        return "GET", f"/tasks{qs}", None
    if name == "api_list_open_approvals":
        params = {}
        limit = args.get("limit")
        if limit is not None:
            if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= 500):
                raise ValueError("limit must be an integer between 1 and 500")
            params["limit"] = str(limit)
        qs = f"?{urlencode(params)}" if params else ""
        return "GET", f"/gates{qs}", None
    if name == "api_swap_thread_harness":
        tid = _uuid_arg(args, "thread_id")
        to_harness = str(args.get("to_harness", "")).strip()
        if not to_harness:
            raise ValueError("to_harness is required")
        body = {"to_harness": to_harness}
        reason = args.get("reason")
        if isinstance(reason, str) and reason.strip():
            body["reason"] = reason.strip()
        return "POST", f"/threads/{tid}/swap", body
    if name == "api_message_agent":
        cid = _uuid_arg(args, "correlation_id")
        target = str(args.get("target", "")).strip()
        content = str(args.get("content", "")).strip()
        if target not in {"planner", "executor"} or not content:
            raise ValueError(
                "target ('planner'|'executor') and content are required"
            )
        return "POST", f"/tasks/{cid}/message", {"target": target, "content": content}
    # pragma: no cover - guarded by CHAT_TASK_TOOL_NAMES
    raise ValueError(f"unsupported tool {name!r}")
