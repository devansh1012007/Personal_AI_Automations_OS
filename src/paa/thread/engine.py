"""The thread engine — the control plane's lifecycle (C7.5).

One class holds the sequencing, and the sequencing is the whole design:

* **create** — mint the id (which *is* the ledger correlation id), grant
  the mandate, journal ``MANDATE_GRANTED`` then ``THREAD_CREATED``, and
  only then write the thread file. Ledger before effect, in that order,
  for the same reason it is the house rule everywhere else: a crash
  between the events and the file leaves a lineage that says a thread was
  born, which is true and recoverable, rather than a file no lineage
  vouches for.
* **run a segment** — close anything a crash left dangling (as
  ``interrupted``, honestly), materialize the workspace's ``TASK.md`` work
  order, assemble the handoff packet, persist it, journal
  ``THREAD_SEGMENT_STARTED`` **before the harness spawns**, run the bound
  command, journal ``THREAD_SEGMENT_ENDED``, close the segment.
* **swap** — journal ``THREAD_HARNESS_SWAPPED`` between the stints, then
  run under the new binding. The swap is three ledger rows (ended,
  swapped, started), which is what makes it a *transition* in the record
  rather than two unrelated runs.

Two containment stories, mirrored from the recorder and never collapsed:
``--record`` runs the harness through
:class:`paa.recorder.core.RecorderCore` — a real
:class:`~paa.sandbox.base.SandboxSession` held for the harness's whole
life, the hash-chained flight record, the observe bundle, the proxy door
open for mediated tool calls — and the segment carries the run directory
as its evidence pointer. Without ``--record`` the harness still runs
contained (the sandbox's one-shot contract: jailed cwd, allowlisted env,
wall clock, memory ceiling) but the segment's evidence is the packet, the
ledger and the caller's own eyes — the T1 floor, stated as such.

No rollback is attempted or implied anywhere in this module. A crashed
segment is *closed as interrupted*; the workspace it half-wrote is the
operator's to inspect with the ledger and the recorder's artifacts, not
something this engine quietly reverts.

**Orphan worktrees** (fault class 2, INV-08): a crash between the
worktree's creation and the thread file's write leaves a tree no
registration vouches for, and nothing anywhere pruned it.
:meth:`ThreadEngine.prune_orphan_worktrees` — woven into the resume door,
degrade-never-raise — reclaims only the *provably* orphaned tree (no
record, and the ledger positively never recorded it) and parks the rest
with a log, never deleting on a guess (the decision the T-303 report
documents for T-308).

**Crash truth** (ambient-orchestrator spec §1 item 2): the interrupted
close now also records the workspace manifest truth. Every segment start
captures the workspace's deterministic content manifest (the same
:class:`~paa.validation.workspace.WorkspaceSnapshot` vocabulary the
recovery sweep trusts) and persists it as an artifact beside the handoff
packets; an ``interrupted`` close re-manifests the workspace and records
the verdict — ``CLEAN`` (the digests match: nothing the half-run wrote
survived as unowned work), ``DRIFTED`` (they differ: the half-finished
work is real and unowned, and the drift names it), or ``UNKNOWN`` (truth
could not be computed — the reason is stated, never swallowed). Resuming
onto a blocking verdict requires the caller's explicit
``acknowledge_workspace=True`` — journaled on the resuming stint's
``THREAD_SEGMENT_STARTED`` row — so no resume ever happens silently "as
if nothing happened".
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import structlog

from paa.config import PolicySettings
from paa.context.gatherer import BoundedContextGatherer, ContextElement
from paa.core.types import EventType
from paa.ledger.events import LedgerEvent
from paa.ledger.store import LedgerStore
from paa.sandbox.base import Sandbox
from paa.thread.completion import CompletionContract, CompletionVerification
from paa.thread.errors import ThreadError
from paa.thread.handoff import HandoffPacket, assemble_handoff, collect_git_summary, save_packet
from paa.thread.harness import get_binding, known_harnesses
from paa.thread.harness_runner import HarnessLaunchRequest, HarnessRunner
from paa.thread.journal import ThreadJournal
from paa.thread.record import (
    Segment,
    ThreadRecord,
    ThreadStatus,
    list_threads,
    load_thread,
    save_thread,
    thread_path,
)
from paa.validation.workspace import WorkspaceSnapshot

log = structlog.get_logger(__name__)

__all__ = [
    "DRIFT_NAME_CAP",
    "MANIFEST_SCHEMA",
    "VERDICT_CLEAN",
    "VERDICT_DRIFTED",
    "VERDICT_UNKNOWN",
    "SegmentOutcome",
    "ThreadEngine",
    "ThreadMemorySource",
    "create_worktree",
    "manifest_artifact_path",
    "save_manifest_artifact",
]


class ThreadMemorySource(Protocol):
    """Where a segment's recalled-memory candidates come from.

    The gatherer performs no retrieval of its own (its contract), so the
    engine asks this narrow protocol instead: given the thread, the
    candidates. The CLI wires an adapter over the runtime's fact store;
    tests wire synthetic elements; ``None`` (the engine default) means no
    memory half at all — an honest packet with an empty memory block, not
    a fabricated one.
    """

    async def elements(self, thread: ThreadRecord) -> list[ContextElement]: ...


@dataclass(frozen=True, slots=True)
class SegmentOutcome:
    """Everything one run segment produced, for the CLI to render."""
    thread: ThreadRecord
    segment: Segment
    packet: HandoffPacket
    packet_path: Path
    exit_code: int | None
    timed_out: bool
    duration_ms: float
    record_run_dir: Path | None
    stdout: str
    stderr: str
    completion: CompletionVerification | None = None


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


#: Segment ids a ``run_segment`` in this process has opened and not yet
#: closed — process-wide, so two engines (or two concurrent coroutines)
#: in one interpreter cannot mislabel each other's live stints either.
#: The set dies with the process, which is exactly its scope: a segment
#: still in it belongs to a coroutine that is running right now, and a
#: segment from a crashed coroutine is not in it and closes normally.
_INFLIGHT_SEGMENTS: set[str] = set()


def _owner_alive(pid: int) -> bool:
    """Whether the process that owns an open segment still exists.

    POSIX answers with the signal-zero probe (delivers nothing, kills
    nothing); Windows answers with a query-only kernel open — never a
    signal, which ``os.kill`` on that platform would translate into
    ``TerminateProcess``. A probe that cannot answer at all returns
    True: the conservative direction, refusing to close a stint on a
    guess and leaving it visible, which is the honest alternative this
    module already states for a thread nobody touches again.
    """
    if pid <= 0:
        return True
    if os.name == "posix":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return True
        return True
    try:  # pragma: no cover - Windows hosts
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return True
            return exit_code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return True


#: Wall-clock bound on each git spawn in :func:`create_worktree` — the
#: observer's ``git_query`` bound, so the control plane refuses a thread
#: whose git hangs instead of stalling forever.
_GIT_TIMEOUT_S: float = 60.0


async def create_worktree(target: Path, *, branch: str, path: Path) -> Path:
    """Add a git worktree at ``path`` (branch ``branch``) to ``target``.

    Host-side setup, run directly rather than through the sandbox: this is
    the control plane arranging the workspace, not a harness touching it —
    the same split ``paa record`` makes when it snapshots git before the
    child spawns. ``git`` is exec'd with a fixed argv (never a shell), and
    the failure modes are refused with their own stderr: a target that is
    not a repository (``--worktree`` has nothing to add to), a
    ``worktree add`` that failed for git's own reasons (branch exists,
    path occupied, …), a host with no git binary on ``PATH`` (the spawn's
    ``OSError``), and a git that answers nothing within the wall-clock
    bound (killed, reaped, refused). No partial-state cleanup is
    attempted — a failed ``worktree add`` leaves nothing this function
    promised. A git killed *mid-add* can still leave a partial tree and
    repo-side ``.git/worktrees`` metadata on disk: that crash window is
    :meth:`ThreadEngine.prune_orphan_worktrees`'s business (fault class 2),
    which parks a lineage-recorded leftover for the operator rather than
    deleting on a guess.
    """
    try:
        probe = await asyncio.create_subprocess_exec(
            "git",
            "-C",
            str(target),
            "rev-parse",
            "--is-inside-work-tree",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        raise ThreadError(
            "git is unavailable — --worktree needs the git binary on PATH",
            target=str(target),
        ) from exc
    try:
        out, _ = await asyncio.wait_for(probe.communicate(), timeout=_GIT_TIMEOUT_S)
    except TimeoutError:
        probe.kill()
        await probe.communicate()  # reap the killed child, never a zombie
        raise ThreadError(
            f"git did not answer within {_GIT_TIMEOUT_S:.0f}s and was killed — "
            "--worktree refuses to hang on a stuck git",
            target=str(target),
        ) from None
    if probe.returncode != 0 or out.strip() != b"true":
        raise ThreadError(
            f"{target} is not a git repository — --worktree needs one to add to",
            target=str(target),
        )
    try:
        proc = await asyncio.create_subprocess_exec(
            "git",
            "-C",
            str(target),
            "worktree",
            "add",
            "-b",
            branch,
            str(path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        raise ThreadError(
            "git is unavailable — --worktree needs the git binary on PATH",
            target=str(target),
        ) from exc
    try:
        _, err = await asyncio.wait_for(proc.communicate(), timeout=_GIT_TIMEOUT_S)
    except TimeoutError:
        proc.kill()
        await proc.communicate()  # reap the killed child, never a zombie
        raise ThreadError(
            f"git did not finish within {_GIT_TIMEOUT_S:.0f}s and was killed — "
            "--worktree refuses to hang on a stuck git",
            target=str(target),
        ) from None
    if proc.returncode != 0:
        raise ThreadError(
            "git worktree add failed",
            branch=branch,
            path=str(path),
            stderr=err.decode("utf-8", errors="replace")[-400:],
        )
    return path


# ---------------------------------------------------------------------------
# Orphan-worktree sweep — fault class 2's thread half (INV-08)
# ---------------------------------------------------------------------------

#: Where every ``--worktree`` thread's tree lives: ``<home>/threads/worktrees``
#: — one directory per thread, named by the thread id (a uuid). The sweep's
#: reach ends at this directory: it enumerates the layout's own children and
#: never resolves, follows or removes through anything else.
def _worktrees_root(home: Path) -> Path:
    return Path(home) / "threads" / "worktrees"


#: The parked-orphan log reason when a lineage exists but no record does: the
#: crash window's rows are a birth, and v1 has no terminal state that marks a
#: thread's workspace disposable (``ThreadStatus.CLOSED`` exists but no verb
#: sets it; the journal vocabulary has no THREAD terminal event type).
_PARK_REASON_RECORDED = (
    "a ledger lineage exists but no thread record does — the birth rows never "
    "became a registration, and no v1 terminal state marks the workspace "
    "disposable; the operator decides (git worktree remove + delete the dir)"
)


# ---------------------------------------------------------------------------
# Workspace crash truth — the manifest pair and its verdict
# ---------------------------------------------------------------------------

#: The workspace verdicts, as recorded in the segment's ``workspace_state``
#: dict and on the interrupted close's ledger row. Three words, three facts,
#: never folded into one "fine":
#:
#: * ``CLEAN`` — start and interrupt manifest digests are equal: nothing the
#:   half-run wrote survived as unowned work; the workspace the next stint
#:   inherits is the one the crashed stint found.
#: * ``DRIFTED`` — the digests differ: the half-finished work is real and
#:   unowned, and the drift names it (bounded, with a truncation flag).
#: * ``UNKNOWN`` — truth could not be computed; ``unknown_reason`` says why.
#:   Surfaced, never swallowed.
VERDICT_CLEAN: str = "CLEAN"
VERDICT_DRIFTED: str = "DRIFTED"
VERDICT_UNKNOWN: str = "UNKNOWN"

#: The verdicts a resume must explicitly acknowledge
#: (``run_segment(..., acknowledge_workspace=True)``): a drifted workspace is
#: unowned half-finished work, and an unknown one is a tree nobody can vouch
#: for — neither is resumable "as if nothing happened".
_BLOCKING_VERDICTS: frozenset[str] = frozenset({VERDICT_DRIFTED, VERDICT_UNKNOWN})

#: The workspace manifest artifact's identity tag. Additive changes only
#: within ``/1`` — same rule as the thread record and the handoff packet.
MANIFEST_SCHEMA = "paa-thread-manifest/1"

#: How many drifted paths are *named* per drift class (added/removed/modified).
#: Beyond the cap the drift's ``total`` still counts them and ``truncated``
#: says so — a bounded row that admits it is bounded, the git-summary rule.
DRIFT_NAME_CAP: int = 20


def _manifest_capture(workspace: Path) -> tuple[dict[str, str], tuple[str, ...], dict[str, Any]]:
    """The workspace's deterministic content manifest, captured host-side.

    The same :class:`~paa.validation.workspace.WorkspaceSnapshot` vocabulary
    the recovery sweep trusts — content-only, order-independent, newline-safe
    — captured directly rather than through the sandbox: the control plane
    reading its own workspace is the same split ``create_worktree`` states.
    Returns the entries (for diffing and artifact persistence), the skipped
    paths (an unreadable file is a gap in the guarantee, surfaced), and the
    bounded summary the record and the ledger row carry. A capture that
    fails (a workspace that is not a directory, an unreadable tree) returns
    **no entries and an error summary** — the failure is the finding, never
    an affirmative claim about a tree nobody could see.
    """
    try:
        snapshot = WorkspaceSnapshot.capture(workspace)
    except OSError as exc:
        return {}, (), {
            "manifest_sha256": None,
            "file_count": None,
            "skipped_count": None,
            "error": f"workspace manifest capture failed: {exc}",
        }
    return (
        dict(snapshot.entries),
        tuple(snapshot.skipped),
        {
            "manifest_sha256": snapshot.manifest_hash,
            "file_count": snapshot.file_count,
            "skipped_count": len(snapshot.skipped),
            "error": None,
        },
    )


def manifest_artifact_path(home: Path, thread_id: str, segment_id: str) -> Path:
    """Where one segment's start manifest artifact lives — beside the packets."""
    return Path(home) / "threads" / "manifests" / thread_id / f"{segment_id}.json"


