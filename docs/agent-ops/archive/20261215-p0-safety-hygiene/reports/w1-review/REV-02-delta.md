<!-- ORCH-DIGEST:START -->
agent: W1-REV-02 | scope: wave 1 delta (ed4b5d1..HEAD: improvement commits 6dfc304 code + 4d096b5 report; a31d00f ORCH gate-docs commit also in range) | verdict: APPROVE-WITH-CHANGES
findings: BLOCKER 0 | MAJOR 0 | MINOR 1 (R-W1-201: README generated-status block stale, `scripts/status.py --check` now exits 1) | NIT 1 (R-W1-202: IMPR digest "10 added" tally off by one — net new items are 11)
claims_audit: 15 claims checked / 1 minor discrepancy (the R-W1-202 tally; no false load-bearing claim)
band_aids_found: none (all 9 fixes are root-cause level: one shared function replacing two inline copies, value-based not substring locks, order-pinning loop tests)
top_3_risks: (1) README status block disagrees with fresh generation — the wave gate's own `status --check` step will trip on the next gate run until `python scripts/status.py --write` is run (gate-owned artifact, IMPR write-set correctly excluded it); (2) the generation-execution harness slices the function by first-occurrence seams — one more member of the deferred R-W1-004/106 family, mitigated by the executed tests giving the slice practical teeth; (3) openssl-path tests skip on an openssl-less host (honest skip, fallback test covers that machine — residual only on CI hosts lacking openssl where coverage of the openssl path silently drops)
optimizations: DO-NOW 1 (R-W1-201 status-block regen, one command) | DO-LATER 0 | NOT-WORTH-IT 0
reversal_check: reasoned-only (per brief: E6 mutant asserted by executing the live regex against in-memory mutant text, S7/S8 by construction over the new fullmatch pins, M8a/M8b by loop-order reasoning; no shared-tree mutation)
confidence: high (full delta read; all 9 FIXED findings verified against `git diff ed4b5d1..HEAD`; refactor proven behavior-preserving by line-level comparison + comment-stripped record.py identity; scoped suites/lint/types green; one deliberate red found and documented)
<!-- ORCH-DIGEST:END -->

# Delta review — W1-REV-02 (wave 1 improvement commits, read-only)

## 0. Method (diff range, files read, commands)

