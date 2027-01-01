import { describe, expect, test } from "bun:test";
import { testRender } from "@opentui/solid";
import {
  ModelModal,
  type ProviderProbeResult,
  type ProviderUpsertPayload,
  type ProvidersCatalogData,
} from "../src/components/ModelModal";

const SAMPLE_CATALOG: ProvidersCatalogData = {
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
      models: ["llama3.2", "qwen2.5-coder"],
      default_model: "llama3.2",
    },
    {
      id: "openai",
      name: "openai",
      kind: "openai",
      configured: false,
      has_key: false,
      env_var: "OPENAI_API_KEY",
      base_url: "https://api.openai.com/v1",
      is_custom: false,
      reachable: null,
      models: ["gpt-4o-mini"],
      default_model: "gpt-4o-mini",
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
      reachable: null,
      models: ["custom-chat-v1"],
      default_model: "custom-chat-v1",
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
    {
      provider_id: "ollama",
      model_id: "qwen2.5-coder",
      display_name: "ollama / qwen2.5-coder",
      active: false,
      local: true,
    },
    {
      // Intentionally injected unconfigured provider model to verify strict filtering.
      provider_id: "openai",
      model_id: "gpt-4o-mini",
      display_name: "openai / gpt-4o-mini",
      active: false,
      local: false,
    },
    {
      provider_id: "local-gw",
      model_id: "custom-chat-v1",
      display_name: "Local Gateway / custom-chat-v1",
      active: false,
      local: false,
    },
  ],
};

