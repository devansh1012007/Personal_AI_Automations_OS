# Brief — W0-INV-02 (investigator) · wave 0 · run 20261215-p1-make-undo-real

## 1. Role and mission
Read-only investigation of the pipelines/rollback/UX domain: the completion door that must accept child-declared effects, the rollback CLI that must grow a dry-run default and `--coarse`, the capture-limit/locking/binary semantics, and the structural guard that makes an unclassified mutating tool fail CI. What failure looks like: a door that accepts effects it never validates (jail escape via a pipeline-declared path), a UX change that breaks existing rollback scripting, a guard that only covers built-ins silently (F-008), or docs that keep overstating recoverability.

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261215-p1-make-undo-real/templates/STANDING-ORDERS.md` (binding)
2. `.opencode/skills/paa-pipeline-change/SKILL.md` (binding: protocol frozen at `paa-pipeline/1` additive-only; journal-before-side-effect D-6 check; docs/modules/pipelines.md updates)
3. `.opencode/skills/paa-ledger-event/SKILL.md` (the door's effects ride TOOL_CALL_* payloads; ledger-before-side-effect)
4. `docs/agent-ops/archive/20261215-p1-make-undo-real/00-mission.md` + adopted plan §3 items P1-4..P1-7 VERBATIM + Appendix B amendments (F-008 guard boundary: default-set coverage + docs caveat; F-009: anchor on the call not the number)
5. The machinery: `src/paa/pipelines/rpc_host.py` (~:1160 — verify current location, F-009), `src/paa/pipelines/sandboxed.py` (call_completed ~:279, verify), `src/paa/pipelines/journal.py:360-420` (`call_completed(effect=..., compensates=...)` — the owner-must-be-call invariant at :395-400), `src/paa/effects/registry.py` (the reader rollback uses), `src/paa/effects/rollback.py` (the walk), `src/paa/cli/main.py:300-380` (rollback CLI today: flags, exit codes 0/1/2), `src/paa/sandbox/base.py` (workspace jail: `assert_inside_workspace`/`resolve_workspace`, symlink-collapse), `src/paa/coder/permissions.py:208-223` (`DEFAULT_MUTATING_TOOLS` + `MUTATING_RUNTIME_TOOLS` globs) + who overrides the set (`agent.py:254`, `pipeline.py:204`), `src/paa/ledger/profiles.py` (policy profiles — where a "rollback-required" posture lives or is added), `src/paa/config.py` (config-key conventions for a capture cap)
6. Tests pinning today: `tests/pipelines/` journal/door tests, `tests/cli/test_rollback_cli.py`, `tests/effects/`, `tests/coder/test_permissions.py` (if it exists — locate the permission tests)
7. Report template: `templates/report-investigation.md`; `COMMS.md` (from the last WAVE-START)

## 3. Tasks and acceptance criteria
Full investigation blocks for **P-104 (door effects)**, **P-105 (rollback UX)**, **P-106 (limits)**, **P-107 (structural guard + docs matrix)**. For each: existence verdict at current HEAD, root-cause chain, blast radius (greps + counts), ≥2 options + recommendation, long-run test, classification, WRITE-SET/CONTRACT-SET/DEPENDS-ON/ENV-SET, fail-first test plan, conflicts/ordering, measurable acceptance criteria.

Specific questions you must answer with evidence:
1. **P-104 door:** verify `rpc_host.py`'s completion call and `sandboxed.py`'s `call_completed` at HEAD (F-009: anchor the call, not the plan's stale line numbers). How does an installed pipeline worker communicate over the frozen `paa-pipeline/1` JSON-out — is an optional `effects` field in the response additive (verify against ADR-0055 and the wire tests)? Design the validation: every declared effect's path jail-checked (`assert_inside_workspace` semantics), owner-must-be-call invariant preserved, refusal behavior for out-of-jail effects (fail-closed, named reason), and what happens to a worker that declares an effect for a call that then fails the D-6 unknown-outcome check. Does accepting child-declared effects conflict with `capture_prior` being host-side (who captures — the worker declares what it DID; the host validates + records)?
2. **P-105 UX:** current `paa rollback` behavior exactly (flags, output, exit codes 0/1/2 semantics, what it prints with zero effects). Design dry-run-default + `--yes` for backward compatibility: does anything script `paa rollback` today (grep scripts/, CI, docs)? Design the dry-run output (newest-first plan, irreversible calls + their owners, the `--coarse` interplay with P-103's workspace_drift).
3. **P-106 limits:** where a per-file capture cap lives (config conventions in `config.py` — name the key, default, and which layer refuses: the tool before capture? the profile?); the "rollback-required profile" concept — does `ledger/profiles.py` support a profile flag for this or is it a new posture; symlink capture (lstat vs readlink — design: capture as links, never follow); per-path lock (what locking primitives exist in-process — filelock? threading lock? design for concurrent writers in one session); binary byte-exact capture (does `capture_prior` already do bytes? verify).
4. **P-107 guard:** enumerate the mutating-tool universe (`DEFAULT_MUTATING_TOOLS` + `MUTATING_RUNTIME_TOOLS` + the override sites) — the guard's boundary per F-008: assert every built-in tool whose name matches a mutating glob attaches an effect or is classified irreversible; design the classification registry (a declarative map in effects/ or coder/? — recommend) and the fail-first test shape (a deliberately added unclassified mutating tool must fail the guard test — sketch it). Where does the guard live: `tests/conventions/` (like the docs lock) or `tests/effects/`?
5. **Docs:** which `docs/modules/*.md` document effects/coder/pipelines (the docs the change must update per both skills), and where the README coverage matrix (what is reversible / what is not) belongs — README prose section or docs/modules/? Design the matrix skeleton.
6. **Conflict map:** name the exact symbols/files W0-INV-01's contract produces that your domain consumes (the effect schema, the registry reader, the classification registry), so Wave 1 partitioning is evidence-based.

## 4. Ownership
WRITE-SET: `docs/agent-ops/archive/20261215-p1-make-undo-real/reports/w0-investigation/W0-INV-02-pipelines-rollback.md` (mkdir -p as needed) + COMMS one-liners.
READ-ONLY: everything else. No commits (ORCH commits reports). No push/fetch.

## 5. Parallel siblings
W0-INV-01 investigates coder/effects (P-101..P-103). Post cross-domain FINDINGs to COMMS.

## 6. Skip list and traps
- F-009: the plan's `sandboxed.py:276` is stale — anchor the call, report the true line.
- `paa rollback` with zero effects currently "finds nothing" — that is the expected pre-P1 state; do not classify it as a bug, it is the gap P1 closes.
- Scoped reads only; no full suite; `python` = `/home/z/my-project/venvs/paa/bin/python`.

## 7. Deliverables
Report at the path above (ORCH-DIGEST first, extensive body). COMMS: one START + one DONE/BLOCKED line. Final message ≤ 8 lines: `STATUS | agent | task | report path | commit SHAs (none) | blockers`.
