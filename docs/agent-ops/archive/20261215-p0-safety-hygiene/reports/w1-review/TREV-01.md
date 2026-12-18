<!-- ORCH-DIGEST:START -->
agent: W1-TREV-01 | scope: wave 1 tests (diff 660711b..ed4b5d1: T-101 record-door parity tests, T-102 hygiene-trio tests: gitignore lock, npm pin lock, garage secrets shape lock) | verdict: APPROVE-WITH-CHANGES
tests_reviewed: 77 items across 4 files (66 new in range: 25 recorder + 23 conventions + 6 ci + 12 deployment; 11 pre-existing recorder items re-read as context) | fail-before/pass-after confirmed: 55 / reasoned: 0 / not-possible: 0 (11 further new tests are green-before guards by design — verified green at 660711b, not fail-first material)
findings: BLOCKER 0 | MAJOR 0 | MINOR 3 | NIT 4
flaky_suspects: none (3 consecutive runs per file, identical counts: recorder 36/36/36, conventions 23/23/23, ci 6/6/6, deployment 12/12/12, all green)
missing_edge_cases: P1 2 | P2 5 | P3 3
mutation_survivors: 4 proven (+ 3 reasoned-weak) of ~20 plausible bugs named; 11 of 15 executed mutations caught
changed_behavior_without_tests: none (every production change in range is pinned: record refusal → 25 items; gitignore patterns+untrack → 23; npm pin → 6; garage secrets → 12)
confidence: high (every fail-before claim re-verified by my own reversal runs — pre-fix source via git-archive+PYTHONPATH, pre-fix tree via /tmp clone at 660711b; 15 mutations executed for real; 12 test runs compared for flakiness)
<!-- ORCH-DIGEST:END -->

# Test quality review — W1-TREV-01 (independent, read-only)

## 0. Method

Binding method per `docs/agent-ops/archive/20261215-p0-safety-hygiene/templates/review-tests.md`. I read all four test files in full plus the production code they pin (`src/paa/cli/record.py` refusal block, `.gitignore`, `.github/workflows/eval-integration.yml`, `scripts/test-env.sh` garage block), the observe-door parity reference (`tests/observe/test_cli.py:113-129`), `RESERVED_CHILD_ENV` (`src/paa/sandbox/base.py`, 19 names), and the implementer reports' RED-evidence sections. I am read-only on the shared tree: **every reversal and mutation below ran outside the shared tree** — pre-fix source came from `git archive 660711b` unpacked to `/tmp/trev-prefix` (imported via `PYTHONPATH`, verified byte-identical `sandbox/base.py` pre/post), and the pre-fix tree for the three shape locks came from `git clone` to `/tmp/trev-wk` checked out at `660711b` with the new test files copied in. No shared-tree file was modified at any point; all scratch state lives in `/tmp` and is abandoned there.

Evidence tags: `[RAN ... -> result]` for things I executed, `[VERIFIED path:line]` for things I read, `[REASONED]` for mutation analysis done from the diff/mechanism without execution.

## 1. Per test/suite assessment

"Asserts behavior?" = pins specific values/exit codes/file states vs merely not-throwing. "Fails without fix?" is my own reversal result, not the implementer's claim.

### tests/recorder/test_cli.py — record door (C7.3 / F-17-07), 25 new items

