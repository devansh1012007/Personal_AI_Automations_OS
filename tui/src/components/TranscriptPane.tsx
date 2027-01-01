import {
  createEffect,
  createMemo,
  createSignal,
  For,
  onCleanup,
  Show,
  type Component,
} from "solid-js";
import type { ScrollBoxRenderable } from "@opentui/core";
import { useKeyboard } from "@opentui/solid";
import type {
  ToolExecutionCard,
  TranscriptMessage,
  TranscriptVerbosity,
} from "../bridge/types";
import { THEME } from "../theme/palette";
import { stripTerminalControls } from "../utils/sanitize";
import { copyWithFeedback } from "../utils/terminal_caps";
import { ErrorPanel, WarningPanel } from "./ErrorWarningPanel";
import { MarkdownBlock } from "./MarkdownBlock";

const DEFAULT_WINDOW_SIZE = 80;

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
  verbosity?: TranscriptVerbosity;
  onRetryPrompt?: (prompt: string) => void;
  onSwitchModel?: () => void;
  searchHighlightMessageId?: string | null;
  osc8Enabled?: boolean;
}

export function shouldShowMessage(
  msg: TranscriptMessage,
  verbosity: TranscriptVerbosity,
): boolean {
  if (verbosity !== "compact") return true;
  if (msg.failed || msg.severity === "error" || msg.severity === "warning") {
    return true;
  }
  if (msg.role === "system") return false;
  return true;
}

export function filterToolCardsForVerbosity(
  cards: ToolExecutionCard[] | undefined,
  verbosity: TranscriptVerbosity,
): ToolExecutionCard[] {
  if (!cards || cards.length === 0) return [];
  if (verbosity === "compact") {
    return cards.filter((c) => c.status === "error");
  }
  return cards;
}

export function formatDebugMetadata(msg: TranscriptMessage): string {
  const seq = msg.sequence_id !== undefined ? msg.sequence_id : "-";
  return `[seq:${seq} id:${msg.id} role:${msg.role}]`;
}

