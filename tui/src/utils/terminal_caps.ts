import { stripSingleLineControls } from "./sanitize";

export type TerminalColorDepth = "none" | "16" | "256" | "truecolor";

export type TerminalMultiplexer = "tmux" | "zellij" | "screen" | "none";

export type PresentationMode = "fullscreen" | "scrollback" | "plain";

export type TerminalStatusIconKind =
  | "completed"
  | "running"
  | "approval"
  | "failed"
  | "idle"
  | "warning"
  | "info";

export interface TerminalCapabilities {
  noColor: boolean;
  dumbTerminal: boolean;
  reducedMotion: boolean;
  screenReaderMode: boolean;
  supportsOsc8: boolean;
  supportsUnicode: boolean;
  colorDepth: TerminalColorDepth;
  multiplexer: TerminalMultiplexer;
  isSSH: boolean;
  presentationMode: PresentationMode;
}

// Disables mouse tracking (1000/1002/1003/1006), bracketed paste (2004),
// exits alternate screen (1049), restores cursor visibility (25h),
// resets SGR attributes (0m), and resets terminal window/tab title (OSC 0).
export const TERMINAL_RESTORE_SEQUENCE =
  "\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1006l\x1b[?2004l\x1b[?1049l\x1b[?25h\x1b[0m\x1b]0;\x07";

const OSC8_TERM_PROGRAMS = new Set([
  "iTerm.app",
  "WezTerm",
  "ghostty",
  "kitty",
  "vscode",
  "Alacritty",
]);

function isTruthyFlag(value: string | undefined): boolean {
  const normalized = value?.trim().toLowerCase();
  return normalized === "1" || normalized === "true";
}

export function detectMultiplexer(
  env: Record<string, string | undefined> = process.env,
): TerminalMultiplexer {
  if (env.TMUX && env.TMUX.trim().length > 0) return "tmux";
  if (env.ZELLIJ && env.ZELLIJ.trim().length > 0) return "zellij";
  if (env.STY && env.STY.trim().length > 0) return "screen";
  return "none";
}

export function detectTerminalCapabilities(
  env: Record<string, string | undefined> = process.env,
  argv: readonly string[] = typeof process !== "undefined" ? process.argv : [],
): TerminalCapabilities {
  const term = (env.TERM ?? "").trim();
  const termLower = term.toLowerCase();
  const dumbTerminal = term === "dumb" || termLower === "dumb";
  const noColor =
    (env.NO_COLOR !== undefined && env.NO_COLOR.length > 0) || dumbTerminal;
  const reducedMotion =
    isTruthyFlag(env.PAA_REDUCED_MOTION) ||
    env.REDUCED_MOTION?.trim() === "1" ||
    dumbTerminal;
  const screenReaderMode = isTruthyFlag(env.PAA_SCREEN_READER);

  const termProgram = (env.TERM_PROGRAM ?? "").trim();
  const colorTerm = (env.COLORTERM ?? "").trim().toLowerCase();
  const hasWtSession = env.WT_SESSION !== undefined && env.WT_SESSION.length > 0;

  const supportsOsc8 =
    !dumbTerminal &&
    !noColor &&
    termProgram !== "Apple_Terminal" &&
    (OSC8_TERM_PROGRAMS.has(termProgram) ||
      hasWtSession ||
      colorTerm === "truecolor");

  const lang = (env.LANG ?? "").trim();
  const supportsUnicode = !(
    dumbTerminal ||
    env.PAA_ASCII?.trim() === "1" ||
    lang === "C" ||
    lang === "POSIX"
  );

  let colorDepth: TerminalColorDepth;
  if (noColor || dumbTerminal) {
    colorDepth = "none";
  } else if (colorTerm === "truecolor" || colorTerm === "24bit") {
    colorDepth = "truecolor";
  } else if (termLower.includes("256color")) {
    colorDepth = "256";
  } else {
    colorDepth = "16";
  }

  const multiplexer = detectMultiplexer(env);
  const isSSH = Boolean(
    (env.SSH_TTY && env.SSH_TTY.trim().length > 0) ||
      (env.SSH_CONNECTION && env.SSH_CONNECTION.trim().length > 0),
  );

  const rawMode = (env.PAA_PRESENTATION_MODE ?? "").trim().toLowerCase();
  let presentationMode: PresentationMode = "fullscreen";
  if (
    dumbTerminal ||
    rawMode === "plain" ||
    argv.includes("--plain")
  ) {
    presentationMode = "plain";
  } else if (
    rawMode === "scrollback" ||
    argv.includes("--scrollback") ||
    argv.includes("--no-alt-screen") ||
    isTruthyFlag(env.PAA_SCROLLBACK)
  ) {
    presentationMode = "scrollback";
  }

  return {
    noColor,
    dumbTerminal,
    reducedMotion,
    screenReaderMode,
    supportsOsc8,
    supportsUnicode,
    colorDepth,
    multiplexer,
    isSSH,
    presentationMode,
  };
}

