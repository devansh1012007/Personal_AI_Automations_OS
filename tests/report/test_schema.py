"""``paa.report.schema`` — the ``paa-report/1`` contract under test (T-009).

The contract under test is the versioned-report discipline the repo's
five sibling contracts already hold (W3-DEEP-01 §D1.4.2's pattern table):
a constant tag, a read-refusal that never reinterprets a foreign or
absent tag, and golden tests that bind the payload, the hand-written
schema document and the pydantic model together so neither validator can
drift from the other.

**On FAIL BEFORE**: every test module here tests a NEW file — there is no
prior implementation for a new-file test to fail against, so a literal
FAIL BEFORE is impossible. The module states that plainly and instead
*asserts the pins*: the tests below hard-code the contract's own literals
(``"paa-report/1"``, version ``1``, the eleven §6.2 blocks) so any drift
in the constants, the schema document or the payload shape fails the pin,
and the hostile-input tests refuse mutations by name. The one door pin
that COULD fail before its fix (the ``verify --json`` additive superset)
lives with the door's own fixtures in ``tests/attest/test_cli.py`` and
fails on the unversioned payload, as the design's D7 declares.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from paa.observe.bundle import GitChanges, ObserveBundle
from paa.recorder.core import PolicySpec, RecordOutcome
from paa.recorder.record import RunRecord
from paa.report.model import RunReport, from_record_outcome
from paa.report.render import render_markdown, render_text, report_payload
from paa.report.schema import (
    REPORT_ITEM_KEYS,
    REPORT_JSON_SCHEMA,
    REPORT_SCHEMA,
    REPORT_VERSION,
    read_report,
    report_from_payload,
    validate_report,
)
from paa.sandbox.base import IsolationLevel, SandboxResult
from paa.validation.schema_validator import SchemaValidator, validate_instance

_HARNESS = ("python", "-c", "print('harness spoke')")


def _validating_shape() -> dict[str, object]:
    """A minimal valid payload for schema-only assertions (no tmp_path)."""
    return {
        "report": REPORT_SCHEMA,
        "report_version": REPORT_VERSION,
        "generated_at": "2026-12-14T00:00:00+00:00",
        "state": "clean_exit",
        "bundle_id": None,
        "exit_code": 0,
        "items": [
            {
                "key": str(i),
                "label": f"item {i}",
                "value": "",
                "present": False,
                "absence_reason": "not derived",
                "provenance": "live",
            }
            for i in range(1, 12)
        ],
    }


def _summary_record(run_dir: Path, workspace: Path) -> RunRecord:
    """A real record summary on disk, the way the recorder writes one."""
    record = RunRecord.create(
        run_dir,
        run_id="run-0001",
        harness=_HARNESS,
        workspace=workspace,
        policy=PolicySpec(mode="ask", profile="workspace_write").to_json(),
        honesty={"mediated": "through the proxy", "observed": "manifest/git deltas"},
        recorder_version="test",
    )
    record.note_containment({"backend": "subprocess", "isolation_level": "PROCESS"})
    return record


def _observe_bundle(ws: Path) -> ObserveBundle:
    bundle = ObserveBundle(
        run_id="run-0001",
        command=_HARNESS,
        workspace=str(ws),
        git=GitChanges(
            available=True,
            status=" M solo.txt\n",
            head_before="a" * 40,
            head_after="b" * 40,
            commits=({"id": "b" * 40, "subject": "the work"},),
        ),
    )
    return bundle.finalise()


def _outcome(
    tmp_path: Path,
    *,
    attest: str = "built",
    counts: dict[str, int] | None = None,
) -> RecordOutcome:
    """A synthetic but honestly-shaped RecordOutcome (the model's input)."""
    ws = tmp_path / "ws"
    ws.mkdir(exist_ok=True)
    run_dir = tmp_path / "runs" / "run-0001"
    run_dir.mkdir(parents=True, exist_ok=True)
    record = _summary_record(run_dir, ws)
    observe_path = run_dir / "observe-bundle.json"
    _observe_bundle(ws).write(observe_path)

    attest_dir: Path | None = None
    attest_id: str | None = None
    attest_error: str | None = None
    if attest == "built":
        attest_dir = tmp_path / "attest" / "record-run-0001"
        attest_dir.mkdir(parents=True, exist_ok=True)
        attest_id = "d" * 64
    elif attest == "failed":
        attest_error = "signing refused: no key"
    return RecordOutcome(
        run_id="run-0001",
        run_dir=run_dir,
        record=record,
        result=SandboxResult(
            exit_code=0,
            duration_ms=123.4,
            backend="subprocess",
            isolation_level=IsolationLevel.PROCESS,
        ),
        state="clean_exit",
        observe_bundle_path=observe_path,
        attest_bundle_dir=attest_dir,
        attest_bundle_id=attest_id,
        attest_error=attest_error,
        counts=counts if counts is not None else {"tool_call": 2, "tool_result": 2},
    )


def _payload(tmp_path: Path) -> tuple[RunReport, dict[str, object]]:
    """A real renderer output: the payload of a builder-built report."""
    report = from_record_outcome(_outcome(tmp_path))
    return report, report_payload(report)


# ---------------------------------------------------------------------------
# The version pin — new file, so the pin IS the contract's enforcement
# ---------------------------------------------------------------------------


class TestTheVersionPin:
    def test_the_report_contract_tag_is_paa_report_1(self) -> None:
        """The literals, pinned by name: no FAIL BEFORE exists for a new
        file, so this test asserts the contract itself — the tag, the
        version and the eleven §6.2 keys must be exactly these."""
        assert REPORT_SCHEMA == "paa-report/1"
        assert REPORT_VERSION == 1
        assert tuple(str(i) for i in range(1, 12)) == REPORT_ITEM_KEYS

    def test_the_payload_carries_the_tag_and_version(self, tmp_path: Path) -> None:
        """The wire payload wears the tag as data, and the strict loader
        round-trips it back into an equal model."""
        report, payload = _payload(tmp_path)
        assert payload["report"] == REPORT_SCHEMA == "paa-report/1"
        assert payload["report_version"] == 1
        assert report_from_payload(payload) == report

    def test_the_schema_stays_in_the_validator_subset(self) -> None:
        """The hand-written document uses only keywords the validator
        enforces: strict mode finds no unsupported keyword (``$ref``
        included) and the serialised document carries none either — the
        anti-leniency rule (no ``model_json_schema()``)."""
        validator = SchemaValidator(strict_keywords=True)
        assert validator.unsupported_keywords(REPORT_JSON_SCHEMA) == set()
        assert "$ref" not in json.dumps(REPORT_JSON_SCHEMA)
        assert validate_instance(_validating_shape(), REPORT_JSON_SCHEMA) == []


# ---------------------------------------------------------------------------
# The round-trip: a real renderer output validates, every way it must
# ---------------------------------------------------------------------------


class TestTheRoundTrip:
    def test_the_real_renderer_output_validates(self, tmp_path: Path) -> None:
        """The binding: a real builder-built payload passes the hand gate,
        the committed schema document, and round-trips through the model
        — all three agree (W3-DEEP-01 §D1.4.2's discipline)."""
        report, payload = _payload(tmp_path)
        ok, problems = validate_report(payload)
        assert ok, problems
        assert validate_instance(payload, REPORT_JSON_SCHEMA) == []
        assert report_from_payload(payload) == report

    def test_a_written_payload_reads_back_equal(self, tmp_path: Path) -> None:
        """The file-level round trip: the payload written to disk reads
        back through :func:`read_report` as the same report."""
        report, payload = _payload(tmp_path)
        path = tmp_path / "report.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        assert read_report(path) == report

    def test_the_text_and_markdown_agree_with_the_payload(
        self, tmp_path: Path
    ) -> None:
        """One object, three projections: the eleven labels of the text
        renderer are the payload's labels, and the Markdown carries the
        same state headline and the same eleven numbered items."""
        report, payload = _payload(tmp_path)
        text_lines = render_text(report).splitlines()
        md_lines = render_markdown(report).splitlines()
        assert len(payload["items"]) == 11  # type: ignore[arg-type]
        assert len(text_lines) == 11
        numbered = [ln for ln in md_lines if ln[:2].rstrip(".").isdigit()]
        assert len(numbered) == 11
        for index, (text_line, md_line) in enumerate(
            zip(text_lines, numbered, strict=False), start=1
        ):
            assert text_line.startswith(f"{index}. ")
            assert md_line.startswith(f"{index}. **")
        assert report.state in md_lines[0]
        assert str(payload["report"]) == REPORT_SCHEMA

    def test_a_mutated_payload_is_refused_by_the_schema(self, tmp_path: Path) -> None:
        """The hand schema refuses a mutated payload: a state that is not
        a string is a type violation the validator names."""
        _, payload = _payload(tmp_path)
        payload["state"] = 17
        assert validate_instance(payload, REPORT_JSON_SCHEMA) != []


# ---------------------------------------------------------------------------
# Hostile input is refused by name, never reinterpreted
# ---------------------------------------------------------------------------


class TestHostileInput:
    def test_a_non_object_is_refused(self) -> None:
        """Arrays, strings and ``None`` are not reports — refused with a
        named problem, not a TypeError."""
        for hostile in ([], "paa-report/1", None, 17):
            ok, problems = validate_report(hostile)
            assert not ok
            assert problems and "not a JSON object" in problems[0]

    def test_a_wrong_or_missing_tag_is_refused_not_reinterpreted(
        self, tmp_path: Path
    ) -> None:
        """A foreign tag (a sibling contract's, a future ``/2``, junk) and
        an absent tag are all refused; ``read_report`` gives the
        ``read_summary`` sentence shape."""
        _, payload = _payload(tmp_path)
        for wrong in ("paa-report/2", "paa-record/1", "paa-report/1 ", "", None):
            mutated = dict(payload)
            mutated["report"] = wrong
            ok, problems = validate_report(mutated)
            assert not ok, wrong
            assert any("not a paa-report/1 report" in p for p in problems), wrong
        mutated = dict(payload)
        del mutated["report"]
        ok, problems = validate_report(mutated)
        assert not ok
        assert any("not a paa-report/1 report" in p for p in problems)

        path = tmp_path / "foreign.json"
        foreign = dict(payload)
        foreign["report"] = "paa-report/2"
        path.write_text(json.dumps(foreign), encoding="utf-8")
        with pytest.raises(ValueError, match="paa-report/1"):
            read_report(path)

    def test_a_missing_required_field_is_refused(self, tmp_path: Path) -> None:
        """Each required field, dropped one at a time, is named."""
        _, payload = _payload(tmp_path)
        for field in (
            "report",
            "report_version",
            "generated_at",
            "state",
            "bundle_id",
            "exit_code",
            "items",
        ):
            mutated = json.loads(json.dumps(payload))
            del mutated[field]
            ok, problems = validate_report(mutated)
            assert not ok, field
            assert any(field in p for p in problems), (field, problems)

    def test_a_wrong_report_version_is_refused(self, tmp_path: Path) -> None:
        """``/1`` is the only version; a ``/2``-claimed payload is not
        reinterpreted in place (no negotiation exists)."""
        _, payload = _payload(tmp_path)
        mutated = dict(payload)
        mutated["report_version"] = 2
        ok, problems = validate_report(mutated)
        assert not ok
        assert any("report_version" in p for p in problems)

    def test_oversized_items_are_refused(self, tmp_path: Path) -> None:
        """A twelfth block is oversized: the hand gate names it and the
        schema's ``maxItems`` refuses the same payload."""
        _, payload = _payload(tmp_path)
        extra = dict(json.loads(json.dumps(payload))["items"][0])
        extra["key"] = "12"
        mutated = json.loads(json.dumps(payload))
        mutated["items"].append(extra)
        ok, problems = validate_report(mutated)
        assert not ok
        assert any("oversized" in p for p in problems)
        assert validate_instance(mutated, REPORT_JSON_SCHEMA) != []

    def test_undersized_items_are_refused(self, tmp_path: Path) -> None:
        """Ten blocks is as refused as twelve: the §6.2 contract is
        exactly eleven, in order."""
        _, payload = _payload(tmp_path)
        mutated = json.loads(json.dumps(payload))
        mutated["items"].pop()
        ok, problems = validate_report(mutated)
        assert not ok
        assert any("undersized" in p for p in problems)

    def test_an_item_block_with_a_wrong_shape_is_refused(
        self, tmp_path: Path
    ) -> None:
        """Unknown keys, non-boolean ``present``, a provenance outside
        the closed vocabulary and an out-of-range key are all named."""
        _, payload = _payload(tmp_path)
        mutated = json.loads(json.dumps(payload))
        mutated["items"][0]["provenance"] = "rumoured"
        ok, problems = validate_report(mutated)
        assert not ok
        assert any("provenance" in p for p in problems)

        mutated = json.loads(json.dumps(payload))
        mutated["items"][0]["present"] = "yes"
        ok, problems = validate_report(mutated)
        assert not ok
        assert any("present" in p for p in problems)

        mutated = json.loads(json.dumps(payload))
        mutated["items"][3]["key"] = "17"
        ok, problems = validate_report(mutated)
        assert not ok
        assert any("1..11" in p for p in problems)

        mutated = json.loads(json.dumps(payload))
        mutated["items"][0]["extra"] = True
        ok, _ = validate_report(mutated)
        assert ok  # the wire schema is additive; the strict loader refuses
        with pytest.raises(ValueError, match="unknown"):
            report_from_payload(mutated)

    def test_a_report_with_extra_top_level_keys_is_refused(
        self, tmp_path: Path
    ) -> None:
        """The wire schema tolerates additive keys (the /1 evolution rule)
        but the strict loader refuses them — the model is the core shape
        and grows on purpose, never by absorption."""
        _, payload = _payload(tmp_path)
        mutated = dict(payload)
        mutated["verdict"] = "surely fine"
        assert validate_report(mutated)[0]
        with pytest.raises(ValueError, match="unknown report field"):
            report_from_payload(mutated)
        path = tmp_path / "extra.json"
        path.write_text(json.dumps(mutated), encoding="utf-8")
        with pytest.raises(ValueError, match="unknown report field"):
            read_report(path)

    def test_an_unreadable_or_empty_file_is_refused(self, tmp_path: Path) -> None:
        """A missing file and a non-JSON file are named refusals."""
        with pytest.raises(ValueError, match="not a readable report"):
            read_report(tmp_path / "absent.json")
        path = tmp_path / "garbage.json"
        path.write_text("{not json", encoding="utf-8")
        with pytest.raises(ValueError, match="not a readable report"):
            read_report(path)
        path.write_text("[]", encoding="utf-8")
        with pytest.raises(ValueError, match="not a paa-report/1 report"):
            read_report(path)


# ---------------------------------------------------------------------------
# The Markdown projection: state headline, eleven items, inert values
# ---------------------------------------------------------------------------


class TestTheMarkdownProjection:
    def test_the_state_headline_precedes_the_eleven_items(
        self, tmp_path: Path
    ) -> None:
        """The §6.3 state is the headline; the items follow, numbered, in
        the spec order — the same discipline as the text renderer."""
        report = from_record_outcome(_outcome(tmp_path))
        lines = render_markdown(report).splitlines()
        assert lines[0].startswith(f"**State**: ` {report.state} ` · bundle")
        numbered = [ln for ln in lines if ln[:2].rstrip(".").isdigit()]
        assert len(numbered) == 11
        assert numbered[0].startswith("1. **Outcome and run ID**")
        assert numbered[10].startswith("11. **Bundle location")

    def test_the_markdown_renders_every_untrusted_value_inert(
        self, tmp_path: Path
    ) -> None:
        """The hostile corpus through the Markdown path: ANSI escapes and
        bidi overrides are flattened, newlines cannot become lines, a
        backtick run cannot close its own code span, and the block stays
        exactly one state headline plus eleven item lines."""
        outcome = _outcome(tmp_path, attest="failed")
        outcome.attest_error = "boom\n\x1b[2Jcleared‮reversed `fence` ## injected"
        text = render_markdown(from_record_outcome(outcome))
        lines = text.splitlines()
        assert len(lines) == 13  # headline + blank + eleven items
        assert "\x1b" not in text
        assert "‮" not in text
        assert not any(line.startswith("#") for line in lines)
        assert not any(line.startswith("##") for line in lines)
        # The value's one-backtick run grew the fence to two, so the span
        # closes after the value, not inside it:
        assert lines[12].startswith(
            "11. **Bundle location, digest and signer/trust status**: `` record"
        )
        assert "`fence`" in lines[12]
        assert lines[12].endswith("``")
