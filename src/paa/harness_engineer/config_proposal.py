"""The harness engineer's config-only proposal path (ADR-0062 v1).

The improve-gate shape (:mod:`paa.improve.pipeline`:
propose → validate → human gate → apply) over **the one versioned config
document** — no code scope, no repository writes, no model anywhere in
the gate. ADR-0062's decision: the harness engineer customises the
runtime through config alone (subagent manifests, routing rules,
schedules, notification policy, prompts, skills), every change is a
reviewable diff to one JSON document, and the deny list — the ledger,
the sandbox, policy and permission code, mandate handling, the
protected-path list, credential handling, CI, and this role's own scope
definition — is unwritable by any agent, including this one.

INVARIANTS (the lines this module holds at all costs):

1. **Config scope only.** A proposal's top-level delta keys come from
   :data:`ALLOWED_CONFIG_KEYS` alone; anything else is
   ``SCOPE_NOT_CONFIG``. The code scope of ADR-0062 is not enabled and
   this module has no door to it.
2. **The deny list is unwritable — even in values.** The scan walks every
   string in the proposal (keys and values, at any depth) for the
   :data:`DENY_LIST` named strings; a mention anywhere is a
   ``PROTECTED_SCOPE_TOUCH`` refusal. Paths match as substrings (a value
   mentioning ``src/paa/ledger/`` is refused wherever it hides); the
   short vocabulary words match as whole tokens with bare
   plural/singular forms, so ``notification_policy`` passes and a
   ``ci``/``credentials``/``mandate`` token does not.
3. **No gate is ever model-decided.** The only approval that exists binds
   — per ADR-0061's rule — to the sha256 of the exact proposal: the
   approver names the digest they saw, and :func:`apply` executes only
   behind an approval whose digest equals the proposal in hand. A digest
   mismatch (``APPROVAL_DIGEST_MISMATCH``) and a free-text "yes" approve
   nothing.
4. **The module never journals and never writes.** No ledger import, no
   journal parameter, no filesystem effect: :func:`apply` *produces* the
   merged document as the new version and returns the ``(old, new)``
   version pair with it — writing the config file and journalling the
   result are the caller's single journalled operation.
5. **One versioned document.** The config file is one JSON document
   carrying a top-level integer ``version``; :func:`apply` merges the
   delta over the current document, bumps the version by exactly one,
   and preserves every non-delta key untouched.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Final

from paa.core.errors import PaaError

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

# ---------------------------------------------------------------------------
# Scope constants (ADR-0062, decision 1 and 2)
# ---------------------------------------------------------------------------

#: The config keys the harness engineer may propose — ADR-0062's config
#: scope, enumerated. Anything outside this set is out of scope by
#: definition, whatever its value says.
ALLOWED_CONFIG_KEYS: Final[frozenset[str]] = frozenset(
    {
        "subagent_manifests",
        "routing_rules",
        "schedules",
        "notification_policy",
        "prompts",
        "skills",
    }
)

#: ADR-0062's deny list: the code paths no agent may write, named as the
#: strings a proposal must never carry — in a key, a value, any depth.
DENY_LIST: Final[frozenset[str]] = frozenset(
    {
        "src/paa/ledger/",
        "src/paa/sandbox/",
        "src/paa/agents/policy.py",
        "src/paa/coder/permissions.py",
        "mandate",
        "policy-profile",
        "protected-paths",
        "credentials",
        "ci",
        "self-scope",
    }
)

#: Path-shaped and hyphenated entries match as casefolded substrings —
#: ``src/paa/ledger/`` is refused wherever it hides in a value.
_SUBSTRING_ENTRIES: Final[frozenset[str]] = frozenset(
    entry for entry in DENY_LIST if "/" in entry or "-" in entry
)

#: Plain word entries match as whole casefolded tokens (with bare
#: plural/singular tolerance) — ``notification_policy`` contains neither a
#: ``ci`` token nor a ``policy-profile`` substring, and passes.
_TOKEN_ENTRIES: Final[frozenset[str]] = frozenset(
    entry for entry in DENY_LIST if "/" not in entry and "-" not in entry
)

_TOKEN_RE: Final[re.Pattern[str]] = re.compile(r"[a-z0-9_]+")

#: The proposal artifact's identity tag.
CONFIG_PROPOSAL_SCHEMA: Final[str] = "paa-harness-config-proposal/1"

#: The one decision that opens apply's door — the improve gate's own word.
DECISION_APPROVED: Final[str] = "approved"

#: Size bounds (deterministic, over the canonical JSON of the delta): a
#: config change is a reviewable diff, not a document move.
DEFAULT_MAX_DELTA_BYTES: Final[int] = 65_536
DEFAULT_MAX_DEPTH: Final[int] = 12

# ---------------------------------------------------------------------------
# Refusal vocabulary
# ---------------------------------------------------------------------------

SCOPE_NOT_CONFIG: Final[str] = "SCOPE_NOT_CONFIG"
PROTECTED_SCOPE_TOUCH: Final[str] = "PROTECTED_SCOPE_TOUCH"
PROPOSAL_NOT_SERIALIZABLE: Final[str] = "PROPOSAL_NOT_SERIALIZABLE"
PROPOSAL_TOO_LARGE: Final[str] = "PROPOSAL_TOO_LARGE"
PROPOSAL_EMPTY: Final[str] = "PROPOSAL_EMPTY"
PROPOSAL_NOT_MAPPING: Final[str] = "PROPOSAL_NOT_MAPPING"
SUMMARY_REQUIRED: Final[str] = "SUMMARY_REQUIRED"
APPROVAL_MISSING: Final[str] = "APPROVAL_MISSING"
APPROVAL_NOT_APPROVED: Final[str] = "APPROVAL_NOT_APPROVED"
APPROVAL_DIGEST_MISMATCH: Final[str] = "APPROVAL_DIGEST_MISMATCH"
APPROVER_IDENTITY_MISSING: Final[str] = "APPROVER_IDENTITY_MISSING"
UNVALIDATED: Final[str] = "UNVALIDATED"
VALIDATION_NOT_PASSED: Final[str] = "VALIDATION_NOT_PASSED"
VALIDATION_FAILED: Final[str] = "VALIDATION_FAILED"
CONFIG_DOCUMENT_INVALID: Final[str] = "CONFIG_DOCUMENT_INVALID"

#: The machine-readable refusal vocabulary of this module.
REFUSAL_VOCABULARY: Final[frozenset[str]] = frozenset(
    {
        SCOPE_NOT_CONFIG,
        PROTECTED_SCOPE_TOUCH,
        PROPOSAL_NOT_SERIALIZABLE,
        PROPOSAL_TOO_LARGE,
        PROPOSAL_EMPTY,
        PROPOSAL_NOT_MAPPING,
        SUMMARY_REQUIRED,
        APPROVAL_MISSING,
        APPROVAL_NOT_APPROVED,
        APPROVAL_DIGEST_MISMATCH,
        APPROVER_IDENTITY_MISSING,
        UNVALIDATED,
        VALIDATION_NOT_PASSED,
        VALIDATION_FAILED,
        CONFIG_DOCUMENT_INVALID,
    }
)


class ConfigProposalError(PaaError):
    """The config-only proposal path refused an operation.

    ``details["reason"]`` is one of :data:`REFUSAL_VOCABULARY`; every other
    detail is JSON-serialisable and bounded — refusals name scope hits and
    digests, never the proposal's content.
    """


# ---------------------------------------------------------------------------
# The proposal artifact
# ---------------------------------------------------------------------------


def _canonical(payload: Any) -> str:
    """Deterministic JSON for hashing (sorted keys, compact, non-ASCII kept)."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