| Test (new items) | Asserts behavior? | Fails without fix? (my run) | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| `test_reserved_child_env_keys_are_refused` — 20 parametrized items (7 pinned byte-for-byte like observe + **13 derived from the imported `RESERVED_CHILD_ENV`**) | Yes — exit code **2** *and* refusal phrase `reserved child key` | **Yes — RED measured**: at pre-fix src all 20 fail. Note *how* they fail: `PATH=`-class cases got exit 2 for the wrong reason (`record refused: failed to start sandboxed session process`) and fail on the phrase assert; the rest got exit 0. The phrase assertion is load-bearing — an exit-code-only version of this test would have **passed** pre-fix | Yes — refusal fires before any sandbox/spawn; `-- true` never executes; isolated `PAA_HOME` fixture | No | The set-derivation is the best design in the wave: a name added to `RESERVED_CHILD_ENV` auto-generates a case here and in observe, so the CLI cannot grow a private "reserved" idea [VERIFIED tests/recorder/test_cli.py:259-274] |
| `test_a_mixed_case_reserved_key_is_refused` (`PaTh=`) | Yes — exit 2 + phrase | Yes — RED measured | Yes | No | Pins the case-fold; mutation M1 confirms teeth (§3) |
| `test_an_empty_env_key_is_refused` (`=value`) | Yes — exit 2 + `KEY=VAL` malformed message | Yes — RED measured | Yes | No | Distinguishes the two refusal classes (malformed vs reserved) |
| `test_the_reserved_key_refusal_prints_the_key_never_the_value` | Yes — `'PATH'` present, `/tmp/attacker` **absent** | Yes — RED measured | Yes | No | Secret-safe message discipline; mutation M3 confirms teeth |
| `test_a_whitespace_padded_key_passes_like_observe` (` PATH=…` → exit 0) | Yes — exit 0 | **No — green-before by design** (parity lock, not fail-first) | Yes — spawns real `python -c pass` | No | Parity verified honest: I ran observe with the same shape → exit 0; observe refuses `PATH=` → exit 2 [RAN]. Teeth proven by mutation M14 (a `strip()` over-refusal turns it RED) |
| `test_an_ordinary_env_key_still_passes` (`PAA_FOO=bar` → exit 0) | Yes — exit 0 | No — green-before by design (anti-over-refusal control) | Yes | No | The over-refusal half of the fix is pinned, not just the refusal half |

Pre-existing 11 items untouched and green (36 collected total, 11 of them pre-fix-era: crash path, JSON contract key-set pin, §6.2 eleven-label block, verify tamper, proxy refusal). The implementer's RED claim ("25 failed / 13 passed, 38 collected" at report §7a) reconciles exactly with my measurement: 23 committed RED + 2 temporarily-committed belt tests (later removed per ORCH deferral) = 25; 13 passed = 11 pre-existing + the 2 green-before controls. No bookkeeping discrepancy.

### tests/conventions/test_gitignore_hygiene.py — 23 items, all new

| Test | Asserts behavior? | Fails without fix? (my run) | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| `TestThePatternsArePresent` (7) | Yes — exact pattern strings in the real `.gitignore` | **Yes — 7 RED at 660711b** | Yes — reads the repo file | No | Exact-string lock; strips comments/blanks only |
| `TestThePatternsIgnoreSecrets` (11) | Yes — **behavior**: `git check-ignore -q` exit 0 per path in a scratch repo seeded with the repo's `.gitignore` | **Yes — 11 RED at 660711b** | Yes — throwaway repo; git config cut via `GIT_CONFIG_GLOBAL/SYSTEM=/devnull` + `GIT_CONFIG_NOSYSTEM=1` so host config (`core.ignorecase`, `core.excludesFile`) can't change verdicts | No | Representative set is well chosen: depth (nested/dir/id_rsa), parallel coverage siblings (`.coverage.host.1`), both credential filenames. `check-ignore` doesn't need the paths to exist, so no fixtures created |
| `TestWhatThePatternsDoNotCover` (2: `credentials/prod.json`, `ID_RSA`) | Yes — exit ≠ 0 | No — green-before by design (semantics lock) | Yes | No | **Honest.** Git's slashless patterns match one component case-sensitively at any depth, so these genuinely are NOT ignored by the plan's four patterns — verified by my broaden-mutation M5, where the lock fires the moment meaning changes. The implementer posted this as FINDING (Track B candidate) instead of quietly broadening: correct protocol |
| `TestTheControlGuards…::test_a_source_file_is_not_ignored` | Yes | No — green-before by design | Yes | No | Anti-over-broad control, but surface = one path (see R-W1-103) |
| `…::test_a_source_file_is_still_tracked` | Yes — `git ls-files` non-empty on real index | No — green-before | Reads real index (documented) | No | Tripwire for remove-and-re-add; fine |
| `TestTheCoverageBinaryIsUntracked::test_dot_coverage_is_not_tracked` | Yes — `git ls-files -- .coverage` empty | **Yes — RED at 660711b** (the binary was tracked there) | Reads real index (documented exception) | No | The one intentional non-isolated assertion, called out in the docstring — honest |

### tests/ci/test_eval_workflow_shape.py — 6 items, all new

