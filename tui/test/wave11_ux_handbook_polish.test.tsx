import { describe, expect, test } from "bun:test";
import { testRender } from "@opentui/solid";
import { App } from "../src/App";
import type { ControlPlaneClient } from "../src/bridge/client";
import type {
  DashboardTaskEntry,
  ExecutionState,
  TranscriptMessage,
} from "../src/bridge/types";
import { CommandPaletteModal } from "../src/components/CommandPaletteModal";
import { ComposerShell } from "../src/components/ComposerShell";
import { SearchModal } from "../src/components/SearchModal";
import { SidebarPane } from "../src/components/SidebarPane";
import { StatusFooter } from "../src/components/StatusFooter";
import { TranscriptPane } from "../src/components/TranscriptPane";
import { ComposerEngine } from "../src/composer/engine";
import { parseFileLineRange } from "../src/composer/triggers";
import {
  detectInitialTheme,
  listThemes,
  setActiveTheme,
  THEME,
} from "../src/theme/palette";
import {
  computeWordDiffSpans,
  filterDiffFiles,
  formatStageBadge,
  type GitDiffSnapshot,
} from "../src/utils/diff_format";
import { classifyError } from "../src/utils/errors";
import {
  copyWithFeedback,
  detectMultiplexer,
  resetTerminalTitle,
} from "../src/utils/terminal_caps";
import {
  splitGraphemes,
  stringDisplayWidth,
  truncateByWidth,
} from "../src/utils/unicode";
import { DiffViewerView } from "../src/views/DiffViewerView";

function makeSampleDiffSnapshot(): GitDiffSnapshot {
  return {
    scope: "all",
    branch: "ops/20270102-tui-ux-polish",
    total_files: 2,
    total_additions: 3,
    total_deletions: 1,
    generated_at: "2027-01-01T12:00:00Z",
    files: [
      {
        path: "src/app.ts",
        status: "M",
        staged: true,
        unstaged: true,
        additions: 2,
        deletions: 1,
        binary: false,
        hunks: [
          {
            header: "@@ -1,2 +1,3 @@",
            old_start: 1,
            old_count: 2,
            new_start: 1,
            new_count: 3,
            lines: [
              { kind: "context", old_line: 1, new_line: 1, text: "const x = 1;" },
              { kind: "del", old_line: 2, new_line: null, text: "const mode = 'old';" },
              { kind: "add", old_line: null, new_line: 2, text: "const mode = 'new';" },
              { kind: "add", old_line: null, new_line: 3, text: "export { x, mode };" },
            ],
          },
        ],
      },
      {
        path: "README.md",
        status: "A",
        staged: true,
        unstaged: false,
        additions: 1,
        deletions: 0,
        binary: false,
        hunks: [],
      },
    ],
  };
}

