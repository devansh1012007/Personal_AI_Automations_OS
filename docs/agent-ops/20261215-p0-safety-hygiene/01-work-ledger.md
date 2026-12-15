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
| T-201 | P-007 | docs/board | DEEP | AGENTS.md 116 KB carries the board; board must move; 4 in-scope citations re-anchor; stub ≤3 content lines forces fail-loud | `AGENTS.md`, `docs/agent-ops/BOARD.md` (new), `docs/Audit/FINDINGS_REGISTER.md`, `docs/Audit/agent-23-docs-hygiene.md`, `.opencode/skills/paa-agent-ops/SKILL.md`, lock exclusion comment if needed | AGENTS.md line numbers (citers re-anchored) | docs-references + markdown-links locks, docssite --check | T-000, T-003, Wave 1 closed | C1/C6 (AGENTS.md) | 2 | W2-IMPL-01 | DONE — AGENTS.md 38,575 B / 569 lines; mapping corrected −561; fail-loud demonstrated | fb0a47a, c9d32c0, 8c86cdf, 6f12f05 | reports/w2-impl/W2-IMPL-01-T-201.md |
| T-202 | P-003 | deps/ci | DEEP | no lockfile; CI installs floating ranges (10 install sites; scope decision in Appendix B F-005) | `uv.lock` (new), `.github/workflows/ci.yml` (matrix shapes + shared install step), optional structural test | CI install contract (three shapes + exceptions list) | CI runner gains pinned uv | T-002, Wave 1 closed | — | 2 | W2-IMPL-02 | DONE — uv.lock 140 pkgs; gate shapes → uv sync --frozen; tripwire + 13-test lock; README sentence | afcbfa1, a6e86d8 | reports/w2-impl/W2-IMPL-02-T-202.md |
| T-REV-1 | — | review | — | independent code review of wave 1 (blind-first, claims audit) | own report only | — | — | wave 1 impl | — | 1 | W1-REV-01 | DONE — APPROVE-WITH-CHANGES, 0B/0M/3m/2n, claims 50/0 | — | reports/w1-review/REV-01.md |
| T-TREV-1 | — | review | — | independent test review of wave 1 (fail-before re-verified, mutation thinking) | own report only | — | — | wave 1 impl | — | 1 | W1-TREV-01 | DONE — APPROVE-WITH-CHANGES, 0B/0M/3m/4n, 55 RED re-verified at 660711b | — | reports/w1-review/TREV-01.md |
| T-IMPR-1 | — | improve | — | act on review findings (last change of the wave) | test-env.sh, record.py (comments), 4 test files | garage generation function (behavior-preserving refactor) | none | T-REV-1 | — | 1 | W1-IMPR-01 | DONE — 9 FIXED / 4 DEFERRED; all mutation survivors closed | 6dfc304 | reports/w1-improve/IMPR-01.md |
| T-DELTA-1 | — | review | — | lightweight delta review of the improvement commits | own report only | — | — | T-IMPR-1 | — | 1 | W1-REV-02 | DONE — APPROVE-WITH-CHANGES, 9/9 verified, 0B/0M | — | reports/w1-review/REV-02-delta.md |
| T-FIX-1 | — | repair | — | re-gate caught citation rot (FINDINGS_REGISTER.md:136 → record.py blank lines) | docs/Audit/FINDINGS_REGISTER.md | none | none | T-GATE-1 | — | 1 | W1-FIX-01 | DONE — re-anchored to recorder/core.py:292 (was wrong-module rot since creation); lock 19 green | 001381e | reports/w1-review/FIX-01.md |
| T-MERGE | all P0 | ops | — | PR, merge, post-merge verify, board close-out | SUMMARY.md, board | — | — | all | — | final | orchestrator | DONE — merged as PR #21 (1bf01dd); CI 17/17 green pre-merge; post-merge verify green | 1bf01dd | SUMMARY.md |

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

