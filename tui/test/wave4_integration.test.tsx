import { describe, expect, test } from "bun:test";
import { testRender } from "@opentui/solid";
import { App } from "../src/App";
import { ControlPlaneClient } from "../src/bridge/client";
import type {
  ConnectionStatus,
  ControlPlaneStatus,
  ControlPlaneWsFrame,
  DashboardTaskEntry,
  LedgerEventView,
  OpenGateView,
  TaskStatusResponse,
} from "../src/bridge/types";
import { createControlPlaneStore } from "../src/state/store";

const SAMPLE_STATUS: ControlPlaneStatus = {
  app_name: "PAA",
  version: "0.1.0",
  connection_status: "connected",
  project_name: "paa-workspace",
  repo_root: "/repo",
  git_branch: "feat/tui-wave4",
  active_model: "claude-3.7",
  active_provider: "anthropic",
  active_agent: "News AI",
  permission_policy: "ASK",
  context_tokens_used: 1200,
  context_tokens_limit: 100000,
  pending_gates_count: 1,
  active_tasks_count: 1,
};

const SAMPLE_TASK: DashboardTaskEntry = {
  task_id: "task-alpha-1234",
  goal: "Ship Release",
  phase: "awaiting_human",
  status: "active",
  sub_agent_count: 2,
  pending_questions: [
    {
      role: "planner",
      question: "Approve production deploy?",
      asked_at: "2027-01-01T10:00:00Z",
    },
  ],
  updated_at: "2027-01-01T10:00:00Z",
};

const SAMPLE_LEDGER: LedgerEventView[] = [
  {
    sequence_id: 1,
    state_version: 1,
    event_type: "PLAN_COMPILED",
    agent_role: "planner",
    recorded_at: "2027-01-01T10:00:01Z",
    payload: {
      summary: "Compile release plan",
      steps: [
        { index: 0, title: "Run test suite", status: "completed", agent_role: "coder" },
        { index: 1, title: "Verify deployment", status: "running", agent_role: "reviewer" },
      ],
    },
  },
  {
    sequence_id: 2,
    state_version: 2,
    event_type: "DELEGATION_DISPATCHED",
    agent_role: "coder",
    recorded_at: "2027-01-01T10:00:02Z",
    payload: {
      sub_agent_id: "coder",
      summary: "Running unit tests",
      tool_name: "bun test",
    },
  },
  {
    sequence_id: 3,
    state_version: 3,
    event_type: "DELEGATION_DISPATCHED",
    agent_role: "reviewer",
    recorded_at: "2027-01-01T10:00:03Z",
    payload: {
      sub_agent_id: "reviewer",
      summary: "Reviewing diff",
    },
  },
];

function createMockClient(overrides?: {
  getDashboard?: () => Promise<{ tasks: DashboardTaskEntry[]; pending_gates_count?: number }>;
  getTaskLedger?: (id: string) => Promise<LedgerEventView[]>;
  clearTaskGate?: (id: string, approved: boolean, note?: string) => Promise<TaskStatusResponse>;
  recordTaskCorrection?: (id: string, correction: string) => Promise<{ status: string }>;
}): ControlPlaneClient {
  return {
    lastSequenceId: 0,
    connectStream: (
      _onFrame: (frame: ControlPlaneWsFrame) => void,
      onStatus?: (status: ConnectionStatus) => void,
    ) => {
      onStatus?.("connected");
    },
    disconnect: () => {},
    getStatus: async () => SAMPLE_STATUS,
    getDashboard:
      overrides?.getDashboard ??
      (async () => ({ tasks: [SAMPLE_TASK], pending_gates_count: 1 })),
    getTaskLedger: overrides?.getTaskLedger ?? (async () => SAMPLE_LEDGER),
    clearTaskGate:
      overrides?.clearTaskGate ??
      (async (correlationId: string) => ({
        correlation_id: correlationId,
        phase: "running",
        modality: "medium",
        plan_steps: 2,
        completed_steps: [0],
        current_step_index: 1,
        attempts: 1,
        tokens_consumed: 500,
        awaiting_reason: null,
        policy_reason: null,
        errors: [],
        is_terminal: false,
      })),
    recordTaskCorrection:
      overrides?.recordTaskCorrection ??
      (async () => ({ status: "recorded" })),
    listWorkspaceFiles: async () => ({ files: ["src/App.tsx"] }),
    getSkillsCatalog: async () => ({ skills: [] }),
    dispatchCli: async (argv: string[]) => ({
      argv,
      exit_code: 0,
      stdout: "ok",
      stderr: "",
      duration_ms: 5,
    }),
    createSession: async () => ({
      session_id: "sess-1",
      name: "Test",
      scope: "global",
      status: "active",
      model: "claude-3.7",
      turns_completed: 0,
      tokens_consumed: 0,
      created_at: null,
    }),
    sendTurn: async () => ({
      session_id: "sess-1",
      turn_id: "turn-1",
      status: "completed",
      reply: "ok",
      error: null,
      tokens_consumed: 10,
      bundle_tokens: 10,
      token_ceiling: 100000,
      session_name: "Test",
    }),
  } as unknown as ControlPlaneClient;
}

