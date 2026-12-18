# WS-5 — the per-run tool-call quota (P2-4) — DONE

commit `a32e5a6` · files: `ledger/mandate.py`, `recorder/core.py`, `recorder/proxy.py`, `cli/record.py` + 3 test files

## What changed
1. **Mandate vocabulary:** `Scope.tool_call_limit: int | None` (validated non-negative; `scope_payload` emits it golden-safe-additive exactly like `pipelines`; `explicit_mandate(tool_call_limit=...)`).
2. **Run policy:** `PolicySpec.tool_call_limit` — stamped additively into the run's recorded policy dict (the digest choke point covers it unchanged); `paa record run --tool-call-limit N`.
3. **Enforcement (the deterministic policy refusal):** `RecordProxy._handle_call` refuses the (N+1)th mediated call BEFORE the policy weighs it — the quota is the run's budget, not a command judgement. Ledger record: a `policy_denied` event (resolution `denied_quota`, decision `QUOTA`, `limit` + `executed_calls` named, the profile/profile-digest stamp carried like every other denial), then `McpError(PERMISSION_DENIED)` with the named reason.
4. **Counting semantics:** counted against *executed* calls (a policy-denied attempt burns nothing); seeded from the run's own hash-chained record (`tool_result` events) so two proxies serving one run share the quota. Corrupt summary values refused loudly (`RecordError`).
5. **The plan's "optional cost ceiling" — disclosed, not landed:** no cost signal exists at the recorder seam to enforce a ceiling against (the harness's model spend is inside the harness, not mediated); a mandate field with no consumer is precisely the `budget` field's own audit finding ("emitted but no consumer"), and repeating it would be the sin the campaign closes. The token-cost enforcement precedent is the pipelines' `RunLimits.max_tokens` (rpc_host + compose wallet, already shipped). The mandate-side cost ceiling lands with P3's real run, when actual cost telemetry exists.

## Acceptance mapping
"quota tests refuse deterministically with a ledger record" — `test_the_call_after_the_limit_is_refused_with_a_ledger_record` + the zero-limit, shared-count, corrupt-summary, policy-denial-doesn't-burn cases.

## Evidence
- **Fail-first (stash-verified):** 8 RED / 4 pre-existing-green against BASE; 12/12 green after.
- Suites: `tests/recorder/ tests/ledger/test_mandate.py tests/api/test_mandate_api.py` → **162 passed**.
- ruff clean; mypy clean (4 source files).
