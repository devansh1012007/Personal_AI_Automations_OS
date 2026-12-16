# PAA Design Exploration — Twenty Design Directions

**Branch:** `feat/paa-web-gui-design-exploration`
**Companion docs:** `REFERENCE_RESEARCH.md` (research manifest) · `DESIGN_COMPARISON.md` (matrix) · `QA_RESULTS.md` · `INDEPENDENT_REVIEW.md`
**Implementation:** `/design-lab` (Vite + React + TS; twenty lazy-loaded concepts; shared seeded data in `src/data/scenario.ts`)

> **Wave 2 (concepts 11–20).** The first ten directions shipped and were reviewed. The client then asked for ten more — opened by two directions requested directly: **a conversational chat interface** (11) and **a calm ambient agent** (12). Eight further philosophies were selected against the same diversity test, with the added constraint that none may repeat a wave-1 navigation model, layout system, surface treatment or motion language. Wave 2 briefs live in §3b; the wave-2 matrix in §4b.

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

## 3. The ten briefs (wave 1)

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

## 3b. The ten wave-2 briefs

> Same contract format, same shared semantics, same honesty floor. New in wave 2: two concepts answer the client's direct asks — 11 is the chat interface, 12 is the ambient agent — and all ten must clear the diversity test *against wave 1 as well as each other* (no repeated navigation model, layout system, typographic voice, surface treatment or motion language).

### 11 · Conversational Ledger — *Thread & Turn* — the chat interface

- **Philosophy.** The runtime as a conversation you can audit. Every proposal, denial and proof arrives as a message with its evidence attached — the transcript is the interface, and the ledger is the transcript.
- **Experience.** A three-pane messenger: thread rail (one thread per run + ambient digest threads), transcript, and a context drawer that follows the conversation. Tool calls arrive as cards with digests; the denial is a refusal card quoting the exact rule; verification lands as a sealed card with all seven checks; approvals are interactive messages.
- **References.** Conversation-as-interface turn-taking patterns (`ui-ux/interaction-design.md`); the taste library's chat fragment (message anatomy, sealed cards, composer); progressive disclosure inside message cards (`ux-psychology/design-laws.md`).
- **Composition.** Threads / transcript / context; message types: user turns, agent turns (each citing event ids), policy divider cards, tool-call cards, the refusal card, the sealed verification card, approval request cards, quiet-hours fold card.
- **Navigation.** Thread rail + presence orb (idle / executing / awaiting human) + context drawer.
- **Color.** Paper `#F5F4F0`, inkwell `#1B1C20`, agent teal `#0E8F8F`, denial brick `#B4472F`.
- **Typography.** Manrope for conversation; JetBrains Mono for digests, event ids, timestamps.
- **Surfaces.** Chat bubbles (one flat corner side), sealed evidence cards, tape-sealed verdicts; hairline separators; shadows only under composer and dialogs.
- **Motion.** Message rise 180ms; typing dots 600ms (instant under reduced motion); seal stamp 320ms once in view.
- **Interaction.** Canned turns ("show me the diff", "why was run-91bd0e denied?") + free typing answered from seeded data with an honest fallback; inline approvals that flip to decided; expandable cards; digest inspect; thread switching; unread dots.
- **Density.** Comfortable — conversational rhythm.
- **Accessibility.** Transcript is a `role="log"` region with `aria-live="polite"`; composer is a real labelled form; drawer and dialogs trap focus; keyboard thread navigation.
- **Moodboard.** iMessage discipline meets a trading terminal; a wax seal on a receipt; teal agent turns on paper; a quiet-hours notification fold.

### 12 · Ambient Agent — *Periphery Works* — the ambient agent

