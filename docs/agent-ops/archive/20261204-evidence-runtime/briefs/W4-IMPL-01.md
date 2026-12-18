# Brief — W4-IMPL-01 — T-010: the independent review stage (P1.4) + the observe-tail follow-up

Repo: `/home/z/my-project/Personal_AI_Automations_OS` · Branch: `evrt/w4-review-ci` (verify with `git branch --show-current` before every commit; never switch) · Venv: `.venv/bin/python` · Campaign: `docs/agent-ops/archive/20261204-evidence-runtime/`

## 1. Mission (the why)

NEW_PRODUCT_SPEC.md P1.4 [318-320, verbatim]: *"Allow a second harness or deterministic analyzer to inspect the exact final diff and return structured findings. The review result is evidence, not authorization to merge. A model cannot convert a failing test or denied action into a pass."*

Today nothing in the tree implements this: there is no `src/paa/review/` package, no `paa-review/1` tag, no review door. You build the review stage as a new module over the seams that already exist, wire its CLI door, and wire the observe tail that Wave 3 explicitly deferred to Wave 4. Failure looks like: a review stage that can influence an exit code, a state, or a verdict — that is the one thing the spec forbids.

You work alongside W4-IMPL-02 (T-011, the GitHub Action). It owns `.github/**`, `docs/interfaces/attested-bundle-spec.md`, `src/paa/cli/attest.py` — READ-ONLY for you. You are the SOLE writer of `src/paa/cli/main.py` in this wave.

## 2. Required reading (in this order; excerpts are binding)

1. `docs/agent-ops/archive/20261204-evidence-runtime/templates/STANDING-ORDERS.md` — the rules you operate under.
2. `docs/agent-ops/archive/20261204-evidence-runtime/00-mission.md` — mission, hotspots, assumptions A-001..A-009.
3. `reports/w0r-investigation/W0R-INV-cli.md` §1.4 (lines ~112-126) — the verified seam map for T-010. Key facts (verified at 574ed36; re-verify anything you build on):
   - **"the exact final diff"** has three producers: `_git_facts(workspace, since)` with the `rev-parse --end-of-options` hardening and the refuse-empty-diff-after-HEAD rule [src/paa/attest/bundle.py:353-407]; the observe bundle's `GitChanges` before/after [src/paa/observe/observer.py:443-446]; the **signed** diff section inside a bundle read back via `read_section` [src/paa/attest/verify.py:893-896]. **The bundle's signed section is the exact diff; a live recompute must be compared to it, not substituted for it.**
   - "a second harness or deterministic analyzer": deterministic analyzer = a pure function over diff text (**nothing executes bundle content** — the §4.2 rule the verifier holds [verify.py:362-364]); second harness = the `HarnessAdapter` registry pattern [src/paa/evals/harnesses.py:60-121].
   - "structured findings": a `paa-review/1` artifact following the in-repo constant+golden pattern (`REPORT_SCHEMA`/`REPORT_JSON_SCHEMA` in `src/paa/report/schema.py`). **No `*.schema.json` files, no new dependency (no jsonschema).**
   - "evidence, not authorization": findings must never touch `EXIT_BY_STATE` [src/paa/cli/attest.py:52-59] nor `VerificationResult`/`RecordOutcome.state` — structural guarantee: the review stage has no write path into them. Reversal test: reverting the review stage changes no exit code.
   - Cost: measure the stage's own wall time at the seam (`review_time_ms`) — T-012 (a LATER sub-wave, not yours) consumes it.
4. `NEW_PRODUCT_SPEC.md:318-320` and `:378-386` (the six-state honesty vocabulary; "No single green 'success' badge should hide a T1-only capture or an unresolved external action").
5. `docs/interfaces/report-format.md` — the landed `paa-report/1` contract (version tag, validator-subset schema, escape discipline) — your `paa-review/1` mirrors its discipline, it does NOT modify it.
6. `src/paa/report/` — the landed renderer module (model, render, schema, escape). Reuse its escape discipline for any untrusted string.
7. `docs/agent-ops/archive/20261204-evidence-runtime/templates/report-implementation.md` — your report template.
8. `tests/report/test_schema.py` — the golden/old-keys pin pattern your tests follow.

## 3. Ownership

WRITE-SET (may edit):
- `src/paa/review/` — NEW package (your design; suggested: `__init__.py`, `model.py`, `analyzer.py`, `schema.py` or fewer — keep cohesion).
- `src/paa/cli/main.py` — SOLE WRITER this wave: register the review door (e.g. `paa review <bundle-dir|run-dir>`) on the existing typer app.
- `src/paa/cli/observe.py` — tail wiring ONLY (see task 2 below). Nothing else in that file.
- `tests/review/` — NEW test package.
- Citation remap: if your `main.py`/`observe.py` edits shift line citations, fix the citing docs (the lock test names them; docs/agent-ops and docs/plans are excluded). The `init` command stays pinned last in main.py (docs cite line numbers).
- `README.md` status block — regenerate ONLY with `.venv/bin/python scripts/status.py --write` after your source edits (never hand-edit).

