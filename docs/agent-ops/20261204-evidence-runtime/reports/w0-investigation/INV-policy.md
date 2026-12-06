<!-- ORCH-DIGEST:START -->
agent: W0-INV-policy | domain: policy enforcement + diagnostics + repository policy | status: DONE
items: 0 verified EXISTS / 0 ALREADY-FIXED / 0 NOT-REPRODUCIBLE / 3 PARTIAL / 0 MISCLASSIFIED
proposed_tasks: 4 (SURFACE 2, DEEP 2)
top_risks: P0.4 four profile strings have zero enforcement points (only PermissionMode taxonomy exists); P0.6 doctor omits network-posture row + never names missing scanner/proxy/key/adapter; P1.2 no repo policy file at all
cross_domain_conflicts: INV-cli owns doctor *report format*; this report owns doctor *content truth* — coordinate before any doctor edit
out_of_plan_discoveries: 2 (subprocess preflight() network_severed exists but doctor never calls it; no `paa profile` verb)
confidence: high (all claims traced to path:line; no pytest run per orders)
last_comms_line_read: 2026-12-04T17:00:35Z
<!-- ORCH-DIGEST:END -->

# Investigation report — W0-INV-policy — policy enforcement + diagnostics + repository policy

## 0. Scope and method
Read-only investigation of NEW_PRODUCT_SPEC.md items **P0.4** (policy profiles that map
to actual enforcement), **P0.6** (security & capability truth in `paa doctor`), **P1.2**
(`.paa/policy.yaml` repository policy file).

Method: `read`, `grep`, `git log` only. **No pytest, no containers, no DB, no network**
(per brief §6 and standing order 16). Every factual claim is tagged `[VERIFIED path:line]`
or `[RAN cmd -> result]`. What I did NOT verify is called out in §4.

Files read in full or in relevant part:
- `src/paa/agents/policy.py` (PolicyRiskAgent, all checks) `[VERIFIED]`
- `src/paa/ledger/mandate.py` (Mandate, PolicyVersion, Scope, basis counts) `[VERIFIED]`
- `src/paa/core/types.py:488-554` (Permission, PermissionMode, `_MODE_GRANTS`) `[VERIFIED]`
- `src/paa/config.py:359-424` (PolicySettings, SandboxSettings) `[VERIFIED]`
- `src/paa/cli/main.py:407-559` (`doctor`), `:619-632` (`mode`) `[VERIFIED]`
- `src/paa/sandbox/base.py` (IsolationLevel, SandboxSpec, describe/diagnose,
  collect_sandbox_facts, sandbox_report_rows) `[VERIFIED]`
- `src/paa/sandbox/{subprocess,docker,wsl,dryrun}_backend.py` (describe/diagnose/preflight) `[VERIFIED]`
- `src/paa/pipelines/builtin.py:430-489` (policy decision emission) `[VERIFIED]`
- `docs/security/security-model-and-trust-boundaries.md` `[VERIFIED]`
- `NEW_PRODUCT_SPEC.md` §3.1-3.2, §8.2, P0.4/P0.6/P1.2 `[VERIFIED]`

## 1. Per plan item

### P0.4 Policy profiles that map to actual enforcement
- **Existence verdict:** PARTIAL (the four named profiles do **not** exist; a *different*
  taxonomy — `PermissionMode` — exists and is genuinely enforced, but under different names
  and with different semantics; the mapping the spec demands is absent).

