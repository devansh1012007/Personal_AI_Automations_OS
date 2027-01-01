export type TriggerKind = "slash" | "file" | "shell" | "skill" | "note" | "none";

export interface ActiveTrigger {
  kind: TriggerKind;
  query: string;
  startIndex: number;
  endIndex: number;
  rawPrefix: string;
}

const WHITESPACE_RE = /\s/;
const FILE_LINE_RANGE_RE = /^(.*?)(:L?\d+(?:-\d+)?)$/i;

/**
 * Splits an `@file` query into its base path query and optional `:L1-L2` / `:10-20` suffix.
 */
export function parseFileLineRange(query: string): {
  pathQuery: string;
  lineRange: string;
} {
  const match = FILE_LINE_RANGE_RE.exec(query);
  if (!match) {
    return { pathQuery: query, lineRange: "" };
  }
  return {
    pathQuery: match[1] ?? "",
    lineRange: match[2] ?? "",
  };
}

const NONE_TRIGGER = (cursor: number): ActiveTrigger => ({
  kind: "none",
  query: "",
  startIndex: cursor,
  endIndex: cursor,
  rawPrefix: "",
});

/**
 * Detects an active composer trigger at the given cursor offset.
 * Shell (`!`) applies to the whole line when present at index 0.
 * Slash (`/`) applies when it starts the first non-whitespace token.
 * File (`@`), skill (`$`), and note (`#`) apply at any token start.
 */
export function detectTrigger(text: string, cursor: number): ActiveTrigger {
  const clampedCursor = Math.max(0, Math.min(cursor, text.length));

  const trimmedStart = text.trimStart();
  if (trimmedStart.startsWith("!")) {
    const bangIndex = text.length - trimmedStart.length;
    return {
      kind: "shell",
      query: text.slice(bangIndex + 1),
      startIndex: bangIndex,
      endIndex: text.length,
      rawPrefix: "!",
    };
  }

  let startIndex = clampedCursor;
  while (startIndex > 0 && !WHITESPACE_RE.test(text[startIndex - 1]!)) {
    startIndex--;
  }

  let endIndex = clampedCursor;
  while (endIndex < text.length && !WHITESPACE_RE.test(text[endIndex]!)) {
    endIndex++;
  }

  if (clampedCursor <= startIndex || startIndex >= text.length) {
    return NONE_TRIGGER(clampedCursor);
  }

  const prefix = text[startIndex]!;
  const query = text.slice(startIndex + 1, clampedCursor);

  if (prefix === "/") {
    // Slash commands are only active for the first token in the composer.
    if (text.slice(0, startIndex).trim().length === 0) {
      return {
        kind: "slash",
        query,
        startIndex,
        endIndex,
        rawPrefix: "/",
      };
    }
    return NONE_TRIGGER(clampedCursor);
  }

  if (prefix === "@") {
    return {
      kind: "file",
      query,
      startIndex,
      endIndex,
      rawPrefix: "@",
    };
  }

  if (prefix === "$") {
    return {
      kind: "skill",
      query,
      startIndex,
      endIndex,
      rawPrefix: "$",
    };
  }

  if (prefix === "#") {
    return {
      kind: "note",
      query,
      startIndex,
      endIndex,
      rawPrefix: "#",
    };
  }

  return NONE_TRIGGER(clampedCursor);
}

/**
 * Replaces the active trigger span with `replacement` (preserving the trigger
 * prefix when omitted) and positions the cursor immediately after the insertion.
 */
export function applyTriggerCompletion(
  text: string,
  trigger: ActiveTrigger,
  replacement: string,
): { text: string; cursor: number } {
  if (trigger.kind === "none") {
    return { text, cursor: trigger.endIndex };
  }

  const start = Math.max(0, Math.min(trigger.startIndex, text.length));
  const end = Math.max(start, Math.min(trigger.endIndex, text.length));
  const before = text.slice(0, start);
  const after = text.slice(end);

  const prefixed =
    trigger.rawPrefix && !replacement.startsWith(trigger.rawPrefix)
      ? `${trigger.rawPrefix}${replacement}`
      : replacement;

  const alreadyHasTrailingSpace = /\s$/.test(prefixed);
  const nextIsWhitespace = after.length > 0 && WHITESPACE_RE.test(after[0]!);
  const suffix = alreadyHasTrailingSpace || nextIsWhitespace ? "" : " ";

  const inserted = `${prefixed}${suffix}`;
  return {
    text: `${before}${inserted}${after}`,
    cursor: before.length + inserted.length,
  };
}
