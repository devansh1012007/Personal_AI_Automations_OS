"""The worktree merge gate — parallel subagent work enters through here.

The ambient-orchestrator spec (§1 item 2) gives parallel subagent worktrees
a home with **the improve-gate shape** (``paa.improve.pipeline``): propose →
validate → human gate → apply. This module is that shape over
:func:`paa.thread.engine.create_worktree` results, with the two lines the
improve loop holds at all costs held here too:

* **No gate is ever model-decided.** Validation is deterministic — a diff
  size guard, a both-sides-touched conflict scan, source cleanliness, and
  whatever pluggable validators the host injects (a test-run hook among
  them; the gate runs none of its own by default). The only approval that
  exists is the one an explicit :func:`approve` call records, bound — per
  ADR-0061's rule for every outbound action — **to the sha256 of the exact
  proposal**: the approver names the digest they saw, and :func:`apply`
  executes only behind an approval whose ``proposal_sha256`` equals the
  digest of the proposal in hand. A digest mismatch is a refusal
  (``APPROVAL_DIGEST_MISMATCH``); a free-text "yes" approves nothing.
* **A failure leaves the target untouched.** The merge is the *only*
  effect in the whole module, it runs last, behind every guard, and a
  failed or timed-out merge is followed by a best-effort
  ``git merge --abort`` — fail closed, never half-landed. A proposal is
  never applied by the stage that produced it; the gate's answer to "can
  I merge?" is a reviewable record, never an auto-merge.

The lifecycle, and what each stage may and may not do:

1. :func:`propose_merge` — computes the diff in the worktree, the branch
   point, the touched files, and the source's uncommitted state; records
   the proposal (with the source segment's workspace verdict from the
   crash-truth story attached, when the caller passes one) and hashes it.
   **No merging happens here.**
2. :func:`validate` — runs the deterministic checks over the proposal and
   folds the results into a new proposal whose digest now binds the
   validation evidence too: the artifact a reviewer reads is the artifact
   every later stage acted on. A failed check is a recorded outcome, not
   an exception; what refuses downstream is the gate order itself.
3. :func:`approve` — the human gate. Requires the approver identity and
   the digest of the exact proposal being approved, refuses unvalidated or
   failed validation (refusal is first-class; the gate does not override
   its own deterministic checks), and returns the decision record the
   caller journals.
4. :func:`apply` — re-verifies the world the proposal described (target
   and source heads unchanged, source still clean, no merge already in
   progress), then and only then merges. The re-verification is the
   honesty half of the binding: an approval bound to a digest approves
   *that* diff, and a target that moved since propose re-opens the
   question instead of silently merging something else.

Decisions are plain dicts the caller journals (this module imports no
ledger — the thread engine's journal is its caller's to wire, and the
gate stays a pure library over git). Every git spawn carries the same
wall-clock bound :func:`paa.thread.engine.create_worktree` runs under, and
the same host-side split: the control plane arranging and landing
workspace state directly, not through the sandbox.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from paa.ledger.events import canonical_json
from paa.thread.errors import ThreadError

__all__ = [
    "DECISION_APPROVED",
    "DEFAULT_MAX_DIFF_BYTES",
    "DEFAULT_MAX_FILES",
    "MERGE_PROPOSAL_SCHEMA",
    "MergeApproval",
    "MergeProposal",
    "MergeValidator",
    "ValidatorOutcome",
    "apply",
    "approve",
    "propose_merge",
    "validate",
]

#: The proposal artifact's identity tag (not yet persisted to disk by this
#: module — the digest is the identity the gate acts on — but a file that
#: carries the tag must be a merge proposal, whatever its filename says).
MERGE_PROPOSAL_SCHEMA = "paa-thread-merge-proposal/1"

#: The one decision that opens apply's door. Refusals are recorded by the
#: caller (there is no apply behind them); the vocabulary is the improve
#: gate's own, so the two gates read alike.
DECISION_APPROVED = "approved"

#: The size guard's defaults: a parallel subagent's work is a reviewable
#: change, not a repository move. Both caps are per-call parameters — a
#: host that knows its worktrees can widen them, and the widened numbers
#: are then the ones the size-guard outcome names.
DEFAULT_MAX_DIFF_BYTES: int = 1_048_576
DEFAULT_MAX_FILES: int = 500

#: Wall-clock bound on each git spawn — :func:`paa.thread.engine._GIT_TIMEOUT_S`'s
#: value, restated because importing a private from the engine would couple the
#: gate to the engine's module layout for a number that must simply not drift
#: upward silently. The observer's ``git_query`` bound, again.
_GIT_TIMEOUT_S: float = 60.0

#: Bounded previews: how many lines of stat output and how many named files
#: ride in an outcome's detail or a proposal's preview. Beyond the cap the
#: counts still say so — a bounded row that admits it is bounded.
_BOUNDED_LINES: int = 100
_BOUNDED_NAMES: int = 20
_BOUNDED_DETAIL: int = 300

#: A git object id (SHA-1 and SHA-256 repositories alike). Every id this
#: module puts back into a git argv came from git's own output, is verified
#: to be an oid, and rides as one fixed argv element — never a shell string.
_OID_RE = re.compile(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}")


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _bounded(text: str, cap: int = _BOUNDED_DETAIL) -> str:
    """A detail string that carries its own truncation marker."""
    if len(text) <= cap:
        return text
    return text[:cap] + f"… (+{len(text) - cap} chars)"


def _bounded_preview(lines: Sequence[str], cap: int = _BOUNDED_LINES) -> str:
    """Bounded multi-line preview; the count of cut lines is stated, never dropped."""
    if len(lines) <= cap:
        return "\n".join(lines)
    return "\n".join(lines[:cap]) + f"\n… (+{len(lines) - cap} more lines)"


# ---------------------------------------------------------------------------
# The artifacts
# ---------------------------------------------------------------------------

MergeValidator = Callable[["MergeProposal"], Awaitable["ValidatorOutcome"]]
"""A pluggable validation seam — a test-run hook among others.

