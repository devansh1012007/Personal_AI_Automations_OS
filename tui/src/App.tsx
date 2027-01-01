import {
  createEffect,
  createMemo,
  createSignal,
  Match,
  onCleanup,
  onMount,
  Show,
  Switch,
  untrack,
  type Component,
} from "solid-js";
import type { ScrollBoxRenderable, TextareaRenderable } from "@opentui/core";
import {
  useKeyboard,
  useSelectionHandler,
  useTerminalDimensions,
} from "@opentui/solid";
import type { ControlPlaneClient } from "./bridge/client";
import {
  isBusyExecutionState,
  type ActiveModal,
  type DashboardTaskEntry,
  type DiffScope,
  type LedgerEventView,
  type PlanStepItem,
  type ProvidersCatalogResponse,
  type ProviderUpsertRequest,
  type SendTurnResponse,
  type SettingsSchemaResponse,
  type SubAgentSummary,
  type TranscriptMessage,
  type TranscriptVerbosity,
  type ViewTier,
} from "./bridge/types";
import {
  expandCustomCommandTemplate,
  loadCustomSlashCommands,
} from "./commands/custom_loader";
import {
  SLASH_COMMANDS,
  parseSlashInput,
  setCustomCommands as registerCustomCommands,
  type SlashCommandDef,
} from "./commands/registry";
import { ComposerEngine, type VimMode } from "./composer/engine";
import { resolveKeyAction } from "./keymap/bindings";
import {
  createControlPlaneStore,
  type ControlPlaneState,
} from "./state/store";
import {
  computeBreakpoint,
  computeResponsiveTier,
  listThemes,
  setActiveTheme,
  THEME,
  type ThemeName,
} from "./theme/palette";
import { classifyError } from "./utils/errors";
import { stripTerminalControls } from "./utils/sanitize";
import { copyWithFeedback, detectTerminalCapabilities, resetTerminalTitle, setTerminalTitle } from "./utils/terminal_caps";
import { CommandPaletteModal } from "./components/CommandPaletteModal";
import { ComposerShell, type SkillCatalogEntry } from "./components/ComposerShell";
import { ConfirmModal } from "./components/ConfirmModal";
import { HeaderBar } from "./components/HeaderBar";
import { HelpModal } from "./components/HelpModal";
import { ModelModal } from "./components/ModelModal";
import { NotificationCenter } from "./components/NotificationCenter";
import { ProgressBanner } from "./components/ProgressBanner";
import { PromptQueueBar } from "./components/PromptQueueBar";
import { SearchModal } from "./components/SearchModal";
import {
  SessionPickerModal,
  type SessionPickerItem,
} from "./components/SessionPickerModal";
import {
  SessionTimelineBar,
  type SessionTimelineMilestone,
} from "./components/SessionTimelineBar";
import { SettingsModal } from "./components/SettingsModal";
import { SidebarPane } from "./components/SidebarPane";
import { StatusFooter } from "./components/StatusFooter";
import { SubAgentPickerModal } from "./components/SubAgentPickerModal";
import { ThemePickerModal } from "./components/ThemePickerModal";
import { WhichKeyOverlay, type WhichKeyId } from "./components/WhichKeyOverlay";
import { NewsAiView } from "./views/NewsAiView";
import { DashboardView } from "./views/DashboardView";
import { TaskPlannerView } from "./views/TaskPlannerView";
import { SubAgentView } from "./views/SubAgentView";
import { DiffViewerView } from "./views/DiffViewerView";
import {
  AgentMonitorView,
  type MonitorAgentEntry,
  type MonitorContextStats,
  type MonitorEventEntry,
  type MonitorProcessEntry,
} from "./views/AgentMonitorView";

export interface AppProps {
  initialState?: Partial<ControlPlaneState>;
  client?: ControlPlaneClient;
  onExit?: () => void;
}

const SHELL_TIMEOUT_MS = 10_000;
const SHELL_OUTPUT_LIMIT = 4_000;

const SELF_MANAGED_ESC_MODALS: ReadonlySet<ActiveModal> = new Set<ActiveModal>([
  "model",
  "settings",
  "theme",
  "confirm",
  "sessions",
  "search",
  "help",
  "which-key",
  "palette",
  "sub_agent_picker",
]);

let idSeq = 0;
function nextId(prefix: string): string {
  idSeq += 1;
  return `${prefix}-${idSeq}`;
}

function nowTimestamp(): string {
  return new Date().toISOString().slice(11, 19);
}

function truncateOutput(text: string, limit = SHELL_OUTPUT_LIMIT): string {
  if (text.length <= limit) return text;
  return `${text.slice(0, limit)}\n... [truncated ${text.length - limit} chars]`;
}

function extractWorkspaceFiles(payload: Record<string, unknown>): string[] {
  const candidates = Array.isArray(payload.files)
    ? payload.files
    : Array.isArray(payload.items)
      ? payload.items
      : [];
  const out: string[] = [];
  for (const item of candidates) {
    if (typeof item === "string") {
      out.push(item);
    } else if (item && typeof item === "object" && typeof (item as { path?: unknown }).path === "string") {
      out.push((item as { path: string }).path);
    }
  }
  return out;
}

function extractSkillsCatalog(payload: Record<string, unknown>): SkillCatalogEntry[] {
  const candidates = Array.isArray(payload.skills)
    ? payload.skills
    : Array.isArray(payload.items)
      ? payload.items
      : [];
  const out: SkillCatalogEntry[] = [];
  for (const item of candidates) {
    if (typeof item === "string") {
      out.push({ name: item });
    } else if (item && typeof item === "object") {
      const rec = item as { name?: unknown; id?: unknown; description?: unknown };
      const name = typeof rec.name === "string" ? rec.name : typeof rec.id === "string" ? rec.id : "";
      if (name) {
        out.push({
          name,
          description: typeof rec.description === "string" ? rec.description : undefined,
        });
      }
    }
  }
  return out;
}

function slugifyGoal(goal: string): string {
  return goal
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
}

function matchTaskByRoute(
  tasks: DashboardTaskEntry[],
  slug: string,
): DashboardTaskEntry | undefined {
  const normalized = slug.toLowerCase().trim();
  if (!normalized) return undefined;
  let prefixMatch: DashboardTaskEntry | undefined;
  let goalExactMatch: DashboardTaskEntry | undefined;
  let goalSubMatch: DashboardTaskEntry | undefined;
  for (const t of tasks) {
    const idLower = t.task_id.toLowerCase();
    if (idLower === normalized) return t;
    if (!prefixMatch && idLower.startsWith(normalized)) {
      prefixMatch = t;
    }
    const goalSlug = slugifyGoal(t.goal);
    if (!goalExactMatch && goalSlug === normalized) {
      goalExactMatch = t;
    } else if (!goalSubMatch && goalSlug.includes(normalized)) {
      goalSubMatch = t;
    }
  }
  return prefixMatch ?? goalExactMatch ?? goalSubMatch;
}

function normalizePlanStepStatus(raw: unknown): PlanStepItem["status"] {
  const s = typeof raw === "string" ? raw.toLowerCase() : "";
  if (s === "completed" || s === "done" || s === "passed") return "completed";
  if (s === "running" || s === "in_progress" || s === "active") return "running";
  if (s === "failed" || s === "error") return "failed";
  return "pending";
}

function normalizeSubAgentStatus(raw: unknown): SubAgentSummary["status"] {
  const s = typeof raw === "string" ? raw.toLowerCase() : "";
  if (s === "completed" || s === "done" || s === "passed") return "completed";
  if (s === "running" || s === "in_progress" || s === "active") return "running";
  if (s === "waiting" || s === "awaiting" || s === "pending") return "waiting";
  if (s === "failed" || s === "error") return "failed";
  return "idle";
}

function extractPlanStepsFromLedger(events: LedgerEventView[]): PlanStepItem[] {
  const stepsByIndex = new Map<number, PlanStepItem>();
  for (const ev of events) {
    const payload = ev.payload ?? {};
    if (ev.event_type === "PLAN_COMPILED" && Array.isArray(payload.steps)) {
      payload.steps.forEach((rawStep, idx) => {
        if (typeof rawStep === "string") {
          stepsByIndex.set(idx, {
            index: idx,
            title: rawStep,
            status: "pending",
          });
        } else if (rawStep && typeof rawStep === "object") {
          const rec = rawStep as Record<string, unknown>;
          const stepIndex = typeof rec.index === "number" ? rec.index : idx;
          const title =
            typeof rec.title === "string"
              ? rec.title
              : typeof rec.description === "string"
                ? rec.description
                : typeof rec.goal === "string"
                  ? rec.goal
                  : `Step ${stepIndex + 1}`;
          stepsByIndex.set(stepIndex, {
            index: stepIndex,
            title,
            status: normalizePlanStepStatus(rec.status),
            agentRole:
              typeof rec.agent_role === "string"
                ? rec.agent_role
                : typeof rec.role === "string"
                  ? rec.role
                  : undefined,
          });
        }
      });
    } else if (typeof payload.step_index === "number") {
      const idx = payload.step_index;
      const existing = stepsByIndex.get(idx) ?? {
        index: idx,
        title:
          typeof payload.step_title === "string"
            ? payload.step_title
            : `Step ${idx + 1}`,
        status: "pending" as const,
      };
      if (ev.event_type.includes("COMPLETED") || ev.event_type === "MUTATION_COMMITTED") {
        existing.status = "completed";
      } else if (ev.event_type.includes("FAILED") || ev.event_type === "EXECUTION_FAILED") {
        existing.status = "failed";
      } else if (ev.event_type.includes("STARTED") || ev.event_type.includes("DISPATCH")) {
        existing.status = "running";
      }
      if (ev.agent_role) {
        existing.agentRole = ev.agent_role;
      }
      stepsByIndex.set(idx, existing);
    }
  }
  return Array.from(stepsByIndex.values()).sort((a, b) => a.index - b.index);
}

function extractSubAgentsFromLedger(
  events: LedgerEventView[],
  task: DashboardTaskEntry | null,
): SubAgentSummary[] {
  const byId = new Map<string, SubAgentSummary>();

  for (const ev of events) {
    const payload = ev.payload ?? {};
    const rawId =
      typeof payload.sub_agent_id === "string"
        ? payload.sub_agent_id
        : typeof payload.agent_id === "string"
          ? payload.agent_id
          : typeof payload.target_id === "string"
            ? payload.target_id
            : ev.agent_role && ev.agent_role !== "planner" && ev.agent_role !== "news_ai"
              ? ev.agent_role
              : null;

    if (!rawId) continue;

    const existing = byId.get(rawId) ?? {
      id: rawId,
      role:
        ev.agent_role ??
        (typeof payload.to_role === "string" ? payload.to_role : rawId),
      status: "idle" as const,
      summary: "",
      stepsCompleted: 0,
      totalSteps: 1,
      toolCalls: [],
      lastUpdated: ev.recorded_at,
    };

    existing.lastUpdated = ev.recorded_at;
    if (typeof payload.summary === "string") {
      existing.summary = payload.summary;
    } else if (typeof payload.detail === "string") {
      existing.summary = payload.detail;
    } else if (typeof payload.message === "string") {
      existing.summary = payload.message;
    } else if (!existing.summary) {
      existing.summary = ev.event_type;
    }

    if (typeof payload.status === "string") {
      existing.status = normalizeSubAgentStatus(payload.status);
    } else if (ev.event_type.includes("FAILED")) {
      existing.status = "failed";
    } else if (ev.event_type.includes("AWAITING")) {
      existing.status = "waiting";
    } else if (ev.event_type.includes("COMPLETED") || ev.event_type === "MUTATION_COMMITTED") {
      existing.status = "completed";
      existing.stepsCompleted = Math.max(existing.stepsCompleted, 1);
    } else if (ev.event_type.includes("DISPATCH") || ev.event_type.includes("STARTED")) {
      existing.status = "running";
    }

    if (typeof payload.tool_name === "string") {
      if (!existing.toolCalls) {
        existing.toolCalls = [];
      }
      existing.toolCalls.push({
        id: `tc-${ev.sequence_id ?? ev.recorded_at}-${rawId}`,
        tool_name: payload.tool_name,
        status: ev.event_type.includes("FAILED") ? "error" : "success",
        summary: existing.summary,
        collapsed: true,
      });
    }

    byId.set(rawId, existing);
  }

  // Do not fabricate placeholder worker-1..N entries when the ledger has no real sub-agent events.
  void task;
  return Array.from(byId.values());
}

