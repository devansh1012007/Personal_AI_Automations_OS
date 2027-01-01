import { describe, expect, test } from "bun:test";
import { testRender } from "@opentui/solid";
import {
  SettingsModal,
  type SettingsApplyResult,
  type SettingsPreviewResult,
  type SettingsSchemaData,
} from "../src/components/SettingsModal";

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

const SAMPLE_SCHEMA: SettingsSchemaData = {
  env_file: "/tmp/test-paa/.env",
  total_count: 6,
  topics: [
    { id: "models_providers", label: "Models & Providers", count: 3, modified_count: 1 },
    { id: "routing_budgets", label: "Routing & Budgets", count: 1, modified_count: 0 },
    { id: "execution_sandboxing", label: "Execution & Sandboxing", count: 0, modified_count: 0 },
    { id: "planner_subagents", label: "Planner & Sub-Agents", count: 0, modified_count: 0 },
    { id: "workspace_git", label: "Workspace & Git", count: 0, modified_count: 0 },
    { id: "memory_context", label: "Memory & Context", count: 0, modified_count: 0 },
    { id: "api_server", label: "API Server", count: 0, modified_count: 0 },
    { id: "auth_security", label: "Auth & Security", count: 1, modified_count: 1 },
    { id: "mcp_tools", label: "MCP & Tools", count: 0, modified_count: 0 },
    { id: "skills_plugins", label: "Skills & Plugins", count: 0, modified_count: 0 },
    { id: "logging_observability", label: "Logging & Observability", count: 0, modified_count: 0 },
    { id: "storage_ledger", label: "Storage & Ledger", count: 0, modified_count: 0 },
    { id: "ui_tui", label: "UI & TUI", count: 0, modified_count: 0 },
    { id: "experimental_deprecated", label: "Experimental & Deprecated", count: 1, modified_count: 0 },
  ],
  fields: [
    {
      name: "models.allow_fallback",
      env_var: "PAA_MODELS__ALLOW_FALLBACK",
      topic: "models_providers",
      topic_label: "Models & Providers",
      type_kind: "bool",
      choices: [],
      default_value: false,
      current_value: false,
      is_secret: false,
      is_set: false,
      description: "Enable fallback provider routing on transient errors.",
      deprecated: false,
      hot_reloadable: true,
      source: "default",
      constraints: {},
    },
    {
      name: "models.routing_mode",
      env_var: "PAA_MODELS__ROUTING_MODE",
      topic: "models_providers",
      topic_label: "Models & Providers",
      type_kind: "enum",
      choices: ["auto", "cheap", "quality"],
      default_value: "auto",
      current_value: "cheap",
      is_secret: false,
      is_set: true,
      description: "Default model selection strategy.",
      deprecated: false,
      hot_reloadable: true,
      source: "dotenv",
      constraints: {},
    },
    {
      name: "models.max_retries",
      env_var: "PAA_MODELS__MAX_RETRIES",
      topic: "models_providers",
      topic_label: "Models & Providers",
      type_kind: "int",
      choices: [],
      default_value: 3,
      current_value: 3,
      is_secret: false,
      is_set: false,
      description: "Maximum retry attempts per provider request.",
      deprecated: false,
      hot_reloadable: true,
      source: "default",
      constraints: { ge: 0, le: 10 },
    },
    {
      name: "cost.monthly_budget_usd",
      env_var: "PAA_COST__MONTHLY_BUDGET_USD",
      topic: "routing_budgets",
      topic_label: "Routing & Budgets",
      type_kind: "float",
      choices: [],
      default_value: 50.0,
      current_value: 50.0,
      is_secret: false,
      is_set: false,
      description: "Soft monthly budget ceiling in USD.",
      deprecated: false,
      hot_reloadable: true,
      source: "default",
      constraints: { ge: 0 },
    },
    {
      name: "api_token",
      env_var: "PAA_API_TOKEN",
      topic: "auth_security",
      topic_label: "Auth & Security",
      type_kind: "secret",
      choices: [],
      default_value: null,
      current_value: "dummy-secret-val",
      is_secret: true,
      is_set: true,
      description: "Bearer token required for local API mutations.",
      deprecated: false,
      hot_reloadable: false,
      source: "env",
      constraints: {},
    },
    {
      name: "memory.decay_lambda",
      env_var: "PAA_MEMORY__DECAY_LAMBDA",
      topic: "experimental_deprecated",
      topic_label: "Experimental & Deprecated",
      type_kind: "float",
      choices: [],
      default_value: 0.05,
      current_value: 0.05,
      is_secret: false,
      is_set: false,
      description: "Legacy decay constant scheduled for removal.",
      deprecated: true,
      hot_reloadable: true,
      source: "default",
      constraints: {},
    },
  ],
};

