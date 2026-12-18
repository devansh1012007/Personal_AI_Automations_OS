"""The harness engineer — ADR-0062's config-scope-only customisation path.

The improve-gate shape (propose → validate → human gate → apply) over the
one versioned config document. The module
(:mod:`paa.harness_engineer.config_proposal`) takes no ledger, no journal,
and performs no filesystem effect: apply *produces* the merged document
and the ``(old, new)`` version pair, and the caller owns the config-file
write and the journal entry. Credential material never reaches this
package (ADR-0062 §5) — connector credentials flow through
:mod:`paa.credentials` by scope, and a proposal mentioning the deny list
is refused even in values.
"""

from __future__ import annotations

from paa.harness_engineer.config_proposal import (
    ALLOWED_CONFIG_KEYS,
    DECISION_APPROVED,
    DEFAULT_MAX_DELTA_BYTES,
    DEFAULT_MAX_DEPTH,
    DENY_LIST,
    REFUSAL_VOCABULARY,
    ApplyResult,
    ApprovalDecision,
    ConfigApproval,
    ConfigProposal,
    ConfigProposalError,
    apply,
    approve,
    propose,
    validate,
)

__all__ = [
    "ALLOWED_CONFIG_KEYS",
    "DECISION_APPROVED",
    "DEFAULT_MAX_DELTA_BYTES",
    "DEFAULT_MAX_DEPTH",
    "DENY_LIST",
    "REFUSAL_VOCABULARY",
    "ApplyResult",
    "ApprovalDecision",
    "ConfigApproval",
    "ConfigProposal",
    "ConfigProposalError",
    "apply",
    "approve",
    "propose",
    "validate",
]
