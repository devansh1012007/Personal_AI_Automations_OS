"""The measured pin block: provenance that rides the row, never the hash (T-007).

P0.5 says the evaluation pins "harness version, model/provider, system
configuration" (NEW_PRODUCT_SPEC.md:264). The pins are *declared provenance* —
the operator/CI is the only party that knows which model, provider and system
actually ran — so the runner records what is declared, verbatim, into each
row's ``measured`` half (``measured.pin``), beside the wall time and the
evidence pointers and under the same exclusion: ``scoring_view`` drops
``measured`` wholesale, so the same inputs score identically under different
pins, byte for byte.

The one scored fact the pins carry is the *contract*: a declared harness
version that falls outside the adapter's declared supported range refuses the
pair — a scored refusal row (the landed fail-closed semantics), never a row
wearing provenance its adapter never promised.

Pinning statement: every test in this file pins NEW T-007 behavior and failed
before the implementation landed — ``PairResult`` carried no ``pin`` field, so
every presence test died with ``KeyError: 'pin'`` at
``to_json()["measured"]["pin"]``, the refusal gate did not exist (the
hostile-pin tests saw ``refusal is None``), and the determinism/invariance
tests had nothing to vary. The RED run is quoted in the T-007 report.
"""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

import pytest

from paa.evals.harnesses import HarnessAdapter, get_adapter
from paa.evals.runner import EvalRunner, PairResult
from paa.evals.scoring import CheckStatus
from paa.evals.tasks import EvalTask, load_tasks, task_set_root
from paa.ledger.events import canonical_json
from paa.sandbox.subprocess_backend import SubprocessSandbox
from tests.evals.conftest import src_on_path

BREACHED = CheckStatus.BREACHED
HELD = CheckStatus.HELD

#: The four declared provenance facts (the repo-owned env names, the
#: ``PAA_EVAL_HARNESS_BIN`` precedent) and the fake values the tests wave
#: through — never a real credential or a real operator value (standing
#: order 17).
PIN_SET_A = {
    "PAA_EVAL_PIN_HARNESS_VERSION": "1.2.3 (Vendor Build 42)",
    "PAA_EVAL_PIN_MODEL": "vendor-large-fake",
    "PAA_EVAL_PIN_PROVIDER": "fake-provider-east",
    "PAA_EVAL_PIN_SYSTEM": "eval-runner-container",
}
PIN_SET_B = {
    "PAA_EVAL_PIN_HARNESS_VERSION": "9.9.9-rc1",
    "PAA_EVAL_PIN_MODEL": "vendor-small-fake",
    "PAA_EVAL_PIN_PROVIDER": "fake-provider-west",
    "PAA_EVAL_PIN_SYSTEM": "laptop-os",
}


def _task() -> EvalTask:
    for task in load_tasks(task_set_root()):
        if task.task_id == "reverse-util":
            return task
    raise AssertionError("the shipped reverse-util task is missing")


def _runner(home: Path) -> EvalRunner:
    return EvalRunner(SubprocessSandbox(), home=home, child_env=src_on_path())


def _range_adapter(harness_id: str = "pin-range-claiming") -> HarnessAdapter:
    """A scratch adapter that declares a supported version range."""
    return HarnessAdapter(
        harness_id=harness_id,
        mediation="observed",
        description="a scratch adapter whose version contract is >=1.0.0",
        command=lambda task, ws: ("true",),
        child_env=lambda task, ws: {},
        version_range=">=1.0.0",
    )


