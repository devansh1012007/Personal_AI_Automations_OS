import { createMemo, createSignal, For, Show, type Component } from "solid-js";
import type { ScrollBoxRenderable } from "@opentui/core";
import type { ToolExecutionCard, TranscriptMessage } from "../bridge/types";
import { THEME } from "../theme/palette";
import { stripTerminalControls } from "../utils/sanitize";

/**
 * Copy text to the terminal clipboard via the OSC-52 escape sequence.
 * Safe in headless/test environments (no-op if stdout is unavailable).
 */
export function copyToClipboardOsc52(text: string): boolean {
  try {
    if (!text) return false;
    const encoded = Buffer.from(text, "utf8").toString("base64");
    const sequence = `\x1b]52;c;${encoded}\x07`;
    if (
      typeof process !== "undefined" &&
      process.stdout &&
      typeof process.stdout.write === "function"
    ) {
      process.stdout.write(sequence);
      return true;
    }
    return false;
  } catch {
    return false;
  }
}

export interface TranscriptPaneProps {
  messages: TranscriptMessage[];
  stickyFollow?: boolean;
  onToggleStickyFollow?: () => void;
  onCopyText?: (text: string) => void;
  focused?: boolean;
  scrollBoxRef?: (el: ScrollBoxRenderable) => void;
}

function toolStatusBadge(status: ToolExecutionCard["status"]): {
  glyph: string;
  color: string;
} {
  switch (status) {
    case "success":
      return { glyph: "✓", color: THEME.success };
    case "running":
      return { glyph: "◐", color: THEME.warning };
    case "error":
      return { glyph: "✖", color: THEME.error };
    default:
      return { glyph: "○", color: THEME.textMuted };
  }
}

function roleStyle(role: TranscriptMessage["role"]): { color: string } {
  switch (role) {
    case "user":
      return { color: THEME.accent };
    case "assistant":
    case "news_ai":
      return { color: THEME.success };
    case "planner":
    case "sub_agent":
      return { color: THEME.warning };
    case "system":
    default:
      return { color: THEME.textMuted };
  }
}

/**
 * ToolCardView renders Chrome Element (9):
 * Expandable/collapsible tool execution card inside assistant/agent turns.
 */
export const ToolCardView: Component<{ card: ToolExecutionCard }> = (props) => {
  const [expanded, setExpanded] = createSignal(!(props.card.collapsed ?? true));
  const badge = createMemo(() => toolStatusBadge(props.card.status));
  const durationLabel = createMemo(() =>
    props.card.duration_ms !== undefined ? `${props.card.duration_ms}ms` : "",
  );

  const safeToolName = createMemo(() => stripTerminalControls(props.card.tool_name));
  const safeSummary = createMemo(() => stripTerminalControls(props.card.summary));

  return (
    <box
      flexDirection="column"
      backgroundColor={THEME.surfaceAlt}
      border={true}
      borderStyle="rounded"
      borderColor={THEME.border}
      paddingX={1}
      width="100%"
      onMouseDown={() => setExpanded((prev) => !prev)}
    >
      <box flexDirection="row" justifyContent="space-between" width="100%" gap={1}>
        <box flexDirection="row" gap={1} flexShrink={1}>
          <text fg={badge().color}>{badge().glyph}</text>
          <text fg={THEME.text}>
            <strong>{safeToolName()}</strong>
          </text>
          <Show when={!expanded()}>
            <text fg={THEME.textMuted} wrapMode="none">
              {safeSummary()}
            </text>
          </Show>
        </box>
        <box flexDirection="row" gap={1} flexShrink={0}>
          <Show when={durationLabel()}>
            <text fg={THEME.textMuted}>{durationLabel()}</text>
          </Show>
          <text fg={THEME.textMuted}>{expanded() ? "▾" : "▸"}</text>
        </box>
      </box>
      <Show when={expanded()}>
        <box paddingY={0}>
          <text fg={THEME.textMuted} wrapMode="word" selectable={true}>
            {safeSummary()}
          </text>
        </box>
      </Show>
    </box>
  );
};

