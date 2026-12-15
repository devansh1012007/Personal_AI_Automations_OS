# PAA Design Exploration — Design Comparison

**Branch:** `feat/paa-web-gui-design-exploration`
**Interactive matrix:** `/design-lab/compare`
**How to read this document:** the matrix below is the written form of the interactive comparison. It exists to answer one question — *are these genuinely ten design philosophies, or one template wearing ten costumes?* — with evidence you can verify by opening any two concepts side by side.

---

## 1. The diversity claim, dimension by dimension

Each cell is a one-line summary of what the concept actually implements (verified in code and in the rendered screenshots in `screenshots/`).

### Navigation philosophy

| # | Concept | Navigation model |
|---|---|---|
| 01 | Swiss Precision | Numbered masthead chapters over ruled content |
| 02 | Observability Cockpit | Left icon rail + tab strip + ⌘K command palette |
| 03 | Evidence Dossier | Book table-of-contents ribbon with sliding bookmark |
| 04 | Industrial Control Room | Machine tab strip — physical panel buttons |
| 05 | Glass Architecture | Floating bottom dock + contextual popovers |
| 06 | Neo-Brutalist | Chunky top tabs with slamming underline marker |
| 07 | Blueprint World | Canvas toolbar + sheet tabs + minimap |
| 08 | Modernist Minimal | Near-invisible text links + ⌘K palette |
| 09 | Retro-Futurist Terminal | Function keys (F1–F5) + a real command line |
| 10 | Warm Workspace | Segmented "spaces" pill bar with sliding indicator |

Ten different models: masthead / rail / book / machine / dock / tabs / toolbar / invisible / keys+CLI / pills. No two share a navigation philosophy.

### Information architecture

Broadsheet sections (01) · console zones (02) · dossier chapters (03) · panel bays (04) · spatial zones (05) · oversized status blocks (06) · causal node graph (07) · flat list→detail (08) · TUI panes (09) · desk rooms (10). The same five functional areas (Overview, Execution detail, Evidence & review, Recovery, Authority) are present in **all ten** — that is the product contract — but no two concepts group or sequence them the same way. Three concepts reject the dashboard premise outright: 03 is a document, 07 is a drawing, 09 is a terminal.

### Layout & composition

12-column Müller-Brockmann grid (01) · three-column console with pinned stream (02) · single reading column with marginalia (03) · segmented bays with varied spans (04) · three-depth layered space (05) · deliberately broken poster grid (06) · full-bleed pannable SVG canvas (07) · 680px quiet column (08) · tiled CRT panes in a bezel (09) · desk-mat card stacks with slight rotations (10).

### Typography

| # | Display / UI | Data |
|---|---|---|
| 01 | Inter, strict modular scale | Inter tabular |
| 02 | IBM Plex Sans | IBM Plex Mono |
| 03 | Fraunces + Source Sans 3 | tabular, footnoted digests |
| 04 | Barlow / Barlow Condensed (engraved) | JetBrains Mono |
| 05 | Outfit | DM Mono |
| 06 | Archivo Black + Space Grotesk | mono chips |
| 07 | Roboto Mono + Caveat (handwritten) | Roboto Mono |
| 08 | Instrument Sans + Instrument Serif (italic once) | tabular |
| 09 | VT323 (display only, 20px+) | Space Mono |
| 10 | Source Serif 4 + Nunito Sans | tabular |

### Color systems

Paper/ink/Swiss red (01) · cockpit black + status hues (02) · warm paper/oxblood (03) · graphite/amber/lime annunciators (04) · deep space/aurora teal (05) · bone/acid/pink/cobalt blocks (06) · drafting navy/white linework/redline (07) · white/near-black/one blue (08) · amber phosphor/green (09) · sand/walnut/sage/clay (10). Each palette is independently derived from its concept's material metaphor; the only shared rule is the product's semantic floor (green-family = verified, amber-family = unknown/incomplete, red-family = denied/fail — never color alone, always paired with text).

### Surfaces & data visualization

