# Brief — W0-INV-policy (INVESTIGATOR) · wave 0 · run 20261204-evidence-runtime

## 1. Role and mission
Mission: establish the truth about PAA's **policy enforcement + diagnostics + repository
policy** against spec items **P0.4 (policy profiles that map to actual enforcement)**,
**P0.6 (security & capability truth in diagnostics)**, **P1.2 (repository policy file)**.
Why it matters: the product's core claim is "authority is explicit and deterministic." A
policy label that does not map to a real enforcement point is a lie the product must not
tell. Failure = shipping profile strings with no teeth, or a doctor that overclaims isolation.
Your role: investigator (READ-ONLY on source; write only your report).

## 2. Required reading (in order)
1. templates/STANDING-ORDERS.md (binding)
2. AGENTS.md (esp. "Config", "The rules this tree holds itself to", sandbox invariants)
3. 00-mission.md
4. NEW_PRODUCT_SPEC.md — P0.4 (~244–260), P0.6 (~274–280), P1.2 (~294–307), §3.1–3.2
   (mechanism/evidence vocab ~104–128), §8.2 (security reqs ~494–507). Quoted in task.
5. templates/report-investigation.md
6. COMMS.md from last WAVE-START
7. Code: src/paa/ledger/mandate.py, src/paa/agents/policy.py, src/paa/sandbox/{base,
   subprocess_backend,docker_backend,wsl_backend,dryrun_backend}.py, src/paa/config.py,
   src/paa/cli/main.py (doctor ~line 407), src/paa/core/types.py, docs/security/*, docs/deployment/*

## 3. Task and acceptance criteria
For each of P0.4, P0.6, P1.2 produce the full investigation block.

Specific questions to answer with evidence:
- P0.4: What policy profiles exist today? Do `read_only`, `workspace_write`, `ask_on_sensitive`,
  `ci_verify_only` exist as named profiles that MAP to specific tool calls + sandbox
  capabilities, or only as scattered settings? For each profile, name the exact enforcement
  point(s) (path:line). Does each policy decision record: rule/profile version+digest,
  capability/action, target resource/path, decision+reason, deterministic-vs-human-gate, time
  +run correlation id? Where is the gap between current state and the 4 named profiles?
- P0.6: What does `paa doctor` (cli/main.py ~407) actually report? Does it state the ACTUAL
  sandbox implementation + isolation level, network controls SEPARATE from fs/process controls,
  refuse to present process-level confinement as VM isolation, and name missing
  scanner/proxy/signing-key/unsupported-adapter as a limitation? Does any fallback that weakens
  a guarantee stay explicit and unable to silently pass a policy gate?
- P1.2: Does a `.paa/policy.yaml` (or equivalent) repository policy file exist? If not, design
  the minimal schema-validated file (policy version, allowed harness ids/versions, required
  capture tier, approved signer trust roots, required tests/commands, path exclusions, approval
  requirements, max budgets, retention/export) that REFUSES unknown keys/capabilities (spec
  §P1.2 last line). Note the spec's caution: ship only after policy semantics stabilize.

Acceptance: per-item verdict + path:line evidence; for gaps, a design that reuses the existing
mandate/policy/sandbox seams and adds named profiles as DATA mapping to existing enforcement,
not a parallel policy engine.

## 4. Ownership
WRITE-SET: only reports/w0-investigation/INV-policy.md. READ-ONLY: all else.
FORBIDDEN: source, other reports, COMMS edits.

## 5. Parallel siblings
INV-capture, INV-harness, INV-cli. No write overlap. NOTE: INV-cli may propose doctor changes —
coordinate via ORCH; you own the doctor *investigation*, INV-cli owns CLI *report format*.

## 6. Skip list / traps
- AGENTS.md documents two OPEN policy decisions that belong to the operator — do NOT propose
  changing those; record them as operator-gated.
- The sandbox builds a child env with a fixed PATH deliberately — do not propose widening it.
- Do NOT run the full suite. No containers.

## 7. Environment
Read-only. grep/git only. No pytest, no DB, no containers.

## 8. Deliverables
Report at §4 path (ORCH-DIGEST first). No code commits. Final message ≤ 8 lines.