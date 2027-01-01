import { Show, createMemo, type Component } from "solid-js";
import { THEME } from "../theme/palette";

export interface ContextCostPanelProps {
  tokensUsed: number;
  tokensLimit: number;
  turnsCount?: number;
  changedFilesCount?: number;
  estimatedUsd?: number | null;
  compacting?: boolean;
  compact?: boolean;
  compactChrome?: boolean;
  width?: number;
  onCompact?: () => void;
}

function formatTokenCount(count: number): string {
  const safe = Number.isFinite(count) && count > 0 ? count : 0;
  if (safe >= 1_000_000) {
    const m = safe / 1_000_000;
    return `${m % 1 === 0 ? m.toFixed(0) : m.toFixed(2).replace(/0$/, "")}M`;
  }
  if (safe >= 1_000) {
    const k = safe / 1_000;
    if (k >= 100) {
      return `${Math.round(k)}k`;
    }
    return `${k % 1 === 0 ? k.toFixed(0) : k.toFixed(1)}k`;
  }
  return `${Math.round(safe)}`;
}

function buildUsageBar(ratio: number, segments = 10): string {
  const clamped = Math.max(0, Math.min(1, ratio));
  const filled = Math.round(clamped * segments);
  const empty = Math.max(0, segments - filled);
  return `[${"█".repeat(filled)}${"░".repeat(empty)}]`;
}

function formatCostReadout(estimatedUsd: number | null | undefined): string {
  if (
    estimatedUsd === null ||
    estimatedUsd === undefined ||
    !Number.isFinite(estimatedUsd) ||
    estimatedUsd < 0
  ) {
    return "Cost: unavailable";
  }
  if (estimatedUsd > 0 && estimatedUsd < 0.01) {
    return `$${estimatedUsd.toFixed(4)} est.`;
  }
  return `$${estimatedUsd.toFixed(2)} est.`;
}

/**
 * Displays context window utilization, turn/file counts, honest cost readout,
 * and a [Compact Context] action trigger. Collapses cleanly on narrow or short terminals.
 */
