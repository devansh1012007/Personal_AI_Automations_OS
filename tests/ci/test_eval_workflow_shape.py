"""The eval workflow's vendor step is pinned: a dispatch cannot pull a moving binary.

P0-4 / T-102. ``eval-integration.yml`` installed the Claude Code harness with a
bare ``npm install -g @anthropic-ai/claude-code`` — no version, no tag, no
digest — so every operator-dispatched evidence run resolved whatever ``latest``
pointed at that day, while the same repository digest-pins every action
(ci.yml:251 style) and every container. The workflow is dispatch-only, so the
gate never saw this; the pin's absence was invisible until an eval run's
vendor binary silently changed under it.

The fix pins the install to an exact semver chosen from the npm registry's
publish-time data — the newest version at least two weeks old at the pin date
(2.1.333, published 2026-11-30T19:04:51Z; selected 2026-12-15) — with an
adjacent comment naming the pin date and the re-derivation rule, so the next
bump is a deliberate act with a paper trail.

These are the house structural-grep assertions over the raw workflow text (the
``test_workflow_shape.py`` pattern — the repository pins no yaml library, so
the lock reads the file the way CI reads it). Fail-before discipline: the pin
assertions failed against the pre-fix tree (verbatim RED runs in the T-102
report); the scope guards — dispatch-only trigger surface, and the deferred
``pip install`` site that P-003/T-202 owns — were green before and after, and
exist so the pin cannot silently "fix" anything else while landing.

Bump procedure (the friction is the control): re-derive the newest version
published at least fourteen days before the bump date from the registry's
``time`` data, then change ``PINNED_VERSION`` and the workflow line + pin-date
comment in one commit. Exact npm versions are immutable, so the pin itself is
durable; only the *choice* of version ages.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "eval-integration.yml"

# The locked pin. Selected 2026-12-15 from the live registry's time data:
# newest version published >= 2 weeks before the pin date. 2.1.334 was also
# published on the brief's fence date (2026-12-01T18:55:49Z) but is only
# 13d19h old at implementation time, so 2.1.333 (2026-11-30T19:04:51Z,
# 14d19h) is the newest version that satisfies every reading of P0-4.
PINNED_VERSION = "2.1.333"
PINNED_SPEC = f"@anthropic-ai/claude-code@{PINNED_VERSION}"

# The install command with an exact-version spec. The version literal must be
# bare semver: a range (``@^2.1``), a tag (``@latest``/``@stable``) or a bare
# spec all resolve at install time, which is the property being locked out.
PINNED_INSTALL = re.compile(
    r"npm install -g @anthropic-ai/claude-code@(\d+\.\d+\.\d+)(?:\s|$)"
)
BARE_OR_RANGED_SPEC = re.compile(r"@anthropic-ai/claude-code(?!@\d+\.\d+\.\d+)")
PIN_DATE_COMMENT = re.compile(r"^\s*#\s*pinned \d{4}-\d{2}-\d{2}", re.MULTILINE)


def _workflow_text() -> str:
    return WORKFLOW.read_text()


class TestTheVendorStepIsPinned:
    """The install line carries an exact semver, and it is the locked one."""

    def test_the_install_is_pinned_to_exact_semver(self):
        match = PINNED_INSTALL.search(_workflow_text())
        assert match, (
            "eval-integration.yml lost the pinned install: "
            "`npm install -g @anthropic-ai/claude-code@<exact-semver>` is required"
        )

    def test_the_pinned_spec_is_the_locked_literal(self):
        # Bumping the pin must touch this constant in the same commit, so the
        # change is reviewed as the deliberate act P0-4 makes it.
        assert PINNED_SPEC in _workflow_text(), (
            f"the workflow's pin drifted from the locked {PINNED_SPEC!r}; "
            "update PINNED_VERSION (with fresh registry data) and the pin-date "
            "comment in the same commit"
        )

    def test_the_bare_unversioned_spec_is_absent(self):
        text = _workflow_text()
        drift = BARE_OR_RANGED_SPEC.findall(text)
        assert not drift, (
            f"an unversioned/ranged @anthropic-ai/claude-code spec crept back "
            f"into the workflow ({len(drift)} occurrence(s)) — every mention "
            "must carry an exact semver"
        )

    def test_the_pin_comment_names_the_date(self):
        # The pin's provenance (when it was chosen, under which fence) lives in
        # the file next to the line it governs, so a reader can re-derive.
        assert PIN_DATE_COMMENT.search(_workflow_text()), (
            "the pin-date comment (`# pinned YYYY-MM-DD ...`) is missing — "
            "P0-4's re-derivation rule must be stated next to the pin"
        )


class TestTheScopeGuards:
    """The pin rides alone: dispatch-only triggers and the deferred pip site.

    Both guards were green before the fix and must stay green after — they lock
    what this change must NOT do (fix the workflow's triggers or secrets, or
    silently lock the ``pip install`` site that P-003/T-202 owns).
    """

    def test_the_workflow_stays_dispatch_only(self):
        text = _workflow_text()
        assert "workflow_dispatch:" in text, "the dispatch trigger vanished"
        for forbidden_trigger in ("push:", "pull_request:", "schedule:"):
            assert forbidden_trigger not in text, (
                f"a `{forbidden_trigger}` trigger appeared; the dispatch-only "
                "property is why the unpinned install never touched the gate"
            )
        # Set-equality, not a substring (R-W1-102 / TREV mutation E6: adding
        # `contents: write` beside the floor kept the old substring check
        # green). The workflow must carry exactly one `contents:` permission
        # token and it must be `read`, so a widened floor, an extra token or
        # an upgraded token all fail.
        contents_tokens = re.findall(r"contents:\s*(\S+)", text)
        assert contents_tokens == ["read"], (
            f"the permission floor changed: contents tokens are "
            f"{contents_tokens!r}; exactly ['read'] is required — an opt-in "
            "dispatch job needs no write access to the repo"
        )

    def test_the_deferred_pip_install_site_is_untouched(self):
        # P-003's deferred site: the floating `pip install -e ".[dev]"` is
        # T-202's to lock (uv.lock), not this pin's. Its presence here proves
        # the pin did not quietly expand into it.
        assert 'python -m pip install -e ".[dev]"' in _workflow_text(), (
            "the deferred pip install site changed; that is P-003/T-202 scope "
            "and needs its own fail-first evidence"
        )


def _install_step_block() -> str:
    text = _workflow_text()
    marker = "      - name: Install paa with the extras the evidence boundary needs\n"
    start = text.index(marker)
    next_step = text.find("\n      - name:", start + len(marker))
    return text[start:] if next_step == -1 else text[start:next_step]


class TestThePipInstallRetries:
    """Issue #358: eval-integration.yml follows the repo's pip retry convention."""

    def test_pip_retry_env_vars_are_set(self):
        block = _install_step_block()
        assert re.search(r'PIP_DISABLE_PIP_VERSION_CHECK:\s*"1"', block), (
            'install step must set PIP_DISABLE_PIP_VERSION_CHECK: "1"'
        )
        assert re.search(r'PIP_RETRIES:\s*"10"', block), (
            'install step must set PIP_RETRIES: "10"'
        )
        assert re.search(r'PIP_TIMEOUT:\s*"120"', block), (
            'install step must set PIP_TIMEOUT: "120"'
        )

    def test_pip_install_uses_retry_loop(self):
        block = _install_step_block()
        assert "retry()" in block, (
            "install step must define a retry() shell helper for pip install"
        )
        assert 'until "$@"; do' in block, (
            "install step retry() must use the until-style loop (no trailing sleep)"
        )
        assert "return 1;" in block or "return 1\n" in block, (
            "install step retry() must return non-zero (return 1) on exhaustion"
        )
        assert 'retry python -m pip install -e ".[dev]"' in block, (
            'install step must wrap `python -m pip install -e ".[dev]"` in `retry`'
        )


