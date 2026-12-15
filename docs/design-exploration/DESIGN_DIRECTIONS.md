# PAA Design Exploration — Ten Design Directions

**Branch:** `feat/paa-web-gui-design-exploration`
**Companion docs:** `REFERENCE_RESEARCH.md` (research manifest) · `DESIGN_COMPARISON.md` (matrix) · `QA_RESULTS.md` · `INDEPENDENT_REVIEW.md`
**Implementation:** `/design-lab` (Vite + React + TS; ten lazy-loaded concepts; shared seeded data in `src/data/scenario.ts`)

---

## 0. The non-reference statement

PAA has **no existing web frontend** (verified: no HTML/JS/TS/Vue/Svelte files, no templates in the repo). Its existing surfaces are a terminal UI (Rich/Textual), a loopback FastAPI ingestion edge, and a static docs renderer. Nothing was copied, extended or cosmetically modified from an existing web design because none exists. The runtime's *functionality and vocabulary* (ledger, policy, T1/T2, attestation, verification states, recovery) are the only things carried over — as product requirements, not design decisions.

## 1. Method

1. **Possibility map** — 20+ design philosophies scored for PAA suitability (see `REFERENCE_RESEARCH.md` §6): Swiss International, International Typographic, neo-grotesque editorial, brutalism/neo-brutalism, glassmorphism, neumorphism, Material, Fluent, bento, modernist minimalism, industrial, engineering schematics, scientific/data-centric, terminal-native, retro-futurism, skeuomorphism, asymmetric editorial, modular OS, cinematic, high-contrast mono, tactile/spatial, experimental info-viz.
2. **Ten directions selected** with forced diversity across 10 dimensions (navigation, IA, layout, typography, color, surfaces, data-viz, density, motion, interaction).
3. **Per concept: a 12-point brief + moodboard** (palette, type specimen plan, composition sketch, motion storyboard) — recorded below and implemented as the gallery's brief drawer + preview tile.
4. **Shared product semantics fixed first** (below), then implementation.

## 2. Shared product semantics (identical across all ten)

- **One coherent scenario:** `run-7f3a2c` — a coding agent receives an explicit mandate (M-0421, workspace_write profile), reproduces a flaky test, migrates `LedgerClient` to async, runs the suite (39 passed: 38 observed + 1 asserted), leaves a 4-file diff, builds attested bundle `bundle-2e91ab7c` (6 sections, Ed25519), and passes offline verification (`VERIFIED`, exit 0, key self-asserted).
- **Four alternates:** `run-91bd0e` (policy-blocked exfiltration attempt), `run-c447a1` (memory-killed mid-write → boot sweep → ROLLED_BACK with authored compensation), `run-e8d92b` (bundle graded INCOMPLETE — unobserved subtree, asserted test, truncated transcript), `run-5b6f30` (SIGKILL mid-run, workspace changed → UNKNOWN_OUTCOME → PARKED_HUMAN).
- **Honest vocabulary everywhere:** `Mediated (T2)` / `Observed (T1)` / `Asserted`; six verification states; "self-asserted key, never 'trusted'"; "unknown is not failure"; "missing (reason)" not blanks.
- **Every concept exposes the same five functional areas** (A Overview, B Execution detail, C Evidence & review, D Recovery, E Authority & policy) — each in its own information architecture.
- **All data is seeded mock data, marked as such** in every concept's chrome.

## 3. The ten briefs

> Each brief below is the authoritative design contract; the same text drives the gallery's brief drawer (`src/concepts/registry.ts`).

### 01 · Swiss Precision — *Atelier Grid*

