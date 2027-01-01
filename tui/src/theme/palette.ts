import type { LayoutBreakpoint } from "../bridge/types.ts";

export const THEME = {
  bg: "#0f1117",
  surface: "#161922",
  surfaceAlt: "#1e2230",
  border: "#2c3347",
  borderFocus: "#6ea8fe",
  text: "#e6edf3",
  textMuted: "#8b949e",
  accent: "#6ea8fe",
  success: "#3fb950",
  warning: "#d29922",
  error: "#f85149",
  badgeModel: "#2b4b7c",
  badgeAgent: "#264f3c",
  badgePerm: "#5c3d1e",
} as const;

export function computeBreakpoint(columns: number): LayoutBreakpoint {
  if (columns < 100) {
    return "compact";
  }
  if (columns < 140) {
    return "standard";
  }
  return "wide";
}
