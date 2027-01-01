import { For, Show, type Component } from "solid-js";
import type { KeyEvent, TextareaRenderable } from "@opentui/core";
import type { AttachmentItem } from "../bridge/types";
import { COMMAND_HINTS } from "../keymap/bindings";
import { THEME } from "../theme/palette";

export interface ComposerShellProps {
  value: string;
  attachments: AttachmentItem[];
  focused?: boolean;
  disabled?: boolean;
  placeholder?: string;
  onInput?: (value: string) => void;
  onSubmit?: (value: string) => void;
  onRemoveAttachment?: (id: string) => void;
  onRequestAttach?: () => void;
  textareaRef?: (el: TextareaRenderable) => void;
}

/**
 * ComposerShell renders Chrome Elements 11–13:
 * (11) Composer multiline input area (Enter submits, Shift+Enter inserts newline)
 * (12) Attachment control bar (chips + [+ Attach] trigger)
 * (13) Command hint strip (key shortcuts from COMMAND_HINTS)
 */
export const ComposerShell: Component<ComposerShellProps> = (props) => {
  let textareaInstance: TextareaRenderable | undefined;

  const setTextareaRef = (el: TextareaRenderable) => {
    textareaInstance = el;
    props.textareaRef?.(el);
  };

  const handleSubmit = () => {
    const current = textareaInstance?.plainText ?? props.value;
    if (!current.trim() || props.disabled) return;
    props.onSubmit?.(current);
    textareaInstance?.clear();
  };

  const handleKeyDown = (event: KeyEvent) => {
    // Enter submits; Shift+Enter inserts a newline.
    if (event.name === "return" || event.name === "enter") {
      if (event.shift) {
        return; // Allow textarea default newline insertion
      }
      event.preventDefault?.();
      handleSubmit();
    }
  };

  return (
    <box
      flexDirection="column"
      width="100%"
      backgroundColor={THEME.surface}
      border={["top"]}
      borderStyle="single"
      borderColor={props.focused ? THEME.borderFocus : THEME.border}
      paddingX={1}
      flexShrink={0}
      gap={0}
    >
      {/* Element 12: Attachment control bar */}
      <box
        flexDirection="row"
        justifyContent="space-between"
        alignItems="center"
        width="100%"
        gap={1}
      >
        <box flexDirection="row" gap={1} flexShrink={1}>
          <Show
            when={props.attachments.length > 0}
            fallback={<text fg={THEME.textMuted}>No attachments</text>}
          >
            <For each={props.attachments}>
              {(item) => (
                <box
                  flexDirection="row"
                  gap={1}
                  backgroundColor={THEME.surfaceAlt}
                  paddingX={1}
                  onMouseDown={() => props.onRemoveAttachment?.(item.id)}
                >
                  <text fg={THEME.accent}>📎 {item.label}</text>
                  <text fg={THEME.textMuted}>×</text>
                </box>
              )}
            </For>
          </Show>
        </box>
        <box
          backgroundColor={THEME.surfaceAlt}
          paddingX={1}
          onMouseDown={() => props.onRequestAttach?.()}
          flexShrink={0}
        >
          <text fg={THEME.text}>[+ Attach]</text>
        </box>
      </box>

      {/* Element 11: Multiline composer input area */}
      <box
        flexDirection="row"
        width="100%"
        minHeight={2}
        maxHeight={6}
        backgroundColor={THEME.surfaceAlt}
        paddingX={1}
        border={true}
        borderStyle="single"
        borderColor={props.focused ? THEME.borderFocus : THEME.border}
      >
        <text fg={THEME.accent}>❯ </text>
        <textarea
          ref={setTextareaRef}
          flexGrow={1}
          initialValue={props.value}
          placeholder={
            props.placeholder ?? "Ask PAA anything... (Enter to send, Shift+Enter newline)"
          }
          backgroundColor={THEME.surfaceAlt}
          textColor={THEME.text}
          focusedBackgroundColor={THEME.surfaceAlt}
          focusedTextColor={THEME.text}
          placeholderColor={THEME.textMuted}
          focused={props.focused}
          onSubmit={handleSubmit}
          onContentChange={(val) => {
            const text =
              typeof val === "string" ? val : (textareaInstance?.plainText ?? props.value);
            props.onInput?.(text);
          }}
          onKeyDown={handleKeyDown}
        />
      </box>

      {/* Element 13: Command hint strip */}
      <box flexDirection="row" gap={2} width="100%" height={1} overflow="hidden">
        <For each={COMMAND_HINTS}>
          {(hint) => (
            <box flexDirection="row" gap={0} flexShrink={0}>
              <text fg={THEME.accent}>{hint.keys}</text>
              <text fg={THEME.textMuted}> {hint.label}</text>
            </box>
          )}
        </For>
      </box>
    </box>
  );
};
