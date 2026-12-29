<!-- ORCH-DIGEST:START -->
agent: W0-INV-02 | role: INV | task: W0-INV-02 | issue: #303
status: PARTIAL
code_commits: none | files_changed: 0
tests: added 0, changed 0; scoped run: PR-tree export -> all dots, no F/E, 3 s (skips = vendor CLIs absent); summary line not captured
findings: BLOCKER 0 | MAJOR 3 | MINOR 2 | NIT 0   (investigator; see §11)
verdict: n/a (investigator)
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: 4
least_confident_about: exact `_meta`/usage shapes emitted at runtime by codex-acp 2.18.0 (read from the bundle, not exercised live)
confidence: high (registry digests + tarball hashes re-computed and cross-checked; ACP/runtime behaviour read from source, not run)
<!-- ORCH-DIGEST:END -->

# W0-INV-02 — Investigation of PR #558 against issue #303 (read-only)

Evidence tags: `[VERIFIED path:line]` (line numbers are for `origin/main` 8eeaf897 unless a file is
named `PR:` = `origin/fix/303-codex-acp-adapter` 40deda1f), `[RAN cmd -> result]`, `[ASSUMED]`, `[UNKNOWN]`.
PR content was read only via `git show`/`git diff origin/main...origin/fix/303-codex-acp-adapter`
and a `git archive` export to `/tmp/inv-303/pr-tree` (no checkout, no state change).

## 1. Question and scope

Determine what PR #558 delivers against issue #303, what remains, and the real external facts
needed to pin the Codex ACP adapter. No missing inputs; GitHub API was rate-limited for one repo (§10).

## 2. Summary

- PR #558 adds only a **fail-closed placeholder**: `src/paa/acp/codex.py` (161 lines) + an unverified
  `codex-acp` row (`verified=False`, `version_range=""`) + tests. Both pins are `None`, so nothing launches.
- Issue items (2) sessionId/nativeSessionId on the segment and (3) raw-event/usage tracking are **MISSING**,
  not even scaffolded. The exec row (4) is kept, untouched.
- The digest in `codex.py` is SHA-256 over **whatever file `shutil.which("codex-acp")` resolves to** — on Linux
  that is npm's `dist/index.js`, a Node bundle, **not the Rust binary**. The Rust `codex` binary comes from
  `@openai/codex` (`^0.180.0`, floating) and is not covered. The version pin is never checked at runtime.
- `@agentclientprotocol/codex-acp@2.18.0` has NO optional/platform packages and no `_codex/rawEvent`,
  `_codex/accountUsage` or `nativeSessionId` — those belong to the other adapter named in the issue (savid).
  2.18.0 does support `session/load` and emits standard `token_usage`/`usage_update` updates.
- Structural gap: the thread engine runs bindings as one-shot subprocesses (stdin DEVNULL); only
  `AcpSubagentAdapter` speaks ACP. The ACP client has no `session/load` and discards the session id.

## 3. Per acceptance criterion (issue "Fix" paragraph, verbatim items)

**(1) "add a codex-acp binding with the adapter pinned to an exact version and digest" — PARTIAL**
- Binding exists: `PR:src/paa/thread/harness.py:877-915` (`CODEX_ACP = HarnessBinding(name="codex-acp", ...)`),
  registered `PR:harness.py:915` (`CODEX_ACP.name: CODEX_ACP`). `[VERIFIED PR diff]`
- Pins are None: `PR:src/paa/acp/codex.py:37` `CODEX_ACP_PINNED_VERSION: Final[str | None] = None`,
  `:41` `CODEX_ACP_PINNED_SHA256: Final[str | None] = None`; resolution refuses with `CODEX_ACP_UNPINNED` (`:68-74`).
- Row is `verified=False, verified_at=None, version_range=""` (`PR:harness.py:905-914`), so
  `get_binding("codex-acp", require_verified=True)` raises `HARNESS_FACTS_UNVERIFIED` — pinned to nothing usable.
- It does not use the repo's existing #311 bridge-pin mechanism (`third_party_acp_bridge`, `package_name`,
  `package_digest`, `approval_mode`; `harness.py:427-445, 505-537`) and invents a parallel pin in `codex.py`.

**(2) "Store the ACP sessionId and nativeSessionId on the segment so a later stint can resume the native thread" — MISSING**
- `Segment` has no session fields: `src/paa/thread/record.py:102-158` (fields end at `record_run_dir`),
  `extra="forbid"` at `:100`. `[VERIFIED]`
