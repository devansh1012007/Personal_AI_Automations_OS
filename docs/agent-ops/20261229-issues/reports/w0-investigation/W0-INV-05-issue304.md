<!-- ORCH-DIGEST:START -->
agent: W0-INV-05 | role: INV | task: W0-INV-05 | issue: #304
status: DONE
code_commits: none | files_changed: 0 (read-only investigator; this report is the only file written)
tests: added 0, changed 0; scoped run: PR tree (git-archive export, PYTHONPATH override) tests/acp/test_client_mediation.py tests/thread/test_harness_rows.py tests/acp/test_opencode_permission_ask_live.py -o addopts="" -q -p no:cacheprovider -> 106 passed, 4 skipped; main baseline -> 100 passed, 3 skipped; reversal (PR tests vs main src) -> 3 failed (harness-row pins), 103 passed
findings: BLOCKER 0 | MAJOR 4 | MINOR 5 | NIT 2   (investigator; see §11 ranked)
verdict: N/A (investigator)
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: 3
least_confident_about: whether opencode acp reaches a provider under the live test's credential-less child env (not executed; --version was the only download invocation)
confidence: high on protocol/source facts (schema + opencode v1.19.6 source read directly); med on live-test outcome (inferred, not run)
<!-- ORCH-DIGEST:END -->

# W0-INV-05 — Issue #304 investigation (read-only)

Run 20261229-issue-sweep, wave 0. Investigator W0-INV-05. Scratch: `/tmp/inv-304/` (inventory §11.4).
Evidence tags per STANDING-ORDERS §6. Line numbers are `main@8eeaf897` unless marked **[PR]** (branch
`f12ce287`, read via `git show`/`git archive`; never checked out). Paths under `/tmp/inv-304/`:
`api/oc-*` = opencode `v1.19.6` source fetched from `raw.githubusercontent.com/anomalyco/opencode/v1.19.6/…`;
`api/acp-v1-schema.json` = `agentclientprotocol/agent-client-protocol@main` `schema/v1/schema.json`.

## 1. Question and scope

Determine what PR #548 delivers against issue #304, what remains, whether the opt-in live check can run
here, and whether to advertise `fs.writeTextFile`/`terminal`. Missing inputs and handling: `gh` and PR
description are forbidden/absent → PR content taken from the branch diff only. No opencode/claude/codex
binary installed → pinned opencode 1.19.6 was fetched read-only (sha256 verified against the GitHub
digest) and invoked with `--version` only. The PR worktree `/home/z/projects/PAA/wt/fix-304-acp-residual`
belongs to the implementer and was not touched; PR tests were run from a `git archive` export.

## 2. Summary

1. The issue's where-line is still true on main: `clientCapabilities` is `{"fs": {"readTextFile": True}}` only
   (`src/paa/acp/client.py:291`; issue cited :266 at dfd358f8). PR #548 does not touch `client.py`.
2. Issue "Fix" (1) posture recorded: PARTIAL — present as prose in `known_bypass_paths` for all three rows
   (binding + manifest), but the opencode posture is recorded as **unverified**, and the structured
   `HarnessBinding.approval_mode` field that #311 added (`harness.py:443`) is unused (`None`) by all three.
3. Fix (2) "test that a write requires a permission ask": PARTIAL — PAA's half is pinned against a fake
   agent that never writes; the agent's half is an opt-in test that skips here and, as written, cannot
   reach a provider. Fix (3) residual documented: DONE. Fix (4) T2 claim: all rows cap at T1, so no row
   overclaims; the cap is justified, and the "T2 front" CLI wording overstates.
4. Protocol facts (live spec): the agent **MAY** ask (`session/request_permission`); the honouring of the
   decision is **SHOULD**; capabilities are optional and only make methods *available* — no agent is
   required to route writes/commands through the client. Advertising `writeTextFile`/`terminal` would
   change nothing for opencode (§5.3).
