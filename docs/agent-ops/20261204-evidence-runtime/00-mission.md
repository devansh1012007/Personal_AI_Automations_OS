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
- Repo-local `.venv/` (Python 3.12), ruff 0.17.7, mypy 2.4.1, pytest 9.2.0, click 8.5.1 (2026-12-13 rebuild). NOTE: a scoped run under the older interpreter at `/home/z/.venv` (click 8.1.8, pytest 9.0.2) showed `tests/cli` `test_usage_is_exit_2` failing (click `mix_stderr` env-sensitivity); the current resolution passes it — that failure is an artifact of the stale interpreter, not of the tree.
- No service containers this session → server-gated suites skip by design; CI gate(all) is
  the authority for postgres/seaweedfs/rustfs paths.
- mypy strict, warn_unreachable; ruff line-length 100, bandit `S` on; baseline for both is 0.

## Baseline (REFRESHED 2026-12-13 by the resuming orchestrator; supersedes the 474d457 baseline below)
- BASE_SHA (current campaign): 574ed36 on branch `evrt/w1r-reconcile-harden` (code identical to `d1772bd`; 574ed36/e9ab96c are docs-only commits: the implementation plan + wave-0R investigation artifacts).
- History: the original baseline was captured at `474d457` (10 pre-existing failures). The audit campaign (PRs #8–#11, 98 commits, CLOSED 2026-12-12) fixed ALL of them; its close-out verified 6,532 passed / 245 skipped / 2 xfailed / 0 failed at `d1772bd`.
- RESULT (baseline on 574ed36, repo venv `.venv` pytest 9.2.0 / ruff 0.17.7 / mypy 2.4.1, before any source change, log `/tmp/baseline_w1r.log`):
  - ruff `check src tests` → **All checks passed!** (exit 0)
  - mypy `src` → **exit 0, no issues**
  - pytest `tests/ -q` → **exit 0; 6,527 passed / 250 skipped / 2 xfailed / 0 failed** (6,779 collected, parsed from dot output; `-q` suppresses the summary line)
  - `scripts/status.py --check` → "README.md block matches the generated block" (exit 0)
  - DELTA vs the audit close-out (−5 passed / +5 skipped): RESOLVED 2026-12-13 via the `-rs` diagnostic (`/tmp/skip_reasons.log`). Full skip breakdown (250): 158 postgres extra+DSN, 41 qdrant/vector extra, 33 graph extra (kuzu), 6 psycopg (postgres extra driver), 5 redis extra, 2 redislite (test-env shim, not in pyproject), 2 TUI wall-clock smoke (host-load guard, self-documenting; the load-independent import-graph assertions still ran), 1 shell start-failure (host condition), 1 otel extra, 1 sentence-transformers/embeddings extra, 1 live S3 server, 1 driver-present conditional. EVERY skip is a missing EXTRA (dev shape is api/s3/attest/tui by design), a missing SERVER (no docker — A-008), or a host-conditional guard. NO skip is caused by a missing documented dev dependency. The −5/+5 delta vs the close-out is host-conditioned variance in the guarded smoke tests (idle host then, busy host now); CI (all-shape) is the authority for the extra-gated suites. No failures.
  - Known-benign: `PytestUnraisableExceptionWarning` ("RuntimeError: Event loop is closed") appears in warnings summary; exit 0; pre-existing pattern, not a failure.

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
- A-004 (SUPERSEDED 2026-12-13): SCOPE was Waves 1–4; the operator has since approved the full run ("don't stop until all 5 gates are done") — scope is now W1R→W5 per docs/plans/2026-12-13-evidence-runtime-implementation.md, with W5 (T-013) executed after P0.4 stabilizes in W2. §10/§11 items stay operator-gated, recorded not built.
- A-005: Real-harness P0.2 = build the adapter seam (version_range/evidence_tier fields) + one
  real adapter row (claude-code) with an opt-in integration test that SKIPs by name without the
  binary/key. No live model run in this sandbox (no key); CI/operator runs the live job.
- A-006 (2026-12-13, Wave 0R): the §6.3 six-state exit contract (incl. 4/5/6) is pinned on the
  `paa verify` door ONLY (`cli/attest.py::EXIT_BY_STATE`). `paa record verify` keeps its existing
  0/1/2 chain contract; no new exit codes there (the record tail points operators at `paa verify`).
- A-007 (2026-12-13, Wave 0R): exit 5/INCOMPLETE is unreachable from honest producers today
  (`attest/bundle.py` hardcodes `truncated: False`). T-002R first tries an honest signed fixture;
  if genuinely unreachable, pins the state derivation + CLI mapping at the closest honest seam and
  documents the unreachability as a finding. Never mock the unit under test.
- A-008 (2026-12-13, environment): this sandbox has no docker; service-gated suites
  (requires_postgres / requires_s3) skip locally BY DESIGN and CI is their authority
  (paa-quality-gate skill). All documented dev deps ARE installed (dev extra resolves
  paa[api,s3,attest,tui]); a skip due to a missing DEPENDENCY would be a defect, a skip due to a
  missing SERVER is not. The repo venv is `.venv` (uv, Python 3.12); uv pip must be pointed at it
  explicitly (`--python .venv/bin/python`) because the shell exports a stale VIRTUAL_ENV.

## Investigation domains (Wave 0)
- INV-capture: P0.1, P0.3 — recorder/proxy/observer + attest bundle + standalone verifier.
- INV-harness: P0.2, P0.5, P1.4, P1.5 — evals/harnesses, runner, scoring, tasks, mediation.
- INV-policy: P0.4, P0.6, P1.2 — mandate/policy engine, sandbox capabilities, doctor, config,
  repository policy file.
- INV-cli: P1.1, P1.3, §6 — CLI surfaces, reviewer report formats, GitHub Action (new),
  run summary states.