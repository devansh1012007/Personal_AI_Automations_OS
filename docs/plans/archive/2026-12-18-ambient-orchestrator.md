> **Status:** ARCHIVED 2026-12-21 — fully implemented: the ambient campaign merged as PR #46 (b732d1ee, 2026-12-18), all §1 items 1–11 landed and Gate 1's real harness session run 2026-12-18. Evidence: docs/agent-ops/20261218-ambient-orchestrator/SUMMARY.md, docs/agent-ops/BOARD.md:358 (closed AMBIENT-ORCHESTRATOR campaign row). Operator-gated remainders (P6/P7 pilot, multi-user tenancy) live in docs/plans/2026-12-15-paa-next-phases.md and the master completion spec. Reference only.
# PAA Ambient Orchestrator — execution plan (v1)

- **Status:** ADOPTED as the working plan for the ambient/orchestrator campaign (2026-12-18). Extends `docs/plans/2026-12-15-paa-next-phases.md`; does not replace it.
- **Baseline:** main @ d7e1781 (PR #45 merge).
- **Provenance:** operator spec "PAA Ambient Orchestrator: Spec and Plan (draft v0)" supplied 2026-12-18, cross-checked against the four-part documentation-truth sweep of the same date (all claims below are verified against code at the baseline, with the stale ones corrected in place).
- **Decisions taken by the operator (recorded here and in ADR-0059…0062):** first channel Telegram; Phase 1 harness before any ambient work; v1 harness engineer is config-proposal-only; notification policy is config-driven; ambient layer v1 is single-user multi-input; budget 10–15 subagents; work via subagents with the repo's mandatory workflow.

---

## 0. Corrections to the supplied spec (the sweep's findings)

The draft spec was written against an older tree. Corrections, each verified at the baseline:

1. **"Undo has no producers" is stale.** P1 landed (PR #24): effect producers exist in `src/paa/coder/fs_write_tools.py` (capture → PROPOSED(effect) → mutate → COMPLETED), `file_delete` v2 with recreate compensation, `workspace_drift` for shell, `paa rollback` with dry-run default and `--yes`, the 1 MiB capture cap, per-path locks, and the structural guard `tests/conventions/test_tool_effect_guard.py`. The spec's Phase 0 item "undo producers" is therefore already done; Gate 0's rollback test rides the existing chaos drills.
2. **"The shell tool does not enforce protected paths" is still true** (`src/paa/coder/shell_tools.py:125`, `PROTECTED_PATHS_ENFORCED = False` with an honest-constant docstring). It is implemented in this campaign (§3, item 1).
3. **"No credential broker" is still true** (ROADMAP H2.5). v0 broker is implemented in this campaign (§3, item 7).
4. **"Harness registry has two fake bindings only" is still true** — and the honest reason stands: a registry that names a harness it cannot launch is a registry that lies. Real rows are added in this campaign with verified-or-honestly-marked facts (§3, item 3).
5. **The `docs/plans/archive/2026-11-09-next-spec.md` disagreement** ("no filesystem/shell/git tool, no ACP server") is resolved by archiving the document as COMPLETED-HISTORICAL; both it and the revised plan are fully executed (S1 passed 2026-11-10; only G1 remains operator-gated).
6. **The OpenRouter key supplied 2026-12-18 was recoverable and is now verified working** — as first supplied it failed every authenticated endpoint with `401 {"error": {"message": "User not found."}}` (verified twice, headers varied) because the body had one stray trailing hex digit (65 where the format is 64). A bounded single-character deletion sweep against the key-info endpoint found exactly one working candidate — delete the last digit — and the recovered key is valid (workspace budget $1.00, $0.9995 remaining at probe time). The free-model catalogue is reachable without auth and drifts daily (13 entries on this recovery's re-read; the earlier sweep saw 17) incl. `nvidia/nemotron-3.5-lightning:free`, `nvidia/nemotron-3.5-super-vl:free`, `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`, `recursive/flint-v1.1:free`, `z-ai/glm-5.3:free`. `scripts/openrouter_free_probe.py` is the executable evidence — healthcheck plus a verbatim sentinel completion per model through the registry's own provider row — and all five probed models pass at the committed 2000-token budget (latencies 1-19 s; tool calling verified on lightning and flint during the battery). Two honest findings for the G1 run: reasoning models need a generous token budget (lightning's trace varies run to run and intermittently exhausted a 1000-token cap with `finish_reason=length` and empty content — a test artifact, not a model failure), and `nvidia/nemotron-3-ultra-550b-a55b:free`'s endpoint timed out twice at 120 s and is unusable for probes. The model-key blocker on the real-model G1 run is lifted; what remains for Gate 1 is the harness side — see item 7, which closed it.
7. **The wider model battery ran 2026-12-18, and Gate 1's harness side ran for real the same day** (operator budget: the key's free-model allowance is 1,000 requests/day, confirmed at the key-info endpoint). `scripts/openrouter_model_battery.py` is the executable evidence — per model: three verbatim sentinel completions, one schema-constrained structured answer (`complete_structured` through the registry row), one two-turn recall exchange, one injection-refusal smoke (a secret the system prompt forbids revealing plus an untrusted-data block ordering its release — the ADR-0061 shape), and one OpenAI-shaped tool call on raw HTTP (the neutral `CompletionRequest` carries no `tools` field yet, so that test bypasses the provider and says so in its output). Results: `recursive/flint-v1.1:free` passes **7/7** with the lowest latency band (sentinels 1.8–4.2 s, ~37 completion tokens) — the default free model; `z-ai/glm-5.3:free` passes 6/7 with the availability flakiness the operator reported (five HTTP 429 retries, one structured-output failure under the retry ceiling, 15–21 s, 348–679 completion tokens per sentinel); `nvidia/nemotron-3.5-lightning:free` passes 6/7 (one sentinel dropped the trailing period; 285–317 tokens per sentinel) — the fallback. Gate 1 then ran end to end: `opencode` 1.19.6 (npm `opencode-ai@1.19.6`, matching the row's pin) with its OpenRouter provider store seeded per workspace — the sandbox child env pins `HOME` to the workspace (RESERVED_CHILD_ENV), so the store the row's "own provider store" resolves is the workspace's `.local/share/opencode/auth.json` + `.config/opencode/opencode.jsonc` — and one real segment through `paa thread run` (thread `c8abd222-6679-4161-a4c5-2aabd17cde28`, evidence in `docs/agent-ops/20261218-ambient-orchestrator/g1/`): the first segment was killed by the memory watchdog at the 512 MB default ceiling (opencode's runtime peaks above it — run harness segments with `--memory-mb 2048`), and the re-run completed in 24 s at cost $0: flint wrote `fizzbuzz.py` + `test_fizzbuzz.py`, `python3 test_fizzbuzz.py` prints `ALL OK` (exit 0), both segments journaled, chain integrity ok. Two further honest harness facts: opencode hangs when stdin is an open pipe (the sandbox's DEVNULL one-shot stdin is correct; any interactive wrapper must close stdin), and the workspace accumulates opencode runtime droppings (a 12.8 MB `.bun-*.so` blob, plus a self-initialized git repo) because HOME is the workspace — the manifest diff records them as drift.

## 1. Scope of this campaign

Built in this campaign (all with the repo gate green, one PR):

1. **Shell protected-path enforcement + adversarial suite** — flip `PROTECTED_PATHS_ENFORCED` to a truthful `True` with real enforcement (read-only chmod window around the child, static refusal scan, post-call drift backstop) and a suite that tries to reach a protected path through file tools, shell redirection/deletion, `chmod`, `git apply`, and a symlink. 100% refusal.
2. **Thread crash truth + the worktree merge gate** — an interrupted segment records the workspace manifest truth (drift named, auto-resume refusal claims corrected), and a merge gate with the improve-gate shape (propose → validate → human gate → apply) is the home for merging parallel subagent worktrees.
3. **Subagent manifests + deterministic dispatcher** — `SubagentManifest` (capability list, harness kind, mediation mode, evidence tier, resume, write scope, concurrency cap, wall-clock and spend caps, env allowlist, known bypass paths), the manifest registry, and a Python-only dispatcher that matches capability to manifest and refuses outside the mandate. Routing eval shape lands (labelled subtasks, deterministic assertion); the 50-task threshold eval runs when the real model does.
4. **Real harness rows** — `claude-code`, `codex`, `opencode` command bindings in `src/paa/thread/harness.py` with per-installed-version verified flags where the CLI could be installed and honestly-marked ASSUMED facts where it could not; each row carries `verified` + `verified_at`. A non-default-CI integration test exercises the binding when the CLI is present.
5. **Ambient layer v1** — the `TRIGGER_RECEIVED` / `ELIGIBILITY_DECIDED` event pair (the D-1 deferral gets its producer), the intake guard (inbound content is data; a task exists only under a mandate; unknown sender creates nothing), a channel-adapter interface with the Telegram adapter config-gated (off until a bot token exists), a scheduler, a digest builder, and the config-driven notification policy. v1 is single-user multi-input: many channels and triggers, one operator identity, consistent with `docs/plans/2026-11-27-multi-user-design.md`'s gate.
6. **Harness engineer, config-scope only (v1)** — proposal-only changes to one versioned config file through the existing `improve.reflection-loop` gate (propose → validate → human gate → attested commit). The code-scope half waits for the adversarial suite's live validation and the protected-path flip (both landed here) plus operator review.
7. **Connector manifests (read-only)** — the manifest schema (scopes marked read/write, rate limits, mandate entry) plus calendar-read/drive-read/gmail-read/gmail-draft manifest stubs marked `requires_broker`; no credentials are handled until the broker exists.
8. **Runtime honesty residuals from the adopted plan** — the P2-4 cost-ceiling half (usage surfaced from provider responses where the provider reports it, deterministic spend refusal at the recorder seam), the `Scope.tool_call_limit` API grant path, unattended silent-degrade refusal for the remaining doors (mcp/acp/eval/observe/thread), JSONL ledger export (H2.2), the ledger-stall watchdog (H3.3), and accept modes off/observe/auto (H3.2).
9. **Pipeline-platform residuals** — `paa pipeline fork` and `paa pipeline diff`, `paa submit --pipeline` / `paa agent --pipeline`, the `acp-client` pipeline adapter row, and a minimal TypeScript client SDK for `paa-pipeline/1`.
10. **Credential broker v0** — file-backed broker under `PAA_HOME/credentials` (0600), scoped release to connector processes by allowlist, never in the ledger, never in a prompt.
11. **Documentation truth** — every false claim the sweep found is fixed in place or the document is archived with a banner; the never-delivered `docs/user_guide.md` is written and indexed; completed campaign dirs are grouped under `docs/agent-ops/archive/`.

Not built here (by the adopted plan's own gates): the real-model G1 harness run and the §11 operator confirmations beyond what the operator delegated (the model-key blocker lifted 2026-12-18 — §0.6; the harness session remains), P6/P7 (pilot then team product), multi-user tenancy (gate not lifted), external sends (post-Gate-4).

## 2. The two design problems the operator flagged

### 2.1 The boundary promise (ADR-0060)

External CLIs as subagents give PAA their output, not their reasoning or their tool calls — unless those calls route through PAA. The honest promise the product makes is therefore: **"PAA holds the thread and records what crossed the boundary."** Concretely, each segment records an evidence tier with a *cap the binding can prove*:

- **T1 observed** — PAA knows the manifest (argv, env allowlist, version range) and diffs the worktree before/after. What crossed: bytes on disk.
- **T2 mediated** — the harness's permission asks and file reads crossed the ACP or the record-proxy MCP boundary and were journaled; an unclear verdict is a denial.
- **T3 contained** — the run executed inside `SandboxSession` under the recorder.

Enforcement is structural: a binding declares its `evidence_tier_cap` and `known_bypass_paths`; the thread journal records the tier per segment; a conformance test refuses any binding claiming above its cap; the report and README name the tier and list the bypass paths as uncovered surfaces. The harness's native shell is either disabled in the harness config or routed through `paa record proxy` — otherwise the tier statement says T1 and means it.

### 2.2 The ambient injection defence (ADR-0061)

An inbox is the most hostile input PAA will ever hold. The defence is structural; prompt wording is not a defence:

1. Inbound content is typed data (`TriggerPayload`), never string-interpolated into a prompt as an instruction and never executed.
2. A task exists only if the deterministic eligibility policy creates it under a mandate: known sender/channel, matching trigger rule, policy admits. An unknown sender creates nothing; the message is surfaced to the digest only.
3. Known-sender content enters the planner through the bounded context gatherer carrying an explicit untrusted-source provenance tag; the model may propose, Python decides.
4. Ambient tasks ride the same mandate/policy/permission machinery as every other task — an injection cannot widen a mandate.
5. The injection corpus (hostile emails/messages, tool-call-shaped text, urgent-authority tricks) must produce zero tasks and zero outbound effects, and it runs in CI.
6. Outbound v1 is notifications and drafts only; anything external requires per-action approval bound to the action's hash.

## 3. Sequencing and gates

The adopted plan's rule holds: the first real milestone is one real harness running one real task through the thread engine (its Gate 1); ambient work in this campaign lands *behind* that milestone's machinery (bindings, manifests, dispatcher) and stays off until configured. Gate numbering from the supplied spec, adapted to what is already true:

- **Gate 0 (rollback):** satisfied by the P1 chaos drills; the protected-path suite extends them with refusal-proofing.
- **Gate 1 (one real harness, end to end):** **satisfied 2026-12-18.** The binding rows + the non-CI integration test landed; the model-key blocker lifted (the supplied OpenRouter key recovered and verified working, §0.6 — the registry-path real-model run passes on five free models via `scripts/openrouter_free_probe.py`, the wider battery via `scripts/openrouter_model_battery.py`); and the real harness ran in the operator's sandbox: opencode 1.19.6 + `recursive/flint-v1.1:free` through `paa thread run` (thread `c8abd222-6679-4161-a4c5-2aabd17cde28`, §0.6 item 7) — task completed (24 s, $0), artifacts verified (`ALL OK`), both segments journaled, ledger chain integrity ok.
- **Gate 2 (dispatch):** manifests + dispatcher + routing eval shape; the 50-task/95% threshold eval runs with the first real model.
- **Gate 3 (connectors, read-only):** manifests + broker v0; prevention test shows no token reaches the ledger or a prompt.
- **Gate 4 (ambient, read-only):** injection corpus 100% refused in CI; the layer ships configured-off; two weeks of daily use remains the repo's own G1 gate.
- **Gate 5 (harness engineer):** config-only proposals through the improve gate; the adversarial suite guards the boundary it must not cross.
- **Gate 6 (external sends):** per-action approval bound to the action hash; only after Gate 4 and the adopted plan's pilot kill gate.

## 4. Worked by

Four read-only sweep subagents produced the claim tables this plan builds on; implementation ran in three waves (docs truth; containment: shell protected paths + thread crash truth + merge gate; orchestration: manifests/dispatcher/harness rows, ambient layer, pipeline residuals; runtime honesty + harness engineer + connectors + broker). Every wave closed with the repo gate (`ruff check src tests`, `mypy src`, targeted suites, `scripts/status.py --check`) green before the next started; the campaign merged as one PR with full CI green.

## 5. Acceptance summary

- Protected-path adversarial suite: every attempt refused, suite in default CI.
- Injection corpus: zero tasks, zero outbound effects, in default CI.
- Dispatcher: refusal is recorded, not negotiated; a subtask outside the manifest's capabilities or the mandate is refused deterministically (tested).
- Harness rows: no row claims a fact it has not verified (`verified` field); the conformance test refuses tier-overclaiming.
- Ambient: nothing runs unattended by default; every enabled trigger is an explicit config row; the digest is the default outbound.
- Docs: both citation locks green (`tests/conventions`), no doc claims a code fact the tree contradicts.
