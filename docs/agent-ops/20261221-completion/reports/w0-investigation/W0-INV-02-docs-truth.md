# Docs truth sweep — W0-INV-02 — B3 part 1 (VISION/ROADMAP/gap register/plan-doc inventory)

ORCH-DIGEST:START
status: DONE
task: W0-INV-02 (plan item B3 part 1; read-only investigation)
confidence: high
files_changed: 1 (docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-02-docs-truth.md — this file)
commits: none — read-only
tests: [RAN .venv/bin/python -m pytest tests/agents/test_routing_corpus.py -q -> 4 passed]; [RAN .venv/bin/python scripts/verify_code_map_refs.py -> 15 broken references (B2's scope, unchanged)]
needs_followup: Wave-1 must execute the E1–E7 edit list (9 files, ~40 localized edits + 2 plan-doc archives); audit's wave SHAs 44ffe564/eff14b40/ef3e4d1c/e13e8878 do NOT resolve in this repo — cite in-repo SHAs
contracts_changed: none
ownership_violations: 0
digest_lines: 12
ORCH-DIGEST:END

## Verification of the claim

Inputs read: brief, STANDING-ORDERS, 00-mission, audit §8.4/§3, AGENTS.md:321-332 (known-stale do-not-chase list) and AGENTS.md:488-503 (path:line rule), COMMS.md (last line read: the 2026-12-21T13:13:50Z ORCH WAVE-0 DECISION). Branch verified `ops/20261221-completion` @ 89ce8665 [RAN git branch --show-current].

Key verified facts (all citations read, non-blank, exact):
- PR #70 = merge `35783ab6` (parent2 `ec78ab40`), 97 commits in range `5a97c37e..ec78ab40` [RAN git cat-file/rev-list].
- The audit's wave SHAs `44ffe564`, `eff14b40`, `ef3e4d1c`, `e13e8878` DO NOT resolve in this repo [RAN git rev-parse --verify -> NOT FOUND for all four]. They are session-local SHAs; in-repo equivalents (commit list below) must be cited instead. The audit is otherwise directionally accurate.
- Interop evidence in-repo: PR body `docs/agent-ops/20261218-interop-platform-pr/PR_BODY.md:1-125`; reports `docs/agent-ops/reports/harness-conformance-20261221.md:11` (CONFORMANT, 24 rows), `routing-corpus-20261221.md:7` (50/50), `routing-eval-20261221.md:7` (50/50), `acp-live-smoke-20261221.md:7` (PASS).
- Code surfaces [VERIFIED]: dispatch adapters `src/paa/agents/internal_adapter.py`, `acp_adapter.py`, `command_adapter.py`, `invocation.py`; `PackageTrustBoundary` protocol `src/paa/agents/dispatch.py:582`; orchestrator seam `src/paa/agents/orchestrator.py:248` (param), `:282` (assignment); RPC host serves call_agent/gate/policy.check `src/paa/pipelines/rpc_host.py:68-131`; discovery `src/paa/models/discovery.py:339` + knobs `src/paa/config.py:809,816`; descriptor `src/paa/models/provider_descriptor.py:233`; negotiation `src/paa/models/negotiation.py:466` (`RequirementSet:215`, `DiscoveryBoundary:633`); typed blocks `src/paa/models/adapter_blocks.py:108,164,236`; specialist installer `src/paa/marketplace/specialist_installer.py:1,248`; TS SDK `sdk/typescript/src/index.ts:17` (PROTOCOL_VERSION "paa-pipeline/1").
- Tests [VERIFIED files exist]: `tests/agents/test_dispatch.py`, `test_acp_adapter.py`, `test_command_adapter.py`, `test_internal_adapter.py`, `test_child_lifecycle.py`, `test_routing_corpus.py`, `test_specialist_dispatch.py`; `tests/models/test_adapter_blocks.py`, `test_discovery.py`, `test_negotiation.py`, `test_provider_descriptor.py`, `test_provider_conformance.py`; `tests/pipelines/test_rpc_reshaped.py`, `test_rpc_host.py`, `test_run_tokens.py`; `tests/marketplace/test_specialist_installer.py`, `test_specialist_package.py`, `test_specialist_runtime.py`.
- Docs-lock scope [VERIFIED tests/conventions/test_docs_references.py:186-188]: scope `docs/` + README.md + AGENTS.md; excluded dirs exactly `docs/agent-ops` and `docs/plans` — so `docs/Audit/*.md` citations ARE lock-checked.
- `AcceptMode` (off/observe/auto) landed for unattended surfaces: `src/paa/core/types.py:1033` (class), `:1060-1064` (interactive ask resolver explicitly deferred). Trigger events `src/paa/core/types.py:577-578`.
- `StallWatchdog` `src/paa/ledger/watchdog.py:100`; JSONL export `src/paa/ledger/export.py:9` (envelope `paa-export/1`), `:103` (`export_jsonl`), CLI `src/paa/cli/main.py:395` (`ledger export`). No upcasters anywhere in src [RAN rg 'upcast' src/ -> 0 hits].
- Broker v0 `src/paa/credentials/broker.py` + `tests/credentials/test_broker.py`; connector manifests `src/paa/connectors/manifest.py`.
- Ambient campaign CLOSED in board: `docs/agent-ops/BOARD.md:335-350` (landed list incl. broker, connector manifests, JSONL export, watchdog, accept-mode doors; G1 session resolved 2026-12-18); campaign summary `docs/agent-ops/20261218-ambient-orchestrator/SUMMARY.md:12`.
- `docs/user_guide.md` exists (21,270 bytes) and is indexed from `README.md:41` and `docs/README.md:64` — the 2026-11-08 user-guide plan is delivered.
- Version: `pyproject.toml:7` = `4.2.0` (VISION:5 still says "PAA 4.1" — stale). README generated status `README.md:329`: 305 src files, 158,421 physical lines, 9,250 tests collected.
- Archive convention [VERIFIED]: `docs/plans/archive/README.md:1-11` (verbatim move + one-line dated status banner) and precedent commit `3243ebad` (2026-12-19, "chore(archive): archive fully-implemented plan docs; add interop CODE_MAP" — archived 4 docs with banners and re-pointed 24 locked ADR references).
- VISION:193 agent-harnesses row was updated by `886cee83` (2026-12-21) [VERIFIED git show — the only VISION edit in PR #70]. Its §-references are correct: interop spec §5.3 IS "Dispatcher selection and refusal contract" [VERIFIED docs/plans/2026-12-19-interop-platform-completion-spec.md:174].

## Root cause / design

The docs drift is the documented pattern: VISION/ROADMAP were last reviewed pre-ambient-campaign (2026-12-18 / 2026-11-06) and carry future-tense promises for work that has since landed ("land in the 2026-12-18 campaign" x4), plus two now-false "Not true yet" claims, while PR #70's own doc updates (886cee83) fixed only the one row it directly touched. The gap register and the plan docs are dated artifacts whose status text was never dispositioned against the merge. The remedy is a bounded, evidence-cited edit list (below), not a rewrite: each edit changes the minimum text needed to make the claim true, cites path:line or a command/report, and never upgrades a status without evidence.

## Changes / findings

### 1. Plan-doc inventory and classification (task 1)

Live docs in `docs/plans/` (8 files + archive/):

| Doc | Classification | Evidence |
|---|---|---|
| `2026-12-19-paa-master-completion-spec.md` | LIVE — the operative backlog this run executes (B/C/D lists remain) | audit §2 score 6/13; 00-mission.md:29-45 |
| `2026-12-19-interop-platform-completion-spec.md` | LIVE — implemented via PR #70 but with named acceptance debt (C1–C7); header still says "Current implementation PR: #49" (stale) | PR_BODY.md:89-124 (deferrals); audit §5 table |
| `2026-12-18-ambient-orchestrator.md` | **FULLY-IMPLEMENTED → archive candidate E1** | BOARD.md:335-350 (closed campaign: all §1 items 1–11 landed; G1 harness session 2026-12-18; only operator-gated remainders, which live in the master spec); SUMMARY.md:12; ambient PR #46 merge `b732d1ee` |
| `2026-11-08-user-guide.md` | **FULLY-IMPLEMENTED → archive candidate E2** | docs/user_guide.md exists; README.md:41 + docs/README.md:64 index it; BOARD.md:349 |
| `2026-12-15-paa-next-phases.md` | LIVE (not archive) — open operator rows P0-1, D5/D6/D7, P6/P7; §0 annotation has one stale clause (E8a) | plan:12 annotation; BOARD.md closed-campaign records |
| `2026-11-21-next-spec-2.md` | LIVE (archive DEFERRED) — W4–W8 landed but the APPROVED-LANDED flip is the owner's, and line-locked citations exist (`docs/Audit/agent-24-vision-roadmap.md:33,162,286` cite `docs/plans/2026-11-21-next-spec-2.md:32` etc.) that would break on move | plan:3 status; lock scope tests/conventions/test_docs_references.py:186-188 |
| `2026-11-27-multi-user-design.md` | LIVE by design (gated: "after Product Hunt launch") | plan:2-7 |
| `2026-11-27-polish-roadmap.md` | LIVE (Docker live-server pass operator-gated) | plan:3-4 |

Archive convention to follow for E1/E2 (from 3243ebad): `git mv` the file verbatim into `docs/plans/archive/`, prepend `> **Status:** ARCHIVED <date> — <one-line why>; see <evidence>`, re-point live references (for E1: ADR-0059/0060/0061/0062 reference lines + `docs/plans/archive/README.md:8`, which today wrongly names the ambient plan as "the current work plan").

### 2. VISION.md verification (task 2)

Rows PR #70 touched or that make interop/dispatch/packages/providers claims:

| VISION loc | Claim | Verdict | Evidence |
|---|---|---|---|
| :5 | "Last reviewed: 2026-12-18 · Applies to PAA 4.1" | STALE (version) | pyproject.toml:7 = 4.2.0 |
| :191 | Editors/UIs "Built (v1 — ADR-0053, `paa acp serve` + mediated client)" | TRUE | unchanged by PR #70; audit §7.1 (hardening/Zed unverified, correctly not claimed) |
| :193 | Agent harnesses "Built, offline-conformant (interop PR #70: mandate-aware §5.3 dispatcher …; §10.5 credential-backed vendor smoke still owed)" | TRUE (updated by 886cee83; §-refs verified) | interop spec §5.3 = :174; reports above; PR_BODY.md:99-107 |
| :194 | Front-half executor port "Planned; feasibility unverified" | TRUE | H2.7 spike still not run (audit §7.6) |
| :196 | Event export "Planned" | HALF-STALE — JSONL half shipped | src/paa/ledger/export.py:9,103; src/paa/cli/main.py:395 |
| :190 | Models row "Provider registry and escalation router | Built" | TRUE but understated (optional add: controlled discovery default-off) | src/paa/models/discovery.py:339; config.py:809 |
| :226-231 | Horizon 0 "signed-package marketplace (metadata path)" | UNDERSTATED — specialist .paapkg installer + gated runtime landed; production Runtime wiring pending (C1) | specialist_installer.py:1; tests/marketplace/test_specialist_*.py; audit C1 |
| :241-244 | Mandate/trigger events "land in the 2026-12-18 campaign" | STALE future tense — landed | BOARD.md:342; src/paa/core/types.py:577-578 |
| :281-284 | ledger-stall watchdog "lands in the 2026-12-18 campaign" | STALE future tense — landed | src/paa/ledger/watchdog.py:100; BOARD.md:347 |
| :279-289 | observe/eval harness claims | TRUE | SUMMARY.md:12; paa eval exists |

### 3. ROADMAP.md verification (task 3)

| ROADMAP loc | Claim | Verdict | Evidence |
|---|---|---|---|
| :3 | "Last reviewed: 2026-11-06" | STALE date | — |
| :30-33 | measured block pinned at `4ac96db` (52k lines / 3,145 tests) | STALE measurement (README:329 now 305 files / 158,421 lines / 9,250 tests) — README block is the authority | README.md:329 |
| :43-44 | "No frontier model has driven a task end to end. Every end-to-end run uses an injected model" | PARTIALLY STALE — a real-model real-harness session ran 2026-12-18 (free-tier flint, journaled); frontier/product run still owed | ambient plan §0.7 (plan:20); BOARD.md:350 |
| :48-52 | "proven on drills and demos only — no arbitrary real harness driven end to end" + "No supported way exists to replace the built-in agentic loop" | FIRST half stale (2026-12-18 opencode session); LAST clause FALSE — pipelines platform replaces the loop | plan:20; src/paa/pipelines/registry.py:419; src/paa/cli/main.py:154-156; VISION.md:197 |
| :80 (H1.4) | trigger/eligibility events "land in the 2026-12-18 campaign" | STALE future tense — landed | types.py:577-578; BOARD.md:342 |
| :99 (H2.2) | "compatibility policy, payload upcasters, and JSONL export land in the 2026-12-18 campaign" | PARTIAL — JSONL landed; upcasters/compat policy did NOT | export.py:9; [RAN rg 'upcast' src/ -> 0] |
| :102 (H2.5) | Credential broker — no status marker | UPDATE — v0 landed | src/paa/credentials/broker.py; tests/credentials/test_broker.py; BOARD.md:347 |
| :118 (H3.2) | "still open (no accept/observe mode exists in PermissionMode)" | PARTIAL — AcceptMode landed for unattended surfaces; interactive resolver open | types.py:1033, 1060-1064 |
| :119 (H3.3) | ledger-stall watchdog "lands in the 2026-12-18 campaign" | STALE future tense — landed | watchdog.py:100 |
| H2.1/H3.1/H3.6/H1.6/H3.4/H3.5/H3.7 rows | no false claims found | TRUE | audit cross-check |
| :230-231 | Cross-cutting "fill the ADR bodies that are index-only" | Already covered by AGENTS.md known-stale ADR-0057 note — DO NOT chase (brief rule) | AGENTS.md:321-327 |

### 4. VISION_GAP_REGISTER.md disposition (task 4)

All 673 findings rows have terminal dispositions; do not resurrect. The register itself is an undated-but-historical audit artifact whose "Overall judgment" (~35-40% of H1-3 met) predates both the ambient campaign and PR #70. Rows it lists that PR #70 now resolves or half-resolves: "Event export / versioned envelope — Not started" (JSONL half shipped), "Task-scoped composition / pipelines — production doors stubbed (F-15-01)" (RPC authority surface now served, but the compose delegation stub `src/paa/pipelines/compose.py:819-833` is still stub-marked — do NOT claim resolution), and the capability set the register never had (discovery/negotiation, typed blocks, specialist packages, cross-harness conformance). Rows it lists that remain true: retention, portability/DR, attention metrics, the scored-real-model G1 run, broker canary. Proposed treatment: dated addendum only (E5).

## The ordered edit list (task 5 — this becomes Wave-1 work)

Order chosen: cheapest + unblocking first (archive pointer fix), then VISION, ROADMAP, gap register, then the two spec headers.

- **E1 — Archive `docs/plans/2026-12-18-ambient-orchestrator.md`** (git mv to `docs/plans/archive/` + banner: "ARCHIVED 2026-12-21 — fully implemented; ambient campaign merged as PR #46 (`b732d1ee`); evidence: docs/agent-ops/20261218-ambient-orchestrator/SUMMARY.md, BOARD.md:335-350; operator-gated remainders live in the master completion spec"). Companions: `docs/plans/archive/README.md:8` ("current work plan is …ambient-orchestrator.md" → master completion spec); re-point plan-path references in ADR-0059:11, ADR-0061:14, ADR-0062, ADR-0060 (bare paths — not lock-checked, but re-pointed per the 3243ebad precedent). Write-set: 6 files.
- **E2 — Archive `docs/plans/2026-11-08-user-guide.md`** (banner: "ARCHIVED 2026-12-21 — delivered as docs/user_guide.md (indexed README.md:41, docs/README.md:64) by the 2026-12-18 ambient campaign"). No live references (only docs/Audit/inventory.json, JSON, unchecked). Write-set: 1 file.
- **E3 — `docs/VISION.md`, 6 localized edits**: :5 date+version → "2026-12-21 · PAA 4.2.0" (pyproject.toml:7); :193 append "installer→Runtime wiring pending (C1)" clause [src/paa/agents/orchestrator.py:248 — the seam exists; Runtime.build's ChiefOrchestrator construction at src/paa/runtime.py:936 passes no `package_trust_boundary`, verified post-run 2026-12-21 and corroborating the audit's C1]; :196 → "JSONL shipped (`paa ledger export`, `paa-export/1` — src/paa/ledger/export.py:9); OpenTelemetry planned"; :190 optional add "(+ controlled provider discovery, default-off — src/paa/models/discovery.py:339)"; :226-231 Horizon 0 signed-packages clause → "+ specialist .paapkg installs with gated runtime (PR #70); production Runtime wiring pending"; :243-244 and :281-284 future-tense → "landed (2026-12-18)". Write-set: 1 file.
- **E4 — `docs/ROADMAP.md`, ~9 localized edits**: :3 date; :30-33 measured block → point at README.md:329 generated status + one dated figure; :43-52 rewrite the two stale "Not true yet" bullets (real-model session 2026-12-18 recorded; frontier/product run owed; pipelines replace the loop — registry.py:419, cli/main.py:154); :80 H1.4 "landed (2026-12-18)"; :99 H2.2 JSONL landed + upcasters open; :102 H2.5 add broker-v0 status; :118 H3.2 AcceptMode partial; :119 H3.3 landed. Leave :230-231 ADR row (AGENTS.md known-stale). Write-set: 1 file.
- **E5 — `docs/Audit/VISION_GAP_REGISTER.md`**: append dated "## 2026-12-21 addendum — interop completion (PR #70) reconciliation" (register rows now resolved/half-resolved with links; explicitly non-resolved list; no edits to historical rows). Write-set: 1 file.
- **E6 — `docs/plans/2026-12-19-paa-master-completion-spec.md`**: header :6-8 ("Target branch / Current integration PR: #49" → merged #49/#50/#51 + #70 `35783ab6`, executed by run 20261221-completion) + one compact §5→evidence link table (WS → PR body, reports, test files listed above). This is the audit B3 "master spec completion links" requirement. Write-set: 1 file, header + ~12-row table.
- **E7 — `docs/plans/2026-12-19-interop-platform-completion-spec.md`**: header :3-7 status → "Implemented via PR #70 (merged 2026-12-21); named acceptance debt tracked in the master spec + 2026-12-21 audit"; add a short post-merge note above §2.3 naming which §2.3 limitation rows are now resolved (external dispatch, budget enforcement, RPC methods served) vs still true (installer wiring, vendor smoke, corpus-pin coupling). Write-set: 1 file.
- **E8 — NOT archived, with one annotation edit**: `docs/plans/2026-12-15-paa-next-phases.md:12` — "P2 (minus the cost ceiling)" → "P2 (cost ceiling landed 2026-12-18 via ambient PR #46; BOARD.md:345)". next-spec-2 archiving is DEFERRED (owner flip pending; would break docs/Audit/agent-24-vision-roadmap.md:33,162,286 line-locked citations — needs a reference re-point first; propose for a later wave with the owner's call). Write-set: 1 file.

Estimated Wave-1 write-set for B3-part-1 (mine): ~12 files, ~40 localized edits + 2 git-mv archives. (B2's CODE_MAP re-pin is the other half of B3's unblocking and is separately owned.)

## Long-run test (Source/Load/Hostile/Operability/Reversal)

- Source: every proposed edit cites a read line (path:line house rule AGENTS.md:488-504); status upgrades only where code + tests + board/PR evidence exist.
- Load: the edit list is idempotent — each edit is independent; partial application leaves no false claim (each old→new is locally true).
- Hostile input: the edits never widen a capability claim; the two places where merged code still lags (installer wiring, vendor smoke) are stated as pending, and the F-15-01 compose stub is explicitly NOT claimed resolved.
- Operability: the wave-1 executor can verify each edit by re-running the citations (`rg -n` the cited line) and `tests/conventions/test_docs_references.py` for lock coverage.
- Reversal: reverting any single edit restores the previous (stale) text — detectable by the next truth sweep re-flagging the same rows; the archive moves are reversible by git mv back.

## Out-of-scope findings

1. The audit's wave SHAs (44ffe564/eff14b40/ef3e4d1c/e13e8878) do not resolve in this repo [VERIFIED NOT FOUND] — any Wave-1 evidence table must use in-repo SHAs (e.g. 054a1a3c W1 mandate/budgets; 4c5b62b0+62fdf5a1 W2 adapters; 73c0036a+9117538a W3 RPC; 18c03f1d+2058008d+41f58ff9 W4 packages; 0664698f+241d6c59+59186669 W5 discovery; 6b72c049+e9e195eb W6 blocks; 20fa8484+8ecc01b4+e7194f7a W7 conformance) or the merge `35783ab6`.
2. `docs/plans/archive/README.md:8` names the ambient plan as "the current work plan" — stale independent of archiving (fixed by E1's companion edit).
3. `docs/plans/2026-12-18-ambient-orchestrator.md:38` ("Not built here: … the harness session remains") contradicts its own §0.7 record (line 20) that the session ran 2026-12-18 — resolved by archiving (history, not guidance) rather than editing.
4. CODE_MAP.md has 15 broken line anchors [RAN verify_code_map_refs.py -> 15 broken] — owned by B2/W0 other agent; not touched.
5. BOARD.md has no interop PR #70 campaign row yet (interop tracking lived in the PR body + download/interop-plan/); if the orchestrator wants board parity at the wave boundary, that is the orchestrator's own write (hotspot, single-writer).
