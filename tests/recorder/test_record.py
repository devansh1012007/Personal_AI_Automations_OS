"""The flight record's own properties (C7.3): chain, crash markers, tamper.

The record is the artifact every other recorder surface stands on, so
its guarantees are pinned here directly, not only through the proxy and
core suites: the hash chain links every event to its predecessor, a
tampered line breaks verification at that line, a torn write is
reported as a torn tail, a record whose writer died is an honest
``started`` crash marker, and a second writer cannot splice into
another's chain.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path

import pytest

from paa.ledger.events import canonical_json
from paa.recorder.record import (
    EVENT_KINDS,
    GENESIS,
    RECORD_SCHEMA,
    RecordError,
    RunRecord,
    policy_digest,
    verify_record,
)


def _create(tmp_path: Path, run_id: str = "r1") -> RunRecord:
    return RunRecord.create(
        tmp_path / "record" / run_id,
        run_id=run_id,
        harness=("fake-harness", "--flag"),
        workspace=tmp_path,
        policy={"mode": "ask", "allow": [], "deny": [], "ask": []},
        honesty={"mediated": "proxy calls", "observed": "everything else"},
        recorder_version="paa-recorder/test",
    )


class TestTheChain:
    def test_event_zero_carries_the_genesis_word(self, tmp_path: Path) -> None:
        record = _create(tmp_path)
        events = record.events()
        assert events[0]["prev"] == GENESIS
        assert events[0]["kind"] == "run_started"
        assert events[0]["schema"] == RECORD_SCHEMA

    def test_every_event_links_to_its_predecessor(self, tmp_path: Path) -> None:
        record = _create(tmp_path)
        record.append("policy_config", {"mode": "ask"})
        record.append("snapshot_before", {"files": 3})
        events = record.events()
        assert [e["seq"] for e in events] == [0, 1, 2]
        for previous, current in pairwise(events):
            assert current["prev"] == previous["sha256"]

    def test_the_timestamp_is_inside_the_hash(self, tmp_path: Path) -> None:
        """The chain binds *when*, not just *what*.

        The attest bundle is a pure function of its inputs and pins
        same-inputs-same-root determinism; a flight record is a journal
        of real events at real times, so its honest counterpart property
        is that the timestamp is covered by the digest — backdating an
        event is tampering, and verification says so.
        """
        record = _create(tmp_path)
        record.append("policy_config", {"mode": "ask"})
        lines = (record.run_dir / "record.jsonl").read_text().splitlines()
        event = json.loads(lines[1])
        event["at"] = "2020-01-01T00:00:00+00:00"
        lines[1] = json.dumps(event, separators=(",", ":"), sort_keys=True)
        (record.run_dir / "record.jsonl").write_text("\n".join(lines) + "\n")
        verdict = verify_record(record.run_dir)
        assert not verdict.chain_ok
        assert any("digest does not match" in p for p in verdict.problems)

    def test_finalise_writes_the_last_word_and_the_final_summary(
        self, tmp_path: Path
    ) -> None:
        record = _create(tmp_path)
        record.finalise(extra={"classification": "clean_exit"})
        summary = record.summary()
        assert summary["phase"] == "final"
        assert summary["chain_root"] == record.chain_root
        assert summary["events"] == len(record.events())
        assert record.events()[-1]["kind"] == "record_finalised"
        assert record.events()[-1]["data"]["classification"] == "clean_exit"

    def test_the_summary_cannot_lie_about_the_chain_root(self, tmp_path: Path) -> None:
        record = _create(tmp_path)
        record.finalise()
        summary = json.loads((tmp_path / "record" / "r1" / "record.json").read_text())
        summary["chain_root"] = "0" * 64
        (tmp_path / "record" / "r1" / "record.json").write_text(json.dumps(summary))
        verdict = verify_record(tmp_path / "record" / "r1")
        assert not verdict.ok
        assert not verdict.summary_ok
        assert any("chain_root" in p for p in verdict.problems)


class TestThePolicyDigest:
    """P0.1's standalone recorded fact: what policy was in force, by digest.

    The summary carries ``policy_digest`` and the ``policy_config`` event
    data carries the same digest; both equal
    ``sha256(canonical_json(policy))`` — a reviewer recomputes and
    compares, never trusts. Fails before the fix: no such field exists.
    """

    def test_the_summary_and_the_event_carry_the_recomputable_digest(
        self, tmp_path: Path
    ) -> None:
        record = _create(tmp_path)
        record.append("policy_config", {"mode": "ask", "allow": [], "deny": [], "ask": []})
        record.finalise()
        summary = record.summary()
        expected = hashlib.sha256(
            canonical_json(summary["policy"]).encode("utf-8")
        ).hexdigest()
        assert summary["policy_digest"] == expected
        assert policy_digest(summary["policy"]) == expected
        config = next(e for e in record.events() if e["kind"] == "policy_config")
        assert config["data"]["policy_digest"] == expected
        # The final summary preserves the started summary's digest.
        assert summary["phase"] == "final"

    def test_the_digest_is_stamped_at_the_append_choke_point(
        self, tmp_path: Path
    ) -> None:
        """A writer that appends the policy verbatim (the recorder core's
        shape) still gets the digest — append stamps it, additively."""
        record = _create(tmp_path)
        policy = {"mode": "bypass", "allow": ["bash(*)"], "deny": [], "ask": []}
        record.append("policy_config", policy)
        event = next(e for e in record.events() if e["kind"] == "policy_config")
        assert event["data"]["policy_digest"] == policy_digest(policy)
        # The caller's payload is preserved — the stamp is additive only.
        for key, value in policy.items():
            assert event["data"][key] == value

    def test_a_caller_supplied_digest_is_left_untouched(self, tmp_path: Path) -> None:
        record = _create(tmp_path)
        record.append("policy_config", {"mode": "ask", "policy_digest": "caller-owned"})
        event = next(e for e in record.events() if e["kind"] == "policy_config")
        assert event["data"]["policy_digest"] == "caller-owned"

    def test_a_tampered_policy_breaks_the_recompute(self, tmp_path: Path) -> None:
        record = _create(tmp_path)
        record.append("policy_config", {"mode": "ask"})
        record.finalise()
        summary = record.summary()
        summary["policy"]["mode"] = "bypass"
        recomputed = hashlib.sha256(
            canonical_json(summary["policy"]).encode("utf-8")
        ).hexdigest()
        assert recomputed != summary["policy_digest"]


class TestTamperDetection:
    def _final(self, tmp_path: Path) -> Path:
        record = _create(tmp_path)
        record.append("policy_config", {"mode": "ask"})
        record.append("snapshot_before", {"files": 1})
        record.finalise()
        return tmp_path / "record" / "r1"

    def test_a_substituted_payload_breaks_the_chain_at_that_line(
        self, tmp_path: Path
    ) -> None:
        run_dir = self._final(tmp_path)
        lines = (run_dir / "record.jsonl").read_text().splitlines()
        event = json.loads(lines[1])
        event["data"]["mode"] = "bypass"
        lines[1] = json.dumps(event, separators=(",", ":"), sort_keys=True)
        (run_dir / "record.jsonl").write_text("\n".join(lines) + "\n")
        verdict = verify_record(run_dir)
        assert not verdict.chain_ok
        assert any("digest does not match" in p for p in verdict.problems)

    def test_a_truncated_tail_breaks_the_chain(self, tmp_path: Path) -> None:
        run_dir = self._final(tmp_path)
        raw = (run_dir / "record.jsonl").read_text().splitlines()
        (run_dir / "record.jsonl").write_text("\n".join(raw[:-1]) + "\n")
        verdict = verify_record(run_dir)
        assert not verdict.ok
        # The summary still says the record had the final event: the
        # count mismatch is named, not guessed.
        assert any("event count" in p for p in verdict.problems)

    def test_a_reordered_sequence_is_named_as_a_sequence_defect(
        self, tmp_path: Path
    ) -> None:
        run_dir = self._final(tmp_path)
        lines = (run_dir / "record.jsonl").read_text().splitlines()
        lines[1], lines[2] = lines[2], lines[1]
        (run_dir / "record.jsonl").write_text("\n".join(lines) + "\n")
        verdict = verify_record(run_dir)
        assert not verdict.seq_ok or not verdict.chain_ok


class TestChainClassification:
    """``verify_record``'s per-check verdict must call a broken chain broken.

    Classification rides the structured defect codes ``_scan_events``
    returns, not substrings of the prose — the three envelope-defect
    classes the old matcher missed (a missing envelope field, a foreign
    schema tag, an unknown event kind) are chain breaks like any other,
    and the torn tail stays its own field rather than a double-counted
    chain break."""

    def _record_with_mutated_line(
        self, tmp_path: Path, mutate: Callable[[dict], None]
    ) -> Path:
        record = _create(tmp_path)
        record.append("policy_config", {"mode": "ask"})
        events_path = record.events_path
        lines = events_path.read_text(encoding="utf-8").splitlines()
        event = json.loads(lines[-1])
        mutate(event)
        lines.append(canonical_json(event))
        events_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return record.run_dir

    def test_a_missing_envelope_field_is_a_chain_break(self, tmp_path: Path) -> None:
        def drop_prev(event: dict) -> None:
            del event["prev"]

        verdict = verify_record(self._record_with_mutated_line(tmp_path, drop_prev))
        assert verdict.chain_ok is False
        assert verdict.seq_ok is True
        assert any("missing the" in p for p in verdict.problems)

    def test_a_foreign_schema_tag_is_a_chain_break(self, tmp_path: Path) -> None:
        def foreign(event: dict) -> None:
            event["schema"] = "paa-record/2"

        verdict = verify_record(self._record_with_mutated_line(tmp_path, foreign))
        assert verdict.chain_ok is False
        assert verdict.seq_ok is True
        assert any("carries schema" in p for p in verdict.problems)

    def test_an_unknown_event_kind_is_a_chain_break(self, tmp_path: Path) -> None:
        def alien(event: dict) -> None:
            event["kind"] = "alien_event"

        verdict = verify_record(self._record_with_mutated_line(tmp_path, alien))
        assert verdict.chain_ok is False
        assert verdict.seq_ok is True
        assert any("unknown kind" in p for p in verdict.problems)

    def test_a_torn_tail_stays_its_own_field_not_a_chain_break(
        self, tmp_path: Path
    ) -> None:
        """The torn line is excluded from the chain, and the verified
        prefix before it still is a chain: ``torn_tail`` names the defect,
        ``chain_ok`` does not double-count it."""
        record = _create(tmp_path)
        record.append("policy_config", {"mode": "ask"})
        events_path = record.events_path
        events_path.write_text(
            events_path.read_text(encoding="utf-8") + '{"torn": tru',
            encoding="utf-8",
        )
        verdict = verify_record(record.run_dir)
        assert verdict.torn_tail is True
        assert verdict.chain_ok is True
        assert verdict.seq_ok is True


class TestCrashDiscipline:
    def test_a_writer_that_died_leaves_the_started_marker(self, tmp_path: Path) -> None:
        """The honest crash: every promised event on disk, never finalised."""
        record = _create(tmp_path)
        record.append("policy_config", {"mode": "ask"})
        # ... and then the recorder dies. No finalise.
        verdict = verify_record(tmp_path / "record" / "r1")
        assert verdict.chain_ok
        assert verdict.phase == "started"
        assert not verdict.ok
        assert any("never finalised" in p for p in verdict.problems)

    def test_a_torn_write_is_a_torn_tail_not_silence(self, tmp_path: Path) -> None:
        _record = _create(tmp_path)
        _record.finalise()
        run_dir = tmp_path / "record" / "r1"
        with (run_dir / "record.jsonl").open("a") as handle:
            handle.write('{"schema": "paa-record/1", "seq": 99, "kind": "tool_')
        verdict = verify_record(run_dir)
        assert verdict.torn_tail
        assert not verdict.ok
        assert any("torn write" in p for p in verdict.problems)

    def test_appending_onto_a_torn_tail_is_refused(self, tmp_path: Path) -> None:
        _record = _create(tmp_path)
        run_dir = tmp_path / "record" / "r1"
        with (run_dir / "record.jsonl").open("a") as handle:
            handle.write('{"schema": "paa-record/1", "seq": 9')
        resumed = RunRecord.open_existing(run_dir)  # loads the intact prefix
        with pytest.raises(RecordError, match="torn write"):
            resumed.append("policy_config", {"mode": "ask"})

    def test_an_oversized_but_complete_tail_is_not_a_torn_write(
        self, tmp_path: Path
    ) -> None:
        """A >1 MiB event line is a chain link, not a crashed writer.

        The tail check reads past any fixed window: an oversized but
        newline-terminated line verifies and extends like any other, so
        one big argv cannot wedge every append that follows it.
        """
        record = _create(tmp_path)
        record.append("tool_call", {"argv": ["python", "-c", "x" * (1 << 20)]})
        record.append("tool_result", {"ok": True})  # wedged before the fix
        record.finalise()
        verdict = verify_record(record.run_dir)
        assert verdict.ok
        assert not verdict.torn_tail


class TestTheTwoWriterDiscipline:
    def test_a_second_writer_extends_the_same_chain_no_splice_no_loss(
        self, tmp_path: Path
    ) -> None:
        """The handoff: core writes, proxy writes, core writes again.

        The recorder core holds a record while the proxy (another
        process) appends events; the core's next append must continue
        from the proxy's tail — one chain, both writers — never splice a
        parallel sequence and never drop the other's events.
        """
        first = _create(tmp_path)
        second = RunRecord.open_existing(first.run_dir)
        second.append("proxy_started", {"proxy": "paa-record-proxy"})
        second.append("tool_call", {"tool": "bash", "arguments": {}})
        # The first writer's in-memory tail is now stale: its next
        # append adopts the verified disk tail and extends it.
        first.append("child_exit", {"exit_code": 0})
        events = first.events()
        assert [e["kind"] for e in events] == [
            "run_started",
            "proxy_started",
            "tool_call",
            "child_exit",
        ]
        for previous, current in pairwise(events):
            assert current["prev"] == previous["sha256"]
        first.finalise()
        assert verify_record(first.run_dir).ok

    def test_appending_onto_a_tampered_tail_is_refused(self, tmp_path: Path) -> None:
        record = _create(tmp_path)
        lines = (record.run_dir / "record.jsonl").read_text().splitlines()
        event = json.loads(lines[0])
        event["data"]["run_id"] = "forged"
        lines[0] = json.dumps(event, separators=(",", ":"), sort_keys=True)
        (record.run_dir / "record.jsonl").write_text("\n".join(lines) + "\n")
        with pytest.raises(RecordError, match="does not verify"):
            record.append("policy_config", {"mode": "ask"})

    def test_a_resumed_record_extends_the_same_chain(self, tmp_path: Path) -> None:
        record = _create(tmp_path)
        resumed = RunRecord.open_existing(record.run_dir)
        resumed.append("policy_config", {"mode": "ask"})
        events = resumed.events()
        assert events[-1]["prev"] == events[-2]["sha256"]
        assert verify_record(record.run_dir).chain_ok

    def test_opening_a_corrupt_record_refuses_to_extend_it(
        self, tmp_path: Path
    ) -> None:
        record = _create(tmp_path)
        lines = (record.run_dir / "record.jsonl").read_text().splitlines()
        event = json.loads(lines[0])
        event["data"]["run_id"] = "forged"
        lines[0] = json.dumps(event, separators=(",", ":"), sort_keys=True)
        (record.run_dir / "record.jsonl").write_text("\n".join(lines) + "\n")
        with pytest.raises(RecordError, match="digest does not match"):
            RunRecord.open_existing(record.run_dir)

    def test_a_tail_missing_an_envelope_field_is_refused_not_keyerrored(
        self, tmp_path: Path
    ) -> None:
        """A corrupt tail line that lost an envelope field is the same
        defect class as a tampered one: the append refuses with the
        documented :class:`RecordError`, never a bare KeyError."""
        record = _create(tmp_path)
        record.append("child_exit", {"exit_code": 0})
        lines = (record.run_dir / "record.jsonl").read_text().splitlines()
        event = json.loads(lines[-1])
        del event["prev"]
        lines[-1] = json.dumps(event, separators=(",", ":"), sort_keys=True)
        (record.run_dir / "record.jsonl").write_text("\n".join(lines) + "\n")
        with pytest.raises(RecordError, match="does not verify"):
            record.append("policy_config", {"mode": "ask"})


class TestThePhaseGuard:
    """No event may extend a finalised record — its summary pins the
    chain root, so a late append is the documented refusal, from either
    door: the writer's own view, or the on-disk summary under the lock."""

    def test_a_late_append_after_finalise_is_refused(self, tmp_path: Path) -> None:
        record = _create(tmp_path)
        record.finalise()
        with pytest.raises(RecordError, match="the record is finalised"):
            record.append("tool_call", {"tool": "bash", "arguments": {}})

    def test_a_stale_writer_refuses_after_another_writer_finalised(
        self, tmp_path: Path
    ) -> None:
        """The proxy opened its record before the core finalised: its
        in-memory phase still says ``started``, and the on-disk summary —
        re-checked under the append lock — is the authority that refuses
        the late event (the "honest run verifies as broken" corruption
        this guard exists to prevent)."""
        first = _create(tmp_path)
        second = RunRecord.open_existing(first.run_dir)
        first.finalise()
        with pytest.raises(RecordError, match="the record is finalised"):
            second.append("proxy_closed", {"reason": "eof"})
        # The refusal left no orphan event behind.
        assert verify_record(first.run_dir).ok


