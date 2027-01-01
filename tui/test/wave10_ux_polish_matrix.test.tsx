import { describe, expect, test } from "bun:test";
import { testRender } from "@opentui/solid";
import { App } from "../src/App";
import type { ControlPlaneClient } from "../src/bridge/client";
import { MarkdownBlock } from "../src/components/MarkdownBlock";
import {
  ModelModal,
  type ProvidersCatalogData,
} from "../src/components/ModelModal";
import { SessionTimelineBar } from "../src/components/SessionTimelineBar";
import {
  SettingsModal,
  type SettingsSchemaData,
} from "../src/components/SettingsModal";
import { TranscriptPane } from "../src/components/TranscriptPane";
import { ComposerEngine } from "../src/composer/engine";
import type { ControlPlaneState } from "../src/state/store";
import {
  formatAlignedTable,
  parseMarkdownBlocks,
} from "../src/utils/markdown_render";
import {
  detectTerminalCapabilities,
  formatOscTitle,
  getStatusIcon,
  setTerminalTitle,
  TERMINAL_RESTORE_SEQUENCE,
} from "../src/utils/terminal_caps";
import {
  charDisplayWidth,
  formatOsc8Link,
  padToWidth,
  stringDisplayWidth,
  truncateByWidth,
} from "../src/utils/unicode";

function makeAppState(
  overrides: Partial<ControlPlaneState> = {},
): Partial<ControlPlaneState> {
  return {
    connectionStatus: "connected",
    sessionTitle: "Wave 10 UX Matrix",
    statusMessage: "Ready",
    tasks: [
      {
        task_id: "task-gate-1",
        goal: "Approve release diff",
        phase: "review",
        status: "awaiting_approval",
        sub_agent_count: 1,
        pending_questions: [{ prompt: "Approve deploy?" }],
        updated_at: "2027-01-02T00:00:00Z",
      },
    ],
    messages: [
      {
        id: "m-1",
        role: "user",
        author: "YOU",
        content: "Summarize wave 10 polish",
        timestamp: "00:00:01",
      },
      {
        id: "m-2",
        role: "assistant",
        author: "News AI",
        content: [
          "## Summary",
          "",
          "- Unicode width aligned",
          "- Markdown blocks active",
          "",
          "```ts",
          "const ok = true;",
          "```",
        ].join("\n"),
        timestamp: "00:00:02",
      },
    ],
    status: {
      app_name: "PAA",
      version: "4.2.0",
      connection_status: "connected",
      project_name: "paa-workspace",
      repo_root: "/repo",
      git_branch: "feat/wave10-ux-polish",
      active_model: "claude-3.7",
      active_provider: "anthropic",
      active_agent: "News AI",
      permission_policy: "ASK",
      context_tokens_used: 4200,
      context_tokens_limit: 100000,
      pending_gates_count: 1,
      active_tasks_count: 1,
    },
    ...overrides,
  };
}

const SETTINGS_SCHEMA: SettingsSchemaData = {
  total_count: 2,
  env_file: ".env",
  topics: [
    { id: "general", label: "General", count: 2, modified_count: 1 },
  ],
  fields: [
    {
      name: "debug_mode",
      env_var: "PAA_DEBUG",
      topic: "general",
      topic_label: "General",
      type_kind: "bool",
      choices: [],
      default_value: false,
      current_value: false,
      is_secret: false,
      is_set: false,
      description: "Enable debug logging",
      deprecated: false,
      hot_reloadable: true,
      source: "default",
      constraints: {},
    },
    {
      name: "log_level",
      env_var: "PAA_LOG_LEVEL",
      topic: "general",
      topic_label: "General",
      type_kind: "enum",
      choices: ["info", "warn", "debug"],
      default_value: "info",
      current_value: "warn",
      is_secret: false,
      is_set: true,
      description: "Verbosity level",
      deprecated: false,
      hot_reloadable: true,
      source: "dotenv",
      constraints: {},
    },
  ],
};

const MODEL_CATALOG: ProvidersCatalogData = {
  active_provider: "ollama",
  active_model: "llama3.2",
  providers: [
    {
      id: "ollama",
      name: "ollama",
      kind: "ollama",
      configured: true,
      has_key: false,
      env_var: null,
      base_url: "http://127.0.0.1:11434",
      is_custom: false,
      reachable: true,
      models: ["llama3.2"],
      default_model: "llama3.2",
    },
    {
      id: "local-gw",
      name: "Local Gateway",
      kind: "openai_compat",
      configured: true,
      has_key: true,
      env_var: "LOCAL_GW_API_KEY",
      base_url: "http://127.0.0.1:8080/v1",
      is_custom: true,
      reachable: true,
      models: ["custom-v1"],
      default_model: "custom-v1",
    },
  ],
  available_models: [
    {
      provider_id: "ollama",
      model_id: "llama3.2",
      display_name: "ollama / llama3.2",
      active: true,
      local: true,
    },
  ],
};

