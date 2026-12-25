"""Explicit pre-signing redaction with omission accounting (issue #111).

The acceptance lines the issue names, as tests:

* a canary secret under an explicit rule is absent from **every** bundle
  blob, manifest field, report and console error, while the source files
  on disk keep it (the workspace and the observe bundle are never
  rewritten);
* without a rule, the build still refuses, kind named, value never
  echoed — fail-closed is the default, not an opt-in;
* the rules are explicit and versioned, and ride the signed manifest —
  the omission ledger says which rule fired, where, how many times;
* the builder and the verifier both warn, the state degrades to
  ``VERIFIED_WITH_WARNINGS``, and the warning says the redacted
  material is omitted by rule — never that no activity occurred;
* the verifier checks the ledger's own consistency, and any edit of
  the signed block after signing breaks the signature.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from paa.attest.bundle import (
    build_bundle,
    load_or_generate_key,
    read_manifest,
)
from paa.attest.redaction import (
    REDACTION_SCHEMA,
    REDACTION_V,
    TARGETS,
    rules_from_json,
)
from paa.attest.verify import verify_bundle
from paa.core.errors import PaaError
from paa.observe.bundle import ObserveBundle, capped_stream

pytestmark = pytest.mark.requires_attest

#: A test canary shaped exactly like the secret door's highest-confidence
#: pattern: an AWS access key. Every test below asserts this value never
#: reaches a bundle byte, a manifest field, a report line or a console
#: error under an explicit rule — and never an echo in a refusal.
CANARY = "AKIA1234567890ABCDEF"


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


@pytest.fixture()
def key(tmp_path: Path) -> Path:
    return tmp_path / "home" / "attest" / "attest-key.json"


def _transcript_bundle(
    ws: Path, run_id: str, *, stdout: str, stderr: str = ""
) -> Path:
    """A final T1 observe bundle whose transcripts carry what we put there."""
    bundle = ObserveBundle(
        run_id=run_id,
        command=("echo", "ok"),
        workspace=str(ws),
        child={"exit_code": 0},
        classification={"state": "clean_exit"},
        transcript_stdout=capped_stream("stdout", stdout, cap_bytes=1 << 20),
        transcript_stderr=capped_stream("stderr", stderr, cap_bytes=1 << 20),
    )
    bundle.finalise()
    path = ws.parent / f"observe-{run_id}" / "bundle.json"
    bundle.write(path)
    return path


def _rules(*rules: dict) -> object:
    return rules_from_json({"schema": REDACTION_SCHEMA, "rules": list(rules)})


def _aws_rules(*targets: str) -> object:
    return _rules(
        *(
            {
                "id": f"aws-{target}",
                "target": target,
                "pattern": "AKIA[0-9A-Z]{16}",
                "reason": "operator scrubbed provider keys",
            }
            for target in targets
        )
    )


def _build(
    ws: Path,
    out: Path,
    key_path: Path,
    *,
    redaction=None,
    test_bundles: list[Path] | None = None,
    asserted_commands: list[list[str]] | None = None,
    extra_evidence: list[tuple[str, Path, dict]] | None = None,
    observed_command_rows: list[dict] | None = None,
):
    return build_bundle(
        out_dir=out,
        workspace=ws,
        goal="ship the feature",
        asserted_commands=asserted_commands or [],
        test_bundles=test_bundles or [],
        extra_evidence=extra_evidence or [],
        observed_command_rows=observed_command_rows or [],
        redaction=redaction,
        key=load_or_generate_key(key_path),
    )


def _every_bundle_file(out: Path) -> list[Path]:
    return [f for f in out.rglob("*") if f.is_file()]


# ---------------------------------------------------------------------------
# The rule document's own door
# ---------------------------------------------------------------------------


class TestRuleValidation:
    def test_a_foreign_schema_tag_is_refused(self) -> None:
        with pytest.raises(PaaError, match="paa-redaction-rules/1"):
            rules_from_json({"schema": "nope/1", "rules": []})

    def test_an_empty_rule_set_is_refused(self) -> None:
        with pytest.raises(PaaError, match="carries no rules"):
            rules_from_json({"schema": REDACTION_SCHEMA, "rules": []})

    def test_an_unknown_target_is_refused(self) -> None:
        with pytest.raises(PaaError, match="vocabulary is closed"):
            _rules({"id": "x", "target": "goal", "pattern": "a"})

    def test_a_non_compiling_pattern_is_refused(self) -> None:
        with pytest.raises(PaaError, match="does not compile"):
            _rules({"id": "x", "target": "diff", "pattern": "("})

    def test_duplicate_ids_are_refused(self) -> None:
        with pytest.raises(PaaError, match="appears twice"):
            _rules(
                {"id": "x", "target": "diff", "pattern": "a"},
                {"id": "x", "target": "diff", "pattern": "b"},
            )

    def test_a_secret_shaped_reason_is_refused_without_echo(self) -> None:
        """The id, reason and replacement ride the signed summary; a
        secret-shaped one would make the disclosure the leak."""
        with pytest.raises(PaaError, match="secret-looking material") as caught:
            _rules(
                {
                    "id": "aws",
                    "target": "diff",
                    "pattern": "a",
                    "reason": f"scrubbed {CANARY} from source",
                }
            )
        assert CANARY not in caught.value.message

    def test_an_empty_replacement_is_refused(self) -> None:
        with pytest.raises(PaaError, match="non-empty 'replacement'"):
            _rules({"id": "x", "target": "diff", "pattern": "a", "replacement": ""})


# ---------------------------------------------------------------------------
# The acceptance line: a canary under an explicit rule never leaks
# ---------------------------------------------------------------------------


class TestTheCanaryLine:
    def test_the_same_rules_and_evidence_reproduce_the_same_chain_root(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        """Redaction is deterministic: the same rule document and the same
        evidence produce the same redacted bytes, the same omission ledger
        and the same chain root, whatever the wall clock says."""
        evidence = _transcript_bundle(git_ws, "leak", stdout=f"key={CANARY}\n")
        first = _build(
            git_ws, tmp_path / "b1", key,
            redaction=_aws_rules("transcript"), test_bundles=[evidence],
        )
        second = _build(
            git_ws, tmp_path / "b2", key,
            redaction=_aws_rules("transcript"), test_bundles=[evidence],
        )
        assert first.chain_root == second.chain_root
        assert first.redaction == second.redaction

    def test_a_transcript_canary_is_redacted_disclosed_and_absent_everywhere(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        evidence = _transcript_bundle(
            git_ws, "leak", stdout=f"deploy log\nkey={CANARY}\n"
        )
        result = _build(
            git_ws,
            tmp_path / "bundle",
            key,
            redaction=_aws_rules("transcript"),
            test_bundles=[evidence],
        )

        # Absent from every bundle byte: blobs, manifest, everything.
        for path in _every_bundle_file(tmp_path / "bundle"):
            assert CANARY not in path.read_bytes().decode("utf-8", "replace"), (
                f"{path.name} carries the canary"
            )

        # Absent from the result surface the operator sees.
        for warning in result.warnings:
            assert CANARY not in warning
        assert CANARY not in json.dumps(result.redaction)

        # The source observe bundle was never rewritten.
        assert CANARY in evidence.read_text(encoding="utf-8")

        # The omission ledger says what was omitted, where, how many times.
        manifest = read_manifest(tmp_path / "bundle" / "manifest.json")
        block = manifest["redaction"]
        assert block["v"] == REDACTION_V
        assert block["schema"] == REDACTION_SCHEMA
        assert block["rules"] == [
            {
                "id": "aws-transcript",
                "target": "transcript",
                "reason": "operator scrubbed provider keys",
            }
        ]
        assert block["omissions"] == [
            {
                "rule": "aws-transcript",
                "target": "transcript",
                "where": "leak:stdout",
                "matches": 1,
            }
        ]
        # The rule's *pattern* is never recorded: a pattern can be written
        # against a literal secret, so echoing it would sign the secret.
        assert "pattern" not in json.dumps(block)

    def test_the_redacted_copy_says_it_is_redacted_and_rehashes(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        """The stored evidence blob is a *copy* that says what happened:
        the stream is marked redacted, its hash covers the redacted text,
        and the whole copy carries a redaction marker."""
        evidence = _transcript_bundle(git_ws, "leak", stdout=f"key={CANARY}\n")
        _build(
            git_ws,
            tmp_path / "bundle",
            key,
            redaction=_aws_rules("transcript"),
            test_bundles=[evidence],
        )

        manifest = read_manifest(tmp_path / "bundle" / "manifest.json")
        digest = next(
            str(row["sha256"])
            for row in _section(tmp_path / "bundle", manifest, "evidence")["bundles"]
            if row["run_id"] == "leak"
        )
        blob = (
            tmp_path / "bundle" / "blobs" / digest[:2] / digest[2:4] / f"{digest}.bin"
        )
        copy = json.loads(blob.read_text(encoding="utf-8"))
        stream = copy["transcript"]["stdout"]
        assert stream["text"] == "key=[REDACTED]\n"
        assert stream["sha256"] == hashlib.sha256(
            b"key=[REDACTED]\n"
        ).hexdigest()
        assert stream["redacted"] == {"v": 1, "rules": ["aws-transcript"], "replacements": 1}
        assert copy["redaction"]["v"] == 1

    def test_the_verifier_warns_and_degrades_the_state(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        evidence = _transcript_bundle(git_ws, "leak", stdout=f"key={CANARY}\n")
        _build(
            git_ws,
            tmp_path / "bundle",
            key,
            redaction=_aws_rules("transcript"),
            test_bundles=[evidence],
        )

        result = verify_bundle(tmp_path / "bundle")
        assert result.ok, [c.detail for c in result.checks]
        # A redacted bundle is a caveat-bearing bundle: never a plain
        # green VERIFIED — the false-clean failure mode #111 exists to close.
        assert result.state == "VERIFIED_WITH_WARNINGS"
        warning = next(
            w for w in result.warnings if "redacted before signing" in w
        )
        assert "not proof that no activity occurred" in warning
        assert CANARY not in warning
        # The signed omission ledger is a check of its own.
        redaction = next(c for c in result.checks if c.name == "redaction")
        assert redaction.ok
        assert "1 rule(s) in force, 1 omission(s) recorded" in redaction.detail

    def test_the_report_renders_the_redaction_warning(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        """The §6.2 report's warnings item carries the disclosure, so the
        redaction is visible in the rendered report a reviewer reads."""
        from paa.report.model import from_verification
        from paa.report.render import render_text

        evidence = _transcript_bundle(git_ws, "leak", stdout=f"key={CANARY}\n")
        _build(
            git_ws,
            tmp_path / "bundle",
            key,
            redaction=_aws_rules("transcript"),
            test_bundles=[evidence],
        )

        result = verify_bundle(tmp_path / "bundle")
        report = render_text(
            from_verification(result, tmp_path / "bundle", trust="self-asserted")
        )
        assert "redacted before signing" in report
        assert "not proof that no activity occurred" in report
        assert CANARY not in report

    def test_stderr_transcripts_redact_like_stdout(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        evidence = _transcript_bundle(
            git_ws, "leak", stdout="clean\n", stderr=f"err key={CANARY}\n"
        )
        _build(
            git_ws,
            tmp_path / "bundle",
            key,
            redaction=_aws_rules("transcript"),
            test_bundles=[evidence],
        )
        manifest = read_manifest(tmp_path / "bundle" / "manifest.json")
        wheres = {
            (o["where"], o["target"]) for o in manifest["redaction"]["omissions"]
        }
        assert ("leak:stderr", "transcript") in wheres
        for path in _every_bundle_file(tmp_path / "bundle"):
            assert CANARY not in path.read_bytes().decode("utf-8", "replace")


def _evidence_rows(manifest: dict) -> list[dict]:
    return [r for r in manifest.get("evidence", {}).get("bundles", [])]


def _section(out: Path, manifest: dict, name: str) -> dict:
    """One section's payload, read from the bundle's own blobs."""
    sha = next(
        str(entry["sha256"]) for entry in manifest["sections"] if entry["name"] == name
    )
    blob = out / "blobs" / sha[:2] / sha[2:4] / f"{sha}.bin"
    return json.loads(blob.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Fail-closed is the default, not an opt-in
# ---------------------------------------------------------------------------


class TestFailClosedPreserved:
    def test_a_transcript_secret_without_a_rule_still_refuses(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        evidence = _transcript_bundle(git_ws, "leak", stdout=f"key={CANARY}\n")
        with pytest.raises(PaaError, match="AWS access key") as caught:
            _build(git_ws, tmp_path / "bundle", key, test_bundles=[evidence])
        assert CANARY not in caught.value.message

    def test_a_rule_for_another_target_does_not_cover_a_transcript_secret(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        """A rule must actually cover the secret to redact it: a diff rule
        leaves a transcript secret refused — the door is not a bypass."""
        evidence = _transcript_bundle(git_ws, "leak", stdout=f"key={CANARY}\n")
        with pytest.raises(PaaError, match="AWS access key"):
            _build(
                git_ws,
                tmp_path / "bundle",
                key,
                redaction=_aws_rules("diff"),
                test_bundles=[evidence],
            )

    def test_an_asserted_command_secret_without_a_rule_still_refuses(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        with pytest.raises(PaaError, match="AWS access key"):
            _build(
                git_ws,
                tmp_path / "bundle",
                key,
                asserted_commands=[["echo", CANARY]],
            )

    def test_a_secret_in_a_goal_is_never_redactable(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        """The request fields (goal, requester, approvals) have no rule
        vocabulary: an operator-supplied secret there is a refusal, and
        the rules document cannot widen the door."""
        with pytest.raises(PaaError, match="AWS access key"):
            build_bundle(
                out_dir=tmp_path / "bundle",
                workspace=git_ws,
                goal=f"ship it using {CANARY}",
                redaction=_aws_rules("diff", "argv", "transcript"),
                key=load_or_generate_key(key),
            )


# ---------------------------------------------------------------------------
# Every supported target redacts consistently
# ---------------------------------------------------------------------------


class TestTargetsRedactConsistently:
    def test_argv_rules_redact_asserted_commands_and_disclose(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        result = _build(
            git_ws,
            tmp_path / "bundle",
            key,
            redaction=_aws_rules("argv"),
            asserted_commands=[["echo", CANARY]],
        )
        for path in _every_bundle_file(tmp_path / "bundle"):
            assert CANARY not in path.read_bytes().decode("utf-8", "replace")
        manifest = read_manifest(tmp_path / "bundle" / "manifest.json")
        omissions = manifest["redaction"]["omissions"]
        assert omissions[0]["target"] == "argv"
        assert omissions[0]["where"] == "commands:asserted[0][1]"
        assert result.redaction["omissions"] == omissions

    def test_diff_rules_redact_the_working_tree_diff_text(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        # The change must be *tracked* for ``git diff HEAD`` to carry it:
        # the fixture commits the feature file first, then adds the secret
        # line to it — the added line arrives as ``+MY_PASSWORD=…``.
        _git(git_ws, "add", "-A")
        _git(git_ws, "commit", "-qm", "the feature")
        (git_ws / "feature.txt").write_text(
            f"the change\nMY_PASSWORD={CANARY}\n", encoding="utf-8"
        )
        result = _build(
            git_ws,
            tmp_path / "bundle",
            key,
            redaction=_rules(
                {
                    "id": "diff-aws",
                    "target": "diff",
                    "pattern": "AKIA[0-9A-Z]{16}",
                },
                {
                    "id": "diff-pass",
                    "target": "diff",
                    "pattern": r"MY_PASSWORD=\S+",
                },
            ),
        )
        for path in _every_bundle_file(tmp_path / "bundle"):
            data = path.read_bytes()
            assert CANARY.encode("ascii") not in data, f"{path.name} carries the canary"
        manifest = read_manifest(tmp_path / "bundle" / "manifest.json")
        # Both rules fired, in document order — each omission names its
        # rule, its where and its count.
        assert manifest["redaction"]["omissions"] == [
            {
                "rule": "diff-aws",
                "target": "diff",
                "where": "git.diff",
                "matches": 1,
            },
            {
                "rule": "diff-pass",
                "target": "diff",
                "where": "git.diff",
                "matches": 1,
            },
        ]
        # The workspace itself was never rewritten: the secret is still
        # in the working tree, and git still reports it.
        assert f"MY_PASSWORD={CANARY}" in (git_ws / "feature.txt").read_text()
        assert result.warnings

    def test_a_secret_shaped_filename_redacts_in_status_and_manifest_paths(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        """The porcelain status text and the workspace manifest's path
        list both name files — a git_status rule must keep a secret-shaped
        filename out of both, or the "redacted" bundle would still carry
        the secret in the manifest's file list."""
        (git_ws / f"MY_TOKEN={CANARY}").write_text("token file\n", encoding="utf-8")
        result = _build(
            git_ws,
            tmp_path / "bundle",
            key,
            redaction=_aws_rules("git_status"),
        )
        for path in _every_bundle_file(tmp_path / "bundle"):
            assert CANARY not in path.read_bytes().decode("utf-8", "replace"), (
                f"{path.name} carries the canary"
            )
        manifest = read_manifest(tmp_path / "bundle" / "manifest.json")
        wheres = {
            (o["rule"], o["target"], o["where"])
            for o in manifest["redaction"]["omissions"]
        }
        assert ("aws-git_status", "git_status", "git.status") in wheres
        assert any(w[2].startswith("git.manifest[") for w in wheres)
        # The workspace itself was never rewritten: the secret-named file
        # is still on disk, exactly as the operator left it.
        assert (git_ws / f"MY_TOKEN={CANARY}").is_file()
        assert result.warnings


