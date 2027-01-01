import {
  For,
  Show,
  createEffect,
  createMemo,
  createSelector,
  createSignal,
  type Component,
} from "solid-js";
import { useKeyboard } from "@opentui/solid";
import type { KeyEvent } from "@opentui/core";
import { THEME } from "../theme/palette";
import { ModalShell } from "./ModalShell";

export type ThemeId =
  | "default"
  | "light"
  | "high-contrast"
  | "paper"
  | "dracula"
  | "solarized-dark"
  | "monochrome";

export interface ThemePreviewPalette {
  id: ThemeId;
  label: string;
  description: string;
  bg: string;
  surface: string;
  border: string;
  text: string;
  textMuted: string;
  accent: string;
  success: string;
  warning: string;
  error: string;
  codeFg: string;
}

export const THEME_OPTIONS: ReadonlyArray<ThemePreviewPalette> = [
  {
    id: "default",
    label: "default",
    description: "Dark slate terminal palette",
    bg: "#0f1117",
    surface: "#161922",
    border: "#2c3347",
    text: "#e6edf3",
    textMuted: "#8b949e",
    accent: "#6ea8fe",
    success: "#3fb950",
    warning: "#d29922",
    error: "#f85149",
    codeFg: "#79c0ff",
  },
  {
    id: "light",
    label: "light",
    description: "Clean bright daylight palette",
    bg: "#f6f8fa",
    surface: "#ffffff",
    border: "#d0d7de",
    text: "#1f2328",
    textMuted: "#57606a",
    accent: "#0969da",
    success: "#1a7f37",
    warning: "#9a6700",
    error: "#cf222e",
    codeFg: "#0550ae",
  },
  {
    id: "high-contrast",
    label: "high-contrast",
    description: "Maximum legibility and stark borders",
    bg: "#000000",
    surface: "#0a0a0a",
    border: "#ffffff",
    text: "#ffffff",
    textMuted: "#d0d0d0",
    accent: "#00e5ff",
    success: "#00ff6a",
    warning: "#ffd600",
    error: "#ff4d4d",
    codeFg: "#7df9ff",
  },
  {
    id: "paper",
    label: "paper",
    description: "Warm editorial paper tones",
    bg: "#f5efe6",
    surface: "#fcf9f2",
    border: "#cfc5b4",
    text: "#2c241b",
    textMuted: "#6c5f50",
    accent: "#2d5a88",
    success: "#2e6f40",
    warning: "#9c6b16",
    error: "#a63232",
    codeFg: "#3b5998",
  },
  {
    id: "dracula",
    label: "dracula",
    description: "Classic vibrant dark vampire theme",
    bg: "#282a36",
    surface: "#343746",
    border: "#6272a4",
    text: "#f8f8f2",
    textMuted: "#9aa5ce",
    accent: "#bd93f9",
    success: "#50fa7b",
    warning: "#f1fa8c",
    error: "#ff5555",
    codeFg: "#8be9fd",
  },
  {
    id: "solarized-dark",
    label: "solarized-dark",
    description: "Balanced low-glare Ethan Schoonover dark",
    bg: "#002b36",
    surface: "#073642",
    border: "#586e75",
    text: "#eee8d5",
    textMuted: "#93a1a1",
    accent: "#268bd2",
    success: "#859900",
    warning: "#b58900",
    error: "#dc322f",
    codeFg: "#2aa198",
  },
  {
    id: "monochrome",
    label: "monochrome",
    description: "Zero-hue grayscale contrast theme",
    bg: "#121212",
    surface: "#1e1e1e",
    border: "#6e6e6e",
    text: "#f0f0f0",
    textMuted: "#9e9e9e",
    accent: "#ffffff",
    success: "#d8d8d8",
    warning: "#b8b8b8",
    error: "#ffffff",
    codeFg: "#e0e0e0",
  },
];

export interface ThemePickerModalProps {
  visible: boolean;
  currentTheme?: ThemeId;
  onPreviewTheme?: (themeId: ThemeId) => void;
  onSelectTheme: (themeId: ThemeId) => void;
  onClose: () => void;
}

/**
 * Interactive theme picker with live preview pane.
 * Up/Down previews immediately, Enter applies, Esc restores initial theme and closes.
 */
