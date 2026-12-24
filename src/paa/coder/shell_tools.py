"""The ``bash`` work tool: a shell through the sandbox (ADR-0045, D-10).

SPEC DEVIATION (docs/adr/0045): the shell is ``pwsh`` on Windows and
``bash`` on POSIX, per owner decision. ``python -c`` is rejected because it
hides shell bugs; WSL-only bash is rejected because it blocks Windows
development. The argv is a frozen tuple, never a string split:
``("pwsh", "-NoProfile", "-Command", ...)`` or ``("bash", "-c", ...)``.
The command string itself is the shell script — that is the owner-chosen
surface — while ambient injection is bounded by the sandbox argv (no
``shell=True`` anywhere in this module), an explicit environment allowlist,
and a workspace jail on the child's cwd.

What this tool inherits from :class:`~paa.sandbox.base.Sandbox` rather than
re-implementing: the wall-clock kill switch (the whole process tree), the
environment built from empty, the output cap while draining, and the
per-run :attr:`~paa.sandbox.base.SandboxResult.isolation_level`. What it
adds is the tool-level contract the plan names for N1.3: timeout default
120 s and cap 600 s (invalid values are refused, never silently clamped),
a combined 64 KB output cap with an explicit truncation mark, an env dict
validated key-by-key before it reaches ``SandboxSpec.env``, and a result
that states ``exit_code``, ``timed_out`` and ``isolation_level`` on every
call — success or refusal.

The network limit is stated honestly, not papered over. The subprocess
backend shares the host network stack and cannot enforce
``allow_network=False``; its own ``run`` logs ``network_not_severed`` and
runs anyway (:meth:`SubprocessSandbox.run`). This tool therefore never
claims severance on a ``PROCESS`` backend: every result carries
``network_severed=False`` there, ``preflight()`` says the same before
anything executes, and a caller that sets
``require_network_severance=True`` is refused unless the backend's
isolation is ``NAMESPACE`` or better. Filesystem confinement is the same
shape: the child's cwd is the jailed workspace root, and at ``PROCESS``
that is a jail on where relative paths land, not a chroot — a shell script
can still name absolute paths. The tool does not pretend otherwise, and
the result's ``isolation_level`` is what the Wave-2 ledger must attest.

The protected-path model is now enforced, in three layers on every call,
and the flag below states it truthfully. **Layer 1 — the static refusal
scan** (pre-execution): before any process starts, the script text is
scanned for references to protected paths — relative or absolute, ``~`` and
``$HOME``/``$TMPDIR`` spellings (the child env points all of those at the
workspace), ``./``-prefixed, ``..``-traversed, case-shifted, quoted,
backslash-escaped, glob-wildcarded, and the ``a/``/``b/`` header forms a
``git apply`` diff text uses. Any reference — read or write context — is
refused as ``PROTECTED_PATH_REFERENCE`` before the child exists. The scan
is deliberately total (not read/write-aware) and lexical (not a shell
parser): the fs tools refuse *reads* of protected paths just as they
refuse writes, so a shell reference is refused outright too, and a
spelling the scan cannot decode (hex escapes, computed indirection) falls
to the two runtime layers instead of to wishful parsing.

**Layer 2 — the read-only window** (runtime enforcement): for the
duration of each call every protected object the workspace walk finds is
chmod'd read-only — files to ``0444``, directories to ``0555`` with their
contents walked recursively — and the exact original modes are restored in
a ``finally``. On POSIX this genuinely blocks a same-user child from
opening a protected file for writing and from creating or deleting inside
a protected directory (the child is not root). Symlinks are never chmod'd
*through*: the resolved target is the protected object and carries the
mode, so a link inside the writable area pointing at a protected path
writes into a read-only inode and fails. If a chmod fails mid-window the
partial window is rolled back and the call is refused with
``PROTECTED_PATH_UNENFORCEABLE`` — never silently degraded — and a host
where the window's *file* clause cannot bind at all is refused the same
way. On Windows the window takes the read-only-attribute form: ``chmod``
to ``0444`` sets the attribute, an ordinary same-user open-for-write
fails with access denied exactly as it fails against a ``0444`` inode,
and the same disclosed hole exists on both platforms — the owner can
clear the mark (``chmod`` on POSIX, the attribute on Windows), which is
what the scan and the backstop are for. What Windows cannot carry is the
directory clause: the attribute is not consulted for create/delete/
rename, so protected directories are left out of the window there rather
than chmod'd into a mark the OS ignores, and directory-level drift is
the backstop's to fail after the fact.

**Layer 3 — the drift backstop**: the protected set is probed (size,
mtime, content digest for files within a cap) before the child starts and
re-enumerated and re-probed after it exits and the window is restored; any
difference — including a protected object that appeared or vanished —
fails the call as ``PROTECTED_PATH_DRIFT`` and the drifted labels are
surfaced in the payload for the loop's compensation path.

What the layers still do not do, stated rather than implied: mode changes
are not blocked (``chmod`` needs only ownership, so a same-user child
*could* re-widen a protected file mid-call — the static scan refuses the
named spellings and the drift backstop catches the residue, but prevention
would need a mechanism mode bits do not offer); and neither deletion nor
*replacement* of a protected object whose **parent** is the writable
workspace root (``.env``, ``.git`` at the root) is physically blocked —
``unlink`` and ``rename`` both key on the parent directory, not the
target's mode, so an atomic writer that never names the path in the
script text (``git apply`` from a patch file written by an earlier call,
a sed -i spelled through an interpreter) replaces the inode outright.
Making the root read-only for the call would close that hole and break
every legitimate root-level write with it, so the boundary is drawn at
the layers instead: the scan refuses every form that *names* the
protected path (read or write, including inlined ``git apply`` diff
text), the window physically blocks open-for-write and membership
changes inside protected directories, and the backstop fails the call as
``PROTECTED_PATH_DRIFT`` when the protected set changed anyway — after
the fact, detection rather than prevention, which is exactly why the
backstop exists. The enforcement guarantee is scoped to the subprocess
backend, in the two forms the window takes: on POSIX the mode bits bind
file writes *and* directory membership; on Windows the read-only
attribute binds file writes while directory membership is the
backstop's to detect. Container backends mount the same workspace read-write
and their children run as unverified users (a root-in-container user
defeats mode bits outright), so ``protected_paths_enforced=True`` asserts
*the three layers ran on this call*; the verified enforcement claim behind
it covers the ``PROCESS`` backend only. A cancelled call restores the
window but skips the backstop verdict — the loop's FAILED row is the
record there.
"""

from __future__ import annotations

import asyncio
import fnmatch
import hashlib
import json
import math
import os
import posixpath
import re
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog

from paa.coder.workspace import (
    Workspace,
    WorkspaceViolation,
    assert_inside_workspace,
    is_protected,
)
from paa.config import SandboxSettings, get_settings
from paa.core.errors import SandboxError, ValidationError
from paa.effects.files import workspace_backup_dir
from paa.ledger.events import BlobStoreLike, canonical_json, store_blob_bytes
from paa.sandbox._win32 import IS_WINDOWS
from paa.sandbox.base import IsolationLevel, Sandbox, SandboxResult, SandboxSpec
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.validation.workspace import WorkspaceSnapshot

