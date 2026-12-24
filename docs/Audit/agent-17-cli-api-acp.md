# Agent 17 — CLI, FastAPI, ACP, docssite & Daemon UX

Audit date: 2026-12-03. Checkout: /tmp/paa-full-audit/repo (read-only). Audit ID W4-17.

## Scope assigned

- `src/paa/cli/` (all 15 files), `src/paa/api/` (3 files), `src/paa/acp/` (5 files), `src/paa/docssite/` (6 files), `src/paa/daemon.py`
- `tests/cli/`, `tests/api/`, `tests/acp/`, `tests/daemon/`, `tests/docssite/`
- Cross-cutting docs the surfaces claim to implement: README quick-start, `docs/adr/0053-acp-v1-minimal.md`, `docs/interfaces/api-reference.md`, `docs/operations/configuration-and-environment.md`, `.env.example`, `pyproject.toml`
- Engine modules behind the commands (runtime, orchestrator, ledger, chat loop, models) were traced at call sites only, per skill.

## Files actually reviewed (exact list, with LOC)

Read line-by-line in full (30 source files, 10,596 LOC):

| File | LOC |
|---|---|
| src/paa/cli/main.py | 1,395 |
| src/paa/cli/pipeline.py | 915 |
| src/paa/cli/init_wizard.py | 491 |
| src/paa/cli/attest.py | 501 |
| src/paa/cli/thread.py | 458 |
| src/paa/cli/coder.py | 441 |
| src/paa/cli/chat.py | 316 |
| src/paa/cli/record.py | 307 |
| src/paa/cli/skills.py | 282 |
| src/paa/cli/eval.py | 238 |
| src/paa/cli/improve.py | 247 |
| src/paa/cli/observe.py | 217 |
| src/paa/cli/acp.py | 242 |
| src/paa/cli/mcp.py | 148 |
| src/paa/cli/__init__.py | 7 |
| src/paa/api/app.py | 403 |
| src/paa/api/schemas.py | 168 |
| src/paa/api/__init__.py | 12 |
| src/paa/acp/server.py | 490 |
| src/paa/acp/client.py | 666 |
| src/paa/acp/protocol.py | 275 |
| src/paa/acp/fs.py | 145 |
| src/paa/acp/__init__.py | 20 |
| src/paa/docssite/render.py | 490 |
| src/paa/docssite/links.py | 736 |
| src/paa/docssite/layout.py | 206 |
| src/paa/docssite/render_gate.py | 194 |
| src/paa/docssite/__main__.py | 70 |
| src/paa/docssite/__init__.py | 33 |
| src/paa/daemon.py | 483 |

Supporting files read (targeted): `src/paa/config.py` (lines 804–1030: api_host/loopback validator, dotenv_value, get_settings), `src/paa/models/__init__.py` (full), `src/paa/models/registry.py` (75–195, 294–443), `src/paa/models/anthropic_provider.py` (60–139), `src/paa/models/gemini_provider.py` (74–150, key reads), `src/paa/runtime.py` (267–396 submit/run, 575–615 boot_recovery/build), `src/paa/agents/orchestrator.py` (160–205 TaskOutcome), `src/paa/recorder/record.py` (115–160, 575–600 verify_record), `src/paa/recorder/core.py` (child_env flow, 134/249–250), `src/paa/mcp/protocol.py` (McpError hierarchy), `src/paa/sandbox/subprocess_backend.py` (start_new_session sites), `src/paa/ledger/store.py` (events_since, 362–374), `src/paa/thread/record.py` (types), `README.md` (quick-start), `docs/adr/0053-acp-v1-minimal.md` (full), `docs/interfaces/api-reference.md` (auth/versioning sections), `docs/operations/configuration-and-environment.md` (key-resolution sections), `.env.example`, `pyproject.toml`.

## Execution paths traced

