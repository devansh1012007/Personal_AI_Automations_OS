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

---

# Wave 2 — concepts 11–20 (chat interface, ambient agent, and eight more)

**Scope added by the client after wave 1:** ten further concepts, opened by two direct asks — a **chat interface** (11) and an **ambient agent** (12) — plus eight further philosophies (13–20). Same seeded data, same honesty floor, same QA harness (`scripts/qa_designlab.py` extended to 22 pages).

## W2.1 Automated results (final pass, after fixes)

| Page | Console/page errors | Horizontal overflow @ 1440/1280/1024/768/390/320 | Click-through smoke |
|---|---|---|---|
| 11 Conversational Ledger | 0 | clean at all six | 6 controls |
| 12 Ambient Agent | 0 | clean at all six | 5 controls |
| 13 Bento Grid OS | 0 | clean at all six | 5 controls |
| 14 Morning Broadsheet | 0 | clean at all six | 5 controls |
| 15 Starship Bridge | 0 | clean at all six | 5 controls |
| 16 Cultivated Runtime | 0 | clean at all six | 5 controls |
| 17 Soft Instrument | 0 | clean at all six | 5 controls |
| 18 Agent Metropolis | 0 | clean at all six | 5 controls |
| 19 Liquid States | 0 | clean at all six | 5 controls |
| 20 Trust Arcade | 0 | clean at all six | 5 controls |

The gallery and compare pages were re-verified with all twenty cards: 0 errors, 0 document-level overflow at all six viewports. **Totals: 0 runtime errors, 0 overflow findings across 22 pages × 6 viewports.** Type-check `tsc --noEmit` → 0 errors; `vite build` → success, twenty code-split concept chunks.

## W2.2 Defects found and fixed (wave 2)

Found by machine measurement, vision-model review, or both; every fix re-verified (re-measured or re-screenshotted).

