"""``paa.review.model.from_attested_bundle`` — the builder under test (T-010).

The contract under test: given a real attested bundle, the builder reads the
**signed diff section** through the verifier's own read seam and verifies the
blob's bytes against the manifest-declared ``sha256`` before trusting the
parsed JSON (the exact final diff — never a live recompute, never a
tampered blob reviewed as if signed), runs the deterministic analyzer over
the diff *text*, and returns the ``paa-review/1`` model with the diff
identity it reviewed and its own wall time. Every foreseen hostile shape is
a structured :class:`ReviewRefused` naming what is wrong — a missing or
foreign manifest, a bundle that declares no diff section, an absent or
non-UTF-8 section blob, a section whose bytes do not verify, a lone-
surrogate escape in the section JSON, a diff over the review budget — never
a traceback, never a reinterpretation, and never a verdict about the
reviewed change.

**On FAIL BEFORE**: the module tests NEW files, so a literal FAIL BEFORE is
impossible; the pins (the golden diff's exact findings, the refusal
sentences) are the enforcement. The fail-before *mechanism* for the identity
pins is stated in each test: the artifact's diff identity is recomputed
independently from the bundle on disk and the two must agree, so a builder
that reviewed anything but the signed section fails the pin.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from paa.attest.bundle import read_manifest
from paa.attest.verify import read_section
from paa.review.model import ReviewRefused, from_attested_bundle, review_payload
from paa.review.schema import validate_review

pytest.importorskip("cryptography", reason="needs the attest extra (paa[attest])")

pytestmark = pytest.mark.requires_attest


def _git(ws: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=ws, check=True, capture_output=True)


def _diff_section_sha(bundle: Path) -> str:
    manifest = read_manifest(bundle / "manifest.json")
    return next(
        entry["sha256"] for entry in manifest["sections"] if entry["name"] == "diff"
    )


def _rewrite_diff_section(bundle: Path, new_diff: str) -> None:
    """Replace the diff section's text *and* re-address the bundle so its
    integrity verifies again: the blob is rewritten at its own content
    address and the manifest re-declares that digest. Whatever defect the
    new text carries is then the ONLY one in the bundle — the class under
    test, not a digest mismatch."""
    old_sha = _diff_section_sha(bundle)
    blob = bundle / "blobs" / old_sha[:2] / old_sha[2:4] / f"{old_sha}.bin"
    section = json.loads(blob.read_text(encoding="utf-8"))
    section["git"]["diff"] = new_diff
    raw = json.dumps(section).encode("utf-8")
    new_sha = hashlib.sha256(raw).hexdigest()
    blob.unlink()
    new_blob = bundle / "blobs" / new_sha[:2] / new_sha[2:4] / f"{new_sha}.bin"
    new_blob.parent.mkdir(parents=True, exist_ok=True)
    new_blob.write_bytes(raw)
    manifest_path = bundle / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in manifest["sections"]:
        if entry.get("name") == "diff":
            entry["sha256"] = new_sha
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


# ---------------------------------------------------------------------------
# The golden review: findings match the analyzer's expected output exactly
# ---------------------------------------------------------------------------


class TestTheGoldenReview:
    def test_the_golden_bundle_yields_the_pinned_findings(
        self, golden_bundle: Path, golden_ws: Path
    ) -> None:
        """Acceptance criterion 1: over the known golden change the artifact
        carries exactly the analyzer's expected output — git sorts the diff
        by path, so app.py's critical token finding comes first, then
        blob.bin's binary marker, then settings.py's generic assignment —
        each with its severity, path and inert excerpt."""
        result = from_attested_bundle(golden_bundle)
        assert [(f.id, f.pattern, f.severity, f.path) for f in result.findings] == [
            ("github-token-1", "github-token", "critical", "app.py"),
            ("binary-blob-1", "binary-blob", "warning", "blob.bin"),
            (
                "generic-credential-assignment-1",
                "generic-credential-assignment",
                "warning",
                "settings.py",
            ),
        ]
        assert result.findings[0].excerpt == 'refresh = "ghr_' + "A" * 24 + '"'
        assert result.findings[1].excerpt == (
            "Binary files /dev/null and b/blob.bin differ"
        )
        assert result.findings[2].excerpt == 'db_private_key = "0123456789abcdef0123"'
        assert result.diff_stats == {
            "added": 2,
            "deleted": 0,
            "files": 3,
            "findings_total": 3,
        }
        assert result.findings_truncated is False
        assert result.not_applicable == []

    def test_the_artifact_names_the_signed_section_it_reviewed(
        self, golden_bundle: Path
    ) -> None:
        """The identity pin, recomputed independently: the artifact's
        ``diff_section_sha256`` is the manifest's own declaration, and its
        ``diff_sha256`` is the digest of the exact bytes ``read_section``
        hands back — the artifact reviewed *that* section, not some other
        diff. A builder that read anything else fails this test."""
        result = from_attested_bundle(golden_bundle)
        manifest = read_manifest(golden_bundle / "manifest.json")
        declared = {
            entry["name"]: entry["sha256"]
            for entry in manifest["sections"]
        }
        assert result.target.bundle_id == manifest["bundle_id"]
        assert result.target.diff_section_sha256 == declared["diff"]
        section = read_section(golden_bundle, declared["diff"])
        assert section is not None
        diff_text = str(section["git"]["diff"])
        assert result.target.diff_sha256 == hashlib.sha256(
            diff_text.encode("utf-8")
        ).hexdigest()
        assert result.target.head == str(section["git"]["head"])
        assert result.target.workspace == str(section["workspace"])

    def test_the_review_time_is_measured_at_the_seam(
        self, golden_bundle: Path
    ) -> None:
        """``review_time_ms`` is T-012's cost metric: present, positive, and
        small (the seam is a read plus one linear scan)."""
        result = from_attested_bundle(golden_bundle)
        assert result.review_time_ms > 0.0
        assert result.review_time_ms < 60_000.0

    def test_two_reviews_of_one_bundle_agree_except_their_clock(
        self, golden_bundle: Path
    ) -> None:
        """Determinism at the builder seam: the findings, the identity and
        the stats are identical across runs; only ``generated_at`` and the
        measured wall time may differ."""
        one = from_attested_bundle(golden_bundle)
        two = from_attested_bundle(golden_bundle)
        assert one.findings == two.findings
        assert one.target == two.target
        assert one.diff_stats == two.diff_stats
        assert one.not_applicable == two.not_applicable

    def test_the_builder_output_validates_its_own_contract(
        self, golden_bundle: Path
    ) -> None:
        payload = review_payload(from_attested_bundle(golden_bundle))
        ok, problems = validate_review(payload)
        assert ok, problems


# ---------------------------------------------------------------------------
# Honesty: the named absences
# ---------------------------------------------------------------------------


class TestTheNamedAbsences:
    def test_an_empty_signed_diff_is_a_named_absence(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        """A clean tree builds a bundle whose diff text is empty; the
        artifact says what it did NOT review, instead of silently returning
        zero findings (which would read as 'checked, nothing there')."""
        from paa.attest.bundle import build_bundle, load_or_generate_key

        out = tmp_path / "bundle"
        build_bundle(
            out_dir=out,
            workspace=git_ws,
            goal="the clean tree",
            approvals=[],
            key=load_or_generate_key(key),
        )
        result = from_attested_bundle(out)
        assert result.findings == []
        assert len(result.not_applicable) == 1
        assert "signed diff is empty" in result.not_applicable[0]

    def test_a_git_unavailable_bundle_is_a_named_absence(
        self, tmp_path: Path, key: Path
    ) -> None:
        """A workspace that is not a git repo builds a bundle with an
        honest ``available=False`` git block; the artifact names that the
        empty diff is not evidence of a clean tree."""
        from paa.attest.bundle import build_bundle, load_or_generate_key

        ws = tmp_path / "plain"
        ws.mkdir()
        (ws / "file.txt").write_text("content\n", encoding="utf-8")
        out = tmp_path / "bundle"
        build_bundle(
            out_dir=out,
            workspace=ws,
            goal="no git here",
            approvals=[],
            key=load_or_generate_key(key),
        )
        result = from_attested_bundle(out)
        assert result.findings == []
        assert any("git was unavailable" in note for note in result.not_applicable)


# ---------------------------------------------------------------------------
# Structured refusals: every hostile shape, by name
# ---------------------------------------------------------------------------


class TestTheStructuredRefusals:
    def test_a_missing_bundle_directory_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(ReviewRefused, match="not a readable bundle manifest"):
            from_attested_bundle(tmp_path / "absent")

    def test_a_foreign_manifest_is_refused(self, tmp_path: Path) -> None:
        bundle = tmp_path / "bundle"
        bundle.mkdir()
        (bundle / "manifest.json").write_text(
            json.dumps({"schema": "paa-record/1"}), encoding="utf-8"
        )
        with pytest.raises(ReviewRefused, match="not a readable bundle manifest"):
            from_attested_bundle(bundle)

    def test_a_non_json_manifest_is_refused(self, tmp_path: Path) -> None:
        bundle = tmp_path / "bundle"
        bundle.mkdir()
        (bundle / "manifest.json").write_text("not json at all", encoding="utf-8")
        with pytest.raises(ReviewRefused, match="not a readable bundle manifest"):
            from_attested_bundle(bundle)

    def test_a_manifest_without_sections_is_refused(self, tmp_path: Path) -> None:
        bundle = tmp_path / "bundle"
        bundle.mkdir()
        (bundle / "manifest.json").write_text(
            json.dumps({"schema": "paa-attest-bundle/1", "bundle_id": "x"}),
            encoding="utf-8",
        )
        with pytest.raises(ReviewRefused, match="no sections array"):
            from_attested_bundle(bundle)

    def test_a_manifest_without_a_diff_section_is_refused(
        self, tmp_path: Path
    ) -> None:
        bundle = tmp_path / "bundle"
        bundle.mkdir()
        (bundle / "manifest.json").write_text(
            json.dumps(
                {
                    "schema": "paa-attest-bundle/1",
                    "bundle_id": "x",
                    "sections": [{"name": "mandate", "sha256": "a" * 64}],
                }
            ),
            encoding="utf-8",
        )
        with pytest.raises(ReviewRefused, match="no diff section"):
            from_attested_bundle(bundle)

    def test_a_missing_section_blob_is_refused(self, golden_bundle: Path) -> None:
        diff_sha = _diff_section_sha(golden_bundle)
        blob = golden_bundle / "blobs" / diff_sha[:2] / diff_sha[2:4] / f"{diff_sha}.bin"
        blob.unlink()
        with pytest.raises(ReviewRefused, match="unreadable"):
            from_attested_bundle(golden_bundle)

    def test_a_non_utf8_section_blob_is_refused(self, golden_bundle: Path) -> None:
        """The hostile byte class, through the real seam: the diff blob's
        bytes are replaced with invalid UTF-8; the read seam cannot
        distinguish 'absent' from 'not UTF-8 JSON', and the refusal names
        exactly that ambiguity."""
        diff_sha = _diff_section_sha(golden_bundle)
        blob = golden_bundle / "blobs" / diff_sha[:2] / diff_sha[2:4] / f"{diff_sha}.bin"
        blob.write_bytes(b"\xff\xfe\x00 not json \x80")
        with pytest.raises(ReviewRefused, match="unreadable"):
            from_attested_bundle(golden_bundle)

    def test_a_diff_over_the_budget_is_refused_through_the_real_seam(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        """The load/hostile boundary through the whole path: a real bundle
        whose diff is over the analyzer's 16 MiB review budget (and under
        the verifier's 64 MiB blob cap, so the budget is reachable) is a
        structured refusal naming both the size and the cap."""
        from paa.attest.bundle import build_bundle, load_or_generate_key
        from paa.review.analyzer import MAX_DIFF_BYTES

        big_lines = "line of plain text with nothing in it\n" * (
            (MAX_DIFF_BYTES + 1024 * 1024) // 38
        )
        (git_ws / "big.txt").write_text(big_lines, encoding="utf-8")
        _git(git_ws, "add", "-A")
        out = tmp_path / "bundle"
        build_bundle(
            out_dir=out,
            workspace=git_ws,
            goal="the oversized diff",
            approvals=[],
            key=load_or_generate_key(key),
        )
        manifest = read_manifest(out / "manifest.json")
        diff_sha = next(
            entry["sha256"] for entry in manifest["sections"] if entry["name"] == "diff"
        )
        section = read_section(out, diff_sha)
        assert section is not None
        encoded = len(str(section["git"]["diff"]).encode("utf-8"))
        assert MAX_DIFF_BYTES < encoded <= 64 * 1024 * 1024
        with pytest.raises(ReviewRefused, match="review budget") as excinfo:
            from_attested_bundle(out)
        assert str(MAX_DIFF_BYTES) in str(excinfo.value)

    def test_a_tampered_diff_section_is_refused_naming_the_digest_mismatch(
        self, golden_bundle: Path
    ) -> None:
        """The T-W4-001 class: a JSON-preserving tamper — ``git.diff``
        rewritten inside the blob at its content-addressed path — must
        never be reviewed as if it were the signed section. The builder
        verifies the blob's bytes against the manifest-declared ``sha256``
        (the manifest's section digests are the signed chain, so bytes that
        disagree with the declaration are a tamper) and refuses by name:
        the artifact's ``diff_section_sha256`` identity claim stays true."""
        declared = _diff_section_sha(golden_bundle)
        blob = golden_bundle / "blobs" / declared[:2] / declared[2:4] / f"{declared}.bin"
        section = json.loads(blob.read_text(encoding="utf-8"))
        tampered = str(section["git"]["diff"]).replace("app.py", "evil.py")
        assert tampered != str(section["git"]["diff"])
        section["git"]["diff"] = tampered
        blob.write_text(json.dumps(section), encoding="utf-8")
        with pytest.raises(ReviewRefused, match="does not verify") as excinfo:
            from_attested_bundle(golden_bundle)
        message = str(excinfo.value)
        assert declared[:12] in message
        assert "sha256" in message

    def test_a_lone_surrogate_escape_in_the_section_is_a_named_refusal(
        self, golden_bundle: Path
    ) -> None:
        """The R-W4-003 class, isolated: a *valid* UTF-8 JSON section
        carrying a lone-surrogate escape (``\\ud800``) parses cleanly
        through the read seam and its integrity verifies — so neither the
        unreadable-blob nor the digest refusal fires — and the stage must
        still land as a structured :class:`ReviewRefused`, never the
        raw ``UnicodeEncodeError`` traceback the unguarded
        ``diff_text.encode('utf-8')`` used to raise."""
        _rewrite_diff_section(
            golden_bundle,
            'diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n'
            '@@ -0,0 +1 @@\n+token = "\ud800"\n',
        )
        with pytest.raises(ReviewRefused) as excinfo:
            from_attested_bundle(golden_bundle)
        message = str(excinfo.value)
        assert "not UTF-8 encodable" in message
        assert "surrogate" in message


# ---------------------------------------------------------------------------
# Load: the truncation contract over a real bundle
# ---------------------------------------------------------------------------


class TestTheTruncationContract:
    def test_a_finding_flood_is_truncated_and_named(
        self, git_ws: Path, tmp_path: Path, key: Path
    ) -> None:
        """520 binary files produce 520 findings; the artifact carries
        exactly the 512-finding budget with ``findings_truncated`` set — a
        named truncation, never a silent drop."""
        from paa.attest.bundle import build_bundle, load_or_generate_key
        from paa.review.model import MAX_FINDINGS

        for i in range(MAX_FINDINGS + 8):
            (git_ws / f"f{i:03d}.bin").write_bytes(bytes([0, i % 256, 1, 2]))
        _git(git_ws, "add", "-A")
        out = tmp_path / "bundle"
        build_bundle(
            out_dir=out,
            workspace=git_ws,
            goal="the finding flood",
            approvals=[],
            key=load_or_generate_key(key),
        )
        result = from_attested_bundle(out)
        assert len(result.findings) == MAX_FINDINGS
        assert result.findings_truncated is True
        assert all(f.pattern == "binary-blob" for f in result.findings)