describe("Wave 5 SettingsModal", () => {
  test("stays hidden when visible is false", async () => {
    const setup = await testRender(
      () => (
        <SettingsModal
          visible={false}
          schema={SAMPLE_SCHEMA}
          onPreview={() => null}
          onApply={() => null}
          onResetField={() => {}}
          onClose={() => {}}
        />
      ),
      { width: 130, height: 34 },
    );

    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).not.toContain("Settings Studio");
      expect(frame).not.toContain("models.allow_fallback");
    } finally {
      await setup.dispose();
    }
  });

  test("renders two-pane layout with 14 topics, modified badges, DEPRECATED badge, and secret masking", async () => {
    const setup = await testRender(
      () => (
        <SettingsModal
          visible={true}
          schema={SAMPLE_SCHEMA}
          onPreview={() => null}
          onApply={() => null}
          onResetField={() => {}}
          onClose={() => {}}
        />
      ),
      { width: 140, height: 36 },
    );

    try {
      await setup.renderOnce();
      let frame = setup.captureCharFrame();

      // Header & counts
      expect(frame).toContain("Settings Studio — All Variables (6 fields / 14 topics)");
      expect(frame).toContain("[Esc Close]");

      // Left pane topics + modified badges
      expect(frame).toContain("Topics (14)");
      expect(frame).toContain("Models & Providers (3)");
      expect(frame).toContain("[1 mod]");
      expect(frame).toContain("Auth & Security (1)");
      expect(frame).toContain("Experimental & Deprecated (1)");

      // Right pane default topic fields
      expect(frame).toContain("models.allow_fallback");
      expect(frame).toContain("PAA_MODELS__ALLOW_FALLBACK");
      expect(frame).toContain("[false]");
      expect(frame).toContain("models.routing_mode");
      expect(frame).toContain("[cheap ↻]");
      expect(frame).toContain("[dotenv]");

      // Click Auth & Security topic to verify secret masking never echoes plaintext
      const authCoords = findTextCoords(frame, "Auth & Security (1)");
      await setup.mockMouse.click(authCoords.x, authCoords.y);
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(frame).toContain("api_token");
      expect(frame).toContain("••••••••");
      expect(frame).toContain("[restart]");
      expect(frame).not.toContain("dummy-secret-val");

      // Click Experimental & Deprecated topic to verify DEPRECATED badge
      const depCoords = findTextCoords(frame, "Experimental & Deprecated");
      await setup.mockMouse.click(depCoords.x, depCoords.y);
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(frame).toContain("memory.decay_lambda");
      expect(frame).toContain("DEPRECATED");
    } finally {
      await setup.dispose();
    }
  });

  test("filters across all topics via live search input and closes on Esc", async () => {
    let closedCount = 0;
    const setup = await testRender(
      () => (
        <SettingsModal
          visible={true}
          schema={SAMPLE_SCHEMA}
          onPreview={() => null}
          onApply={() => null}
          onResetField={() => {}}
          onClose={() => {
            closedCount += 1;
          }}
        />
      ),
      { width: 140, height: 36 },
    );

    try {
      await setup.renderOnce();
      setup.mockInput.typeText("decay");
      await setup.renderOnce();

      const frame = setup.captureCharFrame();
      expect(frame).toContain("1 match");
      expect(frame).toContain("memory.decay_lambda");
      expect(frame).toContain("DEPRECATED");
      expect(frame).not.toContain("models.allow_fallback");

      setup.mockInput.pressEscape();
      await new Promise((resolve) => setTimeout(resolve, 60));
      await setup.renderOnce();
      expect(closedCount).toBe(1);
    } finally {
      await setup.dispose();
    }
  });

  test("supports bool toggle, enum cycle, preview diff, session apply, save to .env, and per-key reset", async () => {
    const previewCalls: Array<Record<string, unknown>> = [];
    const applyCalls: Array<{ updates: Record<string, unknown>; persist: boolean }> = [];
    const resetCalls: string[] = [];

    const mockPreview = (updates: Record<string, unknown>): SettingsPreviewResult => {
      previewCalls.push({ ...updates });
      return {
        valid: true,
        diffs: Object.entries(updates).map(([name, newVal]) => ({
          name,
          env_var: `PAA_${name.toUpperCase().replace(".", "__")}`,
          old_value: name === "models.allow_fallback" ? false : "cheap",
          new_value: newVal,
          hot_reloadable: true,
          valid: true,
          error: null,
        })),
        errors: {},
        requires_restart: [],
      };
    };

    const mockApply = (
      updates: Record<string, unknown>,
      persist: boolean,
    ): SettingsApplyResult => {
      applyCalls.push({ updates: { ...updates }, persist });
      return {
        applied: Object.keys(updates),
        persisted: persist,
        requires_restart: [],
        errors: {},
      };
    };

    const setup = await testRender(
      () => (
        <SettingsModal
          visible={true}
          schema={SAMPLE_SCHEMA}
          onPreview={mockPreview}
          onApply={mockApply}
          onResetField={(name) => {
            resetCalls.push(name);
          }}
          onClose={() => {}}
        />
      ),
      { width: 140, height: 36 },
    );

    try {
      await setup.renderOnce();
      let frame = setup.captureCharFrame();

      // Toggle bool field false -> true
      const boolBtn = findTextCoords(frame, "[false]");
      await setup.mockMouse.click(boolBtn.x, boolBtn.y);
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(frame).toContain("[true]");
      expect(frame).toContain("[1 pending]");

      // Cycle enum field cheap -> quality
      const enumBtn = findTextCoords(frame, "[cheap ↻]");
      await setup.mockMouse.click(enumBtn.x, enumBtn.y);
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(frame).toContain("[quality ↻]");
      expect(frame).toContain("[2 pending]");

      // Preview Diff
      const previewBtn = findTextCoords(frame, "[Preview Diff]");
      await setup.mockMouse.click(previewBtn.x, previewBtn.y);
      await new Promise((r) => setTimeout(r, 10));
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(previewCalls.length).toBe(1);
      expect(previewCalls[0]).toEqual({
        "models.allow_fallback": true,
        "models.routing_mode": "quality",
      });
      expect(frame).toContain("Preview valid: 2 change(s)");

      // Apply (Session Only) -> persist: false
      const sessionBtn = findTextCoords(frame, "[Apply (Session Only)]");
      await setup.mockMouse.click(sessionBtn.x, sessionBtn.y);
      await new Promise((r) => setTimeout(r, 10));
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(applyCalls.length).toBe(1);
      expect(applyCalls[0]?.persist).toBe(false);
      expect(frame).toContain("Applied (session only): 2 setting(s)");

      // Stage again and Save to .env -> persist: true
      const boolBtnAgain = findTextCoords(frame, "[false]");
      await setup.mockMouse.click(boolBtnAgain.x, boolBtnAgain.y);
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      const saveBtn = findTextCoords(frame, "[Save to .env]");
      await setup.mockMouse.click(saveBtn.x, saveBtn.y);
      await new Promise((r) => setTimeout(r, 10));
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(applyCalls.length).toBe(2);
      expect(applyCalls[1]?.persist).toBe(true);
      expect(applyCalls[1]?.updates).toEqual({ "models.allow_fallback": true });
      expect(frame).toContain("Saved to .env: 1 setting(s)");

      // Per-key Reset
      const resetBtn = findTextCoords(frame, "[Reset]");
      await setup.mockMouse.click(resetBtn.x, resetBtn.y);
      await new Promise((r) => setTimeout(r, 10));
      await setup.renderOnce();
      expect(resetCalls).toEqual(["models.allow_fallback"]);
    } finally {
      await setup.dispose();
    }
  });

  test("typing into a secret field stages the real value without echoing plaintext or staging mask bullets", async () => {
    const previewCalls: Array<Record<string, unknown>> = [];
    const applyCalls: Array<Record<string, unknown>> = [];
    let closedCount = 0;

    const setup = await testRender(
      () => (
        <SettingsModal
          visible={true}
          schema={SAMPLE_SCHEMA}
          onPreview={(updates) => {
            previewCalls.push({ ...updates });
            return {
              valid: true,
              diffs: Object.entries(updates).map(([name, newVal]) => ({
                name,
                env_var: "PAA_API_TOKEN",
                old_value: "dummy-secret-val",
                new_value: newVal,
                hot_reloadable: false,
                valid: true,
                error: null,
              })),
              errors: {},
              requires_restart: ["api_token"],
            };
          }}
          onApply={(updates, persist) => {
            applyCalls.push({ ...updates });
            return {
              applied: Object.keys(updates),
              persisted: persist,
              requires_restart: ["api_token"],
              errors: {},
            };
          }}
          onResetField={() => {}}
          onClose={() => {
            closedCount += 1;
          }}
        />
      ),
      { width: 140, height: 36 },
    );

    try {
      await setup.renderOnce();
      let frame = setup.captureCharFrame();

      const authCoords = findTextCoords(frame, "Auth & Security (1)");
      await setup.mockMouse.click(authCoords.x, authCoords.y);
      await setup.renderOnce();
      frame = setup.captureCharFrame();

      // Click secret value box to enter masked edit mode.
      const secretCoords = findTextCoords(frame, "••••••••");
      await setup.mockMouse.click(secretCoords.x, secretCoords.y);
      await setup.renderOnce();

      await setup.mockInput.typeText("new-secret-val");
      await setup.renderOnce();
      frame = setup.captureCharFrame();

      expect(frame).not.toContain("new-secret-val");
      expect(frame).not.toContain("dummy-secret-val");
      expect(frame).toContain("[1 pending]");

      // First Esc exits inline edit mode without closing the modal.
      setup.mockInput.pressEscape();
      await new Promise((r) => setTimeout(r, 40));
      await setup.renderOnce();
      expect(closedCount).toBe(0);

      // Preview diff must mask both old and new secret values.
      const previewBtn = findTextCoords(setup.captureCharFrame(), "[Preview Diff]");
      await setup.mockMouse.click(previewBtn.x, previewBtn.y);
      await new Promise((r) => setTimeout(r, 20));
      await setup.renderOnce();
      frame = setup.captureCharFrame();

      expect(previewCalls).toEqual([{ api_token: "new-secret-val" }]);
      expect(frame).not.toContain("new-secret-val");
      expect(frame).not.toContain("dummy-secret-val");
      expect(frame).toContain("api_token: •••••••• -> ••••••••");

      // Apply sends real typed secret, never bullets.
      const applyBtn = findTextCoords(frame, "[Apply (Session Only)]");
      await setup.mockMouse.click(applyBtn.x, applyBtn.y);
      await new Promise((r) => setTimeout(r, 20));
      await setup.renderOnce();

      expect(applyCalls).toEqual([{ api_token: "new-secret-val" }]);
    } finally {
      await setup.dispose();
    }
  });

  test("handleApply error displays error feedback without clearing pendingUpdates", async () => {
    const setup = await testRender(
      () => (
        <SettingsModal
          visible={true}
          schema={SAMPLE_SCHEMA}
          onPreview={() => null}
          onApply={async () => {
            throw new Error("backend write failed");
          }}
          onResetField={() => {}}
          onClose={() => {}}
        />
      ),
      { width: 140, height: 36 },
    );

    try {
      await setup.renderOnce();
      let frame = setup.captureCharFrame();

      const boolBtn = findTextCoords(frame, "[false]");
      await setup.mockMouse.click(boolBtn.x, boolBtn.y);
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(frame).toContain("[1 pending]");

      const applyBtn = findTextCoords(frame, "[Apply (Session Only)]");
      await setup.mockMouse.click(applyBtn.x, applyBtn.y);
      await new Promise((r) => setTimeout(r, 20));
      await setup.renderOnce();
      frame = setup.captureCharFrame();

      expect(frame).toContain("backend write failed");
      expect(frame).toContain("[1 pending]");
    } finally {
      await setup.dispose();
    }
  });

  test("secret input strips embedded control characters before staging", async () => {
    const applyCalls: Array<Record<string, unknown>> = [];
    const setup = await testRender(
      () => (
        <SettingsModal
          visible={true}
          schema={SAMPLE_SCHEMA}
          onPreview={() => null}
          onApply={(updates, persist) => {
            applyCalls.push({ ...updates });
            return {
              applied: Object.keys(updates),
              persisted: persist,
              requires_restart: ["api_token"],
              errors: {},
            };
          }}
          onResetField={() => {}}
          onClose={() => {}}
        />
      ),
      { width: 140, height: 36 },
    );

    try {
      await setup.renderOnce();
      let frame = setup.captureCharFrame();

      const authCoords = findTextCoords(frame, "Auth & Security (1)");
      await setup.mockMouse.click(authCoords.x, authCoords.y);
      await setup.renderOnce();
      frame = setup.captureCharFrame();

      const secretCoords = findTextCoords(frame, "••••••••");
      await setup.mockMouse.click(secretCoords.x, secretCoords.y);
      await setup.renderOnce();

      await setup.mockInput.typeText("abc\x07\x0bdef");
      await setup.renderOnce();

      setup.mockInput.pressEscape();
      await new Promise((r) => setTimeout(r, 40));
      await setup.renderOnce();

      const applyBtn = findTextCoords(
        setup.captureCharFrame(),
        "[Apply (Session Only)]",
      );
      await setup.mockMouse.click(applyBtn.x, applyBtn.y);
      await new Promise((r) => setTimeout(r, 20));
      await setup.renderOnce();

      expect(applyCalls).toEqual([{ api_token: "abcdef" }]);
    } finally {
      await setup.dispose();
    }
  });

  test("reverting a numeric field back to current_value clears pending state", async () => {
    const setup = await testRender(
      () => (
        <SettingsModal
          visible={true}
          schema={SAMPLE_SCHEMA}
          onPreview={() => null}
          onApply={() => null}
          onResetField={() => {}}
          onClose={() => {}}
        />
      ),
      { width: 140, height: 36 },
    );

    try {
      await setup.renderOnce();
      let frame = setup.captureCharFrame();

      const retriesLabel = findTextCoords(frame, "models.max_retries");
      await setup.mockMouse.click(retriesLabel.x, retriesLabel.y + 2);
      await setup.renderOnce();

      await setup.mockInput.typeText("5");
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(frame).toContain("[1 pending]");

      setup.mockInput.pressBackspace();
      await setup.renderOnce();
      frame = setup.captureCharFrame();
      expect(frame).not.toContain("[1 pending]");
    } finally {
      await setup.dispose();
    }
  });
});
