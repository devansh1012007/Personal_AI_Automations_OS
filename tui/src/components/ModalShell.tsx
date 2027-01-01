import { Show, type Component, type JSX } from "solid-js";
import { THEME } from "../theme/palette";
import { stripTerminalControls } from "../utils/sanitize";

export interface ModalShellProps {
  visible: boolean;
  title: string;
  subtitle?: string;
  hints?: string;
  footerLeft?: string;
  footerRight?: string;
  width?: `${number}%` | number;
  maxWidth?: number;
  height?: `${number}%` | number;
  maxHeight?: number;
  borderColor?: string;
  titleColor?: string;
  zIndex?: number;
  onClose: () => void;
  children: JSX.Element;
}

const DEFAULT_HINTS = "↑↓ Navigate · Enter Select · Esc Close";
const MIN_MODAL_WIDTH = 32;
const DEFAULT_MAX_WIDTH = 96;

function clampMaxWidth(value: number | undefined): number {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    return DEFAULT_MAX_WIDTH;
  }
  return Math.max(MIN_MODAL_WIDTH, Math.floor(value));
}

/**
 * Standardized modal container with dimmed/bordered overlay, sanitized title
 * bar, optional subtitle, flexible body slot, and keyboard hints footer.
 */
export const ModalShell: Component<ModalShellProps> = (props) => {
  const safeTitle = () => stripTerminalControls(props.title);
  const safeSubtitle = () =>
    props.subtitle ? stripTerminalControls(props.subtitle) : undefined;
  const safeHints = () => stripTerminalControls(props.hints ?? DEFAULT_HINTS);
  const safeFooterLeft = () =>
    props.footerLeft !== undefined ? stripTerminalControls(props.footerLeft) : undefined;
  const safeFooterRight = () =>
    props.footerRight !== undefined ? stripTerminalControls(props.footerRight) : undefined;
  const maxWidth = () => clampMaxWidth(props.maxWidth);

  return (
    <Show when={props.visible}>
      <box
        position="absolute"
        top={0}
        left={0}
        width="100%"
        height="100%"
        backgroundColor={THEME.bg}
        justifyContent="center"
        alignItems="center"
        paddingX={1}
        paddingY={1}
        zIndex={props.zIndex ?? 100}
      >
        <box
          flexDirection="column"
          width={props.width ?? "84%"}
          maxWidth={maxWidth()}
          minWidth={0}
          height={props.height}
          maxHeight={props.maxHeight}
          backgroundColor={THEME.surface}
          border={true}
          borderStyle="rounded"
          borderColor={props.borderColor ?? THEME.borderFocus}
          paddingX={1}
          paddingY={0}
          gap={0}
        >
          {/* Title bar */}
          <box
            flexDirection="row"
            justifyContent="space-between"
            alignItems="center"
            width="100%"
            minWidth={0}
            height={2}
            border={["bottom"]}
            borderStyle="single"
            borderColor={THEME.border}
            gap={1}
            flexShrink={0}
          >
            <text
              fg={props.titleColor ?? THEME.accent}
              wrapMode="none"
              flexGrow={1}
            >
              <strong>{safeTitle()}</strong>
            </text>
            <box flexShrink={0} onMouseDown={() => props.onClose()}>
              <text fg={THEME.textMuted}>[Esc Close]</text>
            </box>
          </box>

          {/* Optional subtitle */}
          <Show when={safeSubtitle()}>
            {(sub) => (
              <box
                width="100%"
                minWidth={0}
                paddingX={0}
                paddingY={0}
                flexShrink={0}
              >
                <text fg={THEME.textMuted} wrapMode="none">
                  {sub()}
                </text>
              </box>
            )}
          </Show>

          {/* Body slot */}
          <box
            flexDirection="column"
            width="100%"
            minWidth={0}
            flexGrow={1}
            gap={0}
          >
            {props.children}
          </box>

          {/* Footer keyboard hints */}
          <box
            flexDirection="row"
            justifyContent={
              safeFooterLeft() !== undefined || safeFooterRight() !== undefined
                ? "space-between"
                : "center"
            }
            alignItems="center"
            width="100%"
            minWidth={0}
            height={2}
            border={["top"]}
            borderStyle="single"
            borderColor={THEME.border}
            gap={1}
            flexShrink={0}
          >
            <Show
              when={
                safeFooterLeft() !== undefined || safeFooterRight() !== undefined
              }
              fallback={
                <text fg={THEME.textMuted} wrapMode="none">
                  {safeHints()}
                </text>
              }
            >
              <text fg={THEME.textMuted} wrapMode="none">
                {safeFooterLeft() ?? ""}
              </text>
              <text fg={THEME.textMuted} wrapMode="none">
                {safeFooterRight() ?? ""}
              </text>
            </Show>
          </box>
        </box>
      </box>
    </Show>
  );
};
