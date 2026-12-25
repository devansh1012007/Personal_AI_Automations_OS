"""The verifier's trusted-policy door (issue #110): ``paa verify --policy``.

The door grades a bundle against an explicit, trusted repository policy
file — never a discovered one — and every refusal is named:

* the digest door: the signed mandate's ``repo_policy.digest`` must be the
  trusted policy's canonical digest, so **a policy changed between run and
  verification is detected** (changed content, or the file living
  somewhere else: the digest is a content-and-origin identity by design);
* the trust-root door: the policy's single approved signer pins the
  embedded key exactly like ``--trust`` (and disagrees with a second pin
  loudly);
* the required-checks door: every ``[tests] required`` command must appear
  as an observed green row — parsing the command string with ``shlex`` is
  the only capability the door adds (no network, no code execution, no
  store: the module's own contract);
* the exclusions door: the ``--workspace`` walk filters the policy's
  declared paths so the comparison is like-for-like with the manifests
  the producer captured.

A refused trusted input (missing file, invalid TOML, unsupported
capability) is a named failed check, fail closed — never a skipped door.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from paa.attest.bundle import build_bundle, load_or_generate_key
from paa.attest.verify import (
    STATE_POLICY_REJECTED,
    verify_bundle,
)
from paa.ledger.repo_policy import repo_policy_binding

pytestmark = pytest.mark.requires_attest


def _git(ws: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=ws, check=True)


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "echo")
    monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
    monkeypatch.setenv("PAA_POLICY__MODE", "AUTO")
    from paa.config import reset_settings_cache

    reset_settings_cache()
    return home


@pytest.fixture()
def key_path(tmp_path: Path) -> Path:
    return tmp_path / "home" / "attest" / "attest-key.json"


def _policy_text(
    *,
    trust_root: str,
    required: str = '"true"',
    exclusions: str = '"*.tmp"',
    tier: str = "T1",
) -> str:
    return f"""
policy_version = "paa-repo-policy/1"

[[harness]]
identity = "claude"
versions = ["*"]
mode = "plan"

[capture]
tier = "{tier}"

[trust]
roots = ["{trust_root}"]

[tests]
required = [{required}]

[exclusions]
paths = [{exclusions}]

[approvals]
required = true

[budgets]
max_capture_bytes = 8388608

