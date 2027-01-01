import {
  createEffect,
  createMemo,
  createSelector,
  createSignal,
  For,
  Show,
  type Component,
} from "solid-js";
import { useKeyboard } from "@opentui/solid";
import type {
  InputRenderable,
  KeyEvent,
  ScrollBoxRenderable,
} from "@opentui/core";
import type { DashboardTaskEntry } from "../bridge/types";
import { THEME } from "../theme/palette";
import {
  stripSingleLineControls,
  stripTerminalControls,
} from "../utils/sanitize";

export interface DashboardViewProps {
  tasks: DashboardTaskEntry[];
  selectedTaskId?: string | null;
  onSelectTask?: (taskId: string) => void;
  onOpenTaskPlanner?: (taskId: string) => void;
  onResolveGate?: (
    taskId: string,
    approved: boolean,
    note: string,
  ) => Promise<void> | void;
  onRefresh?: () => void;
  focused?: boolean;
  scrollBoxRef?: (el: ScrollBoxRenderable) => void;
}

function shortTaskId(taskId: string): string {
  return taskId.slice(0, 8);
}

function statusColor(status: string): string {
  const normalized = status.toLowerCase();
  if (
    normalized.includes("fail") ||
    normalized.includes("error") ||
    normalized.includes("reject")
  ) {
    return THEME.error;
  }
  if (
    normalized.includes("wait") ||
    normalized.includes("pend") ||
    normalized.includes("gate") ||
    normalized.includes("pause")
  ) {
    return THEME.warning;
  }
  if (
    normalized.includes("done") ||
    normalized.includes("complete") ||
    normalized.includes("pass") ||
    normalized.includes("commit")
  ) {
    return THEME.success;
  }
  return THEME.accent;
}

function extractQuestionPrompt(question: Record<string, unknown>, idx: number): string {
  const candidateKeys = [
    "prompt",
    "question",
    "summary",
    "message",
    "description",
    "reason",
    "title",
    "text",
  ];
  for (const key of candidateKeys) {
    const val = question[key];
    if (typeof val === "string" && val.trim().length > 0) {
      return val.trim();
    }
  }
  return `Pending attestation gate #${idx + 1}`;
}

function extractQuestionMeta(question: Record<string, unknown>): string | null {
  const parts: string[] = [];
  if (typeof question.gate_id === "string" && question.gate_id.trim()) {
    parts.push(`gate: ${question.gate_id}`);
  } else if (typeof question.id === "string" && question.id.trim()) {
    parts.push(`id: ${question.id}`);
  }
  if (typeof question.action === "string" && question.action.trim()) {
    parts.push(`action: ${question.action}`);
  }
  if (typeof question.risk === "string" && question.risk.trim()) {
    parts.push(`risk: ${question.risk}`);
  }
  return parts.length > 0 ? parts.join(" · ") : null;
}

/**
 * Tier 1 (/dashboard) bird's-eye matrix and inline Question / Gate Resolver.
 */