- **Evidence:**
  - The four spec profile names appear **nowhere in `src/`** as identifiers.
    `[RAN grep -rn "read_only|workspace_write|ask_on_sensitive|ci_verify_only" src/ -> only
    read_only_mounts / read_only_tools / thread_only matches; zero profile matches]`.
    The only occurrences of the four names are in `NEW_PRODUCT_SPEC.md:247-250` itself.
  - What exists is `PermissionMode` (`core/types.py:508-516`): `AUTO, ASK, SUPERVISED,
    LOCKDOWN, SAFE, HIGH_RISK` — six modes, **none** named like the spec's four.
    `[VERIFIED core/types.py:508-516]`.
  - Enforcement is real and deterministic, keyed on `PermissionMode`:
    - Permission-subset check: `agents/policy.py:193-211` (`_check_permissions`) — every
      declared `required_permissions` must be in `ctx.grants(p)`; unknown permission → block
      (`policy.py:202-205`).
    - LOCKDOWN egress block: `agents/policy.py:213-230` (`_check_lockdown`) — `_NET_PATTERNS`
      (`policy.py:80-82`) and `NET_EGRESS`/`EXTERNAL_WRITE` declarations refused.
    - SAFE irreversible block: `agents/policy.py:232-239` + `_IRREVERSIBLE_PATTERNS`
      (`policy.py:43-53`).
    - Path jail / traversal: `agents/policy.py:241-251`.
    - Grant matrix: `core/types.py:536-554` (`_MODE_GRANTS`) — e.g. `SAFE` drops
      `FILE_DELETE/SCHEMA_MIGRATE/EXTERNAL_WRITE` (`:551-552`); `LOCKDOWN` grants only
      `SANDBOX_RUN` (`:549`).
  - **The mapping gap, named per profile** (spec demands each profile map to specific tool
    calls + sandbox capabilities):
    - `read_only` → **no enforcement point.** Closest is `PermissionMode.SAFE` minus
      mutations, but SAFE still grants `WRITE_HOT/WRITE_COLD` (`core/types.py:551-552` only
      removes DELETE/MIGRATE/EXTERNAL_WRITE). There is **no mode that denies all workspace
      writes + shell + git mutation.** No `path:line` enforces "read_only".
    - `workspace_write` → **partial, no named profile.** Workspace confinement is enforced
      structurally by the sandbox cwd jail (`sandbox/base.py` SandboxSpec workspace +
      `resolve_workspace`) and `_FORBIDDEN_WRITE_ROOTS` (`policy.py:69-78`), but it is not
      selectable as a profile; it is ambient to every mode.
    - `ask_on_sensitive` → **partial, no named profile.** Human-gating exists
      (`policy.py:336-370` `_needs_gate`; `builtin.py:467-479` opens the gate) but is keyed
      on `PermissionMode.ASK/SUPERVISED` + risk score, not on a named "sensitive capability"
      set.
    - `ci_verify_only` → **no enforcement point as a profile.** The *capability* exists —
      `paa verify` (`cli/attest.py:283`, registered `cli/main.py:1323`) runs the offline
      verifier with no agent execution — but there is no profile that selects "verify only,
      no agent". `[VERIFIED cli/main.py:1323]`.
  - **Policy-decision record completeness** (spec P0.4:274-260 requires rule/profile
    version+digest, capability/action, target resource/path, decision+reason,
    deterministic-vs-human-gate, time+run correlation id):
    - Emitted at `pipelines/builtin.py:447-489`. `POLICY_BLOCKED` payload carries
      `decision`, `reason`, plus `result.error` (`:457-461`); `POLICY_CLEARED` carries
      `decision`, `risk_score` (`:485-488`). `[VERIFIED builtin.py:447-489]`.
    - Correlation id + time: present at the **envelope** level — every `LedgerEvent` has
      `correlation_id` (`ledger/events.py:155`) and `recorded_at` (`events.py:172`).
      `[VERIFIED events.py:155,172]`.
    - **Missing from the decision payload:** (a) rule/profile **version+digest** is NOT in
      the `POLICY_*` payload — the policy version lives only on the `MANDATE_GRANTED`
      payload (`ledger/mandate.py:224-225`), not on the per-decision event; (b) **target
      resource/path** is not a structured field (only flattened into the `reason` string);
      (c) **capability/action** is not a structured field; (d) deterministic-vs-human-gate
      is implicit in which event fired (`POLICY_BLOCKED` vs `AWAITING_HUMAN_ATTESTATION`
      via `builtin.py:479 gate(...)`) but not an explicit boolean on the record.
      `[VERIFIED builtin.py:457-488; mandate.py:224-225]`.

