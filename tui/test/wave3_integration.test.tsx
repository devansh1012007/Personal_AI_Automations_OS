import { describe, expect, test } from "bun:test";
import { testRender } from "@opentui/solid";
import { App } from "../src/App";
import { SLASH_COMMANDS } from "../src/commands/registry";
import { ComposerShell } from "../src/components/ComposerShell";
import type { ControlPlaneClient } from "../src/bridge/client";
import type {
  CliDispatchResponse,
  ConnectionStatus,
  ControlPlaneStatus,
  ControlPlaneWsFrame,
} from "../src/bridge/types";

const SAMPLE_STATUS: ControlPlaneStatus = {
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
  context_tokens_used: 1000,
  context_tokens_limit: 100000,
  pending_gates_count: 0,
  active_tasks_count: 1,
};

function createMockClient(
  dispatchCliSpy: (argv: string[]) => Promise<CliDispatchResponse>,
): ControlPlaneClient {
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
    getDashboard: async () => ({ tasks: [] }),
    listWorkspaceFiles: async () => ({ files: ["src/App.tsx", "src/index.tsx"] }),
    getSkillsCatalog: async () => ({
      skills: [{ name: "research", description: "Deep web research" }],
    }),
    dispatchCli: dispatchCliSpy,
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

describe("Wave 3 integration", () => {
  test("SLASH_COMMANDS includes /hierarchy and /inbox for paa --help parity", () => {
    const names = SLASH_COMMANDS.map((cmd) => cmd.name);
    expect(names).toContain("/hierarchy");
    expect(names).toContain("/inbox");
    const hierarchy = SLASH_COMMANDS.find((cmd) => cmd.name === "/hierarchy");
    const inbox = SLASH_COMMANDS.find((cmd) => cmd.name === "/inbox");
    expect(hierarchy?.category).toBe("cli_tasks");
    expect(hierarchy?.cliArgv).toEqual(["hierarchy"]);
    expect(inbox?.category).toBe("cli_tasks");
    expect(inbox?.cliArgv).toEqual(["inbox"]);
  });

  test("CommandPaletteModal renders when activeModal is palette and filters paa commands", async () => {
    const setup = await testRender(
      () => (
        <App
          initialState={{
            activeModal: "palette",
            status: SAMPLE_STATUS,
            connectionStatus: "connected",
          }}
        />
      ),
      { width: 120, height: 35 },
    );

    try {
      await setup.renderOnce();
      const initialFrame = setup.captureCharFrame();
      expect(initialFrame).toContain("Command Palette");
      expect(initialFrame).toContain("/dashboard");
      expect(initialFrame).toContain(`${SLASH_COMMANDS.length} cmds`);

      // Filter palette for `paa --help` command `doctor`.
      setup.mockInput.typeText("doc");
      await setup.renderOnce();
      const filteredFrame = setup.captureCharFrame();
      expect(filteredFrame).toContain("/doctor");
      expect(filteredFrame).not.toContain("/dashboard");
    } finally {
      await setup.dispose();
    }
  });

  test("ComposerShell renders [! SHELL] badge on !ls and leading-whitespace ' !ls'", async () => {
    const setup = await testRender(
      () => (
        <ComposerShell
          value="!ls"
          attachments={[]}
          focused={true}
        />
      ),
      { width: 100, height: 14 },
    );

    try {
      await setup.renderOnce();
      expect(setup.captureCharFrame()).toContain("[! SHELL]");
    } finally {
      await setup.dispose();
    }

    const setupSpaced = await testRender(
      () => (
        <ComposerShell
          value=" !ls"
          attachments={[]}
          focused={true}
        />
      ),
      { width: 100, height: 14 },
    );

    try {
      await setupSpaced.renderOnce();
      expect(setupSpaced.captureCharFrame()).toContain("[! SHELL]");
    } finally {
      await setupSpaced.dispose();
    }
  });

  test("ComposerShell renders [VIM:NORMAL] badge when Vim mode is normal", async () => {
    const setup = await testRender(
      () => (
        <ComposerShell
          value=""
          attachments={[]}
          vimMode="normal"
          focused={true}
        />
      ),
      { width: 100, height: 14 },
    );

    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).toContain("[VIM:NORMAL]");
    } finally {
      await setup.dispose();
    }
  });

  test("ComposerShell renders AutocompletePopup on /doc and Enter accepts selection", async () => {
    let submitted: string | null = null;
    let latestInput = "";
    const setup = await testRender(
      () => (
        <ComposerShell
          value="/doc"
          attachments={[]}
          focused={true}
          onInput={(val) => {
            latestInput = val;
          }}
          onSubmit={(val) => {
            submitted = val;
          }}
        />
      ),
      { width: 100, height: 18 },
    );

    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).toContain("Commands (/)");
      expect(frame).toContain("/doctor");
      expect(frame).toContain("Tab / Enter to accept");

      setup.mockInput.pressEnter();
      await setup.renderOnce();
      expect(latestInput).toBe("/doctor ");
      expect(submitted).toBeNull();
    } finally {
      await setup.dispose();
    }
  });

  test("submitting /doctor dispatches client.dispatchCli(['doctor']) and renders CLI output", async () => {
    const dispatched: string[][] = [];
    const client = createMockClient(async (argv) => {
      dispatched.push(argv);
      return {
        argv,
        exit_code: 0,
        stdout: "Doctor check: all systems healthy",
        stderr: "",
        duration_ms: 37,
      };
    });

    const setup = await testRender(
      () => (
        <App
          client={client}
          initialState={{
            status: SAMPLE_STATUS,
            connectionStatus: "connected",
          }}
        />
      ),
      { width: 120, height: 35 },
    );

    try {
      await setup.renderOnce();
      // Type "/doctor", press Enter once to accept autocomplete, Enter again to submit.
      setup.mockInput.typeText("/doctor");
      await setup.renderOnce();
      setup.mockInput.pressEnter();
      await setup.renderOnce();
      setup.mockInput.pressEnter();

      // Wait briefly for async dispatchCli promise + render.
      await new Promise((resolve) => setTimeout(resolve, 60));
      await setup.renderOnce();

      const frame = setup.captureCharFrame();
      expect(dispatched).toEqual([["doctor"]]);
      expect(frame).toContain("Doctor check: all systems healthy");
      expect(frame).toContain("paa doctor");
    } finally {
      await setup.dispose();
    }
  });
});
