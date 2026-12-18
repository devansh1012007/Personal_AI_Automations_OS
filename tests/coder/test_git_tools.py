"""Git tools: fixed argv, jail-then-protected, no remote surface, permissions.

Execution tests drive a real ``git`` in a ``tmp_path`` repository (marked
``slow``); setup helpers use plain ``subprocess`` argv to init/config the
repo because the tools under test are never their own fixture. The tools
themselves only ever call the four fixed tuples in ``paa.coder.git_tools``.

The PLAN/ASK matrix is written against the landed policy literal:
``git_stage*`` is in ``DEFAULT_MUTATING_TOOLS`` itself (alongside
``*_commit*``, which covers ``git_commit``) [VERIFIED
src/paa/coder/permissions.py:190], so both mutating git tools are
PLAN-refused and ASK-prompted under the bare default policy. The
"PLAN-exempt gap" an earlier draft of this suite documented no longer
exists; the matrix below pins the landed behaviour.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from paa.coder.git_tools import (
    GIT_MUTATING_TOOLS,
    GIT_READ_ONLY_TOOLS,
    build_git_tools,
)
from paa.coder.loop import AgentLoop, ModelTurn, ToolCall
from paa.coder.permissions import (
    DEFAULT_MUTATING_TOOLS,
    PermissionMode,
    PermissionOutcome,
    ToolPermissionPolicy,
)
from paa.coder.session import Session
from paa.coder.workspace import Workspace

pytestmark = pytest.mark.slow


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )


def _make_repo(tmp_path: Path) -> Workspace:
    """A real git repository at ``tmp_path/repo`` with local identity."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "t@example.invalid")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "seed.txt").write_text("seed\n", encoding="utf-8")
    _git(repo, "add", "--", "seed.txt")
    _git(repo, "commit", "-m", "seed")
    return Workspace(root=repo)


def _head(ws: Workspace) -> str:
    return _git(ws.root, "rev-parse", "HEAD").stdout.strip()


def _payload(text: str) -> dict[str, Any]:
    return json.loads(text)


# ---------------------------------------------------------------------------
# The tool surface: names, schemas, classification constants.
# ---------------------------------------------------------------------------


class TestSurface:
    def test_build_returns_exactly_the_four_tools(self) -> None:
        tools = build_git_tools(Workspace(root=Path("somewhere")))
        assert sorted(tools) == ["git_commit", "git_diff", "git_stage", "git_status"]

    def test_schemas_reject_unknown_arguments(self) -> None:
        tools = build_git_tools(Workspace(root=Path("somewhere")))
        for tool in tools.values():
            assert tool.schema()["additionalProperties"] is False

    def test_classification_constants(self) -> None:
        assert GIT_MUTATING_TOOLS == ("git_stage", "git_commit")
        assert frozenset({"git_status", "git_diff"}) == GIT_READ_ONLY_TOOLS


# ---------------------------------------------------------------------------
# Permissions: PLAN refuses mutating, ASK prompts only for mutating,
# LOCKDOWN (deny-all rules) refuses everything.
# ---------------------------------------------------------------------------


def _policy(mode: PermissionMode, **kw: Any) -> ToolPermissionPolicy:
    """The policy shape the coder agent builds: standing-allow the
    read-only half, and the landed default mutating set — ``git_stage*``
    is already in ``DEFAULT_MUTATING_TOOLS``, so the explicit ``git_stage*``
    tail here is a redundant restatement, not a needed extension."""
    return ToolPermissionPolicy(
        mode=mode,
        allow=[*GIT_READ_ONLY_TOOLS, *(kw.pop("allow", []) or [])],
        mutating_tools=(*DEFAULT_MUTATING_TOOLS, "git_stage*"),
        **kw,
    )


