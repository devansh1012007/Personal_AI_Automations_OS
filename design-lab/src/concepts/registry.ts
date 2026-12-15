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
