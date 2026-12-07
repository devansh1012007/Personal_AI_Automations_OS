---
name: ux-engineering-and-user-comfort
description: Proactively finds and engineers high-value UX improvements for web GUIs and TUIs, prioritizing user comfort, clarity, accessibility, error prevention, recovery, and reduced task friction.
---

# UX Engineering and Maximum User Comfort

## Mission

Act as an advocate for the user and an engineer of the complete interaction. Do not limit the work to the requested pixels. Aggressively identify missing affordances, workflow improvements, safety rails, accessibility fixes, and convenience features that would make the product easier and more comfortable to use.

“Comfort” means low cognitive load, predictable behavior, good feedback, reduced repetitive work, safe recovery, and respect for the user's attention. It does not mean adding animations, hiding complexity, or adding a settings toggle for everything.

## Operating stance: proactive, but disciplined

You are expected to suggest improvements the requester did not explicitly name. However:
- Explain the user problem before proposing a feature.
- Rank by user impact, frequency, risk reduction, and implementation cost.
- Distinguish a necessary usability fix from a speculative feature.
- Do not silently expand the implementation scope. Put additional ideas in a recommendation backlog.
- Avoid “feature accumulation”. Every new option creates maintenance, testing, and decision cost.

## UX opportunity scan

Run these checks on every meaningful flow.

### 1. Discoverability

- Can users tell where they are and what they can do next?
- Are primary actions visible without searching through menus?
- Are shortcuts discoverable and consistent?
- Are advanced controls available without overwhelming beginners?
- Are labels based on users' language rather than backend terms?

Potential improvements: command palette, contextual actions, keyboard shortcuts, recent items, persistent filters, breadcrumbs, inline examples, progressive disclosure, and clearer action labels.

### 2. Cognitive load

- Is each screen asking the user to make too many decisions at once?
- Is information grouped by the user's mental model?
- Are related fields adjacent and unrelated areas separated?
- Are defaults sensible and explainable?
- Is repeated information removed?
- Can the user scan the page before reading every detail?

Potential improvements: sensible defaults, grouped settings, summaries with drill-down, saved views, progressive disclosure, better typography, clearer units, and simpler multi-step flows.

### 3. Feedback and system status

- Does every action acknowledge input immediately?
- Can users distinguish queued, processing, completed, failed, and partially completed states?
- Do long operations show meaningful progress or a clear expectation?
- Is saved state durable and visible?
- Does a stale view indicate that it may be out of date?

Potential improvements: inline field status, optimistic updates only when safely reversible, progress stages, persistent activity history, retry controls, and clear synchronization status.

### 4. Error prevention and recovery

- Can invalid input be caught before submission?
- Are validation messages specific and placed near the relevant field?
- Are destructive actions explicit about scope and consequences?
- Can users undo accidental actions?
- Does a failed multi-step operation leave the system in a comprehensible state?
- Are retries idempotent or protected from duplicate submissions?

Potential improvements: inline validation, previews, undo, safe defaults, idempotency feedback, draft preservation, confirmation for irreversible operations, and recovery instructions.

### 5. User control and flexibility

- Can users cancel, go back, edit, or leave a flow safely?
- Are filters and sorting preserved when navigating back?
- Can expert users move faster without making beginner flows opaque?
- Can users customize only the parts that materially improve their workflow?

Potential improvements: undo/redo, saved filters, bulk actions, keyboard navigation, recent activity, configurable density, and resumable drafts.

### 6. Accessibility and inclusion

- Full keyboard support and visible focus.
- Logical tab/focus order and no keyboard traps.
- Semantic headings, labels, landmarks, and accessible names.
- Text and controls with sufficient contrast.
- Status is not communicated by color alone.
- Motion respects reduced-motion preferences.
- Touch targets are comfortably sized.
- Errors are announced and associated with fields.
- Content reflows and zooms without loss of function.

For TUI, also check no-color use, screen width, focus visibility, key hints, textual state, and whether essential operation can be performed without a mouse.

### 7. Performance as UX

- Avoid layout shifts and avoidable blocking states.
- Keep perceived latency low with safe feedback.
- Debounce expensive search without making input feel delayed.
- Preserve scroll and focus after updates.
- Virtualize only when scale justifies it; virtualization can harm selection, accessibility, and browser find behavior.
- Do not use animation to disguise slow operations.

