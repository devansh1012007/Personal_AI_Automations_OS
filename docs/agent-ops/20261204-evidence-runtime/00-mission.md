# 00 — Mission — run 20261204-evidence-runtime

## Invocation
`/wave-orchestrator start working according to the spec NEW_PRODUCT_SPEC.md`

## Product direction (from NEW_PRODUCT_SPEC.md)
PAA is to become a **local-first execution assurance runtime for AI-assisted software
changes**: record *why* an agent was allowed to act, capture what crossed observable
boundaries (T2 mediated vs T1 observed), verify the resulting change deterministically,
and produce a **portable, offline-verifiable evidence bundle**.

**Implementation principle (spec §0):** *Extend the existing PAA runtime; do not rewrite it.*
Spec §7.1 lists the components to reuse verbatim — Runtime, ledger/event/replay/recovery,
mandates + deterministic policy, sandbox + typed capability facade, recorder/proxy/observer,
attested-bundle builder + standalone verifier, `paa thread`, ACP/MCP, pipeline package + evals.
All of these already exist in this tree (Waves 6–9 + review rounds landed).

## Therefore the real task is a DELTA, not a build
For each P0/P1 item, establish: does the current tree already satisfy it (EXISTS /
ALREADY-FIXED), is it PARTIAL, or MISSING? Then close only the real gaps in verified waves,
**reusing existing seams** and honouring every "must not" in the spec (no fully-mediated
inference from launch, no signature=identity claim, no test-exit=correctness claim, fail-closed
for guarantees, unknown is first-class, never execute bundle contents during verify).

## Scope
- IN: P0.1–P0.6 (required for a credible first product) and P1.1–P1.5 (after golden path).
- OUT (explicit non-goals, spec §2.4 / §13.3): IDE/editor, new model, hosted factory,
  generic scheduler, agent marketplace value, compliance cert, guaranteed all-agent
  compatibility, guaranteed mid-thought resume, full RBAC/compliance admin, collaborative
  IDE / multiplayer editor / remote daemon fleet.
- OUT (operator-gated): the §11 open decisions and §10 pilot criteria that need real pilot
  teams / a real buyer. These are recorded, not implemented.

## Commands (from AGENTS.md; verified present)
- Gate order: `.venv/bin/python -m ruff check src tests` → `.venv/bin/python -m mypy src`
  → `.venv/bin/python -m pytest tests/ -q`
- Focused: `pytest tests/<dir> -q`, `pytest -m "not slow"`, markers `requires_postgres`
  (needs `PAA_TEST_POSTGRES_DSN`), `requires_s3`, `requires_attest`.
- Env: repo-local `.venv/` (Python 3.12.3), ruff 0.17.4, mypy 2.4.1, pytest 9.2.0.
- No service containers this session → server-gated suites skip by design; CI gate(all) is
  the authority for postgres/seaweedfs/rustfs paths.
- mypy strict, warn_unreachable; ruff line-length 100, bandit `S` on; baseline for both is 0.

