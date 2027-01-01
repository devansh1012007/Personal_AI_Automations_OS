import { afterEach, beforeEach, describe, expect, test } from "bun:test";
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { testRender } from "@opentui/solid";
import {
  THEME,
  THEMES,
  computeResponsiveTier,
  detectInitialTheme,
  getActiveThemeName,
  listThemes,
  setActiveTheme,
  type ThemeName,
} from "../src/theme/palette";
import {
  expandCustomCommandTemplate,
  getCustomCommandArgCompletions,
  loadCustomSlashCommands,
  parseCustomCommandMarkdown,
} from "../src/commands/custom_loader";
import {
  getCustomCommands,
  parseSlashInput,
  searchCommands,
  setCustomCommands,
} from "../src/commands/registry";
import {
  LEADER_MENU_ENTRIES,
  loadCustomKeymap,
  resolveEffectiveBinding,
  resolveLeaderAction,
  saveCustomKeymap,
} from "../src/keymap/custom_keymap";
import { resolveKeyAction } from "../src/keymap/bindings";
import { createControlPlaneStore } from "../src/state/store";
import { ConfirmModal } from "../src/components/ConfirmModal";
import { SessionPickerModal } from "../src/components/SessionPickerModal";
import { SearchModal } from "../src/components/SearchModal";
import { HelpModal, HELP_SECTIONS } from "../src/components/HelpModal";
import {
  ThemePickerModal,
  THEME_OPTIONS,
} from "../src/components/ThemePickerModal";
import {
  WhichKeyOverlay,
  WHICH_KEY_BINDINGS,
} from "../src/components/WhichKeyOverlay";
import type { TranscriptMessage } from "../src/bridge/types";

const ALL_THEMES: ThemeName[] = [
  "default",
  "light",
  "high-contrast",
  "paper",
  "dracula",
  "solarized-dark",
  "monochrome",
  "colorblind-safe",
];

