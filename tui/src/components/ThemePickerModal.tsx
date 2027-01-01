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
import {
  THEME,
  THEMES,
  listThemes,
  type ThemeName,
} from "../theme/palette";
import { ModalShell } from "./ModalShell";

export type ThemeId = ThemeName;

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
  syntaxKeyword: string;
  syntaxString: string;
  syntaxComment: string;
  syntaxNumber: string;
}

export const THEME_OPTIONS: ReadonlyArray<ThemePreviewPalette> = listThemes().map(
  (entry) => {
    const p = THEMES[entry.name];
    return {
      id: entry.name,
      label: entry.name,
      description: entry.description,
      bg: p.bg,
      surface: p.surface,
      border: p.border,
      text: p.text,
      textMuted: p.textMuted,
      accent: p.accent,
      success: p.success,
      warning: p.warning,
      error: p.error,
      codeFg: p.syntaxString,
      syntaxKeyword: p.syntaxKeyword,
      syntaxString: p.syntaxString,
      syntaxComment: p.syntaxComment,
      syntaxNumber: p.syntaxNumber,
    };
  },
);

export interface ThemePickerModalProps {
  visible: boolean;
  currentTheme?: ThemeId;
  onPreviewTheme?: (themeId: ThemeId) => void;
  onSelectTheme: (themeId: ThemeId) => void;
  onClose: () => void;
}

/**
 * Interactive theme picker with live preview pane derived directly from THEMES.
 * Up/Down/j/k previews immediately, Enter applies, Esc restores initial theme and closes.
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

  const selectIndex = (nextIdx: number) => {
    const clamped = Math.min(Math.max(nextIdx, 0), THEME_OPTIONS.length - 1);
    setSelectedIndex(clamped);
    const next = THEME_OPTIONS[clamped];
    if (next) {
      props.onPreviewTheme?.(next.id);
    }
  };

  const moveSelection = (delta: number) => {
    const len = THEME_OPTIONS.length;
    const nextIdx = (clampedIndex() + delta + len) % len;
    selectIndex(nextIdx);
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
    if (event.name === "down" || event.name === "j") {
      event.preventDefault?.();
      moveSelection(1);
      return;
    }
    if (event.name === "up" || event.name === "k") {
      event.preventDefault?.();
      moveSelection(-1);
      return;
    }
    if (event.name === "home") {
      event.preventDefault?.();
      selectIndex(0);
      return;
    }
    if (event.name === "end") {
      event.preventDefault?.();
      selectIndex(THEME_OPTIONS.length - 1);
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
      height={19}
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
              flexDirection="column"
              width="100%"
              minWidth={0}
              backgroundColor={previewTheme().bg}
              paddingX={1}
            >
              <text fg={previewTheme().syntaxComment} wrapMode="none">
                {"// Verify session token"}
              </text>
              <box flexDirection="row" gap={1} width="100%" minWidth={0}>
                <text fg={previewTheme().syntaxKeyword} wrapMode="none">
                  const
                </text>
                <text fg={previewTheme().text} wrapMode="none">
                  retries =
                </text>
                <text fg={previewTheme().syntaxNumber} wrapMode="none">
                  3
                </text>
                <text fg={previewTheme().syntaxString} wrapMode="none">
                  {"\"ok\""}
                </text>
              </box>
            </box>
          </box>
        </box>
      </box>
    </ModalShell>
  );
};
