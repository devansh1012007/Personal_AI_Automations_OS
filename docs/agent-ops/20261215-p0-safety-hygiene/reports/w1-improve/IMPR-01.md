<!-- ORCH-DIGEST:START -->
agent: W1-IMPR-01 | scope: wave 1 review findings (REV-01 R-W1-001/002/003 + TREV-01 R-W1-101/102/103/104/105 + TREV P1 sketches) | status: DONE
findings: FIXED 9 | REJECTED 0 (with evidence) | DEFERRED 4 (R-W1-004, R-W1-005, R-W1-106, R-W1-107 — one-line reasons in §1)
blockers_major_open: none
code_commits: 6dfc304 | report_commit: this docs-only commit (immediately follows 6dfc304)
tests_added_or_strengthened: 10 added (5 executed-generation behavior, 1 assembled-file mode, 2 gitignore control paths, 2 multi-item --env) + 6 strengthened/re-targeted; scoped suite 77 -> 88 items
ownership_violations: none (6 code files + report + COMMS lines only)
confidence: high (every fix re-verified green twice; all four TREV mutation survivors re-run as mutants in a /tmp workspace and now caught; record-loop mutants caught; parity suites green)
<!-- ORCH-DIGEST:END -->

# Improvement report — W1-IMPR-01

Improvement pass over the wave-1 independent reviews: `reports/w1-review/REV-01.md` (§4 findings R-W1-001/002/003 + §7 DO-NOW) and `reports/w1-review/TREV-01.md` (§5 findings R-W1-101…107 + §6 P1 sketches). Branch `ops/20261215-p0-safety-hygiene` verified before every commit `[RAN git branch --show-current -> ops/20261215-p0-safety-hygiene]`; start HEAD `a31d00f`, WAVE_BASE_SHA `660711b`.

## 1. Finding-by-finding disposition

