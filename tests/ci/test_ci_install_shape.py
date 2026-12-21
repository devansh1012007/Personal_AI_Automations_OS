"""The install-shape lock: the gate matrix installs from ``uv.lock``, as raw text.

T-202 (P-003). The house structural-grep discipline
(``tests/ci/test_workflow_shape.py``), pointed at the CI install contract:
the three gate-matrix shapes (minimal / dev / all) must consume the committed
``uv.lock`` through ``uv sync --frozen``, the drift guard (``uv lock --check``)
must exist as a CI step, the uv bootstrap must be pinned the way every other
third-party action here is pinned, and every install site that deliberately
does NOT read the lock must be NAMED in the ci.yml exceptions block — so the
next reader sees the boundary instead of rediscovering it.

On FAIL BEFORE: the conversion the assertions pin did not exist before T-202
— the pre-conversion ci.yml installed ``pip install -e ".${PAA_CI_EXTRAS}"``
(a fresh resolution on every run) and carried no ``uv.lock`` at all, so the
install-shape, drift-guard and exceptions assertions are RED against that
file verbatim (captured in reports/w2-impl/W2-IMPL-02-T-202.md §7 against the
pre-conversion copy /tmp/t202-scratch/ci-pre-conversion.yml). The assertions
that CANNOT fail before their fix are stated honestly below: the lockfile
presence and freshness checks are green the moment ``uv lock`` has been run,
and the two control guards (the audit job's freeze-and-audit text, the
gate-tooling step's pyproject derivation, the ``.venv/bin/python`` gate
commands) are green both before and after BY DESIGN — they are the
regression locks for the parts of the contract T-202 must not disturb.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CI = REPO_ROOT / ".github" / "workflows" / "ci.yml"
LOCK = REPO_ROOT / "uv.lock"

# The one place the three install shapes are decided: the gate matrix's
# extras literals (ci.yml's own vocabulary — "the matrix is over INSTALL
# SHAPES"), and the exact sync command each maps onto.
SHAPES = ("", "[dev]", "[all]")
SYNC_COMMANDS = (
    "retry uv sync --frozen",
    "retry uv sync --frozen --extra dev",
    "retry uv sync --frozen --extra all",
)

# The pinned bootstrap. The digest is the peeled v10.4.2 tag of
# astral-sh/setup-uv; the version is the uv that GENERATED uv.lock — the two
# pins must move in the same commit (see the ci.yml exceptions block).
SETUP_UV_DIGEST = "36300bab3f61b84e19f32b6bd26b7897f3c7e951"
SETUP_UV_VERSION = "0.13.12"

# Every install site the conversion deliberately did NOT touch (ORCH scope
# decision F-005 + named exceptions). The first block is the brief's required
# trio; the rest are the in-file floaters and the composite action.
EXCEPTION_TOKENS = (
    "deploy.yml",
    "eval-integration.yml",
    "Dockerfile",
    "Dockerfile.embed",
    "action.yml",
    "gate tooling",
    "status",
    "coverage",
    "audit",
    "packaging",
)


def _ci_text() -> str:
    return CI.read_text(encoding="utf-8")


def _ci_code_text() -> str:
    """The ci.yml with full-line comments dropped (the test_workflow_shape
    discipline): a discussed contract is inert, a live line is not."""
    lines = [
        ln for ln in _ci_text().splitlines() if not ln.lstrip().startswith("#")
    ]
    return "\n".join(lines)


def _ci_comment_text() -> str:
    """Only the full-line comments — the exceptions block must live in
    prose, where the next reader actually reads."""
    lines = [ln for ln in _ci_text().splitlines() if ln.lstrip().startswith("#")]
    return "\n".join(lines)


def _job_block(text: str, job: str) -> str:
    """A top-level job's text: from its two-space ``<job>:`` key to the next
    two-space key (the next job)."""
    keys = [m for m in re.finditer(r"^  ([a-z-]+):\s*$", text, re.M)]
    starts = {m.group(1): m.start() for m in keys}
    ordered = sorted(starts.items(), key=lambda kv: kv[1])
    for i, (name, start) in enumerate(ordered):
        if name != job:
            continue
        end = ordered[i + 1][1] if i + 1 < len(ordered) else len(text)
        return text[start:end]
    raise AssertionError(f"job {job!r} not found in ci.yml")


def _step_block(text: str, step_name: str) -> str:
    """A job step's text: from its six-space ``- name:`` line to the next
    six-space ``- name:`` (or the first job boundary token)."""
    header = f"- name: {step_name}"
    lines = text.splitlines()
    start = None
    for i, ln in enumerate(lines):
        if ln.strip() == header and ln.startswith("      - name:"):
            start = i
            break
    assert start is not None, f"step {step_name!r} not found in ci.yml"
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if lines[j].startswith("      - name:") or re.match(r"^  [a-z-]+:\s*$", lines[j]):
            end = j
            break
    return "\n".join(lines[start:end])


class TestTheGateMatrixConsumesTheLock:
    def test_the_gate_install_step_consumes_the_lock(self):
        block = _step_block(_ci_text(), "install the package (${{ matrix.install }})")
        assert "uv sync --frozen" in block, (
            "the gate's shared install step must sync from the committed "
            "uv.lock with --frozen (no re-resolution on the runner)"
        )
        for command in SYNC_COMMANDS:
            assert command in block, f"missing sync command for a matrix shape: {command!r}"

    def test_no_pip_installer_in_the_gate_install_step(self):
        block = _step_block(_ci_text(), "install the package (${{ matrix.install }})")
        assert "pip install -e" not in block, (
            "the gate install step must not re-resolve floating ranges at "
            "install time — that is exactly what the lock exists to stop"
        )
        assert "pip install" not in block, "the gate install step must be uv-sync-shaped"

    def test_the_matrix_declares_exactly_the_three_shapes(self):
        code = _ci_code_text()
        assert 'extras: ""' in code, "the minimal shape's empty extras literal"
        assert 'extras: "[dev]"' in code, "the dev shape's extras literal"
        assert 'extras: "[all]"' in code, "the all shape's extras literal"
        for name in ("minimal", "dev", "all"):
            assert re.search(rf"- install: {name}\b", code), f"matrix shape missing: {name}"

    def test_the_gate_still_addresses_the_venv_python(self):
        # Control (green before and after): the conversion must not move the
        # venv or the interpreter the gate commands run through.
        gate = _job_block(_ci_text(), "gate")
        assert ".venv/bin/python -m ruff check src tests" in gate
        assert ".venv/bin/python -m mypy src" in gate
        assert ".venv/bin/python -m pytest tests/" in gate


class TestTheLockDriftGuard:
    def test_uv_lock_check_is_a_ci_step(self):
        code = _ci_code_text()
        assert "run: uv lock --check" in code, (
            "the anti-drift tripwire must be its own CI step: a pyproject edit "
            "without `uv lock` must go red before anything installs"
        )
        gate = _job_block(_ci_code_text(), "gate")
        check = gate.find("uv lock --check")
        install = gate.find("uv sync --frozen")
        assert check != -1 and install != -1, "both steps must live in the gate job"
        assert check < install, "the drift guard must run BEFORE the install it protects"

    def test_setup_uv_is_digest_pinned(self):
        # Repo convention (ci.yml:251 style): every third-party action by
        # 40-hex digest, never a mutable tag.
        code = _ci_code_text()
        match = re.search(r"uses: astral-sh/setup-uv@([0-9a-f]{40})\b", code)
        assert match is not None, "setup-uv must be pinned by digest, like every action here"
        assert match.group(1) == SETUP_UV_DIGEST, (
            f"setup-uv digest moved: {match.group(1)!r} — update SETUP_UV_DIGEST "
            "deliberately, together with the uv version and the lock"
        )

    def test_setup_uv_pins_the_generator_version(self):
        # The runner's uv must be the uv that wrote the lock: lockfile format
        # is uv-version-coupled, so a uv bump and a lock regen are one commit.
        code = _ci_code_text()
        assert f'version: "{SETUP_UV_VERSION}"' in code, (
            "the setup-uv step must pin the uv version that generated uv.lock"
        )

    def test_setup_uv_cache_is_keyed_on_the_lock(self):
        # The cache contract moved with the install contract: uv's cache keys
        # on uv.lock (per matrix leg — three shapes download different sets),
        # while setup-python's pip cache stays for the gate-tooling step.
        block = _step_block(_ci_text(), "set up uv (pinned)")
        assert 'enable-cache: "true"' in block
        assert "cache-dependency-glob: uv.lock" in block
        assert "cache-suffix: ${{ matrix.install }}" in block, (
            "the three matrix legs must not race one shared cache key"
        )

    def test_uv_lock_exists_at_repo_root(self):
        assert LOCK.is_file(), (
            "uv.lock must be committed at the repo root — it is the resolution "
            "the gate installs from and the cache/drift key"
        )
        text = LOCK.read_text(encoding="utf-8")
        assert "requires-python" in text and "revision =" in text, (
            "the committed lock must be a real uv resolution, not a stub"
        )

    def test_local_lock_agrees_with_pyproject(self):
        uv = shutil.which("uv")
        assert uv is not None, (
            "uv must be on PATH for the lock-contract tests — CI installs it "
            "(setup-uv) and the repo documents it as the local setup tool"
        )
        result = subprocess.run(
            [uv, "lock", "--check"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert result.returncode == 0, (
            "uv.lock is STALE relative to pyproject.toml — run `uv lock` and "
            "commit the refreshed resolution with the pyproject edit:\n"
            f"{result.stdout}\n{result.stderr}"
        )


class TestEveryPytestJobCarriesTheBootstrap:
    """W2-FIX-03. The coverage job runs the FULL suite — including this
    file — so T-202's gate-only bootstrap left it red: the drift guard's
    fail-loud PATH check above fired in CI exactly as designed. The fix
    gives every pytest-running job the same digest-pinned bootstrap, and
    these assertions pin that shape here, in the repo, so the NEXT
    pytest-running job that ships without its bootstrap goes red at
    review time instead of in CI."""

    def test_every_job_that_runs_pytest_bootstraps_uv(self):
        # The general form of the fix: enumerate the jobs whose steps run
        # pytest and require the pinned bootstrap in each. Today that is
        # the gate matrix and the coverage job; tomorrow it is whatever
        # pytest-running job this lock has not seen yet.
        text = _ci_text()
        jobs = [m.group(1) for m in re.finditer(r"^  ([a-z-]+):\s*$", text, re.M)]
        assert jobs, "the ci.yml jobs could not be enumerated"
        pytest_jobs = [
            name for name in jobs if ".venv/bin/python -m pytest" in _job_block(text, name)
        ]
        assert "gate" in pytest_jobs and "coverage" in pytest_jobs, (
            f"the pytest-running jobs drifted: {pytest_jobs!r} — this lock "
            "enumerates gate + coverage, so a new shape must extend the list "
            "deliberately rather than inherit the bootstrap silently"
        )
        for name in pytest_jobs:
            bootstrap = _step_block(_job_block(text, name), "set up uv (pinned)")
            assert f"uses: astral-sh/setup-uv@{SETUP_UV_DIGEST}" in bootstrap, (
                f"job {name!r} runs pytest but does not bootstrap uv — the "
                "install-shape drift guard would fail loudly in CI (exactly "
                "the failure W2-FIX-03 repaired for coverage)"
            )
            assert f'version: "{SETUP_UV_VERSION}"' in bootstrap, (
                f"job {name!r}'s uv must be the uv that generated uv.lock — "
                "same generator-version pin the gate carries"
            )

        # The gate and focused TUI regression job also exercise the
        # sandbox's restricted PATH. Keep the PEP 394 alias local to the
        # runner: an unrelated apt feed must not block test execution.
        for name in ("gate", "tui-regression"):
            alias = _step_block(
                _job_block(text, name), "expose /usr/bin/python alias"
            )
            assert "test -x /usr/bin/python3" in alias
            assert "sudo ln -sfnT /usr/bin/python3 /usr/bin/python" in alias
            assert "test -x /usr/bin/python" in alias
            assert "apt-get" not in alias

    def test_the_coverage_bootstraps_cache_key_names_the_job(self):
        # The gate legs suffix their cache keys per matrix shape so the
        # three download sets do not race one key. Coverage is a single
        # leg with NO matrix: its key must name THIS job, never the gate
        # matrix's interpolation — the same race rule, read from the
        # single-leg side.
        block = _step_block(_job_block(_ci_text(), "coverage"), "set up uv (pinned)")
        assert 'enable-cache: "true"' in block
        assert "cache-dependency-glob: uv.lock" in block
        match = re.search(r"^\s+cache-suffix:\s*(\S+)\s*$", block, re.M)
        assert match is not None, "the coverage job's uv cache key must declare its suffix"
        assert match.group(1) == "coverage", (
            "the coverage job's uv cache suffix must name the coverage job "
            "itself — a matrix interpolation there would be a key that "
            "collides with no leg and describes no shape"
        )


class TestTheRecordedExceptions:
    def test_the_exceptions_block_names_every_deferred_install_site(self):
        comments = _ci_comment_text()
        for token in EXCEPTION_TOKENS:
            assert token in comments, (
                f"the ci.yml exceptions block must NAME the deferred install "
                f"site {token!r} — the boundary must be visible where the "
                "install contract lives, not only in the task report"
            )

    def test_the_audit_job_freeze_and_audit_text_is_unchanged(self):
        # Control (green before and after): pip-audit freezes the INSTALLED
        # environment and audits that — its step text is byte-identical by
        # contract (investigation acceptance #3).
        code = _ci_code_text()
        assert ".venv/bin/pip freeze --exclude-editable > audit-requirements.txt" in code
        assert ".venv/bin/pip-audit -r audit-requirements.txt" in code

    def test_the_gate_tooling_step_stays_pyproject_derived(self):
        # Control (green before and after): the ORCH F-005 exception — the
        # gate tooling comes out of pyproject's dev extra via tomllib, NOT
        # from the lock, and this step is why the synced venv keeps its pip.
        code = _ci_code_text()
        assert "tomllib.loads(pathlib.Path('pyproject.toml')" in code, (
            "the gate-tooling step must keep deriving its list from pyproject"
        )
        assert '.venv/bin/python -m pip install -r "$TOOLING_FILE"' in code, (
            "the gate-tooling step installs through the venv's pip — the "
            "pip-seeded venv must survive the uv sync"
        )
