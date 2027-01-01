import { stripTerminalControls } from "./sanitize";
import { padToWidth, stringDisplayWidth, truncateByWidth } from "./unicode";

export type MarkdownBlockNode =
  | { type: "heading"; level: 1 | 2 | 3; text: string }
  | { type: "code"; language: string; lines: string[] }
  | { type: "list"; ordered: boolean; items: string[] }
  | { type: "blockquote"; lines: string[] }
  | { type: "table"; headers: string[]; rows: string[][] }
  | { type: "paragraph"; text: string };

export type CodeTokenTint =
  | "comment"
  | "keyword"
  | "string"
  | "number"
  | "plain";

const HEADING_RE = /^(#{1,6})\s+(.*)$/;
const FENCE_RE = /^```([\w.+#-]*)\s*$/;
const UNORDERED_LIST_RE = /^[-*+]\s+(.*)$/;
const ORDERED_LIST_RE = /^\d+\.\s+(.*)$/;
const BLOCKQUOTE_RE = /^>\s?(.*)$/;
const TABLE_SEPARATOR_RE = /^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?$/;

const KEYWORD_LINE_RE =
  /^(?:import|export|from|const|let|var|function|class|interface|type|return|if|else|for|while|switch|case|try|catch|finally|async|await|def|elif|except|with|as|lambda|pass|raise|fn|pub|struct|enum|impl|match|use|mod|func|package|select|insert|update|delete|create|where)\b/;
const NUMBER_LINE_RE = /^(?:[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?:[,;])?)$/;
const HASH_COMMENT_LANGS = new Set([
  "py",
  "python",
  "sh",
  "bash",
  "zsh",
  "shell",
  "yaml",
  "yml",
  "toml",
  "rb",
  "ruby",
  "r",
  "pl",
  "perl",
  "env",
  "conf",
  "ini",
]);
const DASH_COMMENT_LANGS = new Set(["sql", "lua", "hs", "haskell"]);

function splitTableRow(line: string): string[] {
  let trimmed = line.trim();
  if (trimmed.startsWith("|")) trimmed = trimmed.slice(1);
  if (trimmed.endsWith("|")) trimmed = trimmed.slice(0, -1);
  return trimmed.split("|").map((cell) => cell.trim());
}

function isTableRowCandidate(line: string): boolean {
  const trimmed = line.trim();
  return trimmed.includes("|") && splitTableRow(trimmed).length >= 2;
}

/**
 * Parses sanitized Markdown text into structured terminal block nodes.
 */
export function parseMarkdownBlocks(input: string): MarkdownBlockNode[] {
  const sanitized = stripTerminalControls(input);
  if (!sanitized) return [];

  const lines = sanitized.split("\n");
  const blocks: MarkdownBlockNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const raw = lines[i] ?? "";
    const trimmed = raw.trim();

    if (trimmed.length === 0) {
      i += 1;
      continue;
    }

    // Fenced code block
    const fenceMatch = FENCE_RE.exec(trimmed);
    if (fenceMatch) {
      const language = fenceMatch[1] ?? "";
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length) {
        const nextLine = lines[i] ?? "";
        if (nextLine.trim() === "```") {
          i += 1;
          break;
        }
        codeLines.push(nextLine);
        i += 1;
      }
      blocks.push({ type: "code", language, lines: codeLines });
      continue;
    }

    // Heading (#, ##, ###)
    const headingMatch = HEADING_RE.exec(trimmed);
    if (headingMatch) {
      const hashes = headingMatch[1]?.length ?? 1;
      const level = (hashes <= 1 ? 1 : hashes === 2 ? 2 : 3) as 1 | 2 | 3;
      blocks.push({ type: "heading", level, text: (headingMatch[2] ?? "").trim() });
      i += 1;
      continue;
    }

    // Table (header row followed by separator row)
    if (
      i + 1 < lines.length &&
      isTableRowCandidate(raw) &&
      TABLE_SEPARATOR_RE.test((lines[i + 1] ?? "").trim())
    ) {
      const headers = splitTableRow(raw);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length) {
        const rowLine = lines[i] ?? "";
        if (rowLine.trim().length === 0 || !isTableRowCandidate(rowLine)) {
          break;
        }
        rows.push(splitTableRow(rowLine));
        i += 1;
      }
      blocks.push({ type: "table", headers, rows });
      continue;
    }

    // Blockquote
    if (BLOCKQUOTE_RE.test(trimmed)) {
      const quoteLines: string[] = [];
      while (i < lines.length) {
        const qMatch = BLOCKQUOTE_RE.exec((lines[i] ?? "").trim());
        if (!qMatch) break;
        quoteLines.push(qMatch[1] ?? "");
        i += 1;
      }
      blocks.push({ type: "blockquote", lines: quoteLines });
      continue;
    }

    // Unordered list
    if (UNORDERED_LIST_RE.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length) {
        const liMatch = UNORDERED_LIST_RE.exec((lines[i] ?? "").trim());
        if (!liMatch) break;
        items.push((liMatch[1] ?? "").trim());
        i += 1;
      }
      blocks.push({ type: "list", ordered: false, items });
      continue;
    }

    // Ordered list
    if (ORDERED_LIST_RE.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length) {
        const liMatch = ORDERED_LIST_RE.exec((lines[i] ?? "").trim());
        if (!liMatch) break;
        items.push((liMatch[1] ?? "").trim());
        i += 1;
      }
      blocks.push({ type: "list", ordered: true, items });
      continue;
    }

    // Paragraph (join consecutive plain lines)
    const paraLines: string[] = [];
    while (i < lines.length) {
      const pRaw = lines[i] ?? "";
      const pTrim = pRaw.trim();
      if (
        pTrim.length === 0 ||
        FENCE_RE.test(pTrim) ||
        HEADING_RE.test(pTrim) ||
        BLOCKQUOTE_RE.test(pTrim) ||
        UNORDERED_LIST_RE.test(pTrim) ||
        ORDERED_LIST_RE.test(pTrim) ||
        (i + 1 < lines.length &&
          isTableRowCandidate(pRaw) &&
          TABLE_SEPARATOR_RE.test((lines[i + 1] ?? "").trim()))
      ) {
        break;
      }
      paraLines.push(pTrim);
      i += 1;
    }
    if (paraLines.length > 0) {
      blocks.push({ type: "paragraph", text: paraLines.join(" ") });
    } else {
      i += 1;
    }
  }

  return blocks;
}