def save_manifest_artifact(
    home: Path,
    thread_id: str,
    segment_id: str,
    *,
    entries: Mapping[str, str],
    skipped: Sequence[str],
    manifest_sha256: str,
) -> Path:
    """Write one segment's start manifest atomically; returns the path.

    The packets' write discipline: temp file beside the target, then
    ``replace`` — a crash leaves either the whole previous artifact or the
    whole new one. The artifact holds the full ``{path: sha256}`` entries so
    a later interrupted close can *diff* against the start manifest, not
    merely compare digests; its own identity is the manifest hash the
    segment row records, re-verified on every read.
    """
    path = manifest_artifact_path(home, thread_id, segment_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": MANIFEST_SCHEMA,
        "thread_id": thread_id,
        "segment_id": segment_id,
        "manifest_sha256": manifest_sha256,
        "skipped": list(skipped),
        "entries": dict(entries),
    }
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)
    return path


def _load_manifest_artifact(path: Path, expected_sha256: str) -> dict[str, str]:
    """The entries a manifest artifact vouches for, digest-verified.

    A missing, unreadable, foreign-tagged or malformed artifact is refused —
    and so is one whose entries no longer hash to the digest the segment
    recorded, because a diff against tampered baseline bytes would be a
    fabricated truth, which is the one thing crash truth must never be.
    The refusal is the ``UNKNOWN`` verdict's raw material, not an error to
    hide.
    """
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ThreadError(
            f"no readable workspace manifest artifact at {path}: {exc}",
            path=str(path),
        ) from exc
    if not isinstance(raw, dict) or raw.get("schema") != MANIFEST_SCHEMA:
        found = raw.get("schema") if isinstance(raw, dict) else type(raw).__name__
        raise ThreadError(
            f"{path} is not a {MANIFEST_SCHEMA} workspace manifest artifact",
            path=str(path),
            schema=found,
        )
    entries = raw.get("entries")
    if not isinstance(entries, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in entries.items()
    ):
        raise ThreadError(
            f"{path} is a malformed {MANIFEST_SCHEMA} artifact (entries)",
            path=str(path),
        )
    typed = {str(key): str(value) for key, value in entries.items()}
    if WorkspaceSnapshot.hash_manifest(typed) != expected_sha256:
        raise ThreadError(
            f"{path} does not hash to the digest the segment recorded — the "
            "start manifest the diff would use is not the one the stint began from",
            path=str(path),
            expected=expected_sha256,
        )
    return typed