[retention]
export = "manual"
"""


def _write_policy(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _observed_row_blob(tmp_path: Path) -> tuple[Path, str]:
    """A flight-record-shaped evidence blob plus its digest — the blob an
    observed command row cites, the same shape the recorder embeds."""
    blob = tmp_path / "flight.jsonl"
    blob.write_text(json.dumps({"schema": "paa-record/1"}) + "\n", encoding="utf-8")
    return blob, hashlib.sha256(blob.read_bytes()).hexdigest()


def _build(
    ws: Path,
    out: Path,
    key_path: Path,
    *,
    repo_policy: dict | None,
    manifest_exclude=None,
    observed_rows: list[dict] | None = None,
    asserted_commands: list[tuple[str, ...]] | None = None,
):
    blob, digest = _observed_row_blob(out.parent)
    return build_bundle(
        out_dir=out,
        workspace=ws,
        goal="ship the feature",
        extra_evidence=[
            ("record", blob, {"kind": "paa-record/1", "run_id": "run-1"})
        ],
        asserted_commands=asserted_commands or (),
        observed_command_rows=(
            observed_rows
            if observed_rows is not None
            else [
                {
                    "command": ["true"],
                    "evidence_sha256": digest,
                    "exit_code": 0,
                }
            ]
        ),
        repo_policy=repo_policy,
        manifest_exclude=manifest_exclude,
        key=load_or_generate_key(key_path),
    )


def _check(result, name: str):
    return next(c for c in result.checks if c.name == name)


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


class TestTheGreenPath:
    def test_a_bundle_produced_under_a_policy_verifies_against_it(
        self, git_ws: Path, tmp_path: Path, key_path: Path
    ) -> None:
        key = load_or_generate_key(key_path)
        policy_path = _write_policy(
            tmp_path / "policy.toml", _policy_text(trust_root=key.public_b64)
        )
        from paa.ledger.repo_policy import load_repo_policy

        policy = load_repo_policy(policy_path)
        out = tmp_path / "bundle"
        _build(git_ws, out, key_path, repo_policy=repo_policy_binding(policy))

        result = verify_bundle(out, policy=policy_path)
        assert result.ok, [c.detail for c in result.checks]
        assert _check(result, "policy").ok
        assert _check(result, "key").ok
        assert "trust root" in _check(result, "key").detail

    def test_a_bundle_without_any_policy_input_verifies_as_before(
        self, git_ws: Path, tmp_path: Path, key_path: Path
    ) -> None:
        """No ``--policy``: the historical verdict is unchanged — no new
        check even appears."""
        out = tmp_path / "bundle"
        _build(git_ws, out, key_path, repo_policy=None)
        result = verify_bundle(out)
        assert result.ok, [c.detail for c in result.checks]
        assert all(c.name != "policy" for c in result.checks)


class TestTheDigestDoor:
    def test_a_policy_changed_between_run_and_verification_is_detected(
        self, git_ws: Path, tmp_path: Path, key_path: Path
    ) -> None:
        key = load_or_generate_key(key_path)
        policy_path = _write_policy(
            tmp_path / "policy.toml", _policy_text(trust_root=key.public_b64)
        )
        from paa.ledger.repo_policy import load_repo_policy

        policy = load_repo_policy(policy_path)
        out = tmp_path / "bundle"
        _build(git_ws, out, key_path, repo_policy=repo_policy_binding(policy))

        # The change: a different required command is a different policy.
        policy_path.write_text(
            _policy_text(trust_root=key.public_b64, required='"false"'),
            encoding="utf-8",
        )

        result = verify_bundle(out, policy=policy_path)
        assert result.ok is False
        policy_check = _check(result, "policy")
        assert "changed between run and verification" in policy_check.detail
        assert result.state == STATE_POLICY_REJECTED

    def test_a_policy_that_moved_is_a_different_policy_by_design(
        self, git_ws: Path, tmp_path: Path, key_path: Path
    ) -> None:
        """The digest covers where the declaration lived: byte-identical
        content at a second path is a *second* policy — the origin half of
        the content-and-origin identity, named as its own refusal."""
        key = load_or_generate_key(key_path)
        first = _write_policy(
            tmp_path / "a" / "policy.toml", _policy_text(trust_root=key.public_b64)
        )
        from paa.ledger.repo_policy import load_repo_policy

        policy = load_repo_policy(first)
        out = tmp_path / "bundle"
        _build(git_ws, out, key_path, repo_policy=repo_policy_binding(policy))
        second = _write_policy(
            tmp_path / "b" / "policy.toml", _policy_text(trust_root=key.public_b64)
        )

        result = verify_bundle(out, policy=second)
        assert result.ok is False
        assert "changed between run and verification" in _check(result, "policy").detail

    def test_a_bundle_that_declares_no_policy_is_refused_by_the_door(
        self, git_ws: Path, tmp_path: Path, key_path: Path
    ) -> None:
        key = load_or_generate_key(key_path)
        policy_path = _write_policy(
            tmp_path / "policy.toml", _policy_text(trust_root=key.public_b64)
        )
        out = tmp_path / "bundle"
        _build(git_ws, out, key_path, repo_policy=None)

        result = verify_bundle(out, policy=policy_path)
        assert result.ok is False
        assert "declares no repository policy" in _check(result, "policy").detail


class TestTheRequiredChecksDoor:
    def _build_under(
        self,
        git_ws: Path,
        tmp_path: Path,
        key_path: Path,
        *,
        required: str,
        rows: list[dict] | None,
    ) -> tuple[Path, Path]:
        key = load_or_generate_key(key_path)
        policy_path = _write_policy(
            tmp_path / "policy.toml",
            _policy_text(trust_root=key.public_b64, required=required),
        )
        from paa.ledger.repo_policy import load_repo_policy

        policy = load_repo_policy(policy_path)
        out = tmp_path / "bundle"
        _build(
            git_ws,
            out,
            key_path,
            repo_policy=repo_policy_binding(policy),
            observed_rows=rows,
        )
        return out, policy_path

    def test_a_required_command_with_no_row_is_refused_by_name(
        self, git_ws: Path, tmp_path: Path, key_path: Path
    ) -> None:
        out, policy_path = self._build_under(
            git_ws, tmp_path, key_path, required='"false"', rows=[]
        )
        result = verify_bundle(out, policy=policy_path)
        assert result.ok is False
        detail = _check(result, "policy").detail
        assert "'false'" in detail
        assert "no observed green row" in detail

    def test_a_red_row_is_not_a_green_row(
        self, git_ws: Path, tmp_path: Path, key_path: Path
    ) -> None:
        _, digest = _observed_row_blob(tmp_path)
        out, policy_path = self._build_under(
            git_ws,
            tmp_path,
            key_path,
            required='"false"',
            rows=[{"command": ["false"], "evidence_sha256": digest, "exit_code": 1}],
        )
        result = verify_bundle(out, policy=policy_path)
        assert result.ok is False
        assert "no observed green row" in _check(result, "policy").detail

    def test_an_asserted_row_does_not_satisfy_a_required_check(
        self, git_ws: Path, tmp_path: Path, key_path: Path
    ) -> None:
        """Only a row the boundary *witnessed* counts — an asserted row is
        the producer's claim, and the policy demands evidence."""
        key = load_or_generate_key(key_path)
        policy_path = _write_policy(
            tmp_path / "policy.toml", _policy_text(trust_root=key.public_b64)
        )
        from paa.ledger.repo_policy import load_repo_policy

        policy = load_repo_policy(policy_path)
        out = tmp_path / "bundle"
        _build(
            git_ws,
            out,
            key_path,
            repo_policy=repo_policy_binding(policy),
            observed_rows=[],
            asserted_commands=[("true",)],
        )
        result = verify_bundle(out, policy=policy_path)
        assert result.ok is False
        assert "no observed green row" in _check(result, "policy").detail