- **Philosophy.** Order in service of content. A light engineering product on a strict mathematical grid — flush-left grotesque, hairline rules, one restrained red.
- **Experience.** Reading PAA should feel like reading a beautifully set engineering standard: calm, certain, dense with fact, zero decoration. The user is a professional; the interface respects their attention.
- **References.** Müller-Brockmann grids; Vercel monochrome type-first hierarchy; GOV.UK "content is the design" (via `REFERENCE_RESEARCH.md` §5/§9).
- **Composition.** 12-column grid, baseline rhythm; Overview as a ruled index page; executions as numbered chapters; the evidence report as typeset document with tabular figures.
- **Navigation.** Numbered masthead chapters (01 Overview / 02 Executions / 03 Evidence / 04 Recovery / 05 Authority) over ruled content.
- **Color.** Paper `#FCFCFA`, ink `#141414`, Swiss red `#E30613` (denials, unknowns, the one fact that matters), rule grey `#D8D8D4`.
- **Typography.** Inter 400/500/600/700; strict modular scale (12/14/16/21/28/44); flush-left ragged-right; tabular numerals everywhere data appears.
- **Surfaces.** Flat paper; 1px rules; no shadows, no radius (2px minimum practical).
- **Motion.** 150ms ease-out fades/translations; nothing bounces; nothing parades.
- **Interaction.** Index → row → dossier drill-down; keyboard-navigable tables; inline expandable rule rows.
- **Density.** High (broadsheet), with generous margins at the page level.
- **Accessibility.** AA on paper/ink (≈17:1); red only as accent, never sole carrier of meaning; full keyboard paths.
- **Moodboard.** White grid sheet with red crop marks; a set square; Neue Grafik posters; a ruled ledger table with perfect tabular figures.

### 02 · Dark Observability Cockpit — *Night Console Works*

- **Philosophy.** Operational control at 03:00. Dense but calm telemetry; status color is the only saturation; every event one glance away.
- **Experience.** The operator's console: watch the fleet, pin what matters, decide fast. Dark elevation replaces whitespace.
- **References.** Linear dark elevation/glow + status semantics; observability dashboard routing; forms-and-data-display density rules.
- **Composition.** Three zones: fleet/map overview, pinned live event stream, run inspector. Sparklines, timeline scrubber, state LEDs.
- **Navigation.** Slim icon rail + contextual tab strip + ⌘K command palette.
- **Color.** Cockpit black `#0B0E11`, slate panels `#151A20`, cyan `#22D3EE` signal, amber warn, red alert — status colors only.
- **Typography.** IBM Plex Sans UI + IBM Plex Mono for all data; 13px base, tight but AA.
- **Surfaces.** Layered dark panels, 1px lit edges, restrained glow on live elements only.
- **Motion.** Continuous but quiet: 2s event stream append, LED breathe 3s, 120ms hovers; reduced-motion freezes stream to static rows.
- **Interaction.** Click-to-pin events; filter-as-you-type; ⌘K everywhere; timeline scrub.
- **Density.** Very high (mission console) — with strict hierarchy so density never becomes noise.
- **Accessibility.** Focus visible on dark; aria-live stream (polite, capped); contrast-checked status colors on black.
- **Moodboard.** A dim control room; instrument glow; the Linear app's issue list at night; flight-status boards.

### 03 · Editorial Evidence Dossier — *Longform Press*

- **Philosophy.** The evidence report as a designed document. Serif calm, marginalia, proof composed like longform journalism.
- **Experience.** Reviewing a run should feel like reading a case file: cover page, chapters, footnoted digests, a stamped verdict.
- **References.** Ramp editorial fintech (serif-accent, tabular numerals); editorial-design multipage systems (running heads, folios); certificates-and-documents authority patterns.
- **Composition.** Single reading column (~68ch) with margin notes; chapters: Mandate, Execution, Diff, Tests, Attestation, Recovery; TOC ribbon with bookmarks; footnote digests for hashes.
- **Navigation.** Book TOC ribbon + chapter bookmarks + reading progress.
- **Color.** Warm paper `#F7F3EB`, manuscript ink `#1F1B16`, oxblood `#7A2E2E`, pencil grey.
- **Typography.** Fraunces display (optical sizes) + Source Sans 3 text; drop caps for chapter openers; tabular figures in tables.
- **Surfaces.** Paper sheets with a binding edge; stamped verdicts (VERIFIED stamp lands with a press).
- **Motion.** 400ms page turns; bookmark slides; stamp landing (scale 1.15→1, 180ms) once per verdict.
- **Interaction.** Margin-note toggles; footnote popovers; appendix navigation; stamp reveal on verify.
- **Density.** Medium — a readable document, not a wall.
- **Accessibility.** Reading-order-first DOM; footnote dialogs focus-managed; AA on paper.
- **Moodboard.** A legal dossier on cream stock; Ramp case-study pages; a red EXHIBIT A stamp; footnote markers in oxblood.

