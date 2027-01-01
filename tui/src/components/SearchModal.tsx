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
import type { TranscriptMessage } from "../bridge/types";
import { THEME } from "../theme/palette";
import {
  collapseToSingleLine,
  stripSingleLineControls,
} from "../utils/sanitize";
import { ModalShell } from "./ModalShell";

export const MAX_SEARCH_RESULTS = 200;

export interface SearchMatch {
  msgId: string;
  author: string;
  role: TranscriptMessage["role"];
  source: "content" | "tool";
  snippet: string;
  timestamp: string;
}

export interface SearchModalProps {
  visible: boolean;
  messages: TranscriptMessage[];
  onSelectMessage: (msgId: string) => void;
  onClose: () => void;
}

function buildSnippet(text: string, queryLower: string, maxLen = 68): string {
  const clean = stripSingleLineControls(text);
  if (!queryLower) return collapseToSingleLine(clean, maxLen);
  const idx = clean.toLowerCase().indexOf(queryLower);
  if (idx < 0 || clean.length <= maxLen) {
    return collapseToSingleLine(clean, maxLen);
  }
  const start = Math.max(0, idx - 18);
  const end = Math.min(clean.length, start + maxLen - 2);
  const prefix = start > 0 ? "…" : "";
  const suffix = end < clean.length ? "…" : "";
  return `${prefix}${clean.slice(start, end)}${suffix}`;
}

/**
 * In-transcript search dialog (Ctrl+F). Matches across message content and
 * tool summaries (bounded at MAX_SEARCH_RESULTS), displays match count and
 * active index (K/N), and jumps to the selected message.
 */
