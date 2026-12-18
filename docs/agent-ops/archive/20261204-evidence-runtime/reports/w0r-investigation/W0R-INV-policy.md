<!-- ORCH-DIGEST:START -->
agent: W0R-INV-policy | domain: policy profiles (P0.4/T-005) + repo policy file (P1.2/T-013) | status: DONE
items: 7 verified claim-groups: 5 REPRODUCED-as-stated / 1 CONFIRMED-with-line-drift (cli/main.py init anchor) / 1 CORRECTED (stale-baseline fix options re-ranked) / 0 NOT-REPRODUCIBLE / 0 MISCLASSIFIED
proposed_tasks: 3 (SURFACE 1, DEEP 2)
top_risks: (1) POLICY_* payloads still lack profile/digest/target/source at HEAD and have no golden-payload test file — T-005 must add one, not extend an existing one; (2) TWO PermissionMode taxonomies exist (core/types.py:508 + coder/permissions.py:40) — a profile spec must map to BOTH or one seam stays toothless; (3) policy-decision records have no "capability/action"/"target" field anywhere in the pipeline, proxy, or MCP emitters
cross_domain_conflicts: none (cli/main.py is sole-writer per wave; T-005 insertion in the 1406-1454 block shifts no in-scope doc citation)
out_of_plan_discoveries: 4
confidence: high (every claim tagged with path:line at HEAD 574ed36; two RAN checks for greps/venv; no pytest run per orders)
last_comms_line_read: 2026-12-13T14:12:36Z (full COMMS read at 14:13Z; own START appended 14:13:29Z)
<!-- ORCH-DIGEST:END -->

# Investigation report — W0R-INV-policy — policy profiles (T-005) + repo policy file (T-013)

## 0. Scope and method