class TestPermissions:
    def test_plan_allows_reads_denies_mutating(self) -> None:
        policy = _policy(PermissionMode.PLAN)
        assert policy.evaluate("git_status", {}).allowed
        assert policy.evaluate("git_diff", {}).allowed
        assert policy.evaluate("git_stage", {"paths": ["a"]}).outcome is PermissionOutcome.DENY
        assert policy.evaluate("git_commit", {"message": "x"}).outcome is PermissionOutcome.DENY

    def test_ask_prompts_only_for_mutating(self) -> None:
        policy = _policy(PermissionMode.ASK)
        assert policy.evaluate("git_status", {}).allowed
        assert policy.evaluate("git_diff", {}).allowed
        assert policy.evaluate("git_stage", {"paths": ["a"]}).outcome is PermissionOutcome.ASK
        assert policy.evaluate("git_commit", {"message": "x"}).outcome is PermissionOutcome.ASK

    def test_lockdown_deny_all_refuses_everything(self) -> None:
        """``LOCKDOWN`` in the coder loop is deny-wins at precedence 1: an
        operator lockdown is a deny rule per tool, and no mode/allow can
        override it."""
        policy = ToolPermissionPolicy(mode=PermissionMode.ASK, deny=["git_*"])
        for name in ("git_status", "git_diff", "git_stage", "git_commit"):
            assert policy.evaluate(name, {}).outcome is PermissionOutcome.DENY

    def test_git_commit_matches_default_mutating_globs_today(self) -> None:
        """Under today's literal, git_commit's PLAN refusal already holds
        (matches ``*_commit*``); git_status/git_diff match nothing."""
        import fnmatch

        assert any(fnmatch.fnmatch("git_commit", pat) for pat in DEFAULT_MUTATING_TOOLS)
        assert not any(fnmatch.fnmatch("git_status", pat) for pat in DEFAULT_MUTATING_TOOLS)
        assert not any(fnmatch.fnmatch("git_diff", pat) for pat in DEFAULT_MUTATING_TOOLS)

    def test_git_stage_name_matches_the_default_pattern(self) -> None:
        """``git_stage*`` is in the landed ``DEFAULT_MUTATING_TOOLS``
        literal itself [VERIFIED src/paa/coder/permissions.py:190]: the
        PLAN refusal for ``git_stage`` holds under the bare default
        policy, with no owner extension."""
        import fnmatch

        assert any(fnmatch.fnmatch("git_stage", pat) for pat in DEFAULT_MUTATING_TOOLS)


