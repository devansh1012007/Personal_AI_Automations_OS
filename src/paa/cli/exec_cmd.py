"""``paa exec`` — headless, non-interactive CLI execution mode.

Designed for CI pipelines, scripts, and automation:

* ``paa exec "<prompt>"`` runs a single headless turn and prints plain text
  (or structured JSONL events with ``--json``).
* ``paa exec resume <SESSION_ID> ["<prompt>"]`` continues an existing coder
  session transcript.
* When stdin is piped (``not sys.stdin.isatty()``), up to ``128 KB`` is read
  and either used as the prompt or prepended as ``<stdin>...</stdin>`` context.

Stable exit codes::

    EXIT_OK = 0
    EXIT_ERROR = 1
    EXIT_USAGE = 2
    EXIT_POLICY_DENIED = 3
    EXIT_TIMEOUT = 4
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
import os
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import typer

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_POLICY_DENIED = 3
EXIT_TIMEOUT = 4

MAX_STDIN_BYTES = 128 * 1024

__all__ = [
    "EXIT_ERROR",
    "EXIT_OK",
    "EXIT_POLICY_DENIED",
    "EXIT_TIMEOUT",
    "EXIT_USAGE",
    "MAX_STDIN_BYTES",
    "exec_app",
]


class _ExecDoorGroup(typer.core.TyperGroup):
    """Route ``paa exec "<prompt>" [flags]`` and ``paa exec --json`` to ``run``.

    Subcommands (``resume``, ``run``) and ``--help`` dispatch normally; any
    other invocation is treated as a one-shot ``run`` so callers do not have to
    spell ``paa exec run "..."``.
    """

    def parse_args(self, ctx: Any, args: list[str]) -> list[str]:
        if args and args[0] in ("-h", "--help"):
            return super().parse_args(ctx, args)
        if args and args[0] in self.commands:
            return super().parse_args(ctx, args)
        return super().parse_args(ctx, ["run", *args])


exec_app = typer.Typer(
    name="exec",
    help=(
        "Headless non-interactive execution for scripting and CI. "
        "Run `paa exec \"<prompt>\"` or `paa exec resume <SESSION_ID> [\"<prompt>\"]`."
    ),
    no_args_is_help=False,
    cls=_ExecDoorGroup,
)


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _elapsed_ms(started_monotonic: float) -> int:
    return max(0, int((time.monotonic() - started_monotonic) * 1000))


def _make_event(
    event: str,
    *,
    session_id: str,
    status: str,
    duration_ms: int,
    exit_code: int | None = None,
    result: dict[str, Any] | None = None,
    error: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "event": event,
        "event_id": str(uuid.uuid4()),
        "session_id": session_id,
        "timestamp": _utc_now_iso(),
        "status": status,
        "duration_ms": duration_ms,
    }
    if exit_code is not None:
        payload["exit_code"] = exit_code
    if result is not None:
        payload["result"] = result
    if error is not None:
        payload["error"] = error
    if extra:
        payload.update(extra)
    return payload


def _emit_jsonl(event: dict[str, Any]) -> None:
    typer.echo(json.dumps(event, ensure_ascii=False))


def _read_bounded_stdin() -> str:
    """Read piped stdin bounded to :data:`MAX_STDIN_BYTES` bytes."""
    if sys.stdin is None or sys.stdin.isatty():
        return ""
    raw = sys.stdin.read(MAX_STDIN_BYTES + 1)
    if not raw:
        return ""
    encoded = raw.encode("utf-8", errors="replace")
    if len(encoded) > MAX_STDIN_BYTES:
        raw = encoded[:MAX_STDIN_BYTES].decode("utf-8", errors="ignore")
    return raw.strip()


def _compose_prompt(positional: str | None, stdin_text: str) -> str:
    """Combine piped stdin context with an optional positional prompt."""
    prompt_text = (positional or "").strip()
    if stdin_text and prompt_text:
        return f"<stdin>\n{stdin_text}\n</stdin>\n\n{prompt_text}"
    if stdin_text:
        return stdin_text
    return prompt_text


def _write_output_atomic(path: Path, content: str) -> None:
    """Write ``content`` to ``path`` atomically via temp file + ``os.replace``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


