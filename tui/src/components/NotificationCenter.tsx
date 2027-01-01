import { For, Show, createMemo, type Component } from "solid-js";
import { THEME } from "../theme/palette";
import {
  stripSingleLineControls,
  stripTerminalControls,
} from "../utils/sanitize";

export type NotificationLevel = "info" | "success" | "warning" | "error";

export interface NotificationItem {
  id: string;
  level: NotificationLevel;
  title: string;
  detail?: string;
  timestamp: string;
  read?: boolean;
  count?: number;
}

export interface NotificationCenterProps {
  notifications: NotificationItem[];
  mode?: "inline" | "drawer";
  maxVisible?: number;
  compact?: boolean;
  onDismiss: (id: string) => void;
  onClearAll: () => void;
}

function levelStyle(level: NotificationLevel): {
  glyph: string;
  tag: string;
  color: string;
} {
  switch (level) {
    case "success":
      return { glyph: "✓", tag: "OK", color: THEME.success };
    case "warning":
      return { glyph: "⚠", tag: "WARN", color: THEME.warning };
    case "error":
      return { glyph: "✕", tag: "ERR", color: THEME.error };
    case "info":
    default:
      return { glyph: "ℹ", tag: "INFO", color: THEME.info };
  }
}

const NotificationRow: Component<{
  item: NotificationItem;
  compact?: boolean;
  onDismiss: (id: string) => void;
}> = (props) => {
  const style = createMemo(() => levelStyle(props.item.level));
  const safeTitle = createMemo(() => stripSingleLineControls(props.item.title));
  const safeDetail = createMemo(() =>
    props.item.detail ? stripTerminalControls(props.item.detail) : "",
  );
  const safeTime = createMemo(() => stripSingleLineControls(props.item.timestamp));
  const repeatCount = createMemo(() =>
    props.item.count && props.item.count > 1 ? props.item.count : 0,
  );

  return (
    <box
      flexDirection="column"
      width="100%"
      minWidth={0}
      backgroundColor={THEME.surfaceAlt}
      border={props.compact ? undefined : true}
      borderStyle={props.compact ? undefined : "rounded"}
      borderColor={props.item.read ? THEME.border : style().color}
      paddingX={1}
      gap={0}
    >
      <box
        flexDirection="row"
        justifyContent="space-between"
        alignItems="center"
        width="100%"
        minWidth={0}
        gap={1}
      >
        <box flexDirection="row" gap={1} alignItems="center" flexShrink={1} minWidth={0}>
          <text fg={style().color} flexShrink={0}>
            <strong>{style().glyph} [{style().tag}]</strong>
          </text>
          <text fg={props.item.read ? THEME.textMuted : THEME.text} wrapMode="none">
            <strong>{safeTitle()}</strong>
          </text>
          <Show when={repeatCount() > 0}>
            <text fg={THEME.warning} flexShrink={0} wrapMode="none">
              ×{repeatCount()}
            </text>
          </Show>
        </box>
        <box flexDirection="row" gap={1} alignItems="center" flexShrink={0}>
          <Show when={safeTime()}>
            <text fg={THEME.textDim} wrapMode="none">
              {safeTime()}
            </text>
          </Show>
          <box onMouseDown={() => props.onDismiss(props.item.id)}>
            <text fg={THEME.textMuted} wrapMode="none">
              [✕]
            </text>
          </box>
        </box>
      </box>
      <Show when={!props.compact && safeDetail()}>
        <text fg={THEME.textMuted} wrapMode="word">
          {safeDetail()}
        </text>
      </Show>
    </box>
  );
};

/**
 * Non-blocking toast / notification center component.
 * - `inline` (default): caps display to the most recent unread items (`maxVisible`, default 3).
 * - `drawer`: displays the full notification history inside a scrollable container.
 */
export const NotificationCenter: Component<NotificationCenterProps> = (props) => {
  const mode = createMemo(() => props.mode ?? "inline");
  const maxVisible = createMemo(() => Math.max(1, props.maxVisible ?? 3));

  const unreadItems = createMemo(() =>
    props.notifications.filter((item) => !item.read),
  );

  const visibleItems = createMemo(() => {
    if (mode() === "drawer") {
      return props.notifications;
    }
    return unreadItems().slice(-maxVisible()).reverse();
  });

  const overflowCount = createMemo(() => {
    if (mode() === "drawer") return 0;
    return Math.max(0, unreadItems().length - maxVisible());
  });

  return (
    <Show when={mode() === "drawer" || visibleItems().length > 0}>
      <box
        flexDirection="column"
        width="100%"
        minWidth={0}
        flexShrink={0}
        backgroundColor={mode() === "drawer" ? THEME.surface : undefined}
        border={mode() === "drawer"}
        borderStyle={mode() === "drawer" ? "rounded" : undefined}
        borderColor={mode() === "drawer" ? THEME.border : undefined}
        paddingX={mode() === "drawer" ? 1 : 0}
        gap={0}
      >
        <box
          flexDirection="row"
          justifyContent="space-between"
          alignItems="center"
          width="100%"
          minWidth={0}
          gap={1}
        >
          <text fg={THEME.textMuted} wrapMode="none">
            <strong>
              {mode() === "drawer"
                ? `Notifications (${props.notifications.length})`
                : `Alerts (${unreadItems().length})`}
            </strong>
          </text>
          <box flexDirection="row" gap={1} alignItems="center" flexShrink={0}>
            <Show when={overflowCount() > 0}>
              <text fg={THEME.textDim} wrapMode="none">
                +{overflowCount()} more
              </text>
            </Show>
            <Show when={props.notifications.length > 0}>
              <box onMouseDown={() => props.onClearAll()}>
                <text fg={THEME.accent} wrapMode="none">
                  [Clear All]
                </text>
              </box>
            </Show>
          </box>
        </box>

        <Show
          when={mode() === "drawer"}
          fallback={
            <box flexDirection="column" width="100%" minWidth={0} gap={0}>
              <For each={visibleItems()}>
                {(item) => (
                  <NotificationRow
                    item={item}
                    compact={props.compact}
                    onDismiss={props.onDismiss}
                  />
                )}
              </For>
            </box>
          }
        >
          <Show
            when={visibleItems().length > 0}
            fallback={
              <box paddingY={1}>
                <text fg={THEME.textMuted}>No notifications.</text>
              </box>
            }
          >
            <scrollbox
              flexGrow={1}
              width="100%"
              scrollY={true}
              scrollX={false}
            >
              <box flexDirection="column" width="100%" minWidth={0} gap={0}>
                <For each={visibleItems()}>
                  {(item) => (
                    <NotificationRow
                      item={item}
                      compact={props.compact}
                      onDismiss={props.onDismiss}
                    />
                  )}
                </For>
              </box>
            </scrollbox>
          </Show>
        </Show>
      </box>
    </Show>
  );
};
