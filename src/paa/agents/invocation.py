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
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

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


class InvocationOutcome(str, enum.Enum):
    """Normalized terminal states for one child invocation."""

    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"
    OUTCOME_UNKNOWN = "outcome_unknown"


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
