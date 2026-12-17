"""``paa attest`` and ``paa verify`` as commands (C7.2).

The done-when driven through the front doors: a scripted fake harness
runs under ``paa observe`` (a *real* T1 bundle, not a fixture), the
operator attests the change with it as test evidence, and a reviewer
verifies — green, then green with a trust pin, then red after one
flipped byte. The same throwaway-home discipline the observe CLI suite
applies: isolated ``PAA_HOME``, the subprocess sandbox, driven offline.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from paa.cli.main import app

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
    # Teardown resets the process-wide settings cache as well — the
    # ``paa_home``/R-W1-09 discipline (tests/conftest.py:22-30): whatever
    # settings this suite cached against its monkeypatched environment
    # must not leak into the next test module's fresh environment.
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
    """Run the fake harness under the real ``paa observe`` and return the
    complete T1 bundle's path — the C7.1 artifact C7.2 consumes."""
    harness = (
        "import sys; print('fake tests ran'); sys.exit(0)"
    )
    result = runner.invoke(
        app,
        ["observe", "--workspace", str(ws), "--", sys.executable, "-c", harness],
    )
    assert result.exit_code == 0, result.output
    bundles = list((home / "observe").rglob("bundle.json"))
    assert len(bundles) == 1
    return bundles[0]


def _attest(
    ws: Path,
    home: Path,
    test_bundle: Path,
    *,
    goal: str = "ship the feature",
    requester: str = "operator",
) -> Path:
    result = runner.invoke(
        app,
        [
            "attest", "build",
            "--workspace", str(ws),
            "--goal", goal,
            "--requester", requester,
            "--test-bundle", str(test_bundle),
            "--command", "ruff check src",
            "--approval", "cli:operator:approved:looks right",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "attested" in result.output
    # The bundle dir is printed on the "bundle:" line.
    line = next(ln for ln in result.output.splitlines() if ln.startswith("bundle:"))
    return Path(line.split("bundle:", 1)[1].strip())


class TestTheRoundTrip:
    def test_observe_then_attest_then_verify(
        self, git_ws: Path, home: Path
    ) -> None:
        """The C7.2 done-when as one flow: real observe bundle in, green
        verification out; a pin on the signer's key turns 'self-asserted'
        into 'trusted'."""
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)

        # A T1-only bundle (an observe bundle witnessed the run, but the
        # capture tier is T1) is VERIFIED_WITH_WARNINGS, never a plain green
        # VERIFIED — the forbidden-failure fix. The exit code is the distinct
        # non-zero code for that state, not 0.
        result = runner.invoke(app, ["verify", str(bundle_dir)])
        assert result.exit_code == 3, result.output
        assert "VERIFIED_WITH_WARNINGS" in result.output
        assert "self-asserted" in result.output
        assert "tests observed/asserted: 1/0" in result.output

        key_file = home / "attest" / "attest-key.json"
        assert key_file.is_file()
        pinned = runner.invoke(
            app, ["verify", str(bundle_dir), "--trust", str(key_file)]
        )
        assert pinned.exit_code == 3, pinned.output
        assert "VERIFIED_WITH_WARNINGS" in pinned.output
        assert "pinned" in pinned.output

    def test_verify_json_names_every_check(
        self, git_ws: Path, home: Path
    ) -> None:
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        result = runner.invoke(app, ["verify", "--json", str(bundle_dir)])
        # The same T1-only bundle as the round trip above, so the same
        # §6.3 exit contract: the JSON door shares EXIT_BY_STATE (a CI
        # consumer reads the process exit code, not the prose), and a
        # T1-only bundle is VERIFIED_WITH_WARNINGS — exit 3, never 0.
        assert result.exit_code == 3
        payload = json.loads(result.output[result.output.index("{"):])
        assert payload["ok"] is True
        assert [c["name"] for c in payload["checks"]] == [
            "manifest", "blobs", "chain", "signature", "key", "consistency",
        ]
        assert payload["observed_tests"] == 1
        assert payload["approvals"] == 1

    def test_one_flipped_byte_fails_the_front_door(
        self, git_ws: Path, home: Path
    ) -> None:
        """DONE-WHEN 1, as a command: alter one byte of a section blob
        and ``paa verify`` exits 1 naming the tamper."""
        from paa.attest.bundle import read_manifest

        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)

        manifest = read_manifest(bundle_dir / "manifest.json")
        digest = str(manifest["sections"][0]["sha256"])
        blob = bundle_dir / "blobs" / digest[:2] / digest[2:4] / f"{digest}.bin"
        data = bytearray(blob.read_bytes())
        data[len(data) // 2] ^= 0x01
        blob.write_bytes(bytes(data))

        result = runner.invoke(app, ["verify", str(bundle_dir)])
        assert result.exit_code == 1
        assert "section:mandate" in result.output

    def test_workspace_equivalence_through_the_front_door(
        self, git_ws: Path, home: Path
    ) -> None:
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)

        clean = runner.invoke(
            app, ["verify", str(bundle_dir), "--workspace", str(git_ws)]
        )
        # Exit 3, not 0: the workspace matches, but the bundle is still
        # T1-only (the round-trip test's own pin), and no door of `paa
        # verify` may render a T1-only run as a plain green exit 0.
        assert clean.exit_code == 3, clean.output
        assert "matches the attested manifest" in clean.output

        (git_ws / "feature.txt").write_text("drifted\n", encoding="utf-8")
        drifted = runner.invoke(
            app, ["verify", str(bundle_dir), "--workspace", str(git_ws)]
        )
        assert drifted.exit_code == 1
        assert "drifts" in drifted.output