export const ContextCostPanel: Component<ContextCostPanelProps> = (props) => {
  const limit = createMemo(() =>
    Number.isFinite(props.tokensLimit) && props.tokensLimit > 0
      ? props.tokensLimit
      : 0,
  );
  const used = createMemo(() =>
    Number.isFinite(props.tokensUsed) && props.tokensUsed > 0
      ? props.tokensUsed
      : 0,
  );
  const ratio = createMemo(() => (limit() > 0 ? used() / limit() : 0));
  const percent = createMemo(() =>
    Math.max(0, Math.min(100, Math.round(ratio() * 100))),
  );
  const bar = createMemo(() => buildUsageBar(ratio(), props.compactChrome ? 6 : 10));
  const barColor = createMemo(() => {
    if (percent() >= 90) return THEME.error;
    if (percent() >= 70) return THEME.warning;
    return THEME.accent;
  });
  const thresholdTag = createMemo(() => {
    if (percent() >= 90) return "CRIT";
    if (percent() >= 70) return "HIGH";
    return "";
  });
  const tokenSummary = createMemo(() => {
    if (limit() <= 0) {
      return `${formatTokenCount(used())} tokens`;
    }
    return `${formatTokenCount(used())} / ${formatTokenCount(limit())} tokens`;
  });
  const costLabel = createMemo(() => formatCostReadout(props.estimatedUsd));
  const costAvailable = createMemo(
    () =>
      props.estimatedUsd !== null &&
      props.estimatedUsd !== undefined &&
      Number.isFinite(props.estimatedUsd) &&
      props.estimatedUsd >= 0,
  );
  const isNarrow = createMemo(
    () => props.compact === true || (props.width !== undefined && props.width < 80),
  );

  const handleCompact = () => {
    if (props.compacting) return;
    props.onCompact?.();
  };

  return (
    <Show
      when={!props.compactChrome}
      fallback={
        <box
          flexDirection="row"
          justifyContent="space-between"
          alignItems="center"
          width="100%"
          minWidth={0}
          height={1}
          backgroundColor={THEME.surface}
          paddingX={1}
          gap={1}
          flexShrink={0}
        >
          <box flexDirection="row" alignItems="center" gap={1} flexShrink={1} minWidth={0}>
            <text fg={barColor()} wrapMode="none">
              {bar()} {percent()}%
            </text>
            <Show when={thresholdTag().length > 0}>
              <text fg={barColor()} wrapMode="none">
                [{thresholdTag()}]
              </text>
            </Show>
            <text fg={THEME.textMuted} wrapMode="none">
              {tokenSummary()}
            </text>
          </box>
          <box flexDirection="row" alignItems="center" gap={1} flexShrink={0}>
            <text fg={costAvailable() ? THEME.text : THEME.textMuted} wrapMode="none">
              {costLabel()}
            </text>
            <Show when={props.onCompact}>
              <box onMouseDown={handleCompact}>
                <text fg={props.compacting ? THEME.textMuted : THEME.accent} wrapMode="none">
                  {props.compacting ? "[Compacting…]" : "[Compact]"}
                </text>
              </box>
            </Show>
          </box>
        </box>
      }
    >
      <box
        flexDirection="column"
        width="100%"
        minWidth={0}
        backgroundColor={THEME.surface}
        border={true}
        borderStyle="rounded"
        borderColor={THEME.border}
        paddingX={1}
        gap={0}
      >
        <Show
          when={!isNarrow()}
          fallback={
            <box flexDirection="column" width="100%" minWidth={0} gap={0}>
              <box flexDirection="row" justifyContent="space-between" width="100%" minWidth={0} gap={1}>
                <text fg={THEME.text} wrapMode="none">
                  <strong>Context</strong>
                </text>
                <text fg={barColor()} wrapMode="none">
                  {bar()} {percent()}%{thresholdTag() ? ` [${thresholdTag()}]` : ""}
                </text>
              </box>
              <text fg={THEME.textMuted} wrapMode="none">
                {tokenSummary()}
              </text>
              <box flexDirection="row" justifyContent="space-between" width="100%" minWidth={0} gap={1}>
                <text fg={THEME.textMuted} wrapMode="none">
                  Turns: {props.turnsCount ?? 0} · Files: {props.changedFilesCount ?? 0}
                </text>
              </box>
              <box flexDirection="row" justifyContent="space-between" alignItems="center" width="100%" minWidth={0} gap={1}>
                <text fg={costAvailable() ? THEME.text : THEME.textMuted} wrapMode="none">
                  {costLabel()}
                </text>
                <Show when={props.onCompact}>
                  <box
                    backgroundColor={props.compacting ? THEME.surfaceAlt : THEME.accentSoft}
                    paddingX={1}
                    flexShrink={0}
                    onMouseDown={handleCompact}
                  >
                    <text fg={props.compacting ? THEME.textMuted : THEME.accent} wrapMode="none">
                      {props.compacting ? "[Compacting…]" : "[Compact Context]"}
                    </text>
                  </box>
                </Show>
              </box>
            </box>
          }
        >
          <box
            flexDirection="row"
            justifyContent="space-between"
            alignItems="center"
            width="100%"
            minWidth={0}
            gap={2}
          >
            <box flexDirection="row" alignItems="center" gap={1} flexShrink={1} minWidth={0}>
              <text fg={barColor()} wrapMode="none">
                {bar()}
              </text>
              <text fg={THEME.text} wrapMode="none">
                <strong>{percent()}%</strong>
              </text>
              <Show when={thresholdTag().length > 0}>
                <text fg={barColor()} wrapMode="none">
                  [{thresholdTag()}]
                </text>
              </Show>
              <text fg={THEME.textMuted} wrapMode="none">
                · {tokenSummary()}
              </text>
            </box>
            <box flexDirection="row" alignItems="center" gap={2} flexShrink={0}>
              <text fg={THEME.textMuted} wrapMode="none">
                Turns: {props.turnsCount ?? 0}
              </text>
              <text fg={THEME.textMuted} wrapMode="none">
                Files: {props.changedFilesCount ?? 0}
              </text>
              <text fg={costAvailable() ? THEME.text : THEME.textMuted} wrapMode="none">
                {costLabel()}
              </text>
              <Show when={props.onCompact}>
                <box
                  backgroundColor={props.compacting ? THEME.surfaceAlt : THEME.accentSoft}
                  paddingX={1}
                  flexShrink={0}
                  onMouseDown={handleCompact}
                >
                  <text fg={props.compacting ? THEME.textMuted : THEME.accent} wrapMode="none">
                    {props.compacting ? "[Compacting…]" : "[Compact Context]"}
                  </text>
                </box>
              </Show>
            </box>
          </box>
        </Show>
      </box>
    </Show>
  );
};