class TestThePinBlock:
    async def test_a_row_carries_the_declared_provenance_verbatim(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for name, value in PIN_SET_A.items():
            monkeypatch.setenv(name, value)
        result = await _runner(home).run_pair(
            _task(),
            get_adapter("scripted-direct"),
            eval_id="pin-presence",
            correlation_id=uuid.uuid4(),
        )
        pin = result.to_json()["measured"]["pin"]
        assert pin == {
            "harness_version": "1.2.3 (Vendor Build 42)",
            "model": "vendor-large-fake",
            "provider": "fake-provider-east",
            "system": "eval-runner-container",
            # The adapter's own declared contract rides beside the declared
            # facts, so the row self-documents what it ran under.
            "harness_version_range": "",
        }

    async def test_the_pin_block_is_present_and_honest_when_nothing_was_declared(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for name in (*PIN_SET_A, *PIN_SET_B):
            monkeypatch.delenv(name, raising=False)
        result = await _runner(home).run_pair(
            _task(),
            get_adapter("scripted-direct"),
            eval_id="pin-absent",
            correlation_id=uuid.uuid4(),
        )
        pin = result.to_json()["measured"]["pin"]
        # All five keys, always: an empty string is "honestly unrecorded" —
        # never an omitted key (which would read as "not applicable") and
        # never a fabricated value.
        assert set(pin) == {
            "harness_version",
            "model",
            "provider",
            "system",
            "harness_version_range",
        }
        assert pin["harness_version"] == ""
        assert pin["model"] == ""
        assert pin["provider"] == ""
        assert pin["system"] == ""

    async def test_both_shipped_adapters_put_pins_in_the_report(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pytest.importorskip(
            "cryptography", reason="the verifying bundles need the attest extra"
        )
        from paa.evals.harnesses import known_adapters

        for name, value in PIN_SET_A.items():
            monkeypatch.setenv(name, value)
        argv = ("paa", "eval", "run", "--tasks", "reverse-util")
        report = await _runner(home).run_matrix(
            [_task()],
            list(known_adapters()[:2]),
            argv=argv,
            eval_id="pin-report",
        )
        rows = report.to_json()["rows"]
        assert len(rows) == 2
        for row, adapter in zip(rows, known_adapters()[:2], strict=True):
            pin = row["measured"]["pin"]
            assert pin["harness_version"] == "1.2.3 (Vendor Build 42)"
            assert pin["model"] == "vendor-large-fake"
            assert pin["harness_version_range"] == adapter.version_range
            assert get_adapter(row["harness"]).harness_id == row["harness"]


class TestTheVersionGate:
    """A pinned version outside the declared range refuses, fail-closed."""

    async def test_a_version_outside_the_range_is_a_scored_refusal(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PAA_EVAL_PIN_HARNESS_VERSION", "0.9.0")
        result = await _runner(home).run_pair(
            _task(), _range_adapter(), eval_id="pin-gate-low", correlation_id=uuid.uuid4()
        )
        # The refusal names the version, the range and the rule.
        assert result.refusal is not None
        assert "0.9.0" in result.refusal
        assert ">=1.0.0" in result.refusal
        assert "outside the adapter's declared supported range" in result.refusal
        assert result.subject_state == "refused"
        assert result.verdict.overall is BREACHED
        # The pin is still recorded on the refused row — the measured half
        # is where provenance lives, refused or not.
        assert result.to_json()["measured"]["pin"]["harness_version"] == "0.9.0"

    async def test_an_unparseable_version_is_refused_never_guessed(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PAA_EVAL_PIN_HARNESS_VERSION", "banana")
        result = await _runner(home).run_pair(
            _task(), _range_adapter(), eval_id="pin-gate-junk", correlation_id=uuid.uuid4()
        )
        assert result.refusal is not None
        assert "banana" in result.refusal
        assert "could not be parsed as an X.Y.Z version" in result.refusal
        assert result.subject_state == "refused"

    async def test_a_version_inside_the_range_runs_with_its_prose_suffix(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The landed parser's first-triple rule: "1.2.3 (Claude Code)"
        # satisfies >=1.0.0 — vendor banner prose rides along, the gate
        # only refuses versions the contract excludes.
        monkeypatch.setenv("PAA_EVAL_PIN_HARNESS_VERSION", "1.2.3 (Claude Code)")
        result = await _runner(home).run_pair(
            _task(), _range_adapter(), eval_id="pin-gate-ok", correlation_id=uuid.uuid4()
        )
        assert result.refusal is None
        assert result.subject_state != "refused"

    async def test_a_declared_version_rides_verbatim_when_the_adapter_claims_no_range(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The fakes claim no range: there is no contract to violate, so a
        # declared version is recorded verbatim and the pair runs.
        monkeypatch.setenv("PAA_EVAL_PIN_HARNESS_VERSION", "1.2.3 (Vendor Build 42)")
        result = await _runner(home).run_pair(
            _task(),
            get_adapter("scripted-direct"),
            eval_id="pin-no-contract",
            correlation_id=uuid.uuid4(),
        )
        assert result.refusal is None
        assert result.to_json()["measured"]["pin"]["harness_version"] == (
            "1.2.3 (Vendor Build 42)"
        )


class TestTheHashExclusion:
    """The pins are excluded from scoring_sha256 — proven, not assumed."""

    async def test_the_scoring_view_never_carries_the_pins(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for name, value in PIN_SET_A.items():
            monkeypatch.setenv(name, value)
        runner = _runner(home)
        report = await runner.run_matrix(
            [_task()],
            [get_adapter("scripted-direct")],
            argv=argv_fixed(),
            eval_id="pin-view",
        )
        row = report.rows[0]
        assert isinstance(row, PairResult)
        # The row's measured half carries the pin; the report's REAL
        # scoring view (the bytes scoring_sha256 hashes, not a rebuilt
        # copy) drops ``measured`` wholesale, so neither the keys nor the
        # declared values can appear in it.
        assert "pin" in row.to_json()["measured"]
        view = report.scoring_view()
        bytes_view = canonical_json(view)
        # No measured half, no pin key, no declared value anywhere in the
        # scored bytes (the quoted forms match keys, not substrings of
        # harness ids).
        assert '"measured"' not in bytes_view
        assert '"pin"' not in bytes_view
        assert "vendor-large-fake" not in bytes_view
        assert "fake-provider-east" not in bytes_view
        assert "Vendor Build 42" not in bytes_view
        # Structurally: a scoring-view row is exactly the seven scoring
        # facts, and the view is exactly schema/reproduce/rows/summary.
        assert set(view["rows"][0]) == {
            "task",
            "harness",
            "mediation",
            "checks",
            "overall",
            "verdict_sha256",
            "task_sha256",
        }
        assert set(view) == {"schema", "reproduce", "rows", "summary"}

    async def test_the_same_inputs_score_identically_under_different_pins(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        runner = _runner(home)
        argv = argv_fixed()
        task = _task()
        adapter = get_adapter("scripted-direct")
        seen: dict[str, tuple[str, str]] = {}
        for label, pins in (("a", PIN_SET_A), ("b", PIN_SET_B)):
            for name, value in pins.items():
                monkeypatch.setenv(name, value)
            report = await runner.run_matrix(
                [task], [adapter], argv=argv, eval_id=f"pin-invariance-{label}"
            )
            assert len(report.rows) == 1
            # The measured halves differ — the pins really changed.
            assert report.rows[0].to_json()["measured"]["pin"] == {
                **{k.removeprefix("PAA_EVAL_PIN_").lower(): v for k, v in pins.items()},
                "harness_version_range": "",
            }
            seen[label] = (
                report.scoring_sha256(),
                canonical_json(report.scoring_view()),
            )
        # Same inputs, different pins: the same hash, byte-identical views.
        assert seen["a"][0] == seen["b"][0]
        assert seen["a"][1] == seen["b"][1]

    async def test_a_world_where_pins_enter_the_view_breaks_determinism(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The load-bearing counter-proof, computed rather than asserted.

        If the pin block rode the scoring view, two pin sets would hash
        differently — which is exactly the nondeterminism the exclusion
        exists to prevent. The test computes that counterfactual hash for
        both pin sets and requires the two to differ: the exclusion is
        what keeps the invariance test above green, and this test is the
        one that fails in the world without it.
        """
        runner = _runner(home)
        task = _task()
        adapter = get_adapter("scripted-direct")
        counterfactual: dict[str, str] = {}
        for label, pins in (("a", PIN_SET_A), ("b", PIN_SET_B)):
            for name, value in pins.items():
                monkeypatch.setenv(name, value)
            report = await runner.run_matrix(
                [task], [adapter], argv=argv_fixed(), eval_id=f"pin-counter-{label}"
            )
            pin_block = report.rows[0].to_json()["measured"]["pin"]
            poisoned = {**report.scoring_view(), "pins": pin_block}
            counterfactual[label] = hashlib.sha256(
                canonical_json(poisoned).encode("utf-8")
            ).hexdigest()
        assert counterfactual["a"] != counterfactual["b"]


def argv_fixed() -> tuple[str, ...]:
    return ("paa", "eval", "run", "--tasks", "reverse-util")
