"""The §6.3 report states on the `paa verify` door: exits 4/5/6, and the
consistency door's INVALID path.

The spec's six unambiguous states (NEW_PRODUCT_SPEC.md §6.3) are a
verifier OUTPUT projected by ``_derive_state`` and mapped to stable,
distinct exit codes by ``EXIT_BY_STATE`` (``src/paa/cli/attest.py``) —
the contract every CI consumer and later wave reads. Until this file,
only 0/1/2/3 had test assertions anywhere: a silent regression of
POLICY_REJECTED→4, INCOMPLETE→5 or UNKNOWN_OUTCOME→6 would have been
invisible. The exit code is asserted through the real door
(``paa verify`` via the CLI runner), never by calling the mapping dict,
because the contract is the process exit code, not the dictionary.

* **exit 4 / POLICY_REJECTED** — a recorded approval ``decision:
  "rejected"`` grades the bundle even though every integrity door holds:
  the format records rejections, never refuses them, and the state is
  the honest grade of what the evidence says.
* **exit 6 / UNKNOWN_OUTCOME** — produced *honestly* here: a real
  ``paa observe`` run whose child writes a file and then dies to
  SIGTERM leaves classification ``{"state": "signalled",
  "workspace_changed": true}`` — the exact tuple the derivation reads.
  No fixture faking is involved on the producer side.
* **exit 5 / INCOMPLETE** — ORCH DECISION A-007 seam. The derivation's
  only trigger is ``diff.manifest.truncated is True``, and the shipped
  builder hardcodes ``truncated: False`` (``src/paa/attest/bundle.py``,
  the diff manifest) — no honest producer can emit INCOMPLETE today.
  The state and its exit code are therefore pinned at the closest
  honest seam: an honestly-built bundle whose diff section is corrected
  to the truncated shape a real producer would have signed, then
  re-signed *with the producer's own key* through the same signing
  helpers the builder uses (chain re-walked, blob index updated). The
  verifier sees a fully intact, self-consistent signed bundle and must
  derive INCOMPLETE from those signed bytes — the derivation and the
  CLI mapping run unmocked on real signed input.
* **the consistency door** — every embedded observe bundle is
  cross-checked against the attested identity (workspace, git head,
  file count). A bundle whose test evidence witnessed a *different*
  workspace fails the door, and the failure grades the whole verdict
  INVALID (exit 1) — "these tests ran against this change" is a checked
  fact, not a claim.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from paa.attest.bundle import (
    Approval,
    build_bundle,
    load_or_generate_key,
    read_manifest,
)
from paa.attest.format import chain_steps, sign_attestation
from paa.attest.verify import read_section, verify_bundle
from paa.cli.main import app
from paa.ledger.events import canonical_json
from paa.observe.bundle import ObserveBundle

pytestmark = pytest.mark.requires_attest

runner = CliRunner()


def _git(ws: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=ws, check=True)


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    monkeypatch.setenv("COLUMNS", "220")
    monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "echo")
    monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
    monkeypatch.setenv("PAA_POLICY__MODE", "AUTO")
    monkeypatch.setenv("PAA_SANDBOX__BACKEND", "subprocess")
    from paa.config import reset_settings_cache

    reset_settings_cache()
    yield home
    reset_settings_cache()


@pytest.fixture()
def git_ws(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "README.md").write_text("hello\n", encoding="utf-8")
    _git(ws, "init", "-q")
    _git(ws, "config", "user.email", "t@example.invalid")
    _git(ws, "config", "user.name", "T")
    _git(ws, "add", "-A")
    _git(ws, "commit", "-qm", "initial")
    (ws / "feature.txt").write_text("the change\n", encoding="utf-8")
    return ws


def _observe_a_fake_test_run(ws: Path, home: Path) -> Path:
    """A real T1 bundle from the real ``paa observe`` door: the scripted
    fake test run the attest suite's round trip uses."""
    harness = "import sys; print('fake tests ran'); sys.exit(0)"
    result = runner.invoke(
        app,
        ["observe", "--workspace", str(ws), "--", sys.executable, "-c", harness],
    )
    assert result.exit_code == 0, result.output
    bundles = list((home / "observe").rglob("bundle.json"))
    assert len(bundles) == 1
    return bundles[0]