1. **README quick-start walk**: `uv pip install -e ".[dev]"` (dev extra includes api/tui/attest — chat/serve/verify all work; `paa` script entry pyproject.toml:104) → `paa init` (writes 6 keys; scaffold offer printed not run) → `paa doctor` (all rows traced) → `paa submit` → `paa ledger <id>` → `paa recover` → `paa serve`. Friction points recorded as F-17-01, F-17-03, F-17-11.
2. **`paa serve`**: `_settings_or_refuse` (src/paa/cli/main.py:965-984) → `_resolve_bind_host` loopback double-door (src/paa/cli/main.py:965-1004) → runtime build → `Daemon.start` (boot recovery then 5 supervised loops) → uvicorn config/serve → `finally: daemon.stop(); rt.close()`; KeyboardInterrupt → "shutting down". No pid/lock anywhere (F-17-05).
3. **Daemon loops**: dispatch claim/ack/nack (daemon.py:150-171), ingestion + embedding drain (173–191), maintenance preview-then-delete discipline (351–483), reflection lock-serialized after prune (212–264), allocation gated default-off (266–311).
4. **`paa init`**: settings refusal → runtime built *before* any write → checklist in roadmap order → per-entry env-vs-.env precedence → append/replace writers (`_format_value` quoting, header, blank-line rule) → OSError caught → scaffold offer. Exit contract 0/1/2.
5. **`paa doctor`**: live substrate rows (type names of rt.db/vector/graph/queue/router), sandbox `diagnose()`-before-isolation ordering, mandate basis counts via `events_since(limit=100_000)`, chat-model registry lookup (env-or-dotenv key check — F-17-01), mcp token env, Textual presence probe with markup escape.
6. **Task surface**: submit (mandate explicit, PaaError→1, run outcome printed, **no exit on failed outcome** — F-17-04), run/status/ledger (hex-spelling coercion via `correlation_id_uuid`), rollback (0/1/2 contract, RollbackRefused→2), gate, recover (boot sweep, no prompt).
7. **Memory/observe/record/thread/eval/improve/skills/attest/agent/pipeline CLI**: each command's flag surface, error paths and exit codes traced; `--env` reserved-key refusal in observe only (F-17-07); record verify total-over-input; thread PaaError→2; pipeline's seven one-shot runners + overlay honour-table + trace fallback; attest build/pr/verify incl. hostile-input flattening.
8. **ACP server**: `serve()` read loop → `handle_message` routing (parse error −32700; non-object/pre-handshake −32600; session/new cwd validation + mcpServers shape check; prompt as task; fs read via jailed reader; unknown → −32601) → cancel notification mid-turn → EOF `_shutdown` (cancel, quiesce, end sessions `acp-eof`). Broken-pipe paths noted (F-17-13).
9. **ACP client + CLI**: spawn in sandbox (`start_new_session`), futures table, read loop with fail-pending, permission mediation fail-closed (`_select_permission_option`), fs read journaling, version-pin refusal; CLI `acp.py:185-206` **lacks try/finally around `acp.close()`** (F-17-02).
10. **API**: `create_app` routes (health incl. panel fields, tasks submit/status/gate/correction, ledger, signals dedup, memory facts/search/signals/drain), `_admit` backpressure (essential never True — F-17-14), `_signal_repo` factory, `_parse_uuid` 400, error envelopes (`{"detail": str}` vs FastAPI 422 arrays).
11. **docssite**: corpus → per-doc InlineLinker (citation queue semantics, embedded/inside-link/unresolved/declined/graph-gap classes) → retarget (corpus→site page, dir→tree, other→blob) → heading_ids → index/matrix generation → `run_gates` four checks → `__main__` doors.
12. **Adversarial traces from the skill**: submit-while-daemon-runs (two runtimes on one SQLite file — unresolved concern), invalid-UTF-8 at the API (rejected at the JSON body layer; no crash found), ACP client vanishes mid-task (server EOF path clean; mid-stream broken pipe = F-17-13; client-front timeout = F-17-02).

## Findings

### [F-17-01] API keys placed only in `.env` are ignored by the Anthropic/Gemini providers while doctor, docs and registry promise the `.env` workflow
- Severity: High
- Confidence: confirmed
- Category: correctness / docs
- Component: cli (doctor) + models wiring (cross-ref wave-1 agent-13 F-13-03 — verified and extended at the CLI surface)
- Location: src/paa/cli/main.py:661-679 (doctor key check `os.environ.get(name) or dotenv_value(name)`); src/paa/models/anthropic_provider.py:130-141 (`has_credentials`/`_api_key` read `os.environ` only); src/paa/models/gemini_provider.py:131-147 (same); src/paa/models/registry.py:105-119 (`resolved_api_key` env→dotenv) and :388 (dotenv honored **only** on the openai-kind build path); `.env.example:74` ships `ANTHROPIC_API_KEY=`; docs/operations/configuration-and-environment.md:245 documents "`ANTHROPIC_API_KEY` | `dotenv_value` via registry".
- Root cause: `dotenv_value` deliberately never writes `os.environ`; OpenAI-compatible providers resolve the key at build time through `ProviderSpec.resolved_api_key()` (which consults `.env`), but `AnthropicProvider` and `GeminiProvider` re-read the key from `os.environ` at request time, so the promised workflow silently does not apply to them.
- Trigger: operator puts `ANTHROPIC_API_KEY=…` (or `GEMINI_API_KEY`) in `.env` (the shipped `.env.example` workflow) and sets chat/escalation provider to `anthropic`/`gemini`.
- Expected: `paa doctor` reports the key per its charter ("never overstates"), and the first turn succeeds.
- Actual: doctor prints `anthropic ok (ANTHROPIC_API_KEY set)`; the first real turn fails with `ModelUnavailableError: no API key is configured for the escalation provider` (anthropic_provider.py:132-154). Gemini same. OpenAI-kind rows work, making the failure provider-dependent and maximally confusing.
- Impact: the documented first configuration path for frontier escalation is broken with a diagnostic that actively lies; recovery requires the operator to guess that only `export` works.
- Recommended fix: make `AnthropicProvider`/`GeminiProvider` resolve env→`dotenv_value` like the registry's openai path (or resolve once at build), and have the doctor derive "set" from the same resolution the provider will actually use.
- Missing test: doctor row (or provider unit test) for a key present **only** in `.env` — every existing doctor test sets the key in `os.environ` (tests/cli/test_doctor.py:92-120), so the lie is invisible to the suite.