| Test | Asserts behavior? | Fails without fix? (my run) | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| `test_the_install_is_pinned_to_exact_semver` | Yes — regex requires `npm install -g @anthropic-ai/claude-code@<3-component semver>` followed by space/EOL | **Yes — RED at 660711b** | Yes — raw file read (no yaml lib; matches how CI reads it) | No | Second `fullmatch` assert is dead code (R-W1-104) |
| `test_the_pinned_spec_is_the_locked_literal` | Yes — exact `@anthropic-ai/claude-code@2.1.333` present | **Yes — RED** | Yes | No | The immutability lock: silent bump → RED (mutation M8 proves) |
| `test_the_bare_unversioned_spec_is_absent` | Yes — negative-regex scan, zero drift occurrences | **Yes — RED** | Yes | No | Catches `@latest`, `@^2`, `@2.1` anywhere in the file; mutation M7 fires it |
| `test_the_pin_comment_names_the_date` | Yes — `# pinned YYYY-MM-DD` comment exists | **Yes — RED** | Yes | No | Presence only, not proximity (R-W1-107) |
| `test_the_workflow_stays_dispatch_only` | Yes — trigger + permission substrings | No — green-before guard | Yes | No | `contents: read` substring too weak (R-W1-102, mutation-proven) |
| `test_the_deferred_pip_install_site_is_untouched` | Yes — the floating pip line is still there | No — green-before guard | Yes | No | Correctly fences P-003/T-202 scope |

### tests/deployment/test_test_env_garage_shape.py — 12 items, all new

| Test | Asserts behavior? | Fails without fix? (my run) | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| `TestNoStaticGarageSecretLiterals` (2) | Yes — no 64-hex run / no committed token in the garage slice | **Yes — 2 RED at 660711b** | Yes — slice between seam markers; never executes the script | No | The 64-hex regex vs the `Secret key: [0-9a-f]{64}` grep-notation false-positive is correctly reasoned away (notation contains no 64-char run) [VERIFIED scripts/test-env.sh:245] |
| `test_generation_uses_openssl_with_an_urandom_fallback` | **Text-only** — literals present | **Yes — RED** | Yes | No | Asserts the *text* of the fallback, never its *output* — the wave's one real behavioral hole (R-W1-101) |
| `test_both_secret_files_are_write_once_guarded` | Yes — `[ ! -s "$RUN/…" ]` literal per file | **Yes — RED** | Yes | No | `-s` (non-empty) semantics correctly chosen and pinned; mutation M9 (inverted guard) fires it |
| `test_generated_files_get_restrictive_mode` | Yes — `chmod 600 "$RUN/…"` literal | **Yes — RED** | Yes | No | Mutation (644) fires it |
| `test_secret_files_live_in_the_run_dir` | Yes — `$RUN/…` paths | **Yes — RED** | Yes | No | Guards against secrets migrating into the repo tree |
| `TestTheHeredocCarriesPlaceholdersFilledBySed` (3) | Yes — placeholder literals, sed expressions, quoted `<<'EOF'` | **Yes — 2 RED** (quoted-heredoc green-before: old script already quoted) | Yes | No | Placeholder+sed pair-pin makes a swap mutation visible; quoted-heredoc pins the no-expansion property |
| `test_the_seaweed_block_is_untouched_and_out_of_scope` | Yes — static keys still present, slice disjoint | No — green-before scope guard | Yes | No | Track B decision recorded as a lock with a plan-deviation protocol — honest |
| `test_down_preserves_the_garage_data_dirs` | Yes — the write-once load-bearing invariant (`down` never wipes meta/data) | No — green-before scope guard | Yes | No | Mutation Mdown fires it — the invariant that justifies write-once is itself pinned |

## 2. Coverage of changed lines/branches, error paths, boundaries

