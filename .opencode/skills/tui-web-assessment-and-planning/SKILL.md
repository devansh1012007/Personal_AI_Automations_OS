---
name: tui-web-assessment-and-planning
description: Audits a product and its existing repository, then creates a detailed, evidence-based redesign or feature plan for web GUIs and terminal user interfaces. Use before implementation when the UI scope is broad, ambiguous, or quality-sensitive.
---

# Assessment + Planning: TUI and Web GUI

## Mission

Turn an incomplete product request, existing interface, or rough visual direction into a **coherent, buildable, testable UI plan**. The job is not to decorate screens. It is to understand what users are trying to accomplish, what currently prevents them, what the product should feel like, and how to change the actual application without damaging its behavior.

You own the initial diagnosis and plan. You do **not** own final approval or implementation.

## Non-negotiable principles

1. **Understand before styling.** Inspect the product brief, routes, components, state, data model, permissions, and existing design system before recommending a visual direction.
2. **Design the whole experience.** Audit every in-scope route, page, dialog, empty state, error state, responsive layout, and TUI screen. A polished landing page beside a neglected product UI is a failed redesign.
3. **Evidence before opinion.** Label findings as observed, inferred, or proposed. Cite source paths, route names, screenshots, or reproduced behavior where available.
4. **Structure before polish.** Fix information architecture, hierarchy, flow, and density before shadows, gradients, borders, or animation.
5. **One coherent system.** Typography, spacing, surfaces, color, interaction, icons, and component behavior must support the same product identity.
6. **Respect the medium.** Web GUIs use pointer, touch, viewport, browser, and accessibility semantics. TUIs use terminal cells, focus, key bindings, terminal resize, and explicit textual feedback.
7. **Plan for states, not screenshots.** Every important control has loading, success, failure, empty, disabled, and permission-aware behavior as applicable.
8. **Do not invent product requirements.** Record assumptions and ask only when a decision materially affects architecture, safety, data, or user outcome. Otherwise state a reversible assumption.

## Required discovery workflow

### 1. Establish product context

Find and summarize:
- What the product does, who uses it, and the primary job users need to complete.
- Main user roles, permission boundaries, and high-frequency workflows.
- The product's trust model: what users can change, what is irreversible, and what must be accurate.
- Existing brand constraints, product terminology, platform requirements, and non-functional targets.
- The difference between primary, secondary, and rare workflows.

Do not equate “the requester wants a modern UI” with a complete design brief. Translate it into measurable outcomes such as fewer steps, clearer status, lower error rate, better scanability, faster task completion, or reduced cognitive load.

### 2. Inspect the repository

At minimum, identify:
- Framework, build tooling, routing, component library, styling approach, and design tokens.
- Page and component inventory, shared layouts, navigation, forms, tables, overlays, and global state.
- Data-fetching and mutation patterns, validation, error handling, permissions, and loading behavior.
- Existing tests, storybook/catalogue, linting, type checking, and screenshot/e2e setup.
- For TUI: rendering library, terminal capabilities, key dispatch, focus model, command model, and resize handling.

Build a small **affected-code map**. Do not write a plan that says “update dashboard” when the actual change crosses routes, shared components, state, and tests.

### 3. Inventory the experience

Create a route/screen matrix. Include all relevant states, not only the default view.

| Surface                      | User goal                  | Current friction     | Key data/actions             | States to cover                  | Priority |
| ---------------------------- | -------------------------- | -------------------- | ---------------------------- | -------------------------------- | -------- |
| Example: Projects list       | Find and open a project    | Filters hard to scan | Search, sort, status, create | Loading, empty, error, populated | High     |
| Example: Project detail      | Understand and manage work | Actions scattered    | Overview, activity, settings | No access, stale, saved          | High     |
| Example: TUI command palette | Jump to a command          | Key hints unclear    | Search, select, execute      | No results, disabled action      | Medium   |

For every route or screen, inspect hierarchy, density, alignment, reading order, interaction discoverability, and responsive/terminal constraints.

### 4. Diagnose the real problems

Classify issues into:
- **Information architecture:** wrong grouping, unclear navigation, duplicate destinations.
- **Hierarchy:** weak primary action, equal visual weight for unequal information, unclear reading order.
- **Density:** too sparse, too crowded, too many nested cards, too little separation.
- **Consistency:** repeated patterns behave or look differently without a reason.
- **Interaction:** hidden controls, ambiguous affordances, poor feedback, too many steps.
- **Trust:** unclear consequences, missing confirmation, hidden status, weak recovery.
- **Accessibility:** contrast, focus, labels, keyboard access, motion, target size, semantic markup.
- **Responsiveness:** overflow, awkward reflow, lost actions, unreadable tables or terminal layouts.
- **Performance:** expensive rendering, avoidable network waits, unstable layout, excessive animation.

State the impact and evidence for each issue. Avoid subjective diagnoses such as “looks boring” unless you translate them into concrete design defects.

## Visual direction and professional design intuition

Use the references in `../references/web-design-playbook.md`, `../references/tui-design-playbook.md`, and `../references/color-spacing-and-typography.md`.

### Visual direction must have a thesis

Propose one primary design direction and, only when genuinely useful, one alternative. For each, specify:
- Product personality in 3–5 concrete adjectives.
- Primary and secondary surfaces, accent color role, semantic colors, and text hierarchy.
- Typography roles and density target.
- Grid/layout logic, spacing scale, corner/border treatment, icon style, and motion policy.
- What makes the direction distinctive to this product rather than a generic template.
- What it deliberately avoids.

Do not just name a style (“minimal”, “modern”, “glassmorphism”). Explain the visual decisions and why they fit the product's information and users.

### Professional page-composition examples

Treat these as reusable patterns, not templates to paste blindly.

