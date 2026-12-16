# PAA Design Exploration — Reference Research Manifest

**Branch:** `feat/paa-web-gui-design-exploration`
**Date:** 2026-12-16
**Scope:** Systematic inspection of the frontend-agent-library design intelligence repository, product research of the PAA runtime, and the design-research foundation for the ten concepts in `/design-lab`.

---

## 1. Method

Two research tracks ran before any design decision was made:

1. **Product research (PAA repo).** README, `NEW_PRODUCT_SPEC.md`, `ARCHITECTURE.md`, `docs/VISION.md`, `IMPLEMENTATION_ROADMAP.md`, `AGENTS.md`, ADR index, and the implementation under `src/paa/` (ledger, policy, sandbox, observe, attest, verify, report, recovery, recorder, effects, api). The goal was *what the product does and what it honestly does not claim* — the vocabulary and trust distinctions in §3 below are taken verbatim from code and spec.
2. **Design research (frontend-agent-library).** A full inventory pass over every example-bearing directory (§4–§7), the three skills read as *procedures* and used as workflows (§2), and the theoretical foundations routed per the frontend-design skill (§8).

No design decision in the lab was taken from an existing PAA web interface, for a simple verified reason: **PAA has no web frontend.** The repo contains no `.html/.js/.ts/.tsx/.vue/.svelte` files, no templates. Its user surfaces are a Rich/Textual terminal UI (`src/paa/tui/`), a loopback-only FastAPI ingestion edge (`src/paa/api/`), and a static docs renderer. The existing frontend's *layout, navigation, components, palette, typography, spacing, animation and tokens were therefore not merely "not reused" — they do not exist to reuse.* Existing frontend-adjacent code (the TUI panel field builder and the API schemas) was inspected only for functional/compatibility understanding, as the brief permits.

---

## 2. The three skills, used as workflows (not read as descriptions)

### 2.1 `be-ambitious` (applied to the mission itself)

Applied before implementation, per its 5 master rules:

- **Better, not bigger:** the goal was not "10 dashboards" but *10 genuinely different design philosophies* — a diversity claim an outsider can falsify, which is stronger than a quantity claim.
- **The expert's instruments, not vocabulary:** each concept is judged by the rendered artifact at 6 viewports plus a fresh-context reviewer (the outside judge), not by self-assessment.
- **Hard target treated as reasonable:** "no two concepts share a navigation model" and "no concept may look like a generic AI dashboard" were treated as pass/fail gates, not aspirations.
- **Report honestly against the judge:** QA results, screenshots and the independent review are recorded as produced, including failures (see `QA_RESULTS.md`, `INDEPENDENT_REVIEW.md`).
- **No faked access:** where external references could not be visually inspected live (§7), that is recorded rather than papered over.

### 2.2 `frontend-design` (the orchestrating workflow)

Its 7 phases mapped onto this project:

| Phase | How it was applied here |
|---|---|
| 1 Understand | Product research above; brief = "evidence runtime for agent work, primary users developers/reviewers/platform engineers, app-class frontend" |
| 2 Establish direction | Ten directions instead of one; each named a *style position* via `visual-styles/interface-styles.md` §6 fit framework; tokens per concept |
| 3 Research inspiration | `inspiration/use-case-index.md` (dashboard/app row) + all 12 website entries + `patterns.md`; patterns extracted to decisions (below) |
| 4 Plan assets | Asset-light by nature (data UI); the taste kit's asset *categories* (grounds, fx, icons) were used as pattern knowledge; no unlicensed assets copied |
| 5 Implement | Stack chosen from requirements (Vite+React+TS, no UI kit — each concept hand-builds its system); copy written first in `src/data/scenario.ts` (the product voice lives in the data) |
| 6 Inspect & refine | Browser QA at 1440/1280/1024/768/390/320, screenshots, AI-failure recognition pass over captures, defect list, fixes |
| 7 Preserve knowledge | This manifest + `DESIGN_DIRECTIONS.md` + `DESIGN_COMPARISON.md` + patterns contributed back as documented decisions |