describe("Wave 5 ModelModal", () => {
  test("renders nothing and ignores keyboard input when visible={false}", async () => {
    let closedCount = 0;
    let selectedCount = 0;
    const setup = await testRender(
      () => (
        <ModelModal
          visible={false}
          activeProvider="ollama"
          activeModel="llama3.2"
          catalog={SAMPLE_CATALOG}
          onSelectModel={() => {
            selectedCount += 1;
          }}
          onUpsertProvider={() => {}}
          onRemoveProvider={() => {}}
          onProbeProvider={() => null}
          onClose={() => {
            closedCount += 1;
          }}
        />
      ),
      { width: 110, height: 28 },
    );

    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();
      expect(frame).not.toContain("Model & Provider Settings");
      expect(frame).not.toContain("llama3.2");

      setup.mockInput.pressEscape();
      setup.mockInput.pressEnter();
      await new Promise((resolve) => setTimeout(resolve, 60));
      await setup.renderOnce();
      expect(closedCount).toBe(0);
      expect(selectedCount).toBe(0);
    } finally {
      await setup.dispose();
    }
  });

  test("Tab 1 strictly filters out unconfigured providers' models and selects a configured model", async () => {
    const selected: Array<{ providerId: string; modelId: string; persist: boolean }> = [];
    let closedCount = 0;

    const setup = await testRender(
      () => (
        <ModelModal
          visible={true}
          activeProvider="ollama"
          activeModel="llama3.2"
          catalog={SAMPLE_CATALOG}
          onSelectModel={(providerId, modelId, persist) => {
            selected.push({ providerId, modelId, persist });
          }}
          onUpsertProvider={() => {}}
          onRemoveProvider={() => {}}
          onProbeProvider={() => null}
          onClose={() => {
            closedCount += 1;
          }}
        />
      ),
      { width: 110, height: 28 },
    );

    try {
      await setup.renderOnce();
      const frame = setup.captureCharFrame();

      expect(frame).toContain("Model & Provider Settings");
      expect(frame).toContain("[Persist to .env: ON]");
      expect(frame).toContain("3 models");
      expect(frame).toContain("llama3.2");
      expect(frame).toContain("qwen2.5-coder");
      expect(frame).toContain("custom-chat-v1");
      expect(frame).toContain("● active");

      // Strict configured-only invariant: unconfigured openai model must never render in Tab 1.
      expect(frame).not.toContain("gpt-4o-mini");

      // Navigate down to second configured model (qwen2.5-coder) and press Enter.
      setup.mockInput.pressArrow("down");
      await setup.renderOnce();
      setup.mockInput.pressEnter();
      await new Promise((resolve) => setTimeout(resolve, 20));
      await setup.renderOnce();

      expect(selected).toEqual([
        { providerId: "ollama", modelId: "qwen2.5-coder", persist: true },
      ]);

      // Close with Escape.
      setup.mockInput.pressEscape();
      await new Promise((resolve) => setTimeout(resolve, 60));
      await setup.renderOnce();
      expect(closedCount).toBe(1);
    } finally {
      await setup.dispose();
    }
  });

  test("Tab 2 renders providers, runs live Probe showing latency, and handles Add/Edit/Remove", async () => {
    const probedIds: string[] = [];
    const upserted: ProviderUpsertPayload[] = [];
    const removedIds: string[] = [];
    let closedCount = 0;

    const setup = await testRender(
      () => (
        <ModelModal
          visible={true}
          activeProvider="ollama"
          activeModel="llama3.2"
          catalog={SAMPLE_CATALOG}
          onSelectModel={() => {}}
          onUpsertProvider={(payload) => {
            upserted.push(payload);
          }}
          onRemoveProvider={(providerId) => {
            removedIds.push(providerId);
          }}
          onProbeProvider={async (providerId): Promise<ProviderProbeResult> => {
            probedIds.push(providerId);
            return {
              provider_id: providerId,
              reachable: true,
              latency_ms: 42.3,
              models: ["llama3.2", "qwen2.5-coder", "mistral"],
              error: null,
            };
          }}
          onClose={() => {
            closedCount += 1;
          }}
        />
      ),
      { width: 120, height: 30 },
    );

    try {
      await setup.renderOnce();

      // Switch to Providers tab using Tab key.
      setup.mockInput.pressTab();
      await setup.renderOnce();

      const tab2Frame = setup.captureCharFrame();
      expect(tab2Frame).toContain("2/3 configured");
      expect(tab2Frame).toContain("[+ Add Provider]");
      expect(tab2Frame).toContain("ollama");
      expect(tab2Frame).toContain("openai");
      expect(tab2Frame).toContain("Local Gateway");
      expect(tab2Frame).toContain("http://127.0.0.1:11434");
      expect(tab2Frame).toContain("http://127.0.0.1:8080/v1");
      expect(tab2Frame).toContain("configured");
      expect(tab2Frame).toContain("unconfigured");
      expect(tab2Frame).toContain("[Probe]");
      expect(tab2Frame).toContain("[Edit]");
      expect(tab2Frame).toContain("[Remove]");

      // Trigger live Probe for selected provider (ollama).
      setup.mockInput.pressKey("p");
      await new Promise((resolve) => setTimeout(resolve, 40));
      await setup.renderOnce();

      expect(probedIds).toEqual(["ollama"]);
      const probedFrame = setup.captureCharFrame();
      expect(probedFrame).toContain("reachable");
      expect(probedFrame).toContain("42ms");
      expect(probedFrame).toContain("3 discovered models");

      // Trigger Add Provider form.
      setup.mockInput.pressKey("a");
      await setup.renderOnce();
      expect(setup.captureCharFrame()).toContain("Add Custom Provider");

      // Type id, tab to label, tab to kind (cycle), tab to base_url, tab to api_key (masked), tab to default_model.
      await setup.mockInput.typeText("vllm-box");
      await setup.renderOnce();
      setup.mockInput.pressTab();
      await setup.renderOnce();
      await setup.mockInput.typeText("VLLM Box");
      await setup.renderOnce();
      setup.mockInput.pressTab(); // kind
      await setup.renderOnce();
      setup.mockInput.pressTab(); // base_url
      await setup.renderOnce();
      await setup.mockInput.typeText("http://127.0.0.1:9000/v1");
      await setup.renderOnce();
      setup.mockInput.pressTab(); // api_key
      await setup.renderOnce();
      await setup.mockInput.typeText("dummy-api-key");
      await setup.renderOnce();

      // Verify secret is masked in the rendered terminal buffer.
      const maskedFrame = setup.captureCharFrame();
      expect(maskedFrame).not.toContain("dummy-api-key");
      expect(maskedFrame).toContain("••••••••");

      setup.mockInput.pressTab(); // default_model
      await setup.renderOnce();
      await setup.mockInput.typeText("qwen3-8b");
      await setup.renderOnce();

      setup.mockInput.pressEnter();
      await new Promise((resolve) => setTimeout(resolve, 40));
      await setup.renderOnce();

      expect(upserted.length).toBe(1);
      expect(upserted[0]).toEqual({
        id: "vllm-box",
        name: "VLLM Box",
        kind: "openai_compat",
        base_url: "http://127.0.0.1:9000/v1",
        api_key: "dummy-api-key",
        default_model: "qwen3-8b",
      });

      // Open Edit form on selected provider (ollama), provide a replacement API key, and save.
      setup.mockInput.pressKey("e");
      await setup.renderOnce();
      expect(setup.captureCharFrame()).toContain("Edit Provider: ollama");
      await setup.mockInput.typeText("dummy-api-key");
      await setup.renderOnce();
      setup.mockInput.pressEnter();
      await new Promise((resolve) => setTimeout(resolve, 40));
      await setup.renderOnce();

      expect(upserted.length).toBe(2);
      expect(upserted[1]?.id).toBe("ollama");

      // Remove selected provider (ollama).
      setup.mockInput.pressKey("x");
      await new Promise((resolve) => setTimeout(resolve, 40));
      await setup.renderOnce();
      expect(removedIds).toEqual(["ollama"]);

      // Esc closes modal.
      setup.mockInput.pressEscape();
      await new Promise((resolve) => setTimeout(resolve, 60));
      await setup.renderOnce();
      expect(closedCount).toBe(1);
    } finally {
      await setup.dispose();
    }
  });

  test("pressing Esc inside Add/Edit form closes only the form and keeps modal open", async () => {
    let closedCount = 0;
    const setup = await testRender(
      () => (
        <ModelModal
          visible={true}
          activeProvider="ollama"
          activeModel="llama3.2"
          catalog={SAMPLE_CATALOG}
          onSelectModel={() => {}}
          onUpsertProvider={() => {}}
          onRemoveProvider={() => {}}
          onProbeProvider={() => null}
          onClose={() => {
            closedCount += 1;
          }}
        />
      ),
      { width: 120, height: 30 },
    );

    try {
      await setup.renderOnce();

      // Switch to Providers tab and open Add form.
      setup.mockInput.pressTab();
      await setup.renderOnce();
      setup.mockInput.pressKey("a");
      await setup.renderOnce();
      expect(setup.captureCharFrame()).toContain("Add Custom Provider");

      // Esc closes only the Add form, not the modal.
      setup.mockInput.pressEscape();
      await new Promise((resolve) => setTimeout(resolve, 60));
      await setup.renderOnce();
      expect(closedCount).toBe(0);
      expect(setup.captureCharFrame()).not.toContain("Add Custom Provider");
      expect(setup.captureCharFrame()).toContain("Model & Provider Settings");

      // Open Edit form on built-in provider (ollama) and verify read-only indicator.
      setup.mockInput.pressKey("e");
      await setup.renderOnce();
      expect(setup.captureCharFrame()).toContain(
        "Edit Provider: ollama (built-in — api_key only)",
      );

      // Esc closes only the Edit form, not the modal.
      setup.mockInput.pressEscape();
      await new Promise((resolve) => setTimeout(resolve, 60));
      await setup.renderOnce();
      expect(closedCount).toBe(0);
      expect(setup.captureCharFrame()).toContain("[+ Add Provider]");

      // Final Esc closes the modal itself.
      setup.mockInput.pressEscape();
      await new Promise((resolve) => setTimeout(resolve, 60));
      await setup.renderOnce();
      expect(closedCount).toBe(1);
    } finally {
      await setup.dispose();
    }
  });

  test("clicking a kind pill selects that exact kind without bubbling", async () => {
    const upserted: ProviderUpsertPayload[] = [];
    const setup = await testRender(
      () => (
        <ModelModal
          visible={true}
          activeProvider="ollama"
          activeModel="llama3.2"
          catalog={SAMPLE_CATALOG}
          onSelectModel={() => {}}
          onUpsertProvider={(payload) => {
            upserted.push(payload);
          }}
          onRemoveProvider={() => {}}
          onProbeProvider={() => null}
          onClose={() => {}}
        />
      ),
      { width: 120, height: 30 },
    );

    try {
      await setup.renderOnce();
      setup.mockInput.pressTab();
      await setup.renderOnce();
      setup.mockInput.pressKey("a");
      await setup.renderOnce();

      await setup.mockInput.typeText("gw-kind-test");
      await setup.renderOnce();

      const frame = setup.captureCharFrame();
      const lines = frame.split("\n");
      let googleCoords: { x: number; y: number } | null = null;
      for (let y = 0; y < lines.length; y++) {
        const x = lines[y]!.indexOf("google");
        if (x >= 0) {
          googleCoords = { x: x + 2, y };
          break;
        }
      }
      expect(googleCoords).not.toBeNull();
      await setup.mockMouse.click(googleCoords!.x, googleCoords!.y);
      await setup.renderOnce();

      setup.mockInput.pressEnter();
      await new Promise((resolve) => setTimeout(resolve, 40));
      await setup.renderOnce();

      expect(upserted.length).toBe(1);
      expect(upserted[0]?.kind).toBe("google");
    } finally {
      await setup.dispose();
    }
  });

  test("submitting built-in provider edit with empty api_key shows validation error without calling onUpsertProvider", async () => {
    const upserted: ProviderUpsertPayload[] = [];
    const setup = await testRender(
      () => (
        <ModelModal
          visible={true}
          activeProvider="ollama"
          activeModel="llama3.2"
          catalog={SAMPLE_CATALOG}
          onSelectModel={() => {}}
          onUpsertProvider={(payload) => {
            upserted.push(payload);
          }}
          onRemoveProvider={() => {}}
          onProbeProvider={() => null}
          onClose={() => {}}
        />
      ),
      { width: 120, height: 30 },
    );

    try {
      await setup.renderOnce();
      setup.mockInput.pressTab();
      await setup.renderOnce();
      setup.mockInput.pressKey("e");
      await setup.renderOnce();

      const editFrame = setup.captureCharFrame();
      expect(editFrame).toContain("Edit Provider: ollama");
      expect(editFrame).toContain("Esc Cancel");

      setup.mockInput.pressEnter();
      await new Promise((resolve) => setTimeout(resolve, 40));
      await setup.renderOnce();

      expect(upserted.length).toBe(0);
      expect(setup.captureCharFrame()).toContain(
        "API key is required to update a built-in provider.",
      );
    } finally {
      await setup.dispose();
    }
  });
});
