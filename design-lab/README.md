# PAA Design Lab

**Twenty independent frontend concepts for the PAA evidence runtime — a design exploration, not a product.**

> PAA's principle: *The ledger is truth. Models propose; deterministic policy decides. Every managed effect has an owner, an authority trail, and a truthful recovery or disposal path.*

This lab is a deliberately independent re-imagination of PAA's interface. Twenty fully working prototypes share one seeded product scenario and the same honest vocabulary — and nothing else. Each concept has its own design system (tokens, typography, layout, navigation, components, motion), its own information architecture, and its own answer to "what should an evidence runtime feel like?"

The first ten concepts explore canonical interface philosophies. The second ten were added in a second wave — opened by the two directions the client asked for directly: a **conversational chat interface** (11) and a **calm ambient agent** (12), followed by eight more distinct philosophies (bento modularity, newsprint, sci-fi bridge, biophilic garden, neumorphic instrument, isometric city, liquid chrome, and a 16-bit arcade).

The existing PAA repo has **no web frontend** (its surfaces are a terminal UI and a loopback API), so nothing here derives from an existing web design — there is none. The runtime's *functionality and vocabulary* are the only things carried over.

## Run it

```bash
cd design-lab
npm install
npm run dev        # http://localhost:3000/design-lab
```

Other scripts: `npm run build` (production build to `dist/`), `npm run typecheck`, `npm run preview`.

## The twenty concepts

| # | Route | Concept | One-line philosophy |
|---|---|---|---|
| 01 | `/design-lab/01-swiss-precision` | Swiss Precision | Order in service of content — engineering broadsheet on a strict grid |
| 02 | `/design-lab/02-observability-cockpit` | Dark Observability Cockpit | Operational control at 03:00 — status color is the only saturation |
| 03 | `/design-lab/03-evidence-dossier` | Editorial Evidence Dossier | The evidence report as a designed document — proof as longform journalism |
| 04 | `/design-lab/04-industrial-control-room` | Industrial Control Room | SCADA discipline for agent authority — states you cannot miss |
| 05 | `/design-lab/05-glass-architecture` | Cybernetic Glass Architecture | Depth as hierarchy — containment drawn in space |
| 06 | `/design-lab/06-neo-brutalist-engineering` | Neo-Brutalist Engineering | Raw honesty as style — a denial is a wall |
| 07 | `/design-lab/07-blueprint-world` | Blueprint Engineering World | The run as a drawing — causal chains on a drafting sheet |
| 08 | `/design-lab/08-modernist-minimal` | Modernist Minimalism | Almost nothing, exactly right — the quiet evidence room |
| 09 | `/design-lab/09-retro-terminal` | Retro-Futurist Terminal | Phosphor professionalism — an amber CRT OS with modern discipline |
| 10 | `/design-lab/10-warm-workspace` | Warm Tactile Workspace | A calm desk for careful review — evidence you want to sit with |
| 11 | `/design-lab/11-conversational-ledger` | Conversational Ledger | The runtime as a conversation you can audit — the transcript is the interface |
| 12 | `/design-lab/12-ambient-agent` | Ambient Agent | Calm technology for authority — quiet by default, loud only when policy needs a human |
| 13 | `/design-lab/13-bento-grid` | Bento Grid OS | Everything is a tile — bento modularity with one fact per box |
| 14 | `/design-lab/14-morning-broadsheet` | Morning Broadsheet | The agent files its work as the morning paper — journalism for evidence |
| 15 | `/design-lab/15-starship-bridge` | Starship Bridge | Agent authority as a starship bridge — fictional-but-rigorous FUI |
| 16 | `/design-lab/16-cultivated-runtime` | Cultivated Runtime | Agent work is a garden — runs grow, evidence is harvested, policy is the trellis |
| 17 | `/design-lab/17-soft-instrument` | Soft Instrument | The runtime as a soft instrument panel — neumorphism with discipline |
| 18 | `/design-lab/18-agent-metropolis` | Agent Metropolis | The runtime is a city you survey — runs are buildings, policy is zoning |
| 19 | `/design-lab/19-liquid-states` | Liquid States | Evidence has states, and states should flow — liquid chrome, physics as hierarchy |
| 20 | `/design-lab/20-trust-arcade` | Trust Arcade | Trust is earned one quest at a time — a 16-bit arcade OS with absolute honesty |