READ-ONLY: everything else. FORBIDDEN: `src/paa/cli/attest.py`, `.github/**`, `src/paa/evals/**`, `src/paa/report/**` (reuse via import, do not edit — if it needs a change, post `NEED` in COMMS and finish without it), `pyproject.toml` (no new deps), other agents' files.

## 4. Deliverables

### Task 1 — T-010 the review stage
- New `src/paa/review/` module: given a bundle (or run dir), read the **signed diff section** (`read_section` seam), run a deterministic analyzer (pure function over the diff text — e.g. structural/risk-pattern findings: oversized hunks, binary blobs, path-traversal-shaped paths, secrets-shaped strings, mass deletions; keep the analyzer honest: it names patterns, it does not judge correctness), and emit a `paa-review/1` artifact: version tag constant, findings list (id, severity vocabulary, path, evidence excerpt — escaped), `review_time_ms` measured at the seam, and the diff identity it reviewed (bundle digest + head).
- A second-harness reviewer MAY be supported through the HarnessAdapter registry pattern (id/mediation/duplicate-id refusal) as an optional adapter seam — deterministic analyzer is the required default. No live model call in this sandbox (no key); if you add a model path it must be structured via `ModelRouter.complete_structured` fail-closed semantics and SKIP by name without a key.
- CLI door in `main.py`: human output (text, escaped) + `--json` (the `paa-review/1` artifact, validated by the hand-written validator). Exit contract: the review door's own exit reflects only *its own execution* (0 = review produced findings artifact; 1 = refusal/error) — **never** the reviewed change's verdict.
- Honesty rules: every finding is inert-escaped evidence; `not_applicable`/absence is named, never a silent skip; the artifact states it is evidence, not authorization.

### Task 2 — the observe-tail follow-up (W3 deferral, COMMS 2026-12-13)
- Wire `src/paa/cli/observe.py`'s human tail to the landed report renderer (`render_text`/model seam in `src/paa/report/`) per the W3-DEEP design D1.1 pattern: keep the existing state/exit/duration/bundle/correlation lines, append the 11-item block rendered from what the observe bundle actually carries, naming absences honestly (a hostile/unreadable bundle is a named absence, never a traceback). This is the smallest honest wiring; if the renderer's model genuinely cannot be built from an observe bundle alone, report PARTIAL with the exact gap instead of forcing it.

## 5. Acceptance criteria (measurable)

1. `paa review` over a known bundle returns a validated `paa-review/1` artifact whose findings match the analyzer's expected output for that diff (golden test).
2. Reversal: a test proves the review stage cannot alter any `paa verify` exit/state — e.g. run verify with and without a review artifact present, assert identical exit codes (and assert `EXIT_BY_STATE` untouched by imports/greps if feasible).
3. Hostile classes refuse structurally: oversized diff/payload, non-object findings, path-traversal-shaped paths in findings, duplicate keys, non-UTF8 bytes — structured refusal, never a traceback.
4. New tests in `tests/review/` follow house style (newspaper-headline English names, module docstring stating the pinned contract, `tmp_path` fixtures); each behavior-changing test has fail-before evidence where applicable (state the mechanism; the orchestrator re-proves at gate).
5. Scoped checks green before you commit: `.venv/bin/python -m ruff check src/paa/review src/paa/cli tests/review`, `.venv/bin/python -m mypy src` (0 findings — strict baseline), scoped pytest (`tests/review`, plus the scopes your edits touch: `tests/cli`, `tests/report`, `tests/conventions` for the citation lock). Quote real command + real output in your report.
6. Citation lock green (`tests/conventions/test_docs_references.py`) after any remap; `scripts/status.py --write` regenerated.
7. Commit protocol (STANDING-ORDERS §11-15): verify branch; `git add -- <explicit paths>`; commit code first with trailers `Task: T-010` / `Agent: W4-IMPL-01` / `Wave: 4` / `Report: docs/agent-ops/archive/20261204-evidence-runtime/reports/w4-impl/W4-IMPL-01-T-010.md`; then the report as a separate docs-only commit naming the code SHA. Do NOT run the full pytest suite (orchestrator's gate); do NOT push.

## 6. Long-run test (answer in your report)

Source / Load (100x diff size, huge repos) / Hostile input / Operability (observe, roll back) / Reversal (which test fails if the stage is reverted?).

## 7. Stop conditions

Same failing approach 3× → `BLOCKED`. Needed edit outside write-set → post `NEED` to COMMS (`printf '%s\n' "[ts] W4-IMPL-01 -> ORCH | NEED | T-010 | FACT ... | ev: path:line" >> docs/agent-ops/archive/20261204-evidence-runtime/COMMS.md`), finish the safe part, report `DEFERRED-DEPENDENCY`. Plan contradicts code with evidence → say so in the report, do not implement the wrong thing.

## 8. Report

Start `reports/w4-impl/W4-IMPL-01-T-010.md` early, append as you work, ORCH-DIGEST block at top (template: `templates/report-implementation.md`). Final message to the orchestrator ≤ 8 lines: `STATUS | agent | task | report path | commit SHAs | blockers`.