- **Root cause chain:** symptom = spec names four profiles with no code counterpart →
  mechanism = the codebase evolved a *mode* taxonomy (`PermissionMode`, RFC §9.1) that
  predates the spec's profile vocabulary; the two were never reconciled → origin = the
  spec's P0.4 is a **delta request** (00-mission.md A-001), and no wave has yet added a
  profile→enforcement mapping layer. Earlier work (N2.4 mandate, C6.5 pipeline scope) added
  *adjacent* authority records but not the four named profiles.

- **Blast radius (grep counts):**
  - `PermissionMode` referenced across `src/paa` — `[RAN grep -rln PermissionMode src/paa ->
    ~30 files]` (policy, mandate, config, runtime, api, cli, coder, pipelines, tui, tests).
  - `_MODE_GRANTS` / `.granted` / `.grants(` — the single grant matrix at
    `core/types.py:536-554`; changing it touches every mode's capability set.
  - `requires_human_gate` — `policy.py:114,126`, `builtin.py:467`, `core/types.py:524`.
  - Any new profile layer must not fork these; it must *select* a `PermissionMode` +
    sandbox capability set (see Fix options).

- **Fix options:**
  - **Option A (recommended): profiles as DATA mapping to existing enforcement.** Add a
    `PolicyProfile` enum (`read_only, workspace_write, ask_on_sensitive, ci_verify_only`)
    in a new `src/paa/ledger/profiles.py` (or `agents/profiles.py`) that is a *pure
    mapping* — each profile resolves to (a) a `PermissionMode`, (b) a sandbox
    capability/allow_network posture, (c) a human-gate policy — with **zero new enforcement
    code**. `read_only` → a new `PermissionMode.READ_ONLY` grant set = `{SANDBOX_RUN}`
    (deny WRITE_HOT/WRITE_COLD/FILE_DELETE/EXTERNAL_WRITE) enforced by the *existing*
    `_check_permissions` at `policy.py:193`. `workspace_write` → `SAFE` + workspace jail
    (existing). `ask_on_sensitive` → `ASK` + the existing `_needs_gate`. `ci_verify_only` →
    a mode that grants nothing and routes to `paa verify` (no agent). The profile string is
    stamped on the mandate (`Scope.permission_mode` already exists, `mandate.py:142`) and
    on each `POLICY_*` payload. **Pros:** reuses every seam; no parallel engine; each
    profile has a real `path:line` enforcement point by construction. **Cons:** adds one
    `PermissionMode` member (touches `_MODE_GRANTS` + `mode` CLI help). **Risk:** low.
    **Effort:** S.
  - **Option B: profiles as a thin selector over `PolicySettings` only (no new mode).**
    Map `read_only`→`SAFE`+config flag, etc. **Rejected:** `SAFE` still grants writes, so
    `read_only` would have no honest enforcement point — exactly the "string with no teeth"
    the spec forbids (P0.4:252).
  - **Option C: full profile engine with its own rule evaluation.** **Rejected:** violates
    the brief's "reuse existing seams, not a parallel policy engine" and 00-mission §0.

  **Recommended: Option A. Why:** it is the only option where every profile name resolves
  to an existing, deterministic enforcement `path:line` on day one.

- **Long-run test:**
  - **Source:** new profile enum + mapping table; `mode` CLI help + `doctor` row updated.
  - **Load (100x/concurrency):** profile resolution is a pure dict lookup — no state, no
    lock; concurrency-neutral.
  - **Hostile input:** an unknown profile string must refuse (default-deny, §8.2.1) — test
    `select_profile("read_only_typo")` raises, not silently defaults.
  - **Operability:** `paa doctor` shows the active profile; `paa ledger` shows profile on
    the mandate; rollback = remove the enum (no data migration — profile rides the mandate
    payload, `mandate.py:206-227`).
  - **Reversal:** the test that fails if reverted is "each of the four profile names
    resolves to a mode whose `_MODE_GRANTS` set denies the capabilities the spec says it
    denies" (e.g. `read_only` grants no `WRITE_*`).