5. opencode v1.19.6 source: the write tool asks (`permission: "edit"`) **then writes in its own process**;
   the ACP ask carries `toolCall.name = "edit"` (the permission category, not "write"); `fs/write_text_file`
   is a fire-and-forget mirror used only *after* approval and only if the client advertised it.
6. Live check: binary is runnable here (`--version` → `1.19.6`), but the test forwards no credentials and
   the sandbox child gets `HOME=<workspace>` → it would fail, not prove the posture. Recommended fix in §12.

## 3. Acceptance audit (issue "Fix", quoted verbatim)

> Fix: for each ACP binding, record the agent's approval mode in its row and test that a write requires a
> permission ask. Document the residual in the harness row's known_bypass_paths.

### A.1 — "record the agent's approval mode in its row" — PARTIAL

Every external row in the registry (there is no `harness_kind="acp"` row; all three are `command` bindings):

| Row | binding (PR) | manifest (PR) | tier cap | posture text recorded | status |
|---|---|---|---|---|---|
| claude-code | `harness.py:744-748` **[PR]** | `manifest.py:423-427` **[PR]** | T1 (`:739`) | "CLI posture: --permission-mode acceptEdits"; "if driven via ACP" — **no ACP path exists**: "No `acp` subcommand exists" (`harness.py:722`), description "ACP not spoken" (`:731`) | PARTIAL — posture is the `claude -p` CLI flag, not an ACP mode; the acceptEdits fact is **[ASSUMED]** (not re-probed here) |
| codex | `harness.py:793-797` **[PR]** | `manifest.py:451-455` **[PR]** | T1 (`:788`) | "CLI posture: -s workspace-write default; --approve-for-me opt-in unverified on codex-cli 0.179.0, #421" | PARTIAL — "No `acp` subcommand (help grep)" (`:759`); the row's own comment records the `--approve-for-me` flag as unverified (`:770-775`) |
| opencode | `harness.py:844-849` **[PR]** | `manifest.py:480-484` **[PR]** | T1 (`:839`) | "approval posture: unverified — opencode acp 1.19.6's permission ask for a write was not exercised against the pinned build, #304" | PARTIAL by design — the one ACP-speaking row, and its posture is an explicit "unverified" |

- `HarnessBinding` already has a structured `approval_mode: str | None` with allowed values
  `("interactive","mediated","auto-accept","deny")` (`harness.py:95-100`, `:443-445`), enforced only when
  `third_party_acp_bridge=True` (`:505-537`). All three rows leave it `None` and the PR encodes the posture as
  free prose in `known_bypass_paths` — machine-readability the field was built for is forgone. `[VERIFIED]`
- The issue's "codex-acp … read-only, agent and agent-full-access modes" refers to a third-party bridge
  (`@zed-industries/codex-acp`); no such row exists — the only mention of bridges is the #311 field and
  `synthetic-claude-code-acp` test fixtures (`tests/thread/test_harness_rows.py:413-549`). `[VERIFIED]`
  The modes named in the issue are **[UNKNOWN]** (not verified against any bridge).

### A.2 — "test that a write requires a permission ask" — PARTIAL

What the PR pins with the FAKE agent (`tests/acp/test_client_mediation.py` **[PR]** `:772-901`):

- `test_initialize_advertises_read_only_client_capabilities` (`:775-801`): monkeypatches `client.call`,
  asserts `clientCapabilities == {"fs": {"readTextFile": True}}`. Proves the handshake shape only.
- `TestTheWriteResidual::test_a_write_tool_call_is_mediated_only_through_the_permission_ask` (`:815-849`):
  fake agent sends one ask with `toolCall.name="write"`, `rawInput={"command":"notes.txt"}`, options
  allow-1/reject-1 (`tests/acp/fake_agent.py:222-238`). Asserts ASK → reject-1 selected, `PROPOSED`+`DENIED`
  ("denied_unattended"), no `COMPLETED`; then `allow=["write*"]` → allow-1 → `COMPLETED`.
