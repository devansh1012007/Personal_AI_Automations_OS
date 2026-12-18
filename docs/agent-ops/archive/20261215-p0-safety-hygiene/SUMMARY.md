# SUMMARY — 20261215-p0-safety-hygiene
Branch: `ops/20261215-p0-safety-hygiene` · Base: `1b534b6` · Waves: 0–2 + final · Agents: 15 · Dates: 2026-12-15 · Merged as PR #21 (close-out rides this PR)

## 1. Outcome in brief
Phase 0 of the adopted plan (P0-2..P0-8) is DONE: the compiled `.coverage` binary and committed test credentials are out of the repo, secret-material ignore patterns with fail-first locks are in, the npm dependency is pinned with a structural lock, `paa record run --env` now refuses reserved child-env keys exactly like `observe` (F-17-07 closed), the doc-truth sweep landed, the 77.4 KB live board moved out of AGENTS.md (117,511 → 38,575 bytes) with the citation-lock handled by an explicit, documented decision, and CI's gate matrix installs from a committed `uv.lock` with a tripwire. P0-1 (PAT rotation) remains operator-owned and open. Final local gate: ruff clean / mypy clean (267 files) / **7,195 passed / 246 skipped / 2 xfailed / 0 failed** / all convention locks + docssite + `uv lock --check` green. Four independent reviews (2 code, 1 test-quality, 1 whole-branch final) — **zero BLOCKER, zero MAJOR findings**.

