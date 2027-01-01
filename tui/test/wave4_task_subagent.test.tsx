import { describe, expect, test } from "bun:test";
import { testRender } from "@opentui/solid";
import {
  SubAgentPickerModal,
  type PlanStepItem,
  type SubAgentSummary,
} from "../src/components/SubAgentPickerModal";
import { TaskPlannerView } from "../src/views/TaskPlannerView";
import { SubAgentView } from "../src/views/SubAgentView";
import type { DashboardTaskEntry, TranscriptMessage } from "../src/bridge/types";

const SAMPLE_TASK: DashboardTaskEntry = {
  task_id: "task-alpha",
  goal: "Ship Wave 4 TUI Views",
  phase: "EXECUTE",
  status: "running",
  sub_agent_count: 2,
  pending_questions: [],
  updated_at: "2027-01-01T10:00:00Z",
};

const SAMPLE_PLAN_STEPS: PlanStepItem[] = [
  { index: 1, title: "Design component contracts", status: "completed", agentRole: "architect" },
  { index: 2, title: "Implement Tier 2 planner view", status: "running", agentRole: "coder-ui" },
  { index: 3, title: "Verify tests and types", status: "pending", agentRole: "verifier" },
  { index: 4, title: "Handle legacy fallback", status: "failed", agentRole: "migrator" },
];

const SAMPLE_SUB_AGENTS: SubAgentSummary[] = [
  {
    id: "sa-1",
    role: "coder-ui",
    status: "running",
    summary: "Line one thinking\nLine two detail\nLine three tool dump",
    stepsCompleted: 2,
    totalSteps: 5,
    toolCalls: [
      {
        id: "tc-1",
        tool_name: "read_file",
        status: "success",
        summary: "Read src/theme/palette.ts (29 lines)",
        duration_ms: 14,
      },
      {
        id: "tc-2",
        tool_name: "write_file",
        status: "running",
        summary: "Writing TaskPlannerView.tsx component",
        duration_ms: 42,
      },
    ],
  },
  {
    id: "sa-2",
    role: "verifier",
    status: "completed",
    summary: "All strict TypeScript checks passed cleanly",
    stepsCompleted: 3,
    totalSteps: 3,
  },
];

const PLANNER_MESSAGES: TranscriptMessage[] = [
  {
    id: "pm-1",
    role: "user",
    author: "You",
    content: "Keep Tier 2 sub-agent rows strictly single-line.",
    timestamp: "10:01",
  },
  {
    id: "pm-2",
    role: "planner",
    author: "Planner",
    content: "Confirmed. All sub-agent activity is collapsed to 1 line.",
    timestamp: "10:02",
  },
];

const SUB_AGENT_MESSAGES: TranscriptMessage[] = [
  {
    id: "sm-1",
    role: "user",
    author: "You",
    content: "Show me the exact tool executions.",
    timestamp: "10:03",
  },
  {
    id: "sm-2",
    role: "sub_agent",
    author: "coder-ui",
    content: "Executed read_file and write_file for the view.",
    timestamp: "10:04",
    tool_cards: [
      {
        id: "tc-3",
        tool_name: "bun_test",
        status: "error",
        summary: "Snapshot mismatch on border height",
        duration_ms: 120,
      },
    ],
  },
];