# The install step's literal script, executed rather than string-matched: the
# two locks above stay green through a `-ge 50` or a `sleep 0`. `python` and
# `sleep` are stubbed on PATH (the test_trusted_gate_steps.py pattern), so the
# convention AGENTS.md documents — 5 attempts, 10 s x attempt of backoff — is
# read off what the helper did, never waited for.
_PYTHON_STUB = r"""#!/usr/bin/env bash
# Test stub: record the call, fail while the call count is at or below
# $FAIL_TIMES, succeed afterwards.
n=$(( $(cat "$STUB_LOG" 2>/dev/null | wc -l) + 1 ))
printf '%s\n' "$*" >> "$STUB_LOG"
[ "$n" -gt "$FAIL_TIMES" ]
"""

_SLEEP_STUB = r"""#!/usr/bin/env bash
# Test stub: record the requested seconds instead of waiting.
printf '%s\n' "$1" >> "$SLEEP_LOG"
"""


def _install_run_script() -> str:
    """The install step's ``run:`` script, de-indented, ready to execute."""
    lines = _install_step_block().splitlines()
    run_idx = next(i for i, ln in enumerate(lines) if ln.lstrip().startswith("run:"))
    run_line = lines[run_idx]
    if not run_line.rstrip().endswith("|"):
        # A plain scalar: the whole script is what follows `run:` on the line.
        return run_line.split("run:", 1)[1].strip() + "\n"
    indent = len(run_line) - len(run_line.lstrip())
    script: list[str] = []
    for line in lines[run_idx + 1 :]:
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            break
        script.append(line[indent + 2 :] if len(line) > indent + 2 else "")
    return "\n".join(script) + "\n"


