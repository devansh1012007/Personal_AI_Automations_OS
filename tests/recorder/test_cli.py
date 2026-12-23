"""``paa record`` as commands (C7.3): exit codes, artifacts, refusals.

The throwaway-home discipline the observe and pipeline CLI suites use:
an isolated ``PAA_HOME``, the subprocess sandbox, real children — the
spec's done-when driven through the front door a human would type, not
only the core's Python API.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from paa.cli.main import app
from paa.sandbox.base import RESERVED_CHILD_ENV

runner = CliRunner()

#: §6.2's eleven labels, verbatim, in spec order — the tail's contract.
_REPORT_LABELS: tuple[str, ...] = (
    "Outcome and run ID",
    "Repository and final commit/diff identity",
    "Mandate basis and requester assurance",
    "Policy profile/version",
    "Harness name/version and sandbox backend/level",
    "Capture tier and mediation coverage",
    "Changes detected",
    "Commands/tests and exact exit statuses",
    "Approvals and policy denials",
    "Unknown/missing evidence",
    "Bundle location, digest and signer/trust status",
)


def _numbered_lines(output: str) -> list[tuple[str, str]]:
    """The ``N. <label>:`` lines the §6.2 block emits, in printed order.

    The label itself never carries a colon, so ``[^:]+`` captures exactly
    the label even when a long value wraps beneath it (rich wraps at the
    console width; the wrap never lands inside a short label).
    """
    return re.findall(r"^(\d+)\. ([^:]+): ", output, re.MULTILINE)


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


class TestRecordRun:
    def test_the_spec_front_door_produces_the_full_artifact_set(
        self, tmp_path: Path
    ) -> None:
        """``paa record run -- <cmd>``: record, observe bundle, attested bundle."""
        # The full set includes the ATTESTED bundle, and that needs real
        # Ed25519 (the paa[attest] extra): on a minimal install the run
        # records and observes but cannot attest, so the artifact set is
        # honestly incomplete — skip rather than count a bundle that cannot
        # exist there.
        pytest.importorskip(
            "cryptography", reason="the attested bundle needs the attest extra"
        )
        ws = tmp_path / "ws"
        ws.mkdir()
        harness = (
            "import pathlib; "
            "pathlib.Path('solo.txt').write_text('harness hands'); "
            "print('harness spoke')"
        )
        result = runner.invoke(
            app,
            [
                "record", "run",
                "--workspace", str(ws),
                "--timeout-s", "60",
                "--env", "PAA_SANDBOX__BACKEND=subprocess",
                "--", sys.executable, "-c", harness,
            ],
        )
        assert result.exit_code == 0, result.output
        assert "clean_exit" in result.output

        home = Path(__import__("os").environ["PAA_HOME"])
        record_dirs = list((home / "record").iterdir())
        assert len(record_dirs) == 1
        run_dir = record_dirs[0]
        assert (run_dir / "record.jsonl").exists()
        assert (run_dir / "observe-bundle.json").exists()
        # The attested bundle is cited in the run's output and exists.
        attest_dirs = list((home / "attest").glob("record-*"))
        assert len(attest_dirs) == 1

    def test_a_crashed_harness_exits_one_and_still_records(
        self, tmp_path: Path
    ) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        result = runner.invoke(
            app,
            [
                "record", "run",
                "--workspace", str(ws),
                "--timeout-s", "60",
                "--", sys.executable, "-c",
                "import os, signal; os.kill(os.getpid(), signal.SIGKILL)",
            ],
        )
        assert result.exit_code == 1
        assert "signalled" in result.output

    def test_the_json_door_names_every_artifact(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        result = runner.invoke(
            app,
            [
                "record", "run", "--json",
                "--workspace", str(ws),
                "--timeout-s", "60",
                "--no-attest",
                "--", sys.executable, "-c", "print('x')",
            ],
        )
        assert result.exit_code == 0, result.output
        # The sandbox's own logs ride stderr (CliRunner mixes it in), so
        # the payload is read from its opening brace — the observe CLI
        # suite's own discipline.
        payload = json.loads(result.output[result.output.index("{"):])
        assert payload["state"] == "clean_exit"
        assert payload["attest_bundle"] is None
        assert payload["run_dir"].endswith(payload["run_id"])

    def test_the_record_tail_shows_the_eleven_items_in_order(
        self, tmp_path: Path
    ) -> None:
        """The §6.2 block replaces the dim path lines: eleven labelled
        lines in the spec's order under the coloured state headline."""
        ws = tmp_path / "ws"
        ws.mkdir()
        result = runner.invoke(
            app,
            [
                "record", "run",
                "--workspace", str(ws),
                "--timeout-s", "60",
                "--no-attest",
                "--", sys.executable, "-c", "print('harness spoke')",
            ],
        )
        assert result.exit_code == 0, result.output
        # The coloured state headline survives above the block.
        assert "clean_exit" in result.output
        numbered = _numbered_lines(result.output)
        assert [int(num) for num, _ in numbered] == list(range(1, 12)), result.output
        assert [label for _, label in numbered] == list(_REPORT_LABELS), result.output
        # Item 1 names the run id — the fact the JSON door had and the
        # human tail lacked before the block existed.
        home = Path(os.environ["PAA_HOME"])
        run_dirs = list((home / "record").iterdir())
        assert len(run_dirs) == 1
        assert re.search(
            r"^1\. Outcome and run ID: clean_exit · run [0-9a-f]{32}$",
            result.output,
            re.MULTILINE,
        ), result.output
        # Item 11 carries the locations the old dim lines held (same
        # facts, now inside the block) and the honest trust statement.
        # Rich wraps a long item line at the console width, so the
        # location assertions compare against the whitespace-collapsed
        # output (word-wrap never splits a path token, only joins it).
        compact = " ".join(result.output.split())
        assert f"record {run_dirs[0]}" in compact
        assert f"observe bundle {run_dirs[0] / 'observe-bundle.json'}" in compact
        assert "attested bundle: none (--no-attest)" in compact
        assert "trust self-asserted" in compact
        # The old dim path lines are gone — their facts moved into the
        # block, which renders ``observe bundle <path>`` without a colon.
        assert "observe bundle:" not in result.output

    def test_the_json_door_still_carries_the_run_contract(
        self, tmp_path: Path
    ) -> None:
        """The --json door is the run's machine contract, not the reviewer
        report: its exact key set is pinned against drift (the report
        layer must never grow it silently)."""
        ws = tmp_path / "ws"
        ws.mkdir()
        result = runner.invoke(
            app,
            [
                "record", "run", "--json",
                "--workspace", str(ws),
                "--timeout-s", "60",
                "--no-attest",
                "--", sys.executable, "-c", "print('x')",
            ],
        )
        assert result.exit_code == 0, result.output
        payload = json.loads(result.output[result.output.index("{"):])
        assert set(payload) == {
            "run_id",
            "run_dir",
            "state",
            "exit_code",
            "events",
            "observe_bundle",
            "attest_bundle",
            "attest_error",
        }

    def test_a_bad_mode_is_refused_before_anything_runs(
        self, tmp_path: Path
    ) -> None:
        result = runner.invoke(
            app,
            ["record", "run", "--mode", "yolo", "--", "true"],
        )
        assert result.exit_code == 2
        assert "yolo" in result.output

    def test_a_bad_env_spec_is_refused(self, tmp_path: Path) -> None:
        result = runner.invoke(
            app,
            ["record", "run", "--env", "NO_EQUALS_SIGN", "--", "true"],
        )
        assert result.exit_code == 2

    @pytest.mark.parametrize(
        "assignment",
        [
            # The five assignments the observe door's parity test pins,
            # byte-for-byte (tests/observe/test_cli.py:120-129), plus this
            # task's two hostile additions.
            "PATH=/tmp/attacker",
            "path=/tmp/attacker",
            "LD_PRELOAD=/tmp/evil.so",
            "HOME=/tmp/attacker",
            "PYTHONPATH=/tmp/attacker",
            "TMP=/tmp/attacker",
            "DYLD_INSERT_LIBRARIES=/tmp/evil.so",
            # Every remaining canonical reserved name, derived from the
            # imported set so a RESERVED_CHILD_ENV change trips the record
            # door's test and the observe door's test simultaneously.
            *[
                f"{name}=/tmp/attacker"
                for name in sorted(
                    RESERVED_CHILD_ENV
                    - {
                        "PATH",
                        "HOME",
                        "LD_PRELOAD",
                        "PYTHONPATH",
                        "TMP",
                        "DYLD_INSERT_LIBRARIES",
                        "PAA_RECURSION_DEPTH",
                    }
                )
            ],
        ],
    )
    def test_reserved_child_env_keys_are_refused(self, assignment: str) -> None:
        """`--env` may add variables, never undo the sandbox's sanitisation."""
        result = runner.invoke(
            app,
            ["record", "run", "--env", assignment, "--", "true"],
        )
        assert result.exit_code == 2
        assert "reserved child key" in result.output

    def test_a_mixed_case_reserved_key_is_refused(self) -> None:
        """The reserved-set check folds case, exactly like the observe door."""
        result = runner.invoke(
            app,
            ["record", "run", "--env", "PaTh=/tmp/attacker", "--", "true"],
        )
        assert result.exit_code == 2
        assert "reserved child key" in result.output

    def test_an_empty_env_key_is_refused(self) -> None:
        """`=value` has no key at all: the same malformed-KEY=VAL refusal."""
        result = runner.invoke(
            app,
            ["record", "run", "--env", "=value", "--", "true"],
        )
        assert result.exit_code == 2
        assert "KEY=VAL" in result.output

    def test_the_reserved_key_refusal_prints_the_key_never_the_value(self) -> None:
        """Secret-safe refusals: the offending key's name, never its value."""
        result = runner.invoke(
            app,
            ["record", "run", "--env", "PATH=/tmp/attacker", "--", "true"],
        )
        assert result.exit_code == 2
        assert "'PATH'" in result.output
        assert "/tmp/attacker" not in result.output

    def test_a_reserved_key_is_refused_among_benign_items(self) -> None:
        """Multi-item --env (TREV P1-2): the loop must judge EVERY item in
        order — a benign item before the reserved one must not shadow the
        refusal (a check-only-the-first-item regression passes FOO=bar and
        silently accepts PATH)."""
        result = runner.invoke(
            app,
            [
                "record", "run",
                "--env", "FOO=bar", "--env", "PATH=/tmp/attacker",
                "--", "true",
            ],
        )
        assert result.exit_code == 2
        assert "reserved child key" in result.output

    def test_an_early_malformed_item_wins_the_refusal_order(self) -> None:
        """Multi-item --env order semantics (TREV P1-2): items are judged in
        --env order and the FIRST offending item decides the refusal — the
        early malformed spec wins over the later reserved key, so a
        check-only-the-last-item regression would report the reserved
        wording instead and fail this pin."""
        result = runner.invoke(
            app,
            [
                "record", "run",
                "--env", "NO_EQUALS_SIGN", "--env", "PATH=/tmp/attacker",
                "--", "true",
            ],
        )
        assert result.exit_code == 2
        assert "KEY=VAL" in result.output
        assert "reserved child key" not in result.output

    def test_a_whitespace_padded_key_passes_like_observe(self, tmp_path: Path) -> None:
        """Parity, no stricter: observe passes ' PATH=…' through with a
        leading-space key name (' PATH'.upper() != 'PATH'), so the record
        door must too — the doors stay identical on every reserved-key
        shape (the one documented divergence is the empty-key ``=value``
        shape, where record keeps the malformed-KEY=VAL wording; see the
        record.py comment)."""
        ws = tmp_path / "ws"
        ws.mkdir()
        result = runner.invoke(
            app,
            [
                "record", "run", "--json",
                "--workspace", str(ws),
                "--timeout-s", "60",
                "--no-attest",
                "--env", " PATH=/tmp/attacker",
                "--", sys.executable, "-c", "pass",
            ],
        )
        assert result.exit_code == 0, result.output

    def test_an_ordinary_env_key_still_passes(self, tmp_path: Path) -> None:
        """The refusal must not over-refuse: ordinary names run as before."""
        ws = tmp_path / "ws"
        ws.mkdir()
        result = runner.invoke(
            app,
            [
                "record", "run", "--json",
                "--workspace", str(ws),
                "--timeout-s", "60",
                "--no-attest",
                "--env", "PAA_FOO=bar",
                "--", sys.executable, "-c", "pass",
            ],
        )
        assert result.exit_code == 0, result.output


