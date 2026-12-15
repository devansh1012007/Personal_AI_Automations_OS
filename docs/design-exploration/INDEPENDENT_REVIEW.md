# PAA Design Lab — Independent Design Review

**Reviewer:** independent principal reviewer (fresh context; no implementation stake in this project)
**Date:** 2026-12-16
**Subject:** the ten-concept design exploration in `/design-lab`, the diversity claim in `DESIGN_DIRECTIONS.md` / `DESIGN_COMPARISON.md`, and the QA claims in `QA_RESULTS.md`
**Method:** full code read of the shared contract (types, scenario, registry), token + architecture audit of all ten concepts (import-graph check for component leakage), vision-model review of all ten desktop screenshots plus five mobile screenshots (02, 03, 07, 09, 10), nine pairwise screenshot comparisons, and live-browser spot checks (Playwright, own dev server on :3100) of concepts 01, 02, 03, 04, 05, 06, 07, 08, 09, 10 — interactions, focus behavior, geometric occlusion measurements, and mobile bottom-bar clearance. No files were modified except this review.

---

## 1. The diversity verdict

**Verdict: genuinely ten design philosophies — not one template in ten costumes.** The claim survives adversarial review, with two nuances worth naming.

**Evidence — code independence (verified, not taken on faith):**

- **Zero component leakage.** An import-graph audit across `src/concepts/` shows the *only* cross-directory imports in the entire concept tree are `../../data/scenario` and `../../data/types` — the sanctioned shared mock-data contract. No concept imports another concept's components, tokens, or the gallery. Each concept hand-builds its own `ui.tsx` primitives (10 different `TierBadge`/`Tile`/`Fact` implementations of the same semantics).
- **Ten genuinely independent token systems.** `--sw-` (Inter, paper/ink, 12-col grid, 150ms), `--ck-` (Plex, cockpit-black elevation, 13px base, 2.2s stream tick), `--ds-` (Fraunces/Source Sans, warm paper, 400ms page turns, stamp-thud curve), `--in-` (Barlow Condensed, graphite, 80–120ms mechanical snaps, needle-spring curve), `--gl-` (Outfit, glass fills with measured alpha tiers, 250ms depth curve), `--nb-` (Archivo Black, 3px borders, 6px hard shadows, 100ms snaps), `--bp-` (Roboto Mono, drafting navy, 1–3px strokes, 900ms signal pulses), `--mn-` (Instrument pair, 680px column, 180ms), `--rt-` (VT323/Space Mono, phosphor amber, typewriter stagger), `--ww-` (Source Serif/Nunito, sand/walnut, 220ms soft springs). Different palettes, scales, spacing systems, radii (0px in 06, 14px in 05), motion curves, focus styles.
- **Structural bets actually diverge in code, not just in CSS:** 07 is a real pannable/zoomable SVG graph with keyboard node traversal (arrow-key deltas in `graph.tsx`); 09 is a real command interpreter (`commander.ts` — I ran `open run-91bd0e`, `verify`, `help` live, all work, and `verify` prints "(MOCK)" honestly); 04's gauges compute needle rotation from value/max (verified: 34.1% → −28.6°, correct); 02 runs a real interval-driven stream with hover-hold, capped `role="log"` announcements, and reduced-motion auto-pause.

**Evidence — pairwise screenshot comparison (vision model, similarity 0–100):**

| Pair | Similarity | Reading |
|---|---|---|
| 01 vs 02 (required) | 58 | Same product skeleton (the contract), opposite bodies: print broadsheet vs ops console. "One skeleton, two bodies." |
| 03 vs 06 (required) | 32 | Document-first vs poster-first; "two philosophies over one product." |
| 05 vs 07 (required) | 30 | Both dark/spatial but structurally opposite: aggregating dashboard w/ page nav vs zoomable single-run schematic w/ tool nav. |
| 08 vs 10 (required) | 34 | Ink-on-paper vs objects-on-desk; reading experience vs workbench. |
| 04 vs 09 (required) | 30 | Supervisor wall-display vs keyboard-expert terminal; GUI-native vs CLI-native. |
| 01 vs 08 (added) | **48** | **Closest pair in the set.** Both light, restrained, sans, hairline. Differ in density (broadsheet vs 680px column), nav (masthead vs near-invisible), data presentation (ruled tables vs stacked lists). |
| 02 vs 09 (added) | 44 | Both dark/dense instruments; diverge completely in interaction grammar and color philosophy. |
| 02 vs 05 (added) | 40 | Both dark; flat telemetry cockpit vs sparse glass topology. |
| 06 vs 10 (added) | 32 | Loud vs whisper; flat hard blocks vs soft paper cards. |