def _observe_a_signalled_run(ws: Path, home: Path) -> Path:
    """A real T1 bundle whose child changed the workspace and then died
    to a signal it did not choose — the honest producer of the
    UNKNOWN_OUTCOME tuple. The observe door reports the child's fate
    (exit 1, ``signalled`` on the console) and still writes the bundle:
    the artifact records what happened."""
    harness = (
        "import os, pathlib, signal;"
        "pathlib.Path('side-effect.txt').write_text('unreconciled\\n');"
        "os.kill(os.getpid(), signal.SIGTERM)"
    )
    result = runner.invoke(
        app,
        ["observe", "--workspace", str(ws), "--", sys.executable, "-c", harness],
    )
    # The observe door's exit code is the child's fate: a signalled run
    # is exit 1 with the classification named, bundle written regardless.
    assert result.exit_code == 1, result.output
    assert "signalled" in result.output
    bundles = list((home / "observe").rglob("bundle.json"))
    assert len(bundles) == 1
    return bundles[0]


def _observe_bundle_with_classification(
    ws: Path,
    classification: dict[str, object],
    *,
    run_id: str = "run-arms",
) -> Path:
    """A T1 observe bundle carrying the given classification — the
    producer-side shape the state derivation reads. ``timed_out`` and
    ``resource_killed`` are real ``CrashClass`` vocabulary the observer
    emits (``src/paa/observe/observer.py``), but no fast deterministic
    harness produces them on demand, so the fixture plays the producer
    exactly as the hostile suite's ObserveBundle-direct pattern does:
    the builder embeds the bundle, the verifier and the CLI run unmocked
    on the resulting signed bytes."""
    bundle = ObserveBundle(
        run_id=run_id,
        command=("pytest", "-q"),
        workspace=str(ws),
        child={"exit_code": None},
        classification=classification,
    )
    bundle.finalise()
    path = ws.parent / f"observe-{run_id}" / "bundle.json"
    bundle.write(path)
    return path


def _attest(
    ws: Path,
    home: Path,
    test_bundle: Path,
    *,
    goal: str = "ship the feature",
    approval: str = "cli:operator:approved:looks right",
) -> Path:
    result = runner.invoke(
        app,
        [
            "attest", "build",
            "--workspace", str(ws),
            "--goal", goal,
            "--test-bundle", str(test_bundle),
            "--command", "ruff check src",
            "--approval", approval,
        ],
    )
    assert result.exit_code == 0, result.output
    assert "attested" in result.output
    line = next(ln for ln in result.output.splitlines() if ln.startswith("bundle:"))
    return Path(line.split("bundle:", 1)[1].strip())


def _check(result: object, name: str) -> object:
    return next(c for c in result.checks if c.name == name)


def _blob_path(bundle: Path, digest: str) -> Path:
    return bundle / "blobs" / digest[:2] / digest[2:4] / f"{digest}.bin"


