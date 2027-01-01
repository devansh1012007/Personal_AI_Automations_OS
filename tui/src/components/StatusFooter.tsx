import { createMemo, Show, type Component } from "solid-js";
import type {
  ExecutionState,
  LayoutBreakpoint,
  TranscriptVerbosity,
} from "../bridge/types";
import { THEME } from "../theme/palette";
import { stripSingleLineControls } from "../utils/sanitize";

export interface StatusFooterProps {
  tokensUsed: number;
  tokensLimit: number;
  breakpoint: LayoutBreakpoint;
  pendingGatesCount: number;
  activeTasksCount: number;
  statusMessage?: string;
  runtimeLabel?: string;
  executionState?: ExecutionState;
  executionDetail?: string;
  verbosity?: TranscriptVerbosity;
  onStop?: () => void;
  onCycleVerbosity?: () => void;
}

const BUSY_STATES: ReadonlySet<ExecutionState> = new Set<ExecutionState>([
  "connecting",
  "thinking",
  "calling_tool",
  "executing",
  "retrying",
]);

function executionStateMeta(state: ExecutionState): {
  label: string;
  color: string;
} {
  switch (state) {
    case "connecting":
      return { label: "CONNECTING", color: THEME.accent };
    case "thinking":
      return { label: "THINKING", color: THEME.warning };
    case "calling_tool":
      return { label: "CALLING TOOL", color: THEME.accent };
    case "executing":
      return { label: "EXECUTING", color: THEME.accent };
    case "waiting_approval":
      return { label: "AWAITING APPROVAL", color: THEME.warning };
    case "retrying":
      return { label: "RETRYING", color: THEME.warning };
    case "failed":
      return { label: "FAILED", color: THEME.error };
    case "cancelled":
      return { label: "CANCELLED", color: THEME.warning };
    case "ready":
    default:
      return { label: "READY", color: THEME.success };
  }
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
 * (15) Footer/status line (execution state, stop control, verbosity badge, gates, tasks, runtime)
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
  const execState = () => props.executionState ?? "ready";
  const execMeta = createMemo(() => executionStateMeta(execState()));
  const isBusy = createMemo(() => BUSY_STATES.has(execState()));
  const safeDetail = createMemo(() =>
    props.executionDetail ? stripSingleLineControls(props.executionDetail) : "",
  );
  const verbosity = () => props.verbosity ?? "normal";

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
      {/* Element 14: Context meter + execution state */}
      <box flexDirection="row" gap={1} flexShrink={0} alignItems="center">
        <text fg={THEME.textMuted}>ctx</text>
        <text fg={meterColor()}>{renderMeterBar(ratio(), isCompact() ? 6 : 10)}</text>
        <text fg={THEME.text}>
          {formatTokenCount(props.tokensUsed)}/{formatTokenCount(props.tokensLimit)} ({pct()}%)
        </text>
        <text fg={THEME.textMuted}>│</text>
        <text fg={execMeta().color}>
          <strong>{execMeta().label}</strong>
        </text>
        <Show when={!isCompact() && safeDetail()}>
          <text fg={THEME.textMuted} wrapMode="none">
            {safeDetail()}
          </text>
        </Show>
        <Show when={isBusy()}>
          <box onMouseDown={() => props.onStop?.()}>
            <text fg={THEME.error}>
              <strong>[Stop]</strong>
            </text>
          </box>
        </Show>
      </box>

      {/* Element 15: Footer / status line */}
      <box flexDirection="row" gap={1} flexShrink={1} justifyContent="flex-end">
        <Show when={!isCompact() && props.statusMessage}>
          <text fg={THEME.textMuted} wrapMode="none">
            {props.statusMessage}
          </text>
          <text fg={THEME.textMuted}>│</text>
        </Show>
        <box onMouseDown={() => props.onCycleVerbosity?.()}>
          <text fg={THEME.textMuted}>verb:{verbosity()}</text>
        </box>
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
