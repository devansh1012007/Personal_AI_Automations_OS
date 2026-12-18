# Brief — W1-IMPL-02 (implementer) · wave 1 · run 20261215-p0-safety-hygiene

## 1. Role and mission
Land the three hygiene fixes (plan items P-002, P-004, P-008) with fail-first structural tests, as three focused commits. Why it matters: a compiled coverage binary sits in git, a supply-chain-critical npm install floats unpinned, and static test credentials are committed — each small, each a standing hole. Failure looks like: an over-broad ignore pattern hiding legitimate files, a pin that breaks the eval workflow, or dynamic secrets that break `test-env.sh`'s data-survives-`down` promise.

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261215-p0-safety-hygiene/templates/STANDING-ORDERS.md` (binding; commit protocol §12/§15)
2. `AGENTS.md` — skim operator rules + Environment section (baseline)
3. `docs/agent-ops/archive/20261215-p0-safety-hygiene/00-mission.md`
4. Plan items (verbatim, `docs/plans/2026-12-15-paa-next-phases.md` §2): "P0-2 .gitignore. Add `*.pem`, `*.key`, `credentials*.json`, `id_rsa*`."; "P0-4 Pin the npm package in eval-integration.yml:36 to an exact version at least two weeks old."; "P0-8 Static test credentials. Generate the Garage `rpc_secret` and admin token at test-env startup instead of committing them (`scripts/test-env.sh:170-206`)."
5. Investigation: `docs/agent-ops/archive/20261215-p0-safety-hygiene/reports/w0-investigation/W0-INV-01-hygiene-code.md` — sections P-002, P-004, P-008 IN FULL (approved designs, exact line anchors, test designs, traps)
6. House style for structural workflow tests: `tests/ci/test_workflow_shape.py`
7. Report template: `templates/report-implementation.md`; `COMMS.md` (from the last WAVE-START)

## 3. Tasks and acceptance criteria
Three focused commits (a), (b), (c):

**(a) `.gitignore` + untrack `.coverage`** (APPROVED: Option A + blessed rider)
- Add: `*.pem`, `*.key`, `credentials*.json`, `id_rsa*` — plus the blessed rider `.coverage*`, `coverage.xml`, `htmlcov/` (prevents the binary's return; note this rider as a plan deviation in the report).
- Untrack: `git rm --cached .coverage` (the file stays on disk; after (a) it is ignored).
- New test `tests/conventions/test_gitignore_hygiene.py` per the investigation's design: (1) `.coverage` not in `git ls-files` — RED today; (2) parametrized `git check-ignore -q` over `secrets/x.pem`, `secrets/x.key`, `credentials/prod.json`, `id_rsa_deploy`, `ID_RSA` — RED today; (3) control case: `git check-ignore -q src/paa/config.py` must FAIL (not ignored) — green before and after (guards against over-broad patterns). Implementers may run git read-only commands inside tests via subprocess following existing conventions-test patterns (look at how `tests/conventions/` already shells out, if any; if none do, use plain filesystem assertions against a temp dir + read `.gitignore` content — pick the pattern that is deterministic and does not depend on the repo's git state at test time EXCEPT for the tracked-.coverage assertion, which may use `git ls-files`).

**(b) Pin the npm package** (APPROVED: Option A + structural pin test)
- `eval-integration.yml:36`: `npm install -g @anthropic-ai/claude-code@<exact-version>` + an inline comment naming the pin date. Version selection: query the npm registry (e.g. `curl -s https://registry.npmjs.org/@anthropic-ai/claude-code | python -c "import json,sys; d=json.load(sys.stdin); print(...)"` or `npm view` if npm exists) and pick the newest version published **on or before 2026-12-01** (≥2 weeks old at baseline). If the registry is unreachable or no such version exists → BLOCKED per standing orders.
- New test `tests/ci/test_eval_workflow_shape.py` (house style of `tests/ci/test_workflow_shape.py`, structural assertions over the raw YAML text): (1) the pinned install form is present (`@anthropic-ai/claude-code@<version-without-range>`); (2) the bare unversioned spec is absent. RED before (b), GREEN after.
- Do NOT touch anything else in the workflow (dispatch-only; secrets untouched).