## 2. Plan coverage
| Plan item | Task | Status | Commits | Report |
|---|---|---|---|---|
| P-001 (P0-1) rotate PAT | — | OPEN — operator action (recorded; pickaxe-verified not in repo/history) | — | — |
| P-002 (P0-2) gitignore + untrack | T-102 | DONE | 02af94b | reports/w1-impl/W1-IMPL-02-T-102.md |
| P-003 (P0-3) lockfile + CI | T-202 | DONE (named exceptions: deploy/eval/Dockerfile) | afcbfa1, a6e86d8 | reports/w2-impl/W2-IMPL-02-T-202.md |
| P-004 (P0-4) npm pin | T-102 | DONE (@2.1.333 ≥2w old) | 2dd521f | reports/w1-impl/W1-IMPL-02-T-102.md |
| P-005 (P0-5) F-17-07 parity | T-101 | DONE (Option A; core belt DEFERRED with evidence) | 000bff3 | reports/w1-impl/W1-IMPL-01-T-101.md |
| P-006 (P0-6) doc truth sweep | T-103 | DONE (D7 untouched, owner's) | 7ebca7f | reports/w1-impl/W1-IMPL-03-T-103.md |
| P-007 (P0-7) board move | T-201 | DONE (AGENTS.md <40 KB; decision F-002(c)) | fb0a47a, c9d32c0, 8c86cdf, 6f12f05 | reports/w2-impl/W2-IMPL-01-T-201.md |
| P-008 (P0-8) dynamic test creds | T-102 | DONE (write-once, 0600, restart-safe) | 87d8747, 6dfc304 | reports/w1-impl/W1-IMPL-02-T-102.md |
| Integration repairs | T-FIX-1, W2-FIX-01 | DONE | 001381e, eb45929 | reports/w1-review/FIX-01.md, reports/w2-review/FIX-01.md |

## 3. Changes by domain
- **Repo hygiene**: `.gitignore` (+6 patterns incl. blessed rider), `.coverage` untracked (was committed, 122,880 B).
- **Supply chain**: `eval-integration.yml` npm pin; `uv.lock` (140 packages) + `ci.yml` gate-matrix `uv sync --frozen` + digest-pinned setup-uv + `uv lock --check` tripwire + LOCK EXCEPTIONS block + 13-test structural lock; README install sentence.
- **CLI/security**: `src/paa/cli/record.py` reserved-key refusal (canonical `RESERVED_CHILD_ENV`, byte-identical observe parity, fail-first parity test, multi-item refusal test).
- **Scripts**: `scripts/test-env.sh` — Garage secrets generated write-once at startup (openssl + PATH-restricted urandom fallback), 0600 everywhere incl. assembled toml/key files, restart-with-persisted-data invariant preserved; `generate_garage_secret` function (behavior-preserving refactor) under behavior tests.
- **Docs/board**: `AGENTS.md` 918→569 lines / 38,575 B with ≤3-content-line fail-loud stub; `docs/agent-ops/BOARD.md` (verbatim + provenance + corrected mapping offset −561); 9 citation re-anchors across the run (all read-verified); `docs/plans/` truth fixes; `VISION_GAP_REGISTER.md` rows re-marked with wave/PR evidence; `paa-agent-ops` skill board section truth-updated; lock exclusion comment names BOARD.md.
- **Plan governance**: adopted plan persisted with provenance; independent plan review dispositions in its Appendix B (12 findings).

## 4. Deep-Dive Spotlight
- **T-201 board move** (W2-IMPL-01): decision F-002 option (c) — deliberate de-locking documented; fail-loud stub (≤570 lines) makes `AGENTS.md:566-571` break mechanically; mapping offset corrected −564→−561 by measurement; verbatim-preservation diff recorded. Rollback: revert fb0a47a (single commit restores the board inline). Report: reports/w2-impl/W2-IMPL-01-T-201.md.
- **T-202 lockfile** (W2-IMPL-02): gate-matrix-only conversion with named exceptions; throwaway-venv proof from the lock; D5 rollback = revert a6e86d8 (CI returns to pip installs; lockfile remains inert). Report: reports/w2-impl/W2-IMPL-02-T-202.md.

## 5. Verification evidence
Local final gate (2-core host): ruff 0 / mypy 0 (267 files) / pytest 7,195 passed / 246 skipped / 2 xfailed / 0 failed (gates/gate-final.md; intermediate gates gate-w1-1, gate-w1-2) / conventions 19 green / markdown-links green / docssite --check exit 0 / `uv lock --check` green / status block regenerated+green. Fail-first proven for every new lock (RED captured verbatim pre-fix; test reviewer independently re-verified 55 RED at the base SHA via /tmp copies). Mutation thinking: 15 plausible bugs injected in /tmp — every lock catches its target after the improvement pass (4 initial survivors closed). CI: the PR's run executes the three gate shapes from `uv sync --frozen` for the first time; verdict recorded at merge.

## 6. Review outcomes
- Wave 0: plan review APPROVE-WITH-CHANGES (0B/2M/8m/2n) — all 12 findings dispositioned in plan Appendix B before implementation.
- Wave 1: REV-01 0B/0M/3m/2n (claims audit 50/0); TREV-01 0B/0M/3m/4n (fail-before independently re-verified); improvement 9 FIXED / 4 DEFERRED (mutation survivors closed); delta REV-02 0B/0M/1m/1n (all fixes verified).
- Wave 2: integration repairs W2-FIX-01 (4 re-anchors); FINAL whole-branch W2-FINAL-01 0B/0M/2m/2n — every P0 item verified landed with its commit.
- The re-gate caught a real citation rot (FINDINGS_REGISTER.md:136 → record.py blank lines) — repaired; the agent proved it was wrong-module transcription rot since row creation (now anchored at recorder/core.py:292). The gates earned their keep twice (also: world-readable assembled garage.toml caught and fixed).

## 7. Deferred / open items (ticket-ready)
1. **P0-1 PAT rotation** — OPERATOR (the classical token pasted in chat; revoke, replace with repo-scoped fine-grained token).
2. **D7 SPEC 2 APPROVED-LANDED flip** — owner decision; deliberately not executed.
3. **RecorderCore reserved-key belt** — re-target at the evals runner merge point (never-landed D1-B3/T-007 contract); ready-made guard+tests in reports/w1-impl/W1-IMPL-01-T-101.md §12.2.
4. **`build_child_env` choke-point hardening** (Option C) — own DEEP task; caller audit required.
5. **AGENTS.md:8-11 install wording** + audit-prose board mentions — follow-up doc pass (F-FIN-002).
6. **gitignore nested/uppercase coverage** (`**/credentials*.json`, `ID_RSA*`) — Track B if wanted.
7. **Track B discoveries**: SeaweedFS static keys; stale rows w1_a20 (ALREADY-FIXED) and F-19-04 (substance FIXED by 000bff3); P0-3 exceptions (deploy/eval/Dockerfile installs).
8. **Future-run plan amendments** (recorded in plan Appendix B): P2-3 cross-process boundary + fail-first; P2-1 explicit unattended signal; P1-7 default-set boundary; P4-3 workflow_run properties; D1 option-A overhead measurement.

## 8. Out-of-plan discoveries
See ledger §Out-of-plan (7 items): the two fixed-already stale rows, the wrong-module citation rot, the world-readable assembled secrets, SeaweedFS keys, CI S3 static-by-design, vestigial export.

## 9. Temporary mitigations (user-approved)
none

## 10. Risks, rollout and operational notes
- CI now installs from the lock on the three gate shapes: first GitHub runs happen on this PR; rollback = revert a6e86d8.
- `test-env.sh` now generates secrets under its run dir: hosts with a stale static `garage.toml` keep working (write-once never overwrites existing files); fresh hosts get fresh secrets.
- The record-door refusal is a user-visible CLI behavior change: `paa record run --env PATH=…` now exits 2 (parity with observe, intentional per P0-5).
- AGENTS.md shrank 68%: humans/agents citing old AGENTS.md board lines must use BOARD.md (mapping `old−561` documented in BOARD.md:3).

## 11. Assumptions and decisions
00-mission.md A-001..A-004 + A-005 (npm version availability — satisfied, 2.1.333); Appendix B decisions: F-002 option (c), F-005 scope, F-006 out-of-scope, Option A+B split for P0-5, Option C deferred.

## 12. How to review this branch
Read in order: plan Appendix B (decisions) → gates/gate-final.md → the 8 implementation reports → the 5 review reports. Commit groups: hygiene trio (02af94b, 2dd521f, 87d8747+96872b3) → F-17-07 (000bff3) → docs sweep (7ebca7f) → board move (fb0a47a, c9d32c0, 8c86cdf, 6f12f05) → lockfile (afcbfa1, a6e86d8) → repairs (001381e, eb45929) → improvement (6dfc304).

## 13. Agent roster
| Agent | Role | Task | Report | Commits |
|---|---|---|---|---|
| W0-INV-01 | investigator | T-002 | reports/w0-investigation/W0-INV-01-hygiene-code.md | — |
| W0-INV-02 | investigator | T-003 | reports/w0-investigation/W0-INV-02-docs-board.md | — |
| W0-REV-PLAN | plan reviewer | T-001 | reports/w0-plan-review/W0-REV-PLAN.md | — |
| W1-IMPL-01 | implementer | T-101 | reports/w1-impl/W1-IMPL-01-T-101.md | 000bff3 |
| W1-IMPL-02 | implementer | T-102 | reports/w1-impl/W1-IMPL-02-T-102.md | 02af94b, 2dd521f, 87d8747, 96872b3 |
| W1-IMPL-03 | implementer | T-103 | reports/w1-impl/W1-IMPL-03-T-103.md | 7ebca7f |
| W1-REV-01 | code reviewer | T-REV-1 | reports/w1-review/REV-01.md | — |
| W1-TREV-01 | test reviewer | T-TREV-1 | reports/w1-review/TREV-01.md | — |
| W1-IMPR-01 | improver | T-IMPR-1 | reports/w1-improve/IMPR-01.md | 6dfc304 |
| W1-REV-02 | delta reviewer | T-DELTA-1 | reports/w1-review/REV-02-delta.md | — |
| W1-FIX-01 | repair | T-FIX-1 | reports/w1-review/FIX-01.md | 001381e |
| W2-IMPL-01 | implementer (deep) | T-201 | reports/w2-impl/W2-IMPL-01-T-201.md | fb0a47a, c9d32c0, 8c86cdf, 6f12f05 |
| W2-IMPL-02 | implementer (deep) | T-202 | reports/w2-impl/W2-IMPL-02-T-202.md | afcbfa1, a6e86d8 |
| W2-FIX-01 | integration repair | — | reports/w2-review/FIX-01.md | eb45929 |
| W2-FINAL-01 | final reviewer | — | reports/final/FINAL-01.md | — |

## 14. Residual risk and unverified claims (candid)
- **CI-from-the-lockfile**: locally proven (throwaway venv + structural locks), but the first real GitHub runs are this PR's — recorded at merge; a red gate shape is a named, bounded follow-up (revert a6e86d8 or fix the runner delta).
- The throwaway-venv scoped subset was 39/46 (7 env-dependent fails explained in the implementer report; main-venv suites green) — the full local suite ran on the main venv, green.
- The board move's mapping offset was corrected by measurement (−561, not the plan's −564 arithmetic) — every re-anchor was read-verified, but the BOARD.md header records the corrected rule for future movers.
- P0-1, D7 and the deferred items above are open by design, not oversight.