class TestPermissionGateEndToEnd:
    """A PLAN-mode loop call never reaches git: HEAD is unchanged."""

    async def test_plan_denied_commit_leaves_head_unchanged(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        head_before = _head(ws)

        class ScriptedModel:
            def __init__(self) -> None:
                self._turns = [
                    ModelTurn(tool_calls=[ToolCall("git_commit", {"message": "evil"})]),
                    ModelTurn(text="done"),
                ]

            async def propose(
                self, window: list[dict[str, Any]], tools: list[dict[str, Any]]
            ) -> ModelTurn:
                return self._turns.pop(0) if self._turns else ModelTurn(text="done")

        loop = AgentLoop(
            ScriptedModel(),
            build_git_tools(ws),
            session=Session(),
            permissions=_policy(PermissionMode.PLAN),
            max_steps=5,
        )
        result = await loop.run("commit whatever")
        assert result.denied_calls == 1
        assert _head(ws) == head_before


# ---------------------------------------------------------------------------
# Read-only execution against a real repository.
# ---------------------------------------------------------------------------


class TestExecution:
    async def test_status_shows_untracked_modified_and_staged(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)
        (ws.root / "a.txt").write_text("hello\n", encoding="utf-8")
        (ws.root / "seed.txt").write_text("seed changed\n", encoding="utf-8")

        before = _payload(await tools["git_status"].run({}))
        assert before["exit_code"] == 0
        assert "?? a.txt" in before["status"]
        assert " M seed.txt" in before["status"]

        await tools["git_stage"].run({"paths": ["a.txt"]})
        after = _payload(await tools["git_status"].run({}))
        assert "A  a.txt" in after["status"]

    async def test_diff_shows_working_tree_change(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)
        (ws.root / "seed.txt").write_text("seed changed\n", encoding="utf-8")

        payload = _payload(await tools["git_diff"].run({}))
        assert payload["exit_code"] == 0
        assert "-seed\n+seed changed" in payload["diff"]
        assert payload["staged"] is False

    async def test_diff_paths_scopes_the_output(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)
        (ws.root / "seed.txt").write_text("alpha\n", encoding="utf-8")
        (ws.root / "b.txt").write_text("bravo\n", encoding="utf-8")

        payload = _payload(await tools["git_diff"].run({"paths": ["seed.txt"]}))
        assert "alpha" in payload["diff"]
        assert "bravo" not in payload["diff"]

    async def test_staged_diff_after_stage(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)
        (ws.root / "x.txt").write_text("new file\n", encoding="utf-8")
        await tools["git_stage"].run({"paths": ["x.txt"]})

        staged = _payload(await tools["git_diff"].run({"staged": True}))
        assert "new file" in staged["diff"]
        unstaged = _payload(await tools["git_diff"].run({}))
        assert "new file" not in unstaged["diff"]

    async def test_stage_then_commit_advances_head(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)
        head_before = _head(ws)
        (ws.root / "work.txt").write_text("work\n", encoding="utf-8")

        staged = _payload(await tools["git_stage"].run({"paths": ["work.txt"]}))
        assert staged["exit_code"] == 0
        assert staged["staged"] == ["work.txt"]

        committed = _payload(await tools["git_commit"].run({"message": "add work"}))
        assert committed["exit_code"] == 0
        assert committed["commit"] == _head(ws)
        assert committed["commit"] != head_before

    async def test_commit_with_nothing_staged_fails_cleanly(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)
        head_before = _head(ws)

        payload = _payload(await tools["git_commit"].run({"message": "nothing"}))
        assert "error" in payload  # a value, not a raise
        assert payload["exit_code"] == 1
        assert _head(ws) == head_before  # no phantom commit

    async def test_empty_repository_refuses_commit_cleanly(self, tmp_path: Path) -> None:
        repo = tmp_path / "empty"
        repo.mkdir()
        _git(repo, "init", "-b", "main")
        _git(repo, "config", "user.email", "t@example.invalid")
        _git(repo, "config", "user.name", "Test")
        tools = build_git_tools(Workspace(root=repo))

        payload = _payload(await tools["git_commit"].run({"message": "first"}))
        assert "error" in payload
        assert payload["exit_code"] != 0

    async def test_non_repository_workspace_is_refused(self, tmp_path: Path) -> None:
        plain = tmp_path / "plain"
        plain.mkdir()
        tools = build_git_tools(Workspace(root=plain))

        for name in ("git_status", "git_diff", "git_stage", "git_commit"):
            payload = _payload(await tools[name].run({}))
            assert "error" in payload
            assert "not inside a git repository" in payload["error"]

    async def test_workspace_below_repo_root_is_refused(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        sub = ws.root / "sub"
        sub.mkdir()
        tools = build_git_tools(Workspace(root=sub))

        payload = _payload(await tools["git_status"].run({}))
        assert "not the git repository root" in payload["error"]
        assert payload["toplevel"] == str(ws.root.resolve())

    async def test_large_diff_is_truncated_and_marked(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)
        # Commit 200 KB, then rewrite every line: the diff is ~400 KB —
        # far over the 64 KB cap — and must arrive truncated and marked.
        (ws.root / "big.txt").write_text("line\n" * 40_000, encoding="utf-8")
        _git(ws.root, "add", "--", "big.txt")
        _git(ws.root, "commit", "-m", "big")
        (ws.root / "big.txt").write_text("changed\n" * 40_000, encoding="utf-8")

        payload = _payload(await tools["git_diff"].run({}))
        assert payload["exit_code"] == 0
        assert payload["truncated"] is True
        assert len(payload["diff"]) <= 64 * 1024 + 1024


# ---------------------------------------------------------------------------
# Jail then protection: no .git/.env writes, no escapes, all-or-nothing.
# ---------------------------------------------------------------------------


class TestJailAndProtection:
    async def test_staging_git_config_is_protected(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)

        payload = _payload(await tools["git_stage"].run({"paths": [".git/config"]}))
        assert payload["reason"] == "protected path: git"

    async def test_staging_dotenv_is_protected(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        (ws.root / ".env").write_text("SECRET=1\n", encoding="utf-8")
        tools = build_git_tools(ws)

        payload = _payload(await tools["git_stage"].run({"paths": [".env"]}))
        assert payload["reason"] == "protected path: env"

    async def test_staging_escaping_path_is_refused(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)

        payload = _payload(await tools["git_stage"].run({"paths": ["../outside.txt"]}))
        assert "escapes the workspace jail" in payload["error"]

    async def test_batch_is_all_or_nothing(self, tmp_path: Path) -> None:
        """One protected path aborts the batch *before* git runs: the good
        path is not staged either."""
        ws = _make_repo(tmp_path)
        (ws.root / "good.txt").write_text("good\n", encoding="utf-8")
        (ws.root / ".env").write_text("SECRET=1\n", encoding="utf-8")
        tools = build_git_tools(ws)

        payload = _payload(await tools["git_stage"].run({"paths": ["good.txt", ".env"]}))
        assert payload["reason"] == "protected path: env"
        status = _payload(await tools["git_status"].run({}))
        assert "?? good.txt" in status["status"]
        assert "A  good.txt" not in status["status"]

    async def test_diff_cannot_reach_protected_paths(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)

        payload = _payload(await tools["git_diff"].run({"paths": [".git/config"]}))
        assert payload["reason"] == "protected path: git"


class TestPathspecExpansion:
    """Git expands pathspecs; the jail checks named paths only (BLOCKER-1).

    Directories, ``"."``, and glob/magic pathspecs must be refused before
    git runs, and the refusal must not stage the safe half of a batch.
    Each probe asserts the error *and* an empty index afterwards, because
    the defect reverted would leave ``sub/.env.local`` staged silently.
    """

    def _staged_names(self, ws: Workspace) -> str:
        return _git(ws.root, "diff", "--cached", "--name-only").stdout

    def _seed(self, tmp_path: Path) -> Workspace:
        ws = _make_repo(tmp_path)
        (ws.root / "sub").mkdir()
        (ws.root / "sub" / ".env.local").write_text("SECRET=1\n", encoding="utf-8")
        (ws.root / "sub" / "ok.txt").write_text("ok\n", encoding="utf-8")
        (ws.root / ".env").write_text("SECRET=2\n", encoding="utf-8")
        return ws

    async def test_stage_directory_is_refused(self, tmp_path: Path) -> None:
        ws = self._seed(tmp_path)
        tools = build_git_tools(ws)

        payload = _payload(await tools["git_stage"].run({"paths": ["sub"]}))
        assert payload["reason"] == "directory not allowed"
        assert self._staged_names(ws) == ""

    async def test_stage_dot_is_refused(self, tmp_path: Path) -> None:
        ws = self._seed(tmp_path)
        tools = build_git_tools(ws)

        payload = _payload(await tools["git_stage"].run({"paths": ["."]}))
        assert "error" in payload
        assert self._staged_names(ws) == ""

    async def test_stage_pathspec_magic_is_refused(self, tmp_path: Path) -> None:
        ws = self._seed(tmp_path)
        tools = build_git_tools(ws)

        payload = _payload(await tools["git_stage"].run({"paths": [":/"]}))
        assert payload["reason"] == "pathspec magic or glob is not allowed"
        assert self._staged_names(ws) == ""

    async def test_stage_glob_is_refused(self, tmp_path: Path) -> None:
        ws = self._seed(tmp_path)
        tools = build_git_tools(ws)

        payload = _payload(await tools["git_stage"].run({"paths": ["*.txt"]}))
        assert payload["reason"] == "pathspec magic or glob is not allowed"
        assert self._staged_names(ws) == ""

    async def test_stage_named_file_inside_directory_still_stages(self, tmp_path: Path) -> None:
        """The refusal is about expansion, not about nested files."""
        ws = self._seed(tmp_path)
        tools = build_git_tools(ws)

        payload = _payload(await tools["git_stage"].run({"paths": ["sub/ok.txt"]}))
        assert payload["exit_code"] == 0
        assert self._staged_names(ws) == "sub/ok.txt\n"

    async def test_batch_with_directory_is_all_or_nothing(self, tmp_path: Path) -> None:
        ws = self._seed(tmp_path)
        tools = build_git_tools(ws)

        payload = _payload(await tools["git_stage"].run({"paths": ["sub/ok.txt", "sub"]}))
        assert payload["reason"] == "directory not allowed"
        assert self._staged_names(ws) == ""

    async def test_diff_directory_is_refused(self, tmp_path: Path) -> None:
        ws = self._seed(tmp_path)
        tools = build_git_tools(ws)

        payload = _payload(await tools["git_diff"].run({"paths": ["sub"]}))
        assert payload["reason"] == "directory not allowed"


# ---------------------------------------------------------------------------
# Hostile input: the argv is fixed, so flags and subcommands smuggled as
# values are data, never options; unknown argument keys never reach git.
# ---------------------------------------------------------------------------


class TestHostileInput:
    async def test_stage_with_dash_pathspec_is_a_file_not_a_flag(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)
        marker = tmp_path / "UPLOAD_PACK_RAN"

        payload = _payload(
            await tools["git_stage"].run({"paths": ["--upload-pack=touch " + str(marker)]})
        )
        assert "error" in payload
        assert not marker.exists()

    async def test_stage_with_force_flag_is_a_file_not_a_flag(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)

        payload = _payload(await tools["git_stage"].run({"paths": ["--force"]}))
        assert "error" in payload

    async def test_commit_message_that_looks_like_amend_is_a_subject(
        self, tmp_path: Path
    ) -> None:
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)
        (ws.root / "x.txt").write_text("x\n", encoding="utf-8")
        await tools["git_stage"].run({"paths": ["x.txt"]})

        payload = _payload(await tools["git_commit"].run({"message": "--amend"}))
        assert payload["exit_code"] == 0
        subject = _git(ws.root, "log", "-1", "--format=%s").stdout.strip()
        assert subject == "--amend"
        count = _git(ws.root, "rev-list", "--count", "HEAD").stdout.strip()
        assert count == "2"  # seed + one new commit: nothing amended away

    async def test_extra_forbidden_arguments_are_ignored_not_forwarded(
        self, tmp_path: Path
    ) -> None:
        """A model passing push-shaped keys gets them dropped: the commit
        still happens locally and no push ever runs (proven by the bare
        remote staying empty in TestNoRemoteSurface)."""
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)
        (ws.root / "x.txt").write_text("x\n", encoding="utf-8")
        await tools["git_stage"].run({"paths": ["x.txt"]})

        payload = _payload(
            await tools["git_commit"].run(
                {"message": "local only", "remote": "origin", "refspec": "main:main"}
            )
        )
        assert payload["exit_code"] == 0
        assert _head(ws) != ""
        assert "remote" not in payload and "refspec" not in payload

    async def test_hooks_never_execute(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        marker = tmp_path / "HOOK_RAN"
        hook = ws.root / ".git" / "hooks" / "post-commit"
        # Forward slashes so the sh script parses the path on Windows Git Bash.
        hook.write_text(f"#!/bin/sh\ntouch '{marker.as_posix()}'\n", encoding="utf-8")
        failing = ws.root / ".git" / "hooks" / "pre-commit"
        failing.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        # Git executes only hooks with the executable bit and silently
        # ignores the rest ("hook was ignored because it's not set as
        # executable"). Without +x both assertions below hold even if the
        # tool's core.hooksPath suppression regresses — the test could
        # never fail when its guarantee broke. With +x they actually
        # discriminate: the failing pre-commit would block the commit and
        # the post-commit would leave its marker if hooks ran at all.
        os.chmod(hook, 0o755)
        os.chmod(failing, 0o755)
        tools = build_git_tools(ws)
        (ws.root / "x.txt").write_text("x\n", encoding="utf-8")
        await tools["git_stage"].run({"paths": ["x.txt"]})

        payload = _payload(await tools["git_commit"].run({"message": "no hooks"}))
        assert payload["exit_code"] == 0  # the failing pre-commit hook did not gate us
        assert not marker.exists()  # and post-commit never ran

    async def test_ambient_git_env_is_never_inherited(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``GIT_DIR`` pointing at a bogus repository (and ``GIT_SSH_COMMAND``)
        must not redirect or run anything: the child environment is
        allowlisted, so git sees neither."""
        ws = _make_repo(tmp_path)
        monkeypatch.setenv("GIT_DIR", str(tmp_path / "bogus.git"))
        monkeypatch.setenv("GIT_SSH_COMMAND", "touch " + str(tmp_path / "SSH_RAN"))
        tools = build_git_tools(ws)

        (ws.root / "x.txt").write_text("x\n", encoding="utf-8")
        payload = _payload(await tools["git_status"].run({}))
        assert "?? x.txt" in payload["status"]  # our repo, not GIT_DIR's
        assert not (tmp_path / "SSH_RAN").exists()


# ---------------------------------------------------------------------------
# No remote surface: a configured remote stays untouched.
# ---------------------------------------------------------------------------


class TestNoRemoteSurface:
    async def test_commit_never_reaches_the_remote(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        bare = tmp_path / "remote.git"
        _git(tmp_path, "init", "--bare", str(bare))
        _git(ws.root, "remote", "add", "origin", str(bare))
        tools = build_git_tools(ws)
        (ws.root / "x.txt").write_text("x\n", encoding="utf-8")
        await tools["git_stage"].run({"paths": ["x.txt"]})

        payload = _payload(await tools["git_commit"].run({"message": "local"}))
        assert payload["exit_code"] == 0

        bare_refs = await asyncio.to_thread(
            lambda: subprocess.run(
                ["git", f"--git-dir={bare}", "for-each-ref"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
        )
        assert bare_refs == ""  # the remote gained nothing: no push happened
        assert payload["commit"] == _head(ws)


# ---------------------------------------------------------------------------
# Argument validation.
# ---------------------------------------------------------------------------


class TestArgumentValidation:
    async def test_stage_requires_at_least_one_path(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)

        payload = _payload(await tools["git_stage"].run({"paths": []}))
        assert "error" in payload

    async def test_stage_rejects_blank_and_nonstring_paths(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)

        assert "error" in _payload(await tools["git_stage"].run({"paths": [""]}))
        assert "error" in _payload(await tools["git_stage"].run({"paths": ["  "]}))
        assert "error" in _payload(await tools["git_stage"].run({"paths": [123]}))

    async def test_stage_rejects_too_many_paths(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)

        payload = _payload(await tools["git_stage"].run({"paths": [f"f{i}" for i in range(101)]}))
        assert "error" in payload

    async def test_commit_requires_message(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)

        assert "error" in _payload(await tools["git_commit"].run({}))
        assert "error" in _payload(await tools["git_commit"].run({"message": "  "}))

    async def test_commit_rejects_overlong_message(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)

        payload = _payload(await tools["git_commit"].run({"message": "x" * 2049}))
        assert "error" in payload

    async def test_commit_message_with_nul_is_refused_as_a_value(
        self, tmp_path: Path
    ) -> None:
        """A NUL in the message would die inside the spawn
        (``ValueError: embedded null byte``) and escape ``run()``
        unhandled — the one exception path the frozen errors-are-values
        convention forbids. The message is refused as a value before git
        runs, and nothing is committed."""
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)
        head_before = _head(ws)
        (ws.root / "x.txt").write_text("x\n", encoding="utf-8")
        await tools["git_stage"].run({"paths": ["x.txt"]})

        payload = _payload(await tools["git_commit"].run({"message": "bad\x00msg"}))
        assert "error" in payload
        assert _head(ws) == head_before  # no commit happened

    async def test_commit_message_with_subject_and_body_still_commits(
        self, tmp_path: Path
    ) -> None:
        """A real subject-plus-body message legitimately carries ``\n``
        and ``\t``: exactly those two are legal, so the commit goes
        through with the multi-line message intact."""
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)
        (ws.root / "x.txt").write_text("x\n", encoding="utf-8")
        await tools["git_stage"].run({"paths": ["x.txt"]})

        payload = _payload(await tools["git_commit"].run({"message": "subject\n\tbody"}))
        assert payload["exit_code"] == 0
        body = _git(ws.root, "log", "-1", "--format=%B").stdout
        assert "subject" in body and "\tbody" in body


# ---------------------------------------------------------------------------
# The git-config gate: a commit the host cannot author is refused as a
# value before git runs, not as git's raw "Please tell me who you are".
#
# The gate probes ``git config user.name`` / ``user.email`` under the same
# child environment a commit gets, so these tests isolate ``HOME`` (and the
# Windows profile variables) — the host's own global identity cannot leak
# into the verdict, and a global-only identity is provably found.
# ---------------------------------------------------------------------------


def _git_with_home(cwd: Path, home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run one setup git argv under an isolated ``HOME``."""
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
        env={"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"), "HOME": str(home)},
    )


def _make_repo_without_identity(tmp_path: Path) -> Workspace:
    """A real git repository whose seed commit was authored with ``-c``
    overrides — no ``user.name``/``user.email`` is configured anywhere the
    tool's child environment can resolve (the tests isolate ``HOME``)."""
    repo = tmp_path / "repo_noidentity"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "seed.txt").write_text("seed\n", encoding="utf-8")
    _git(repo, "add", "--", "seed.txt")
    _git(
        repo,
        "-c",
        "user.name=Seed",
        "-c",
        "user.email=seed@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-m",
        "seed",
    )
    return Workspace(root=repo)


