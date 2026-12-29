<!-- ORCH-DIGEST:START -->
agent: W1-DREV-311 | role: DELTA reviewer (independent, read-only on source) | task: W1-DREV-311 | issue: #311
status: DONE
scope: improvement commits 2f9408ed..a1dbc15b (aa87a79c, eb2664cf, a1dbc15b) on fix/311-claude-code-acp-bridge-pin
code_commits: none | files_changed: 1 (this report only)
tests: added 0, changed 0 (reviewer); scoped run: [RAN changed test files 3x -> 186 passed, 5 skipped each] [RAN pytest tests/acp tests/thread tests/agents -p no:cacheprovider -> 1396 passed, 5 skipped] [RAN pytest tests/conventions -p no:cacheprovider -> 277 passed] ruff 0 / mypy 0 on the 4 touched src modules; scripts/status.py --check OK
findings: BLOCKER 0 | MAJOR 1 (R-311-D003, OUT of this PR - ticket) | MINOR 2 (R-311-D001 seam half of the spaced pin unpinned; R-311-D002 prose sites of the honesty fix unpinned + one stale sentence) | NIT 1 (R-311-D004 bundle)
verdict: APPROVE-WITH-CHANGES (two small in-PR additions; the MAJOR lives in command_adapter.py/engine.py and goes to a ticket)
FIXED dispositions verified by hunk-revert in a scratch worktree: R-001 (5 tests fail), R-003/T002 (5 fail), R-002 ACP-door re-check (swap test FAILS with COMPLETED; moved-back mutant killed), R-005 resolver half (fails), R-006 (2 fail), T006 (5 fail), R-004 (4 fail), T007 (5 fail), R-007 (2 fail), R-008 (1 fail). Survivors: seam-side spaced pin; prose sites; __copy__ alone.
ownership_violations: none (acp_adapter.py is outside the IMPR brief's write-set but granted by ORCH: 01-work-ledger.md:132, COMMS DECISION 2026-12-29T11:45:06Z item 2; hunk +6/-1)
deferred_dependencies: 1 WITH an ORCH decision + ticket-ready note (manifest._check_binding env cross-check: W1-IMPR-311.md §9); 1 HANDED OFF WITHOUT a decision (the OUTCOME_UNKNOWN mapping FINDING, COMMS:60 - the 11:45:06Z DECISION answered only QUERY + NEEDs) -> flagged as R-311-D003
out_of_scope_findings: 2 (command_adapter.py outcome mapping; thread engine's STARTED-then-dangling segment on an execute-time refusal)
routing files: src/paa/agents/manifest.py and tests/agents/test_dispatch.py byte-identical to origin/main (blob b1d57872…, a3aa5bae… at main, HEAD and worktree)
least_confident_about: real-install operability of the first-line-exact probe (no npm, no tarball on this host; the single recorded observation was stdout-only on an extracted tree)
confidence: high on the mechanism (every FIXED disposition re-verified by reverting its hunk in /tmp/drev-311); med on operability
<!-- ORCH-DIGEST:END -->

# W1-DREV-311 — delta review of the improvement commits, issue #311 (pinned Claude Agent ACP bridge)

Range `2f9408ed..a1dbc15b` (IMPROVE_BASE = the implementer's final commit). Method: blind pass on the diff
`git diff 2f9408ed..HEAD -- . ':!README.md'` and the changed code in context FIRST; improver report and the two
earlier reviews read only after the revert experiments were done. Labels: **FACT** = read in the tree or produced
by a shown command; **INFERENCE** = reasoned from cited facts; **UNVERIFIED** = not checked.
Scratch: `git worktree add --detach /tmp/drev-311 a1dbc15b`, used with `PYTHONPATH=/tmp/drev-311/src`
(`paa.__file__` confirmed under the scratch), `git worktree remove --force` and helper scripts deleted; the real
worktree is clean at `a1dbc15b` on its branch before and after (`git status --short` empty).
Disclosure on the order of reading: the ownership check for `acp_adapter.py` (`COMMS.md:58-59,62`,
`01-work-ledger.md:132`) was read between the blind read of the diff and the revert experiments, to settle the
write-set question; it exposed two improver COMMS lines (a NEED and a QUERY about R-006) and the ORCH decision, not
the report. Every finding in §3 was formed in the blind read; the improver report and the two reviews were read
only after the last revert experiment.

## 0. Blind-pass summary (formed before reading any report)

The three commits do five things: (1) make the `claude-agent-acp` row, its comment, the resolver docstring and the
ADR say what the five-file digest covers and what it does not; (2) harden `PinnedArgv` so it cannot be built hollow;
(3) hold the manifest's env release to the row's allowlist and the `--version` answer to the exact pin in
`HarnessRunner.prepare`; (4) refuse a `PinnedArgv` at `HarnessRunner.execute` by name instead of running a stdio
server to timeout; (5) re-check the identities in `AcpSubagentAdapter.invoke` right before `client.start`.
My independent findings before the reports were: the seam-side spaced pin had no test; the prose sites had no lock
and one sentence was already stale; and the `execute()`-time refusal is misrecorded by both callers (command door:
`OUTCOME_UNKNOWN` + parked; thread door: a STARTED row then a dangling segment closed as "interrupted"). All three
are reported below; none of them was contradicted by the reports.

## 1. FIXED dispositions — is each really fixed, does the test exist, does it FAIL when the hunk is reverted

All rows: `[RAN` in the scratch worktree, HEAD `a1dbc15b`, one mutation at a time, file restored from git after`]`.

| Disposition (improver) | Code at HEAD (FACT) | Test exists / asserts specific behaviour | Reverted hunk → result |
|---|---|---|---|
| **R-311-001 MAJOR** honesty text | `src/paa/thread/harness.py:906-957` (row comment), `:972-1004` (`known_bypass_paths`, 10 entries, no newlines, no terminal periods — counted), `src/paa/acp/claude_agent.py:13-27` (docstring), `:90-101` (`ENTRY_FILES` comment); grep at HEAD for "chain that decides" / "before anything else" / "no further check" / "a manifest or thread" over the 3 src files + ADR + CHANGELOG → none | `tests/thread/test_harness_rows.py:646` `…with_its_negation` (each surface shares a sentence with its negation; one sentence per entry), `tests/acp/test_claude_agent_adapter.py:1180-1250` `TestTheDisclosureFollowsTheCode` (run the resolver/door, then read the row) | `known_bypass_paths` block restored to 2f9408ed's → **5 failed** (rows polarity, unlisted first-party file, manifest env, recheck window, every-surface polarity). **But** the three PROSE sites restored to 2f9408ed's text → **43 passed, 2 skipped, nothing fails** → R-311-D002 |
| **R-311-003 / R-311-T002** empty identities, launched file not verified | `src/paa/thread/harness_runner.py:137-157` (`__new__`: no argv / no identities / `argv[0] ∉ package_root/identities` → `ACP_BRIDGE_UNPINNED`), `:166-182` (`__copy__`/`__deepcopy__` rebuild through `__new__`) | `…cannot_be_built` ×3 (`:866-905`), `…resolver_verified_nothing…` / `…launches_an_unverified_file…` refuse before any probe (`specs == []`) (`:908-940`) | the 3 `__new__` checks removed → **5 failed** |
| **R-311-002** ACP-door `ensure_unchanged()` before `client.start` | `src/paa/agents/acp_adapter.py:286-290`, inside the existing `try`, immediately before `client.start` (`:291-301`); a replaced file → `except Exception` → `FAILED`, detail `ThreadError: ACP_BRIDGE_REPLACED: …`, `_teardown` (`:473-492`) is best-effort so the never-started client's `close()` is harmless | `tests/acp/test_claude_agent_adapter.py:1134` swap injected in the client factory; asserts `outcome is FAILED`, the name and `dist/serve.js` in the detail, `clients[0].started is None`, one probe spec | line removed → **FAILS `InvocationOutcome.COMPLETED`**; line moved back before the factory → **FAILS `COMPLETED`** (placement pinned) |
| **R-311-005** spaced pin | `harness_runner.py:78-87` `exact_pin` (`removeprefix("==").strip()`); used by resolver compare `claude_agent.py:353,383`, hint `:354`, seam probe `harness_runner.py:349-353`; the validator admits `==\s*X.Y.Z` (`harness.py:105`), so `strip()` covers every form the grammar allows | `tests/acp/test_claude_agent_adapter.py:374` resolver with `== 0.120.1` row → `package_version == "0.120.1"`; hint without the space | resolver back to `removeprefix("==")` → **1 failed**; `exact_pin` without `.strip()` → **1 failed**. **Seam side**: probe compare `!= binding.version_range.removeprefix("==")` instead of `exact_pin` → **192 passed, 5 skipped — SURVIVES** → R-311-D001 |
| **R-311-006** named refusal at `execute` | `harness_runner.py:376-390` raises `ACP_BRIDGE_DOOR_REFUSED` before either launch path (recorder and `Sandbox.run`); details `harness`, `package_name`, `binding` | seam test (only the probe spec ran, name + `details["harness"]`), `:1118` `CommandSubagentAdapter` end to end (no launch spec, name in the detail — outcome deliberately NOT pinned) | back to the old `ensure_unchanged()` → **2 failed** |
| **R-311-004** env release held to the row (launch seam) | `harness_runner.py:314-332`, before the probe; `unlisted` names in details; scoped to bridge rows | `…release_carrying_a_name_outside_the_rows_allowlist…` ×3 (`specs == []`, `details["unlisted"]`), `…an_acp_manifest_releasing_an_unlisted_name…` (no client built) | block removed → **4 failed** |
| **R-311-T006** probe held to the exact pin | `harness_runner.py:341-358` first output line `== exact_pin`, else `ACP_BRIDGE_PIN_MISMATCH` with bounded `observed` | `…probe_that_prints_anything_but_the_exact_pin…` ×5, `…probe_output_whitespace_is_tolerated` ×3 | block removed → **5 failed** |
| **R-311-T007** manifest self-check | `claude_agent.py:148-191` `_require_valid_manifest`, called at `:352` before `which()` | `TestTheShippedManifest` shape + 5 broken manifests with `PATH=""` | call made a no-op → **5 failed** |
| **R-311-007** bounded installed strings | `claude_agent.py:136` (`_MAX_OBSERVED_CHARS=128`), `:372-373`, loop quotes the pinned values | `…long_installed_string_is_bounded…` ×2 (sentinel tail absent, every str detail ≤ 128) | cuts removed → **2 failed** |
| **R-311-008** copy-safe `PinnedArgv` | `harness_runner.py:166-182` | `copy.deepcopy` inside `test_the_right_pin_resolves…` | `__copy__`+`__deepcopy__` removed → **1 failed** (`TypeError: … 5 required keyword-only arguments`). `__copy__` alone removed → **87 passed, survives** (only `deepcopy` is exercised; NIT) |

Aggregate fail-before reproduced: src at 2f9408ed with HEAD's tests → `tests/acp/test_claude_agent_adapter.py`
**30 failed, 57 passed, 2 skipped** (improver recorded 30/56/2 before its follow-up added one test — consistent);
rows file `-k ClaudeAgentAcpBridgeRow` → 1 failed, 29 passed.

The other TREV P1/P2 cases the brief listed: each has a test at HEAD (read, FACT): symlink swap at the resolver and at
`ensure_unchanged`; replacement during the probe (pre-existing) and between `prepare` and `client.start`; trailing
whitespace in probe output (×3); wrong package/right version (`@zed-industries/claude-code-acp@0.120.1`); seven more
wrong-version spellings; unreadable entry (pre-existing, skipped as root); interpreter absent from the child PATH,
present on the operator PATH only, absolute-absent, bare `env`, `env sh` positive; duplicated manifest paths;
tarball-vs-installed (two `PAA_TEST_CLAUDE_AGENT_TARBALL`-gated tests — **UNVERIFIED**, no tarball on this host:
`/tmp/impl-311` absent; they collect and skip by name). Not covered: a hollow identity ENTRY `(("dist/index.js", ()),)`
— constructible (FACT, scratch), refused only at the re-check after the probe (NIT, D004).

## 2. REJECTED / DEFERRED dispositions — is the evidence or reason real and sufficient

- **`manifest.py::_check_binding` cross-check — DEFERRED by ORCH.** FACT: ORCH DECISION `COMMS.md:62`
  (2026-12-29T11:45:06Z) item 3 "manifest.py::_check_binding env cross-check is DEFERRED to a follow-up (ticket-ready
  note in your report)"; `01-work-ledger.md:132` repeats it. **Ticket-ready note exists**: `reports/w1-improve/W1-IMPR-311.md`
  §9 (Title / What / Why / Risk-scope / test sketch). Sufficient: the hole is closed at launch (`ACP_BRIDGE_ENV_UNLISTED`,
  verified above on both adapter doors), so deferral changes WHEN an operator finds out, not WHETHER. The launch-time gate
  is a deliberate scope choice (bridge rows only; `test_a_non_bridge_row_is_untouched_by_the_seam` passes `NODE_OPTIONS`
  through for a plain row) — the generalisation is a DO-LATER, not a band-aid.
- **R-311-009 partly REJECTED** — the implementer's report text and the literal-`\n` trailers on the five earlier commits:
  FACT `git log --format='%(trailers:key=Task,valueonly)'` is empty for b3d21fdb..2f9408ed and `W1-IMPR-311` for the three
  improvement commits; the IMPR brief itself says those trailers are "the orchestrator's to fix". Fine.
- **HANDED OFF WITHOUT AN ORCHESTRATOR DECISION — flagged (→ R-311-D003):** the improver's FINDING
  (`COMMS.md:60`) that `CommandSubagentAdapter` maps the named pre-spawn refusal to `OUTCOME_UNKNOWN`. The DECISION at
  11:45:06Z says "answering QUERY + NEEDs" and lists three items (keep refusal at execute; `acp_adapter.py` extension;
  manifest deferral) — the FINDING is not among them; the report carries it as a residual bullet (§6) with no ticket note.
  I add the thread-door half below (the improver did not name it).
- Mentioned inside §9 only as "Related (separate issue)" with no decision/ticket of its own: reserving
  `NODE_OPTIONS`/`NODE_PATH` in `RESERVED_CHILD_ENV` (REV R-004's DO-LATER). NIT-level; add it to the follow-up list.
- Nothing else is deferred: every other disposition in the improver's table is FIXED and verified above.

## 3. Findings (delta)

### R-311-D001 — MINOR — the seam's half of the spaced-pin fix (R-311-005) is not pinned: a surviving mutant
- Where: `src/paa/thread/harness_runner.py:349-353` (the probe compare uses `exact_pin(binding.version_range)`).
- Evidence (FACT, scratch): mutant `if reported != binding.version_range.removeprefix("==")` (the resolver keeps
  `exact_pin`) → `192 passed, 5 skipped` across the adapter, rows and runner test files. The only spaced-pin test
  (`tests/acp/test_claude_agent_adapter.py:374`) drives the RESOLVER and the hint, never `prepare`.
- Why it matters: the brief said "make the pin parsing accept the legitimate spaced form … and pin it with a test"; the
  seam is where a `== X.Y.Z` row would now refuse a correct install again if someone "simplified" the compare. The
  improver's "15 of 16 mutants killed" is true for ITS mutant list; this one was not in it.
- Fix (DO NOW, ~6 lines): in `TestTheLaunchSeam`, `replace(row, version_range="== 0.120.1")` into `_REGISTRY`, with
  `_StubSandbox(stdout="0.120.1\n")` → `prepare` returns a `PinnedArgv` whose `package_version == "0.120.1"` and the
  prepared `env` unchanged. The positive case is what kills the mutant (it compares `"0.120.1"` with `" 0.120.1"` and
  refuses). A negative partner is `stdout="0.120.2\n"` → refused by name before any launch; note that
  `" 0.120.1\n"` is NOT a negative (the whole-output strip tolerates it, see D004e).

### R-311-D002 — MINOR — two of the three prose sites of the R-311-001 MAJOR are unpinned, and one sentence has already gone stale
- Where: `src/paa/acp/claude_agent.py:90-101` (`ENTRY_FILES` comment), `:13-58` (module docstring),
  `src/paa/thread/harness.py:906-957` (the `#:` row comment); `docs/adr/0060-…md` and `CHANGELOG.md` bullets.
- Evidence (FACT, scratch): those three prose sites restored to 2f9408ed's text — "the chain that decides what runs
  before any ACP traffic", "handles `--version` before anything else", "re-checks … and again before the spawn" — →
  `43 passed, 2 skipped`, nothing fails; only the machine-read `known_bypass_paths` field is locked (reverting it
  fails 5 tests). And at HEAD, `claude_agent.py:55-56` says `prepare`'s re-check is "**the last check before the ACP
  adapter hands the argv to its stdio client**" — false since a1dbc15b (`acp_adapter.py:286-290` performs one more
  check before the client's spawn; the row comment `harness.py:921-923` and the seam docstring `harness_runner.py:35-38`
  say so correctly). The very overclaim class R-311-002 was about, reintroduced by staleness in the commit that fixed it.
- Why it matters: the brief defined failure as "a row that claims more than was verified" and R-311-001 named three sites
  (row text, `ENTRY_FILES` comment, ADR note); the tests pin one. A later edit can restore the overclaim in prose with a
  green suite — and one already slipped.
- Fix (DO NOW): (a) reword `claude_agent.py:55-56` to "…and re-checks the identities this resolver captured; the ACP
  adapter re-checks them once more immediately before its client's spawn — the stretch from that check to the exec is
  the named residual"; (b) add the tripwire TREV §7.7 proposed (P3): one test asserting the stale phrases
  ("chain that decides", "before anything else", "the last check before", "no further check") are absent from
  `inspect.getsource(claude_agent)` and the row-comment slice `_row_comment(harness_module, …)` already exposes — or a
  negation lock in `test_every_prose_site_names_the_manifest_size_the_code_holds` (`tests/thread/test_harness_rows.py:670`).

### R-311-D003 — MAJOR (out of this PR — ticket) — the named pre-spawn refusal at `execute()` is journalled as an unknown fate and parks the invocation (command door); as a started-then-"interrupted" stint (thread door)
- Where: `harness_runner.py:376-390` (raise), `src/paa/agents/command_adapter.py:199-234` (`except Exception →
  OUTCOME_UNKNOWN`, `spawn_reached` stays False), `src/paa/agents/orchestrator.py:3350-3351, 3374-3382, 2539-2545`
  (→ `SUBAGENT_CHILD_OUTCOME_UNKNOWN`, parked); thread: `src/paa/thread/engine.py:939` (`prepare`), `:980-1003`
  (`segment_started`, `open_segment`), `:1005-1008` (`execute` inside a `try/finally` with no `except`).
- Evidence (FACT, scratch runs): command door → `InvocationOutcome.OUTCOME_UNKNOWN`, `exit_state=None`, detail
  "the child's fate could not be attested: ThreadError: ACP_BRIDGE_DOOR_REFUSED: …"; `_spawn_fate` →
  `SUBAGENT_CHILD_OUTCOME_UNKNOWN`; `_child_agent_result(parked=True)` → reason `OUTCOME_UNKNOWN`, "external child
  outcome is unknown; the invocation is parked". The adapter KNOWS nothing ran (`spawn_reached=False`, the raise is
  before both launch paths) — the fate is not unknown. The orchestrator's own rule for an adapter-RAISED pre-spawn refusal
  (`orchestrator.py:2476-2496`) is `SUBAGENT_CHILD_FAILED`, `exit_state="refused:<reason>"`, `parked=False`, "never
  dressed up as a child that ran"; this refusal is dressed up as a child whose fate is unknown.
  Thread door → every `run_segment` on the bridge: probe runs, `THREAD_SEGMENT_STARTED` journaled, segment opened,
  refusal raised, **segment left open**; the next attempt closes it as `interrupted` (`THREAD_SEGMENT_ENDED`; the
  reason is `_close_dangling`'s contract, `engine.py:1217-1218` — a segment "a crash left open") and opens
  another — journal after two attempts: STARTED, ENDED, STARTED (FACT, scratch); a gatherer call, a packet file and a
  STARTED row burned per attempt for a refusal that is deterministic at `prepare` time (a `PinnedArgv` is always
  refused on that door).
- Judgement on the residual the improver named: NOT a correct classification. It is a conservative falsehood (a false
  "unknown", never a false completion), named in `detail`, only on a misconfigured door (a command-kind manifest or
  `paa thread run` bound to the bridge) — but the ledger is the truth here, the row class and `exit_state` are wrong,
  and the parking has an operator cost. Severity MAJOR for the ledger honesty; it does not block this delta because
  the improvement strictly bettered the alternative it replaced (a stdio server run to timeout) and the files are
  outside #311's ownership.
- Fix (root cause, ticket): refuse on the command doors at `prepare()` — a `door` field on `HarnessLaunchRequest`
  (`"thread" | "command" | "acp"`), passed by `engine.py` and `command_adapter.py`; `prepare` raises the same
  `ACP_BRIDGE_DOOR_REFUSED` BEFORE the probe, before the STARTED row and OUTSIDE the adapter's catch-all, so the
  refusal lands on the orchestrator's `refused:` path and the thread engine never opens a segment; keep `execute()`'s
  refusal as the belt. Then pin the outcome: `test_a_command_kind_manifest_bound_to_the_bridge…` asserts
  `outcome is FAILED` and `exit_state == "refused:ACP_BRIDGE_DOOR_REFUSED"` at the journal. (Minimal alternative if
  the door field is refused: `except ThreadError` → `FAILED` + `exit_state="refused:…"` in `command_adapter.py`, and
  a `refused` close in `engine.py` — two caller patches instead of one seam rule; less good.) Owners:
  `command_adapter.py` / `engine.py` (not #311).

### R-311-D004 — NIT bundle (seam and type edges; no behaviour change required now)
- (a) `execute()`'s refusal keys on `isinstance(argv, PinnedArgv)` (the pin attestation), not on the row's
  `third_party_acp_bridge` (the "this is a stdio ACP bridge" declaration). A future command-door resolver reusing the
  type (the REV and TREV both intend #303 to reuse the seam) would be refused with a bridge-specific message.
  Key the refusal on the binding's flag (or both).
- (b) `PinnedArgv` can be built with a hollow identity entry `(("dist/index.js", ()),)` (FACT, scratch); refused only
  at `ensure_unchanged()` after a probe. Validate the identity shape at construction (6-int tuple).
- (c) `pickle.dumps(PinnedArgv)` succeeds but `pickle.loads` raises `TypeError: … 5 required keyword-only arguments`
  (FACT). No production path pickles it (grep: only `ast_scanner.py`, `numpy_backend.py` use pickle) — note it, or add
  `__getnewargs_ex__`.
- (d) `__copy__` alone is unpinned (mutant survives, 87 passed) — exercise `copy.copy` next to the `deepcopy` line.
- (e) `test_probe_output_whitespace_is_tolerated`'s docstring "the pin is the version, not the padding around it"
  overclaims: the tolerance is `verify_installed_version`'s `.strip()` of the WHOLE output (FACT
  `harness.py:627` `stdout + "\n" + stderr`); a first line with a trailing space followed by another line is
  refused (scratch: stdout `"0.120.1 \n"` + stderr `"warning\n"` → `ACP_BRIDGE_PIN_MISMATCH`).
- (f) `TestTheDisclosureFollowsTheCode.test_an_unlisted_first_party_file…` passes a sentence containing "entry files"
  without a negation (`or "entry files" in sentence`); the rows-file polarity test covers the surface, so harmless.
- (g) the `_NEGATIONS` table is duplicated in the two test files (10 vs 11 entries).
- (h) `acp_adapter.py` leaves the ACP door's refusal as `FAILED` with `exit_state=None` (journal: `SUBAGENT_CHILD_FAILED`
  with exit state "failed"), whereas adapter-raised refusals carry `refused:<reason>` — accurate (nothing completed),
  merely less specific.

## 4. Residuals the improver named — judged

| Residual | Judgement |
|---|---|
| ACP-door window narrowed (stat → execve), not closed | **Agree, and it is honestly named.** FACT `acp_adapter.py:286-301`: the last check precedes `client.start` → `AcpClient.start` → `sandbox.open` (subprocess or docker backend — the stretch is longer under docker). Disclosed in the row (`harness.py:999-1003`, entry 10), the seam docstring `:33-38`, `prepare`'s comment `:360-362`, the ADR note and the CHANGELOG, and pinned by the disclosure + polarity tests (reverting the row text fails 5). Given R-311-001 (the package is not contained: anyone who can write `dist/` writes unpinned files undetected), an fd-verified exec would buy nothing: NOT WORTH IT. INFERENCE: the same reasoning covers the probe's own exec (a file replaced between the resolver's hash and the probe runs as the probe's sandboxed, env-free child before the post-probe re-check refuses it) — subsumed by "not contained"; no new disclosure owed. |
| First-line-exact probe "tolerates stderr noise by construction; unobserved on a real install" | **Correct by construction; the residual is fail-closed and named.** FACT `harness.py:627` concatenates `stdout + "\n" + stderr` and strips; the backends capture the two streams as separate pipes (`subprocess_backend.py:929-930,1189-1190`, `docker_backend.py:1666-1667`), so node's stderr warnings land AFTER stdout and are tolerated. Scratch, 7 shapes: stderr noise after stdout → PREPARED; anything on stdout BEFORE the version → REFUSED; version printed only on stderr with a warning line before it → REFUSED; first line with a trailing space + a second line → REFUSED. The implementer's ONE observation was "stdout `0.120.1`, stderr empty, exit 0" on an EXTRACTED tree with `npm install --ignore-scripts --omit=dev` (`W1-IMPL-311.md:96`; UNVERIFIED by me — scratch gone), not a global install. Consequence if a dependency of the import closure ever prints to stdout first: a correct install refuses by name with the bounded `observed` — operability only, never a false pass (the entry bytes are digest-pinned; a hostile node can print anything anyway). DO LATER: on a host with a real `npm i -g`, run one `--version` through `prepare` with `SubprocessSandbox` and record the stdout/stderr split. |
| `CommandSubagentAdapter` records the named refusal as `OUTCOME_UNKNOWN` | **A lie in the journal, in the conservative direction** — see R-311-D003: not a correct classification; the fate is known (nothing ran); the orchestrator has the right vocabulary for it (`refused:<reason>`). MAJOR, out of this PR, ticket with the root-cause fix above; plus the thread-door half the improver did not name. |

## 5. Regressions — did the improvement break anything approved before

- The seam's first-review rules all still hold at HEAD (read): bare-argv gate `harness_runner.py:304-313`; bridge rows
  always probe `:333-340` with `env={}` (test `…no_forwarded_credential` still asserts `specs[0].env == {}`); the
  post-probe identity re-check `:359-363`; non-bridge rows untouched (`…non_bridge_row_is_untouched_by_the_seam` now
  also passes `NODE_OPTIONS` through for a plain row). The `execute` re-check was replaced by the refusal by ORCH decision.
- `[RAN 3x] pytest tests/acp/test_claude_agent_adapter.py tests/thread/test_harness_rows.py -p no:cacheprovider` (real
  worktree, `PYTHONDONTWRITEBYTECODE=1`) → `186 passed, 5 skipped` ×3 (1.37 s / 0.87 s / 0.98 s; 5 skips = 2
  tarball-gated + 3 pre-existing vendor-CLI). The 3× run under `-q -q` (addopts already carries `-q`) showed the same
  dots and the same 5 skip reasons.
- `[RAN] pytest tests/acp tests/thread tests/agents -p no:cacheprovider` → `1396 passed, 5 skipped in 44.76 s`.
- `[RAN] pytest tests/conventions -p no:cacheprovider` → `277 passed in 212.47 s` (import conventions incl. the
  `TYPE_CHECKING` classification, docs references, ADR index).
- `[RAN] ruff check` on the 4 touched src files + 2 test files → `All checks passed!`; `[RAN] mypy` on the 4 touched
  src modules → `Success: no issues found in 4 source files`. No `noqa`/`type: ignore`/`cast`/TODO/sleep added in the
  diff (grep over added lines; the only new `pytest.skip` is the named no-`sh`-on-child-PATH condition). The
  `if TYPE_CHECKING:` block in `acp_adapter.py:84` is pre-existing and unchanged — no new block to classify.
- Docs-locked `harness.py:741,748` byte-identical to origin/main (`diff` empty); `scripts/status.py --check` →
  `README.md block matches the generated block`; README row "Harness seams … 656 (acp 306 + thread 350)" equals
  `--collect-only` (306 / 350, FACT). STATUS regenerated in the same commits as the test changes (aa87a79c, a1dbc15b).
- `git status --short` of the real worktree empty before and after every run; HEAD `a1dbc15b`.

## 6. Band-aid hunt on the improvement itself

- No swallowed error (the adapter's `except Exception → FAILED + detail` is the adapter's existing total-result contract;
  the refusal is named, bounded). No sleep in src. `_wait_for_a_later_ctime` is a test-only bounded busy-wait for a
  deterministic precondition (5 s monotonic deadline, `pytest.fail`), not a mask; `[RAN 30x]` the ctime/mid-hash/right-pin
  tests → 30/30 `3 passed` (overlayfs here; other filesystems UNVERIFIED).
- No special-cased input, no flag that disables a path, no test weakened: `…refuses_at_execute` was replaced by the
  door-refusal test because the behaviour it pinned no longer exists (ORCH decision); `test_the_right_pin…` compares
  against `.resolve()` (portability, equal on Linux). The unit under test is never mocked (the stub sandbox is a typed
  double; the mid-hash test wraps the hashing helper and runs the real hash).
- `acp_adapter.py`'s re-check is not a one-call-site patch of a source invariant: it is the last point before the spawn on
  its door, bounded and disclosed, and the command doors now refuse instead — two doors, two last points, honestly named.
- One-call-site flavour worth naming (DO LATER, not a band-aid): the env-release gate applies to bridge rows only;
  "release ⊆ row allowlist" is arguably a rule for every row on the adapter doors, but other rows belong to #290/#304.
- Copy-paste: the `_NEGATIONS` table twice (NIT). The `execute` refusal keyed on the type (NIT). Stale docstring
  sentence (D002).

## 7. Claims audit (improver report vs code/runs)

| Claim | Verdict |
|---|---|
| R-001 FIXED at row text, `ENTRY_FILES` comment, ADR note; pinned by behaviour-derived + polarity + count-word tests | Row text: FACT (revert → 5 fail). Comment/docstring/ADR: unpinned (revert → 0 fail); one sentence stale at `claude_agent.py:55-56` → D002. Counts (183/177/172) deliberately not written: FACT (grep none in row) |
| R-002 FIXED: re-check before `client.start`; swap test failed on eb2664cf with COMPLETED; moved-back mutant killed; residual named in 6 places and pinned | All FACT (reproduced: removal → COMPLETED; moved-back → COMPLETED; row-text revert → 5 fail). Claim "'again before the spawn' is true again, in the order the code performs it" holds for the row/seam/ADR; the resolver docstring still calls `prepare`'s check "the last" → D002 |
| R-003/T002 FIXED at construction; 5 tests failed before | FACT (revert → 5 fail) |
| R-004 FIXED at the seam (3 seam + 1 ACP-door + disclosure tests); registration deferred with ticket note | FACT (revert → 4 fail; ticket note §9 exists; ORCH decision COMMS:62) |
| R-005 FIXED via `exact_pin` in resolver, hint and seam; "mutant exact_pin without strip killed" | Resolver + hint: FACT. Seam: no test (mutant `removeprefix` in the probe compare survives) → D001 |
| R-006 FIXED, kept by ORCH; 2 tests failed before | FACT (revert → 2 fail; DECISION COMMS:62 item 1). Outcome mapping not addressed by ORCH → D003 |
| R-007 FIXED, test ×2; R-008 FIXED (`__copy__`/`__deepcopy__`), test = `copy.deepcopy` | FACT (reverts → 2 fail, 1 fail). `__copy__` alone unpinned (NIT) |
| T006 FIXED (decision: exact); "first line; whitespace around it tolerated" | FACT for the gate (revert → 5 fail). "Whitespace around it" is the whole-output `.strip()`; a padded first line with more lines is refused (NIT) |
| T007 FIXED (hoisted `_require_valid_manifest`); T008 (5 params); T009 (ctime, mid-hash, symlink, vanished); T010 (boundaries, `.resolve()`, key) | FACT (T007 revert → 5 fail; T009 tests read; mid-hash revert not re-run by me — the improver's M08 claim UNVERIFIED here) |
| "30 failed on 2f9408ed before any src edit"; "4 failed on eb2664cf" | First: FACT (reproduced 30 failed, with 57 passed at HEAD's test count). Second: not reproduced (would need eb2664cf src); UNVERIFIED |
| "15 of 16 mutants killed, M27 inherent" | Their list: UNVERIFIED in full (I reproduced 4 of their kills). One mutant not in their list survives (D001) |
| README STATUS 11,856 tests / 190,308 lines; row 656 (acp 306 + thread 350); `status.py --check` OK | FACT (block matches; collect-only 306/350) |
| `manifest.py`, `test_dispatch.py` byte-identical to main | FACT (blob hashes equal at main, HEAD, worktree) |
| `harness.py` edits only after line 906; `741`/`748` identical | FACT (improvement hunks start at 911; locked lines identical to main) |
| Trailers on the three commits real; earlier five carry literal `\n` | FACT |
| "known_bypass_paths: 10 entries, one sentence each, no newlines, no terminal periods" | FACT (counted 10 / 0 / 0). Minor: the report indexes the window entry as `[9]` and the env entry as "entry 9" (0- vs 1-based) |
| "the implementer observed stdout `0.120.1` only" | Consistent with `W1-IMPL-311.md:96` ("stdout `0.120.1`, stderr empty, exit 0"); UNVERIFIED (scratch gone) |
| Tarball provenance tests "UNVERIFIED here" | Agree — UNVERIFIED on this host too (no tarball; `/tmp/impl-311`, `/tmp/trev-311` absent) |

## 8. Long-run test (independent)

- **Source**: the pin's source is the attested tarball (provenance only; never re-derived at launch — stated); the
  entry-file manifest is repo-owned and now self-checked before the install is read. The real digests execute in no
  test on this host (every resolver test substitutes `ENTRY_FILES`; the provenance tests skip).
- **Load**: per launch five small hashes, ten stats, one sandboxed probe, then three identity re-checks (resolver tail,
  `prepare`, adapter) — O(5) stats each, no shared mutable state (identities ride the argv). 100× concurrent launches
  are independent; a half-installed tree refuses in O(5).
- **Hostile**: verified above by revert for padded/odd versions (11 spellings), wrong package at the right version,
  broken manifests, unlisted env release, non-exact probe answers, long installed strings, symlink swaps, replacement
  before/during/after the probe and between `prepare` and the client's spawn.
- **Operability**: refusals name harness, file, bounded observed values, the install line. The two journal
  misclassifications on the command/thread doors (D003) are the operability residual.
- **Reversal**: revert aa87a79c → 30 adapter tests fail + rows polarity fails; revert a1dbc15b's adapter hunk → the
  ACP-door swap test fails with COMPLETED; revert the row text → 5 fail. Reverting the prose alone fails nothing (D002);
  reverting the seam's `exact_pin` use fails nothing (D001); reverting eb2664cf (docs) fails nothing (docs are not
  locked beyond path:line references).

## 9. Optimisation table (delta)

| # | Location | Change | Impact | Effort | Risk | Verdict |
|---|---|---|---|---|---|---|
| 1 | `tests/acp/test_claude_agent_adapter.py` `TestTheLaunchSeam` | spaced-pin row through `prepare` (D001) | pins R-005's seam half | 6 lines | none | DO NOW |
| 2 | `claude_agent.py:55-56` + a stale-phrase tripwire (D002) | honest docstring; prose lock | ADR-0060 §5 honesty | small | none | DO NOW |
| 3 | `HarnessLaunchRequest` door field / `prepare` refusal (D003) | refuse command doors before the STARTED row | journal truth | small | low | DO NOW (ticket, other owner) |
| 4 | `harness_runner.py:376` key on `binding.third_party_acp_bridge` | precise refusal (D004a) | maintainability for #303 | 1 line | none | DO LATER (with #303) |
| 5 | `PinnedArgv.__new__` identity-shape check (D004b) | refuse hollow entries at construction | seam integrity | 3 lines + test | none | DO LATER |
| 6 | `NODE_OPTIONS`/`NODE_PATH` in `RESERVED_CHILD_ENV` | sandbox-wide | closes the class for every node child | small | medium (every node child) | DO LATER (sandbox owner; needs a ticket) |
| 7 | env-release gate for every row | rule generalisation | consistency | small | low | DO LATER (#290/#304 owners) |
| 8 | `__getnewargs_ex__` / pickle note (D004c) | round-trip | none today | tiny | none | NOT WORTH IT |
| 9 | fd-verified exec | close the TOCTOU | nil vs R-001 | high | high | NOT WORTH IT |

## 10. Cross-issue interactions
`src/paa/thread/harness.py` is shared with #290 (7 lines, opencode row) and #303 (+42, codex ACP row + registry);
`tests/thread/test_harness_rows.py` with #303 and #304; README STATUS and CHANGELOG with every branch — merge in the
ledger's order and regenerate STATUS after each. #290 does not touch `harness_runner.py`/`acp_adapter.py` (FACT, diff
vs main empty); #303 neither. `PinnedArgv` is constructed only by `claude_agent.py` today; D004a matters if #303's
`codex.py` adopts the type.

## 11. What could not be verified
- The two `PAA_TEST_CLAUDE_AGENT_TARBALL` provenance tests and the 183/177/172 first-party counts (no tarball on this
  host; network forbidden).
- A real `npm i -g` layout and the real install's `--version` stdout/stderr split.
- The improver's full 16-mutant run (I reproduced 4 kills + 1 survivor outside its list) and its "4 failed on eb2664cf".
- The full suite (ORCH gate `gates/gate-w1-311-v2.txt` shows ruff/mypy/status OK and no pytest line yet).
- ctime coarse-clock behaviour on filesystems other than this host's overlayfs.

## 12. Commands run (all read-only on the real worktree; mutations only in `/tmp/drev-311`)
`git diff 2f9408ed..HEAD -- . ':!README.md'`, `git log --stat 2f9408ed..HEAD`, full reads of `harness_runner.py`,
`acp_adapter.py:150-410`, `command_adapter.py:40-280`, `claude_agent.py`, `harness.py:84-674,905-1010`,
`engine.py:880-1090`, `orchestrator.py:2440-2550,3322-3450`; `git worktree add --detach /tmp/drev-311 a1dbc15b`;
12 single-site mutations each followed by `pytest` on the touched files (results in §1) with `git checkout -- <file>`
inside the scratch after each; two scratch experiment files (thread door, command door / probe shapes / pickle),
deleted with the worktree (`git worktree remove --force`); the real-worktree runs listed in §5; `git diff`/`git hash-object`
for the routing files; `git log --format='%(trailers:…)'`; `scripts/status.py --check`; `pytest --collect-only` for
`tests/acp` and `tests/thread`; ruff + mypy on the touched files. Not run: the full suite, `gh`, npm, network.
