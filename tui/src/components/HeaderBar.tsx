import { createMemo, Show, type Component } from "solid-js";
import type { ConnectionStatus, LayoutBreakpoint } from "../bridge/types";
import { THEME } from "../theme/palette";

export interface HeaderBarProps {
  appName?: string;
  version?: string;
  connectionStatus: ConnectionStatus;
  project: string;
  branch: string;
  sessionTitle: string;
  model: string;
  agent: string;
  permission: string;
  breakpoint: LayoutBreakpoint;
}

function statusDot(status: ConnectionStatus): { glyph: string; color: string; label: string } {
  switch (status) {
    case "connected":
      return { glyph: "●", color: THEME.success, label: "online" };
    case "connecting":
    case "reconnecting":
      return { glyph: "◐", color: THEME.warning, label: status };
    case "disconnected":
    default:
      return { glyph: "○", color: THEME.textMuted, label: "offline" };
  }
}

/**
 * HeaderBar renders Chrome Elements 1–7:
 * (1) Application header (app name + version + connection status)
 * (2) Project indicator
 * (3) Branch indicator
 * (4) Session title
 * (5) Model indicator
 * (6) Agent indicator
 * (7) Permission indicator
 */
export const HeaderBar: Component<HeaderBarProps> = (props) => {
  const conn = createMemo(() => statusDot(props.connectionStatus));
  const isCompact = createMemo(() => props.breakpoint === "compact");

  return (
    <box
      flexDirection="column"
      width="100%"
      backgroundColor={THEME.surface}
      border={["bottom"]}
      borderStyle="single"
      borderColor={THEME.border}
      paddingX={1}
      flexShrink={0}
    >
      {/* Row 1: App header (1), Project (2), Branch (3), Session title (4) */}
      <box flexDirection="row" justifyContent="space-between" width="100%" gap={1}>
        <box flexDirection="row" gap={1} flexShrink={0}>
          <text fg={THEME.accent}>
            <strong>{props.appName ?? "PAA"}</strong>
          </text>
          <Show when={!isCompact()}>
            <text fg={THEME.textMuted}>v{props.version ?? "0.1.0"}</text>
          </Show>
          <text fg={conn().color}>
            {conn().glyph} {conn().label}
          </text>
          <text fg={THEME.textMuted}>│</text>
          <text fg={THEME.text}>{props.project}</text>
          <text fg={THEME.textMuted}>⎇ {props.branch}</text>
        </box>

        <Show when={!isCompact()}>
          <box flexDirection="row" flexShrink={1} justifyContent="flex-end">
            <text fg={THEME.text} wrapMode="none">
              {props.sessionTitle}
            </text>
          </box>
        </Show>
      </box>

      {/* Row 2: Session title on compact + Model (5), Agent (6), Permission (7) badges */}
      <box flexDirection="row" justifyContent="space-between" width="100%" gap={1}>
        <Show
          when={isCompact()}
          fallback={<text fg={THEME.textMuted}>ctrl+k cmds · ctrl+l sidebar</text>}
        >
          <text fg={THEME.text} wrapMode="none">
            {props.sessionTitle}
          </text>
        </Show>

        <box flexDirection="row" gap={1} flexShrink={0}>
          <box backgroundColor={THEME.badgeModel} paddingX={1}>
            <text fg={THEME.text}>model:{props.model}</text>
          </box>
          <box backgroundColor={THEME.badgeAgent} paddingX={1}>
            <text fg={THEME.text}>agent:{props.agent}</text>
          </box>
          <box backgroundColor={THEME.badgePerm} paddingX={1}>
            <text fg={THEME.text}>perm:{props.permission}</text>
          </box>
        </box>
      </box>
    </box>
  );
};
