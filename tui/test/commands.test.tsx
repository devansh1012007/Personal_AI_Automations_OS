import { describe, expect, test } from "bun:test";
import { testRender } from "@opentui/solid";
import {
  SLASH_COMMANDS,
  parseSlashInput,
  searchCommands,
  type AutocompleteItem,
  type SlashCommandDef,
} from "../src/commands/registry";
import { AutocompletePopup } from "../src/components/AutocompletePopup";
import { CommandPaletteModal } from "../src/components/CommandPaletteModal";

const REQUIRED_CONTROL_PLANE = [
  "/dashboard",
  "/news",
  "/model",
  "/settings",
  "/sub_agent",
  "/task",
  "/help",
  "/clear",
  "/quit",
];

const REQUIRED_COMPOSER = ["/vim", "/stash", "/stash-pop", "/editor", "/attach"];

const REQUIRED_PAA_CLI = [
  "/version",
  "/submit",
  "/run",
  "/status",
  "/rollback",
  "/gate",
  "/recover",
  "/doctor",
  "/mode",
  "/agent",
  "/observe",
  "/improve",
  "/verify",
  "/review",
  "/init",
  "/memory",
  "/runs",
  "/mcp",
  "/pipeline",
  "/attest",
  "/record",
  "/eval",
  "/thread",
  "/acp",
  "/skills",
  "/profile",
  "/ledger",
  "/backup",
  "/serve",
];

describe("SLASH_COMMANDS registry", () => {
  test("contains all control-plane, composer, and paa --help CLI commands", () => {
    const names = new Set(SLASH_COMMANDS.map((cmd) => cmd.name));

    for (const cmd of REQUIRED_CONTROL_PLANE) {
      expect(names.has(cmd)).toBe(true);
    }
    for (const cmd of REQUIRED_COMPOSER) {
      expect(names.has(cmd)).toBe(true);
    }
    for (const cmd of REQUIRED_PAA_CLI) {
      expect(names.has(cmd)).toBe(true);
    }
    expect(names.size).toBe(SLASH_COMMANDS.length);
  });

  test("marks /serve with a clear non-interactive status note", () => {
    const serve = SLASH_COMMANDS.find((c) => c.name === "/serve");
    expect(serve).toBeDefined();
    expect(serve?.actionType).toBe("cli_dispatch");
    expect(serve?.cliArgv).toEqual(["serve"]);
    expect(serve?.description.toLowerCase()).toContain("non-interactive");
  });

  test("all CLI quick commands dispatch with cliArgv", () => {
    for (const name of REQUIRED_PAA_CLI) {
      const def = SLASH_COMMANDS.find((c) => c.name === name);
      expect(def?.actionType).toBe("cli_dispatch");
      expect(def?.cliArgv).toEqual([name.slice(1)]);
    }
  });
});

describe("searchCommands", () => {
  test("returns full list or category-filtered list on empty query", () => {
    expect(searchCommands("").length).toBe(SLASH_COMMANDS.length);
    expect(searchCommands("", "all").length).toBe(SLASH_COMMANDS.length);

    const composerOnly = searchCommands("", "composer");
    expect(composerOnly.length).toBe(REQUIRED_COMPOSER.length);
    expect(composerOnly.every((c) => c.category === "composer")).toBe(true);
  });

  test("supports exact, prefix, alias, description, and fuzzy matching", () => {
    expect(searchCommands("/status")[0]?.name).toBe("/status");
    expect(searchCommands("att")[0]?.name).toBe("/attach");
    expect(searchCommands("dash")[0]?.name).toBe("/dashboard");
    expect(searchCommands("telemetry").some((c) => c.name === "/observe")).toBe(true);
    // Fuzzy subsequence match for "/stash-pop"
    expect(searchCommands("stpop").some((c) => c.name === "/stash-pop")).toBe(true);
    // Fuzzy subsequence match for "/rollback"
    expect(searchCommands("rbk").some((c) => c.name === "/rollback")).toBe(true);
  });
});

