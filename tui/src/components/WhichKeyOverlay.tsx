import { createEffect, For, onCleanup, Show, type Component } from "solid-js";
import { useKeyboard } from "@opentui/solid";
import type { KeyEvent } from "@opentui/core";
import { THEME } from "../theme/palette";
import { stripTerminalControls } from "../utils/sanitize";

export type WhichKeyId =
  | "s"
  | "d"
  | "a"
  | "m"
  | "p"
  | "t"
  | "f"
  | "c"
  | "n"
  | "?";

export interface WhichKeyBinding {
  key: WhichKeyId;
  label: string;
}

export const WHICH_KEY_BINDINGS: ReadonlyArray<WhichKeyBinding> = [
  { key: "s", label: "Sessions" },
  { key: "d", label: "Diff viewer" },
  { key: "a", label: "Agent monitor" },
  { key: "m", label: "Model" },
  { key: "p", label: "Settings" },
  { key: "t", label: "Theme" },
  { key: "f", label: "Search" },
  { key: "c", label: "Palette" },
  { key: "n", label: "News AI" },
  { key: "?", label: "Help" },
];

const WHICH_KEY_SET: ReadonlySet<string> = new Set(
  WHICH_KEY_BINDINGS.map((b) => b.key),
);

const DEFAULT_AUTO_DISMISS_MS = 5000;

export interface WhichKeyOverlayProps {
  visible: boolean;
  timeoutMs?: number;
  onTrigger: (key: WhichKeyId) => void;
  onClose: () => void;
}

/**
 * Compact bottom-right LEADER MENU (Ctrl+X) overlay listing single-key
 * follow-up shortcuts. Pressing any listed key triggers it and closes;
 * auto-dismisses after inactivity so the leader state never gets stuck.
 */
export const WhichKeyOverlay: Component<WhichKeyOverlayProps> = (props) => {
  const triggerKey = (key: WhichKeyId) => {
    props.onTrigger(key);
    props.onClose();
  };

  createEffect(() => {
    if (!props.visible) return;
    const ms = props.timeoutMs ?? DEFAULT_AUTO_DISMISS_MS;
    if (ms <= 0) return;
    const timer = setTimeout(() => {
      props.onClose();
    }, ms);
    onCleanup(() => clearTimeout(timer));
  });

  const handleKeyDown = (event: KeyEvent) => {
    if (!props.visible) return;
    if (event.name === "escape") {
      event.preventDefault?.();
      props.onClose();
      return;
    }
    if (event.ctrl || event.meta) return;

    const raw =
      event.sequence && event.sequence.length === 1
        ? event.sequence
        : event.name === "question"
          ? "?"
          : event.name && event.name.length === 1
            ? event.name
            : "";
    const normalized = raw.toLowerCase();
    if (WHICH_KEY_SET.has(normalized)) {
      event.preventDefault?.();
      triggerKey(normalized as WhichKeyId);
    }
  };

  useKeyboard(handleKeyDown);

  return (
    <Show when={props.visible}>
      <box
        position="absolute"
        bottom={2}
        right={2}
        width={30}
        minWidth={0}
        backgroundColor={THEME.surface}
        border={true}
        borderStyle="rounded"
        borderColor={THEME.borderFocus}
        flexDirection="column"
        paddingX={1}
        paddingY={0}
        gap={0}
        zIndex={120}
      >
        {/* Header */}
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
        >
          <text fg={THEME.accent} wrapMode="none">
            <strong>{stripTerminalControls("LEADER MENU (Ctrl+X)")}</strong>
          </text>
        </box>

        {/* Shortcut list */}
        <box flexDirection="column" width="100%" minWidth={0} gap={0}>
          <For each={WHICH_KEY_BINDINGS}>
            {(binding) => (
              <box
                flexDirection="row"
                alignItems="center"
                width="100%"
                minWidth={0}
                height={1}
                gap={2}
                paddingX={0}
                backgroundColor={THEME.surface}
                onMouseDown={() => triggerKey(binding.key)}
              >
                <box width={3} flexShrink={0}>
                  <text fg={THEME.accent}>
                    <strong>[{binding.key}]</strong>
                  </text>
                </box>
                <text fg={THEME.text} wrapMode="none" flexGrow={1}>
                  {binding.label}
                </text>
              </box>
            )}
          </For>
        </box>

        {/* Footer */}
        <box
          flexDirection="row"
          justifyContent="center"
          alignItems="center"
          width="100%"
          minWidth={0}
          height={2}
          border={["top"]}
          borderStyle="single"
          borderColor={THEME.border}
        >
          <text fg={THEME.textMuted} wrapMode="none">
            Press key · Esc Close
          </text>
        </box>
      </box>
    </Show>
  );
};
