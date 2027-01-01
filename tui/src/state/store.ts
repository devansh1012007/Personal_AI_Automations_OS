import { createStore } from "solid-js/store";
import type {
  ActiveModal,
  AttachmentItem,
  ConnectionStatus,
  ControlPlaneStatus,
  DashboardTaskEntry,
  LedgerEventFrame,
  LedgerEventView,
  TranscriptMessage,
  ViewTier,
} from "../bridge/types.ts";

export type FocusedPane = "transcript" | "composer" | "sidebar";

export interface ControlPlaneState {
  status: ControlPlaneStatus;
  connectionStatus: ConnectionStatus;
  sessionId: string | null;
  sessionTitle: string;
  messages: TranscriptMessage[];
  activeProgress: {
    taskId: string;
    label: string;
    phase: string;
    percent: number;
  } | null;
  attachments: AttachmentItem[];
  tasks: DashboardTaskEntry[];
  activeTaskId: string | null;
  activeSubAgentId: string | null;
  taskLedgers: Record<string, LedgerEventView[]>;
  viewTier: ViewTier;
  activeModal: ActiveModal;
  focusedPane: FocusedPane;
  sidebarVisible: boolean;
  autoFollow: boolean;
  lastSeq: number;
  statusMessage: string;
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

const MAX_MESSAGES = 500;
const MAX_CACHED_TASK_LEDGERS = 20;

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
    focusedPane: "composer",
    sidebarVisible: true,
    autoFollow: true,
    lastSeq: 0,
    statusMessage: "",
  };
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

  function addAttachment(item: AttachmentItem): void {
    setState("attachments", (prev) => {
      if (prev.some((existing) => existing.id === item.id || existing.path === item.path)) {
        return prev;
      }
      return [...prev, item];
    });
  }

  function removeAttachment(id: string): void {
    setState("attachments", (prev) => prev.filter((item) => item.id !== id));
  }

  function setViewTier(tier: ViewTier): void {
    setState("viewTier", tier);
  }

  function setActiveModal(modal: ActiveModal): void {
    setState("activeModal", modal);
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
    setState("taskLedgers", (prev) => {
      const next: Record<string, LedgerEventView[]> = { ...prev, [taskId]: events };
      const keys = Object.keys(next);
      if (keys.length > MAX_CACHED_TASK_LEDGERS) {
        const overflow = keys.length - MAX_CACHED_TASK_LEDGERS;
        for (let i = 0; i < overflow; i++) {
          const evictKey = keys[i];
          if (evictKey && evictKey !== taskId) {
            delete next[evictKey];
          }
        }
      }
      return next;
    });
  }

  function cycleFocus(): void {
    const order = state.sidebarVisible
      ? FOCUS_ORDER
      : FOCUS_ORDER.filter((pane) => pane !== "sidebar");
    const currentIndex = order.indexOf(state.focusedPane);
    const nextPane = order[(currentIndex + 1) % order.length] ?? "composer";
    setState("focusedPane", nextPane);
  }

  function toggleSidebar(): void {
    const next = !state.sidebarVisible;
    setState("sidebarVisible", next);
    if (!next && state.focusedPane === "sidebar") {
      setState("focusedPane", "composer");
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

    if (eventType === "AWAITING_HUMAN_ATTESTATION") {
      const question =
        typeof payload.question === "string"
          ? payload.question
          : typeof payload.reason === "string"
            ? payload.reason
            : "Human approval required";
      const role =
        frame.agent_role ??
        (typeof payload.role === "string" ? payload.role : "operator");
      let added = false;
      const existingTask = state.tasks.find((t) => t.task_id === frame.correlation_id);
      if (!existingTask) {
        added = true;
      } else {
        setState("tasks", (prev) =>
          prev.map((task) => {
            if (task.task_id !== frame.correlation_id) return task;
            const isDup = task.pending_questions.some(
              (q) =>
                q.question === question &&
                (q.asked_at === frame.recorded_at || q.role === role),
            );
            if (isDup) return task;
            added = true;
            const nextQuestion: Record<string, unknown> = {
              ...payload,
              question,
              role,
              asked_at: frame.recorded_at,
            };
            return {
              ...task,
              pending_questions: [...task.pending_questions, nextQuestion],
              updated_at: frame.recorded_at,
            };
          }),
        );
      }
      if (added) {
        setState("status", "pending_gates_count", (count) => count + 1);
      }
      setState("statusMessage", `Gate pending for ${frame.correlation_id.slice(0, 8)}`);
    } else if (
      eventType === "HUMAN_ATTESTATION_RECORDED" ||
      eventType === "GATE_CLEARED"
    ) {
      let clearedCount = 0;
      const existingTask = state.tasks.find((t) => t.task_id === frame.correlation_id);
      if (existingTask) {
        clearedCount = existingTask.pending_questions.length;
        setState("tasks", (prev) =>
          prev.map((task) =>
            task.task_id === frame.correlation_id
              ? {
                  ...task,
                  pending_questions: [],
                  updated_at: frame.recorded_at,
                }
              : task,
          ),
        );
      } else {
        clearedCount = 1;
      }
      if (clearedCount > 0) {
        setState("status", "pending_gates_count", (count) =>
          Math.max(0, count - clearedCount),
        );
      }
      setState("statusMessage", `Gate resolved for ${frame.correlation_id.slice(0, 8)}`);
    } else if (eventType === "TASK_REQUESTED") {
      const goal =
        typeof payload.goal === "string"
          ? payload.goal
          : `Task ${frame.correlation_id.slice(0, 8)}`;
      const exists = state.tasks.some((t) => t.task_id === frame.correlation_id);
      if (!exists) {
        setState("tasks", (prev) => [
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
        ]);
        setState("status", "active_tasks_count", (count) => count + 1);
      }
    } else if (eventType === "PLAN_COMPILED") {
      setState("tasks", (prev) =>
        prev.map((task) =>
          task.task_id === frame.correlation_id
            ? { ...task, phase: "planned", updated_at: frame.recorded_at }
            : task,
        ),
      );
      setState("activeProgress", {
        taskId: frame.correlation_id,
        label:
          typeof payload.summary === "string"
            ? payload.summary
            : `Plan compiled for ${frame.correlation_id.slice(0, 8)}`,
        phase: "planned",
        percent: 25,
      });
    } else if (eventType === "MUTATION_COMMITTED") {
      setState("tasks", (prev) =>
        prev.map((task) =>
          task.task_id === frame.correlation_id
            ? {
                ...task,
                phase: "completed",
                status: "completed",
                updated_at: frame.recorded_at,
              }
            : task,
        ),
      );
      setState("activeProgress", null);
    } else if (eventType === "EXECUTION_FAILED") {
      setState("tasks", (prev) =>
        prev.map((task) =>
          task.task_id === frame.correlation_id
            ? {
                ...task,
                phase: "failed",
                status: "failed",
                updated_at: frame.recorded_at,
              }
            : task,
        ),
      );
      setState("activeProgress", null);
      setState("statusMessage", `Execution failed: ${frame.correlation_id.slice(0, 8)}`);
    }

    const summary =
      typeof payload.summary === "string"
        ? payload.summary
        : typeof payload.message === "string"
          ? payload.message
          : typeof payload.goal === "string"
            ? payload.goal
            : "";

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
        author: frame.agent_role ?? "News AI",
        content,
        timestamp: frame.recorded_at,
      });
    }
  }

  return {
    state,
    setState,
    appendMessage,
    addAttachment,
    removeAttachment,
    applyLedgerEvent,
    setViewTier,
    setActiveModal,
    selectTask,
    selectSubAgent,
    setTaskLedger,
    cycleFocus,
    toggleSidebar,
  };
}