| # | Concept | Finding (source) | Fix | Verification |
|---|---|---|---|---|
| 1 | gallery | Document-level horizontal overflow at 390/320 once all 20 preview tiles mounted (machine check; 394>390 and 358>320). Root cause: `.g-grid`'s hard `minmax(340px, 1fr)` floor plus grid items' automatic min-content floor. | Fluid minimum `minmax(min(100%, 340px), 1fr)` + `min-width: 0` on `.g-card`. | Re-measured clean at 390/320 (track = 280 at 320). |
| 2 | 15 | Overflow at 320 (337>320): the nowrap bridge wordmark (`.hb-ship-name`) blew the topbar out past its container. | Wordmark now ellipsizes inside `.hb-ship` (overflow hidden). | Machine re-measure: clean. |
| 3 | 17 | Overflow at 320 (325>320): engraved workspace plates exceeded their grid track (mono paths set the min-content floor). | `min-width: 0` on `.pl-duo` plates + workspace rows stack to one column ≤480px. | Machine re-measure: clean. |
| 4 | 18 | Signage text escaped its plates by 4–6px on four map labels (measured with `getComputedTextLength`); tags also overlapped (9 plate pairs, 8 text-on-text collisions measured). | Plate width constants corrected for letter-spacing (6.1/7.6 per char); the incomplete building's three gap plates merged into its own sign; fog/permit/city-hall quote signs repositioned. | Re-measured: 0 text overflow, 0 text-on-text collisions. |
| 5 | 11 | Context drawer: requester value fragmented mid-word ("huma n:de velo per"); workspace paths fragmented into orphan characters ("asyn c.py"). | Requester split into kind/id rows; paths ellipsize with `title` + digest label retaining the full value. | Re-render + vision re-review. |
| 6 | 15 | Phase names fragmented mid-word ("POLICY_REVI / W"); search input squeezed; target-chip status words spilled. | Zero-width break opportunities after underscores; input min-width raised; chip meta ellipsizes. | Vision re-review + code. |
| 7 | 15 | Left rail read as a blank column beside tall stations (vision review). | The situation table column is now sticky — it rides along while the station column scrolls. | Design-accepted pattern; screenshot re-taken. |
| 8 | 17 | Budget plate stretched to match the taller attention groove, reading as half-empty (vision review). | `align-self: start` — plates size to content. | Vision re-review: clean. |
| 9 | 19 | Workspaces pool stretched to match the agents column (same pattern as #8). | `align-self: start`. | Vision re-review. |
| 10 | 20 | Level-tile names fragmented ("eval-/harness/s"); "4 OPEN" touched the panel border; quest column trailed into blank space. | Tile names ellipsize; kicker padding; quest cards now stretch to fill the column evenly (`grid-auto-rows: 1fr`). | Vision re-review: clean. |

## W2.3 Accessibility spot-audit (wave 2)

- The chat transcript (11) is a `role="log"` region with polite live announcements; approvals announce decisions; the thread rail is fully keyboard-navigable.
- The ambient concept (12) implements approach-brightening on **focus-within as well as hover** — the periphery metaphor works for keyboard users too; the horizon timeline is an SVG with focusable per-run buttons and aria-labels.
- Neumorphism's known contrast trap (17) was answered in-brief: text at full ink on the flat field, darkened lavender/coral text variants (4.6:1 / 3.9:1-bold), 2px espresso focus rings, states always worded.
- Pixel typography (20) keeps body copy at ≥16px Pixelify Sans with 1.6+ line-height; Press Start 2P is reserved for short headings; every state is worded.
- `prefers-reduced-motion` verified present in all ten new concepts (grep + code review): breathing orb freezes to static glow (12), gooey blobs render settled (19), tram parks (18), typewriter renders instantly (20), holo sweeps become static glow (15).

## W2.4 Honest limitations (wave 2, in addition to §7)

1. The chat concept's free-text composer answers from the seeded scenario only; unmatched questions receive an honest fallback — no language model is simulated, by design.
2. The ambient clock is a paused seeded clock, labeled as such — it does not tick.
3. Vision-model review (z-ai vision over screenshots) flagged two wave-1 gallery preview tiles (06 bottom-row crop, 07 internal label proximity) as minor observations; these are decorative miniature thumbnails, unchanged from the reviewed wave-1 scope, and are recorded here rather than churned.
4. **A QA miss, corrected on the record:** this pass originally "disproved" the vision model's "the chat transcript appears empty" finding because a DOM probe counted 26 populated messages — but DOM presence is not visibility. The independent wave-2 review then found the real defect: a `.cl-root`/`.cl-shell` selector mismatch placed the entire transcript off-document at ≥1024px (see W2.5). The lesson is now baked into the harness: click-through failures are recorded, never swallowed, and visibility — not presence — is the standard. One earlier vision finding *was* disproved by measurement: the dial needles "overlapping" labels (needle tip r=36 vs words r=67 — geometrically impossible; the active needle points at its label by design).

## W2.5 Post-QA: the independent review round (defects found and fixed)

A fresh-context reviewer (no implementation involvement; see `INDEPENDENT_REVIEW.md` §Wave 2) live-tested all ten wave-2 concepts and found one critical defect this QA missed, plus two minors. All fixed and re-verified:

| # | Concept | Finding | Fix | Verification |
|---|---|---|---|---|
| 1 | 11 | **Critical:** `has-ctx` applied to `.cl-root` while grid rules targeted `.cl-shell.has-ctx` — at ≥1024px the context pane occluded the thread rail, the content row collapsed, and the whole transcript rendered off-document; the pane could not be closed at desktop. The wave-2 vision review had flagged the symptom ("appears unfinished… no transcript") and this QA wrongly closed it (W2.4.4). | Grid selectors retargeted to `.cl-root.has-ctx .cl-shell` at both breakpoints. | Live re-measure at 5 widths: correct three-pane geometry, rail clickable, transcript scrolled-to-bottom with all content reachable; hardened smoke exercises 13 controls, 0 errors. |
| 2 | 18 | The zoning-notice pin floated over the primary tower's bbox center, stealing center-clicks (facade clicks worked). | Notice repinned low over the excavator's own pad. | Live measure: no bbox center covered; still pinned to the excavator by design. |
| 3 | harness | The click-through smoke swallowed click timeouts, so occlusion defects passed as "0 errors". | Failures now recorded as `click intercepted/failed` entries. | Full re-run across 22 pages: zero intercepted clicks. |

The reviewer's design-level guidance left open by choice (16/17's navigation sits in wave 1's numbered-tab family; 19's hardened shard reads ambiguously to first-time viewers) is recorded in `INDEPENDENT_REVIEW.md` §W2.3–W2.6 as direction guidance rather than defects.
