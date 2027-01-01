import { describe, expect, test } from "bun:test";
import { testRender } from "@opentui/solid";
import { ControlPlaneClient } from "../src/bridge/client";
import type { MonitoringSummaryResponse, CompactSessionResponse } from "../src/bridge/types";
import { createControlPlaneStore } from "../src/state/store";
import { ContextCostPanel } from "../src/components/ContextCostPanel";
import { NotificationCenter, type NotificationItem } from "../src/components/NotificationCenter";
import { PromptQueueBar, type QueuedPromptItem } from "../src/components/PromptQueueBar";
import {
  AgentMonitorView,
  type MonitorAgentEntry,
  type MonitorEventEntry,
} from "../src/views/AgentMonitorView";
import { WHICH_KEY_BINDINGS } from "../src/components/WhichKeyOverlay";
import { parseSlashInput } from "../src/commands/registry";
import { App } from "../src/App";

function mockJsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function sampleSummary(): MonitoringSummaryResponse {
  return {
    agents: [
      {
        id: "agent-1",
        name: "Coder Worker",
        status: "running",
        task_id: "task-1234",
        updated_at: "2027-01-01T10:00:00Z",
        pending_gates: [],
      },
      {
        id: "agent-2",
        name: "Release Gate",
        status: "awaiting_approval",
        task_id: "task-5678",
        updated_at: "2027-01-01T10:01:00Z",
        pending_gates: [{ question: "Deploy to prod?" }],
      },
    ],
    processes: [],
    context: {
      estimated_tokens: 12000,
      limit_tokens: 128000,
      utilization_pct: 9.38,
      turn_count: 6,
      compactable: true,
    },
    cost: {
      currency: "USD",
      pricing_known: true,
      estimated_usd: 0.04,
      input_tokens: 8000,
      output_tokens: 4000,
      reported_samples: 2,
      unreported_samples: 0,
      model: "claude-sonnet-4",
    },
    changed_files_count: 3,
    error_count: 1,
    generated_at: "2027-01-01T10:02:00Z",
  };
}

describe("ControlPlaneClient monitoring & compaction endpoints", () => {
  test("getMonitoringSummary sends GET /monitoring/summary with optional session_id", async () => {
    const calls: Array<{ url: string; method: string; auth: string | null }> = [];
    const client = new ControlPlaneClient({
      baseUrl: "http://127.0.0.1:8765/",
      token: "tok-secret",
      fetchImpl: (async (input: RequestInfo | URL, init?: RequestInit) => {
        const headers = new Headers(init?.headers);
        calls.push({
          url: String(input),
          method: init?.method ?? "GET",
          auth: headers.get("Authorization"),
        });
        return mockJsonResponse(sampleSummary());
      }) as typeof fetch,
    });

    const first = await client.getMonitoringSummary();
    expect(first.agents.length).toBe(2);
    expect(calls[0]?.url).toBe("http://127.0.0.1:8765/monitoring/summary");
    expect(calls[0]?.method).toBe("GET");
    expect(calls[0]?.auth).toBe("Bearer tok-secret");

    await client.getMonitoringSummary("sess-abc");
    expect(calls[1]?.url).toBe(
      "http://127.0.0.1:8765/monitoring/summary?session_id=sess-abc",
    );
  });

  test("compactSession sends POST /chat/sessions/{id}/compact with optional keep_recent", async () => {
    const calls: Array<{ url: string; method: string; body: string }> = [];
    const payload: CompactSessionResponse = {
      compacted: true,
      original_turns: 10,
      remaining_turns: 5,
      saved_estimated_chars: 1850,
      summary: "[Compacted summary of 6 earlier turns]",
      turns: [],
    };
    const client = new ControlPlaneClient({
      baseUrl: "http://127.0.0.1:8765",
      token: "tok-123",
      fetchImpl: (async (input: RequestInfo | URL, init?: RequestInit) => {
        calls.push({
          url: String(input),
          method: init?.method ?? "GET",
          body: typeof init?.body === "string" ? init.body : "",
        });
        return mockJsonResponse(payload);
      }) as typeof fetch,
    });

    const res1 = await client.compactSession("sess/with space");
    expect(res1.compacted).toBe(true);
    expect(res1.saved_estimated_chars).toBe(1850);
    expect(calls[0]?.url).toBe(
      "http://127.0.0.1:8765/chat/sessions/sess%2Fwith%20space/compact",
    );
    expect(calls[0]?.method).toBe("POST");
    expect(JSON.parse(calls[0]!.body)).toEqual({});

    await client.compactSession("sess-1", 2);
    expect(JSON.parse(calls[1]!.body)).toEqual({ keep_recent: 2 });
  });
});