export const DashboardView: Component<DashboardViewProps> = (props) => {
  const [internalSelectedId, setInternalSelectedId] = createSignal<string | null>(
    props.selectedTaskId ?? props.tasks[0]?.task_id ?? null,
  );
  const [resolutionNote, setResolutionNote] = createSignal("");
  const [resolvingTaskIds, setResolvingTaskIds] = createSignal<ReadonlySet<string>>(new Set());
  const [feedback, setFeedback] = createSignal<{
    kind: "success" | "error";
    text: string;
  } | null>(null);

  let noteInputRef: InputRenderable | undefined;

  const selectedIndex = createMemo(() => {
    const candidate =
      props.selectedTaskId !== undefined && props.selectedTaskId !== null
        ? props.selectedTaskId
        : internalSelectedId();
    if (candidate) {
      const idx = props.tasks.findIndex((t) => t.task_id === candidate);
      if (idx >= 0) return idx;
    }
    return props.tasks.length > 0 ? 0 : -1;
  });

  const selectedTask = createMemo<DashboardTaskEntry | null>(() => {
    const idx = selectedIndex();
    return idx >= 0 ? (props.tasks[idx] ?? null) : null;
  });

  const selectedTaskId = createMemo<string | null>(
    () => selectedTask()?.task_id ?? null,
  );

  const isSelected = createSelector(selectedTaskId);
  const isSelectedResolving = createMemo(() => {
    const id = selectedTaskId();
    return id !== null && resolvingTaskIds().has(id);
  });

  const totalPendingGates = createMemo(() =>
    props.tasks.reduce((sum, task) => sum + task.pending_questions.length, 0),
  );

  // Reset feedback when switching tasks.
  let previousTaskId: string | null = null;
  createEffect(() => {
    const nextId = selectedTaskId();
    if (nextId !== previousTaskId) {
      previousTaskId = nextId;
      setFeedback(null);
      setResolutionNote("");
    }
  });

  const selectTask = (taskId: string) => {
    setInternalSelectedId(taskId);
    props.onSelectTask?.(taskId);
  };

  const moveSelection = (delta: number) => {
    const len = props.tasks.length;
    if (len === 0) return;
    const currentIdx = selectedIndex();
    const base = currentIdx >= 0 ? currentIdx : 0;
    const nextIdx = (base + delta + len) % len;
    const nextTask = props.tasks[nextIdx];
    if (nextTask) {
      selectTask(nextTask.task_id);
    }
  };

  const handleKeyDown = (event: KeyEvent) => {
    if (event.name === "down" || event.name === "j") {
      event.preventDefault?.();
      moveSelection(1);
      return;
    }
    if (event.name === "up" || event.name === "k") {
      event.preventDefault?.();
      moveSelection(-1);
      return;
    }
    if (event.name === "a" && !event.ctrl && !event.meta) {
      const task = selectedTask();
      if (task && task.pending_questions.length > 0) {
        event.preventDefault?.();
        void handleResolve(true);
      }
      return;
    }
    if (event.name === "x" && !event.ctrl && !event.meta) {
      const task = selectedTask();
      if (task && task.pending_questions.length > 0) {
        event.preventDefault?.();
        void handleResolve(false);
      }
      return;
    }
    if (event.name === "r" && !event.ctrl && !event.meta) {
      event.preventDefault?.();
      props.onRefresh?.();
      return;
    }
    if (event.name === "return" || event.name === "enter") {
      if (noteInputRef?.focused) return;
      const task = selectedTask();
      if (task) {
        event.preventDefault?.();
        props.onOpenTaskPlanner?.(task.task_id);
      }
    }
  };

  useKeyboard((event) => {
    if (!props.focused) return;
    if (noteInputRef?.focused) {
      if (event.name === "escape") {
        event.preventDefault?.();
        noteInputRef.blur?.();
      }
      return;
    }
    handleKeyDown(event);
  });

  const handleResolve = async (approved: boolean) => {
    const task = selectedTask();
    if (!task || !props.onResolveGate || resolvingTaskIds().has(task.task_id)) return;
    const taskId = task.task_id;
    const note = resolutionNote().trim();
    setResolvingTaskIds((prev) => {
      const next = new Set(prev);
      next.add(taskId);
      return next;
    });
    setFeedback(null);
    try {
      await props.onResolveGate(taskId, approved, note);
      setFeedback({
        kind: "success",
        text: approved
          ? `Gate approved for ${shortTaskId(taskId)}${note ? ` — "${note}"` : ""}`
          : `Gate rejected for ${shortTaskId(taskId)}${note ? ` — "${note}"` : ""}`,
      });
      if (selectedTaskId() === taskId) {
        setResolutionNote("");
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      setFeedback({
        kind: "error",
        text: `Failed to resolve gate: ${message}`,
      });
    } finally {
      setResolvingTaskIds((prev) => {
        const next = new Set(prev);
        next.delete(taskId);
        return next;
      });
    }
  };

  return (
    <box
      flexDirection="column"
      flexGrow={1}
      width="100%"
      height="100%"
      backgroundColor={THEME.bg}
      overflow="hidden"
    >
      {/* Dashboard header */}
      <box
        flexDirection="row"
        justifyContent="space-between"
        alignItems="center"
        width="100%"
        minHeight={3}
        backgroundColor={THEME.surface}
        border={["bottom"]}
        borderStyle="single"
        borderColor={props.focused ? THEME.borderFocus : THEME.border}
        paddingX={1}
        gap={1}
        flexShrink={0}
      >
        <box flexDirection="row" gap={1} alignItems="center" flexShrink={0}>
          <text fg={THEME.accent} wrapMode="none">
            <strong>/dashboard — Control Plane Matrix</strong>
          </text>
          <text fg={THEME.textMuted}>|</text>
          <text fg={THEME.text} wrapMode="none">Tasks: {props.tasks.length}</text>
          <text
            fg={totalPendingGates() > 0 ? THEME.warning : THEME.textMuted}
            wrapMode="none"
          >
            Pending Gates: {totalPendingGates()}
          </text>
        </box>

        <box flexDirection="row" gap={1} alignItems="center" flexShrink={0}>
          <text fg={THEME.textMuted} wrapMode="none">
            ↑/↓ Select · Enter Planner
          </text>
          <box
            paddingX={1}
            backgroundColor={THEME.surfaceAlt}
            onMouseDown={() => props.onRefresh?.()}
          >
            <text fg={THEME.accent}>[Refresh]</text>
          </box>
        </box>
      </box>

      <Show
        when={props.tasks.length > 0}
        fallback={
          <box
            flexDirection="column"
            flexGrow={1}
            justifyContent="center"
            alignItems="center"
            paddingX={2}
            gap={1}
          >
            <text fg={THEME.text}>
              <strong>No active tasks yet</strong>
            </text>
            <text fg={THEME.textMuted}>
              Submit a task via /submit or News AI to monitor execution, sub-agents, and attestation gates here.
            </text>
            <Show when={props.onRefresh}>
              <box
                paddingX={2}
                backgroundColor={THEME.badgeModel}
                onMouseDown={() => props.onRefresh?.()}
              >
                <text fg={THEME.text}>[Refresh]</text>
              </box>
            </Show>
          </box>
        }
      >
        {/* Table header */}
        <box
          flexDirection="row"
          width="100%"
          height={1}
          backgroundColor={THEME.surfaceAlt}
          paddingX={1}
          gap={1}
          flexShrink={0}
        >
          <box width={10} flexShrink={0}>
            <text fg={THEME.textMuted}>
              <strong>ID</strong>
            </text>
          </box>
          <box flexGrow={1} flexShrink={1}>
            <text fg={THEME.textMuted}>
              <strong>Goal</strong>
            </text>
          </box>
          <box width={12} flexShrink={0}>
            <text fg={THEME.textMuted}>
              <strong>Phase</strong>
            </text>
          </box>
          <box width={12} flexShrink={0}>
            <text fg={THEME.textMuted}>
              <strong>Status</strong>
            </text>
          </box>
          <box width={8} justifyContent="flex-end" flexShrink={0}>
            <text fg={THEME.textMuted}>
              <strong>Agents</strong>
            </text>
          </box>
          <box width={14} justifyContent="flex-end" flexShrink={0}>
            <text fg={THEME.textMuted}>
              <strong>Gates</strong>
            </text>
          </box>
        </box>

        {/* Task matrix rows */}
        <scrollbox
          ref={props.scrollBoxRef}
          flexGrow={1}
          width="100%"
          scrollY={true}
          scrollX={false}
        >
          <box flexDirection="column" width="100%" gap={0}>
            <For each={props.tasks}>
              {(task) => {
                const selected = () => isSelected(task.task_id);
                const pendingCount = () => task.pending_questions.length;
                return (
                  <box
                    flexDirection="row"
                    alignItems="center"
                    width="100%"
                    height={1}
                    paddingX={1}
                    gap={1}
                    backgroundColor={
                      selected() ? THEME.surfaceAlt : THEME.bg
                    }
                    onMouseDown={() => selectTask(task.task_id)}
                  >
                    <box width={10} flexShrink={0}>
                      <text fg={selected() ? THEME.accent : THEME.text}>
                        {selected() ? "▸ " : "  "}
                        {shortTaskId(task.task_id)}
                      </text>
                    </box>
                    <box flexGrow={1} flexShrink={1} minWidth={0}>
                      <text fg={THEME.text} wrapMode="none">
                        {stripSingleLineControls(task.goal)}
                      </text>
                    </box>
                    <box width={12} flexShrink={0}>
                      <text fg={THEME.textMuted} wrapMode="none">
                        {stripSingleLineControls(task.phase)}
                      </text>
                    </box>
                    <box width={12} flexShrink={0}>
                      <text fg={statusColor(task.status)} wrapMode="none">
                        {stripSingleLineControls(task.status)}
                      </text>
                    </box>
                    <box width={8} justifyContent="flex-end" flexShrink={0}>
                      <text fg={THEME.text}>{task.sub_agent_count}</text>
                    </box>
                    <box width={14} justifyContent="flex-end" flexShrink={0}>
                      <Show
                        when={pendingCount() > 0}
                        fallback={<text fg={THEME.textMuted}>0 pending</text>}
                      >
                        <text
                          fg={pendingCount() > 1 ? THEME.error : THEME.warning}
                        >
                          <strong>[{pendingCount()} pending]</strong>
                        </text>
                      </Show>
                    </box>
                  </box>
                );
              }}
            </For>
          </box>
        </scrollbox>

        {/* Inline Question / Gate Resolver panel */}
        <Show when={selectedTask()}>
          {(task) => (
            <box
              flexDirection="column"
              width="100%"
              backgroundColor={THEME.surface}
              border={["top"]}
              borderStyle="single"
              borderColor={
                task().pending_questions.length > 0
                  ? THEME.warning
                  : THEME.border
              }
              paddingX={1}
              paddingY={0}
              gap={0}
              flexShrink={0}
            >
              {/* Selected task header & actions */}
              <box
                flexDirection="row"
                justifyContent="space-between"
                alignItems="center"
                width="100%"
                minWidth={0}
                gap={1}
              >
                <box flexDirection="row" gap={1} flexShrink={1} minWidth={0}>
                  <text fg={THEME.accent}>
                    <strong>Task {shortTaskId(task().task_id)}</strong>
                  </text>
                  <text fg={THEME.text} wrapMode="none">
                    {stripSingleLineControls(task().goal)}
                  </text>
                </box>
                <box flexDirection="row" gap={1} flexShrink={0}>
                  <box
                    paddingX={1}
                    backgroundColor={THEME.badgeModel}
                    onMouseDown={() =>
                      props.onOpenTaskPlanner?.(task().task_id)
                    }
                  >
                    <text fg={THEME.text}>
                      <strong>[Open Planner View]</strong>
                    </text>
                  </box>
                  <box
                    paddingX={1}
                    backgroundColor={THEME.surfaceAlt}
                    onMouseDown={() => props.onRefresh?.()}
                  >
                    <text fg={THEME.accent}>[Refresh]</text>
                  </box>
                </box>
              </box>

              {/* Metadata line */}
              <box flexDirection="row" gap={2} width="100%">
                <text fg={THEME.textMuted}>ID: {task().task_id}</text>
                <text fg={THEME.textMuted}>
                  Phase: {stripSingleLineControls(task().phase)}
                </text>
                <text fg={statusColor(task().status)}>
                  Status: {stripSingleLineControls(task().status)}
                </text>
                <text fg={THEME.textMuted}>
                  Sub-Agents: {task().sub_agent_count}
                </text>
                <Show when={task().updated_at}>
                  <text fg={THEME.textMuted}>Updated: {task().updated_at}</text>
                </Show>
              </box>

              {/* Pending Question / Gate Resolver */}
              <Show
                when={task().pending_questions.length > 0}
                fallback={
                  <box paddingY={0}>
                    <text fg={THEME.textMuted}>
                      No pending questions or attestation gates for this task.
                    </text>
                  </box>
                }
              >
                <box
                  flexDirection="column"
                  width="100%"
                  backgroundColor={THEME.surfaceAlt}
                  border={true}
                  borderStyle="rounded"
                  borderColor={THEME.warning}
                  paddingX={1}
                  gap={0}
                >
                  <text fg={THEME.warning}>
                    <strong>
                      Question / Gate Resolver ({task().pending_questions.length} pending)
                    </strong>
                  </text>

                  <For each={task().pending_questions}>
                    {(question, idx) => {
                      const prompt = () =>
                        stripTerminalControls(
                          extractQuestionPrompt(question, idx()),
                        );
                      const meta = () => {
                        const raw = extractQuestionMeta(question);
                        return raw ? stripSingleLineControls(raw) : null;
                      };
                      return (
                        <box flexDirection="column" width="100%">
                          <text fg={THEME.text} wrapMode="word">
                            {idx() + 1}. {prompt()}
                          </text>
                          <Show when={meta()}>
                            {(m) => <text fg={THEME.textMuted}>{m()}</text>}
                          </Show>
                        </box>
                      );
                    }}
                  </For>

                  <box
                    flexDirection="row"
                    alignItems="center"
                    width="100%"
                    gap={1}
                    height={1}
                    backgroundColor={THEME.bg}
                    paddingX={1}
                  >
                    <text fg={THEME.textMuted}>Note:</text>
                    <input
                      ref={(el) => {
                        noteInputRef = el;
                      }}
                      flexGrow={1}
                      value={resolutionNote()}
                      placeholder="Add optional approval note or answer..."
                      backgroundColor={THEME.bg}
                      textColor={THEME.text}
                      focusedBackgroundColor={THEME.bg}
                      focusedTextColor={THEME.text}
                      placeholderColor={THEME.textMuted}
                      onInput={(val) => {
                        const text =
                          typeof val === "string"
                            ? val
                            : (noteInputRef?.value ?? resolutionNote());
                        setResolutionNote(text);
                      }}
                    />
                  </box>

                  <box flexDirection="row" gap={2} alignItems="center">
                    <box
                      paddingX={1}
                      backgroundColor={THEME.badgeAgent}
                      onMouseDown={() => void handleResolve(true)}
                    >
                      <text fg={THEME.success}>
                        <strong>
                          {isSelectedResolving() ? "[Working...]" : "[Approve Gate]"}
                        </strong>
                      </text>
                    </box>
                    <box
                      paddingX={1}
                      backgroundColor={THEME.badgePerm}
                      onMouseDown={() => void handleResolve(false)}
                    >
                      <text fg={THEME.error}>
                        <strong>
                          {isSelectedResolving() ? "[Working...]" : "[Reject Gate]"}
                        </strong>
                      </text>
                    </box>
                    <Show when={feedback()}>
                      {(fb) => (
                        <text
                          fg={
                            fb().kind === "success"
                              ? THEME.success
                              : THEME.error
                          }
                        >
                          {stripTerminalControls(fb().text)}
                        </text>
                      )}
                    </Show>
                  </box>
                </box>
              </Show>
            </box>
          )}
        </Show>
      </Show>
    </box>
  );
};
