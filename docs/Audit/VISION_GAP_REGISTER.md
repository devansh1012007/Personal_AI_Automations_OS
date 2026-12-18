# PAA Full Repository Audit — Vision Gap Register

Author: agent-24 (45+ files read; VISION.md and ROADMAP.md in full), reconciled by the orchestrator against cross-agent evidence.

## Overall judgment

**~35–40% of committed Horizon 1–3 exit criteria are met.** Horizon 0 is ~100% and genuinely solid. Horizon 1 is mostly built (the real-model rung and async delivery remain open). Horizon 2 is ~30% (ACP v1 exists and is tested; the measurement spike never ran). Horizon 3's mechanism layer (attest/verify bundles) is the strongest evidence chain in the repo, but has **zero real subjects** — it has never attested a real coding session. The validation layer (B1–B7, gates G1–G3) is ~0% instrumented.

The recurring defect class is **stale status text, not missing engineering**: README's "No ACP server or client exists" (F-23-01), ROADMAP's "not true yet" list contradicted 3-of-4 by the tree (F-24-01), VISION Horizon 0 still calling ACP "experimental" (F-24-02). README's half was fixed 2026-12-15 (commit `adb5e81`); ROADMAP "Where things stand" and VISION Horizon 0 wording are still stale.

## Roadmap reconciliation table (condensed; full per-item evidence in `agents/agent-24-vision-roadmap.md`)