__all__ = [
    "BASH_TOOL_NAME",
    "DEFAULT_TIMEOUT_SECONDS",
    "MAX_TIMEOUT_SECONDS",
    "OUTPUT_CAP_BYTES",
    "PROTECTED_PATHS_ENFORCED",
    "REASON_PROTECTED_DRIFT",
    "REASON_PROTECTED_REFERENCE",
    "REASON_PROTECTED_UNENFORCEABLE",
    "BashTool",
    "build_bash_tool",
    "build_shell_tools",
    "default_sandbox",
    "preflight_shell",
    "shell_argv",
    "shell_executable",
]

log = structlog.get_logger(__name__)

#: The tool name. ``bash*`` already matches ``DEFAULT_MUTATING_TOOLS`` in
#: :mod:`paa.coder.permissions`, so PLAN refuses it and ASK prompts for it
#: without this module being listed anywhere else.
BASH_TOOL_NAME: str = "bash"

#: Wall-clock default and cap (N1.3). The cap is an *effective-timeout*
#: ceiling enforced by validation: a request above it is refused rather
#: than run with a longer budget the model did not acknowledge.
DEFAULT_TIMEOUT_SECONDS: float = 120.0
MAX_TIMEOUT_SECONDS: float = 600.0

#: Combined stdout+stderr cap (N1.3). The backend drains each stream while
#: storing at most ``max_capture_bytes``; this tool then enforces the
#: combined bound on the UTF-8 *encoded* payload so no backend combination
#: can return more than this many bytes in the transcript payload — the
#: measure the payload itself carries, not a character count a multi-byte
#: stream can exceed (see ``_truncate_combined``).
OUTPUT_CAP_BYTES: int = 64 * 1024

#: Whether a shell script is prevented from reaching the workspace's
#: protected paths (``.git``, ``.env*``, ``PAA_HOME``). True: every call
#: runs the three enforcement layers named in the module docstring — the
#: static reference scan before any process exists, the read-only chmod
#: window around the child with exact restoration, and the post-call drift
#: backstop — and every refusal names its reason
#: (``REASON_PROTECTED_REFERENCE`` / ``REASON_PROTECTED_UNENFORCEABLE`` /
#: ``REASON_PROTECTED_DRIFT``). The *guarantee* the flag stands for is
#: scoped to the subprocess backend, in the two forms the window takes:
#: on POSIX the mode bits bind file writes and directory membership; on
#: Windows the read-only attribute binds file writes while directory
#: membership falls to the backstop's detection. Either way a same-user,
#: non-root child cannot write what the window made read-only, cannot
#: slip a listed reference spelling past the scan, and cannot leave the
#: protected set changed without the backstop failing the call. It is not
#: a claim about container backends (unverified against a container
#: user, which may be root) and not a claim that a same-user child
#: cannot clear the mark — mode bits on POSIX, the attribute on Windows;
#: ownership suffices for both, and the drift backstop is the layer that
#: catches them.
PROTECTED_PATHS_ENFORCED: bool = True

#: The named refusal reasons for the three enforcement layers. They ride
#: the payload's ``reason`` field — the separate ledger field the jail
#: contract exposes — so a protected-path refusal is greppable without
#: parsing the error text.
REASON_PROTECTED_REFERENCE: str = "PROTECTED_PATH_REFERENCE"
REASON_PROTECTED_UNENFORCEABLE: str = "PROTECTED_PATH_UNENFORCEABLE"
REASON_PROTECTED_DRIFT: str = "PROTECTED_PATH_DRIFT"

#: The frozen protected-path reason strings (:mod:`paa.coder.workspace`).
#: For objects inside the jail the enumeration surfaces the strings
#: :func:`is_protected` returns verbatim; these module-local copies exist
#: for the two classifications it cannot perform — a symlink inside the
#: jail whose resolved target lands under ``PAA_HOME`` outside it
#: (:func:`is_protected` refuses outside targets as jail escapes before
#: protection is ever consulted) and the string-level scan's glob and
#: segment matches. Copied, not imported, per the workspace module's own
#: precedent for frozen strings (``_CONTROL_CHARS``).
_PROTECTED_GIT_REASON = "protected path: git"
_PROTECTED_ENV_REASON = "protected path: env"
_PROTECTED_PAA_HOME_REASON = "protected path: paa-home"

#: Defence-in-depth bounds on model-supplied strings. A shell script larger
#: than this has no legitimate use behind this tool, and an env block of
#: dozens of entries is either a splat attempt or a caller mistake.
_MAX_COMMAND_CHARS: int = 100_000
_MAX_ENV_ENTRIES: int = 64
_MAX_ENV_VALUE_CHARS: int = 8192

#: Portable env-var identifier. Anything else (spaces, ``=``, NUL, leading
#: digit) is refused rather than smuggled into ``SandboxSpec.env`` where a
#: backend would interpret it in an OS-specific way.
_ENV_NAME: re.Pattern[str] = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

#: Schedule of accepted argument names. Anything else is refused so a typo
#: (``timeout`` for ``timeout_seconds``) fails loudly instead of being
#: silently ignored while the call runs with defaults.
_ALLOWED_ARGS: frozenset[str] = frozenset(
    {
        "command",
        "timeout_seconds",
        "env",
        "allow_network",
        "require_network_severance",
    }
)


def shell_executable() -> str:
    """The shell binary for this host: ``pwsh`` on Windows, ``bash`` else."""
    return "pwsh" if IS_WINDOWS else "bash"


def shell_argv(command: str) -> tuple[str, ...]:
    """The frozen argv for one shell script (ADR-0045, D-10).

    The script is a single argv element handed to ``-Command`` / ``-c``;
    no backend passes it through a shell of its own, so metacharacters
    inside the script are shell syntax by *design* (that is what a shell
    tool is) while the argv boundary itself cannot be broken by content.
    """
    if IS_WINDOWS:
        return ("pwsh", "-NoProfile", "-Command", command)
    return ("bash", "-c", command)


def default_sandbox() -> Sandbox:
    """The default backend: subprocess, with capture bounded at the tool cap."""
    return SubprocessSandbox(SandboxSettings(max_capture_bytes=OUTPUT_CAP_BYTES))


def _emit(payload: dict[str, Any]) -> str:
    """Render a payload as the JSON string the loop feeds back to the model."""
    return json.dumps(payload, indent=2, sort_keys=True, default=str)


def _truncate_combined(
    stdout: str, stderr: str, backend_truncated: bool
) -> tuple[str, str, bool]:
    """Enforce the combined 64 KB cap on the UTF-8 encoded payload, stdout first.

    Returns the (possibly shortened) streams and whether anything was cut,
    including cuts the backend already reported. The cap is named
    ``OUTPUT_CAP_BYTES`` and the payload's size is its UTF-8 byte length,
    so the bound is measured on ``encode("utf-8")`` bytes: characters can
    be multi-byte (the backend decodes with ``errors="replace"``), and a
    character-space check would let a multi-byte payload double the byte
    bound with no truncation mark at all. Slicing happens on the encoded
    bytes and each cut stream is decoded back with ``errors="replace"``,
    so a slice landing mid-character degrades to a replacement character
    instead of raising.
    """
    stdout_bytes = stdout.encode("utf-8", "replace")
    stderr_bytes = stderr.encode("utf-8", "replace")
    if len(stdout_bytes) + len(stderr_bytes) <= OUTPUT_CAP_BYTES:
        return stdout, stderr, backend_truncated
    kept_stdout_bytes = stdout_bytes[:OUTPUT_CAP_BYTES]
    room = OUTPUT_CAP_BYTES - len(kept_stdout_bytes)
    kept_stdout = kept_stdout_bytes.decode("utf-8", "replace")
    kept_stderr = (
        stderr_bytes[:room].decode("utf-8", "replace") if room > 0 else ""
    )
    return kept_stdout, kept_stderr, True


