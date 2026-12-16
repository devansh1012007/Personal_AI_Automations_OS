# Mission — run 20261217-p2-containment-honesty (Phase 2)

**Plan:** `docs/plans/2026-12-15-paa-next-phases.md` §4 (P2-1..P2-6) — this campaign executes Phase 2 only.
**Branch:** `ops/20261217-p2-containment-honesty` · BASE_SHA `5f8b2c9` (= main at PR #27, the P1 close-out).
**Objective:** every claim about isolation matches the weakest backend in use, and no unattended run silently degrades.

## Scope (work items)

- **P2-1 Refuse silent degrade** — when `auto` can only select the subprocess backend and the run is unattended (daemon, `paa record run` in CI/automation mode — explicit entry-point opt-outs per plan-review F-007, not environment sniffing), refuse unless `PAA_ALLOW_PROCESS_SANDBOX=1`. Interactive runs keep the warning.
- **P2-2 Record the isolation level** — in the mandate/evidence bundle; render "advisory containment" for the process backend in `paa doctor` and the report.
- **P2-3 RecursionGuard** — wired at the cross-process session-spawn boundary only (plan-review F-001 re-scope: compose/DelegationGraph already enforce in-process depth), depth carried in the child environment, child spawning past the limit refused; one docstring sentence reconciling the guard with `DelegationGraph` and `MAX_COMPOSITION_DEPTH`.
- **P2-4 Quotas** — a per-run tool-call rate limit and an optional cost ceiling to the mandate budget, enforced as a deterministic policy refusal.
- **P2-5 API authentication (D2)** — gate-clearing and task-submit endpoints require a bearer token stored at `PAA_HOME` mode 0600, even on loopback; with `PAA_ALLOW_NON_LOOPBACK=1`, refuse to start without `PAA_API_TOKEN`.
- **P2-6 The two open policy decisions (D3/D4)** — reorder the lockdown egress check so it is reachable (recorded refusal reason is the true one); adopt the four pattern widenings (`git push -f`, `rm` flag spellings [already covered — verify], `DELETE FROM public.users`, `TRUNCATE`), measured on the P3 run for false blocks.

## Acceptance (from the plan, all testable)

- An unattended run with only the process backend refuses by name; with the explicit flag it runs and the bundle says advisory.
- Recursion limit test passes; quota tests refuse deterministically with a ledger record.
- Approving a gate without the token fails; with it succeeds.
- Golden tests updated for the reordered refusal.

## Wave plan

- Wave 0 (read-only investigation): DONE — recon report `reports/W0-INV.md` (six surfaces, file:line evidence).
- Wave 1: six path-scoped workstreams WS-1..WS-6 (policy → mandate/bundle → degrade refusal → recursion → quotas → API auth), each with fail-first evidence where behavior is new, scoped tests green, path-scoped commits.
- Wave 2: independent review (code + tests), improvement pass, full gate, PR, merge, close-out.

## Operator decisions (recorded, not made here)

- D2/P2-5 defaults follow the plan's recommendation. D3 (reorder) and D4 (widenings) follow the plan's recommendations; the four widenings' false_blocks measurement is scheduled for the P3 run. P0-1 (PAT rotation) stays open with the operator.
