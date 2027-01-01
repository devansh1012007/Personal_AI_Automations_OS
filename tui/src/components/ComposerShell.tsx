import {
  createEffect,
  createMemo,
  createSignal,
  For,
  Show,
  type Component,
} from "solid-js";
import type { KeyEvent, TextareaRenderable } from "@opentui/core";
import type { AttachmentItem } from "../bridge/types";
import {
  getCustomCommandArgCompletions,
  type CustomSlashCommand,
} from "../commands/custom_loader";
import {
  parseSlashInput,
  searchCommands,
  type AutocompleteItem,
} from "../commands/registry";
import {
  ComposerEngine,
  computeComposerHeight,
  sanitizeClipboardPaste,
  type VimMode,
} from "../composer/engine";
import {
  applyTriggerCompletion,
  detectTrigger,
  parseFileLineRange,
  type TriggerKind,
} from "../composer/triggers";
import { COMMAND_HINTS } from "../keymap/bindings";
import { listThemes, THEME } from "../theme/palette";
import { AutocompletePopup } from "./AutocompletePopup";

export interface SkillCatalogEntry {
  name: string;
  description?: string;
}

export interface ComposerShellProps {
  value: string;
  attachments: AttachmentItem[];
  focused?: boolean;
  disabled?: boolean;
  busy?: boolean;
  compactChrome?: boolean;
  placeholder?: string;
  workspaceFiles?: string[];
  skillsCatalog?: SkillCatalogEntry[];
  customCommands?: CustomSlashCommand[];
  engine?: ComposerEngine;
  vimMode?: VimMode;
  onVimModeChange?: (mode: VimMode) => void;
  onStatusMessage?: (message: string) => void;
  onInput?: (value: string) => void;
  onSubmit?: (value: string) => void;
  onRemoveAttachment?: (id: string) => void;
  onRequestAttach?: () => void;
  textareaRef?: (el: TextareaRenderable) => void;
}

const NOTE_TAG_SUGGESTIONS: ReadonlyArray<{
  tag: string;
  detail: string;
}> = [
  { tag: "#decision", detail: "Record an architectural or design decision" },
  { tag: "#bug", detail: "Flag a defect or unexpected behavior" },
  { tag: "#todo", detail: "Add a follow-up action item" },
  { tag: "#constraint", detail: "Document a hard requirement or boundary" },
  { tag: "#context", detail: "Attach background context or reference" },
];

const BUILTIN_ARG_COMPLETIONS: Readonly<Record<string, ReadonlyArray<string>>> = {
  "/verbosity": ["compact", "normal", "detailed", "debug"],
  "/v": ["compact", "normal", "detailed", "debug"],
  "/diff": ["all", "unstaged", "staged", "last_turn"],
  "/changes": ["all", "unstaged", "staged", "last_turn"],
  "/stash": ["push", "pop", "list", "clear"],
  "/theme": listThemes().map((t) => t.name),
};

function isOnFirstLine(text: string, cursor: number): boolean {
  const clamped = Math.max(0, Math.min(cursor, text.length));
  return !text.slice(0, clamped).includes("\n");
}

function isOnLastLine(text: string, cursor: number): boolean {
  const clamped = Math.max(0, Math.min(cursor, text.length));
  return !text.slice(clamped).includes("\n");
}

function triggerHintBadge(kind: TriggerKind): string | null {
  switch (kind) {
    case "slash":
      return "[/ CMD]";
    case "file":
      return "[@ FILE]";
    case "skill":
      return "[$ SKILL]";
    case "note":
      return "[# NOTE]";
    case "shell":
      return "[! SHELL]";
    case "none":
    default:
      return null;
  }
}

function popupTitle(kind: TriggerKind): string {
  switch (kind) {
    case "slash":
      return "Commands (/)";
    case "file":
      return "Workspace Files (@)";
    case "skill":
      return "Skills ($)";
    case "note":
      return "Context Tags (#)";
    default:
      return "Suggestions";
  }
}

function vimBadgeLabel(mode: VimMode): string | null {
  switch (mode) {
    case "normal":
      return "[VIM:NORMAL]";
    case "insert":
      return "[VIM:INSERT]";
    case "visual":
      return "[VIM:VISUAL]";
    case "off":
    default:
      return null;
  }
}

