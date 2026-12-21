# CODE_MAP anchor re-pin investigation — W0-INV-01 — B2 (Wave 1 recon)

ORCH-DIGEST:START
status: DONE
task: B2-investigation (CODE_MAP anchor re-pin fix map)
confidence: high
files_changed: 1 (this report only; read-only elsewhere)
commits: none — read-only
tests: `.venv/bin/python scripts/verify_code_map_refs.py` -> exit 1, 15 broken (baseline reproduced); semantic sweep script (read-only python) -> 222 raw flags, 7 real drift rows reconciled by hand
needs_followup: B2 implementer must re-pin ALL of rows 7 & 38 (not just the 15 the script flags); 6 further rows (5, 6, 8, 17, 39, 49) carry script-invisible drift — operator decision whether Wave 1 fixes them too; verifier not wired into CI (finding, operator decision)
contracts_changed: none
ownership_violations: 0
digest_lines: 10
ORCH-DIGEST:END

## Verification of the claim

- [RAN `git branch --show-current` -> `ops/20261221-completion`] — correct branch; read-only posture maintained (only this file written).
- [RAN `.venv/bin/python scripts/verify_code_map_refs.py` -> exit 1, **15 broken reference(s)**] — exactly the 00-mission baseline. Composition (reconciled by hand, [VERIFIED scripts/verify_code_map_refs.py:102-119]): the script checks BOTH endpoints of every ref, and for a single `:N` token start==end, so **each broken single ref emits 2 findings**. The 15 = 7 distinct tokens: row 7 `orchestrator.py` :1303 (×2), :1603 (×2), :2156 (×4 — the token appears twice in the row), :2278 (×2), :2300 (×2), :2435 (×2); row 38 `models/base.py` :856-862 (×1 — range endpoint 856 blank, 862 non-blank). Textual edits needed to green the script: **8** (5 singles + :2156 twice + 1 range).
- [RAN `git show 886cee83 --stat` -> commit records: "docs/agent-ops/CODE_MAP.md line anchors predate the review-fix insertions (15 stale refs; verifier output lists them; re-pin next session)"] — cause as recorded.
- Root cause verified precisely: the last commits that pinned each row vs. the only source change after them:
  - Row 7 pinned at `74d2460f` ("refresh CODE_MAP for wave 2", 2026-12-20T18:09:33Z) — [RAN `git log -S 'Adapter registry (W2)' --oneline -- docs/agent-ops/CODE_MAP.md` -> `74d2460f`]. Only `3222df41` touched orchestrator.py afterwards [RAN `git log --oneline 74d2460f..HEAD -- src/paa/agents/orchestrator.py` -> `3222df41` only], inserting **+14 lines** at 4 spots (import `PackageTrustBoundary` after old :36; `package_trust_boundary` ctor param after old :247; 11-line `__init__` comment+assignment after old :271; `package_trust=` dispatch arg after old :856) [VERIFIED `git diff 74d2460f..HEAD -- src/paa/agents/orchestrator.py`, 4 hunks].
  - Row 38 pinned at `587697fa` (only commit touching row 38; re-wrote the models entry) — [VERIFIED `git show 587697fa -- docs/agent-ops/CODE_MAP.md`]. Only `3222df41` touched base.py afterwards, +4/-1 lines (the byte-accurate caps fix inside `validate_blocks` at old :546: `len(block.encoded)` -> `len(block.encoded.encode("utf-8"))` + 3 comment lines) [VERIFIED `git diff 587697fa..HEAD -- src/paa/models/base.py`] → **net +3 shift for every base.py ref past :546**.
- At the pin commits the anchors were true (spot-verified): [RAN `git show 74d2460f:src/paa/agents/orchestrator.py | sed -n '1603p;2156p;2278p;2300p;2435p'` -> `def _child_task_prompt...` / `def _journaled_spend_enforcement...` / `ADAPTER_NOT_REGISTERED = ...` / `def _delegated_domain_digest...` / `def _child_terminal_fate(`] — except :1303 (see "pre-existing off-by-one" below).

