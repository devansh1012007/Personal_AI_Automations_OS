import { describe, expect, test } from "bun:test";
import { testRender } from "@opentui/solid";
import type { DashboardTaskEntry, TranscriptMessage } from "../src/bridge/types";
import { DashboardView } from "../src/views/DashboardView";
import { NewsAiView } from "../src/views/NewsAiView";

function findTextCoords(
  frame: string,
  needle: string,
): { x: number; y: number } {
  const lines = frame.split("\n");
  for (let y = 0; y < lines.length; y++) {
    const x = lines[y]!.indexOf(needle);
    if (x >= 0) {
      return { x: x + Math.floor(needle.length / 2), y };
    }
  }
  throw new Error(`Could not find "${needle}" in frame:\n${frame}`);
}

const SAMPLE_TASKS: DashboardTaskEntry[] = [
  {
    task_id: "task-alpha-12345678",
    goal: "Refactor OAuth token refresh flow",
    phase: "PLANNING",
    status: "waiting_gate",
    sub_agent_count: 3,
    pending_questions: [
      {
        gate_id: "gate-01",
        prompt: "Approve rotation of OAuth signing secret in staging?",
        risk: "high",
      },
    ],
    updated_at: "2027-01-01T10:00:00Z",
  },
  {
    task_id: "task-bravo-98765432",
    goal: "Update SQLite ledger migration index",
    phase: "EXECUTING",
    status: "running",
    sub_agent_count: 2,
    pending_questions: [],
    updated_at: "2027-01-01T10:05:00Z",
  },
];

const SAMPLE_MESSAGES: TranscriptMessage[] = [
  {
    id: "m-1",
    role: "system",
    author: "ControlPlane",
    content: "[TASK_REQUESTED] Submitted task-alpha for OAuth refactor",
    timestamp: "10:00:01",
  },
  {
    id: "m-2",
    role: "planner",
    author: "Planner",
    content: "[AWAITING_HUMAN_ATTESTATION] Approve OAuth signing secret rotation",
    timestamp: "10:01:02",
  },
  {
    id: "m-3",
    role: "news_ai",
    author: "News AI",
    content: "Executive summary: OAuth refactor is waiting on staging approval.",
    timestamp: "10:01:30",
  },
  {
    id: "m-4",
    role: "system",
    author: "Ledger",
    content: "[MUTATION_COMMITTED] Created index on ledger_events.task_id",
    timestamp: "10:02:00",
  },
];

