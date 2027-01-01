/**
 * Zero-dependency Unicode display-width utilities and OSC-8 hyperlink helper
 * for terminal cell-accurate layout (UX Engineering Handbook Section 1.4).
 */

const SAFE_OSC8_PROTOCOLS = ["http://", "https://", "file://"] as const;
const OSC8_UNSAFE_CTRL_RE = /[\x00-\x1f\x7f-\x9f]/;

/**
 * Returns the terminal column width (0, 1, or 2) for a Unicode code point.
 *
 * - Returns `0` for control characters, combining diacritical marks,
 *   variation selectors, zero-width joiners/spaces, and bidi formatting chars.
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

  // Combining diacritical marks & half marks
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
 * Computes the total terminal display width of a string by iterating over
 * Unicode code points (safe for surrogate pairs, CJK, and emoji).
 */
export function stringDisplayWidth(str: string): number {
  let width = 0;
  for (const ch of str) {
    const cp = ch.codePointAt(0);
    if (cp !== undefined) {
      width += charDisplayWidth(cp);
    }
  }
  return width;
}

/**
 * Truncates a string so its terminal display width does not exceed `maxCols`.
 * Never splits UTF-16 surrogate pairs and accounts for wide CJK/emoji cells.
 */
export function truncateByWidth(
  str: string,
  maxCols: number,
  ellipsis = "…",
): string {
  if (maxCols <= 0 || str.length === 0) return "";
  if (stringDisplayWidth(str) <= maxCols) return str;

  const ellipsisWidth = stringDisplayWidth(ellipsis);
  if (ellipsisWidth >= maxCols) {
    let out = "";
    let used = 0;
    for (const ch of ellipsis) {
      const cp = ch.codePointAt(0);
      const w = cp !== undefined ? charDisplayWidth(cp) : 0;
      if (used + w > maxCols) break;
      out += ch;
      used += w;
    }
    return out;
  }

  const budget = maxCols - ellipsisWidth;
  let out = "";
  let used = 0;

  for (const ch of str) {
    const cp = ch.codePointAt(0);
    const w = cp !== undefined ? charDisplayWidth(cp) : 0;
    if (w === 0) {
      if (used <= budget && out.length > 0) {
        out += ch;
      }
      continue;
    }
    if (used + w > budget) break;
    out += ch;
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
): string {
  const current = stringDisplayWidth(str);
  if (current >= targetCols) return str;
  const padding = " ".repeat(targetCols - current);
  return align === "right" ? `${padding}${str}` : `${str}${padding}`;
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
