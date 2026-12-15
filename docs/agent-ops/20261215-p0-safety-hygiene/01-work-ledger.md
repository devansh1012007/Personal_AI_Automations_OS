# Work ledger — 20261215-p0-safety-hygiene (orchestrator-owned; source of truth for resume)

## Plan coverage

| Plan item | Summary | Disposition |
|---|---|---|
| P-001 (plan §2 P0-1) | Rotate the chat-exposed PAT | OPERATOR action — deferred to owner, recorded open (cannot be done by agents) |
| P-002 (P0-2) | `.gitignore` patterns + untrack `.coverage` | T-102 (Wave 1) |
| P-003 (P0-3) | Introduce `uv.lock`; CI installs from it; pip-audit stays | T-202 (Wave 2, DEEP; scope decision recorded in plan Appendix B F-005) |
| P-004 (P0-4) | Pin `@anthropic-ai/claude-code` to exact version ≥2 weeks old | T-102 (Wave 1) |
| P-005 (P0-5) | F-17-07: reserved-child-env refusal for `paa record run --env` + parity test | T-101 (Wave 1; Option A+B per Appendix B) |
| P-006 (P0-6) | Doc truth sweep — SPEC 2 flip is D7/owner, NOT executed | T-103 (Wave 1; row mapping resolved per Appendix B F-003) |
| P-007 (P0-7) | Shrink AGENTS.md <40 KB: board → `docs/agent-ops/BOARD.md`, citation re-anchor | T-201 (Wave 2, DEEP; lock outcome decided: Appendix B F-002 option (c)) |
| P-008 (P0-8) | Dynamic Garage `rpc_secret` + admin token at test-env startup | T-102 (Wave 1) |
| Plan §3–§13 (Phases 1–7) | Out of scope for this run | Deferred to later runs by plan design |

## Tasks