def _validate_approval_mode(approval_mode: str) -> Any:
    """Validate ``--approval-mode`` against :class:`PermissionMode`."""
    from paa.coder.permissions import PermissionMode

    try:
        return PermissionMode(approval_mode.lower())
    except ValueError:
        allowed = ", ".join(m.value for m in PermissionMode)
        typer.echo(
            f"invalid --approval-mode {approval_mode!r}: expected one of {allowed}",
            err=True,
        )
        raise typer.Exit(EXIT_USAGE) from None


def _validate_timeout(timeout: float | None) -> None:
    """Validate ``--timeout`` as a positive, finite number of seconds."""
    if timeout is None:
        return
    if not math.isfinite(timeout) or timeout <= 0:
        typer.echo(
            f"invalid --timeout {timeout!r}: must be a positive, finite number of seconds",
            err=True,
        )
        raise typer.Exit(EXIT_USAGE)


async def _headless_deny(tool: str, arguments: dict[str, Any], reason: str) -> bool:
    """Non-interactive default for ``ask`` mode: deny without prompting."""
    return False


async def _headless_approve(tool: str, arguments: dict[str, Any], reason: str) -> bool:
    """Non-interactive ``--yes`` approval callback (keeps stdout clean)."""
    return True


def _is_policy_denial(exc: BaseException) -> bool:
    from paa.core.errors import PermissionDeniedError, PolicyViolation

    return isinstance(exc, (PermissionDeniedError, PolicyViolation))


def _result_is_policy_denied(result: Any) -> bool:
    stopped = str(getattr(result, "stopped_reason", ""))
    if stopped == "prompt_blocked_by_hook":
        return True
    denied_calls = int(getattr(result, "denied_calls", 0) or 0)
    failed_calls = int(getattr(result, "failed_calls", 0) or 0)
    return denied_calls > failed_calls


def _result_to_dict(result: Any, *, exit_code: int) -> dict[str, Any]:
    return {
        "final_text": str(getattr(result, "final_text", "")),
        "steps": int(getattr(result, "steps", 0) or 0),
        "tool_calls": int(getattr(result, "tool_calls", 0) or 0),
        "denied_calls": int(getattr(result, "denied_calls", 0) or 0),
        "failed_calls": int(getattr(result, "failed_calls", 0) or 0),
        "tokens": int(getattr(result, "tokens", 0) or 0),
        "stopped_reason": str(getattr(result, "stopped_reason", "")),
        "exit_code": exit_code,
    }


def _execute_headless(
    *,
    prompt: str | None,
    resume_session_id: str | None,
    as_json: bool,
    model: str | None,
    approval_mode: str,
    workspace: Path | None,
    output: Path | None,
    timeout: float | None,
    yes: bool,
) -> None:
    resolved_mode = _validate_approval_mode(approval_mode)
    _validate_timeout(timeout)

    stdin_text = _read_bounded_stdin()
    effective_prompt = _compose_prompt(prompt, stdin_text)
    if not effective_prompt:
        if resume_session_id is not None:
            effective_prompt = "Continue."
        else:
            typer.echo(
                "missing prompt: provide a positional prompt or pipe input via stdin",
                err=True,
            )
            raise typer.Exit(EXIT_USAGE)

    started = time.monotonic()
    exit_code = asyncio.run(
        _run_async(
            effective_prompt=effective_prompt,
            resume_session_id=resume_session_id,
            as_json=as_json,
            model=model,
            resolved_mode=resolved_mode,
            workspace=workspace,
            output=output,
            timeout_seconds=timeout,
            yes=yes,
            started=started,
        )
    )
    if exit_code != EXIT_OK:
        raise typer.Exit(exit_code)