Minimum route honored: foundations (principles, composition) + owning domains (ui-ux, visual-styles, typography, colour, layout, motion) + matching evaluation (`ai-design-failures.md`, `website-visual-qa.md`) — far more than the 3–8-file minimum.

### 2.3 `design-taste-frontend` (taste)

Its house rules adapted to an app-class exploration (the skill targets marketing sites; per its own routing, app-class builds route through ux/ui/css-architecture/forms/design-laws instead — we honored both):

- **The kind of business decides everything:** PAA is *software/dev-tool class*. Consequences applied: the product's own UI leads at true size (live HTML application surfaces, not marketing imagery); shader/glow effects rationed to where the concept's material logic demands them; dark pages allowed but each concept still needs an honest light/dark rationale.
- **One system per concept; equal edges; one accent; 90–95% neutral interface** where the concept's philosophy is neutral-first (Swiss, Minimal, Dossier); maximalist concepts (Brutalist, Industrial) adopt its "managed abundance with a quiet frame" correction instead.
- **Never violet as the default:** no concept's primary palette is violet/generic-purple (OKLCH 270–330 check); Glass uses violet only as a secondary atmosphere hue inside a disciplined deep-space system, which the skill's own tech-class allowance covers.
- **The 18 AI-failure recognition pass** was run over the rendered captures (QA doc).
- **The checker/gate idea** is honored in spirit by the fixed-viewport screenshot QA + fresh-context review, since the taste gate scripts target static marketing pages, not React apps.

---

## 3. Product truth extracted (the constraint set every concept must respect)

From `NEW_PRODUCT_SPEC.md` §5–6, `src/paa/` implementation, and docstrings:

- **Vocabulary (verbatim):** `Mediated (T2)`, `Observed (T1)`, `Asserted`, `Verified`, `Missing`, `Unknown`, `Not applicable`, `Rejected`; run states `VERIFIED / VERIFIED_WITH_WARNINGS / POLICY_REJECTED / INCOMPLETE / UNKNOWN_OUTCOME / INVALID`; phases `CREATED…COMMITTED/BLOCKED/ROLLED_BACK/ABANDONED`; policy verdicts `STATUS_APPROVED / STATUS_BLOCKED`; mandate bases `explicit / inferred / implicit`; interruption states `applied / not_applied / unknown`; recovery outcomes `RESUMED / ROLLED_BACK / PARKED_HUMAN / ABANDONED / UNRECOVERABLE`.
- **Honesty rules encoded in the UI contract:**
  1. Observed is not mediated; a file delta is never upgraded to a tool call.
  2. T1 does not prove complete tool-call capture; proxy bypass cannot be ruled out.
  3. A signature is integrity, not identity: unpinned keys render as "self-asserted", never "trusted".
  4. Passing tests do not establish correctness.
  5. Unknown outcomes are not failures; nothing silently re-runs; AWAITING_HUMAN is never auto-resumed.
  6. Cancelling execution does not undo external effects; compensation is a new, separately authorized action.
  7. Missing evidence is a *named* absence ("missing (reason)"), never a blank.
  8. Requester identity is *asserted*, never authenticated (v0).
- **Implemented vs proposed:** ledger, deterministic policy, sandbox (PROCESS honesty limit), T1 observer, T2 record proxy, attested bundles, offline verifier, evidence reports, review analyzer, effects/rollback, recovery sweep are implemented; real-harness mediation coverage, authenticated identity, and CI integration are proposed/conditional. The design lab renders the implemented surface and marks everything as seeded mock data.

---

## 4. Library map — every example-bearing directory inspected