### [F-17-02] `paa acp client` leaks the spawned agent process tree on any error path (timeout, broken pipe, refusal)
- Severity: High
- Confidence: confirmed
- Category: correctness / reliability
- Component: cli/acp.py + acp/client.py
- Location: src/paa/cli/acp.py:185-206 (`acp.close()` only on the success path, outside any try/finally); src/paa/acp/client.py:354-360 (`call()` raises `TimeoutError`, nothing torn down); src/paa/sandbox/subprocess_backend.py:871,1065 (`start_new_session=True` — the child is a detached session leader, so parent exit kills nothing).
- Root cause: the CLI's `_run()` has `finally: await runtime.close()` but the `AcpClient` (owning the SandboxSession) is not closed in that finally; `close()` is reached only when `initialize`/`new_session`/`prompt` all return.
- Trigger: `paa acp client -- <agent> --prompt "…" --timeout 5` against any agent that takes longer than the budget (or whose pipe breaks mid-handshake).
- Expected: the CLI tears the session down (whole-tree kill, the C5.2 contract ADR-0053 §5 relies on) before exiting nonzero.
- Actual: the error is caught at acp.py:209-211, printed, exit 1 — and the external agent keeps running as an orphan, still consuming tokens/working in the workspace, unreachable and unmediated.
- Impact: a timed-out coding agent runs unattended with no supervision and no journal — precisely the scenario the mediation front exists to prevent; repeated attempts accumulate orphans.
- Recommended fix: wrap `start…prompt` in try/except and `await acp.close()` in the `finally` before `runtime.close()`.
- Missing test: a CLI-level test that a prompt timeout terminates the spawned fake agent process (tests/acp/test_client_mediation.py:162 covers `close()` kills the tree, but nothing covers the CLI error path that skips `close()`).

### [F-17-03] Invalid configuration crashes most commands with a traceback; the named refusal exists only on `serve` and `init`
- Severity: Medium
- Confidence: confirmed
- Category: ux / consistency
- Component: cli/main.py (doctor et al.) vs serve/init
- Location: src/paa/cli/main.py:575-576 (`doctor` calls `get_settings()` unguarded), src/paa/cli/main.py:965-984 (`_settings_or_refuse`, the only guard) and init_wizard.py:455-460; also unguarded at chat.py:100 (`_resolved_settings`), chat.py:350 (theme door), acp.py:91 (`Runtime.build`), src/paa/cli/mcp.py:150, eval.py:176, thread.py:126, skills.py:75 (`Runtime.build`).
- Location: src/paa/cli/main.py:575-576 (`doctor` calls `get_settings()` unguarded), src/paa/cli/main.py:965-984 (`_settings_or_refuse`, the only guard) and init_wizard.py:455-460; also unguarded at chat.py:100 (`_resolved_settings`), chat.py:322 (theme door), acp.py:91 (`Runtime.build`), src/paa/cli/mcp.py:150, eval.py:176, thread.py:126, skills.py:75 (`Runtime.build`).
- Root cause: `Settings` raises `ValidationError` for bad `PAA_*` env/.env values (config.py:1012-1026); only two of ~25 commands convert that into the named refusal + exit 1 the validators wrote.
- Trigger: e.g. `PAA_API_HOST=0.0.0.0 paa doctor` or `PAA_POLICY__MODE=bogus paa chat`.
- Expected: the doctor's own charter — test_doctor.py:126-140 states "the doctor's whole point is to survive a misconfigured deployment and describe it" — i.e. `invalid configuration: <field message>`, exit 1.
- Actual: raw pydantic `ValidationError` traceback on stderr, exit 1, from the very command whose job is diagnosing misconfiguration. Same shape for chat/tui/mcp/eval/thread/skills/agent.
- Impact: first-run users meeting a bad `.env` (the file `paa init` taught them to hand-edit) get a wall of Python instead of the actionable message.
- Recommended fix: route every command's settings acquisition through `_settings_or_refuse` (or a CLI callback guard).
- Missing test: `paa doctor`/`paa chat` with an invalid `PAA_*` value asserting the named refusal and exit 1 (only `paa init` has one — tests/cli/test_init.py:386-396).