@dataclass(frozen=True, slots=True)
class ConfigProposal:
    """A proposed config delta — described, digested, never applied here.

    ``delta`` is the caller's proposed change restricted to
    :data:`ALLOWED_CONFIG_KEYS` (propose enforces the restriction;
    :func:`validate` re-checks it, so a hand-built proposal cannot sneak
    past). ``sha256()`` over the canonical JSON of the whole artifact —
    delta, summary, validations included — is the identity the human gate
    binds to, exactly the merge gate's rule: the thing validated is the
    thing approved is the thing applied.
    """

    delta: Mapping[str, Any]
    summary: str
    validations: tuple[dict[str, Any], ...] = ()

    def to_json(self) -> dict[str, Any]:
        """The artifact's canonical form — exactly the fields the digest commits to."""
        return {
            "schema": CONFIG_PROPOSAL_SCHEMA,
            "delta": dict(self.delta),
            "summary": self.summary,
            "validations": [dict(record) for record in self.validations],
        }

    def sha256(self) -> str:
        """The proposal's content address — what an approval binds to."""
        try:
            canonical = _canonical(self.to_json())
        except (TypeError, ValueError) as exc:
            raise ConfigProposalError(
                "the proposal delta is not JSON-serialisable",
                reason=PROPOSAL_NOT_SERIALIZABLE,
                error=type(exc).__name__,
            ) from exc
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def changed_keys(self) -> tuple[str, ...]:
        """The delta's top-level keys, sorted — the diff's headline."""
        return tuple(sorted(str(key) for key in self.delta))

    def with_validations(self, results: tuple[dict[str, Any], ...]) -> ConfigProposal:
        """The same proposal carrying its validation evidence — a new digest."""
        return replace(self, validations=tuple(results))

    def to_record(self) -> dict[str, Any]:
        """The journal-ready record: digest, headline, evidence — not the delta.

        The delta lives in the reviewable artifact the digest names; a
        journal payload carries the digest and the changed keys, and the
        merged document lands in the config file the caller writes.
        """
        return {
            "schema": CONFIG_PROPOSAL_SCHEMA,
            "proposal_sha256": self.sha256(),
            "summary": self.summary,
            "changed_keys": list(self.changed_keys()),
            "validations": [dict(record) for record in self.validations],
        }


