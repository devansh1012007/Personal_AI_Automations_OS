# Verification, CI, Risks and Rollout

## Regression matrix

| Suite | Trigger | Notes |
|---|---|---|
| Focused suite of the touched module | every push | blocks the PR check |
| Full matrix: agents, models, validation, memory, pipelines, improve, recorder, mcp_server, observe, thread, storage, coder | nightly + pre-merge | green baseline established by the first 38 commits |
| tests/sandbox + tests/attest | pre-merge when sandbox/attest touched | includes the five WS-H1 red-green tests |
| Postgres DSN-gated suites | nightly scheduled | surfaces substrate-parity defects |
| Windows/WSL sandbox job | nightly scheduled | validates the WS-H1 fixes end-to-end |
| TUI smoke script | pre-merge when tui touched | scripted input incl. display commands and gates |
| Adversarial bypass corpus | every push | pinned inputs for every fixed security finding |

## CI gates

1. lint-and-type (ruff/mypy + exception-hygiene and resource-lifecycle rules)
2. unit (focused suites)
3. integration (full matrix on the merge candidate)
4. platform (Windows/WSL + Postgres nightly; failures open issues with ledger ids)

Merge to main requires gates 1-3 green; gate 4 failures block the next release when
the failing job covers a change in the same diff.

## Platform-specific manual verification

Maintained in `deploy/verification/`; executed on the release checklist:

- WSL distro-side process-tree kill (WS-H1.5)
- unshare capability probing on stock Ubuntu-24.04 WSL (WS-H1.4)
- docker image-absent healthcheck behaviour
- Windows writer exclusion for the record (fcntl absence)
- memory cap behaviour under ulimit in the distro

## Risk register

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Rebase conflicts beyond predicted files | Medium | M0 slip | rebase early; merge instead if conflicts exceed predictions |
| Sandbox fixes regress platform variants | Medium | sandbox unusable on some hosts | honest capability probes; manual checklists; nightly platform job |
| Format changes break existing data | Low | corruption / false tamper alarms | version bumps with backcompat verifiers; migration tests |
| P2/P3 batches hide regressions | Medium | silent behaviour change | per-finding regression tests inside batches; bypass corpus stays green |
| Upstream main moves again | High | line drift | content-addressed ledger titles; re-run re-validation on every pull; weekly snapshot |
| Reviewer bandwidth | Medium | merge queue stalls | P1 individually reviewed; P2/P3 merge on green CI with self-review notes |

## Rollback rule

Any merged fix that regresses a suite or platform job is reverted by `git revert` of
its single commit (P1) or batch commit (P2/P3); the ledger row returns to the
remaining set automatically via the weekly snapshot.

## Milestones

| Milestone | Content | Exit | Target |
|---|---|---|---|
| M0 | PR #5 re-based, suites green, merged; tag audit-baseline-1 | integration complete | week 1, day 2 |
| M1 | WS-H1 + WS-H2 + WS-H4 | 14 HIGH closed | week 2-3 |
| M2 | remaining 9 workstreams | P1 complete 33/33 | week 4-5 |
| M3 | P2 module batches (~40 commits) | 210 MEDIUM closed | week 6-7 |
| M4 | P3 sweeps + ledger triage closeout | ledger empty or dispositioned | week 8 |

Total effort estimate: 38-46 ideal engineer-days; two engineers in parallel finish
about 4 calendar weeks after M0.
