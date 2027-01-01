export type DiffScope = "all" | "unstaged" | "staged" | "last_turn";

export type DiffFilterTab = "all" | "unstaged" | "staged" | "unreviewed" | "last_turn";

export type DiffViewMode = "unified" | "split";

export type DiffFileStatus = "M" | "A" | "D" | "R" | "?";

export type DiffLineKind = "context" | "add" | "del" | "meta";

export type SyntaxTint = "comment" | "string" | "keyword" | "plain";

export interface DiffHunkLine {
  kind: DiffLineKind;
  old_line: number | null;
  new_line: number | null;
  text: string;
}

export interface DiffHunk {
  header: string;
  old_start: number;
  old_count: number;
  new_start: number;
  new_count: number;
  lines: DiffHunkLine[];
}

export interface DiffFileEntry {
  path: string;
  status: DiffFileStatus;
  staged: boolean;
  unstaged: boolean;
  additions: number;
  deletions: number;
  binary?: boolean;
  hunks: DiffHunk[];
}

export interface GitDiffSnapshot {
  branch: string | null;
  base_branch?: string | null;
  scope: DiffScope;
  total_files: number;
  total_additions: number;
  total_deletions: number;
  files: DiffFileEntry[];
  generated_at: string;
}

export interface GitRevertFileResponse {
  path: string;
  reverted: boolean;
  message: string;
}

export interface SplitDiffRow {
  left: DiffHunkLine | null;
  right: DiffHunkLine | null;
}

export interface WordDiffSpan {
  text: string;
  changed: boolean;
}

export interface DiffChangeSummary {
  created: number;
  modified: number;
  removed: number;
  untracked: number;
  reviewedCount: number;
  totalFiles: number;
  totalAdditions: number;
  totalDeletions: number;
}

