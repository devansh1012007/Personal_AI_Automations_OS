import { createMemo, Show, type Component } from "solid-js";
import { THEME } from "../theme/palette";
import { stripSingleLineControls } from "../utils/sanitize";

export interface ProgressBannerProps {
  activeTask?: string;
  phase?: string;
  percent?: number;
  completedSteps?: number;
  totalSteps?: number;
  running: boolean;
  hideWhenIdle?: boolean;
}

function renderProgressBar(percent: number, width = 16): string {
  const clamped = Math.max(0, Math.min(100, Math.round(percent)));
  const filled = Math.round((clamped / 100) * width);
  const empty = Math.max(0, width - filled);
  return `${"█".repeat(filled)}${"░".repeat(empty)}`;
}

/**
 * ProgressBanner renders Chrome Element (10):
 * Execution progress strip showing active task, phase, step count, and progress bar/percentage (or idle).
 */
export const ProgressBanner: Component<ProgressBannerProps> = (props) => {
  const pct = createMemo(() =>
    Math.max(0, Math.min(100, Math.round(props.percent ?? 0))),
  );
  const stepLabel = createMemo(() => {
    const total = props.totalSteps ?? 0;
    if (total <= 0) return "";
    const done = Math.min(total, Math.max(0, props.completedSteps ?? 0));
    return `Step ${done}/${total}`;
  });
  const safeTask = createMemo(() =>
    stripSingleLineControls(props.activeTask ?? "Executing task"),
  );
  const safePhase = createMemo(() =>
    props.phase ? stripSingleLineControls(props.phase) : "",
  );

  return (
    <Show when={props.running || !props.hideWhenIdle}>
      <box
        flexDirection="row"
        justifyContent="space-between"
        alignItems="center"
        width="100%"
        minWidth={0}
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
          <box flexDirection="row" gap={1} flexShrink={1} minWidth={0}>
            <text fg={THEME.accent} flexShrink={0}>▸</text>
            <text fg={THEME.text} wrapMode="none">
              {safeTask()}
            </text>
            <Show when={safePhase().length > 0}>
              <text fg={THEME.textMuted} flexShrink={0} wrapMode="none">
                [{safePhase()}]
              </text>
            </Show>
            <Show when={stepLabel().length > 0}>
              <text fg={THEME.accent} flexShrink={0} wrapMode="none">
                {stepLabel()}
              </text>
            </Show>
          </box>
          <box flexDirection="row" gap={1} flexShrink={0}>
            <text fg={THEME.accent}>{renderProgressBar(pct(), 14)}</text>
            <text fg={THEME.text}>{pct()}%</text>
          </box>
        </Show>
      </box>
    </Show>
  );
};
