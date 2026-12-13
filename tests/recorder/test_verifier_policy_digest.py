"""The reviewer's digest door: ``verify_record`` recomputes the recorded
``policy_digest`` and never trusts it.

The record-format contract (``docs/interfaces/record-format.md``) makes
"what policy was in force" a *standalone recorded fact*: ``policy_digest``
rides the summary and the ``policy_config`` event data, and a reviewer
**recomputes** ``sha256(canonical_json(summary.policy))`` and compares —
"recomputes and compares, never trusts". Until T-002R the verifier never
recomputed it: a summary whose ``policy`` was edited in place (the
summary is *not* inside the hash chain — only the events are) verified
green with a stale digest, and a record whose ``policy_config`` payload
was swapped and coherently re-chained while its stamped digest was left
stale also verified green. Both are pinned here through the real
``verify_record`` door, and both failed before the recompute existed.

Three bounds are stated, not hidden:

* Absence is honest. The digest keys are additive inside ``paa-record/1``
  (the format doc's own rule); a record or event that never carried them
  is not graded on them. Presence is what is verified: a record that
  *claims* a digest must have one that recomputes — a present-but-null or
  foreign-typed stamp is a refused claim, not an absence, and a
  ``policy_config`` payload that is not an object is a defect, not an old
  event.
* The two surfaces must agree. The summary is the one part of the record
  the chain does not cover; the ``policy_config`` stamp rides the hash
  chain. Each surface recompute alone cannot see the two disagree, so the
  verifier compares them: a summary rewritten under a *recomputed* digest
  while the chain-protected event stamp still names the original policy is
  refused by name. The shipped producer stamps both surfaces with the same
  policy (``recorder/core.py`` — create with P, then one ``policy_config``
  append with the same P), so agreement is the honest shape, and the
  fixtures here mirror that invariant.
* A fully coherent rewrite (payload swapped, stamp recomputed, chain
  re-walked, summary re-stamped) remains indistinguishable from an honest
  record by any offline check — the record chain carries no signature.
  The recompute doors close the partial tamper classes (edited summary
  with stale digest; swapped payload with stale stamp; the summary-only
  rewrite); the residual is the format's own, and it is why the attested
  bundle signs its record blob at the attestation point.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from paa.ledger.events import canonical_json
from paa.recorder.record import (
    GENESIS,
    RunRecord,
    policy_digest,
    verify_record,
)

#: The envelope fields the event digest covers, in the record's own order
#: (``record.py``'s ``_ENVELOPE``) — the tests re-chain honestly, so the
#: recomputed digests use the same construction, not a private helper.
_ENVELOPE = ("schema", "seq", "at", "kind", "data", "prev")


def _event_sha(event: dict) -> str:
    """One event's envelope digest, the chain's own construction."""
    payload = {key: event[key] for key in _ENVELOPE}
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _rechain(events: list[dict]) -> str:
    """Recompute every event's digest and prev link, oldest first; the
    return value is the new chain root. This is what a coherent rewrite
    looks like — the chain alone cannot see it."""
    prev = GENESIS
    for event in events:
        event["prev"] = prev
        payload = {key: event[key] for key in _ENVELOPE}
        event["sha256"] = hashlib.sha256(
            canonical_json(payload).encode("utf-8")
        ).hexdigest()
        prev = event["sha256"]
    return prev


def _write_events(run_dir: Path, events: list[dict]) -> None:
    (run_dir / "record.jsonl").write_text(
        "\n".join(canonical_json(event) for event in events) + "\n",
        encoding="utf-8",
    )


def _read_events(run_dir: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in (run_dir / "record.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]


#: The policy an honest record carries on BOTH surfaces: the summary's
#: ``policy`` field and the ``policy_config`` event's payload. The shipped
#: producer appends the same policy it writes into the summary
#: (``recorder/core.py`` — create with P, then one ``policy_config`` append
#: with the same P), so the fixture mirrors that invariant instead of
#: inventing divergent surfaces the real writer never produces.
_POLICY = {"mode": "ask", "allow": [], "deny": [], "ask": []}


def _create(tmp_path: Path, run_id: str = "r1") -> RunRecord:
    """A producer-shaped record: created with policy P and carrying the one
    ``policy_config`` event the producer appends, with the same P. The
    caller finalises or extends it."""
    record = RunRecord.create(
        tmp_path / "record" / run_id,
        run_id=run_id,
        harness=("fake-harness", "--flag"),
        workspace=tmp_path,
        policy=dict(_POLICY),
        honesty={"mediated": "proxy calls", "observed": "everything else"},
        recorder_version="paa-recorder/test",
    )
    record.append("policy_config", dict(_POLICY))
    return record


def _edit_summary(run_dir: Path, mutate: object) -> dict:
    summary = json.loads((run_dir / "record.json").read_text(encoding="utf-8"))
    mutate(summary)
    (run_dir / "record.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8"
    )
    return summary


class TestTheVerifierRecomputesThePolicyDigest:
    """The summary's digest is a claim; the verifier checks it."""

    def test_the_verifier_recomputes_the_policy_digest(
        self, tmp_path: Path
    ) -> None:
        """An edited summary policy with a stale digest must fail the
        record. The summary is the one part of the record the chain does
        not cover — this recompute is the only door on it — and before
        the fix the verifier returned ok=True with the lie in place."""
        record = _create(tmp_path)
        record.finalise()

        def swap_policy(summary: dict) -> None:
            summary["policy"]["mode"] = "bypass"

        _edit_summary(record.run_dir, swap_policy)
        verdict = verify_record(record.run_dir)
        assert verdict.ok is False
        assert verdict.summary_ok is False
        assert any("policy_digest" in p for p in verdict.problems)

    def test_an_honest_record_passes_the_recompute(self, tmp_path: Path) -> None:
        """The recompute must be exact, not paranoid: the summary digest
        of an honest record recomputes to itself and the record stays
        green — a tampered summary policy flips it (the test above)."""
        record = _create(tmp_path)
        record.finalise()
        verdict = verify_record(record.run_dir)
        assert verdict.ok, list(verdict.problems)
        assert verdict.summary_ok is True

    def test_a_summary_edited_under_a_recomputed_digest_is_refused_by_the_event_stamp(
        self, tmp_path: Path
    ) -> None:
        """The summary-only coherent rewrite: the policy is edited AND the
        summary digest honestly recomputed over the edit, so the summary
        surface verifies against itself — and the chain-protected
        ``policy_config`` stamp still names the original policy. Each
        recompute door passes alone; the refusal names the disagreement
        between the two surfaces, because the event stamp rides the chain
        and the rewrite is distinguishable from an honest record after
        all."""
        record = _create(tmp_path)
        record.finalise()

        def coherent_rewrite(summary: dict) -> None:
            summary["policy"] = {
                "mode": "bypass",
                "allow": [],
                "deny": [],
                "ask": [],
            }
            summary["policy_digest"] = policy_digest(summary["policy"])

        _edit_summary(record.run_dir, coherent_rewrite)
        verdict = verify_record(record.run_dir)
        assert verdict.chain_ok is True  # the untouched event chain is coherent
        assert verdict.ok is False
        assert verdict.summary_ok is False
        assert any("policy_config" in p for p in verdict.problems)

    def test_a_null_digest_is_a_refused_claim_not_an_absent_one(
        self, tmp_path: Path
    ) -> None:
        """A summary whose ``policy_digest`` is present but null has
        *claimed* a digest and voided it: that is a defect on the claim,
        not the honest absence an old record carries. Grading null as
        absence would let a tamperer blank the stamp over an edited
        policy and verify green — and the event door already refuses a
        null stamp, so the two surfaces must not disagree on the
        semantics."""
        record = _create(tmp_path)
        record.finalise()

        def null_digest_and_edited_policy(summary: dict) -> None:
            summary["policy"]["mode"] = "bypass"
            summary["policy_digest"] = None

        _edit_summary(record.run_dir, null_digest_and_edited_policy)
        verdict = verify_record(record.run_dir)
        assert verdict.ok is False
        assert verdict.summary_ok is False
        assert any("policy_digest" in p for p in verdict.problems)

    def test_a_record_without_a_policy_config_event_still_verifies(
        self, tmp_path: Path
    ) -> None:
        """Backward compat for the cross-surface door: a record that never
        carried a ``policy_config`` event has no event stamp to compare
        against, and absence stays honest — the summary door alone grades
        the stamped digest and the record verifies green."""
        record = RunRecord.create(
            tmp_path / "record" / "bare",
            run_id="bare",
            harness=("fake-harness", "--flag"),
            workspace=tmp_path,
            policy=dict(_POLICY),
            honesty={"mediated": "proxy calls", "observed": "everything else"},
            recorder_version="paa-recorder/test",
        )
        record.finalise()
        verdict = verify_record(record.run_dir)
        assert verdict.ok, list(verdict.problems)
        assert verdict.summary_ok is True

    def test_a_summary_without_the_digest_key_is_not_graded_on_it(
        self, tmp_path: Path
    ) -> None:
        """The digest keys are additive inside /1: an old record that
        never carried ``policy_digest`` is honestly ungraded on the
        recompute — presence is what is verified."""
        record = _create(tmp_path)
        record.finalise()

        def drop_digest(summary: dict) -> None:
            del summary["policy_digest"]

        _edit_summary(record.run_dir, drop_digest)
        verdict = verify_record(record.run_dir)
        assert verdict.summary_ok is True
        assert not any("policy_digest" in p for p in verdict.problems)

    def test_a_non_object_policy_is_named_not_crashed(self, tmp_path: Path) -> None:
        """A summary whose ``policy`` was swapped to a non-object still
        gets a structured verdict: the digest cannot recompute over it,
        and the verdict says so instead of raising."""
        record = _create(tmp_path)
        record.finalise()

        def swap_policy_shape(summary: dict) -> None:
            summary["policy"] = ["not", "an", "object"]

        _edit_summary(record.run_dir, swap_policy_shape)
        verdict = verify_record(record.run_dir)
        assert verdict.ok is False
        assert verdict.summary_ok is False
        assert any("policy" in p for p in verdict.problems)


