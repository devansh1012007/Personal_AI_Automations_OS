"""The repository policy at the run boundary (issue #110): ``paa record run``
under ``.paa/policy.toml``.

The acceptance line for the wiring: absent policy — the clean run continues;
invalid policy — fail closed with the named error; unsupported capability —
refused by name; authority-ceiling attempts — refused; the policy digest
bound to the run record and the attested bundle; the policy's supported
constraints enforced where the doors exist (harness identity and pinned mode
gating the run, the capture tier, the required checks gating run completion,
the exclusions bounding both manifest captures, the budget clamping the
transcript cap). Everything runs through the front door a human would type,
the ``tests/recorder/test_cli.py`` discipline: isolated ``PAA_HOME``, the
subprocess sandbox, real children, real policy files in a real workspace.

SQLite/PostgreSQL parity (the acceptance list's last line) is explicitly
NOT applicable: the wiring touches no ledger tables — the recorder's
artifacts are files on disk (``record.json``, ``record.jsonl``, the
observe bundle, the attested bundle directory) and the policy binding
rides additive keys inside those files — so the storage schema-parity
lock has nothing to compare; no new events, tables or columns are
journaled by the policy doors.

No ``.paa/policy.toml`` is committed to THIS repository (ADR-0057): every
policy below is a fixture written into a throwaway workspace.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from paa.cli.main import app

runner = CliRunner()

#: The harness identity the tests' commands carry: the basename of the
#: interpreter that runs them, exactly what ``harness_identity`` derives.
HARNESS = Path(sys.executable).name


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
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
    return home


def _policy_toml(
    *,
    identity: str = HARNESS,
    mode: str | None = "ask",
    tier: str = "T1",
    required: str = '"true"',
    exclusions: str = '"dist/"',
    budget: int = 8_388_608,
) -> str:
    """A complete, loadable nine-group policy with the knob under test."""
    mode_line = f'mode = "{mode}"' if mode is not None else ""
    return f"""
policy_version = "paa-repo-policy/1"

[[harness]]
identity = "{identity}"
versions = ["*"]
{mode_line}

[capture]
tier = "{tier}"

[trust]
roots = ["fixture-signer-key-not-a-real-secret"]

[tests]
required = [{required}]

[exclusions]
paths = [{exclusions}]

[approvals]
required = true

[budgets]
max_capture_bytes = {budget}

