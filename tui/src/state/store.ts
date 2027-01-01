import { createStore, reconcile } from "solid-js/store";
import {
  isBusyExecutionState,
  type ActiveModal,
  type AttachmentItem,
  type ConnectionStatus,
  type ControlPlaneStatus,
  type DashboardTaskEntry,
  type DiffScope,
  type ExecutionState,
  type GitDiffSnapshot,
  type LedgerEventFrame,
  type LedgerEventView,
  type MonitoringSummaryResponse,
  type SidebarTab,
  type TranscriptMessage,
  type TranscriptVerbosity,
  type ViewTier,
} from "../bridge/types";
import { stripTerminalControls } from "../utils/sanitize";
import type { CustomSlashCommand } from "../commands/custom_loader";
import type {
  NotificationItem,
  NotificationLevel,
} from "../components/NotificationCenter";
import type { QueuedPromptItem } from "../components/PromptQueueBar";
import {
  detectInitialTheme,
  setActiveTheme,
  type ThemeName,
} from "../theme/palette";
import {
  detectTerminalCapabilities,
  type TerminalCapabilities,
} from "../utils/terminal_caps";

export type { NotificationItem, NotificationLevel, QueuedPromptItem, SidebarTab };

export type FocusedPane = "transcript" | "composer" | "sidebar";

export interface ConfirmDialogState {
  title: string;
  message: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
  onConfirm: () => void;
  onCancel?: () => void;
}

export interface ActiveProgressState {
  taskId: string;
  label: string;
  phase: string;
  percent: number;
  completedSteps?: number;
  totalSteps?: number;
}

export interface ControlPlaneState {
  status: ControlPlaneStatus;
  connectionStatus: ConnectionStatus;
  sessionId: string | null;
  sessionTitle: string;
  messages: TranscriptMessage[];
  activeProgress: ActiveProgressState | null;
  attachments: AttachmentItem[];
  tasks: DashboardTaskEntry[];
  activeTaskId: string | null;
  activeSubAgentId: string | null;
  taskLedgers: Record<string, LedgerEventView[]>;
  viewTier: ViewTier;
  activeModal: ActiveModal;
  modalStack: ActiveModal[];
  modalFocusReturn: FocusedPane | null;
  confirmDialog: ConfirmDialogState | null;
  activeTheme: ThemeName;
  customCommands: CustomSlashCommand[];
  searchHighlightMessageId: string | null;
  focusedPane: FocusedPane;
  sidebarVisible: boolean;
  sidebarUserCollapsed: boolean | null;
  sidebarActiveTab: SidebarTab;
  compactMode: boolean;
  terminalCaps: TerminalCapabilities;
  autoFollow: boolean;
  lastSeq: number;
  statusMessage: string;
  transcriptVerbosity: TranscriptVerbosity;
  executionState: ExecutionState;
  executionDetail: string;
  executionStartedAt: number | null;
  lastFailedPrompt: string | null;
  diffSnapshot: GitDiffSnapshot | null;
  diffScope: DiffScope;
  diffLoading: boolean;
  diffError: string | null;
  diffStale: boolean;
  reviewedDiffPaths: string[];
  monitoringSummary: MonitoringSummaryResponse | null;
  monitoringLoading: boolean;
  monitoringError: string | null;
  compactingContext: boolean;
  notifications: NotificationItem[];
  errorNotificationHistory: NotificationItem[];
  promptQueue: QueuedPromptItem[];
  fileContentionMap: Record<string, string[]>;
  bookmarkedMessageIds: string[];
}

const DEFAULT_STATUS: ControlPlaneStatus = {
  app_name: "PAA OS",
  version: "4.2.0",
  connection_status: "connecting",
  project_name: "No workspace",
  repo_root: "",
  git_branch: null,
  active_model: "echo",
  active_provider: "echo",
  active_agent: "News AI",
  permission_policy: "ASK",
  context_tokens_used: 0,
  context_tokens_limit: 0,
  pending_gates_count: 0,
  active_tasks_count: 0,
};