class TestTheEventStampInvariant:
    """The ``policy_config`` event carries the same digest, stamped at
    the append choke point; a record that claims a stamp must have one
    that recomputes over its own payload."""

    def test_a_rechained_record_with_a_stale_stamp_is_refused(
        self, tmp_path: Path
    ) -> None:
        """The coherent-rewrite attack class the W0R investigation named:
        the ``policy_config`` payload is swapped to a different policy,
        every chain digest from that event onward is honestly recomputed,
        and the summary's ``chain_root`` is updated to match — the chain
        verifies, and only the *stamp* is left stale. The digest door
        names it: the stamped digest no longer recomputes over the
        payload it claims to stamp."""
        record = _create(tmp_path)
        record.append("snapshot_before", {"files": 1})
        record.finalise()
        run_dir = record.run_dir

        lines = _read_events(run_dir)
        config = next(e for e in lines if e["kind"] == "policy_config")
        stale_stamp = config["data"]["policy_digest"]
        # Swap the payload; keep the old stamp. Everything downstream is
        # re-chained honestly — exactly the rewrite the chain alone
        # cannot see.
        config["data"] = {"mode": "bypass", "policy_digest": stale_stamp}
        root = _rechain(lines)
        _write_events(run_dir, lines)
        summary = json.loads((run_dir / "record.json").read_text(encoding="utf-8"))
        summary["chain_root"] = root
        (run_dir / "record.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8"
        )

        verdict = verify_record(run_dir)
        assert verdict.chain_ok is True  # the re-chain is coherent
        assert verdict.ok is False
        assert verdict.summary_ok is False
        assert any("policy_config" in p for p in verdict.problems)

    def test_an_event_without_the_stamp_key_is_not_graded_on_it(
        self, tmp_path: Path
    ) -> None:
        """Old events lack the stamp; absence is not a defect."""
        record = _create(tmp_path)
        record.finalise()
        run_dir = record.run_dir
        events = _read_events(run_dir)
        for event in events:
            event.get("data", {}).pop("policy_digest", None)
        root = _rechain(events)
        _write_events(run_dir, events)
        summary = json.loads((run_dir / "record.json").read_text(encoding="utf-8"))
        summary["chain_root"] = root
        (run_dir / "record.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8"
        )

        verdict = verify_record(run_dir)
        assert verdict.summary_ok is True
        assert not any("policy_config" in p for p in verdict.problems)

    def test_a_policy_config_event_whose_data_is_not_an_object_is_named(
        self, tmp_path: Path
    ) -> None:
        """A swapped payload reshaped to a list must not shed its way past
        the stamp door: the kind exists to carry a policy object, so
        non-object data is a named defect, not a silently skipped old
        event. The chain here is re-walked honestly — the payload's
        shape, not the chain, is what fails."""
        record = _create(tmp_path)
        record.append("snapshot_before", {"files": 1})
        record.finalise()
        run_dir = record.run_dir

        lines = _read_events(run_dir)
        config = next(e for e in lines if e["kind"] == "policy_config")
        config["data"] = ["not", "an", "object"]
        root = _rechain(lines)
        _write_events(run_dir, lines)
        summary = json.loads((run_dir / "record.json").read_text(encoding="utf-8"))
        summary["chain_root"] = root
        (run_dir / "record.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8"
        )

        verdict = verify_record(run_dir)
        assert verdict.chain_ok is True  # the re-chain is coherent
        assert verdict.ok is False
        assert verdict.summary_ok is False
        assert any("policy_config" in p for p in verdict.problems)


@pytest.mark.parametrize("presence", [("summary",), ("event",)])
def test_a_forged_digest_value_is_refused_wherever_it_claims(
    tmp_path: Path, presence: tuple[str, ...]
) -> None:
    """A digest value that no canonical JSON of the recorded policy
    produces is refused at the surface it claims: the summary's field,
    or the event's stamp."""
    record = _create(tmp_path)
    record.finalise()
    run_dir = record.run_dir

    if presence == ("summary",):
        summary = json.loads((run_dir / "record.json").read_text(encoding="utf-8"))
        summary["policy_digest"] = "0" * 64
        (run_dir / "record.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8"
        )
    else:
        events = _read_events(run_dir)
        for event in events:
            if event["kind"] == "policy_config":
                event["data"]["policy_digest"] = "0" * 64
                event["sha256"] = _event_sha(event)
        _write_events(run_dir, events)
        # Only the event's digest was rewritten (re-stamped over the
        # forged stamp); the summary's chain_root is now stale too — the
        # chain door also fails, which is fine: the point is the record
        # is refused with the policy digest named among the problems.

    verdict = verify_record(run_dir)
    assert verdict.ok is False
    assert any("policy_digest" in p for p in verdict.problems)