- **Classification:** DEEP (touches `core/types.py` PermissionMode + `_MODE_GRANTS`, the
  `mode` CLI verb, mandate `Scope`, and adds a new module — a cross-cutting authority
  contract, not a one-line fix).

- **WRITE-SET:** `src/paa/ledger/profiles.py` (new), `src/paa/core/types.py`
  (add `READ_ONLY` mode + grant row), `src/paa/cli/main.py` (`mode` help — **hotspot,
  coordinate with INV-cli**), `src/paa/config.py` (if a profile field is added).
  **CONTRACT-SET:** `PermissionMode` enum, `_MODE_GRANTS`, mandate `Scope.permission_mode`.
  **DEPENDS-ON:** none. **ENV-SET:** `PAA_POLICY__MODE` (existing) + optional
  `PAA_POLICY__PROFILE`.

- **Test plan (must fail before fix):**
  - boundary: each of the 4 profiles resolves; unknown profile refuses.
  - authz: `read_only` plan with a `WRITE_HOT` step is `POLICY_BLOCKED` at `policy.py:193`.
  - hostile: profile string with traversal/uppercase/whitespace is normalized or refused.
  - idempotency: resolving the same profile twice yields identical mode+grants.
  - decision-record: `POLICY_*` payload carries profile label + version digest + target +
    deterministic/human flag (assert on emitted payload).

- **Conflicts/ordering:** `core/types.py` and `cli/main.py` are hotspots (00-mission
  Hotspots). `cli/main.py` single-writer — coordinate with INV-cli. Must land after INV-cli
  report format is settled if `doctor` gains a profile row.

- **Acceptance criteria (measurable):**
  1. `grep -rn "read_only\|workspace_write\|ask_on_sensitive\|ci_verify_only" src/paa` shows
     each name bound to a `PermissionMode`/capability mapping with a `path:line`.
  2. A test asserts each profile's grant set denies exactly the spec-listed capabilities.
  3. Every `POLICY_BLOCKED`/`POLICY_CLEARED` payload carries profile label + policy
     version digest + target + decision-source.
  4. Unknown profile string refuses (exit non-zero / `POLICY_BLOCKED`).

### P0.6 Security and capability truth in diagnostics
- **Existence verdict:** PARTIAL (doctor is honest about *backend identity + isolation
  level* and refuses to present PROCESS as VM — but it does **not** show network controls
  separately from fs/process, and does **not** name missing scanner/proxy/signing-key/
  unsupported-adapter as limitations).

