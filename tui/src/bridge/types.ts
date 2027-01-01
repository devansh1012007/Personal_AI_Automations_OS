import type { ErrorDetails } from "../utils/errors";

export type {
  DiffScope,
  DiffFilterTab,
  DiffViewMode,
  DiffHunkLine,
  DiffHunk,
  DiffFileEntry,
  GitDiffSnapshot,
  GitRevertFileResponse,
} from "../utils/diff_format";

export type ConnectionStatus =
  | "connecting"
  | "connected"
  | "reconnecting"
  | "disconnected";

export type ViewTier =
  | "news_ai"
  | "dashboard"
  | "task"
  | "sub_agent"
  | "diff"
  | "monitor";

export type ActiveModal =
  | "none"
  | "model"
  | "settings"
  | "palette"
  | "sub_agent_picker"
  | "sessions"
  | "search"
  | "help"
  | "theme"
  | "which-key"
  | "confirm";

export type LayoutBreakpoint = "compact" | "standard" | "wide";

export type SidebarTab = "overview" | "plan" | "agents" | "gates";

export type TranscriptVerbosity = "compact" | "normal" | "detailed" | "debug";

export type ExecutionState =
  | "ready"
  | "connecting"
  | "queued"
  | "planning"
  | "thinking"
  | "calling_tool"
  | "executing"
  | "waiting_approval"
  | "waiting_agent"
  | "retrying"
  | "recovering"
  | "completed"
  | "failed"
  | "cancelled";

export function isBusyExecutionState(state: ExecutionState): boolean {
  return (
    state === "connecting" ||
    state === "queued" ||
    state === "planning" ||
    state === "thinking" ||
    state === "calling_tool" ||
    state === "executing" ||
    state === "waiting_agent" ||
    state === "retrying" ||
    state === "recovering"
  );
}

export interface ControlPlaneStatus {
  app_name: string;
  version: string;
  connection_status: string;
  project_name: string;
  repo_root: string;
  git_branch: string | null;
  active_model: string;
  active_provider: string;
  active_agent: string;
  permission_policy: string;
  context_tokens_used: number;
  context_tokens_limit: number;
  pending_gates_count: number;
  active_tasks_count: number;
}

export interface ToolExecutionCard {
  id: string;
  tool_name: string;
  status: "running" | "success" | "error";
  summary: string;
  duration_ms?: number;
  collapsed?: boolean;
}

export interface TranscriptMessage {
  id: string;
  role: "user" | "assistant" | "system" | "news_ai" | "planner" | "sub_agent";
  author: string;
  content: string;
  timestamp: string;
  tool_cards?: ToolExecutionCard[];
  duration_ms?: number;
  streaming?: boolean;
  failed?: boolean;
  retryPrompt?: string;
  severity?: "error" | "warning";
  sequence_id?: number;
  task_id?: string;
  agent_id?: string;
  errorDetails?: ErrorDetails;
  bookmarked?: boolean;
}

export interface AttachmentItem {
  id: string;
  label: string;
  path: string;
  kind: "file" | "dir" | "note" | "skill";
}

export interface DashboardTaskEntry {
  task_id: string;
  goal: string;
  phase: string;
  status: string;
  sub_agent_count: number;
  pending_questions: Array<Record<string, unknown>>;
  updated_at: string | null;
}

export interface LedgerEventFrame {
  type: "ledger.event";
  sequence_id: number | null;
  state_version: number | null;
  correlation_id: string;
  event_type: string;
  agent_role: string | null;
  recorded_at: string;
  payload: Record<string, unknown>;
}

export interface StreamGapFrame {
  type: "stream.gap";
  dropped: number;
}

export type ControlPlaneWsFrame =
  | LedgerEventFrame
  | StreamGapFrame
  | { type: "pong" };

export interface DashboardSummaryResponse {
  tasks: DashboardTaskEntry[];
  pending_gates_count?: number;
  open_gates_count?: number;
  active_tasks_count?: number;
  total_tasks?: number;
  [key: string]: unknown;
}

export interface ChatSessionSummary {
  session_id: string;
  name: string | null;
  scope: string;
  status: string;
  model: string | null;
  turns_completed: number;
  tokens_consumed: number;
  created_at: string | null;
}

export interface ChatTranscriptEntry {
  sequence_id: number | null;
  event_type: string;
  role: string | null;
  recorded_at: string;
  payload: Record<string, unknown>;
}

export interface ChatSessionDetailResponse {
  session: ChatSessionSummary;
  events: ChatTranscriptEntry[];
}

export interface ChatTurnResponse {
  session_id: string;
  turn_id: string;
  status: string;
  reply: string;
  error: string | null;
  tokens_consumed: number;
  bundle_tokens: number;
  token_ceiling: number;
  session_name: string | null;
  duration_ms?: number | null;
  attachments_applied?: string[];
  attachment_warnings?: string[];
}

export type SendTurnResponse = ChatTurnResponse;

export type TurnStreamEvent =
  | {
      type: "turn.started";
      session_id: string;
      turn_id: string;
      attachments_applied?: string[];
      attachment_warnings?: string[];
    }
  | {
      type: "turn.state";
      state: ExecutionState;
      detail?: string;
    }
  | {
      type: "turn.delta";
      turn_id?: string;
      delta: string;
    }
  | {
      type: "turn.completed";
      response: SendTurnResponse;
    }
  | {
      type: "turn.error";
      turn_id?: string;
      error: string;
      code?: string;
    };