# The evidence-file door (the recorder's flight records) -------------------


class TestEvidenceFileRedaction:
    def test_an_evidence_file_secret_redacts_and_the_row_cites_the_redacted_blob(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        """The recorder's door: redaction rewrites the copy's bytes, the
        stored blob's digest changes with them, and the observed row that
        cited the original digest follows the bytes the bundle actually
        carries — disclosed, not quietly swapped."""
        record = tmp_path / "flight.jsonl"
        record.write_text(
            json.dumps({"kind": "tool_result", "argv": ["echo"]}) + "\n"
            f"output key={CANARY}\n",
            encoding="utf-8",
        )
        original_digest = hashlib.sha256(record.read_bytes()).hexdigest()

        result = _build(
            git_ws,
            tmp_path / "bundle",
            key,
            redaction=_aws_rules("evidence_file"),
            extra_evidence=[
                ("record", record, {"kind": "paa-record/1", "run_id": "run-1"})
            ],
            observed_command_rows=[
                {
                    "command": ["echo", "ok"],
                    "evidence_sha256": original_digest,
                    "exit_code": 0,
                }
            ],
        )
        for path in _every_bundle_file(tmp_path / "bundle"):
            assert CANARY not in path.read_bytes().decode("utf-8", "replace")
        # The source file was never rewritten.
        assert CANARY in record.read_text(encoding="utf-8")

        manifest = read_manifest(tmp_path / "bundle" / "manifest.json")
        row = next(
            r
            for r in _section(tmp_path / "bundle", manifest, "evidence")["bundles"]
            if r["run_id"] == "run-1"
        )
        assert row["sha256"] != original_digest  # the blob is the redacted copy
        commands = _section(tmp_path / "bundle", manifest, "commands")["entries"]
        commands = [c for c in commands if c.get("source") == "observed"]
        # The observed row's citation followed the redacted bytes.
        assert commands[0]["evidence_sha256"] == row["sha256"]
        assert result.redaction["omissions"] == [
            {
                "rule": "aws-evidence_file",
                "target": "evidence_file",
                "where": str(record),
                "matches": 1,
            }
        ]
        verdict = verify_bundle(tmp_path / "bundle")
        assert verdict.ok, [c.detail for c in verdict.checks]

    def test_a_non_utf8_evidence_file_a_rule_would_rewrite_is_refused(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        """Redacting bytes that are not UTF-8 text would re-encode them
        into something they never were — a mangled blob, not honest
        evidence. The door refuses by name instead of mangling."""
        record = tmp_path / "flight.bin"
        record.write_bytes(
            b"binary \xff" + CANARY.encode("ascii") + b" \xfe bytes\n"
        )
        with pytest.raises(PaaError, match="not UTF-8 text"):
            _build(
                git_ws,
                tmp_path / "bundle",
                key,
                redaction=_aws_rules("evidence_file"),
                extra_evidence=[
                    ("record", record, {"kind": "paa-record/1", "run_id": "run-1"})
                ],
            )


# ---------------------------------------------------------------------------
# The verifier's redaction door
# ---------------------------------------------------------------------------


class TestTheVerifierDoor:
    def _build_redacted(self, git_ws, tmp_path, key) -> Path:
        evidence = _transcript_bundle(git_ws, "leak", stdout=f"key={CANARY}\n")
        _build(
            git_ws,
            tmp_path / "bundle",
            key,
            redaction=_aws_rules("transcript"),
            test_bundles=[evidence],
        )
        return tmp_path / "bundle"

    def test_a_rule_less_bundle_keeps_the_pre_111_verdict_shape(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        _build(git_ws, tmp_path / "bundle", key)
        result = verify_bundle(tmp_path / "bundle")
        assert result.ok
        assert all(c.name != "redaction" for c in result.checks)
        assert "redaction" not in read_manifest(
            tmp_path / "bundle" / "manifest.json"
        )

    def test_dropping_the_signed_block_after_signing_breaks_the_signature(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        built = self._build_redacted(git_ws, tmp_path, key)
        path = built / "manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        del manifest["redaction"]
        path.write_text(json.dumps(manifest, indent=2, sort_keys=True))
        result = verify_bundle(built)
        assert not result.ok
        assert "signed_over does not match the signed header" in str(
            next(c for c in result.checks if not c.ok).detail
        )

    def test_an_omission_citing_an_undeclared_rule_fails_the_door(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        """A *producer-side* inconsistency signed as-is: the signature
        covers it, so only the redaction door can catch it."""
        from paa.ledger.events import canonical_json

        built = self._build_redacted(git_ws, tmp_path, key)
        path = built / "manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["redaction"]["omissions"].append(
            {"rule": "never-declared", "target": "transcript", "where": "x", "matches": 1}
        )
        # Re-sign the edited manifest with the builder's own key so the
        # signature no longer masks the door's own check.
        key_file = json.loads(key.read_text(encoding="utf-8"))
        from paa.attest.format import sign_attestation

        signed_header = {
            "schema": manifest["schema"],
            "bundle_id": manifest["bundle_id"],
            "created_at": manifest["created_at"],
            "tool_version": manifest["tool_version"],
            "sections": manifest["sections"],
            "chain_root": manifest["chain_root"],
            "blobs": manifest["blobs"],
            "notes": manifest["notes"],
            "signature_claims": manifest["signature"]["claims"],
            "redaction": manifest["redaction"],
        }
        signed_bytes = canonical_json(signed_header).encode("utf-8")
        claims = manifest["signature"]["claims"]
        manifest["signature"] = {
            **claims,
            "claims": claims,
            "value_b64": sign_attestation(
                signed_bytes, key_file["private_b64"], key_file["algorithm"]
            ),
            "signed_over": hashlib.sha256(signed_bytes).hexdigest(),
        }
        path.write_text(json.dumps(manifest, indent=2, sort_keys=True))

        result = verify_bundle(built)
        assert not result.ok
        door = next(c for c in result.checks if c.name == "redaction")
        assert not door.ok
        assert "which the summary does not declare" in door.detail

    def test_the_verifiers_mirrors_stay_pinned_to_the_producer(
        self,
    ) -> None:
        from paa.attest.verify import (
            _REDACTION_SCHEMA,
            _REDACTION_TARGETS,
            _REDACTION_V,
        )

        assert _REDACTION_SCHEMA == REDACTION_SCHEMA
        assert _REDACTION_V == REDACTION_V
        assert _REDACTION_TARGETS == TARGETS


# ---------------------------------------------------------------------------
# The CLI door
# ---------------------------------------------------------------------------


class TestTheCliDoor:
    def _rules_file(self, tmp_path: Path) -> Path:
        path = tmp_path / "redact.json"
        path.write_text(
            json.dumps(
                {
                    "schema": REDACTION_SCHEMA,
                    "rules": [
                        {
                            "id": "aws-transcript",
                            "target": "transcript",
                            "pattern": "AKIA[0-9A-Z]{16}",
                            "reason": "operator scrubbed provider keys",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        return path

    def test_attest_build_redact_then_verify_warns_without_leaking(
        self, git_ws: Path, tmp_path: Path, key: Path, monkeypatch
    ) -> None:
        from typer.testing import CliRunner

        from paa.cli.main import app

        runner = CliRunner()
        monkeypatch.setenv("COLUMNS", "220")
        evidence = _transcript_bundle(git_ws, "leak", stdout=f"key={CANARY}\n")

        out = tmp_path / "bundle"
        result = runner.invoke(
            app,
            [
                "attest", "build",
                "--workspace", str(git_ws),
                "--goal", "ship the feature",
                "--test-bundle", str(evidence),
                "--redact", str(self._rules_file(tmp_path)),
                "--out", str(out),
            ],
        )
        assert result.exit_code == 0, result.output
        assert "redaction: 1 omission(s) under 1 rule(s)" in result.output
        assert "not proof that no activity occurred" in result.output
        assert CANARY not in result.output

        for path in _every_bundle_file(out):
            assert CANARY not in path.read_bytes().decode("utf-8", "replace")

        verdict = runner.invoke(app, ["verify", str(out)])
        # VERIFIED_WITH_WARNINGS — the honest state for a redacted bundle.
        assert verdict.exit_code == 3, verdict.output
        assert "redacted before signing" in verdict.output
        assert "not proof that no activity occurred" in verdict.output
        assert CANARY not in verdict.output

    def test_the_json_door_carries_the_signed_summary(
        self, git_ws: Path, tmp_path: Path, key: Path, monkeypatch
    ) -> None:
        from typer.testing import CliRunner

        from paa.cli.main import app

        runner = CliRunner()
        monkeypatch.setenv("COLUMNS", "220")
        evidence = _transcript_bundle(git_ws, "leak", stdout=f"key={CANARY}\n")

        result = runner.invoke(
            app,
            [
                "attest", "build",
                "--workspace", str(git_ws),
                "--goal", "ship the feature",
                "--test-bundle", str(evidence),
                "--redact", str(self._rules_file(tmp_path)),
                "--out", str(tmp_path / "bundle"),
                "--json",
            ],
        )
        assert result.exit_code == 0, result.output
        payload = json.loads(result.output[result.output.index("{"):])
        assert payload["redaction"]["schema"] == REDACTION_SCHEMA
        assert payload["redaction"]["v"] == 1
        assert payload["redaction"]["omissions"][0]["rule"] == "aws-transcript"
        assert CANARY not in result.output

    def test_a_missing_rules_file_is_a_refusal_not_a_traceback(
        self, git_ws: Path, tmp_path: Path, key: Path, monkeypatch
    ) -> None:
        from typer.testing import CliRunner

        from paa.cli.main import app

        runner = CliRunner()
        monkeypatch.setenv("COLUMNS", "220")
        result = runner.invoke(
            app,
            [
                "attest", "build",
                "--workspace", str(git_ws),
                "--goal", "ship the feature",
                "--redact", str(tmp_path / "no-such-rules.json"),
            ],
        )
        assert result.exit_code == 2
        assert "attest refused" in result.output
        assert "could not be read" in result.output
        assert "Traceback" not in result.output

    def test_a_malformed_rules_document_is_a_refusal(
        self, git_ws: Path, tmp_path: Path, key: Path, monkeypatch
    ) -> None:
        from typer.testing import CliRunner

        from paa.cli.main import app

        runner = CliRunner()
        monkeypatch.setenv("COLUMNS", "220")
        bad = tmp_path / "bad.json"
        bad.write_text(json.dumps({"schema": "nope/1", "rules": []}), encoding="utf-8")
        result = runner.invoke(
            app,
            [
                "attest", "build",
                "--workspace", str(git_ws),
                "--goal", "ship the feature",
                "--redact", str(bad),
            ],
        )
        assert result.exit_code == 2
        assert "attest refused" in result.output
        assert "paa-redaction-rules/1" in result.output
        assert "Traceback" not in result.output
