"""Persistent ACP sessions and bounded transcript evidence bound to a lineage (#380).

Bridges one-shot :class:`~paa.acp.client.AcpClient` calls into durable,
multi-turn sessions bound to a thread/task ``correlation_id``:

- Persists bounded, redacted prompt and streamed ``session/update`` chunks as
  JSONL evidence under ``<home>/threads/acp_transcripts/<correlation_id>/``.
- Tracks active session and agent role (e.g. ``planner``, ``coder``,
  ``reviewer``) per lineage under ``<home>/threads/acp_sessions/<correlation_id>.json``
  so chat or thread verbs can attach, message, switch roles, and query
  retained transcripts without losing correlation identity.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from paa.models.base import redact

__all__ = [
    "AcpSessionBinding",
    "AcpSessionClient",
    "AcpTranscriptEntry",
    "AcpTranscriptEvidenceStore",
    "AcpTurnEvidence",
    "PersistentAcpSession",
]

_DEFAULT_MAX_CHUNK_CHARS = 2_000
_DEFAULT_MAX_TURN_CHARS = 32_000


_SAFE_CORRELATION_ID = re.compile(r"^[A-Za-z0-9_-]+$")


def _correlation_dir(correlation_id: str | uuid.UUID) -> str:
    """The on-disk id of a lineage: one bare path segment, never a path.

    ``correlation_id`` is typed ``str | UUID`` and lands in a filesystem path, so a
    ``str`` holding ``../..`` would file one lineage's evidence under another
    directory, outside ``<home>/threads``. Refused, not sanitised: a sanitised id
    silently files the evidence under a name that is nobody's.
    """
    cid = str(correlation_id)
    if not _SAFE_CORRELATION_ID.fullmatch(cid):
        raise ValueError(f"correlation_id must be a bare id, not a path: {cid!r}")
    return cid


class AcpSessionClient(Protocol):
    """The slice of :class:`~paa.acp.client.AcpClient` a persistent session drives."""

    async def new_session(self, *, timeout_seconds: float = 10.0) -> str: ...

    async def load_session(
        self, session_id: str, *, timeout_seconds: float = 10.0
    ) -> str: ...

    async def prompt(
        self,
        session_id: str,
        text: str,
        *,
        on_update: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        timeout_seconds: float = 60.0,
    ) -> str: ...


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _extract_update_kind_and_text(params: dict[str, Any]) -> tuple[str, str]:
    """Extract a bounded, human-readable (kind, text) pair from an ACP update frame."""
    update = params.get("update")
    if isinstance(update, dict):
        kind = str(update.get("sessionUpdate") or update.get("type") or "update")
        content = update.get("content")
        if isinstance(content, dict) and isinstance(content.get("text"), str):
            return kind, content["text"]
        if isinstance(update.get("text"), str):
            return kind, update["text"]
        title = update.get("title") or update.get("name")
        status = update.get("status")
        if title or status:
            parts = [str(p) for p in (title, status) if p]
            return kind, " ".join(parts)
        return kind, json.dumps(update, sort_keys=True, default=str)
    return "update", json.dumps(params, sort_keys=True, default=str)


@dataclass(frozen=True)
class AcpTranscriptEntry:
    """One bounded, redacted line of ACP session evidence."""

    turn_index: int
    session_id: str
    role: str  # "user" | "agent" | "update"
    kind: str
    text: str
    sha256: str
    recorded_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "turn_index": self.turn_index,
            "session_id": self.session_id,
            "role": self.role,
            "kind": self.kind,
            "text": self.text,
            "sha256": self.sha256,
            "recorded_at": self.recorded_at,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> AcpTranscriptEntry:
        return cls(
            turn_index=int(raw["turn_index"]),
            session_id=str(raw["session_id"]),
            role=str(raw["role"]),
            kind=str(raw["kind"]),
            text=str(raw["text"]),
            sha256=str(raw["sha256"]),
            recorded_at=str(raw["recorded_at"]),
        )


@dataclass(frozen=True)
class AcpSessionBinding:
    """Persistent binding of an ACP session to a thread/task lineage."""

    session_id: str
    correlation_id: str
    harness: str
    role: str
    workspace: str
    created_at: str
    updated_at: str
    turn_count: int = 0
    active: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "correlation_id": self.correlation_id,
            "harness": self.harness,
            "role": self.role,
            "workspace": self.workspace,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "turn_count": self.turn_count,
            "active": self.active,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> AcpSessionBinding:
        return cls(
            session_id=str(raw["session_id"]),
            correlation_id=str(raw["correlation_id"]),
            harness=str(raw["harness"]),
            role=str(raw["role"]),
            workspace=str(raw["workspace"]),
            created_at=str(raw["created_at"]),
            updated_at=str(raw["updated_at"]),
            turn_count=int(raw.get("turn_count", 0)),
            active=bool(raw.get("active", True)),
        )


@dataclass(frozen=True)
class AcpTurnEvidence:
    """Summary of one multi-turn ACP prompt and its retained transcript evidence."""

    correlation_id: str
    session_id: str
    turn_index: int
    stop_reason: str
    entry_count: int
    transcript_sha256: str
    truncated: bool
    transcript_path: Path
    agent_text: str


class AcpTranscriptEvidenceStore:
    """Durable store for ACP session bindings and bounded JSONL transcripts."""

    def __init__(self, home: Path) -> None:
        self._home = Path(home)

    def _sessions_file(self, correlation_id: str | uuid.UUID) -> Path:
        cid = _correlation_dir(correlation_id)
        return self._home / "threads" / "acp_sessions" / f"{cid}.json"

    def transcript_path(self, correlation_id: str | uuid.UUID, session_id: str) -> Path:
        cid = _correlation_dir(correlation_id)
        safe_sid = "".join(c if c.isalnum() or c in ("-", "_", ".") else "_" for c in session_id)
        return self._home / "threads" / "acp_transcripts" / cid / f"{safe_sid}.jsonl"

    def list_sessions(self, correlation_id: str | uuid.UUID) -> list[AcpSessionBinding]:
        path = self._sessions_file(correlation_id)
        if not path.is_file():
            return []
        raw = json.loads(path.read_text(encoding="utf-8"))
        sessions = raw.get("sessions", []) if isinstance(raw, dict) else []
        return [AcpSessionBinding.from_dict(item) for item in sessions if isinstance(item, dict)]

    def _save_sessions(
        self, correlation_id: str | uuid.UUID, sessions: list[AcpSessionBinding]
    ) -> None:
        path = self._sessions_file(correlation_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema": "paa-acp-sessions/1",
            "correlation_id": str(correlation_id),
            "sessions": [s.to_dict() for s in sessions],
        }
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def bind_session(
        self,
        *,
        correlation_id: str | uuid.UUID,
        session_id: str,
        harness: str,
        role: str = "coder",
        workspace: Path | str = ".",
    ) -> AcpSessionBinding:
        """Bind or activate an ACP session on ``correlation_id``."""
        cid = str(correlation_id)
        now = _utc_now_iso()
        existing = self.list_sessions(cid)
        updated: list[AcpSessionBinding] = []
        bound: AcpSessionBinding | None = None
        for item in existing:
            if item.session_id == session_id:
                bound = AcpSessionBinding(
                    session_id=item.session_id,
                    correlation_id=cid,
                    harness=harness or item.harness,
                    role=role or item.role,
                    workspace=redact(str(workspace)),
                    created_at=item.created_at,
                    updated_at=now,
                    turn_count=item.turn_count,
                    active=True,
                )
                updated.append(bound)
            else:
                updated.append(
                    AcpSessionBinding(
                        session_id=item.session_id,
                        correlation_id=item.correlation_id,
                        harness=item.harness,
                        role=item.role,
                        workspace=item.workspace,
                        created_at=item.created_at,
                        updated_at=item.updated_at,
                        turn_count=item.turn_count,
                        active=False,
                    )
                )
        if bound is None:
            bound = AcpSessionBinding(
                session_id=session_id,
                correlation_id=cid,
                harness=harness,
                role=role,
                workspace=redact(str(workspace)),
                created_at=now,
                updated_at=now,
                turn_count=0,
                active=True,
            )
            updated.append(bound)
        self._save_sessions(cid, updated)
        return bound

    def active_session(self, correlation_id: str | uuid.UUID) -> AcpSessionBinding | None:
        for item in self.list_sessions(correlation_id):
            if item.active:
                return item
        return None

    def switch_active_role(
        self,
        correlation_id: str | uuid.UUID,
        role: str,
        *,
        session_id: str | None = None,
    ) -> AcpSessionBinding | None:
        """Activate the latest session matching ``role`` (or ``session_id``) on the lineage."""
        cid = str(correlation_id)
        sessions = self.list_sessions(cid)
        if not sessions:
            return None
        needle = role.strip().lower()
        target_idx: int | None = None
        for idx, item in enumerate(sessions):
            matches_sid = session_id is not None and item.session_id == session_id
            matches_role = session_id is None and item.role.strip().lower() == needle
            if matches_sid or matches_role:
                target_idx = idx
        if target_idx is None:
            return None
        now = _utc_now_iso()
        rebuilt: list[AcpSessionBinding] = []
        for idx, item in enumerate(sessions):
            rebuilt.append(
                AcpSessionBinding(
                    session_id=item.session_id,
                    correlation_id=item.correlation_id,
                    harness=item.harness,
                    role=item.role,
                    workspace=item.workspace,
                    created_at=item.created_at,
                    updated_at=now if idx == target_idx else item.updated_at,
                    turn_count=item.turn_count,
                    active=(idx == target_idx),
                )
            )
        self._save_sessions(cid, rebuilt)
        return rebuilt[target_idx]

    def record_turn(
        self,
        *,
        correlation_id: str | uuid.UUID,
        session_id: str,
        prompt_text: str,
        updates: list[dict[str, Any]],
        stop_reason: str,
        max_chunk_chars: int = _DEFAULT_MAX_CHUNK_CHARS,
        max_turn_chars: int = _DEFAULT_MAX_TURN_CHARS,
    ) -> AcpTurnEvidence:
        """Persist one prompt turn and its streamed updates as bounded JSONL evidence."""
        cid = str(correlation_id)
        sessions = self.list_sessions(cid)
        turn_index = 1
        updated_sessions: list[AcpSessionBinding] = []
        now = _utc_now_iso()
        for item in sessions:
            if item.session_id == session_id:
                turn_index = item.turn_count + 1
                updated_sessions.append(
                    AcpSessionBinding(
                        session_id=item.session_id,
                        correlation_id=item.correlation_id,
                        harness=item.harness,
                        role=item.role,
                        workspace=item.workspace,
                        created_at=item.created_at,
                        updated_at=now,
                        turn_count=turn_index,
                        active=item.active,
                    )
                )
            else:
                updated_sessions.append(item)
        if updated_sessions:
            self._save_sessions(cid, updated_sessions)

        entries: list[AcpTranscriptEntry] = []
        total_chars = 0
        truncated = False
        agent_chunks: list[str] = []

        def _append_entry(role: str, kind: str, raw_text: str) -> None:
            nonlocal total_chars, truncated
            clean = redact(raw_text)
            if len(clean) > max_chunk_chars:
                clean = clean[: max_chunk_chars - 1] + "…"
                truncated = True
            remaining = max_turn_chars - total_chars
            if remaining <= 0:
                truncated = True
                return
            if len(clean) > remaining:
                # ``max(1, ...)`` let a final 1-char entry overshoot the turn bound.
                clean = clean[: remaining - 1] + "…"
                truncated = True
            total_chars += len(clean)
            entries.append(
                AcpTranscriptEntry(
                    turn_index=turn_index,
                    session_id=session_id,
                    role=role,
                    kind=kind,
                    text=clean,
                    sha256=_sha256_text(clean),
                    recorded_at=_utc_now_iso(),
                )
            )

        _append_entry("user", "prompt", prompt_text)
        for frame in updates:
            kind, text = _extract_update_kind_and_text(frame)
            if kind == "agent_message_chunk":
                agent_chunks.append(redact(text))
                _append_entry("agent", kind, text)
            else:
                _append_entry("update", kind, text)
        _append_entry("update", "stop", stop_reason or "end_turn")

        tpath = self.transcript_path(cid, session_id)
        tpath.parent.mkdir(parents=True, exist_ok=True)
        with tpath.open("a", encoding="utf-8") as fh:
            for entry in entries:
                fh.write(json.dumps(entry.to_dict(), sort_keys=True) + "\n")

        digest = _sha256_text(tpath.read_text(encoding="utf-8"))
        return AcpTurnEvidence(
            correlation_id=cid,
            session_id=session_id,
            turn_index=turn_index,
            stop_reason=stop_reason,
            entry_count=len(entries),
            transcript_sha256=digest,
            truncated=truncated,
            transcript_path=tpath,
            agent_text="".join(agent_chunks),
        )

    def read_transcript(
        self,
        correlation_id: str | uuid.UUID,
        session_id: str | None = None,
        *,
        limit: int = 200,
    ) -> list[AcpTranscriptEntry]:
        """Read retained transcript entries for a session (or all sessions on the lineage)."""
        cid = str(correlation_id)
        paths: list[Path] = []
        if session_id is not None:
            p = self.transcript_path(cid, session_id)
            if p.is_file():
                paths.append(p)
        else:
            tdir = self._home / "threads" / "acp_transcripts" / _correlation_dir(cid)
            if tdir.is_dir():
                paths.extend(sorted(tdir.glob("*.jsonl")))

        out: list[AcpTranscriptEntry] = []
        for path in paths:
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                raw = json.loads(line)
                if isinstance(raw, dict):
                    out.append(AcpTranscriptEntry.from_dict(raw))
        return out[-limit:] if limit > 0 else out


class PersistentAcpSession:
    """Multi-turn ACP session bound to a lineage with automatic transcript retention."""

    def __init__(
        self,
        *,
        client: AcpSessionClient,
        store: AcpTranscriptEvidenceStore,
        correlation_id: str | uuid.UUID,
        harness: str,
        role: str = "coder",
        workspace: Path | str = ".",
        session_id: str | None = None,
    ) -> None:
        self._client = client
        self._store = store
        self._correlation_id = str(correlation_id)
        self._harness = harness
        self._role = role
        self._workspace = str(workspace)
        self._session_id = session_id

    @property
    def session_id(self) -> str | None:
        return self._session_id

    @property
    def correlation_id(self) -> str:
        return self._correlation_id

    async def open(self, *, timeout_seconds: float = 10.0) -> AcpSessionBinding:
        """Open a new ACP session or load an existing one and bind it to the lineage."""
        if self._session_id is not None:
            self._session_id = await self._client.load_session(
                self._session_id, timeout_seconds=timeout_seconds
            )
        else:
            self._session_id = await self._client.new_session(timeout_seconds=timeout_seconds)
        return self._store.bind_session(
            correlation_id=self._correlation_id,
            session_id=self._session_id,
            harness=self._harness,
            role=self._role,
            workspace=self._workspace,
        )

    async def send(
        self,
        text: str,
        *,
        on_update: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        timeout_seconds: float = 60.0,
    ) -> AcpTurnEvidence:
        """Send one prompt turn on the persistent session and retain transcript evidence."""
        if self._session_id is None:
            await self.open()
        assert self._session_id is not None
        captured: list[dict[str, Any]] = []

        async def _tee(frame: dict[str, Any]) -> None:
            captured.append(frame)
            if on_update is not None:
                await on_update(frame)

        stop_reason = await self._client.prompt(
            self._session_id,
            text,
            on_update=_tee,
            timeout_seconds=timeout_seconds,
        )
        return self._store.record_turn(
            correlation_id=self._correlation_id,
            session_id=self._session_id,
            prompt_text=text,
            updates=captured,
            stop_reason=stop_reason,
        )

    def transcript(self, *, limit: int = 200) -> list[AcpTranscriptEntry]:
        if self._session_id is None:
            return []
        return self._store.read_transcript(self._correlation_id, self._session_id, limit=limit)
