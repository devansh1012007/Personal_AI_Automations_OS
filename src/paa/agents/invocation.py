"""Adapter-neutral subagent invocation contract (interop spec §5.2).

The dispatcher decides *whether* and *what* to dispatch; an adapter decides
*how* a selected child actually runs. Everything authority-bearing in this
module is **host-minted**: the orchestrator (and only the orchestrator)
constructs an :class:`InvocationContext` from the persisted mandate, the
winning manifest and the active policy profile. An adapter must never accept
caller-supplied correlation IDs, manifest IDs, authority claims or environment
variables outside this context, and must never widen it.

Adapters implement the :class:`SubagentAdapter` protocol and return a
normalized :class:`InvocationResult` whose outcome vocabulary is deliberately
small: COMPLETED, FAILED, CANCELLED, TIMEOUT and OUTCOME_UNKNOWN. An unknown
external outcome is a real result, not an error path — the caller parks it
(resume policy), it is never silently re-executed.
"""

from __future__ import annotations

import enum
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, Protocol, runtime_checkable

if TYPE_CHECKING:  # pragma: no cover - import for type checking only
    from paa.agents.dispatch import DispatchMandate, EnforcementObligations
    from paa.agents.manifest import SubagentManifest


class AdapterKind(str, enum.Enum):
    """How a selected child is executed.

    INTERNAL wraps the in-process Python ``AgentMessage.run`` path. ACP starts
    a mediated ACP process through :class:`paa.acp.client.AcpClient`. COMMAND
    launches a verified thread/harness binding through the existing sandbox /
    thread boundary — never a free-form shell command from a model or package.
    """

    INTERNAL = "internal"
    ACP = "acp"
    COMMAND = "command"


@dataclass(frozen=True, slots=True)
class InvocationContext:
    """Host-minted, authority-bearing context for one child invocation.

    Built by the orchestrator after the dispatcher admitted the candidate and
    reserved budget/concurrency. The adapter treats every field as read-only
    fact, not as a request: it cannot renegotiate identity, scope, timeout or
    environment. ``env_release`` is exactly the allowlisted, host-filtered
    environment the child may see — the adapter forwards it verbatim or not at
    all, never widens it.

    The two ``granted_*`` fields are additive (they sit at the tail with
    defaults, so every existing construction is unchanged) and carry the
    capability grant the child may actually *exercise*:

    * ``None`` (the default) means no narrowing was applied — the mandate
      above is the whole grant. This is the orchestrator's own path: it
      mints the context from the admitted mandate, and the mandate facts
      stay intact as the §5.4 record.
    * A frozenset means the specialist runtime delivered this context with
      its grant pre-narrowed to the admitted mandate ∩ the package
      declaration's requests (§7.4): the mandate fields remain the record
      of what was admitted, while these sets are the capability/write
      authority the child can exercise. That narrowing is the
      specialist-path guarantee; an adapter executing a specialist start
      reads its grant here, never out of the raw declaration.
    """

    invocation_id: str
    correlation_id: str
    parent_task_id: str
    child_task_id: str
    manifest: SubagentManifest
    mandate: DispatchMandate
    obligations: EnforcementObligations
    adapter_kind: AdapterKind
    task_prompt: str
    timeout_s: int | None
    env_release: Mapping[str, str] = field(default_factory=dict)
    task_context: str = ""
    granted_capabilities: frozenset[str] | None = None
    granted_effects: frozenset[str] | None = None
    thread_id: str | None = None
    acp_session_id: str | None = None


class InvocationOutcome(str, enum.Enum):
    """Normalized terminal states for one child invocation."""

    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"
    OUTCOME_UNKNOWN = "outcome_unknown"


