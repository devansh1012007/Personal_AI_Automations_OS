# Work ledger — 20261215-p1-make-undo-real (orchestrator-owned; source of truth for resume)

## Plan coverage

| Plan item | Summary | Disposition |
|---|---|---|
| P-101 (plan §3 P1-1) | Producer for coder file tools: capture prior bytes → attach EffectSpec to journaled call; ordering capture→PROPOSED(effect)→mutate→COMPLETED | T-101 (Wave 1, DEEP, with P-102 under ONE schema bump per Appendix B) |
| P-102 (P1-2) | file_delete effect kind + recreate-compensation; versioned payload bump with goldens + replay-total property | T-101 (same agent as P-101) |
| P-103 (P1-3) | Shell tool classification — D1 decided: option A (coarse workspace_drift effect from manifest hashes; `paa rollback --coarse` restores) | T-103 (Wave 2, DEEP; overhead measured per acceptance-7 rule) |
| P-104 (P1-4) | Pipeline completion door accepts child-declared effects, jail-validated (rpc_host + sandboxed + pipelines/journal) | T-104 (Wave 1, DEEP) |
| P-105 (P1-5) | `paa rollback` defaults to dry-run plan (newest-first, irreversibles + owners); `--yes` executes | T-105 (Wave 2) |
| P-106 (P1-6) | Limits: per-file capture cap (over-cap under rollback-required refused else irreversible+reason), symlinks-as-links, per-path lock, binary byte-exact | T-106 (Wave 2) |
| P-107 (P1-7) | Structural guard: every mutating tool attaches an effect or is classified irreversible; fails CI otherwise; default-set boundary + docs caveat (F-008) | T-107 (Wave 2) |
| Acceptance 8 | README/docs coverage matrix replaces general recoverability language | T-107 (Wave 2, docs) |
| Plan §4 (Phase 2) | Out of scope for this run | Next campaign |

## Tasks

| Task | Plan items | Domain | Class | Root cause (1 line) | Write-set | Contract-set | Env-set | Depends on | Conflicts (C#) | Wave | Agent | Status | Code commits | Report |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| T-000 | — | ops | SURFACE | n/a (registration) | run folder + templates copy | none | none | — | — | 0 | orchestrator | DONE (init commit) | (init) | — |
| T-001 | P-101/102/103 | coder/effects | DEEP | no producer feeds the built compensation machinery | own report only | none | none | — | — | 0 | W0-INV-01 | IN PROGRESS | — | reports/w0-investigation/W0-INV-01-coder-effects.md |
| T-002 | P-104/105/106/107 | pipelines/rollback/UX | DEEP | door accepts no child effects; rollback UX/dry-run absent; no capture limits; no structural guard | own report only | none | none | — | — | 0 | W0-INV-02 | IN PROGRESS | — | reports/w0-investigation/W0-INV-02-pipelines-rollback.md |
| T-101 | P-101+P-102 | coder/effects | DEEP | (from T-001 design) | coder fs_write_tools/journal + effects spec/files + tests | TOOL_CALL_* effect payload (versioned bump), new file_delete kind | none | T-001 | C6 (schema files) | 1 | W1-IMPL-01 | PENDING | — | reports/w1-impl/W1-IMPL-01-T-101.md |
| T-104 | P-104 | pipelines | DEEP | (from T-002 design) | pipelines rpc_host/sandboxed/journal + tests | paa-pipeline/1 additive field (child-declared effects) | none | T-002 | C2 (journal contract vs T-101) — resolved: T-104 owns pipelines/journal.py | 1 | W1-IMPL-02 | PENDING | — | reports/w1-impl/W1-IMPL-02-T-104.md |
| T-103 | P-103 | coder/shell | DEEP | shell effects not statically knowable (D1-A) | coder shell_tools + effects/tests | workspace_drift effect (or equivalent per investigation) | workspace hashing | T-101 | C1 (effects spec) | 2 | W2-IMPL-01 | PENDING | — | reports/w2-impl/W2-IMPL-01-T-103.md |
| T-105 | P-105 | cli/rollback | SURFACE | rollback UX lacks dry-run default | cli/main.py rollback + tests | CLI behavior (dry-run default, --yes) | none | T-101, T-104 | — | 2 | W2-IMPL-02 | PENDING | — | reports/w2-impl/W2-IMPL-02-T-105.md |
| T-106 | P-106 | effects/limits | SURFACE | no capture caps/locks/binary semantics | effects files/spec/config + tests | config keys; refusal behavior | none | T-101 | C1 (spec.py) | 2 | W2-IMPL-02 | PENDING | — | (same report as T-105, sections split) |
| T-107 | P-107 + acceptance-8 | guard/docs | SURFACE | no structural guard; docs overstate recoverability | tests/conventions or tests/effects guard + README/docs matrix | guard test contract | none | T-101..T-106 | — | 2 | W2-IMPL-03 | PENDING | — | reports/w2-impl/W2-IMPL-03-T-107.md |
| T-REV-N / T-TREV-N / T-IMPR-N / T-GATE-N | — | review/verify | — | per-wave independent review + improvement + gate | per brief | — | — | wave N | — | N | W<N>-REV-01 / TREV / IMPR / ORCH | PENDING | — | reports/w<N>-review/… |
| T-MERGE | P-101..107 | ops | — | PR, merge, post-merge verify, SUMMARY | SUMMARY.md, BOARD.md | — | — | all | — | final | orchestrator | PENDING | — | SUMMARY.md |

## Waves

### Wave 0 (investigation, read-only) — CLOSED 2026-12-15
- WAVE_BASE_SHA: (init commit; recorded in COMMS WAVE-START)
- Agents: W0-INV-01, W0-INV-02
- Pre-mortem outcome: the attach point question is ANSWERED with evidence — the coder journals via coder/journal.py TOOL_CALL_* discipline, NOT the pipelines door; the schema contract spans both and is partitioned (T-101 owns effects/spec+coder, T-104 consumes v1 kinds only). P1-4's jail premise verified HALF-TRUE (sandboxed scratch workspace deleted before the door; RpcPipelineHost zero production callers) → Option A design includes the workspace constructor-param sub-fix. Plan line anchors rpc_host.py:1160 / sandboxed.py:276 confirmed CORRECT at HEAD (F-009's ':279' does not exist — a correction of the correction).
- Status: CLOSED