### 04 · Industrial Control Room — *Bauer & Schaltwerk*

- **Philosophy.** SCADA discipline for agent authority. Graphite panels, annunciator tiles, guarded switches — states you cannot miss.
- **Experience.** Authority is machinery: grants are physical, denials trip alarms, human gates have covers.
- **References.** Industrial/HMI conventions (information-design); engineering schematics (graphic-design visual-styles); neo-brutalist decisiveness without playfulness.
- **Composition.** Panel bays as stations (AUTHORITY / EXECUTION / EVIDENCE / RECOVERY); gauge clusters for budgets; annunciator walls for policy outcomes.
- **Navigation.** Machine tab strip — physical panel buttons with engaged states.
- **Color.** Graphite `#23272B`, steel `#3A4046`, amber `#FFB020` (gates/warnings), safety lime `#9ECE6A` (clears), signal red (denials).
- **Typography.** Barlow + Barlow Condensed (engraved labels, uppercase) + JetBrains Mono readouts.
- **Surfaces.** Brushed panels, bevel edges, screw details (subtle SVG), engraved label plates.
- **Motion.** Mechanical: 80–120ms snaps; annunciator blink 1.2s (2 flashes then steady; disabled under reduced-motion).
- **Interaction.** Guarded two-step switches for destructive/human-gate actions; toggle switches; breaker-style run controls.
- **Density.** High (control room), organized in bays.
- **Accessibility.** Enormous hit targets; annunciator state also textual (tile label + legend); AA contrast on graphite.
- **Moodboard.** A power-plant panel wall; amber backlit tiles; DIN labels; a guarded red switch under a flip cover.

### 05 · Cybernetic Glass Architecture — *Vitreous Systems*

- **Philosophy.** Depth as hierarchy. Authority, execution and evidence float in layered space — calm glass, precise light.
- **Experience.** Understanding containment: what the sandbox encloses is spatially enclosed; related panels sit near each other in depth.
- **References.** Glassmorphism discipline (interface-styles: one atmosphere moment, WCAG-checked blur); Apple/Figma pinned choreography; spatial figure/ground (composition).
- **Composition.** Three depth layers — ambient field, working surface, focused inspector. Dock summons zones; panels rise on focus.
- **Navigation.** Floating dock (bottom center) + contextual popovers.
- **Color.** Deep space `#0A0F1E`, aurora teal `#2DD4BF`, frost white text plates, restrained violet `#A78BFA` as atmosphere only.
- **Typography.** Outfit (geometric, generous tracking) + DM Mono digests.
- **Surfaces.** `backdrop-filter: blur(16px) saturate(1.4)` glass, 1px light edges (rgba white 8–14%), soft depth shadows; text always on its own lit plate.
- **Motion.** 250ms scale+parallax depth transitions; slow ambient drift (60s loop, pauses off-screen + reduced-motion).
- **Interaction.** Dock summon; panel focus (clicked panel rises, others recede); hover parallax (≤4px, reduced-motion off).
- **Density.** Medium — spatial calm; detail lives in the focused inspector.
- **Accessibility.** Every glass plate passes AA against its *actual composited* background (solid fallback under `backdrop-filter` unsupported); focus rings glow.
- **Moodboard.** Frosted instrument glass over a night ocean; Apple visionOS panels; a depth-of-field photograph of a control desk.

### 06 · Neo-Brutalist Engineering — *HAUPTPUNKT*

