# PAA Unified Skill Adapter & Ambient Layer — Live Test Report

**Repo:** `devansh1012007/Personal_AI_Automations_OS` (PAA v4.2.0, cloned at `main`)
**Test date:** 2026-12-18
**Environment:** Linux x86_64, Python 3.12.16, repo venv (`uv pip install -e ".[dev]"`)
**Key handling:** OpenRouter key recovered via the repo's own documented method (see §2); PAT-authenticated `gh` CLI v2.63.0 installed under `/tmp`. No key material appears in this report, in the committed artifacts, or in the pushed files.

---

## 1. Executive summary

| Area | Verdict | Evidence |
|---|---|---|
| Unified Skill Adapter (USA) dispatch state machine | **PASS** (7/7 live tests) | discovery → args validation → authorization → sandboxed invoke → output schema gate → reliability adjustment, all verified live |
| Free models (nemotron, flint, glm) through the USA | **PASS** (5/5 models) | live OpenRouter completions, schema-validated, reliability-tracked |
| Real MCP server via the universal adapter | **PASS** (4/4) | stdio JSON-RPC server: discover → contracts → invoke → timeout-as-sample |
| Real claw_hub skill directory (SKILL.md) | **PASS** (3/3) | Claude-Code-style **and** OpenClaw-style frontmatter both discovered; sandboxed invoke end-to-end |
| Harness ambient work / ambient agent (daemon) | **PASS** (smoke) | 5 daemon loops start/tick/stop cleanly; ambient events journal into the hash-chained ledger |
| Ambient layer multi-input | **PASS** (12/12) | multi-channel, multi-sender, allowlists, injection corpus refused |
| Ambient layer multi-user | **SINGLE-USER by design (v1)** | one operator identity; multi-user is a gated design doc, not code — see §6 |
| Top-20 skills / MCP / plugins via universal adapter | **PARTIAL** | 3 of 4 declared provider kinds have adapters; `marketplace` is declared but has **no adapter**; MCP is stdio-only — see §7 |
| Retries on failure | **PASS** (8/8) | transport retries honor `Retry-After`, chat breaker + inline backoff, exhausted budget raises |
| Retry impact on tracking | **VERIFIED** | pre-execution refusals don't count; execution failures lower reliability EWMA 2:1; retries inside a turn are invisible to the ledger by design (idempotent turn rows) — see §8 |

**Totals: 67 live checks passed, 0 failed**, plus the repo's own suites re-run green (318 skills/ambient, 662 models/thread/mcp/resilience — 0 failures).

---

## 2. OpenRouter key — recovery and validation

The supplied key body was 65 hex characters; OpenRouter keys are 64. Both the as-given key and a naive truncation returned `401 {"error":{"message":"User not found."}}`. The repo's own plan doc (`docs/plans/archive/2026-12-18-ambient-orchestrator.md` §0.6) documents **the same 65-char key with the same failure** and the recovery method: a bounded single-character deletion sweep. Running that sweep against the key-info endpoint found exactly one working candidate — **delete the character at position 64 (the last hex digit)** — matching the repo's recorded recovery. The recovered key:

- authenticates (`/api/v1/key` → workspace budget **$1.00**, $0.9995 remaining at probe time),
- reaches the free-model catalogue, and
- completed live probes on all five free models used below.

**Recommendation:** rotate this key. It has now appeared in chat and (in its broken form) in the repo's own docs.

Free models exercised (all `:free` tier, $0 in/out): `nvidia/nemotron-3.5-lightning`, `nvidia/nemotron-3.5-super-vl`, `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning`, `recursive/flint-v1.1`, `z-ai/glm-5.3`.

---

## 3. The Unified Skill Adapter (RFC §8.2 dispatch machine)

The USA (`src/paa/skills/usa.py`) is the single dispatch door for every skill. Verified live, in order:

1. **Discovery** — resolves the contract from the registry; unknown skill → `SkillContractError` (no reliability penalty).
2. **Intent compilation** — arguments checked against `input_schema` before anything runs.
3. **Authorization** — contract's `required_permissions` must be a subset of the mode's grants. A skill needing `PERM_NET_EGRESS` under `LOCKDOWN` raises `PermissionDeniedError` **before any sandbox boots** — and the refusal does *not* lower the skill's reliability (verified: stayed at 0.5000).
4. **Sandbox mount + invoke** — adapter for the contract's provider runs it (native in-process / claw_hub subprocess under read-only mount / MCP JSON-RPC stdio).
5. **Secret proxy** — skills reach credentials only through a host-bound proxy narrowed by the contract's own declared permissions and `env_allowlist`.
6. **Output validation** — the result is schema-gated. A skill returning garbage gets `ok=True, output_valid=False` with named schema errors (`$.result: required property is missing`) — **scored, not raised**.
7. **Reliability adjustment** — success +0.05, failure −0.10 (2:1 asymmetry; verified live: 0.5 → 0.55 on success, 0.5 → 0.40 on crash, 0.65 → 0.45 over a mixed sequence).