The host owns what this is (the same split the improve loop's ``Approver``
makes): the gate only ever *calls* it, once, with the validated-content
proposal, and records the outcome. A validator that raises is recorded as
a failed outcome naming the raise — fail closed, never swallowed; a
validator that is cancelled is not an outcome at all and propagates.
"""


@dataclass(frozen=True, slots=True)
class ValidatorOutcome:
    """One deterministic check's verdict: named, passed or not, with a detail."""

    name: str
    passed: bool
    detail: str = ""

    def to_record(self) -> dict[str, Any]:
        return {"name": self.name, "passed": self.passed, "detail": _bounded(self.detail)}


@dataclass(frozen=True, slots=True)
class MergeProposal:
    """A described merge: what would land, from where, onto what — nothing applied.

    ``sha256`` (over the canonical JSON of the whole proposal, validations
    included) is the identity every later stage consumes, exactly the
    improve proposal's rule: the thing validated is the thing the human
    approved is the thing applied. ``workspace_state`` is the crash-truth
    verdict dict of the source worktree's segment (Task A), carried
    verbatim so a proposal made from drifted half-finished work *is* a
    proposal that says so — and hashes differently for saying it.
    """

    source_worktree: str
    target_repo: str
    source_branch: str
    target_branch: str
    base_sha: str
    """The branch point: ``git merge-base`` of target and source at propose time."""
    source_sha: str
    target_sha: str
    diff_sha256: str
    """The content identity of the exact patch the branch adds (base → source)."""
    diff: str
    """The full patch, computed via git in the worktree — the reviewable artifact."""
    diff_stat: str
    files: tuple[str, ...]
    """Every file the patch touches (the conflict scan's left side)."""
    uncommitted: tuple[str, ...]
    """The source worktree's uncommitted state, verbatim porcelain lines.

    A merge carries commits, not working trees: uncommitted half-work is
    the T1 honesty story from the other side, and the dirty-source
    validation fails while this tuple is non-empty — the caller commits
    first and re-proposes, because silently dropping the half-run's bytes
    is the one merge this gate must never perform.
    """
    summary: str
    workspace_state: dict[str, Any] | None = None
    validations: tuple[dict[str, Any], ...] = ()

    def to_json(self) -> dict[str, Any]:
        """The proposal's canonical form — exactly the fields the digest commits to."""
        return {
            "schema": MERGE_PROPOSAL_SCHEMA,
            "source_worktree": self.source_worktree,
            "target_repo": self.target_repo,
            "source_branch": self.source_branch,
            "target_branch": self.target_branch,
            "base_sha": self.base_sha,
            "source_sha": self.source_sha,
            "target_sha": self.target_sha,
            "diff_sha256": self.diff_sha256,
            "diff": self.diff,
            "diff_stat": self.diff_stat,
            "files": list(self.files),
            "uncommitted": list(self.uncommitted),
            "summary": self.summary,
            "workspace_state": self.workspace_state,
            "validations": [dict(validation) for validation in self.validations],
        }

    def sha256(self) -> str:
        """The proposal's content address — what an approval binds to."""
        return hashlib.sha256(canonical_json(self.to_json()).encode("utf-8")).hexdigest()

    def with_validations(self, results: Sequence[ValidatorOutcome]) -> MergeProposal:
        """The same proposal carrying its validation evidence — a new digest.

        Frozen: a proposal is never mutated after the fact. The replacement
        is the artifact the human gate and apply consume, so the digest an
        approver binds to covers the validations they read beside the diff.
        """
        return dataclasses.replace(
            self, validations=tuple(result.to_record() for result in results)
        )


