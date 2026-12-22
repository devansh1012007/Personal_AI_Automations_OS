# Brief W0-INV-02 — Docs truth sweep: VISION / ROADMAP / gap register / plan-doc inventory (plan item B3, part 1)

## Why
Plan §8.4: after the PR #70 merge, VISION, ROADMAP, the gap register and the master spec must not contradict merged code; every "done" row must cite commands/results or CI run IDs; each completed item links to evidence. The operator also asked: archive/remove plan docs that are fully implemented.

## Read first
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/00-mission.md`
3. `/home/z/my-project/upload/REMAINING-WORK-AUDIT-20261221.md` §8.4 and §3 (the audit's findings — hypotheses to verify, not truth)
4. `AGENTS.md` §"Known-stale references" — do NOT chase those; they are documented-stale on purpose.

## Task
1. Inventory `docs/plans/` (ls + git log --follow per file). Classify each plan doc: FULLY-IMPLEMENTED (evidence: implementation + tests + board/PR records) vs still-pending work. For fully-implemented ones, find the archive convention used by previous sessions (`docs/agent-ops/archive/…`, check how prior plan docs were archived via `git log --diff-filter=A --name-only docs/agent-ops/archive/` or history of docs/plans).
2. `docs/VISION.md`: verify every status claim that PR #70 touched (harness rows, agent-harnesses row already updated per 886cee83) plus anything else claiming about interop/dispatch/packages/providers. Old text → proposed corrected text, each with the evidence you checked (test path, CI job, commit).
3. `docs/ROADMAP.md`: same treatment. Watch for the ADR index row noted stale in AGENTS.md (ADR-0057) — that one is documented, don't fix here, just note.
4. `docs/Audit/VISION_GAP_REGISTER.md`: which rows are now resolved by PR #70 waves and can be dispositioned with links (do not resurrect closed audit rows — all 673 have terminal dispositions; only update rows that are *newer* than the terminal dispositions or that reference the interop completion).
5. Produce a concrete, ordered edit list (file, section, old→new, evidence citation). This becomes Wave-1 work. Estimate the write-set per file.

## Rules
- Generated README status block is off-limits (scripts/status.py owns it).
- Do not propose status upgrades without evidence; "unverified" is an acceptable label.
- A `path:line` citation you add must be exact and non-blank (house rule, AGENTS.md:488-504).

## Ownership
WRITE-SET: only your report file `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-02-docs-truth.md`. Read-only elsewhere. No commits.

## Deliverable
Report per `templates/REPORT.md` with ORCH-DIGEST first; COMMS ≤6 lines; final message ≤8 lines.
