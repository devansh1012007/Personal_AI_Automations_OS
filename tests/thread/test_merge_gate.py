"""The worktree merge gate — propose → validate → human gate → apply, for real.

Everything here runs against a real tiny git repository (``git init`` via
subprocess, offline): the diff is git's own, the branch point is git's own
merge-base, the merge is a real ``git merge --no-ff``. What the tests
assert is the gate's shape, from the artifacts:

* propose computes and hashes a proposal and merges **nothing**;
* validate records deterministic outcomes (size guard, dirty source,
  target freshness, conflict scan) plus whatever validators the host
  injects — a raise is a recorded failure, never swallowed;
* the human gate binds approval to the sha256 of the exact proposal
  (the wrong digest is a refusal, and a free-text yes approves nothing);
* apply executes only behind a matching, passing, digest-bound approval,
  re-verifies the world before any effect, and fails closed — a merge
  that did not land leaves the target exactly as it was;
* the crash-truth workspace verdict from the interrupted-close story
  rides on the proposal and changes its digest — a proposal made from
  drifted half-finished work *is* one that says so.
"""

from __future__ import annotations

import asyncio
import re
import subprocess
from pathlib import Path

import pytest

from paa.thread.engine import create_worktree
from paa.thread.errors import ThreadError
from paa.thread.merge_gate import (
    MergeApproval,
    MergeProposal,
    ValidatorOutcome,
    apply,
    approve,
    propose_merge,
    validate,
)
from tests.thread.conftest import git


def _git_out(repo: Path, *args: str) -> str:
    """One host-side git query whose stdout the test actually reads."""
    result = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