class TestTheVocabulary:
    def test_the_event_kinds_are_closed(self, tmp_path: Path) -> None:
        record = _create(tmp_path)
        with pytest.raises(RecordError, match="closed"):
            record.append("something_new", {})

    def test_every_v1_kind_round_trips_through_the_chain(
        self, tmp_path: Path
    ) -> None:
        """The histogram a reviewer reads names every kind a writer writes."""
        record = _create(tmp_path)
        for kind in EVENT_KINDS:
            if kind in ("run_started", "record_finalised"):
                continue
            # A real producer appends its own summary policy for the
            # policy_config kind (core.py producer invariant); the cross-surface
            # digest door in verify_record rightly refuses incoherent probes.
            if kind == "policy_config":
                record.append(kind, {"mode": "ask", "allow": [], "deny": [], "ask": []})
            else:
                record.append(kind, {"probe": kind})
        record.finalise()
        verdict = verify_record(record.run_dir)
        assert verdict.ok
        for kind in EVENT_KINDS:
            if kind != "record_finalised":
                assert verdict.histogram.get(kind) == 1

    def test_a_foreign_summary_is_refused_not_reinterpreted(self, tmp_path: Path) -> None:
        run_dir = tmp_path / "record" / "foreign"
        run_dir.mkdir(parents=True)
        (run_dir / "record.json").write_text(json.dumps({"schema": "something/else"}))
        verdict = verify_record(run_dir)
        assert not verdict.schema_ok
        assert not verdict.ok