const COMMENT_PREFIX_RE = /^(?:\/\/|#|\/\*|\*\/|\*(?:\s|$)|--|<!--)/;
const KEYWORD_PREFIX_RE =
  /^(?:export|import|from|const|let|var|function|class|interface|type|enum|return|if|else|elif|for|while|switch|case|default|break|continue|try|catch|finally|except|raise|throw|async|await|def|with|as|pass|yield|lambda|struct|impl|fn|pub|use|mod|match|SELECT|INSERT|UPDATE|DELETE|FROM|WHERE)\b/;
const STRING_LITERAL_RE = /(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)/;

/**
 * Pairs consecutive `del` and `add` runs side-by-side for split diff rendering.
 * Context and meta lines appear on both sides.
 */
export function buildSplitRows(hunk: DiffHunk): SplitDiffRow[] {
  const rows: SplitDiffRow[] = [];
  const lines = hunk.lines;
  let i = 0;

  while (i < lines.length) {
    const line = lines[i]!;
    if (line.kind === "context" || line.kind === "meta") {
      rows.push({ left: line, right: line });
      i += 1;
      continue;
    }

    const dels: DiffHunkLine[] = [];
    const adds: DiffHunkLine[] = [];

    while (i < lines.length && lines[i]!.kind === "del") {
      dels.push(lines[i]!);
      i += 1;
    }
    while (i < lines.length && lines[i]!.kind === "add") {
      adds.push(lines[i]!);
      i += 1;
    }

    const pairCount = Math.max(dels.length, adds.length);
    for (let j = 0; j < pairCount; j += 1) {
      rows.push({
        left: dels[j] ?? null,
        right: adds[j] ?? null,
      });
    }
  }

  return rows;
}

/**
 * Computes intra-line word/character spans for paired deleted and added lines.
 * Uses fast common-prefix + common-suffix trimming so modified regions stand out cleanly.
 */
export function computeWordDiffSpans(
  oldText: string,
  newText: string,
): { oldSpans: WordDiffSpan[]; newSpans: WordDiffSpan[] } {
  if (oldText === newText) {
    return {
      oldSpans: oldText ? [{ text: oldText, changed: false }] : [],
      newSpans: newText ? [{ text: newText, changed: false }] : [],
    };
  }

  let prefixLen = 0;
  const maxPrefix = Math.min(oldText.length, newText.length);
  while (prefixLen < maxPrefix && oldText[prefixLen] === newText[prefixLen]) {
    prefixLen += 1;
  }

  let suffixLen = 0;
  const maxSuffix = Math.min(oldText.length - prefixLen, newText.length - prefixLen);
  while (
    suffixLen < maxSuffix &&
    oldText[oldText.length - 1 - suffixLen] === newText[newText.length - 1 - suffixLen]
  ) {
    suffixLen += 1;
  }

  const buildSpans = (text: string): WordDiffSpan[] => {
    const spans: WordDiffSpan[] = [];
    const prefix = text.slice(0, prefixLen);
    const middle = text.slice(prefixLen, text.length - suffixLen);
    const suffix = suffixLen > 0 ? text.slice(text.length - suffixLen) : "";
    if (prefix) spans.push({ text: prefix, changed: false });
    if (middle) spans.push({ text: middle, changed: true });
    if (suffix) spans.push({ text: suffix, changed: false });
    return spans;
  };

  return {
    oldSpans: buildSpans(oldText),
    newSpans: buildSpans(newText),
  };
}

/**
 * Returns a compact staged/unstaged badge: "SU" (both), "S" (staged), "U" (unstaged), or "".
 */
export function formatStageBadge(file: DiffFileEntry): "SU" | "S" | "U" | "" {
  if (file.staged && file.unstaged) return "SU";
  if (file.staged) return "S";
  if (file.unstaged || file.status === "?") return "U";
  return "";
}

/**
 * Computes the vertical row offset of each hunk header within the diff scrollbox.
 */
export function computeHunkLineOffsets(hunks: DiffHunk[], viewMode: DiffViewMode): number[] {
  const offsets: number[] = [];
  let row = 0;
  for (const hunk of hunks) {
    offsets.push(row);
    const bodyRows = viewMode === "split" ? buildSplitRows(hunk).length : hunk.lines.length;
    row += 1 + bodyRows; // 1 header row + body rows
  }
  return offsets;
}

/**
 * Lightweight syntax classification for readable diff line tinting.
 */
export function classifySyntaxTint(lineText: string): SyntaxTint {
  const trimmed = lineText.trimStart();
  if (!trimmed) {
    return "plain";
  }
  if (COMMENT_PREFIX_RE.test(trimmed)) {
    return "comment";
  }
  if (KEYWORD_PREFIX_RE.test(trimmed)) {
    return "keyword";
  }
  if (STRING_LITERAL_RE.test(trimmed)) {
    return "string";
  }
  return "plain";
}

/**
 * Makes spaces and tabs visible when `showWhitespace` is enabled.
 */
export function formatVisibleWhitespace(text: string, showWhitespace: boolean): string {
  if (!showWhitespace) {
    return text;
  }
  return text.replace(/\t/g, "→ ").replace(/ /g, "·");
}

/**
 * Filters diff file entries by active review tab and query.
 * Supports structured tokens: `ext:<extension>` (e.g. `ext:ts`), `status:<M|A|D|R|?>`,
 * plus case-insensitive path substrings.
 */
export function filterDiffFiles(
  files: DiffFileEntry[],
  tab: DiffFilterTab,
  reviewedPaths: ReadonlySet<string>,
  query: string,
): DiffFileEntry[] {
  const rawTokens = query
    .trim()
    .split(/\s+/)
    .filter((token) => token.length > 0);

  return files.filter((file) => {
    if (tab === "unstaged" && !file.unstaged && file.status !== "?") {
      return false;
    }
    if (tab === "staged" && !file.staged) {
      return false;
    }
    if (tab === "unreviewed" && reviewedPaths.has(file.path)) {
      return false;
    }

    const lowerPath = file.path.toLowerCase();
    for (const token of rawTokens) {
      const lowerToken = token.toLowerCase();
      if (lowerToken.startsWith("ext:")) {
        const ext = lowerToken.slice(4).replace(/^\./, "");
        if (ext && !lowerPath.endsWith(`.${ext}`)) {
          return false;
        }
        continue;
      }
      if (lowerToken.startsWith("status:")) {
        const statusFilter = token.slice(7).toUpperCase();
        if (statusFilter && file.status.toUpperCase() !== statusFilter) {
          return false;
        }
        continue;
      }
      if (!lowerPath.includes(lowerToken)) {
        return false;
      }
    }
    return true;
  });
}

/**
 * Summarizes file statuses, review progress, and total line deltas.
 */
export function summarizeDiffChanges(
  files: DiffFileEntry[],
  reviewedPaths: ReadonlySet<string>,
): DiffChangeSummary {
  let created = 0;
  let modified = 0;
  let removed = 0;
  let untracked = 0;
  let reviewedCount = 0;
  let totalAdditions = 0;
  let totalDeletions = 0;

  for (const file of files) {
    if (file.status === "?") {
      untracked += 1;
    } else if (file.status === "A") {
      created += 1;
    } else if (file.status === "D") {
      removed += 1;
    } else {
      modified += 1;
    }

    if (reviewedPaths.has(file.path)) {
      reviewedCount += 1;
    }
    totalAdditions += file.additions;
    totalDeletions += file.deletions;
  }

  return {
    created,
    modified,
    removed,
    untracked,
    reviewedCount,
    totalFiles: files.length,
    totalAdditions,
    totalDeletions,
  };
}

/**
 * Formats a hunk back into unified diff text for clipboard copy actions.
 */
export function formatHunkForCopy(hunk: DiffHunk): string {
  const lines = [hunk.header];
  for (const line of hunk.lines) {
    if (line.kind === "meta") {
      lines.push(line.text);
      continue;
    }
    const prefix = line.kind === "add" ? "+" : line.kind === "del" ? "-" : " ";
    lines.push(`${prefix}${line.text}`);
  }
  return lines.join("\n");
}
