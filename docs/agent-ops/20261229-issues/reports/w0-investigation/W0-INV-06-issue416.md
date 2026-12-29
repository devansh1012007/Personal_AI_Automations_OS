<!-- ORCH-DIGEST:START -->
agent: W0-INV-06 | role: INV | task: W0-INV-06 | issue: #416
status: DONE
code_commits: none | files_changed: 1 (/home/z/projects/PAA/download/ops-20261229-issues/reports/w0-investigation/W0-INV-06-issue416.md) + throwaway clone /tmp/inv-416/trial (trial merge left in conflict state, not resolved)
tests: added 0, changed 0; scoped run: baseline on main `279 passed` + `122 passed` (exit 0 both); PR tests on the trial-merged tree: see §9 "TRIAL-MERGED-TESTS" (appended below)
findings: BLOCKER 0 | MAJOR 2 | MINOR 4 | NIT 3   (investigator; see §3/§11)
verdict: n/a (investigator)
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: 4 (main-side: duplicate audit row, duplicate CHANGELOG heading, stale audit anchor, ADR date)
least_confident_about: vendor-CLI stdout shapes and the ACP spec's LoadSessionResponse were not verified against a live binary/spec (no network, no vendor CLI tried)
confidence: high on conflicts/acceptance (trial merge + line-level reads); med on the residual design (see §10 unknowns)
<!-- ORCH-DIGEST:END -->

# W0-INV-06 — Investigation: issue #416 (ACP `session/load`) vs open PR #550 (`fix/416-acp-client-session-load`)

Run 20261229-issue-sweep, wave 0. Read-only investigator. Main clone untouched throughout
(`git status --porcelain` empty before and after every run; HEAD stays `8eeaf897`).

Branch shorthand below: **PR** = `origin/fix/416-acp-client-session-load` @ `2671e311`; **main** = `origin/main` @ `8eeaf897`;
**base** = merge-base `43baf242`. `path:line` without a branch name means the file on **main**; `PR path:line` means
`git show origin/fix/416-acp-client-session-load:path`.

## 0. Ground truth

[RAN `git rev-parse HEAD && git branch --show-current` in main clone -> `8eeaf8978aba16b82bf1e946db237e22d61aaf46`, `main`]
[RAN `git merge-base origin/main origin/fix/416-acp-client-session-load` -> `43baf2425da85f9b3082d4527c4c1995016408b2`]
[RAN `git rev-parse origin/fix/416-acp-client-session-load` -> `2671e31195f1cad2694dbb7f5c6ab9e3997c6b19`]
[RAN `git rev-list --count 43baf242..origin/main` -> 456; `..origin/fix/416-...` -> 4]

PR commits, oldest first [RAN `git log --oneline 43baf242..origin/fix/416-...`]:
- `f93a0ba3 feat(acp): add session/load support to AcpClient (#416)` — parent `dc538034`; 3 files (`client.py` +48, `protocol.py` +2, `tests/acp/test_client_session_load.py` +158).
- `d8882b55 Merge remote-tracking branch 'origin/main' into fix/416-acp-client-session-load` — parents `f93a0ba3` + `43baf242` (this is why the merge-base is `43baf242`).
- `9c3d03a7 feat(acp,cli,pipelines): make session/load reachable and pin its cwd to the workspace (#416)` — 12 files, +471/−28.
- `2671e311 docs: regenerate README status block` — PR head; README 1 line.

PR files vs base (3-dot) [RAN `git diff --stat 43baf242...origin/fix/416-...` -> 14 files, +662/−17]: `CHANGELOG.md`, `README.md`,
`docs/Audit/agent-17-cli-api-acp.md`, `docs/Audit/agent-27-challenger.md`, `docs/adr/0053-acp-v1-minimal.md`, `src/paa/acp/client.py`,
`src/paa/acp/protocol.py`, `src/paa/agents/acp_adapter.py`, `src/paa/cli/acp.py`, `src/paa/pipelines/acp_client.py`, `tests/acp/fake_agent.py`,
+ new `tests/acp/test_client_session_load.py`, `tests/cli/test_acp_client_door.py`, `tests/pipelines/test_acp_client_resume.py`.
The PR touches **nothing** under `src/paa/thread/` (file list above).