def _parse_timeout(value: Any) -> tuple[float | None, str | None]:
    """Validate ``timeout_seconds``: finite, positive, at or under the cap."""
    if isinstance(value, bool):
        return None, "timeout_seconds must be a number, not a boolean"
    number: float | None = None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None, "timeout_seconds must be a number"
    else:
        return None, "timeout_seconds must be a number"
    if not math.isfinite(number):
        return None, "timeout_seconds must be finite"
    if number <= 0:
        return None, "timeout_seconds must be positive"
    if number > MAX_TIMEOUT_SECONDS:
        return None, (
            f"timeout_seconds must not exceed {MAX_TIMEOUT_SECONDS:g}s "
            f"(got {number:g}s)"
        )
    return number, None


def _parse_env(value: Any) -> tuple[dict[str, str] | None, str | None]:
    """Validate the env allowlist without touching the host environment.

    The returned mapping is exactly what the model asked for — the child
    build-up (bootstrap keys plus this allowlist) stays in
    :func:`~paa.sandbox.base.build_child_env`. A host variable the caller
    never names here is absent by construction, not by deny-list
    vigilance. Keys must be portable identifiers; values must be strings
    without NUL. Anything else is refused rather than dropped silently.
    """
    if value is None:
        return {}, None
    if not isinstance(value, Mapping):
        return None, "env must be a mapping of string names to string values"
    if len(value) > _MAX_ENV_ENTRIES:
        return None, f"env must not contain more than {_MAX_ENV_ENTRIES} entries"
    parsed: dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(key, str) or _ENV_NAME.match(key) is None:
            return None, (
                f"env key {key!r} is not a valid environment variable name"
            )
        if not isinstance(item, str):
            return None, f"env[{key!r}] must be a string"
        if "\x00" in item:
            return None, f"env[{key!r}] must not contain a NUL byte"
        if len(item) > _MAX_ENV_VALUE_CHARS:
            return None, (
                f"env[{key!r}] exceeds {_MAX_ENV_VALUE_CHARS} characters"
            )
        parsed[key] = item
    return parsed, None


def _parse_bool(value: Any, field: str) -> tuple[bool | None, str | None]:
    """Validate a boolean argument strictly (no truthy strings)."""
    if isinstance(value, bool):
        return value, None
    return None, f"{field} must be a boolean"


# ---------------------------------------------------------------------------
# Protected-path enforcement: scan, window, backstop (POSIX subprocess
# contract — see the module docstring for the honest boundary of each layer)
# ---------------------------------------------------------------------------


#: Modes the read-only window applies. ``0444`` blocks open-for-write on a
#: file; ``0555`` blocks creation, deletion and rename inside a directory.
#: Neither blocks a same-user ``chmod`` (ownership suffices) — the scan and
#: the drift backstop are the layers that cover mode tampering. The
#: ``0555`` directory binding is POSIX-only: on Windows the ``0444``
#: file pair is still applied (the read-only attribute a ``0444`` chmod
#: sets does bind same-user opens for write) while directories are
#: dropped from the plan — see :func:`_window_chmod_plan`.
_READONLY_FILE_MODE = 0o444
_READONLY_DIR_MODE = 0o555

#: Content-digest cap for the drift probe. Files at or under this size are
#: hashed before and after the call so a backdated-mtime, same-size write
#: is still caught; larger files (``.git`` packfiles) rely on size and
#: mtime, and the residual risk is disclosed in the module docstring.
_DRIFT_DIGEST_CAP_BYTES = 256 * 1024

#: Token split for the reference scan. Shell-ish separators *and* ``=``
#: (assignments and ``--flag=path`` spellings both surface the path half).
#: Quotes are separators too: their content is what gets classified. A
#: backslash is *not* a separator — on POSIX it is a legal filename
#: character (the workspace jail keeps it) — the dequoted scan pass strips
#: escapes instead.
_TOKEN_SPLIT = re.compile(r"[\s|;&<>()'\"`+=]+")

#: Glob metacharacters. A token carrying any of these is matched, both
#: directions, against the protected name forms — ``.e*`` must be refused
#: even though no segment literally equals ``.env``.
_GLOB_CHARS = frozenset("*?[")

#: The protected name forms the glob check matches against (git first, its
#: reason being the more specific one).
_GLOB_CANDIDATES: tuple[tuple[str, str], ...] = (
    (".git", _PROTECTED_GIT_REASON),
    (".env", _PROTECTED_ENV_REASON),
)

#: Sentinel substituted for the child-env spellings of the workspace
#: (``build_child_env`` points ``HOME``, ``TMPDIR``/``TEMP``/``TMP`` at it,
#: so ``$HOME/.env`` in a script *is* a workspace-relative reference).
#: Long enough that a collision with literal script bytes is implausible.
_HOME_MARK = "\x01paa-ws-mark\x01"


class _WindowError(Exception):
    """The read-only window cannot be established or the protected set
    cannot be classified. Always a refusal — never a silent degrade."""


@dataclass(frozen=True, slots=True)
class _ReferenceHit:
    """One protected-path reference found in a script's text.

    ``reason`` is the frozen protected-path reason string (mirroring
    :func:`is_protected`'s return contract); ``token`` is the offending
    script token, surfaced in the payload so the model can see which of
    its own words tripped the scan.
    """

    reason: str
    token: str


@dataclass(frozen=True, slots=True)
class _ProtectedObject:
    """One protected object found in (or reachable from) the workspace.

    ``resolved`` is the canonical target — never a symlink path: links are
    never chmod'd through, the resolved target is the protected object and
    carries the mode. ``outside_workspace`` is True only for a symlink
    inside the jail whose target sits under ``PAA_HOME`` outside it — the
    one clause :func:`is_protected` cannot classify (it refuses outside
    targets as escapes first). ``label`` is the payload-safe spelling
    (workspace-relative POSIX, or ``<paa-home>/…`` — never an absolute
    path in a payload).
    """

    reason: str
    resolved: Path
    outside_workspace: bool
    label: str


@dataclass(frozen=True, slots=True)
class _DriftProbe:
    """The per-object facts the drift backstop compares.

    ``mtime`` and ``size`` are the cheap always-on comparison (our own
    chmods change neither); ``digest`` covers content for regular files at
    or under :data:`_DRIFT_DIGEST_CAP_BYTES` so a backdated-mtime,
    same-size write is still caught. All ``None`` means the object could
    not be probed at all — equal only to another all-``None`` probe, never
    to a real one.
    """

    size: int | None
    mtime_ns: int | None
    digest: str | None


def _enforcement_supported() -> bool:
    """Whether the read-only window can bind a child's writes here at all.

    Both supported platforms have a binding form of the window's file
    clause — POSIX mode bits, and on Windows the read-only attribute a
    ``0444`` chmod sets — and each fails an ordinary same-user
    open-for-write (and each can be cleared by the owner afterwards,
    which is what the scan and the backstop cover). The platform split
    that *does* exist — directory membership binds only on POSIX — is
    handled inside :func:`_window_chmod_plan`, which drops the directory
    pairs on Windows rather than chmod'ing a mark the OS will not
    enforce. This gate stays for a host where neither form binds: a
    window that cannot hold anything is a lie, and the tool refuses it
    outright rather than run under one.
    """
    return os.name in ("posix", "nt")


def _script_tokens(script: str) -> list[str]:
    """Split a script into the candidate tokens the scan classifies."""
    return [token for token in _TOKEN_SPLIT.split(script) if token]


