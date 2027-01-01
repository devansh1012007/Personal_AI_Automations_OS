import { createMemo, Show, type Component } from "solid-js";
import type { ConnectionStatus, LayoutBreakpoint } from "../bridge/types";
import { THEME } from "../theme/palette";
import { stripSingleLineControls } from "../utils/sanitize";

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
  compactChrome?: boolean;
  onOpenModel?: () => void;
  onToggleSidebar?: () => void;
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
  const isUltraCompact = createMemo(() => props.compactChrome === true);
  const safeProject = createMemo(() => stripSingleLineControls(props.project));
  const safeBranch = createMemo(() => stripSingleLineControls(props.branch));
  const safeTitle = createMemo(() => stripSingleLineControls(props.sessionTitle));
  const safeModel = createMemo(() => stripSingleLineControls(props.model));
  const safeAgent = createMemo(() => stripSingleLineControls(props.agent));
  const safePerm = createMemo(() => stripSingleLineControls(props.permission));

  return (
    <box
      flexDirection="column"
      width="100%"
      minWidth={0}
      backgroundColor={THEME.surface}
      border={isUltraCompact() ? [] : ["bottom"]}
      borderStyle={isUltraCompact() ? undefined : "single"}
      borderColor={isUltraCompact() ? undefined : THEME.border}
      paddingX={1}
      flexShrink={0}
    >
      {/* Row 1: App header (1), Project (2), Branch (3), Session title (4) */}
      <box
        flexDirection="row"
        justifyContent="space-between"
        width="100%"
        minWidth={0}
        gap={1}
      >
        <box flexDirection="row" gap={1} flexShrink={1} minWidth={0}>
          <text fg={THEME.accent} flexShrink={0}>
            <strong>{props.appName ?? "PAA"}</strong>
          </text>
          <Show when={!isCompact() && !isUltraCompact()}>
            <text fg={THEME.textMuted} flexShrink={0}>
              v{props.version ?? "0.1.0"}
            </text>
          </Show>
          <text fg={conn().color} flexShrink={0}>
            {conn().glyph} {conn().label}
          </text>
          <text fg={THEME.textMuted} flexShrink={0}>│</text>
          <text fg={THEME.text} wrapMode="none">
            {safeProject()}
          </text>
          <text fg={THEME.textMuted} wrapMode="none">
            ⎇ {safeBranch()}
          </text>
        </box>

        <Show
          when={!isUltraCompact()}
          fallback={
            <box flexDirection="row" gap={1} flexShrink={1} minWidth={0} justifyContent="flex-end">
              <Show when={!isCompact()}>
                <text fg={THEME.text} wrapMode="none">
                  {safeTitle()}
                </text>
              </Show>
              <box
                backgroundColor={THEME.badgeModel}
                paddingX={1}
                onMouseDown={() => props.onOpenModel?.()}
              >
                <text fg={THEME.text} wrapMode="none">
                  {safeModel()}
                </text>
              </box>
            </box>
          }
        >
          <Show when={!isCompact()}>
            <box flexDirection="row" flexShrink={1} minWidth={0} justifyContent="flex-end">
              <text fg={THEME.text} wrapMode="none">
                {safeTitle()}
              </text>
            </box>
          </Show>
        </Show>
      </box>

      {/* Row 2: Session title on compact + Model (5), Agent (6), Permission (7) badges */}
      <Show when={!isUltraCompact()}>
        <box
          flexDirection="row"
          justifyContent="space-between"
          width="100%"
          minWidth={0}
          gap={1}
        >
          <Show
            when={isCompact()}
            fallback={
              <box onMouseDown={() => props.onToggleSidebar?.()}>
                <text fg={THEME.textMuted} wrapMode="none">
                  ctrl+k cmds · ctrl+l sidebar · ? help
                </text>
              </box>
            }
          >
            <text fg={THEME.text} wrapMode="none" flexShrink={1}>
              {safeTitle()}
            </text>
          </Show>

          <box flexDirection="row" gap={1} flexShrink={0}>
            <box
              backgroundColor={THEME.badgeModel}
              paddingX={1}
              onMouseDown={() => props.onOpenModel?.()}
            >
              <text fg={THEME.text} wrapMode="none">
                model:{safeModel()}
              </text>
            </box>
            <box backgroundColor={THEME.badgeAgent} paddingX={1}>
              <text fg={THEME.text} wrapMode="none">
                agent:{safeAgent()}
              </text>
            </box>
            <box backgroundColor={THEME.badgePerm} paddingX={1}>
              <text fg={THEME.text} wrapMode="none">
                perm:{safePerm()}
              </text>
            </box>
          </box>
        </box>
      </Show>
    </box>
  );
};
