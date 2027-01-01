import { createMemo, Show, type Component } from "solid-js";
import { THEME } from "../theme/palette";

export interface ProgressBannerProps {
  activeTask?: string;
  phase?: string;
  percent?: number;
  running: boolean;
}

function renderProgressBar(percent: number, width = 16): string {
  const clamped = Math.max(0, Math.min(100, Math.round(percent)));
  const filled = Math.round((clamped / 100) * width);
  const empty = Math.max(0, width - filled);
  return `${"█".repeat(filled)}${"░".repeat(empty)}`;
}

/**
 * ProgressBanner renders Chrome Element (10):
 * Execution progress strip showing active task, phase, and progress bar/percentage (or idle).
 */
export const ProgressBanner: Component<ProgressBannerProps> = (props) => {
  const pct = createMemo(() =>
    Math.max(0, Math.min(100, Math.round(props.percent ?? 0))),
  );

  return (
    <box
      flexDirection="row"
      justifyContent="space-between"
      alignItems="center"
      width="100%"
      height={1}
      paddingX={1}
      backgroundColor={props.running ? THEME.surfaceAlt : THEME.bg}
      flexShrink={0}
      gap={1}
    >
      <Show
        when={props.running}
        fallback={
          <box flexDirection="row" gap={1}>
            <text fg={THEME.textMuted}>◌ Progress: idle</text>
          </box>
        }
      >
        <box flexDirection="row" gap={1} flexShrink={1}>
          <text fg={THEME.accent}>▸</text>
          <text fg={THEME.text} wrapMode="none">
            {props.activeTask ?? "Executing task"}
          </text>
          <Show when={props.phase}>
            <text fg={THEME.textMuted}>[{props.phase}]</text>
          </Show>
        </box>
        <box flexDirection="row" gap={1} flexShrink={0}>
          <text fg={THEME.accent}>{renderProgressBar(pct(), 14)}</text>
          <text fg={THEME.text}>{pct()}%</text>
        </box>
      </Show>
    </box>
  );
};
