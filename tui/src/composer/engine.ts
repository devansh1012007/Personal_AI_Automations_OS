import { mkdtempSync, readFileSync, rmdirSync, unlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

export type VimMode = "off" | "normal" | "insert" | "visual";

export interface ComposerSnapshot {
  text: string;
  cursor: number;
  selectionAnchor: number | null;
}

export interface StashEntry {
  id: string;
  text: string;
  createdAt: string;
}

const MAX_UNDO_STACK = 100;
const MAX_HISTORY = 200;
const MAX_STASHES = 50;
const MAX_DRAFTS = 50;

// Matches \r, bracketed paste delimiters, CSI/OSC/2-byte ANSI escapes, and C0/C1
// control characters other than newline (\x0a) and tab (\x09).
const FAST_SANITIZE_CHECK_RE = /[\r\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]/;
const BRACKETED_PASTE_RE = /\x1b\[20[01]~/g;
const ANSI_CSI_RE = /\x1b\[[0-?]*[ -/]*[@-~]/g;
const ANSI_OSC_RE = /\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g;
const ANSI_ESC_RE = /\x1b[@-Z\\-_]/g;
const UNSAFE_CONTROL_RE = /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]/g;

/**
 * Computes auto-resized composer row height clamped to `[minRows, maxRows]`.
 */
export function computeComposerHeight(
  text: string,
  minRows = 3,
  maxRows = 12,
  wrapWidth?: number,
): number {
  const lines = text.split("\n");
  let rows = 0;

  if (wrapWidth !== undefined && wrapWidth > 0) {
    for (const line of lines) {
      rows += Math.max(1, Math.ceil(line.length / wrapWidth));
    }
  } else {
    rows = lines.length;
  }

  return Math.max(minRows, Math.min(maxRows, rows));
}

/**
 * Normalizes line endings to `\n` and strips bracketed paste markers, ANSI
 * escape sequences, and unsafe control characters (preserving `\n` and `\t`).
 */
export function sanitizeClipboardPaste(raw: string): string {
  if (!FAST_SANITIZE_CHECK_RE.test(raw)) {
    return raw;
  }
  return raw
    .replace(/\r\n/g, "\n")
    .replace(/\r/g, "\n")
    .replace(BRACKETED_PASTE_RE, "")
    .replace(ANSI_CSI_RE, "")
    .replace(ANSI_OSC_RE, "")
    .replace(ANSI_ESC_RE, "")
    .replace(UNSAFE_CONTROL_RE, "");
}

/**
 * Launches `$VISUAL || $EDITOR || vi` against a temporary file containing
 * `initialText`, returns the edited contents on success, and always removes
 * the temporary file in `finally`.
 */
export function launchExternalEditor(
  initialText: string,
  spawnSyncFn?: typeof Bun.spawnSync,
): { ok: boolean; text: string; error?: string } {
  const editorEnv = process.env.VISUAL || process.env.EDITOR || "vi";
  const editorArgs = editorEnv.trim().split(/\s+/).filter(Boolean);
  if (editorArgs.length === 0) {
    editorArgs.push("vi");
  }

  const tempDir = mkdtempSync(join(tmpdir(), "paa-composer-"));
  const tempFile = join(tempDir, "draft.txt");

  try {
    writeFileSync(tempFile, initialText, { encoding: "utf8", mode: 0o600 });
    const spawn = spawnSyncFn ?? Bun.spawnSync;
    const proc = spawn([...editorArgs, tempFile], {
      stdin: "inherit",
      stdout: "inherit",
      stderr: "inherit",
    });

    if (proc.exitCode !== 0) {
      return {
        ok: false,
        text: initialText,
        error: `Editor exited with code ${proc.exitCode ?? "unknown"}`,
      };
    }

    const updated = sanitizeClipboardPaste(readFileSync(tempFile, "utf8"));
    return { ok: true, text: updated };
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    return { ok: false, text: initialText, error: message };
  } finally {
    try {
      unlinkSync(tempFile);
    } catch {
      // File may already have been removed by the editor or failed before write.
    }
    try {
      rmdirSync(tempDir);
    } catch {
      // Directory cleanup is best-effort.
    }
  }
}

function isWordChar(ch: string): boolean {
  return /[A-Za-z0-9_]/.test(ch);
}

function getLineBounds(text: string, pos: number): { start: number; end: number } {
  const clamped = Math.max(0, Math.min(pos, text.length));
  const prevNl = text.lastIndexOf("\n", Math.max(0, clamped - 1));
  const start = clamped === 0 || prevNl === -1 ? 0 : prevNl + 1;
  const nextNl = text.indexOf("\n", clamped);
  const end = nextNl === -1 ? text.length : nextNl;
  return { start, end };
}

export class ComposerEngine {
  private text = "";
  private cursor = 0;
  private selectionAnchor: number | null = null;

  private history: string[] = [];
  private historyIndex = -1;
  private unsentDraft = "";

  private undoStack: ComposerSnapshot[] = [];
  private redoStack: ComposerSnapshot[] = [];

  private _vimMode: VimMode = "off";
  private vimPendingKey: string | null = null;
  private vimRegister = "";

  private drafts = new Map<string, ComposerSnapshot>();
  private stashes: StashEntry[] = [];
  private stashSeq = 0;

  // --- Snapshot / Undo / Redo helpers ---

  private snapshot(): ComposerSnapshot {
    return {
      text: this.text,
      cursor: this.cursor,
      selectionAnchor: this.selectionAnchor,
    };
  }

  private pushUndo(): void {
    this.undoStack.push(this.snapshot());
    if (this.undoStack.length > MAX_UNDO_STACK) {
      this.undoStack.shift();
    }
    this.redoStack = [];
  }

  private applySnapshot(snap: ComposerSnapshot): void {
    this.text = snap.text;
    this.cursor = Math.max(0, Math.min(snap.cursor, this.text.length));
    this.selectionAnchor =
      snap.selectionAnchor === null
        ? null
        : Math.max(0, Math.min(snap.selectionAnchor, this.text.length));
  }

  private deleteRange(start: number, end: number): string {
    const s = Math.max(0, Math.min(start, this.text.length));
    const e = Math.max(s, Math.min(end, this.text.length));
    const removed = this.text.slice(s, e);
    this.text = this.text.slice(0, s) + this.text.slice(e);
    this.cursor = s;
    this.selectionAnchor = null;
    return removed;
  }

  private updateCursor(nextCursor: number, extendSelection = false): void {
    const clamped = Math.max(0, Math.min(nextCursor, this.text.length));
    if (extendSelection) {
      if (this.selectionAnchor === null) {
        this.selectionAnchor = this.cursor;
      }
    } else if (this._vimMode !== "visual") {
      this.selectionAnchor = null;
    }
    this.cursor = clamped;
  }

  // --- Basic Accessors ---

  getValue(): string {
    return this.text;
  }

  getCursor(): number {
    return this.cursor;
  }

  getSelection(): { start: number; end: number } | null {
    if (this.selectionAnchor === null || this.selectionAnchor === this.cursor) {
      return null;
    }
    return {
      start: Math.min(this.selectionAnchor, this.cursor),
      end: Math.max(this.selectionAnchor, this.cursor),
    };
  }

  getHistory(): string[] {
    return [...this.history];
  }

  clear(): void {
    if (this.text.length > 0 || this.cursor !== 0 || this.selectionAnchor !== null) {
      this.pushUndo();
    }
    this.text = "";
    this.cursor = 0;
    this.selectionAnchor = null;
    this.historyIndex = -1;
  }

  // --- 1. Multiline Text Input ---

  insertText(input: string): void {
    if (input.length === 0 && !this.getSelection()) return;
    this.pushUndo();
    const sel = this.getSelection();
    if (sel) {
      this.deleteRange(sel.start, sel.end);
    }
    this.text = this.text.slice(0, this.cursor) + input + this.text.slice(this.cursor);
    this.cursor += input.length;
    this.selectionAnchor = null;
    this.historyIndex = -1;
  }

  insertNewline(): void {
    this.insertText("\n");
  }

  backspace(): void {
    const sel = this.getSelection();
    if (sel) {
      this.pushUndo();
      this.deleteRange(sel.start, sel.end);
      this.historyIndex = -1;
      return;
    }
    if (this.cursor === 0) return;
    this.pushUndo();
    this.text = this.text.slice(0, this.cursor - 1) + this.text.slice(this.cursor);
    this.cursor -= 1;
    this.selectionAnchor = null;
    this.historyIndex = -1;
  }

  deleteForward(): void {
    const sel = this.getSelection();
    if (sel) {
      this.pushUndo();
      this.deleteRange(sel.start, sel.end);
      this.historyIndex = -1;
      return;
    }
    if (this.cursor >= this.text.length) return;
    this.pushUndo();
    this.text = this.text.slice(0, this.cursor) + this.text.slice(this.cursor + 1);
    this.selectionAnchor = null;
    this.historyIndex = -1;
  }

  setText(nextText: string, nextCursor?: number): void {
    const targetCursor =
      nextCursor === undefined
        ? nextText.length
        : Math.max(0, Math.min(nextCursor, nextText.length));
    if (nextText !== this.text || targetCursor !== this.cursor) {
      this.pushUndo();
    }
    this.text = nextText;
    this.cursor = targetCursor;
    this.selectionAnchor = null;
    this.historyIndex = -1;
  }

  // --- 2. Auto-Resizing ---

  getHeight(minRows = 3, maxRows = 12): number {
    return computeComposerHeight(this.text, minRows, maxRows);
  }

  // --- 3. Input History (with unsent draft preservation) ---

  pushHistory(entry: string): void {
    if (entry.trim().length === 0) return;
    if (this.history[this.history.length - 1] !== entry) {
      this.history.push(entry);
      if (this.history.length > MAX_HISTORY) {
        this.history.shift();
      }
    }
    this.historyIndex = -1;
    this.unsentDraft = "";
  }

  historyUp(): boolean {
    if (this.history.length === 0) return false;
    if (this.historyIndex === -1) {
      this.unsentDraft = this.text;
      this.historyIndex = this.history.length - 1;
    } else if (this.historyIndex > 0) {
      this.historyIndex -= 1;
    } else {
      return false;
    }
    const entry = this.history[this.historyIndex]!;
    this.text = entry;
    this.cursor = entry.length;
    this.selectionAnchor = null;
    return true;
  }

  historyDown(): boolean {
    if (this.historyIndex === -1) return false;
    if (this.historyIndex < this.history.length - 1) {
      this.historyIndex += 1;
      const entry = this.history[this.historyIndex]!;
      this.text = entry;
      this.cursor = entry.length;
      this.selectionAnchor = null;
    } else {
      this.historyIndex = -1;
      this.text = this.unsentDraft;
      this.cursor = this.unsentDraft.length;
      this.selectionAnchor = null;
    }
    return true;
  }

  // --- 4. Cursor Navigation ---

  moveLeft(extendSelection = false): void {
    this.updateCursor(this.cursor - 1, extendSelection);
  }

  moveRight(extendSelection = false): void {
    this.updateCursor(this.cursor + 1, extendSelection);
  }

  moveLineStart(extendSelection = false): void {
    const { start } = getLineBounds(this.text, this.cursor);
    this.updateCursor(start, extendSelection);
  }

  moveLineEnd(extendSelection = false): void {
    const { end } = getLineBounds(this.text, this.cursor);
    this.updateCursor(end, extendSelection);
  }

  moveUp(extendSelection = false): void {
    const { start } = getLineBounds(this.text, this.cursor);
    if (start === 0) return;
    const col = this.cursor - start;
    const prevEnd = start - 1;
    const prevStart = getLineBounds(this.text, prevEnd).start;
    const target = Math.min(prevStart + col, prevEnd);
    this.updateCursor(target, extendSelection);
  }

  moveDown(extendSelection = false): void {
    const { start, end } = getLineBounds(this.text, this.cursor);
    if (end >= this.text.length) return;
    const col = this.cursor - start;
    const nextStart = end + 1;
    const nextEnd = getLineBounds(this.text, nextStart).end;
    const target = Math.min(nextStart + col, nextEnd);
    this.updateCursor(target, extendSelection);
  }

  moveWordForward(extendSelection = false): void {
    const len = this.text.length;
    let pos = this.cursor;
    if (pos < len) {
      if (isWordChar(this.text[pos]!)) {
        while (pos < len && isWordChar(this.text[pos]!)) pos++;
      } else if (!/\s/.test(this.text[pos]!)) {
        while (pos < len && !isWordChar(this.text[pos]!) && !/\s/.test(this.text[pos]!)) {
          pos++;
        }
      }
      while (pos < len && /\s/.test(this.text[pos]!)) pos++;
    }
    this.updateCursor(pos, extendSelection);
  }

  moveWordBackward(extendSelection = false): void {
    let pos = this.cursor;
    while (pos > 0 && /\s/.test(this.text[pos - 1]!)) pos--;
    if (pos > 0) {
      if (isWordChar(this.text[pos - 1]!)) {
        while (pos > 0 && isWordChar(this.text[pos - 1]!)) pos--;
      } else {
        while (pos > 0 && !isWordChar(this.text[pos - 1]!) && !/\s/.test(this.text[pos - 1]!)) {
          pos--;
        }
      }
    }
    this.updateCursor(pos, extendSelection);
  }

  // --- 5. Text Selection ---

  startSelection(): void {
    if (this.selectionAnchor === null) {
      this.selectionAnchor = this.cursor;
    }
  }

  clearSelection(): void {
    this.selectionAnchor = null;
  }

  getSelectedText(): string {
    const sel = this.getSelection();
    if (!sel) return "";
    return this.text.slice(sel.start, sel.end);
  }

  selectAll(): void {
    this.selectionAnchor = 0;
    this.cursor = this.text.length;
  }

  // --- 6. Clipboard Paste ---

  paste(raw: string): string {
    const sanitized = sanitizeClipboardPaste(raw);
    if (sanitized.length > 0) {
      this.insertText(sanitized);
    }
    return sanitized;
  }

  // --- 7. Vim Mode ---

  get vimMode(): VimMode {
    return this._vimMode;
  }

  setVimMode(mode: VimMode): void {
    this._vimMode = mode;
    this.vimPendingKey = null;
    if (mode === "visual") {
      this.startSelection();
    } else {
      this.clearSelection();
    }
  }

  toggleVim(): VimMode {
    if (this._vimMode === "off") {
      this.setVimMode("normal");
    } else {
      this.setVimMode("off");
    }
    return this._vimMode;
  }

  private getCurrentLineWithNewline(): { start: number; end: number; lineText: string } {
    const { start, end } = getLineBounds(this.text, this.cursor);
    const hasTrailingNewline = end < this.text.length && this.text[end] === "\n";
    const deleteEnd = hasTrailingNewline ? end + 1 : end;
    const rawLine = this.text.slice(start, end);
    return {
      start,
      end: deleteEnd,
      lineText: `${rawLine}\n`,
    };
  }

  handleVimKey(key: string, ctrl = false): boolean {
    if (this._vimMode === "off") return false;

    if (key === "Escape") {
      this.setVimMode("normal");
      return true;
    }

    if (this._vimMode === "insert") {
      return false;
    }

    if (ctrl && key === "r") {
      this.vimPendingKey = null;
      this.redo();
      return true;
    }

    // Pending operator chords: dd, yy
    if (this.vimPendingKey === "d") {
      this.vimPendingKey = null;
      if (key === "d") {
        const line = this.getCurrentLineWithNewline();
        this.vimRegister = line.lineText;
        this.pushUndo();
        let deleteStart = line.start;
        let deleteEnd = line.end;
        // If deleting the final line without a trailing newline, also drop the
        // preceding newline so no phantom blank line remains.
        if (deleteEnd === this.text.length && deleteStart > 0 && this.text[deleteStart - 1] === "\n") {
          deleteStart -= 1;
        }
        this.deleteRange(deleteStart, deleteEnd);
        return true;
      }
      return false;
    }

    if (this.vimPendingKey === "y") {
      this.vimPendingKey = null;
      if (key === "y") {
        this.vimRegister = this.getCurrentLineWithNewline().lineText;
        return true;
      }
      return false;
    }

    const inVisual = this._vimMode === "visual";

    switch (key) {
      case "i":
        this.setVimMode("insert");
        return true;
      case "a":
        if (this.cursor < this.text.length && this.text[this.cursor] !== "\n") {
          this.cursor += 1;
        }
        this.setVimMode("insert");
        return true;
      case "o":
        this.setVimMode("normal");
        this.moveLineEnd();
        this.insertNewline();
        this._vimMode = "insert";
        return true;
      case "v":
        this.setVimMode(inVisual ? "normal" : "visual");
        return true;
      case "h":
        this.moveLeft(inVisual);
        return true;
      case "l":
        this.moveRight(inVisual);
        return true;
      case "j":
        this.moveDown(inVisual);
        return true;
      case "k":
        this.moveUp(inVisual);
        return true;
      case "w":
        this.moveWordForward(inVisual);
        return true;
      case "b":
        this.moveWordBackward(inVisual);
        return true;
      case "0":
        this.moveLineStart(inVisual);
        return true;
      case "$":
        this.moveLineEnd(inVisual);
        return true;
      case "x": {
        const sel = this.getSelection();
        if (sel) {
          this.pushUndo();
          this.vimRegister = this.deleteRange(sel.start, sel.end);
          if (inVisual) this.setVimMode("normal");
        } else if (this.cursor < this.text.length) {
          this.pushUndo();
          this.vimRegister = this.deleteRange(this.cursor, this.cursor + 1);
        }
        return true;
      }
      case "d":
        if (inVisual) {
          const sel = this.getSelection();
          if (sel) {
            this.pushUndo();
            this.vimRegister = this.deleteRange(sel.start, sel.end);
          }
          this.setVimMode("normal");
          return true;
        }
        this.vimPendingKey = "d";
        return true;
      case "y":
        if (inVisual) {
          this.vimRegister = this.getSelectedText();
          this.setVimMode("normal");
          return true;
        }
        this.vimPendingKey = "y";
        return true;
      case "p": {
        if (this.vimRegister.length === 0) return true;
        this.pushUndo();
        if (this.vimRegister.endsWith("\n")) {
          const { end } = getLineBounds(this.text, this.cursor);
          const lineContent = this.vimRegister.slice(0, -1);
          if (this.text.length === 0) {
            this.text = lineContent;
            this.cursor = 0;
          } else {
            this.text = `${this.text.slice(0, end)}\n${lineContent}${this.text.slice(end)}`;
            this.cursor = end + 1;
          }
        } else {
          const insertPos = Math.min(this.cursor + 1, this.text.length);
          this.text =
            this.text.slice(0, insertPos) + this.vimRegister + this.text.slice(insertPos);
          this.cursor = insertPos + this.vimRegister.length - 1;
        }
        this.selectionAnchor = null;
        return true;
      }
      case "u":
        this.undo();
        return true;
      default:
        return false;
    }
  }

  // --- 8. Undo & Redo (bounded stack of 100 snapshots) ---

  undo(): boolean {
    const prev = this.undoStack.pop();
    if (!prev) return false;
    this.redoStack.push(this.snapshot());
    if (this.redoStack.length > MAX_UNDO_STACK) {
      this.redoStack.shift();
    }
    this.applySnapshot(prev);
    return true;
  }

  redo(): boolean {
    const next = this.redoStack.pop();
    if (!next) return false;
    this.undoStack.push(this.snapshot());
    if (this.undoStack.length > MAX_UNDO_STACK) {
      this.undoStack.shift();
    }
    this.applySnapshot(next);
    return true;
  }

  // --- 9. External Editor ---

  openExternalEditor(spawnSyncFn?: typeof Bun.spawnSync): {
    ok: boolean;
    text: string;
    error?: string;
  } {
    const result = launchExternalEditor(this.text, spawnSyncFn);
    if (result.ok && result.text !== this.text) {
      this.setText(result.text);
    }
    return result;
  }

  // --- 10. Draft Preservation ---

  saveDraft(contextKey: string): void {
    if (this.drafts.has(contextKey)) {
      this.drafts.delete(contextKey);
    }
    this.drafts.set(contextKey, this.snapshot());
    if (this.drafts.size > MAX_DRAFTS) {
      const oldestKey = this.drafts.keys().next().value;
      if (oldestKey !== undefined) {
        this.drafts.delete(oldestKey);
      }
    }
  }

  restoreDraft(contextKey: string): boolean {
    const snap = this.drafts.get(contextKey);
    if (!snap) return false;
    this.applySnapshot(snap);
    this.historyIndex = -1;
    return true;
  }

  // --- 11. Prompt Stashing ---

  get stashCount(): number {
    return this.stashes.length;
  }

  stashPush(): StashEntry | null {
    if (this.text.length === 0) return null;
    this.stashSeq += 1;
    const entry: StashEntry = {
      id: `stash-${this.stashSeq}`,
      text: this.text,
      createdAt: new Date().toISOString(),
    };
    this.stashes.push(entry);
    if (this.stashes.length > MAX_STASHES) {
      this.stashes.shift();
    }
    this.clear();
    return entry;
  }

  stashPop(): StashEntry | null {
    const entry = this.stashes.pop();
    if (!entry) return null;
    this.setText(entry.text);
    return entry;
  }

  getStashes(): StashEntry[] {
    return [...this.stashes];
  }
}