describe("Wave 4 Task Planner, Sub-Agent View & Picker Modal", () => {
  test("TaskPlannerView renders header, plan steps, and strictly 1-line collapsed sub-agent summaries", async () => {
    const setup = await testRender(
      () => (
        <TaskPlannerView
          task={SAMPLE_TASK}
          planSteps={SAMPLE_PLAN_STEPS}
          subAgents={SAMPLE_SUB_AGENTS}
          messages={PLANNER_MESSAGES}
        />
      ),
      { width: 120, height: 32 },
    );

    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).toContain("[← /dashboard]");
      expect(frame).toContain("Ship Wave 4 TUI Views");
      expect(frame).toContain("EXECUTE · running");
      expect(frame).toContain("[Sub-Agents (/sub_agent)]");

      // Plan tree
      expect(frame).toContain("PLAN_COMPILED");
      expect(frame).toContain("✓");
      expect(frame).toContain("●");
      expect(frame).toContain("○");
      expect(frame).toContain("✕");
      expect(frame).toContain("Design component contracts");
      expect(frame).toContain("[architect]");

      // Strictly 1-line collapsed sub-agent summary
      const lines = frame.split("\n");
      const coderLines = lines.filter((l) => l.includes("coder-ui —"));
      expect(coderLines.length).toBe(1);
      expect(coderLines[0]).toContain("Line one thinking Line two detail");
      expect(coderLines[0]).toContain("(2/5)");

      // Tool dumps must NOT expand in Tier 2
      expect(frame).not.toContain("Read src/theme/palette.ts");
      expect(frame).not.toContain("read_file");

      // Direct Planner messages
      expect(frame).toContain("Keep Tier 2 sub-agent rows strictly single-line.");
      expect(frame).toContain("Confirmed. All sub-agent activity is collapsed to 1 line.");
    } finally {
      await setup.dispose();
    }
  });

  test("SubAgentPickerModal hides when invisible and navigates/selects/closes via keyboard when visible", async () => {
    const hiddenSetup = await testRender(
      () => (
        <SubAgentPickerModal
          visible={false}
          taskLabel="Ship Wave 4"
          subAgents={SAMPLE_SUB_AGENTS}
          onSelect={() => {}}
          onClose={() => {}}
        />
      ),
      { width: 100, height: 24 },
    );

    try {
      await hiddenSetup.renderOnce();
      expect(hiddenSetup.captureCharFrame()).not.toContain("Select Sub-Agent");
    } finally {
      await hiddenSetup.dispose();
    }

    const selectedIds: string[] = [];
    let closedCount = 0;

    const visibleSetup = await testRender(
      () => (
        <SubAgentPickerModal
          visible={true}
          taskLabel="Ship Wave 4"
          subAgents={SAMPLE_SUB_AGENTS}
          onSelect={(agent) => {
            selectedIds.push(agent.id);
          }}
          onClose={() => {
            closedCount += 1;
          }}
        />
      ),
      { width: 100, height: 24 },
    );

    try {
      await visibleSetup.renderOnce();
      const frame = visibleSetup.captureCharFrame();
      expect(frame).toContain("Select Sub-Agent — Ship Wave 4");
      expect(frame).toContain("coder-ui");
      expect(frame).toContain("2/5");
      expect(frame).toContain("verifier");
      expect(frame).toContain("3/3");
      expect(frame).toContain("↑/↓ Navigate · Enter Inspect · Esc Close");

      // Navigate down to second sub-agent and press Enter
      visibleSetup.mockInput.pressArrow("down");
      await visibleSetup.renderOnce();
      visibleSetup.mockInput.pressEnter();
      await visibleSetup.renderOnce();
      expect(selectedIds).toEqual(["sa-2"]);

      // Navigate back up and press Enter
      visibleSetup.mockInput.pressArrow("up");
      await visibleSetup.renderOnce();
      visibleSetup.mockInput.pressEnter();
      await visibleSetup.renderOnce();
      expect(selectedIds).toEqual(["sa-2", "sa-1"]);

      // Press Escape to close (OpenTUI buffers bare ESC briefly to distinguish CSI sequences)
      visibleSetup.mockInput.pressEscape();
      await new Promise((resolve) => setTimeout(resolve, 60));
      await visibleSetup.renderOnce();
      expect(closedCount).toBe(1);
    } finally {
      await visibleSetup.dispose();
    }
  });

  test("SubAgentView renders breadcrumbs, full-detail tool cards, and direct transcript", async () => {
    const setup = await testRender(
      () => (
        <SubAgentView
          task={SAMPLE_TASK}
          subAgent={SAMPLE_SUB_AGENTS[0]!}
          messages={SUB_AGENT_MESSAGES}
        />
      ),
      { width: 120, height: 32 },
    );

    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).toContain("[← Planner]");
      expect(frame).toContain("[Switch Sub-Agent]");
      expect(frame).toContain("coder-ui");
      expect(frame).toContain("running · 2/5");

      // Tool cards from both subAgent.toolCalls and msg.tool_cards
      expect(frame).toContain("Tool Executions (3)");
      expect(frame).toContain("read_file");
      expect(frame).toContain("Read src/theme/palette.ts (29 lines)");
      expect(frame).toContain("14ms");
      expect(frame).toContain("write_file");
      expect(frame).toContain("bun_test");
      expect(frame).toContain("Snapshot mismatch on border height");
      expect(frame).toContain("120ms");

      // Direct sub-agent transcript
      expect(frame).toContain("Show me the exact tool executions.");
      expect(frame).toContain("Executed read_file and write_file for the view.");
    } finally {
      await setup.dispose();
    }
  });
});