| Roadmap / vision item | Classification | Evidence (key) | Missing pieces |
|---|---|---|---|
| Event-sourced ledger, hash chain, replay, recovery | Implemented; recovery **insufficiently verified** | 58 event types mapped; chain real (agent-03); sweep truncation F-04-01; no sweep lock F-26-11 | recovery-under-concurrency test; export/import (roadmap gap) |
| Sandbox backends (subprocess/docker/wsl/dryrun) | Implemented; honesty **insufficiently verified** | all backends real (agent-06); effective-vs-requested unenforced F-06-12; WSL honesty F-06-01 | risk-to-isolation dispatch gate; WSL tests (33 LOC vs 409) |
| Deterministic policy + mandates | Implemented; **bypassable at three seams** | F-05-01, F-05-02/F-16-02, F-14-01, F-26-04 | planner-flag decoupling; exec-time re-check; policy cache invalidation |
| Coder loop end-to-end through evidence boundary | Partially implemented | loop real; tool-loop door journalled only on one path F-16-01; no verification gate F-16-04; session resume crashes on torn line F-16-03 | single wired door with journal+policy+verify; torn-line recovery |
| Task-scoped composition / pipelines | Implemented; **production doors stubbed** | registry/slots/overlay real; `default_host_runners` returns COMPLETED for stubs F-15-01 | real worker drivers (acknowledged follow-up in code) |
| Effect registry + rollback (ADR-0054) | Implemented and verified | agent-02 found no defects in v1; workspace compensable path real | external-effect reconciliation beyond irreversible marker (parked, honest) |
| Memory: cold lake → materialization → serving | Implemented; **PG parity broken** | write order enforced on all writers (agent-07); `COALESCE(text,uuid)` PG type error F-07-01/F-09-01; quarantine off-replay F-07-05 | PG smoke test; quarantine as ledger events |
| Vector recall (Qdrant + fallback) | Implemented; reconciliation **dead** | brute force correct (agent-10); `retain_only` no-op F-10-01; embedder provenance unpersisted F-10-02 | backend implementation of retain_only; re-index path |
| Graph provenance | **Designed but effectively inert** | nodes written, zero production edge writers; planner passes fact IDs F-11-01/F-11-02 (adjudicated) | edge-writing path + ID-space fix, or park graph explicitly |
| Queue (sqlite/redis) + cold lake (CAS/S3) | Implemented; **unproven backends** | CAS/immutability solid (agent-12); reclaim_expired dead F-12-01; S3-from-settings broken F-12-02; Redis never gated F-21-05/F-22-01 | reaper wiring; region setting; redis CI gate |
| Context engine + budgets | Implemented; estimator-relative ceiling | F-08-02 CJK 4×; TRIGGER_BACKGROUND_HYDRATION consumerless F-08-03; eviction unrecorded F-08-04 | provider-tokenizer calibration; recorded evictions |
| Attention allocator (ADR-0036) | Partially implemented; producer absent | wiring exists and is replay-safe (agent-08); no notify producer (documented decision); notify consumer would poison daemon F-08-01 (latent) | producer decision; safe consumer contract |
| ACP v1 (ADR-0053) | Implemented + tested; **README says it doesn't exist** | `src/paa/acp/` 1,757 LOC, 10 test files, 105 tests collected (re-measured 2026-12-18); ADR Accepted; F-23-01; client orphans sessions F-17-02 | status-text fix (README half fixed 2026-12-15); client cleanup paths |
| MCP server + policy proxy | Implemented; ASK-mode gap | recorder mediation real (agent-14); server tools never gated F-14-04; risk gate unwired F-14-01 | gate wiring; result-schema enforcement F-14-06 |
| Observe (T1) + flight recorder | Implemented; honesty gaps | bundle schema exact vs demo (verified positive); verify_record ok ignores problems F-19-03; 1 MiB wedge F-19-05; env downgrade via `record run --env` F-19-04 | verifier semantic checks; argv redaction F-19-08 |
| Attested change bundles + offline verify | Mechanism excellent; **zero real subjects**; CI verify path live | Ed25519 chain solid; observed-row trust gap F-05-07/F-26-15; fail-closed bundle-verify GitHub Action merged (EVRT T-011, PR #16), green on PRs #16/#17 CI incl. named-skip bootstrap (A-010) | one real attested coding session end-to-end; workflow-file tampering stays advisory on pull_request (trusted-checkout residual, EVRT SUMMARY) |
| Agent evaluation | Harness real, **never scored real models** (real-harness job is opt-in and unevaluated) | deterministic scoring; 12-task corpus (5 via SPEC 2 C7.4 `a230b30`; 7 adversarial via T-007 `ec04c6f`, PR #14) with `measured.*` pinning excluded from the scoring hash; 4 harness launchers (claude-code, droid, recorded-fake, scripted-direct — re-counted 2026-12-18, `src/paa/evals/harnesses.py`); live frontier run never reached MUTATION_COMMITTED F-24-05/06 | G1 decision; real-subject runs |
| Human-attention measurement (Horizon 3) | Not started (parked by sequencing) | allocator producer absent; no metrics emission at all F-19-01 | metrics wiring first |
| Credential broker (Horizon 2) | Not started | skills secrets broker is per-skill env allowlist only, self-declared and unenforced F-14-02 | design + wiring |
| Event export / versioned envelope | Not started (roadmap gap) | agent-03: no export/import exists | design |
| Data portability / backup / DR | Not started; **unowned** | no export tooling anywhere; cold-lake retention intent unresolved (agent-12) | owner + design |
| Dependency resolver / universal harness protocol / hot replacement | **Intentionally parked** (README states proposed-not-implemented) | effect registry v1 delivered first | respect sequencing; do not count as defect |
| Real-model end-to-end task (Horizon 1 exit) | **The single gate blocking most of the vision** | eval harness extended by EVRT (claude-code adapter PR #13, adversarial corpus PR #14, CI bundle-verify PR #16); provider layer real; G1 real-model run still PENDING (operator-gated by design — no scored frontier-model run exists) | one live frontier-model run through submit → coder → attest → verify |

## The five biggest missing capabilities (independently identified)

1. **Operational recovery truth** — the recovery story the README tells (manifests, checkpoints) does not run in production (F-04-02 + F-15-04 + F-26-11).
2. **One real end-to-end attested task** — everything downstream (G1, B1–B7, Horizon 3 exit) waits on a single live-model run (F-24-05/06).
3. **Cost/usage truth** — usage is written nowhere readable; "what did it cost" is unanswerable (F-13-05 + F-19-02).
4. **Retention/compaction lifecycle** — nothing prunes: ledger, vectors, queue zombies, WAL, TUI state; months-old deployments degrade monotonically (F-10-01, F-12-01, F-20-03).
5. **Data portability/DR** — export/import absent; no backup story; the most local-first claim with the least local-exit story.

## Sequencing recommendation (input to final roadmaps)

Do not add surfaces until: (1) recovery trio fixed (snapshotter, sweep lock, attempt counter); (2) policy-gate seams closed; (3) one live-model attested task through verify; (4) status text regenerated from code. Then ACP measurement spike, credential broker design, event export.
