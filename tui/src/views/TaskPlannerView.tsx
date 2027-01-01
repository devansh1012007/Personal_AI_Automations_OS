import { For, Show, createMemo, createSignal, type Component } from "solid-js";
import { useKeyboard } from "@opentui/solid";
import type { ScrollBoxRenderable } from "@opentui/core";
import type { DashboardTaskEntry, TranscriptMessage } from "../bridge/types";
import {
  collapseToSingleLine,
  subAgentStatusBadge,
  type PlanStepItem,
  type SubAgentSummary,
} from "../components/SubAgentPickerModal";
import { THEME } from "../theme/palette";
import {
  stripSingleLineControls,
  stripTerminalControls,
} from "../utils/sanitize";

export type { PlanStepItem, SubAgentSummary };

export interface TaskPlannerViewProps {
  task: DashboardTaskEntry | null;
  planSteps: PlanStepItem[];
  subAgents: SubAgentSummary[];
  messages: TranscriptMessage[];
  onOpenSubAgentPicker?: () => void;
  onSelectSubAgent?: (subAgentId: string) => void;
  onBackToDashboard?: () => void;
  focused?: boolean;
  scrollBoxRef?: (el: ScrollBoxRenderable) => void;
}

function planStepBadge(status: PlanStepItem["status"]): {
  glyph: string;
  label: string;
  color: string;
} {
  switch (status) {
    case "completed":
      return { glyph: "✓", label: "OK", color: THEME.success };
    case "running":
      return { glyph: "●", label: "RUN", color: THEME.warning };
    case "failed":
      return { glyph: "✕", label: "ERR", color: THEME.error };
    case "pending":
    default:
      return { glyph: "○", label: "WAIT", color: THEME.textMuted };
  }
}

function messageRoleColor(role: TranscriptMessage["role"]): string {
  switch (role) {
    case "user":
      return THEME.accent;
    case "planner":
    case "sub_agent":
      return THEME.warning;
    case "assistant":
    case "news_ai":
      return THEME.success;
    case "system":
    default:
      return THEME.textMuted;
  }
}

/**
 * Tier 2 (/<task_name> Planner View):
 * High-level task header, PLAN_COMPILED tree, strictly 1-line collapsed
 * sub-agent roster summaries, and direct Planner conversation scrollbox.
 */