class TestTheExitCodeContract:
    """The three unpinned codes of ``EXIT_BY_STATE``, through the door."""

    def test_a_policy_rejected_bundle_exits_four(
        self, git_ws: Path, home: Path
    ) -> None:
        """A recorded rejection is a definite negative: every integrity
        door holds and the verdict is still POLICY_REJECTED — exit 4."""
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(
            git_ws, home, test_bundle, approval="cli:operator:rejected:vetoed"
        )
        result = runner.invoke(app, ["verify", str(bundle_dir)])
        assert result.exit_code == 4, result.output
        assert "POLICY_REJECTED" in result.output
        # Integrity is intact; the state grades the recorded decision.
        assert "✗" not in result.output
        verdict = verify_bundle(bundle_dir)
        assert verdict.ok, [c.detail for c in verdict.checks]
        assert verdict.state == "POLICY_REJECTED"

    def test_an_unknown_outcome_bundle_exits_six(
        self, git_ws: Path, home: Path
    ) -> None:
        """A run that died to a signal with unreconciled workspace
        effects grades UNKNOWN_OUTCOME — exit 6. The evidence here is a
        real observe bundle from a real signalled child, so the state
        derivation runs on exactly the tuple the observer emits."""
        test_bundle = _observe_a_signalled_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        result = runner.invoke(app, ["verify", str(bundle_dir)])
        assert result.exit_code == 6, result.output
        assert "UNKNOWN_OUTCOME" in result.output
        verdict = verify_bundle(bundle_dir)
        assert verdict.ok, [c.detail for c in verdict.checks]
        assert verdict.state == "UNKNOWN_OUTCOME"

    def test_an_incomplete_bundle_exits_five(
        self, git_ws: Path, home: Path, tmp_path: Path
    ) -> None:
        """A bundle whose signed diff section says the manifest was
        truncated is missing required evidence: INCOMPLETE — exit 5.

        The honest-seam construction (A-007): no shipped producer can
        emit ``truncated: True`` (the builder hardcodes ``False``), so
        this fixture *is* the closest honest producer — it corrects the
        diff section to the truncated shape, re-addresses the blob,
        re-walks the chain and re-signs with the producer's own key via
        the builder's own helpers. The verifier and the CLI run
        unmocked on the resulting signed bundle."""
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        before = verify_bundle(bundle_dir)
        assert before.ok, [c.detail for c in before.checks]
        assert before.state == "VERIFIED_WITH_WARNINGS"  # T1-only baseline

        _resign_with_truncated_diff(bundle_dir, home / "attest" / "attest-key.json")

        verdict = verify_bundle(bundle_dir)
        assert verdict.ok, [c.detail for c in verdict.checks]
        assert verdict.state == "INCOMPLETE"
        result = runner.invoke(app, ["verify", str(bundle_dir)])
        assert result.exit_code == 5, result.output
        assert "INCOMPLETE" in result.output


def _resign_with_truncated_diff(bundle_dir: Path, key_path: Path) -> None:
    """Correct a bundle's diff section to ``manifest.truncated: true``
    and re-sign it with the producer's own key.

    This is the honest seam A-007 pins exit 5 at: the builder ships no
    truncation path (``bundle.py`` hardcodes ``truncated: False``), so
    the fixture plays the producer a real truncation path would have
    been — same sections, same signing helpers, same key — and the
    verifier sees nothing but a self-consistent signed bundle. The
    verifier and the CLI mapping are never touched.
    """
    key = load_or_generate_key(key_path)
    manifest = read_manifest(bundle_dir / "manifest.json")

    # 1. The diff section's payload gains the truncated flag.
    diff_entry = next(s for s in manifest["sections"] if s["name"] == "diff")
    old_digest = str(diff_entry["sha256"])
    section = read_section(bundle_dir, old_digest)
    assert section is not None
    section["manifest"]["truncated"] = True
    payload = canonical_json(section).encode("utf-8")
    new_digest = hashlib.sha256(payload).hexdigest()
    target = _blob_path(bundle_dir, new_digest)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)

    # 2. The signed header points at the corrected blob: sections entry,
    #    blob index entry, re-walked chain.
    diff_entry["sha256"] = new_digest
    index_entry = next(
        b for b in manifest["blobs"] if b["role"] == "section:diff"
    )
    index_entry["sha256"] = new_digest
    index_entry["bytes"] = len(payload)
    sections_declared = [
        (str(s["name"]), str(s["sha256"])) for s in manifest["sections"]
    ]
    steps = chain_steps(sections_declared)
    manifest["chain_root"] = steps[-1]
    manifest["chain"] = steps

    # 3. Re-sign with the producer's own key, over exactly the bytes the
    #    builder signs (the forged-resign pattern the tamper matrix uses).
    claims = manifest["signature"]["claims"]
    signed_header = {
        "schema": manifest["schema"],
        "bundle_id": manifest["bundle_id"],
        "created_at": manifest["created_at"],
        "tool_version": manifest["tool_version"],
        "sections": manifest["sections"],
        "chain_root": manifest["chain_root"],
        "blobs": manifest["blobs"],
        "notes": manifest["notes"],
        "signature_claims": claims,
    }
    signed_bytes = canonical_json(signed_header).encode("utf-8")
    manifest["signature"]["value_b64"] = sign_attestation(
        signed_bytes, key.private_b64, str(claims["algorithm"])
    )
    manifest["signature"]["signed_over"] = hashlib.sha256(signed_bytes).hexdigest()
    (bundle_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
    )