async def _run_async(
    *,
    effective_prompt: str,
    resume_session_id: str | None,
    as_json: bool,
    model: str | None,
    resolved_mode: Any,
    workspace: Path | None,
    output: Path | None,
    timeout_seconds: float | None,
    yes: bool,
    started: float,
) -> int:
    from paa.cli.coder import _resume_session, always_yes
    from paa.coder.agent import CoderAgent
    from paa.coder.permissions import PermissionMode
    from paa.coder.session import Session
    from paa.coder.workspace import Workspace, resolve_workspace
    from paa.config import get_settings
    from paa.core.errors import PaaError

    settings = get_settings()
    model_updates: dict[str, Any] = {}
    if model:
        model_updates["local_model"] = model
    if timeout_seconds is not None:
        model_updates["call_timeout_seconds"] = float(timeout_seconds)
    if model_updates:
        settings = settings.model_copy(
            update={"models": settings.models.model_copy(update=model_updates)}
        )

    cwd_target = workspace if workspace is not None else Path.cwd()
    try:
        resolved_workspace = Workspace(root=resolve_workspace(str(cwd_target)))
    except PaaError as exc:
        return _finish_failure(
            session_id=resume_session_id or "",
            as_json=as_json,
            output=output,
            started=started,
            status="error",
            error=f"invalid workspace: {exc.message}",
            exit_code=EXIT_ERROR,
        )

    session = None
    if resume_session_id is not None:
        transcript_dir = settings.home / "sessions"
        known = Session.list_sessions(transcript_dir)
        if resume_session_id not in known:
            if not as_json:
                with contextlib.suppress(typer.Exit):
                    _resume_session(resume_session_id, transcript_dir)
            return _finish_failure(
                session_id=resume_session_id,
                as_json=as_json,
                output=output,
                started=started,
                status="error",
                error=f"session {resume_session_id!r} not found under {transcript_dir}",
                exit_code=EXIT_ERROR,
            )
        session = Session.resume(resume_session_id, transcript_dir)

    if yes:
        confirm = _headless_approve if as_json else always_yes
    elif resolved_mode is PermissionMode.ASK:
        confirm = _headless_deny
    else:
        confirm = _headless_deny

    try:
        built = await CoderAgent.build(
            settings,
            session=session,
            workspace=resolved_workspace,
            mode=resolved_mode,
            confirm=confirm,
        )
    except PaaError as exc:
        code = EXIT_POLICY_DENIED if _is_policy_denial(exc) else EXIT_ERROR
        status = "policy_denied" if code == EXIT_POLICY_DENIED else "error"
        return _finish_failure(
            session_id=resume_session_id or "",
            as_json=as_json,
            output=output,
            started=started,
            status=status,
            error=exc.message,
            exit_code=code,
        )

    session_id = str(getattr(built.session, "session_id", resume_session_id or ""))
    try:
        if as_json:
            _emit_jsonl(
                _make_event(
                    "exec.started",
                    session_id=session_id,
                    status="running",
                    duration_ms=_elapsed_ms(started),
                    extra={
                        "mode": resolved_mode.value,
                        "cwd": str(resolved_workspace.root),
                        "resumed": resume_session_id is not None,
                        **({"model": model} if model else {}),
                    },
                )
            )

        ask_coro = built.ask(effective_prompt)
        if timeout_seconds is not None:
            result = await asyncio.wait_for(ask_coro, timeout=timeout_seconds)
        else:
            result = await ask_coro

        denied = _result_is_policy_denied(result)
        exit_code = EXIT_POLICY_DENIED if denied else EXIT_OK
        status = "policy_denied" if denied else "completed"
        envelope = _result_to_dict(result, exit_code=exit_code)

        if as_json:
            _emit_jsonl(
                _make_event(
                    "exec.turn.completed",
                    session_id=session_id,
                    status=status,
                    duration_ms=_elapsed_ms(started),
                    result=envelope,
                )
            )
            final_event = _make_event(
                "exec.failed" if denied else "exec.completed",
                session_id=session_id,
                status=status,
                duration_ms=_elapsed_ms(started),
                exit_code=exit_code,
                result=envelope,
                error="tool call or prompt denied by policy" if denied else None,
            )
            _emit_jsonl(final_event)
            if output is not None:
                _write_output_atomic(output, json.dumps(final_event, ensure_ascii=False) + "\n")
        else:
            final_text = envelope["final_text"]
            if final_text:
                typer.echo(final_text)
            if denied:
                typer.echo("policy denied: one or more actions were blocked", err=True)
            if output is not None:
                _write_output_atomic(output, final_text)
        return exit_code
    except TimeoutError:
        err_msg = (
            f"execution exceeded timeout of {timeout_seconds:g}s"
            if timeout_seconds is not None
            else "execution timed out"
        )
        return _finish_failure(
            session_id=session_id,
            as_json=as_json,
            output=output,
            started=started,
            status="timeout",
            error=err_msg,
            exit_code=EXIT_TIMEOUT,
        )
    except PaaError as exc:
        code = EXIT_POLICY_DENIED if _is_policy_denial(exc) else EXIT_ERROR
        status = "policy_denied" if code == EXIT_POLICY_DENIED else "error"
        return _finish_failure(
            session_id=session_id,
            as_json=as_json,
            output=output,
            started=started,
            status=status,
            error=exc.message,
            exit_code=code,
        )
    except Exception as exc:
        return _finish_failure(
            session_id=session_id,
            as_json=as_json,
            output=output,
            started=started,
            status="error",
            error=str(exc),
            exit_code=EXIT_ERROR,
        )
    finally:
        await built.close()


