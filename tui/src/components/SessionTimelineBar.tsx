import { For, Show, createMemo, type Component } from "solid-js";
import { THEME } from "../theme/palette";
import { collapseToSingleLine } from "../utils/sanitize";

export type TimelineMilestoneKind = "user" | "tool" | "error" | "approval";

export interface SessionTimelineMilestone {
  id: string;
  label: string;
  kind: TimelineMilestoneKind;
}

export interface SessionTimelineBarProps {
  autoFollow: boolean;
  unseenCount: number;
  milestones: SessionTimelineMilestone[];
  onJumpToLatest: () => void;
  onToggleFollow: () => void;
  onJumpToMilestone?: (id: string) => void;
}

const MAX_VISIBLE_MILESTONES = 4;
const MAX_MILESTONE_LABEL_LEN = 18;

function milestoneFg(kind: TimelineMilestoneKind): string {
  switch (kind) {
    case "error":
      return THEME.error;
    case "approval":
      return THEME.warning;
    case "tool":
      return THEME.info;
    case "user":
    default:
      return THEME.accent;
  }
}

function milestoneBg(kind: TimelineMilestoneKind): string {
  return kind === "approval" ? THEME.badgePerm : THEME.surfaceAlt;
}

function milestoneIcon(kind: TimelineMilestoneKind): string {
  switch (kind) {
    case "error":
      return "!";
    case "approval":
      return "?";
    case "tool":
      return "⚙";
    case "user":
    default:
      return "›";
  }
}

/**
 * Compact session timeline and scroll-follow indicator bar.
 * Surfaces paused scroll-follow status with unseen count jump-back action
 * and clickable pills for up to the 4 most recent session milestones.
 */
export const SessionTimelineBar: Component<SessionTimelineBarProps> = (props) => {
  const visibleMilestones = createMemo<SessionTimelineMilestone[]>(() =>
    props.milestones.slice(-MAX_VISIBLE_MILESTONES),
  );

  const shouldShow = createMemo(
    () => !props.autoFollow || visibleMilestones().length > 0,
  );

  const jumpLabel = createMemo(() =>
    props.unseenCount > 0
      ? `[↓ Jump to latest (${props.unseenCount} new)]`
      : "[↓ Resume follow]",
  );

  return (
    <Show when={shouldShow()}>
      <box
        flexDirection="row"
        justifyContent="space-between"
        alignItems="center"
        width="100%"
        height={1}
        backgroundColor={THEME.surface}
        border={["top"]}
        borderStyle="single"
        borderColor={props.autoFollow ? THEME.border : THEME.warning}
        paddingX={1}
        gap={1}
        flexShrink={0}
      >
        <box flexDirection="row" alignItems="center" gap={2} flexShrink={0}>
          <Show
            when={!props.autoFollow}
            fallback={
              <box onMouseDown={() => props.onToggleFollow()}>
                <text fg={THEME.success} wrapMode="none">
                  ● Following
                </text>
              </box>
            }
          >
            <box onMouseDown={() => props.onToggleFollow()}>
              <text fg={THEME.warning} wrapMode="none">
                PAUSED · ↑ Reading history
              </text>
            </box>
            <box
              paddingX={1}
              backgroundColor={THEME.accentSoft}
              onMouseDown={() => props.onJumpToLatest()}
            >
              <text fg={THEME.accent} wrapMode="none">
                {jumpLabel()}
              </text>
            </box>
          </Show>
        </box>

        <Show when={visibleMilestones().length > 0}>
          <box flexDirection="row" alignItems="center" gap={1} flexShrink={1}>
            <For each={visibleMilestones()}>
              {(milestone) => (
                <box
                  paddingX={1}
                  backgroundColor={milestoneBg(milestone.kind)}
                  flexShrink={0}
                  onMouseDown={() => props.onJumpToMilestone?.(milestone.id)}
                >
                  <text fg={milestoneFg(milestone.kind)} wrapMode="none">
                    {milestoneIcon(milestone.kind)}{" "}
                    {collapseToSingleLine(
                      milestone.label,
                      MAX_MILESTONE_LABEL_LEN,
                    )}
                  </text>
                </box>
              )}
            </For>
          </box>
        </Show>
      </box>
    </Show>
  );
};