class TestRefusalsAndLabels:
    def test_asserted_only_tests_are_labelled_not_blocked(
        self, git_ws: Path, home: Path
    ) -> None:
        result = runner.invoke(
            app,
            [
                "attest", "build",
                "--workspace", str(git_ws),
                "--goal", "claims without evidence",
                "--test-command", "pytest -q",
            ],
        )
        assert result.exit_code == 0, result.output
        assert "every test row is asserted" in result.output
        line = next(ln for ln in result.output.splitlines() if ln.startswith("bundle:"))
        bundle_dir = Path(line.split("bundle:", 1)[1].strip())
        verdict = runner.invoke(app, ["verify", str(bundle_dir)])
        # Asserted-only is VERIFIED_WITH_WARNINGS (exit 3), never a green 0.
        assert verdict.exit_code == 3
        assert "VERIFIED_WITH_WARNINGS" in verdict.output
        assert "tests observed/asserted: 0/1" in verdict.output

    def test_the_build_success_path_prints_markup_paths_literally(
        self, git_ws: Path, home: Path, tmp_path: Path
    ) -> None:
        """The success path keeps its [green]/[dim] decoration, so every
        operator- or bundle-derived value beside it is markup-escaped and
        control-flattened, never spoken as markup (R-W3-005). FAILS BEFORE
        on a path like ``[dim]evil``: raw interpolation let rich consume
        the tag, so the literal never reached the console."""
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        out = tmp_path / "[dim]evil"
        result = runner.invoke(
            app,
            [
                "attest", "build",
                "--workspace", str(git_ws),
                "--goal", "ship the feature",
                "--test-bundle", str(test_bundle),
                "--out", str(out),
            ],
        )
        assert result.exit_code == 0, result.output
        assert "[dim]evil" in result.output
        assert f"paa verify {out}" in result.output

    def test_a_malformed_approval_is_refused(
        self, git_ws: Path
    ) -> None:
        result = runner.invoke(
            app,
            [
                "attest", "build",
                "--workspace", str(git_ws),
                "--goal", "g",
                "--approval", "nonsense",
            ],
        )
        assert result.exit_code == 2
        assert "kind:id:decision" in result.output

    def test_an_empty_goal_is_refused(self, git_ws: Path) -> None:
        result = runner.invoke(
            app,
            ["attest", "build", "--workspace", str(git_ws), "--goal", "  "],
        )
        assert result.exit_code == 2
        assert "goal" in result.output

    def test_an_option_looking_diff_since_is_refused_literally(
        self, git_ws: Path, home: Path
    ) -> None:
        result = runner.invoke(
            app,
            [
                "attest", "build",
                "--workspace", str(git_ws),
                "--goal", "ship the feature",
                "--diff-since", "--output=[bold]evil[/bold]",
            ],
        )
        assert result.exit_code == 2
        assert "attest refused" in result.output
        assert "git option, not a revision" in result.output
        assert "[bold]evil[/bold]" in result.output

    def test_a_secret_in_an_asserted_command_is_refused_without_echo(
        self, git_ws: Path, home: Path
    ) -> None:
        secret = "AKIA1234567890ABCDEF"
        result = runner.invoke(
            app,
            [
                "attest", "build",
                "--workspace", str(git_ws),
                "--goal", "ship the feature",
                "--command", f"echo {secret}",
            ],
        )
        assert result.exit_code == 2
        assert "AWS access key" in result.output
        assert secret not in result.output

    def test_a_group_readable_key_is_refused_by_the_attest_build_door(
        self, git_ws: Path, home: Path
    ) -> None:
        """A group-readable default-path key meets the build door's refusal
        line, not a traceback.

        Ledger row 8's door gap (ops/20261217-trackb-boundary-mediums): the
        group-readable-key refusal was pinned only at the unit level
        (tests/attest/test_bundle.py:600) — no test drove it through
        ``paa attest build``, where the PaaError escaped uncaught before
        the key load moved inside the try boundary."""
        first = runner.invoke(
            app,
            ["attest", "build", "--workspace", str(git_ws), "--goal", "ship the feature"],
        )
        assert first.exit_code == 0, first.output
        # The green build generated the default-path key 0o600 …
        key_file = home / "attest" / "attest-key.json"
        assert key_file.is_file()
        mode = key_file.stat().st_mode & 0o777
        assert mode == 0o600
        key_file.chmod(0o640)

        # … so the chmod is the only variable that changed: the same door
        # refuses to load the key it just wrote — exit 2 and the refusal
        # line naming the key, never the uncaught-PaaError traceback.
        result = runner.invoke(
            app,
            ["attest", "build", "--workspace", str(git_ws), "--goal", "ship the feature"],
        )
        assert result.exit_code == 2
        assert "attest refused" in result.output
        assert str(key_file) in result.output
        assert "group/world accessible" in result.output
        assert "mode 640" in result.output
        assert "Traceback" not in result.output

    def test_the_insecure_fallback_flag_does_not_bypass_a_readable_key(
        self, git_ws: Path, home: Path
    ) -> None:
        """The flag accepts a forgeable algorithm, never a file permission:
        a group-readable key is refused with it too, because anyone who
        read the file can forge either way."""
        first = runner.invoke(
            app,
            ["attest", "build", "--workspace", str(git_ws), "--goal", "ship the feature"],
        )
        assert first.exit_code == 0, first.output
        (home / "attest" / "attest-key.json").chmod(0o640)

        result = runner.invoke(
            app,
            [
                "attest", "build",
                "--workspace", str(git_ws),
                "--goal", "ship the feature",
                "--insecure-fallback-signing",
            ],
        )
        assert result.exit_code == 2
        assert "attest refused" in result.output
        assert "group/world accessible" in result.output
        assert "Traceback" not in result.output

    def test_a_started_bundle_is_refused_by_verify(
        self, git_ws: Path, home: Path
    ) -> None:
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        path = bundle_dir / "manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["phase"] = "started"
        path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
        result = runner.invoke(app, ["verify", str(bundle_dir)])
        assert result.exit_code == 1
        assert "crash marker" in result.output

    def test_a_hostile_bundle_prints_a_verdict_not_a_traceback(
        self, git_ws: Path, home: Path
    ) -> None:
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        path = bundle_dir / "manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["bundle_id"] = "\ud800"
        path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")

        result = runner.invoke(app, ["verify", str(bundle_dir)])
        assert result.exit_code == 1
        assert not isinstance(result.exception, UnicodeEncodeError)
        assert "cannot be encoded as UTF-8" in result.output

    def test_a_deep_manifest_gets_a_cli_verdict(
        self, git_ws: Path, home: Path
    ) -> None:
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        path = bundle_dir / "manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        deep: object = "leaf"
        for _ in range(100):
            deep = [deep]
        manifest["notes"] = deep
        path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")

        result = runner.invoke(app, ["verify", str(bundle_dir)])
        assert result.exit_code == 1
        assert not isinstance(result.exception, RecursionError)
        assert "too deeply nested" in result.output

    def test_a_huge_integer_manifest_gets_a_cli_verdict(
        self, git_ws: Path, home: Path
    ) -> None:
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        (bundle_dir / "manifest.json").write_text(
            '{"n": ' + "9" * 5000 + "}", encoding="utf-8"
        )

        result = runner.invoke(app, ["verify", str(bundle_dir)])
        assert result.exit_code == 1
        assert "manifest.json unreadable" in result.output

    def test_the_cli_defence_names_an_unexpected_verifier_exception(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Pin the last line of defence itself, not just the inputs it
        happens to catch today."""
        import paa.attest.verify as verify_module

        def _boom(*args: object, **kwargs: object) -> None:
            raise RecursionError("unexpected")

        monkeypatch.setattr(verify_module, "verify_bundle", _boom)
        result = runner.invoke(app, ["verify", str(tmp_path)])
        assert result.exit_code == 1
        assert "refused hostile input (RecursionError)" in result.output

    def test_untrusted_details_are_printed_literally(
        self, git_ws: Path, home: Path
    ) -> None:
        """A hostile blob role must not become Rich markup on the console."""
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        path = bundle_dir / "manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        for entry in manifest["blobs"]:
            if str(entry["role"]).startswith("evidence:"):
                entry["role"] = "[bold]evil[/bold]"
        path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")

        result = runner.invoke(app, ["verify", str(bundle_dir)])
        assert result.exit_code == 1
        assert "[bold]evil[/bold]" in result.output

    def test_verdict_details_cannot_spoof_the_terminal(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Refusals quote the bytes; emoji shortcodes, ANSI escapes and
        Unicode separators in a hostile check detail stay inert."""
        import paa.attest.verify as verify_module
        from paa.attest.verify import CheckResult, VerificationResult

        def _spoofed(
            directory: Path, **kwargs: object
        ) -> VerificationResult:
            return VerificationResult(
                ok=False,
                checks=(
                    CheckResult("manifest", False, ":fire: \x1b[2J FAKE\u2028NEXT"),
                ),
            )

        monkeypatch.setattr(verify_module, "verify_bundle", _spoofed)
        result = runner.invoke(app, ["verify", str(tmp_path)])
        assert result.exit_code == 1
        assert ":fire:" in result.output
        assert "🔥" not in result.output
        assert "\x1b" not in result.output
        assert "\u2028" not in result.output


class TestThePrBody:
    def test_pr_prints_a_paste_ready_body(
        self, git_ws: Path, home: Path
    ) -> None:
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)

        result = runner.invoke(app, ["attest", "pr", str(bundle_dir)])
        assert result.exit_code == 0, result.output
        assert "## Attested change bundle" in result.output
        assert "ship the feature" in result.output
        assert f"paa verify {bundle_dir}" in result.output
        assert "chain root" in result.output.lower() or "Chain root" in result.output

    def test_pr_writes_to_a_file(
        self, git_ws: Path, home: Path, tmp_path: Path
    ) -> None:
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        out = tmp_path / "pr-body.md"
        result = runner.invoke(
            app, ["attest", "pr", str(bundle_dir), "--out", str(out)]
        )
        assert result.exit_code == 0, result.output
        body = out.read_text(encoding="utf-8")
        assert "## Attested change bundle" in body
        assert "How to verify" in body

    def test_untrusted_fields_cannot_become_markdown(
        self, git_ws: Path, home: Path, tmp_path: Path
    ) -> None:
        """The body is pasted into a PR, so goal and identity text must be
        inert: one scalar may never turn into a heading, link or HTML block.

        Updated golden (T-009): the goal and requester now render inside
        the §6.2 mandate item's code span (the ``paa-report/1`` Markdown
        path), not the old ``- **Goal**`` bullet list — the payload stays
        raw *inside* the span and inert everywhere else."""
        goal = (
            "ship [x](javascript:alert(1)) ![img](https://evil.invalid) "
            "<b>hi</b>\n# owned\nuse `fence` ~~strike~~"
        )
        requester = "ops [r](https://evil.invalid)\n## injected"
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(
            git_ws, home, test_bundle, goal=goal, requester=requester
        )
        out = tmp_path / "pr-body.md"
        result = runner.invoke(
            app, ["attest", "pr", str(bundle_dir), "--out", str(out)]
        )
        assert result.exit_code == 0, result.output
        body = out.read_text(encoding="utf-8")
        lines = body.splitlines()
        mandate_line = next(
            line for line in lines if line.startswith("3. **Mandate basis")
        )

        # The goal contains one backtick, so its fence grows to two; the
        # raw payload is still present, but only inside that code span,
        # which closes exactly once, after the whole item value.
        assert "`` " in mandate_line
        assert " ~~strike~~ · basis explicit ·" in mandate_line
        assert mandate_line.endswith("``")
        assert "[x](javascript:alert(1))" in mandate_line
        assert "<b>hi</b>" in mandate_line
        assert "ops [r](https://evil.invalid)" in mandate_line
        assert mandate_line.count("``") == 2
        assert not any(line.startswith("# owned") for line in lines)
        assert not any(line.startswith("## injected") for line in lines)
        assert not any(line.startswith("![img]") for line in lines)
        assert "\r" not in body

    def test_a_backtick_path_cannot_close_the_command_fence(
        self, git_ws: Path, home: Path, tmp_path: Path
    ) -> None:
        """The path is operator input; a three-backtick path must make the
        command fence grow rather than terminate the block early."""
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        fenced_path = tmp_path / "we```ird"
        shutil.copytree(bundle_dir, fenced_path)
        out = tmp_path / "pr-body.md"
        result = runner.invoke(
            app, ["attest", "pr", str(fenced_path), "--out", str(out)]
        )
        assert result.exit_code == 0, result.output
        body = out.read_text(encoding="utf-8")
        # The command fence grew to four backticks — a path with a
        # three-backtick run cannot close it. (Updated golden, T-009: the
        # report item values quoting the same path also grow their code
        # spans to four; the inertness property, not the occurrence count,
        # is what is pinned.)
        assert "````bash" in body
        assert "```bash" not in body.replace("````bash", "")
        assert body.count("````bash") == 1
        assert f"paa verify {fenced_path} --trust <signer-public-key>" in body
        # The report values quoting the hostile path are inert spans too:
        # no bare path text outside a span, every span it appears in is
        # four backticks and closed.
        assert body.count("````") % 2 == 0

    def test_pr_refuses_a_tampered_bundle_before_emitting_a_body(
        self, git_ws: Path, home: Path, tmp_path: Path
    ) -> None:
        """A paste-ready summary of a broken bundle would be a lie with a
        perfect layout, so verification happens before rendering."""
        from paa.attest.bundle import read_manifest

        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        manifest = read_manifest(bundle_dir / "manifest.json")
        digest = str(manifest["sections"][0]["sha256"])
        blob = bundle_dir / "blobs" / digest[:2] / digest[2:4] / f"{digest}.bin"
        data = bytearray(blob.read_bytes())
        data[len(data) // 2] ^= 0x01
        blob.write_bytes(bytes(data))

        out = tmp_path / "should-not-exist.md"
        result = runner.invoke(
            app, ["attest", "pr", str(bundle_dir), "--out", str(out)]
        )
        assert result.exit_code == 2
        assert "pr refused" in result.output
        assert "blobs" in result.output
        assert not out.exists()

    def test_pr_refuses_a_manifest_swapped_to_a_non_object_between_verifies(
        self, git_ws: Path, home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A manifest swapped to a JSON array between the two verifies meets
        ``read_manifest``'s documented non-object refusal inside the
        renderer: the pr door refuses with the message — no
        ``AttributeError`` traceback, no body."""
        import paa.attest.verify as verify_module
        from paa.attest.verify import VerificationResult

        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        manifest_path = bundle_dir / "manifest.json"
        real = verify_module.verify_bundle
        calls = 0

        def _swaps_after_the_first_read(
            directory: Path, **kwargs: object
        ) -> VerificationResult:
            nonlocal calls
            calls += 1
            if calls == 1:
                result = real(directory, **kwargs)
                manifest_path.write_text("[]", encoding="utf-8")
                return result
            return VerificationResult(ok=True, checks=())

        monkeypatch.setattr(verify_module, "verify_bundle", _swaps_after_the_first_read)
        out = tmp_path / "should-not-exist.md"
        result = runner.invoke(
            app, ["attest", "pr", str(bundle_dir), "--out", str(out)]
        )
        assert result.exit_code == 2
        assert "pr refused" in result.output
        assert "not a JSON object" in result.output
        assert "Traceback" not in result.output
        assert not out.exists()

    def test_pr_refuses_a_hostile_manifest_without_a_traceback(
        self, tmp_path: Path
    ) -> None:
        hostile = tmp_path / "hostile"
        hostile.mkdir()
        (hostile / "manifest.json").write_text("[]", encoding="utf-8")
        result = runner.invoke(app, ["attest", "pr", str(hostile)])
        assert result.exit_code == 2
        assert "pr refused" in result.output
        assert "manifest.json is not an object" in result.output
        assert "Traceback" not in result.output

    def test_pr_rechecks_after_rendering(
        self, git_ws: Path, home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The renderer reads the manifest twice, so the second read is
        checked too before a body can be written."""
        import paa.attest.verify as verify_module
        from paa.attest.verify import CheckResult, VerificationResult

        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        real = verify_module.verify_bundle
        calls = 0

        def _changes_after_the_first_read(
            directory: Path, **kwargs: object
        ) -> VerificationResult:
            nonlocal calls
            calls += 1
            if calls == 1:
                return real(directory, **kwargs)
            return VerificationResult(
                ok=False,
                checks=(CheckResult("manifest", False, "swapped after verify"),),
            )

        monkeypatch.setattr(verify_module, "verify_bundle", _changes_after_the_first_read)
        out = tmp_path / "should-not-exist.md"
        result = runner.invoke(
            app, ["attest", "pr", str(bundle_dir), "--out", str(out)]
        )
        assert result.exit_code == 2
        assert "changed while rendering" in result.output
        assert "swapped after verify" in result.output
        assert calls == 2
        assert not out.exists()

    def test_pr_refusal_is_terminal_safe(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import paa.attest.verify as verify_module
        from paa.attest.verify import CheckResult, VerificationResult

        def _spoofed(
            directory: Path, **kwargs: object
        ) -> VerificationResult:
            return VerificationResult(
                ok=False,
                checks=(
                    CheckResult("manifest", False, ":fire: \x1b[2J FAKE\u2028NEXT"),
                ),
            )

        monkeypatch.setattr(verify_module, "verify_bundle", _spoofed)
        result = runner.invoke(app, ["attest", "pr", str(tmp_path)])
        assert result.exit_code == 2
        assert ":fire:" in result.output
        assert "🔥" not in result.output
        assert "\x1b" not in result.output
        assert "\u2028" not in result.output

    def test_pr_refuses_a_foreign_directory(self, tmp_path: Path) -> None:
        result = runner.invoke(app, ["attest", "pr", str(tmp_path)])
        assert result.exit_code == 2


class TestThePaaReportDoors:
    """T-009: the versioned ``paa-report/1`` contract rides the doors.

    The additive pins: ``paa verify --json`` keeps every pre-existing key
    (the old consumers' contract) and gains the report fields; ``attest
    pr``'s body is the report Markdown projection plus the door's own
    verification fence. Both FAIL BEFORE on the unversioned payload/body,
    per the design's D7."""

    #: The pre-T-009 ``verify --json`` keys, in their original order — the
    #: byte-compatibility pin (W3-DEEP-01 D1.4.3: "every existing key keeps
    #: its name and shape").
    OLD_KEYS: tuple[str, ...] = (
        "ok",
        "state",
        "bundle_id",
        "chain_root",
        "key_id",
        "algorithm",
        "created_at",
        "evidence_count",
        "observed_tests",
        "asserted_tests",
        "approvals",
        "checks",
        "warnings",
    )

    def test_paa_verify_json_is_paa_report_1_and_supersets_the_old_keys(
        self, git_ws: Path, home: Path
    ) -> None:
        from paa.report.schema import validate_report

        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        result = runner.invoke(app, ["verify", "--json", str(bundle_dir)])
        # The same T1-only bundle as the round trip: the §6.3 exit
        # contract is unchanged by the report addition.
        assert result.exit_code == 3
        payload = json.loads(result.output[result.output.index("{"):])

        # The old-keys pin: every pre-existing key, still first, still
        # carrying its old value type/shape.
        for key in self.OLD_KEYS:
            assert key in payload, f"the pre-existing --json key {key!r} must survive"
        assert list(payload)[: len(self.OLD_KEYS)] == list(self.OLD_KEYS)
        assert payload["ok"] is True
        assert isinstance(payload["checks"], list)
        assert isinstance(payload["warnings"], list)

        # The additive versioned fields.
        assert payload["report"] == "paa-report/1"
        assert payload["report_version"] == 1
        items = payload["items"]
        assert len(items) == 11
        assert [entry["key"] for entry in items] == [str(i) for i in range(1, 12)]
        assert items[0]["label"] == "Outcome and run ID."
        assert items[0]["value"].startswith("VERIFIED_WITH_WARNINGS · bundle ")
        assert payload["exit_code"] == 3  # restated from EXIT_BY_STATE
        assert payload["state"] == "VERIFIED_WITH_WARNINGS"

        # The emitted payload IS a valid paa-report/1 report.
        ok, problems = validate_report(payload)
        assert ok, problems

    def test_verify_json_without_a_report_on_a_failed_bundle(
        self, git_ws: Path, home: Path, tmp_path: Path
    ) -> None:
        """A failed verification is the verdict door, not a report: the
        old keys are all there, no versioned fields join, and the exit
        contract still answers (the tamper posture is unchanged)."""
        from paa.attest.bundle import read_manifest

        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        manifest = read_manifest(bundle_dir / "manifest.json")
        digest = str(manifest["sections"][0]["sha256"])
        blob = bundle_dir / "blobs" / digest[:2] / digest[2:4] / f"{digest}.bin"
        data = bytearray(blob.read_bytes())
        data[len(data) // 2] ^= 0x01
        blob.write_bytes(bytes(data))

        result = runner.invoke(app, ["verify", "--json", str(bundle_dir)])
        assert result.exit_code == 1
        payload = json.loads(result.output[result.output.index("{"):])
        for key in self.OLD_KEYS:
            assert key in payload
        assert payload["ok"] is False
        assert "report" not in payload
        assert "items" not in payload

    def test_paa_verify_human_door_shows_the_eleven_item_block(
        self, git_ws: Path, home: Path
    ) -> None:
        """Move 3 (W3-DEEP-01 §D1.4.3): the human door prints the same
        eleven §6.2 lines the --json door emits — in spec order, after the
        door's own check rows, state headline and warning lines, with the
        door's trust fact stated in item 11. FAILS BEFORE on a verify
        without the block (the review's R-W3-002)."""
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        result = runner.invoke(app, ["verify", str(bundle_dir)])
        assert result.exit_code == 3, result.output

        lines = result.output.splitlines()
        labels = [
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
        ]
        marks: list[int] = []
        for index, label in enumerate(labels, start=1):
            prefix = f"{index}. {label}:"
            matches = [i for i, line in enumerate(lines) if line.startswith(prefix)]
            assert matches, f"the block line {prefix!r} is missing"
            marks.append(matches[0])
        assert marks == sorted(marks), "the eleven items are out of spec order"

        # The block is the door's last word: it comes after the check rows,
        # the tests/approvals line and the warning lines (this T1-only
        # bundle warns, hence VERIFIED_WITH_WARNINGS).
        door_lines = [
            i
            for i, line in enumerate(lines)
            if line.startswith(("✓", "✗", "warning:", "tests observed/asserted:"))
        ]
        assert door_lines, "the door's own verdict lines are missing"
        assert marks[0] > max(door_lines), "the block must follow the door's own lines"

        assert (
            "1. Outcome and run ID: VERIFIED_WITH_WARNINGS · bundle " in result.output
        )
        assert "trust self-asserted" in result.output

        # The same block under a pinned key states the trust fact the door
        # was given — never a self-asserted line.
        key_file = home / "attest" / "attest-key.json"
        assert key_file.is_file()
        pinned = runner.invoke(
            app, ["verify", str(bundle_dir), "--trust", str(key_file)]
        )
        assert pinned.exit_code == 3, pinned.output
        assert "trust trusted (pinned by --trust)" in pinned.output

    def test_verify_human_door_without_a_report_on_a_failed_bundle(
        self, git_ws: Path, home: Path
    ) -> None:
        """The human door shares the JSON door's posture: a failed
        verification is the verdict door (the check rows name the tamper),
        not a report of facts read from bytes that failed integrity."""
        from paa.attest.bundle import read_manifest

        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        manifest = read_manifest(bundle_dir / "manifest.json")
        digest = str(manifest["sections"][0]["sha256"])
        blob = bundle_dir / "blobs" / digest[:2] / digest[2:4] / f"{digest}.bin"
        data = bytearray(blob.read_bytes())
        data[len(data) // 2] ^= 0x01
        blob.write_bytes(bytes(data))

        result = runner.invoke(app, ["verify", str(bundle_dir)])
        assert result.exit_code == 1
        assert "section:mandate" in result.output
        assert "1. Outcome and run ID:" not in result.output
        assert "11. Bundle location" not in result.output

    def test_attest_pr_body_is_the_report_markdown(
        self, git_ws: Path, home: Path, tmp_path: Path
    ) -> None:
        from paa.attest.verify import verify_bundle
        from paa.report.model import from_verification
        from paa.report.render import render_markdown

        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        out = tmp_path / "pr-body.md"
        result = runner.invoke(
            app, ["attest", "pr", str(bundle_dir), "--out", str(out)]
        )
        assert result.exit_code == 0, result.output
        body = out.read_text(encoding="utf-8")

        # The body's core is exactly the report Markdown for the same
        # bundle — rebuilt here from the same verified input (golden smoke).
        rebuilt = render_markdown(
            from_verification(verify_bundle(bundle_dir), bundle_dir)
        )
        assert rebuilt in body
        assert body.startswith("## Attested change bundle")

        # The door's own sections survive: the check table and the fence.
        assert "### Verification checks" in body
        assert "### How to verify" in body
        assert f"paa verify {bundle_dir}" in body

        # What the body GAINS (the W0R finding): the state headline, the
        # diff identity, the capture tier, the approval decisions.
        assert f"` {verify_bundle(bundle_dir).state} `" in body
        assert "**Capture tier and mediation coverage**" in body
        assert "**Repository and final commit/diff identity**" in body
        assert "operator approved" in body
        assert "trust self-asserted" in body


class TestVerifyExpectHeadDoor:
    """P4-1 at the CLI seam: the option the plan names
    (`paa verify --expect-head <hash>`), the acceptance line being
    *exits non-zero with a named reason* for a bundle whose head is not
    the expectation."""

    def _head_of(self, ws: Path) -> str:
        import subprocess

        out = subprocess.run(
            ["git", "-C", str(ws), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )
        return out.stdout.strip()

    def test_the_right_head_exits_zero(self, git_ws: Path, home: Path) -> None:
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        head = self._head_of(git_ws)
        result = runner.invoke(
            app,
            ["verify", str(bundle_dir), "--expect-head", head],
        )
        # The same T1-only bundle the round-trip suite grades
        # VERIFIED_WITH_WARNINGS: the door row is the assertion here, the
        # exit stays in the §6.3 family that carried before the option.
        assert result.exit_code in (0, 3), result.output
        assert "expected-head" in result.output
        assert "bound to the expected head" in result.output

    def test_a_wrong_head_exits_nonzero_with_the_named_reason(
        self, git_ws: Path, home: Path
    ) -> None:
        """The plan's acceptance sentence, pinned at the CLI seam: a valid
        bundle for the wrong run refuses by name and exits non-zero."""
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        wrong = "b" * 40
        result = runner.invoke(
            app,
            ["verify", str(bundle_dir), "--expect-head", wrong],
        )
        assert result.exit_code == 1, result.output
        assert "expected-head" in result.output
        assert "head mismatch" in result.output
        assert "produced on a different commit" in result.output

    def test_a_shape_invalid_head_exits_nonzero_by_name(
        self, git_ws: Path, home: Path
    ) -> None:
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        result = runner.invoke(
            app,
            ["verify", str(bundle_dir), "--expect-head", "main"],
        )
        assert result.exit_code == 1, result.output
        assert "not a full 40/64-hex commit sha" in result.output

    def test_the_json_door_carries_the_check_row(
        self, git_ws: Path, home: Path
    ) -> None:
        """The composite action consumes the JSON door; the new check must
        ride the same payload the action already parses."""
        test_bundle = _observe_a_fake_test_run(git_ws, home)
        bundle_dir = _attest(git_ws, home, test_bundle)
        head = self._head_of(git_ws)
        result = runner.invoke(
            app,
            ["verify", str(bundle_dir), "--expect-head", head, "--json"],
        )
        assert result.exit_code in (0, 3), result.output
        payload = json.loads(result.output[result.output.index("{"):])
        names = [c["name"] for c in payload["checks"]]
        assert "expected-head" in names
        assert payload["checks"][names.index("expected-head")]["ok"] is True
