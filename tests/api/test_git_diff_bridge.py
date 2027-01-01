"""Tests for the git diff & file revert control-plane bridge."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from paa.api import create_app
from paa.api.git_diff_bridge import collect_git_diff, revert_git_file
from paa.runtime import Runtime


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=True,
    )


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / "alpha.txt").write_text("line1\nline2\nline3\n", encoding="utf-8")
    (repo / "beta.txt").write_text("hello\nworld\n", encoding="utf-8")
    _git(repo, "add", "alpha.txt", "beta.txt")
    _git(repo, "commit", "-m", "initial commit")
    return repo


class TestCollectGitDiff:
    def test_non_git_directory_returns_empty_snapshot(self, tmp_path: Path) -> None:
        empty = tmp_path / "plain"
        empty.mkdir()
        snap = collect_git_diff(empty, scope="all")
        assert snap.branch is None
        assert snap.total_files == 0
        assert snap.total_additions == 0
        assert snap.total_deletions == 0
        assert snap.files == []

    def test_unstaged_staged_and_untracked_in_all_scope(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        (repo / "alpha.txt").write_text("line1\nline2-edited\nline3\nline4\n", encoding="utf-8")
        (repo / "beta.txt").write_text("hello\nworld!\n", encoding="utf-8")
        _git(repo, "add", "beta.txt")
        (repo / "new_untracked.txt").write_text("u1\nu2\n", encoding="utf-8")

        all_snap = collect_git_diff(repo, scope="all")
        assert all_snap.branch == "main"
        assert all_snap.scope == "all"
        by_path = {f.path: f for f in all_snap.files}
        assert set(by_path) == {"alpha.txt", "beta.txt", "new_untracked.txt"}

        alpha = by_path["alpha.txt"]
        assert alpha.status == "M"
        assert alpha.unstaged is True
        assert alpha.staged is False
        assert alpha.additions == 2
        assert alpha.deletions == 1
        assert len(alpha.hunks) == 1
        lines = alpha.hunks[0].lines
        assert [(ln.kind, ln.old_line, ln.new_line, ln.text) for ln in lines] == [
            ("context", 1, 1, "line1"),
            ("del", 2, None, "line2"),
            ("add", None, 2, "line2-edited"),
            ("context", 3, 3, "line3"),
            ("add", None, 4, "line4"),
        ]

        beta = by_path["beta.txt"]
        assert beta.status == "M"
        assert beta.staged is True
        assert beta.unstaged is False
        assert beta.additions == 1
        assert beta.deletions == 1

        untracked = by_path["new_untracked.txt"]
        assert untracked.status == "?"
        assert untracked.staged is False
        assert untracked.unstaged is True
        assert untracked.additions == 2
        assert untracked.deletions == 0
        assert [ln.new_line for ln in untracked.hunks[0].lines] == [1, 2]

        assert all_snap.total_files == 3
        assert all_snap.total_additions == 5
        assert all_snap.total_deletions == 2

        unstaged_snap = collect_git_diff(repo, scope="unstaged")
        assert [f.path for f in unstaged_snap.files] == ["alpha.txt"]

        staged_snap = collect_git_diff(repo, scope="staged")
        assert [f.path for f in staged_snap.files] == ["beta.txt"]

    def test_last_turn_diff_multi_and_single_commit(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)

        # Single-commit repo falls back gracefully
        first_snap = collect_git_diff(repo, scope="last_turn")
        assert first_snap.scope == "last_turn"
        assert first_snap.total_files == 2
        assert {f.path for f in first_snap.files} == {"alpha.txt", "beta.txt"}

        # Multi-commit repo diffs HEAD~1..HEAD
        (repo / "alpha.txt").write_text("line1\nchanged\nline3\n", encoding="utf-8")
        _git(repo, "add", "alpha.txt")
        _git(repo, "commit", "-m", "second commit")

        second_snap = collect_git_diff(repo, scope="last_turn")
        assert [f.path for f in second_snap.files] == ["alpha.txt"]
        assert second_snap.total_additions == 1
        assert second_snap.total_deletions == 1

    def test_base_branch_diff_and_option_injection_rejection(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        _git(repo, "checkout", "-b", "feature/test")
        (repo / "gamma.txt").write_text("g1\ng2\n", encoding="utf-8")
        _git(repo, "add", "gamma.txt")
        _git(repo, "commit", "-m", "feature commit")

        snap = collect_git_diff(repo, base_branch="main")
        assert snap.base_branch == "main"
        assert [f.path for f in snap.files] == ["gamma.txt"]
        assert snap.files[0].status == "A"
        assert snap.total_additions == 2

        for bad_ref in ("-n", "--output=/tmp/pwn", "main;id", "main..HEAD", "   ", "a b"):
            with pytest.raises(ValueError):
                collect_git_diff(repo, base_branch=bad_ref)

    def test_large_file_diff_is_capped(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        big = "\n".join(f"row-{i}" for i in range(500)) + "\n"
        (repo / "alpha.txt").write_text(big, encoding="utf-8")

        snap = collect_git_diff(repo, scope="unstaged")
        alpha = snap.files[0]
        assert alpha.additions == 500
        assert alpha.deletions == 3
        total_stored = sum(len(h.lines) for h in alpha.hunks)
        # 400 capped lines + 1 truncation meta line
        assert total_stored == 401
        assert alpha.hunks[-1].lines[-1].kind == "meta"


class TestRevertGitFile:
    def test_revert_tracked_staged_and_unstaged_file(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        target = repo / "alpha.txt"
        original = target.read_text(encoding="utf-8")
        target.write_text("modified\n", encoding="utf-8")
        _git(repo, "add", "alpha.txt")
        target.write_text("modified again\n", encoding="utf-8")

        resp = revert_git_file(repo, "alpha.txt")
        assert resp.reverted is True
        assert resp.path == "alpha.txt"
        assert target.read_text(encoding="utf-8") == original

    def test_refuses_to_delete_untracked_file(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        untracked = repo / "notes.txt"
        untracked.write_text("keep me\n", encoding="utf-8")

        resp = revert_git_file(repo, "notes.txt")
        assert resp.reverted is False
        assert "untracked" in resp.message.lower()
        assert untracked.exists()
        assert untracked.read_text(encoding="utf-8") == "keep me\n"

    @pytest.mark.parametrize(
        "bad_path",
        [
            "",
            "   ",
            "-alpha.txt",
            "--force",
            "../outside.txt",
            "sub/../../outside.txt",
            ".git/config",
            "nested/.git/HEAD",
            "/etc/passwd",
        ],
    )
    def test_rejects_unsafe_paths(self, tmp_path: Path, bad_path: str) -> None:
        repo = _init_repo(tmp_path)
        with pytest.raises(ValueError):
            revert_git_file(repo, bad_path)


class TestGitDiffHttpRoutes:
    def test_routes_require_bearer_token(self, runtime: Runtime) -> None:
        with TestClient(create_app(runtime)) as client:
            assert client.get("/git/diff").status_code == 401
            assert client.post("/git/revert-file", json={"path": "alpha.txt"}).status_code == 401

    def test_routes_happy_path_and_400_on_validation_error(
        self,
        client: TestClient,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        repo = _init_repo(tmp_path)
        monkeypatch.setenv("PAA_WORKSPACE", str(repo))

        (repo / "alpha.txt").write_text("line1\nupdated\nline3\n", encoding="utf-8")
        diff_resp = client.get("/git/diff", params={"scope": "all"})
        assert diff_resp.status_code == 200
        data = diff_resp.json()
        assert data["branch"] == "main"
        assert data["total_files"] == 1
        assert data["files"][0]["path"] == "alpha.txt"

        bad_base = client.get("/git/diff", params={"base_branch": "--exec=id"})
        assert bad_base.status_code == 400

        bad_revert = client.post("/git/revert-file", json={"path": "../secret"})
        assert bad_revert.status_code == 400

        revert_resp = client.post("/git/revert-file", json={"path": "alpha.txt"})
        assert revert_resp.status_code == 200
        assert revert_resp.json()["reverted"] is True
        assert (repo / "alpha.txt").read_text(encoding="utf-8") == "line1\nline2\nline3\n"