- `AcpSubagentAdapter.invoke` keeps `session_id` as a local and closes the client (`acp_adapter.py:273, 339, 342-369`);
  `InvocationResult` has no session field (`invocation.py:229-245`).
- ACP client has no `session/load` (`client.py:40` docstring; `protocol.py:147-174` lists only
  `initialize`, `session/new|prompt|cancel`, `fs/read_text_file`, `session/request_permission`).
- `AcpClient.new_session` returns only `result.get("sessionId")` and drops `_meta` (`client.py:308-323`).
- `SubagentManifest.resume="vendor-session"` (`manifest.py:416,439,462`) is a label only — only read at
  `orchestrator.py:2848` to be journaled; no resume behaviour exists. `[VERIFIED grep]`

**(3) "Use the raw-event and usage notifications for tracking and budget" — MISSING**
- No `_codex/rawEvent`, `_codex/accountUsage`, `raw_event` references anywhere in `src/` or `tests/`. `[RAN grep -> none]`
- Update sink keeps only `params["update"]["content"]["text"]` (`acp_adapter.py:590-603`); everything in `params["_meta"]` is ignored.
- Usage is hard-attested `unavailable` on every exit path (`acp_adapter.py:365`), justified by "the v1-minimal ACP
  wire carries no usage vocabulary at all" (`acp_adapter.py:50-58`) — contradicted by the 2.18.0 bundle's own
  schemas (`zTokenUsage`/`zUsageUpdate`, §10).

**(4) "Keep the exec row as a fallback" — DONE**
- `CODEX` row unchanged (`harness.py:749-791`), still in registry (`:873`); PR diff touches it only by insertion
  of the new row below `FAKE_RECORDED`. `[VERIFIED PR diff]`

## 4. Root cause / mechanism for what is missing

- **Digest semantics (brief §3.B).** `_verify_binary_digest` hashes `Path(shutil.which("codex-acp"))` in 64 KiB
  chunks (`PR:codex.py:78-91, 148-160`). `codex-acp`'s `bin` is `{"codex-acp": "dist/index.js"}` — a Node ESM file
  (`#!/usr/bin/env node`). npm links `<prefix>/bin/codex-acp -> .../dist/index.js`; opening the link hashes the target.
  So the pin is of **the JS bundle bytes**. The actual agent is `@openai/codex` (dependency `^0.180.0`), which is
  a shim `bin/codex.js` that resolves `@openai/codex-linux-x64` etc. (`codex-shim/package/bin/codex.js:18-25`) to the
  Rust binary `vendor/x86_64-unknown-linux-musl/bin/codex`. `CODEX_PATH` overrides it. None of that is covered by
  a digest of `index.js`. Version is never verified: `version_range=""` makes `verify_installed_version` return
  `None` immediately (`harness.py:582-583`); `pinned_version` is used only in messages.
- **No ACP path for thread segments.** `ThreadEngine.run_segment` -> `HarnessRunner.prepare/execute` ->
  `sandbox.run(SandboxSpec(command=argv))` (`engine.py:939,1005`; `harness_runner.py:100-143`); the one-shot
  child gets `stdin=DEVNULL` (`subprocess_backend.py:931`). An ACP agent run this way gets EOF and never
  `initialize`/`session/prompt` [ASSUMED from protocol shape; not executed]. The prompt travels in
  `session/prompt`, not in argv, so the row's `_ONE_SHOT_PROMPT` contract does not apply.
- **Runtime facts required to verify**: (a) sha256 of `dist/index.js` resolved via `which`, symlink-resolved;
  (b) the codex binary identity the adapter will spawn (resolved `@openai/codex` version or `CODEX_PATH` target) —
  today unpinned; (c) `codex-acp --version` must parse to `2.18.0` via `verify_installed_version` once `version_range` is set.

## 5. Affected files and flows (main)

- `src/paa/thread/harness.py:346-445` row model; `:563-641` `verify_installed_version`; `:643-660` `ensure_facts_verified`; `:868-875` `_REGISTRY`.
- `src/paa/thread/harness_runner.py:77-98` `prepare` (probe gated on `version_range`), `:100-143` `execute`.
- `src/paa/thread/engine.py:869-1065` `run_segment` (STARTED row at `:980-988` is written **before** spawn — a session id
  cannot ride it; it must land on `Segment` + `THREAD_SEGMENT_ENDED` as an additive key, like `resume_acknowledged`,
  `journal.py:187-190`).
