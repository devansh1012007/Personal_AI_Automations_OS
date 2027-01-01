import {
  For,
  Show,
  createEffect,
  createMemo,
  createSelector,
  createSignal,
  type Component,
} from "solid-js";
import type { InputRenderable, ScrollBoxRenderable } from "@opentui/core";
import { useKeyboard } from "@opentui/solid";
import { THEME } from "../theme/palette";
import {
  buildSplitRows,
  classifySyntaxTint,
  computeHunkLineOffsets,
  computeWordDiffSpans,
  filterDiffFiles,
  formatHunkForCopy,
  formatStageBadge,
  formatVisibleWhitespace,
  summarizeDiffChanges,
  type DiffFileEntry,
  type DiffFilterTab,
  type DiffHunkLine,
  type DiffScope,
  type DiffViewMode,
  type GitDiffSnapshot,
  type SyntaxTint,
} from "../utils/diff_format";
import { stripSingleLineControls, stripTerminalControls } from "../utils/sanitize";

export interface DiffViewerViewProps {
  snapshot: GitDiffSnapshot | null;
  loading?: boolean;
  error?: string | null;
  activeScope: DiffScope;
  reviewedPaths: ReadonlySet<string>;
  width?: number;
  focused?: boolean;
  stale?: boolean;
  verificationStatus?: "verified" | "agent_finished" | "unverified";
  onChangeScope: (scope: DiffScope) => void;
  onRefresh: () => void;
  onToggleReviewed: (path: string) => void;
  onRevertFile: (path: string) => Promise<void> | void;
  onCopyText?: (text: string, label: string) => void;
  onBack: () => void;
}

const FILTER_TABS: ReadonlyArray<{ id: DiffFilterTab; label: string }> = [
  { id: "all", label: "All" },
  { id: "unstaged", label: "Unstaged" },
  { id: "staged", label: "Staged" },
  { id: "unreviewed", label: "Unreviewed" },
  { id: "last_turn", label: "Last Turn" },
];

function normalizeStatusBadge(file: DiffFileEntry): {
  code: string;
  label: string;
  color: string;
} {
  if (file.status === "?") {
    return { code: "?", label: "UNTRACKED", color: THEME.warning };
  }
  if (file.status === "A") {
    return { code: "A", label: "ADDED", color: THEME.success };
  }
  if (file.status === "D") {
    return { code: "D", label: "DELETED", color: THEME.error };
  }
  if (file.status === "R") {
    return { code: "R", label: "RENAMED", color: THEME.accent };
  }
  return { code: "M", label: "MODIFIED", color: THEME.accent };
}

function formatLineNumber(num: number | null): string {
  if (num === null || num === undefined) {
    return "    ";
  }
  return String(num).padStart(4, " ");
}

function syntaxTintColor(tint: SyntaxTint, kind: DiffHunkLine["kind"]): string {
  if (kind === "meta" || tint === "comment") {
    return THEME.syntaxComment;
  }
  if (tint === "string") {
    return kind === "del" ? THEME.error : THEME.syntaxString;
  }
  if (tint === "keyword") {
    return kind === "add" ? THEME.success : kind === "del" ? THEME.error : THEME.syntaxKeyword;
  }
  if (kind === "add") {
    return THEME.success;
  }
  if (kind === "del") {
    return THEME.error;
  }
  return THEME.text;
}

function lineBackground(kind: DiffHunkLine["kind"] | null): string {
  if (kind === "add") {
    return THEME.diffAddBg;
  }
  if (kind === "del") {
    return THEME.diffDelBg;
  }
  return "transparent";
}

function linePrefixColor(kind: DiffHunkLine["kind"]): string {
  if (kind === "add") {
    return THEME.success;
  }
  if (kind === "del") {
    return THEME.error;
  }
  return THEME.textMuted;
}

function linePrefixChar(kind: DiffHunkLine["kind"]): string {
  if (kind === "add") {
    return "+";
  }
  if (kind === "del") {
    return "-";
  }
  if (kind === "meta") {
    return "\\";
  }
  return " ";
}

function renderSafeCode(content: string, showWhitespace: boolean): string {
  const clean = stripTerminalControls(content);
  return formatVisibleWhitespace(clean, showWhitespace);
}

function formatSnapshotTime(iso?: string): string {
  if (!iso) return "";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return "";
  return parsed.toTimeString().slice(0, 8);
}

