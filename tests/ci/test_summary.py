"""The check-summary writer's units: inert, bounded, and never a verdict.

T-011 (P1.1 bullet 4). The summary the action writes to
``$GITHUB_STEP_SUMMARY`` is rendered from report data an adversary may have
influenced (a hostile bundle's goal, path, key id can all surface in §6.2
values), so every value is flattened through the report layer's escape
discipline, rendered as an inert code span, and bounded — the same posture
``paa attest pr``'s body holds (``src/paa/report/escape.py``; the interface
doc's "It posts nothing" rule: the runtime has no network surface, and the
action adds none — the summary rides the job's own reporting).

The writer is INFORMATIONAL by contract: a missing or hostile report becomes
a named note and the command still exits 0 (the verdict/binding gates own
the red); a failure to WRITE the target is operational and exits 1.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.ci.test_binding_check import _report

# Hostile classes mirroring the injection suite the pr body's renderer is
# pinned against (tests/attest/test_cli.py's markdown-inert cases).
_INJECTIONS = [
    "line one\n\n## injected heading\n[fake link](http://x)",
    "```fence\ninjected code block\n```",
    "`code` with `` a longer run",
    "<script>alert(1)</script>",
    "\x1b]0;terminal title\x07ANSI",
    "‮bidi override‭",
    "tail" + "y" * 1000,  # the bound, not the value, reaches the summary
]


class TestTheInertRendering:
    def test_a_newline_injection_cannot_become_a_second_summary_line(
        self, binding_env, tmp_path, capsys
    ):
        report = _report(tmp_path)
        payload = json.loads(report.read_text(encoding="utf-8"))
        payload["items"][6]["value"] = _INJECTIONS[0]
        report.write_text(json.dumps(payload), encoding="utf-8")
        assert _run_summary(report) == 0
        out = capsys.readouterr().out
        summary_lines = [ln for ln in out.splitlines() if ln.startswith("- Changes")]
        assert len(summary_lines) == 1, "one hostile value, one summary line"
        # The injection is present but inert: flattened into the one row and
        # wrapped in a code span (asserted by the fence tests below).
        assert "[fake link]" in summary_lines[0]
        assert summary_lines[0].startswith("- Changes detected: `")

    @pytest.mark.parametrize("injection", [_INJECTIONS[1], _INJECTIONS[2]])
    def test_a_backtick_value_cannot_close_its_own_span(
        self, binding_env, tmp_path, capsys, injection
    ):
        report = _report(tmp_path)
        payload = json.loads(report.read_text(encoding="utf-8"))
        payload["items"][6]["value"] = injection
        report.write_text(json.dumps(payload), encoding="utf-8")
        assert _run_summary(report) == 0
        row = next(
            ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("- Changes")
        )
        value_part = row.split(":", 1)[1].strip()
        fence_len = len(value_part) - len(value_part.lstrip("`"))
        assert fence_len > 0, "the value must be rendered as a fenced code span"
        # The fence is longer than the value's longest backtick run, so no
        # run inside the value can close the span (CommonMark inertness).
        longest = max(len(run) for run in _backtick_runs(injection))
        assert fence_len == longest + 1
        assert value_part.endswith("`" * fence_len)

    def test_ansi_escapes_are_flattened(self, binding_env, tmp_path, capsys):
        report = _report(tmp_path)
        payload = json.loads(report.read_text(encoding="utf-8"))
        payload["items"][6]["value"] = _INJECTIONS[4]
        report.write_text(json.dumps(payload), encoding="utf-8")
        assert _run_summary(report) == 0
        out = capsys.readouterr().out
        assert "\x1b" not in out
        assert "\x07" not in out

    def test_bidi_controls_stay_literal_but_inert_inside_the_span(
        self, binding_env, tmp_path, capsys
    ):
        # The pr-body discipline (docs/interfaces/attested-bundle-spec.md,
        # "paa attest pr"): U+2028/U+2029 and bidi controls stay literal but
        # inert inside the code span. The summary renders exactly what the
        # canonical renderer renders — one implementation, one posture.
        from paa.report.escape import _md_scalar

        report = _report(tmp_path)
        payload = json.loads(report.read_text(encoding="utf-8"))
        payload["items"][6]["value"] = _INJECTIONS[5]
        report.write_text(json.dumps(payload), encoding="utf-8")
        assert _run_summary(report) == 0
        row = next(
            ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("- Changes")
        )
        assert row == f"- Changes detected: {_md_scalar(_INJECTIONS[5])}"

    def test_a_huge_value_is_bounded_with_a_named_tail(self, binding_env, tmp_path, capsys):
        report = _report(tmp_path)
        payload = json.loads(report.read_text(encoding="utf-8"))
        payload["items"][6]["value"] = _INJECTIONS[6]
        report.write_text(json.dumps(payload), encoding="utf-8")
        assert _run_summary(report) == 0
        row = next(
            ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("- Changes")
        )
        assert "…[truncated]" in row
        assert len(row) < 500, "one bounded value must not become a huge summary row"


class TestTheNamedAbsences:
    def test_a_missing_report_becomes_a_named_note_not_a_traceback(
        self, binding_env, tmp_path, capsys
    ):
        assert _run_summary(tmp_path / "absent.json") == 0
        out = capsys.readouterr().out
        assert "no report path was provided" in out or "does not exist" in out
        assert "named refusal upstream" in out

    def test_a_hostile_report_becomes_a_named_note(self, binding_env, tmp_path, capsys):
        path = tmp_path / "report.json"
        path.write_text('{"report": "paa-report/2"}', encoding="utf-8")
        assert _run_summary(path) == 0
        out = capsys.readouterr().out
        assert "not a paa-report/1 report" in out

    def test_a_valid_report_carries_the_verdict_and_the_reviewer_items(
        self, binding_env, tmp_path, capsys
    ):
        report = _report(tmp_path, state="VERIFIED", exit_code=0)
        assert _run_summary(report) == 0
        out = capsys.readouterr().out
        assert "## PAA bundle verification" in out
        assert "VERIFIED" in out
        assert "Outcome and run ID" in out
        assert "Changes detected" in out
        assert "Bundle location, digest and signer/trust status" in out

    def test_a_state_absence_renders_as_a_named_missing(
        self, binding_env, tmp_path, capsys
    ):
        report = _report(tmp_path)
        payload = json.loads(report.read_text(encoding="utf-8"))
        items: list[dict[str, Any]] = payload["items"]
        items[6]["present"] = False
        items[6]["absence_reason"] = "git unavailable"
        report.write_text(json.dumps(payload), encoding="utf-8")
        assert _run_summary(report) == 0
        out = capsys.readouterr().out
        row = next(ln for ln in out.splitlines() if ln.startswith("- Changes"))
        assert "missing" in row and "git unavailable" in row


class TestTheTargetAndContract:
    def test_the_summary_is_written_to_github_step_summary_when_set(
        self, binding_env, tmp_path, monkeypatch
    ):
        target = tmp_path / "summary.md"
        monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(target))
        from tests.ci.test_binding_check import _load_binding

        script = _load_binding()
        report = _report(tmp_path)
        assert script.main(["summary", "--report", str(report)]) == 0
        text = target.read_text(encoding="utf-8")
        assert "## PAA bundle verification" in text

    def test_an_unwritable_target_is_operational_and_exits_one(
        self, binding_env, tmp_path, monkeypatch
    ):
        monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path))  # a directory
        from tests.ci.test_binding_check import _load_binding

        script = _load_binding()
        report = _report(tmp_path)
        assert script.main(["summary", "--report", str(report)]) == 1

    def test_a_note_is_appended_escaped_and_bounded(self, binding_env, tmp_path, capsys):
        from tests.ci.test_binding_check import _load_binding

        script = _load_binding()
        report = _report(tmp_path)
        note = "binding ok\n## injected\n" + "z" * 300
        assert script.main(["summary", "--report", str(report), "--note", note]) == 0
        out = capsys.readouterr().out
        notes = [ln for ln in out.splitlines() if ln.startswith("- note:")]
        assert len(notes) == 1, "one note, one row (newlines flattened)"
        assert "…[truncated]" in notes[0]


# ---------------------------------------------------------------------------
# Helpers. The env fixture clears GITHUB_STEP_SUMMARY so summaries go to
# stdout (assertable); _run_summary invokes the script's CLI entry.
# ---------------------------------------------------------------------------


@pytest.fixture()
def binding_env(monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)


def _run_summary(report: Path) -> int:
    from tests.ci.test_binding_check import _load_binding

    script = _load_binding()
    return script.main(["summary", "--report", str(report)])


def _backtick_runs(text: str) -> list[str]:
    runs: list[str] = []
    current = ""
    for char in text:
        if char == "`":
            current += "`"
        else:
            if current:
                runs.append(current)
            current = ""
    if current:
        runs.append(current)
    return runs
