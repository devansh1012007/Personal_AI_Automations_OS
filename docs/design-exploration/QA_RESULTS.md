# PAA Design Exploration — QA Results

**Branch:** `feat/paa-web-gui-design-exploration`
**Date:** 2026-12-16
**Scope:** the `/design-lab` application — gallery, compare page, and all ten concepts.
**Method:** real-browser QA (headless Chromium via Playwright), machine checks plus an independent visual inspection pass (vision-model review of every screenshot, with zoomed re-verification of every flagged defect).

---

## 1. Automated results (final pass, after fixes)

| Page | Console/page errors | Horizontal overflow @ 1440/1280/1024/768/390/320 | Click-through smoke |
|---|---|---|---|
| gallery (`/design-lab`) | 0 | clean at all six | 1 control exercised |
| compare (`/design-lab/compare`) | 0 | clean at all six | — |
| 01 Swiss Precision | 0 | clean at all six | 5 controls |
| 02 Observability Cockpit | 0 | clean at all six | 11 controls |
| 03 Evidence Dossier | 0 | clean at all six | 8 controls |
| 04 Industrial Control Room | 0 | clean at all six | 5 controls |
| 05 Glass Architecture | 0 | clean at all six | 11 controls |
| 06 Neo-Brutalist Engineering | 0 | clean at all six | 5 controls |
| 07 Blueprint World | 0 | clean at all six | 10 controls |
| 08 Modernist Minimal | 0 | clean at all six | 5 controls |
| 09 Retro-Futurist Terminal | 0 | clean at all six | 5 controls |
| 10 Warm Workspace | 0 | clean at all six | 5 controls |

**Totals: 0 runtime errors, 0 document-level overflow findings across 12 pages × 6 viewports.** The click-through smoke test (up to 28 visible controls per page, Escape after each click) produced no runtime errors — every interactive element exercised behaved.

Type-check and build: `tsc --noEmit` → 0 errors; `vite build` → success, ten code-split concept chunks (48–87 kB each, 13–25 kB gzipped).

## 2. Defects found and fixed during QA

| # | Concept | Finding (source) | Fix |
|---|---|---|---|
| 1 | 04, 06 | Document-level horizontal overflow at 390/320 px (machine check). 06's cause: the marquee's `max-content` track blew its `1fr` grid track to ~19,400 px; 04's cause: gauge tooltips laid out (invisible) beyond the viewport. | `min-width: 0` on all grid children + single-column `.nb-att` at ≤760 (06); tooltips `display:none` until hover with `max-width: min(260px, calc(100vw - 48px))` (04). |
| 2 | 01 | Workspaces table's LAST ACTIVITY timestamps hard-clipped and columns wrapping awkwardly inside a half-width grid column (visual inspection; confirmed by zoomed re-inspection). | Section promoted to full-width (`sw-col-12`); timestamps now complete, columns aligned. |
| 3 | 01 | Search placeholder clipped mid-word. | Placeholder shortened to "Search runs — id, goal…". |
| 4 | 02, 05 | Bottom-bar clearance math: content could end beneath the fixed rail (02) / dock (05) at page end on mobile. | Bottom padding bumped (02: `calc(54px + 48px)`; 05: 230 px mobile / 190 px desktop). Verified CLEAR by scrolled-to-bottom viewport captures. |
| 5 | 07 | Toolbar section links hard-clipped at the right edge with no scroll affordance ("EXECUTIO…"); POLICY GATE diamond label overflowed the diamond; handwritten annotations collided with nodes on the cramped mobile canvas. | Visible thin scrollbar + edge fade cue on the toolbar; gate sub-label split into two lines inside the diamond; annotations hidden ≤767 px (decorative). |
| 6 | 09 | Data rows overflowed the CRT screen itself at 390/320 px — the rows container was 479 px wide inside a 390 px viewport, so both the internal scroll and its cue were rendered off-screen. Root cause: missing `min-width: 0` down the flex/grid chain (`.rt-app`, `.rt-main > *`, `.rt-pane-b`). | Containment added down the chain + `max-width: 100%` on the rows container + amber edge-fade scroll cue. Verified: rows scroll internally (330 px visible / 728 px content), document clean, cue visible in zoomed re-inspection. |
| 7 | 10 | "Authority" pill hard-cut at the right edge on 390 px with no affordance. | Pills compressed at ≤480 px + continuation fade cue; verified reading as a standard scrollable chip strip. |
| 8 | gallery | The five-scenario grid left three empty cells on the second row at 1440; the floating card-number badge overlapped some preview tiles' content; compare matrix showed no scroll affordance. | Five-column grid ≥1180 px; number badge moved into the card body; compare table got a styled scrollbar + explicit "scrolls horizontally" hint. |
| 9 | tiles 06/07 | c06 tile crumb text clipped at some widths; c07 tile's VERIFIED label broken across lines inside the hexagon. | Crumb shortened to "06 · BRUTALIST"; hexagon widened with a single-line VERIFIED + EXIT 0 sublabel. |

## 3. Findings reviewed and accepted (intentional design, not defects)

