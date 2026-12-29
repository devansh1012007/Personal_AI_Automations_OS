"""Task completion contracts and workspace verification for thread/ACP runs (#381).

Process exit code 0 only proves a harness exited cleanly — it does not prove
that requested files, content assertions, git changes, or verification commands
actually succeeded in the workspace. This module provides a small, explicit
completion contract evaluated against the target workspace after a segment or
ACP run finishes:

- ``required_files``: workspace-relative paths that must exist as regular files
  (and optionally be non-empty).
- ``forbidden_files``: workspace-relative paths that must not exist.
- ``file_contains``: ``(relative_path, expected_substring)`` assertions.
- ``check_commands``: argv tuples executed inside the workspace with a bounded
  wall-clock timeout; exit code 0 passes.
- ``require_git_diff``: verifies that ``git status --porcelain`` reports at
  least one modified/untracked path in the workspace.

Security invariants:
- Every declared path is resolved against ``workspace.resolve()`` and rejected
  if it escapes the workspace root (absolute paths or ``..`` traversal).
- Check commands run via ``subprocess.run(..., shell=False)`` with explicit
  argv tokens and bounded timeout; never through a shell.
"""

from __future__ import annotations

import asyncio
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "COMPLETION_FAILED",
    "COMPLETION_UNKNOWN",
    "COMPLETION_UNVERIFIED",
    "COMPLETION_VERIFIED",
    "CompletionContract",
    "CompletionVerification",
    "ContractCheckResult",
    "parse_contains_spec",
    "verify_completion_contract",
    "verify_completion_contract_async",
]

COMPLETION_UNVERIFIED = "unverified"
COMPLETION_VERIFIED = "verified"
COMPLETION_FAILED = "failed"
COMPLETION_UNKNOWN = "unknown"

_MAX_DETAIL_CHARS = 240


@dataclass(frozen=True)
class CompletionContract:
    """Declared post-run deliverable assertions for a thread segment or ACP run."""

    required_files: tuple[str, ...] = ()
    forbidden_files: tuple[str, ...] = ()
    file_contains: tuple[tuple[str, str], ...] = ()
    check_commands: tuple[tuple[str, ...], ...] = ()
    require_git_diff: bool = False
    require_non_empty: bool = True

    @property
    def is_empty(self) -> bool:
        return not (
            self.required_files
            or self.forbidden_files
            or self.file_contains
            or self.check_commands
            or self.require_git_diff
        )

    @classmethod
    def from_cli(
        cls,
        *,
        expect_files: list[str] | None = None,
        forbid_files: list[str] | None = None,
        expect_contains: list[str] | None = None,
        check_commands: list[str] | None = None,
        require_git_diff: bool = False,
    ) -> CompletionContract:
        """Build a contract from repeatable CLI option values."""
        req = tuple(p.strip() for p in (expect_files or []) if p.strip())
        forb = tuple(p.strip() for p in (forbid_files or []) if p.strip())
        contains = tuple(parse_contains_spec(spec) for spec in (expect_contains or []))
        cmds: list[tuple[str, ...]] = []
        for raw in check_commands or []:
            tokens = tuple(shlex.split(raw))
            if not tokens:
                raise ValueError("check command must not be empty")
            cmds.append(tokens)
        return cls(
            required_files=req,
            forbidden_files=forb,
            file_contains=contains,
            check_commands=tuple(cmds),
            require_git_diff=require_git_diff,
        )


def parse_contains_spec(spec: str) -> tuple[str, str]:
    """Parse ``<relative_path>:<substring>`` for ``--expect-contains``."""
    if ":" not in spec:
        raise ValueError(f"invalid --expect-contains spec {spec!r}; expected 'path:substring'")
    path_part, needle = spec.split(":", 1)
    path_part = path_part.strip()
    if not path_part or not needle:
        raise ValueError(f"invalid --expect-contains spec {spec!r}; expected 'path:substring'")
    return path_part, needle