## 1. Question and scope

What PR #550 delivers against issue #416, what remains to fully close it, and exactly why it conflicts with main. Missing input handled:
PR #550's description is only known from the brief's quote ("client-method foundation; adapter/thread multi-turn resume wiring is a
follow-up"); the brief's file list was verified against the diff. No `gh` used (forbidden). No network used.

## 2. Summary

1. The PR adds `AcpClient.load_session` (`session/load`) and reaches it from two doors: `paa acp client --session-id` (prints the id) and
   the `builtin.acp-client` pipeline (`session_id` param). That is real, tested over the real wire against the fake agent.
2. Of the issue's four fix items: (1) DONE, (3) already true at the client level on main before the PR (a second turn on a held client is
   pinned by an existing test) but no door keeps the session alive, (2) PARTIAL (pipeline journal row only; console on the CLI), (4) MISSING.
3. The thread record is a JSON file (`paa-thread/1`), not a table: no SQLite/Postgres parity-lock change is involved. The narrowest
   replayable store is an additive key on `THREAD_SEGMENT_ENDED` plus a `Segment` field, mirroring `record_run_dir`.
4. `paa thread run` never drives ACP (the engine has zero ACP references; it runs the vendor CLI one-shot). "Continue a prior agent
   session" there means the vendor's own resume flag fed from the vendor's stdout, which nothing parses today.
5. The trial merge conflicts in exactly 2 files — `README.md` (generated status line) and `docs/Audit/agent-27-challenger.md` (one re-pinned
   line). 12 of 14 PR files auto-merge; the 5 source/test files are untouched by main or disjoint.
6. Risk: the PR's own PR-title calls the adapter/thread wiring a follow-up, so merging #550 does **not** close #416.

## 3. Acceptance audit (issue "Recommended fix", verbatim items)

Issue text (`RUN/issues/416.md:15`): *"Add session/load to the client (persist the agent's sessionId in the thread record/segment),
keep the SandboxSession alive across turns when the caller holds the client, and map the session id onto the thread segment so
'paa thread run' can continue a prior agent session instead of always starting one."*

### (1) "Add session/load to the client" — **DONE (in PR; not on main)**
- [VERIFIED PR src/paa/acp/protocol.py: `METHOD_SESSION_LOAD: Final = "session/load"` added beside `METHOD_INITIALIZE` and to `__all__`
  (diff hunk `@@ -145,6 +146,7 @@`)].
- [VERIFIED PR src/paa/acp/client.py:328-371 `load_session(session_id, mcp_servers=None, *, timeout_seconds=_DEFAULT_TIMEOUT)`]:
  refuses a non-str/empty id with `INVALID_PARAMS`; `RuntimeError` when `start()` has not fixed a workspace; sends
  `{"sessionId", "cwd": str(self._workspace), "mcpServers": [...]}` via `call()`; `_result_of` → keeps the requested id when the agent's
  result has no `sessionId`, else validates the echoed id. Lines 373-377: `@property session_id` (the live id, new or loaded).
- [VERIFIED PR client.py:325 `new_session` now records `self._session_id`]; docstring 39-41 rewritten to "initialize, session/new, session/load".
- [VERIFIED PR client.py:607-614] agent→client dispatch still serves only `session/request_permission` and `fs/read_text_file`; an agent
  sending `session/load` *to the client* still gets `METHOD_NOT_FOUND` (-32601). Direction is unchanged.
- `9c3d03a7`'s delta to the client [RAN `git show 9c3d03a7 -- src/paa/acp/client.py`]: removed the `cwd: str | Path | None = None`
  parameter of `f93a0ba3` (a loaded session cannot be pointed outside the spawn workspace — containment halves stay one directory),
  added `_session_id` tracking and the `session_id` property. Pinned by `PR tests/acp/test_client_session_load.py:89-96`
  (`test_load_session_has_no_cwd_parameter`).

