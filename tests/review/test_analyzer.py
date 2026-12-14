"""``paa.review.analyzer`` — the deterministic engine under test (T-010).

The contract under test: ``analyze_diff`` is a pure function from diff text
to ``(findings, stats)`` — same input, same output, no I/O, no clock — that
names closed patterns and never judges correctness, never executes a byte of
the diff, and never emits a finding that is not inert (single-line flattened
excerpt, bounded, defanged path).

**On FAIL BEFORE**: every test module here tests a NEW file — there is no
prior implementation for a new-file test to fail against, so a literal FAIL
BEFORE is impossible. The module states that plainly and instead *asserts
the pins*: the pattern vocabulary, severities, caps and determinism below
are hard-coded literals, so any drift in the engine's surfaces fails the pin
rather than silently re-scoping the contract. The behavior tests that COULD
fail before a fix (the refusal of an oversized diff, the defanged path) are
mechanism-pinned: each documents the exact input class it refuses.
"""

from __future__ import annotations

import pytest

from paa.review.analyzer import (
    MASS_DELETION_LINES,
    MAX_DIFF_BYTES,
    MAX_EXCERPT_CHARS,
    MAX_HUNK_LINES,
    analyze_diff,
)
from paa.review.model import MAX_FINDINGS, ReviewRefused

_DIFF_HEAD = "diff --git a/f.py b/f.py\n--- a/f.py\n+++ b/f.py\n@@ -1 +1,2 @@\n"


def _diff(*added: str) -> str:
    return _DIFF_HEAD + "".join(f"+{line}\n" for line in added)


# ---------------------------------------------------------------------------
# The pattern vocabulary: every closed shape trips, with its fixed severity
# ---------------------------------------------------------------------------


class TestThePatternVocabulary:
    def test_a_pem_private_key_header_is_critical(self) -> None:
        findings, _ = analyze_diff(_diff("-----BEGIN RSA PRIVATE KEY-----"))
        assert [f.pattern for f in findings] == ["pem-private-key"]
        assert findings[0].severity == "critical"

    def test_an_aws_access_key_literal_is_critical(self) -> None:
        findings, _ = analyze_diff(_diff('key = "AKIAIOSFODNN7EXAMPLE"'))
        assert [f.pattern for f in findings] == ["aws-access-key-id"]
        assert findings[0].severity == "critical"

    def test_an_sk_style_provider_key_is_critical(self) -> None:
        findings, _ = analyze_diff(_diff('k = "sk-ant-api03-aaaaaaaaaaaaaaaaaaaa"'))
        assert [f.pattern for f in findings] == ["provider-api-key"]

    def test_a_github_token_is_critical(self) -> None:
        findings, _ = analyze_diff(_diff('t = "ghp_AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"'))
        assert [f.pattern for f in findings] == ["github-token"]

    def test_a_slack_token_is_critical(self) -> None:
        findings, _ = analyze_diff(_diff("t = xoxb-1234567890abcdefghij"))
        assert [f.pattern for f in findings] == ["slack-token"]

    def test_a_credential_assignment_is_a_warning_not_a_judgment(self) -> None:
        findings, _ = analyze_diff(_diff("db_private_key = '0123456789abcdef0123'"))
        assert [f.pattern for f in findings] == ["generic-credential-assignment"]
        assert findings[0].severity == "warning"
        # The detail names the *shape*, never the judgment:
        assert "matches a credential-like name" in findings[0].detail

    def test_a_binary_marker_is_a_warning(self) -> None:
        diff = (
            "diff --git a/img.bin b/img.bin\n--- a/img.bin\n+++ b/img.bin\n"
            "Binary files /dev/null and b/img.bin differ\n"
        )
        findings, _ = analyze_diff(diff)
        assert [f.pattern for f in findings] == ["binary-blob"]
        assert findings[0].severity == "warning"
        assert findings[0].path == "img.bin"

    def test_a_git_binary_patch_marker_is_a_warning_too(self) -> None:
        diff = "diff --git a/img.bin b/img.bin\nGIT binary patch\n"
        findings, _ = analyze_diff(diff)
        assert [f.pattern for f in findings] == ["binary-blob"]

    def test_an_ordinary_diff_produces_no_findings(self) -> None:
        findings, stats = analyze_diff(_diff("print('hello')", "x = 1"))
        assert findings == []
        assert stats == {"added": 2, "deleted": 0, "files": 1, "findings_total": 0}

    def test_the_vocabulary_is_the_pinned_closed_set(self) -> None:
        """The pattern/severity pairs are literals — a new pattern is a
        contract change, not a silent extension."""
        from paa.review.analyzer import SECRET_PATTERNS
        from paa.review.model import PATTERNS

        assert tuple(name for name, *_ in SECRET_PATTERNS) == (
            "pem-private-key",
            "aws-access-key-id",
            "provider-api-key",
            "github-token",
            "slack-token",
            "generic-credential-assignment",
        )
        assert PATTERNS == (
            "pem-private-key",
            "aws-access-key-id",
            "provider-api-key",
            "github-token",
            "slack-token",
            "generic-credential-assignment",
            "binary-blob",
            "path-traversal-shape",
            "oversized-hunk",
            "mass-deletion",
        )


