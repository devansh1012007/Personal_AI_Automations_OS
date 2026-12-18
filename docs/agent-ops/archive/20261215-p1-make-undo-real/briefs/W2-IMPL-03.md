# Brief — W2-IMPL-03 (implementer) · wave 2 · run 20261215-p1-make-undo-real

## 1. Role and mission
Close Phase 1's honesty loop (T-107 = plan P-107 + acceptance-8): the structural guard that makes an unclassified mutating tool fail CI (boundary per the plan review's F-008: the DEFAULT set, with the custom-set caveat documented), and the README/docs coverage matrix that replaces general recoverability language with the truth. Failure looks like: a guard that passes while a mutating tool mints nothing (a false-green guard — the exact defect class the plan review flagged), or a matrix that overclaims.

## 2. Required reading (in this order)
1. `templates/STANDING-ORDERS.md` (binding) + `00-mission.md`
2. Build spec: `reports/w0-investigation/W0-INV-02-pipelines-rollback.md` P-107 block IN FULL (the mutating-tool universe, the classification-registry design, the fail-first shape, the docs targets) + the plan review's F-008 amendment in `docs/plans/2026-12-15-paa-next-phases.md` Appendix B
3. The LANDED state (read first): `src/paa/coder/permissions.py` (DEFAULT_MUTATING_TOOLS + MUTATING_RUNTIME_TOOLS + override sites), the Wave 1 effect producers (`src/paa/coder/fs_write_tools.py`, `journal.py`, `shell_tools.py`, `pipelines/effects_declare.py`), `reports/w1-improve/IMPR-01.md` (the disclosures + deferred list — the facade tool-loop gap is DEFERRED and must be classified honestly in the guard)
4. `docs/modules/effects.md` (the landed doc + W1-IMPR-01's disclosure) and `README.md`'s prose sections (never the generated status block)
5. Report template; `COMMS.md` (from the last WAVE-START)

## 3. Task and acceptance criteria
1. **The classification registry** (per the investigation's recommendation): a declarative map (module-level in effects/ or coder/ — your call with evidence) naming every built-in tool whose name matches a mutating glob → its classification: `effect-producing` (which producer attaches it) | `irreversible` (which reason) | `deferred` (the facade tool-loop door — the honest, tracked gap with the follow-up pointer). The registry is the single source the guard reads.
2. **The guard test** `tests/conventions/test_tool_effect_guard.py` (new, house style of the conventions locks): enumerate the built-in tool registry; for every name matching a mutating glob assert the classification registry covers it; fail with a named reason when a new mutating tool lacks a classification. FAIL-FIRST: add a deliberately unclassified mutating tool to the enumeration in a /tmp mutant, run the guard, capture RED, restore. The custom-set caveat (F-008): the guard asserts the DEFAULT set; the caveat is documented in the guard's docstring + the matrix.
3. **The coverage matrix** in `docs/modules/effects.md` (+ a short README prose pointer — never the generated block): what is reversible (coder file tools write/edit/delete via the direct loop; pipeline child-declared created files; coarse shell drift via `paa rollback --coarse`), what is reported-not-fixed (irreversible effects, modified-declares in v1, the facade tool-loop door — DEFERRED, tracked), what the two-layer truth is (the door vs the manifest layer). Every claim verified against the landed code — the reviewers will check each row.
4. Fail-first + verification: guard RED on the /tmp mutant → GREEN; `pytest tests/conventions -q` green (all locks); ruff/mypy clean; docs-lock green after your README/docs edits (re-anchor your shifts).

Acceptance: the deliberately-added unclassified mutating tool fails CI (demonstrated via the /tmp mutant evidence); the matrix's every row cites the code that proves it.

## 4. Ownership
WRITE-SET: `tests/conventions/test_tool_effect_guard.py` (new), the classification registry module (NEW file — your call where, per the investigation; if it must live in an existing file outside your write-set, post NEED instead), `README.md` (prose only — NEVER the generated block), `docs/modules/effects.md`, your report `docs/agent-ops/archive/20261215-p1-make-undo-real/reports/w2-impl/W2-IMPL-03-T-107.md` (mkdir -p), COMMS one-liners. READ-ONLY: everything else. push/fetch forbidden.

## 5. Parallel siblings
W2-IMPL-01 (coder shell/loop), W2-IMPL-02 (cli + effects/files + config). Zero overlap. §18 retry-once applies.

## 6. Traps
- The guard must NOT fail on the deferred facade door (it is classified `deferred` — honesty, not suppression; the matrix and the ledger's deferred list carry it).
- Do not hand-edit README's generated status block (ORCH regenerates).
- The registry must cover the OVERRIDE sites too (`MUTATING_RUNTIME_TOOLS`) — the investigation enumerated them; verify at HEAD.
Final message ≤ 8 lines: STATUS | agent | task | report path | commit SHAs | blockers.
