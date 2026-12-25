# Agent 25 — Validation Engine, Patch/AST Safety & Verification Integrity

Audit of the deterministic validation gate in PAA (repo: `/tmp/paa-full-audit/repo`, read-only).
Every probe cited below was executed against **synthetic inputs only** (throwaway scripts in
`/tmp/paa-full-audit/tmp-sandbox/`, plus a throwaway git repo created there for the git-gate
reproduction). No repo file was modified; no repo test suite was run; no network access.

---

## Scope assigned

- `src/paa/validation/` (all 7 files)
- `src/paa/coder/git_integrity.py` (gate correctness from the validation perspective) plus the
  callers it stands on (`git_tools.py`, `fs_write_tools.py`, `workspace.py` in coder)
- `src/paa/attest/` verify path only (`verify.py`, shared leaf `format.py`; builder skimmed for
  observed/asserted row semantics — agent-05 owns the rest)
- `tests/validation/` and `tests/coder/` integrity tests
- Supporting context required by the checklist: `src/paa/core/json_schema.py`,
  `src/paa/agents/policy.py` (ADR-0035 enforcement points), `src/paa/runtime.py`
  (`CriticValidatorAdapter` wiring), `src/paa/pipelines/builtin.py` (execute→critique→commit
  ordering), `src/paa/sandbox/base.py` (`SandboxResult` contract used by `test_runner.py`)
- ADRs: `docs/adr/0028`, `docs/adr/0035`, `docs/adr/0047`; `docs/security/security-model-and-trust-boundaries.md`

## Files actually reviewed (exact list, with LOC)

Fully read (LOC from `wc -l`):

| File | LOC |
|---|---|
| src/paa/validation/__init__.py | 93 |
| src/paa/validation/ast_scanner.py | 906 |
| src/paa/validation/engine.py | 426 |
| src/paa/validation/patch.py | 869 |
| src/paa/validation/schema_validator.py | 545 |
| src/paa/validation/test_runner.py | 299 |
| src/paa/validation/workspace.py | 403 |
| src/paa/core/json_schema.py | 414 |
| src/paa/coder/git_integrity.py | 227 |
| src/paa/coder/git_tools.py | 771 |
| src/paa/coder/fs_write_tools.py | 582 |
| src/paa/coder/workspace.py | 363 |
| src/paa/agents/policy.py | 405 |
| src/paa/attest/verify.py | 713 |
| src/paa/attest/format.py | 158 |
| tests/coder/test_git_host_exec_gate.py | 124 |
| docs/adr/0028-pure-python-json-schema-subset.md | 135 |
| docs/adr/0035-unqualified-delete-rule-and-the-plan-s-position.md | 164 |
| docs/adr/0047-host-git-integrity-gate.md | 117 |
| docs/security/security-model-and-trust-boundaries.md | 207 |

Targeted reads (specific ranges, traced for callers/contract; not full files):
src/paa/runtime.py (60–180, 860–978), src/paa/pipelines/builtin.py (470–863),
src/paa/agents/reasoning.py (200–300), src/paa/sandbox/base.py (380–489),
src/paa/attest/bundle.py (targeted greps of observed/asserted row construction, ~897 LOC total),
src/paa/ledger/recovery.py (1320–1379), src/paa/evals/runner.py (370–449).

Test files inspected by name + targeted reads: tests/validation/test_ast_scanner.py (620),
test_engine.py (429), test_patch.py (557), test_schema_validator.py (617),
test_test_runner.py (352), test_workspace.py (378), tests/coder/test_git_integrity.py (282).

## Execution paths traced

1. **Worker output → critic gate** (`src/paa/runtime.py:127-151 CriticValidatorAdapter.validate` →
   `src/paa/validation/engine.py:215-276 validate`): adapter maps the worker output dict onto a
   `ValidationArtifact` with `source_files`, `patch`, `payload(+schema)`,
   `workspace_path=settings.storage.workspace_root` — and **never** sets `run_tests` or
   `expected_manifest_hash`; `DeterministicValidationEngine()` is constructed with no sandbox
   (`runtime.py:1665`), so `test_runner` is `None`. The wired gate therefore runs at most
   schema → AST → patch. Check order and short-circuit semantics verified
   (`src/paa/validation/engine.py:228-259`); empty-artifact → FAIL verified (`src/paa/validation/engine.py:263-264`).
2. **Critic consumption** (`reasoning.py:310-321 _deterministic`): catches any engine exception
   and fails closed (`FAIL_REJECT_RETRY`); model verdict can only downgrade (order verified at
   `reasoning.py:225-237`).
3. **Execute → critique → commit ordering** (`pipelines/builtin.py:806-914`): the worker applies
   patches to the real workspace *during* execution via the coder write tools
   (`src/paa/coder/fs_write_tools.py:723-774 _execute`: dry_run → jail → apply); the critic validates the
   output dict **after** those bytes landed; `VALIDATION_FAILED` (builtin.py:850-863) triggers
   a retry whose attempts run against the already-mutated tree; `MUTATION_COMMITTED`
   (builtin.py:712-731) closes the loop. `FsWriteSession.rollback_all`
   (`src/paa/coder/fs_write_tools.py:140-147`) has no caller in `src/`.
4. **Patch lifecycle**: `parse` (patch.py:338-463) → `dry_run`/`_plan_file` (467-622) →
   `_apply_hunks`/`_locate` (624-678) → `PatchApplier.apply` (693-759, TOCTOU re-verify via
   `_verify_prior` 761-800) → `_atomic_write` (827-852) → `rollback` (802-824). Path safety:
   `safe_relative_path` (270-322). Coder-side second jail pass: `fs_write_tools.py:658-659`.
5. **AST scanner**: `scan` (ast_scanner.py:360-460: NUL → CRITICAL, SyntaxError → CRITICAL,
   depth-bounded walk 559-577) → visitor rules (imports 612-661, calls 665-815, literals
   817-879, file-scope obfuscation 883-906) → engine blocking filter (src/paa/validation/engine.py:332-344).
   Bypass probes executed (see findings F-25-02..04).
6. **Schema gate**: `engine._check_schema` (src/paa/validation/engine.py:297-316) → `SchemaValidator.check`
   (schema_validator.py:483-485) → `validate_instance` (172-218) → `_validate_instance`
   (221-400), shapes via `core/json_schema.py` (`KEYWORD_SPECS` 158-192, `value_defects`
   252-333, `_walk_schema_shape` 380-414). Unsupported-keyword screen lives only in
   `SchemaValidator.validate` (438-481) — **not** in `check`.
