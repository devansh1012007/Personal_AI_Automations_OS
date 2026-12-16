// ─────────────────────────────────────────────────────────────────────────────
// Concept registry — the ten independent art directions.
//
// Every concept entry is a self-contained design brief. The metadata here
// drives the gallery cards, the brief drawers and the comparison matrix.
// The component + previewTile are lazy-loaded from the concept's own
// directory — each one an independent visual system (own tokens, fonts,
// components, motion). Only the mock domain data (src/data) is shared.
// ─────────────────────────────────────────────────────────────────────────────

import { lazy, type ComponentType, type LazyExoticComponent } from 'react'

export interface ConceptDimensions {
  navigation: string
  informationArchitecture: string
  layout: string
  typography: string
  color: string
  surfaces: string
  dataVisualization: string
  density: string
  motion: string
  interaction: string
}

export interface ConceptMeta {
  num: string
  slug: string            // route slug under /design-lab/
  name: string
  studio: string          // fictional studio identity for the exhibit
  philosophy: string      // 1–2 sentences
  brief: string           // longer paragraph for the brief drawer
  references: string[]    // research-informed references (principles, not pixels)
  palette: { name: string; hex: string }[]
  typeSystem: string
  dimensions: ConceptDimensions
  component: LazyExoticComponent<ComponentType>
  previewTile: LazyExoticComponent<ComponentType>
}

const lazyConcept = (dir: string) => lazy(() => import(`../concepts/${dir}/index.tsx`))
const lazyTile = (dir: string) =>
  lazy(() => import(`../concepts/${dir}/index.tsx`).then((m) => ({ default: m.PreviewTile })))