def _segment_reason(segment: str) -> str | None:
    """Classify one path segment (or glob segment) against the set.

    Plain segments mirror ``is_protected``'s matching: the exact (case
    folded) ``.git`` name and the ``.env*`` glob. A segment carrying glob
    metacharacters is matched against the protected name forms in both
    directions — ``.e*`` matches ``.env`` as a pattern, and a bare ``*``
    matches everything, which is exactly the safe direction for a
    defensive refusal.
    """
    folded = segment.casefold()
    if not _GLOB_CHARS & set(segment):
        if folded == ".git":
            return _PROTECTED_GIT_REASON
        if fnmatch.fnmatchcase(folded, ".env*"):
            return _PROTECTED_ENV_REASON
        return None
    for candidate, reason in _GLOB_CANDIDATES:
        if fnmatch.fnmatchcase(candidate, folded) or fnmatch.fnmatchcase(
            folded, candidate
        ):
            return reason
    return None


def _ws_relative_hit(
    rel: str, *, home_parts: tuple[str, ...] | None
) -> _ReferenceHit | None:
    """Classify a workspace-relative path candidate.

    Pure string math on a lexical normalisation — the target may not exist
    and is never touched during a scan. ``..`` segments are dropped before
    matching, so a traversal *out* of the workspace that still names a
    protected segment (``../.env``) is refused: the fs tools refuse that
    spelling at the jail, and refusing the reference here matches that
    posture. The ``a``/``b`` first-segment strip mirrors the git diff
    header convention (``safe_relative_path`` strips the same prefixes),
    so ``+++ b/.git/HEAD`` in a patch's text is caught. Clause order and
    reasons mirror :func:`is_protected` (git, env, paa-home).
    """
    norm = posixpath.normpath(rel)
    if norm in ("", ".", "/"):
        return None
    parts = [p for p in norm.split("/") if p not in ("", ".", "..")]
    if not parts:
        return None
    # git diff headers spell targets with a leading a/ or b/; a patch body
    # is part of the script text, so the header form must classify too.
    alt_parts = parts[1:] if parts[0].casefold() in ("a", "b") else parts
    for candidate_parts in (parts, alt_parts):
        if not candidate_parts:
            continue
        first = _segment_reason(candidate_parts[0])
        if first is not None and candidate_parts[0].casefold() == ".git":
            return _ReferenceHit(first, rel)
    for candidate_parts in (parts, alt_parts):
        for segment in candidate_parts:
            reason = _segment_reason(segment)
            if reason is not None:
                return _ReferenceHit(reason, rel)
    if home_parts is not None:
        folded_home = [p.casefold() for p in home_parts]
        for candidate_parts in (parts, alt_parts):
            head = [p.casefold() for p in candidate_parts[: len(folded_home)]]
            if head == folded_home:
                return _ReferenceHit(_PROTECTED_PAA_HOME_REASON, rel)
    return None


def _reference_hit(
    token: str,
    *,
    resolved_ws: Path,
    resolved_home: Path,
    user_home: Path,
) -> _ReferenceHit | None:
    """Classify one script token as a protected-path reference, or None.

    Readings, in order: an absolute path is checked against the workspace
    root (workspace-relative reading follows) and against the resolved
    ``PAA_HOME``; the child-env spellings ``$HOME``/``$TMPDIR``/``$TMP``
    (the child env points all of those at the workspace on POSIX) and a
    leading ``~`` are read workspace-relative — and a leading ``~`` is
    additionally read against the operator's home when ``PAA_HOME`` lives
    there (pwsh resolves ``~`` to the real home). Anything else is not a
    protected reference: escapes from the jail to non-protected host paths
    are the disclosed ``PROCESS`` boundary this module does not claim.
    """
    if token.startswith("/"):
        norm = posixpath.normpath(token)
        ws_str = str(resolved_ws)
        if norm == ws_str:
            return None
        if norm.startswith(ws_str + "/"):
            return _ws_relative_hit(
                norm[len(ws_str) + 1 :], home_parts=_home_parts(resolved_ws, resolved_home)
            )
        if norm == str(resolved_home) or norm.startswith(str(resolved_home) + "/"):
            return _ReferenceHit(_PROTECTED_PAA_HOME_REASON, token)
        return None
    work = token
    for spelling in ("${HOME}", "$HOME", "${TMPDIR}", "$TMPDIR", "${TMP}", "$TMP"):
        work = work.replace(spelling, _HOME_MARK)
    if _HOME_MARK in work:
        tail = work.rsplit(_HOME_MARK, 1)[1]
        return _ws_relative_hit(
            tail, home_parts=_home_parts(resolved_ws, resolved_home)
        )
    if token.startswith("~"):
        rest = token[1:].lstrip("/\\")
        if (
            resolved_home == user_home or resolved_home.is_relative_to(user_home)
        ) and rest:
            home_rel = resolved_home.relative_to(user_home).as_posix()
            candidate = posixpath.normpath(rest)
            if candidate == home_rel or candidate.startswith(home_rel + "/"):
                return _ReferenceHit(_PROTECTED_PAA_HOME_REASON, token)
        return _ws_relative_hit(
            rest, home_parts=_home_parts(resolved_ws, resolved_home)
        )
    return _ws_relative_hit(token, home_parts=_home_parts(resolved_ws, resolved_home))


def _home_parts(resolved_ws: Path, resolved_home: Path) -> tuple[str, ...] | None:
    """``PAA_HOME``'s workspace-relative segments when it lives inside the
    workspace, else ``None`` (the workspace-relative reading cannot reach
    it)."""
    if resolved_home == resolved_ws:
        return ()  # the whole workspace is protected; the cwd check refuses
    try:
        if not resolved_home.is_relative_to(resolved_ws):
            return None
        return resolved_home.relative_to(resolved_ws).parts
    except ValueError:
        return None


def _scan_protected_references(
    script: str,
    *,
    resolved_ws: Path,
    resolved_home: Path,
) -> _ReferenceHit | None:
    r"""Layer 1: the static refusal scan over the script's text.

    Two passes — the raw text and a dequoted form (quotes and backslashes
    removed) so ``".e"nv`` and ``.\env`` classify as ``.env``. The first
    hit wins. The scan is lexical, not a shell parser: spellings it cannot
    decode (hex escapes, computed indirection) are the runtime layers'
    problem, as the module docstring discloses.
    """
    user_home = Path.home()
    for text in (script, script.replace("\\", "").replace('"', "").replace("'", "")):
        for token in _script_tokens(text):
            hit = _reference_hit(
                token,
                resolved_ws=resolved_ws,
                resolved_home=resolved_home,
                user_home=user_home,
            )
            if hit is not None:
                return hit
    return None


def _object_label(
    resolved: Path, *, resolved_ws: Path, resolved_home: Path
) -> str:
    """The payload-safe spelling of a protected object (never absolute)."""
    if resolved == resolved_ws:
        return "."
    if resolved.is_relative_to(resolved_ws):
        return resolved.relative_to(resolved_ws).as_posix()
    if resolved == resolved_home or resolved.is_relative_to(resolved_home):
        return "<paa-home>/" + resolved.relative_to(resolved_home).as_posix()
    return "<outside>"


