"""Monitoring summary and deterministic session compaction bridge.

Provides read-only monitoring snapshots (active agents/tasks, context usage,
honest cost floor via :class:`~paa.recorder.spend.CostEstimator`, changed git
file count, and recent error counts) plus deterministic, network-free turn
compaction via :class:`~paa.context.compaction.ContextCompactor`.
"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from paa.agents.budget import BudgetLedger
from paa.context.compaction import ContextCompactor
from paa.recorder.spend import CostEstimator

__all__ = [
    "CompactSessionRequest",
    "build_monitoring_summary",
    "compact_session_turns",
]

_GIT_TIMEOUT_SECONDS = 5.0
_CHARS_PER_TOKEN = 4
_DEFAULT_CONTEXT_LIMIT = 128_000
_SUMMARY_LINE_MAX_CHARS = 160
_TURN_SNIPPET_MAX_CHARS = 120
_FAILURE_KEYWORDS: tuple[str, ...] = ("FAILED", "ERROR", "DENIED")


class CompactSessionRequest(BaseModel):
    """Optional request payload for ``POST /chat/sessions/{id}/compact``."""

    keep_recent: int = Field(default=4, ge=0, le=100)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _count_changed_git_files(workspace_root: Path | str | None) -> int:
    """Return best-effort count of changed files from ``git status --porcelain``."""
    if workspace_root is None:
        return 0
    root = Path(workspace_root)
    if not root.is_dir():
        return 0
    git_bin = shutil.which("git")
    if git_bin is None:
        return 0
    try:
        proc = subprocess.run(  # noqa: S603
            [git_bin, "status", "--porcelain"],
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 0
    if proc.returncode != 0:
        return 0
    return sum(1 for line in proc.stdout.splitlines() if line.strip())


def _safe_non_neg_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _extract_turns(session_value: Any) -> list[dict[str, Any]]:
    if isinstance(session_value, list):
        return [item for item in session_value if isinstance(item, dict)]
    if isinstance(session_value, Mapping):
        turns = session_value.get("turns")
        if isinstance(turns, list):
            return [item for item in turns if isinstance(item, dict)]
        messages = session_value.get("messages")
        if isinstance(messages, list):
            return [item for item in messages if isinstance(item, dict)]
    return []


def _extract_session_tokens(session_value: Any) -> tuple[int | None, int | None]:
    if not isinstance(session_value, Mapping):
        return None, None
    in_tok = _safe_non_neg_int(session_value.get("input_tokens"))
    if in_tok is None:
        in_tok = _safe_non_neg_int(session_value.get("prompt_tokens"))
    out_tok = _safe_non_neg_int(session_value.get("output_tokens"))
    if out_tok is None:
        out_tok = _safe_non_neg_int(session_value.get("completion_tokens"))
    return in_tok, out_tok


def _normalize_agent_entry(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, Mapping):
        task_id = str(raw.get("task_id") or raw.get("correlation_id") or raw.get("id") or "")
        entry_id = str(raw.get("id") or task_id)
        name = str(raw.get("name") or raw.get("role") or raw.get("goal") or entry_id or "agent")
        status = str(raw.get("status") or raw.get("phase") or "unknown")
        updated_raw = raw.get("updated_at")
        updated_at = (
            updated_raw.isoformat()
            if updated_raw is not None and hasattr(updated_raw, "isoformat")
            else (str(updated_raw) if updated_raw is not None else None)
        )
        pending_gates = raw.get("pending_gates")
        if isinstance(pending_gates, list):
            gates_list = [
                dict(g) if isinstance(g, Mapping) else {"detail": str(g)}
                for g in pending_gates
            ]
        elif isinstance(pending_gates, int) and not isinstance(pending_gates, bool):
            gates_list = []
        else:
            gates_list = []
        return {
            "id": entry_id,
            "name": name,
            "status": status,
            "task_id": task_id,
            "updated_at": updated_at,
            "pending_gates": gates_list,
        }
    return None


def _extract_agents_from_store(ledger_store: Any) -> list[dict[str, Any]]:
    if ledger_store is None:
        return []
    candidate: Any = None
    if isinstance(ledger_store, Mapping):
        candidate = ledger_store.get("agents") or ledger_store.get("tasks")
    else:
        candidate = getattr(ledger_store, "agents", None)
        if candidate is None:
            candidate = getattr(ledger_store, "tasks", None)
    if not isinstance(candidate, list):
        return []
    result: list[dict[str, Any]] = []
    for item in candidate:
        norm = _normalize_agent_entry(item)
        if norm is not None:
            result.append(norm)
    return result


def _is_failure_event(raw: Any) -> bool:
    if isinstance(raw, Mapping):
        ev_type = str(raw.get("event_type") or raw.get("status") or "").upper()
    else:
        ev_type_obj = getattr(raw, "event_type", getattr(raw, "status", ""))
        ev_type = str(getattr(ev_type_obj, "value", ev_type_obj)).upper()
    return any(keyword in ev_type for keyword in _FAILURE_KEYWORDS)


def _count_errors_from_store(ledger_store: Any) -> int:
    if ledger_store is None:
        return 0
    if isinstance(ledger_store, Mapping):
        explicit = _safe_non_neg_int(ledger_store.get("error_count"))
        if explicit is not None:
            return explicit
        events = ledger_store.get("events")
        if isinstance(events, list):
            return sum(1 for ev in events if _is_failure_event(ev))
        return 0
    explicit = _safe_non_neg_int(getattr(ledger_store, "error_count", None))
    if explicit is not None:
        return explicit
    events = getattr(ledger_store, "events", None)
    if isinstance(events, list):
        return sum(1 for ev in events if _is_failure_event(ev))
    return 0


def _normalize_process_entry(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, Mapping):
        return None
    pid_val = _safe_non_neg_int(raw.get("pid"))
    if pid_val is None:
        return None
    started_raw = raw.get("started_at")
    started_at = (
        started_raw.isoformat()
        if started_raw is not None and hasattr(started_raw, "isoformat")
        else (str(started_raw) if started_raw is not None else None)
    )
    return {
        "pid": pid_val,
        "command": str(raw.get("command") or ""),
        "status": str(raw.get("status") or "unknown"),
        "started_at": started_at,
    }


def _collect_context_and_cost(
    sessions_dict: Mapping[str, Any] | None,
    *,
    model_name: str | None,
    context_limit: int,
    prompt_usd_per_mtok: float,
    completion_usd_per_mtok: float,
    token_samples: list[tuple[int | None, int | None]] | None,
) -> tuple[dict[str, Any], dict[str, Any], int]:
    total_chars = 0
    total_turns = 0
    fallback_tokens = 0
    session_errors = 0

    estimator = CostEstimator(
        prompt_usd_per_mtok=prompt_usd_per_mtok,
        completion_usd_per_mtok=completion_usd_per_mtok,
    )
    total_input_tokens = 0
    total_output_tokens = 0

    if token_samples:
        for p_tok, c_tok in token_samples:
            estimator.record_usage(p_tok, c_tok)
            if p_tok is not None:
                total_input_tokens += p_tok
            if c_tok is not None:
                total_output_tokens += c_tok

    if sessions_dict:
        for session_value in sessions_dict.values():
            turns = _extract_turns(session_value)
            total_turns += len(turns)
            for turn in turns:
                content = turn.get("content")
                if isinstance(content, str):
                    total_chars += len(content)
                elif content is not None:
                    total_chars += len(str(content))
                status = str(turn.get("status") or "").upper()
                if status in ("FAILED", "ERROR") or bool(turn.get("error")):
                    session_errors += 1
                if not token_samples:
                    t_in, t_out = _extract_session_tokens(turn)
                    if t_in is not None or t_out is not None:
                        estimator.record_usage(t_in, t_out)
                        total_input_tokens += t_in or 0
                        total_output_tokens += t_out or 0

            if isinstance(session_value, Mapping):
                consumed = _safe_non_neg_int(session_value.get("tokens_consumed"))
                if consumed is not None:
                    fallback_tokens += consumed
                if not turns:
                    recorded_turns = _safe_non_neg_int(session_value.get("turn_count"))
                    if recorded_turns is None:
                        recorded_turns = _safe_non_neg_int(session_value.get("turns_completed"))
                    if recorded_turns is not None:
                        total_turns += recorded_turns
                status = str(session_value.get("status") or "").upper()
                if status in ("FAILED", "ERROR"):
                    session_errors += 1
                if not token_samples:
                    s_in, s_out = _extract_session_tokens(session_value)
                    if s_in is not None or s_out is not None:
                        estimator.record_usage(s_in, s_out)
                        total_input_tokens += s_in or 0
                        total_output_tokens += s_out or 0

    estimated_tokens = max(total_chars // _CHARS_PER_TOKEN, fallback_tokens)
    limit_tokens = max(1, int(context_limit) if context_limit > 0 else _DEFAULT_CONTEXT_LIMIT)
    utilization_pct = round(min(999.9, (estimated_tokens / limit_tokens) * 100.0), 2)

    context_summary: dict[str, Any] = {
        "estimated_tokens": estimated_tokens,
        "limit_tokens": limit_tokens,
        "utilization_pct": utilization_pct,
        "turn_count": total_turns,
        "compactable": total_turns > 4,
    }

    pricing_known = estimator.estimation_active
    estimated_usd: float | None = (
        estimator.estimated_usd if pricing_known and estimator.reported_samples > 0 else None
    )

    cost_summary: dict[str, Any] = {
        "currency": "USD",
        "pricing_known": pricing_known,
        "estimated_usd": estimated_usd,
        "input_tokens": total_input_tokens,
        "output_tokens": total_output_tokens,
        "reported_samples": estimator.reported_samples,
        "unreported_samples": estimator.unreported_samples,
        "model": model_name,
    }

    return context_summary, cost_summary, session_errors


def build_monitoring_summary(
    workspace_root: Path | str | None,
    ledger_store: Any,
    sessions_dict: Mapping[str, Any] | None,
    model_name: str | None = None,
    context_limit: int = _DEFAULT_CONTEXT_LIMIT,
    *,
    prompt_usd_per_mtok: float = 0.0,
    completion_usd_per_mtok: float = 0.0,
    agents_override: list[dict[str, Any]] | None = None,
    error_count_override: int | None = None,
    token_samples: list[tuple[int | None, int | None]] | None = None,
    processes: list[dict[str, Any]] | None = None,
    budget_ledger: BudgetLedger | None = None,
) -> dict[str, Any]:
    """Build a structured monitoring summary snapshot for the control plane.

    Cost honesty matches :class:`~paa.recorder.spend.CostEstimator`: when no
    positive pricing is configured or no provider usage samples were reported,
    ``cost.estimated_usd`` is ``None`` rather than a fabricated ``0.0``.
    """
    if agents_override is not None:
        agents = [
            norm for item in agents_override if (norm := _normalize_agent_entry(item)) is not None
        ]
    else:
        agents = _extract_agents_from_store(ledger_store)

    normalized_processes: list[dict[str, Any]] = []
    if processes:
        for proc in processes:
            norm_proc = _normalize_process_entry(proc)
            if norm_proc is not None:
                normalized_processes.append(norm_proc)

    context_summary, cost_summary, session_errors = _collect_context_and_cost(
        sessions_dict,
        model_name=model_name,
        context_limit=context_limit,
        prompt_usd_per_mtok=prompt_usd_per_mtok,
        completion_usd_per_mtok=completion_usd_per_mtok,
        token_samples=token_samples,
    )

    store_errors = (
        error_count_override
        if error_count_override is not None
        else _count_errors_from_store(ledger_store)
    )
    changed_files_count = _count_changed_git_files(workspace_root)

    summary: dict[str, Any] = {
        "agents": agents,
        "processes": normalized_processes,
        "context": context_summary,
        "cost": cost_summary,
        "changed_files_count": changed_files_count,
        "error_count": store_errors + session_errors,
        "generated_at": _now_iso(),
    }

    if budget_ledger is not None:
        summary["budget"] = {
            "remaining_steps": budget_ledger.remaining,
            "committed_steps": budget_ledger.committed,
            "unknown_usage": budget_ledger.unknown_usage,
        }

    return summary


def compact_session_turns(
    turns: list[dict[str, Any]],
    keep_recent: int = 4,
) -> dict[str, Any]:
    """Deterministically compact older conversation turns, keeping recent ones verbatim.

    Uses :class:`~paa.context.compaction.ContextCompactor` without any LLM or
    network calls so compaction is deterministic and replay-safe.
    """
    keep = max(0, int(keep_recent))
    original_turns = len(turns)
    if original_turns <= keep:
        return {
            "compacted": False,
            "original_turns": original_turns,
            "remaining_turns": original_turns,
            "saved_estimated_chars": 0,
            "summary": "",
            "turns": [dict(turn) for turn in turns],
        }

    older = turns[:-keep] if keep > 0 else list(turns)
    recent = [dict(turn) for turn in turns[-keep:]] if keep > 0 else []

    compactor = ContextCompactor(max_line_chars=_SUMMARY_LINE_MAX_CHARS)
    bullet_lines: list[str] = []
    old_chars = 0
    for turn in older:
        role = str(turn.get("role") or "unknown").strip() or "unknown"
        raw_content = turn.get("content")
        content = raw_content if isinstance(raw_content, str) else str(raw_content or "")
        old_chars += len(content)
        compacted_text = compactor.compact(content).replace("\n", " ").strip()
        if len(compacted_text) > _TURN_SNIPPET_MAX_CHARS:
            compacted_text = compacted_text[: _TURN_SNIPPET_MAX_CHARS - 3] + "..."
        bullet_lines.append(f"- {role}: {compacted_text}")

    header = f"[Compacted summary of {len(older)} earlier turns]"
    summary_text = "\n".join([header, *bullet_lines])
    saved_estimated_chars = max(0, old_chars - len(summary_text))

    summary_turn: dict[str, Any] = {
        "role": "system",
        "content": summary_text,
        "compacted": True,
        "compacted_turn_count": len(older),
    }
    remaining = [summary_turn, *recent]

    return {
        "compacted": True,
        "original_turns": original_turns,
        "remaining_turns": len(remaining),
        "saved_estimated_chars": saved_estimated_chars,
        "summary": summary_text,
        "turns": remaining,
    }
