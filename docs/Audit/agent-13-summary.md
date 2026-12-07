# Agent 13 Audit Summary — Model Providers, Router, Escalation & Retries

**Full report:** `agents/agent-13-models.md` (37,015 bytes) · **Skill:** `skills/agent-13-models/SKILL.md`

## Scope
Audit provider registry, routing, local-vs-hosted behavior, escalation, transport retries, structured-output validation, usage accounting, and fallback honesty.

## Assigned primary scope
- src/paa/models/ (embeddings.py is agent-10's primary)
- src/paa/coder/model_adapter.py
- tests/models/

## Files reviewed (report lists ~27 referenced entries; exact list in full report)

## Findings summary
**Total: 14** — Medium: 5, Low: 4, Nit: 2, Improvement: 2, High: 1

## Key findings
- **F-13-01** — Anthropic provider silently drops `temperature=0.0`, so every escalated call samples at the server default (1.0)
- **F-13-02** — Anthropic `complete_structured` "repair" loop re-sends the byte-identical request — no error feedback, no repair turn
- **F-13-03** — ADR-0020 `.env` key resolution is not honoured by the Anthropic and Gemini providers (and two auxiliary paths), while `paa doctor` reports such keys as "set"
- **F-13-04** — Router ignores the permission mode it was constructed with when *routing*; entry points default to `ASK`
- **F-13-05** — Usage accounting dead-ends: per-provider counters and `CompletionResponse.to_payload()` have no consumers, and nothing records which backend served a call
- **F-13-06** — LOCAL tier locality is declared, never verified: a non-loopback `local_base_url`/`local_api_base` lets reasoning material leave the machine with no `MODEL_ESCALATED` record
- **F-13-07** — `MODEL_ESCALATED` is written before the frontier call even when the call fails pre-egress (e.g. missing key), so the ledger can claim egress that never happened
- **F-13-08** — The ADR-0021 wall-clock bound is soft under httpx's per-phase timeout semantics, and a stuck provider holds a concurrency slot for the full budget
- **F-13-09** — `additionalProperties: false` is only enforced when `properties` is non-empty
- **F-13-10** — The echo provider is reachable in production routing with no guard, warning, or doctor visibility
- **F-13-11** — `AnthropicProvider.complete()` with a `json_schema` returns empty text instead of the structured answer
- **F-13-12** — Router healthcheck docstring claims hosted healthchecks issue "an authenticated HTTP GET"; Anthropic and Gemini do not touch the network

## Tests inspected
All under `tests/models/` (14 files, 4,684 LOC). Read in part or full: `conftest.py` (96, full), `test_http_retry.py` (622, header + responders + test bodies at :146-200, :234-340, :425-500, :557-622), `test_key_secrecy.py` (376, full), `test_escalation_audit.py` (414, :120-363 + index), `test_router_lockdown.py` (336, :262-337 + index), `test_model_errors.py` (1170, :150-509 + index), `test_gemini.py` (153, :25-153), `test_openai_platforms.py` (164, index), `test_registry.py` (169, index incl. `TestApiKeyResolution`), `test_settings_resolution.py` (249, index), `test_router_policy.py` (364, index), `test_router_concurrency.py` (300, index), `test_backward_compat.py` (142, index), `test_streaming.py` (37, index).

Strengths (verified, not assumed): retryable class, both `Retry-After` forms...

## Conclusions
- The core contracts are genuinely strong, and the module's own documented invariants are enforced where they claim to be: redaction at the error-construction boundary (verified end-to-end into the ledger payload and traceback), a narrow, budgeted transport-retry class inside the provider (router sees one error; `MODEL_ESCALATED` payloads unchanged per ADR-0021), escalation recorded before the frontier call with a restart-safe discriminator, LOCKDOWN honoured on the local-only path and in the healthcheck, `MalformedSchemaError` deliberately kept off the escalation path on both `complete_structured` implementations, and clean three-way failure classification (unavailable vs structured-invalid vs malformed-schema) with no conflation found at the models layer.
- The defects found are concentrated in two asymmetries the "do not assume symmetric wrappers" instruction predicted: the Anthropic provider diverges from the deterministic-temperature contract (F-13-01, the one High) and from the repair-loop contract (F-13-02); and the `.env` key workflow from ADR-0020 is implemented for one provider kind only while the doctor reports it working (F-13-03). Both are exactly the class of bug the existing test style (request-shape assertions against `MockTransport`) catches cheaply.
- Two auditability gaps matter for the privacy story rather than correctness: usage/attribution data is collected and never recorded anywhere (F-13-05), and LOCAL-ness is configuration-declared rather than verifi...