def _protected_objects(ws: Workspace) -> list[_ProtectedObject]:
    """Enumerate the protected set the window and backstop enforce.

    The workspace tree is walked without descending through symlinked
    directories (``followlinks=False``), and every entry is classified
    with :func:`is_protected` — which resolves the entry, so a link to a
    protected path inside the jail classifies as protected but is never
    collected as its own object: the resolved target is walked and
    collected by its own entry, and the mode lands on the target. The one
    clause :func:`is_protected` cannot classify is a link whose target
    sits under ``PAA_HOME`` *outside* the jail (it refuses outside targets
    as escapes first); such a target is collected here with the local
    paa-home reason so the window can protect the file's bytes and the
    backstop can probe it. A link to any other outside path is the
    disclosed escape surface, not a protected object. Objects are deduped
    by canonical target and returned sorted for deterministic payloads.
    """
    resolved_ws = ws.root.expanduser().resolve()
    resolved_home = get_settings().home.expanduser().resolve()
    objects: dict[Path, _ProtectedObject] = {}
    for dirpath, dirnames, filenames in os.walk(resolved_ws, followlinks=False):
        for name in (*dirnames, *filenames):
            entry = Path(dirpath) / name
            try:
                resolved = entry.resolve(strict=False)
            except (OSError, RuntimeError, ValueError):
                continue
            outside = False
            reason: str | None
            if entry.is_symlink():
                if resolved == resolved_ws or resolved.is_relative_to(resolved_ws):
                    continue
                if resolved != resolved_home and not resolved.is_relative_to(
                    resolved_home
                ):
                    continue
                reason = _PROTECTED_PAA_HOME_REASON
                outside = True
            else:
                try:
                    classified = is_protected(ws, entry)
                except WorkspaceViolation as exc:
                    raise _WindowError(
                        f"protection classification failed for a workspace entry: "
                        f"{exc.reason}"
                    ) from exc
                if classified is None:
                    continue
                reason = classified
            try:
                resolved.stat()
            except OSError:
                continue  # vanished between walk and stat; the backstop re-walks
            objects.setdefault(
                resolved,
                _ProtectedObject(
                    reason=reason,
                    resolved=resolved,
                    outside_workspace=outside,
                    label=_object_label(
                        resolved, resolved_ws=resolved_ws, resolved_home=resolved_home
                    ),
                ),
            )
    return [objects[key] for key in sorted(objects, key=lambda p: p.as_posix())]


def _window_chmod_plan(obj: _ProtectedObject) -> list[tuple[Path, int]]:
    """The (path, mode) pairs the read-only window applies for one object.

    A protected directory is walked recursively (never through symlinks)
    so every file inside it is read-only, not just the directory
    membership. An outside ``PAA_HOME`` target is protected only when it
    is a regular file: the operator's ``PAA_HOME`` hosts the ledger and
    other live sessions, so an outside directory is never blanket-chmod'd
    — the backstop still probes it.
    """
    try:
        target_mode = obj.resolved.stat().st_mode
    except OSError:
        return []
    if obj.outside_workspace:
        if stat.S_ISDIR(target_mode):
            return []
        return [(obj.resolved, _READONLY_FILE_MODE)]
    if stat.S_ISDIR(target_mode):
        # The directory pairs are POSIX-only: ``0555`` binds membership
        # changes (create/delete/rename) there, while the Windows
        # read-only attribute is not consulted for those operations —
        # chmod'ing a directory on Windows would record a "protected"
        # mark the OS ignores, which is exactly the silent degrade this
        # layer refuses. The files inside keep their ``0444`` pair on
        # both platforms (the attribute does bind file opens for write),
        # and directory-level drift stays the backstop's job on Windows.
        plan = [] if IS_WINDOWS else [(obj.resolved, _READONLY_DIR_MODE)]
        for dirpath, dirnames, filenames in os.walk(obj.resolved, followlinks=False):
            for name in dirnames:
                candidate = Path(dirpath) / name
                if candidate.is_symlink():
                    continue  # never chmod through a link
                if not IS_WINDOWS:
                    plan.append((candidate, _READONLY_DIR_MODE))
            for name in filenames:
                candidate = Path(dirpath) / name
                if candidate.is_symlink():
                    continue
                plan.append((candidate, _READONLY_FILE_MODE))
        return plan
    return [(obj.resolved, _READONLY_FILE_MODE)]


def _apply_readonly_window(objects: list[_ProtectedObject]) -> list[tuple[Path, int]]:
    """Layer 2: apply the window; return the (path, original mode) record.

    Every chmod'd path is recorded *before* the chmod so restoration is
    exact even for a file that was already read-only (its recorded mode is
    restored verbatim). A chmod that fails rolls back everything applied
    so far and raises :class:`_WindowError` — the caller refuses the call
    rather than run half-protected.
    """
    applied: list[tuple[Path, int]] = []
    for obj in objects:
        for path, mode in _window_chmod_plan(obj):
            try:
                original = path.stat().st_mode
                if stat.S_IMODE(original) != mode:
                    os.chmod(path, mode)
                applied.append((path, original))
            except OSError as exc:
                _restore_readonly_window(applied)
                raise _WindowError(f"cannot make {path.name} read-only: {exc}") from exc
    return applied


def _restore_readonly_window(applied: list[tuple[Path, int]]) -> None:
    """Restore the exact original modes, newest first, by ownership.

    A restore failure cannot be fixed from here (it means the protected
    set changed shape mid-call — a child deleted or replaced a protected
    path) and is logged loudly; the drift backstop's re-probe is the layer
    that turns it into a refused result.
    """
    failures: list[str] = []
    for path, original in reversed(applied):
        try:
            os.chmod(path, stat.S_IMODE(original))
        except OSError as exc:
            failures.append(f"{path}: {exc}")
    if failures:
        log.warning(
            "coder.bash.protected_restore_failed",
            count=len(failures),
            first=failures[0][:200],
        )


def _probe_one(path: Path) -> _DriftProbe:
    """Probe one protected object for the drift backstop."""
    try:
        st = path.stat()
    except OSError:
        return _DriftProbe(None, None, None)
    digest = None
    if stat.S_ISREG(st.st_mode) and st.st_size <= _DRIFT_DIGEST_CAP_BYTES:
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            digest = None
    return _DriftProbe(st.st_size, st.st_mtime_ns, digest)


def _probe_objects(objects: list[_ProtectedObject]) -> dict[Path, _DriftProbe]:
    """Probe the enumerated protected set (before and after the call)."""
    return {obj.resolved: _probe_one(obj.resolved) for obj in objects}


def _drift_labels(
    before_objects: list[_ProtectedObject],
    after_objects: list[_ProtectedObject],
    before: dict[Path, _DriftProbe],
    after: dict[Path, _DriftProbe],
) -> list[str]:
    """Layer 3: the labels of protected objects that changed shape.

    A path present before and absent after (deleted), absent before and
    present after (created through an indirection the scan could not
    read), or probed differently either time (written, truncated) is
    drift. Equal all-``None`` probes are not drift — twice-unreadable is
    reported by the enumeration failure path instead.
    """
    labels = {obj.resolved: obj.label for obj in (*before_objects, *after_objects)}
    drifted = [
        path
        for path in set(before) | set(after)
        if before.get(path) != after.get(path)
    ]
    return sorted(labels[path] for path in drifted)


