"""The spend ceiling's estimator — what a run's estimated cost is, honestly (P2-4).

A cost ceiling is only as good as the number it is checked against, and the
number here is deliberately modest: it is the **cumulative cost estimated
from the token usage providers actually reported**, at the per-million-token
prices the run's record pins at spawn time. Three honesty properties hold by
construction, and every caller inherits them:

* **A floor, not a bill.** The estimate sums only *reported* usage. A
  sample the provider did not report (``None``) contributes nothing and is
  counted as :attr:`unreported_samples` — never as a fabricated zero, which
  is exactly the distinction :class:`~paa.models.base.TurnUsage` exists to
  preserve. An external CLI that never surfaces its provider usage keeps
  the estimate at its floor, and the ceiling on it never trips.
* **Zero prices mean estimation is off.** With both prices at zero no
  estimate exists at all; :attr:`estimation_active` is ``False`` and a
  caller enforcing a ceiling against this estimator skips the check and
  *says so* in its record rather than claiming to have checked.
* **Deterministic and replayable.** No clock, no I/O, no hidden state
  beyond the running totals: the same samples at the same prices always
  produce the same number, so the estimate in a run's evidence artifacts is
  recomputable on a clean machine.

The ceiling itself is enforced at the recorder proxy seam (where the
tool-call quota is enforced); this module is the arithmetic the seam
checks, kept separate so it can be fed from anywhere provider usage
becomes visible — the router's surfaced :class:`~paa.models.base.TurnUsage`
today, a usage-reporting harness tomorrow.
"""

from __future__ import annotations

import math
from typing import Any

__all__ = ["COST_CEILING_EXCEEDED", "CostEstimator"]

#: The refusal vocabulary the ceiling's ``policy_denied`` row names. A
#: reviewer greps the ledger for this exact token to find every ceiling
#: enforcement in the estate; it is exported so the enforcing seam and the
#: tests quote one constant instead of two copies of a string.
COST_CEILING_EXCEEDED: str = "COST_CEILING_EXCEEDED"


class CostEstimator:
    """The cumulative estimated cost of a run's reported token usage.

    Constructed with the run's price table and (optionally) its ceiling;
    fed usage samples with :meth:`record_usage`; read with
    :attr:`estimated_usd`, :attr:`estimation_active` and :meth:`exceeded`.
    One instance serves one run — the proxy constructs it from the run's
    own summary, so two proxies serving one run agree on the price basis
    the same way they agree on the policy.
    """

    def __init__(
        self,
        *,
        prompt_usd_per_mtok: float = 0.0,
        completion_usd_per_mtok: float = 0.0,
        ceiling_usd: float | None = None,
    ) -> None:
        if prompt_usd_per_mtok < 0 or completion_usd_per_mtok < 0:
            raise ValueError(
                "cost prices must be non-negative; a negative price is not a "
                "discount, it is a broken configuration"
            )
        if ceiling_usd is not None and (ceiling_usd < 0 or not math.isfinite(ceiling_usd)):
            raise ValueError(
                f"cost ceiling must be a finite non-negative number, got {ceiling_usd!r}"
            )
        for price in (prompt_usd_per_mtok, completion_usd_per_mtok):
            if not math.isfinite(price):
                raise ValueError(f"cost prices must be finite, got {price!r}")
        self._prompt_price = float(prompt_usd_per_mtok)
        self._completion_price = float(completion_usd_per_mtok)
        self._ceiling = ceiling_usd
        self._prompt_tokens = 0
        self._completion_tokens = 0
        self._reported_samples = 0
        self._unreported_samples = 0

    # -- the seam usage lands on -------------------------------------------

    def record_usage(
        self, prompt_tokens: int | None, completion_tokens: int | None
    ) -> None:
        """Add one usage sample; ``None`` for a side the provider did not report.

        The ``None`` arms are the honesty boundary: an unknown contributes
        nothing to the estimate and increments :attr:`unreported_samples`,
        so a record can say "N samples, M of them unreported" instead of
        presenting an incomplete sum as a complete one. A non-negative
        integer is carried verbatim; a negative or non-integer token count
        is refused loudly — a bad sample would poison the floor silently.
        """
        for name, value in (
            ("prompt_tokens", prompt_tokens),
            ("completion_tokens", completion_tokens),
        ):
            if value is None:
                continue
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(
                    f"{name} must be a non-negative integer or None (unknown), "
                    f"got {value!r}"
                )
        if prompt_tokens is None and completion_tokens is None:
            self._unreported_samples += 1
            return
        self._prompt_tokens += prompt_tokens or 0
        self._completion_tokens += completion_tokens or 0
        self._reported_samples += 1

    # -- the facts a caller reads -------------------------------------------

    @property
    def estimation_active(self) -> bool:
        """Whether any price is configured — i.e. whether estimates exist.

        ``False`` means every price is zero and no estimate is computed; a
        ceiling checked against an inactive estimator can never trip, and
        the caller must record that inactivity rather than imply a check
        ran. (The default-zero rule is the configuration's: see
        :class:`~paa.config.CostSettings`.)
        """
        return self._prompt_price > 0 or self._completion_price > 0

    @property
    def ceiling_usd(self) -> float | None:
        """The run's spend ceiling, or ``None`` when the run set none."""
        return self._ceiling

    @property
    def estimated_usd(self) -> float:
        """The cumulative estimate over reported usage, rounded to micro-dollars.

        ``0.0`` when nothing (or nothing reported) has been fed in. The
        rounding is the stable rendering: a float sum accumulates binary
        noise, and a number that rides a ledger payload should not depend
        on the order the samples arrived in beyond the arithmetic itself.
        """
        cost = (
            self._prompt_tokens / 1_000_000 * self._prompt_price
            + self._completion_tokens / 1_000_000 * self._completion_price
        )
        return round(cost, 6)

    @property
    def reported_samples(self) -> int:
        """How many usage samples carried at least one reported count."""
        return self._reported_samples

    @property
    def unreported_samples(self) -> int:
        """How many samples reported nothing at all (the honest unknowns)."""
        return self._unreported_samples

    def exceeded(self) -> bool:
        """Whether the cumulative estimate has crossed the ceiling.

        Always ``False`` when no ceiling is set or estimation is inactive —
        and the caller distinguishes those two states via
        :attr:`ceiling_usd` / :attr:`estimation_active` rather than reading
        one boolean, because "no ceiling" and "a ceiling that cannot be
        checked" are different facts a record must keep distinct.
        """
        if self._ceiling is None or not self.estimation_active:
            return False
        return self.estimated_usd > self._ceiling

    def to_json(self) -> dict[str, Any]:
        """The recordable form: prices, ceiling, estimate, sample honesty."""
        return {
            "cost_ceiling_usd": self._ceiling,
            "cost_prompt_usd_per_mtok": self._prompt_price,
            "cost_completion_usd_per_mtok": self._completion_price,
            "cost_estimated_usd": self.estimated_usd,
            "cost_estimation_active": self.estimation_active,
            "cost_reported_samples": self._reported_samples,
            "cost_unreported_samples": self._unreported_samples,
        }