- `src/paa/thread/record.py:88-158` `Segment` (`THREAD_RECORD_SCHEMA = "paa-thread/1"`, additive-only, `:57-61`).
- `src/paa/acp/client.py:308-369` `new_session`/`prompt`; `:507-528` `session/update` dispatch (whole `params` incl. `_meta` reach the sink).
- `src/paa/agents/acp_adapter.py:229-369` `invoke`; `:576-605` `_text_collector`. `:373-393` verified-binding gate.
- `src/paa/agents/manifest.py:329-486` shipped rows (no `codex-acp` row; `harness_kind="acp"` -> `AdapterKind.ACP`, `orchestrator.py:2066`).

## 6. Existing patterns to follow

- Sibling ACP resolver: `src/paa/acp/opencode.py:23-141` (uses `os.path.realpath(found)` at `:56` — symlink-resolved; `codex.py` does not).
  It carries `# noqa: S603` (pre-existing; forbidden for new code).
- Bridge pin (#311): `harness.py:427-445` fields, `:505-537` construction refusals; tests `tests/thread/test_harness_rows.py:410-586`.
  `_PACKAGE_DIGEST_RE` (`harness.py:107`) accepts `sha512:<128 hex>` — exactly an npm integrity in hex.
- Additive segment stamp pattern: `approve_for_me` / `resume_acknowledged_workspace` (`record.py:130-152`, `journal.py:187-190`).
- Verified row shape: `CLAUDE_CODE` (`harness.py:716-747`) — dated fact comment + `verified_at`.

## 7. Invariants to preserve

- Ledger event before side effect; v1 journal goldens stay byte-identical for stints without new keys (`journal.py:159-161`).
- `Segment` frozen/append-mostly; schema stays `paa-thread/1` (additive only).
- Tier honesty (ADR-0060): T2 needs an integration test, not a docstring; manifest tier <= binding cap (`manifest.py:254-264`).
- Env allowlist names-only, outside `RESERVED_CHILD_ENV` (`harness.py:471-485`); never forward values.
- Fail-closed under `require_verified`; `ruff`=0, `mypy --strict`=0, no `# noqa`/`cast`/`type: ignore`.

## 8. Test landscape

- PR adds `tests/acp/test_codex_adapter.py` (131 lines: unset pins, fail-closed, malformed digest, missing binary,
  digest mismatch, matching pin, unreadable path, row unverified) and edits `tests/thread/test_harness_rows.py`
  (`_UNVERIFIED_ROWS = ("codex-acp",)` at `:49`; registry set `:63`; `test_every_shipped_row_passes_the_gate`
  special-cases unverified rows `:312-318`) and `tests/thread/test_harness.py:64` (ordered `known_harnesses()` tuple).
- **Pins that must change when the row becomes verified**: move `codex-acp` out of `_UNVERIFIED_ROWS` into a verified
  set; `TestTheRealRowsExist.test_every_real_row_carries_its_verification_marker` (`:94-103`) then requires
  `verified_at`, parseable `version_range`, non-empty bypass paths, `host_path_argv is True`. Do NOT put it in
  `_REAL_ROWS` without adapting `TestTheBindingCarriesTheTaskBrief` (`:155-181`), which asserts `argv[-1]` is the brief —
  false for an ACP row (`(binary,)`). `TestEnvFacts.test_every_row_carries_the_thread_markers` (`:197-201`) is parametrised
  on `_REAL_ROWS + _FAKE_ROWS` only. `test_harness.py:64` pins the sorted tuple.
- `README.md` status block is regenerated (PR: 335 files / 11,525 tests) — must be re-run after further changes.
- Missing tests: session id stored on segment + ENDED row; resume via `session/load`; `token_usage` parsed into
  `InvocationUsage(provenance="reported")` and malformed usage refused; digest over symlink-resolved target; version probe.

## 9. Baseline results

- `[RAN cd /tmp && PYTHONPATH=/tmp/inv-303/pr-tree/src <main .venv>/python -m pytest /tmp/inv-303/pr-tree/tests/acp/test_codex_adapter.py /tmp/inv-303/pr-tree/tests/thread/test_harness_rows.py /tmp/inv-303/pr-tree/tests/thread/test_harness.py -q -p no:cacheprovider -> import confirmed from pr-tree (codex module: /tmp/inv-303/pr-tree/src/paa/acp/codex.py); three progress lines of '.' and 'sss', no 'F'/'E'/'X'; the final summary line was not captured in the output, so exact counts are not claimed. The 3 skips are the skipif vendor-CLI tests (no claude/codex/opencode on PATH).]`
- `[RAN node /tmp/inv-303/extracted-2.18.0/package/dist/index.js --version (cwd /tmp/inv-303) -> "@agentclientprotocol/codex-acp 2.18.0", exit=0]`
- `[RAN codex-linux-x64/.../bin/codex --version (cwd /tmp/inv-303) -> "codex-cli 0.180.0", exit=0]` (ELF 64-bit static-pie, x86-64).
- NOT run: full suite, ruff, mypy, any live ACP session (no credentials; not in brief).

## 10. External facts (fetched read-only on 2026-12-29)

**`@agentclientprotocol/codex-acp`** (`https://registry.npmjs.org/@agentclientprotocol/codex-acp`)
- dist-tags: `latest 2.18.0`, `preview 2.18.1-preview.6`, `beta 0.0.40`; `2.18.0` published 2026-12-24T12:26:27Z.
- `2.18.0`: `bin {"codex-acp": "dist/index.js"}`; `optionalDependencies` **absent**; `os`/`cpu` absent; `minimumCodexVersion "0.166.0"`;
  `dependencies {zod ^4.0.0, diff ^9.0.0, open ^11.0.1, cross-spawn ^7.0.6, @openai/codex ^0.180.0, vscode-jsonrpc ^9.0.1, @agentclientprotocol/sdk ~2.16.0}`;
  `repository git+https://github.com/agentclientprotocol/codex-acp.git` (NOT zed-industries); `gitHead 17f365649b0fdda2a473268d67d3b62ad8539430`; license Apache-2.0.
- `dist.integrity sha512-OXeyd7mG8ZOIGGiW+ZwoW6G6Exm1VC/+UH9gVGKa/PwH50fY4e3zTCccPgpFhYVDs1CbfC7cJIQTdE+M0FyPNg==`; `dist.shasum ba2dd351904ffae914f3033c6339099ab86b20b5`; fileCount 4; unpackedSize 2,476,038.
- Tarball `codex-acp-2.18.0.tgz` (483,396 B): **sha256 `f48fb195c509ddff3e9f881470bb96398f9decf449a87cb02f92567110aceb13`**; sha1 and sha512 re-computed and **match** the packument;
  sha512 hex **`3977b277b986f19388186896f99c285ba1ba1319b5542ffe507f6054629afcfc07e747d8e1edf34c271c3e0a45858543b3509b7c2edc248413744f8cd05c8f36`** (fits `sha512:<128 hex>`).
- Contents: `LICENSE`, `dist/index.js` (2,452,749 B) **sha256 `7ea64affa5f661e208d8a13edc14283d557331ccc0ca0f67daa721d1e787301f`** (the bytes `codex.py` would hash), `package.json` (sha256 `2fe5042e4af95d4858c397096a87411b3d925fb27f5a1f2d580d8d6d98a2224d`), `README.md`. No native binary.
- No platform package exists: `@agentclientprotocol/codex-acp-linux-x64` -> HTTP 404 `{"error":"Not found"}`.
- GitHub releases `api.github.com/repos/agentclientprotocol/codex-acp/releases` -> HTTP 200; `v2.18.0` published 2026-12-24T12:16:21Z,
  `target_commitish 17f3656…`, **0 assets** (the `bundle:*`/`package:*` Bun binaries in `scripts` are not attached).
  `api.github.com/repos/zed-industries/codex-acp/releases` -> **HTTP 403 rate limit** [UNKNOWN whether it 404s].
- From the 2.18.0 bundle (read as data): `--version` prints `${name} ${version}`; `AGENT_METHODS` include `session/load`,
  `session/resume`, `session/fork`, `session/list`, `quota/status`; `CLIENT_METHODS` include `fs/write_text_file`, `terminal/create`;
  updates include `token_usage`, `usage_update`, `session_info_update` (`_meta.codex` merged record); schemas
  `zNewSessionResponse {sessionId, modes?, configOptions?, _meta?}`, `zTokenUsage {usage:{totalTokens,inputTokens?,outputTokens?,thoughtTokens?,cachedReadTokens?}, model?}`,
  `zUsageUpdate {used, size, cost?, cumulativeUsage?}`. **No `nativeSessionId`, no `_codex/rawEvent`, no `_codex/accountUsage`** in this package.
  Release notes: "report token usage per model call with ACP SDK 2.16". [All read from source, not exercised.]

**`@openai/codex`** (the actual agent binary)
- dist-tags `latest 0.180.0` (published 2026-12-23T01:52:57Z); no stable 0.181.x yet (alphas up to 0.181.0-alpha.34 exist -> `^0.180.0` will float).
- `0.180.0`: `bin {"codex": "bin/codex.js"}`; `optionalDependencies {"@openai/codex-linux-x64": "npm:@openai/codex@0.180.0-linux-x64", ... darwin/win32}`;
  integrity `sha512-zzTQhaseqFwVMeOSQmZEsNfdB/WfNwntpu2AQ9LBpolgdCPJswsdPSbjqT4e4jzrUjM/bcNyCtzoVEfk3UUNXA==` (matches re-computed);
  tarball sha256 `e901cbeba1224d545f653b84c7e15c105f0d20e249834c0ab6e525b0cbac6524`; `bin/codex.js` sha256 `f9b71b1aa583ce0044f5b064997068db96696706e1922eff0dd071e25d9e6004`.
- `@openai/codex@0.180.0-linux-x64`: integrity `sha512-J4NDVus5omTCK+onN+a8KFUcXmP2ddc3FB/FPikrGQfIU5eJyMZ/5gu5bvp49+9pbbvx2YwO6VDMqmT+arcyQg==` (matches), shasum `6cf6c52c…` (matches);
  tarball (163,489,578 B) sha256 **`237ce4730665925c4d49d870daf3a26605a24fdc60987abc939c47085ab44571`**; 45 files, 436,381,162 B unpacked;
  **Rust binary `vendor/x86_64-unknown-linux-musl/bin/codex` (317,412,152 B) sha256 `046cfe6da4cb02263537141873d63f8a7b457062aabc4a47d99a08c37ccec51b`**, reports `codex-cli 0.180.0` in this sandbox (Linux x86_64, node v24.24.0 at /usr/bin/node).

## 11. ADR-0060 honesty, risks, unknowns, out-of-scope, scratch

**What `verified=True` requires** (ADR-0060 `docs/adr/0060-…md:13`; `harness.py:749-770`): vendor facts checked against the
*installed* version, dated in the row's fact comment, `verified_at` set. Sandbox-legitimate claims: argv/bin target, digest,
`--version` output, env names documented in the packaged README. Must stay unverified: T2 (needs integration test, `0060:14`),
`session/load` resume behaviour, token-usage shape on the wire, auth flows, `approval_mode` posture (operator decision).
Budget: ADR-0060 §4 says PAA sees no token counts — using `token_usage` would change that statement and needs an ADR note.

**Risks (ranked)**: 1) hashing `index.js` gives false assurance — the Rust binary floats via `^0.180.0`/`CODEX_PATH`;
2) thread engine cannot drive ACP — the row is not runnable as a segment even when pinned; 3) `shutil.which` on Windows
resolves a `.cmd` shim (different bytes) — `opencode.py:56` realpaths, `codex.py` does not; 4) token counts from an
untrusted agent are hostile input — `InvocationUsage.__post_init__` (`invocation.py:133-178`) is the refusal point;
5) issue text's `_codex/*`/`nativeSessionId` do not exist in this adapter — implementing against the issue's wording would invent facts.