[retention]
export = "manual"
"""


def _write_policy(ws: Path, text: str) -> Path:
    path = ws / ".paa" / "policy.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _run_record(ws: Path, *extra: str, harness: str = "print('harness spoke')"):
    return runner.invoke(
        app,
        [
            "record", "run",
            "--workspace", str(ws),
            "--timeout-s", "60",
            "--no-attest",
            *extra,
            "--", sys.executable, "-c", harness,
        ],
    )


def _summary(home: Path) -> dict:
    run_dir = next((home / "record").iterdir())
    return json.loads((run_dir / "record.json").read_text(encoding="utf-8"))


def _events(home: Path) -> list[dict]:
    run_dir = next((home / "record").iterdir())
    return [
        json.loads(line)
        for line in (run_dir / "record.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _observe(home: Path) -> dict:
    run_dir = next((home / "record").iterdir())
    return json.loads((run_dir / "observe-bundle.json").read_text(encoding="utf-8"))


class TestDiscovery:
    def test_an_absent_policy_lets_the_clean_run_continue(self, tmp_path: Path) -> None:
        """The acceptance line: no policy file, no policy in force — the run
        proceeds exactly as before, and the record carries no binding."""
        home = Path(__import__("os").environ["PAA_HOME"])
        ws = tmp_path / "ws"
        ws.mkdir()
        result = _run_record(ws)
        assert result.exit_code == 0, result.output
        assert "clean_exit" in result.output
        summary = _summary(home)
        assert "repo_policy" not in summary["policy"]

    def test_a_discovered_policy_governs_the_run(self, tmp_path: Path) -> None:
        """The golden shape: the run's recorded policy carries the binding
        (where the file lived + its canonical digest), the policy_config
        event carries it inside the chain, and the finalise event cites each
        required check's verdict."""
        home = Path(__import__("os").environ["PAA_HOME"])
        ws = tmp_path / "ws"
        ws.mkdir()
        path = _write_policy(ws, _policy_toml())
        result = _run_record(ws)
        assert result.exit_code == 0, result.output

        from paa.ledger.repo_policy import load_repo_policy, repo_policy_digest

        policy = load_repo_policy(path)
        summary = _summary(home)
        assert summary["policy"]["repo_policy"] == {
            "source": str(path.resolve()),
            "digest": repo_policy_digest(policy),
        }
        # The P0.1 choke point covers the extended spec: the digest the
        # summary stamps recomputes over the policy WITH the binding.
        from paa.recorder.record import policy_digest

        assert summary["policy_digest"] == policy_digest(summary["policy"])
        config_event = next(e for e in _events(home) if e["kind"] == "policy_config")
        assert config_event["data"]["repo_policy"] == summary["policy"]["repo_policy"]
        finalised = next(e for e in _events(home) if e["kind"] == "record_finalised")
        checks = finalised["data"]["repo_policy"]["required_checks"]
        assert checks == [
            {
                "command": "true",
                "argv": ["true"],
                "ok": True,
                "executed": "sandbox",
                "exit_code": 0,
            }
        ]

    def test_a_broken_policy_refuses_the_run_fail_closed(
        self, tmp_path: Path
    ) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        _write_policy(ws, "this is not toml")
        result = _run_record(ws)
        assert result.exit_code == 2, result.output
        assert "record refused" in result.output
        assert "invalid TOML" in result.output

    def test_an_unsupported_capability_refuses_the_run_by_name(
        self, tmp_path: Path
    ) -> None:
        """A tier the runtime does not produce is an unsupported capability:
        the run refuses naming the tier and the runtime's own."""
        ws = tmp_path / "ws"
        ws.mkdir()
        _write_policy(ws, _policy_toml(tier="T2"))
        result = _run_record(ws)
        assert result.exit_code == 2, result.output
        assert "unsupported capability in [capture]" in result.output
        assert "T2" in result.output

    def test_an_undeclared_harness_identity_is_refused_by_name(
        self, tmp_path: Path
    ) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        _write_policy(ws, _policy_toml(identity="claude"))
        result = _run_record(ws)
        assert result.exit_code == 2, result.output
        assert "harness identity" in result.output
        assert HARNESS in result.output

    def test_a_mode_conflict_refuses_the_run_by_name(self, tmp_path: Path) -> None:
        """The policy pins 'plan'; the default run resolves to 'ask' — both
        modes are named in the refusal."""
        ws = tmp_path / "ws"
        ws.mkdir()
        _write_policy(ws, _policy_toml(mode="plan"))
        result = _run_record(ws)
        assert result.exit_code == 2, result.output
        assert "pins mode 'plan'" in result.output
        assert "'ask'" in result.output

    def test_a_pinned_mode_admits_the_run_that_uses_it(
        self, tmp_path: Path
    ) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        _write_policy(ws, _policy_toml(mode="plan"))
        result = _run_record(ws, "--mode", "plan")
        assert result.exit_code == 0, result.output

    def test_bypass_mode_is_refused_under_any_policy_in_force(
        self, tmp_path: Path
    ) -> None:
        """[approvals] required=true: a governed run cannot waive its human
        gates with --mode bypass — the ceiling runs both ways."""
        ws = tmp_path / "ws"
        ws.mkdir()
        _write_policy(ws, _policy_toml(mode=None))
        result = _run_record(ws, "--mode", "bypass")
        assert result.exit_code == 2, result.output
        assert "--mode bypass" in result.output

    def test_an_explicitly_selected_missing_policy_refuses(
        self, tmp_path: Path
    ) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        result = _run_record(ws, "--repo-policy", str(ws / ".paa" / "nope.toml"))
        assert result.exit_code == 2, result.output
        assert "no repository policy file" in result.output

    def test_an_explicitly_selected_policy_governs_from_any_path(
        self, tmp_path: Path
    ) -> None:
        home = Path(__import__("os").environ["PAA_HOME"])
        ws = tmp_path / "ws"
        ws.mkdir()
        elsewhere = tmp_path / "elsewhere.toml"
        elsewhere.write_text(_policy_toml(), encoding="utf-8")
        result = _run_record(ws, "--repo-policy", str(elsewhere))
        assert result.exit_code == 0, result.output
        summary = _summary(home)
        assert summary["policy"]["repo_policy"]["source"] == str(elsewhere.resolve())


