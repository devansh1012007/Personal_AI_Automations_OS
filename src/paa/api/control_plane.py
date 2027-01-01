"""Control-plane REST router, WebSocket event stream, CLI dispatch & discovery.

Provides the runtime bridge consumed by the ``paa chat`` OpenTUI control plane
without pulling FastAPI in at module import time.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import os
import shutil
import sys
import time
import uuid
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any, Literal

import structlog
from pydantic import Field

from paa import __version__
from paa.api.git_diff_bridge import (
    GitDiffSnapshot,
    GitRevertFileRequest,
    GitRevertFileResponse,
    collect_git_diff,
    revert_git_file,
)
from paa.api.listing import list_open_gates, list_open_tasks
from paa.api.monitoring_bridge import (
    CompactSessionRequest,
    build_monitoring_summary,
    compact_session_turns,
)
from paa.api.providers_bridge import (
    ProviderProbeResponse,
    ProvidersCatalogResponse,
    ProviderSummary,
    ProviderUpsertRequest,
    SelectModelRequest,
    SelectModelResponse,
    list_providers_and_models,
    probe_provider,
    remove_provider,
    select_active_model,
    upsert_provider,
)
from paa.api.schemas import (
    ChatSessionCreateRequest,
    ChatSessionDetailResponse,
    ChatSessionSummary,
    ChatTranscriptEntry,
    ChatTurnRequest,
    ChatTurnResponse,
    CliDispatchRequest,
    CliDispatchResponse,
    ControlPlaneStatusResponse,
    DashboardSummaryResponse,
    DashboardTaskEntry,
    ProviderRemoveResponse,
    SettingsPatchRequest,
    SettingsResetResponse,
    SkillCatalogEntry,
    SkillsCatalogResponse,
    WorkspaceFileEntry,
    WorkspaceFilesResponse,
)
from paa.api.settings_bridge import (
    SettingsPatchApplyResponse,
    SettingsPatchPreviewResponse,
    SettingsSchemaResponse,
    apply_settings_patch,
    build_patched_settings,
    get_settings_schema,
    preview_settings_patch,
    reset_setting_key,
)
from paa.chat.service import ChatService
from paa.chat.session import ChatSessionRecord, SessionNotFoundError
from paa.core.errors import PaaError
from paa.ledger.hierarchy import project_task_hierarchy_from_ledger
from paa.ledger.inbox import list_inbox_items
from paa.ledger.replay import project as project_task
from paa.models.base import redact

__all__ = ["SendTurnRequest", "SendTurnResponse", "create_control_plane_router"]

log = structlog.get_logger(__name__)

_CLI_BLOCKED_COMMANDS: frozenset[str] = frozenset({"chat", "dashboard", "tui", "serve"})
_CLI_BLOCKED_FLAGS: frozenset[str] = frozenset({"--interactive", "--help-interactive"})
_CLI_MAX_OUTPUT_BYTES = 65_536
_WS_QUEUE_MAXSIZE = 256
_WS_UNAUTHORIZED_CODE = 4401
_ATTACHMENT_MAX_FILE_BYTES = 16 * 1024
_ATTACHMENT_MAX_TOTAL_BYTES = 48 * 1024
_STREAM_CHUNK_CHARS = 64


class SendTurnRequest(ChatTurnRequest):
    """Chat turn request supporting bounded workspace file attachments."""

    attachments: list[str] = Field(default_factory=list, max_length=16)


class SendTurnResponse(ChatTurnResponse):
    """Chat turn response enriched with timing and attachment diagnostics."""

    duration_ms: float | None = None
    attachments_applied: list[str] = Field(default_factory=list)
    attachment_warnings: list[str] = Field(default_factory=list)

_SKIP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
    }
)


def _resolve_repo_root(runtime: Any) -> Path:
    """Resolve the active workspace/repository root directory safely."""
    env_root = os.environ.get("PAA_WORKSPACE")
    if env_root:
        candidate = Path(env_root).expanduser().resolve()
        if candidate.is_dir():
            return candidate
    cwd = Path.cwd().resolve()
    if cwd.is_dir():
        return cwd
    settings = getattr(runtime, "settings", None)
    storage = getattr(settings, "storage", None)
    workspace_root = getattr(storage, "workspace_root", None)
    if isinstance(workspace_root, Path):
        return workspace_root.expanduser().resolve()
    return cwd


async def _detect_git_branch(repo_root: Path) -> str | None:
    """Return the current git branch name, or ``None`` if unavailable."""
    git_bin = shutil.which("git")
    if git_bin is None:
        return None
    proc: asyncio.subprocess.Process | None = None
    try:
        proc = await asyncio.create_subprocess_exec(
            git_bin,
            "rev-parse",
            "--abbrev-ref",
            "HEAD",
            cwd=str(repo_root),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=2.0)
    except TimeoutError:
        if proc is not None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            with contextlib.suppress(OSError, ProcessLookupError):
                await proc.communicate()
        return None
    except OSError:
        return None
    if proc is None or proc.returncode != 0:
        return None
    branch = stdout.decode("utf-8", errors="replace").strip()
    return branch or None


def _split_model_and_provider(runtime: Any) -> tuple[str, str]:
    """Derive ``(active_provider, active_model)`` from runtime settings."""
    settings = runtime.settings
    chat_model = str(getattr(settings.chat, "model", "echo") or "echo")
    if "/" in chat_model:
        provider, model_name = chat_model.split("/", 1)
        return provider, model_name
    if chat_model == "echo":
        return "echo", "echo"
    local_provider = str(getattr(settings.models, "local_provider", "local") or "local")
    return local_provider, chat_model


def _validate_cli_argv(argv: list[str]) -> str | None:
    """Return an error message if ``argv`` invokes an interactive command."""
    if not argv:
        return "argv must not be empty"
    for token in argv:
        stripped = token.strip()
        flag_name = stripped.split("=", 1)[0]
        if flag_name in _CLI_BLOCKED_FLAGS:
            return f"interactive flag {flag_name!r} is not allowed via /cli/dispatch"
    first = argv[0].strip()
    if first.startswith("-"):
        return f"flags before subcommands ({first!r}) are not allowed via /cli/dispatch"
    if first in _CLI_BLOCKED_COMMANDS:
        return f"interactive command {first!r} is not allowed via /cli/dispatch"
    if first == "mcp":
        for token in argv[1:]:
            if token.strip() == "serve":
                return "interactive command 'mcp serve' is not allowed via /cli/dispatch"
    return None


def _decode_bounded(raw: bytes, limit: int = _CLI_MAX_OUTPUT_BYTES) -> tuple[str, bool]:
    """Decode subprocess bytes with a hard byte cap."""
    truncated = len(raw) > limit
    sliced = raw[:limit] if truncated else raw
    return sliced.decode("utf-8", errors="replace"), truncated


def _ndjson_line(payload: dict[str, Any]) -> str:
    """Serialize one JSON object as a newline-delimited JSON line."""
    return json.dumps(payload, ensure_ascii=False) + "\n"


def _resolve_turn_attachments(
    repo_root: Path,
    attachments: list[str],
) -> tuple[str, list[str], list[str]]:
    """Read and bound workspace-relative UTF-8 attachments for a chat turn.

    Returns ``(context_prefix, applied_paths, warnings)``. Paths outside
    ``repo_root``, missing paths, non-regular files, unreadable files, and
    binary/non-UTF-8 files are skipped with a warning instead of failing.
    """
    if not attachments:
        return "", [], []

    resolved_root = repo_root.resolve()
    applied: list[str] = []
    warnings: list[str] = []
    blocks: list[str] = []
    total_bytes = 0

    for raw_path in attachments:
        cleaned = raw_path.strip()
        if not cleaned:
            continue
        candidate = Path(cleaned)
        try:
            target = (
                candidate.resolve()
                if candidate.is_absolute()
                else (resolved_root / candidate).resolve()
            )
        except (OSError, ValueError) as exc:
            warnings.append(f"invalid attachment path {cleaned!r}: {redact(str(exc))}")
            continue

        if not target.is_relative_to(resolved_root):
            warnings.append(f"attachment rejected (outside workspace): {cleaned}")
            continue

        rel_posix = target.relative_to(resolved_root).as_posix()
        if not target.exists():
            warnings.append(f"attachment missing: {rel_posix}")
            continue
        if not target.is_file():
            warnings.append(f"attachment is not a regular file: {rel_posix}")
            continue

        remaining = _ATTACHMENT_MAX_TOTAL_BYTES - total_bytes
        if remaining <= 0:
            total_kb = _ATTACHMENT_MAX_TOTAL_BYTES // 1024
            warnings.append(
                f"attachment skipped (total {total_kb} KB limit reached): {rel_posix}"
            )
            continue

        try:
            with target.open("rb") as fh:
                raw = fh.read(_ATTACHMENT_MAX_FILE_BYTES + 1)
        except OSError as exc:
            warnings.append(f"attachment unreadable ({rel_posix}): {redact(str(exc))}")
            continue

        file_truncated = len(raw) > _ATTACHMENT_MAX_FILE_BYTES
        payload = raw[:_ATTACHMENT_MAX_FILE_BYTES] if file_truncated else raw
        total_truncated = False
        if len(payload) > remaining:
            payload = payload[:remaining]
            total_truncated = True

        if b"\x00" in payload:
            warnings.append(f"attachment skipped (binary/non-UTF-8): {rel_posix}")
            continue

        truncated = file_truncated or total_truncated
        text: str | None = None
        if truncated:
            for trim in range(4):
                trimmed = payload[: len(payload) - trim] if trim else payload
                try:
                    text = trimmed.decode("utf-8")
                    payload = trimmed
                    break
                except UnicodeDecodeError:
                    continue
        else:
            try:
                text = payload.decode("utf-8")
            except UnicodeDecodeError:
                text = None

        if text is None:
            warnings.append(f"attachment skipped (binary/non-UTF-8): {rel_posix}")
            continue

        total_bytes += len(payload)
        notes: list[str] = []
        if file_truncated:
            notes.append(f"truncated to {_ATTACHMENT_MAX_FILE_BYTES // 1024} KB")
            warnings.append(
                f"attachment truncated to {_ATTACHMENT_MAX_FILE_BYTES // 1024} KB: {rel_posix}"
            )
        elif total_truncated:
            total_kb = _ATTACHMENT_MAX_TOTAL_BYTES // 1024
            notes.append(f"truncated at {total_kb} KB total limit")
            warnings.append(
                f"attachment truncated at {total_kb} KB total limit: {rel_posix}"
            )

        header = f"--- Attachment: {rel_posix} ---"
        if notes:
            header = f"--- Attachment: {rel_posix} [{', '.join(notes)}] ---"
            text = f"{text}\n[truncated]"
        blocks.append(f"{header}\n{text}")
        applied.append(rel_posix)

    context_prefix = ("\n\n".join(blocks) + "\n\n") if blocks else ""
    return context_prefix, applied, warnings


def _session_summary(record: ChatSessionRecord) -> ChatSessionSummary:
    return ChatSessionSummary(
        session_id=str(record.session_id),
        name=record.name,
        scope=record.scope,
        status=record.status,
        model=record.model,
        turns_completed=record.turns_completed,
        tokens_consumed=record.tokens_consumed,
        created_at=record.created_at.isoformat() if record.created_at is not None else None,
    )


def _serialize_ledger_event(event: Any) -> dict[str, Any]:
    event_type = getattr(event, "event_type", "")
    event_type_str = str(getattr(event_type, "value", event_type))
    recorded_at = getattr(event, "recorded_at", None)
    recorded_str = (
        recorded_at.isoformat()
        if recorded_at is not None and hasattr(recorded_at, "isoformat")
        else str(recorded_at)
    )
    return {
        "type": "ledger.event",
        "sequence_id": getattr(event, "sequence_id", None),
        "state_version": getattr(event, "state_version", None),
        "correlation_id": str(getattr(event, "correlation_id", "")),
        "event_type": event_type_str,
        "agent_role": getattr(event, "agent_role", None),
        "recorded_at": recorded_str,
        "payload": dict(getattr(event, "payload", None) or {}),
    }


def _scan_workspace_files(
    repo_root: Path,
    query: str,
    limit: int,
    max_visited: int = 10_000,
) -> WorkspaceFilesResponse:
    """List files/dirs inside ``repo_root`` skipping noisy build/VCS dirs."""
    resolved_root = repo_root.resolve()
    needle = query.strip().lower()
    entries: list[WorkspaceFileEntry] = []
    truncated = False
    visited = 0

    for current_dir, dirnames, filenames in os.walk(resolved_root):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
        rel_dir = Path(current_dir).resolve()
        if not rel_dir.is_relative_to(resolved_root):
            dirnames[:] = []
            continue

        for name in dirnames:
            visited += 1
            if visited > max_visited:
                return WorkspaceFilesResponse(
                    root=str(resolved_root),
                    query=query,
                    entries=entries,
                    truncated=True,
                )
            full = (rel_dir / name).resolve()
            if not full.is_relative_to(resolved_root):
                continue
            rel_posix = full.relative_to(resolved_root).as_posix()
            if needle and needle not in rel_posix.lower():
                continue
            entries.append(WorkspaceFileEntry(path=rel_posix, is_dir=True, size_bytes=0))
            if len(entries) >= limit:
                truncated = True
                return WorkspaceFilesResponse(
                    root=str(resolved_root),
                    query=query,
                    entries=entries,
                    truncated=truncated,
                )

        for name in sorted(filenames):
            visited += 1
            if visited > max_visited:
                return WorkspaceFilesResponse(
                    root=str(resolved_root),
                    query=query,
                    entries=entries,
                    truncated=True,
                )
            full = (rel_dir / name).resolve()
            if not full.is_relative_to(resolved_root):
                continue
            rel_posix = full.relative_to(resolved_root).as_posix()
            if needle and needle not in rel_posix.lower():
                continue
            try:
                size_bytes = full.stat().st_size
            except OSError:
                size_bytes = 0
            entries.append(WorkspaceFileEntry(path=rel_posix, is_dir=False, size_bytes=size_bytes))
            if len(entries) >= limit:
                truncated = True
                return WorkspaceFilesResponse(
                    root=str(resolved_root),
                    query=query,
                    entries=entries,
                    truncated=truncated,
                )

    return WorkspaceFilesResponse(
        root=str(resolved_root),
        query=query,
        entries=entries,
        truncated=truncated,
    )


def _discover_workspace_skills(repo_root: Path) -> list[SkillCatalogEntry]:
    """Scan common workspace skill directories for SKILL.md manifests."""
    found: list[SkillCatalogEntry] = []
    for rel in (Path(".claude") / "skills", Path("skills")):
        base = (repo_root / rel).resolve()
        if not base.is_dir() or not base.is_relative_to(repo_root.resolve()):
            continue
        for child in sorted(base.iterdir()):
            if not child.is_dir():
                continue
            skill_md = child / "SKILL.md"
            if not skill_md.is_file():
                continue
            description = ""
            try:
                text = skill_md.read_text(encoding="utf-8", errors="replace")
                for line in text.splitlines():
                    stripped = line.strip()
                    if stripped.startswith("description:"):
                        description = stripped.split(":", 1)[1].strip().strip("\"'")
                        break
            except OSError:
                description = ""
            found.append(
                SkillCatalogEntry(
                    name=child.name,
                    description=description,
                    source=str(rel.as_posix()),
                )
            )
    return found


def _extract_ws_bearer_token(websocket: Any) -> str:
    auth_header = websocket.headers.get("authorization")
    if isinstance(auth_header, str) and auth_header.startswith("Bearer "):
        return auth_header[7:]
    query_token = websocket.query_params.get("token")
    if isinstance(query_token, str):
        return query_token
    return ""


def _parse_session_uuid(value: str) -> uuid.UUID:
    from fastapi import HTTPException

    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="invalid session id") from exc


def _refresh_runtime_settings(runtime: Any) -> None:
    """Reload ``runtime.settings`` from environment/dotenv after a persisted mutation."""
    from paa.config import get_settings

    try:
        runtime.settings = get_settings()
    except Exception as exc:
        log.warning("control_plane.settings_refresh_failed", error=redact(str(exc)))


def _build_chat_service(runtime: Any) -> ChatService:
    from fastapi import HTTPException

    try:
        return ChatService.from_runtime(runtime)
    except PaaError as exc:
        raise HTTPException(status_code=503, detail=redact(str(exc))) from exc


def create_control_plane_router(
    app_state_getter: Callable[[], Any],
    auth_dependency: Any,
) -> Any:
    """Create the FastAPI ``APIRouter`` for control-plane REST & WS endpoints.

    ``app_state_getter`` returns the active :class:`~paa.runtime.Runtime`
    (or compatible stub), and ``auth_dependency`` is the FastAPI ``Depends(...)``
    object enforcing bearer auth on REST routes.
    """
    from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect
    from fastapi.responses import StreamingResponse

    router = APIRouter()
    auth_deps = [auth_dependency]
    session_locks: dict[str, asyncio.Lock] = {}
    session_turns_store: dict[str, list[dict[str, Any]]] = {}

    def _get_session_lock(session_id: str) -> asyncio.Lock:
        lock = session_locks.get(session_id)
        if lock is None:
            if len(session_locks) > 256:
                stale = [k for k, v in session_locks.items() if not v.locked()]
                for k in stale:
                    session_locks.pop(k, None)
            lock = asyncio.Lock()
            session_locks[session_id] = lock
        return lock

    # -- status & dashboard -----------------------------------------------

    @router.get(
        "/control-plane/status",
        response_model=ControlPlaneStatusResponse,
        dependencies=auth_deps,
    )
    async def control_plane_status() -> ControlPlaneStatusResponse:
        runtime = app_state_getter()
        repo_root = _resolve_repo_root(runtime)
        git_branch = await _detect_git_branch(repo_root)
        active_provider, active_model = _split_model_and_provider(runtime)
        settings = runtime.settings
        token_limit = int(
            getattr(settings.chat, "token_budget", None)
            or getattr(settings.context, "token_ceiling", 1500)
        )
        open_tasks = await list_open_tasks(runtime.ledger, limit=500)
        open_gates = await list_open_gates(runtime.ledger, limit=500)
        policy_mode = getattr(settings.policy, "mode", None)
        policy_str = str(getattr(policy_mode, "value", policy_mode))
        return ControlPlaneStatusResponse(
            app_name="PAA OS",
            version=__version__,
            connection_status="connected",
            project_name=repo_root.name or str(repo_root),
            repo_root=str(repo_root),
            git_branch=git_branch,
            active_model=active_model,
            active_provider=active_provider,
            active_agent="news_ai",
            permission_policy=policy_str,
            context_tokens_used=0,
            context_tokens_limit=token_limit,
            pending_gates_count=len(open_gates),
            active_tasks_count=len(open_tasks),
        )

    @router.get(
        "/control-plane/dashboard",
        response_model=DashboardSummaryResponse,
        dependencies=auth_deps,
    )
    async def control_plane_dashboard(
        include_terminal: bool = False,
        limit: int = Query(default=100, ge=1, le=500),
    ) -> DashboardSummaryResponse:
        runtime = app_state_getter()
        items = await list_inbox_items(
            runtime.ledger, include_terminal=include_terminal, limit=limit
        )
        open_gates = await list_open_gates(runtime.ledger, limit=500)
        gates_by_task: dict[str, list[dict[str, Any]]] = {}
        for gate in open_gates:
            gates_by_task.setdefault(gate.correlation_id, []).append(
                {
                    "role": gate.role,
                    "question": gate.question,
                    "asked_at": gate.asked_at.isoformat(),
                    "age_seconds": gate.age_seconds,
                }
            )

        tasks: list[DashboardTaskEntry] = []
        active_count = 0
        for item in items:
            cid = uuid.UUID(item.correlation_id)
            phase_str = item.status
            try:
                proj = await project_task(runtime.ledger, cid)
                phase_str = proj.phase.value
            except Exception as exc:
                log.debug(
                    "control_plane.dashboard_project_failed",
                    correlation_id=item.correlation_id,
                    error=redact(str(exc)),
                )
                phase_str = item.status
            sub_agent_count = 0
            try:
                hier = await project_task_hierarchy_from_ledger(runtime.ledger, cid)
                if hier is not None:
                    sub_agent_count = hier.child_count + hier.segment_count
            except Exception as exc:
                log.debug(
                    "control_plane.dashboard_hierarchy_failed",
                    correlation_id=item.correlation_id,
                    error=redact(str(exc)),
                )
                sub_agent_count = 0
            pending_questions = list(gates_by_task.get(item.correlation_id, []))
            for question in item.open_questions:
                pending_questions.append({"role": item.active_role, "question": question})
            if not item.is_terminal:
                active_count += 1
            tasks.append(
                DashboardTaskEntry(
                    task_id=item.correlation_id,
                    goal=item.goal,
                    phase=phase_str,
                    status=item.status,
                    sub_agent_count=sub_agent_count,
                    pending_questions=pending_questions,
                    updated_at=item.updated_at,
                )
            )
        return DashboardSummaryResponse(
            tasks=tasks,
            total_tasks=len(tasks),
            active_tasks_count=active_count,
            pending_gates_count=len(open_gates),
        )

    # -- chat sessions & turns --------------------------------------------

    @router.get(
        "/chat/sessions",
        response_model=list[ChatSessionSummary],
        dependencies=auth_deps,
    )
    async def list_chat_sessions(
        limit: int = Query(default=100, ge=1, le=500),
    ) -> list[ChatSessionSummary]:
        runtime = app_state_getter()
        from paa.chat.session import list_sessions

        records = await list_sessions(runtime.ledger, limit=limit)
        return [_session_summary(rec) for rec in records]

    @router.post(
        "/chat/sessions",
        response_model=ChatSessionSummary,
        status_code=201,
        dependencies=auth_deps,
    )
    async def create_chat_session(
        body: ChatSessionCreateRequest | None = None,
    ) -> ChatSessionSummary:
        runtime = app_state_getter()
        svc = _build_chat_service(runtime)
        req = body if body is not None else ChatSessionCreateRequest()
        try:
            session_id = await svc.create_session(scope=req.scope, name=req.name)
            record = await svc.resume_session(session_id)
        except PaaError as exc:
            raise HTTPException(status_code=422, detail=redact(str(exc))) from exc
        return _session_summary(record)

    @router.get(
        "/chat/sessions/{session_id}",
        response_model=ChatSessionDetailResponse,
        dependencies=auth_deps,
    )
    async def get_chat_session(session_id: str) -> ChatSessionDetailResponse:
        runtime = app_state_getter()
        sid = _parse_session_uuid(session_id)
        from paa.chat.session import session_record

        record = await session_record(runtime.ledger, sid)
        if record is None:
            raise HTTPException(status_code=404, detail="no such chat session")
        events = await runtime.ledger.read_correlation(sid)
        transcript = [
            ChatTranscriptEntry(
                sequence_id=ev.sequence_id,
                event_type=ev.event_type.value,
                role=ev.agent_role,
                recorded_at=ev.recorded_at.isoformat(),
                payload=dict(ev.payload),
            )
            for ev in events
        ]
        return ChatSessionDetailResponse(session=_session_summary(record), events=transcript)

    @router.post(
        "/chat/sessions/{session_id}/turns",
        response_model=SendTurnResponse,
        dependencies=auth_deps,
    )
    async def run_chat_turn(session_id: str, body: SendTurnRequest) -> SendTurnResponse:
        runtime = app_state_getter()
        sid = _parse_session_uuid(session_id)
        from paa.chat.session import session_record

        if await session_record(runtime.ledger, sid) is None:
            raise HTTPException(status_code=404, detail="no such chat session")
        svc = _build_chat_service(runtime)
        repo_root = _resolve_repo_root(runtime)
        context_prefix, applied, warnings = await asyncio.to_thread(
            _resolve_turn_attachments, repo_root, body.attachments
        )
        prompt = f"{context_prefix}{body.message}" if context_prefix else body.message
        lock = _get_session_lock(str(sid))
        started = time.perf_counter()
        async with lock:
            try:
                result = await svc.send(sid, prompt)
            except SessionNotFoundError as exc:
                raise HTTPException(status_code=404, detail="no such chat session") from exc
            except PaaError as exc:
                raise HTTPException(status_code=422, detail=redact(str(exc))) from exc
        duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
        turns_bucket = session_turns_store.setdefault(str(sid), [])
        turns_bucket.append({"role": "user", "content": body.message})
        turns_bucket.append(
            {
                "role": "assistant",
                "content": result.reply or "",
                "status": result.status,
                "error": result.error,
            }
        )
        return SendTurnResponse(
            session_id=str(sid),
            turn_id=result.turn_id,
            status=result.status,
            reply=result.reply,
            error=result.error,
            tokens_consumed=result.tokens_consumed,
            bundle_tokens=result.bundle_tokens,
            token_ceiling=result.token_ceiling,
            session_name=result.session_name,
            duration_ms=duration_ms,
            attachments_applied=applied,
            attachment_warnings=warnings,
        )

    @router.post(
        "/chat/sessions/{session_id}/turns/stream",
        dependencies=auth_deps,
    )
    async def stream_chat_turn(session_id: str, body: SendTurnRequest) -> StreamingResponse:
        runtime = app_state_getter()
        sid = _parse_session_uuid(session_id)
        from paa.chat.session import session_record

        if await session_record(runtime.ledger, sid) is None:
            raise HTTPException(status_code=404, detail="no such chat session")
        svc = _build_chat_service(runtime)
        repo_root = _resolve_repo_root(runtime)
        lock = _get_session_lock(str(sid))

        async def _event_stream() -> AsyncIterator[str]:
            started = time.perf_counter()
            context_prefix, applied, warnings = await asyncio.to_thread(
                _resolve_turn_attachments, repo_root, body.attachments
            )
            prompt = f"{context_prefix}{body.message}" if context_prefix else body.message
            yield _ndjson_line(
                {
                    "type": "turn.started",
                    "session_id": str(sid),
                    "attachments_applied": applied,
                    "attachment_warnings": warnings,
                }
            )
            yield _ndjson_line(
                {
                    "type": "turn.state",
                    "state": "thinking",
                    "detail": "Processing turn...",
                }
            )
            async with lock:
                try:
                    result = await svc.send(sid, prompt)
                except Exception as exc:
                    duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
                    yield _ndjson_line(
                        {
                            "type": "turn.error",
                            "error": redact(str(exc)),
                            "duration_ms": duration_ms,
                        }
                    )
                    return

            reply = result.reply or ""
            for idx in range(0, len(reply), _STREAM_CHUNK_CHARS):
                yield _ndjson_line(
                    {
                        "type": "turn.delta",
                        "delta": reply[idx : idx + _STREAM_CHUNK_CHARS],
                    }
                )
            duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
            yield _ndjson_line(
                {
                    "type": "turn.completed",
                    "session_id": str(sid),
                    "reply": reply,
                    "duration_ms": duration_ms,
                    "attachments_applied": applied,
                    "attachment_warnings": warnings,
                }
            )

        return StreamingResponse(_event_stream(), media_type="application/x-ndjson")

    # -- cli dispatch -----------------------------------------------------

    @router.post(
        "/cli/dispatch",
        response_model=CliDispatchResponse,
        dependencies=auth_deps,
    )
    async def cli_dispatch(body: CliDispatchRequest) -> CliDispatchResponse:
        error = _validate_cli_argv(body.argv)
        if error is not None:
            raise HTTPException(status_code=400, detail=error)

        runtime = app_state_getter()
        repo_root = _resolve_repo_root(runtime)
        timeout = min(max(float(body.timeout_seconds), 0.1), 60.0)
        start = time.monotonic()
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "paa.cli.main",
            *body.argv,
            cwd=str(repo_root),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                proc.communicate(), timeout=timeout
            )
        except TimeoutError as exc:
            proc.kill()
            await proc.communicate()
            raise HTTPException(
                status_code=504, detail=f"cli command timed out after {timeout:.1f}s"
            ) from exc
        duration_ms = round((time.monotonic() - start) * 1000.0, 2)
        stdout_text, out_trunc = _decode_bounded(stdout_bytes)
        stderr_text, err_trunc = _decode_bounded(stderr_bytes)
        return CliDispatchResponse(
            argv=list(body.argv),
            exit_code=int(proc.returncode or 0),
            stdout=stdout_text,
            stderr=stderr_text,
            duration_ms=duration_ms,
            truncated=out_trunc or err_trunc,
        )

    # -- workspace files & skills catalog ---------------------------------

    @router.get(
        "/workspace/files",
        response_model=WorkspaceFilesResponse,
        dependencies=auth_deps,
    )
    async def workspace_files(
        q: str = "",
        limit: int = Query(default=50, ge=1, le=200),
    ) -> WorkspaceFilesResponse:
        runtime = app_state_getter()
        repo_root = _resolve_repo_root(runtime)
        clamped = max(1, min(limit, 200))
        return await asyncio.to_thread(_scan_workspace_files, repo_root, q, clamped)

    @router.get(
        "/skills/catalog",
        response_model=SkillsCatalogResponse,
        dependencies=auth_deps,
    )
    async def skills_catalog() -> SkillsCatalogResponse:
        runtime = app_state_getter()
        by_name: dict[str, SkillCatalogEntry] = {}

        try:
            from paa.skills.registry import SkillRegistry

            active = await SkillRegistry(runtime.db).list_active()
            for contract in active:
                by_name[contract.skill_name] = SkillCatalogEntry(
                    name=contract.skill_name,
                    description=contract.description,
                    source=contract.provider,
                )
        except Exception as exc:
            log.warning("control_plane.skills_registry_unavailable", error=redact(str(exc)))

        repo_root = _resolve_repo_root(runtime)
        for entry in await asyncio.to_thread(_discover_workspace_skills, repo_root):
            by_name.setdefault(entry.name, entry)

        return SkillsCatalogResponse(skills=sorted(by_name.values(), key=lambda s: s.name))


    # -- settings studio routes -------------------------------------------

    @router.get(
        "/settings/schema",
        response_model=SettingsSchemaResponse,
        dependencies=auth_deps,
    )
    async def settings_schema() -> SettingsSchemaResponse:
        runtime = app_state_getter()
        return await asyncio.to_thread(get_settings_schema, settings=runtime.settings)

    @router.post(
        "/settings/preview",
        response_model=SettingsPatchPreviewResponse,
        dependencies=auth_deps,
    )
    async def settings_preview(body: SettingsPatchRequest) -> SettingsPatchPreviewResponse:
        runtime = app_state_getter()
        return preview_settings_patch(body.updates, settings=runtime.settings)

    @router.patch(
        "/settings",
        response_model=SettingsPatchApplyResponse,
        dependencies=auth_deps,
    )
    async def settings_apply(body: SettingsPatchRequest) -> SettingsPatchApplyResponse:
        runtime = app_state_getter()
        if not body.persist:
            patched, response = build_patched_settings(body.updates, settings=runtime.settings)
            if not response.errors and response.applied:
                try:
                    runtime.settings = patched
                except Exception as exc:
                    log.warning("control_plane.settings_apply_failed", error=redact(str(exc)))
            return response
        result = await asyncio.to_thread(
            apply_settings_patch,
            body.updates,
            settings=runtime.settings,
            persist=True,
        )
        if not result.errors and result.persisted:
            _refresh_runtime_settings(runtime)
        return result

    @router.delete(
        "/settings/{field_name}",
        response_model=SettingsResetResponse,
        dependencies=auth_deps,
    )
    async def settings_reset(field_name: str) -> SettingsResetResponse:
        runtime = app_state_getter()
        try:
            removed = await asyncio.to_thread(reset_setting_key, field_name)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _refresh_runtime_settings(runtime)
        return SettingsResetResponse(field_name=field_name, reset=removed)

    # -- provider CRUD & live model discovery routes ----------------------

    @router.get(
        "/providers",
        response_model=ProvidersCatalogResponse,
        dependencies=auth_deps,
    )
    async def providers_catalog(probe_local: bool = False) -> ProvidersCatalogResponse:
        runtime = app_state_getter()
        return await asyncio.to_thread(
            list_providers_and_models,
            settings=runtime.settings,
            probe_local=probe_local,
        )

    @router.post(
        "/providers",
        response_model=ProviderSummary,
        dependencies=auth_deps,
    )
    async def providers_upsert(body: ProviderUpsertRequest) -> ProviderSummary:
        runtime = app_state_getter()
        try:
            summary = await asyncio.to_thread(
                upsert_provider, body, settings=runtime.settings
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _refresh_runtime_settings(runtime)
        return summary

    @router.delete(
        "/providers/{provider_id}",
        response_model=ProviderRemoveResponse,
        dependencies=auth_deps,
    )
    async def providers_remove(provider_id: str) -> ProviderRemoveResponse:
        runtime = app_state_getter()
        try:
            removed = await asyncio.to_thread(
                remove_provider, provider_id, settings=runtime.settings
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _refresh_runtime_settings(runtime)
        return ProviderRemoveResponse(provider_id=provider_id, removed=removed)

    @router.post(
        "/providers/{provider_id}/probe",
        response_model=ProviderProbeResponse,
        dependencies=auth_deps,
    )
    async def providers_probe(provider_id: str) -> ProviderProbeResponse:
        runtime = app_state_getter()
        return await probe_provider(provider_id, settings=runtime.settings)

    @router.post(
        "/providers/select-model",
        response_model=SelectModelResponse,
        dependencies=auth_deps,
    )
    async def providers_select_model(body: SelectModelRequest) -> SelectModelResponse:
        runtime = app_state_getter()
        try:
            selected = await asyncio.to_thread(
                select_active_model, body, settings=runtime.settings
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _refresh_runtime_settings(runtime)
        return selected

    # -- git diff & file revert routes ------------------------------------

    @router.get(
        "/git/diff",
        response_model=GitDiffSnapshot,
        dependencies=auth_deps,
    )
    async def git_diff(
        scope: Literal["all", "unstaged", "staged", "last_turn"] = "all",
        base_branch: str | None = None,
    ) -> GitDiffSnapshot:
        runtime = app_state_getter()
        repo_root = _resolve_repo_root(runtime)
        try:
            return await asyncio.to_thread(
                collect_git_diff,
                repo_root,
                scope=scope,
                base_branch=base_branch,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post(
        "/git/revert-file",
        response_model=GitRevertFileResponse,
        dependencies=auth_deps,
    )
    async def git_revert_file(body: GitRevertFileRequest) -> GitRevertFileResponse:
        runtime = app_state_getter()
        repo_root = _resolve_repo_root(runtime)
        try:
            return await asyncio.to_thread(revert_git_file, repo_root, body.path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # -- monitoring summary & session compaction -------------------------

    @router.post(
        "/chat/sessions/{session_id}/compact",
        dependencies=auth_deps,
    )
    async def compact_chat_session(
        session_id: str,
        body: CompactSessionRequest | None = None,
    ) -> dict[str, Any]:
        runtime = app_state_getter()
        sid = _parse_session_uuid(session_id)
        from paa.chat.session import session_record

        if await session_record(runtime.ledger, sid) is None:
            raise HTTPException(status_code=404, detail="no such chat session")

        keep_recent = body.keep_recent if body is not None else 4
        key = str(sid)
        lock = _get_session_lock(key)
        async with lock:
            turns = session_turns_store.get(key)
            if turns is None:
                events = await runtime.ledger.read_correlation(sid)
                hydrated: list[dict[str, Any]] = []
                for ev in events:
                    ev_type = str(getattr(ev.event_type, "value", ev.event_type))
                    if ev_type not in (
                        "CHAT_TURN_PROPOSED",
                        "CHAT_TURN_COMPLETED",
                        "CHAT_TURN_FAILED",
                    ):
                        continue
                    payload = dict(ev.payload or {})
                    default_role = "user" if ev_type == "CHAT_TURN_PROPOSED" else "assistant"
                    role = str(ev.agent_role or default_role)
                    content = str(
                        payload.get("content")
                        or payload.get("preview")
                        or payload.get("reason")
                        or ev_type
                    )
                    hydrated.append(
                        {
                            "role": role,
                            "content": content,
                            "event_type": ev_type,
                            "recorded_at": ev.recorded_at.isoformat(),
                        }
                    )
                turns = hydrated
            result = compact_session_turns(turns, keep_recent=keep_recent)
            session_turns_store[key] = result["turns"]
        return result

    @router.get(
        "/monitoring/summary",
        dependencies=auth_deps,
    )
    async def monitoring_summary(
        session_id: str | None = None,
    ) -> dict[str, Any]:
        runtime = app_state_getter()
        repo_root = _resolve_repo_root(runtime)
        _, active_model = _split_model_and_provider(runtime)
        settings = runtime.settings
        context_limit = int(
            getattr(settings.chat, "token_budget", None)
            or getattr(settings.context, "token_ceiling", 128_000)
        )
        cost_cfg = getattr(settings, "cost", None)
        prompt_price = float(getattr(cost_cfg, "prompt_usd_per_mtok", 0.0) or 0.0)
        completion_price = float(getattr(cost_cfg, "completion_usd_per_mtok", 0.0) or 0.0)

        agents: list[dict[str, Any]] = []
        error_count = 0
        try:
            items = await list_inbox_items(runtime.ledger, include_terminal=True, limit=50)
            open_gates = await list_open_gates(runtime.ledger, limit=500)
            gates_by_task: dict[str, list[dict[str, Any]]] = {}
            for gate in open_gates:
                gates_by_task.setdefault(gate.correlation_id, []).append(
                    {
                        "role": gate.role,
                        "question": gate.question,
                        "asked_at": gate.asked_at.isoformat(),
                        "age_seconds": gate.age_seconds,
                    }
                )
            for item in items:
                status_upper = item.status.upper()
                if "FAIL" in status_upper or "ERROR" in status_upper:
                    error_count += 1
                agents.append(
                    {
                        "id": item.correlation_id,
                        "name": item.goal or item.active_role or item.correlation_id,
                        "status": item.status,
                        "task_id": item.correlation_id,
                        "updated_at": item.updated_at,
                        "pending_gates": gates_by_task.get(item.correlation_id, []),
                    }
                )
        except Exception as exc:
            log.debug("control_plane.monitoring_agents_failed", error=redact(str(exc)))

        events_after = getattr(runtime.ledger, "events_after", None)
        if callable(events_after):
            try:
                recent_events = await events_after(0)
                ev_errors = sum(
                    1
                    for ev in recent_events
                    if any(
                        kw in str(getattr(ev.event_type, "value", ev.event_type)).upper()
                        for kw in ("FAILED", "ERROR", "DENIED")
                    )
                )
                error_count = max(error_count, ev_errors)
            except Exception as exc:
                log.debug("control_plane.monitoring_errors_failed", error=redact(str(exc)))

        sessions_payload: dict[str, Any] = {}
        from paa.chat.session import list_sessions, session_record

        if session_id is not None:
            sid = _parse_session_uuid(session_id)
            key = str(sid)
            rec = await session_record(runtime.ledger, sid)
            turns = session_turns_store.get(key, [])
            if rec is not None or turns:
                sessions_payload[key] = {
                    "turns": turns,
                    "tokens_consumed": rec.tokens_consumed if rec is not None else 0,
                    "turns_completed": rec.turns_completed if rec is not None else len(turns),
                }
        else:
            for key, turns in session_turns_store.items():
                sessions_payload[key] = {"turns": turns}
            try:
                for rec in await list_sessions(runtime.ledger, limit=50):
                    key = str(rec.session_id)
                    existing = sessions_payload.get(key, {})
                    existing.setdefault("turns", [])
                    existing["tokens_consumed"] = rec.tokens_consumed
                    existing["turns_completed"] = rec.turns_completed
                    sessions_payload[key] = existing
            except Exception as exc:
                log.debug("control_plane.monitoring_sessions_failed", error=redact(str(exc)))

        return await asyncio.to_thread(
            build_monitoring_summary,
            repo_root,
            runtime.ledger,
            sessions_payload,
            active_model,
            context_limit,
            prompt_usd_per_mtok=prompt_price,
            completion_usd_per_mtok=completion_price,
            agents_override=agents,
            error_count_override=error_count,
        )

    # -- websocket control-plane stream -----------------------------------

    async def ws_control_plane(websocket: WebSocket) -> None:
        expected_token = getattr(websocket.app.state, "api_token", None)
        if not expected_token:
            await websocket.close(code=_WS_UNAUTHORIZED_CODE, reason="unauthorized")
            return
        supplied = _extract_ws_bearer_token(websocket)
        expected_bytes = str(expected_token).encode("utf-8")
        if not hmac.compare_digest(supplied.encode("utf-8"), expected_bytes):
            await websocket.close(code=_WS_UNAUTHORIZED_CODE, reason="unauthorized")
            return

        await websocket.accept()
        runtime = app_state_getter()
        ledger = runtime.ledger
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=_WS_QUEUE_MAXSIZE)
        last_sent_seq = 0
        dropped_count = 0

        def _enqueue(message: dict[str, Any]) -> None:
            nonlocal dropped_count
            if queue.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
                    dropped_count += 1
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(message)

        def _on_ledger_event(event: Any) -> None:
            _enqueue(_serialize_ledger_event(event))

        add_listener = getattr(ledger, "add_listener", None)
        remove_listener = getattr(ledger, "remove_listener", None)
        if callable(add_listener):
            add_listener(_on_ledger_event)

        async def _send_loop() -> None:
            nonlocal last_sent_seq, dropped_count
            while True:
                if dropped_count > 0:
                    gap = dropped_count
                    dropped_count = 0
                    await websocket.send_json({"type": "stream.gap", "dropped": gap})
                payload = await queue.get()
                seq = payload.get("sequence_id") if payload.get("type") == "ledger.event" else None
                if isinstance(seq, int) and seq <= last_sent_seq:
                    continue
                if isinstance(seq, int):
                    last_sent_seq = seq
                await websocket.send_json(payload)

        async def _recv_loop() -> None:
            while True:
                raw = await websocket.receive_text()
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if isinstance(data, dict) and data.get("type") == "ping":
                    _enqueue({"type": "pong"})

        sender_task: asyncio.Task[None] | None = None
        receiver_task: asyncio.Task[None] | None = None
        try:
            since_raw = websocket.query_params.get("since_seq")
            if since_raw is not None:
                try:
                    since_seq = int(since_raw)
                except ValueError:
                    since_seq = 0
                events_after = getattr(ledger, "events_after", None)
                if callable(events_after):
                    for event in await events_after(since_seq):
                        serialized = _serialize_ledger_event(event)
                        seq = serialized.get("sequence_id")
                        if isinstance(seq, int) and seq > last_sent_seq:
                            last_sent_seq = seq
                        await websocket.send_json(serialized)

            sender_task = asyncio.create_task(_send_loop())
            receiver_task = asyncio.create_task(_recv_loop())
            done, pending = await asyncio.wait(
                {sender_task, receiver_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for pending_task in pending:
                pending_task.cancel()
            for done_task in done:
                if done_task.cancelled():
                    continue
                exc = done_task.exception()
                if exc is not None and not isinstance(exc, WebSocketDisconnect):
                    raise exc
        except (WebSocketDisconnect, asyncio.CancelledError):
            pass
        finally:
            if callable(remove_listener):
                remove_listener(_on_ledger_event)
            to_cancel = [
                active_task
                for active_task in (sender_task, receiver_task)
                if active_task is not None and not active_task.done()
            ]
            for active_task in to_cancel:
                active_task.cancel()
            if to_cancel:
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.gather(*to_cancel, return_exceptions=True)

    ws_control_plane.__annotations__["websocket"] = WebSocket
    router.add_api_websocket_route("/ws/control-plane", ws_control_plane)

    return router
