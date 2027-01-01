import {
  For,
  Show,
  createEffect,
  createMemo,
  createSelector,
  createSignal,
  type Component,
} from "solid-js";
import { useKeyboard } from "@opentui/solid";
import type { InputRenderable, KeyEvent } from "@opentui/core";
import { THEME } from "../theme/palette";
import { maskSecret, stripTerminalControls } from "../utils/sanitize";

export type ProviderUpsertKind =
  | "openai_compat"
  | "anthropic"
  | "google"
  | "ollama"
  | "builtin";

/** Matches `ModelOption` in `src/paa/api/providers_bridge.py`. */
export interface ProviderModelOption {
  provider_id: string;
  model_id: string;
  display_name: string;
  active?: boolean;
  local?: boolean;
}

/** Matches `ProviderSummary` in `src/paa/api/providers_bridge.py`. */
export interface ProviderSummary {
  id: string;
  name: string;
  kind: string;
  configured: boolean;
  has_key: boolean;
  env_var: string | null;
  base_url: string | null;
  is_custom: boolean;
  reachable?: boolean | null;
  models: string[];
  default_model?: string | null;
}

/** Matches `ProvidersCatalogResponse` in `src/paa/api/providers_bridge.py`. */
export interface ProvidersCatalogData {
  providers: ProviderSummary[];
  available_models: ProviderModelOption[];
  active_provider: string | null;
  active_model: string | null;
}

/** Matches `ProviderUpsertRequest` in `src/paa/api/providers_bridge.py`. */
export interface ProviderUpsertPayload {
  id: string;
  name?: string | null;
  kind?: ProviderUpsertKind;
  api_key?: string | null;
  env_var?: string | null;
  base_url?: string | null;
  default_model?: string | null;
  models?: string[];
}

/** Matches `ProviderProbeResponse` in `src/paa/api/providers_bridge.py`. */
export interface ProviderProbeResult {
  provider_id: string;
  reachable: boolean;
  latency_ms: number;
  models: string[];
  error?: string | null;
}

/** Matches `SelectModelResponse` in `src/paa/api/providers_bridge.py`. */
export interface SelectModelResult {
  active_provider: string;
  active_model: string;
  persisted: boolean;
}

export interface ModelModalProps {
  visible: boolean;
  loading?: boolean;
  error?: string | null;
  activeProvider: string;
  activeModel: string;
  catalog: ProvidersCatalogData | null;
  onSelectModel: (
    providerId: string,
    modelId: string,
    persist: boolean,
  ) => Promise<void> | void;
  onUpsertProvider: (payload: ProviderUpsertPayload) => Promise<void> | void;
  onRemoveProvider: (providerId: string) => Promise<void> | void;
  onProbeProvider: (
    providerId: string,
  ) => Promise<ProviderProbeResult | null> | ProviderProbeResult | null;
  onRefresh?: (probeLocal?: boolean) => Promise<void> | void;
  onClose: () => void;
}

type ModalTabId = "models" | "providers";
type FormFieldId =
  | "id"
  | "label"
  | "kind"
  | "base_url"
  | "api_key"
  | "default_model";

const FORM_FIELDS: ReadonlyArray<FormFieldId> = [
  "id",
  "label",
  "kind",
  "base_url",
  "api_key",
  "default_model",
];

const PROVIDER_KINDS: ReadonlyArray<ProviderUpsertKind> = [
  "openai_compat",
  "anthropic",
  "google",
  "ollama",
  "builtin",
];

function isValidKind(value: string): value is ProviderUpsertKind {
  return (PROVIDER_KINDS as ReadonlyArray<string>).includes(value);
}

function truncateText(text: string, maxLen: number): string {
  if (text.length <= maxLen) return text;
  if (maxLen <= 1) return "…";
  return `${text.slice(0, maxLen - 1)}…`;
}

function formatLatency(ms: number): string {
  if (!Number.isFinite(ms)) return "?ms";
  return ms >= 100 ? `${Math.round(ms)}ms` : `${ms.toFixed(ms < 10 ? 1 : 0)}ms`;
}

/**
 * Centered `/model` modal with two tabs:
 * - Models: strictly configured-only model selector with search & `.env` persist toggle.
 * - Providers: full built-in + custom provider CRUD, live reachability probe, and inline form.
 */
