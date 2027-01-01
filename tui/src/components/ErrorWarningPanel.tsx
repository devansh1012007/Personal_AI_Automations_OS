import { createMemo, createSignal, Show, type Component } from "solid-js";
import { THEME } from "../theme/palette";
import { stripTerminalControls } from "../utils/sanitize";

export interface ErrorWarningPanelProps {
  message: string;
  title?: string;
  detail?: string;
  timestamp?: string;
  onRetry?: () => void;
  onCopy?: (text: string) => void;
}

const BaseNoticePanel: Component<
  ErrorWarningPanelProps & {
    kind: "error" | "warning";
  }
> = (props) => {
  const [copied, setCopied] = createSignal(false);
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

  const handleCopy = () => {
    const payload = [safeTitle(), safeMessage(), safeDetail()]
      .filter(Boolean)
      .join("\n");
    props.onCopy?.(payload);
    setCopied(true);
  };

  return (
    <box
      flexDirection="column"
      width="100%"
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
        gap={1}
      >
        <box flexDirection="row" gap={1} alignItems="center" flexShrink={1}>
          <text fg={color()}>
            <strong>
              {glyph()} {label()}
            </strong>
          </text>
          <Show when={safeTitle()}>
            <text fg={THEME.text}>
              <strong>{safeTitle()}</strong>
            </text>
          </Show>
          <Show when={props.timestamp}>
            <text fg={THEME.textMuted}>{props.timestamp}</text>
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
          <Show when={props.onCopy}>
            <box onMouseDown={handleCopy}>
              <text fg={copied() ? THEME.success : THEME.textMuted}>
                {copied() ? "[Copied]" : "[Copy]"}
              </text>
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
    </box>
  );
};

export const ErrorPanel: Component<ErrorWarningPanelProps> = (props) => (
  <BaseNoticePanel {...props} kind="error" />
);

export const WarningPanel: Component<ErrorWarningPanelProps> = (props) => (
  <BaseNoticePanel {...props} kind="warning" />
);
