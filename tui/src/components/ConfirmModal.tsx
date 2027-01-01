import { createEffect, createSignal, type Component } from "solid-js";
import { useKeyboard } from "@opentui/solid";
import type { KeyEvent } from "@opentui/core";
import { THEME } from "../theme/palette";
import { stripTerminalControls } from "../utils/sanitize";
import { ModalShell } from "./ModalShell";

export interface ConfirmModalProps {
  visible: boolean;
  title: string;
  description: string;
  confirmLabel?: string;
  cancelLabel?: string;
  destructive?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

type ConfirmChoice = "cancel" | "confirm";

/**
 * High-clarity confirmation dialog for destructive or irreversible actions.
 * Always defaults keyboard focus to [Cancel] and treats Esc as a safe cancel.
 */
export const ConfirmModal: Component<ConfirmModalProps> = (props) => {
  // SAFETY: Default focus is always Cancel so accidental Enter never confirms a destructive action.
  const [selectedChoice, setSelectedChoice] = createSignal<ConfirmChoice>("cancel");

  createEffect(() => {
    if (props.visible) {
      setSelectedChoice("cancel");
    }
  });

  const isDestructive = () => props.destructive ?? true;
  const confirmLabel = () => stripTerminalControls(props.confirmLabel ?? "Confirm");
  const cancelLabel = () => stripTerminalControls(props.cancelLabel ?? "Cancel");
  const safeDescription = () => stripTerminalControls(props.description);

  const toggleChoice = () => {
    setSelectedChoice((prev) => (prev === "cancel" ? "confirm" : "cancel"));
  };

  const executeChoice = () => {
    if (selectedChoice() === "confirm") {
      props.onConfirm();
    } else {
      props.onCancel();
    }
  };

  const handleKeyDown = (event: KeyEvent) => {
    if (!props.visible) return;
    if (event.name === "escape") {
      event.preventDefault?.();
      props.onCancel();
      return;
    }
    if (event.name === "left" || event.name === "right" || event.name === "tab") {
      event.preventDefault?.();
      toggleChoice();
      return;
    }
    if (event.name === "return" || event.name === "enter") {
      event.preventDefault?.();
      executeChoice();
    }
  };

  useKeyboard(handleKeyDown);

  const cancelSelected = () => selectedChoice() === "cancel";
  const confirmSelected = () => selectedChoice() === "confirm";

  return (
    <ModalShell
      visible={props.visible}
      title={props.title}
      titleColor={isDestructive() ? THEME.error : THEME.warning}
      borderColor={isDestructive() ? THEME.error : THEME.borderFocus}
      width="68%"
      maxWidth={68}
      height={14}
      hints="←/→/Tab Toggle · Enter Execute · Esc Cancel"
      zIndex={130}
      onClose={props.onCancel}
    >
      <box
        flexDirection="column"
        justifyContent="space-between"
        flexGrow={1}
        width="100%"
        minWidth={0}
        paddingY={0}
        gap={1}
      >
        <box
          flexDirection="column"
          width="100%"
          minWidth={0}
          minHeight={2}
          paddingX={1}
          flexGrow={1}
          justifyContent="center"
        >
          <text fg={THEME.text} wrapMode="word">
            {safeDescription()}
          </text>
        </box>

        <box
          flexDirection="row"
          justifyContent="center"
          alignItems="center"
          width="100%"
          minWidth={0}
          gap={2}
          flexShrink={0}
        >
          <box
            paddingX={2}
            paddingY={0}
            border={true}
            borderStyle="single"
            borderColor={cancelSelected() ? THEME.borderFocus : THEME.border}
            backgroundColor={cancelSelected() ? THEME.surfaceAlt : THEME.surface}
            onMouseOver={() => setSelectedChoice("cancel")}
            onMouseDown={() => {
              setSelectedChoice("cancel");
              props.onCancel();
            }}
          >
            <text fg={cancelSelected() ? THEME.text : THEME.textMuted}>
              {cancelSelected() ? (
                <strong>[{cancelLabel()}]</strong>
              ) : (
                `[${cancelLabel()}]`
              )}
            </text>
          </box>

          <box
            paddingX={2}
            paddingY={0}
            border={true}
            borderStyle="single"
            borderColor={
              confirmSelected()
                ? isDestructive()
                  ? THEME.error
                  : THEME.accent
                : THEME.border
            }
            backgroundColor={confirmSelected() ? THEME.surfaceAlt : THEME.surface}
            onMouseOver={() => setSelectedChoice("confirm")}
            onMouseDown={() => {
              setSelectedChoice("confirm");
              props.onConfirm();
            }}
          >
            <text
              fg={
                confirmSelected()
                  ? isDestructive()
                    ? THEME.error
                    : THEME.accent
                  : isDestructive()
                    ? THEME.error
                    : THEME.textMuted
              }
            >
              {confirmSelected() ? (
                <strong>[{confirmLabel()}]</strong>
              ) : (
                `[${confirmLabel()}]`
              )}
            </text>
          </box>
        </box>
      </box>
    </ModalShell>
  );
};
