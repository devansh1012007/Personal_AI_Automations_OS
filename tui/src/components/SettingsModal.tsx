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
import { maskSecret } from "../utils/sanitize";

export type SettingTypeKind =
  | "bool"
  | "int"
  | "float"
  | "str"
  | "enum"
  | "list"
  | "dict"
  | "secret"
  | "path";

export type SettingValueSource = "env" | "dotenv" | "default";

/** Matches `SettingFieldSchema` in `src/paa/api/settings_bridge.py`. */
export interface SettingFieldData {
  name: string;
  env_var: string;
  topic: string;
  topic_label: string;
  type_kind: SettingTypeKind;
  choices: string[];
  default_value: unknown;
  current_value: unknown;
  is_secret: boolean;
  is_set: boolean;
  description: string;
  deprecated: boolean;
  hot_reloadable: boolean;
  source: SettingValueSource;
  constraints: Record<string, unknown>;
}

/** Matches `SettingsTopicSummary` in `src/paa/api/settings_bridge.py`. */
export interface SettingsTopicData {
  id: string;
  label: string;
  count: number;
  modified_count: number;
}

/** Matches `SettingsSchemaResponse` in `src/paa/api/settings_bridge.py`. */
export interface SettingsSchemaData {
  topics: SettingsTopicData[];
  fields: SettingFieldData[];
  total_count: number;
  env_file: string;
}

/** Matches `SettingDiffItem` in `src/paa/api/settings_bridge.py`. */
export interface SettingDiffItem {
  name: string;
  env_var: string;
  old_value: unknown;
  new_value: unknown;
  hot_reloadable: boolean;
  valid: boolean;
  error: string | null;
}

/** Matches `SettingsPatchPreviewResponse` in `src/paa/api/settings_bridge.py`. */
export interface SettingsPreviewResult {
  valid: boolean;
  diffs: SettingDiffItem[];
  errors: Record<string, string>;
  requires_restart: string[];
}

/** Matches `SettingsPatchApplyResponse` in `src/paa/api/settings_bridge.py`. */
export interface SettingsApplyResult {
  applied: string[];
  persisted: boolean;
  requires_restart: string[];
  errors: Record<string, string>;
}

export interface SettingsModalProps {
  visible: boolean;
  loading?: boolean;
  error?: string | null;
  schema: SettingsSchemaData | null;
  onPreview: (
    updates: Record<string, unknown>,
  ) => Promise<SettingsPreviewResult | null> | SettingsPreviewResult | null;
  onApply: (
    updates: Record<string, unknown>,
    persist: boolean,
  ) => Promise<SettingsApplyResult | null> | SettingsApplyResult | null;
  onResetField: (fieldName: string) => Promise<void> | void;
  onRefresh?: () => Promise<void> | void;
  onClose: () => void;
}

const SECRET_MASK = "••••••••";

function formatDisplayValue(value: unknown, isSecret: boolean): string {
  if (isSecret) {
    return value !== null && value !== undefined && value !== ""
      ? SECRET_MASK
      : "(unset)";
  }
  if (value === null || value === undefined) return "(none)";
  if (typeof value === "boolean") return value ? "true" : "false";
  if (Array.isArray(value)) return value.map(String).join(", ");
  if (typeof value === "object") {
    try {
      return JSON.stringify(value);
    } catch {
      return String(value);
    }
  }
  return String(value);
}

function formatInputValue(field: SettingFieldData, value: unknown): string {
  if (field.is_secret || field.type_kind === "secret") {
    return "";
  }
  if (value === null || value === undefined) return "";
  if (Array.isArray(value)) return value.map(String).join(", ");
  if (typeof value === "object") {
    try {
      return JSON.stringify(value);
    } catch {
      return "";
    }
  }
  return String(value);
}

function parseStagedInput(field: SettingFieldData, raw: string): unknown {
  if (field.type_kind === "int") {
    const trimmed = raw.trim();
    if (trimmed === "") return null;
    if (/^-?\d+$/.test(trimmed)) return Number.parseInt(trimmed, 10);
    return raw;
  }
  if (field.type_kind === "float") {
    const trimmed = raw.trim();
    if (trimmed === "") return null;
    const num = Number(trimmed);
    return Number.isFinite(num) ? num : raw;
  }
  if (field.type_kind === "list") {
    const trimmed = raw.trim();
    if (trimmed === "") return [];
    return trimmed
      .split(",")
      .map((item) => item.trim())
      .filter((item) => item.length > 0);
  }
  if (field.type_kind === "dict") {
    const trimmed = raw.trim();
    if (trimmed === "") return {};
    try {
      return JSON.parse(trimmed) as unknown;
    } catch {
      return raw;
    }
  }
  return raw;
}