- Range: `git diff ed4b5d1..HEAD` (11 files, +579/−74) — decomposed per commit: `a31d00f` (ORCH gate record: README status block + ledger + COMMS + gate file — docs-only, predates and is outside the improvement scope), `6dfc304` (the code: 6 files, exactly the declared IMPR write-set), `4d096b5` (the report: 1 file).
- Read in full: `templates/STANDING-ORDERS.md`, `templates/review-code.md`, `reports/w1-improve/IMPR-01.md`, `reports/w1-review/REV-01.md`, `reports/w1-review/TREV-01.md`, the full delta diff for all 6 code/test files, `scripts/test-env.sh` (post-state around the function + call sites), `.github/workflows/eval-integration.yml` permissions block, `scripts/status.py` check semantics, COMMS.md (full, from header through the W1-IMPR-01 DONE line).
- Commands run (read-only on the tree; no commits, no mutations):
  - `[RAN git log ed4b5d1..HEAD --format="%h %s" -> 4d096b5, 6dfc304, a31d00f]`
  - `[RAN pytest tests/deployment/test_test_env_garage_shape.py tests/ci/test_eval_workflow_shape.py tests/conventions/test_gitignore_hygiene.py tests/recorder/test_cli.py -> 88 passed in 5.97s, exit 0]` (matches IMPR's 88-item claim exactly)
  - `[RAN pytest tests/observe/test_cli.py tests/evals/test_claude_code_adapter.py -> 60 passed in 49.33s, exit 0]` (parity suites green after the record.py change)
  - `[RAN bash -n scripts/test-env.sh -> exit 0]`
  - `[RAN ruff check src/paa/cli/record.py + 4 test files -> All checks passed!]`
  - `[RAN mypy <same 5 files> -> Success: no issues found in 5 source files]`
  - `[RAN python scripts/status.py --check -> exit 1: README block (129,622 lines / 7,419 tests) disagrees with fresh generation (129,627 / 7,430)]` — the one red; see R-W1-201.
  - `[RAN comment-stripped diff of src/paa/cli/record.py ed4b5d1 vs HEAD -> executable lines byte-identical]` (proves the R-W1-002 change is comment-only)
  - `[RAN importlib slice of tests/deployment/test_test_env_garage_shape.py helpers -> _generation_function_text() yields exactly the shipped function (single guard, openssl+fallback, chmod, fi, col-0 closing brace; no stray content); call-wiring assertion passes against the live section]`
  - `[RAN in-memory regex mutants over a copy of eval-integration.yml text -> baseline tokens ['read'] assert True; E6 (write beside read) ['read','write'] False; upgrade ['write'] False]`

## 1. Verification of the 9 FIXED findings (against the actual diff)

| Finding | Claimed fix | Verified? | Evidence |
|---|---|---|---|
| R-W1-001 chmod 600 assembled secret-bearing files | `chmod 600 "$RUN/garage.toml"` after the sed; `chmod 600 "$RUN/garage-key.txt"` in the key-create branch | ✓ | [VERIFIED scripts/test-env.sh:241-246, :259-260 in `git diff ed4b5d1..HEAD -- scripts/test-env.sh`]; placement lock `test_the_assembled_secret_bearing_files_get_restrictive_mode` asserts `toml_chmod > sed index` and `key_chmod > key-create index` [VERIFIED tests/deployment/test_test_env_garage_shape.py:237-249] — deletion of either line raises `ValueError` from `section.index(...)`, so the reversal claim is sound by construction |
| R-W1-101 generation executed, not read | shared `generate_garage_secret` + 5 executed behavior tests | ✓ | [VERIFIED scripts/test-env.sh:165-175] function; tests slice it verbatim (slice output inspected — identical to shipped body) and execute via `bash -c` with `set -euo pipefail`, restricted `PATH` of explicit symlinks, `timeout=60`, `check=False` + explicit returncode assert; pins: 64/48 lowercase-hex fullmatch + `oct(mode)=="0o600"` on openssl path (honest skip if openssl absent), same on PATH-restricted no-openssl fallback (hard-asserts head/od/tr/chmod presence — fails loudly, never silently degrades), write-once across two subshell runs (byte-equality), empty file regenerated, non-empty corrupt file kept byte-for-byte |
| R-W1-102 permission set-equality | `re.findall(r"contents:\s*(\S+)", text) == ["read"]` | ✓ | [VERIFIED tests/ci/test_eval_workflow_shape.py:115-126]; live workflow has exactly one `contents:` token → baseline True; E6 mutant executed in memory → `['read','write']` ≠ `['read']` → RED; upgraded token → False. Closure claim confirmed |
| R-W1-103 two more gitignore control paths | 3-way parametrize `src/paa/config.py` / `uv.lock` / `README.md` | ✓ | [VERIFIED tests/conventions/test_gitignore_hygiene.py:173-204] each with its mutation-class docstring (`*.py/src*`, `*.lock`, `*.md/README*`); `uv.lock` is exactly the G6 survivor shape |
| R-W1-002 comment truth (parity overclaim) | comment narrows to "byte-identical for every reserved key" + names the `=value` divergence | ✓ | [VERIFIED src/paa/cli/record.py:160-171 in diff]; comment-stripped diff of the file is empty → zero executable change; test docstring narrowed to "every reserved-key shape" [VERIFIED tests/recorder/test_cli.py:340-343]; parity suites 60 passed confirm no behavior drift |
| R-W1-003 `-s` guard comment truth | truthful contract moved onto the function | ✓ | [VERIFIED scripts/test-env.sh:155-163] "an empty or missing file is (re)generated; a NON-EMPTY file is never touched, even if it looks corrupt…"; the old "empty/corrupt file is repaired" sentence is gone from the Garage block (diff shows removal); executed test `test_a_non_empty_secret_file_is_never_touched_even_if_corrupt` pins the behavior the comment now describes |
| R-W1-104 dead assertion removed | `re.fullmatch` assert deleted from the pin-shape test | ✓ | [VERIFIED tests/ci/test_eval_workflow_shape.py diff — hunk deletes exactly that assert]; the real pin lock (`(?:\s|$)` shape regex) untouched |
| R-W1-105 returncode == 1 | both not-ignored classes pin exit 1 exactly | ✓ | [VERIFIED tests/conventions/test_gitignore_hygiene.py:166-177, :206-215]; messages now separate "became ignored" from "invocation broke" and interpolate `probe.stderr` — `_git` captures stderr (`capture_output=True`), so the interpolation is valid |
| TREV P1-2 multi-item `--env` | 2 loop tests | ✓ | [VERIFIED tests/recorder/test_cli.py:314-340]: (a) `FOO=bar --env PATH=…` → exit 2 + `reserved child key`; (b) `NO_EQUALS_SIGN --env PATH=…` → exit 2 + `KEY=VAL` AND `reserved child key` absent. Loop-order reasoning: a first-item-only mutant makes (a) exit 0 (FOO passes, PATH never judged) → RED; a last-item-only mutant makes (b) print the reserved wording → the absence assert fails → RED. Both directions pinned, as claimed |

9/9 verified; no finding was "fixed" by weakening a test — every change adds teeth or corrects prose.

## 2. test-env.sh refactor: behavior-preservation audit

Old inline block (ed4b5d1) vs new function (HEAD), line by line:

| Property | Old (rpc_secret / admin_token) | New (function + 2 calls) | Equal? |
|---|---|---|---|
| Write-once guard | `if [ ! -s "$RUN/garage.rpc_secret" ]; then` (×2) | `if [ ! -s "$file" ]; then` inside function; `[ ! -s "$file" ]` exists exactly once | ✓ |
| openssl path | `openssl rand -hex 32 >… 2>/dev/null` / `-hex 24` | `openssl rand -hex "$nbytes" >"$file" 2>/dev/null` with `nbytes`=32/24 at the call sites | ✓ |
| fallback | `head -c 32 /dev/urandom \| od -An -tx1 \| tr -d ' \n' >…` | same pipeline with `"$nbytes"` | ✓ |
| mode | `chmod 600 "$RUN/garage.rpc_secret"` (×2) | `chmod 600 "$file"` in function | ✓ |
| call position | inside the 9020 guard, before `cat > garage.toml` + sed | `generate_garage_secret "$RUN/garage.rpc_secret" 32` / `…admin_token 24` at exactly that position [VERIFIED scripts/test-env.sh:212-213] | ✓ |
| scoping | none needed | `local file="$1" nbytes="$2"` — bash function locals, no leakage; script is `#!/usr/bin/env bash` | ✓ |
| timing | generation before the toml write/sed | unchanged (same statements, same order) | ✓ |

Missing-openssl behavior is identical too: the redirect creates an empty file before openssl fails, the `||` fallback overwrites it (REV-01's earlier observation still holds; the executed fallback test proves the end state). `[RAN bash -n scripts/test-env.sh -> exit 0]`. The refactor removes the duplicated guard rather than adding a copy — this is the root-cause form of the fix, not a band-aid.

## 3. DEFERRED findings — reasonableness check

- **R-W1-004 (seam slicing via first-occurrence `text.index`)** — DEFER: reasonable. Shared-family trait (`test_test_env_redis.py` has it too); fixing one member alone is inconsistent churn for a hygiene wave; a missing seam already fails loudly (ValueError). Observed follow-through: the delta's new `_generation_function_text()` is one more member of this family — but the executed tests give that helper practical teeth (a mis-slice would feed wrong text to `bash -c` and fail the contract loudly), so the deferral's blast-radius argument holds for the new helper specifically.
- **R-W1-005 (prerelease suffix in locked-literal/lookahead)** — DEFER: reasonable. TREV-01 itself proved `@2.1.333-beta` fails `test_the_install_is_pinned_to_exact_semver` (`(?:\s|$)`), so the suite cannot go green with a prerelease pin; tightening redundant assertions is churn.
- **R-W1-106 (garage slice-by-seam fragility)** — DEFER: reasonable. Same file/family as R-W1-004; the new executed generation tests shrink the consequence of any future mis-slice (behavior is now checked, not just text).
- **R-W1-107 (pin-date comment proximity)** — DEFER: reasonable. Presence lock + adjacent-comment convention + documented one-commit bump procedure make decoupling a reviewed-commit concern; a proximity regex would be brittle (TREV's own E7 was reasoned, not mechanical).

All four deferrals keep the wave's no-band-aid discipline: nothing was silently narrowed or dropped.

## 4. Claims audit (IMPR-01, load-bearing rows)

| Implementer claim | Verified? | Evidence / finding |
|---|---|---|
| 9 FIXED dispositions as described | ✓ | §1 table above — all 9 confirmed against the diff |
| Scoped suite 88 items, green | ✓ | [RAN → 88 passed in 5.97s, exit 0]; per-file: deployment 19, conventions 25, ci 6, recorder 38 (77 → 88 = +11 net) |
| Parity suites 60 green after record.py comment change | ✓ | [RAN → 60 passed in 49.33s] + comment-stripped record.py byte-identical |
| `bash -n` clean | ✓ | [RAN → exit 0] |
| ruff + mypy clean on the 5 touched py files | ✓ | [RAN both → All checks passed! / Success: no issues found in 5 source files] |
| Refactor is behavior-preserving | ✓ | §2 line-level table |
| E6 mutant now RED (R-W1-102 closure) | ✓ (reasoned + regex executed on mutant text in memory) | tokens `['read','write']` ≠ `['read']`; baseline `['read']` = `['read']` |
| S7/S8 mutants now RED (R-W1-101 closure) | ✓ (by construction) | S7 (`head -c 16`) would emit 32-hex → `re.fullmatch(r"[0-9a-f]{64}", …)` fails; S8 (drop `tr -d ' \n'`) leaves whitespace/newline → fullmatch fails. Both shapes now structurally unpassable |
| M8a/M8b loop mutants RED (P1-2 closure) | ✓ (reasoned) | §1 last row — each mutant flips exactly one of the two tests' asserted wording/exit |
| umask 077 rejected deliberately, per-file chmod chosen | ✓ | comment in script + test docstring record the rejection rationale; redis.pid/logs untouched |
| "tests_added_or_strengthened: 10 added" | △ | Net new items are 11 (77 → 88); the call-wiring test `test_the_garage_block_calls_the_generation_function` is new but unenumerated in the digest tally → R-W1-202 [NIT], prose-only |
| Deferral reasons (×4) | ✓ | §3 — all reasonable |
| Ownership: 6 code files + report + COMMS only | ✓ | `git show --stat 6dfc304` = exactly the 6 declared files; `4d096b5` = exactly the report; no stray file in either |

## 5. Findings (delta)

### R-W1-201 [MINOR] README generated-status block is stale after the improvement commits — `scripts/status.py --check` now exits 1
- Location: `README.md:321` (STATUS:BEGIN block, set at gate commit `a31d00f`: "129,622 physical lines; 7,419 tests collected") vs the tree after `6dfc304` (+11 tests, +5 record.py comment lines).
- Evidence: [RAN `python scripts/status.py --check` -> exit 1, diff shown: fresh generation says "129,627 physical lines; 7,430 tests collected"]. The gate's own freshness step (`gates/gate-w1-1.md` runs `status --check`) is red in-tree right now; the improvement pass landed after the gate closed and nobody re-ran it.
- Why it matters: the block is a generated truth artifact; every future gate run trips on it until regenerated, and a stale "tests collected" number misleads status consumers by 11 items. Not a code defect and not IMPR's fault — the README status block is the gate/ORCH artifact and was correctly outside IMPR's write-set (per standing orders it must NOT have touched it).
- Recommended fix (one command, owner = ORCH/wave-close): `python scripts/status.py --write` (or fold the regen into the improvement brief's write-set next time a pass adds tests after a gate).

### R-W1-202 [NIT] IMPR-01 digest undercounts the new tests by one
- Location: `reports/w1-improve/IMPR-01.md` ORCH-DIGEST ("10 added (5 + 1 + 2 + 2) … 77 -> 88 items").
- Evidence: 77 + 10 = 87, but the measured delta is +11 (88 collected; per-file counts in §4). The unenumerated item is `test_the_garage_block_calls_the_generation_function` (new wiring pin in `TestSecretsAreGeneratedWriteOnce`).
- Why it matters: none behaviorally — the total ("77 -> 88") is correct and every enumerated test exists. Bookkeeping only; fix opportunistically in the wave-close docs pass.

## 6. Attempts to break it (delta-specific)

- **Refactor revert-hunt:** looked for any semantic delta between the old inline blocks and the function — none found (§2 table). Tried to find a path where the openssl-path test passes via silent fallback: impossible — that test's PATH contains only openssl+chmod symlinks, so a fallback attempt would fail on missing head/od/tr and the subshell would exit non-zero (asserted).
- **Set-equality false-positive hunt:** could a legit future workflow edit (e.g., a `contents: read` in a job-level permission for a different job) break the floor test? Yes — by design: the test pins "exactly one contents token, value read". That is the agreed floor (R-W1-102's stated goal); a second job needing different perms must update the lock consciously.
- **Slice-collision hunt on the new helper:** the function body's `>"$file"; }` line cannot match the `\n}` end-marker (brace preceded by a space); verified programmatically that the slice yields exactly the shipped function and nothing else.
- **Comment-only proof:** comment-stripped `record.py` is byte-identical across the range; parity suites green — no behavior smuggled into the R-W1-002 fix.
- **Isolation hunt on the executed tests:** `env={"PATH": <private bin>}` (no HOME/network), `shlex.quote` on the run path, `timeout=60`, no server/download; `shutil.which` failures inside `_isolated_bin` are hard asserts, not skips — no silent degradation path found.

## 7. Dimension checklist (delta scope)

Source ✓ (one canonical function; locks are value-based) · Load ✓ (generation still O(bytes) at `up` only; +11 tests ≈ +1s) · Hostile ✓ (corrupt-kept, empty-regenerated, no-openssl host simulated, hostile later/earlier `--env` items) · Operability ✓ (rollback = revert 6dfc304; no history rewrite) · Reversal ✓ reasoned-only (chmod deletion → ValueError in placement test; E6/S7/S8/M8a/M8b argued over the new pins; per brief, no shared-tree mutation) · Ownership ✓ (both commits exactly match declared write-sets; a31d00f is ORCH's, docs-only).

## 8. Cross-agent / cross-task interactions

- The improvement pass consumed both reviewers' outputs faithfully: TREV survivors S7/S8/E6/G6 and P1-2 all have named locks; REV-01's DO-NOW landed with a proven reversal. No drive-by: TREV P2-5/P2-6/P2-7/P3-8/9/10 and the belt items were left untouched, as the disposition table promised.
- Residual coupling to note for W2: the shape locks now pin `generate_garage_secret`'s name and the workflow's `contents: ["read"]` floor — any W2 edit to either (e.g., T-202's uv migration touching `uv.lock` handling, or workflow permission changes) will trip these locks loudly. That is the intended coupling.

## 9. What I could not verify

- IMPR-01's verbatim /tmp mutant runs (S7/S8/E6/G6/M8a/M8b/reversal) — I verified the locks make those mutants fail by reasoning + in-memory regex execution over the new assertions, per the brief (no shared-tree mutation, no /tmp re-execution).
- The openssl-path tests on an openssl-less CI host (they skip honestly here — openssl present, 88/88 ran with zero skips); the fallback test covers that machine, but the openssl path itself is then unexecuted there.
- `git log` trailer *commands* (whether `git add --` explicit paths were literally used) — verified indirectly: both commits' file lists exactly match the declared write-sets, no unrelated file was swept, which is the property the rule protects.
