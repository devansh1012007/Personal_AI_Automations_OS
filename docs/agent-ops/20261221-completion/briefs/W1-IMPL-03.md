# Brief W1-IMPL-03 — Gap-register addendum + archive fully-implemented plan docs (Task T-103, plan item B3-part2)

## Why
The operator asked: remove/archive specs and plans that are fully implemented. INV-02 found 2 archive-ready: `docs/plans/2026-12-18-ambient-orchestrator.md` (BOARD.md:335-350 records it delivered) and `docs/plans/2026-11-08-user-guide.md` (README.md:41). The gap register needs a dated addendum reflecting the PR #70 merge state.

## Required reading
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-02-docs-truth.md` — §plan-doc inventory + gap-register section
3. The archive convention: inspect `docs/agent-ops/archive/` and `git log --diff-filter=A --name-only -- docs/agent-ops/archive/ | head -40` to see how previous sessions archived plan docs (mirror that convention exactly: location, any header note added on move)

## Task
1. Verify each candidate is really fully implemented (INV-02's evidence + your own spot-checks: implementation exists, tests exist, board rows say delivered). If evidence is weak for either, leave it in place and record why.
2. Archive both docs using the repo's existing convention (likely `git mv docs/plans/<file> docs/agent-ops/archive/<campaign>/<file>` — check how prior plan docs were archived and mirror it). If the convention adds a "closed" note header on archive, add it.
3. `docs/Audit/VISION_GAP_REGISTER.md`: append a dated (2026-12-21) addendum section recording the reconciliation state after PR #70: interop §5.1–§5.7 delivered with in-repo SHA anchors (D-006: use ONLY in-repo SHAs — e.g. 6308d045, 4c5b62b0, 62fdf5a1, 73c0036a, 2058008d, 054a1a3c, merge 35783ab6 — verify each with `git merge-base --is-ancestor <sha> HEAD` before citing). Do NOT reopen the 673 closed audit rows; the addendum records new-state only.
4. Do NOT archive or edit `docs/plans/2026-12-19-paa-master-completion-spec.md` or `docs/plans/2026-12-19-interop-platform-completion-spec.md` — a sibling agent owns those this wave.
5. Self-verify: `.venv/bin/python -m pytest tests/conventions -q` green; no broken `path:line` you introduce.
6. Commit with explicit paths + trailers (Task: T-103, Agent: W1-IMPL-03, Wave: 1, Report: <path>). For `git mv` files, add the destination path explicitly (`git add -- docs/agent-ops/archive/...` and the moved source is recorded by the mv).

## Ownership
WRITE-SET: the 2 archived plan docs (via git mv to their archive location), `docs/Audit/VISION_GAP_REGISTER.md` + your report `docs/agent-ops/20261221-completion/reports/w1-impl/W1-IMPL-03-T-103.md`. FORBIDDEN: VISION/ROADMAP (sibling), the two 2026-12-19 spec docs (sibling), BOARD.md, CODE_MAP.md.

## Acceptance
- 2 docs archived following the repo convention (or explicitly not, with evidence)
- gap register addendum dated, accurate, in-repo SHAs only, all verified ancestors of HEAD
- tests/conventions green; commit + report with ORCH-DIGEST; final message ≤8 lines