@dataclass(frozen=True, slots=True)
class MergeApproval:
    """The human gate's decision: who approved, exactly what, when.

    ``proposal_sha256`` is the binding — the approver asserted the digest of
    the exact proposal they read, and :func:`apply` re-checks it against the
    proposal in hand before any effect. The identity is *asserted* (the
    improve gate's rule): the record says who the caller says decided, and
    a reviewer who needs more asks out of band.
    """

    decision: str
    approver_kind: str
    approver_id: str
    proposal_sha256: str
    note: str = ""
    recorded_at: str = ""

    def __post_init__(self) -> None:
        if self.decision != DECISION_APPROVED:
            raise ThreadError(
                f"a merge approval must be {DECISION_APPROVED!r}, not {self.decision!r}; "
                "the vocabulary is closed so no reader ever meets a verdict it "
                "cannot interpret",
                reason="APPROVAL_DECISION_UNKNOWN",
            )
        if not self.approver_kind.strip() or not self.approver_id.strip():
            raise ThreadError(
                "an approval needs a non-empty approver kind and id; an "
                "anonymous approval is an absent one",
                reason="APPROVER_IDENTITY_MISSING",
            )

    def to_record(self) -> dict[str, Any]:
        """The journal-ready decision record."""
        return {
            "decision": self.decision,
            "approver_kind": self.approver_kind,
            "approver_id": self.approver_id,
            "proposal_sha256": self.proposal_sha256,
            "note": self.note,
            "recorded_at": self.recorded_at,
        }


# ---------------------------------------------------------------------------
# The git half — engine.py's spawn discipline, bounded, fixed argv, no shell
# ---------------------------------------------------------------------------