- **Evidence:**
  - Reports ACTUAL sandbox impl + isolation level: `cli/main.py:444-452` calls
    `_sandbox_facts` → `collect_sandbox_facts` (`sandbox/base.py:823`) → `diagnose()`;
    renders via `sandbox_report_rows` (`base.py:860`). Row is `f"{backend} ({level})"`
    (`base.py:892`). `[VERIFIED cli/main.py:444-452; base.py:892]`.
  - Isolation level is **derived from the effective runtime**, not the requested one:
    `docker_backend.py:383-391` (`isolation_level` returns `VM` only when `_runtime ==
    "runsc" and _runtime_available`); `diagnose()` re-reads facts *after* the probe
    (`docker_backend.py:471-476`) precisely so the level is not stale; the fallback is
    named: `"NOT registered — falling back to runc, isolation is {level}"`
    (`base.py:907`). `[VERIFIED docker_backend.py:383-391,471-476; base.py:907]`.
  - Refuses to present process-level as VM: `IsolationLevel.PROCESS` documents "There is
    no syscall boundary" (`base.py:71-78`); `is_real_containment` is `>= NAMESPACE`
    (`base.py:97-104`); `describe()` emits `real_containment` (`base.py:816`). The module
    docstring states PROCESS "is a guard against a *confused* agent, not a *hostile* one"
    (`base.py:26-27`). `[VERIFIED base.py:71-104,816]`.
  - **Network controls NOT separate from fs/process in doctor output:**
    `sandbox_report_rows` (`base.py:860-930`) emits rows for: backend+level, docker daemon,
    oci runtime, sandbox image, host path map — **no network row.** `[VERIFIED
    base.py:877-929]`. The subprocess backend *has* a `preflight()` that reports
    `network_severed/filesystem_confined/syscall_filtered` separately
    (`subprocess_backend.py:1385-1392`) but **`doctor` never calls `preflight()`** — it
    calls `diagnose()`→`describe()`, and `describe()` (`subprocess_backend.py:1352-1371`)
    does **not** include `network_severed`. `[VERIFIED subprocess_backend.py:1352-1392;
    grep ".preflight(" -> only coder/loop.py, not cli]`. The docker `diagnose()`
    (`docker_backend.py:449-506`) reports daemon/runtime/image but **not** `allow_network`
    or the effective network name. `[VERIFIED docker_backend.py:449-506]`.
  - **Missing scanner/proxy/signing-key/unsupported-adapter NOT named as limitations:**
    `doctor` (`cli/main.py:407-559`) reports: version, home, permission mode, relational/
    vector/graph/queue, model router, sandbox, open tasks, mandate basis counts, reflection
    staleness, chat model, mcp token env, chat tui. It does **not** probe or name: the AST
    security scanner (`validation/ast_scanner.py`), the MCP policy proxy, the attestation
    signing key (`PAA_HOME/keys/publisher.json`), or an unsupported/degraded sandbox
    adapter. `[VERIFIED cli/main.py:416-554]` — no scanner/proxy/key/adapter row exists.
    (A missing Textual *is* named, `:545-554`; a missing model key *is* named, `:518-522` —
    so the pattern exists, it just was never extended to scanner/proxy/key/adapter.)
  - Fallback that weakens a guarantee stays explicit: subprocess logs
    `sandbox.subprocess.network_not_severed` (`subprocess_backend.py:837-840,1041-1044`)
    and `read_only_mounts_ignored` (`:843-848`); the security doc discloses both as known
    limitations (`security-model-and-trust-boundaries.md:167-176`). But these are **log
    lines + doc prose**, not `doctor` rows — a guarantee weakened at runtime is not
    surfaced by the diagnostic the operator runs. `[VERIFIED subprocess_backend.py:837-848;
    security-model...md:167-176]`.

- **Root cause chain:** symptom = doctor overclaims by omission (no network row, no
  missing-component rows) → mechanism = `sandbox_report_rows` was written around
  *container* facts (daemon/runtime/image) and never gained a network row; the richer
  `preflight()` vocabulary exists but only the coder loop consumes it → origin = the
  network/containment split was built into `preflight()` for the coder but the doctor kept
  using `diagnose()`/`describe()`. The missing-component rows were never added because the
  pattern (Textual, model key) was only applied to chat-surface deps.

- **Blast radius (grep counts):**
  - `sandbox_report_rows` callers: `cli/main.py:445` + TUI mirror — `[RAN grep -rn
    sandbox_report_rows src -> 2 call sites + def]`. Adding a network row is one function.
  - `preflight(` callers: `coder/loop.py:408` only — `[RAN grep -> 1 non-test caller]`.
  - `diagnose()` implementers: docker (`:449`), base (`:789`); subprocess/wsl/dryrun inherit
    base `diagnose`→`describe`. Adding network to the report is centralized in
    `sandbox_report_rows` + each `describe()`.
  - `allow_network` default `False` at `sandbox/base.py:244`; effective network at
    `docker_backend.py:980-1004`.

