"""Filesystem write tools — journals, hash-verified, rollback-capable (ADR-0045).

Three tools — ``write_file``, ``edit_file`` (``old_str`` exactly once)
and ``apply_patch`` — and one rule: every write goes through
``UnifiedDiffValidator.dry_run`` then ``PatchApplier.apply``. A direct
write path is rejected on purpose (ADR-0045 D-3): a second write
surface would double the audit and recovery problem, so the applier
that already journals exact prior bytes, writes atomically and unwinds
on failure is the only way bytes reach the tree.

The guarantees the callers get:

- **Jail, then protect, then touch.** Every path is resolved by
  ``assert_inside_workspace`` and only then classified by
  ``is_protected`` (the frozen order). A refusal surfaces the frozen
  reason string (``path escapes the workspace jail`` /
  ``protected path: git`` / ``protected path: env`` /
  ``protected path: paa-home``) as a JSON error value, and the disk
  is not touched.
- **Hash-verified at apply.** ``dry_run`` records ``prior_sha256``
  per file and ``PatchApplier.apply`` re-verifies it against the file
  as it stands now (prior-hash fix, N1.2). A file changed between
  plan and apply refuses and unwinds instead of being clobbered.
- **The patch SHA is the identity.** Every success payload carries
  ``patch_sha256`` equal to ``compute_patch_sha256`` of the patch
  that was applied, and ``PatchJournal`` entries are kept per session
  in memory (``FsWriteSession.journals``) — ledger persistence is
  Wave 2.
- **Encoding is explicit.** New content must be UTF-8 text without a
  NUL; prior files that are binary (NUL) or not valid UTF-8 are
  refused, never patched as text. BOM is preserved on edit (matched
  in BOM-free space), CRLF is preserved when modifying a CRLF file
  (the planner re-joins with the file's own newline) and new files
  are created LF — a diff line cannot carry a trailing CR through
  the patch wire format, so a new file has no CRLF to preserve yet.

Errors are returned as JSON values (``{"ok": false, ...}``), matching
``runtime_tools``: the loop feeds a tool's return string back to the
model, so a refusal the model can reason about beats a traceback it
has to interpret. Tool names ``write_file`` / ``edit_file`` /
``apply_patch`` match ``DEFAULT_MUTATING_TOOLS`` globs, so PLAN
refuses them and ASK prompts for them.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import structlog

from paa.coder.workspace import (
    Workspace,
    WorkspaceViolation,
    assert_inside_workspace,
    is_protected,
    resolve_workspace,
)
from paa.core.errors import ValidationError
from paa.effects.files import (
    CaptureDecision,
    capture_prior_for_mutation,
    per_path_lock,
)
from paa.effects.spec import (
    CompensationAction,
    CompensationSpec,
    EffectKind,
    EffectSpec,
)
from paa.ledger.events import BlobStoreLike
from paa.validation.patch import (
    PatchAction,
    PatchApplier,
    PatchJournal,
    PatchPlan,
    UnifiedDiffValidator,
    safe_relative_path,
)

__all__ = [
    "MAX_CONTENT_BYTES",
    "MAX_PATCH_BYTES",
    "ApplyPatchTool",
    "EditFileTool",
    "FsWriteSession",
    "WriteFileTool",
    "build_fs_write_tools",
    "plan_file_effect",
]

log = structlog.get_logger(__name__)

#: Size ceiling for one file's new content (bytes after UTF-8 encoding).
#: Writes above it are refused, never truncated — truncating user
#: content would be silent corruption. 256 KiB is far above a coding
#: session's single edit and far below anything that would make the
#: whole-file hunk synthesis or the in-memory journal unbounded.
MAX_CONTENT_BYTES = 256 * 1024

#: Size ceiling for one patch's text (bytes after UTF-8 encoding).
MAX_PATCH_BYTES = 256 * 1024

_BOM = "\ufeff"
_NO_NEWLINE = "\\ No newline at end of file\n"


class _ToolError(Exception):
    """An expected refusal — bad arguments, jail/protect denial, a plan
    that does not apply, an over-limit input. Caught inside ``run`` and
    returned as a JSON error value; never raised out of a tool."""

    def __init__(self, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.message = message
        self.extra: dict[str, Any] = extra


class FsWriteSession:
    """One session's write state: workspace, planner, applier, journals.

    The session is the journal scope the brief freezes for Wave 1:
    every applied patch appends its :class:`PatchJournal` here, in
    order, and ``rollback_all`` unwinds them in reverse (the same
    innermost-first order ``PatchApplier.rollback`` uses inside one
    patch). Ledger persistence of the ``patch_sha256`` is Wave 2;
    until then this list is the recoverable record.
    """

    def __init__(
        self,
        workspace: Workspace,
        *,
        validator: UnifiedDiffValidator | None = None,
        applier: PatchApplier | None = None,
    ) -> None:
        self.workspace = workspace
        self.validator = validator or UnifiedDiffValidator()
        self.applier = applier or PatchApplier()
        self.journals: list[PatchJournal] = []
        #: The patch text of the most recent successful apply, kept so
        #: callers (and tests) can verify ``patch_sha256`` against
        #: ``compute_patch_sha256`` without re-deriving the synthesis.
        self.last_patch_text: str | None = None

    def record(self, patch_text: str, journal: PatchJournal) -> None:
        """Append one applied patch to the session journal."""
        self.journals.append(journal)
        self.last_patch_text = patch_text

    def rollback_all(self) -> list[str]:
        """Unwind every recorded journal, newest first. Returns touched
        paths across all journals (a path may appear more than once)."""
        touched: list[str] = []
        for journal in reversed(self.journals):
            self.applier.rollback(journal)
            touched.extend(journal.touched_paths)
        return touched


def build_fs_write_tools(
    workspace: Workspace | Path | str,
    *,
    session: FsWriteSession | None = None,
) -> dict[str, Any]:
    """The three write tools bound to one workspace (and session).

    ``workspace`` is the frozen value: a :class:`Workspace`, or a path
    (``Path``/``str``) wrapped as ``Workspace(root=...)`` — the
    jail re-resolves defensively, so a directly constructed root still
    jails correctly. Pass ``session`` to share one journal across the
    three tools (the default) or to inject a fake planner/applier.

    Every tool jails against ``session.workspace``, so a ``session``
    bound to a different tree than the ``workspace`` argument would
    silently make the ``workspace`` argument dead — all writes would
    land in the session's tree. That disagreement is refused, not
    honoured silently.
    """
    ws = workspace if isinstance(workspace, Workspace) else _as_workspace(workspace)
    if session is not None and session.workspace != ws:
        raise ValueError(
            "session is bound to a different workspace than the workspace argument"
        )
    sess = session or FsWriteSession(ws)
    tools: list[WriteFileTool | EditFileTool | ApplyPatchTool] = [
        WriteFileTool(sess),
        EditFileTool(sess),
        ApplyPatchTool(sess),
    ]
    return {tool.name: tool for tool in tools}


#: The tools :func:`plan_file_effect` can capture a prior state for. One
#: effect per mutating call — the multi-file boundary is disclosed below.
_FILE_EFFECT_TOOLS = frozenset({"write_file", "edit_file", "apply_patch"})


def plan_file_effect(
    workspace: Workspace,
    tool: str,
    arguments: Mapping[str, Any],
    blob_store: BlobStoreLike | None,
    *,
    lineage: str,
    session_id: str,
    call_id: str,
    seq: int,
    require_rollback: bool = False,
) -> EffectSpec | None:
    """Capture the prior state one mutating call is about to overwrite.

    The producer half of the loop's capture seam (build spec §1.5 Option
    B): called BEFORE the PROPOSED row is written, so the effect is
    durable before permission, ASK and execution. Returns the effect the
    call will carry, or ``None`` when no effect applies:

    * ``blob_store`` is ``None`` — a journal-less or store-less loop
      produces no effects (the pre-bump behavior);
    * the arguments do not name a usable path (the tool will refuse with
      its own precise reason; no effect, no capture waste);
    * ``edit_file``/``apply_patch`` targets that cannot mutate (absent
      file, multi-file patch, a patch that does not apply cleanly — the
      multi-file boundary is the disclosed D-b one: one optional
      ``effect`` key cannot carry a spec per touched file, so a
      multi-file patch mints no effect rather than lying about coverage);
    * a read-only or unknown tool.

    Raises :class:`~paa.core.errors.SandboxError` (and ``OSError``) when
    a state that MUST be captured cannot be: a target that exists but is
    not a regular file, an unreadable prior — and, under a
    rollback-required posture (:attr:`require_rollback`), a prior state
    over the capture cap (:class:`~paa.effects.files.CaptureCapExceeded`,
    the two-branch decision's refusal half). The caller (the loop) treats
    a capture failure as a refusal — a mutation without a captured
    prior is exactly the lost-undo bug class the producer exists to kill
    — never as a silent proceed. Under any other posture an over-cap
    prior *proceeds*: the mutation happens and its effect is recorded
    :attr:`~paa.effects.spec.EffectKind.IRREVERSIBLE` (the decision's
    named ``irreversible_reason`` rides the mint log
    ``coder.effect_irreversible`` — the frozen v2 payload has no reason
    slot). No posture is representable in production yet (the
    ``require_rollback`` field is the profiles module's deferred campaign
    item), so the parameter defaults to the
    non-rollback-required branch: today every call site records the
    honest irreversible marker instead of denying the write — the
    interim deny-always R-W2-001 removed.

    The capture-to-mutate window the producer owns — the dry-run's
    prior read and the capture's read, through the spec's mint — runs
    under the target's :func:`~paa.effects.files.per_path_lock`, so a
    concurrent paa capture or compensation on the same path cannot
    interleave its half-state with this plan's reads. The window from
    this plan to the tool's own apply (an await the loop owns) is closed
    by the applier's prior-hash re-verification instead of a held lock:
    holding a threading lock across the loop's awaits would deadlock
    same-path async tasks, so the lock composes the window this function
    spans and the applier refuses any file that moved since the plan.
    """
    if blob_store is None or tool not in _FILE_EFFECT_TOOLS:
        return None

    if tool in ("write_file", "edit_file"):
        raw_path = arguments.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            return None
        try:
            _resolved, relative = _jail(workspace, raw_path)
        except _ToolError:
            # A path the tool itself will refuse (escape, protected): no
            # capture waste, and the tool's frozen reason stands.
            return None
        if tool == "edit_file" and not _resolved.is_file():
            # An edit cannot mutate anything but an existing regular file;
            # the tool refuses the rest. (write_file does NOT take this
            # early-out: a directory at the target is a state no effect
            # can capture honestly — the SandboxError below refuses the
            # call instead of letting it near the planner.)
            return None
        with per_path_lock(workspace.root, relative):
            decision = capture_prior_for_mutation(
                workspace.root,
                relative,
                blob_store,
                require_rollback=require_rollback,
            )
        kind = EffectKind.FILE_WRITE if tool == "write_file" else EffectKind.FILE_EDIT
        return _effect_for_decision(
            lineage, seq, kind, decision,
            session_id=session_id, call_id=call_id, path=relative,
        )

    # apply_patch: plan the patch to learn what it touches. The dry run
    # reads priors but writes nothing — the same planner the tool itself
    # will run, so "plans cleanly here" is the same predicate the tool
    # applies before touching the disk.
    patch = arguments.get("patch")
    if not isinstance(patch, str) or not patch:
        return None
    try:
        _check_patch_bytes(patch)
    except _ToolError:
        return None
    plan = UnifiedDiffValidator().dry_run(patch, workspace.root)
    if plan.rejected or not plan.ok or len(plan.entries) != 1:
        # Multi-file (D-b boundary), unclean, or rejected: no per-file
        # effect. The tool refuses the unclean ones; a clean multi-file
        # patch still lands — with no effect, honestly recorded here.
        return None
    entry = plan.entries[0]
    try:
        _jail_resolved(workspace, workspace.root / Path(entry.relative_path))
    except _ToolError:
        return None
    if entry.action is PatchAction.DELETE:
        with per_path_lock(workspace.root, entry.relative_path):
            decision = capture_prior_for_mutation(
                workspace.root,
                entry.relative_path,
                blob_store,
                require_rollback=require_rollback,
                for_delete=True,
            )
        kind = EffectKind.FILE_DELETE
    elif entry.action is PatchAction.MODIFY:
        with per_path_lock(workspace.root, entry.relative_path):
            decision = capture_prior_for_mutation(
                workspace.root,
                entry.relative_path,
                blob_store,
                require_rollback=require_rollback,
            )
        kind = EffectKind.FILE_EDIT
    else:  # CREATE — a creation compensates by removal; no bytes to store
        compensation = CompensationSpec(
            action=CompensationAction.REMOVE, path=entry.relative_path
        )
        kind = EffectKind.FILE_WRITE
        return EffectSpec.for_tool_call(
            lineage, seq, kind, compensation, session_id=session_id, call_id=call_id
        )
    return _effect_for_decision(
        lineage, seq, kind, decision,
        session_id=session_id, call_id=call_id, path=entry.relative_path,
    )


def _effect_for_decision(
    lineage: str,
    seq: int,
    kind: EffectKind,
    decision: CaptureDecision,
    *,
    session_id: str,
    call_id: str,
    path: str,
) -> EffectSpec:
    """Mint the effect the two-branch decision names (the seam's caller).

    The compensable branch returns the spec carrying the captured prior;
    the irreversible branch (an over-cap prior under a
    non-rollback-required posture) records the honest marker with the
    decision's reason in the mint log — the frozen v2 payload has no
    reason slot, so the log is where the operator reads why.
    """
    if decision.compensation is not None:
        return EffectSpec.for_tool_call(
            lineage, seq, kind, decision.compensation, session_id=session_id, call_id=call_id
        )
    log.info(
        "coder.effect_irreversible",
        path=path,
        kind=kind.value,
        reason=decision.irreversible_reason,
    )
    return EffectSpec.for_tool_call(
        lineage, seq, EffectKind.IRREVERSIBLE, None, session_id=session_id, call_id=call_id
    )


def _as_workspace(workspace: Path | str) -> Workspace:
    raw = workspace if isinstance(workspace, str) else str(workspace)
    if isinstance(workspace, str):
        return Workspace(root=resolve_workspace(raw))
    # A Path root is already a directory the caller named: wrap it
    # directly (resolve_workspace would demand a str). The jail still
    # canonicalises on every check, so this is not a weaker root.
    return Workspace(root=workspace)


class WriteFileTool:
    """Create or fully overwrite one text file."""

    name = "write_file"
    description = (
        "Write text content to a file in the workspace, creating it if it "
        "does not exist or fully replacing it if it does. The content is "
        "written exactly as given (UTF-8). This is a mutating tool: it "
        "prompts in ASK mode and is refused in PLAN mode."
    )

    def __init__(self, session: FsWriteSession) -> None:
        self._session = session

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Workspace-relative path, e.g. 'src/app.py'.",
                },
                "content": {
                    "type": "string",
                    "description": "Full new content, written exactly as given.",
                },
            },
            "required": ["path", "content"],
            "additionalProperties": False,
        }

    async def run(self, arguments: Mapping[str, Any]) -> str:
        try:
            raw_path = _require_path(arguments)
            content = _require_text(arguments, "content", allow_empty=True)
            resolved, relative = _jail(self._session.workspace, raw_path)
            _encode_new_content(content, relative)
            if resolved.is_file():
                old_lines, _old_trailing = _split_lines(
                    _normalise(_read_prior_text(resolved, relative))
                )
                new_lines, new_trailing = _split_lines(_normalise(content))
                patch_text = _whole_file_patch(
                    relative, "MODIFY", old_lines, new_lines, new_trailing
                )
            else:
                # Either a new file, or an existing non-file (a directory
                # the planner will refuse as "already exists"): the CREATE
                # synthesis covers both, and the refusal is the planner's.
                new_lines, new_trailing = _split_lines(_normalise(content))
                patch_text = _whole_file_patch(relative, "CREATE", [], new_lines, new_trailing)
            return _emit(_execute(self._session, patch_text, self.name, relative))
        except _ToolError as exc:
            return _emit(_error(self.name, exc))


class EditFileTool:
    """Replace the single occurrence of ``old_str`` with ``new_str``."""

    name = "edit_file"
    description = (
        "Replace exactly one occurrence of old_str with new_str in an "
        "existing text file. old_str must match exactly once: zero or "
        "multiple matches fail without writing anything. This is a "
        "mutating tool: it prompts in ASK mode and is refused in PLAN mode."
    )

    def __init__(self, session: FsWriteSession) -> None:
        self._session = session

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Workspace-relative path of an existing file.",
                },
                "old_str": {
                    "type": "string",
                    "description": "Text to replace. Must occur exactly once.",
                },
                "new_str": {
                    "type": "string",
                    "description": "Replacement text. May be empty (a deletion).",
                },
            },
            "required": ["path", "old_str", "new_str"],
            "additionalProperties": False,
        }

    async def run(self, arguments: Mapping[str, Any]) -> str:
        try:
            raw_path = _require_path(arguments)
            old_str = _require_text(arguments, "old_str", allow_empty=False)
            new_str = _require_text(arguments, "new_str", allow_empty=True)
            resolved, relative = _jail(self._session.workspace, raw_path)
            if not resolved.is_file():
                if resolved.is_dir():
                    raise _ToolError(f"path is not a file: {relative}")
                raise _ToolError(f"file does not exist: {relative}")
            prior_text = _read_prior_text(resolved, relative)
            has_bom = prior_text.startswith(_BOM)
            body = prior_text[len(_BOM) :] if has_bom else prior_text
            normalised_body = _normalise(body)
            old_normalised = _normalise(old_str)
            count = normalised_body.count(old_normalised)
            if count == 0:
                raise _ToolError(f"old_str not found in {relative}")
            if count > 1:
                raise _ToolError(
                    f"old_str matched {count} times in {relative}; must match exactly once"
                )
            new_body = normalised_body.replace(old_normalised, _normalise(new_str), 1)
            new_full = (_BOM + new_body) if has_bom else new_body
            # The result must clear the same gate write_file applies to new
            # content (MAJOR-2): without this check one edit could grow a
            # file far past MAX_CONTENT_BYTES, past the memory/journal
            # bound, and the bloated file would then be uneditable (the
            # read side refuses over-limit priors). The NUL check rides
            # along: edit composes text the caller supplied, and a NUL
            # reaching disk would land a file the read side refuses as
            # binary.
            _encode_new_content(new_full, relative)
            old_lines, _old_trailing = _split_lines(_normalise(prior_text))
            new_lines, new_trailing = _split_lines(_normalise(new_full))
            patch_text = _whole_file_patch(relative, "MODIFY", old_lines, new_lines, new_trailing)
            return _emit(_execute(self._session, patch_text, self.name, relative))
        except _ToolError as exc:
            return _emit(_error(self.name, exc))


class ApplyPatchTool:
    """Apply a caller-supplied unified diff."""

    name = "apply_patch"
    description = (
        "Apply a unified-diff patch to the workspace. Every file in "
        "the patch is jailed and checked against the protected set "
        "before any file is written, and the patch refuses as a whole "
        "if any file is denied or any hunk does not apply. This is a "
        "mutating tool: it prompts in ASK mode and is refused in PLAN mode."
    )

    def __init__(self, session: FsWriteSession) -> None:
        self._session = session

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "patch": {
                    "type": "string",
                    "description": "A unified diff with ---/+++ headers and @@ hunks.",
                },
            },
            "required": ["patch"],
            "additionalProperties": False,
        }

    async def run(self, arguments: Mapping[str, Any]) -> str:
        try:
            patch = _require_text(arguments, "patch", allow_empty=False)
            _check_patch_bytes(patch)
            return _emit(_execute(self._session, patch, self.name, None))
        except _ToolError as exc:
            return _emit(_error(self.name, exc))


# ---------------------------------------------------------------------------
# Argument + jail helpers
# ---------------------------------------------------------------------------


def _require_path(arguments: Mapping[str, Any]) -> str:
    value = arguments.get("path")
    if not isinstance(value, str) or not value.strip():
        raise _ToolError("path must be a non-empty string")
    return value


def _require_text(arguments: Mapping[str, Any], field_name: str, *, allow_empty: bool) -> str:
    value = arguments.get(field_name)
    if not isinstance(value, str):
        raise _ToolError(f"{field_name} must be a string")
    if not allow_empty and value == "":
        raise _ToolError(f"{field_name} must be a non-empty string")
    return value


def _jail(workspace: Workspace, raw_path: str) -> tuple[Path, str]:
    """Jail-then-protect one path. Returns (resolved, workspace-relative
    POSIX path) — the relative form the synthesized diff header needs,
    derived from the canonical resolved path, never from the raw string
    (a raw ``a/../b`` is inside the workspace but is not a legal diff
    path)."""
    resolved = _jail_resolved(workspace, workspace.root / Path(raw_path))
    try:
        canonical_root = workspace.root.expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        raise _ToolError("path escapes the workspace jail") from None
    try:
        relative = resolved.relative_to(canonical_root)
    except ValueError:
        raise _ToolError("path escapes the workspace jail") from None
    posix = relative.as_posix()
    if posix != posix.strip():
        # The synthesized diff header round-trips through
        # ``UnifiedDiffValidator.parse`` (which strips the ---/+++ names)
        # and ``safe_relative_path``, so a relative path with leading or
        # trailing whitespace would silently land on the stripped twin
        # file — a wrong-file write/edit. The whitespace-exact name is a
        # legal POSIX filename (the jail deliberately keeps it), but the
        # patch wire format cannot carry it, so the request is refused
        # before any diff is synthesized.
        raise _ToolError("path cannot be represented by the patch wire format")
    return resolved, posix


def _jail_resolved(workspace: Workspace, candidate: Path) -> Path:
    """Assert containment, then protection, on an already-joined path."""
    try:
        resolved = assert_inside_workspace(workspace, candidate)
        reason = is_protected(workspace, resolved)
    except WorkspaceViolation as exc:
        raise _ToolError(exc.reason) from exc
    if reason is not None:
        raise _ToolError(reason)
    return resolved


def _read_prior_text(resolved: Path, relative: str) -> str:
    """Read a prior file's text, refusing binary, non-UTF-8 and
    over-size content. The size is stat-checked before the read so a
    hostile multi-gigabyte file is not first loaded into memory."""
    try:
        size = resolved.stat().st_size
    except OSError as exc:
        raise _ToolError(f"cannot read {relative}: {exc}") from exc
    if size > MAX_CONTENT_BYTES:
        raise _ToolError(
            f"file exceeds the read limit: {relative} is {size} bytes",
            limit=str(MAX_CONTENT_BYTES),
            size=str(size),
            limit_exceeded=True,
        )
    try:
        data = resolved.read_bytes()
    except OSError as exc:
        raise _ToolError(f"cannot read {relative}: {exc}") from exc
    if b"\x00" in data:
        raise _ToolError(f"binary files are refused: {relative} contains a NUL byte")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise _ToolError(
            f"binary or non-UTF-8 file refused: {relative} is not valid UTF-8"
        ) from None


def _encode_new_content(content: str, relative: str) -> bytes:
    """Validate new content as writable text. Returns its UTF-8 bytes."""
    if "\x00" in content:
        raise _ToolError("binary content refused: content contains a NUL byte")
    try:
        data = content.encode("utf-8")
    except UnicodeEncodeError:
        raise _ToolError("content is not valid UTF-8 text") from None
    if len(data) > MAX_CONTENT_BYTES:
        raise _ToolError(
            f"content exceeds the write limit: {len(data)} bytes",
            limit=str(MAX_CONTENT_BYTES),
            size=str(len(data)),
            limit_exceeded=True,
        )
    return data


def _check_patch_bytes(patch: str) -> None:
    try:
        data = patch.encode("utf-8")
    except UnicodeEncodeError:
        raise _ToolError("patch is not valid UTF-8 text") from None
    if len(data) > MAX_PATCH_BYTES:
        raise _ToolError(
            f"patch exceeds the size limit: {len(data)} bytes",
            limit=str(MAX_PATCH_BYTES),
            size=str(len(data)),
            limit_exceeded=True,
        )


# ---------------------------------------------------------------------------
# Diff synthesis + the shared dry-run/apply path
# ---------------------------------------------------------------------------


def _normalise(text: str) -> str:
    """Collapse line endings the way the patch wire format does, so the
    split/count/replace in this module agrees with the planner's model."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _split_lines(text: str) -> tuple[list[str], bool]:
    """Split normalised text into (lines, had_trailing_newline) — the
    planner's own model, including the empty-file case (TASK-2: an empty
    prior has zero lines, not one phantom empty line)."""
    if text == "":
        return [], False
    had_trailing = text.endswith("\n")
    lines = text.split("\n")
    if had_trailing:
        lines.pop()
    return lines, had_trailing


def _whole_file_patch(
    relative: str,
    action: str,
    old_lines: list[str],
    new_lines: list[str],
    new_has_trailing: bool,
) -> str:
    """Synthesize a single-hunk whole-file diff. The removed lines are
    the complete prior content and the added lines the complete new
    content, so the planner's exact-content location is a plain check
    at the top of the file. The no-newline marker preserves content
    that intentionally has no trailing newline."""
    no_newline = _NO_NEWLINE if new_lines and not new_has_trailing else ""
    new_start = 1 if new_lines else 0
    if action == "CREATE":
        header = (
            "--- /dev/null\n"
            f"+++ b/{relative}\n"
            f"@@ -0,0 +{new_start},{len(new_lines)} @@\n"
        )
        body = "".join(f"+{line}\n" for line in new_lines)
        return header + body + no_newline
    old_start = 1 if old_lines else 0
    header = (
        f"--- a/{relative}\n"
        f"+++ b/{relative}\n"
        f"@@ -{old_start},{len(old_lines)} +{new_start},{len(new_lines)} @@\n"
    )
    body = "".join(f"-{line}\n" for line in old_lines)
    body += "".join(f"+{line}\n" for line in new_lines)
    return header + body + no_newline


def _protect_declared(session: FsWriteSession, patch_text: str) -> None:
    """Jail-then-protect every path a patch declares, before planning.

    ``dry_run`` hunk-matches each MODIFY/DELETE target against the file's
    prior bytes, so a protected path that reached planning would leak a
    content-match oracle: a guessed line that matches yields the frozen
    ``protected path`` refusal while a wrong guess yields a hunk-level
    ``does not apply cleanly`` reason. Refusing on the declared paths
    alone — before any file is read — keeps the refusal frozen whatever
    the patch guesses. Parse failures and jail escapes are left to
    ``dry_run``, which refuses them without reading any file.
    """
    try:
        file_patches = session.validator.parse(patch_text)
    except ValidationError:
        return  # dry_run re-parses and refuses; no file is read for it
    for file_patch in file_patches:
        try:
            relative = safe_relative_path(file_patch.path, session.workspace.root)
        except ValidationError:
            continue  # an escape is dry_run's rejection, not a read
        _jail_resolved(session.workspace, session.workspace.root / relative)


def _check_target_sizes(session: FsWriteSession, patch_text: str) -> None:
    """Stat-check every prior-reading patch target before ``dry_run`` reads it.

    The planner (``paa/validation/patch.py::_plan_file``) reads each
    MODIFY/DELETE target whole — ``target.read_bytes()`` — with no size
    bound of its own, so this module's memory-bound invariant is enforced
    here, at the only caller that hands the planner model-supplied patch
    text: a multi-gigabyte file ``bash`` created must not be loaded into
    the in-process planner (three times over: bytes, decoded text, line
    list). A target over ``MAX_CONTENT_BYTES`` is refused before any
    read — the same bound and the same refusal shape ``_read_prior_text``
    gives the single-path tools. CREATE targets are never read by the
    planner and need no check; parse failures and path escapes stay
    ``dry_run``'s rejections, and an unreadable target is handed over
    too (the planner plans the same refusal without needing the size).
    """
    try:
        file_patches = session.validator.parse(patch_text)
    except ValidationError:
        return  # dry_run re-parses and refuses; no file is read for it
    for file_patch in file_patches:
        if file_patch.action not in (PatchAction.MODIFY, PatchAction.DELETE):
            continue
        try:
            relative = safe_relative_path(file_patch.path, session.workspace.root)
        except ValidationError:
            continue  # an escape is dry_run's rejection, not a read
        try:
            size = (session.workspace.root / relative).stat().st_size
        except OSError:
            continue  # absent/unreadable: dry_run refuses without the size
        if size > MAX_CONTENT_BYTES:
            raise _ToolError(
                "patch target exceeds the prior-size limit: "
                f"{relative} is {size} bytes",
                limit=str(MAX_CONTENT_BYTES),
                size=str(size),
                limit_exceeded=True,
            )


def _execute(
    session: FsWriteSession,
    patch_text: str,
    tool_name: str,
    single_path: str | None,
) -> dict[str, Any]:
    """Protect every declared path, check target sizes, then dry_run →
    jail every entry → apply → record. Returns the success payload; every
    expected failure raises :class:`_ToolError`."""
    _protect_declared(session, patch_text)
    _check_target_sizes(session, patch_text)
    try:
        plan = session.validator.dry_run(patch_text, session.workspace.root)
    except OSError as exc:
        raise _ToolError(f"cannot read from workspace: {exc}") from exc
    if plan.rejected:
        raise _ToolError(f"patch rejected: {plan.rejected[0]}", rejected=list(plan.rejected))
    if not plan.ok or not plan.entries:
        reasons = [f"{entry.relative_path}: {entry.reason}" for entry in plan.failures()]
        raise _ToolError("patch does not apply cleanly", reasons=reasons)
    # Jail-then-protect every entry *before* apply touches the disk.
    # (The declared paths were already refused before dry_run read any
    # of them; this re-checks the planned entries before the writes.)
    for entry in plan.entries:
        _jail_resolved(session.workspace, session.workspace.root / Path(entry.relative_path))
    journal = _apply(session, plan)
    session.record(patch_text, journal)
    payload: dict[str, Any] = {
        "ok": True,
        "tool": tool_name,
        "patch_sha256": plan.patch_sha256,
        "files_changed": plan.files_changed,
        "touched_paths": journal.touched_paths,
    }
    if single_path is not None and len(plan.entries) == 1:
        entry = plan.entries[0]
        payload.update(
            {
                "path": single_path,
                "action": entry.action.value,
                "prior_sha256": entry.prior_sha256,
                "new_sha256": entry.new_sha256,
            }
        )
    log.info(
        "coder.fs_write.applied",
        tool=tool_name,
        files=len(journal.entries),
        patch_sha256=plan.patch_sha256[:12],
    )
    return payload


def _apply(session: FsWriteSession, plan: PatchPlan) -> PatchJournal:
    try:
        return session.applier.apply(plan)
    except ValidationError as exc:
        raise _ToolError(str(exc)) from exc


def _error(tool_name: str, exc: _ToolError) -> dict[str, Any]:
    return {"ok": False, "tool": tool_name, "error": exc.message, **exc.extra}


def _emit(payload: dict[str, Any]) -> str:
    return json.dumps(payload, indent=2, sort_keys=True, default=str)