### (3) "keep the SandboxSession alive across turns when the caller holds the client" — **DONE at the client level (pre-existing on main); PARTIAL overall**
- The client opens `_session` once in `start` and tears it down only in `close`; `prompt` enforces one turn *at a time* via
  `_live_turns` [VERIFIED PR client.py:400-406], not one turn per client. Main already pins a second turn on a held client:
  [VERIFIED tests/acp/test_client_mediation.py:644-652 `"The session is still usable for a second, uncancelled turn"` → `end_turn`].
- So the issue's "each AcpClient lifetime drives exactly one prompt turn" is true of the **doors**, not the client, and the PR does not
  change that: `paa acp client` closes in `finally` [VERIFIED PR src/paa/cli/acp.py:326-332]; the pipeline closes in `_drive`'s
  `finally` [VERIFIED PR src/paa/pipelines/acp_client.py:348-349]; the adapter tears down on every exit
  [VERIFIED src/paa/agents/acp_adapter.py:338-339]. The PR adds no new multi-turn test on one client.

### (2) "persist the agent's sessionId in the thread record/segment" — **PARTIAL**
- Pipeline door: every exchange's id rides `PIPELINE_CALL_COMPLETED.result_json["session_id"]` **verbatim** (recoverable)
  [VERIFIED PR pipelines/acp_client.py:289-298; src/paa/pipelines/journal.py:425-433 stores `result_json`]. The id *being resumed*
  rides the `PIPELINE_CALL_PROPOSED` params only as `params_sha256` + a shape preview (`<str len=N sha256=…>`) — not readable back
  [VERIFIED PR pipelines/acp_client.py:248-252; src/paa/pipelines/journal.py:371-382; pinned by PR tests/pipelines/test_acp_client_resume.py:84-85].
- CLI door: console only — `session id: <id>` [VERIFIED PR src/paa/cli/acp.py:349-351]. Nothing persistent is written there (the ledger
  passed to `AcpClient` journals mediated asks/reads, not the session id).
- Thread record/segment: **not touched**. No `session_id`-like field exists on `Segment` [VERIFIED src/paa/thread/record.py:88-163];
  the PR's adapter docstring says so itself [VERIFIED PR src/paa/agents/acp_adapter.py:43-48 "this adapter does not yet thread a
  segment's recorded id into it"].

### (4) "map the session id onto the thread segment so 'paa thread run' can continue a prior agent session" — **MISSING**
- `paa thread run` = `ThreadEngine.run_segment` → `HarnessRunner.prepare/execute` → `binding.command_for(context)` → `Sandbox.run` or
  `RecorderCore.record` [VERIFIED src/paa/thread/engine.py:939,1005; src/paa/thread/harness_runner.py:77-148]. `grep -i acp engine.py`
  → no hits [RAN]. It is a one-shot vendor-CLI run; no session is captured and no resume flag is emitted
  [VERIFIED src/paa/thread/harness.py:274-291 `_claude_argv`, 294-333 `_codex_argv`].
- The adapter route is also missing: `AcpClientLike` has no `load_session` [VERIFIED acp_adapter.py:130-165, `new_session` at 152],
  `invoke` always calls `new_session` [VERIFIED acp_adapter.py:297-299], and `InvocationResult` carries no session id
  [VERIFIED acp_adapter.py:342-369]. `ctx.thread_id`/`ctx.invocation_id` are attribution markers only
  [VERIFIED acp_adapter.py:250-256].

## 4. Root cause of what is missing

Two different "sessions" are being conflated by the issue text, and they live on two different doors:

- **ACP session** (`sessionId` from `session/new`, resumed by `session/load`) — spoken by `paa acp client`, `builtin.acp-client`
  and `AcpSubagentAdapter`. The PR handles this for two doors.
- **Vendor CLI session** — what `paa thread run` actually runs. The harness facts on main record the native resume flags:
  `claude` 2.1.333 help carries `-r/--resume` and *no* `acp` subcommand [VERIFIED harness.py:719-723]; `codex` 0.179.0 carries
  `exec resume`/`exec fork`, no `acp` [VERIFIED harness.py:750-754]; `opencode` 1.19.6 carries `-s/--session` and *does* speak ACP
  (`opencode acp`) [VERIFIED harness.py:793-796]. The manifests declare `resume="vendor-session"` at
  [VERIFIED src/paa/agents/manifest.py:416,439,462] (field at :111) and nothing consumes it.