describe("NewsAiView", () => {
  test("renders header, live task/gate counts, filter tabs, summary strip, and feed messages", async () => {
    const setup = await testRender(
      () => (
        <NewsAiView
          messages={SAMPLE_MESSAGES}
          tasks={SAMPLE_TASKS}
          pendingGatesCount={1}
          focused={true}
        />
      ),
      { width: 120, height: 30 },
    );

    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).toContain("News AI — Control Plane Feed");
      expect(frame).toContain("Active Tasks: 2");
      expect(frame).toContain("Open Gates: 1");
      expect(frame).toContain("All (4)");
      expect(frame).toContain("Gates (1)");
      expect(frame).toContain("Tasks (2)");
      expect(frame).toContain("Chat (1)");
      expect(frame).toContain("[Open /dashboard]");
      expect(frame).toContain("task-alp");
      expect(frame).toContain("[1 gate]");
      expect(frame).toContain("[TASK_REQUESTED]");
      expect(frame).toContain("[AWAITING_HUMAN_ATTESTATION]");
      expect(frame).toContain("Executive summary: OAuth refactor");
      expect(frame).toContain("[MUTATION_COMMITTED]");
      expect(frame).toContain("[Copy]");
    } finally {
      await setup.dispose();
    }
  });

  test("filters feed messages when clicking Gates, Tasks, and Chat tabs", async () => {
    const setup = await testRender(
      () => (
        <NewsAiView
          messages={SAMPLE_MESSAGES}
          tasks={SAMPLE_TASKS}
          pendingGatesCount={1}
          focused={true}
        />
      ),
      { width: 120, height: 30 },
    );

    try {
      await setup.renderOnce();
      let frame = setup.captureCharFrame();

      // Switch to Gates tab
      const gatesTab = findTextCoords(frame, "Gates (1)");
      await setup.mockMouse.click(gatesTab.x, gatesTab.y);
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(frame).toContain("[AWAITING_HUMAN_ATTESTATION]");
      expect(frame).not.toContain("[TASK_REQUESTED]");
      expect(frame).not.toContain("Executive summary: OAuth refactor");

      // Switch to Tasks tab
      const tasksTab = findTextCoords(frame, "Tasks (2)");
      await setup.mockMouse.click(tasksTab.x, tasksTab.y);
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(frame).toContain("[TASK_REQUESTED]");
      expect(frame).toContain("[MUTATION_COMMITTED]");
      expect(frame).not.toContain("[AWAITING_HUMAN_ATTESTATION]");

      // Switch to Chat tab
      const chatTab = findTextCoords(frame, "Chat (1)");
      await setup.mockMouse.click(chatTab.x, chatTab.y);
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(frame).toContain("Executive summary: OAuth refactor");
      expect(frame).not.toContain("[TASK_REQUESTED]");
      expect(frame).not.toContain("[AWAITING_HUMAN_ATTESTATION]");
    } finally {
      await setup.dispose();
    }
  });

  test("triggers onOpenDashboard, onSelectTask, and onCopyMessage callbacks", async () => {
    let openedDashboard = 0;
    const selectedTasks: string[] = [];
    const copiedMessages: TranscriptMessage[] = [];

    const setup = await testRender(
      () => (
        <NewsAiView
          messages={[SAMPLE_MESSAGES[2]!]}
          tasks={SAMPLE_TASKS}
          pendingGatesCount={1}
          onOpenDashboard={() => {
            openedDashboard += 1;
          }}
          onSelectTask={(taskId) => {
            selectedTasks.push(taskId);
          }}
          onCopyMessage={(msg) => {
            copiedMessages.push(msg);
          }}
        />
      ),
      { width: 120, height: 24 },
    );

    try {
      await setup.renderOnce();
      let frame = setup.captureCharFrame();

      const dashBtn = findTextCoords(frame, "[Open /dashboard]");
      await setup.mockMouse.click(dashBtn.x, dashBtn.y);

      const taskChip = findTextCoords(frame, "task-alp");
      await setup.mockMouse.click(taskChip.x, taskChip.y);

      const copyBtn = findTextCoords(frame, "[Copy]");
      await setup.mockMouse.click(copyBtn.x, copyBtn.y);
      await setup.renderOnce();
      frame = setup.captureCharFrame();

      expect(openedDashboard).toBe(1);
      expect(selectedTasks).toEqual(["task-alpha-12345678"]);
      expect(copiedMessages.length).toBe(1);
      expect(copiedMessages[0]?.id).toBe("m-3");
      expect(frame).toContain("[Copied]");
    } finally {
      await setup.dispose();
    }
  });
});