| Finding | Severity | Disposition | What I did / why rejected or deferred (with evidence) | Commit |
|---|---|---|---|---|
| R-W1-001 assembled secret-bearing files not 0600 (REV-01 §4.1, §7 DO-NOW) | MINOR | **FIXED** | `scripts/test-env.sh`: `chmod 600 "$RUN/garage.toml"` immediately after the sed that fills both secrets, and `chmod 600 "$RUN/garage-key.txt"` inside the key-create branch. Umask 077 at script top **not** used, per brief (it would tighten unrelated files: redis.pid, logs). Locked by `test_the_assembled_secret_bearing_files_get_restrictive_mode` — presence **and placement** (chmod index > sed index; key-chmod index > key-create index). Reversal proven: deleting the two lines in a /tmp workspace turns that test RED. | 6dfc304 |
| R-W1-002 parity overclaim for the empty-key shape (REV-01 §4.2) | MINOR | **FIXED** (comments only) | `src/paa/cli/record.py:160-170`: comment now claims byte-identity **for every reserved key** and explicitly names the one divergence: `=value` keeps the malformed-KEY=VAL wording where observe's combined guard (`observe.py:169`) prints the reserved wording for `''` — same exit 2 either way, deliberate, IMPL-01 report §9. The falsifiable test docstring (`test_a_whitespace_padded_key_passes_like_observe`) narrowed to "identical on every reserved-key shape". NO behavior change. | 6dfc304 |
| R-W1-003 `-s` guard comment overclaims repair semantics (REV-01 §4.3) | MINOR | **FIXED** (comment only) | The truthful contract now lives on the function that owns the guard (`scripts/test-env.sh:155-164`): "an empty or missing file is (re)generated; a NON-EMPTY file is never touched, even if it looks corrupt — regenerating a secret against the persisted garage-meta dir it created is the worse failure, so corruption is for the operator to diagnose, never auto-rotated." The old overclaiming text ("an empty/corrupt file is repaired") is gone. | 6dfc304 |
| R-W1-101 garage generation asserted as text, never executed (TREV §5, P1-1) | MINOR | **FIXED** | Refactored the two inline generation blocks into one shared `generate_garage_secret <file> <nbytes>` function (behavior-preserving: same `[ ! -s ]` guard, same `openssl rand -hex` + `/dev/urandom | od | tr` fallback, same `chmod 600`; the block comment states the refactor). Chosen over TREV's line-filter sketch because the sketch's filtered fragment is not guaranteed to be what the script runs; the function is sliced **verbatim** from the script at test time and executed in a bash subshell — zero replica drift, and the duplication of the guard across two call sites is gone. 5 behavior tests pin: 64/48 lowercase hex + mode 0600 on the openssl path, same on a PATH-restricted no-openssl fallback, write-once across a simulated re-`up`, empty-file regenerated (`-s` honest half), non-empty corrupt file kept (hostile). TREV survivors S7 (`head -c 16`) and S8 (dropped `tr -d ' \n'`) re-executed as mutants in /tmp/impr-red: **both now RED** (previously 12/12 green). | 6dfc304 |
| R-W1-102 permission-floor substring cannot fail on widening (TREV §5, P2-4) | MINOR | **FIXED** | `tests/ci/test_eval_workflow_shape.py`: replaced `assert "contents: read" in text` with set-equality `re.findall(r"contents:\s*(\S+)", text) == ["read"]` — a widened floor, an extra token or an upgraded token all fail. TREV survivor E6 (`contents: write` added beside `read`) re-executed: **now RED** (previously 6/6 green). | 6dfc304 |
| R-W1-103 over-broad-pattern control is one source path (TREV §5, P2-3) | MINOR | **FIXED** | `tests/conventions/test_gitignore_hygiene.py`: the single-path control became a 3-way parametrize — `src/paa/config.py` (source), `uv.lock` (lockfile), `README.md` (docs) — each naming the mutation class it kills. TREV survivor G6 (`*.lock` appended) re-executed: **now RED** via `[uv.lock]`. | 6dfc304 |
| R-W1-104 dead `re.fullmatch` assertion (TREV §5) | NIT | **FIXED** | Removed the dead assert in `test_the_install_is_pinned_to_exact_semver` (group(1) is captured by exactly that pattern — the check could never fail and implied a check it did not perform). The real pin lock (`(?:\s|$)` boundary) is untouched. | 6dfc304 |
| R-W1-105 `check-ignore` exit-code laxity (TREV §5) | NIT | **FIXED** | Both not-ignored classes (`TestWhatThePatternsDoNotCover`, `TestTheControlGuardsAgainstOverBroadPatterns`) pin `returncode == 1` — git's honest "not ignored" verdict — so exit 128 (broken invocation) can no longer masquerade as a semantics verdict; failure messages distinguish "became ignored" from "invocation broke". | 6dfc304 |
| TREV P1-2 sketch: multi-item `--env` refusal | P1 gap | **FIXED** | `tests/recorder/test_cli.py` +2 tests: (a) `--env FOO=bar --env PATH=/tmp/attacker` → exit 2 + `reserved child key` (a benign item must not shadow the refusal); (b) `--env NO_EQUALS_SIGN --env PATH=/tmp/attacker` → the **early malformed item wins**: exit 2 + `KEY=VAL`, and the reserved wording is **absent** (first-offender-in-`--env`-order semantics pinned). Teeth proven by mutants: first-item-only loop → (a) RED; last-item-only loop → (b) RED; baseline → both green. | 6dfc304 |
| R-W1-004 shape-test seam slicing via first-occurrence `text.index` | NIT | **DEFERRED** | Shared-family improvement across the whole shape-test family (`test_test_env_redis.py` has the same trait — fixing it here alone would leave the family inconsistent); a missing seam already fails loudly (ValueError), only the silent re-slice direction is exposed; low-value hardening for a hygiene wave, wrong wave for a cross-family churn. Recommended DO-LATER home: REV-01 §7 already routes it with the family-wide pass. |
| R-W1-005 pin test accepts a prerelease suffix in locked-literal/lookahead | NIT | **DEFERRED** | No exploitable hole: TREV itself verified `@2.1.333-beta` still fails `test_the_install_is_pinned_to_exact_semver` (`(?:\s|$)` boundary), so the suite as a whole cannot go green with a prerelease pin; tightening the lookahead would be churn on an assertion pair that is redundant by design. |
| R-W1-106 garage slice-by-seam fragility (`_garage_section`/`_down_section`) | NIT | **DEFERRED** | Same reasoning as R-W1-004 (same file, same family pattern); not worth the churn in this pass — and the new generation tests now execute the function rather than trusting the slice, which shrinks the blast radius of any future mis-slice. |
| R-W1-107 pin-date comment proximity unpinned | NIT | **DEFERRED** | Presence lock + the workflow's adjacent comment + the documented bump procedure ("change PINNED_VERSION and the workflow line + pin-date comment in one commit") make silent decoupling a reviewed-commit problem, not a mechanical one; a proximity regex would be brittle for near-zero added guarantee. |