class TestTheTrustedInputItself:
    def test_a_missing_policy_input_is_a_named_failed_check(
        self, git_ws: Path, tmp_path: Path, key_path: Path
    ) -> None:
        out = tmp_path / "bundle"
        _build(git_ws, out, key_path, repo_policy=None)
        result = verify_bundle(out, policy=tmp_path / "absent.toml")
        assert result.ok is False
        assert "no trusted policy file" in _check(result, "policy").detail

    def test_an_invalid_policy_input_is_a_named_failed_check(
        self, git_ws: Path, tmp_path: Path, key_path: Path
    ) -> None:
        policy_path = _write_policy(tmp_path / "policy.toml", "not toml at all")
        out = tmp_path / "bundle"
        _build(git_ws, out, key_path, repo_policy=None)
        result = verify_bundle(out, policy=policy_path)
        assert result.ok is False
        assert "trusted policy file is refused" in _check(result, "policy").detail

    def test_an_unsupported_capability_in_the_input_is_named(
        self, git_ws: Path, tmp_path: Path, key_path: Path
    ) -> None:
        policy_path = _write_policy(
            tmp_path / "policy.toml", _policy_text(trust_root="k", tier="T2")
        )
        out = tmp_path / "bundle"
        _build(git_ws, out, key_path, repo_policy=None)
        result = verify_bundle(out, policy=policy_path)
        assert result.ok is False
        assert "unsupported capability in [capture]" in _check(result, "policy").detail


