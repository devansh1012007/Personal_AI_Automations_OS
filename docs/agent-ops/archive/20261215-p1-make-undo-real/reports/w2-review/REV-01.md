<!-- ORCH-DIGEST:START -->
agent: W2-REV-01 | scope: Wave 2 code review (T-103 shell drift, T-105 rollback UX, T-106 capture limits, T-107 classification registry — diff 2badf6b..23f568e, src/ 6 files +1260/-80) | verdict: APPROVE-WITH-CHANGES
findings: BLOCKER 0 | MAJOR 2 | MINOR 4 | NIT 4
claims_audit: 26 claims checked / 4 unsupported or half-true (02R "plan_file_effect keeps working byte-for-byte" hides the deny-always interim; 03R census "lands the moment its class exists" false for growth; 03R "every docs claim held" — effects.md:179 symlink bullet contradicts landed code; 01R 18.3 ms overhead does not reproduce at my 33.8 ms same-shape)
band_aids_found: none
top_3_risks: (1) the 1 MiB cap wired into the shared capture_prior denies >1 MiB file-tool mutations outright and fails the rollback walk's own-compensation on big files — the posture branch is dead code in production until the NEED wiring lands; (2) one full workspace mirror per bash call with zero GC, minted even for permission-DENIED and no-drift calls; (3) the drift surface is blind to manifest-excluded paths (.git, .venv, __pycache__) — a shell mutating only there mints no effect, undisclosed
optimizations: DO-NOW 5 | DO-LATER 6 | NOT-WORTH-IT 3
reversal_check: done (guard row-deletion /tmp mutant RED naming git_commit; behavior reversals reasoned per seam; 12 scoped probes)
confidence: high (blind pass before reading any implementer report; every finding reproduced with a command; the wave's core honesty machinery — dry-run writes nothing, sweep carry exactly-once, cap refusal before read, guard teeth — verified independently)
<!-- ORCH-DIGEST:END -->

# Code review — W2-REV-01

## 0. Method (diff range, files read, commands; blind pass first)

- **Diff:** `git diff 2badf6b HEAD -- src/` (7 commits, 6 files: `src/paa/effect_classification.py` NEW, `src/paa/coder/{shell_tools,loop}.py`, `src/paa/cli/main.py`, `src/paa/effects/files.py`, `src/paa/config.py`), plus the wave's test surface read for evidence (`tests/coder/test_shell_drift.py`, `tests/effects/test_capture_limits.py`, `tests/conventions/test_tool_effect_guard.py`, `tests/cli/test_rollback_cli.py`, the flipped `tests/effects/test_producer.py`).
- **Blind pass FIRST:** the full src diff, the current code of `spec.py`, `registry.py`, `rollback.py`, `recovery.py`, `journal.py`, `permissions.py`, `validation/workspace.py`, `fs_write_tools.py`, `sandbox/base.py`, and `cli/main.py` were all read and findings formed **before** any implementer report was opened (§1 records them as formed). The three W2-IMPL reports were read only afterwards, for the claims audit (§2).
- **Commands (scoped only, never the full suite):** `pytest tests/coder/test_shell_drift.py tests/effects/test_capture_limits.py tests/conventions/test_tool_effect_guard.py` → **37 passed**; `pytest tests/cli/test_rollback_cli.py tests/effects/test_producer.py` → **34 passed**; re-run of the first pair → 28 passed (green ×2); `ruff check` + `mypy` on the 6 wave src files → **clean**; `pytest tests/conventions/test_docs_references.py -q` → **11 passed** (docs-lock green at HEAD, confirming 23f568e's re-anchor).
- **Probes:** 12 scoped experiments under `/tmp/w2rev/` (E1–E8, CAP1–4, LOST, SYMLINK, PERF) driving the real `AgentLoop`/`BashTool`/`capture_prior`/`rollback_scope` with `PYTHONPATH` over the shared `src` (read-only), plus one `/tmp` clone mutant (`cp -a`, guard row deletion). The shared tree was never edited; no push/fetch/branch switch.
- **Verdict basis:** every finding below carries a reproduction command; hostile seams from the brief answered in §3/§5.

## 1. Blind-pass findings (before reading implementer reports)

Recorded blind, order as found:

1. **The cap is wired into the shared `capture_prior`, which the production file-tool path (`fs_write_tools.py:253`) and the rollback walk's own-compensation (`rollback.py:303`) both call with no `max_bytes`** — so the landed interim is *unconditional refusal* for any prior over 1 MiB: the coder loop maps it to a DENIED call, and the rollback walk maps it to a FAILED compensation. The two-branch posture seam (`capture_prior_for_mutation`, `files.py:341`) is never called in `src/` (grep: zero production callers).
2. **The drift candidate is minted at step 2 of `_handle_call` (loop.py:359-367) — BEFORE the PROPOSED row and BEFORE the permission check** — so a permission-DENIED bash call has already written a full workspace mirror under `<paa-home>/workspace-backups/<effect_id>`; the DENIED row carries no effect, so that mirror is orphaned. Same for a no-drift COMPLETED call (candidate cleared, mirror stays). Nothing in the tree deletes mirrors.
3. **`effect_id_for_tool_call` (loop.py:544) vs `EffectSpec.for_tool_call`** — both derive `sha256(lineage|session:call)` [VERIFIED spec.py:183-209, :598-629], so the mirror directory key and the ledger effect id agree. (Checked blind because a mismatch would break the whole coarse restore.)
4. **The manifest universe excludes `.git`, `__pycache__`, `.venv`, `*.pyc`…** (`validation/workspace.py:62-84` DEFAULT_EXCLUDES) — a shell mutating only inside an excluded path produces a hash-equal post-capture → the settle clears the candidate → no effect on any row, while the mutation persists.
5. **The FAILED arm (tool raise / cancel) writes the candidate onto the FAILED row** (loop.py:407-415, :431-440; journal.py:649-650) — an unverified compensable effect even when the shell never mutated.
6. **The plan half (`_rollback_plan_outcomes`, main.py:1864-1966) re-implements the walk's decision table in the CLI layer** — divergence risk vs `rollback.py` (e.g. the walk's per-effect execution `failed` status and the `comp.path is None` refusal have no plan counterpart).
7. **The guard's census is a hand-frozen 20-name tuple** in the test (`test_tool_effect_guard.py:95-124`); nothing ties it to `build_work_tools` — a future factory tool escapes the enumeration entirely.
8. **`--coarse --yes` refusal (main.py:379-396) fires before the runtime and the scope-existence check** — an unknown scope with those flags reports the wrong reason.
9. **The owner ref inside for_tool_call effects stamps `TOOL_CALL_COMPLETED` / `:COMPLETED`** (spec.py:622-626) even when the effect rides a FAILED row (both crash windows, raise/cancel arms).
10. `_PATH_LOCKS` (files.py:157) is append-only per process.

Blind-pass conclusions later confirmed by probes: #1 → R-W2-001 (CAP3/CAP4), #2 → R-W2-002 (E2/E3), #4 → R-W2-003 (LOST), #5 → R-W2-004 (E1), #7 → R-W2-005, #8 → R-W2-007, #9 → R-W2-008, #10 → R-W2-009.

## 2. Claims audit

| Implementer claim | Verified? | Evidence / finding |
|---|---|---|
| 01R: registry reads COMPLETED/FAILED only; PROPOSED/DENIED absent (window-1 phantom rule) | VERIFIED | [VERIFIED registry.py:77-87]; E4 confirms the sweep closes PROPOSED→FAILED, the FAILED row is what becomes compensable |
| 01R: a read-only shell leaves no compensable trace (COMPLETED effect-free, registry empty) | VERIFIED | [RAN E3 → COMPLETED carries no effect; `effects_for_scope` = 0] + landed test (b) |
| 01R: window-1 sweep-carry restore executes as a verified no-op (`already_prior`) | VERIFIED | [VERIFIED files.py:636-643]; the effect compensable but the restore is a no-op when the tree matches |
| 01R: sweep settles an interrupted PROPOSED exactly once | VERIFIED | landed test (e) (second sweep adds no rows) + [RAN E4 → 1 FAILED row carrying the effect] |
| 01R: end-to-end drift instrument ≈ 18.3 ms/shell-call at 200 files, within the ≤25 ms envelope | NOT REPRODUCED | [RAN PERF, same shape (200×2 KB, 12-run median) → **33.79 ms** — 2× the claim, exceeds the envelope]; environment-sensitive, order-of-magnitude consistent; filed R-W2-010 |
| 01R: disk growth ≈ workspace-size × shell-call count, retention documented, dedupe future lever | VERIFIED (understated) | [RAN E2/E3 → mirror minted also for DENIED and no-drift calls, never referenced, never deleted] — the orphan detail is absent from the claim; filed R-W2-002 |
| 01R: recovery audit "correct-per-spec except the drift-detail defect, fixed" | VERIFIED | [VERIFIED loop.py:678-716 `_drift_detail` present; blob-get only on drift; failure logs, never decides] |
| 01R: skipped files (unreadable, symlinked) surface in the debug log only | HALF-TRUE | [VERIFIED for skipped]; manifest-EXCLUDED dirs (.git, `__pycache__`, `*.pyc`) surface nowhere — R-W2-003 |
| 02R: bare `paa rollback` prints the plan and mutates nothing — no files, no rows, no lineage | VERIFIED | [VERIFIED main.py:404-485 code read] + landed row-count-oracle test; plan path never calls `rollback_scope` |
| 02R: `--yes` executes byte-for-byte as today | VERIFIED | `git diff 2badf6b HEAD -- src/paa/effects/rollback.py` is EMPTY; landed `--yes` pins green |
| 02R: `--coarse --yes` refused by name, executes nothing (even per-file scopes) | VERIFIED | [VERIFIED main.py:379-396] + tests `test_coarse_with_yes_refuses_with_a_named_reason` / `..._executes_nothing` |
| 02R: the plan's decision table IS the walk's, renamed (registry readers shared) | MOSTLY | [VERIFIED statuses/order]; plan lacks the walk's execution-time `failed` and cap-induced failure → CAP4 divergence (plan `would_compensate`, exit 0; walk `failed`, exit 1) — folded into R-W2-001 |
| 02R: "`plan_file_effect` keeps working byte-for-byte because the cap resolves from settings by default and all existing captures are under it" | **HALF-TRUE** | the code is byte-identical, the **behavior is not**: [RAN CAP3 → `plan_file_effect` raises `CaptureCapExceeded` → the loop DENIES the >1 MiB write]. Wave-1 behavior (no cap) allowed the write. The interim deny-always consequence is stated nowhere |
| 02R: cap refuses BEFORE reading (blob store receives nothing) | VERIFIED | [RAN CAP1 → `CaptureCapExceeded size>cap` with 0 blob puts] |
| 02R: posture seam two-branch landed and tested, "no live caller branches yet" | VERIFIED (disclosed) | grep: zero `src/` callers of `capture_prior_for_mutation`; the undisclosed half is that the interim is deny-always — R-W2-001 |
| 02R: per-path lock — resolved-path key, aliases share one lock, reentrant, no deadlock | VERIFIED | [RAN E8 → alias writers serialize; nested same-path acquisition OK; registry grows] |
| 02R: `PAA_EFFECTS__MAX_CAPTURE_BYTES` env wiring live | VERIFIED | [RAN CAP2 → env raise 2 MB captures the 1 MiB+ prior] |
| 02R: `paa doctor` renders the capture cap row | VERIFIED | [VERIFIED main.py:660-664] |
| 02R: tests without `paa_home` pollute the real `~/.paa/workspace-backups` (NEED) | VERIFIED | [VERIFIED shell_tools.py:401 uses `get_settings().home`]; [RAN E2/E3 mechanism]; tests now use the fixture |
| 02R: docs NEEDs (effects.md:175 `--coarse` "until it lands" stale; README dry-run sentence; deployment-guide cap row) deferred by design | VERIFIED honest | [VERIFIED all three still absent at HEAD; COMMS 06:01:47Z NEED lines present] — disclosed, not silently missing |
| 03R: 9 registry rows / 9 mutating / 11 read-only census over the 20 built-ins | VERIFIED | [VERIFIED effect_classification.py:175-323; permissions.py:207-221 globs; census test green] |
| 03R: deleting `git_commit`'s row fails CI naming the tool | VERIFIED | [RAN /tmp clone mutant → **3 failed**, messages name `git_commit`, incl. docs reverse-parity] |
| 03R: deferred rows cannot silence the guard (surface keys only) | VERIFIED | [VERIFIED registry + guard test 6]; `DEFERRED_CLASSIFICATIONS` keys are surfaces |
| 03R: zero production-behavior diff — no runtime path consumes the registry | VERIFIED | grep: only tests import `paa.effect_classification` |
| 03R: "a 16th tool with a mutating name lands in the enumeration **the moment its class exists**" | **HALF-TRUE** | the enumeration is a static tuple in the test; nothing imports `build_work_tools`; a future class added without a test edit escapes the guard entirely — R-W2-005 |
| 03R: the docs matrix audit kept "every claim I could check against code (all held)" | **FALSE for one claim** | effects.md:179 Known-gaps bullet states `capture_prior_for_delete` **follows** symlinks and records target bytes/mode — at HEAD it REFUSES by name and capture treats the link itself as the prior state: [RAN SYMLINK → `capture_prior(link): remove prior_sha256: None`; delete REFUSED] — R-W2-006 |

Count: **26 claims checked / 4 unsupported or half-true** (02R ×1, 03R ×2, 01R ×1 perf non-reproduction).

## 3. Long-run test (independent answers)

The brief's six red-team seams, answered with my own probes:

1. **The drift mint.** Read-only shell on COMPLETED: **no false positive** — settle clears, COMPLETED carries no effect, registry empty [RAN E3]. Mutating shell with NO effect on any row: **YES** — a shell mutating only inside a manifest-excluded path (`.git`, `__pycache__/x.pyc`, `.venv`) settles "no drift" and mints nothing [RAN LOST → 0 registry effects, mutation persists]; mode-only changes (chmod) are likewise invisible (manifest is content-only). Candidate compensable from PROPOSED: **no, directly** — registry reads COMPLETED/FAILED only [VERIFIED registry.py:83-87] — but the sweep closes an orphaned PROPOSED as FAILED *with* the effect, so after a crash the candidate is compensable by design (window-1 conservatism).
2. **The crash window.** Kill between PROPOSED and execution: sweep → exactly one FAILED row carrying the effect, compensable, workspace untouched [RAN E4]; kill between mutation and COMPLETED: pinned by landed test (e) + E4 shape (carry exactly once, second sweep adds nothing).
3. **The cap.** Over-cap prior: refused BEFORE reading — lstat first, 0 blob puts [RAN CAP1]. Posture: `capture_prior_for_mutation` refuses under `require_rollback=True`, else returns `irreversible_reason` [VERIFIED files.py:341-390] — but **no production caller passes a posture today**, so the live behavior is deny-always [RAN CAP3] and the rollback walk's own-capture fails the compensation over cap [RAN CAP4: executed status `failed`, exit 1, while the plan says `would_compensate`, exit 0]. Silent bypass via `max_bytes=None`: **no** — None resolves to the configured cap [RAN CAP2: env override live]; no production caller passes an explicit `max_bytes` at all.
4. **The dry-run.** Bare `paa rollback` writes nothing: verified by code read (plan path performs reads only; `rollback_scope` never called) and the landed row-count-oracle test (`_total_ledger_rows` before == after; files untouched). `--yes` preserves 0/1/2: walk untouched (`rollback.py` empty diff) + landed pins. `--coarse --yes`: refused by name, exit 2, zero rows executed [VERIFIED main.py:379-396 + tests].
5. **The guard.** Deleted `git_commit` row in a /tmp clone → 3 tests RED, the tool named in every message [RAN]. Mutating name slipping through the globs: not for the current catalogue (globs + tuple exhaust the 20 names, 9 matches = 9 rows); a *future* tool escapes only via the static-census gap (R-W2-005), not via the globs.
6. **The per-path lock.** Two writers on one path through different symlink aliases serialize (resolved-path key) [RAN E8 — no interleaved critical sections]; RLock reentrancy holds (nested same-path acquisition); deadlock-free (no cross-key nesting anywhere in `src/`); registry grows unboundedly [RAN E8 — 4 entries after 4 distinct paths, never removed].

## 4. Findings

### R-W2-001 [MAJOR] The capture cap landed inside the shared `capture_prior` before the posture wiring — production now denies every >1 MiB mutation and fails big-file compensations, while the two-branch decision is dead code
- Location: `src/paa/effects/files.py:313-324` (cap raise) · `src/paa/coder/fs_write_tools.py:253` (production call, no `max_bytes`) · `src/paa/effects/rollback.py:303` (the walk's own-compensation call) · `src/paa/effects/files.py:341-390` (zero production callers).
- Evidence: [RAN CAP3 → `plan_file_effect` raises `CaptureCapExceeded` → the loop DENIES the write (a `>1 MiB` `write_file`/`edit_file`/`apply_patch` is refused)]; [RAN CAP4 → an effect on a file whose current state exceeds 1 MiB: executed rollback status `failed: prior state exceeds the capture cap`, exit 1 — while the dry-run plan for the same effect says `would_compensate`, exit 0].
- Why it matters: two user-visible regressions shipped by default. (a) Wave 1 allowed big-file writes with compensable effects; after this wave they are refused outright — the P-106 spec's *other* branch ("any other posture proceeds, recording the effect irreversible") never runs because the seam has no caller. (b) A ledger effect that was compensable in Wave 1 becomes non-compensable when the current file state is big — the rollback walk's own-capture is capped by the same default. And the dry-run plan *overstates* what `--yes` can do (exit 0 vs the walk's exit-1 failure), which is exactly the overstatement class this codebase refuses elsewhere. 02R disclosed "no live caller branches yet" but never stated the interim deny-always consequence.
- Recommended fix: DO-NOW (improvement pass): wire `plan_file_effect` through `capture_prior_for_mutation` per the standing NEED; and give the rollback walk's own-compensation an explicit decision — record the walk's own effect `irreversible` with the cap reason instead of failing the compensation of an effect that was honest when minted (the walk is new authorized work, not a posture-required mutation).

### R-W2-002 [MAJOR] One full workspace mirror per bash call with zero GC — minted even for permission-DENIED and no-drift calls, whose mirrors are orphaned
- Location: `src/paa/coder/shell_tools.py:397-411` (backup write) · `src/paa/coder/loop.py:359-367` (capture precedes the permission check) · `src/paa/coder/loop.py:662-664` (clear leaves the mirror).
- Evidence: [RAN E3 → after one read-only COMPLETED bash: 1 mirror dir under `workspace-backups/`, referenced by no row (candidate cleared)]; [RAN E2 → after one PLAN-mode DENIED bash: a second mirror dir — the capture (and full tree copy) ran before the permission decision]. Nothing in `src/` deletes a mirror (grep: no prune/GC of `workspace-backups`).
- Why it matters: disk grows ≈ workspace-size × bash-call-count forever. A read-only PLAN-mode session still pays a full tree copy per *refused* shell call. The 01R digest discloses the growth rate and a "future dedupe lever" but not that denied/no-drift mirrors are unreferenced garbage.
- Recommended fix: DO-NOW (small, one improvement pass): prune the mirror dir at the two points it is provably unneeded — the settle-clear (`replace(ctx, effect=None)` knows no effect will reference it) and the DENIED close (the DENIED row carries no effect). Keep mirrors for FAILED-carried and COMPLETED-carried candidates. Retention policy / hash-keyed dedupe: DO-LATER (product decision).

### R-W2-003 [MINOR] The drift surface is blind to manifest-excluded paths — a shell mutating only `.git`/`__pycache__`/`.venv` (or chmod-only) mints no effect, and the boundary is undisclosed
- Location: `src/paa/validation/workspace.py:62-84` (DEFAULT_EXCLUDES / suffixes) · `src/paa/coder/loop.py:608-677` (settle) · `src/paa/coder/shell_tools.py:361-424` (docstring discloses only "unreadable, symlinked" skips).
- Evidence: [RAN LOST → a shell mutating only `__pycache__/compiled.pyc`: COMPLETED carries no effect, `effects_for_scope` = 0, mutation persists]; mode-only changes are invisible (manifest digests content only — [VERIFIED workspace.py:266-274]).
- Why it matters: `.git` is the most-likely shell mutation target in a coding workspace (`git checkout`, `git reset` via bash); the drift seam's honesty vocabulary ("re-hashes the workspace") overstates the universe it actually hashes. Partially consistent with the design (repo state is reported-not-fixed for git tools), but the settle logs `no_drift` for a call that mutated — an operator reading the log is misled. The WAL-sidecar hazard (workspace rooted at the ledger db dir) was caught and isolated in tests; the excludes were not.
- Recommended fix: DO-NOW (docs, one sentence): name the manifest-excluded universe as outside drift detection in the `capture_pre_manifest`/settle docstrings (with `.git` as the example). DO-LATER: excluded-dir hashing or an explicit excluded-mutation disclosure row in the drift log.

### R-W2-004 [MINOR] The raise/cancel arms ride the unverified candidate onto FAILED — a compensable `workspace_drift` effect for a call that may never have touched the disk
- Location: `src/paa/coder/loop.py:407-415` (raise arm), `:431-440` (cancel arm) · `src/paa/coder/journal.py:649-650`.
- Evidence: [RAN E1 → a bash double raising before any mutation: FAILED row carries `workspace_drift`/`restore_snapshot`, `effects_for_scope` = 1 compensable, workspace untouched]; the restore is a verified no-op (`already_prior`, [VERIFIED files.py:636-643]).
- Why it matters: false-positive compensable effects pollute plans and rollback noise (a plan lists a whole-tree restore for a call that never ran); it is *disclosed* in the docstrings ("refuse-don't-guess … the candidate rides FAILED") but pinned by no test — the class has zero coverage.
- Recommended fix: DO-NOW (test, one improvement pass): one pin of the raise arm's FAILED-carry + the no-op restore semantics. No code change (conservative by design).

### R-W2-005 [MINOR] The guard's census is a frozen static tuple — a future factory tool escapes the guard entirely; the guard docstring's "the moment its class exists" claim is false
- Location: `tests/conventions/test_tool_effect_guard.py:95-124` (`_BUILTIN_CATALOGUE`) vs the docstring at `:26-27` and `:91-94`.
- Evidence: the test file imports the tool classes and freezes 20 names; nothing imports `build_work_tools` or otherwise derives the catalogue at run time (grep: only `tests/coder/test_runtime_tools.py:947` calls it, for a membership check, not a census parity). A 21st tool class lands with zero guard contact — the exact silent-escape class P-107 exists to kill, one commit later.
- Why it matters: the guard's teeth are real for the current 20 names (my mutant proves it) but its future-proofing claim is overstated; the census test only pins its own tuple's shape.
- Recommended fix: DO-NOW (small): derive the catalogue from the five factory modules' classes (module members exposing a `name` class attribute), or add one parity test `set(_BUILTIN_CATALOGUE) == set(build_work_tools(None))`.

### R-W2-006 [MINOR] `docs/modules/effects.md:179` Known-gaps bullet contradicts the landed T-106 symlink semantics
- Location: `docs/modules/effects.md:179` vs `src/paa/effects/files.py:282-301, :431-437`.
- Evidence: the bullet states "`capture_prior_for_delete` follows a symlink to its target (a regular file's bytes/mode are recorded under the link's path)… In-jail symlinks are captured through the link, not as links". [RAN SYMLINK → `capture_prior(link) = remove, prior_sha256 None` (the link itself is the prior state) and `capture_prior_for_delete` REFUSES a symlink target by name].
- Why it matters: the module docstring and the 22 landed pins say the opposite of this docs row; a reader of the Known-gaps section is told symlinks are followed (the exact silent-escape T-106 removed). 03R's audit claim "every claim I could check against code (all held)" missed this row (it sits outside the matrix section).
- Recommended fix: DO-NOW (one-line docs rewrite to the landed semantics: link-as-link for write-capture REMOVE; delete-target refusal; dangling link captures as remove — that half still holds). Fold into the improvement pass's effects.md NEED batch.

### R-W2-007 [NIT] `--coarse --yes` refusal fires before the scope-existence check
- Location: `src/paa/cli/main.py:379-396` (before `_build_runtime` and `read_correlation` at `:398-402`).
- Evidence: `paa rollback <unknown-uuid> --coarse --yes` reports the coarse refusal (exit 2) instead of "no such task or lineage" (exit 1) — the refusal precedes the existence read.
- Why it matters: the operator sees the wrong reason for a scope that has nothing to do with coarse.
- Recommended fix: move the check after the `read_correlation` miss branch (2-line move), or accept as-is with a comment. NOT-WORTH-IT if the improvement pass is crowded.

### R-W2-008 [NIT] The drift effect's owner ref stamps `TOOL_CALL_COMPLETED`/`:COMPLETED` even when riding FAILED rows
- Location: `src/paa/effects/spec.py:598-629` (`for_tool_call` hard-codes COMPLETED) · carried by `journal.py:649-650` and the sweep (`recovery.py:789-790`).
- Evidence: E1/E4 payloads carry `owner.event_type == "TOOL_CALL_COMPLETED"` on `TOOL_CALL_FAILED` rows (E1 printed kind/comp; payload shape per spec.py:631-647).
- Why it matters: the owner claim inside the payload is false for every FAILED-carried effect (both crash windows, raise/cancel arms). Nothing consumes it today (the registry keys on the effect id, not the owner discriminator), so it is data hygiene, not behavior.
- Recommended fix: DO-LATER (needs a spec decision: the id stays call-identity-derived; the owner row's event_type could be re-stamped at carry time) — do not hack it into the CLI layer.

### R-W2-009 [NIT] `_PATH_LOCKS` grows without bound per process
- Location: `src/paa/effects/files.py:148-177`.
- Evidence: [RAN E8 → 4 entries after 4 distinct paths; no removal path exists]. Docstring discloses "grows with the number of distinct paths touched this process".
- Why it matters: a long-lived process touching many paths leaks lock objects (tiny; RLock ~ hundreds of bytes).
- Recommended fix: NOT-WORTH-IT now; if ever needed, an LRU or a `WeakValueDictionary` keyed on the resolved path.

### R-W2-010 [NIT] The drift-instrument overhead claim does not reproduce at the reported number
- Location: W2-IMPL-01 report §7 (≈18.3 ms end-to-end at 200 files; ≤25 ms envelope) vs my same-shape re-measure.
- Evidence: [RAN PERF — 200 files × 2 KB random, 20 dirs, 12-run median of pre-capture(+backup+blob)+post-capture → **33.79 ms**, exceeding the ≤25 ms envelope; mirror = 201 files].
- Why it matters: the acceptance number is environment-sensitive (warm-cache dependence); both numbers are linear in file count, but the envelope claim is fragile enough to fail on a slower host — the mirror halves-or-worse the headroom the report itself cites.
- Recommended fix: re-measure on the target host before quoting the envelope; treat 25 ms as indicative, not contractual. No code change.

## 5. Attempts to break it

1. [RAN E1] A bash tool whose `run` raises before any mutation → FAILED row carries the compensable candidate (R-W2-004). Expected conservative behavior; pinned nowhere.
2. [RAN E2] PLAN-mode permission-DENIED bash → a full mirror was already written (capture precedes permission) (R-W2-002).
3. [RAN E3] Read-only COMPLETED bash → mirror dir remains, unreferenced (R-W2-002); no effect on any row (the brief's false-positive answer: NO on COMPLETED).
4. [RAN E4] Window-1 kill (PROPOSED, no execution) → sweep closes FAILED with the carried effect, exactly once, compensable (the phantom rule holds for a live ledger; the sweep close is the designed carry).
5. [RAN CAP1/CAP2/CAP3/CAP4] The cap: refused before reading (0 blob puts); env override live; production path DENIES over-cap writes; rollback of a big current state FAILS while the plan says would_compensate (R-W2-001).
6. [RAN LOST] Shell mutating only an excluded path → zero effects, mutation persists (R-W2-003).
7. [RAN SYMLINK] Landed symlink-as-link semantics confirmed (link → REMOVE; delete-target refusal; dangling → remove) — and used to disprove the effects.md:179 bullet (R-W2-006).
8. [RAN E8] per_path_lock: alias serialization, RLock reentrancy, no deadlock, unbounded registry (R-W2-009).
9. [RAN guard mutant] `/tmp` clone with the `git_commit` row deleted → 3 tests RED naming `git_commit` (guard teeth real).
10. [RAN PERF] overhead re-measure (R-W2-010).
11. Attempted double-mint (shell `rm` vs delete tool): different tools mint different kinds — pinned by landed test (c); code read confirms the capability branches are exclusive (`loop.py:538-579`).
12. [RAN scoped suites] 37 + 34 + 28 re-run all green; ruff/mypy on the 6 wave files clean; docs-lock 11/11 green.

Nothing I attempted broke the core honesty machinery: the dry-run writes nothing, the sweep carries exactly once, the cap refuses before reading, the guard fails naming the tool, the plan↔walk vocabulary matches (modulo the cap-induced execution failure, R-W2-001).

## 6. Dimension checklist

- **Correctness:** core seams verified (§3). Defects found are disclosed regressions/gaps (R-W2-001, R-W2-002), a blind-spot boundary (R-W2-003), and hygiene.
- **Crash-safety:** both crash windows carry the effect to a compensable row exactly once [RAN E4 + landed (e)]; the sweep is idempotent; the FAILED-carry conservatism is disclosed (R-W2-004).
- **Concurrency:** per-path lock serializes aliases, deadlock-free [RAN E8]; the capture→mutate window is NOT under the lock (deferred NEED, disclosed); registry growth unbounded (R-W2-009).
- **Performance/resource:** linear per-file costs; the overhead envelope claim fragile (R-W2-010); unbounded mirror retention is the real resource risk (R-W2-002).
- **Security/jail:** no jail regression found — the new lstat-first, refuse-before-read, backup-failure-refusal, and realpath lock keying all preserve fail-closed behavior [VERIFIED files.py:277-338, sandbox/base.py:611-648].
- **Backward-compat:** `--yes` byte-for-byte (rollback.py untouched); the dry-run default is the plan's intended break, no scripts consume the verb (02R census re-verified by grep in §2); the *undisclosed* behavior break is the big-file denial (R-W2-001).
- **Docs-truth:** docs-lock green at HEAD; one stale semantic bullet (R-W2-006) plus the three disclosed NEED rows (effects.md:175, README, deployment guide) — deferrals honest, not silent.
- **Test honesty:** the wave's tests are fail-first-credible (01R's /tmp wave-base mutant 6/6 RED, 02R's 14 CLI RED + ImportError, 03R's natural ImportError + my row-deletion mutant reproduces); two gaps: the FAILED-carry class unpinned (R-W2-004), the static census (R-W2-005).

## 7. Optimization and simplification opportunities

**DO-NOW (each fits one improvement pass):**
1. Wire `plan_file_effect` through `capture_prior_for_mutation` (the standing NEED) + decide the rollback walk's own-capture posture over cap (record its own effect irreversible instead of failing the compensation) — R-W2-001.
2. Prune the mirror dir at settle-clear and DENIED-close — R-W2-002 (small, provably-safe deletion points).
3. Derive the guard census from the factory modules (or add the parity test) — R-W2-005.
4. Docs batch: rewrite effects.md:179 symlink bullet to the landed semantics; land the three NEED rows (effects.md:175 `--coarse` state, README dry-run sentence, deployment-guide cap row) — R-W2-006 + the disclosed NEEDs.
5. One test pin for the FAILED-carry + no-op-restore semantics; one docstring sentence naming the manifest-excludes as the drift blind spot — R-W2-004 / R-W2-003.

**DO-LATER (with deferral reason):**
1. Mirror dedupe (hash-keyed) + retention policy — needs a product decision on retention horizon, not a code patch.
2. Owner-ref event_type truthfulness for FAILED-carried effects — needs a spec decision (the owner is display-only today; re-stamping at carry touches the frozen payload shape).
3. `recreate`-as-link schema bump — already the disclosed P1-2 boundary.
4. Cross-process per-path lock (fcntl/msvcrt seam) — the named, deferred option in the landed docstring; stale-lock sweep is its own problem.
5. Excluded-dir hashing or excluded-mutation disclosure in the drift log — design work, not a patch.
6. `_PATH_LOCKS` sweep — only if a long-lived-process profile ever makes it measurable.

**NOT-WORTH-IT:**
1. Mode-aware drift detection (chmod) — the manifest is content-only by design; the coarse surface is honest about content.
2. Suppressing the window-1/FAILED phantom candidates — conservative by design, verified no-op restore.
3. Reordering the `--coarse --yes` refusal after the scope check (R-W2-007) — cosmetic.

## 8. Cross-agent / cross-task interactions observed

- **W2-IMPL-01 → W2-IMPL-02's NEED executed mid-recovery:** the two `TestShellPreManifest` pin flips landed in 02R's write-set exactly as the NEED specified; the flipped pins (read: polarity + isolated `_shell_harness` + real `SubprocessSandbox`) are honest — the flipped test's name now asserts what it pins.
- **The cap regression straddles owners:** the mechanical cap is 02R's `effects/files.py`; the production behavior (deny-always) manifests through 01R's `fs_write_tools.py` + the walk in `rollback.py` (outside every W2 write-set) — the improvement pass must take all three or none; the NEED covers only the first.
- **03R's docs audit vs 01R/02R's code:** the stale symlink bullet (R-W2-006) is 03R's file describing 02R's landed behavior — the audit boundary ("matrix rows") skipped the Known-gaps section where the stale claim lives.
- **T-103's mirror + T-106's NEED interlock:** 02R's out-of-scope finding (real `~/.paa` pollution without `paa_home`) is the production-visible half of the mirror seam — my E2/E3 confirm the mechanism; the tests now isolate, but the runtime home is hardcoded via `get_settings()` in `shell_tools.py:401` with no injection seam (the NEED's "or the capture should take the home from settings explicitly" is the right shape).
- **COMMS state:** an uncommitted W2-TREV-01 DONE line (06:37:49Z, the test-review agent) is present in the working tree's COMMS.md — not mine to touch, noted so the orchestrator's wave-end commit collects it.
- **Docs-lock choreography:** the implementers reported 26–31 citation failures mid-wave; 23f568e's re-anchor closed them — my own docs-lock run is 11/11 green.

## 9. What I could not verify

- **The implementers' verbatim RED logs** (01R's 6/6 wave-base mutant, 02R's 14-CLI-RED + ImportError, 03R's natural ImportError): taken as reported (their procedures are the prescribed ones); I independently reproduced the guard mutant and every *behavior* those tests pin (my 12 probes), so the behaviors are verified even where the RED transcripts are not.
- **The full-suite gate (7,436 passed / 246 skipped / 2 xfailed):** forbidden to re-run per my brief; I relied on the orchestrator's GREEN record plus my scoped re-runs (37 + 34 + 28 green; ruff/mypy clean on the 6 wave files; docs-lock 11/11).
- **01R's per-stage timing decomposition** (blob put +0.2 ms, mirror +9.1 ms): I re-measured only the end-to-end shape (33.79 ms vs their 18.3 ms, R-W2-010) — the decomposition is plausible but unreproduced.
- **Multi-session concurrent loops on one workspace** (the capture→mutate TOCTOU without the deferred lock wiring): reasoned from code, not probed — constructing two live loops on one workspace is beyond a scoped experiment; the deferred NEED discloses the window.
- **Windows behavior of the lstat/symlink paths** (`IS_WINDOWS` branches): this sandbox is Linux-only; the lstat semantics are platform-consistent by design but untested here. [ASSUMED]
- **The pipeline facade's effect-less door** (the DEFERRED_CLASSIFICATIONS row): asserted as deferred by 01R/03R with citations I verified as citations; the facade behavior itself was reviewed in Wave 1, out of my diff.

— W2-REV-01, independent code review, Wave 2. Evidence commands and probes under `/tmp/w2rev/` (session-local); every finding carries its reproduction above.