class TestTheStatePrecedenceOrder:
    """The documented precedence of the §6.3 states, pinned pairwise:
    ``INVALID`` outranks everything, then ``POLICY_REJECTED`` (a definite
    negative), then ``UNKNOWN_OUTCOME`` (uncertainty), then
    ``INCOMPLETE`` (a gap). No earlier test combined two signals, so a
    reordering of the three middle branches flipped no existing
    assertion — each pair here is pinned through the real door, with the
    bundle's integrity asserted intact so the state is the precedence's
    verdict, not a hidden ``INVALID``. All three pass today: they pin
    shipped behavior, they change only if the precedence regresses."""

    def test_a_rejected_bundle_that_also_ran_signalled_grades_the_rejection(
        self, git_ws: Path, home: Path
    ) -> None:
        """A signalled run with unreconciled effects, attested under a
        recorded rejection: the definite negative outranks the uncertainty
        — POLICY_REJECTED, exit 4."""
        test_bundle = _observe_a_signalled_run(git_ws, home)
        bundle_dir = _attest(
            git_ws, home, test_bundle, approval="cli:operator:rejected:vetoed"
        )
        verdict = verify_bundle(bundle_dir)
        assert verdict.ok, [c.detail for c in verdict.checks]
        result = runner.invoke(app, ["verify", str(bundle_dir)])
        assert result.exit_code == 4, result.output
        assert "POLICY_REJECTED" in result.output
        assert verdict.state == "POLICY_REJECTED"

    def test_a_rejected_bundle_with_a_truncated_manifest_grades_the_rejection(
        self, git_ws: Path, home: Path
    ) -> None:
        """A recorded rejection on a bundle whose signed diff says the
        manifest was truncated: the rejection outranks the gap —
        POLICY_REJECTED, exit 4, even though the INCOMPLETE trigger also
        fires."""
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(
            git_ws, home, test_bundle, approval="cli:operator:rejected:vetoed"
        )
        _resign_with_truncated_diff(bundle_dir, home / "attest" / "attest-key.json")
        verdict = verify_bundle(bundle_dir)
        assert verdict.ok, [c.detail for c in verdict.checks]
        result = runner.invoke(app, ["verify", str(bundle_dir)])
        assert result.exit_code == 4, result.output
        assert "POLICY_REJECTED" in result.output
        assert verdict.state == "POLICY_REJECTED"

    def test_a_signalled_run_with_a_truncated_manifest_is_still_unknown(
        self, git_ws: Path, home: Path
    ) -> None:
        """A signalled run whose signed diff says the manifest was
        truncated: uncertainty outranks the gap — UNKNOWN_OUTCOME, exit 6,
        even though the INCOMPLETE trigger also fires."""
        test_bundle = _observe_a_signalled_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        _resign_with_truncated_diff(bundle_dir, home / "attest" / "attest-key.json")
        verdict = verify_bundle(bundle_dir)
        assert verdict.ok, [c.detail for c in verdict.checks]
        result = runner.invoke(app, ["verify", str(bundle_dir)])
        assert result.exit_code == 6, result.output
        assert "UNKNOWN_OUTCOME" in result.output
        assert verdict.state == "UNKNOWN_OUTCOME"