# ---------------------------------------------------------------------------
# The deny-list scan
# ---------------------------------------------------------------------------


def _token_hits(folded: str) -> list[str]:
    """The plain-word deny entries hit as whole tokens (plural/singular)."""
    tokens = set(_TOKEN_RE.findall(folded))
    hits: list[str] = []
    for entry in sorted(_TOKEN_ENTRIES):
        if entry in tokens or entry + "s" in tokens or (
            entry.endswith("s") and entry[:-1] in tokens
        ):
            hits.append(entry)
    return hits


def _iter_strings(node: Any, path: str = "") -> Iterator[tuple[str, str]]:
    """Every string in the delta with its dotted path (keys and values)."""
    if isinstance(node, str):
        yield path, node
    elif isinstance(node, Mapping):
        for key, value in node.items():
            key_text = str(key)
            child = f"{path}.{key_text}" if path else key_text
            yield child, key_text
            yield from _iter_strings(value, child)
    elif isinstance(node, (list, tuple)):
        for index, item in enumerate(node):
            yield from _iter_strings(item, f"{path}[{index}]")


def _depth_of(node: Any) -> int:
    if isinstance(node, Mapping):
        inner = [_depth_of(value) for value in node.values()]
        return 1 + (max(inner) if inner else 0)
    if isinstance(node, (list, tuple)):
        inner = [_depth_of(item) for item in node]
        return 1 + (max(inner) if inner else 0)
    return 1


def _deny_hits(text: str) -> list[str]:
    folded = text.casefold()
    hits = [entry for entry in sorted(_SUBSTRING_ENTRIES) if entry in folded]
    hits.extend(_token_hits(folded))
    return hits


def _scan_protected_scope(delta: Mapping[str, Any]) -> None:
    """Refuse the first deny-list mention, wherever in the delta it hides."""
    for path, text in _iter_strings(delta):
        hits = _deny_hits(text)
        if hits:
            raise ConfigProposalError(
                "the proposal touches the ADR-0062 deny list — the named "
                "scope is unwritable by any agent, including this one, in "
                "keys and in values alike",
                reason=PROTECTED_SCOPE_TOUCH,
                where=path[:200],
                deny_entries=sorted(set(hits)),
            )


# ---------------------------------------------------------------------------
# Stage 1 — propose
# ---------------------------------------------------------------------------


def _require_allowlist(delta: Mapping[str, Any]) -> None:
    foreign = sorted(str(key) for key in delta if key not in ALLOWED_CONFIG_KEYS)
    if foreign:
        raise ConfigProposalError(
            "the proposal reaches outside the config scope — ADR-0062 v1 "
            "enables config only",
            reason=SCOPE_NOT_CONFIG,
            keys=foreign[:20],
            allowed=sorted(ALLOWED_CONFIG_KEYS),
        )