export interface CliDispatchResponse {
  argv: string[];
  exit_code: number;
  stdout: string;
  stderr: string;
  duration_ms: number;
  truncated?: boolean;
}

export interface TaskStatusResponse {
  correlation_id: string;
  phase: string;
  modality: string;
  plan_steps: number;
  completed_steps: number[];
  current_step_index: number;
  attempts: number;
  tokens_consumed: number;
  awaiting_reason: string | null;
  policy_reason: string | null;
  errors: Array<Record<string, unknown>>;
  is_terminal: boolean;
}

export interface LedgerEventView {
  sequence_id: number | null;
  state_version: number | null;
  event_type: string;
  agent_role: string | null;
  recorded_at: string;
  payload: Record<string, unknown>;
}

export interface OpenGateView {
  correlation_id: string;
  role: string;
  question: string;
  asked_at: string;
  age_seconds: number;
}

export interface SubAgentSummary {
  id: string;
  role: string;
  status: "idle" | "running" | "waiting" | "completed" | "failed";
  summary: string;
  stepsCompleted: number;
  totalSteps: number;
  toolCalls?: ToolExecutionCard[];
  lastUpdated?: string;
}

export interface PlanStepItem {
  index: number;
  title: string;
  status: "pending" | "running" | "completed" | "failed";
  agentRole?: string;
}

export type SettingFieldTypeKind =
  | "bool"
  | "int"
  | "float"
  | "str"
  | "enum"
  | "list"
  | "dict"
  | "secret"
  | "path";

export type SettingValueSource = "env" | "dotenv" | "default";

export interface SettingFieldDescriptor {
  name: string;
  env_var: string;
  topic: string;
  topic_label: string;
  type_kind: SettingFieldTypeKind;
  choices: string[];
  default_value: unknown;
  current_value: unknown;
  is_secret: boolean;
  is_set: boolean;
  description: string;
  deprecated: boolean;
  hot_reloadable: boolean;
  source: SettingValueSource;
  constraints: Record<string, unknown>;
}

export interface SettingsTopicSummary {
  id: string;
  label: string;
  count: number;
  modified_count: number;
}

export interface SettingsSchemaResponse {
  topics: SettingsTopicSummary[];
  fields: SettingFieldDescriptor[];
  total_count: number;
  env_file: string;
}

export interface SettingDiffItem {
  name: string;
  env_var: string;
  old_value: unknown;
  new_value: unknown;
  hot_reloadable: boolean;
  valid: boolean;
  error: string | null;
}

export interface SettingsPatchPreviewResponse {
  valid: boolean;
  diffs: SettingDiffItem[];
  errors: Record<string, string>;
  requires_restart: string[];
}

export interface SettingsPatchApplyResponse {
  applied: string[];
  persisted: boolean;
  requires_restart: string[];
  errors: Record<string, string>;
}

export interface SettingsResetResponse {
  field_name: string;
  reset: boolean;
}

export type ProviderUpsertKind =
  | "openai_compat"
  | "anthropic"
  | "google"
  | "ollama"
  | "builtin";

export interface ProviderModelOption {
  provider_id: string;
  model_id: string;
  display_name: string;
  active: boolean;
  local: boolean;
}

export interface ProviderSummary {
  id: string;
  name: string;
  kind: string;
  configured: boolean;
  has_key: boolean;
  env_var: string | null;
  base_url: string | null;
  is_custom: boolean;
  reachable: boolean | null;
  models: string[];
  default_model: string | null;
}

export interface ProvidersCatalogResponse {
  providers: ProviderSummary[];
  available_models: ProviderModelOption[];
  active_provider: string | null;
  active_model: string | null;
}

export interface ProviderUpsertRequest {
  id: string;
  name?: string | null;
  kind?: ProviderUpsertKind;
  api_key?: string | null;
  env_var?: string | null;
  base_url?: string | null;
  default_model?: string | null;
  models?: string[];
}

export interface ProviderRemoveResponse {
  provider_id: string;
  removed: boolean;
}

export interface ProviderProbeResponse {
  provider_id: string;
  reachable: boolean;
  latency_ms: number;
  models: string[];
  error: string | null;
}

export interface SelectModelResponse {
  active_provider: string;
  active_model: string;
  persisted: boolean;
}

export interface MonitoringAgentEntry {
  id: string;
  name: string;
  status: string;
  task_id: string;
  updated_at: string | null;
  pending_gates: Array<Record<string, unknown>>;
}

export interface MonitoringProcessEntry {
  pid: number;
  command: string;
  status: string;
  started_at: string | null;
}

export interface MonitoringContextStats {
  estimated_tokens: number;
  limit_tokens: number;
  utilization_pct: number;
  turn_count: number;
  compactable: boolean;
}

export interface MonitoringCostSummary {
  currency: string;
  pricing_known: boolean;
  estimated_usd: number | null;
  input_tokens: number;
  output_tokens: number;
  reported_samples: number;
  unreported_samples: number;
  model: string | null;
}

export interface MonitoringSummaryResponse {
  agents: MonitoringAgentEntry[];
  processes: MonitoringProcessEntry[];
  context: MonitoringContextStats;
  cost: MonitoringCostSummary;
  changed_files_count: number;
  error_count: number;
  generated_at: string;
  budget?: {
    remaining_steps: number;
    committed_steps: number;
    unknown_usage: boolean;
  };
}

export interface CompactSessionResponse {
  compacted: boolean;
  original_turns: number;
  remaining_turns: number;
  saved_estimated_chars: number;
  summary: string;
  turns: Array<Record<string, unknown>>;
}
