# Agent 13 — Model Providers, Router, Escalation & Retries

Audit ID: W3-13. Repository: /tmp/paa-full-audit/repo (read-only). Every path:line below was read in the current checkout.

## Scope assigned

- `src/paa/models/` (base, _http, registry, router, echo_provider, ollama_provider, openai_compatible_provider, anthropic_provider, gemini_provider, embeddings, `__init__`) — embeddings.py is agent-10's primary; reviewed here only as the re-export seam.
- `src/paa/coder/model_adapter.py`
- `tests/models/`
- Required docs read first: `docs/adr/0020-provider-keys-from-dotenv.md`, `docs/adr/0021-transport-retry.md`, `docs/adr/0039-coder-semantic-fallback.md`, `docs/modules/models.md`, `REPOSITORY_INVENTORY.md`.

## Files actually reviewed (exact list, with LOC)

Assigned scope, read line by line in full:

| File | LOC |
|---|---|
| src/paa/models/base.py | 1031 |
| src/paa/models/router.py | 888 |
| src/paa/models/registry.py | 442 |
| src/paa/models/_http.py | 378 |
| src/paa/models/anthropic_provider.py | 333 |
| src/paa/models/gemini_provider.py | 276 |
| src/paa/models/__init__.py | 275 |
| src/paa/models/openai_compatible_provider.py | 238 |
| src/paa/coder/model_adapter.py | 262 |
| src/paa/models/ollama_provider.py | 196 |
| src/paa/models/echo_provider.py | 168 |
| src/paa/models/embeddings.py | 72 |

Total assigned: 12 files, 4,559 LOC (all of `src/paa/models/` 4,297 + `coder/model_adapter.py` 262).

Supporting context read (partial, to trace callers/consumers): `src/paa/runtime.py` (132-172, 560-739), `src/paa/config.py` (582-656, 984-1028), `src/paa/chat/loop.py` (330-480), `src/paa/cli/main.py` (125-180, 396-520), `src/paa/agents/reasoning.py` (60-140), `src/paa/agents/specialists/coding.py` (85-138), `src/paa/coder/agent.py` (170-240), `src/paa/memory/creator.py` (990-1069), `src/paa/observability/metrics.py` (structure survey), `docs/adr/0020`, `docs/adr/0021`, `docs/adr/0039`, `docs/modules/models.md`.

## Execution paths traced

1. **Escalated structured turn** (production coder): `AgentLoop` -> `RouterToolCallingModel.propose` (`coder/model_adapter.py:161-186`) -> `EscalatingModelRouter.complete_structured` (`router.py:504`) -> `_route` (`router.py:614`): `evaluate(modality, permission_mode)` -> local `_invoke` -> `OllamaProvider.complete_structured` (base loop, `src/paa/models/base.py:1019-1088`, Ollama grammar-constrained `format` at `ollama_provider.py:151-154`) -> on `StructuredOutputError`/`ModelUnavailableError` -> `_record_escalation` (`router.py:727-888`, event written *before* frontier call) -> frontier `AnthropicProvider.complete_structured` (forced tool call, `src/paa/models/anthropic_provider.py:192`).
2. **Transport retry** (`_http.py:195-362`): retryable class {`httpx.TimeoutException`, `httpx.HTTPError`, 408, 429, >=500}; backoff `base*2^attempt` capped; `Retry-After` (both forms, clamped 10 s) on 429 only; wall-clock deadline `timeout * attempts`; per-attempt timeout clamped to remaining budget; `model.http_retry` log without body; `_safe_url` strips query strings; non-retryable raises first response.
3. **Structured repair loop** (base, `src/paa/models/base.py:1023-1058`): parse -> validate -> `_repair_request` appends the failed output + all errors as a repair turn (`src/paa/models/base.py:1093-1114`). Contrast with Anthropic's override (see F-13-02).
4. **Local-only path** (LOCKDOWN / below floor): `_route` -> `_local_only` (`router.py:696-768`) -> `_local_only_error` (no exception chaining, `underlying_*` scrubbed via `redact_detail`, `router.py:770-826`).
5. **No-frontier path**: `_no_frontier_error` (`router.py:649-688`), same no-chain rule.
6. **Key resolution**: openai-kind rows resolve value at build time via `spec.resolved_api_key` (env then `.env`, `src/paa/models/registry.py:105-119`); anthropic/gemini rows pass only the *name* and the provider reads `os.environ` at call time (`anthropic_provider.py:124-132`, `gemini_provider.py:131-147`) — asymmetry verified, see F-13-03.
7. **Usage accounting**: `_invoke` (`router.py:690-723`) increments per-provider `ProviderUsage`; traced every consumer — there are none outside `paa/models/` (see F-13-05).
8. **Healthcheck**: router probes frontier only when permitted (`router.py:285-326`); OpenAI-compatible does a GET (no retry, 5 s); Anthropic/Gemini are credential-presence only.
9. **Chat bypass**: `build_chat_model` (`chat/loop.py:402-414`) builds a bare registry provider, never a router — cross-module note.
9. **Chat bypass**: `build_chat_model` (`chat/loop.py:377-389`) builds a bare registry provider, never a router — cross-module note.
10. **Timeouts/cancellation**: `asyncio.sleep` and `client.post` are cancellable; `CancelledError` (BaseException) is not swallowed by `except Exception` in `_invoke` or `_post_json`'s `except httpx.*` clauses.