export const ModelModal: Component<ModelModalProps> = (props) => {
  const [activeTab, setActiveTab] = createSignal<ModalTabId>("models");
  const [searchQuery, setSearchQuery] = createSignal("");
  const [persistToEnv, setPersistToEnv] = createSignal(true);
  const [modelIndex, setModelIndex] = createSignal(0);
  const [providerIndex, setProviderIndex] = createSignal(0);

  // Per-provider live probe state (maps providerId -> monotonic request seq)
  const [probingIds, setProbingIds] = createSignal<Record<string, number>>({});
  const [probeResults, setProbeResults] = createSignal<
    Record<string, ProviderProbeResult>
  >({});
  const [actionError, setActionError] = createSignal<string | null>(null);
  const [busyAction, setBusyAction] = createSignal(false);
  let probeSeq = 0;
  let submitSeq = 0;

  // Inline Add/Edit Provider form state
  const [formOpen, setFormOpen] = createSignal(false);
  const [formMode, setFormMode] = createSignal<"add" | "edit">("add");
  const [formIsCustom, setFormIsCustom] = createSignal(true);
  const [activeField, setActiveField] = createSignal<FormFieldId>("id");
  const [formId, setFormId] = createSignal("");
  const [formLabel, setFormLabel] = createSignal("");
  const [formKind, setFormKind] =
    createSignal<ProviderUpsertKind>("openai_compat");
  const [formBaseUrl, setFormBaseUrl] = createSignal("");
  const [formApiKey, setFormApiKey] = createSignal("");
  const [formHasExistingKey, setFormHasExistingKey] = createSignal(false);
  const [formDefaultModel, setFormDefaultModel] = createSignal("");

  let searchInputRef: InputRenderable | undefined;
  let idInputRef: InputRenderable | undefined;
  let labelInputRef: InputRenderable | undefined;
  let baseUrlInputRef: InputRenderable | undefined;
  let defaultModelInputRef: InputRenderable | undefined;

  createEffect(() => {
    submitSeq += 1;
    setFormOpen(false);
    setFormApiKey("");
    setBusyAction(false);
    if (props.visible) {
      setActionError(null);
      setModelIndex(0);
      setProviderIndex(0);
    }
  });

  const allProviders = createMemo<ProviderSummary[]>(
    () => props.catalog?.providers ?? [],
  );

  const configuredProviderIds = createMemo<Set<string>>(() => {
    const ids = new Set<string>();
    for (const p of allProviders()) {
      if (p.configured) {
        ids.add(p.id);
      }
    }
    return ids;
  });

  const configuredProviderCount = createMemo(
    () => configuredProviderIds().size,
  );

  const normalizedQuery = createMemo(() => searchQuery().trim().toLowerCase());

  const indexedModels = createMemo<
    Array<{ model: ProviderModelOption; haystack: string }>
  >(() =>
    (props.catalog?.available_models ?? []).map((model) => ({
      model,
      haystack: `${model.model_id}\0${model.provider_id}\0${model.display_name}`.toLowerCase(),
    })),
  );

  // Strict configured-only filter: never expose models belonging to unconfigured providers.
  const configuredModels = createMemo<ProviderModelOption[]>(() => {
    const allowed = configuredProviderIds();
    const q = normalizedQuery();
    const out: ProviderModelOption[] = [];
    for (const entry of indexedModels()) {
      if (!allowed.has(entry.model.provider_id)) continue;
      if (q && !entry.haystack.includes(q)) continue;
      out.push(entry.model);
    }
    return out;
  });

  const clampedModelIndex = createMemo(() => {
    const len = configuredModels().length;
    if (len === 0) return 0;
    return Math.min(Math.max(modelIndex(), 0), len - 1);
  });

  const clampedProviderIndex = createMemo(() => {
    const len = allProviders().length;
    if (len === 0) return 0;
    return Math.min(Math.max(providerIndex(), 0), len - 1);
  });

  const isModelSelected = createSelector(clampedModelIndex);
  const isProviderSelected = createSelector(clampedProviderIndex);

  const isModelActive = (m: ProviderModelOption): boolean => {
    if (m.active === true) return true;
    return (
      m.provider_id === props.activeProvider &&
      m.model_id === props.activeModel
    );
  };

  const isEditingBuiltin = () => formMode() === "edit" && !formIsCustom();

  const resetFormToAdd = () => {
    submitSeq += 1;
    setBusyAction(false);
    setFormMode("add");
    setFormIsCustom(true);
    setFormId("");
    setFormLabel("");
    setFormKind("openai_compat");
    setFormBaseUrl("");
    setFormApiKey("");
    setFormHasExistingKey(false);
    setFormDefaultModel("");
    setActiveField("id");
    setActionError(null);
    setFormOpen(true);
  };

  const openEditForm = (provider: ProviderSummary) => {
    submitSeq += 1;
    setBusyAction(false);
    setFormMode("edit");
    setFormIsCustom(provider.is_custom);
    setFormId(provider.id);
    setFormLabel(provider.name);
    setFormKind(isValidKind(provider.kind) ? provider.kind : "openai_compat");
    setFormBaseUrl(provider.base_url ?? "");
    setFormApiKey("");
    setFormHasExistingKey(provider.has_key);
    setFormDefaultModel(provider.default_model ?? "");
    setActiveField(provider.is_custom ? "label" : "api_key");
    setActionError(null);
    setFormOpen(true);
  };

  const closeForm = () => {
    submitSeq += 1;
    setBusyAction(false);
    setFormOpen(false);
    setFormApiKey("");
    setActionError(null);
  };

  const cycleFormKind = (delta = 1) => {
    if (isEditingBuiltin()) return;
    const idx = PROVIDER_KINDS.indexOf(formKind());
    const next =
      PROVIDER_KINDS[(idx + delta + PROVIDER_KINDS.length) % PROVIDER_KINDS.length]!;
    setFormKind(next);
  };

  const cycleFormField = (delta = 1) => {
    const fields = isEditingBuiltin()
      ? (["api_key"] as ReadonlyArray<FormFieldId>)
      : formMode() === "edit"
        ? FORM_FIELDS.filter((f) => f !== "id")
        : FORM_FIELDS;
    const idx = Math.max(0, fields.indexOf(activeField()));
    const next = fields[(idx + delta + fields.length) % fields.length]!;
    setActiveField(next);
  };

  const switchTab = (tab: ModalTabId) => {
    submitSeq += 1;
    setBusyAction(false);
    setActiveTab(tab);
    setFormOpen(false);
    setActionError(null);
  };

  const handleSelectModel = async (m: ProviderModelOption | undefined) => {
    if (!m || busyAction()) return;
    setBusyAction(true);
    setActionError(null);
    try {
      await props.onSelectModel(m.provider_id, m.model_id, persistToEnv());
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  };

  const handleProbe = async (providerId: string) => {
    if (!providerId) return;
    const reqId = ++probeSeq;
    setProbingIds((prev) => ({ ...prev, [providerId]: reqId }));
    setActionError(null);
    try {
      const result = await props.onProbeProvider(providerId);
      if (probingIds()[providerId] !== reqId) return;
      if (result) {
        setProbeResults((prev) => ({ ...prev, [providerId]: result }));
      }
    } catch (err) {
      if (probingIds()[providerId] !== reqId) return;
      const message = err instanceof Error ? err.message : String(err);
      setProbeResults((prev) => ({
        ...prev,
        [providerId]: {
          provider_id: providerId,
          reachable: false,
          latency_ms: 0,
          models: [],
          error: message,
        },
      }));
    } finally {
      setProbingIds((prev) => {
        if (prev[providerId] !== reqId) return prev;
        const next = { ...prev };
        delete next[providerId];
        return next;
      });
    }
  };

  const handleRemove = async (providerId: string) => {
    if (!providerId || busyAction()) return;
    setBusyAction(true);
    setActionError(null);
    try {
      await props.onRemoveProvider(providerId);
      setProbeResults((prev) => {
        if (!(providerId in prev)) return prev;
        const next = { ...prev };
        delete next[providerId];
        return next;
      });
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(false);
    }
  };

  const handleSubmitForm = async () => {
    if (busyAction()) return;
    const slug = formId().trim().toLowerCase();
    if (!slug) {
      setActionError("Provider id is required.");
      return;
    }
    if (!/^[a-z0-9_-]+$/.test(slug)) {
      setActionError("Provider id must match [a-z0-9_-]+.");
      return;
    }
    const payload: ProviderUpsertPayload = {
      id: slug,
      ...(isEditingBuiltin()
        ? {}
        : {
            name: formLabel().trim() || null,
            kind: formKind(),
            base_url: formBaseUrl().trim() || null,
            default_model: formDefaultModel().trim() || null,
          }),
    };
    const apiKey = formApiKey().trim();
    if (isEditingBuiltin() && apiKey.length === 0) {
      setActionError("API key is required to update a built-in provider.");
      return;
    }
    if (apiKey) {
      payload.api_key = apiKey;
    }

    const seq = ++submitSeq;
    setBusyAction(true);
    setActionError(null);
    try {
      await props.onUpsertProvider(payload);
      if (seq !== submitSeq) return;
      setFormOpen(false);
      setFormApiKey("");
    } catch (err) {
      if (seq !== submitSeq) return;
      setActionError(err instanceof Error ? err.message : String(err));
    } finally {
      if (seq === submitSeq) {
        setBusyAction(false);
      }
    }
  };

  const handleKeyDown = (event: KeyEvent) => {
    if (!props.visible) return;

    if (event.name === "escape") {
      event.preventDefault?.();
      if (activeTab() === "providers" && formOpen()) {
        closeForm();
      } else {
        props.onClose();
      }
      return;
    }

    if (activeTab() === "providers" && formOpen()) {
      if (event.name === "tab") {
        event.preventDefault?.();
        cycleFormField(event.shift ? -1 : 1);
        return;
      }
      if (activeField() === "kind") {
        if (event.name === "right" || event.name === "space") {
          event.preventDefault?.();
          cycleFormKind(1);
          return;
        }
        if (event.name === "left") {
          event.preventDefault?.();
          cycleFormKind(-1);
          return;
        }
      }
      // Capture API key directly so raw secret characters are never rendered in the terminal buffer.
      if (activeField() === "api_key") {
        if (event.name === "backspace") {
          event.preventDefault?.();
          setFormApiKey((prev) => prev.slice(0, -1));
          return;
        }
        if (event.name === "return" || event.name === "enter") {
          event.preventDefault?.();
          void handleSubmitForm();
          return;
        }
        if (
          !event.ctrl &&
          !event.meta &&
          typeof event.sequence === "string" &&
          event.sequence.length > 0
        ) {
          const clean = event.sequence.replace(/[\x00-\x1f\x7f]/g, "");
          if (clean.length > 0) {
            event.preventDefault?.();
            setFormApiKey((prev) => prev + clean);
            return;
          }
        }
      }
      if (event.name === "return" || event.name === "enter") {
        event.preventDefault?.();
        void handleSubmitForm();
      }
      return;
    }

    if (event.name === "tab") {
      event.preventDefault?.();
      switchTab(activeTab() === "models" ? "providers" : "models");
      return;
    }

    if (activeTab() === "models") {
      const list = configuredModels();
      if (event.name === "down") {
        event.preventDefault?.();
        if (list.length > 0) {
          setModelIndex((prev) => (prev + 1) % list.length);
        }
        return;
      }
      if (event.name === "up") {
        event.preventDefault?.();
        if (list.length > 0) {
          setModelIndex((prev) => (prev - 1 + list.length) % list.length);
        }
        return;
      }
      if (event.name === "return" || event.name === "enter") {
        event.preventDefault?.();
        void handleSelectModel(list[clampedModelIndex()]);
      }
      return;
    }

    // Providers list view
    const providers = allProviders();
    const current = providers[clampedProviderIndex()];
    if (event.name === "down") {
      event.preventDefault?.();
      if (providers.length > 0) {
        setProviderIndex((prev) => (prev + 1) % providers.length);
      }
      return;
    }
    if (event.name === "up") {
      event.preventDefault?.();
      if (providers.length > 0) {
        setProviderIndex((prev) => (prev - 1 + providers.length) % providers.length);
      }
      return;
    }
    if (event.name === "p" && current) {
      event.preventDefault?.();
      void handleProbe(current.id);
      return;
    }
    if (event.name === "e" && current) {
      event.preventDefault?.();
      openEditForm(current);
      return;
    }
    if (event.name === "a" || event.sequence === "+") {
      event.preventDefault?.();
      resetFormToAdd();
      return;
    }
    if (event.name === "x" && current) {
      event.preventDefault?.();
      void handleRemove(current.id);
    }
  };

  useKeyboard(handleKeyDown);

  const displayedError = () => {
    const err = actionError() || props.error || null;
    return err ? stripTerminalControls(err) : null;
  };
  const activeSummary = () => {
    if (!props.activeProvider && !props.activeModel) return "";
    if (!props.activeProvider) return props.activeModel;
    if (!props.activeModel) return props.activeProvider;
    return `${props.activeProvider}/${props.activeModel}`;
  };

  const selectedProvider = () => allProviders()[clampedProviderIndex()];
  const selectedProbe = () => {
    const p = selectedProvider();
    if (!p) return null;
    return probeResults()[p.id] ?? null;
  };

  return (
    <Show when={props.visible}>
      <box
        position="absolute"
        top={0}
        left={0}
        width="100%"
        height="100%"
        backgroundColor={THEME.bg}
        justifyContent="center"
        alignItems="center"
        zIndex={120}
      >
        <box
          flexDirection="column"
          width="90%"
          maxWidth={112}
          height={24}
          backgroundColor={THEME.surface}
          border={true}
          borderStyle="rounded"
          borderColor={THEME.borderFocus}
          paddingX={1}
          paddingY={0}
          gap={0}
        >
          {/* Title bar */}
          <box
            flexDirection="row"
            justifyContent="space-between"
            alignItems="center"
            width="100%"
            height={2}
            border={["bottom"]}
            borderStyle="single"
            borderColor={THEME.border}
            flexShrink={0}
          >
            <box flexDirection="row" gap={1} alignItems="center">
              <text fg={THEME.accent}>
                <strong>Model &amp; Provider Settings</strong>
              </text>
              <Show when={activeSummary().length > 0}>
                <box backgroundColor={THEME.badgeModel} paddingX={1}>
                  <text fg={THEME.text}>{activeSummary()}</text>
                </box>
              </Show>
            </box>
            <box flexDirection="row" gap={2} alignItems="center">
              <Show when={props.onRefresh}>
                <box onMouseDown={() => void props.onRefresh?.(true)}>
                  <text fg={THEME.accent}>[Refresh]</text>
                </box>
              </Show>
              <box onMouseDown={() => props.onClose()}>
                <text fg={THEME.textMuted}>[Esc] Close</text>
              </box>
            </box>
          </box>

          {/* Tab bar */}
          <box
            flexDirection="row"
            justifyContent="space-between"
            alignItems="center"
            width="100%"
            height={2}
            border={["bottom"]}
            borderStyle="single"
            borderColor={THEME.border}
            flexShrink={0}
          >
            <box flexDirection="row" gap={1} alignItems="center">
              <box
                paddingX={1}
                backgroundColor={
                  activeTab() === "models" ? THEME.badgeModel : THEME.surface
                }
                onMouseDown={() => switchTab("models")}
              >
                <text
                  fg={activeTab() === "models" ? THEME.text : THEME.textMuted}
                >
                  {activeTab() === "models" ? <strong>Models</strong> : "Models"}
                </text>
              </box>
              <box
                paddingX={1}
                backgroundColor={
                  activeTab() === "providers" ? THEME.badgeModel : THEME.surface
                }
                onMouseDown={() => switchTab("providers")}
              >
                <text
                  fg={
                    activeTab() === "providers" ? THEME.text : THEME.textMuted
                  }
                >
                  {activeTab() === "providers" ? (
                    <strong>Providers</strong>
                  ) : (
                    "Providers"
                  )}
                </text>
              </box>
            </box>

            <Show when={activeTab() === "models"}>
              <box flexDirection="row" gap={2} alignItems="center">
                <box
                  paddingX={1}
                  backgroundColor={
                    persistToEnv() ? THEME.badgeAgent : THEME.surfaceAlt
                  }
                  onMouseDown={() => setPersistToEnv((v) => !v)}
                >
                  <text fg={persistToEnv() ? THEME.success : THEME.textMuted}>
                    [Persist to .env: {persistToEnv() ? "ON" : "OFF"}]
                  </text>
                </box>
                <text fg={THEME.textMuted}>
                  {configuredModels().length} model
                  {configuredModels().length === 1 ? "" : "s"}
                </text>
              </box>
            </Show>

            <Show when={activeTab() === "providers"}>
              <box flexDirection="row" gap={2} alignItems="center">
                <box
                  paddingX={1}
                  backgroundColor={THEME.badgeAgent}
                  onMouseDown={resetFormToAdd}
                >
                  <text fg={THEME.text}>
                    <strong>[+ Add Provider]</strong>
                  </text>
                </box>
                <text fg={THEME.textMuted}>
                  {configuredProviderCount()}/{allProviders().length} configured
                </text>
              </box>
            </Show>
          </box>

          {/* Status / Error banner */}
          <Show when={displayedError()}>
            <box
              width="100%"
              height={1}
              backgroundColor={THEME.surfaceAlt}
              paddingX={1}
              flexShrink={0}
            >
              <text fg={THEME.error} wrapMode="none">
                Error: {displayedError()}
              </text>
            </box>
          </Show>
          <Show when={props.loading && !displayedError()}>
            <box
              width="100%"
              height={1}
              backgroundColor={THEME.surfaceAlt}
              paddingX={1}
              flexShrink={0}
            >
              <text fg={THEME.warning}>Loading providers and models…</text>
            </box>
          </Show>

          {/* TAB 1: CONFIGURED-ONLY MODELS */}
          <Show when={activeTab() === "models"}>
            <box flexDirection="column" flexGrow={1} width="100%" gap={0}>
              {/* Search input */}
              <box
                flexDirection="row"
                width="100%"
                height={1}
                backgroundColor={THEME.surfaceAlt}
                paddingX={1}
                gap={1}
                flexShrink={0}
              >
                <text fg={THEME.accent}>&gt;</text>
                <input
                  ref={(el) => {
                    searchInputRef = el;
                  }}
                  flexGrow={1}
                  value={searchQuery()}
                  placeholder="Filter configured models (provider or model id)..."
                  backgroundColor={THEME.surfaceAlt}
                  textColor={THEME.text}
                  focusedBackgroundColor={THEME.surfaceAlt}
                  focusedTextColor={THEME.text}
                  placeholderColor={THEME.textMuted}
                  focused={props.visible && activeTab() === "models"}
                  onInput={(val) => {
                    const text =
                      typeof val === "string"
                        ? val
                        : (searchInputRef?.value ?? searchQuery());
                    setSearchQuery(text);
                    setModelIndex(0);
                  }}
                />
              </box>

              {/* Models list */}
              <Show
                when={configuredModels().length > 0}
                fallback={
                  <box
                    flexGrow={1}
                    flexDirection="column"
                    justifyContent="center"
                    alignItems="center"
                    width="100%"
                    gap={1}
                  >
                    <text fg={THEME.textMuted}>
                      {searchQuery().trim()
                        ? "No configured models match your filter."
                        : "No configured providers have available models."}
                    </text>
                    <text fg={THEME.accent}>
                      Switch to Providers (Tab) to configure a provider.
                    </text>
                  </box>
                }
              >
                <scrollbox
                  flexGrow={1}
                  width="100%"
                  scrollY={true}
                  scrollX={false}
                >
                  <box flexDirection="column" width="100%" gap={0}>
                    <For each={configuredModels()}>
                      {(item, index) => {
                        const selected = () => isModelSelected(index());
                        const active = () => isModelActive(item);
                        return (
                          <box
                            flexDirection="row"
                            justifyContent="space-between"
                            alignItems="center"
                            width="100%"
                            height={1}
                            paddingX={1}
                            gap={1}
                            backgroundColor={
                              selected() ? THEME.surfaceAlt : THEME.surface
                            }
                            onMouseDown={() => {
                              setModelIndex(index());
                              void handleSelectModel(item);
                            }}
                            onMouseOver={() => setModelIndex(index())}
                          >
                            <box flexDirection="row" gap={1} flexGrow={1}>
                              <text
                                fg={selected() ? THEME.accent : THEME.textMuted}
                              >
                                {selected() ? "▸" : " "}
                              </text>
                              <box
                                backgroundColor={THEME.badgeModel}
                                paddingX={1}
                                flexShrink={0}
                              >
                                <text fg={THEME.text}>{item.provider_id}</text>
                              </box>
                              <text
                                fg={selected() ? THEME.text : THEME.textMuted}
                                wrapMode="none"
                              >
                                <strong>{item.model_id}</strong>
                              </text>
                              <Show when={item.local}>
                                <text fg={THEME.textMuted}>[local]</text>
                              </Show>
                            </box>
                            <Show when={active()}>
                              <text fg={THEME.success} flexShrink={0}>
                                ● active
                              </text>
                            </Show>
                          </box>
                        );
                      }}
                    </For>
                  </box>
                </scrollbox>
              </Show>
            </box>
          </Show>

          {/* TAB 2: PROVIDERS CRUD & PROBE */}
          <Show when={activeTab() === "providers"}>
            <Show
              when={!formOpen()}
              fallback={
                <box
                  flexDirection="column"
                  flexGrow={1}
                  width="100%"
                  paddingX={1}
                  paddingY={0}
                  gap={1}
                >
                  <box
                    flexDirection="row"
                    justifyContent="space-between"
                    width="100%"
                    height={1}
                  >
                    <text fg={THEME.accent}>
                      <strong>
                        {formMode() === "add"
                          ? "Add Custom Provider"
                          : `Edit Provider: ${formId()}${isEditingBuiltin() ? " (built-in — api_key only)" : ""}`}
                      </strong>
                    </text>
                    <text fg={THEME.textMuted}>
                      Tab next field · Enter save · Esc cancel
                    </text>
                  </box>

                  {/* Field: id */}
                  <box flexDirection="row" width="100%" height={1} gap={1}>
                    <box width={16} flexShrink={0}>
                      <text
                        fg={
                          activeField() === "id"
                            ? THEME.accent
                            : THEME.textMuted
                        }
                      >
                        {activeField() === "id" ? "▸ id" : "  id"}
                      </text>
                    </box>
                    <Show
                      when={formMode() === "add"}
                      fallback={
                        <text fg={THEME.text}>
                          <strong>{formId()}</strong> (read-only)
                        </text>
                      }
                    >
                      <input
                        ref={(el) => {
                          idInputRef = el;
                        }}
                        flexGrow={1}
                        value={formId()}
                        placeholder="e.g. my-gateway"
                        backgroundColor={THEME.surfaceAlt}
                        textColor={THEME.text}
                        focusedBackgroundColor={THEME.surfaceAlt}
                        focusedTextColor={THEME.text}
                        placeholderColor={THEME.textMuted}
                        focused={
                          props.visible &&
                          activeTab() === "providers" &&
                          formOpen() &&
                          activeField() === "id"
                        }
                        onMouseDown={() => setActiveField("id")}
                        onInput={(val) => {
                          const text =
                            typeof val === "string"
                              ? val
                              : (idInputRef?.value ?? formId());
                          setFormId(text);
                        }}
                      />
                    </Show>
                  </box>

                  {/* Field: label (mapped to payload.name) */}
                  <box flexDirection="row" width="100%" height={1} gap={1}>
                    <box width={16} flexShrink={0}>
                      <text
                        fg={
                          activeField() === "label"
                            ? THEME.accent
                            : THEME.textMuted
                        }
                      >
                        {activeField() === "label" ? "▸ label" : "  label"}
                      </text>
                    </box>
                    <Show
                      when={!isEditingBuiltin()}
                      fallback={
                        <text fg={THEME.textMuted}>
                          {formLabel() || "—"} (read-only)
                        </text>
                      }
                    >
                      <input
                        ref={(el) => {
                          labelInputRef = el;
                        }}
                        flexGrow={1}
                        value={formLabel()}
                        placeholder="Display name (optional)"
                        backgroundColor={THEME.surfaceAlt}
                        textColor={THEME.text}
                        focusedBackgroundColor={THEME.surfaceAlt}
                        focusedTextColor={THEME.text}
                        placeholderColor={THEME.textMuted}
                        focused={
                          props.visible &&
                          activeTab() === "providers" &&
                          formOpen() &&
                          activeField() === "label"
                        }
                        onMouseDown={() => setActiveField("label")}
                        onInput={(val) => {
                          const text =
                            typeof val === "string"
                              ? val
                              : (labelInputRef?.value ?? formLabel());
                          setFormLabel(text);
                        }}
                      />
                    </Show>
                  </box>

                  {/* Field: kind */}
                  <box flexDirection="row" width="100%" height={1} gap={1}>
                    <box width={16} flexShrink={0}>
                      <text
                        fg={
                          activeField() === "kind"
                            ? THEME.accent
                            : THEME.textMuted
                        }
                      >
                        {activeField() === "kind" ? "▸ kind" : "  kind"}
                      </text>
                    </box>
                    <Show
                      when={!isEditingBuiltin()}
                      fallback={
                        <text fg={THEME.textMuted}>
                          {formKind()} (read-only)
                        </text>
                      }
                    >
                      <box flexDirection="row" gap={1}>
                        <For each={PROVIDER_KINDS}>
                          {(k) => {
                            const selected = () => formKind() === k;
                            return (
                              <box
                                paddingX={1}
                                backgroundColor={
                                  selected() ? THEME.badgeModel : THEME.surfaceAlt
                                }
                                onMouseDown={() => {
                                  setActiveField("kind");
                                  setFormKind(k);
                                }}
                              >
                                <text
                                  fg={selected() ? THEME.text : THEME.textMuted}
                                >
                                  {k}
                                </text>
                              </box>
                            );
                          }}
                        </For>
                      </box>
                    </Show>
                  </box>

                  {/* Field: base_url */}
                  <box flexDirection="row" width="100%" height={1} gap={1}>
                    <box width={16} flexShrink={0}>
                      <text
                        fg={
                          activeField() === "base_url"
                            ? THEME.accent
                            : THEME.textMuted
                        }
                      >
                        {activeField() === "base_url"
                          ? "▸ base_url"
                          : "  base_url"}
                      </text>
                    </box>
                    <Show
                      when={!isEditingBuiltin()}
                      fallback={
                        <text fg={THEME.textMuted}>
                          {formBaseUrl() || "—"} (read-only)
                        </text>
                      }
                    >
                      <input
                        ref={(el) => {
                          baseUrlInputRef = el;
                        }}
                        flexGrow={1}
                        value={formBaseUrl()}
                        placeholder="https://api.example.com/v1"
                        backgroundColor={THEME.surfaceAlt}
                        textColor={THEME.text}
                        focusedBackgroundColor={THEME.surfaceAlt}
                        focusedTextColor={THEME.text}
                        placeholderColor={THEME.textMuted}
                        focused={
                          props.visible &&
                          activeTab() === "providers" &&
                          formOpen() &&
                          activeField() === "base_url"
                        }
                        onMouseDown={() => setActiveField("base_url")}
                        onInput={(val) => {
                          const text =
                            typeof val === "string"
                              ? val
                              : (baseUrlInputRef?.value ?? formBaseUrl());
                          setFormBaseUrl(text);
                        }}
                      />
                    </Show>
                  </box>

                  {/* Field: api_key (strictly masked display) */}
                  <box flexDirection="row" width="100%" height={1} gap={1}>
                    <box width={16} flexShrink={0}>
                      <text
                        fg={
                          activeField() === "api_key"
                            ? THEME.accent
                            : THEME.textMuted
                        }
                      >
                        {activeField() === "api_key"
                          ? "▸ api_key"
                          : "  api_key"}
                      </text>
                    </box>
                    <box
                      flexGrow={1}
                      backgroundColor={THEME.surfaceAlt}
                      paddingX={1}
                      onMouseDown={() => setActiveField("api_key")}
                    >
                      <text
                        fg={
                          formApiKey().length > 0 ? THEME.text : THEME.textMuted
                        }
                      >
                        {formApiKey().length > 0
                          ? maskSecret(formApiKey())
                          : formHasExistingKey()
                            ? "•••••••• (saved in .env; type to replace)"
                            : "(type secret; stored masked in .env)"}
                      </text>
                    </box>
                  </box>

                  {/* Field: default_model */}
                  <box flexDirection="row" width="100%" height={1} gap={1}>
                    <box width={16} flexShrink={0}>
                      <text
                        fg={
                          activeField() === "default_model"
                            ? THEME.accent
                            : THEME.textMuted
                        }
                      >
                        {activeField() === "default_model"
                          ? "▸ default_model"
                          : "  default_model"}
                      </text>
                    </box>
                    <Show
                      when={!isEditingBuiltin()}
                      fallback={
                        <text fg={THEME.textMuted}>
                          {formDefaultModel() || "—"} (read-only)
                        </text>
                      }
                    >
                      <input
                        ref={(el) => {
                          defaultModelInputRef = el;
                        }}
                        flexGrow={1}
                        value={formDefaultModel()}
                        placeholder="e.g. gpt-4o-mini"
                        backgroundColor={THEME.surfaceAlt}
                        textColor={THEME.text}
                        focusedBackgroundColor={THEME.surfaceAlt}
                        focusedTextColor={THEME.text}
                        placeholderColor={THEME.textMuted}
                        focused={
                          props.visible &&
                          activeTab() === "providers" &&
                          formOpen() &&
                          activeField() === "default_model"
                        }
                        onMouseDown={() => setActiveField("default_model")}
                        onInput={(val) => {
                          const text =
                            typeof val === "string"
                              ? val
                              : (defaultModelInputRef?.value ??
                                formDefaultModel());
                          setFormDefaultModel(text);
                        }}
                      />
                    </Show>
                  </box>

                  {/* Form actions */}
                  <box flexDirection="row" gap={2} paddingTop={1}>
                    <box
                      paddingX={1}
                      backgroundColor={THEME.badgeAgent}
                      onMouseDown={() => void handleSubmitForm()}
                    >
                      <text fg={THEME.text}>
                        <strong>{busyAction() ? "[Saving…]" : "[Save]"}</strong>
                      </text>
                    </box>
                    <box
                      paddingX={1}
                      backgroundColor={THEME.surfaceAlt}
                      onMouseDown={closeForm}
                    >
                      <text fg={THEME.textMuted}>[Cancel]</text>
                    </box>
                  </box>
                </box>
              }
            >
              <box flexDirection="column" flexGrow={1} width="100%" gap={0}>
                <Show
                  when={allProviders().length > 0}
                  fallback={
                    <box
                      flexGrow={1}
                      justifyContent="center"
                      alignItems="center"
                      width="100%"
                    >
                      <text fg={THEME.textMuted}>
                        No providers registered yet. Click [+ Add Provider].
                      </text>
                    </box>
                  }
                >
                  <scrollbox
                    flexGrow={1}
                    width="100%"
                    scrollY={true}
                    scrollX={false}
                  >
                    <box flexDirection="column" width="100%" gap={0}>
                      <For each={allProviders()}>
                        {(provider, index) => {
                          const selected = () => isProviderSelected(index());
                          const probe = () => probeResults()[provider.id];
                          const isProbing = () => provider.id in probingIds();
                          return (
                            <box flexDirection="column" width="100%" gap={0}>
                              <box
                                flexDirection="row"
                                justifyContent="space-between"
                                alignItems="center"
                                width="100%"
                                height={1}
                                paddingX={1}
                                gap={1}
                                backgroundColor={
                                  selected() ? THEME.surfaceAlt : THEME.surface
                                }
                                onMouseDown={() => setProviderIndex(index())}
                                onMouseOver={() => setProviderIndex(index())}
                              >
                                <box
                                  flexDirection="row"
                                  gap={1}
                                  alignItems="center"
                                  flexGrow={1}
                                >
                                  <text
                                    fg={
                                      selected()
                                        ? THEME.accent
                                        : THEME.textMuted
                                    }
                                  >
                                    {selected() ? "▸" : " "}
                                  </text>
                                  <box
                                    backgroundColor={
                                      provider.configured
                                        ? THEME.badgeAgent
                                        : THEME.surfaceAlt
                                    }
                                    paddingX={1}
                                    flexShrink={0}
                                  >
                                    <text
                                      fg={
                                        provider.configured
                                          ? THEME.success
                                          : THEME.textMuted
                                      }
                                    >
                                      {provider.configured
                                        ? "configured"
                                        : "unconfigured"}
                                    </text>
                                  </box>
                                  <text
                                    fg={
                                      selected() ? THEME.text : THEME.textMuted
                                    }
                                    wrapMode="none"
                                  >
                                    <strong>{provider.name}</strong>
                                  </text>
                                  <text fg={THEME.textMuted} wrapMode="none">
                                    {truncateText(provider.base_url ?? "—", 28)}
                                  </text>
                                  <text fg={THEME.accent} flexShrink={0}>
                                    {provider.models.length} model
                                    {provider.models.length === 1 ? "" : "s"}
                                  </text>
                                </box>
                                <box flexDirection="row" gap={1} flexShrink={0}>
                                  <box
                                    onMouseDown={() =>
                                      void handleProbe(provider.id)
                                    }
                                  >
                                    <text fg={THEME.accent}>[Probe]</text>
                                  </box>
                                  <box
                                    onMouseDown={() => openEditForm(provider)}
                                  >
                                    <text fg={THEME.text}>[Edit]</text>
                                  </box>
                                  <box
                                    onMouseDown={() =>
                                      void handleRemove(provider.id)
                                    }
                                  >
                                    <text fg={THEME.error}>[Remove]</text>
                                  </box>
                                </box>
                              </box>
                              <Show when={isProbing() || probe()}>
                                <box
                                  width="100%"
                                  height={1}
                                  paddingX={3}
                                  backgroundColor={THEME.surface}
                                >
                                  <Show
                                    when={!isProbing()}
                                    fallback={
                                      <text fg={THEME.warning}>
                                        Probing {provider.id}…
                                      </text>
                                    }
                                  >
                                      <Show
                                        when={probe()?.reachable}
                                        fallback={
                                          <text fg={THEME.error} wrapMode="none">
                                            ✕{" "}
                                            {stripTerminalControls(
                                              probe()?.error ?? "unreachable",
                                            )}{" "}
                                            ·{" "}
                                            {formatLatency(
                                              probe()?.latency_ms ?? 0,
                                            )}
                                          </text>
                                        }
                                      >
                                        <text fg={THEME.success} wrapMode="none">
                                          ✓ reachable ·{" "}
                                          {formatLatency(
                                            probe()?.latency_ms ?? 0,
                                          )}{" "}
                                          · {probe()?.models.length ?? 0}{" "}
                                          discovered model
                                          {(probe()?.models.length ?? 0) === 1
                                            ? ""
                                            : "s"}
                                        </text>
                                      </Show>
                                    </Show>
                                  </box>
                                </Show>
                              </box>
                            );
                          }}
                        </For>
                      </box>
                    </scrollbox>
                  </Show>

                  {/* Selected provider quick probe summary */}
                  <Show
                    when={!selectedProbe() ? selectedProvider() : null}
                  >
                    {(p) => (
                      <box
                        width="100%"
                        height={1}
                        paddingX={1}
                        backgroundColor={THEME.surfaceAlt}
                        flexShrink={0}
                      >
                        <text fg={THEME.textMuted} wrapMode="none">
                          Selected: {p().id} ({p().kind}
                          {p().is_custom ? ", custom" : ""})
                          {p().env_var ? ` · env ${p().env_var}` : ""}
                        </text>
                      </box>
                    )}
                  </Show>
                </box>
              </Show>
            </Show>

            {/* Footer */}
            <box
              flexDirection="row"
              justifyContent="space-between"
              width="100%"
              height={2}
              border={["top"]}
              borderStyle="single"
              borderColor={THEME.border}
              flexShrink={0}
            >
              <Show
                when={activeTab() === "models"}
                fallback={
                  <text fg={THEME.textMuted}>
                    {formOpen()
                      ? "Tab Next Field · ←/→ Kind · Enter Save"
                      : "↑/↓ Nav · p Probe · e Edit · a Add · x Remove · Tab Models"}
                  </text>
                }
              >
                <text fg={THEME.textMuted}>
                  ↑/↓ Navigate · Enter Select · Tab Providers
                </text>
              </Show>
              <text fg={THEME.textMuted}>
                {activeTab() === "providers" && formOpen()
                  ? "Esc Cancel"
                  : "Esc Close"}
              </text>
            </box>
        </box>
      </box>
    </Show>
  );
};
