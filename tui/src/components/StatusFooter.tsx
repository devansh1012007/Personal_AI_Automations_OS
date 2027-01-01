import { createEffect, createMemo, createSignal, onCleanup, Show, type Component } from "solid-js";
import {
  isBusyExecutionState,
  type ExecutionState,
  type LayoutBreakpoint,
  type TranscriptVerbosity,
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
  executionStartedAt?: number | null;
  verbosity?: TranscriptVerbosity;
  compactChrome?: boolean;
  queuedCount?: number;
  onStop?: () => void;
  onCycleVerbosity?: () => void;
  onOpenGates?: () => void;
}

function executionStateMeta(state: ExecutionState): {
  label: string;
  color: string;
} {
  switch (state) {
    case "connecting":
      return { label: "CONNECTING", color: THEME.accent };
    case "queued":
      return { label: "QUEUED", color: THEME.accent };
    case "planning":
      return { label: "PLANNING", color: THEME.running };
    case "thinking":
      return { label: "THINKING", color: THEME.warning };
    case "calling_tool":
      return { label: "CALLING TOOL", color: THEME.running };
    case "executing":
      return { label: "EXECUTING", color: THEME.running };
    case "waiting_approval":
      return { label: "AWAITING APPROVAL", color: THEME.approval };
    case "waiting_agent":
      return { label: "WAITING AGENT", color: THEME.running };
    case "retrying":
      return { label: "RETRYING", color: THEME.warning };
    case "recovering":
      return { label: "RECOVERING", color: THEME.warning };
    case "completed":
      return { label: "COMPLETED", color: THEME.success };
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

function formatElapsed(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  if (totalSec < 60) {
    return `${totalSec}s`;
  }
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  return `${mins}m${secs < 10 ? "0" : ""}${secs}s`;
}

/**
 * StatusFooter renders Chrome Elements 14–15:
 * (14) Context meter (visual token bar + used / limit percentage)
 * (15) Footer/status line (14-state execution indicator, elapsed timer, stop control, verbosity badge, gates, tasks)
 */
export const StatusFooter: Component<StatusFooterProps> = (props) => {
  const [elapsedMs, setElapsedMs] = createSignal(0);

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
  const isWide = createMemo(() => props.breakpoint === "wide");
  const isUltraCompact = createMemo(() => props.compactChrome === true);
  const execState = () => props.executionState ?? "ready";
  const execMeta = createMemo(() => executionStateMeta(execState()));
  const isBusy = createMemo(() => isBusyExecutionState(execState()));
  const safeDetail = createMemo(() =>
    props.executionDetail ? stripSingleLineControls(props.executionDetail) : "",
  );
  const verbosity = () => props.verbosity ?? "normal";

  createEffect(() => {
    const busy = isBusy();
    const startedAt = props.executionStartedAt;
    if (!busy || startedAt == null) {
      setElapsedMs(0);
      return;
    }
    setElapsedMs(Math.max(0, Date.now() - startedAt));
    const timer = setInterval(() => {
      setElapsedMs(Math.max(0, Date.now() - startedAt));
    }, 1000);
    onCleanup(() => clearInterval(timer));
  });

  const elapsedLabel = createMemo(() => {
    if (!isBusy() || props.executionStartedAt == null) return "";
    return formatElapsed(elapsedMs());
  });

  return (
    <box
      flexDirection="row"
      justifyContent="space-between"
      alignItems="center"
      width="100%"
      minWidth={0}
      height={isUltraCompact() ? 1 : 2}
      paddingX={1}
      backgroundColor={THEME.surface}
      border={isUltraCompact() ? [] : ["top"]}
      borderStyle={isUltraCompact() ? undefined : "single"}
      borderColor={isUltraCompact() ? undefined : THEME.border}
      flexShrink={0}
      gap={1}
    >
      {/* Element 14: Context meter + execution state */}
      <box flexDirection="row" gap={1} flexShrink={1} minWidth={0} alignItems="center">
        <text fg={THEME.textMuted} flexShrink={0}>ctx</text>
        <text fg={meterColor()} flexShrink={0}>
          {renderMeterBar(ratio(), isCompact() || isUltraCompact() ? 6 : 10)}
        </text>
        <text fg={THEME.text} flexShrink={0} wrapMode="none">
          {formatTokenCount(props.tokensUsed)}/{formatTokenCount(props.tokensLimit)} ({pct()}%)
        </text>
        <text fg={THEME.textMuted} flexShrink={0}>│</text>
        <text fg={execMeta().color} flexShrink={0} wrapMode="none">
          <strong>{execMeta().label}</strong>
        </text>
        <Show when={elapsedLabel().length > 0}>
          <text fg={THEME.textMuted} flexShrink={0} wrapMode="none">
            ({elapsedLabel()})
          </text>
        </Show>
        <Show when={!isCompact() && safeDetail()}>
          <text fg={THEME.textMuted} wrapMode="none">
            {safeDetail()}
          </text>
        </Show>
        <Show when={isBusy()}>
          <box flexShrink={0} onMouseDown={() => props.onStop?.()}>
            <text fg={THEME.error} wrapMode="none">
              <strong>[Stop]</strong>
            </text>
          </box>
        </Show>
      </box>

      {/* Element 15: Footer / status line */}
      <box flexDirection="row" gap={1} flexShrink={0} justifyContent="flex-end" alignItems="center">
        <Show when={!isCompact() && !isUltraCompact() && props.statusMessage}>
          <text fg={THEME.textMuted} wrapMode="none">
            {stripSingleLineControls(props.statusMessage!)}
          </text>
          <text fg={THEME.textMuted}>│</text>
        </Show>
        <Show when={(props.queuedCount ?? 0) > 0}>
          <text fg={THEME.accent} wrapMode="none">
            q:{props.queuedCount}
          </text>
        </Show>
        <box onMouseDown={() => props.onCycleVerbosity?.()}>
          <text fg={THEME.textMuted} wrapMode="none">
            verb:{verbosity()}
          </text>
        </box>
        <box onMouseDown={() => props.onOpenGates?.()}>
          <text
            fg={props.pendingGatesCount > 0 ? THEME.warning : THEME.textMuted}
            wrapMode="none"
          >
            gates:{props.pendingGatesCount}
          </text>
        </box>
        <text
          fg={props.activeTasksCount > 0 ? THEME.accent : THEME.textMuted}
          wrapMode="none"
        >
          tasks:{props.activeTasksCount}
        </text>
        <Show when={isWide() && !isUltraCompact() && props.runtimeLabel}>
          <text fg={THEME.textDim} wrapMode="none">
            {props.runtimeLabel}
          </text>
        </Show>
      </box>
    </box>
  );
};
