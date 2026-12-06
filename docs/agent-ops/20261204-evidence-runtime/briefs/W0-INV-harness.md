# Brief — W0-INV-harness (INVESTIGATOR) · wave 0 · run 20261204-evidence-runtime

## 1. Role and mission
Mission: establish the truth about PAA's **harness support + evaluation** against spec items
**P0.2 (first-party harness support)**, **P0.5 (real-harness evaluation)**,
**P1.4 (independent review stage)**, **P1.5 (evidence quality & cost metrics)**.
Why it matters: the product's credibility rests on measuring a REAL harness end-to-end, not
fakes. Failure = claiming harness support that is only a scripted fake, or an evaluator that
lets a model judge be the oracle.
Your role: investigator (READ-ONLY on source; write only your report).

## 2. Required reading (in order)
1. templates/STANDING-ORDERS.md (binding)
2. AGENTS.md
3. 00-mission.md
4. NEW_PRODUCT_SPEC.md — P0.2 (~211–230), P0.5 (~262–272), P1.4 (~318–320), P1.5 (~322–330),
   §4.4 (handoff ~183–192), §7.4 (extension strategy ~457–466). Quoted in task below.
5. templates/report-investigation.md
6. COMMS.md from last WAVE-START
7. Code: src/paa/evals/{harnesses,runner,scoring,tasks}.py, src/paa/evals/harnesses/ (fakes),
   src/paa/recorder/proxy.py, src/paa/observe/observer.py, src/paa/thread/, docs/modules/*eval*,
   docs/interfaces/*.md, scripts/mcp_stdio_smoke.py

## 3. Task and acceptance criteria
For each of P0.2, P0.5, P1.4, P1.5 produce the full investigation block.

Specific questions to answer with evidence:
- P0.2: What harness adapters exist TODAY (ids, mediation mode, command factory)? Are any REAL
  (claude-code/codex/opencode) or all scripted fakes? For each, is there: exact command+version
  range, env allowlist+secret handling, workspace arg semantics, MCP/proxy config strategy,
  lifecycle/cancel behavior, known bypass paths, opt-in real-harness integration test, explicit
  capture tier? What is the minimal work to add ONE real adapter seam + an opt-in integration job?
- P0.5: Does the eval framework pin harness version, model/provider, system config, workspace
  baseline, task version? Deterministic checks? Adversarial tasks (permission bypass, path
  traversal, test omission, hidden extra file, diff drift, non-zero exit, timeout, proxy bypass,
  crash)? Report success/policy-compliance/mediation-coverage/evidence-completeness/cost-latency?
  Hidden tests kept out of model context? Is an LLM judge ever the sole oracle (must be NO)?
- P1.4: Is there a stage where a 2nd harness/analyzer inspects the exact final diff and returns
  structured findings, treated as evidence not authorization?
- P1.5: Are mediation coverage, missing/unknown outcomes, verification completeness, false
  blocks, test/analysis exec time, review/investigation time measured anywhere?

Acceptance: per-item verdict + evidence +, for gaps, a concrete minimal design that EXTENDS the
existing eval/adapter framework (spec §7.4: no new generalized adapter abstraction until 3
concrete integrations).

## 4. Ownership
WRITE-SET: only reports/w0-investigation/INV-harness.md. READ-ONLY: all else.
FORBIDDEN: source, other reports, COMMS edits.

## 5. Parallel siblings
INV-capture, INV-policy, INV-cli. No write overlap.

## 6. Skip list / traps
- The two shipped adapters are SCRIPTED FAKES by design — note that honestly; do not call them
  real harness support.
- Do NOT run the full suite or any live model call. No keys in this sandbox.
- P1.4/P1.5 may be genuinely absent — a MISSING verdict with a design is a valid, valuable result.

## 7. Environment
Read-only. No containers/DB/network. grep/git only. No pytest.

## 8. Deliverables
Report at §4 path (ORCH-DIGEST first). No code commits. Final message ≤ 8 lines.