Tally: 9 FIXED · 0 REJECTED · 4 DEFERRED. No finding outside the ORCH disposition table was acted on (no drive-by: TREV P2-5/P2-6/P2-7, P3-8/9/10 and the DO-LATER belt/slice items are **not** in my brief and were left alone).

## 2. Code changes (per file; root-cause level, no band-aids)

### scripts/test-env.sh (+30/−16)
- **New `generate_garage_secret <file> <nbytes>`** (lines 155-173), defined once at top level so it is sourcable and testable: `[ ! -s "$file" ]` guard → `openssl rand -hex "$nbytes" 2>/dev/null` → `|| { head -c "$nbytes" /dev/urandom | od -An -tx1 | tr -d ' \n' }` fallback → `chmod 600 "$file"`. This is a behavior-preserving extraction of the two previously-duplicated inline blocks; the Garage block now reads `generate_garage_secret "$RUN/garage.rpc_secret" 32` / `... "$RUN/garage.admin_token" 24` at exactly the old position (inside the 9020 guard), so generation timing, write-once and restart-with-persisted-data semantics are unchanged. The extraction is the root-cause fix for R-W1-101: the tested unit is now a function that can be executed verbatim, and the guard exists exactly once (no second call site to drift).
- **R-W1-001 chmods**: `chmod 600 "$RUN/garage.toml"` directly after the sed (the last write that puts a secret into the file), with a comment recording why umask 077 was rejected; `chmod 600 "$RUN/garage-key.txt"` inside the `key create` branch (the only place the file is (re)written; on re-`up` the file already exists with 600 from the first run). No other file's perms touched — redis.pid/logs deliberately keep script-umask perms, per brief.
- **R-W1-003**: the overclaiming `-s` sentence ("an empty/corrupt file is repaired") replaced by the truthful contract on the function (see §1). The Garage block comment now points at the function as the single owner of the write-once contract.
- `[RAN bash -n scripts/test-env.sh -> OK]` after every script edit. `[RAN manual subshell exercise of the extracted function -> openssl path 65-byte file (64 hex + \n) mode -rw-------; fallback path 64-byte file mode -rw-------; second run byte-identical; empty file regenerated; non-empty corrupt file kept]` before any test was written.

