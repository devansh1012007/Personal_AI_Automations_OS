import { createSelector, For, Show, type Component } from "solid-js";
import type { DashboardTaskEntry, ViewTier } from "../bridge/types";
import { THEME } from "../theme/palette";
import { stripTerminalControls } from "../utils/sanitize";

export interface SidebarPaneProps {
  width: number;
  activeTier: ViewTier;
  activeTaskId?: string | null;
  tasks: DashboardTaskEntry[];
  pendingGatesCount: number;
  onSelectTier?: (tier: ViewTier) => void;
  onSelectTask?: (taskId: string) => void;
}

const TIER_BUTTONS: Array<{ id: ViewTier; label: string }> = [
  { id: "news_ai", label: "News AI" },
  { id: "dashboard", label: "Dashboard" },
];

function taskStatusGlyph(status: string): { glyph: string; color: string } {
  const s = status.toLowerCase();
  if (s === "completed" || s === "done" || s === "passed") {
    return { glyph: "✓", color: THEME.success };
  }
  if (s === "running" || s === "in_progress" || s === "active") {
    return { glyph: "▸", color: THEME.accent };
  }
  if (s === "failed" || s === "error") {
    return { glyph: "✖", color: THEME.error };
  }
  return { glyph: "○", color: THEME.warning };
}

/**
 * SidebarPane renders the multi-pane side panel visible on `standard` and `wide` breakpoints.
 * Displays quick tier buttons (`[News AI]`, `[Dashboard]`), pending gates badge, and clickable tasks.
 */
export const SidebarPane: Component<SidebarPaneProps> = (props) => {
  const isTierActive = createSelector(() => props.activeTier);
  const isTaskSelected = createSelector(() => props.activeTaskId);

  return (
    <box
      flexDirection="column"
      width={props.width}
      height="100%"
      backgroundColor={THEME.surface}
      border={["left"]}
      borderStyle="single"
      borderColor={THEME.border}
      paddingX={1}
      paddingY={0}
      gap={1}
      flexShrink={0}
    >
      {/* Quick Tier Navigation */}
      <box flexDirection="column" gap={0} flexShrink={0}>
        <text fg={THEME.textMuted}>
          <strong>VIEWS</strong>
        </text>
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
                  <text fg={isActive() ? THEME.accent : THEME.text}>
                    {isActive() ? <strong>[{tier.label}]</strong> : `[${tier.label}]`}
                  </text>
                </box>
              );
            }}
          </For>
        </box>
        <Show when={props.activeTier === "task" || props.activeTier === "sub_agent"}>
          <text fg={THEME.accent}>
            {props.activeTier === "sub_agent" ? "▸ Sub-Agent" : "▸ Task Planner"}
          </text>
        </Show>
      </box>

      {/* Pending Gates */}
      <box
        flexDirection="column"
        border={["top"]}
        borderStyle="single"
        borderColor={THEME.border}
        flexShrink={0}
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
        <text fg={props.pendingGatesCount > 0 ? THEME.warning : THEME.textMuted}>
          {props.pendingGatesCount} pending question{props.pendingGatesCount === 1 ? "" : "s"}
        </text>
      </box>

      {/* Active Tasks */}
      <box
        flexDirection="column"
        border={["top"]}
        borderStyle="single"
        borderColor={THEME.border}
        flexGrow={1}
        overflow="hidden"
      >
        <text fg={THEME.textMuted}>
          <strong>TASKS ({props.tasks.length})</strong>
        </text>
        <Show
          when={props.tasks.length > 0}
          fallback={<text fg={THEME.textMuted}>No active tasks</text>}
        >
          <scrollbox flexGrow={1} scrollY={true} scrollX={false}>
            <box flexDirection="column" gap={0}>
              <For each={props.tasks}>
                {(task) => {
                  const st = () => taskStatusGlyph(task.status);
                  const isSelected = () => isTaskSelected(task.task_id);
                  const gateCount = () => task.pending_questions.length;
                  const safeGoal = () => stripTerminalControls(task.goal);
                  return (
                    <box
                      flexDirection="row"
                      gap={1}
                      width="100%"
                      paddingX={1}
                      backgroundColor={isSelected() ? THEME.surfaceAlt : THEME.surface}
                      onMouseDown={() => props.onSelectTask?.(task.task_id)}
                    >
                      <text fg={st().color}>{st().glyph}</text>
                      <text
                        fg={isSelected() ? THEME.accent : THEME.text}
                        wrapMode="none"
                        flexGrow={1}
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
      </box>
    </box>
  );
};