### [F-17-04] `paa submit` / `paa run` / `paa pipeline run builtin.plan-execute-critique` exit 0 when the task fails — contradicting the rest of the surface and the "exit codes are truthful" invariant
- Severity: Medium
- Confidence: confirmed
- Category: consistency / correctness
- Component: cli/main.py, cli/pipeline.py
- Location: src/paa/cli/main.py:172-179 (submit prints yellow `phase:` + error, raises nothing), main.py:186-191 (run), src/paa/cli/pipeline.py:428-432 (task pipeline door); contrast src/paa/cli/record.py:250-251, observe.py:197-198, thread.py:199-201 (`0` only for a clean subject), and `TaskOutcome.ok` = `phase is COMMITTED` (src/paa/agents/orchestrator.py:214-215).
- Root cause: the task door treats "drove the task to a terminal state" as success; every evidence surface (observe/record/eval/thread) explicitly takes the opposite, documented rule — "exit 0 only for a clean exit; a crashed subject is a successful observation".
- Trigger: `paa submit "…" && next-step` in a script, where the task ends FAILED/BLOCKED/AWAITING_HUMAN.
- Expected: one convention. Either submit exits 1 on `not outcome.ok` (like record/observe/thread, whose docstrings state the rule) or the task door documents why its exit is the command's fate, not the subject's.
- Actual: exit 0 on a failed task, undocumented, inconsistent with four sibling surfaces.
- Impact: scripting the documented happy-path chain (`paa submit … && paa ledger …`) cannot detect failure; CI-style usage of submit silently passes.
- Recommended fix: `raise typer.Exit(1)` when `not outcome.ok` (with `--json` carrying the phase), or state the trade-off in the command help.
- Missing test: `paa submit` against a runtime whose run ends FAILED asserting a nonzero exit (all submit tests use the always-succeeding echo path, tests/cli/test_cli.py:212-240).

### [F-17-05] `paa serve`/Daemon has no single-instance guard: no pidfile, no lock; double-start silently double-drives the queue
- Severity: Medium
- Confidence: confirmed (absence) / likely (damage)
- Category: correctness / operations
- Component: cli/main.py serve + daemon.py
- Location: src/paa/cli/main.py:777-821 (serve: settings → bind → build → `daemon.start()` → uvicorn); src/paa/daemon.py:91-113 (start/stop — no lock, no pid file; repo-wide grep for pidfile/flock/lockf finds only `recorder/record.py:442` and Docker).
- Root cause: the daemon was written as an in-process component of one `paa serve`; the only accidental guard against two instances is uvicorn's port collision, which any change of `PAA_API_PORT`/`--port` bypasses.
- Trigger: operator starts `paa serve` twice (second terminal, different port, or systemd + manual).
- Expected: a second instance refuses with "already running (pid X)" or takes over via a lock, per the skill's daemon-lifecycle checklist.
- Actual: both run boot recovery concurrently and both dispatch loops claim from the same queue. Claim semantics bound the dispatch duplication, but boot sweeps, ingestion batches, curation ticks and reflection passes all run twice, and the ledger gets two writers.
- Impact: doubled background work, interleaved writes, and confusing `daemon.*` log evidence; no orphan detection when a previous serve crashed without cleanup.
- Recommended fix: an flock on `PAA_HOME/state/serve.lock` held for the process lifetime, refused with the holder's pid.
- Missing test: starting a second `paa serve` (or `Daemon(runtime)` over a locked home) asserting a named refusal.

### [F-17-06] GET /health can never report anything but "ok" — background-loop death is invisible to the health surface
- Severity: Low
- Confidence: confirmed
- Category: correctness / ux
- Component: api/app.py
- Location: src/paa/api/app.py:70-104 (`status="ok"` hardcoded at :83); src/paa/daemon.py:133-135 (a crashed loop logs `daemon.loop_crashed` and is restarted — nothing records it anywhere the API reads).
- Root cause: health reports static backend type names and panel data; there is no channel from the daemon's supervision state into the response.
- Trigger: dispatch loop crash-looping (e.g. queue backend down); queued tasks pile up while `/health` returns 200 ok with a rising `open_tasks`.
- Expected: at minimum a `degraded` status or a `daemon` field when a supervised loop is failing.
- Actual: always "ok".
- Impact: container healthchecks and the TUI/panel consumers cannot distinguish healthy from half-dead.
- Recommended fix: expose a daemon-supervision summary (last error per loop, restart counts) in the health payload; keep "ok" only when clean.
- Missing test: a daemon loop that raises repeatedly while `/health` is polled asserting a degraded signal.

