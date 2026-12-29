# Report templates — run 20261229-issue-sweep

Every report begins with the ORCH-DIGEST block (keep it short; the body has no length limit).
Reports are extensive, technical, evidence-based. Tag claims `[VERIFIED path:line]`,
`[RAN cmd -> result]`, `[ASSUMED]`, `[UNKNOWN]`.

## ORCH-DIGEST block (first thing in every report)

```
<!-- ORCH-DIGEST:START -->
agent: <ID> | role: <INV|IMPL|REV|TREV|IMPR|FINAL> | task: <ID> | issue: #<n>
status: DONE|PARTIAL|BLOCKED|ESCALATE
code_commits: <sha list or none> | files_changed: <n> (<paths>)
tests: added <n>, changed <n>; scoped run: <cmd -> pass/fail/NOT-RUN>
findings: BLOCKER <n> | MAJOR <n> | MINOR <n> | NIT <n>   (reviewers)
verdict: APPROVE|APPROVE-WITH-CHANGES|REJECT                  (reviewers)
ownership_violations: none|<list>
deferred_dependencies: none|<list>
out_of_scope_findings: <n>
least_confident_about: <1 line>
confidence: high|med|low (<why>)
<!-- ORCH-DIGEST:END -->
```

## Investigation (INV) — read-only

1. Question and scope (missing inputs and how handled)
2. Summary (≤ 8 lines: what is true, what is risky, what is unknown)
3. Per acceptance criterion of the issue: status (DONE on main / PARTIAL / MISSING / NOT-REPRODUCIBLE)
   with evidence (`path:line`, commit, command+output). Quote the criterion verbatim.
4. Root cause / mechanism for anything still missing
5. Affected files and flows (file:line, callers/callees)
6. Existing patterns and conventions to follow (example paths — e.g. how a sibling binding/row/test is shaped)
7. Invariants and contracts that must be preserved
8. Test landscape: what exists, what it pins, what is missing, exact commands
9. Baseline results for the relevant test directories (commands, output, pre-existing failures)
10. External facts needed (e.g. a real package version/digest) — what is REQUIRED, how to obtain it,
    whether the sandbox can reach the source (try it read-only and report the result)
11. Risks (ranked), Unknowns, Out-of-scope observations, Scratch files created

## Implementation (IMPL)

1. Task and acceptance criteria (restated)  2. Verification that the problem/gap exists (your own evidence)
3. Approach chosen and why (alternatives rejected)  4. What changed (per file, why)
5. Blast radius and contracts (greps run: query -> count; callers checked)
6. Tests (what each proves, fail-before/pass-after evidence, exact commands and results)
7. Long-run test (Source / Load / Hostile / Operability / Reversal)
8. Edge cases and abuse scenarios  9. Commands run and results  10. Deviations, deferred dependencies
11. Out-of-scope findings  12. Known limitations, rollback  13. Least-confident areas for the reviewer
14. Commits (sha list)

## Code review (REV) / Test review (TREV) — read-only, blind-first

0. Method (diff range, files read in context, commands run; blind pass BEFORE reading implementer report)
1. Blind-pass findings  2. Claims audit (every implementer claim -> verified/false/unverifiable)
3. Long-run test (independent)  4. Findings: `R-<issue>-nnn [BLOCKER|MAJOR|MINOR|NIT] title` with
   location, evidence, why it matters, recommended fix
5. Attempts to break it  6. Dimension checklist (correctness, root cause vs symptom, regression/compat,
   concurrency/idempotency, error handling, security/abuse, performance, rollback, observability,
   maintainability/AGENTS.md conventions, docs impact)
7. Optimisation opportunities (location, evidence, impact, effort, risk, verdict DO NOW/DO LATER/NOT WORTH IT)
8. Cross-issue interactions (shared files: `src/paa/thread/harness.py`, README status block, CHANGELOG)
9. What could not be verified

## Improvement (IMPR)

1. Finding-by-finding disposition table (Finding | Severity | FIXED/REJECTED(evidence)/DEFERRED(reason) | commit)
2. Code changes per file with rationale  3. Test changes  4. Optimisations applied/declined
5. Scoped commands and results  6. Residual risks for the delta reviewer