- **Philosophy.** Raw honesty as style. Hard edges, loud type, oversized states — an interface that refuses to whisper.
- **Experience.** Nothing subtle: a denial is a wall; a verified bundle is a yellow slab; unknown is a pink hazard you cannot unsee.
- **References.** Neo-brutalism implementation rules (2–4px borders, 6px offset shadows, hover = shadow grows); Von Restorff isolation; Superlist managed maximalism.
- **Composition.** Broken grid: an oversized status panel dominates each view; stickered section labels; a marquee ticker for the event stream.
- **Navigation.** Chunky top tabs with thick underline marker that slams (100ms) between sections.
- **Color.** Bone `#FFFDF5`, signal black `#0D0D0D`, acid yellow `#F5F749` (verified/clear), hard pink `#FF5D8F` (unknown/hazard), cobalt blue (info).
- **Typography.** Archivo Black display (poster scale, uppercase, tight leading) + Space Grotesk body + mono for hashes.
- **Surfaces.** Flat color; 3px black borders; 6px hard offset shadows; stickers and tape marks as status carriers.
- **Motion.** 100ms snaps; shadow-grow hovers (+2px/+2px offset); marquee 30s loop (pauses on hover, static under reduced-motion).
- **Interaction.** Oversized buttons; toggle flips (90ms rotate); sticker reveals on state change.
- **Density.** Loud but sparse — poster hierarchy, few elements, each huge.
- **Accessibility.** Contrast is inherently extreme; focus states are thick dashed outlines; marquee has a static equivalent.
- **Moodboard.** A construction-site notice board; David Carson spreads; a yellow VERIFIED sticker on a crate; Swiss punk posters.

### 07 · Blueprint Engineering World — *Drafting Room 4*

- **Philosophy.** The run as a drawing. Causal chains on a drafting sheet — nodes, boundaries, signals you trace with your eye.
- **Experience.** Understand *why* something happened by following lines: mandate feeds the policy gate; the gate enables execution; execution produces evidence; evidence feeds verification.
- **References.** Blueprint grid + dimension marks (texture vocabulary); diagrams-and-infographics (flow, causal chains, decision trees); Igloo/Lusion interactive-world discipline at product scale.
- **Composition.** Full-bleed SVG canvas on a blueprint grid; nodes = stages/artifacts; capability boundary drawn as an enclosing polygon; inspector drawer opens detail sheets (dimensioned drawings of a step).
- **Navigation.** Canvas toolbar (zoom, fit, trace) + minimap + inspector drawer.
- **Color.** Drafting navy `#0F2A52` ground, sheet blue `#1E4B8E`, linework white `#DCE8F7`, redline `#FF6B6B` for denials/unknowns.
- **Typography.** Roboto Mono technical labels + Caveat handwritten annotations (sparingly — margin notes "observed ≠ mediated").
- **Surfaces.** Flat sheet; grid lines; dimension marks; title block in the corner (run metadata as a drawing title block).
- **Motion.** Signal pulses travel edges (900ms loop, staggered); node selection eases 200ms; reduced-motion = static edge highlights.
- **Interaction.** Pan/zoom (buttons + drag); node select → inspector; hover edge → highlight whole causal path; alternate runs load as separate sheets.
- **Density.** Sparse canvas; dense detail sheets.
- **Accessibility.** Full keyboard node navigation (tab through nodes, arrows to traverse edges); every node's data also in the inspector as text; canvas has textual alternative summary.
- **Moodboard.** A cyanotype blueprint with white linework; an engineering title block; red-pen corrections; hand-written margin notes on a drawing.

### 08 · Modernist Minimalism — *Stille*