class TestSpawnRefusalGuidance:
    """The issue #133 repro at the front door.

    A harness name that resolves on the host PATH but not the sandbox
    child's deliberately minimal PATH must refuse with the full guidance —
    the command, the PATH restriction, the absolute-path fix — not the old
    dead-end one-liner, and never the argv past the command name.
    """

    @staticmethod
    def _fake_harness(tmp_path: Path) -> Path:
        """A harness that exists on the host filesystem only.

        Its directory is prepended to the *host* PATH by the test — the
        issue's exact shape: the name resolves in the operator's shell and
        is invisible to the child's minimal PATH, so the child dies at the
        exec before the shebang ever runs.
        """
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        harness = bin_dir / "fake-harness-t133"
        harness.write_text("#!/bin/sh\necho fake-harness-t133 spoke\n", encoding="utf-8")
        harness.chmod(0o755)
        return harness

    def test_a_bare_name_off_the_child_path_refuses_with_guidance(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        harness = self._fake_harness(tmp_path)
        monkeypatch.setenv("PATH", f"{harness.parent}{os.pathsep}{os.environ['PATH']}")
        result = runner.invoke(
            app,
            [
                "record", "run",
                "--workspace", str(ws),
                "--no-attest",
                "--", "fake-harness-t133", "T133-SECRET-ARGUMENT",
            ],
        )
        assert result.exit_code == 2, result.output
        assert "record refused" in result.output
        # What happened, why, next action — all three in the one line the
        # door prints (it renders the message only; the details never show).
        assert "fake-harness-t133" in result.output
        assert "deliberately minimal" in result.output
        assert "absolute path" in result.output
        # Secret safety: the argv past the command name never rides the
        # refusal (it may carry a secret meant only for the harness).
        assert "T133-SECRET-ARGUMENT" not in result.output

    def test_the_suggested_absolute_path_actually_runs(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The control that keeps the advice honest: what the message says
        to do works — the same harness by absolute path records cleanly."""
        ws = tmp_path / "ws"
        ws.mkdir()
        harness = self._fake_harness(tmp_path)
        monkeypatch.setenv("PATH", f"{harness.parent}{os.pathsep}{os.environ['PATH']}")
        result = runner.invoke(
            app,
            [
                "record", "run",
                "--workspace", str(ws),
                "--timeout-s", "60",
                "--no-attest",
                "--", str(harness),
            ],
        )
        assert result.exit_code == 0, result.output
        assert "clean_exit" in result.output

    def test_a_hostile_command_name_is_rendered_as_text(
        self, tmp_path: Path
    ) -> None:
        """The name is operator-supplied text, and the record door escapes
        the refusal's message: a hostile spelling cannot speak rich's
        markup language — its brackets survive to the console instead of
        being eaten as tags."""
        ws = tmp_path / "ws"
        ws.mkdir()
        result = runner.invoke(
            app,
            [
                "record", "run",
                "--workspace", str(ws),
                "--no-attest",
                "--", "fake[red]notmarkup-t133",
            ],
        )
        assert result.exit_code == 2
        assert "record refused" in result.output
        assert "fake[red]notmarkup-t133" in result.output


class TestRecordVerify:
    def _run(self, tmp_path: Path) -> Path:
        ws = tmp_path / "ws"
        ws.mkdir()
        result = runner.invoke(
            app,
            [
                "record", "run", "--json",
                "--workspace", str(ws),
                "--timeout-s", "60",
                "--no-attest",
                "--", sys.executable, "-c", "print('x')",
            ],
        )
        assert result.exit_code == 0, result.output
        return Path(json.loads(result.output[result.output.index("{"):])["run_dir"])

    def test_a_sound_record_verifies_green(self, tmp_path: Path) -> None:
        run_dir = self._run(tmp_path)
        result = runner.invoke(app, ["record", "verify", str(run_dir)])
        assert result.exit_code == 0, result.output
        assert "final" in result.output

    def test_a_tampered_record_verifies_red(self, tmp_path: Path) -> None:
        run_dir = self._run(tmp_path)
        lines = (run_dir / "record.jsonl").read_text().splitlines()
        event = json.loads(lines[1])
        event["data"]["mode"] = "bypass"
        lines[1] = json.dumps(event, separators=(",", ":"), sort_keys=True)
        (run_dir / "record.jsonl").write_text("\n".join(lines) + "\n")
        result = runner.invoke(app, ["record", "verify", str(run_dir)])
        assert result.exit_code == 1
        assert "digest" in result.output

    def test_the_json_door_reports_the_histogram(self, tmp_path: Path) -> None:
        run_dir = self._run(tmp_path)
        result = runner.invoke(app, ["record", "verify", "--json", str(run_dir)])
        assert result.exit_code == 0
        payload = json.loads(result.output[result.output.index("{"):])
        assert payload["ok"] is True
        assert payload["histogram"]["run_started"] == 1
        assert payload["histogram"]["record_finalised"] == 1


class TestRecordProxy:
    def test_a_missing_run_dir_is_refused_cleanly(self, tmp_path: Path) -> None:
        result = runner.invoke(
            app,
            ["record", "proxy", "--run-dir", str(tmp_path / "nowhere")],
        )
        assert result.exit_code == 2


class TestRecordRunUnattended:
    """P2-1 through the front door: ``--unattended`` refuses the degrade.

    The fixture pins ``PAA_SANDBOX__BACKEND=subprocess`` (an explicit
    choice, never refused); these tests drop that pin so the backend is
    ``auto`` — which, with no container backend on the host, lands on
    subprocess and is exactly the silent degrade the flag refuses.
    """

    @staticmethod
    def _no_container_backends(monkeypatch: pytest.MonkeyPatch) -> None:
        """Pin the walk's probes: no docker, no WSL (REV-1 M-10).

        The auto walk probes the *host*; a docker-capable CI runner would
        otherwise turn the refusal test into a pass-through. Faking the
        healthchecks makes the test hermetic — the walk lands on
        subprocess deterministically, whatever the host has.
        """
        from paa.sandbox.docker_backend import DockerSandbox
        from paa.sandbox.wsl_backend import WslSandbox

        async def _unhealthy(self: object) -> bool:
            return False

        monkeypatch.setattr(DockerSandbox, "healthcheck", _unhealthy)
        monkeypatch.setattr(WslSandbox, "healthcheck", _unhealthy)

    def test_unattended_refuses_the_silent_subprocess_degrade(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("PAA_SANDBOX__BACKEND", raising=False)
        monkeypatch.delenv("PAA_ALLOW_PROCESS_SANDBOX", raising=False)
        self._no_container_backends(monkeypatch)
        from paa.config import reset_settings_cache

        reset_settings_cache()
        ws = tmp_path / "ws"
        ws.mkdir()

        result = runner.invoke(
            app,
            ["record", "run", "--workspace", str(ws), "--unattended", "--", "true"],
        )

        assert result.exit_code == 2, result.output
        assert "record refused" in result.output
        assert "PAA_ALLOW_PROCESS_SANDBOX=1" in result.output
        assert "advisory containment" in result.output

    def test_unattended_with_the_escape_hatch_runs(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("PAA_SANDBOX__BACKEND", raising=False)
        monkeypatch.setenv("PAA_ALLOW_PROCESS_SANDBOX", "1")
        self._no_container_backends(monkeypatch)
        from paa.config import reset_settings_cache

        reset_settings_cache()
        ws = tmp_path / "ws"
        ws.mkdir()

        result = runner.invoke(
            app,
            ["record", "run", "--workspace", str(ws), "--no-attest", "--json",
             "--unattended", "--", "true"],
        )

        assert result.exit_code == 0, result.output
        payload = json.loads(result.output)
        assert payload["state"] == "clean_exit"

    def test_interactive_runs_keep_the_degrade(self, tmp_path: Path) -> None:
        """Without ``--unattended`` the run degrades loudly and proceeds —
        the fixture's explicit subprocess pin makes this deterministic."""
        ws = tmp_path / "ws"
        ws.mkdir()

        result = runner.invoke(
            app,
            ["record", "run", "--workspace", str(ws), "--no-attest", "--json",
             "--", "true"],
        )

        assert result.exit_code == 0, result.output


class TestPolicySpecToolCallLimit:
    """P2-4: the quota stamps the run's recorded policy additively."""

    def test_a_set_limit_rides_to_json(self) -> None:
        from paa.recorder.core import PolicySpec

        spec = PolicySpec(mode="ask", tool_call_limit=5)
        assert spec.to_json()["tool_call_limit"] == 5

    def test_an_unset_limit_stamps_nothing(self) -> None:
        from paa.recorder.core import PolicySpec

        spec = PolicySpec(mode="ask")
        assert "tool_call_limit" not in spec.to_json()

    def test_a_negative_limit_is_refused_at_construction(self) -> None:
        from paa.core.errors import PaaError
        from paa.recorder.core import PolicySpec

        with pytest.raises(PaaError, match="tool_call_limit"):
            PolicySpec(mode="ask", tool_call_limit=-1)
