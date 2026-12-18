<!-- ORCH-DIGEST:START -->
agent: W2-IMPR-02 | scope: wave2/test-hardening — T-005+T-006 P1 missing-edge list (4 sketches) + coverage re-check of 69859eb's four mint doors | verdict: DONE — 4/4 P1 items landed (A, B, C, D); D contained a CODE hole (read_only `find -delete` approved) fixed refusal-first with fail-before; E: 4/4 doors covered, fail-before re-proven independently
tests_added: 16 pytest cases (4 test functions: 1 + 1 + 7 + 7 params) | fail_before_proven: 3 (A mutation probe, D TDD hole, E door re-proof ×3 doors)
dispositions: A FIX landed b8d8cf0 | B FIX landed 6893bb2 | C FIX landed 203cb87 | D FIX (code+tests) landed 0bec90b | E VERIFIED, nothing to add
confidence: high — every unit green ×2 byte-identical, mutation probes quote one-row flips, no full-suite runs
<!-- ORCH-DIGEST:END -->

# Test-hardening pass — W2-IMPR-02

## 0. Brief and method

- Standing orders read in full; COMMS.md read at start (from the wave-2 WAVE-START at 14:12:36Z through the 19:24:00Z W2-REV-01 DONE) and again before committing. Branch verified before every commit: `git branch --show-current` → `evrt/w2-authority-harness` (never switched, nothing pushed).
- Work order: W2-TREV-01 §6 P1 list (4 ready-to-write sketches) + item E (coverage check of `69859eb`'s four sibling facade mints). Fix commits under coverage read first: `69859eb` (profile ceiling at four mints), `161848b` (read_only `&>` vector), `fb88235` (PolicyProfile enum to core).
- All units scoped: touched test files twice with `-p no:cacheprovider`, `ruff check src tests`, `mypy src` after every unit. Never the full suite. The repo venv `.venv/bin/python` throughout.
- Fail-before technique: mutations are applied in a **detached temp worktree** (`git worktree add --detach /tmp/w2impr02-* <SHA>`, removed after each probe — `git worktree list` verified clean each time), and the main tree's test files run against the mutated src via `PYTHONPATH=/tmp/w2impr02-*/src`. Precedent: W2-IMPL-02's "/tmp-worktree fail-before proof" (COMMS 17:29:51Z). `PYTHONPATH` precedence verified before first use (it precedes the editable-install `.pth` path in `sys.path`). The shared working tree was never left in a mutated state.

## 1. Unit A — P1-1 MCP profile-vs-mode disambiguation row (commit `b8d8cf0`)

**Disposition: FIX as ordered.** The review's M3: `TestTheCeilingRefusal` sets LOCKDOWN **and** ci_verify_only, so a mutation keying `_policy_ceiling` on the *mode* survives it — the existing refusal conflates the profile with the mode it implies.

- Added `TestTheModeProfileDisambiguation::test_ask_mode_with_ci_verify_only_profile_still_refuses` to `tests/mcp_server/test_policy_profile_refusal.py`, following the sketch exactly: `mcp(permission_mode=PermissionMode.ASK, policy_profile=PolicyProfile.CI_VERIFY_ONLY)` → initialize → `memory_remember` → `assert error_code(response) == PERMISSION_DENIED`. The docstring names the pairing half of the discrimination: LOCKDOWN-*without*-profile keeps its read ceiling, already pinned by `test_tools.py::test_lockdown_refuses_writes_and_model_calls` and `test_protocol.py::test_denial_never_executes_the_tool` (cited in the docstring per the sketch).
- Fail-before (mutation probe) [RAN pytest tests/mcp_server/test_policy_profile_refusal.py with `PYTHONPATH=/tmp/w2impr02-mut/src`, worktree of HEAD@b8d8cf0⁻ with the profile arm of `_policy_ceiling` deleted (mode-keyed only)]: the new row **FAILED** — `AssertionError: expected an error object, got {... 'outcome': 'ignored' ...}` — i.e. under the mutation, a mode-keyed mutation lets `memory_remember` SUCCEED under ASK+ci_verify_only, exactly the survivor M3 named. The three pre-existing rows still passed under the same mutation (vacuously, incl. the LOCKDOWN+ci row). Untouched tree: `4 passed` ×2. The test discriminates; the conflation is dead.
- Scoped: file ×2 green, ruff clean, mypy src clean (257 files).

## 2. Unit B — P1-2 profile-digest payload goldens (commit `6893bb2`)

**Disposition: FIX as ordered.** The review's M4: digest tests are self-consistent by construction and pinned only 4 of 8 payload keys, so a payload field dropped from `profile_payload` drifts every stored `profile_digest` between builds without failing anything.

- Added `TestTheProfileDigest.EXPECTED_PAYLOADS` + `test_payload_golden_is_complete` to `tests/ledger/test_profiles.py`: one byte-complete row per profile (v, profile, permission_mode, grants, recorder_mode, allow_network, allow_agent_exec, sensitive_permissions), plus a `set(...) == set(PolicyProfile)` totality guard. Rows captured from the shipped implementation via a read-only probe run, then hand-checked field by field against `PROFILE_SPECS` and `_MODE_GRANTS` (e.g. READ_ONLY = `{SANDBOX_RUN, SECRET_READ}` → `["PERM_SANDBOX_RUN", "PERM_SECRET_READ"]`; ask_on_sensitive's sensitive list = Q4's four). The sketch's READ_ONLY row matches the captured payload exactly. `ClassVar` annotation per RUF012.
- Fail-before (mutation probes, worktrees of HEAD@6893bb2⁻, one payload key dropped at a time):
  - `recorder_mode` dropped → `test_payload_golden_is_complete` FAILED (KeyError row; the pre-existing `test_ci_verify_only_payload_names_the_absent_harness` also KeyError'd for one profile).
  - `allow_network` dropped → **exactly ONE failure in the whole file: the new golden** [RAN pytest tests/ledger/test_profiles.py → `1 failed, 20 passed`]. That is M4's survivor verbatim — previously invisible, now the deliberate-edit tripwire. (`v` dropped → golden + the v-pinning row both fail, quoted for completeness.)
- Hypothesis replay totality stayed green [RAN pytest tests/ledger/test_replay.py → `21 passed`]. Scoped: test_profiles.py `21 passed` ×2, ruff clean, mypy src clean.
- Closes R-W2T-002 and M4 per the sketch.

## 3. Unit C — P1-3 comparator boundary params (commit `203cb87`)

**Disposition: FIX as ordered.** The review's M5: the param set exercised `>=` and `<` satisfyingly but hit `<=`/`>`/`==` only through an unsatisfiable conjunction (`<=1.0.0,>2.0.0` — both arms negative), so an off-by-one comparator swap shipped green.

- Added `TestTheVersionRange::test_comparator_boundaries_are_exact` to `tests/evals/test_claude_code_adapter.py`: the sketch's seven rows verbatim (`<=` both sides, `>` both sides, `==` both sides, `>=` boundary).
- Fail-before (mutation probes, worktrees of HEAD@203cb87⁻, one `_cmp` arm mutated at a time) [RAN pytest ...::test_comparator_boundaries_are_exact]:
  - `<=` → `<`: FAILED `[1.0.0-<=1.0.0-True]` — `1 failed, 6 passed`.
  - `>` → `>=`: FAILED `[1.0.0->1.0.0-False]` — `1 failed, 6 passed`.
  - `==` → `>=`: FAILED `[1.2.4-==1.2.3-False]` — `1 failed, 6 passed`.
  Each mutation flips exactly one row and no pre-existing row ever flips — the sketch's promised failure mode, quoted.
- Scoped: whole adapter file `48 passed` ×2 (its launcher tests are the ~37s tail), ruff clean, mypy src clean. Closes M5.

## 4. Unit D — P1-4 READ_ONLY pattern vectors + the `find -delete` CODE hole (commit `0bec90b`)

**Disposition: FIX — and the deviation the brief anticipated: the CODE had the hole, so this unit is code+test, refusal-first, fail-before proven.**

Two verified facts about the fix commits before writing anything:
- `161848b`'s `&>` vector **landed with the fix** [VERIFIED tests/agents/test_policy.py `test_read_only_blocks_redirection_but_not_fd_dup`: `["echo", "x", "&>", "/tmp/evil"]` and `["cmd", "&>log.txt"]` rows plus the fd-dup allowed rows].
- The `find -delete` hole **was still open in CODE**: `_READ_ONLY_MUTATION_PATTERNS` had ten rows, none matching `find . -delete` (no rm, no redirect, no declared permission), so it was STATUS_APPROVED under read_only.

Changes (one commit, pattern + vector together per the sketch's "refusal-first says add it"):
1. **Code** (`src/paa/agents/policy.py`): added `(r"\bfind\b.*\s-delete\b", "file removal via find")` beside the rm row, with a comment stating why read forms (`-name`, `-print`) stay allowed and `-exec rm` already trips the rm row. Class-attribute placement preserved (PINNED_ANCHORS pins `policy.py:242/243` to `async def handle(` — insertion is below it; the pin holds, conventions lock green).
2. **Tests** (`tests/agents/test_policy.py`): `TestReadOnlyProfileTeeth::test_read_only_refuses_the_pattern_table_row`, one parametrized row per pattern row, reusing `_profile_ctx(PermissionMode.READ_ONLY, PolicyProfile.READ_ONLY)`, asserting `STATUS_BLOCKED` + the row's **exact label** — the sketch's six rows (tee, sed -i, mkdir, mv, npm install, apt-get install) plus the find row. All 11 rows now carry a vector and the table's "every pattern carries a test vector" comment is true (closes R-W2T-004).
- **Fail-before, TDD order**: the test was committed to the working tree and run BEFORE the code row landed [RAN pytest ...::test_read_only_refuses_the_pattern_table_row → `FAILED [command6-file removal via find]` — `assert STATUS_BLOCKED == STATUS_APPROVED` (the diff shows `- STATUS_BLOCKED / + STATUS_APPROVED`), `1 failed, 6 passed`]. After the row landed: `12 passed`.
- **Live probe** [RAN PolicyRiskAgent under READ_ONLY]: `find . -delete` → `STATUS_BLOCKED | mutating operation under READ_ONLY: file removal via find`; `find src -name '*.py' -print` → `STATUS_APPROVED` (read forms unaffected); `find . -exec rm {} ;` → `STATUS_BLOCKED | ... file removal` (rm row, unchanged). The regex's `\s-delete\b` shape also keeps `-nodelete`-style tokens from matching (the `-` must be immediately followed by `delete`).
- **Citation remap** (required by the insertion, same-commit per c55e1e1 precedent): `docs/adr/0056-policy-profiles-over-mode-taxonomy.md` — `policy.py:375` → `:388` (the def `_check_read_only` line the sentence names; the number had ALREADY drifted six lines under 161848b's +6 insertion before my change — corrected in the same sentence, documented here as the only non-mechanical remap) and `policy.py:561` → `:574` (the `ask_on_sensitive` branch `_needs_gate` actually gates at); the sentence text also gains `find -delete` in its pattern list. Conventions citation lock: `tests/conventions/test_docs_references.py 11 passed`.
- Scoped: tests/agents/test_policy.py `89 passed, 1 xfailed` ×2, ruff clean, mypy src clean (257 files). Closes M7 and R-W2T-004.

## 5. Unit E — coverage check of 69859eb's four mint doors

**Disposition: VERIFIED — every wired door already has a refusal test; nothing needed adding (4/4 exist).** The four mints wired in `69859eb` are chat (`loop.py` ChatTurnFacade), coder (`pipeline.py` CoderLoopFacade), improve (`pipeline.py` ImproveFacade), observe (`pipeline.py` ObserveFacade); the builtin mint was wired earlier by W2-IMPL-01 and the MCP arm before that.

Per door (state: **test exists** in all four, all `TestTheProfileCeiling`, untouched since `69859eb` — `git diff 69859eb..HEAD -- <files>` empty):
- **coder** — `tests/coder/test_pipeline_facade_policy.py::test_ci_verify_only_mints_the_facade_empty` (`require(Capability.THINK)` → `CapabilityNotGrantedError`, wire −32006) + tighten-only row. **Exists.**
- **chat** — `tests/chat/test_loop.py::test_ci_verify_only_mints_empty_and_stamps_the_context` (empty mint + `agent_ctx.policy_profile is CI_VERIFY_ONLY`) + tighten-only row. **Exists.**
- **improve** — `tests/improve/test_cycle.py::test_ci_verify_only_mints_the_facade_empty` (`require(Capability.COMMIT)` refused) + tighten-only row. **Exists.**
- **observe** — `tests/observe/test_pipeline.py::test_ci_verify_only_keeps_the_observe_door_closed` (empty-ask pin: `list(facade._grants) == []` + THINK refused). **Exists** — passes pre-wiring by design (the observe ask is already the empty set); it holds the door closed and names the profile leg as one of its locks, guarding a future `OBSERVE_CAPABILITIES` widening.

**Fail-before independently re-proven** (the review could not): the current door test files were run against a temp worktree of `161848b` (the commit immediately before the wiring landed) via `PYTHONPATH` [RAN pytest the four TestTheProfileCeiling nodes]:
- `FAILED tests/coder/...::test_ci_verify_only_mints_the_facade_empty` — `DID NOT RAISE CapabilityNotGrantedError`
- `FAILED tests/chat/...::test_ci_verify_only_mints_empty_and_stamps_the_context` — `DID NOT RAISE`
- `FAILED tests/improve/...::test_ci_verify_only_mints_the_facade_empty` — `DID NOT RAISE` (tests/improve/test_cycle.py:448)
- observe's pin **passed** pre-wiring — by design, exactly as `69859eb`'s commit message claims.
After-side on the live tree: `7 passed` ×2. So the revert-reversal answer: reverting the wiring flips three of the four doors red on the next scoped run, and the fourth is a design pin that holds the empty ask shut.

`fb88235`'s coverage (fresh-interpreter import-cycle lock) re-verified green on the current tree [RAN pytest tests/conventions/test_import_conventions.py → `22 passed`].

## 6. Long-run questions (standing order 8)

- **Source**: the goldens and ceiling rows are import-time constants; nothing load-bearing added at runtime except the one regex row (deterministic, no I/O).
- **Hostile input**: find-row regex checked against `-nodelete`/`xfind` shapes; the comparator rows pin `==` mis-arms; MCP row proves profile-keying under a non-LOCKDOWN mode.
- **Reversal**: A — kill the profile arm → the new MCP row goes red; B — drop any payload key → the golden goes red (only guard for allow_network/allow_agent_exec); C — swap any comparator arm → exactly one param row red; D — revert the find row → `[command6-...]` red; E — revert `69859eb` → three door tests red, observe pin stays (by design).
- **Operability**: all additions are tests + one table row; rollback = revert the four commits; no migration, no data.

## 7. Out-of-scope findings (not touched, for ORCH)

- **F1 (MINOR, docs)**: ADR-0056's `policy.py:375` citation had drifted six lines before my unit D (`161848b`'s insertion was never remapped into the ADR; the citation lock only checks within-file/non-blank, so it passed silently). Corrected to `:388` inside my required remap. Suggest the lock grow content pins for ADR-0056's policy.py citations.
- **F2 (info)**: `tests/evals/harnesses.py:264-269` duplicate-allowlist-name branch and the P2 list (admission idempotency, `profile set` writes-nothing, undeclared-sensitive pin, non-UTF-8 banner, Hypothesis T-005-key extension) remain open per the review — P2/P3 were outside this brief.

## 8. Commands run and results (verbatim summary)

Every unit: `<touched test file(s)> -p no:cacheprovider` ×2 (all green, byte-identical tallies quoted above), `ruff check src tests` → "All checks passed!", `mypy src` → "Success: no issues found in 257 source files". Mutation/fail-before probes: worktrees `/tmp/w2impr02-mut{,2,3,4,c}`, `/tmp/w2impr02-fb` — all `git worktree remove --force`d; `git worktree list` clean after each. Commits: `git add -- <explicit paths>` + `git commit -- <paths>`, branch re-verified before each; no `-A/-u`, no amend, no push. Code commits `b8d8cf0`, `6893bb2`, `203cb87`, `0bec90b`; this report is the docs-only commit listing them.