class TestTheConsistencyDoor:
    """Evidence bound to the attested identity: a test bundle that
    witnessed a different final tree fails the door, and the failure
    grades the verdict INVALID through the CLI (exit 1)."""

    @pytest.fixture()
    def drifted(self, git_ws: Path, tmp_path: Path, home: Path) -> Path:
        """A bundle whose embedded observe bundle ran in a *different*
        workspace than the one attested: ws1 witnessed the tests, ws2 is
        attested — different path, different git head, different file
        count, so every branch of the cross-check has something to name."""
        ws1 = git_ws
        ws2 = tmp_path / "ws2"
        ws2.mkdir()
        (ws2 / "README.md").write_text("hello\n", encoding="utf-8")
        _git(ws2, "init", "-q")
        _git(ws2, "config", "user.email", "t@example.invalid")
        _git(ws2, "config", "user.name", "T")
        (ws2 / "extra.txt").write_text("ws2 is a different tree\n", encoding="utf-8")
        (ws2 / "another.txt").write_text("ws2 counts differently\n", encoding="utf-8")
        _git(ws2, "add", "-A")
        _git(ws2, "commit", "-qm", "ws2 initial")
        test_bundle = _observe_a_fake_test_run(ws1, home)
        return _attest(ws2, home, test_bundle)

    def test_a_drifted_head_fails_the_consistency_check(self, drifted: Path) -> None:
        result = verify_bundle(drifted)
        assert result.ok is False
        check = _check(result, "consistency")
        assert check.ok is False
        assert "run head" in check.detail
        assert "!= attested head" in check.detail
        # The failure grades the whole verdict: INVALID is the §6.3 state
        # of a bundle whose evidence contradicts its own diff section.
        assert result.state == "INVALID"

    def test_a_drifted_workspace_fails_the_consistency_check(
        self, drifted: Path
    ) -> None:
        result = verify_bundle(drifted)
        assert "the run's workspace is not the attested workspace" in str(
            _check(result, "consistency").detail
        )

    def test_a_drifted_file_count_fails_the_consistency_check(
        self, drifted: Path
    ) -> None:
        result = verify_bundle(drifted)
        detail = str(_check(result, "consistency").detail)
        assert "run saw" in detail
        assert "diff attests" in detail

    def test_a_consistency_failure_is_exit_one_through_the_door(
        self, drifted: Path, home: Path
    ) -> None:
        result = runner.invoke(app, ["verify", str(drifted)])
        assert result.exit_code == 1, result.output
        assert "INVALID" in result.output
        assert "consistency" in result.output


class TestTheUnknownOutcomeArms:
    """Every arm of the UNKNOWN_OUTCOME trigger is a graded state: the
    derivation reads ``classification.state in ("signalled", "timed_out",
    "resource_killed")`` with the workspace changed, and only the
    ``signalled`` arm was driven by an earlier test — dropping either
    other arm from the tuple would have survived the suite. Both arms
    here are real ``CrashClass`` vocabulary played through the producer
    shape (see ``_observe_bundle_with_classification``), built and signed
    honestly, and verified through the door. Both pass today: they pin
    shipped behavior."""

    def _unknown_arm_bundle(
        self, git_ws: Path, home: Path, tmp_path: Path, state: str
    ) -> Path:
        test_bundle = _observe_bundle_with_classification(
            git_ws, {"state": state, "workspace_changed": True}
        )
        out = tmp_path / f"bundle-{state}"
        build_bundle(
            out_dir=out,
            workspace=git_ws,
            goal="ship the feature",
            test_bundles=[test_bundle],
            approvals=[
                Approval(
                    approver_kind="cli",
                    approver_id="operator",
                    decision="approved",
                    recorded_at="2026-11-25T00:00:00+00:00",
                )
            ],
            key=load_or_generate_key(home / "attest" / "attest-key.json"),
        )
        return out

    def test_a_timed_out_run_with_unreconciled_effects_is_unknown(
        self, git_ws: Path, home: Path, tmp_path: Path
    ) -> None:
        """A run the clock killed, leaving workspace effects it could not
        reconcile: UNKNOWN_OUTCOME — exit 6, same grade as a signalled
        run."""
        bundle_dir = self._unknown_arm_bundle(git_ws, home, tmp_path, "timed_out")
        verdict = verify_bundle(bundle_dir)
        assert verdict.ok, [c.detail for c in verdict.checks]
        result = runner.invoke(app, ["verify", str(bundle_dir)])
        assert result.exit_code == 6, result.output
        assert "UNKNOWN_OUTCOME" in result.output
        assert verdict.state == "UNKNOWN_OUTCOME"

    def test_a_resource_killed_run_with_unreconciled_effects_is_unknown(
        self, git_ws: Path, home: Path, tmp_path: Path
    ) -> None:
        """A run the resource guard killed, leaving workspace effects it
        could not reconcile: UNKNOWN_OUTCOME — exit 6, same grade as a
        signalled run."""
        bundle_dir = self._unknown_arm_bundle(
            git_ws, home, tmp_path, "resource_killed"
        )
        verdict = verify_bundle(bundle_dir)
        assert verdict.ok, [c.detail for c in verdict.checks]
        result = runner.invoke(app, ["verify", str(bundle_dir)])
        assert result.exit_code == 6, result.output
        assert "UNKNOWN_OUTCOME" in result.output
        assert verdict.state == "UNKNOWN_OUTCOME"