- **Philosophy.** The agent lives at the edge of your attention. Calm technology for authority: quiet by default, glanceable in passing, loud only when policy needs a human.
- **Experience.** A room, not a dashboard: a large ambient header (paused seeded clock, a slowly breathing presence orb, one sentence of state), then dim periphery tiles that brighten as you approach. The attention queue is the single loud element — amber, never more than three items.
- **References.** Mark Weiser calm technology — periphery and center (`history/design-philosophies.md`); von Restorff isolation for the one loud queue (`ux-psychology/design-laws.md`); glanceable information design (`information-design/information-hierarchy.md`).
- **Composition.** Rooms: the Room (overview), the Wall (executions as a horizon timeline), the Shelf (bundles as books you pick up), the Bench (recovery as a repair job), the House Rules (policy placards).
- **Navigation.** Ambient header + quiet room switcher.
- **Color.** Dusk `#11141B`, wainscot `#1B2029`, mist `#8B95A8`, emberglo amber `#FFA85C` reserved for human attention only.
- **Typography.** Figtree light at large sizes; quiet small caps; Spline Sans Mono data.
- **Surfaces.** Soft-glow tiles on matte room walls; no borders; whitespace is the material.
- **Motion.** Two speeds only: 4–8s breathing presence and 240ms approach brightening; everything else instant. Reduced motion freezes the breath into a static glow.
- **Interaction.** Approach-to-focus tiles (hover AND focus-within); book pickup with reading overlay; bench decisions; digest inspect.
- **Density.** Low — calm.
- **Accessibility.** Tiles are real buttons with soft focus rings; the SVG horizon has per-run aria-labels and focusable run buttons; reading overlay traps focus; body text at AA on dusk.
- **Moodboard.** A dark smart-home display at night; Teenage Engineering restraint; one amber lamp in a quiet room; a museum vitrine.

### 13 · Bento Grid OS — *Box & Crumb*

- **Philosophy.** Everything is a tile you can rearrange in your head. Bento modularity: rounded cells, generous fill, one fact per box — playfulness with an honest spine.
- **Experience.** A mosaic of rounded tiles (run tiles with phase rings, a policy tile that flips, a ledger tile streaming hash rows, a budget tile) that filters by category chips and opens full-record bottom sheets. Focus mode dims every tile that is not the selected run's.
- **References.** Modular grid systems (`layout/grid-systems.md`); Gestalt common region (`foundations/gestalt-and-perception.md`); Apple-keynote bento discipline and Superlist playfulness (`inspiration/websites`).
- **Composition.** 6-column mosaic (2/3/4/6-col spans) reflowing to 1 column; every tile exactly one fact or one action; bottom sheets for depth.
- **Navigation.** Category chips + focus mode; the tiles are the map.
- **Color.** Oat cream `#FAF7F2`, espresso `#221E1A`, tangerine `#F97316`, pool blue `#3B82F6`.
- **Typography.** Plus Jakarta Sans with chunky numerals; Fira Code digests.
- **Surfaces.** Soft tiles: 1px inner highlight, 16–20px radius, no harsh shadows; layered sheets.
- **Motion.** 200ms pop-and-settle (`cubic-bezier(0.2, 0.8, 0.2, 1)`); tiles never bounce; reduced motion pops instantly.
- **Interaction.** Tile tap → bottom sheet (focus trap, Esc); chip filters; focus dimming; flip tiles; ring draws.
- **Density.** Medium — mosaic rhythm.
- **Accessibility.** Flip tiles carry aria-pressed/aria-expanded; phase rings have text fallbacks; diff regions are labelled scroll regions.
- **Moodboard.** An Apple event slide; a neatly packed lunchbox; Doshi Levien tile proportions; a wall of friendly widgets.

### 14 · Morning Broadsheet — *The Ledger Gazette*

- **Philosophy.** The agent files its work as the morning paper. Broadsheet journalism for evidence: masthead, columns, rules of ink — read it with coffee, keep the receipt.
- **Experience.** "THE LEDGER GAZETTE — Trust the work, not the summary": the primary run is the lead story above the fold; the denial is a crime brief; the interruption is a correction; the incomplete bundle is a story with named gaps; the unknown waits in "Awaiting the Editor". Evidence renders as Exhibits; policy rules are the classifieds.
- **References.** Editorial multipage systems (`typography/editorial-design.md`); newspaper period textures (`visual-styles/texture-and-period-styles.md`); certificates-and-documents authority (`applications/certificates-and-documents.md`).
- **Composition.** 4–5 justified columns with column rules, drop caps, deck headlines, bylines credited to THE RULE TABLE; halftone plates as CSS patterns; a visible fold line.
- **Navigation.** Newspaper section strip: Front Page / Runs / Exhibits / Corrections / Classifieds.
- **Color.** Newsprint `#F2EFE6`, press ink `#1B1812`, stamp red `#B3382C` (one spot color), halftone grey.
- **Typography.** Playfair Display masthead and headlines; Newsreader justified body with drop caps; IBM Plex Mono agate data.
- **Surfaces.** Paper grain, halftone plates, fold shadow, rubber stamps.
- **Motion.** Page fold 350ms; stamp thump (scale 1.15→1); nothing else moves.
- **Interaction.** Section jumps; exhibit unfold; story → record drawer; reply-coupon decisions with aria-live.
- **Density.** High — broadsheet.
- **Accessibility.** Justified columns keep readable measure; agate never below 11px; ink on newsprint at AA.
- **Moodboard.** A 1960s broadsheet on a cafe table; a red RECEIPT stamp; halftone photos of machinery; agate classified columns.

