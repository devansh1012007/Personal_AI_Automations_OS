import {
  createMemo,
  createSignal,
  For,
  Match,
  onCleanup,
  Show,
  Switch,
  type Component,
} from "solid-js";
import { THEME } from "../theme/palette";
import {
  formatAlignedTable,
  parseInlineLinks,
  parseMarkdownBlocks,
  tokenizeCodeLine,
  type CodeTokenTint,
} from "../utils/markdown_render";
import { copyWithFeedback } from "../utils/terminal_caps";
import { formatOsc8Link } from "../utils/unicode";

export interface MarkdownBlockProps {
  content: string;
  maxWidth?: number;
  osc8Enabled?: boolean;
  onCopyCode?: (code: string, feedback: string) => void;
}

function tintColor(tint: CodeTokenTint): string {
  switch (tint) {
    case "comment":
      return THEME.syntaxComment;
    case "keyword":
      return THEME.syntaxKeyword;
    case "string":
      return THEME.syntaxString;
    case "number":
      return THEME.syntaxNumber;
    case "plain":
    default:
      return THEME.text;
  }
}

const FencedCodeBlock: Component<{
  language: string;
  lines: string[];
  unclosed?: boolean;
  maxWidth?: number;
  onCopyCode?: (code: string, feedback: string) => void;
}> = (props) => {
  const [showLineNumbers, setShowLineNumbers] = createSignal(false);
  const [wrapLines, setWrapLines] = createSignal(false);
  const [copyStatus, setCopyStatus] = createSignal<string | null>(null);
  let copyTimer: ReturnType<typeof setTimeout> | undefined;

  onCleanup(() => {
    if (copyTimer) clearTimeout(copyTimer);
  });

  const handleCopy = () => {
    const raw = props.lines.join("\n");
    const result = copyWithFeedback(raw);
    props.onCopyCode?.(raw, result.message);
    setCopyStatus(result.ok ? `Copied (${result.lines}L)` : "Copy failed");
    if (copyTimer) clearTimeout(copyTimer);
    copyTimer = setTimeout(() => setCopyStatus(null), 1500);
  };

  const gutterWidth = createMemo(() =>
    Math.max(2, String(props.lines.length).length),
  );

  return (
    <box
      flexDirection="column"
      width="100%"
      minWidth={0}
      maxWidth={props.maxWidth}
      backgroundColor={THEME.surfaceAlt}
      border={true}
      borderStyle="single"
      borderColor={THEME.border}
      paddingX={1}
    >
      <box
        flexDirection="row"
        justifyContent="space-between"
        alignItems="center"
        width="100%"
        minWidth={0}
        gap={1}
      >
        <box flexDirection="row" gap={1} minWidth={0}>
          <text fg={THEME.accent}>
            <strong>[{props.language || "code"}]</strong>
          </text>
          <text fg={THEME.textMuted}>{props.lines.length}L</text>
          <Show when={props.unclosed}>
            <text fg={THEME.warning}>[streaming…]</text>
          </Show>
        </box>
        <box flexDirection="row" gap={1} flexShrink={0}>
          <box onMouseDown={() => setShowLineNumbers((v) => !v)}>
            <text fg={showLineNumbers() ? THEME.accent : THEME.textMuted}>
              [#]
            </text>
          </box>
          <box onMouseDown={() => setWrapLines((v) => !v)}>
            <text fg={wrapLines() ? THEME.accent : THEME.textMuted}>
              [Wrap]
            </text>
          </box>
          <box onMouseDown={handleCopy}>
            <text fg={copyStatus() ? THEME.success : THEME.textMuted}>
              {copyStatus() ? `[${copyStatus()}]` : "[Copy]"}
            </text>
          </box>
        </box>
      </box>
      <For each={props.lines}>
        {(line, idx) => {
          const spans = createMemo(() => tokenizeCodeLine(line, props.language));
          return (
            <box flexDirection="row" width="100%" minWidth={0}>
              <Show when={showLineNumbers()}>
                <text fg={THEME.textMuted} flexShrink={0}>
                  {String(idx() + 1).padStart(gutterWidth(), " ")} │{" "}
                </text>
              </Show>
              <box flexDirection="row" flexShrink={1} minWidth={0}>
                <For each={spans()}>
                  {(span) => (
                    <text
                      fg={tintColor(span.tint)}
                      wrapMode={wrapLines() ? "word" : "none"}
                      selectable={true}
                    >
                      {span.text}
                    </text>
                  )}
                </For>
              </box>
            </box>
          );
        }}
      </For>
    </box>
  );
};

function renderInlineText(text: string, osc8Enabled: boolean): string {
  const segments = parseInlineLinks(text);
  if (segments.length === 1 && segments[0]?.type === "text") {
    return text;
  }
  return segments
    .map((seg) => {
      if (seg.type === "link" && seg.url) {
        if (osc8Enabled) {
          return formatOsc8Link(seg.url, seg.text, true);
        }
        return `${seg.text} (${seg.url})`;
      }
      return seg.text;
    })
    .join("");
}

/**
 * Renders sanitized Markdown blocks (H1-H6 headings, fenced code with inline
 * syntax highlighting + copy/wrap/line-numbers, lists, blockquotes,
 * width-aligned tables, OSC-8 links, and paragraphs) using semantic THEME tokens.
 */
export const MarkdownBlock: Component<MarkdownBlockProps> = (props) => {
  const blocks = createMemo(() => parseMarkdownBlocks(props.content));
  const osc8 = () => props.osc8Enabled ?? false;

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
                <text
                  fg={heading().level <= 3 ? THEME.accent : THEME.textMuted}
                  wrapMode="word"
                  selectable={true}
                >
                  <strong>
                    {"#".repeat(heading().level)} {heading().text}
                  </strong>
                </text>
              )}
            </Match>

            <Match when={block.type === "code" ? block : undefined}>
              {(code) => (
                <FencedCodeBlock
                  language={code().language}
                  lines={code().lines}
                  unclosed={code().unclosed}
                  maxWidth={props.maxWidth}
                  onCopyCode={props.onCopyCode}
                />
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
                          {renderInlineText(item, osc8())}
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
                        │ {renderInlineText(line, osc8())}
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
                  {renderInlineText(para().text, osc8())}
                </text>
              )}
            </Match>
          </Switch>
        )}
      </For>
    </box>
  );
};