export const TaskPlannerView: Component<TaskPlannerViewProps> = (props) => {
  const [selectedAgentIdx, setSelectedAgentIdx] = createSignal(0);

  useKeyboard((event) => {
    if (!props.focused) return;
    if (event.name === "escape") {
      event.preventDefault?.();
      props.onBackToDashboard?.();
      return;
    }
    if (event.name === "s" && !event.ctrl && !event.meta) {
      event.preventDefault?.();
      props.onOpenSubAgentPicker?.();
      return;
    }
    const len = props.subAgents.length;
    if (len > 0) {
      if (event.name === "j" || event.name === "down") {
        event.preventDefault?.();
        setSelectedAgentIdx((i) => (i + 1) % len);
        return;
      }
      if (event.name === "k" || event.name === "up") {
        event.preventDefault?.();
        setSelectedAgentIdx((i) => (i - 1 + len) % len);
        return;
      }
      if (event.name === "return" || event.name === "enter") {
        const agent = props.subAgents[Math.min(selectedAgentIdx(), len - 1)];
        if (agent) {
          event.preventDefault?.();
          props.onSelectSubAgent?.(agent.id);
        }
      }
    }
  });

  return (
    <box
      flexDirection="column"
      flexGrow={1}
      width="100%"
      height="100%"
      backgroundColor={THEME.bg}
      overflow="hidden"
    >
      {/* Task header & breadcrumb bar */}
      <box
        flexDirection="row"
        justifyContent="space-between"
        alignItems="center"
        width="100%"
        minHeight={3}
        backgroundColor={THEME.surface}
        border={["bottom"]}
        borderStyle="single"
        borderColor={THEME.border}
        paddingX={1}
        gap={1}
        flexShrink={0}
      >
        <box flexDirection="row" gap={1} alignItems="center" flexShrink={1} minWidth={0}>
          <box
            backgroundColor={THEME.surfaceAlt}
            paddingX={1}
            onMouseDown={() => props.onBackToDashboard?.()}
          >
            <text fg={THEME.accent}>[← /dashboard]</text>
          </box>
          <Show
            when={props.task}
            fallback={
              <text fg={THEME.textMuted}>
                <strong>No active task selected</strong>
              </text>
            }
          >
            {(task) => (
              <box flexDirection="row" gap={1} alignItems="center" flexShrink={1} minWidth={0}>
                <text fg={THEME.text} wrapMode="none">
                  <strong>{stripSingleLineControls(task().goal)}</strong>
                </text>
                <box backgroundColor={THEME.badgeModel} paddingX={1} flexShrink={0}>
                  <text fg={THEME.text}>
                    {stripSingleLineControls(task().phase)} ·{" "}
                    {stripSingleLineControls(task().status)}
                  </text>
                </box>
              </box>
            )}
          </Show>
        </box>
        <box
          backgroundColor={THEME.badgeAgent}
          paddingX={1}
          flexShrink={0}
          onMouseDown={() => props.onOpenSubAgentPicker?.()}
        >
          <text fg={THEME.text}>[Sub-Agents (/sub_agent)]</text>
        </box>
      </box>

      {/* Plan tree (PLAN_COMPILED) */}
      <box
        flexDirection="column"
        width="100%"
        backgroundColor={THEME.surface}
        border={["bottom"]}
        borderStyle="single"
        borderColor={THEME.border}
        paddingX={1}
        paddingY={0}
        flexShrink={0}
      >
        <text fg={THEME.accent}>
          <strong>PLAN_COMPILED</strong> ({props.planSteps.length})
        </text>
        <Show
          when={props.planSteps.length > 0}
          fallback={<text fg={THEME.textMuted}>No compiled plan steps yet.</text>}
        >
          <For each={props.planSteps}>
            {(step) => {
              const badge = createMemo(() => planStepBadge(step.status));
              return (
                <box flexDirection="row" width="100%" minWidth={0} height={1} gap={1}>
                  <text fg={badge().color} flexShrink={0}>
                    {badge().glyph} {badge().label}
                  </text>
                  <text fg={THEME.textMuted} flexShrink={0}>
                    {step.index}.
                  </text>
                  <text fg={THEME.text} wrapMode="none" flexGrow={1}>
                    {stripSingleLineControls(step.title)}
                  </text>
                  <Show when={step.agentRole}>
                    <text fg={THEME.accent} flexShrink={0}>
                      [{stripSingleLineControls(step.agentRole!)}]
                    </text>
                  </Show>
                </box>
              );
            }}
          </For>
        </Show>
      </box>

      {/* Sub-Agent Roster: STRICTLY minimal 1-line collapsed summaries */}
      <box
        flexDirection="column"
        width="100%"
        backgroundColor={THEME.surfaceAlt}
        border={["bottom"]}
        borderStyle="single"
        borderColor={THEME.border}
        paddingX={1}
        paddingY={0}
        flexShrink={0}
      >
        <text fg={THEME.accent}>
          <strong>Sub-Agents</strong> ({props.subAgents.length})
        </text>
        <Show
          when={props.subAgents.length > 0}
          fallback={<text fg={THEME.textMuted}>No sub-agents spawned.</text>}
        >
          <For each={props.subAgents}>
            {(agent) => {
              const badge = createMemo(() => subAgentStatusBadge(agent.status));
              const line = createMemo(
                () =>
                  `${badge().glyph} ${stripSingleLineControls(agent.role)} — ${collapseToSingleLine(agent.summary, 68)} (${agent.stepsCompleted}/${agent.totalSteps})`,
              );
              return (
                <box
                  flexDirection="row"
                  width="100%"
                  minWidth={0}
                  height={1}
                  onMouseDown={() => props.onSelectSubAgent?.(agent.id)}
                >
                  <text fg={THEME.text} wrapMode="none">
                    {line()}
                  </text>
                </box>
              );
            }}
          </For>
        </Show>
      </box>

      {/* Direct Planner conversation */}
      <scrollbox
        ref={props.scrollBoxRef}
        flexGrow={1}
        width="100%"
        scrollY={true}
        scrollX={false}
        stickyScroll={true}
        stickyStart="bottom"
        focused={props.focused}
        paddingX={1}
      >
        <Show
          when={props.messages.length > 0}
          fallback={
            <box paddingY={1}>
              <text fg={THEME.textMuted}>
                No Planner messages yet. Send an instruction to coordinate this task.
              </text>
            </box>
          }
        >
          <box flexDirection="column" gap={1} width="100%">
            <For each={props.messages}>
              {(msg) => (
                <box
                  flexDirection="column"
                  width="100%"
                  backgroundColor={msg.role === "user" ? THEME.surface : THEME.bg}
                  paddingX={1}
                >
                  <box flexDirection="row" gap={1}>
                    <text fg={messageRoleColor(msg.role)}>
                      <strong>
                        {stripSingleLineControls(
                          msg.author || msg.role.toUpperCase(),
                        )}
                      </strong>
                    </text>
                    <Show when={msg.timestamp}>
                      <text fg={THEME.textMuted}>{msg.timestamp}</text>
                    </Show>
                  </box>
                  <text
                    fg={THEME.text}
                    wrapMode={msg.role === "sub_agent" ? "none" : "word"}
                    selectable={true}
                  >
                    {msg.role === "sub_agent"
                      ? collapseToSingleLine(msg.content, 80)
                      : stripTerminalControls(msg.content)}
                  </text>
                </box>
              )}
            </For>
          </box>
        </Show>
      </scrollbox>
    </box>
  );
};
