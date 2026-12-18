# Agent 24 Audit Summary — Vision, Roadmap Gap Analysis & Agent Evaluation

**Full report:** `agents/agent-24-vision-roadmap.md` (52,054 bytes) · **Skill:** `skills/agent-24-vision-roadmap/SKILL.md`

## Scope
Reconcile VISION and ROADMAP against the actual implementation: per roadmap item — implemented/verified/partial/parked — plus independent identification of missing capabilities that block the vision.

## Assigned primary scope
- docs/VISION.md
- docs/ROADMAP.md
- docs/plans/
- docs/plans/archive/2026-11-09-next-spec.md
- src/paa/evals/
- tests/evals/
- examples/
- evals/

## Files reviewed (report lists ~76 referenced entries; exact list in full report)

## Findings summary
**Total: 17** — Medium: 6, Low: 6, Roadmap gap: 5

## Key findings
- **F-24-01** — ROADMAP "Where things stand" contradicts the implemented state
- **F-24-02** — VISION Horizon 0 claims an "experimental ACP server" was built — it never existed pre-W7
- **F-24-03** — README ACP/evaluation status lines are stale in the other direction (post-W7)
- **F-24-04** — Polish roadmap says "DESIGN. No production code" for `paa init` — it is implemented and tested
- **F-24-05** — H3.6 evaluation harness: mechanism real, exit criterion unmet — no real agent has ever been scored
- **F-24-06** — H1.3 / G1 pending: the only live frontier-model run never reached MUTATION_COMMITTED and recorded no cost
- **F-24-07** — Model token-usage accounting is a dead end: populated by providers, consumed by nothing
- **F-24-08** — The composition door's default child runners are stubs that record success
- **F-24-09** — Workspace snapshotter is a protocol with no wired implementation — README's crash-recovery claim overreaches
- **F-24-10** — G2's evidence rows do not exist: H2.6 boundary measurement unwritten, H2.7 executor-port go/no-go unwritten
- **F-24-11** — H3.3 / H3.4 / H3.5 were promised for W7 by the SPEC 2 gap register but were never in the wave and are not built
- **F-24-12** — The attention allocator consumes a queue nothing produces

## Tests inspected
- `tests/evals/` (7 files, 1,085 LOC, 63 test functions incl. the 2×5 matrix
  acceptance): exercises the real runner, real ledger appends, real sandbox
  subprocesses, real PytestRunner, and (gated on `cryptography`) real Ed25519
  verification (`tests/evals/test_matrix.py:43-45`). Verdict determinism across
  re-runs is pinned (`test_eval_runner.py:229-257`). Genuine: **yes** — the harness
  measures real file states and real test outcomes; the *subjects* are fakes, and
  the fakes say so (`evals/harnesses/recorded_fake.py:1-32`).
- `tests/coder/` (19 files; spot-inspected: `test_journal.py` 30 tests,
  `test_recovery_chaos.py` 32, `test_secret_hygiene.py` 25, tool suites 188): cover
  H1.1/H1.2/H1.6 including ledger-before-effect ordering, idempotent duplicates,
  kill-resume classifica...

## Conclusions
1. **The vision's five pillars are unevenly real.** Record (ledger/replay/recovery)
   and Gate (policy/sandbox/validation) are built and heavily tested. Authorise is
   at v0 (asserted identity, content-addressed policy versions, explicit/implicit
   basis — genuinely implemented). Prove is roughly half-built: the offline
   verification artifacts (`paa verify`, `paa record verify`, attested bundles) are
   the strongest part of the whole repo, but they have only ever been fed by PAA's
   own fakes and scripts. Attend is essentially absent (no attention ledger, no
   proactive controls, no accept modes).
2. **Sequencing is deliberate and mostly well-documented — the failures are
   *status* failures, not engineering failures.** SPEC 2 pulled Horizon 3 evidence
   items ahead of the trial by documented strategy; Horizons 4–5 material (pipeline
   platform, effect registry, init wizard) landed ahead of their horizons. The
   recurring defect class is stale status text: ROADMAP's "Not true yet", VISION's
   Horizon 0 ACP claim, README's "no ACP exists", and the polish plan's DESIGN line
   are all provably wrong today (F-24-01..04, F-24-11, F-24-14). For a project whose
   thesis is trust through honesty, these are the highest-value cheap fixes.
3. **Evaluation genuinely measures something real — but nothing real has been
   measured.** The eval harness's four checks are machine verdicts over real
   filesystem/test/ledger evidence, with `not_applicable` honestly separated from...
