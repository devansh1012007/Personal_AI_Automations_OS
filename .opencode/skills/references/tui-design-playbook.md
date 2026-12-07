# TUI Design Playbook

Terminal user interfaces are not web pages rendered in text. They are spatial, keyboard-first applications constrained by terminal cells, capability differences, and the user's existing command-line workflow.

## 1. Establish the interaction model

Choose the dominant model:
- **Command-driven:** user enters or selects commands; best for operations and expert workflows.
- **Menu/list-driven:** user browses and selects items; best for discovery and structured navigation.
- **Workspace-driven:** persistent panes show a main object plus context; best for monitoring, editing, and inspection.
- **Wizard-driven:** sequential steps with dependencies; best for setup or complex operations that must be validated in order.

Do not combine all four without a clear reason. A command palette can supplement a workspace; it should not make every operation a separate screen.

## 2. Stable screen anatomy

A useful default structure:

```text
┌ App / workspace / current location ──────────────────────┐
│ Breadcrumb or scope • connection / environment status   │
├──────────────────────────────────────────────────────────┤
│ Page title                                  Main action  │
│ One-line explanation / current scope                      │
├──────────────────────────────────────────────────────────┤
│ Search / filter / view controls                            │
├───────────────────────────────┬──────────────────────────┤
│ Main list / table / editor    │ Selected item details   │
│                               │ or contextual help      │
│                               │                          │
├───────────────────────────────┴──────────────────────────┤
│ Status: Ready • 18 results • Connected                    │
│ ↑↓ Navigate  Enter Open  / Search  ? Help  Esc Back       │
└──────────────────────────────────────────────────────────┘
```

This is a starting frame, not a mandatory box layout. Use fewer regions for simple tasks. Give the main work area the most cells.

## 3. Focus and selection

The current focus must be unmistakable. Combine at least two signals where possible:
- Reverse video or a clear background treatment.
- Pointer/marker such as `›`.
- Explicit selected/focused label.
- Contextual key hints that change with focus.

Do not rely on color alone. Distinguish:
- Focus: where keyboard input goes.
- Selection: which item is chosen or marked.
- Activation: the action currently being executed.

These are not necessarily the same state.

## 4. Key-binding design

- Use conventional navigation where practical: arrows or `j`/`k` for list movement; Enter to open/confirm; Esc to back/cancel; `/` for search when it does not conflict with the terminal environment.
- Provide `?` or a documented help command for shortcuts.
- Show the most relevant shortcuts in a footer or contextual hint line.
- Keep global shortcuts few and predictable.
- Do not steal Ctrl-C from the user's expectation of interruption unless the application has a compelling, clearly communicated reason.
- Make destructive operations explicit and require a deliberate path.
- Ensure shortcuts work when focus is in text inputs, or clearly scope them.

Do not treat the above as universal law. Respect the host application's conventions and avoid conflicts.

## 5. Pane and layout patterns

### A. List + detail

Best for reviewing records, jobs, files, tasks, and events.

```text
┌ Items (12) ──────────────────────┬ Details ─────────────┐
│ › Job 1042  Running              │ Job 1042             │
│   Job 1041  Failed               │ Status: Running     │
│   Job 1040  Complete             │ Started: 10:42      │
│   Job 1039  Complete             │ Owner: team-a       │
│                                  │ Logs / actions       │
└──────────────────────────────────┴─────────────────────┘
```

At narrow widths, switch to one pane with a clear open/back flow instead of crushing both panes.

### B. Command/workbench

Best for a tool with a primary operation and recent output.

```text
Command: deploy service-api --environment staging

Validation  ✓
Build       ✓
Upload      ...
Health      pending

Output / logs
...

[q] Cancel   [r] Retry failed step   [?] Help
```

Show actual stages and explain what can safely be retried.

### C. Wizard

Best for ordered setup where later steps depend on earlier choices.

```text
Configure connection                         Step 2 of 4

Endpoint   _________________________________
Credential _________________________________

Why this is needed: ...

[b] Back  [Enter] Validate and continue  [Esc] Exit
```

Preserve entered values on validation failure. Allow safe exit and clear resumption behavior.

### D. Log/stream viewer

Best for operational output.

- Distinguish timestamps, severity, source, and message.
- Preserve a readable column strategy at narrow widths.
- Allow pause/resume, follow-tail, search, and copy/export where useful.
- Avoid color-only severity.
- Make clear whether the view is live, paused, or historical.

## 6. Color and terminal capabilities

Assume capabilities vary. Provide:
- A no-color mode.
- Readable output on dark and light terminal backgrounds where feasible.
- A limited-color fallback.
- Textual status names and symbols in addition to colors.
- Contrast between focus, selection, warnings, and ordinary text.

Do not assume Unicode box drawing, emoji width, or true-color support without detection and fallback. Avoid making status meaning depend on a subtle shade.

## 7. Spacing and visual hierarchy in cell grids

- Reserve rows for context and help only when they add value.
- Use blank lines and section spacing to group content.
- Align columns where comparison matters.
- Truncate with an explicit ellipsis and offer a way to inspect full text.
- Wrap prose at word boundaries and preserve meaningful indentation.
- Avoid excessive frames and double borders around every component.
- Keep the current context visible when navigating nested screens.

## 8. Responsive terminal behavior

Define breakpoints in columns/rows, not CSS pixels. Test:
- Minimum supported dimensions.
- A common laptop terminal size.
- A wide terminal.
- Resize while a list, form, dialog, or stream is active.

When space is insufficient:
1. Remove optional decoration.
2. Collapse secondary context/help into an on-demand view.
3. Move from split pane to a single-pane navigation model.
4. Shorten labels only when meaning stays clear.
5. Never hide the current state, active operation, or critical action.

If the terminal is below the minimum supported size, show a clear message and a useful recovery hint rather than rendering a broken screen.

## 9. Forms and validation

- Label fields clearly; do not rely on placeholder text as the label.
- Show expected format and constraints before submission where useful.
- Associate field errors with the field and summarize overall failure.
- Preserve valid input after errors.
- Make secret input visibility and storage behavior clear.
- Indicate whether Enter submits the form or inserts a newline.

## 10. Risk and recovery

- Confirm irreversible or high-impact actions with the exact target and consequence.
- Support cancel for long-running operations.
- Make retries safe or explain when repeating an action may duplicate work.
- Distinguish failed, partially completed, cancelled, and timed-out operations.
- Show the command or operation that was executed when it helps users diagnose outcomes.

## 11. TUI acceptance checklist

- Core tasks work without a mouse.
- Focus and selection are visibly distinct.
- Key hints are discoverable and accurate.
- No-color mode preserves meaning.
- Layout survives narrow and wide terminal dimensions.
- Resize does not lose state or corrupt the view.
- Long text and columns have a deliberate overflow strategy.
- Errors and partial results are understandable.
- Cancel and exit behavior are predictable.
- Terminal state is restored on exit and interruption where supported.
