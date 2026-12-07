# Web GUI Design Playbook

A practical reference for composing professional web interfaces. Use the pattern that fits the task; do not force every product into one dashboard template.

## 1. Start with the page's job

Before choosing a layout, classify the page:

- **Discover:** explain value and guide a first action.
- **Monitor:** reveal status, exceptions, and trends.
- **Manage:** filter, compare, select, and operate on records.
- **Create:** provide a focused workspace for making something.
- **Configure:** let users change settings safely.
- **Learn:** structure long-form information for reading and reference.
- **Decide:** bring evidence, tradeoffs, and actions together.

A page can combine jobs, but it should have one dominant job.

## 2. Strong page composition patterns

### Pattern A: Product landing page

```text
┌──────────────────────────────────────────────────────────┐
│ Logo       Product  Solutions  Docs       Sign in  CTA   │
├──────────────────────────────────────────────────────────┤
│                                                          │
│  Eyebrow / category                                      │
│  Clear outcome-led headline        Real product preview  │
│  Brief supporting explanation      or workflow visual    │
│  [Primary action] [Secondary]                            │
│                                                          │
├──────────────────────────────────────────────────────────┤
│ Proof: verified metric / integration / customer type     │
├──────────────────────────────────────────────────────────┤
│ Problem → workflow → outcome (not generic feature tiles) │
├──────────────────────────────────────────────────────────┤
│ Use cases / integrations / evidence                      │
├──────────────────────────────────────────────────────────┤
│ FAQ where objections actually exist                       │
├──────────────────────────────────────────────────────────┤
│ Footer: product, resources, legal, contact               │
└──────────────────────────────────────────────────────────┘
```

**Design notes:** Use a readable content width; align hero text and preview to a shared grid. Give the product preview enough size to be understood. A narrow centered column is usually wrong when the preview is the main proof. Use one clear CTA hierarchy. Do not invent customer logos, testimonials, metrics, or security claims.

### Pattern B: Application shell + operational dashboard

```text
┌───────────────┬────────────────────────────────────────────┐
│ Workspace    │ Breadcrumb / context                        │
│ Primary nav  │ Page title                 Primary action    │
│              ├────────────────────────────────────────────┤
│              │ Time range / filters / scope                │
│              ├────────────────────────────────────────────┤
│              │ Key status summary (only what matters)      │
│              ├───────────────────────────┬────────────────┤
│              │ Main chart/table/work     │ Exceptions or  │
│              │ area                      │ activity       │
│              ├───────────────────────────┴────────────────┤
│              │ Secondary detail / recent events            │
└───────────────┴────────────────────────────────────────────┘
```

**Design notes:** The work area should dominate. The side panel is optional and should answer a secondary question. Metric summaries need units, period, and comparison context. If a table is the primary tool, do not shrink it to make room for decorative charts.

### Pattern C: Admin table / resource management

```text
Page title + scope description                 [Create]
Search ____________________  Filters  Sort  View
Active filters: [Status: Active ×] [Owner: Me ×] [Clear]
┌────┬──────────────┬───────────┬──────────┬────────────┐
│ □  │ Name         │ Owner     │ Status   │ Updated    │
├────┼──────────────┼───────────┼──────────┼────────────┤
│ □  │ Real record  │ Person    │ Active   │ Date       │
│ □  │ Real record  │ Person    │ Paused   │ Date       │
└────┴──────────────┴───────────┴──────────┴────────────┘
Selected: 2 items                       [Bulk action ▾]
Pagination / result count
```

**Design notes:** Give row selection and bulk actions a predictable relationship. Keep important identifiers visible. Right-align numeric values consistently. Use status text as well as color. Provide a useful zero-results state that lets users clear filters. For narrow screens, prioritize columns and offer row details rather than compressing every column beyond readability.

### Pattern D: Settings

```text
Settings
Short explanation of what can be configured
┌────────────────────┬─────────────────────────────────────┐
│ Account            │ Profile                              │
│ Security           │ Name __________________________      │
│ Notifications      │ Email _________________________      │
│ Integrations       │ Explanation / policy                 │
│ Preferences        │                                     │
│                    │ [Cancel] [Save changes]              │
└────────────────────┴─────────────────────────────────────┘
```

**Design notes:** A secondary navigation is worthwhile only when the sections are substantial. Explain consequences next to the setting. Separate destructive or account-level operations from routine preferences. For autosave, show “Saving”, “Saved”, and failure states.

### Pattern E: Multi-step onboarding