describe("Wave 4 integration", () => {
  test("ControlPlaneClient Wave 4 REST methods call exact endpoints and payloads", async () => {
    const calls: Array<{ url: string; method: string; body?: unknown }> = [];
    const fetchImpl = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      calls.push({
        url,
        method: init?.method ?? "GET",
        body: init?.body ? JSON.parse(String(init.body)) : undefined,
      });
      if (url.endsWith("/tasks/cid-1/gate")) {
        return new Response(
          JSON.stringify({
            correlation_id: "cid-1",
            phase: "running",
            modality: "low",
            plan_steps: 1,
            completed_steps: [],
            current_step_index: 0,
            attempts: 1,
            tokens_consumed: 10,
            awaiting_reason: null,
            policy_reason: null,
            errors: [],
            is_terminal: false,
          } satisfies TaskStatusResponse),
          { status: 200 },
        );
      }
      if (url.endsWith("/tasks/cid-1/correction")) {
        return new Response(JSON.stringify({ status: "recorded" }), { status: 202 });
      }
      if (url.endsWith("/tasks/cid-1")) {
        return new Response(
          JSON.stringify({
            correlation_id: "cid-1",
            phase: "planned",
            modality: "low",
            plan_steps: 2,
            completed_steps: [0],
            current_step_index: 1,
            attempts: 1,
            tokens_consumed: 20,
            awaiting_reason: null,
            policy_reason: null,
            errors: [],
            is_terminal: false,
          } satisfies TaskStatusResponse),
          { status: 200 },
        );
      }
      if (url.endsWith("/ledger/cid-1")) {
        return new Response(JSON.stringify(SAMPLE_LEDGER), { status: 200 });
      }
      if (url.includes("/gates")) {
        const gates: OpenGateView[] = [
          {
            correlation_id: "cid-1",
            role: "planner",
            question: "Proceed?",
            asked_at: "2027-01-01T10:00:00Z",
            age_seconds: 12.5,
          },
        ];
        return new Response(JSON.stringify(gates), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    }) as typeof fetch;

    const client = new ControlPlaneClient({
      baseUrl: "http://127.0.0.1:8000",
      token: "test-token",
      fetchImpl,
    });

    await client.getTaskStatus("cid-1");
    await client.getTaskLedger("cid-1");
    await client.listOpenGates(25);
    await client.clearTaskGate("cid-1", true, "Looks good");
    await client.recordTaskCorrection("cid-1", "Prefer unit tests first");

    expect(calls[0]).toMatchObject({ url: "http://127.0.0.1:8000/tasks/cid-1", method: "GET" });
    expect(calls[1]).toMatchObject({ url: "http://127.0.0.1:8000/ledger/cid-1", method: "GET" });
    expect(calls[2]).toMatchObject({
      url: "http://127.0.0.1:8000/gates?limit=25",
      method: "GET",
    });
    expect(calls[3]).toEqual({
      url: "http://127.0.0.1:8000/tasks/cid-1/gate",
      method: "POST",
      body: {
        approved: true,
        note: "Looks good",
        approver: { kind: "operator", id: "tui-user" },
      },
    });
    expect(calls[4]).toEqual({
      url: "http://127.0.0.1:8000/tasks/cid-1/correction",
      method: "POST",
      body: { correction: "Prefer unit tests first" },
    });
  });

  test("store actions selectTask, selectSubAgent, setTaskLedger, and gate ledger events", () => {
    const store = createControlPlaneStore({
      tasks: [{ ...SAMPLE_TASK, pending_questions: [] }],
      status: { ...SAMPLE_STATUS, pending_gates_count: 0 },
    });

    store.selectTask(SAMPLE_TASK.task_id);
    expect(store.state.activeTaskId).toBe(SAMPLE_TASK.task_id);
    expect(store.state.activeSubAgentId).toBeNull();
    expect(store.state.viewTier).toBe("task");
    expect(store.state.status.active_agent).toBe("Planner");
    expect(store.state.sessionTitle).toBe("Ship Release");

    store.setTaskLedger(SAMPLE_TASK.task_id, SAMPLE_LEDGER);
    expect(store.state.taskLedgers[SAMPLE_TASK.task_id]).toHaveLength(3);

    store.selectSubAgent("coder");
    expect(store.state.activeSubAgentId).toBe("coder");
    expect(store.state.viewTier).toBe("sub_agent");
    expect(store.state.status.active_agent).toBe("coder");

    store.applyLedgerEvent({
      type: "ledger.event",
      sequence_id: 10,
      state_version: 10,
      correlation_id: SAMPLE_TASK.task_id,
      event_type: "AWAITING_HUMAN_ATTESTATION",
      agent_role: "planner",
      recorded_at: "2027-01-01T10:01:00Z",
      payload: { question: "Approve deploy?" },
    });
    expect(store.state.status.pending_gates_count).toBe(1);
    expect(store.state.tasks[0]?.pending_questions).toHaveLength(1);

    store.applyLedgerEvent({
      type: "ledger.event",
      sequence_id: 11,
      state_version: 11,
      correlation_id: SAMPLE_TASK.task_id,
      event_type: "GATE_CLEARED",
      agent_role: "operator",
      recorded_at: "2027-01-01T10:02:00Z",
      payload: { summary: "Approved" },
    });
    expect(store.state.status.pending_gates_count).toBe(0);
    expect(store.state.tasks[0]?.pending_questions).toHaveLength(0);
  });

  test("routes across all 4 tiers via /dashboard, /<task_name>, /sub_agent picker, and /news", async () => {
    const ledgerCalls: string[] = [];
    const client = createMockClient({
      getTaskLedger: async (id) => {
        ledgerCalls.push(id);
        return SAMPLE_LEDGER;
      },
    });

    const setup = await testRender(
      () => (
        <App
          client={client}
          initialState={{
            status: SAMPLE_STATUS,
            connectionStatus: "connected",
            tasks: [SAMPLE_TASK],
          }}
        />
      ),
      { width: 120, height: 36 },
    );

    try {
      await setup.renderOnce();
      // Tier 1: News AI
      const newsFrame = setup.captureCharFrame();
      expect(newsFrame).toContain("News AI");

      // /dashboard -> Tier 2: Dashboard
      setup.mockInput.typeText("/dashboard");
      await setup.renderOnce();
      setup.mockInput.pressEnter();
      await setup.renderOnce();
      setup.mockInput.pressEnter();
      await new Promise((r) => setTimeout(r, 40));
      await setup.renderOnce();
      const dashboardFrame = setup.captureCharFrame();
      expect(dashboardFrame).toContain("Ship Release");

      // /ship_release -> Tier 3: Task Planner
      setup.mockInput.typeText("/ship_release");
      await setup.renderOnce();
      setup.mockInput.pressEnter();
      await new Promise((r) => setTimeout(r, 40));
      await setup.renderOnce();
      expect(ledgerCalls).toContain(SAMPLE_TASK.task_id);
      const taskFrame = setup.captureCharFrame();
      expect(taskFrame).toContain("Run test suite");
      expect(taskFrame).toContain("coder");

      // /sub_agent -> SubAgentPickerModal -> Enter -> Tier 4: Sub-Agent View
      setup.mockInput.typeText("/sub_agent");
      await setup.renderOnce();
      setup.mockInput.pressEnter();
      await setup.renderOnce();
      setup.mockInput.pressEnter();
      await setup.renderOnce();
      const pickerFrame = setup.captureCharFrame();
      expect(pickerFrame).toContain("coder");
      setup.mockInput.pressEnter();
      await setup.renderOnce();
      const subAgentFrame = setup.captureCharFrame();
      expect(subAgentFrame).toContain("Running unit tests");

      // /news -> back to Tier 1: News AI
      setup.mockInput.typeText("/news");
      await setup.renderOnce();
      setup.mockInput.pressEnter();
      await setup.renderOnce();
      setup.mockInput.pressEnter();
      await setup.renderOnce();
      expect(setup.captureCharFrame()).toContain("News AI");
    } finally {
      await setup.dispose();
    }
  });

  test("DashboardView gate resolution calls client.clearTaskGate and refreshes dashboard", async () => {
    const resolved: Array<{ id: string; approved: boolean; note?: string }> = [];
    let dashboardCalls = 0;
    const client = createMockClient({
      getDashboard: async () => {
        dashboardCalls += 1;
        return {
          tasks: [
            {
              ...SAMPLE_TASK,
              pending_questions:
                resolved.length > 0 ? [] : SAMPLE_TASK.pending_questions,
            },
          ],
          pending_gates_count: resolved.length > 0 ? 0 : 1,
        };
      },
      clearTaskGate: async (id, approved, note) => {
        resolved.push({ id, approved, note });
        return {
          correlation_id: id,
          phase: "running",
          modality: "medium",
          plan_steps: 2,
          completed_steps: [0],
          current_step_index: 1,
          attempts: 1,
          tokens_consumed: 500,
          awaiting_reason: null,
          policy_reason: null,
          errors: [],
          is_terminal: false,
        };
      },
    });

    const setup = await testRender(
      () => (
        <App
          client={client}
          initialState={{
            status: SAMPLE_STATUS,
            connectionStatus: "connected",
            viewTier: "dashboard",
            focusedPane: "transcript",
            activeTaskId: SAMPLE_TASK.task_id,
            tasks: [SAMPLE_TASK],
          }}
        />
      ),
      { width: 120, height: 36 },
    );

    try {
      await new Promise((r) => setTimeout(r, 40));
      await setup.renderOnce();
      const initialDashboardCalls = dashboardCalls;

      const frame = setup.captureCharFrame();
      expect(frame).toContain("Ship Release");
      expect(frame).toContain("[Approve Gate]");

      // Find exact (x, y) coordinates of "[Approve Gate]" and click it.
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

      await setup.mockMouse.click(clickX, clickY);
      await new Promise((r) => setTimeout(r, 80));
      await setup.renderOnce();

      expect(resolved).toHaveLength(1);
      expect(resolved[0]).toMatchObject({
        id: SAMPLE_TASK.task_id,
        approved: true,
      });
      expect(dashboardCalls).toBeGreaterThan(initialDashboardCalls);
    } finally {
      await setup.dispose();
    }
  });

  test("Tier 2 direct chat calls client.recordTaskCorrection and refreshes task ledger", async () => {
    const corrections: Array<{ id: string; correction: string }> = [];
    let ledgerCalls = 0;
    const client = createMockClient({
      recordTaskCorrection: async (id, correction) => {
        corrections.push({ id, correction });
        return { status: "recorded" };
      },
      getTaskLedger: async () => {
        ledgerCalls += 1;
        return SAMPLE_LEDGER;
      },
    });

    const setup = await testRender(
      () => (
        <App
          client={client}
          initialState={{
            status: SAMPLE_STATUS,
            connectionStatus: "connected",
            viewTier: "task",
            focusedPane: "composer",
            activeTaskId: SAMPLE_TASK.task_id,
            tasks: [SAMPLE_TASK],
            taskLedgers: { [SAMPLE_TASK.task_id]: SAMPLE_LEDGER },
          }}
        />
      ),
      { width: 120, height: 36 },
    );

    try {
      await setup.renderOnce();
      setup.mockInput.typeText("Prioritize integration tests");
      await setup.renderOnce();
      setup.mockInput.pressEnter();
      await new Promise((r) => setTimeout(r, 60));
      await setup.renderOnce();

      expect(corrections).toEqual([
        {
          id: SAMPLE_TASK.task_id,
          correction: "Prioritize integration tests",
        },
      ]);
      expect(ledgerCalls).toBeGreaterThan(0);
    } finally {
      await setup.dispose();
    }
  });
});