export const ThemePickerModal: Component<ThemePickerModalProps> = (props) => {
  const [initialTheme, setInitialTheme] = createSignal<ThemeId>(
    props.currentTheme ?? "default",
  );
  const [selectedIndex, setSelectedIndex] = createSignal(0);

  createEffect(() => {
    if (props.visible) {
      const current = props.currentTheme ?? "default";
      setInitialTheme(current);
      const idx = THEME_OPTIONS.findIndex((t) => t.id === current);
      setSelectedIndex(idx >= 0 ? idx : 0);
    }
  });

  const clampedIndex = createMemo(() =>
    Math.min(Math.max(selectedIndex(), 0), THEME_OPTIONS.length - 1),
  );
  const isSelectedRow = createSelector(clampedIndex);
  const isCurrentTheme = createSelector(() => props.currentTheme ?? "default");

  const previewTheme = createMemo<ThemePreviewPalette>(
    () => THEME_OPTIONS[clampedIndex()] ?? THEME_OPTIONS[0]!,
  );

  const moveSelection = (delta: number) => {
    const len = THEME_OPTIONS.length;
    const nextIdx = (clampedIndex() + delta + len) % len;
    setSelectedIndex(nextIdx);
    const next = THEME_OPTIONS[nextIdx];
    if (next) {
      props.onPreviewTheme?.(next.id);
    }
  };

  const applySelected = () => {
    const target = THEME_OPTIONS[clampedIndex()];
    if (!target) return;
    props.onSelectTheme(target.id);
  };

  const cancelAndRestore = () => {
    props.onPreviewTheme?.(initialTheme());
    props.onClose();
  };

  const handleKeyDown = (event: KeyEvent) => {
    if (!props.visible) return;
    if (event.name === "escape") {
      event.preventDefault?.();
      cancelAndRestore();
      return;
    }
    if (event.name === "down") {
      event.preventDefault?.();
      moveSelection(1);
      return;
    }
    if (event.name === "up") {
      event.preventDefault?.();
      moveSelection(-1);
      return;
    }
    if (event.name === "return" || event.name === "enter") {
      event.preventDefault?.();
      applySelected();
    }
  };

  useKeyboard(handleKeyDown);

  return (
    <ModalShell
      visible={props.visible}
      title="Theme Picker"
      subtitle={`Previewing: ${previewTheme().label}`}
      width="84%"
      maxWidth={96}
      height={18}
      footerLeft="↑/↓ Preview · Enter Apply"
      footerRight="Esc Restore & Close"
      zIndex={110}
      onClose={cancelAndRestore}
    >
      <box
        flexDirection="row"
        width="100%"
        minWidth={0}
        flexGrow={1}
        gap={1}
        paddingY={1}
      >
        {/* Left: Theme list */}
        <box
          flexDirection="column"
          width="40%"
          minWidth={0}
          border={["right"]}
          borderStyle="single"
          borderColor={THEME.border}
          paddingRight={1}
          gap={0}
        >
          <For each={THEME_OPTIONS}>
            {(theme, index) => {
              const selected = () => isSelectedRow(index());
              const current = () => isCurrentTheme(theme.id);
              return (
                <box
                  flexDirection="row"
                  justifyContent="space-between"
                  alignItems="center"
                  width="100%"
                  minWidth={0}
                  height={1}
                  paddingX={1}
                  gap={1}
                  backgroundColor={selected() ? THEME.surfaceAlt : THEME.surface}
                  onMouseOver={() => {
                    setSelectedIndex(index());
                    props.onPreviewTheme?.(theme.id);
                  }}
                  onMouseDown={() => {
                    setSelectedIndex(index());
                    props.onSelectTheme(theme.id);
                  }}
                >
                  <text
                    fg={selected() ? THEME.accent : THEME.text}
                    wrapMode="none"
                  >
                    {selected() ? "▸ " : "  "}
                    {selected() || current() ? (
                      <strong>{theme.label}</strong>
                    ) : (
                      theme.label
                    )}
                  </text>
                  <Show when={current()}>
                    <text fg={THEME.success} wrapMode="none" flexShrink={0}>
                      (active)
                    </text>
                  </Show>
                </box>
              );
            }}
          </For>
        </box>

        {/* Right: Live preview pane */}
        <box
          flexDirection="column"
          flexGrow={1}
          minWidth={0}
          backgroundColor={previewTheme().bg}
          border={true}
          borderStyle="single"
          borderColor={previewTheme().border}
          paddingX={1}
          paddingY={0}
          gap={0}
        >
          <text fg={previewTheme().textMuted} wrapMode="none">
            {previewTheme().description}
          </text>
          <box
            flexDirection="column"
            width="100%"
            minWidth={0}
            backgroundColor={previewTheme().surface}
            border={true}
            borderStyle="single"
            borderColor={previewTheme().border}
            paddingX={1}
            gap={0}
          >
            <text fg={previewTheme().accent} wrapMode="none">
              <strong>User message</strong>
            </text>
            <text fg={previewTheme().text} wrapMode="none">
              Assistant response
            </text>
            <box flexDirection="row" gap={2} width="100%" minWidth={0}>
              <text fg={previewTheme().success} wrapMode="none">
                ✓ COMPLETED
              </text>
              <text fg={previewTheme().warning} wrapMode="none">
                ⚠ AWAITING APPROVAL
              </text>
              <text fg={previewTheme().error} wrapMode="none">
                ✕ FAILED
              </text>
            </box>
            <box
              width="100%"
              minWidth={0}
              backgroundColor={previewTheme().bg}
              paddingX={1}
            >
              <text fg={previewTheme().codeFg} wrapMode="none">
                const authenticated = true;
              </text>
            </box>
          </box>
        </box>
      </box>
    </ModalShell>
  );
};