## Findings

### [F-13-01] Anthropic provider silently drops `temperature=0.0`, so every escalated call samples at the server default (1.0)
- Severity: High
- Confidence: confirmed
- Category: correctness
- Component: models/anthropic_provider
- Location: `src/paa/models/anthropic_provider.py:321-322` (`if request.temperature is not None:` — the audited revision quoted `if request.temperature:`; send-0.0 fixed since); contract at `src/paa/models/base.py:714-718`
- Root cause: `CompletionRequest.temperature` defaults to `0.0` for replay determinism ("sampling variance would make a replay diverge from the run it is supposed to reproduce", `src/paa/models/base.py:453-465`). The Anthropic `_build_body` guards the field with a truthiness test, so the `0.0` default is *omitted* from the Messages API body. The Anthropic Messages API default temperature is 1.0.
- Trigger: any escalated call — `complete()` or `complete_structured()` (which builds via `_build_body(request.with_schema(None))` at `anthropic_provider.py:183`) — with the default temperature.
- Expected: the frontier provider receives `temperature: 0.0`, matching the determinism contract every other provider honours (OpenAI `openai_compatible_provider.py:317`, Ollama `ollama_provider.py:156`, Gemini `gemini_provider.py:210` all send it unconditionally).
- Actual: the field is absent; Anthropic samples at ~1.0. An escalated planner/coder answer is not reproducible, two replays of the same lineage diverge at the first escalation, and the "repair" loop (F-13-02) becomes a re-roll rather than a deterministic non-convergence signal.
- Impact: breaks the replay-determinism rationale on exactly the path (escalation) that ADR-0015 makes the audited, deliberate event; invalidates ledger-replay equality claims that include frontier turns; also quietly changes the meaning of `max_retries` structured repairs (resampling instead of repairing).
- Recommended fix: send `temperature` unconditionally (`body["temperature"] = request.temperature`), or special-case `is not None`. Add a request-shaping test asserting the JSON body contains `"temperature": 0.0` for all four HTTP providers.
- Missing test: `tests/models/` has request-shape tests for Gemini (`test_gemini.py:28`) and the OpenAI family (`test_openai_platforms.py:68`) but none asserts Anthropic's body temperature. A `test_anthropic_body_pins_temperature_zero` against `MockTransport` would have caught this.

### [F-13-02] Anthropic `complete_structured` "repair" loop re-sends the byte-identical request — no error feedback, no repair turn
- Severity: Medium
- Confidence: confirmed
- Category: correctness / performance
- Component: models/anthropic_provider
- Location: `src/paa/models/anthropic_provider.py:183-212` (body built once at :183-184, re-sent verbatim at :189; `errors` computed at :199 but never fed back)
- Root cause: the override loops `max_retries + 1` times but never mutates `body`. The base implementation appends the failed output and the validation errors as a repair turn (`src/paa/models/base.py:1093-1114`) precisely because "re-sending the original prompt mostly reproduces the same mistake". The override does neither — and, combined with F-13-01, the omitted temperature makes each resend a fresh sample at ~1.0 rather than a repair.
- Trigger: a frontier tool call whose `input` fails `validate_against_schema`, or a response with no `tool_use` block (`anthropic_provider.py:193-197`).
- Expected: retry #2 carries the model's bad output plus the schema errors (as the base class does), so a frontier model can converge.
- Actual: identical request re-sent up to 3 times; the only change between attempts is sampling noise. Three paid frontier calls instead of one informed repair.
- Impact: wasted frontier spend and latency on the escalation path; `attempts` reported in `StructuredOutputError` (`anthropic_provider.py:284`) implies repair attempts that carried no repair information.
- Recommended fix: on failure, append the invalid tool input + errors to the conversation (as `Message.assistant`/`Message.user` in the base loop) and rebuild the body, mirroring `_repair_request`.
- Missing test: no test drives the Anthropic override past a first invalid `tool_use` block (`tests/models/test_model_errors.py` only pins the malformed-*schema* refusal at :401-504). A scripted two-response test asserting the second request contains the repair turn would have caught it.