async def _git(cwd: Path, *args: str) -> tuple[int, str, str]:
    """One bounded git spawn; returns (returncode, stdout, stderr).

    ``git`` is exec'd with a fixed argv (never a shell) against ``cwd``,
    with the engine's wall-clock bound: a spawn that answers nothing in
    time is killed, reaped, and refused — the control plane does not hang
    on a stuck git, here any more than in ``create_worktree``.
    """
    try:
        proc = await asyncio.create_subprocess_exec(
            "git",
            "-C",
            str(cwd),
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        raise ThreadError(
            "git is unavailable — the merge gate needs the git binary on PATH",
            target=str(cwd),
        ) from exc
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=_GIT_TIMEOUT_S)
    except TimeoutError:
        proc.kill()
        await proc.communicate()  # reap the killed child, never a zombie
        raise ThreadError(
            f"git did not answer within {_GIT_TIMEOUT_S:.0f}s and was killed — "
            "the merge gate refuses to hang on a stuck git",
            target=str(cwd),
            argv=" ".join(args)[:200],
        ) from None
    decoded_out = out.decode("utf-8", errors="replace")
    decoded_err = err.decode("utf-8", errors="replace")
    return proc.returncode if proc.returncode is not None else -1, decoded_out, decoded_err


async def _git_ok(cwd: Path, *args: str) -> str:
    """A git query that must succeed; its stripped stdout, or a refusal with stderr."""
    code, out, err = await _git(cwd, *args)
    if code != 0:
        raise ThreadError(
            f"git {' '.join(args)[:120]} failed in {cwd}",
            target=str(cwd),
            returncode=code,
            stderr=err[-400:],
        )
    return out.strip()


def _require_oid(value: str, what: str) -> str:
    """A commit id git handed back, verified to be one before it enters an argv."""
    if not _OID_RE.fullmatch(value):
        raise ThreadError(
            f"git returned something that is not a commit id for {what}",
            reason="GIT_OUTPUT_MALFORMED",
            value=value[:80],
        )
    return value


async def _require_repo(path: Path, what: str) -> None:
    code, out, _err = await _git(path, "rev-parse", "--is-inside-work-tree")
    if code != 0 or out.strip() != "true":
        raise ThreadError(
            f"{path} is not a git repository — the merge gate's {what} needs one",
            target=str(path),
            role=what,
        )


async def _abort_merge(target: Path) -> bool:
    """Best-effort ``git merge --abort``; True when the target verifiably backed out.

    The fail-closed half of :func:`apply`: a merge that did not land must
    not leave the target half-landed either. An abort that itself fails is
    reported (the refusal names it) rather than retried or hidden — the
    operator then sees a target that may still be mid-merge, which is the
    honest state, not a quiet one.
    """
    try:
        code, _out, _err = await _git(target, "merge", "--abort")
    except ThreadError:
        return False
    return code == 0


async def _restore_target(target: Path) -> bool | None:
    """Undo a merge that did not land; ``None`` when there was nothing to undo.

    The distinction is the honest one: a merge that refused to *start*
    (a dirty target, a precondition git itself rejects) never opened
    MERGE_HEAD, so there is nothing to abort and nothing to restore — the
    target is exactly as the caller left it. A merge that *started* and
    failed is aborted; ``True`` when the abort verified clean, ``False``
    when it could not (the refusal says the target may still be mid-merge).
    """
    mid_code, _out, _err = await _git(target, "rev-parse", "-q", "--verify", "MERGE_HEAD")
    if mid_code != 0:
        return None
    return await _abort_merge(target)


def _restore_wording(restored: bool | None) -> str:
    if restored is None:
        return "the merge never started — the target is exactly as it was"
    if restored:
        return "the target was restored"
    return "the abort could not be verified — the target may still be mid-merge"


# ---------------------------------------------------------------------------
# Stage 1 — propose
# ---------------------------------------------------------------------------