def _run_install_script(
    tmp_path: Path, *, fail_times: int
) -> tuple[subprocess.CompletedProcess[str], list[str], list[int]]:
    """Run the install script with ``python``/``sleep`` stubbed; return it and their logs."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "python-calls.log"
    sleeps = tmp_path / "sleeps.log"
    for name, body in (("python", _PYTHON_STUB), ("sleep", _SLEEP_STUB)):
        stub = bin_dir / name
        stub.write_text(body, encoding="utf-8")
        stub.chmod(0o755)
    script = tmp_path / "install.sh"
    script.write_text(_install_run_script(), encoding="utf-8")
    # `bash -e` is the shell GitHub Actions gives a `run:` step by default.
    proc = subprocess.run(
        ["bash", "-e", str(script)],
        env={
            "PATH": f"{bin_dir}:{os.environ.get('PATH', '/usr/bin:/bin')}",
            "FAIL_TIMES": str(fail_times),
            "STUB_LOG": str(calls),
            "SLEEP_LOG": str(sleeps),
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    call_log = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
    sleep_log = sleeps.read_text(encoding="utf-8").splitlines() if sleeps.exists() else []
    return proc, call_log, [int(seconds) for seconds in sleep_log]


class TestTheRetryLoopBehaves:
    """The retry helper, executed: five attempts, a backoff of 10 s x attempt."""

    def test_a_transient_failure_is_retried_until_the_install_succeeds(self, tmp_path: Path):
        proc, calls, sleeps = _run_install_script(tmp_path, fail_times=2)
        assert proc.returncode == 0, proc.stderr
        assert calls == ["-m pip install -e .[dev]"] * 3
        assert sleeps == [10, 20], "the backoff must grow with the attempt (10 s x attempt)"
        assert "giving up" not in proc.stderr

    def test_a_persistent_failure_gives_up_after_five_attempts(self, tmp_path: Path):
        proc, calls, sleeps = _run_install_script(tmp_path, fail_times=99)
        assert proc.returncode == 1, "an install that never succeeds must fail the step"
        assert calls == ["-m pip install -e .[dev]"] * 5
        assert sleeps == [10, 20, 30, 40], "no sleep after the attempt that gives up"
        assert "giving up after 5 attempts" in proc.stderr
