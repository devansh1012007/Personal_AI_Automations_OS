"""The secret-hygiene ignore list: secrets never enter the index, coverage never returns.

P0-2 / T-102. The repository's ``.gitignore`` was written for build caches only
(``__pycache__/``, ``.pytest_cache/``, ...) and predates the audit's secret-hygiene
requirements. Two standing holes followed, both landed by accident:

* a release commit (``e000368``, 2026-12-07) swept a 122,880-byte compiled coverage
  database (``.coverage`` — a SQLite binary) into the index, where no workflow, test
  or doc consumes it;
* nothing stops the next ``secrets/x.pem``-shaped file from being ``git add``ed the
  same way.

The fix appends the plan's four patterns (``*.pem``, ``*.key``, ``credentials*.json``,
``id_rsa*``) plus the blessed rider (``.coverage*``, ``coverage.xml``, ``htmlcov/``)
that keeps the whole pytest-cov artifact family out, and untracks ``.coverage`` from
the index (the file stays on disk; after the fix it is ignored).

Fail-before discipline: the pattern-presence assertions, the ignore-behaviour
assertions and the untrack assertion below all failed against the pre-fix tree
(verbatim RED runs in the T-102 report). The control cases — a source file that the
new patterns must NOT swallow, and a source file that must remain tracked — were
green before and after, and guard the fix against the over-broad-pattern failure the
plan explicitly worried about.

Determinism: the ignore-behaviour half runs ``git check-ignore`` inside a throwaway
repo seeded with the repo's own ``.gitignore`` content (git config isolated via
``GIT_CONFIG_GLOBAL``/``GIT_CONFIG_SYSTEM``), so the verdicts depend only on the
pattern text, never on this repo's index or branch state at test time. The one
assertion that intentionally reads the repo's real index is the untrack half:
``git ls-files -- .coverage`` must be empty.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
GITIGNORE = REPO_ROOT / ".gitignore"

# The four plan patterns (P0-2 verbatim) and the blessed rider (plan deviation,
# recorded in the T-102 report §12).
PLAN_PATTERNS = ("*.pem", "*.key", "credentials*.json", "id_rsa*")
RIDER_PATTERNS = (".coverage*", "coverage.xml", "htmlcov/")

# Representative paths each pattern must ignore. Every one of these is a
# component-level match (git's slashless patterns match a single path component
# at any depth — they do not cross ``/``), which is why both ``credentials.json``
# and ``credentials_prod.json`` appear and nested-credential directories do not.
MUST_IGNORE = (
    "secrets/x.pem",
    "secrets/x.key",
    "credentials.json",
    "credentials_prod.json",
    "id_rsa",
    "id_rsa_deploy",
    "nested/dir/id_rsa",
    ".coverage",
    ".coverage.host.1",
    "coverage.xml",
    "htmlcov/index.html",
)

# Representative paths the plan's patterns deliberately do NOT cover, kept as a
# semantics lock: git matches slashless patterns case-sensitively against a single
# path component, so ``credentials*.json`` does not ignore a credential file
# *inside* a ``credentials/`` directory and ``id_rsa*`` does not ignore uppercase
# variants on a case-sensitive filesystem. [RAN ``git check-ignore -v`` in a
# scratch repo against exactly these patterns -> exit 1 for both; evidence in the
# T-102 report §7a.] Broadening the ignore set is a deliberate act: if you extend
# these patterns, update this pair with a plan-deviation note.
NOT_COVERED = (
    "credentials/prod.json",
    "ID_RSA",
)


def _isolated_git_env() -> dict[str, str]:
    env = dict(os.environ)
    # Cut every ambient config source: a global ``core.excludesFile`` or
    # ``core.ignorecase`` on a developer machine would change the verdicts the
    # patterns alone produce, and the lock must test the patterns, not the host.
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_SYSTEM"] = os.devnull
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    return env


def _git(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env=_isolated_git_env(),
    )


def _gitignore_patterns() -> set[str]:
    """The non-comment, non-blank patterns the repo's .gitignore actually carries."""
    return {
        line.strip()
        for line in GITIGNORE.read_text().splitlines()
        if line.strip() and not line.strip().startswith("#")
    }


