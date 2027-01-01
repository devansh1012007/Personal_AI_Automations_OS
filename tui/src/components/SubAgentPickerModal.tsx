import {
  For,
  Show,
  createEffect,
  createMemo,
  createSelector,
  createSignal,
  type Component,
} from "solid-js";
import { useKeyboard } from "@opentui/solid";
import type { KeyEvent } from "@opentui/core";
import type { ToolExecutionCard } from "../bridge/types";
import { THEME } from "../theme/palette";
import {
  collapseToSingleLine,
  stripSingleLineControls,
} from "../utils/sanitize";

export { collapseToSingleLine };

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

export interface SubAgentPickerModalProps {
  visible: boolean;
  taskLabel: string;
  subAgents: SubAgentSummary[];
  selectedIndex?: number;
  onSelect: (subAgent: SubAgentSummary) => void;
  onClose: () => void;
}

export function subAgentStatusBadge(status: SubAgentSummary["status"]): {
  glyph: string;
  color: string;
} {
  switch (status) {
    case "completed":
      return { glyph: "✓", color: THEME.success };
    case "running":
      return { glyph: "●", color: THEME.warning };
    case "waiting":
      return { glyph: "◐", color: THEME.accent };
    case "failed":
      return { glyph: "✕", color: THEME.error };
    case "idle":
    default:
      return { glyph: "○", color: THEME.textMuted };
  }
}

/**
 * Centered absolute-positioned modal overlay to pick a sub-agent to inspect
 * directly in Tier 3 (/sub_agent).
 */
export const SubAgentPickerModal: Component<SubAgentPickerModalProps> = (props) => {
  const [selectedIndex, setSelectedIndex] = createSignal(props.selectedIndex ?? 0);

  createEffect(() => {
    if (props.visible) {
      setSelectedIndex(props.selectedIndex ?? 0);
    }
  });

  const clampedIndex = createMemo(() => {
    const len = props.subAgents.length;
    if (len === 0) return 0;
    return Math.min(Math.max(selectedIndex(), 0), len - 1);
  });

  const isSelected = createSelector(clampedIndex);

  const moveSelection = (delta: number) => {
    const len = props.subAgents.length;
    if (len === 0) return;
    setSelectedIndex((prev) => (prev + delta + len) % len);
  };

  const selectCurrent = () => {
    const target = props.subAgents[clampedIndex()];
    if (!target) return;
    props.onSelect(target);
  };

  const handleKeyDown = (event: KeyEvent) => {
    if (!props.visible) return;
    if (event.name === "escape") {
      event.preventDefault?.();
      props.onClose();
      return;
    }
    if (event.name === "down") {
      event.preventDefault?.();
      moveSelection(1);
      return;
    }
    if (event.name === "up") {
      event.preventDefault?.();
      moveSelection(-1);
      return;
    }
    if (event.name === "return" || event.name === "enter") {
      event.preventDefault?.();
      selectCurrent();
    }
  };

  useKeyboard(handleKeyDown);

  return (
    <Show when={props.visible}>
      <box
        position="absolute"
        top={0}
        left={0}
        width="100%"
        height="100%"
        backgroundColor={THEME.bg}
        justifyContent="center"
        alignItems="center"
        zIndex={110}
      >
        <box
          flexDirection="column"
          width="80%"
          maxWidth={96}
          height={18}
          backgroundColor={THEME.surface}
          border={true}
          borderStyle="rounded"
          borderColor={THEME.borderFocus}
          paddingX={1}
          paddingY={0}
          gap={0}
        >
          {/* Title bar */}
          <box
            flexDirection="row"
            justifyContent="space-between"
            alignItems="center"
            width="100%"
            height={2}
            border={["bottom"]}
            borderStyle="single"
            borderColor={THEME.border}
            flexShrink={0}
          >
            <text fg={THEME.accent} wrapMode="none">
              <strong>
                Select Sub-Agent — {stripSingleLineControls(props.taskLabel)}
              </strong>
            </text>
            <box onMouseDown={() => props.onClose()}>
              <text fg={THEME.textMuted}>[Esc] Close</text>
            </box>
          </box>

          {/* Sub-agent list */}
          <Show
            when={props.subAgents.length > 0}
            fallback={
              <box
                flexGrow={1}
                justifyContent="center"
                alignItems="center"
                width="100%"
              >
                <text fg={THEME.textMuted}>No sub-agents registered for this task</text>
              </box>
            }
          >
            <scrollbox flexGrow={1} width="100%" scrollY={true} scrollX={false}>
              <box flexDirection="column" width="100%" gap={0}>
                <For each={props.subAgents}>
                  {(agent, index) => {
                    const selected = () => isSelected(index());
                    const badge = createMemo(() => subAgentStatusBadge(agent.status));
                    const oneLine = createMemo(() =>
                      collapseToSingleLine(agent.summary, 64),
                    );
                    return (
                      <box
                        flexDirection="row"
                        justifyContent="space-between"
                        alignItems="center"
                        width="100%"
                        minWidth={0}
                        height={1}
                        paddingX={1}
                        gap={1}
                        backgroundColor={
                          selected() ? THEME.surfaceAlt : THEME.surface
                        }
                        onMouseDown={() => {
                          setSelectedIndex(index());
                          props.onSelect(agent);
                        }}
                        onMouseOver={() => setSelectedIndex(index())}
                      >
                        <box flexDirection="row" gap={1} flexShrink={0}>
                          <text fg={selected() ? THEME.accent : THEME.textMuted}>
                            {selected() ? "▸" : " "}
                          </text>
                          <text fg={badge().color}>{badge().glyph}</text>
                          <text fg={selected() ? THEME.accent : THEME.text}>
                            <strong>{stripSingleLineControls(agent.role)}</strong>
                          </text>
                        </box>
                        <text
                          fg={selected() ? THEME.text : THEME.textMuted}
                          wrapMode="none"
                          flexGrow={1}
                        >
                          {oneLine()}
                        </text>
                        <text fg={THEME.textMuted} flexShrink={0}>
                          {agent.stepsCompleted}/{agent.totalSteps}
                        </text>
                      </box>
                    );
                  }}
                </For>
              </box>
            </scrollbox>
          </Show>

          {/* Footer */}
          <box
            flexDirection="row"
            justifyContent="center"
            alignItems="center"
            width="100%"
            height={2}
            border={["top"]}
            borderStyle="single"
            borderColor={THEME.border}
            flexShrink={0}
          >
            <text fg={THEME.textMuted}>
              ↑/↓ Navigate · Enter Inspect · Esc Close
            </text>
          </box>
        </box>
      </box>
    </Show>
  );
};
