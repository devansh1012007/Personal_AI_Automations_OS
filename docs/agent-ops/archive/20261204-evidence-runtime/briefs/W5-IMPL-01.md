# Brief — W5-IMPL-01 — T-013: the repository policy file (P1.2)

Repo: `/home/z/my-project/Personal_AI_Automations_OS` · Branch: `evrt/w5-repo-policy` (NEW — the orchestrator creates it from post-PR-#16 main; verify `git branch --show-current` before every commit; do NOT push) · Venv: `.venv/bin/python` · Campaign: `docs/agent-ops/archive/20261204-evidence-runtime/`

## 1. Mission (the why)

NEW_PRODUCT_SPEC.md P1.2 [294-307, verbatim constraints]: *"Introduce a small, schema-validated `.paa/policy.yaml` or equivalent only after policy semantics stabilize. It should declare: policy version; allowed harness identities/versions; required capture tier; approved signer trust roots; required tests and commands; file/path exclusions; approval requirements; maximum run/resource budgets; retention/export settings. The file cannot grant more authority than the local runtime or CI runner actually possesses. Unknown keys and unsupported capabilities must be refused, not ignored."*

The stabilization precondition is met: P0.4 landed in Wave 2 (PR #13 — profiles with real enforcement), and the operator has given the go-ahead ("don't stop until all 5 gates are done"; ledger Wave 5 row). You build the loader, the strict schema, and the honest refusal behavior. Failure looks like: a policy file that can GRANT anything, or that silently ignores a key it does not know.

## 2. Binding format decision (ORCH, per Wave 0R + ADR-0030)

**TOML via stdlib `tomllib`, NOT YAML.** The repo has no PyYAML dependency and ADR-0030 records the no-new-dependency decision; Python 3.12's stdlib `tomllib` is the read-side. The file name is `.paa/policy.toml` (the spec's "or equivalent" clause). No new dependencies of any kind.

## 3. Required reading (order)

1. `docs/agent-ops/archive/20261204-evidence-runtime/templates/STANDING-ORDERS.md`
2. `NEW_PRODUCT_SPEC.md:294-307` (P1.2 — every sentence is an acceptance criterion)
3. `docs/plans/2026-12-13-evidence-runtime-implementation.md` §E row T-013 + §L (Q11 default: TOML via tomllib)
4. The landed policy vocabulary you must align with (NOT modify): `src/paa/ledger/profiles.py` + the profile settings/enforcement from W2 (PR #13), `src/paa/core/types.py` PermissionMode, `src/paa/config.py`
5. The strict-schema house pattern: `src/paa/report/schema.py` (validator-subset, constant + golden, no jsonschema dep) and how T-013's own ADR lineage is recorded (check `docs/adr/` for the ADR-0030 wording)
6. `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0r-investigation/W0R-INV-policy.md` (the P1.2 investigation facts: no repo trust config exists today; trust is per-invocation `--trust`)
7. `docs/agent-ops/archive/20261204-evidence-runtime/templates/report-implementation.md`

## 4. Ownership

WRITE-SET:
- `src/paa/ledger/repo_policy.py` — NEW module: the loader, the strict schema (declared keys only, `extra=forbid` semantics by hand — unknown key → structured refusal naming the key), version gating (a `policy version` field with a supported-version constant; wrong/missing version → refusal), and the authority ceiling (every declared capability maps to something the runtime/CI actually possesses — a key demanding an unimplemented capability is REFUSED as unsupported, never ignored).
- `docs/adr/` — ONE new ADR (next number) recording: TOML/tomllib choice (supersedes the Q11 open question), the strict-refusal semantics, and the authority-ceiling rule.
- `docs/modules/` — a module doc for the loader ONLY if the docssite corpus requires it (check `src/paa/docsgraph.py` scope first; new docs enter the citation lock — only add citations that resolve).
- `tests/policy/` or `tests/ledger/` (whichever matches existing layout — check first) — NEW tests.
- `.paa/policy.toml` — do NOT commit a repo-enforcing policy file; instead add a DOCUMENTED EXAMPLE as a test fixture or a `docs/interfaces/` snippet (a committed `.paa/policy.toml` would change the repo's own runtime semantics — out of scope; record that choice in the ADR).
- Citation remaps + README status regen (`.venv/bin/python scripts/status.py --write`) if your src edits shift counts.

READ-ONLY: everything else. FORBIDDEN: `pyproject.toml` (no new deps), `src/paa/ledger/profiles.py` (align, don't edit), `src/paa/core/types.py`, `cli/**` (no CLI verb this task — the spec does not require one; if you conclude it does, STOP and report DEFERRED-DEPENDENCY instead of editing cli files), `.github/**`, `tests/ci/**`, `tests/review/**`.

## 5. Deliverables

1. `load_repo_policy(path)` (or the house-idiomatic equivalent) returning a validated, immutable policy object; structured refusals (typed error or the house pattern) for: missing file (named absence vs hard refusal — decide honestly: `paa` callers ask for it explicitly, so a missing file IS a refusal, but distinguish "no policy file" from "broken policy file"), unreadable, invalid TOML, wrong/missing version, unknown key (NAME the key), unimplemented capability (NAME it), value-type mismatches, path-traversal-shaped exclusion paths.
2. All nine P1.2 declaration groups schema'd (version, harness identities/versions, required capture tier, signer trust roots, required tests/commands, path exclusions, approvals, budgets, retention/export) — each mapped to the runtime fact that bounds it, and each REFUSED when it demands more authority than exists (quote the NPS sentence in the refusal docstring).
3. Tests (house style): golden load of a full example; every refusal class (unknown key, bad version, unsupported capability, traversal path, malformed TOML, type mismatch); the authority-ceiling case; a "no more authority" test proving the loader cannot elevate a capability the runtime lacks. Fail-before evidence for behavior tests.
4. The ADR + docs; scoped checks green (ruff on your files, `mypy src`, scoped pytest: your test dir + `tests/ledger` + `tests/conventions` if you added docs with citations).

## 6. Commit protocol + report

Trailers `Task: T-013` / `Agent: W5-IMPL-01` / `Wave: 5` / `Report: docs/agent-ops/archive/20261204-evidence-runtime/reports/w5-impl/W5-IMPL-01-T-013.md`; explicit-path adds only; code first, report as docs-only commit. Scoped checks only — NEVER the full suite, NEVER push. Start the report early; ORCH-DIGEST at top; long-run answers (Source/Load/Hostile/Operability/Reversal).

FINAL MESSAGE ≤ 8 lines: `STATUS | W5-IMPL-01 | T-013 | <report path> | <commit SHAs> | <blockers or none>`.
