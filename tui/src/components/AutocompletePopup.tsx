import { For, Show, type Component } from "solid-js";
import type { AutocompleteItem } from "../commands/registry";
import { THEME } from "../theme/palette";

export interface AutocompletePopupProps {
  visible: boolean;
  title: string;
  items: AutocompleteItem[];
  selectedIndex: number;
  onSelect: (item: AutocompleteItem) => void;
  onHover?: (index: number) => void;
}

/**
 * Floating autocomplete popup rendered cleanly above the composer.
 * Supports keyboard-highlighted rows, badges, detail text, mouse click selection,
 * and a concise acceptance/dismissal footer.
 */
export const AutocompletePopup: Component<AutocompletePopupProps> = (props) => {
  const maxVisibleRows = () => Math.min(Math.max(props.items.length, 1), 8);

  return (
    <Show when={props.visible && props.items.length > 0}>
      <box
        flexDirection="column"
        width="100%"
        backgroundColor={THEME.surface}
        border={true}
        borderStyle="single"
        borderColor={THEME.borderFocus}
        paddingX={1}
        flexShrink={0}
      >
        {/* Header */}
        <box
          flexDirection="row"
          justifyContent="space-between"
          width="100%"
          height={2}
          border={["bottom"]}
          borderStyle="single"
          borderColor={THEME.border}
          flexShrink={0}
        >
          <text fg={THEME.accent}>
            <strong>{props.title}</strong>
          </text>
          <text fg={THEME.textMuted}>
            {props.items.length} match{props.items.length === 1 ? "" : "es"}
          </text>
        </box>

        {/* Scrollable rows */}
        <scrollbox
          width="100%"
          height={maxVisibleRows()}
          scrollY={true}
          scrollX={false}
        >
          <box flexDirection="column" width="100%" gap={0}>
            <For each={props.items}>
              {(item, index) => {
                const isSelected = () => index() === props.selectedIndex;
                return (
                  <box
                    flexDirection="row"
                    justifyContent="space-between"
                    alignItems="center"
                    width="100%"
                    height={1}
                    paddingX={1}
                    gap={1}
                    backgroundColor={isSelected() ? THEME.surfaceAlt : THEME.surface}
                    onMouseDown={() => props.onSelect(item)}
                    onMouseOver={() => props.onHover?.(index())}
                  >
                    <box flexDirection="row" gap={1} flexShrink={0}>
                      <text fg={isSelected() ? THEME.accent : THEME.text}>
                        {isSelected() ? "▸ " : "  "}
                        <strong>{item.label}</strong>
                      </text>
                      <Show when={item.badge}>
                        <box backgroundColor={THEME.badgeModel} paddingX={1} flexShrink={0}>
                          <text fg={THEME.text}>{item.badge}</text>
                        </box>
                      </Show>
                    </box>
                    <text
                      fg={isSelected() ? THEME.text : THEME.textMuted}
                      wrapMode="none"
                      flexShrink={1}
                    >
                      {item.detail}
                    </text>
                  </box>
                );
              }}
            </For>
          </box>
        </scrollbox>

        {/* Footer hint */}
        <box
          flexDirection="row"
          justifyContent="flex-end"
          width="100%"
          height={2}
          border={["top"]}
          borderStyle="single"
          borderColor={THEME.border}
          flexShrink={0}
        >
          <text fg={THEME.textMuted}>Tab / Enter to accept · Esc to dismiss</text>
        </box>
      </box>
    </Show>
  );
};
