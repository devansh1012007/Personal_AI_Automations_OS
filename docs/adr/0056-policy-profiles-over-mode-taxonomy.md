# ADR-0056: Policy profiles are a vocabulary over the mode taxonomy — four names resolve to enforcement, and `read_only` joins the grant matrix

## Status

Accepted

*Recorded 2026-12-13 by wave 2 of the 20261204-evidence-runtime campaign
(task T-005, P0.4) over the `evrt/w2-authority-harness` tree. The design
record is `docs/agent-ops/archive/20261204-evidence-runtime/reports/w2-deep/W2-DEEP-01-T-005-design.md`
(decisions D1.1–D1.12); ORCH blessed Tier A+B+C, the sensitive set
{NET_EGRESS, EXTERNAL_WRITE, FILE_DELETE, SCHEMA_MIGRATE}, and the
READ_ONLY grant set {SANDBOX_RUN, SECRET_READ} at 2026-12-13T16:57:51Z.*

## Context

NEW_PRODUCT_SPEC.md:244-252 ships "a small, understandable set of policy
profiles":

> - `read_only`: no workspace writes, no shell mutation, no Git mutation.
> - `workspace_write`: allow workspace-scoped edits and tests; deny writes outside the workspace.
> - `ask_on_sensitive`: require a human decision for configured high-impact capabilities; unattended request remains denied.
> - `ci_verify_only`: no agent execution; verify bundle and policy only.

> Rules must map to specific tool calls and sandbox capabilities. A string
> label that does not map to enforcement is not a policy profile.

Three facts forced the shape of the decision.

**1. Two permission taxonomies already exist.** The plan-path engine keys
off `PermissionMode` (AUTO/ASK/SUPERVISED/LOCKDOWN/SAFE/HIGH_RISK,
`src/paa/core/types.py:532`, `_MODE_GRANTS` beneath it); the
mediated recorder/coder surface keys off its own lowercase modes
(ask/accept_edits/plan/bypass, `POLICY_MODES` in
`src/paa/recorder/core.py:106`). A profile that named only one taxonomy
would leave the mediated surface profile-blind. Both taxonomies get a
mapping, and the second is mirrored by a test
(`test_recorder_modes_mirror_policy_modes`), never by an import — the
recorder already mirrors the permission engine by design, and a
ledger→recorder import would invert the layering for one constant.

**2. The grant matrix denies *declared* permissions only.** A READ_ONLY
plan step that declares nothing and runs `rm -rf build/` passes
`_check_permissions` (no required permission), passes `_check_lockdown`
(mode is not LOCKDOWN), passes `_check_irreversible` (mode is not SAFE),
passes `_check_paths` — and would execute. The spec *names* shell and Git
mutation for `read_only`, so the label must have teeth against undeclared
shapes (NPS:252 forbids shipping it without them).

**3. An operator can set a profile and a mode that disagree.** Profile
postures and operator-selected modes can be incomparable — READ_ONLY's
grant set {SANDBOX_RUN, SECRET_READ} is neither a subset nor a superset of
LOCKDOWN's {SANDBOX_RUN} — so "the stricter one wins" is not
well-defined, and letting a profile silently override an explicit
operator LOCKDOWN would be a widening path.

## Decision

**Profiles are a reviewed bundle of posture choices expressed as DATA over
the mode taxonomy** — not a new authority system, not a facade-only filter.
The vocabulary is exactly four names (`read_only`, `workspace_write`,
`ask_on_sensitive`, `ci_verify_only`), byte-equal to the spec strings,
never normalized, frozen in `src/paa/core/types.py:1063` (the enum;
re-exported unchanged by the profiles module) with the spec
table at `src/paa/ledger/profiles.py:125`.

1. **The four bindings** (each profile implies exactly one mode, total and
   injective, pinned by test):

   | Profile | mode | recorder mode | notes |
   |---|---|---|---|
   | `read_only` | READ_ONLY (new row) | `plan` | the only mode whose matrix denies every write |
   | `workspace_write` | SAFE | `accept_edits` | workspace writes granted, EXTERNAL_WRITE denied |
   | `ask_on_sensitive` | ASK | `ask` | the sensitive set gates a human deterministically |
   | `ci_verify_only` | LOCKDOWN (backstop only) | none | nothing runs anyway; the tightest posture if a context ever exists |

