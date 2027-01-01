import { describe, expect, test } from "bun:test";
import {
  COMMAND_HINTS,
  createControlPlaneKeymap,
  resolveKeyAction,
} from "../src/keymap/bindings";
import { computeBreakpoint, THEME } from "../src/theme/palette";

describe("theme & breakpoints", () => {
  test("THEME defines all required color tokens", () => {
    const keys = [
      "bg",
      "surface",
      "surfaceAlt",
      "border",
      "borderFocus",
      "text",
      "textMuted",
      "accent",
      "success",
      "warning",
      "error",
      "badgeModel",
      "badgeAgent",
      "badgePerm",
    ] as const;
    for (const key of keys) {
      expect(THEME[key]).toMatch(/^#[0-9a-f]{6}$/i);
    }
  });

  test("computeBreakpoint classifies compact, standard, and wide widths", () => {
    expect(computeBreakpoint(80)).toBe("compact");
    expect(computeBreakpoint(99)).toBe("compact");
    expect(computeBreakpoint(100)).toBe("standard");
    expect(computeBreakpoint(139)).toBe("standard");
    expect(computeBreakpoint(140)).toBe("wide");
    expect(computeBreakpoint(200)).toBe("wide");
  });
});

describe("@opentui/keymap bindings", () => {
  test("resolves all required control-plane chords", () => {
    expect(resolveKeyAction({ name: "k", ctrl: true })).toBe("open_palette");
    expect(resolveKeyAction({ name: "m", ctrl: true })).toBe("open_model");
    expect(resolveKeyAction({ name: ",", ctrl: true })).toBe("open_settings");
    expect(resolveKeyAction({ name: "d", ctrl: true })).toBe("view_dashboard");
    expect(resolveKeyAction({ name: "n", ctrl: true })).toBe("view_news_ai");
    expect(resolveKeyAction({ name: "tab" })).toBe("cycle_focus");
    expect(resolveKeyAction({ name: "pageup" })).toBe("scroll_up");
    expect(resolveKeyAction({ name: "pagedown" })).toBe("scroll_down");
    expect(resolveKeyAction({ name: "l", ctrl: true })).toBe("toggle_sidebar");
  });

  test("gates Escape close_modal by activeModal context", () => {
    expect(
      resolveKeyAction({ name: "escape" }, { activeModal: "none" }),
    ).toBeNull();
    expect(
      resolveKeyAction({ name: "escape" }, { activeModal: "model" }),
    ).toBe("close_modal");
  });

  test("invokes action callback through Keymap instance and exposes hints", () => {
    const actions: string[] = [];
    const instance = createControlPlaneKeymap((action) => actions.push(action));
    try {
      instance.resolve({ name: "k", ctrl: true });
      instance.resolve({ name: "l", ctrl: true });
      expect(actions).toEqual(["open_palette", "toggle_sidebar"]);
    } finally {
      instance.dispose();
    }
    expect(COMMAND_HINTS.length).toBeGreaterThanOrEqual(5);
    expect(COMMAND_HINTS.some((h) => h.keys === "Ctrl+K")).toBe(true);
  });
});