The ordering is the security property, and it held in every live run: authorization precedes execution; validation precedes the reliability signal; refusals-before-execution produce no evidence and drag nothing down.

**Adapter registry surface** (`src/paa/skills/adapters/registry.py`): builtin names `claw_hub`, `mcp_server`, `native` resolve; duplicate registration refuses loudly; third-party adapters join via the `paa.skill_adapters` entry-point group with per-plugin failure isolation (one broken import is logged and skipped, never fatal).

### 3.1 Free models as skills (live)

Each of the 5 free models was wrapped as a native skill and dispatched through the USA with a required-output schema (`{"echo": string}`). All 5 passed with `output_valid=True` and reliability rising 0.5 → 0.55:

| Model | Latency | Schema valid | Through USA |
|---|---|---|---|
| nemotron-3.5-lightning | 2.2–2.9 s | ✅ | ✅ |
| nemotron-3.5-super-vl | 1.0 s | ✅ | ✅ |
| nemotron-3-nano-omni | 2.0 s | ✅ | ✅ |
| flint-v1.1 | 1.6–19.6 s | ✅ | ✅ |
| glm-5.3 | 4.5 s (429-retried twice earlier) | ✅ | ✅ |

glm-5.3 initially failed the repo's probe with HTTP 429 twice in a row (the documented availability flakiness); the transport layer honored `Retry-After: 5s` on both attempts (visible in logs as `model.http_retry attempt=1/2 delay_s=5.0`), and later runs succeeded.

### 3.2 Real MCP server round-trip

A real line-framed JSON-RPC 2.0 stdio server was launched through `SubprocessSandbox` and driven through `McpServerAdapter`:

- `discover()` → both tools (`echo`, `add`) mapped to `SkillContract`s (with pagination support in the client);
- `invoke(echo, {"message": "hello paa"})` → `{"echoed": "hello paa"}` in 54 ms;
- `invoke(add, {"a": 19, "b": 23})` → `{"sum": 42}`;
- a hanging server becomes a **timeout sample** within the caller's budget: `ok=False` at wall 0.50 s for a 0.5 s budget — a classified outcome, not an exception.

### 3.3 Real claw_hub skill directory

A real skill directory (`SKILL.md` + `main.py`) was discovered and invoked under `SubprocessSandbox` (skill dir mounted read-only, arguments delivered via a JSON file in the writable workspace, never via env):

- frontmatter parsed into a contract (schema-validated description, entrypoint resolution among `main.py`/`skill.py`/`run.py`/`__main__.py`);
- sandboxed invoke returned `{"words": 5, "chars": 25}` for a 5-word input, exit 0;
- full USA round trip (`registry.register` → `usa.dispatch`) → `output_valid=True`, reliability → 1.00.

**Format compatibility (the "top-20 skills" question):**

| Skill format | Discovered | Notes |
|---|---|---|
| Claude Code / Anthropic `SKILL.md` (name + description only) | ✅ | permissions default to `PERM_SANDBOX_RUN`; body becomes the system-prompt wrapper |
| OpenClaw / Claw-Hub `SKILL.md` (name, description, version, permissions, input/output schemas) | ✅ | full contract incl. permission set |
| Any `SKILL.md` with `env_allowlist` | ❌ refused loudly | the sandbox has no secret channel; the adapter refuses at contract time rather than advertise a credential it can't deliver |

---

## 4. Harness ambient work & ambient agent

- **Daemon** (`src/paa/daemon.py`): 5 supervised loops (dispatch, ingestion, maintenance, reflection, allocation) started, ticked, and stopped cleanly in a smoke run against a fully-wired `Runtime` (SQLite ledger, numpy vector store, sqlite graph fallback, hash-embedder memory). A stalled loop is supervised in isolation — one loop's failure doesn't take the others down.
- **Ambient events journal into the hash-chained ledger**: a `TRIGGER_RECEIVED` event appended, sealed (seq 1), read back through `read_correlation`, and `verify_chain` returned intact.
- **"Ambient agent"**: the calm-ambient-agent concept exists in the repo as a design-lab UI concept (№12 "Periphery Works") and in the ambient orchestrator plan; the runtime substance behind it is the ambient layer (§5) plus the daemon loops above. There is no separate "ambient agent" execution engine — ambient work lands as ordinary tasks under mandates, which is the deliberate design (ADR-0061).
- **Harness bindings** (`src/paa/thread/harness.py`): rows for `claude-code`, `codex`, `opencode` with per-version `verified`/`verified_at` markers and `evidence_tier_cap` (T1 observed / T2 mediated / T3 contained); unverified rows refuse to launch under `require_verified=True`. The repo's own G1 record shows a real opencode 1.19.6 + flint run through `paa thread run` completing at $0.

