"""The observe tail's §6.2 block — the W3-deferred wiring, under test.

These tests live in ``tests/review/`` because that is this task's test
package (the brief's write-set): T-010's task 2 wires
``paa.cli.observe``'s human tail to the landed report renderer, and the
wiring's contract is pinned here. The contract: the existing
state/exit/duration/bundle/correlation lines stay exactly as they were,
*and* the eleven §6.2 items render on the tail from what the observe bundle
actually carries — each a named fact or a named absence, never a blank,
never a guessed value, and a hostile or unreadable bundle is a named
absence, never a traceback. ``--json`` stays the metrics contract it was.
The block renders *above* the pointer lines (W4-FIX-01): the pinned
contract is that the correlation id stays the tail's last line.

**On FAIL BEFORE**: the wiring itself has a true fail-before — before
T-010, the human tail printed only the three dim lines, so any test here
asserting the eleven numbered lines fails against the pre-wave tree (the
block did not exist). The unit tests below additionally pin the
builder's honesty fields against a synthetic bundle, the same shape
``tests/report/test_schema.py`` builds.
"""

from __future__ import annotations

import json
import re
import sys
import uuid
from pathlib import Path

from typer.testing import CliRunner

from paa.cli.main import app

runner = CliRunner()


def _harness(script: str) -> list[str]:
    return ["--", sys.executable, "-c", script]


def _synthetic_metrics(bundle_path: Path) -> dict[str, object]:
    return {
        "state": "clean_exit",
        "exit_code": 0,
        "duration_ms": 5.0,
        "files_created": 1,
        "files_modified": 0,
        "files_deleted": 0,
        "git_dirty": True,
        "evidence_tier": "T1",
        "resume": "none",
        "bundle_run_id": "run-0001",
        "bundle_path": str(bundle_path),
    }


def _write_synthetic_bundle(path: Path, tmp_path: Path) -> Path:
    """A real, final, complete observe bundle on disk (the report suite's shape)."""
    from paa.observe.bundle import GitChanges, ObserveBundle

    ws = tmp_path / "ws"
    ws.mkdir(exist_ok=True)
    bundle = ObserveBundle(
        run_id="run-0001",
        command=("pytest", "-q"),
        workspace=str(ws),
        child={
            "exit_code": 0,
            "backend": "subprocess",
            "isolation_level": "PROCESS",
        },
        git=GitChanges(
            available=True,
            status=" M solo.txt\n",
            head_before="a" * 40,
            head_after="b" * 40,
            commits=({"id": "b" * 40, "subject": "the work"},),
        ),
        manifest={
            "before_count": 1,
            "after_count": 2,
            "before_incomplete": False,
            "after_incomplete": False,
            "manifest_errors": [],
            "created": [],
            "modified": [],
            "deleted": [],
        },
    )
    bundle.finalise()
    bundle.write(path)
    return path


# ---------------------------------------------------------------------------
# The wiring, end to end through the front door
# ---------------------------------------------------------------------------