async def propose_merge(
    source_worktree: Path,
    target_repo: Path,
    *,
    summary: str,
    workspace_state: Mapping[str, Any] | None = None,
) -> MergeProposal:
    """Compute and record a merge proposal. **Nothing is merged here.**

    The diff is computed via git *in the worktree* (base → source head),
    the branch point is ``git merge-base`` in the target, and the source's
    uncommitted state is recorded verbatim — the proposal describes the
    world as git sees it, never as anyone hopes it is.
    ``workspace_state`` is the caller's carry-through of the source
    segment's crash-truth verdict (``Segment.workspace_state``): a proposal
    from drifted half-finished work carries the ``DRIFTED`` verdict — and
    hashes differently for carrying it, so the approval binds the context
    the approver saw, not just the patch.

    Refusals: a source or target that is not a git repository, histories
    with no common ancestor (an unrelated target is not a merge's business),
    a diff git could not compute, an empty summary.
    """
    source = Path(source_worktree).resolve()
    target = Path(target_repo).resolve()
    if not summary.strip():
        raise ThreadError(
            "a merge proposal needs a non-empty summary",
            reason="SUMMARY_REQUIRED",
        )
    await _require_repo(source, "source worktree")
    await _require_repo(target, "target repository")

    source_sha = _require_oid(await _git_ok(source, "rev-parse", "HEAD"), "source HEAD")
    source_branch = await _git_ok(source, "rev-parse", "--abbrev-ref", "HEAD")
    target_sha = _require_oid(await _git_ok(target, "rev-parse", "HEAD"), "target HEAD")
    target_branch = await _git_ok(target, "branch", "--show-current")

    base_code, base_out, base_err = await _git(target, "merge-base", target_sha, source_sha)
    if base_code != 0:
        raise ThreadError(
            "no common ancestor between the source worktree and the target — "
            "merging unrelated histories is not this gate's business",
            reason="NO_COMMON_BASE",
            source=str(source),
            target=str(target),
            stderr=base_err[-400:],
        )
    base_sha = _require_oid(base_out.strip(), "merge base")

    diff_code, diff_out, diff_err = await _git(source, "diff", base_sha, source_sha)
    if diff_code != 0:
        raise ThreadError(
            "the source diff could not be computed",
            reason="SOURCE_DIFF_FAILED",
            source=str(source),
            stderr=diff_err[-400:],
        )
    files_out = await _git_ok(source, "diff", "--name-only", base_sha, source_sha)
    files = tuple(sorted(line for line in files_out.splitlines() if line.strip()))
    stat_out = await _git_ok(source, "diff", "--stat", base_sha, source_sha)
    status_out = await _git_ok(source, "status", "--porcelain=v1")
    uncommitted = tuple(sorted(line for line in status_out.splitlines() if line.strip()))

    return MergeProposal(
        source_worktree=str(source),
        target_repo=str(target),
        source_branch=source_branch,
        target_branch=target_branch,
        base_sha=base_sha,
        source_sha=source_sha,
        target_sha=target_sha,
        diff_sha256=hashlib.sha256(diff_out.encode("utf-8")).hexdigest(),
        diff=diff_out,
        diff_stat=_bounded_preview(stat_out.splitlines()),
        files=files,
        uncommitted=uncommitted,
        summary=summary,
        workspace_state=dict(workspace_state) if workspace_state is not None else None,
    )


# ---------------------------------------------------------------------------
# Stage 2 — validate
# ---------------------------------------------------------------------------


