<!-- ORCH-DIGEST:START -->
agent: W0-INV-08 | role: INV | task: ACP architectural map (shared seam for #290/#303/#304/#311/#416) | issue: #290,#303,#304,#311,#416
status: DONE
code_commits: none | files_changed: 1 (/home/z/projects/PAA/download/ops-20261229-issues/reports/w0-investigation/W0-INV-08-acp-map.md)
tests: added 0, changed 0; scoped run: `.venv/bin/python -m pytest tests/acp tests/thread -q -p no:cacheprovider` -> exit 0 (3 vendor-binary skips); same scope without the redundant -q -> 473 passed, 3 skipped in 57.72s; `ruff check` on the seam files -> All checks passed!
findings: BLOCKER 0 | MAJOR 0 | MINOR 0 | NIT 0   (investigator map; out-of-scope observations below are not issue audits)
verdict: n/a (investigator)
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: 9
least_confident_about: the merge order (it is a recommendation, and it contradicts mission assumption A-003 by putting #416 before #303); real npm/PyPI digests for #311/#303 were not obtainable (no network, brief says none needed)
confidence: high for every path:line on main @ 8eeaf897 (all read in full) and for the branch diffstats/conflicts (computed); med for what each issue's FULL write-set will be (inferred from issue text, not from a plan)
<!-- ORCH-DIGEST:END -->

# W0-INV-08 — The ACP seam: one shared architectural map

Run `20261229-issues`, wave 0. Repo read at `main` @ `8eeaf897`
[RAN `git -C /home/z/projects/PAA/Personal_AI_Automations_OS rev-parse HEAD` -> `8eeaf8978aba16b82bf1e946db237e22d61aaf46`].
PR branches were read with `git show origin/<branch>:<path>`, `git diff origin/main...origin/<branch>` and the
trivial three-way `git merge-tree <base> <a> <b>` (prints only; touches no index, ref or object store)
[RAN `git status --porcelain | wc -l` after every run -> `0`]. No `gh`, no network, no agent spawned.

> Tags: `[VERIFIED path:line]` read at that line on `main @ 8eeaf897` unless a branch is named;
> `[RAN cmd -> result]` executed here; `[ASSUMED]` inference; `[UNKNOWN]` not verified.
> "seam files" below means `src/paa/acp/{client,protocol,fs,opencode}.py`, `src/paa/agents/acp_adapter.py`,
> `src/paa/agents/manifest.py`, `src/paa/thread/{harness,harness_runner,record,journal,engine}.py`,
> `src/paa/pipelines/acp_client.py`, `src/paa/cli/acp.py`.

## 0. Question and scope

Produce the ONE map of the ACP seam five issues touch so five implementers converge. Inputs missing and how
handled: (a) two branches (`fix/311-...`, `fix/290-...`) do not exist on `origin`
[RAN `git rev-parse -q --verify origin/<b>` -> not found] — their write-sets are inferred from issue text and
marked `[ASSUMED]`; (b) the brief says "live-test convention (`PAA_ACP_LIVE`)" — it does not exist on main
[RAN `grep -rn PAA_ACP_LIVE src/ tests/ docs/ README.md` -> no hits]; it exists only on the #304 branch
(`tests/acp/test_opencode_permission_ask_live.py:3,37-38` there), (c) the brief points at
`test_extensions_transport.py` for `_meta`/`_codex` notifications — that file is the T1 **server** front
carrying the skill-extension surface (`tests/acp/test_extensions_transport.py:1-22`), not wire extensions;
the real answer is in section 5 from `client.py` itself. I did not audit the individual issues.

## 1. Summary

1. Three doors spawn a mediated ACP session and all converge on one class, `AcpClient` (`src/paa/acp/client.py:150`):
   `paa acp client` (`cli/acp.py:214-333`), the `builtin.acp-client` pipeline (`pipelines/acp_client.py:196-334`) and the
   subagent adapter (`agents/acp_adapter.py:229-369`). `paa thread run` is **not** one of them: the thread engine runs a
   one-shot `Sandbox.run`/`RecorderCore.record` (`thread/harness_runner.py:100-143`, `engine.py:1005`) and never opens an ACP
   session — so "#416/#303: store the agent's session on the segment" needs a thread-side ACP launch path that does not exist.
2. The shipped manifests are all `command` rows at T1 (`manifest.py:409-476`); no shipped manifest has `harness_kind="acp"`.
   The `AcpSubagentAdapter` is registered for `AdapterKind.ACP` (`orchestrator.py:1808-1813`) but nothing routes to it today.
3. `resume='vendor-session'` is dead config: the field has no validator (`manifest.py:111`) and its only reader is a report
   dict (`orchestrator.py:2848`).
4. There is NO shared "resolve → verify pin → spawn same path" helper; four reimplementations exist (section 4), and the #311
   fields are construction-validated only — nothing verifies `package_digest` at launch.
5. The agent's `sessionId` is already persisted on main in exactly one place: the pipeline's `acp.exchange` COMPLETED row
   (`pipelines/acp_client.py:277`). The adapter discards it (`acp_adapter.py:273` is a local).
6. Additive conditional keys on `THREAD_SEGMENT_*` (the `approve_for_me` rule, `journal.py:159-176`) keep the v1 goldens
   byte-identical; a NEW `EventType` written under the thread correlation id flips the lineage out of "thread-only" for the
   recovery sweep (`ledger/recovery.py:915-924`) — do not add one.
7. Conflicts computed: #303 and #304 merge clean into main and conflict with each other only on `README.md`; #416 (456 behind)
   conflicts on `README.md` and `docs/Audit/agent-27-challenger.md` only — its `client.py`/`fake_agent.py` hunks merge clean.
8. Recommended order: **#290 → #304 → #311 → #416 → #303** (derivation in section 8.3; it differs from A-003).

## 2. A. Process/protocol flow — how a mediated ACP session starts and ends

**Who is the client.** In `AcpClient` PAA is the ACP *client*: it spawns the agent as a contained child and answers the two
agent→client methods. In `ACPServer` (`paa acp serve`) PAA is the ACP *agent* and the editor is the client
(`src/paa/acp/__init__.py:7-15`). Everything below is the client front unless "server" is named.

### 2.1 Door 1 — CLI `paa acp client -- <agent-cmd>` (`src/paa/cli/acp.py:214-333`)

| Step | Where | Fact |
|---|---|---|
| policy | `cli/acp.py:271-276` | `ToolPermissionPolicy(mode=PermissionMode(mode), allow, deny, ask)`; modes `ask,accept_edits,plan,bypass` (`:48`) |
| env | `:194-211` | only names in `_PROVIDER_ENV_ALLOWLIST` (`:176-191`) forwarded |
| sandbox | `:289-293` | `get_sandbox(settings.sandbox, unattended=..., allow_process_sandbox=...)` |
| ledger | `:296` | `Runtime.build()` only to get the ledger the mediation journals into |
| client | `:298` | `AcpClient(agent_command, policy=policy, ledger=runtime.ledger)` |
| spawn | `:300` → `client.py:199-232` | `start(sandbox, workspace=workspace.resolve(), env=child_env)`: `SandboxSpec(command, workspace_path, env, timeout_seconds, memory_mb, cpu_cores, allow_network)` (`client.py:221-229`) → `sandbox.open(spec)` returns a `SandboxSession` (`:230`; `sandbox/base.py:511`, `:987`) → `_read_loop` task (`:231`) |
| initialize | `:305` → `client.py:272-306` | sends `protocolVersion: 1`, `clientCapabilities`, `clientInfo` (`:284-295`); reply major must equal 1 or `AcpError(INVALID_PARAMS)` (`:297-303`); stores `agentCapabilities` (`:304-305`) |
| session/new | `:306` → `client.py:308-323` | params `{"cwd": str(self._workspace), "mcpServers": []}` (`:314-317`); returns `sessionId` |
| session/prompt | `:307-309` → `client.py:325-369` | one turn per session enforced by `_live_turns` (`:347-353`); sink registered only for the turn (`:355-356`, popped `:364`); returns `stopReason` (`:367-369`) |
| close | `:311-315` → `client.py:244-268` | `close()`: cancel reader + request tasks, `session.close()` (whole-tree kill), fail pending with `ConnectionError`. ACP has no session/close RPC: teardown is `session/cancel` then process kill |
| session/cancel | `client.py:371-373` | notification `{"sessionId"}`; the in-flight turn answers `cancelled` |

`paa acp opencode` (`cli/acp.py:336-404`) = `resolve_opencode_acp_command()` → `(binary, "acp")` then calls `client(...)`
(`:393-404`); it does not go through `HarnessRunner`, so its only probe is the one inside `opencode.py`.

### 2.2 Door 2 — pipeline `builtin.acp-client` (`src/paa/pipelines/acp_client.py`)

`AcpClientPipeline.run` (`:456-466`) shlex-splits the `agent_command` task param (`:468-491`) →
`AcpExchangeFacade.acp_exchange` (`:196-283`): `call_proposed(1, "acp.exchange", {command, prompt_sha256, workspace,
timeout_s, memory_mb})` (`:231-238`) → `_drive` (`:285-334`): `AcpClient(..., ledger=self._ledger)` (`:306-308`),
`start(self._sandbox, workspace=self._workspace, timeout_seconds=2*timeout_s, memory_mb)` (`:309-314`), `initialize`
(`:316`), `new_session` (`:317`), `prompt` (`:318-323`), `finally: close()` (`:324-325`) → `call_completed` with
`{stop_reason, update_count, transcript_sha256, session_id, agent_capabilities_keys, close_exit_code, close_killed_reason}`
(`:273-282`) or `call_failed` with the exception *type* only (`:254-260`). Result metrics add `evidence_tier: "T2"`,
`resume: "none"` (`:507-515`); `tokens_budget` is 0 (`:192-194`).

### 2.3 Door 3 — subagent adapter `AcpSubagentAdapter.invoke` (`src/paa/agents/acp_adapter.py:229-369`)

Registered for `AdapterKind.ACP` (`src/paa/agents/orchestrator.py:1808-1813`; `AdapterKind` at `agents/invocation.py:30-41`).

1. `_verified_binding` (`:373-393`): `get_binding(ctx.manifest.binding_id, require_verified=True)`; refusal reason
   `ADAPTER_BINDING_REFUSED` (`:103`). This is the "resolver/binding" step.
2. `_workspace_of` (`:395-412`, `ADAPTER_NO_WORKSPACE`), `_wall_clock_of` (`:414-428`, `ADAPTER_WALL_CLOCK_UNBOUNDED`).
3. `HarnessRunner.prepare(HarnessLaunchRequest(...))` (`:246-260`) → `src/paa/thread/harness_runner.py:77-98`:
   `get_binding(require_verified=True)` (`:79`), `ensure_backend_can_run` (`:80`), `BindingContext` (`:81-87`),
   `binding.command_for(context)` (`:88`), env = `dict(ctx.env_override)` when given else `binding.env_for` (`:89-93`),
   `verify_installed_version(sandbox, binary=argv[0], env=env)` when `verify_version` (default True) (`:94-97`).
   Note: the adapter passes `env_override=dict(ctx.env_release)` so the binding's `env_for` (markers + allowlist) is bypassed.
4. `factory(prepared.argv)` (`:272`) → `AcpClient(command, policy, ledger)` (`:190-191`); the **spawn** is `client.start(...)`
   (`:283-290`: `workspace`, `env=prepared.env`, `timeout_seconds=None`, `memory_mb=self.memory_mb` — `allow_network` is left
   at its default `False`, `client.py:208`, and the subprocess backend does not enforce it
   `sandbox/subprocess_backend.py:893-896, :1254`).
5. `initialize` (`:295`) → `new_session` (`:297-299`) → `prompt(session_id, ctx.task_prompt, on_update=_text_collector(...),
   timeout_seconds=remaining)` (`:302-311`); outcome mapping `_outcome_of_stop_reason` (`:491-505`).
6. `finally: _teardown` (`:339`, `:465-484`) = `cancel` then `close`, both shielded.
7. `InvocationResult` (`:342-369`): `evidence_tier_achieved=_achieved_tier(...)` (`:344-348`), `bypass_paths` =
   manifest ∪ binding (`:356-357`), `usage=InvocationUsage(provenance="unavailable")` (`:365`). No session-id field.

### 2.4 v1-minimal surface and what it deliberately omits

Quoted from the module docstring (`src/paa/acp/client.py:39-41`):

> "v1-minimal: initialize, one session, one turn at a time, streamed updates, cancel. No ``session/load``, no modes, no
> elicitation, no terminals — an agent that asks for those gets ``-32601``, the honest unknown method."

Agent→client methods the client **serves** (`client.py:554-557`): `session/request_permission` (`:581-669`) and
`fs/read_text_file` (`:671-726`, via `read_scoped_text_file`, `acp/fs.py:66-201`). Everything else answers
`METHOD_NOT_FOUND` (`:558-564`). Wire vocabulary lives once in `src/paa/acp/protocol.py` (`METHOD_*` at `:147-174`,
table `:30-47`); framing is imported from `paa.mcp.protocol` (`protocol.py:86-98`; ADR-0053 §2, `docs/adr/0053-acp-v1-minimal.md:62-73`).

### 2.5 What `clientCapabilities` advertises, and why

`client.py:288-291`: `"clientCapabilities": {"fs": {"readTextFile": True}}` with the comment "Declared exactly: this client
answers fs/read_text_file. No write, no terminal, no elicitation — an agent that asks for those gets the honest -32601."
Why: ADR-0053 §5 (`docs/adr/0053-acp-v1-minimal.md:95-112`) — the front mediates permission asks and jailed reads, journals
them on per-call lineages, and leaves writes/commands to the agent and the sandbox; the unmediated half is the "boundary
measurement gap" (`:149-155`) and the stated policy blind spot (`:157-165`, issue #279). The mirror on the server front is
`"agentCapabilities": {"loadSession": False}` (`src/paa/acp/server.py:346`).

## 3. B. Row model — every `HarnessBinding` field

Class `HarnessBinding` (`src/paa/thread/harness.py:346-547`), `@dataclass(frozen=True, slots=True)`; validators in
`__post_init__` (`:447-544`); constants `_EVIDENCE_TIER_CAPS` (`:78`), `_ENV_NAME_RE` (`:85`), `_VERSION_COMPARATOR_RE`
(`:92`), `_ACP_BRIDGE_APPROVAL_MODES = ("interactive","mediated","auto-accept","deny")` (`:95-100`),
`_EXACT_VERSION_PIN_RE = r"==\s*(\d+)\.(\d+)\.(\d+)\Z"` (`:104`), `_PACKAGE_DIGEST_RE = sha256:<64hex>|sha512:<128hex>` (`:107`).

| Field (line) | Type / default | Validator | Meaning |
|---|---|---|---|
| `name` (`:375`) | `str` | none | registry key; `ThreadError`s carry it as `harness=` |
| `description` (`:376`) | `str` | none | operator-facing sentence |
| `argv_factory` (`:377`) | `Callable[[BindingContext], tuple[str, ...]]` | none | builds the segment argv; `command_for` (`:546`) |
| `env_factory` (`:378`) | `Callable \| None = None` | none | extra env, merged into (never replacing) the sandbox allowlist (`env_for` `:549-561`) |
| `host_path_argv` (`:379`) | `bool = False` | none | argv names host paths → refused on a backend with real containment (`ensure_backend_can_run` `:662-686`) |
| `env_allowlist` (`:381`) | `tuple[str, ...] = ()` | each matches `_ENV_NAME_RE` (`:471-478`) and is not in `RESERVED_CHILD_ENV` (`:479-485`; `sandbox/base.py:691`) | NAMES never values of operator env forwarded to the child |
| `version_range` (`:391`) | `str = ""` | each comma token matches `_VERSION_COMPARATOR_RE` (`:456-465`); if non-empty `version_args` must be non-empty (`:466-470`) | the range the facts were verified against; `""` = no claim |
| `version_args` (`:399`) | `tuple[str, ...] = ("--version",)` | see above | argv of the launch-time version probe |
| `evidence_tier_cap` (`:402`) | `str = "T1"` | in `_EVIDENCE_TIER_CAPS` (`:448-455`) | highest tier the binding can PROVE |
| `known_bypass_paths` (`:410`) | `tuple[str, ...] = ()` | none | surfaces PAA does not see, one sentence each |
| `verified` (`:416`) | `bool = False` | none | fail-closed default; gates `get_binding(require_verified=True)` |
| `verified_at` (`:421`) | `str \| None = None` | date without claim refused (`:538-544`) | probe date; `None` for fakes |
| `third_party_acp_bridge` (`:427`) | `bool = False` | if True: `package_name` non-empty & stripped (`:506-516`), `version_range` matches `_EXACT_VERSION_PIN_RE` (`:517-523`), `package_digest` not None (`:524-530`), `approval_mode` not None (`:531-537`); all raise `ACP_BRIDGE_UNPINNED` | row launches a third-party ACP bridge package (#311) |
| `package_name` (`:435`) | `str \| None = None` | see above | e.g. `@zed-industries/claude-code-acp` |
| `package_digest` (`:439`) | `str \| None = None` | if not None, matches `_PACKAGE_DIGEST_RE` (`:486-494`) | pinned artifact digest — **checked for shape only** |
| `approval_mode` (`:443`) | `str \| None = None` | if not None, in `_ACP_BRIDGE_APPROVAL_MODES` (`:495-504`) | recorded posture |

`BindingContext` (`:110-136`): `workspace, thread_id, segment_id, task_prompt=""` (≤ `_MAX_TASK_PROMPT_CHARS=4000`, `:72`,
`:129-136`), `approve_for_me=False`.

### 3.1 The registry (`_REGISTRY`, `src/paa/thread/harness.py:868-875`)

| name | row lines | version_range | cap | verified / at | env_allowlist | bypass |
|---|---|---|---|---|---|---|
| `fake-alpha` | `:690-700` | `""` | T1 | True / None | () | () |
| `fake-beta` | `:703-713` | `""` | T1 | True / None | () | () |
| `fake-recorded` | `:851-863` | `""` | **T3** | True / None | () | () — proof is `tests/agents/test_command_adapter_recorder.py` |
| `claude-code` | `:727-747` | `==2.1.333` (`:738`) | T1 (`:739`) | True / 2026-12-18 | `ANTHROPIC_API_KEY` | 3 sentences (`:740-744`) |
| `codex` | `:771-791` | `==0.179.0` (`:782`) | T1 | True / 2026-12-18 | `OPENAI_API_KEY, CODEX_HOME` | 3 (`:784-788`) |
| `opencode` | `:812-837` | `==1.19.6` (`:828`) | T1 | True / 2026-12-18 | 4 XDG roots (`:822-827`) | 3 (`:830-834`) |

No shipped row sets `third_party_acp_bridge`, `package_*` or `approval_mode` (defaults only). All three vendor rows are
`host_path_argv=True` command rows; the opencode row's comment names `opencode acp` as "the named upgrade path" (`:796-801`).
Access: `known_harnesses()` (`:878-880`), `get_binding(name, require_verified=False)` (`:883-901`).

### 3.2 The ADR-0060 verified-facts check

Code: `HarnessBinding.ensure_facts_verified` (`src/paa/thread/harness.py:643-660`). It checks **one fact only**: the `verified`
boolean. False → `ThreadError("HARNESS_FACTS_UNVERIFIED: ...", harness, verified, verified_at)` (`:654-660`). It does not
re-check version, digest, argv or env. Called by `get_binding(..., require_verified=True)` (`:899-900`), whose callers are:
`HarnessRunner.prepare` (`harness_runner.py:79`), `ThreadEngine.run_segment`/`swap` (`engine.py:898`, `:1102`),
`AcpSubagentAdapter._verified_binding` (`acp_adapter.py:384`), `resolve_opencode_acp_command` (`acp/opencode.py:58`), and
`SubagentRegistry._check_binding` — which calls `get_binding(binding_id)` **without** `require_verified` (`manifest.py:245`),
so an unverified binding still registers a manifest. The *version* half of ADR-0060 §5 is `verify_installed_version`
(`harness.py:563-641`): probe `(binary, *version_args)` inside `sandbox.run` in a scratch dir (`:588-596`), parse with
`parse_reported_version` (`evals/harnesses.py:172`), range with `version_in_range` (`:189`); mismatch message quotes only the
parsed token, but the refusal's details still carry `actual=output[:160]` (`harness.py:638`; docstring `:572-580` calls it
deliberate). Only caller: `HarnessRunner.prepare` (`harness_runner.py:94-97`). Pinned by `tests/thread/test_harness_rows.py:285-317`
and `test_harness_version_probe.py`.

### 3.3 `known_bypass_paths` downstream `[RAN grep -rn known_bypass_paths src/]`

- Unioned into `InvocationResult.bypass_paths` by the ACP adapter (`agents/acp_adapter.py:356-357`) and the command adapter
  (`agents/command_adapter.py:271-272`) — manifest ∪ binding; the internal adapter uses the manifest alone
  (`agents/internal_adapter.py:208,230,324,336`).
- Printed by the orchestrator in two report dicts (`agents/orchestrator.py:2101` `"bypass_paths"`, `:2851` `"known_bypass_paths"`)
  — manifest side only, so a sentence that exists only on the binding never reaches a report.
- Marketplace declarations (`marketplace/specialist_package.py:91,149,191,340,384`, `specialist_registry.py:857`).
- **Not read anywhere in `src/paa/thread/`** other than the binding itself: neither `ThreadJournal` nor `ThreadRecord` writes
  the bypass list per segment. The manifest rows mirror the binding sentences by hand (`manifest.py:403-408` "mirrored from
  the bindings"; external rows `:419-425, :442-448, :465-471`), and no test pins the two copies equal on main — the #304
  branch adds one (`tests/thread/test_harness_rows.py` there, parametrized over the three vendor rows).

### 3.4 Where T1/T2/T3 are defined and what a T2 claim requires

Definition: ADR-0060 §1 (`docs/adr/0060-external-harness-boundary-honesty.md:6-9`) — T1 observed (manifest facts + worktree
diff; "What crossed: bytes on disk"), T2 mediated ("the harness's permission asks and file reads crossed the ACP or
record-proxy boundary and were journalled; an unclear policy verdict is a denial"), T3 contained (`SandboxSession` under the
recorder). The tuple is restated three times in code: `_EVIDENCE_TIER_CAPS` (`harness.py:78`), `_EVIDENCE_TIERS`
(`manifest.py:66`), `_TIERS` (`acp_adapter.py:109`). A T2 claim requires all of:
1. binding `evidence_tier_cap="T2"` — "T2 only where ACP or record-proxy mediation is integration-proven" (`harness.py:402-408`)
   and "ACP field names are checked against the current ACP spec and each installed CLI before any T2 claim" (ADR-0060 §5,
   `:13`); "the gate for upgrading a tier is an integration test, not a docstring" (`:14`). #304 adds the per-agent condition:
   a write must be shown to arrive as a permission ask (issue text; the branch records opencode's posture as "unverified").
2. manifest `evidence_tier` ≤ the binding's cap, else `TIER_OVERCLAIM` at registration (`manifest.py:254-264`).
3. at run time `_achieved_tier` (`acp_adapter.py:508-522`): `"T2" if journalled_boundary and turn_answered else "T1"`, then
   `min(achieved, manifest_tier)` — a ledger must be wired into the adapter and a turn must have answered.
4. the pipeline door asserts `evidence_tier: "T2"` in its metrics unconditionally (`pipelines/acp_client.py:513`) and the
   subagent path records the achieved tier on the child row (`acp_adapter.py:344-348`). The thread journal records no tier
   (see out-of-scope F-3).

## 4. C. Pinning pattern — who verifies what, and the duplication

### 4.1 The opencode binding (`src/paa/acp/opencode.py:23-141`)

`which(binary_name)` (`:47`, refusal `:48-52`) → `binary = os.path.realpath(found)` (`:56`, "Pin the real absolute file once")
→ `get_binding("opencode", require_verified=True)` (`:58`) — the range comes from the row — → scratch temp dir and minimal
env, no credentials (`:59-70`) → `subprocess.run([binary, "--version"], cwd=scratch, env=probe_env, timeout)` (`:74-82`,
`# noqa: S603`) → `parse_reported_version` (`:94`; unparseable → `PaaError(..., output_chars=len(output))` `:98-102`) →
`version_in_range(observed, binding.version_range)` (`:103`; mismatch → `PaaError(message, expected, observed,
output_chars, hint)` `:112-118`) → capability probe `[binary, "acp", "--help"]` (`:120-128`, nonzero → refusal `:135-139`) →
`return (binary, "acp")` (`:141`). Version range: the row's `==1.19.6`. **No digest is computed** for opencode. Probe and spawn
use the same realpath'd string, but nothing re-checks the file's identity between `:141` and `AcpClient.start` →
`sandbox.open` (`cli/acp.py:300`, `client.py:230`): in-place replacement is undetected (INV-01's residual; mechanism confirmed
here). Raw banner is kept out of this file's refusals on main (`:96-102, :109-118`), pinned by `tests/acp/test_opencode_probe.py`
(3 tests; realpath test at `:67`) and `tests/acp/test_opencode_adapter.py` (17 tests).

### 4.2 The thread-engine path (`thread/harness.py` + `harness_runner.py`)

`_vendor_bin(name)` (`harness.py:249-271`) = `shutil.which(name)` (`:264`) — **not realpath'd**; a relative `PATH` entry yields a
relative argv[0]. `HarnessRunner.prepare` (`harness_runner.py:88-97`) probes `argv[0]` via `verify_installed_version` **inside
the sandbox** and the same `argv` is returned in `PreparedHarness` and executed (`:130-143`). Comment at `opencode.py:73`
("The binary is PATH-resolved") is stale after the realpath change.

### 4.3 The #303 branch (`origin/fix/303-codex-acp-adapter:src/paa/acp/codex.py`, 161 lines)

`CODEX_ACP_PINNED_VERSION = None` (`:37`), `CODEX_ACP_PINNED_SHA256 = None` (`:41`) → `_require_pins` always raises
`CODEX_ACP_UNPINNED` (`:58-75`), so `resolve_codex_acp_command` fails closed today. Pattern: `shutil.which` (`:148`, not
realpath'd) → `_sha256_file` over the resolved launcher file in 64 KiB chunks (`:78-91`) → `hmac.compare_digest` (`:102`) →
`return (binary,)` (`:161`). No sandboxed probe in the function (docstring `:141-142` defers to `HarnessBinding.verify_installed_version`).
Row `CODEX_ACP` (branch `harness.py`, inserted before `_REGISTRY`): `verified=False`, `version_range=""`, cap T1,
`env_allowlist=("OPENAI_API_KEY","CODEX_HOME")`, does **not** set `third_party_acp_bridge`; `argv_factory=_codex_acp_argv`.
`[ASSUMED]` For an npm package the resolved `bin` is a launcher shim, so hashing it pins the shim, not the package contents
— INV-02's call, recorded here because the same trap awaits #311.

### 4.4 The #311 fields on main

Validators only (section 3), locked by `TestThirdPartyAcpBridgePinning` (`tests/thread/test_harness_rows.py:396-560`, 9 tests,
synthetic digests). `[RAN grep for third_party_acp_bridge|package_digest|approval_mode in src/ excluding harness.py and marketplace
-> only pipelines/rpc_contracts.py:384 (an unrelated pipeline contract)]` — **no launch-time code reads the row's
`package_digest`**: a row with a wrong-but-well-formed digest and `verified=True` launches. The issue's "same ADR-0060
verified-facts check" is, today, a boolean check (section 3.2).

### 4.5 Is there a shared helper? No — four reimplementations

| # | Site | resolve | version check | digest | probe sandbox | same path spawned |
|---|---|---|---|---|---|---|
| 1 | `acp/opencode.py:47-141` | which + realpath | row range, host | none | host subprocess | yes (string) |
| 2 | `harness.py:249-271` + `harness_runner.py:88-97` | which | row range, in-sandbox | none | `sandbox.run` | yes (string) |
| 3 | `acp/codex.py` (#303 branch) | which | pins `None` | sha256 of launcher | none | yes (string) |
| 4 | `evals/harnesses.py:484, :700` | which, `PAA_EVAL_HARNESS_BIN` override | evals adapter | none | n/a | n/a |

The #311 row fields are a fifth, unenforced vocabulary.

**Pattern an implementer should follow** (derived from the above, not invented): (1) resolve once to an absolute real path
(`opencode.py:56` is the only site that does); (2) take version and digest pins from the registry row, never from a module
constant beside it (rows 1–2 do; row 3 does not); (3) verify the digest with `hmac.compare_digest` against the **same** path
that is probed and returned (row 3's compare, applied at `harness_runner.py:88-97` where `argv[0]` is already in hand);
(4) for a bridge row, gate on `third_party_acp_bridge` inside `HarnessRunner.prepare` — the one seam both the thread engine
and the ACP adapter already pass through; (5) probe through `sandbox.run`/`verify_installed_version` rather than a new raw
`subprocess.run` — S603 is not in the ruff ignore list (`pyproject.toml` `[tool.ruff.lint] ignore = [S101, B008, UP042, ASYNC240]`)
and the run forbids new `# noqa` (the two live directives at `opencode.py:74, :120` are pre-existing); (6) never put raw
probe output in `details` (the `output_chars` shape, `opencode.py:98-118`) — `harness.py:638` is the one sibling site that
still does. A single shared helper would remove the duplication; the natural owner is `harness_runner.prepare`, which is in
the write-set of no current PR — adding one is a cross-issue decision for the orchestrator (COMMS `NEED`), not a drive-by.

## 5. D. Session/segment persistence and E. notification flow

### 5.1 What is persisted when a mediated ACP turn completes (on main)

| Door | Ledger rows | Record file | Where the agent `sessionId` goes |
|---|---|---|---|
| `AcpClient` (all doors) | per mediated call, on a **fresh** lineage `uuid.uuid4()` (`client.py:728-737`): `TOOL_CALL_PROPOSED` (`coder/journal.py:499`) → `TOOL_CALL_COMPLETED` (`:580`) / `TOOL_CALL_DENIED` (`:548`) / `TOOL_CALL_FAILED` (`:651`); discriminator `session:call_id:kind` with the agent id percent-encoded (`client.py:740-756`) | none | only inside the journal key, encoded |
| pipeline | `acp.exchange` PROPOSED/COMPLETED/FAILED (`pipelines/acp_client.py:231-282`) under `CallJournal` | none | **persisted verbatim** in the COMPLETED result (`:277`) and in `PipelineResult.metrics` (`:510`) — the one replayable store today |
| adapter | `InvocationResult` (`acp_adapter.py:342-369`) → orchestrator child rows (`_usage_payload` `orchestrator.py:3085-3104`) | none | discarded: `session_id` is a local (`:273`) |
| CLI | same as `AcpClient` | none | discarded; only "stop reason" is printed (`cli/acp.py:332-333`) |
| `paa thread run` | `THREAD_SEGMENT_STARTED` (`journal.py:141-195`) **before** spawn, `THREAD_SEGMENT_ENDED` (`:197-245`) | `Segment` (`record.py:88-163`) opened/closed via `ThreadRecord.open_segment`/`close_segment` (`:192-271`), saved atomically (`:319-336`) | n/a — no ACP session exists on this door (`engine.py:1005` runs `HarnessRunner.execute`) |

`THREAD_SEGMENT_STARTED` v1 keys: `thread_id, segment_id, harness, packet_sha256, workspace` + optional
`workspace_manifest, resume_acknowledged, approve_for_me` (`journal.py:177-190`). `THREAD_SEGMENT_ENDED`: `thread_id,
segment_id, harness, reason, exit_code, timed_out, duration_ms, record_run_dir` + optional `workspace_state` (`:228-240`).
`Segment` fields: `segment_id, harness, started_at, packet_sha256 (64), packet_path, owner_pid, workspace_state,
resume_acknowledged_workspace, approve_for_me, ended_at, ended_reason, exit_code, timed_out, duration_ms, record_run_dir`
(`record.py:102-158`), `ConfigDict(frozen=True, extra="forbid")` (`:100`).

### 5.2 Where the agent's `sessionId` could be stored replayably

1. `Segment` — an optional field must be **declared on the model** (`extra="forbid"`, `record.py:100`) and threaded through
   `close_segment`'s keyword and update dict (`:208-271`, dict `:253-262`). `THREAD_RECORD_SCHEMA = "paa-thread/1"` allows
   additive changes within `/1` (`:57-61`); `save_thread` dumps the whole model (`:329`), `load_thread` re-validates (`:387-388`).
2. `ThreadJournal.segment_started`/`segment_ended` — a conditional additive key. The rule is stated at `journal.py:159-176`
   ("a key that carries no information is omitted, not nulled — and the v1 goldens stay byte-identical") and the precedent is
   `approve_for_me` (`journal.py:189-190`; tests `tests/thread/test_journal.py:169-200`; goldens `:58-94`).
3. `InvocationResult` (`agents/invocation.py`) + the orchestrator child row — needed for the adapter door.
4. Pipeline — already there (`pipelines/acp_client.py:277`).

**Contract to respect when writing it:** the thread journal states "operator free text never enters a payload ... harness
names and segment ids are identifiers from closed vocabularies ..., not prose — they ride verbatim" (`journal.py:9-20`). An
agent-supplied `sessionId` is an opaque agent-controlled string, not a closed-vocabulary id. The client already refuses it the
journal key space (percent-encoding, `client.py:740-756`); the pipeline writes it verbatim (`:277`). For the thread journal
the house shape for opaque strings is `title_preview` — `<str len=N sha256=xxxxxxxx>` (`journal.py:70-78`) — or keep the raw
id in the thread record file (the "fast handle", `record.py:8-15`) and only a digest in the ledger. Implementers must choose
one and both #303 and #416 must choose the same.

**Do not add an `EventType` for it.** `_is_thread_only_lineage` (`src/paa/ledger/recovery.py:915-924`) is true only when
every non-neutral kind on the lineage is in `_THREAD_EVENT_TYPES` (`:542-551`); otherwise the boot sweep falls through the
`SKIPPED_THREAD_LINEAGE` arm (`:1605-1623`) and the lineage "remain[s] visible as a task (fail closed)"
(`:2136-2138`, exemption check `:2143-2150`). A new type would also need `core/types.py` (`THREAD_*` at `:599-603`),
`ledger/replay.py` (`:374-378`, `:555-558`) and `recovery.py`. Mediated tool rows already avoid this by minting per-call
lineages (`client.py:737`); keep it that way.

### 5.3 `resume='vendor-session'` — dead config

`SubagentManifest.resume: str` has no validator and no vocabulary constant (`manifest.py:111`). Values on main:
`"ledger-replay"` (four internal rows, `:354,368,382,396`) and `"vendor-session"` (three external rows, `:416,439,462`).
`[RAN grep -rn "\.resume\b" src/ -> for a SubagentManifest the only reader is orchestrator.py:2848 ("resume": manifest.resume),
a report dict]`; `"vendor-session"` otherwise appears only in a comment (`ledger/mandate.py:128`) and as boilerplate in 8 test
files. It is unrelated to `run.resume` (`pipelines/registry.py:328`) and the observe bundle's `resume="none"`
(`observe/bundle.py:388`). Nothing implements resume for an external row: `codex exec resume` and `claude -r` are named in the
harness row comments (`harness.py:722, :753-754`) but no argv factory emits them.

### 5.4 E. How `session/update` is consumed, and what happens to extensions

- `_dispatch` (`client.py:464-528`): agent→client **requests** (have `id`) → `_serve_agent_request` under the 32-task bound
  (`:485-506`, `_MAX_AGENT_REQUESTS = 32` at `:147`); **notifications**: only `method == "session/update"` is routed
  (`:507-528`) — `sink = self._update_sinks.get(str(params.get("sessionId") or ""))`, no sink → dropped silently (`:511-513`),
  past the bound → dropped and counted (`:514-525`). Any other agent→client notification (e.g. a standalone vendor method)
  falls off the end of the function: **ignored, not logged, not refused**. The whole `params` object is handed to the sink,
  so a `_meta` member inside a `session/update` **passes through uninterpreted**.
- Sinks: adapter `_text_collector` (`acp_adapter.py:576-605`) folds every params into a sha256 first (`_TranscriptAttestation`,
  `:525-554`, `canonical_json` `:557-573`), then keeps only `update.content.text` up to 4000 chars; CLI `_render_update`
  (`cli/acp.py:425-461`) prints `agent_message_chunk` text, `tool_call`/`tool_call_update` as titled rows, anything else dim;
  pipeline appends **every** update to an in-memory list (`pipelines/acp_client.py:224-229`) and hashes it at the end
  (`:265-267`).
- **Tool calls are not journalled as tool calls.** Only `session/request_permission` and `fs/read_text_file` reach the ledger
  (`client.py:554-557`); streamed `tool_call` updates are rendered/hashed, never journalled — "What is deliberately NOT
  journalled here: the agent's streamed transcript" (`client.py:33-37`).
- `_meta` on agent→client **requests** is ignored (only typed fields are read, `:598-608`, `:678-682`).
- Unknown agent→client **requests** (`fs/write_text_file`, `terminal/*`, `_codex/...`, `session/set_mode`) are **refused**
  with `-32601` and the message "this ACP client does not implement {method!r} (v1: session/request_permission,
  fs/read_text_file)" (`client.py:558-564`); pinned by `tests/acp/test_client_mediation.py:595` through the fake's `unknown`
  scenario, which sends `session/load` agent→client (`fake_agent.py:200-204`).
- `_codex/rawEvent` / `_codex/accountUsage`: zero occurrences in src `[RAN grep -> none]`. Fate by shape: inside a
  `session/update` `_meta` → reaches the sink; standalone notification → dropped; request → `-32601`.
- **Usage/budget.** `InvocationUsage` (`agents/invocation.py:100-160`): `prompt_tokens, completion_tokens, total_tokens`,
  `provenance ∈ {"reported","estimated","unavailable"}` (`:131`); `unavailable` forbids counts (`:154-160`). The ACP adapter
  always attests `unavailable` (`acp_adapter.py:365`). The settle reads it in `_attested_usage_steps`
  (`orchestrator.py:3107+`; `unavailable → None` at `:3180` → unknown-usage charge of the reservation). The one seam where
  every update is observable in the adapter is `_text_collector.sink`/`observe` (`acp_adapter.py:546-549, :590-603`) — the
  place an `accountUsage` parser would read counts and flip `provenance` to `"reported"`.

## 6. F. Test harness map

### 6.1 `tests/acp/fake_agent.py` (301 lines, stdlib only, imports nothing from paa)

- Scenarios: `stream, slow, permission, fs, badversion, unknown` (`:271`). Flags `--workspace` (required), `--tool-name`
  (default `bash`), `--unnamed-tool`, `--tool-command` (`:273-280`).
- **One fixed session id** `"fake-agent-session"` for every `session/new` (`:55`, `:158-160`); no notion of several sessions.
- `initialize` → `{"protocolVersion": 1|2, "agentCapabilities": {}}` (`:154-157`) — never advertises `loadSession`, any fs
  capability, or extensions.
- **No `session/load`** on main: an incoming `session/load` falls to `self.error(request_id, -32601, ...)` (`:168`). (The #416
  branch inserts a `session/load` arm between `session/new` and `session/prompt` at `:161-173` there.)
- Permission ask always offers exactly `allow_once` + `reject_once`, `toolCallId="call-1"`, `rawInput={"command": ...}`
  (`:222-238`). No `allow_always`/`reject_always`, no kind-less options.
- `fs` scenario reads `<ws>/notes.txt` and `<ws>/.git/config` (`:240-254`). Cooperative cancel via a reader thread and
  `poll_cancel` (`:60-68`, `:117-142`).
- Cannot: serve `session/load`, emit `tool_call` updates, `tool_call_update`, `_meta`, usage, writeTextFile/terminal
  requests, multiple sessions, or per-session state.
- Spawner: the helper in `tests/acp/test_client_mediation.py:117-134` (`sys.executable, HERE/"fake_agent.py", --scenario,
  --workspace, --tool-command, --tool-name|--unnamed-tool`) over `SubprocessSandbox` (`:132-133`). `[RAN grep -rln fake_agent
  tests/ -> tests/acp/test_client_mediation.py only]` on main; the #416 branch adds `test_client_session_load.py` as a second.

### 6.2 `tests/acp/conftest.py` (294 lines)

`acp` fixture (`:104-137`) → `AcpHarness` (`:58-101`: `server, service, ledger, db, workspace`; `call`, `initialize`,
`new_session`, `events`, `kinds`) — the **in-process server** harness, wired like `ChatService.from_runtime` with explicit
settings; `spawn_serve` (`:231-280`) → `ServeChild` (`:145-225`) spawns `serve_child.py` over real pipes and kills every child
in teardown; `read_child_ledger` (`:283-294`); `PROTOCOL_VERSION = 1` (`:50`), `HERE` (`:48`). `db`/`ledger` come from
`tests/conftest.py`. `serve_child.py` (144 lines): the real `ACPServer` with the CLI's `_stdin_reader`/`_StdoutSink`
(`:96`), models `echo|slow` (`:78-83`, `:105-111`).

### 6.3 `tests/thread/conftest.py` (137 lines)

`make_thread` (`:42-72`, deliberately unsaved), `FakeMemorySource` (`:75-87`), fixtures `workspace` (`:90-95`), `git_repo`
(`:98-114`), `policy` (`:117-120`), `sandbox` = `SubprocessSandbox()` (`:123-126`), `gatherer` (`:129-131`), `engine`
(`:134-137`, a real `ThreadEngine` over the real ledger + `paa_home`).

### 6.4 Live-test convention

`PAA_ACP_LIVE` is a #304-branch invention: an opt-in `skipif` (`PAA_ACP_LIVE=1` and `opencode` on PATH) in
`test_opencode_permission_ask_live.py:36-39` there, no marker. The older convention for vendor-binary tests is the
`requires_claude`/`requires_opencode` markers (`pyproject.toml:140-141`) with `PAA_EVAL_HARNESS_BIN` and
`PAA_EVAL_OPENCODE_CREDENTIALS` (`tests/evals/test_claude_code_integration.py:31-38`); `tests/thread/test_harness_rows.py:97-127`
also skip when the vendor binary is absent (the 3 skips in the baseline). `--strict-markers` is on (`pyproject.toml:130`).

### 6.5 Scoped commands and what they pin

| File | tests | command | pins |
|---|---|---|---|
| `tests/acp/test_client_mediation.py` | 35 | `pytest tests/acp/test_client_mediation.py -q -p no:cacheprovider` | handshake, permission/fs mediation, option selection, minted journal ids, malformed replies, version refusal, cancel, single-turn guard, ledger attests selected option |
| `tests/acp/test_client_bounds.py` | 4 | same | line cap (#278), flood bound, update drop |
| `tests/acp/test_extensions_transport.py` | 1 | same | server front + skill extension surface (C8.4) |
| `tests/acp/test_fs.py` | 36 | same | jail/protect/cap/paging/swap |
| `tests/acp/test_opencode_adapter.py`, `test_opencode_probe.py` | 17, 3 | same | resolver refusals, banner-free details, realpath pin |
| `tests/acp/test_protocol.py` | 17 | same | framing reuse, vocabulary, prompt parsing |
| `tests/acp/test_server_dispatch.py` | 44 | same | server router totality, cancel races, session bounds |
| `tests/acp/test_server_stdio.py` | 4 | same | streaming + cancel over real pipes |
| `tests/cli/test_acp_render.py` | 5 | `pytest tests/cli/test_acp_render.py -q -p no:cacheprovider` | `_render_update` escaping (new update kinds must stay green here) |
| `tests/agents/test_acp_adapter.py` | — | `pytest tests/agents/test_acp_adapter.py -q -p no:cacheprovider` | adapter lifecycle via `_FakeAcpClient` (`:55-130`, implements `AcpClientLike` structurally) and `_StallingCancelClient` (`:502`) |
| `tests/thread/test_harness.py` | — | `pytest tests/thread/test_harness.py tests/thread/test_harness_rows.py tests/thread/test_harness_version_probe.py tests/thread/test_harness_runner.py -q -p no:cacheprovider` | **exact** `known_harnesses()` tuple (`test_harness.py:60-68`), row facts, bridge validators, gate, probe refusals, runner |
| `tests/thread/test_journal.py`, `test_record.py`, `test_engine.py` | 20 | `pytest tests/thread -q -p no:cacheprovider` | v1 goldens (`:58-94`), additive-key rule (`:169-200`), record invariants, lifecycle |
| `tests/conventions` | — | `pytest tests/conventions -q -p no:cacheprovider` | docs `path:line` lock, import/`TYPE_CHECKING` lock, ADR index |

### 6.6 Fakes/spies implementers must extend, and who else depends on them

- `tests/acp/fake_agent.py` — needed by #416 (a real `session/load` with a second id + `loadSession: True`), #304 (a
  `fs/write_text_file`/terminal scenario; a `tool_call` update), #303 (a `_meta`/`accountUsage` update). Dependent: only
  `test_client_mediation.py` today; the #416 branch already edits `Agent.handle` (same method others must touch) →
  **parallel edits to `fake_agent.py` collide at `handle()`/`run_turn()`**; one owner, or new scenarios in separate branches
  rebased in order.
- `AcpClientLike` protocol (`acp_adapter.py:130-165`) — growing it (e.g. `load_session`) breaks `_FakeAcpClient` under
  `mypy --strict` (`tests/agents/test_acp_adapter.py:55-130`).
- `tests/thread/test_harness.py:60-68` and `test_harness_rows.py` (`_REAL_ROWS :48`, `test_the_registry_holds_three_real_rows...`
  `:61`, `test_every_shipped_row_passes_the_gate` `:302`) — every new registry row (#303, #311) rewrites the same lines.
- `_meta`'s outbound marker is pinned by `test_client_mediation.py:336-386`.

## 7. G. Cross-issue write-set matrix

### 7.1 Likely files per issue (FULL scope; existing-PR files are `[VERIFIED]` from `git diff --stat`, additions for the
unbuilt part are `[ASSUMED]` from the issue text)

| Issue | Existing PR touches | Full scope likely also touches |
|---|---|---|
| #290 (no branch) | — | `src/paa/acp/opencode.py`; `tests/acp/test_opencode_probe.py`, `test_opencode_adapter.py`; `docs/interfaces/opencode-support.md` if `opencode.py:23` shifts; `[ASSUMED]` `harness.py:638` + `tests/thread/test_harness_version_probe.py` (the sibling raw-banner site INV-01 found) |
| #303 (`40deda1f`, 0 behind) | `src/paa/acp/codex.py` (new), `src/paa/thread/harness.py` (+42: `CODEX_ACP` row, `_REGISTRY`), `tests/acp/test_codex_adapter.py` (new), `tests/thread/test_harness.py` (+1), `test_harness_rows.py` (+18/-3), `README.md` | `[ASSUMED]` `src/paa/agents/manifest.py` (no manifest binds `codex-acp` today), `agents/acp_adapter.py` (usage/`_codex` parsing), `thread/record.py`, `journal.py`, `engine.py` (session ids on the segment), `tests/agents/test_acp_adapter.py`, `CHANGELOG.md` |
| #304 (`f12ce287`, 0 behind) | `src/paa/agents/manifest.py` (+16), `src/paa/thread/harness.py` (+16: bypass text in the three vendor rows), `tests/acp/test_client_mediation.py` (+133), `test_opencode_permission_ask_live.py` (new), `tests/thread/test_harness_rows.py` (+36), `README.md` | `[ASSUMED]` `CHANGELOG.md`; `src/paa/acp/client.py` only if the fix advertises `fs.writeTextFile`/terminal rather than documenting the residual; `fake_agent.py` for a write scenario |
| #311 (no branch) | — | `[ASSUMED]` `src/paa/thread/harness.py` (bridge row + `_REGISTRY`), a new `src/paa/acp/<bridge>.py` resolver, `harness_runner.py` (launch-time digest hook), `tests/thread/test_harness.py`, `test_harness_rows.py`, new `tests/acp/test_<bridge>.py`, `CHANGELOG.md` |
| #416 (`2671e311`, 456 behind) | `src/paa/acp/client.py` (+59), `protocol.py` (+2), `agents/acp_adapter.py` (+7 docstring), `cli/acp.py` (+30), `pipelines/acp_client.py` (+50), `docs/adr/0053-acp-v1-minimal.md` (+18), `tests/acp/fake_agent.py` (+14), `test_client_session_load.py` (new), `tests/cli/test_acp_client_door.py` (new), `tests/pipelines/test_acp_client_resume.py` (new), `docs/Audit/agent-17-cli-api-acp.md`, `agent-27-challenger.md` (line renumbers), `CHANGELOG.md`, `README.md` | `[ASSUMED]` `thread/record.py`, `journal.py`, `engine.py` (+ `harness.py` for an ACP launch mode) — the issue's "persist in the thread record/segment" that the PR's own ADR amendment defers ("until a thread segment carries the agent's id to resume") |

### 7.2 Collisions (two or more issues)

| File | Issues | Nature | Resolution rule |
|---|---|---|---|
| `README.md` STATUS line (`:329`) | all five | generated counts; #303×#304, #303×#416, #304×#416 and #416×main all conflict here `[RAN merge-tree]` | second merger re-runs `scripts/status.py --write` and re-runs `--check`; never hand-merge the numbers |
| `CHANGELOG.md` (`## Unreleased`) | all five | adjacent bullets under the same headings; no `#290/#303/#304/#311/#416` tag exists yet `[RAN grep -> none]` | append in merge order, one bullet per issue |
| `src/paa/thread/harness.py` | #303, #304, #311 (#416?) | #304 edits inside the three vendor rows (`:741-841` region); #303 and #311 insert new rows before `_REGISTRY` (`:865`) and add dict entries — the same insertion point | land the row-adding PRs one at a time; each rebases onto the previous row |
| `tests/thread/test_harness.py:60-68` | #303, #311 | exact sorted tuple | second PR rewrites the tuple |
| `tests/thread/test_harness_rows.py` | #303, #304, #311 | #303 adds `_UNVERIFIED_ROWS` and special-cases `test_every_shipped_row_passes_the_gate`; #304 adds a parametrized test in `TestTheRealRowsExist`; #311 adds a real row to the same set | textual merge is clean between #303 and #304 `[RAN merge-tree -> only README]`, but each must re-check the other's assertions (e.g. #311's row must carry the "fs.readTextFile ... posture:" wording #304's test looks for, or be added to its parametrize list) |
| `src/paa/acp/client.py` | #304 (if), #416 | #416 inserts `load_session` after `new_session` (`:324`) and rewrites the docstring (`:39-41`); any #304 capability change edits `initialize` (`:288-291`) and `_serve_agent_request` (`:554-564`) | #416 first; #304 rebases |
| `src/paa/agents/acp_adapter.py` | #303, #416 | #416 edits the module docstring (`:43-44`); #303 edits `invoke`/`_text_collector`/`InvocationResult` | docstring hunk vs code hunks — clean, but #303 must re-read the deferral text #416 rewrote |
| `src/paa/agents/manifest.py` | #303, #304 | #304 edits the three external rows' bypass sets (`:421-477`); #303 adds a `codex-acp` manifest and may re-word `_CODEX` | mirror whatever #304's test requires |
| `tests/acp/fake_agent.py` | #416 now; #303/#304 if they add scenarios | all edit `Agent.handle`/`run_turn` (`:146-205`) and the `choices` tuple (`:271`) | single owner per wave, or sequential rebase |
| `src/paa/acp/opencode.py` | #290 only | none expected | — |
| `docs/adr/0053-acp-v1-minimal.md` | #416 (amendment) | none unless #304/#303 also amend §1 | one ADR owner per section |
| `docs/Audit/agent-17-cli-api-acp.md`, `agent-27-challenger.md` | #416 vs main | conflict `[RAN merge-tree]` | resolve on a branch rebuilt from current main; re-read each renumbered citation (AGENTS.md "re-numbered" ≠ "read") |

### 7.3 Recommended merge order and why — **#290 → #304 → #311 → #416 → #303**

1. **#290 first.** Smallest; no registry row (so no `test_harness.py` collision); it finishes the one pin helper (`opencode.py`)
   that the two new bindings must mirror, so they copy the corrected pattern instead of the pre-fix one.
2. **#304 second.** Based on current main, clean against it; after #290 only `README.md` needs regenerating. It fixes the
   wording and the test that every later ACP row (#311's bridge, #303's `codex-acp`) must satisfy for "approval posture",
   so the row-adding PRs write their rows once, against the final expectation.
3. **#311 third.** Adds one registry row and should introduce the "resolve → digest → probe → spawn same path" behaviour for
   bridge rows at `HarnessRunner.prepare`. Landing it before #303 lets `codex.py` reuse that seam instead of being a fourth
   reimplementation. Collides with #303 only on the registry tuples, which #303 then rebases.
4. **#416 fourth.** Defines the agent-session contract (`load_session`, the `Segment` field, the additive journal key)
   that #303's "store the ACP sessionId and nativeSessionId on the segment" needs; it rewrites the `client.py` docstring and
   `fake_agent.handle` that #303 must build on. Its branch must be rebuilt on current main first (456 behind).
5. **#303 last.** It depends on #311's bridge-pin seam and #416's segment fields, and its extension parsing lives in the
   adapter's update sink that #416's client feeds. Its `CODEX_ACP` row currently carries `verified=False` and `version_range=""`,
   so it must be re-verified against a real release before it can be anything but a fail-closed placeholder.

Hard constraints, whichever order the orchestrator picks: #290 before #311 and #303; #304 before any new ACP row; #416 before
#303 (segment contract); #311 before #303 (pin seam). **This differs from mission assumption A-003** (`#307 → #290 → #311 → #303
→ #304 → #416`), which puts #303 before #416: on that order #303 would have to invent the segment field first and #416 would
then re-shape it. If A-003 is kept, #303 and #416 should be made one writer's sequence (#416's segment design as a `NEED` to
COMMS before #303 starts).

## 8. H. Invariants and contracts to preserve

1. **Ledger before side effect.** `THREAD_SEGMENT_STARTED` is journalled before spawn (`engine.py:980-988` vs `:1005`);
   `call_proposed` before the child (`pipelines/acp_client.py:238` vs `:240`); `journal.before` before the decision
   (`client.py:636-638`). Every new persisted fact follows the same order.
2. **Append only through `LedgerStore.append`** (`journal.py:98-110`); never outside it (AGENTS.md "the one invariant").
3. **`EventType` additions** touch `core/types.py` (+`TERMINAL_EVENTS` if terminal), `ledger/replay.py` (`_PHASE_MAP`/match or
   `_NO_PHASE_CHANGE`), the emitter, `ledger/recovery.py` — and for a thread-lineage event `_THREAD_EVENT_TYPES`
   (`recovery.py:542-551`), else the lineage is treated as task work (section 5.2). Prefer an additive key on an existing
   `THREAD_SEGMENT_*` payload (the `approve_for_me` rule); `v: 1` goldens in `tests/thread/test_journal.py:58-94` must stay
   byte-identical when the key is absent.
4. **Schema parity:** `storage/relational/schema_sqlite.sql` and `schema_postgres.sql` must stay column-identical
   (`tests/storage/test_schema_parity.py`). None of the five issues needs a column on the current design (the thread record is
   a JSON file under `PAA_HOME/threads`, `record.py:299-316`) — do not add one.
5. **Canonical hashing:** `ledger/events.py::canonical_json` (sorted keys, no whitespace) is the payload-hash vocabulary;
   the transcript attestation and `_outcome_sha256` use it (`acp_adapter.py:557-573`, `client.py:819-821`). Any change to
   serialization breaks the chain. The COMPLETED row's hash must attest bytes the agent actually received
   (`client.py:643-646`).
6. **Enums:** `class X(str, enum.Enum)`, pass `.value` (`ThreadStatus` `record.py:71-80`, `AdapterKind`
   `invocation.py:30-41`, `PermissionOutcome/Mode` `coder/permissions.py:40-62`). `UP042` is ignored on purpose.
7. **Ids are UUID `NewType`s**; the thread id is the ledger correlation id (`record.py:168-171`, `:289-291`); agent-supplied
   ids are opaque strings and are percent-encoded before they reach a journal key (`client.py:740-756`).
8. **Journal lineage for mediated calls is minted per call** (`client.py:737`), never the thread's or chat session's.
9. **Free text never enters a thread payload**; workspace redacted (`journal.py:9-20`, `:70-78`).
10. **Docs `path:line` lock** (`tests/conventions/test_docs_references.py`: every markdown under `docs/` + `README.md` +
    `AGENTS.md`, excluding `docs/agent-ops/` and `docs/plans/`, checks file-exists/line-exists/non-blank; `PINNED_ANCHORS`
    `:131+` pins some to content — none cites a seam file). Citations into seam files that a line shift can strand:
    `src/paa/acp/client.py:377-389` (`docs/Audit/agent-17-cli-api-acp.md:87`, `agent-27-challenger.md:54`),
    `src/paa/cli/acp.py:198-219` (same two + `FINDINGS_REGISTER.md:34`), `src/paa/acp/opencode.py:23` and
    `src/paa/thread/harness.py:718,725` (`docs/interfaces/opencode-support.md:13,16,19`), `src/paa/acp/server.py:275`
    (`docs/Audit/remediation/phase-p1-high-workstreams.md:184,192`). Re-read every citation into a file you shifted lines in.
11. **ADR index lock** (`tests/conventions/test_adr_index.py`): a new ADR needs a row; #416 amends ADR-0053 in place.
    ADR-0053's own move-back rule ("the scope widens method by method, each new method carries its own tests and its own
    honesty", `docs/adr/0053-acp-v1-minimal.md:167-171`) is the authority for adding `session/load` to the client.
12. **`if TYPE_CHECKING:` blocks are classified** (`tests/conventions/test_import_conventions.py`): `paa.agents.acp_adapter` class E
    (`:165`, note `:246-250` names its imports), `paa.cli.acp` class C (`:175`). A new block or a changed import list must be
    classified/annotated in the same commit.
13. **Gate:** ruff 0, mypy `--strict` 0, no new `# noqa`/`cast`/`type: ignore`; S603 not ignored (section 4.5);
    `filterwarnings = ["error::DeprecationWarning:paa.*"]`; `--strict-markers`.
14. **`HarnessBinding` is frozen**: new facts are new optional fields with a validator in `__post_init__`, and a row that
    cannot prove its tier keeps `evidence_tier_cap="T1"` and says why (ADR-0060 §5: the gate for a tier is an integration test).
15. **Version probes never leak raw output into `details`** (`opencode.py:96-118`; the one hold-out is `harness.py:638`).

## 9. Baseline results (main @ 8eeaf897, dev-shape `.venv`, `PYTHONDONTWRITEBYTECODE=1`)

- `[RAN .venv/bin/python -m pytest tests/acp tests/thread -q -p no:cacheprovider -> exit 0]` (the brief's exact command;
  `pyproject.toml:130` already sets `-q`, so this prints dots only).
- `[RAN .venv/bin/python -m pytest tests/acp tests/thread -p no:cacheprovider -rs -> 473 passed, 3 skipped in 57.72s, exit 0]`.
  Skips: `tests/thread/test_harness_rows.py:97,109,123` — "needs the installed claude/codex/opencode binary" (none on PATH here).
- `[RAN .venv/bin/python -m ruff check <seam files> --no-cache -> All checks passed!]`.
- `[RAN git status --porcelain | wc -l -> 0]` after every run. NOT run: mypy, `tests/conventions`, `scripts/status.py --check`,
  any PR-branch test.

## 10. External facts needed

- **#311:** the exact npm/PyPI/crate version and the registry-published integrity digest of the chosen Claude Code ACP bridge
  (e.g. `npm view <pkg>@<ver> dist.integrity` → `sha512-...`, or `dist.shasum` → `sha1`, which the row's `_PACKAGE_DIGEST_RE`
  does NOT accept — only `sha256:`/`sha512:` hex; the base64 `dist.integrity` must be decoded to hex). The row must then be
  probed against an installed build (ADR-0060 §5) before `verified=True`. Not attempted here (brief: no network).
- **#303:** version + digest of a real `@agentclientprotocol/codex-acp` (or `acp-go-codex`) release; the field names of
  `_meta.codex.nativeSessionId`, `_codex/rawEvent`, `_codex/accountUsage` must be read from that release's source, not from
  the issue text. Not attempted.
- **#304:** the live fact "a write arrives as a permission ask" per agent, per pinned version — the #304 branch's live test
  is the instrument; it has not been run on main (`PAA_ACP_LIVE` unset, no binary).

## 11. Glossary

- **row** — one registry entry: `HarnessBinding` (`harness.py:346`) or `SubagentManifest` (`manifest.py:76`).
- **binding** — a `HarnessBinding`: what the thread control plane knows about one harness (argv, env names, version range, cap, bypasses, verification marker).
- **registry** — the module-level dicts `_REGISTRY` (`harness.py:868`) and the `SubagentRegistry` (`manifest.py:198`); "grow by one row".
- **binding_id** — the manifest's pointer to a `HarnessBinding.name` (`manifest.py:116`); mandatory for external rows.
- **resolver** — the function that turns a row into an argv, verifying pins on the way (`resolve_opencode_acp_command`, `resolve_codex_acp_command`, `command_for`).
- **pin** — the verified version (`version_range`) and, for bridges, `package_digest` a row commits to.
- **approval posture / mode** — how an agent decides to ask before acting (`approval_mode` on bridge rows; a sentence in `known_bypass_paths` elsewhere).
- **stint / segment** — one harness run on a thread: a `Segment` record (`record.py:88`), opened STARTED and closed ENDED.
- **turn** — one `session/prompt` and its `stopReason` (`client.py:325`); "one turn per session at a time".
- **session** — the agent's `sessionId` from `session/new`/`session/load` (`client.py:308`); opaque, agent-minted.
- **tier** — T1 observed / T2 mediated / T3 contained (ADR-0060 §1); `evidence_tier_cap` is what a binding can prove, `evidence_tier` what a manifest claims.
- **mediation boundary** — permission asks + jailed reads, journalled (`client.py:581-726`); T2 is claimed only when it is wired and answered.
- **manifest** — a `SubagentManifest`: a registry row saying what a subagent may do and how honestly PAA sees it (`manifest.py:3-8`).
- **adapter** — the object that executes one `InvocationContext`: `AcpSubagentAdapter` (`acp_adapter.py:196`), `CommandSubagentAdapter`, the internal adapter.
- **handoff packet** — `HandoffPacket` assembled before every stint and hashed onto the STARTED row (`handoff.py:164`, `engine.py:966-977`).
- **resume** — the manifest's declarative label (`ledger-replay` / `vendor-session`), read by nothing; distinct from pipeline `run.resume`.

## 12. Risks (ranked), unknowns, out-of-scope observations, scratch files

**Risks.** (1) #303 and #416 each need "agent session on the segment" and will invent two different fields/keys unless one lands
first and the other adopts it (section 7.3). (2) An implementer who journals a new `EventType` under the thread lineage makes
every thread lineage look like task work to the boot sweep. (3) Parallel edits to `fake_agent.py` `handle()` and to the
registry tuple tests collide in every wave. (4) The #416 branch is stale (456 behind) and renumbers audit citations that main
has since renumbered. (5) `package_digest` is verified nowhere; a row can carry a well-formed wrong digest.

**Unknowns / not verified:** what each unbuilt issue will actually touch (`[ASSUMED]` from issue text); whether npm launcher
hashing is meaningful (not run); mypy, conventions suite and `status.py --check` not run; the 3 vendor-binary tests skipped;
the subprocess backend's advisory containment was read from its own docstring only.

**Out-of-scope findings (not audited; for COMMS/FINDING by the owners).**
- F-1 ADR-0060 §2 says "the thread journal records the per-segment tier"; `ThreadJournal` records no tier (`journal.py:141-245`,
  `[RAN grep evidence_tier src/paa/thread/ -> harness.py only]`).
- F-2 `resume='vendor-session'` is dead config (section 5.3); `SubagentManifest.resume` has no vocabulary.
- F-3 `SubagentRegistry._check_binding` does not require a verified binding (`manifest.py:245`).
- F-4 `harness.py:638` still puts `actual=output[:160]` in refusal details; `opencode.py:73` comment is stale after the realpath change.
- F-5 `pipelines/acp_client.py:224-229` collects every update in an unbounded in-memory list (the client's own #278 bound does not cover it);
  `:277` writes the raw agent `sessionId` into the call result.
- F-6 `pipelines/acp_client.py:513` asserts `evidence_tier: "T2"` unconditionally, independent of `_achieved_tier`.
- F-7 ACP adapter children always run `allow_network=False` but the subprocess backend does not enforce it
  (`acp_adapter.py:283-290`, `sandbox/subprocess_backend.py:893-896`) — consistent with the "network egress" bypass sentence, worth stating on the row.
- F-8 `AGENTS.md:39-48` says no `# noqa` exists; `src/` carries 87 (`[RAN grep -rn "# noqa" src/ | wc -l -> 87]`), two of them in `acp/opencode.py:74,120`.
- F-9 The COMMS line I appended at START has its timestamp wrapped in extra parentheses (format slip; file is append-only, left as is).

**Scratch files (all under `/tmp/inv-map/`):** `conflicts.py` (the merge-tree conflict lister), `baseline-acp-thread.txt`,
`baseline-acp-thread-summary.txt`, `baseline-acp-thread-summary2.txt`.