- `src/paa/cli/record.py` +16 lines [VERIFIED diff]: the empty-key branch (exit 2 + `KEY=VAL`) and the reserved branch (exit 2 + phrase + key-name) are both covered for the fire path; the fall-through path (ordinary key) and the no-stricter-parity path (whitespace key) have controls. **Every one of the 19 names in `RESERVED_CHILD_ENV` is exercised** (7 explicit + 12 derived). Not covered: multi-item `--env` invocations (benign+reserved mixed, ordering, duplicate keys) — the loop is the fix's core structure and every committed case is single-item (P1-2).
- `.gitignore` +13 lines: all 7 new patterns presence-pinned and behavior-pinned (11 positive/2 negative/1 source control/tracked control). Pre-existing `.env` line is unpinned by the lock (P2-5). The untrack of `.coverage` is pinned.
- `.github/workflows/eval-integration.yml` (6 lines changed): the vendor install line is pinned 4 ways (shape regex, exact literal, negative scan, provenance comment); trigger surface and the deferred pip site are fenced. Permission *floor* is under-pinned (R-W1-102).
- `scripts/test-env.sh` (37 lines): the entire garage block is sliced and asserted (generation text, write-once guards, modes, run-dir placement, heredoc quoting, placeholders, sed, exports); SeaweedFS out-of-scope and `down`'s no-wipe invariant are locked. **Nothing is executed** — the block is asserted, not run, which is why the `/dev/urandom` fallback is a mutation survivor (R-W1-101).
- Error paths: the record-door tests pin two distinct refusal classes with distinct messages; the gitignore lock pins both ignored and *not*-ignored verdicts; the eval lock pins both presence and absence. Boundary cases: case-folding, empty key, whitespace key, empty-ish guard (`-s` vs `-e`), component-vs-slash matching, case sensitivity — all addressed.

## 3. Mutation thinking

15 mutations actually executed (all outside the shared tree); survivors marked ⚠. "Reasoned" = mechanism verified via an executed sibling mutation.