/**
 * TranscriptPane renders Chrome Elements 8 & 9:
 * (8) Message transcript inside OpenTUI <scrollbox> with smooth scrollback,
 *     sticky auto-follow toggle, mouse wheel support, and OSC-52 copy helper.
 * (9) Tool execution cards rendered cleanly inside assistant/agent turns.
 */
export const TranscriptPane: Component<TranscriptPaneProps> = (props) => {
  const [internalSticky, setInternalSticky] = createSignal(true);
  const sticky = () => props.stickyFollow ?? internalSticky();
  const [copiedId, setCopiedId] = createSignal<string | null>(null);

  const toggleSticky = () => {
    if (props.onToggleStickyFollow) {
      props.onToggleStickyFollow();
    } else {
      setInternalSticky((prev) => !prev);
    }
  };

  const handleCopy = (id: string, text: string) => {
    copyToClipboardOsc52(text);
    props.onCopyText?.(text);
    setCopiedId(id);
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
      {/* Subtle transcript toolbar */}
      <box
        flexDirection="row"
        justifyContent="space-between"
        alignItems="center"
        width="100%"
        height={1}
        paddingX={1}
        flexShrink={0}
      >
        <text fg={THEME.textMuted}>Transcript ({props.messages.length})</text>
        <box flexDirection="row" gap={1}>
          <box onMouseDown={toggleSticky}>
            <text fg={sticky() ? THEME.success : THEME.textMuted}>
              {sticky() ? "● auto-follow" : "○ follow paused"}
            </text>
          </box>
        </box>
      </box>

      {/* Smooth scrollback viewport */}
      <scrollbox
        ref={props.scrollBoxRef}
        flexGrow={1}
        width="100%"
        scrollY={true}
        scrollX={false}
        stickyScroll={sticky()}
        stickyStart="bottom"
        focused={props.focused}
        paddingX={1}
      >
        <Show
          when={props.messages.length > 0}
          fallback={
            <box flexDirection="column" paddingY={1}>
              <text fg={THEME.textMuted}>
                No messages yet. Type a prompt below to start a session.
              </text>
            </box>
          }
        >
          <box flexDirection="column" gap={1} width="100%">
            <For each={props.messages}>
              {(msg) => {
                const role = () => roleStyle(msg.role);
                const safeAuthor = () =>
                  stripTerminalControls(msg.author || msg.role.toUpperCase());
                const safeContent = () => stripTerminalControls(msg.content);
                return (
                  <box
                    flexDirection="column"
                    width="100%"
                    backgroundColor={msg.role === "user" ? THEME.surface : THEME.bg}
                    paddingX={1}
                    gap={0}
                  >
                    <box flexDirection="row" justifyContent="space-between" width="100%">
                      <box flexDirection="row" gap={1}>
                        <text fg={role().color}>
                          <strong>{safeAuthor()}</strong>
                        </text>
                        <Show when={msg.timestamp}>
                          <text fg={THEME.textMuted}>{msg.timestamp}</text>
                        </Show>
                      </box>
                      <box onMouseDown={() => handleCopy(msg.id, safeContent())}>
                        <text fg={copiedId() === msg.id ? THEME.success : THEME.textMuted}>
                          {copiedId() === msg.id ? "[copied]" : "[copy]"}
                        </text>
                      </box>
                    </box>

                    <text fg={THEME.text} wrapMode="word" selectable={true}>
                      {safeContent()}
                    </text>

                    <Show when={msg.tool_cards && msg.tool_cards.length > 0}>
                      <box flexDirection="column" gap={0} width="100%">
                        <For each={msg.tool_cards}>
                          {(card) => <ToolCardView card={card} />}
                        </For>
                      </box>
                    </Show>
                  </box>
                );
              }}
            </For>
          </box>
        </Show>
      </scrollbox>
    </box>
  );
};