- **Philosophy.** Almost nothing, exactly right. Hierarchy by whitespace and weight — the quiet evidence room.
- **Experience.** The product reduced to its sentences: a list of runs, a run's facts, an evidence page you could print. The interface disappears.
- **References.** Minimalism decision table (premium/calm/trustworthy); Notion/Family quiet frames; progressive disclosure laws.
- **Composition.** Single column, ~640–720px; hairline dividers; five flat collections; detail pages with generous top whitespace.
- **Navigation.** Breadcrumb + ⌘K command list; almost no visible chrome (the visible nav is a small set of text links).
- **Color.** Gallery white `#FFFFFF`, near-black `#171717`, signal blue `#2B5CE6` (interactive only), fog `#F4F4F2` (hover states).
- **Typography.** Instrument Sans (400/500/600) + Instrument Serif italic exactly once per view (the human note: "Unknown is not failure.").
- **Surfaces.** None — content directly on the page; the only boxes are the ⌘K palette and one dialog.
- **Motion.** 180ms gentle fades; list rows settle 40ms staggered (max 6 rows).
- **Interaction.** Keyboard-first (j/k or arrows, enter to open, esc to close); inline expand for evidence rows; ⌘K switcher.
- **Density.** Low — museum quiet; numbers allowed to be large when they're the point.
- **Accessibility.** The quietest interface is the most screen-reader-friendly: semantic lists, headings, aria-live for ⌘K; focus ring is the only strong visual.
- **Moodboard.** A gallery wall with one print; Dieter Rams' workshop; a single blue line in a field of white; the back of a Swiss catalog.

### 09 · Retro-Futurist Terminal — *Phosphor Bureau*

- **Philosophy.** Phosphor professionalism. An amber CRT operating system with today's information design — warm glass, modern discipline.
- **Experience.** A serious instrument from a better 1985: boot chime-less startup, TUI panes, a command line that actually works.
- **References.** Retro-futurism texture branch + terminal-native interfaces; Vercel mono accents; phosphor persistence done tastefully.
- **Composition.** Full-screen CRT frame (bezel + scanlines ≤4% + vignette); tiled TUI panes (status board, event log, inspector); status bar with clock and mode.
- **Navigation.** Function keys F1–F5 (clickable too) + real command line (`open run-7f3a2c`, `verify`, `help`, `clear`).
- **Color.** Phosphor amber `#FFB000` on gunmetal `#120D08`; green `#33FF66` reserved for pass/verified; dim amber for chrome.
- **Typography.** VT323 for display/headers (large sizes only) + Space Mono body/data.
- **Surfaces.** Bevelled TUI panes (2px borders, corner notches); scanline overlay; glow on cursor + active pane only.
- **Motion.** Typewriter event stream (staggered 20ms); cursor blink 1.06s; verification completes with one phosphor bloom (300ms); reduced-motion = instant text, no blink.
- **Interaction.** Command line with history; F-key tabs; j/k row selection in panes; every pane selectable.
- **Density.** High — terminal.
- **Accessibility.** VT323 only at large sizes (else Space Mono); amber-on-gunmetal AA-checked; scanlines disabled under reduced-motion; full keyboard by design.
- **Moodboard.** An amber VT220 in a dark lab; WarGames workstations; a green-phosphor boot screen; beige bezels and function-key caps.

### 10 · Warm Tactile Workspace — *Møbel & Mål*

- **Philosophy.** A calm desk for careful review. Warm neutrals, soft depth, comfortable density — evidence you want to sit with.
- **Experience.** Reviewing agent work should feel like careful paperwork at a good desk, not incident response. Pinned notes for attention; folders for bundles; paper sheets for runs.
- **References.** Notion warm-neutrality + colour-on-meaning; Arc's warmth kept even in errors; tactile texture techniques.
- **Composition.** Desk metaphor, restrained: a desk-mat background; runs as paper sheets (stacked, slightly rotated ±0.4deg); attention items as pinned notes; evidence bundle as a folder that opens.
- **Navigation.** Segmented "spaces" pill bar (Desk / Runs / Evidence / Recovery / Authority).
- **Color.** Warm sand `#F3EEE7`, walnut ink `#4A3F35`, sage `#7C9070` (verified/clear), clay `#C97B5D` (attention/denied).
- **Typography.** Source Serif 4 headings + Nunito Sans body (both warm).
- **Surfaces.** Paper cards with soft low shadows (0 2px 8px rgba(74,63,53,.12)); felt desk mat; washi-tape accents on pinned notes.
- **Motion.** Soft springs (220ms cubic-bezier(.3,1.4,.4,1) on lifts); card flips 400ms; nothing bounces twice.
- **Interaction.** Pin/unpin attention notes; open folder (flip) for bundles; card lifts on hover; drag-feel reorder of pinned notes (subtle, keyboard alternative present).
- **Density.** Comfortable — more than minimal, less than a console.
- **Accessibility.** AA on sand/walnut (≈9:1); rotation disabled under reduced-motion; pin actions keyboard-accessible.
- **Moodboard.** A wooden desk with cream paper and sage ink; a linen pinboard; Muji stationery; morning light on a manuscript.