### src/paa/cli/record.py (+11/−8, comments only)
- Reserved-key refusal comment rewritten (R-W1-002): byte-identity claimed **only** for reserved keys; the `=value` divergence stated with its rationale (truthful per-shape message chosen over observe's incidental fold, IMPL-01 report §9) and its non-divergence (exit 2 both doors). No executable line changed — `[RAN git diff -> hunks confined to the comment block]`.

## 3. Test changes (added edge cases, strengthened assertions; 77 → 88 items)

### tests/deployment/test_test_env_garage_shape.py (12 → 19)
- **New `TestTheGenerationFunctionExecutes`** (5 tests) — the R-W1-101 behavioral lock. Harness: `_generation_function_text()` slices the function from the live script (start `generate_garage_secret() {`, end at the first `\n}` — the body's `|| { … }` brace cannot collide since it never starts a line); `_isolated_bin()` builds a tmp bin dir of explicit symlinks; `_run_generation()` runs `bash -c` with `set -euo pipefail`, `RUN=<tmp>`, the verbatim function, and the exact call lines the Garage block uses, with `env={"PATH": <private bin>}` — no servers, no downloads, no network. Tests: openssl-path 64/48 hex + 0600 (skips honestly if the host lacks openssl, with the fallback test covering that machine); fallback path (openssl deliberately **not** linked → simulated absence on any host) 64/48 hex + 0600; write-once across two subshell invocations; empty file regenerated; non-empty corrupt file kept byte-for-byte.
- **`TestSecretsAreGeneratedWriteOnce` re-targeted** to the function's new home: call-site wiring (file names + byte counts 32/24), `openssl rand -hex "$nbytes"` + `/dev/urandom` in the function, `[ ! -s "$file" ]` in the function, `chmod 600 "$file"` in the function, run-dir placement unchanged.
- **New `test_the_assembled_secret_bearing_files_get_restrictive_mode`** (R-W1-001): presence + placement of both new chmods (chmod after sed / after key-create), with the umask-077 rejection recorded in the comment.
- Module docstring updated to describe the executed class truthfully (the old "the Garage block is asserted, not executed" sentence is gone).

### tests/ci/test_eval_workflow_shape.py (6 items, 2 changed)
- Permission floor: substring → set-equality `["read"]` (R-W1-102), with the E6 mutation named in the comment.
- Dead `re.fullmatch` assert removed (R-W1-104). Pin/literal/negative-scan/date-comment assertions untouched.

### tests/conventions/test_gitignore_hygiene.py (23 → 25)
- Over-broad control: 1 path → 3 parametrized paths (`src/paa/config.py`, `uv.lock`, `README.md`), each documenting the mutation class it kills (R-W1-103).
- Both not-ignored classes tightened to `returncode == 1` with messages separating "became ignored" from "invocation broke" (R-W1-105).

### tests/recorder/test_cli.py (36 → 38)
- +2 multi-item `--env` tests (TREV P1-2, §1 row above): reserved-among-benign and early-malformed-wins-order, the latter also asserting the reserved wording is absent.
- `test_a_whitespace_padded_key_passes_like_observe` docstring narrowed to the reserved-key-shape claim (R-W1-002 half-fix; REV-01 named this docstring in the finding).

## 4. Optimizations applied and declined
- **Applied (the review's one DO-NOW):** the two `chmod 600` lines — the only real exposure the wave left open; locked with placement asserts + a proven reversal.
- **Applied (structure, not feature):** the `generate_garage_secret` deduplication — it removes the duplicated guard rather than adding a third copy, and is what makes exact execution testing possible. Benefit: one contract, tested at the byte level, instead of two text-locked copies.
- **Declined:** umask 077 at script top (would tighten redis.pid/logs; brief forbids) — the per-file chmod after each last-secret-write is the precise instrument. Declined `.casefold()` (REV-01 §7 NOT-WORTH-IT: parity contract outweighs a theoretical Unicode edge). Declined seam-count asserts (R-W1-004/106, deferred, §1).

## 5. Commands run and results (scoped, verbatim)

```
[RAN] pytest tests/deployment/test_test_env_garage_shape.py tests/ci/test_eval_workflow_shape.py
         tests/conventions/test_gitignore_hygiene.py tests/recorder/test_cli.py
      -> run A: "88 passed in 3.21s" (exit 0)
      -> run B: "88 passed in 3.10s" (exit 0)   # determinism: identical counts/order, only wall-clock differs
[RAN] pytest tests/observe/test_cli.py tests/evals/test_claude_code_adapter.py
      -> "60 passed in 34.41s" (exit 0)         # parity suites still green
[RAN] bash -n scripts/test-env.sh              -> OK (exit 0)
[RAN] ruff check src/paa/cli/record.py tests/deployment/test_test_env_garage_shape.py
         tests/ci/test_eval_workflow_shape.py tests/conventions/test_gitignore_hygiene.py
         tests/recorder/test_cli.py
      -> "All checks passed!"                   # one RUF012 (ClassVar) was raised and fixed mid-pass
[RAN] mypy <same 5 files>                      -> "Success: no issues found in 5 source files"
```

Mutation evidence — all executed in a /tmp workspace (`/tmp/impr-red`: repo layout copied, mutants applied by sed, restored after each; the shared tree was never mutated):

```
[RAN mutant S7  head -c "$nbytes" -> head -c 16]        -> 1 failed: TestTheGenerationFunctionExecutes::test_the_urandom_fallback_yields_valid_hex_secrets_with_mode_0600   (TREV survivor, now caught)
[RAN mutant S8  drop "| tr -d ' \n'"]                   -> 1 failed: same test                                                                                              (TREV survivor, now caught)
[RAN mutant E6  add "contents: write" beside read]      -> 1 failed: TestTheScopeGuards::test_the_workflow_stays_dispatch_only                                              (TREV survivor, now caught)
[RAN mutant G6  append "*.lock" to .gitignore]          -> 1 failed: TestTheControlGuardsAgainstOverBroadPatterns::test_a_control_path_is_not_ignored[uv.lock]              (TREV survivor, now caught)
[RAN reversal R-W1-001: delete both new chmod lines]    -> 1 failed: TestSecretsAreGeneratedWriteOnce::test_the_assembled_secret_bearing_files_get_restrictive_mode
[RAN mutant M8a loop -> (env or [])[:1]]                -> 1 failed: test_a_reserved_key_is_refused_among_benign_items
[RAN mutant M8b loop -> (env or [])[-1:]]               -> 1 failed: test_an_early_malformed_item_wins_the_refusal_order
[RAN baseline (unmutated WS copy) for the two new tests] -> 2 passed
```

All four TREV mutation survivors (S7, S8, E6, G6) are now caught, and the P1-2 gap (M8) is closed in both directions. Scratch dirs (`/tmp/impr-red`, `/tmp/gsh-check`) are mine and were removed after the runs.

## 6. Long-run test answers
- **Source:** the generation contract exists exactly once (the shared function); the CLI still consumes the canonical `RESERVED_CHILD_ENV` (untouched); the permission floor and ignore verdicts are pinned by value, not substring.
- **Load:** the generation subshell is O(bytes) with 4 external processes; no hot-path change (the function runs at `up` only, same as the old blocks). The 5 executed tests add ~0.7s to the scoped suite (88 items in ~3.1s total).
- **Hostile:** non-empty corrupt secret kept (never auto-rotated); empty file regenerated; openssl-absent host exercised via PATH restriction; multi-item `--env` with a hostile later item and a hostile early item; exit-128 git misuse can no longer pass as a verdict.
- **Operability:** all four secret-bearing files under `$RUN` are 0600; `down` unchanged (still never touches meta/data — its guard test is untouched and green); rollback = revert of 6dfc304 (additive lines + one behavior-preserving extraction; no history rewrite).
- **Reversal:** proven by execution, not assertion — the R-W1-001 chmod deletion and all four mutants turned their locks RED in the /tmp workspace; reverting the whole commit restores the pre-improvement tree exactly.

## 7. Residual risks and what the delta reviewer should check
1. **The generation-function refactor is the one behavioral-looking diff.** Check `scripts/test-env.sh` lines 155-173 vs the old inline blocks: identical guard/generation/chmod, called from the same position. The manual subshell exercise (§2) plus the executed tests are the evidence.
2. **The openssl-path tests skip on an openssl-less host** (honest skip with the fallback test covering that machine); on CI hosts with openssl they run. The fallback test never skips for openssl (absence is the point) and hard-asserts head/od/tr/chmod presence — a POSIX host without those fails loudly rather than silently degrading.
3. **Placement asserts use `section.index(...)`** (raises on absence — loud, consistent with house style); the seam-fragility NIT (R-W1-004/106) is deferred and unchanged.
4. **Not addressed (out of brief, for the record):** TREV P2-5 (.env presence pin), P2-6 (nested credentials.json probe), P2-7/P3-9/P3-10 (observe-door parity mirrors, byte-parity lock), the RecorderCore belt (ORCH-deferred to W2-DEEP-02), uv.lock locking (T-202 scope).
- COMMS last line read before finishing: `[2026-12-15T15:11:05Z] W1-IMPR-01 -> ORCH | START | T-IMPR-1 | …` (no new peer lines since; re-read immediately before the docs commit).