### [F-13-03] ADR-0020 `.env` key resolution is not honoured by the Anthropic and Gemini providers (and two auxiliary paths), while `paa doctor` reports such keys as "set"
- Severity: Medium
- Confidence: confirmed
- Category: correctness / docs
- Component: models/anthropic_provider, models/gemini_provider, models/registry, models/__init__
- Location: `src/paa/models/anthropic_provider.py:124-132` and `src/paa/models/anthropic_provider.py:117-118`; `src/paa/models/gemini_provider.py:130-143`; `src/paa/models/__init__.py:186`; `src/paa/models/registry.py:390`; contrast `src/paa/models/registry.py:105-119` and `src/paa/config.py:738-784`; diagnostic at `src/paa/cli/main.py:661-677`
- Root cause: ADR-0020's decision is "`registry.resolved_api_key` checks `os.environ` first, then falls back to [`.env`]". That fallback exists only on the openai-kind build path. The two bespoke providers store the variable *name* and read `os.environ.get(...)` at call time only; `build_frontier_provider`'s `openai_compatible` branch reads `os.environ.get(settings.escalation_api_key_env)`; and `build_provider`'s explicit-`api_key_env` branch skips `dotenv_value` as well. Meanwhile `paa doctor` counts a key as present via `os.environ.get(name) or dotenv_value(name)` (`main.py:664`).
- Trigger: a key placed only in the CWD `.env` for `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`/`GOOGLE_API_KEY`, or an `escalation_api_key_env` on the `openai_compatible` fast path — the exact workflow `.env.example` documents (ADR-0020's "documented path").
- Expected: the documented `.env` workflow authorises requests for every provider, per ADR-0020's consequence ("a key placed in `.env` was therefore read by config's layer and invisible to the model layer's" — the fixed bug).
- Actual: escalation fails fast with `ModelUnavailableError: "no API key is configured for the escalation provider"` (`anthropic_provider.py:130-141`) while `paa doctor` simultaneously reports `ok (ANTHROPIC_API_KEY set)` — the diagnostic and the provider disagree about the same credential.
- Impact: the documented configuration path is broken for 2 of the 5 provider kinds; the failure is at least a clear message rather than a 401, but the doctor's "ok" actively misdirects the operator. ADR-0020's stated verification covered only the OpenRouter (openai-kind) row.
- Recommended fix: give the bespoke providers the same two-step read (env, then `dotenv_value`) at call time, and route `build_frontier_provider`'s openai_compatible branch and `build_provider`'s explicit-env branch through the same helper; or make doctor authoritative by reporting what the provider would actually resolve.
- Missing test: `tests/models/test_registry.py:148-171` pins `.env` resolution for the openai-kind path only; `tests/models/test_backward_compat.py:84` sets an *environment* variable for Gemini. A `.env`-only-key test per provider kind would have caught it.

### [F-13-04] Router ignores the permission mode it was constructed with when *routing*; entry points default to `ASK`
- Severity: Medium
- Confidence: confirmed
- Category: security / consistency
- Component: models/router
- Location: `src/paa/models/router.py:504` and `:455` (`permission_mode: PermissionMode = PermissionMode.ASK` defaults); `:216-220` (constructor records `Settings.policy.mode` else `LOCKDOWN`); `:328` (healthcheck honours the recorded mode); `:484` (`_route` evaluates with the *argument*); used nowhere else
- Root cause: the constructor's long comment (`router.py:199-221`) establishes that the deployment's mode is the one the router "acts on", and `healthcheck` was fixed to use it. `_route`, the method that decides whether reasoning material leaves the machine, still uses the caller-supplied argument whose default is the *permissive* `ASK` — the exact pre-fix default the healthcheck comment calls an accident.
- Trigger: any call to `router.complete`/`router.complete_structured` that omits `permission_mode` on a LOCKDOWN deployment.
- Expected: fail-closed — an unknown/unstated mode answers "no", per the constructor's own stated rule.
- Actual: `ASK` wins; local failure escalates to the frontier. In-repo callers are currently safe (runtime threads `settings.policy.mode` at `runtime.py:736` and `:742`; `coder/agent.py:214`; agents pass `ctx.permission_mode`, `reasoning.py:110/251/358`; the memory creator and coding specialist go through `RouterModelAdapter`, which applies the default mode at `runtime.py:168`), so exposure is library-callers-only — but the guarantee lives in every call site's discipline rather than in the object that holds the mode.
- Impact: a single new call site that forgets the keyword silently defeats the air-gap promise; the mode the router advertises (`permission_mode` property, `router.py:272-292`) is not the mode `_route` acts on.
- Recommended fix: make the parameter optional (`None`) and resolve `permission_mode if permission_mode is not None else self._permission_mode` in `_route`; or at minimum assert in `_route` that `permission_mode` is not more permissive than `self._permission_mode`.
- Missing test: `tests/models/test_router_lockdown.py:273-296` pins the *healthcheck* to the constructed mode; no test pins a LOCKDOWN-constructed router declining to escalate on `complete_structured` called without the keyword. That test fails against the current code.

### [F-13-05] Usage accounting dead-ends: per-provider counters and `CompletionResponse.to_payload()` have no consumers, and nothing records which backend served a call
- Severity: Medium
- Confidence: confirmed
- Category: observability / consistency
- Component: models/router, models/base
- Location: `src/paa/models/router.py:129-143` (`ProviderUsage`, "consumed by the observability layer"), `src/paa/models/router.py:293-295` (`token_usage`, "for the metrics registry"); `src/paa/models/base.py:599-608` (`to_payload`, "Ledger-safe summary"), `src/paa/models/base.py:542-546` (docstring: "the observability layer sums these into a budget")
- Root cause: grep over `src/` shows zero references to `token_usage`, `ProviderUsage` (outside `models/`), or `CompletionResponse.to_payload()`. `paa/observability/metrics.py` defines no model/token/provider metric. The ledger records `MODEL_ESCALATED` (an *intent* payload listing the configured `to_model`/`to_provider`, `src/paa/models/router.py:985-993`) but no event ever records the `provider`/`model`/token counts of a *served* call; `CompletionResponse.provider` is dropped on every path except chat's own reply count (`chat/loop.py:395`).
- Root cause: grep over `src/` shows zero references to `token_usage`, `ProviderUsage` (outside `models/`), or `CompletionResponse.to_payload()`. `paa/observability/metrics.py` defines no model/token/provider metric. The ledger records `MODEL_ESCALATED` (an *intent* payload listing the configured `to_model`/`to_provider`, `src/paa/models/router.py:985-993`) but no event ever records the `provider`/`model`/token counts of a *served* call; `CompletionResponse.provider` is dropped on every path except chat's own reply count (`chat/loop.py:370`).
- Trigger: any successful or failed inference call.
- Expected: per the module's own documentation, the observability layer sums token counts into a budget and the metrics registry consumes per-provider counters.
- Actual: counters accumulate on a dataclass nobody reads and reset with the process; the `complete_structured` path additionally reports 0 tokens (known gap, `docs/modules/models.md`), and `paa doctor` has no row naming the router's local/frontier provider or model.
- Impact: cost/usage accounting is unobservable in production; "which backend served this?" is answerable only by absence-of-MODEL_ESCALATED (local) vs presence (attempted frontier), and the escalation record can even overstate egress (F-13-07). The docstrings claim a consumer that does not exist.
- Recommended fix: either register router counters in `MetricsRegistry` (observability) or record a per-call usage payload into the run rows/ledger; delete or implement the promised consumption.
- Missing test: an integration test asserting a completed run leaves a record of provider+model+tokens would have pinned the contract the docstrings claim.

### [F-13-06] LOCAL tier locality is declared, never verified: a non-loopback `local_base_url`/`local_api_base` lets reasoning material leave the machine with no `MODEL_ESCALATED` record
- Severity: Medium
- Confidence: confirmed
- Category: security / privacy
- Component: models/registry, models/__init__
- Location: `src/paa/models/__init__.py:136-153` (fast paths pass `settings.local_base_url` with no locality check), `:165-170` (registry path with `local_api_base`); `src/paa/config.py:636-641` (both are free-form strings); tier honesty assumed at `src/paa/models/registry.py:23-28`
- Root cause: `MODEL_ESCALATED`/`leaves_machine` are derived from the provider's *tier* (`router.py:804`, `src/paa/models/base.py:1591-1594`), and LOCAL-ness is whatever configuration declares. Nothing validates that a LOCAL provider's base URL is loopback, and no warning fires when it is not. `OllamaProvider`'s own comment (`ollama_provider.py:42-44`) says loopback is "deliberately never configurable to a non-loopback host without the caller saying so explicitly" — but `local_base_url` (or `local_api_base` for `lmstudio`/`vllm`/...) is exactly that knob, unguarded.
- Trigger: `PAA_MODELS__LOCAL_BASE_URL=http://192.168.0.123:1234` (a plausible "LM Studio on the desktop box" configuration) or `LOCAL_API_BASE` pointed at a remote host.
- Expected: either the locality change is disclosed (an escalation-grade audit event, or at minimum a loud startup warning), or non-loopback LOCAL endpoints are refused.
- Actual: prompts, plans and coder context go to the remote host as plain HTTP while every audit record says `leaves_machine: false` and tier LOCAL.
- Impact: the privacy boundary the whole module is built around (ADR-0015) can be crossed silently by configuration; evidence cannot distinguish "local" from "LAN/remote" served.
- Recommended fix: at provider construction, warn (or refuse under a policy flag) when a LOCAL-tier provider's host is not loopback; alternatively disclose the base host in `describe()` and in the doctor output.
- Missing test: no test exercises a LOCAL provider with a non-loopback base URL; a wiring test asserting a warning (or refusal) would have caught it.

### [F-13-07] `MODEL_ESCALATED` is written before the frontier call even when the call fails pre-egress (e.g. missing key), so the ledger can claim egress that never happened
- Severity: Low
- Confidence: confirmed
- Category: consistency
- Component: models/router
- Location: `src/paa/models/router.py:507-515` (record, then invoke); `src/paa/models/router.py:814-822` (write-before-call rationale); trigger condition at `anthropic_provider.py:132-154` (key check raises before any HTTP)
- Root cause: write-before-call is the right policy for egress *attempts* that time out or get 5xx (the docstring's case). But `_api_key()` for Anthropic/Gemini raises before any bytes are sent, and registry-level `ModelUnavailableError` (e.g. unreachable DNS on the first connect attempt) can also fail pre-egress; the event stands regardless, with `leaves_machine: true`.
- Trigger: escalation permitted, frontier configured, key absent (including the `.env` case of F-13-03) -> the frontier provider raises immediately.
- Expected: an audit record that says "egress was authorised and attempted" is fine; one that implies material left when it did not overstates the boundary crossing.
- Actual: the lineage permanently contains `MODEL_ESCALATED {leaves_machine: true, to_provider: anthropic}` with no follow-up event recording that the frontier call failed and nothing was sent. Usage counters (`escalations_into`, `router.py:705-706`) likewise count attempts, not egress.
- Impact: audit records can lie in the *safe* direction (over-reporting egress), which inflates privacy-incident review scope and makes "did material leave?" unanswerable from the ledger alone.
- Recommended fix: on a frontier-side `ModelUnavailableError`, append a small follow-up event (or a payload flag `egress_attempted: false`) — the write-before-call ordering need not change.
- Missing test: `tests/models/test_escalation_audit.py` covers the success and restart cases but never a frontier that fails before sending.

### [F-13-08] The ADR-0021 wall-clock bound is soft under httpx's per-phase timeout semantics, and a stuck provider holds a concurrency slot for the full budget
- Severity: Low
- Confidence: likely
- Category: performance / docs
- Component: models/_http
- Location: `src/paa/models/_http.py:375-380` (single float `timeout=min(effective_timeout, remaining)` — httpx applies it independently to connect/read/write/pool), `:248` (deadline `timeout * max_attempts`); `docs/adr/0021-transport-retry.md:59-68` ("the worst case is `request_timeout_seconds * (max_transport_retries + 1)`"); interaction with `router.py:913` (semaphore wraps the whole call incl. retries)
- Root cause: httpx's single-value timeout bounds each phase separately, so one attempt can take up to ~4x the nominal per-attempt timeout (slow connect *and* slow read); the deadline is only checked between attempts, never within one. Connect and read timeouts are not distinguished (no separate connect budget), and there is no read-stall watchdog — none is needed today because no provider implements incremental streaming (the only `stream` is the base non-streaming default, `src/paa/models/base.py:1275-1293`), but nothing documents that reliance.
- Trigger: a server that accepts connections slowly and then stalls.
- Expected: ADR-0021's stated worst case (360 s with defaults).
- Actual: worst case can exceed the stated bound within a single attempt; meanwhile with `max_concurrent_streams=2`, two stuck calls monopolise all model capacity for the full budget.
- Impact: bounded but under-specified latency; the concurrency cap amplifies stalls into head-of-line blocking. Cancellation itself propagates correctly (verified: no `except Exception` catches `CancelledError`).
- Recommended fix: pass `httpx.Timeout(connect=..., read=..., write=..., pool=...)` with a connect bound well under the read budget; state the per-phase semantics in ADR-0021.
- Missing test: a test asserting the deadline is respected when a *single* attempt phases slowly (needs a real-socket or phase-aware transport double).

### [F-13-09] `additionalProperties: false` is only enforced when `properties` is non-empty
- Severity: Low
- Confidence: confirmed
- Category: correctness
- Component: models/base
- Location: `src/paa/models/base.py:1274` (`if schema.get("additionalProperties") is False:`)
- Root cause: the guard on `properties` means `{"type": "object", "additionalProperties": false}` (no declared properties — "no properties allowed" in JSON Schema) validates as if unconstrained, since the per-name loop is what reports unexpected properties.
- Trigger: a schema forbidding all extra properties without declaring any; e.g. an output contract "object with nothing but these fields" written the minimal way.
- Expected: any property present is unexpected.
- Actual: silently accepted; the response passes validation that the caller's contract intended to fail.
- Impact: small (the runtime's own schemas declare properties), but this is the validator that gates model output, and the module's rule is that unsupported keywords are *ignored, never guessed* — this one is claimed as supported ("`additionalProperties` (boolean form)", `src/paa/models/base.py:591`) yet half-implemented.
- Recommended fix: run the unexpected-property check whenever `additionalProperties is False`, using `properties` only as the allow-list.
- Missing test: `tests/models/test_model_errors.py` has no case for `additionalProperties: false` without `properties`.

### [F-13-10] The echo provider is reachable in production routing with no guard, warning, or doctor visibility
- Severity: Low
- Confidence: confirmed
- Category: ux / operations
- Component: models/__init__, cli
- Location: `src/paa/models/__init__.py:134-139` (echo built as the local tier from settings); `src/paa/config.py:636` (`local_provider` accepts `"echo"`); `src/paa/cli/main.py:606-609` (doctor shows only the router *class name*) and `:639-669` (doctor reports the *chat* model, not the router's tiers)
- Root cause: echo is a first-class registry row by design (offline operation, documented in `echo_provider.py:1-18` and `docs/modules/models.md`), and echo cannot drive a plan (known gap). But nothing distinguishes a deliberate offline deployment from a machine that will "reason" in sha256 digests: no startup warning when `local_provider == "echo"` outside tests, no doctor row naming `local`/`frontier` provider, model, or tier, and `describe()` is never rendered by the CLI.
- Trigger: `PAA_MODELS__LOCAL_PROVIDER=echo` left over from an offline experiment.
- Expected: at minimum, `paa doctor` reports the router's local/frontier provider+model+tier and flags echo; ideally the agent path warns once.
- Actual: doctor's model rows cover only the chat seam; the runtime's actual inference backend is invisible.
- Impact: low operational surprise risk rather than a correctness defect (the orchestrator's plans fail loudly enough); the audit question "can echo leak into production routing?" answers "yes, by config, undetected".
- Recommended fix: add doctor rows from `rt.model_router.describe()` and a one-line warning when the local tier is echo in a run path.
- Missing test: none needed beyond a doctor-snapshot test once the rows exist.

### [F-13-11] `AnthropicProvider.complete()` with a `json_schema` returns empty text instead of the structured answer
- Severity: Nit
- Confidence: confirmed
- Category: correctness
- Component: models/anthropic_provider
- Location: `src/paa/models/anthropic_provider.py:150-155` (attaches the tool) and `:393-399`/`:317-320` (text extracted from `type: "text"` blocks only; a `tool_use` response yields `""`)
- Root cause: `complete()` attaches the forced tool when a schema is present but parses the reply as plain text; with `tool_choice` pinned, the answer arrives as a `tool_use` block and `_extract_text` returns `""`. No in-repo caller uses this combination (`Router.complete` passes `schema=None`), but it is public API.
- Trigger: `await provider.complete(request.with_schema(schema))`.
- Expected: either return the tool input (or raise), never a silent empty success.
- Actual: `CompletionResponse(text="", finish_reason="tool_use")`.
- Impact: a footgun for future callers; the truncation heuristic (`src/paa/models/base.py:754-761`) does not flag it.
- Recommended fix: in `complete()`, when a `tool_use` block for `_STRUCTURED_TOOL` is present, render its input as JSON text (or document and assert the combination unsupported).

### [F-13-12] Router healthcheck docstring claims hosted healthchecks issue "an authenticated HTTP GET"; Anthropic and Gemini do not touch the network
- Severity: Nit
- Confidence: confirmed
- Category: docs
- Component: models/router
- Location: `src/paa/models/router.py:297-303` vs `src/paa/models/anthropic_provider.py:287-305` and `src/paa/models/gemini_provider.py:201-210`
- Root cause: the docstring describes the OpenAI-compatible provider's probe; the two bespoke frontier providers deliberately do credential-presence-only checks (their own docstrings explain why). The lock-down probe guarantee still holds (no network either way), but the stated mechanism is wrong for the default escalation provider (`anthropic`).
- Trigger: reading `EscalatingModelRouter.healthcheck`'s contract.
- Expected/Actual: doc drift only; behaviour is safe (under LOCKDOWN nothing is probed).
- Impact: operator mental-model error; a deployment could conclude frontier reachability is verified by `paa doctor`-adjacent checks when only key presence is.
- Recommended fix: one sentence — "probe mechanism is provider-specific: GET for OpenAI-compatible, credential-presence for Anthropic/Gemini".

### [F-13-13] The transport-retryable classification is duplicated at the memory-creator layer, stacking a second retry budget on top of the provider's
- Severity: Improvement
- Confidence: confirmed
- Category: consistency / performance
- Component: memory/creator (consumer of models)
- Location: `src/paa/memory/creator.py:1007-1015` (`_is_transient` re-encodes 408/429/>=500 + timeouts) and `:1017-1042` (bounded retries on top)
- Root cause: ADR-0021's retryable set now lives in two places: `_http.py:40` (provider transport loop) and the creator's `_is_transient`. The creator's retry fires only after the provider has already spent its own transport budget (3 attempts by default), so a 429 storm costs up to 9 requests per signal extraction, and the two classifications can drift (the creator's copy already omits e.g. any future status nuance).
- Trigger: repeated 429/5xx during LLM fact extraction.
- Expected: one policy, one budget.
- Actual: same classification, two implementations, multiplicative budgets (backoffs are small, so cost is latency, not outages).
- Impact: none today beyond latency/redundancy; drift risk is the real cost.
- Recommended fix: expose the classification from `paa.models._http` (e.g. a helper or a marker on `ModelUnavailableError`) and import it.

### [F-13-14] Key-redaction tests only use an `sk-`-shaped key, so the generic-pattern pass masks what the literal-`secrets` pass does
- Severity: Improvement (testing)
- Confidence: confirmed
- Category: testing
- Component: tests/models
- Location: `tests/models/conftest.py:19-21` (`FAKE_KEY = "sk-test-..."` matches `_SECRET_PATTERNS[0]`, `src/paa/models/base.py:259`); assertions at `tests/models/conftest.py:133-142`
- Root cause: a Google-shaped key (`AIza...`, no `sk-`/`Bearer`/`api_key=` affix) survives `redact()`'s generic patterns only because each provider passes `secrets=(api_key,)` (`anthropic_provider.py:302`, `gemini_provider.py:148`, `openai_compatible_provider.py:122`). Every redaction test uses `FAKE_KEY`, so a regression that drops the literal pass would still pass the suite for Gemini/Anthropic-shaped keys.
- Trigger: refactoring `_post_json`'s `secrets` plumbing.
- Expected: the suite distinguishes pattern-based from literal-based scrubbing.
- Actual: only pattern-based scrubbing is pinned.
- Impact: latent regression risk on the single most important safety property.
- Recommended fix: parametrise `assert_no_key_leak` tests with a non-`sk-` key (and add one Anthropic test with an `sk-ant-` key).

## Tests inspected

All under `tests/models/` (14 files, 4,684 LOC). Read in part or full: `conftest.py` (96, full), `test_http_retry.py` (622, header + responders + test bodies at :146-200, :234-340, :425-500, :557-622), `test_key_secrecy.py` (376, full), `test_escalation_audit.py` (414, :120-363 + index), `test_router_lockdown.py` (336, :262-337 + index), `test_model_errors.py` (1170, :150-509 + index), `test_gemini.py` (153, :25-153), `test_openai_platforms.py` (164, index), `test_registry.py` (169, index incl. `TestApiKeyResolution`), `test_settings_resolution.py` (249, index), `test_router_policy.py` (364, index), `test_router_concurrency.py` (300, index), `test_backward_compat.py` (142, index), `test_streaming.py` (37, index).

Strengths (verified, not assumed): retryable class, both `Retry-After` forms, and budget pinned individually against real request bytes (`test_http_retry.py`); key secrecy asserted against `str(error)`, details, **exception chain and rendered traceback** (`test_key_secrecy.py:307-346`); escalation audit pinned for write-before-call, restart, unattributed, no-ledger, and no-lineage-read (`test_escalation_audit.py`); `MalformedSchemaError` pinned as non-routable on *both* `complete_structured` implementations with a "no request was made" assertion (`test_model_errors.py:444-504`).

Gaps recorded as findings: no Anthropic body-temperature/repair-turn tests (F-13-01, F-13-02); no `.env`-only key test for non-openai kinds (F-13-03); no route-path test for the constructed permission mode (F-13-04); no consumer test for usage counters (F-13-05); no non-loopback-local test (F-13-06); no frontier-pre-egress-failure audit test (F-13-07); no `additionalProperties:false`-without-`properties` case (F-13-09); no non-`sk-`-shaped key redaction test (F-13-14). Provider-specific suites are asymmetric: Gemini and OpenAI-family have request-shape suites; Ollama and Anthropic do not (Ollama is covered only as the retry-loop carrier).

## Conclusions

- The core contracts are genuinely strong, and the module's own documented invariants are enforced where they claim to be: redaction at the error-construction boundary (verified end-to-end into the ledger payload and traceback), a narrow, budgeted transport-retry class inside the provider (router sees one error; `MODEL_ESCALATED` payloads unchanged per ADR-0021), escalation recorded before the frontier call with a restart-safe discriminator, LOCKDOWN honoured on the local-only path and in the healthcheck, `MalformedSchemaError` deliberately kept off the escalation path on both `complete_structured` implementations, and clean three-way failure classification (unavailable vs structured-invalid vs malformed-schema) with no conflation found at the models layer.
- The defects found are concentrated in two asymmetries the "do not assume symmetric wrappers" instruction predicted: the Anthropic provider diverges from the deterministic-temperature contract (F-13-01, the one High) and from the repair-loop contract (F-13-02); and the `.env` key workflow from ADR-0020 is implemented for one provider kind only while the doctor reports it working (F-13-03). Both are exactly the class of bug the existing test style (request-shape assertions against `MockTransport`) catches cheaply.
- Two auditability gaps matter for the privacy story rather than correctness: usage/attribution data is collected and never recorded anywhere (F-13-05), and LOCAL-ness is configuration-declared rather than verified (F-13-06). Together they mean the ledger answers "did a *frontier* escalation happen?" reliably, but not "which backend actually served this, and was 'local' actually local?".
- The invariant "a transport retry is not a new reasoning attempt" holds: transport retries live inside `_post_json`, never increment `ProviderUsage.calls`, and never enter the ledger; the structured-repair `attempts` count is reasoning-only. The one caveat is the creator-layer second retry budget (F-13-13), which is a distinct policy decision, not a conflation.

## Unresolved concerns (for the orchestrator)

1. **Chat bypasses the router entirely** (`src/paa/chat/loop.py:402-414`): `ChatSettings.model` resolves to a bare registry provider with no escalation policy, no `MODEL_ESCALATED` audit, and no tier disclosure; a hosted chat model sends the conversation off-machine with no locality record. The chat facade carries a `permission_mode` (`chat/loop.py:487-493`) but never consults it for the model call. Cross-module (chat owner + models); possibly deliberate for the chat product, but it is the one remaining inference path with no privacy audit trail.
2. **`build_provider(settings.model)` in chat passes `settings=None`** (`chat/loop.py:412`), so timeout/retry knobs silently default (120 s / 2 / 2) instead of reading `ModelSettings` — worth the chat owner's attention.
1. **Chat bypasses the router entirely** (`src/paa/chat/loop.py:377-389`): `ChatSettings.model` resolves to a bare registry provider with no escalation policy, no `MODEL_ESCALATED` audit, and no tier disclosure; a hosted chat model sends the conversation off-machine with no locality record. The chat facade carries a `permission_mode` (`chat/loop.py:462-468`) but never consults it for the model call. Cross-module (chat owner + models); possibly deliberate for the chat product, but it is the one remaining inference path with no privacy audit trail.
2. **`build_provider(settings.model)` in chat passes `settings=None`** (`chat/loop.py:387`), so timeout/retry knobs silently default (120 s / 2 / 2) instead of reading `ModelSettings` — worth the chat owner's attention.
3. **200-with-error-body edge case**: providers treat a 200 lacking `choices`/`message`/`candidates` as `ModelUnavailableError` (verified per provider), which escalates; a *content-filter* block (Gemini `promptFeedback.blockReason`) is therefore indistinguishable from an outage in the audit trail. Judged acceptable; flagging for the ledger/events owner.
4. **Gemini `responseSchema` projection drops `anyOf`/`const`/`minItems`/`minimum`/`maxLength` etc.** (`gemini_provider.py:62-64, 217-251`): correctness is preserved by client-side validation, but every schema using those keywords costs at least one guaranteed-failed frontier round-trip before the repair loop. Documented behaviour; a performance/UX note for the models owner.
5. **Whether `_route` should hard-fail when `append()` raises** (ledger DB down aborts escalation before the frontier call, `router.py:863`): fail-closed is defensible for an audited boundary, but nothing documents the availability consequence.
6. **Non-streaming everywhere**: `max_concurrent_streams` guards model calls, but no provider streams incrementally (`src/paa/models/base.py:1275-1293` is the only `stream`); the semaphore's name and RFC 6.2 rationale promise streaming that does not exist. Roadmap-level; no defect today.
