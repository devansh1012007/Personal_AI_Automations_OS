# WS-1 — policy: D3 reorder + D4 widenings (P2-6) — DONE

commit `bb1eb77` · files: `src/paa/agents/policy.py`, `tests/agents/test_policy.py`

## What changed
1. **D3 (reorder):** `PolicyRiskAgent.handle`'s checks tuple now runs `_check_lockdown` BEFORE `_check_permissions`. The air-gap refusal ("egress/external-write requested under LOCKDOWN") is the reason a LOCKDOWN plan that declares an ungranted permission sees — the true one — instead of the permissions bookkeeping. The strict `xfail` that pinned the proposed reorder since W2-FIX-03 is retired (marker removed, test now green); the sibling test that pinned the OLD reason now pins the NEW one, docstrings recording the D3 history.
2. **D4 (widenings):** three of the plan's four widened (the fourth — `rm` flag spellings — was already covered by the w1_a06 cluster regex, verified by the `_COVERED` commands `-rfv`/`-rv`/trailing `-rf`):
   - `git push -f` short flag anywhere in the argv: `\bgit\s+push\s+(?:\S+\s+)*-f\b|\bgit\s+push\s+.*--force\b`
   - schema-qualified delete: `\bDELETE\s+FROM\s+[\w.]+\s*(;|\n|$)` (public.users, staging.public.orders)
   - bare TRUNCATE: `\bTRUNCATE\s+(?:TABLE\s+)?\w+`
   False-block rate: to be measured on the P3 run (the D4 caveat, recorded in the pattern-table comment).

## Evidence
- **Fail-first (natural RED):** `pytest tests/agents/test_policy.py -k "air_gap or inventory or covered or exactly_one"` → 8 FAILED pre-fix: the air-gap reason assertion (`- egress/... + permissions not granted in LOCKDOWN`), 3× `test_the_pattern_refuses_the_command_that_trips_it` (table truncation / force push / unqualified delete), 3× `test_the_pattern_raises_the_risk_outside_safe`, `test_the_inventory_is_complete`, `test_each_command_trips_exactly_one_pattern`.
- **Post-fix:** `pytest tests/agents/test_policy.py -q` → all green (72+72 dots); adjacent suites `tests/agents/ tests/adversarial/ tests/mcp_server/test_policy_profile_refusal.py tests/models/test_router_lockdown.py` → **323 passed in 3.99s**; `tests/skills/test_mcp.py` green in the combined run (its LOCKDOWN/PERM_NET_EGRESS tests are adapter-grant tests, unaffected by the reorder — verified).
- `ruff check src/paa/agents/policy.py tests/agents/test_policy.py` → All checks passed; `mypy src/paa/agents/policy.py` → Success (1 source file).
- `EXPECTED_PATTERN_COUNT` stays 9 — rows widened in place, none added; the inventory sweep and one-command-one-pattern checks force every widened string to still have exactly the cases that trip it and only it.

## Golden-test note (plan acceptance "golden tests updated for the reordered refusal")
The old reason appears in exactly ONE live test (test_policy.py:170 — updated); the other occurrences in the tree are historical campaign reports (docs/agent-ops/*, read-only by the run-trail rule). No golden fixture in tests/attest or tests/ledger pins the LOCKDOWN permissions reason (grep verified).