async def validate(
    proposal: MergeProposal,
    *,
    validators: Sequence[MergeValidator] = (),
    max_diff_bytes: int = DEFAULT_MAX_DIFF_BYTES,
    max_files: int = DEFAULT_MAX_FILES,
) -> MergeProposal:
    """Run the deterministic validators; return the proposal carrying the evidence.

    Built-ins, in order: the **size guard** (diff bytes and file count
    against the caps — a reviewable change, not a repository move), the
    **dirty-source** check (uncommitted half-work would be silently dropped
    by any merge, so it fails while it exists), **target freshness** (the
    target head is where the proposal left it — a moved target re-opens the
    question), and the **conflict scan** (files the patch touches against
    files the target changed since the branch point — a heuristic overlap
    check that names the hot files; git itself remains the conflict judge
    at apply time). Then the injected validators run, one call each, in
    order; a validator that raises is recorded as a failed outcome naming
    the raise, and a cancelled one propagates (cancellation is not an
    outcome).

    No check here raises for a *failed* check — failures are recorded
    outcomes, and the gate order (approve, then apply) is what refuses on
    them. A git failure that means the gate cannot even look (the target
    vanished mid-validation) is a refusal, as in :func:`propose_merge`.
    """
    results: list[ValidatorOutcome] = []

    diff_bytes = len(proposal.diff.encode("utf-8"))
    within = diff_bytes <= max_diff_bytes and len(proposal.files) <= max_files
    results.append(
        ValidatorOutcome(
            "size-guard",
            within,
            f"diff {diff_bytes} bytes / {len(proposal.files)} files against caps "
            f"{max_diff_bytes} / {max_files}",
        )
    )

    dirty = bool(proposal.uncommitted)
    named_uncommitted = ", ".join(proposal.uncommitted[:_BOUNDED_NAMES])
    if len(proposal.uncommitted) > _BOUNDED_NAMES:
        named_uncommitted += f" (+{len(proposal.uncommitted) - _BOUNDED_NAMES} more)"
    results.append(
        ValidatorOutcome(
            "dirty-source",
            not dirty,
            "the source worktree is clean"
            if not dirty
            else "the merge would silently drop uncommitted work in the source: "
            + named_uncommitted,
        )
    )

    target = Path(proposal.target_repo)
    target_head = await _git_ok(target, "rev-parse", "HEAD")
    moved = target_head != proposal.target_sha
    results.append(
        ValidatorOutcome(
            "target-moved",
            not moved,
            f"target HEAD {target_head[:12]} matches the proposal"
            if not moved
            else f"the target moved since propose ({proposal.target_sha[:12]} → "
            f"{target_head[:12]}): re-propose against the new head",
        )
    )

    code, changed_out, changed_err = await _git(
        target, "diff", "--name-only", proposal.base_sha, target_head
    )
    if code != 0:
        results.append(
            ValidatorOutcome(
                "conflict-scan",
                False,
                f"the target's changes since the branch point could not be listed: "
                f"{_bounded(changed_err.strip())}",
            )
        )
    else:
        changed_on_target = {
            line for line in changed_out.splitlines() if line.strip()
        }
        overlap = sorted(set(proposal.files) & changed_on_target)
        named_overlap = ", ".join(overlap[:_BOUNDED_NAMES])
        if len(overlap) > _BOUNDED_NAMES:
            named_overlap += f" (+{len(overlap) - _BOUNDED_NAMES} more)"
        results.append(
            ValidatorOutcome(
                "conflict-scan",
                not overlap,
                "no file is touched on both sides since the branch point"
                if not overlap
                else "files changed on both sides since the branch point "
                f"({len(overlap)}): {named_overlap}",
            )
        )

    for validator in validators:
        name = getattr(validator, "__name__", "validator")
        try:
            outcome = await validator(proposal)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # a raise is the outcome, recorded, never swallowed
            results.append(
                ValidatorOutcome(
                    name,
                    False,
                    f"validator raised {type(exc).__name__}: {_bounded(str(exc))}",
                )
            )
        else:
            results.append(outcome)

    return proposal.with_validations(results)


# ---------------------------------------------------------------------------
# Stage 3 — the human gate
# ---------------------------------------------------------------------------


