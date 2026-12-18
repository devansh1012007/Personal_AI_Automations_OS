<!-- ORCH-DIGEST:START -->
agent: W1-REV-01 | scope: wave 1 cluster (T-101 P0-5, T-102 P0-2/P0-4/P0-8, T-103 P0-6) | verdict: APPROVE-WITH-CHANGES
findings: BLOCKER 0 | MAJOR 0 | MINOR 3 | NIT 2
claims_audit: 50 claims checked / 0 unsupported or false (2 prose overclaims recorded as MINOR findings R-W1-002/R-W1-003)
band_aids_found: none
top_3_risks: (1) F-17-07 closed at the operator door only — RecorderCore belt deferred to the W2-DEEP-02 runner-merge task, so the eval-runner PYTHONPATH seam and thread-engine child_env remain unguarded programmatically; (2) assembled /tmp test-env secret material (garage.toml, garage-key.txt) is umask-permissioned, not 0600; (3) the plan's gitignore patterns are component-level + case-sensitive — `credentials/`-directory layouts and `ID_RSA`-style uppercase names are NOT covered (documented, not silent).
optimizations: DO-NOW 1 | DO-LATER 2 | NOT-WORTH-IT 1
reversal_check: done (per-commit revert restores baseline; every lock turns red on revert by construction — verified GREEN twice + regex/slice construction read)
confidence: high (blind pass first; every load-bearing claim re-derived from code, git ancestry, live CLI probes, and a fresh npm-registry query; scoped tests run twice, identical)
<!-- ORCH-DIGEST:END -->

# Code review — W1-REV-01 (independent, wave 1)

## 0. Method (diff range, files read, commands; blind pass first)

- Diff: `git diff 660711b..ed4b5d1 -- . ':!docs/agent-ops'` (12 files, +701/−11) plus the T-103 doc diff (`docs/Audit`, `docs/plans`, 3 files). Branch `ops/20261215-p0-safety-hygiene`, clean tree, HEAD `a31d00f` (gate record commit; review scope ends at `ed4b5d1`).
- Read in full before any implementer report: the diff; `src/paa/cli/record.py` (whole file); `src/paa/cli/observe.py` parity region; `src/paa/sandbox/base.py` (`RESERVED_CHILD_ENV`, `build_child_env`); `src/paa/recorder/core.py` merge site (~:291); `scripts/test-env.sh` (whole file); `.github/workflows/eval-integration.yml`; `.gitignore`; all four new/changed test files; plan §2 items P0-2/P0-4/P0-5/P0-8 + acceptance; `gates/gate-w1-1.md`.
- Independent evidence commands run (read-only unless noted): scoped pytest (the 7 listed files) **twice** — identical green both runs (170 tests); `ruff` + `mypy` on changed files — clean; `git ls-files -i -c --exclude-standard` → **empty**; pattern regex over `git ls-files -c` → no tracked file matches any new ignore pattern; `bash -n scripts/test-env.sh` → 0; live CLI probes via the venv `paa` binary (see §5); `git diff 660711b..ed4b5d1 -- src/paa/recorder/core.py` → 0 lines (belt revert is real); `npm view @anthropic-ai/claude-code time/dist-tags` (fresh registry query); commit/ancestry checks for every cited SHA (`adb5e81`, `e000368`, `3d74f34`, `a230b30`, `ec04c6f`, `7ebca7f`, `git merge-base --is-ancestor` ×2).

## 1. Blind-pass findings (before reading implementer reports)

