import { For, Show, createMemo, type Component } from "solid-js";
import { THEME } from "../theme/palette";
import { collapseToSingleLine } from "../utils/sanitize";
import type { AttachmentItem } from "../bridge/types";

export interface QueuedPromptItem {
  id: string;
  text: string;
  createdAt: string;
  attachments?: AttachmentItem[];
}

export interface PromptQueueBarProps {
  queue: QueuedPromptItem[];
  busy: boolean;
  maxPreviewLen?: number;
  onMoveUp: (id: string) => void;
  onMoveDown: (id: string) => void;
  onEdit?: (id: string) => void;
  onRemove: (id: string) => void;
  onSteerNow: (id: string) => void;
  onClearQueue: () => void;
}

/**
 * Compact multi-prompt queue bar rendered above the composer when follow-up
 * prompts are queued while the agent is streaming or busy.
 */
export const PromptQueueBar: Component<PromptQueueBarProps> = (props) => {
  const previewLen = createMemo(() => Math.max(12, props.maxPreviewLen ?? 72));
  const badgeColor = createMemo(() => (props.busy ? THEME.warning : THEME.accent));

  return (
    <Show when={props.queue.length > 0}>
      <box
        flexDirection="column"
        width="100%"
        minWidth={0}
        flexShrink={0}
        backgroundColor={THEME.surface}
        border={true}
        borderStyle="rounded"
        borderColor={badgeColor()}
        paddingX={1}
        gap={0}
      >
        <box
          flexDirection="row"
          justifyContent="space-between"
          alignItems="center"
          width="100%"
          minWidth={0}
          gap={1}
        >
          <box flexDirection="row" alignItems="center" gap={1} flexShrink={1} minWidth={0}>
            <box backgroundColor={THEME.surfaceAlt} paddingX={1} flexShrink={0}>
              <text fg={badgeColor()} wrapMode="none">
                <strong>QUEUED ({props.queue.length})</strong>
              </text>
            </box>
            <text fg={THEME.textMuted} wrapMode="none">
              {props.busy
                ? "Waiting for current turn to finish"
                : "Ready to send next prompt"}
            </text>
          </box>
          <box flexShrink={0} onMouseDown={() => props.onClearQueue()}>
            <text fg={THEME.textMuted} wrapMode="none">
              [Clear]
            </text>
          </box>
        </box>

        <For each={props.queue}>
          {(item, index) => {
            const isFirst = () => index() === 0;
            const isLast = () => index() === props.queue.length - 1;
            const preview = () => collapseToSingleLine(item.text, previewLen());
            const attCount = () => item.attachments?.length ?? 0;

            return (
              <box
                flexDirection="row"
                justifyContent="space-between"
                alignItems="center"
                width="100%"
                minWidth={0}
                backgroundColor={THEME.surfaceAlt}
                paddingX={1}
                gap={1}
              >
                <box flexDirection="row" alignItems="center" gap={1} flexShrink={1} minWidth={0}>
                  <text fg={THEME.textDim} flexShrink={0} wrapMode="none">
                    #{index() + 1}
                  </text>
                  <Show when={attCount() > 0}>
                    <text fg={THEME.accent} flexShrink={0} wrapMode="none">
                      📎{attCount()}
                    </text>
                  </Show>
                  <text fg={THEME.text} wrapMode="none">
                    {preview()}
                  </text>
                </box>
                <box flexDirection="row" alignItems="center" gap={1} flexShrink={0}>
                  <box onMouseDown={() => !isFirst() && props.onMoveUp(item.id)}>
                    <text fg={isFirst() ? THEME.textDim : THEME.textMuted} wrapMode="none">
                      [↑]
                    </text>
                  </box>
                  <box onMouseDown={() => !isLast() && props.onMoveDown(item.id)}>
                    <text fg={isLast() ? THEME.textDim : THEME.textMuted} wrapMode="none">
                      [↓]
                    </text>
                  </box>
                  <Show when={props.onEdit}>
                    <box onMouseDown={() => props.onEdit?.(item.id)}>
                      <text fg={THEME.text} wrapMode="none">
                        [Edit]
                      </text>
                    </box>
                  </Show>
                  <box onMouseDown={() => props.onSteerNow(item.id)}>
                    <text fg={THEME.accent} wrapMode="none">
                      <strong>[Steer]</strong>
                    </text>
                  </box>
                  <box onMouseDown={() => props.onRemove(item.id)}>
                    <text fg={THEME.error} wrapMode="none">
                      [✕]
                    </text>
                  </box>
                </box>
              </box>
            );
          }}
        </For>
      </box>
    </Show>
  );
};