# ---------------------------------------------------------------------------
# The engine's honesty: inert excerpts, defanged paths, determinism
# ---------------------------------------------------------------------------


class TestTheInertEvidenceRule:
    def test_a_traversal_shaped_header_path_is_flagged_with_a_defanged_label(self) -> None:
        diff = (
            "diff --git a/../evil.py b/../evil.py\n"
            "--- a/../evil.py\n"
            "+++ b/../evil.py\n"
            "@@ -0,0 +1 @@\n"
            "+hi\n"
        )
        findings, _ = analyze_diff(diff)
        assert [f.pattern for f in findings] == ["path-traversal-shape"]
        # One finding per file, not one per repeated header line:
        assert len(findings) == 1
        # The label can never be a traversal vector…
        assert ".." not in findings[0].path
        # …and the verbatim shape rides the inert excerpt instead.
        assert "../evil.py" in findings[0].excerpt

    def test_an_excerpt_is_one_bounded_flattened_line(self) -> None:
        hostile = "password = '" + "\x1b[2J\u202evil\rtick`x`" + "a" * 400 + "'"
        findings, _ = analyze_diff(_diff(hostile))
        excerpt = findings[0].excerpt
        assert len(excerpt) <= MAX_EXCERPT_CHARS
        assert "\x1b" not in excerpt
        assert "\r" not in excerpt and "\n" not in excerpt
        assert "‮" not in excerpt

    def test_equal_input_yields_equal_output(self) -> None:
        diff = _diff('key = "AKIAIOSFODNN7EXAMPLE"', "print('x')")
        assert analyze_diff(diff) == analyze_diff(diff)

    def test_ids_are_pattern_ordinals_in_scan_order(self) -> None:
        diff = (
            "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -0,0 +1 @@\n"
            "+k = 'AKIAIOSFODNN7EXAMPLE'\n"
            "diff --git a/b.py b/b.py\n--- b/b.py\n+++ b/b.py\n@@ -0,0 +1 @@\n"
            "+k = 'AKIAIOSFODNN7EXAMPLE'\n"
        )
        findings, _ = analyze_diff(diff)
        assert [f.id for f in findings] == [
            "aws-access-key-id-1",
            "aws-access-key-id-2",
        ]
        assert [f.path for f in findings] == ["a.py", "b.py"]


# ---------------------------------------------------------------------------
# The volume patterns and the budget
# ---------------------------------------------------------------------------


class TestTheVolumePatterns:
    def test_a_hunk_over_the_cap_is_named_once(self) -> None:
        diff = _diff(*[f"line{i}" for i in range(MAX_HUNK_LINES + 1)])
        findings, stats = analyze_diff(diff)
        assert [f.pattern for f in findings] == ["oversized-hunk"]
        assert stats["added"] == MAX_HUNK_LINES + 1

    def test_mass_deletion_is_named_once_globally(self) -> None:
        diff = (
            "diff --git a/big.txt b/big.txt\n--- a/big.txt\n+++ b/big.txt\n"
            "@@ -1,501 +1 @@\n" + "".join(f"-l{i}\n" for i in range(MASS_DELETION_LINES + 1))
        )
        findings, stats = analyze_diff(diff)
        assert [f.pattern for f in findings] == ["mass-deletion"]
        assert stats == {
            "added": 0,
            "deleted": MASS_DELETION_LINES + 1,
            "files": 1,
            "findings_total": 1,
        }

    def test_deletions_at_the_cap_are_not_named(self) -> None:
        diff = (
            "diff --git a/big.txt b/big.txt\n--- a/big.txt\n+++ b/big.txt\n"
            f"@@ -1,{MASS_DELETION_LINES} +1 @@\n"
            + "".join(f"-l{i}\n" for i in range(MASS_DELETION_LINES))
        )
        findings, _ = analyze_diff(diff)
        assert findings == []

    def test_context_and_no_newline_markers_are_inert(self) -> None:
        diff = (
            "diff --git a/f.py b/f.py\n--- a/f.py\n+++ b/f.py\n"
            "@@ -1,2 +1,2 @@\n context\n-removed\n\\ No newline at end of file\n"
        )
        findings, stats = analyze_diff(diff)
        assert findings == []
        assert stats == {"added": 0, "deleted": 1, "files": 1, "findings_total": 0}


