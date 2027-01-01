/**
 * Zero-dependency Unicode display-width utilities and OSC-8 hyperlink helper
 * for terminal cell-accurate layout (UX Engineering Handbook Section 1.4).
 *
 * Uses Intl.Segmenter grapheme clustering so ZWJ emoji sequences, skin-tone
 * modifiers, keycap sequences, regional-indicator flags, and Indic/Arabic
 * combining marks are measured and truncated without splitting clusters.
 */

const SAFE_OSC8_PROTOCOLS = ["http://", "https://", "file://"] as const;
const OSC8_UNSAFE_CTRL_RE = /[\x00-\x1f\x7f-\x9f]/;
const ANSI_STRIP_RE =
  /\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[@-Z\\-_]/g;

const EXTENDED_PICTOGRAPHIC_RE = /\p{Extended_Pictographic}/u;
const COMBINING_MARK_RE = /\p{M}/u;
const REGIONAL_INDICATOR_PAIR_RE = /^[\u{1F1E6}-\u{1F1FF}]{2}$/u;
const KEYCAP_SEQ_RE = /^[0-9#*]\uFE0F?\u20E3$/u;

const graphemeSegmenter: Intl.Segmenter | null =
  typeof Intl !== "undefined" && typeof Intl.Segmenter === "function"
    ? new Intl.Segmenter(undefined, { granularity: "grapheme" })
    : null;

function isSkinToneModifier(cp: number): boolean {
  return cp >= 0x1f3fb && cp <= 0x1f3ff;
}

/**
 * Returns the terminal column width (0, 1, or 2) for a single Unicode code point.
 *
 * - Returns `0` for control characters, combining diacritical/Indic/Arabic marks,
 *   variation selectors, skin-tone modifiers, zero-width joiners/spaces, and bidi marks.
 * - Returns `2` for East Asian Wide/Fullwidth ranges (CJK Unified Ideographs,
 *   Hangul Syllables, Hiragana/Katakana, Fullwidth Forms) and common emoji blocks.
 * - Returns `1` otherwise.
 */
export function charDisplayWidth(codePoint: number): number {
  if (!Number.isFinite(codePoint) || codePoint < 0) return 0;

  // C0/C1 control characters and DEL
  if (codePoint <= 0x1f || (codePoint >= 0x7f && codePoint <= 0x9f)) {
    return 0;
  }

  // Zero-width formatting characters, ZWSP/ZWNJ/ZWJ, bidi marks, BOM
  if (
    (codePoint >= 0x200b && codePoint <= 0x200f) ||
    (codePoint >= 0x202a && codePoint <= 0x202e) ||
    (codePoint >= 0x2060 && codePoint <= 0x206f) ||
    codePoint === 0xfeff
  ) {
    return 0;
  }

  // Skin-tone modifiers attach to the preceding emoji and add 0 columns
  if (isSkinToneModifier(codePoint)) {
    return 0;
  }

  // Combining diacritical marks & half marks + Unicode General Category M
  if (
    (codePoint >= 0x0300 && codePoint <= 0x036f) ||
    (codePoint >= 0x1ab0 && codePoint <= 0x1aff) ||
    (codePoint >= 0x1dc0 && codePoint <= 0x1dff) ||
    (codePoint >= 0x20d0 && codePoint <= 0x20ff) ||
    (codePoint >= 0xfe20 && codePoint <= 0xfe2f)
  ) {
    return 0;
  }

  // Variation selectors (VS1..VS16 and IVS)
  if (
    (codePoint >= 0xfe00 && codePoint <= 0xfe0f) ||
    (codePoint >= 0xe0100 && codePoint <= 0xe01ef)
  ) {
    return 0;
  }

  // Combining marks in Indic, Arabic, Hebrew, Thai, etc.
  if (COMBINING_MARK_RE.test(String.fromCodePoint(codePoint))) {
    return 0;
  }

  // East Asian Wide / Fullwidth & common emoji blocks
  if (
    // Hangul Jamo initial consonants
    (codePoint >= 0x1100 && codePoint <= 0x115f) ||
    // Miscellaneous Symbols & Dingbats (common emoji blocks)
    (codePoint >= 0x2600 && codePoint <= 0x27bf) ||
    // CJK Radicals, Kangxi, Symbols, Hiragana, Katakana, Bopomofo, Hangul Compat, Enclosed
    (codePoint >= 0x2e80 && codePoint <= 0x33ff) ||
    // CJK Unified Ideographs Extension A
    (codePoint >= 0x3400 && codePoint <= 0x4dbf) ||
    // CJK Unified Ideographs
    (codePoint >= 0x4e00 && codePoint <= 0x9fff) ||
    // Yi Syllables & Radicals
    (codePoint >= 0xa000 && codePoint <= 0xa4cf) ||
    // Hangul Syllables
    (codePoint >= 0xac00 && codePoint <= 0xd7a3) ||
    // CJK Compatibility Ideographs
    (codePoint >= 0xf900 && codePoint <= 0xfaff) ||
    // Vertical Forms
    (codePoint >= 0xfe10 && codePoint <= 0xfe19) ||
    // CJK Compatibility Forms
    (codePoint >= 0xfe30 && codePoint <= 0xfe6f) ||
    // Fullwidth Forms & Symbol Variants
    (codePoint >= 0xff00 && codePoint <= 0xff60) ||
    (codePoint >= 0xffe0 && codePoint <= 0xffe6) ||
    // Emoji & Pictographs (SMP)
    (codePoint >= 0x1f300 && codePoint <= 0x1faff) ||
    // CJK Unified Ideographs Extensions B–I (SIP/TIP)
    (codePoint >= 0x20000 && codePoint <= 0x2fffd) ||
    (codePoint >= 0x30000 && codePoint <= 0x3fffd)
  ) {
    return 2;
  }

  return 1;
}

/**
 * Splits a string into user-perceived grapheme clusters.
 */
export function splitGraphemes(str: string): string[] {
  if (!str) return [];
  if (graphemeSegmenter) {
    const out: string[] = [];
    for (const seg of graphemeSegmenter.segment(str)) {
      out.push(seg.segment);
    }
    return out;
  }
  return Array.from(str);
}

/**
 * Computes the terminal column width of a single grapheme cluster.
 */
export function graphemeDisplayWidth(
  grapheme: string,
  tabWidth = 4,
): number {
  if (!grapheme) return 0;
  if (grapheme === "\t") return Math.max(1, tabWidth);

  // Keycap sequences (e.g. "1️⃣") and regional-indicator flags (e.g. "🇮🇳")
  if (KEYCAP_SEQ_RE.test(grapheme) || REGIONAL_INDICATOR_PAIR_RE.test(grapheme)) {
    return 2;
  }

  // ZWJ sequences or Extended_Pictographic emoji clusters occupy 2 cells
  if (
    grapheme.includes("\u200d") ||
    grapheme.includes("\ufe0f") ||
    EXTENDED_PICTOGRAPHIC_RE.test(grapheme)
  ) {
    // Only treat as 2-cell emoji if it actually contains a pictographic base
    // or emoji presentation selector (VS16) on a symbol/emoji.
    if (EXTENDED_PICTOGRAPHIC_RE.test(grapheme) || grapheme.includes("\ufe0f")) {
      return 2;
    }
  }

  // Default: take width of the base (first non-zero-width) code point
  for (const ch of grapheme) {
    const cp = ch.codePointAt(0);
    if (cp === undefined) continue;
    const w = charDisplayWidth(cp);
    if (w > 0) return w;
  }
  return 0;
}

/**
 * Computes the total terminal display width of a string, stripping any
 * ANSI CSI/OSC escape sequences and measuring grapheme clusters accurately.
 */
export function stringDisplayWidth(str: string, tabWidth = 4): number {
  if (!str) return 0;
  const clean = str.includes("\x1b") ? str.replace(ANSI_STRIP_RE, "") : str;
  let width = 0;
  for (const g of splitGraphemes(clean)) {
    width += graphemeDisplayWidth(g, tabWidth);
  }
  return width;
}

/**
 * Truncates a string so its terminal display width does not exceed `maxCols`.
 * Never splits UTF-16 surrogate pairs or grapheme clusters (ZWJ emoji, flags,
 * skin tones, combining marks).
 */
export function truncateByWidth(
  str: string,
  maxCols: number,
  ellipsis = "…",
  tabWidth = 4,
): string {
  if (maxCols <= 0 || str.length === 0) return "";
  const clean = str.includes("\x1b") ? str.replace(ANSI_STRIP_RE, "") : str;
  if (stringDisplayWidth(clean, tabWidth) <= maxCols) return clean;

  const ellipsisWidth = stringDisplayWidth(ellipsis, tabWidth);
  if (ellipsisWidth >= maxCols) {
    let out = "";
    let used = 0;
    for (const g of splitGraphemes(ellipsis)) {
      const w = graphemeDisplayWidth(g, tabWidth);
      if (used + w > maxCols) break;
      out += g;
      used += w;
    }
    return out;
  }

  const budget = maxCols - ellipsisWidth;
  let out = "";
  let used = 0;

  for (const g of splitGraphemes(clean)) {
    const w = graphemeDisplayWidth(g, tabWidth);
    if (used + w > budget) break;
    out += g;
    used += w;
  }

  return `${out}${ellipsis}`;
}

/**
 * Pads a string with ASCII spaces to reach `targetCols` terminal display width.
 */
export function padToWidth(
  str: string,
  targetCols: number,
  align: "left" | "right" = "left",
  tabWidth = 4,
): string {
  const current = stringDisplayWidth(str, tabWidth);
  if (current >= targetCols) return str;
  const padding = " ".repeat(targetCols - current);
  return align === "right" ? `${padding}${str}` : `${str}${padding}`;
}

/**
 * Wraps untrusted or RTL-containing text in Unicode First-Strong Isolate
 * (FSI U+2068 ... PDI U+2069) so RTL runs do not reorder surrounding delimiters.
 */
export function wrapBidiIsolate(text: string): string {
  if (!text) return text;
  return `\u2068${text}\u2069`;
}

function isSafeOsc8Url(url: string): boolean {
  if (!url || OSC8_UNSAFE_CTRL_RE.test(url)) return false;
  const lower = url.toLowerCase();
  return SAFE_OSC8_PROTOCOLS.some((proto) => lower.startsWith(proto));
}

/**
 * Wraps `label` in an OSC-8 terminal hyperlink escape sequence when `enabled`
 * is true and `url` uses a safe protocol (`http://`, `https://`, `file://`).
 */
export function formatOsc8Link(
  label: string,
  url: string,
  enabled: boolean,
): string {
  if (!enabled || !isSafeOsc8Url(url)) {
    return label;
  }
  return `\x1b]8;;${url}\x07${label}\x1b]8;;\x07`;
}
