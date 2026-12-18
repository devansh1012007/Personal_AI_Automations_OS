"""Usage surfacing and the cost estimator — the spend ceiling's honest inputs.

``TurnUsage`` maps the provider layer's ``0``-when-unreported under-count to
the unknown (``None``), so a spend ceiling can tell "the provider said nothing"
apart from "the provider said zero". ``CostEstimator`` sums reported tokens
only, tracks the unreported samples it refused to guess about, and refuses a
ceiling breach deterministically.
"""

from __future__ import annotations

import pytest

from paa.models.base import CompletionResponse, TurnUsage
from paa.recorder.spend import CostEstimator


def _response(prompt: int, completion: int) -> CompletionResponse:
    return CompletionResponse(
        text="x",
        model="fake",
        prompt_tokens=prompt,
        completion_tokens=completion,
    )


class TestTurnUsageMapping:
    def test_zero_counts_map_to_the_unknown_not_a_fabricated_zero(self) -> None:
        usage = TurnUsage.from_response(_response(0, 0))
        assert usage.prompt_tokens is None
        assert usage.completion_tokens is None
        assert usage.reported is False

    def test_positive_counts_are_carried_verbatim(self) -> None:
        usage = TurnUsage.from_response(_response(120, 45))
        assert usage.prompt_tokens == 120
        assert usage.completion_tokens == 45
        assert usage.total_tokens == 165

    def test_a_zero_beside_a_positive_is_the_providers_own_report(self) -> None:
        usage = TurnUsage.from_response(_response(0, 30))
        assert usage.prompt_tokens == 0
        assert usage.completion_tokens == 30

    def test_merge_is_cumulative_across_attempts(self) -> None:
        first = TurnUsage.from_response(_response(100, 10))
        second = TurnUsage.from_response(_response(40, 5))
        merged = first.merge(second)
        assert merged.prompt_tokens == 140
        assert merged.completion_tokens == 15

    def test_merge_with_an_unknown_keeps_the_known_side(self) -> None:
        known = TurnUsage.from_response(_response(100, 10))
        merged = known.merge(TurnUsage())
        assert merged.prompt_tokens == 100
        assert merged.completion_tokens == 10


class TestCostEstimator:
    def test_unknown_samples_contribute_nothing_and_are_counted(self) -> None:
        est = CostEstimator(prompt_usd_per_mtok=1.0, completion_usd_per_mtok=2.0)
        est.record_usage(None, None)
        assert est.estimated_usd == 0.0
        assert est.unreported_samples == 1
        assert est.reported_samples == 0

    def test_estimate_uses_reported_tokens_at_the_configured_prices(self) -> None:
        est = CostEstimator(prompt_usd_per_mtok=1.0, completion_usd_per_mtok=2.0)
        est.record_usage(1_000_000, 500_000)
        assert est.estimated_usd == pytest.approx(1.0 * 1.0 + 2.0 * 0.5)

    def test_ceiling_exceeded_is_a_named_deterministic_answer(self) -> None:
        est = CostEstimator(
            prompt_usd_per_mtok=1.0,
            completion_usd_per_mtok=0.0,
            ceiling_usd=0.5,
        )
        est.record_usage(100_000, 0)
        assert est.exceeded() is False
        est.record_usage(500_000, 0)
        assert est.exceeded() is True

    def test_no_ceiling_never_trips(self) -> None:
        est = CostEstimator(prompt_usd_per_mtok=1.0, completion_usd_per_mtok=1.0)
        est.record_usage(10_000_000, 10_000_000)
        assert est.exceeded() is False

    def test_estimation_inactive_when_prices_are_zero(self) -> None:
        est = CostEstimator(ceiling_usd=10.0)
        est.record_usage(5_000, 5_000)
        assert est.estimation_active is False

    def test_negative_prices_and_bad_ceilings_are_refused(self) -> None:
        with pytest.raises(ValueError, match="non-negative"):
            CostEstimator(prompt_usd_per_mtok=-1.0)
        with pytest.raises(ValueError, match="ceiling"):
            CostEstimator(ceiling_usd=-0.5)

    def test_a_bad_sample_is_refused_loudly_not_silently_dropped(self) -> None:
        est = CostEstimator(prompt_usd_per_mtok=1.0)
        with pytest.raises(ValueError):
            est.record_usage(-5, 0)