| Directory | Files read | What it contributed |
|---|---|---|
| `inspiration/` (19 files) | All: README, directories, use-case-index, website-index, all 12 website entries, patterns, contributing | The reference spine: 12 studied sites, 22 extracted patterns, directory catalogue |
| `visual-styles/` (3) | All 3 in full | 14 interface styles + 11 texture techniques + 14-entry texture vocabulary → the possibility map |
| `evaluation/` (8) | ai-design-failures + website-visual-qa in full; checklists skimmed | 18 failure modes as hard guardrails; fixed-viewport QA loop |
| `typography/` (7) | All at principle level; selection/pairing/hierarchy carefully | Type system decisions per concept |
| `colour/` (5) | All at principle level | Role-based palettes, CVD + contrast discipline |
| `layout/` (3) | All | Grid systems, spacing scales, responsive philosophy |
| `foundations/` (5) | All | Principles, composition, Gestalt |
| `ui-ux/` (6) | All | UX/UI fundamentals, IA, interaction, responsive, implementation |
| `ux-psychology/` (1) | design-laws.md in full | 20 laws with claim-strength tiers (Von Restorff, progressive disclosure, peak-end…) |
| `motion-and-interaction/` (4) | All | Motion principles, library catalogue, scroll, microinteractions |
| `accessibility/` (4) | All | WCAG floors, contrast thresholds, testing layers |
| `information-design/` (3) | All | Hierarchy, data-viz lineage (Tufte/Bertin), diagrams |
| `graphic-design/` (6) | All | Graphic language, iconography, illustration, art direction, visual-styles history |
| `branding/` (10) | Principles level | Identity systems as analogy for per-concept systems |
| `design-systems/` (5) | All | Tokens → components → governance; per-concept token architecture |
| `methodology/` (7) | moodboards, ideation, research | Moodboard method, possibility-map method |
| `history/` (3) | All | Swiss/Ulm/Bauhaus lineage for concept 01; Rams for 08 |
| `applications/` (6) | certificates-and-documents (for 03), presentations | Document-authority patterns |
| `imagery/` (5) | All at principle level | Image treatment logic (mostly N/A — data UI) |
| `assets/` (13) | Catalogues + acquisition workflow | Asset-route knowledge; confirmed no third-party assets needed |
| `frontend-engineering/` (5) | All | CSS architecture (cascade layers, tokens), tech selection, forms/data display |
| `github-resources/` (1) | Catalogue | Verified component/QA ecosystem (kept as knowledge; deliberately not imported) |
| `references/` (8) | case-studies, bibliography carefully; rest indexed | GOV.UK/MIT/Carbon/Atlassian system lessons; provenance discipline |
| `skills/taste/` (kit) | SKILL.md + 21 reference docs (layout-v4, sections, system, copy*, cards, motion, moments, effects*, backgrounds, photos, icons, gate, scenes, diagrams, perf) + asset inventory (1,109 images inventoried; 66 WebP photos, 30 SVG brand marks, 48 object renders, 928 icons catalogued by path) | Used as *pattern knowledge* (hero grammar, hover table, one-accent rule, card craft); no kit file copied into the lab |

**Counts:** 24 top-level directories, 144 substantive knowledge files (~29,600 lines) inspected at the depths recorded above; 1,639 files under `skills/` inventoried; 805 unique URL mentions across 128 files extracted and grouped. Files not fully read are listed in the session log; none were skipped silently.

---

## 5. The 12 website entries — what each contributed