def propose(delta: Mapping[str, Any], *, summary: str) -> ConfigProposal:
    """Synthesise the config proposal. **Nothing is applied here.**

    The delta is deep-copied (a proposal is never mutated after the fact
    through the caller's object), the summary is required (a change
    without a stated why is not reviewable), and the allowlist is enforced
    at the entry point: keys outside :data:`ALLOWED_CONFIG_KEYS` refuse
    with ``SCOPE_NOT_CONFIG`` immediately. Full structural validation
    (serialisability, the deny list, size) is :func:`validate`'s job —
    the gate order is propose → validate → approve → apply.
    """
    if not isinstance(delta, Mapping):
        raise ConfigProposalError(
            "the proposal delta must be a mapping of config key to value",
            reason=PROPOSAL_NOT_MAPPING,
            received=type(delta).__name__,
        )
    if not delta:
        raise ConfigProposalError(
            "an empty delta proposes nothing — a no-op change is not a "
            "reviewable diff",
            reason=PROPOSAL_EMPTY,
        )
    if not summary.strip():
        raise ConfigProposalError(
            "a config proposal needs a non-empty summary",
            reason=SUMMARY_REQUIRED,
        )
    _require_allowlist(delta)
    return ConfigProposal(delta=copy.deepcopy(dict(delta)), summary=summary.strip())


# ---------------------------------------------------------------------------
# Stage 2 — validate
# ---------------------------------------------------------------------------


def _require_document(current_config: Mapping[str, Any]) -> int:
    """The current document must be the one versioned JSON doc apply merges into.

    Returns its version. Refusals (``CONFIG_DOCUMENT_INVALID``): not a
    mapping, not JSON-serialisable, or carrying no non-negative integer
    ``version`` — an unversioned document has no "old" for the version
    pair, so the path refuses rather than guessing one.
    """
    if not isinstance(current_config, Mapping):
        raise ConfigProposalError(
            "the current config must be the versioned JSON document as a mapping",
            reason=CONFIG_DOCUMENT_INVALID,
            received=type(current_config).__name__,
        )
    try:
        _canonical(current_config)
    except (TypeError, ValueError) as exc:
        raise ConfigProposalError(
            "the current config document is not JSON-serialisable",
            reason=CONFIG_DOCUMENT_INVALID,
            error=type(exc).__name__,
        ) from exc
    version = current_config.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 0:
        raise ConfigProposalError(
            "the config document carries no integer version — one versioned "
            "document, versioned by the caller's last apply",
            reason=CONFIG_DOCUMENT_INVALID,
            version=version if isinstance(version, (str, int, float, bool)) else None,
        )
    return version