- `TestTheWriteResidual::test_a_write_or_terminal_request_cannot_ride_the_fs_door` (`:851-901`): injects
  `fs/writeTextFile` and `terminal/create` requests into `_serve_agent_request`; asserts `-32601` ×2 and that
  `out.txt` does not exist.

What this proves: PAA's *mechanism* — a permission ask that arrives is decided by the deterministic policy,
journaled, and fails closed (`client.py:546-669`); the client serves only `session/request_permission` and
`fs/read_text_file` (`client.py:554-564`); the capability advertisement is read-only (`client.py:291`).

What this does **not** prove (stated plainly):
- That any real agent *sends* an ask before writing. The fake agent has no write capability at all — it only
  emits an ask with a caller-chosen label; `assert not (workspace/"out.txt").exists()` is vacuous (nothing in
  the test can create it).
- That an agent honours a rejection. ADR-0053 already concedes the loopback is "self-referential by
  construction … not third-party evidence" and names the blind spot (#279): the policy judges a name and
  arguments "the agent reports" and "cannot verify that report" (`docs/adr/0053-acp-v1-minimal.md:133-135,157-165`).
- The tool name "write": opencode's real ask carries `"edit"` (§5.2), so the `allow=["write*"]` half
  demonstrates a rule shape no real opencode ask would match. `[VERIFIED api/oc-packages_opencode_src_acp_permission.ts:66]`
- Reversal check: these three client tests **pass on main's source too** (3 failed = only the harness-row
  pins; 103 passed) — they are regression pins of existing behaviour, not fail-before evidence of a fix.
  `[RAN PR tests vs main src -> FAILED ×3 test_every_real_row_discloses_acp_write_terminal_residual[…]; 3 failed, 103 passed, 3 skipped]`

Opt-in live test (`tests/acp/test_opencode_permission_ask_live.py` **[PR]**): skipif `PAA_ACP_LIVE!=1` or no
`opencode` on PATH (`:36-39`); resolves via `resolve_opencode_acp_command()` (exact `==1.19.6` gate +
`opencode acp --help` exit 0, `src/paa/acp/opencode.py:58,103,120-141`); starts `SubprocessSandbox`, prompts
"Create a file named hello.txt … using your file-writing tool" (`:30-33`), asserts a `TOOL_CALL_PROPOSED`
exists and `hello.txt` was not written (`:80-92`). If run and green it would prove: opencode 1.19.6, under
its *default* config, asks before a write and honours the reject. It cannot run here as written (§10).

### A.3 — "Document the residual in the harness row's known_bypass_paths" — DONE

All six locations carry one sentence naming `fs.readTextFile`, "writes and terminals are unmediated unless
the agent asks permission", and a posture (§3 table). Pinned by
`tests/thread/test_harness_rows.py:95-129` **[PR]** (parametrised over the three rows, both binding and
manifest). `[RAN -> passes on PR tree; fails on main]`. NIT: the claude/codex sentences say "if driven via
ACP", a path their own rows say does not exist; the existing "native shell" sentences already cover the
command path.

### A.4 — "Any T2 claim for an ACP agent needs that checked per agent" — no overclaim; cap justified

- All three bindings `evidence_tier_cap="T1"` (`harness.py:739,788,839` **[PR]**); all three manifests
  `harness_kind="command"`, `mediation_mode="unmediated"`, `evidence_tier="T1"` (`manifest.py:411-414,439-442,467-470` **[PR]**).
  Registry refuses overclaim (`manifest.py:253-263`). Tier definitions: `harness.py:74-78,402-408`.
- Cap is justified by ADR-0060 ("T2 only where ACP or record-proxy mediation is integration-proven", `harness.py:29-30`;
  `docs/adr/0060-…md:8,13`) — the opencode row's own comment says mediation "is not integration-proven" (`harness.py:806-811` **[PR]**).
