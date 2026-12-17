"""``paa.report`` — the §6.2 run-summary model and text renderer (T-008).

The contract under test is NEW_PRODUCT_SPEC.md §6.2's own sentence: a
completed run summary must show **eleven items, in this order** — so the
order golden below hard-codes the eleven labels and asserts the renderer
emits them, numbered, in exactly that order, from the model's
``REPORT_ITEMS`` constant. Everything else the module promises is honesty
discipline: every item is a named fact or a named absence (never a blank,
never a guessed value), hostile strings render inert, the capture tier is
always two named facts (observed + mediated) and never one badge, and a
thread summary carries the thread-level facts the thread record actually
holds.

The renderer is pure: every test here builds a model through the builders
(which own all I/O) and asserts on ``render_text`` output.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from paa.observe.bundle import GitChanges, ObserveBundle
from paa.recorder.core import PolicySpec, RecordOutcome
from paa.recorder.record import RunRecord
from paa.report import REPORT_ITEMS, render_text
from paa.report.model import from_record_outcome, from_thread_record, from_verification
from paa.sandbox.base import IsolationLevel, SandboxResult
from paa.thread.record import Segment, ThreadRecord

#: §6.2's eleven items, verbatim (trailing full stop dropped where the
#: renderer composes the colon). Hard-coded here: reordering or renaming
#: ``REPORT_ITEMS`` must fail this golden, not just pass through it.
EXPECTED_LABELS: tuple[str, ...] = (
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

_HARNESS = ("python", "-c", "print('harness spoke')")


def _write_summary_record(run_dir: Path, workspace: Path) -> RunRecord:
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
    record.note_containment(
        {"backend": "subprocess", "isolation_level": "PROCESS"}
    )
    return record


def _observe_bundle(ws: Path, *, run_id: str = "run-0001") -> ObserveBundle:
    bundle = ObserveBundle(
        run_id=run_id,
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
    counts: dict[str, int] | None = None,
    attest: str = "built",
    with_summary: bool = True,
    with_observe: bool = True,
) -> RecordOutcome:
    """A synthetic but honestly-shaped RecordOutcome (the model's input).

    ``attest``: ``built`` (a bundle dir + id), ``failed`` (an error, no
    dir), ``skipped`` (``--no-attest``: neither). ``with_summary=False``
    leaves the run dir without a record summary (the partial-record
    fixture). ``with_observe=False`` leaves no observe bundle on disk.
    """
    ws = tmp_path / "ws"
    ws.mkdir(exist_ok=True)
    run_dir = tmp_path / "runs" / "run-0001"
    run_dir.mkdir(parents=True, exist_ok=True)
    record = (
        _write_summary_record(run_dir, ws)
        if with_summary
        else RunRecord(run_dir)
    )
    observe_path = run_dir / "observe-bundle.json"
    if with_observe:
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
        counts=counts if counts is not None else {},
    )


# ---------------------------------------------------------------------------
# The order golden — the spec's own §6.2 sentence, enforced
# ---------------------------------------------------------------------------


class TestTheElevenItemOrder:
    def test_the_run_summary_shows_the_eleven_items_in_the_spec_order(
        self, tmp_path: Path
    ) -> None:
        """The golden: exactly eleven numbered lines, exactly the spec's
        order, from a fully-populated run outcome."""
        outcome = _outcome(tmp_path, counts={"tool_call": 2, "tool_result": 2})
        report = from_record_outcome(outcome)
        lines = render_text(report).splitlines()
        assert len(lines) == 11, lines
        for index, (line, label) in enumerate(
            zip(lines, EXPECTED_LABELS, strict=False), start=1
        ):
            assert line.startswith(f"{index}. {label}: "), (
                f"item {index} out of spec order or mislabelled: {line!r}"
            )
        # The constant and the golden agree — reordering REPORT_ITEMS
        # silently would change the renderer's output, never the pin.
        assert [item.rstrip(".") for item in REPORT_ITEMS] == list(EXPECTED_LABELS)
        # Item 1 names the run id (the fact the JSON door had and the
        # human tail lacked).
        assert "run run-0001" in lines[0]

    def test_the_summary_block_starts_clean_and_ends_at_eleven(
        self, tmp_path: Path
    ) -> None:
        """The numbering is 1..11 with no gaps: a block that skips or
        repeats a number is a block a reviewer cannot quote."""
        report = from_record_outcome(_outcome(tmp_path))
        lines = render_text(report).splitlines()
        assert [line.split(".", 1)[0] for line in lines] == [
            str(i) for i in range(1, 12)
        ]


# ---------------------------------------------------------------------------
# Honesty: named absences over "whatever exists"
# ---------------------------------------------------------------------------


class TestNamedAbsences:
    def test_a_run_without_an_attested_bundle_names_the_absence(
        self, tmp_path: Path
    ) -> None:
        """Attest failed: item 11 says so, item 10 rolls it up; the exit
        contract itself lives in the CLI, not the renderer."""
        outcome = _outcome(tmp_path, attest="failed")
        lines = render_text(from_record_outcome(outcome)).splitlines()
        assert "attested bundle: none (attest failed: signing refused: no key)" in (
            lines[10]
        )
        assert "attest failed" in lines[9]  # item 10 rolls the absence up

    def test_a_skipped_attest_names_the_skip(self, tmp_path: Path) -> None:
        outcome = _outcome(tmp_path, attest="skipped")
        lines = render_text(from_record_outcome(outcome)).splitlines()
        assert "attested bundle: none (--no-attest)" in lines[10]

    def test_a_partial_record_renders_named_absences(self, tmp_path: Path) -> None:
        """A run killed early: no summary on disk, empty counts — the
        block names what is missing and never raises a KeyError."""
        outcome = _outcome(tmp_path, with_summary=False)
        lines = render_text(from_record_outcome(outcome)).splitlines()
        assert "missing (" in lines[3]  # item 4: no policy digest to show
        # Item 5 still renders from the observe bundle (command + child
        # containment), naming the sandbox fact it could not read:
        assert "sandbox unknown (no containment facts recorded)" in lines[4]
        assert "mediated none (unmediated run)" in lines[5]

    def test_a_partial_record_without_a_bundle_names_the_harness_absence(
        self, tmp_path: Path
    ) -> None:
        outcome = _outcome(tmp_path, with_summary=False, with_observe=False)
        lines = render_text(from_record_outcome(outcome)).splitlines()
        assert "missing (no harness command recorded)" in lines[4]

    def test_a_missing_observe_bundle_is_a_named_absence(
        self, tmp_path: Path
    ) -> None:
        outcome = _outcome(tmp_path, with_observe=False)
        lines = render_text(from_record_outcome(outcome)).splitlines()
        assert "no observe bundle on disk" in lines[1]
        assert "observed unknown (no observe bundle on disk)" in lines[5]

    def test_a_hostile_observe_bundle_is_a_named_absence(
        self, tmp_path: Path
    ) -> None:
        """A bundle file that is not a ``paa-observe-bundle/1`` is a named
        absence, never a traceback (the record_verify posture, mirrored)."""
        outcome = _outcome(tmp_path)
        outcome.observe_bundle_path.write_text('{"schema": "nope/1"}')
        lines = render_text(from_record_outcome(outcome)).splitlines()
        assert "observe bundle unreadable (ValueError)" in lines[1]
        assert "observed unknown (observe bundle unreadable (ValueError))" in lines[5]


# ---------------------------------------------------------------------------
# The capture tier: two named facts, never one badge
# ---------------------------------------------------------------------------


class TestTheCaptureTierRow:
    def test_the_capture_tier_row_names_observed_and_mediated_separately(
        self, tmp_path: Path
    ) -> None:
        """A mediated run: both facts named, no single tier badge, and the
        observed tier never upgrades to T2 from T1-only facts."""
        outcome = _outcome(
            tmp_path, counts={"tool_call": 5, "tool_result": 4, "policy_denied": 1}
        )
        line = render_text(from_record_outcome(outcome)).splitlines()[5]
        assert "observed T1" in line
        assert "mediated 5 proxied calls (1 policy denials)" in line
        assert "T2" not in line

    def test_an_unmediated_run_names_the_absence_of_mediation(
        self, tmp_path: Path
    ) -> None:
        outcome = _outcome(tmp_path, counts={})
        line = render_text(from_record_outcome(outcome)).splitlines()[5]
        assert "mediated none (unmediated run)" in line
        assert "observed T1" in line


# ---------------------------------------------------------------------------
# Hostile input renders inert
# ---------------------------------------------------------------------------


class TestHostileInput:
    def test_a_hostile_harness_string_renders_inert(self, tmp_path: Path) -> None:
        """ANSI escapes, bidi overrides and control characters in untrusted
        fields are flattened; the block stays exactly eleven lines."""
        outcome = _outcome(tmp_path, attest="failed")
        outcome.attest_error = "boom\n\x1b[2Jcleared‮reversed‬"
        outcome.run_id = "run-\x1b[31mred"
        text = render_text(from_record_outcome(outcome))
        lines = text.splitlines()
        assert len(lines) == 11, "a hostile value must not add rendered lines"
        assert "\x1b" not in text
        assert "‮" not in text  # the bidi override itself is gone
        # The hostile error text still reaches the operator, flattened:
        # the ESC byte and the newline became spaces; the override char
        # is gone entirely.
        assert "boom  [2Jcleared reversed" in text.replace("\u202e", "")

    def test_the_flattener_matches_the_attest_escape_discipline(self) -> None:
        """T-009 lifted the canonical escape helpers into
        ``paa.report.escape`` (W3-DEEP-01 §D1.4.4): the report renderer
        uses that one implementation, and the attest CLI imports it too —
        neither module may grow its own copy again."""
        import paa.cli.attest as attest_module
        from paa.report import render
        from paa.report.escape import _console_text

        # The renderer binds the canonical function, not a re-imported copy.
        assert render._console_text is _console_text

        # The semantics themselves stay pinned (the parity corpus, now a
        # behavior golden over the single canonical implementation):
        corpus = [
            ("", ""),
            ("plain", "plain"),
            ("\x1b[2J\x1b[1;31mclear and red\x1b[0m", " [2J [1;31mclear and red [0m"),
            ("‮bidi override‬", " bidi override "),
            ("line\u2028sep\u2029para", "line sep para"),
            ("nul\u0000byte\u007fdel\u009fc1", "nul byte del c1"),
            ("zero\u200bwidth", "zero width"),  # Cf: flattened to a space
            ("emoji 🚀 stays", "emoji 🚀 stays"),
        ]
        for sample, expected in corpus:
            assert _console_text(sample) == expected, sample

        # The CLI module imports the canonical helpers; it defines no copy.
        assert not any(
            hasattr(attest_module, name)
            for name in (
                "_console_text",
                "_plain_text",
                "_longest_backtick_run",
                "_md_scalar",
            )
        )


# ---------------------------------------------------------------------------
# Thread granularity: what the thread record actually holds
# ---------------------------------------------------------------------------


def _thread(tmp_path: Path, *, record_dir: Path | None) -> ThreadRecord:
    segment = Segment(
        segment_id="aaaaaaaa-0000-0000-0000-000000000001",
        harness="recorded-fake",
        started_at="2026-11-09T00:00:00.000+00:00",
        packet_sha256="f" * 64,
        ended_at="2026-11-09T00:10:00.000+00:00",
        ended_reason="completed",
        exit_code=0,
        duration_ms=1000.0,
        record_run_dir=str(record_dir) if record_dir else None,
    )
    return ThreadRecord(
        id="11111111-2222-3333-4444-555555555555",
        title="the swap demo",
        workspace=str(tmp_path / "ws"),
        created_at="2026-11-09T00:00:00.000+00:00",
        updated_at="2026-11-09T00:10:00.000+00:00",
        mandate={
            "v": 1,
            "requester_asserted": {"kind": "user", "id": "operator"},
            "identity_assurance": "asserted",
            "basis": "explicit",
            "policy_version": "f" * 64,
            "policy_label": "ask-v3",
            "scope": {"workspace": str(tmp_path / "ws")},
        },
        segments=[segment],
    )


class TestTheThreadSummary:
    def test_a_thread_summary_carries_the_mandate_and_workspace(
        self, tmp_path: Path
    ) -> None:
        """Items 2/3/4/5 at thread granularity: workspace, mandate basis +
        assurance, policy label + version, and the registry's harness
        identity (version_range + tier) for each segment."""
        # One segment whose record dir is a real run (for items 6/7), one
        # plainly-contained segment (no record dir).
        run_dir = tmp_path / "runs" / "run-0001"
        ws = tmp_path / "ws"
        ws.mkdir()
        _write_summary_record(run_dir, ws)
        _observe_bundle(ws, run_id="seg-1").write(run_dir / "observe-bundle.json")
        record = _thread(tmp_path, record_dir=run_dir)
        open_segment = Segment(
            segment_id="aaaaaaaa-0000-0000-0000-000000000002",
            harness="scripted-direct",
            started_at="2026-11-09T00:10:00.000+00:00",
            packet_sha256="e" * 64,
            record_run_dir=None,
        )
        record.segments.append(open_segment)

        lines = render_text(from_thread_record(record)).splitlines()
        assert len(lines) == 11
        assert "active · thread 11111111-2222-3333-4444-555555555555" in lines[0]
        assert f"workspace {ws}" in lines[1]
        assert "basis explicit" in lines[2]
        assert "requester user:operator" in lines[2]
        assert "assurance asserted" in lines[2]
        assert "label ask-v3" in lines[3]
        assert "version sha256:" + "f" * 12 in lines[3]
        assert "recorded-fake" in lines[4]
        assert "version unclaimed" in lines[4]
        assert "T2" in lines[4]  # the adapter's declared tier, a fact
        assert "scripted-direct" in lines[4]
        # Capture tier per segment: the real run's observed tier + the
        # plainly-contained segment named as such.
        assert "observed T1" in lines[5]
        assert "no record dir (plainly contained)" in lines[5]
        # Segment exits: one clean, one open.
        assert "1 open" in lines[7]
        assert "1 clean exit" in lines[7]

    def test_an_unreadable_segment_record_is_named_not_crashed(
        self, tmp_path: Path
    ) -> None:
        record = _thread(tmp_path, record_dir=tmp_path / "not-a-record")
        lines = render_text(from_thread_record(record)).splitlines()
        assert "n/a (record unreadable)" in lines[5]


# ---------------------------------------------------------------------------
# The verification door's builder (T-009 consumes this model unchanged)
# ---------------------------------------------------------------------------


class TestFromVerification:
    @pytest.fixture()
    def verified(self, tmp_path: Path) -> tuple[object, Path]:
        pytest.importorskip(
            "cryptography", reason="the attested bundle needs the attest extra"
        )
        from paa.attest.bundle import Approval, build_bundle, load_or_generate_key
        from paa.attest.verify import VerificationResult, verify_bundle

        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "README.md").write_text("hello\n", encoding="utf-8")

        def git(*args: str) -> None:
            subprocess.run(
                ["git", "-C", str(ws), *args], capture_output=True, text=True, check=True
            )

        git("init", "-q")
        git("config", "user.email", "t@example.invalid")
        git("config", "user.name", "T")
        git("add", "-A")
        git("commit", "-qm", "initial")
        (ws / "feature.txt").write_text("the change\n", encoding="utf-8")

        bundle = ObserveBundle(
            run_id="run-0001",
            command=("pytest", "-q"),
            workspace=str(ws),
            child={"exit_code": 0},
            classification={"state": "clean_exit"},
        ).finalise()
        evidence = tmp_path / "evidence" / "bundle.json"
        evidence.parent.mkdir()
        bundle.write(evidence)

        out = tmp_path / "bundle"
        build_bundle(
            out_dir=out,
            workspace=ws,
            goal="ship the feature",
            test_bundles=[evidence],
            approvals=[
                Approval(
                    approver_kind="cli",
                    approver_id="operator",
                    decision="approved",
                    recorded_at="2026-11-25T00:00:00+00:00",
                )
            ],
            key=load_or_generate_key(tmp_path / "home" / "attest" / "attest-key.json"),
        )
        result: VerificationResult = verify_bundle(out)
        assert result.ok, result
        return result, out

    def test_the_verified_report_carries_the_signed_facts(
        self, verified: tuple[object, Path]
    ) -> None:
        from paa.attest.verify import VerificationResult

        result: VerificationResult
        result, bundle_dir = verified  # type: ignore[assignment]
        report = from_verification(result, bundle_dir)
        lines = render_text(report).splitlines()
        assert len(lines) == 11
        # Item 1: the §6.3 state is carried as data, never recomputed.
        assert lines[0].startswith(f"1. Outcome and run ID: {result.state} · bundle ")
        # Item 3: the signed mandate section, with assurance.
        assert "goal ship the feature" in lines[2]
        assert "assurance asserted" in lines[2]
        # Item 7: the signed diff section.
        assert "dirty" in lines[6] or "clean" in lines[6]
        # Item 8: the observed test row with its exact exit status.
        assert "exit 0" in lines[7]
        # Item 9: the approval decision, not just the count.
        assert "operator approved" in lines[8]
        # Item 11: location, digest and trust status.
        assert str(bundle_dir) in lines[10]
        assert "trust self-asserted" in lines[10]
        assert report.state == result.state

    def test_the_pinned_trust_fact_replaces_the_self_asserted_default(
        self, verified: tuple[object, Path]
    ) -> None:
        from paa.attest.verify import VerificationResult

        result: VerificationResult
        result, bundle_dir = verified  # type: ignore[assignment]
        report = from_verification(result, bundle_dir, trust="trusted (pinned by --trust)")
        assert "trust trusted (pinned by --trust)" in render_text(report).splitlines()[10]


class TestTheAdvisoryContainmentLabel:
    """P2-2: the §6.2 report's item 5 renders the containment *class* —
    "advisory containment" for the process backend — from the same
    ``real_containment`` fact the bundle and the doctor read."""

    def _outcome_with_class(self, tmp_path: Path, real: bool) -> str:
        import json as _json

        from paa.report.model import from_record_outcome

        outcome = _outcome(tmp_path)
        summary_path = outcome.run_dir / "record.json"
        summary = _json.loads(summary_path.read_text(encoding="utf-8"))
        summary["containment"]["real_containment"] = real
        if real:
            summary["containment"]["backend"] = "docker"
            summary["containment"]["isolation_level"] = "NAMESPACE"
        summary_path.write_text(_json.dumps(summary), encoding="utf-8")
        report = from_record_outcome(outcome)
        return render_text(report)

    def test_a_process_backend_reports_advisory_containment(
        self, tmp_path: Path
    ) -> None:
        text = self._outcome_with_class(tmp_path, real=False)
        assert "advisory containment" in text

    def test_a_real_backend_reports_no_advisory_label(
        self, tmp_path: Path
    ) -> None:
        text = self._outcome_with_class(tmp_path, real=True)
        assert "advisory containment" not in text