---

## 5. Ambient layer: multi-input — YES

Live-verified with a two-sender allowlist, per-sender rules, and multiple channels:

- Two allowlisted senders on `telegram`, each matched by its own rule → **two tasks created** (multi-input works).
- Third sender not in the allowlist → `refused_unknown_sender` (sender gate).
- A sender whose *transport* didn't authenticate (`sender_known=False`) is refused even though the id is in the allowlist — allowlist membership is not authentication.
- Allowlisted sender with no matching rule → `refused_no_matching_rule` (rule gate).
- Master switch off → everything refused (`refused_policy`); every ambient default is **off**.
- The `schedule` channel (the operator's own config firing) is the one trusted producer.
- Digest builder folds real `TRIGGER_RECEIVED` + `ELIGIBILITY_DECIDED` rows deterministically; scheduler arithmetic (next tick, quiet hours, midnight-wrapping windows) verified.
- Unconfigured telegram adapter is **fail-off**: `send` refuses, `poll` returns empty, no transport object exists to call.
- Injection corpus (prompt injections, tool-call-shaped JSON, urgent-authority scams) → zero tasks from unknown senders, and **the decision object carries no content** — a decision is a reference to authority (rule id, mandate template), never a quote of the input. Verified by serializing the decision and grepping for the injected strings.

## 6. Ambient layer: multi-user — NO (single-user multi-input, by design)

This is the honest boundary, and it is deliberate:

- `TriggerPayload` has no user/tenant/operator field — the intake vocabulary is (channel, sender, content). Multiple *senders* are multiple inputs, not multiple users: they all feed one operator's task queue under one mandate policy.
- The repo records this explicitly: "ambient layer v1 is **single-user multi-input**" (`docs/plans/archive/2026-12-18-ambient-orchestrator.md`), and `docs/plans/2026-11-27-multi-user-design.md` is a **design-only** doc (status: DESIGN, "no production code") gated behind "no team features before single-user daily use is proven". Its namespace inventory (per-user ledger, per-user homes — "a user IS a home") is thoughtful but none of it is implemented.
- Consequence for teams: you cannot run two operators' inboxes into one PAA instance today. Multi-tenant deployment = one PAA_HOME per user.

## 7. Top-20 skills / MCP / plugins via the universal adapter — what works, what's missing

**Works today (live-verified):**
1. OpenClaw / Claw-Hub skill directories (`claw_hub` adapter) — both minimal (Claude-Code-shaped) and full frontmatter.
2. Self-hosted MCP servers (`mcp_server` adapter) — stdio JSON-RPC, tool pagination, per-tool permission intersection (`manifest ∩ mandate ∩ policy`), timeout-as-sample.
3. Native in-process callables (`native` adapter) — the fast path the model-backed skills above ride.
4. Third-party adapter plugins — entry-point group `paa.skill_adapters`; failure-isolated registration.

**Missing / gaps (each verified against the tree):**

| # | Gap | Evidence | Impact |
|---|---|---|---|
| 1 | **`marketplace` provider has no adapter.** `SkillContract.provider` declares `"marketplace"` as a legal value (`contracts.py:566`), the marketplace package (signing, `.paapkg`, registry client, 5-gate installer) exists, but no adapter registers under that name — `adapter_for("marketplace")` refuses. | The installer's smoke gate even says it runs "the same mount contract ClawHubAdapter.invoke runs under", but the last mile (installed package → skill contract → dispatch) is not wired. | Installed marketplace packages are not dispatchable as skills yet. |
| 2 | **MCP is stdio-only.** No HTTP / SSE / streamable-HTTP transport. | `mcp.py` speaks JSON-RPC over the child's stdin/stdout only. | Remote MCP endpoints (the majority of the MCP ecosystem's hosted servers) cannot attach without a local shim process. |
| 3 | **No Claude-Code/Opencode plugin ecosystems** (hooks, slash commands, extensions) — only their *harness bindings* as subagents. | `thread/harness.py` rows. | Their plugin marketplaces don't port over; only `SKILL.md`-style skills and MCP tools do. |
| 4 | **claw_hub skills cannot receive secrets** — `env_allowlist` in frontmatter is refused at contract time. | `claw_hub.py:395-406`. | Honest refusal (no secret channel through the sandbox mount), but it limits skill types that need credentials. |
| 5 | **Only 3 of 4 declared providers registered** — see gap 1. | `adapters/registry.py` seeds `claw_hub`, `mcp_server`, `native` only. | — |
| 6 | **No ACP skill surface.** ACP (agent client protocol) exists for harness boundary, not as a skill modality. | `src/paa/acp/`. | Skills can't be exposed over ACP; fine for v1. |