describe("store notifications and prompt queue", () => {
  test("notifications push, dismiss, clear, and cap at 50 items", () => {
    const store = createControlPlaneStore();
    expect(store.state.notifications).toEqual([]);

    const n1 = store.pushNotification("info", "First", "detail 1");
    const n2 = store.pushNotification("error", "Second", "detail 2");
    expect(store.state.notifications.length).toBe(2);
    expect(n1.read).toBe(false);

    store.dismissNotification(n1.id);
    expect(store.state.notifications.map((n) => n.id)).toEqual([n2.id]);

    for (let i = 0; i < 60; i++) {
      store.pushNotification("info", `Item ${i}`);
    }
    expect(store.state.notifications.length).toBe(50);
    expect(store.state.notifications[0]?.title).toBe("Item 10");
    expect(store.state.notifications[49]?.title).toBe("Item 59");

    store.clearNotifications();
    expect(store.state.notifications).toEqual([]);
  });

  test("prompt queue supports enqueue, reorder up/down, remove, pop FIFO, and clear", () => {
    const store = createControlPlaneStore();
    expect(store.state.promptQueue).toEqual([]);

    const a = store.enqueuePrompt("alpha");
    const b = store.enqueuePrompt("beta");
    const c = store.enqueuePrompt("gamma");
    expect(store.state.promptQueue.map((q) => q.text)).toEqual([
      "alpha",
      "beta",
      "gamma",
    ]);

    // Move boundary items is a no-op
    store.moveQueuedPrompt(a.id, "up");
    store.moveQueuedPrompt(c.id, "down");
    expect(store.state.promptQueue.map((q) => q.text)).toEqual([
      "alpha",
      "beta",
      "gamma",
    ]);

    // Move beta up -> [beta, alpha, gamma]
    store.moveQueuedPrompt(b.id, "up");
    expect(store.state.promptQueue.map((q) => q.text)).toEqual([
      "beta",
      "alpha",
      "gamma",
    ]);

    // Move beta down -> [alpha, beta, gamma]
    store.moveQueuedPrompt(b.id, "down");
    expect(store.state.promptQueue.map((q) => q.text)).toEqual([
      "alpha",
      "beta",
      "gamma",
    ]);

    store.removeQueuedPrompt(b.id);
    expect(store.state.promptQueue.map((q) => q.text)).toEqual(["alpha", "gamma"]);

    const popped = store.popNextQueuedPrompt();
    expect(popped?.id).toBe(a.id);
    expect(store.state.promptQueue.map((q) => q.text)).toEqual(["gamma"]);

    store.clearPromptQueue();
    expect(store.state.promptQueue).toEqual([]);
    expect(store.popNextQueuedPrompt()).toBeNull();
  });
});

describe("ContextCostPanel", () => {
  test("renders honest Cost: unavailable when estimatedUsd is null", async () => {
    const setup = await testRender(
      () => (
        <ContextCostPanel
          tokensUsed={32000}
          tokensLimit={128000}
          turnsCount={8}
          changedFilesCount={4}
          estimatedUsd={null}
          width={120}
        />
      ),
      { width: 120, height: 10 },
    );
    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).toContain("25%");
      expect(frame).toContain("32k / 128k tokens");
      expect(frame).toContain("Cost: unavailable");
      expect(frame).toContain("Turns: 8");
      expect(frame).toContain("Files: 4");
      expect(frame).toContain("█");
      expect(frame).toContain("░");
    } finally {
      setup.renderer.destroy();
    }
  });

  test("renders formatted numeric cost and [Compact Context] trigger", async () => {
    const setup = await testRender(
      () => (
        <ContextCostPanel
          tokensUsed={64000}
          tokensLimit={128000}
          turnsCount={12}
          changedFilesCount={2}
          estimatedUsd={0.04}
          width={120}
          onCompact={() => {}}
        />
      ),
      { width: 120, height: 10 },
    );
    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).toContain("50%");
      expect(frame).toContain("$0.04 est.");
      expect(frame).toContain("[Compact Context]");
    } finally {
      setup.renderer.destroy();
    }
  });
});

