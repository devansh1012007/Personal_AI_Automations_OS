import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { createSignal } from "solid-js";
import type { LayoutBreakpoint } from "../bridge/types.ts";

export type ThemeName =
  | "default"
  | "light"
  | "high-contrast"
  | "paper"
  | "dracula"
  | "solarized-dark"
  | "monochrome"
  | "colorblind-safe";

export interface ThemePalette {
  // Core existing tokens (preserved for backwards compatibility)
  bg: string;
  surface: string;
  surfaceAlt: string;
  border: string;
  borderFocus: string;
  text: string;
  textMuted: string;
  textDim: string;
  accent: string;
  accentSoft: string;
  success: string;
  warning: string;
  error: string;
  info: string;
  badgeModel: string;
  badgeAgent: string;
  badgePerm: string;
  // UX Handbook semantic aliases
  primary: string;
  secondary: string;
  muted: string;
  danger: string;
  focus: string;
  // Dedicated state & code/diff semantic tokens (Handbook §1.2, §7.2)
  running: string;
  approval: string;
  destructive: string;
  diffAddBg: string;
  diffDelBg: string;
  diffHunkBg: string;
  syntaxKeyword: string;
  syntaxString: string;
  syntaxComment: string;
  syntaxNumber: string;
}

export interface ThemeMetadata {
  name: ThemeName;
  label: string;
  description: string;
}

export const SPACING = {
  xs: 1,
  sm: 1,
  md: 2,
  lg: 3,
  xl: 4,
} as const;

