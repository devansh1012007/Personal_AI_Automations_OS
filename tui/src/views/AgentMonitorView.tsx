import {
  For,
  Show,
  createEffect,
  createMemo,
  createSignal,
  onCleanup,
  type Component,
} from "solid-js";
import { useKeyboard } from "@opentui/solid";
import type { KeyEvent, ScrollBoxRenderable } from "@opentui/core";
import { ContextCostPanel } from "../components/ContextCostPanel";
import { THEME } from "../theme/palette";
import {
  collapseToSingleLine,
  stripSingleLineControls,
  stripTerminalControls,
} from "../utils/sanitize";

export type MonitorTab = "agents" | "processes" | "events";

export interface MonitorAgentEntry {
  id: string;
  taskId: string;
  name: string;
  status: string;
  updatedAt?: string | null;
  pendingGatesCount?: number;
  summary?: string;
}

export interface MonitorProcessEntry {
  pid: number | string;
  command: string;
  status: string;
  started_at: string;
}

export interface MonitorEventEntry {
  id: string;
  level: "error" | "warning" | "info";
  title?: string;
  message: string;
  detail?: string;
  timestamp: string;
  onRetry?: () => void;
}

export interface MonitorContextStats {
  tokensUsed: number;
  tokensLimit: number;
  turnsCount?: number;
  changedFilesCount?: number;
  estimatedUsd?: number | null;
  compacting?: boolean;
}

export interface AgentMonitorViewProps {
  agents: MonitorAgentEntry[];
  processes: MonitorProcessEntry[];
  events: MonitorEventEntry[];
  contextStats?: MonitorContextStats;
  initialTab?: MonitorTab;
  width?: number;
  focused?: boolean;
  onRefresh?: () => void;
  onOpenTask?: (taskId: string, agentId: string) => void;
  onBack?: () => void;
  onCompactContext?: () => void;
  onCopyEvent?: (text: string) => void;
  onRetryEvent?: (eventId: string) => void;
  scrollBoxRef?: (el: ScrollBoxRenderable) => void;
}

const TAB_ORDER: readonly MonitorTab[] = ["agents", "processes", "events"];

function agentStatusBadge(status: string): {
  label: string;
  color: string;
} {
  const normalized = status.toLowerCase();
  if (
    normalized.includes("fail") ||
    normalized.includes("error") ||
    normalized.includes("reject")
  ) {
    return { label: "✕ FAILED", color: THEME.error };
  }
  if (
    normalized.includes("await") ||
    normalized.includes("approv") ||
    normalized.includes("gate")
  ) {
    return { label: "⚠ AWAITING APPROVAL", color: THEME.warning };
  }
  if (normalized.includes("wait") || normalized.includes("pend")) {
    return { label: "◐ PENDING", color: THEME.warning };
  }
  if (
    normalized.includes("run") ||
    normalized.includes("exec") ||
    normalized.includes("stream") ||
    normalized.includes("active")
  ) {
    return { label: "● RUNNING", color: THEME.accent };
  }
  if (
    normalized.includes("done") ||
    normalized.includes("complete") ||
    normalized.includes("pass") ||
    normalized.includes("success")
  ) {
    return { label: "✓ COMPLETED", color: THEME.success };
  }
  return { label: "○ IDLE", color: THEME.textMuted };
}

function eventLevelStyle(level: MonitorEventEntry["level"]): {
  glyph: string;
  label: string;
  color: string;
} {
  switch (level) {
    case "error":
      return { glyph: "✕", label: "ERROR", color: THEME.error };
    case "warning":
      return { glyph: "⚠", label: "WARNING", color: THEME.warning };
    case "info":
    default:
      return { glyph: "ℹ", label: "INFO", color: THEME.info };
  }
}

function processStatusColor(status: string): string {
  const normalized = status.toLowerCase();
  if (normalized.includes("fail") || normalized.includes("error") || normalized.includes("kill")) {
    return THEME.error;
  }
  if (normalized.includes("run") || normalized.includes("active")) {
    return THEME.accent;
  }
  if (normalized.includes("done") || normalized.includes("exit") || normalized.includes("ok")) {
    return THEME.success;
  }
  return THEME.textMuted;
}

