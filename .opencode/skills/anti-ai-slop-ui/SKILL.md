---
name: anti-ai-slop-ui
description: Detects and removes generic, synthetic, over-decorated, template-like interface decisions in web GUIs and TUIs while preserving clarity, product identity, and usability.
---

# Anti-AI-Slop: Interface Quality Guard

## Mission

Prevent interfaces from looking like an interchangeable AI-generated template. A professional interface should feel intentional, specific to its product, and coherent under real data and real interaction. The objective is not to make everything plain. It is to make every visual and interaction decision earn its place.

Apply this skill during assessment, plan review, and implementation. It is a quality filter, not an excuse to reject useful modern design patterns.

## The core test

For every prominent element, ask:

1. What user task does it support?
2. What information does it communicate?
3. Why is this treatment better than a simpler one?
4. Does it reinforce the product's identity?
5. Does it remain useful with realistic, long, empty, loading, and error data?

If the answers are vague, simplify or redesign it.

## Common AI-slop patterns to challenge

### Visual clichés

- Purple/blue gradient backgrounds used by default, especially behind every hero or panel.
- Glassmorphism, neon glow, blur, and oversized shadows without a product reason.
- Every section placed inside a rounded card, producing “cards inside cards inside cards”.
- Repeated three- or four-card feature grids with generic icons and one-line descriptions.
- Huge hero headlines with vague copy such as “Unlock the future of productivity”.
- Decorative blobs, random orbs, floating badges, fake terminal snippets, and meaningless charts.
- Excessive pills, chips, badges, and tiny uppercase labels.
- Overuse of gradients in text, borders, buttons, and backgrounds at the same time.
- Generic stock imagery that does not demonstrate the product.
- Random icon styles, mixed stroke weights, emojis used as interface icons, or icons that do not match the action.

### Layout clichés

- A centered narrow column for a product that needs a working canvas or data table.
- Three equal columns when the content has a clear primary/secondary relationship.
- Metric cards that repeat numbers already visible in a table.
- An oversized sidebar that steals room from the work area.
- A floating action button for an action that should be part of the page hierarchy.
- Identical spacing between unrelated sections and closely related controls.
- A dashboard that is visually polished but does not answer “what should I do next?”.

### Copy and interaction clichés

- “Get started” or “Learn more” where a specific action label would be clearer.
- Fake testimonials, invented metrics, fabricated customer logos, or unsupported trust claims.
- Buttons that do not work, filters that do not filter, and search boxes that are decorative.
- Toasts for important persistent state changes with no durable status display.
- Loading spinners with no context or progress information for long tasks.
- Modals for simple actions that could happen inline.
- Tooltips used to hide essential instructions.

### TUI clichés

- Drawing elaborate boxes around every line of text.
- Color used as the only indicator of selection, severity, or state.
- Dense screens with no focus indicator or key hints.
- Keyboard shortcuts that are arbitrary, undocumented, or conflict with common terminal/editor behavior.
- Fake mouse-like hover states in a keyboard-first interface.
- Overly wide layouts that break in ordinary terminal widths.
- Animations that obscure output or make terminal redraws noisy.

## What professional quality looks like instead

- A strong hierarchy built from typography, spacing, alignment, and selective contrast.
- A small set of surfaces with clear semantic roles.
- Color used to communicate brand, state, priority, and action, not to fill empty space.
- Real content and realistic data in previews.
- Components that reflect the product's domain and workflow.
- Different page types composed according to their task: dashboard, editor, table, settings, docs, and onboarding should not all share the same skeleton.
- Useful empty states, precise labels, clear errors, and visible recovery paths.
- Consistent iconography with text labels where the meaning is not universal.
- A layout that still works when copy is longer, data is sparse, or the viewport is small.

## Audit procedure

### Pass 1: Remove decoration without a job

Mark every gradient, shadow, glow, blur, badge, divider, card, icon, and illustration as:
- **Functional:** communicates hierarchy, state, grouping, or interaction.
- **Brand:** reinforces a distinct, intentional product identity.
- **Decorative but justified:** improves atmosphere without harming usability.
- **Noise:** remove or replace.

Aesthetic preference alone is not sufficient justification for retaining noise.

### Pass 2: Test uniqueness

Ask whether the interface could be relabeled and sold as another generic SaaS product with no meaningful changes. If yes, identify the domain-specific elements that are missing: terminology, primary workflow, data model, status language, or interaction pattern.

### Pass 3: Check hierarchy

Squint test: can a user identify the page title, primary action, main content, and current status quickly? If everything is bold, colorful, elevated, or boxed, nothing is important.

### Pass 4: Check real content

Test long titles, long names, many rows, zero results, missing optional data, errors, and permission restrictions. Placeholder-perfect layouts often fail immediately with real content.

### Pass 5: Check implementation intent

Inspect whether components are genuinely reusable or merely repeated visual wrappers. Remove abstractions that create needless nesting and one-off variants. Keep abstractions where they enforce meaningful consistency.

## Rules for replacing slop

- Replace generic copy with product-specific, outcome-oriented language.
- Replace decorative charts with real data visualizations or remove them.
- Replace arbitrary card grids with a composition that follows content priority.
- Replace color-only statuses with text labels and appropriate icons/semantics.
- Replace gratuitous motion with small state-transition feedback, and respect reduced-motion settings.
- Replace unnecessary borders and shadows with spacing or subtle surface contrast.
- Replace icon-only actions with labels, accessible names, or contextual explanation.
- Replace fake terminal motifs with actual product screenshots or a functional, believable demonstration.

## Do not overcorrect

Anti-slop does not mean:
- Every product must be monochrome or brutalist.
- Every card is bad. Cards are appropriate when they group independently meaningful units.
- Gradients are forbidden. They need a reason and restraint.
- Minimalism is automatically professional. Missing hierarchy and hidden controls are not sophistication.
- Brand personality should be erased in favor of sterile sameness.

## Output format

For each finding, include:

| Element / location | Problem | Why it feels generic or harms usability | Recommended change | Priority |
|---|---|---|---|---|

Separate:
- **Must remove/fix:** confusing, misleading, inaccessible, broken, or strongly degrading quality.
- **Should improve:** generic or inconsistent but not blocking.
- **Keep:** distinctive or useful choices that should not be removed.

End with a short “design identity guardrail” containing 3–6 rules the implementation must preserve.