## Root cause / design

Insertion-only review fixes (`3222df41`) after the map's last refresh; nothing was deleted, so every construct past an insertion point shifted by a constant. Because the verifier only tests "line exists and is not blank", a shifted anchor usually still lands on *some* non-blank line and passes. Consequence: **the script's 15 findings are the visible tip — the entire row 7 (46 refs) and the >:546 half of row 38 are stale**, all by constant shifts that I verified construct-by-construct with `rg` + Read:

- Row 7 shift zones (old → new): refs > old :856 → **+14**; old :272–:856 → +13; old :248–:271 → +2; old :37–:247 → +1.
- Row 38: refs > old :546 → **+3**; refs ≤ :545 unchanged.

## Changes / findings

### A. The exact fix map for the 15 script-flagged anchors (B2's minimum scope)

| # | Map row | File | Old ref | New ref | Text at the new line (read, quoted) | Verification |
|---|---|---|---|---|---|---|
| 1 | 7 | src/paa/agents/orchestrator.py | :1303 (1 occurrence; inside "per-correlation budget ledger (:1285-1306, `BudgetLedger` at :1303)") | **:1318** | `ledger = BudgetLedger(total_steps=seed.budget)` | [VERIFIED orchestrator.py:1318]. See note N1. |
| 2 | 7 | " | :1603 (1 occ.) | :1617 | `    def _child_task_prompt(payload: dict[str, Any]) -> str:` | [VERIFIED orchestrator.py:1617] |
| 3 | 7 | " | :2156 (2 occs.) | :2170 | `def _journaled_spend_enforcement(mandate: DispatchMandate, harness_kind: str) -> str:` | [VERIFIED orchestrator.py:2170] — both textual occurrences in row 7 must be edited |
| 4 | 7 | " | :2278 (1 occ.) | :2292 | `ADAPTER_NOT_REGISTERED = "ADAPTER_NOT_REGISTERED"` | [VERIFIED orchestrator.py:2292] |
| 5 | 7 | " | :2300 (1 occ.) | :2314 | `def _delegated_domain_digest(domains: list[str]) -> str:` | [VERIFIED orchestrator.py:2314] |
| 6 | 7 | " | :2435 (1 occ.) | :2449 | `def _child_terminal_fate(` | [VERIFIED orchestrator.py:2449] |
| 7 | 38 | src/paa/models/base.py | :856-862 (1 occ.; "0=unreported convention :856-862") | :859-865 | 859 `prompt_tokens: int = Field(default=0, ge=0)` … 865 `tool_calls: tuple[ToolCall, ...] = ()` — the CompletionResponse field block whose `default=0` embodies the convention (the convention's prose is the class docstring :838-841: "Token counts are ``0`` when a provider does not report them") | [VERIFIED base.py:835-865] |

**N1 (read, not merely re-numbered):** mechanical +14 of :1303 = :1317 = `if ledger is None:` — a line that says nothing about `BudgetLedger`. The pin was *already* off-by-one at the pinning commit: at 74d2460f the construction `ledger = BudgetLedger(total_steps=seed.budget)` sat at :1304 while the row said :1303 [VERIFIED `git show 74d2460f:...| sed -n '1303p;1304p'`]; the row's own origin (commit 199698c4, "(:1280-1301, `BudgetLedger` at :1299)") pointed at the construction line [VERIFIED `git show 199698c4:src/paa/agents/orchestrator.py | sed -n '1299p'` -> `ledger = BudgetLedger(total_steps=seed.budget)`]. Recommended: `:1318` (construction). Alternative if the implementer prefers the import: :1314 `from paa.agents.budget import BudgetLedger`. Do **not** use :1317.

### B. Full re-pin for row 7 — every anchor is stale, not just the flagged ones

Cause: +14 shift for refs past old :856. All new positions verified (def/class positions via `rg -n "def <name>|class <name>"`, range endpoints read via Read/sed; constructs and current lines listed under "Verification").

| Claim in row 7 (abridged) | Old | New |
|---|---|---|
| `mediate_delegation` | (:751-956) | (:764-970) — def at 764, `graph.release(edge)` at 970 |
| required caps `_AGENT_REQUIRED_CAPABILITIES` | (:78-83) | (:79-84) — constant at 79, `}` at 84 |
| fan-out slot reserved before dispatch gate | (:840-843) | (:853-856) — comment 853, `slot_reserved = True` 856 |
| released on every terminal path in the finally | (:941-952) | (:955-966) |
| REFUSED emit | (:858-884) | (:872-898) — `await self.emit(` 872 |
| ASSIGNED emit | (:886-928) | (:900-942) — `EventType.SUBAGENT_DISPATCH_ASSIGNED` 901 |
| harness-kind branch routes through adapter registry | (:924-935) | (:938-949) — comment 938, `)` 949 |
| `register_adapter_factory` | :1410 | :1424 |
| `_adapter_factory_for` | :1436 | :1450 |
| `register_adapter` | :1456 | :1470 |
| `_build_adapter_registry` | :1493 | :1507 |
| `_adapter_for` | :1543 | :1557 |
| `_release_env_for` | :1568 | :1582 |
| `_child_workspace_of` | :1587 | :1601 |
| `_child_task_prompt` | :1603 | :1617 |
| `_invoke_external_child` | :1618 | :1632 |
| `_emit_child_terminal` | :1841 | :1855 |
| `_invoke_internal_child` | :1912 | :1926 |
| per-correlation budget ledger | (:1285-1306, `BudgetLedger` at :1303) | (:1299-1320, `BudgetLedger` at :1318) — `def _budget_ledger_for` 1299, `return ledger` 1320 |
| auto-manifest for unmanifested agents | (:349-368) | (:351-370) — `else:` 351, `version="1",` 370 |
| dispatch-authority tail | (:1239-1383) | (:1253-1397) |
| `_init_dispatch_lineage_state` | (:1239-1258) | (:1253-1272) |
| `_dispatch_mandate_seed` | (:1260-1283) | (:1274-1297) |
| `_dispatch_mandate` | (:1308-1383) | (:1322-1397) |
| class-tail decision note | (:1384-1391) | (:1398-1405) — the "This block sits at the class tail on purpose" comment |
| `_PersistedMandate` | (:2046-2068) | (:2060-2082) — class 2060, `session_id: str | None` 2082 |
| `_int_field` | :2071 | :2085 |
| `_profile_write_ceiling` | :2079 | :2093 |
| `_expressed_parent_domains` | :2090 | :2104 |
| `_expressed_parent_capabilities` | :2107 | :2121 |
| `_delegated_domains_expressed` | :2121 | :2135 |
| `_exercised_child_authority` | :2128 (2 occs.) | :2142 (both) |
| `_journaled_spend_enforcement` | :2156 (2 occs.) | :2170 (both) |
| `_persisted_dispatch_mandate` | :2180 | :2194 |
| `ADAPTER_NOT_REGISTERED` | :2278 | :2292 |
| `_delegated_domain_digest` | :2300 | :2314 |
| `_manifest_digest` | :2315 | :2329 |
| `_external_child_sandbox` | :2393 | :2407 |
| `_UnregisteredAdapter` | :2413 | :2427 |
| `_child_terminal_fate` | :2435 | :2449 |
| `_child_agent_result` | :2472 | :2486 |
| `_internal_agent_result` | :2512 | :2526 |
| `_internal_adapter_factory` | :2352 | :2366 |

### C. Full re-pin for row 38 (models/base.py) — +3 for every ref past old :546

| Claim | Old | New | Verification |
|---|---|---|---|
| `ModelTier` LOCAL/FRONTIER | (:456-468) | **unchanged** (:456-468) | class at 456 [VERIFIED registry of `class ModelTier(enum.IntEnum)` -> 456]; below the :546 insertion |
| `MAX_BLOCKS_PER_REQUEST` / `MAX_TOTAL_ENCODED_BYTES` / `validate_blocks` | :485 / :494 / :497 | **unchanged** | [VERIFIED base.py:485, :494, :497] — all below the insertion |
| `Message` blocks tail | (:559-708) | (:562-711) | class 562; 711 = `return cls(role=role, content="\n".join(texts), blocks=blocks)` |
| `CompletionRequest` | (:711-791) | (:714-794) | class 714 |
| `ToolCall` | (:795-829) | (:798-832) | class 798 |
| `CompletionResponse` | (:832-938) | (:835-941) | class 835; 941 = `return data` |
| 0=unreported convention | (:856-862) | (:859-865) | fields, see table A |
| `TurnUsage` honest None | (:941-1027) | (:944-1030) | class 944 |
| `StructuredTurn` | (:1030-1082) | (:1033-1085) | class 1033 |
| `describe()` | (:1675-1682) | (:1678-1685) | def 1678 |
| stream default fake | (:1655-1673) | (:1658-1676) | def 1658 |
| adapter_blocks refs (:107-161, :164-201, :236-251, :267-274) | — | **unchanged** | [VERIFIED adapter_blocks.py:107 (decorator over class at 108), :164, :236, :267]; file untouched since its pin [RAN `git log --oneline b733f857..HEAD -- src/paa/models/adapter_blocks.py` -> empty] |

### D. Semantic drift the script cannot catch — other rows (task 3 sweep)

Method: a read-only Python sweep that pairs each `:N` with the nearest preceding backticked identifier and checks the cited line for it, over all 57 map lines [RAN sweep -> 222 raw flags], then hand-reconciliation of every flag with `rg`/Read. False positives (range-end lines legitimately not containing the name) were discarded; the real drift:

| Row / file | Cited | Actual (verified) | Evidence |
|---|---|---|---|
| 5 — dispatch.py, `package-trust (:1135-1194)` | :1135-1194 | :1131-1203 (gate-10 comment block through `return None`) | [VERIFIED dispatch.py:1131-1203] |
| 5 — `_envelope_refusal` | :1197-1230 | :1206-1239 | [VERIFIED dispatch.py:1206] |
| 5 — `_delegation_shape_refusal` | :1234-1288 | :1243-1297 | [VERIFIED dispatch.py:1243] |
| 5 — `_intersect_bound` | :1291-1297 | :1300-1306 | [VERIFIED dispatch.py:1300-1306, `return min(first, second)` at 1306] |
| 5 — `_assignment` | :1300-1388 | :1309-1397 | [VERIFIED dispatch.py:1309; file ends 1397] |
| 6 — manifest.py, WS3 package binding fields | :119-126 | :120-128 | [VERIFIED manifest.py:120-128]; :119 = `spend_cap` — off-by-one at pinning |
| 6 — manifest.py, hex-sha256 shape check | :190-201 | :184-195 | [VERIFIED manifest.py:184-195]; :190 lands mid-comment, :201 in `SubagentRegistry`'s docstring — wrong at pinning (manifest.py unchanged since 5dbbc91d, the row's pin era) |
| 8 — agents/base.py, "`Agent.run` enforces the context deadline" | :355-368 | :374-387 | [VERIFIED base.py:354 (def run), :374 ("message deadline already passed"), :384-387 (context deadline check)]; :355-368 is the *permission* check — wrong at pinning (file untouched since 2026-12-13) |
| 17 — rpc_host.py, `_require_token` -32006 | :2302-2315 | :2327-2340 | [VERIFIED rpc_host.py:2327-2340] |
| 39 — router.py, decision order | :585-628 | the ordered decisions now run inside `_route` (:614+; order rationale comments :626-631) | [VERIFIED router.py:585 = `return result` (tail of the previous method), :614 = `async def _route`, :626-631] |
| 39 — router.py, MODEL_ESCALATED before frontier call | :856-1017 | :922-1084 (`_record_escalation`; the `EventType.MODEL_ESCALATED` write at :1051) | [VERIFIED router.py:922, :1051] |
| 49 — harness.py, T1/T2/T3 vocabulary | :66 | :69-72 (`#: (ADR-0060)` comment + `_EVIDENCE_TIER_CAPS`) | [VERIFIED harness.py:66 = `_MAX_TASK_PROMPT_CHARS = 4000`, :69-72] |
| 49 — harness.py, `HarnessBinding` | :234-360 | :270-503 | [VERIFIED harness.py:270 = `class HarnessBinding:`; next top-level `FAKE_ALPHA` at 505] |
| 49 — harness.py, `verify_installed_version` | :368-424 | :403-458 | [VERIFIED harness.py:403; next method `ensure_facts_verified` at 461] |
| 49 — harness.py, `HARNESS_FACTS_UNVERIFIED` | :426-443 | :461-478 (raise string at :473) | [VERIFIED harness.py:461, :473] |
| 49 — harness.py, vendor rows claude-code/codex/opencode | :507-594 | :542-633 (`CLAUDE_CODE` 542, `CODEX` 574, `OPENCODE` 609) | [VERIFIED harness.py:542/574/609] |
| 49 — harness.py, static registry | :599-605 | :634-641 (`_REGISTRY`) | [VERIFIED harness.py:634] |