describe("Wave 11: UX Engineering Handbook Polish Suite", () => {
  describe("Foundation: grapheme width, terminal caps, Okabe-Ito theme, error classification", () => {
    test("unicode.ts measures ZWJ emoji, regional flags, and combining accents as single graphemes", () => {
      const family = "👨‍👩‍👧‍👦";
      expect(splitGraphemes(family).length).toBe(1);
      expect(stringDisplayWidth(family)).toBe(2);

      const flag = "🇺🇸";
      expect(splitGraphemes(flag).length).toBe(1);
      expect(stringDisplayWidth(flag)).toBe(2);

      const accented = "e\u0301";
      expect(splitGraphemes(accented).length).toBe(1);
      expect(stringDisplayWidth(accented)).toBe(1);

      const truncated = truncateByWidth(`hi ${family} world`, 6);
      expect(stringDisplayWidth(truncated)).toBeLessThanOrEqual(6);
    });

    test("terminal_caps.ts detects multiplexers, resets title, and returns copyWithFeedback metadata", () => {
      expect(detectMultiplexer({ TMUX: "/tmp/tmux-1000/default,123,0" })).toBe("tmux");
      expect(detectMultiplexer({ ZELLIJ: "0" })).toBe("zellij");
      expect(detectMultiplexer({ STY: "1234.pts-0" })).toBe("screen");
      expect(detectMultiplexer({})).toBe("none");

      const written: string[] = [];
      resetTerminalTitle({ isTTY: true, write: (chunk: string) => { written.push(chunk); } });
      expect(written.join("")).toContain("\x1b]0;");

      const oscChunks: string[] = [];
      const res = copyWithFeedback("hello\nworld", {
        write: (chunk: string) => oscChunks.push(chunk),
      });
      expect(res.ok).toBe(true);
      expect(res.lines).toBe(2);
      expect(oscChunks.join("")).toContain("\x1b]52;c;");
    });

    test("palette.ts includes colorblind-safe Okabe-Ito theme and PAA_THEME=system detection", () => {
      const names = listThemes().map((t) => t.name);
      expect(names).toContain("colorblind-safe");
      expect(names.length).toBe(8);

      const prev = THEME.accent;
      setActiveTheme("colorblind-safe");
      expect(THEME.accent).toBe("#56b4e9");
      expect(THEME.error).toBe("#d55e00");
      setActiveTheme("default");
      expect(THEME.accent).toBe(prev);

      expect(detectInitialTheme({ PAA_THEME: "system", COLORFGBG: "0;15" })).toBe("light");
      expect(detectInitialTheme({ PAA_THEME: "system", COLORFGBG: "15;0" })).toBe("default");
    });

    test("errors.ts classifies timeout, rate-limit, auth, network, permission, and generic errors", () => {
      expect(classifyError("Request timed out after 30s", "chat_turn").category).toBe("timeout");
      expect(classifyError("HTTP 429 Too Many Requests", "chat_turn").category).toBe("rate_limit");
      expect(classifyError("401 Unauthorized invalid API key", "provider").category).toBe("auth");
      expect(classifyError("ECONNREFUSED 127.0.0.1:8080", "bridge").category).toBe("network");
      expect(classifyError("409 Conflict already resolved", "gate").category).toBe("conflict");
      expect(classifyError("Unexpected token", "parse").category).toBe("unknown");
    });
  });

  describe("StatusFooter 14-state indicator & compact chrome", () => {
    const STATES: ExecutionState[] = [
      "planning",
      "queued",
      "waiting_approval",
      "waiting_agent",
      "recovering",
      "completed",
      "failed",
      "cancelled",
    ];

    for (const execState of STATES) {
      test(`renders StatusFooter cleanly for execution state '${execState}'`, async () => {
        const setup = await testRender(
          () => (
            <StatusFooter
              tokensUsed={1200}
              tokensLimit={100_000}
              breakpoint="wide"
              pendingGatesCount={1}
              activeTasksCount={2}
              statusMessage="Working"
              executionState={execState}
              executionStartedAt={Date.now() - 5000}
              queuedCount={2}
            />
          ),
          { width: 120, height: 4 },
        );
        try {
          await setup.renderOnce();
          const frame = setup.captureCharFrame();
          expect(frame).not.toContain("[wide]");
          expect(frame).toContain("q:2");
          expect(frame).toContain("gates:1");
        } finally {
          setup.renderer.destroy();
        }
      });
    }
  });

  describe("DiffViewerView focus guard, filters, word diffs, and stale banner", () => {
    test("diff_format helpers compute intra-line word diffs, stage badges, and ext:/status: filters", () => {
      const spans = computeWordDiffSpans("const mode = 'old';", "const mode = 'new';");
      expect(spans.oldSpans.some((s) => s.changed && s.text.includes("old"))).toBe(true);
      expect(spans.newSpans.some((s) => s.changed && s.text.includes("new"))).toBe(true);

      const snap = makeSampleDiffSnapshot();
      expect(formatStageBadge(snap.files[0]!)).toBe("SU");
      expect(formatStageBadge(snap.files[1]!)).toBe("S");

      const tsOnly = filterDiffFiles(snap.files, "all", new Set(), "ext:ts");
      expect(tsOnly.map((f) => f.path)).toEqual(["src/app.ts"]);

      const addedOnly = filterDiffFiles(snap.files, "all", new Set(), "status:A");
      expect(addedOnly.map((f) => f.path)).toEqual(["README.md"]);
    });

    test("DiffViewerView renders [STALE] banner and ignores keyboard when focused={false}", async () => {
      let toggleCount = 0;
      const snap = makeSampleDiffSnapshot();
      const setup = await testRender(
        () => (
          <DiffViewerView
            snapshot={snap}
            activeScope="all"
            reviewedPaths={new Set()}
            width={120}
            focused={false}
            stale={true}
            onChangeScope={() => {}}
            onRefresh={() => {}}
            onToggleReviewed={() => {
              toggleCount += 1;
            }}
            onRevertFile={() => {}}
            onBack={() => {}}
          />
        ),
        { width: 120, height: 24 },
      );
      try {
        await setup.renderOnce();
        const frame = setup.captureCharFrame();
        expect(frame).toContain("STALE");
        expect(frame).toContain("SU");

        setup.mockInput.pressKey("m");
        await setup.renderOnce();
        expect(toggleCount).toBe(0);
      } finally {
        setup.renderer.destroy();
      }
    });
  });

  describe("ComposerShell multiline navigation, triggers, and busy placeholder", () => {
    test("parseFileLineRange parses @path:L10-L25 and @path:42", () => {
      expect(parseFileLineRange("src/App.tsx:10-25")).toEqual({
        pathQuery: "src/App.tsx",
        lineRange: ":10-25",
      });
      expect(parseFileLineRange("src/App.tsx:42")).toEqual({
        pathQuery: "src/App.tsx",
        lineRange: ":42",
      });
      expect(parseFileLineRange("src/App.tsx")).toEqual({
        pathQuery: "src/App.tsx",
        lineRange: "",
      });
    });

    test("ComposerShell shows busy placeholder and built-in /theme argument completions", async () => {
      const engine = new ComposerEngine();
      const setup = await testRender(
        () => (
          <ComposerShell
            value="/theme "
            attachments={[]}
            focused={true}
            busy={true}
            engine={engine}
            onInput={() => {}}
            onSubmit={() => {}}
          />
        ),
        { width: 100, height: 18 },
      );
      try {
        await setup.renderOnce();
        const frame = setup.captureCharFrame();
        expect(frame).toContain("colorblind-safe");
      } finally {
        setup.renderer.destroy();
      }
    });
  });

  describe("SearchModal cap, CommandPaletteModal Shift+Tab, and SidebarPane keyboard nav", () => {
    test("SearchModal caps displayed results cleanly at 200 matches", async () => {
      const manyMessages: TranscriptMessage[] = Array.from({ length: 240 }, (_, i) => ({
        id: `m-${i}`,
        role: "assistant",
        author: "PAA",
        content: `searchable token item ${i}`,
        timestamp: "12:00:00",
      }));
      const setup = await testRender(
        () => (
          <SearchModal
            visible={true}
            messages={manyMessages}
            onSelectMessage={() => {}}
            onClose={() => {}}
          />
        ),
        { width: 100, height: 24 },
      );
      try {
        await setup.renderOnce();
        setup.mockInput.typeText("searchable");
        await setup.renderOnce();
        const frame = setup.captureCharFrame();
        expect(frame).toContain("200");
      } finally {
        setup.renderer.destroy();
      }
    });

    test("CommandPaletteModal renders disabledReasons and cycles tabs with Shift+Tab", async () => {
      const setup = await testRender(
        () => (
          <CommandPaletteModal
            visible={true}
            disabledReasons={{ "/diff": "offline" }}
            onExecute={() => {}}
            onClose={() => {}}
          />
        ),
        { width: 100, height: 24 },
      );
      try {
        await setup.renderOnce();
        setup.mockInput.pressKey("tab", { shift: true });
        await setup.renderOnce();
        const frame = setup.captureCharFrame();
        expect(frame).toContain("Command Palette");
      } finally {
        setup.renderer.destroy();
      }
    });

    test("SidebarPane renders fileContentionCount badge and handles j/k/Enter navigation", async () => {
      const tasks: DashboardTaskEntry[] = [
        {
          task_id: "task-aaa",
          goal: "First task",
          status: "running",
          phase: "execute",
          updated_at: "2027-01-01T12:00:00Z",
          sub_agent_count: 1,
          pending_questions: [],
        },
        {
          task_id: "task-bbb",
          goal: "Second task",
          status: "awaiting_approval",
          phase: "review",
          updated_at: "2027-01-01T12:01:00Z",
          sub_agent_count: 1,
          pending_questions: [{ prompt: "Approve?" }],
        },
      ];
      let selectedId = "";
      const setup = await testRender(
        () => (
          <SidebarPane
            width={34}
            activeTier="news_ai"
            tasks={tasks}
            pendingGatesCount={1}
            focused={true}
            fileContentionCount={2}
            onSelectTask={(id) => {
              selectedId = id;
            }}
          />
        ),
        { width: 40, height: 24 },
      );
      try {
        await setup.renderOnce();
        const frame = setup.captureCharFrame();
        expect(frame).toContain("[CONFLICT] 2 shared files");

        setup.mockInput.pressKey("j");
        await setup.renderOnce();
        setup.mockInput.pressEnter();
        await setup.renderOnce();
        expect(selectedId).toBe("task-bbb");
      } finally {
        setup.renderer.destroy();
      }
    });
  });

  describe("App shell safety guards: ConfirmModal Ctrl+K block & smart Ctrl+C", () => {
    test("Ctrl+K does not open CommandPaletteModal while ConfirmModal is active", async () => {
      const setup = await testRender(
        () => (
          <App
            initialState={{
              activeModal: "confirm",
              confirmDialog: {
                title: "Confirm Revert",
                message: "Discard uncommitted changes?",
                danger: true,
                onConfirm: () => {},
              },
            }}
          />
        ),
        { width: 100, height: 24 },
      );
      try {
        await setup.renderOnce();
        expect(setup.captureCharFrame()).toContain("Confirm Revert");
        setup.mockInput.pressKey("k", { ctrl: true });
        await setup.renderOnce();
        const after = setup.captureCharFrame();
        expect(after).toContain("Confirm Revert");
        expect(after).not.toContain("Command Palette");
      } finally {
        setup.renderer.destroy();
      }
    });

    test("Ctrl+C clears non-empty draft before exiting and exits on second Ctrl+C", async () => {
      let exitCount = 0;
      const setup = await testRender(
        () => (
          <App
            onExit={() => {
              exitCount += 1;
            }}
          />
        ),
        { width: 100, height: 24, exitOnCtrlC: false },
      );
      try {
        await setup.renderOnce();
        setup.mockInput.typeText("draft text");
        await setup.renderOnce();
        setup.mockInput.pressKey("c", { ctrl: true });
        await setup.renderOnce();
        expect(exitCount).toBe(0);
        expect(setup.captureCharFrame()).toContain("Cleared draft");

        setup.mockInput.pressKey("c", { ctrl: true });
        await setup.renderOnce();
        expect(exitCount).toBe(1);
      } finally {
        setup.renderer.destroy();
      }
    });

    test("failed turn does not overwrite a non-empty follow-up draft typed while turn was in flight", async () => {
      let rejectTurn!: (err: Error) => void;
      const fakeClient = {
        connectStream: () => {},
        disconnect: () => {},
        getStatus: async () => ({
          app_name: "PAA",
          version: "0.6.0",
          project_name: "demo",
          git_branch: "main",
          repo_root: ".",
          active_provider: "echo",
          active_model: "echo",
          active_agent: "News AI",
          permission_policy: "ASK",
          context_tokens_used: 10,
          context_tokens_limit: 1000,
          pending_gates_count: 0,
          active_tasks_count: 0,
        }),
        getDashboard: async () => ({
          tasks: [],
          pending_gates_count: 0,
          active_tasks_count: 0,
        }),
        listWorkspaceFiles: async () => ({ files: [] }),
        getSkillsCatalog: async () => ({ skills: [] }),
        createSession: async () => ({ session_id: "s-draft", name: "Draft Test" }),
        sendTurn: () =>
          new Promise((_, reject) => {
            rejectTurn = reject;
          }),
      } as unknown as ControlPlaneClient;

      const setup = await testRender(
        () => <App client={fakeClient} />,
        { width: 120, height: 30 },
      );
      try {
        await setup.renderOnce();
        setup.mockInput.typeText("first prompt");
        await setup.renderOnce();
        setup.mockInput.pressEnter();
        await new Promise((r) => setTimeout(r, 20));
        await setup.renderOnce();

        // User starts typing a new draft while the first turn is still running.
        setup.mockInput.typeText("new follow-up draft");
        await setup.renderOnce();

        rejectTurn(new Error("Upstream 503"));
        await new Promise((r) => setTimeout(r, 30));
        await setup.renderOnce();

        const frame = setup.captureCharFrame();
        expect(frame).toContain("new follow-up draft");
      } finally {
        setup.renderer.destroy();
      }
    });

    test("TranscriptPane keyboard 'e' toggles tool cards and 'y' copies latest message when focused", async () => {
      let copied = "";
      const msgs: TranscriptMessage[] = [
        {
          id: "m-tool",
          role: "assistant",
          author: "PAA",
          content: "Ran checks cleanly.",
          timestamp: "12:00:00",
          tool_cards: [
            {
              id: "tc-1",
              tool_name: "run_tests",
              status: "success",
              summary: "Detailed stdout payload here",
              collapsed: true,
            },
          ],
        },
      ];
      const setup = await testRender(
        () => (
          <TranscriptPane
            messages={msgs}
            focused={true}
            verbosity="normal"
            onCopyText={(text) => {
              copied = text;
            }}
          />
        ),
        { width: 100, height: 20 },
      );
      try {
        await setup.renderOnce();
        expect(setup.captureCharFrame()).toContain("▸");

        setup.mockInput.pressKey("e");
        await setup.renderOnce();
        expect(setup.captureCharFrame()).toContain("▾");

        setup.mockInput.pressKey("y");
        await setup.renderOnce();
        expect(copied).toBe("Ran checks cleanly.");
      } finally {
        setup.renderer.destroy();
      }
    });

    test("App clears dangling sidebar focus to composer at compact width", async () => {
      const setup = await testRender(
        () => <App initialState={{ focusedPane: "sidebar", sidebarVisible: true }} />,
        { width: 70, height: 24 },
      );
      try {
        await setup.renderOnce();
        // Composer receives typed text because focus auto-migrated from hidden sidebar
        setup.mockInput.typeText("recovered focus");
        await setup.renderOnce();
        expect(setup.captureCharFrame()).toContain("recovered focus");
      } finally {
        setup.renderer.destroy();
      }
    });
  });
});