export const SearchModal: Component<SearchModalProps> = (props) => {
  const [query, setQuery] = createSignal("");
  const [activeIndex, setActiveIndex] = createSignal(0);
  const [listFocused, setListFocused] = createSignal(false);

  let inputRef: InputRenderable | undefined;

  createEffect(() => {
    if (props.visible) {
      setQuery("");
      setActiveIndex(0);
      setListFocused(false);
    }
  });

  const searchResult = createMemo<{ items: SearchMatch[]; capped: boolean }>(() => {
    const q = query().trim().toLowerCase();
    if (!q) return { items: [], capped: false };
    const results: SearchMatch[] = [];
    let capped = false;
    for (const msg of props.messages) {
      if (results.length >= MAX_SEARCH_RESULTS) {
        capped = true;
        break;
      }
      if (msg.content && msg.content.toLowerCase().includes(q)) {
        results.push({
          msgId: msg.id,
          author: stripSingleLineControls(msg.author),
          role: msg.role,
          source: "content",
          snippet: buildSnippet(msg.content, q),
          timestamp: msg.timestamp,
        });
      }
      if (msg.tool_cards && msg.tool_cards.length > 0) {
        for (const card of msg.tool_cards) {
          if (results.length >= MAX_SEARCH_RESULTS) {
            capped = true;
            break;
          }
          const combined = `${card.tool_name}: ${card.summary}`;
          if (combined.toLowerCase().includes(q)) {
            results.push({
              msgId: msg.id,
              author: stripSingleLineControls(card.tool_name),
              role: msg.role,
              source: "tool",
              snippet: buildSnippet(card.summary || card.tool_name, q),
              timestamp: msg.timestamp,
            });
          }
        }
      }
    }
    return { items: results, capped };
  });

  const matches = createMemo(() => searchResult().items);

  const clampedIndex = createMemo(() => {
    const len = matches().length;
    if (len === 0) return 0;
    return Math.min(Math.max(activeIndex(), 0), len - 1);
  });

  const isSelectedMatch = createSelector(clampedIndex);

  const matchCounterText = createMemo(() => {
    const total = matches().length;
    const suffix = searchResult().capped ? "+" : "";
    const matchWord = total === 1 && !suffix ? "match" : "matches";
    const position = total > 0 ? `${clampedIndex() + 1}/${total}${suffix}` : "0/0";
    return `${total}${suffix} ${matchWord} (${position})`;
  });

  const nextMatch = () => {
    const len = matches().length;
    if (len === 0) return;
    setActiveIndex((prev) => (prev + 1) % len);
  };

  const prevMatch = () => {
    const len = matches().length;
    if (len === 0) return;
    setActiveIndex((prev) => (prev - 1 + len) % len);
  };

  const selectCurrent = () => {
    const target = matches()[clampedIndex()];
    if (!target) return;
    props.onSelectMessage(target.msgId);
  };

  const handleKeyDown = (event: KeyEvent) => {
    if (event.name === "escape") {
      event.preventDefault?.();
      props.onClose();
      return;
    }
    if (event.name === "tab") {
      event.preventDefault?.();
      setListFocused((prev) => !prev);
      return;
    }
    if (event.name === "down" || (event.ctrl && event.name === "n")) {
      event.preventDefault?.();
      nextMatch();
      return;
    }
    if (event.name === "up" || (event.ctrl && event.name === "p")) {
      event.preventDefault?.();
      prevMatch();
      return;
    }
    if (event.name === "home") {
      event.preventDefault?.();
      setActiveIndex(0);
      return;
    }
    if (event.name === "end") {
      event.preventDefault?.();
      const len = matches().length;
      if (len > 0) setActiveIndex(len - 1);
      return;
    }
    if (event.name === "return" || event.name === "enter") {
      event.preventDefault?.();
      if (event.shift) {
        prevMatch();
      } else {
        selectCurrent();
      }
      return;
    }
    if (listFocused()) {
      if (event.name === "n") {
        event.preventDefault?.();
        nextMatch();
        return;
      }
      if (event.name === "p") {
        event.preventDefault?.();
        prevMatch();
      }
    }
  };

  return (
    <ModalShell
      visible={props.visible}
      title="Search Transcript"
      subtitle={matchCounterText()}
      width="84%"
      maxWidth={96}
      height={20}
      footerLeft="Enter Jump · ↓/Ctrl+N Next · ↑/Ctrl+P Prev · Tab Focus List (n/p)"
      footerRight="Esc Close"
      zIndex={110}
      onClose={props.onClose}
    >
      {/* Query input + match controls */}
      <box
        flexDirection="row"
        alignItems="center"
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
          placeholder="Search messages & tool summaries..."
          backgroundColor={THEME.surfaceAlt}
          textColor={THEME.text}
          focusedBackgroundColor={THEME.surfaceAlt}
          focusedTextColor={THEME.text}
          placeholderColor={THEME.textMuted}
          focused={props.visible && !listFocused()}
          onInput={(val) => {
            const text =
              typeof val === "string" ? val : (inputRef?.value ?? query());
            setQuery(text);
            setActiveIndex(0);
          }}
          onSubmit={selectCurrent}
          onKeyDown={handleKeyDown}
        />
        <box flexShrink={0} onMouseDown={prevMatch}>
          <text fg={THEME.textMuted}>[p Prev]</text>
        </box>
        <box flexShrink={0} onMouseDown={nextMatch}>
          <text fg={THEME.textMuted}>[n Next]</text>
        </box>
      </box>

      {/* Match list */}
      <Show
        when={query().trim().length > 0}
        fallback={
          <box
            flexGrow={1}
            justifyContent="center"
            alignItems="center"
            width="100%"
            minWidth={0}
          >
            <text fg={THEME.textMuted}>
              Type to search across {props.messages.length} transcript message
              {props.messages.length === 1 ? "" : "s"}
            </text>
          </box>
        }
      >
        <Show
          when={matches().length > 0}
          fallback={
            <box
              flexGrow={1}
              justifyContent="center"
              alignItems="center"
              width="100%"
              minWidth={0}
            >
              <text fg={THEME.textMuted}>No matches found</text>
            </box>
          }
        >
          <scrollbox flexGrow={1} width="100%" scrollY={true} scrollX={false}>
            <box flexDirection="column" width="100%" minWidth={0} gap={0}>
              <For each={matches()}>
                {(match, index) => {
                  const selected = () => isSelectedMatch(index());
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
                      backgroundColor={
                        selected() ? THEME.surfaceAlt : THEME.surface
                      }
                      onMouseOver={() => setActiveIndex(index())}
                      onMouseDown={() => {
                        setActiveIndex(index());
                        props.onSelectMessage(match.msgId);
                      }}
                    >
                      <box
                        flexDirection="row"
                        alignItems="center"
                        gap={1}
                        flexShrink={0}
                      >
                        <text fg={selected() ? THEME.accent : THEME.textMuted}>
                          {selected() ? "▸" : " "}
                        </text>
                        <box
                          backgroundColor={
                            match.source === "tool"
                              ? THEME.badgePerm
                              : THEME.badgeModel
                          }
                          paddingX={1}
                          flexShrink={0}
                        >
                          <text fg={THEME.text}>
                            {match.source === "tool" ? "tool" : match.role}
                          </text>
                        </box>
                      </box>
                      <text
                        fg={selected() ? THEME.text : THEME.textMuted}
                        wrapMode="none"
                        flexGrow={1}
                      >
                        {match.snippet}
                      </text>
                      <text fg={THEME.textMuted} wrapMode="none" flexShrink={0}>
                        {index() + 1}/{matches().length}
                      </text>
                    </box>
                  );
                }}
              </For>
            </box>
          </scrollbox>
        </Show>
      </Show>
    </ModalShell>
  );
};