- Nothing extracts a vendor session id from harness stdout [RAN `grep -rn "session_id\|thread.started\|thread_id" src/paa/thread/ src/paa/recorder/`
  → only `session_id=None` journal kwargs]. `run_segment` has `result.stdout` in hand at close
  [VERIFIED engine.py:1005-1007; `SegmentOutcome.stdout` at :142/:1063] and discards it.

## 5. Affected files and flows

- PR: `acp/client.py` (`new_session` 310-326, `load_session` 328-371, `session_id` 373-377, `prompt` 378-422, `call` 430-458);
  `acp/protocol.py` (`METHOD_SESSION_LOAD`); `cli/acp.py` (option 227-233, `_run` 295-332, branch 318-321, print 349-351);
  `pipelines/acp_client.py` (`acp_exchange` 201-299, `_drive` 301-358, `AcpClientPipeline.run` 482-493, `_resume_session_id_from` 495-510).
- Residual (main, unchanged by PR): `thread/record.py` `Segment` 88-163 (`extra="forbid"` at :100), `ThreadRecord.close_segment`
  208-271 (end fields 253-260, `workspace_state` 261-262); `thread/journal.py` `segment_started` 141-195 (additive keys 185-190),
  `segment_ended` 197-245 (payload 228-238); `thread/engine.py` `run_segment` 869-1065 (STARTED row 980-988, `Segment(...)`
  989-999, execute 1005-1007, ENDED row 1011-1019, close 1028-1043); `thread/harness.py` `BindingContext` 110-131, argv factories
  274-333; `thread/harness_runner.py` `HarnessLaunchRequest` 27-46, `BindingContext` built 81-87.

## 6. Existing patterns to follow

- **`record_run_dir` is the exact sibling** for a close-time per-segment fact: rides the ENDED payload
  [VERIFIED journal.py:237] and the `Segment` [VERIFIED record.py:158, written only by `close_segment` :253-260]. A vendor session id
  should follow this shape.
- **Additive conditional keys** keep v1 goldens byte-identical: `resume_acknowledged`, `approve_for_me` on STARTED
  [VERIFIED journal.py:185-190] and mirrored on the `Segment` [VERIFIED record.py:130-152]. An id *being resumed* belongs on STARTED
  the same way ("a resumed exchange is a fact before it is an exchange" — PR pipelines/acp_client.py:216-219).
- **Parity lock is not involved**: [RAN `grep -i "thread\|segment\|stint" schema_sqlite.sql schema_postgres.sql` → empty]. Thread state
  is `<PAA_HOME>/threads/<id>.json` [VERIFIED record.py:1-6, `thread_path` :299-316]; `THREAD_RECORD_SCHEMA = "paa-thread/1"`
  additive-only [VERIFIED record.py:57-61]. Persisted `Segment` fields today: `segment_id, harness, started_at, packet_sha256,
  packet_path, owner_pid, workspace_state, resume_acknowledged_workspace, approve_for_me, ended_at, ended_reason, exit_code, timed_out,
  duration_ms, record_run_dir` [VERIFIED record.py:102-158].
- **Journal payload discipline**: operator/opaque text never rides verbatim (title hashed, journal.py:13-16, 65-78); closed-vocabulary
  identifiers do (journal.py:19-20). A vendor session id is neither — see risk R3.

## 7. Invariants to preserve

- Ledger event before side effect; everything non-derived must be replayable from events (AGENTS.md:82-86) → the id must be on a
  ledger payload, not only in the JSON file.
- `close_segment` fills only end fields, exactly once [VERIFIED record.py:208-271]; history is never rewritten.
- `extra="forbid"` on `Segment` → a new field needs a default (`None`) and is a one-way format step within `/1` (older readers refuse
  newer files) [ASSUMED from the model config; same rule every prior additive field followed].