def _scratch_repo(tmp_path: Path) -> Path:
    """A throwaway git repo whose ignore rules are this repo's .gitignore."""
    repo = tmp_path / "scratch-ignore-repo"
    repo.mkdir()
    init = _git("init", "-q", str(repo), cwd=REPO_ROOT)
    assert init.returncode == 0, init.stderr
    (repo / ".gitignore").write_text(GITIGNORE.read_text())
    return repo


class TestThePatternsArePresent:
    """The plan's four patterns and the blessed rider are in .gitignore verbatim."""

    @pytest.mark.parametrize("pattern", PLAN_PATTERNS)
    def test_plan_pattern_is_present(self, pattern: str) -> None:
        assert pattern in _gitignore_patterns(), (
            f".gitignore lost the plan P0-2 pattern {pattern!r}"
        )

    @pytest.mark.parametrize("pattern", RIDER_PATTERNS)
    def test_rider_pattern_is_present(self, pattern: str) -> None:
        # The rider keeps the whole pytest-cov artifact family out: without
        # ``.coverage*`` the untracked binary can silently return via the
        # parallel-mode siblings (``.coverage.<host>.<n>``) even with the
        # original name untracked.
        assert pattern in _gitignore_patterns(), (
            f".gitignore lost the blessed rider pattern {pattern!r}"
        )


class TestThePatternsIgnoreSecrets:
    """``git check-ignore`` accepts every representative secret-shaped path."""

    @pytest.mark.parametrize("path", MUST_IGNORE)
    def test_path_is_ignored(self, tmp_path: Path, path: str) -> None:
        repo = _scratch_repo(tmp_path)
        probe = _git("check-ignore", "-q", "--", path, cwd=repo)
        assert probe.returncode == 0, (
            f"{path!r} is not ignored by the repo's .gitignore "
            f"(exit {probe.returncode}, stderr: {probe.stderr!r})"
        )


class TestWhatThePatternsDoNotCover:
    """The two documented-semantics cases: component matching and case sensitivity.

    These encode what the plan's four patterns genuinely do (see the NOT_COVERED
    docstring). They were green before the fix and stay green after — their job is
    to make a *silent* change of meaning impossible.
    """

    @pytest.mark.parametrize("path", NOT_COVERED)
    def test_path_is_not_ignored(self, tmp_path: Path, path: str) -> None:
        repo = _scratch_repo(tmp_path)
        probe = _git("check-ignore", "-q", "--", path, cwd=repo)
        # R-W1-105: exactly exit 1 — git check-ignore's honest "not ignored"
        # verdict. A laxer `!= 0` would also accept exit 128 (git misuse,
        # e.g. a broken repo), silently passing a broken invocation as a
        # semantics verdict.
        assert probe.returncode == 1, (
            f"{path!r}: expected the not-ignored verdict (exit 1), got "
            f"exit {probe.returncode} (stderr: {probe.stderr!r}) — either the "
            "path became ignored (the plan pattern's meaning changed; update "
            "NOT_COVERED with a plan-deviation note) or the invocation broke"
        )


