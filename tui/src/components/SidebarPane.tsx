import { createMemo, createSelector, createSignal, For, Show, type Component } from "solid-js";
import { useKeyboard } from "@opentui/solid";
import type { DashboardTaskEntry, SidebarTab, ViewTier } from "../bridge/types";
import { THEME } from "../theme/palette";
import { stripSingleLineControls } from "../utils/sanitize";

export interface SidebarPaneProps {
  width: number;
  activeTier: ViewTier;
  activeTaskId?: string | null;
  tasks: DashboardTaskEntry[];
  pendingGatesCount: number;
  focused?: boolean;
  activeTab?: SidebarTab;
  fileContentionCount?: number;
  onSelectTab?: (tab: SidebarTab) => void;
  onSelectTier?: (tier: ViewTier) => void;
  onSelectTask?: (taskId: string) => void;
}

const TIER_BUTTONS: Array<{ id: ViewTier; label: string }> = [
  { id: "news_ai", label: "News AI" },
  { id: "dashboard", label: "Dashboard" },
];

const SIDEBAR_TABS: Array<{ id: SidebarTab; label: string }> = [
  { id: "overview", label: "All" },
  { id: "gates", label: "Gates" },
];

function taskStatusMeta(status: string): { glyph: string; tag: string; color: string } {
  const s = status.toLowerCase();
  if (s === "completed" || s === "done" || s === "passed") {
    return { glyph: "✓", tag: "OK", color: THEME.success };
  }
  if (s === "running" || s === "in_progress" || s === "active") {
    return { glyph: "▸", tag: "RUN", color: THEME.running };
  }
  if (s === "failed" || s === "error") {
    return { glyph: "✖", tag: "ERR", color: THEME.error };
  }
  return { glyph: "○", tag: "WAIT", color: THEME.warning };
}

/**
 * SidebarPane renders the multi-pane side panel visible on `standard` and `wide` breakpoints.
 * Supports keyboard navigation (j/k/Enter/Tab) when focused, quick tier buttons, pending gates,
 * and clickable tasks with text status indicators.
 */
