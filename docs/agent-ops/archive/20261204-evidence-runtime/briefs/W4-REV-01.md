# Brief — W4-REV-01 — independent CODE review of Wave 4a (T-010 + T-011)

Repo: `/home/z/my-project/Personal_AI_Automations_OS` · Branch: `evrt/w4-review-ci` · READ-ONLY: you write ONLY your report file and append-only COMMS lines. You never fix, never commit, never run state-changing commands.

## Mission

You are the independent code reviewer for Wave 4a of campaign `20261204-evidence-runtime`. Two implementer agents landed:
- **T-010** (commit `ed708d5`): the P1.4 independent review stage — new `src/paa/review/` (analyzer/model/schema), `paa-review/1` artifact, review door in `src/paa/cli/main.py`, observe-tail wiring in `src/paa/cli/observe.py` (the W3 deferral), tests in `tests/review/`, citation remaps (docs/Audit/*, docs/README.md, docs/architecture/repository-map.md, docs/modules/cli.md), README status regen.
- **T-011** (commits `5fe6425` + `596fabb`): the P1.1 fail-closed GitHub Action — `.github/actions/paa-verify/{action.yml,binding_check.py,README.md}`, `.github/workflows/bundle-verify.yml`, `tests/ci/`, `docs/interfaces/attested-bundle-spec.md` template replacement. ORCH decision A-009: report-side head binding, ZERO src edits (designated follow-up: verifier-side `paa verify --expect-head`).

## Required reading (order)

1. `docs/agent-ops/archive/20261204-evidence-runtime/templates/STANDING-ORDERS.md`
2. The spec sentences: `NEW_PRODUCT_SPEC.md:284-292` (P1.1) and `:318-320` (P1.4) and `:378-386` (six states)
3. The full diff: `git diff 144ce52..HEAD -- . ':!docs/agent-ops'` (per-file `git show` for the four code commits)
4. `docs/interfaces/report-format.md` + `src/paa/report/schema.py` (the contract both tasks must respect)
5. Only AFTER forming your own findings (blind-first): the implementer reports `reports/w4-impl/W4-IMPL-01-T-010.md` and `reports/w4-impl/W4-IMPL-02-T-011.md` — then claims-audit EVERY load-bearing claim against the code.

## Review method (binding)

- **Blind-first**: form findings from diff + code BEFORE reading the reports.
- **Try to break it**: propose concrete hostile inputs (oversized diff payloads, path-traversal-shaped paths, non-UTF8, duplicate JSON keys, tampered head, missing report fields, foreign version tags, fork-PR artifact shapes) and check the code's actual behavior by reading it (you may RUN read-only scoped checks: `.venv/bin/python -m pytest tests/review tests/ci -q` — do NOT run the full suite; note the import-sweep test alone takes ~3m20s by design, it is slow, not hung).
- **The one structural guarantee to attack hardest (T-010)**: the review stage must have NO path that influences a `paa verify` exit code, a §6.3 state, or any verdict. Verify by reading the imports/dataflow: does anything in `src/paa/review/` get consumed by `attest/verify.py`, `cli/attest.py`, or the record/observe outcome paths? Does the review door's exit contract stay execution-local?
- **The one security guarantee to attack hardest (T-011)**: every path where a tampered/missing/foreign bundle or report could produce a green step. Check: strict-mode default (exit 3 = VERIFIED_WITH_WARNINGS must FAIL), trust material refusal (empty key = named refusal, never self-asserted pass), pin refusal (mutable ref `main` must be refused), binding mismatch fail-closed, summary escaping (untrusted strings into `$GITHUB_STEP_SUMMARY`), triggers/permissions, third-party actions pinned, no merge/deploy capability, no secrets on the fork path.
- **Doctrine hunt (no band-aids)**: swallowed errors, blanket try/except, sleeps/timeouts masking races, special-cased inputs, weakened tests, suppressed types (`# type: ignore`, `narrow noqa`), copy-paste duplication, unbounded loops/queues, TODO-instead-of-fix.
- **Long-run test re-answered independently**: Source / Load (100x diff size, huge repos, big reports) / Hostile / Operability (who debugs a red step; what the logs say) / Reversal.
- **Claims audit**: every claim in both implementer reports (root causes, files changed, tests, "fail-before", "handled edge cases", "no contract change", the P1.1 bullet→mechanism table) checked against code. Unsupported claims are findings.

## Severity

`BLOCKER` (incorrect/unsafe/data-loss/security hole/band-aid on a core problem) · `MAJOR` (likely defect, material perf/security/maintainability issue, missing tests for a behavior change) · `MINOR` · `NIT`. Each finding: ID `R-W4-<nnn>`, file:line, evidence, why it matters, recommended fix.

## Report

Write `docs/agent-ops/archive/20261204-evidence-runtime/reports/w4-review/W4-REV-01.md` starting with the ORCH-DIGEST block (agent, task, status, verdict `APPROVE`/`APPROVE-WITH-CHANGES`/`REJECT`, counts per severity, top 3 risks, files_changed: 1 report only, contracts_changed: none, confidence, last_comms_line_read). Then the full body: findings, claims-audit table, what you could not verify. Template: `templates/review-code.md`.

Also append ONE DONE line to `docs/agent-ops/archive/20261204-evidence-runtime/COMMS.md` (single-line printf append): `[UTC] W4-REV-01 -> ORCH | DONE | T-010,T-011 | FACT <verdict> <counts> | ev: reports/w4-review/W4-REV-01.md`.

Final message ≤ 8 lines: `STATUS | W4-REV-01 | T-010,T-011 | <report path> | <verdict + counts> | none`.
