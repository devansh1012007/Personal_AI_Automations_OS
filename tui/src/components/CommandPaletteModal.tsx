import {
  For,
  Show,
  createEffect,
  createMemo,
  createSelector,
  createSignal,
  type Component,
} from "solid-js";
import type { InputRenderable, KeyEvent } from "@opentui/core";
import {
  searchCommands,
  type CommandCategory,
  type SlashCommandDef,
} from "../commands/registry";
import { THEME } from "../theme/palette";

export interface CommandPaletteModalProps {
  visible: boolean;
  initialQuery?: string;
  recentCommandNames?: ReadonlyArray<string>;
  disabledReasons?: Readonly<Record<string, string>>;
  onExecute: (cmd: SlashCommandDef, rawQuery: string) => void;
  onClose: () => void;
}

type PaletteTabId = "all" | "control_plane" | "cli" | "composer";

interface PaletteTab {
  id: PaletteTabId;
  label: string;
}

const PALETTE_TABS: ReadonlyArray<PaletteTab> = [
  { id: "all", label: "All" },
  { id: "control_plane", label: "Control Plane" },
  { id: "cli", label: "CLI" },
  { id: "composer", label: "Composer" },
];

const CLI_CATEGORIES: ReadonlySet<CommandCategory> = new Set([
  "cli_tasks",
  "cli_runtime",
  "cli_memory_skills",
  "cli_attest_eval",
]);

function categoryBadge(category: CommandCategory): string {
  switch (category) {
    case "control_plane":
      return "ctrl";
    case "composer":
      return "edit";
    case "cli_tasks":
      return "tasks";
    case "cli_runtime":
      return "cli";
    case "cli_memory_skills":
      return "mem";
    case "cli_attest_eval":
      return "eval";
    case "custom":
      return "custom";
  }
}

/**
 * Centered absolute-positioned command palette modal (Ctrl+K).
 * Provides live fuzzy search, MRU boost on empty query, disabled-reason visibility,
 * category filter tabs (Tab/Shift+Tab), Home/End/Up/Down navigation, and Enter to execute.
 */