- **Full-page screenshot artifacts:** `position: fixed`/`sticky` elements (05's dock, 06's footer strip, 02's footer) render at their viewport-anchored position in full-page captures, which the first visual pass misread as "overlapping content". Real-browser scrolled captures confirmed all three CLEAR (see §2 row 4).
- **03's empty right half** is the book-on-desk layout (880 px sheet on a wider desk) — the core of the concept.
- **Scroll-region edges** (dense tables in 01/02/09, the compare matrix) intentionally crop at container edges inside focusable `role="region"` scroll areas; all now carry visible scroll cues (fade/scrollbar/hint).
- **Sticky bottom bars on mobile** (02, 06) use the standard app pattern (content scrolls beneath a solid bar, page-end padding guarantees the last item clears it — verified).
- **Ellipsis truncations** (08's goal excerpts, 02's stream summaries, 10's note clamps) are deliberate clamps with `text-overflow: ellipsis`.

## 4. Accessibility spot-audit (implemented, verified in code review)

- Semantic HTML throughout (real tables with `th/scope`, ordered headings, `nav`/`ul`, `dl` fact sheets); roving-tabindex keyboard models (02 tabs, 04 tabs/breakers, 08 j/k, 09 panes/rows, 10 pills).
- Visible focus on every concept's own terms (ink outline 01/03, cyan glow 02, amber ring 04/09, teal glow 05, dashed black 06, focus rect 07, blue ring 08, clay ring 10).
- `aria-live="polite"` status regions for decisions, verifications, approvals, and filter results in all ten; `role="log"` on the live event streams (02, 09).
- Status never color-only: every LED/dot/tile/stamp is accompanied by its text label (checked per concept brief and verified in screenshots).
- `prefers-reduced-motion` honored globally (shared CSS floor) plus per-concept handling: 02's stream starts paused, 03 pre-stamps the verdict, 04 stops annunciator blink, 05 freezes the aurora, 06 shows static lists, 07 static edge highlights, 09 skips the boot sequence and typewriter.
- Contrast: each concept's brief specified AA-checked pairs; two agents proactively darkened secondary text during implementation (09's dim amber → `#A87A2A` ≈ 4.8:1; 10's secondary ink → `#7A6E60` ≈ 4.7:1) rather than shipping the suggested values that measured below 4.5:1.

## 5. Coverage checklist (per the exploration brief)

- [x] Overview — all ten concepts render runs, verification states, bundles, events, workspaces, attention
- [x] Execution details — mandate, harness, stages, lifecycle events, policy decisions, sandbox, logs, tool calls (T1/T2)
- [x] Evidence & review — diff, changed files, tests with observed/asserted, bundle sections, chain, signature, verification checks, 11 report items
- [x] Recovery — interrupted run (crash, drift, checkpoints, reconciliation, compensation) and unknown outcome (parked, three decision actions with recorded mock state)
- [x] Authority & policy — mandates with basis honesty, grants, allow/deny with reasons, "journaled before decision", approval/rejection flows
- [x] Interactions — navigation, tabs, search, filters, sorting, dialogs/drawers, approvals, evidence inspection, timeline navigation, mock state transitions, verification demos, recovery actions (verified by click-through smoke, 0 errors)
- [x] Responsive — intentional at 1440/1280/1024/768/390/320, machine-verified
- [x] Screenshots — desktop (1440 full-page) + mobile (390) for all 12 pages, in `screenshots/`
- [x] Console errors — zero

## 6. Independent-review round (defects found and fixed)

A fresh-context reviewer (no implementation involvement; see `INDEPENDENT_REVIEW.md`) audited the screenshots, the code and the live app, and confirmed the diversity verdict while finding four defects this QA missed. All were fixed and re-verified:

| # | Concept | Finding | Fix | Verification |
|---|---|---|---|---|
| 10 | 05 | The fixed "mock data" footer chip was partially occluded by the floating dock at page end on desktop 1440×900 (142×32 px overlap, measured live) — contradicting this doc's §2 row 4, which had verified content-vs-dock but not footer-vs-dock. | Footer chip raised above the dock line (`bottom: 92px`). | Live geometry re-measured: `overlap: False`. |
| 11 | 09, 10 | Pluralization bugs: "1 RUNS" (09 status board) and "1 runs" (10 desk). | Conditional singular/plural in both. | Typecheck + rebuild + re-screenshot. |
| 12 | 09, 10 | Run IDs could ellipsize mid-token (the worst possible place to truncate in an evidence product). | Run ids locked (`flex: none` / `white-space: nowrap`); only labels after them ellipsize. | Code + re-render. |

The reviewer also disproved three of this QA's visual-pass flags as artifacts (01's flush-aligned meta, 04's gauge math, 02/06's fixed bars — matching §3 above) and confirmed `qa-report.json` matches this document. Its design-level criticisms that remain open by choice (hierarchy emphasis in 05/08/10, 07/09 mobile crop aesthetics, 06's mid-scale typography) are recorded in `INDEPENDENT_REVIEW.md` §7 as direction guidance rather than defects.

## 7. Honest limitations

1. QA ran in headless Chromium only (no Firefox/Safari/WebKit pass, no real touch devices — touch was emulated).
2. The click-through smoke exercises controls blindly (up to 28 per page); it proves "no runtime errors on interaction", not "every flow reaches its intended end state" — flows were additionally verified during the per-concept implementation reviews.
3. Screen-reader behavior was designed for (semantics, aria-live, labels) but not exercised with an actual screen reader during QA.
4. The visual inspection used a vision model over screenshots; its judgments were re-verified with zoomed crops and DOM measurements where disputed (see §2/§3), but human review remains worthwhile before adopting any concept for production.
5. Fonts self-host via Fontsource; no network calls at runtime except none — the lab is fully offline-capable, which also means no analytics or error telemetry by design.