### Wave 1 (schema bump + producers + door) — CLOSED 2026-12-15, 16 files changed
- Pre-mortem: (1) T-104's scoped tests read effects/spec.py while T-101 edits it — mitigated: T-104 consumes only v1 kinds whose semantics do not change, and §18 retry-once+FINDING applies both ways; (2) the golden/property blast radius (11 test clusters per INV-01 §2.3) could be under-enumerated — the implementer re-runs the full scoped suites and the reviewer re-audits; (3) the effect-id collision fix is load-bearing — the reviewer red-teams it with a facade lineage; (4) both agents are DEEP and heavy — cap 3 respected.
- WAVE_BASE_SHA: (COMMS WAVE-START line)
- Agents: W1-IMPL-01 (T-101, DEEP — effects schema bump v2 + coder producers + recovery carry + registry fixes), W1-IMPL-02 (T-104, DEEP — both completion doors accept + validate child-declared effects, Option A)
- Ownership file: ownership/W1.tsv (overlap check clean)
- Pre-mortem outcome: (1) the sibling-mid-edit risk materialized differently — BOTH implementers died mid-run to tool timeouts; recovery agents W1-IMPL-01R/02R audited the partial trees correct-per-spec, found SDK/docs/effects.md claimed-but-absent (written fresh) + 4+2 defects (validator ordering, owner-dict asserts, params_shape), fixed them with 17 total /tmp mutants RED→GREEN; (2) the blast radius missed one pin (tests/mcp_server/test_protocol.py) — the gate caught it, IMPR-01 bumped it truthfully with 3 mutants; (3) the collision fix + registry sort held under the reviewer's adversarial probes; (4) mypy drift (rollback.py:254) fixed at root cause by W1-FIX-02.
- Gate: gates/gate-w1-3.md → ruff clean / mypy clean (268 files) / pytest **7,386 passed / 246 skipped / 2 xfailed / 0 failed** (+191 collected) / conventions 19 / docssite exit 0
- Reviews: REV-01 APPROVE-WITH-CHANGES 0B/2M/4m/4n (claims audit 26/4 — phantom NEEDs + a cost claim corrected forward); TREV-01 PASS-WITH-GAPS (6/6 independent mutants RED, 0 weakened tests); delta REV-02 0B/0M/1m/1n (mutant-kill claim corrected forward). Improvement: 9 FIXED / 1 REJECTED / 10 DEFERRED (IMPR-01). Cycles used: 1/2.
- Status: CLOSED

### Wave 2 (shell drift + UX/limits + guard/matrix) — IN PROGRESS, interrupted
- W2_BASE_SHA: 2badf6b
- Agents: W2-IMPL-01 (T-103), W2-IMPL-02 (T-105+T-106), W2-IMPL-03 (T-107) — all three STARTED (COMMS 23:06-23:12) then died mid-work (infra tool timeouts; trees frozen ~28 min, no commits). Partial work: 16 modified files UNCOMMITTED in the tree; insured as download/p1-backup/w2-partial-diff-*.patch + the partial reports (W2-IMPL-01-T-103.md, W2-IMPL-02-T-105-106.md, W2-IMPL-03-T-107.md).
- W2-IMPL-01 posted a valid cross-agent NEED (COMMS 23:13:57Z): two Wave-1 pins in tests/effects/test_producer.py::TestShellPreManifest (W2-IMPL-02's write-set) must flip once drift lands — the recovery agents MUST apply it.
- RESUME PROCEDURE (per skill §18 + the P0/P1 precedent): dispatch W2-IMPL-01R/02R/03R recovery agents with the original briefs + the instruction to audit the uncommitted diffs against the build specs, complete them (fail-first honestly via /tmp mutants), verify scoped, commit with R-suffixed trailers. Then: gate → REV/TREV → triage → improve → re-gate → final integration review (BASE_SHA 35def25..HEAD) → SUMMARY → PR → CI → merge → post-merge verify → backups.
- Status: IN PROGRESS — interrupted; resume from this line.

## Deep dives
| Task | Agent | Design approved by | Report | Reviewers |
|---|---|---|---|---|
| T-101 | W1-IMPL-01 | orchestrator (after T-001 report) | reports/w1-impl/W1-IMPL-01-T-101.md | W1-REV-01 + W1-TREV-01 |
| T-104 | W1-IMPL-02 | orchestrator (after T-002 report) | reports/w1-impl/W1-IMPL-02-T-104.md | W1-REV-01 + W1-TREV-01 |
| T-103 | W2-IMPL-01 | orchestrator (D1-A decided; overhead rule applies) | reports/w2-impl/W2-IMPL-01-T-103.md | W2-REV-01 + W2-TREV-01 |

## Deferred / open items
- (from P0, unchanged) RecorderCore belt at the evals runner merge point — own DEEP task, later run.
- D1 owner confirmation — decided option A (A-001), owner may override.
- Phase 2 items (P2-1..P2-6) — next campaign, with Appendix B amendments.

## Out-of-plan discoveries
(recorded as investigators report them)

## Assumptions
see 00-mission.md (A-001..A-004)