def _finish_failure(
    *,
    session_id: str,
    as_json: bool,
    output: Path | None,
    started: float,
    status: str,
    error: str,
    exit_code: int,
) -> int:
    if as_json:
        event = _make_event(
            "exec.failed",
            session_id=session_id,
            status=status,
            duration_ms=_elapsed_ms(started),
            exit_code=exit_code,
            error=error,
            result={"exit_code": exit_code, "error": error},
        )
        _emit_jsonl(event)
        if output is not None:
            _write_output_atomic(output, json.dumps(event, ensure_ascii=False) + "\n")
    else:
        typer.echo(f"error: {error}", err=True)
    return exit_code


@exec_app.command("run")
def exec_run(
    prompt: str | None = typer.Argument(
        None,
        help="Prompt to execute headlessly. Optional when input is piped via stdin.",
    ),
    as_json: bool = typer.Option(
        False,
        "--json",
        help="Emit newline-delimited JSON (JSONL) events to stdout.",
    ),
    model: str | None = typer.Option(
        None,
        "--model",
        help="Optional model override for this run.",
    ),
    approval_mode: str = typer.Option(
        "ask",
        "--approval-mode",
        help="Permission posture: ask | plan | accept_edits | bypass.",
    ),
    workspace: Path | None = typer.Option(
        None,
        "--workspace",
        "--cwd",
        help="Working directory / workspace root (defaults to current directory).",
    ),
    output: Path | None = typer.Option(
        None,
        "-o",
        "--output",
        help="Atomically write final output (text or JSON envelope) to PATH.",
    ),
    timeout: float | None = typer.Option(
        None,
        "--timeout",
        help="Overall wall-clock timeout in seconds (exits with code 4 on timeout).",
    ),
    yes: bool = typer.Option(
        False,
        "--yes",
        help="Auto-approve permission prompts in ask mode (non-interactive).",
    ),
) -> None:
    """Execute one headless prompt and exit with a stable exit code."""
    _execute_headless(
        prompt=prompt,
        resume_session_id=None,
        as_json=as_json,
        model=model,
        approval_mode=approval_mode,
        workspace=workspace,
        output=output,
        timeout=timeout,
        yes=yes,
    )


@exec_app.command("resume")
def exec_resume(
    session_id: str = typer.Argument(
        ...,
        help="Existing coder session ID to resume.",
    ),
    prompt: str | None = typer.Argument(
        None,
        help="Follow-up prompt (optional when piping stdin or continuing).",
    ),
    as_json: bool = typer.Option(
        False,
        "--json",
        help="Emit newline-delimited JSON (JSONL) events to stdout.",
    ),
    model: str | None = typer.Option(
        None,
        "--model",
        help="Optional model override for this run.",
    ),
    approval_mode: str = typer.Option(
        "ask",
        "--approval-mode",
        help="Permission posture: ask | plan | accept_edits | bypass.",
    ),
    workspace: Path | None = typer.Option(
        None,
        "--workspace",
        "--cwd",
        help="Working directory / workspace root (defaults to current directory).",
    ),
    output: Path | None = typer.Option(
        None,
        "-o",
        "--output",
        help="Atomically write final output (text or JSON envelope) to PATH.",
    ),
    timeout: float | None = typer.Option(
        None,
        "--timeout",
        help="Overall wall-clock timeout in seconds (exits with code 4 on timeout).",
    ),
    yes: bool = typer.Option(
        False,
        "--yes",
        help="Auto-approve permission prompts in ask mode (non-interactive).",
    ),
) -> None:
    """Resume an existing coder session headlessly."""
    _execute_headless(
        prompt=prompt,
        resume_session_id=session_id,
        as_json=as_json,
        model=model,
        approval_mode=approval_mode,
        workspace=workspace,
        output=output,
        timeout=timeout,
        yes=yes,
    )