class BashTool:
    """Runs one shell script in the workspace through the sandbox.

    ``workspace`` is the frozen :class:`~paa.coder.workspace.Workspace`;
    the tool never resolves paths itself. Every call jail-then-protects the
    cwd (the frozen order in ADR-0045) and reports the isolation the
    backend actually delivered. On top of the cwd jail, every call enforces
    the protected-path model in the three layers the module docstring
    names — static reference scan, read-only chmod window with exact
    restoration, post-call drift backstop — refusing with
    ``PROTECTED_PATH_REFERENCE`` / ``PROTECTED_PATH_UNENFORCEABLE`` /
    ``PROTECTED_PATH_DRIFT`` respectively. ``sandbox`` defaults to the
    subprocess backend bounded at the output cap; N1.5 may hand in the
    runtime's backend instead, which is how a ``NAMESPACE`` backend makes
    ``allow_network=False`` mean something.
    """

    name: str = BASH_TOOL_NAME
    description: str = (
        "Run a shell command in the workspace through the sandbox "
        "(pwsh on Windows, bash on POSIX). Returns JSON with exit_code, "
        "timed_out, isolation_level, backend and network_severed "
        "(False on a subprocess backend, which cannot sever the host "
        "network), plus stdout/stderr capped at 64KB combined. "
        "protected_paths_enforced is True: scripts referencing a protected "
        "path (.git, .env*, PAA_HOME) are refused before execution, "
        "protected files are made read-only for the duration of the "
        "child, and the protected set is re-probed afterwards (drift "
        "fails the call; on Windows directory membership is caught by "
        "the backstop rather than write-blocked). "
        "Mutating: prompts in ASK mode and is refused in PLAN mode."
    )

    def __init__(
        self, workspace: Workspace, *, sandbox: Sandbox | None = None
    ) -> None:
        self._ws = workspace
        self._sandbox: Sandbox = (
            sandbox if sandbox is not None else default_sandbox()
        )

    def schema(self) -> dict[str, Any]:
        """JSON schema for the model: one required ``command`` string."""
        return {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "minLength": 1,
                    "description": (
                        "The shell script to run (pwsh -Command on Windows, "
                        "bash -c on POSIX). Runs with the workspace as cwd."
                    ),
                },
                "timeout_seconds": {
                    "type": "number",
                    "description": (
                        "Wall-clock budget in seconds. Default 120, maximum 600. "
                        "Invalid values are refused, not clamped."
                    ),
                },
                "env": {
                    "type": "object",
                    "description": (
                        "Explicit allowlist of extra environment variables. "
                        "The host environment is never inherited."
                    ),
                    "additionalProperties": {"type": "string"},
                },
                "allow_network": {
                    "type": "boolean",
                    "description": (
                        "Whether the workload may use the network. Default False. "
                        "On a subprocess backend False cannot be enforced; the "
                        "result reports network_severed=False honestly."
                    ),
                },
                "require_network_severance": {
                    "type": "boolean",
                    "description": (
                        "Refuse unless allow_network=False can actually be "
                        "enforced (NAMESPACE or better). Default False: run "
                        "and report network_severed=False instead. Cannot be "
                        "combined with allow_network=true: that grants the "
                        "network severance is meant to deny, so the request "
                        "is refused as contradictory."
                    ),
                },
            },
            "required": ["command"],
            "additionalProperties": False,
        }

    def capture_pre_manifest(
        self, blob_store: BlobStoreLike, *, effect_id: str
    ) -> tuple[str, str]:
        """Capture the workspace's pre-call manifest, mirror it, store it as a blob.

        The P-103 pre-capture half (build spec §3.5), invoked by the loop's
        journal-ctx build BEFORE the PROPOSED row is written, so the
        ``workspace_manifest_ref``/``workspace_manifest_hash`` pair is
        durable before the shell runs (ledger-before-side-effect, degenerate
        form: the *reference* is the durable thing pre-call). The blob holds
        the canonical ``{"entries": {rel_path: sha256}, "manifest_hash": …}``
        document — relative paths only, digests only, never file content and
        never an absolute path.

        ``effect_id`` is the deterministic id of the ``workspace_drift`` effect
        this call carries (the loop derives it from the call's identity before
        the shell runs — T-103 D1-A: candidate-at-capture, settle-at-outcome).
        The capture ALSO mirrors the tree via :meth:`WorkspaceSnapshot.backup`
        into ``workspace_backup_dir(get_settings().home, effect_id)`` — the
        deterministic ``<paa-home>/workspace-backups/<effect_id>`` rule, so the
        payload never carries an absolute path and a rollback's coarse walk
        derives the same directory from the effect id alone. Writing the mirror
        BEFORE the mutation is what makes the crash-window carry actually
        restorable; a mirror that cannot be written is a capture failure (the
        call is refused, never executed unrestorable — the T-101 discipline).
        Retention expectation: one mirror per shell call (≈ workspace size per
        call) — a re-capture of the same call overwrites the same directory; a
        hash-keyed dedupe is the future lever if that ever matters.

        The post-run drift decision is the loop's settle step (T-103), fed by
        the symmetric :meth:`capture_post_manifest` capability.

        Drift-detection boundary, disclosed (R-W2-003): the manifest is
        content-only over the *included* universe — the manifest-excluded
        paths (:data:`paa.validation.workspace.DEFAULT_EXCLUDES`: ``.git``,
        ``__pycache__``, ``.venv``, caches, …) are invisible to the drift
        decision, so a shell mutating only there mints no effect and a
        mode-only change (chmod) reads as no drift (digests cover content,
        not modes). Repo state stays reported-not-fixed for the git tools;
        the settle's log line is the honest record of what was compared.
        """
        snapshot = WorkspaceSnapshot.capture(self._ws.root)
        if snapshot.skipped:
            log.debug(
                "coder.bash.pre_manifest_skipped",
                count=len(snapshot.skipped),
                paths=list(snapshot.skipped[:5]),
            )
        try:
            snapshot.backup(workspace_backup_dir(get_settings().home, effect_id))
        except (OSError, ValidationError) as exc:
            # A mirror that cannot be written is a capture failure, not a
            # proceed: the same refusal discipline as an uncapturable file
            # prior — the call is denied before PROPOSED, the disk untouched.
            # ``backup`` raises OSError (unwritable target) or ValidationError
            # (a partial mirror must never be trusted for restore).
            raise SandboxError(
                f"the pre-call snapshot backup could not be written: {exc}",
                path=str(self._ws.root),
            ) from exc
        document = canonical_json(
            {
                "entries": dict(snapshot.entries),
                "manifest_hash": snapshot.manifest_hash,
            }
        ).encode("utf-8")
        descriptor = store_blob_bytes(document, blob_store)
        log.debug(
            "coder.bash.pre_manifest",
            files=len(snapshot.entries),
            manifest_hash=snapshot.manifest_hash[:12],
        )
        return str(descriptor["sha256"]), snapshot.manifest_hash

    def capture_post_manifest(self) -> WorkspaceSnapshot:
        """Capture the workspace's post-call manifest (the drift-settle half).

        The symmetric twin of :meth:`capture_pre_manifest`, invoked by the
        loop's settle step AFTER the shell ran and BEFORE the outcome row is
        written (T-103). The post-call state is transient evidence — nothing
        restores from it — so this capture stores no blob and writes no mirror:
        the drift decision is the manifest-hash comparison the loop performs,
        and on drift the confirmed effect's compensation keeps referencing the
        *pre-call* pair.

        Skipped files (unreadable, symlinked) surface in the debug log only,
        exactly as at capture time.
        """
        snapshot = WorkspaceSnapshot.capture(self._ws.root)
        if snapshot.skipped:
            log.debug(
                "coder.bash.post_manifest_skipped",
                count=len(snapshot.skipped),
                paths=list(snapshot.skipped[:5]),
            )
        log.debug(
            "coder.bash.post_manifest",
            files=len(snapshot.entries),
            manifest_hash=snapshot.manifest_hash[:12],
        )
        return snapshot

    def preflight(
        self,
        *,
        allow_network: bool = False,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> dict[str, Any]:
        """What a call this tool would make actually gets, before it runs.

        Mirrors the subprocess backend's own ``preflight()`` vocabulary so
        an operator (or the ledger writer) reads one shape: the effective
        shell, the timeout and output caps, whether the filesystem is
        confined and whether the network is severed. At ``PROCESS`` the
        honest answers are ``False`` for confinement and severance — the
        cwd is jailed, not chrooted, and the host network stack is shared —
        while ``protected_paths_enforced`` is ``True``: the three layers
        the module docstring names run on every call, the window's file
        clause binding through mode bits on POSIX and the read-only
        attribute on Windows, with directory membership a POSIX-only
        prevention that the backstop detects elsewhere.
        """
        isolation = self._sandbox.isolation_level
        severed = (not allow_network) and (isolation >= IsolationLevel.NAMESPACE)
        return {
            "backend": self._sandbox.name,
            "isolation_level": isolation.name,
            "isolation_rank": int(isolation),
            "real_containment": isolation.is_real_containment,
            "network_severed": severed,
            "allow_network": allow_network,
            "filesystem_confined": isolation >= IsolationLevel.NAMESPACE,
            "protected_paths_enforced": PROTECTED_PATHS_ENFORCED,
            "syscall_filtered": isolation >= IsolationLevel.VM,
            "shell": shell_executable(),
            "argv_prefix": ["pwsh", "-NoProfile", "-Command"]
            if IS_WINDOWS
            else ["bash", "-c"],
            "timeout_seconds": timeout_seconds,
            "default_timeout_seconds": DEFAULT_TIMEOUT_SECONDS,
            "max_timeout_seconds": MAX_TIMEOUT_SECONDS,
            "output_cap_bytes": OUTPUT_CAP_BYTES,
            "workspace_cwd": str(self._ws.root),
        }

    async def run(self, arguments: Mapping[str, Any]) -> str:
        """Execute one shell script and return the JSON result for the model.

        Expected failures — bad arguments, a jail or protection refusal, a
        protected-path reference the scan caught, a network-severance
        demand the backend cannot meet, an unenforceable platform, a
        sandbox that cannot start — are returned as JSON with ``ok=False``
        and an ``error`` string, following the runtime-tools convention.
        Success and ordinary command failure (non-zero exit, timeout) are
        normal results with ``ok=True``; the loop must not mistake a
        timed-out command for a tool fault. A drift-backstop failure after
        a real run also returns ``ok=False`` (with the run's transcript
        kept as evidence) — a call that changed a protected path must never
        read as success.
        """
        backend = self._sandbox.name
        isolation = self._sandbox.isolation_level

        def located_error(
            error: str,
            resolved: Path | None,
            *,
            reason: str | None = None,
            timeout: float = DEFAULT_TIMEOUT_SECONDS,
            allow_network: bool = False,
            details: Mapping[str, Any] | None = None,
        ) -> str:
            # ``reason`` carries the frozen protection/jail string when
            # there is one; it duplicates ``error`` only because the jail
            # contract exposes it as a separate ledger field.
            severed = (not allow_network) and (
                isolation >= IsolationLevel.NAMESPACE
            )
            payload: dict[str, Any] = {
                "ok": False,
                "error": error,
                "reason": reason if reason is not None else error,
                "exit_code": None,
                "timed_out": False,
                "killed_reason": None,
                "isolation_level": isolation.name,
                "backend": backend,
                "network_severed": severed,
                "allow_network": allow_network,
                "protected_paths_enforced": PROTECTED_PATHS_ENFORCED,
                "stdout": "",
                "stderr": "",
                "truncated": False,
                "truncated_output": False,
                "duration_ms": 0.0,
                "memory_enforcement": "none",
                "workspace": str(resolved) if resolved is not None else str(self._ws.root),
                "shell": shell_executable(),
                "timeout_seconds": timeout,
            }
            if details:
                payload.update(details)
            log.warning(
                "coder.bash.refused",
                backend=backend,
                isolation_level=isolation.name,
                error=error[:300],
            )
            return _emit(payload)

        unknown = sorted(set(str(k) for k in arguments) - _ALLOWED_ARGS)
        if unknown:
            return located_error(
                "unknown argument(s): " + ", ".join(unknown), None
            )

        raw_command = arguments.get("command")
        if not isinstance(raw_command, str):
            return located_error("command must be a string", None)
        if not raw_command.strip():
            return located_error("command must be non-empty", None)
        if "\x00" in raw_command:
            return located_error("command must not contain a NUL byte", None)
        if len(raw_command) > _MAX_COMMAND_CHARS:
            return located_error(
                f"command exceeds {_MAX_COMMAND_CHARS} characters", None
            )

        raw_timeout = arguments.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)
        timeout, timeout_error = _parse_timeout(raw_timeout)
        if timeout_error is not None or timeout is None:
            assert timeout_error is not None
            return located_error(timeout_error, None)

        env, env_error = _parse_env(arguments.get("env"))
        if env_error is not None or env is None:
            assert env_error is not None
            return located_error(env_error, None, timeout=timeout)

        raw_allow = arguments.get("allow_network", False)
        allow_network, allow_error = _parse_bool(raw_allow, "allow_network")
        if allow_error is not None or allow_network is None:
            assert allow_error is not None
            return located_error(allow_error, None, timeout=timeout)

        raw_require = arguments.get("require_network_severance", False)
        require_severance, require_error = _parse_bool(
            raw_require, "require_network_severance"
        )
        if require_error is not None or require_severance is None:
            assert require_error is not None
            return located_error(require_error, None, timeout=timeout)

        if require_severance and allow_network:
            # The contradictory request: severance exists to deny the network,
            # and allow_network=true grants it. Refused up front instead of
            # silently running with full network access (the result would
            # honestly report network_severed=False, but the call would run).
            return located_error(
                "network severance required but allow_network=true grants the "
                "network; set allow_network=false",
                None,
                timeout=timeout,
                allow_network=allow_network,
            )

        # Jail-then-protect the cwd, in the frozen order. The child runs
        # with the workspace root as its cwd; this is the workspace-root
        # check, not a check of any path inside the script, which the shell
        # states in its own way and a PROCESS backend cannot confine.
        try:
            resolved = assert_inside_workspace(self._ws, self._ws.root)
        except WorkspaceViolation as exc:
            return located_error(
                exc.message,
                None,
                reason=exc.reason,
                timeout=timeout,
                allow_network=allow_network,
            )
        try:
            protected = is_protected(self._ws, resolved)
        except WorkspaceViolation as exc:
            return located_error(
                exc.message,
                resolved,
                reason=exc.reason,
                timeout=timeout,
                allow_network=allow_network,
            )
        if protected is not None:
            return located_error(
                protected,
                resolved,
                reason=protected,
                timeout=timeout,
                allow_network=allow_network,
            )

        # Layer 1: the static refusal scan. Before any process exists, the
        # script's own text is searched for references to the protected set
        # (relative, absolute, ~ / $HOME / $TMPDIR spellings, quoted,
        # backslash-escaped, glob-wildcarded, and the a/ b/ diff-header forms
        # a `git apply` patch carries). Reads and writes are refused alike:
        # the fs tools refuse reads of protected paths too, so the shell tool
        # refuses the reference outright rather than trying to parse shell
        # semantics it cannot trust. Spellings the scan cannot decode fall
        # to the window and the backstop below, not to wishful parsing.
        resolved_home = get_settings().home.expanduser().resolve()
        scan_hit = _scan_protected_references(
            raw_command, resolved_ws=resolved, resolved_home=resolved_home
        )
        if scan_hit is not None:
            return located_error(
                f"script references a protected path ({scan_hit.reason}): "
                f"{scan_hit.token}",
                resolved,
                reason=REASON_PROTECTED_REFERENCE,
                timeout=timeout,
                allow_network=allow_network,
                details={
                    "protected_path_reference": scan_hit.token,
                    "protected_reason": scan_hit.reason,
                },
            )

        network_severed = (not allow_network) and (
            isolation >= IsolationLevel.NAMESPACE
        )
        if require_severance and not allow_network and not network_severed:
            return located_error(
                f"network severance required but backend {backend!r} "
                f"({isolation.name}) cannot enforce allow_network=False; "
                "use a NAMESPACE or better backend",
                resolved,
                timeout=timeout,
                allow_network=allow_network,
            )

        argv = shell_argv(raw_command)
        try:
            spec = SandboxSpec(
                command=argv,
                workspace_path=resolved,
                env=env,
                timeout_seconds=timeout,
                allow_network=allow_network,
            )
        except ValueError as exc:
            return located_error(
                str(exc)[:2000],
                resolved,
                timeout=timeout,
                allow_network=allow_network,
            )

        # Layers 2 and 3 wrap the run: the read-only window (enumerate the
        # protected set, probe it, chmod it read-only; restore exactly in a
        # finally) and, after restoration, the drift backstop. Refusals here
        # are PROTECTED_PATH_UNENFORCEABLE (the platform or a chmod refuses,
        # so the call is denied rather than run unprotected — the
        # refuse-silent-degrade rule) and PROTECTED_PATH_DRIFT (the child
        # changed a protected path despite both earlier layers — a call that
        # did that must never read as success).
        if not _enforcement_supported():
            return located_error(
                "protected-path enforcement is unavailable on this platform; "
                "the shell tool refuses rather than run without it",
                resolved,
                reason=REASON_PROTECTED_UNENFORCEABLE,
                timeout=timeout,
                allow_network=allow_network,
            )
        try:
            objects = _protected_objects(self._ws)
        except _WindowError as exc:
            return located_error(
                f"protected-path enumeration failed: {exc}",
                resolved,
                reason=REASON_PROTECTED_UNENFORCEABLE,
                timeout=timeout,
                allow_network=allow_network,
            )
        probes_before = _probe_objects(objects)
        try:
            applied = _apply_readonly_window(objects)
        except _WindowError as exc:
            return located_error(
                f"protected-path window could not be applied: {exc}",
                resolved,
                reason=REASON_PROTECTED_UNENFORCEABLE,
                timeout=timeout,
                allow_network=allow_network,
            )
        log.debug(
            "coder.bash.protected_window",
            objects=len(objects),
            modes=len(applied),
        )
        try:
            try:
                result = await self._sandbox.run(spec)
            finally:
                _restore_readonly_window(applied)
        except asyncio.CancelledError:
            # The loop's cancel seam (N3.3) cancelled this run. The tree
            # kill belongs to the backend — it owns the child handles —
            # so this arm only names the cancellation and re-raises: the
            # loop journals the FAILED row and propagates the cancel; a
            # fabricated result here would read as a clean timeout. The
            # window was restored by the finally; the drift verdict is
            # skipped — the FAILED row is the record there.
            log.warning(
                "coder.bash.cancelled",
                backend=backend,
                isolation_level=isolation.name,
                timeout_seconds=timeout,
            )
            raise
        except SandboxError as exc:
            # A backend fault is a start failure (pre-child): no drift
            # verdict is owed because no child ran. The window was restored
            # by the finally either way.
            return located_error(
                exc.message,
                resolved,
                timeout=timeout,
                allow_network=allow_network,
            )

        try:
            objects_after = _protected_objects(self._ws)
        except _WindowError as exc:
            return located_error(
                f"the protected set could not be re-probed after the child "
                f"exited: {exc}",
                resolved,
                reason=REASON_PROTECTED_DRIFT,
                timeout=timeout,
                allow_network=allow_network,
            )
        probes_after = _probe_objects(objects_after)
        drift = _drift_labels(objects, objects_after, probes_before, probes_after)
        if drift:
            payload = _result_payload(
                result,
                resolved=resolved,
                timeout=timeout,
                allow_network=allow_network,
            )
            # The run's transcript is kept as evidence: the child DID run;
            # what failed is the protected-path contract it was bound by.
            payload.update(
                {
                    "ok": False,
                    "error": (
                        "protected-path drift detected after the child exited: "
                        + ", ".join(drift)
                    ),
                    "reason": REASON_PROTECTED_DRIFT,
                    "protected_path_drift": drift,
                }
            )
            log.warning(
                "coder.bash.protected_drift",
                backend=backend,
                drift=drift,
                exit_code=result.exit_code,
            )
            return _emit(payload)

        return _emit(
            _result_payload(
                result,
                resolved=resolved,
                timeout=timeout,
                allow_network=allow_network,
            )
        )