export const MAX_MESSAGES = 500;
export const MAX_CACHED_TASK_LEDGERS = 20;
export const MAX_EVENTS_PER_TASK_LEDGER = 500;
export const MAX_NOTIFICATIONS = 50;
export const MAX_ERROR_HISTORY = 25;
export const MAX_ATTACHMENTS = 50;
export const MAX_MODAL_STACK = 10;
export const MAX_TASKS = 200;
export const MAX_REVIEWED_DIFF_PATHS = 500;
export const MAX_PROMPT_QUEUE = 50;
export const MAX_BOOKMARKS = 100;

const FOCUS_ORDER: readonly FocusedPane[] = [
  "composer",
  "transcript",
  "sidebar",
];

function createDefaultState(): ControlPlaneState {
  return {
    status: { ...DEFAULT_STATUS },
    connectionStatus: "disconnected",
    sessionId: null,
    sessionTitle: "News AI",
    messages: [],
    activeProgress: null,
    attachments: [],
    tasks: [],
    activeTaskId: null,
    activeSubAgentId: null,
    taskLedgers: {},
    viewTier: "news_ai",
    activeModal: "none",
    modalStack: [],
    modalFocusReturn: null,
    confirmDialog: null,
    activeTheme: detectInitialTheme(),
    customCommands: [],
    searchHighlightMessageId: null,
    focusedPane: "composer",
    sidebarVisible: true,
    sidebarUserCollapsed: null,
    sidebarActiveTab: "overview",
    compactMode: false,
    terminalCaps: detectTerminalCapabilities(),
    autoFollow: true,
    lastSeq: 0,
    statusMessage: "",
    transcriptVerbosity: "normal",
    executionState: "ready",
    executionDetail: "",
    executionStartedAt: null,
    lastFailedPrompt: null,
    diffSnapshot: null,
    diffScope: "all",
    diffLoading: false,
    diffError: null,
    diffStale: false,
    reviewedDiffPaths: [],
    monitoringSummary: null,
    monitoringLoading: false,
    monitoringError: null,
    compactingContext: false,
    notifications: [],
    errorNotificationHistory: [],
    promptQueue: [],
    fileContentionMap: {},
    bookmarkedMessageIds: [],
  };
}

function extractFilePathsFromPayload(payload: Record<string, unknown>): string[] {
  const paths: string[] = [];
  if (typeof payload.path === "string" && payload.path.trim()) {
    paths.push(stripTerminalControls(payload.path.trim()));
  }
  if (typeof payload.file === "string" && payload.file.trim()) {
    paths.push(stripTerminalControls(payload.file.trim()));
  }
  if (Array.isArray(payload.files)) {
    for (const f of payload.files) {
      if (typeof f === "string" && f.trim()) {
        paths.push(stripTerminalControls(f.trim()));
      }
    }
  }
  return paths;
}