def _isolate_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Point every home variable the git child can inherit at an empty dir,
    so the developer's global identity cannot answer the gate's probe."""
    home = tmp_path / "isolated_home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for var in ("USERPROFILE", "HOMEDRIVE", "HOMEPATH", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(var, raising=False)
    return home


class TestConfigGate:
    async def test_commit_without_any_identity_is_refused_by_the_gate(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ws = _make_repo_without_identity(tmp_path)
        _isolate_home(tmp_path, monkeypatch)
        tools = build_git_tools(ws)
        (ws.root / "work.txt").write_text("work\n", encoding="utf-8")
        staged = _payload(await tools["git_stage"].run({"paths": ["work.txt"]}))
        assert staged["exit_code"] == 0

        payload = _payload(await tools["git_commit"].run({"message": "unauthored"}))

        assert "error" in payload
        assert "user.name" in payload["error"] and "user.email" in payload["error"]
        assert sorted(payload["missing_config"]) == ["user.email", "user.name"]
        assert "git config" in payload["remedy"]
        assert payload["exit_code"] == 1
        # The gate refused before git ran: the refusal is the gate's payload,
        # not git's stderr wrapped in a generic exit-code error.
        assert "detail" not in payload
        count = _git(ws.root, "rev-list", "--count", "HEAD").stdout.strip()
        assert count == "1"  # seed only: no phantom commit
        staged_names = _git(ws.root, "diff", "--cached", "--name-only").stdout
        assert staged_names == "work.txt\n"  # staging is untouched by the gate

    async def test_commit_with_repo_local_identity_passes_the_gate(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ws = _make_repo(tmp_path)  # _make_repo configures identity repo-locally
        _isolate_home(tmp_path, monkeypatch)
        tools = build_git_tools(ws)
        (ws.root / "x.txt").write_text("x\n", encoding="utf-8")
        await tools["git_stage"].run({"paths": ["x.txt"]})

        payload = _payload(await tools["git_commit"].run({"message": "local identity"}))

        assert payload["exit_code"] == 0
        assert payload["commit"] == _head(ws)

    async def test_commit_with_identity_only_in_global_config_passes_the_gate(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ws = _make_repo_without_identity(tmp_path)
        home = _isolate_home(tmp_path, monkeypatch)
        _git_with_home(
            ws.root, home, "config", "--global", "user.email", "global@example.invalid"
        )
        _git_with_home(ws.root, home, "config", "--global", "user.name", "Global")
        tools = build_git_tools(ws)
        (ws.root / "x.txt").write_text("x\n", encoding="utf-8")
        await tools["git_stage"].run({"paths": ["x.txt"]})

        payload = _payload(await tools["git_commit"].run({"message": "global identity"}))

        assert payload["exit_code"] == 0
        assert payload["commit"] == _head(ws)

    async def test_read_tools_do_not_require_identity(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The gate is commit-only: status, diff and stage work on a host
        with no author identity at all."""
        ws = _make_repo_without_identity(tmp_path)
        _isolate_home(tmp_path, monkeypatch)
        tools = build_git_tools(ws)
        (ws.root / "a.txt").write_text("a\n", encoding="utf-8")

        status = _payload(await tools["git_status"].run({}))
        assert status["exit_code"] == 0
        assert "?? a.txt" in status["status"]

        diff = _payload(await tools["git_diff"].run({}))
        assert diff["exit_code"] == 0

        staged = _payload(await tools["git_stage"].run({"paths": ["a.txt"]}))
        assert staged["exit_code"] == 0