def _interrupt_workspace_state(
    *,
    segment: Segment,
    interrupt_entries: Mapping[str, str],
    interrupt_info: Mapping[str, Any],
) -> dict[str, Any]:
    """The crash truth dict an ``interrupted`` close writes, verdict included.

    Composed from the stint's own start block (carried since it was opened)
    and this close's re-manifestation. The verdict arms, in the order they
    are decided:

    1. no start manifest was recorded (a legacy stint opened before
       crash-truth existed, or a start capture that failed) → ``UNKNOWN``;
    2. the workspace could not be re-manifested now → ``UNKNOWN``, the
       capture error named;
    3. digests equal → ``CLEAN``;
    4. digests differ → ``DRIFTED``, with the drift named from the
       digest-verified start artifact's own bytes — bounded per class, with
       ``total`` and ``truncated`` beyond the cap;
    5. the start artifact cannot be read or no longer hashes to the digest
       the stint recorded → ``UNKNOWN``: a diff against an unverifiable
       baseline would be fabricated truth.

    Every arm leaves ``unknown_reason`` either ``None`` or a stated reason —
    the verdict is never a bare word.
    """
    carried = segment.workspace_state if segment.workspace_state is not None else {}
    start_block = carried.get("start") if isinstance(carried.get("start"), dict) else None
    state: dict[str, Any] = {
        "start": dict(start_block) if start_block is not None else None,
        "interrupt": dict(interrupt_info),
        "drift": None,
        "unknown_reason": None,
    }
    if (
        start_block is None
        or not isinstance(start_block.get("manifest_sha256"), str)
        or start_block.get("error") is not None
    ):
        state["verdict"] = VERDICT_UNKNOWN
        state["unknown_reason"] = (
            "the interrupted stint recorded no start workspace manifest"
            if start_block is None
            else f"the start manifest was never captured: {start_block.get('error')}"
        )
        return state
    start_sha = str(start_block["manifest_sha256"])
    if isinstance(interrupt_info.get("error"), str):
        state["verdict"] = VERDICT_UNKNOWN
        state["unknown_reason"] = (
            "the workspace could not be re-manifested at interrupt: "
            f"{interrupt_info['error']}"
        )
        return state
    interrupt_sha = str(interrupt_info["manifest_sha256"])
    if interrupt_sha == start_sha:
        state["verdict"] = VERDICT_CLEAN
        return state
    # DRIFTED needs the start *entries*, not just the digest — they live in
    # the artifact the start block names, re-verified against the digest
    # before a single drift path is claimed from them.
    artifact_path = start_block.get("manifest_path")
    if not isinstance(artifact_path, str):
        state["verdict"] = VERDICT_UNKNOWN
        state["unknown_reason"] = (
            "the start manifest artifact path was never recorded — the drift "
            "cannot be named without fabricating the baseline"
        )
        return state
    try:
        start_entries = _load_manifest_artifact(Path(artifact_path), start_sha)
    except ThreadError as exc:
        state["verdict"] = VERDICT_UNKNOWN
        state["unknown_reason"] = f"the start manifest could not be diffed: {exc.message}"
        return state
    diff = WorkspaceSnapshot.diff(start_entries, dict(interrupt_entries))
    state["verdict"] = VERDICT_DRIFTED
    state["drift"] = {
        "added": list(diff.added[:DRIFT_NAME_CAP]),
        "removed": list(diff.removed[:DRIFT_NAME_CAP]),
        "modified": list(diff.modified[:DRIFT_NAME_CAP]),
        "total": diff.total,
        "truncated": diff.total > DRIFT_NAME_CAP,
    }
    return state