const ASCII_STATUS_ICONS: Record<TerminalStatusIconKind, string> = {
  completed: "[OK]",
  running: "[..]",
  approval: "[!]",
  failed: "[X]",
  idle: "[ ]",
  warning: "[WARN]",
  info: "[i]",
};

const UNICODE_STATUS_ICONS: Record<TerminalStatusIconKind, string> = {
  completed: "✓",
  running: "●",
  approval: "⚠",
  failed: "✕",
  idle: "○",
  warning: "⚠",
  info: "ℹ",
};

export function getStatusIcon(
  status: TerminalStatusIconKind,
  asciiOnly: boolean,
): string {
  return asciiOnly ? ASCII_STATUS_ICONS[status] : UNICODE_STATUS_ICONS[status];
}

export function formatOscTitle(title: string): string {
  const safe = stripSingleLineControls(title);
  return `\x1b]0;${safe}\x07`;
}

export function setTerminalTitle(
  title: string,
  stdout: { isTTY?: boolean; write: (s: string) => void } = process.stdout,
  caps: TerminalCapabilities = detectTerminalCapabilities(),
): boolean {
  if (!stdout.isTTY || caps.dumbTerminal) {
    return false;
  }
  stdout.write(formatOscTitle(title));
  return true;
}

export function resetTerminalTitle(
  stdout: { isTTY?: boolean; write: (s: string) => void } = process.stdout,
  caps: TerminalCapabilities = detectTerminalCapabilities(),
): boolean {
  if (!stdout.isTTY || caps.dumbTerminal) {
    return false;
  }
  stdout.write("\x1b]0;\x07");
  return true;
}

export interface ClipboardCopyResult {
  ok: boolean;
  lines: number;
  message: string;
}

/**
 * Copies text to the terminal clipboard via OSC-52 and reports both accurate
 * success/failure and exact line count (Handbook §17.3).
 */
export function copyWithFeedback(
  text: string,
  stdout: { write: (chunk: string) => unknown } = process.stdout,
): ClipboardCopyResult {
  if (!text) {
    return { ok: false, lines: 0, message: "Nothing to copy" };
  }
  const lines = text.split(/\r?\n/).length;
  try {
    const encoded = Buffer.from(text, "utf8").toString("base64");
    const seq = `\x1b]52;c;${encoded}\x07`;
    if (typeof stdout?.write === "function") {
      stdout.write(seq);
      return {
        ok: true,
        lines,
        message: `Copied ${lines} ${lines === 1 ? "line" : "lines"} to clipboard`,
      };
    }
    return {
      ok: false,
      lines,
      message: "Clipboard unavailable — use terminal text selection",
    };
  } catch {
    return {
      ok: false,
      lines,
      message: "Clipboard copy failed — use terminal text selection",
    };
  }
}
