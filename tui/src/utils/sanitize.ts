import { stringDisplayWidth, truncateByWidth } from "./unicode";

// Matches ANSI CSI sequences (e.g. colors, cursor movement), OSC sequences
// (BEL or ST terminated), and remaining 2-byte ESC sequences.
const ANSI_CSI_RE = /\x1b\[[0-9;?]*[ -/]*[@-~]/g;
const ANSI_OSC_RE = /\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g;
const ANSI_ESC_RE = /\x1b[@-Z\\-_]/g;
// Matches C0 controls except \t (\x09) and \n (\x0a), plus DEL and C1 controls.
const CONTROL_CHARS_RE = /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]/g;
const FAST_CONTROL_CHECK_RE = /[\x1b\r\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]/;

/**
 * Strips ANSI CSI/OSC/ESC sequences, normalizes `\r\n`/`\r` to `\n`, and removes
 * C0/DEL/C1 control characters while preserving `\n` and `\t`.
 */
export function stripTerminalControls(text: string): string {
  if (!text || !FAST_CONTROL_CHECK_RE.test(text)) {
    return text;
  }
  return text
    .replace(ANSI_OSC_RE, "")
    .replace(ANSI_CSI_RE, "")
    .replace(ANSI_ESC_RE, "")
    .replace(/\r\n/g, "\n")
    .replace(/\r/g, "\n")
    .replace(CONTROL_CHARS_RE, "");
}

/**
 * Strips terminal control sequences and collapses all whitespace/newlines into
 * single spaces, trimmed.
 */
export function stripSingleLineControls(text: string): string {
  return stripTerminalControls(text).replace(/\s+/g, " ").trim();
}

/**
 * Truncates text to at most `maxLen` terminal display columns with `"…"`,
 * preserving surrogate pairs and accounting for wide CJK/emoji characters.
 */
export function truncateText(text: string, maxLen: number): string {
  return truncateByWidth(text, maxLen, "…");
}

/**
 * Truncates multi-line command/tool output by terminal display width so
 * wide CJK/emoji characters do not overflow fixed-width panes.
 */
export function truncateOutput(text: string, limit = 8_000): string {
  const totalWidth = stringDisplayWidth(text);
  if (totalWidth <= limit && text.length <= limit) return text;
  const truncated = truncateByWidth(text, limit, "");
  const omittedChars = Math.max(0, text.length - truncated.length);
  return `${truncated}\n... [truncated ${omittedChars} chars]`;
}

/**
 * Collapses text into a single sanitized line, truncating with `"…"` if its
 * terminal display width exceeds `maxLen`.
 */
export function collapseToSingleLine(text: string, maxLen = 72): string {
  const clean = stripSingleLineControls(text);
  return truncateByWidth(clean, maxLen, "…");
}

/**
 * Masks a secret string for safe terminal display.
 */
export function maskSecret(value: string): string {
  return value.length === 0 ? "" : "•".repeat(Math.min(Math.max(value.length, 4), 16));
}
