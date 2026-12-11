"""The observer core — run a CLI, watch honestly, classify the aftermath (C7.1).

``paa observe`` is the spec's T1 adapter: it runs an arbitrary CLI in a
workspace and records what it can *see* — the child's streams, the file
manifest's before/after diff, git's own view of the changes — without
claiming any control over the harness's loop. The containment story is
the sandbox's (:class:`~paa.sandbox.base.Sandbox`), the honesty story is
the bundle's (:mod:`paa.observe.bundle`), and this module is the
sequencing between them:

1. write the ``started`` skeleton (the crash marker — a bundle stuck in
   ``started`` *is* the evidence that nobody came back);
2. snapshot the manifest and git state **before**;
3. run the child under the sandbox's one-shot contract;
4. snapshot the manifest and git state **after**;
5. classify the state the run left behind and write the final bundle.

The classification is the crash discipline the spec demands of a
``resume = "none"`` adapter: name the state, never promise a resume.
A killed child is reported as killed with the workspace facts beside
it; nothing here re-runs the command, and nothing marks the lineage
recoverable — the ledger's recovery sweep already refuses to re-drive
pipeline-only lineages (:attr:`paa.ledger.recovery.RecoveryOutcome.SKIPPED_PIPELINE_LINEAGE`),
which is the structural half of that promise.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from paa.core.errors import SandboxError
from paa.observe.bundle import (
    EVIDENCE_TIER,
    GitChanges,
    ManifestDiff,
    ObserveBundle,
    capped_stream,
    snapshot_manifest,
)
from paa.sandbox.base import Sandbox, SandboxResult, SandboxSpec

__all__ = [
    "CrashClass",
    "CrashClassification",
    "GitBefore",
    "ObserveOutcome",
    "ObserverCore",
    "classify_outcome",
    "git_after",
    "git_before",
    "git_query",
]

#: POSIX signal numbers to names, for the classification's notes. The
#: short list is deliberate: these are the ones a resource-capped child
#: actually meets (kill, term, segv, abort, bus). Anything else prints
#: its number — honest and unambiguous.
_SIGNAL_NAMES = {
    1: "SIGHUP",
    2: "SIGINT",
    3: "SIGQUIT",
    4: "SIGILL",
    6: "SIGABRT",
    7: "SIGBUS",
    9: "SIGKILL",
    11: "SIGSEGV",
    13: "SIGPIPE",
    15: "SIGTERM",
}

#: Free-text caps for the git section: a diff is evidence, not a dump.
_DIFF_CAP_BYTES = 256 * 1024
_STATUS_CAP_LINES = 10_000


class CrashClass(str, Enum):
    """How the observed child ended, in the vocabulary of honest causes."""

    CLEAN_EXIT = "clean_exit"
    ERROR_EXIT = "error_exit"
    SIGNALLED = "signalled"
    TIMED_OUT = "timed_out"
    RESOURCE_KILLED = "resource_killed"
    NEVER_STARTED = "never_started"


@dataclass(frozen=True, slots=True)
class CrashClassification:
    """The state a finished (possibly crashed) run left behind.

    ``recoverable`` is always ``False`` and exists to be read: a consumer
    that asks "can I resume this?" gets the spec's answer from the data,
    not from a doc it did not read.
    """

    state: CrashClass
    exit_code: int | None
    signal: int | None
    duration_ms: float
    workspace_changed: bool
    files_created: int
    files_modified: int
    files_deleted: int
    git_dirty: bool | None
    git_available: bool
    commits: int
    notes: str
    recoverable: bool = False

    def to_json(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "exit_code": self.exit_code,
            "signal": self.signal,
            "signal_name": _SIGNAL_NAMES.get(self.signal) if self.signal else None,
            "duration_ms": round(self.duration_ms, 3),
            "workspace_changed": self.workspace_changed,
            "files_created": self.files_created,
            "files_modified": self.files_modified,
            "files_deleted": self.files_deleted,
            "git_available": self.git_available,
            "git_dirty": self.git_dirty,
            "commits": self.commits,
            "notes": self.notes,
            "resume": "none",
            "recoverable": self.recoverable,
        }


def classify_outcome(
    result: SandboxResult, diff: ManifestDiff, git: GitChanges
) -> CrashClassification:
    """Classify the state after the child ended.

    The precedence is the sandbox's own honesty: ``killed_reason`` is
    the backend's first-hand account of *why it* killed the tree, so it
    outranks the exit code; a negative exit code on POSIX is the kernel's
    account of a signal from elsewhere; only a code the child chose
    itself says the child ended on its own terms.
    """
    if result.killed_reason == "timeout":
        state = CrashClass.TIMED_OUT
        signal = None
    elif result.killed_reason == "memory":
        state = CrashClass.RESOURCE_KILLED
        signal = None
    elif result.killed_reason == "start_timeout":
        # The sandbox's *start* grace overran (ADR-0031): the daemon never
        # answered ``docker create``/``docker start``, so the observed CLI
        # never ran at all. Falling through to the exit-code walk classified
        # this as SIGNALLED — "the CLI died to a signal it did not choose"
        # — a false cause of death for what is a *host* problem; the
        # backend returns it as a normal result with ``exit_code=None``,
        # so only ``killed_reason`` carries the truth.
        state = CrashClass.NEVER_STARTED
        signal = None
    elif result.exit_code is None:
        state = CrashClass.SIGNALLED
        signal = None
    elif result.exit_code < 0:
        state = CrashClass.SIGNALLED
        signal = -result.exit_code
    elif result.exit_code == 0:
        state = CrashClass.CLEAN_EXIT
        signal = None
    else:
        state = CrashClass.ERROR_EXIT
        signal = None

    workspace_changed = diff.changed
    files_created = len(diff.created)
    files_modified = len(diff.modified)
    files_deleted = len(diff.deleted)

    change_bits: list[str] = []
    if files_created:
        change_bits.append(f"{files_created} created")
    if files_modified:
        change_bits.append(f"{files_modified} modified")
    if files_deleted:
        change_bits.append(f"{files_deleted} deleted")
    changes = ", ".join(change_bits) if change_bits else "no file changes"

    if state is CrashClass.CLEAN_EXIT:
        cause = "the observed CLI exited cleanly (0)"
    elif state is CrashClass.ERROR_EXIT:
        cause = f"the observed CLI exited non-zero ({result.exit_code})"
    elif state is CrashClass.TIMED_OUT:
        cause = (
            f"the observer's wall clock ({result.duration_ms:.0f} ms) killed the "
            "whole tree mid-run"
        )
    elif state is CrashClass.RESOURCE_KILLED:
        cause = "the sandbox's resource ceiling killed the whole tree mid-run"
    elif state is CrashClass.NEVER_STARTED:
        cause = (
            "the sandbox never started (start grace overran) — the observed CLI "
            "did not run; a host problem, not a workload death"
        )
    else:
        how = (
            f"signal {signal} ({_SIGNAL_NAMES.get(signal, '?')})"
            if signal
            else "a signal or unaccounted kill"
        )
        cause = f"the observed CLI died to {how} — not an exit it chose"

    git_bit = (
        "git reports a dirty worktree"
        if git.dirty
        else "git reports a clean worktree"
        if git.available
        else "no git evidence (not a repo or git unavailable)"
    )
    commits_bit = f", {len(git.commits)} new commit(s)" if git.commits else ""

    notes = (
        f"{cause} after {result.duration_ms:.0f} ms; {changes}; {git_bit}{commits_bit}. "
        "The state is classified for a human decision — resume is 'none' by "
        "declaration, and nothing re-runs the command."
    )

    return CrashClassification(
        state=state,
        exit_code=result.exit_code,
        signal=signal,
        duration_ms=result.duration_ms,
        workspace_changed=workspace_changed,
        files_created=files_created,
        files_modified=files_modified,
        files_deleted=files_deleted,
        git_dirty=git.dirty,
        git_available=git.available,
        commits=len(git.commits),
        notes=notes,
    )


# ---------------------------------------------------------------------------
# The git observation — git's own view, asked through the same sandbox
# ---------------------------------------------------------------------------


def _cap_text(text: str, *, cap_bytes: int) -> str:
    encoded = text.encode("utf-8", errors="replace")
    if len(encoded) <= cap_bytes:
        return text
    return (
        encoded[:cap_bytes].decode("utf-8", errors="ignore")
        + f"\n… [truncated at {cap_bytes} bytes by the observer]"
    )


def _probe_failure_reason(what: str, result: SandboxResult) -> str:
    """The reason string for a git probe that exited non-zero.

    A probe killed by a corrupt index, a held lock or the wall clock
    usually dies with *empty stdout* — which read naively is a clean
    answer. The reason carries the failure itself instead: the probe's
    name, its exit code, and git's own first stderr line.
    """
    reason = f"{what} exited {result.exit_code}"
    detail = result.stderr.strip().splitlines()
    return f"{reason}: {detail[0]}" if detail else reason


@dataclass(frozen=True, slots=True)
class GitBefore:
    available: bool
    reason: str = ""
    head: str | None = None


async def git_query(sandbox: Sandbox, workspace: Path, args: tuple[str, ...]) -> SandboxResult:
    """One git query against ``workspace``, run through the sandbox.

    Module-level since C7.3: the recorder asks git the same questions
    the observer does, through the same containment, and the two must
    not drift into two vocabularies of "what git said".
    """
    return await sandbox.run(
        SandboxSpec(
            command=("git", *args),
            workspace_path=workspace,
            timeout_seconds=60,
            memory_mb=256,
        )
    )


async def git_before(sandbox: Sandbox, workspace: Path) -> GitBefore:
    """Is this a repo, and where is its HEAD? Asked before the child runs."""
    try:
        inside = await git_query(sandbox, workspace, ("rev-parse", "--is-inside-work-tree"))
    except SandboxError:
        # A host without a git executable must still produce a final
        # bundle. Git is an optional witness, not the observed subject.
        return GitBefore(available=False, reason="git unavailable in sandbox")
    if inside.exit_code != 0:
        return GitBefore(
            available=False,
            reason="not a git worktree (or git unavailable)",
        )
    head: str | None = None
    try:
        resolved = await git_query(sandbox, workspace, ("rev-parse", "HEAD"))
    except SandboxError as exc:
        # The second pre-run probe is guarded like the first: a sandbox
        # that cannot be established between the two probes must not
        # abort the observation before the child even runs — the same
        # message shape git_after's guards answer with.
        return GitBefore(available=False, reason=f"git query failed: {exc}")
    if resolved.exit_code == 0:
        head = resolved.stdout.strip() or None
    return GitBefore(available=True, head=head)


async def git_after(
    sandbox: Sandbox, workspace: Path, before: GitBefore
) -> GitChanges:
    """The full git view after the child ran: status, diff, new commits."""
    if not before.available:
        return GitChanges(available=False, reason=before.reason)

    # Every query here is guarded like git_before's: a sandbox that cannot
    # *start* raises SandboxError rather than returning a result (the sandbox
    # contract), and a start failure after the child completed — a docker
    # daemon that died mid-observe — must not destroy the finished run's
    # evidence by propagating out of ``ObserverCore.observe``. Git is an
    # optional witness, not the observed subject.
    try:
        status = await git_query(sandbox, workspace, ("status", "--porcelain=v1"))
    except SandboxError as exc:
        return GitChanges(available=False, reason=f"git query failed: {exc}")
    if status.exit_code != 0:
        # A failed status is an unknown worktree, not a clean one: git
        # dying mid-probe (corrupt index, held lock) leaves empty
        # stdout, and reading that as a clean tree would be an
        # affirmative false claim about a post-crash workspace — the
        # exact state this module exists to describe honestly.
        return GitChanges(
            available=False, reason=_probe_failure_reason("git status", status)
        )
    status_lines = status.stdout.splitlines()
    status_text = "\n".join(status_lines[:_STATUS_CAP_LINES])
    if len(status_lines) > _STATUS_CAP_LINES:
        # Capped with an explicit marker, not silently dropped: the
        # bundle module's own rule for free-text payloads, applied to
        # the one payload that used to break it.
        status_text += (
            f"\n… [status truncated: kept {_STATUS_CAP_LINES} of "
            f"{len(status_lines)} lines by the observer]"
        )

    diff_text = ""
    if before.head is not None:
        try:
            diff = await git_query(sandbox, workspace, ("diff", "HEAD"))
        except SandboxError as exc:
            return GitChanges(available=False, reason=f"git query failed: {exc}")
        if diff.exit_code != 0:
            return GitChanges(
                available=False, reason=_probe_failure_reason("git diff", diff)
            )
        diff_text = diff.stdout
    else:
        # A repo with no commits before the run: `git diff HEAD` has no
        # HEAD to diff against; everything the child staged or left in
        # the worktree is already in status + the manifest diff.
        diff_text = ""

    head_after = before.head
    try:
        resolved = await git_query(sandbox, workspace, ("rev-parse", "HEAD"))
    except SandboxError as exc:
        return GitChanges(available=False, reason=f"git query failed: {exc}")
    if resolved.exit_code == 0:
        head_after = resolved.stdout.strip() or None

    commits: tuple[dict[str, str], ...] = ()
    if head_after is not None and head_after != before.head:
        try:
            if before.head is not None:
                log = await git_query(
                    sandbox, workspace, ("log", "--oneline", f"{before.head}..{head_after}")
                )
            else:
                # Fresh history: the run made the first commit(s); count is
                # all of it, stated as such.
                log = await git_query(sandbox, workspace, ("log", "--oneline", head_after))
        except SandboxError as exc:
            return GitChanges(available=False, reason=f"git query failed: {exc}")
        # The log probe gets the same treatment as status and diff: a
        # failed query must not be read as "no new commits". The head
        # move (``head_before`` -> ``head_after``) stays recorded either
        # way, so the empty list cannot masquerade as a clean answer.
        if log.exit_code == 0:
            entries = [line for line in log.stdout.splitlines() if line.strip()]
            if len(entries) > _STATUS_CAP_LINES:
                # The log rides the same line budget as status, with its
                # own explicit marker — the commit list is evidence, not
                # a dump, but silence is not a cap.
                total = len(entries)
                entries = entries[:_STATUS_CAP_LINES]
                entries.append(
                    f"… [log truncated: kept {_STATUS_CAP_LINES} of "
                    f"{total} entries by the observer]"
                )
            commits = tuple({"line": entry} for entry in entries)

    return GitChanges(
        available=True,
        status=status_text,
        diff=_cap_text(diff_text, cap_bytes=_DIFF_CAP_BYTES),
        head_before=before.head,
        head_after=head_after,
        commits=commits,
    )


class ObserverCore:
    """The sequencing: skeleton, snapshots, child, snapshots, verdict."""

    def __init__(
        self,
        sandbox: Sandbox,
        *,
        bundle_home: Path,
        observer_version: str = "4.1.0",
    ) -> None:
        self._sandbox = sandbox
        self._bundle_home = bundle_home
        self._observer_version = observer_version

    def bundle_path(self, run_id: str) -> Path:
        return self._bundle_home / "observe" / run_id / "bundle.json"

    async def _git_before(self, workspace: Path) -> GitBefore:
        return await git_before(self._sandbox, workspace)

    async def _git_after(self, workspace: Path, before: GitBefore) -> GitChanges:
        return await git_after(self._sandbox, workspace, before)

    # -- the one public action ------------------------------------------------

    async def observe(
        self,
        command: Sequence[str],
        *,
        workspace: Path,
        timeout_s: int = 600,
        memory_mb: int = 512,
        transcript_cap_kb: int = 2048,
        env: Mapping[str, str] | None = None,
        run_id: str | None = None,
    ) -> ObserveOutcome:
        """Run ``command`` in ``workspace`` and produce the complete T1 bundle.

        The skeleton is on disk before the child is spawned, so a crash
        of the observer or the child leaves an honest ``phase="started"``
        artifact rather than silence. The child itself runs under the
        sandbox's one-shot contract: containment, resource ceilings and
        the whole-tree kill are the backend's, in force for the entire
        run — including the kill the wall clock performs at ``timeout_s``.
        """
        if not command:
            raise SandboxError("observe needs a non-empty command")
        rid = run_id or uuid.uuid4().hex
        bundle = ObserveBundle(
            run_id=rid,
            command=tuple(command),
            workspace=str(workspace),
            observer_version=self._observer_version,
        )
        path = self.bundle_path(rid)
        bundle.write(path)  # phase="started" — the crash marker

        cap = transcript_cap_kb * 1024

        manifest_before = snapshot_manifest(workspace)
        git_before = await self._git_before(workspace)

        result = await self._sandbox.run(
            SandboxSpec(
                command=tuple(command),
                workspace_path=workspace,
                env=dict(env) if env else {},
                timeout_seconds=float(timeout_s),
                memory_mb=memory_mb,
            )
        )

        manifest_after = snapshot_manifest(workspace)
        diff = ManifestDiff.between(manifest_before, manifest_after)
        git_after = await self._git_after(workspace, git_before)
        classification = classify_outcome(result, diff, git_after)

        bundle.child = {
            "exit_code": result.exit_code,
            "timed_out": result.timed_out,
            "killed_reason": result.killed_reason,
            "duration_ms": round(result.duration_ms, 3),
            "peak_rss_mb": result.peak_rss_mb,
            "backend": result.backend,
            "isolation_level": result.isolation_level.name,
            "truncated_output": result.truncated_output,
        }
        bundle.transcript_stdout = capped_stream(
            "stdout", result.stdout, cap_bytes=cap
        )
        bundle.transcript_stderr = capped_stream(
            "stderr", result.stderr, cap_bytes=cap
        )
        bundle.manifest = {
            "before_count": manifest_before.count,
            "after_count": manifest_after.count,
            # "It is complete or it says it is not": an unreadable file or an
            # unlistable directory leaves the walk short of the whole tree,
            # and "no file changes" must never silently cover that.
            "before_incomplete": manifest_before.incomplete,
            "after_incomplete": manifest_after.incomplete,
            "manifest_errors": sorted(
                set(manifest_before.errors) | set(manifest_after.errors)
            ),
            **diff.to_json(),
        }
        bundle.git = git_after
        bundle.classification = classification.to_json()
        bundle.finalise()
        bundle.write(path)

        return ObserveOutcome(
            run_id=rid,
            bundle=bundle,
            result=result,
            classification=classification,
            bundle_path=path,
        )


@dataclass(frozen=True, slots=True)
class ObserveOutcome:
    """Everything one observe run produced: the artifact and the verdict."""

    run_id: str
    bundle: ObserveBundle
    result: SandboxResult
    classification: CrashClassification
    bundle_path: Path

    @property
    def evidence_tier(self) -> str:
        return EVIDENCE_TIER