- A loaded ACP session's `cwd` must stay the spawn workspace (the PR's containment decision, client.py:352-358) — do not re-add a `cwd` arg.
- Doc `path:line` lock (AGENTS.md:488-503; `tests/conventions/test_docs_references.py`): cited path unique, line exists, non-blank.

## 8. Test landscape

PR tests (all new on the branch):
- `tests/acp/test_client_session_load.py` (232 lines): unit cases mock `client.call` — echoed id + params (:21-54), empty result keeps id
  + workspace cwd (:57-80), requires `start` (:83-86), no `cwd` param (:89-96), live `session_id` kept (:99-117), bad ids (:120-127),
  bad returned ids (:130-147), agent error propagates (:150-171), timeout (:174-189), real-wire resume across two client processes
  against the fake agent (:192-232). The fake agent is stateless — its "resume" proves the wire shape, not context restoration.
- `tests/cli/test_acp_client_door.py` (111 lines): fresh run prints id (:80-88); `--session-id` run (:90-99); unknown id → exit 1,
  "acp client failed", "session not found" and no "stop reason" (:101-111). Note the positive case cannot distinguish `load_session`
  from `new_session` (the fake's new id equals its loadable id); the unknown-id case is the discriminating one. `Runtime.build`/`get_sandbox` stubbed.
- `tests/pipelines/test_acp_client_resume.py` (145 lines): fresh then resumed exchange, fingerprints differ, id absent from PROPOSED,
  present in COMPLETED `result_json` (:57-92); unknown id → `RESOURCE_NOT_FOUND` + FAILED row (:94-110); task param read + stripped
  (:112-129); non-string refused (:131-145).
- Fake agent [VERIFIED PR tests/acp/fake_agent.py:55 `_session_id = "fake-agent-session"`; :158-159 `session/new` always that id;
  :161-174 `session/load`: own id → `{}`, other id → `-32002`, non-str → `-32602`; :215-216 an `unknown` scenario where the *agent*
  sends `session/load` to the client expecting `-32601` — still valid per client.py:607-614].
- Main pins the areas: `tests/acp/` (client bounds/mediation/protocol/FS), `tests/agents/test_acp_adapter.py`,
  test_acp_transcript_digest.py, test_adapter_usage_attestation.py, `tests/pipelines/test_registry.py`, `tests/thread/test_harness_runner.py`,
  thread tests (`tests/thread/`), conventions locks.
- Not covered anywhere: two prompt turns after a `load_session` on one client; thread segment carrying a vendor id; `paa thread run`
  resume argv; adapter resume.

Exact scoped commands (main clone venv):
```
cd /home/z/projects/PAA/Personal_AI_Automations_OS
.venv/bin/python -m pytest tests/acp tests/cli/test_acp_client_door.py tests/pipelines/test_acp_client_resume.py -q -p no:cacheprovider
.venv/bin/python -m pytest tests/agents/test_acp_adapter.py tests/agents/test_acp_transcript_digest.py tests/agents/test_adapter_usage_attestation.py tests/pipelines/test_registry.py tests/thread/test_harness_runner.py -q -p no:cacheprovider
.venv/bin/python -m pytest tests/thread -q -p no:cacheprovider
.venv/bin/python -m pytest tests/conventions/test_docs_references.py tests/conventions/test_adr_index.py -q -p no:cacheprovider
```
Note: `pyproject.toml:130` `addopts = "-q ..."` stacks with the brief's `-q` to `-qq`, which drops the summary line; exit code and dots still show.

## 9. Baselines (main @ 8eeaf897; `PYTHONDONTWRITEBYTECODE=1`, `-p no:cacheprovider`, extra `-q` omitted only to get the summary line)

[RAN `.venv/bin/python -m pytest tests/acp tests/agents/test_acp_adapter.py tests/agents/test_acp_transcript_digest.py tests/agents/test_adapter_usage_attestation.py tests/pipelines/test_registry.py tests/thread/test_harness_runner.py -p no:cacheprovider` -> `279 passed in 31.88s`, exit 0]
[RAN `.venv/bin/python -m pytest tests/conventions/test_docs_references.py tests/conventions/test_adr_index.py -p no:cacheprovider` -> `122 passed in 10.70s`, exit 0]
No pre-existing failures in these scopes. `tests/thread` alone was not run separately (it is the orchestrator's full gate).

TRIAL-MERGED-TESTS (merged tree as left by the trial merge, markers in place, nothing resolved; interpreter = main clone's
`.venv/bin/python`, `PYTHONPATH=/tmp/inv-416/trial/src`, `PYTHONDONTWRITEBYTECODE=1`; `paa.__file__` confirmed to resolve inside the
trial clone and `AcpClient.call` to sit at line 430):
[RAN `cd /tmp/inv-416/trial && python -m pytest tests/acp tests/cli/test_acp_client_door.py tests/pipelines/test_acp_client_resume.py tests/agents/test_acp_adapter.py tests/agents/test_acp_transcript_digest.py tests/agents/test_adapter_usage_attestation.py tests/pipelines/test_registry.py tests/thread/test_harness_runner.py -p no:cacheprovider`
 -> `300 passed in 25.05s`, exit 0 — the 279 baseline tests plus 21 new PR tests; the merged Python is semantically sound.]
[RAN `python -m pytest tests/conventions/test_docs_references.py tests/conventions/test_adr_index.py -p no:cacheprovider`
 -> `1 failed, 121 passed in 6.61s`, exit 1: `test_docs_references.py::test_every_referenced_line_is_not_blank` fails only on the
 marker-bearing file — `docs/Audit/agent-27-challenger.md:56: 'src/paa/tui/runner.py:454' … is blank` (the HEAD/PR side of the hunk,
 stale against main's runner.py) and `agent-27-challenger.md:59: 'acp/client.py:377-389' … is blank` (main's side, stale once the PR's
 client.py is in the tree). This is exactly the two halves the recipe in §12 replaces; README's status line is not checked for content.]
[Main clone after all runs: `git status --porcelain` -> 0 lines, HEAD `8eeaf8978aba16b82bf1e946db237e22d61aaf46`.]

## 10. External facts needed — and what I did NOT verify

- ACP spec `LoadSessionResponse` shape (does it carry `sessionId`?): [ASSUMED] `{ modes }` only — the PR and fake agent are written
  to that assumption. Not fetched; obtain from the published `schema.json` / protocol docs and re-read `AcpClient.load_session` against it.
- Vendor stdout shapes for extracting a vendor session id: claude `--output-format json` result object's `session_id` [ASSUMED];
  codex `--json` `thread.started`/`thread_id` [ASSUMED]; opencode `--format json` [UNKNOWN]. Obtain from one contained run of each
  pinned binary (2.1.333 / 0.179.0 / 1.19.6). I did not check whether this sandbox has those binaries.
- Whether vendor session ids are UUIDs (claude/codex) or other (opencode) decides whether "ride verbatim" is safe — UNKNOWN.
- I ran no network read and no `gh`; PR #550's own body was not read.

## 11. Risks (ranked), unknowns, out-of-scope, scratch

- R1 (MAJOR) Merging #550 leaves #416 open by the PR's own framing; the thread-segment half is unstarted.
- R2 (MAJOR) For the pipeline door the id is recoverable only from COMPLETED `result_json`; the CLI door persists nothing — a resume
  handle copied by hand. Thread resume needs a ledger-payload id.
- R3 (MAJOR) Journal tension: a vendor session id is opaque, agent-supplied text (credential can hide in it, journal.py:13-16) but must
  ride verbatim to be replayable (AGENTS.md:84-86). Decide explicitly (verbatim + length bound + per-harness shape check) — operator call.
- R4 (MINOR) `stdout` is capped by `max_capture_bytes` with `truncated_output` [VERIFIED sandbox/subprocess_backend.py:430;
  sandbox/base.py:466] — a truncated vendor result must not be parsed into a wrong id.
- R5 (MINOR) Harness swap changes the session namespace: a `vendor_session_id` must only be resumed by the same `harness`.
- R6 (MINOR) PR test constructs `AcpClient(command, policy=None, …)` (test_client_session_load.py:214,223) — new on the branch
  (main's `tests/acp/` has no `policy=None`); not type-checked since CI runs `mypy src` only [VERIFIED AGENTS.md:456-457].
- R7 (NIT) ADR-0053 amendment is dated 2026-12-28; commit `9c3d03a7` is 2026-12-29 00:18 UTC.
- Out of scope (main-side, pre-existing): duplicate `F-18-01` rows at `docs/Audit/agent-27-challenger.md:55-56` on main; two `### Added`
  headings under `## Unreleased` (`CHANGELOG.md:8` and `:61` on main); audit anchors `cli/acp.py:198-219` describe a since-fixed
  finding (content stale, lock only checks existence — AGENTS.md:490-496); `agent-27` carries the duplicate row.
- Unknown: real-agent behaviour on `session/load` (fake is stateless); `AcpSubagentAdapter`'s `ctx.thread_id` thread record lifecycle
  under #300 (not traced).
- Scratch: `/tmp/inv-416/trial` (throwaway clone; objects hardlinked from the main clone's `.git/objects` — same filesystem; deleting the
  clone is safe for the main clone). Nothing written under the main clone or `/home/z/projects/PAA/wt/`.

## 12. Conflict analysis and resolution recipe (trial merge)

[RAN in `/tmp/inv-416/trial`: `git clone -q <main clone>; git fetch -q origin fix/416-acp-client-session-load; git checkout -q -b trial origin/fix/416-...; GIT_MERGE_AUTOEDIT=no git merge origin/main`
 -> exit 1; `Automatic merge failed; fix conflicts and then commit the result.`]
[RAN `git status --short` -> 2 `UU`, 464 auto-merged staged (`M`/`A`). `UU`: `README.md`, `docs/Audit/agent-27-challenger.md`]
[RAN `grep -n '^<<<<<<<\|^=======\|^>>>>>>>'` -> README.md:329/331/333; docs/Audit/agent-27-challenger.md:54/58/63. A full-tree scan found markers in only these two files.]
Per brief: STOPPED here, nothing resolved.

| File | Main since base | PR | Merge | Resolution |
|---|---|---|---|---|
| `src/paa/acp/client.py` | none [RAN `git log --oneline 43baf242..origin/main -- src/paa/acp/client.py` -> empty] | +59/−4 | clean (not touched) | keep PR's version whole; `call()` stays 430-458 |
| `src/paa/acp/protocol.py` | none | +2 | clean | keep PR |
| `src/paa/pipelines/acp_client.py` | none | +50/−8 | clean | keep PR |
| `tests/acp/fake_agent.py` | none | +14 | clean | keep PR |
| 3 new PR test files | n/a (new on PR) | new | clean `A` | keep PR |
| `src/paa/cli/acp.py` | `1891403a` (#290) edits `opencode` ~382-390 | edits `client` 227-351 | clean, disjoint | keep both; verify `session_id` option at :227 and the #290 banner line both present [VERIFIED in merged tree: PR pieces at 227-351] |
| `src/paa/agents/acp_adapter.py` | `75113974`/`d5f14cba` (#300) `thread_id=ctx.thread_id or ctx.correlation_id` at 253-257 | docstring 43-48 | clean, disjoint | keep both [VERIFIED merged: docstring 43-46, thread_id 257] |
| `docs/adr/0053-acp-v1-minimal.md` | `b4951544` (#279) inserts a paragraph before "To move back" | appends "Amendment … (#416)" after it | clean | keep both in that order [VERIFIED merged: #279 paragraph, "To move back", then the amendment] |
| `docs/Audit/agent-17-cli-api-acp.md` | re-pins lines 99/140/245/258 | re-pins line 87 (`client.py:377-389`→`430-458`) | clean | keep both [VERIFIED merged :87] |
| `CHANGELOG.md` | +67 lines, adds `### Added` headings | +5 lines (entry) | clean | keep both; **then move the #416 entry from `### Changed` (merged :91-95) into an `### Added` section** — placement nit, not a conflict |
| `README.md` | 211 commits; status line regenerated | status line regenerated | **CONFLICT** :329-333 | take main's numbers, then regenerate with `python scripts/status.py` (the block is the authority, AGENTS.md:329-330). PR head says `330 files, 181,275 lines, 10,957 tests`; main `334 files, 185,845 lines, 11,509 tests`; the merged tree adds 3 test files and no src file, so the merged numbers are neither. Not run here (needs a full `pytest --collect-only`, barred by standing order 18). |
| `docs/Audit/agent-27-challenger.md` | re-pins `runner.py:454`→`809-812`, adds a duplicate `F-18-01` row (`runner.py:38`), `wiring.py:131-175`→`131-184` | one re-pin on line 54 (`client.py:377-389`→`430-458`) | **CONFLICT** :54-63 | take main's hunk in full, then re-apply the PR's single change on the `F-17-02` row: `acp/client.py:430-458` (correct on the merged tree: `call()` at 430 [RAN `inspect.getsourcelines` -> 430]). Leave main's duplicate `F-18-01` row as is (out of scope). |

## 13. Precise change list to complete #416 (follow-up; not in PR #550)

Thread door (`paa thread run`, vendor-CLI session), narrowest replayable form:
1. `src/paa/thread/record.py`: `Segment.vendor_session_id: str | None = None` (default keeps old files loadable; frozen model, so it is
   set only through `close_segment`).
2. `src/paa/thread/journal.py::segment_ended`: additive key `vendor_session_id` (present only when known), length-bounded.
3. `src/paa/thread/record.py::close_segment`: accept `vendor_session_id: str | None = None`, add to the end-field `update` dict (:253-260).
4. `src/paa/thread/harness.py`: per-binding `session_id_of(stdout) -> str | None` (claude/codex/opencode parsers, verified against the
   pinned binaries first); `BindingContext.resume_session_id: str = ""`; argv factories emit `-r <id>` / `exec resume <id>` / `-s <id>`
   only when non-empty and the manifest says `resume == "vendor-session"`.
5. `src/paa/thread/engine.py::run_segment`: (a) before `prepare` (:939) set `resume_session_id` from the last *closed* segment with the
   same `harness` carrying an id; (b) after `execute` (:1005-1009) and only when `not result.truncated_output`, parse `result.stdout`;
   (c) pass the id to `segment_ended` (:1011) and `close_segment` (:1034); (d) journal the id *being resumed* as an additive STARTED key
   `resume_vendor_session_id` (:980-988) before the spawn.
6. `paa thread show` renders it; `docs/` + CHANGELOG under `### Added`; ADR (thread control-plane ADR) records the verbatim-ride decision (R3).
Adapter door (separate, needs its own investigation): `AcpClientLike.load_session`, `InvocationResult.session_id`, and a place on the
delegated thread record to store it.
Pipeline door: optional — nothing further for resume. CLI door: optional journal row.

## 14. Test plan for the follow-up

- `record.py`: old JSON without the field loads with `None`; file with the field round-trips; `extra="forbid"` still rejects unknown keys.
- `journal.py`: ENDED golden unchanged when no id (byte-identical), additive key present when id; refuses oversize/non-str.
- `harness.py`: argv with/without resume id per binding; refuse resume when manifest `resume != "vendor-session"`; parser handles
  truncated stdout, missing id, hostile JSON (wrong types, huge fields), JSONL with the id on a later line.
- `engine.py`: fresh run → no resume flag, id captured on ENDED row + segment; second run on same harness → resume flag in argv and
  STARTED row carries it; harness swap → no resume; `truncated_output` → no id, no resume next time; crash (open segment) → no id.
- Reversal: deleting the field loses the id → the "second run resumes" test fails; deleting the ENDED key → golden test fails.
- Long-run: 100 sequential stints keep one id chain (bounded row); hostile id (uuid-shaped vs 8 KB junk) refused; operator can read the id via `paa thread show` and the ledger.
- Commands: `tests/thread`, `tests/conventions/test_docs_references.py`, `tests/conventions/test_adr_index.py`, then ruff + mypy on the touched files.