class TestTheControlGuardsAgainstOverBroadPatterns:
    """The new patterns must not swallow source code, lockfiles or docs.

    One control path per class of bystander file the patterns could swallow
    if they grew (R-W1-103 / TREV mutation G6: an appended ``*.lock`` sailed
    through the single-path control). These were green before the fix and
    stay green after — they lock the fix's blast radius, not just its presence.
    """

    @pytest.mark.parametrize(
        ("path", "mutation_it_kills"),
        [
            ("src/paa/config.py", "a source-code pattern (*.py, src*)"),
            # TREV G6 proved an appended `*.lock` went unnoticed: uv.lock is
            # the dependency lock a future T-202/uv migration would add, and
            # a silently-ignored lockfile is exactly the silent-swallow class.
            ("uv.lock", "a lockfile pattern (*.lock)"),
            ("README.md", "a docs pattern (*.md, README*)"),
        ],
        ids=["source", "uv.lock", "README.md"],
    )
    def test_a_control_path_is_not_ignored(
        self, tmp_path: Path, path: str, mutation_it_kills: str
    ) -> None:
        repo = _scratch_repo(tmp_path)
        probe = _git("check-ignore", "-q", "--", path, cwd=repo)
        # R-W1-105: exactly exit 1, the honest "not ignored" verdict (see
        # TestWhatThePatternsDoNotCover).
        assert probe.returncode == 1, (
            f"{path!r}: expected the not-ignored verdict (exit 1), got exit "
            f"{probe.returncode} (stderr: {probe.stderr!r}) — an ignore "
            f"pattern grew over a bystander file ({mutation_it_kills})"
        )

    def test_a_source_file_is_still_tracked(self) -> None:
        # Ignores do not untrack, but this is the tripwire the investigation's
        # long-run test names: if a pattern ever matches a tracked file, the
        # failure shows up here the moment someone removes-and-re-adds it.
        probe = _git("ls-files", "--", "src/paa/config.py", cwd=REPO_ROOT)
        assert probe.stdout.strip() != "", "src/paa/config.py is no longer tracked"


class TestTheCoverageBinaryIsUntracked:
    """The compiled coverage database is out of the index, and its rider holds."""

    def test_dot_coverage_is_not_tracked(self) -> None:
        probe = _git("ls-files", "--", ".coverage", cwd=REPO_ROOT)
        assert probe.stdout.strip() == "", (
            f".coverage is still tracked: {probe.stdout.strip()!r} — the 122,880-byte "
            "SQLite artifact swept in by e000368 must stay out of the index"
        )


# Issue #288: the full gate-log output under docs/agent-ops/ is generated
# run-trail evidence, never source — a 10 KB log
# (20261215-p1-make-undo-real/gates/gate-p1-w1-3-full.log) was committed to
# the archive with nothing in CI, tests or docs reading it, while its
# written gate report (gates/gate-w1-3.md) stayed. The rider ignores
# *.log under the run trails (archive and live alike) without a blanket
# repo-wide *.log that would swallow source-adjacent logs elsewhere.
GATE_LOG_PATTERN = "docs/agent-ops/**/*.log"
GATE_LOG_MUST_IGNORE = (
    # The historical offender's exact shape, and the same failure in a live
    # (non-archive) run trail: ``**`` spans zero or more directories, so both
    # depths answer to the one pattern.
    "docs/agent-ops/archive/20261215-p1-make-undo-real/gates/gate-p1-w1-3-full.log",
    "docs/agent-ops/20261226-live-run/gates/gate-full.log",
    "docs/agent-ops/gates/gate-full.log",
)


class TestTheGateLogRider:
    """Issue #288's pattern is present, ignores gate logs, and spares reports."""

    def test_the_gate_log_pattern_is_present(self) -> None:
        assert GATE_LOG_PATTERN in _gitignore_patterns(), (
            f".gitignore lost the #288 gate-log pattern {GATE_LOG_PATTERN!r}"
        )

    @pytest.mark.parametrize("path", GATE_LOG_MUST_IGNORE)
    def test_a_gate_log_path_is_ignored(self, tmp_path: Path, path: str) -> None:
        repo = _scratch_repo(tmp_path)
        probe = _git("check-ignore", "-q", "--", path, cwd=repo)
        assert probe.returncode == 0, (
            f"{path!r} is not ignored by the repo's .gitignore "
            f"(exit {probe.returncode}, stderr: {probe.stderr!r})"
        )

    def test_a_written_gate_report_is_not_swallowed(self, tmp_path: Path) -> None:
        # The over-broad guard: the run trail's *written* evidence (the
        # gate report) must stay trackable — an accidental `docs/agent-ops/**`
        # or `*.log`-adjacent broadening would silently bar it.
        repo = _scratch_repo(tmp_path)
        probe = _git(
            "check-ignore",
            "-q",
            "--",
            "docs/agent-ops/archive/20261215-p1-make-undo-real/gates/gate-w1-3.md",
            cwd=repo,
        )
        assert probe.returncode == 1, (
            "the written gate report (gates/gate-w1-3.md) is ignored — the #288 "
            f"pattern grew over run-trail evidence (exit {probe.returncode})"
        )

    def test_no_log_is_tracked_under_the_run_trails(self) -> None:
        probe = _git("ls-files", "--", "docs/agent-ops", cwd=REPO_ROOT)
        logs = [line for line in probe.stdout.splitlines() if line.endswith(".log")]
        assert not logs, (
            f"gate-log files are tracked under docs/agent-ops: {logs!r} — the #288 "
            "untrack removed the one committed log; these must not return"
        )