1. The record-door refusal is **byte-identical to observe for every reserved key** — verified with an actual `diff` of the two doors' outputs for `PATH=/tmp/x` (IDENTICAL BYTES), including case-folded and lowercase keys, exit 2 both.
2. The empty-key shape `=value` **diverges**: observe prints `--env refuses reserved child key ''` (its `not key or` combined guard at `observe.py:169`), record prints `--env expects KEY=VAL, got '=value'` (`record.py:156-158`). Same exit code, different message. The record.py comment ("The observe door's refusal, byte-identical") and the new test docstring ("the doors stay identical on every shape") both overclaim for this one input class → **R-W1-002**.
3. `scripts/test-env.sh` chmods the two secret *source* files to 0600 but the assembled `garage.toml` — which after sed **contains both secrets** — is created with umask-default perms (typically 0644) under a 0755 `/tmp/paa-test-env`; `garage-key.txt` (S3 secret key, pre-existing shape) likewise → **R-W1-001**.
4. The `-s` guard comment says "an empty/corrupt file is repaired" — only *empty/missing* files are repaired; a non-empty corrupt file is kept (the safer direction: never rotate against persisted meta) → comment overclaim → **R-W1-003**.
5. The npm pin claims (2.1.333 published 2026-11-30T19:04:51Z; 2.1.334 published 2026-12-01T18:55:49Z) — re-verified against the live registry: **exact match**; at pin time 2.1.333 is 14d19h old and is the newest ≥2-weeks version; dist-tags `latest 2.1.347 / stable 2.1.345` confirm the bare spec was chasing a moving tag.
6. `.gitignore` rider: no tracked file newly matches (`git ls-files -i -c --exclude-standard` empty; regex over the tracked list empty); `.coverage` untracked with the file-shape claim (122,880 bytes) matching `e000368`'s diff; nothing in workflows/pyproject/scripts consumes a committed `.coverage`.
7. Belt: `git diff 660711b..ed4b5d1 -- src/paa/recorder/core.py` is 0 lines — the reverted rider left no residue, and no landed change depends on it. No regression from the removal (it never shipped); the residual programmatic surface is a risk note, not a diff defect.
8. The garage shape test's `STATIC_64HEX` regex cannot false-positive on the block's own grep notation (`Secret key: [0-9a-f]{64}`, `GK[0-9a-f]{24}`, `^[0-9a-f]{16}`) — checked character-by-character; no 64-hex run exists in those literals.
9. The record parity test's cross-reference is accurate: `tests/observe/test_cli.py:120-129` is exactly the five-assignment parametrize block it claims to mirror.

## 2. Claims audit

