import { describe, expect, test } from "bun:test";
import { testRender } from "@opentui/solid";
import { App } from "../src/App";
import { ControlPlaneClient } from "../src/bridge/client";
import type {
  ConnectionStatus,
  ControlPlaneStatus,
  ControlPlaneWsFrame,
  ProviderProbeResponse,
  ProviderRemoveResponse,
  ProvidersCatalogResponse,
  ProviderSummary,
  ProviderUpsertRequest,
  SelectModelResponse,
  SettingsPatchApplyResponse,
  SettingsPatchPreviewResponse,
  SettingsResetResponse,
  SettingsSchemaResponse,
} from "../src/bridge/types";

const SAMPLE_STATUS: ControlPlaneStatus = {
  app_name: "PAA",
  version: "0.1.0",
  connection_status: "connected",
  project_name: "paa-workspace",
  repo_root: "/repo",
  git_branch: "feat/tui-wave5",
  active_model: "echo-1",
  active_provider: "echo",
  active_agent: "News AI",
  permission_policy: "ASK",
  context_tokens_used: 1200,
  context_tokens_limit: 100000,
  pending_gates_count: 0,
  active_tasks_count: 0,
};

const SAMPLE_CATALOG: ProvidersCatalogResponse = {
  providers: [
    {
      id: "echo",
      name: "echo",
      kind: "echo",
      configured: true,
      has_key: false,
      env_var: null,
      base_url: null,
      is_custom: false,
      reachable: true,
      models: ["echo-1"],
      default_model: "echo-1",
    },
    {
      id: "openai",
      name: "openai",
      kind: "openai",
      configured: true,
      has_key: true,
      env_var: "OPENAI_API_KEY",
      base_url: "https://api.openai.com/v1",
      is_custom: false,
      reachable: null,
      models: ["gpt-4.1-mini"],
      default_model: "gpt-4.1-mini",
    },
    {
      id: "anthropic",
      name: "anthropic",
      kind: "anthropic",
      configured: false,
      has_key: false,
      env_var: "ANTHROPIC_API_KEY",
      base_url: "https://api.anthropic.com",
      is_custom: false,
      reachable: null,
      models: ["claude-unconfigured-99"],
      default_model: "claude-unconfigured-99",
    },
  ],
  available_models: [
    {
      provider_id: "echo",
      model_id: "echo-1",
      display_name: "echo / echo-1",
      active: true,
      local: true,
    },
    {
      provider_id: "openai",
      model_id: "gpt-4.1-mini",
      display_name: "openai / gpt-4.1-mini",
      active: false,
      local: false,
    },
  ],
  active_provider: "echo",
  active_model: "echo-1",
};

const SAMPLE_SCHEMA: SettingsSchemaResponse = {
  topics: [
    {
      id: "models_providers",
      label: "Models & Providers",
      count: 1,
      modified_count: 1,
    },
    {
      id: "ui_tui",
      label: "UI & TUI",
      count: 1,
      modified_count: 0,
    },
  ],
  fields: [
    {
      name: "models.local_model",
      env_var: "PAA_MODELS__LOCAL_MODEL",
      topic: "models_providers",
      topic_label: "Models & Providers",
      type_kind: "str",
      choices: [],
      default_value: "qwen2.5:7b",
      current_value: "echo-1",
      is_secret: false,
      is_set: true,
      description: "Default local model identifier",
      deprecated: false,
      hot_reloadable: true,
      source: "dotenv",
      constraints: {},
    },
    {
      name: "chat.tools_enabled",
      env_var: "PAA_CHAT__TOOLS_ENABLED",
      topic: "ui_tui",
      topic_label: "UI & TUI",
      type_kind: "bool",
      choices: [],
      default_value: true,
      current_value: true,
      is_secret: false,
      is_set: false,
      description: "Enable interactive tools in chat",
      deprecated: false,
      hot_reloadable: true,
      source: "default",
      constraints: {},
    },
  ],
  total_count: 2,
  env_file: "/repo/.env",
};

async function flushAsync(renderOnce: () => Promise<void>, ticks = 4) {
  for (let i = 0; i < ticks; i++) {
    await new Promise((r) => setTimeout(r, 10));
    await renderOnce();
  }
}

interface RecordedCall {
  url: string;
  method: string;
  headers: Record<string, string>;
  body: unknown;
}

