// ─────────────────────────────────────────────────────────────────────────────
// PAA Design Lab — shared domain types
//
// Field names and enum values follow the PAA runtime's real vocabulary
// (src/paa: core/types.py, ledger/*, agents/policy.py, observe/bundle.py,
// attest/bundle.py, attest/verify.py, report/model.py, ledger/recovery.py).
// This module is the single functional contract shared by all ten design
// concepts: the DATA is shared, the visual systems are not.
//
// Everything here is seeded mock data for a frontend-only design exploration.
// No live PAA runtime, ledger, or API is connected.
// ─────────────────────────────────────────────────────────────────────────────

export type TaskPhase =
  | 'CREATED' | 'QUEUED' | 'HYDRATING' | 'PLANNING' | 'POLICY_REVIEW'
  | 'EXECUTING' | 'VALIDATING' | 'AWAITING_HUMAN' | 'COMMITTED'
  | 'FAILED' | 'BLOCKED' | 'ROLLED_BACK' | 'ABANDONED'

export type PolicyDecisionKind = 'STATUS_APPROVED' | 'STATUS_BLOCKED'

export type Permission =
  | 'PERM_SANDBOX_RUN' | 'PERM_WRITE_HOT' | 'PERM_WRITE_COLD'
  | 'PERM_NET_EGRESS' | 'PERM_EXTERNAL_WRITE' | 'PERM_FILE_DELETE'
  | 'PERM_SCHEMA_MIGRATE' | 'PERM_SECRET_READ' | 'PERM_MODEL_ESCALATE'
  | 'PERM_CROSS_SESSION_READ'

export type PolicyProfile =
  | 'read_only' | 'workspace_write' | 'ask_on_sensitive' | 'ci_verify_only'

export type MandateBasis = 'explicit' | 'inferred' | 'implicit'

/** Evidence tier. T1 = observed, T2 = mediated (crossed a PAA-controlled boundary). */
export type EvidenceTier = 'T1' | 'T2'

/** Mediation mode of a recorded row: mediated (T2) vs observed (T1). */
export type MediationMode = 'mediated' | 'observed'

/** Provenance of a command/test row: observed by a T1 bundle, or asserted by an operator. */
export type RowSource = 'observed' | 'asserted'

/** §6.3 verification states — output of `paa verify`, never a bundle field. */
export type VerificationState =
  | 'VERIFIED' | 'VERIFIED_WITH_WARNINGS' | 'POLICY_REJECTED'
  | 'INCOMPLETE' | 'UNKNOWN_OUTCOME' | 'INVALID'

export type RecoveryOutcomeKind =
  | 'RESUMED' | 'ROLLED_BACK' | 'PARKED_HUMAN' | 'ABANDONED' | 'UNRECOVERABLE'

/** Was an interrupted effect applied, not applied, or unknown? */
export type InterruptionState = 'applied' | 'not_applied' | 'unknown'

export type CrashState =
  | 'clean_exit' | 'error_exit' | 'signalled' | 'timed_out'
  | 'resource_killed' | 'never_started'

export type IsolationLevel = 'NONE' | 'PROCESS' | 'NAMESPACE' | 'VM'

export type ApprovalDecision = 'approved' | 'rejected' | 'changes_requested'

export type Severity = 'info' | 'warning' | 'critical'

export type RunScenarioStatus =
  | 'committed'    // ran to COMMITTED with a verified evidence bundle
  | 'blocked'      // deterministic policy refused a proposed action
  | 'recovered'    // interrupted, then reconciled by the recovery sweep
  | 'incomplete'   // evidence bundle graded INCOMPLETE
  | 'unknown'      // UNKNOWN_OUTCOME — awaiting a human decision

// ── Product identity ────────────────────────────────────────────────────────

export interface ProductMeta {
  name: string
  full: string
  tagline: string
  category: string
  version: string
  /** The one-sentence principle the whole product hangs on. */
  principle: string
}

// ── Ledger events (hash-chained, append-only) ───────────────────────────────

export interface LedgerEvent {
  /** sequence_id within the lineage */
  seq: number
  event_id: string
  correlation_id: string
  event_type: string
  recorded_at: string          // ISO 8601
  prev_hash: string            // 64-hex
  event_hash: string           // 64-hex
  agent_role?: string
  /** TaskPhase after this event was folded in by replay (optional). */
  phase_after?: TaskPhase
  /** One-line human summary of the event. */
  summary: string
  /** Longer detail for inspectors. */
  detail?: string
  /** A few salient payload fields, flat, for payload-peek UIs. */
  payload?: Record<string, string | number | boolean | null>
}

// ── Mandates & authority ────────────────────────────────────────────────────

export interface RequesterAsserted {
  kind: string                 // e.g. "human:developer"
  id: string                   // e.g. "devansh@workstation"
}

export interface Mandate {
  id: string
  requester_asserted: RequesterAsserted
  basis: MandateBasis
  /** v0 honesty: requester identity is asserted, never authenticated. */
  identity_assurance: 'asserted'
  policy: {
    profile: PolicyProfile
    sha256: string
    label: string
  }
  scope: {
    workspace: string
    permission_mode: string
    budget: { tokens: number; wall_clock_minutes: number }
  }
}

// ── Policy (deterministic, model-free) ──────────────────────────────────────

export interface PolicyDecisionRecord {
  id: string
  at: string
  /** The permission under evaluation. */
  permission: Permission
  decision: PolicyDecisionKind
  risk_score: number           // 0..1
  requires_human_gate: boolean
  anti_goal_match: string | null
  reason: string
  /** The proposed action the gate evaluated. */
  proposed: string
  /** Calls are journalled BEFORE the decision — the ledger sees proposals first. */
  journalled_before_decision: true
}