function toolStatusBadge(status: ToolExecutionCard["status"]): {
  glyph: string;
  label: string;
  color: string;
} {
  switch (status) {
    case "success":
      return { glyph: "✓", label: "OK", color: THEME.success };
    case "running":
      return { glyph: "◐", label: "RUN", color: THEME.running };
    case "error":
      return { glyph: "✖", label: "ERR", color: THEME.error };
    default:
      return { glyph: "○", label: "IDLE", color: THEME.textMuted };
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
export const ToolCardView: Component<{
  card: ToolExecutionCard;
  defaultExpanded?: boolean;
}> = (props) => {
  const [expanded, setExpanded] = createSignal(
    props.defaultExpanded ?? !(props.card.collapsed ?? true),
  );
  createEffect(() => {
    if (props.defaultExpanded !== undefined) {
      setExpanded(props.defaultExpanded);
    }
  });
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
      borderColor={props.card.status === "error" ? THEME.error : THEME.border}
      paddingX={1}
      width="100%"
      minWidth={0}
      onMouseDown={() => setExpanded((prev) => !prev)}
    >
      <box flexDirection="row" justifyContent="space-between" width="100%" minWidth={0} gap={1}>
        <box flexDirection="row" gap={1} flexShrink={1} minWidth={0}>
          <text fg={badge().color} flexShrink={0}>
            {badge().glyph} {badge().label}
          </text>
          <text fg={THEME.text} flexShrink={0}>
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
 * (8) Message transcript inside OpenTUI <scrollbox> with bounded viewport
 *     windowing, smooth scrollback, sticky auto-follow toggle, search highlight,
 *     and OSC-52 copy helper with feedback.
 * (9) Tool execution cards rendered cleanly inside assistant/agent turns.
 */
export const TranscriptPane: Component<TranscriptPaneProps> = (props) => {
  const [internalSticky, setInternalSticky] = createSignal(true);
  const sticky = () => props.stickyFollow ?? internalSticky();
  const [copiedId, setCopiedId] = createSignal<string | null>(null);
  const [copiedLabel, setCopiedLabel] = createSignal<string>("[copied]");
  const [windowLimit, setWindowLimit] = createSignal(DEFAULT_WINDOW_SIZE);
  let copyTimer: ReturnType<typeof setTimeout> | undefined;

  onCleanup(() => {
    if (copyTimer) clearTimeout(copyTimer);
  });

  const verbosity = () => props.verbosity ?? "normal";

  const visibleMessages = createMemo(() => {
    const level = verbosity();
    return props.messages.filter((msg) => shouldShowMessage(msg, level));
  });

  const windowedMessages = createMemo(() => {
    const all = visibleMessages();
    const limit = windowLimit();
    if (all.length <= limit) return all;
    // Ensure search highlight target stays in view if set
    const highlightId = props.searchHighlightMessageId;
    if (highlightId) {
      const idx = all.findIndex((m) => m.id === highlightId);
      if (idx !== -1 && idx < all.length - limit) {
        return all.slice(Math.max(0, idx - 5));
      }
    }
    return all.slice(all.length - limit);
  });

  const hiddenCount = createMemo(
    () => Math.max(0, visibleMessages().length - windowedMessages().length),
  );

  const [forceExpandTools, setForceExpandTools] = createSignal<boolean | null>(null);
  const expandToolCards = createMemo(
    () => forceExpandTools() ?? (verbosity() === "detailed" || verbosity() === "debug"),
  );

  useKeyboard((event) => {
    if (!props.focused) return;
    const key = event.name?.toLowerCase() ?? "";
    if (key === "e" && !event.ctrl && !event.meta) {
      event.preventDefault?.();
      setForceExpandTools((prev) => !(prev ?? (verbosity() === "detailed" || verbosity() === "debug")));
    } else if (key === "y" && !event.ctrl && !event.meta) {
      const msgs = windowedMessages();
      const latest = msgs[msgs.length - 1];
      if (latest) {
        event.preventDefault?.();
        handleCopy(latest.id, latest.content);
      }
    }
  });

  const toggleSticky = () => {
    if (props.onToggleStickyFollow) {
      props.onToggleStickyFollow();
    } else {
      setInternalSticky((prev) => !prev);
    }
  };

  const handleCopy = (id: string, text: string) => {
    const result = copyWithFeedback(text);
    props.onCopyText?.(text);
    setCopiedId(id);
    setCopiedLabel(result.ok ? (result.lines > 1 ? `[copied] (${result.lines}L)` : "[copied]") : "[copy failed]");
    if (copyTimer) clearTimeout(copyTimer);
    copyTimer = setTimeout(() => setCopiedId(null), 1500);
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
        <text fg={THEME.textMuted}>Transcript ({visibleMessages().length})</text>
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
          when={windowedMessages().length > 0}
          fallback={
            <box flexDirection="column" paddingY={1}>
              <text fg={THEME.textMuted}>
                No messages yet. Type a prompt below to start a session.
              </text>
            </box>
          }
        >
          <box flexDirection="column" gap={1} width="100%">
            <Show when={hiddenCount() > 0}>
              <box
                paddingX={1}
                backgroundColor={THEME.surfaceAlt}
                onMouseDown={() => setWindowLimit((prev) => prev + DEFAULT_WINDOW_SIZE)}
              >
                <text fg={THEME.accent}>
                  [Load older messages ({hiddenCount()} hidden)]
                </text>
              </box>
            </Show>
            <For each={windowedMessages()}>
              {(msg) => {
                const role = () => roleStyle(msg.role);
                const safeAuthor = () =>
                  stripTerminalControls(msg.author || msg.role.toUpperCase());
                const safeContent = () => stripTerminalControls(msg.content);
                const isError = () => msg.failed === true || msg.severity === "error";
                const isWarning = () => !isError() && msg.severity === "warning";
                const isHighlighted = () =>
                  props.searchHighlightMessageId === msg.id;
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
                            errorDetails={msg.errorDetails}
                            onCopy={(t) => handleCopy(msg.id, t)}
                          />
                        }
                      >
                        <ErrorPanel
                          title={safeAuthor()}
                          message={safeContent()}
                          timestamp={msg.timestamp}
                          errorDetails={msg.errorDetails}
                          onRetry={retryHandler()}
                          onSwitchModel={props.onSwitchModel}
                          onCopy={(t) => handleCopy(msg.id, t)}
                        />
                      </Show>
                    }
                  >
                    <box
                      flexDirection="column"
                      width="100%"
                      minWidth={0}
                      backgroundColor={msg.role === "user" ? THEME.surface : THEME.bg}
                      border={isHighlighted() ? true : undefined}
                      borderStyle={isHighlighted() ? "rounded" : undefined}
                      borderColor={isHighlighted() ? THEME.borderFocus : undefined}
                      paddingX={1}
                      gap={0}
                    >
                      <box flexDirection="row" justifyContent="space-between" width="100%" minWidth={0}>
                        <box flexDirection="row" gap={1} minWidth={0}>
                          <text fg={role().color}>
                            <strong>{safeAuthor()}</strong>
                          </text>
                          <Show when={isHighlighted()}>
                            <text fg={THEME.accent}>
                              <strong>[MATCH]</strong>
                            </text>
                          </Show>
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
                        <box onMouseDown={() => handleCopy(msg.id, safeContent())}>
                          <text fg={copiedId() === msg.id ? THEME.success : THEME.textMuted}>
                            {copiedId() === msg.id ? copiedLabel() : "[copy]"}
                          </text>
                        </box>
                      </box>

                      <Show when={safeContent().length > 0}>
                        <Show
                          when={msg.role === "assistant" || msg.role === "news_ai"}
                          fallback={
                            <text fg={THEME.text} wrapMode="word" selectable={true}>
                              {safeContent()}
                            </text>
                          }
                        >
                          <MarkdownBlock
                            content={msg.content}
                            osc8Enabled={props.osc8Enabled}
                          />
                        </Show>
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