**(c) Dynamic Garage secrets in `scripts/test-env.sh`** (APPROVED: Option A — write-once generated secrets)
- At the garage block (:178-218): on `up`, if `$RUN/garage.rpc_secret` (under the script's existing run dir, e.g. `/tmp/paa-test-env/` — follow the script's own `garage-creds` write-once pattern at :217) does not exist, generate with `openssl rand -hex 32` (with a documented /dev/urandom fallback if openssl is absent) and write it mode-0600; same for `garage.admin_token`. Then use the file contents for `garage.toml` generation (replacing the static `rpc_secret = 9a52…` at :190 and `admin_token = "paa-test-admin-token"` at :201) and for the `sed`/export lines (:203, :206 — note the vestigial `export GARAGE_RPC_SECRET` is folded into this edit).
- INVARIANT to preserve: `down` does NOT wipe Garage's meta dir — restart with persisted data must keep working (write-once files make this safe; never regenerate while data exists).
- SeaweedFS keys (`:169-171`) stay static — explicitly OUT of scope (orchestrator decision; recorded as Track B).
- New test `tests/deployment/test_test_env_garage_shape.py` per the investigation's design: (1) no `[0-9a-f]{64}` literal in the garage section — RED today; (2) no `paa-test-admin-token` literal — RED today; (3) generation + write-once guard present — RED today; (4) control: the seaweed section is untouched by these assertions. Structural only — NO garage server start, NO network download in tests.

Acceptance criteria (measurable):
1. Each new test's RED-before evidence captured verbatim in the report (run the test before each fix).
2. `pytest tests/conventions/test_gitignore_hygiene.py tests/ci/test_eval_workflow_shape.py tests/deployment/test_test_env_garage_shape.py -q` → all green after.
3. `pytest tests/ci/test_workflow_shape.py -q` still green (17→ its current count; you did not touch it).
4. `git ls-files .coverage` → empty; `git check-ignore -q .coverage` → exit 0.
5. `bash -n scripts/test-env.sh` passes; the script's seaweed/redis blocks byte-identical except the lines your design requires (verify with `git diff`).
6. ruff + mypy clean on the new test files.

## 4. Ownership
WRITE-SET: `.gitignore`, `.coverage` (index only), `.github/workflows/eval-integration.yml`, `scripts/test-env.sh`, the three new test files above, your report `docs/agent-ops/archive/20261215-p0-safety-hygiene/reports/w1-impl/W1-IMPL-02-T-102.md` (mkdir -p as needed), COMMS one-liners.
READ-ONLY: everything else. FORBIDDEN: `ci.yml`, `deploy.yml`, `tests/ci/test_workflow_shape.py`, `src/**`, push/fetch.

## 5. Parallel siblings this wave
W1-IMPL-01 (record.py/core.py/recorder tests), W1-IMPL-03 (three doc files). No overlaps. Do not run the full suite (shared tree).

## 6. Skip list and known traps
- Trap: `.gitignore`'s new patterns must not ignore tracked files — investigation verified none match today; keep it that way (the control-case test enforces the spirit).
- Trap: the eval workflow is dispatch-only — do not "fix" its secrets or triggers while pinning.
- Trap: `down` must preserve Garage data across restarts; a naive per-startup rotation breaks restart-with-persisted-data (investigation top-risk #3). Write-once files are the approved design.
- Trap: do not regenerate secrets when the run dir already has them (idempotent `up` while running).
- No lockfile work in this wave (T-202 owns P-003 in Wave 2).

## 7. Environment and tests
Scoped commands only. python = `/home/z/my-project/venvs/paa/bin/python`. Network use limited to the npm registry metadata query for version selection. Do NOT start servers, do NOT run the full suite, kill anything you start.

## 8. Deliverables
Report: `docs/agent-ops/archive/20261215-p0-safety-hygiene/reports/w1-impl/W1-IMPL-02-T-102.md` (ORCH-DIGEST first; per-commit sections with RED-before evidence).
Commits: three focused code commits (a/b/c) with trailers `Task: T-102 / Agent: W1-IMPL-02 / Wave: 1 / Report: <path>`, explicit paths only; then your report as a docs-only commit listing the code SHAs. NEVER push.
Final message (≤ 8 lines): STATUS | agent | task | report path | commit SHAs | blockers.