class TestRequiredChecksGateCompletion:
    def test_a_failing_required_check_gates_the_run(self, tmp_path: Path) -> None:
        """The completion gate: the harness exits zero, the policy's check
        does not, and the run is not clean — the state names it and the
        journal carries the check's tool_call/tool_result pair."""
        home = Path(__import__("os").environ["PAA_HOME"])
        ws = tmp_path / "ws"
        ws.mkdir()
        _write_policy(ws, _policy_toml(required='"false"'))
        result = _run_record(ws)
        assert result.exit_code == 1, result.output
        assert "required_checks_failed" in result.output

        events = _events(home)
        call = next(e for e in events if e["kind"] == "tool_call")
        assert call["data"]["via"] == "repo-policy"
        tool_result = next(e for e in events if e["kind"] == "tool_result")
        assert tool_result["data"]["argv"] == ["false"]
        assert tool_result["data"]["exit_code"] == 1
        finalised = next(e for e in events if e["kind"] == "record_finalised")
        assert finalised["data"]["repo_policy"]["required_checks"][0]["ok"] is False

    def test_the_json_door_carries_the_gated_state(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        _write_policy(ws, _policy_toml(required='"false"'))
        result = _run_record(ws, "--json")
        assert result.exit_code == 1, result.output
        payload = json.loads(result.output[result.output.index("{"):])
        assert payload["state"] == "required_checks_failed"

    def test_a_check_the_boundary_could_not_run_is_not_green(
        self, tmp_path: Path
    ) -> None:
        """A required command that does not exist is a failed check, never
        a skip: fail closed, never 'probably fine'."""
        ws = tmp_path / "ws"
        ws.mkdir()
        _write_policy(ws, _policy_toml(required='"no-such-binary-anywhere"'))
        result = _run_record(ws)
        assert result.exit_code == 1, result.output
        assert "required_checks_failed" in result.output


class TestTheRecordStillVerifies:
    def test_the_record_chain_stays_verifiable_under_a_policy(
        self, tmp_path: Path
    ) -> None:
        """The policy events ride the SAME chain and digest discipline: the
        reviewer's ``paa record verify`` door stays green, and the digest
        recompute covers the extended policy spec."""
        home = Path(__import__("os").environ["PAA_HOME"])
        ws = tmp_path / "ws"
        ws.mkdir()
        _write_policy(ws, _policy_toml())
        result = _run_record(ws)
        assert result.exit_code == 0, result.output

        from paa.recorder.record import verify_record

        run_dir = next((home / "record").iterdir())
        verdict = verify_record(run_dir)
        assert verdict.ok, verdict.problems
        assert verdict.phase == "final"


class TestEvidenceCapture:
    def test_exclusions_bound_both_manifest_captures(self, tmp_path: Path) -> None:
        """The exclusion predicate filters the run's manifest snapshots: a
        file matching the policy's declared pattern never enters the
        observe bundle's manifest, while a kept file does."""
        home = Path(__import__("os").environ["PAA_HOME"])
        ws = tmp_path / "ws"
        ws.mkdir()
        _write_policy(ws, _policy_toml(exclusions='"*.tmp"'))
        harness = (
            "open('keep.txt','w').write('kept'); "
            "open('skip.tmp','w').write('skipped')"
        )
        result = _run_record(ws, harness=harness)
        assert result.exit_code == 0, result.output

        bundle = _observe(home)
        paths = {f["path"] for f in bundle["manifest"]["created"]}
        assert "keep.txt" in paths
        assert "skip.tmp" not in paths
        # after_count counts the whole filtered tree: the kept file plus
        # the policy file itself — the excluded file is not counted.
        assert bundle["manifest"]["after_count"] == 2

    def test_the_budget_clamps_the_transcript_cap(self, tmp_path: Path) -> None:
        """[budgets] max_capture_bytes tighter than --transcript-cap-kb
        wins: the observe bundle's transcript is capped at the policy's
        budget and says it was truncated."""
        home = Path(__import__("os").environ["PAA_HOME"])
        ws = tmp_path / "ws"
        ws.mkdir()
        _write_policy(ws, _policy_toml(budget=4096))
        extra = ("--transcript-cap-kb", "2048")
        result = _run_record(ws, *extra, harness="print('x' * 20000)")
        assert result.exit_code == 0, result.output
        bundle = _observe(home)
        stdout = bundle["transcript"]["stdout"]
        assert stdout["truncated"] is True
        assert stdout["bytes"] >= 20000
        assert len(stdout["text"].encode()) <= 4096


class TestTheAttestedBundle:
    """The digest binding into the signed mandate, and the reviewer's
    ``paa verify --policy`` door over a real recorded run. Needs the attest
    extra (real Ed25519) — the suite skips honestly on a minimal install."""

    @staticmethod
    def _run_with_attest(ws: Path):
        return runner.invoke(
            app,
            [
                "record", "run",
                "--workspace", str(ws),
                "--timeout-s", "60",
                "--", sys.executable, "-c", "print('harness spoke')",
            ],
        )

    def test_the_mandate_carries_the_binding(self, tmp_path: Path) -> None:
        pytest.importorskip(
            "cryptography", reason="the attested bundle needs the attest extra"
        )
        home = Path(__import__("os").environ["PAA_HOME"])
        ws = tmp_path / "ws"
        ws.mkdir()
        path = _write_policy(ws, _policy_toml())

        result = self._run_with_attest(ws)
        assert result.exit_code == 0, result.output
        bundle_dir = next(iter((home / "attest").glob("record-*")))

        from paa.attest.bundle import read_manifest
        from paa.attest.verify import read_section
        from paa.ledger.repo_policy import load_repo_policy, repo_policy_digest

        manifest = read_manifest(bundle_dir / "manifest.json")
        mandate_sha = next(
            s["sha256"] for s in manifest["sections"] if s["name"] == "mandate"
        )
        mandate = read_section(bundle_dir, mandate_sha)
        assert mandate is not None
        assert mandate["repo_policy"] == {
            "source": str(path.resolve()),
            "digest": repo_policy_digest(load_repo_policy(path)),
        }

    def test_verify_with_the_run_policy_pins_the_bundle_green(
        self, tmp_path: Path
    ) -> None:
        """The end-to-end claim: a bundle produced under a policy whose
        trust root IS the run's signer verifies green against that policy —
        digest bound, signer pinned, required check witnessed green."""
        pytest.importorskip(
            "cryptography", reason="the attested bundle needs the attest extra"
        )
        home = Path(__import__("os").environ["PAA_HOME"])
        ws = tmp_path / "ws"
        ws.mkdir()
        # The signer first, so the policy's trust root can BE its public key
        # — the [trust] group enforced at the verifier exactly as --trust.
        from paa.attest.bundle import load_or_generate_key

        key = load_or_generate_key(home / "attest" / "attest-key.json")
        path = _write_policy(
            ws,
            _policy_toml(required='"true"').replace(
                "fixture-signer-key-not-a-real-secret", key.public_b64
            ),
        )
        result = self._run_with_attest(ws)
        assert result.exit_code == 0, result.output
        bundle_dir = next(iter((home / "attest").glob("record-*")))

        from paa.attest.verify import verify_bundle

        verdict = verify_bundle(bundle_dir, policy=path)
        assert verdict.ok, [c.detail for c in verdict.checks]
        policy_check = next(c for c in verdict.checks if c.name == "policy")
        assert policy_check.ok
        key_check = next(c for c in verdict.checks if c.name == "key")
        assert key_check.ok
        assert "trust root" in key_check.detail

    def test_a_policy_changed_between_run_and_verification_is_detected(
        self, tmp_path: Path
    ) -> None:
        """The acceptance line: the policy file changed after the run —
        the digest the mandate carries no longer recomputes, the policy
        check fails by name, and the state is POLICY_REJECTED."""
        pytest.importorskip(
            "cryptography", reason="the attested bundle needs the attest extra"
        )
        home = Path(__import__("os").environ["PAA_HOME"])
        ws = tmp_path / "ws"
        ws.mkdir()
        from paa.attest.bundle import load_or_generate_key

        key = load_or_generate_key(home / "attest" / "attest-key.json")
        path = _write_policy(
            ws,
            _policy_toml(required='"true"').replace(
                "fixture-signer-key-not-a-real-secret", key.public_b64
            ),
        )
        result = self._run_with_attest(ws)
        assert result.exit_code == 0, result.output
        bundle_dir = next(iter((home / "attest").glob("record-*")))

        # The change: a different required command is a different policy.
        path.write_text(
            _policy_toml(required='"false"').replace(
                "fixture-signer-key-not-a-real-secret", key.public_b64
            ),
            encoding="utf-8",
        )

        from paa.attest.verify import STATE_POLICY_REJECTED, verify_bundle

        verdict = verify_bundle(bundle_dir, policy=path)
        assert verdict.ok is False
        policy_check = next(c for c in verdict.checks if c.name == "policy")
        assert policy_check.ok is False
        assert "changed between run and verification" in policy_check.detail
        assert verdict.state == STATE_POLICY_REJECTED


class TestTheChokePointCoversEveryRunDoor:
    """``RecorderCore.record`` is the one choke point all three run doors
    funnel through — the CLI wrap door, the command adapter, the thread
    engine. The CLI loads its policy at the boundary; the adapter and
    engine doors reach the choke point with no loader of their own, so the
    discovery walk-up and the enforcement door live INSIDE ``record`` too:
    a caller that passes no policy is still governed."""

    async def _record(self, ws: Path, **kwargs):
        from paa.recorder.core import RecorderCore
        from paa.sandbox.subprocess_backend import SubprocessSandbox

        home = Path(__import__("os").environ["PAA_HOME"])
        core = RecorderCore(SubprocessSandbox(), home=home)
        return await core.record(
            (sys.executable, "-c", "print('adapter door')"),
            workspace=ws,
            timeout_s=60,
            attest=False,
            **kwargs,
        )

    async def test_a_caller_that_passes_no_policy_is_still_governed(
        self, tmp_path: Path
    ) -> None:
        """The command-adapter call shape: no ``repo_policy`` kwarg, the
        policy discovered from the workspace at the choke point — the
        binding rides the recorded spec exactly as on the CLI door."""
        ws = tmp_path / "ws"
        ws.mkdir()
        path = _write_policy(ws, _policy_toml())
        outcome = await self._record(ws)
        assert outcome.state == "clean_exit"

        from paa.ledger.repo_policy import load_repo_policy, repo_policy_digest

        summary = outcome.record.summary()
        assert summary["policy"]["repo_policy"] == {
            "source": str(path.resolve()),
            "digest": repo_policy_digest(load_repo_policy(path)),
        }

    async def test_a_caller_that_passes_no_policy_is_refused_by_name(
        self, tmp_path: Path
    ) -> None:
        """The same shape under a policy that does not allow this harness:
        the refusal fires at the choke point, before anything is recorded."""
        from paa.core.errors import PaaError
        from paa.ledger.repo_policy import RepoPolicyViolation

        ws = tmp_path / "ws"
        ws.mkdir()
        _write_policy(ws, _policy_toml(identity="claude"))
        with pytest.raises(RepoPolicyViolation) as excinfo:
            await self._record(ws)
        assert "harness identity" in excinfo.value.message
        assert HARNESS in excinfo.value.message
        assert isinstance(excinfo.value, PaaError)

    async def test_the_choke_point_walks_up_to_the_repository_root(
        self, tmp_path: Path
    ) -> None:
        """A workspace nested inside a governed repository discovers the
        policy at the repository root — the same walk-up the CLI door
        applies, inherited from the choke point by every run door."""
        repo = tmp_path / "repo"
        ws = repo / "packages" / "ws"
        ws.mkdir(parents=True)
        path = _write_policy(repo, _policy_toml())
        outcome = await self._record(ws)
        assert outcome.state == "clean_exit"
        summary = outcome.record.summary()
        assert summary["policy"]["repo_policy"]["source"] == str(path.resolve())

    def test_the_cli_door_discovers_the_policy_above_the_workspace(
        self, tmp_path: Path
    ) -> None:
        """The operator pointed ``--workspace`` at a subdirectory: the run
        is still governed by the repository's root policy."""
        home = Path(__import__("os").environ["PAA_HOME"])
        repo = tmp_path / "repo"
        ws = repo / "packages" / "ws"
        ws.mkdir(parents=True)
        path = _write_policy(repo, _policy_toml())
        result = _run_record(ws)
        assert result.exit_code == 0, result.output
        summary = _summary(home)
        assert summary["policy"]["repo_policy"]["source"] == str(path.resolve())
