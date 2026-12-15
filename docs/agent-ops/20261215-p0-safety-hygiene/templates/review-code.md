<!-- ORCH-DIGEST:START -->
agent: <ID> | scope: <wave/cluster/tasks> | verdict: APPROVE|APPROVE-WITH-CHANGES|REJECT
findings: BLOCKER <n> | MAJOR <n> | MINOR <n> | NIT <n>
claims_audit: <n claims checked> / <n unsupported or false>
band_aids_found: none|<list>
top_3_risks: <short>
optimizations: DO-NOW <n> | DO-LATER <n> | NOT-WORTH-IT <n>
reversal_check: done|reasoned-only|not-possible
confidence: high|med|low (<why>)
<!-- ORCH-DIGEST:END -->

# Code review — <ID>

## 0. Method (diff range, files read, commands; blind pass first)
## 1. Blind-pass findings (before reading implementer reports)
## 2. Claims audit
| Implementer claim | Verified? | Evidence / finding |
|---|---|---|
## 3. Long-run test (independent answers)
## 4. Findings
### R-W<N>-001 [BLOCKER|MAJOR|MINOR|NIT] <title>
- Location: `path:line` · Evidence: … · Why it matters: … · Recommended fix: …
## 5. Attempts to break it
## 6. Dimension checklist
## 7. Optimization and simplification opportunities (DO NOW / DO LATER / NOT WORTH IT)
## 8. Cross-agent / cross-task interactions observed
## 9. What I could not verify
