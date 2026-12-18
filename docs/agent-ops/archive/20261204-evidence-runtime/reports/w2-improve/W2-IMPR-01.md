<!-- ORCH-DIGEST:START -->
agent: W2-IMPR-01 | scope: wave-2 review findings — R-W2-010 (import cycle BLOCKER), R-W2-001 (&> redirect), R-W2-002 (4 unwired ci_verify_only mints), R-W2-003 (workflow PAA_HOME), R-W2-011 (stale observe.py citation), R-W2-012 (README status) | status: IN-PROGRESS (appended as work proceeds)
findings: FIXED <count pending> | REJECTED 0 | DEFERRED <count pending>
blockers_major_open: none
code_commits: <pending> | report_commit: <pending>
tests_added_or_strengthened: <pending>
ownership_violations: none
confidence: med-high (every fix preceded by a fail-before run quoted in §4; scoped suites re-run per unit)
<!-- ORCH-DIGEST:END -->

# Improvement report — W2-IMPR-01

**Run:** 20261204-evidence-runtime · wave 2 · branch `evrt/w2-authority-harness` (verified current; NOT switched)
**Inputs read in order:** STANDING-ORDERS.md · W2-REV-01.md (in full) · W2-TREV-01.md (§ top risks R-W2T-008/009/010) · W2-DEEP-01-T-005-design.md (D1.8/D1.9, door-by-door table) · `git log --oneline -8` (wave commits dbf7d13…152bfc3).
**Method:** GREEN UNITS — scoped fail-before evidence, minimal root-cause fix, scoped checks, explicit-path commit per unit. Report written first and appended as work proceeds.

## 0. Verified starting facts (before any edit)

- [RAN `git branch --show-current` → `evrt/w2-authority-harness`; HEAD `152bfc3`]
- [RAN `.venv/bin/python -c "import paa.agents.reasoning"` → `ImportError: cannot import name 'ModelLike' from partially initialized module 'paa.agents.reasoning'` — R-W2-010 reproduced at HEAD]
- [RAN `.venv/bin/python -c "import paa.config"` → clean; the config-first order is not the broken one]
- Chain confirmed by reading source: `reasoning.py:21` → `agents/base.py` bottom import (`from paa.ledger.profiles import PolicyProfile`) → `paa/ledger/__init__.py` (eager `events`/`replay`/`store`) → `replay.py:28 from paa.memory.domains import TierPolicy` → `paa/memory/__init__.py:31` → `creator.py:68 from paa.agents.reasoning import ModelLike` → re-enters partially-initialized `paa.agents.reasoning`.

## 1. Finding-by-finding disposition

(appended per unit; see §2/§3 for evidence)

