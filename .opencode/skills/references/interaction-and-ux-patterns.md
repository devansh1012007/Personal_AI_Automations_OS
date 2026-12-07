# Interaction and UX Patterns

A shared reference for web and TUI behavior. Reuse the principle, then implement it according to the platform.

## 1. State model for interactive controls

For every interactive component, consider:

- Idle/default.
- Hover (web pointer only; never the only discoverability mechanism).
- Focused.
- Active/pressed.
- Selected.
- Disabled, including why it is unavailable where appropriate.
- Loading/pending.
- Success/complete.
- Error/invalid.

Not every component needs every state. The point is to design the relevant states deliberately rather than implement only the screenshot state.

## 2. Feedback patterns

| Situation | Good feedback | Avoid |
|---|---|---|
| Short successful action | Inline state update or restrained toast | Large blocking modal |
| Long task | Progress stage, current status, cancel where safe | Spinner with no context |
| Form validation | Message adjacent to field, preserved values | Generic “Something went wrong” at page top only |
| Background task | Persistent activity/status area | Toast that disappears before completion |
| Save/autosave | Saving / Saved / Failed indicator | Silent save with no confidence signal |
| Partial failure | Identify successful and failed items, retry failures | Claiming the whole operation failed or succeeded |
| No search results | Explain query/scope and offer clear filters | Empty blank area |

## 3. Forms

- Use persistent labels; placeholders are examples or hints, not replacements for labels.
- Group fields by purpose and sequence.
- Put validation near the field and summarize errors when the form is long.
- Validate at an appropriate time; avoid noisy errors before the user has meaningfully interacted.
- Preserve user input after server failure.
- State units, accepted formats, limits, and consequences.
- Use appropriate autocomplete/input types where the platform supports them.
- Disable duplicate submission while pending and communicate the pending state.
- For long forms, consider sections, save/resume, and unsaved-change protection.

## 4. Destructive actions

Use risk-based protection:
- Low-impact, reversible: perform and offer undo.
- Meaningful but recoverable: clarify target and offer undo/restore.
- High-impact or irreversible: explicit confirmation with precise target and consequence; require deliberate confirmation.

Do not put a confirmation dialog on every action. Excess prompts train users to click through them.

## 5. Search and filters

- Make search scope clear.
- Use a useful empty state for zero results.
- Show active filters and provide an efficient way to remove them.
- Preserve filters when returning from detail views if that matches the workflow.
- Debounce expensive requests without making the control feel sluggish.
- Distinguish “no records exist” from “no records match this filter”.
- Ensure permissions are applied before rendering or exporting results.

## 6. Tables and lists

- Choose columns based on decisions users actually make.
- Keep primary identifiers visible.
- Use stable sort behavior and show the active sort.
- Align numeric values consistently and show units.
- Provide row-level actions in a predictable place.
- Make bulk selection scope clear, especially across pages.
- Define behavior for stale data, concurrent edits, and partial bulk failure.
- Use a list/detail flow on narrow screens rather than crushing all columns.

## 7. Dialogs, drawers, and menus

- Dialogs should have a clear title, purpose, primary action, and safe cancel path.
- Return focus to the invoking control when a dialog closes.
- Prevent focus from escaping a modal dialog while it is open.
- Use drawers when retaining the underlying page context is valuable.
- Menus should support keyboard navigation and clear focus.
- Do not hide essential workflow instructions in hover-only tooltips.

## 8. Empty states

Differentiate:
- First-run empty state: show the first useful action and what will happen.
- Filtered empty state: show active scope and how to clear it.
- Permission empty state: explain that access is unavailable without exposing restricted data.
- Failure empty state: explain the failure and recovery action.

Avoid decorative illustrations that take more space than the useful next step.

## 9. Accessibility basics

- Semantic structure and correct control types.
- Keyboard access and visible focus.
- Labels and accessible names for controls.
- Error association and status announcement.
- Contrast and non-color state communication.
- Zoom/reflow support.
- Reduced motion.
- Clear language and predictable navigation.

For web, verify with keyboard, accessibility tooling, and screen-reader spot checks where available. For TUI, test no-color mode, focus cues, key documentation, and text output.

## 10. TUI interaction mapping

| Web concept | TUI equivalent (not a literal translation) |
|---|---|
| Hover | Focused/selected item or explicit help |
| Click | Key activation, command, or mouse action where supported |
| Modal | Dialog/prompt/screen overlay with explicit focus and Escape rules |
| Sidebar | Persistent pane or nested navigation |
| Tooltip | Contextual help line, `?` help, or detail view |
| Responsive breakpoint | Terminal rows/columns and pane-collapse policy |
| Toast | Status line, event log, or durable activity state |

## 11. Measure success

Choose measures that match the problem:
- Task completion rate.
- Time on task.
- Error and retry rate.
- Abandonment rate.
- Support requests or repeated confusion.
- Frequency of use for proposed shortcuts/features.
- Accessibility issues found and resolved.
- Performance/perceived latency.

Do not claim a UX improvement based solely on visual preference. State what should improve and how it can be measured.
