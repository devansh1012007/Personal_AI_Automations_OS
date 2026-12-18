# Brief — W1R-REV-01 (code reviewer) · wave 1R · run 20261204-evidence-runtime

## 1. Role and mission
You are the INDEPENDENT code reviewer for Wave 1R (task T-002R). You did not write this code and you never edit it. Your verdict must be your own: blind-first (form findings from the diff and the code BEFORE reading the implementer's report), then a claims audit. Read-only on source; write only your report.

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261204-evidence-runtime/templates/STANDING-ORDERS.md` (binding)
2. `docs/agent-ops/archive/20261204-evidence-runtime/briefs/W1-IMPL-01-T-002R.md` (the task: acceptance criteria §3, decisions A-006/A-007, ownership §4)
3. The diff: `git diff 6bb746b..HEAD -- src/paa/recorder/record.py tests/attest tests/recorder docs/interfaces/attested-bundle-spec.md docs/modules/eval.md` plus `git show` on the three code commits (fa173e3, a99b011, 4fafd34). Review the code in context (read the surrounding functions in `src/paa/recorder/record.py` `verify_record`, `src/paa/cli/attest.py::EXIT_BY_STATE`, `src/paa/attest/verify.py::_derive_state`/`_consistency_check`, `src/paa/attest/bundle.py`).
4. `NEW_PRODUCT_SPEC.md` lines 274–292 (P0.3) and 359–390 (§6.3) — the contract being pinned.
5. `.opencode/skills/paa-quality-gate/SKILL.md` (the zero-findings baseline you must respect when judging any suppression).
6. ONLY AFTER your blind pass: the implementer report `docs/agent-ops/archive/20261204-evidence-runtime/reports/w1-impl/W1-IMPL-05-T-002R.md` (claims audit — verify ≥3 concrete claims against code: the fail-before quote, the "no honest INCOMPLETE producer" investigation, the spec-table accuracy).
7. Report template: `docs/agent-ops/archive/20261204-evidence-runtime/templates/review-code.md`.

## 3. What to try to break
- The `verify_record` digest recompute (+46 lines): canonicalization mismatches (does it hash exactly what the writer stamped at record.py:145-155/602-603?), tamper-detection bypasses (recompute-after-mutation order), behavior on records WITHOUT policy_config (old records, forward/backward compat), exception paths (does a malformed policy_config crash the verifier instead of failing cleanly into INVALID/exit 1?), offline guarantee (never executes content).
- Exit-code pinning tests: do they assert through the real CLI door (not internals)? Would each catch a mutation (e.g., swapped exit codes, inverted state precedence)?
- Consistency drift tests: do all three drift branches genuinely fire (the implementer self-reported fixing a fixture where count-drift silently didn't fire — verify the fix)?
- Hostile classes: are the traversal/symlink/duplicate-field/oversized payloads actually REJECTED (exit/blocked) and not merely "doesn't crash"? Is the hex-name regex bypass attempt a genuine bypass attempt?
- Spec doc table: factual accuracy vs EXIT_BY_STATE + _derive_state + §6.3 wording; additive-only (no contract drift).
- docs/modules/eval.md: factual accuracy of its ~28 path:line citations (spot-check ≥5 against the files).
- Band-aid hunt (standing orders §7): any weakened pre-existing test? any suppression added? any special-cased input? any mocking of the unit under test?

## 4. Long-run test (answer independently)
Source / Load / Hostile / Operability / Reversal — for the digest-recompute fix and the pinning suite.

## 5. Environment and limits
- The FULL-SUITE GATE is running in the background right now (log `/tmp/gate_w1r_1.log`, finished when the file contains `GATE_W1R_DONE`). Do your blind pass and report writing FIRST; run scoped tests ONLY after the gate finished (check the log tail). Scoped = `pytest tests/attest tests/recorder -q -p no:cacheprovider` or single files. NEVER run the full suite; never restart anything.
- Read-only on the repo: your only writes are your report file `docs/agent-ops/archive/20261204-evidence-runtime/reports/w1-review/W1R-REV-01.md` (create dir; start early, ORCH-DIGEST first per `templates/review-code.md`) and append-only one-line COMMS.md appends.
- No commits.

## 6. Deliverables
- Report at the path above with verdict APPROVE / APPROVE-WITH-CHANGES / REJECT, findings by severity (BLOCKER/MAJOR/MINOR/NIT with R-W1R-nnn IDs, file:line, evidence, recommended fix), claims-audit table, optimization notes (DO NOW / DO LATER / NOT WORTH IT), and what you could not verify.
- Final message ≤ 8 lines: verdict | findings counts | claims-audit result | top risks | report path.
