import { For, Show, createMemo, createSignal, type Component } from "solid-js";
import { useKeyboard } from "@opentui/solid";
import type { ScrollBoxRenderable } from "@opentui/core";
import type {
  DashboardTaskEntry,
  ToolExecutionCard,
  TranscriptMessage,
} from "../bridge/types";
import {
  subAgentStatusBadge,
  type SubAgentSummary,
} from "../components/SubAgentPickerModal";
import { THEME } from "../theme/palette";
import {
  stripSingleLineControls,
  stripTerminalControls,
} from "../utils/sanitize";

export type { SubAgentSummary };

export interface SubAgentViewProps {
  task: DashboardTaskEntry | null;
  subAgent: SubAgentSummary | null;
  messages: TranscriptMessage[];
  onBackToPlanner?: () => void;
  onSwitchSubAgent?: () => void;
  focused?: boolean;
  scrollBoxRef?: (el: ScrollBoxRenderable) => void;
}

function toolCardStatusStyle(status: ToolExecutionCard["status"]): {
  glyph: string;
  label: string;
  color: string;
} {
  switch (status) {
    case "success":
      return { glyph: "✓", label: "ok", color: THEME.success };
    case "running":
      return { glyph: "◐", label: "running", color: THEME.warning };
    case "error":
      return { glyph: "✖", label: "error", color: THEME.error };
    default:
      return { glyph: "○", label: "idle", color: THEME.textMuted };
  }
}