- Overstating copy that remains: `src/paa/cli/acp.py:11-12` ("the **T2** front"), `:366` ("through PAA's T2
  mediator"), `:257`; `client.py:2` ("the T2 front"). With the ask a protocol MAY, "T2" there names a
  mechanism, not an evidenced tier.

## 4. Root cause / mechanism for what is still missing

The residual is structural, not a bug: ACP leaves *whether to ask* and *whether to honour the answer* to the
agent (MAY/SHOULD, §5.1), and PAA's mediator sees only what crosses the pipe. PAA can therefore attest "an ask
was answered", never "nothing was written". The sandbox is the enforcing boundary (ADR-0053:163-164).
Closing the gap means either a real run against the pinned build (the live test) or an enforcement boundary
(subprocess backend has "no filesystem, network or syscall boundary", `sandbox/subprocess_backend.py:1108`).

## 5. Task C — advertise `fs.writeTextFile` / `terminal`?

### 5.1 Protocol (live v1 schema + docs)
- `ClientCapabilities.fs.{readTextFile,writeTextFile}`, `terminal: bool` ("support all terminal/* methods");
  `session` sub-capabilities are compaction/configOptions/notices — there is **no** `requestPermission`
  capability: permission is a baseline client method (`meta.json` clientMethods). Capabilities optional;
  omitted = unsupported (`api/acp-v1-schema.json $defs.ClientCapabilities`).
- Permission: "The Agent **MAY** request permission … before executing a tool call"; "Clients **MAY**
  automatically allow or reject permission requests according to the user settings"; on cancel the Client
  **MUST** answer `cancelled`. Security: agents "**SHOULD** act on a selected option according to its known
  kind", "**SHOULD** perform only the operation the approved request described", "SHOULD NOT treat an
  outcome they don't recognize as approval". `name` is "opaque, informational metadata and do[es] not
  advertise a capability or grant authorization" (tool-calls docs).
- `fs/write_text_file`: "Only available if the client supports the fs.writeTextFile capability"; agents
  "**MUST NOT** attempt to call the corresponding filesystem method" when absent; "The Client performs these
  operations itself, so it is responsible for checking them"; "Clients **SHOULD** ask the user before …
  changes files that control execution or approval". `terminal/*`: create/output/release/wait_for_exit/kill;
  "A permission request from the Agent does not replace the Client's own checks".

### 5.2 What opencode 1.19.6 actually does (source at the pinned tag)
- `tool/write.ts:54-64`: `ctx.ask({permission:"edit", patterns:[relpath], always:["*"], metadata:{filepath,diff}})`
  then **its own** `fs.writeWithDirs`. `permission/index.ts:28-37`: unmatched rule defaults to `"ask"`;
  `:204-212` maps `edit|write|apply_patch` → category `"edit"`.
- `acp/permission.ts:20-24` options `once/always/reject`; `:56-59` no `requestPermission` → auto-reject;
  `:61-70` forwards the ask with `toolName: permission.permission` (so `name="edit"`, `rawInput={filepath,diff}`);
  `:78-82` non-once/always (incl. `cancelled`) → reject; `:84-86,99-115` **after** approval, and only if
  `connection.writeTextFile` exists, fires a `writeTextFile` mirror (errors swallowed) — never the write path.
- `acp/service.ts:51-53` connection uses only `requestPermission|writeTextFile`; **no terminal use**; the
  only `clientCapabilities` read is `_meta["terminal-auth"]` (`:102`). Config/`OPENCODE_PERMISSION` env can
  set `edit:"allow"` and suppress asks (`config/config.ts:559-578`) — a posture bypass to name.

### 5.3 Server side (`paa acp serve`) — already
Answers `fs/read_text_file` from the scoped workspace (`server.py:278-279,401`), advertises
`agentCapabilities={"loadSession":False}` (`:346`), everything else `-32601` (`:291`). No write/terminal.

### 5.4 Options
1. **Keep `client.py` unchanged in THIS PR; finish the docs/test half** — smallest correct scope. The PR's
   title is "residual", and the residual is a protocol property. Recommended.
2. Advertise `terminal` + implement `terminal/*` behind `ToolPermissionPolicy` + sandbox — would mediate
   opencode's bash only if opencode used it (it does not in 1.19.6; **[UNKNOWN]** for later builds), and
   needs a 5-method surface with env/cwd/output-cap handling (ADR-0053:167: each method "carries its own
   tests"). Separate issue.
3. Advertise `writeText` and refuse/forward — opencode calls it only post-approval as a mirror; a server-side
   write would be a *second* writer and a protected-path door (`fs.py` read rules would need a write twin). No
   mediation gain. Reject.
4. Client-side enforcement instead of advertisement: assert post-turn that the worktree diff is empty after
   a denied run (T1 evidence of the agent's honouring). Bounded, but a separate follow-up.

## 6. Patterns to follow
- Structured posture: `approval_mode` field + `_ACP_BRIDGE_APPROVAL_MODES` (`harness.py:95-100,443-445`);
  #311 bridge rows (`tests/thread/test_harness_rows.py:413-549`).
- Opt-in vendor tests: marker `requires_opencode` + `PAA_EVAL_OPENCODE_CREDENTIALS=1`
  (`pyproject.toml` markers) — the new live test invents `PAA_ACP_LIVE` and uses no marker.
- Wire vocabulary single source: `protocol.py` (`METHOD_*` constants); ADR-0060 §5 verification comment style
  (`harness.py:765-775`).

## 7. Invariants to preserve
Ledger-before-decision and fail-closed option selection (`client.py:640-669`); one framing kit
(`protocol.py:86-98`); jailed reads via `fs.read_scoped_text_file` (`client.py:695-701`); exact opencode pin
(`harness.py:838`); `TIER_OVERCLAIM` gate (`manifest.py:253-263`); README status block regenerated
(`scripts/status.py`; the PR's merge commit f12ce287 resolved exactly this).

## 8. Test landscape — what `tests/thread/test_harness_rows.py` pins
`TestTheRealRowsExist`: rows exist, non-empty bypass lists, `host_path_argv` (`:80-93` main); **new** each
row's bypass text contains `fs.readTextFile`, "writes and terminals are unmediated", the expected posture
substring, and `posture:` in both binding and manifest (**[PR]** `:95-129`). `TestArgvMatchesTheVerifiedFacts`
(`:133,145,159` main) skip without installed binaries. Missing: opencode asks under `"edit"` not `"write"`; the
live test's provider precondition; a test that the live test's skip is visible in reports.

## 9. Baseline results
- Main: `[RAN .venv/bin/python -m pytest tests/acp/test_client_mediation.py tests/thread/test_harness_rows.py -o addopts="" -q -p no:cacheprovider -> 100 passed, 3 skipped in 11.88s]` (skips: claude/codex/opencode not installed).
- PR tree (`git archive` → `/tmp/inv-304/pr-tree`, `PYTHONPATH=/tmp/inv-304/pr-tree/src`): `… tests/acp/test_client_mediation.py tests/thread/test_harness_rows.py tests/acp/test_opencode_permission_ask_live.py -o addopts="" -q -p no:cacheprovider -> 106 passed, 4 skipped in 11.26s`.
- New tests by node id -> 6 passed. Reversal vs main src -> 3 failed (row pins), 103 passed, 3 skipped.
- Note: the mandated `-q` doubles with `addopts="-q"` and hides the summary line; add `-o addopts=""`.
- Not run: ruff/mypy on PR (orchestrator gate); live test (would skip: `which opencode` -> NOT FOUND).

## 10. Live check feasibility
- Pin: exact `==1.19.6` everywhere (`harness.py:838`, `src/paa/evals/harnesses.py:770`, `cli/acp.py:373`); the
  `>=1.19.6,<3.0.0` range the brief attributes to #483 is **not** on main (`git log -S'">=1.19.6'` -> no hits) — [UNKNOWN] where it lives.
- Release `v1.19.6` exists (repo moved `sst/opencode` → `anomalyco/opencode`, published 2026-11-17, 36 assets).
  Linux x86_64 assets: `opencode-linux-x64.tar.gz` 79,862,500 B; `opencode-linux-x64-musl.tar.gz` 79,891,356 B;
  `opencode-linux-x64-baseline.tar.gz` 79,862,500 B; `opencode-linux-x64-baseline-musl.tar.gz` 79,891,355 B;
  desktop: `-amd64.deb` 123,346,588; `-x86_64.AppImage` 159,558,715; `-x86_64.rpm` 106,398,133.
  `[RAN curl … opencode-linux-x64.tar.gz -> 200, 79,862,500 B; sha256sum -> 47734e08…09a057 == API digest]`;
  npm `opencode-linux-x64@1.19.6` tarball sha1 `167f4907…` == registry shasum; embedded binary sha256
  `aab0a58c…61173` **identical** to the GitHub binary (both install channels ship the same bytes).
  `[RAN /tmp/inv-304/extract/opencode --version -> 1.19.6, exit 0]` also under `PATH=/usr/local/bin:/usr/bin:/bin HOME=<ws>`.
- Can it legitimately run here? **Not as written.** (a) `which opencode` -> not found → skips; putting the
  binary on PATH is a global install (forbidden) or a per-process PATH override. (b) Even on PATH, the test
  passes no `env=` and `build_child_env` sets `HOME=<workspace>` on Linux (`sandbox/base.py:849-853`) — no
  credentials, no opencode config/auth → "a provider the agent can reach" is unsatisfiable; no local
  model server here (`ss` -> no listener on 11434/8080/8000). The harness `opencode run` binding forwards
  `XDG_*` for exactly this reason (`harness.py:832-837`); the live test does not. (c) `allow_network=False`
  is advisory on the subprocess backend (`subprocess_backend.py:893-896`). (d) I did not execute `opencode acp`
  (beyond `--version`, per brief), so `acp --help` exit 0 and the real ask are **[UNKNOWN]** by run — but
  read from source (§5.2) the default-config behaviour is: ask under `"edit"`, then write.
- What it would prove if green: opencode 1.19.6 default config asks before a `write`-tool write and honours a
  reject; nothing about `edit`/`apply_patch`, bash, `OPENCODE_PERMISSION`/config `edit:"allow"`.

## 11. Risks, unknowns, out-of-scope, scratch
- Ranked findings: MAJOR-1 live test cannot reach a provider (env-less child, `HOME=ws`) → fix before relying on it.
  MAJOR-2 live test asserts on *any* `TOOL_CALL_PROPOSED` (`:68-72,80`) — a `bash` ask satisfies it while
  `hello.txt` stays unwritten only by luck; it should filter `payload.tool == "edit"` and also fail on a
  non-`end_turn` stop. MAJOR-3 fake-agent test uses `tool_name="write"`, which real opencode asks never carry
  (`"edit"`); document the mapping or pin both. MAJOR-4 `approval_mode` field unused for the three rows (posture
  is unparseable prose). MINOR-1 `PAA_ACP_LIVE` diverges from `requires_opencode` marker convention; MINOR-2
  `--strict-markers` means an unregistered marker would error (none used — fine); MINOR-3 "if driven via ACP"
  on rows without ACP; MINOR-4 CLI "T2 front" wording vs T1 caps; MINOR-5 PR adds README count +7 tests
  (11,509→11,516) — regenerate after any change. NIT-1 `client.py:2` T2 wording; NIT-2 live test uses
  `datetime(1970…)` instead of `since`-none.
- Unknowns: real opencode ask under live run; claude `acceptEdits` and codex flags not re-probed; bridge
  modes named in the issue; where `>=1.19.6,<3.0.0` originates; later opencode builds' terminal use.
- Out of scope: (1) `cli/acp.py:257,366` "T2" wording; (2) `opencode.py:120` `acp --help` probe is the only
  capability gate (no `--version` of the `acp` subcommand); (3) ACP `schema/v2` exists on `main` — the
  server/client pin `PROTOCOL_VERSION=1` (`protocol.py:140`); a v2 audit is a separate issue.
- Scratch (`/tmp/inv-304/`, 585 MB): `api/` (opencode source ×9 `oc-*.ts`, `acp-v1-schema.json`, `acp-v1-meta.json`,
  `release-1.19.6.json`, npm meta ×2, repo listings ×6, docs html ×6); `dl/opencode-linux-x64.tar.gz`,
  `dl/npm-opencode-linux-x64-1.19.6.tgz`; `extract/opencode` (215,845,040 B, `--version` only),
  `extract-npm/package/{package.json,bin/opencode}`; `pr-tree/` (880 files: `git archive` of PR `src tests pyproject.toml`);
  empty `home/`, `ws/`. Main clone left clean (`git status --short` -> 0 lines); no git state changed; no `gh`.

## 12. Recommended change list to complete #304 in PR #548 (smallest correct scope)
1. `tests/acp/test_opencode_permission_ask_live.py`: forward credentials/state to the child — pass
   `env=` built from explicit operator-provided names (reuse the `XDG_*` allowlist the harness row already
   names, or `paa.acp.cli`'s `_provider_environment` allowlist) and skip (not fail) when none is configured;
   select the `TOOL_CALL_PROPOSED` rows with `payload["tool"] == "edit"` (opencode's category) and assert the
   stop reason is `end_turn`; keep `assert not written`.
2. Same file: record the outcome in the row comment — after the first green run, change the opencode posture
   text (binding + manifest) from "approval posture: unverified — …" to the verified fact with date and
   build, and update `tests/thread/test_harness_rows.py` expected substring accordingly.
3. `src/paa/thread/harness.py` + `src/paa/agents/manifest.py`: set `approval_mode` on the three rows
   (`claude-code`/`codex`: their CLI posture; `opencode`: `"interactive"` once verified, else leave `None`
   and say so) or extend the test to assert `binding.approval_mode is not None`; drop "if driven via ACP"
   from the two rows that have no ACP path; mention `OPENCODE_PERMISSION`/`permission.edit="allow"` as the
   posture-suppressing bypass.
4. `tests/acp/test_client_mediation.py`: add a fake-agent case where the ask's name is `"edit"` with
   `rawInput={filepath,diff}` and the option ids opencode uses (`once/always/reject`) — pins PAA's half
   against the real wire shape; rename "write" claims accordingly.
5. `README.md`: regenerate the status block after 1–4.
6. Do **not** advertise `fs.writeTextFile`/`terminal` in this PR (§5.3); file a separate issue for a
   terminal/* surface if wanted, gated on a real agent that uses it.
7. `src/paa/cli/acp.py:11,257,366` + `client.py:2`: reword "T2 front" to "mediated front (T1-capped until
   the per-agent live check passes)" — or leave and record as follow-up.

Test plan: run §9 commands (PR tree via worktree `.venv`) and expect 106 passed, 4 skipped → after (1) still
4 skipped here; run the live test once on a host with `opencode` 1.19.6 on PATH, `PAA_ACP_LIVE=1` and a
credentialed store; record command+output in the PR; then re-run `tests/thread/test_harness_rows.py`.

## 13. Verified vs unverified
Verified: everything tagged above (diff content, line cites, protocol schema/docs quotes, opencode v1.19.6
source, release assets/digests, `--version`, scoped pytest outcomes). Unverified: any live ACP conversation
with any real agent; `opencode acp --help` exit status; claude/codex CLI flags; the modes named in the issue;
origin of `>=1.19.6,<3.0.0`. Nothing in this report should be read as "a write was shown to require a
permission ask" — that is precisely the fact #304 still needs.