export function createControlPlaneStore(
  initial?: Partial<ControlPlaneState>,
) {
  const defaults = createDefaultState();
  const [state, setState] = createStore<ControlPlaneState>({
    ...defaults,
    ...initial,
    status: {
      ...defaults.status,
      ...initial?.status,
    },
    taskLedgers: {
      ...defaults.taskLedgers,
      ...initial?.taskLedgers,
    },
  });

  function appendMessage(message: TranscriptMessage): void {
    setState("messages", (prev) => {
      if (prev.some((m) => m.id === message.id)) return prev;
      const next = [...prev, message];
      return next.length > MAX_MESSAGES
        ? next.slice(next.length - MAX_MESSAGES)
        : next;
    });
  }

  function setMessages(messages: TranscriptMessage[]): void {
    const bounded =
      messages.length > MAX_MESSAGES
        ? messages.slice(messages.length - MAX_MESSAGES)
        : messages;
    setState("messages", bounded);
  }

  function addAttachment(item: AttachmentItem): void {
    setState("attachments", (prev) => {
      if (prev.some((existing) => existing.id === item.id || existing.path === item.path)) {
        return prev;
      }
      const next = [...prev, item];
      return next.length > MAX_ATTACHMENTS
        ? next.slice(next.length - MAX_ATTACHMENTS)
        : next;
    });
  }

  function removeAttachment(id: string): void {
    setState("attachments", (prev) => prev.filter((item) => item.id !== id));
  }

  function clearAttachments(): void {
    setState("attachments", []);
  }

  function setViewTier(tier: ViewTier): void {
    setState("viewTier", tier);
  }

  function setActiveModal(modal: ActiveModal): void {
    setState("activeModal", modal);
  }

  function clearModals(): void {
    const restoreFocus = state.modalFocusReturn;
    setState("activeModal", "none");
    setState("modalStack", []);
    setState("confirmDialog", null);
    setState("modalFocusReturn", null);
    if (restoreFocus) {
      if (restoreFocus === "sidebar" && !state.sidebarVisible) {
        setState("focusedPane", "composer");
      } else {
        setState("focusedPane", restoreFocus);
      }
    }
  }

  function openModal(modal: ActiveModal): void {
    if (modal === "none") {
      clearModals();
      return;
    }
    const current = state.activeModal;
    if (current === "none") {
      setState("modalFocusReturn", state.focusedPane);
    } else if (current !== modal) {
      setState("modalStack", (prev) => {
        const next = [...prev, current];
        return next.length > MAX_MODAL_STACK
          ? next.slice(next.length - MAX_MODAL_STACK)
          : next;
      });
    }
    setState("activeModal", modal);
  }

  function closeModal(): void {
    if (state.activeModal === "confirm") {
      setState("confirmDialog", null);
    }
    const stack = state.modalStack;
    if (stack.length > 0) {
      const prev = stack[stack.length - 1] ?? "none";
      setState("modalStack", stack.slice(0, -1));
      setState("activeModal", prev);
    } else {
      clearModals();
    }
  }

  function openConfirm(dialog: ConfirmDialogState): void {
    setState("confirmDialog", dialog);
    openModal("confirm");
  }

  function setTheme(name: ThemeName): void {
    setActiveTheme(name);
    setState("activeTheme", name);
  }

  function setCustomCommands(commands: CustomSlashCommand[]): void {
    setState("customCommands", commands);
  }

  function setSearchHighlightMessageId(id: string | null): void {
    setState("searchHighlightMessageId", id);
  }

  function toggleBookmarkMessage(id: string): void {
    setState("bookmarkedMessageIds", (prev) => {
      if (prev.includes(id)) {
        return prev.filter((item) => item !== id);
      }
      const next = [...prev, id];
      return next.length > MAX_BOOKMARKS
        ? next.slice(next.length - MAX_BOOKMARKS)
        : next;
    });
    const idx = state.messages.findIndex((m) => m.id === id);
    if (idx !== -1) {
      setState("messages", idx, "bookmarked", (prev) => !prev);
    }
  }

  function setCompactMode(enabled: boolean): void {
    setState("compactMode", enabled);
  }

  function setSidebarActiveTab(tab: SidebarTab): void {
    setState("sidebarActiveTab", tab);
  }

  function setDiffStale(stale: boolean): void {
    setState("diffStale", stale);
  }

  function selectTask(taskId: string | null): void {
    setState("activeTaskId", taskId);
    setState("activeSubAgentId", null);
    if (taskId !== null) {
      const matched = state.tasks.find((t) => t.task_id === taskId);
      setState("viewTier", "task");
      setState("sessionTitle", matched ? matched.goal : `Task ${taskId.slice(0, 8)}`);
      setState("status", "active_agent", "Planner");
    }
  }

  function selectSubAgent(subAgentId: string | null): void {
    setState("activeSubAgentId", subAgentId);
    if (subAgentId !== null) {
      setState("viewTier", "sub_agent");
      setState("status", "active_agent", subAgentId);
    }
  }

  function setTaskLedger(taskId: string, events: LedgerEventView[]): void {
    const bounded =
      events.length > MAX_EVENTS_PER_TASK_LEDGER
        ? events.slice(events.length - MAX_EVENTS_PER_TASK_LEDGER)
        : events;
    const existingKeys = Object.keys(state.taskLedgers);
    const isNew = !(taskId in state.taskLedgers);
    const nextSize = existingKeys.length + (isNew ? 1 : 0);

    if (nextSize <= MAX_CACHED_TASK_LEDGERS) {
      setState("taskLedgers", taskId, bounded);
      return;
    }

    // Rebuild without evicted keys so Object.keys() never leaks undefined slots
    const overflow = nextSize - MAX_CACHED_TASK_LEDGERS;
    const evictedKeys = new Set<string>();
    for (let i = 0; i < existingKeys.length && evictedKeys.size < overflow; i++) {
      const k = existingKeys[i];
      if (k && k !== taskId) {
        evictedKeys.add(k);
      }
    }
    const nextRecord: Record<string, LedgerEventView[]> = {};
    for (const k of existingKeys) {
      if (!evictedKeys.has(k) && state.taskLedgers[k] !== undefined) {
        nextRecord[k] = state.taskLedgers[k]!;
      }
    }
    nextRecord[taskId] = bounded;
    setState("taskLedgers", reconcile(nextRecord));
  }

  function cycleFocus(): void {
    const order = state.sidebarVisible
      ? FOCUS_ORDER
      : FOCUS_ORDER.filter((pane) => pane !== "sidebar");
    const currentIndex = order.indexOf(state.focusedPane);
    const nextPane = order[(currentIndex + 1) % order.length] ?? "composer";
    setState("focusedPane", nextPane);
  }

  function toggleSidebar(userInitiated = true): void {
    const next = !state.sidebarVisible;
    setState("sidebarVisible", next);
    if (userInitiated) {
      setState("sidebarUserCollapsed", !next);
    }
    if (!next && state.focusedPane === "sidebar") {
      setState("focusedPane", "composer");
    }
  }

  function isActiveTaskStatus(status: string): boolean {
    const s = status.toLowerCase();
    return s === "active" || s === "running" || s === "in_progress";
  }

  function recordFileContention(filePath: string, actor: string): void {
    const existing = state.fileContentionMap[filePath] ?? [];
    if (!existing.includes(actor)) {
      setState("fileContentionMap", filePath, [...existing, actor]);
    }
  }

  function clearTaskContention(actor: string): void {
    const keys = Object.keys(state.fileContentionMap);
    for (const filePath of keys) {
      const actors = state.fileContentionMap[filePath];
      if (!actors || !actors.includes(actor)) continue;
      const remaining = actors.filter((a) => a !== actor);
      if (remaining.length === 0) {
        const nextMap = { ...state.fileContentionMap };
        delete nextMap[filePath];
        setState("fileContentionMap", reconcile(nextMap));
      } else {
        setState("fileContentionMap", filePath, remaining);
      }
    }
  }

  function applyLedgerEvent(frame: LedgerEventFrame): void {
    if (typeof frame.sequence_id === "number") {
      if (frame.sequence_id <= state.lastSeq) {
        return;
      }
      setState("lastSeq", frame.sequence_id);
    }

    const payload = frame.payload ?? {};
    const eventType = frame.event_type;
    const taskIdx = state.tasks.findIndex((t) => t.task_id === frame.correlation_id);

    // Append live frame to cached task ledger if present or currently active
    if (
      frame.correlation_id &&
      (frame.correlation_id in state.taskLedgers ||
        state.activeTaskId === frame.correlation_id)
    ) {
      const existingLedger = state.taskLedgers[frame.correlation_id] ?? [];
      const alreadyRecorded =
        frame.sequence_id !== null &&
        existingLedger.some((e) => e.sequence_id === frame.sequence_id);
      if (!alreadyRecorded) {
        const nextEvent: LedgerEventView = {
          sequence_id: frame.sequence_id,
          state_version: frame.state_version,
          event_type: frame.event_type,
          agent_role: frame.agent_role,
          recorded_at: frame.recorded_at,
          payload: frame.payload ?? {},
        };
        setTaskLedger(frame.correlation_id, [...existingLedger, nextEvent]);
      }
    }

    // Track file contention when an agent touches files
    const touchedFiles = extractFilePathsFromPayload(payload);
    const actor = stripTerminalControls(
      frame.agent_role ?? frame.correlation_id.slice(0, 8),
    );
    if (touchedFiles.length > 0) {
      for (const filePath of touchedFiles) {
        recordFileContention(filePath, actor);
      }
    }

    if (eventType === "AWAITING_HUMAN_ATTESTATION") {
      const rawQuestion =
        typeof payload.question === "string"
          ? payload.question
          : typeof payload.reason === "string"
            ? payload.reason
            : "Human approval required";
      const question = stripTerminalControls(rawQuestion);
      const role = stripTerminalControls(
        frame.agent_role ??
          (typeof payload.role === "string" ? payload.role : "operator"),
      );
      let added = false;
      if (taskIdx === -1) {
        added = true;
      } else {
        const existingTask = state.tasks[taskIdx]!;
        const isDup = existingTask.pending_questions.some(
          (q) =>
            q.question === question &&
            (q.asked_at === frame.recorded_at || q.role === role),
        );
        if (!isDup) {
          added = true;
          const nextQuestion: Record<string, unknown> = {
            ...payload,
            question,
            role,
            asked_at: frame.recorded_at,
          };
          setState("tasks", taskIdx, {
            pending_questions: [...existingTask.pending_questions, nextQuestion],
            updated_at: frame.recorded_at,
          });
        }
      }
      if (added) {
        setState("status", "pending_gates_count", (count) => count + 1);
      }
      setExecutionState("waiting_approval", `Approval needed (${role})`);
      setState("statusMessage", `Gate pending for ${frame.correlation_id.slice(0, 8)}`);
    } else if (
      eventType === "HUMAN_ATTESTATION_RECORDED" ||
      eventType === "GATE_CLEARED"
    ) {
      let clearedCount = 0;
      if (taskIdx !== -1) {
        const existingTask = state.tasks[taskIdx]!;
        clearedCount = existingTask.pending_questions.length;
        setState("tasks", taskIdx, {
          pending_questions: [],
          updated_at: frame.recorded_at,
        });
      } else {
        clearedCount = 1;
      }
      if (clearedCount > 0) {
        setState("status", "pending_gates_count", (count) =>
          Math.max(0, count - clearedCount),
        );
      }
      if (
        state.executionState === "waiting_approval" &&
        state.status.pending_gates_count === 0
      ) {
        setExecutionState("executing", "Resuming after approval");
      }
      setState("statusMessage", `Gate resolved for ${frame.correlation_id.slice(0, 8)}`);
    } else if (eventType === "TASK_REQUESTED") {
      const rawGoal =
        typeof payload.goal === "string"
          ? payload.goal
          : `Task ${frame.correlation_id.slice(0, 8)}`;
      const goal = stripTerminalControls(rawGoal);
      if (taskIdx === -1) {
        setState("tasks", (prev) => {
          const next = [
            ...prev,
            {
              task_id: frame.correlation_id,
              goal,
              phase: "requested",
              status: "active",
              sub_agent_count: 0,
              pending_questions: [],
              updated_at: frame.recorded_at,
            },
          ];
          return next.length > MAX_TASKS ? next.slice(next.length - MAX_TASKS) : next;
        });
        setState("status", "active_tasks_count", (count) => count + 1);
      }
    } else if (eventType === "PLAN_COMPILED") {
      if (taskIdx !== -1) {
        setState("tasks", taskIdx, {
          phase: "planned",
          updated_at: frame.recorded_at,
        });
      }
      const totalSteps = Array.isArray(payload.steps)
        ? payload.steps.length
        : typeof payload.plan_steps === "number"
          ? payload.plan_steps
          : undefined;
      const completedSteps = Array.isArray(payload.completed_steps)
        ? payload.completed_steps.length
        : 0;
      const percent =
        totalSteps && totalSteps > 0
          ? Math.min(100, Math.round((completedSteps / totalSteps) * 100))
          : 25;
      setState("activeProgress", {
        taskId: frame.correlation_id,
        label: stripTerminalControls(
          typeof payload.summary === "string"
            ? payload.summary
            : `Plan compiled for ${frame.correlation_id.slice(0, 8)}`,
        ),
        phase: "planned",
        percent,
        completedSteps,
        totalSteps,
      });
    } else if (eventType === "STEP_COMPLETED") {
      const prev = state.activeProgress;
      const totalSteps =
        typeof payload.total_steps === "number"
          ? payload.total_steps
          : prev?.totalSteps;
      const completedSteps =
        typeof payload.completed_steps === "number"
          ? payload.completed_steps
          : (prev?.completedSteps ?? 0) + 1;
      const percent =
        totalSteps && totalSteps > 0
          ? Math.min(100, Math.round((completedSteps / totalSteps) * 100))
          : prev?.percent ?? 0;
      setState("activeProgress", {
        taskId: frame.correlation_id,
        label: stripTerminalControls(
          typeof payload.summary === "string"
            ? payload.summary
            : prev?.label ?? `Running ${frame.correlation_id.slice(0, 8)}`,
        ),
        phase: "executing",
        percent,
        completedSteps,
        totalSteps,
      });
    } else if (eventType === "MUTATION_COMMITTED") {
      if (taskIdx !== -1) {
        const prevStatus = state.tasks[taskIdx]!.status;
        setState("tasks", taskIdx, {
          phase: "completed",
          status: "completed",
          updated_at: frame.recorded_at,
        });
        if (isActiveTaskStatus(prevStatus)) {
          setState("status", "active_tasks_count", (count) =>
            Math.max(0, count - 1),
          );
        }
      }
      clearTaskContention(actor);
      if (state.diffSnapshot !== null) {
        setState("diffStale", true);
      }
      setState("activeProgress", null);
    } else if (eventType === "EXECUTION_FAILED") {
      if (taskIdx !== -1) {
        const prevStatus = state.tasks[taskIdx]!.status;
        setState("tasks", taskIdx, {
          phase: "failed",
          status: "failed",
          updated_at: frame.recorded_at,
        });
        if (isActiveTaskStatus(prevStatus)) {
          setState("status", "active_tasks_count", (count) =>
            Math.max(0, count - 1),
          );
        }
      }
      clearTaskContention(actor);
      setState("activeProgress", null);
      setState("statusMessage", `Execution failed: ${frame.correlation_id.slice(0, 8)}`);
    }

    const rawSummary =
      typeof payload.summary === "string"
        ? payload.summary
        : typeof payload.message === "string"
          ? payload.message
          : typeof payload.goal === "string"
            ? payload.goal
            : "";
    const summary = stripTerminalControls(rawSummary);

    if (
      eventType === "TASK_REQUESTED" ||
      eventType === "PLAN_COMPILED" ||
      eventType === "AWAITING_HUMAN_ATTESTATION" ||
      eventType === "HUMAN_ATTESTATION_RECORDED" ||
      eventType === "GATE_CLEARED" ||
      eventType === "MUTATION_COMMITTED" ||
      eventType === "EXECUTION_FAILED"
    ) {
      const content = summary
        ? `[${eventType}] ${summary}`
        : `[${eventType}] ${frame.correlation_id.slice(0, 8)}`;
      appendMessage({
        id: `ledger-${frame.sequence_id ?? frame.recorded_at}-${frame.correlation_id}`,
        role: "news_ai",
        author: stripTerminalControls(frame.agent_role ?? "News AI"),
        content,
        timestamp: frame.recorded_at,
        sequence_id: frame.sequence_id ?? undefined,
        task_id: frame.correlation_id,
        agent_id: frame.agent_role ? stripTerminalControls(frame.agent_role) : undefined,
      });
    }
  }

  const VERBOSITY_ORDER: readonly TranscriptVerbosity[] = [
    "compact",
    "normal",
    "detailed",
    "debug",
  ];

  function setTranscriptVerbosity(level: TranscriptVerbosity): void {
    setState("transcriptVerbosity", level);
  }

  function cycleTranscriptVerbosity(): TranscriptVerbosity {
    const idx = VERBOSITY_ORDER.indexOf(state.transcriptVerbosity);
    const next = VERBOSITY_ORDER[(idx + 1) % VERBOSITY_ORDER.length] ?? "normal";
    setState("transcriptVerbosity", next);
    return next;
  }

  function setExecutionState(execState: ExecutionState, detail?: string): void {
    const wasBusy = isBusyExecutionState(state.executionState);
    const nowBusy = isBusyExecutionState(execState);
    setState("executionState", execState);
    if (nowBusy && !wasBusy) {
      setState("executionStartedAt", Date.now());
    } else if (!nowBusy && execState !== "waiting_approval") {
      setState("executionStartedAt", null);
    }
    if (detail !== undefined) {
      setState("executionDetail", detail);
    } else if (execState === "ready" || execState === "completed") {
      setState("executionDetail", "");
    }
  }

  function setLastFailedPrompt(prompt: string | null): void {
    setState("lastFailedPrompt", prompt);
  }

  function appendMessageDelta(id: string, delta: string): void {
    const idx = state.messages.findIndex((m) => m.id === id);
    if (idx === -1) return;
    setState("messages", idx, "content", (prev) => prev + delta);
    if (!state.messages[idx]?.streaming) {
      setState("messages", idx, "streaming", true);
    }
  }

  function finalizeStreamingMessage(
    id: string,
    patch: Partial<TranscriptMessage>,
  ): void {
    const idx = state.messages.findIndex((m) => m.id === id);
    if (idx === -1) return;
    setState("messages", idx, {
      ...patch,
      streaming: false,
    });
  }

  function openDiffView(): void {
    setState("viewTier", "diff");
    setState("sessionTitle", "Diff Review");
    setState("status", "active_agent", "Diff Reviewer");
  }

  function setDiffSnapshot(snapshot: GitDiffSnapshot | null): void {
    setState("diffSnapshot", snapshot);
    setState("diffStale", false);
  }

  function setDiffScope(scope: DiffScope): void {
    setState("diffScope", scope);
  }

  function setDiffLoading(loading: boolean): void {
    setState("diffLoading", loading);
  }

  function setDiffError(error: string | null): void {
    setState("diffError", error);
  }

  function toggleReviewedDiffPath(path: string): void {
    setState("reviewedDiffPaths", (prev) => {
      if (prev.includes(path)) {
        return prev.filter((p) => p !== path);
      }
      const next = [...prev, path];
      return next.length > MAX_REVIEWED_DIFF_PATHS
        ? next.slice(next.length - MAX_REVIEWED_DIFF_PATHS)
        : next;
    });
  }

  function openMonitorView(): void {
    setState("viewTier", "monitor");
    setState("sessionTitle", "Agent Monitor");
    setState("status", "active_agent", "Monitor");
  }

  function setMonitoringSummary(summary: MonitoringSummaryResponse | null): void {
    setState("monitoringSummary", summary);
  }

  function setMonitoringLoading(loading: boolean): void {
    setState("monitoringLoading", loading);
  }

  function setMonitoringError(error: string | null): void {
    setState("monitoringError", error);
  }

  function setCompactingContext(compacting: boolean): void {
    setState("compactingContext", compacting);
  }

  let notifSeq = 0;
  function pushNotification(
    level: NotificationLevel,
    title: string,
    detail?: string,
  ): NotificationItem {
    const timestamp = new Date().toISOString().slice(11, 19);
    const lastIdx = state.notifications.length - 1;
    const last = lastIdx >= 0 ? state.notifications[lastIdx] : undefined;
    if (
      last &&
      !last.read &&
      last.level === level &&
      last.title === title &&
      last.detail === detail
    ) {
      const nextCount = (last.count ?? 1) + 1;
      setState("notifications", lastIdx, {
        count: nextCount,
        timestamp,
      });
      return state.notifications[lastIdx]!;
    }

    notifSeq += 1;
    const item: NotificationItem = {
      id: `notif-${Date.now()}-${notifSeq}`,
      level,
      title,
      detail,
      timestamp,
      read: false,
      count: 1,
    };
    setState("notifications", (prev) => {
      const next = [...prev, item];
      return next.length > MAX_NOTIFICATIONS
        ? next.slice(next.length - MAX_NOTIFICATIONS)
        : next;
    });
    if (level === "error") {
      setState("errorNotificationHistory", (prev) => {
        const next = [...prev, item];
        return next.length > MAX_ERROR_HISTORY
          ? next.slice(next.length - MAX_ERROR_HISTORY)
          : next;
      });
    }
    return item;
  }

  function markNotificationRead(id: string): void {
    const idx = state.notifications.findIndex((item) => item.id === id);
    if (idx !== -1) {
      setState("notifications", idx, "read", true);
    }
  }

  function dismissNotification(id: string): void {
    setState("notifications", (prev) => prev.filter((item) => item.id !== id));
  }

  function clearNotifications(): void {
    setState("notifications", []);
  }

  let queueSeq = 0;
  function enqueuePrompt(
    text: string,
    attachments?: AttachmentItem[],
  ): QueuedPromptItem {
    queueSeq += 1;
    const item: QueuedPromptItem = {
      id: `queue-${Date.now()}-${queueSeq}`,
      text,
      createdAt: new Date().toISOString().slice(11, 19),
      attachments: attachments && attachments.length > 0 ? [...attachments] : undefined,
    };
    setState("promptQueue", (prev) => {
      const next = [...prev, item];
      return next.length > MAX_PROMPT_QUEUE
        ? next.slice(next.length - MAX_PROMPT_QUEUE)
        : next;
    });
    return item;
  }

  function updateQueuedPrompt(id: string, text: string): void {
    const idx = state.promptQueue.findIndex((item) => item.id === id);
    if (idx !== -1) {
      setState("promptQueue", idx, "text", text);
    }
  }

  function removeQueuedPrompt(id: string): void {
    setState("promptQueue", (prev) => prev.filter((item) => item.id !== id));
  }

  function moveQueuedPrompt(id: string, direction: "up" | "down"): void {
    setState("promptQueue", (prev) => {
      const idx = prev.findIndex((item) => item.id === id);
      if (idx === -1) return prev;
      const targetIdx = direction === "up" ? idx - 1 : idx + 1;
      if (targetIdx < 0 || targetIdx >= prev.length) return prev;
      const next = prev.slice();
      const [moved] = next.splice(idx, 1);
      if (!moved) return prev;
      next.splice(targetIdx, 0, moved);
      return next;
    });
  }

  function popNextQueuedPrompt(): QueuedPromptItem | null {
    const first = state.promptQueue[0];
    if (!first) return null;
    setState("promptQueue", (prev) => prev.slice(1));
    return first;
  }

  function clearPromptQueue(): void {
    setState("promptQueue", []);
  }

  return {
    state,
    setState,
    appendMessage,
    setMessages,
    addAttachment,
    removeAttachment,
    clearAttachments,
    applyLedgerEvent,
    setViewTier,
    setActiveModal,
    openModal,
    closeModal,
    clearModals,
    openConfirm,
    setTheme,
    setCustomCommands,
    setSearchHighlightMessageId,
    toggleBookmarkMessage,
    setCompactMode,
    setSidebarActiveTab,
    setDiffStale,
    selectTask,
    selectSubAgent,
    setTaskLedger,
    cycleFocus,
    toggleSidebar,
    setTranscriptVerbosity,
    cycleTranscriptVerbosity,
    setExecutionState,
    setLastFailedPrompt,
    appendMessageDelta,
    finalizeStreamingMessage,
    openDiffView,
    setDiffSnapshot,
    setDiffScope,
    setDiffLoading,
    setDiffError,
    toggleReviewedDiffPath,
    openMonitorView,
    setMonitoringSummary,
    setMonitoringLoading,
    setMonitoringError,
    setCompactingContext,
    pushNotification,
    markNotificationRead,
    dismissNotification,
    clearNotifications,
    enqueuePrompt,
    updateQueuedPrompt,
    removeQueuedPrompt,
    moveQueuedPrompt,
    popNextQueuedPrompt,
    clearPromptQueue,
  };
}