class TestTheTrustRootDoor:
    def test_a_non_key_trust_root_is_a_failed_pin_never_a_skip(
        self, git_ws: Path, tmp_path: Path, key_path: Path
    ) -> None:
        policy_path = _write_policy(
            tmp_path / "policy.toml",
            _policy_text(trust_root="fixture-signer-key-not-a-real-secret"),
        )
        from paa.ledger.repo_policy import load_repo_policy

        policy = load_repo_policy(policy_path)
        out = tmp_path / "bundle"
        _build(git_ws, out, key_path, repo_policy=repo_policy_binding(policy))

        result = verify_bundle(out, policy=policy_path)
        assert result.ok is False
        assert "not a readable public key" in _check(result, "key").detail

    def test_a_wrong_key_trust_root_fails_the_key_door_by_name(
        self, git_ws: Path, tmp_path: Path, key_path: Path
    ) -> None:
        wrong = "Q" * 64  # base64-shaped, but not the signer
        policy_path = _write_policy(
            tmp_path / "policy.toml", _policy_text(trust_root=wrong)
        )
        from paa.ledger.repo_policy import load_repo_policy

        policy = load_repo_policy(policy_path)
        out = tmp_path / "bundle"
        _build(git_ws, out, key_path, repo_policy=repo_policy_binding(policy))

        result = verify_bundle(out, policy=policy_path)
        assert result.ok is False
        assert "not the policy's trust root" in _check(result, "key").detail

    def test_two_pins_that_disagree_fail_the_door(
        self, git_ws: Path, tmp_path: Path, key_path: Path
    ) -> None:
        """``--trust`` pinning the signer while the policy's root approves
        another is a disagreement, not a coincidence: the door fails naming
        the disagreeing pin even though the --trust pin itself held."""
        key = load_or_generate_key(key_path)
        other_key_path = tmp_path / "other-key.json"
        other = load_or_generate_key(other_key_path)
        policy_path = _write_policy(
            tmp_path / "policy.toml", _policy_text(trust_root=other.public_b64)
        )
        from paa.ledger.repo_policy import load_repo_policy

        policy = load_repo_policy(policy_path)
        out = tmp_path / "bundle"
        _build(git_ws, out, key_path, repo_policy=repo_policy_binding(policy))

        result = verify_bundle(out, trust_key=key.public_b64, policy=policy_path)
        assert result.ok is False
        assert "not the policy's trust root" in _check(result, "key").detail


class TestTheExclusionsDoor:
    def test_the_workspace_walk_applies_the_policy_exclusions(
        self, git_ws: Path, tmp_path: Path, key_path: Path
    ) -> None:
        key = load_or_generate_key(key_path)
        # A file the policy excludes: present in the tree, filtered from
        # both the producer's manifests and the reviewer's walk.
        (git_ws / "skip.tmp").write_text("scratch\n", encoding="utf-8")
        policy_path = _write_policy(
            tmp_path / "policy.toml", _policy_text(trust_root=key.public_b64)
        )
        from paa.ledger.repo_policy import exclusion_matcher, load_repo_policy

        policy = load_repo_policy(policy_path)
        out = tmp_path / "bundle"
        _build(
            git_ws,
            out,
            key_path,
            repo_policy=repo_policy_binding(policy),
            manifest_exclude=exclusion_matcher(policy.exclusions),
        )

        with_policy = verify_bundle(out, policy=policy_path, workspace=git_ws)
        assert _check(with_policy, "workspace").ok, _check(with_policy, "workspace").detail

        without_policy = verify_bundle(out, workspace=git_ws)
        assert _check(without_policy, "workspace").ok is False
        assert "skip.tmp" in _check(without_policy, "workspace").detail


class TestTheCliDoor:
    def test_the_verify_cli_passes_the_policy_flag_through(
        self, git_ws: Path, tmp_path: Path, key_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from typer.testing import CliRunner

        from paa.cli.main import app

        key = load_or_generate_key(key_path)
        policy_path = _write_policy(
            tmp_path / "policy.toml", _policy_text(trust_root=key.public_b64)
        )
        from paa.ledger.repo_policy import load_repo_policy

        policy = load_repo_policy(policy_path)
        out = tmp_path / "bundle"
        _build(git_ws, out, key_path, repo_policy=repo_policy_binding(policy))

        result = CliRunner().invoke(
            app,
            ["verify", str(out), "--policy", str(policy_path), "--json"],
        )
        assert result.exit_code == 0, result.output
        payload = json.loads(result.output[result.output.index("{"):])
        policy_row = next(c for c in payload["checks"] if c["name"] == "policy")
        assert policy_row["ok"] is True