function extractTaskMessages(events: LedgerEventView[]): TranscriptMessage[] {
  return events.map((ev, idx) => {
    const payload = ev.payload ?? {};
    const rawText =
      typeof payload.summary === "string"
        ? payload.summary
        : typeof payload.message === "string"
          ? payload.message
          : typeof payload.detail === "string"
            ? payload.detail
            : typeof payload.goal === "string"
              ? payload.goal
              : JSON.stringify(payload);
    const text = stripTerminalControls(rawText);
    const roleLower = (ev.agent_role ?? "").toLowerCase();
    const role: TranscriptMessage["role"] =
      roleLower === "planner"
        ? "planner"
        : roleLower && roleLower !== "news_ai" && roleLower !== "system"
          ? "sub_agent"
          : "system";
    return {
      id: `task-ev-${ev.sequence_id ?? idx}`,
      role,
      author: stripTerminalControls(ev.agent_role ?? "Planner"),
      content: `[${ev.event_type}] ${text}`,
      timestamp: ev.recorded_at,
    };
  });
}

function formatHelpMessage(): string {
  const controlPlane = SLASH_COMMANDS.filter((c) => c.category === "control_plane")
    .map((c) => `  ${c.name.padEnd(14)} ${c.description}`)
    .join("\n");
  const cliQuick = SLASH_COMMANDS.filter((c) => c.actionType === "cli_dispatch")
    .slice(0, 14)
    .map((c) => `  ${c.name.padEnd(14)} ${c.description}`)
    .join("\n");
  return [
    "Control-Plane Commands:",
    controlPlane,
    "",
    "CLI Quick Commands (via paa --help):",
    cliQuick,
    "",
    "Triggers: / command · @ file · ! shell · $ skill · # note",
    "Shortcuts: Ctrl+K palette · Ctrl+Z/Y undo/redo · Ctrl+S stash · Ctrl+G $EDITOR",
  ].join("\n");
}

async function readStreamLimited(
  reader: ReadableStreamDefaultReader<Uint8Array>,
  limit = SHELL_OUTPUT_LIMIT,
): Promise<string> {
  const decoder = new TextDecoder();
  let collected = "";
  let truncated = false;

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      if (value && value.byteLength > 0) {
        const chunk = decoder.decode(value, { stream: true });
        if (collected.length + chunk.length > limit) {
          collected += chunk.slice(0, limit - collected.length);
          truncated = true;
          try {
            await reader.cancel();
          } catch {
            // ignore
          }
          break;
        }
        collected += chunk;
      }
    }
  } catch {
    // Reader may be cancelled on timeout or cleanup.
  }

  const tail = decoder.decode();
  if (!truncated && tail) {
    if (collected.length + tail.length > limit) {
      collected += tail.slice(0, limit - collected.length);
      truncated = true;
    } else {
      collected += tail;
    }
  }

  const trimmed = collected.trimEnd();
  return truncated ? `${trimmed}\n... [output truncated at ${limit} chars]` : trimmed;
}

async function runShellCommand(
  command: string,
  activeProcs: Set<ReturnType<typeof Bun.spawn>>,
): Promise<{
  exitCode: number;
  stdout: string;
  stderr: string;
  durationMs: number;
  timedOut: boolean;
}> {
  const started = Date.now();
  const proc = Bun.spawn(["sh", "-c", command], {
    stdout: "pipe",
    stderr: "pipe",
  });
  activeProcs.add(proc);

  const stdoutReader = proc.stdout.getReader();
  const stderrReader = proc.stderr.getReader();

  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    try {
      proc.kill("SIGKILL");
    } catch {
      // ignore
    }
    void stdoutReader.cancel().catch(() => {});
    void stderrReader.cancel().catch(() => {});
  }, SHELL_TIMEOUT_MS);

  try {
    const [stdout, stderr, exitCode] = await Promise.all([
      readStreamLimited(stdoutReader, SHELL_OUTPUT_LIMIT),
      readStreamLimited(stderrReader, SHELL_OUTPUT_LIMIT),
      proc.exited,
    ]);
    return {
      exitCode: timedOut ? 124 : exitCode,
      stdout: truncateOutput(stripTerminalControls(stdout)),
      stderr: truncateOutput(stripTerminalControls(stderr)),
      durationMs: Date.now() - started,
      timedOut,
    };
  } finally {
    clearTimeout(timer);
    activeProcs.delete(proc);
  }
}

/**
 * Root OpenTUI SolidJS shell composing all 15 chrome elements in a responsive
 * Flexbox multi-pane layout (`compact` / `standard` / `wide`), Command Palette
 * (`Ctrl+K`), Full Composer, shell mode (`!`), and `paa --help` CLI dispatch.
 */
