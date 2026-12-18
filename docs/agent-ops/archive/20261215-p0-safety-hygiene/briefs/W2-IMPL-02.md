# Brief — W2-IMPL-02 (implementer, DEEP) · wave 2 · run 20261215-p0-safety-hygiene

## 1. Role and mission
Execute T-202 (plan P-003): introduce `uv.lock` and make CI's gate-matrix installs consume it, with the exceptions list recorded. Failure looks like: a half-converted CI that passes the acceptance while other sites still float, a lock that doesn't actually reproduce the dev environment, or a broken pip-audit/cache pipeline.

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261215-p0-safety-hygiene/templates/STANDING-ORDERS.md` (binding)
2. `docs/agent-ops/archive/20261215-p0-safety-hygiene/00-mission.md` + ORCH scope decision in `docs/plans/2026-12-15-paa-next-phases.md` Appendix B (F-005)
3. Investigation: `docs/agent-ops/archive/20261215-p0-safety-hygiene/reports/w0-investigation/W0-INV-01-hygiene-code.md` — section P-003 IN FULL (the 10 install sites, the approved Option A design, the ci.yml machinery constraints, the exact recommended mechanism) — this is your build spec
4. The design record requirement (DEEP task): write the D1 design-decision block (per `templates/report-deepdive-addendum.md`) into your report BEFORE editing
5. House style: `tests/ci/test_workflow_shape.py`; report template `templates/report-implementation.md` + addendum; `COMMS.md` (from the last WAVE-START)

## 3. Task and acceptance criteria
1. **Generate `uv.lock`** at the repo root (`uv lock` — uv 0.13.12 is installed). Verify the lock's resolution is consistent with the current dev install (compare key pinned versions of the dev-extra packages against the running venv's installed versions for the top-level deps — record the comparison in the report; a deliberate divergence must be explained).
2. **Convert the gate-matrix installs in `.github/workflows/ci.yml`** to consume the lock, per the investigation's approved Option A mechanism (preserve the three shapes `""` / `"[dev]"` / `"[all]"` at ci.yml:99-121 and the shared install step at :365; preserve the repo's existing venv-without-pip/retry machinery or replace it coherently with the uv flow — follow the investigation's exact recommendation). Add the pinned-uv bootstrap the investigation specifies (setup-uv or equivalent, version-pinned).
3. **Keep pip-audit unchanged** — verify from the workflow text that the audit steps still run against a frozen env after your conversion; if they consume the install env, confirm the conversion feeds them the same way.
4. **Gate-tooling step (:373-397) stays pyproject-derived** (recorded exception — do not convert it).
5. **Structural test** (new file `tests/ci/test_ci_install_shape.py` OR folded into `test_workflow_shape.py` — your call, document it; house style): asserts (a) each gate-shape install step matches the lock-consuming form, (b) `uv lock --check` (or `--locked`) is present as a CI step, (c) the exceptions (deploy.yml/eval-integration.yml/Dockerfile installs) are NAMED in a comment block in ci.yml so the next reader sees the boundary. RED-before: the assertions must fail against the pre-conversion ci.yml — capture the RED verbatim (scratch copy of the old ci.yml in /tmp, run the test against it, or run the test before staging the ci.yml change).
6. **README install sentence** (one sentence in the prose setup section — NOT the generated status block): point the documented install story at the lockfile. Do not hand-edit the generated block.
7. **Verify the lock locally in a THROWAWAY venv**: create `/tmp/t202-venv` with uv, install from the lock (the investigation's mechanism), and smoke-check `import paa` plus a small fast scoped pytest subset with that venv — evidence the lock reproduces a working env. NEVER touch the main venv at /home/z/my-project/venvs/paa.
8. **Exceptions documented** in your report: deploy.yml, eval-integration.yml, Dockerfile installs stay pip-based (why + deferred-to).

Acceptance criteria (measurable):
1. `uv lock --check` (or `--locked`) exits 0 locally.
2. The structural test GREEN after, RED before (verbatim evidence).
3. `pytest tests/ci/test_workflow_shape.py -q` still green (you did not weaken it).
4. `git diff --stat` (your commits) shows exactly: new `uv.lock`, modified `.github/workflows/ci.yml`, modified `README.md` (one sentence), new/modified structural test file.
5. Throwaway-venv smoke evidence in the report (commands + results).
6. ruff + mypy clean on the test file.

## 4. Ownership
WRITE-SET: `uv.lock` (new), `.github/workflows/ci.yml`, `README.md` (one prose sentence), the structural test file you create/extend, your report `docs/agent-ops/archive/20261215-p0-safety-hygiene/reports/w2-impl/W2-IMPL-02-T-202.md` (mkdir -p as needed), `/tmp/t202-*` scratch, COMMS one-liners.
READ-ONLY: everything else. FORBIDDEN: `AGENTS.md`, `deploy.yml`, `eval-integration.yml`, `docs/Audit/**`, `.opencode/**`, the main venv, push/fetch.

## 5. Parallel siblings this wave
W2-IMPL-01 owns `AGENTS.md`, `docs/agent-ops/BOARD.md`, `docs/Audit/FINDINGS_REGISTER.md`, `docs/Audit/agent-23-docs-hygiene.md`, `.opencode/skills/paa-agent-ops/SKILL.md`, `tests/conventions/test_docs_references.py`. Zero overlap with you. You cannot see its uncommitted work.

## 6. Skip list and known traps
- Do NOT convert deploy.yml/eval-integration.yml/Dockerfile (named exceptions) — but DO name them in the ci.yml comment block per §3.5c.
- Do NOT edit the generated README status block (ORCH regenerates it).
- Do NOT let the lock drift from pyproject silently — `uv lock --check` in CI is the guard you are adding.
- If `uv lock` cannot resolve on this host (network, python version), report BLOCKED with the exact error — do not hand-edit a lockfile into existence.

## 7. Environment and tests
Scoped commands only; network allowed for uv resolution. python = `/home/z/my-project/venvs/paa/bin/python`; uv = `/usr/local/bin/uv` (0.13.12). No full suite; no container operations.

## 8. Deliverables
Report (ORCH-DIGEST first + deep-dive addendum) at the path above; commits: lockfile+ci.yml+test (one focused commit, or lockfile separate from ci.yml if cleaner) + README sentence (may join) with trailers `Task: T-202 / Agent: W2-IMPL-02 / Wave: 2 / Report: <path>`, explicit paths only; then your report as a docs-only commit listing the code SHA(s). NEVER push.
Final message ≤ 8 lines: STATUS | agent | task | report path | commit SHAs | blockers.