def approve(
    proposal: MergeProposal,
    *,
    approver_id: str,
    digest: str,
    approver_kind: str = "human",
    note: str = "",
) -> MergeApproval:
    """The human gate: record the decision, bound to the digest they read.

    The approver passes the sha256 of the exact proposal being approved —
    the digest, never free text (ADR-0061's approval-binding rule). A
    digest that does not match the proposal in hand is a refusal
    (``APPROVAL_DIGEST_MISMATCH``) naming both digests, so the mismatch is
    a fact on the record rather than a silent pivot onto different bytes.

    Gate order, enforced: an unvalidated proposal (``UNVALIDATED``) and a
    proposal with failed validations (``VALIDATION_NOT_PASSED``, the failed
    checks named) cannot be approved — refusal is first-class, and this
    gate does not override its own deterministic checks. Fix the source
    and re-propose; the recorded refusals are the audit trail of what was
    refused, which is what makes the approvals meaningful.

    Synchronous on purpose: no effect happens here, so there is nothing to
    await — the decision is a pure record the caller journals.
    """
    if not approver_kind.strip() or not approver_id.strip():
        raise ThreadError(
            "an approval needs a non-empty approver kind and id; an anonymous "
            "approval is an absent one",
            reason="APPROVER_IDENTITY_MISSING",
        )
    if digest != proposal.sha256():
        raise ThreadError(
            "the approval digest does not match the proposal in hand — approval "
            "binds to the sha256 of the exact proposal, never free text",
            reason="APPROVAL_DIGEST_MISMATCH",
            expected=proposal.sha256(),
            received=digest,
        )
    if not proposal.validations:
        raise ThreadError(
            "the proposal has never been validated — the gate order is propose "
            "→ validate → approve → apply",
            reason="UNVALIDATED",
            proposal_sha256=proposal.sha256(),
        )
    failed = [str(v.get("name")) for v in proposal.validations if not v.get("passed")]
    if failed:
        raise ThreadError(
            f"validation failed ({', '.join(failed[:_BOUNDED_NAMES])}) — the gate "
            "records refusals, not overrides; fix the source and re-propose",
            reason="VALIDATION_NOT_PASSED",
            failed=failed[:_BOUNDED_NAMES],
            proposal_sha256=proposal.sha256(),
        )
    return MergeApproval(
        decision=DECISION_APPROVED,
        approver_kind=approver_kind,
        approver_id=approver_id,
        proposal_sha256=proposal.sha256(),
        note=note[:200],
        recorded_at=_now_iso(),
    )


# ---------------------------------------------------------------------------
# Stage 4 — apply, the one effect
# ---------------------------------------------------------------------------