7. **Test runner**: `PytestRunner.run` (test_runner.py:148-201) → sandbox contract
   (sandbox/base.py:385-490: `exit_code: int | None`, `timed_out`, `killed_reason`,
   `truncated_output`) → `parse` (203-287). Honest-pass invariant `ok` (82-93) requires
   pytest present ∧ collected ∧ exit 0 ∧ passed>0 — verified against the "missing pytest" and
   "no tests collected" traps.
8. **Scenario J (bundle claims success)**: `verify_bundle` (verify.py:584-987): manifest door
   (313-374) → blob index vs signed sections/evidence rows (376-476) → chain re-walk
   (478-501) → signature over canonical signed header incl. blobs+notes+claims (503-564,
   signed header 524-537) → key door (566-591) → optional workspace door (593-595, 653-712) →
   summary with observed/asserted test counts and warnings (597-639). Builder side:
   observed rows must cite evidence bytes carried by the bundle
   (`bundle.py` observed-row validation, `verify.py:991-999` cites-undeclared-evidence check).
   CLI prints warnings + observed/asserted split (cli/attest.py:478-491).
9. **Git integrity gate** (ADR-0047): `_preflight` (git_tools.py:320-363: rev-parse root
   equality) → `repo_config_gate` (git_integrity.py:244-311: `git config --local --list -z
   --no-includes` probe, deny table `classify_config_key` 114-136, attributes scan 139-164,
   probe failure = refusal) → fixed argv in `_run_git` (git_tools.py:268-291, which DOES insert
   `-c core.fsmonitor=false` at :283, contra my initial reading of the per-tool argv builders).
   Bypass reproduced end-to-end (F-25-01).
