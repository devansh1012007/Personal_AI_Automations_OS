# Brief — INV-82 (investigator, read-only) · wave 0 · run 20261224-ux-fixes

## 1. Role and mission
You are a READ-ONLY code investigator. Repo checkout: /home/z/my-project/work/PAA (branch main).
Mission: establish ground truth for GitHub issue #82 ("WorkerContextBuilder unreachable; boundary documented as enforced") before any code is written:
verify the problem exists in the CURRENT code, find the root cause, map the blast radius,
and design the fix. Nothing gets edited by you — your report is the deliverable.

## 2. Required reading (in order)
1. /home/z/my-project/work/PAA/docs/agent-ops/20261224-ux-fixes/issues/ISSUE-82.md (the full issue text)
2. /home/z/my-project/work/PAA/AGENTS.md (repo conventions; note the "one invariant: the ledger is truth" section)
3. The suspected code paths below (verify line numbers — they may have drifted):
   - src/paa/agents/context_agents.py around line 428
       - Docs claiming the worker context boundary is enforced (search docs/ for WorkerContextBuilder / worker context boundary)
       - Two options per the issue: wire the builder into the worker path + test that worker cannot read out-of-scope context, OR reword docs to stop claiming enforcement. Which is feasible depends on how the worker path builds context today.
4. Existing tests covering the area (grep tests/ for the module names you find).

## 3. Questions to answer (all mandatory)
1. EXISTENCE: is the reported defect/behavior present in current main? Classify: EXISTS / ALREADY-FIXED / NOT-REPRODUCIBLE / PARTIAL / MISCLASSIFIED. Prove with [VERIFIED path:line] evidence or a tight code-path argument. Note any git log/blame evidence of prior fix attempts.
2. ROOT CAUSE: symptom -> mechanism -> origin. Not just where it looks wrong.
3. BLAST RADIUS: for every function/contract/config to be changed — grep callers, consumers, tests, docs. Record the queries and counts.
4. FIX OPTIONS: at least two (the issue's suggestion + your alternative), with tradeoffs and a recommendation. The issue text is a hypothesis, not an order — if it is wrong or incomplete, say so with evidence.
5. WRITE-SET: exact files a fix would touch. CONTRACT-SET: signatures/schemas/events/config changed. DEPENDS-ON. ENV-SET (test resources needed).
6. TEST PLAN: concrete test cases (incl. edge/hostile/concurrency as relevant) and which must fail before the fix. Name the existing test files/dirs new tests belong in.
7. CLASSIFICATION: SURFACE (few files, one domain) or DEEP (cross-domain, contract/schema change, concurrency/auth/data-loss) — with reasons.
8. CONVENTIONS: repo rules that constrain the fix (AGENTS.md; ledger-first, LIKE helper, schema parity, conventions tests, status block regeneration if files/lines change, no new deps, etc.).
9. ACCEPTANCE CRITERIA: measurable, so an implementer knows done.

## 4. Rules
- Read-only on source: edit nothing except your report file. No git commands that mutate. No test runs beyond --collect-only (you may inspect tests and cite them; the orchestrator holds the gate).
- Evidence discipline: [VERIFIED path:line], [RAN cmd -> result], [ASSUMED], [UNKNOWN] tags on every claim.
- Python env (if you need import/collect checks): cd /home/z/my-project/work/PAA && PYTHONPATH=src /home/z/my-project/work/venv-dev/bin/python -m pytest tests/<dir> --collect-only -q | head
- The repo has an extensive docs/ tree; search it (rg) for prior art (ADRs, module docs) related to the area.

## 5. Deliverable
Write your report to: /home/z/my-project/work/PAA/docs/agent-ops/20261224-ux-fixes/reports/w0-investigation/INV-82.md (create it early, append as you go).
It must START with this digest block (fill it in at the end):
<!-- ORCH-DIGEST:START -->
agent: INV-82 | task: T-82 | status: DONE|PARTIAL|BLOCKED
existence: EXISTS|ALREADY-FIXED|NOT-REPRODUCIBLE|PARTIAL|MISCLASSIFIED
classification: SURFACE|DEEP
root_cause: <one line>
write_set: <files>
contracts_changed: none|<list>
recommended_fix: <one line>
top_risks: <up to 3>
confidence: high|med|low
<!-- ORCH-DIGEST:END -->
Use the section structure from section 3 above for the body. Be extensive and technical; no length limit.
Final message to the orchestrator: at most 10 lines — STATUS, one-line root cause, verdict, report path, any blockers.
