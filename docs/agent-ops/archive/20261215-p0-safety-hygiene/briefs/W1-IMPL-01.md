# Brief — W1-IMPL-01 (implementer) · wave 1 · run 20261215-p0-safety-hygiene

## 1. Role and mission
Close the F-17-07 gap: give `paa record run --env` the reserved-child-env refusal `observe` already has (byte-identical user-facing behavior), AND land the blessed defense-in-depth belt inside `RecorderCore.record`. Why it matters: today a reserved key like `PATH=/tmp/attacker` passed to `record run --env` exits 0 and OVERRIDES the sandbox-built PATH/HOME (`build_child_env` caller-wins merge at `src/paa/sandbox/base.py:756`) — a containment downgrade, not just a missing nicety. Failure looks like: a refusal that diverges from observe's wording, a belt that breaks legitimate credential-passthrough callers, or tests that pass without the fix.

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261215-p0-safety-hygiene/templates/STANDING-ORDERS.md` (binding; commit protocol §12/§15)
2. `AGENTS.md` — skim the operator rules (conventions, gate, no-band-aid doctrine)
3. `docs/agent-ops/archive/20261215-p0-safety-hygiene/00-mission.md`
4. Plan item (verbatim): "P0-5 F-17-07. Add the reserved-child-env refusal to `paa record run --env` that `observe` already has. Add the parity test." (`docs/plans/2026-12-15-paa-next-phases.md` §2)
5. Investigation: `docs/agent-ops/archive/20261215-p0-safety-hygiene/reports/w0-investigation/W0-INV-01-hygiene-code.md` — section P-005 IN FULL (it contains the exact code paths, the canonical set location, the option analysis, the hostile-shape list, and the test design you must follow)
6. The model to mirror: `src/paa/cli/observe.py:160-180` (refusal logic + wording); the template test: `tests/observe/test_cli.py:113-137` (`test_reserved_child_env_keys_are_refused` + malformed case)
7. The canonical set: `src/paa/sandbox/base.py:665-701` (`RESERVED_CHILD_ENV`, 19 names, docstring: "so a fourth divergent env door cannot grow its own idea of 'reserved'")
8. Your write-set files: `src/paa/cli/record.py` (parse loop :149-155, flow into `RecorderCore.record`), `src/paa/recorder/core.py` (merge at :291-298), `tests/recorder/test_cli.py` (:237-242 malformed-env test is your neighbor)
9. Report template: `templates/report-implementation.md`; `COMMS.md` (from the last WAVE-START)

## 3. Task and acceptance criteria
Task T-101 (plan P-005). APPROVED DESIGN (orchestrator decision, plan Appendix B): **Option A + Option B**.
- **Option A (CLI door):** in `record.py`'s parse loop, after `partition("=")`, mirror observe EXACTLY: empty key → the same malformed-KEY=VAL refusal; `key.upper() in RESERVED_CHILD_ENV` → the observe refusal wording (`--env refuses reserved child key {key!r}` — same message shape, `typer.Exit(2)`), importing `RESERVED_CHILD_ENV` from `paa.sandbox.base`. Case-insensitivity via `.upper()` exactly as observe does — no stricter, no looser (a whitespace-padded key like `" PATH=…"` passes through exactly as it does in observe — that is the parity contract; document the choice in the report).
- **Option B (belt):** in `RecorderCore.record`, before the merge at `core.py:291` (`env.update(dict(child_env) ...)`), refuse case-insensitively when `child_env` contains any reserved name — raise the error type core.py already uses for operator errors (match its existing conventions; a specific, named error, never a bare Exception), message naming the offending key(s), never the value. The CLI guard stays (operator-facing shape); the belt covers programmatic callers.
- **Parity test (fail-first):** in `tests/recorder/test_cli.py`, next to `test_a_bad_env_spec_is_refused`: `test_reserved_child_env_keys_are_refused`, parametrized with the SAME five assignments as `tests/observe/test_cli.py:120-129` plus `TMP=/tmp/attacker` and `DYLD_INSERT_LIBRARIES=/tmp/evil.so`; asserts exit code 2 and "reserved child key" in output. Derive the reserved-name cases from the imported `RESERVED_CHILD_ENV` where practical so a set change trips both doors' tests. PROVE fail-first: run the test before implementing and record the RED output verbatim in the report.
- **Belt test:** a focused test that a programmatic `RecorderCore.record(... child_env={"PATH": "…"})` raises the named error (follow existing core tests' fixture patterns).

Acceptance criteria (measurable):
1. Parity test RED before the fix, GREEN after (verbatim evidence in report).
2. `pytest tests/recorder/test_cli.py -q` fully green after; `test_a_bad_env_spec_is_refused` unchanged and green.
3. `pytest tests/observe/test_cli.py -q` still green (observe untouched).
4. `pytest tests/evals/test_claude_code_adapter.py -q` still green (the third door unaffected).
5. `/home/z/my-project/venvs/paa/bin/python -m ruff check src/paa/cli/record.py src/paa/recorder/core.py tests/recorder/test_cli.py` → clean; `-m mypy src/paa/cli/record.py src/paa/recorder/core.py` (or `mypy src` if scoped mypy is not supported — it is) → clean.
6. Refusal messages print the key name, never the value.

## 4. Ownership
WRITE-SET: `src/paa/cli/record.py`, `src/paa/recorder/core.py`, `tests/recorder/test_cli.py`, your report file `docs/agent-ops/archive/20261215-p0-safety-hygiene/reports/w1-impl/W1-IMPL-01-T-101.md` (mkdir -p as needed), COMMS one-liners.
READ-ONLY: everything else. FORBIDDEN: `src/paa/cli/observe.py` (citation pin at `docs/modules/repository-map.md:127` — do NOT touch, even to "tidy"), `src/paa/sandbox/base.py`, any other CLI surface, push/fetch.
Need something outside? Don't edit; post NEED in COMMS; finish the safe part; report DEFERRED-DEPENDENCY.

## 5. Parallel siblings this wave
| Agent | Task | Owns |
|---|---|---|
| W1-IMPL-02 | T-102 | `.gitignore`, `.coverage` untrack, `eval-integration.yml`, `scripts/test-env.sh`, 3 new test files |
| W1-IMPL-03 | T-103 | the three doc-truth files |
You cannot see their uncommitted work; none of their files overlap yours. Do not run the full suite (they share the tree).

## 6. Skip list and known traps
- Do NOT insert code above `src/paa/recorder/core.py:164`'s documented lines unless unavoidable; if your core.py edit shifts lines, run the scoped conventions tests (below) before committing.
- Do not widen or reorder `RESERVED_CHILD_ENV` itself (base.py is read-only for you).
- The belt must NOT silently drop reserved keys (fail-loud doctrine) and must not break `observe`'s facade or the eval-adapter door — those pass through `build_child_env`, not through `RecorderCore.record`; your change is below the CLI door only.
- Trap from investigation: Option C (a `build_child_env` choke-point change) is explicitly DEFERRED to a later DEEP task — do not implement it, however tidy it looks; it changes behavior for every sandbox consumer.
- Pre-existing baseline failures: none expected in your scoped suites (board-recorded baseline is green).

## 7. Environment and tests
Scoped commands only (single test files/names, ruff/mypy on your files). python = `/home/z/my-project/venvs/paa/bin/python`. Do NOT run the full suite; do not start servers; kill anything you start.

## 8. Deliverables
Report: `docs/agent-ops/archive/20261215-p0-safety-hygiene/reports/w1-impl/W1-IMPL-01-T-101.md` (start early; ORCH-DIGEST first; fail-first RED evidence verbatim).
Commits: code first (`git add -- <explicit paths>`; `git commit -m "fix(cli): refuse reserved child-env keys at the record door + RecorderCore belt" -m "<root cause 2-3 lines>" -m "Task: T-101
Agent: W1-IMPL-01
Wave: 1
Report: docs/agent-ops/archive/20261215-p0-safety-hygiene/reports/w1-impl/W1-IMPL-01-T-101.md" -- <paths>`), then your report as a separate docs-only commit listing the code SHA(s). NEVER push.
Final message (≤ 8 lines): STATUS | agent | task | report path | commit SHAs | blockers.
