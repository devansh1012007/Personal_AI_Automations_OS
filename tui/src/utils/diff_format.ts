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
 * Filters diff file entries by active review tab and case-insensitive path query.
 */
export function filterDiffFiles(
  files: DiffFileEntry[],
  tab: DiffFilterTab,
  reviewedPaths: ReadonlySet<string>,
  query: string,
): DiffFileEntry[] {
  const needle = query.trim().toLowerCase();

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
    if (needle.length > 0 && !file.path.toLowerCase().includes(needle)) {
      return false;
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