/**
 * Full monitoring and orchestration command center view with switchable
 * Agents, Processes, and Errors & Events tabs, keyboard navigation, and
 * responsive ContextCostPanel summary integration.
 */
export const AgentMonitorView: Component<AgentMonitorViewProps> = (props) => {
  const [activeTab, setActiveTab] = createSignal<MonitorTab>(
    props.initialTab ?? "agents",
  );
  const [selectedIndex, setSelectedIndex] = createSignal(0);
  const [copiedId, setCopiedId] = createSignal<string | null>(null);

  const terminalWidth = createMemo(() => props.width ?? 120);
  const showSideContext = createMemo(
    () => props.contextStats !== undefined && terminalWidth() >= 100,
  );

  const activeRowCount = createMemo(() => {
    switch (activeTab()) {
      case "agents":
        return props.agents.length;
      case "processes":
        return props.processes.length;
      case "events":
        return props.events.length;
    }
  });

  createEffect(() => {
    const count = activeRowCount();
    const idx = selectedIndex();
    if (count === 0 && idx !== 0) {
      setSelectedIndex(0);
    } else if (count > 0 && idx >= count) {
      setSelectedIndex(count - 1);
    }
  });

  const switchTab = (next: MonitorTab) => {
    if (activeTab() === next) return;
    setActiveTab(next);
    setSelectedIndex(0);
  };

  const cycleTab = (delta: 1 | -1) => {
    const idx = TAB_ORDER.indexOf(activeTab());
    const nextIdx = (idx + delta + TAB_ORDER.length) % TAB_ORDER.length;
    switchTab(TAB_ORDER[nextIdx]);
  };

  const handleOpenSelected = () => {
    if (activeTab() !== "agents") return;
    const item = props.agents[selectedIndex()];
    if (!item) return;
    props.onOpenTask?.(item.taskId, item.id);
  };

  useKeyboard((key: KeyEvent) => {
    if (props.focused === false) return;
    const name = key.name?.toLowerCase() ?? "";

    if (name === "1") {
      switchTab("agents");
      return;
    }
    if (name === "2") {
      switchTab("processes");
      return;
    }
    if (name === "3") {
      switchTab("events");
      return;
    }
    if (name === "left") {
      cycleTab(-1);
      return;
    }
    if (name === "right") {
      cycleTab(1);
      return;
    }
    if (name === "up" || name === "k") {
      const count = activeRowCount();
      if (count > 0) {
        setSelectedIndex((prev) => (prev > 0 ? prev - 1 : count - 1));
      }
      return;
    }
    if (name === "down" || name === "j") {
      const count = activeRowCount();
      if (count > 0) {
        setSelectedIndex((prev) => (prev < count - 1 ? prev + 1 : 0));
      }
      return;
    }
    if (name === "r" && !key.ctrl && !key.meta) {
      props.onRefresh?.();
      return;
    }
    if (name === "return" || name === "enter") {
      handleOpenSelected();
      return;
    }
    if (name === "escape") {
      props.onBack?.();
      return;
    }
  });

  let copyResetTimer: ReturnType<typeof setTimeout> | undefined;
  onCleanup(() => {
    if (copyResetTimer) clearTimeout(copyResetTimer);
  });

  const handleCopy = (ev: MonitorEventEntry) => {
    const parts = [
      ev.title ? stripTerminalControls(ev.title) : "",
      stripTerminalControls(ev.message),
      ev.detail ? stripTerminalControls(ev.detail) : "",
    ].filter(Boolean);
    props.onCopyEvent?.(parts.join("\n"));
    setCopiedId(ev.id);
    if (copyResetTimer) clearTimeout(copyResetTimer);
    copyResetTimer = setTimeout(() => setCopiedId(null), 2000);
  };

  const tabButton = (tab: MonitorTab, label: string, count: number) => {
    const isActive = () => activeTab() === tab;
    return (
      <box
        backgroundColor={isActive() ? THEME.accentSoft : THEME.surfaceAlt}
        border={true}
        borderStyle="rounded"
        borderColor={isActive() ? THEME.borderFocus : THEME.border}
        paddingX={1}
        flexShrink={0}
        onMouseDown={() => switchTab(tab)}
      >
        <text fg={isActive() ? THEME.accent : THEME.textMuted} wrapMode="none">
          <strong>
            {label} ({count})
          </strong>
        </text>
      </box>
    );
  };

  return (
    <box
      flexDirection="column"
      flexGrow={1}
      width="100%"
      height="100%"
      minWidth={0}
      backgroundColor={THEME.bg}
      overflow="hidden"
    >
      {/* Header & tab switcher */}
      <box
        flexDirection="row"
        justifyContent="space-between"
        alignItems="center"
        width="100%"
        minWidth={0}
        backgroundColor={THEME.surface}
        border={["bottom"]}
        borderStyle="single"
        borderColor={THEME.border}
        paddingX={1}
        gap={1}
        flexShrink={0}
      >
        <box flexDirection="row" alignItems="center" gap={1} flexShrink={1} minWidth={0}>
          <text fg={THEME.accent} wrapMode="none">
            <strong>AGENT COMMAND CENTER</strong>
          </text>
          {tabButton("agents", "[1] Agents", props.agents.length)}
          {tabButton("processes", "[2] Processes", props.processes.length)}
          {tabButton("events", "[3] Errors & Events", props.events.length)}
        </box>
        <box flexDirection="row" alignItems="center" gap={1} flexShrink={0}>
          <Show when={props.onRefresh}>
            <box onMouseDown={() => props.onRefresh?.()}>
              <text fg={THEME.accent} wrapMode="none">
                [r Refresh]
              </text>
            </box>
          </Show>
          <Show when={props.onBack}>
            <box onMouseDown={() => props.onBack?.()}>
              <text fg={THEME.textMuted} wrapMode="none">
                [Esc Back]
              </text>
            </box>
          </Show>
        </box>
      </box>

      {/* Compact inline context card when width < 100 */}
      <Show when={!showSideContext() ? props.contextStats : undefined}>
        {(stats) => (
          <box paddingX={1} paddingY={0} flexShrink={0} width="100%" minWidth={0}>
            <ContextCostPanel
              tokensUsed={stats().tokensUsed}
              tokensLimit={stats().tokensLimit}
              turnsCount={stats().turnsCount}
              changedFilesCount={stats().changedFilesCount}
              estimatedUsd={stats().estimatedUsd}
              compacting={stats().compacting}
              compact={true}
              width={terminalWidth()}
              onCompact={props.onCompactContext}
            />
          </box>
        )}
      </Show>

      {/* Main body: optional ContextCostPanel header/side card + active tab scrollbox */}
      <box
        flexDirection="column"
        flexGrow={1}
        width="100%"
        minWidth={0}
        gap={1}
        paddingX={1}
        paddingY={1}
        overflow="hidden"
      >
        <Show when={showSideContext() ? props.contextStats : undefined}>
          {(stats) => (
            <box flexShrink={0} width="100%" minWidth={0}>
              <ContextCostPanel
                tokensUsed={stats().tokensUsed}
                tokensLimit={stats().tokensLimit}
                turnsCount={stats().turnsCount}
                changedFilesCount={stats().changedFilesCount}
                estimatedUsd={stats().estimatedUsd}
                compacting={stats().compacting}
                width={terminalWidth()}
                onCompact={props.onCompactContext}
              />
            </box>
          )}
        </Show>

        <scrollbox
          ref={props.scrollBoxRef}
          flexGrow={1}
          width="100%"
          scrollY={true}
          scrollX={false}
          focused={props.focused}
        >
          {/* Tab 1: Agents */}
          <Show when={activeTab() === "agents"}>
            <Show
              when={props.agents.length > 0}
              fallback={
                <box
                  width="100%"
                  backgroundColor={THEME.surface}
                  border={true}
                  borderStyle="rounded"
                  borderColor={THEME.border}
                  paddingX={1}
                  paddingY={1}
                >
                  <text fg={THEME.textMuted}>
                    No active or recent agents. Start a task or press r to refresh.
                  </text>
                </box>
              }
            >
              <box flexDirection="column" width="100%" minWidth={0} gap={0}>
                <For each={props.agents}>
                  {(agent, idx) => {
                    const selected = () => idx() === selectedIndex();
                    const badge = createMemo(() => agentStatusBadge(agent.status));
                    const gates = () => agent.pendingGatesCount ?? 0;

                    return (
                      <box
                        flexDirection="column"
                        width="100%"
                        minWidth={0}
                        backgroundColor={selected() ? THEME.surfaceAlt : THEME.surface}
                        border={true}
                        borderStyle="rounded"
                        borderColor={selected() ? THEME.borderFocus : THEME.border}
                        paddingX={1}
                        onMouseDown={() => {
                          setSelectedIndex(idx());
                          props.onOpenTask?.(agent.taskId, agent.id);
                        }}
                      >
                        <box
                          flexDirection="row"
                          justifyContent="space-between"
                          alignItems="center"
                          width="100%"
                          minWidth={0}
                          gap={1}
                        >
                          <box flexDirection="row" alignItems="center" gap={1} flexShrink={1} minWidth={0}>
                            <text fg={badge().color} flexShrink={0} wrapMode="none">
                              <strong>{badge().label}</strong>
                            </text>
                            <text fg={THEME.text} wrapMode="none">
                              <strong>{stripSingleLineControls(agent.name)}</strong>
                            </text>
                            <text fg={THEME.textDim} flexShrink={0} wrapMode="none">
                              #{stripSingleLineControls(agent.taskId.slice(0, 8))}
                            </text>
                          </box>
                          <box flexDirection="row" alignItems="center" gap={2} flexShrink={0}>
                            <Show when={gates() > 0}>
                              <text fg={THEME.warning} wrapMode="none">
                                <strong>{gates()} gate{gates() === 1 ? "" : "s"}</strong>
                              </text>
                            </Show>
                            <text fg={THEME.textMuted} wrapMode="none">
                              {agent.updatedAt
                                ? stripSingleLineControls(agent.updatedAt)
                                : "—"}
                            </text>
                          </box>
                        </box>
                        <Show when={agent.summary}>
                          <text fg={THEME.textMuted} wrapMode="none">
                            {collapseToSingleLine(agent.summary ?? "", 96)}
                          </text>
                        </Show>
                      </box>
                    );
                  }}
                </For>
              </box>
            </Show>
          </Show>

          {/* Tab 2: Processes */}
          <Show when={activeTab() === "processes"}>
            <Show
              when={props.processes.length > 0}
              fallback={
                <box
                  width="100%"
                  backgroundColor={THEME.surface}
                  border={true}
                  borderStyle="rounded"
                  borderColor={THEME.border}
                  paddingX={1}
                  paddingY={1}
                >
                  <text fg={THEME.textMuted}>
                    No background processes running.
                  </text>
                </box>
              }
            >
              <box flexDirection="column" width="100%" minWidth={0} gap={0}>
                <For each={props.processes}>
                  {(proc, idx) => {
                    const selected = () => idx() === selectedIndex();
                    const color = () => processStatusColor(proc.status);
                    return (
                      <box
                        flexDirection="row"
                        justifyContent="space-between"
                        alignItems="center"
                        width="100%"
                        minWidth={0}
                        backgroundColor={selected() ? THEME.surfaceAlt : THEME.surface}
                        border={true}
                        borderStyle="rounded"
                        borderColor={selected() ? THEME.borderFocus : THEME.border}
                        paddingX={1}
                        gap={1}
                        onMouseDown={() => setSelectedIndex(idx())}
                      >
                        <box flexDirection="row" alignItems="center" gap={1} flexShrink={1} minWidth={0}>
                          <text fg={THEME.textDim} flexShrink={0} wrapMode="none">
                            PID {proc.pid}
                          </text>
                          <text fg={THEME.text} wrapMode="none">
                            {collapseToSingleLine(proc.command, 72)}
                          </text>
                        </box>
                        <box flexDirection="row" alignItems="center" gap={2} flexShrink={0}>
                          <text fg={color()} wrapMode="none">
                            <strong>{stripSingleLineControls(proc.status)}</strong>
                          </text>
                          <text fg={THEME.textMuted} wrapMode="none">
                            {stripSingleLineControls(proc.started_at)}
                          </text>
                        </box>
                      </box>
                    );
                  }}
                </For>
              </box>
            </Show>
          </Show>

          {/* Tab 3: Errors & Events */}
          <Show when={activeTab() === "events"}>
            <Show
              when={props.events.length > 0}
              fallback={
                <box
                  width="100%"
                  backgroundColor={THEME.surface}
                  border={true}
                  borderStyle="rounded"
                  borderColor={THEME.border}
                  paddingX={1}
                  paddingY={1}
                >
                  <text fg={THEME.textMuted}>
                    No recent errors or warnings recorded.
                  </text>
                </box>
              }
            >
              <box flexDirection="column" width="100%" minWidth={0} gap={0}>
                <For each={props.events}>
                  {(ev, idx) => {
                    const selected = () => idx() === selectedIndex();
                    const style = createMemo(() => eventLevelStyle(ev.level));
                    const safeTitle = createMemo(() =>
                      ev.title ? stripSingleLineControls(ev.title) : "",
                    );
                    const safeMessage = createMemo(() =>
                      stripTerminalControls(ev.message),
                    );
                    const safeDetail = createMemo(() =>
                      ev.detail ? stripTerminalControls(ev.detail) : "",
                    );
                    const canRetry = () => Boolean(ev.onRetry || props.onRetryEvent);

                    return (
                      <box
                        flexDirection="column"
                        width="100%"
                        minWidth={0}
                        backgroundColor={selected() ? THEME.surfaceAlt : THEME.surface}
                        border={true}
                        borderStyle="rounded"
                        borderColor={selected() ? THEME.borderFocus : style().color}
                        paddingX={1}
                        gap={0}
                        onMouseDown={() => setSelectedIndex(idx())}
                      >
                        <box
                          flexDirection="row"
                          justifyContent="space-between"
                          alignItems="center"
                          width="100%"
                          minWidth={0}
                          gap={1}
                        >
                          <box flexDirection="row" alignItems="center" gap={1} flexShrink={1} minWidth={0}>
                            <text fg={style().color} flexShrink={0} wrapMode="none">
                              <strong>
                                {style().glyph} {style().label}
                              </strong>
                            </text>
                            <Show when={safeTitle()}>
                              <text fg={THEME.text} wrapMode="none">
                                <strong>{safeTitle()}</strong>
                              </text>
                            </Show>
                            <text fg={THEME.textDim} flexShrink={0} wrapMode="none">
                              {stripSingleLineControls(ev.timestamp)}
                            </text>
                          </box>
                          <box flexDirection="row" alignItems="center" gap={1} flexShrink={0}>
                            <Show when={canRetry()}>
                              <box
                                onMouseDown={() => {
                                  if (ev.onRetry) {
                                    ev.onRetry();
                                  } else {
                                    props.onRetryEvent?.(ev.id);
                                  }
                                }}
                              >
                                <text fg={THEME.accent} wrapMode="none">
                                  <strong>[Retry]</strong>
                                </text>
                              </box>
                            </Show>
                            <Show when={props.onCopyEvent}>
                              <box onMouseDown={() => handleCopy(ev)}>
                                <text
                                  fg={copiedId() === ev.id ? THEME.success : THEME.textMuted}
                                  wrapMode="none"
                                >
                                  {copiedId() === ev.id ? "[Copied]" : "[Copy]"}
                                </text>
                              </box>
                            </Show>
                          </box>
                        </box>
                        <text fg={THEME.text} wrapMode="word" selectable={true}>
                          {safeMessage()}
                        </text>
                        <Show when={safeDetail()}>
                          <text fg={THEME.textMuted} wrapMode="word" selectable={true}>
                            {safeDetail()}
                          </text>
                        </Show>
                      </box>
                    );
                  }}
                </For>
              </box>
            </Show>
          </Show>
        </scrollbox>
      </box>

      {/* Keyboard hint footer */}
      <box
        flexDirection="row"
        justifyContent="space-between"
        width="100%"
        minWidth={0}
        backgroundColor={THEME.surface}
        border={["top"]}
        borderStyle="single"
        borderColor={THEME.border}
        paddingX={1}
        flexShrink={0}
      >
        <text fg={THEME.textDim} wrapMode="none">
          1/2/3 or ←/→ Tabs · ↑/↓ Select · Enter Inspect · r Refresh · Esc Back
        </text>
      </box>
    </box>
  );
};