```text
Step 2 of 3  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Connect your workspace
Why this connection is needed and what data is accessed
[Provider choice] [Permission summary]

[Back]                                [Connect workspace]
Skip for now (when safe)
```

**Design notes:** Do not ask for every possible preference up front. Show progress if the process has meaningful stages. Make permission scope understandable. Preserve progress if the flow is interrupted.

### Pattern F: Creation/editor workspace

```text
┌──────────────────────────────────────────────────────────┐
│ Document title      Saved                  Undo  Redo  ⋯  │
├────────────┬───────────────────────────────┬───────────────┤
│ Tools      │                               │ Context       │
│ / outline  │       Main editing canvas     │ properties    │
│            │                               │ or preview    │
├────────────┴───────────────────────────────┴───────────────┤
│ Helpful status / shortcut hints                           │
└──────────────────────────────────────────────────────────┘
```

**Design notes:** The artifact gets the visual priority. Keep tools close to the content they affect. Avoid toolbars that become a wall of icons. Preserve drafts and communicate save state.

## 3. Grid, widths, and alignment

Use a deliberate layout system:
- Define page gutters by viewport class.
- Use a centered maximum width for reading and marketing pages.
- Use fluid width for dashboards, editors, and tables that need horizontal room.
- Use a consistent column grid or alignment anchors.
- Align page headings, content regions, and action groups consistently.
- Do not use arbitrary per-component margins to repair a weak parent layout.

A useful starting point, not a law:
- Reading content: approximately 60–78 characters per line.
- Marketing content: approximately 64–76rem maximum width, depending on layout.
- Application content: available width with stable page gutters.
- Sidebar: only as wide as needed for labels and hierarchy; test long names and localization.

## 4. Hierarchy and density

A page should have a small number of visible priority levels:
1. Page identity and primary task.
2. Main content or work surface.
3. Context, filters, and supporting information.
4. Metadata and secondary actions.

Use whitespace to express relationships. A label should sit close to its field. A new task group needs more separation than two related controls. If every element receives a border, a card, a shadow, and a background, the interface has no hierarchy.

Choose a density profile per product:
- **Comfortable:** generous control spacing and line height for broad audiences and occasional tasks.
- **Balanced:** everyday application default.
- **Compact:** dense expert workflows, data tables, and command-heavy screens.

Compact does not mean tiny text or inaccessible targets.

## 5. Color and surface strategy

Choose roles rather than decorating with colors:
- Canvas/background.
- Primary surface.
- Elevated/overlay surface.
- Primary text.
- Secondary text.
- Muted/border.
- Brand/action accent.
- Success, warning, danger, and informational semantics.

Use accent color sparingly so primary actions and important states remain distinguishable. Do not rely on hue alone. Verify actual foreground/background combinations for normal text, large text, controls, focus rings, and disabled states.

## 6. Typography

Use a compact type system with defined roles:
- Display/hero.
- Page title.
- Section title.
- Body.
- Supporting/metadata.
- Code/data/monospace.

Typography hierarchy comes from size, weight, line-height, and spacing, not size alone. Long-form body text needs a comfortable line length and line height. Numeric data should align consistently and retain units.

## 7. Component decisions

- Use cards for self-contained groups, not as a universal wrapper.
- Use tables for comparison and repeated structured records.
- Use lists when sequence or scanability matters more than column comparison.
- Use dialogs for focused decisions, not routine navigation.
- Use drawers for secondary context when preserving the underlying page helps.
- Use tabs for peer-level views with quick switching, not unrelated destinations.
- Use accordions for optional detail, not content users must constantly compare.
- Use inline editing only when save/cancel/error behavior is clear.

## 8. Responsive behavior

Test at representative widths, including narrow mobile. Do not rely on one breakpoint. Decide what reflows, stacks, scrolls, collapses, or becomes a detail view. Ensure the primary action remains reachable. Do not hide core functionality just because the screen is small.

## 9. Motion

Use motion to communicate state changes or spatial relationships. Keep it short, predictable, and interruptible. Respect `prefers-reduced-motion`. Do not animate every entrance, hover, card, and status transition. Avoid motion that delays action or causes layout shifts.

## 10. Final visual pass

Inspect:
- Alignment of page edges and content columns.
- Text hierarchy and line lengths.
- Consistent spacing rhythm.
- Realistic data and long strings.
- Empty/loading/error states.
- Focus, hover, active, disabled, and selected states.
- Desktop and mobile composition.
- Whether decorative elements still have a clear job.