def _write_task_file(thread: ThreadRecord, workspace: Path) -> Path:
    """Materialize the workspace's ``TASK.md`` — the work order the brief names.

    Every vendor binding's one-shot brief for a thread segment tells its
    CLI to read ``TASK.md`` in the current directory
    (:data:`paa.thread.harness._ONE_SHOT_PROMPT`); until this writer existed
    nothing in the control plane wrote the file, so the spawned child was
    pointed at a file that did not exist — a stint with no work order that
    exits 0 having done nothing (#414). The work order the file carries is
    the thread's **title** — the same objective every handoff packet hoists
    as its first-class element — in the evals task-file shape (a ``# Task:``
    heading, then the intent), because that is the shape the vendor CLIs
    are already told to read (``evals/harnesses/claude_code.py``).

    Written as **bytes** through an exclusive, no-follow open of a unique
    temp file, then :func:`os.replace` — the package's atomic discipline
    (:func:`~paa.thread.record.save_thread`,
    :func:`save_manifest_artifact`, ``save_packet``): a crash mid-write
    leaves either the whole previous file or the whole new one, never a
    truncated ``TASK.md`` whose loss the STARTED manifest would bless as
    the baseline. ``replace`` renames the temp over the target's own
    directory entry — it never writes *through* a destination link — and
    the binary handle (no text mode anywhere) keeps ``\n`` from becoming
    ``\r\n`` on Windows, where the crash-truth manifest digests the
    on-disk bytes — phantom carriage returns would be drift nobody wrote.

    A ``TASK.md`` that is a symbolic link — **dangling or live** — is a
    loud refusal, not a write the link redirects: ``exists()`` follows a
    link and reports ``False`` for a dangling one, and a bare
    ``write_bytes`` open follows it too, so the host-privileged engine
    would create the file at the link's target — an arbitrary path
    outside the workspace and outside the jail the child itself is held
    to. The orphan sweep's rule holds for the writer too: a symlink is
    never followed and never written through.

    Write-if-absent: an operator-authored ``TASK.md`` (or one a previous
    stint wrote, or one the operator refined between stints) is never
    overwritten — the file the brief points at is the work order whoever
    put it there; the engine materializes only what is missing. The
    content is a pure function of the thread record (no clock, no random
    input), so the write is idempotent and a crash between it and the
    stint's rows leaves bytes the record alone vouches for — the same
    projection shape the thread file itself has, which is why it carries
    no ledger row of its own: the STARTED row's start manifest commits to
    the bytes as they stand.

    A workspace that cannot hold the file is a loud refusal, not a degraded
    spawn: the child would be told to read a file that cannot exist, which
    is the very lie this writer exists to remove.
    """
    task_file = workspace / "TASK.md"
    # The symlink refusal runs *before* the exists() gate: exists() follows
    # the link, so a dangling TASK.md (a link whose target sits outside the
    # workspace — the shape a cloned third-party repo can plant) answers
    # False there, and the write would land wherever the link points.
    # is_symlink() lstats the entry itself, dangling or not, so one check
    # refuses both shapes. The refusal precedes the STARTED row exactly as
    # the vanished-workspace refusal does: a refused work order is the only
    # new fact, never a journal row for a stint that never started.
    if task_file.is_symlink():
        raise ThreadError(
            "the workspace's TASK.md work order is a symbolic link — the "
            "engine never writes through a link, dangling or not, because "
            "the write would land wherever the link points: an arbitrary "
            "path outside the workspace and outside the jail the child "
            "itself is held to",
            thread_id=thread.id,
            workspace=str(workspace),
            path=str(task_file),
        )
    if task_file.exists():
        return task_file
    body = (
        f"# Task: {thread.title}\n"
        "\n"
        f"The work order of thread {thread.id}: the objective its record "
        "carries, verbatim.\n"
    )
    # O_EXCL so a hostile actor cannot pre-plant a link (or a file) at the
    # unique temp name and have the engine write through it; O_NOFOLLOW so
    # the open itself refuses a link at the final component. Both are
    # belt to the replace: the rename moves the temp over the target's own
    # directory entry and never traverses a destination link.
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_BINARY", 0)
    )
    tmp = task_file.with_name(f"{task_file.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    payload = body.encode("utf-8")
    created = False
    try:
        fd = os.open(tmp, flags)
        # From here the temp file is this writer's own: only the paths past
        # a successful open may clean it up, never a refusal that found
        # something already planted at the unique name.
        created = True
        try:
            handle = os.fdopen(fd, "wb")
        except OSError:
            # fdopen failed before taking ownership: the descriptor is
            # still ours to close, not leaked for the GC to find.
            os.close(fd)
            raise
        with handle:
            handle.write(payload)
        os.replace(tmp, task_file)
    except OSError as exc:
        if created:
            # Best-effort residue cleanup; a failed write must not leave a
            # temp file the next manifest capture counts as content.
            with contextlib.suppress(OSError):
                tmp.unlink()
        raise ThreadError(
            "the workspace cannot hold the TASK.md work order the segment's "
            "brief points at — refusing rather than spawn a child told to "
            "read a file that cannot exist",
            thread_id=thread.id,
            workspace=str(workspace),
            error=str(exc),
        ) from exc
    return task_file


class ThreadEngine:
    """The lifecycle: create, run a segment, swap, list, show.

    Stateless between calls — every method loads the thread from disk,
    does its work, and writes it back atomically — so two processes (or a
    crashed one and its replacement) cannot corrupt each other through
    shared in-memory state. The ledger remains the serialised truth.
    """

    def __init__(
        self,
        *,
        ledger: LedgerStore,
        home: Path,
        sandbox: Sandbox,
        gatherer: BoundedContextGatherer | None = None,
        memory_source: ThreadMemorySource | None = None,
    ) -> None:
        self._ledger = ledger
        self._home = Path(home)
        self._sandbox = sandbox
        self._runner = HarnessRunner(sandbox=sandbox, home=self._home)
        self._gatherer = gatherer if gatherer is not None else BoundedContextGatherer()
        self._memory_source = memory_source

    # -- reads ------------------------------------------------------------

    def load(self, thread_id: str) -> ThreadRecord:
        """One thread's record, or the refusal naming what was asked for."""
        return load_thread(self._home, thread_id)

    def list_threads(self) -> list[ThreadRecord]:
        """Every thread, oldest-created first (the record module's order).

        Named ``list_threads``, not ``list``: a method that shadows the
        ``list`` builtin inside the class body turns every later
        ``list[...]`` annotation in this class into a type error, and the
        readable name is the cheaper fix.
        """
        return list_threads(self._home)

    def find_by_parent_task(
        self,
        task_correlation_id: uuid.UUID | str,
        *,
        default_harness: str | None = None,
    ) -> ThreadRecord | None:
        """Return the first active thread linked to ``task_correlation_id`` (#300)."""
        target = str(task_correlation_id)
        for record in self.list_threads():
            if record.status != ThreadStatus.ACTIVE:
                continue
            if record.parent_task_correlation_id != target:
                continue
            if default_harness is not None and record.default_harness != default_harness:
                continue
            return record
        return None

    # -- the orphan sweep (fault class 2, INV-08) -------------------------

    async def prune_orphan_worktrees(self) -> int:
        """Remove worktree directories no thread vouches for; return the count.

        The crash window the engine's own sequencing leaves open
        (``create_thread`` writes the ledger rows, then the worktree, then
        the record file — so a death between the last two steps leaves a
        tree on disk nothing registered), plus anything a foreign hand
        planted under the layout's directory, is reclaimed here with the
        discipline the C6 specialist sweep established (§7.3's deferral,
        mirrored for the control plane):

        * only directories that are direct children of
          ``<home>/threads/worktrees`` and carry a thread id's own shape (a
          UUID) — the layout's own product — are examined; files, symlinks
          and non-uuid names are not, and the sweep never follows or removes
          through a symlink;
        * a worktree whose thread **record** exists is never touched: the
          record is the registration, and whatever its tree's state, that
          is the thread's business, not the sweep's;
        * a uuid-shaped directory with no record is deleted only when it is
          *provably* an orphan: the ledger never recorded the name — the
          lineage read comes back empty (a ledger correlation id is a uuid,
          so an empty lineage is the ledger's own positive answer that no
          row ever existed for this tree);
        * everything else is parked and logged, never deleted: a lineage
          that exists without a record is the crash window's own shape —
          birth rows on the chain, registration lost — and v1 has no
          terminal state that marks a workspace disposable, so the deletion
          is the operator's call, surfaced by the log, not a guess here.
          A ledger read that cannot answer parks the same way: unknown is
          not "no row", and deleting on an unreadable ledger could delete a
          lineage-recorded tree;
        * a removal that fails (permissions, a hostile tree) is a warning
          and a survivor — the next sweep retries, so an interrupted
          cleanup simply re-runs;
        * idempotent by construction: the second sweep finds nothing to
          remove, and nothing here ever raises — a sweep woven into the
          resume path must never refuse a segment.

        Wired at :meth:`run_segment` (the resume door both ``run`` and
        ``swap`` reach), not at creation: a fresh uuid per thread means an
        orphan can never collide with a new create, and creation is not
        the crash-recovery path. Public on purpose — it is the operator
        door for exactly the question "what is rotting under
        ``threads/worktrees``" (the report file for T-303 documents the
        decision; T-308 registers it).
        """
        root = _worktrees_root(self._home)
        try:
            if not root.is_dir():
                return 0
            entries = sorted(root.iterdir())
        except OSError as exc:
            # The enumerate itself refused (hostile permissions on the root):
            # one warning, zero deletions, never a raise out of a boot-time sweep.
            log.warning(
                "thread_engine.worktree_sweep_enumerate_failed",
                root=str(root),
                error=str(exc),
            )
            return 0
        removed = 0
        for entry in entries:
            if entry.is_symlink() or not entry.is_dir():
                # A symlink is never followed and never removed through; a
                # stray file is not the layout's product. The sweep's reach
                # ends at the layout's own directories.
                continue
            try:
                if thread_path(self._home, entry.name).is_file():
                    # The registration exists: a live (or hand-paused)
                    # thread's workspace — never the sweep's to touch.
                    continue
            except ThreadError:
                # A name the record store's own builder refuses cannot name
                # a record file: parked and logged, never guessed at.
                log.warning(
                    "thread_engine.worktree_orphan_parked",
                    name=entry.name,
                    reason="the name cannot name a thread record file",
                )
                continue
            try:
                lineage_key = uuid.UUID(entry.name)
            except ValueError:
                # Not a thread id's shape: the engine names worktrees by the
                # thread id, and a ledger correlation id is a uuid — a
                # non-uuid name is not the layout's own product, and the
                # sweep deletes only what the layout minted.
                continue
            try:
                events = await self._ledger.read_correlation(lineage_key)
            except Exception as exc:  # the store's own failure shape, parked
                log.warning(
                    "thread_engine.worktree_sweep_read_failed",
                    name=entry.name,
                    error=str(exc),
                )
                continue
            if events:
                log.warning(
                    "thread_engine.worktree_orphan_parked",
                    name=entry.name,
                    events=len(events),
                    reason=_PARK_REASON_RECORDED,
                )
                continue
            # No record and an empty lineage: the ledger never recorded it —
            # the provable orphan, the one shape deleted.
            removed += self._remove_orphan(entry)
        return removed

    @staticmethod
    def _remove_orphan(entry: Path) -> int:
        """Remove one provable orphan's directory; 1 if it went, 0 if not.

        Removal failures (permissions, a tree that fights back) are a
        warning and a survivor: the sweep never raises, and the next sweep
        retries — an interrupted cleanup re-runs cleanly.
        """
        try:
            shutil.rmtree(entry)
        except OSError as exc:
            log.warning(
                "thread_engine.worktree_removal_failed",
                path=str(entry),
                error=str(exc),
            )
            return 0
        log.info(
            "thread_engine.worktree_orphan_removed",
            name=entry.name,
        )
        return 1

    # -- create -----------------------------------------------------------

    async def create_thread(
        self,
        *,
        title: str,
        workspace: Path,
        policy: PolicySettings,
        requester_id: str = "operator",
        default_harness: str | None = None,
        worktree: bool = False,
        parent_task_correlation_id: uuid.UUID | str | None = None,
    ) -> ThreadRecord:
        """Create a thread: mandate, ledger rows, the worktree, the file.

        The operator at the CLI is the explicit requester (the ``paa
        agent`` rule, applied to the control plane): the *server* stamps
        the effective policy version, so the thread cannot carry a policy
        its grant never saw. ``worktree=True`` re-points the thread's
        workspace at a fresh ``git worktree`` of the given repository,
        created under ``<home>/threads/worktrees/<id>`` on its own branch
        — the repo itself stays clean, and the thread's tree is disposable
        without touching the operator's checkout. The worktree path is
        named before it exists so the mandate and both ledger rows point
        at the workspace the thread is about to get; the checkout runs
        after those rows and the file is written last, so a git failure
        leaves an attributable lineage instead of an unattributable
        stray branch and worktree.
        """
        if not title.strip():
            raise ThreadError("a thread needs a non-empty title")
        if default_harness is not None:
            get_binding(default_harness, require_verified=True)
        parent_uuid: uuid.UUID | None = None
        if parent_task_correlation_id is not None:
            try:
                parent_uuid = (
                    parent_task_correlation_id
                    if isinstance(parent_task_correlation_id, uuid.UUID)
                    else uuid.UUID(str(parent_task_correlation_id))
                )
            except ValueError as exc:
                raise ThreadError(
                    "parent_task_correlation_id must be a valid UUID",
                    parent_task_correlation_id=str(parent_task_correlation_id),
                ) from exc
        target = workspace.expanduser().resolve()
        if not worktree and not target.is_dir():
            raise ThreadError(
                "the workspace must be an existing directory",
                workspace=str(target),
            )

        thread_id = uuid.uuid4()
        repo = target
        wt_path = self._home / "threads" / "worktrees" / str(thread_id)
        branch = f"paa-thread/{thread_id}"
        if worktree:
            # The worktree path is named before it exists: the mandate,
            # the ledger rows and the record below all point at the
            # workspace the thread is about to get.
            target = wt_path

        from paa.ledger.mandate import explicit_mandate

        mandate = explicit_mandate(
            kind="thread",
            requester_id=requester_id,
            policy=policy,
            workspace=str(target),
        )
        now = _now_iso()
        record = ThreadRecord(
            id=str(thread_id),
            title=title,
            workspace=str(target),
            created_at=now,
            updated_at=now,
            mandate=mandate.granted_payload(session_id=None),
            default_harness=default_harness,
            parent_task_correlation_id=str(parent_uuid) if parent_uuid is not None else None,
        )

        # Ledger before effect: the grant, then the birth, then the
        # worktree, then the file. The mandate event is separate from
        # THREAD_CREATED on purpose — `paa ledger <id>` renders it through
        # the mandate summary, and `paa doctor`'s basis counts read it,
        # exactly as they do for a coder session's grant.
        await self._ledger.append(
            LedgerEvent.create(
                thread_id, EventType.MANDATE_GRANTED, payload=record.mandate
            )
        )
        journal = ThreadJournal(self._ledger, thread_id)
        await journal.created(
            title=title,
            workspace=record.workspace,
            status=ThreadStatus.ACTIVE.value,
            parent_task_correlation_id=record.parent_task_correlation_id,
        )
        if parent_uuid is not None:
            await journal.linked_to_task(parent_uuid)
        # The checkout is the last *effect* before the file: a git failure
        # here leaves both attributable rows on the chain — a lineage that
        # says a thread was granted and born — instead of a stray branch
        # and worktree nothing vouches for. The file is the projection of
        # that lineage, so it is written last.
        if worktree:
            await create_worktree(repo, branch=branch, path=wt_path)
        save_thread(self._home, record)
        return record

    # -- run + swap ---------------------------------------------------------

    async def run_segment(
        self,
        thread_id: str,
        *,
        harness: str | None = None,
        record: bool = False,
        timeout_s: float = 600.0,
        memory_mb: int = 512,
        quiet: bool = False,
        acknowledge_workspace: bool = False,
        approve_for_me: bool = False, contract: CompletionContract | None = None,
    ) -> SegmentOutcome:
        """Open a segment, hand off, run the harness, close the segment.

        ``acknowledge_workspace`` is the explicit resume decision: when the
        thread's trailing stint closed ``interrupted`` with a blocking
        workspace verdict (``DRIFTED`` or ``UNKNOWN``), the resume is
        refused without it — and with it, the acknowledged verdict is
        journaled on this stint's STARTED row and stamped on the segment,
        so the decision is a recorded fact, never free-text optimism.

        ``approve_for_me`` (the Codex approval-preset opt-in) follows the
        same rule: the STARTED row carries it as an additive key and the
        segment is stamped with it, so the operator's posture decision is
        on the evidence chain, not only in the argv that took it.
        """
        thread = self.load(thread_id)
        self._refuse_closed(thread)
        harness_name = self._resolve_harness(thread, harness)
        binding = get_binding(harness_name, require_verified=True)
        if approve_for_me and harness_name != "codex":
            raise ThreadError(
                "--approve-for-me is supported only by the codex harness",
                harness=harness_name,
            )
        binding.ensure_backend_can_run(self._sandbox)
        # The orphan-worktree sweep rides the resume door (fault class 2's
        # thread half): before the dangling close, degrade-never-raise — the
        # same belt ``Runtime.build`` gives the C6 specialist sweep, because
        # a cleanup must never be able to refuse the segment it serves.
        try:
            await self.prune_orphan_worktrees()
        except Exception as exc:  # never blocks the resume; logged, not raised
            log.warning(
                "thread_engine.worktree_prune_failed",
                error=str(exc),
            )
        await self._close_dangling(thread)

        # Auto-resume honesty: the stint this call opens resumes the thread,
        # and a trailing interrupted stint with a blocking workspace verdict
        # gates it. The gate runs before any journal row for the new stint,
        # so a refused resume leaves no STARTED row behind it — only the
        # interrupted close (already persisted) and the refusal itself.
        acknowledged = self._gate_resume(thread, acknowledge_workspace)

        segment_id = uuid.uuid4().hex
        workspace = Path(thread.workspace)
        # The work order exists before the vendor reads it (#414): the
        # binding's one-shot brief points the child at TASK.md, so the file
        # must exist before the spawn. Written BEFORE the manifest capture
        # below, so the engine's own write is part of the baseline the stint
        # starts from — never drift an interrupted close could name.
        _write_task_file(thread, workspace)
        launch_request = HarnessLaunchRequest(
            harness_name=harness_name,
            workspace=workspace,
            thread_id=thread.id,
            segment_id=segment_id,
            timeout_s=timeout_s,
            memory_mb=memory_mb,
            approve_for_me=approve_for_me,
            record=record,
            goal=thread.title,
            quiet=quiet,
        )
        prepared = await self._runner.prepare(launch_request)

        # Crash truth, start half: the workspace manifest the stint begins
        # from, captured before the spawn and persisted as an artifact the
        # interrupted close can diff against. Captured before the harness
        # touches anything — a digest captured after the work started would
        # be the drift, not the baseline.
        entries, skipped, manifest_info = await asyncio.to_thread(_manifest_capture, workspace)
        manifest_file: Path | None = None
        if manifest_info["error"] is None:
            manifest_file = save_manifest_artifact(
                self._home,
                thread.id,
                segment_id,
                entries=entries,
                skipped=skipped,
                manifest_sha256=str(manifest_info["manifest_sha256"]),
            )
        start_state: dict[str, Any] = {
            **dict(manifest_info),
            "manifest_path": str(manifest_file) if manifest_file is not None else None,
        }

        # The handoff is assembled and persisted before the segment event,
        # because the event carries the packet's hash: the row on the chain
        # commits to bytes that already exist on disk. The manifest artifact
        # is persisted for the same reason — the STARTED row names its digest.
        memory_elements = await self._memory_for(thread)
        ledger_tail = await self._ledger.read_correlation(thread.correlation_id())
        git_summary = await collect_git_summary(self._sandbox, workspace)
        packet = assemble_handoff(
            thread=thread,
            segment_id=segment_id,
            gatherer=self._gatherer,
            memory_elements=memory_elements,
            ledger_tail=ledger_tail,
            git_summary=git_summary,
        )
        packet_file = save_packet(self._home, packet)

        journal = ThreadJournal(self._ledger, thread.correlation_id())
        await journal.segment_started(
            segment_id,
            harness=harness_name,
            packet_sha256=packet.sha256(),
            workspace=thread.workspace,
            workspace_manifest=start_state,
            resume_acknowledged=acknowledged,
            approve_for_me=approve_for_me,
        )
        segment = Segment(
            segment_id=segment_id,
            harness=harness_name,
            started_at=_now_iso(),
            packet_sha256=packet.sha256(),
            packet_path=str(packet_file),
            owner_pid=os.getpid(),
            workspace_state={"start": start_state},
            resume_acknowledged_workspace=acknowledged,
            approve_for_me=approve_for_me,
        )
        thread.open_segment(segment)
        save_thread(self._home, thread)

        _INFLIGHT_SEGMENTS.add(segment_id)
        try:
            run_outcome = await self._runner.execute(prepared, launch_request)
            result = run_outcome.result
            run_dir: Path | None = run_outcome.record_run_dir
        finally:
            _INFLIGHT_SEGMENTS.discard(segment_id)

        verification: CompletionVerification | None = None
        if contract is not None and not contract.is_empty:
            from paa.thread.completion import verify_completion_contract_async

            verification = await verify_completion_contract_async(contract, workspace)
        await journal.segment_ended(
            segment_id,
            harness=harness_name,
            reason="completed",
            exit_code=result.exit_code,
            timed_out=result.timed_out,
            duration_ms=result.duration_ms,
            record_run_dir=str(run_dir) if run_dir is not None else None,
            task_completion=verification.status if verification is not None else None,
            completion_summary=verification.summary if verification is not None else None,
        )

        # The two-process contract, kept honest at the write-back: the
        # harness ran for this segment's whole life, and another process
        # may have journalled and saved its own stint meanwhile. Closing
        # on this call's stale copy would erase those segments from the
        # fast handle — so the record is re-read from disk and this stint
        # is closed there, on the bytes as the shared record now holds
        # them. The ledger row above is the serialised truth either way.
        thread = self.load(thread_id)
        existing = next(
            (s for s in thread.segments if s.segment_id == segment_id), None
        )
        closed: Segment | None = None
        if existing is not None and existing.is_open:
            closed = thread.close_segment(
                segment_id,
                ended_at=_now_iso(),
                reason="completed",
                exit_code=result.exit_code,
                timed_out=result.timed_out,
                duration_ms=result.duration_ms,
                record_run_dir=str(run_dir) if run_dir is not None else None,
                task_completion=verification.status if verification is not None else None,
                completion_checks=(
                    [c.to_dict() for c in verification.checks]
                    if verification is not None
                    else None
                ),
            )
            save_thread(self._home, thread)
        elif existing is not None:
            # Another writer closed this stint on the shared record while
            # the harness ran; history is not rewritten here either.
            closed = existing
        else:
            # The stint vanished from the shared record entirely — a
            # writer holding a stale copy saved over it. The ledger row
            # above still carries the real outcome; the outcome reports
            # the segment this call opened.
            closed = segment
        return SegmentOutcome(
            thread=thread,
            segment=closed,
            packet=packet,
            packet_path=packet_file,
            exit_code=result.exit_code,
            timed_out=result.timed_out,
            duration_ms=result.duration_ms,
            record_run_dir=run_dir,
            stdout=result.stdout,
            stderr=result.stderr,
            completion=verification,
        )

    async def swap(
        self,
        thread_id: str,
        *,
        harness: str,
        record: bool = False,
        timeout_s: float = 600.0,
        memory_mb: int = 512,
        quiet: bool = False,
        acknowledge_workspace: bool = False,
        approve_for_me: bool = False,
        contract: CompletionContract | None = None,
    ) -> SegmentOutcome:
        """Sugar for the demo verb: record the transition, then run.

        The swap row sits between the stints by construction — the
        previous segment is already ended (or is closed as interrupted
        here), this row names the hand-over, and the new segment's STARTED
        row follows it. Swapping to the binding already in use is allowed
        and recorded as what it is: a fresh stint under the same hand.

        The resume gate runs **before** the swap row is journaled: a swap
        onto a drifted/unknown workspace refused for want of the explicit
        acknowledge leaves no transition row dangling over a stint that
        never started — the refusal is the only new fact on the chain.
        """
        thread = self.load(thread_id)
        self._refuse_closed(thread)
        if not thread.segments:
            raise ThreadError(
                "nothing to swap from — run a segment on the thread first",
                thread_id=thread_id,
            )
        # Verification is required here, before any close or journal write: a
        # swap onto unverified facts must refuse without leaving a transition
        # row or closing the live stint (issue #299).
        get_binding(harness, require_verified=True)
        # Validate the Codex-only approval option before journaling a swap.
        # A rejected option must not leave a transition row for a segment
        # that will never start.
        if approve_for_me and harness != "codex":
            raise ThreadError(
                "--approve-for-me is supported only by the codex harness",
                harness=harness,
            )
        last = thread.segments[-1]
        from_harness = last.harness
        await self._close_dangling(thread)
        self._gate_resume(thread, acknowledge_workspace)
        await ThreadJournal(self._ledger, thread.correlation_id()).harness_swapped(
            from_harness=from_harness,
            to_harness=harness,
            after_segment=last.segment_id,
        )
        return await self.run_segment(
            thread_id,
            harness=harness,
            record=record,
            timeout_s=timeout_s,
            memory_mb=memory_mb,
            quiet=quiet,
            acknowledge_workspace=acknowledge_workspace,
            approve_for_me=approve_for_me,
            contract=contract,
        )

    # -- internals ----------------------------------------------------------

    @staticmethod
    def _refuse_closed(thread: ThreadRecord) -> None:
        if thread.status is ThreadStatus.CLOSED:
            raise ThreadError(
                "the thread is closed — no further segments",
                thread_id=thread.id,
            )

    @staticmethod
    def _resolve_harness(thread: ThreadRecord, harness: str | None) -> str:
        name = harness if harness is not None else thread.default_harness
        if name is None:
            raise ThreadError(
                "no harness to run: pass --harness, or create the thread with one",
                thread_id=thread.id,
                known=known_harnesses(),
            )
        return name

    def _gate_resume(self, thread: ThreadRecord, acknowledge_workspace: bool) -> str | None:
        """The auto-resume honesty gate; returns the verdict acknowledged.

        A resume is any stint this engine opens after a trailing stint that
        closed ``interrupted``. When that trailing stint's crash truth was
        blocking (``DRIFTED`` — the half-run left unowned work; ``UNKNOWN``
        — nobody can vouch for the tree), the resume is refused unless the
        caller passed ``acknowledge_workspace=True``: the acknowledged
        verdict comes back so the new stint's STARTED row and segment
        record it as the decision it was. A ``CLEAN`` verdict, a completed
        trailing stint, or a legacy interrupted stint whose close predates
        crash truth (no verdict recorded on it) resumes without an
        acknowledge — the last because the gate can only bind claims to
        verdicts that exist, and rewriting a closed segment is the one
        thing the record never does.

        The refusal is deterministic and names the drift it refuses onto:
        the caller reads what they are being asked to acknowledge before
        they acknowledge it.
        """
        if not thread.segments:
            return None
        last = thread.segments[-1]
        if last.ended_reason != "interrupted":
            return None
        state = last.workspace_state if last.workspace_state is not None else {}
        verdict = state.get("verdict")
        if verdict not in _BLOCKING_VERDICTS:
            return None
        if acknowledge_workspace:
            return str(verdict)
        raw_start = state.get("start")
        raw_interrupt = state.get("interrupt")
        start_block = raw_start if isinstance(raw_start, dict) else {}
        interrupt_block = raw_interrupt if isinstance(raw_interrupt, dict) else {}
        raise ThreadError(
            f"the previous stint was interrupted with a {verdict} workspace — "
            "resuming requires the explicit acknowledge_workspace decision; "
            "there is no resume as if nothing happened",
            reason=f"RESUME_WORKSPACE_{verdict}",
            thread_id=thread.id,
            segment_id=last.segment_id,
            verdict=verdict,
            start_manifest_sha256=start_block.get("manifest_sha256"),
            interrupt_manifest_sha256=interrupt_block.get("manifest_sha256"),
            drift=state.get("drift"),
            unknown_reason=state.get("unknown_reason"),
        )

    async def _close_dangling(self, thread: ThreadRecord) -> None:
        """Close a segment a crash left open, as ``interrupted``.

        The duration is computed from the segment's own ``started_at``
        (floor zero — a clock that went backwards is a host fact, not a
        negative runtime), and the close rides the same ledger row + file
        update as an ordinary close. There is no sweep half to this in
        v1: a thread that is never touched again keeps its open segment
        visible in ``paa thread show``, which is the honest alternative to
        a boot-time guess.

        The close is also where crash truth is written: the workspace is
        re-manifested exactly once, here, and the verdict — computed from
        the stint's start manifest and this capture — rides both the
        ``THREAD_SEGMENT_ENDED`` row and the segment record (see
        :func:`_interrupt_workspace_state` for the arms). The capture is
        the *interrupt* truth, taken before the next stint can touch
        anything; nothing else in the close moves the workspace.

        Two live-stint guards keep that honesty from misfiring on the
        class contract's own two-process story: a segment this process is
        running right now is never ``interrupted`` by a concurrent call,
        and neither is one owned by a *different, live* process — closing
        it would mislabel a running harness and collide its eventual
        ``completed`` row with this ``interrupted`` row (same
        discriminator, one attempt), which is how a real outcome used to
        be silently dropped from the ledger. Segments without the owner
        stamp (records written before it existed) keep the old
        close-on-touch behaviour: no liveness can be checked for them.
        """
        dangling = thread.last_open_segment()
        if dangling is None:
            return
        if dangling.segment_id in _INFLIGHT_SEGMENTS:
            return
        if (
            dangling.owner_pid is not None
            and dangling.owner_pid != os.getpid()
            and _owner_alive(dangling.owner_pid)
        ):
            return
        started = datetime.fromisoformat(dangling.started_at)
        duration_ms = max(0.0, (datetime.now(UTC) - started).total_seconds() * 1000)
        interrupt_entries, _skipped, interrupt_info = await asyncio.to_thread(
            _manifest_capture, Path(thread.workspace)
        )
        workspace_state = _interrupt_workspace_state(
            segment=dangling,
            interrupt_entries=interrupt_entries,
            interrupt_info=interrupt_info,
        )
        await ThreadJournal(self._ledger, thread.correlation_id()).segment_ended(
            dangling.segment_id,
            harness=dangling.harness,
            reason="interrupted",
            exit_code=None,
            timed_out=False,
            duration_ms=duration_ms,
            record_run_dir=None,
            workspace_state=workspace_state,
        )
        thread.close_segment(
            dangling.segment_id,
            ended_at=_now_iso(),
            reason="interrupted",
            exit_code=None,
            timed_out=False,
            duration_ms=duration_ms,
            record_run_dir=None,
            workspace_state=workspace_state,
        )
        save_thread(self._home, thread)

    async def _memory_for(self, thread: ThreadRecord) -> list[ContextElement]:
        if self._memory_source is None:
            return []
        return list(await self._memory_source.elements(thread))