def _commit(repo: Path, filename: str, content: str, message: str) -> None:
    """One deterministic commit on ``repo`` (worktree or target alike)."""
    (repo / filename).write_text(content, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", message)


def _passing_validator(name: str = "fake-tests"):
    async def validator(proposal: MergeProposal) -> ValidatorOutcome:
        return ValidatorOutcome(name, True, f"{name} passed")

    return validator


def _failing_validator(name: str = "fake-tests"):
    async def validator(proposal: MergeProposal) -> ValidatorOutcome:
        return ValidatorOutcome(name, False, f"{name} failed")

    return validator


def _raising_validator():
    async def validator(proposal: MergeProposal) -> ValidatorOutcome:
        raise RuntimeError("the test rig exploded")

    return validator


def _hand_approval(proposal: MergeProposal) -> MergeApproval:
    """An approval minted directly — for exercising apply's own defenses."""
    return MergeApproval(
        decision="approved",
        approver_kind="human",
        approver_id="operator",
        proposal_sha256=proposal.sha256(),
        recorded_at="2026-12-18T00:00:00.000+00:00",
    )


async def _worktree_branch(tmp_path: Path, base: Path, name: str) -> Path:
    """A fresh worktree of ``base`` via the engine's own creation path."""
    return await create_worktree(
        base, branch=name, path=tmp_path / f"wt-{name.replace('/', '-')}"
    )


async def _clean_proposal(tmp_path: Path, git_repo: Path) -> MergeProposal:
    """The happy-path source: a worktree one committed change ahead."""
    source = await _worktree_branch(tmp_path, git_repo, "paa-thread/clean")
    _commit(source, "feature.txt", "the subagent's work\n", "add feature")
    return await propose_merge(
        source, git_repo, summary="merge the subagent's feature work"
    )


class TestPropose:
    async def test_a_proposal_describes_the_merge_and_merges_nothing(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        proposal = await _clean_proposal(tmp_path, git_repo)

        seed_sha = _git_out(git_repo, "rev-parse", "HEAD")
        assert proposal.source_branch == "paa-thread/clean"
        assert proposal.target_branch == _git_out(git_repo, "branch", "--show-current")
        assert proposal.base_sha == seed_sha  # the branch point is the seed
        assert proposal.files == ("feature.txt",)
        assert re.fullmatch(r"[0-9a-f]{64}", proposal.diff_sha256)
        assert "the subagent's work" in proposal.diff
        assert proposal.uncommitted == ()
        assert proposal.validations == ()  # propose validates nothing itself
        assert len(proposal.sha256()) == 64

        # Propose is read-only over the target: no commit landed.
        assert _git_out(git_repo, "rev-parse", "HEAD") == seed_sha

    async def test_the_same_inputs_propose_the_same_digest(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        source = await _worktree_branch(tmp_path, git_repo, "paa-thread/determinism")
        _commit(source, "feature.txt", "deterministic work\n", "add feature")
        first = await propose_merge(source, git_repo, summary="same world")
        second = await propose_merge(source, git_repo, summary="same world")
        assert first.sha256() == second.sha256()

    async def test_the_workspace_verdict_rides_the_proposal_and_the_digest(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        source = await _worktree_branch(tmp_path, git_repo, "paa-thread/verdict")
        _commit(source, "feature.txt", "drifted work\n", "add feature")
        plain = await propose_merge(source, git_repo, summary="a merge")
        carried = await propose_merge(
            source,
            git_repo,
            summary="a merge",
            workspace_state={
                "verdict": "DRIFTED",
                "drift": {"added": ["crash-work.txt"], "total": 1, "truncated": False},
            },
        )
        assert carried.workspace_state is not None
        assert carried.workspace_state["verdict"] == "DRIFTED"
        assert carried.workspace_state["drift"]["added"] == ["crash-work.txt"]
        # The verdict is part of the approved identity: a proposal that says
        # "this source carries unowned half-work" is a different artifact.
        assert carried.sha256() != plain.sha256()

    async def test_non_repositories_and_unrelated_histories_are_refused(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        not_a_repo = tmp_path / "plain"
        not_a_repo.mkdir()
        with pytest.raises(ThreadError):
            await propose_merge(not_a_repo, git_repo, summary="x")
        with pytest.raises(ThreadError):
            await propose_merge(git_repo, not_a_repo, summary="x")

        unrelated = tmp_path / "unrelated"
        unrelated.mkdir()
        git(unrelated, "init", "-q")
        git(unrelated, "config", "user.name", "Test")
        git(unrelated, "config", "user.email", "t@test.invalid")
        _commit(unrelated, "root.txt", "own history\n", "root")
        source = await _worktree_branch(tmp_path, git_repo, "paa-thread/lost")
        _commit(source, "feature.txt", "work\n", "add feature")
        with pytest.raises(ThreadError):
            await propose_merge(source, unrelated, summary="x")

    async def test_uncommitted_source_state_is_recorded_not_merged(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        source = await _worktree_branch(tmp_path, git_repo, "paa-thread/dirty")
        _commit(source, "feature.txt", "committed work\n", "add feature")
        (source / "half-written.txt").write_text("unfinished\n", encoding="utf-8")

        proposal = await propose_merge(source, git_repo, summary="x")

        assert proposal.uncommitted == ("?? half-written.txt",)


class TestValidate:
    async def test_the_built_in_checks_pass_a_clean_proposal(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        proposal = await _clean_proposal(tmp_path, git_repo)
        validated = await validate(proposal, validators=(_passing_validator(),))

        names = [v["name"] for v in validated.validations]
        assert names == [
            "size-guard",
            "dirty-source",
            "target-moved",
            "conflict-scan",
            "fake-tests",
        ]
        assert all(v["passed"] for v in validated.validations)
        # The evidence is part of the artifact: the digest moved with it.
        assert validated.sha256() != proposal.sha256()
        assert proposal.validations == ()  # the input proposal is not mutated

    async def test_the_size_guard_refuses_at_the_injected_caps(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        proposal = await _clean_proposal(tmp_path, git_repo)
        validated = await validate(proposal, max_diff_bytes=10, max_files=1)
        failed = {v["name"]: v for v in validated.validations}
        assert failed["size-guard"]["passed"] is False
        assert "10" in failed["size-guard"]["detail"]

    async def test_uncommitted_source_fails_the_dirty_source_check(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        source = await _worktree_branch(tmp_path, git_repo, "paa-thread/dirty2")
        _commit(source, "feature.txt", "work\n", "add feature")
        (source / "half-written.txt").write_text("unfinished\n", encoding="utf-8")
        proposal = await propose_merge(source, git_repo, summary="x")

        validated = await validate(proposal)

        failed = {v["name"]: v for v in validated.validations}
        assert failed["dirty-source"]["passed"] is False
        assert "half-written.txt" in failed["dirty-source"]["detail"]

    async def test_a_both_sides_touched_file_fails_the_conflict_scan(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        source = await _worktree_branch(tmp_path, git_repo, "paa-thread/hot")
        _commit(source, "seed.txt", "changed by the subagent\n", "edit seed in worktree")
        _commit(git_repo, "seed.txt", "changed by the operator\n", "edit seed on main")

        proposal = await propose_merge(source, git_repo, summary="x")
        validated = await validate(proposal)

        failed = {v["name"]: v for v in validated.validations}
        assert failed["target-moved"]["passed"] is True
        assert failed["conflict-scan"]["passed"] is False
        assert "seed.txt" in failed["conflict-scan"]["detail"]

    async def test_a_validator_that_raises_is_a_recorded_failure(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        proposal = await _clean_proposal(tmp_path, git_repo)
        validated = await validate(proposal, validators=(_raising_validator(),))
        injected = validated.validations[-1]
        assert injected["name"] == "validator"
        assert injected["passed"] is False
        assert "RuntimeError" in injected["detail"]

    async def test_a_moved_target_fails_freshness(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        source = await _worktree_branch(tmp_path, git_repo, "paa-thread/moved")
        _commit(source, "feature.txt", "work\n", "add feature")
        proposal = await propose_merge(source, git_repo, summary="x")
        _commit(git_repo, "unrelated.txt", "operator work\n", "operator commit")

        validated = await validate(proposal)
        failed = {v["name"]: v for v in validated.validations}
        assert failed["target-moved"]["passed"] is False


class TestApprove:
    async def test_an_approval_binds_the_digest_and_carries_the_approver(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        proposal = await _clean_proposal(tmp_path, git_repo)
        validated = await validate(proposal, validators=(_passing_validator(),))

        approval = approve(
            validated, approver_id="operator", digest=validated.sha256(), note="reviewed"
        )

        assert approval.decision == "approved"
        assert approval.approver_id == "operator"
        assert approval.proposal_sha256 == validated.sha256()
        record = approval.to_record()
        assert record["proposal_sha256"] == validated.sha256()
        assert record["approver_kind"] == "human"

    async def test_an_approval_bound_to_the_wrong_digest_is_refused(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        proposal = await _clean_proposal(tmp_path, git_repo)
        validated = await validate(proposal, validators=(_passing_validator(),))

        with pytest.raises(ThreadError) as refused:
            approve(validated, approver_id="operator", digest="0" * 64)
        assert refused.value.details["reason"] == "APPROVAL_DIGEST_MISMATCH"
        assert refused.value.details["expected"] == validated.sha256()

    async def test_an_unvalidated_or_failed_proposal_cannot_be_approved(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        proposal = await _clean_proposal(tmp_path, git_repo)
        with pytest.raises(ThreadError) as unvalidated:
            approve(proposal, approver_id="operator", digest=proposal.sha256())
        assert unvalidated.value.details["reason"] == "UNVALIDATED"

        failed = await validate(proposal, validators=(_failing_validator(),))
        with pytest.raises(ThreadError) as refused:
            approve(failed, approver_id="operator", digest=failed.sha256())
        assert refused.value.details["reason"] == "VALIDATION_NOT_PASSED"
        assert "fake-tests" in refused.value.details["failed"]

    async def test_an_anonymous_approval_is_an_absent_one(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        proposal = await _clean_proposal(tmp_path, git_repo)
        validated = await validate(proposal, validators=(_passing_validator(),))
        with pytest.raises(ThreadError) as refused:
            approve(validated, approver_id="  ", digest=validated.sha256())
        assert refused.value.details["reason"] == "APPROVER_IDENTITY_MISSING"


class TestApply:
    async def test_the_approved_merge_lands_as_a_named_merge_commit(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        proposal = await _clean_proposal(tmp_path, git_repo)
        validated = await validate(proposal, validators=(_passing_validator(),))
        approval = approve(validated, approver_id="operator", digest=validated.sha256())
        before = _git_out(git_repo, "rev-parse", "HEAD")

        record = await apply(validated, approval)

        assert record["status"] == "applied"
        assert record["proposal_sha256"] == validated.sha256()
        assert record["approval"]["approver_id"] == "operator"
        assert record["target_sha_before"] == before
        assert record["merge_commit"] == _git_out(git_repo, "rev-parse", "HEAD")
        # The landed work is real, and the landing is a real merge commit.
        assert (git_repo / "feature.txt").read_text(encoding="utf-8") == "the subagent's work\n"
        parents = _git_out(git_repo, "rev-list", "--parents", "-n", "1", "HEAD").split()
        assert len(parents) == 3  # the merge commit plus both sides
        assert proposal.summary[:40] in record["message"]

    async def test_apply_without_an_approval_refuses_and_touches_nothing(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        proposal = await _clean_proposal(tmp_path, git_repo)
        validated = await validate(proposal, validators=(_passing_validator(),))
        before = _git_out(git_repo, "rev-parse", "HEAD")

        with pytest.raises(ThreadError) as refused:
            await apply(validated, None)
        assert refused.value.details["reason"] == "APPROVAL_MISSING"
        assert _git_out(git_repo, "rev-parse", "HEAD") == before
        assert not (git_repo / "feature.txt").exists()

    async def test_an_approval_for_a_different_digest_never_applies(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        first = await _clean_proposal(tmp_path, git_repo)
        first_validated = await validate(first, validators=(_passing_validator(),))
        approval = approve(
            first_validated, approver_id="operator", digest=first_validated.sha256()
        )
        # The source moved on after the approval: a different proposal.
        source = Path(first.source_worktree)
        _commit(source, "feature.txt", "changed since the approval\n", "second commit")
        second = await propose_merge(source, git_repo, summary="the newer work")

        with pytest.raises(ThreadError) as refused:
            await apply(second, approval)
        assert refused.value.details["reason"] == "APPROVAL_DIGEST_MISMATCH"
        assert not (git_repo / "feature.txt").exists()

    async def test_apply_refuses_an_unvalidated_proposal_even_behind_a_minted_approval(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        proposal = await _clean_proposal(tmp_path, git_repo)
        approval = _hand_approval(proposal)  # digest matches, evidence absent

        with pytest.raises(ThreadError) as refused:
            await apply(proposal, approval)
        assert refused.value.details["reason"] == "UNVALIDATED"
        assert not (git_repo / "feature.txt").exists()

    async def test_apply_refuses_failed_validation_even_behind_a_minted_approval(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        proposal = await _clean_proposal(tmp_path, git_repo)
        failed = await validate(proposal, validators=(_failing_validator(),))
        approval = _hand_approval(failed)  # digest matches, checks failed

        with pytest.raises(ThreadError) as refused:
            await apply(failed, approval)
        assert refused.value.details["reason"] == "VALIDATION_FAILED"
        assert not (git_repo / "feature.txt").exists()

    async def test_a_conflicting_proposal_cannot_reach_apply(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        source = await _worktree_branch(tmp_path, git_repo, "paa-thread/hot")
        _commit(source, "seed.txt", "changed by the subagent\n", "edit seed in worktree")
        _commit(git_repo, "seed.txt", "changed by the operator\n", "edit seed on main")
        proposal = await propose_merge(source, git_repo, summary="x")
        validated = await validate(proposal)
        seed_before = (git_repo / "seed.txt").read_text(encoding="utf-8")

        with pytest.raises(ThreadError) as refused:
            approve(validated, approver_id="operator", digest=validated.sha256())
        assert refused.value.details["reason"] == "VALIDATION_NOT_PASSED"
        with pytest.raises(ThreadError) as apply_refused:
            await apply(validated, _hand_approval(validated))
        assert apply_refused.value.details["reason"] == "VALIDATION_FAILED"

        assert (git_repo / "seed.txt").read_text(encoding="utf-8") == seed_before

    async def test_a_failed_merge_leaves_the_target_untouched(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        """A merge git itself refuses to start (a dirty target file the merge
        would overwrite) is refused with the target exactly as it was — no
        half-landed state, no MERGE_HEAD, the operator's edit intact."""
        source = await _worktree_branch(tmp_path, git_repo, "paa-thread/overwrites")
        _commit(source, "seed.txt", "changed by the subagent\n", "edit seed in worktree")
        proposal = await propose_merge(source, git_repo, summary="x")
        validated = await validate(proposal, validators=(_passing_validator(),))
        assert all(v["passed"] for v in validated.validations)
        approval = approve(validated, approver_id="operator", digest=validated.sha256())
        before = _git_out(git_repo, "rev-parse", "HEAD")
        (git_repo / "seed.txt").write_text("operator's uncommitted edit\n", encoding="utf-8")

        with pytest.raises(ThreadError) as refused:
            await apply(validated, approval)
        assert refused.value.details["reason"] == "MERGE_FAILED"
        assert refused.value.details["aborted"] is None  # the merge never started

        assert _git_out(git_repo, "rev-parse", "HEAD") == before
        assert (git_repo / "seed.txt").read_text(encoding="utf-8") == (
            "operator's uncommitted edit\n"
        )
        assert not (git_repo / "feature.txt").exists()
        merge_in_progress = await asyncio.to_thread(
            subprocess.run,
            ["git", "-C", str(git_repo), "rev-parse", "-q", "--verify", "MERGE_HEAD"],
            capture_output=True,
        )
        assert merge_in_progress.returncode != 0

    async def test_a_target_mid_merge_is_refused_before_any_effect(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        """A leftover, abandoned mid-merge state in the target (MERGE_HEAD
        present) refuses the whole apply before a single git effect — the
        gate does not stack a merge on top of one it did not start."""
        leftover = await _worktree_branch(tmp_path, git_repo, "paa-thread/leftover")
        _commit(leftover, "seed.txt", "changed by the subagent\n", "edit seed in worktree")
        _commit(git_repo, "seed.txt", "changed by the operator\n", "edit seed on main")
        conflicted = await asyncio.to_thread(
            subprocess.run,
            [
                "git", "-C", str(git_repo), "merge", "--no-ff", "-m", "leftover",
                _git_out(leftover, "rev-parse", "HEAD"),
            ],
            capture_output=True,
            text=True,
        )
        assert conflicted.returncode != 0  # a real conflict, left unresolved

        # A clean, approvable proposal from a *different* worktree, against
        # the mid-merge target.
        source = await _worktree_branch(tmp_path, git_repo, "paa-thread/next")
        _commit(source, "extra.txt", "unrelated new work\n", "add extra")
        proposal = await propose_merge(source, git_repo, summary="x")
        validated = await validate(proposal, validators=(_passing_validator(),))
        assert all(v["passed"] for v in validated.validations)
        approval = approve(validated, approver_id="operator", digest=validated.sha256())

        with pytest.raises(ThreadError) as refused:
            await apply(validated, approval)
        assert refused.value.details["reason"] == "TARGET_MID_MERGE"

        # The abandoned merge is untouched: still mid-merge, nothing landed.
        assert _git_out(git_repo, "rev-parse", "-q", "--verify", "MERGE_HEAD")
        assert not (git_repo / "extra.txt").exists()

    async def test_a_moved_target_refuses_at_apply_not_silently_merges(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        proposal = await _clean_proposal(tmp_path, git_repo)
        validated = await validate(proposal, validators=(_passing_validator(),))
        approval = approve(validated, approver_id="operator", digest=validated.sha256())
        before = _git_out(git_repo, "rev-parse", "HEAD")
        _commit(git_repo, "unrelated.txt", "operator work\n", "operator commit")

        with pytest.raises(ThreadError) as refused:
            await apply(validated, approval)
        assert refused.value.details["reason"] == "TARGET_MOVED"
        assert not (git_repo / "feature.txt").exists()
        assert _git_out(git_repo, "rev-list", "--count", "HEAD") == _git_out(
            git_repo, "rev-list", "--count", before
        ) or _git_out(git_repo, "rev-parse", "HEAD") != before

    async def test_a_dirty_source_after_approval_refuses_at_apply(
        self, tmp_path: Path, git_repo: Path
    ) -> None:
        proposal = await _clean_proposal(tmp_path, git_repo)
        validated = await validate(proposal, validators=(_passing_validator(),))
        approval = approve(validated, approver_id="operator", digest=validated.sha256())
        source = Path(proposal.source_worktree)
        (source / "late-edit.txt").write_text("written after the approval\n", encoding="utf-8")
        before = _git_out(git_repo, "rev-parse", "HEAD")

        with pytest.raises(ThreadError) as refused:
            await apply(validated, approval)
        assert refused.value.details["reason"] == "DIRTY_SOURCE"
        assert _git_out(git_repo, "rev-parse", "HEAD") == before


class TestWithTheEngine:
    """The A↔B seam: a proposal made from an *interrupted* worktree thread."""

    async def test_a_drifted_worktree_thread_proposes_a_proposal_that_says_so(
        self,
        engine,
        sandbox,
        monkeypatch: pytest.MonkeyPatch,
        ledger,
        paa_home: Path,
        git_repo: Path,
        policy,
    ) -> None:
        """The full story, offline: a worktree thread's harness crashes
        mid-stint and half-writes the tree; the interrupted close records
        DRIFTED; the merge gate carries that verdict on the proposal — and
        the dirty-source validation refuses to let the unowned half-work be
        silently dropped by a merge."""
        from tests.thread.test_crash_truth import _crash_mid_stint

        record = await engine.create_thread(
            title="parallel work in a worktree",
            workspace=git_repo,
            policy=policy,
            default_harness="fake-alpha",
            worktree=True,
        )
        worktree = Path(record.workspace)
        await _crash_mid_stint(
            engine,
            sandbox,
            monkeypatch,
            record.id,
            crash_write=worktree / "crash-work.txt",
        )
        thread = engine.load(record.id)
        assert thread.last_open_segment() is not None  # the crash-dangled stint
        # The verdict the engine records on the interrupted close:
        await engine._close_dangling(thread)
        closed = thread.segments[-1]
        assert closed.ended_reason == "interrupted"
        assert closed.workspace_state is not None
        assert closed.workspace_state["verdict"] == "DRIFTED"

        proposal = await propose_merge(
            worktree,
            git_repo,
            summary="merge the subagent's half-run",
            workspace_state=closed.workspace_state,
        )

        # The crash truth is visible on the proposal, bound into its digest.
        assert proposal.workspace_state is not None
        assert proposal.workspace_state["verdict"] == "DRIFTED"
        assert proposal.workspace_state["drift"]["added"] == ["crash-work.txt"]

        validated = await validate(proposal)
        failed = {v["name"]: v for v in validated.validations}
        assert failed["dirty-source"]["passed"] is False
        assert "crash-work.txt" in failed["dirty-source"]["detail"]
        with pytest.raises(ThreadError) as refused:
            approve(validated, approver_id="operator", digest=validated.sha256())
        assert refused.value.details["reason"] == "VALIDATION_NOT_PASSED"