class TestTheObserveTailBlock:
    def test_the_tail_keeps_its_lines_and_appends_the_eleven_items(
        self, tmp_path: Path
    ) -> None:
        """The W3 tail contract, now wired: the three original lines are
        still there, and the §6.2 block renders below them — eleven
        numbered items, in the spec's order."""
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "existing.txt").write_text("before\n", encoding="utf-8")
        result = runner.invoke(
            app,
            [
                "observe",
                "--workspace",
                str(ws),
                *_harness(
                    "import pathlib; pathlib.Path('made.txt').write_text('made')"
                ),
            ],
        )
        assert result.exit_code == 0, result.output
        assert "clean_exit exit=0" in result.output
        assert "bundle:" in result.output
        assert "correlation:" in result.output
        numbered = re.findall(r"^(\d+)\. ", result.output, flags=re.MULTILINE)
        assert [int(n) for n in numbered] == list(range(1, 12))
        assert "1. Outcome and run ID" in result.output
        assert "mediation none" in result.output
        assert "unsigned T1 observation" in result.output

    def test_the_observe_tail_keeps_the_correlation_last_and_renders_the_summary(
        self, tmp_path: Path
    ) -> None:
        """The invariant the pipeline-trace door leans on: the §6.2 summary
        block renders on the tail *above* the pointer lines, so the
        correlation id is still the last line of the whole output (the
        W4-FIX-01 repair — ed708d5 briefly printed the block after it)."""
        ws = tmp_path / "ws"
        ws.mkdir()
        result = runner.invoke(
            app,
            ["observe", "--workspace", str(ws), *_harness("print('traced')")],
        )
        assert result.exit_code == 0, result.output
        # (a) the eleven-item block renders on the tail:
        numbered = re.findall(r"^(\d+)\. ", result.output, flags=re.MULTILINE)
        assert [int(n) for n in numbered] == list(range(1, 12))
        assert "mediation none" in result.output
        assert "unsigned T1 observation" in result.output
        # (b) the correlation id is still the last line — and it parses:
        lines = [ln for ln in result.output.splitlines() if ln.strip()]
        assert lines[-1].startswith("correlation: ")
        correlation = lines[-1].split()[-1]
        assert str(uuid.UUID(correlation)) == correlation

    def test_a_failed_subject_still_leaves_the_full_block(self, tmp_path: Path) -> None:
        """The observe door's own honesty, unchanged and extended: the
        subject failing is a successful observation — the evidence block
        renders even though the door exits 1."""
        ws = tmp_path / "ws"
        ws.mkdir()
        result = runner.invoke(
            app,
            ["observe", "--workspace", str(ws), *_harness("import sys; sys.exit(3)")],
        )
        assert result.exit_code == 1
        assert "error_exit" in result.output
        numbered = re.findall(r"^(\d+)\. ", result.output, flags=re.MULTILINE)
        assert len(numbered) == 11

    def test_the_json_door_stays_the_metrics_contract(self, tmp_path: Path) -> None:
        """``--json`` is untouched: the metrics object, no §6.2 block — the
        smallest honest wiring does not grow the machine surface."""
        ws = tmp_path / "ws"
        ws.mkdir()
        result = runner.invoke(
            app,
            ["observe", "--json", "--workspace", str(ws), *_harness("pass")],
        )
        assert result.exit_code == 0
        metrics = json.loads(result.output[result.output.index("{") :])
        assert metrics["state"] == "clean_exit"
        assert "1. Outcome" not in result.output


# ---------------------------------------------------------------------------
# The builder's honesty: synthetic bundles, named absences
# ---------------------------------------------------------------------------


class TestTheTailBuilder:
    def test_a_healthy_bundle_renders_its_facts(self, tmp_path: Path) -> None:
        from paa.cli.observe import _observe_summary_report
        from paa.report.render import render_text

        bundle_path = _write_synthetic_bundle(
            tmp_path / "home" / "observe" / "run-0001" / "bundle.json", tmp_path
        )
        report = _observe_summary_report(
            uuid.UUID("0123456789abcdef0123456789abcdef"),
            ["pytest", "-q"],
            _synthetic_metrics(bundle_path),
        )
        text = render_text(report)
        assert "head " + "b" * 40 in text
        assert "backend subprocess · isolation PROCESS" in text
        assert "T1 · mediation none" in text
        assert "none witnessed" in text
        assert "unsigned T1 observation" in text
        assert report.state == "clean_exit"
        assert report.exit_code == 0

    def test_a_hostile_bundle_is_a_named_absence_never_a_traceback(
        self, tmp_path: Path
    ) -> None:
        from paa.cli.observe import _observe_summary_report
        from paa.report.render import render_text

        hostile = tmp_path / "bundle.json"
        hostile.write_bytes(b"\xff\xfe not json \x80")
        report = _observe_summary_report(
            uuid.uuid4(), ["pytest", "-q"], _synthetic_metrics(hostile)
        )
        text = render_text(report)
        assert "observe bundle unreadable" in text
        # The trusted facts this module already holds still render:
        assert "command pytest -q" in text
        assert "exit 0" in text
        # …and the bundle-sourced facts are named missing, not guessed:
        assert "2. Repository and final commit/diff identity: missing" in text
        numbered = re.findall(r"^(\d+)\. ", text, flags=re.MULTILINE)
        assert len(numbered) == 11

    def test_a_foreign_bundle_is_a_named_absence(self, tmp_path: Path) -> None:
        from paa.cli.observe import _observe_summary_report
        from paa.report.render import render_text

        foreign = tmp_path / "bundle.json"
        foreign.write_text('{"schema": "paa-record/1"}', encoding="utf-8")
        report = _observe_summary_report(
            uuid.uuid4(), ["pytest", "-q"], _synthetic_metrics(foreign)
        )
        text = render_text(report)
        assert "observe bundle unreadable" in text

    def test_an_absent_bundle_is_a_named_absence(self, tmp_path: Path) -> None:
        from paa.cli.observe import _observe_summary_report
        from paa.report.render import render_text

        report = _observe_summary_report(
            uuid.uuid4(),
            ["pytest", "-q"],
            _synthetic_metrics(tmp_path / "absent" / "bundle.json"),
        )
        text = render_text(report)
        assert "observe bundle absent" in text
        assert "backend/isolation unknown" in text