### [F-17-07] `--env` reserved-key refusal exists in `paa observe` but not `paa record run`
- Severity: Low
- Confidence: confirmed
- Category: consistency / security (defense-in-depth)
- Component: cli/observe.py vs cli/record.py
- Location: src/paa/cli/observe.py:41-60 + 174–186 (`_RESERVED_CHILD_ENV` refuses PATH/LD_PRELOAD/… with exit 2); src/paa/cli/record.py:169-175 (parses `--env` with no reserved check); src/paa/recorder/core.py:250-251 (`env = child_env_for_run(...); env.update(child_env)` — user keys override the sandbox-built env).
- Root cause: the two wrap doors were written with different validation; the recorder's core does not re-impose the reserved set.
- Trigger: `paa record run --env LD_PRELOAD=/tmp/x -- some-harness`.
- Expected: the same refusal both surfaces describe ("the sandbox owns PATH, HOME, temp and loader variables").
- Actual: accepted and injected into the harness tree's environment.
- Impact: low as a security boundary (the operator chose the harness command anyway), but it breaks the identical-containment story and lets a wrapper script around `paa record` quietly weaken the child env.
- Recommended fix: share the `_RESERVED_CHILD_ENV` set and refusal between the two doors (and ideally enforce inside `RecorderCore.record`).
- Missing test: `paa record run --env PATH=…` asserting exit 2 (none exists for record).

