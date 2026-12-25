# W0-110 — Investigation: connect `.paa/policy.toml` to run / attestation / verification workflows

Repo examined: `/home/z/my-project/work/PAA` (clone at `f06d8a7f`, clean tree, read-only).
Issue: `issues/110.md` (feature, 2026-12-21). No files modified in the PAA clone.

---

## Summary verdict

The parser is complete, hostile-hardened, and deliberately **unwired**: `load_repo_policy()` has **zero call sites in `src/`** (grep over the whole tree: only its own module, `tests/ledger/test_repo_policy.py`, ADR-0057 and archived wave docs reference it). No `.paa/` directory exists in the repo (glob `.paa/**` → empty), so nothing repo-enforcing is committed — matching ADR-0057 decision 4 and the issue's prohibition. Every acceptance target is therefore **missing at the wiring level and existing at the parser level**: the run boundary (`RecorderCore.record`), the run record (`paa-record/1` summary + `policy_config` event — which already carries a *run*-policy digest door that is the perfect precedent), the attested bundle (`paa-attest-bundle/1`, additive-key precedent `isolation`), and the verify door (`paa verify` = `verify_bundle`, which has `--trust`/`--expect-head` but **no policy input**) all lack any repo-policy surface. The GitHub Action path can be extended **without touching `.github/workflows/`**: the composite action `.github/actions/paa-verify/action.yml` (inputs `bundle`, `signer_public_key_b64`, `expected_head`, `paa_pin`, `strict`) is *not* under the no-edit hotspot, its input set is pinned only as "these five exist" (additive inputs don't break the lock), and its own comment says verbatim that no repo-level trust policy file is enforced yet — that is precisely the hook. The one hard constraint: the action's executed copy comes from the **trusted checkout** (base ref), and the pull_request path pins the verifier via the workflow's literal `paa_pin` fallback `'75de5d6…'` (bundle-verify.yml:265), so a new `--policy` door goes live on pull_request only after a maintainer pin bump (a one-line workflow edit that should stay out of this issue's PR); `workflow_dispatch` already takes an operator `paa_pin` input (bundle-verify.yml:116-119) and can exercise the door immediately.

---

## Parser surface today (file:line)

All in `src/paa/ledger/repo_policy.py` (715 lines; module docstring lines 1-51 states the whole contract):

**Constants / authority ceiling (data, not prose — docstring lines 40-45):**

| Constant | Line | Meaning |
|---|---|---|
| `REPO_POLICY_VERSION = "paa-repo-policy/1"` | 86 | exact-match version tag |
| `SUPPORTED_CAPTURE_TIERS = ("T1",)` | 93 | cites `observe/bundle.py:56` `EVIDENCE_TIER` and `attest/bundle.py:512-514` (verifier refuses other tiers) |
| `SUPPORTED_HARNESS_MODES` | 100-104 | derived from `PROFILE_SPECS` recorder modes; **`bypass` excluded** (no PAA profile grants it) |
| `MAX_TRUST_ROOTS = 1` | 109 | cites `cli/attest.py` `--trust` single-key pin |
| `CAPTURE_BYTES_CEILING` / `CAPTURE_BYTES_FLOOR` | 116-117 | 8 MiB / 4096 — mirrors `config.py:623` `max_capture_bytes = Field(default=8*1024*1024, ge=4096)` |
| `MAX_POLICY_FILE_BYTES = 1_048_576` | 125 | pre-read size refusal |
| `SUPPORTED_EXPORT_MODES = ("manual",)` | 130 | only export path is `paa attest pack` |

**Declaration groups** (`_DECLARATION_GROUPS`, lines 135-144): `harness`, `capture`, `trust`, `tests`, `exclusions`, `approvals`, `budgets`, `retention` — **all eight required** (missing group ⇒ refusal, `load_repo_policy` lines 686-688), plus top-level `policy_version` (`_KNOWN_TOP_LEVEL_KEYS` 146-148). Parsers per group: `_parse_harness` (288-375, identity allow-list, wildcard-only versions 347-353, mode ceiling 366-370), `_parse_capture` (378-407), `_parse_trust` (410-441), `_parse_tests` (444-469, shape-only — pure restriction), `_parse_exclusions` (472-499, traversal-shape refusal via `_is_traversal_shaped` 276-285), `_parse_approvals` (502-543, `required` must be literal `true` 521-525, `permissions` resolved to `Permission` tokens 526-543), `_parse_budgets` (546-578, floor/ceiling), `_parse_retention` (581-606, manual-only).

**Return type / error taxonomy:**
- `load_repo_policy(path) -> RepoPolicy` (621-714): size caps (641-651), TOML decode + `RecursionError` conversion (652-672), one-pass all-reasons validation (674-700).
- `RepoPolicyMissing(PaaError)` (151-161) — named absence, kind `"missing"`.
- `RepoPolicyRefusal(PaaError)` (164-181) — carries `reasons: tuple[str, ...]`; rides `PaaError` details so `to_payload()` is ledger-writable.
- `RepoPolicy` frozen dataclass (199-219): `source`, `policy_version`, `harness: tuple[HarnessRule,...]`, `capture_tier`, `trust_root`, `required_commands`, `exclusions`, `approvals_required`, `gated_permissions: frozenset[Permission]`, `max_capture_bytes`, `retention_export`. `HarnessRule` (184-196): `identity`, `versions` (wildcard only), `mode`.

**Digest (exists):** `repo_policy_payload(policy)` (222-244) — canonical payload, **includes `source` path**; `repo_policy_digest(policy)` (247-260) — SHA-256 over `canonical_json(payload)` (same construction as the profile/mandate/record digest family, `paa.ledger.events.canonical_json`). Note: digest is a *content-and-origin* identity — byte-identical content at two paths digests differently (docstring 250-255; ADR-0057:166-171). This matters for verify-side comparison (see Open questions).

**Existing tests (exact file):** `tests/ledger/test_repo_policy.py` (668 lines, 36 `def test_` in 12 classes; ~70 collected cases via 6 parametrize blocks — the wave-5 report recorded "70 tests"): `TestTheGoldenLoad` (136), `TestTheGoldenDigestIsPinned` (187), `TestMissingVsBroken` (223), `TestUnreadableAndUndecodable` (251), `TestVersionGating` (274), `TestUnknownKeysRefusedByName` (298), `TestTheAuthorityCeiling` (335), `TestHarnessVersionsStance` (433), `TestHostileFileBounds` (462), `TestTypeMismatches` (507), `TestTraversalShapes` (563), `TestDuplicateAndShadowing` (602), `TestAllNineGroupsRequired` (632). Golden fixture `GOLDEN_POLICY_TOML` (lines 55-90) = the ADR-0057 example; builder helpers `_golden`/`_minimal_without` (99-133).

---

## Run boundary + record/verify surfaces today (file:line)

**Run boundary — three doors, one choke point:**
1. CLI `paa record run` — `src/paa/cli/record.py:128-223` (`record_run`), builds `PolicySpec` (350-365) and calls `core.record(...)` at 344-373. Catches `PaaError` → "record refused" + **exit 2** (377-379) — the fail-closed door already exists for any loader refusal.
2. Harness adapter — `src/paa/agents/command_adapter.py:206` (`CommandSubagentAdapter.run` → `self.recorder.record(...)`, `attest=False`); wired at `src/paa/agents/orchestrator.py:1771-1774`.
3. Thread engine `record=True` branch — `src/paa/thread/engine.py:969-971` (`RecorderCore(self._sandbox, home=self._home)`).
All three converge on **`RecorderCore.record`** (`src/paa/recorder/core.py:289-303`) — load the policy *once* here (or in a helper it calls) and every door inherits it, satisfying "paa record run and supported harness adapters load the repository policy" with one enforcement point.

**What the run records today:** `RunRecord.create` (`src/paa/recorder/record.py:493-539`) writes the `started` summary with `policy` (the run's `PolicySpec.to_json()`, core.py:163-187) and **`policy_digest`** (record.py:743, `policy_digest()` 145-155 — SHA-256 over canonical JSON of the *run* policy, a different concept from the repo policy). The `policy_config` event (core.py:341) is auto-stamped with the same digest at the append choke point (record.py:602-603). `PolicySpec` fields today: mode/allow/deny/ask/profile/tool_call_limit/cost_ceiling+prices/accept_mode (core.py:117-161) — **no repo-policy field**. `RecorderCore.record` flow: create+policy_config (332-341) → snapshots (343-353) → sandbox session (357-365) → exit → observe bundle (477-505) → attested bundle (515-527) → `finalise` (529-544).

**Run-record verification:** `verify_record` (`src/paa/recorder/record.py:759-916`) — the **policy-digest door (P0.1)** at 825-916: recomputes `sha256(canonical_json(summary.policy)) == summary.policy_digest`, recomputes every `policy_config` event stamp, and cross-compares the two surfaces. This is the exact mechanism a repo-policy digest would mirror. Documented in `docs/interfaces/record-format.md:83-108` ("Two additive facts ride inside `/1`, no schema bump, no new event kind").

**Attested bundle:** built by `RecorderCore._build_attested` (`core.py:561-634`) → `build_bundle` (`src/paa/attest/bundle.py:595-612`): embeds the observe bundle as evidence blob, the flight record as `extra_evidence` ("record" role, 610-626), `observed_command_rows`, and `isolation` (631). The **mandate section** (bundle.py:858-877) is built from `explicit_mandate(kind, requester_id, policy=get_settings().policy, workspace)` — the *runtime policy settings*, not repo policy; the `isolation` additive key (878-884) is the house precedent for adding a `repo_policy` key: "present when the builder was told one, absent otherwise, never a null-widened golden. The verifier checks digests and the chain, not the mandate's key set, so an older verifier still verifies this bundle." Six sections (886-934), chain over section digests (936-947), signed header (965-982).

**`paa verify` (the reviewer's door):** `src/paa/cli/attest.py:371-389` — args today: `bundle_dir`, `--trust` (signer pin), `--workspace`, `--expect-head`, `--json`; registered top-level at `src/paa/cli/main.py:2299` (`app.command(name="verify")(verify_command)`). Calls `verify_bundle(bundle_dir, trust_key=..., workspace=..., expect_head=...)` (`src/paa/attest/verify.py:584-600`) — offline, no network; `_resolve_trust_key` (319-349) accepts base64/key-file/key-path; `_expected_head_check` (352+) is the P4-1 precedent for adding a policy check. §6.3 exit contract `EXIT_BY_STATE` includes **`POLICY_REJECTED = 4`** (referenced at `action.yml:88-90`) — the natural verdict for a policy mismatch. Separate door `paa record verify` (`cli/record.py:483-557`) has **no §6.3 contract** and is a *forbidden token* in the Action (see below). §6.2 report item 4 "Policy profile/version" already reads the record summary's `policy`/`policy_digest` (`src/paa/report/model.py:241-259`) — the natural home for the repo-policy digest fact.

**GitHub Action (read in full):**
- `.github/workflows/bundle-verify.yml` (271 lines): thin by design (header 1-106). Triggers exactly `pull_request` + `workflow_dispatch` (109-123; dispatch inputs `bundle`, `paa_pin` default `'75de5d641595d24dae74d772cdff961c5bb9d528'`, `strict`). Two checkouts: tree under test (142-150) + **trusted gate checkout** `paa-verify-trusted/` of `github.event.pull_request.base.sha || github.sha` (152-167). Detection/named-skip step (169-214). Verify step `uses: ./paa-verify-trusted/.github/actions/paa-verify` with `bundle`, `signer_public_key_b64: ${{ secrets.ATTEST_SIGNER_PUBLIC_KEY_B64 }}`, `expected_head`, `paa_pin: ${{ inputs.paa_pin || '75de5d6…' }}` (237-270).
- `.github/actions/paa-verify/action.yml` (composite, 323 lines): inputs at 101-140 — **no policy input**; its own documentation at **36-45** states the gap verbatim: *"There is no repo-level trust policy file in the runtime yet (the config module carries no trust keys); this action does not pretend to enforce one."* The verify step invokes `paa verify "$PAA_BUNDLE" --trust "$PAA_TRUST" --expect-head "$PAA_EXPECTED_HEAD" --json` (248-268) — env-passed, never interpolated. `binding_check.py` subcommands `check`/`verdict`/`summary` (301-539) are the report-side second door.
- `docs/interfaces/attested-bundle-spec.md:275-281` repeats the honest "no repo-level trust policy file in the runtime yet" — doc to update when wiring lands.

**What tests/ci pins about the no-edit hotspot** (`tests/ci/test_workflow_shape.py`, 736 lines; plus `test_action_steps.py`, `test_binding_check.py`, `test_trusted_gate_steps.py`):
- Triggers exactly the two (104-113); no `pull_request_target` (115-117); `contents: read` only (125-133); forbidden capability tokens incl. **`"paa record verify"`** (51-63) — the action must keep consuming only `paa verify`.
- All third-party actions digest-pinned (170-205); `paa_pin` default must be a **40-hex digest** (207-224) — the *shape* is pinned, **not the value** (no test pins `75de5d6…`).
- Strict fail-closed defaults pinned at three lines (245-271).
- **`test_the_action_is_a_composite_action_with_the_five_inputs` (275-279) asserts the five inputs *exist* (a `for` loop, not an exact-set assertion)** — adding a `policy`-style input does **not** break the lock; a new pin for the new input's default would follow house style.
- binding script is the verdict brain (281-288) and imports **stdlib only** (290-295 — `argparse/json/os/re/sys/unicodedata/pathlib`; `tomllib` is stdlib and would be admissible).
- Only secret is `ATTEST_SIGNER_PUBLIC_KEY_B64` (299-307); `expected_head` wiring (309-313); trusted-checkout pins (333-368); detection/named-skip vocabulary (444-479).
- `test_action_steps.py:45-100` *executes* the bash gates for real (trust-missing refusal etc.).

**Callers / half-plumbing search (verified):** `load_repo_policy` — no callers in `src/` or `tests/` beyond `tests/ledger/test_repo_policy.py`. `"policy_digest"` elsewhere is the *run*-policy digest (recorder/record.py, report/model.py) — a different, established concept (good: the naming space for the repo-policy digest must stay distinct, e.g. `repo_policy_digest`). No `.paa/policy.toml` anywhere in the repo.

---

## Gap analysis per acceptance criterion

| # | Acceptance criterion | State | Evidence |
|---|---|---|---|
| 1 | `paa record run` + harness adapters load policy, fail closed on malformed/unsupported | **Missing** (wiring) / **Exists** (parser + refusal vocabulary) | No `load_repo_policy` call sites (grep). Fail-closed door exists: `cli/record.py:377-379` catches `PaaError` (both `RepoPolicyMissing` and `RepoPolicyRefusal` are `PaaError`) → exit 2. Choke point `RecorderCore.record` (core.py:289) covers CLI (cli/record.py:344), command adapter (agents/command_adapter.py:206), thread engine (thread/engine.py:971). |
| 2a | Allowed harness/version enforced | **Missing** | Parser validates identity allow-list (repo_policy.py:288-375); nothing at the run boundary compares `command[0]`/argv to `policy.harness` rules. Version pins are *refused at parse* (347-353) — the runtime records argv, not versions (recorder/record.py:726-738, run_started data 528-538). |
| 2b | Capture tier enforced | **Partial** | Runtime emits only T1 (`observe/bundle.py:56`); the attested-bundle verifier refuses any non-T1 tier (`attest/bundle.py:512-514`). Parser accepts only T1. So tier is *architecturally* T1 — but no check binds the *policy's* tier to the run/bundle. |
| 2c | Trust roots enforced | **Missing** | Parser: exactly one root (repo_policy.py:410-441). Verifier pins one key per invocation (`--trust`, cli/attest.py:373-377) — but nothing compares `policy.trust_root` to the pinned key at verify time. |
| 2d | Required checks enforced | **Missing** | Parser shape-only (444-469). The bundle's `tests` section carries observed/asserted rows (bundle.py:915-931); nothing checks policy `required_commands` are present among them. |
| 2e | Path exclusions enforced | **Missing** | Parser validates traversal shapes (472-499); the manifest walker `snapshot_manifest` (observe/bundle.py) has no exclusion input today. |
| 2f | Approval requirements enforced | **Missing** | Parser resolves `gated_permissions` (502-543, `required` must be `true`); bundle `approvals` section (bundle.py:932) and the mandate's gate set exist, but nothing applies `policy.approvals_required`/`gated_permissions`. |
| 2g | Budgets enforced | **Missing** | Parser bounds (546-578) mirror `config.py:623`; `paa record run --transcript-cap-kb` (cli/record.py:145-147) and run capture flow are not policy-capped. |
| 2h | Retention/export enforced | **Partial / inert-by-architecture** | Only "manual" is accepted (581-606); the runtime's only export is `paa attest pack` — nothing to wire, but no named door records the posture either. |
| 3 | Policy digest bound to run record + attested bundle | **Missing** (mechanisms exist) | `repo_policy_digest` exists (repo_policy.py:247-260); run-record additive-key + digest-door precedent (record.py:743, 825-916); bundle additive-key precedent (bundle.py:878-884). Nothing carries the repo-policy digest into `record.json` summary, `policy_config` event, or the bundle's mandate/signed surfaces. |
| 4 | `paa verify` / Action verify against explicit trusted policy input | **Missing** | `verify_bundle` kwargs end at `expect_head` (verify.py:584-600); action inputs end at `strict` (action.yml:101-140); both self-document the gap (action.yml:36-45; attested-bundle-spec.md:280-281). |
| 5 | Tests: absent/invalid/unsupported/authority-ceiling/policy-change/parity | **Partial** | Parser-level: absent-vs-broken (TestMissingVsBroken 223), invalid TOML (TestUnreadableAndUndecodable 251), unsupported+ceiling (TestTheAuthorityCeiling 335, TestHarnessVersionsStance 433). **Missing:** run-boundary/verify integration for all classes, **policy-change-between-run-and-verification**, and sqlite/postgres parity *if* ledger rows change (recorder artifacts are files under `~/.paa/record/<run_id>`, config.py:68-73 — no DB involved unless ledger events are added). |

---

## Recommended plan

**Phase 1 — run-boundary loader (the one enforcement point):**
1. In `RecorderCore.record` (`src/paa/recorder/core.py:289`, before `RunRecord.create` at 332): discover/select the policy — default `workspace / ".paa" / "policy.toml"`; `paa record run` gains an explicit `--repo-policy <path>` option (cli/record.py:128-223, passed into `core.record` as a new keyword). Call `load_repo_policy()` once; `RepoPolicyRefusal`/`RepoPolicyMissing` propagate as `PaaError` → existing exit-2 "record refused" door (cli/record.py:377-379). Because all three doors (CLI, command adapter, thread engine) funnel through `record()`, "harness adapters load the policy" is satisfied by one change.
2. Absence semantics (decision to record in the PR): explicit `--repo-policy` absent file ⇒ `RepoPolicyMissing` refusal (the parser's stated stance, repo_policy.py:18-20); *discovery* absence ⇒ honest named absence in the record (`repo_policy: {status: "absent"}`), preserving today's behavior for policy-less repos (this repo itself — ADR-0057 D4).
3. Constraint enforcement where implemented (per group, at the boundary or the doors it owns):
   - harness identity: compare the run's `command[0]` (basename; the recorded identity surface, recorder/record.py:528-538) against `policy.harness` rules — not in the allow-list ⇒ named refusal; a declared `mode` conflicts with the run's `--mode`/profile-mapped mode ⇒ refusal (the existing conflict pattern, cli/record.py:293-321).
   - capture tier: assert `policy.capture_tier == "T1"` (cheap guard; parser already guarantees).
   - budgets: `transcript_cap_kb`/capture bytes capped to `policy.max_capture_bytes` (min with operator option, cli/record.py:145-147).
   - exclusions: pass `policy.exclusions` into `snapshot_manifest` (observe/bundle.py) as a skip list (the walker change is contained; the observe bundle is also embedded as bundle evidence).
   - required checks: at `_build_attested` (core.py:561-634) or bundle build — each `policy.required_commands` entry must have a matching row (observed or asserted) in the bundle's `tests` section, else the bundle carries a named refusal/warning; and/or at the verify door (below) as `POLICY_REJECTED`.
   - approvals: `policy.approvals_required` + `gated_permissions` flow into the bundle's approvals requirement — verified at the verify door (approvals section present/non-empty when required).
   - retention/export: recorded as a fact; nothing to enforce (manual-only by architecture) — say so in the record/bundle data, not prose.
   - trust root: carried forward for the verify door (below).

**Phase 2 — digest binding (record + bundle):**
4. Run record: additive keys inside `paa-record/1` — `repo_policy_digest` (+ source path + status) in the summary (`record.py:719-751` block), and the same stamp inside the `policy_config` event data (the auto-stamp choke point, record.py:602-603). Recommend also recording the **raw file content digest** (`sha256(policy.toml bytes)`) alongside the canonical `repo_policy_digest` — the canonical digest is origin-bound (payload includes `source`, repo_policy.py:250-255), which a clean-machine reviewer comparing a *trusted copy at a different path* cannot reproduce; the content digest is origin-independent. `verify_record` gains a recompute door mirroring 825-916.
5. Attested bundle: embed the policy as an **evidence blob** via `extra_evidence` (role `"policy"`, core.py:610-626 — bytes, digest-addressed, chain-covered) *and* an additive `repo_policy` key in the mandate section (bundle.py:873-884 precedent, "older verifier still verifies"). §6.2 report item 4 gains the repo-policy digest fact (`src/paa/report/model.py:241-259`).

**Phase 3 — verify door with trusted-policy input:**
6. `paa verify` gains `--policy <path>` (cli/attest.py:371 signature) → `verify_bundle(..., policy_path=...)` (attest/verify.py:584): load the trusted policy file offline with `load_repo_policy()` (tomllib stdlib; no network, no arbitrary code), compare (a) content digest vs the bundle's embedded policy blob, (b) canonical digest vs the mandate/record stamp where derivable, (c) `policy.trust_root` vs the pinned `--trust` key, (d) required-checks present in the tests section, (e) approvals present when required. New `CheckResult` rows ("policy", "trust-root"); mismatch ⇒ state `POLICY_REJECTED` (exit 4, §6.3). Hostile policy files refuse by name — the door's totality discipline (cli/attest.py:400-417).

**Phase 4 — GitHub Action without editing workflows (mechanism, stated precisely):**
7. Add the input to the **composite action** `.github/actions/paa-verify/action.yml` (e.g. `policy_path`, default `.paa/policy.toml` — resolved against the tree under test; empty ⇒ named "no policy supplied" check, never a silent skip). Pass it to the verify step's `paa verify --policy` (action.yml:248-268). This is *not* a `.github/workflows/` edit: the workflow's `with:` block (bundle-verify.yml:248-270) doesn't need to name a defaulted input, and `test_the_action_is_a_composite_action_with_the_five_inputs` (test_workflow_shape.py:275-279) asserts the five inputs exist — additive inputs keep it green (add a new pin for the new input's default, house style). Two honest residuals, both pre-documented: (i) the executed action is the **trusted checkout's** copy (bundle-verify.yml:152-167, 247), so the input takes effect from the next PR after merge (the named-skip vocabulary already says exactly this, bundle-verify.yml:196-197); (ii) the pull_request path's verifier is pinned by the workflow's literal `paa_pin` fallback `'75de5d6…'` (bundle-verify.yml:265) — the new `--policy` door needs a released, pinned paa carrying it; until a maintainer bumps that one literal (a workflow edit — keep it out of this PR), the door is exercisable via `workflow_dispatch`'s operator-supplied `paa_pin` input (bundle-verify.yml:116-119). State both in the PR body. Option to consider: a `binding_check.py` policy comparison (stdlib `tomllib` is admissible under the import lock, test_workflow_shape.py:290-295) — but it would re-implement canonical-json semantics outside `paa`; prefer keeping the comparison inside the pinned `paa verify` door and treat binding-side checks as a fallback only if the pin constraint proves blocking.
8. Update the two self-documenting honesty statements: action.yml:36-45 and attested-bundle-spec.md:280-281.

**Phase 5 — test matrix:**
9. New `tests/recorder/` module (e.g. `test_repo_policy_wiring.py`, house fixture style of `test_core.py`/`test_cli.py`): absent (discovery ⇒ honest absence; explicit ⇒ `RepoPolicyMissing`), invalid TOML ⇒ exit-2 refusal through the CLI door (extend `tests/recorder/test_cli.py::TestRecordRun`), unsupported capability ⇒ parser refusal surfaced at the run boundary, **authority ceiling at the boundary** (e.g. a harness identity not in the allow-list; a mode conflict with the profile mapping), digest present in summary + bundle + report, tampered digest ⇒ `verify_record` problem.
10. `tests/attest/test_cli.py`: a `TestVerifyPolicyDoor` mirroring `TestVerifyExpectHeadDoor` (line 945): trusted policy matches / mismatch ⇒ `POLICY_REJECTED` exit 4 / hostile policy file ⇒ named refusal / **policy changed between run and verification** (run with policy A, swap file to B, verify with trusted A ⇒ refuse) / absent policy input behavior.
11. `tests/ci/test_workflow_shape.py`: extend the action-surface pins with the new input's default posture (fail-closed/honest-absence), per the lock's own pattern for `strict` (227-271); `tests/ci/test_action_steps.py` gains the new refusal gate's executed-bash test if a bash gate is added.
12. Parity: only if enforcement journals ledger rows (a repo-policy refusal event) — then `tests/ledger/test_policy_events.py` extends and, per convention, `tests/storage/test_schema_parity.py` + both `schema_sqlite.sql`/`schema_postgres.sql` stay in lockstep **only if a new table/column is added** (existing event tables likely suffice; verify during implementation). The recorder/bundle artifacts are filesystem-only, so parity is otherwise not implicated.
13. README status block regen via `scripts/status.py` (README.md:328-331) — required by house convention when test counts change.

---

## Risks & conventions

- **Lint/type gates:** ruff `select = ["E","F","I","UP","B","SIM","RUF","ASYNC","S"]` (pyproject.toml:151-153), mypy `strict = true` (207-209), pytest `-q --strict-markers --strict-config` (130). No new dependencies: `tomllib` is stdlib (ADR-0057 decision 1); keep `binding_check.py` stdlib-only (pinned, test_workflow_shape.py:290-295).
- **Format tags are additive-only within `/1`:** `RECORD_SCHEMA = "paa-record/1"` "Additive changes only" (record.py:108-109); `EVENT_KINDS` is closed — "additive kinds ride `/2`" (116-117) ⇒ **no new event kind**; ride additive keys in existing event data (the `profile`/`tool_call_limit`/`accept_mode` precedent, core.py:131-161) and in the bundle's mandate section (the `isolation` precedent, bundle.py:878-884).
- **Naming:** keep `repo_policy_digest` distinct from the run-policy `policy_digest` (record.py:145) — same-word collision would confuse the two established surfaces (report/model.py:243-259 reads the run-policy one).
- **Origin-bound canonical digest** (repo_policy.py:250-255; ADR-0057:166-171): a reviewer's trusted copy at a different path will not reproduce the canonical digest — record the content digest too, or normalize `source` for the comparison; decide explicitly.
- **No-EDIT hotspot honored:** `.github/workflows/bundle-verify.yml` untouched. Pinned shapes that any action.yml change must respect: forbidden tokens incl. `"paa record verify"` (test_workflow_shape.py:51-63), no `actions/upload-artifact` in the action (68-71), env-passed inputs only inside gate blocks (test_action_steps.py:69-72), only secret is the signer key (299-307).
- **README status block** regen (README.md:328-331); **fail-before docstrings** are the house test style; every new refusal must be *named* (the repo's one non-negotiable idiom).
- **ADR citations for the PR:** ADR-0057 (TOML decision, authority-ceiling-as-data table 83-93, "No committed .paa/policy.toml" 95-101, "No CLI verb" 103-104 — this issue is exactly that deferred future decision, so cite it and note the crossing), ADR-0015 (capability ceiling), ADR-0056 (profiles — `SUPPORTED_HARNESS_MODES` derivation), ADR-0060 (harness facts honesty — identity/version surface).
- **Storage parity:** only if ledger tables change (tests/storage/test_schema_parity.py lockstep over `schema_sqlite.sql`/`schema_postgres.sql`); recorder artifacts are files, not DB rows.

## Scope boundary

- **Parser exists and is frozen by 36 tests — wire it, do not redesign it.** The declaration vocabulary, refusal taxonomy, and digest construction are contracts (ADR-0057).
- **Do NOT commit a repo-enforcing `.paa/policy.toml`** — none exists today (glob verified); ADR-0057 D4 and repo_policy.py:47-50 forbid it for this repo; the issue restates it (110.md:29). Fixtures only.
- **No authority beyond the local runtime/CI runner:** every enforcement point above *narrows* (allow-lists, caps, digest comparisons); the parser already refuses any grant beyond the ceiling (repo_policy.py:25-31, 40-45).
- **No `.github/workflows/` edits** in this issue's PR; the action.yml extension is the sanctioned surface, with the trusted-checkout bootstrap and pin-bump residuals stated in the PR body.
- The `paa record verify` door must remain untouched by the Action path (forbidden token) — policy checks belong to `paa verify` (§6.3) and `verify_record` (its own exit contract).

## Open questions

1. **Discovery-absence semantics:** refusal (parser's "callers ask explicitly" stance) vs honest named absence in the record (preserves policy-less repos — this repo). Recommended: explicit ⇒ refusal, discovery ⇒ named absence; the issue's "Discover or explicitly select" supports both, but the choice should be recorded in the PR.
2. **Which digest does the verify door compare** — origin-bound canonical payload digest, raw content digest, or both (recommended both; see Risks).
3. **Required-checks enforcement point:** producer-side (bundle build marks unmet requirements) vs verifier-side (`POLICY_REJECTED` at `paa verify`) — verifier-side composes better with the Action's strict/fail-closed posture; producer-side gives operators feedback at run time. Recommend verifier-side as the door, producer-side as a warning row.
4. **Mode ceiling interplay:** does a policy `[[harness]] mode` *force* the run's mode, or only *cap* it (refuse conflicts)? The CLI already refuses `--mode`/`--profile` conflicts (cli/record.py:293-321) — the policy becomes a third input to that single-precedence rule; decide and pin with tests.
5. **Exclusions in the manifest walker** touches `observe/bundle.py:snapshot_manifest` (also used by the standalone observer) — additive optional parameter vs a recorder-side filter; pick the one that keeps the observer's golden outputs unchanged.
6. **Pin bump timing:** after the `--policy` door ships in a release, the maintainers' one-line `paa_pin` fallback bump (bundle-verify.yml:265) activates the pull_request path — schedule as an explicit follow-up, separate from this PR.