| Entry | Distilled pattern (from the library's studied entry) | Where it lands in the lab |
|---|---|---|
| Stripe | Swiss-inflected SaaS; one signature animated gradient; trust accumulates through precision | 01 (Swiss), 08 (restraint) |
| Linear | Dark elevation/glow = dark whitespace; product at real size; origin-aware motion; status-color semantics | 02 (Cockpit), 05 (Glass) |
| Vercel | Black/white monochrome; type-first motion; mono accents for commands/URLs | 01, 09 |
| Apple | Pinned scroll choreography; spec tables as luxury tables | 03 (dossier tables) |
| Figma | Managed multi-hue; each section owns a hue moment; playful rigor | 10 (warm), gallery |
| Arc | Warm pastels; voice as system kept in errors/legal; editorial rhythm | 10 |
| Family | Dawn gradients; optical centring; one-screen-one-promise; motion budget | 05, 08 |
| Superlist | Maximalism with a quiet frame; oversized kinetic type; managed seam loud↔sober | 06 (Brutalist) |
| Ramp | Serif-accent editorial fintech; tabular numerals; "the numbers ARE the marketing" | 03 (Dossier) |
| Notion | Warm-neutral friendliness; colour budget spent on meaning | 10 |
| Lusion | WebGL-first; scene-as-layout; loading as designed moment | 05, 07 (adapted to product scale) |
| Igloo Inc | Cinematic scroll with chapter skips, sound-off default, reduced-motion paths | 07 (canvas discipline) |

**Anti-copying rule honored:** patterns name the *why and the shape*; the pixels are ours. No reference's code, copy, layout skeleton, or signature effect was reproduced.

---

## 6. Interface styles → concepts (the possibility map outcome)

The 14 interface styles and 11 texture techniques were each scored for PAA suitability (evidence-heavy, operator-grade, trust-critical, dev audience). Adopted: Swiss/International (→01), dark observability as a system (→02), editorial/document (→03), industrial/HMI (→04, informed by engineering-schematic patterns), glassmorphism with discipline (→05), neo-brutalism (→06), blueprint/drafting texture vocabulary (→07), modernist minimalism (→08), retro-futurism/phosphor (→09), tactile/warm (→10). Considered and rejected as *primary* directions: neumorphism (fails WCAG floors for a data product), claymorphism (wrong emotional register), skeuomorphism full-throttle (paper metaphor already covered by 03, more honestly), liquid/fluid (motion budget vs data density), Y2K/cyberpunk (neon scarcity conflicts with evidence readability — phosphor branch merged into 09 instead), pixel/ASCII as the whole UI (kept as *accents* in 09). Bento grids appear only where a concept's philosophy warrants (07 detail sheets), never as the default dashboard arrangement.

---

## 7. External references — what was actually visited

Live-fetched during this session (structure/content only; browsers fetch text, not pixels): `linear.app`, `ramp.com`, `vercel.com`. Their *visual* characteristics in §5 come from the library's studied entries, which record their own access dates and provenance tags — this manifest does not claim fresh visual inspection of them.

Not live-visited: awwwards.com, godly.website, mobbin.com and the other directories (catalogued, with verification status, in `inspiration/directories.md`), and the 40+ github repos of `github-resources/catalogue.md` (verified by that file via GitHub API at its own access date). These informed direction-setting as distilled knowledge; nothing in the lab depends on unverified claims from them.

**Inaccessible/unresolved, recorded per the brief:** none of the library's own files were unreachable. The library's `references/source-accessibility.md` records its own historical fetch failures (Canva 403, m3.material.io JS-rendered, Olympic PDFs) — those facts were inherited as-is, not re-verified.

---

## 8. Theoretical references (routed per the frontend-design skill)

Read and applied: design fundamentals and principles (foundations/*), composition and art direction (graphic-design/art-direction.md), interface and visual styles (visual-styles/*), typography (7 files), colour (5 files), design systems and tokens (design-systems/*), UX fundamentals (ui-ux/ux-fundamentals.md — mental models, feedback, honesty §5.7), design psychology (ux-psychology/design-laws.md), information design (3 files), dashboard/data presentation (ui-ux + frontend-engineering/forms-and-data-display.md + information-design/data-visualisation.md), responsive design (ui-ux/responsive-design.md, layout/responsive-layouts.md), CSS architecture (frontend-engineering/css-architecture.md — token tiers, cascade hygiene), motion and interactions (4 files), accessibility (4 files), performance (frontend-engineering/performance.md — code-split concepts, font subsetting by weight), AI design failures (evaluation/ai-design-failures.md), visual QA (evaluation/website-visual-qa.md).

Asset-acquisition workflow (assets/acquisition-workflow.md): run; outcome = *no external assets required* (all ten concepts are data interfaces built from typography, CSS and SVG; the only "assets" are @fontsource self-hosted fonts, OFL-licensed, recorded in `design-lab/package.json`).

---

## 9. Patterns adopted (with destinations)

1. **Dark elevation as whitespace** (Linear) → 02, 05.
2. **Tabular numerals + data-as-marketing** (Ramp, system.md) → every concept's numeric surfaces.
3. **One accent <3% of a screen; 90–95% neutral interface** (system.md) → 01, 03, 08 strictly; others adapted to their material.
4. **Hover micro-layer** (motion.md hover table: card lift 2px, underline draw, button step) → all concepts, in each one's motion language.
5. **Real product UI at true size as the hero** (taste §2, Linear/Stripe) → every concept opens on the *actual run data*, not a marketing splash.
6. **Managed maximalism + quiet frame** (Superlist, interface-styles maximalism rules) → 06.
7. **Status-colour semantics with scarcity** (Linear; cyberpunk neon scarcity) → 02, 04, 09.
8. **Document authority: restraint, stamps, named absences** (applications/certificates-and-documents.md) → 03.
9. **Von Restorff isolation for the ONE thing that matters per view** (design-laws) → 06 (denied wall), 02 (unknown run), 03 (verdict stamp).
10. **Progressive disclosure: inspector drawers** (interaction-design) → 02, 07, 08.
11. **Signal-flow causal diagrams** (diagrams-and-infographics; Igloo discipline) → 07.
12. **Reduced-motion as a first-class path** (motion-principles, scroll-experiences) → all ten (global CSS floor + per-concept handling).

## 10. Patterns rejected (and why)

- **Sidebar-dashboard as default IA** — the single biggest homogenizer; banned unless a concept's philosophy independently demands a rail (only 02 and 04 pass that test, for different reasons: console zones / panel stations).
- **Scroll-jacking, parallax on text** — motion principles + taste "never" list.
- **Glass-on-glass stacking** — readability floor (only 05 uses glass, one atmosphere layer, WCAG-checked).
- **Grain/scanline over body text** — 09 keeps scanlines at ≤4% and off primary reading surfaces.
- **Purple-gradient identity** — AI-failure 4.1; explicitly banned.
- **Uniform 3-column card grids** — AI-failure 4.2; the gallery itself avoids uniform tiling.
- **Fake metrics/testimonials/logos** — AI-failure 4.18 (the lying interface); all numbers in the lab come from the seeded scenario and are marked mock.
- **Emoji as iconography** — repo voice; none anywhere in the lab.
- **WebGL/live 3D** — performance floor and product register; 07's spatiality is 2D SVG (rendered stills beat live WebGL per the library's own 3D guidance).

---

## 11. How the research shaped the ten directions

- The **possibility map** (§6) selected ten *material metaphors* — paper, console, dossier, machine, glass, signage, drawing, gallery, phosphor, desk — each answering "what is this interface made of?" differently.
- The **fit framework** (interface-styles §6) scored each metaphor against PAA's signals: evidence readability, operational trust, operator workflows, developer audience, differentiation.
- The **diversity matrix** in `DESIGN_DIRECTIONS.md` forces each concept to differ on navigation, IA, layout, type, color, surfaces, data-viz, density, motion and interaction — the dimensions the research showed are the real differentiators (not palette swaps).
- The **honesty rules** (§3) are the shared product truth that keeps all ten recognizably PAA while visually unrelated.

*This manifest records what was actually inspected. Anything not listed here was not consulted.*

---

# Wave 2 research addendum (concepts 11–20)

The wave-2 briefs were written against the same inspected library, re-reading the sources most relevant to the ten new philosophies. Nothing new was consulted that is not listed in §4; the addendum records which existing sources the new concepts drew on, and the two direct client asks.

## W2.1 The two client asks, sourced

- **11 Conversational Ledger (the chat interface).** Sources actually used: `ui-ux/interaction-design.md` (turn-taking, composer patterns, typing/presence states), the taste library's chat fragment (`skills/taste/assets/ui/chat/` — message anatomy, sealed cards, notify patterns), `ux-psychology/design-laws.md` (progressive disclosure inside message cards — digests expand, never dump). Design stance: the transcript is a *ledger reading surface*, so every agent turn cites event ids and the free-text composer answers only from seeded data with an honest fallback — no simulated model.
- **12 Ambient Agent (the ambient agent).** Sources actually used: `history/design-philosophies.md` (Weiser's calm technology — periphery and center as the interaction model, not a theme), `ux-psychology/design-laws.md` (von Restorff isolation — exactly one loud element, the attention queue), `information-design/information-hierarchy.md` (glanceability). Design stance: quiet by default, loud only for humans; the clock is honestly paused.

## W2.2 The eight further philosophies, sourced

| # | Concept | Primary sources (from §4's inspected set) |
|---|---|---|
| 13 | Bento Grid OS | `layout/grid-systems.md` (modular grids, tile proportions); `foundations/gestalt-and-perception.md` (common region); inspiration/websites Apple + Superlist (tile discipline, playful/sober balance) |
| 14 | Morning Broadsheet | `typography/editorial-design.md` (columns, folios, running heads); `visual-styles/texture-and-period-styles.md` (newsprint period branch); `applications/certificates-and-documents.md` (conferred authority, stamps) |
| 15 | Starship Bridge | `visual-styles/interface-styles.md` (sci-fi FUI discipline — fictional chrome, rigorous readability); `information-design/diagrams-and-infographics.md` (causal node-edge tracing); `motion-and-interaction/motion-principles.md` (continuous vs discrete loops/sweeps/locks) |
| 16 | Cultivated Runtime | `graphic-design/visual-styles.md` (biophilic/organic languages); `colour/colour-psychology.md` (greens, growth, calm); `ux-psychology/design-laws.md` (metaphor as structure, not decoration) |
| 17 | Soft Instrument | `visual-styles/interface-styles.md` (neumorphism rules *and* pitfalls); `foundations/elements-of-design.md` (single light source); `accessibility/accessible-colour.md` (contrast on low-separation surfaces — the concept's core risk, answered in-brief) |
| 18 | Agent Metropolis | `information-design/diagrams-and-infographics.md` (isometric/spatial diagrams); `ui-ux/information-architecture.md` (wayfinding, map-based navigation); `ux-psychology/design-laws.md` (von Restorff landmark) |
| 19 | Liquid States | `motion-and-interaction/motion-principles.md` (physics as state-change); `motion-and-interaction/microinteractions.md` (state transitions as events); `graphic-design/visual-styles.md` (material aesthetics with discipline) |
| 20 | Trust Arcade | `visual-styles/texture-and-period-styles.md` (pixel-art period branch); `ui-ux/ui-fundamentals.md` (game UI — HUD, inventory, quest logs); inspiration/websites Superlist (playful surface, sober core) |

## W2.3 Rejections that shaped wave 2

- **No second dark-telemetry concept** — 15's sci-fi bridge was briefed to differ from 02 structurally (selection-as-navigation vs console zones) after the palette was flagged as adjacent; the reviewer confirmed the composition saves it.
- **No second minimal concept** — an early "ink-wash quiet" idea was rejected as a sibling of 08 (and 12's calm already occupies the quiet register) and re-briefed into the Liquid States material study.
- **No live 3D** — 18's city is hand-authored 2D SVG isometric; the library's 3D guidance (rendered stills, performance floors) argues against live WebGL for an evidence product.
- **Chat must not fake a model** — the composer's honest fallback is a research-derived decision (the library's copy-honesty material), not a technical limitation.

*This addendum records the wave-2 sourcing. The base manifest's rule stands: anything not listed was not consulted.*