# Issue #355: scripts/record_demo.py builds its paa-record-demo/ artifact under
# <repo>/download/ by default, where it is regenerable by re-running the script
# and read by nothing in CI, tests or docs. The rider keeps a default run from
# leaving the artifact as untracked files for `git add -A` to sweep in — the
# failure mode that landed the coverage binary (e000368) and the gate-tool
# state (bcc030c). The pattern is anchored at the root on purpose: a directory
# merely *named* download elsewhere in the tree is source and stays trackable.
DOWNLOAD_PATTERN = "/download/"
DOWNLOAD_MUST_IGNORE = (
    # The script's own artifact, at the two depths it writes to.
    "download/paa-record-demo/record.jsonl",
    "download/paa-record-demo/attested-bundle/manifest.json",
    # The directory is ignored as a whole, not per file name.
    "download/anything-else.txt",
)
DOWNLOAD_MUST_NOT_IGNORE = (
    "src/paa/download/x.py",
    "docs/guides/download/README.md",
)


class TestTheDownloadRider:
    """Issue #355's pattern is present, ignores the demo artifact, spares source."""

    def test_the_download_pattern_is_present(self) -> None:
        assert DOWNLOAD_PATTERN in _gitignore_patterns(), (
            f".gitignore lost the #355 demo-artifact pattern {DOWNLOAD_PATTERN!r}"
        )

    @pytest.mark.parametrize("path", DOWNLOAD_MUST_IGNORE)
    def test_a_download_path_is_ignored(self, tmp_path: Path, path: str) -> None:
        repo = _scratch_repo(tmp_path)
        probe = _git("check-ignore", "-q", "--", path, cwd=repo)
        assert probe.returncode == 0, (
            f"{path!r} is not ignored by the repo's .gitignore "
            f"(exit {probe.returncode}, stderr: {probe.stderr!r})"
        )

    @pytest.mark.parametrize("path", DOWNLOAD_MUST_NOT_IGNORE)
    def test_a_directory_merely_named_download_is_not_swallowed(
        self, tmp_path: Path, path: str
    ) -> None:
        # The over-broad guard: an unanchored ``download/`` would match a
        # directory of that name at any depth. Exactly exit 1 is git's honest
        # not-ignored verdict (R-W1-105, see TestWhatThePatternsDoNotCover).
        repo = _scratch_repo(tmp_path)
        probe = _git("check-ignore", "-q", "--", path, cwd=repo)
        assert probe.returncode == 1, (
            f"{path!r}: expected the not-ignored verdict (exit 1), got exit "
            f"{probe.returncode} — the #355 pattern lost its root anchor"
        )

    def test_nothing_is_tracked_under_download(self) -> None:
        probe = _git("ls-files", "--", "download", cwd=REPO_ROOT)
        assert probe.stdout.strip() == "", (
            f"the demo artifact is tracked: {probe.stdout.strip()!r} — "
            "download/ is regenerable output and must stay out of the index"
        )