Rows that came through the sweep clean (start-anchor construct present at the cited line, modulo decorator-line anchoring style): 5's remaining refs (:159-174 … :935-1194 start, :604-921, :558-601 etc.), 9 (mandate.py), 10, 11, 16, 18-23, 24-30 (marketplace — clean), 34, 35-37, 41, 42, 46-48, 50, 51, 55-57. Honest limitation: the heuristic cannot catch a cited line that happens to contain the identifier for the wrong reason; hand-re-reeding at edit time remains mandatory (AGENTS.md:488-504 house rule). No CODE_MAP row cites `src/paa/runtime.py` or skills modules, so nothing to sweep there.

### E. Verifier audit (task 2)

What `scripts/verify_code_map_refs.py` checks [VERIFIED whole file, :1-139]: per map line, it walks backticked paths (`_PATH_RE`, :45) and the `:N`/`:N-M` refs that follow on the same line; each ref's path is resolved repo-relative or under `src/paa/` (`_resolve`, :48-59); a single `:N` must land on an existing, **non-blank** line; a range `:N-M` must have both endpoints existing and non-blank with `N <= M` (`_check_range`, :102-119). Numeric tokens with no resolvable path before them are treated as prose and skipped (:90-94).

What it deliberately cannot check: that the line holds the construct the row names; interior lines of ranges; a ref that drifted onto another non-blank line — i.e. "wrong without being broken" (AGENTS.md:500-503). Quirk found: for single refs it checks start and end even when equal, so each broken single ref is reported twice (7 tokens → 15 findings) [VERIFIED :113 `for number in (start, end)`].

