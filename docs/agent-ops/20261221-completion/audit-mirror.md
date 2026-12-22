# PAA Master Completion Spec — Remaining-Work Audit

- **Date:** 2026-12-21.
- **Audited document:** PAA Master Completion Specification (uploaded 2026-12-19, prepared against PR #49).
- **Audited against:** the repository at `main` (post-merge of PR #70, `Merge pull request #70` at 2026-12-21 11:36 UTC), the interop sub-spec `docs/plans/2026-12-19-interop-platform-completion-spec.md`, the wave trackers `00_MASTER_PLAN.md` / `PROGRESS.md`, the PR #70 body and evidence reports, and live GitHub CI state.
- **Method:** every plan section (§3–§15) was compared with recorded implementation evidence and today's repository state. Statuses use the plan's own §2 vocabulary (implemented / partially implemented / evidence pending / not implemented / operator-gated / conditional). Nothing is marked done without a named artifact, commit, report, or CI run.
- **Format note:** delivered as Markdown to sit alongside the project's other tracking artifacts (`00_MASTER_PLAN.md`, `PROGRESS.md`) in the same directory.

---

## 1. Headline

The plan's premise is now stale in one important way: it was written against an open PR #49, and every branch it told Phase 0 to reconcile has since landed.

| Plan reference | State at audit |
|---|---|
| PR #49 (interop tranche) | **MERGED** 2026-12-19 05:01 UTC |
| PR #50 (unified skill adapter + live-test report) | **MERGED** 2026-12-19 09:03 UTC |
| PR #51 (marketplace skill adapter) | **MERGED** 2026-12-19 10:10 UTC |
| PR #70 (the full interop platform, Waves 0–7) | **MERGED** 2026-12-21 11:36 UTC; its final head `ec78ab40` had all 10 CI checks green (gate minimal/all/dev, coverage floor 84, status --check, packaging, dependency audit, embed separation, ChatApp lifecycle, bundle-verify), `mergeStateStatus: CLEAN` before merge |
| main after merge | `bundle-verify-required` success; the merge run success. The full ci.yml matrix on main was not yet observed complete at audit time (see item B1) |

So **Phase 0 (branch reconciliation) is complete** and **Phase 2 (the interop core, §5.1–§5.7) is merged into main**. What remains is: the operator-gated P0 product proof, the whole Phase 3 recovery/lifecycle phase, the Phase 4 seams, the pilot, plus a bounded list of merge-follow-ups and named acceptance debts from the interop PR.

---

## 2. The plan's own completion checklist (§14), audited

| # | §14 item | Status | Evidence / what is missing |
|---|---|---|---|
| 1 | G1 real coding task through authority, mutation, rollback, evidence | **Not started — operator-gated** | Nothing in §4 has been run: no target repo/task selected, no live-server Docker pass, no reviewer. The only live artifacts are the ACP stub-agent smoke and harness conformance runs — neither is a product coding run. |
| 2 | Evidence bundle verifies offline on a clean machine + independent reviewer | **Not started** | Depends on item 1. Offline bundle verification itself is implemented (bundle-verify CI chain green), but the G1-specific clean-machine verification and reviewer sheet have no artifact. |
| 3 | Persisted delegated scope and budget authoritative and replay-safe | **Implemented** | Wave 1 (`44ffe564`): ledger Scope delegated-authority fields, BudgetLedger reserve-before-launch, `intersect_authority`, ENVELOPE_EXCEEDED, replay-safe additive payload; full review cycle (2 reviews → fixes → re-review). |
| 4 | External subagent dispatch with honest evidence tiers | **Implemented (with named residuals)** | Wave 2 (`eff14b40`): internal/ACP/command adapters, one terminal row per invocation, tier honesty. Residuals: T3-contained command evidence not recorded (T1 only), ACP transcript digest deferred to bounded preview, streamed-usage reconciliation for external children (unknown usage charges the reservation). |
| 5 | Pipeline RPC bound to host-minted run-scoped capabilities | **Implemented (with named residuals)** | Wave 3 (`ef3e4d1c`): call_agent / gate request / policy.check over real `paa-pipeline/1` framing, RunScopedToken digest binding, fail-closed token gate, idempotency, redaction projection. Residuals: operator gate-row emission, bearer delivery channel, cross-restart idempotency dedup, O(n) verify-by-digest. |
| 6 | Specialist packages pass signature/capability/conformance/evaluation gates | **Implemented (with one structural gap)** | Wave 4 (`e13e8878`): specialist `.paapkg` kind, 10 installer gates, Ed25519-only trust, digest-bound runtime, revocation, dispatch gate 10. **Gap:** the installer is not wired into `Runtime.build` — the orchestrator has a fail-closed `package_trust_boundary` seam but no production install registry exists behind it (review finding B2, recorded in the PR body). Crash-window reconciliation also deferred. |
| 7 | Provider discovery and typed message contracts fail closed, local-first | **Implemented** | Wave 5 (`12088ee9`): ProviderDescriptor provenance gates (declared/assumed never routing-eligible), allowlist state machine, deterministic negotiation, fail-closed local routing; Wave 6 (`a773de7f`): typed content blocks, per-type bounds, refusal-before-credentials/HTTP on all five adapters. |
| 8 | Cross-harness conformance + OpenCode ACP distinct evidence | **Implemented offline; live vendor evidence owed** | §10.3 machine-readable conformance report (2 adapters × 12 tasks, CONFORMANT); §10.4 ADR-0059 routing corpus 50/50, CI-enforced. The §10.5 live smoke ran against a real stub agent process (real wire, handshake pin, allow+deny mediation, teardown). **The credential-backed vendor OpenCode 1.19.6 smoke and §16.7 live evidence remain owed** — operator-gated, honestly recorded in the PR body. |
| 9 | Recovery fault matrix, export/import/restore, retention lifecycle evidence | **Not started** | §6.1–§6.3 have no dedicated implementation or evidence. (§6.4 is partial — see §6 below.) |
| 10 | ACP/editor and selected remote seams measured or no-go documented | **Not started** | No Zed-driven or second-client ACP session; no remote MCP transport decision; no out-of-process hooks; no harness-ecosystem measurement spikes. |
| 11 | Attention/review metrics derived from real ledger events | **Not started** | §8.1 open. |
| 12 | Docs and board status match code, CI, operator evidence | **Partial** | VISION harness row updated; stale plan docs archived; 24 locked doc refs fixed. Remaining: full §8.4 sweep against merged code, and **`docs/agent-ops/CODE_MAP.md` currently has 15 broken line anchors** (verified 2026-12-21: `verify_code_map_refs.py` reports 15 broken references — a script gate, not CI). |
| 13 | G-B pilot decision recorded before team-product work | **Not started — gated by design** | Depends on item 1 (G1) and recruitment. |

**Score: 6 of 13 items implemented or substantially implemented (3–8), 1 partial (12), 6 not started — of which 4 are operator-gated by design.**

---

## 3. Section-by-section remaining work

### §4 — P0: the real product proof (ALL remaining, ALL operator-gated)

Not a single item of §4 has been started, and per the plan none may be silently started by an agent:

1. §4.1 — the 12-point real attested coding run: needs the operator to select the target repository, bounded task, and harness (§4.3 item 4), and to run against a real Docker service environment (§4.3 item 1).
2. §4.2 — the dated evidence pack under `docs/operations/<date>-g1-evidence/` (heads, mandate digest, ledger export, rollback result, reviewer answers). No such directory exists.
3. §4.3 — the five acceptance items: live-server pass; independent reviewer sheet; **ADR-0058 default confirmation** (`docs/adr/0058-p3-section11-recommended-defaults.md` exists with proposed defaults — still awaiting the operator's accept/replace decision); target selection; **Droid authenticated continuation** (requires an operator-supplied credential; the T1 adapter row is not evidence).

**Exit still owed:** truthful terminal state + clean-machine bundle verification + rollback demonstration + five-question reviewer answers.

### §5 — P1: interop (Phase 2) — implemented and merged; what remains is the named debt

| WS | Plan item | Status | Remaining debt (all recorded in the PR body / PROGRESS.md) |
|---|---|---|---|
| §5.1 | Persisted mandate scope + delegated budgets | Implemented (Wave 1) | None named beyond the corpus-pin coupling: the routing corpus's expected values are pinned to dispatcher behavior — any contract change must move the corpus with the code (CI enforces). |
| §5.2 | External subagent invocation | Implemented (Wave 2) | T3-contained command evidence (T1 recorded); ACP transcript digest (bounded preview only); streamed-usage reconciliation for external children; internal completion typed-value fidelity (bounded text). |
| §5.3 | Pipeline RPC authority surface | Implemented (Wave 3) | Operator gate-row emission (human gate requests currently parked without an operator-facing row); bearer delivery channel; cross-restart idempotency dedup; O(n) verify-by-digest (bearer-indexed hash deferred). |
| §5.4 | Signed specialist packages | Implemented (Wave 4) | **Production wiring: installer → `Runtime.build` via the `package_trust_boundary` seam (no production install registry yet — B2).** Crash-window reconciliation named as a v1 deferral. |
| §5.5 | Provider discovery + negotiation | Implemented (Wave 5) | None named; usage honesty lives in the descriptor/negotiation contracts. |
| §5.6 | Typed multimodal requests | Implemented (Wave 6) | Adapters declare honest text-only v1 (growth = extend the pin test); `validate_blocks_for_adapter` exported but reachable only from tests; legacy `complete()` int shape reads missing usage as zero (structured path is honest); M1/M2/M6 documented deviations. |
| §5.7 | Cross-harness conformance + OpenCode ACP proof | Implemented offline (Wave 7) | **Vendor OpenCode credential-backed ACP smoke (§10.5) and §16.7 live evidence** — operator-gated; version-pinned real integration runs behind an opt-in secret gate not exercised; Droid authenticated continuation (§4.3/§11) owed. |

### §6 — P1/P2: recovery, portability, lifecycle (Phase 3) — NOT STARTED

- **§6.1 Portable backup / export / import / disaster recovery — not implemented.** JSONL ledger export exists; consistent export (blobs, signing material metadata, rebuild instructions), import into an empty install, restore verification, interrupted-import recovery, and the clean-machine restore drill are all open. Per the plan's own rule, the first step is a read-only investigation mapping current code and test coverage.
- **§6.2 Retention and compaction — not implemented.** No retention policy for ledger events, cold-lake blobs, indexes, queues/leases, WAL, artifacts, or bundles; no dry-run mode; no bounded-growth long-horizon test.
- **§6.3 Recovery/lifecycle fault matrix — partial.** Several recovery drills exist, but the plan's ten-fault matrix (torn NDJSON tail, duplicate trigger delivery, concurrent sweeps, provider success + lost ack, process-tree cleanup, interrupted restore at every durable boundary…) has no pinned fail-first tests or documented per-fault recovery decisions.
- **§6.4 Usage and cost truth — partially implemented.** Wave 5's `UsageFidelity` honesty, Wave 1's spend reservation/enforcement, and the structured-path `usage=None` honesty cover part of it. Remaining: normalized token/cost fields with source provenance (provider-reported vs estimated vs unavailable), per-run/per-child/aggregate accounting without double counting, malformed/late usage-record tests, and the legacy int-shape zero-fidelity fix.

### §7 — P2: integration seams (Phase 4) — NOT STARTED, all conditional on a named use case

- **§7.1 ACP client compatibility:** no Zed-driven session, no second independent ACP client, no mid-flight-cancellation evidence.
- **§7.2 Out-of-process lifecycle hooks:** planned seam only; no hook runtime.
- **§7.3 Remote MCP transports:** stdio is live-tested; no remote transport decision taken (deliberately — the plan says decide only with a concrete remote use case).
- **§7.4 Broker-backed credentials for skills:** the marketplace adapter part is **done** (PR #51 merged, plan doc archived as fully implemented). Still open: wiring broker-backed secret release into skill invocation with the canary-credential proof (never in prompts/logs/ledger; unauthorized skills refused).
- **§7.5 Additional harness ecosystems:** no measurement spikes recorded; each proposed ecosystem needs the time-boxed spike before any adapter.
- **§7.6 Pipeline protocol decisions:** deliberately open by design — wire framing ADR, first non-Python language, first outside author. Correctly not frozen; requires a real second implementation/author.

### §8 — P2: evidence quality and developer experience — mostly not started

- **§8.1 Attention ledger and reporting — not started.** No human-interruption events/metrics report.
- **§8.2 Replay failures into regression tests — not started**, and its exit criterion ("one real failure from the G1 run") is blocked on G1 itself.
- **§8.3 Minimal codebase intelligence — not started.** No symbol index / blast-radius report for attested diffs.
- **§8.4 Documentation truth sweep — partial.** Done: VISION.md harness row, plan-doc archiving, 24 locked reference fixes, README status block regenerated through CI. Remaining: the full post-merge sweep of VISION/ROADMAP/gap register/board so no status claim contradicts merged code; **15 broken CODE_MAP.md anchors verified today**; the plan also requires linking each completed item to evidence and each deferral to its gate in the master spec itself.

### §9 — P3: pilot and conditional team platform — NOT STARTED (gated by design)

G-B pilot (recruit two teams, pre-register metrics, two-week run, willingness-to-pay test), team product/multi-user tenancy, outbound actions — all correctly untouched. §9.1 step 1 cannot start before G1 completes.

### §10 — Conditional/parked work

Correctly untouched. No parked item has been silently activated.

### §11 — Operator decisions and external dependencies — ALL EIGHT ROWS OUTSTANDING

| Item | State |
|---|---|
| Rotate the previously exposed repository token | Not confirmed done |
| Confirm ADR-0058 defaults | Proposed only; no accept/replace decision recorded |
| Select G1 target repository/task/reviewer | Not recorded |
| Provide Docker-capable live-test host | Not provided (no committed live-server report) |
| Droid authenticated continuation | No credential → not run (honest deferral recorded) |
| Pipeline framing + non-Python language ADR | Deliberately open |
| First outside pipeline author | Deliberately open |
| Pilot participants + commercial test | Gated behind G1 |

### §12 — Recommended execution sequence, audited

| Phase | Status |
|---|---|
| 0 — Reconcile branches, secure baseline | **Complete.** #49/#50/#51 all merged 2026-12-19; feature branch rebased onto main mid-course (Wave 5) and merged as PR #70 2026-12-21. Token rotation (operator) not confirmed. Doc reconciliation partially done (see §8.4 above). |
| 1 — G1 real product proof | **Not started** (operator-gated throughout). |
| 2 — Authority-safe interop core | **Complete and merged** (PR #70, CI green at head, per-wave full review cycles + one independent fresh-context review whose 2 blockers + 5 highs are all fixed). Named acceptance debts listed in §5 above. |
| 3 — Recovery and data lifecycle | **Not started** — this is the next agent-executable implementation phase per the plan. |
| 4 — Seams + evidence metrics | **Not started** (conditional per item). |
| 5 — Pilot and product decision | **Not started** (gated). |
| 6 — Team product | **Not started** (gated; §13 checklist explicitly excluded). |

### §13 — Global engineering rules compliance (spot-check)

Two independent fresh-context reviews ran per wave; an additional independent review of the final PR diff ran in session 2026-12-21b (2 blockers + 5 highs + 6 minors; all blockers/highs fixed, minors dispositioned). CI was green on the exact merged head before merge. One discipline slip was recorded and remediated in-session (commit `8ecc01b4` landed while a pipe-masked pytest failure was in flight; fixed and re-gated at `64c787fd`) — the plan's rule 10 ("wait for the exact current PR head's CI") is satisfied at merge time but that incident is worth remembering for the next phase.

---

## 4. The ordered "yet to do" list

### A. Operator actions (block plan gates; cannot be agent-done)

1. Confirm whether the exposed repository token was rotated (§11 row 1).
2. Confirm ADR-0058 defaults or record replacements.
3. Select the G1 target repository, bounded task, harness, and independent reviewer.
4. Provide the Docker-capable live-test host; then run and commit the §4.3 live-server pass.
5. Supply the credential for the vendor OpenCode 1.19.6 §10.5 smoke (and optionally Droid) so §10.5/§16.7 live evidence can be recorded.
6. After G1: recruit pilot teams for G-B.

### B. Agent-executable merge follow-ups (do first — small, unblocks §8.4 and rule compliance)

1. Verify the full ci.yml matrix on `main` post-merge (at audit time only `bundle-verify-required` and the merge run were observed; the PR-head matrix was green, but main's own full run should be confirmed and recorded).
2. Re-pin the 15 broken `docs/agent-ops/CODE_MAP.md` line anchors (verified failing 2026-12-21 via `scripts/verify_code_map_refs.py`).
3. Run the §8.4 documentation truth sweep against merged main: VISION, ROADMAP, gap register, coordination board — every "done" row citing commands/results or CI run IDs (plan rule 9), every deferral linked to its gate; update the master spec itself with completion links.

### C. Agent-executable acceptance debt from PR #70 (before G1 ideally)

1. **Wire the specialist installer into `Runtime.build`** — compose a production install registry behind the existing fail-closed `package_trust_boundary` seam (review finding B2).
2. Operator gate-row emission for pipeline RPC human-gate requests (§5.3 residual).
3. Bearer delivery channel + cross-restart idempotency dedup + bearer-indexed token verification (§5.3 residuals).
4. Streamed-usage reconciliation for external children; legacy `complete()` usage-zero fidelity fix (§5.2/§5.6/§6.4 overlap).
5. ACP transcript digest beyond the bounded preview; T3-contained command evidence (§5.2 residuals).
6. Crash-window reconciliation in the specialist runtime (§5.4 residual).
7. Grow `validate_blocks_for_adapter` into a production-reachable path and grow adapter modality declarations beyond text-only when a real multimodal use case exists (§5.6 residuals).

### D. Phase 3 — recovery and data lifecycle (the next implementation phase; read-only investigation first)

1. §6.3 fault matrix: pin the ten fault classes with fail-first tests and documented decisions (resume/refuse/reconcile/compensate/park).
2. §6.1 backup/export/import/restore with clean-machine restore drill and interrupted-import recovery.
3. §6.2 retention/compaction policy + implementation + bounded-growth long-horizon test.
4. §6.4 remainder: provenance-labelled cost fields, aggregate accounting without double counting, malformed/late usage tests.

### E. Phase 4 — conditional seams (each needs its named use case first)

1. §8.1 attention ledger + report; §8.3 minimal symbol/blast-radius extraction (both agent-executable); §8.2 replay-to-regression (blocked on a real G1 failure).
2. §7.1 Zed + second ACP client sessions; §7.2 out-of-process hooks; §7.3 remote MCP transport decision; §7.4 broker-backed canary credential for skills; §7.5 harness-ecosystem measurement spikes; §7.6 protocol decisions with a real second implementation/author.

### F. Phase 5–6 — pilot and team product (gated; see §9/§10 above)

---

## 5. Verification trail

- Merge + CI: PR #70 state MERGED 2026-12-21 11:36 UTC; head `ec78ab40` checks all pass (`gh pr checks 70`); main `bundle-verify-required` success post-merge.
- Wave evidence: `download/interop-plan/00_MASTER_PLAN.md` (wave table), `download/interop-plan/PROGRESS.md` (per-wave cycles, heads, findings, fixes), PR body `download/interop-plan/PR_BODY.md` (§10.3/§10.4/§10.5 evidence + deferrals).
- Reports in-repo: `docs/agent-ops/reports/harness-conformance-20261221.{json,md}` (CONFORMANT), `docs/agent-ops/reports/routing-corpus-20261221.{md,json}` (50/50), `docs/agent-ops/reports/acp-live-smoke-20261221.md` (stub-agent PASS), `docs/agent-ops/reports/routing-eval-20261221.{md,json}`.
- Verified live today: ADR-0058 + ADR-0059 files exist in `docs/adr/`; `verify_code_map_refs.py` → 15 broken references; PRs #49/#50/#51/#70 merged timestamps via the GitHub API.
- Unverified at audit time (labelled per §15 of the plan): main's full ci.yml matrix post-merge; the token rotation; whether any operator-side G1 preparation exists outside the repository.