// ── Tool calls (the T1/T2 surface) ──────────────────────────────────────────

export interface ToolCall {
  id: string
  at: string
  tool: string                 // bash | read_file | write_file | edit | ...
  label: string                // short human label
  argv_or_target: string       // the command or file path
  tier: EvidenceTier
  mediation: MediationMode
  outcome: 'allow' | 'deny' | 'ask'
  duration_ms?: number
  /** pre/post content digests for file mutations (T2 journal rows). */
  pre_sha256?: string
  post_sha256?: string
  summary: string
}

// ── Workspace, git, diffs ───────────────────────────────────────────────────

export interface ChangedFile {
  path: string
  status: 'created' | 'modified' | 'deleted'
  additions: number
  deletions: number
  sha256: string
  size_bytes: number
}

export interface GitState {
  head_before: string
  head_after: string
  dirty: boolean
  commits: number
  status_short: string
}

// ── Commands & tests (observed vs asserted rows) ────────────────────────────

export interface CommandRow {
  command: string
  source: RowSource
  evidence_sha256: string
  exit_code: number
  state: string                // e.g. "completed"
  note?: string
}

export interface TestResult {
  name: string
  state: 'pass' | 'fail'
  duration_ms: number
  source: RowSource
  tier: EvidenceTier | null    // null = asserted, no tier claim
  note?: string
}

// ── Attested evidence bundles ───────────────────────────────────────────────

export type BundleSectionName =
  | 'mandate' | 'diff' | 'commands' | 'tests' | 'approvals' | 'evidence'

export interface BundleSection {
  name: BundleSectionName
  sha256: string
  bytes: number
  rows: number
  summary: string
}

export interface ApprovalRow {
  approver_asserted: RequesterAsserted
  decision: ApprovalDecision
  note: string
  recorded_at: string
}

export interface VerifyCheck {
  name: string                 // manifest | blobs | chain | signature | key | workspace | consistency
  ok: boolean
  detail: string
}

export interface VerificationResult {
  state: VerificationState
  exit_code: number            // 0,1,3,4,5,6 — stable CI codes
  verified_at: string
  checks: VerifyCheck[]
}

/** The eleven §6.2 report items, verbatim labels (trailing full stop included). */
export interface ReportItem {
  n: 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11
  label: string
  value: string
  present: boolean
  absence_reason?: string
  provenance: 'signed' | 'live' | 'derived'
}

export interface EvidenceBundle {
  bundle_id: string
  schema: 'paa-attest-bundle/1'
  created_at: string
  chain_root: string
  sections: BundleSection[]
  commands: CommandRow[]
  approvals: ApprovalRow[]
  signature: {
    algorithm: 'ed25519'
    key_id: string
    /** Honest trust wording — an unpinned key is never shown as "trusted". */
    key_trust: string
    signed_over: string
  }
  observed_tests: number
  asserted_tests: number
  verification: VerificationResult
  report: ReportItem[]
  /** Where the bundle lives (local-first artifact). */
  location: string
}

// ── Recovery ────────────────────────────────────────────────────────────────

export interface Checkpoint {
  id: string
  at: string
  manifest_hash: string
  files: number
  note: string
}

export interface RecoveryRecord {
  run_id: string
  crash: {
    state: CrashState
    killed_reason?: string
    signal?: string
    at: string
    note: string
  }
  /** Was the in-flight effect applied / not applied / unknown? */
  interruption: InterruptionState
  workspace_drift: string[]
  checkpoints: Checkpoint[]
  outcome: RecoveryOutcomeKind
  reconciliation: string[]
  decision_note: string
  /** Compensation is a new, separately authorized action — never an undo. */
  compensation?: {
    actions: string[]
    statuses: string[]         // compensated | already_compensated | irreversible | failed
  }
}

// ── Sandbox ─────────────────────────────────────────────────────────────────

export interface SandboxSpec {
  backend: string              // subprocess | docker | wsl | dryrun
  isolation: IsolationLevel
  memory_mb: number
  cpu_cores: number
  timeout_seconds: number
  network: false
  workspace_jail: string
}

// ── Runs ────────────────────────────────────────────────────────────────────

export interface Run {
  id: string
  label: string
  scenario: 'primary' | 'denied' | 'interrupted' | 'incomplete' | 'unknown'
  status: RunScenarioStatus
  task: {
    goal: string
    harness: string
    harness_version: string
    modality: string           // SIMPLE | STANDARD | COMPLEX | MAX
  }
  mandate: Mandate
  started_at: string
  ended_at?: string
  duration_ms: number
  phases: { phase: TaskPhase; at: string; note?: string }[]
  events: LedgerEvent[]
  policy: PolicyDecisionRecord[]
  toolCalls: ToolCall[]
  sandbox: SandboxSpec
  workspace: {
    path: string
    files: ChangedFile[]
    diff: string
    git: GitState
  }
  tests: TestResult[]
  bundle?: EvidenceBundle
  recovery?: RecoveryRecord
  summary: string
  /** Honest one-line trust caveat shown next to the run. */
  caveat: string
}

// ── Overview-level aggregates ───────────────────────────────────────────────

export interface WorkspaceInfo {
  path: string
  label: string
  runs: number
  open_attention: number
  last_activity: string
}

export interface AgentInfo {
  role: string
  kind: 'deterministic' | 'model' | 'observer'
  description: string
}

export interface AttentionItem {
  id: string
  at: string
  severity: Severity
  title: string
  detail: string
  run_id?: string
}

/** The honesty notes every concept should be able to surface. */
export interface TrustNote {
  id: string
  headline: string
  body: string
}