function roleColor(role: TranscriptMessage["role"]): string {
  switch (role) {
    case "user":
      return THEME.accent;
    case "sub_agent":
    case "planner":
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
 * Verbose expandable/collapsible tool execution card for Tier 3 direct view.
 * Defaults to expanded so full tool execution detail is immediately visible;
 * clicking toggles expansion.
 */
const VerboseToolCard: Component<{
  card: ToolExecutionCard;
  expanded: boolean;
  onToggle: () => void;
}> = (props) => {
  const style = createMemo(() => toolCardStatusStyle(props.card.status));
  const durationLabel = createMemo(() =>
    props.card.duration_ms !== undefined ? `${props.card.duration_ms}ms` : "",
  );

  return (
    <box
      flexDirection="column"
      width="100%"
      backgroundColor={THEME.surfaceAlt}
      border={true}
      borderStyle="rounded"
      borderColor={THEME.border}
      paddingX={1}
      onMouseDown={() => props.onToggle()}
    >
      <box flexDirection="row" justifyContent="space-between" width="100%" minWidth={0} gap={1}>
        <box flexDirection="row" gap={1} flexShrink={1} minWidth={0}>
          <text fg={style().color}>{style().glyph}</text>
          <text fg={THEME.text} wrapMode="none">
            <strong>{stripSingleLineControls(props.card.tool_name)}</strong>
          </text>
          <box backgroundColor={THEME.surface} paddingX={1} flexShrink={0}>
            <text fg={style().color}>{style().label}</text>
          </box>
        </box>
        <box flexDirection="row" gap={1} flexShrink={0}>
          <Show when={durationLabel()}>
            <text fg={THEME.textMuted}>{durationLabel()}</text>
          </Show>
          <text fg={THEME.textMuted}>{props.expanded ? "▾" : "▸"}</text>
        </box>
      </box>
      <Show when={props.expanded}>
        <box paddingY={0}>
          <text fg={THEME.textMuted} wrapMode="word" selectable={true}>
            {stripTerminalControls(props.card.summary)}
          </text>
        </box>
      </Show>
    </box>
  );
};

/**
 * Tier 3 (/sub_agent Direct View):
 * Full-detail sub-agent view with breadcrumbs, status & step progress,
 * verbose expandable tool-execution cards (subAgent.toolCalls + msg.tool_cards),
 * and full direct sub-agent chat transcript inside <scrollbox>.
 */
export const SubAgentView: Component<SubAgentViewProps> = (props) => {
  const [expandedCards, setExpandedCards] = createSignal<Record<string, boolean>>({});

  const isCardExpanded = (card: ToolExecutionCard): boolean => {
    const override = expandedCards()[card.id];
    if (override !== undefined) return override;
    return !(card.collapsed ?? false);
  };

  const toggleCard = (card: ToolExecutionCard) => {
    const next = !isCardExpanded(card);
    setExpandedCards((prev) => ({ ...prev, [card.id]: next }));
  };

  const allToolCards = createMemo<ToolExecutionCard[]>(() => {
    const cards: ToolExecutionCard[] = [];
    const seen = new Set<string>();
    for (const card of props.subAgent?.toolCalls ?? []) {
      if (!seen.has(card.id)) {
        seen.add(card.id);
        cards.push(card);
      }
    }
    for (const msg of props.messages) {
      for (const card of msg.tool_cards ?? []) {
        if (!seen.has(card.id)) {
          seen.add(card.id);
          cards.push(card);
        }
      }
    }
    return cards;
  });

  const agentBadge = createMemo(() =>
    props.subAgent ? subAgentStatusBadge(props.subAgent.status) : null,
  );

  useKeyboard((event) => {
    if (!props.focused) return;
    if (event.name === "escape") {
      event.preventDefault?.();
      props.onBackToPlanner?.();
      return;
    }
    if (event.name === "s" && !event.ctrl && !event.meta) {
      event.preventDefault?.();
      props.onSwitchSubAgent?.();
      return;
    }
    if (event.name === "e" && !event.ctrl && !event.meta) {
      event.preventDefault?.();
      const cards = allToolCards();
      const anyCollapsed = cards.some((c) => !isCardExpanded(c));
      const next: Record<string, boolean> = {};
      for (const c of cards) next[c.id] = anyCollapsed;
      setExpandedCards(next);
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
      {/* Breadcrumb & sub-agent header */}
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
            onMouseDown={() => props.onBackToPlanner?.()}
          >
            <text fg={THEME.accent}>[← Planner]</text>
          </box>
          <Show
            when={props.subAgent}
            fallback={
              <text fg={THEME.textMuted}>
                <strong>No sub-agent selected</strong>
              </text>
            }
          >
            {(agent) => (
              <box flexDirection="row" gap={1} alignItems="center" flexShrink={1} minWidth={0}>
                <text fg={agentBadge()?.color ?? THEME.textMuted}>
                  {agentBadge()?.glyph ?? "○"}
                </text>
                <text fg={THEME.text} wrapMode="none">
                  <strong>{stripSingleLineControls(agent().role)}</strong>
                </text>
                <box backgroundColor={THEME.badgeModel} paddingX={1} flexShrink={0}>
                  <text fg={THEME.text}>
                    {stripSingleLineControls(agent().status)} ·{" "}
                    {agent().stepsCompleted}/{agent().totalSteps}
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
          onMouseDown={() => props.onSwitchSubAgent?.()}
        >
          <text fg={THEME.text}>[Switch Sub-Agent]</text>
        </box>
      </box>

      {/* Main scrollable body: full tool execution cards + direct transcript */}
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
        <box flexDirection="column" gap={1} width="100%">
          {/* Task context line if present */}
          <Show when={props.task}>
            {(task) => (
              <text fg={THEME.textMuted} wrapMode="none">
                Task: {stripSingleLineControls(task().goal)} (
                {stripSingleLineControls(task().phase)})
              </text>
            )}
          </Show>

          {/* Verbose tool execution cards */}
          <Show when={allToolCards().length > 0}>
            <box flexDirection="column" gap={0} width="100%">
              <text fg={THEME.accent}>
                <strong>Tool Executions ({allToolCards().length})</strong>
              </text>
              <For each={allToolCards()}>
                {(card) => (
                  <VerboseToolCard
                    card={card}
                    expanded={isCardExpanded(card)}
                    onToggle={() => toggleCard(card)}
                  />
                )}
              </For>
            </box>
          </Show>

          {/* Direct sub-agent transcript */}
          <box flexDirection="column" gap={1} width="100%">
            <text fg={THEME.accent}>
              <strong>Transcript ({props.messages.length})</strong>
            </text>
            <Show
              when={props.messages.length > 0}
              fallback={
                <text fg={THEME.textMuted}>
                  No direct messages with this sub-agent yet.
                </text>
              }
            >
              <For each={props.messages}>
                {(msg) => (
                  <box
                    flexDirection="column"
                    width="100%"
                    backgroundColor={msg.role === "user" ? THEME.surface : THEME.bg}
                    paddingX={1}
                    gap={0}
                  >
                    <box flexDirection="row" gap={1}>
                      <text fg={roleColor(msg.role)}>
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
                    <text fg={THEME.text} wrapMode="word" selectable={true}>
                      {stripTerminalControls(msg.content)}
                    </text>
                  </box>
                )}
              </For>
            </Show>
          </box>
        </box>
      </scrollbox>
    </box>
  );
};