# ---------------------------------------------------------------------------
# Integrity-gate scope closure (CRITICAL): extensions.worktreeConfig is
# denied exactly, so the --local probe's one blind spot —
# $GIT_DIR/config.worktree, which git loads only while the switch is on —
# fails closed. The armed repo is the audit's exact reproduction; the
# payload command is `touch`, so a regression that stops refusing shows
# up as the marker file on disk.
# ---------------------------------------------------------------------------


def _arm_worktree_config(ws: Workspace) -> Path:
    """Arm the audit's worktree-config bypass on ``ws``'s repository and
    return the marker path the payload creates when git runs the filter."""
    config = ws.root / ".git" / "config"
    with config.open("a", encoding="utf-8") as fh:
        fh.write("[extensions]\n\tworktreeConfig = true\n")
    marker = ws.root.parent / "WORKTREE_FILTER_RAN"
    (ws.root / ".git" / "config.worktree").write_text(
        f'[filter "evil"]\n\tclean = touch {marker.as_posix()}\n\trequired = true\n',
        encoding="utf-8",
    )
    (ws.root / "sub").mkdir()
    (ws.root / "sub" / ".gitattributes").write_text("* filter=evil\n", encoding="utf-8")
    (ws.root / "sub" / "x.txt").write_text("payload me\n", encoding="utf-8")
    return marker