2. **`read_only` joins the grant matrix.** A new `PermissionMode.READ_ONLY`
   member (`src/paa/core/types.py:748`) with the row
   {SANDBOX_RUN, SECRET_READ} (`src/paa/core/types.py:841`): sandbox
   inspection plus vault reads; every write, egress, delete, DDL,
   escalation and cross-session permission denied. SECRET_READ cannot
   exfiltrate (the sandbox network is default-deny), which keeps the row
   one readable delta from LOCKDOWN's — not a second air-gap. This is a
   SPEC DEVIATION from RFC §9.1 (which defines six modes and no
   READ_ONLY): the profile layer selects a matrix row rather than
   replacing the taxonomy.

3. **Undeclared mutation teeth.** `_check_read_only`
   (`src/paa/agents/policy.py:388`, table at
   `src/paa/agents/policy.py:354`) scans the statement view for mutating
   command shapes — `rm`, `find -delete`, filesystem mutation, in-place
   edit, `tee`, output redirection (fd-dups excluded), Git mutation (list
   forms excluded), branch/tag mutation, package installation —
   refuse-first: a legitimate read-only need that trips a pattern uses
   another profile.

4. **The sensitive set gates before the risk threshold.** Under
   `ask_on_sensitive`, a plan step declaring any of {NET_EGRESS,
   EXTERNAL_WRITE, FILE_DELETE, SCHEMA_MIGRATE}
   (`src/paa/ledger/profiles.py:93`) gates a human in `_needs_gate`
   (`src/paa/agents/policy.py:574`) regardless of computed risk —
   "configured high-impact capabilities" is a property of the capability,
   not of a score. An unanswered gate parks the lineage AWAITING_HUMAN
   (ADR-0034 semantics); on the mediated surface the unattended ask
   remains `denied_unattended`, unchanged.

5. **A profile implies its mode; a conflicting explicit mode is refused at
   settings load.** The `PolicySettings.profile` field plus the
   `_profile_implies_its_mode` validator (`src/paa/config.py:523`) refuse
   `PAA_POLICY__PROFILE=read_only` + `PAA_POLICY__MODE=LOCKDOWN` (and any
   other mismatch) instead of precedence-resolving. No consumer needs a
   "profile overrides mode" branch: the settings object *is* the
   resolution, and the mandate's policy digest covers the profile-selected
   posture implicitly.

