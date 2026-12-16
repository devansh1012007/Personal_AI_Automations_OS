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

The protected-path model gets the same honesty, as an explicit
``protected_paths_enforced`` flag on every payload. The fs and git tools
jail-then-protect each path a call names; a shell script is shell syntax
by design, so the tool jail-then-protects only the *cwd* and cannot know
what paths the script itself names — and no backend (``PROCESS`` or
``NAMESPACE``) denies access to a protected path inside the mounted
workspace either. The flag is therefore ``False`` everywhere today; it
exists so an operator reading a payload never has to infer that "the
bash tool passed the jail" means only "the cwd passed the jail". If a
backend one day enforces the protected-path model for shell children,
this is the value that flips — and the payloads stay honest without a
schema change.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
from collections.abc import Mapping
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
#: protected paths (``.git``, ``.env*``, ``PAA_HOME``). It is not, and this
#: constant exists to say so in every payload instead of leaving an
#: operator (or the ledger reader) to infer it. The tool jail-then-protects
#: only the *cwd*; the script string is the owner-chosen surface, and no
#: backend — ``PROCESS`` or ``NAMESPACE`` — denies a shell child access to
#: a protected path inside the mounted workspace. ``False`` is the honest
#: value at every isolation level the tree ships. A backend that one day
#: enforces the protected-path model for shell children flips this flag,
#: and every payload becomes truthful about it without a schema change.
PROTECTED_PATHS_ENFORCED: bool = False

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


class BashTool:
    """Runs one shell script in the workspace through the sandbox.

    ``workspace`` is the frozen :class:`~paa.coder.workspace.Workspace`;
    the tool never resolves paths itself. Every call jail-then-protects the
    cwd (the frozen order in ADR-0045) and reports the isolation the
    backend actually delivered. ``sandbox`` defaults to the subprocess
    backend bounded at the output cap; N1.5 may hand in the runtime's
    backend instead, which is how a ``NAMESPACE`` backend makes
    ``allow_network=False`` mean something.
    """

    name: str = BASH_TOOL_NAME
    description: str = (
        "Run a shell command in the workspace through the sandbox "
        "(pwsh on Windows, bash on POSIX). Returns JSON with exit_code, "
        "timed_out, isolation_level, backend and network_severed "
        "(False on a subprocess backend, which cannot sever the host "
        "network), plus stdout/stderr capped at 64KB combined. "
        "protected_paths_enforced is False: only the cwd is jailed — the "
        "script itself can name any path this host can reach. "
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
        honest answers are all ``False`` — this method exists so nobody
        has to infer that from a docstring.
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
        network-severance demand the backend cannot meet, a sandbox that
        cannot start — are returned as JSON with ``ok=False`` and an
        ``error`` string, following the runtime-tools convention. Success
        and ordinary command failure (non-zero exit, timeout) are normal
        results with ``ok=True``; the loop must not mistake a timed-out
        command for a tool fault.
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
        try:
            result = await self._sandbox.run(spec)
        except asyncio.CancelledError:
            # The loop's cancel seam (N3.3) cancelled this run. The tree
            # kill belongs to the backend — it owns the child handles —
            # so this arm only names the cancellation and re-raises: the
            # loop journals the FAILED row and propagates the cancel; a
            # fabricated result here would read as a clean timeout.
            log.warning(
                "coder.bash.cancelled",
                backend=backend,
                isolation_level=isolation.name,
                timeout_seconds=timeout,
            )
            raise
        except SandboxError as exc:
            return located_error(
                exc.message,
                resolved,
                timeout=timeout,
                allow_network=allow_network,
            )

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