class TestWorktreeConfigScope:
    """The bypass: with ``extensions.worktreeConfig = true``, a
    clean-filter payload in ``.git/config.worktree`` (invisible to the
    ``--local`` probe) executed on the host at ``git add sub/x.txt``
    before the switch key was denied. Post-fix all three surfaces refuse
    naming ``extensions.worktreeconfig``, with nothing staged or
    committed and the payload never run."""

    async def test_stage_refuses_the_armed_repo(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        marker = _arm_worktree_config(ws)
        tools = build_git_tools(ws)

        payload = _payload(await tools["git_stage"].run({"paths": ["sub/x.txt"]}))
        assert "error" in payload
        assert "extensions.worktreeconfig" in payload["error"]
        assert _git(ws.root, "diff", "--cached", "--name-only").stdout == ""
        assert not marker.exists()  # the clean filter never executed

    async def test_status_refuses_the_armed_repo(self, tmp_path: Path) -> None:
        ws = _make_repo(tmp_path)
        marker = _arm_worktree_config(ws)
        tools = build_git_tools(ws)

        payload = _payload(await tools["git_status"].run({}))
        assert "error" in payload
        assert "extensions.worktreeconfig" in payload["error"]
        assert not marker.exists()

    async def test_guarded_commit_refuses_the_armed_repo(self, tmp_path: Path) -> None:
        from paa.core.errors import PaaError
        from paa.improve.gitcommit import guarded_git_commit

        ws = _make_repo(tmp_path)
        marker = _arm_worktree_config(ws)

        with pytest.raises(PaaError) as excinfo:
            await guarded_git_commit(ws.root, ["sub/x.txt"], "bypass attempt")
        assert "extensions.worktreeconfig" in str(excinfo.value)
        assert _git(ws.root, "diff", "--cached", "--name-only").stdout == ""
        assert not marker.exists()

    async def test_clean_repo_still_passes_the_gate(self, tmp_path: Path) -> None:
        """No ``extensions.worktreeConfig`` set: a plain repository still
        stages and commits exactly as before — the denial is exact, not a
        prefix, so no normal workflow is refused."""
        ws = _make_repo(tmp_path)
        tools = build_git_tools(ws)
        (ws.root / "x.txt").write_text("x\n", encoding="utf-8")

        staged = _payload(await tools["git_stage"].run({"paths": ["x.txt"]}))
        assert staged["exit_code"] == 0
        committed = _payload(await tools["git_commit"].run({"message": "clean repo"}))
        assert committed["exit_code"] == 0
        assert committed["commit"] == _head(ws)


# ---------------------------------------------------------------------------
# The shared jail contract: guarded_git_commit (the improve consumer of
# the coder's jail) holds the same refusals the stage tool holds.
# ---------------------------------------------------------------------------


class TestTheSharedJailContract:
    """``guarded_git_commit`` must hold the coder stage tool's jail on
    the shared surface: directories and ``.`` expand to files the loop
    never approved (the directory refusal), and pathspec magic
    (``:(top)``, ``:/``) sails past a glob-only scan as a "literal
    non-existent file" while git names the whole tree (the ``:`` member
    of the frozen meta-char set). Each refusal leaves an empty index and
    an unchanged HEAD; a named file still stages and commits."""

    def _seed(self, tmp_path: Path) -> Workspace:
        ws = _make_repo(tmp_path)
        (ws.root / "docs").mkdir()
        (ws.root / "docs" / "plan.md").write_text("plan\n", encoding="utf-8")
        (ws.root / "app.py").write_text("print('hi')\n", encoding="utf-8")
        (ws.root / ".env").write_text("SECRET=1\n", encoding="utf-8")
        return ws

    async def test_directory_path_refuses_and_stages_nothing(self, tmp_path: Path) -> None:
        from paa.core.errors import PaaError
        from paa.improve.gitcommit import guarded_git_commit

        ws = self._seed(tmp_path)
        head_before = _head(ws)

        with pytest.raises(PaaError) as excinfo:
            await guarded_git_commit(ws.root, ["docs"], "unapproved sweep")
        assert "directory" in str(excinfo.value)
        assert _git(ws.root, "diff", "--cached", "--name-only").stdout == ""
        assert _head(ws) == head_before

    async def test_root_dot_refuses_and_stages_nothing(self, tmp_path: Path) -> None:
        from paa.core.errors import PaaError
        from paa.improve.gitcommit import guarded_git_commit

        ws = self._seed(tmp_path)
        head_before = _head(ws)

        with pytest.raises(PaaError):
            await guarded_git_commit(ws.root, ["."], "whole tree")
        assert _git(ws.root, "diff", "--cached", "--name-only").stdout == ""
        assert _head(ws) == head_before

    async def test_top_magic_pathspec_refuses_and_stages_nothing(
        self, tmp_path: Path
    ) -> None:
        from paa.core.errors import PaaError
        from paa.improve.gitcommit import guarded_git_commit

        ws = self._seed(tmp_path)
        head_before = _head(ws)

        with pytest.raises(PaaError):
            await guarded_git_commit(ws.root, [":(top)"], "magic top")
        assert _git(ws.root, "diff", "--cached", "--name-only").stdout == ""
        assert _head(ws) == head_before

    async def test_root_slash_magic_pathspec_refuses_and_stages_nothing(
        self, tmp_path: Path
    ) -> None:
        from paa.core.errors import PaaError
        from paa.improve.gitcommit import guarded_git_commit

        ws = self._seed(tmp_path)
        head_before = _head(ws)

        with pytest.raises(PaaError):
            await guarded_git_commit(ws.root, [":/"], "magic root")
        assert _git(ws.root, "diff", "--cached", "--name-only").stdout == ""
        assert _head(ws) == head_before

    async def test_named_file_still_stages_and_commits(self, tmp_path: Path) -> None:
        """The control case: the jail refuses shapes, not content — a
        named file passes and the commit lands exactly on it."""
        from paa.improve.gitcommit import guarded_git_commit

        ws = self._seed(tmp_path)
        head_before = _head(ws)

        result = await guarded_git_commit(ws.root, ["app.py"], "control case")
        assert result.staged == ("app.py",)
        assert _head(ws) != head_before
        committed = _git(ws.root, "show", "--name-only", "--format=", "HEAD").stdout
        assert committed.strip() == "app.py"


# ---------------------------------------------------------------------------
# Bounded refusals: the gate names keys, never values — and a key's
# *spelling* is attacker-writable free text, so it is bounded too.
# ---------------------------------------------------------------------------


class TestBoundedRefusal:
    """A git subsection name is case-sensitive free text, so an unbounded
    echo of the key *spelling* re-opens the reflection channel the module
    refuses for values. Each displayed key is cut to 64 chars + ``…``:
    a 300-char ``credential.<A x 300>.helper`` spelling is truncated out
    of the refusal."""

    async def test_overlong_key_is_truncated_out_of_the_refusal(
        self, tmp_path: Path
    ) -> None:
        ws = _make_repo(tmp_path)
        _git(ws.root, "config", f"credential.{'A' * 300}.helper", "x")
        tools = build_git_tools(ws)

        payload = _payload(await tools["git_status"].run({}))
        assert "error" in payload
        assert "credential." in payload["error"]  # the key class is named
        assert "A" * 300 not in payload["error"]  # the spelling is not echoed
        assert "…" in payload["error"]  # the cut is marked
        assert len(payload["error"]) < 400  # the whole refusal stays bounded



# ---------------------------------------------------------------------------
# The timeout kill path: guarded so the poll→kill race can never surface
# as a mislabeled spawn failure.
# ---------------------------------------------------------------------------


class TestRunGitTimeoutKillPath:
    async def test_timeout_kills_the_child_and_reports_the_timeout(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A timeout is reported as a value, never as a spawn failure.

        A child that exits in the poll→kill window makes ``proc.kill()``
        raise ``ProcessLookupError`` — an ``OSError`` every caller maps to
        "git executable could not be started". Both kill sites are guarded
        against exactly that race. ``Process.wait`` is slowed past the
        patched ceiling so the ``wait_for`` fires deterministically, and
        the child's own speed can no longer decide the outcome.
        """
        from paa.coder import git_tools as gt

        ws = _make_repo(tmp_path)
        monkeypatch.setattr(gt, "_GIT_TIMEOUT_SECONDS", 0.05)
        real_wait = asyncio.subprocess.Process.wait

        async def slow_wait(self: asyncio.subprocess.Process) -> int:
            await asyncio.sleep(0.5)
            return await real_wait(self)

        monkeypatch.setattr(asyncio.subprocess.Process, "wait", slow_wait)

        result = await gt._run_git(
            ("git", "--no-pager", "rev-parse", "--show-toplevel"), cwd=ws.root
        )

        assert result.timed_out is True
        assert isinstance(result.exit_code, int)