**Nuance 1 — the shared skeleton is real, and it is the product, not the design.** Every concept renders the same five areas, the same run table pattern, the same attention list, the same workspaces trio. The vision model correctly identified this in the 01-vs-02 pair ("a user would be productive in the other within a minute"). This is *by contract* (§2 of DESIGN_DIRECTIONS: same functional areas, same seeded data, same honesty floor) and it is the right call — the exploration varies the design axis while holding the product axis constant. But reviewers should be clear: the diversity claim is about *presentation philosophy*, and there the claim holds; the *information architecture* is intentionally homogeneous.

**Nuance 2 — one family resemblance worth naming: 01 ↔ 08.** These two are the closest to siblings (48/100). Both are light, quiet, hairline-ruled, sans-set, red-accented. They differ structurally (high-density broadsheet vs low-density single column; numbered-chapter masthead vs near-invisible text links), but if the set needed to lose a member, 01+08 is the merge I'd make — 08 is essentially 01's reading mode. Second-weakest link: 02 is the least *radical* philosophy in the room — a Linear/Grafana-grade ops console is the most conventional answer to "what should an agent-evidence UI look like," and it carries the highest generic-dashboard risk despite the highest interaction polish. Neither point changes the verdict.

---

## 2. Per-concept mini-reviews

### 01 · Swiss Precision — Atelier Grid
The most *credible default* in the set: an engineering broadsheet where honesty vocabulary ("unknown is not failure", T1/T2 footnotes, "self-asserted (no pin)") is typeset with the same authority as the data. Evidence readability is best-in-class — ruled tables with tabular figures, a real hash-inspection dialog with a focus trap, Escape handling, and focus restore. Weaknesses: motion is deliberately near-invisible (coherent, but the least memorable motion language of the ten), and the QA-fixed responsive nits (clipped timestamps, placeholder) show the broadsheet strains at small widths. Most distinctive choice: the numbered-chapter masthead with flush-left strict modular scale. Biggest risk: it is quiet enough to be mistaken for 08; in a brand context it under-sells the radicalism of the product.

### 02 · Dark Observability Cockpit — Night Console Works
The richest interaction engineering: live event stream (2.2s tick, hover-hold, capped aria announcements), pin-to-keep, ⌘K palette (verified live), timeline scrub, filter-as-you-type. Code discipline is high ("unknown is amber, never red — unknown ≠ failure" is literally a code comment). Weaknesses: the overview inverts the product's own priority — the mediation-coverage charts carry more visual weight than the awaiting-human-decision attention item; sparklines have no axes; two filter inputs with inconsistent grammar; and it is the concept most likely to be mistaken for a generic observability dashboard (the "generic AI dashboard" risk lives here). Most distinctive choice: dark elevation as whitespace with status-only saturation. Biggest risk: density without hierarchy becomes noise exactly when it matters (03:00, incident).