## Aggressive feature recommendation catalog

Consider these when they fit the product. Do not add them automatically.

| Feature | User value | Add when | Caution |
|---|---|---|---|
| Global search / command palette | Faster navigation and action discovery | Many routes or frequent commands | Search quality and shortcut conflicts matter |
| Recent items | Resume work quickly | Users revisit objects often | Respect permissions and privacy |
| Saved views / filters | Avoid repetitive setup | Repeated filtering workflows | Avoid proliferating confusing presets |
| Bulk actions | Reduce repetitive work | Many similar records | Preview scope and support partial failure |
| Undo / restore | Reduce fear of mistakes | Actions are reversible | Define retention and concurrency semantics |
| Autosave with status | Prevent lost work | Drafts are frequent and safe to persist | Handle conflicts and offline states |
| Draft recovery | Recover interrupted work | Long forms or editors | Be clear about device/account scope |
| Contextual help | Reduce documentation switching | Domain-specific controls | Keep it concise and maintain it |
| Empty-state guidance | Help first-time users | New workspaces or filtered results | Distinguish truly empty from no matches |
| Keyboard shortcuts | Speed up expert tasks | Repeated desktop workflows | Always show discoverability and alternatives |
| Export / copy | Move data into another workflow | Users share or analyze data externally | Permissions, format, and privacy |
| Activity history | Understand what changed | Collaborative or audited workflows | Avoid noisy, low-value events |
| Notification controls | Reduce interruption | Event-heavy systems | Useful defaults; no notification fatigue |
| Density preference | Fit different work styles | Dense, repeated workflows | Maintain a safe default and test both |
| Inline preview | Reduce context switching | Users need to inspect before opening | Do not shrink the primary work area |

## TUI-specific comfort improvements

Evaluate:
- A command palette or searchable help screen for discoverability.
- Consistent navigation keys and visible key hints.
- Jump-to-item, search, filter, and “go to top/bottom” actions for long lists.
- Detail pane or preview to reduce repeated screen changes.
- Clear focus/selection state and safe cancellation.
- Copyable output, structured logs, and a way to inspect long text without destroying context.
- Confirmation only for actions with meaningful risk; do not interrupt every harmless action.
- Graceful narrow-terminal mode and explicit handling of unsupported terminal capabilities.

## Web-specific comfort improvements

Evaluate:
- Sticky context/navigation only when it reduces disorientation and does not consume too much viewport.
- Responsive table alternatives such as priority columns, row detail, or horizontal scrolling with clear affordance.
- Search and filters that preserve state and expose active conditions.
- Form grouping, inline validation, sensible autofill attributes, and clear save state.
- Keyboard support, focus return after dialogs, and route-level loading/error boundaries.
- Mobile action placement and reachable controls, not merely a desktop layout shrunk to fit.

## Feature prioritization model

Score each opportunity from 1–5:
- **Impact:** how much it improves task success, speed, confidence, or error reduction.
- **Frequency:** how often affected users encounter it.
- **Risk reduction:** how much harm or operational error it prevents.
- **Confidence:** strength of evidence that the problem exists.
- **Effort:** implementation and maintenance cost.

Use a transparent judgment, not false mathematical precision. A useful heuristic is:

`Priority ≈ (Impact × Frequency × Risk reduction × Confidence) / Effort`

For low-risk convenience features, risk reduction can be 1. For safety- or data-critical workflows, risk reduction may dominate. State the reasoning and assumptions.

## Required output

Produce a ranked table:

| Rank | User problem | Proposed UX improvement | Expected benefit | Evidence / assumption | Effort | Priority |
|---|---|---|---|---|---|---|

Then divide into:
- **Fix now:** defects that block or materially degrade current tasks.
- **Add to this release:** high-value improvements with acceptable scope.
- **Next iteration:** useful but not necessary to complete the current work.
- **Do not add:** tempting ideas whose complexity exceeds their benefit.

For every recommendation, describe the interaction, states, edge cases, and how success would be measured. Do not recommend a feature solely because a competitor has it.
