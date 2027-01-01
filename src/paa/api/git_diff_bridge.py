"""Git diff inspection and safe tracked-file revert bridge for the control plane.

Provides bounded, read-only unified diff parsing and validated single-file
revert operations using subprocess git calls without pulling FastAPI in at
module import time.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

__all__ = [
    "DiffFileEntry",
    "DiffHunk",
    "DiffHunkLine",
    "GitDiffSnapshot",
    "GitRevertFileRequest",
    "GitRevertFileResponse",
    "collect_git_diff",
    "revert_git_file",
]

DiffScope = Literal["all", "unstaged", "staged", "last_turn"]
DiffLineKind = Literal["context", "add", "del", "meta"]
DiffFileStatus = Literal["M", "A", "D", "R", "?"]

_VALID_SCOPES: frozenset[str] = frozenset({"all", "unstaged", "staged", "last_turn"})
_SAFE_REF_RE = re.compile(r"^[A-Za-z0-9._/\-~^]+$")
_HUNK_HEADER_RE = re.compile(
    r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$"
)
_DIFF_GIT_RE = re.compile(r"^diff --git a/(.*?) b/(.*?)$")

_GIT_TIMEOUT_SECONDS = 5.0
_MAX_FILES = 100
_MAX_LINES_PER_FILE = 400
_MAX_UNTRACKED_BYTES = 64 * 1024


class DiffHunkLine(BaseModel):
    """A single line inside a unified diff hunk."""

    kind: DiffLineKind
    old_line: int | None = None
    new_line: int | None = None
    text: str


class DiffHunk(BaseModel):
    """A unified diff hunk with parsed line numbers and lines."""

    header: str
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: list[DiffHunkLine] = Field(default_factory=list)


class DiffFileEntry(BaseModel):
    """Diff summary and hunks for a single repository file."""

    path: str
    status: DiffFileStatus
    staged: bool
    unstaged: bool
    additions: int
    deletions: int
    binary: bool = False
    hunks: list[DiffHunk] = Field(default_factory=list)


class GitDiffSnapshot(BaseModel):
    """Snapshot of repository diff entries for the requested scope."""

    branch: str | None = None
    base_branch: str | None = None
    scope: DiffScope = "all"
    total_files: int = 0
    total_additions: int = 0
    total_deletions: int = 0
    files: list[DiffFileEntry] = Field(default_factory=list)
    generated_at: str


class GitRevertFileRequest(BaseModel):
    """Request payload for reverting a single tracked repository file."""

    path: str = Field(..., min_length=1, max_length=512)


class GitRevertFileResponse(BaseModel):
    """Outcome of a single-file revert request."""

    path: str
    reverted: bool
    message: str


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _validate_base_branch(base_branch: str | None) -> str | None:
    if base_branch is None:
        return None
    cleaned = base_branch.strip()
    if not cleaned:
        raise ValueError("base_branch must not be empty")
    if cleaned.startswith("-"):
        raise ValueError("base_branch must not start with '-'")
    if ".." in cleaned or not _SAFE_REF_RE.fullmatch(cleaned):
        raise ValueError(f"Unsafe base_branch reference: {base_branch!r}")
    return cleaned


def _validate_rel_path(repo_root: Path, rel_path: str) -> tuple[Path, str]:
    if not rel_path or not rel_path.strip():
        raise ValueError("File path must not be empty")
    if "\x00" in rel_path:
        raise ValueError("File path must not contain NUL bytes")
    if rel_path.startswith("-"):
        raise ValueError("File path must not start with '-'")
    candidate = Path(rel_path)
    if candidate.is_absolute():
        raise ValueError("File path must be relative to the repository root")
    for part in candidate.parts:
        if part == "..":
            raise ValueError("File path must not contain '..' traversal segments")
        if part.lower() == ".git":
            raise ValueError("File path must not target '.git'")

    root_resolved = repo_root.resolve()
    resolved = (root_resolved / candidate).resolve()
    if not resolved.is_relative_to(root_resolved) or resolved == root_resolved:
        raise ValueError("File path resolves outside the repository root")
    return resolved, resolved.relative_to(root_resolved).as_posix()


def _run_git(
    git_bin: str,
    repo_root: Path,
    args: list[str],
) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(  # noqa: S603
            [git_bin, *args],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def _is_git_repo(git_bin: str, repo_root: Path) -> bool:
    if not repo_root.is_dir():
        return False
    proc = _run_git(git_bin, repo_root, ["rev-parse", "--is-inside-work-tree"])
    return proc is not None and proc.returncode == 0 and proc.stdout.strip() == "true"


def _detect_branch(git_bin: str, repo_root: Path) -> str | None:
    proc = _run_git(git_bin, repo_root, ["rev-parse", "--abbrev-ref", "HEAD"])
    if proc is None or proc.returncode != 0:
        return None
    branch = proc.stdout.strip()
    if not branch or branch == "HEAD":
        return None
    return branch


def _has_ref(git_bin: str, repo_root: Path, ref: str) -> bool:
    proc = _run_git(git_bin, repo_root, ["rev-parse", "--verify", "--quiet", ref])
    return proc is not None and proc.returncode == 0


def _strip_git_path(raw: str) -> str:
    path = raw.strip()
    if path.startswith('"') and path.endswith('"') and len(path) >= 2:
        path = path[1:-1]
    if path.startswith(("a/", "b/")):
        return path[2:]
    return path


def _parse_porcelain_status(
    git_bin: str,
    repo_root: Path,
) -> tuple[dict[str, tuple[bool, bool, DiffFileStatus]], list[str]]:
    status_map: dict[str, tuple[bool, bool, DiffFileStatus]] = {}
    untracked: list[str] = []
    proc = _run_git(git_bin, repo_root, ["status", "--porcelain=v1", "--untracked-files=all"])
    if proc is None or proc.returncode != 0:
        return status_map, untracked

    for line in proc.stdout.splitlines():
        if len(line) < 4:
            continue
        x = line[0]
        y = line[1]
        raw_path = line[3:]
        if " -> " in raw_path:
            raw_path = raw_path.split(" -> ", 1)[1]
        path = raw_path.strip()
        if path.startswith('"') and path.endswith('"') and len(path) >= 2:
            path = path[1:-1]
        if not path:
            continue

        if x == "?" and y == "?":
            status_map[path] = (False, True, "?")
            untracked.append(path)
            continue

        staged = x != " "
        unstaged = y != " "
        if "R" in (x, y):
            code: DiffFileStatus = "R"
        elif "A" in (x, y):
            code = "A"
        elif "D" in (x, y):
            code = "D"
        else:
            code = "M"
        status_map[path] = (staged, unstaged, code)

    return status_map, untracked


def _build_untracked_entry(repo_root: Path, rel_path: str) -> DiffFileEntry:
    full_path = (repo_root / rel_path).resolve()
    if not full_path.is_relative_to(repo_root.resolve()) or not full_path.is_file():
        return DiffFileEntry(
            path=rel_path,
            status="?",
            staged=False,
            unstaged=True,
            additions=0,
            deletions=0,
            binary=False,
            hunks=[],
        )

    try:
        raw = full_path.read_bytes()
    except OSError:
        return DiffFileEntry(
            path=rel_path,
            status="?",
            staged=False,
            unstaged=True,
            additions=0,
            deletions=0,
            binary=False,
            hunks=[],
        )

    if b"\x00" in raw[:8192]:
        return DiffFileEntry(
            path=rel_path,
            status="?",
            staged=False,
            unstaged=True,
            additions=0,
            deletions=0,
            binary=True,
            hunks=[],
        )

    truncated_bytes = len(raw) > _MAX_UNTRACKED_BYTES
    text = raw[:_MAX_UNTRACKED_BYTES].decode("utf-8", errors="replace")
    all_lines = text.splitlines()
    total_lines = len(all_lines)
    shown_lines = all_lines[:_MAX_LINES_PER_FILE]
    hunk_lines = [
        DiffHunkLine(kind="add", old_line=None, new_line=idx + 1, text=line)
        for idx, line in enumerate(shown_lines)
    ]
    if total_lines > _MAX_LINES_PER_FILE or truncated_bytes:
        hunk_lines.append(
            DiffHunkLine(
                kind="meta",
                old_line=None,
                new_line=None,
                text="... (file truncated)",
            )
        )
    hunks = (
        [
            DiffHunk(
                header=f"@@ -0,0 +1,{len(shown_lines)} @@",
                old_start=0,
                old_count=0,
                new_start=1,
                new_count=len(shown_lines),
                lines=hunk_lines,
            )
        ]
        if hunk_lines
        else []
    )
    return DiffFileEntry(
        path=rel_path,
        status="?",
        staged=False,
        unstaged=True,
        additions=total_lines,
        deletions=0,
        binary=False,
        hunks=hunks,
    )


def _parse_unified_diff(
    diff_text: str,
    status_map: dict[str, tuple[bool, bool, DiffFileStatus]],
    *,
    scope: DiffScope,
    base_branch: str | None,
) -> list[DiffFileEntry]:
    if not diff_text.strip():
        return []

    sections: list[list[str]] = []
    current: list[str] = []
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            if current:
                sections.append(current)
            current = [line]
        elif current:
            current.append(line)
    if current:
        sections.append(current)

    entries: list[DiffFileEntry] = []
    for section in sections:
        if len(entries) >= _MAX_FILES:
            break

        header_match = _DIFF_GIT_RE.match(section[0])
        old_path = header_match.group(1) if header_match else ""
        new_path = header_match.group(2) if header_match else ""
        status: DiffFileStatus = "M"
        binary = False
        hunks: list[DiffHunk] = []
        active_hunk: DiffHunk | None = None
        old_line = 0
        new_line = 0
        additions = 0
        deletions = 0
        stored_lines = 0
        truncated = False

        for line in section[1:]:
            if line.startswith("new file mode "):
                status = "A"
                continue
            if line.startswith("deleted file mode "):
                status = "D"
                continue
            if line.startswith("rename from "):
                status = "R"
                continue
            if line.startswith("rename to "):
                new_path = line[len("rename to ") :].strip()
                continue
            if line.startswith("Binary files ") or line == "GIT binary patch":
                binary = True
                active_hunk = None
                continue
            if line.startswith("--- ") and active_hunk is None:
                raw = line[4:].strip()
                if raw != "/dev/null":
                    old_path = _strip_git_path(raw)
                continue
            if line.startswith("+++ ") and active_hunk is None:
                raw = line[4:].strip()
                if raw != "/dev/null":
                    new_path = _strip_git_path(raw)
                continue

            hunk_match = _HUNK_HEADER_RE.match(line)
            if hunk_match:
                old_start = int(hunk_match.group(1))
                old_count = int(hunk_match.group(2)) if hunk_match.group(2) is not None else 1
                new_start = int(hunk_match.group(3))
                new_count = int(hunk_match.group(4)) if hunk_match.group(4) is not None else 1
                old_line = old_start
                new_line = new_start
                active_hunk = DiffHunk(
                    header=line,
                    old_start=old_start,
                    old_count=old_count,
                    new_start=new_start,
                    new_count=new_count,
                    lines=[],
                )
                if stored_lines < _MAX_LINES_PER_FILE:
                    hunks.append(active_hunk)
                continue

            if active_hunk is None:
                continue

            if line.startswith("+"):
                additions += 1
                if stored_lines < _MAX_LINES_PER_FILE:
                    active_hunk.lines.append(
                        DiffHunkLine(kind="add", old_line=None, new_line=new_line, text=line[1:])
                    )
                    stored_lines += 1
                else:
                    truncated = True
                new_line += 1
            elif line.startswith("-"):
                deletions += 1
                if stored_lines < _MAX_LINES_PER_FILE:
                    active_hunk.lines.append(
                        DiffHunkLine(kind="del", old_line=old_line, new_line=None, text=line[1:])
                    )
                    stored_lines += 1
                else:
                    truncated = True
                old_line += 1
            elif line.startswith(" "):
                if stored_lines < _MAX_LINES_PER_FILE:
                    active_hunk.lines.append(
                        DiffHunkLine(
                            kind="context",
                            old_line=old_line,
                            new_line=new_line,
                            text=line[1:],
                        )
                    )
                    stored_lines += 1
                else:
                    truncated = True
                old_line += 1
                new_line += 1
            elif line.startswith("\\") and stored_lines < _MAX_LINES_PER_FILE:
                active_hunk.lines.append(
                    DiffHunkLine(kind="meta", old_line=None, new_line=None, text=line)
                )
                stored_lines += 1

        if truncated and hunks:
            hunks[-1].lines.append(
                DiffHunkLine(
                    kind="meta",
                    old_line=None,
                    new_line=None,
                    text=f"... (diff truncated at {_MAX_LINES_PER_FILE} lines)",
                )
            )

        file_path = new_path or old_path
        if not file_path:
            continue

        if base_branch is not None or scope == "last_turn":
            staged = False
            unstaged = False
        elif scope == "staged":
            staged = True
            unstaged = False
        elif scope == "unstaged":
            staged = False
            unstaged = True
        else:
            st_info = status_map.get(file_path)
            if st_info is not None:
                staged, unstaged, _ = st_info
            else:
                staged = False
                unstaged = True

        entries.append(
            DiffFileEntry(
                path=file_path,
                status=status,
                staged=staged,
                unstaged=unstaged,
                additions=additions,
                deletions=deletions,
                binary=binary,
                hunks=hunks,
            )
        )

    return entries


def collect_git_diff(
    repo_root: Path,
    *,
    scope: DiffScope = "all",
    base_branch: str | None = None,
) -> GitDiffSnapshot:
    """Collect a bounded unified diff snapshot from ``repo_root``."""
    if scope not in _VALID_SCOPES:
        raise ValueError(f"Unsupported diff scope: {scope!r}")
    safe_base = _validate_base_branch(base_branch)

    git_bin = shutil.which("git")
    if git_bin is None or not _is_git_repo(git_bin, repo_root):
        return GitDiffSnapshot(
            branch=None,
            base_branch=safe_base,
            scope=scope,
            generated_at=_now_iso(),
        )

    branch = _detect_branch(git_bin, repo_root)
    status_map, untracked = _parse_porcelain_status(git_bin, repo_root)

    diff_text = ""
    if safe_base is not None:
        proc = _run_git(git_bin, repo_root, ["diff", "--no-color", "-M", f"{safe_base}...HEAD"])
        if proc is not None and proc.returncode == 0:
            diff_text = proc.stdout
    elif scope == "unstaged":
        proc = _run_git(git_bin, repo_root, ["diff", "--no-color", "-M"])
        if proc is not None and proc.returncode == 0:
            diff_text = proc.stdout
    elif scope == "staged":
        proc = _run_git(git_bin, repo_root, ["diff", "--no-color", "-M", "--cached"])
        if proc is not None and proc.returncode == 0:
            diff_text = proc.stdout
    elif scope == "last_turn":
        if _has_ref(git_bin, repo_root, "HEAD~1"):
            proc = _run_git(git_bin, repo_root, ["diff", "--no-color", "-M", "HEAD~1..HEAD"])
            if proc is not None and proc.returncode == 0:
                diff_text = proc.stdout
        elif _has_ref(git_bin, repo_root, "HEAD"):
            proc = _run_git(
                git_bin,
                repo_root,
                ["diff-tree", "--root", "-p", "--no-commit-id", "--no-color", "-M", "HEAD"],
            )
            if proc is not None and proc.returncode == 0:
                diff_text = proc.stdout
    else:
        if _has_ref(git_bin, repo_root, "HEAD"):
            proc = _run_git(git_bin, repo_root, ["diff", "--no-color", "-M", "HEAD"])
            if proc is not None and proc.returncode == 0:
                diff_text = proc.stdout
        else:
            proc = _run_git(git_bin, repo_root, ["diff", "--no-color", "-M", "--cached"])
            if proc is not None and proc.returncode == 0:
                diff_text = proc.stdout

    files = _parse_unified_diff(
        diff_text,
        status_map,
        scope=scope,
        base_branch=safe_base,
    )

    if safe_base is None and scope == "all":
        seen = {entry.path for entry in files}
        for rel_path in untracked:
            if len(files) >= _MAX_FILES:
                break
            if rel_path in seen:
                continue
            files.append(_build_untracked_entry(repo_root, rel_path))

    return GitDiffSnapshot(
        branch=branch,
        base_branch=safe_base,
        scope=scope,
        total_files=len(files),
        total_additions=sum(entry.additions for entry in files),
        total_deletions=sum(entry.deletions for entry in files),
        files=files,
        generated_at=_now_iso(),
    )


def revert_git_file(repo_root: Path, rel_path: str) -> GitRevertFileResponse:
    """Restore a single tracked file to ``HEAD`` without deleting untracked files."""
    _, norm_rel = _validate_rel_path(repo_root, rel_path)

    git_bin = shutil.which("git")
    if git_bin is None or not _is_git_repo(git_bin, repo_root):
        return GitRevertFileResponse(
            path=norm_rel,
            reverted=False,
            message="Repository is not a git work tree or git is unavailable.",
        )

    ls_proc = _run_git(git_bin, repo_root, ["ls-files", "--error-unmatch", "--", norm_rel])
    if ls_proc is None or ls_proc.returncode != 0:
        return GitRevertFileResponse(
            path=norm_rel,
            reverted=False,
            message=f"File '{norm_rel}' is untracked and was not reverted or deleted.",
        )

    checkout_proc = _run_git(git_bin, repo_root, ["checkout", "HEAD", "--", norm_rel])
    if checkout_proc is None or checkout_proc.returncode != 0:
        detail = checkout_proc.stderr.strip() if checkout_proc is not None else "git timed out"
        return GitRevertFileResponse(
            path=norm_rel,
            reverted=False,
            message=f"Failed to revert '{norm_rel}': {detail or 'unknown error'}",
        )

    return GitRevertFileResponse(
        path=norm_rel,
        reverted=True,
        message=f"Reverted '{norm_rel}' to HEAD.",
    )