### Wave 2 (the two DEEP items) — CLOSED 2026-12-15, merged as PR #21
- W2_BASE_SHA: 9f8de28
- Agents: W2-IMPL-01 (T-201 DONE — AGENTS.md 117,511→38,575 B / 918→569 lines; BOARD.md verbatim+mapping −561; fail-loud demonstrated; 4 re-anchors; skill truth; lock exclusion comment), W2-IMPL-02 (T-202 DONE — uv.lock 140 pkgs + ci.yml gate-matrix → uv sync --frozen + pinned setup-uv + tripwire + 13-test structural lock + README sentence), W2-FIX-01 (4 routed citation re-anchors from the sibling shifts, eb45929), W2-FINAL-01 (whole-branch: APPROVE-WITH-CHANGES, 0B/0M/2m/2n, all P0 items verified landed with named commits, 219 scoped tests green)
- Ownership addendum: docs/Audit/agent-22-ci-deps.md + docs/architecture/overview.md were repaired by W2-FIX-01 under ORCH routing (their sources broke via W2-IMPL-02's commit; outside both W2 write-sets) — not a violation.
- Final gate: gates/gate-final.md → **7,195 passed / 246 skipped / 2 xfailed / 0 failed**; conventions 19; docssite exit 0; uv lock --check green
- Final review: W2-FINAL-01 APPROVE-WITH-CHANGES (0B/0M/2m/2n) — all P0 items verified landed with named commits; the 2 MINORs are ORCH close-out actions (done: status regen, ledger deferred rows)
- Status: CLOSED

### Wave 1 (surface fixes) — CLOSED 2026-12-15
- WAVE_BASE_SHA: 660711b · close HEAD: 001381e (+ report commits)
- Agents: W1-IMPL-01 (T-101 DONE, 000bff3; belt DEFERRED with evidence), W1-IMPL-02 (T-102 DONE, 02af94b/2dd521f/87d8747/96872b3), W1-IMPL-03 (T-103 DONE, 7ebca7f), W1-REV-01, W1-TREV-01, W1-IMPR-01 (6dfc304), W1-REV-02 (delta), W1-FIX-01 (001381e)
- Gates: gates/gate-w1-1.md (green, 7,171/246/2/0) → gates/gate-w1-2.md (re-gate: 1 citation-rot failure caught → repaired → **7,182 passed / 246 skipped / 2 xfailed / 0 failed** effective)
- Review findings → dispositions: 9 FIXED (incl. the DO-NOW chmod 600 on assembled garage.toml/key.txt, permission set-equality, gitignore control paths, behavior tests for secret generation, multi-item --env refusal) / 4 DEFERRED with reasons (R-W1-004/005/106/107) / 1 wrong-module citation repaired. Review/improve cycles used: 1/2
- Status: CLOSED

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
- AGENTS.md:8-11 install wording still says the pre-lockfile story (setup section is keep-set rules text; the README sentence carries the lockfile story) — follow-up wording edit, owner's call on the phrasing. (W2-FINAL-01 F-FIN-002)
- Audit-prose board mentions (sentences describing where the board lives, outside the files W2-IMPL-01 owns) — sweep candidate for a later doc pass. (W2-FINAL-01 F-FIN-002)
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
6. FINDINGS_REGISTER.md:136's `cli/record.py:253-254` citation was wrong-module transcription rot since row creation (content lives in `recorder/core.py:292`) — repaired by W1-FIX-01. (W1-FIX-01)
7. F-19-04's substance looks FIXED by 000bff3 (the sibling citation at :137-143 + row status stale) — Track B candidate. (W1-FIX-01)

## Temporary mitigations (user-approved)
none

## Assumptions
see 00-mission.md (A-001..A-004) + A-005: an npm registry version of `@anthropic-ai/claude-code` dated ≥2 weeks before 2026-12-15 exists (checked at execution; BLOCKED if none).