`/design-lab` is the gallery (with per-concept design briefs and moodboards); `/design-lab/compare` is the comparison matrix.

## What every concept proves

The same five scenarios, rendered from one shared dataset (`src/data/scenario.ts`):

1. **Primary** — `run-7f3a2c`: a mandated coding run through the full honest loop (explicit mandate → deterministic policy → sandboxed execution → T2-mediated tool calls → T1-observed workspace delta → diff & tests → attested bundle → independent verification, `VERIFIED` with a self-asserted key).
2. **Denied** — `run-91bd0e`: an exfiltration-shaped proposal journaled before its decision and refused by rule (no model consulted).
3. **Interrupted → recovered** — `run-c447a1`: memory-killed mid-write; the boot sweep reconciles drift and authors compensation as a new lineage.
4. **Incomplete** — `run-e8d92b`: the bundle graded `INCOMPLETE` — an unobserved subtree, an asserted test, a truncated transcript. Named absences, never blanks.
5. **Unknown** — `run-5b6f30`: `UNKNOWN_OUTCOME`, parked for a human. Unknown is not failure; nothing re-runs.

## The honesty floor (identical in all twenty)

- `Mediated (T2)` / `Observed (T1)` / `Asserted` — exact wording, never color alone.
- The signing key is always rendered `self-asserted (no pin)` — never "trusted".
- `UNKNOWN_OUTCOME` is its own state with its own color family (amber), never error-red.
- Observed vs asserted is visible wherever tests or commands appear.
- Every concept carries a persistent `Design concept NN — mock data, no runtime connected` marker.

## Architecture

```
src/
  data/            shared domain contract — types + the seeded scenario (the ONLY shared module)
  concepts/
    registry.ts    the twenty design briefs (drives the gallery + compare)
    c01-swiss/     … each concept: index.tsx (default Concept + named PreviewTile),
    …              tokens.css, styles.css, its own components — no cross-imports
  gallery/         the exhibit hall + comparison matrix
```

Rules the codebase holds itself to:

- **No shared visual components** between concepts — the data contract is shared, the design systems are not. This is enforced by convention and was verified by the independent review (zero component leakage across concept directories).
- **No UI frameworks, no chart/animation libraries** — every visualization is hand-built SVG/CSS so no library's defaults homogenize the concepts.
- **Self-hosted fonts** via Fontsource (OFL) — a distinct type pairing per concept, weight-subset imports.
- **Code-split per concept** (React.lazy) — visiting one concept loads only its chunk.
- Everything is frontend-only local state: no backend, no API calls, no auth, no telemetry.

## Documentation

The exploration's written record lives in `docs/design-exploration/`:

- `REFERENCE_RESEARCH.md` — the research manifest (library examples inspected, patterns adopted/rejected)
- `DESIGN_DIRECTIONS.md` — the twenty briefs + moodboards + diversity matrix
- `DESIGN_COMPARISON.md` — the dimension-by-dimension comparison
- `QA_RESULTS.md` — browser QA (screenshots, errors, overflow, visual review, fixes) — wave 1 (concepts 01–10) and wave 2 (concepts 11–20)
- `INDEPENDENT_REVIEW.md` — a fresh-context reviewer's verdict, scores and criticisms — including the wave-2 re-review
- `screenshots/` — desktop + mobile captures + machine-readable QA report

## Scope and limits

This is a design exploration on the branch `feat/paa-web-gui-design-exploration`. It adds only `design-lab/` and `docs/design-exploration/` — the PAA runtime, ledger, API and tests are untouched. All product data is seeded mock data; verification demos animate *simulated* checks and say so. See `QA_RESULTS.md` §6 for the honest limitations of the QA pass.
