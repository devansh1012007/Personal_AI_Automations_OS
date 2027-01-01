import {
  createMemo,
  createSelector,
  createSignal,
  For,
  onCleanup,
  Show,
  type Component,
} from "solid-js";
import type { ScrollBoxRenderable } from "@opentui/core";
import type {
  DashboardTaskEntry,
  TranscriptMessage,
  TranscriptVerbosity,
} from "../bridge/types";
import { ErrorPanel, WarningPanel } from "../components/ErrorWarningPanel";
import {
  copyToClipboardOsc52,
  filterToolCardsForVerbosity,
  formatDebugMetadata,
  shouldShowMessage,
  ToolCardView,
} from "../components/TranscriptPane";
import { THEME } from "../theme/palette";
import {
  collapseToSingleLine,
  stripTerminalControls,
} from "../utils/sanitize";

export interface NewsAiViewProps {
  messages: TranscriptMessage[];
  tasks: DashboardTaskEntry[];
  pendingGatesCount: number;
  onOpenDashboard?: () => void;
  onSelectTask?: (taskId: string) => void;
  focused?: boolean;
  autoFollow?: boolean;
  onCopyMessage?: (msg: TranscriptMessage) => void;
  scrollBoxRef?: (el: ScrollBoxRenderable) => void;
  verbosity?: TranscriptVerbosity;
  onRetryPrompt?: (prompt: string) => void;
}

type FeedFilterTab = "all" | "gates" | "tasks" | "chat";

interface TabDef {
  id: FeedFilterTab;
  label: string;
}

const FEED_TABS: ReadonlyArray<TabDef> = [
  { id: "all", label: "All" },
  { id: "gates", label: "Gates" },
  { id: "tasks", label: "Tasks" },
  { id: "chat", label: "Chat" },
];

const TASK_EVENT_MARKERS: ReadonlyArray<string> = [
  "[TASK_REQUESTED]",
  "[PLAN_COMPILED]",
  "[MUTATION_COMMITTED]",
  "[EXECUTION_FAILED]",
];

const GATE_EVENT_MARKER = "[AWAITING_HUMAN_ATTESTATION]";

interface ClassifiedMessage {
  msg: TranscriptMessage;
  isGate: boolean;
  isTask: boolean;
  isChat: boolean;
  badge: { label: string; color: string } | null;
}

function classifyMessage(msg: TranscriptMessage): ClassifiedMessage {
  const isGate = msg.content.includes(GATE_EVENT_MARKER);
  const isFail = msg.content.includes("[EXECUTION_FAILED]");
  const isCommit = msg.content.includes("[MUTATION_COMMITTED]");
  const isPlan = msg.content.includes("[PLAN_COMPILED]");
  const isRequested = msg.content.includes("[TASK_REQUESTED]");
  const isTask =
    isFail ||
    isCommit ||
    isPlan ||
    isRequested ||
    TASK_EVENT_MARKERS.some((marker) => msg.content.includes(marker));
  const isChat =
    msg.role === "user" || msg.role === "assistant" || msg.role === "news_ai";

  let badge: { label: string; color: string } | null = null;
  if (isGate) {
    badge = { label: "GATE", color: THEME.error };
  } else if (isFail) {
    badge = { label: "FAIL", color: THEME.error };
  } else if (isCommit) {
    badge = { label: "COMMIT", color: THEME.success };
  } else if (isPlan) {
    badge = { label: "PLAN", color: THEME.warning };
  } else if (isRequested) {
    badge = { label: "TASK", color: THEME.accent };
  }

  return { msg, isGate, isTask, isChat, badge };
}

function roleAccent(role: TranscriptMessage["role"]): string {
  switch (role) {
    case "user":
      return THEME.accent;
    case "assistant":
    case "news_ai":
      return THEME.success;
    case "planner":
    case "sub_agent":
      return THEME.warning;
    case "system":
    default:
      return THEME.textMuted;
  }
}

function shortTaskId(taskId: string): string {
  return taskId.slice(0, 8);
}

/**
 * Tier 0 (News AI) executive narrator & control-plane live feed.
 */