function createRecordingFetch(
  handler: (call: RecordedCall) => { status?: number; body: unknown },
) {
  const calls: RecordedCall[] = [];
  const fetchImpl = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input.toString();
    const method = init?.method ?? "GET";
    const headers = (init?.headers ?? {}) as Record<string, string>;
    const body =
      typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    const call: RecordedCall = { url, method, headers, body };
    calls.push(call);
    const res = handler(call);
    return new Response(JSON.stringify(res.body), {
      status: res.status ?? 200,
      headers: { "Content-Type": "application/json" },
    });
  }) as typeof fetch;
  return { calls, fetchImpl };
}

function createMockAppClient(overrides?: {
  getProviders?: (probeLocal?: boolean) => Promise<ProvidersCatalogResponse>;
  selectModel?: (
    providerId: string,
    modelId: string,
    persist?: boolean,
  ) => Promise<SelectModelResponse>;
  upsertProvider?: (payload: ProviderUpsertRequest) => Promise<ProviderSummary>;
  removeProvider?: (providerId: string) => Promise<ProviderRemoveResponse>;
  probeProvider?: (providerId: string) => Promise<ProviderProbeResponse>;
  getSettingsSchema?: () => Promise<SettingsSchemaResponse>;
  previewSettings?: (
    updates: Record<string, unknown>,
  ) => Promise<SettingsPatchPreviewResponse>;
  applySettings?: (
    updates: Record<string, unknown>,
    persist: boolean,
  ) => Promise<SettingsPatchApplyResponse>;
  resetSetting?: (fieldName: string) => Promise<SettingsResetResponse>;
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
    getDashboard: async () => ({ tasks: [], pending_gates_count: 0 }),
    listWorkspaceFiles: async () => ({ files: [] }),
    getSkillsCatalog: async () => ({ skills: [] }),
    getProviders: overrides?.getProviders ?? (async () => SAMPLE_CATALOG),
    selectModel:
      overrides?.selectModel ??
      (async (providerId, modelId, persist = true) => ({
        active_provider: providerId,
        active_model: modelId,
        persisted: persist,
      })),
    upsertProvider:
      overrides?.upsertProvider ??
      (async (payload) => ({
        id: payload.id,
        name: payload.name ?? payload.id,
        kind: payload.kind ?? "openai_compat",
        configured: true,
        has_key: Boolean(payload.api_key),
        env_var: payload.env_var ?? null,
        base_url: payload.base_url ?? null,
        is_custom: true,
        reachable: null,
        models: payload.models ?? [],
        default_model: payload.default_model ?? null,
      })),
    removeProvider:
      overrides?.removeProvider ??
      (async (providerId) => ({ provider_id: providerId, removed: true })),
    probeProvider:
      overrides?.probeProvider ??
      (async (providerId) => ({
        provider_id: providerId,
        reachable: true,
        latency_ms: 12.5,
        models: ["echo-1"],
        error: null,
      })),
    getSettingsSchema:
      overrides?.getSettingsSchema ?? (async () => SAMPLE_SCHEMA),
    previewSettings:
      overrides?.previewSettings ??
      (async (updates) => ({
        valid: true,
        diffs: Object.entries(updates).map(([name, new_value]) => ({
          name,
          env_var: `PAA_${name.replace(/\./g, "__").toUpperCase()}`,
          old_value: "old",
          new_value,
          hot_reloadable: true,
          valid: true,
          error: null,
        })),
        errors: {},
        requires_restart: [],
      })),
    applySettings:
      overrides?.applySettings ??
      (async (updates, persist) => ({
        applied: Object.keys(updates),
        persisted: persist,
        requires_restart: [],
        errors: {},
      })),
    resetSetting:
      overrides?.resetSetting ??
      (async (fieldName) => ({ field_name: fieldName, reset: true })),
  } as unknown as ControlPlaneClient;
}

