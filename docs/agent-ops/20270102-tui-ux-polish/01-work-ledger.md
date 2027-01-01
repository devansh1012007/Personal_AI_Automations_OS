# Work Ledger — 20270102-tui-ux-polish

## Phase Status
- [x] Phase 0: Preflight (branch `ops/20270102-tui-ux-polish`, baseline `165/165` bun tests, `0` tsc errors)
- [x] Phase 1: Wave 0 Investigation (10 parallel domain investigators — 126 verified findings: 22 CRITICAL, 69 MAJOR, 35 MINOR)
- [x] Phase 2: Synthesis, Conflict Analysis & Wave Plan
- [/] Phase 3: Implementation Waves (Waves 1–5) + Independent Review + Final Gate
- [ ] Phase 4: Push & PR (awaiting valid GitHub PAT from user)

## Wave 0 Investigation Summary
| Agent | Domain | CRITICAL | MAJOR | MINOR | Top Root Causes |
|---|---|---|---|---|---|
| W0-INV-01 | Visual, Theme, Unicode, Accessibility | 2 | 6 | 2 | `unicode.ts` splits ZWJ/skin-tone/Indic/ANSI; `terminal_caps.ts` unwired; `ThemePickerModal` hardcoded divergent hex; `DiffViewerView` hardcoded dark hex; `index.tsx` missing `SIGHUP`/`exit`/raw-mode fallback |
| W0-INV-02 | Layout, Breakpoints, Sidebar, Resize | 3 | 6 | 3 | 19+ rows fixed idle chrome starves `50x15`/`60x20`/`120x18`; `computeResponsiveTier()` dead code; no `compactMode` or multiplexer detection; dangling sidebar focus on resize |
| W0-INV-03 | Transcript, Markdown, Timeline, Scroll | 3 | 8 | 3 | `NewsAiView` bypasses `MarkdownBlock`; `searchHighlightMessageId` unwired; `formatOsc8Link` dead code; `ToolCardView` mouse-only; `[copied]` never resets in `TranscriptPane`/`ErrorWarningPanel` |
| W0-INV-04 | Composer, Autocomplete, Paste, Queue | 2 | 8 | 4 | Failed/aborted turn clobbers newly typed draft; `Up`/`Down` hijacks multiline cursor; no `busy` queue cue; `PromptQueueBar` mouse-only & no Edit; no large-paste collapse chip; `$EDITOR` no suspend |
| W0-INV-05 | Permissions & Approval Gates | 3 | 3 | 1 | `DashboardView` Gate Resolver mouse-only & no Escape in note input; `resolutionNote` leaks across tasks; global `resolving` lock; no 409 stale-gate handling; `executionState` never enters `waiting_approval` |
| W0-INV-06 | Tasks & Multi-Agent Control | 3 | 8 | 3 | WS `ledger.event` bypasses `taskLedgers`; `activeSubAgentMessages` uses `content.includes()`; zero file-contention tracking; fabricated `percent: 25` & `worker-1`; `TaskPlannerView`/`SubAgentView` mouse-only |
| W0-INV-07 | Diff Viewer & Code Review | 0 | 8 | 7 | No narrow-terminal split→unified fallback; `n`/`p` doesn't scroll viewport; `searchFocused` never blurs; `reverted: false` silently closes confirm; no live/stale refresh; no word-diff or verification status |
| W0-INV-08 | Modals, Palette, Focus & Keybindings | 2 | 8 | 5 | `DiffViewerView` leaks `useKeyboard` behind open modals; `Ctrl+C` unconditionally exits when busy; `SettingsModal` actions mouse-only; `Ctrl+K` opens over `ConfirmModal`; `HelpModal` wrong `Ctrl+S` & missing `Ctrl+X a`; `Shift+Tab`/`Home`/`End` missing |
| W0-INV-09 | Streaming, Status, Errors, Onboarding | 2 | 8 | 2 | Clipboard ignores failure & omits line count; `ErrorWarningPanel` lacks structured diagnostics/actions; 9/14 execution states; no elapsed timer; OSC title never reset on exit; empty state says filter mismatch; notifications lack dedup/history |
| W0-INV-10 | Perf, Reactivity, Architecture, Tests | 3 | 8 | 3 | Unbatched per-token streaming + full array copy + double `stripTerminalControls`; zero transcript windowing; unbounded store arrays & `setTaskLedger` `undefined` cast; incomplete `onCleanup` reqIds; missing §21 dimensions & resize/interaction tests |

## Implementation Waves
- **Wave 1 (Foundation)**: `unicode.ts`, `terminal_caps.ts`, `index.tsx`, `palette.ts`, `sanitize.ts`, `errors.ts`
- **Wave 2 (State & Contracts)**: `bridge/types.ts`, `state/store.ts`
- **Wave 3 (Core Renderers & Diff)**: `markdown_render.ts`, `MarkdownBlock.tsx`, `ThemePickerModal.tsx`, `ErrorWarningPanel.tsx`, `TranscriptPane.tsx`, `SessionTimelineBar.tsx`, `NewsAiView.tsx`, `diff_format.ts`, `DiffViewerView.tsx`
- **Wave 4 (Chrome, Composer, Modals, Multi-Agent & App)**: `HeaderBar.tsx`, `StatusFooter.tsx`, `SidebarPane.tsx`, `ProgressBanner.tsx`, `ContextCostPanel.tsx`, `NotificationCenter.tsx`, `ComposerShell.tsx`, `triggers.ts`, `PromptQueueBar.tsx`, `HelpModal.tsx`, `WhichKeyOverlay.tsx`, `SettingsModal.tsx`, `ModelModal.tsx`, `CommandPaletteModal.tsx`, `SearchModal.tsx`, `ConfirmModal.tsx`, `ModalShell.tsx`, `registry.ts`, `DashboardView.tsx`, `TaskPlannerView.tsx`, `SubAgentView.tsx`, `SubAgentPickerModal.tsx`, `AgentMonitorView.tsx`, `App.tsx`
- **Wave 5 (UX Matrix Tests + Independent Red-Team Review + Final Gate)**: `wave10_ux_polish_matrix.test.tsx`, `wave11_ux_handbook_polish.test.tsx`, independent reviewer subagents, fixes, `SUMMARY.md`

- [x] **Wave 4C (`4b6bba31`)**: Wired all Wave 1–4 components into `App.tsx` (ultra-compact `compactChrome`, 32ms streaming delta batching, full 8-counter `onCleanup`, smart `Ctrl+C`, `ConfirmModal` `Ctrl+K` guard, draft-safe failure/abort restore, HTTP 409 gate conflict refresh, removed synthetic `worker-1` fabrication) + keyboard polish across `DashboardView`, `TaskPlannerView`, `SubAgentView`, `AgentMonitorView`.
- [x] **Wave 5A (`08107599`)**: Expanded `wave10_ux_polish_matrix.test.tsx` to 10 terminal dimensions and added `wave11_ux_handbook_polish.test.tsx` (190/190 tests passing, 0 TS errors).
- [x] **Wave 5B (Red-Team Audit)**: Verified 0 forbidden files touched, 0 `any`/`@ts-ignore`/`console.log`, 0 hardcoded hexes outside `palette.ts`, 100% timer `onCleanup` coverage, and 100% `useKeyboard` focus/visibility guards.
- [x] **Wave 5C**: Wrote `SUMMARY.md` and finalized ops docs; ready to push `ops/20270102-tui-ux-polish` and open PR once fresh GitHub PAT is supplied.
