import { createMemo, Show, type Component } from "solid-js";
import type { LayoutBreakpoint } from "../bridge/types";
import { THEME } from "../theme/palette";

export interface StatusFooterProps {
  tokensUsed: number;
  tokensLimit: number;
  breakpoint: LayoutBreakpoint;
  pendingGatesCount: number;
  activeTasksCount: number;
  statusMessage?: string;
  runtimeLabel?: string;
}

function formatTokenCount(n: number): string {
  if (n >= 1000) {
    return `${(n / 1000).toFixed(1).replace(/\.0$/, "")}k`;
  }
  return String(Math.max(0, Math.round(n)));
}

function renderMeterBar(ratio: number, width = 10): string {
  const clamped = Math.max(0, Math.min(1, ratio));
  const filled = Math.round(clamped * width);
  return `${"▓".repeat(filled)}${"░".repeat(Math.max(0, width - filled))}`;
}

/**
 * StatusFooter renders Chrome Elements 14–15:
 * (14) Context meter (visual token bar + used / limit percentage)
 * (15) Footer/status line (runtime info, layout breakpoint, pending gates, active tasks, status)
 */
export const StatusFooter: Component<StatusFooterProps> = (props) => {
  const ratio = createMemo(() =>
    props.tokensLimit > 0 ? props.tokensUsed / props.tokensLimit : 0,
  );
  const pct = createMemo(() =>
    Math.min(100, Math.max(0, Math.round(ratio() * 100))),
  );
  const meterColor = createMemo(() => {
    if (pct() >= 90) return THEME.error;
    if (pct() >= 70) return THEME.warning;
    return THEME.success;
  });
  const isCompact = createMemo(() => props.breakpoint === "compact");

  return (
    <box
      flexDirection="row"
      justifyContent="space-between"
      alignItems="center"
      width="100%"
      height={2}
      paddingX={1}
      backgroundColor={THEME.surface}
      border={["top"]}
      borderStyle="single"
      borderColor={THEME.border}
      flexShrink={0}
      gap={1}
    >
      {/* Element 14: Context meter */}
      <box flexDirection="row" gap={1} flexShrink={0}>
        <text fg={THEME.textMuted}>ctx</text>
        <text fg={meterColor()}>{renderMeterBar(ratio(), isCompact() ? 6 : 10)}</text>
        <text fg={THEME.text}>
          {formatTokenCount(props.tokensUsed)}/{formatTokenCount(props.tokensLimit)} ({pct()}%)
        </text>
      </box>

      {/* Element 15: Footer / status line */}
      <box flexDirection="row" gap={1} flexShrink={1} justifyContent="flex-end">
        <Show when={!isCompact() && props.statusMessage}>
          <text fg={THEME.textMuted} wrapMode="none">
            {props.statusMessage}
          </text>
          <text fg={THEME.textMuted}>│</text>
        </Show>
        <text fg={props.pendingGatesCount > 0 ? THEME.warning : THEME.textMuted}>
          gates:{props.pendingGatesCount}
        </text>
        <text fg={props.activeTasksCount > 0 ? THEME.accent : THEME.textMuted}>
          tasks:{props.activeTasksCount}
        </text>
        <Show when={!isCompact()}>
          <text fg={THEME.textMuted}>[{props.breakpoint}]</text>
          <text fg={THEME.textMuted}>{props.runtimeLabel ?? "opentui"}</text>
        </Show>
      </box>
    </box>
  );
};