export const NewsAiView: Component<NewsAiViewProps> = (props) => {
  const [activeTab, setActiveTab] = createSignal<FeedFilterTab>("all");
  const isTabActive = createSelector(activeTab);
  const [copiedId, setCopiedId] = createSignal<string | null>(null);
  const isCopied = createSelector(copiedId);
  let copyResetTimer: ReturnType<typeof setTimeout> | undefined;

  onCleanup(() => {
    if (copyResetTimer) clearTimeout(copyResetTimer);
  });

  const verbosity = () => props.verbosity ?? "normal";
  const expandToolCards = createMemo(
    () => verbosity() === "detailed" || verbosity() === "debug",
  );

  const classifiedMessages = createMemo<ClassifiedMessage[]>(() => {
    const level = verbosity();
    return props.messages
      .filter((msg) => shouldShowMessage(msg, level))
      .map(classifyMessage);
  });

  const filteredMessages = createMemo(() => {
    const tab = activeTab();
    const all = classifiedMessages();
    if (tab === "all") return all;
    if (tab === "gates") return all.filter((entry) => entry.isGate);
    if (tab === "tasks") return all.filter((entry) => entry.isTask);
    return all.filter((entry) => entry.isChat);
  });

  const tabCounts = createMemo(() => {
    let gates = 0;
    let tasks = 0;
    let chat = 0;
    const all = classifiedMessages();
    for (const entry of all) {
      if (entry.isGate) gates += 1;
      if (entry.isTask) tasks += 1;
      if (entry.isChat) chat += 1;
    }
    return {
      all: all.length,
      gates,
      tasks,
      chat,
    };
  });

  const summaryTasks = createMemo(() => props.tasks.slice(0, 4));
  const autoFollow = () => props.autoFollow ?? true;

  const handleCopy = (msg: TranscriptMessage) => {
    copyToClipboardOsc52(msg.content);
    props.onCopyMessage?.(msg);
    setCopiedId(msg.id);
    if (copyResetTimer) clearTimeout(copyResetTimer);
    copyResetTimer = setTimeout(() => setCopiedId(null), 1500);
  };

  return (
    <box
      flexDirection="column"
      flexGrow={1}
      width="100%"
      height="100%"
      backgroundColor={THEME.bg}
      overflow="hidden"
    >
      {/* Executive narrator header */}
      <box
        flexDirection="row"
        justifyContent="space-between"
        alignItems="center"
        width="100%"
        minHeight={3}
        backgroundColor={THEME.surface}
        border={["bottom"]}
        borderStyle="single"
        borderColor={props.focused ? THEME.borderFocus : THEME.border}
        paddingX={1}
        gap={1}
        flexShrink={0}
      >
        <box flexDirection="row" gap={1} alignItems="center" flexShrink={1}>
          <text fg={THEME.success}>
            <strong>News AI — Control Plane Feed</strong>
          </text>
          <text fg={THEME.textMuted}>|</text>
          <text fg={THEME.accent}>Active Tasks: {props.tasks.length}</text>
          <text fg={props.pendingGatesCount > 0 ? THEME.warning : THEME.textMuted}>
            Open Gates: {props.pendingGatesCount}
          </text>
        </box>

        <box flexDirection="row" gap={1} flexShrink={0}>
          <For each={FEED_TABS}>
            {(tab) => {
              const isActive = () => isTabActive(tab.id);
              return (
                <box
                  paddingX={1}
                  backgroundColor={isActive() ? THEME.badgeModel : THEME.surfaceAlt}
                  onMouseDown={() => setActiveTab(tab.id)}
                >
                  <text fg={isActive() ? THEME.text : THEME.textMuted}>
                    {isActive() ? (
                      <strong>
                        {tab.label} ({tabCounts()[tab.id]})
                      </strong>
                    ) : (
                      `${tab.label} (${tabCounts()[tab.id]})`
                    )}
                  </text>
                </box>
              );
            }}
          </For>
        </box>
      </box>

      {/* Quick summary strip of active tasks / open gates */}
      <box
        flexDirection="row"
        justifyContent="space-between"
        alignItems="center"
        width="100%"
        minHeight={3}
        backgroundColor={THEME.surfaceAlt}
        border={["bottom"]}
        borderStyle="single"
        borderColor={THEME.border}
        paddingX={1}
        gap={1}
        flexShrink={0}
        overflow="hidden"
      >
        <box flexDirection="row" gap={1} flexShrink={1} minWidth={0} alignItems="center">
          <Show
            when={summaryTasks().length > 0}
            fallback={
              <text fg={THEME.textMuted}>
                No active tasks in control plane.
              </text>
            }
          >
            <For each={summaryTasks()}>
              {(task) => {
                const pendingCount = () => task.pending_questions.length;
                return (
                  <box
                    flexDirection="row"
                    gap={1}
                    paddingX={1}
                    backgroundColor={
                      pendingCount() > 0 ? THEME.badgePerm : THEME.surface
                    }
                    onMouseDown={() => props.onSelectTask?.(task.task_id)}
                  >
                    <text fg={THEME.accent}>{shortTaskId(task.task_id)}</text>
                    <text fg={THEME.text} wrapMode="none">
                      {collapseToSingleLine(task.goal, 22)}
                    </text>
                    <Show when={pendingCount() > 0}>
                      <text fg={THEME.warning}>[{pendingCount()} gate]</text>
                    </Show>
                  </box>
                );
              }}
            </For>
            <Show when={props.tasks.length > summaryTasks().length}>
              <text fg={THEME.textMuted}>
                +{props.tasks.length - summaryTasks().length} more
              </text>
            </Show>
          </Show>
        </box>

        <box
          paddingX={1}
          backgroundColor={THEME.badgeModel}
          flexShrink={0}
          onMouseDown={() => props.onOpenDashboard?.()}
        >
          <text fg={THEME.text}>
            <strong>[Open /dashboard]</strong>
          </text>
        </box>
      </box>

      {/* Scrollable live executive feed */}
      <scrollbox
        ref={props.scrollBoxRef}
        flexGrow={1}
        width="100%"
        scrollY={true}
        scrollX={false}
        stickyScroll={autoFollow()}
        stickyStart="bottom"
        focused={props.focused}
        paddingX={1}
        paddingY={0}
      >
        <Show
          when={filteredMessages().length > 0}
          fallback={
            <box flexDirection="column" paddingY={1} gap={0}>
              <text fg={THEME.textMuted}>
                No messages match the "{activeTab()}" filter.
              </text>
              <Show when={activeTab() !== "all"}>
                <box onMouseDown={() => setActiveTab("all")}>
                  <text fg={THEME.accent}>Click here to show All messages.</text>
                </box>
              </Show>
            </box>
          }
        >
          <box flexDirection="column" gap={1} width="100%" paddingY={1}>
            <For each={filteredMessages()}>
              {(entry) => {
                const msg = entry.msg;
                const badge = entry.badge;
                const accent = roleAccent(msg.role);
                const copied = () => isCopied(msg.id);
                const safeAuthor = () =>
                  stripTerminalControls(msg.author || msg.role.toUpperCase());
                const safeContent = () => stripTerminalControls(msg.content);
                const isError = () => msg.failed === true || msg.severity === "error";
                const isWarning = () => !isError() && msg.severity === "warning";
                const visibleCards = () =>
                  filterToolCardsForVerbosity(msg.tool_cards, verbosity());
                const retryHandler = () => {
                  const prompt = msg.retryPrompt;
                  if (prompt && props.onRetryPrompt) {
                    return () => props.onRetryPrompt!(prompt);
                  }
                  return undefined;
                };
                return (
                  <Show
                    when={!isError() && !isWarning()}
                    fallback={
                      <Show
                        when={isError()}
                        fallback={
                          <WarningPanel
                            title={safeAuthor()}
                            message={safeContent()}
                            timestamp={msg.timestamp}
                            onCopy={() => handleCopy(msg)}
                          />
                        }
                      >
                        <ErrorPanel
                          title={safeAuthor()}
                          message={safeContent()}
                          timestamp={msg.timestamp}
                          onRetry={retryHandler()}
                          onCopy={() => handleCopy(msg)}
                        />
                      </Show>
                    }
                  >
                    <box
                      flexDirection="column"
                      width="100%"
                      backgroundColor={
                        msg.role === "user" ? THEME.surface : THEME.surfaceAlt
                      }
                      border={true}
                      borderStyle="rounded"
                      borderColor={
                        badge && badge.color === THEME.error
                          ? THEME.error
                          : THEME.border
                      }
                      paddingX={1}
                      gap={0}
                    >
                      <box
                        flexDirection="row"
                        justifyContent="space-between"
                        width="100%"
                        gap={1}
                      >
                        <box flexDirection="row" gap={1} alignItems="center">
                          <Show when={badge}>
                            {(b) => (
                              <text fg={b().color}>
                                <strong>[{b().label}]</strong>
                              </text>
                            )}
                          </Show>
                          <text fg={accent}>
                            <strong>{safeAuthor()}</strong>
                          </text>
                          <Show when={msg.streaming}>
                            <text fg={THEME.warning}>
                              <strong>
                                {safeContent().length > 0
                                  ? "● STREAMING..."
                                  : "THINKING..."}
                              </strong>
                            </text>
                          </Show>
                          <Show when={!msg.streaming && msg.duration_ms !== undefined}>
                            <text fg={THEME.textMuted}>{msg.duration_ms}ms</text>
                          </Show>
                          <Show when={msg.timestamp}>
                            <text fg={THEME.textMuted}>{msg.timestamp}</text>
                          </Show>
                          <Show when={verbosity() === "debug"}>
                            <text fg={THEME.textMuted}>
                              {formatDebugMetadata(msg)}
                            </text>
                          </Show>
                        </box>
                        <box onMouseDown={() => handleCopy(msg)}>
                          <text fg={copied() ? THEME.success : THEME.textMuted}>
                            {copied() ? "[Copied]" : "[Copy]"}
                          </text>
                        </box>
                      </box>

                      <Show when={safeContent().length > 0}>
                        <text fg={THEME.text} wrapMode="word" selectable={true}>
                          {safeContent()}
                        </text>
                      </Show>
                      <Show when={visibleCards().length > 0}>
                        <box flexDirection="column" gap={0} width="100%">
                          <For each={visibleCards()}>
                            {(card) => (
                              <ToolCardView
                                card={card}
                                defaultExpanded={
                                  expandToolCards() ? true : undefined
                                }
                              />
                            )}
                          </For>
                        </box>
                      </Show>
                    </box>
                  </Show>
                );
              }}
            </For>
          </box>
        </Show>
      </scrollbox>
    </box>
  );
};
