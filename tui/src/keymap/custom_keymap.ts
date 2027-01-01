import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";

export const LEADER_KEY = "ctrl+x";

export interface LeaderMenuEntry {
  key: string;
  actionId: string;
  label: string;
  description: string;
}

export const LEADER_MENU_ENTRIES: ReadonlyArray<LeaderMenuEntry> = [
  {
    key: "s",
    actionId: "open_sessions",
    label: "Sessions",
    description: "Switch or resume a session",
  },
  {
    key: "d",
    actionId: "view_diff",
    label: "Diff viewer",
    description: "Open Git diff review viewer",
  },
  {
    key: "m",
    actionId: "open_model",
    label: "Model selector",
    description: "Choose active model and provider",
  },
  {
    key: "p",
    actionId: "open_settings",
    label: "Settings/Permissions",
    description: "Open settings and permission policy",
  },
  {
    key: "t",
    actionId: "open_theme",
    label: "Theme picker",
    description: "Switch active color theme",
  },
  {
    key: "f",
    actionId: "search_transcript",
    label: "Search transcript",
    description: "Find messages in current transcript",
  },
  {
    key: "c",
    actionId: "open_palette",
    label: "Command palette",
    description: "Open quick command palette",
  },
  {
    key: "a",
    actionId: "open_agents",
    label: "Agent monitor",
    description: "Inspect running sub-agents",
  },
  {
    key: "n",
    actionId: "view_news_ai",
    label: "News AI",
    description: "Switch to News AI view",
  },
  {
    key: "?",
    actionId: "open_help",
    label: "Help",
    description: "Show keyboard shortcuts and commands",
  },
];

export interface CustomKeymapConfig {
  overrides: Record<string, string | null>;
}

export function getDefaultKeymapPath(homeDir: string = homedir()): string {
  return join(homeDir, ".paa", "keymap.json");
}

function normalizeOverrides(raw: unknown): Record<string, string | null> {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return {};
  }
  const normalized: Record<string, string | null> = {};
  for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
    if (value === null) {
      normalized[key] = null;
    } else if (typeof value === "string" && value.trim().length > 0) {
      normalized[key] = value.trim().toLowerCase();
    }
  }
  return normalized;
}

export function loadCustomKeymap(
  path: string = getDefaultKeymapPath(),
): CustomKeymapConfig {
  try {
    const text = readFileSync(path, "utf-8");
    const parsed = JSON.parse(text) as { overrides?: unknown };
    return {
      overrides: normalizeOverrides(parsed?.overrides),
    };
  } catch {
    return { overrides: {} };
  }
}

export function saveCustomKeymap(
  config: CustomKeymapConfig,
  path: string = getDefaultKeymapPath(),
): boolean {
  try {
    mkdirSync(dirname(path), { recursive: true });
    const payload: CustomKeymapConfig = {
      overrides: normalizeOverrides(config?.overrides),
    };
    writeFileSync(path, `${JSON.stringify(payload, null, 2)}\n`, "utf-8");
    return true;
  } catch {
    return false;
  }
}

export function resolveEffectiveBinding(
  actionId: string,
  defaultChord: string,
  overrides: Record<string, string | null> = {},
): string | null {
  if (Object.prototype.hasOwnProperty.call(overrides, actionId)) {
    const override = overrides[actionId];
    if (override === null) {
      return null;
    }
    if (typeof override === "string" && override.trim().length > 0) {
      return override.trim().toLowerCase();
    }
  }
  return defaultChord.trim().toLowerCase();
}

export function resolveLeaderAction(key: string): LeaderMenuEntry | null {
  const normalized = key.length === 1 && key !== "?" ? key.toLowerCase() : key;
  return LEADER_MENU_ENTRIES.find((entry) => entry.key === normalized) ?? null;
}
