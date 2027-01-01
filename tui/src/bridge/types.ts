export type ConnectionStatus =
  | "connecting"
  | "connected"
  | "reconnecting"
  | "disconnected";

export type ViewTier = "news_ai" | "dashboard" | "task" | "sub_agent";

export type ActiveModal =
  | "none"
  | "model"
  | "settings"
  | "palette"
  | "sub_agent_picker";

export type LayoutBreakpoint = "compact" | "standard" | "wide";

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
}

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