@dataclass(frozen=True, slots=True)
class InvocationUsage:
    """One adapter's typed usage attestation (INV-06 §(a)1 — the C4 root fix).

    The structured complement to ``usage_note``'s free-text rendering: the
    settle consumes this field without parsing a string, and the
    provenance label keeps a reported count, an estimate and an honest
    "no usage attested" from collapsing into one another — the same
    three-way honesty the model seam carries as
    :class:`paa.models.base.TurnUsage`'s count-or-``None``, placed on the
    child seam where no such typing existed.

    Both counts are known-or-unknown independently (``None`` = that side
    was not attested, never a fabricated zero), so the attested *total* is
    known only when both sides are. ``total_tokens`` is the total-only
    vocabulary an in-process child attests — ``AgentResult`` carries a
    single count, not a split — and the same honesty rule governs it: a
    known split wins over a total (a disagreeing pair is a contradiction,
    refused), a total with no split is the attested total, and a total
    under ``unavailable`` is refused exactly like a count under it.
    ``provenance="unavailable"`` is the explicit no-attestation claim and
    leaves all three counts ``None``; constructing one with a count under
    it is refused loudly (a contradiction, not a shape to coerce), and a
    negative or non-integer count — a bool, a float (NaN and infinity
    included), anything the count vocabulary never held — is refused the
    same way: INV-06 §(d)'s malformed-usage rule at the child boundary:
    refused, never folded into a real-looking count.
    """

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    provenance: Literal["reported", "estimated", "unavailable"] = "reported"

    def __post_init__(self) -> None:
        for name in ("prompt_tokens", "completion_tokens", "total_tokens"):
            value = getattr(self, name)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, int):
                # INV-06 §(d)'s malformed-usage rule at the child boundary:
                # a bool masquerades as an int in Python, a float (NaN and
                # infinity included) is a shape the count vocabulary never
                # held, and a string is not a count at all — each is refused
                # loudly, never coerced into a real-looking count. The rule
                # mirrors :meth:`paa.recorder.spend.CostEstimator.record_usage`
                # and the providers' own ``_as_count`` refusals, so one
                # malformed-shape vocabulary governs every usage seam.
                raise ValueError(
                    f"{name} must be a non-negative integer count, got {value!r}"
                )
            if value < 0:
                raise ValueError(
                    f"{name} must be a non-negative count, got {value}"
                )
        if self.provenance == "unavailable" and (
            self.prompt_tokens is not None
            or self.completion_tokens is not None
            or self.total_tokens is not None
        ):
            raise ValueError(
                "usage provenance 'unavailable' attests no counts; got "
                f"prompt_tokens={self.prompt_tokens!r}, "
                f"completion_tokens={self.completion_tokens!r}, "
                f"total_tokens={self.total_tokens!r}"
            )
        if (
            self.total_tokens is not None
            and self.prompt_tokens is not None
            and self.completion_tokens is not None
            and self.total_tokens != self.prompt_tokens + self.completion_tokens
        ):
            # A split that says 5 and a total that says 7 is two attestations
            # of one fact disagreeing — the same contradiction INV-06 §(d)
            # refuses elsewhere, never a shape to average or pick a side of.
            raise ValueError(
                "total_tokens disagrees with the attested split: "
                f"{self.total_tokens} vs {self.prompt_tokens} + "
                f"{self.completion_tokens}"
            )

    @property
    def tokens_consumed(self) -> int | None:
        """The attested total — the split's sum when both sides are known,
        else the directly attested total; unknown when neither is."""
        if self.prompt_tokens is not None and self.completion_tokens is not None:
            return self.prompt_tokens + self.completion_tokens
        return self.total_tokens


@dataclass(frozen=True, slots=True)
class InvocationResult:
    """Normalized result of one child invocation.

    ``evidence_tier_achieved`` is what the adapter can *honestly* attest under
    ADR-0060 — it may be lower than the manifest's declared cap, never higher.
    ``bypass_paths`` repeats the manifest's declared bypasses plus anything the
    adapter observed itself. Digests are hex sha256 over the adapter's own
    artifacts (result text, transcript, worktree state) or ``None`` when the
    adapter genuinely cannot attest that artifact — ``None`` is honest-absent,
    never a placeholder for unknown.

    ``child_error`` is the structured error payload the child *itself*
    reported, carried verbatim when the adapter can (an in-process child's
    own failure record, so a refusal keeps its identity through a chain of
    delegations); an external child has no structured error to carry — its
    fate rides ``outcome``/``exit_state``/``detail`` — so external adapters
    leave it ``None``.

    ``record_run_dir`` / ``record_bundle_digest`` (additive, C5) are the
    recorder-mediated run's evidence: the run directory the flight record
    and observe bundle live in, and the sha256 over the observe bundle's
    bytes. Present only when the adapter executed the child through the
    live :class:`~paa.sandbox.base.SandboxSession` under the recorder
    (ADR-0060's T3); every other run leaves both honest-absent ``None``.

    ``usage`` (additive, C4) is the typed attestation the settle consumes
    (INV-06 §(a)1): present only when the adapter attested usage — the
    internal adapter fills a total or the explicit ``unavailable`` claim
    for the legacy zero, and the ACP and command adapters attest the
    explicit ``unavailable`` claim on every exit path (T-307: their wires
    carry no usage vocabulary — the ACP protocol and a vendor CLI's argv
    define none — so the claim is "no usage attested", never an invented
    count) — and ``None`` is the no-attestation case, never a zero.
    ``usage_note`` stays the legacy journal rendering the terminal rows
    carry; an adapter that adopts the structured field keeps its note
    derived from the same child facts, so the journal keeps its shape
    while the settle stops parsing strings.
    """

    outcome: InvocationOutcome
    evidence_tier_achieved: str
    result_digest: str | None = None
    result_text: str = ""
    transcript_digest: str | None = None
    worktree_before_digest: str | None = None
    worktree_after_digest: str | None = None
    bypass_paths: frozenset[str] = field(default_factory=frozenset)
    exit_state: str | None = None
    usage_note: str | None = None
    started_at: float | None = None
    ended_at: float | None = None
    detail: str = ""
    child_error: dict[str, Any] | None = None
    record_run_dir: str | None = None
    record_bundle_digest: str | None = None
    usage: InvocationUsage | None = None
    acp_session_id: str | None = None


@runtime_checkable
class SubagentAdapter(Protocol):
    """Execute one host-minted child invocation and normalize its outcome.

    Implementations must be awaitable exactly once per context, must observe
    ``ctx.timeout_s`` themselves (the host cannot reach into a foreign process
    tree), must kill/reap the child on timeout or cancellation, and must leave
    a coherent journal behind via the ledger events the orchestrator emits.
    """

    async def invoke(self, ctx: InvocationContext) -> InvocationResult:
        """Run the child described by ``ctx`` and return its normalized result."""
        ...
