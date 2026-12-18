# Brief — W0-INV-capture (INVESTIGATOR) · wave 0 · run 20261204-evidence-runtime

## 1. Role and mission
Mission: establish the truth about PAA's **capture + verification** path against spec items
**P0.1 (golden-path run capture)** and **P0.3 (verifier contract + reviewer output)**.
Why it matters: these are the spine of the evidence-runtime product promise. Failure looks
like claiming a capability exists when it is partial, or missing a real gap that the pilot
cannot ship without.
Your role: investigator (READ-ONLY on source; write only your report).

## 2. Required reading (in order)
1. docs/agent-ops/archive/20261204-evidence-runtime/templates/STANDING-ORDERS.md (binding)
2. AGENTS.md
3. docs/agent-ops/archive/20261204-evidence-runtime/00-mission.md
4. NEW_PRODUCT_SPEC.md — P0.1 (lines ~200–209), P0.3 (lines ~232–242), §3.1 (mechanism table
   lines ~104–113), §4.1–4.2 (workflows A/B lines ~134–169), §6.3 (report states ~376–386).
   Quoted verbatim in your task below.
5. Template: templates/report-investigation.md
6. COMMS.md from the last WAVE-START
7. Code entry points: src/paa/recorder/{core,proxy,record,tools}.py,
   src/paa/observe/observer.py, src/paa/attest/{bundle,format,verify}.py,
   src/paa/cli/{record,observe,attest}.py, docs/interfaces/{record-format,observe-bundle,
   attested-bundle-spec}.md

## 3. Task and acceptance criteria
For **each** of P0.1 and P0.3, produce the full investigation block (existence verdict,
evidence with path:line, root-cause chain, blast radius with grep counts, ≥2 fix options with
a recommendation, long-run test, SURFACE/DEEP classification, WRITE-SET/CONTRACT-SET/
DEPENDS-ON/ENV-SET, test plan, conflicts, measurable acceptance criteria).

Specific questions to answer with evidence:
- P0.1: Is there ONE documented command that starts a real harness under PAA and records
  run ID, mandate, policy digest, workspace identity, sandbox facts, before/after state?
  Are mediated (T2) tool requests/results given stable sequence identity + causal linkage?
  Are T1 observations kept separate from T2? Do timeout/signal/crash produce explicit
  verifiable terminal/unknown classifications? Is the record format reused additively?
- P0.3: Is `paa verify` read-only, offline (no settings load, no network, no code exec),
  machine-readable JSON, with stable exit codes for invalid / valid-with-warnings / valid /
  policy-rejected? Public key via explicit trust input? Human summary honest about limits?
  Binding to repo/commit/diff-hash/tests? Are hostile-archive tests present (malformed,
  oversized, decompression bomb, path traversal, symlink, duplicate field, invalid UTF-8,
  algorithm confusion)?

Acceptance: a verdict per item (EXISTS / ALREADY-FIXED / PARTIAL / MISSING) that a cold
reader can act on, each backed by path:line evidence and, where a gap exists, a concrete
fix design.

## 4. Ownership
WRITE-SET: only docs/agent-ops/archive/20261204-evidence-runtime/reports/w0-investigation/INV-capture.md
READ-ONLY: everything else. FORBIDDEN: all source, all other reports, COMMS (append-only via printf only).

## 5. Parallel siblings
INV-harness (evals), INV-policy (mandate/sandbox/doctor), INV-cli (CLI/report/GitHub Action).
No write overlap. You cannot see their uncommitted work.

## 6. Skip list / traps
- Do NOT re-verify the board's "verified-facts register" claims without a fresh path:line.
- The recorder/observe/attest suites are large; do NOT run the full suite. Scoped reads only.
- Distinguish "the code exists" from "the spec's acceptance is met" — the latter is the verdict.

## 7. Environment
Read-only. No container/DB. Scoped `grep`/`git log`/`git show` only. Do NOT run pytest.

## 8. Deliverables
Report at the path in §4 (start early, ORCH-DIGEST first). No code commits. Final message ≤ 8 lines:
STATUS | agent | task | report path | commit SHAs (none) | blockers.