export const CommandPaletteModal: Component<CommandPaletteModalProps> = (props) => {
  const [query, setQuery] = createSignal(props.initialQuery ?? "");
  const [activeTab, setActiveTab] = createSignal<PaletteTabId>("all");
  const [selectedIndex, setSelectedIndex] = createSignal(0);

  let inputRef: InputRenderable | undefined;

  createEffect(() => {
    if (props.visible) {
      const init = props.initialQuery ?? "";
      setQuery(init);
      setActiveTab("all");
      setSelectedIndex(0);
    }
  });

  const filteredCommands = createMemo(() => {
    const tab = activeTab();
    const q = query().trim();
    const base =
      tab === "cli"
        ? searchCommands(q, "all").filter((cmd) => CLI_CATEGORIES.has(cmd.category))
        : searchCommands(q, tab);

    if (q.length === 0 && props.recentCommandNames && props.recentCommandNames.length > 0) {
      const rank = new Map<string, number>();
      props.recentCommandNames.forEach((name, idx) => {
        rank.set(name.toLowerCase(), idx);
      });
      return base.slice().sort((a, b) => {
        const ra = rank.get(a.name.toLowerCase()) ?? Number.MAX_SAFE_INTEGER;
        const rb = rank.get(b.name.toLowerCase()) ?? Number.MAX_SAFE_INTEGER;
        return ra - rb;
      });
    }
    return base;
  });

  const clampedIndex = createMemo(() => {
    const len = filteredCommands().length;
    if (len === 0) return 0;
    return Math.min(Math.max(selectedIndex(), 0), len - 1);
  });
  const isSelectedRow = createSelector(clampedIndex);
  const isTabActive = createSelector(activeTab);

  const moveSelection = (delta: number) => {
    const len = filteredCommands().length;
    if (len === 0) return;
    setSelectedIndex((prev) => (prev + delta + len) % len);
  };

  const executeSelected = () => {
    const list = filteredCommands();
    const cmd = list[clampedIndex()];
    if (!cmd) return;
    if (props.disabledReasons?.[cmd.name]) return;
    props.onExecute(cmd, query());
  };

  const handleKeyDown = (event: KeyEvent) => {
    if (event.name === "escape") {
      event.preventDefault?.();
      props.onClose();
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
    if (event.name === "home") {
      event.preventDefault?.();
      setSelectedIndex(0);
      return;
    }
    if (event.name === "end") {
      event.preventDefault?.();
      const len = filteredCommands().length;
      if (len > 0) setSelectedIndex(len - 1);
      return;
    }
    if (event.name === "return" || event.name === "enter") {
      event.preventDefault?.();
      executeSelected();
      return;
    }
    if (event.name === "tab") {
      event.preventDefault?.();
      const idx = PALETTE_TABS.findIndex((t) => t.id === activeTab());
      const step = event.shift ? -1 : 1;
      const next = PALETTE_TABS[(idx + step + PALETTE_TABS.length) % PALETTE_TABS.length]!;
      setActiveTab(next.id);
      setSelectedIndex(0);
    }
  };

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
        zIndex={100}
      >
        <box
          flexDirection="column"
          width="80%"
          maxWidth={96}
          height={20}
          backgroundColor={THEME.surface}
          border={true}
          borderStyle="rounded"
          borderColor={THEME.borderFocus}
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
            height={2}
            border={["bottom"]}
            borderStyle="single"
            borderColor={THEME.border}
            flexShrink={0}
          >
            <text fg={THEME.accent}>
              <strong>Command Palette</strong>
            </text>
            <box onMouseDown={() => props.onClose()}>
              <text fg={THEME.textMuted}>[Esc] Close</text>
            </box>
          </box>

          {/* Search input */}
          <box
            flexDirection="row"
            width="100%"
            height={1}
            backgroundColor={THEME.surfaceAlt}
            paddingX={1}
            gap={1}
            flexShrink={0}
          >
            <text fg={THEME.accent}>&gt;</text>
            <input
              ref={(el) => {
                inputRef = el;
              }}
              flexGrow={1}
              value={query()}
              placeholder="Search commands (/status, model, attest...)"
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
                setSelectedIndex(0);
              }}
              onSubmit={executeSelected}
              onKeyDown={handleKeyDown}
            />
          </box>

          {/* Category filter tabs */}
          <box
            flexDirection="row"
            width="100%"
            height={2}
            gap={1}
            border={["bottom"]}
            borderStyle="single"
            borderColor={THEME.border}
            flexShrink={0}
          >
            <For each={PALETTE_TABS}>
              {(tab) => {
                const isActive = () => isTabActive(tab.id);
                return (
                  <box
                    paddingX={1}
                    backgroundColor={isActive() ? THEME.badgeModel : THEME.surface}
                    onMouseDown={() => {
                      setActiveTab(tab.id);
                      setSelectedIndex(0);
                    }}
                  >
                    <text fg={isActive() ? THEME.text : THEME.textMuted}>
                      {isActive() ? <strong>{tab.label}</strong> : tab.label}
                    </text>
                  </box>
                );
              }}
            </For>
            <box flexGrow={1} />
            <text fg={THEME.textMuted}>
              {filteredCommands().length} cmd{filteredCommands().length === 1 ? "" : "s"}
            </text>
          </box>

          {/* Command list */}
          <Show
            when={filteredCommands().length > 0}
            fallback={
              <box
                flexGrow={1}
                justifyContent="center"
                alignItems="center"
                width="100%"
              >
                <text fg={THEME.textMuted}>No matching commands</text>
              </box>
            }
          >
            <scrollbox flexGrow={1} width="100%" scrollY={true} scrollX={false}>
              <box flexDirection="column" width="100%" gap={0}>
                <For each={filteredCommands()}>
                  {(cmd, index) => {
                    const isSelected = () => isSelectedRow(index());
                    const disabledReason = () => props.disabledReasons?.[cmd.name];
                    return (
                      <box
                        flexDirection="row"
                        justifyContent="space-between"
                        alignItems="center"
                        width="100%"
                        height={1}
                        paddingX={1}
                        gap={1}
                        backgroundColor={
                          isSelected() ? THEME.surfaceAlt : THEME.surface
                        }
                        onMouseDown={() => {
                          setSelectedIndex(index());
                          if (!disabledReason()) {
                            props.onExecute(cmd, query());
                          }
                        }}
                        onMouseOver={() => setSelectedIndex(index())}
                      >
                        <box flexDirection="row" gap={1} flexShrink={0} width={16}>
                          <text
                            fg={
                              disabledReason()
                                ? THEME.textDim
                                : isSelected()
                                  ? THEME.accent
                                  : THEME.text
                            }
                          >
                            {isSelected() ? "▸ " : "  "}
                            <strong>{cmd.name}</strong>
                          </text>
                        </box>
                        <box
                          backgroundColor={THEME.badgeAgent}
                          paddingX={1}
                          flexShrink={0}
                        >
                          <text fg={THEME.text}>{categoryBadge(cmd.category)}</text>
                        </box>
                        <text
                          fg={
                            disabledReason()
                              ? THEME.textDim
                              : isSelected()
                                ? THEME.text
                                : THEME.textMuted
                          }
                          wrapMode="none"
                          flexGrow={1}
                        >
                          {disabledReason()
                            ? `${cmd.description} (${disabledReason()})`
                            : cmd.description}
                        </text>
                        <box width={10} justifyContent="flex-end" flexShrink={0}>
                          <text fg={THEME.accent}>{cmd.shortcut ?? ""}</text>
                        </box>
                      </box>
                    );
                  }}
                </For>
              </box>
            </scrollbox>
          </Show>

          {/* Footer */}
          <box
            flexDirection="row"
            justifyContent="space-between"
            width="100%"
            height={2}
            border={["top"]}
            borderStyle="single"
            borderColor={THEME.border}
            flexShrink={0}
          >
            <text fg={THEME.textMuted}>↑/↓/Home/End Navigate · Tab/Shift+Tab Filter</text>
            <text fg={THEME.textMuted}>Enter Execute · Esc Close</text>
          </box>
        </box>
      </box>
    </Show>
  );
};