Flat paper + ruled tables (01) · dark layered panels + sparklines/LEDs/scrubber (02) · paper sheets + typographic tables + stamps (03) · metal panels + gauges/annunciator tiles (04) · backdrop-blur glass + depth timelines/orbit rings (05) · flat color + hard shadows + oversized numerals (06) · drafting sheet + node-edge graph + signal flow (07) · no surfaces + numeric lists (08) · CRT glass + ASCII/block charts (09) · soft paper cards + warm meters (10).

### Density, motion, interaction

| # | Density | Motion language | Signature interaction |
|---|---|---|---|
| 01 | High (broadsheet) | 150ms precision fades | table drill-down, hash dialog |
| 02 | Very high | telemetry pulses, streaming rows | pin events, ⌘K, timeline scrub |
| 03 | Medium | 400ms page turns, stamp landing | footnotes, endorsements, exhibits |
| 04 | High | 80–120ms mechanical snaps, annunciator blink | guarded flip-cover switches |
| 05 | Medium | 250ms depth/parallax transitions | dock summon, inspector rise |
| 06 | Sparse-loud | 100ms snaps, shadow-grow | big buttons, sticker reveals, marquee |
| 07 | Canvas-sparse / sheet-dense | 900ms signal pulses along edges | pan/zoom, node trace, inspector |
| 08 | Low | 180ms quiet fades | j/k keyboard model, ⌘K |
| 09 | High | typewriter, cursor blink, phosphor bloom | command line, F-keys, j/k rows |
| 10 | Comfortable | 220ms soft springs | pin/unpin notes, folder flip, drawer |

---

## 2. The same fact, ten renderings

A concrete cross-check: **the denied exfiltration attempt (`run-91bd0e`, risk 0.92, "journaled before decision")** appears as:

- **01** a red-ruled "Denied proposals" exhibit table with the reason as body text
- **02** a tripped module in the fleet view + policy panel with risk bar and pin-able stream events
- **03** a "Refused proposals" chapter with REFUSED stamps and footnoted digests
- **04** an annunciator wall of red tiles with risk gauges and a tripped DENIED exhibit
- **05** a refusal-record panel with risk arcs inside the Authority zone
- **06** THE DENIED WALL — two giant DENIED stamps dominating the Authority view
- **07** a redline junction on the drawing: proposal nodes routing into the gate and terminating at stamped DENIED terminals
- **08** a quiet two-entry list under "Denied proposals"
- **09** a DENIED PROPOSALS pane with quoted commands and ASCII risk bars
- **10** a "Refused proposals" card with soft clay badges and quoted commands

Same product truth, ten legitimate design answers.

---

## 3. What is deliberately identical everywhere

The **honesty floor** — enforced by the shared data contract and verified in QA:

1. `Mediated (T2)` / `Observed (T1)` / `Asserted` rendered with exact wording, never color alone.
2. Signature always reads `ed25519 · key-2026-11@workstation · self-asserted (no pin)` — never "trusted".
3. `UNKNOWN_OUTCOME` styled as its own state (amber family) with "unknown is not failure" language — never red-as-error.
4. Observed vs asserted visible wherever tests or commands appear.
5. Missing evidence named with reasons (the INCOMPLETE bundle's unobserved subtree, truncated transcript, asserted row).
6. Every concept carries a persistent `Design concept NN · <name> — mock data, no runtime connected` marker.

---

## 4. Practical guidance

- **Fastest comparison path:** open `/design-lab/compare` (the matrix), then open `02-observability-cockpit` and `03-evidence-dossier` in two tabs and find `run-91bd0e` in both.
- **For a design-direction decision**, the strongest candidates by use case: operational monitoring → 02; reviewer-grade evidence reading → 03 (or 01 for a lighter register); authority-forward control → 04; spatial/explanatory storytelling → 07; quiet professional default → 08 or 10; brand-distinctive energy → 06 or 09.
- **None of these is "the winner"** — that is the point of the exploration. Each concept is a defensible answer to "what should PAA feel like?" and each would survive contact with a different primary user (operator, reviewer, platform engineer, executive).

## 5. Screenshots

`screenshots/` holds desktop (1440, full-page) and mobile (390) captures of every concept plus the gallery and compare pages, alongside `qa-report.json` (the machine-readable QA results) and `visual-review/` (the per-image visual inspection notes).
