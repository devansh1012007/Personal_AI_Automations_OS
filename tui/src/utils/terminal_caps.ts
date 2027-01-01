import { stripSingleLineControls } from "./sanitize";

export type TerminalColorDepth = "none" | "16" | "256" | "truecolor";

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
}

// Disables mouse tracking (1000/1002/1003/1006), bracketed paste (2004),
// exits alternate screen (1049), restores cursor visibility (25h), and resets SGR (0m).
export const TERMINAL_RESTORE_SEQUENCE =
  "\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1006l\x1b[?2004l\x1b[?1049l\x1b[?25h\x1b[0m";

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

export function detectTerminalCapabilities(
  env: Record<string, string | undefined> = process.env,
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

  return {
    noColor,
    dumbTerminal,
    reducedMotion,
    screenReaderMode,
    supportsOsc8,
    supportsUnicode,
    colorDepth,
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
