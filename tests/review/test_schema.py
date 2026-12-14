"""``paa.review.schema`` — the ``paa-review/1`` contract under test (T-010).

The contract under test is the versioned-artifact discipline the repo's six
sibling contracts already hold: a constant tag, a read-refusal that never
reinterprets a foreign or absent tag, a hand-written validator-subset schema
(no ``$ref``, no ``model_json_schema()``), and a hostile-input gate whose
refusals are named. The module docstring of :mod:`paa.review.schema` states
the shape; these tests pin it.

**On FAIL BEFORE**: the module tests a NEW file, so a literal FAIL BEFORE is
impossible; the pins are the enforcement (every literal below — the tag, the
version, the vocabulary — is hard-coded). The hostile classes, though, are
behavior tests against the NEW gate and would fail against any lenient
reimplementation: a non-object payload, a wrong or missing tag, a missing
required field, an oversized findings array, a non-object finding block, an
unknown or duplicate finding id, a severity/pattern outside the closed
vocabulary, a ``..`` traversal segment in a finding path, a non-UTF-8 file
and an unknown strict-loader field are each refused by name — never
reinterpreted, never a traceback.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from paa.review.model import (
    EVIDENCE_NOTE,
    MAX_FINDINGS,
    Finding,
    ReviewResult,
    ReviewTarget,
    review_payload,
)
from paa.review.schema import (
    REVIEW_JSON_SCHEMA,
    REVIEW_SCHEMA,
    REVIEW_VERSION,
    read_review,
    review_from_payload,
    validate_review,
)
from paa.validation.schema_validator import SchemaValidator, validate_instance

pytest.importorskip("cryptography", reason="needs the attest extra (paa[attest])")


def _finding(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "id": "binary-blob-1",
        "pattern": "binary-blob",
        "severity": "warning",
        "path": "blob.bin",
        "excerpt": "Binary files /dev/null and b/blob.bin differ",
        "detail": "blob.bin: binary content enters the tree",
    }
    base.update(overrides)
    return base


def _payload(findings: list[dict[str, object]] | None = None) -> dict[str, object]:
    return {
        "review": REVIEW_SCHEMA,
        "review_version": REVIEW_VERSION,
        "generated_at": "2026-12-14T00:00:00+00:00",
        "evidence_note": EVIDENCE_NOTE,
        "target": {
            "kind": "attested-bundle",
            "bundle_id": "d" * 64,
            "diff_section_sha256": "a" * 64,
            "diff_sha256": "b" * 64,
            "head": "c" * 40,
            "workspace": "/tmp/ws",
        },
        "review_time_ms": 12.5,
        "diff_stats": {"added": 1, "deleted": 0, "files": 2},
        "findings": findings if findings is not None else [_finding()],
        "findings_truncated": False,
        "not_applicable": [],
    }


def _model(payload: dict[str, object]) -> ReviewResult:
    return ReviewResult(
        generated_at=str(payload["generated_at"]),
        target=ReviewTarget.model_validate(payload["target"]),
        review_time_ms=12.5,  # type: ignore[arg-type]
        diff_stats=dict(payload["diff_stats"]),  # type: ignore[arg-type]
        findings=[Finding.model_validate(f) for f in payload["findings"]],  # type: ignore[arg-type]
        findings_truncated=False,
        not_applicable=[],
    )


# ---------------------------------------------------------------------------
# The version pin — new file, so the pin IS the contract's enforcement
# ---------------------------------------------------------------------------


class TestTheVersionPin:
    def test_the_review_contract_tag_is_paa_review_1(self) -> None:
        assert REVIEW_SCHEMA == "paa-review/1"
        assert REVIEW_VERSION == 1

    def test_the_schema_stays_in_the_validator_subset(self) -> None:
        """The hand-written document uses only keywords the validator
        enforces: strict mode finds no unsupported keyword (``$ref``
        included) and the serialised document carries none either."""
        validator = SchemaValidator(strict_keywords=True)
        assert validator.unsupported_keywords(REVIEW_JSON_SCHEMA) == set()
        assert "$ref" not in json.dumps(REVIEW_JSON_SCHEMA)
        assert validate_instance(_payload(), REVIEW_JSON_SCHEMA) == []

    def test_the_payload_round_trips_through_the_strict_loader(self) -> None:
        payload = _payload()
        assert review_from_payload(payload) == _model(payload)
        ok, problems = validate_review(payload)
        assert ok, problems


# ---------------------------------------------------------------------------
# The round trip: a real builder output validates end to end
# ---------------------------------------------------------------------------


class TestTheRoundTrip:
    def test_a_real_builder_output_validates_and_reads_back(
        self, golden_bundle: Path, tmp_path: Path
    ) -> None:
        """The binding: a real builder-built artifact passes the hand gate,
        the committed schema document, and reads back through the file
        reader as the equal model — all three agree."""
        from paa.review.model import from_attested_bundle

        result = from_attested_bundle(golden_bundle)
        payload = review_payload(result)
        ok, problems = validate_review(payload)
        assert ok, problems
        assert validate_instance(payload, REVIEW_JSON_SCHEMA) == []
        path = tmp_path / "review.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        assert read_review(path) == result

    def test_the_payload_carries_the_evidence_note(self, golden_bundle: Path) -> None:
        from paa.review.model import from_attested_bundle

        payload = review_payload(from_attested_bundle(golden_bundle))
        assert payload["evidence_note"] == EVIDENCE_NOTE
        assert "not authorization" in str(payload["evidence_note"])


# ---------------------------------------------------------------------------
# Hostile input is refused by name, never reinterpreted
# ---------------------------------------------------------------------------


class TestTheHostileGate:
    def test_a_non_object_is_refused(self) -> None:
        for hostile in ([], "paa-review/1", None, 17):
            ok, problems = validate_review(hostile)
            assert not ok
            assert problems and "not a JSON object" in problems[0]

    def test_a_wrong_or_missing_tag_is_refused_not_reinterpreted(self) -> None:
        for wrong in ("paa-review/2", "paa-report/1", "paa-record/1", "", None):
            mutated = dict(_payload())
            mutated["review"] = wrong
            ok, problems = validate_review(mutated)
            assert not ok, wrong
            assert any("not a paa-review/1 review" in p for p in problems), wrong
        mutated = dict(_payload())
        del mutated["review"]
        ok, problems = validate_review(mutated)
        assert not ok
        assert any("not a paa-review/1 review" in p for p in problems)

    def test_a_wrong_version_is_refused(self) -> None:
        mutated = dict(_payload())
        mutated["review_version"] = 2
        ok, problems = validate_review(mutated)
        assert not ok
        assert any("review_version" in p for p in problems)

    def test_a_missing_required_field_is_refused(self) -> None:
        for field in (
            "review",
            "review_version",
            "generated_at",
            "evidence_note",
            "target",
            "review_time_ms",
            "diff_stats",
            "findings",
            "findings_truncated",
            "not_applicable",
        ):
            mutated = json.loads(json.dumps(_payload()))
            del mutated[field]
            ok, problems = validate_review(mutated)
            assert not ok, field
            assert any(field in p for p in problems), (field, problems)

    def test_a_non_object_finding_block_is_refused(self) -> None:
        mutated = json.loads(json.dumps(_payload()))
        mutated["findings"] = ["not an object"]
        ok, problems = validate_review(mutated)
        assert not ok
        assert any("not a JSON object" in p for p in problems)

    def test_duplicate_finding_ids_are_refused(self) -> None:
        mutated = json.loads(json.dumps(_payload()))
        mutated["findings"] = [_finding(), _finding()]
        ok, problems = validate_review(mutated)
        assert not ok
        assert any("duplicate finding id" in p for p in problems)

    def test_a_pattern_outside_the_closed_vocabulary_is_refused(self) -> None:
        mutated = json.loads(json.dumps(_payload()))
        mutated["findings"] = [_finding(pattern="vibes")]
        ok, problems = validate_review(mutated)
        assert not ok
        assert any("pattern" in p for p in problems)

    def test_a_severity_outside_the_closed_vocabulary_is_refused(self) -> None:
        mutated = json.loads(json.dumps(_payload()))
        mutated["findings"] = [_finding(severity="blocker")]
        ok, problems = validate_review(mutated)
        assert not ok
        assert any("severity" in p for p in problems)

    def test_a_traversal_shaped_finding_path_is_refused(self) -> None:
        """A finding path is a navigational label, never a filesystem
        instruction: a ``..`` segment — on either separator style, in any
        position — is a refusal by name."""
        for hostile_path in (
            "../escape",
            "a/../b",
            "a/..",
            "..\\windows",
            "..",
        ):
            mutated = json.loads(json.dumps(_payload()))
            mutated["findings"] = [_finding(path=hostile_path)]
            ok, problems = validate_review(mutated)
            assert not ok, hostile_path
            assert any("path traversal" in p for p in problems), hostile_path

    def test_paths_without_traversal_are_accepted(self) -> None:
        """The near-misses stay accepted: ``a..b`` is a filename, not a
        traversal; the defanged label ``…/x`` carries no ``..`` at all."""
        for safe_path in ("a..b", "…/escape", "src/paa/x.py", "", "dot..dot/file"):
            mutated = json.loads(json.dumps(_payload()))
            mutated["findings"] = [_finding(path=safe_path)]
            ok, problems = validate_review(mutated)
            assert ok, (safe_path, problems)

    def test_an_oversized_findings_array_is_refused(self) -> None:
        mutated = json.loads(json.dumps(_payload()))
        mutated["findings"] = [
            _finding(id=f"binary-blob-{i}", path=f"f{i}.bin")
            for i in range(MAX_FINDINGS + 1)
        ]
        ok, problems = validate_review(mutated)
        assert not ok
        assert any("oversized" in p for p in problems)
        assert validate_instance(mutated, REVIEW_JSON_SCHEMA) != []

    def test_a_finding_at_the_cap_is_accepted(self) -> None:
        mutated = json.loads(json.dumps(_payload()))
        mutated["findings"] = [
            _finding(id=f"binary-blob-{i}", path=f"f{i}.bin")
            for i in range(MAX_FINDINGS)
        ]
        ok, problems = validate_review(mutated)
        assert ok, problems

    def test_type_violations_on_scalars_are_refused(self) -> None:
        mutated = json.loads(json.dumps(_payload()))
        mutated["review_time_ms"] = "fast"
        ok, problems = validate_review(mutated)
        assert not ok
        assert any("review_time_ms" in p for p in problems)

        mutated = json.loads(json.dumps(_payload()))
        mutated["review_time_ms"] = True  # a bool is not a number here
        ok, problems = validate_review(mutated)
        assert not ok
        assert any("review_time_ms" in p for p in problems)

        mutated = json.loads(json.dumps(_payload()))
        mutated["findings_truncated"] = "yes"
        ok, problems = validate_review(mutated)
        assert not ok
        assert any("findings_truncated" in p for p in problems)

        mutated = json.loads(json.dumps(_payload()))
        mutated["diff_stats"] = {"added": "1", "deleted": 0, "files": 2}
        ok, problems = validate_review(mutated)
        assert not ok
        assert any("diff_stats.added" in p for p in problems)

        mutated = json.loads(json.dumps(_payload()))
        mutated["target"] = {"kind": 17}
        ok, problems = validate_review(mutated)
        assert not ok
        assert any("target.kind" in p for p in problems)

        mutated = json.loads(json.dumps(_payload()))
        mutated["target"] = {"kind": "some-other-artifact"}
        ok, problems = validate_review(mutated)
        assert not ok
        assert any("target.kind" in p for p in problems)

        mutated = json.loads(json.dumps(_payload()))
        mutated["not_applicable"] = [17]
        ok, problems = validate_review(mutated)
        assert not ok
        assert any("not_applicable" in p for p in problems)

    def test_a_payload_with_extra_top_level_keys_is_refused_by_the_loader(
        self,
    ) -> None:
        """The wire schema tolerates additive keys (the /1 evolution rule)
        but the strict loader refuses them — the model is the core shape
        and grows on purpose, never by absorption."""
        mutated = dict(_payload())
        mutated["verdict"] = "surely fine"
        assert validate_review(mutated)[0]
        with pytest.raises(ValueError, match="unknown review field"):
            review_from_payload(mutated)

    def test_a_finding_with_extra_keys_is_refused_by_the_loader(self) -> None:
        mutated = dict(_payload())
        mutated["findings"] = [_finding(extra=True)]
        assert validate_review(mutated)[0]
        with pytest.raises(ValueError, match="unknown finding field"):
            review_from_payload(mutated)


class TestTheReader:
    def test_an_unreadable_or_empty_file_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="not a readable review"):
            read_review(tmp_path / "absent.json")
        path = tmp_path / "garbage.json"
        path.write_text("{not json", encoding="utf-8")
        with pytest.raises(ValueError, match="not a readable review"):
            read_review(path)
        path.write_text("[]", encoding="utf-8")
        with pytest.raises(ValueError, match="not a paa-review/1 review"):
            read_review(path)

    def test_a_non_utf8_file_is_a_named_refusal(self, tmp_path: Path) -> None:
        """The hostile byte class: an artifact that is not UTF-8 is refused
        by name, never a UnicodeDecodeError traceback."""
        path = tmp_path / "hostile.json"
        path.write_bytes(b'{"review": "paa-review/1", \xff\xfe}')
        with pytest.raises(ValueError, match="not a readable review"):
            read_review(path)

    def test_an_invalid_artifact_file_is_refused_with_its_problems(
        self, tmp_path: Path
    ) -> None:
        payload = _payload()
        payload["findings"] = [_finding(path="../escape")]
        path = tmp_path / "traversal.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ValueError, match="path traversal"):
            read_review(path)

    def test_a_review_file_with_duplicate_keys_is_refused(
        self, tmp_path: Path
    ) -> None:
        """The T-W4-004 class: plain ``json.loads`` silently keeps the LAST
        value for a duplicated key — a payload whose bytes disagree with
        its parse is exactly the shape a tamperer wants — so the reader
        refuses duplicates by name (the same ``object_pairs_hook`` posture
        the CI binding script holds)."""
        text = json.dumps(_payload())
        doctored = text[:-1] + ', "findings": []}'
        assert doctored.count('"findings"') == 2
        path = tmp_path / "dupkey.json"
        path.write_text(doctored, encoding="utf-8")
        with pytest.raises(ValueError, match="duplicate JSON key") as excinfo:
            read_review(path)
        assert "'findings'" in str(excinfo.value)
