"""The composite action's bash refusal gates, executed for real.

T-011 (P1.1 bullets 2 and 5, and the brief's fork-PR requirement: "a unit
proving the trust-missing refusal"). The action's fail-closed posture lives
in three bash gates that run BEFORE anything is installed or verified:
empty trust material, a missing bundle, and an unrecognized ``paa_pin``
shape must each be a named refusal with a non-zero exit. On a fork pull
request the trust gate IS the security posture, so a test that only
grep-shaped it would prove nothing.

These tests therefore EXTRACT each gate's literal ``run: |`` block from
``action.yml`` (anchored on the step's name, structural -- the repo pins no
yaml library, pyproject.toml carries none) and EXECUTE it under ``bash``
with a minimal environment and ``$GITHUB_STEP_SUMMARY``/``$GITHUB_ENV``
pointed at temporary files, the way the runner would. Refusing branches are
driven on the empty-input shape every gate refuses; the trust gate's
positive path is pinned structurally (its ``if:`` guard), because the
extracted block is the refusal branch by construction.

On FAIL BEFORE: the composite action is a NEW file (T-011 built it; before
it, ``.github/actions/`` did not exist -- ``git show
HEAD:.github/actions/paa-verify/action.yml`` is empty), so there is no
prior implementation for a literal fail-before run and this module states
that plainly. The pins instead hard-code the named refusals, so a gate that
stops refusing, loses its named reason, or stops writing its summary line
fails the lock. The one regression demonstrable against history -- the old
commented template's unpinned install and ``workflow_dispatch``-only shape
-- is pinned by ``test_workflow_shape.TestTheInterfaceDoc`` (HEAD-state
evidence quoted in the task report).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests.ci.test_workflow_shape import ACTION

DIGEST = "a" * 40


def _step_run_block(action_text: str, step_name: str) -> str:
    """One step's literal ``run: |`` block, extracted structurally.

    Anchored on the step's exact ``- name:`` line (a rename fails the anchor
    loudly rather than silently testing a different step). The block is every
    following line indented deeper than the ``run:`` line itself.
    """
    lines = action_text.splitlines()
    anchors = [i for i, ln in enumerate(lines) if ln.strip() == f"- name: {step_name}"]
    assert len(anchors) == 1, f"step {step_name!r} must appear exactly once"
    start = anchors[0]
    run_idx = None
    for i in range(start, len(lines)):
        if lines[i].strip() == "run: |":
            run_idx = i
            break
    assert run_idx is not None, f"step {step_name!r} must carry a literal run block"
    indent = len(lines[run_idx]) - len(lines[run_idx].lstrip())
    block: list[str] = []
    for line in lines[run_idx + 1:]:
        if line.strip() and (len(line) - len(line.lstrip()) <= indent):
            break
        block.append(line[indent + 2:] if len(line) > indent + 2 else "")
    text = "\n".join(block)
    assert "${{ inputs." not in text and "${{ secrets." not in text, (
        "a gate block must read its inputs from env, never interpolate them "
        "(the injection-safe shape the action pins)"
    )
    return text + "\n"


def _run_gate(
    step_name: str, tmp_path: Path, **extra_env: str
) -> subprocess.CompletedProcess[str]:
    """Extract one gate's run block and execute it the way the runner would."""
    summary = tmp_path / "step-summary.md"
    github_env = tmp_path / "github-env.txt"
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(tmp_path),
        "GITHUB_STEP_SUMMARY": str(summary),
        "GITHUB_ENV": str(github_env),
        **extra_env,
    }
    action_text = ACTION.read_text(encoding="utf-8")
    script = tmp_path / "gate.sh"
    script.write_text(_step_run_block(action_text, step_name), encoding="utf-8")
    proc = subprocess.run(
        ["bash", str(script)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    proc.summary_text = summary.read_text(encoding="utf-8") if summary.exists() else ""
    proc.github_env_text = github_env.read_text(encoding="utf-8") if github_env.exists() else ""
    return proc


class TestTheTrustMaterialRefusal:
    """The fork-PR posture: empty trust material is a red step, never a skip."""

    STEP = "refuse to run without trust material (fail closed)"

    def test_the_refusal_step_is_gated_on_the_empty_trust_input(self):
        # The composite semantics the fork-PR refusal rides on: the step's
        # own ``if:`` fires ONLY when the trust input is empty -- with trust
        # material present the step is skipped, so the unconditional exit 1
        # in its run block (asserted by the executed runs below) cannot
        # false-red an honest run. The condition names the action input the
        # workflow wires the documented secret into.
        lines = ACTION.read_text(encoding="utf-8").splitlines()
        start = lines.index(f"    - name: {self.STEP}")
        guarded = [ln.strip() for ln in lines[start:] if ln.strip().startswith("if:")]
        assert guarded, "the trust gate must carry its own if: condition"
        assert guarded[0] == "if: ${{ inputs.signer_public_key_b64 == '' }}"

    def test_empty_trust_refuses_naming_the_missing_material(self, tmp_path):
        # The exact fork-PR shape: the secret resolves to "" (GitHub's fork
        # model withholds secrets from pull_request runs), the step fires,
        # and the gate refuses instead of verifying self-asserted.
        proc = _run_gate(self.STEP, tmp_path, PAA_TRUST="")
        assert proc.returncode == 1
        assert "trust material unavailable" in proc.stdout
        assert "ATTEST_SIGNER_PUBLIC_KEY_B64" in proc.stdout
        assert "rather than verify self-asserted" in proc.stdout

    def test_the_refusal_also_names_itself_in_the_step_summary(self, tmp_path):
        proc = _run_gate(self.STEP, tmp_path)
        assert proc.returncode == 1
        assert "**paa-verify**: refused: trust material unavailable" in proc.summary_text


class TestTheMissingBundleRefusal:
    STEP = "refuse a missing bundle (fail closed)"

    def test_an_empty_bundle_path_refuses(self, tmp_path):
        proc = _run_gate(self.STEP, tmp_path, PAA_BUNDLE="")
        assert proc.returncode == 1
        assert "no bundle path was provided" in proc.stdout

    def test_a_nonexistent_bundle_path_refuses_by_name(self, tmp_path):
        proc = _run_gate(self.STEP, tmp_path, PAA_BUNDLE=str(tmp_path / "absent"))
        assert proc.returncode == 1
        assert "bundle path does not exist" in proc.stdout
        assert "a missing bundle is a red step, never a green one" in proc.stdout

    def test_a_file_where_a_bundle_directory_is_expected_refuses(self, tmp_path):
        not_a_dir = tmp_path / "bundle.zip"
        not_a_dir.write_text("not a bundle", encoding="utf-8")
        proc = _run_gate(self.STEP, tmp_path, PAA_BUNDLE=str(not_a_dir))
        assert proc.returncode == 1
        assert "bundle path does not exist" in proc.stdout

    def test_an_existing_bundle_directory_passes_the_gate(self, tmp_path):
        proc = _run_gate(self.STEP, tmp_path, PAA_BUNDLE=str(tmp_path))
        assert proc.returncode == 0, proc.stdout


class TestThePaaPinShapeGate:
    """P1.1 bullet 1: only a tag or a digest is an installable pin."""

    STEP = "resolve the pinned paa install (refuse unrecognized pins)"

    def test_a_tagged_release_is_accepted_and_exported(self, tmp_path):
        proc = _run_gate(self.STEP, tmp_path, PAA_PIN="v4.2.0")
        assert proc.returncode == 0, proc.stdout
        assert "PIN_REF=v4.2.0" in proc.github_env_text

    def test_a_full_commit_digest_is_accepted_and_exported(self, tmp_path):
        proc = _run_gate(self.STEP, tmp_path, PAA_PIN=DIGEST)
        assert proc.returncode == 0, proc.stdout
        assert f"PIN_REF={DIGEST}" in proc.github_env_text

    def test_the_mutable_ref_main_refuses_by_name(self, tmp_path):
        proc = _run_gate(self.STEP, tmp_path, PAA_PIN="main")
        assert proc.returncode == 1
        assert "neither a tagged release" in proc.stdout
        assert "'main'" in proc.stdout

    def test_a_short_sha_prefix_refuses(self, tmp_path):
        proc = _run_gate(self.STEP, tmp_path, PAA_PIN="a" * 7)
        assert proc.returncode == 1
        assert "neither a tagged release" in proc.stdout

    def test_a_shell_metacharacter_pin_refuses_not_executes(self, tmp_path):
        # The pin rides GITHUB_ENV into the install step; a hostile pin must
        # be refused at this gate, never passed through or run.
        proc = _run_gate(self.STEP, tmp_path, PAA_PIN="v1.0.0; curl evil.example")
        assert proc.returncode == 1
        assert "neither a tagged release" in proc.stdout
        assert "PIN_REF" not in proc.github_env_text


@pytest.mark.parametrize(
    "step",
    [
        "refuse to run without trust material (fail closed)",
        "refuse a missing bundle (fail closed)",
        "resolve the pinned paa install (refuse unrecognized pins)",
    ],
)
def test_every_refusal_gate_writes_its_named_summary_line(step, tmp_path):
    """P1.1 bullet 5: a refused gate leaves the reason in the job summary.

    Each gate's refusal branch ends with ``exit 1`` after writing the named
    line to ``$GITHUB_STEP_SUMMARY`` -- executed here on the empty-input
    shape every one of them refuses.
    """
    proc = _run_gate(step, tmp_path)
    assert proc.returncode == 1, f"{step} must refuse the empty-input shape"
    assert "refused" in proc.stdout
    assert "paa-verify" in proc.summary_text