describe("NotificationCenter", () => {
  test("sanitizes ANSI controls, caps inline unread view, and exposes dismiss/clear", async () => {
    const items: NotificationItem[] = [
      {
        id: "n1",
        level: "info",
        title: "Oldest \x1b[31mred\x1b[0m",
        timestamp: "10:00:00",
        read: false,
      },
      {
        id: "n2",
        level: "warning",
        title: "Second alert",
        timestamp: "10:00:01",
        read: false,
      },
      {
        id: "n3",
        level: "success",
        title: "Third alert",
        timestamp: "10:00:02",
        read: false,
      },
      {
        id: "n4",
        level: "error",
        title: "Newest \x1b[32mgreen\x1b[0m",
        detail: "Detail \x1b[1mbold\x1b[0m",
        timestamp: "10:00:03",
        read: false,
      },
    ];
    const setup = await testRender(
      () => (
        <NotificationCenter
          notifications={items}
          mode="inline"
          maxVisible={3}
          onDismiss={() => {}}
          onClearAll={() => {}}
        />
      ),
      { width: 100, height: 20 },
    );
    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).toContain("Alerts (4)");
      expect(frame).toContain("+1 more");
      expect(frame).toContain("[Clear All]");
      expect(frame).toContain("Newest green");
      expect(frame).toContain("Detail bold");
      expect(frame).not.toContain("\x1b[32m");
      expect(frame).not.toContain("\x1b[1m");
      expect(frame).not.toContain("Oldest");
      expect(frame).toContain("[✕]");
    } finally {
      setup.renderer.destroy();
    }
  });
});

describe("PromptQueueBar", () => {
  test("hidden when queue is empty", async () => {
    const setup = await testRender(
      () => (
        <PromptQueueBar
          queue={[]}
          busy={false}
          onMoveUp={() => {}}
          onMoveDown={() => {}}
          onRemove={() => {}}
          onSteerNow={() => {}}
          onClearQueue={() => {}}
        />
      ),
      { width: 100, height: 10 },
    );
    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).not.toContain("QUEUED");
    } finally {
      setup.renderer.destroy();
    }
  });

  test("renders QUEUED (N) badge and item controls when populated", async () => {
    const queue: QueuedPromptItem[] = [
      { id: "q1", text: "First follow-up", createdAt: "10:00:00" },
      { id: "q2", text: "Second follow-up", createdAt: "10:00:01" },
    ];
    const setup = await testRender(
      () => (
        <PromptQueueBar
          queue={queue}
          busy={true}
          onMoveUp={() => {}}
          onMoveDown={() => {}}
          onRemove={() => {}}
          onSteerNow={() => {}}
          onClearQueue={() => {}}
        />
      ),
      { width: 100, height: 12 },
    );
    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).toContain("QUEUED (2)");
      expect(frame).toContain("Waiting for current turn to finish");
      expect(frame).toContain("First follow-up");
      expect(frame).toContain("Second follow-up");
      expect(frame).toContain("[↑]");
      expect(frame).toContain("[↓]");
      expect(frame).toContain("[Steer]");
      expect(frame).toContain("[✕]");
      expect(frame).toContain("[Clear]");
    } finally {
      setup.renderer.destroy();
    }
  });
});