describe("DashboardView", () => {
  test("renders multi-task matrix with short IDs, sub-agent counts, and pending gate badges", async () => {
    const setup = await testRender(
      () => <DashboardView tasks={SAMPLE_TASKS} focused={true} />,
      { width: 120, height: 30 },
    );

    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).toContain("/dashboard — Control Plane Matrix");
      expect(frame).toContain("Tasks: 2");
      expect(frame).toContain("Pending Gates: 1");
      expect(frame).toContain("task-alp");
      expect(frame).toContain("task-bra");
      expect(frame).toContain("Refactor OAuth token refresh flow");
      expect(frame).toContain("Update SQLite ledger migration index");
      expect(frame).toContain("PLANNING");
      expect(frame).toContain("EXECUTING");
      expect(frame).toContain("[1 pending]");
      expect(frame).toContain("0 pending");
      expect(frame).toContain("3");
      expect(frame).toContain("2");
    } finally {
      await setup.dispose();
    }
  });

  test("inline Gate Resolver renders pending question and invokes onResolveGate and onOpenTaskPlanner", async () => {
    const resolved: Array<{ taskId: string; approved: boolean; note: string }> =
      [];
    const openedPlanner: string[] = [];
    let refreshed = 0;

    const setup = await testRender(
      () => (
        <DashboardView
          tasks={SAMPLE_TASKS}
          selectedTaskId="task-alpha-12345678"
          onResolveGate={(taskId, approved, note) => {
            resolved.push({ taskId, approved, note });
          }}
          onOpenTaskPlanner={(taskId) => {
            openedPlanner.push(taskId);
          }}
          onRefresh={() => {
            refreshed += 1;
          }}
          focused={true}
        />
      ),
      { width: 120, height: 32 },
    );

    try {
      await setup.renderOnce();
      let frame = setup.captureCharFrame();

      expect(frame).toContain("Question / Gate Resolver (1 pending)");
      expect(frame).toContain(
        "Approve rotation of OAuth signing secret in staging?",
      );
      expect(frame).toContain("gate: gate-01");
      expect(frame).toContain("risk: high");

      // Click Approve Gate
      const approveBtn = findTextCoords(frame, "[Approve Gate]");
      await setup.mockMouse.click(approveBtn.x, approveBtn.y);
      await new Promise((r) => setTimeout(r, 20));
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(resolved[0]).toEqual({
        taskId: "task-alpha-12345678",
        approved: true,
        note: "",
      });
      expect(frame).toContain("Gate approved for task-alp");

      // Click Reject Gate
      const rejectBtn = findTextCoords(frame, "[Reject Gate]");
      await setup.mockMouse.click(rejectBtn.x, rejectBtn.y);
      await new Promise((r) => setTimeout(r, 20));
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(resolved[1]).toEqual({
        taskId: "task-alpha-12345678",
        approved: false,
        note: "",
      });
      expect(frame).toContain("Gate rejected for task-alp");

      // Click Open Planner View
      const plannerBtn = findTextCoords(frame, "[Open Planner View]");
      await setup.mockMouse.click(plannerBtn.x, plannerBtn.y);
      expect(openedPlanner).toEqual(["task-alpha-12345678"]);

      // Click Refresh
      const refreshBtn = findTextCoords(frame, "[Refresh]");
      await setup.mockMouse.click(refreshBtn.x, refreshBtn.y);
      expect(refreshed).toBe(1);
    } finally {
      await setup.dispose();
    }
  });

  test("supports keyboard ArrowDown selection and Enter to open task planner", async () => {
    const selected: string[] = [];
    const opened: string[] = [];

    const setup = await testRender(
      () => (
        <DashboardView
          tasks={SAMPLE_TASKS}
          onSelectTask={(taskId) => selected.push(taskId)}
          onOpenTaskPlanner={(taskId) => opened.push(taskId)}
          focused={true}
        />
      ),
      { width: 120, height: 30 },
    );

    try {
      await setup.renderOnce();
      setup.mockInput.pressArrow("down");
      await setup.renderOnce();
      expect(selected).toEqual(["task-bravo-98765432"]);

      setup.mockInput.pressEnter();
      await setup.renderOnce();
      expect(opened).toEqual(["task-bravo-98765432"]);
    } finally {
      await setup.dispose();
    }
  });

  test("ignores ArrowDown task switching while gate note input is focused", async () => {
    const selected: string[] = [];

    const setup = await testRender(
      () => (
        <DashboardView
          tasks={SAMPLE_TASKS}
          selectedTaskId="task-alpha-12345678"
          onSelectTask={(taskId) => selected.push(taskId)}
          focused={true}
        />
      ),
      { width: 120, height: 32 },
    );

    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      const noteCoords = findTextCoords(frame, "Add optional approval note");
      await setup.mockMouse.click(noteCoords.x, noteCoords.y);
      await setup.renderOnce();

      setup.mockInput.pressArrow("down");
      await setup.renderOnce();
      expect(selected).toEqual([]);
    } finally {
      await setup.dispose();
    }
  });

  test("renders clean empty state when no tasks exist", async () => {
    const setup = await testRender(
      () => <DashboardView tasks={[]} focused={true} />,
      { width: 100, height: 24 },
    );

    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).toContain("No active tasks yet");
      expect(frame).toContain("/dashboard — Control Plane Matrix");
      expect(frame).toContain("Tasks: 0");
      expect(frame).not.toContain("Question / Gate Resolver");
    } finally {
      await setup.dispose();
    }
  });
});