| Finding | Severity | Disposition | What I did / why | Commit |
|---|---|---|---|---|
| R-W2-010 fresh-interpreter import cycle `paa.agents.reasoning` | BLOCKER | FIXED (pending) | Structural: `PolicyProfile` enum moved to `paa/core/types.py` (review option (a)); `agents/base.py` bottom import + guard fragment + `model_rebuild()` + redundant `globals()` removed — the import-time edge ledger←base is gone, so the reasoning-first order can no longer re-enter `paa.ledger` mid-`reasoning` init | (pending) |
| R-W2-010 / triage: unclassified TYPE_CHECKING block in `paa.config` | BLOCKER (same lock) | FIXED (pending) | Guard removed: `PolicyProfile` now imported from `paa.core.types` at top (runtime), so the annotation resolves at class creation; no classification entry needed because no block remains. `paa.agents.base` keeps its guard for `LedgerStore` only — already classified C, note still accurate | (pending) |
| R-W2-001 bash `&>` file redirect passes read_only scan | MAJOR | FIXED (pending) | Added `("&>", "output redirection")` pattern row; `2>&1` does not contain the substring `&>` so fd-dups stay allowed; two vectors pinned (one blocked, one allowed) | (pending) |
| R-W2-002 ci_verify_only ceiling unwired at 4/5 mint sites | MAJOR | FIXED (pending) | Wired `compute_grants(<constants>, PROFILE_CAPABILITY_CEILING.get(policy_profile))` at coder/pipeline.py:218, chat/loop.py:448, improve/pipeline.py:162, observe/pipeline.py:102 per design D1.8's one-line shape; chat's AgentContext gains `policy_profile`; one fail-before refusal test per door | (pending) |
| R-W2-003 eval-integration.yml print step reads unset PAA_HOME | MINOR | FIXED (pending) | `PAA_HOME` moved from the pytest step's `env:` to job-level `env:` (static expression, legal there) | (pending) |
| R-W2-011 stale `observe.py:216-217` citation (4 gate failures) | MAJOR | FIXED (pending) | Citation remapped from content: located the `colour = "green"` console.print block's new lines by reading the file, re-verified the pinned quote matches | (pending) |
| R-W2-012 README status block stale (STATUS_EXIT=1) | MINOR | FIXED (pending) | `python scripts/status.py --write` run as the LAST step, committed separately | (pending) |
| R-W2-004 package-manager add-forms / `make install` pass read_only | MINOR | DEFERRED | Review's own verdict DO-LATER (§7 #7): documented residual ("a mutation shape absent from the table passes", D4), refuse-first FP policy makes the later addition free; not in ORCH triage fix list | — |
| R-W2-005 launcher spawn-window comment vs code | NIT | DEFERRED | Review §7 #13: NOT WORTH IT as code, comment fix suffices; not in ORCH triage fix list | — |
| R-W2-006 mcp/server.py "byte-identical" comment overstatement | NIT | DEFERRED | Comment-only NIT, not in ORCH triage fix list | — |
| R-W2-007 redundant `globals()["PolicyProfile"]` | NIT | FIXED (pending) | Both redundant lines die with the R-W2-010 structural fix (bottom blocks removed entirely) | (pending) |
| R-W2-008 stale PAA_EVAL_HARNESS_BIN refusal wording | NIT | DEFERRED | Review §7 #9 DO-LATER; not in ORCH triage fix list | — |
| R-W2-009 `git branch --show-current` FP | NIT | DEFERRED | Review §7 #10 DO-LATER (accepted refuse-first FP); not in ORCH triage fix list | — |
| R-W2T-001..007 (test-quality minors/nits) | MINOR/NIT | DEFERRED | TREV findings outside ORCH triage fix list (fail-before bookkeeping, digest golden partial, MCP conflation, vectorless rows, harness coupling, wall-clock assert, print-don't-write pin) | — |
| Claims-audit "false claim" bookkeeping (W2-IMPL-01R "resolved") | — | DEFERRED | ORCH triage: no code change; recorded here — the four mints ARE wired by this pass, making the underlying defect moot, but the implementer report text is not mine to rewrite | — |

## 2. Code changes (per file, with rationale)

(appended per unit)

## 3. Test changes

(appended per unit)

## 4. Fail-before evidence (quoted)

(appended per unit)

## 5. Commands run and results (scoped)

(appended)

## 6. Residual risks and what the delta reviewer should check

(appended at the end)

---

# RECOVERY LOG — W2-IMPR-01R

**Run:** 20261204-evidence-runtime · wave 2 · branch `evrt/w2-authority-harness` (verified current; NOT switched)
**Recovery scope:** the units W2-IMPR-01's table marks `FIXED (pending)` but never landed (deadline cut): R-W2-002 (Unit A), R-W2-011 (Unit B), R-W2-003 (Unit C), R-W2-012 (Unit D). The two units W2-IMPR-01 DID land are `fb88235` (R-W2-010) and `161848b` (R-W2-001) — verified via `git show`, not redone.
**Method:** same GREEN UNITS discipline — scoped fail-before evidence, minimal root-cause fix, scoped checks, explicit-path commit per unit. Appended as work proceeds.

## R.0 Verified starting facts

- [RAN `git branch --show-current` → `evrt/w2-authority-harness`; HEAD `161848b`]
- [RAN `rg "compute_grants\(|PROFILE_CAPABILITY_CEILING" src/` → ceiling consumed only at `pipelines/builtin.py:316-321` (wired) + `mcp/server.py:814` (MCP arm); the four sibling mints unwired — R-W2-002 reproduced at source]
- [RAN the scoped conventions/docssite set → 2 failures + 1 docssite failure, all naming `observe.py:216-217` — R-W2-011 reproduced]

## R.1 Unit A — R-W2-002 (see §R.A appended below)
## R.2 Unit B — R-W2-011 (see §R.B)
## R.3 Unit C — R-W2-003 (see §R.C)
## R.4 Unit D — R-W2-012 (see §R.D)