/**
 * ComposerShell renders Chrome Elements 11–13:
 * (11) Full Composer multiline input area (auto-resize, Vim, undo/redo, stash,
 *      external editor, line-aware history, clipboard sanitization, triggers + autocomplete)
 * (12) Attachment & live mode badge bar (chips, mode badges, paste summary, [+ Attach] trigger)
 * (13) Command hint strip (key shortcuts from COMMAND_HINTS)
 */
export const ComposerShell: Component<ComposerShellProps> = (props) => {
  const engine = props.engine ?? new ComposerEngine();
  if (props.value && engine.getValue() !== props.value) {
    engine.setText(props.value);
  }

  let textareaInstance: TextareaRenderable | undefined;
  let internalUpdate = false;

  const [internalText, setInternalText] = createSignal(props.value);
  const [cursorPos, setCursorPos] = createSignal(props.value.length);
  const [selectedIndex, setSelectedIndex] = createSignal(0);
  const [dismissedTriggerKey, setDismissedTriggerKey] = createSignal<string | null>(null);
  const [localVimMode, setLocalVimMode] = createSignal<VimMode>(engine.vimMode);
  const [stashCount, setStashCount] = createSignal(engine.stashCount);

  const normalizedFiles = createMemo(() =>
    (props.workspaceFiles ?? []).map((path) => ({ path, lower: path.toLowerCase() })),
  );
  const attachedPaths = createMemo(
    () => new Set(props.attachments.map((a) => a.path ?? a.label)),
  );
  const normalizedSkills = createMemo(() =>
    (props.skillsCatalog ?? []).map((skill) => ({
      skill,
      nameLower: skill.name.toLowerCase(),
      descLower: (skill.description ?? "").toLowerCase(),
    })),
  );

  const effectiveVimMode = createMemo<VimMode>(() => props.vimMode ?? localVimMode());

  // Keep internal state synced with controlled props.value updates from parent.
  createEffect(() => {
    const incoming = props.value;
    setStashCount(engine.stashCount);
    if (internalUpdate) {
      internalUpdate = false;
      return;
    }
    setInternalText(incoming);
    setCursorPos(incoming.length);
    if (engine.getValue() !== incoming) {
      engine.setText(incoming);
    }
    if (textareaInstance && textareaInstance.plainText !== incoming) {
      textareaInstance.setText(incoming);
    }
  });

  // Sync controlled vimMode prop into engine when supplied.
  createEffect(() => {
    const incoming = props.vimMode;
    if (incoming !== undefined && engine.vimMode !== incoming) {
      engine.setVimMode(incoming);
      setLocalVimMode(incoming);
    }
  });

  const currentText = createMemo(() => internalText());
  const maxComposerRows = createMemo(() => (props.compactChrome ? 4 : 6));
  const composerHeight = createMemo(() =>
    computeComposerHeight(currentText(), 2, maxComposerRows()),
  );
  const activeTrigger = createMemo(() => detectTrigger(currentText(), cursorPos()));

  const largePasteBadge = createMemo(() => {
    const text = currentText();
    const lines = text.split("\n").length;
    if (lines >= 8 || text.length >= 800) {
      return `[PASTE:${lines}L·${text.length}ch]`;
    }
    return null;
  });

  const triggerKey = createMemo(() => {
    const t = activeTrigger();
    return `${t.kind}:${t.startIndex}:${t.query}`;
  });

  const commandArgContext = createMemo(() => {
    const text = currentText();
    if (!text.startsWith("/")) return null;
    const spaceIdx = text.indexOf(" ");
    if (spaceIdx <= 1) return null;
    const cmdToken = text.slice(0, spaceIdx);
    const afterCmd = text.slice(spaceIdx + 1);
    const partialArg = afterCmd.split(/\s+/).pop() ?? "";
    const partialLower = partialArg.toLowerCase();

    // Check custom command arg completions first
    const parsed = parseSlashInput(cmdToken, props.customCommands);
    const customCmd = parsed.matchedDef?.customCommand;
    if (customCmd) {
      const completions = getCustomCommandArgCompletions(customCmd, partialArg);
      if (completions.length > 0) {
        return {
          cmdName: customCmd.name,
          partialArg,
          completions,
          badge: `[${customCmd.scope}]`,
        };
      }
    }

    // Built-in command arg completions
    const builtinChoices = BUILTIN_ARG_COMPLETIONS[cmdToken.toLowerCase()];
    if (builtinChoices) {
      const matches = builtinChoices.filter(
        (c) => !partialLower || c.toLowerCase().includes(partialLower),
      );
      if (matches.length > 0 && !matches.includes(partialLower)) {
        return {
          cmdName: cmdToken,
          partialArg,
          completions: matches,
          badge: "arg",
        };
      }
    }

    return null;
  });

  const autocompleteItems = createMemo<AutocompleteItem[]>(() => {
    const argCtx = commandArgContext();
    if (argCtx) {
      return argCtx.completions.map((choice) => ({
        id: `carg:${argCtx.cmdName}:${choice}`,
        label: choice,
        insertText: choice,
        detail: `arg for ${argCtx.cmdName}`,
        badge: argCtx.badge,
      }));
    }

    const t = activeTrigger();
    const q = t.query.trim().toLowerCase();

    if (t.kind === "slash") {
      return searchCommands(t.query, undefined, props.customCommands).map((cmd) => ({
        id: `cmd:${cmd.name}`,
        label: cmd.name,
        insertText: cmd.name,
        detail: cmd.description,
        badge: cmd.badge ?? (cmd.actionType === "cli_dispatch" ? "cli" : cmd.shortcut),
      }));
    }

    if (t.kind === "file") {
      const { pathQuery, lineRange } = parseFileLineRange(t.query.trim());
      const pathLower = pathQuery.toLowerCase();
      const files = normalizedFiles();
      const attached = attachedPaths();
      const matches: AutocompleteItem[] = [];
      for (let i = 0; i < files.length && matches.length < 20; i++) {
        const entry = files[i]!;
        if (!pathLower || entry.lower.includes(pathLower)) {
          const isAttached = attached.has(entry.path);
          matches.push({
            id: `file:${entry.path}`,
            label: `@${entry.path}${lineRange}`,
            insertText: `@${entry.path}${lineRange}`,
            detail: isAttached ? "already attached" : "workspace file",
            badge: isAttached ? "attached" : "file",
          });
        }
      }
      return matches;
    }

    if (t.kind === "skill") {
      const skills = normalizedSkills();
      const matches: AutocompleteItem[] = [];
      for (let i = 0; i < skills.length && matches.length < 20; i++) {
        const entry = skills[i]!;
        if (!q || entry.nameLower.includes(q) || entry.descLower.includes(q)) {
          matches.push({
            id: `skill:${entry.skill.name}`,
            label: `$${entry.skill.name}`,
            insertText: `$${entry.skill.name}`,
            detail: entry.skill.description ?? "skill",
            badge: "skill",
          });
        }
      }
      return matches;
    }

    if (t.kind === "note") {
      return NOTE_TAG_SUGGESTIONS.filter(
        (n) => !q || n.tag.slice(1).toLowerCase().includes(q) || n.detail.toLowerCase().includes(q),
      ).map((n) => ({
        id: `note:${n.tag}`,
        label: n.tag,
        insertText: n.tag,
        detail: n.detail,
        badge: "note",
      }));
    }

    return [];
  });

  const isTriggerPopupKind = createMemo(() => {
    if (commandArgContext() !== null) return true;
    const kind = activeTrigger().kind;
    return kind === "slash" || kind === "file" || kind === "skill" || kind === "note";
  });

  const autocompleteOpen = createMemo(() => {
    if (!isTriggerPopupKind()) return false;
    if (dismissedTriggerKey() === triggerKey()) return false;
    return autocompleteItems().length > 0;
  });

  const clampedSelectedIndex = createMemo(() => {
    const len = autocompleteItems().length;
    if (len === 0) return 0;
    return Math.min(Math.max(selectedIndex(), 0), len - 1);
  });

  const setTextareaRef = (el: TextareaRenderable) => {
    textareaInstance = el;
    props.textareaRef?.(el);
  };

  const syncBuffer = (nextText: string, nextCursor = nextText.length) => {
    internalUpdate = true;
    setInternalText(nextText);
    setCursorPos(nextCursor);
    setSelectedIndex(0);
    setDismissedTriggerKey(null);
    setStashCount(engine.stashCount);
    if (textareaInstance && textareaInstance.plainText !== nextText) {
      textareaInstance.setText(nextText);
    }
    if (textareaInstance && "cursorOffset" in textareaInstance) {
      try {
        (textareaInstance as { cursorOffset: number }).cursorOffset = Math.max(
          0,
          Math.min(nextCursor, nextText.length),
        );
      } catch {
        // Ignore if cursorOffset is getter-only in this OpenTUI version
      }
    }
    props.onInput?.(nextText);
  };

  const acceptAutocompleteItem = (item: AutocompleteItem) => {
    const argCtx = commandArgContext();
    if (argCtx) {
      const text = currentText();
      const replaceStart = Math.max(0, text.length - argCtx.partialArg.length);
      const nextText = `${text.slice(0, replaceStart)}${item.insertText} `;
      engine.setText(nextText, nextText.length);
      syncBuffer(nextText, nextText.length);
      textareaInstance?.focus();
      return;
    }
    const completed = applyTriggerCompletion(currentText(), activeTrigger(), item.insertText);
    engine.setText(completed.text, completed.cursor);
    syncBuffer(completed.text, completed.cursor);
    textareaInstance?.focus();
  };

  const handleSubmit = () => {
    const current = sanitizeClipboardPaste(textareaInstance?.plainText ?? currentText());
    if (!current.trim() || props.disabled) return;
    engine.pushHistory(current);
    props.onSubmit?.(current);
    engine.clear();
    internalUpdate = true;
    setInternalText("");
    setCursorPos(0);
    setSelectedIndex(0);
    setDismissedTriggerKey(null);
    setStashCount(engine.stashCount);
    textareaInstance?.clear();
  };

  const handleKeyDown = (event: KeyEvent) => {
    const name = (event.name ?? "").toLowerCase();

    // Autocomplete popup interactions take priority when open.
    if (autocompleteOpen()) {
      if (name === "tab" || name === "return" || name === "enter") {
        event.preventDefault?.();
        const item = autocompleteItems()[clampedSelectedIndex()];
        if (item) {
          acceptAutocompleteItem(item);
        }
        return;
      }
      if (name === "down") {
        event.preventDefault?.();
        const len = autocompleteItems().length;
        setSelectedIndex((prev) => (prev + 1) % len);
        return;
      }
      if (name === "up") {
        event.preventDefault?.();
        const len = autocompleteItems().length;
        setSelectedIndex((prev) => (prev - 1 + len) % len);
        return;
      }
      if (name === "escape") {
        event.preventDefault?.();
        setDismissedTriggerKey(triggerKey());
        return;
      }
    }

    // Undo / Redo (Ctrl+Z / Ctrl+Y)
    if (event.ctrl && name === "z") {
      event.preventDefault?.();
      if (engine.undo()) {
        syncBuffer(engine.getValue(), engine.getCursor());
        props.onStatusMessage?.("Undo");
      }
      return;
    }
    if (event.ctrl && name === "y") {
      event.preventDefault?.();
      if (engine.redo()) {
        syncBuffer(engine.getValue(), engine.getCursor());
        props.onStatusMessage?.("Redo");
      }
      return;
    }

    // Stash push (Ctrl+S)
    if (event.ctrl && name === "s") {
      event.preventDefault?.();
      const entry = engine.stashPush();
      if (entry) {
        syncBuffer("", 0);
        props.onStatusMessage?.(`Stashed draft (${engine.stashCount} saved)`);
      } else {
        props.onStatusMessage?.("Nothing to stash");
      }
      return;
    }

    // External editor (Ctrl+G)
    if (event.ctrl && name === "g") {
      event.preventDefault?.();
      const result = engine.openExternalEditor();
      if (result.ok) {
        syncBuffer(engine.getValue(), engine.getCursor());
        props.onStatusMessage?.("Loaded draft from $EDITOR");
      } else {
        props.onStatusMessage?.(`Editor failed: ${result.error ?? "unknown error"}`);
      }
      return;
    }

    // Vim mode key routing when enabled
    if (effectiveVimMode() !== "off" && !event.meta && !event.super) {
      const keyToken = name === "escape" ? "Escape" : event.sequence || name;
      if (engine.handleVimKey(keyToken, Boolean(event.ctrl))) {
        event.preventDefault?.();
        setLocalVimMode(engine.vimMode);
        props.onVimModeChange?.(engine.vimMode);
        syncBuffer(engine.getValue(), engine.getCursor());
        return;
      }
    }

    // History navigation when autocomplete popup is closed — only at first/last line
    // so multiline drafts retain normal vertical cursor movement.
    if (name === "up" && !event.ctrl && !event.meta && !event.shift) {
      const text = textareaInstance?.plainText ?? currentText();
      const cur =
        textareaInstance && "cursorOffset" in textareaInstance && typeof textareaInstance.cursorOffset === "number"
          ? textareaInstance.cursorOffset
          : cursorPos();
      if (isOnFirstLine(text, cur) && engine.historyUp()) {
        event.preventDefault?.();
        syncBuffer(engine.getValue(), engine.getCursor());
      }
      return;
    }
    if (name === "down" && !event.ctrl && !event.meta && !event.shift) {
      const text = textareaInstance?.plainText ?? currentText();
      const cur =
        textareaInstance && "cursorOffset" in textareaInstance && typeof textareaInstance.cursorOffset === "number"
          ? textareaInstance.cursorOffset
          : cursorPos();
      if (isOnLastLine(text, cur) && engine.historyDown()) {
        event.preventDefault?.();
        syncBuffer(engine.getValue(), engine.getCursor());
      }
      return;
    }

    // Enter submits; Shift+Enter inserts a newline.
    if (name === "return" || name === "enter") {
      if (event.shift) {
        return; // Allow textarea default newline insertion
      }
      event.preventDefault?.();
      handleSubmit();
    }
  };

  const modeBadgeVim = createMemo(() => vimBadgeLabel(effectiveVimMode()));
  const modeBadgeTrigger = createMemo(() => triggerHintBadge(activeTrigger().kind));
  const effectivePlaceholder = createMemo(() => {
    if (activeTrigger().kind === "shell") {
      return "Run local shell command... (Enter to execute)";
    }
    if (props.busy) {
      return "Agent busy — Enter queues follow-up prompt (Esc to stop)";
    }
    return props.placeholder ?? "Ask PAA anything... (Enter to send, Shift+Enter newline)";
  });

  return (
    <box
      flexDirection="column"
      width="100%"
      minWidth={0}
      backgroundColor={THEME.surface}
      border={props.compactChrome ? [] : ["top"]}
      borderStyle={props.compactChrome ? undefined : "single"}
      borderColor={
        props.compactChrome
          ? undefined
          : props.focused
            ? THEME.borderFocus
            : THEME.border
      }
      paddingX={1}
      flexShrink={0}
      gap={0}
    >
      {/* Element 12: Attachment control bar + live mode badges */}
      <Show
        when={
          !props.compactChrome ||
          props.attachments.length > 0 ||
          Boolean(largePasteBadge()) ||
          Boolean(modeBadgeVim()) ||
          Boolean(modeBadgeTrigger()) ||
          stashCount() > 0
        }
      >
      <box
        flexDirection="row"
        justifyContent="space-between"
        alignItems="center"
        width="100%"
        minWidth={0}
        gap={1}
      >
        <box flexDirection="row" gap={1} flexShrink={1} minWidth={0}>
          <Show
            when={props.attachments.length > 0}
            fallback={
              <text fg={THEME.textMuted} wrapMode="none">
                {props.busy ? "Queue mode active · No attachments" : "No attachments"}
              </text>
            }
          >
            <For each={props.attachments}>
              {(item) => (
                <box
                  flexDirection="row"
                  gap={1}
                  backgroundColor={THEME.surfaceAlt}
                  paddingX={1}
                  onMouseDown={() => props.onRemoveAttachment?.(item.id)}
                >
                  <text fg={THEME.accent}>📎 {item.label}</text>
                  <text fg={THEME.textMuted}>×</text>
                </box>
              )}
            </For>
          </Show>
        </box>
        <box flexDirection="row" gap={1} alignItems="center" flexShrink={0}>
          <Show when={largePasteBadge()}>
            {(badge) => (
              <box backgroundColor={THEME.surfaceAlt} paddingX={1} flexShrink={0}>
                <text fg={THEME.warning}>{badge()}</text>
              </box>
            )}
          </Show>
          <Show when={modeBadgeVim()}>
            <box backgroundColor={THEME.badgeAgent} paddingX={1} flexShrink={0}>
              <text fg={THEME.text}>{modeBadgeVim()}</text>
            </box>
          </Show>
          <Show when={modeBadgeTrigger()}>
            <box
              backgroundColor={
                activeTrigger().kind === "shell" ? THEME.warning : THEME.badgeModel
              }
              paddingX={1}
              flexShrink={0}
            >
              <text fg={activeTrigger().kind === "shell" ? THEME.bg : THEME.text}>
                {modeBadgeTrigger()}
              </text>
            </box>
          </Show>
          <Show when={stashCount() > 0}>
            <box backgroundColor={THEME.surfaceAlt} paddingX={1} flexShrink={0}>
              <text fg={THEME.accent}>{`[STASH:${stashCount()}]`}</text>
            </box>
          </Show>
          <box
            backgroundColor={THEME.surfaceAlt}
            paddingX={1}
            onMouseDown={() => props.onRequestAttach?.()}
            flexShrink={0}
          >
            <text fg={THEME.text}>[+ Attach]</text>
          </box>
        </box>
      </box>
      </Show>

      {/* Autocomplete popup rendered directly above the composer input */}
      <AutocompletePopup
        visible={autocompleteOpen()}
        title={popupTitle(activeTrigger().kind)}
        items={autocompleteItems()}
        selectedIndex={clampedSelectedIndex()}
        onSelect={acceptAutocompleteItem}
        onHover={(index) => setSelectedIndex(index)}
      />

      {/* Element 11: Multiline composer input area */}
      <box
        flexDirection="row"
        width="100%"
        minWidth={0}
        minHeight={composerHeight()}
        maxHeight={maxComposerRows()}
        backgroundColor={THEME.surfaceAlt}
        paddingX={1}
        border={true}
        borderStyle="single"
        borderColor={
          activeTrigger().kind === "shell"
            ? THEME.warning
            : props.focused
              ? THEME.borderFocus
              : THEME.border
        }
      >
        <text fg={activeTrigger().kind === "shell" ? THEME.warning : THEME.accent}>
          {activeTrigger().kind === "shell" ? "! " : "❯ "}
        </text>
        <textarea
          ref={setTextareaRef}
          flexGrow={1}
          initialValue={props.value}
          placeholder={effectivePlaceholder()}
          backgroundColor={THEME.surfaceAlt}
          textColor={THEME.text}
          focusedBackgroundColor={THEME.surfaceAlt}
          focusedTextColor={THEME.text}
          placeholderColor={THEME.textMuted}
          focused={props.focused}
          onSubmit={handleSubmit}
          onContentChange={(val) => {
            const raw =
              typeof val === "string" ? val : (textareaInstance?.plainText ?? currentText());
            const sanitized = sanitizeClipboardPaste(raw);
            if (sanitized === currentText()) {
              return;
            }
            if (sanitized !== raw) {
              textareaInstance?.setText(sanitized);
            }
            const rawCursor =
              textareaInstance && "cursorOffset" in textareaInstance
                ? textareaInstance.cursorOffset
                : undefined;
            const nextCursor =
              typeof rawCursor === "number"
                ? Math.max(0, Math.min(rawCursor, sanitized.length))
                : sanitized.length;
            engine.setText(sanitized, nextCursor);
            internalUpdate = true;
            setInternalText(sanitized);
            setCursorPos(nextCursor);
            setSelectedIndex(0);
            setDismissedTriggerKey(null);
            setStashCount(engine.stashCount);
            props.onInput?.(sanitized);
          }}
          onKeyDown={handleKeyDown}
        />
      </box>

      {/* Element 13: Command hint strip (hidden on ultra-short viewports to preserve transcript space) */}
      <Show when={!props.compactChrome}>
        <box flexDirection="row" gap={2} width="100%" height={1} overflow="hidden">
          <For each={COMMAND_HINTS}>
            {(hint) => (
              <box flexDirection="row" gap={0} flexShrink={0}>
                <text fg={THEME.accent}>{hint.keys}</text>
                <text fg={THEME.textMuted}> {hint.label}</text>
              </box>
            )}
          </For>
        </box>
      </Show>
    </box>
  );
};