describe("AgentMonitorView", () => {
  test("switches tabs 1/2/3, displays agent badges, empty processes state, errors tab, and Esc back", async () => {
    const agents: MonitorAgentEntry[] = [
      { id: "a1", taskId: "t1", name: "Coder", status: "running" },
      { id: "a2", taskId: "t2", name: "Deployer", status: "awaiting_approval" },
      { id: "a3", taskId: "t3", name: "Tester", status: "failed" },
    ];
    const events: MonitorEventEntry[] = [
      {
        id: "e1",
        level: "error",
        title: "Build failed",
        message: "Exit code 1 in test suite",
        timestamp: "10:05:00",
      },
    ];
    let backCalled = 0;

    const setup = await testRender(
      () => (
        <AgentMonitorView
          agents={agents}
          processes={[]}
          events={events}
          contextStats={{
            tokensUsed: 16000,
            tokensLimit: 128000,
            turnsCount: 6,
            changedFilesCount: 2,
            estimatedUsd: null,
          }}
          width={120}
          onBack={() => {
            backCalled += 1;
          }}
        />
      ),
      { width: 120, height: 30 },
    );
    try {
      await setup.renderOnce();
      let frame = setup.captureCharFrame();
      expect(frame).toContain("AGENT COMMAND CENTER");
      expect(frame).toContain("● RUNNING");
      expect(frame).toContain("⚠ AWAITING APPROVAL");
      expect(frame).toContain("✕ FAILED");

      // Switch to tab 2 (Processes - empty state)
      setup.mockInput.pressKey("2");
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(frame).toContain("No background processes running.");

      // Switch to tab 3 (Errors & Events)
      setup.mockInput.pressKey("3");
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(frame).toContain("Build failed");
      expect(frame).toContain("Exit code 1 in test suite");

      // Press Escape -> onBack
      setup.mockInput.pressEscape();
      await new Promise((r) => setTimeout(r, 30));
      await setup.renderOnce();
      expect(backCalled).toBe(1);
    } finally {
      setup.renderer.destroy();
    }
  });
});

describe("Wave 9C slash commands, leader menu & App integration", () => {
  test("registry exposes /monitor (aliases /agents, /ps), /compact, /queue", () => {
    expect(parseSlashInput("/monitor").matchedDef?.name).toBe("/monitor");
    expect(parseSlashInput("/agents").matchedDef?.name).toBe("/monitor");
    expect(parseSlashInput("/ps").matchedDef?.name).toBe("/monitor");
    expect(parseSlashInput("/compact 2").matchedDef?.name).toBe("/compact");
    expect(parseSlashInput("/compact 2").args).toEqual(["2"]);
    expect(parseSlashInput("/queue clear").matchedDef?.name).toBe("/queue");
    expect(parseSlashInput("/queue clear").args).toEqual(["clear"]);
    expect(WHICH_KEY_BINDINGS.some((b) => b.key === "a")).toBe(true);
  });

  test("App opens AgentMonitorView via /monitor and triggers /compact", async () => {
    let summaryCalls = 0;
    let compactCalls = 0;
    const mockClient = {
      getStatus: async () => ({
        app_name: "PAA",
        version: "0.1.0",
        connection_status: "connected",
        project_name: "repo",
        repo_root: "/tmp/repo",
        git_branch: "main",
        active_model: "claude-sonnet-4",
        active_provider: "anthropic",
        active_agent: "News AI",
        permission_policy: "ASK",
        context_tokens_used: 12000,
        context_tokens_limit: 128000,
        pending_gates_count: 0,
        active_tasks_count: 1,
      }),
      getDashboard: async () => ({ tasks: [] }),
      listOpenGates: async () => [],
      listWorkspaceFiles: async () => ({ files: [] }),
      getSkillsCatalog: async () => ({ skills: [] }),
      getMonitoringSummary: async () => {
        summaryCalls += 1;
        return sampleSummary();
      },
      compactSession: async () => {
        compactCalls += 1;
        return {
          compacted: true,
          original_turns: 8,
          remaining_turns: 4,
          saved_estimated_chars: 1234,
          summary: "[Compacted summary]",
          turns: [],
        };
      },
      connectStream: () => {},
      disconnect: () => {},
    } as unknown as ControlPlaneClient;

    const setup = await testRender(
      () => (
        <App
          client={mockClient}
          initialState={{ sessionId: "sess-test-1" }}
        />
      ),
      { width: 120, height: 34 },
    );
    try {
      await setup.renderOnce();
      setup.mockInput.typeText("/monitor");
      setup.mockInput.pressEnter();
      await new Promise((r) => setTimeout(r, 40));
      await setup.renderOnce();

      const frame = setup.captureCharFrame();
      expect(summaryCalls).toBeGreaterThanOrEqual(1);
      expect(frame).toContain("Agent Monitor");
      expect(frame).toContain("[1] Agents (2)");
      expect(frame).toContain("Coder Worker");

      // Execute /compact via slash command
      setup.mockInput.typeText("/compact");
      setup.mockInput.pressEnter();
      await new Promise((r) => setTimeout(r, 40));
      await setup.renderOnce();

      expect(compactCalls).toBe(1);
      expect(setup.captureCharFrame()).toContain("Context compacted");
    } finally {
      setup.renderer.destroy();
    }
  });
});
