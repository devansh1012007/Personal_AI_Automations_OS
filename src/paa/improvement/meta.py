"""Prototypical few-shot task classification — the honest meta-learning piece.

You asked about MAML, prototypical/matching networks, memory-augmented nets, and
neuro-symbolic approaches. This module implements the one that genuinely fits a
runtime like this, and the module docstring is the place to be honest about why
the others are not here.

**Why not gradient-based MAML.** MAML learns an initialisation that adapts in a
few gradient steps. It needs a differentiable model whose weights you control, a
labelled task *distribution* split into support/query sets, and a training loop
with second-order gradients. This runtime does not own model weights (it calls
provider APIs), has no labelled task distribution, and has no training
infrastructure. Shipping a file called ``maml.py`` that did not do MAML would be
worse than not shipping it (ADR-0017).

**Why prototypical networks fit.** The metric/similarity family does not need
training at all when you already have an embedder. You represent each task class
by the *mean embedding* of its past exemplars (its "prototype"), and classify a
new task by nearest prototype in cosine space. That delivers exactly the property
that was actually wanted — *adapt from a few examples, immediately* — with no
gradient step, no labelled query set, and no weights to own. New exemplars just
shift the prototype. It degrades gracefully: when no class is close enough, it
returns ``unknown`` and a confidence margin, so the router can fall back to
asking rather than guess wrong.

Memory-augmented and neuro-symbolic ideas are already present elsewhere in the
runtime in their pragmatic forms — the fact/graph stores are the external memory,
and the deterministic policy/validation layers are the symbolic half of a
neuro-symbolic whole. This module adds the missing metric-learning capability.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import structlog

__all__ = ["Classification", "Prototype", "PrototypicalClassifier"]

log = structlog.get_logger(__name__)

# Parametrised alias: newer numpy stubs flag the bare ``np.ndarray`` under
# ``disallow_any_generics`` (strict). The dtype is float32 by construction
# (``_normalise``); the parameter carries that, not a constraint.
NDArrayF32 = np.ndarray[Any, np.dtype[np.float32]]


@dataclass(slots=True)
class Prototype:
    """A task class represented by the mean of its exemplar embeddings.

    ``vector`` is the L2-normalised mean — the unit prototype that
    :meth:`PrototypicalClassifier.classify` scores queries against.
    ``mean`` carries the *un-normalised* running mean the next
    incremental update needs: a prototype that kept only its unit
    direction has lost the mean's magnitude, and folding one more
    exemplar into the unit vector is not a running mean — the
    incremental path would drift from :meth:`PrototypicalClassifier.fit`
    on identical data. ``None`` only on a prototype constructed from a
    bare vector, whose best estimate of its own mean is that vector.
    """

    label: str
    vector: NDArrayF32
    exemplar_count: int = 0
    mean: NDArrayF32 | None = None

    def updated_with(self, embedding: NDArrayF32) -> Prototype:
        """Return a new prototype folding in one more exemplar (running mean).

        Incremental so a class adapts as new examples arrive without
        recomputing from the whole history — the "learn from few, keep
        learning" property. The update runs on the un-normalised running
        mean and re-normalises once at the end, which makes it exactly
        :meth:`PrototypicalClassifier.fit`'s prototype computed one
        exemplar at a time: folding the same exemplars in one by one and
        fitting on them all at once land on the same vector.
        """
        n = self.exemplar_count
        base = self.vector if self.mean is None else self.mean
        new_mean = np.asarray((base * n + embedding) / (n + 1), dtype=np.float32)
        return Prototype(self.label, _normalise(new_mean), n + 1, mean=new_mean)


@dataclass(slots=True)
class Classification:
    """The result of classifying a new task."""

    label: str
    confidence: float
    margin: float
    scores: dict[str, float] = field(default_factory=dict)

    @property
    def is_confident(self) -> bool:
        return self.label != "unknown"


class PrototypicalClassifier:
    """Nearest-prototype few-shot classifier over unit embeddings.

    No training loop. ``fit`` builds prototypes from labelled exemplars;
    ``add_exemplar`` folds in one more at any time; ``classify`` returns the
    nearest prototype with a confidence and a margin, or ``unknown`` when
    nothing is close enough or the top two are too similar to call.
    """

    def __init__(
        self,
        *,
        min_confidence: float = 0.55,
        min_margin: float = 0.05,
    ) -> None:
        self._prototypes: dict[str, Prototype] = {}
        self._min_confidence = min_confidence
        self._min_margin = min_margin

    def fit(self, exemplars: Sequence[tuple[str, NDArrayF32]]) -> None:
        """Build prototypes from ``(label, embedding)`` pairs.

        Each class's prototype is the L2-normalised mean of its exemplar
        embeddings — the definition of a prototypical-network prototype —
        and the un-normalised mean is kept beside it so later incremental
        updates (:meth:`add_exemplar`) continue the same running mean
        rather than approximating it from the unit vector.
        """
        grouped: dict[str, list[NDArrayF32]] = {}
        for label, emb in exemplars:
            grouped.setdefault(label, []).append(_normalise(np.asarray(emb, dtype=np.float32)))
        prototypes: dict[str, Prototype] = {}
        for label, vecs in grouped.items():
            mean = np.asarray(np.mean(vecs, axis=0), dtype=np.float32)
            prototypes[label] = Prototype(label, _normalise(mean), len(vecs), mean=mean)
        self._prototypes = prototypes
        log.debug("meta.fitted", classes=len(self._prototypes))

    def add_exemplar(self, label: str, embedding: NDArrayF32) -> None:
        """Fold one new exemplar into its class prototype (or create the class)."""
        emb = _normalise(np.asarray(embedding, dtype=np.float32))
        existing = self._prototypes.get(label)
        if existing is None:
            self._prototypes[label] = Prototype(label, emb, 1, mean=emb)
        else:
            self._prototypes[label] = existing.updated_with(emb)

    def classify(self, embedding: NDArrayF32) -> Classification:
        """Nearest prototype by cosine similarity, with an abstain option.

        Returns ``unknown`` when the best similarity is below ``min_confidence``
        or the gap to the runner-up is below ``min_margin`` — abstaining instead
        of guessing is the whole point, so a thinly-supported call falls back to
        asking rather than mislabelling. A non-finite query or a non-finite
        computed score (a broken embedder, or a prototype folded from a
        non-finite exemplar) also abstains: every comparison against NaN is
        ``False``, so the threshold guards alone would return a confident-looking
        NaN classification instead of abstaining (F09).
        """
        if not self._prototypes:
            return Classification("unknown", 0.0, 0.0)

        query = _normalise(np.asarray(embedding, dtype=np.float32))
        # F09: a non-finite embedding produces NaN similarities; guard the
        # query before the comparison-based abstention checks can be defeated.
        if not np.isfinite(query).all():
            return Classification("unknown", 0.0, 0.0)
        scores = {
            label: float(query @ proto.vector) for label, proto in self._prototypes.items()
        }
        # F09: a prototype folded from a non-finite exemplar poisons the
        # scores the same way, so the computed scores are guarded too — both
        # guards return the same abstention.
        if not all(np.isfinite(score) for score in scores.values()):
            return Classification("unknown", 0.0, 0.0)
        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        best_label, best_score = ranked[0]
        runner_up = ranked[1][1] if len(ranked) > 1 else -1.0
        margin = best_score - runner_up

        if best_score < self._min_confidence or (len(ranked) > 1 and margin < self._min_margin):
            return Classification("unknown", round(best_score, 4), round(margin, 4), scores)
        return Classification(best_label, round(best_score, 4), round(margin, 4), scores)

    @property
    def labels(self) -> list[str]:
        return sorted(self._prototypes)


def _normalise(vector: NDArrayF32) -> NDArrayF32:
    """L2-normalise so the dot product is cosine similarity."""
    norm = float(np.linalg.norm(vector))
    if norm == 0.0:
        return vector.astype(np.float32)
    return (vector / norm).astype(np.float32)