- **Fix options:**
  - **Option A (recommended): extend `sandbox_report_rows` + `describe()` with a network
    row, and add named-limitation rows to `doctor`.** (1) Add `network`/`allow_network` to
    each backend's `describe()` (docker: effective network name + `allow_network`;
    subprocess/wsl: `network_severed=False` from the existing `preflight()` vocabulary;
    dryrun: `allow_network` from spec). (2) In `sandbox_report_rows`, render a `network`
    row **separate** from the isolation row, using the spec §8.2.6 tri-state
    (allowed/blocked/unknown). (3) In `doctor`, add rows that name: AST scanner present/
    absent, MCP proxy configured/unconfigured, signing key present/absent (by name only,
    never value), and sandbox adapter degraded/unsupported — reusing the existing
    "name the env var, never the value" pattern at `cli/main.py:508-524`.
    **Pros:** one renderer, both surfaces (CLI+TUI) fixed together (base.py:860 docstring's
    own rule); network separated from fs/process exactly as P0.6:277 demands; reuses
    `preflight()` vocabulary. **Cons:** touches every backend's `describe()`. **Risk:**
    low-med. **Effort:** M.
  - **Option B: have `doctor` call `preflight()` in addition to `diagnose()`.** **Rejected
    as primary:** `preflight()` needs a `SandboxSpec` and only subprocess implements it;
    it would not cover docker/wsl uniformly and would fork the renderer (the exact drift
    base.py:860 warns against). A *narrower* version of B (subprocess-only) is a fallback.
  - **Option C: docs-only (expand security-model.md).** **Rejected:** the spec demands the
    *diagnostic* tell the truth (P0.6:276-280), not the prose.

  **Recommended: Option A. Why:** it is the only option that makes network a first-class
  separate row across all backends and names missing components, in one renderer, without
  forking the vocabulary.

- **Long-run test:**
  - **Source:** each backend `describe()` + `sandbox_report_rows` + `doctor` rows.
  - **Load:** diagnostic is one-shot; no hot path.
  - **Hostile input:** a backend whose `describe()` raises must not crash doctor —
    already guaranteed by `collect_sandbox_facts` (`base.py:843-855`); test a raising
    backend still renders a `diagnostics failed` row (`base.py:884-889`).
  - **Operability:** `paa doctor` on a subprocess host shows `network: blocked? no —
    not severed (PROCESS)`; on docker+runsc shows `network: none (blocked)`; rollback =
    remove rows.
  - **Reversal:** test "doctor output contains a network row distinct from the isolation
    row" fails if reverted; test "doctor names an absent signing key" fails if reverted.

- **Classification:** SURFACE→MEDIUM (rendering + per-backend describe; no new contract,
  but multiple files). If it requires a new `SandboxFacts` field consumed by the ledger,
  it becomes DEEP — keep it to the diagnostic surface to stay SURFACE.

- **WRITE-SET:** `src/paa/sandbox/base.py` (`sandbox_report_rows`), each
  `src/paa/sandbox/*_backend.py` (`describe()`), `src/paa/cli/main.py` (`doctor` rows —
  **hotspot, INV-cli owns format**). **CONTRACT-SET:** `Sandbox.describe()` /
  `diagnose()` fact keys (additive only). **DEPENDS-ON:** INV-cli report-format decision.
  **ENV-SET:** none new.

- **Test plan (must fail before fix):**
  - boundary: each backend's describe carries a network key; report renders it.
  - hostile: raising describe → `diagnostics failed` row, no crash.
  - authz/secret: signing-key row prints the env NAME only, never a value.
  - partial failure: docker daemon unreachable → network row says `unknown`, not `blocked`.
  - reversal: removing the network row fails the "network separate from isolation" test.

- **Conflicts/ordering:** `cli/main.py` hotspot — INV-cli owns doctor *format*; this owns
  *content*. Must coordinate; land content after INV-cli format is fixed.

- **Acceptance criteria (measurable):**
  1. `paa doctor` output has a `network` row whose value is one of allowed/blocked/unknown
     and is a **separate** row from `sandbox (LEVEL)`.
  2. `paa doctor` names absent AST scanner / MCP proxy / signing key / degraded adapter as
     rows (key by name only).
  3. A subprocess host's doctor does not say "VM"; a docker+runsc host's does.
  4. Test: a backend whose `diagnose()` raises still produces a doctor table (no crash).

### P1.2 Repository policy file (`.paa/policy.yaml`)
- **Existence verdict:** MISSING (no `.paa/` directory, no `policy.yaml`, no loader).

