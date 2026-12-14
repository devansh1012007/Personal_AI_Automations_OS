"""The P1.4 independent review stage: findings over the exact final diff.

NEW_PRODUCT_SPEC.md P1.4: *"Allow a second harness or deterministic analyzer
to inspect the exact final diff and return structured findings. The review
result is evidence, not authorization to merge. A model cannot convert a
failing test or denied action into a pass."*

Three modules, one direction of dependence:

* :mod:`paa.review.model` — the ``paa-review/1`` shape (:class:`Finding`,
  :class:`ReviewTarget`, :class:`ReviewResult`), the structured-refusal
  channel (:class:`ReviewRefused`), and the builder that reads a bundle's
  **signed diff section** through :func:`paa.attest.verify.read_section`;
* :mod:`paa.review.analyzer` — the deterministic analyzer: a pure function
  over diff text (nothing from the bundle is ever executed — the §4.2 rule
  the verifier holds);
* :mod:`paa.review.schema` — the wire contract: the ``paa-review/1`` tag,
  the hand-written validator-subset schema, the hostile-input gate and the
  tag-refusing reader.

The stage's honest boundary: it reads, it never writes anywhere — no exit
table, no state, no verdict. Its findings are evidence; the door that prints
them decides nothing about the reviewed change.
"""

from __future__ import annotations

from paa.review.model import (
    EVIDENCE_NOTE,
    MAX_FINDINGS,
    PATTERNS,
    SEVERITIES,
    Finding,
    ReviewRefused,
    ReviewResult,
    ReviewTarget,
    from_attested_bundle,
    review_payload,
)
from paa.review.schema import (
    REVIEW_JSON_SCHEMA,
    REVIEW_SCHEMA,
    REVIEW_VERSION,
    read_review,
    review_from_payload,
    validate_review,
)

__all__ = [
    "EVIDENCE_NOTE",
    "MAX_FINDINGS",
    "PATTERNS",
    "REVIEW_JSON_SCHEMA",
    "REVIEW_SCHEMA",
    "REVIEW_VERSION",
    "SEVERITIES",
    "Finding",
    "ReviewRefused",
    "ReviewResult",
    "ReviewTarget",
    "from_attested_bundle",
    "read_review",
    "review_from_payload",
    "review_payload",
    "validate_review",
]