/**
 * Large two-pane Settings Studio modal exposing all Pydantic Settings fields,
 * organized by topic with live search, type-aware editors, secret masking,
 * validation preview diffs, session-only apply, `.env` persistence, and per-key reset.
 */
export const SettingsModal: Component<SettingsModalProps> = (props) => {
  const [searchQuery, setSearchQuery] = createSignal("");
  const [selectedTopicIndex, setSelectedTopicIndex] = createSignal(0);
  const [pendingUpdates, setPendingUpdates] = createSignal<Record<string, unknown>>({});
  const [editingField, setEditingField] = createSignal<string | null>(null);
  const [focusedPane, setFocusedPane] = createSignal<"topics" | "fields">("topics");
  const [selectedFieldIdx, setSelectedFieldIdx] = createSignal(0);
  const [previewResult, setPreviewResult] = createSignal<SettingsPreviewResult | null>(
    null,
  );
  const [statusMessage, setStatusMessage] = createSignal<string | null>(null);
  const [statusTone, setStatusTone] = createSignal<"info" | "success" | "error">("info");
  const [busy, setBusy] = createSignal(false);

  let searchInputRef: InputRenderable | undefined;
  let previewReqId = 0;
  let actionReqId = 0;

  const topics = createMemo<SettingsTopicData[]>(() => {
    const schema = props.schema;
    if (!schema) return [];
    if (schema.topics && schema.topics.length > 0) {
      return schema.topics;
    }
    const map = new Map<string, SettingsTopicData>();
    for (const field of schema.fields) {
      const existing = map.get(field.topic);
      if (existing) {
        existing.count += 1;
        if (field.source !== "default") existing.modified_count += 1;
      } else {
        map.set(field.topic, {
          id: field.topic,
          label: field.topic_label || field.topic,
          count: 1,
          modified_count: field.source !== "default" ? 1 : 0,
        });
      }
    }
    return Array.from(map.values());
  });

  const fieldByName = createMemo<Map<string, SettingFieldData>>(() => {
    const map = new Map<string, SettingFieldData>();
    for (const field of props.schema?.fields ?? []) {
      map.set(field.name, field);
    }
    return map;
  });

  const fieldsByTopic = createMemo<Map<string, SettingFieldData[]>>(() => {
    const map = new Map<string, SettingFieldData[]>();
    for (const field of props.schema?.fields ?? []) {
      const bucket = map.get(field.topic);
      if (bucket) {
        bucket.push(field);
      } else {
        map.set(field.topic, [field]);
      }
    }
    return map;
  });

  const searchIndex = createMemo<
    Array<{ field: SettingFieldData; haystack: string }>
  >(() =>
    (props.schema?.fields ?? []).map((field) => ({
      field,
      haystack: [
        field.name,
        field.env_var,
        field.description,
        field.topic,
        field.topic_label,
      ]
        .join(" ")
        .toLowerCase(),
    })),
  );

  const clampedTopicIndex = createMemo(() => {
    const list = topics();
    if (list.length === 0) return 0;
    return Math.min(Math.max(selectedTopicIndex(), 0), list.length - 1);
  });

  const isTopicSelected = createSelector(clampedTopicIndex);
  const isEditingField = createSelector(editingField);

  const activeTopic = createMemo<SettingsTopicData | null>(() => {
    const list = topics();
    return list[clampedTopicIndex()] ?? null;
  });

  const normalizedQuery = createMemo(() => searchQuery().trim().toLowerCase());

  const visibleFields = createMemo<SettingFieldData[]>(() => {
    const schema = props.schema;
    if (!schema) return [];
    const needle = normalizedQuery();
    if (needle.length > 0) {
      return searchIndex()
        .filter((entry) => entry.haystack.includes(needle))
        .map((entry) => entry.field);
    }
    const topic = activeTopic();
    if (!topic) return schema.fields;
    return fieldsByTopic().get(topic.id) ?? [];
  });

  const clampedFieldIdx = createMemo(() => {
    const len = visibleFields().length;
    if (len === 0) return 0;
    return Math.min(Math.max(selectedFieldIdx(), 0), len - 1);
  });

  const isFieldFocused = createSelector(clampedFieldIdx);

  const pendingCount = createMemo(() => Object.keys(pendingUpdates()).length);

  const totalFieldsCount = createMemo(() => {
    const schema = props.schema;
    if (!schema) return 0;
    return schema.total_count ?? schema.fields.length;
  });

  createEffect(() => {
    if (props.visible) {
      setSelectedTopicIndex(0);
      setSelectedFieldIdx(0);
      setFocusedPane("topics");
      setEditingField(null);
      setStatusMessage(null);
    } else {
      previewReqId += 1;
      actionReqId += 1;
    }
  });

  const stageUpdate = (fieldName: string, value: unknown) => {
    setPendingUpdates((prev) => ({ ...prev, [fieldName]: value }));
    setStatusMessage(null);
  };

  const clearPendingForField = (fieldName: string) => {
    setPendingUpdates((prev) => {
      if (!(fieldName in prev)) return prev;
      const next = { ...prev };
      delete next[fieldName];
      return next;
    });
  };

  const handleDiscard = () => {
    setPendingUpdates({});
    setPreviewResult(null);
    setEditingField(null);
    setStatusTone("info");
    setStatusMessage("Discarded pending changes");
  };

  const handlePreview = async () => {
    if (busy()) return;
    const updates = pendingUpdates();
    if (Object.keys(updates).length === 0) {
      setStatusTone("info");
      setStatusMessage("No pending changes to preview");
      return;
    }
    const reqId = ++previewReqId;
    setBusy(true);
    try {
      const result = await props.onPreview({ ...updates });
      if (reqId !== previewReqId) return;
      setPreviewResult(result);
      if (!result) {
        setStatusTone("error");
        setStatusMessage("Preview returned no result");
      } else if (result.valid) {
        setStatusTone("success");
        const restartNote =
          result.requires_restart.length > 0
            ? ` · ${result.requires_restart.length} require restart`
            : "";
        setStatusMessage(
          `Preview valid: ${result.diffs.length} change(s)${restartNote}`,
        );
      } else {
        setStatusTone("error");
        setStatusMessage(
          `Validation failed: ${Object.keys(result.errors).length} error(s)`,
        );
      }
    } catch (err) {
      if (reqId !== previewReqId) return;
      setStatusTone("error");
      setStatusMessage(err instanceof Error ? err.message : String(err));
    } finally {
      if (reqId === previewReqId) {
        setBusy(false);
      }
    }
  };

  const handleApply = async (persist: boolean) => {
    if (busy()) return;
    const updates = pendingUpdates();
    if (Object.keys(updates).length === 0) {
      setStatusTone("info");
      setStatusMessage("No pending changes to apply");
      return;
    }
    const snapshot = { ...updates };
    const reqId = ++actionReqId;
    setBusy(true);
    try {
      const result = await props.onApply(snapshot, persist);
      if (reqId !== actionReqId) return;
      if (!result) {
        setStatusTone("error");
        setStatusMessage("Apply returned no result");
        return;
      }
      const errKeys = Object.keys(result.errors ?? {});
      if (errKeys.length > 0) {
        setPreviewResult({
          valid: false,
          diffs: [],
          errors: result.errors,
          requires_restart: result.requires_restart ?? [],
        });
        setStatusTone("error");
        setStatusMessage(`Apply blocked: ${errKeys.length} validation error(s)`);
        return;
      }
      setPendingUpdates((prev) => {
        const next = { ...prev };
        for (const [key, submittedVal] of Object.entries(snapshot)) {
          if (key in next && Object.is(next[key], submittedVal)) {
            delete next[key];
          }
        }
        return next;
      });
      setPreviewResult(null);
      setEditingField(null);
      setStatusTone("success");
      const modeLabel = result.persisted ? "Saved to .env" : "Applied (session only)";
      const restartNote =
        result.requires_restart.length > 0
          ? ` · restart required for: ${result.requires_restart.join(", ")}`
          : "";
      setStatusMessage(
        `${modeLabel}: ${result.applied.length} setting(s)${restartNote}`,
      );
    } catch (err) {
      if (reqId !== actionReqId) return;
      setStatusTone("error");
      setStatusMessage(err instanceof Error ? err.message : String(err));
    } finally {
      if (reqId === actionReqId) {
        setBusy(false);
      }
    }
  };

  const handleResetField = async (fieldName: string) => {
    if (busy()) return;
    const reqId = ++actionReqId;
    setBusy(true);
    try {
      await props.onResetField(fieldName);
      if (reqId !== actionReqId) return;
      clearPendingForField(fieldName);
      setStatusTone("info");
      setStatusMessage(`Reset ${fieldName} to default`);
    } catch (err) {
      if (reqId !== actionReqId) return;
      setStatusTone("error");
      setStatusMessage(err instanceof Error ? err.message : String(err));
    } finally {
      if (reqId === actionReqId) {
        setBusy(false);
      }
    }
  };

  const moveTopic = (delta: number) => {
    const len = topics().length;
    if (len === 0) return;
    setSelectedTopicIndex((prev) => (prev + delta + len) % len);
    setSelectedFieldIdx(0);
    setEditingField(null);
  };

  const moveField = (delta: number) => {
    const len = visibleFields().length;
    if (len === 0) return;
    setSelectedFieldIdx((prev) => (prev + delta + len) % len);
  };

  const handleKeyDown = (event: KeyEvent) => {
    if (!props.visible) return;
    if (event.name === "escape") {
      event.preventDefault?.();
      if (editingField() !== null) {
        setEditingField(null);
        setFocusedPane("fields");
      } else {
        props.onClose();
      }
      return;
    }
    const activeFieldName = editingField();
    if (activeFieldName !== null) {
      const activeField = fieldByName().get(activeFieldName);
      if (activeField && (activeField.is_secret || activeField.type_kind === "secret")) {
        // SECURITY: capture secret keystrokes in-memory so plaintext never enters an <input> or terminal buffer.
        if (event.name === "backspace") {
          event.preventDefault?.();
          const currentRaw = pendingUpdates()[activeFieldName];
          const currentStr = typeof currentRaw === "string" ? currentRaw : "";
          const next = currentStr.slice(0, -1);
          if (next.length === 0) {
            clearPendingForField(activeFieldName);
          } else {
            stageUpdate(activeFieldName, next);
          }
          return;
        }
        if (event.name === "return" || event.name === "enter") {
          event.preventDefault?.();
          setEditingField(null);
          setFocusedPane("fields");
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
            const currentRaw = pendingUpdates()[activeFieldName];
            const currentStr = typeof currentRaw === "string" ? currentRaw : "";
            stageUpdate(activeFieldName, currentStr + clean);
            return;
          }
        }
      } else if (event.name === "return" || event.name === "enter") {
        event.preventDefault?.();
        setEditingField(null);
        setFocusedPane("fields");
        return;
      }
      return;
    }
    if (event.ctrl && !event.meta) {
      if (event.name === "p") {
        event.preventDefault?.();
        void handlePreview();
        return;
      }
      if (event.name === "s") {
        event.preventDefault?.();
        void handleApply(true);
        return;
      }
      if (event.name === "a") {
        event.preventDefault?.();
        void handleApply(false);
        return;
      }
      if (event.name === "d") {
        event.preventDefault?.();
        handleDiscard();
        return;
      }
      if (event.name === "r") {
        event.preventDefault?.();
        props.onRefresh?.();
        return;
      }
    }
    if (event.name === "tab") {
      event.preventDefault?.();
      setFocusedPane((prev) => {
        const next = prev === "topics" ? "fields" : "topics";
        if (next === "fields") {
          const len = visibleFields().length;
          setSelectedFieldIdx((idx) =>
            len === 0 ? 0 : Math.min(Math.max(idx, 0), len - 1),
          );
        }
        return next;
      });
      return;
    }
    if (focusedPane() === "fields") {
      if (event.name === "down") {
        event.preventDefault?.();
        moveField(1);
        return;
      }
      if (event.name === "up") {
        event.preventDefault?.();
        moveField(-1);
        return;
      }
      if (
        event.name === "return" ||
        event.name === "enter" ||
        event.name === "space"
      ) {
        const field = visibleFields()[clampedFieldIdx()];
        if (field) {
          event.preventDefault?.();
          if (field.type_kind === "bool") {
            stageUpdate(field.name, !Boolean(effectiveValue(field)));
          } else if (field.type_kind === "enum" || field.choices.length > 0) {
            if (field.choices.length > 0) {
              const current = String(effectiveValue(field) ?? "");
              const idx = field.choices.indexOf(current);
              const next = field.choices[(idx + 1) % field.choices.length]!;
              stageUpdate(field.name, next);
            }
          } else {
            setEditingField(field.name);
          }
        }
        return;
      }
      if (
        event.name === "r" &&
        !event.ctrl &&
        !event.meta &&
        !event.shift
      ) {
        const field = visibleFields()[clampedFieldIdx()];
        if (field && (field.source !== "default" || isFieldPending(field.name))) {
          event.preventDefault?.();
          void handleResetField(field.name);
        }
        return;
      }
      return;
    }
    if (event.name === "down") {
      event.preventDefault?.();
      moveTopic(1);
      return;
    }
    if (event.name === "up") {
      event.preventDefault?.();
      moveTopic(-1);
    }
  };

  useKeyboard((event) => {
    if (!props.visible) return;
    handleKeyDown(event);
  });

  const effectiveValue = (field: SettingFieldData): unknown => {
    const pending = pendingUpdates();
    if (field.name in pending) {
      return pending[field.name];
    }
    return field.current_value;
  };

  const isFieldPending = (fieldName: string): boolean =>
    fieldName in pendingUpdates();

  const fieldError = (fieldName: string): string | undefined =>
    previewResult()?.errors?.[fieldName];

  const previewSummaryErrors = createMemo(() => {
    const errs = previewResult()?.errors;
    if (!errs) return [];
    return Object.entries(errs);
  });

  const previewDiffs = createMemo(() => previewResult()?.diffs ?? []);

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
          width="94%"
          height="90%"
          backgroundColor={THEME.surface}
          border={true}
          borderStyle="rounded"
          borderColor={THEME.borderFocus}
          paddingX={1}
          paddingY={0}
          gap={0}
        >
          {/* Header */}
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
            gap={1}
          >
            <text fg={THEME.accent} wrapMode="none">
              <strong>
                Settings Studio — All Variables ({totalFieldsCount()} fields /{" "}
                {topics().length} topics)
              </strong>
            </text>
            <box flexDirection="row" gap={2} alignItems="center" flexShrink={0}>
              <Show when={pendingCount() > 0}>
                <box backgroundColor={THEME.badgePerm} paddingX={1}>
                  <text fg={THEME.warning}>[{pendingCount()} pending]</text>
                </box>
              </Show>
              <Show when={props.onRefresh}>
                <box onMouseDown={() => props.onRefresh?.()}>
                  <text fg={THEME.textMuted}>[Refresh]</text>
                </box>
              </Show>
              <box onMouseDown={() => props.onClose()}>
                <text fg={THEME.textMuted}>[Esc Close]</text>
              </box>
            </box>
          </box>

          {/* Search Bar */}
          <box
            flexDirection="row"
            alignItems="center"
            width="100%"
            height={1}
            backgroundColor={THEME.surfaceAlt}
            paddingX={1}
            gap={1}
            flexShrink={0}
          >
            <text fg={THEME.accent}>Search:</text>
            <input
              ref={(el) => {
                searchInputRef = el;
              }}
              flexGrow={1}
              value={searchQuery()}
              placeholder="Filter by field name, PAA_* env var, description, or topic..."
              backgroundColor={THEME.surfaceAlt}
              textColor={THEME.text}
              focusedBackgroundColor={THEME.surfaceAlt}
              focusedTextColor={THEME.text}
              placeholderColor={THEME.textMuted}
              focused={
                props.visible &&
                editingField() === null &&
                focusedPane() === "topics"
              }
              onInput={(val) => {
                const text =
                  typeof val === "string"
                    ? val
                    : (searchInputRef?.value ?? searchQuery());
                setSearchQuery(text);
                setSelectedFieldIdx(0);
              }}
            />
            <Show when={normalizedQuery().length > 0}>
              <text fg={THEME.textMuted} flexShrink={0}>
                {visibleFields().length} match
                {visibleFields().length === 1 ? "" : "es"}
              </text>
            </Show>
          </box>

          {/* Two-Pane Body */}
          <box flexDirection="row" flexGrow={1} width="100%" minHeight={0}>
            {/* Left Pane: Topics */}
            <box
              flexDirection="column"
              width={38}
              flexShrink={0}
              border={["right"]}
              borderStyle="single"
              borderColor={
                focusedPane() === "topics" ? THEME.borderFocus : THEME.border
              }
              paddingRight={1}
            >
              <box height={1} flexShrink={0}>
                <text
                  fg={
                    focusedPane() === "topics" ? THEME.accent : THEME.textMuted
                  }
                >
                  <strong>Topics ({topics().length})</strong>
                </text>
              </box>
              <scrollbox flexGrow={1} width="100%" scrollY={true} scrollX={false}>
                <box flexDirection="column" width="100%" gap={0}>
                  <For each={topics()}>
                    {(topic, index) => {
                      const isSelected = () =>
                        normalizedQuery().length === 0 &&
                        isTopicSelected(index());
                      return (
                        <box
                          flexDirection="row"
                          justifyContent="space-between"
                          alignItems="center"
                          width="100%"
                          height={1}
                          paddingX={0}
                          backgroundColor={
                            isSelected() ? THEME.surfaceAlt : THEME.surface
                          }
                          onMouseDown={() => {
                            setSearchQuery("");
                            setSelectedTopicIndex(index());
                            setSelectedFieldIdx(0);
                            setFocusedPane("topics");
                            setEditingField(null);
                          }}
                        >
                          <text
                            fg={isSelected() ? THEME.accent : THEME.text}
                            wrapMode="none"
                            flexGrow={1}
                          >
                            {isSelected() ? "▸ " : "  "}
                            {topic.label} ({topic.count})
                          </text>
                          <Show when={topic.modified_count > 0}>
                            <text fg={THEME.warning} flexShrink={0}>
                              [{topic.modified_count} mod]
                            </text>
                          </Show>
                        </box>
                      );
                    }}
                  </For>
                </box>
              </scrollbox>
            </box>

            {/* Right Pane: Variables */}
            <box
              flexDirection="column"
              flexGrow={1}
              paddingLeft={1}
              minWidth={0}
            >
              <box
                flexDirection="row"
                justifyContent="space-between"
                alignItems="center"
                height={1}
                flexShrink={0}
              >
                <text fg={THEME.textMuted} wrapMode="none">
                  {normalizedQuery().length > 0
                    ? `Search results for "${searchQuery()}" (${visibleFields().length})`
                    : `${activeTopic()?.label ?? "Variables"} (${visibleFields().length})`}
                </text>
                <Show when={props.schema?.env_file}>
                  <text fg={THEME.textMuted} wrapMode="none">
                    {props.schema?.env_file}
                  </text>
                </Show>
              </box>

              <Show when={props.loading}>
                <box paddingY={1}>
                  <text fg={THEME.accent}>Loading settings schema...</text>
                </box>
              </Show>

              <Show when={props.error}>
                <box paddingY={1}>
                  <text fg={THEME.error}>Error: {props.error}</text>
                </box>
              </Show>

              <Show
                when={!props.loading && visibleFields().length > 0}
                fallback={
                  <Show when={!props.loading}>
                    <box
                      flexGrow={1}
                      justifyContent="center"
                      alignItems="center"
                    >
                      <text fg={THEME.textMuted}>
                        {props.schema
                          ? "No matching settings found."
                          : "No settings schema loaded."}
                      </text>
                    </box>
                  </Show>
                }
              >
                <scrollbox
                  flexGrow={1}
                  width="100%"
                  scrollY={true}
                  scrollX={false}
                >
                  <box flexDirection="column" width="100%" gap={0}>
                    <For each={visibleFields()}>
                      {(field, index) => {
                        const isPending = () => isFieldPending(field.name);
                        const isFocusedRow = () =>
                          focusedPane() === "fields" && isFieldFocused(index());
                        const val = () => effectiveValue(field);
                        const err = () => fieldError(field.name);
                        const hasChoices = () =>
                          field.type_kind === "enum" || field.choices.length > 0;
                        const isSecret = () =>
                          field.is_secret || field.type_kind === "secret";

                        const handleToggleBool = () => {
                          const current = Boolean(val());
                          stageUpdate(field.name, !current);
                        };

                        const handleCycleChoice = () => {
                          if (field.choices.length === 0) return;
                          const current = String(val() ?? "");
                          const idx = field.choices.indexOf(current);
                          const next =
                            field.choices[(idx + 1) % field.choices.length]!;
                          stageUpdate(field.name, next);
                        };

                        return (
                          <box
                            flexDirection="column"
                            width="100%"
                            border={["bottom"]}
                            borderStyle="single"
                            borderColor={
                              isFocusedRow() ? THEME.borderFocus : THEME.border
                            }
                            backgroundColor={
                              isPending() || isFocusedRow()
                                ? THEME.surfaceAlt
                                : THEME.surface
                            }
                            paddingX={1}
                            paddingY={0}
                          >
                            {/* Field header row */}
                            <box
                              flexDirection="row"
                              justifyContent="space-between"
                              alignItems="center"
                              width="100%"
                              gap={1}
                            >
                              <box flexDirection="row" gap={1} flexGrow={1}>
                                <text
                                  fg={
                                    isPending() || isFocusedRow()
                                      ? THEME.accent
                                      : THEME.text
                                  }
                                  wrapMode="none"
                                >
                                  <strong>
                                    {isFocusedRow() ? "▸ " : ""}
                                    {isPending() ? "* " : ""}
                                    {field.name}
                                  </strong>
                                </text>
                                <text fg={THEME.textMuted} wrapMode="none">
                                  {field.env_var}
                                </text>
                                <text fg={THEME.accent} wrapMode="none">
                                  [{field.type_kind}]
                                </text>
                                <Show when={field.source !== "default"}>
                                  <text fg={THEME.success} wrapMode="none">
                                    [{field.source}]
                                  </text>
                                </Show>
                                <Show when={field.deprecated}>
                                  <box backgroundColor={THEME.badgePerm} paddingX={1}>
                                    <text fg={THEME.warning}>DEPRECATED</text>
                                  </box>
                                </Show>
                                <Show when={!field.hot_reloadable}>
                                  <text fg={THEME.warning} wrapMode="none">
                                    [restart]
                                  </text>
                                </Show>
                              </box>
                              <box
                                flexShrink={0}
                                onMouseDown={() => handleResetField(field.name)}
                              >
                                <text fg={THEME.textMuted}>[Reset]</text>
                              </box>
                            </box>

                            {/* Description */}
                            <Show when={field.description}>
                              <text fg={THEME.textMuted}>
                                {field.description}
                              </text>
                            </Show>

                            {/* Type-specific editor row */}
                            <box
                              flexDirection="row"
                              alignItems="center"
                              gap={1}
                              width="100%"
                            >
                              <Show when={field.type_kind === "bool"}>
                                <box
                                  paddingX={1}
                                  backgroundColor={
                                    Boolean(val())
                                      ? THEME.badgeAgent
                                      : THEME.surfaceAlt
                                  }
                                  onMouseDown={handleToggleBool}
                                >
                                  <text
                                    fg={
                                      Boolean(val())
                                        ? THEME.success
                                        : THEME.textMuted
                                    }
                                  >
                                    [{Boolean(val()) ? "true" : "false"}]
                                  </text>
                                </box>
                                <text fg={THEME.textMuted}>click to toggle</text>
                              </Show>

                              <Show
                                when={
                                  field.type_kind !== "bool" && hasChoices()
                                }
                              >
                                <box
                                  paddingX={1}
                                  backgroundColor={THEME.badgeModel}
                                  onMouseDown={handleCycleChoice}
                                >
                                  <text fg={THEME.text}>
                                    [{formatDisplayValue(val(), false)} ↻]
                                  </text>
                                </box>
                                <text fg={THEME.textMuted}>
                                  choices: {field.choices.join(", ")}
                                </text>
                              </Show>

                              <Show when={isSecret()}>
                                <box
                                  flexGrow={1}
                                  backgroundColor={THEME.surfaceAlt}
                                  paddingX={1}
                                  onMouseDown={() => {
                                    setFocusedPane("fields");
                                    setSelectedFieldIdx(index());
                                    setEditingField(field.name);
                                  }}
                                >
                                  <text
                                    fg={
                                      isEditingField(field.name) ||
                                      (typeof pendingUpdates()[field.name] === "string" &&
                                        (pendingUpdates()[field.name] as string).length > 0)
                                        ? THEME.text
                                        : THEME.textMuted
                                    }
                                  >
                                    {typeof pendingUpdates()[field.name] === "string" &&
                                    (pendingUpdates()[field.name] as string).length > 0
                                      ? `${maskSecret(pendingUpdates()[field.name] as string)}${isEditingField(field.name) ? " (editing — Enter/Esc done)" : ""}`
                                      : field.is_set
                                        ? `${SECRET_MASK}${isEditingField(field.name) ? " (type new secret; Enter/Esc done)" : " (click to replace)"}`
                                        : isEditingField(field.name)
                                          ? "(type secret; Enter/Esc done)"
                                          : "(unset)"}
                                  </text>
                                </box>
                              </Show>

                              <Show
                                when={
                                  field.type_kind !== "bool" &&
                                  !hasChoices() &&
                                  !isSecret()
                                }
                              >
                                <input
                                  flexGrow={1}
                                  value={formatInputValue(field, val())}
                                  placeholder={`default: ${formatDisplayValue(field.default_value, false)}`}
                                  backgroundColor={THEME.surfaceAlt}
                                  textColor={THEME.text}
                                  focusedBackgroundColor={THEME.surfaceAlt}
                                  focusedTextColor={THEME.text}
                                  placeholderColor={THEME.textMuted}
                                  focused={isEditingField(field.name)}
                                  onMouseDown={() => {
                                    setFocusedPane("fields");
                                    setSelectedFieldIdx(index());
                                    setEditingField(field.name);
                                  }}
                                  onInput={(raw) => {
                                    if (
                                      typeof raw === "string" &&
                                      isEditingField(field.name)
                                    ) {
                                      const parsed = parseStagedInput(field, raw);
                                      const isEqual =
                                        field.type_kind === "list" ||
                                        field.type_kind === "dict"
                                          ? JSON.stringify(parsed) ===
                                            JSON.stringify(field.current_value)
                                          : Object.is(parsed, field.current_value);
                                      if (isEqual) {
                                        clearPendingForField(field.name);
                                      } else {
                                        stageUpdate(field.name, parsed);
                                      }
                                    }
                                  }}
                                />
                              </Show>
                            </box>

                            {/* Field-level validation error */}
                            <Show when={err()}>
                              <text fg={THEME.error}>! {err()}</text>
                            </Show>
                          </box>
                        );
                      }}
                    </For>
                  </box>
                </scrollbox>
              </Show>
            </box>
          </box>

          {/* Footer / Validation & Diff Bar */}
          <box
            flexDirection="column"
            width="100%"
            border={["top"]}
            borderStyle="single"
            borderColor={THEME.border}
            flexShrink={0}
            gap={0}
          >
            <Show when={statusMessage() || previewSummaryErrors().length > 0}>
              <box flexDirection="row" gap={2} width="100%">
                <Show when={statusMessage()}>
                  <text
                    fg={
                      statusTone() === "error"
                        ? THEME.error
                        : statusTone() === "success"
                          ? THEME.success
                          : THEME.textMuted
                    }
                    wrapMode="none"
                  >
                    {statusMessage()}
                  </text>
                </Show>
                <Show when={previewSummaryErrors().length > 0}>
                  <text fg={THEME.error} wrapMode="none">
                    {previewSummaryErrors()
                      .slice(0, 2)
                      .map(([k, v]) => `${k}: ${v}`)
                      .join(" | ")}
                  </text>
                </Show>
              </box>
            </Show>

            <Show when={previewDiffs().length > 0}>
              <box flexDirection="row" gap={2} width="100%">
                <text fg={THEME.accent} wrapMode="none">
                  Diff:{" "}
                  {previewDiffs()
                    .slice(0, 3)
                    .map((d) => {
                      const field = fieldByName().get(d.name);
                      const secret = Boolean(
                        field?.is_secret || field?.type_kind === "secret",
                      );
                      return `${d.name}: ${formatDisplayValue(d.old_value, secret)} -> ${formatDisplayValue(d.new_value, secret)}`;
                    })
                    .join(" | ")}
                  {previewDiffs().length > 3
                    ? ` (+${previewDiffs().length - 3} more)`
                    : ""}
                </text>
              </box>
            </Show>

            <box
              flexDirection="row"
              justifyContent="space-between"
              alignItems="center"
              width="100%"
              height={1}
            >
              <box flexDirection="row" gap={2} alignItems="center" flexShrink={0}>
                <box onMouseDown={() => void handlePreview()} flexShrink={0}>
                  <text fg={busy() ? THEME.textMuted : THEME.accent} wrapMode="none">
                    [Preview Diff]
                  </text>
                </box>
                <box onMouseDown={() => void handleApply(false)} flexShrink={0}>
                  <text fg={busy() ? THEME.textMuted : THEME.success} wrapMode="none">
                    [Apply (Session Only)]
                  </text>
                </box>
                <box onMouseDown={() => void handleApply(true)} flexShrink={0}>
                  <text fg={busy() ? THEME.textMuted : THEME.warning} wrapMode="none">
                    [Save to .env]
                  </text>
                </box>
                <box onMouseDown={handleDiscard} flexShrink={0}>
                  <text fg={THEME.textMuted} wrapMode="none">[Discard Changes]</text>
                </box>
              </box>
              <text fg={THEME.textMuted} wrapMode="none">
                {focusedPane() === "fields"
                  ? "Tab · ↑/↓ · ↵/␣ · r · Esc"
                  : "Tab · ↑/↓ · Esc"}
              </text>
            </box>
          </box>
        </box>
      </box>
    </Show>
  );
};
