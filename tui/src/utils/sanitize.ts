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
 * Collapses text into a single sanitized line, truncating with `"…"` if longer
 * than `maxLen`.
 */
export function collapseToSingleLine(text: string, maxLen = 72): string {
  const clean = stripSingleLineControls(text);
  if (clean.length <= maxLen) return clean;
  if (maxLen <= 1) return "…";
  return `${clean.slice(0, maxLen - 1)}…`;
}

/**
 * Masks a secret string for safe terminal display.
 */
export function maskSecret(value: string): string {
  return value.length === 0 ? "" : "•".repeat(Math.min(Math.max(value.length, 4), 16));
}