### 15 · Starship Bridge — *Bridge Station K-7*

- **Philosophy.** Agent authority as a starship bridge. Fictional-but-rigorous FUI: every panel a station, every decision a console — sci-fi spectacle with real information design.
- **Experience.** A central situation table (SVG orbit map: mandate planet, policy gate ring, execution trajectory, evidence belt, verification beacon) flanked by bridge stations — Helm, Tactical, Science, Engineering, Ops. Targeting a run retargets every station: selection is navigation.
- **References.** Sci-fi FUI discipline (`visual-styles/interface-styles.md`); causal diagrams (`information-design/diagrams-and-infographics.md`); continuous vs discrete motion (`motion-and-interaction/motion-principles.md`).
- **Composition.** Angular clipped-corner panels, 1px luminous frames, radar sweep widget, subsystem bars for budget, vector readouts in mono; the denial is a "deflector event" that still quotes the exact rule and risk score.
- **Navigation.** Station bar + situation-table targeting.
- **Color.** Void black `#050A14`, hull steel `#0E1626`, ion cyan `#38E1FF`, warp amber `#FFC155` (alerts only).
- **Typography.** Rajdhani stenciled caps; Share Tech Mono readouts.
- **Surfaces.** Clipped-corner glass panels, luminous 1px frames, reticle overlays.
- **Motion.** 300ms holo sweeps, radar loops, reticle locks, dash-flow on trajectories — all static glow under reduced motion.
- **Interaction.** Table targeting syncs stations; station tabs; flight log with tier chips; repair-order console; digest inspect.
- **Density.** High — cockpit.
- **Accessibility.** Text at ≥4.5:1 on panels; every glyph state carries words; the SVG table has aria summaries and a parallel text alternative list.
- **Moodboard.** An Expanse-grade bridge console; a targeting reticle; the Star Trek TNG engineering wall; a holographic tactics table.

### 16 · Cultivated Runtime — *Greenhouse 9*

- **Philosophy.** Agent work is a garden, not a factory. Runs grow from mandate seeds, evidence is the harvest, policy is the trellis — biophilic calm with horticultural honesty.
- **Experience.** The primary run as a plant in full growth (SVG: seed → sprout → branching → flowering; tool calls as tier-labelled leaves); the denied run as a pruned branch with the rule quoted on the shears tag; the interrupted run as a transplant on the grafting bench; the unknown outcome as an unopened bud, watered and waiting.
- **References.** Biophilic visual languages (`graphic-design/visual-styles.md`); colour psychology of greens (`colour/colour-psychology.md`); metaphor as structure (`ux-psychology/design-laws.md`).
- **Composition.** Beds: Greenhouse (overview), Beds (executions), Harvest (evidence baskets), Grafting (recovery), Trellis (authority); growth rings show budget.
- **Navigation.** Bed tabs styled as garden labels.
- **Color.** Terrarium light `#F1F6EC`, loam `#33392B`, sprout green `#6DA34D`, clay pot `#C08552`.
- **Typography.** Quicksand headings, Karla body, Fira Mono plant tags.
- **Surfaces.** Paper-mâché beds, organic uneven radii, no hard edges; gentle shadows.
- **Motion.** Slow growth (600ms stroke draw-ins), petal opens; no sway under reduced motion.
- **Interaction.** Plant inspect; leaf tooltips (keyboard reachable); harvest unpack; prune story; trellis rules; recovery decisions.
- **Density.** Airy — garden.
- **Accessibility.** SVG diagrams carry aria summaries + visually-hidden alternatives; amber only for attention; AA on light beds.
- **Moodboard.** A greenhouse bench at morning; botanical illustration plates; terracotta tags tied with twine; a gardener's notebook.