def _result_payload(
    result: SandboxResult,
    *,
    resolved: Path,
    timeout: float,
    allow_network: bool,
) -> dict[str, Any]:
    """Turn a sandbox result into the tool's model-facing payload."""
    stdout, stderr, truncated = _truncate_combined(
        result.stdout, result.stderr, result.truncated_output
    )
    log.info(
        "coder.bash.completed",
        backend=result.backend,
        isolation_level=result.isolation_level.name,
        exit_code=result.exit_code,
        timed_out=result.timed_out,
        truncated=truncated,
        duration_ms=round(result.duration_ms, 3),
    )
    return {
        "ok": True,
        "error": None,
        "exit_code": result.exit_code,
        "timed_out": result.timed_out,
        "killed_reason": result.killed_reason,
        "isolation_level": result.isolation_level.name,
        "backend": result.backend,
        "network_severed": bool(
            (not allow_network)
            and (result.isolation_level >= IsolationLevel.NAMESPACE)
        ),
        "allow_network": allow_network,
        "protected_paths_enforced": PROTECTED_PATHS_ENFORCED,
        "stdout": stdout,
        "stderr": stderr,
        "truncated": truncated,
        "truncated_output": truncated,
        "duration_ms": round(result.duration_ms, 3),
        "memory_enforcement": result.memory_enforcement,
        "workspace": str(resolved),
        "shell": shell_executable(),
        "timeout_seconds": timeout,
    }


def build_bash_tool(
    workspace: Workspace, *, sandbox: Sandbox | None = None
) -> BashTool:
    """Build the single ``bash`` tool bound to one workspace."""
    return BashTool(workspace, sandbox=sandbox)


def build_shell_tools(
    workspace: Workspace, *, sandbox: Sandbox | None = None
) -> dict[str, BashTool]:
    """The catalogue dict N1.5 merges into the agent's tools.

    One entry under the frozen name ``bash``. Kept as a factory (rather
    than a module-level singleton) because the workspace binds the tool to
    one tree, and a tool bound to the wrong tree must not be reusable.
    """
    return {"bash": BashTool(workspace, sandbox=sandbox)}


def preflight_shell(
    workspace: Workspace,
    *,
    sandbox: Sandbox | None = None,
    allow_network: bool = False,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """One-shot preflight for operators: what would a call here get?"""
    return BashTool(workspace, sandbox=sandbox).preflight(
        allow_network=allow_network,
        timeout_seconds=timeout_seconds,
    )
