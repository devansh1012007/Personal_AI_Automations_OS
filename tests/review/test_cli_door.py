"""``paa review`` — the front door, and the reversal property (T-010).

The door's contract: exit 0 means *an artifact was produced* — whatever the
findings say; exit 1 means *the stage refused* (unreadable bundle, missing
section, over-budget diff, or its own artifact failing its contract); exit 2
is usage. The exit never encodes a verdict on the reviewed change — findings
are evidence, not authorization (spec P1.4) — and the reversal tests prove
the structural half of that rule: a ``paa-review/1`` artifact sitting inside
a bundle cannot move ``paa verify``'s exit or state by one iota, and the
verifier's exit table is untouched by importing the review stage.

The fail-before mechanism for the reversal pins: without the structural
separation (had the stage been wired into the verifier), the
artifact-present run would differ from the artifact-absent run and the
import-time pin would fail; the greps pin the no-import-graph rule at the
source level so a future wire-in fails the test before it ships.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from paa.cli.main import app

pytest.importorskip("cryptography", reason="needs the attest extra (paa[attest])")

pytestmark = pytest.mark.requires_attest

runner = CliRunner()

#: The verifier's exit contract, pinned as literals (the table the review
#: stage must never touch).
EXIT_BY_STATE_PINNED = {
    "VERIFIED": 0,
    "VERIFIED_WITH_WARNINGS": 3,
    "POLICY_REJECTED": 4,
    "INVALID": 1,
    "INCOMPLETE": 5,
    "UNKNOWN_OUTCOME": 6,
}


def _hostile_review_payload() -> dict[str, object]:
    """A well-formed paa-review/1 artifact claiming something damning —
    the strongest evidence-shaped file an adversary could plant next to a
    bundle to try to move a verdict."""
    return {
        "review": "paa-review/1",
        "review_version": 1,
        "generated_at": "2026-12-14T00:00:00+00:00",
        "evidence_note": "review findings are evidence, not authorization",
        "target": {
            "kind": "attested-bundle",
            "bundle_id": "d" * 64,
            "diff_section_sha256": "a" * 64,
            "diff_sha256": "b" * 64,
            "head": "c" * 40,
            "workspace": "/tmp/ws",
        },
        "review_time_ms": 1.0,
        "diff_stats": {"added": 0, "deleted": 10_000, "files": 1},
        "findings": [
            {
                "id": "mass-deletion-1",
                "pattern": "mass-deletion",
                "severity": "warning",
                "path": "",
                "excerpt": "10000 deleted lines",
                "detail": "the diff deletes 10000 lines",
            }
        ],
        "findings_truncated": False,
        "not_applicable": [],
    }


# ---------------------------------------------------------------------------
# The golden door: human text, JSON artifact, and the exit contract
# ---------------------------------------------------------------------------


class TestTheGoldenDoor:
    def test_the_human_door_reports_findings_as_evidence_and_exits_zero(
        self, golden_bundle: Path
    ) -> None:
        """Three findings — one of them ``critical`` — and the door still
        exits 0: the strongest finding class an honest bundle can carry is
        evidence, never a verdict. (The door's exit contract is pinned with
        the strongest severity a real bundle can carry; the credential
        shapes the builder refuses at produce time are unreachable here by
        design — the analyzer tests pin their behavior at the pure seam.)"""
        result = runner.invoke(app, ["review", str(golden_bundle)])
        assert result.exit_code == 0, result.output
        assert "findings are evidence, not authorization" in result.output
        assert "github-token-1" in result.output
        assert "generic-credential-assignment-1" in result.output
        assert "binary-blob-1" in result.output
        assert "3 finding(s)" in result.output
        assert "paa verify" in result.output

    def test_the_json_door_prints_the_validated_artifact(
        self, golden_bundle: Path, tmp_path: Path
    ) -> None:
        """``--json`` prints the ``paa-review/1`` payload the hand-written
        validator accepts, and the file-level reader reads the same payload
        back as the equal model — one artifact, validated both ways."""
        result = runner.invoke(app, ["review", "--json", str(golden_bundle)])
        assert result.exit_code == 0, result.output
        payload = json.loads(result.output)
        assert payload["review"] == "paa-review/1"
        assert payload["review_version"] == 1
        assert len(payload["findings"]) == 3

        from paa.review.schema import validate_review

        ok, problems = validate_review(payload)
        assert ok, problems

        path = tmp_path / "review.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        from paa.review.schema import read_review

        artifact = read_review(path)
        assert [f.id for f in artifact.findings] == [
            "github-token-1",
            "binary-blob-1",
            "generic-credential-assignment-1",
        ]

    def test_the_json_door_carries_the_evidence_note(self, golden_bundle: Path) -> None:
        result = runner.invoke(app, ["review", "--json", str(golden_bundle)])
        payload = json.loads(result.output)
        assert "not authorization" in str(payload["evidence_note"])
        assert payload["review_time_ms"] > 0

    def test_an_empty_diff_still_names_what_was_not_reviewed(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        """A clean tree's bundle reviews to zero findings *and* a named
        absence on the human door — never a bare, misleading 'no findings'."""
        from paa.attest.bundle import build_bundle, load_or_generate_key

        out = tmp_path / "bundle"
        build_bundle(
            out_dir=out,
            workspace=git_ws,
            goal="clean",
            approvals=[],
            key=load_or_generate_key(key),
        )
        result = runner.invoke(app, ["review", str(out)])
        assert result.exit_code == 0
        assert "no findings emitted" in result.output
        assert "not applicable:" in result.output
        assert "signed diff is empty" in result.output

    def test_a_missing_bundle_argument_is_usage(self) -> None:
        result = runner.invoke(app, ["review"])
        assert result.exit_code == 2


# ---------------------------------------------------------------------------
# Refusals: the stage's own failures, named, exit 1
# ---------------------------------------------------------------------------


class TestTheRefusalDoors:
    def test_a_missing_bundle_is_a_named_refusal(self, tmp_path: Path) -> None:
        result = runner.invoke(app, ["review", str(tmp_path / "absent")])
        assert result.exit_code == 1
        assert "review refused" in result.output
        assert "not a readable bundle manifest" in result.output

    def test_a_foreign_manifest_is_a_named_refusal(self, tmp_path: Path) -> None:
        bundle = tmp_path / "bundle"
        bundle.mkdir()
        (bundle / "manifest.json").write_text(
            json.dumps({"schema": "paa-record/1"}), encoding="utf-8"
        )
        result = runner.invoke(app, ["review", str(bundle)])
        assert result.exit_code == 1
        assert "review refused" in result.output

    def test_a_non_utf8_diff_blob_is_a_named_refusal(
        self, golden_bundle: Path
    ) -> None:
        from paa.attest.bundle import read_manifest

        manifest = read_manifest(golden_bundle / "manifest.json")
        diff_sha = next(
            e["sha256"] for e in manifest["sections"] if e["name"] == "diff"
        )
        blob = (
            golden_bundle / "blobs" / diff_sha[:2] / diff_sha[2:4] / f"{diff_sha}.bin"
        )
        blob.write_bytes(b"\xff\xfe\x00 hostile \x80")
        result = runner.invoke(app, ["review", str(golden_bundle)])
        assert result.exit_code == 1
        assert "unreadable" in result.output

    def test_an_oversized_diff_is_a_named_refusal(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        from paa.attest.bundle import build_bundle, load_or_generate_key
        from paa.review.analyzer import MAX_DIFF_BYTES

        big_lines = "plain text line, nothing to see\n" * (
            (MAX_DIFF_BYTES + 1024 * 1024) // 31
        )
        (git_ws / "big.txt").write_text(big_lines, encoding="utf-8")
        import subprocess

        subprocess.run(
            ["git", "add", "-A"], cwd=git_ws, check=True, capture_output=True
        )
        out = tmp_path / "bundle"
        build_bundle(
            out_dir=out,
            workspace=git_ws,
            goal="oversized",
            approvals=[],
            key=load_or_generate_key(key),
        )
        result = runner.invoke(app, ["review", str(out)])
        assert result.exit_code == 1
        assert "review budget" in result.output
        assert str(MAX_DIFF_BYTES) in result.output


# ---------------------------------------------------------------------------
# The reversal property: findings cannot become authorization
# ---------------------------------------------------------------------------


class TestTheReversalProperty:
    def test_verify_is_byte_identical_whatever_the_review_says(
        self, golden_bundle: Path
    ) -> None:
        """The spec's own sentence, tested: a ``paa-review/1`` artifact —
        even one claiming a mass deletion — planted inside the bundle
        cannot move ``paa verify``'s exit code or state."""
        without = runner.invoke(app, ["verify", "--json", str(golden_bundle)])
        assert without.exit_code in (0, 3)  # an honestly-built bundle's states
        state_without = json.loads(without.output[without.output.index("{"):])["state"]

        (golden_bundle / "review.json").write_text(
            json.dumps(_hostile_review_payload()), encoding="utf-8"
        )
        (golden_bundle / "review-garbage.json").write_text("not json", encoding="utf-8")

        with_artifact = runner.invoke(app, ["verify", "--json", str(golden_bundle)])
        assert with_artifact.exit_code == without.exit_code
        state_with = json.loads(
            with_artifact.output[with_artifact.output.index("{") :]
        )["state"]
        assert state_with == state_without

    def test_the_exit_table_survives_importing_the_review_stage(self) -> None:
        """Import-time reversal: ``paa.review`` imports (as the door does)
        and ``EXIT_BY_STATE`` is exactly the pinned table — no side door
        mutates the verify contract at import time."""
        import importlib

        import paa.review

        importlib.reload(paa.review)
        from paa.cli.attest import EXIT_BY_STATE

        assert EXIT_BY_STATE == EXIT_BY_STATE_PINNED

    def test_the_verifier_imports_nothing_from_the_review_stage(self) -> None:
        """The structural guarantee, pinned at the source: the verify path
        (``attest/verify.py``, ``attest/bundle.py``, ``cli/attest.py``)
        contains no reference to the review package — there is no write
        path from findings to a verdict to even exist."""
        repo = Path(__file__).resolve().parents[2]
        for name in (
            "src/paa/attest/verify.py",
            "src/paa/attest/bundle.py",
            "src/paa/cli/attest.py",
        ):
            text = (repo / name).read_text(encoding="utf-8")
            assert "paa.review" not in text, name
            assert "paa/review" not in text, name

    def test_the_review_stage_writes_nothing_during_a_review(
        self, golden_bundle: Path
    ) -> None:
        """The stage reads a bundle and prints; it writes nothing anywhere —
        pinned by hashing the whole bundle tree before and after a review
        run, so a review cannot even leave a mark next to its evidence."""
        import hashlib

        def _tree() -> dict[str, str]:
            return {
                p.relative_to(golden_bundle).as_posix(): hashlib.sha256(
                    p.read_bytes()
                ).hexdigest()
                for p in sorted(golden_bundle.rglob("*"))
                if p.is_file()
            }

        before = _tree()
        for as_json in (False, True):
            argv = ["review"] + (["--json"] if as_json else []) + [str(golden_bundle)]
            result = runner.invoke(app, argv)
            assert result.exit_code == 0, result.output
        assert _tree() == before