### 17 · Soft Instrument — *Atelier Plié*

- **Philosophy.** The runtime as a soft instrument panel. Extruded controls on a single matte field — neumorphism with discipline: one light source, real states, honest data.
- **Experience.** Embossed run dials with status needles, a raised budget gauge, an inset attention groove; authority as a console of physical controls (risk knobs at their real seeded values, read-only and labeled as recorded).
- **References.** Neumorphism rules and pitfalls (`visual-styles/interface-styles.md`); light and shadow (`foundations/elements-of-design.md`); accessible contrast on low-separation surfaces (`accessibility/accessible-colour.md`).
- **Composition.** Single matte field; raised/inset/flat states from ONE top-left light; never cards on cards; every state carries a word.
- **Navigation.** Embossed tab rail of raised pills.
- **Color.** Matte greige `#E8E4DD`, espresso ink `#3B3733`, lavender `#8E7CC3` (mediated), coral `#E5836B` (denied/attention); darkened text variants for AA.
- **Typography.** Poppins labels; Ubuntu Mono readouts.
- **Surfaces.** Extruded and inset soft shadows only; no borders.
- **Motion.** 150ms soft presses; 600ms dial ease-outs; nothing decorative.
- **Interaction.** Dial press → the run's console; knob/slider/toggle physicality (concept-only controls honestly labeled); tool-call search; digest inspect; recovery buttons.
- **Density.** Low-medium — instrument spacing.
- **Accessibility.** The core neumorphism risk is answered head-on: text always at full ink on the flat field, focus rings 2px espresso, states always worded.
- **Moodboard.** A synth panel in a studio; a wall of soft push buttons; a ceramic switch plate; morning light from one window.

### 18 · Agent Metropolis — *Bureau of Blocks*

- **Philosophy.** The runtime is a city you survey. Runs are buildings, policy is zoning, evidence is the records hall — an isometric metropolis of agent work.
- **Experience.** A hand-authored isometric city: building height = duration, lit windows = phases done, sandbox fences around active builds, the event ledger as a tram line with numbered stops (hover a stop to read its event); the denied run is a stopped excavator with a zoning notice; the unknown is a fogged building, "survey pending".
- **References.** Isometric and spatial diagram systems (`information-design/diagrams-and-infographics.md`); wayfinding (`ui-ux/information-architecture.md`); von Restorff landmark (`ux-psychology/design-laws.md`).
- **Composition.** Districts: Automation Quarter, Civic Center (City Hall = the deterministic policy engine), Archives (Records Hall floor plan), Repair Works, Permit Desk; camera pans and zooms; clicking a building opens its permit file.
- **Navigation.** City canvas + district jumps + permit drawer.
- **Color.** Skyline light `#E9EEF4`, graphite `#2B2F36`, zoning orange `#E8842C`, tram teal `#2FA5A0`.
- **Typography.** Chakra Petch signage; Martian Mono data plates.
- **Surfaces.** Isometric blocks, flat 2–3-tone facades, lit windows, dashed fences, fog volumes.
- **Motion.** Tram glide 24s, slow crane turns, 250ms camera eases; static under reduced motion.
- **Interaction.** Pan/zoom; building → permit file; tram stop hover/click; district filters; notice pin quoting the exact rule.
- **Density.** Medium city, dense records.
- **Accessibility.** Buildings are SVG `role="button"` groups with keyboard support; a visually-hidden text nav mirrors the city; signage plates are sized to their text (measured, not estimated).
- **Moodboard.** A model railway city; a zoning map with pins; Monument Valley lithographs; a tram line at dusk.

### 19 · Liquid States — *Mercury Studio*