- **Evidence:**
  - `[RAN ls -la .paa -> absent; find . -name policy.yaml -> no matches]`.
  - No `policy.yaml` / `.paa` loader in `src/paa` — `[RAN grep -rn "policy.yaml|.paa/policy"
    src -> no matches]`. Config is pydantic-settings + `.env` only (`config.py`,
    `dotenv_value`), not a repo policy file. `[VERIFIED config.py:359-384]`.
  - The spec itself gates this item: "only after policy semantics stabilize"
    (P1.2:296) and "cannot grant more authority than the local runtime or CI runner
    actually possesses. Unknown keys and unsupported capabilities must be refused, not
    ignored" (P1.2:307). 00-mission.md §Scope puts P1.2 in the "after golden path" IN set.

- **Root cause chain:** symptom = no repo policy file → mechanism = never built; the spec
  deliberately deferred it until P0.4 profile semantics stabilize → origin = P1.2 depends
  on P0.4 (the file's `allowed harness / required capture tier / approval` fields only
  mean something once profiles map to enforcement). **This is a correctly-ordered gap, not
  a defect.**

- **Blast radius:** greenfield — a new file + loader + schema. No existing callers to
  break. The loader must refuse unknown keys (P1.2:307), reuse `PolicySettings`/
  `PermissionMode`/mandate `Scope` (not a parallel config), and fail closed (§8.2.1).

- **Fix options:**
  - **Option A (recommended, but gated): minimal schema-validated loader built AFTER P0.4.**
    `.paa/policy.yaml` with: `policy_version`, `allowed_harnesses[]`, `required_capture_tier`,
    `approved_signer_trust_roots[]`, `required_tests[]`, `path_exclusions[]`,
    `approval_requirements`, `max_budgets`, `retention_export`. Loader uses a strict pydantic
    model with `extra="forbid"` (refuse unknown keys) and validates every value against the
    existing `PermissionMode`/capture-tier vocabularies; it **intersects** with (never widens)
    the local runtime's authority. **Pros:** matches spec exactly; reuses pydantic+mandate.
    **Cons:** premature before P0.4 — the `approval_requirements`/`required_capture_tier`
    fields have no enforcement target yet. **Risk:** med (semantics must be stable first).
    **Effort:** M.
  - **Option B: defer entirely (record as operator-gated / post-P0.4).** **Recommended for
    THIS wave:** the spec's own caution (P1.2:296) + the dependency on P0.4 make building
    it now a band-aid. Record the design (Option A schema) in the report; implement in a
    later wave after P0.4 lands.
  - **Option C: reuse `.env`/`PolicySettings` as the "policy file".** **Rejected:** the spec
    names a distinct repo file with harness/capture-tier/trust-root fields that
    `PolicySettings` does not carry; `.env` is host config, not repo policy.

  **Recommended: Option B now (defer), with Option A's schema recorded as the design.**
  **Why:** P1.2 is explicitly gated on P0.4 semantics stabilizing; building the loader
  before the profiles exist would create fields with no enforcement — the same "string with
  no teeth" failure P0.4 warns against.

- **Long-run test (for the deferred Option A):**
  - Source: `src/paa/ledger/repo_policy.py` (loader) + `.paa/policy.yaml` example.
  - Load: parsed once at run start; cached.
  - Hostile: unknown key → refuse (extra=forbid); oversized file → refuse; a
    `required_capture_tier` above the runtime's actual tier → refuse (cannot grant more
    authority, P1.2:307).
  - Operability: `paa doctor` shows the loaded policy version; rollback = delete the file.
  - Reversal: test "unknown key in policy.yaml refuses the run" fails if reverted.

- **Classification:** DEEP when built (new contract + loader + refusal semantics), but
  **deferred** this wave.

- **WRITE-SET (future):** `src/paa/ledger/repo_policy.py` (new), `.paa/policy.yaml`
  (example, not committed to repo root by an agent), `docs/security/*`.
  **CONTRACT-SET:** new strict schema. **DEPENDS-ON:** P0.4 (profiles). **ENV-SET:** none.

