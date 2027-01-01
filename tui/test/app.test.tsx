import { describe, expect, test } from "bun:test";
import { testRender } from "@opentui/solid";
import { App } from "../src/App";
import { copyToClipboardOsc52 } from "../src/components/TranscriptPane";
import type { ControlPlaneState } from "../src/state/store";

function makeSampleState(): Partial<ControlPlaneState> {
  return {
    connectionStatus: "connected",
    sessionTitle: "Wave 2 Verification",
    statusMessage: "Ready",
    activeProgress: {
      taskId: "task-1",
      label: "Compiling plan",
      phase: "planning",
      percent: 45,
    },
    attachments: [
      {
        id: "att-1",
        label: "spec.md",
        path: "docs/spec.md",
        kind: "file",
      },
    ],
    tasks: [
      {
        task_id: "task-1",
        goal: "Verify TUI chrome shell",
        phase: "planning",
        status: "running",
        sub_agent_count: 2,
        pending_questions: [],
        updated_at: "2027-01-01T11:00:00Z",
      },
    ],
    messages: [
      {
        id: "msg-1",
        role: "user",
        author: "YOU",
        content: "Summarize the control plane architecture.",
        timestamp: "11:00:01",
      },
      {
        id: "msg-2",
        role: "assistant",
        author: "News AI",
        content: "Here is the multi-pane TUI summary.",
        timestamp: "11:00:03",
        tool_cards: [
          {
            id: "tool-1",
            tool_name: "grep_search",
            status: "success",
            summary: "Matched 4 files in tui/src",
            duration_ms: 42,
            collapsed: true,
          },
        ],
      },
    ],
    status: {
      app_name: "PAA",
      version: "0.1.0",
      connection_status: "connected",
      project_name: "paa-workspace",
      repo_root: "/repo",
      git_branch: "feat/tui",
      active_model: "claude-3.7",
      active_provider: "anthropic",
      active_agent: "News AI",
      permission_policy: "ASK",
      context_tokens_used: 12500,
      context_tokens_limit: 100000,
      pending_gates_count: 2,
      active_tasks_count: 3,
    },
  };
}

describe("App 15-element chrome shell", () => {
  test("renders all 15 chrome elements at wide breakpoint", async () => {
    const setup = await testRender(() => <App initialState={makeSampleState()} />, {
      width: 150,
      height: 40,
    });
    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();

      // (1) Application header + version + connection status
      expect(frame).toContain("PAA");
      expect(frame).toContain("v0.1.0");
      expect(frame).toContain("online");
      // (2) Project indicator
      expect(frame).toContain("paa-workspace");
      // (3) Branch indicator
      expect(frame).toContain("feat/tui");
      // (4) Session title
      expect(frame).toContain("Wave 2 Verification");
      // (5) Model indicator
      expect(frame).toContain("model:claude-3.7");
      // (6) Agent indicator
      expect(frame).toContain("agent:News AI");
      // (7) Permission indicator
      expect(frame).toContain("perm:ASK");
      // (8) Message transcript
      expect(frame).toContain("Summarize the control plane architecture.");
      expect(frame).toContain("Here is the multi-pane TUI summary.");
      // (9) Tool execution card
      expect(frame).toContain("grep_search");
      expect(frame).toContain("42ms");
      // (10) Execution progress strip
      expect(frame).toContain("Compiling plan");
      expect(frame).toContain("45%");
      // (11) Composer multiline input area
      expect(frame).toContain("Ask PAA anything");
      // (12) Attachment control bar
      expect(frame).toContain("spec.md");
      expect(frame).toContain("[+ Attach]");
      // (13) Command hint strip
      expect(frame).toContain("Ctrl+K");
      expect(frame).toContain("Palette");
      // (14) Context meter
      expect(frame).toContain("12.5k/100k");
      expect(frame).toContain("13%");
      // (15) Footer / status line
      expect(frame).toContain("gates:2");
      expect(frame).toContain("tasks:3");
      expect(frame).toContain("verb:normal");
      expect(frame).not.toContain("[wide]");

      // SidebarPane visible at wide width
      expect(frame).toContain("VIEWS");
      expect(frame).toContain("Verify TUI chrome shell");
    } finally {
      await setup.dispose();
    }
  });

  test("hides SidebarPane at compact breakpoint", async () => {
    const setup = await testRender(() => <App initialState={makeSampleState()} />, {
      width: 80,
      height: 30,
    });
    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();

      expect(frame).toContain("PAA");
      expect(frame).toContain("Wave 2 Verification");
      expect(frame).not.toContain("VIEWS");
    } finally {
      await setup.dispose();
    }
  });

  test("copyToClipboardOsc52 writes OSC-52 sequence", () => {
    const originalWrite = process.stdout.write.bind(process.stdout);
    let captured = "";
    process.stdout.write = ((chunk: string | Uint8Array) => {
      captured += typeof chunk === "string" ? chunk : Buffer.from(chunk).toString("utf8");
      return true;
    }) as typeof process.stdout.write;

    try {
      const ok = copyToClipboardOsc52("hello world");
      expect(ok).toBe(true);
      expect(captured).toBe(`\x1b]52;c;${Buffer.from("hello world", "utf8").toString("base64")}\x07`);
    } finally {
      process.stdout.write = originalWrite;
    }
  });
});