describe("Wave 5 ControlPlaneClient typed CRUD methods", () => {
  test("getSettingsSchema, previewSettings, applySettings, and resetSetting hit exact routes", async () => {
    const { calls, fetchImpl } = createRecordingFetch((call) => {
      if (call.url.endsWith("/settings/schema")) {
        return { body: SAMPLE_SCHEMA };
      }
      if (call.url.endsWith("/settings/preview")) {
        return {
          body: {
            valid: true,
            diffs: [
              {
                name: "models.local_model",
                env_var: "PAA_MODELS__LOCAL_MODEL",
                old_value: "echo-1",
                new_value: "llama3.2",
                hot_reloadable: true,
                valid: true,
                error: null,
              },
            ],
            errors: {},
            requires_restart: [],
          } satisfies SettingsPatchPreviewResponse,
        };
      }
      if (call.method === "PATCH" && call.url.endsWith("/settings")) {
        return {
          body: {
            applied: ["models.local_model"],
            persisted: true,
            requires_restart: [],
            errors: {},
          } satisfies SettingsPatchApplyResponse,
        };
      }
      if (call.method === "DELETE" && call.url.includes("/settings/")) {
        return {
          body: {
            field_name: "models.local_model",
            reset: true,
          } satisfies SettingsResetResponse,
        };
      }
      return { status: 404, body: { detail: "not found" } };
    });

    const client = new ControlPlaneClient({
      baseUrl: "http://127.0.0.1:8787",
      token: "dummy-token",
      fetchImpl,
    });

    const schema = await client.getSettingsSchema();
    expect(schema.total_count).toBe(2);
    expect(schema.fields[0]?.name).toBe("models.local_model");

    const preview = await client.previewSettings({
      "models.local_model": "llama3.2",
    });
    expect(preview.valid).toBe(true);
    expect(preview.diffs[0]?.new_value).toBe("llama3.2");

    const applied = await client.applySettings(
      { "models.local_model": "llama3.2" },
      true,
    );
    expect(applied.persisted).toBe(true);
    expect(applied.applied).toEqual(["models.local_model"]);

    const reset = await client.resetSetting("models.local_model");
    expect(reset.field_name).toBe("models.local_model");
    expect(reset.reset).toBe(true);

    expect(calls.length).toBe(4);
    expect(calls[0]?.method).toBe("GET");
    expect(calls[0]?.url).toBe("http://127.0.0.1:8787/settings/schema");
    expect(calls[0]?.headers.Authorization).toBe("Bearer dummy-token");

    expect(calls[1]?.method).toBe("POST");
    expect(calls[1]?.url).toBe("http://127.0.0.1:8787/settings/preview");
    expect(calls[1]?.body).toEqual({
      updates: { "models.local_model": "llama3.2" },
      persist: false,
    });

    expect(calls[2]?.method).toBe("PATCH");
    expect(calls[2]?.url).toBe("http://127.0.0.1:8787/settings");
    expect(calls[2]?.body).toEqual({
      updates: { "models.local_model": "llama3.2" },
      persist: true,
    });

    expect(calls[3]?.method).toBe("DELETE");
    expect(calls[3]?.url).toBe(
      "http://127.0.0.1:8787/settings/models.local_model",
    );
  });

  test("getProviders, upsertProvider, removeProvider, probeProvider, and selectModel hit exact routes", async () => {
    const { calls, fetchImpl } = createRecordingFetch((call) => {
      if (call.method === "GET" && call.url.includes("/providers")) {
        return { body: SAMPLE_CATALOG };
      }
      if (call.method === "POST" && call.url.endsWith("/providers")) {
        return {
          body: {
            id: "my-local",
            name: "My Local",
            kind: "openai_compat",
            configured: true,
            has_key: true,
            env_var: "MY_LOCAL_API_KEY",
            base_url: "http://127.0.0.1:9000/v1",
            is_custom: true,
            reachable: null,
            models: ["local-1"],
            default_model: "local-1",
          } satisfies ProviderSummary,
        };
      }
      if (call.method === "POST" && call.url.endsWith("/providers/my-local/probe")) {
        return {
          body: {
            provider_id: "my-local",
            reachable: true,
            latency_ms: 14.2,
            models: ["local-1", "local-2"],
            error: null,
          } satisfies ProviderProbeResponse,
        };
      }
      if (call.method === "DELETE" && call.url.endsWith("/providers/my-local")) {
        return {
          body: {
            provider_id: "my-local",
            removed: true,
          } satisfies ProviderRemoveResponse,
        };
      }
      if (call.method === "POST" && call.url.endsWith("/providers/select-model")) {
        return {
          body: {
            active_provider: "openai",
            active_model: "gpt-4.1-mini",
            persisted: true,
          } satisfies SelectModelResponse,
        };
      }
      return { status: 404, body: { detail: "not found" } };
    });

    const client = new ControlPlaneClient({
      baseUrl: "http://127.0.0.1:8787",
      token: "dummy-token",
      fetchImpl,
    });

    const catalog = await client.getProviders(true);
    expect(catalog.available_models.length).toBe(2);

    const upserted = await client.upsertProvider({
      id: "my-local",
      name: "My Local",
      kind: "openai_compat",
      api_key: "dummy-api-key",
      base_url: "http://127.0.0.1:9000/v1",
      default_model: "local-1",
      models: ["local-1"],
    });
    expect(upserted.id).toBe("my-local");
    expect(upserted.has_key).toBe(true);

    const probe = await client.probeProvider("my-local");
    expect(probe.reachable).toBe(true);
    expect(probe.models).toEqual(["local-1", "local-2"]);

    const removed = await client.removeProvider("my-local");
    expect(removed.removed).toBe(true);

    const selected = await client.selectModel("openai", "gpt-4.1-mini", true);
    expect(selected.active_provider).toBe("openai");
    expect(selected.active_model).toBe("gpt-4.1-mini");
    expect(selected.persisted).toBe(true);

    expect(calls.length).toBe(5);
    expect(calls[0]?.url).toBe("http://127.0.0.1:8787/providers?probe_local=true");
    expect(calls[1]?.method).toBe("POST");
    expect(calls[1]?.body).toEqual({
      id: "my-local",
      name: "My Local",
      kind: "openai_compat",
      api_key: "dummy-api-key",
      base_url: "http://127.0.0.1:9000/v1",
      default_model: "local-1",
      models: ["local-1"],
    });
    expect(calls[2]?.url).toBe("http://127.0.0.1:8787/providers/my-local/probe");
    expect(calls[3]?.method).toBe("DELETE");
    expect(calls[3]?.url).toBe("http://127.0.0.1:8787/providers/my-local");
    expect(calls[4]?.body).toEqual({
      provider_id: "openai",
      model_id: "gpt-4.1-mini",
      persist: true,
    });
  });
});