- **Test plan (future, must fail before fix):** unknown-key refusal; trust-root not in
  approved set → refuse; capture tier mismatch → refuse; budget ceiling → refuse; valid
  file → loads and intersects authority.

- **Conflicts/ordering:** must land **after** P0.4. No hotspot conflict.

- **Acceptance criteria (measurable, future):**
  1. A `.paa/policy.yaml` with an unknown key is refused (non-zero exit, named key).
  2. A policy requesting authority beyond the runtime is refused.
  3. `paa doctor`/`paa ledger` reflect the loaded policy version.

## 2. Duplicates / shared root causes across items
- P0.4 and P1.2 share one root cause: **the profile→enforcement mapping does not exist
  yet**, and P1.2's fields are meaningless without it. Fix P0.4 first; P1.2 becomes a
  thin loader over the P0.4 vocabulary.
- P0.4 and P0.6 share the "honesty by construction" principle: both are about a label
  (profile / isolation) that must map to a real enforcement point. The `doctor` fix (P0.6)
  should surface the active profile (P0.4) as one of its rows.

## 3. Out-of-plan discoveries (not auto-added to scope)
1. `SubprocessSandbox.preflight()` (`subprocess_backend.py:1373-1396`) already reports
   `network_severed/filesystem_confined/syscall_filtered` as separate facts — but **only
   `coder/loop.py:408` consumes it**; `doctor` does not. The P0.6 fix can reuse this
   vocabulary rather than inventing one. (FINDING — posted to COMMS.)
2. There is **no `paa profile` CLI verb** — mode is set via `paa mode <x>` which only
   prints an env var to set (`cli/main.py:619-632`). A profile selector would naturally
   live beside it.

## 4. Assumptions and unknowns
- [ASSUMED] The four spec profiles are intended to *select* existing enforcement, not
  replace `PermissionMode` (brief §3 acceptance: "reuses the existing mandate/policy/
  sandbox seams and adds named profiles as DATA"). If the operator wants a new taxonomy,
  Option A still applies but adds a mapping table.
- [UNKNOWN] Whether `paa verify` (P0.4 `ci_verify_only`) should also enforce a policy
  file check — that couples P0.4 to P1.2. Not verified (no pytest per orders).
- I did **not** run the test suite, TUI, or any container (per brief §6). All claims are
  from source reading + grep/git.
- The two AGENTS.md **operator-gated open policy decisions** (`_check_lockdown`
  declared-permission half; the four pattern-semantics findings) are **not** touched by
  this report and must remain operator-gated — recorded here as out of scope.
- The sandbox's fixed child `PATH` (`/usr/local/bin:/usr/bin:/bin`) is deliberate
  (AGENTS.md "Config"/sandbox invariants); **not** proposed for widening.

## 5. Recommended task breakdown and ordering
1. **T-A (P0.4, DEEP):** add `PolicyProfile` data-mapping + `PermissionMode.READ_ONLY`
   (or equivalent) so each of the four names has a real `path:line` enforcement point;
   stamp profile + version digest on `POLICY_*` payloads. *Coordinate `cli/main.py` with
   INV-cli.* — wave 1.
2. **T-B (P0.6, SURFACE-MED):** network row (separate from isolation) in
   `sandbox_report_rows` + per-backend `describe()`; named-limitation rows in `doctor`
   (scanner/proxy/key/adapter). *Coordinate `doctor` format with INV-cli.* — wave 1,
   after T-A so the profile row can be added.
3. **T-C (P1.2, DEEP, DEFERRED):** `.paa/policy.yaml` strict loader — **only after T-A**
   stabilizes profile semantics (spec P1.2:296). Record design now; implement later.
4. Operator-gated (do not implement): the two AGENTS.md open policy decisions.

Ordering: T-A → T-B → (later wave) T-C. `core/types.py` and `cli/main.py` are hotspots;
single-writer + INV-cli coordination required.