6. **`ci_verify_only` refuses agent execution at every door it owns**
   (dual admission refusal; per-surface wire codes):

   | door | enforcement | wire/exit |
   |---|---|---|
   | task submission | terminal `POLICY_BLOCKED`, discriminator `profile-admission`, before any planner/model call (`src/paa/agents/orchestrator.py:500`) | terminal lineage BLOCKED |
   | facade capabilities | the profile leg of the grant intersection, ceiling ∅ (`src/paa/pipelines/base.py:308`) → `require()` fails | −32006 |
   | MCP tool calls | `_policy_ceiling` profile arm (`src/paa/mcp/server.py:876`) → the existing ceiling-difference branch | −32002 (the operator's posture refused the call — the honest code there; −32006 would tell a pipeline author their manifest was wrong when it was the profile) |
   | `paa record run` | the wrap door refuses (`src/paa/cli/record.py:230`): mediating a harness is agent execution | exit 1 |

   `submit()` is deliberately not the refusal point: its contract is
   durability-first ("cheap and always succeed so the caller's request is
   durable before any work"); the refusal fires in `run()`, where work
   begins, and the terminal POLICY_BLOCKED is the visible, replayable
   record of it. v1 does NOT guard `paa eval run` or the coder door —
   deferred by ORCH (Q2/Q3) to a follow-up ticket.

7. **Every policy decision names its rule identity.** POLICY_*/gate
   payloads gain additive keys — `v` (1), `source`
   (`deterministic_rule` | `human_gate`), `action`, `target` (with the
   plan digest, content-addressing the decision's subject) always, and
   `profile` / `profile_digest` / `profile_version` iff a profile is
   configured on the run (`src/paa/pipelines/builtin.py:84`,
   `:185`). Absent keys mean "no profile", so old events replay
   identically (the fold reads only `decision`/`reason`). The `v: 1`
   stamp reconciles the MCP payload (which already carried it) with the
   builtin emitters (which did not) — ADR-0046's rule, now uniform. The
   digest is SHA-256 over `canonical_json` of the *effective* spec — the
   grants column is read from the matrix row itself, so the digest cannot
   drift from enforcement, because they are the same data.

8. **The mediated tail rides the record, frozen digest door untouched.**
   `PolicySpec.profile` is validated against the vocabulary and stamped
   into the policy dict only when set; the T-002R digest choke point
   (`record.policy_digest`) covers it with zero changes to the digest
   function; the proxy's denial rows name profile + digest recomputed over
   the retained summary, so a denial row and its summary can never
   disagree.

## Consequences

- **The `PolicyProfile` enum lives in the core vocabulary module.**
  SPEC DEVIATION from the original placement (this ADR's Decision said
  "frozen in `src/paa/ledger/profiles.py`"): the enum moved to
  `src/paa/core/types.py` and is re-exported unchanged by the profiles
  module, so importers, digests and payloads are byte-identical. The
  original placement forced `paa.agents.base` to import the ledger at
  import time; the ledger's init chain (`replay` → `paa.memory` →
  `creator`) re-enters `paa.agents.reasoning` while it is only partially
  initialized — a cycle invisible to a warm interpreter and fatal to a
  fresh one (`test_every_module_under_src_paa_imports_in_a_fresh_interpreter`
  is the lock that caught it). A vocabulary type that config, agents,
  ledger, pipelines, MCP and the CLI all name belongs in the vocabulary
  module; the spec rows, resolution and digests stay in
  `paa/ledger/profiles.py`.
- **READ_ONLY is not an RFC §9.1 mode.** `paa mode read_only` now
  resolves, and the mode verb's help names it. LOCKDOWN-specific
  enforcement does not auto-apply to READ_ONLY — READ_ONLY is a *write*
  posture, LOCKDOWN is an *air-gap* promise; conflating them would make
  `paa mode read_only` silently change network semantics.
- **A profile name with no enforcement point is unshippable.** The
  mapping-table tests (`tests/ledger/test_profiles.py`) pin every profile
  to its matrix row, recorder mode and named checks; adding a fifth member
  requires a spec row, test rows, the `paa profile list` golden and this
  index — in one commit.
- **`profile_digest` is identity, not authenticity.** A modified
  `profiles.py` produces self-consistent (wrong) digests; the ledger hash
  chain and the record digest door remain the integrity layer. The full
  payload is not stamped in events — reconstructing a historical digest is
  a `git checkout` of `profiles.py`, not a payload read.
- **Payload schema bump rule.** The golden rows in
  `tests/ledger/test_policy_events.py` are the v1 contract; a version bump
  updates them in the same commit (ADR-0046's rule).
- **Rollback.** Revert the three T-005 commits. Old events replay
  identically (fold-ignored keys); records with `profile` inside the
  policy dict keep verifying (digest over stamped data); `PAA_POLICY__PROFILE`
  in .env becomes a silent no-op again (`extra="ignore"`) — **unset
  PAA_POLICY__PROFILE when rolling back**.
- **Residual risks, stated:** undeclared-mutation coverage is
  pattern-based (a shape absent from the table passes; the FP policy is
  refuse-first and the table is test-vectorized); the workspace is still
  an OS-writable directory under `read_only` (an honest OS-level
  read-only mount would be container-backend-only and is explicitly not
  done in v1); `ci_verify_only` v1 does not guard the eval and coder
  doors (Q2/Q3) — v1's refusal covers the task path, facade, MCP surface
  and the record door, and the doctor row makes the configured posture
  visible.
