import {
  createMemo,
  createSignal,
  onCleanup,
  Show,
  type Component,
} from "solid-js";
import { THEME } from "../theme/palette";
import type { ErrorDetails } from "../utils/errors";
import { stripTerminalControls } from "../utils/sanitize";
import { copyWithFeedback } from "../utils/terminal_caps";

export interface ErrorWarningPanelProps {
  message: string;
  title?: string;
  detail?: string;
  timestamp?: string;
  errorDetails?: ErrorDetails;
  onRetry?: () => void;
  onCopy?: (text: string) => void;
  onInspect?: () => void;
  onSwitchModel?: () => void;
  onDismiss?: () => void;
}

const BaseNoticePanel: Component<
  ErrorWarningPanelProps & {
    kind: "error" | "warning";
  }
> = (props) => {
  const [copyBadge, setCopyBadge] = createSignal<string | null>(null);
  let copyTimer: ReturnType<typeof setTimeout> | undefined;

  onCleanup(() => {
    if (copyTimer) clearTimeout(copyTimer);
  });

  const label = () => (props.kind === "error" ? "ERROR" : "WARNING");
  const color = () => (props.kind === "error" ? THEME.error : THEME.warning);
  const glyph = () => (props.kind === "error" ? "✖" : "⚠");

  const safeTitle = createMemo(() =>
    props.title ? stripTerminalControls(props.title) : "",
  );
  const safeMessage = createMemo(() => stripTerminalControls(props.message));
  const safeDetail = createMemo(() =>
    props.detail ? stripTerminalControls(props.detail) : "",
  );
  const details = () => props.errorDetails;

  const showSwitchModel = createMemo(() => {
    if (!props.onSwitchModel) return false;
    const cat = details()?.category;
    return cat === "auth" || cat === "rate_limit" || cat === "context_overflow" || cat === undefined;
  });

  const handleCopy = () => {
    const d = details();
    const parts = [
      safeTitle(),
      safeMessage(),
      safeDetail(),
      d?.operation ? `Operation: ${d.operation}` : "",
      d?.cause ? `Cause: ${d.cause}` : "",
      d?.impact ? `Impact: ${d.impact}` : "",
      d?.location ? `Location: ${d.location}` : "",
      d?.exitCode !== undefined ? `Exit code: ${d.exitCode}` : "",
      d?.suggestedActions?.length ? `Suggested: ${d.suggestedActions.join(", ")}` : "",
    ].filter(Boolean);
    const payload = parts.join("\n");
    const result = copyWithFeedback(payload);
    props.onCopy?.(payload);
    setCopyBadge(result.ok ? (result.lines > 1 ? `[Copied] (${result.lines}L)` : "[Copied]") : "[Copy failed]");
    if (copyTimer) clearTimeout(copyTimer);
    copyTimer = setTimeout(() => setCopyBadge(null), 1500);
  };

  return (
    <box
      flexDirection="column"
      width="100%"
      minWidth={0}
      backgroundColor={THEME.surfaceAlt}
      border={true}
      borderStyle="rounded"
      borderColor={color()}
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
          <text fg={color()} flexShrink={0}>
            <strong>
              {glyph()} {label()}
            </strong>
          </text>
          <Show when={details()?.category}>
            <text fg={THEME.textMuted} flexShrink={0}>
              [{details()!.category}]
            </text>
          </Show>
          <Show when={safeTitle()}>
            <text fg={THEME.text} wrapMode="none">
              <strong>{safeTitle()}</strong>
            </text>
          </Show>
          <Show when={props.timestamp}>
            <text fg={THEME.textMuted} flexShrink={0}>
              {props.timestamp}
            </text>
          </Show>
        </box>
        <box flexDirection="row" gap={1} flexShrink={0}>
          <Show when={props.onRetry}>
            <box onMouseDown={() => props.onRetry?.()}>
              <text fg={THEME.accent}>
                <strong>[Retry]</strong>
              </text>
            </box>
          </Show>
          <Show when={props.onInspect}>
            <box onMouseDown={() => props.onInspect?.()}>
              <text fg={THEME.info}>[Inspect]</text>
            </box>
          </Show>
          <Show when={showSwitchModel()}>
            <box onMouseDown={() => props.onSwitchModel?.()}>
              <text fg={THEME.warning}>[Switch Model]</text>
            </box>
          </Show>
          <Show when={props.onCopy}>
            <box onMouseDown={handleCopy}>
              <text fg={copyBadge() ? THEME.success : THEME.textMuted}>
                {copyBadge() ?? "[Copy]"}
              </text>
            </box>
          </Show>
          <Show when={props.onDismiss}>
            <box onMouseDown={() => props.onDismiss?.()}>
              <text fg={THEME.textMuted}>[Dismiss]</text>
            </box>
          </Show>
        </box>
      </box>
      <text fg={THEME.text} wrapMode="word" selectable={true}>
        {safeMessage()}
      </text>
      <Show when={safeDetail()}>
        <text fg={THEME.textMuted} wrapMode="word" selectable={true}>
          {safeDetail()}
        </text>
      </Show>
      <Show when={details()}>
        {(d) => (
          <box flexDirection="column" width="100%" minWidth={0} gap={0}>
            <Show when={d().operation || d().exitCode !== undefined || d().location}>
              <text fg={THEME.textMuted} wrapMode="word">
                {[
                  d().operation ? `Op: ${stripTerminalControls(d().operation!)}` : "",
                  d().exitCode !== undefined ? `Exit: ${d().exitCode}` : "",
                  d().location ? `At: ${stripTerminalControls(d().location!)}` : "",
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </text>
            </Show>
            <Show when={d().cause}>
              <text fg={THEME.textMuted} wrapMode="word">
                Cause: {stripTerminalControls(d().cause)}
              </text>
            </Show>
            <Show when={d().impact}>
              <text fg={THEME.textMuted} wrapMode="word">
                Impact: {stripTerminalControls(d().impact!)}
              </text>
            </Show>
            <Show when={d().suggestedActions.length > 0}>
              <text fg={THEME.accent} wrapMode="word">
                Next: {stripTerminalControls(d().suggestedActions.join(" · "))}
              </text>
            </Show>
          </box>
        )}
      </Show>
    </box>
  );
};

export const ErrorPanel: Component<ErrorWarningPanelProps> = (props) => (
  <BaseNoticePanel {...props} kind="error" />
);

export const WarningPanel: Component<ErrorWarningPanelProps> = (props) => (
  <BaseNoticePanel {...props} kind="warning" />
);
