# PAA Design Exploration — Design Comparison

**Branch:** `feat/paa-web-gui-design-exploration`
**Interactive matrix:** `/design-lab/compare` (now twenty columns)
**How to read this document:** the matrix below is the written form of the interactive comparison. It exists to answer one question — *are these genuinely different design philosophies, or one template wearing costumes?* — with evidence you can verify by opening any two concepts side by side. Wave 1 (01–10) is compared in §1–§2; **wave 2 (11–20) — including the client-requested chat interface and ambient agent — is compared in §1b–§2b**, against each other *and* against wave 1.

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

## 1b. Wave 2 — the same dimensions, concepts 11–20

### Navigation philosophy

| # | Concept | Navigation model |
|---|---|---|
| 11 | Conversational Ledger | Thread rail + presence orb + context drawer (one thread per run) |
| 12 | Ambient Agent | Ambient header + quiet room switcher (Room / Wall / Shelf / Bench / Rules) |
| 13 | Bento Grid OS | Category chips + focus mode — the tiles are the map |
| 14 | Morning Broadsheet | Newspaper section strip (Front Page / Runs / Exhibits / Corrections / Classifieds) |
| 15 | Starship Bridge | Station bar + situation-table targeting — selection is navigation |
| 16 | Cultivated Runtime | Bed tabs styled as garden labels |
| 17 | Soft Instrument | Embossed tab rail of raised pills |
| 18 | Agent Metropolis | Isometric city camera + district jumps + permit drawer |
| 19 | Liquid States | Material state selector + lens panel (Pool / Stream / Assay / Settle / Vessel) |
| 20 | Trust Arcade | Menu-bar quests + cursor-hand selector |

Ten further models — messenger, rooms, chips, sections, targeting, beds, pills, city, lens, menu — none repeating a wave-1 model except the two tab families noted by the reviewer (16/17 sit in 01/06/10's numbered-tab lineage; their layouts, surfaces and motion are distinct). The two client asks are answered structurally: 11's navigation is a thread list (the runtime's own event streams), 12's is a room you live next to.

### Information architecture

Threads per run + ambient digest threads (11) · rooms with one attention queue (12) · one fact per tile + bottom sheets (13) · stories / exhibits / classifieds (14) · bridge stations around one table (15) · plantings / harvest / trellis (16) · instrument cluster (17) · districts + permit files (18) · blob states / stream / vessel (19) · quest log / battle log / inventory (20). Same five functional areas, all present; the chat concept maps them onto conversations (Overview = the digest thread; Authority = the mandate + policy cards), the ambient concept onto rooms, the arcade onto game screens.

### Layout & composition

Three-pane messenger (11) · ambient header over a dim tile field (12) · 6-col bento mosaic → 1 col (13) · justified 4–5-col newsprint with a fold (14) · angular cockpit around an SVG orbit map (15) · garden beds with SVG growth diagrams (16) · single matte field with extruded clusters (17) · isometric city canvas + floor-plan interiors (18) · free-form blob canvas with solid plates (19) · centered cabinet frames on an 8px grid (20).

### Typography

| # | Display / UI | Data |
|---|---|---|
| 11 | Manrope | JetBrains Mono (digests, event ids) |
| 12 | Figtree light | Spline Sans Mono |
| 13 | Plus Jakarta Sans | Fira Code |
| 14 | Playfair Display + Newsreader | IBM Plex Mono (agate) |
| 15 | Rajdhani (stenciled caps) | Share Tech Mono |
| 16 | Quicksand + Karla | Fira Mono |
| 17 | Poppins | Ubuntu Mono |
| 18 | Chakra Petch | Martian Mono |
| 19 | Sora (light, tracked) | Space Mono |
| 20 | Press Start 2P | Pixelify Sans (body 16px+) |

### Color, surfaces, density, motion

Paper/teal/brick (11) · dusk with amber-only-attention (12) · oat/tangerine/pool (13) · newsprint/stamp-red spot (14) · void/ion-cyan/warp-amber (15) · terrarium greens/terracotta (16) · matte greige/lavender/coral (17) · skyline/zoning-orange/tram-teal (18) · slate/mercury/molten-copper (19) · navy/coin-gold/slime-green/HP-red (20). Surfaces: bubbles + sealed cards (11) · borderless soft-glow tiles (12) · rounded tiles + sheets (13) · paper grain + halftone (14) · clipped glass + glow (15) · organic beds (16) · extruded/inset shadows from one light (17) · iso blocks + lit windows (18) · gooey chrome + solid plates (19) · pixel tiles + dither (20). Motion: rise/typing/seal-stamp (11) · 4–8s breath + 240ms approach (12) · pop-and-settle (13) · fold + stamp thump (14) · sweeps + radar + locks (15) · slow growth (16) · soft presses (17) · tram + camera eases (18) · gooey morphs (19) · 4-frame steps + typewriter (20).

---

## 2b. The same fact, ten more renderings

The denied exfiltration attempt (`run-91bd0e`, risk 0.92, "journaled before decision") in wave 2:

- **11** a refusal card in the thread — brick-bordered, quoting the exact rule, badge "journaled before decision"
- **12** a dim periphery tile that brightens on approach; the denial itself stays quiet (the system working *is* the calm)
- **13** a REFUSED quest-style run tile + the flip-tile back quoting the rule text
- **14** a crime brief ("PROPOSAL JAILED AT THE PROXY") with a stamped DENIED BY RULE thump
- **15** a DEFLECTOR EVENT panel on Tactical — metaphor label paired with the exact rule and risk score
- **16** a pruned branch — a clean cut with the rule quoted on the shears tag ("pruning is the trellis doing its job")
- **17** an engraved policy plaque with the reason text and a coral edge marker
- **18** a stopped excavator with a zoning violation notice pinned to it — center of the map, clickable
- **19** a hardened shard — the one blob that split off and stopped flowing
- **20** "A WILD PROPOSAL APPEARED — THE RULE TABLE SAID NO", rule quoted in the battle log

Twenty legitimate design answers to one product fact — and every one quotes the same rule text and risk 0.92 from the seeded data.

---

## 2. The same fact, ten renderings (wave 1)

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

- **Fastest comparison path:** open `/design-lab/compare` (the matrix, twenty columns), then open `02-observability-cockpit` and `03-evidence-dossier` in two tabs and find `run-91bd0e` in both; then `11-conversational-ledger` and `12-ambient-agent` to feel the two wave-2 asks.
- **For a design-direction decision**, the strongest candidates by use case: operational monitoring → 02; reviewer-grade evidence reading → 03 (or 01 for a lighter register); authority-forward control → 04; spatial/explanatory storytelling → 07; quiet professional default → 08 or 10; brand-distinctive energy → 06 or 09; **conversational/auditable feed → 11; glanceable always-on companion → 12; playful-but-honest team-facing → 13 or 20; presentation/ storytelling → 14 or 18**.
- **The wave-2 review's recommendation addendum** (see `INDEPENDENT_REVIEW.md` §W2.6): 11 is the strongest *product* argument in the lab — mandates, denials and evidence already arrive as discrete journaled events, which map naturally onto auditable message cards — with 12 as its natural companion surface.
- **None of these is "the winner"** — that is the point of the exploration. Each concept is a defensible answer to "what should PAA feel like?" and each would survive contact with a different primary user (operator, reviewer, platform engineer, executive, chat-native, casual owner).

## 5. Screenshots

`screenshots/` holds desktop (1440, full-page) and mobile (390) captures of **all twenty concepts** plus the gallery and compare pages, alongside `qa-report.json` (the machine-readable QA results) and `visual-review/` (the per-image visual inspection notes).