- **Philosophy.** Evidence has states, and states should flow. A liquid-chrome interface where runs are blobs of mercury that merge, settle and harden — physics as hierarchy.
- **Experience.** The Pool holds one blob per run: executing ripples, committed settles into still discs, the denied splits off and hardens into a flat shard (a denial is a hard boundary, physically), the unknown is a suspended motionless droplet. Selecting a blob raises it into a crisp lens panel where the same facts are typeset solid.
- **References.** Motion principles — physics and personality (`motion-and-interaction/motion-principles.md`); microinteractions (`motion-and-interaction/microinteractions.md`); material aesthetics with discipline (`graphic-design/visual-styles.md`).
- **Composition.** Areas: Pool, Stream (the event chain as flowing mercury), Assay (the bundle as a sample being assayed), Settle (sediment layers of recovery), Vessel (policy as the container that shapes the liquid).
- **Navigation.** Material state selector + lens panel.
- **Color.** Deep slate `#14171C`, mercury silver `#C9D3DC`, chrome white `#F4F8FB`, molten copper `#E08D5A` (attention/unknown only).
- **Typography.** Sora light, wide tracking; Space Mono digests.
- **Surfaces.** Gooey SVG liquid chrome (blur + contrast filters); solid type plates — text never sits on the fluid.
- **Motion.** 300ms gooey morphs, hover ripples, one settling animation on first render; every blob renders settled under reduced motion.
- **Interaction.** Blob select → lens (Esc, focus return); stream beads with detail popovers; cuvette inspection; sediment layers; decision buttons.
- **Density.** Low canvas, medium plates.
- **Accessibility.** Blobs are focusable `role="button"` SVG groups with aria-labels; a visually-hidden parallel list; AA plates.
- **Moodboard.** Mercury beads on slate; a chrome pitcher; lava-lamp calm; an assay burette over a sample tray.

### 20 · Trust Arcade — *Cabinet 20*

- **Philosophy.** Trust is earned one quest at a time. A 16-bit arcade OS where runs are quests, evidence is loot, policy is the rulebook — pixel nostalgia with absolute honesty underneath.
- **Experience.** The Quest Log lists runs as quests (CLEARED / REFUSED / PAUSED / INCOMPLETE / GLITCHED — "XP for evidence, not for effort"); the Battle Log renders tool calls with tier tags and the denial as "A WILD PROPOSAL APPEARED — THE RULE TABLE SAID NO"; the Inventory shows bundle sections with rarity frames where rarity = evidence tier; the Continue screen demands a checkpoint to resume ("nothing re-runs without a human"); the unknown is a GLITCHED quest — static, not game-over.
- **References.** Pixel art period styles (`visual-styles/texture-and-period-styles.md`); game UI patterns (`ui-ux/ui-fundamentals.md`); playful surfaces with a sober core — Superlist (`inspiration/websites`).
- **Composition.** A centered cabinet frame on void navy; dialogue boxes, HUD bars, quest cards and inventory grids on an 8px grid.
- **Navigation.** Menu-bar quests + cursor-hand selector.
- **Color.** Void navy `#1A1C2C`, coin gold `#FFCD75`, slime green `#38B764`, HP red `#B13E53`; unknown is a desaturated gold, never red.
- **Typography.** Press Start 2P headings (tiny, tracked); Pixelify Sans body at 16px+.
- **Surfaces.** Pixel tiles, 4px chunky borders, dithered fills; square corners only.
- **Motion.** 4-frame idle bounces, typewriter dialogue (skippable; instant under reduced motion), one-shot decision flashes; everything steps, nothing tweens.
- **Interaction.** Dialogue choices; inventory grid with keyboard cursor; item detail; checkpoint resume; battle-log filter.
- **Density.** Game-readable — chunky and legible.
- **Accessibility.** Pixel-font risk answered: body copy ≥16px, line-height 1.6+, all states worded, chunky focus outlines, AA-verified palette.
- **Moodboard.** A lit arcade cabinet in a dark room; an NES quest log; a CRT-free clean pixel screen; a coin-op continues screen.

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

## 4b. Diversity matrix — wave 2 (concepts 11–20, tested against wave 1 too)

