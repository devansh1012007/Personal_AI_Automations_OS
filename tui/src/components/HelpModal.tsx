import {
  For,
  Show,
  createEffect,
  createMemo,
  createSignal,
  type Component,
} from "solid-js";
import type { InputRenderable, KeyEvent } from "@opentui/core";
import { THEME } from "../theme/palette";
import { stripTerminalControls } from "../utils/sanitize";
import { ModalShell } from "./ModalShell";

export interface ShortcutEntry {
  key: string;
  description: string;
}

export interface ShortcutSection {
  title: string;
  items: ReadonlyArray<ShortcutEntry>;
}

export const HELP_SECTIONS: ReadonlyArray<ShortcutSection> = [
  {
    title: "Navigation",
    items: [
      { key: "↑ / ↓", description: "Move selection or scroll list" },
      { key: "PgUp / PgDn", description: "Scroll transcript page" },
      { key: "Tab / Shift+Tab", description: "Cycle focus between panes or tabs" },
      { key: "Enter", description: "Open or confirm highlighted item" },
      { key: "Esc", description: "Close active modal or return to prior view" },
    ],
  },
  {
    title: "Composer",
    items: [
      { key: "Enter", description: "Send prompt" },
      { key: "Shift+Enter", description: "Insert newline in composer" },
      { key: "/", description: "Open slash command autocomplete" },
      { key: "@", description: "Attach file, directory, note, or skill" },
      { key: "Ctrl+C", description: "Cancel active turn or quit when idle" },
    ],
  },
  {
    title: "Views & Modals",
    items: [
      { key: "Ctrl+K", description: "Open Command Palette" },
      { key: "Ctrl+F", description: "Search transcript messages and tools" },
      { key: "Ctrl+S", description: "Open Sessions picker" },
      { key: "?", description: "Open Help & shortcut reference" },
      { key: "Ctrl+,", description: "Open Settings modal" },
    ],
  },
  {
    title: "Diff Review",
    items: [
      { key: "j / k", description: "Next / previous changed file" },
      { key: "Tab", description: "Switch diff scope or filter tab" },
      { key: "v", description: "Toggle unified / split diff view" },
      { key: "r", description: "Revert selected file (with confirmation)" },
    ],
  },
  {
    title: "Leader (Ctrl+X)",
    items: [
      { key: "Ctrl+X s", description: "Sessions picker" },
      { key: "Ctrl+X d", description: "Diff viewer" },
      { key: "Ctrl+X m", description: "Model & provider picker" },
      { key: "Ctrl+X p", description: "Settings modal" },
      { key: "Ctrl+X t", description: "Theme picker" },
      { key: "Ctrl+X f", description: "Search transcript" },
      { key: "Ctrl+X c", description: "Command palette" },
      { key: "Ctrl+X n", description: "News AI view" },
      { key: "Ctrl+X ?", description: "Help reference" },
    ],
  },
];

export interface HelpModalProps {
  visible: boolean;
  onClose: () => void;
}

/**
 * Contextual keyboard shortcut and command reference dialog (?).
 * Supports live filtering across sections, keys, and descriptions.
 */
export const HelpModal: Component<HelpModalProps> = (props) => {
  const [query, setQuery] = createSignal("");

  let inputRef: InputRenderable | undefined;

  createEffect(() => {
    if (props.visible) {
      setQuery("");
    }
  });

  const filteredSections = createMemo<ShortcutSection[]>(() => {
    const q = query().trim().toLowerCase();
    if (!q) return HELP_SECTIONS.slice();

    const matched: ShortcutSection[] = [];
    for (const section of HELP_SECTIONS) {
      if (section.title.toLowerCase().includes(q)) {
        matched.push(section);
        continue;
      }
      const items = section.items.filter(
        (item) =>
          item.key.toLowerCase().includes(q) ||
          item.description.toLowerCase().includes(q),
      );
      if (items.length > 0) {
        matched.push({ title: section.title, items });
      }
    }
    return matched;
  });

  const totalCount = createMemo(() =>
    filteredSections().reduce((sum, s) => sum + s.items.length, 0),
  );

  const handleKeyDown = (event: KeyEvent) => {
    if (event.name === "escape") {
      event.preventDefault?.();
      props.onClose();
    }
  };

  return (
    <ModalShell
      visible={props.visible}
      title="Help & Keyboard Shortcuts"
      subtitle={`${totalCount()} shortcut${totalCount() === 1 ? "" : "s"}`}
      width="84%"
      maxWidth={96}
      height={22}
      hints="Type to filter · Scroll with mouse/PgUp/PgDn · Esc Close"
      zIndex={110}
      onClose={props.onClose}
    >
      {/* Live filter input */}
      <box
        flexDirection="row"
        width="100%"
        minWidth={0}
        height={1}
        backgroundColor={THEME.surfaceAlt}
        paddingX={1}
        gap={1}
        flexShrink={0}
      >
        <text fg={THEME.accent}>/</text>
        <input
          ref={(el) => {
            inputRef = el;
          }}
          flexGrow={1}
          value={query()}
          placeholder="Filter shortcuts (diff, leader, composer, ctrl...)"
          backgroundColor={THEME.surfaceAlt}
          textColor={THEME.text}
          focusedBackgroundColor={THEME.surfaceAlt}
          focusedTextColor={THEME.text}
          placeholderColor={THEME.textMuted}
          focused={props.visible}
          onInput={(val) => {
            const text =
              typeof val === "string" ? val : (inputRef?.value ?? query());
            setQuery(text);
          }}
          onKeyDown={handleKeyDown}
        />
      </box>

      {/* Grouped shortcut list */}
      <Show
        when={filteredSections().length > 0}
        fallback={
          <box
            flexGrow={1}
            justifyContent="center"
            alignItems="center"
            width="100%"
            minWidth={0}
          >
            <text fg={THEME.textMuted}>No matching shortcuts</text>
          </box>
        }
      >
        <scrollbox flexGrow={1} width="100%" scrollY={true} scrollX={false}>
          <box flexDirection="column" width="100%" minWidth={0} gap={1} paddingY={0}>
            <For each={filteredSections()}>
              {(section) => (
                <box flexDirection="column" width="100%" minWidth={0} gap={0}>
                  <box
                    width="100%"
                    minWidth={0}
                    paddingX={1}
                    border={["bottom"]}
                    borderStyle="single"
                    borderColor={THEME.border}
                  >
                    <text fg={THEME.accent} wrapMode="none">
                      <strong>{stripTerminalControls(section.title)}</strong>
                    </text>
                  </box>
                  <For each={section.items}>
                    {(item) => (
                      <box
                        flexDirection="row"
                        alignItems="center"
                        width="100%"
                        minWidth={0}
                        height={1}
                        paddingX={1}
                        gap={2}
                      >
                        <box width={18} flexShrink={0}>
                          <text fg={THEME.text} wrapMode="none">
                            <strong>{stripTerminalControls(item.key)}</strong>
                          </text>
                        </box>
                        <text fg={THEME.textMuted} wrapMode="none" flexGrow={1}>
                          {stripTerminalControls(item.description)}
                        </text>
                      </box>
                    )}
                  </For>
                </box>
              )}
            </For>
          </box>
        </scrollbox>
      </Show>
    </ModalShell>
  );
};