async def apply(
    proposal: MergeProposal,
    approval: MergeApproval | None = None,
    *,
    message: str | None = None,
) -> dict[str, Any]:
    """Merge the approved proposal into the target, or refuse with nothing done.

    Guards, all before any effect: an approval must exist
    (``APPROVAL_MISSING``), be an approval (``APPROVAL_NOT_APPROVED``),
    bind to *this* proposal's digest (``APPROVAL_DIGEST_MISMATCH``), and the
    proposal must carry passing validations (``UNVALIDATED`` /
    ``VALIDATION_FAILED``). Then the world the proposal described is
    re-verified: target and source heads unchanged (``TARGET_MOVED`` /
    ``SOURCE_MOVED``), source still clean (``DIRTY_SOURCE``), and no merge
    already in progress in the target (``TARGET_MID_MERGE``) — an approval
    of a digest is an approval of that diff against that base, and a moved
    world re-opens the question instead of silently merging something else.

    The merge is ``git merge --no-ff`` of the source commit into the
    target: a merge commit always, so the landing is attributable and
    named (default message carries the proposal digest and the summary).
    A failed or timed-out merge is followed by a best-effort
    ``git merge --abort`` — the target is restored or the refusal says so
    in plain terms (``MERGE_FAILED`` / ``MERGE_TIMEOUT``). Fail closed,
    every time.

    Returns the result record the caller journals; this module imports no
    ledger.
    """
    target = Path(proposal.target_repo)
    source = Path(proposal.source_worktree)

    if approval is None:
        raise ThreadError(
            "the merge gate requires the recorded human approval; none was "
            "carried — this is a gated door, not a conveyor",
            reason="APPROVAL_MISSING",
            proposal_sha256=proposal.sha256(),
        )
    if approval.decision != DECISION_APPROVED:
        raise ThreadError(
            f"the carried decision is {approval.decision!r}, not an approval; "
            "apply refuses to land a change the gate refused",
            reason="APPROVAL_NOT_APPROVED",
            proposal_sha256=proposal.sha256(),
        )
    if approval.proposal_sha256 != proposal.sha256():
        raise ThreadError(
            "the carried approval binds a different proposal digest than the "
            "proposal in hand — apply refuses; re-approve the artifact you "
            "actually read",
            reason="APPROVAL_DIGEST_MISMATCH",
            expected=proposal.sha256(),
            received=approval.proposal_sha256,
        )
    if not proposal.validations:
        raise ThreadError(
            "the proposal was never validated — apply refuses an unvalidated "
            "merge even behind an approval",
            reason="UNVALIDATED",
            proposal_sha256=proposal.sha256(),
        )
    failed = [str(v.get("name")) for v in proposal.validations if not v.get("passed")]
    if failed:
        raise ThreadError(
            f"validation failed ({', '.join(failed[:_BOUNDED_NAMES])}) — apply "
            "refuses to land behind a failed gate",
            reason="VALIDATION_FAILED",
            failed=failed[:_BOUNDED_NAMES],
            proposal_sha256=proposal.sha256(),
        )

    # The world re-verified, before any effect.
    target_head = await _git_ok(target, "rev-parse", "HEAD")
    if target_head != proposal.target_sha:
        raise ThreadError(
            "the target moved since the proposal was made — the approved digest "
            "describes a merge onto a base that no longer is; re-propose",
            reason="TARGET_MOVED",
            proposed=proposal.target_sha,
            current=target_head,
        )
    source_head = await _git_ok(source, "rev-parse", "HEAD")
    if source_head != proposal.source_sha:
        raise ThreadError(
            "the source worktree moved since the proposal was made — the "
            "approved digest no longer describes what would land; re-propose",
            reason="SOURCE_MOVED",
            proposed=proposal.source_sha,
            current=source_head,
        )
    status_code, status_out, _status_err = await _git(source, "status", "--porcelain=v1")
    if status_code != 0:
        raise ThreadError(
            "the source worktree's status could not be read — the gate refuses "
            "to merge a tree it cannot see",
            reason="SOURCE_STATUS_FAILED",
            source=str(source),
        )
    if status_out.strip():
        raise ThreadError(
            "the source worktree has uncommitted changes — the approved digest "
            "does not cover them; commit and re-propose",
            reason="DIRTY_SOURCE",
            source=str(source),
            uncommitted=status_out.strip().splitlines()[:_BOUNDED_NAMES],
        )
    mid_code, _mid_out, _mid_err = await _git(
        target, "rev-parse", "-q", "--verify", "MERGE_HEAD"
    )
    if mid_code == 0:
        raise ThreadError(
            "a previous merge is still in progress in the target — resolve or "
            "abort it first; this gate refuses to stack merges",
            reason="TARGET_MID_MERGE",
            target=str(target),
        )

    merge_message = (
        message
        if message is not None
        else f"merge: {proposal.summary[:200]} (proposal {proposal.sha256()[:12]})"
    )
    try:
        code, _out, err = await _git(
            target, "merge", "--no-ff", "-m", merge_message, proposal.source_sha
        )
    except ThreadError as exc:
        restored = await _restore_target(target)
        raise ThreadError(
            f"the merge did not complete within {_GIT_TIMEOUT_S:.0f}s and was "
            f"killed — {_restore_wording(restored)}",
            reason="MERGE_TIMEOUT",
            target=str(target),
            aborted=restored,
        ) from exc
    if code != 0:
        restored = await _restore_target(target)
        raise ThreadError(
            f"the merge failed — {_restore_wording(restored)}",
            reason="MERGE_FAILED",
            target=str(target),
            returncode=code,
            stderr=err[-400:],
            aborted=restored,
        )

    target_after = await _git_ok(target, "rev-parse", "HEAD")
    return {
        "status": "applied",
        "proposal_sha256": proposal.sha256(),
        "source_worktree": proposal.source_worktree,
        "target_repo": proposal.target_repo,
        "source_sha": proposal.source_sha,
        "base_sha": proposal.base_sha,
        "target_sha_before": proposal.target_sha,
        "merge_commit": target_after,
        "message": merge_message,
        "approval": approval.to_record(),
    }