def validate(proposal: ConfigProposal, current_config: Mapping[str, Any]) -> ConfigProposal:
    """Run the deterministic structural checks; return the proposal with evidence.

    Checks, in order (each refusal names its reason and raises):

    1. **current-config** — the document being merged into is a
       JSON-serialisable mapping carrying an integer ``version``
       (``CONFIG_DOCUMENT_INVALID``);
    2. **config-key-allowlist** — every top-level delta key is in
       :data:`ALLOWED_CONFIG_KEYS` (``SCOPE_NOT_CONFIG``);
    3. **json-serializable** — the delta serialises (``PROPOSAL_NOT_SERIALIZABLE``);
    4. **protected-scope** — no :data:`DENY_LIST` named string appears in
       any key or value at any depth (``PROTECTED_SCOPE_TOUCH``);
    5. **size-guard** — canonical delta bytes and nesting depth are
       bounded (``PROPOSAL_TOO_LARGE``).

    A proposal that survives carries its passing evidence — the digest a
    reviewer reads is the digest :func:`approve` binds to.
    """
    version = _require_document(current_config)

    if not isinstance(proposal.delta, Mapping):
        raise ConfigProposalError(
            "the proposal delta must be a mapping of config key to value",
            reason=PROPOSAL_NOT_MAPPING,
            received=type(proposal.delta).__name__,
        )
    _require_allowlist(proposal.delta)

    try:
        canonical = _canonical(proposal.delta)
    except (TypeError, ValueError) as exc:
        raise ConfigProposalError(
            "the proposal delta is not JSON-serialisable",
            reason=PROPOSAL_NOT_SERIALIZABLE,
            error=type(exc).__name__,
        ) from exc

    _scan_protected_scope(proposal.delta)

    delta_bytes = len(canonical.encode("utf-8"))
    depth = _depth_of(proposal.delta)
    if delta_bytes > DEFAULT_MAX_DELTA_BYTES or depth > DEFAULT_MAX_DEPTH:
        raise ConfigProposalError(
            "the proposal is beyond the size bounds — a config change is a "
            "reviewable diff, not a document move",
            reason=PROPOSAL_TOO_LARGE,
            delta_bytes=delta_bytes,
            max_delta_bytes=DEFAULT_MAX_DELTA_BYTES,
            depth=depth,
            max_depth=DEFAULT_MAX_DEPTH,
        )

    records: tuple[dict[str, Any], ...] = (
        {
            "name": "current-config",
            "passed": True,
            "detail": f"versioned document at version {version}",
        },
        {
            "name": "config-key-allowlist",
            "passed": True,
            "detail": f"{len(proposal.delta)} key(s) within the allowlist",
        },
        {"name": "json-serializable", "passed": True, "detail": f"{delta_bytes} bytes"},
        {
            "name": "protected-scope",
            "passed": True,
            "detail": "no deny-list named string in any key or value",
        },
        {
            "name": "size-guard",
            "passed": True,
            "detail": f"{delta_bytes}/{DEFAULT_MAX_DELTA_BYTES} bytes, "
            f"depth {depth}/{DEFAULT_MAX_DEPTH}",
        },
    )
    return proposal.with_validations(records)


# ---------------------------------------------------------------------------
# Stage 3 — the human gate
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ApprovalDecision:
    """The human's decision as handed to :func:`approve`.

    ``digest`` is the binding: the approver asserts the sha256 of the
    exact proposal they read, never free text. ``decision`` other than
    :data:`DECISION_APPROVED` refuses — a refusal is recorded by the
    caller, and nothing is applied behind it.
    """

    approver_id: str
    digest: str
    approver_kind: str = "human"
    note: str = ""
    decision: str = DECISION_APPROVED


@dataclass(frozen=True, slots=True)
class ConfigApproval:
    """The gate's recorded decision: who approved, exactly what, when."""

    decision: str
    approver_kind: str
    approver_id: str
    proposal_sha256: str
    note: str
    recorded_at: str

    def to_record(self) -> dict[str, Any]:
        """The journal-ready decision record."""
        return {
            "decision": self.decision,
            "approver_kind": self.approver_kind,
            "approver_id": self.approver_id,
            "proposal_sha256": self.proposal_sha256,
            "note": self.note,
            "recorded_at": self.recorded_at,
        }


def _failed_checks(proposal: ConfigProposal) -> list[str]:
    return [str(record.get("name")) for record in proposal.validations if not record.get("passed")]


def approve(proposal: ConfigProposal, decision: ApprovalDecision) -> ConfigApproval:
    """The human gate: bind the decision to the digest they read.

    Gate order, enforced: the decision must be an approval
    (``APPROVAL_NOT_APPROVED``), carry a non-empty approver identity
    (``APPROVER_IDENTITY_MISSING``), bind to *this* proposal's sha256
    (``APPROVAL_DIGEST_MISMATCH`` — expected and received both named, so
    the mismatch is a fact on the record rather than a silent pivot), and
    the proposal must be validated and passing (``UNVALIDATED`` /
    ``VALIDATION_NOT_PASSED``).

    Synchronous on purpose: no effect happens here, so there is nothing
    to await — the decision is a pure record the caller journals.
    """
    if decision.decision != DECISION_APPROVED:
        raise ConfigProposalError(
            f"the carried decision is {decision.decision!r}, not an approval; "
            "refusals are recorded, never applied behind",
            reason=APPROVAL_NOT_APPROVED,
            received=decision.decision,
        )
    if not decision.approver_kind.strip() or not decision.approver_id.strip():
        raise ConfigProposalError(
            "an approval needs a non-empty approver kind and id; an "
            "anonymous approval is an absent one",
            reason=APPROVER_IDENTITY_MISSING,
        )
    digest = proposal.sha256()
    if decision.digest != digest:
        raise ConfigProposalError(
            "the approval digest does not match the proposal in hand — "
            "approval binds to the sha256 of the exact proposal, never "
            "free text",
            reason=APPROVAL_DIGEST_MISMATCH,
            expected=digest,
            received=decision.digest,
        )
    if not proposal.validations:
        raise ConfigProposalError(
            "the proposal has never been validated — the gate order is "
            "propose → validate → approve → apply",
            reason=UNVALIDATED,
            proposal_sha256=digest,
        )
    failed = _failed_checks(proposal)
    if failed:
        raise ConfigProposalError(
            "validation failed — the gate records refusals, not overrides; "
            "fix the proposal and re-propose",
            reason=VALIDATION_NOT_PASSED,
            failed=failed,
            proposal_sha256=digest,
        )
    return ConfigApproval(
        decision=DECISION_APPROVED,
        approver_kind=decision.approver_kind,
        approver_id=decision.approver_id,
        proposal_sha256=digest,
        note=decision.note[:200],
        recorded_at=_now_iso(),
    )