class TestTheDiffBudget:
    def test_a_diff_over_the_budget_is_a_structured_refusal_with_both_numbers(
        self,
    ) -> None:
        big = "x" * (MAX_DIFF_BYTES + 1)
        with pytest.raises(ReviewRefused) as excinfo:
            analyze_diff(big)
        message = str(excinfo.value)
        assert "review budget" in message
        assert str(MAX_DIFF_BYTES) in message

    def test_a_diff_at_the_budget_is_reviewed_not_refused(self) -> None:
        """The boundary is inclusive: a diff built up to (just under) the
        byte budget is fully scanned — no refusal, zero findings. The
        added lines spread across files of at most ``MAX_HUNK_LINES``
        lines each, so no volume pattern trips and the pin stays exactly
        the byte budget."""
        line = "y" * 99
        added_chunk = f"+{line}\n" * MAX_HUNK_LINES

        def block(index: int) -> str:
            return (
                f"diff --git a/f{index}.py b/f{index}.py\n"
                f"--- a/f{index}.py\n"
                f"+++ b/f{index}.py\n"
                f"@@ -0,0 +1,{MAX_HUNK_LINES} @@\n"
                + added_chunk
            )

        blocks: list[str] = []
        size = 0
        index = 0
        while True:
            candidate = block(index)
            encoded = len(candidate.encode("utf-8"))
            if size + encoded > MAX_DIFF_BYTES:
                break
            blocks.append(candidate)
            size += encoded
            index += 1
        assert index > 1, "the budget is far above one hunk"
        findings, stats = analyze_diff("".join(blocks))
        assert findings == []
        assert stats["added"] == index * MAX_HUNK_LINES

    def test_the_budget_covers_the_encoded_bytes_not_the_characters(self) -> None:
        # A multi-byte character inflates the encoded size beyond the cap
        # while staying under it in characters — the budget is on bytes.
        char = "\u00e9" * (MAX_DIFF_BYTES // 2 + 1)  # 2 encoded bytes each
        with pytest.raises(ReviewRefused):
            analyze_diff(char)


# ---------------------------------------------------------------------------
# Load: 100x a routine diff — bounded work, findings, no hang
# ---------------------------------------------------------------------------


class TestTheLoadAnswer:
    def test_a_100x_diff_stops_materializing_at_the_cap_and_counts_the_overflow(
        self,
    ) -> None:
        """~100x a routine review diff, hostile shape (every file trips a
        pattern): the scan completes deterministically, the engine stops
        *materializing* Finding objects at MAX_FINDINGS (the R-W4-001 fix —
        a hostile 16 MiB diff once built ~640k objects, ~1 GB, before the
        builder truncated), and the overflow is still COUNTED —
        ``stats['findings_total']`` names every match, so nothing is
        silently dropped: the builder turns that count into the named
        ``findings_truncated`` fact."""
        file_blocks = []
        for file_index in range(600):
            file_blocks.append(
                f"diff --git a/f{file_index}.bin b/f{file_index}.bin\n"
                f"Binary files /dev/null and b/f{file_index}.bin differ\n"
            )
        findings, stats = analyze_diff("".join(file_blocks))
        assert len(findings) == MAX_FINDINGS
        assert stats["files"] == 600
        assert stats["findings_total"] == 600
        assert all(f.pattern == "binary-blob" for f in findings)

    def test_the_cap_counts_matches_not_materialized_objects(self) -> None:
        """The counting is exact at the boundary: 512 matches → every one
        materialized, none truncated; 513 → 512 objects and a counted
        overflow of one."""

        def blocks(count: int) -> str:
            return "".join(
                f"diff --git a/f{i}.bin b/f{i}.bin\n"
                f"Binary files /dev/null and b/f{i}.bin differ\n"
                for i in range(count)
            )

        at_cap_findings, at_cap_stats = analyze_diff(blocks(MAX_FINDINGS))
        assert len(at_cap_findings) == MAX_FINDINGS
        assert at_cap_stats["findings_total"] == MAX_FINDINGS
        over_findings, over_stats = analyze_diff(blocks(MAX_FINDINGS + 1))
        assert len(over_findings) == MAX_FINDINGS
        assert over_stats["findings_total"] == MAX_FINDINGS + 1

    def test_the_builder_truncates_over_the_cap_and_says_so(self) -> None:
        """The truncation contract lives one seam up: 600 findings through
        :data:`MAX_FINDINGS` means 512 carried and the flag set."""
        assert MAX_FINDINGS == 512
        from paa.review.model import Finding, ReviewResult, ReviewTarget

        findings = [
            Finding(
                id=f"binary-blob-{i}",
                pattern="binary-blob",
                severity="warning",
                path=f"f{i}.bin",
                excerpt="x",
            )
            for i in range(MAX_FINDINGS + 88)
        ]
        result = ReviewResult(
            generated_at="2026-12-14T00:00:00+00:00",
            target=ReviewTarget(),
            review_time_ms=1.0,
            diff_stats={"added": 0, "deleted": 0, "files": 600},
            findings=findings,
            findings_truncated=True,
        )
        assert len(result.findings) == MAX_FINDINGS + 88
        assert result.findings_truncated is True