export const THEMES: Readonly<Record<ThemeName, ThemePalette>> = {
  default: {
    bg: "#0f1117",
    surface: "#161922",
    surfaceAlt: "#1e2230",
    border: "#2c3347",
    borderFocus: "#6ea8fe",
    text: "#e6edf3",
    textMuted: "#8b949e",
    textDim: "#6e7681",
    accent: "#6ea8fe",
    accentSoft: "#1f3251",
    success: "#3fb950",
    warning: "#d29922",
    error: "#f85149",
    info: "#31d0e0",
    badgeModel: "#2b4b7c",
    badgeAgent: "#264f3c",
    badgePerm: "#5c3d1e",
    primary: "#6ea8fe",
    secondary: "#b08ce8",
    muted: "#8b949e",
    danger: "#f85149",
    focus: "#6ea8fe",
    running: "#31d0e0",
    approval: "#e3b341",
    destructive: "#ff6b6b",
    diffAddBg: "#162b20",
    diffDelBg: "#2f191d",
    diffHunkBg: "#1c2436",
    syntaxKeyword: "#ff9492",
    syntaxString: "#a5d6ff",
    syntaxComment: "#8b949e",
    syntaxNumber: "#d2a8ff",
  },
  light: {
    bg: "#f8fafc",
    surface: "#ffffff",
    surfaceAlt: "#f1f5f9",
    border: "#cbd5e1",
    borderFocus: "#0e7a86",
    text: "#24292f",
    textMuted: "#5c5c66",
    textDim: "#6b7280",
    accent: "#0e7a86",
    accentSoft: "#e0f2fe",
    success: "#15803d",
    warning: "#a16207",
    error: "#b91c1c",
    info: "#0284c7",
    badgeModel: "#dbeafe",
    badgeAgent: "#dcfce7",
    badgePerm: "#fef3c7",
    primary: "#0e7a86",
    secondary: "#6d28d9",
    muted: "#5c5c66",
    danger: "#b91c1c",
    focus: "#0e7a86",
    running: "#0284c7",
    approval: "#b45309",
    destructive: "#991b1b",
    diffAddBg: "#dcfce7",
    diffDelBg: "#fee2e2",
    diffHunkBg: "#e0f2fe",
    syntaxKeyword: "#9f1239",
    syntaxString: "#0369a1",
    syntaxComment: "#64748b",
    syntaxNumber: "#6d28d9",
  },
  "high-contrast": {
    bg: "#000000",
    surface: "#0d0d12",
    surfaceAlt: "#1a1a24",
    border: "#7f7f99",
    borderFocus: "#5ce4f0",
    text: "#ffffff",
    textMuted: "#a8a8b2",
    textDim: "#90909e",
    accent: "#5ce4f0",
    accentSoft: "#163b42",
    success: "#7fe08a",
    warning: "#f2c078",
    error: "#ff7b7b",
    info: "#5ce4f0",
    badgeModel: "#163b52",
    badgeAgent: "#164024",
    badgePerm: "#4d3512",
    primary: "#5ce4f0",
    secondary: "#c9a8f5",
    muted: "#a8a8b2",
    danger: "#ff7b7b",
    focus: "#5ce4f0",
    running: "#5ce4f0",
    approval: "#ffe066",
    destructive: "#ff5c5c",
    diffAddBg: "#0a2e14",
    diffDelBg: "#3d0e14",
    diffHunkBg: "#12263a",
    syntaxKeyword: "#ff99a8",
    syntaxString: "#8ce8ff",
    syntaxComment: "#a8a8b2",
    syntaxNumber: "#d8b4ff",
  },
  paper: {
    bg: "#faf6ee",
    surface: "#fdfbf6",
    surfaceAlt: "#f2ece1",
    border: "#d6cfc2",
    borderFocus: "#0f766e",
    text: "#292524",
    textMuted: "#57534e",
    textDim: "#78716c",
    accent: "#0f766e",
    accentSoft: "#e6f4f1",
    success: "#3f6212",
    warning: "#b45309",
    error: "#9f1239",
    info: "#0369a1",
    badgeModel: "#e2eceb",
    badgeAgent: "#e7edd9",
    badgePerm: "#f6e7d4",
    primary: "#0f766e",
    secondary: "#6b21a8",
    muted: "#57534e",
    danger: "#9f1239",
    focus: "#0f766e",
    running: "#0369a1",
    approval: "#c2410c",
    destructive: "#881337",
    diffAddBg: "#e7edd9",
    diffDelBg: "#f8dde2",
    diffHunkBg: "#e2eceb",
    syntaxKeyword: "#9f1239",
    syntaxString: "#0f766e",
    syntaxComment: "#78716c",
    syntaxNumber: "#6b21a8",
  },
  dracula: {
    bg: "#282a36",
    surface: "#21222c",
    surfaceAlt: "#343746",
    border: "#44475a",
    borderFocus: "#8be9fd",
    text: "#f8f8f2",
    textMuted: "#6272a4",
    textDim: "#6c7ab0",
    accent: "#8be9fd",
    accentSoft: "#384152",
    success: "#50fa7b",
    warning: "#ffb86c",
    error: "#ff5555",
    info: "#8be9fd",
    badgeModel: "#354b5e",
    badgeAgent: "#2a4a3a",
    badgePerm: "#4d3d2f",
    primary: "#8be9fd",
    secondary: "#bd93f9",
    muted: "#6272a4",
    danger: "#ff5555",
    focus: "#8be9fd",
    running: "#8be9fd",
    approval: "#f1fa8c",
    destructive: "#ff6e6e",
    diffAddBg: "#1e3a29",
    diffDelBg: "#3d2228",
    diffHunkBg: "#2c3147",
    syntaxKeyword: "#ff79c6",
    syntaxString: "#f1fa8c",
    syntaxComment: "#6272a4",
    syntaxNumber: "#bd93f9",
  },
  "solarized-dark": {
    bg: "#002b36",
    surface: "#073642",
    surfaceAlt: "#0d4352",
    border: "#2f5761",
    borderFocus: "#2aa198",
    text: "#93a1a1",
    textMuted: "#586e75",
    textDim: "#657b83",
    accent: "#2aa198",
    accentSoft: "#0b4649",
    success: "#859900",
    warning: "#b58900",
    error: "#dc322f",
    info: "#268bd2",
    badgeModel: "#13424e",
    badgeAgent: "#2d431e",
    badgePerm: "#443d16",
    primary: "#2aa198",
    secondary: "#6c71c4",
    muted: "#586e75",
    danger: "#dc322f",
    focus: "#2aa198",
    running: "#268bd2",
    approval: "#cb4b16",
    destructive: "#dc322f",
    diffAddBg: "#163820",
    diffDelBg: "#3a1e22",
    diffHunkBg: "#0d4352",
    syntaxKeyword: "#cb4b16",
    syntaxString: "#2aa198",
    syntaxComment: "#586e75",
    syntaxNumber: "#d33682",
  },
  monochrome: {
    bg: "#000000",
    surface: "#0a0a0a",
    surfaceAlt: "#1a1a1a",
    border: "#666666",
    borderFocus: "#ffffff",
    text: "#ffffff",
    textMuted: "#aaaaaa",
    textDim: "#888888",
    accent: "#ffffff",
    accentSoft: "#333333",
    success: "#dddddd",
    warning: "#cccccc",
    error: "#ffffff",
    info: "#bbbbbb",
    badgeModel: "#222222",
    badgeAgent: "#222222",
    badgePerm: "#222222",
    primary: "#ffffff",
    secondary: "#cccccc",
    muted: "#aaaaaa",
    danger: "#ffffff",
    focus: "#ffffff",
    running: "#eeeeee",
    approval: "#dddddd",
    destructive: "#ffffff",
    diffAddBg: "#181818",
    diffDelBg: "#222222",
    diffHunkBg: "#121212",
    syntaxKeyword: "#ffffff",
    syntaxString: "#cccccc",
    syntaxComment: "#888888",
    syntaxNumber: "#dddddd",
  },
  // Okabe-Ito deuteranopia/protanopia-safe palette (blue/sky/orange/vermilion)
  "colorblind-safe": {
    bg: "#0f1117",
    surface: "#161922",
    surfaceAlt: "#1e2230",
    border: "#343b4f",
    borderFocus: "#56b4e9",
    text: "#f0f4f8",
    textMuted: "#9aa5b1",
    textDim: "#7b8794",
    accent: "#56b4e9",
    accentSoft: "#1a3548",
    success: "#009e73",
    warning: "#e69f00",
    error: "#d55e00",
    info: "#56b4e9",
    badgeModel: "#1a3548",
    badgeAgent: "#103a30",
    badgePerm: "#4a3308",
    primary: "#56b4e9",
    secondary: "#cc79a7",
    muted: "#9aa5b1",
    danger: "#d55e00",
    focus: "#56b4e9",
    running: "#56b4e9",
    approval: "#f0e442",
    destructive: "#d55e00",
    diffAddBg: "#0f3329",
    diffDelBg: "#3d200d",
    diffHunkBg: "#1a2f42",
    syntaxKeyword: "#cc79a7",
    syntaxString: "#56b4e9",
    syntaxComment: "#9aa5b1",
    syntaxNumber: "#e69f00",
  },
};

