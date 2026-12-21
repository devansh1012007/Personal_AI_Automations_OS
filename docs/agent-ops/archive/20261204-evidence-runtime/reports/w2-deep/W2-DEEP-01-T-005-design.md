<!-- ORCH-DIGEST:START -->
agent: W2-DEEP-01 | task: T-005 (P0.4 policy profiles) | status: DONE
code_commits: none (read-only design agent — no commits made or permitted) | report_commit: none (uncommitted per orders; ORCH commits)
files_changed: 1 (this design record) + append-only COMMS lines
contracts_changed: none landed; DESIGN CONTRACTS SPECIFIED: PolicyProfile vocabulary (4 names), PermissionMode.READ_ONLY matrix row, POLICY_*/AWAITING_HUMAN payload additive fields (v/profile/profile_digest/profile_version/source/action/target), paa profile CLI verb, PAA_POLICY__PROFILE config field + profile-implies-mode conflict refusal
tests: added 0 (design specifies 8 test files / 40+ named tests; none run — full gate for PR #12 in flight, standing order 16); scoped run: NOT-RUN(read-only brief)
ownership_violations: none (write-set respected: this record + COMMS appends only)
deferred_dependencies: none for design; the write-set declaration flags REQUIRED-EXTENSION files outside the plan's T-005 row (orchestrator.py, policy.py, agents/base.py, runtime.py, mcp/server.py, recorder trio) — ORCH must bless before W2-IMPL codes
out_of_scope_findings: 3 (mode/profile conflict is a NEW failure class; brief's −32006 claim is only half-true across surfaces; eval/coder doors are unguarded under ci_verify_only)
temporary_mitigation: no
deep_issue_flag: yes
least_confident_about: the exact contents of the new _READ_ONLY_MUTATION_PATTERNS table (pattern regexes are given and test-vectorized, but false-positive tuning is implementer judgment within the stated FP policy)
confidence: high (every decision grounded in a path:line verified this session at HEAD 574ed36 on evrt/w1r-reconcile-harden; investigator Option A endorsed with 2 evidence-backed amendments)
last_comms_line_read: 2026-12-13T16:51:29Z (full COMMS read at 16:45Z; own START appended 16:52Z)
<!-- ORCH-DIGEST:END -->

# Design decision record — W2-DEEP-01 — T-005 policy profiles (P0.4)

**Run:** 20261204-evidence-runtime · wave 2 · branch `evrt/w1r-reconcile-harden` (verified current; NOT switched)
**Evidence base:** HEAD `574ed36` [RAN `git branch --show-current` -> `evrt/w1r-reconcile-harden`]. All path:line citations verified by direct read or rg this session unless tagged [INVESTIGATOR] (= verified by W0R-INV-policy at the same HEAD, re-checked by me where load-bearing). No pytest run (PR #12 gate in flight; brief §4).
**Consumer of this record:** W2-IMPL codes from this document alone. Every decision below is binding unless marked OPEN-FOR-ORCH.

---

## 0. Method

1. Read the brief, STANDING-ORDERS.md, paa-ledger-event SKILL.md, W0R-INV-policy.md in full, NPS:244–260, plan rows T-005/J/L.
2. Re-verified every load-bearing seam against source (the enforcement map, the two taxonomies, the emitters, the recorder tail, the config/CLI doors). Where my reading produced a fact the investigator did not state (mode/profile conflict class, the −32002 branch in the MCP ceiling path, `submit()`'s durability-first contract), the record says so and cites the line.
3. Designed D1–D7 + write-set; no code was written (read-only mandate).

RAN commands this session (evidence appendix §A has the full list): targeted `sed -n`/`rg` reads over `core/types.py`, `agents/policy.py`, `agents/base.py`, `agents/orchestrator.py`, `pipelines/{base,builtin,compose}.py`, `mcp/server.py`, `recorder/{core,record,proxy}.py`, `coder/permissions.py`, `cli/{main,record}.py`, `config.py`, `runtime.py`, `ledger/{events,replay,mandate}.py`, `sandbox/base.py`, plus the four golden-test files and COMMS.md.

---

## D1. Design decision record

### D1.0 Chosen option — **Option A, endorsed, with two amendments and one correction to the brief**

**Endorsed:** investigator Option A ("profiles as DATA mapping onto the mode taxonomy", W0R-INV-policy §5) **explicitly and fully**, including its three completions (READ_ONLY as a `_MODE_GRANTS` row; the recorder tail mapping; the dual `ci_verify_only` refusal). Evidence check: I re-walked all 15 enforcement points and re-derived the profile×point map myself; no evidence surfaced that supports Option B (profiles as primary vocabulary) or Option C (facade-only) over A:

- Option B's one genuine advantage — expressing "no shell mutation / no Git mutation" as *tool/command shapes* — is **absorbable into A** as a new policy-layer pattern table (D1.6): the house already refuses command *shapes* under mode conditions (`_IRREVERSIBLE_PATTERNS` scan under SAFE [VERIFIED agents/policy.py:323-336], `_NET_PATTERNS` under LOCKDOWN [VERIFIED agents/policy.py:304-321]). A does not need to become B to say "no shell mutation"; it needs one more table, which B would need anyway.
- Option C alone leaves the plan gate (#1) and recorder (#10/#11) profile-blind [INVESTIGATOR §5] — violates NPS:252 by construction. Its mechanism (profile as a `compute_grants` operand) is absorbed into A (D1.8).

**Amendment 1 (evidence-backed):** the brief's claim "empty compute_grants → −32006" is true **only on the pipelines facade** (`CapabilitySet.require` → `CapabilityNotGrantedError` wire −32006 [VERIFIED pipelines/base.py:265-271, :173-180]). On the **MCP surface**, an empty profile ceiling lands in the *existing* ceiling-difference branch, which raises `PermissionDeniedError` (**−32002**), not −32006 [VERIFIED mcp/server.py:790-804 — `granted = compute_grants(spec.capabilities, self._mandate_capabilities, ceiling)`; `if ceiling is not None and missing - ceiling: raise PermissionDeniedError(...)`]. I deliberately do **not** re-plumb the MCP branch to force −32006: −32002 is the honest code there ("the operator's posture refused this call"), −32006 would tell a pipeline author their *manifest* was wrong when it was the profile. Both refusals name the profile (D1.9). This is a correction to the brief's wording, not to its mechanism: the dual refusal stands; the wire code is per-surface and each surface's is specified below.

**Amendment 2 (new failure class the investigator did not cover):** a **mode/profile conflict** refusal. If an operator sets both `PAA_POLICY__PROFILE=read_only` and `PAA_POLICY__MODE=LOCKDOWN` (or any mode other than the profile's own), the configuration must be **refused at settings load**, not silently precedence-resolved. Rationale: profile-selected and operator-selected modes can be incomparable (READ_ONLY's grant set `{SANDBOX_RUN, SECRET_READ}` is neither a subset nor a superset of LOCKDOWN's `{SANDBOX_RUN}` [VERIFIED core/types.py:531-549]), so "the stricter one wins" is not well-defined, and letting the profile silently *override* an explicit operator LOCKDOWN would be a widening path (D4). Decision: profile **implies** its mode; a conflicting explicit mode is a `PolicySettings` validation error (exact message in D1.4). This is fail-closed and costs one `model_validator`.

### D1.1 The acceptance contract (NPS:244–260), quoted sentence-by-sentence and mapped

> Ship a small, understandable set of policy profiles:

→ exactly four `PolicyProfile` members, values byte-equal to the spec strings (D1.2). "Small" = no fifth member; "understandable" = `paa profile show` prints the full resolution (D1.7).

> - `read_only`: no workspace writes, no shell mutation, no Git mutation.

→ mode READ_ONLY (new matrix row, grants exclude every write permission [D1.3]) **plus** a new `_check_read_only` pattern scan that refuses *undeclared* mutating commands (the grant matrix alone does not see an undeclared `rm` — see D1.6; this is the gap that would have made the label toothless), **plus** recorder mode `plan` [D1.5], **plus** sandbox posture `allow_network=False` (already the SandboxSpec default, now profile-implied) [D1.10].

> - `workspace_write`: allow workspace-scoped edits and tests; deny writes outside the workspace.

→ mode SAFE selection: `_MODE_GRANTS[SAFE]` keeps WRITE_HOT/WRITE_COLD and already drops EXTERNAL_WRITE/FILE_DELETE/SCHEMA_MIGRATE [VERIFIED core/types.py:546-547]; the workspace jail is ambient (`_FORBIDDEN_WRITE_ROOTS` + traversal refusal in every mode [VERIFIED agents/policy.py:338-358]) plus sandbox cwd jail (`workspace_path` = "The one writable directory" [VERIFIED sandbox/base.py:214-216]). Recorder mode `accept_edits` [D1.5].

> - `ask_on_sensitive`: require a human decision for configured high-impact capabilities; unattended request remains denied.

→ mode ASK selection + a named **sensitive-capability set** that gates deterministically before the risk threshold in `_needs_gate` (new branch, D1.6): a plan step declaring any of `{NET_EGRESS, EXTERNAL_WRITE, FILE_DELETE, SCHEMA_MIGRATE}` gates a human. "Configured" in v1 = the profile's own reviewed-in-code set (a constant in `profiles.py`, diffable like `_MODE_GRANTS`); operator-level configuration is T-013's `.paa/policy.toml`, NOT v1. "Unattended request remains denied" is satisfied on the mediated surface by the existing `denied_unattended` proxy resolution [VERIFIED recorder/proxy.py:416-425]; on the plan surface an unanswered gate parks the lineage `AWAITING_HUMAN` (ADR-0034 semantics — never proceeds without a human) rather than hard-denying; this distinction is stated here so it is a decision, not a surprise. Recorder mode `ask`.

> - `ci_verify_only`: no agent execution; verify bundle and policy only.

→ the genuinely new enforcement: **dual admission refusal** [D1.9] — (i) orchestrator admission emits a terminal `POLICY_BLOCKED` before any planning/agent/pipeline work; (ii) facade grants are minted empty (facade: −32006 via `require()`; MCP: −32002 via the ceiling branch); (iii) `paa record run` refuses (mediated harness wrap is agent execution). No mode selection is sufficient for this profile — `allow_agent_exec=False` is the carrier, LOCKDOWN is the defence-in-depth posture if a context is ever constructed anyway.

> Rules must map to specific tool calls and sandbox capabilities.

→ the full profile×enforcement-point map below (D1.10–D1.11) names the consuming function and file for every profile; the mapping-table test (D7) makes "a label with no enforcement point" unshippable.

> A string label that does not map to enforcement is not a policy profile. [NPS:252]

→ three refusal surfaces for unknown labels: pydantic enum validation at settings load (fail-closed `get_settings` [VERIFIED config.py:1109-1110]); CLI exit 1 with the full vocabulary (D1.7); `profiles.resolve()` `ValueError` with no normalization (D7 hostile tests: `"READ_ONLY"`, `" read_only"`, `"read_only "`, `"read-only"`, `"../read_only"`, `""` all refuse).

> Each policy decision includes: rule/profile version and digest; capability/action; target resource/path; decision and reason; whether the decision came from a deterministic rule or human gate; time and run correlation ID.

→ payload field map per emitter (D1.9): `profile_version` ("paa-profile/1") + `profile_digest` (content address, D1.9.2) = "rule/profile version and digest"; `action` = "capability/action"; `target` = "target resource/path"; `decision`/`reason` exist today; `source` ∈ {"deterministic_rule","human_gate"} = "deterministic or human gate"; time + correlation id are envelope fields already (`recorded_at`, `correlation_id` [VERIFIED ledger/events.py:213, :226, :230-237]) — not duplicated into payloads.

### D1.2 The vocabulary (binding names)

New module **`src/paa/ledger/profiles.py`**:

```python
PROFILE_VERSION: Final[str] = "paa-profile/1"          # vocabulary/schema version, stamped in payloads

class PolicyProfile(str, enum.Enum):
    READ_ONLY        = "read_only"        # values are EXACTLY the NPS strings
    WORKSPACE_WRITE  = "workspace_write"
    ASK_ON_SENSITIVE = "ask_on_sensitive"
    CI_VERIFY_ONLY   = "ci_verify_only"
```

No other member. Adding a member later requires: a `ProfileSpec` row, the mapping-table test row, the `paa profile list` golden, and an ADR — the test suite makes a silent fifth label impossible. `read_only` is safe to bind as the enum *value*: all 18 existing `read_only` occurrences in src/ are disjoint concepts (sandbox `read_only_mounts`, kuzu `read_only: bool`, substring hits) [INVESTIGATOR §4.1, re-checked by rg this session] and no rename is needed.

`resolve()` helper:

```python
def resolve(name: str) -> PolicyProfile:
    """Strict resolution — the vocabulary is the NPS strings, never normalized."""
    try:
        return PolicyProfile(name)
    except ValueError:
        raise PaaError(
            f"unknown policy profile {name!r} — one of: "
            "read_only, workspace_write, ask_on_sensitive, ci_verify_only"
        ) from None
```

### D1.3 PermissionMode wiring — one new row, one source of grant truth

**Decision:** `read_only` lands as a **new `PermissionMode.READ_ONLY` member + `_MODE_GRANTS` row** [endorsing investigator completion #1]:

```python
class PermissionMode(str, enum.Enum):
    ...  # existing six
    READ_ONLY = "READ_ONLY"     # profile read_only selects this; see docs/adr/0056

_MODE_GRANTS[PermissionMode.READ_ONLY] = frozenset(
    {Permission.SANDBOX_RUN, Permission.SECRET_READ}
)
```

- **Grant set = `{SANDBOX_RUN, SECRET_READ}`** (investigator's recommendation, endorsed): read-only runs inspect in a sandbox and may read the local vault; every write, egress, delete, DDL, escalation and cross-session permission is denied. OPEN-FOR-ORCH (Q5): the alternative `{SANDBOX_RUN}` (= LOCKDOWN's set) is more restrictive and would make READ_ONLY differ from LOCKDOWN by *checks* only; I chose the investigator's set because SECRET_READ without NET_EGRESS cannot exfiltrate (sandbox network is default-deny [VERIFIED sandbox/base.py:244-247]) and the delta vs LOCKDOWN stays one readable row in the "diffable in review" matrix [VERIFIED core/types.py:529-530 comment]. The matrix comment style is preserved: the row gets its own `#` comment stating the profile it serves.
- **Why a mode row and not a profile-level frozenset override:** `_MODE_GRANTS` is consumed only through `.granted`/`.grants()` [RAN rg `_MODE_GRANTS` src/ -> 3 hits, all core/types.py:521,524,531] — so the row *is* the enforcement for point #1 (`_check_permissions`, policy.py:284-302) with zero new machinery and zero drift risk. A parallel frozenset would create the second grant truth the investigator warned about.
- **Inline SPEC DEVIATION citation:** `# SPEC DEVIATION (docs/adr/0056): READ_ONLY is not an RFC §9.1 mode; it is the grant-matrix row the P0.4 profile vocabulary selects.` — at the new enum member and matrix row.
- **Blast radius, verified:** adding an enum member breaks nothing structural — no `match` statement in src/ is exhaustive over PermissionMode (checked `models/router.py`, `pipelines/conformance.py`, `agents/policy.py` — all use `is` comparisons or `.grants()`); `paa mode read_only` will start resolving (the mode verb's vocabulary grows with the enum — its help string at [VERIFIED cli/main.py:725-727] gains `read_only`; test `test_mode_valid` still passes since it pins lockdown).
- **`_needs_gate` gains one named READ_ONLY branch** [endorsing investigator]: `return False, ""` with the comment "READ_ONLY plans are non-mutating by construction (grant matrix + _check_read_only); no gate — the always-gate risk check above still fires for high-risk steps". The fall-through at [VERIFIED agents/policy.py:539] would *happen* to work, but an unnamed fall-through for a security-relevant mode is exactly how SAFE's own hole (the LOCKDOWN branch comment at :521-530) was born — the branch is explicit.
- LOCKDOWN-specific enforcement does **not** auto-apply to READ_ONLY (`_check_lockdown` fires `is LOCKDOWN` [VERIFIED policy.py:313], router LOCKDOWN default [VERIFIED models/router.py:216-219], MCP LOCKDOWN refusal [VERIFIED mcp/server.py:816], mandate LOCKDOWN rule [INVESTIGATOR mandate.py:255]) — READ_ONLY carries its own scan (D1.6) instead. This is deliberate: READ_ONLY is a *write* posture, LOCKDOWN is an *air-gap* promise; conflating them would make `paa mode read_only` silently change network semantics.

**The other three profiles select existing modes** — no new rows:

| Profile | selects | why this mode and not another |
|---|---|---|
| `read_only` | `READ_ONLY` (new) | the only mode whose matrix denies WRITE_HOT/WRITE_COLD |
| `workspace_write` | `SAFE` | grants workspace writes, denies EXTERNAL_WRITE (the "outside the workspace" write), keeps the irreversible block as belt-and-braces |
| `ask_on_sensitive` | `ASK` | gates sensitive decisions on a human; grants everything but SCHEMA_MIGRATE, per the spec's "allow … require a human decision" split |
| `ci_verify_only` | `LOCKDOWN` (backstop posture only) | nothing runs anyway (D1.9); if a context is ever constructed despite the admission refusal, LOCKDOWN is the tightest existing posture (air-gap scan + read-only facade ceiling) |

Profile→mode is **total and injective** (four profiles, four distinct modes) — pinned by test `test_profile_implies_its_mode`.

### D1.4 Config wiring — `PolicySettings.profile` + the conflict refusal

[VERIFIED config.py:417-443 PolicySettings; :940-950 Settings model_config `env_prefix="PAA_"`, `env_nested_delimiter="__"`, `extra="ignore"`; :1109-1110 `@lru_cache get_settings`]

- New field: `profile: PolicyProfile | None = None` on `PolicySettings`. Import: `from paa.ledger.profiles import PolicyProfile` — config→ledger.profiles→core.types is acyclic [VERIFIED profiles.py's only imports will be stdlib + `paa.core.types` + `paa.ledger.events`].
- Env spelling: `PAA_POLICY__PROFILE=read_only`. **This resolves the investigator's UNKNOWN** ("an env var with no field silently no-ops" [INVESTIGATOR §8]): the field is added, so the env var becomes real, and an unknown value fails `get_settings()` with pydantic's enum error listing the four valid names — the config door refuses, fail-closed.
- **Conflict validator (Amendment 2):** on `PolicySettings`:

```python
@model_validator(mode="after")
def _profile_implies_its_mode(self) -> "PolicySettings":
    if self.profile is not None and self.mode is not PROFILE_SPECS[self.profile].mode:
        raise ValueError(
            f"policy profile {self.profile.value!r} selects permission mode "
            f"{PROFILE_SPECS[self.profile].mode.value}; configured mode "
            f"{self.mode.value} conflicts with it — unset PAA_POLICY__MODE "
            f"or choose the matching profile"
        )
    return self
```

Setting mode to the profile's own mode value is allowed (redundant but consistent). No precedence puzzle, no silent widening; the doctor (D6) prints the effective pair.
- **Effective-mode rule (single line, in runtime wiring):** `mode = settings.policy.mode` is already what every consumer reads; because the validator guarantees `mode == PROFILE_SPECS[profile].mode` when a profile is set, **no consumer needs a "profile overrides mode" branch** — the settings object is the resolution. This keeps `models/router.py:216-219`, `config.py:682`, and the mandate's `effective_policy_version` (which hashes the mode-keyed settings [VERIFIED ledger/mandate.py:279-282]) profile-consistent for free: once `PolicySettings.mode` is validated against the profile, the mandate's policy digest automatically covers the profile-selected posture (its `label` becomes the effective mode's value). State it in the ADR: the mandate's `policy_version` gains profile coverage *implicitly*, no mandate code changes.
- **Default `None` = today's behavior bit-for-bit** (D5 additive rollout). A `None` profile is *absent*, never the string "none" — a fake vocabulary member is how NPS:252 violations are born.

### D1.5 The dual-taxonomy treatment (the second seam made real)

Two vocabularies exist and both get a profile mapping, or the mediated surface stays profile-blind [INVESTIGATOR §4.3 — 127 src/38 files + 326 test/60 files for `core.PermissionMode`; `coder/permissions.py:40-56` ASK/ACCEPT_EDITS/PLAN/BYPASS; recorder `POLICY_MODES = ("ask","accept_edits","plan","bypass")` at recorder/core.py:86].

**Mapping (profile → recorder `PolicySpec.mode` string):**

| Profile | recorder_mode | runtime effect (already-built enforcement) |
|---|---|---|
| `read_only` | `"plan"` | PLAN refuses every mutating tool [VERIFIED coder/permissions.py:49-51 docstring; :268-273/:299-301 PLAN refusal]; proxy per-call denials follow [VERIFIED recorder/proxy.py:416-441] |
| `workspace_write` | `"accept_edits"` | workspace edits auto-allowed, the risky rest asks |
| `ask_on_sensitive` | `"ask"` | ask on anything not allow-listed; unattended = `denied_unattended` |
| `ci_verify_only` | `None` | **no harness may be wrapped**: `paa record run --profile ci_verify_only` refuses (D1.9(iii)) |

- The mapping lives as data in `profiles.py` (`ProfileSpec.recorder_mode: str | None`) and is validated **against the recorder's vocabulary by a mirror test, not an import**: `set(m for m in recorder modes if m is not None) ⊆ set(POLICY_MODES)`. `profiles.py` must NOT import `paa.recorder.core` (the recorder already mirrors the permission engine by design [VERIFIED recorder/core.py:84-86 comment]; a ledger→recorder import inverts the layering for one constant; the test keeps the mirror honest). Without this mapping, a mediated run under `read_only` would get the `PolicySpec` default `"ask"` [VERIFIED recorder/core.py:124] — ask-semantics, not read-only teeth.
- **Consumer (mediated tail — MEDIATED-TIER file, D-write-set):** `paa record run` gains `--profile <name>` (mirroring its `--mode` door and refusal style [VERIFIED cli/record.py:108-113, :151 `--mode must be one of {POLICY_MODES}, got {mode!r}`]); the flag resolves via `profiles.resolve()`, sets `PolicySpec.mode` to the mapped recorder mode, and stamps the profile onto the policy dict — see next bullet. `ci_verify_only` + `paa record run` → exit 1, refusal text in D1.9(iii).
- **Evidence stamping without touching the T-002R digest contract:** `PolicySpec` gains one optional field `profile: str | None = None`, validated in `__post_init__` against the profile vocabulary, and `to_json()` appends `"profile": self.profile` **only when set** [VERIFIED PolicySpec at recorder/core.py:114-142; its `to_json` :129-136]. The policy dict rides `record.py`'s existing choke point, which computes `policy_digest` over whatever is stamped [VERIFIED recorder/record.py:598-605 `if kind == "policy_config" and "policy_digest" not in data: data = {**data, "policy_digest": policy_digest(data)}` and the summary stamp :742-743] — so `summary.policy_digest` and the `policy_config` event stamp both cover the profile key **with zero changes to `policy_digest()` itself** (T-002R's contract, freshly landed in 70571bd, stays frozen). `policy_from_summary` reads only `mode/allow/deny/ask` [VERIFIED recorder/proxy.py:126-142] and ignores the extra key — old and new records both rebuild cleanly. The proxy stamps denial rows from its retained summary (`self._policy = policy_from_summary(summary)` at proxy.py:217 — the raw summary is in scope at boot): `policy_denied` payloads gain `"profile"` + `"profile_digest"` (recomputed via the same `record.policy_digest` over the policy dict, so the denial row and the summary can never disagree), only when a profile is present.
- **What is explicitly NOT done to the coder taxonomy:** no change to `coder/permissions.py` (no new coder mode; PLAN already is the read-only analog). The coder `PermissionMode` is consumed as-is via the mapped recorder string. `paa agent --mode` (cli/coder.py) stays mode-keyed in v1 — profile wiring for the coder door is out of scope (OPEN-FOR-ORCH Q3).

### D1.6 Plan-path enforcement for `read_only` — the new `_check_read_only` (the design's key gap-fill)

**Finding the investigator under-specified:** the grant matrix denies *declared* permissions only. A READ_ONLY plan step carrying an undeclared `rm -rf build/` or `git commit -m x` passes `_check_permissions` (no `required_permissions` declared), passes `_check_lockdown` (mode is not LOCKDOWN), passes `_check_irreversible` (mode is not SAFE), passes `_check_paths` — and would execute. LOCKDOWN has the same undeclared-mutation hole today, but LOCKDOWN's contract is an air-gap, not read-only-ness; for `read_only` the spec *names* shell and Git mutation, so the label must have teeth against undeclared shapes. NPS:252 forbids shipping the label without them.

**Decision:** new module-level table + check in `agents/policy.py`, modeled exactly on the two existing mode-conditional scans:

```python
# REFUSAL-FIRST POLICY: read_only prefers a false refusal over a false pass.
# A legitimate read-only need that trips a pattern here uses a different
# profile; an unsound pattern that misses here silently breaks the spec's
# "no shell mutation" promise. Every pattern below carries a test vector.
_READ_ONLY_MUTATION_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\brm\b", "file removal"),                                   # any rm, recursive or not
    (r"\b(rmdir|mv|cp|touch|mkdir|chmod|chown|ln|truncate|dd|shred)\b", "filesystem mutation"),
    (r"\bsed\s+(?:\S+\s+)*-i\b", "in-place edit"),
    (r"\btee\b", "file write via tee"),
    # Output redirection that is not an fd-dup: "2>&1"/">&2" pass, "->" in
    # prose passes (lookbehind excludes a preceding '-'), every real
    # redirect ("x>file", "> f", ">>log", "2>err") matches.
    (r"(?<![-&])>(?!&\d)", "output redirection"),
    (r"\bgit\s+(add|apply|am|cherry-pick|clean|commit|merge|mv|pull|push|"
     r"rebase|reset|restore|revert|rm|stash|switch|checkout)\b", "git mutation"),
    # branch/tag LIST forms are read-only; everything else mutates.
    (r"\bgit\s+(branch|tag)\s+(?!--list|-l\b|-a\b|-r\b|-v\b|-n\b|--all\b|--remotes\b|--contains\b|--points-at\b)",
     "git branch/tag mutation"),
    (r"\b(npm|yarn|pnpm|pip|pip3|uv|cargo)\s+install\b", "package installation"),
    (r"\bapt(?:-get)?\s+(?:\S+\s+)*(install|remove|purge|upgrade)\b", "system package mutation"),
)

def _check_read_only(self, blob: str, ctx: AgentContext) -> PolicyVerdict | None:
    """READ_ONLY refuses declared writes (matrix) and undeclared mutating
    command shapes (this scan). Statement-view scan, like SAFE's: a
    same-line shell operator must not defeat the pattern."""
    if ctx.permission_mode is not PermissionMode.READ_ONLY:
        return None
    statement_blob = _render_statement(blob)
    for pattern, label in _READ_ONLY_MUTATION_PATTERNS:
        if _matches(pattern, statement_blob):
            return PolicyVerdict.blocked(f"mutating operation under READ_ONLY: {label}")
    return None
```

- Inserted into the checks tuple at [VERIFIED agents/policy.py:249-256] **after `_check_irreversible`** (same scan family, statement view, shared `_matches` matcher with `re.IGNORECASE` [VERIFIED policy.py:85-93]). `agents/policy.py:242` (`async def handle(`) is a PINNED_ANCHORS citation [INVESTIGATOR §4.4, tests/conventions/test_docs_references.py:131-174] — the insertion is below `handle`'s def line (inside the checks tuple + new method below `_check_irreversible`), so the pin does not move.
- **Redirection pattern, test-vectorized (all must hold in the test file):** `echo hi > out.txt`→blocked; `cmd 2>&1`→allowed; `cmd >&2`→allowed (`>` followed by `&` excluded); `a -> b`→allowed (`-` excluded by lookbehind); `sort < in.txt`→allowed (no `>`); `>> log`→blocked; `x>file`→blocked; `2>err.txt`→blocked (digit before `>` is not an excluded predecessor).
- **Known false positives, documented in the table comment and accepted:** `"python -c 'if x>1'"` (arrows/numeric comparisons in inline code), quoted `">"` text. FP policy: refuse-first; the operator with a genuine read-only need for inline `>` uses another profile. This is the same stance `_IRREVERSIBLE_PATTERNS` takes (`dd if=`, bare `mkfs`).
- **`ask_on_sensitive` gate branch** (point #6, `_needs_gate` [VERIFIED policy.py:487-539]) — insert before the mode branches, after the two unconditional always-gate checks at :493-500:

```python
if ctx.profile is PolicyProfile.ASK_ON_SENSITIVE:
    for step in steps:
        declared = {
            Permission(name) for name in step.get("required_permissions", [])
            if name in {p.value for p in Permission}
        }
        if hit := declared & SENSITIVE_PERMISSIONS:
            return True, (
                "step requests a sensitive capability under ask_on_sensitive: "
                f"{sorted(p.value for p in hit)}"
            )
```

with `SENSITIVE_PERMISSIONS: Final[frozenset[Permission]] = frozenset({NET_EGRESS, EXTERNAL_WRITE, FILE_DELETE, SCHEMA_MIGRATE})` defined in `profiles.py` and carried on the `ask_on_sensitive` `ProfileSpec` (OPEN-FOR-ORCH Q4 for the set's membership). Unknown permission names are skipped here defensively — `_check_permissions` already refused them earlier in the same `handle` [VERIFIED policy.py:291-296], so by `_needs_gate` every name is valid.
- **`AgentContext.profile`** [VERIFIED agents/base.py:217-242 — `extra="forbid"` BaseModel]: one optional field `profile: PolicyProfile | None = None` (default None → every existing construction site compiles unchanged). `AgentContext.grants()` [VERIFIED agents/base.py:284-285] is **unchanged**: profile-selected mode is already the context's `permission_mode` (D1.4), so the mode's grant set *is* the profile's ceiling — one grant truth. The field exists for `_needs_gate`'s sensitive branch, the emitters' profile stamp (D1.9), and evidence. Construction wiring: `orchestrator.py:565-573` `AgentContext(..., permission_mode=self._mode, ...)` gains `profile=self._profile`; the orchestrator gains `self._profile` from settings beside `self._mode` (runtime construction site, runtime.py:933 region [VERIFIED `permission_mode=settings.policy.mode` at runtime.py:673, :830, :933]).

### D1.7 The `paa profile` CLI verb

[VERIFIED cli/main.py:725-738 `paa mode` print-don't-write contract; registration block :1406-1454; init pinned last :1457-1497; investigator §4.4 insertion geometry — all in-scope citations target lines ≤1360, so inserting inside/before the block shifts zero locked citation]

**Decision:** a typer sub-app in a **new file `src/paa/cli/profile.py`**, registered in `cli/main.py` immediately **after** the `skills` add_typer (line ~1454) and **before** the `paa init` banner comment (~1456), as:

```python
# ``paa profile`` is a group because P0.4 has three doors over one
# vocabulary (C7 convention): ``list`` shows the shipped set, ``show``
# resolves one profile (or the configured one) to its enforcement facts,
# and ``set`` prints the env line — the same print-don't-write contract
# ``paa mode`` uses, because persistence is the operator's .env, not a
# hidden state mutation by a read verb.
app.add_typer(profile_app, name="profile")
```

Imported at main.py's top-level import block, house style (like `memory_app`/`chat_app`).

| verb | behavior | exit |
|---|---|---|
| `paa profile list` | rich table: name · implied mode · one-line guarantee · digest (12-hex prefix) — the four rows are a golden (test pins the exact four names + order) | 0 |
| `paa profile show [NAME]` | resolves NAME (default: the configured profile from `get_settings()`, printed as `none (mode-only)` when unset) and prints: implied mode, granted permissions, denied permissions, recorder mode (`None` → "no harness — agent execution refused"), sandbox posture, `allow_agent_exec`, `profile_version`, full `profile_digest` | 0; unknown NAME → 1 |
| `paa profile set NAME` | validates, prints `Set [bold]PAA_POLICY__PROFILE={name}[/bold] in your environment or .env to run under the {name} profile.` — byte-parallel to the `paa mode` contract [VERIFIED cli/main.py:734-737]; **does not write .env** | 0; unknown → 1 |

**Exact refusal texts (binding, both verbs):**
- stdout: `[red]unknown profile {name!r}[/red]`
- second line: `[red]one of: read_only, workspace_write, ask_on_sensitive, ci_verify_only[/red]`
- then `raise typer.Exit(1) from None` — mirroring the mode verb's shape [VERIFIED cli/main.py:730-733].

**Doctor row** [VERIFIED cli/main.py:447 doctor; the "permission mode" row at :466]: immediately after it, add
`table.add_row("policy profile", f"{p.value} (sha256:{digest[:12]})" if p else "none (mode-only)")`.

### D1.8 Facade wiring — the profile as a fourth `compute_grants` operand

[VERIFIED pipelines/base.py:277-294 `compute_grants(requested, *constraints)` — "Each constraint is one authority source's ceiling… The result can only ever be *smaller*"; :228-236 CapabilitySet docstring "manifest ∩ mandate ∩ policy"; :265-271 `require` → −32006]

- New constant in `pipelines/base.py` (capability-layer concern; profiles.py stays free of `Capability` imports — layering: platform reads spine, never the reverse):

```python
#: The profile leg of the grant intersection. ``ci_verify_only`` refuses
#: agent execution, so its ceiling is the empty set — every require() at
#: the only door (ADR-0051) fails closed. Every other profile imposes no
#: capability constraint of its own (its teeth are the mode it selects).
PROFILE_CAPABILITY_CEILING: Final[dict[PolicyProfile, frozenset[Capability] | None]] = {
    PolicyProfile.CI_VERIFY_ONLY: frozenset(),
}
# read-only key omitted → .get(profile) is None → no constraint (same
# convention compute_grants already documents for ``None``).
```

- **Mint sites** (verified all five [RAN rg `CapabilitySet.mint|CapabilitySet\(` src/ -> observe/pipeline.py:102, coder/pipeline.py:218, improve/pipeline.py:162, chat/loop.py:448, pipelines/builtin.py:273]): each mint becomes `CapabilitySet.mint(compute_grants(<constants>, PROFILE_CAPABILITY_CEILING.get(profile)))` — one line each, tighten-only preserved (the ceiling can only shrink). `profile` reaches these constructors from settings (same wiring as D1.4's mode). Facade refusal path: empty set ⇒ `require()` raises `CapabilityNotGrantedError` ⇒ **−32006** [VERIFIED base.py:173-187] — the brief's claimed code, correct on this surface.
- **MCP surface** [VERIFIED mcp/server.py:462-474 `__init__(..., permission_mode: PermissionMode = PermissionMode.ASK, ...)`; :808-818 `_policy_ceiling` returns `_READ_CAPS` under LOCKDOWN else None]: gains one optional kwarg `policy_profile: PolicyProfile | None = None` (additive; default None = today's payloads byte-identical). `_policy_ceiling` gains the profile arm **before** the LOCKDOWN arm:

```python
if self._policy_profile is PolicyProfile.CI_VERIFY_ONLY:
    return frozenset()   # no agent execution — every tool call is refused
```

and the refusal then flows through the **existing** ceiling-difference branch → `PermissionDeniedError` (**−32002**) whose `mode=` field names the posture [VERIFIED mcp/server.py:795-802]. `_journal_auth_refusal` (:693-718) stamps `"source": "deterministic_rule"` always, plus `"profile"`/`"profile_digest"`/`"profile_version"` **iff** `policy_profile is not None` (D1.9 payload rows). Runtime wires the param at the MCP server construction site (runtime.py, REQUIRED-EXTENSION).

### D1.9 `ci_verify_only` — the dual admission refusal, door by door

| door | enforcement | wire/exit | test |
|---|---|---|---|
| (i) task submission (orchestrator) | top of `run()` [VERIFIED orchestrator.py:462; the first projection load at :481; pipeline dispatch at :498], **after** the projection load, **before** the pipeline dispatch and before any planner/model call: if `self._profile is PolicyProfile.CI_VERIFY_ONLY` → emit `POLICY_BLOCKED` (terminal [VERIFIED core/types.py:471-480]) with the payload row in D1.9.1, discriminator `"profile-admission"`, then return the same refused `TaskOutcome` shape the existing policy-blocked path returns | terminal lineage `BLOCKED`; sweep settles it exactly once (POLICY_BLOCKED is terminal — `ALREADY_TERMINAL`, no re-queue [INVESTIGATOR mcp/server.py:696-699 comment]) | `test_ci_verify_only_admission_emits_policy_blocked_before_planning` |
| (ii) facade capabilities | `PROFILE_CAPABILITY_CEILING` empty mint → `require()` −32006 [VERIFIED base.py:265-271] | −32006 | `test_require_raises_32006_on_empty_ceiling` |
| (ii′) MCP tool calls | ceiling ∅ → existing branch −32002, mode/profile named [VERIFIED mcp/server.py:790-804] | −32002 | `test_mcp_ci_verify_only_refuses_with_32002` |
| (iii) `paa record run` | `--profile ci_verify_only` → stdout `[red]profile ci_verify_only refuses agent execution — only bundle and policy verification may run (paa verify)[/red]`, exit 1 | exit 1 | `test_record_run_refuses_ci_verify_only` |
| (iv) `paa profile show` honesty | prints "no harness — agent execution refused" for the recorder mode | — | part of show golden |

`submit()` is deliberately **not** the refusal point: its contract is "cheap and always succeed so the caller's request is durable before any work" [VERIFIED orchestrator.py:309-317] — refusing there would contradict durability-first; the refusal fires in `run()` where "work" begins, and the lineage (mandate + request + queue) plus the terminal POLICY_BLOCKED is the visible, replayable record of the refusal. Ledger-before-side-effect holds: the refusal event *is* the only side effect.

**Exact refusal texts (binding):**
- POLICY_BLOCKED payload `reason`: `"profile ci_verify_only refuses agent execution; only bundle and policy verification may run"`
- `paa record run`: as above (iii).

### D1.9.1 POLICY_*/gate payload additive fields — exact field names per emitter

All additions are **optional keys, present iff a profile is configured on the emitting run** — absent keys mean "no profile", and old events replay identically (the fold reads only `decision`/`reason` for these types [VERIFIED ledger/replay.py:232-234]; paa-ledger-event: "add fields optionally; old events must replay identically"). Where a profile is configured, the five profile keys are `profile` (str, the enum value), `profile_digest` (64-hex), `profile_version` ("paa-profile/1"), plus the always-new keys `v`, `source`, `action`, `target` on the builtin paths. **`v: 1` is stamped on all builtin payloads** — reconciling the investigator's out-of-plan discovery #2 (the MCP payload already carries `v:1`, the builtin ones do not).

**Emitter 1 — attested clearance, builtin.py:448-464** (golden row `policy_cleared.attested`):

```python
attested_clearance: dict[str, Any] = {
    "decision": "STATUS_APPROVED",
    "reason": "human attestation granted",
    "released_by": "human",
    "gate": gate.discriminator,
    # -- T-005 additions (always, on new emissions) --
    "v": 1,
    "source": "human_gate",                     # the human ruled: NOT deterministic
    "action": "plan.execute",
    "target": {"kind": "plan", "digest": plan_digest},
}
if (score := risk_score_of(gate.payload)) is not None:
    attested_clearance["risk_score"] = score
if self._agent_ctx.profile is not None:
    attested_clearance["profile"] = self._agent_ctx.profile.value
    attested_clearance["profile_digest"] = profile_digest(self._agent_ctx.profile)
    attested_clearance["profile_version"] = PROFILE_VERSION
```

**Emitter 2 — blocked (POLICY_BLOCKED / SECURITY_VIOLATION), builtin.py:487-505** (golden row `policy_blocked.pipeline`; both event types share this builder — one golden asserts the shape for both):

```python
payload={
    "decision": "STATUS_BLOCKED",
    "reason": verdict.get("reason") or "policy refused the plan",
    **(result.error or {}),
    # -- T-005 additions, AFTER the error spread so the spread can never
    #    shadow a reserved key (the metadata-vs-reserved-key rule the
    #    TASK_REQUESTED payload already follows, orchestrator.py:346-356) --
    "v": 1,
    "source": "deterministic_rule",
    "action": "plan.execute",
    "target": {"kind": "plan", "digest": plan_digest},
    # profile/profile_digest/profile_version iff ctx.profile is not None
}
```

**Emitter 3 — agent clearance, builtin.py:521-536** (golden row `policy_cleared.agent`): same additions; `"source": "deterministic_rule"`; `released_by` is **not** added on this path (the agent ruled; `source` carries determinism — do not invent a second who-field).

**Emitter 4 — gate question (AWAITING_HUMAN_ATTESTATION), builtin.py:514-519** (golden row `gate.question`; not a POLICY_* event — stamped for evidence symmetry, phase unaffected): adds `"v": 1, "source": "deterministic_rule"` + the three profile keys iff configured. No `decision` key (the phase carries it; adding one would invite the fold to read it — it doesn't [VERIFIED replay.py:232-234 reads decision only for POLICY_CLEARED|POLICY_BLOCKED|SECURITY_VIOLATION]).

**Emitter 5 — MCP auth refusal, mcp/server.py:703-718** (golden row `policy_blocked.mcp_auth`): existing payload unchanged + `"source": "deterministic_rule"` always + the three profile keys iff the server was constructed with `policy_profile`.

**`plan_digest`:** `hashlib.sha256(canonical_json(steps).encode("utf-8")).hexdigest()` over the plan steps the stage is ruling on (`state.plan_steps` / the message payload's `steps`) — content-addresses the *decision's* subject. Rationale: ADR-0051 already demands "commit requires a `POLICY_CLEARED` covering the plan hash" [VERIFIED builtin.py:541-544 comment]; stamping the digest at the policy decision is the evidence half of that contract. `canonical_json` is imported from `paa.ledger.events` (the chain's own function [VERIFIED ledger/events.py:41-46]; no reimplementation).

**Proxy denial rows (record JSONL, not ledger)** [VERIFIED recorder/proxy.py:416-441]: `tool` already is the capability/action and `call_id` the target identity; add `"profile"` and `"profile_digest"` (from the retained summary, recomputed via `record.policy_digest` for consistency) when present. Additive keys in `/1` records follow the landed `policy_digest` precedent [VERIFIED record.py:598-605 comment "Additive key inside /1"].

**Replay:** zero changes — `_PHASE_MAP` untouched (no new EventType; POLICY_BLOCKED reused for admission refusals is already mapped to BLOCKED [VERIFIED replay.py:162]), the fold ignores unknown keys [VERIFIED replay.py:232-234]. Per paa-ledger-event, `tests/ledger/test_replay.py`'s strategy list needs **no edit** (only required "if a new EventType is introduced" — none is) [VERIFIED test_replay.py:246-295 + INVESTIGATOR §4.5].

### D1.9.2 The profile digest — what exactly is hashed

**Decision:** `profile_digest(p) = sha256(canonical_json(profile_payload(p)).encode("utf-8")).hexdigest()` where

```python
def profile_payload(p: PolicyProfile) -> dict[str, Any]:
    spec = PROFILE_SPECS[p]
    return {
        "v": 1,
        "profile": p.value,
        "permission_mode": spec.mode.value,
        "grants": sorted(m.value for m in spec.mode.granted),      # the EFFECTIVE grant set
        "recorder_mode": spec.recorder_mode,                        # None for ci_verify_only
        "allow_network": spec.allow_network,
        "allow_agent_exec": spec.allow_agent_exec,
        "sensitive_permissions": sorted(m.value for m in spec.sensitive_permissions) or None,
    }
```

- canonical_json = the ledger's own (sorted keys, no whitespace, non-ASCII preserved [VERIFIED ledger/events.py:41-46]) — the same construction `effective_policy_version` (mandate.py:279-282) and `policy_digest` (record.py:145-155) use, so the three digests compose.
- **Hashes the effective spec, not the code:** a matrix-row change changes READ_ONLY's digest — intended (the digest is the *rules'* identity; NPS asks for "rule/profile version and digest"). `PROFILE_DIGESTS` precomputed at module import (frozen constants — zero per-call cost, D3).
- **The payload is NOT stamped in events** — digest + name + version only (mandate precedent: `policy_version.sha256` + `policy_label`, no dict [VERIFIED mandate.py:224-225]). The full mapping is pinned by the golden mapping test (D7); reconstructing a historical digest is a `git checkout <sha>` of profiles.py + the test, not a payload read. Honest limitation, recorded in D4.
- `profile_payload` reuses `mode.granted` (the matrix) as the grants source — the digest cannot drift from enforcement because they are the same data.

### D1.10 `ProfileSpec` — the frozen spec table (the whole design in one block)

```python
@dataclass(frozen=True, slots=True)
class ProfileSpec:
    mode: PermissionMode                  # the mode the profile implies (D1.4 validator binds these)
    recorder_mode: str | None             # POLICY_MODES vocabulary; None = no harness may wrap
    allow_network: bool                   # sandbox posture stamped on SandboxSpec
    allow_agent_exec: bool                # False only for ci_verify_only
    sensitive_permissions: frozenset[Permission]   # ask_on_sensitive's gate set; empty elsewhere

PROFILE_SPECS: Final[dict[PolicyProfile, ProfileSpec]] = {
    PolicyProfile.READ_ONLY: ProfileSpec(
        mode=PermissionMode.READ_ONLY, recorder_mode="plan",
        allow_network=False, allow_agent_exec=True,
        sensitive_permissions=frozenset()),
    PolicyProfile.WORKSPACE_WRITE: ProfileSpec(
        mode=PermissionMode.SAFE, recorder_mode="accept_edits",
        allow_network=False, allow_agent_exec=True,
        sensitive_permissions=frozenset()),
    PolicyProfile.ASK_ON_SENSITIVE: ProfileSpec(
        mode=PermissionMode.ASK, recorder_mode="ask",
        allow_network=False, allow_agent_exec=True,
        sensitive_permissions=frozenset({Permission.NET_EGRESS, Permission.EXTERNAL_WRITE,
                                        Permission.FILE_DELETE, Permission.SCHEMA_MIGRATE})),
    PolicyProfile.CI_VERIFY_ONLY: ProfileSpec(
        mode=PermissionMode.LOCKDOWN, recorder_mode=None,
        allow_network=False, allow_agent_exec=False,
        sensitive_permissions=frozenset()),
}
```

`allow_network=False` for all four: it is the SandboxSpec default [VERIFIED sandbox/base.py:244-247] — the profile makes the default *explicit* per-profile rather than ambient, and `read_only`/`ask_on_sensitive` runs get the honesty statement in the isolation tri-state (base.py:875-893 [INVESTIGATOR #12]). **Constructor fail-closed rule** (test-pinned): a `ProfileSpec` whose `mode` grants a permission its own intent forbids cannot be written silently — `test_no_profile_grant_widens_its_mode` asserts `READ_ONLY.granted ⊆ _ALL_PERMS − {WRITE_HOT, WRITE_COLD, EXTERNAL_WRITE, FILE_DELETE, SCHEMA_MIGRATE, NET_EGRESS, MODEL_ESCALATE, CROSS_SESSION_READ}` and that each spec's mode is the matrix row named in D1.3.

### D1.11 The complete profile × enforcement-point map (name every consumer)

| # | Enforcement point (path:line) | read_only | workspace_write | ask_on_sensitive | ci_verify_only |
|---|---|---|---|---|---|
| 1 | `_check_permissions` agents/policy.py:284-302 | ● READ_ONLY matrix denies all writes | ● SAFE matrix denies EXTERNAL_WRITE etc. | ● ASK matrix denies SCHEMA_MIGRATE | ● LOCKDOWN matrix (backstop) |
| 2 | `_check_lockdown` policy.py:304-321 | ○ (not an air-gap profile — D1.3) | ○ | ○ | ◐ fires only if a context exists post-admission-refusal (defence in depth) |
| 3 | `_check_irreversible` policy.py:323-336 | ○ | ● (SAFE selection) | ○ | ◐ (via LOCKDOWN selection, n/a in practice) |
| 4 | `_check_paths` policy.py:338-358 | ● (ambient) | ● (the "deny outside workspace" half) | ● | n/a |
| 5 | operator hot rules policy.py:360-395 | ● (independent; profile disables nothing) | ● | ● | ● |
| 6 | `_needs_gate` policy.py:487-539 | ◐ new named READ_ONLY branch (no gate) | ○ SAFE not branch-keyed (falls through :539 as today) | ◐ new sensitive-set branch (D1.6) | n/a (never reached — admission refuses) |
| 7 | gate open/attested clearance builtin.py:422-476,507-519 | ● stamps profile keys | ● | ● (`source:"human_gate"` when attested) | n/a |
| 8 | `compute_grants` pipelines/base.py:277-294 | ◐ operand available; None for this profile | ◐ None | ◐ None | ● empty ceiling → all refusals |
| 9 | `require` −32006 base.py:265-271 | inherited | inherited | inherited | ● |
| 10 | recorder PolicySpec core.py:114-142 | ● mode="plan" + profile key in policy dict | ● "accept_edits" | ● "ask" | ● `paa record run` refuses |
| 11 | proxy per-call proxy.py:416-441 | ● via PLAN + denial stamps | ● | ● via ask + `denied_unattended` | n/a |
| 12 | sandbox posture sandbox/base.py:214-247 | ● explicit `allow_network=False` | ● | ● | ● (no sandbox ever boots) |
| 13 | MCP auth refusal mcp/server.py:693-718 | ● profile stamp iff configured | ● | ● | ● |
| 14 | model escalation config.py:682, models/router.py:216-219 | ● inherits READ_ONLY posture | ● SAFE | ● ASK | ● LOCKDOWN |
| 15 | verify-only door cli/main.py:1428-1429 (`paa attest`/`paa verify`) | n/a | n/a | n/a | ● the only allowed activity (the door already exists; the profile refuses everything else) |

Every ●/◐ in the table is exercised by a named test in D7 — **the table is testable**: `test_profile_implies_its_mode` + the mapping-table test assert column 1..4 resolve to the named functions' behavior.

### D1.12 What is explicitly NOT done (and why)

1. **No `.paa/policy.toml`, no operator-configured profile contents** — T-013 (P1.2, gated on "policy semantics stabilize" [NPS:296]). The profile set is code-reviewed data (like `_MODE_GRANTS`), not a user file.
2. **No `SandboxSpec.workspace_read_only` field** — the honest OS-level read-only workspace mount would be container-backend-only (subprocess cannot enforce [VERIFIED sandbox/base.py:217-219 docstring + backend honesty rows]); the policy-layer scan (D1.6) is the v1 teeth; the residual risk is stated in D4 and the record's honesty block, not papered over.
3. **No changes to `coder/permissions.py`** — the second taxonomy is consumed via the recorder-mode mapping (D1.5); a new coder mode would multiply the vocabulary the investigator flagged as already-confusable.
4. **No changes to `policy_digest()`/`PolicySpec`'s four core fields** — T-002R's digest door (70571bd) is frozen; the profile rides as an additive key *inside* the stamped dict (D1.5).
5. **No new `EventType`, no `_PHASE_MAP`/`TERMINAL_EVENTS` change** — POLICY_BLOCKED reused for admission refusals (terminal already); no replay.py change; no test_replay.py strategy edit (paa-ledger-event's condition for that edit is not met).
6. **No recovery test addition** — no new in-flight state is introduced (no new event type, no phase change, no non-terminal new event); POLICY_CLEARED's existing in-flight coverage stands [VERIFIED tests/ledger/test_recovery.py:75]. The SKIPPED_* pinning clause is likewise inapplicable (no skipped/refused-lineage exemptions involved). Both clauses' non-applicability is recorded here per the skill's "record the reason rather than skip silently" practice.
7. **No `paa init` wizard step for profiles** — the wizard is init-pinned (main.py:1457-1497) and the citation lock makes edits there expensive; an operator sets `PAA_POLICY__PROFILE` in .env directly (the wizard's own mode step already teaches the env contract).
8. **No enforcement at the `paa agent`/coder door or `paa eval run`** for `ci_verify_only` (OPEN-FOR-ORCH Q2/Q3) — v1's "no agent execution" refusal covers the task path, facade, MCP, and the record door; the residual doors are listed in D4.
9. **No normalization of profile strings anywhere** (no `.lower()`, no `.strip()`) — the vocabulary is the spec strings, exact.

---

## D2. Failure-mode table

| Failure / abuse scenario | Behavior before (HEAD 574ed36) | Behavior after | Covered by test |
|---|---|---|---|
| Unknown profile name at settings load (`PAA_POLICY__PROFILE=nonsense`) | env var silently no-ops (`extra="ignore"` [VERIFIED config.py:948]; the field doesn't exist) | `get_settings()` raises ValidationError naming the four valid values; every door that calls `_settings_or_refuse` prints it | `test_policy_profile_conflicting_mode_refused` + new config test `test_unknown_profile_value_refused_at_settings` |
| Unknown profile at CLI (`paa profile show nonsense`) | no verb exists | exit 1, exact two-line refusal (D1.7) | `test_profile_show_unknown_exits_1`, `test_profile_set_unknown_exits_1` |
| Hostile label shapes ("READ_ONLY", " read_only", "../read_only", "") | n/a | refused, never normalized, at resolve()/settings/CLI | `test_unknown_profile_refused_not_normalized` (parametrized) |
| Profile label with no enforcement (NPS:252) | n/a (labels don't exist) | impossible to ship: mapping-table test asserts each profile implies a matrix row + recorder mode + at least one named check; ci_verify_only's `allow_agent_exec=False` is load-bearing-tested | `test_profile_implies_its_mode`, `test_no_profile_grant_widens_its_mode` |
| `PAA_POLICY__MODE` conflicts with `PAA_POLICY__PROFILE` | n/a | ValidationError at settings load with the exact D1.4 message (fail-closed; no precedence puzzle) | `test_policy_profile_conflicting_mode_refused` |
| Tampered/altered profile digest (profiles.py edited after records exist) | n/a | old ledger rows keep old digests (identity, not authenticity); current-run rows carry current digest; drift is detectable by re-running the digest-determinism test against the new code — the hash chain + record digest door (T-002R) remain the integrity layer | `test_digest_is_deterministic_and_distinct` (digest stability), D4 residual stated |
| `read_only` plan with a declared WRITE_HOT step | allowed (no mode denies workspace writes [VERIFIED types.py:546-547]) | `_check_permissions` blocks, reason names READ_ONLY | `test_read_only_blocks_declared_writes` |
| `read_only` plan with undeclared `rm -rf build/` | **allowed** (the gap D1.6 fills) | `_check_read_only` blocks ("file removal") | `test_read_only_blocks_undeclared_rm` |
| `read_only` plan with `git commit -m x` | allowed | blocked ("git mutation") | `test_read_only_blocks_git_mutation_allows_git_read` |
| `read_only` plan with `echo hi > f` vs `cmd 2>&1` | both allowed | first blocked, second allowed (fd-dup exclusion) | `test_read_only_blocks_redirection_but_not_fd_dup` (vector set from D1.6) |
| `ci_verify_only` + `paa submit` | task would plan and execute | terminal POLICY_BLOCKED before planning, exact reason (D1.9) | `test_ci_verify_only_admission_emits_policy_blocked_before_planning` |
| `ci_verify_only` + facade capability call | runs (no policy operand at mints) | −32006 via empty ceiling | `test_require_raises_32006_on_empty_ceiling` |
| `ci_verify_only` + MCP tools/call | runs (ceiling only LOCKDOWN-aware) | −32002 via ceiling ∅, mode named | `test_mcp_ci_verify_only_refuses_with_32002` |
| `ci_verify_only` + `paa record run --profile ci_verify_only` | wraps a harness | exit 1, exact refusal (D1.9 iii) | `test_record_run_refuses_ci_verify_only` |
| ASK-mode interplay: sensitive capability under `ask_on_sensitive`, attended | gates only at risk ≥ 0.5 (implicit) | gates deterministically on the declared sensitive set, reason names the capability | `test_ask_on_sensitive_gates_declared_sensitive_capability` |
| ASK-mode interplay: unattended | proxy denies ask-outcome calls (`denied_unattended`) | unchanged (existing behavior preserved and pinned) | existing proxy tests + `test_a_declared_egress_permission…` family stays green |
| LOCKDOWN precedence abuse (mode LOCKDOWN + profile workspace_write) | n/a | refused at settings load (D1.4) — profile cannot silently widen an explicit air-gap | `test_policy_profile_conflicting_mode_refused` |
| Old records/events after upgrade | replay fine | replay identically: fold ignores new payload keys [VERIFIED replay.py:232-234]; policy dicts with the profile key rebuild via `policy_from_summary` (reads 4 keys) | `test_legacy_shape_still_replays`, existing suites green (additive fields safe: `**payload`/`payload.get` spreads [INVESTIGATOR §4.5 list]) |

---

## D3. Load and scalability analysis

- **Resolution cost per call: zero.** `PROFILE_SPECS`/`PROFILE_DIGESTS` are module-level frozen constants; profile→mode binding happens once at settings load (lru-cached `get_settings` [VERIFIED config.py:1109-1110]); `AgentContext.profile` is a field read. No locks, no DB rows, no I/O — concurrency-neutral, and the policy stage's own 50 ms latency budget [VERIFIED config.py:436-437 `latency_budget_ms`] is untouched.
- **Emitter cost:** one `canonical_json` + `sha256` over the plan steps per POLICY event (plan digests are KBs → microseconds). The gate/attest paths already emit `risk_score` conditionally; the profile keys are three small strings. At 10x/100x task volume this is noise against the append transaction itself.
- **Replay cost: zero change.** The fold's POLICY arm reads two keys [VERIFIED replay.py:232-234]; unknown keys are ignored — replay over a 100x-larger history with profiled events has identical asymptotics.
- **Recovery cost: zero change.** POLICY_BLOCKED remains terminal; admission-refusal lineages settle exactly once in the existing sweep path (no new in-flight class).
- **Memory:** one frozen dict of four small dataclasses + four 64-hex strings, module-lifetime. Nothing per-run.

---

## D4. Security / threat model

**Trust boundary:** the profile is an *operator* configuration (env/.env) — same trust level as `PAA_POLICY__MODE` today. Whoever can write .env can already choose LOCKDOWN or HIGH_RISK; profiles do not move that boundary, they make a reviewed bundle of posture choices nameable and auditable.

- **Who can set it:** the operator (env/.env owner). The runtime never mutates it (the CLI verb prints the env line — no hidden state writes, D1.7). Hostile-input class: unknown/injected strings are refused at three doors (D2 row 1–3); no normalization means `"READ_ONLY "` can't smuggle in as `"read_only"`.
- **Downgrade vs escalation:** profile→stricter-mode changes (workspace_write→read_only, anything→ci_verify_only) are safe contractions and need no gate. Escalations (read_only→workspace_write) require an .env edit + process restart — mid-run escalation is structurally impossible because settings are lru-cached once per process [VERIFIED config.py:1109-1110] and `AgentContext.profile` is fixed at construction. Every POLICY decision row of a profiled run carries `profile` + `profile_digest` (D1.9) — **an escalated run leaves its escalated posture in the evidence**, so post-hoc audit sees exactly which rules were in force per decision.
- **The LOCKDOWN-widening trap (Amendment 2's raison d'être):** without the conflict validator, `PAA_POLICY__MODE=LOCKDOWN` + `PAA_POLICY__PROFILE=workspace_write` would resolve to SAFE posture — granting NET_EGRESS the air-gap denied. Refused at load (D1.4); test-pinned.
- **Digest binding — what it buys and what it doesn't:** `profile_digest` is a content address (integrity of *identity*: two runs claiming profile "read_only" with different digests are different rule-sets). It is **not** authenticity — the digest is computed from the code that enforces, so a modified profiles.py produces self-consistent (wrong) digests. Authenticity remains the ledger hash chain (payload → event hash → prev_hash [VERIFIED events.py:117-121 compute_event_digest binds payload]) and, for records, the T-002R digest door. Same limitation the mandate's `policy_version` already lives with [VERIFIED mandate.py:224-225]; no new weakness is introduced.
- **Residual risks, stated:** (1) undeclared-mutation coverage is pattern-based — a mutation shape absent from `_READ_ONLY_MUTATION_PATTERNS` passes (mitigation: refuse-first FP policy + the table is test-vectorized and review-diffable); (2) the workspace is still an OS-writable directory in the sandbox under read_only (container backends could mount it read-only — explicitly not done, D1.12.2); (3) `ci_verify_only` v1 does not guard `paa eval run` or the coder door (Q2/Q3) — "no agent execution" is enforced at the task/facade/MCP/record doors, and the doctor row makes the configured posture visible.
- **Attacker capabilities considered:** malicious plan content (pattern scans + anti-goals unchanged, now under READ_ONLY too); metadata/payload shadowing (blocked-payload keys placed after the error spread, D1.9.1, following the reserved-key rule [VERIFIED orchestrator.py:346-356]); env-var injection via harness child env (unchanged surface; profile never enters `child_env_for_run` [VERIFIED recorder/core.py:145-160]).

---

## D5. Rollout, migration and rollback

- **Landing order (3 commits, mirroring investigator §9, adjusted):**
  1. `ledger/profiles.py` + `core/types.py` (READ_ONLY row) + `config.py` (field + validator) + mapping/digest/config tests — pure data, no emitters touched.
  2. POLICY_*/gate payload fields at `pipelines/builtin.py` + `mcp/server.py` (param + ceiling + stamp) + `tests/ledger/test_policy_events.py` golden + facade ceiling in `pipelines/base.py` + admission refusal in `orchestrator.run` + `_check_read_only`/`_needs_gate` in `agents/policy.py` + `AgentContext.profile` + runtime wiring.
  3. `paa profile` verb (`cli/profile.py` + main.py registration) + doctor row + mediated tail (Tier-B per ORCH).
- **Migration: none.** No SQL column, no snapshot, no event rewrite — additive payload keys only; the schema-parity lock is not engaged (mandate precedent [INVESTIGATOR §1.2, AGENTS.md:97-102]).
- **Old data replay:** verified by construction (fold ignores unknown keys [VERIFIED replay.py:232-234]) and pinned by `test_legacy_shape_still_replays` (HEAD's exact payload shapes fold to identical projections). Old records: `policy_from_summary` ignores the profile key; `verify_record` recomputes digests over stamped data, so profile-bearing records verify.
- **Compatibility window:** events emitted during the window without profile keys (profile unset) and with them (profiled runs) coexist freely — absence is meaningful ("no profile"), presence is evidence.
- **Rollback:** `git revert` the three commits in reverse order. Consequences, all benign: (a) payloads already carrying profile keys replay identically (fold-ignored); (b) records with `profile` inside the policy dict keep verifying (digest over stamped data); (c) `PAA_POLICY__PROFILE` in .env becomes a silent no-op again (`extra="ignore"`) — the known lie returns **only during the rollback window**; the rollback note must say "unset PAA_POLICY__PROFILE when rolling back" (one line in the ADR's Consequences).

---

## D6. Observability

- **Ledger rows (primary evidence):** every POLICY_CLEARED / POLICY_BLOCKED / SECURITY_VIOLATION / AWAITING_HUMAN_ATTESTATION payload on a profiled run carries `profile`, `profile_digest`, `profile_version`, `source`, `action`, `target` (D1.9.1) — queryable through the existing `paa ledger`/`/tasks/{id}` surfaces without new tooling; `source` finally makes "deterministic rule vs human gate" a field, not prose inference from `released_by`.
- **Doctor rows:** `policy profile` row (value + 12-hex digest prefix) beside `permission mode` (D1.7) — the operator sees the effective posture on the same table that already shows the live substrate, never a stale setting.
- **`paa profile show`** is the observability door for the *mapping* itself (mode, grants, denied set, recorder mode, sandbox posture, digest, version).
- **Structured logs:** the admission refusal path logs via the existing emit path (`POLICY_BLOCKED` row is the record); no new log line is added except mirroring `policy.blocked` [VERIFIED policy.py:260-264] with the profile in the reason string (the blocked reason already names the profile for read_only refusals via the check's message). No metric/alert changes — the run's existing dashboards read the same events.
- **Record surface:** mediated runs carry the profile inside the summary's policy dict + its digest (D1.5) — visible to `paa record verify` and the proxy denial rows.

---

## D7. Test strategy

**House golden pattern followed** [VERIFIED tests/ledger/test_extension_events.py:46-114: module-level `GOLDEN_PAYLOADS`, `v` in every row, byte-stable shape, "a version bump requires updating these rows in the same commit"]: T-005 **creates** `tests/ledger/test_policy_events.py` (no POLICY golden exists today [INVESTIGATOR §4.5 — verified: golden files exist only for coder/extension/pipeline-package/mandate families]).

**New test files (all must FAIL before implementation — imports of `paa.ledger.profiles`/missing payload keys/missing verb make them red at HEAD):**

1. **`tests/ledger/test_profiles.py`** — the mapping-table test (4 profiles × denied/allowed capabilities) + digest + hostility:
   - `test_four_profiles_resolve` (vocabulary == the four NPS strings, in order)
   - `test_unknown_profile_refused_not_normalized` (parametrized: `READ_ONLY`, `" read_only"`, `"read_only "`, `"read-only"`, `"../read_only"`, `""`, `"read_only; rm -rf"` → refuse, message names the vocabulary)
   - `test_profile_implies_its_mode` (the four profile→mode bindings of D1.3; injective)
   - `test_no_profile_grant_widens_its_mode` (READ_ONLY grant set excludes every write/egress/delete/DDL/escalation permission; each spec's mode == its matrix row)
   - `test_read_only_grants_exclude_every_write_permission` / `test_workspace_write_allows_workspace_writes_and_denies_external` / `test_ask_on_sensitive_sensitive_set_gates` / `test_ci_verify_only_refuses_agent_exec` (`allow_agent_exec is False`, recorder_mode None)
   - `test_recorder_modes_mirror_policy_modes` (`{"plan","accept_edits","ask"} ⊆ POLICY_MODES` — the mirror test, no import of profiles into recorder)
   - `test_digest_is_deterministic_and_distinct` (resolve twice → byte-identical spec + equal digest; four digests pairwise distinct; digest == recompute over `profile_payload`)
   - `test_sensitive_set_is_the_declared_four` (OPEN-FOR-ORCH Q4 pinned here)
2. **`tests/ledger/test_policy_events.py`** — the golden payload file (paa-ledger-event compliant):
   - `GOLDEN_PAYLOADS` rows: `policy_cleared.attested`, `policy_cleared.agent`, `policy_blocked.pipeline`, `policy_blocked.mcp_auth`, `gate.question` — literal dicts with fixed 64-hex placeholder digests, every row carrying `"v": 1` and the D1.9.1 field names (`source` ∈ {"deterministic_rule","human_gate"}, `action`, `target.kind=="plan"`)
   - `test_golden_rows_cover_all_emitters` (5 rows, keyed exhaustively)
   - `test_every_golden_row_carries_v1`
   - `test_golden_payloads_round_trip_canonical_json` (byte-stable, keys reordered → identical bytes)
   - `test_profile_fields_absent_when_no_profile` (emitter-level: PolicyStage run with `profile=None` → payload has NO profile keys and matches the legacy golden row)
   - `test_profile_fields_present_when_configured` (profiled ctx → the three keys + digest equals `PROFILE_DIGESTS[profile]`)
   - `test_blocked_and_security_violation_share_shape` (same builder → both event types carry the same shape)
   - `test_legacy_shape_still_replays` (HEAD's exact payloads — copied verbatim from the current emitters — fold to identical `policy_decision`/`policy_reason` via `apply_event`)
   - recovery clause: **not triggered** — no new in-flight state (reason recorded here and in the file docstring per the skill's no-silent-skip practice); SKIPPED_* clause: inapplicable, same note.
3. **`tests/agents/test_policy.py` (additive to existing file)** — the read_only/sensitive teeth:
   - `test_read_only_blocks_declared_writes` (WRITE_HOT plan → blocked, reason names READ_ONLY)
   - `test_read_only_blocks_undeclared_rm` / `test_read_only_blocks_git_mutation_allows_git_read` (`git status --short` passes, `git commit` blocks, `git branch --list` passes, `git branch tmp` blocks)
   - `test_read_only_blocks_redirection_but_not_fd_dup` (the D1.6 vector set)
   - `test_read_only_never_gates_clean_plans` (grep/ls/cat plan → gate False, named branch)
   - `test_ask_on_sensitive_gates_declared_sensitive_capability` (NET_EGRESS-declaring step → gate True, reason names the capability; risk 0.1 — proves the set, not the threshold, gates)
4. **`tests/agents/test_orchestrator.py` (additive)** — `test_ci_verify_only_admission_emits_policy_blocked_before_planning` (submit+run under ci_verify_only: first non-mandate event is POLICY_BLOCKED with discriminator `"profile-admission"` and the exact reason; NO PLAN_COMPILED/CONTEXT_* events; projection phase BLOCKED).
5. **`tests/cli/test_profile_cli.py` (new)** — the verb doors (house CliRunner pattern [VERIFIED tests/cli/test_cli.py:121-126]):
   - `test_profile_list_names_four` · `test_profile_show_resolves_read_only` (mode + grants + digest + "plan" printed) · `test_profile_show_unknown_exits_1` (exact refusal text) · `test_profile_set_prints_env_line` (`PAA_POLICY__PROFILE=read_only` in stdout) · `test_profile_set_unknown_exits_1` · `test_doctor_row_shows_profile` (row appears beside permission mode; `none (mode-only)` when unset)
6. **`tests/pipelines/test_profile_grants.py` (new)** — `test_ci_verify_only_ceiling_is_empty` · `test_require_raises_32006_on_empty_ceiling` (`wire_code == -32006`) · `test_other_profiles_constraint_is_none`
7. **config conflict tests** (implementer locates the existing settings test module; expected `tests/test_config.py`): `test_policy_profile_conflicting_mode_refused` (exact D1.4 message) · `test_unknown_profile_value_refused_at_settings` · `test_profile_with_matching_mode_parses`
8. **`tests/mcp_server/` (additive)** — `test_mcp_ci_verify_only_refuses_with_32002` + assertion that `_journal_auth_refusal`'s payload gains `source` and (when configured) profile keys without breaking the existing POLICY_BLOCKED query fixture [VERIFIED tests/mcp_server/conftest.py:90-95 per INVESTIGATOR].

**Existing tests that must stay green (the additive contract):** `tests/ledger/test_replay.py` (empty-payload spreads), `tests/ledger/test_recovery.py`, `tests/pipelines/test_builtin.py:120`, `tests/agents/test_policy.py:1230,1271`, `tests/agents/test_orchestrator.py:1062`, `tests/integration/test_end_to_end.py:60,102,192`, `tests/cli/test_cli.py` mode-verb tests [INVESTIGATOR §4.5 list + VERIFIED test_cli.py:121-126].

**Scoped run command for the implementer (after landing):**
`.venv/bin/python -m pytest tests/ledger/test_profiles.py tests/ledger/test_policy_events.py tests/agents/test_policy.py tests/agents/test_orchestrator.py tests/pipelines/test_profile_grants.py tests/cli/test_profile_cli.py tests/mcp_server -q` — plus ruff/mypy on the touched files. NOT-RUN by me (gate in flight).

---

## Write-set declaration for the implementer

### TIER A — pre-approved by the plan's T-005 row (plan §E line 73: `profiles.py` new, `core/types.py`, `config.py`, `cli/main.py`)

| File | Change |
|---|---|
| `src/paa/ledger/profiles.py` | NEW — D1.2/D1.10/D1.9.2 (vocabulary, ProfileSpec table, resolve, digests, sensitive set) |
| `src/paa/core/types.py` | `PermissionMode.READ_ONLY` member + `_MODE_GRANTS` row + SPEC DEVIATION (docs/adr/0056) comments |
| `src/paa/config.py` | `PolicySettings.profile` field + `_profile_implies_its_mode` validator |
| `src/paa/cli/main.py` | registration line + comment after `skills` (~:1454, before init banner); doctor row after :466; `paa mode` help string gains `read_only` (:725-727) |
| `src/paa/cli/profile.py` | NEW — the three verbs (D1.7) |
| `src/paa/pipelines/builtin.py` | the four payload builders (:448-464, :487-505, :507-519, :521-536) gain the D1.9.1 fields; `plan_digest` helper; `canonical_json` import |
| tests + docs | D7 files; `docs/modules/ledger.md` POLICY payload section; `docs/adr/0056-policy-profiles-over-mode-taxonomy.md` (spec below) |

### TIER B — REQUIRED-EXTENSION: design-necessary files outside the plan's abbreviated row (each change is additive and ≤ ~20 lines; **ORCH blessing requested as part of W2 wave start; if refused, implementer posts NEED and lands Tier A + the parts of Tier B owned by files already claimed**)

| File | Change | Why it cannot be avoided |
|---|---|---|
| `src/paa/agents/base.py` | `AgentContext.profile: PolicyProfile | None = None` field | the emitters and `_needs_gate` read the profile from the context; `extra="forbid"` means the field must exist [VERIFIED base.py:225] |
| `src/paa/agents/policy.py` | `_READ_ONLY_MUTATION_PATTERNS` + `_check_read_only` + checks-tuple entry + `_needs_gate` READ_ONLY/sensitive branches | NPS:252 teeth for read_only/ask_on_sensitive at the plan gate (point #1/#6); PINNED_ANCHORS `policy.py:242` does not move (insertions below `handle`'s signature) |
| `src/paa/agents/orchestrator.py` | `self._profile` (construction), `AgentContext(..., profile=...)` at :565-573, admission refusal at top of `run()` (:462, after :481 load, before :498 dispatch) | ci_verify_only's primary refusal door (i) |
| `src/paa/pipelines/base.py` | `PROFILE_CAPABILITY_CEILING` constant | the facade leg of the dual refusal (ii); layering keeps `Capability` out of ledger/profiles.py |
| `src/paa/mcp/server.py` | `policy_profile` kwarg (:462-474), `_policy_ceiling` profile arm (:808-818), auth-refusal stamp (:703-718) | brief-mandated verification target; refusal (ii′) + evidence row 5 |
| `src/paa/runtime.py` | wire `settings.policy.profile` into the orchestrator and MCP server constructions (sites at :673/:830/:933 region) | settings are the only profile source; without this the field never reaches enforcement |

### TIER C — MEDIATED-TAIL (proposed; highest ownership risk; land last; if ORCH defers, the mapping still exists as data and D1.5's consumers are a follow-up with NEED posted)

| File | Change |
|---|---|
| `src/paa/recorder/core.py` | `PolicySpec.profile: str | None = None` field + `__post_init__` vocabulary check + `to_json` additive key |
| `src/paa/cli/record.py` | `--profile` option (mirror of `--mode` :108-113/:151), `ci_verify_only` refusal, PolicySpec wiring |
| `src/paa/recorder/proxy.py` | denial-payload profile stamp from the retained summary (:416-441) |

**Forbidden:** `ledger/store.py` (appends stay there [skill rule]); `ledger/replay.py` (no change needed); `ledger/events.py` (canonical_json frozen — hashing change would be a data migration); `coder/permissions.py`; `recorder/record.py`'s digest door; anything outside the tables above without a posted NEED.

**ADR to write:** `docs/adr/0056-policy-profiles-over-mode-taxonomy.md` — next free number (index ends at 0055 [VERIFIED docs/adr/README.md:22-73]).

- **Title:** "Policy profiles are a vocabulary over the mode taxonomy — four names resolve to enforcement, and `read_only` joins the grant matrix"
- **Class:** Direction (the RFC §9.1 defines six modes; P0.4 adds a profile layer; we extend `_MODE_GRANTS` with READ_ONLY rather than replace modes).
- **Sections:** Context (NPS:244-260 quoted; the two-taxonomy fact; the undeclared-mutation gap), Decision (Option A + the four bindings; READ_ONLY row; profile-implies-mode conflict refusal; dual ci_verify_only refusal with per-surface wire codes −32006 facade / −32002 MCP; additive payload fields incl. `v` reconciliation; recorder tail mapping; plan_digest), Consequences (READ_ONLY not in the RFC; rollback note incl. "unset PAA_POLICY__PROFILE"; digest-is-identity-not-authenticity; the residual-risks list from D4).
- **Inline SPEC DEVIATION citations to place:** `core/types.py` (enum member + matrix row), `ledger/profiles.py` module docstring, `agents/policy.py` (`_check_read_only` docstring cites it for the READ_ONLY scan), `pipelines/builtin.py` (payload-stamp block comment).
- **docs/modules/ledger.md:** add a "Policy decision payloads (P0.4)" subsection under the `events.py` section listing the additive keys, the golden file, and ADR-0056 (paa-ledger-event's docs requirement).

---

## Open questions for ORCH (ticket-ready)

- **Q1 (blocking, TIER B):** approve the six REQUIRED-EXTENSION files (agents/base.py, agents/policy.py, agents/orchestrator.py, pipelines/base.py, mcp/server.py, runtime.py). The plan's T-005 row lists four files; the feature the same row describes ("four profiles map to enforcement") cannot ship without the extensions — each is additive and ≤20 lines. If any is refused, the corresponding enforcement point stays ○/◐ and the record's map (D1.11) marks which tooth is missing.
- **Q2:** does `ci_verify_only` v1 also refuse `paa eval run` (evals drive harnesses = agent execution; evals domain is W2's T-006/T-007, sibling ownership)? Recommended: yes, as a one-line refusal in the eval run door, landed by T-006's implementer with the same reason string.
- **Q3:** profile wiring for the coder door (`paa agent --mode`) — recommend defer to a follow-up (coder taxonomy untouched in v1).
- **Q4:** sensitive-permission set `{NET_EGRESS, EXTERNAL_WRITE, FILE_DELETE, SCHEMA_MIGRATE}` — approve or amend before commit (a) lands; the test pins it.
- **Q5:** READ_ONLY grant set `{SANDBOX_RUN, SECRET_READ}` vs the stricter `{SANDBOX_RUN}` — recommend the investigator's set (reasoning in D1.3); one-row flip if the operator prefers least-privilege.

---

## Long-run test (standing orders #8)

- **Source:** `profiles.py` is the only new authority table; the mode matrix stays the single grant truth; the recorder mapping is data + mirror test. **Load:** constants + precomputed digests; 100x task volume adds µs-scale hashing per POLICY event and zero replay cost; no new locks/rows/queues. **Hostile:** unknown/hostile labels refuse at settings/CLI/resolve; payload-shadowing ordered away (spread-last rule); conflicting mode+profile refused at load. **Operability:** doctor + `paa profile show` expose the live posture; rollback = revert three commits, old events/records replay untouched. **Reversal:** reverting the fix fails `test_read_only_blocks_undeclared_rm` (the plan executes a mutating step) and `test_profile_fields_present_when_configured` (payloads lose the evidence keys) — the two tests that ARE the feature.

## §A Evidence appendix — commands run this session (read-only)

1. `git branch --show-current` → `evrt/w1r-reconcile-harden`; `git status --short` → only the two untracked briefs (no source touched).
2. `sed -n` reads: core/types.py:455-574; builtin.py:415-544; policy.py:240-539 + :44-115; pipelines/base.py:95-304; coder/permissions.py:30-149; recorder/core.py:80-199; recorder/proxy.py:115-150, 405-445; recorder/record.py:140-160, 595-615, 730-755; ledger/mandate.py:200-232, 270-290; ledger/events.py:30-45, 200-240; ledger/replay.py:150-240; cli/main.py:447-520, 700-745, 1400-1502; cli/record.py:108-151 (rg); config.py:410-450, 935-960; sandbox/base.py:210-250; mcp/server.py:690-720, 775-818; models/router.py:210-225; runtime.py:660-680; orchestrator.py:309-375, 462-585; compose.py:235-260.
3. `rg`: `compute_grants\(` src/ (3 hits); `CapabilitySet.mint|CapabilitySet\(` src/ (5 mint sites); `AgentContext\(` runtime/orchestrator (1 build site); `_policy_ceiling` (2 hits); `PermissionMode` conformance.py (BYPASS/ASK/AUTO uses); `TASK_REQUESTED|async def run|async def submit` orchestrator.py; `PolicySpec\(|--mode|POLICY_MODES` cli/record.py; `policy_from_summary` proxy/record; `def test.*mode|PAA_POLICY__MODE` tests/cli/test_cli.py; `_check_permissions|_MODE_GRANTS` tests/agents/test_policy.py; `class PolicySettings|mode: PermissionMode|get_settings|lru_cache` config.py; `profile|POLICY_` docs/modules/ledger.md (0 hits → section is new).
4. `date -u` → 2026-12-13T16:51:29Z (COMMS timestamps).
5. NOT RUN (orders): any pytest; any write outside this file + COMMS.
