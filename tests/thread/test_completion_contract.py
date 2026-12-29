"""Tests for task completion contracts and workspace verification (#381)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from paa.cli.main import app
from paa.config import Settings, reset_settings_cache
from paa.core.types import EventType
from paa.ledger.store import LedgerStore
from paa.sandbox import get_sandbox
from paa.thread.completion import (
    COMPLETION_FAILED,
    COMPLETION_UNKNOWN,
    COMPLETION_UNVERIFIED,
    COMPLETION_VERIFIED,
    CompletionContract,
    CompletionVerification,
    parse_contains_spec,
    verify_completion_contract,
)
from paa.thread.engine import SegmentOutcome, ThreadEngine

runner = CliRunner()


def test_empty_contract_is_unverified(tmp_path: Path) -> None:
    res = verify_completion_contract(CompletionContract(), tmp_path)
    assert res.status == COMPLETION_UNVERIFIED
    assert res.checks == ()


def test_required_and_forbidden_files_and_contains(tmp_path: Path) -> None:
    (tmp_path / "out.txt").write_text("hello world\n", encoding="utf-8")
    (tmp_path / "empty.txt").write_text("", encoding="utf-8")

    ok = verify_completion_contract(
        CompletionContract(
            required_files=("out.txt",),
            forbidden_files=("should_not_exist.txt",),
            file_contains=(("out.txt", "hello world"),),
        ),
        tmp_path,
    )
    assert ok.status == COMPLETION_VERIFIED
    assert len(ok.checks) == 3
    assert all(c.passed is True for c in ok.checks)

    fail = verify_completion_contract(
        CompletionContract(
            required_files=("missing.txt", "empty.txt"),
            forbidden_files=("out.txt",),
            file_contains=(("out.txt", "absent_needle"),),
        ),
        tmp_path,
    )
    assert fail.status == COMPLETION_FAILED
    assert all(c.passed is False for c in fail.checks)


def test_path_traversal_and_absolute_paths_rejected(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside_secret.txt"
    outside.write_text("secret", encoding="utf-8")
    try:
        res = verify_completion_contract(
            CompletionContract(
                required_files=("../outside_secret.txt", str(outside)),
                file_contains=(("../outside_secret.txt", "secret"),),
            ),
            tmp_path,
        )
        assert res.status == COMPLETION_FAILED
        assert all(c.passed is False and "escapes" in c.detail for c in res.checks)
    finally:
        outside.unlink(missing_ok=True)


def test_check_commands_pass_fail_and_timeout(tmp_path: Path) -> None:
    ok = verify_completion_contract(
        CompletionContract(
            check_commands=((sys.executable, "-c", "print('ok')"),),
        ),
        tmp_path,
    )
    assert ok.status == COMPLETION_VERIFIED

    fail = verify_completion_contract(
        CompletionContract(
            check_commands=((sys.executable, "-c", "import sys; sys.exit(3)"),),
        ),
        tmp_path,
    )
    assert fail.status == COMPLETION_FAILED
    assert "exit=3" in fail.checks[0].detail

    timeout = verify_completion_contract(
        CompletionContract(
            check_commands=((sys.executable, "-c", "import time; time.sleep(2)"),),
        ),
        tmp_path,
        timeout_s=0.1,
    )
    assert timeout.status == COMPLETION_UNKNOWN
    assert "timed out" in timeout.checks[0].detail


def test_require_git_diff(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp_path, check=True)
    (tmp_path / "a.txt").write_text("base\n", encoding="utf-8")
    subprocess.run(["git", "add", "a.txt"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=tmp_path, check=True)

    clean = verify_completion_contract(CompletionContract(require_git_diff=True), tmp_path)
    assert clean.status == COMPLETION_FAILED

    (tmp_path / "a.txt").write_text("changed\n", encoding="utf-8")
    dirty = verify_completion_contract(CompletionContract(require_git_diff=True), tmp_path)
    assert dirty.status == COMPLETION_VERIFIED


def test_parse_contains_spec_validation() -> None:
    assert parse_contains_spec("src/a.py:def foo") == ("src/a.py", "def foo")
    with pytest.raises(ValueError, match="invalid --expect-contains"):
        parse_contains_spec("no_colon_here")
    with pytest.raises(ValueError, match="invalid --expect-contains"):
        parse_contains_spec(":empty_path")


async def test_thread_engine_runs_completion_contract_and_journals(
    tmp_path: Path,
    ledger: LedgerStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "home"
    ws = tmp_path / "ws"
    home.mkdir()
    ws.mkdir()
    settings = Settings(home=home)
    settings.sandbox.backend = "subprocess"
    sandbox = await get_sandbox(settings.sandbox)
    engine = ThreadEngine(
        ledger=ledger,
        home=home,
        sandbox=sandbox,
    )

    from paa.thread.harness import HarnessBinding

    writer_binding = HarnessBinding(
        name="fake-writer",
        description="Fake Writer",
        argv_factory=lambda _ctx: (
            sys.executable,
            "-c",
            "from pathlib import Path; Path('result.txt').write_text('done: ok\\n')",
        ),
        host_path_argv=True,
    )
    monkeypatch.setattr("paa.thread.engine.get_binding", lambda name, **_kw: writer_binding)
    monkeypatch.setattr("paa.thread.harness_runner.get_binding", lambda name, **_kw: writer_binding)

    thread = await engine.create_thread(
        title="verify contract",
        workspace=ws,
        policy=settings.policy,
        default_harness="fake-writer",
    )
    contract = CompletionContract(
        required_files=("result.txt",),
        file_contains=(("result.txt", "done: ok"),),
    )
    outcome = await engine.run_segment(thread.id, harness="fake-writer", contract=contract)
    assert outcome.exit_code == 0
    assert outcome.completion is not None
    assert outcome.completion.status == COMPLETION_VERIFIED
    assert outcome.segment.task_completion == COMPLETION_VERIFIED
    assert outcome.segment.completion_checks is not None
    assert len(outcome.segment.completion_checks) == 2

    events = await ledger.read_correlation(thread.correlation_id())
    ended = [e for e in events if e.event_type is EventType.THREAD_SEGMENT_ENDED]
    assert len(ended) == 1
    assert ended[0].payload["task_completion"] == COMPLETION_VERIFIED

    # Failing contract even when process exits 0
    fail_contract = CompletionContract(required_files=("never_created.txt",))
    outcome2 = await engine.run_segment(thread.id, harness="fake-writer", contract=fail_contract)
    assert outcome2.exit_code == 0
    assert outcome2.completion is not None
    assert outcome2.completion.status == COMPLETION_FAILED
    assert outcome2.segment.task_completion == COMPLETION_FAILED


def test_cli_thread_run_with_completion_contract(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "paa_home"
    ws = tmp_path / "ws"
    home.mkdir()
    ws.mkdir()
    monkeypatch.setenv("PAA_HOME", str(home))
    monkeypatch.setenv("PAA_SANDBOX__BACKEND", "subprocess")
    reset_settings_cache()

    from paa.thread.harness import HarnessBinding

    binding = HarnessBinding(
        name="fake-cli",
        description="Fake CLI",
        argv_factory=lambda _ctx: (
            sys.executable,
            "-c",
            "from pathlib import Path; Path('artifact.md').write_text('verified deliverable\\n')",
        ),
        host_path_argv=True,
    )
    monkeypatch.setattr("paa.thread.engine.get_binding", lambda name, **_kw: binding)
    monkeypatch.setattr("paa.thread.harness_runner.get_binding", lambda name, **_kw: binding)

    created = runner.invoke(
        app,
        ["thread", "new", "contract cli test", "--workspace", str(ws), "--json"],
    )
    assert created.exit_code == 0, created.output
    tid = json.loads(created.output)["id"]

    ok = runner.invoke(
        app,
        [
            "thread",
            "run",
            tid,
            "--harness",
            "fake-cli",
            "--expect-file",
            "artifact.md",
            "--expect-contains",
            "artifact.md:verified deliverable",
            "--json",
        ],
    )
    assert ok.exit_code == 0, ok.output
    data: dict[str, Any] = json.loads(ok.output)
    assert data["task_completion"] == COMPLETION_VERIFIED
    assert len(data["completion_checks"]) == 2

    # Failing contract causes exit code 1 even though harness exited 0
    bad = runner.invoke(
        app,
        [
            "thread",
            "run",
            tid,
            "--harness",
            "fake-cli",
            "--expect-file",
            "missing_deliverable.txt",
        ],
    )
    assert bad.exit_code == 1
    assert "task_completion=failed" in bad.output

    # `paa thread show` renders human table and exposes completion in JSON
    shown = runner.invoke(app, ["thread", "show", tid])
    assert shown.exit_code == 0, shown.output
    shown_json = runner.invoke(app, ["thread", "show", tid, "--json"])
    assert shown_json.exit_code == 0, shown_json.output
    segs = json.loads(shown_json.output)["segments"]
    assert [s["task_completion"] for s in segs] == [COMPLETION_VERIFIED, COMPLETION_FAILED]

    reset_settings_cache()


def test_completion_seam_is_typed_not_any() -> None:
    """The completion seam carries real types, not ``Any`` (AGENTS.md zero-Any gate).

    ``Any`` on ``SegmentOutcome.completion`` and the ``contract`` parameters stopped
    the type checker from seeing a mis-typed contract reaching the verifier.
    """
    from typing import get_type_hints

    assert get_type_hints(SegmentOutcome)["completion"] == CompletionVerification | None
    assert get_type_hints(ThreadEngine.run_segment)["contract"] == CompletionContract | None
    assert get_type_hints(ThreadEngine.swap)["contract"] == CompletionContract | None