/**
 * Formats a Markdown table into terminal-aligned lines using Unicode display
 * widths and `│` / `─` separators.
 */
export function formatAlignedTable(
  headers: string[],
  rows: string[][],
  maxWidth?: number,
): string[] {
  const colCount = Math.max(
    headers.length,
    ...rows.map((row) => row.length),
    0,
  );
  if (colCount === 0) return [];

  const widths = new Array<number>(colCount).fill(1);
  for (let c = 0; c < colCount; c += 1) {
    widths[c] = Math.max(widths[c] ?? 1, stringDisplayWidth(headers[c] ?? ""));
    for (const row of rows) {
      widths[c] = Math.max(widths[c] ?? 1, stringDisplayWidth(row[c] ?? ""));
    }
  }

  // Account for ` │ ` between columns (3 display cells per separator).
  const sepOverhead = Math.max(0, colCount - 1) * 3;
  if (maxWidth !== undefined && maxWidth > 0) {
    const allowedContent = Math.max(colCount, maxWidth - sepOverhead);
    let total = widths.reduce((sum, w) => sum + w, 0);
    while (total > allowedContent) {
      let widestIdx = 0;
      for (let c = 1; c < colCount; c += 1) {
        if ((widths[c] ?? 0) > (widths[widestIdx] ?? 0)) {
          widestIdx = c;
        }
      }
      if ((widths[widestIdx] ?? 1) <= 1) break;
      widths[widestIdx] = (widths[widestIdx] ?? 1) - 1;
      total -= 1;
    }
  }

  const formatRow = (cells: string[]): string =>
    widths
      .map((colWidth, c) =>
        padToWidth(truncateByWidth(cells[c] ?? "", colWidth), colWidth, "left"),
      )
      .join(" │ ");

  const separator = widths.map((colWidth) => "─".repeat(colWidth)).join("─┼─");

  return [formatRow(headers), separator, ...rows.map(formatRow)];
}

/**
 * Classifies a single line of fenced code into a semantic tint category for
 * lightweight terminal syntax highlighting.
 */
export function classifyCodeTokenTint(
  line: string,
  language: string,
): CodeTokenTint {
  const trimmed = line.trim();
  if (trimmed.length === 0) return "plain";

  const lang = language.trim().toLowerCase();

  if (
    trimmed.startsWith("//") ||
    trimmed.startsWith("/*") ||
    trimmed.startsWith("*") ||
    trimmed.startsWith("*/") ||
    trimmed.startsWith("<!--") ||
    (trimmed.startsWith("#") && (lang === "" || HASH_COMMENT_LANGS.has(lang))) ||
    (trimmed.startsWith("--") && DASH_COMMENT_LANGS.has(lang))
  ) {
    return "comment";
  }

  if (
    trimmed.startsWith('"') ||
    trimmed.startsWith("'") ||
    trimmed.startsWith("`")
  ) {
    return "string";
  }

  if (NUMBER_LINE_RE.test(trimmed)) {
    return "number";
  }

  if (KEYWORD_LINE_RE.test(trimmed)) {
    return "keyword";
  }

  return "plain";
}