**Unknowns**: zed-industries repo status (403); live `_meta` payloads; whether `node` is on the sandbox child PATH
(`build_child_env` PATH `/usr/local/bin:/usr/bin:/bin` — `/usr/bin/node` exists here, other hosts unknown); savid adapter not fetched.

**Out-of-scope findings**: (a) two pin mechanisms for one concern (#311 fields vs `codex.py`); (b) `acp_adapter.py:50-58`
docstring's "no usage vocabulary" is stale vs ACP SDK 2.16; (c) `opencode.py:74,120` `# noqa: S603` pre-existing;
(d) `resume="vendor-session"` is a no-op label.

**Scratch files (all under /tmp/inv-303/)**: `packument-latest.json`, `packument-full.json`, `packument-openai-codex.json` (24 MB),
`packument-codex-acp-linux-x64.json` (404 body), `packument-openai-codex-linux-x64.json`, `releases-agentclientprotocol_codex-acp.json`,
`releases-zed-industries_codex-acp.json` (403 body), `codex-acp-2.18.0.tgz`, `extracted-2.18.0/package/{LICENSE,dist/index.js,package.json,README.md}`,
`codex-0.180.0.tgz`, `codex-shim/package/{README.md,package.json,bin/codex.js}`, `codex-0.180.0-linux-x64.tgz` (163 MB),
`codex-linux-x64/package/` (45 files incl. 317 MB binary), `pr-tree/` (git archive of `src`, `tests`, `pyproject.toml`).

## 12. Recommended change list for completing #303 in PR #558 (recommendations, not verified by implementation)

1. **Pin via the #311 mechanism, drop the duplicate**: on `CODEX_ACP` set `third_party_acp_bridge=True`,
   `package_name="@agentclientprotocol/codex-acp"`, `version_range="==2.18.0"`,
   `package_digest="sha512:3977b277…8f36"`, `approval_mode=<operator decision; NEED>`, `verified=True`, `verified_at` = re-probe date,
   with a dated fact comment (the `/tmp/inv-303` facts above). Set `CODEX_ACP_PINNED_VERSION="2.18.0"`,
   `CODEX_ACP_PINNED_SHA256="7ea64aff…301f"` (sha256 of `dist/index.js`) and hash the symlink-resolved target
   (`Path.resolve()` like `opencode.py:56`). Since `verify_installed_version` then runs, confirm
   `parse_reported_version("@agentclientprotocol/codex-acp 2.18.0")` -> `2.18.0` with a test. Record in the row that the
   Rust binary is pinned only transitively (`@openai/codex` `^0.180.0` -> 0.180.0 today); a second digest over the
   resolved codex binary (`046cfe6d…c51b` for linux-x64 0.180.0) is a design choice — ESCALATE if it exceeds scope.
2. **Session ids**: add to `Segment` (`record.py`) `acp_session_id: str | None = None`, `native_session_id: str | None = None`
   (additive in `/1`); add `ThreadJournal.segment_ended(..., acp_session_id=None, native_session_id=None)` additive keys
   (`journal.py:239-240` pattern); extend `close_segment` to stamp them; show them in `paa thread show`.
   For 2.18.0 the ACP `sessionId` is the codex thread id [ASSUMED from `threadId === this.sessionState.sessionId` in bundle];
   keep both fields and populate `native` from `session/new` `_meta`/`session_info_update` only when present.
3. **ACP driving path for thread segments**: give `HarnessBinding` an explicit kind (or detect ACP rows) so
   `ThreadEngine.run_segment` runs `codex-acp` through `AcpClient` (`start` -> `initialize` -> `session/load` if the previous
   segment of the same harness has a session id, else `session/new` -> `prompt(_brief(ctx))` -> `close`) instead of `sandbox.run`.
   Add `AcpClient.load_session(session_id)` (`protocol.py` constant `METHOD_SESSION_LOAD`), and return `_meta` from `new_session`.
4. **Usage/raw events**: in `acp_adapter.py` `_text_collector`, parse `update.sessionUpdate == "token_usage"`
   (`update.usage.{totalTokens,inputTokens,outputTokens}`) into `InvocationUsage(provenance="reported")`; ignore unknown
   `sessionUpdate` kinds; never trust counts (existing `__post_init__` refuses malformed). Thread-engine path journals the
   same totals on the ENDED row. `_codex/rawEvent`/`_codex/accountUsage` must NOT be implemented for this adapter (absent) —
   say so in the row comment and the PR body; if the owner wants them, the adapter must be savid's, a different pin.
5. **Manifest**: add a `codex-acp` `SubagentManifest` (`harness_kind="acp"`, tier T1 until an integration test, `binding_id="codex-acp"`,
   env `OPENAI_API_KEY`, `CODEX_HOME`) only if #303 scope includes subagent dispatch [ASSUMED optional].
6. **Tests/plan**: update `test_harness_rows.py` (verified set, argv-not-brief exclusion, `_PACKAGE_DIGEST_RE` pins), `test_harness.py:64`,
   `tests/thread/test_record.py` (new fields, extra=forbid still), `tests/thread/test_journal.py` (goldens unchanged when keys absent),
   `tests/acp/test_codex_adapter.py` (pins set; symlink target hashed; version parse), `tests/acp/test_client_*.py` (`session/load`),
   `tests/agents/test_acp_adapter.py` (token_usage -> reported usage; malformed -> refused/unavailable; hostile huge counts),
   `tests/thread/test_engine.py` (ACP-kind segment drives client; resume uses stored session id; fallback to `codex` row intact).
   Commands: `<wt>/.venv/bin/python -m pytest tests/acp tests/thread/test_harness_rows.py tests/thread/test_harness.py tests/thread/test_record.py tests/thread/test_journal.py tests/thread/test_engine.py tests/agents/test_acp_adapter.py -q -p no:cacheprovider`.