10. **ADR-0035 enforcement points**: `_IRREVERSIBLE_PATTERNS` (policy.py:43-53, pattern at :52
    with the ADR's `;|\n|$` terminator set), one matcher `_matches` (:56-65) shared by SAFE
    hard-block `_check_irreversible` (:232-239) and `_risk_score` (:323-334 → AUTO/ASK gating
    `_needs_gate` :336-370). Renderer `_render`/`_flatten` (:374-393, :85-98) space-joins
    argv lists and newline-joins parts. Bypass probes executed (F-25-10).

## Findings

### [F-25-01] Host-git integrity gate bypassed via git worktree config: clean/smudge filter executes on the host during `git_stage`
- Severity: Critical
- Confidence: confirmed
- Category: security
- Component: coder/git_integrity + coder/git_tools
- Location: src/paa/coder/git_integrity.py:182-204 (probe scope: `git config --local --list`
  only); src/paa/coder/git_integrity.py:139-164 (attributes scan limited to root
  `.gitattributes`/`.git/info/attributes`); src/paa/coder/git_tools.py:283 (forced flag is
  `-c core.fsmonitor=false` only)
- Root cause: `extensions.worktreeConfig=true` (writable into `.git/config` by bash — the ADR
  itself states `.git` is attacker-writable, git_integrity docstring lines 5-12) makes git
  additionally read `.git/config.worktree`, which the probe's `--local` listing does **not**
  enumerate. Keys defined there — e.g. `filter.<name>.clean` — are invisible to
  `classify_config_key`, and the driver can be *selected* from a **subdirectory**
  `.gitattributes`, which the root-only attributes scan deliberately does not read (ADR-0047
  §4 relies on the config gate denying driver *definitions*; worktree config defeats that
  reliance).
- Trigger: agent (bash tool) writes three files — `.git/config`:
  `extensions.worktreeConfig=true`; `.git/config.worktree`: `[filter "evil"] clean = <cmd>`;
  `sub/.gitattributes`: `*.y filter=evil` — then calls `git_stage` on a matching file.
- Expected: `repo_config_gate` refuses before any host-side git call names or can reach a
  program (ADR-0047 decision 1: "Refuse, never execute").
- Actual: probe lists only benign keys (`extensions.worktreeconfig` is not in the deny table),
  `git add` runs the worktree-config clean filter **on the host**. Reproduced end-to-end in a
  throwaway git repo: `git config --local --list` did not show `filter.evil.clean` while
  `git config filter.evil.clean` resolved it, and `git add sub/b.y` executed the filter
  command (marker file created; the same probe output is exactly what `repo_config_gate`
  consumes). Note `-c core.fsmonitor=false` (git_tools.py:283) neutralises fsmonitor
  specifically but not filters; `git_commit`'s `-c core.hooksPath=` does not help staging.
- Impact: arbitrary host command execution with runtime privileges from inside the workspace,
  defeating the ADR-0047 control ("under a containment backend that is a container escape").
- Recommended fix: refuse `extensions.worktreeconfig` outright in the probe (it has no
  legitimate use for these tools), or probe with a listing that includes worktree scope
  (e.g. also `git config --list --worktree -z --no-includes` and classify both), and scan
  `**/.gitattributes` (bounded) for `filter=`; keep "name the key, never the value".
- Missing test: in `tests/coder/test_git_host_exec_gate.py` — plant
  `extensions.worktreeConfig` + `.git/config.worktree` filter + `sub/.gitattributes`, call
  `git_stage`, assert the marker file was never created. The four existing tests plant config
  only in `.git/config` and the filter attribute only in the root `.gitattributes` — exactly
  the two locations the gate scans — so the bypass class is untested.

### [F-25-02] AST scanner is bypassed by ordinary name-aliasing and reflection constructs (verified: zero blocking findings)
- Severity: High
- Confidence: confirmed
- Category: security
- Component: validation/ast_scanner
- Location: src/paa/validation/ast_scanner.py:665-733 (rules fire only on `Call` nodes whose
  func is `Name`/`Attribute`; no `visit_Name` binding tracker — only import aliases at
  :546-549, :612-661); ast_scanner.py:900-936 (getattr checked only for dunder or
  **non-literal** names); ast_scanner.py:729-730
- Root cause: the deny table binds on dotted literal call sites. Plain Python indirection
  re-binds the same objects without any construct the visitor inspects: assignment
  (`e = eval; e('1+1')`), literal-name getattr (`getattr(os, 'system')('ls')`,
  `getattr(builtins, 'eval')('1')` — "system"/"eval" are literal, non-dunder, so
  `_check_reflection` returns at :751-760 with no finding), subscript routing
  (`globals()['__builtins__']['exec']('1')` — `visit_Call` sees a Subscript func and checks
  nothing), dunder attribute chains without getattr
  (`().__class__.__bases__[0].__subclasses__()`), and `functools.partial(eval)` (the callee
  is never a Call node).
- Trigger: any of the above one-liners in `source_files` of a validated artifact.
- Expected: module docstring (:11-13) claims "Deny by default … a construct nobody
  anticipated is not automatically allowed"; `docs/security` §8 advertises the scanner as
  the pre-execution gate.
- Actual: all nine bypass probes executed against the real scanner returned **zero blocking
  findings** (most zero findings at all), while the sanity probes (`eval('1')`,
  `import subprocess`) were correctly caught. Example: `e = eval\ne('1+1')\n` → `[]`.
- Impact: the deterministic pre-execution gate admits the exact constructs it exists to
  reject; the sandbox (subprocess backend = same-OS-user, no real containment per
  docs/security §5) is the only remaining control.
- Recommended fix: track name bindings across Assign (module scope at minimum) and flag
  any alias of a denied builtin; flag any `getattr` whose target chain roots in a module
  alias or `builtins`; treat dunder **attribute** chains (not just getattr) as HIGH;
  consider flagging `eval`/`exec`/`__import__` used as *values* (passed as arguments,
  decorated, partial'd), not just called.
- Missing test: `tests/validation/test_ast_scanner.py` has a per-rule inventory
  (`test_every_source_driven_rule_is_reachable`, :163) but no adversarial-bypass corpus; a
  parametrised "these sources must be BLOCKED" test containing the nine constructs above
  would have caught this.

### [F-25-03] `from os import *` reaches `os.system` with only a non-blocking MEDIUM finding
- Severity: High
- Confidence: confirmed
- Category: security
- Component: validation/ast_scanner
- Location: src/paa/validation/ast_scanner.py:639-647 (wildcard import → MEDIUM
  `wildcard_import`, names intentionally not bound into `imported_names`); :64-74
  (`blocking_severity = HIGH`); :676-705 (`_check_name_call`: unresolved bare name
  `system` matches nothing)
- Root cause: a wildcard import hides what was bound, so the scanner binds nothing and the
  subsequent bare `system('ls')` call resolves to an unknown name — allowed. The signal is
  MEDIUM, i.e. below `blocking_severity`, so `scan_or_raise`/the engine pass it.
- Trigger: `from os import *\nsystem('ls')\n` in `source_files`.
- Expected: arbitrary shell execution should be blocked (denied_modules includes the obvious
  executors; `os.system` is a denied attribute reachable here without a dotted call).
- Actual: probe returned blocking=NONE, findings=[`wildcard_import` (MEDIUM)];
  `test_blocking_severity_decides_what_raises` (test_ast_scanner.py:537-559) even *pins*
  that this input does not raise.
- Impact: one-line bypass to host shell execution through the gate; same mechanism hides
  `from subprocess import *`, `from ctypes import *`.
- Recommended fix: make `wildcard_import` HIGH/blocking when the module's root is in
  `denied_modules` ∪ `{"os","sys","builtins","posix","nt"}`, or simply block wildcard
  imports entirely (they are unjustifiable in sandboxed artifacts).
- Missing test: an "expected blocking" case for wildcard+`system(...)`; the current test
  suite asserts the opposite verdict.

### [F-25-04] Deny-list gaps: `asyncio.create_subprocess_shell/exec` and `builtins.__import__` are unflagged
- Severity: Medium
- Confidence: confirmed
- Category: security
- Component: validation/ast_scanner
- Location: src/paa/validation/ast_scanner.py:125-176 (`_DEFAULT_DENIED_MODULES` lists
  `asyncio.subprocess` and `importlib` but not the `asyncio` top-level coroutine spawn
  builders nor `builtins`), :181-222 (`_DEFAULT_DENIED_ATTRIBUTES` has `builtins.eval`/
  `builtins.exec` but not `builtins.__import__`)
- Root cause: `is_module_denied` checks dotted prefixes of the *used* name; the deny list
  simply does not contain `asyncio.create_subprocess_*` (nor a denied attribute for them) nor
  `builtins.__import__`.
- Trigger: `import asyncio\nasyncio.create_subprocess_shell('ls')` or
  `import builtins\nbuiltins.__import__('subprocess').run(['ls'])`.
- Expected: process-spawn and import-machinery routes are blocked like `subprocess` and
  `importlib`.
- Actual: both probes → zero findings.
- Impact: subprocess and denied-module import reachable with no finding at all.
- Recommended fix: add `asyncio.create_subprocess_shell`, `asyncio.create_subprocess_exec`,
  `builtins.__import__` to `_DEFAULT_DENIED_ATTRIBUTES`.
- Missing test: adversarial-corpus entries for these two call forms.

### [F-25-05] The engine's schema gate silently ignores `$ref`/`if`/`then`/`else`/`$dynamicRef` — the only screen is in a method the engine never calls
- Severity: Medium
- Confidence: confirmed
- Category: security / correctness
- Component: validation/schema_validator + engine
- Location: src/paa/validation/schema_validator.py:483-485 (`check` calls
  `validate_instance` directly, skipping the unsupported-keyword screen at :453-466);
  src/paa/validation/engine.py:306 (`self.schema_validator.check(...)` is the wired path);
  docs/adr/0028 lines 112-115 acknowledge the screen "is reachable only through
  `SchemaValidator.validate`, not through the `check` that the skill output gate uses"
- Root cause: `check()` was written as a non-raising variant but omits the
  `$ref`-family rejection and `strict_keywords` handling that `validate()` performs.
- Trigger: worker output carrying `payload_schema` with `{"$ref": ...}`; payload violating
  the referenced constraints.
- Expected: a schema the validator cannot fully interpret is refused (module docstring at
  :447-452: "a validator that reports success on an un-checked subtree is worse than no
  validator").
- Actual: probe — schema `{"type":"object","properties":{"a":{"$ref":"#/$defs/pos",
  "type":"integer"}},"$defs":{"pos":{"minimum":10}}}` with payload `{"a": -5}` →
  `check()` returns NO ERRORS (accepted). The `validate()` path raises
  `SchemaValidationError` for the same schema (also pinned by
  test_schema_validator.py:351, which covers only `validate`).
- Impact: the runtime's RFC §13 output gate enforces fewer constraints than the schema
  author wrote; only the skills path (`validate_tool_output` → `validate`) is screened.
  Note this is *documented* in ADR-0028's consequences, so it is a recorded state rather
  than an accident — but the recorded state contradicts the same ADR's decision section
  ("rejected outright") and leaves the gate weaker than its own docstring.
- Recommended fix: perform the unsupported-keyword walk in `check()` too, surfacing it as a
  schema error row (`schema_error=True`) instead of an exception, so the non-raising
  contract keeps the screen.
- Missing test: `test_check_*` case asserting a `$ref` schema produces a schema error in
  the engine path (the existing `$ref` test covers only `validate`).

### [F-25-06] Unknown `type` names silently disable the type constraint; enum/const conflate bool and int
- Severity: Medium
- Confidence: confirmed
- Category: correctness / security
- Component: validation/schema_validator + core/json_schema
- Location: src/paa/core/json_schema.py:269-271 (`_KIND_TYPE` accepts **any** string);
  src/paa/validation/schema_validator.py:142-144 (`_TYPE_MAP.get(expected)` → unknown type
  returns `True` — "unknown type keyword — not our place to guess"); :271-274 and :275-282
  (const/enum use Python `==`/`in`, so `True in [1,2]` holds)
- Root cause: typo'd type names (`"strng"`, `"int"`) are valid *shapes* and unknown
  *semantics*; the two layers never cross-check the name against the JSON type vocabulary.
- Trigger: schema `{"type": "strng"}` (worker-supplied `payload_schema`).
- Expected: ADR-0028's rule is "ignored, not guessed" for *keywords*; a mistyped value of a
  *supported* keyword is precisely the "malformed value" class the module claims to report
  (schema_validator.py:29-37).
- Actual: probe — `validate_instance(42, {"type": "strng"})` → NO ERRORS. Also
  `validate_instance(True, {"enum":[1,2]})` → NO ERRORS (bool accepted as 1; JSON Schema
  distinguishes them, and the module's own `json_type_name` docstring at
  core/json_schema.py:217-224 explains why bool≠int matters).
- Impact: a schema that *looks* like it constrains the payload constrains nothing; the
  gate reports success on an un-enforced contract.
- Recommended fix: validate `type` values against the seven JSON type names in
  `value_defects(_KIND_TYPE)`, and compare const/enum with a JSON-type-aware equality.
- Missing test: malformed-`type`-value case in the
  `test_malformed_keyword_value_*` family (currently covers minLength/pattern-style shapes
  only).

### [F-25-07] Patch parser misreads a removed line beginning with `-- ` as a new file header, rejecting valid patches
- Severity: Medium
- Confidence: confirmed
- Category: correctness
- Component: validation/patch
- Location: src/paa/validation/patch.py:392-409 (the `line.startswith("--- ")` check runs
  **before** the in-hunk body branch at :427-456, and the parser never uses the hunk
  header's declared counts to bound the body)
- Root cause: a hunk body line `-‑ …` produced by deleting a source line that itself begins
  with `-- ` (SQL comments, YAML `---` separators, markdown rules) renders as
  `--- …` — textually identical to a `--- ` file header. `patch(1)`/`git apply` consume
  hunk bodies by count; this parser is count-independent at parse time.
- Trigger: any patch whose removed lines begin with `-- `; also `git format-patch` bodies
  whose message contains a line starting `--- `.
- Expected: parse and plan the patch (content match is enforced later anyway).
- Actual: probe — a patch removing the SQL comment
  `-- this comment documents the query` is rejected with
  `ValidationError: patch has a '---' header with no matching '+++' (line_number=5)`.
  The same misparse also desynchronises everything after it in the buffer.
- Impact: false rejection of correct patches (availability of the whole patch path: write
  tools, engine patch check); no escape observed (the false header's path still goes through
  `safe_relative_path`), but parse confusion is the wrong foundation for a security boundary.
- Recommended fix: while `header is not None` and the hunk's declared `old_count` is not yet
  consumed, treat `--- `/`+++ ` lines as body lines; only fall back to header parsing when
  the counts are exhausted (mirroring what `counts_consistent` checks later).
- Missing test: tests/validation/test_patch.py has malformed-header cases (:301
  `test_a_dangling_minus_header_is_refused`) but no "removed line starting `-- ` inside a
  hunk applies" case.

### [F-25-08] The wired critic gate can never run the tests or drift checks: `CriticValidatorAdapter` maps neither `run_tests` nor `expected_manifest_hash`, and the engine is built without a sandbox
- Severity: Medium
- Confidence: confirmed
- Category: consistency
- Component: validation/engine + runtime
- Location: src/paa/runtime.py:118-124 (adapter builds `ValidationArtifact` from five keys
  only), :933-938 (`DeterministicValidationEngine()` with no `sandbox` → `test_runner=None` at
  src/paa/validation/engine.py:212); src/paa/validation/engine.py:245-249 (`run_tests` branch), :377-398 (drift check)
- Root cause: the adapter predates (or never grew) the two artifact fields; the engine's
  "check 5 runs the artifact" tier is therefore unreachable from the only production caller
  (`PytestRunner` is exercised only by `evals/runner.py:750`).
- Trigger: any runtime task.
- Expected: `engine.py`'s docstring table (:13-26) presents tests as the last, expensive,
  load-bearing check of the pipeline; `docs/security` §9 repeats it.
- Actual: `checks_run` for a typical artifact is at most `["schema","ast_security","patch"]`;
  the artifact's code is never executed by the gate. The accounting is *honest* (skips are
  recorded with reasons), but the invariant "verification results reflect what actually
  executed" is met vacuously — the runtime ships a validation tier that never fires.
- Impact: mutation quality is judged structurally only; the "test suite" evidence in the
  critic loop is absent.
- Recommended fix: thread `sandbox` into the runtime-built engine and map
  `run_tests`/`test_paths`/`expected_manifest_hash` in `CriticValidatorAdapter` (or delete
  the unreachable tiers and say so in docs).
- Missing test: a wiring-level test asserting which checks a real runtime artifact
  exercises.

### [F-25-09] Failing deterministic validation leaves the worker's already-applied file mutations in the workspace; the rollback path is orphaned
- Severity: Medium
- Confidence: confirmed
- Category: correctness
- Component: validation/engine + coder/fs_write_tools + pipelines/builtin
- Location: src/paa/pipelines/builtin.py:1014-1088 (retry loop re-executes against the mutated
  tree; `VALIDATION_FAILED` at :1057-1082 carries no revert), src/paa/coder/fs_write_tools.py:723-774
  (tools apply immediately), :138-145 (`FsWriteSession.rollback_all` — no caller in `src/`)
- Root cause: the coder write tools commit bytes to the workspace during execution, but the
  deterministic gate that would refuse the artifact runs afterwards (on the output dict); a
  FAIL verdict retries the step without unwinding the failed attempt.
- Trigger: a worker whose patch applies (jail+hash checks pass) but fails AST/schema
  validation at the critic.
- Expected: skill invariant "Validation gates mutations before side effects"; or at minimum
  a revert on `FAIL_REJECT_RETRY`.
- Actual: the failing attempt's bytes stay; the next attempt diffs against them; if the
  retry passes, earlier rejected edits may still be in the tree, and the ledger's
  `MUTATION_COMMITTED` then attests a tree that includes never-approved bytes.
- Impact: workspace state diverges from what validation approved; drift/rollback tooling
  (`workspace.py` backup/restore) has no production trigger for this case.
- Recommended fix: call `rollback_all()` (or apply the last journal) on deterministic
  rejection in the pipeline's retry path, or persist journals to the ledger (the module
  already marks that "Wave 2") so recovery can undo them.
- Missing test: pipeline-level test — step 1 fails validation after `apply_patch` succeeded;
  assert the workspace bytes are restored before the retry.

### [F-25-10] The ADR-0035 unqualified-delete rule is defeated by trailing tokens after the table name in flattened argv lists and by quoted identifiers
- Severity: Medium
- Confidence: confirmed
- Category: security / correctness
- Component: agents/policy (ADR-0035 enforcement)
- Location: src/paa/agents/policy.py:52 (pattern), :85-98 + :374-393 (`_flatten`
  space-joins argv lists; `_render` newline-joins parts — the terminator `\n` only fires
  at the *end* of a flattened value), :56-65 (one matcher for SAFE block and risk score)
- Root cause: the pattern requires `\w+` then `\s*(;|\n|$)`; any character after the table
  name on the flattened line (a trailing argv token, a closing quote) defeats it. The
  ADR's fix made the terminator set match the renderer's *separator*, but `_flatten` joins
  list *elements* with spaces, so argv-shaped commands only end at a newline when the
  delete is the last token of its value.
- Trigger: plan step `{"command": ["psql","-c","DELETE FROM users","--no-psqlrc"]}` (regex
  probe: no match → risk 0.0 → AUTO mode approves without a human gate) or
  `{"command": "psql -c \"DELETE FROM users\""}` (no match, ever).
- Expected: ADR-0035's contract — an unqualified delete scores 0.8 and is refused under
  SAFE wherever it sits.
- Actual: probe results — bare text forms match (the ADR fix works); argv-with-trailing-arg
  and quoted-SQL forms do **not** match; `DELETE FROM public.users` does not match
  (documented as open in ADR-0035 §"What this ADR does not decide", :118-125 — parked, not
  re-reported here).
- Impact: the exact hole ADR-0035 closed (position/format-dependent verdicts on an
  unrecoverable operation) is reopenable by how the command is spelled; SAFE mode's
  "hard-block anything unrecoverable" promise (policy.py:246) fails for these forms.
- Recommended fix: per-value scanning (flatten each step value to its own scanned line) or
  a pattern tolerant of trailing tokens/quotes, e.g.
  `\bDELETE\s+FROM\s+[\w."'` + backtick + `\[\]]+` with the ADR-0035 terminator set; decide the
  schema-qualified question the ADR parked.
- Missing test: `tests/agents/test_policy.py` near-miss cases are plain-text; add argv-list
  and quoted-SQL forms asserting 0.8/blocked.

### [F-25-11] A deeply nested worker-supplied `payload_schema` raises `RecursionError` out of the schema gate
- Severity: Low
- Confidence: confirmed
- Category: robustness
- Component: validation/schema_validator + engine
- Location: src/paa/validation/schema_validator.py:212-218, 221-400 and
  core/json_schema.py:389-437 (both walks recurse per nesting level, unbounded); src/paa/validation/engine.py:306
  has no guard; contrast the manifest door's `MAX_MANIFEST_DEPTH` iterative walk at
  attest/verify.py:101-105, 159-185 which solves exactly this problem
- Root cause: schema nesting depth is attacker-influenced (worker output dict) and the
  recursive walk has no policy limit.
- Trigger: `payload_schema` nested ~50k levels (probe: `RecursionError` raised out of
  `validate_instance`).
- Expected: hostile input becomes a finding, never an exception (the package's own
  contract, `validation/__init__.py:1-12`).
- Actual: in the wired path `CriticReviewer._deterministic` catches it and fails closed
  (reasoning.py:313-317), so the gate is safe but the taxonomy degrades to a bare
  "validation_engine: maximum recursion depth exceeded" finding; direct callers of
  `engine.validate` (raise_for_verdict consumers) get a crash instead of a verdict.
- Impact: fail-closed DoS of validation; inconsistent with the module's "findings, not
  exceptions" contract.
- Recommended fix: depth-bound `validate_instance`/`schema_shape_errors` (reuse the
  attest verifier's iterative pattern or a `max_schema_depth` knob).
- Missing test: hostile-schema test asserting a bounded finding instead of a raise.

### [F-25-12] `PytestRunner` drops `killed_reason` and `truncated_output` — an OOM/heartbeat kill is recorded as "unexpected pytest exit code None"
- Severity: Low
- Confidence: confirmed
- Category: observability / testing
- Component: validation/test_runner
- Location: src/paa/validation/test_runner.py:203-287 (`parse` reads `exit_code`, `stdout`,
  `stderr`, `timed_out`, `duration_ms` only; `SandboxResult.killed_reason` —
  sandbox/base.py:437-447 `"timeout"|"start_timeout"|"memory"|"heartbeat"|…` — and
  `truncated_output` at :448-449 are never consulted or propagated to `PytestResult`)
- Root cause: the parse layer predates/neglects the sandbox's kill taxonomy.
- Trigger: suite OOM-killed mid-run (memory_mb=512 at :141, watchdog/cgroup kill), or a
  heartbeat kill, or output past the capture cap.
- Expected: the skill's invariant — verification results reflect what actually executed;
  the ledger payload distinguishes *why* a suite died.
- Actual: verdict is correctly FAIL (`ok` requires exit 0), but `failure_reason` is
  "unexpected pytest exit code None" and partial counts from the truncated output are
  recorded as if meaningful; a truncated summary can also flip a passing run into a bare
  "0 passed" FAIL (conservative direction, still mislabelled).
- Impact: evidence cannot distinguish OOM from other kills; the "Test runner killed by OOM
  mid-suite — what is recorded?" question answers "a misleading reason string".
- Recommended fix: carry `killed_reason`/`truncated_output` into `PytestResult.to_payload`
  and prefer them in `failure_reason`.
- Missing test: `test_test_runner.py` builds `SandboxResult`s but never sets
  `killed_reason="memory"`/`truncated_output=True`; add both.

### [F-25-13] `WorkspaceSnapshot.restore()` writes manifest paths with no traversal validation (latent primitive; currently uncalled)
- Severity: Low
- Confidence: confirmed
- Category: security (latent)
- Component: validation/workspace
- Location: src/paa/validation/workspace.py:354-375 (`backup / relative`, `root / relative`
  with `relative` taken verbatim from any `dict[str,str]` manifest — the docstring at
  :279-281 explicitly supports "a manifest deserialised from the ledger"), :377-387
  (`remove_extraneous` unlink loop is safe — paths come from `capture`)
- Root cause: unlike `patch.safe_relative_path`, restore never re-derives/validates the
  relative path against the root.
- Trigger: future caller passing a ledger-sourced manifest containing `../…` or absolute
  segments; today `WorkspaceSnapshot.restore` has no production caller (recovery uses its
  own snapshotter, ledger/recovery.py:1860).
- Expected: a restore bound to the root cannot write outside it.
- Actual: `root / "../../etc/cron.d/x"` escapes.
- Impact: none today (dead code path); a loaded gun for the first caller.
- Recommended fix: validate each relative path with the same rules as
  `safe_relative_path` (or reuse it) before any `copy2`/`unlink`.
- Missing test: restore-with-hostile-manifest case.

### [F-25-14] Drift detection is blind to symlinked files: a planted symlink does not register as drift
- Severity: Low
- Confidence: confirmed
- Category: correctness / security
- Component: validation/workspace + engine
- Location: src/paa/validation/workspace.py:224-226 (symlinked files are skipped into
  `skipped`, which never enters `manifest_hash` at :232-240); src/paa/validation/engine.py:379-400
  (`_check_drift` compares only `manifest_hash`, ignores `snapshot.skipped`)
- Root cause: symlinks are excluded for good walk-safety reasons, but the *delta* between
  "no symlink" and "symlink present" is invisible to the hash.
- Trigger: post-checkpoint addition of `ws/link -> /etc/passwd`; crash-recovery drift check
  runs and reports no drift.
- Expected: "a mismatch raises ReplayIntegrityError instead of resuming onto a workspace
  that has silently drifted" (src/paa/validation/workspace.py:10-13) — a new symlink is drift.
- Actual: manifest hash unchanged → `has_drifted` False; `skipped` surfaces only as a count
  in `to_payload` (:266), which the engine never reads.
- Impact: a symlink-escape foothold can be planted without tripping the recovery integrity
  check that exists to catch exactly this class of silent change.
- Recommended fix: fold `tuple(sorted(skipped))` into the manifest hash (or fail the drift
  check when `skipped` is non-empty and the checkpoint recorded none).
- Missing test: capture → add symlink → same expected hash → `has_drifted` should be True.

### [F-25-15] Pure-insertion hunks are applied with no content verification at all
- Severity: Low
- Confidence: confirmed
- Category: correctness
- Component: validation/patch
- Location: src/paa/validation/patch.py:692-699 (`_locate`: `if not needle: return
  max(0, min(expected, len(haystack)))` — declared position clamped, nothing matched)
- Root cause: an insertion hunk that carries zero context/removed lines has nothing to
  verify, so any position (clamped) accepts it.
- Trigger: hunk `@@ -500,0 +500,5 @@` against a 10-line file → inserted at EOF,
  `applies_cleanly=True`; a mid-file `@@ -50,0 +50,5 @@` against an unrelated file inserts
  at line 50 of whatever happens to be there.
- Expected: a plan that "cannot fail on hunk logic" (:34-38) should still not silently
  relocate content; git apply likewise accepts position-less inserts but this is an
  LLM-authored-patch context where the declared position is exactly the error-prone part
  (patch.py:81-89's own rationale).
- Actual: applies cleanly; only `line_offset` hints at the clamp.
- Impact: silently misplaced insertions pass the gate; content is never corrupted, but the
  resulting file is not what the diff author described.
- Recommended fix: require at least one context line for non-append insertions, or flag
  `no_context_insertion` in the plan entry and let the engine treat a large clamp as a
  failure.
- Missing test: insertion hunk far past EOF / against a shape-different file.

### [F-25-16] `DELETE` patches never verify the file content matches the patch's old side
- Severity: Low
- Confidence: confirmed
- Category: correctness
- Component: validation/patch
- Location: src/paa/validation/patch.py:535-550 (DELETE branch checks only
  `target.is_file()`; `hunks_applied=len(file_patch.hunks)` is recorded without applying
  or matching anything)
- Root cause: deletion is planned from the path alone; the hunks (whose `source_lines`
  describe the file being deleted) are decorative.
- Trigger: patch declaring deletion of `config.py` with garbage hunks → file deleted
  regardless of content.
- Expected: `git apply` semantics (deletion requires the old side to match); or the plan
  should not claim `hunks_applied`.
- Actual: applies cleanly; journal hashes only guard plan→apply staleness, not content.
- Impact: an LLM that mistargets a deletion succeeds silently; `hunks_applied` in the
  payload is a false statement.
- Recommended fix: verify `source_lines` against the file (cheap: the file is already read
  for the hash) or report `hunks_applied=0` for deletes.
- Missing test: delete patch with non-matching old side.

### [F-25-17] Artifact-controlled `test_paths` strings are appended to the pytest argv unvalidated
- Severity: Low
- Confidence: confirmed
- Category: security (defense-in-depth)
- Component: validation/test_runner + engine
- Location: src/paa/validation/test_runner.py:178-179 (`command.extend(extra_args);
  command.extend(test_paths)` — no leading-dash check), src/paa/validation/engine.py:418-421 (artifact passes
  `test_paths` through)
- Root cause: pytest treats `-…` arguments as options; a test path beginning with `-`
  injects flags (`-p <plugin>` loading a workspace-resident module, `-c <file>`,
  `-o` ini overrides), all inside the sandbox but able to alter what the suite measures
  (e.g. disable assertion rewriting via a plugin).
- Trigger: `ValidationArtifact(run_tests=True, test_paths=("-p","evil_plugin"))`.
- Expected: tool-surface discipline shown elsewhere (git pathspec meta-characters refused at
  git_tools.py:160, :442-468) applied to pytest args.
- Actual: appended verbatim.
- Impact: bounded by sandbox containment (network off, isolation declared per-run), but it
  undermines "the suite ran and passed" semantics.
- Recommended fix: refuse leading `-` (or pass paths after `--`).
- Missing test: dash-leading test path refusal.

### [F-25-18] Runtime validator construction fails open: validator-unavailable leaves the critic model-only
- Severity: Low
- Confidence: confirmed
- Category: security (fail-open posture)
- Component: runtime
- Location: src/paa/runtime.py:1628-1629 (`except Exception: log.warning("runtime.validator_unavailable")`
  — the critic then runs with `validation_engine=None`; reasoning.py:280-281 treats a None
  validator as "pass deterministic stage")
- Root cause: import/construction failure of first-party validation code is absorbed as a
  warning instead of a refusal.
- Trigger: any import error in `paa.validation.engine` at boot.
- Expected: RFC §13 posture — the deterministic gate is load-bearing; its absence should be
  loud and refusing, not a downgrade to LLM-only review.
- Actual: boot continues; artifacts validated by the model alone; one log line.
- Impact: unlikely trigger (first-party import), but the failure direction is open.
- Recommended fix: make validator construction a hard startup failure (or at minimum flip
  the critic to fail-closed when `validation_engine is None` in non-dev modes).
- Missing test: boot-with-broken-validation test asserting refusal or loud degrade.

### [F-25-19] Docstring says ordinary failures accumulate; any schema error short-circuits all later checks
- Severity: Nit
- Confidence: confirmed
- Category: docs / consistency
- Component: validation/engine
- Location: src/paa/validation/engine.py:28-31 ("Ordinary failures accumulate …") vs
  :309-314 (`"structural_failure": bool(errors)` — any schema error, including a trivial
  type mismatch, is a hard failure and short-circuits at check 1 via :268-280)
- Root cause: schema errors are classified as structural per se.
- Trigger: payload with one wrong-typed field and (say) a malicious patch: the patch check
  never runs.
- Expected: docstring and behavior agree (either accumulate, or document that any schema
  error short-circuits).
- Actual: mismatch; safety direction is fine (checks 2-4 are skipped only when the artifact
  already failed its cheapest check).
- Recommended fix: set `structural_failure` only for schema-shape errors
  (`schema_error=True` rows) and let instance errors accumulate.
- Missing test: none needed beyond doc alignment; existing
  `test_an_ordinary_failure_accumulates_instead_of_short_circuiting` covers patch only.

### [F-25-20] `_atomic_write` fsyncs the file but not the parent directory
- Severity: Nit
- Confidence: confirmed
- Category: robustness
- Component: validation/patch
- Location: src/paa/validation/patch.py:827-852 (`os.fsync(stream.fileno())` at :844;
  no `os.fsync(dir_fd)` after `os.replace` at :845)
- Root cause: the comment ("without it the rename can be durable while the data is not")
  covers half the durability story; without a directory fsync the rename itself may be lost
  on power failure.
- Trigger: crash/power-loss immediately after `os.replace`.
- Expected: journal+rollback design assumes writes survive.
- Actual: post-crash the file can revert to its pre-patch name/content.
- Recommended fix: open the parent dir and fsync it after replace (POSIX).
- Missing test: not unit-testable meaningfully; note in the durability doc.

### [F-25-21] Mixed-line-ending files are rewritten to a single newline style on modify
- Severity: Nit
- Confidence: confirmed
- Category: correctness (cosmetic)
- Component: validation/patch
- Location: src/paa/validation/patch.py:567-568, 610 (`newline = "\r\n" if "\r\n" in text else
  "\n"` then `newline.join(new_lines)` — every line gets the majority ending)
- Root cause: line style is decided per file, not per line.
- Trigger: patching one line of a file with mixed CRLF/LF.
- Expected: preserve each line's original ending.
- Actual: whole file normalized to CRLF; the diff the author wrote does not describe the
  byte-level result (hash/drift effects downstream).
- Recommended fix: per-line ending preservation (map original endings onto untouched lines).
- Missing test: mixed-ending modify case.

### [F-25-22] Attestation verifier's `ok` is integrity-only: a bundle whose test rows are 100% asserted (nothing observed) verifies OK, and neither environment nor tool versions are verified
- Severity: Roadmap gap
- Confidence: confirmed
- Category: consistency / docs
- Component: attest/verify (Scenario J)
- Location: src/paa/attest/verify.py:597-639 (`observed == 0` → warning only; `ok` at :627 is
  the conjunction of integrity checks), :503-523 (signature door never checks
  `tool_version` against anything; signed header includes it at :528 but no policy), and no
  field anywhere in the format for pytest/python/toolchain versions or environment
  (format.py:49-56 six fixed sections)
- Root cause: the format records what the producer *claims* (with observed/asserted
  provenance) but the verifier's binary verdict speaks only to tamper-evidence.
- Trigger (Scenario J): a change bundle claims test success that never ran — if produced by
  the honest builder, rows are `asserted`, `exit_code: null` (bundle.py asserted-row
  construction), verify returns ok=True plus the warning "every test row is asserted…" and
  `observed_tests=0`; a fabricated *observed* row is caught only when its evidence digest
  is absent from the index (verify.py:991-999). A re-signed bundle with a fresh self-asserted
  key verifies intact with the "self-asserted key" wording (verify.py:1041-1049), and
  `hmac-dev-fallback` bundles fail signature outright (format.py:147-158 — correct fail-closed
  behavior, with the forgeability warning at verify.py:602-606).
- Expected: the acceptance question — "does offline verification detect a fabricated or
  altered result?" — is answered *partially*: alteration yes (bytes/chain/signature);
  fabrication yes at the row-citation level; but "the tests passed" as a claim is not a
  verdict input, and the conditions under which the tests ran (tool versions, env) are
  unsigned claims about nothing checkable.
- Actual: reviewer must read warnings; any consumer keying on `ok` alone sees success.
- Impact: honest gap, deliberately surfaced (warnings, observed/asserted split, CLI prints
  both at cli/attest.py:478-491) — this is a roadmap gap toward "verification results
  reflect what actually executed", not a defect.
- Recommended fix: add a `tests_all_asserted` policy knob (fail or require `--allow-asserted`)
  and sign the runner environment (pytest/python versions, host fingerprint) into the
  signed header so reviewers can at least see what they are trusting.
- Missing test: end-to-end Scenario J test — builder emits all-asserted tests; assert the
  verdict/warning contract.

## Tests inspected

- tests/validation/test_ast_scanner.py (620 LOC): rule-inventory completeness, per-denied-
  module/attribute/builtin refusal, allowlist-wins, depth limit, hostile-input no-raise,
  serialisation. **No adversarial bypass corpus** (see F-25-02/03/04; the suite even pins
  `from os import *` as non-blocking, test_ast_scanner.py:537-559).
- tests/validation/test_engine.py (429): documented check order (:85), tests-don't-run-after-
  security-failure (:115), CRITICAL short-circuit (:137), accumulation (:158), no-check FAILs
  (:221), drift (:304-325), determinism (:403). Uses `_StubRunner` (subclass of PytestRunner
  with a canned `run`) — exercises real engine logic; no test of sandbox-spawn failure
  propagation; no test that a `$ref` schema fails the *check* path.
- tests/validation/test_patch.py (557): traversal/absolute/control-char/symlink escapes,
  planning purity, malformed hunks, offset-without-content-fuzz, rollback/journal, UTF-8,
  digest transport-normalisation. Missing: `-- `-leading removed lines (F-25-07), no-context
  insertion (F-25-15), delete-content mismatch (F-25-16).
- tests/validation/test_schema_validator.py (617): boolean schemas at every depth, combinators,
  malformed keyword values as schema errors, `$ref` rejection (validate path only, :294),
  strict mode, key-shape table coverage. Missing: `$ref` via `check` (F-25-05), unknown type
  name (F-25-06), deep-schema recursion (F-25-11), bool/int enum conflation.
- tests/validation/test_test_runner.py (352): missing-pytest FAIL, no-tests-collected FAIL,
  zero-collected-with-exit-0 FAIL, timeout FAIL, real pass, ledger shape. Missing: OOM/
  heartbeat `killed_reason`, `truncated_output` (F-25-12), dash-leading test paths (F-25-17).
- tests/validation/test_workspace.py (378): determinism of manifest, excludes, symlinks
  skipped/not walked, unreadable files, backup/restore round-trip. Missing: symlink-addition
  drift (F-25-14), hostile-manifest restore (F-25-13).
- tests/coder/test_git_host_exec_gate.py (124): fsmonitor/clean-filter/hook non-execution and
  explicit refusal — all planted in the two locations the gate scans; **no worktree-config
  or subdirectory-attributes case** (F-25-01).
- tests/coder/test_git_integrity.py (282, names read): classifier table, bounded refusal,
  probe failure/timeout, attributes scan (pins that subdirectory attributes are ignored,
  :209).

## Conclusions

- The validation package's *engineering quality* is high: honest accounting (`checks_run`,
  skip reasons, empty-artifact FAIL), deterministic-by-construction checks, plan-then-apply
  patch transactionality with hash-reverified TOCTOU protection, and a test runner that
  genuinely refuses to fake a pass (pytest-missing, zero-collected, timeout, unexpected exit
  codes all FAIL; `passed > 0` is required).
- However, the two controls the security documentation advertises most loudly — the
  deny-by-default AST gate and the host-git integrity gate — are both defeatable by
  constructs an LLM worker can emit trivially. F-25-01 is a Critical, empirically
  reproduced host-command-execution bypass of ADR-0047 via git worktree config; F-25-02/03
  are verified scanner bypasses (aliasing, reflection, wildcard imports) with zero blocking
  findings.
- The engine's pipeline order and fail-closed behavior at the critic seam are correct as
  traced; the real ordering gap is *architectural*: the wired gate runs after the coder's
  write tools have already mutated the workspace and has no revert path (F-25-09), and two
  of the five documented checks are unreachable from production wiring (F-25-08).
- Schema-gate weaknesses are mostly *documented* subset limitations (ADR-0028), but the
  `check()` path's missing `$ref` screen (F-25-05) and the silent unknown-type pass
  (F-25-06) let schemas the gate cannot enforce validate as clean — the exact
  "validator accepting schema it cannot enforce" case in scope.
- Scenario J: offline verification reliably detects altered bundles and uncited evidence;
  it does not — and does not claim to — verify that asserted work happened, nor the
  environment/toolchain it ran on (F-25-22). The observed/asserted split plus warnings are
  the honest mitigation; `ok` alone overstates.

## Unresolved concerns

1. **F-25-01 blast radius across backends**: whether `git_stage`/`git_status` are reachable
   in each permission mode under each deployment (the coder tools prompt in ASK, refuse in
   PLAN) is a permissions question owned by other agents; the execution mechanism itself is
   confirmed.
2. **Concurrent workspaces**: `repo_config_gate` probes then the tool call runs (TOCTOU
   window between git_tools.py:360 and the spawn). With `-c core.fsmonitor=false` the
   fsmonitor half is closed in that window; a *filter* written between probe and `add` by a
   concurrent session is not covered by any forced flag. Single-session loops are
   sequential; multi-session/multi-agent sharing of one workspace was out of my depth.
3. **`sandbox/base.py` full contract** (spawn-failure paths that raise `SandboxError`
   through `engine._check_tests`) — I read the result model, not every backend; the fail-
   closed catch at reasoning.py:313-317 contains the risk, but a dedicated test is missing.
4. **`paa.observe.bundle.snapshot_manifest`** used by the verifier's workspace door
   (verify.py:999) — its excludes/symlink policy vs `WorkspaceSnapshot.capture` may differ;
   a cross-agent question for the observe owner.
5. **ADR-0035's parked items** (`git push -f` spelling, `rm -rfv`, schema-qualified tables,
   `TRUNCATE` without `TABLE`) are recorded as open in the ADR; I did not re-report them as
   defects, but F-25-10 shows the *pattern shape* itself (terminator-based) is the deeper
   issue.
6. **Marketplace signing backend** (`paa.marketplace.signing`) — verify.py delegates Ed25519
   verification there; agent-05's territory. The fail-closed behavior when `cryptography`
   is absent is confirmed from format.py:147-150 only.