| Task | Plan items | Domain | Class | Root cause (1 line) | Write-set | Contract-set | Env-set | Depends on | Conflicts (C#) | Wave | Agent | Status | Code commits | Report |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| T-000 | — | ops | SURFACE | n/a (registration) | run folder + plan doc + AGENTS.md row | none | none | — | — | 0 | orchestrator | DONE | 7cf8bba, bfcd61b | — |
| T-001 | plan overall | plan-review | SURFACE | plan must be verified vs code before implementation | own report only | none | none | — | — | 0 | W0-REV-PLAN | DONE | — | reports/w0-plan-review/W0-REV-PLAN.md |
| T-002 | P-002/3/4/5/8 | hygiene/code | SURFACE | verify each item's existence/root cause/blast radius before edits | own report only | none | none | — | — | 0 | W0-INV-01 | DONE | — | reports/w0-investigation/W0-INV-01-hygiene-code.md |
| T-003 | P-006/7 | docs/board | SURFACE | map citation lock + board move blast radius before edits | own report only | none | none | — | — | 0 | W0-INV-02 | DONE | — | reports/w0-investigation/W0-INV-02-docs-board.md |
| T-101 | P-005 | cli/recorder | SURFACE | `record run --env` lacks the reserved-child-env refusal `observe` has; accepted reserved keys override sandbox PATH/HOME (build_child_env caller-wins, base.py:756) | `src/paa/cli/record.py`, `tests/recorder/test_cli.py` (core.py belt REVERTED — see disposition) | CLI behavior (new refusal, byte-identical to observe) | none | T-002 | — | 1 | W1-IMPL-01 | DONE (Option A landed; Option B belt DEFERRED with evidence — the eval runner legitimately passes PYTHONPATH through RecorderCore) | 000bff3 | reports/w1-impl/W1-IMPL-01-T-101.md |
| T-102 | P-002/4/8 | hygiene | SURFACE | static secrets + unpinned dep + missing ignore patterns + tracked .coverage | `.gitignore`, `.coverage` (untrack), `.github/workflows/eval-integration.yml`, `scripts/test-env.sh`, 3 new test files | test-env startup behavior; workflow pin shape | none | T-002 | — | 1 | W1-IMPL-02 | DONE | 02af94b, 2dd521f, 87d8747, 96872b3 | reports/w1-impl/W1-IMPL-02-T-102.md |
| T-103 | P-006 | docs | SURFACE | stale doc truth (dead ref, stale header, stale rows) | `docs/plans/2026-11-21-pipeline-platform-spec.md`, `docs/plans/2026-12-13-evidence-runtime-implementation.md`, `docs/Audit/VISION_GAP_REGISTER.md` | none | none | T-003 | — | 1 | W1-IMPL-03 | DONE | 7ebca7f | reports/w1-impl/W1-IMPL-03-T-103.md |
| T-201 | P-007 | docs/board | DEEP | AGENTS.md 116 KB carries the board; board must move; 4 in-scope citations re-anchor; stub ≤3 content lines forces fail-loud | `AGENTS.md`, `docs/agent-ops/BOARD.md` (new), `docs/Audit/FINDINGS_REGISTER.md`, `docs/Audit/agent-23-docs-hygiene.md`, `.opencode/skills/paa-agent-ops/SKILL.md`, lock exclusion comment if needed | AGENTS.md line numbers (citers re-anchored) | docs-references + markdown-links locks, docssite --check | T-000, T-003, Wave 1 closed | C1/C6 (AGENTS.md) | 2 | W2-IMPL-01 | PENDING | — | reports/w2-impl/W2-IMPL-01-T-201.md |
| T-202 | P-003 | deps/ci | DEEP | no lockfile; CI installs floating ranges (10 install sites; scope decision in Appendix B F-005) | `uv.lock` (new), `.github/workflows/ci.yml` (matrix shapes + shared install step), optional structural test | CI install contract (three shapes + exceptions list) | CI runner gains pinned uv | T-002, Wave 1 closed | — | 2 | W2-IMPL-02 | PENDING | — | reports/w2-impl/W2-IMPL-02-T-202.md |
| T-REV-N / T-TREV-N / T-IMPR-N / T-GATE-N | — | review/verify | — | independent code+test review, improvement, full gate per wave | per brief | — | — | wave N impl | — | N | W<N>-REV-01 / W<N>-TREV-01 / W<N>-IMPR-01 / orchestrator | PENDING | — | reports/w<N>-review/…, gates/… |
| T-MERGE | all P0 | ops | — | PR, merge, post-merge verify, board close-out | SUMMARY.md, board | — | — | all | — | final | orchestrator | PENDING | — | SUMMARY.md |

## Waves

### Wave 0 (investigation + plan review, read-only) — CLOSED 2026-12-15
- WAVE_BASE_SHA: bfcd61b
- Agents: W0-INV-01, W0-INV-02, W0-REV-PLAN (all DONE; reports committed by ORCH per COMMS DECISION)
- Ownership file: n/a (read-only wave)
- Pre-mortem outcome: citation-lock blast radius WAS the big unknown → resolved with data (87 in-scope citations into AGENTS.md; exactly 4 break mechanically on the move + 1 silent-survival risk killed by the ≤3-content-line stub); plan review found 2 MAJORs → both dispositioned (Appendix B).
- Gate results: n/a (read-only). Scoped evidence: `pytest tests/conventions/test_docs_references.py -q` → 11 passed (W0-INV-02).
- Review findings → dispositions: F-001..F-012 recorded in plan Appendix B (2 MAJOR: one AMEND for P2 run, one DECIDED option (c)); investigation decisions D-T101/D-T102 recorded (Option B belt blessed; pin-test write-set delta blessed; SeaweedFS out of scope; `.coverage*`/`coverage.xml`/`htmlcov/` rider blessed).
- Review/improve cycles used: 0/2 (read-only wave)
- Status: CLOSED

### Wave 1 (surface fixes) — gate GREEN, in review
- WAVE_BASE_SHA: 660711b
- Agents: W1-IMPL-01 (T-101 — DONE, Option A landed 000bff3; belt rider escalated with RED evidence and DEFERRED by ORCH decision), W1-IMPL-02 (T-102 — DONE, 02af94b/2dd521f/87d8747/96872b3), W1-IMPL-03 (T-103 — DONE, 7ebca7f); all disjoint, ownership audit clean
- Gate: gates/gate-w1-1.md → ruff clean / mypy clean (267 files) / pytest **7,171 passed / 246 skipped / 2 xfailed / 0 failed** (+66 collected, exactly the new tests) / status block regenerated + green / ownership + commit audits pass
- Findings noted during the wave: W1-IMPL-02 posted 2 FINDINGs (plan's four ignore patterns do not cover nested `credentials/` dirs or uppercase `id_rsa` variants — recorded as-is per plan scope; npm 2.1.334 misses the ≥2-weeks age reading by ~4.6h → 2.1.333 pinned). W1-IMPL-03 corrected W0-INV-02's corpus-split claim with git archaeology (5 via a230b30 + 7 via ec04c6f).
- Review: W1-REV-01 + W1-TREV-01 dispatched (blind-first)
- Status: IN REVIEW
- Pre-mortem: (1) record.py/core.py insertions could shift cited lines → investigator verified no in-scope citations point into those regions; implementer re-runs the scoped conventions tests before committing. (2) Over-broad .gitignore patterns could ignore legit files → control-case assertion included (`src/paa/config.py` must NOT be ignored). (3) test-env.sh edit could break seaweed/redis paths → structural tests assert the seaweed section untouched; scoped deployment tests. (4) npm registry may lack a ≥2-week-old version → registry checked first; if none, BLOCKED per stop conditions. (5) three concurrent committers → explicit-path commits only, index.lock retry protocol, disjoint write-sets verified.
- Gate results: pending
- Review findings → dispositions: pending
- Status: IN PROGRESS

## Deep dives
| Task | Agent | Design approved by | Report | Reviewers |
|---|---|---|---|---|
| T-201 | W2-IMPL-01 | orchestrator (decision recorded: Appendix B F-002 option (c) + W0-INV-02 §1 layout) | reports/w2-impl/W2-IMPL-01-T-201.md | W2-REV-01 + W2-TREV-01 |
| T-202 | W2-IMPL-02 | orchestrator (scope decision: Appendix B F-005) | reports/w2-impl/W2-IMPL-02-T-202.md | W2-REV-01 + W2-TREV-01 |

## Deferred / open items
- P-001 PAT rotation — operator action; ledger row stays open until the owner confirms rotation.
- D7 SPEC 2 APPROVED-LANDED flip — owner decision; deliberately not executed in T-103.
- RecorderCore reserved-key belt — DEFERRED (ORCH decision, 2026-12-15): the eval runner legitimately feeds `PYTHONPATH` through `RecorderCore.record` (`evals/runner.py:650-656`, the documented checkout seam), so an unconditional core belt breaks it (W1-IMPL-01 captured the RED). Re-target the belt at the evals runner merge point — the never-landed D1-B3/T-007 contract — as its own DEEP task; W1-IMPL-01's ready-made guard+tests live in `reports/w1-impl/W1-IMPL-01-T-101.md` §12.2.
- gitignore coverage limits: the plan's four patterns do not match nested `credentials/` dirs or uppercase `ID_RSA` (git semantics; W1-IMPL-02 FINDING) — Track B candidate if the operator wants `**/credentials*.json` + `ID_RSA*`.
- `build_child_env` reserved-key choke point (Option C) — deferred to its own DEEP task in a later run (behavior change for every sandbox consumer; needs a caller audit). Source: W0-INV-01 §P-005 Option C.
- P0-3 named exceptions: deploy.yml, eval-integration.yml, Dockerfile installs stay pip-based for now (Appendix B F-005).
- Future-run amendments from the plan review: P2-3 cross-process boundary + fail-first (F-001), P2-1 explicit unattended signal (F-007), P1-7 default-set boundary (F-008), P4-3 workflow_run properties (F-012), D1 option-A overhead measurement (review Q6).
- CI green-from-lockfile on all three install shapes — verified on GitHub CI post-merge; local gate is the pre-merge authority.

## Out-of-plan discoveries
1. Static SeaweedFS credentials in test-env.sh (`:169-171,239`) — same class as P0-8, outside its stated scope; Track B triage. (W0-INV-01 §3.1)
2. CI S3 creds static-by-design — job-scoped, self-classified "not a secret" (ci.yml:136-138); no action. (W0-INV-01 §3.2)
3. Vestigial `export GARAGE_RPC_SECRET` line — folded into T-102's garage block edit. (W0-INV-01 §3.3)
4. Stale audit row w1_a20 (findings-ledger.csv:344, "_RESERVED_CHILD_ENV misses LD_AUDIT and DYLD_*") is ALREADY-FIXED by the T-006 promotion — Track B: close as won't-fix/stale with reason. (W0-INV-01 §3.4)
5. F-23-18 register row (FINDINGS_REGISTER.md:311) quotes an anchor that no longer matches AGENTS.md:575 even before the move — T-201 decides its disposition (likely FIXED-by-adb5e81) during re-anchor. (W0-INV-02 §3)

## Temporary mitigations (user-approved)
none

## Assumptions
see 00-mission.md (A-001..A-004) + A-005: an npm registry version of `@anthropic-ai/claude-code` dated ≥2 weeks before 2026-12-15 exists (checked at execution; BLOCKED if none).