export const SidebarPane: Component<SidebarPaneProps> = (props) => {
  const [cursorIndex, setCursorIndex] = createSignal(0);
  const [localTab, setLocalTab] = createSignal<SidebarTab>(props.activeTab ?? "overview");

  const activeTab = createMemo<SidebarTab>(() => props.activeTab ?? localTab());
  const isTierActive = createSelector(() => props.activeTier);
  const isTaskSelected = createSelector(() => props.activeTaskId);

  const visibleTasks = createMemo(() => {
    if (activeTab() === "gates") {
      return props.tasks.filter((t) => t.pending_questions.length > 0);
    }
    return props.tasks;
  });

  const clampedCursor = createMemo(() => {
    const len = visibleTasks().length;
    if (len === 0) return 0;
    return Math.min(Math.max(cursorIndex(), 0), len - 1);
  });

  const selectTab = (tab: SidebarTab) => {
    setLocalTab(tab);
    setCursorIndex(0);
    props.onSelectTab?.(tab);
  };

  useKeyboard((event) => {
    if (!props.focused) return;

    if (event.name === "down" || event.name === "j") {
      event.preventDefault?.();
      const len = visibleTasks().length;
      if (len > 0) {
        setCursorIndex((i) => (i + 1) % len);
      }
      return;
    }
    if (event.name === "up" || event.name === "k") {
      event.preventDefault?.();
      const len = visibleTasks().length;
      if (len > 0) {
        setCursorIndex((i) => (i - 1 + len) % len);
      }
      return;
    }
    if (event.name === "return" || event.name === "enter") {
      const target = visibleTasks()[clampedCursor()];
      if (target) {
        event.preventDefault?.();
        props.onSelectTask?.(target.task_id);
      }
      return;
    }
    if (event.name === "1") {
      event.preventDefault?.();
      selectTab("overview");
      return;
    }
    if (event.name === "2") {
      event.preventDefault?.();
      selectTab("gates");
    }
  });

  return (
    <box
      flexDirection="column"
      width={props.width}
      minWidth={0}
      height="100%"
      backgroundColor={THEME.surface}
      border={["left"]}
      borderStyle="single"
      borderColor={props.focused ? THEME.borderFocus : THEME.border}
      paddingX={1}
      paddingY={0}
      gap={1}
      flexShrink={0}
      overflow="hidden"
    >
      {/* Quick Tier Navigation */}
      <box flexDirection="column" gap={0} flexShrink={0} minWidth={0}>
        <box flexDirection="row" justifyContent="space-between" width="100%">
          <text fg={props.focused ? THEME.accent : THEME.textMuted}>
            <strong>VIEWS</strong>
          </text>
          <Show when={props.focused}>
            <text fg={THEME.accent}>[FOCUS]</text>
          </Show>
        </box>
        <box flexDirection="row" gap={1} flexWrap="wrap" marginBottom={0}>
          <For each={TIER_BUTTONS}>
            {(tier) => {
              const isActive = () => isTierActive(tier.id);
              return (
                <box
                  height={1}
                  paddingX={1}
                  backgroundColor={isActive() ? THEME.surfaceAlt : THEME.surface}
                  onMouseDown={() => props.onSelectTier?.(tier.id)}
                >
                  <text fg={isActive() ? THEME.accent : THEME.text} wrapMode="none">
                    {isActive() ? <strong>[{tier.label}]</strong> : `[${tier.label}]`}
                  </text>
                </box>
              );
            }}
          </For>
        </box>
        <Show when={props.activeTier === "task" || props.activeTier === "sub_agent"}>
          <text fg={THEME.accent} wrapMode="none">
            {props.activeTier === "sub_agent" ? "▸ Sub-Agent" : "▸ Task Planner"}
          </text>
        </Show>
      </box>

      {/* Pending Gates + Contention */}
      <box
        flexDirection="column"
        border={["top"]}
        borderStyle="single"
        borderColor={THEME.border}
        flexShrink={0}
        minWidth={0}
      >
        <box flexDirection="row" justifyContent="space-between" width="100%">
          <text fg={THEME.textMuted}>
            <strong>GATES</strong>
          </text>
          <Show when={props.pendingGatesCount > 0}>
            <text fg={THEME.warning}>
              <strong>[{props.pendingGatesCount}]</strong>
            </text>
          </Show>
        </box>
        <text fg={props.pendingGatesCount > 0 ? THEME.warning : THEME.textMuted} wrapMode="none">
          {props.pendingGatesCount} pending question{props.pendingGatesCount === 1 ? "" : "s"}
        </text>
        <Show when={(props.fileContentionCount ?? 0) > 0}>
          <text fg={THEME.error} wrapMode="none">
            [CONFLICT] {props.fileContentionCount} shared file
            {props.fileContentionCount === 1 ? "" : "s"}
          </text>
        </Show>
      </box>

      {/* Active Tasks with filter tabs */}
      <box
        flexDirection="column"
        border={["top"]}
        borderStyle="single"
        borderColor={THEME.border}
        flexGrow={1}
        minWidth={0}
        overflow="hidden"
      >
        <box flexDirection="row" justifyContent="space-between" alignItems="center" width="100%">
          <text fg={THEME.textMuted}>
            <strong>TASKS ({visibleTasks().length})</strong>
          </text>
          <box flexDirection="row" gap={1}>
            <For each={SIDEBAR_TABS}>
              {(tab) => (
                <box onMouseDown={() => selectTab(tab.id)}>
                  <text
                    fg={activeTab() === tab.id ? THEME.accent : THEME.textMuted}
                    wrapMode="none"
                  >
                    [{tab.label}]
                  </text>
                </box>
              )}
            </For>
          </box>
        </box>
        <Show
          when={visibleTasks().length > 0}
          fallback={
            <text fg={THEME.textMuted}>
              {activeTab() === "gates" ? "No gated tasks" : "No active tasks"}
            </text>
          }
        >
          <scrollbox flexGrow={1} scrollY={true} scrollX={false}>
            <box flexDirection="column" gap={0} minWidth={0}>
              <For each={visibleTasks()}>
                {(task, idx) => {
                  const st = () => taskStatusMeta(task.status);
                  const isSelected = () => isTaskSelected(task.task_id);
                  const isCursor = () => Boolean(props.focused) && clampedCursor() === idx();
                  const gateCount = () => task.pending_questions.length;
                  const safeGoal = () => stripSingleLineControls(task.goal);
                  return (
                    <box
                      flexDirection="row"
                      gap={1}
                      width="100%"
                      minWidth={0}
                      paddingX={1}
                      backgroundColor={
                        isCursor() || isSelected() ? THEME.surfaceAlt : THEME.surface
                      }
                      onMouseDown={() => {
                        setCursorIndex(idx());
                        props.onSelectTask?.(task.task_id);
                      }}
                    >
                      <text fg={st().color} flexShrink={0}>
                        {st().glyph}
                      </text>
                      <text
                        fg={isSelected() || isCursor() ? THEME.accent : THEME.text}
                        wrapMode="none"
                        flexGrow={1}
                        minWidth={0}
                      >
                        {isSelected() ? <strong>{safeGoal()}</strong> : safeGoal()}
                      </text>
                      <Show when={gateCount() > 0}>
                        <text fg={THEME.warning} flexShrink={0}>
                          [{gateCount()}?]
                        </text>
                      </Show>
                    </box>
                  );
                }}
              </For>
            </box>
          </scrollbox>
        </Show>
        <Show when={props.focused}>
          <text fg={THEME.textDim} wrapMode="none">
            j/k nav · Enter open · 1/2 tab
          </text>
        </Show>
      </box>
    </box>
  );
};