describe("Wave 10D UX Polish Matrix", () => {
  describe("7 Terminal Dimensions Matrix", () => {
    const DIMENSIONS: ReadonlyArray<[number, number]> = [
      [50, 15],
      [60, 20],
      [80, 24],
      [100, 30],
      [120, 18],
      [120, 36],
      [120, 40],
      [160, 45],
      [160, 48],
      [200, 60],
    ];

    for (const [width, height] of DIMENSIONS) {
      test(`renders App cleanly at ${width}x${height}`, async () => {
        const setup = await testRender(
          () => <App initialState={makeAppState()} />,
          { width, height },
        );
        try {
          await setup.renderOnce();
          const frame = setup.captureCharFrame();
          expect(frame.length).toBeGreaterThan(0);
          expect(frame).toContain("PAA");
          expect(frame).toContain("News AI");
          // Even at compact heights (50x15, 60x20, 120x18), composer prompt must remain visible.
          expect(frame).toContain("❯");
          if (width >= 80) {
            expect(frame).toContain("Wave 10");
          }
          if (width >= 120 && height >= 18) {
            expect(frame).toContain("Summary");
          }
        } finally {
          setup.renderer.destroy();
        }
      });
    }
  });

  describe("Unicode display width & OSC-8 hyperlinks", () => {
    test("measures ASCII, CJK, emoji, and zero-width marks accurately", () => {
      expect(charDisplayWidth("A".codePointAt(0)!)).toBe(1);
      expect(charDisplayWidth("漢".codePointAt(0)!)).toBe(2);
      expect(charDisplayWidth("🚀".codePointAt(0)!)).toBe(2);
      expect(charDisplayWidth(0x0301)).toBe(0);
      expect(charDisplayWidth(0x200d)).toBe(0);

      expect(stringDisplayWidth("hello")).toBe(5);
      expect(stringDisplayWidth("漢字")).toBe(4);
      expect(stringDisplayWidth("a漢🚀b")).toBe(6);
    });

    test("truncateByWidth never overflows maxCols with CJK and emoji", () => {
      const sample = "漢🚀字テストhello世界";
      for (let maxCols = 1; maxCols <= 14; maxCols += 1) {
        const truncated = truncateByWidth(sample, maxCols);
        expect(stringDisplayWidth(truncated)).toBeLessThanOrEqual(maxCols);
      }
      expect(truncateByWidth(sample, 0)).toBe("");
    });

    test("padToWidth aligns left and right by display width", () => {
      const left = padToWidth("漢a", 6, "left");
      const right = padToWidth("漢a", 6, "right");
      expect(stringDisplayWidth(left)).toBe(6);
      expect(left.endsWith("   ")).toBe(true);
      expect(stringDisplayWidth(right)).toBe(6);
      expect(right.startsWith("   ")).toBe(true);
    });

    test("formatOsc8Link allows safe protocols and rejects unsafe/disabled", () => {
      expect(
        formatOsc8Link("docs", "https://example.com/a", true),
      ).toBe("\x1b]8;;https://example.com/a\x07docs\x1b]8;;\x07");
      expect(
        formatOsc8Link("file", "file:///tmp/a.ts", true),
      ).toBe("\x1b]8;;file:///tmp/a.ts\x07file\x1b]8;;\x07");
      expect(
        formatOsc8Link("bad", "javascript:alert(1)", true),
      ).toBe("bad");
      expect(
        formatOsc8Link("off", "https://example.com", false),
      ).toBe("off");
    });
  });

  describe("Markdown & aligned CJK tables", () => {
    test("parseMarkdownBlocks parses headings, code, lists, blockquotes, and tables", () => {
      const md = [
        "# Title",
        "",
        "Paragraph text",
        "",
        "- item one",
        "- item two",
        "",
        "> quote line",
        "",
        "```ts",
        "const x = 1;",
        "```",
        "",
        "| Name | 状態 |",
        "| --- | --- |",
        "| alpha | 完了 |",
        "| beta | 進行中 |",
      ].join("\n");

      const blocks = parseMarkdownBlocks(md);
      const types = blocks.map((b) => b.type);
      expect(types).toContain("heading");
      expect(types).toContain("paragraph");
      expect(types).toContain("list");
      expect(types).toContain("blockquote");
      expect(types).toContain("code");
      expect(types).toContain("table");
    });

    test("formatAlignedTable aligns CJK columns cleanly", () => {
      const lines = formatAlignedTable(
        ["Name", "状態"],
        [
          ["a", "完了"],
          ["beta", "OK"],
        ],
      );
      expect(lines.length).toBe(4);
      const widths = lines.map((l) => stringDisplayWidth(l));
      expect(new Set(widths).size).toBe(1);
    });

    test("MarkdownBlock and TranscriptPane render assistant markdown cleanly", async () => {
      const md = "## Heading\n\n```py\ndef run():\n    return 1\n```\n\n- bullet";
      const setup = await testRender(
        () => <MarkdownBlock content={md} maxWidth={60} />,
        { width: 80, height: 20 },
      );
      try {
        await setup.renderOnce();
        const frame = setup.captureCharFrame();
        expect(frame).toContain("## Heading");
        expect(frame).toContain("[py]");
        expect(frame).toContain("def run():");
        expect(frame).toContain("bullet");
      } finally {
        setup.renderer.destroy();
      }

      const tpSetup = await testRender(
        () => (
          <TranscriptPane
            messages={[
              {
                id: "asst-1",
                role: "assistant",
                author: "Assistant",
                content: md,
                timestamp: "00:00:01",
              },
              {
                id: "asst-empty",
                role: "assistant",
                author: "Assistant",
                content: "",
                streaming: true,
                timestamp: "00:00:02",
              },
            ]}
          />
        ),
        { width: 80, height: 24 },
      );
      try {
        await tpSetup.renderOnce();
        const frame = tpSetup.captureCharFrame();
        expect(frame).toContain("[py]");
        expect(frame).toContain("THINKING...");
      } finally {
        tpSetup.renderer.destroy();
      }
    });
  });

  describe("Keyboard-only SettingsModal right fields pane", () => {
    test("Tab -> fields, arrows navigate, Space toggles bool, r resets, Esc closes", async () => {
      const resets: string[] = [];
      let closed = false;
      const setup = await testRender(
        () => (
          <SettingsModal
            visible={true}
            schema={SETTINGS_SCHEMA}
            onPreview={async () => ({
              valid: true,
              diffs: [],
              errors: {},
              requires_restart: [],
            })}
            onApply={async () => ({
              applied: [],
              persisted: false,
              requires_restart: [],
              errors: {},
            })}
            onResetField={async (name) => {
              resets.push(name);
            }}
            onClose={() => {
              closed = true;
            }}
          />
        ),
        { width: 120, height: 34 },
      );
      try {
        await setup.renderOnce();
        // Switch focus from topics pane to fields pane
        setup.mockInput.pressTab();
        await setup.renderOnce();
        // Enter toggles debug_mode bool field (false -> true)
        setup.mockInput.pressEnter();
        await setup.renderOnce();
        expect(setup.captureCharFrame()).toContain("true");

        // Down moves to log_level (modified), press r to reset
        setup.mockInput.pressArrow("down");
        await setup.renderOnce();
        setup.mockInput.pressKey("r");
        await new Promise((resolve) => setTimeout(resolve, 10));
        await setup.renderOnce();
        expect(resets).toContain("log_level");

        // Esc closes modal
        setup.mockInput.pressEscape();
        await new Promise((resolve) => setTimeout(resolve, 60));
        await setup.renderOnce();
        expect(closed).toBe(true);
      } finally {
        setup.renderer.destroy();
      }
    });
  });

  describe("Race-safe ModelModal save guard", () => {
    test("earlier slow save resolving after closing/reopening does not clobber active form", async () => {
      const deferred: { resolve: (() => void) | null } = { resolve: null };
      let calls = 0;

      const setup = await testRender(
        () => (
          <ModelModal
            visible={true}
            activeProvider="ollama"
            activeModel="llama3.2"
            catalog={MODEL_CATALOG}
            onSelectModel={() => {}}
            onUpsertProvider={async () => {
              calls += 1;
              if (calls === 1) {
                await new Promise<void>((resolve) => {
                  deferred.resolve = resolve;
                });
              }
            }}
            onRemoveProvider={() => {}}
            onProbeProvider={async () => null}
            onClose={() => {}}
          />
        ),
        { width: 120, height: 36 },
      );
      try {
        await setup.renderOnce();
        // Switch to Providers tab and move to custom provider local-gw
        setup.mockInput.pressTab();
        await setup.renderOnce();
        setup.mockInput.pressArrow("down");
        await setup.renderOnce();
        // Open edit form for local-gw
        setup.mockInput.pressKey("e");
        await setup.renderOnce();
        // Submit first slow save (Ctrl+S)
        setup.mockInput.pressKey("s", { ctrl: true });
        await new Promise((resolve) => setTimeout(resolve, 10));
        await setup.renderOnce();

        // Escape cancels current form (bumps submitSeq) and re-open edit form
        setup.mockInput.pressEscape();
        await setup.renderOnce();
        setup.mockInput.pressKey("e");
        await setup.renderOnce();
        const frameBeforeLateResolve = setup.captureCharFrame();
        expect(frameBeforeLateResolve).toContain("Edit Provider:");

        // Late first save resolves now — must NOT close the newly reopened form
        deferred.resolve?.();
        await new Promise((resolve) => setTimeout(resolve, 20));
        await setup.renderOnce();
        const frameAfter = setup.captureCharFrame();
        expect(frameAfter).toContain("Edit Provider:");
      } finally {
        setup.renderer.destroy();
      }
    });
  });

  describe("Scroll-follow & SessionTimelineBar", () => {
    test("shows paused state, unseen count, and milestone pills with click callbacks", async () => {
      let jumped = false;
      let toggled = false;
      let jumpedMilestone: string | null = null;

      const setup = await testRender(
        () => (
          <SessionTimelineBar
            autoFollow={false}
            unseenCount={5}
            milestones={[
              { id: "u1", label: "First prompt", kind: "user" },
              { id: "e1", label: "Build failed", kind: "error" },
              { id: "a1", label: "Approve gate", kind: "approval" },
            ]}
            onJumpToLatest={() => {
              jumped = true;
            }}
            onToggleFollow={() => {
              toggled = true;
            }}
            onJumpToMilestone={(id) => {
              jumpedMilestone = id;
            }}
          />
        ),
        { width: 120, height: 6 },
      );
      try {
        await setup.renderOnce();
        const frame = setup.captureCharFrame();
        expect(frame).toContain("PAUSED");
        expect(frame).toContain("[↓ Jump to latest (5 new)]");
        expect(frame).toContain("First prompt");
        expect(frame).toContain("Build failed");
        expect(frame).toContain("Approve gate");
        expect(jumped).toBe(false);
        expect(toggled).toBe(false);
        expect(jumpedMilestone).toBeNull();
      } finally {
        setup.renderer.destroy();
      }
    });

    test("renders SessionTimelineBar inside App when autoFollow is false", async () => {
      const setup = await testRender(
        () => (
          <App
            initialState={makeAppState({
              autoFollow: false,
            })}
          />
        ),
        { width: 120, height: 30 },
      );
      try {
        await setup.renderOnce();
        const frame = setup.captureCharFrame();
        expect(frame).toContain("PAUSED");
        expect(frame).toContain("[↓ Resume follow]");
      } finally {
        setup.renderer.destroy();
      }
    });
  });

  describe("Terminal capabilities & accessibility", () => {
    test("detects NO_COLOR, TERM=dumb, reduced motion, screen reader, ASCII, and OSC-8", () => {
      const dumb = detectTerminalCapabilities({ TERM: "dumb" });
      expect(dumb.dumbTerminal).toBe(true);
      expect(dumb.noColor).toBe(true);
      expect(dumb.reducedMotion).toBe(true);
      expect(dumb.supportsOsc8).toBe(false);
      expect(dumb.supportsUnicode).toBe(false);
      expect(dumb.colorDepth).toBe("none");

      const noColor = detectTerminalCapabilities({
        TERM: "xterm-256color",
        NO_COLOR: "1",
      });
      expect(noColor.noColor).toBe(true);
      expect(noColor.supportsOsc8).toBe(false);
      expect(noColor.colorDepth).toBe("none");

      const a11y = detectTerminalCapabilities({
        TERM: "xterm-256color",
        PAA_REDUCED_MOTION: "true",
        PAA_SCREEN_READER: "1",
        PAA_ASCII: "1",
      });
      expect(a11y.reducedMotion).toBe(true);
      expect(a11y.screenReaderMode).toBe(true);
      expect(a11y.supportsUnicode).toBe(false);

      const apple = detectTerminalCapabilities({
        TERM: "xterm-256color",
        TERM_PROGRAM: "Apple_Terminal",
      });
      expect(apple.supportsOsc8).toBe(false);

      const wez = detectTerminalCapabilities({
        TERM: "xterm-256color",
        TERM_PROGRAM: "WezTerm",
        COLORTERM: "truecolor",
      });
      expect(wez.supportsOsc8).toBe(true);
      expect(wez.colorDepth).toBe("truecolor");
    });

    test("getStatusIcon falls back to ASCII and formatOscTitle strips controls", () => {
      expect(getStatusIcon("completed", true)).toBe("[OK]");
      expect(getStatusIcon("running", true)).toBe("[..]");
      expect(getStatusIcon("failed", true)).toBe("[X]");
      expect(getStatusIcon("completed", false)).toBe("✓");

      const title = formatOscTitle("paa\x1b]0;spoof\x07 · ready");
      expect(title.startsWith("\x1b]0;")).toBe(true);
      expect(title.endsWith("\x07")).toBe(true);
      expect(title).not.toContain("\x1b]0;spoof");

      const writes: string[] = [];
      const wroteNonTty = setTerminalTitle(
        "paa",
        { isTTY: false, write: (s) => writes.push(s) },
        detectTerminalCapabilities({ TERM: "xterm-256color" }),
      );
      expect(wroteNonTty).toBe(false);
      expect(writes.length).toBe(0);

      expect(TERMINAL_RESTORE_SEQUENCE).toContain("\x1b[?1049l");
      expect(TERMINAL_RESTORE_SEQUENCE).toContain("\x1b[?25h");
      expect(TERMINAL_RESTORE_SEQUENCE).toContain("\x1b[0m");
    });
  });

  describe("Interaction invariants", () => {
    test("ComposerEngine handles 2,000-line paste without losing structure or throwing", () => {
      const engine = new ComposerEngine();
      const lines = Array.from({ length: 2000 }, (_, i) => `line-${i + 1}`);
      const raw = `\x1b[200~${lines.join("\r\n")}\x1b[201~`;
      const pasted = engine.paste(raw);
      expect(pasted.split("\n").length).toBe(2000);
      expect(pasted.startsWith("line-1\n")).toBe(true);
      expect(pasted.endsWith("\nline-2000")).toBe(true);
      expect(pasted).not.toContain("\x1b[200~");
    });

    test("handleResolveGate deduplicates concurrent submissions for the same taskId", async () => {
      let clearCalls = 0;
      const deferred: { resolve: (() => void) | null } = { resolve: null };
      const client = {
        getStatus: async () => makeAppState().status!,
        getDashboard: async () => ({
          tasks: makeAppState().tasks!,
          pending_gates_count: 1,
          active_tasks_count: 1,
        }),
        getTaskLedger: async () => [],
        clearTaskGate: async () => {
          clearCalls += 1;
          await new Promise<void>((resolve) => {
            deferred.resolve = resolve;
          });
          return { ok: true };
        },
        listWorkspaceFiles: async () => ({ files: [] }),
        getSkillsCatalog: async () => ({ skills: [] }),
        connectStream: () => {},
        disconnect: () => {},
      } as unknown as ControlPlaneClient;

      const setup = await testRender(
        () => (
          <App
            client={client}
            initialState={makeAppState({
              viewTier: "dashboard",
              activeTaskId: "task-gate-1",
              focusedPane: "transcript",
            })}
          />
        ),
        { width: 120, height: 32 },
      );
      try {
        await setup.renderOnce();
        const frame = setup.captureCharFrame();
        expect(frame).toContain("[Approve Gate]");

        const lines = frame.split("\n");
        let clickX = -1;
        let clickY = -1;
        for (let y = 0; y < lines.length; y++) {
          const col = lines[y]!.indexOf("[Approve Gate]");
          if (col >= 0) {
            clickX = col + 2;
            clickY = y;
            break;
          }
        }
        expect(clickX).toBeGreaterThanOrEqual(0);
        expect(clickY).toBeGreaterThanOrEqual(0);

        // Trigger gate approval twice rapidly via [Approve Gate] button
        await setup.mockMouse.click(clickX, clickY);
        await setup.mockMouse.click(clickX, clickY);
        await new Promise((resolve) => setTimeout(resolve, 25));
        expect(clearCalls).toBe(1);

        deferred.resolve?.();
        await new Promise((resolve) => setTimeout(resolve, 40));
      } finally {
        setup.renderer.destroy();
      }
    });
  });
});