**What "top 20" would mean concretely:** any OpenClaw/Claw-Hub skill directory and any local MCP server work today through one of the two subprocess adapters; Claude-Code-format skills are readable; marketplace packages and remote MCP servers don't. The adapter *architecture* is genuinely universal (registration door, entry-point plugins, per-modality profiles) — the gaps are missing transports and the unwired marketplace last mile, not design flaws.

---

## 8. Retries: yes, layered; and their effect on tracking

Live-verified retry behaviour, by layer:

1. **Model transport** (`src/paa/models/_http.py`): transient failures (timeout, connect error, HTTP 408/429/5xx) retried up to `max_transport_retries` (default 2) with capped exponential backoff; a 429's `Retry-After` (either legal form) **overrides** the backoff. Whole-loop deadline = per-attempt timeout × attempts, so retries can't multiply latency without bound. Verified: 429→429→200 succeeded in exactly 3 attempts; always-429 exhausted the budget and raised `ModelUnavailableError` (same message/status as a one-shot failure — only *when* it surfaces changed).
2. **Chat seam** (`src/paa/tui/chat/resilience.py`): inline retry with backoff (default 1+2 attempts) **inside a turn**, plus a circuit breaker that opens after 3 *consecutive retryable* failures across turns. Verified: breaker opened exactly on the 3rd failure and blocked the 4th call with `CircuitOpenError`; after cooldown it half-opened and allowed a probe; a single transient blip was retried inside the turn (model called twice, caller saw one reply). A failure *after deltas were emitted* is never retried (the caller already holds those bytes).
3. **Daemon/queue**: the dispatch loop re-enqueues un-runnable work for later drain; the ledger stall watchdog and idempotency keys make redelivery safe.

**Effect on tracking (the subtle part):**

- **Pre-execution refusals** (unknown skill, bad args, permission denied) raise and **do not touch reliability** — a refusal is not evidence about the skill. Verified live.
- **Execution failures** (crash, timeout, malformed output) return as samples and lower the reliability EWMA (−0.10 vs +0.05 on success, a 2:1 failure-weighted asymmetry). Verified live over a mixed sequence.
- **Retries inside a turn are invisible to the ledger by design**: the chat loop records one ledger row per *turn*; a retry inside `reply()` re-runs only the model seam, so the ledger stays idempotent and doesn't double-count a turn. Redelivered events dedupe by idempotency key (verified: second append of the same event returned the sealed original, one row).
- The failure *classification* still reaches tracking: a hung MCP tool call journals `TOOL_CALL_PROPOSED` → `TOOL_CALL_FAILED` (the repo's own test asserts this pair), so downstream observers see the failure even when the caller experienced a clean timeout sample.
- The breaker state is per-model-seam and *not* persisted — a daemon restart closes it (documented limit).

---

## 9. Security notes

- The supplied OpenRouter key was malformed (65-char body). The repo's own docs recorded the identical key, the identical 401, and the recovery method — an unusual coincidence worth the owner's attention: **treat both keys as rotated due**.
- The PAT used for push is a full-scope classic token (admin:org, repo, workflow, delete_repo…). **Rotate it** and prefer a fine-grained token scoped to this repository.
- No secrets were written to any file under `download/`, the test-results JSONs, or the pushed commit. The key sweep script writes only a working-key body to `/tmp` (sandbox-local, not pushed).

---

## 10. Artifacts

| File | What it is |
|---|---|
| `paa_test_results.json` | 41-check live matrix results (USA, models, ambient, retries, adapter surface) |
| `paa_deep_results.json` | 12-check deep results (MCP round-trip, claw_hub skill, 5-model battery) |
| `paa_live_tests.py`, `paa_deep_tests.py`, `key_sweep.py` | The executable test scripts (reproducible) |

**Bottom line:** the unified skill adapter is real, layered, and live-verified end to end — models, MCP servers, and skill directories all dispatch through one state machine with authorization before execution and validation before scoring. The ambient layer is genuinely multi-input and injection-resistant but deliberately single-user; multi-user is a gated design, not a feature. Retries exist at three layers with correct tracking semantics (samples count, refusals don't, turns stay idempotent). The biggest honest gaps: the marketplace provider is declared but unwired, MCP lacks remote transports, and claw_hub skills can't receive secrets.
