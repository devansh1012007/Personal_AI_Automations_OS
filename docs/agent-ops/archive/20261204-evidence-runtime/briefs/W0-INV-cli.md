# Brief — W0-INV-cli (INVESTIGATOR) · wave 0 · run 20261204-evidence-runtime

## 1. Role and mission
Mission: establish the truth about PAA's **operator experience + reviewer report + CI
distribution** against spec items **P1.1 (GitHub Action)**, **P1.3 (reviewer report format)**,
and **§6 (required operator experience: first-run path, run summary order, report states)**.
Why it matters: the reviewer/CI surface is what a second person actually touches. Failure =
shipping a report that hides a T1-only capture behind a green badge, or a summary that omits
the diff/commit identity the evidence applies to.
Your role: investigator (READ-ONLY on source; write only your report).

## 2. Required reading (in order)
1. templates/STANDING-ORDERS.md (binding)
2. AGENTS.md (esp. CLI conventions, "A path:line in the documentation is a promise")
3. 00-mission.md
4. NEW_PRODUCT_SPEC.md — P1.1 (~284–292), P1.3 (~309–316), §6.1–6.3 (~344–386),
   §4.2–4.3 (verify + CI workflows ~153–181), §3.2 (evidence vocabulary ~115–128).
   Quoted in task below.
5. templates/report-investigation.md
6. COMMS.md from last WAVE-START
7. Code: src/paa/cli/{main,attest,record,observe,init_wizard}.py, src/paa/attest/verify.py,
   src/paa/cli/main.py (init ~1363, doctor ~407), docs/interfaces/attested-bundle-spec.md,
   docs/modules/cli.md, .github/workflows/ (existing CI), any existing action/ dir.

## 3. Task and acceptance criteria
For each of P1.1, P1.3, and §6 produce the full investigation block.

Specific questions to answer with evidence:
- P1.1: Is there a GitHub Action today that downloads an untrusted bundle, runs the standalone
  verifier with a repo trust policy, checks required evidence (signature/key, allowed signer,
  repo/workspace identity, capture tier, required tests, final HEAD, policy profile), posts a
  concise PR summary, and fails closed — WITHOUT ever merging/deploying? If absent, design the
  minimal Action (pinned PAA version/digest, explicit trust config, fork-PR safety). Note the
  spec: first integration is an Action, not a hosted App.
- P1.3: What reviewer output formats exist today (CLI text, JSON, Markdown)? Is there a stable
  JSON schema for CI/tooling and a Markdown summary for PR bodies? Where produced (path:line)?
- §6.1: Is there a first-run path (install → `paa init` → `paa doctor` → select harness+repo →
  start under default safe profile → view capture tier/sandbox facts → produce bundle → verify)?
  What exists vs missing?
- §6.2: Does the run summary show the 11 required items IN ORDER (outcome+run id; repo+final
  commit/diff; mandate basis+requester assurance; policy profile/version; harness+version+sandbox
  backend/level; capture tier+mediation coverage; changes; commands/tests+exit statuses;
  approvals+denials; unknown/missing; bundle location+digest+signer/trust)? Where is it rendered?
- §6.3: Are the 6 report states (VERIFIED / VERIFIED_WITH_WARNINGS / POLICY_REJECTED /
  INCOMPLETE / UNKNOWN_OUTCOME / INVALID) defined and used consistently? Is there any single
  green "success" badge that could hide a T1-only capture or unresolved external action?

Acceptance: per-item verdict + path:line evidence; for gaps, a minimal design that reuses the
existing verify/report machinery and the CLI, adds the Action as a thin wrapper, and makes the
summary render the 11 items in order from data already in the bundle.

## 4. Ownership
WRITE-SET: only reports/w0-investigation/INV-cli.md. READ-ONLY: all else.
FORBIDDEN: source, other reports, COMMS edits. NOTE: cli/main.py is a HOTSPOT — you only
investigate; any later edit is a single-writer task coordinated by ORCH.

## 5. Parallel siblings
INV-capture (verifier internals), INV-harness, INV-policy (doctor). No write overlap.
Coordination: doctor *investigation* is INV-policy's; you own report/CI/summary format.

## 6. Skip list / traps
- The docs-reference lock treats every path:line in markdown as a promise — cite carefully.
- Do NOT run the full suite. No containers.
- "Green badge hides T1-only" is the exact failure the spec forbids — check for it explicitly.

## 7. Environment
Read-only. grep/git only. No pytest/DB/containers.

## 8. Deliverables
Report at §4 path (ORCH-DIGEST first). No code commits. Final message ≤ 8 lines.