| # | Plausible bug | Caught? | By which test |
|---|---|---|---|
| M1 | Record door drops `.upper()` (exact-case reserved check) | ✅ RAN → 2 fail | `…refused[path=…]` + `test_a_mixed_case_reserved_key_is_refused` |
| M2 | Reserved-refusal exit code 2→1 | ✅ RAN → 22 fail | all 20 parametrized + mixed-case + secret-safe test (empty-key test correctly unaffected — different branch) |
| M3 | Refusal message echoes the value (secret leak) | ✅ RAN → 1 fail | `test_the_reserved_key_refusal_prints_the_key_never_the_value` |
| M4 | Refusal message loses key name / wording drift | ✅ REASONED | `reserved child key` phrase + `'PATH'` asserts |
| M5 | Empty-key check dropped (`=v` accepted) | ✅ REASONED (RED shown in reversal: pre-fix `=value` reached the sandbox) | `test_an_empty_env_key_is_refused` |
| M6 | CLI grows a local hardcoded reserved subset (drift from canonical set) | ✅ REASONED | the 13 set-derived parametrized cases (e.g. `TMPDIR`, `LD_AUDIT`) |
| M7 ⚠ | Over-refusal via normalization (`key.strip().upper()`) | ✅ RAN → 1 fail | `test_a_whitespace_padded_key_passes_like_observe` |
| M8 ⚠ | Multi-item `--env` loop regression (check only first/last item) | ❌ **not pinned** — every committed case is single-item | none — P1-2 |
| G1 | Pattern typo (`*.pemx`, `credential*.json`) | ✅ REASONED (mechanism = presence lock, RED-proven at 660711b) | `TestThePatternsArePresent` |
| G2 | Pattern removed (revert a line) | ✅ RAN → 19 fail at 660711b | presence + behavior + untrack tests |
| G3 | Broadened `credentials*.json`→`credentials*` (dir now swallowed) | ✅ RAN → 2 fail | `test_plan_pattern_is_present` + `test_path_is_not_ignored[credentials/prod.json]` |
| G4 | Case-insensitive broadening (`ID_RSA` swallowed) | ✅ REASONED (same mechanism as G3) | `test_path_is_not_ignored[ID_RSA]` |
| G5 | Over-broad `*.json` appended | ✅ RAN → 1 fail (incidentally, via `credentials/prod.json` becoming ignored) | `TestWhatThePatternsDoNotCover` |
| G6 ⚠ | Over-broad `*.lock` appended (`uv.lock` silently ignored) | ❌ RAN → 0 fail | none — R-W1-103 / P2-3 |
| G7 | `.coverage*` regressed to `.coverage` (parallel siblings return) | ✅ REASONED | presence exact-string + `test_path_is_ignored[.coverage.host.1]` |
| E1 | Pin removed (bare install returns) | ✅ RAN → 4 fail at 660711b | 4 vendor-step tests |
| E2 | `@latest`/`@stable` tag | ✅ RAN → 3 fail | pinned-semver + locked-literal + bare-absent |
| E3 | Range `@^2` / `@^2.1` | ✅ REASONED | same three (both regexes reject non-`@\d+\.\d+\.\d+` after the package name) |
| E4 | Two-component `@2.1` or prerelease `@2.1.333-beta` | ✅ REASONED | pinned-semver (`(?:\s|$)` boundary rejects both) |
| E5 | Silent version bump (2.1.333→2.1.334) | ✅ RAN → 1 fail | `test_the_pinned_spec_is_the_locked_literal` |
| E6 ⚠ | Permissions widened (`contents: write` added beside `read`) | ❌ RAN → 0 fail | none — R-W1-102 / P2-4 |
| E7 ⚠ | Pin-date comment moved/decoupled from the install line (regex matches anywhere) | ❌ REASONED | none — R-W1-107 |
| S1 | Write-once guard dropped or inverted (`[ -s`) | ✅ RAN → 1 fail (inverted) / RED at 660711b (dropped) | `test_both_secret_files_are_write_once_guarded` |
| S2 | `chmod 600` → `644`/dropped | ✅ RAN → 1 fail | `test_generated_files_get_restrictive_mode` |
| S3 | Placeholder renamed / sed swapped (`$PAA_ADMIN_TOKEN` filling the rpc placeholder) | ✅ REASONED | heredoc placeholder + sed literal pair-pin |
| S4 | Heredoc unquoted (`<<'EOF'` → `<<EOF`) | ✅ REASONED (literal green-before guard) | `test_the_heredoc_stays_quoted` |
| S5 | Exports dropped | ✅ RAN → RED at 660711b | `test_both_generated_values_are_exported` |
| S6 | `down` learns to wipe `garage-meta` (breaks write-once's premise) | ✅ RAN → 1 fail | `test_down_preserves_the_garage_data_dirs` |
| S7 ⚠ | `/dev/urandom` fallback emits wrong byte count (`head -c 16` → 32-hex rpc_secret) | ❌ RAN → 0 fail | none — R-W1-101 / P1-1 |
| S8 ⚠ | Fallback mangles hex (drops `tr -d ' \n'` → whitespace/newline-corrupted secret) | ❌ RAN → 0 fail | none — R-W1-101 / P1-1 |

**Survivor total: 4 proven (G6, E6, E7-reasoned, S7+S8 count as 2)** — precisely: G6, E6, S7, S8 proven by execution; E7 reasoned. Every survivor is a *behavioral* gap in an otherwise-text-pinned lock or a too-weak guard, not a missing production feature — no BLOCKER/MAJOR implications for the shipped fixes.

## 4. Flakiness evidence and test-suite health

[RAN 3× each file, venv python, `pytest <file> -q`]

| File | Run 1 | Run 2 | Run 3 |
|---|---|---|---|
| tests/recorder/test_cli.py | 36 passed | 36 passed | 36 passed |
| tests/conventions/test_gitignore_hygiene.py | 23 passed | 23 passed | 23 passed |
| tests/ci/test_eval_workflow_shape.py | 6 passed | 6 passed | 6 passed |
| tests/deployment/test_test_env_garage_shape.py | 12 passed | 12 passed | 12 passed |

Identical results and counts across all 12 runs. No sleeps, no network (scratch git repos are local; recorder tests spawn only local interpreters; shape locks read files), no order dependence (each test builds its own `tmp_path`/scratch repo; the two real-index assertions are read-only), no shared mutable state (the recorder fixture resets the settings cache per test). The isolation engineering in the gitignore file (cutting `GIT_CONFIG_GLOBAL`/`GIT_CONFIG_SYSTEM`/`GIT_CONFIG_NOSYSTEM`) is exemplary — verdicts depend only on pattern text, not host config.

## 5. Findings (R-W1-1nn)

- **R-W1-101 | MINOR | The garage `/dev/urandom` fallback is asserted as text, never executed — a mangled fallback ships green.** [RAN two mutations on a /tmp copy of `scripts/test-env.sh` → `pytest tests/deployment/test_test_env_garage_shape.py` 0 failures both times]: (a) `head -c 32` → `head -c 16` yields a 32-hex `rpc_secret` where Garage expects 64; (b) dropping `| tr -d ' \n'` yields a whitespace/newline-corrupted secret. Both sail through all 12 tests (`tests/deployment/test_test_env_garage_shape.py:103-114` asserts only literals). The openssl path has the same exposure in principle. Fix = P1-1 behavior test.
- **R-W1-102 | MINOR | The eval workflow's permission-floor guard is a substring check that cannot fail on widening.** `assert "contents: read" in text` (`tests/ci/test_eval_workflow_shape.py:119`) [RAN mutation adding `contents: write` beside it → 6/6 pass]. A set-equality of `contents:` tokens (or a negative `contents: write` assert) closes it.
- **R-W1-103 | MINOR | The gitignore over-broad-pattern control is one source path.** The control pins only `src/paa/config.py`; [RAN mutation appending `*.lock` → 23/23 pass] so `uv.lock` (or any non-credential, non-py, non-json file) could be silently swallowed. An appended `*.json` *is* caught — but only incidentally, via `credentials/prod.json` becoming ignored. Two more control paths make the class impossible (P2-3).
- **R-W1-104 | NIT | Dead assertion in the pin-shape test.** `re.fullmatch(r"\d+\.\d+\.\d+", match.group(1))` (`tests/ci/test_eval_workflow_shape.py:71`) can never fail — group(1) is captured by exactly that pattern. Harmless noise that implies a check it does not perform.
- **R-W1-105 | NIT | `check-ignore` exit-code laxity.** The not-ignored locks assert `returncode != 0`; git misuse (exit 128) would also satisfy them, silently passing a broken invocation as "not ignored". Pin `== 1` for the honest verdict.
- **R-W1-106 | NIT | Garage slice-by-seam fragility.** `_garage_section()`/`_down_section()` locate slices via `text.index(seam)`; a future duplicate of the 9020-guard string (e.g. in a comment) silently re-slices and weakens every garage lock without an error. A missing seam fails loudly (ValueError) — the risk is only the silent re-slice direction.
- **R-W1-107 | NIT | Pin-date comment proximity unpinned.** `PIN_DATE_COMMENT` matches `# pinned YYYY-MM-DD` anywhere in the file; the provenance could drift away from the install line it governs.

Positive notes for the record (no IDs): the set-derived parametrization (auto-trips on `RESERVED_CHILD_ENV` growth) [VERIFIED tests/recorder/test_cli.py:259-274]; the secret-safe message test; parity-not-stricter discipline with the over-refusal control; honest `NOT_COVERED` locks with an explicit plan-deviation protocol instead of silent broadening; the quoted-heredoc and `down`-no-wipe invariants pinned; record/observe refusal wording verified byte-identical [VERIFIED src/paa/cli/observe.py:171-173 vs src/paa/cli/record.py:166-169].

## 6. Missing edge cases and tests (prioritized P1/P2/P3 with ready-to-write sketches)

**P1-1 — Execute the garage secret generation (fallback correctness + write-once across simulated re-up).** Converts survivors S7/S8 into caught. Extract the generation block (the two `if [ ! -s … ]` groups) into a temp script with `RUN=$(mktemp -d)`; run it twice.
```python
def test_generated_secret_behavior(tmp_path):
    run = tmp_path / "run"; run.mkdir()
    block = _garage_section()
    gen = "\n".join(l for l in block.splitlines()
                    if "garage.rpc_secret" in l or "garage.admin_token" in l
                    or "openssl rand" in l or "urandom" in l or "chmod 600" in l
                    or l.strip().startswith("if [ ! -s") or l.strip() == "fi")
    script = f'RUN="{run}"\nPGBIN=\n{gen}\n'
    env = dict(os.environ, PATH="/usr/bin:/bin")  # openssl present
    subprocess.run(["bash", "-c", script], check=True, env=env)
    rpc = (run / "garage.rpc_secret").read_text().strip()
    tok = (run / "garage.admin_token").read_text().strip()
    assert re.fullmatch(r"[0-9a-f]{64}", rpc)      # 32 bytes -> 64 hex
    assert re.fullmatch(r"[0-9a-f]{48}", tok)      # 24 bytes -> 48 hex
    assert oct(os.stat(run / "garage.rpc_secret").st_mode & 0o777) == "0o600"
    first = rpc
    subprocess.run(["bash", "-c", script], check=True, env=env)  # simulated re-up
    assert (run / "garage.rpc_secret").read_text().strip() == first  # write-once
```
(and the same harness with a PATH shim that hides `openssl` to execute the urandom fallback — asserting the 64/48-hex fullmatch there is exactly what S7/S8 break today.)

**P1-2 — Multi-item `--env` invocations through the record door.** Guards the loop, not just single items.
```python
@pytest.mark.parametrize("items", [
    ["FOO=1", "PATH=/tmp/attacker"],        # benign then reserved
    ["PATH=/tmp/attacker", "FOO=1"],        # reserved then benign (refusal still fires)
    ["LD_PRELOAD=/e.so", "LD_LIBRARY_PATH=/e"],  # two reserved
])
def test_a_reserved_key_is_refused_among_many(self, items):
    result = runner.invoke(app, ["record", "run", *sum([["--env", i] for i in items], []), "--", "true"])
    assert result.exit_code == 2
    assert "reserved child key" in result.output
```
Also worth a P3 rider in the same sketch: duplicate keys (`A=1`, `A=2` — later wins) and empty value (`KEY=` passes) pinned explicitly.

**P2-3 — Widen the gitignore control set** (kills the `*.lock` survivor): add `uv.lock`, `pyproject.toml`, `package.json` to a `NEVER_IGNORED_CONTROLS` tuple parametrized over `check-ignore … != 0` (and keep `src/paa/config.py` tracked via `ls-files`).

**P2-4 — Permission-floor set-equality** (kills the `contents: write` survivor): `assert re.findall(r"contents:\s*(\S+)", text) == ["read"]` in the dispatch-only guard, so any additional/stronger token fails.

**P2-5 — Pin `.env`.** It is line 9 of `.gitignore` and the single most classic secrets filename, yet the hygiene lock does not mention it: add `.env` to a presence list and `"env"`-style MUST_IGNORE probe (one line each).

**P2-6 — Nested credential file at depth for the credentials pattern.** `MUST_IGNORE` has `nested/dir/id_rsa` but no nested `credentials.json`; adding `nested/dir/credentials.json` (green today — component matching) documents the same semantics for the second pattern and blocks a future "anchor the pattern with a slash" regression that would silently drop depth coverage.

**P2-7 — Mirror the whitespace-parity test on the observe door.** Only the record door pins `' PATH=…' → exit 0`; observe's identical behavior is pinned nowhere, so a future `strip()` on observe would silently diverge the doors the wave just aligned. One parametrized copy in `tests/observe/test_cli.py`.

**P3-8 — Pin duplicate-key and empty-value semantics** (see P1-2 rider): `--env A=1 --env A=2` later-wins; `--env KEY=` passes with an empty value.

**P3-9 — Pin the trailing-space key shape** (`'PATH =…'`): the parity gap documented today covers leading space only; whatever both doors actually do with `' PATH '`-class keys should be pinned identically on both doors (same sketch shape as P2-7).

**P3-10 — Byte-parity lock between the two refusal texts** (a shared-constant import or literal-equality assert), so the "byte-identical" comment in `record.py:160` stays enforced rather than aspirational.

## 7. What I could not verify

- **The npm fence-age rule** (2.1.333 published ≥ 2 weeks before the 2026-12-15 pin date; 2.1.334 excluded at 13d19h): requires the live registry. The implementer's registry timestamps are taken on trust; no offline test can enforce this rule — it is procedural by nature (noted in the test docstring's bump procedure). This is the one property of P0-4 with no mechanical lock, and none is possible offline.
- **Full-suite health beyond these four files**: the gate's 7171-passed run is the orchestrator's evidence; I ran only the reviewed files (12 runs) plus reversal/mutation scopes.
- **The deferred RecorderCore belt (Option B)**: out of my scope; I verified only that the committed test file contains no belt test (per the ORCH deferral) and that the file compiles/passes.
- **`od`-fallback behavior on an openssl-less host**: covered by P1-1's sketch, which I did not execute end-to-end myself (my mutation evidence is from text mutants, not host simulations).

---
*Review context: read COMMS.md from the last WAVE-START through `[2026-12-15T14:50:13Z] ORCH -> ALL | DECISION | WAVE-1-REVIEW` (last line read). All scratch artifacts in `/tmp/trev-*` are abandoned; the shared tree was never modified.*
