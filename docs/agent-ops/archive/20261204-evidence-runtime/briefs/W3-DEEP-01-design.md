# Brief — W3-DEEP-01 (design, T-008 + T-009) · wave 3 · run 20261204-evidence-runtime

## 1. Role and mission
You are the DEEP design agent for Wave 3's report layer: T-008 (the §6.2 11-item run-summary renderer + §6.1 first-run step 3 + capture-tier row, sole cli/main.py writer) and T-009 (the versioned `paa-report/1` contract: JSON schema + text + Markdown). You write ONE design decision record covering both tasks and their seam. You are read-only on source. The operator pre-approved the plan defaults (new `src/paa/report/` module; §6.3 consumes the landed exit-code contract; T-009 rides the spec's P1.3 acceptance).

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261204-evidence-runtime/templates/STANDING-ORDERS.md` (binding)
2. `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0r-investigation/W0R-INV-cli.md` IN FULL — your design input (the 11-item map item-by-item EXISTS/PARTIAL/MISSING; the tails' current output; the wizard steps; the schema-pin patterns per contract; the citation surface; the two seam designs)
3. `NEW_PRODUCT_SPEC.md` lines 340–390 (§6.1 first-run 7 steps; §6.2 the 11 items IN ORDER; §6.3 the six states — quote every item verbatim and map it) and 309–316 (P1.3)
4. `docs/interfaces/attested-bundle-spec.md` (the exit-code table + contract style T-009 must not contradict); `src/paa/cli/{record,thread}.py` tails; `src/paa/cli/init_wizard.py`; the schema-pin module patterns T-009 must reuse (how paa-record/1 and paa-attest/1 pin their contracts)
5. `docs/plans/2026-12-13-evidence-runtime-implementation.md` — rows T-008/T-009 (E table), C (report paragraphs), I, J (citation churn), R5
6. Report templates: `templates/report-deepdive-addendum.md` + `templates/report-implementation.md`

## 3. What the design record must contain (D1..D7)
- **D1:** the `src/paa/report/` module seam (renderer pure + thin CLI wiring); the 11-item renderer IN ORDER (each item: source symbol + door where it renders — record run tail, thread show, verify output); the capture-tier row (where it surfaces: doctor? record tail? both — the investigator's operator-surfaces finding); §6.1 step 3 (harness selection in init_wizard — the R5 risk: read the wizard tests FIRST and state what must not break); T-009: the `paa-report/1` contract (version field, JSON schema module + golden round-trip + text + Markdown renderers; which existing schema-pin pattern it follows — cite it); the attest-pr render path relationship (the investigator's finding: 3 unversioned --json dicts + producer Markdown — does paa-report/1 WRAP them or replace them? decide with evidence).
- **D2 failure-mode table:** renderer on a missing/partial run dir; wizard step failure paths; schema round-trip on hostile input; version negotiation.
- **D3/D4/D5/D6/D7** per the addendum template (D7 = exact test names + files: the 11-item order golden; capture-tier row pins; wizard step tests; paa-report/1 schema round-trip + version pin + text/Markdown render goldens; which fail before).
- **Write-set declaration for BOTH implementers** (T-008 first, then T-009 — they are sequential; T-008 is the sole cli/main.py writer; T-009 touches cli/attest.py? decide — the pr render path — and the forbidden list).

## 4. Ownership and limits
WRITE-SET: `docs/agent-ops/archive/20261204-evidence-runtime/reports/w3-deep/W3-DEEP-01-design.md` + append-only COMMS lines. Everything else read-only. No commits. Read-only commands only.

## 5. Deliverables
- The design record (start early; ORCH-DIGEST first; extensive — the implementers code from it alone).
- Final message ≤ 8 lines: STATUS | agent | task | design-record path | key decisions (module seam, contract wrap-vs-replace, wizard approach) | top 3 risks | open questions for ORCH.