| Dimension | 11 | 12 | 13 | 14 | 15 | 16 | 17 | 18 | 19 | 20 |
|---|---|---|---|---|---|---|---|---|---|---|
| Navigation | Thread rail + presence orb | Ambient rooms | Category chips + tiles | Newspaper sections | Station targeting | Bed tabs | Embossed pills | City camera + districts | State selector + lens | Menu bar + cursor |
| IA | Threads per run + ambient digests | Rooms; one attention queue | One fact per tile + sheets | Stories / exhibits / classifieds | Bridge stations around a table | Plantings / harvest / trellis | Instrument cluster | Districts + permit files | Blob states / stream / vessel | Quest / battle / inventory |
| Layout | Three-pane messenger | Ambient header + tile field | Bento mosaic | Justified columns + fold | Cockpit frame + orbit map | Garden beds + SVG growth | Single matte field | Isometric canvas + interiors | Blob canvas + plates | Cabinet frames + 8px grid |
| Typography | Manrope + JetBrains | Figtree + Spline Sans Mono | Jakarta + Fira Code | Playfair + Newsreader + Plex Mono | Rajdhani + Share Tech | Quicksand + Karla + Fira | Poppins + Ubuntu Mono | Chakra Petch + Martian Mono | Sora + Space Mono | Press Start 2P + Pixelify |
| Color | Paper/teal/brick | Dusk/amber-only-attention | Oat/tangerine/pool | Newsprint/stamp red | Void/cyan/amber | Terrarium/sprout/clay | Greige/lavender/coral | Skyline/orange/teal | Slate/mercury/copper | Navy/gold/green/red |
| Surfaces | Bubbles + sealed cards | Soft-glow tiles, borderless | Rounded tiles + sheets | Paper grain + halftone | Clipped glass + glow | Organic beds | Extruded/inset shadows | Iso blocks + lit windows | Gooey chrome + plates | Pixel tiles + dither |
| Data-viz | Message cards + seals | Horizon timeline | Phase rings + hash stream | Halftone charts + exhibits | Orbit map + subsystem bars | Growth diagrams + baskets | Dials + gauges | Building heights + tram ledger | Blob morphs + sediment | HP/XP bars + inventory |
| Density | Comfortable | Low — calm | Medium | High | High | Airy | Low-medium | Medium/dense | Low/medium | Chunky
| Motion | Rise + typing + stamp | 4–8s breath + approach | Pop-and-settle | Fold + stamp thump | Sweeps + radar + locks | Slow growth | Soft presses | Tram + camera eases | Gooey morphs | 4-frame steps + typewriter |
| Interaction | Turns + inline approvals | Approach + pickup | Sheets + focus mode | Coupons + exhibits | Retargeting stations | Leaf tooltips + unpack | Knobs + dial press | Pan/zoom + permits | Blob lens + beads | Choices + cursor grid |

**Wave-2 pass condition:** every cell above must also differ from its wave-1 counterparts — the chat (11) replaces dashboards with a transcript; the ambient room (12) replaces density with periphery; 13's mosaic, 14's newsprint, 15's diegetic bridge, 16's garden, 17's single-field instruments, 18's isometric city, 19's fluid physics and 20's 8-bit grammar each answer "what should an evidence runtime feel like?" with a different thesis.

## 5. Moodboards

Each concept's moodboard is materialized three ways: (1) the **written moodboard** above (palette, type, composition, motion storyboard); (2) the **gallery brief drawer** (palette chips with hex, type system, ten system dimensions, research lineage); (3) the **preview tile** — an original, code-drawn artwork in each concept's language (`PreviewTile` export), which doubles as the gallery card artwork. Concepts that failed the "genuinely unique?" check at moodboard stage were re-briefed before implementation (e.g. an early "second minimal concept" was rejected as a sibling of 08 and re-briefed into the Industrial Control Room).

## 6. Decision log

- **Stack:** Vite + React + TS, no UI framework, no chart/animation libraries — each concept hand-builds its system (the anti-homogenization rule: shared components would force a shared look). Code-split per concept.
- **Data:** one seeded scenario module, typed against the runtime's real vocabulary; concepts may transform but never contradict it.
- **Fonts:** self-hosted via @fontsource (OFL), weight-subset imports; every concept a distinct pairing.
- **Mock honesty:** every concept renders a persistent "design concept · mock data" marker; verification demos animate *simulated* checks and say so.
- **Backend untouched:** nothing outside `design-lab/` and `docs/design-exploration/` was modified.
- **Wave 2 (11–20):** same stack, same data, same rules — plus: the chat concept's free-text composer answers only from seeded data with an honest fallback (no simulated model); the ambient concept's clock is a *paused* seeded clock, labeled as such; the arcade's typewriter is skippable and instant under reduced motion; the city's signage plates are sized to their text (measured, not estimated) after a measured 4–6px overflow was caught in QA.