- Branch verified: [RAN `git branch --show-current` -> `evrt/w1r-reconcile-harden`; `git rev-parse HEAD` -> `574ed36b74a2afb850d9b53dc534ef8c05367998`; `git log --oneline -3` -> 574ed36 (plan doc) directly on top of d1772bd (merge PR #11)] — the brief's "code identical to d1772bd" holds: the only delta is the plan document itself.
- Method: read-only. Required-reading list consumed in order (§1). Then targeted Grep/Read over `src/paa`, `tests/`, `docs/` at HEAD; `python -c` introspection run against the repo venv with output to stdout only (no /tmp files needed, no repo writes). No test suite run (background pytest in progress; standing order 16).
- What I did NOT examine: runtime/container behavior (no docker), postgres-gated paths, TUI rendering, the full `tests/` tree beyond the policy/ledger-relevant subset, and `docs/Audit/*` line-citation drift beyond cli/main.py (that is W0R-INV-cli's hotspot input).
- Files read in full or in relevant part: `agents/policy.py` (574 lines, full), `core/types.py` (EventType/Permission/PermissionMode/_MODE_GRANTS/TERMINAL_EVENTS blocks), `pipelines/builtin.py` policy stage, `pipelines/base.py` capability machinery, `ledger/mandate.py`, `ledger/replay.py` (fold + phase map), `ledger/events.py` (envelope), `mcp/server.py` auth-refusal emitter, `recorder/{core,record,proxy}.py`, `coder/permissions.py`, `config.py` (PolicySettings + Settings), `cli/main.py` (registration block, mode verb, init), `tests/ledger/{test_replay,test_extension_events,test_coder_events,test_mandate}.py`, `tests/conventions/test_docs_references.py`, `docs/adr/0030` + `0046`, plan sections B/C/E/I/L, NPS 244–307, stale `reports/w0-investigation/INV-policy.md` (438 lines).

## 1. Required-reading consumption log

1. `templates/STANDING-ORDERS.md` — read in full. Binding rules applied: evidence tags on every claim; report-early (this file created at 14:13Z); COMMS ≤6 lines; no full suite.
2. `AGENTS.md` (920 lines) — read in full. Rules that bind T-005/T-013:
   - [VERIFIED AGENTS.md:88-93] Adding an `EventType` touches `core/types.py` (`EventType` + `TERMINAL_EVENTS` if terminal), `ledger/replay.py` (`_PHASE_MAP` or `_NO_PHASE_CHANGE`), and its emitter (`agents/orchestrator.py` lifecycle | `pipelines/builtin.py` extracted stages | `ledger/recovery.py` recovery | `models/router.py` MODEL_ESCALATED). Never append outside `ledger/store.py`.
   - [VERIFIED AGENTS.md:234-235] Payload hashing uses `ledger/events.py::canonical_json`; any serialization change is a data migration.
   - [VERIFIED AGENTS.md:97-102] Schema parity lock (`tests/storage/test_schema_parity.py`) — **not engaged** by T-005/T-013 as planned: the mandate precedent explicitly keeps authority records in ledger payloads, not columns [VERIFIED ledger/mandate.py:33-37 "the mandate travels in the ledger payload so the schema-parity lock is not engaged"].
3. `.opencode/skills/paa-ledger-event/SKILL.md` — read in full. Requirements T-005 inherits: forward-compat via payload `v` field (ADR-0046); additive optional fields only (old events replay identically); golden payload at v=1 (shape-checked, not event-sniffed); Hypothesis replay property in `tests/ledger/test_replay.py` must stay total; recovery test if an event can be left in-flight; update `docs/modules/ledger.md` (+ ADR if a deviation).
4. `.opencode/skills/paa-relational-schema/SKILL.md` — read in full. Conclusion: no constraint on T-005/T-013 (no SQL column, no migration, no LIKE pattern). Recorded as the reason this skill yields nothing rather than skipped silently.
5. Plan sections — §2 below.
6. `NEW_PRODUCT_SPEC.md` 244–272, 294–307 — §2 below.
7. Stale baseline `reports/w0-investigation/INV-policy.md` — §3 below (corrections).

## 2. Plan + spec facts (verbatim quotes)

### NPS P0.4 acceptance (NEW_PRODUCT_SPEC.md:244-260) — quoted

> #### P0.4 Policy profiles that map to actual enforcement
> Ship a small, understandable set of policy profiles:
> - `read_only`: no workspace writes, no shell mutation, no Git mutation.
> - `workspace_write`: allow workspace-scoped edits and tests; deny writes outside the workspace.
> - `ask_on_sensitive`: require a human decision for configured high-impact capabilities; unattended request remains denied.
> - `ci_verify_only`: no agent execution; verify bundle and policy only.
>
> Rules must map to specific tool calls and sandbox capabilities. A string label that does not map to enforcement is not a policy profile.
>
> Each policy decision includes:
> - rule/profile version and digest;
> - capability/action;
> - target resource/path;
> - decision and reason;
> - whether the decision came from a deterministic rule or human gate;
> - time and run correlation ID.

[VERIFIED NEW_PRODUCT_SPEC.md:244-260]

### NPS P1.2 (NEW_PRODUCT_SPEC.md:294-307) — quoted

> #### P1.2 Repository policy file
> Introduce a small, schema-validated `.paa/policy.yaml` or equivalent only after policy semantics stabilize. It should declare:
> - policy version;
> - allowed harness identities/versions;
> - required capture tier;
> - approved signer trust roots;
> - required tests and commands;
> - file/path exclusions;
> - approval requirements;
> - maximum run/resource budgets;
> - retention/export settings.
>
> The file cannot grant more authority than the local runtime or CI runner actually possesses. Unknown keys and unsupported capabilities must be refused, not ignored.

[VERIFIED NEW_PRODUCT_SPEC.md:294-307]

### Plan rows that own this investigation

- [VERIFIED plan §E line 73] T-005 write-set: `src/paa/ledger/profiles.py` (new), `core/types.py`, `config.py`, `cli/main.py` (sole writer); verified by "profile mapping tests + ledger golden tests"; risk "med (public vocabulary)".
- [VERIFIED plan §E line 81] T-013: `ledger/repo_policy.py` (new), `.paa/policy.*` schema; **DEFERRED until P0.4 stable + operator go-ahead**; W5 go-ahead given per COMMS WAVE-START line 29.
- [VERIFIED plan §I line 141] Edge case: "Profile string without enforcement → refuse (a label that doesn't map is not a profile — NPS:252)" — T-005.
- [VERIFIED plan §L Q11] P1.2 format decision (YAML vs JSON vs TOML) deferred to T-013; "ADR-0030 says no PyYAML" — verified accurate, see §4.6.
- [VERIFIED plan §L R3] Assumption "paa-record/1 additive pattern extends to POLICY_* fields" — status VERIFY-AT-T-005 → my verdict: **verified sound**, see §4.5 (the pattern has three landed precedents and one partial one: the MCP `POLICY_BLOCKED` payload already carries `v: 1` while the builtin `POLICY_*` payloads do not).

## 3. Stale baseline corrections (reports/w0-investigation/INV-policy.md vs HEAD 574ed36)

The 2026-12-04 baseline was written pre-audit-campaign (PRs #8–#11). Line numbers shifted; nothing material flipped. Itemized:

| Stale claim | HEAD state | Verdict |
|---|---|---|
| four profiles nowhere in src/ | still true (§4.1) | HOLDS |
| PermissionMode six modes at core/types.py:508-516 | unchanged [VERIFIED core/types.py:508-516] | HOLDS |
| `_MODE_GRANTS` at :536-554 | now :531-549 [VERIFIED core/types.py:531-549] | LINE-DRIFT |
| POLICY_* payloads at builtin.py:447-489 | now 448-464 / 493-504 / 521-536 (audit shifted +1..+47) [VERIFIED] | LINE-DRIFT, substance unchanged |
| `paa verify` registered at cli/main.py:1323 | now the `verify` command is registered at cli/main.py:1429 (`app.command(name="verify")(verify_command)`); the attest group at 1428 [VERIFIED cli/main.py:1428-1429] | LINE-DRIFT |
| `_check_permissions` at policy.py:193-211 | now :284-302 [VERIFIED agents/policy.py:284-302] | LINE-DRIFT |
| `_check_lockdown` :213-230 → now :304-321; `_check_irreversible` :232-239 → now :323-336; `_check_paths` :241-251 → now :338-358; `_needs_gate` :336-370 → now :487-539 [VERIFIED] | LINE-DRIFT |
| `mode` CLI verb :619-632 prints env var | now cli/main.py:725-738, same behavior (prints `PAA_POLICY__MODE=<X>` to set, refuses unknown with exit 1) [VERIFIED cli/main.py:725-738] | LINE-DRIFT, substance unchanged |
| verify_record never recomputes policy_digest [stale :759-837] | **still true at HEAD**: `verify_record` (record.py:759-837) checks schema/chain/sequence/summary chain_root + event count; it contains no `policy_digest` recomputation. T-002R (sibling domain) owns this change; my report only confirms the gap is still open. | HOLDS |
| no `.paa/`, no policy loader | still true (§4.6) | HOLDS |
| Fix Option A (profiles as data → new PermissionMode.READ_ONLY) | re-ranked — see §6. The stale option missed the **second taxonomy** (`coder/permissions.py`) and the recorder tail (`POLICY_MODES`); its recommendation remains directionally right but incomplete. | CORRECTED |

## 4. Per claim-group verification

### 4.1 Claim: "four profile names have zero enforcement points; `rg workspace_write|ask_on_sensitive|ci_verify_only src/` → 0 hits; no `paa profile` verb; no `ledger/profiles.py`"

- **Verdict: REPRODUCED exactly at HEAD.**
- [RAN Grep pattern `workspace_write|ask_on_sensitive|ci_verify_only` over `src/` → 0 matches, 0 files].
- [RAN Grep pattern `read_only` over `src/` → 18 matches in 9 files; classified: 12 = `read_only_mounts` (SandboxSpec field + consumers: sandbox/base.py:218, dryrun_backend.py:124, docker_backend.py:947, subprocess_backend.py:868-872,1108-1112, pipelines/sandboxed.py:292, marketplace/installer.py:359, skills/adapters/claw_hub.py:528), 4 = kuzu graph backend `read_only: bool` constructor param (storage/graph/kuzu_backend.py:165-246), 2 = substring hits inside `_is_thread_only_lineage` (ledger/recovery.py:801,1329 — "th`read_only`" inside `thread_only`)]. **Zero profile-vocabulary hits.** `read_only` is safe to bind as a profile name; the existing uses are disjoint concepts (sandbox mounts / DB mode) and no rename is needed.
- No `paa profile` verb: [RAN Grep `profile` over `src/paa/cli/main.py` → no command named profile; the file's only registration block is 1406-1454 and contains memory/chat/mcp/pipeline/observe/improve/attest/verify/record/eval/thread/acp/skills (§4.4)]. Also no profile verb in the sibling CLI modules that carry mode doors (`cli/coder.py:136`, `cli/pipeline.py:593`, `cli/acp.py:179` resolve `PermissionMode`/coder modes, none profile).
- No `ledger/profiles.py`: [RAN LS `src/paa/ledger/` → `__init__.py, events.py, mandate.py, recovery.py, replay.py, store.py` — 6 files, no profiles.py].
- What DOES exist is the `PermissionMode` taxonomy — §4.3.

### 4.2 Claim: "`POLICY_*` rows lack profile/digest/target/source (only `decision`/`reason`/`released_by` on the cleared path) [pipelines/builtin.py:448-460,497-533]"

- **Verdict: REPRODUCED; line numbers re-anchored.** Three emitters of `POLICY_*` ledger events exist; none carries profile/digest/target/capability:
  1. **Human-attested clearance** — [VERIFIED pipelines/builtin.py:448-464] payload `attested_clearance = {decision: "STATUS_APPROVED", reason: "human attestation granted", released_by: "human", gate: <discriminator>, risk_score?: <n>}` emitted as `POLICY_CLEARED` at :456-464. (The plan's cited range 448-460 covers dict+emit start; the emit completes at 464.)
  2. **Blocked** — [VERIFIED pipelines/builtin.py:487-505] `event = SECURITY_VIOLATION if verdict.get("anti_goal_match") else POLICY_BLOCKED`; payload `{decision: "STATUS_BLOCKED", reason: ..., **result.error}` at :497-501, emit :493-504.
  3. **Agent clearance** — [VERIFIED pipelines/builtin.py:521-536] payload `clearance = {decision: "STATUS_APPROVED", risk_score?: <n>}` (risk omitted entirely when unmeasured — "an unmeasured score is not a zero"), emit :529-536.
  4. (Gate-open path emits `AWAITING_HUMAN_ATTESTATION` via `self.gate(...)`, payload `{reason, risk_score?}` — [VERIFIED builtin.py:507-519]; not a POLICY_* event but part of the same decision record family.)
- **Missing per spec P0.4:254-260:** rule/profile version+digest — absent; capability/action — absent (not a structured field anywhere); target resource/path — absent (at best flattened into `reason` prose); deterministic-vs-human-gate — implicit only (`released_by: "human"` on one of three paths; no boolean).
- **Present at envelope level** (so T-005 does not need to duplicate them): [VERIFIED ledger/events.py:213 `correlation_id`, :226 `attempt`, :230 `recorded_at` (tz-aware-validated :235-237)] — covers spec's "time and run correlation ID".
- **Replay consumption is narrow and additive-safe:** [VERIFIED ledger/replay.py:156 `POLICY_CLEARED: TaskPhase.EXECUTING`, :162 `POLICY_BLOCKED: TaskPhase.BLOCKED`, :232-234 the projection match reads only `payload.get("decision")` and `payload.get("reason")`]. Adding payload fields requires **no replay change** (the fold ignores unknown keys); golden tests are the binding update.
- **Third emitter — the one the plan missed:** [VERIFIED mcp/server.py:693-718 `_journal_auth_refusal` appends `POLICY_BLOCKED` with payload `{v: 1, surface: "mcp", method: <str>, reason: <capped str>, authenticated: False}`, session_id=None, attempt=0]. Consequences for T-005: (a) a `v` field already exists on one POLICY_* payload but not the other two — the golden contract must reconcile this (either stamp `v: 1` on the builtin payloads too, or scope the golden to the builtin surface and pin the MCP payload separately); (b) any T-005 field that becomes *required* in a golden must be emitted at **all** emitters or be optional.
- **Adjacent decision records (not POLICY_* but part of the profile story):**
  - Proxy denial (record JSONL, not ledger): [VERIFIED recorder/proxy.py:416-441] `policy_denied` payload `{tool, decision, resolution, reason, rule, call_id}`; unattended ASK resolves to `denied_unattended` (:419-425) — this is the existing "unattended request remains denied" mechanism the spec's `ask_on_sensitive` references. It also lacks profile/digest/target.
  - Mandate events carry the policy version the P0.4 record wants, but only once per grant, not per decision: [VERIFIED ledger/mandate.py:206-227 `granted_payload` includes `v`(MANDATE_SCHEMA_VERSION=1, :72), `policy_version` (sha256, :224), `policy_label` (:225), `scope` (workspace/permission_mode/budget/pipelines, :160-171)].

### 4.3 Claim: "`PermissionMode` ... AUTO/ASK/SUPERVISED/LOCKDOWN/SAFE/HIGH_RISK + `_MODE_GRANTS` in `src/paa/core/types.py:508-548` — mode-keyed, NOT profile-keyed"

- **Verdict: REPRODUCED (block now spans 508–549).**
  - [VERIFIED core/types.py:488-505] `Permission` enum — 10 tokens: SANDBOX_RUN, WRITE_HOT, WRITE_COLD, NET_EGRESS, EXTERNAL_WRITE, FILE_DELETE, SCHEMA_MIGRATE, SECRET_READ, MODEL_ESCALATE, CROSS_SESSION_READ.
  - [VERIFIED core/types.py:508-516] `PermissionMode` — AUTO/ASK/SUPERVISED/LOCKDOWN/SAFE/HIGH_RISK; `.granted` property :518-521; `.grants()` :523-524.
  - [VERIFIED core/types.py:531-549] `_MODE_GRANTS` (Final dict): AUTO/ASK = all − SCHEMA_MIGRATE (:532-533); SUPERVISED = {SANDBOX_RUN, SECRET_READ, MODEL_ESCALATE, CROSS_SESSION_READ} (:534-541); LOCKDOWN = {SANDBOX_RUN} (:544); SAFE = all − {FILE_DELETE, SCHEMA_MIGRATE, EXTERNAL_WRITE} (:546-547); HIGH_RISK = all (:548).
  - **No mode denies workspace writes:** SAFE keeps WRITE_HOT/WRITE_COLD; even LOCKDOWN's single grant is SANDBOX_RUN but the *write* refusal under LOCKDOWN comes from the policy layer, not the grant matrix. This is the structural reason `read_only` cannot be spelled as any existing mode (matches stale baseline's finding; still true).
  - [VERIFIED core/types.py:471-480] `TERMINAL_EVENTS` includes POLICY_BLOCKED + SECURITY_VIOLATION (a new terminal profile-refusal event would have to join this set; an additive payload change does not).
- **Blast radius of touching this contract (grep + count):**
  - [RAN Grep `PermissionMode` over `src/` → 127 occurrences in 38 files]. Largest consumers: models/router.py (12), core/types.py (10), pipelines/conformance.py (9), coder/permissions.py (7), agents/policy.py (7), pipelines/packages.py (5), mcp/server.py (4).
  - [RAN Grep `PermissionMode` over `tests/` → 326 occurrences in 60+ files] — heavy in models/ tests (router_policy 19, router_lockdown 18), skills/test_usa.py (19), marketplace (24), coder (many).
  - [RAN Grep `_MODE_GRANTS` over `src/` → 3 hits, all core/types.py:521,524,531]. The matrix is consumed **only** through `.granted` / `.grants()`: [VERIFIED callers — chat/extensions.py:996, skills/adapters/mcp.py:645,914, skills/usa.py:209, skills/secrets.py:382, agents/base.py:285 (`AgentContext.grants`), :350 (`Agent.run` required-permission check), agents/policy.py:298 (`_check_permissions`), marketplace/installer.py:268].
  - **Critical discovery: a SECOND `PermissionMode` exists.** [VERIFIED coder/permissions.py:40-56] — `ASK/ACCEPT_EDITS/PLAN/BYPASS` (lowercase values), consumed by `ToolPermissionPolicy` (:227-305: deny > PLAN-mutating-refusal > allow > ask > mode default), re-exported by `paa.coder` (`coder/__init__.py:51,72`) and used by `cli/coder.py:46,136-140` (`paa agent --mode`), `cli/pipeline.py:579-593`, `cli/acp.py:166-179`. Same enum NAME, different vocabulary. The recorder has its own string copy: [VERIFIED recorder/core.py:86] `POLICY_MODES = ("ask", "accept_edits", "plan", "bypass")` validated in `PolicySpec.__post_init__` (:138-142) and echoed by `cli/record.py:149`.
  - Mode is also enforced outside the agent gate: model router starts at LOCKDOWN unless unconfigured ([VERIFIED models/router.py:216-219] and config.py:682 `escalation_forbidden_modes = (PermissionMode.LOCKDOWN,)`), MCP server refuses calls under LOCKDOWN ([VERIFIED mcp/server.py:816]), mandate refuses LOCKDOWN without explicit mandate ([VERIFIED ledger/mandate.py:255]).
  - **Design consequence:** a profile layer that only re-keys `core.PermissionMode` leaves the entire recorded-run surface (proxy + harness policy + `paa agent`) untouched — the proxy rebuilds its policy from the recorded `PolicySpec` mode string ([VERIFIED recorder/proxy.py:126-142 `policy_from_summary`, refuses a mode not in the vocabulary, "the summary is corrupt"]), so T-005 must define a profile→`POLICY_MODES`-string mapping too (e.g. `read_only`→`"plan"`, `ask_on_sensitive`→`"ask"`, `workspace_write`→`"accept_edits"` or `"ask"`+allow-rules, `ci_verify_only`→ no harness at all). §6.
- [VERIFIED cli/main.py:725-738] `paa mode` — the only system-mode door; prints `PAA_POLICY__MODE=<VALUE>`; unknown mode → exit 1. `PolicySettings.mode: PermissionMode = ASK` at [VERIFIED config.py:418-421]; `Settings.model_config` = `env_prefix="PAA_"`, `env_nested_delimiter="__"`, `env_file=".env"`, `extra="ignore"` [VERIFIED config.py:943-950] — so `PAA_POLICY__MODE` and a future `PAA_POLICY__PROFILE` are the natural env spellings.

### 4.4 Claim: cli/main.py registration block ~1406-1454; `init` pinned at file end ~1457-1464; docs/PINNED_ANCHORS citations

- **Verdict: REPRODUCED with line-drift on the init anchor.**
  - [VERIFIED cli/main.py:1406-1454] registration block exactly as claimed: `app.add_typer(memory_app, "memory")` :1406; chat/mcp/pipeline :1408-1410; `observe` :1415; `improve` :1423; `attest` :1428 + `verify` :1429; `record` :1434; `eval` :1438; `thread` :1442; `acp` :1447; `skills` :1454. File is 1502 lines.
  - [VERIFIED cli/main.py:1457-1465] the init-pin comment block ("defined here at the file's end and imported lazily so no line above it moves ... the conventions lock holds those citations"); [VERIFIED :1468-1497] `@app.command()` + `def init(`. The plan's "~1457-1464" pointed at the comment block; the function now sits at 1468.
  - **PINNED_ANCHORS contains NO cli/main.py entry** [VERIFIED tests/conventions/test_docs_references.py:131-174 — 15 entries over runtime.py, orchestrator.py, ledger/store.py, ledger/replay.py, context_agents.py, reasoning.py, agents/policy.py:242 ("async def handle(" — still accurate at HEAD, [VERIFIED agents/policy.py:242]), installer.py]. The nearest content pin to my domain is `policy.py:242`, which T-005 must not move (inserting profile checks *below* `handle` keeps it).
  - Citation surface (docs citing `cli/main.py:NNN`): [RAN rg -o "cli/main\.py:\d+" docs/ README.md AGENTS.md | per-file counts → docs/Audit/agent-17-cli-api-acp.md 15, docs/Audit/FINDINGS_REGISTER.md 13, docs/backend/overview.md 12, docs/modules/cli.md 10, docs/architecture/repository-map.md 9, docs/modules/pipelines.md 6, docs/README.md 6, docs/Audit/agent-24-vision-roadmap.md 6, docs/operations/deployment-and-runtime.md 3, + many agent-ops historical reports]. README.md and AGENTS.md: zero `cli/main.py:NNN` citations [RAN → no matches].
  - **T-005 insertion geometry:** every in-scope citation is to a line ≤ 1360 [RAN rg "cli/main\.py:1[4-9][0-9][0-9]" docs/ README.md AGENTS.md → only docs/plans (excluded from the lock) and the campaign plan cite 1400+]. Therefore adding a `profile_app` add_typer **inside the 1406-1454 block** (or immediately before the init comment at ~1455) shifts only `init` + the trailing `__main__` guard — zero mechanical citation churn. This is the correct insertion point; appending `init` must stay last (the file's own comment :1459-1461 states the rule).
  - **Pre-existing stale citation (out-of-plan finding #1):** [VERIFIED docs/modules/cli.md:78] "The door is registered at the end of `cli/main.py:1360` with a lazy import" — at HEAD the init registration is at :1468-1469 and line :1360 is `render_reports,` inside the `pipeline test` lazy import. Mechanically green (line exists, non-blank — the exact "wrong without being broken" blind spot the lock's docstring documents, test_docs_references.py:115-123). **Not mine to fix** (docs/modules/cli.md is outside my write-set); posted to COMMS as FINDING.

### 4.5 Ledger golden-test conventions (what "additive payload fields" requires)

- **There is no golden-payload test for POLICY_* events today.** [RAN ls tests/ledger/ → test_coder_events.py, test_extension_events.py, test_mandate.py, test_pipeline_package_events.py, test_recovery.py, test_recovery_tier_phantom_p009.py, test_replay.py, test_store.py, test_tier_replay_p009.py, test_coder_events... ] — golden files exist for the 8 coder types, 3 extension types, 2 pipeline-package types, and the 2 mandate types. `rg golden tests/ledger` hits only those four files. T-005 therefore **creates** `tests/ledger/test_policy_events.py` (name per convention `test_<family>_events.py`), it does not extend one.
- The house golden pattern (what the new file must follow): [VERIFIED tests/ledger/test_extension_events.py:46-114] a module-level `GOLDEN_PAYLOADS: dict[EventType, dict]` whose every entry carries `"v": 1`; `TestGoldenV1Payloads` asserts set-equality against the family's types, `v=1` presence, byte-stable field-for-field shape; comment states "a version bump requires updating these rows in the same commit (the ADR-0046 §Forward-compatibility tripwire)". Identical pattern in test_coder_events.py:49-179 (8 payloads, `test_eight_golden_payloads_are_pinned` :144) and test_pipeline_package_events.py:45-181, and mandate variant in test_mandate.py:136,166 ("golden dicts, field-for-field against ADR-0046", file docstring :6).
- **Hypothesis replay property:** [VERIFIED tests/ledger/test_replay.py:246-295] `test_replay_never_raises_on_any_ordering` — `st.lists(st.sampled_from([...]), min_size=1, max_size=25)`, `max_examples=150`, asserts replay returns a `TaskPhase` for any ordering. The strategy's list already contains POLICY_CLEARED (:254) — but via `make(cid, et, i+1)` with **empty payloads**, so payload-field additions cannot break it. If T-005 adds a **new EventType** (e.g. a PROFILE_* event), the file's own comment convention (:261-283, N2.1/ADR-0046 and W6/ADR-0050 precedents) requires adding it to this strategy list in the same commit.
- Current indirect POLICY_* payload pins (which T-005's additive fields must keep green — they use `**payload` spreads and `payload.get`, so additive fields are safe): [VERIFIED tests/ledger/test_replay.py:37 HAPPY_PATH `(POLICY_CLEARED, {"decision": "STATUS_APPROVED"})`, :113-120 block-terminal test; tests/ledger/test_recovery.py:75,1107; tests/pipelines/test_builtin.py:120; tests/agents/test_policy.py:1230,1271 (assert on emitted POLICY_CLEARED); tests/agents/test_orchestrator.py:1062; tests/integration/test_end_to_end.py:60,102,192].
- **ADR-0046 contract:** [VERIFIED docs/adr/0046-coder-event-forward-compatibility.md Decision section] payload versioning via `v`; readers branch on `v`; the golden tests pin the v1 shape; new vocabulary must not move phase nor enter TERMINAL_EVENTS unless terminal. paa-ledger-event SKILL adds: recovery test if the event can be left in-flight (POLICY_CLEARED is non-terminal and is exactly such an event — recovery already exercises it, tests/ledger/test_recovery.py:75).
- **Additive-fields checklist for T-005 (the concrete file/test set):**
  1. `src/paa/pipelines/builtin.py` — stamp `v`, `profile`, `profile_digest`, `target`, `source` on the three payloads (:448-464, :497-501, :521-533).
  2. `src/paa/mcp/server.py` — either add `profile` to the auth-refusal payload or pin its current minimal shape in its own golden block; must not break tests/mcp_server/conftest.py:90-95 (queries POLICY_BLOCKED rows).
  3. New `tests/ledger/test_policy_events.py` — golden v1 dicts for POLICY_CLEARED/POLICY_BLOCKED (+ SECURITY_VIOLATION if stamped).
  4. `tests/ledger/test_replay.py` — only if a new EventType is introduced (add to strategy).
  5. `docs/modules/ledger.md` + ADR if the profile-vocabulary decision is recorded as a deviation (it is: the spec's profile layer over an RFC-§9.1 mode taxonomy is exactly the kind of decision AGENTS.md:231-233 requires an ADR for).
- **No schema change, no canonical_json change** — payload hashing is content-agnostic (canonical_json at [VERIFIED ledger/events.py:41]); adding keys changes individual event hashes going forward but breaks no old event (hash chain is per-event over its own payload). R3 (plan §L) verdict: **sound**, with the MCP-payload caveat above.

### 4.6 T-013 preliminaries (repo policy file)

- **ADR-0030:** [VERIFIED docs/adr/0030-deployment-image-contract.md:82] "The parse is **dependency-free**. PyYAML is not a dependency of this project, and the [script ...]" — the ADR's stance: compose-file parsing was done with a hand-written reader *because* PyYAML is not a dependency. That reader is for one known file shape with heavy refusal rules (:439-447 refuses anchors, merge keys, custom tags) — a reminder that hand-rolling a YAML subset for a *security policy file* is possible but expensive and ADR-0030's refusal-set grows with every construct it must reject. The plan's "ADR-0030 says no PyYAML" is accurate in substance: no new dependency without a decision (plan §A constraints line 25).
- **tomllib availability:** [RAN `.venv/bin/python -c "import sys, tomllib; print(sys.version)"` → `3.12.16` + import OK]. stdlib TOML parser, read-only (no dumps) — adequate for a human-authored policy file that code only reads and hashes. AGENTS.md:9 pins Python ≥3.11 via 3.12 venv; tomllib is 3.11+ stdlib, so no floor bump.
- **config.py loading pattern to follow:** pydantic-settings `BaseSettings` with `SettingsConfigDict(env_prefix="PAA_", env_nested_delimiter="__", env_file=".env", extra="ignore")` [VERIFIED config.py:940-950]; nested settings are plain `BaseModel`s (e.g. `PolicySettings` :418-443 with `mode: PermissionMode`, thresholds as constrained `Probability` fields). For T-013 the analogous shape is a **strict pydantic model with `extra="forbid"`** (the refusal the spec demands) loaded via `tomllib.load` — NOT `extra="ignore"` like `Settings`, whose leniency is exactly what P1.2:307 forbids for the policy file. `dotenv_value`/`get_settings` caching (:1080-1120) is the house pattern for a cached loader.
- **`.paa/` existence:** [RAN `ls -la .paa` → "No such file or directory"]. [RAN Grep `policy\.yaml|\.paa/policy` over `src/` → 0 matches]. **MISSING, not defective** — matches the stale baseline and the spec's own gate ("only after policy semantics stabilize", :296); the W5 go-ahead in COMMS (line 29) un-gates the *work*, the format remains Q11.
- **Format recommendation (design input for Q11, decision is operator's):** TOML via `tomllib`. Rationale: stdlib (no new dependency — respects plan constraint + ADR-0030's stance), comments + ergonomics for a human-authored file (JSON has neither), and a parser that cannot be hostile-by-construct (YAML anchors/merge-keys/tags are exactly the refusal surface ADR-0030:439-447 had to hand-build). The spec says "`.paa/policy.yaml` or equivalent" (:296) — "or equivalent" admits TOML. Hash rule: digest = `sha256(canonical_json(normalized_dict))` reusing `ledger/events.py::canonical_json` so the file's identity composes with `policy_digest`/`policy_version` conventions ([VERIFIED recorder/record.py:145-155 `policy_digest`, mandate.py:279-282 `effective_policy_version`]).
- **Refusal semantics to pin (from P1.2:307 + plan §I):** unknown key → refuse (pydantic `extra="forbid"`); unsupported capability → refuse; `required_capture_tier` above the runtime's actual tier → refuse ("cannot grant more authority than the local runtime or CI runner actually possesses"); loader must **intersect** with `PolicySettings`/`PermissionMode`/mandate `Scope`, never widen (stale-baseline Option A schema remains the right shape; format field becomes TOML).

### 4.7 Design seam — where enforcement actually happens (the T-005 map input)

Every existing enforcement point, with its key and its profile-consumability:

| # | Enforcement point | path:line | Keyed on | Consumes a profile how |
|---|---|---|---|---|
| 1 | Plan-level permission subset check | [VERIFIED agents/policy.py:284-302] (`_check_permissions`; unknown permission refused :291-296) | `ctx.grants(p)` → `PermissionMode.grants` | **Directly** — profile supplies/restricts the granted set |
| 2 | LOCKDOWN air-gap | [VERIFIED agents/policy.py:304-321] (`_NET_PATTERNS` :107-109 + declared NET_EGRESS/EXTERNAL_WRITE refusal) | `ctx.permission_mode is LOCKDOWN` | Profile must either select LOCKDOWN or carry its own net rule |
| 3 | SAFE irreversible block | [VERIFIED agents/policy.py:323-336] (`_IRREVERSIBLE_PATTERNS` :49-66, statement view :119-137) | `ctx.permission_mode is SAFE` | Same shape as #2 (mode-conditional) |
| 4 | Path jail / traversal | [VERIFIED agents/policy.py:338-358] (`_FORBIDDEN_WRITE_ROOTS` :82-91; workspace-root traversal :353-357) | ambient (all modes) | `workspace_write`'s "deny writes outside the workspace" is **already** this + sandbox cwd jail — profile just names/selects it |
| 5 | Operator hot rules | [VERIFIED agents/policy.py:360-395] (block/gate/warn from `hot_serving_policy_rules`, 30s TTL) | DB rows | Independent of profiles; a profile may *disable* nothing here |
| 6 | Human-gate decision | [VERIFIED agents/policy.py:487-539] (`_needs_gate`: risk-profile ceiling :493-497, `always_human_gate` :499-500, SUPERVISED/ASK/AUTO/LOCKDOWN branches :502-537) | mode + risk score | `ask_on_sensitive` needs a *configured sensitive-capability set* input here (spec :249) — today the set is implicit (risk ≥ 0.5 in ASK) |
| 7 | Gate open/answer + attested clearance | [VERIFIED pipelines/builtin.py:422-476, 507-519] (`host.stage_question`, answered → POLICY_CLEARED `released_by: "human"`) | gate discriminator | Supplies the "human gate" half of the `source` field |
| 8 | Capability facade (pipeline platform) | [VERIFIED pipelines/base.py:100-121 `Capability`, :214-275 tokens/set, :277-294 `compute_grants` = `requested ∩ constraints...`] | manifest ∩ mandate ∩ policy | Profile = a **fourth intersection operand** (zero new machinery — `compute_grants` already takes `*constraints`) |
| 9 | Ungranted capability refusal | [VERIFIED pipelines/base.py:265-271 `require` → `CapabilityNotGrantedError` (wire −32006)] | token set | Inherited once #8 feeds the set |
| 10 | Recorder policy (harness mediation) | [VERIFIED recorder/core.py:114-142 `PolicySpec` (`POLICY_MODES` :86), stamped at append choke point record.py:602-603 + summary :742-743 `policy_digest`] | 4-string mode vocabulary | Profile → `PolicySpec.mode` + allow/deny/ask rule seeds; digest already computed |
| 11 | Proxy per-call decision | [VERIFIED recorder/proxy.py:416-441 (`evaluate` → deny / `denied_unattended`), policy_from_summary :126-142] | `ToolPermissionPolicy` (coder modes) | The #10 mapping's runtime consumer; PLAN-mode mutating-tool refusal is the `read_only` analog [VERIFIED coder/permissions.py:268-273, :299-301] |
| 12 | Sandbox network posture | [VERIFIED sandbox/base.py:244 `allow_network: bool = False`]; subprocess honestly refuses to enforce it [VERIFIED sandbox/subprocess_backend.py:865,1105] | SandboxSpec | Profile → `allow_network=False` + `read_only_mounts` (:218); the isolation honesty row must surface it (base.py:875-893 tri-state) |
| 13 | MCP server auth refusal | [VERIFIED mcp/server.py:693-718] | static | Emits POLICY_BLOCKED already; profile stamp only |
| 14 | Model escalation posture | [VERIFIED config.py:682, models/router.py:216-219] | mode | `read_only`/`ci_verify_only` plausibly forbid escalation — inherits from mode selection |
| 15 | Verify-only door (the `ci_verify_only` capability) | [VERIFIED cli/main.py:1428-1429] `paa attest` + `paa verify`; verifier never executes content | n/a | Exists as a *door*, not as a *profile* — no code path today refuses agent execution because a profile says so |

### 4.8 The profile × enforcement-point map (per spec profile)

Legend: ● = existing point consumes the profile directly once profiles.py supplies data; ◐ = existing point needs a small additive hook; ○ = no existing point — T-005 must add one or accept the profile is toothless (forbidden by NPS:252).

| Profile | #1 grants | #2/#3 mode blocks | #4 workspace jail | #6 gate | #8 facade | #10/#11 recorder | #12 sandbox | #15 verify-only | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| `read_only` | ◐ no mode denies WRITE_HOT/WRITE_COLD (types.py:546-547) — needs a grant set/mode/override | ◐ (needs its own block or a mode that carries it) | ● | ○ (no gate needed, but must be explicit) | ● | ◐ map to `plan` (POLICY_MODES[2]) — PLAN already refuses mutating tools | ◐ `read_only_mounts` + `allow_network=False` | n/a | DEEP: needs a real write-denial at #1 AND a recorder mapping |
| `workspace_write` | ● (SAFE-like set minus nothing; writes confined to workspace) | ● (SAFE irreversible block composable) | ● (the defining behavior — already ambient) | ○ (by default no gate; spec says allow edits+tests) | ● | ◐ map to `accept_edits` + workspace rules | ● cwd jail | n/a | Mostly selection of existing enforcement |
| `ask_on_sensitive` | ● | ● | ● | ◐ the sensitive-capability *set* must become configured input to `_needs_gate` (policy.py:487) instead of the implicit risk≥0.5 rule | ● | ● (`ask` mode + `ask:` rules; unattended = denied — proxy.py:419-425 already implements spec's "unattended request remains denied") | ● | n/a | The one profile whose enforcement is 90% built |
| `ci_verify_only` | ○ nothing to grant — the profile must REFUSE agent execution before any sandbox boots | n/a | n/a | n/a | ○ facade must refuse THINK/CALL_AGENT/... when the profile says verify-only | ○ no harness runs at all | ○ no sandbox | ◐ `paa verify` exists but nothing *enforces* "no agent execution" — needs a refusal at task/pipeline admission (e.g. runtime submit or `compute_grants` empty-set + facade require) | The genuinely new enforcement point |

**Where the refusal for `ci_verify_only` belongs (design seam, not found by the stale baseline):** the earliest honest choke points are (a) `compute_grants` returning an empty/verify-only set for the run — every facade capability then fails `require()` at base.py:265-271, so any execution attempt is refused with −32006; and (b) at task admission, where the orchestrator emits PLAN_COMPILED→POLICY_* — a profile check there turns the refusal into a POLICY_BLOCKED lineage (terminal, types.py:471-480) instead of a half-started run. (a) is structural and cheap; (b) is what makes the refusal *visible* in the evidence ledger. T-005 should do both.

## 5. Design options for T-005 (≥2, with tradeoffs)

### Option A — Profiles as DATA mapping onto the mode taxonomy (stale baseline Option A, re-validated and completed)

- **Approach:** new `src/paa/ledger/profiles.py`: `PolicyProfile` enum (`read_only`/`workspace_write`/`ask_on_sensitive`/`ci_verify_only` — values exactly the spec strings), frozen dataclass `ProfileSpec` carrying: (1) a `PermissionMode` selection **or** an explicit grant-set override, (2) sandbox posture (`allow_network`, `read_only_mounts`), (3) recorder mode string from `POLICY_MODES` + rule seeds, (4) gate policy, (5) `allow_agent_exec: bool` (False only for `ci_verify_only`), (6) a content-addressed digest computed like `effective_policy_version` (mandate.py:279-282 — sha256 over canonical_json). Wiring: `AgentContext` gains an optional `profile` field; `AgentContext.grants()` (agents/base.py:284-285) intersects the mode grant set with the profile's grant override; `compute_grants` callers pass the profile as one more constraint (base.py:277-294); `builtin.py` stamps `profile`/`profile_digest`/`target`/`source`/`v` on POLICY_* payloads; `paa profile <name>` verb prints the resolved mode+grants+sandbox posture and writes `PAA_POLICY__PROFILE` (beside the existing `paa mode` pattern, cli/main.py:725-738). For `read_only` the grant override must exclude WRITE_HOT/WRITE_COLD/FILE_DELETE/EXTERNAL_WRITE — either as a profile-level frozenset or via a new `PermissionMode.READ_ONLY` row in `_MODE_GRANTS`.
- **Pros:** reuses every seam (#1–#13); each profile resolves to a real `path:line` on day one; no parallel policy engine; minimal mypy/ruff surface; reversible (drop the module, payloads stay replayable — additive fields, unknown keys ignored by the fold at replay.py:232-234).
- **Cons:** two sources of grant truth if the override is a profile-level frozenset (drift risk vs `_MODE_GRANTS`) — mitigated if `read_only` lands as a **new `PermissionMode.READ_ONLY` member** (single matrix, [RAN Grep shows `_MODE_GRANTS` is consumed only via `.granted`/`.grants()`, so the blast radius is the matrix row + `_needs_gate` fall-through + mode CLI help + doctor row]); the recorder mapping (profile→POLICY_MODES string) is a second table to keep honest; `ci_verify_only` still needs the new admission-refusal seam (§4.8) — data alone cannot refuse what never asks.
- **Risk:** med (public vocabulary — plan §E). **Effort:** M.

### Option B — Profiles as the primary authority vocabulary (modes become derived defaults)

- **Approach:** `profiles.py` defines per-profile *capability rules* in spec language ("no workspace writes, no shell mutation, no Git mutation") compiled to per-surface enforcement: plan-level patterns, tool-name refusal lists (reusing `ToolPermissionPolicy`'s `_MUTATING_TOOLS` machinery), git-command rules, sandbox posture. `PermissionMode` stays for legacy surfaces but is derived from the profile (profile → mode label), and enforcement points consume profile rules directly.
- **Pros:** most literal fit to NPS:252 ("rules must map to specific tool calls and sandbox capabilities") — `read_only`'s "no shell mutation / no Git mutation" is expressible (shell/git are command *shapes*, which the permission-token vocabulary cannot say); no new PermissionMode member; one authority concept instead of two.
- **Cons:** every enforcement point must now consult a second rule source (policy.py, permissions.py, base.py, proxy.py) — the largest blast radius of any option (127 src + 326 test PermissionMode references stay, but they must agree with the profile layer); two vocabularies coexist during the transition anyway; higher chance of the exact "wrong without being broken" drift the citation lock warns about; more code to test golden-wise. **Risk:** med-high. **Effort:** L.

### Option C — Profiles as a facade-level constraint only (thin, pipeline-platform-only)

- **Approach:** profiles enter solely as an operand of `compute_grants` (base.py:277-294) plus a payload stamp; the legacy orchestrator path keeps pure PermissionMode semantics.
- **Pros:** smallest diff; `ci_verify_only` falls out almost for free (empty grant set → −32006 everywhere).
- **Cons:** leaves the dominant enforcement seam (#1, the orchestrator plan gate) and the recorded-run seam (#10/#11) profile-blind — `read_only`/`ask_on_sensitive` would be labels with no teeth exactly where tasks are actually gated; violates NPS:252 by construction. **Rejected as standalone; its mechanism is absorbed into A** (profile passed as a `compute_grants` constraint IS part of Option A's wiring).

**Recommended: Option A, with three completions the stale baseline lacked:**
1. `read_only` lands as a new `PermissionMode.READ_ONLY` `_MODE_GRANTS` row (grant set `{SANDBOX_RUN, SECRET_READ}` — read-only still needs to read secrets to be useful, and the row is reviewable/diffable per the matrix's own comment, types.py:529-530) instead of a parallel frozenset — one source of grant truth; `_needs_gate` gains an explicit READ_ONLY branch (no gate on read-only steps; falls through `return False, ""` today at policy.py:539 which is acceptable but must be named).
2. The profile spec carries the **recorder tail**: profile→`POLICY_MODES` mapping (`read_only`→`plan`, `workspace_write`→`accept_edits`, `ask_on_sensitive`→`ask`, `ci_verify_only`→ refuses `paa record run` with a named error) so the proxy/summary surface is profile-aware — without it, a mediated harness run under `read_only` would still get `ask` semantics (the PolicySpec default, core.py:124).
3. `ci_verify_only` gets its admission refusal at BOTH choke points (§4.8): empty facade grants + an admission-time POLICY_BLOCKED when agent execution is requested under the profile.

**Why:** it is the only option where all four names resolve to existing deterministic `path:line` enforcement on day one while keeping a single grant matrix and the additive-payload discipline the ledger tests already enforce.

**Long-run test for the recommended option:** Source — profiles.py is the only new authority table; Load — resolution is pure dict/enum lookup (no state, no locks; concurrency-neutral); Hostile — unknown profile string refuses at every door (CLI exit 1; runtime → POLICY_BLOCKED), a profile whose grant override widens the mode's set is refused at construction (fail-closed); Operability — `paa profile` shows the resolution, `paa doctor` gains a profile row, rollback = remove enum member + module (old payloads replay because the fold ignores unknown payload keys, replay.py:232-234); Reversal — the test that fails when reverted is "each of the four profiles resolves to a grant set that denies exactly the spec-listed capabilities and every POLICY_* payload carries profile+digest+target+source" (golden in the new tests/ledger/test_policy_events.py).

## 6. Test plan implications (must fail before fix)

T-005 (from plan §H + the conventions above):
- Boundary: each of 4 profiles resolves; `paa profile <unknown>` exits 1.
- Authz: `read_only` plan with a WRITE_HOT step → POLICY_BLOCKED at agents/policy.py:298; mediated run under `read_only` → PLAN-mode mutating-tool refusal path; `ci_verify_only` + any facade capability → −32006.
- Hostile: profile string with traversal/uppercase/whitespace → refused not normalized; profile grant override wider than its mode → constructor refusal.
- Decision-record: golden payload (profile, profile_digest, target, source, v) at the three builtin emitters + the MCP refusal surface.
- Idempotency: resolving the same profile twice yields byte-identical spec+digest.
- Replay: new fields do not disturb the fold; Hypothesis property stays total (only needs a strategy edit if a new EventType lands).

T-013 (design now, gated): unknown key refusal (extra="forbid"); trust-root not in approved set → refuse; capture-tier above runtime's actual → refuse; budget ceiling → refuse; digest stability across loads; loader intersects with `PolicySettings` (never widens — P1.2:307).

## 7. Out-of-plan discoveries (not auto-added to scope)

1. **`docs/modules/cli.md:78` cites `cli/main.py:1360` for the init door** — at HEAD the init registration is at :1468-1469; line :1360 is `render_reports,` inside the `pipeline test` lazy import. Mechanically green, semantically stale ("wrong without being broken" — the exact blind spot test_docs_references.py:115-123 documents). In-scope-citation fix belongs to whichever wave owns docs/modules (posted to COMMS).
2. **The MCP `POLICY_BLOCKED` payload already carries `v: 1` while the builtin `POLICY_*` payloads carry no `v`** (mcp/server.py:711 vs builtin.py:448-460/497-501/521-533). T-005's golden must reconcile — stamp `v` on the builtin payloads (recommended; matches every golden family convention) or scope the golden per surface.
3. **A second, same-named `PermissionMode` enum** exists at coder/permissions.py:40 (ASK/ACCEPT_EDITS/PLAN/BYPASS) with its own consumers (cli/coder, cli/pipeline, cli/acp, recorder POLICY_MODES). Any T-005 doc/test that greps "PermissionMode" naively will conflate the two taxonomies; profile→`POLICY_MODES` mapping (§5 A.2) is required for the mediated surface.
4. **`verify_record` still never recomputes `policy_digest`** (record.py:759-837) — confirms the plan's T-002R residual is still open at 574ed36 (sibling W0R-INV-capture's domain; recorded here only because it is the policy-digest chain's verify half).

## 8. Assumptions and unknowns

- [ASSUMED] (inherited from the stale baseline, unchanged) profiles are meant to *select existing enforcement*, not replace the RFC §9.1 mode taxonomy — the plan's T-005 HOW column ("new module + additive payload fields + CLI verb") supports this.
- [ASSUMED] `paa profile` writes `PAA_POLICY__PROFILE` to .env, mirroring `paa mode`'s print-the-env-var contract (cli/main.py:735-737). The actual verb shape is T-005's implementer's call (cli/main.py sole-writer rules apply).
- [UNKNOWN] Whether `PAA_POLICY__PROFILE` should resolve in `PolicySettings` (config.py) or in a separate profile loader that composes with it — config.py's `Settings.model_config` uses `extra="ignore"` (:948), so an env var with no field silently no-ops today; T-005 must add the field or the env spelling lies. Recorded as a design input, not decided here.
- [UNKNOWN] Whether `ci_verify_only` must also forbid `paa record run`/`paa agent` at the CLI door (spec says "no agent execution" — my §4.8 reading says yes, refusal named at admission; the spec does not name the door).
- Not verified (per orders): no pytest run, no TUI, no containers. All claims are source-reading + grep + the two venv/RAN checks above.

## 9. Recommended task breakdown and ordering

1. **T-005 (DEEP)** — land as three commits: (a) `ledger/profiles.py` + `PermissionMode.READ_ONLY` + tests (pure data, no emitters); (b) POLICY_* additive payload fields at builtin.py + mcp/server.py + new `tests/ledger/test_policy_events.py` golden + ADR + docs/modules/ledger.md; (c) `paa profile` verb in the 1406-1454 block (before init) + doctor profile row + facade `compute_grants` constraint wiring + `ci_verify_only` admission refusal. Depends on T-002R (sibling) only for sequencing of shared test files (none in common — disjoint).
2. **T-013 (DEEP, W5)** — TOML loader (`tomllib`, pydantic `extra="forbid"`), `ledger/repo_policy.py`, `.paa/policy.toml` example, Q11 answer recorded in an ADR; intersects with profiles.py's vocabulary; after T-005 semantics are operator-accepted.
3. **SURFACE follow-up** (not mine): re-point docs/modules/cli.md:78's init citation when a wave next touches cli/main.py lines; add cli/main.py registration-block lines to PINNED_ANCHORS if the wave wants content pins there (currently none exist).

## 10. Conflicts / ordering

- `cli/main.py` is single-writer per wave (00-mission.md:66-68); T-005 is W2's sole writer; my §4.4 insertion geometry means no in-scope citation shifts if the verb lands in the 1406-1454 block.
- `core/types.py` is a hotspot — T-005's READ_ONLY addition is the only planned touch; siblings (W0R-INV-capture/evals/cli) have no types.py changes in their briefs' write-sets.
- T-012 (evals) depends on T-005's `false_blocks` gate-clear data — sequencing note for the orchestrator: T-005 commit (a)+(b) must land before T-012's metric work.