## Baseline (captured preflight, background)
- BASE_SHA: 474d45714f03aa63836804877d78a4e33d0f8ec7 (main, the spec-merge commit)
- Branch: ops/20261204-evidence-runtime
- Baseline gate output: `.opencode-gate/baseline.txt` (ruff/mypy) + `.opencode-gate/pytest-baseline.txt` (pytest).
- RESULT (baseline, on `main` @ 474d457, before any source change):
  - ruff `check src tests` → All checks passed (0)
  - mypy `src` → Success, 0 issues in 255 source files
  - pytest `tests/ -o addopts="--strict-markers --strict-config"` → **10 failed / 5626 passed / 240 skipped / 1 xfailed** (exit 0 of the pipeline; the 10 are PRE-EXISTING on main, NOT caused by this run).
  - Known baseline failures (7 of 10 captured by name; all pre-existing):
    - tests/docssite/test_crosslinks.py::test_external_links_point_at_the_cited_lines_exactly
    - tests/docssite/test_render.py::test_the_whole_corpus_renders_without_defects
    - tests/pipelines/test_examples.py::TestTheAuthorsOwnDoor::test_the_examples_own_checks_pass_where_it_lands[tdd-loop]
    - tests/pipelines/test_examples.py::TestTheAuthorsOwnDoor::test_the_examples_own_checks_pass_where_it_lands[tree-of-thought]
    - tests/pipelines/test_scaffold.py::TestTheAuthoringDoors::test_the_generated_test_skeleton_passes_where_it_lands
    - tests/recorder/test_core.py::TestTheDoneWhen::test_a_cooperating_harness_session_produces_a_verifying_bundle
    - tests/recorder/test_core.py::TestTheChaosMatrix::test_a_self_sigkill_harness_is_classified_and_the_record_survives
  - NOTE: the recorder/docssite baseline failures overlap the T-001/T-002 domains; waves must not "fix" them silently and must compare against this 10-failure baseline (a NEW failure is a regression; these 10 are not).

## Pre-existing uncommitted changes (never touch, never commit)
`git status --porcelain` at preflight showed only untracked: `$HOME/`, `PR-BODY-W7C.md`,
`docs/Audit/`. These are NOT part of this run; agents must not add or modify them.

## Hotspots (single-writer files)
- `src/paa/cli/main.py` — the CLI registration file; every wave that adds a command collides
  here. Single-writer rule: only the agent that owns the CLI task edits it in a wave.
- `pyproject.toml` — deps/extras/mypy/ruff config.
- `docs/interfaces/attested-bundle-spec.md`, `docs/interfaces/record-format.md` — versioned
  contracts; changes need an ADR + version bump discipline.
- `src/paa/core/types.py` (EventType), `src/paa/ledger/replay.py`, `src/paa/ledger/recovery.py`
  — adding an event touches all three (AGENTS.md rule).
- `storage/relational/schema_sqlite.sql` + `schema_postgres.sql` — parity lock; add to both.
- README status block (generated by `scripts/status.py`) — regenerate, don't hand-edit.

## Assumptions (A-nnn)
- A-001: "Work according to the spec" = close the P0/P1 delta, not re-derive the whole product.
  The spec's own implementation principle demands extension, not rewrite.
- A-002: Real-harness integration (P0.2) and pilot criteria (§10) that need a live model key /
  real pilot teams are operator-gated in this sandbox; we build the *adapter seam + opt-in
  integration job scaffolding + docs*, and mark live runs NOT-RUN (needs real harness/key).
- A-003: No new EventType or schema migration unless a P0 item genuinely requires it; prefer
  reusing the existing recorder/observe/attest/thread seams the spec names.
- A-004: SCOPE = Waves 1–4 (P0 core + P1 report/CI/review); T-013 (P1.2 repo policy) deferred
  per the spec's own gate (P1.2:296). Operator-gated §10/§11 items recorded, not built. Waves are
  independently verifiable, so the run can stop after any wave. (Chosen because the approval
  question was repeatedly cancelled by environment restarts and the user asked to start working;
  this is the recommended default and is reversible wave-by-wave.)
- A-005: Real-harness P0.2 = build the adapter seam (version_range/evidence_tier fields) + one
  real adapter row (claude-code) with an opt-in integration test that SKIPs by name without the
  binary/key. No live model run in this sandbox (no key); CI/operator runs the live job.

## Investigation domains (Wave 0)
- INV-capture: P0.1, P0.3 — recorder/proxy/observer + attest bundle + standalone verifier.
- INV-harness: P0.2, P0.5, P1.4, P1.5 — evals/harnesses, runner, scoring, tasks, mediation.
- INV-policy: P0.4, P0.6, P1.2 — mandate/policy engine, sandbox capabilities, doctor, config,
  repository policy file.
- INV-cli: P1.1, P1.3, §6 — CLI surfaces, reviewer report formats, GitHub Action (new),
  run summary states.