const THEME_CATALOG: ReadonlyArray<ThemeMetadata> = [
  {
    name: "default",
    label: "Default Dark",
    description: "Balanced dark palette matching the PAA terminal UI",
  },
  {
    name: "light",
    label: "Light",
    description: "High-legibility truecolor palette for light terminals",
  },
  {
    name: "high-contrast",
    label: "High Contrast",
    description: "Maximum separation between states and background",
  },
  {
    name: "paper",
    label: "Paper",
    description: "Warm, earthy ink-on-paper light palette",
  },
  {
    name: "dracula",
    label: "Dracula",
    description: "Vivid dark palette with saturated accents",
  },
  {
    name: "solarized-dark",
    label: "Solarized Dark",
    description: "Muted, low-glare Solarized accents on dark base",
  },
  {
    name: "monochrome",
    label: "Monochrome",
    description: "Color-free grayscale theme for NO_COLOR or TERM=dumb",
  },
  {
    name: "colorblind-safe",
    label: "Colorblind Safe",
    description: "Okabe-Ito blue/orange/teal palette safe for red-green color vision",
  },
];

export function isValidThemeName(name: string): name is ThemeName {
  return Object.prototype.hasOwnProperty.call(THEMES, name);
}

function getDefaultPrefsPath(): string {
  const xdg = process.env.XDG_CONFIG_HOME?.trim();
  const base = xdg && xdg.length > 0 ? xdg : join(homedir(), ".config");
  return join(base, "paa", "tui-prefs.json");
}

export function loadPersistedTheme(prefsPath?: string): ThemeName | null {
  try {
    const file = prefsPath ?? getDefaultPrefsPath();
    if (!existsSync(file)) return null;
    const raw = JSON.parse(readFileSync(file, "utf8")) as { theme?: unknown };
    if (typeof raw?.theme === "string" && isValidThemeName(raw.theme)) {
      return raw.theme;
    }
  } catch {
    // Ignore unreadable/corrupt prefs file.
  }
  return null;
}