describe("palette.ts (Wave 8A)", () => {
  afterEach(() => {
    setActiveTheme("default");
  });

  test("exposes all 8 themes with complete hex token sets", () => {
    expect(Object.keys(THEMES).sort()).toEqual([...ALL_THEMES].sort());
    expect(listThemes().map((t) => t.name).sort()).toEqual([...ALL_THEMES].sort());
    for (const name of ALL_THEMES) {
      const palette = THEMES[name];
      expect(palette.bg).toMatch(/^#[0-9a-f]{6}$/i);
      expect(palette.surface).toMatch(/^#[0-9a-f]{6}$/i);
      expect(palette.text).toMatch(/^#[0-9a-f]{6}$/i);
      expect(palette.accent).toMatch(/^#[0-9a-f]{6}$/i);
      expect(palette.error).toMatch(/^#[0-9a-f]{6}$/i);
      expect(palette.primary).toMatch(/^#[0-9a-f]{6}$/i);
      expect(palette.danger).toMatch(/^#[0-9a-f]{6}$/i);
      expect(palette.focus).toMatch(/^#[0-9a-f]{6}$/i);
    }
  });

  test("setActiveTheme updates active theme name and THEME proxy", () => {
    setActiveTheme("dracula");
    expect(getActiveThemeName()).toBe("dracula");
    expect(THEME.bg).toBe(THEMES.dracula.bg);

    setActiveTheme("paper");
    expect(getActiveThemeName()).toBe("paper");
    expect(THEME.bg).toBe(THEMES.paper.bg);

    // Invalid theme name is safely ignored
    setActiveTheme("nonexistent" as ThemeName);
    expect(getActiveThemeName()).toBe("paper");
  });

  test("detectInitialTheme respects NO_COLOR, TERM=dumb, and PAA_THEME", () => {
    expect(detectInitialTheme({ NO_COLOR: "1", PAA_THEME: "dracula" })).toBe("monochrome");
    expect(detectInitialTheme({ TERM: "dumb", PAA_THEME: "light" })).toBe("monochrome");
    expect(detectInitialTheme({ TERM: "DUMB" })).toBe("monochrome");
    expect(detectInitialTheme({ PAA_THEME: "solarized-dark" })).toBe("solarized-dark");
    expect(detectInitialTheme({ PAA_THEME: " DRACULA " })).toBe("dracula");
    expect(detectInitialTheme({ PAA_THEME: "unknown-theme" })).toBe("default");
    expect(detectInitialTheme({})).toBe("default");
  });

  test("computeResponsiveTier covers all 5 width x 4 height breakpoints", () => {
    const widths = [
      [50, "emergency"],
      [70, "narrow"],
      [100, "standard"],
      [140, "sidebar"],
      [180, "full"],
    ] as const;
    const heights = [
      [12, "minimal"],
      [20, "compact"],
      [30, "standard"],
      [50, "tall"],
    ] as const;
    for (const [w, expectedW] of widths) {
      for (const [h, expectedH] of heights) {
        const tier = computeResponsiveTier(w, h);
        expect(tier.widthTier).toBe(expectedW);
        expect(tier.heightTier).toBe(expectedH);
      }
    }
  });
});

describe("custom_loader.ts (Wave 8A)", () => {
  let tempRoot: string;
  let fakeHome: string;
  let fakeProject: string;

  beforeEach(() => {
    tempRoot = mkdtempSync(join(tmpdir(), "paa-wave8-cmds-"));
    fakeHome = join(tempRoot, "home");
    fakeProject = join(tempRoot, "project");
  });

  afterEach(() => {
    rmSync(tempRoot, { recursive: true, force: true });
    setCustomCommands([]);
  });

  test("parses YAML frontmatter, aliases, args, and markdown body", () => {
    const raw = `---
description: "Deploy service"
aliases: [dep, ship]
usage: "/deploy <env> [tag]"
permission: ASK
agent: deployer
args:
  - name: env
    required: true
    choices: [staging, prod]
  - name: tag
    required: false
    default: latest
---
Deploy to $1 ({{env}}) with tag {{tag}} ($2). Extra: $ARGUMENTS
`;
    const parsed = parseCustomCommandMarkdown("deploy.md", raw, "project", "/x/deploy.md");
    expect(parsed).not.toBeNull();
    expect(parsed?.name).toBe("/deploy");
    expect(parsed?.description).toBe("Deploy service");
    expect(parsed?.aliases).toEqual(["/dep", "/ship"]);
    expect(parsed?.permission).toBe("ASK");
    expect(parsed?.agent).toBe("deployer");
    expect(parsed?.args).toEqual([
      { name: "env", required: true, choices: ["staging", "prod"] },
      { name: "tag", required: false, default: "latest" },
    ]);

    expect(expandCustomCommandTemplate(parsed!, ["staging"])).toBe(
      "Deploy to staging (staging) with tag latest (latest). Extra: staging",
    );
    expect(expandCustomCommandTemplate(parsed!, { env: "prod", tag: "v2" })).toBe(
      "Deploy to prod (prod) with tag v2 (v2). Extra: prod v2",
    );
    expect(getCustomCommandArgCompletions(parsed!, "st")).toEqual(["staging"]);
    expect(getCustomCommandArgCompletions(parsed!, "")).toEqual(["staging", "prod"]);
  });

  test("loads project commands with precedence over global and handles missing dirs", () => {
    // Missing directories return [] without throwing
    expect(loadCustomSlashCommands(fakeProject, fakeHome)).toEqual([]);

    const globalDir = join(fakeHome, ".paa", "commands");
    const projectDir = join(fakeProject, ".paa", "commands");
    mkdirSync(globalDir, { recursive: true });
    mkdirSync(projectDir, { recursive: true });

    writeFileSync(
      join(globalDir, "review.md"),
      "---\ndescription: Global review\n---\nGlobal body $ARGUMENTS\n",
    );
    writeFileSync(
      join(globalDir, "global-only.md"),
      "---\ndescription: Only global\n---\nHello global\n",
    );
    writeFileSync(
      join(projectDir, "review.md"),
      "---\ndescription: Project review\n---\nProject body $ARGUMENTS\n",
    );
    // Empty body is safely skipped
    writeFileSync(join(projectDir, "empty.md"), "---\ndescription: Empty\n---\n   \n");

    const loaded = loadCustomSlashCommands(fakeProject, fakeHome);
    expect(loaded.length).toBe(2);

    const review = loaded.find((c) => c.name === "/review");
    expect(review?.scope).toBe("project");
    expect(review?.description).toBe("Project review");
    expect(review?.template).toBe("Project body $ARGUMENTS");

    const globalOnly = loaded.find((c) => c.name === "/global-only");
    expect(globalOnly?.scope).toBe("global");
  });

  test("registry merges custom commands with badges and parses aliases", () => {
    const custom = parseCustomCommandMarkdown(
      "audit.md",
      "---\ndescription: Run security audit\naliases: [sec]\n---\nAudit $ARGUMENTS\n",
      "project",
    )!;
    setCustomCommands([custom]);
    expect(getCustomCommands().length).toBe(1);

    const results = searchCommands("audit");
    expect(results[0]?.name).toBe("/audit");
    expect(results[0]?.badge).toBe("[project]");
    expect(results[0]?.actionType).toBe("custom_template");

    const parsed = parseSlashInput("/sec api");
    expect(parsed.matchedDef?.name).toBe("/audit");
    expect(parsed.args).toEqual(["api"]);
    expect(parsed.isTaskRoute).toBe(false);
  });
});

describe("custom_keymap.ts & keymap/bindings.ts (Wave 8A/8C)", () => {
  let tempRoot: string;

  beforeEach(() => {
    tempRoot = mkdtempSync(join(tmpdir(), "paa-wave8-keys-"));
  });

  afterEach(() => {
    rmSync(tempRoot, { recursive: true, force: true });
  });

  test("resolveLeaderAction matches known leader menu keys case-insensitively", () => {
    expect(LEADER_MENU_ENTRIES.length).toBeGreaterThanOrEqual(9);
    expect(resolveLeaderAction("s")?.actionId).toBe("open_sessions");
    expect(resolveLeaderAction("D")?.actionId).toBe("view_diff");
    expect(resolveLeaderAction("?")?.actionId).toBe("open_help");
    expect(resolveLeaderAction("z")).toBeNull();
  });

  test("saveCustomKeymap / loadCustomKeymap roundtrips overrides and null disables", () => {
    const path = join(tempRoot, "nested", "keymap.json");
    expect(loadCustomKeymap(path)).toEqual({ overrides: {} });

    const saved = saveCustomKeymap(
      {
        overrides: {
          open_sessions: "Ctrl+Shift+O",
          open_help: null,
        },
      },
      path,
    );
    expect(saved).toBe(true);

    const loaded = loadCustomKeymap(path);
    expect(loaded).toEqual({
      overrides: {
        open_sessions: "ctrl+shift+o",
        open_help: null,
      },
    });

    expect(resolveEffectiveBinding("open_sessions", "ctrl+o", loaded.overrides)).toBe(
      "ctrl+shift+o",
    );
    expect(resolveEffectiveBinding("open_help", "f1", loaded.overrides)).toBeNull();
    expect(resolveEffectiveBinding("open_search", "ctrl+f", loaded.overrides)).toBe("ctrl+f");
  });

  test("Wave 8 global bindings resolve properly including composer-empty '?'", () => {
    expect(resolveKeyAction({ name: "o", ctrl: true })).toBe("open_sessions");
    expect(resolveKeyAction({ name: "f", ctrl: true })).toBe("open_search");
    expect(resolveKeyAction({ name: "f1" })).toBe("open_help");
    expect(resolveKeyAction({ name: "x", ctrl: true })).toBe("open_which_key");

    expect(
      resolveKeyAction({ name: "?" }, { activeModal: "none", composerEmpty: true }),
    ).toBe("open_help");
    expect(
      resolveKeyAction({ name: "?" }, { activeModal: "none", composerEmpty: false }),
    ).toBeNull();
    expect(
      resolveKeyAction({ name: "?" }, { activeModal: "sessions", composerEmpty: true }),
    ).toBeNull();
  });
});

describe("store.ts modal stack & Wave 8 state", () => {
  afterEach(() => {
    setActiveTheme("default");
  });

  test("openModal pushes parent modal and closeModal restores it cleanly", () => {
    const store = createControlPlaneStore();
    expect(store.state.activeModal).toBe("none");
    expect(store.state.modalStack).toEqual([]);

    store.openModal("sessions");
    expect(store.state.activeModal).toBe("sessions");
    expect(store.state.modalStack).toEqual([]);

    store.openModal("confirm");
    expect(store.state.activeModal).toBe("confirm");
    expect(store.state.modalStack).toEqual(["sessions"]);

    store.openModal("palette");
    expect(store.state.activeModal).toBe("palette");
    expect(store.state.modalStack).toEqual(["sessions", "confirm"]);

    store.closeModal();
    expect(store.state.activeModal).toBe("confirm");
    expect(store.state.modalStack).toEqual(["sessions"]);

    store.closeModal();
    expect(store.state.activeModal).toBe("sessions");
    expect(store.state.modalStack).toEqual([]);

    store.closeModal();
    expect(store.state.activeModal).toBe("none");
  });

  test("clearModals resets activeModal, modalStack, and confirmDialog", () => {
    const store = createControlPlaneStore();
    store.openModal("settings");
    store.openConfirm({
      title: "Delete?",
      message: "Sure?",
      onConfirm: () => {},
    });
    expect(store.state.activeModal).toBe("confirm");
    expect(store.state.confirmDialog).not.toBeNull();

    store.clearModals();
    expect(store.state.activeModal).toBe("none");
    expect(store.state.modalStack).toEqual([]);
    expect(store.state.confirmDialog).toBeNull();
  });

  test("setTheme, setSearchHighlightMessageId, and clearAttachments work", () => {
    const store = createControlPlaneStore();
    store.setTheme("dracula");
    expect(store.state.activeTheme).toBe("dracula");
    expect(getActiveThemeName()).toBe("dracula");

    store.setSearchHighlightMessageId("msg-42");
    expect(store.state.searchHighlightMessageId).toBe("msg-42");

    store.addAttachment({ id: "a1", label: "foo.ts", path: "src/foo.ts", kind: "file" });
    expect(store.state.attachments.length).toBe(1);
    store.clearAttachments();
    expect(store.state.attachments.length).toBe(0);
  });
});

describe("Wave 8B modal components", () => {
  test("ConfirmModal defaults safely to Cancel and handles Enter/Tab/Esc", async () => {
    let confirmed = 0;
    let cancelled = 0;
    const setup = await testRender(
      () => (
        <ConfirmModal
          visible={true}
          title="Clear transcript?"
          description="This removes 5 messages."
          confirmLabel="Clear"
          cancelLabel="Cancel"
          destructive={true}
          onConfirm={() => {
            confirmed += 1;
          }}
          onCancel={() => {
            cancelled += 1;
          }}
        />
      ),
      { width: 90, height: 20 },
    );
    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).toContain("Clear transcript?");
      expect(frame).toContain("This removes 5 messages.");
      expect(frame).toContain("[Cancel]");
      expect(frame).toContain("[Clear]");

      // Pressing Enter immediately must trigger Cancel (safe default)
      setup.mockInput.pressEnter();
      await setup.renderOnce();
      expect(cancelled).toBe(1);
      expect(confirmed).toBe(0);

      // Esc also cancels
      setup.mockInput.pressEscape();
      await new Promise((r) => setTimeout(r, 60));
      await setup.renderOnce();
      expect(cancelled).toBe(2);
      expect(confirmed).toBe(0);

      // Tab toggles focus to Confirm; Enter then confirms
      setup.mockInput.pressTab();
      await setup.renderOnce();
      setup.mockInput.pressEnter();
      await setup.renderOnce();
      expect(confirmed).toBe(1);
    } finally {
      await setup.dispose();
    }
  });

  test("SessionPickerModal renders New Session row and active session badge", async () => {
    const setup = await testRender(
      () => (
        <SessionPickerModal
          visible={true}
          activeSessionId="sess-1"
          sessions={[
            { session_id: "sess-1", title: "Auth refactor", turn_count: 4 },
            { session_id: "sess-2", title: "Docs cleanup", turn_count: 2 },
          ]}
          onSelectSession={() => {}}
          onNewSession={() => {}}
          onClose={() => {}}
        />
      ),
      { width: 100, height: 24 },
    );
    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).toContain("Sessions");
      expect(frame).toContain("[+ New Session]");
      expect(frame).toContain("Auth refactor");
      expect(frame).toContain("(active)");
      expect(frame).toContain("Docs cleanup");
    } finally {
      await setup.dispose();
    }
  });

  test("SearchModal renders prompt hint and matches messages", async () => {
    const messages: TranscriptMessage[] = [
      {
        id: "m1",
        role: "user",
        author: "YOU",
        content: "Please inspect oauth callback handling",
        timestamp: "10:00:00",
      },
      {
        id: "m2",
        role: "assistant",
        author: "PAA",
        content: "Checked token refresh flow",
        timestamp: "10:00:05",
        tool_cards: [
          {
            id: "tc1",
            tool_name: "grep",
            status: "success",
            summary: "Found oauth middleware",
          },
        ],
      },
    ];
    const setup = await testRender(
      () => (
        <SearchModal
          visible={true}
          messages={messages}
          onSelectMessage={() => {}}
          onClose={() => {}}
        />
      ),
      { width: 100, height: 24 },
    );
    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).toContain("Search Transcript");
      expect(frame).toContain("2 transcript messages");
      expect(frame).toContain("0 matches (0/0)");
    } finally {
      await setup.dispose();
    }
  });

  test("HelpModal renders all shortcut sections", async () => {
    const setup = await testRender(
      () => <HelpModal visible={true} onClose={() => {}} />,
      { width: 100, height: 28 },
    );
    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).toContain("Help & Keyboard Shortcuts");
      expect(HELP_SECTIONS.length).toBeGreaterThanOrEqual(4);
      expect(frame).toContain("Navigation");
      expect(frame).toContain("Composer");
    } finally {
      await setup.dispose();
    }
  });

  test("ThemePickerModal lists all 8 themes and restores initial theme on Esc", async () => {
    const previews: string[] = [];
    let closed = 0;
    const setup = await testRender(
      () => (
        <ThemePickerModal
          visible={true}
          currentTheme="default"
          onPreviewTheme={(id) => previews.push(id)}
          onSelectTheme={() => {}}
          onClose={() => {
            closed += 1;
          }}
        />
      ),
      { width: 100, height: 24 },
    );
    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(THEME_OPTIONS.length).toBe(8);
      expect(frame).toContain("Theme Picker");
      expect(frame).toContain("default");
      expect(frame).toContain("dracula");
      expect(frame).toContain("monochrome");

      setup.mockInput.pressArrow("down");
      await setup.renderOnce();
      expect(previews[previews.length - 1]).toBe("light");

      setup.mockInput.pressEscape();
      await new Promise((r) => setTimeout(r, 60));
      await setup.renderOnce();
      expect(previews[previews.length - 1]).toBe("default");
      expect(closed).toBe(1);
    } finally {
      await setup.dispose();
    }
  });

  test("WhichKeyOverlay renders leader bindings and triggers on keypress", async () => {
    const triggered: string[] = [];
    let closed = 0;
    const setup = await testRender(
      () => (
        <WhichKeyOverlay
          visible={true}
          onTrigger={(k) => triggered.push(k)}
          onClose={() => {
            closed += 1;
          }}
        />
      ),
      { width: 100, height: 24 },
    );
    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).toContain("LEADER MENU (Ctrl+X)");
      expect(WHICH_KEY_BINDINGS.length).toBe(10);
      expect(frame).toContain("[s]");
      expect(frame).toContain("Sessions");

      setup.mockInput.pressKey("s");
      await setup.renderOnce();
      expect(triggered).toEqual(["s"]);
      expect(closed).toBe(1);
    } finally {
      await setup.dispose();
    }
  });
});