### 03 · Editorial Evidence Dossier — Longform Press
The concept that most directly *argues the product thesis*: evidence as a citable document, caveats as italic legal notes, digests as footnotes, verdicts as stamps. Evidence terminology is typeset like case law, and the footnote popover has genuine focus management (Escape returns focus to the trigger — verified in code). It is also the best mobile citizen of the ten (vision review: "the concept doesn't just survive mobile — it prefers it," 8/10). Weaknesses: the desktop book-on-desk layout leaves ~30% of the canvas empty, and multiple reviewers (including this one's vision pass) initially read it as a broken layout rather than a metaphor — that misread risk is itself a design finding; the cover page defers all diff/test teasers; there is no re-run-verification interaction (the stamp just lands on chapter open). Most distinctive choice: the stamped verdict with a landing animation. Biggest risk: too slow for operations; it is a reviewer's instrument, not an operator's.

### 04 · Industrial Control Room — Bauer & Schaltwerk
The most committed metaphor: annunciator tiles with engraved labels, gauge clusters marked "MOCK EST.", guarded two-step switches for human-gate actions, and an "UNKNOWN ≠ FAILURE" principle literally engraved as a station label. Honesty is physical here — you cannot miss a tripped tile. Weaknesses: the overview is summary-level only (you're *told* a bundle is clean, you cannot inspect it from the wall); several panels run 40–70% empty; the amber family does triple duty (gate, incomplete, filter-off) and blurs; annunciator-grid gaps read as "missing panel." A vision pass claimed the gauge needles mismatch their readouts — I verified this in code and live: **false positive** (rotation is computed correctly from value/max). Most distinctive choice: guarded flip-cover switches for destructive actions. Biggest risk: skeuomorphic kitsch at product scale, and the heaviest surface treatment to maintain.

### 05 · Cybernetic Glass Architecture — Vitreous Systems
Disciplined glassmorphism (measured alphas, AA-checked inks, opaque fallback, parallax disabled for touch/reduced-motion — all verified in code). The zone-summon model works. Weaknesses are structural: the "PAA" wordmark out-shouts the attention feed; the run constellation is hover-dependent for meaning; a bottom quarter of the page is dead gradient; and — a real defect I measured live — **the persistent "mock data" footer is partially occluded by the floating dock at page end on desktop 1440×900** (142×32px overlap), which QA's "verified CLEAR" note missed. Most distinctive choice: depth-as-hierarchy — related panels literally sit near each other in z-space. Biggest risk: the concept reads more "premium landing page" than "evidence instrument," and glassmorphism ages fastest of the ten idioms.

### 06 · Neo-Brutalist Engineering — HAUPTPUNKT
Maximal honesty-as-noise: a denial is a wall, UNKNOWN is a pink hazard you cannot unsee, and the attention hero ("1 UNKNOWN OUTCOME") is the correct priority at poster scale. The two-step recovery decision is real and recorded with a MOCK marker (verified live). Weaknesses: the mid-scale typographic hierarchy is missing (poster headlines vs micro-chips with nothing between); the delta chips (+290/−60) have no legend; the agents section reads unfinished with voids; and the full-page footer strip appears to slice through cards in screenshots — live check confirms it is a standard sticky bar (screenshot artifact, consistent with QA §3). Most distinctive choice: the DENIED WALL. Biggest risk: for a *trust* product, the loudest aesthetic can undermine institutional credibility — this is the concept most likely to be vetoed by an enterprise buyer and most likely to be loved by a developer audience.

### 07 · Blueprint Engineering World — Drafting Room 4
The only concept that answers "*why* did this happen" structurally: mandate → policy gate → sandbox boundary → execution → evidence, traced by eye, with handwritten margin notes ("observed ≠ mediated"). The inspector detail sheets are genuinely dense and complete (verified live: node click opens a full mandate sheet; 80 focusable nodes; keyboard traversal in code). Weaknesses: edge semantics are ambiguous exactly where the product is subtle (does a denial short-circuit or re-enter?); node microcopy is at the legibility floor; annotation collisions with nodes; and **mobile is the weakest of the ten** — the canvas crops mid-word with no re-centering or off-canvas affordance (vision review: 5/10, "survives as an artifact preview, not a usable canvas"). Most distinctive choice: the capability boundary drawn as an enclosing polygon on the sheet. Biggest risk: a causal graph of five runs is beautiful; a causal graph of five hundred is wallpaper.

### 08 · Modernist Minimalism — Stille
The best accessibility story (semantic lists, headings, aria-live, one serif-italic human note per view — "The quietest interface is the most screen-reader-friendly" is earned) and naturally mobile-strong. Weaknesses: the minimalism mutes the product's core job — the *critical* awaiting-decision item renders with the same weight as an info note; the huge "Overview" title spends the largest visual weight on a static word; the concept flirts with indifference ("nothing is wrong" calm while a run is SIGKILLed). Most distinctive choice: exactly one serif-italic sentence per view, reserved for the human voice. Biggest risk: it is the concept most similar to another (01), and the most likely to be described as "tasteful" rather than "distinctive" — premium-SaaS anonymous.

### 09 · Retro-Futurist Terminal — Phosphor Bureau
The best interaction engineering of the ten, full stop: a real command line with history, tab completion, and honest output (`VERIFY — RE-RUNNING 7 CHECKS ON bundle-2e91ab7c (MOCK)` → `VERIFIED · EXIT 0` — verified live), F-key sections, j/k rows, function-key alternates (Alt+1–5). The concept matches PAA's *actual current user* (terminal-native operators) better than any other. Weaknesses: the attention queue truncates mid-token with no visible expand affordance — for an evidence product that is the worst possible place to ellipsize; three panes of dot-leader mono fatigue; "1 RUNS" grammar bug (real, missed by QA); and mobile is tied-worst with 07 (horizontal clipping pervasive; QA's internal-scroll containment fix prevents document overflow but not mid-token crops). Most distinctive choice: the command line as first-class navigation. Biggest risk: nostalgia tax — the audience that loves it is narrow, and the amber mono at 13px is an accessibility ceiling.

### 10 · Warm Tactile Workspace — Møbel & Mål
A genuine emotional register no other concept attempts: reviewing agent work as paperwork at a good desk, not incident response. The washi-taped attention notes, folder-flip bundles, and pinned-note model are coherent, and the evidence space carries full honest vocabulary (TierBadges: "Mediated (T2)" / "Observed (T1)", self-asserted signature — verified live and in code). Weaknesses: decoration outranks risk — the tape is the first thing you see, not the SIGKILLed run; card heights and tape placement read accidental rather than composed; "1 runs" grammar bug (real, missed by QA); critical severity rides on a ~10px dot. Most distinctive choice: pinned notes as the attention queue. Biggest risk: warmth without severity calibration reads as unserious for the moments PAA exists for (unknown outcomes, denials).

---

## 3. Score table

Scores 1–10 per criterion. **Totals are differentiated by design; no two concepts received identical criterion vectors.**

| # | Concept | Comprehension | Distinction | Hierarchy | Evidence readability | Interaction | Accessibility | Motion | Responsive | Credibility | **Total** | **Rank** |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 03 | Evidence Dossier | 9 | 9 | 7 | 9 | 7 | 8 | 8 | 8 | 9 | **74** | **1** |
| 01 | Swiss Precision | 9 | 8 | 8 | 9 | 8 | 8 | 7 | 7 | 9 | **73** | **2** |
| 04 | Industrial Control Room | 8 | 9 | 6 | 6 | 8 | 8 | 8 | 6 | 8 | **67** | **3** |
| 08 | Modernist Minimalism | 7 | 7 | 6 | 7 | 8 | 9 | 6 | 8 | 8 | **66** | **4** |
| 02 | Observability Cockpit | 8 | 7 | 6 | 7 | 9 | 8 | 8 | 6 | 7 | **66** | **5*** |
| 09 | Retro-Terminal | 8 | 9 | 6 | 6 | 9 | 7 | 8 | 4 | 8 | **65** | **6** |
| 07 | Blueprint World | 8 | 9 | 6 | 6 | 8 | 7 | 8 | 4 | 7 | **63** | **7** |
| 06 | Neo-Brutalist | 7 | 9 | 6 | 5 | 7 | 7 | 8 | 6 | 7 | **62** | **8** |
| 10 | Warm Workspace | 7 | 8 | 5 | 7 | 7 | 7 | 7 | 6 | 7 | **61** | **9** |
| 05 | Glass Architecture | 7 | 8 | 5 | 6 | 8 | 7 | 8 | 5 | 6 | **60** | **10** |

\* 08 and 02 tie at 66; 08 takes rank 4 on tie-break — its weakness (too quiet) is cheaper to fix than 02's (hierarchy inversions inside a dense console).

**Top 3 by use case:**

- **(a) Operational use:** 02 Cockpit, 04 Industrial, 09 Terminal. (02 for fleet watch/pin/decide; 04 for glanceable authority states and wall-display supervision; 09 for keyboard-native operators — which is PAA's existing audience.)
- **(b) Reviewer evidence-reading:** 03 Dossier, 01 Swiss, 08 Minimal. (03 makes reading the *point*; 01 has the best data typography and digest inspection; 08 is the calmest sustained read.)
- **(c) Brand distinctiveness:** 06 Brutalist, 09 Terminal, 07 Blueprint. (These three could not be mistaken for anyone else's product; 06 and 09 are the only concepts with a marketing-grade identity.)

---

## 4. Product-truth audit

**Overall: PASS — the honesty floor holds in all ten concepts, and it survives translation into ten visual idioms. This is arguably the exploration's most important finding.**

- **"Trusted" never appears as a key state.** Grep across all concept sources finds "trusted" only inside caveat sentences (06: the "never say trusted" explanation; 07: "…is not a statement that the key is trusted…"). The signature renders as `ed25519 · key-2026-11@workstation · self-asserted (no pin)` in every concept checked, including the subtle ones (05's sigplate, 10's evidence card).
- **UNKNOWN is never styled as failure.** Verified in code: 02 maps `unknown → amber` with the comment "unknown is amber, never red — unknown ≠ failure"; 08 maps unknown → amber; 06 reserves pink as *its own state*; 04 engraves "UNKNOWN ≠ FAILURE" on the tile; 09/10 carry the language in their own voice. The amber-family rule claimed in DESIGN_COMPARISON §3 is real in code, not just docs.
- **T1/T2 vocabulary is exact where it appears.** "Mediated (T2)" / "Observed (T1)" verbatim in 01, 02, 03, 04, 05, 06, 07, 08, 10; 09 uses the terminal-flavored "T2·MEDIATED" with the full phrase in its legend — a legitimate register shift, not a contradiction. No concept presents T1 as T2 or upgrades a file delta to a tool call (09 explicitly notes "a file delta is never upgraded to a tool call").
- **Mock honesty is persistent.** Every concept renders a "design concept NN — mock data, no runtime connected" marker; 04's gauges say "MOCK EST."; 09's verify says "(MOCK)"; 04's recorded decisions append "[MOCK]". One caveat: in 05 the marker is the footer line that the dock partially occludes at page end (see §5) — the honesty marker is technically present but can be physically hidden.
- **Missing evidence is named, not blanked** (INCOMPLETE bundle reasons rendered in 01, 03, 04, 06, 07, 08, 09, 10 checks).

No overclaim found. The one product-truth criticism that stands is *emphasis*, not wording: in 05, 08, and 10 the awaiting-human-decision item does not visually dominate its page — the words are honest, but the hierarchy under-weights the product's most important state.

---

## 5. Defects found that the QA doc missed

1. **05 — dock occludes the persistent footer at page end (desktop 1440×900).** Measured live: footer text rect overlaps the fixed dock rect by 142×32px when scrolled to bottom. QA §2 row 4 claims "verified CLEAR by scrolled-to-bottom viewport captures" — the *content* clears; the footer (the mock-data honesty marker) does not. Small, real, and ironic in which element it hits.
2. **09 & 10 — pluralization bugs.** `{w.runs} RUNS` renders "1 RUNS" (09 status board); `{w.runs} runs` renders "1 runs" (10 desk). Trivial, but both were missed, and 09's is on its hero pane.
3. **02 — attention item under-weighted vs charts.** The mediation-coverage panel outranks the "unknown outcome parked for human" item visually. Not a bug; a hierarchy defect in the concept whose whole pitch is "decide fast."
4. **06 — missing mid-scale typographic hierarchy.** Poster-scale headlines to micro-chips with nothing between; agents section reads unfinished (voids, numbering gap). QA's accepted-findings list covers clamps but not this.
5. **07 & 09 mobile — mid-token clipping persists.** QA's fixes (internal scroll containment in 09, hidden annotations in 07, toolbar scrollbar) prevent *document* overflow, but at 390px both concepts still crop content mid-word ("payments…", "migrat", node labels) — for run IDs and paths this is functional data loss, and the scroll cue is subtle enough that a vision reviewer read it as plain clipping.
6. **10 — composition reads accidental.** Inconsistent pinned-note heights and tape placement, critical run not visually prioritized, heavy default-looking search input that fights the paper aesthetic.
7. **05 — hover-dependent constellation.** Run meaning requires hover; static/screenshot review (and any print or screen-share context) loses it. A persistent-text alternative exists (attention feed) but the centerpiece itself degrades.

**QA false positives I disproved (credit where due):**

- **01 "right-edge clipping"** ("5 lineages · ledger is truth") — flagged by both the internal visual review and my independent vision pass. Live measurement: text rect ends exactly at the panel edge (flush-right alignment), no document overflow, clean at 390px. Vision models misread flush alignment as clipping; QA's DOM-measurement re-verification methodology is the right instinct.
- **04 "gauge needles mismatch readouts"** (my vision pass) — live computed rotations match value/max exactly (61,400/180,000 → −28.6°, etc.). False positive.
- **02 mobile "attention card under bottom bar"** (my vision pass) — live check at 390px scrolled to bottom: last content bottom 721px, bar top 805px. Clears. Screenshot artifact of the fixed bar, exactly as QA §3 describes.
- **06 "footer slices through cards"** — sticky footer, standard app pattern (live: `position: sticky`), screenshot artifact as QA §3 says.

**QA doc cross-check:** `qa-report.json` matches the documented results precisely (0 errors, 0 overflow, click counts identical: gallery 1, 01:5, 02:11, 03:8, 04:5, 05:11, 06:5, 07:10, 08:5, 09:5, 10:5). The doc's honest-limitations section is credible — its caveats (headless-only, blind click-through, no real screen reader) are the same gaps I found from the outside.

---

## 6. Recommendation

**Explore three directions toward a real PAA frontend, in this order:**

1. **03 Editorial Evidence Dossier** — because it is the only direction whose *form* argues the product's thesis ("trust the work, not the summary") rather than merely stating it, and because PAA's spec (§6.2's eleven-item run summary) is fundamentally a document problem. Fix first: resolve the desktop empty-right-zone (real marginalia or a wider sheet — the current dead zone gets misread as breakage by reviewers, which is a finding about the metaphor's limits, not just a layout nit); add diff/test teasers to the cover; wire a real re-verify interaction so the stamp is earned, not landed.
2. **01 Swiss Precision** — as the credible default and the best pure data-typography system in the set. It is the direction a professional team could ship with the least risk and the one whose evidence tables/digest dialogs are closest to production-grade. Fix first: give the mobile story the same authorship as the broadsheet (current mobile is clean but characterless); build out mid-scale hierarchy; decide consciously whether 08 is a mode of this concept or a separate product.
3. **09 Retro-Terminal** (wildcard) — because PAA's actual first users are terminal-native (the existing product *is* a TUI), and 09 is the only concept that respects that while adding modern information design. Its command line is genuinely the best interaction object in the lab. Fix first: truncation (two-line row reflow on narrow panes; never ellipsize run IDs); mobile reflow; pluralization nits. If the audience research says operators live in terminals, this direction jumps the queue.

**Deprioritize:** 05 Glass (hierarchy and durability problems underneath the beauty), 10 Warm (needs severity calibration before it can be trusted with the moments that matter). **Keep as brand elements, not product directions:** 06 Brutalist and 07 Blueprint — both contain ideas worth stealing (the DENIED WALL's honest scale; the capability boundary polygon) for whichever direction ships.

**The meta-finding:** the exploration's real achievement is not that it produced ten looks — it is that the honesty floor (exact T1/T2 vocabulary, self-asserted keys, unknown ≠ failure, named-missing evidence) survived translation into ten radically different idioms without a single overclaim. That is the strongest evidence in this repo that the product's truth model is design-load-bearing, and it de-risks every future frontend decision.

---

*End of review.*