describe("parseSlashInput", () => {
  test("parses known commands and quoted arguments", () => {
    const parsed = parseSlashInput('/submit "Fix OAuth refresh" --priority \'high\'');
    expect(parsed.command).toBe("/submit");
    expect(parsed.args).toEqual(["Fix OAuth refresh", "--priority", "high"]);
    expect(parsed.matchedDef?.name).toBe("/submit");
    expect(parsed.isTaskRoute).toBe(false);
  });

  test("matches command aliases", () => {
    const parsed = parseSlashInput("/config");
    expect(parsed.matchedDef?.name).toBe("/settings");
    expect(parsed.isTaskRoute).toBe(false);
  });

  test("routes unknown task slugs dynamically via isTaskRoute", () => {
    const parsed = parseSlashInput("/task-42_auth status");
    expect(parsed.command).toBe("/task-42_auth");
    expect(parsed.args).toEqual(["status"]);
    expect(parsed.matchedDef).toBeNull();
    expect(parsed.isTaskRoute).toBe(true);
  });

  test("does not mark non-slash or bare slash input as a task route", () => {
    expect(parseSlashInput("hello world")).toEqual({
      command: "",
      args: [],
      matchedDef: null,
      isTaskRoute: false,
    });
    expect(parseSlashInput("/")).toEqual({
      command: "/",
      args: [],
      matchedDef: null,
      isTaskRoute: false,
    });
  });
});

describe("AutocompletePopup", () => {
  const sampleItems: AutocompleteItem[] = [
    {
      id: "1",
      label: "/status",
      insertText: "/status ",
      detail: "Show status of active or specified PAA tasks",
      badge: "cli",
    },
    {
      id: "2",
      label: "/stash",
      insertText: "/stash",
      detail: "Stash the current composer draft for later",
      badge: "edit",
    },
  ];

  test("renders highlighted rows, badges, detail text, and footer when visible", async () => {
    const setup = await testRender(
      () => (
        <AutocompletePopup
          visible={true}
          title="Commands"
          items={sampleItems}
          selectedIndex={0}
          onSelect={() => {}}
        />
      ),
      { width: 90, height: 12 },
    );
    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).toContain("Commands");
      expect(frame).toContain("2 matches");
      expect(frame).toContain("▸ /status");
      expect(frame).toContain("cli");
      expect(frame).toContain("Show status of active or specified PAA tasks");
      expect(frame).toContain("/stash");
      expect(frame).toContain("Tab / Enter to accept · Esc to dismiss");
    } finally {
      await setup.dispose();
    }
  });

  test("renders nothing when hidden", async () => {
    const setup = await testRender(
      () => (
        <AutocompletePopup
          visible={false}
          title="Commands"
          items={sampleItems}
          selectedIndex={0}
          onSelect={() => {}}
        />
      ),
      { width: 90, height: 12 },
    );
    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).not.toContain("Commands");
      expect(frame).not.toContain("/status");
    } finally {
      await setup.dispose();
    }
  });
});

describe("CommandPaletteModal", () => {
  test("renders centered modal with tabs, search query, shortcuts, and matching commands", async () => {
    let executed: SlashCommandDef | null = null;
    const setup = await testRender(
      () => (
        <CommandPaletteModal
          visible={true}
          initialQuery="dash"
          onExecute={(cmd) => {
            executed = cmd;
          }}
          onClose={() => {}}
        />
      ),
      { width: 100, height: 26 },
    );
    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).toContain("Command Palette");
      expect(frame).toContain("All");
      expect(frame).toContain("Control Plane");
      expect(frame).toContain("CLI");
      expect(frame).toContain("Composer");
      expect(frame).toContain("/dashboard");
      expect(frame).toContain("Ctrl+D");
      expect(frame).toContain("Enter Execute · Esc Close");
      expect(executed).toBeNull();
    } finally {
      await setup.dispose();
    }
  });

  test("renders nothing when hidden", async () => {
    const setup = await testRender(
      () => (
        <CommandPaletteModal
          visible={false}
          onExecute={() => {}}
          onClose={() => {}}
        />
      ),
      { width: 100, height: 26 },
    );
    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).not.toContain("Command Palette");
    } finally {
      await setup.dispose();
    }
  });
});