## 4. Diversity matrix (the pass/fail test)

| Dimension | 01 | 02 | 03 | 04 | 05 | 06 | 07 | 08 | 09 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| Navigation | Masthead chapters | Icon rail + ⌘K | Book TOC ribbon | Panel buttons | Floating dock | Chunky tabs | Canvas toolbar | Breadcrumb + ⌘K | F-keys + CLI | Spaces pills |
| IA | Broadsheet sections | Console zones | Dossier chapters | Panel bays | Spatial zones | Status blocks | Causal graph | List → detail | TUI panes | Desk rooms |
| Layout | 12-col grid | 3-col console | Reading column + margin | Bays + gauges | Depth layers | Broken grid | Full-bleed canvas | Single column | Tiled CRT panes | Card stacks |
| Typography | Inter strict | Plex Sans/Mono | Fraunces + Source Sans | Barlow Cond + JetBrains | Outfit + DM Mono | Archivo Black + Grotesk | Roboto Mono + Caveat | Instrument pair | VT323 + Space Mono | Source Serif + Nunito |
| Color | Paper/ink/red | Black/cyan status | Paper/oxblood | Graphite/amber | Space/teal | Bone/acid/pink | Navy/white linework | White/blue | Amber/green | Sand/sage/clay |
| Surfaces | Flat + rules | Dark layers | Paper + stamps | Metal panels | Glass | Hard shadows | Drafting sheet | None | CRT glass | Soft paper |
| Data-viz | Ruled tables | Sparklines/LEDs | Typographic tables | Gauges/tiles | Depth timelines | Oversized numerals | Node graph | Numeric lists | ASCII bars | Warm meters |
| Density | High | Very high | Medium | High | Medium | Sparse-loud | Canvas/dense | Low | High | Comfortable |
| Motion | 150ms precise | Telemetry pulses | Page turns | Mechanical snaps | Depth parallax | 100ms snaps | Signal flow | Quiet fades | Typewriter | Soft springs |
| Interaction | Table drill-down | Pin + filter | Footnotes + stamps | Guarded switches | Dock + focus | Big buttons | Pan/zoom + trace | Keyboard-first | CLI + j/k | Pin + flip |

**Pass condition:** no two concepts share a navigation model, layout system, typographic voice, surface treatment or motion language. Several concepts reject the conventional dashboard outright: 03 is document-first, 07 is canvas-first, 09 is terminal-first, 05 is space-first, 10 is desk-first.

## 5. Moodboards

Each concept's moodboard is materialized three ways: (1) the **written moodboard** above (palette, type, composition, motion storyboard); (2) the **gallery brief drawer** (palette chips with hex, type system, ten system dimensions, research lineage); (3) the **preview tile** — an original, code-drawn artwork in each concept's language (`PreviewTile` export), which doubles as the gallery card artwork. Concepts that failed the "genuinely unique?" check at moodboard stage were re-briefed before implementation (e.g. an early "second minimal concept" was rejected as a sibling of 08 and re-briefed into the Industrial Control Room).

## 6. Decision log

- **Stack:** Vite + React + TS, no UI framework, no chart/animation libraries — each concept hand-builds its system (the anti-homogenization rule: shared components would force a shared look). Code-split per concept.
- **Data:** one seeded scenario module, typed against the runtime's real vocabulary; concepts may transform but never contradict it.
- **Fonts:** self-hosted via @fontsource (OFL), weight-subset imports; every concept a distinct pairing.
- **Mock honesty:** every concept renders a persistent "design concept · mock data" marker; verification demos animate *simulated* checks and say so.
- **Backend untouched:** nothing outside `design-lab/` and `docs/design-exploration/` was modified.