### [F-17-08] Exit-code 1-vs-2 semantics are a patchwork across the command surface
- Severity: Low
- Confidence: confirmed
- Category: consistency
- Component: cli (cross-command)
- Location: refusal→2: thread.py:245-247,318–320,361–363,386–388; eval.py:73-75,132–159,192–194; improve.py:169-173,233–235; src/paa/cli/record.py:176-185,178–180; observe.py:197-204,201–203; attest.py:194-206,230–242; pipeline publish (main.py:1865-1866). refusal→1: main.py:160-162 (submit mandate), main.py:271-277 (ledger anomaly), skills.py:160-163; usage→1: coder.py:159-207 (unknown mode/modality/missing prompt — undocumented), src/paa/cli/pipeline.py:155-208 (`--set` errors→1 where `new` documents usage=2), chat.py:290-305 (--console/--plain conflict→2).
- Location: refusal→2: thread.py:245-247,318–320,361–363,386–388; eval.py:73-75,132–159,192–194; improve.py:169-173,233–235; src/paa/cli/record.py:176-185,178–180; observe.py:197-204,201–203; attest.py:194-206,230–242; pipeline publish (main.py:1915-1924). refusal→1: main.py:160-162 (submit mandate), main.py:271-277 (ledger anomaly), skills.py:160-163; usage→1: coder.py:159-207 (unknown mode/modality/missing prompt — undocumented), src/paa/cli/pipeline.py:155-208 (`--set` errors→1 where `new` documents usage=2), chat.py:262-277 (--console/--plain conflict→2).
- Root cause: each wave set its own local contract (some documented in docstrings and pinned by tests — rollback 0/1/2 in src/paa/cli/main.py:497-527; thread "observe/record rule" in thread.py:31-33), but no shared rule was ever stated for the whole CLI, and `paa agent` never states one.
- Trigger: any script branching on exit codes across commands.
- Expected: one stated convention (e.g. typer's 2=usage; 1=refused/failed subject) in the CLI's module docstring, honored everywhere.
- Actual: `paa agent --mode bogus` → 1 while `paa record run --mode bogus` → 2 for the same class of error.
- Impact: scripting friction; nonzero is always truthful, but the 1/2 distinction is arbitrary per command.
- Recommended fix: normalize on 2=usage for flag/argument misuse (agent, pipeline --set, submit --modality per F-17-09), keep 1 for runtime refusals; document the rule once.
- Missing test: a conventions-style test enumerating each command's usage-error exit code.

### [F-17-09] `paa submit --modality bogus` dies with a raw ValueError traceback instead of a named refusal
- Severity: Low
- Confidence: confirmed
- Category: ux
- Component: cli/main.py
- Location: src/paa/cli/main.py:161 (`mod = ComplexityModality(modality.upper()) if modality else None` — unguarded inside `_do()`).
- Root cause: the enum coercion was never given the treatment `paa agent --modality` gets (coder.py:130-139 catches and names the valid values).
- Trigger: `paa submit "x" --modality STANDRD`.
- Expected: `unknown modality 'STANDRD' — expected one of SIMPLE, STANDARD, COMPLEX, MAX`, exit 1 (or 2).
- Actual: `ValueError: 'STANDRD' is not a valid ComplexityModality` traceback.
- Impact: ugly first contact with an easy typo; inconsistent with the agent command.
- Recommended fix: mirror coder.py's coercion.
- Missing test: `paa submit --modality bogus` exit-code/message assertion.

### [F-17-10] `paa pipeline` group help omits half its verbs
- Severity: Nit
- Confidence: confirmed
- Category: docs
- Component: cli/pipeline.py
- Location: src/paa/cli/pipeline.py:48 (`help="List, inspect, run and trace pipelines."`) vs the registered commands `new` (src/paa/cli/pipeline.py:873), `install`/`publish`/`test` (src/paa/cli/main.py:1381,1121,1230).
- Trigger: `paa pipeline --help`.
- Expected/Actual: the help names 4 of 7 verbs; a newcomer can miss the entire package platform (new/install/publish/test).
- Recommended fix: "List, inspect, run, trace, author, install, publish and conformance-test pipelines."
- Missing test: help-text assertion like tests/cli/test_init.py:545-560 [re-anchored 2026-12-13 — the wizard help-text assertions moved with the step-6 insert] does for init.

### [F-17-11] README quick-start command `paa memory facts` fails without its required argument
- Severity: Low
- Confidence: confirmed
- Category: docs / ux
- Component: README + cli/main.py
- Location: README.md:66 (`paa memory facts` offered bare) vs src/paa/cli/main.py:1409-1411 (`entity: str = typer.Argument(...)`).
- Trigger: a new user pastes the README line.
- Expected: either the README shows `paa memory facts <entity>` or the command lists something useful with no argument.
- Actual: typer usage error, exit 2.
- Recommended fix: fix the README line (or give `facts` a no-arg listing mode).
- Missing test: n/a (docs).

### [F-17-12] Doctor's mandate-basis counts silently truncate at 100k events, keeping the *oldest* rows
- Severity: Low
- Confidence: likely
- Category: correctness
- Component: cli/main.py + ledger/store.py
- Location: src/paa/cli/main.py:614-619 (`events_since(..., limit=100_000)`, ascending default) and src/paa/ledger/store.py:362-374 (an ascending scan with a limit keeps the first `limit` rows, i.e. the oldest).
- Trigger: a deployment with >100k MANDATE_* events.
- Expected: counts labeled as bounded ("first 100k") or computed newest-first.
- Actual: the newest mandate activity is dropped from all four counts, so the doctor's authority picture skews stale and understates recent implicit mandates.
- Impact: low until a long-lived ledger; a diagnostic that quietly miscounts.
- Recommended fix: `descending=True` (newest 100k) or paginate; note the bound in the row.
- Missing test: doctor counts over a store with more mandate events than the limit.

### [F-17-13] ACP server: a write failure mid-stream can abort the EOF teardown and skip session-end ledger rows
- Severity: Low
- Confidence: likely
- Category: correctness / reliability
- Component: acp/server.py
- Location: src/paa/acp/server.py:357-394 (`on_delta` runs inside the turn's try; a `BrokenPipeError` from `_send` is caught by `except Exception` at :383, whose handler calls `_answer`→`_send` again — re-raising out of the task); :431–455 (`quiesce()` awaits tasks unguarded; `_shutdown` runs `quiesce` before the `end_session` loop, so a raising task aborts teardown mid-way and the remaining sessions never get `CHAT_SESSION_ENDED acp-eof` rows).
- Trigger: the editor closes the pipe while a turn is streaming (the skill's "client vanishes mid-task").
- Expected: best-effort, total teardown — cancel turns, end every session, then die quietly.
- Actual: cleanup is best-effort *up to the first write failure*; subsequent sessions' end rows are skipped and the CLI exits with a traceback (runtime.close() still runs via cli/acp.py:99-100).
- Impact: ledger says sessions are live after the client is gone; recovery tolerates it, but the "EOF … so the ledger says what the wire did" contract (src/paa/acp/server.py:56-59) leaks.
- Recommended fix: guard `quiesce` per-task and the `end_session` loop per-session (it already wraps `end_session` in try/except — the hole is `quiesce` itself and the double-`_send` in the handler).
- Missing test: a fake client that closes stdout mid-stream while a turn is in flight, asserting the exit path completes session-end rows.

### [F-17-14] `_admit(..., essential=True)` is never used — task submission is shed exactly like bulk ingestion
- Severity: Nit
- Confidence: confirmed
- Category: consistency
- Component: api/app.py
- Location: src/paa/api/app.py:107-112 (`submit_task` passes `essential=False`), :354–372 (`_admit`'s docstring: "Essential control-plane traffic is always admitted").
- Trigger: deep queue; a client tries to submit work that would drain it.
- Expected per the docstring's own vocabulary: submissions (control plane) admitted; only signals/memory shed.
- Actual: every caller passes `essential=False`; the flag is dead code and submissions can 429.
- Impact: minor; arguably shedding submission under overload is defensible, but then the docstring is wrong.
- Recommended fix: pick one — pass `essential=True` for /tasks, or reword `_admit`.
- Missing test: backpressure test asserting which endpoints shed (tests/api has none for the 429 paths).

### [F-17-15] Non-loopback API bind ships unauthenticated with no warning at serve time
- Severity: Low
- Confidence: confirmed
- Category: security / ux
- Component: cli/main.py + api
- Location: src/paa/cli/main.py:765-768 (serving banner, no warning), config.py:1408-1423 (escape hatch documented for containers), docs/interfaces/api-reference.md:169-181 ("Authentication: None … by design (single-user, loopback)").
- Trigger: `PAA_ALLOW_NON_LOOPBACK=1 paa serve` (the documented container topology).
- Expected: the posture is a documented trade-off — but the one state in which the no-auth API is network-reachable deserves an explicit warning line at startup.
- Actual: the banner prints the same "paa serving on http://…" regardless; nothing notes that every route (submit, run-to-completion, memory write via drain, ledger read) is now unauthenticated.
- Recommended fix: print a yellow warning when `allow_non_loopback` is set (and/or a token env on the HTTP surface as a roadmap item).
- Missing test: serve banner assertion under the escape hatch (tests/cli/test_cli.py:440-466 covers refusal/permit, not the warning).

### [F-17-16] `python -m paa.docssite --out` writes defect-laden pages to disk before failing
- Severity: Nit
- Confidence: confirmed
- Category: ux
- Component: docssite/__main__.py
- Location: `src/paa/docssite/__main__.py:58-65` (`write_site` runs, then defects are reported and exit 1).
- Trigger: rendering a tree with a broken markdown link.
- Expected (arguable): either render-then-report (current, defensible — the evidence is inspectable) or refuse to write a site the gate would fail.
- Actual: pages containing `no-such-target` destinations land in `site/` with exit 1.
- Impact: minimal; a CI consumer keying on exit code is safe.
- Recommended fix: leave as-is but print "site written despite defects; do not publish" — or write to a temp dir and move only on success.
- Missing test: n/a (behavioral choice).

### [F-17-17] `paa init` treats an empty-string environment variable as unset and writes a shadowing `.env` value
- Severity: Low
- Confidence: suspected
- Category: correctness
- Component: cli/init_wizard.py
- Location: src/paa/cli/init_wizard.py:383 (`from_environment = os.environ.get(entry.key)` — falsy for `PAA_HOME=`), :398–438 (falls through to the `.env` check and writes).
- Trigger: `PAA_HOME= paa init` (empty export, e.g. a broken shell profile).
- Expected: an env-var that exists but is empty is a set-but-broken value worth naming.
- Actual: the wizard writes `PAA_HOME=<default>` to `.env` and reports "configured", while pydantic-settings lets the (empty) environment value win over `.env` — the next `paa doctor` may then fail on a value the wizard just declared configured.
- Impact: narrow, but the wizard's idempotency story and its truthfulness both break on it.
- Recommended fix: distinguish `key in os.environ` from truthiness, and report empty-set keys as a refusal.
- Missing test: `paa init` with `PAA_HOME=` in the environment.

### [F-17-18] No dry-run or confirmation surface for the operator-invoked compensating command (`paa rollback`)
- Severity: Improvement
- Confidence: confirmed
- Category: ux / safety
- Component: cli/main.py
- Location: src/paa/cli/main.py:271-487 (rollback acts immediately; its safety is the journal + idempotency stated at :280–293).
- Trigger: the skill's destructive-ops checklist (recover/drain/prune/rollback).
- Expected: for the one command whose whole job is settling effects, a `--dry-run` (report what would settle) costs little and matches the daemon's own preview-then-delete discipline (daemon.py:381-412).
- Actual: recover/drain/prune answers are fine (recover re-runs the standard boot sweep; drain is claim-based; prune is daemon-only with a preview-first tick), but rollback has no preview.
- Recommended fix: add `--dry-run` reusing the refusal-style reporting.
- Missing test: n/a (enhancement).

### [F-17-19] `paa mode` does not set the mode; it prints instructions (the name promises an action)
- Severity: Improvement
- Confidence: confirmed
- Category: ux
- Component: cli/main.py
- Location: src/paa/cli/main.py:781-794 (validates, then prints "Set PAA_POLICY__MODE=… in your environment or .env").
- Trigger: a new user types `paa mode auto` expecting the mode to change (the wizard's why-text at init_wizard.py:320 points them here with "shows how to graduate" — honest, but the verb reads as a setter).
- Expected: either write the key (with the wizard's overwrite rules) or reword.
- Actual: documented-in-help behavior; exit 0 with a printout.
- Recommended fix: make `paa mode <m>` offer to update `.env` through `replace_setting` (interactive only), keeping the printout as `--show`.
- Missing test: n/a (enhancement).

## Tests inspected

- **tests/cli/**: `test_cli.py` (769) — version/help, mode, doctor backend naming, submit→status→ledger happy path, hex-spelling coercion, unusable/unknown-id uniformity (exit 1), serve bind refusal/escape-hatch/loopback matrix (:399–492). `test_doctor.py` (204) — chat-model/mcp-token/tui rows, key-by-name-only, unknown-model survival; drives the real command over a real Runtime. `test_init.py` (457) — writer unit tests (quoting, header, no-leading-blank), checklist order, degradation statement, environment-beats-.env, write-refusal and invalid-config refusals, exit-2 usage, first-run-through-the-door. `test_rollback_cli.py` (307) — pins the 0/1/2 contract. `test_pipeline_*_cli.py`, `test_skills_cli.py`, `test_improve_cli.py`, `test_memory.py`, `test_theme_door.py`, `test_redaction_p001.py`, `test_chat_console_cli.py` — present and substantial.
- **tests/api/**: `test_api.py` (endpoints incl. dedup idempotency, 404/400/422/409), `test_daemon.py` (boot-recovery-then-stop, dispatch drains a queued task), `test_health_p006.py` (panel keys + per-panel isolation), `test_mandate_api.py`, `test_memory.py` (576). All skip without the api extra; the dev extra carries it.
- **tests/acp/**: protocol framing (shared-kit identity pins), dispatch totality (garbage, malformed notifications, pre-handshake, version shapes), fs scoping (git/.env refusals), client mediation over real sandbox sessions (kill-tree on close, fail-closed options, version-mismatch fatal, cancel), and **real-process** stdio acceptance via `serve_child.py` (streaming, cancel mid-turn, idle-cancel noop, EOF teardown with ledger rows). Strong suite; the gaps are the CLI error paths (F-17-02) and mid-stream write failure (F-17-13).
- **tests/daemon/**: `test_maintenance_loop.py` (545) — all curator phases, fallback sweep, preview-then-delete, budget/resume, error propagation; `test_drain_e2e.py` (281) — signal→hot-serving end-to-end. No double-start/lock tests (F-17-05).
- **tests/docssite/**: `test_gate.py` (real-tree four-gate + broken-tree refusal + door exits), `test_render.py`, `test_links.py`, `test_crosslinks.py`.
- Not covered anywhere: doctor with a `.env`-only key (F-17-01), failed-task exit codes (F-17-04), serve double-start (F-17-05), health degradation (F-17-06), submit modality typo (F-17-09), record `--env` reserved keys (F-17-07).

## Conclusions

The command surface is unusually well-engineered for a project this size: commands are one-shot and always close their runtime (the `try/finally` discipline holds across main/pipeline/thread/observe/improve/skills/eval), error text is redacted (`redact()` at the drain/acp/observe boundaries), hostile-input handling in `attest`/`record verify`/`acp fs` is genuinely total, exit-code contracts that exist are pinned by tests, and the ACP v1 implementation matches ADR-0053's stated subset precisely (framing imported not reimplemented, fail-closed mediation, real-subprocess tests). The two High findings are both **workflow** breaks rather than logic errors: the `.env` key resolution lie (doctor + docs + registry promise it; anthropic/gemini don't honor it) and the acp-client orphan (containment is real but its teardown is skipped exactly when it matters). The daemon/API layer lacks the operational hygiene its own docstrings advertise (single-instance guard, health degradation, essential-vs-shed admission). The docs site is a clean view layer with mechanical gates and no content drift risk; its external source links point at the repo's actual origin remote.

## Unresolved concerns

1. **`paa submit`/CLI one-shots against a live `paa serve`** (skill edge case): two `Runtime`s on one SQLite file. Claim-based dispatch and WAL presumably make it safe, but that is storage territory — I traced call sites only. Recommend a storage-agent cross-check of SQLite locking under concurrent writers.
2. **Double-boot-recovery under F-17-05**: whether concurrent `orchestrator.boot()` sweeps are idempotent is recovery-engine territory (wave-1 recovery owners); my finding only establishes no guard exists.
3. **`GeminiProvider` build-path nuance**: `build_provider` passes `api_key_env` *names* into the provider (src/paa/models/registry.py:385-397), so the dotenv lookup in `spec.resolved_api_key()` is never used for gemini; F-17-01 covers it, but the router's healthcheck semantics for credential-less frontier providers belong to the models/chat agents (18) to judge.
4. **`settings.chat.model` composite spellings**: doctor resolves bare provider names ("anthropic"); whether `provider:model` composite spellings exist elsewhere and would be mis-parsed by `resolve_spec` is chat-loop territory (agent 18) — src/paa/chat/loop.py:348/384 suggests `build_provider(settings.model)` handles it; I did not verify the composite grammar.
5. **uvicorn `--port 0`** silently becomes the settings port (`port or settings.api_port`, main.py:794) — noted in passing; no finding filed as it borders on deliberate.
6. **ACP real-world conformance** remains the ADR's own stated open item (0053 lines 137–155): this audit can confirm internal consistency, not field-level agreement with agentclientprotocol.com.