CI wiring: **not wired** [RAN `rg -n "verify_code_map_refs|CODE_MAP" .github/` -> no matches; repo-wide matches are only docs/agent-ops run-trail files and the script itself]. It is also absent from `tests/conventions/` [RAN rg over tests/conventions -> no references].

Evaluation (my recommendation, operator decides):
- Wiring into CI = one line in the ci.yml gate command block (commands at ci.yml:498-543 per CODE_MAP row 55). Cost is trivial, but it would convert a campaign run-artifact into a permanently maintained contract and would start failing the moment any future PR shifts cited lines — exactly the rot the docs lock *deliberately* tolerates for `docs/agent-ops/` ("a reference was true when it was written and is allowed to have rotted since", AGENTS.md:495-498). A `tests/conventions/test_code_map_refs.py` home has the same problem plus it would make pytest enforce a run-trail doc.
- Recommended posture: keep it a **script gate run at wave boundaries** — it is already listed in 00-mission's gate commands — and record the CI question as an operator decision. If the operator does want permanence, the honest route is first deciding CODE_MAP's status (living map vs archived run trail), because the two imply opposite wiring.

### F. WRITE-SET and acceptance criteria for the Wave-1 implementer

- **WRITE-SET: `docs/agent-ops/CODE_MAP.md` alone** (single row-edit pass; matches the brief's expectation). Nothing else needs to change for the script to pass.
- Acceptance criteria:
  1. [RAN `.venv/bin/python scripts/verify_code_map_refs.py` -> `verify_code_map_refs: every reference verifies` (exit 0)].
  2. Every changed anchor re-READ at its new line and the line holds the construct the row names (house rule AGENTS.md:488-504; tables B/C give the verified new lines — but re-read at edit time anyway).
  3. Row 7 and row 38 are re-pinned in full (tables B/C), not just the 8 textual spots that unblock the script — otherwise the map stays ~45 refs wrong-but-passing, which is precisely the drift class the audit flagged.
  4. Optional (orchestrator's call, same write-set): fix the six drifted rows D — at minimum rows 5 and 49, whose cited lines point at entirely different constructs today.
- Sequencing note: B2 should land *before* any Wave-2 work that will edit orchestrator.py (C1's `package_trust_boundary` seam lives exactly in the region these anchors describe); every line of drift added afterwards compounds the map.

## Long-run test (Source/Load/Hostile/Operability/Reversal)

- Source: anchors rot from insertion-only review fixes (+14/+3 verified); the fix is mechanical only because nothing was deleted — a deletion would need construct re-location, which tables B/C already do via `rg`-verified def/class lines.
- Load: 100x concurrent doc edits — irrelevant; the map is single-writer (hotspot list, 00-mission) and the verifier is pure text processing, deterministic, no state.
- Hostile input: the verifier's regexes take any file content; a CODE_MAP row with no resolvable path skips refs honestly (:90-94); range with N>M or end beyond EOF is reported (:110-111). The residual hostile case — a ref onto a non-blank wrong line — is the human half (this report's tables D).
- Operability: rollback = revert the single CODE_MAP.md commit; the verifier re-runs in <1s; no migration. The script itself has no tests (out-of-scope note below).
- Reversal: if B2's re-pin is reverted, `.venv/bin/python scripts/verify_code_map_refs.py` returns to 15 broken — the acceptance test fails. If only the 8 textual spots are fixed (not the full rows), the script is green while ~45 anchors still cite wrong lines — that weaker outcome is detectable only by re-reading, which is why criterion 3 exists.

## Out-of-scope findings

- FINDING (for COMMS/orchestrator): `scripts/verify_code_map_refs.py` double-counts broken single refs (start==end checked twice) — cosmetic, reports 15 for 7 distinct broken tokens. Not fixed (read-only).
- FINDING: rows 5, 6, 8, 17, 39, 49 of CODE_MAP.md carry script-invisible semantic drift (table D). Fixing them is within the same file's write-set but exceeds B2's 15-anchor scope — orchestrator decision.
- FINDING: verifier not wired into CI nor tests/conventions (table E); operator decision on CODE_MAP's long-term status (living map vs archived trail) gates any wiring.
- Pre-existing pinning errors worth noting for the fixer: row 7's `BudgetLedger at :1303` was already off-by-one when pinned (construction was at :1304 at 74d2460f); row 6's :119-126/:190-201 and row 8's :355-368 were wrong at pinning time against unchanged files.
- COMMS: last line read at start = the WAVE-START DECISION line (2026-12-21T13:13:50Z); no lines appended by others since [VERIFIED COMMS.md:24].

## Report log
- Report file created early and appended-to per standing order 22; final write consolidated the working notes into this document. All commands run were scoped read-only (rg/sed/git show/log/diff, the verifier, a read-only Python sweep over the map). No source edits, no commits, no agent spawns, no CI runs, no index.lock encounters.