export const App: Component<AppProps> = (props) => {
  const store = createControlPlaneStore(props.initialState);
  const { state, setState } = store;

  const terminalCaps = detectTerminalCapabilities();
  const dimensions = useTerminalDimensions();
  const breakpoint = createMemo(() => computeBreakpoint(dimensions().width));
  const responsiveTier = createMemo(() =>
    computeResponsiveTier(dimensions().width, dimensions().height),
  );
  const compactChrome = createMemo(
    () => responsiveTier().heightTier === "minimal" || responsiveTier().heightTier === "compact" || responsiveTier().widthTier === "emergency",
  );

  const composerEngine = new ComposerEngine();
  const activeShellProcs = new Set<ReturnType<typeof Bun.spawn>>();
  const [composerValue, setComposerValue] = createSignal("");
  const [vimMode, setVimMode] = createSignal<VimMode>(composerEngine.vimMode);
  const [workspaceFiles, setWorkspaceFiles] = createSignal<string[]>([]);
  const [skillsCatalog, setSkillsCatalog] = createSignal<SkillCatalogEntry[]>([]);
  const [providersCatalog, setProvidersCatalog] =
    createSignal<ProvidersCatalogResponse | null>(null);
  const [providersLoading, setProvidersLoading] = createSignal(false);
  const [providersError, setProvidersError] = createSignal<string | null>(null);
  const [settingsSchema, setSettingsSchema] =
    createSignal<SettingsSchemaResponse | null>(null);
  const [settingsLoading, setSettingsLoading] = createSignal(false);
  const [settingsError, setSettingsError] = createSignal<string | null>(null);
  const [sessionsList, setSessionsList] = createSignal<SessionPickerItem[]>([]);
  const [sessionsLoading, setSessionsLoading] = createSignal(false);
  const [unseenMessagesCount, setUnseenMessagesCount] = createSignal(0);

  let scrollBoxEl: ScrollBoxRenderable | undefined;
  let textareaEl: TextareaRenderable | undefined;
  let prevMessagesLen = untrack(() => state.messages.length);
  const inFlightGateResolutions = new Set<string>();

  createEffect(() => {
    const len = state.messages.length;
    const following = state.autoFollow;
    if (following) {
      setUnseenMessagesCount(0);
    } else if (len > prevMessagesLen) {
      const delta = len - prevMessagesLen;
      setUnseenMessagesCount((prev) => prev + delta);
    }
    prevMessagesLen = len;
  });

  createEffect(() => {
    const execState = state.executionState;
    const model = state.status.active_model || "echo";
    setTerminalTitle(`paa · ${execState} · ${model}`);
  });

  const timelineMilestones = createMemo<SessionTimelineMilestone[]>(() => {
    const items: SessionTimelineMilestone[] = [];
    for (const msg of state.messages) {
      if (msg.failed || msg.severity === "error") {
        items.push({
          id: msg.id,
          label: msg.content || "Error",
          kind: "error",
        });
      } else if (msg.role === "user") {
        items.push({
          id: msg.id,
          label: msg.content || "Prompt",
          kind: "user",
        });
      }
    }
    for (const task of state.tasks) {
      if (
        task.status === "awaiting_approval" ||
        (Array.isArray(task.pending_questions) && task.pending_questions.length > 0)
      ) {
        items.push({
          id: task.task_id,
          label: task.goal || `Gate ${task.task_id.slice(0, 6)}`,
          kind: "approval",
        });
      }
    }
    return items.slice(-4);
  });

  const handleJumpToLatest = () => {
    setState("autoFollow", true);
    setUnseenMessagesCount(0);
    scrollBoxEl?.scrollBy(100_000);
  };

  let dashboardReqId = 0;
  let taskLedgerReqId = 0;
  let providersReqId = 0;
  let settingsReqId = 0;
  let statusReqId = 0;
  let diffReqId = 0;
  let sessionsReqId = 0;
  let diffBaseBranch: string | undefined = undefined;
  let pendingSessionPromise: Promise<string> | null = null;
  let activeTurnAbortController: AbortController | null = null;
  let activeStreamingMsgId: string | null = null;
  let activeTurnPrompt: string | null = null;
  let pendingDeltaBuffer = "";
  let pendingDeltaMsgId: string | null = null;
  let deltaFlushTimer: ReturnType<typeof setTimeout> | null = null;

  const flushPendingDelta = (targetMsgId?: string | null) => {
    if (deltaFlushTimer !== null) {
      clearTimeout(deltaFlushTimer);
      deltaFlushTimer = null;
    }
    const msgId = targetMsgId ?? pendingDeltaMsgId;
    if (pendingDeltaBuffer && msgId) {
      const chunk = pendingDeltaBuffer;
      pendingDeltaBuffer = "";
      store.appendMessageDelta(msgId, chunk);
    } else {
      pendingDeltaBuffer = "";
    }
    pendingDeltaMsgId = null;
  };

  const restoreDraftIfEmpty = (prompt: string) => {
    if (composerValue().trim().length === 0) {
      setComposerValue(prompt);
    }
  };

  const killActiveShellProcs = () => {
    for (const proc of activeShellProcs) {
      try {
        proc.kill("SIGKILL");
      } catch {
        // ignore
      }
    }
    activeShellProcs.clear();
  };

  const abortActiveTurn = () => {
    let didAbort = false;
    if (activeTurnAbortController) {
      const controller = activeTurnAbortController;
      activeTurnAbortController = null;
      controller.abort(new DOMException("Cancelled by user", "AbortError"));
      didAbort = true;
    }
    if (activeShellProcs.size > 0) {
      killActiveShellProcs();
      didAbort = true;
    }
    if (didAbort) {
      if (activeTurnPrompt) {
        store.setLastFailedPrompt(activeTurnPrompt);
      }
      if (activeStreamingMsgId) {
        const msgId = activeStreamingMsgId;
        flushPendingDelta(msgId);
        activeStreamingMsgId = null;
        store.finalizeStreamingMessage(msgId, {
          content: "Turn cancelled by user.",
          failed: true,
          severity: "warning",
          retryPrompt: activeTurnPrompt ?? undefined,
        });
      }
      store.setExecutionState("cancelled", "Stopped by user");
      setState("statusMessage", "Cancelled");
    }
  };

  onCleanup(() => {
    dashboardReqId += 1;
    taskLedgerReqId += 1;
    providersReqId += 1;
    settingsReqId += 1;
    statusReqId += 1;
    diffReqId += 1;
    sessionsReqId += 1;
    monitorReqId += 1;
    if (deltaFlushTimer !== null) {
      clearTimeout(deltaFlushTimer);
      deltaFlushTimer = null;
    }
    pendingDeltaBuffer = "";
    pendingDeltaMsgId = null;
    if (activeTurnAbortController) {
      activeTurnAbortController.abort();
      activeTurnAbortController = null;
    }
    killActiveShellProcs();
    resetTerminalTitle(process.stdout, terminalCaps);
  });

  const showSidebar = createMemo(
    () => breakpoint() !== "compact" && state.sidebarVisible,
  );

  // Prevent dangling focus on hidden SidebarPane when terminal shrinks to compact.
  createEffect(() => {
    if (!showSidebar() && state.focusedPane === "sidebar") {
      setState("focusedPane", "composer");
    }
  });
  const sidebarWidth = createMemo(() => (breakpoint() === "wide" ? 36 : 28));

  const activeTask = createMemo<DashboardTaskEntry | null>(
    () => state.tasks.find((t) => t.task_id === state.activeTaskId) ?? null,
  );
  const activeTaskLedger = createMemo<LedgerEventView[]>(() =>
    state.activeTaskId ? state.taskLedgers[state.activeTaskId] ?? [] : [],
  );
  const activePlanSteps = createMemo<PlanStepItem[]>(() =>
    extractPlanStepsFromLedger(activeTaskLedger()),
  );
  const activeSubAgents = createMemo<SubAgentSummary[]>(() => {
    if (
      state.activeModal !== "sub_agent_picker" &&
      state.viewTier !== "task" &&
      state.viewTier !== "sub_agent"
    ) {
      return [];
    }
    return extractSubAgentsFromLedger(activeTaskLedger(), activeTask());
  });
  const activeSubAgent = createMemo<SubAgentSummary | null>(
    () => activeSubAgents().find((sa) => sa.id === state.activeSubAgentId) ?? null,
  );
  const activeTaskMessages = createMemo<TranscriptMessage[]>(() =>
    extractTaskMessages(activeTaskLedger()),
  );
  const activeSubAgentMessages = createMemo<TranscriptMessage[]>(() => {
    const sa = activeSubAgent();
    if (!sa) return [];
    const target = sa.id.toLowerCase();
    const role = sa.role.toLowerCase();
    return activeTaskMessages().filter((msg) => {
      if (msg.agent_id) {
        return msg.agent_id.toLowerCase() === target;
      }
      const author = msg.author.toLowerCase();
      return author === target || author === role;
    });
  });

  const refreshDashboard = async () => {
    if (!props.client) return;
    const reqId = ++dashboardReqId;
    try {
      const dashboard = await props.client.getDashboard();
      if (reqId !== dashboardReqId) return;
      if (Array.isArray(dashboard.tasks)) {
        setState("tasks", dashboard.tasks);
      }
      if (typeof dashboard.pending_gates_count === "number") {
        setState("status", "pending_gates_count", dashboard.pending_gates_count);
      } else if (typeof dashboard.open_gates_count === "number") {
        setState("status", "pending_gates_count", dashboard.open_gates_count);
      }
      if (typeof dashboard.active_tasks_count === "number") {
        setState("status", "active_tasks_count", dashboard.active_tasks_count);
      }
    } catch {
      if (reqId === dashboardReqId) {
        setState("statusMessage", "Failed to refresh dashboard");
      }
    }
  };

  const openTask = async (taskId: string) => {
    store.selectTask(taskId);
    setState("statusMessage", `Opened task ${taskId.slice(0, 8)}`);
    if (!props.client) return;
    const reqId = ++taskLedgerReqId;
    try {
      const events = await props.client.getTaskLedger(taskId);
      if (reqId !== taskLedgerReqId) return;
      if (Array.isArray(events)) {
        store.setTaskLedger(taskId, events);
      }
    } catch (err) {
      if (reqId !== taskLedgerReqId) return;
      const msg = err instanceof Error ? err.message : String(err);
      setState("statusMessage", `Failed to load ledger for ${taskId.slice(0, 8)}: ${msg}`);
    }
  };

  const handleResolveGate = async (
    taskId: string,
    approved: boolean,
    note: string,
  ) => {
    if (inFlightGateResolutions.has(taskId)) {
      setState("statusMessage", `Gate resolution already in progress for ${taskId.slice(0, 8)}`);
      return;
    }
    if (!props.client) {
      setState("statusMessage", "Offline mode: cannot resolve gate");
      throw new Error("Offline mode: cannot resolve gate");
    }
    inFlightGateResolutions.add(taskId);
    try {
      await props.client.clearTaskGate(taskId, approved, note);
      setState(
        "statusMessage",
        `${approved ? "Approved" : "Rejected"} gate for ${taskId.slice(0, 8)}`,
      );
      await refreshDashboard();
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      const isConflict = /409|already resolved|conflict/i.test(msg);
      if (isConflict) {
        setState(
          "statusMessage",
          `Gate for ${taskId.slice(0, 8)} was already resolved — refreshed dashboard`,
        );
        void refreshDashboard();
        return;
      }
      setState("statusMessage", `Gate error: ${msg}`);
      throw err;
    } finally {
      inFlightGateResolutions.delete(taskId);
    }
  };

  const refreshProviders = async (probeLocal = false) => {
    if (!props.client) {
      setProvidersError("Offline mode: control plane not connected");
      return;
    }
    const reqId = ++providersReqId;
    setProvidersLoading(true);
    setProvidersError(null);
    try {
      const catalog = await props.client.getProviders(probeLocal);
      if (reqId !== providersReqId) return;
      setProvidersCatalog(catalog);
    } catch (err) {
      if (reqId !== providersReqId) return;
      const msg = err instanceof Error ? err.message : String(err);
      setProvidersError(msg);
      setState("statusMessage", `Failed to load providers: ${msg}`);
    } finally {
      if (reqId === providersReqId) {
        setProvidersLoading(false);
      }
    }
  };

  const refreshSettings = async () => {
    if (!props.client) {
      setSettingsError("Offline mode: control plane not connected");
      return;
    }
    const reqId = ++settingsReqId;
    setSettingsLoading(true);
    setSettingsError(null);
    try {
      const schema = await props.client.getSettingsSchema();
      if (reqId !== settingsReqId) return;
      setSettingsSchema(schema);
    } catch (err) {
      if (reqId !== settingsReqId) return;
      const msg = err instanceof Error ? err.message : String(err);
      setSettingsError(msg);
      setState("statusMessage", `Failed to load settings: ${msg}`);
    } finally {
      if (reqId === settingsReqId) {
        setSettingsLoading(false);
      }
    }
  };

  const refreshDiff = async (scope?: DiffScope, baseBranch?: string) => {
    const targetScope = scope ?? state.diffScope;
    const targetBaseBranch = baseBranch !== undefined ? baseBranch : diffBaseBranch;
    if (scope !== undefined) {
      store.setDiffScope(scope);
    }
    if (baseBranch !== undefined) {
      diffBaseBranch = baseBranch || undefined;
    }
    if (!props.client) {
      store.setDiffError("Offline mode: control plane not connected");
      return;
    }
    const reqId = ++diffReqId;
    store.setDiffLoading(true);
    store.setDiffError(null);
    try {
      const snap = await props.client.getGitDiff(targetScope, targetBaseBranch);
      if (reqId !== diffReqId) return;
      store.setDiffSnapshot(snap);
    } catch (err) {
      if (reqId !== diffReqId) return;
      const msg = err instanceof Error ? err.message : String(err);
      store.setDiffError(msg);
      setState("statusMessage", `Failed to load diff: ${msg}`);
    } finally {
      if (reqId === diffReqId) {
        store.setDiffLoading(false);
      }
    }
  };

  const handleRevertDiffFile = async (path: string) => {
    if (!props.client) {
      setState("statusMessage", "Offline mode: cannot revert file");
      throw new Error("Offline mode: cannot revert file");
    }
    const res = await props.client.revertGitFile(path);
    if (!res.reverted) {
      const errMsg = res.message || `Could not revert ${path}`;
      setState("statusMessage", errMsg);
      throw new Error(errMsg);
    }
    setState("statusMessage", res.message || `Reverted ${path}`);
    await refreshDiff();
  };

  let monitorReqId = 0;

  const isTurnBusy = (): boolean =>
    activeTurnAbortController !== null ||
    isBusyExecutionState(state.executionState);

  const refreshMonitoring = async () => {
    if (!props.client) {
      store.setMonitoringError("Offline mode: control plane not connected");
      return;
    }
    if (typeof props.client.getMonitoringSummary !== "function") {
      store.setMonitoringError("Monitoring endpoint not available");
      return;
    }
    const reqId = ++monitorReqId;
    store.setMonitoringLoading(true);
    store.setMonitoringError(null);
    try {
      const summary = await props.client.getMonitoringSummary(
        state.sessionId ?? undefined,
      );
      if (reqId !== monitorReqId) return;
      store.setMonitoringSummary(summary);
      if (summary.context) {
        setState("status", "context_tokens_used", summary.context.estimated_tokens);
        if (summary.context.limit_tokens > 0) {
          setState("status", "context_tokens_limit", summary.context.limit_tokens);
        }
      }
    } catch (err) {
      if (reqId !== monitorReqId) return;
      const msg = err instanceof Error ? err.message : String(err);
      store.setMonitoringError(msg);
      store.pushNotification("error", "Monitor refresh failed", msg);
      setState("statusMessage", `Monitor error: ${msg}`);
    } finally {
      if (reqId === monitorReqId) {
        store.setMonitoringLoading(false);
      }
    }
  };

  const handleCompactContext = async (keepRecent?: number) => {
    if (!props.client) {
      store.pushNotification(
        "warning",
        "Cannot compact offline",
        "Connect to the control plane before compacting session context.",
      );
      setState("statusMessage", "Offline mode: cannot compact context");
      return;
    }
    const sid = state.sessionId;
    if (!sid) {
      store.pushNotification(
        "info",
        "No active session",
        "Start a conversation before running /compact.",
      );
      setState("statusMessage", "No active session to compact");
      return;
    }
    if (typeof props.client.compactSession !== "function") {
      store.pushNotification("warning", "Compaction unavailable");
      return;
    }
    store.setCompactingContext(true);
    setState("statusMessage", "Compacting context...");
    try {
      const res = await props.client.compactSession(sid, keepRecent);
      if (res.compacted) {
        const detail = `Saved ~${res.saved_estimated_chars} chars (${res.original_turns} -> ${res.remaining_turns} turns).`;
        store.pushNotification("success", "Context compacted", detail);
        store.appendMessage({
          id: nextId("compact"),
          role: "system",
          author: "COMPACT",
          content: `Context compacted: ${detail}`,
          timestamp: nowTimestamp(),
        });
        setState("statusMessage", `Compacted: ${detail}`);
      } else {
        const detail = `Nothing to compact (${res.remaining_turns} turns remaining).`;
        store.pushNotification("info", "Context already compact", detail);
        store.appendMessage({
          id: nextId("compact"),
          role: "system",
          author: "COMPACT",
          content: detail,
          timestamp: nowTimestamp(),
        });
        setState("statusMessage", detail);
      }
      if (state.viewTier === "monitor") {
        void refreshMonitoring();
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      store.pushNotification("error", "Compaction failed", msg);
      setState("statusMessage", `Compact error: ${msg}`);
    } finally {
      store.setCompactingContext(false);
    }
  };

  const monitorAgents = createMemo<MonitorAgentEntry[]>(() => {
    const summary = state.monitoringSummary;
    if (summary && summary.agents.length > 0) {
      return summary.agents.map((a) => ({
        id: a.id,
        taskId: a.task_id || a.id,
        name: a.name,
        status: a.status,
        updatedAt: a.updated_at,
        pendingGatesCount: a.pending_gates.length,
      }));
    }
    if (summary) {
      return [];
    }
    return state.tasks.map((t) => ({
      id: t.task_id,
      taskId: t.task_id,
      name: t.goal,
      status: t.status,
      updatedAt: t.updated_at,
      pendingGatesCount: t.pending_questions.length,
    }));
  });

  const monitorProcesses = createMemo<MonitorProcessEntry[]>(() => {
    const summary = state.monitoringSummary;
    if (!summary) return [];
    return summary.processes.map((p) => ({
      pid: p.pid,
      command: p.command,
      status: p.status,
      started_at: p.started_at ?? "",
    }));
  });

  const monitorEvents = createMemo<MonitorEventEntry[]>(() => {
    const items: MonitorEventEntry[] = [];
    if (state.monitoringError) {
      items.push({
        id: "monitor-error",
        level: "error",
        title: "Monitoring error",
        message: state.monitoringError,
        timestamp: nowTimestamp(),
      });
    }
    for (let i = state.notifications.length - 1; i >= 0; i--) {
      const n = state.notifications[i]!;
      items.push({
        id: n.id,
        level: n.level === "success" ? "info" : n.level,
        title: n.title,
        message: n.detail ?? n.title,
        timestamp: n.timestamp,
      });
    }
    return items;
  });

  const monitorContextStats = createMemo<MonitorContextStats>(() => {
    const summary = state.monitoringSummary;
    if (summary) {
      return {
        tokensUsed: summary.context.estimated_tokens,
        tokensLimit: summary.context.limit_tokens,
        turnsCount: summary.context.turn_count,
        changedFilesCount: summary.changed_files_count,
        estimatedUsd: summary.cost.estimated_usd,
        compacting: state.compactingContext,
      };
    }
    return {
      tokensUsed: state.status.context_tokens_used,
      tokensLimit: state.status.context_tokens_limit,
      turnsCount: state.messages.length,
      changedFilesCount: 0,
      estimatedUsd: null,
      compacting: state.compactingContext,
    };
  });

  const handleSelectModel = async (
    providerId: string,
    modelId: string,
    persist = true,
  ) => {
    if (!props.client) {
      setState("statusMessage", "Offline mode: cannot select model");
      throw new Error("Offline mode: cannot select model");
    }
    try {
      const res = await props.client.selectModel(providerId, modelId, persist);
      setState("status", "active_provider", res.active_provider);
      setState("status", "active_model", res.active_model);
      setState(
        "statusMessage",
        `Active model: ${res.active_provider}/${res.active_model}${res.persisted ? " (saved)" : ""}`,
      );
      await refreshProviders(false);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setState("statusMessage", `Model select error: ${msg}`);
      throw err;
    }
  };

  const handleUpsertProvider = async (payload: ProviderUpsertRequest) => {
    if (!props.client) {
      setState("statusMessage", "Offline mode: cannot save provider");
      throw new Error("Offline mode: cannot save provider");
    }
    try {
      const summary = await props.client.upsertProvider(payload);
      setState("statusMessage", `Saved provider ${summary.id}`);
      await refreshProviders(false);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setState("statusMessage", `Provider save error: ${msg}`);
      throw err;
    }
  };

  const handleRemoveProvider = async (providerId: string) => {
    if (!props.client) {
      setState("statusMessage", "Offline mode: cannot remove provider");
      throw new Error("Offline mode: cannot remove provider");
    }
    try {
      await props.client.removeProvider(providerId);
      setState("statusMessage", `Removed provider ${providerId}`);
      await refreshProviders(false);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setState("statusMessage", `Provider remove error: ${msg}`);
      throw err;
    }
  };

  const handleProbeProvider = async (providerId: string) => {
    if (!props.client) {
      setState("statusMessage", "Offline mode: cannot probe provider");
      throw new Error("Offline mode: cannot probe provider");
    }
    try {
      const res = await props.client.probeProvider(providerId);
      setState(
        "statusMessage",
        res.reachable
          ? `Probe OK: ${providerId} (${res.models.length} models, ${Math.round(res.latency_ms)}ms)`
          : `Probe failed: ${providerId}${res.error ? ` (${res.error})` : ""}`,
      );
      return res;
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setState("statusMessage", `Probe error: ${msg}`);
      throw err;
    }
  };

  const handlePreviewSettings = async (updates: Record<string, unknown>) => {
    if (!props.client) {
      setState("statusMessage", "Offline mode: cannot preview settings");
      throw new Error("Offline mode: cannot preview settings");
    }
    try {
      return await props.client.previewSettings(updates);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setState("statusMessage", `Settings preview error: ${msg}`);
      throw err;
    }
  };

  const handleApplySettings = async (
    updates: Record<string, unknown>,
    persist: boolean,
  ) => {
    if (!props.client) {
      setState("statusMessage", "Offline mode: cannot apply settings");
      throw new Error("Offline mode: cannot apply settings");
    }
    try {
      const res = await props.client.applySettings(updates, persist);
      if (Object.keys(res.errors).length === 0) {
        const restartNote =
          res.requires_restart.length > 0
            ? ` (restart required: ${res.requires_restart.join(", ")})`
            : "";
        setState(
          "statusMessage",
          `Applied ${res.applied.length} setting(s)${res.persisted ? " (saved)" : ""}${restartNote}`,
        );
        const statusId = ++statusReqId;
        const seqAtStart = state.lastSeq;
        await Promise.all([
          refreshSettings(),
          props.client
            .getStatus()
            .then((status) => {
              if (statusId === statusReqId) {
                if (state.lastSeq > seqAtStart) {
                  setState("status", {
                    ...status,
                    active_tasks_count: state.status.active_tasks_count,
                    pending_gates_count: state.status.pending_gates_count,
                  });
                } else {
                  setState("status", status);
                }
              }
            })
            .catch(() => {}),
        ]);
      } else {
        setState(
          "statusMessage",
          `Settings validation failed (${Object.keys(res.errors).length} error(s))`,
        );
      }
      return res;
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setState("statusMessage", `Settings apply error: ${msg}`);
      throw err;
    }
  };

  const handleResetSetting = async (fieldName: string) => {
    if (!props.client) {
      setState("statusMessage", "Offline mode: cannot reset setting");
      throw new Error("Offline mode: cannot reset setting");
    }
    try {
      await props.client.resetSetting(fieldName);
      setState("statusMessage", `Reset setting ${fieldName}`);
      await refreshSettings();
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setState("statusMessage", `Settings reset error: ${msg}`);
      throw err;
    }
  };

  const refreshSessions = async () => {
    if (!props.client) {
      setSessionsList([]);
      return;
    }
    const reqId = ++sessionsReqId;
    setSessionsLoading(true);
    try {
      const sessions = await props.client.listSessions();
      if (reqId !== sessionsReqId) return;
      setSessionsList(
        sessions.map((s) => ({
          session_id: s.session_id,
          title: s.name ?? undefined,
          updated_at: s.created_at ?? undefined,
          turn_count: s.turns_completed,
        })),
      );
    } catch (err) {
      if (reqId !== sessionsReqId) return;
      const msg = err instanceof Error ? err.message : String(err);
      setState("statusMessage", `Failed to load sessions: ${msg}`);
    } finally {
      if (reqId === sessionsReqId) {
        setSessionsLoading(false);
      }
    }
  };

  const handleSelectSession = async (sessionId: string) => {
    store.closeModal();
    if (isTurnBusy()) {
      abortActiveTurn();
    }
    if (!props.client) {
      setState("sessionId", sessionId);
      setState("statusMessage", `Selected session ${sessionId.slice(0, 8)}`);
      return;
    }
    try {
      setState("statusMessage", `Loading session ${sessionId.slice(0, 8)}...`);
      const detail = await props.client.getSession(sessionId);
      const mapped: TranscriptMessage[] = (detail.events ?? []).map((ev, idx) => {
        const payload = ev.payload ?? {};
        const rawText =
          typeof payload.message === "string"
            ? payload.message
            : typeof payload.reply === "string"
              ? payload.reply
              : typeof payload.content === "string"
                ? payload.content
                : typeof payload.summary === "string"
                  ? payload.summary
                  : JSON.stringify(payload);
        const roleLower = (ev.role ?? "").toLowerCase();
        const role: TranscriptMessage["role"] =
          roleLower === "user"
            ? "user"
            : roleLower === "assistant"
              ? "assistant"
              : roleLower === "news_ai"
                ? "news_ai"
                : "system";
        return {
          id: `sess-${sessionId}-${ev.sequence_id ?? idx}`,
          role,
          author: stripTerminalControls(ev.role ?? (role === "user" ? "YOU" : "PAA")),
          content: stripTerminalControls(rawText),
          timestamp: ev.recorded_at,
        };
      });
      setState("sessionId", detail.session.session_id);
      setState("sessionTitle", detail.session.name || detail.session.session_id.slice(0, 12));
      store.setMessages(mapped);
      store.clearAttachments();
      store.setLastFailedPrompt(null);
      store.setViewTier("news_ai");
      setState("statusMessage", `Resumed session: ${detail.session.name || sessionId.slice(0, 8)}`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setState("statusMessage", `Failed to load session: ${msg}`);
    }
  };

  const handleNewSession = () => {
    store.closeModal();
    if (isTurnBusy()) {
      abortActiveTurn();
    }
    setState("sessionId", null);
    setState("sessionTitle", "News AI");
    store.setMessages([]);
    store.clearAttachments();
    store.setLastFailedPrompt(null);
    store.setSearchHighlightMessageId(null);
    store.setExecutionState("ready");
    store.setViewTier("news_ai");
    setState("statusMessage", "Started new session");
  };

  const handleWhichKeyTrigger = (key: WhichKeyId) => {
    // Replace which-key on the stack so the trailing onClose doesn't pop the newly opened modal.
    if (state.activeModal === "which-key") {
      store.closeModal();
    }
    switch (key) {
      case "s":
        store.openModal("sessions");
        setState("statusMessage", "Sessions picker opened");
        break;
      case "d":
        store.openDiffView();
        setState("statusMessage", "Opened Diff Review");
        void refreshDiff();
        break;
      case "a":
        store.openMonitorView();
        setState("statusMessage", "Opened Agent Monitor");
        void refreshMonitoring();
        break;
      case "m":
        store.openModal("model");
        setState("statusMessage", "Model selector opened");
        break;
      case "p":
        store.openModal("settings");
        setState("statusMessage", "Settings opened");
        break;
      case "t":
        store.openModal("theme");
        setState("statusMessage", "Theme picker opened");
        break;
      case "f":
        store.openModal("search");
        setState("statusMessage", "Search opened");
        break;
      case "c":
        store.openModal("palette");
        setState("statusMessage", "Command palette open");
        break;
      case "n":
        handleSelectTier("news_ai");
        break;
      case "?":
        store.openModal("help");
        setState("statusMessage", "Help opened");
        break;
    }
  };

  const loadWorkspaceCustomCommands = (repoRoot: string) => {
    try {
      const cmds = loadCustomSlashCommands(repoRoot);
      store.setCustomCommands(cmds);
      registerCustomCommands(cmds);
    } catch {
      // Safe non-throwing fallback when command directories are missing/unreadable.
    }
  };

  createEffect(() => {
    const repoRoot = state.status.repo_root;
    loadWorkspaceCustomCommands(repoRoot || process.cwd());
  });

  createEffect(() => {
    const modal = state.activeModal;
    if (modal === "model") {
      if (untrack(() => providersCatalog() === null && !providersLoading())) {
        void refreshProviders(false);
      }
    } else if (modal === "settings") {
      if (untrack(() => settingsSchema() === null && !settingsLoading())) {
        void refreshSettings();
      }
    } else if (modal === "sessions") {
      if (untrack(() => !sessionsLoading())) {
        void refreshSessions();
      }
    }
  });

  // Sync terminal selection to clipboard via OSC-52.
  useSelectionHandler((selection) => {
    const text = selection.getSelectedText();
    if (text) {
      const result = copyWithFeedback(text);
      setState("statusMessage", result.ok ? result.message : "Copy failed");
    }
  });

  // Global keyboard shortcuts wired through @opentui/keymap.
  useKeyboard((key) => {
    if (key.defaultPrevented) return;
    if (key.ctrl && key.name === "c") {
      if (state.activeModal !== "none") {
        store.closeModal();
        setState("statusMessage", "Closed modal");
        return;
      }
      if (activeTurnAbortController !== null || activeShellProcs.size > 0) {
        abortActiveTurn();
        return;
      }
      if (composerValue().trim().length > 0) {
        setComposerValue("");
        setState("statusMessage", "Cleared draft — press Ctrl+C again to exit");
        return;
      }
      props.client?.disconnect();
      props.onExit?.();
      return;
    }

    if (key.name === "escape" && state.activeModal === "none") {
      if (activeTurnAbortController !== null || activeShellProcs.size > 0) {
        abortActiveTurn();
        return;
      }
    }

    const keyName =
      key.sequence === "?" && !key.ctrl && !key.meta ? "?" : key.name;
    const action = resolveKeyAction(
      {
        name: keyName,
        ctrl: key.ctrl,
        shift: key.shift,
        meta: key.meta,
        super: key.super,
      },
      {
        activeModal: state.activeModal,
        focusedPane: state.focusedPane,
        composerEmpty: composerValue().trim().length === 0,
      },
    );

    if (!action) return;

    // Ignore all global actions except close_modal (and open_palette when not in confirm dialog).
    if (
      state.activeModal !== "none" &&
      action !== "close_modal" &&
      !(action === "open_palette" && state.activeModal !== "confirm")
    ) {
      return;
    }

    switch (action) {
      case "toggle_sidebar":
        store.toggleSidebar();
        break;
      case "cycle_focus":
        store.cycleFocus();
        break;
      case "scroll_up":
        scrollBoxEl?.scrollBy(-6);
        setState("autoFollow", false);
        break;
      case "scroll_down":
        scrollBoxEl?.scrollBy(6);
        break;
      case "view_dashboard":
        store.setViewTier("dashboard");
        setState("sessionTitle", "Dashboard");
        setState("status", "active_agent", "Control Plane");
        setState("statusMessage", "Switched to Dashboard");
        break;
      case "view_news_ai":
        store.setViewTier("news_ai");
        setState("statusMessage", "Switched to News AI");
        break;
      case "open_palette":
        store.openModal("palette");
        setState("statusMessage", "Command palette open");
        break;
      case "open_sessions":
        store.openModal("sessions");
        setState("statusMessage", "Sessions picker opened");
        break;
      case "open_search":
        store.openModal("search");
        setState("statusMessage", "Search opened");
        break;
      case "open_help":
        store.openModal("help");
        setState("statusMessage", "Help opened");
        break;
      case "open_which_key":
        store.openModal("which-key");
        setState("statusMessage", "Leader menu (Ctrl+X)");
        break;
      case "open_model":
        store.openModal("model");
        setState("statusMessage", "Model selector requested");
        break;
      case "open_settings":
        store.openModal("settings");
        setState("statusMessage", "Settings requested");
        break;
      case "close_modal":
        if (!SELF_MANAGED_ESC_MODALS.has(state.activeModal)) {
          store.closeModal();
        }
        break;
    }
  });

  // Focus composer textarea whenever focusedPane moves to "composer" and no modal is open.
  createEffect(() => {
    if (state.activeModal !== "none") return;
    if (state.focusedPane === "composer") {
      textareaEl?.focus();
    } else if (state.focusedPane === "transcript") {
      scrollBoxEl?.focus();
    }
  });

  // Connect live control-plane client if provided (otherwise stay in offline/demo mode).
  onMount(() => {
    const client = props.client;
    if (!client) return;

    client.connectStream(
      (frame) => {
        if (frame.type === "ledger.event") {
          store.applyLedgerEvent(frame);
        } else if (frame.type === "stream.gap") {
          setState("statusMessage", `Stream gap: ${frame.dropped} dropped`);
        }
      },
      (status) => {
        setState("connectionStatus", status);
      },
    );

    const seqAtStart = state.lastSeq;
    void client
      .getStatus()
      .then((status) => {
        if (state.lastSeq > seqAtStart) {
          setState("status", {
            ...status,
            active_tasks_count: state.status.active_tasks_count,
            pending_gates_count: state.status.pending_gates_count,
          });
        } else {
          setState("status", status);
        }
      })
      .catch(() => {
        setState("statusMessage", "Offline mode (control plane unreachable)");
      });

    void client
      .getDashboard()
      .then((dashboard) => {
        if (Array.isArray(dashboard.tasks)) {
          setState("tasks", dashboard.tasks);
        }
      })
      .catch(() => {});

    void client
      .listWorkspaceFiles(undefined, 100)
      .then((res) => {
        const files = extractWorkspaceFiles(res);
        if (files.length > 0) setWorkspaceFiles(files);
      })
      .catch(() => {});

    void client
      .getSkillsCatalog()
      .then((res) => {
        const skills = extractSkillsCatalog(res);
        if (skills.length > 0) setSkillsCatalog(skills);
      })
      .catch(() => {});

    onCleanup(() => {
      client.disconnect();
    });
  });

  const dispatchCliCommand = async (cmd: SlashCommandDef, args: string[]) => {
    const argv = [...(cmd.cliArgv ?? [cmd.name.replace(/^\/+/, "")]), ...args];
    const displayCmd = `paa ${argv.join(" ")}`;

    if (!props.client) {
      store.appendMessage({
        id: nextId("cli-offline"),
        role: "system",
        author: "CLI",
        content: `Offline mode: cannot dispatch \`${displayCmd}\` (no control-plane client connected).`,
        timestamp: nowTimestamp(),
        tool_cards: [
          {
            id: nextId("cli-card"),
            tool_name: displayCmd,
            status: "error",
            summary: "offline (no control-plane client)",
            collapsed: false,
          },
        ],
      });
      setState("statusMessage", `Offline: ${displayCmd}`);
      return;
    }

    setState("statusMessage", `Running ${displayCmd}...`);
    try {
      const res = await props.client.dispatchCli(argv);
      const outputParts: string[] = [];
      if (res.stdout?.trim()) outputParts.push(stripTerminalControls(res.stdout.trimEnd()));
      if (res.stderr?.trim()) outputParts.push(`[stderr]\n${stripTerminalControls(res.stderr.trimEnd())}`);
      const body = outputParts.length > 0 ? outputParts.join("\n") : "(no output)";
      const exitLabel = `exit=${res.exit_code}`;
      const truncatedNote = res.truncated ? " [truncated]" : "";

      store.appendMessage({
        id: nextId("cli"),
        role: "system",
        author: "CLI",
        content: `$ ${displayCmd} (${exitLabel}, ${res.duration_ms}ms)${truncatedNote}\n${body}`,
        timestamp: nowTimestamp(),
        tool_cards: [
          {
            id: nextId("cli-card"),
            tool_name: displayCmd,
            status: res.exit_code === 0 ? "success" : "error",
            summary: `${exitLabel} · ${body.slice(0, 120)}`,
            duration_ms: res.duration_ms,
            collapsed: true,
          },
        ],
      });
      setState("statusMessage", `${displayCmd} (${exitLabel})`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      store.appendMessage({
        id: nextId("cli-err"),
        role: "system",
        author: "CLI",
        content: `CLI dispatch error for \`${displayCmd}\`: ${msg}`,
        timestamp: nowTimestamp(),
        tool_cards: [
          {
            id: nextId("cli-card"),
            tool_name: displayCmd,
            status: "error",
            summary: msg,
            collapsed: false,
          },
        ],
      });
      setState("statusMessage", `CLI error: ${msg}`);
    }
  };

  const executeSlashCommand = async (cmd: SlashCommandDef, args: string[]) => {
    switch (cmd.name) {
      case "/dashboard":
        store.setViewTier("dashboard");
        setState("sessionTitle", "Dashboard");
        setState("status", "active_agent", "Control Plane");
        setState("statusMessage", "Switched to Dashboard");
        void refreshDashboard();
        return;
      case "/news":
        store.setViewTier("news_ai");
        setState("status", "active_agent", "News AI");
        setState("sessionTitle", "News AI");
        setState("statusMessage", "Switched to News AI");
        return;
      case "/diff": {
        const validScopes: readonly DiffScope[] = [
          "all",
          "unstaged",
          "staged",
          "last_turn",
        ];
        const rawFirst = args[0]?.trim() ?? "";
        const rawFirstLower = rawFirst.toLowerCase();
        let scope: DiffScope | undefined;
        let baseBranch: string | undefined;
        if (validScopes.includes(rawFirstLower as DiffScope)) {
          scope = rawFirstLower as DiffScope;
          baseBranch = args[1]?.trim() || undefined;
        } else if (rawFirst) {
          scope = "all";
          baseBranch = rawFirst;
        }
        store.openDiffView();
        setState("statusMessage", "Opened Diff Review");
        void refreshDiff(scope, baseBranch);
        return;
      }
      case "/monitor":
        store.openMonitorView();
        setState("statusMessage", "Opened Agent Monitor");
        void refreshMonitoring();
        return;
      case "/compact": {
        const rawKeep = args[0]?.trim();
        const parsedKeep = rawKeep ? Number.parseInt(rawKeep, 10) : undefined;
        const keepRecent =
          parsedKeep !== undefined && Number.isFinite(parsedKeep) && parsedKeep >= 0
            ? parsedKeep
            : undefined;
        await handleCompactContext(keepRecent);
        return;
      }
      case "/queue": {
        const sub = (args[0] ?? "").trim().toLowerCase();
        if (sub === "clear") {
          const count = state.promptQueue.length;
          store.clearPromptQueue();
          store.pushNotification(
            "info",
            "Prompt queue cleared",
            `Removed ${count} queued prompt${count === 1 ? "" : "s"}.`,
          );
          store.appendMessage({
            id: nextId("queue-clear"),
            role: "system",
            author: "QUEUE",
            content:
              count > 0
                ? `Cleared ${count} queued prompt${count === 1 ? "" : "s"}.`
                : "Prompt queue is already empty.",
            timestamp: nowTimestamp(),
          });
          setState("statusMessage", "Prompt queue cleared");
          return;
        }
        if (state.promptQueue.length === 0) {
          store.appendMessage({
            id: nextId("queue-list"),
            role: "system",
            author: "QUEUE",
            content: "Prompt queue is empty.",
            timestamp: nowTimestamp(),
          });
          setState("statusMessage", "Prompt queue is empty");
          return;
        }
        const lines = state.promptQueue.map(
          (item, idx) => `#${idx + 1}: ${item.text}`,
        );
        store.appendMessage({
          id: nextId("queue-list"),
          role: "system",
          author: "QUEUE",
          content: `Queued prompts (${state.promptQueue.length}):\n${lines.join("\n")}`,
          timestamp: nowTimestamp(),
        });
        setState("statusMessage", `${state.promptQueue.length} prompt(s) queued`);
        return;
      }
      case "/model":
        store.openModal("model");
        setState("statusMessage", "Model selector opened");
        return;
      case "/settings":
        store.openModal("settings");
        setState("statusMessage", "Settings opened");
        return;
      case "/sessions":
        store.openModal("sessions");
        setState("statusMessage", "Sessions picker opened");
        return;
      case "/search":
        store.openModal("search");
        setState("statusMessage", "Search opened");
        return;
      case "/theme": {
        const rawTheme = args[0]?.trim().toLowerCase() ?? "";
        if (rawTheme) {
          const matched = listThemes().find((t) => t.name === rawTheme);
          if (matched) {
            store.setTheme(matched.name as ThemeName);
            setState("statusMessage", `Theme: ${matched.name}`);
            return;
          }
          setState(
            "statusMessage",
            `Unknown theme "${rawTheme}". Available: ${listThemes().map((t) => t.name).join(", ")}`,
          );
        }
        store.openModal("theme");
        setState("statusMessage", "Theme picker opened");
        return;
      }
      case "/sub_agent":
        if (activeSubAgents().length > 0 || state.activeTaskId || state.tasks.some((t) => t.sub_agent_count > 0)) {
          store.openModal("sub_agent_picker");
          setState("statusMessage", "Sub-agent picker opened");
        } else {
          setState("statusMessage", "No active task with sub-agents. Select a task first.");
        }
        return;
      case "/clear":
        if (state.messages.length === 0) {
          setState("statusMessage", "Transcript is already empty");
          return;
        }
        store.openConfirm({
          title: "Clear transcript?",
          message: `Remove ${state.messages.length} message${state.messages.length === 1 ? "" : "s"} from the current session view?`,
          confirmLabel: "Clear",
          cancelLabel: "Cancel",
          danger: true,
          onConfirm: () => {
            setState("messages", []);
            store.setSearchHighlightMessageId(null);
            setState("statusMessage", "Transcript cleared");
          },
        });
        return;
      case "/quit":
        props.client?.disconnect();
        props.onExit?.();
        return;
      case "/help":
        store.openModal("help");
        setState("statusMessage", "Help opened");
        return;
      case "/vim": {
        const arg = (args[0] ?? "").toLowerCase();
        const nextMode: VimMode =
          arg === "on"
            ? "normal"
            : arg === "off"
              ? "off"
              : composerEngine.toggleVim();
        composerEngine.setVimMode(nextMode);
        setVimMode(nextMode);
        setState("statusMessage", `Vim mode: ${nextMode}`);
        return;
      }
      case "/stash": {
        const entry = composerEngine.stashPush();
        if (entry) {
          setComposerValue("");
          setState("statusMessage", `Stashed draft (${composerEngine.stashCount})`);
        } else {
          setState("statusMessage", "Nothing to stash");
        }
        return;
      }
      case "/stash-pop": {
        const entry = composerEngine.stashPop();
        if (entry) {
          setComposerValue(entry.text);
          setState("statusMessage", "Restored stashed draft");
        } else {
          setState("statusMessage", "Stash is empty");
        }
        return;
      }
      case "/editor": {
        const result = composerEngine.openExternalEditor();
        if (result.ok) {
          setComposerValue(result.text);
          setState("statusMessage", "Loaded draft from $EDITOR");
        } else {
          setState("statusMessage", `Editor failed: ${result.error ?? "unknown error"}`);
        }
        return;
      }
      case "/attach":
        if (args[0]) {
          const path = args[0];
          const label = path.replace(/\/+$/, "").split("/").pop() || path;
          store.addAttachment({
            id: nextId("att"),
            label,
            path,
            kind: "file",
          });
          setState("statusMessage", `Attached ${label}`);
        } else {
          setState("statusMessage", "Usage: /attach <path>");
        }
        return;
      case "/verbosity": {
        const raw = (args[0] ?? "").toLowerCase();
        const valid: readonly TranscriptVerbosity[] = [
          "compact",
          "normal",
          "detailed",
          "debug",
        ];
        if (!raw) {
          const next = store.cycleTranscriptVerbosity();
          setState("statusMessage", `Verbosity: ${next}`);
        } else if (valid.includes(raw as TranscriptVerbosity)) {
          store.setTranscriptVerbosity(raw as TranscriptVerbosity);
          setState("statusMessage", `Verbosity: ${raw}`);
        } else {
          setState(
            "statusMessage",
            "Usage: /verbosity [compact|normal|detailed|debug]",
          );
        }
        return;
      }
      case "/retry": {
        const prompt = state.lastFailedPrompt;
        if (!prompt) {
          setState("statusMessage", "Nothing to retry");
          return;
        }
        store.setExecutionState("retrying", "Retrying last prompt...");
        await handleSubmitTurn(prompt, { bypassQueue: true });
        return;
      }
      case "/task":
        if (args[0]) {
          const matched = matchTaskByRoute(state.tasks, args[0]);
          await openTask(matched ? matched.task_id : args[0]);
        } else {
          store.setViewTier("task");
          setState("statusMessage", "Switched to task view");
        }
        return;
      default:
        if (cmd.actionType === "custom_template" && cmd.customCommand) {
          const expanded = expandCustomCommandTemplate(cmd.customCommand, args);
          setState("statusMessage", `Running custom command ${cmd.name}`);
          await handleSubmitTurn(expanded, { isExpandedCustom: true });
          return;
        }
        if (cmd.actionType === "cli_dispatch") {
          await dispatchCliCommand(cmd, args);
          return;
        }
        setState("statusMessage", `Command not implemented: ${cmd.name}`);
    }
  };

  const handleShellCommand = async (rawCmd: string) => {
    const shellCmd = rawCmd.trim();
    if (!shellCmd) {
      setState("statusMessage", "Empty shell command");
      return;
    }

    store.appendMessage({
      id: nextId("user-sh"),
      role: "user",
      author: "YOU",
      content: `!${shellCmd}`,
      timestamp: nowTimestamp(),
    });

    setState("statusMessage", `Running !${shellCmd}...`);
    try {
      const result = await runShellCommand(shellCmd, activeShellProcs);
      const outputParts: string[] = [];
      if (result.stdout) outputParts.push(result.stdout);
      if (result.stderr) outputParts.push(`[stderr]\n${result.stderr}`);
      const body = outputParts.length > 0 ? outputParts.join("\n") : "(no output)";
      const statusLabel = result.timedOut
        ? `timeout (${SHELL_TIMEOUT_MS}ms)`
        : `exit=${result.exitCode}`;

      store.appendMessage({
        id: nextId("sh"),
        role: "system",
        author: "SHELL",
        content: `$ ${shellCmd} (${statusLabel}, ${result.durationMs}ms)\n${body}`,
        timestamp: nowTimestamp(),
        tool_cards: [
          {
            id: nextId("sh-card"),
            tool_name: `! ${shellCmd}`,
            status: result.exitCode === 0 ? "success" : "error",
            summary: `${statusLabel} · ${body.slice(0, 120)}`,
            duration_ms: result.durationMs,
            collapsed: true,
          },
        ],
      });
      setState("statusMessage", `Shell finished (${statusLabel})`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      store.appendMessage({
        id: nextId("sh-err"),
        role: "system",
        author: "SHELL",
        content: `Shell execution failed: ${msg}`,
        timestamp: nowTimestamp(),
        tool_cards: [
          {
            id: nextId("sh-card"),
            tool_name: `! ${shellCmd}`,
            status: "error",
            summary: msg,
            collapsed: false,
          },
        ],
      });
      setState("statusMessage", `Shell error: ${msg}`);
    }
  };

  const handleSteerQueuedPrompt = (id: string) => {
    const item = state.promptQueue.find((q) => q.id === id);
    if (!item) return;
    store.removeQueuedPrompt(id);
    if (isTurnBusy()) {
      abortActiveTurn();
    }
    store.pushNotification(
      "info",
      "Steering queued prompt",
      item.text.slice(0, 80),
    );
    void handleSubmitTurn(item.text, { bypassQueue: true });
  };

  const handleSubmitTurn = async (
    text: string,
    options?: { isExpandedCustom?: boolean; bypassQueue?: boolean },
  ) => {
    const trimmed = text.trim();
    if (!trimmed) return;

    setComposerValue("");

    // Shell trigger mode: !<command>
    if (!options?.isExpandedCustom && trimmed.startsWith("!")) {
      await handleShellCommand(trimmed.slice(1));
      return;
    }

    // Slash command & dynamic /<task_name> routing
    if (!options?.isExpandedCustom && trimmed.startsWith("/")) {
      const parsed = parseSlashInput(trimmed, state.customCommands);
      if (parsed.matchedDef) {
        await executeSlashCommand(parsed.matchedDef, parsed.args);
        return;
      }
      if (parsed.isTaskRoute) {
        const taskSlug = parsed.command.slice(1);
        const matched = matchTaskByRoute(state.tasks, taskSlug);
        const targetId = matched ? matched.task_id : taskSlug;
        await openTask(targetId);
        store.appendMessage({
          id: nextId("task-route"),
          role: "system",
          author: "ROUTER",
          content: matched
            ? `Routed to task: ${matched.goal} (${matched.task_id.slice(0, 8)})`
            : `Routed to task view: ${taskSlug}`,
          timestamp: nowTimestamp(),
        });
        return;
      }
    }

    // Queue normal prompts instead of dropping/blocking when a turn is already active.
    if (!options?.bypassQueue && isTurnBusy()) {
      store.enqueuePrompt(trimmed);
      const pos = state.promptQueue.length;
      store.pushNotification("info", `Queued prompt (#${pos})`, trimmed.slice(0, 80));
      setState("statusMessage", `Queued prompt (#${pos})`);
      return;
    }

    store.appendMessage({
      id: nextId("user"),
      role: "user",
      author: "YOU",
      content: trimmed,
      timestamp: nowTimestamp(),
    });

    if (!props.client) {
      setState("statusMessage", "Sent locally (offline/demo mode)");
      return;
    }

    // Tier 2 (/task) & Tier 3 (/sub_agent) direct chat routes via task correction.
    if (
      (state.viewTier === "task" || state.viewTier === "sub_agent") &&
      state.activeTaskId
    ) {
      const targetTaskId = state.activeTaskId;
      const correction =
        state.viewTier === "sub_agent" && state.activeSubAgentId
          ? `[sub_agent:${state.activeSubAgentId}] ${trimmed}`
          : trimmed;
      try {
        setState("statusMessage", "Sending task instruction...");
        await props.client.recordTaskCorrection(targetTaskId, correction);
        const events = await props.client.getTaskLedger(targetTaskId);
        if (Array.isArray(events)) {
          store.setTaskLedger(targetTaskId, events);
        }
        store.appendMessage({
          id: nextId("planner-ack"),
          role: state.viewTier === "sub_agent" ? "sub_agent" : "planner",
          author:
            state.viewTier === "sub_agent" && state.activeSubAgentId
              ? state.activeSubAgentId
              : "Planner",
          content: `Instruction recorded for ${targetTaskId.slice(0, 8)}.`,
          timestamp: nowTimestamp(),
        });
        setState("statusMessage", "Instruction recorded");
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        setComposerValue(trimmed);
        store.setLastFailedPrompt(trimmed);
        setState("statusMessage", `Correction error: ${msg}`);
      }
      return;
    }

    const attachments = state.attachments.map((a) => a.path);
    const abortController = new AbortController();
    activeTurnAbortController = abortController;
    activeTurnPrompt = trimmed;
    const streamingMsgId = nextId("assistant-stream");
    activeStreamingMsgId = streamingMsgId;
    const startedAt = Date.now();

    store.setExecutionState("connecting", "Connecting to session...");
    let shouldDequeueNext = false;

    try {
      let sid = state.sessionId;
      if (!sid) {
        if (!pendingSessionPromise) {
          const client = props.client;
          const title = state.sessionTitle;
          pendingSessionPromise = client
            .createSession(title)
            .then((created) => {
              setState("sessionId", created.session_id);
              return created.session_id;
            })
            .finally(() => {
              pendingSessionPromise = null;
            });
        }
        sid = await pendingSessionPromise;
      }

      if (abortController.signal.aborted) {
        return;
      }

      store.appendMessage({
        id: streamingMsgId,
        role: "assistant",
        author: state.status.active_agent || "PAA",
        content: "",
        timestamp: nowTimestamp(),
        streaming: true,
      });
      store.setExecutionState("thinking", "Waiting for response...");
      setState("statusMessage", "Sending turn...");

      let res: SendTurnResponse;
      if (typeof props.client.sendTurnStream === "function") {
        res = await props.client.sendTurnStream(sid, trimmed, {
          attachments: attachments.length > 0 ? attachments : undefined,
          signal: abortController.signal,
          onEvent: (ev) => {
            if (abortController.signal.aborted) return;
            switch (ev.type) {
              case "turn.started":
                store.setExecutionState("thinking", "Model thinking...");
                if (ev.attachment_warnings && ev.attachment_warnings.length > 0) {
                  store.appendMessage({
                    id: nextId("att-warn"),
                    role: "system",
                    author: "ATTACHMENTS",
                    content: ev.attachment_warnings.join("\n"),
                    timestamp: nowTimestamp(),
                    severity: "warning",
                  });
                }
                break;
              case "turn.state":
                store.setExecutionState(ev.state, ev.detail);
                break;
              case "turn.delta":
                store.setExecutionState("executing", "Streaming response...");
                pendingDeltaMsgId = streamingMsgId;
                pendingDeltaBuffer += stripTerminalControls(ev.delta);
                if (deltaFlushTimer === null) {
                  deltaFlushTimer = setTimeout(() => {
                    flushPendingDelta(streamingMsgId);
                  }, 32);
                }
                break;
              case "turn.completed":
                break;
              case "turn.error":
                store.setExecutionState("failed", ev.error);
                break;
            }
          },
        });
      } else {
        res = await props.client.sendTurn(
          sid,
          trimmed,
          attachments.length > 0 ? attachments : undefined,
          abortController.signal,
        );
      }

      flushPendingDelta(streamingMsgId);

      if (abortController.signal.aborted) {
        return;
      }

      const elapsedMs = res.duration_ms ?? Date.now() - startedAt;
      const finalContent = stripTerminalControls(
        res.reply || res.error || "(empty response)",
      );
      if (res.status === "failed" || (res.error && !res.reply)) {
        store.setLastFailedPrompt(trimmed);
        restoreDraftIfEmpty(trimmed);
        store.finalizeStreamingMessage(streamingMsgId, {
          id: `assistant-${res.turn_id}`,
          content: finalContent,
          duration_ms: elapsedMs,
          failed: true,
          severity: "error",
          errorDetails: classifyError(res.error ?? finalContent, "chat_turn"),
          retryPrompt: trimmed,
        });
        store.setExecutionState("failed", res.error ?? "Turn failed");
        setState("statusMessage", `Turn failed: ${res.error ?? "error"}`);
      } else {
        store.setLastFailedPrompt(null);
        // Clear attachments only once the turn succeeds so they aren't lost on retry or re-sent later.
        store.clearAttachments();
        store.finalizeStreamingMessage(streamingMsgId, {
          id: `assistant-${res.turn_id}`,
          content: finalContent,
          duration_ms: elapsedMs,
        });
        if (res.attachment_warnings && res.attachment_warnings.length > 0) {
          store.appendMessage({
            id: nextId("att-warn"),
            role: "system",
            author: "ATTACHMENTS",
            content: res.attachment_warnings.join("\n"),
            timestamp: nowTimestamp(),
            severity: "warning",
          });
        }
        store.setExecutionState("ready");
        setState("statusMessage", "Ready");
      }

      setState("status", "context_tokens_used", res.bundle_tokens);
      if (res.token_ceiling > 0) {
        setState("status", "context_tokens_limit", res.token_ceiling);
      }
      shouldDequeueNext = true;
    } catch (err) {
      const isAbort =
        abortController.signal.aborted ||
        (err instanceof Error && err.name === "AbortError");
      flushPendingDelta(streamingMsgId);
      if (isAbort) {
        store.setLastFailedPrompt(trimmed);
        restoreDraftIfEmpty(trimmed);
        if (activeStreamingMsgId === streamingMsgId) {
          store.finalizeStreamingMessage(streamingMsgId, {
            content: "Turn cancelled by user.",
            failed: true,
            severity: "warning",
            retryPrompt: trimmed,
          });
        }
        store.setExecutionState("cancelled", "Stopped by user");
        setState("statusMessage", "Cancelled");
      } else {
        const msg = err instanceof Error ? err.message : String(err);
        const classified = classifyError(msg, "chat_turn");
        store.setLastFailedPrompt(trimmed);
        restoreDraftIfEmpty(trimmed);
        const existingStreaming = state.messages.some((m) => m.id === streamingMsgId);
        if (existingStreaming) {
          store.finalizeStreamingMessage(streamingMsgId, {
            content: msg,
            failed: true,
            severity: "error",
            errorDetails: classified,
            retryPrompt: trimmed,
          });
        } else {
          store.appendMessage({
            id: nextId("turn-err"),
            role: "system",
            author: "ERROR",
            content: msg,
            timestamp: nowTimestamp(),
            failed: true,
            severity: "error",
            errorDetails: classified,
            retryPrompt: trimmed,
          });
        }
        store.setExecutionState("failed", msg);
        setState("statusMessage", `Turn error: ${msg}`);
      }
    } finally {
      if (activeTurnAbortController === abortController) {
        activeTurnAbortController = null;
      }
      if (activeStreamingMsgId === streamingMsgId) {
        activeStreamingMsgId = null;
      }
      if (activeTurnPrompt === trimmed) {
        activeTurnPrompt = null;
      }
      if (shouldDequeueNext && state.promptQueue.length > 0 && activeTurnAbortController === null) {
        const next = store.popNextQueuedPrompt();
        if (next) {
          void handleSubmitTurn(next.text, { bypassQueue: true });
        }
      }
    }
  };

  const handlePaletteExecute = (cmd: SlashCommandDef, rawQuery: string) => {
    store.closeModal();
    const trimmed = rawQuery.trimStart();
    const parsed = parseSlashInput(
      trimmed.startsWith("/") ? trimmed : `/${trimmed}`,
      state.customCommands,
    );
    const args = parsed.matchedDef?.name === cmd.name ? parsed.args : [];
    void executeSlashCommand(cmd, args);
  };

  const handleSelectTier = (tier: ViewTier) => {
    store.setViewTier(tier);
    if (tier === "news_ai") {
      setState("status", "active_agent", "News AI");
      setState("sessionTitle", "News AI");
    } else if (tier === "dashboard") {
      setState("sessionTitle", "Dashboard");
      setState("status", "active_agent", "Control Plane");
      void refreshDashboard();
    }
    setState("statusMessage", `View: ${tier}`);
  };

  return (
    <box
      flexDirection="column"
      width="100%"
      height="100%"
      backgroundColor={THEME.bg}
      overflow="hidden"
    >
      {/* Elements 1–7: HeaderBar */}
      <HeaderBar
        appName={state.status.app_name || "PAA"}
        version={state.status.version || "0.1.0"}
        connectionStatus={state.connectionStatus}
        project={state.status.project_name || "workspace"}
        branch={state.status.git_branch ?? "detached"}
        sessionTitle={state.sessionTitle}
        model={state.status.active_model}
        agent={state.status.active_agent}
        permission={state.status.permission_policy}
        breakpoint={breakpoint()}
        compactChrome={compactChrome()}
        onOpenModel={() => {
          store.openModal("model");
          setState("statusMessage", "Model selector opened");
        }}
        onToggleSidebar={() => store.toggleSidebar()}
      />

      {/* Middle Multi-Pane Region: Four-Tier Control-Plane Router + optional SidebarPane */}
      <box flexDirection="row" flexGrow={1} width="100%" overflow="hidden">
        <box flexDirection="column" flexGrow={1} height="100%" overflow="hidden">
          <Switch>
            <Match when={state.viewTier === "news_ai"}>
              <NewsAiView
                messages={state.messages}
                tasks={state.tasks}
                activeTasksCount={state.status.active_tasks_count}
                pendingGatesCount={state.status.pending_gates_count}
                onOpenDashboard={() => handleSelectTier("dashboard")}
                onSelectTask={(taskId) => void openTask(taskId)}
                focused={
                  state.focusedPane === "transcript" &&
                  state.activeModal === "none"
                }
                autoFollow={state.autoFollow}
                verbosity={state.transcriptVerbosity}
                searchHighlightMessageId={state.searchHighlightMessageId}
                compactChrome={compactChrome()}
                osc8Enabled={terminalCaps.supportsOsc8}
                onRetryPrompt={(prompt) => {
                  store.setExecutionState("retrying", "Retrying prompt...");
                  void handleSubmitTurn(prompt, { bypassQueue: true });
                }}
                onSwitchModel={() => {
                  store.openModal("model");
                  setState("statusMessage", "Model selector opened");
                }}
                onCopyMessage={() => setState("statusMessage", "Copied message (OSC-52)")}
                scrollBoxRef={(el) => {
                  scrollBoxEl = el;
                }}
              />
            </Match>
            <Match when={state.viewTier === "dashboard"}>
              <DashboardView
                tasks={state.tasks}
                selectedTaskId={state.activeTaskId}
                onSelectTask={(taskId) => setState("activeTaskId", taskId)}
                onOpenTaskPlanner={(taskId) => void openTask(taskId)}
                onResolveGate={handleResolveGate}
                onRefresh={() => void refreshDashboard()}
                focused={
                  state.focusedPane === "transcript" &&
                  state.activeModal === "none"
                }
                scrollBoxRef={(el) => {
                  scrollBoxEl = el;
                }}
              />
            </Match>
            <Match when={state.viewTier === "task"}>
              <TaskPlannerView
                task={activeTask()}
                planSteps={activePlanSteps()}
                subAgents={activeSubAgents()}
                messages={activeTaskMessages()}
                onOpenSubAgentPicker={() => {
                  store.openModal("sub_agent_picker");
                  setState("statusMessage", "Sub-agent picker opened");
                }}
                onSelectSubAgent={(subAgentId) => {
                  store.selectSubAgent(subAgentId);
                  setState("statusMessage", `Switched to sub-agent ${subAgentId}`);
                }}
                onBackToDashboard={() => handleSelectTier("dashboard")}
                focused={
                  state.focusedPane === "transcript" &&
                  state.activeModal === "none"
                }
                scrollBoxRef={(el) => {
                  scrollBoxEl = el;
                }}
              />
            </Match>
            <Match when={state.viewTier === "sub_agent"}>
              <SubAgentView
                task={activeTask()}
                subAgent={activeSubAgent()}
                messages={activeSubAgentMessages()}
                onBackToPlanner={() => {
                  if (state.activeTaskId) {
                    store.selectTask(state.activeTaskId);
                  } else {
                    store.setViewTier("task");
                  }
                  setState("statusMessage", "Returned to Task Planner");
                }}
                onSwitchSubAgent={() => {
                  store.openModal("sub_agent_picker");
                  setState("statusMessage", "Sub-agent picker opened");
                }}
                focused={
                  state.focusedPane === "transcript" &&
                  state.activeModal === "none"
                }
                scrollBoxRef={(el) => {
                  scrollBoxEl = el;
                }}
              />
            </Match>
            <Match when={state.viewTier === "diff"}>
              <DiffViewerView
                snapshot={state.diffSnapshot}
                loading={state.diffLoading}
                error={state.diffError}
                activeScope={state.diffScope}
                reviewedPaths={new Set(state.reviewedDiffPaths)}
                width={dimensions().width - (showSidebar() ? sidebarWidth() : 0)}
                focused={state.activeModal === "none"}
                stale={state.diffStale}
                onChangeScope={(scope) => {
                  store.setDiffScope(scope);
                  void refreshDiff(scope);
                }}
                onRefresh={() => void refreshDiff()}
                onToggleReviewed={(path) => store.toggleReviewedDiffPath(path)}
                onRevertFile={handleRevertDiffFile}
                onCopyText={(text, label) => {
                  const res = copyWithFeedback(text);
                  setState("statusMessage", res.ok ? `Copied ${label} (${res.lines}L)` : `Failed to copy ${label}`);
                }}
                onBack={() => {
                  store.setViewTier("news_ai");
                  setState("status", "active_agent", "News AI");
                  setState("sessionTitle", "News AI");
                  setState("statusMessage", "Switched to News AI");
                }}
              />
            </Match>
            <Match when={state.viewTier === "monitor"}>
              <AgentMonitorView
                agents={monitorAgents()}
                processes={monitorProcesses()}
                events={monitorEvents()}
                contextStats={monitorContextStats()}
                width={dimensions().width - (showSidebar() ? sidebarWidth() : 0)}
                focused={
                  state.focusedPane === "transcript" &&
                  state.activeModal === "none"
                }
                onRefresh={() => void refreshMonitoring()}
                onCompactContext={() => void handleCompactContext()}
                onOpenTask={(taskId) => void openTask(taskId)}
                onCopyEvent={(text) => {
                  const res = copyWithFeedback(text);
                  setState("statusMessage", res.ok ? res.message : "Failed to copy event");
                }}
                onBack={() => {
                  store.setViewTier("news_ai");
                  setState("status", "active_agent", "News AI");
                  setState("sessionTitle", "News AI");
                  setState("statusMessage", "Switched to News AI");
                }}
                scrollBoxRef={(el) => {
                  scrollBoxEl = el;
                }}
              />
            </Match>
          </Switch>
        </box>

        <Show when={showSidebar()}>
          <SidebarPane
            width={sidebarWidth()}
            activeTier={state.viewTier}
            activeTaskId={state.activeTaskId}
            tasks={state.tasks}
            pendingGatesCount={state.status.pending_gates_count}
            focused={
              state.focusedPane === "sidebar" && state.activeModal === "none"
            }
            activeTab={state.sidebarActiveTab}
            fileContentionCount={Object.keys(state.fileContentionMap).length}
            onSelectTab={(tab) => store.setSidebarActiveTab(tab)}
            onSelectTier={handleSelectTier}
            onSelectTask={(taskId) => void openTask(taskId)}
          />
        </Show>
      </box>

      {/* Scroll-follow & session timeline bar */}
      <SessionTimelineBar
        autoFollow={state.autoFollow}
        unseenCount={unseenMessagesCount()}
        milestones={timelineMilestones()}
        onJumpToLatest={handleJumpToLatest}
        onToggleFollow={() => {
          if (state.autoFollow) {
            setState("autoFollow", false);
          } else {
            handleJumpToLatest();
          }
        }}
        onJumpToMilestone={(id) => {
          const isTask = state.tasks.some((t) => t.task_id === id);
          if (isTask) {
            void openTask(id);
          } else {
            setState("autoFollow", false);
            setState("statusMessage", `Focused milestone ${id}`);
          }
        }}
      />

      {/* Non-blocking inline notifications */}
      <Show when={state.notifications.some((n) => !n.read)}>
        <NotificationCenter
          notifications={state.notifications}
          mode="inline"
          compact={compactChrome()}
          onDismiss={(id) => store.dismissNotification(id)}
          onClearAll={() => store.clearNotifications()}
        />
      </Show>

      {/* Element 10: Execution Progress Strip */}
      <ProgressBanner
        running={state.activeProgress !== null}
        activeTask={state.activeProgress?.label}
        phase={state.activeProgress?.phase}
        percent={state.activeProgress?.percent}
        completedSteps={state.activeProgress?.completedSteps}
        totalSteps={state.activeProgress?.totalSteps}
        hideWhenIdle={compactChrome()}
      />

      {/* Queued follow-up prompts bar */}
      <Show when={state.promptQueue.length > 0}>
        <PromptQueueBar
          queue={state.promptQueue}
          busy={isTurnBusy()}
          onMoveUp={(id) => store.moveQueuedPrompt(id, "up")}
          onMoveDown={(id) => store.moveQueuedPrompt(id, "down")}
          onRemove={(id) => store.removeQueuedPrompt(id)}
          onEdit={(id) => {
            const item = state.promptQueue.find((q) => q.id === id);
            if (!item) return;
            store.removeQueuedPrompt(id);
            setComposerValue(item.text);
            setState("focusedPane", "composer");
            setState("statusMessage", "Loaded queued prompt into composer");
          }}
          onSteerNow={handleSteerQueuedPrompt}
          onClearQueue={() => store.clearPromptQueue()}
        />
      </Show>

      {/* Elements 11–13: Full ComposerShell */}
      <ComposerShell
        value={composerValue()}
        attachments={state.attachments}
        focused={state.focusedPane === "composer" && state.activeModal === "none"}
        busy={isTurnBusy()}
        compactChrome={compactChrome()}
        workspaceFiles={workspaceFiles()}
        skillsCatalog={skillsCatalog()}
        customCommands={state.customCommands}
        engine={composerEngine}
        vimMode={vimMode()}
        onVimModeChange={setVimMode}
        onStatusMessage={(msg) => setState("statusMessage", msg)}
        onInput={setComposerValue}
        onSubmit={(text) => void handleSubmitTurn(text)}
        onRemoveAttachment={(id) => store.removeAttachment(id)}
        onRequestAttach={() => setState("statusMessage", "Use @<file> or /attach <path>")}
        textareaRef={(el) => {
          textareaEl = el;
        }}
      />

      {/* Elements 14–15: StatusFooter */}
      <StatusFooter
        tokensUsed={state.status.context_tokens_used}
        tokensLimit={state.status.context_tokens_limit}
        breakpoint={breakpoint()}
        pendingGatesCount={state.status.pending_gates_count}
        activeTasksCount={state.status.active_tasks_count}
        statusMessage={state.statusMessage}
        runtimeLabel="opentui/solid"
        executionState={state.executionState}
        executionDetail={state.executionDetail}
        executionStartedAt={state.executionStartedAt}
        verbosity={state.transcriptVerbosity}
        compactChrome={compactChrome()}
        queuedCount={state.promptQueue.length}
        onOpenGates={() => handleSelectTier("dashboard")}
        onStop={abortActiveTurn}
        onCycleVerbosity={() => {
          const next = store.cycleTranscriptVerbosity();
          setState("statusMessage", `Verbosity: ${next}`);
        }}
      />

      {/* Ctrl+K Interactive Command Palette */}
      <CommandPaletteModal
        visible={state.activeModal === "palette"}
        disabledReasons={{
          ...(!props.client
            ? {
                "/diff": "offline",
                "/monitor": "offline",
                "/compact": "offline",
                "/model": "offline",
                "/settings": "offline",
                "/sessions": "offline",
              }
            : {}),
          ...(!state.lastFailedPrompt ? { "/retry": "nothing to retry" } : {}),
        }}
        onExecute={handlePaletteExecute}
        onClose={() => store.closeModal()}
      />

      {/* /sub_agent Interactive Sub-Agent Picker */}
      <SubAgentPickerModal
        visible={state.activeModal === "sub_agent_picker"}
        taskLabel={activeTask()?.goal ?? state.sessionTitle}
        subAgents={activeSubAgents()}
        onSelect={(subAgent) => {
          store.closeModal();
          store.selectSubAgent(subAgent.id);
          setState("statusMessage", `Switched to sub-agent ${subAgent.role}`);
        }}
        onClose={() => store.closeModal()}
      />

      {/* /model (Ctrl+M) Model Selector & Provider Management Modal */}
      <ModelModal
        visible={state.activeModal === "model"}
        loading={providersLoading()}
        error={providersError()}
        activeProvider={state.status.active_provider}
        activeModel={state.status.active_model}
        catalog={providersCatalog()}
        onSelectModel={handleSelectModel}
        onUpsertProvider={handleUpsertProvider}
        onRemoveProvider={handleRemoveProvider}
        onProbeProvider={handleProbeProvider}
        onRefresh={() => refreshProviders(true)}
        onClose={() => store.closeModal()}
      />

      {/* /settings (Ctrl+,) Settings Studio Modal */}
      <SettingsModal
        visible={state.activeModal === "settings"}
        loading={settingsLoading()}
        error={settingsError()}
        schema={settingsSchema()}
        onPreview={handlePreviewSettings}
        onApply={handleApplySettings}
        onResetField={handleResetSetting}
        onRefresh={() => refreshSettings()}
        onClose={() => store.closeModal()}
      />

      {/* /sessions (Ctrl+O) Session Picker Modal */}
      <SessionPickerModal
        visible={state.activeModal === "sessions"}
        sessions={sessionsList()}
        activeSessionId={state.sessionId}
        loading={sessionsLoading()}
        onSelectSession={(id) => void handleSelectSession(id)}
        onNewSession={handleNewSession}
        onClose={() => store.closeModal()}
      />

      {/* /search (Ctrl+F) Transcript Search Modal */}
      <SearchModal
        visible={state.activeModal === "search"}
        messages={state.messages}
        onSelectMessage={(msgId) => {
          store.setSearchHighlightMessageId(msgId);
          store.closeModal();
          setState("statusMessage", `Highlighted message ${msgId}`);
        }}
        onClose={() => store.closeModal()}
      />

      {/* /help (F1 / ?) Help & Keyboard Shortcuts Modal */}
      <HelpModal
        visible={state.activeModal === "help"}
        onClose={() => store.closeModal()}
      />

      {/* /theme Theme Picker Modal */}
      <ThemePickerModal
        visible={state.activeModal === "theme"}
        currentTheme={state.activeTheme}
        onPreviewTheme={(themeId) => setActiveTheme(themeId)}
        onSelectTheme={(themeId) => {
          store.setTheme(themeId);
          store.closeModal();
          setState("statusMessage", `Theme: ${themeId}`);
        }}
        onClose={() => {
          setActiveTheme(state.activeTheme);
          store.closeModal();
        }}
      />

      {/* Ctrl+X Leader Key Overlay */}
      <WhichKeyOverlay
        visible={state.activeModal === "which-key"}
        onTrigger={handleWhichKeyTrigger}
        onClose={() => {
          if (state.activeModal === "which-key") {
            store.closeModal();
          }
        }}
      />

      {/* Reusable Confirm Dialog Modal (safe default focus on Cancel) */}
      <ConfirmModal
        visible={state.activeModal === "confirm" && state.confirmDialog !== null}
        title={state.confirmDialog?.title ?? "Confirm"}
        description={state.confirmDialog?.message ?? ""}
        confirmLabel={state.confirmDialog?.confirmLabel}
        cancelLabel={state.confirmDialog?.cancelLabel}
        destructive={state.confirmDialog?.danger ?? true}
        onConfirm={() => {
          const cb = state.confirmDialog?.onConfirm;
          store.closeModal();
          cb?.();
        }}
        onCancel={() => {
          const cb = state.confirmDialog?.onCancel;
          store.closeModal();
          cb?.();
        }}
      />
    </box>
  );
};