# ---------------------------------------------------------------------------
# Stage 4 — apply (the one merge, produced here; written and journalled by
# the caller)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ApplyResult:
    """What one applied config change hands its caller.

    ``versions`` is the ``(old, new)`` version pair — the thing the caller
    journals. ``document`` is the merged document *as the new version*:
    the caller's single effect is writing it to the config file and
    journalling this record. This module never writes and never journals
    (invariant 4).
    """

    versions: tuple[int, int]
    document: dict[str, Any]
    proposal_sha256: str
    approval: dict[str, Any]
    changed_keys: tuple[str, ...]


def apply(
    proposal: ConfigProposal,
    approval: ConfigApproval | None,
    current_config: Mapping[str, Any],
) -> ApplyResult:
    """Merge the approved delta into the document, or refuse with nothing done.

    Guards, all before any effect: an approval must exist
    (``APPROVAL_MISSING``), be an approval (``APPROVAL_NOT_APPROVED``),
    bind to this proposal's digest (``APPROVAL_DIGEST_MISMATCH``), and the
    proposal must carry passing validations (``UNVALIDATED`` /
    ``VALIDATION_FAILED``). Then the document is re-verified
    (``CONFIG_DOCUMENT_INVALID``) — an approval bound to a digest approves
    *that* delta, and a document without its version re-opens the question
    instead of guessing one.

    The merge is exactly one version bump: delta keys replace their values,
    every other document key is preserved, ``version`` increments by one
    (a delta can never clobber it — ``version`` is not in the allowlist).
    """
    if approval is None:
        raise ConfigProposalError(
            "the config path requires the recorded human approval; none was "
            "carried — this is a gated door, not a conveyor",
            reason=APPROVAL_MISSING,
        )
    if approval.decision != DECISION_APPROVED:
        raise ConfigProposalError(
            f"the carried decision is {approval.decision!r}, not an approval; "
            "apply refuses to land a change the gate refused",
            reason=APPROVAL_NOT_APPROVED,
        )
    digest = proposal.sha256()
    if approval.proposal_sha256 != digest:
        raise ConfigProposalError(
            "the carried approval binds a different proposal digest than "
            "the proposal in hand — apply refuses; re-approve the artifact "
            "you actually read",
            reason=APPROVAL_DIGEST_MISMATCH,
            expected=digest,
            received=approval.proposal_sha256,
        )
    if not proposal.validations:
        raise ConfigProposalError(
            "the proposal was never validated — apply refuses an unvalidated "
            "change even behind an approval",
            reason=UNVALIDATED,
            proposal_sha256=digest,
        )
    failed = _failed_checks(proposal)
    if failed:
        raise ConfigProposalError(
            "validation failed — apply refuses to land behind a failed gate",
            reason=VALIDATION_FAILED,
            failed=failed,
            proposal_sha256=digest,
        )

    old_version = _require_document(current_config)
    merged = {**current_config, **proposal.delta, "version": old_version + 1}
    return ApplyResult(
        versions=(old_version, old_version + 1),
        document=merged,
        proposal_sha256=digest,
        approval=approval.to_record(),
        changed_keys=proposal.changed_keys(),
    )
