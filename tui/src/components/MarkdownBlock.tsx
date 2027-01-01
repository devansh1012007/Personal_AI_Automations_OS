import { createMemo, For, Match, Show, Switch, type Component } from "solid-js";
import { THEME } from "../theme/palette";
import {
  classifyCodeTokenTint,
  formatAlignedTable,
  parseMarkdownBlocks,
  type CodeTokenTint,
} from "../utils/markdown_render";
import { stripTerminalControls } from "../utils/sanitize";

export interface MarkdownBlockProps {
  content: string;
  maxWidth?: number;
}

function tintColor(tint: CodeTokenTint): string {
  switch (tint) {
    case "comment":
      return THEME.textMuted;
    case "keyword":
      return THEME.info;
    case "string":
      return THEME.success;
    case "number":
      return THEME.warning;
    case "plain":
    default:
      return THEME.text;
  }
}

/**
 * Renders sanitized Markdown blocks (headings, fenced code with lightweight
 * syntax tinting, lists, blockquotes, width-aligned tables, and paragraphs)
 * using semantic `THEME` tokens.
 */
export const MarkdownBlock: Component<MarkdownBlockProps> = (props) => {
  const blocks = createMemo(() =>
    parseMarkdownBlocks(stripTerminalControls(props.content)),
  );

  return (
    <box
      flexDirection="column"
      width="100%"
      minWidth={0}
      maxWidth={props.maxWidth}
      gap={1}
    >
      <For each={blocks()}>
        {(block) => (
          <Switch>
            <Match when={block.type === "heading" ? block : undefined}>
              {(heading) => (
                <text fg={THEME.accent} wrapMode="word" selectable={true}>
                  <strong>
                    {"#".repeat(heading().level)} {heading().text}
                  </strong>
                </text>
              )}
            </Match>

            <Match when={block.type === "code" ? block : undefined}>
              {(code) => (
                <box
                  flexDirection="column"
                  width="100%"
                  minWidth={0}
                  maxWidth={props.maxWidth}
                  backgroundColor={THEME.surfaceAlt}
                  paddingX={1}
                >
                  <Show when={code().language}>
                    <text fg={THEME.accent}>
                      <strong>[{code().language}]</strong>
                    </text>
                  </Show>
                  <For each={code().lines}>
                    {(line) => (
                      <text
                        fg={tintColor(
                          classifyCodeTokenTint(line, code().language),
                        )}
                        selectable={true}
                      >
                        {line.length > 0 ? line : " "}
                      </text>
                    )}
                  </For>
                </box>
              )}
            </Match>

            <Match when={block.type === "list" ? block : undefined}>
              {(list) => (
                <box
                  flexDirection="column"
                  width="100%"
                  minWidth={0}
                  maxWidth={props.maxWidth}
                >
                  <For each={list().items}>
                    {(item, idx) => (
                      <box flexDirection="row" gap={1} minWidth={0}>
                        <text fg={THEME.accent} flexShrink={0}>
                          {list().ordered ? `${idx() + 1}.` : "•"}
                        </text>
                        <text fg={THEME.text} wrapMode="word" selectable={true}>
                          {item}
                        </text>
                      </box>
                    )}
                  </For>
                </box>
              )}
            </Match>

            <Match when={block.type === "blockquote" ? block : undefined}>
              {(quote) => (
                <box
                  flexDirection="column"
                  width="100%"
                  minWidth={0}
                  maxWidth={props.maxWidth}
                >
                  <For each={quote().lines}>
                    {(line) => (
                      <text fg={THEME.textMuted} wrapMode="word" selectable={true}>
                        │ {line}
                      </text>
                    )}
                  </For>
                </box>
              )}
            </Match>

            <Match when={block.type === "table" ? block : undefined}>
              {(table) => {
                const lines = createMemo(() =>
                  formatAlignedTable(
                    table().headers,
                    table().rows,
                    props.maxWidth,
                  ),
                );
                return (
                  <box
                    flexDirection="column"
                    width="100%"
                    minWidth={0}
                    maxWidth={props.maxWidth}
                  >
                    <For each={lines()}>
                      {(line, idx) => (
                        <text
                          fg={idx() === 1 ? THEME.textMuted : THEME.text}
                          selectable={true}
                        >
                          {idx() === 0 ? <strong>{line}</strong> : line}
                        </text>
                      )}
                    </For>
                  </box>
                );
              }}
            </Match>

            <Match when={block.type === "paragraph" ? block : undefined}>
              {(para) => (
                <text fg={THEME.text} wrapMode="word" selectable={true}>
                  {para().text}
                </text>
              )}
            </Match>
          </Switch>
        )}
      </For>
    </box>
  );
};