@dataclass(frozen=True)
class ContractCheckResult:
    """Result of one check inside a :class:`CompletionContract`."""

    kind: str  # "file_exists" | "file_absent" | "file_contains" | "check_cmd" | "git_diff"
    target: str
    passed: bool | None  # True=passed, False=failed, None=unknown/error
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "target": self.target,
            "passed": self.passed,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class CompletionVerification:
    """Aggregate verification outcome for one segment or ACP run."""

    status: str  # "unverified" | "verified" | "failed" | "unknown"
    checks: tuple[ContractCheckResult, ...] = field(default_factory=tuple)
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "summary": self.summary,
            "checks": [c.to_dict() for c in self.checks],
        }


def _resolve_in_workspace(workspace_root: Path, rel_path: str) -> Path | None:
    """Resolve ``rel_path`` under ``workspace_root``; return ``None`` if it escapes."""
    raw = Path(rel_path)
    if raw.is_absolute():
        return None
    candidate = (workspace_root / raw).resolve()
    try:
        candidate.relative_to(workspace_root)
    except ValueError:
        return None
    return candidate


def _truncate(text: str, limit: int = _MAX_DETAIL_CHARS) -> str:
    cleaned = " ".join(text.strip().split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1] + "…"


def verify_completion_contract(
    contract: CompletionContract | None,
    workspace: Path | str,
    *,
    timeout_s: float = 30.0,
) -> CompletionVerification:
    """Evaluate ``contract`` against ``workspace`` and return a verification verdict."""
    if contract is None or contract.is_empty:
        return CompletionVerification(
            status=COMPLETION_UNVERIFIED,
            checks=(),
            summary="no completion contract declared",
        )

    ws_path = Path(workspace)
    if not ws_path.exists() or not ws_path.is_dir():
        return CompletionVerification(
            status=COMPLETION_UNKNOWN,
            checks=(),
            summary=f"workspace is unavailable: {ws_path}",
        )
    ws_root = ws_path.resolve()
    results: list[ContractCheckResult] = []

    for rel in contract.required_files:
        resolved = _resolve_in_workspace(ws_root, rel)
        if resolved is None:
            results.append(
                ContractCheckResult(
                    kind="file_exists",
                    target=rel,
                    passed=False,
                    detail="path escapes workspace root",
                )
            )
            continue
        if not resolved.is_file():
            results.append(
                ContractCheckResult(
                    kind="file_exists",
                    target=rel,
                    passed=False,
                    detail="file missing",
                )
            )
            continue
        size = resolved.stat().st_size
        if contract.require_non_empty and size == 0:
            results.append(
                ContractCheckResult(
                    kind="file_exists",
                    target=rel,
                    passed=False,
                    detail="file is empty (0 bytes)",
                )
            )
            continue
        results.append(
            ContractCheckResult(
                kind="file_exists",
                target=rel,
                passed=True,
                detail=f"{size} bytes",
            )
        )

    for rel in contract.forbidden_files:
        resolved = _resolve_in_workspace(ws_root, rel)
        if resolved is None:
            results.append(
                ContractCheckResult(
                    kind="file_absent",
                    target=rel,
                    passed=False,
                    detail="path escapes workspace root",
                )
            )
            continue
        if resolved.exists():
            results.append(
                ContractCheckResult(
                    kind="file_absent",
                    target=rel,
                    passed=False,
                    detail="forbidden path exists",
                )
            )
        else:
            results.append(
                ContractCheckResult(
                    kind="file_absent",
                    target=rel,
                    passed=True,
                    detail="absent",
                )
            )

    for rel, needle in contract.file_contains:
        resolved = _resolve_in_workspace(ws_root, rel)
        target = f"{rel}:{_truncate(needle, 40)}"
        if resolved is None:
            results.append(
                ContractCheckResult(
                    kind="file_contains",
                    target=target,
                    passed=False,
                    detail="path escapes workspace root",
                )
            )
            continue
        if not resolved.is_file():
            results.append(
                ContractCheckResult(
                    kind="file_contains",
                    target=target,
                    passed=False,
                    detail="file missing",
                )
            )
            continue
        try:
            content = resolved.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            results.append(
                ContractCheckResult(
                    kind="file_contains",
                    target=target,
                    passed=None,
                    detail=f"unreadable: {exc}",
                )
            )
            continue
        if needle in content:
            results.append(
                ContractCheckResult(
                    kind="file_contains",
                    target=target,
                    passed=True,
                    detail="matched",
                )
            )
        else:
            results.append(
                ContractCheckResult(
                    kind="file_contains",
                    target=target,
                    passed=False,
                    detail="expected substring not found",
                )
            )

    if contract.require_git_diff:
        try:
            git_bin = shutil.which("git") or "git"
            proc = subprocess.run(  # noqa: S603
                [git_bin, "status", "--porcelain"],
                cwd=str(ws_root),
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            results.append(
                ContractCheckResult(
                    kind="git_diff",
                    target="git status --porcelain",
                    passed=None,
                    detail=f"git check unavailable: {exc}",
                )
            )
        else:
            if proc.returncode != 0:
                results.append(
                    ContractCheckResult(
                        kind="git_diff",
                        target="git status --porcelain",
                        passed=None,
                        detail=_truncate(proc.stderr or f"git exit={proc.returncode}"),
                    )
                )
            else:
                changed = [ln for ln in proc.stdout.splitlines() if ln.strip()]
                if changed:
                    results.append(
                        ContractCheckResult(
                            kind="git_diff",
                            target="git status --porcelain",
                            passed=True,
                            detail=f"{len(changed)} path(s) changed",
                        )
                    )
                else:
                    results.append(
                        ContractCheckResult(
                            kind="git_diff",
                            target="git status --porcelain",
                            passed=False,
                            detail="no workspace changes detected",
                        )
                    )

    for argv in contract.check_commands:
        cmd_str = " ".join(argv)
        try:
            proc = subprocess.run(  # noqa: S603
                list(argv),
                cwd=str(ws_root),
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired:
            results.append(
                ContractCheckResult(
                    kind="check_cmd",
                    target=cmd_str,
                    passed=None,
                    detail=f"timed out after {timeout_s:.1f}s",
                )
            )
        except OSError as exc:
            results.append(
                ContractCheckResult(
                    kind="check_cmd",
                    target=cmd_str,
                    passed=None,
                    detail=f"failed to execute: {exc}",
                )
            )
        else:
            if proc.returncode == 0:
                results.append(
                    ContractCheckResult(
                        kind="check_cmd",
                        target=cmd_str,
                        passed=True,
                        detail="exit=0",
                    )
                )
            else:
                snippet = _truncate(proc.stderr or proc.stdout)
                detail = f"exit={proc.returncode}" + (f": {snippet}" if snippet else "")
                results.append(
                    ContractCheckResult(
                        kind="check_cmd",
                        target=cmd_str,
                        passed=False,
                        detail=detail,
                    )
                )

    failed_n = sum(1 for r in results if r.passed is False)
    unknown_n = sum(1 for r in results if r.passed is None)
    passed_n = sum(1 for r in results if r.passed is True)
    total_n = len(results)

    if failed_n > 0:
        status = COMPLETION_FAILED
        summary = f"{passed_n}/{total_n} checks passed ({failed_n} failed, {unknown_n} unknown)"
    elif unknown_n > 0:
        status = COMPLETION_UNKNOWN
        summary = f"{passed_n}/{total_n} checks passed ({unknown_n} unknown)"
    else:
        status = COMPLETION_VERIFIED
        summary = f"{passed_n}/{total_n} checks passed"

    return CompletionVerification(status=status, checks=tuple(results), summary=summary)


async def verify_completion_contract_async(
    contract: CompletionContract | None,
    workspace: Path | str,
    *,
    timeout_s: float = 30.0,
) -> CompletionVerification:
    """Async wrapper around :func:`verify_completion_contract` using a worker thread."""
    return await asyncio.to_thread(
        verify_completion_contract, contract, workspace, timeout_s=timeout_s
    )