export const CONCEPTS: ConceptMeta[] = [
  {
    num: '01',
    slug: '01-swiss-precision',
    name: 'Swiss Precision',
    studio: 'Atelier Grid',
    philosophy:
      'Order in service of content. A light engineering product set on a strict mathematical grid — flush-left grotesque, hairline rules, and one restrained red.',
    brief:
      'The evidence runtime as International Typographic Style: an engineering broadsheet. Every surface obeys a 12-column grid with a baseline rhythm; information is arranged, never decorated. Verification states are carried by typography and position, with Swiss red reserved for the few facts that matter (denials, unknowns). The Overview is a ruled index; an execution is a numbered chapter; the evidence report is a typeset document. Motion is nearly invisible — 150ms, precise, honest.',
    references: [
      'Müller-Brockmann grid discipline (typography/grid-systems.md)',
      'Vercel monochrome type-first hierarchy (inspiration/websites)',
      'GOV.UK-style "content is the design" restraint (references/case-studies.md)',
    ],
    palette: [
      { name: 'Paper', hex: '#FCFCFA' },
      { name: 'Ink', hex: '#141414' },
      { name: 'Swiss Red', hex: '#E30613' },
      { name: 'Rule Grey', hex: '#D8D8D4' },
    ],
    typeSystem: 'Inter — strict modular scale, flush-left, tabular numerals',
    dimensions: {
      navigation: 'Numbered masthead chapters over a ruled index',
      informationArchitecture: 'Broadsheet sections: Overview / Executions / Evidence / Recovery / Authority as numbered chapters',
      layout: '12-column Müller-Brockmann grid, baseline rhythm, tabular data blocks',
      typography: 'Inter, strict scale, flush-left ragged-right, tabular numerals',
      color: 'Paper white, ink black, Swiss red accents only',
      surfaces: 'Flat paper, hairline rules, zero shadows',
      dataVisualization: 'Ruled tables, inline sparkbars, phase strip',
      density: 'High — broadsheet data density',
      motion: '150ms precision fades and translations',
      interaction: 'Index → row → dossier drill-down, keyboard-first',
    },
    component: lazyConcept('c01-swiss'),
    previewTile: lazyTile('c01-swiss'),
  },
  {
    num: '02',
    slug: '02-observability-cockpit',
    name: 'Dark Observability Cockpit',
    studio: 'Night Console Works',
    philosophy:
      'Operational control at 03:00. Dense but calm telemetry where status colour is the only saturation and every event is one glance away.',
    brief:
      'PAA as a mission console: a three-zone operations room with a fleet map, a pinned live event stream, and an inspector. Dark-mode elevation replaces whitespace (the Linear pattern): layers of near-black panels with 1px lit edges. Telemetry is continuous — the event stream ticks, state LEDs breathe, the timeline scrubs. The operator\'s mental model is "watch, pin, decide": filter-as-you-type, click-to-pin events, and a command palette for everything.',
    references: [
      'Linear dark elevation/glow as the dark equivalent of whitespace (inspiration/websites)',
      'Status-colour semantics + changelog-as-proof (Linear, Vercel entries)',
      'Observability dashboards routing (ui-ux, forms-and-data-display)',
    ],
    palette: [
      { name: 'Cockpit Black', hex: '#0B0E11' },
      { name: 'Slate Panel', hex: '#151A20' },
      { name: 'Cyan Signal', hex: '#22D3EE' },
      { name: 'Alert Red', hex: '#F87171' },
    ],
    typeSystem: 'IBM Plex Sans + IBM Plex Mono for all data',
    dimensions: {
      navigation: 'Slim icon rail + contextual tab strip + ⌘K command palette',
      informationArchitecture: 'Console zones: fleet overview, live stream, run inspector',
      layout: 'Three-column console grid with a pinned event stream',
      typography: 'IBM Plex Sans UI, IBM Plex Mono data, tight 13px base',
      color: 'Cockpit black layers; cyan/amber/red status only',
      surfaces: 'Layered dark panels, 1px elevation edges, glow accents',
      dataVisualization: 'Live event ticker, timeline scrubber, sparklines, state LEDs',
      density: 'Very high — mission console',
      motion: 'Continuous telemetry pulses, streaming rows, 120ms hovers',
      interaction: 'Click-to-pin events, filter-as-you-type, ⌘K everywhere',
    },
    component: lazyConcept('c02-cockpit'),
    previewTile: lazyTile('c02-cockpit'),
  },
  {
    num: '03',
    slug: '03-evidence-dossier',
    name: 'Editorial Evidence Dossier',
    studio: 'Longform Press',
    philosophy:
      'The evidence report as a designed document. Serif calm, marginalia for annotations, proof composed like longform journalism.',
    brief:
      'PAA as a reviewer\'s dossier: a bound document you read, not a dashboard you scan. The primary run is laid out as a case file with chapters — Mandate, Execution, Diff, Tests, Attestation, Recovery — a table of contents ribbon, footnoted digests, and stamped verdicts. Evidence terminology (Mediated T2 / Observed T1 / Asserted) is typeset like legal text. Page turns are 400ms; the stamp lands when verification completes. The reading experience argues the product\'s thesis: trust the work, not the summary.',
    references: [
      'Ramp editorial fintech — serif-accent pairing, tabular numerals, data as marketing (inspiration/websites)',
      'Editorial multipage systems: columns, running heads, folios (typography/editorial-design.md)',
      'Certificates-and-documents: confer authority, restraint (applications)',
    ],
    palette: [
      { name: 'Warm Paper', hex: '#F7F3EB' },
      { name: 'Manuscript Ink', hex: '#1F1B16' },
      { name: 'Oxblood', hex: '#7A2E2E' },
      { name: 'Pencil Grey', hex: '#8B857B' },
    ],
    typeSystem: 'Fraunces (display serif) + Source Sans 3 (text)',
    dimensions: {
      navigation: 'Book table-of-contents ribbon with chapter bookmarks',
      informationArchitecture: 'Dossier chapters: Mandate, Execution, Diff, Tests, Attestation, Recovery',
      layout: 'Single reading column with marginalia and footnotes',
      typography: 'Fraunces display + Source Sans 3, editorial hierarchy',
      color: 'Warm paper, manuscript ink, oxblood accents',
      surfaces: 'Paper sheets, binding edge, stamped verdicts',
      dataVisualization: 'Typographic tables, callout figures, footnote digests',
      density: 'Medium — readable document',
      motion: 'Page turns (400ms), bookmark slides, stamp landings',
      interaction: 'Reading progress, margin notes, appendix navigation',
    },
    component: lazyConcept('c03-dossier'),
    previewTile: lazyTile('c03-dossier'),
  },
  {
    num: '04',
    slug: '04-industrial-control-room',
    name: 'Industrial Control Room',
    studio: 'Bauer & Schaltwerk',
    philosophy:
      'SCADA discipline for agent authority. Graphite panels, annunciator tiles and guarded switches — states you cannot miss.',
    brief:
      'PAA as an industrial control system: the interface language of power plants and assembly lines, applied to agent authority. Panel bays (Authority, Execution, Evidence, Recovery) are physical stations with engraved labels, bevel edges and screw details. Policy decisions are annunciator tiles — amber for gates, red for denials, lime for clears. Destructive or human-gated actions sit behind guarded two-step switches. Gauges show budget consumption and sandbox pressure. Motion is mechanical: snaps, not fades.',
    references: [
      'Industrial design language + engineering schematics (graphic-design/visual-styles.md)',
      'Annunciator/HMI conventions — state visibility at a glance (information-design)',
      'Neo-brutalist decisiveness without the playfulness (visual-styles/interface-styles.md)',
    ],
    palette: [
      { name: 'Graphite', hex: '#23272B' },
      { name: 'Steel', hex: '#3A4046' },
      { name: 'Amber', hex: '#FFB020' },
      { name: 'Safety Lime', hex: '#9ECE6A' },
    ],
    typeSystem: 'Barlow + Barlow Condensed labels + JetBrains Mono data',
    dimensions: {
      navigation: 'Machine tab strip — physical panel buttons',
      informationArchitecture: 'Panel bays as stations: Authority / Execution / Evidence / Recovery',
      layout: 'Segmented bays, gauge clusters, annunciator walls',
      typography: 'Barlow Condensed engraved labels, JetBrains Mono readouts',
      color: 'Graphite and steel with amber/lime/red annunciators',
      surfaces: 'Brushed panels, bevels, screws, engraved labels',
      dataVisualization: 'Analog gauges, annunciator tiles, strip charts',
      density: 'High — control room',
      motion: 'Mechanical snaps (80–120ms), annunciator blink',
      interaction: 'Panel switches, guarded two-step actions, physical toggles',
    },
    component: lazyConcept('c04-industrial'),
    previewTile: lazyTile('c04-industrial'),
  },
  {
    num: '05',
    slug: '05-glass-architecture',
    name: 'Cybernetic Glass Architecture',
    studio: 'Vitreous Systems',
    philosophy:
      'Depth as hierarchy. Authority, execution and evidence float in layered space — calm glass, precise light, readable every time.',
    brief:
      'PAA as a spatial environment: an ambient depth field (a slow aurora over deep space) with frosted glass panels floating at three depths — ambient context, working surface, focused inspector. Blur is controlled (16px, saturated), text always sits on its own lit plate, and contrast is checked, not assumed. The dock summons zones; panels rise on focus with 250ms depth transitions. This is glassmorphism with engineering discipline: every translucent surface exists to explain a spatial relationship (contained, adjacent, overlapping), never to decorate.',
    references: [
      'Glassmorphism implementation discipline — one atmosphere moment, WCAG-checked (visual-styles/interface-styles.md)',
      'Apple/Figma pinned choreography and consistent light direction (inspiration/websites)',
      'Spatial UI layering (foundations/composition.md — figure/ground)',
    ],
    palette: [
      { name: 'Deep Space', hex: '#0A0F1E' },
      { name: 'Aurora Teal', hex: '#2DD4BF' },
      { name: 'Frost White', hex: '#EAF2FF' },
      { name: 'Signal Violet', hex: '#A78BFA' },
    ],
    typeSystem: 'Outfit (geometric sans) + DM Mono',
    dimensions: {
      navigation: 'Floating dock + contextual popover panels',
      informationArchitecture: 'Spatial canvas: Runs, Evidence and Policy as floating zones',
      layout: 'Layered translucent panels over an ambient depth field',
      typography: 'Outfit with generous tracking; DM Mono for digests',
      color: 'Deep space blues, aurora teal, restrained violet',
      surfaces: 'Backdrop-blur glass, 1px light edges, soft depth shadows',
      dataVisualization: 'Depth-layered timelines, glowing status chips',
      density: 'Medium — spatial calm',
      motion: '250ms scale/parallax depth transitions, gentle drift',
      interaction: 'Dock summon, panel focus, hover parallax',
    },
    component: lazyConcept('c05-glass'),
    previewTile: lazyTile('c05-glass'),
  },
  {
    num: '06',
    slug: '06-neo-brutalist-engineering',
    name: 'Neo-Brutalist Engineering',
    studio: 'HAUPTPUNKT',
    philosophy:
      'Raw honesty as style. Hard edges, loud type, oversized states — an interface that refuses to whisper.',
    brief:
      'PAA as brutalist engineering signage: 3px black borders, 6px offset shadows, acid yellow for VERIFIED, harsh pink for UNKNOWN, huge numerals for the facts that matter. The grid is deliberately broken where hierarchy demands it — a denied action is a wall, not a toast. Every control is oversized and unmistakable; every state change is visible from across the room. Under the noise, the bones are honest: clear hierarchy, real tabular data, and zero decoration that does not encode meaning.',
    references: [
      'Brutalism/neo-brutalism implementation rules (visual-styles/interface-styles.md)',
      'Von Restorff isolation effect for status emphasis (ux-psychology/design-laws.md)',
      'Superlist managed maximalism — loud brand, sober product core (inspiration/websites)',
    ],
    palette: [
      { name: 'Bone', hex: '#FFFDF5' },
      { name: 'Signal Black', hex: '#0D0D0D' },
      { name: 'Acid Yellow', hex: '#F5F749' },
      { name: 'Hard Pink', hex: '#FF5D8F' },
    ],
    typeSystem: 'Archivo Black display + Space Grotesk + mono accents',
    dimensions: {
      navigation: 'Chunky top tabs with thick underline marker',
      informationArchitecture: 'Big blocks: oversized status panels, stickered sections',
      layout: 'Broken grid, oversized blocks, decisive borders',
      typography: 'Archivo Black headlines at poster scale, Space Grotesk body',
      color: 'Bone, signal black, acid yellow / hard pink / blue blocks',
      surfaces: 'Flat colour, 3px borders, 6px hard offset shadows',
      dataVisualization: 'Oversized numerals, brutal bar charts, sticker badges',
      density: 'Loud but sparse — poster hierarchy',
      motion: '100ms snaps, shadow-grow hovers, marquee ticker',
      interaction: 'Big buttons, toggle flips, sticker reveals',
    },
    component: lazyConcept('c06-brutalist'),
    previewTile: lazyTile('c06-brutalist'),
  },
  {
    num: '07',
    slug: '07-blueprint-world',
    name: 'Blueprint Engineering World',
    studio: 'Drafting Room 4',
    philosophy:
      'The run as a drawing. Causal chains on a drafting sheet — nodes, boundaries, signals you can trace with your eye.',
    brief:
      'PAA as an engineering drawing: the execution is a node graph on a classic blueprint sheet — mandate block, policy gate, sandbox boundary polygon, execution stages, evidence chain — connected by causal edges with animated signal flow. Selecting a node opens a detail sheet (a dimensioned drawing of that step: digests, timestamps, verdicts). Capability boundaries are drawn as spatial boundaries: what the sandbox encloses is literally enclosed on the sheet. Annotations are handwritten on the drawing. Pan, zoom, and trace.',
    references: [
      'Blueprint grid + dimension-mark texture vocabulary (visual-styles/texture-and-period-styles.md)',
      'Diagrams: flowcharts, decision trees, causal chains (information-design/diagrams-and-infographics.md)',
      'Igloo/Lusion interactive-world discipline applied at product scale (inspiration/websites)',
    ],
    palette: [
      { name: 'Drafting Navy', hex: '#0F2A52' },
      { name: 'Sheet Blue', hex: '#1E4B8E' },
      { name: 'Linework White', hex: '#DCE8F7' },
      { name: 'Redline', hex: '#FF6B6B' },
    ],
    typeSystem: 'Roboto Mono + Caveat handwritten annotations',
    dimensions: {
      navigation: 'Canvas toolbar + minimap + inspector drawer',
      informationArchitecture: 'Spatial node graph: mandate → policy → execution → evidence',
      layout: 'Full-bleed SVG canvas on a blueprint grid, detail sheets',
      typography: 'Roboto Mono technical labels, Caveat annotations',
      color: 'Drafting blues, white linework, redline marks',
      surfaces: 'Flat sheet, grid lines, dimension marks, stamps',
      dataVisualization: 'Node-edge causal graph, animated signal flow, boundary polygons',
      density: 'Sparse canvas, dense detail sheets',
      motion: 'Signal pulses along edges (900ms), eased pan/zoom',
      interaction: 'Pan/zoom canvas, node select → inspector, edge tracing',
    },
    component: lazyConcept('c07-blueprint'),
    previewTile: lazyTile('c07-blueprint'),
  },
  {
    num: '08',
    slug: '08-modernist-minimal',
    name: 'Modernist Minimalism',
    studio: 'Stille',
    philosophy:
      'Almost nothing, exactly right. Hierarchy by whitespace and weight — the quiet evidence room.',
    brief:
      'PAA reduced to its essence: five flat collections (Overview, Executions, Evidence, Recovery, Authority) presented as quiet lists that open into generous detail pages. No cards, no chrome — hairline dividers, careful spacing, a single blue accent for the interactive layer, serif italic used once per page where a human voice matters. The density is deliberately low; the interface trusts the content. Keyboard-first: ⌘K is the real navigation, the visible chrome is nearly absent.',
    references: [
      'Minimalism decision table — premium, calm, trustworthy (visual-styles/interface-styles.md)',
      'Notion/Family quiet frames; colour budget spent on meaning (inspiration/websites)',
      'Progressive disclosure + recognition over recall (ux-psychology/design-laws.md)',
    ],
    palette: [
      { name: 'Gallery White', hex: '#FFFFFF' },
      { name: 'Near Black', hex: '#171717' },
      { name: 'Signal Blue', hex: '#2B5CE6' },
      { name: 'Fog', hex: '#F4F4F2' },
    ],
    typeSystem: 'Instrument Sans + Instrument Serif italic accents',
    dimensions: {
      navigation: 'Breadcrumb + ⌘K command list; almost no visible chrome',
      informationArchitecture: 'List → detail duality; five flat collections',
      layout: 'Single column, generous whitespace, hairline dividers',
      typography: 'Instrument Sans; Instrument Serif italic for one human note per page',
      color: 'White, near-black, one signal blue',
      surfaces: 'None — content directly on the page',
      dataVisualization: 'Numeric lists, tiny inline bars, quiet status dots',
      density: 'Low — museum quiet',
      motion: '180ms gentle fades, content-first',
      interaction: 'Keyboard navigation, ⌘K switcher, inline expand',
    },
    component: lazyConcept('c08-minimal'),
    previewTile: lazyTile('c08-minimal'),
  },
  {
    num: '09',
    slug: '09-retro-terminal',
    name: 'Retro-Futurist Terminal',
    studio: 'Phosphor Bureau',
    philosophy:
      'Phosphor professionalism. An amber CRT operating system with today\'s information design — warm glass, modern discipline.',
    brief:
      'PAA as a beloved fictional terminal OS: an amber-phosphor CRT frame with TUI window panes — a status board, a scrolling event log, an inspector. Not a primitive clone: full modern hierarchy, scanlines at 4% opacity, glow used only for the live cursor and active pane. Navigation is by function keys and a real command line (type `open run-7f3a2c`); rows are selectable j/k style. Verification completes with a phosphor bloom. The whole product reads as "serious instrument from a better 1985".',
    references: [
      'Retro-futurism texture branch + cyberpunk neon scarcity (visual-styles/texture-and-period-styles.md)',
      'Terminal-native interfaces (design possibility map, brutalist honesty)',
      'Vercel mono accents for URLs/commands (inspiration/websites)',
    ],
    palette: [
      { name: 'CRT Amber', hex: '#FFB000' },
      { name: 'Gunmetal', hex: '#120D08' },
      { name: 'Phosphor Green', hex: '#33FF66' },
      { name: 'Dim Amber', hex: '#7A5518' },
    ],
    typeSystem: 'VT323 display + Space Mono body',
    dimensions: {
      navigation: 'Function keys (F1–F5) + a real command line',
      informationArchitecture: 'TUI panes: status board, event log, inspector',
      layout: 'Full-screen CRT frame, tiled panes, status bar',
      typography: 'VT323 display, Space Mono body, uppercase TUI chrome',
      color: 'Amber phosphor on gunmetal; green for pass states',
      surfaces: 'Scanline glass, bevelled TUI panes, glow',
      dataVisualization: 'ASCII bars, block charts, blinking readouts',
      density: 'High — terminal',
      motion: 'Typewriter streams, cursor blink, phosphor bloom',
      interaction: 'Command line, F-keys, j/k row selection',
    },
    component: lazyConcept('c09-terminal'),
    previewTile: lazyTile('c09-terminal'),
  },
  {
    num: '10',
    slug: '10-warm-workspace',
    name: 'Warm Tactile Workspace',
    studio: 'Møbel & Mål',
    philosophy:
      'A calm desk for careful review. Warm neutrals, soft depth, comfortable density — evidence you want to sit with.',
    brief:
      'PAA as a human workspace: a warm desk where runs are paper sheets you can pick up, evidence bundles are folders you can open, and the attention queue is a row of pinned notes. Neutrals (sand, walnut) with sage and clay accents; shadows are soft and low; radius is friendly but not bubbly. The density is "comfortable" — more than minimal, less than a console. Micro-motion is springy at 220ms; nothing bounces. The emotional register: reviewing agent work should feel like careful paperwork at a good desk, not incident response.',
    references: [
      'Notion warm-neutral friendliness; colour budget on meaning (inspiration/websites)',
      'Arc consumer warmth — voice kept even in errors (inspiration/websites)',
      'Tactile texture techniques, soft dimensionality (visual-styles)',
    ],
    palette: [
      { name: 'Warm Sand', hex: '#F3EEE7' },
      { name: 'Walnut', hex: '#4A3F35' },
      { name: 'Sage', hex: '#7C9070' },
      { name: 'Clay', hex: '#C97B5D' },
    ],
    typeSystem: 'Source Serif 4 + Nunito Sans',
    dimensions: {
      navigation: 'Segmented "spaces" pill bar',
      informationArchitecture: 'Workspace rooms: Desk, Runs, Evidence, Recovery, Authority shelf',
      layout: 'Soft card stacks on a desk mat, pinned notes',
      typography: 'Source Serif 4 headings, Nunito Sans body',
      color: 'Warm sand, walnut ink, sage and clay accents',
      surfaces: 'Paper cards, felt mat, tape, soft shadows',
      dataVisualization: 'Hand-feel progress meters, sticky annotations, warm charts',
      density: 'Comfortable — medium',
      motion: 'Soft springs (220ms), gentle lifts',
      interaction: 'Card flips, pin/unpin, drag-feel reorder',
    },
    component: lazyConcept('c10-warm'),
    previewTile: lazyTile('c10-warm'),
  },
  {
    num: '11',
    slug: '11-conversational-ledger',
    name: 'Conversational Ledger',
    studio: 'Thread & Turn',
    philosophy:
      'The runtime as a conversation you can audit. Every proposal, denial and proof arrives as a message with its evidence attached — the transcript is the interface, and the ledger is the transcript.',
    brief:
      'A chat-first control surface: a three-pane messenger (thread rail / transcript / context drawer) where each run is a thread. Tool calls arrive as compact cards with pre/post digests that expand inline; the denied run is a refusal card quoting the exact rule; verification lands as a sealed card with all seven checks; approvals are interactive messages (Approve / Request changes) that flip to a decided state with a timestamp. The composer offers honest canned turns — "show me the diff", "why was run-91bd0e denied?", "summarize the evidence" — and free typing is answered from the seeded data with a truthful fallback ("this concept renders seeded data; here is the closest real record"). The agent is also ambient: a presence orb (idle / executing / awaiting human) lives in the header, the agent opens threads itself (a morning digest, an attention ping when policy needs a human), and quiet hours fold notifications into one summary card. Turn-taking is honest: agent turns cite event ids.',
    references: [
      'Conversation as interface — turn-taking, typing states, presence (ui-ux/interaction-design.md)',
      'skills/taste chat fragment — message anatomy, sealed cards, composer patterns',
      'Progressive disclosure inside message cards (ux-psychology/design-laws.md)',
    ],
    palette: [
      { name: 'Paper', hex: '#F5F4F0' },
      { name: 'Inkwell', hex: '#1B1C20' },
      { name: 'Agent Teal', hex: '#0E8F8F' },
      { name: 'Denial Brick', hex: '#B4472F' },
    ],
    typeSystem: 'Manrope + JetBrains Mono for digests and event ids',
    dimensions: {
      navigation: 'Thread rail (one per run) + presence orb + context drawer',
      informationArchitecture: 'One thread per run plus ambient digest threads; approvals live inline',
      layout: 'Three-pane messenger: threads / transcript / follow-along context',
      typography: 'Manrope conversational rhythm, JetBrains Mono digests and event ids',
      color: 'Paper transcript, ink text, agent teal turns, brick denials',
      surfaces: 'Chat bubbles, sealed evidence cards, tape-sealed verdicts',
      dataVisualization: 'Inline diff cards, checklists in seals, mini phase timelines',
      density: 'Comfortable — conversational',
      motion: 'Message rise 180ms, typing dots, seal stamp 320ms',
      interaction: 'Canned + free turns, inline approvals, expandable cards, thread switching',
    },
    component: lazyConcept('c11-chat'),
    previewTile: lazyTile('c11-chat'),
  },
  {
    num: '12',
    slug: '12-ambient-agent',
    name: 'Ambient Agent',
    studio: 'Periphery Works',
    philosophy:
      'The agent lives at the edge of your attention. Calm technology for authority: quiet by default, glanceable in passing, loud only when policy needs a human.',
    brief:
      'Mark Weiser\'s calm computing applied to agent authority. The interface is a room, not a dashboard: a large ambient header (time, a slowly breathing presence orb, one sentence of state), then dim periphery tiles — one per run, agent and rule — that brighten and grow as you approach (hover/focus). The periphery-to-center move is the core interaction; nothing else competes. The attention queue is the single loud element: exactly what needs a human, in amber, never more than three items. Rooms: the Room (overview), the Wall (executions as a horizon timeline), the Shelf (evidence bundles as objects you pick up and open), the Bench (interrupted work laid out with its compensation path), the House Rules (policy placards). Motion is either very slow (4–8s breathing, presence) or instant (focus); prefers-reduced-motion freezes the breath into a static glow. The design argues: a trustworthy agent is mostly boring, and the interface should be honest about that.',
    references: [
      'Mark Weiser calm technology — periphery and center (history/design-philosophies.md)',
      'Von Restorff isolation for the single loud attention queue (ux-psychology/design-laws.md)',
      'Glanceable information design, ambient displays (information-design/information-hierarchy.md)',
    ],
    palette: [
      { name: 'Dusk', hex: '#11141B' },
      { name: 'Wainscot', hex: '#1B2029' },
      { name: 'Emberglo Amber', hex: '#FFA85C' },
      { name: 'Mist', hex: '#8B95A8' },
    ],
    typeSystem: 'Figtree light + Spline Sans Mono',
    dimensions: {
      navigation: 'Ambient header + room switcher (Room / Wall / Shelf / Bench / Rules)',
      informationArchitecture: 'Rooms of glanceable objects; one attention queue, max three items',
      layout: 'Ambient header over a dim tile field that brightens on approach',
      typography: 'Figtree light at large sizes, quiet small caps, Spline Sans Mono data',
      color: 'Dusk neutrals, mist text, amber reserved for human attention',
      surfaces: 'Soft-glow tiles on matte room walls, no borders',
      dataVisualization: 'Breathing presence orb, horizon timeline, quiet fill meters',
      density: 'Low — calm',
      motion: '4–8s breathing presence, 240ms approach brightening, nothing between',
      interaction: 'Approach-to-focus tiles, pick-up evidence, single loud queue',
    },
    component: lazyConcept('c12-ambient'),
    previewTile: lazyTile('c12-ambient'),
  },
  {
    num: '13',
    slug: '13-bento-grid',
    name: 'Bento Grid OS',
    studio: 'Box & Crumb',
    philosophy:
      'Everything is a tile you can rearrange in your head. Bento modularity: rounded cells, generous fill, one fact per box — playfulness with an honest spine.',
    brief:
      'The runtime as a bento mosaic: a responsive grid of rounded tiles (2/3/4/6-column spans) where each tile holds exactly one fact or one action. Run tiles carry phase rings and honest status words; a policy tile flips to reveal the rule text; a ledger tile streams hash-anchored rows; an evidence tile expands into a full-record bottom sheet. Soft depth only — 1px inner highlight, 16–20px radius, no harsh shadows. Category chips (Runs / Evidence / Recovery / Rules) filter the mosaic; a focus mode dims every tile that does not belong to the selected run. The grid reflows from 6 columns to 2 to 1 without losing meaning: at phone widths each tile still says its one thing. Motion is pop-and-settle (200ms); tiles never bounce. The discipline: if a tile needs a second paragraph, it is two tiles.',
    references: [
      'Modular grid systems and tile proportions (layout/grid-systems.md)',
      'Gestalt common region — tiles as meaning units (foundations/gestalt-and-perception.md)',
      'Apple keynote-style bento discipline; Superlist playfulness with sober core (inspiration/websites)',
    ],
    palette: [
      { name: 'Oat Cream', hex: '#FAF7F2' },
      { name: 'Espresso', hex: '#221E1A' },
      { name: 'Tangerine', hex: '#F97316' },
      { name: 'Pool Blue', hex: '#3B82F6' },
    ],
    typeSystem: 'Plus Jakarta Sans + Fira Code',
    dimensions: {
      navigation: 'Category chips + focus mode; tiles are the map',
      informationArchitecture: 'Tile mosaic — one fact per tile, bottom sheets for depth',
      layout: '6-column bento mosaic, 8–24px gaps, 16–20px radius, reflow to 1 column',
      typography: 'Plus Jakarta Sans, chunky numerals, Fira Code digests',
      color: 'Oat base, espresso ink, tangerine status, pool blue links',
      surfaces: 'Soft tiles, 1px inner highlight, layered sheets',
      dataVisualization: 'Phase rings, sparkline tiles, hash stream tile, flip tiles',
      density: 'Medium — mosaic rhythm',
      motion: '200ms pop-and-settle, sheet slide, ring draw',
      interaction: 'Tile tap → bottom sheet, chip filters, focus dimming, flip tiles',
    },
    component: lazyConcept('c13-bento'),
    previewTile: lazyTile('c13-bento'),
  },
  {
    num: '14',
    slug: '14-morning-broadsheet',
    name: 'Morning Broadsheet',
    studio: 'The Ledger Gazette',
    philosophy:
      'The agent files its work as the morning paper. Broadsheet journalism for evidence: masthead, columns, rules of ink — read it with coffee, keep the receipt.',
    brief:
      'The runtime rendered as a literal broadsheet: "THE LEDGER GAZETTE — Trust the work, not the summary", with a dateline, price ("one mandate"), and the primary run as the lead story above the fold. The denied run is a short crime brief; the interrupted run is a correction notice; the incomplete bundle is a story with named gaps ("paragraphs withheld — build/ subtree unobserved"); the unknown outcome waits in an "Awaiting the Editor" column. Multi-column justified text with column rules, drop caps, deck headlines, bylines credited to deterministic policy ("By THE RULE TABLE — no model was consulted"). Evidence renders as Exhibits — figure captions, halftone-dot plates (CSS patterns), stamp marks. Policy rules are the classifieds page, set in agate. One spot color (stamp red) for the few loud facts. Motion: page folds and stamp thumps only — 350ms, paper physics, nothing shimmering.',
    references: [
      'Editorial multipage systems — columns, folios, running heads (typography/editorial-design.md)',
      'Newspaper and period print textures (visual-styles/texture-and-period-styles.md)',
      'Certificates and documents — conferred authority (applications/certificates-and-documents.md)',
    ],
    palette: [
      { name: 'Newsprint', hex: '#F2EFE6' },
      { name: 'Press Ink', hex: '#1B1812' },
      { name: 'Stamp Red', hex: '#B3382C' },
      { name: 'Halftone Grey', hex: '#B9B3A4' },
    ],
    typeSystem: 'Playfair Display (masthead) + Newsreader (body) + IBM Plex Mono (agate data)',
    dimensions: {
      navigation: 'Newspaper section strip: Front Page / Runs / Exhibits / Corrections / Classifieds',
      informationArchitecture: 'Runs as stories — lead, briefs, corrections, editor\'s queue; rules as classifieds',
      layout: '4–5 column broadsheet, column rules, above/below the fold',
      typography: 'Playfair masthead and headlines, Newsreader justified body with drop caps, agate data',
      color: 'Newsprint, press ink, one stamp-red spot color',
      surfaces: 'Paper grain, halftone plates, fold shadow, rubber stamps',
      dataVisualization: 'Typographic tables, halftone charts, exhibit figures with captions',
      density: 'High — broadsheet',
      motion: 'Page fold 350ms, stamp thump, nothing else moves',
      interaction: 'Section jumps, exhibit unfold, story → record drawer, folio pagination',
    },
    component: lazyConcept('c14-broadsheet'),
    previewTile: lazyTile('c14-broadsheet'),
  },
  {
    num: '15',
    slug: '15-starship-bridge',
    name: 'Starship Bridge',
    studio: 'Bridge Station K-7',
    philosophy:
      'Agent authority as a starship bridge. Fictional-but-rigorous FUI: every panel a station, every decision a console — sci-fi spectacle with real information design.',
    brief:
      'A diegetic sci-fi bridge for the evidence runtime. Center: the situation table — an SVG "orbit map" of the selected run (mandate planet, policy gate ring, execution trajectory, evidence belt, verification beacon). Around it, bridge stations: Helm (executions), Tactical (policy and denials), Science (evidence analysis), Engineering (recovery), Ops (authority and mandates). Targeting a run on the table retargets every station — selection is the navigation. Angular panels with clipped corners, thin luminous frames, radar sweeps, subsystem bars for budget consumption, vector readouts in mono. The metaphor stays honest: a denial is a "deflector event" but the panel still quotes the exact rule and risk score; the verification beacon still lists all seven checks; tiers still read Mediated (T2) / Observed (T1) / Asserted. Motion: 300ms holographic sweeps, radar loops, reticle locks — all disabled to static glow under prefers-reduced-motion.',
    references: [
      'Sci-fi FUI discipline — fictional chrome, rigorous readability (visual-styles/interface-styles.md)',
      'Causal diagrams and node-edge tracing (information-design/diagrams-and-infographics.md)',
      'Continuous vs discrete motion — loops, sweeps, locks (motion-and-interaction/motion-principles.md)',
    ],
    palette: [
      { name: 'Void Black', hex: '#050A14' },
      { name: 'Hull Steel', hex: '#0E1626' },
      { name: 'Ion Cyan', hex: '#38E1FF' },
      { name: 'Warp Amber', hex: '#FFC155' },
    ],
    typeSystem: 'Rajdhani (stenciled caps) + Share Tech Mono',
    dimensions: {
      navigation: 'Bridge station bar + situation-table targeting (selection is navigation)',
      informationArchitecture: 'Stations — Helm / Tactical / Science / Engineering / Ops — around one table',
      layout: 'Angular cockpit frame, central orbit map, station panels',
      typography: 'Rajdhani stenciled caps, Share Tech Mono readouts, grid-aligned labels',
      color: 'Void black, ion cyan linework, warp amber alerts',
      surfaces: 'Clipped-corner glass panels, luminous 1px frames, reticle overlays',
      dataVisualization: 'Orbit map, trajectory arcs, subsystem bars, radar sweep timeline',
      density: 'High — cockpit',
      motion: '300ms holo sweeps, radar loops, reticle locks; static under reduced motion',
      interaction: 'Table targeting syncs stations, station tabs, holo zoom, reticle select',
    },
    component: lazyConcept('c15-hud'),
    previewTile: lazyTile('c15-hud'),
  },
  {
    num: '16',
    slug: '16-cultivated-runtime',
    name: 'Cultivated Runtime',
    studio: 'Greenhouse 9',
    philosophy:
      'Agent work is a garden, not a factory. Runs grow from mandate seeds, evidence is the harvest, policy is the trellis — biophilic calm with horticultural honesty.',
    brief:
      'The runtime as a greenhouse bench. The primary run is a plant in full growth — an SVG diagram where the mandate is the seed, phases are growth stages (sprout, stem, branching, flowering), tool calls are leaves along the stem labelled with their tier, and the evidence bundle is the harvest basket (each section a fruit, honestly labelled: a T1-observed apple, an asserted berry marked "asserted, not proven"). The denied run is a pruned branch: a clean cut with the exact rule quoted on the shears tag — pruning is not failure, it is the trellis doing its job. The interrupted run is a transplant on the grafting bench, recovery documented as a new lineage tag. The unknown outcome is a bud that has not opened: parked, watered, waiting for the gardener. Rooms: Greenhouse (overview), Beds (executions), Harvest (evidence), Grafting (recovery), Trellis (authority — rules as the structure everything grows on). Living greens on warm soil; growth rings show budget. Motion: slow growth (600ms ease) and petal opens; no sway under reduced-motion.',
    references: [
      'Biophilic and organic visual languages (graphic-design/visual-styles.md)',
      'Colour psychology — greens, growth, calm (colour/colour-psychology.md)',
      'Metaphor systems in UI — structure, not decoration (ux-psychology/design-laws.md)',
    ],
    palette: [
      { name: 'Terrarium Light', hex: '#F1F6EC' },
      { name: 'Loam', hex: '#33392B' },
      { name: 'Sprout Green', hex: '#6DA34D' },
      { name: 'Clay Pot', hex: '#C08552' },
    ],
    typeSystem: 'Quicksand + Karla + Fira Mono',
    dimensions: {
      navigation: 'Bed tabs — Greenhouse / Beds / Harvest / Grafting / Trellis',
      informationArchitecture: 'Runs as plantings, evidence as harvest, policy as the trellis',
      layout: 'Garden beds (soft panels) with SVG growth diagrams and baskets',
      typography: 'Quicksand rounded headings, Karla body, Fira Mono plant tags',
      color: 'Terrarium light, loam ink, sprout greens, terracotta accents',
      surfaces: 'Paper-mâché beds, organic shapes, no hard edges',
      dataVisualization: 'Growth-stage diagrams, stem timelines, harvest baskets, growth rings',
      density: 'Airy — garden',
      motion: 'Slow growth 600ms, petal opens; static under reduced motion',
      interaction: 'Plant inspect, harvest unpack, prune story, trellis rules, watering notes',
    },
    component: lazyConcept('c16-garden'),
    previewTile: lazyTile('c16-garden'),
  },
  {
    num: '17',
    slug: '17-soft-instrument',
    name: 'Soft Instrument',
    studio: 'Atelier Plié',
    philosophy:
      'The runtime as a soft instrument panel. Extruded controls on a single matte field — neumorphism with discipline: one light source, real states, honest data.',
    brief:
      'Neumorphism done by the rules: exactly one light source (top-left, fixed); every surface is an extrusion from a single matte base — never cards floating on cards; pressed = inset, active = raised, disabled = flat; and every state also carries a word, never shape alone. The overview is an instrument cluster: embossed run dials (each run a dial with a status needle), a raised budget gauge, an inset attention slot listing what needs a human. Authority is a console of physical controls — knob dials for policy risk thresholds (read-only in this concept, values honest), toggle pits for sandbox capabilities, a slider for budget with its real seeded value. Text discipline: full-contrast ink on the matte field, never on soft shadows; contrast checked, not assumed. Warm greige field with lavender (mediated) and coral (denied/attention) accents. Motion: 150ms soft presses and dial eases — an instrument, not a toy.',
    references: [
      'Neumorphism implementation rules and contrast pitfalls (visual-styles/interface-styles.md)',
      'Light and shadow — single light source (foundations/elements-of-design.md)',
      'Accessible contrast on low-separation surfaces (accessibility/accessible-colour.md)',
    ],
    palette: [
      { name: 'Matte Greige', hex: '#E8E4DD' },
      { name: 'Espresso Ink', hex: '#3B3733' },
      { name: 'Lavender', hex: '#8E7CC3' },
      { name: 'Coral', hex: '#E5836B' },
    ],
    typeSystem: 'Poppins + Ubuntu Mono',
    dimensions: {
      navigation: 'Embossed tab rail (raised pills) + command dial',
      informationArchitecture: 'Instrument cluster — one console per area, dials per run',
      layout: 'Single matte field, extruded clusters, generous padding',
      typography: 'Poppins geometric labels, Ubuntu Mono readouts',
      color: 'Matte greige field, espresso ink, lavender mediated / coral denied accents',
      surfaces: 'Extruded and inset soft shadows from one light source',
      dataVisualization: 'Embossed dials, inset gauges, raised meters',
      density: 'Low-medium — instrument spacing',
      motion: '150ms soft presses, dial ease-outs, nothing decorative',
      interaction: 'Knob/slider/toggle physicality, press states, dial focus rings',
    },
    component: lazyConcept('c17-soft'),
    previewTile: lazyTile('c17-soft'),
  },
  {
    num: '18',
    slug: '18-agent-metropolis',
    name: 'Agent Metropolis',
    studio: 'Bureau of Blocks',
    philosophy:
      'The runtime is a city you survey. Runs are buildings, policy is zoning, evidence is the records hall — an isometric metropolis of agent work.',
    brief:
      'An isometric city map as the overview: each run is a building — height = duration, footprint = scope, windows lit per phase, a crane on any build still in progress. The sandbox is a fenced construction site drawn around each active building; the policy engine is City Hall; the event ledger is the tram line circling the city (events are trams arriving at stops in ledger order — hover a tram to read its event); evidence bundles are filed in the Records Hall, entered via a floor-plan interior view. Districts: Automation Quarter (runs), Civic Center (policy and denials — the denied run is a stopped excavator with a zoning violation notice stapled to it), Archives (evidence), Repair Works (recovery — the interrupted run is scaffolding around a half-built extension, compensation documented as the repair invoice), Permit Desk (authority and mandates). The unknown outcome is a building under fog: standing, unlit, marked "survey pending". Camera pans and zooms (250ms eased); clicking a building opens its permit file. Every metaphor is labeled with the real vocabulary — the notice quotes the exact rule and risk score.',
    references: [
      'Isometric and spatial diagram systems (information-design/diagrams-and-infographics.md)',
      'Wayfinding and map-based navigation (ui-ux/information-architecture.md)',
      'Von Restorff — one loud landmark for attention (ux-psychology/design-laws.md)',
    ],
    palette: [
      { name: 'Skyline Light', hex: '#E9EEF4' },
      { name: 'Graphite', hex: '#2B2F36' },
      { name: 'Zoning Orange', hex: '#E8842C' },
      { name: 'Tram Teal', hex: '#2FA5A0' },
    ],
    typeSystem: 'Chakra Petch (signage) + Martian Mono (data plates)',
    dimensions: {
      navigation: 'Isometric city canvas + district jumps + permit drawer',
      informationArchitecture: 'Districts — Automation Quarter / Civic Center / Archives / Repair Works / Permit Desk',
      layout: 'Isometric block city with floor-plan interiors and a permit drawer',
      typography: 'Chakra Petch signage and headers, Martian Mono data plates',
      color: 'Skyline light, graphite ink, zoning orange alerts, tram teal ledger',
      surfaces: 'Isometric blocks, flat facades, lit windows, fences, fog volumes',
      dataVisualization: 'Building height = duration, lit windows = phase, tram line = ledger order',
      density: 'Medium city, dense records',
      motion: 'Tram glide, slow crane turns, 250ms camera eases',
      interaction: 'Pan/zoom camera, building click → permit file, district filters, tram hover',
    },
    component: lazyConcept('c18-city'),
    previewTile: lazyTile('c18-city'),
  },
  {
    num: '19',
    slug: '19-liquid-states',
    name: 'Liquid States',
    studio: 'Mercury Studio',
    philosophy:
      'Evidence has states, and states should flow. A liquid-chrome interface where runs are blobs of mercury that merge, settle and harden — physics as hierarchy.',
    brief:
      'Fluid materiality with a strict contract: the runtime is liquid metal on a dark slate field, and state changes are physical events. The Pool (overview) holds one blob per run — executing runs ripple, committed runs settle into still discs, the denied run splits off and hardens into a flat shard (a denial is a hard boundary, and the interface says so physically), the unknown run is a suspended droplet, motionless, marked "neither passed nor failed". Selecting a blob raises it into a lens panel — a crisp plate where the same information is typeset solid: digests, tiers, event counts. Gooey SVG filters (blur + contrast) make blobs merge and split; every label sits on a solid plate, never on the fluid. The Stream (executions) renders the event chain as flowing mercury down the page; the Assay (evidence) presents the bundle as a sample being assayed — section by section, with tier stamps; the Settle (recovery) shows sediment: what settled where, and what was compensated; the Vessel (authority) is the container that gives the liquid its shape — policy rules as vessel walls. Motion is the identity (300ms gooey morphs, ripples, settle); under prefers-reduced-motion every blob renders in its settled state.',
    references: [
      'Motion principles — physics, state transitions, personality (motion-and-interaction/motion-principles.md)',
      'Microinteractions — state change as event (motion-and-interaction/microinteractions.md)',
      'Liquid and material aesthetics with discipline (graphic-design/visual-styles.md)',
    ],
    palette: [
      { name: 'Deep Slate', hex: '#14171C' },
      { name: 'Mercury Silver', hex: '#C9D3DC' },
      { name: 'Chrome White', hex: '#F4F8FB' },
      { name: 'Molten Copper', hex: '#E08D5A' },
    ],
    typeSystem: 'Sora (light, wide tracking) + Space Mono',
    dimensions: {
      navigation: 'Material state selector + lens panel; areas as Pool / Stream / Assay / Settle / Vessel',
      informationArchitecture: 'One blob per run; state is physical (ripple / settle / harden / suspend)',
      layout: 'Free-form blob canvas with crisp data plates floating above',
      typography: 'Sora light with wide tracking, Space Mono digests',
      color: 'Deep slate field, mercury silvers, chrome highlights, molten copper attention',
      surfaces: 'Gooey liquid chrome, solid type plates, no hard borders',
      dataVisualization: 'Blob morphs as state changes, fill levels, flow lines, sediment layers',
      density: 'Low canvas, medium plates',
      motion: '300ms gooey morphs, ripples, settle physics; static under reduced motion',
      interaction: 'Blob select → lens, hover ripples, state morph demos, sediment inspection',
    },
    component: lazyConcept('c19-liquid'),
    previewTile: lazyTile('c19-liquid'),
  },
  {
    num: '20',
    slug: '20-trust-arcade',
    name: 'Trust Arcade',
    studio: 'Cabinet 20',
    philosophy:
      'Trust is earned one quest at a time. A 16-bit arcade OS where runs are quests, evidence is loot, policy is the rulebook — pixel nostalgia with absolute honesty underneath.',
    brief:
      'A 16-bit game OS for the evidence runtime, played straight: chunky pixels on an 8px grid, a limited 16-color palette, and game grammar that never lies. The Quest Log (overview) lists runs as quests — the primary run is a CLEARED quest (XP earned per verified step, honestly: "XP for evidence, not for effort"); the denied run is a REFUSED quest ("A WILD PROPOSAL APPEARED — THE RULE TABLE SAID NO", with the exact rule quoted in the battle log); the interrupted run is a CONTINUE screen ("INSERT CHECKPOINT c447a1-03 TO RESUME — nothing re-runs without a human"); the incomplete bundle is an inventory with grayed-out slots, each named ("build/ subtree: unobserved"); the unknown run is a GLITCHED quest — static, not a game-over screen, because unknown is not failure. The battle log renders tool calls with tier tags (T2 MEDIATED / T1 OBSERVED / ASSERTED); the inventory shows bundle sections with rarity frames where rarity = evidence tier, never decoration; the Rulebook is the authority console, typeset like a game manual with the deterministic policy table. Dialogue choices render approvals; the cursor hand is a real selector with keyboard support. Typewriter text renders instantly under reduced-motion.',
    references: [
      'Pixel art and retro period styles (visual-styles/texture-and-period-styles.md)',
      'Game UI patterns — HUD, inventory, quest logs (ui-ux/ui-fundamentals.md)',
      'Playful surfaces with a sober core — Superlist (inspiration/websites)',
    ],
    palette: [
      { name: 'Void Navy', hex: '#1A1C2C' },
      { name: 'Coin Gold', hex: '#FFCD75' },
      { name: 'Slime Green', hex: '#38B764' },
      { name: 'HP Red', hex: '#B13E53' },
    ],
    typeSystem: 'Press Start 2P (headings) + Pixelify Sans (body)',
    dimensions: {
      navigation: 'Menu-bar quests + cursor hand selector',
      informationArchitecture: 'Quest Log / Battle Log / Inventory / Continue Screen / Rulebook',
      layout: 'Centered game-screen frames, dialogue boxes, HUD bars on an 8px grid',
      typography: 'Press Start 2P headings, Pixelify Sans body, all-caps HUD',
      color: '16-color limited palette on void navy; gold verified, green pass, red denied',
      surfaces: 'Pixel tiles, chunky 4px borders, dithered shades',
      dataVisualization: 'HP/XP bars, pixel bar charts, inventory grids, minimaps',
      density: 'Game-readable — chunky and legible',
      motion: '4-frame idle bounces, typewriter text, cursor blips; instant under reduced motion',
      interaction: 'Dialogue choices, inventory inspect, cursor selection, checkpoint resume',
    },
    component: lazyConcept('c20-arcade'),
    previewTile: lazyTile('c20-arcade'),
  },
]

export function conceptBySlug(slug: string): ConceptMeta | undefined {
  return CONCEPTS.find((c) => c.slug === slug)
}

export const DIMENSION_KEYS: { key: keyof ConceptDimensions; label: string }[] = [
  { key: 'navigation', label: 'Navigation' },
  { key: 'informationArchitecture', label: 'Information architecture' },
  { key: 'layout', label: 'Layout' },
  { key: 'typography', label: 'Typography' },
  { key: 'color', label: 'Color' },
  { key: 'surfaces', label: 'Surfaces' },
  { key: 'dataVisualization', label: 'Data visualization' },
  { key: 'density', label: 'Density' },
  { key: 'motion', label: 'Motion' },
  { key: 'interaction', label: 'Interaction' },
]