export function savePersistedTheme(name: ThemeName, prefsPath?: string): boolean {
  if (!isValidThemeName(name)) return false;
  try {
    const file = prefsPath ?? getDefaultPrefsPath();
    mkdirSync(dirname(file), { recursive: true });
    let existing: Record<string, unknown> = {};
    if (existsSync(file)) {
      try {
        existing = JSON.parse(readFileSync(file, "utf8")) as Record<string, unknown>;
      } catch {
        existing = {};
      }
    }
    writeFileSync(file, JSON.stringify({ ...existing, theme: name }, null, 2), "utf8");
    return true;
  } catch {
    return false;
  }
}

function detectSystemColorScheme(
  env: Record<string, string | undefined>,
): "light" | "dark" {
  // COLORFGBG is commonly "0;15" (light bg) or "15;0" (dark bg)
  const fgbg = env.COLORFGBG?.trim();
  if (fgbg) {
    const parts = fgbg.split(";");
    const bg = Number(parts[parts.length - 1]);
    if (Number.isFinite(bg) && bg >= 7 && bg <= 15) {
      return "light";
    }
  }
  return "dark";
}

export function detectInitialTheme(
  env: Record<string, string | undefined> = typeof process !== "undefined"
    ? process.env
    : {},
): ThemeName {
  if (env.NO_COLOR && env.NO_COLOR.length > 0) {
    return "monochrome";
  }
  if (env.TERM && env.TERM.toLowerCase() === "dumb") {
    return "monochrome";
  }
  const requested = env.PAA_THEME?.trim().toLowerCase();
  if (requested === "system") {
    return detectSystemColorScheme(env) === "light" ? "light" : "default";
  }
  if (requested && isValidThemeName(requested)) {
    return requested;
  }
  return "default";
}

const [activeThemeName, setActiveThemeNameSignal] = createSignal<ThemeName>(
  detectInitialTheme(),
);

export function getActiveThemeName(): ThemeName {
  return activeThemeName();
}

export function setActiveTheme(name: ThemeName): void {
  if (!isValidThemeName(name)) {
    return;
  }
  setActiveThemeNameSignal(name);
}

export function listThemes(): ReadonlyArray<ThemeMetadata> {
  return THEME_CATALOG;
}

// Live proxy backed by the Solid signal so existing THEME.xxx reads stay
// backwards-compatible while reacting inside Solid computations.
export const THEME: ThemePalette = new Proxy({} as ThemePalette, {
  get(_target, prop: string | symbol) {
    const palette = THEMES[activeThemeName()];
    return palette[prop as keyof ThemePalette];
  },
  ownKeys() {
    return Reflect.ownKeys(THEMES[activeThemeName()]);
  },
  getOwnPropertyDescriptor(_target, prop) {
    const palette = THEMES[activeThemeName()];
    const descriptor = Object.getOwnPropertyDescriptor(palette, prop);
    if (!descriptor) {
      return undefined;
    }
    return { ...descriptor, configurable: true };
  },
  has(_target, prop) {
    return prop in THEMES[activeThemeName()];
  },
});

export function computeBreakpoint(columns: number): LayoutBreakpoint {
  if (columns < 100) {
    return "compact";
  }
  if (columns < 140) {
    return "standard";
  }
  return "wide";
}

export type ResponsiveWidthTier =
  | "emergency"
  | "narrow"
  | "standard"
  | "sidebar"
  | "full";

export type ResponsiveHeightTier =
  | "minimal"
  | "compact"
  | "standard"
  | "tall";

export interface ResponsiveTier {
  widthTier: ResponsiveWidthTier;
  heightTier: ResponsiveHeightTier;
  breakpoint: LayoutBreakpoint;
}

export function computeResponsiveTier(
  width: number,
  height: number,
): ResponsiveTier {
  let widthTier: ResponsiveWidthTier;
  if (width < 60) {
    widthTier = "emergency";
  } else if (width < 80) {
    widthTier = "narrow";
  } else if (width < 120) {
    widthTier = "standard";
  } else if (width < 160) {
    widthTier = "sidebar";
  } else {
    widthTier = "full";
  }

  let heightTier: ResponsiveHeightTier;
  if (height < 16) {
    heightTier = "minimal";
  } else if (height < 24) {
    heightTier = "compact";
  } else if (height < 40) {
    heightTier = "standard";
  } else {
    heightTier = "tall";
  }

  return {
    widthTier,
    heightTier,
    breakpoint: computeBreakpoint(width),
  };
}
