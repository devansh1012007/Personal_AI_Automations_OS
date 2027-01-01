import { stripTerminalControls } from "./sanitize";
import { padToWidth, stringDisplayWidth, truncateByWidth } from "./unicode";

export type MarkdownBlockNode =
  | { type: "heading"; level: 1 | 2 | 3 | 4 | 5 | 6; text: string }
  | { type: "code"; language: string; lines: string[]; unclosed?: boolean }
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

export interface CodeTokenSpan {
  text: string;
  tint: CodeTokenTint;
}

export interface InlineLinkSegment {
  type: "text" | "link";
  text: string;
  url?: string;
}

const HEADING_RE = /^(#{1,6})\s+(.*)$/;
const FENCE_OPEN_RE = /^(`{3,}|~{3,})([\w.+#-]*)\s*$/;
const UNORDERED_LIST_RE = /^[-*+]\s+(.*)$/;
const ORDERED_LIST_RE = /^\d+\.\s+(.*)$/;
const BLOCKQUOTE_RE = /^>\s?(.*)$/;
const TABLE_SEPARATOR_RE = /^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?$/;
const INLINE_LINK_RE = /\[([^\]]+)\]\((https?:\/\/[^\s)]+|mailto:[^\s)]+)\)/g;

const KEYWORD_SET = new Set([
  "import", "export", "from", "const", "let", "var", "function", "class",
  "interface", "type", "return", "if", "else", "for", "while", "switch",
  "case", "try", "catch", "finally", "async", "await", "def", "elif",
  "except", "with", "as", "lambda", "pass", "raise", "fn", "pub", "struct",
  "enum", "impl", "match", "use", "mod", "func", "package", "select",
  "insert", "update", "delete", "create", "where", "true", "false", "null",
  "undefined", "None", "True", "False", "new", "throw", "yield",
]);

const KEYWORD_LINE_RE =
  /^(?:import|export|from|const|let|var|function|class|interface|type|return|if|else|for|while|switch|case|try|catch|finally|async|await|def|elif|except|with|as|lambda|pass|raise|fn|pub|struct|enum|impl|match|use|mod|func|package|select|insert|update|delete|create|where)\b/;
const NUMBER_LINE_RE = /^(?:[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?:[,;])?)$/;
const HASH_COMMENT_LANGS = new Set([
  "py", "python", "sh", "bash", "zsh", "shell", "yaml", "yml", "toml",
  "rb", "ruby", "r", "pl", "perl", "env", "conf", "ini",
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
 * Supports H1-H6, ``` and ~~~ code fences (with streaming unclosed detection),
 * lists, blockquotes, tables, and paragraphs.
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

    // Fenced code block (``` or ~~~)
    const fenceMatch = FENCE_OPEN_RE.exec(trimmed);
    if (fenceMatch) {
      const fenceToken = fenceMatch[1] ?? "```";
      const fenceChar = fenceToken[0] ?? "`";
      const fenceLen = fenceToken.length;
      const language = fenceMatch[2] ?? "";
      const codeLines: string[] = [];
      let closed = false;
      i += 1;
      while (i < lines.length) {
        const nextLine = lines[i] ?? "";
        const nextTrim = nextLine.trim();
        if (
          nextTrim.length >= fenceLen &&
          nextTrim.split("").every((ch) => ch === fenceChar)
        ) {
          closed = true;
          i += 1;
          break;
        }
        codeLines.push(nextLine);
        i += 1;
      }
      blocks.push({
        type: "code",
        language,
        lines: codeLines,
        ...(closed ? {} : { unclosed: true }),
      });
      continue;
    }

    // Heading (# through ######)
    const headingMatch = HEADING_RE.exec(trimmed);
    if (headingMatch) {
      const hashes = Math.min(Math.max(headingMatch[1]?.length ?? 1, 1), 6) as
        | 1
        | 2
        | 3
        | 4
        | 5
        | 6;
      blocks.push({
        type: "heading",
        level: hashes,
        text: (headingMatch[2] ?? "").trim(),
      });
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
        FENCE_OPEN_RE.test(pTrim) ||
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
 * Parses inline markdown links `[label](url)` into segments.
 */
export function parseInlineLinks(text: string): InlineLinkSegment[] {
  const segments: InlineLinkSegment[] = [];
  let lastIndex = 0;
  INLINE_LINK_RE.lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = INLINE_LINK_RE.exec(text)) !== null) {
    if (match.index > lastIndex) {
      segments.push({ type: "text", text: text.slice(lastIndex, match.index) });
    }
    segments.push({
      type: "link",
      text: match[1] ?? "",
      url: match[2] ?? "",
    });
    lastIndex = match.index + match[0].length;
  }
  if (lastIndex < text.length) {
    segments.push({ type: "text", text: text.slice(lastIndex) });
  }
  return segments.length > 0 ? segments : [{ type: "text", text }];
}

/**
 * Formats a Markdown table into terminal-aligned lines using Unicode display
 * widths and `│` / `─` separators, using O(C log C) proportional shrinking.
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
    const total = widths.reduce((sum, w) => sum + w, 0);
    if (total > allowedContent) {
      // Water-filling in O(C log C): shrink widest columns proportionally
      const excess = total - allowedContent;
      const order = widths
        .map((w, idx) => ({ w, idx }))
        .sort((a, b) => b.w - a.w);
      let remaining = excess;
      for (let i = 0; i < order.length && remaining > 0; i += 1) {
        const nextLevel = i + 1 < order.length ? order[i + 1]!.w : 1;
        const count = i + 1;
        const delta = Math.max(0, order[i]!.w - Math.max(1, nextLevel));
        const maxDrop = delta * count;
        if (maxDrop >= remaining) {
          const perCol = Math.floor(remaining / count);
          const extra = remaining % count;
          for (let j = 0; j < count; j += 1) {
            const targetIdx = order[j]!.idx;
            widths[targetIdx] = Math.max(
              1,
              (widths[targetIdx] ?? 1) - perCol - (j < extra ? 1 : 0),
            );
          }
          remaining = 0;
        } else {
          for (let j = 0; j < count; j += 1) {
            const targetIdx = order[j]!.idx;
            widths[targetIdx] = Math.max(1, (widths[targetIdx] ?? 1) - delta);
          }
          remaining -= maxDrop;
        }
      }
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

/**
 * Tokenizes a code line into inline syntax-highlighted spans (comments, strings,
 * numbers, keywords, plain text).
 */
export function tokenizeCodeLine(
  line: string,
  language: string,
): CodeTokenSpan[] {
  if (!line) return [{ text: " ", tint: "plain" }];
  const lang = language.trim().toLowerCase();
  const isHashComment = lang === "" || HASH_COMMENT_LANGS.has(lang);
  const isDashComment = DASH_COMMENT_LANGS.has(lang);

  const spans: CodeTokenSpan[] = [];
  let i = 0;
  let plainBuf = "";

  const flushPlain = () => {
    if (plainBuf.length > 0) {
      spans.push({ text: plainBuf, tint: "plain" });
      plainBuf = "";
    }
  };

  while (i < line.length) {
    const ch = line[i]!;
    const next = line[i + 1] ?? "";

    // Line comments
    if (
      (ch === "/" && next === "/") ||
      (ch === "#" && isHashComment) ||
      (ch === "-" && next === "-" && isDashComment)
    ) {
      flushPlain();
      spans.push({ text: line.slice(i), tint: "comment" });
      break;
    }

    // String literals
    if (ch === '"' || ch === "'" || ch === "`") {
      flushPlain();
      const quote = ch;
      let j = i + 1;
      while (j < line.length) {
        if (line[j] === "\\" && j + 1 < line.length) {
          j += 2;
          continue;
        }
        if (line[j] === quote) {
          j += 1;
          break;
        }
        j += 1;
      }
      spans.push({ text: line.slice(i, j), tint: "string" });
      i = j;
      continue;
    }

    // Numbers
    if (/[0-9]/.test(ch) && (i === 0 || !/[A-Za-z0-9_]/.test(line[i - 1]!))) {
      let j = i;
      while (j < line.length && /[0-9._xXa-fA-FeE]/.test(line[j]!)) {
        j += 1;
      }
      flushPlain();
      spans.push({ text: line.slice(i, j), tint: "number" });
      i = j;
      continue;
    }

    // Identifiers / keywords
    if (/[A-Za-z_]/.test(ch)) {
      let j = i;
      while (j < line.length && /[A-Za-z0-9_]/.test(line[j]!)) {
        j += 1;
      }
      const word = line.slice(i, j);
      if (KEYWORD_SET.has(word)) {
        flushPlain();
        spans.push({ text: word, tint: "keyword" });
      } else {
        plainBuf += word;
      }
      i = j;
      continue;
    }

    plainBuf += ch;
    i += 1;
  }

  flushPlain();
  return spans.length > 0 ? spans : [{ text: " ", tint: "plain" }];
}
