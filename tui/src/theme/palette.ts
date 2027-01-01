import { createSignal } from "solid-js";
import type { LayoutBreakpoint } from "../bridge/types.ts";

export type ThemeName =
  | "default"
  | "light"
  | "high-contrast"
  | "paper"
  | "dracula"
  | "solarized-dark"
  | "monochrome";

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
}

export interface ThemeMetadata {
  name: ThemeName;
  label: string;
  description: string;
}

export const SPACING = {
  xs: 1,
  sm: 2,
  md: 1,
  lg: 2,
  xl: 3,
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
    info: "#0e7a86",
    badgeModel: "#dbeafe",
    badgeAgent: "#dcfce7",
    badgePerm: "#fef3c7",
    primary: "#0e7a86",
    secondary: "#6d28d9",
    muted: "#5c5c66",
    danger: "#b91c1c",
    focus: "#0e7a86",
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
    info: "#0f766e",
    badgeModel: "#e2eceb",
    badgeAgent: "#e7edd9",
    badgePerm: "#f6e7d4",
    primary: "#0f766e",
    secondary: "#6b21a8",
    muted: "#57534e",
    danger: "#9f1239",
    focus: "#0f766e",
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
    info: "#2aa198",
    badgeModel: "#13424e",
    badgeAgent: "#2d431e",
    badgePerm: "#443d16",
    primary: "#2aa198",
    secondary: "#6c71c4",
    muted: "#586e75",
    danger: "#dc322f",
    focus: "#2aa198",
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
];

function isValidThemeName(name: string): name is ThemeName {
  return Object.prototype.hasOwnProperty.call(THEMES, name);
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
