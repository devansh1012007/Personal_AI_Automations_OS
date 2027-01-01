"""Request/response models for the ingestion API.

Kept separate from the app so they can be imported and validated without pulling
in FastAPI — the app module imports FastAPI lazily, but these pydantic models are
plain and testable on a minimal install.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from paa.core.types import ComplexityModality

__all__ = [
    "ApproverAsserted",
    "BatchReportView",
    "FactView",
    "GateRequest",
    "HealthResponse",
    "LedgerEventView",
    "MandateRequestBody",
    "SignalRequest",
    "SignalResponse",
    "SignalView",
    "TaskRequestBody",
    "TaskStatusResponse",
    "TaskSubmitResponse",
]


class MandateRequestBody(BaseModel):
    """An explicitly asserted mandate for a task submission (N2.4).

    The client asserts *who requested the work* and *on what basis*; it
    does **not** supply the effective policy version. The server stamps
    the effective policy (SHA-256 of the canonical policy) itself, so a
    client cannot forge which policy granted the authority. The requester
    is asserted — recorded, never authenticated — which the mandate
    payload records with the same honesty (`identity_assurance` stays
    ``"asserted"``).

    ``tool_call_limit`` and ``cost_ceiling_usd`` (P2-4) carry the run's
    quotas into the mandate's scope: a non-negative integer / a finite
    non-negative price, or ``None`` for unbounded — the same vocabulary
    :class:`paa.ledger.mandate.Scope` validates at construction, so the
    API edge cannot mint a mandate the ledger would refuse.
    """

    kind: str = Field(min_length=1)
    id: str = Field(min_length=1)
    basis: Literal["explicit", "inferred", "implicit"] = "explicit"
    workspace: str | None = None
    budget: int | None = Field(default=None, ge=0)
    tool_call_limit: int | None = Field(default=None, ge=0)
    cost_ceiling_usd: float | None = Field(default=None, ge=0)


class TaskRequestBody(BaseModel):
    """Submit a task."""

    goal: str = Field(min_length=1)
    modality: ComplexityModality | None = None
    required_slots: list[str] | None = None
    workspace_path: str | None = None
    target_agent: str | None = None
    mandate: MandateRequestBody | None = None
    run: bool = Field(
        default=False,
        description="Run to completion synchronously. When false, the task is "
        "recorded and queued for the daemon to execute.",
    )
    pending_approval: bool = Field(
        default=False,
        description="Park the task on the human gate instead of queueing it: no "
        "queue message is minted, an ambient daemon cannot claim it, and only "
        "POST /tasks/{id}/gate releases it. Cannot be combined with run=true (422).",
    )


class TaskSubmitResponse(BaseModel):
    correlation_id: str
    phase: str
    queued: bool


class TaskStatusResponse(BaseModel):
    correlation_id: str
    phase: str
    modality: str
    plan_steps: int
    completed_steps: list[int]
    current_step_index: int
    attempts: int
    tokens_consumed: int
    awaiting_reason: str | None = None
    policy_reason: str | None = None
    errors: list[dict[str, Any]] = Field(default_factory=list)
    is_terminal: bool


class ApproverAsserted(BaseModel):
    """Who the caller says is deciding. Recorded, not authenticated."""

    kind: str = Field(min_length=1, max_length=64, pattern=r"\S")
    id: str = Field(min_length=1, max_length=256, pattern=r"\S")


class TaskSummaryView(BaseModel):
    correlation_id: str
    phase: str
    goal: str
    requester: str | None = None


class OpenGateView(BaseModel):
    correlation_id: str
    role: str
    question: str
    asked_at: datetime
    age_seconds: float


class GateRequest(BaseModel):
    """Clear a task parked on AWAITING_HUMAN_ATTESTATION."""

    approved: bool
    note: str | None = None
    approver: ApproverAsserted


class SignalRequest(BaseModel):
    """Ingest a raw signal into the cold lake (the RFC ingestion edge)."""

    channel: str = Field(min_length=1)
    payload: dict[str, Any] | list[Any] | str
    external_id: str | None = None


class SignalResponse(BaseModel):
    signal_id: str
    channel: str
    duplicate: bool


class FactView(BaseModel):
    """A queryable hot-serving fact, for the /memory/facts and /memory/search edges."""

    id: str
    entity_id: str
    predicate: str
    object_value: str
    confidence: float
    domain: str
    source_signal_id: str | None = None


class SignalView(BaseModel):
    """One cold-lake signal, for the /memory/signals edge."""

    id: str
    channel: str
    external_id: str | None = None
    sync_status: str
    received_at: str
    processed_at: str | None = None
    error_detail: str | None = None


class BatchReportView(BaseModel):
    """One MemoryCreator.run_batch pass, for the /memory/drain edge."""

    claimed: int
    processed: int
    ignored: int
    malformed: int
    quarantined: int
    errors: int
    facts_written: int


class LedgerEventView(BaseModel):
    """One event in a lineage, for the explainability endpoint."""

    sequence_id: int | None
    state_version: int | None
    event_type: str
    agent_role: str | None
    recorded_at: str
    payload: dict[str, Any]


class HealthResponse(BaseModel):
    status: str
    version: str
    backends: dict[str, str | None]
    open_tasks: int
    # PLAN:integration-fix:P006 — additive mirror of the five TUI panel
    # fields (same names, same builder). Old keys above are unchanged; a
    # field is null when its source has no data or failed in isolation.
    attention_top: Any | None = None
    memory_browser_counts: Any | None = None
    decision_tracker: Any | None = None
    autonomy_state: Any | None = None
    agent_monitor: Any | None = None


class HandoffRecordView(BaseModel):
    """One recorded delegation dispatch, harness swap, or human gate handoff (#383)."""

    kind: str
    sequence_id: int | None = None
    recorded_at: str
    from_role: str | None = None
    to_role: str | None = None
    target_id: str | None = None
    detail: str | None = None


class TaskHierarchyNodeView(BaseModel):
    """One node in the projected parent/child task hierarchy (#383)."""

    node_id: str
    parent_id: str | None = None
    node_kind: str
    role: str
    status: str
    is_active: bool
    is_blocked: bool
    blocked_reason: str | None = None
    manifest_id: str | None = None
    harness_kind: str | None = None
    adapter_kind: str | None = None
    mediation_mode: str | None = None
    evidence_tier: str | None = None
    invocation_id: str | None = None
    started_at: str | None = None
    ended_at: str | None = None
    detail: str | None = None
    children: list[TaskHierarchyNodeView] = Field(default_factory=list)


TaskHierarchyNodeView.model_rebuild()


class TaskHierarchyResponse(BaseModel):
    """Parent/child task graph projected from delegation and thread ledger events (#383)."""

    correlation_id: str
    root: TaskHierarchyNodeView
    nodes: list[TaskHierarchyNodeView]
    handoffs: list[HandoffRecordView]
    active_node_ids: list[str]
    blocked_node_ids: list[str]
    child_count: int
    segment_count: int
    role_summary: dict[str, int]
    role_filter: str | None = None
    matched_node_ids: list[str] | None = None


__all__ += [
    "HandoffRecordView",
    "TaskHierarchyNodeView",
    "TaskHierarchyResponse",
]


class InboxItemView(BaseModel):
    """One centralized task-inbox row projected from the ledger (#382)."""

    correlation_id: str
    goal: str
    status: str
    active_role: str
    owner_role: str
    next_action: str
    blockers: list[str]
    open_questions: list[str]
    todos: list[str]
    is_terminal: bool
    updated_at: str


class InboxListResponse(BaseModel):
    """Centralized task inbox listing (#382)."""

    items: list[InboxItemView]
    total: int


class InboxRouteRequest(BaseModel):
    """Operator question, todo, or status request to route (#382)."""

    message: str = Field(min_length=1)
    role: str | None = None


class RouteDecisionView(BaseModel):
    """Deterministic routing decision for an operator message (#382)."""

    correlation_id: str
    target_role: str
    intent: str
    rationale: str


class InboxRouteResponse(BaseModel):
    """Result of routing an operator message against a task inbox item (#382)."""

    item: InboxItemView
    decision: RouteDecisionView


class InboxSwitchRequest(BaseModel):
    """Explicit agent-role switch handoff request (#382)."""

    to_role: str = Field(min_length=1)
    reason: str | None = None


__all__ += [
    "InboxItemView",
    "InboxListResponse",
    "InboxRouteRequest",
    "InboxRouteResponse",
    "InboxSwitchRequest",
    "RouteDecisionView",
]


class ThreadSwapRequest(BaseModel):
    """Swap a thread's default harness (#306).

    ``reason`` is the caller's stated why, recorded on the swap row and never
    consulted to decide anything: the route is an explicit, logged verb, and
    a row that says *what* hand took over without *why* answers only half the
    question ``paa thread show`` exists for.
    """

    to_harness: str = Field(min_length=1, max_length=100)
    reason: str | None = Field(default=None, max_length=500)


class ThreadSwapResponse(BaseModel):
    """Result of swapping a thread's default harness."""

    thread_id: str
    from_harness: str
    to_harness: str


class TaskMessageRequest(BaseModel):
    """Record a steering message on a task's lineage for its planner or executor (#306).

    The message is journalled as ``TASK_STEERING_MESSAGE`` (redacted); it is
    not injected into a live prompt — the row is the whole effect, which is
    what the route's ``recorded`` answers for. The bound is the journal's: a
    steering note is prompt-sized guidance, not a document, and every row is
    kept forever.
    """

    target: Literal["planner", "executor"]
    content: str = Field(min_length=1, max_length=4000)


class TaskMessageResponse(BaseModel):
    """Acknowledgement of a recorded task message."""

    correlation_id: str
    target: str
    recorded: bool = True


__all__ += [
    "TaskMessageRequest",
    "TaskMessageResponse",
    "ThreadSwapRequest",
    "ThreadSwapResponse",
]


class ControlPlaneStatusResponse(BaseModel):
    """Runtime chrome metadata for the control-plane header and footer."""

    app_name: str = "PAA OS"
    version: str
    connection_status: str = "connected"
    project_name: str
    repo_root: str
    git_branch: str | None = None
    active_model: str
    active_provider: str
    active_agent: str = "news_ai"
    permission_policy: str
    context_tokens_used: int = 0
    context_tokens_limit: int
    pending_gates_count: int = 0
    active_tasks_count: int = 0


class ChatSessionCreateRequest(BaseModel):
    """Optional parameters for creating a new chat session."""

    scope: str = "personal"
    name: str | None = None


class ChatSessionSummary(BaseModel):
    """Summary view of a single ledger-backed chat session."""

    session_id: str
    name: str | None = None
    scope: str
    status: str
    model: str | None = None
    turns_completed: int = 0
    tokens_consumed: int = 0
    created_at: str | None = None


class ChatTurnRequest(BaseModel):
    """User message payload for one chat turn."""

    message: str = Field(min_length=1)


class ChatTurnResponse(BaseModel):
    """Outcome of a single chat turn."""

    session_id: str
    turn_id: str
    status: str
    reply: str
    error: str | None = None
    tokens_consumed: int = 0
    bundle_tokens: int = 0
    token_ceiling: int = 0
    session_name: str | None = None


class ChatTranscriptEntry(BaseModel):
    """One ledger event belonging to a chat session transcript."""

    sequence_id: int | None = None
    event_type: str
    role: str | None = None
    recorded_at: str
    payload: dict[str, Any] = Field(default_factory=dict)


class ChatSessionDetailResponse(BaseModel):
    """Session summary paired with its ordered ledger event transcript."""

    session: ChatSessionSummary
    events: list[ChatTranscriptEntry] = Field(default_factory=list)


class CliDispatchRequest(BaseModel):
    """Non-interactive CLI invocation request."""

    argv: list[str] = Field(min_length=1)
    timeout_seconds: float = Field(default=30.0, gt=0.0, le=60.0)


class CliDispatchResponse(BaseModel):
    """Result of executing a non-interactive ``paa`` CLI command."""

    argv: list[str]
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: float
    truncated: bool = False


class WorkspaceFileEntry(BaseModel):
    """One workspace file or directory entry."""

    path: str
    is_dir: bool
    size_bytes: int


class WorkspaceFilesResponse(BaseModel):
    """Filtered workspace file listing."""

    root: str
    query: str
    entries: list[WorkspaceFileEntry] = Field(default_factory=list)
    truncated: bool = False


class SkillCatalogEntry(BaseModel):
    """One skill or capability available for ``$`` autocomplete."""

    name: str
    description: str
    source: str


class SkillsCatalogResponse(BaseModel):
    """Discovered skills catalog."""

    skills: list[SkillCatalogEntry] = Field(default_factory=list)


class DashboardTaskEntry(BaseModel):
    """One task row in the bird's-eye control-plane dashboard."""

    task_id: str
    goal: str
    phase: str
    status: str
    sub_agent_count: int = 0
    pending_questions: list[dict[str, Any]] = Field(default_factory=list)
    updated_at: str


class DashboardSummaryResponse(BaseModel):
    """Aggregated control-plane dashboard snapshot."""

    tasks: list[DashboardTaskEntry] = Field(default_factory=list)
    total_tasks: int = 0
    active_tasks_count: int = 0
    pending_gates_count: int = 0


__all__ += [
    "ChatSessionCreateRequest",
    "ChatSessionDetailResponse",
    "ChatSessionSummary",
    "ChatTranscriptEntry",
    "ChatTurnRequest",
    "ChatTurnResponse",
    "CliDispatchRequest",
    "CliDispatchResponse",
    "ControlPlaneStatusResponse",
    "DashboardSummaryResponse",
    "DashboardTaskEntry",
    "ProviderRemoveResponse",
    "SettingsPatchRequest",
    "SettingsResetResponse",
    "SkillCatalogEntry",
    "SkillsCatalogResponse",
    "WorkspaceFileEntry",
    "WorkspaceFilesResponse",
]


class SettingsPatchRequest(BaseModel):
    """Request body for previewing or applying a settings patch."""

    updates: dict[str, Any] = Field(default_factory=dict)
    persist: bool = True


class SettingsResetResponse(BaseModel):
    """Result of resetting a single setting key back to its default."""

    field_name: str
    reset: bool


class ProviderRemoveResponse(BaseModel):
    """Result of removing a provider or clearing its API key."""

    provider_id: str
    removed: bool