| Implementer claim | Verified? | Evidence / finding |
|---|---|---|
| IMPL-01: record `--env` accepted reserved keys pre-fix; flows caller-wins through `core.py:291` → `build_child_env` (`base.py:756`) | ✓ | code read at all three sites; `env.update(spec.env)` confirmed caller-wins |
| IMPL-01: landed refusal is byte-identical to observe for reserved keys | ✓ | live probe + byte `diff` of both doors' output → identical; exit 2 both |
| IMPL-01: 25 tests added (20 parametrized: 7 explicit + 13 set-derived; 5 singles) | ✓ | file read; 19-name set counted; 19−6 excluded = 13; total matches gate's +66 with IMPL-02's 41 |
| IMPL-01: belt cannot land green — eval runner feeds `PYTHONPATH` seam through `RecorderCore.record` | ✓ | `tests/evals/conftest.py:38-52` `src_on_path()` returns `{"PYTHONPATH": …}`; `runner.py:641-656` merges it into `RecorderCore.record(..., child_env=env, …)`; `runner.py:675-680` `except PaaError` converts the belt's refusal into a scored `refused` row — the cited RED mechanism is real by construction |
| IMPL-01: core.py reverted, byte-identical to baseline | ✓ | `git diff 660711b..ed4b5d1 -- src/paa/recorder/core.py` → empty |
| IMPL-01: thread-engine bindings ship only `PAA_THREAD_*` env | ✓ | `thread/harness.py:96-106` `_fake_env` read |
| IMPL-01: refusal prints key, never value | ✓ | live probe: `/tmp/attacker` absent from output; code interpolates `{key!r}` only |
| IMPL-01 §9: empty-key divergence disclosed (brief mapping followed over observe's incidental shape) | ✓ | report §9 states it plainly; the code comment itself still overclaims → R-W1-002 |
| IMPL-02: RED counts (19F/4P, 4F/2P, 9F/3P) and GREEN (23/6/12) | ✓ | GREEN reproduced twice in this review; RED shapes consistent with the locked assertions' construction; gate +66 arithmetic reconciles |
| IMPL-02: no tracked file newly ignored | ✓ | `git ls-files -i -c --exclude-standard` → empty; pattern regex over tracked list → none |
| IMPL-02: `credentials/prod.json` and `ID_RSA` are NOT ignored (investigation's expectation corrected) | ✓ | independently correct git semantics (slashless patterns match one component; case-sensitive on Linux); the repo's own `TestWhatThePatternsDoNotCover` passed twice; correcting a wrong assumption is standing-orders duty, not a weakening |
| IMPL-02: npm dates/dist-tags and the 2.1.333-vs-2.1.334 boundary call | ✓ | fresh registry query: dates exact to the second; `latest 2.1.347`, `stable 2.1.345`; 2.1.333 is the newest version ≥14d at implementation time |
| IMPL-02: pin is immune to `@range`/tag/bare regression; un-pinning fails the suite | ✓ | regex construction read: bare/ranged spec trips `BARE_OR_RANGED_SPEC`; a prerelease suffix (`@2.1.333-beta`) trips `PINNED_INSTALL`'s `(?:\s|$)`; flag reordering or a different installer also loses the pinned-install match |
| IMPL-02: 2.1.333 satisfies the adapter's declared range | ✓ | `harnesses.py:497` `version_range=">=0.2.0,<99.0.0"` |
| IMPL-02: write-once preserves restart-with-persisted-data; idempotent up-while-running | ✓ | traced: generation sits *inside* the 9020 port guard; `down` (read in full) never touches garage-meta/garage-data or the secret files; second `up` reuses files (`[ ! -s ]`), rewrites toml from the same secret; the shape test locks `down`'s promise |
| IMPL-02: openssl→urandom fallback yields 64 lowercase hex; sed-safe (hex-only secrets cannot inject `|`/`&`) | ✓ | fallback pipeline inspected; both generation paths produce hex-only strings, so the `sed` substitution is injection-free |
| IMPL-02: `-s` "repairs empty/corrupt files" | ✗ (prose) | only empty/missing is repaired; non-empty corrupt is kept — safer behavior, wrong comment → R-W1-003 |
| IMPL-02: redis/seaweed blocks byte-identical | ✓ | full diff read: all hunks confined to the garage block (script lines 182-235) |
| IMPL-03: dead citation fix target exists; successor pre-agreed (H-1) | ✓ | `docs/plans/2026-11-21-next-spec-2.md` exists; `git show 7ebca7f` = exactly 3 files, 6 insertions/6 deletions (in-place, no reflow) |
| IMPL-03: "all five wave gates merged (PRs #12–#17); close-out PR #18; final state `3d74f34`, ruff 0 / mypy 0 (267) / pytest exit 0" | ✓ | SUMMARY.md headline + gate table (:30-37) + :39 verbatim; `3d74f34` = merge of #17; #18 merge in `git log --merges` |
| IMPL-03 register row 30 (T-011 action, PR #16, green #16/#17, A-010 named-skip, trusted-checkout residual) | ✓ | SUMMARY.md:20, :36-37, :44, :50, :56, :70 all support it; CI greenness itself rides on the EVRT record (noted in §9 below) |
| IMPL-03 register row 31 (12-task corpus 5+7, `measured.*` excluded from scoring hash, 3 harnesses, PR #13/#14, opt-in job unevaluated) | ✓ | ancestry checks re-run: `ec04c6f ∈ 84bbb2c (#14)` TRUE, `1fa4e91 ∈ 7436769 (#13)` TRUE; `ls evals/tasks | wc -l` → 12; 3 adapter files; harnesses.py registry = 2 fakes + claude-code; workflow is dispatch-only |
| IMPL-03 register row 37 (substrate delivered, G1 run PENDING, operator-gated by design) | ✓ | SUMMARY.md:8, :73; row deliberately NOT flipped to delivered (honest) |
| IMPL-03 line 9 (README fixed by `adb5e81` 2026-12-15; ROADMAP/VISION still stale) | ✓ | `adb5e81` dated Dec 15 2026, README hunk removes the F-23-01 sentence (shown in `git show`); `rg "No ACP server" README.md` → absent; ROADMAP:28-55 and VISION:191/:231 still carry the stale wording |

Unsupported or false claims: **0**. Two prose overclaims are recorded as findings (R-W1-002, R-W1-003) — in each case the underlying behavior is correct/safe and the implementer's own report discloses the nuance; only the committed code comment / test docstring text overstates it.

## 3. Long-run test (independent answers)

- **Source:** the refusal consumes the canonical `RESERVED_CHILD_ENV` (no local copy, no alias), so a set change trips record and observe tests simultaneously; the parity test derives 13 names from the imported set instead of hardcoding them; the pin test locks the literal + a pin-date comment, so a bump is a reviewed three-line commit. Strong.
- **Load:** parse-loop check is O(items) against a 19-name frozenset, before settings/sandbox construction; no new I/O on any hot path; test-env write-once makes N `up` invocations generate each file at most once (second run byte-identical — same conclusion as IMPL-02's smoke harness, derived independently from the guard logic).
- **Hostile:** live-probed `PATH=`, `path=`, `PaTh=`, `=v`, `TMPDIR=`, `LD_PRELOAD=` (empty value), `FOO=1 --env PATH=x` (repeated, refusal on the reserved one), unicode key `ünicode=vàl` (passes — identical fold semantics to observe), 100 KB value (passes), ` PATH=` padded (passes — observe parity, inert ` PATH` dict key cannot override the real `PATH`), ordinary `PAA_FOO=bar` (passes). All shapes match the pinned contract; no over-refusal, no bypass found at the door.
- **Operability:** refusals are clean console messages + exit 2 with no artifacts written (they precede `_run()`); test-env restart-with-persisted-data invariant holds (secret files and meta dirs both survive `down`; regeneration impossible while the file is non-empty); the two kept-and-fixed exports are inert but truthful.
- **Reversal:** per-commit revert restores the baseline exactly (all changes are additive lines or one-line substitutions); each lock turns red on revert by construction (presence tests read the live files; the pin regexes lose their match; the write-once/literal assertions fail on the old script text; `.coverage` re-add fails the untrack test). Verified GREEN-side twice rather than by destructive RED re-runs (read-only discipline; RED evidence in the reports is consistent and reproducible).

## 4. Findings

### R-W1-001 [MINOR] Assembled test-env secret files are not 0600 — `garage.toml` (and `garage-key.txt`) carry the generated secrets at umask perms
- Location: `scripts/test-env.sh:206-227` (toml written + sed-filled), `:241-246` (`garage-key.txt`); contrast `:196`, `:202` (source files chmod 600).
- Evidence: the source secret files get `chmod 600`, but after sed the toml contains `rpc_secret = "<64-hex>"` and `admin_token = "<48-hex>"`, and is created by `cat >` under the operator's umask (typically 0644) inside a 0755 `/tmp/paa-test-env`. `garage-key.txt` (S3 secret key) has no chmod at all.
- Why it matters: on a multi-user host, any local user can read both Garage credentials from the assembled file — partially defeating the fix's own hygiene intent. Not a regression (the old toml had the same perms with committed literals), but the fix stopped one file short.
- Recommended fix (DO-NOW, one line): after the sed, `chmod 600 "$RUN/garage.toml"` (and `chmod 600 "$RUN/garage-key.txt"` after the key create), or set `umask 077` at script top.

### R-W1-002 [MINOR] Parity overclaim in the committed comment/docstring for the empty-key shape
- Location: `src/paa/cli/record.py:160` ("The observe door's refusal, byte-identical (F-17-07)"); `tests/recorder/test_cli.py` (`test_a_whitespace_padded_key_passes_like_observe` docstring: "the doors stay identical on every shape").
- Evidence: for `=value` the doors differ — observe prints `--env refuses reserved child key ''` (`observe.py:169` combined guard), record prints `--env expects KEY=VAL, got '=value'` (`record.py:156-158`). Exit 2 both. For every actual reserved key the outputs are byte-identical (verified by `diff` of live output).
- Why it matters: the next reader of the code (not the report) will believe full behavioral parity including empty keys; the "every shape" phrasing is falsifiable by one probe. The implementer disclosed this in report §9 and chose the more accurate message — the choice is right, the committed wording is not.
- Recommended fix: one clause in the record.py comment ("empty key keeps the malformed-KEY=VAL refusal — observe's combined guard prints the reserved wording there; deliberate divergence, IMPL-01 report §9") or narrow the test docstring to "identical on every reserved-key shape".

### R-W1-003 [MINOR] test-env comment overclaims the `-s` guard's repair semantics ("empty/corrupt file is repaired")
- Location: `scripts/test-env.sh:188-189` (comment) vs `:192`, `:198` (behavior).
- Evidence: `[ ! -s file ]` repairs only missing/empty files. A non-empty corrupt/truncated file (interrupted write, ENOSPC) is kept and fed to the toml as-is — which is the *correct* direction (never regenerate against a persisted meta dir; garage then fails loudly rather than silently mismatching), but the comment promises repair it does not do.
- Why it matters: an operator who finds a truncated secret file after a failed host will expect auto-repair per the comment and may mis-diagnose the resulting garage startup failure; worse, hand-deleting the "corrupt" file to force repair is exactly the regenerate-against-persisted-meta break the design exists to prevent.
- Recommended fix: reword to "an empty or missing file is repaired; a non-empty file is never touched, even if corrupt — regeneration against the persisted meta dir is the worse failure."

### R-W1-004 [NIT] Shape-test seam slicing uses first-occurrence `text.index`
- Location: `tests/deployment/test_test_env_garage_shape.py` (`_garage_section`, `_seaweed_section`, `_down_section`).
- Evidence: a future duplicate of a seam marker earlier in `test-env.sh` would silently re-slice the asserted region (markers currently occur once each — verified).
- Why it matters: the lock's guarantees are only as good as the slice; a mis-slice would assert the wrong text and could go green while the real block drifts.
- Recommended fix: assert each marker's occurrence count (`text.count(marker) == 1`) once per module, or slice by regex with anchored context. Same trait exists in the house pattern it mirrors (`test_test_env_redis.py`), so this is a shared-family improvement, not a defect introduced here.

### R-W1-005 [NIT] Pin test accepts a prerelease suffix in the *locked-literal* and *lookahead* assertions
- Location: `tests/ci/test_eval_workflow_shape.py` (`BARE_OR_RANGED_SPEC` lookahead, `PINNED_SPEC` substring check).
- Evidence: `@anthropic-ai/claude-code@2.1.333-beta` would pass `test_the_pinned_spec_is_the_locked_literal` (substring) and `test_the_bare_unversioned_spec_is_absent` (lookahead matches the `@2.1.333` prefix) — but still fails `test_the_install_is_pinned_to_exact_semver` (`(?:\s|$)`), so the suite as a whole cannot go green with a prerelease pin. No exploitable hole; noting the redundancy boundary.
- Recommended fix: none required; if tightening, make the lookahead `(?!@\d+\.\d+\.\d+(?:[^\s]|$))`-shaped or anchor `PINNED_SPEC` to the install line only.

## 5. Attempts to break it (all survived)

- **Reserved-key parity:** byte-`diff` of observe vs record output for `PATH=/tmp/x` → identical; case variants `path`/`PaTh` refused with identical wording; `TMPDIR`, `LD_PRELOAD=` (empty value) refused; repeated `--env FOO=1 --env PATH=x` refuses at the reserved item; unicode key and 100 KB value pass exactly as observe's semantics dictate; ` PATH=` padded passes with an inert ` PATH` child-env key (cannot override the real `PATH` built by `build_child_env`).
- **Door-bypass hunt:** no other user-facing path feeds `child_env` from CLI flags; the two other `RecorderCore.record` callers (`thread/engine.py:456`, `evals/runner.py:651`) are internal/trusted, their env sources read (`PAA_THREAD_*` markers; the documented eval `PYTHONPATH` seam) — the deferral decision covers them, recorded in ledger :66 and COMMS DECISION 14:50:13Z.
- **gitignore:** `git ls-files -i -c --exclude-standard` → empty; regex over all tracked paths against every new pattern → no match; `credentials/prod.json` / `ID_RSA` non-coverage independently confirmed; `src/paa/config.py` control green. No tracked file is newly ignored, no source file swallowed.
- **Pin regression:** read the three assertions against adversarial spec shapes (bare, `@latest`, `@^2.1`, `@2.1`, `@2.1.333-beta`, reordered flags, different installer) — every un-pin shape fails at least one assertion.
- **Write-once invariants:** traced both invariants through the script end-to-end (restart-with-persisted-data: secrets + meta survive `down`; idempotent-up-while-running: whole block skipped under the port guard); tried the hostile cases in prose — truncated non-empty secret (kept, garage fails loudly — safe direction, see R-W1-003), missing openssl (redirect creates an empty file which the fallback immediately overwrites; final file correct), sed injection via secret content (impossible: both generation paths emit hex only).
- **Band-aid hunt:** no swallowed errors (refusals raise cleanly; no bare except added), no weakened tests (the one deviation from the investigation's expectations — NOT_COVERED — is evidence-driven correction of a wrong assumption, locked with a docstring and a plan-deviation note), no suppressed types (mypy clean without new ignores), no single-call-site fix pretending to be systemic (the belt's absence is escalated with RED evidence, decided by ORCH, and ledger-recorded — the opposite of a quiet band-aid).

## 6. Dimension checklist

Source ✓ (canonical-set import, set-derived tests, registry-provenance comment) · Load ✓ (O(items), no hot-path I/O, N-up stable) · Hostile ✓ (11 probe shapes, all as pinned) · Operability ✓ (clean exit-2 doors, restart invariant holds, rollback = revert) · Reversal ✓ (additive diff, locks red on revert, no history rewrite) · Ownership ✓ (12/12 changed files match `ownership/W1.tsv`; no cross-agent file touched) · Determinism ✓ (scoped suite run twice, identical; scratch-repo git config isolated).

## 7. Optimization and simplification opportunities

- **DO NOW (1):** R-W1-001's one-line `chmod 600` for the assembled toml (+ key.txt) — closes the only real exposure the wave left open.
- **DO LATER (2):** land the RecorderCore belt inside the W2-DEEP-02 runner-merge design (already ORCH-decided; ready-made guard+tests live in IMPL-01 §12.2); add seam-count asserts to the shape-test family (R-W1-004).
- **NOT WORTH IT (1):** switching `.upper()` → `.casefold()` for the reserved check — behavior is already identical across both doors for every ASCII reserved name, and the parity contract with observe is worth more than a theoretical Unicode fold edge.

## 8. Cross-agent / cross-task interactions observed

- T-101's escalation is the wave's best interaction signal: the belt blessed in W0 collided with T-007's eval seam; instead of a local exemption (which would have been a band-aid), it was escalated with verbatim RED and folded into the pre-existing W2-DEEP-02 design record. No inter-agent file contention observed (ownership audit clean; disjoint write-sets confirmed from the per-commit diffs).
- T-103's register rows now cite EVRT artifacts by name; T-101/T-102's new tests pin workflow/script text that W2 tasks may edit — the shape tests' scope guards make such edits loud rather than silent, which is the right coupling.

## 9. What I could not verify

- The reports' verbatim RED run outputs (pre-fix trees) — I verified the current GREEN twice and each RED's reproducibility by construction (assertion vs old text/regex), but did not re-create the failing states (read-only discipline; no file reverts).
- CI greenness on PRs #16/#17 (register row 30) — rides on the EVRT SUMMARY record plus merge-commit existence; no CI logs in the local clone.
- IMPL-02's [ASSUMED] merge nuance for clones carrying history (local-copy collision of the deleted `.coverage`) — flagged unverified by the implementer too; no data risk either way.
- `paa.docssite --check` (IMPL-03 ran it, exit 0) — I verified the underlying doc facts directly instead of re-running the 4,966-link render.
