"""Exception hierarchy for the cognitive runtime.

Design rule: every exception carries enough structured context to be written
straight into a ledger event payload without the caller having to reconstruct
what went wrong. That is why each class takes explicit fields rather than a
formatted message.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "BudgetExceededError",
    "ContextInsufficientError",
    "ContradictionError",
    "IdempotencyViolation",
    "LedgerError",
    "PaaError",
    "PermissionDeniedError",
    "PolicyViolation",
    "RecursionGuardError",
    "ReplayIntegrityError",
    "SandboxError",
    "SandboxTimeout",
    "SchemaValidationError",
    "SecurityScanError",
    "SkillContractError",
    "StorageError",
    "ValidationError",
]


class PaaError(Exception):
    """Base for every runtime error.

    ``details`` is merged into the ledger event payload verbatim, so keys should
    be JSON-serialisable and stable enough to query on later.
    """

    def __init__(self, message: str, **details: Any) -> None:
        super().__init__(message)
        self.message = message
        self.details: dict[str, Any] = details

    def __str__(self) -> str:
        if not self.details:
            return self.message
        rendered = ", ".join(f"{k}={v!r}" for k, v in sorted(self.details.items()))
        return f"{self.message} ({rendered})"

    def to_payload(self) -> dict[str, Any]:
        """Structured form for ledger persistence."""
        return {"error_type": type(self).__name__, "message": self.message, **self.details}


# ---------------------------------------------------------------------------
# Ledger + recovery
# ---------------------------------------------------------------------------


class LedgerError(PaaError):
    """Base for append-only ledger failures."""


class IdempotencyViolation(LedgerError):
    """Reserved vocabulary. No runtime path raises this today.

    A duplicate idempotency key never surfaces as this exception:
    :meth:`~paa.ledger.store.LedgerStore.append` detects the duplicate inside
    its transaction and returns the *existing* event, which is how at-least-once
    delivery is made effectively-once without an error round-trip. The class is
    kept as reserved vocabulary for a future caller that wants the duplicate
    signalled, and the guidance stands for it: the condition is frequently
    *benign*, and a caller that catches it should treat the existing event as
    authoritative.
    """

    def __init__(self, idempotency_key: str, existing_sequence_id: int | None = None) -> None:
        super().__init__(
            "duplicate ledger event suppressed",
            idempotency_key=idempotency_key,
            existing_sequence_id=existing_sequence_id,
        )
        self.idempotency_key = idempotency_key
        self.existing_sequence_id = existing_sequence_id


class ReplayIntegrityError(LedgerError):
    """Replay produced a state that disagrees with observed reality.

    A projected workspace checksum that does not match what is actually on
    disk is the signal that a crash left the filesystem drifted from the
    log. **No code path raises this today**: the recovery sweep
    (:mod:`paa.ledger.recovery`) reconciles drift by restoring the
    workspace from its snapshot and recording a rollback event for the
    human, not by raising — the sweep decides to heal, and says so in the
    ledger. The class is reserved for that sweep, or a future caller, to
    escalate a mismatch it decides must not be healed silently; a caller
    that wraps recovery expecting this error will not see it, and callers
    should treat drift detection as the sweep's ledger events, not this
    exception.
    """

    def __init__(
        self,
        correlation_id: str,
        expected_checksum: str | None,
        actual_checksum: str | None,
        path: str | None = None,
    ) -> None:
        super().__init__(
            "replayed state diverges from on-disk state",
            correlation_id=correlation_id,
            expected_checksum=expected_checksum,
            actual_checksum=actual_checksum,
            path=path,
        )


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------


class StorageError(PaaError):
    """A storage substrate refused or failed an operation."""

    def __init__(self, message: str, *, substrate: str, **details: Any) -> None:
        super().__init__(message, substrate=substrate, **details)
        self.substrate = substrate


# ---------------------------------------------------------------------------
# Budgets + recursion
# ---------------------------------------------------------------------------


class BudgetExceededError(PaaError):
    """A task exhausted an allocated budget (tokens, wall clock, or nodes)."""

    def __init__(self, budget_kind: str, limit: float, consumed: float, **details: Any) -> None:
        super().__init__(
            f"{budget_kind} budget exhausted",
            budget_kind=budget_kind,
            limit=limit,
            consumed=consumed,
            **details,
        )
        self.budget_kind = budget_kind
        self.limit = limit
        self.consumed = consumed


class RecursionGuardError(PaaError):
    """A delegation would breach the depth ceiling or close a dependency cycle.

    RFC §11 names this ``RecursionGuardException``; renamed to the Python
    ``*Error`` convention.
    """

    def __init__(
        self,
        reason: str,
        *,
        depth: int | None = None,
        ceiling: int | None = None,
        cycle: list[str] | None = None,
    ) -> None:
        # Normalised *before* the base call so the details dict — and with it
        # ``__str__`` and ``to_payload()`` — renders ``cycle=[]``, agreeing
        # with ``.cycle``, instead of a ``None`` that reads as "not applicable"
        # in one rendering and "empty" in another.
        cycle = cycle or []
        super().__init__(reason, depth=depth, ceiling=ceiling, cycle=cycle)
        self.depth = depth
        self.ceiling = ceiling
        self.cycle = cycle


# ---------------------------------------------------------------------------
# Policy + security
# ---------------------------------------------------------------------------


class PolicyViolation(PaaError):
    """The policy agent refused an action."""

    def __init__(
        self,
        rule: str,
        *,
        similarity: float | None = None,
        threshold: float | None = None,
        **details: Any,
    ) -> None:
        super().__init__(
            f"policy rule refused the action: {rule}",
            rule=rule,
            similarity=similarity,
            threshold=threshold,
            **details,
        )
        self.rule = rule


class PermissionDeniedError(PolicyViolation):
    """A required permission is not granted by the active permission mode."""

    def __init__(self, missing: list[str], mode: str) -> None:
        # ``rule`` rides in the details (not just the attribute) so
        # ``to_payload()`` records *which* rule refused, the same way
        # :class:`PolicyViolation` does for its own refusals.
        PaaError.__init__(
            self,
            "required permissions are not granted in the active mode",
            rule="permission_grant",
            missing=missing,
            mode=mode,
        )
        self.rule = "permission_grant"
        self.missing = missing
        self.mode = mode


class SecurityScanError(PolicyViolation):
    """Static analysis found a forbidden construct before execution."""

    def __init__(self, findings: list[dict[str, Any]]) -> None:
        # ``rule`` rides in the details (not just the attribute) so
        # ``to_payload()`` records *which* rule refused, the same way
        # :class:`PolicyViolation` does for its own refusals.
        PaaError.__init__(
            self,
            "static security scan rejected the payload",
            rule="ast_security_scan",
            finding_count=len(findings),
        )
        self.rule = "ast_security_scan"
        self.findings = findings


# ---------------------------------------------------------------------------
# Sandbox
# ---------------------------------------------------------------------------


class SandboxError(PaaError):
    """Sandboxed execution failed."""

    def __init__(self, message: str, *, exit_code: int | None = None, **details: Any) -> None:
        super().__init__(message, exit_code=exit_code, **details)
        self.exit_code = exit_code


class SandboxTimeout(SandboxError):
    """Reserved vocabulary. No runtime path raises this today.

    A wall-clock overrun never surfaces as this exception: the sandbox
    backends report it on ``timed_out`` of the returned
    :class:`~paa.sandbox.base.SandboxResult` (with ``killed_reason`` saying
    why), and the caller decides what an overrun means. The class is kept as
    reserved vocabulary for a future caller that wants the overrun raised
    instead of returned.
    """

    def __init__(self, timeout_seconds: float) -> None:
        super().__init__("sandbox exceeded wall-clock budget", timeout_seconds=timeout_seconds)
        self.timeout_seconds = timeout_seconds


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


class ValidationError(PaaError):
    """Deterministic validation rejected an artifact."""


class SchemaValidationError(ValidationError):
    """A payload did not conform to its declared schema."""

    def __init__(self, schema_name: str, errors: list[dict[str, Any]]) -> None:
        super().__init__(
            "payload failed schema validation",
            schema_name=schema_name,
            error_count=len(errors),
        )
        self.schema_name = schema_name
        self.errors = errors


class SkillContractError(ValidationError):
    """A skill registration failed its contract checks."""


# ---------------------------------------------------------------------------
# Context + memory
# ---------------------------------------------------------------------------


class ContextInsufficientError(PaaError):
    """The gatherer could not fill enough required slots to proceed safely."""

    def __init__(self, density: float, vacant_slots: list[str]) -> None:
        super().__init__(
            "insufficient context density to proceed",
            density=density,
            vacant_slots=vacant_slots,
        )
        self.density = density
        self.vacant_slots = vacant_slots


class ContradictionError(PaaError):
    """Reserved vocabulary. No runtime path raises this today.

    Two facts conflicting above the resolution threshold never surface as
    this exception: the memory layer's contradiction detector
    (:class:`~paa.memory.contradiction.ContradictionDetector`) quarantines
    both records in a :class:`~paa.memory.contradiction.ConflictAssessment`
    and parks the task on ``AWAITING_HUMAN_ATTESTATION`` — per RFC §4.2 the
    runtime never auto-resolves, and the quarantine, not an exception, is how
    the human is asked. The class is kept as reserved vocabulary for a future
    caller that wants the conflict raised instead of quarantined.
    """

    def __init__(self, entity_id: str, predicate: str, conflict_score: float) -> None:
        super().__init__(
            "unresolved fact contradiction requires human attestation",
            entity_id=entity_id,
            predicate=predicate,
            conflict_score=conflict_score,
        )
        self.entity_id = entity_id
        self.predicate = predicate
        self.conflict_score = conflict_score