describe("Wave 5 App.tsx /model and /settings integration", () => {
  test("/model opens ModelModal with configured-only models and updates HeaderBar on selection", async () => {
    let getProvidersCalls = 0;
    const selectedCalls: Array<[string, string, boolean | undefined]> = [];

    const client = createMockAppClient({
      getProviders: async () => {
        getProvidersCalls += 1;
        return SAMPLE_CATALOG;
      },
      selectModel: async (providerId, modelId, persist) => {
        selectedCalls.push([providerId, modelId, persist]);
        return {
          active_provider: providerId,
          active_model: modelId,
          persisted: persist ?? true,
        };
      },
    });

    const testSetup = await testRender(
      () => <App client={client} initialState={{ status: SAMPLE_STATUS }} />,
      { width: 120, height: 36 },
    );

    try {
      await flushAsync(testSetup.renderOnce);
      expect(getProvidersCalls).toBe(0);

      // Open /model modal via slash command
      testSetup.mockInput.typeText("/model");
      await flushAsync(testSetup.renderOnce, 2);
      testSetup.mockInput.pressEnter();
      await flushAsync(testSetup.renderOnce, 2);
      testSetup.mockInput.pressEnter();
      await flushAsync(testSetup.renderOnce, 6);

      expect(getProvidersCalls).toBe(1);
      const modelFrame = testSetup.captureCharFrame();
      expect(modelFrame).toContain("gpt-4.1-mini");
      expect(modelFrame).not.toContain("claude-unconfigured-99");

      // Move down to gpt-4.1-mini and select with Enter
      testSetup.mockInput.pressArrow("down");
      await flushAsync(testSetup.renderOnce, 2);
      testSetup.mockInput.pressEnter();
      await flushAsync(testSetup.renderOnce, 6);

      expect(selectedCalls).toEqual([["openai", "gpt-4.1-mini", true]]);
      const afterSelect = testSetup.captureCharFrame();
      expect(afterSelect).toContain("gpt-4.1-mini");
    } finally {
      testSetup.renderer.destroy();
    }
  });

  test("/settings opens SettingsModal, lazy-loads schema, and renders topics and fields", async () => {
    let schemaCalls = 0;

    const client = createMockAppClient({
      getSettingsSchema: async () => {
        schemaCalls += 1;
        return SAMPLE_SCHEMA;
      },
    });

    const testSetup = await testRender(
      () => <App client={client} initialState={{ status: SAMPLE_STATUS }} />,
      { width: 120, height: 36 },
    );

    try {
      await flushAsync(testSetup.renderOnce);
      expect(schemaCalls).toBe(0);

      // Open /settings modal via slash command
      testSetup.mockInput.typeText("/settings");
      await flushAsync(testSetup.renderOnce, 2);
      testSetup.mockInput.pressEnter();
      await flushAsync(testSetup.renderOnce, 2);
      testSetup.mockInput.pressEnter();
      await flushAsync(testSetup.renderOnce, 6);

      expect(schemaCalls).toBe(1);
      const settingsFrame = testSetup.captureCharFrame();
      expect(settingsFrame).toContain("Models & Providers");
      expect(settingsFrame).toContain("models.local_model");
    } finally {
      testSetup.renderer.destroy();
    }
  });
});