export const DiffViewerView: Component<DiffViewerViewProps> = (props) => {
  let searchInputRef: InputRenderable | undefined;
  let diffScrollRef: ScrollBoxRenderable | undefined;

  const [activeTab, setActiveTab] = createSignal<DiffFilterTab>(props.activeScope);
  const [searchQuery, setSearchQuery] = createSignal("");
  const [searchFocused, setSearchFocused] = createSignal(false);
  const [viewMode, setViewMode] = createSignal<DiffViewMode>("unified");
  const [showWhitespace, setShowWhitespace] = createSignal(false);
  const [selectedIndex, setSelectedIndex] = createSignal(0);
  const [activeHunkIndex, setActiveHunkIndex] = createSignal(0);
  const [confirmRevertPath, setConfirmRevertPath] = createSignal<string | null>(null);
  const [reverting, setReverting] = createSignal(false);
  const [revertError, setRevertError] = createSignal<string | null>(null);

  createEffect(() => {
    const scope = props.activeScope;
    setActiveTab((current) => (current === "unreviewed" ? current : scope));
  });

  const allFiles = createMemo<DiffFileEntry[]>(() => props.snapshot?.files ?? []);

  const filteredFiles = createMemo<DiffFileEntry[]>(() =>
    filterDiffFiles(allFiles(), activeTab(), props.reviewedPaths, searchQuery()),
  );

  const clampedFileIndex = createMemo(() => {
    const len = filteredFiles().length;
    if (len === 0) return 0;
    return Math.min(Math.max(selectedIndex(), 0), len - 1);
  });

  const selectedFile = createMemo<DiffFileEntry | null>(() => {
    const list = filteredFiles();
    if (list.length === 0) return null;
    return list[clampedFileIndex()] ?? null;
  });

  const isFileSelected = createSelector(clampedFileIndex);
  const isTabActive = createSelector(activeTab);

  const summary = createMemo(() => summarizeDiffChanges(allFiles(), props.reviewedPaths));

  const hunkCount = createMemo(() => selectedFile()?.hunks.length ?? 0);

  const clampedHunkIndex = createMemo(() => {
    const count = hunkCount();
    if (count === 0) return 0;
    return Math.min(Math.max(activeHunkIndex(), 0), count - 1);
  });

  const activeHunk = createMemo(() => {
    const file = selectedFile();
    if (!file || file.hunks.length === 0) return null;
    return file.hunks[clampedHunkIndex()] ?? null;
  });

  createEffect(() => {
    // Reset active hunk whenever the selected file changes
    selectedFile()?.path;
    setActiveHunkIndex(0);
  });

  const isCompact = createMemo(() => (props.width ?? 120) < 100);
  const effectiveViewMode = createMemo<DiffViewMode>(() =>
    isCompact() ? "unified" : viewMode(),
  );
  const splitCoerced = createMemo(() => isCompact() && viewMode() === "split");

  const hunkOffsets = createMemo(() => {
    const file = selectedFile();
    if (!file || file.hunks.length === 0) return [];
    return computeHunkLineOffsets(file.hunks, effectiveViewMode());
  });

  // Scroll the diff pane to the active hunk whenever hunk index or file changes
  createEffect(() => {
    const idx = clampedHunkIndex();
    const offsets = hunkOffsets();
    const targetRow = offsets[idx] ?? 0;
    diffScrollRef?.scrollTo?.(targetRow);
  });

  const allReviewed = createMemo(
    () => summary().totalFiles > 0 && summary().reviewedCount >= summary().totalFiles,
  );

  const handleSelectTab = (tab: DiffFilterTab) => {
    setActiveTab(tab);
    setSelectedIndex(0);
    setActiveHunkIndex(0);
    setConfirmRevertPath(null);
    if (tab !== "unreviewed" && tab !== props.activeScope) {
      props.onChangeScope(tab);
    }
  };

  const handleCopyActiveHunk = () => {
    const hunk = activeHunk();
    const file = selectedFile();
    if (!hunk || !file || !props.onCopyText) return;
    props.onCopyText(
      formatHunkForCopy(hunk),
      `hunk ${clampedHunkIndex() + 1}/${hunkCount()} of ${stripSingleLineControls(file.path)}`,
    );
  };

  const handleCopyFilePath = () => {
    const file = selectedFile();
    if (!file || !props.onCopyText) return;
    props.onCopyText(file.path, `path ${stripSingleLineControls(file.path)}`);
  };

  const handleConfirmRevert = async () => {
    const target = confirmRevertPath();
    if (!target || reverting()) return;
    setReverting(true);
    setRevertError(null);
    try {
      await props.onRevertFile(target);
      setConfirmRevertPath(null);
    } catch (err) {
      setRevertError(err instanceof Error ? err.message : String(err));
    } finally {
      setReverting(false);
    }
  };

  const openRevertConfirm = () => {
    const file = selectedFile();
    if (!file) return;
    setRevertError(null);
    setConfirmRevertPath(file.path);
  };

  const stepFile = (delta: number) => {
    const len = filteredFiles().length;
    if (len === 0) return;
    setSelectedIndex((prev) => {
      const base = Math.min(Math.max(prev, 0), len - 1);
      return (base + delta + len) % len;
    });
    setConfirmRevertPath(null);
  };

  const stepHunk = (delta: number) => {
    const count = hunkCount();
    if (count <= 1) return;
    setActiveHunkIndex((prev) => (prev + delta + count) % count);
  };

  useKeyboard((event) => {
    if (props.focused === false) return;

    if (event.name === "escape") {
      event.preventDefault?.();
      if (confirmRevertPath() !== null) {
        setConfirmRevertPath(null);
        setRevertError(null);
        return;
      }
      if (searchFocused()) {
        searchInputRef?.blur?.();
        setSearchFocused(false);
        return;
      }
      props.onBack();
      return;
    }

    if (searchFocused()) {
      return;
    }

    if (confirmRevertPath() !== null) {
      if (event.name === "return" || event.name === "enter") {
        event.preventDefault?.();
        // Safe default: Enter cancels unless user explicitly clicks [Confirm Revert]
        setConfirmRevertPath(null);
        setRevertError(null);
      }
      return;
    }

    if (event.name === "down" || event.name === "j") {
      event.preventDefault?.();
      stepFile(1);
      return;
    }
    if (event.name === "up" || event.name === "k") {
      event.preventDefault?.();
      stepFile(-1);
      return;
    }
    if (event.name === "n") {
      event.preventDefault?.();
      stepHunk(1);
      return;
    }
    if (event.name === "p") {
      event.preventDefault?.();
      stepHunk(-1);
      return;
    }
    if (event.name === "v") {
      event.preventDefault?.();
      setViewMode((m) => (m === "unified" ? "split" : "unified"));
      return;
    }
    if (event.name === "w") {
      event.preventDefault?.();
      setShowWhitespace((v) => !v);
      return;
    }
    if (event.name === "m") {
      const file = selectedFile();
      if (file) {
        event.preventDefault?.();
        props.onToggleReviewed(file.path);
      }
      return;
    }
    if (event.name === "c" && !event.ctrl && !event.meta) {
      event.preventDefault?.();
      if (event.shift || event.sequence === "C") {
        handleCopyFilePath();
      } else {
        handleCopyActiveHunk();
      }
      return;
    }
    if (event.name === "x") {
      if (selectedFile()) {
        event.preventDefault?.();
        openRevertConfirm();
      }
      return;
    }
    if (event.name === "r") {
      event.preventDefault?.();
      props.onRefresh();
      return;
    }
    if (event.sequence === "/") {
      event.preventDefault?.();
      setSearchFocused(true);
      searchInputRef?.focus?.();
    }
  });

  const branchLabel = createMemo(() => {
    const snap = props.snapshot;
    if (!snap) return "—";
    const branch = stripSingleLineControls(snap.branch || "HEAD");
    if (snap.base_branch) {
      return `${branch} → ${stripSingleLineControls(snap.base_branch)}`;
    }
    return branch;
  });

  const snapshotTime = createMemo(() => formatSnapshotTime(props.snapshot?.generated_at));

  return (
    <box
      flexDirection="column"
      flexGrow={1}
      width="100%"
      height="100%"
      minWidth={0}
      backgroundColor={THEME.bg}
      overflow="hidden"
    >
      {/* Header */}
      <box
        flexDirection="row"
        justifyContent="space-between"
        alignItems="center"
        width="100%"
        minWidth={0}
        minHeight={3}
        backgroundColor={THEME.surface}
        border={["bottom"]}
        borderStyle="single"
        borderColor={THEME.border}
        paddingX={1}
        gap={1}
        flexShrink={0}
      >
        <box flexDirection="row" alignItems="center" gap={1} flexShrink={1} minWidth={0}>
          <text fg={THEME.accent}>
            <strong>DIFF REVIEW</strong>
          </text>
          <text fg={THEME.textMuted} wrapMode="none">
            {branchLabel()}
          </text>
          <Show when={snapshotTime().length > 0}>
            <text fg={THEME.textMuted} wrapMode="none">
              @{snapshotTime()}
            </text>
          </Show>
          <box backgroundColor={THEME.surfaceAlt} paddingX={1} flexShrink={0}>
            <text fg={THEME.text} wrapMode="none">
              {summary().totalFiles} files ·{" "}
              <span style={{ fg: THEME.success }}>+{summary().totalAdditions}</span>{" "}
              <span style={{ fg: THEME.error }}>-{summary().totalDeletions}</span>
            </text>
          </box>
          <box
            backgroundColor={allReviewed() ? THEME.badgeAgent : THEME.badgePerm}
            paddingX={1}
            flexShrink={0}
          >
            <text fg={allReviewed() ? THEME.success : THEME.warning} wrapMode="none">
              {summary().reviewedCount}/{summary().totalFiles} REVIEWED
            </text>
          </box>
        </box>

        <box flexDirection="row" alignItems="center" gap={1} flexShrink={0}>
          <box
            backgroundColor={effectiveViewMode() === "unified" ? THEME.badgeModel : THEME.surfaceAlt}
            paddingX={1}
            onMouseDown={() => setViewMode("unified")}
          >
            <text fg={effectiveViewMode() === "unified" ? THEME.text : THEME.textMuted}>
              [UNIFIED]
            </text>
          </box>
          <box
            backgroundColor={effectiveViewMode() === "split" ? THEME.badgeModel : THEME.surfaceAlt}
            paddingX={1}
            onMouseDown={() => setViewMode("split")}
          >
            <text fg={effectiveViewMode() === "split" ? THEME.text : THEME.textMuted}>
              {splitCoerced() ? "[SPLIT <100c]" : "[SPLIT]"}
            </text>
          </box>
          <box
            backgroundColor={THEME.surfaceAlt}
            paddingX={1}
            onMouseDown={() => props.onRefresh()}
          >
            <text fg={THEME.accent}>[Refresh]</text>
          </box>
          <box
            backgroundColor={THEME.surfaceAlt}
            paddingX={1}
            onMouseDown={() => props.onBack()}
          >
            <text fg={THEME.text}>[Esc Back]</text>
          </box>
        </box>
      </box>

      {/* Stale snapshot banner */}
      <Show when={props.stale}>
        <box
          flexDirection="row"
          justifyContent="space-between"
          alignItems="center"
          width="100%"
          backgroundColor={THEME.badgePerm}
          border={["bottom"]}
          borderStyle="single"
          borderColor={THEME.warning}
          paddingX={1}
          flexShrink={0}
        >
          <text fg={THEME.warning} wrapMode="none">
            [STALE] Workspace files changed since snapshot — press r to refresh.
          </text>
          <box
            backgroundColor={THEME.surfaceAlt}
            paddingX={1}
            onMouseDown={() => props.onRefresh()}
          >
            <text fg={THEME.accent}>[Refresh (r)]</text>
          </box>
        </box>
      </Show>

      {/* Filter & search bar */}
      <box
        flexDirection={isCompact() ? "column" : "row"}
        justifyContent="space-between"
        alignItems={isCompact() ? "stretch" : "center"}
        width="100%"
        minWidth={0}
        backgroundColor={THEME.surface}
        border={["bottom"]}
        borderStyle="single"
        borderColor={THEME.border}
        paddingX={1}
        paddingY={0}
        gap={1}
        flexShrink={0}
      >
        <box flexDirection="row" alignItems="center" gap={1} flexShrink={0}>
          <For each={FILTER_TABS}>
            {(tab) => {
              const active = () => isTabActive(tab.id);
              return (
                <box
                  backgroundColor={active() ? THEME.badgeModel : THEME.surfaceAlt}
                  paddingX={1}
                  onMouseDown={() => handleSelectTab(tab.id)}
                >
                  <text fg={active() ? THEME.text : THEME.textMuted} wrapMode="none">
                    [{tab.label}]
                  </text>
                </box>
              );
            }}
          </For>
        </box>

        <box
          flexDirection="row"
          alignItems="center"
          flexGrow={1}
          minWidth={16}
          height={1}
          backgroundColor={THEME.surfaceAlt}
          paddingX={1}
          gap={1}
          onMouseDown={() => {
            setSearchFocused(true);
            searchInputRef?.focus?.();
          }}
        >
          <text fg={THEME.textMuted}>/</text>
          <input
            ref={(el) => {
              searchInputRef = el;
            }}
            flexGrow={1}
            minWidth={0}
            value={searchQuery()}
            placeholder="Filter path, ext:ts, status:M..."
            backgroundColor={THEME.surfaceAlt}
            textColor={THEME.text}
            focusedBackgroundColor={THEME.surfaceAlt}
            focusedTextColor={THEME.text}
            placeholderColor={THEME.textMuted}
            focused={searchFocused()}
            onInput={(val) => {
              const text =
                typeof val === "string" ? val : (searchInputRef?.value ?? searchQuery());
              setSearchQuery(text);
              setSelectedIndex(0);
            }}
            onSubmit={() => {
              searchInputRef?.blur?.();
              setSearchFocused(false);
            }}
          />
          <Show when={searchQuery().length > 0}>
            <box
              onMouseDown={() => {
                setSearchQuery("");
                setSelectedIndex(0);
              }}
            >
              <text fg={THEME.textMuted}>[Clear]</text>
            </box>
          </Show>
        </box>
      </box>

      {/* Error banner */}
      <Show when={props.error}>
        {(err) => (
          <box
            width="100%"
            backgroundColor={THEME.diffDelBg}
            border={["bottom"]}
            borderStyle="single"
            borderColor={THEME.error}
            paddingX={1}
            flexShrink={0}
          >
            <text fg={THEME.error} wrapMode="word">
              ERROR: {stripTerminalControls(err())}
            </text>
          </box>
        )}
      </Show>

      {/* Main content area */}
      <box
        flexDirection={isCompact() ? "column" : "row"}
        flexGrow={1}
        width="100%"
        minWidth={0}
        minHeight={0}
        overflow="hidden"
      >
        {/* File tree pane */}
        <box
          flexDirection="column"
          width={isCompact() ? "100%" : 36}
          height={isCompact() ? 9 : "100%"}
          flexShrink={0}
          minWidth={0}
          backgroundColor={THEME.surface}
          border={isCompact() ? ["bottom"] : ["right"]}
          borderStyle="single"
          borderColor={THEME.border}
          overflow="hidden"
        >
          <box
            flexDirection="row"
            justifyContent="space-between"
            paddingX={1}
            backgroundColor={THEME.surfaceAlt}
            border={["bottom"]}
            borderStyle="single"
            borderColor={THEME.border}
            flexShrink={0}
          >
            <text fg={THEME.textMuted}>
              <strong>FILES ({filteredFiles().length})</strong>
            </text>
            <Show when={props.loading}>
              <text fg={THEME.warning}>LOADING…</text>
            </Show>
          </box>

          <scrollbox flexGrow={1} width="100%" scrollY={true} scrollX={false}>
            <Show
              when={filteredFiles().length > 0}
              fallback={
                <box paddingX={1} paddingY={1}>
                  <text fg={THEME.textMuted}>
                    {props.loading ? "Loading diff snapshot…" : "No matching files."}
                  </text>
                </box>
              }
            >
              <For each={filteredFiles()}>
                {(file, idx) => {
                  const selected = () => isFileSelected(idx());
                  const reviewed = () => props.reviewedPaths.has(file.path);
                  const badge = () => normalizeStatusBadge(file);
                  const stageBadge = () => formatStageBadge(file);
                  return (
                    <box
                      flexDirection="row"
                      justifyContent="space-between"
                      alignItems="center"
                      width="100%"
                      minWidth={0}
                      paddingX={1}
                      gap={1}
                      backgroundColor={selected() ? THEME.surfaceAlt : "transparent"}
                      border={selected() ? ["left"] : undefined}
                      borderColor={selected() ? THEME.borderFocus : undefined}
                      onMouseDown={() => {
                        setSelectedIndex(idx());
                        setConfirmRevertPath(null);
                      }}
                    >
                      <box flexDirection="row" alignItems="center" gap={1} flexShrink={1} minWidth={0}>
                        <text fg={reviewed() ? THEME.success : THEME.textMuted}>
                          {reviewed() ? "✓" : "○"}
                        </text>
                        <text fg={badge().color}>
                          <strong>{badge().code}</strong>
                        </text>
                        <Show when={stageBadge().length > 0}>
                          <text fg={THEME.textMuted}>{stageBadge()}</text>
                        </Show>
                        <text
                          fg={selected() ? THEME.text : THEME.textMuted}
                          wrapMode="none"
                        >
                          {stripSingleLineControls(file.path)}
                        </text>
                      </box>
                      <box flexDirection="row" gap={1} flexShrink={0}>
                        <Show when={file.additions > 0}>
                          <text fg={THEME.success}>+{file.additions}</text>
                        </Show>
                        <Show when={file.deletions > 0}>
                          <text fg={THEME.error}>-{file.deletions}</text>
                        </Show>
                      </box>
                    </box>
                  );
                }}
              </For>
            </Show>
          </scrollbox>
        </box>

        {/* Diff viewer pane */}
        <box
          flexDirection="column"
          flexGrow={1}
          minWidth={0}
          minHeight={0}
          backgroundColor={THEME.bg}
          overflow="hidden"
        >
          <Show
            when={selectedFile()}
            fallback={
              <box
                flexGrow={1}
                justifyContent="center"
                alignItems="center"
                paddingX={2}
              >
                <text fg={THEME.textMuted}>
                  {props.loading
                    ? "Loading git diff…"
                    : allFiles().length === 0
                      ? "Clean working tree — no changes for this scope."
                      : "Select a file to inspect its diff."}
                </text>
              </box>
            }
          >
            {(file) => {
              const badge = createMemo(() => normalizeStatusBadge(file()));
              const stageBadge = createMemo(() => formatStageBadge(file()));
              const isReviewed = createMemo(() => props.reviewedPaths.has(file().path));

              return (
                <>
                  {/* Active file toolbar */}
                  <box
                    flexDirection="row"
                    justifyContent="space-between"
                    alignItems="center"
                    width="100%"
                    minWidth={0}
                    backgroundColor={THEME.surface}
                    border={["bottom"]}
                    borderStyle="single"
                    borderColor={THEME.border}
                    paddingX={1}
                    gap={1}
                    flexShrink={0}
                  >
                    <box flexDirection="row" alignItems="center" gap={1} flexShrink={1} minWidth={0}>
                      <box backgroundColor={THEME.surfaceAlt} paddingX={1} flexShrink={0}>
                        <text fg={badge().color}>
                          <strong>{badge().label}</strong>
                        </text>
                      </box>
                      <Show when={stageBadge().length > 0}>
                        <box backgroundColor={THEME.surfaceAlt} paddingX={1} flexShrink={0}>
                          <text fg={THEME.textMuted}>{stageBadge()}</text>
                        </box>
                      </Show>
                      <text fg={THEME.text} wrapMode="none">
                        <strong>{stripSingleLineControls(file().path)}</strong>
                      </text>
                    </box>

                    <box flexDirection="row" alignItems="center" gap={1} flexShrink={0}>
                      <Show when={hunkCount() > 0}>
                        <text fg={THEME.textMuted} wrapMode="none">
                          Hunk {clampedHunkIndex() + 1}/{hunkCount()}
                        </text>
                      </Show>
                      <box
                        backgroundColor={showWhitespace() ? THEME.badgeModel : THEME.surfaceAlt}
                        paddingX={1}
                        onMouseDown={() => setShowWhitespace((v) => !v)}
                      >
                        <text fg={showWhitespace() ? THEME.text : THEME.textMuted}>
                          [WS: {showWhitespace() ? "ON" : "OFF"}]
                        </text>
                      </box>
                      <Show when={activeHunk() && props.onCopyText}>
                        <box
                          backgroundColor={THEME.surfaceAlt}
                          paddingX={1}
                          onMouseDown={handleCopyActiveHunk}
                        >
                          <text fg={THEME.accent}>[Copy Hunk (c)]</text>
                        </box>
                      </Show>
                      <Show when={props.onCopyText}>
                        <box
                          backgroundColor={THEME.surfaceAlt}
                          paddingX={1}
                          onMouseDown={handleCopyFilePath}
                        >
                          <text fg={THEME.textMuted}>[Path (C)]</text>
                        </box>
                      </Show>
                      <box
                        backgroundColor={isReviewed() ? THEME.badgeAgent : THEME.surfaceAlt}
                        paddingX={1}
                        onMouseDown={() => props.onToggleReviewed(file().path)}
                      >
                        <text fg={isReviewed() ? THEME.success : THEME.text}>
                          {isReviewed() ? "[Reviewed (m)]" : "[Mark Reviewed (m)]"}
                        </text>
                      </box>
                      <box
                        backgroundColor={THEME.diffDelBg}
                        paddingX={1}
                        onMouseDown={openRevertConfirm}
                      >
                        <text fg={THEME.error}>[Revert File (x)]</text>
                      </box>
                    </box>
                  </box>

                  {/* Safe two-step revert confirmation bar */}
                  <Show when={confirmRevertPath() !== null}>
                    <box
                      flexDirection="column"
                      width="100%"
                      minWidth={0}
                      backgroundColor={THEME.diffDelBg}
                      border={["bottom"]}
                      borderStyle="single"
                      borderColor={THEME.error}
                      paddingX={1}
                      gap={0}
                      flexShrink={0}
                    >
                      <box
                        flexDirection="row"
                        justifyContent="space-between"
                        alignItems="center"
                        width="100%"
                        minWidth={0}
                        gap={1}
                      >
                        <text fg={THEME.warning} wrapMode="none">
                          Confirm revert {stripSingleLineControls(confirmRevertPath()!)}?
                        </text>
                        <box flexDirection="row" gap={1} flexShrink={0}>
                          <box
                            backgroundColor={THEME.surfaceAlt}
                            paddingX={1}
                            onMouseDown={() => {
                              setConfirmRevertPath(null);
                              setRevertError(null);
                            }}
                          >
                            <text fg={THEME.text}>[Cancel]</text>
                          </box>
                          <box
                            backgroundColor={THEME.error}
                            paddingX={1}
                            onMouseDown={() => void handleConfirmRevert()}
                          >
                            <text fg={THEME.bg}>
                              <strong>{reverting() ? "[Reverting…]" : "[Confirm Revert]"}</strong>
                            </text>
                          </box>
                        </box>
                      </box>
                      <Show when={revertError()}>
                        {(err) => (
                          <text fg={THEME.error} wrapMode="word">
                            Revert failed: {stripTerminalControls(err())}
                          </text>
                        )}
                      </Show>
                    </box>
                  </Show>

                  {/* Scrollable diff hunks */}
                  <scrollbox
                    ref={(el) => {
                      diffScrollRef = el;
                    }}
                    flexGrow={1}
                    width="100%"
                    scrollY={true}
                    scrollX={true}
                  >
                    <Show
                      when={!file().binary}
                      fallback={
                        <box paddingX={2} paddingY={1}>
                          <text fg={THEME.textMuted}>
                            Binary file changed — inline diff preview unavailable.
                          </text>
                        </box>
                      }
                    >
                      <Show
                        when={file().hunks.length > 0}
                        fallback={
                          <box paddingX={2} paddingY={1}>
                            <text fg={THEME.textMuted}>
                              No text hunks available for this file.
                            </text>
                          </box>
                        }
                      >
                        <box flexDirection="column" width="100%" minWidth={0}>
                          <For each={file().hunks}>
                            {(hunk, hIdx) => {
                              const isActiveHunk = () => hIdx() === clampedHunkIndex();
                              const splitRows = createMemo(() =>
                                effectiveViewMode() === "split" ? buildSplitRows(hunk) : [],
                              );

                              return (
                                <box flexDirection="column" width="100%" minWidth={0}>
                                  {/* Hunk header */}
                                  <box
                                    flexDirection="row"
                                    justifyContent="space-between"
                                    width="100%"
                                    minWidth={0}
                                    backgroundColor={THEME.diffHunkBg}
                                    border={isActiveHunk() ? ["left"] : undefined}
                                    borderColor={isActiveHunk() ? THEME.borderFocus : undefined}
                                    paddingX={1}
                                    onMouseDown={() => setActiveHunkIndex(hIdx())}
                                  >
                                    <text fg={THEME.accent} wrapMode="none">
                                      <strong>{stripSingleLineControls(hunk.header)}</strong>
                                    </text>
                                    <text fg={THEME.textMuted} wrapMode="none">
                                      {isActiveHunk() ? `ACTIVE (${hIdx() + 1}/${hunkCount()})` : `#${hIdx() + 1}`}
                                    </text>
                                  </box>

                                  {/* Unified mode */}
                                  <Show when={effectiveViewMode() === "unified"}>
                                    <For each={hunk.lines}>
                                      {(line) => {
                                        const tint = classifySyntaxTint(line.text);
                                        return (
                                          <box
                                            flexDirection="row"
                                            width="100%"
                                            minWidth={0}
                                            backgroundColor={lineBackground(line.kind)}
                                            paddingX={1}
                                            gap={1}
                                          >
                                            <text fg={THEME.textMuted} flexShrink={0} wrapMode="none">
                                              {formatLineNumber(line.old_line)}
                                            </text>
                                            <text fg={THEME.textMuted} flexShrink={0} wrapMode="none">
                                              {formatLineNumber(line.new_line)}
                                            </text>
                                            <text
                                              fg={linePrefixColor(line.kind)}
                                              flexShrink={0}
                                              wrapMode="none"
                                            >
                                              {linePrefixChar(line.kind)}
                                            </text>
                                            <text
                                              fg={syntaxTintColor(tint, line.kind)}
                                              selectable={true}
                                              wrapMode="none"
                                              flexGrow={1}
                                              minWidth={0}
                                            >
                                              {renderSafeCode(line.text, showWhitespace())}
                                            </text>
                                          </box>
                                        );
                                      }}
                                    </For>
                                  </Show>

                                  {/* Split mode */}
                                  <Show when={effectiveViewMode() === "split"}>
                                    <For each={splitRows()}>
                                      {(row) => {
                                        const pairedWordDiff =
                                          row.left?.kind === "del" && row.right?.kind === "add"
                                            ? computeWordDiffSpans(
                                                renderSafeCode(row.left.text, showWhitespace()),
                                                renderSafeCode(row.right.text, showWhitespace()),
                                              )
                                            : null;

                                        return (
                                          <box flexDirection="row" width="100%" minWidth={0}>
                                            {/* Left (old) column */}
                                            <box
                                              flexDirection="row"
                                              flexBasis="50%"
                                              flexGrow={1}
                                              minWidth={0}
                                              backgroundColor={lineBackground(row.left?.kind ?? null)}
                                              border={["right"]}
                                              borderStyle="single"
                                              borderColor={THEME.border}
                                              paddingX={1}
                                              gap={1}
                                            >
                                              <text fg={THEME.textMuted} flexShrink={0} wrapMode="none">
                                                {formatLineNumber(row.left?.old_line ?? null)}
                                              </text>
                                              <Show
                                                when={row.left}
                                                fallback={<text fg={THEME.textMuted}> </text>}
                                              >
                                                {(leftLine) => (
                                                  <>
                                                    <text
                                                      fg={linePrefixColor(leftLine().kind)}
                                                      flexShrink={0}
                                                      wrapMode="none"
                                                    >
                                                      {linePrefixChar(leftLine().kind)}
                                                    </text>
                                                    <text
                                                      fg={syntaxTintColor(
                                                        classifySyntaxTint(leftLine().text),
                                                        leftLine().kind,
                                                      )}
                                                      selectable={true}
                                                      wrapMode="none"
                                                      flexGrow={1}
                                                      minWidth={0}
                                                    >
                                                      <Show
                                                        when={pairedWordDiff}
                                                        fallback={renderSafeCode(
                                                          leftLine().text,
                                                          showWhitespace(),
                                                        )}
                                                      >
                                                        {(wd) => (
                                                          <For each={wd().oldSpans}>
                                                            {(span) =>
                                                              span.changed ? (
                                                                <strong>{span.text}</strong>
                                                              ) : (
                                                                <span>{span.text}</span>
                                                              )
                                                            }
                                                          </For>
                                                        )}
                                                      </Show>
                                                    </text>
                                                  </>
                                                )}
                                              </Show>
                                            </box>

                                            {/* Right (new) column */}
                                            <box
                                              flexDirection="row"
                                              flexBasis="50%"
                                              flexGrow={1}
                                              minWidth={0}
                                              backgroundColor={lineBackground(row.right?.kind ?? null)}
                                              paddingX={1}
                                              gap={1}
                                            >
                                              <text fg={THEME.textMuted} flexShrink={0} wrapMode="none">
                                                {formatLineNumber(row.right?.new_line ?? null)}
                                              </text>
                                              <Show
                                                when={row.right}
                                                fallback={<text fg={THEME.textMuted}> </text>}
                                              >
                                                {(rightLine) => (
                                                  <>
                                                    <text
                                                      fg={linePrefixColor(rightLine().kind)}
                                                      flexShrink={0}
                                                      wrapMode="none"
                                                    >
                                                      {linePrefixChar(rightLine().kind)}
                                                    </text>
                                                    <text
                                                      fg={syntaxTintColor(
                                                        classifySyntaxTint(rightLine().text),
                                                        rightLine().kind,
                                                      )}
                                                      selectable={true}
                                                      wrapMode="none"
                                                      flexGrow={1}
                                                      minWidth={0}
                                                    >
                                                      <Show
                                                        when={pairedWordDiff}
                                                        fallback={renderSafeCode(
                                                          rightLine().text,
                                                          showWhitespace(),
                                                        )}
                                                      >
                                                        {(wd) => (
                                                          <For each={wd().newSpans}>
                                                            {(span) =>
                                                              span.changed ? (
                                                                <strong>{span.text}</strong>
                                                              ) : (
                                                                <span>{span.text}</span>
                                                              )
                                                            }
                                                          </For>
                                                        )}
                                                      </Show>
                                                    </text>
                                                  </>
                                                )}
                                              </Show>
                                            </box>
                                          </box>
                                        );
                                      }}
                                    </For>
                                  </Show>
                                </box>
                              );
                            }}
                          </For>
                        </box>
                      </Show>
                    </Show>
                  </scrollbox>
                </>
              );
            }}
          </Show>
        </box>
      </box>

      {/* Final Change Summary footer strip */}
      <box
        flexDirection="row"
        justifyContent="space-between"
        alignItems="center"
        width="100%"
        minWidth={0}
        backgroundColor={THEME.surface}
        border={["top"]}
        borderStyle="single"
        borderColor={THEME.border}
        paddingX={1}
        gap={1}
        flexShrink={0}
      >
        <box flexDirection="row" alignItems="center" gap={1} flexShrink={1} minWidth={0}>
          <text fg={THEME.text} wrapMode="none">
            Created: <span style={{ fg: THEME.success }}>{summary().created}</span> · Modified:{" "}
            <span style={{ fg: THEME.accent }}>{summary().modified}</span> · Removed:{" "}
            <span style={{ fg: THEME.error }}>{summary().removed}</span>
            <Show when={summary().untracked > 0}>
              {" "}
              · Untracked: <span style={{ fg: THEME.warning }}>{summary().untracked}</span>
            </Show>{" "}
            · Reviewed: {summary().reviewedCount}/{summary().totalFiles}
          </text>
          <box
            backgroundColor={allReviewed() ? THEME.badgeAgent : THEME.badgePerm}
            paddingX={1}
            flexShrink={0}
          >
            <text fg={allReviewed() ? THEME.success : THEME.warning} wrapMode="none">
              {allReviewed() ? "ALL REVIEWED" : "PENDING REVIEW"}
            </text>
          </box>
          <Show when={props.verificationStatus}>
            {(status) => (
              <box
                backgroundColor={
                  status() === "verified" ? THEME.badgeAgent : THEME.surfaceAlt
                }
                paddingX={1}
                flexShrink={0}
              >
                <text
                  fg={status() === "verified" ? THEME.success : THEME.textMuted}
                  wrapMode="none"
                >
                  {status() === "verified"
                    ? "VERIFIED"
                    : status() === "agent_finished"
                      ? "AGENT FINISHED"
                      : "UNVERIFIED"}
                </text>
              </box>
            )}
          </Show>
        </box>

        <Show when={!isCompact()}>
          <text fg={THEME.textMuted} wrapMode="none">
            ↑/↓ file · n/p hunk · v split · w ws · c/C copy · m review · x revert · r refresh · Esc back
          </text>
        </Show>
      </box>
    </box>
  );
};
