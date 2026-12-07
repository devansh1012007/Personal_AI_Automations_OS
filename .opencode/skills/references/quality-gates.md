# UI Quality Gates

Use these gates at plan review and implementation review. A build passing is one signal, not the finish line.

## Gate 1: Product and scope

- [ ] The intended user and primary task are explicit.
- [ ] All in-scope routes/screens are inventoried.
- [ ] User roles and permissions are considered.
- [ ] Required work is separated from optional recommendations.
- [ ] Existing behavior that must be preserved is identified.

## Gate 2: Visual system

- [ ] A coherent design thesis exists.
- [ ] Color roles and semantic states are defined.
- [ ] Text hierarchy and readable secondary text are defined.
- [ ] Spacing follows a consistent rhythm.
- [ ] Layout grids and content widths are deliberate.
- [ ] Cards, borders, shadows, gradients, and badges each have a purpose.
- [ ] Components look related without making every page identical.

## Gate 3: Interaction completeness

- [ ] Primary actions are clear.
- [ ] Loading/pending behavior is visible.
- [ ] Success and failure feedback is useful.
- [ ] Empty and no-results states are designed.
- [ ] Disabled/unauthorized states are understandable.
- [ ] Cancel, retry, undo, and recovery are handled where appropriate.
- [ ] Destructive actions have risk-appropriate protection.

## Gate 4: Web GUI

- [ ] Desktop layout is inspected.
- [ ] Tablet/narrow layout is inspected where relevant.
- [ ] Mobile layout is inspected where relevant.
- [ ] Keyboard operation works.
- [ ] Focus visibility and focus return are correct.
- [ ] Semantic structure and accessible names exist.
- [ ] Contrast is verified.
- [ ] Reduced motion is respected.
- [ ] No unintended horizontal overflow or layout shift remains.

## Gate 5: TUI

- [ ] Core workflows work by keyboard.
- [ ] Focus and selection are distinguishable.
- [ ] Key hints/help are accurate and discoverable.
- [ ] No-color mode preserves meaning.
- [ ] Minimum supported terminal size is handled.
- [ ] Wide and common terminal sizes are inspected.
- [ ] Resize does not break state or layout.
- [ ] Long content has a deliberate overflow strategy.
- [ ] Cancel, interrupt, and exit behavior are safe.

## Gate 6: Engineering

- [ ] The implementation follows repository conventions.
- [ ] Real data and real application logic are used.
- [ ] API and permission contracts are preserved.
- [ ] No dead controls or placeholder navigation remain.
- [ ] Shared tokens/components are used appropriately.
- [ ] No unrelated refactor or dependency has slipped in.
- [ ] Tests, lint, type checks, and build have been run as applicable.
- [ ] Changed screens were visually inspected where tooling allows.

## Release decision

- **Pass:** no blockers; all relevant gates are satisfied.
- **Pass with documented limitations:** no critical issue remains; known gaps have owners and explicit follow-up.
- **Fail:** broken core task, data/permission risk, inaccessible primary interaction, or unverified high-risk behavior remains.
