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
import { THEME } from "../theme/palette";
import {
  collapseToSingleLine,
  stripSingleLineControls,
} from "../utils/sanitize";
import { ModalShell } from "./ModalShell";

export interface SessionPickerItem {
  session_id: string;
  title?: string;
  updated_at?: string;
  turn_count?: number;
}

export interface SessionPickerModalProps {
  visible: boolean;
  sessions: Array<SessionPickerItem>;
  activeSessionId: string | null;
  loading?: boolean;
  onSelectSession: (id: string) => void;
  onNewSession: () => void;
  onClose: () => void;
}

function formatSessionMeta(session: SessionPickerItem): string {
  const parts: string[] = [];
  if (typeof session.turn_count === "number") {
    parts.push(`${session.turn_count} turn${session.turn_count === 1 ? "" : "s"}`);
  }
  if (session.updated_at) {
    parts.push(stripSingleLineControls(session.updated_at));
  }
  return parts.join(" · ");
}

/**
 * Session switcher modal with live search filter, [+ New Session] action,
 * active-session badge via createSelector, and keyboard navigation.
 */
export const SessionPickerModal: Component<SessionPickerModalProps> = (props) => {
  const [query, setQuery] = createSignal("");
  const [selectedIndex, setSelectedIndex] = createSignal(0);

  let inputRef: InputRenderable | undefined;

  createEffect(() => {
    if (props.visible) {
      setQuery("");
      setSelectedIndex(0);
    }
  });

  const filteredSessions = createMemo(() => {
    const q = query().trim().toLowerCase();
    if (!q) return props.sessions;
    return props.sessions.filter((session) => {
      const title = (session.title ?? "").toLowerCase();
      const id = session.session_id.toLowerCase();
      return title.includes(q) || id.includes(q);
    });
  });

  // Row 0 is always the [+ New Session] action; session rows follow at index 1..N.
  const totalRows = createMemo(() => 1 + filteredSessions().length);

  const clampedIndex = createMemo(() => {
    const len = totalRows();
    if (len === 0) return 0;
    return Math.min(Math.max(selectedIndex(), 0), len - 1);
  });

  const isSelectedRow = createSelector(clampedIndex);
  const isActiveSession = createSelector(() => props.activeSessionId);

  const moveSelection = (delta: number) => {
    const len = totalRows();
    if (len === 0) return;
    setSelectedIndex((prev) => (prev + delta + len) % len);
  };

  const executeSelected = () => {
    const idx = clampedIndex();
    if (idx === 0) {
      props.onNewSession();
      return;
    }
    const target = filteredSessions()[idx - 1];
    if (!target) return;
    props.onSelectSession(target.session_id);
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
    if (event.name === "return" || event.name === "enter") {
      event.preventDefault?.();
      executeSelected();
    }
  };

  return (
    <ModalShell
      visible={props.visible}
      title="Sessions"
      subtitle={
        props.loading
          ? "Loading sessions…"
          : `${filteredSessions().length} session${filteredSessions().length === 1 ? "" : "s"}`
      }
      width="80%"
      maxWidth={90}
      height={20}
      footerLeft="↑/↓ Navigate · Enter Select"
      footerRight="Esc Close"
      zIndex={110}
      onClose={props.onClose}
    >
      {/* Search input */}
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
          placeholder="Filter sessions by title or ID..."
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

      {/* Session rows */}
      <scrollbox flexGrow={1} width="100%" scrollY={true} scrollX={false}>
        <box flexDirection="column" width="100%" minWidth={0} gap={0}>
          {/* [+ New Session] row */}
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
              isSelectedRow(0) ? THEME.surfaceAlt : THEME.surface
            }
            onMouseOver={() => setSelectedIndex(0)}
            onMouseDown={() => {
              setSelectedIndex(0);
              props.onNewSession();
            }}
          >
            <text fg={isSelectedRow(0) ? THEME.success : THEME.accent} wrapMode="none">
              {isSelectedRow(0) ? "▸ " : "  "}
              <strong>[+ New Session]</strong>
            </text>
            <text fg={THEME.textMuted} wrapMode="none">
              Start fresh conversation
            </text>
          </box>

          <Show
            when={!props.loading}
            fallback={
              <box
                width="100%"
                paddingX={2}
                paddingY={1}
                justifyContent="center"
                alignItems="center"
              >
                <text fg={THEME.textMuted}>Loading sessions…</text>
              </box>
            }
          >
            <Show
              when={filteredSessions().length > 0}
              fallback={
                <box
                  width="100%"
                  paddingX={2}
                  paddingY={1}
                  justifyContent="center"
                  alignItems="center"
                >
                  <text fg={THEME.textMuted}>
                    {query().trim()
                      ? "No sessions match filter"
                      : "No saved sessions yet"}
                  </text>
                </box>
              }
            >
              <For each={filteredSessions()}>
                {(session, index) => {
                  const rowIdx = () => index() + 1;
                  const selected = () => isSelectedRow(rowIdx());
                  const active = () => isActiveSession(session.session_id);
                  const displayTitle = createMemo(() => {
                    const raw = session.title?.trim() || session.session_id;
                    return collapseToSingleLine(raw, 48);
                  });
                  const meta = createMemo(() => formatSessionMeta(session));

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
                      onMouseOver={() => setSelectedIndex(rowIdx())}
                      onMouseDown={() => {
                        setSelectedIndex(rowIdx());
                        props.onSelectSession(session.session_id);
                      }}
                    >
                      <box
                        flexDirection="row"
                        alignItems="center"
                        gap={1}
                        minWidth={0}
                        flexGrow={1}
                      >
                        <text fg={selected() ? THEME.accent : THEME.textMuted} flexShrink={0}>
                          {selected() ? "▸" : " "}
                        </text>
                        <text
                          fg={selected() ? THEME.text : active() ? THEME.accent : THEME.text}
                          wrapMode="none"
                        >
                          {selected() || active() ? (
                            <strong>{displayTitle()}</strong>
                          ) : (
                            displayTitle()
                          )}
                        </text>
                        <Show when={active()}>
                          <text fg={THEME.success} wrapMode="none" flexShrink={0}>
                            (active)
                          </text>
                        </Show>
                      </box>
                      <text fg={THEME.textMuted} wrapMode="none" flexShrink={0}>
                        {meta()}
                      </text>
                    </box>
                  );
                }}
              </For>
            </Show>
          </Show>
        </box>
      </scrollbox>
    </ModalShell>
  );
};