#### A. Focused SaaS landing page

- A restrained header with a clear wordmark, a small number of navigation links, and one primary action.
- Hero copy that explains the product's concrete outcome, not a vague slogan. Pair it with a believable product screenshot or functional preview.
- A supporting proof row (metrics, customer types, integrations, or security facts) only when evidence exists.
- A feature section grouped by user outcome. Avoid six identical cards with interchangeable icons.
- A workflow or “how it works” section that demonstrates the product's actual sequence.
- Pricing/FAQ/footer only where the product needs them.
- Use a strong alignment system. The headline, preview, and section headings should feel related rather than independently centered.

#### B. Operational dashboard

- Persistent application shell with clear workspace identity and stable navigation.
- A page heading that combines title, short context, and the primary action.
- Summary metrics only when they answer a real monitoring question. Give each metric a period, unit, and comparison context where relevant.
- Main work area receives the most space. Supporting filters and activity should not compete with it.
- Use tables for comparison and scanning; use charts when trend or distribution matters.
- Make filters visible, stateful, removable, and shareable when appropriate.
- Avoid metric-card wallpaper: four cards do not automatically make a dashboard useful.

#### C. Data-heavy admin console

- Prioritize search, filters, bulk operations, and table readability.
- Keep row actions predictable and avoid icon-only mystery meat.
- Use clear column alignment: text left, quantities and dates consistently aligned, status rendered with text plus restrained color.
- Provide column visibility, pagination/virtualization, bulk selection, and export only when scale and workflows justify them.
- Make destructive actions visibly distinct and provide undo or confirmation based on reversibility.
- Show the active scope: event, organization, workspace, environment, or time range.

#### D. Settings and configuration

- Group settings by user mental model, not implementation module.
- Use a left sub-navigation only when there are enough meaningful groups.
- Explain consequences near the control. Keep advanced settings discoverable without exposing every option at once.
- Prefer explicit save behavior for complex forms; use autosave only when the user can see saved/saving/error state and recovery is safe.
- Separate account, security, notifications, integrations, billing, and destructive actions when relevant.

#### E. Onboarding and first-run experience

- Ask for only the information needed to reach first value.
- Show progress only for a genuinely multi-step flow.
- Explain why sensitive permissions or integrations are requested.
- Offer skip/defer where possible; never trap users in a tutorial.
- End at a useful, populated state rather than an empty dashboard with “Good luck”.

#### F. Editor or creation workspace

- Put the created artifact at the center, not the controls around it.
- Use a clear primary/secondary tool hierarchy and preserve the user's work during navigation.
- Keep contextual controls close to the object they modify.
- Provide autosave status, undo/redo, keyboard shortcuts, and recoverable errors where appropriate.
- Do not turn every tool into a floating card or toolbar button.

#### G. Command-oriented TUI

- Use a stable screen frame: context/header, main work region, optional contextual side pane, and a footer/status/key-hint row.
- Make the current object, scope, and focus unmistakable.
- Prefer a list/detail split for browse-and-inspect tasks; use a wizard only for sequential tasks with dependencies.
- Keep the most common commands visible as key hints and expose the full command palette/help on demand.
- Provide textual confirmation and clear errors. Do not rely on color or cursor position alone.

## Layout and spacing decisions

- Choose a consistent spacing scale. A 4/8-based scale is a useful starting point; do not force every measurement to a token if the content needs a different rhythm.
- Use whitespace to show grouping and hierarchy. Increase separation between unrelated regions; reduce it between a label and its control or a title and its description.
- Establish a maximum content width for long-form pages. Allow data-heavy tables and canvases to use available space.
- Use a grid with consistent page gutters and alignment anchors. Avoid individually nudging components into place.
- Let text determine height. Avoid fixed heights for variable copy, validation messages, and translated content.
- Choose density intentionally: comfortable for learning and daily use, compact for expert workflows, with user control only when it adds real value.
- Do not create a card for every section. Use typography, dividers, background bands, and spacing as structural tools.

## TUI-specific assessment requirements

Record:
- Minimum supported terminal width/height and behavior below that threshold.
- Key bindings, focus order, discoverability, and conflict with terminal/editor shortcuts.
- Mouse support if present, without making it required for core tasks.
- Color capability assumptions and no-color behavior.
- Scroll ownership, viewport boundaries, clipping, and resize behavior.
- Screen-reader/accessible text considerations where supported by the terminal stack.
- Whether commands are safe to repeat, cancellable, and reversible.

Never port web patterns literally into a TUI. “Sidebar”, “modal”, “hover”, and “responsive” may mean different things in a terminal.

## Produce a buildable plan

Use `../templates/assessment-plan-template.md`. The plan must include:

1. Executive summary and desired user outcomes.
2. Product assumptions and unresolved decisions.
3. Screen/route inventory and affected-code map.
4. Findings ranked by severity and user impact.
5. Visual and interaction direction, with web/TUI differences called out.
6. Shared tokens/components and page-level composition.
7. UX opportunity backlog with rationale and effort.
8. Phased implementation plan with dependencies and rollback considerations.
9. Acceptance criteria for behavior, appearance, accessibility, responsiveness, TUI keyboard/resize, and tests.
10. Explicit out-of-scope list.

Every phase should be independently reviewable. Define the expected files/areas, observable result, tests, and exit criteria. Avoid giant “redesign everything” phases.

## Required quality bar

A plan is not ready for review unless:
- The entire requested surface is accounted for.
- The primary user journeys are understood.
- The design direction is concrete enough to implement consistently.
- TUI and web requirements are not conflated.
- Empty/loading/error/permission states are included.
- Accessibility and responsive/terminal constraints are explicit.
- The implementation phases have measurable exit criteria.
- Assumptions and risks are visible rather than hidden in confident prose.
