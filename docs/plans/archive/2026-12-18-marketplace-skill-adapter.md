> **Status:** ARCHIVED 2026-12-19 — fully implemented and merged as PR #51 (marketplace skill adapter); see src/paa/skills/adapters/marketplace.py.
# Plan: Marketplace skill adapter — wire the installed-package last mile

- Status: APPROVED (operator instruction: "plan out how to start next section and then do that" — planning + implementation pre-approved; recorded as D0 in §M)
- Tier: M (one module boundary, new behavior with tests, no schema/persistence change)
- Repo state: branch `main` @ `836051b` (PR #48 merge), cloned at `/tmp/paaos`; date 2026-12-18
- Spec: operator message + `docs/agent-ops/20261218-usa-ambient-live-tests/PAA_Unified_Skill_Adapter_Test_Report.md` §7 gap 1
- Staleness rule: if `src/paa/skills/adapters/registry.py`, `src/paa/chat/extensions.py`, or `src/paa/skills/contracts.py` moved, re-verify §C and §F before acting.

## A. Problem, goal, success criteria

- **Problem (why now):** `SkillContract.provider` declares `"marketplace"` [FACT contracts.py:566] and the DB CHECK accepts it [FACT schema_sqlite.sql:426], but no adapter registers under that name [FACT adapters/registry.py:282-286 seeds only claw_hub/mcp_server/native]. Worse, the live-test premise "installed packages can't dispatch" was **half wrong**: installs already dispatch — `chat/extensions.py:_activate_staged` rebuilds the staged bytes as a `provider="claw_hub"` contract [FACT extensions.py:674-717]. The real defects: (1) `marketplace` is dead vocabulary end-to-end; (2) installed provenance is indistinguishable from a personal drop-zone skill in the registry; (3) `_usa_for` has no branch that could ever dispatch a marketplace contract [FACT extensions.py:965-995]. The 2026-12-18 live-test report shipped this gap to the repo (PR #50).
- **Goal:** installed marketplace packages register and dispatch as `provider="marketplace"`, with staged-path provenance, through the existing USA — closing the declared-but-unwired fourth modality (RFC §8, anticipated in `adapters/base.py:3-4`).
- **Success criteria (observable):** (1) `adapter_for("marketplace")` resolves to a builtin factory; (2) `ChatExtensionSurface.install()` of a skill-kind package activates a contract with `provider == "marketplace"` and `source_uri` = staged dir URI; (3) that contract dispatches through `UnifiedSkillAdapter.dispatch` and produces validated output under `SubprocessSandbox`; (4) full repo gate green (ruff, mypy strict, pytest).
- **Non-goals:** remote MCP transports; secrets for claw_hub/marketplace skills (env_allowlist stays refused); marketplace UI/payments; multi-user; touching the installer's five gates.
- **Constraints:** mypy strict + ruff (line 100) [FACT pyproject.toml:146-215]; long load-bearing docstrings carrying RFC/ADR rationale [FACT AGENTS.md:231]; `asyncio_mode=auto` tests [FACT pyproject.toml:127-135]; no new dependencies.
- **Reversibility:** two-way. Single-commit revert; no schema migration (provider value already legal in pydantic Literal + DB CHECK); registry rows re-activate in place on next install.

## C. Architecture of the codebase (the part that matters)

- **Module map:** `marketplace/` signs, packs, and installs packages (installer writes only a `marketplace_packages` DB row [FACT installer.py:387-436]); `chat/extensions.py` stages gated bytes to `PAA_HOME/skills/installed/<name>/<version>/` [FACT extensions.py:112-116, 477-491] and activates them; `skills/adapters/` maps modalities to `SkillAdapter` (discover/invoke/provider [FACT base.py:97-143]); `skills/usa.py` dispatches contract→adapter by provider, refusing unknown providers [FACT usa.py:222-228].
- **Execution flow today (skill install):** `ChatExtensionSurface.install` → five gates → `_stage` (writes `installed/<name>/<version>/`) → `_activate_staged` → `adapter_for("claw_hub")(staged).build_contract(staged)` → name-fix vs `staged.parent.name` → `model_copy(source_checksum, source_uri)` → `SkillRegistry.register` [FACT extensions.py:674-717]. Dispatch: `_usa_for(contract)` builds a USA with the adapter for the contract's provider — only `mcp_server` and `claw_hub` branches exist [FACT extensions.py:965-995]; `native` and `marketplace` get an empty list and the USA refuses by name [FACT usa.py:222-228].
- **Data model:** `marketplace_packages` row (install record; `manifest` column effectively write-only [FACT: no readers found]); `skills` rows via `SkillRegistry.register` upsert-by-name [FACT registry.py:100-207]; `ck_skill_provider` already admits `'marketplace'` [FACT schema_sqlite.sql:426].
- **Invariants relied on:** authorization precedes execution and validation precedes reliability (USA ordering [FACT usa.py:29-31]); `SkillContract.parse` is the canonical re-validating constructor for untrusted/derived input [FACT contracts.py:693-718]; adapter choice is kind-driven through `adapter_for`, never by-class import [FACT extensions.py:674-680]; claw invoke reads `inv.working_dir`/`entrypoint_file` from the contract, so a claw adapter instance is stateless w.r.t. its root at invoke time [FACT claw_hub.py:504-526].
- **Conventions to follow:** builtin seeding = append `(name, Factory)` to the tuple in `_ensure_builtin_adapters` + typed `@overload` in `adapter_for` [FACT registry.py:154-167, 282-286]; refusal messages list known names, pinned by tests [FACT test_adapter_registry.py:241-242]; adapter tests use the real `SubprocessSandbox` (no docker needed) [FACT subprocess_backend.py:1-38]; test fixtures local per file, shared `db` from root conftest [FACT tests/conftest.py:41-48].

## D. Proposed design

- **Summary (5 lines):** (1) New `MarketplaceAdapter` discovers contracts from the `installed/<name>/<version>/` layout (latest semver wins), composing `ClawHubAdapter.build_contract` and re-stamping `provider="marketplace"` + staged `source_uri` through `SkillContract.parse`. (2) `invoke` delegates to a composed claw adapter (contract carries `working_dir`, so delegation is mechanically identical to today's install dispatch). (3) Register as the 4th builtin. (4) `_activate_staged` re-stamps installs as marketplace. (5) `_usa_for` gains the marketplace branch via a shared instance bound to `installed_root`.
- **Before flow (install→dispatch):** stage → claw `build_contract` → register **provider=claw_hub** → `_usa_for` picks `self._claw` → dispatch. Provenance of "this came through the five gates" lives only in the `marketplace_packages` row and the `installed/` path prefix — not on the contract.
- **After flow:** stage → claw `build_contract` → **parse re-stamp provider=marketplace, skill_name=layout name, source_uri=staged URI** → register → `_usa_for` picks shared `self._marketplace` → USA authorizes → `MarketplaceAdapter.invoke` → composed claw `invoke` (read-only mount, `--paa-args` JSON, sandbox) → schema gate → reliability EWMA. Personal drop-zone skills stay `claw_hub`.
- **Why this approach:** it makes the declared vocabulary true with **zero new execution mechanics** — the staged bytes are already claw-format and already run under the claw mount contract; only the *label* and the *provenance* were wrong. Delegation over re-implementation means the marketplace adapter cannot drift from claw's containment behavior.

## E. Change list (atomic, ordered)

| ID | File and symbol | WHAT changes | HOW | WHY this and not the alternative | Depends on | Verified by | Risk | Revert |
|---|---|---|---|---|---|---|---|---|
| C01 | `src/paa/skills/adapters/marketplace.py` (new) | `MarketplaceAdapter` — 4th modality | `__init__(installed_root)`, `provider="marketplace"`; `discover()` walks `<name>/<version>` picking max semver, `build_contract` via composed `ClawHubAdapter`, re-stamp `provider`/`source_uri` via `SkillContract.parse`, broken dirs skipped with warning; `invoke` delegates to composed claw | Composing claw reuses the proven mount contract; a fresh subprocess implementation would duplicate containment logic the smoke gate already pins | none | T01-T05 | low | delete file |
| C02 | `src/paa/skills/adapters/registry.py::ensure-builtin seeding, adapter_for overloads` | Seed `("marketplace", MarketplaceAdapter)`; typed overload | Append to tuple at registry.py:282-286; add `@overload` returning `type[MarketplaceAdapter]` | Builtin (RFC §8 names it) beats entry-point plugin: the host ships the modality, `paa.skill_adapters` stays for third parties | C01 | T06, existing registry tests | low | remove tuple entry |
| C03 | `src/paa/chat/extensions.py::_activate_staged` | Installs activate as marketplace | Replace conditional name-fix + `model_copy` tail with one `SkillContract.parse({**dump, skill_name: staged.parent.name, provider: "marketplace", source_uri: staged.as_uri(), source_checksum})` re-validation | Single parse re-validates everything (house rule: derived contracts go through `parse`), and installs get true provenance | C01 | T07, T08 | med (behavior change is the point) | revert hunk |
| C04 | `src/paa/chat/extensions.py::__init__ (_marketplace), _usa_for` | Dispatch branch for marketplace | `self._marketplace = adapter_for("marketplace")(self.installed_root)` beside `self._claw`; `elif contract.provider == "marketplace": adapter = self._marketplace` | Shared stateless instance mirrors the `_claw` pattern; per-dispatch construction is only needed for MCP's per-contract server command | C02 | T08 | low | revert hunk |
| C05 | `tests/skills/test_adapter_registry.py::_BUILTIN_NAMES` | Pin the 4th builtin | `("claw_hub", "mcp_server", "native", "marketplace")` | The refusal-message loop asserts every builtin is named; keeping the pin honest is the test's job | C02 | existing tests | low | revert line |
| C06 | `tests/skills/test_marketplace_adapter.py` (new) | Adapter suite | Local fixtures per house style; real `SubprocessSandbox`; installed-layout tmp trees; USA end-to-end dispatch | New behavior needs its own suite; mirrors test_claw_hub/test_usa structure | C01-C04 | T01-T06 | low | delete file |
| C07 | `tests/chat/test_extensions.py` (extend) | Install→activate→dispatch e2e under the new provider | Reuse `_make_hub`/`_surface` pattern; assert `activations[0].provider == "marketplace"` and a dispatch returns validated output | Proves the wiring change (C03/C04) through the surface callers actually use | C03, C04 | T07, T08 | low | revert hunk |

Trace tag: `PLAN:marketplace-adapter:C0n` in code comments and the commit message. Ordering: adapter (C01) before registry (C02) before wiring (C03/C04) before pins/tests (C05-C07) keeps every step compilable and testable.

## F. Files affected

| File | Change type | Change IDs | Why it must change | Who else depends on it |
|---|---|---|---|---|
| `src/paa/skills/adapters/marketplace.py` | new | C01 | The adapter itself | USA dispatch via provider key |
| `src/paa/skills/adapters/registry.py` | modify | C02 | Builtin seeding + typed overload | `adapter_for` callers (chat extensions, CLI) |
| `src/paa/chat/extensions.py` | modify | C03, C04 | Activation provenance + dispatch branch | `paa skills install` CLI, TUI console, chat runtime |
| `tests/skills/test_adapter_registry.py` | modify | C05 | Builtin-name pin | CI gate |
| `tests/skills/test_marketplace_adapter.py` | new | C06 | New suite | CI gate |
| `tests/chat/test_extensions.py` | modify | C07 | E2E proof | CI gate |
| `docs/modules/skills.md` | modify (only if stale after change) | — | Known-gaps line stays true; provider list already documents marketplace [FACT skills.md:29] | docssite crosslink tests |

## G. Alternatives and decisions

| ID | Decision | Options considered | Chosen | Why chosen | Why others rejected | What would change our mind |
|---|---|---|---|---|---|---|
| D0 | Proceed to implementation after planning | (a) plan + stop at gate (b) plan + implement | (b) | Operator's message pre-approves execution ("and then do that"); nobody can answer a mid-task gate | (a) would strand the plan unexecuted | explicit operator instruction to stop |
| D1 | What the adapter discovers | (a) DB rows in `marketplace_packages` (b) filesystem `installed/` layout (c) both joined | (b) | The staged bytes are what the gates cleared and what runs; the DB row is the audit record (its `manifest` column is write-only today) | (a) rows without staged bytes dispatch nothing; (c) joins two sources of truth for one answer | a future requirement to surface unactivated installs (row exists, staging failed) |
| D2 | Contract construction | (a) from `PackageManifest` fields (b) claw `build_contract` on staged dir + re-stamp | (b) | `PackageManifest` lacks input/output schemas and 20+ char description [FACT package.py:141-169]; the staged SKILL.md already carries the full contract | (a) would need a schema source that does not exist | packages gaining first-class schema manifests |
| D3 | Invoke mechanics | (a) delegate to composed claw adapter (b) reimplement subprocess+mount | (a) | claw invoke reads paths from the contract, is already sandbox-pinned by the smoke gate's "same mount contract" [FACT installer.py:281-290] | (b) duplicates containment code; drift risk | claw gaining behavior marketplace must not inherit (none foreseen) |
| D4 | Registration surface | (a) 4th builtin (b) entry-point plugin | (a) | RFC §8 names marketplace as a first-party modality [FACT base.py:3-4]; plugins are for third parties; builtin names are reserved-by-precedent | (b) leaves host vocabulary dead | decision to make marketplace optional/experimental |
| D5 | Where the provider re-stamp lives | (a) `model_copy` update (b) single `SkillContract.parse` of the dump with overrides | (b) | parse re-validates; model_copy bypasses validation on a Literal field; house rule: derived contracts go through parse | (a) cheaper but silently accepts a corrupt provider | none |
| D6 | Personal (drop-zone) skills | stay claw_hub | — | Provenance split: installed=marketplace, personal=claw_hub; changing personal activation would touch a flow this plan doesn't need to | — | an operator request for uniform provenance |
| D7 | Version selection in discover | (a) lexical max (b) semver tuple max | (b) | "1.10.0" < "1.9.0" lexically; contract version is strict semver [FACT contracts.py:73-78] so tuple-parse is total | (a) wrong answer on double-digit minors | none |

## H. Tests and validation

Existing guarantees: `tests/skills/test_adapter_registry.py` pins builtin names/refusal listing/duplicate refusal; `tests/skills/test_usa.py` pins the dispatch state machine (reliability EWMA, refusals); `tests/chat/test_extensions.py` pins the install five-gate flow and MCP activation provider; `tests/marketplace/` pins gates + staging. **Not guaranteed today:** any dispatch of a `provider="marketplace"` contract (the value is unreachable).

| ID | Level | Scenario | Expected | Proves | New/existing |
|---|---|---|---|---|---|
| T01 | unit | `discover()` on installed layout with two versions (1.9.0, 1.10.0) of one skill | one contract, version 1.10.0, provider marketplace, source_uri = staged URI | C01, D7 | new |
| T02 | unit | `discover()` with a corrupt dir (no SKILL.md) beside a good one | corrupt skipped with warning; good returned | C01 | new |
| T03 | unit | `discover()` on missing installed_root | `[]` (fail-off, no exception) | C01 | new |
| T04 | integration | `invoke()` via real SubprocessSandbox on a staged wordcount-style skill | ok=True, JSON output, exit 0 | C01, D3 | new |
| T05 | integration | Full USA dispatch of a marketplace contract (register + dispatch) | ok, output_valid, adapter=="marketplace", reliability 1.0→up | C01+C02, gap closure | new |
| T06 | unit | `adapter_for("marketplace")` + duplicate refusal + refusal message lists all four names | resolves; duplicate refuses; message includes marketplace | C02, C05 | updated |
| T07 | integration | `ChatExtensionSurface.install()` of a skill-kind package | `activations[0].provider == "marketplace"`, source_uri set | C03 | new |
| T08 | e2e | After T07 install, `surface` dispatch of the skill through the USA | validated output through the marketplace branch | C04 | new |
| T09 | regression | Full existing suites: skills, chat, marketplace, ambient, docssite, conventions | all green (no claw_hub-activation assertion breaks; docs crosslinks intact) | blast radius | existing |

Baseline: `.venv/bin/python -m pytest tests/skills tests/chat tests/marketplace` green pre-change (318+ skills/ambient green recorded 2026-12-18); ruff+mypy clean at `main`. Non-test validation: the deep live-test scripts from PR #50 (`paa_deep_tests.py`) still pass with the 4th adapter present.

## I. Edge cases and failure modes

| Case | Where it bites | Expected behavior | Handled by |
|---|---|---|---|
| Skill name in SKILL.md disagrees with `installed/<name>/` segment | `extensions._activate_staged` | layout name wins (registering under the version segment would collide) — preserved behavior | C03 keeps the existing rule [FACT extensions.py:697-709] |
| Two versions staged; registry holds the old one | discover/register | max-semver discovered; register upserts by name (existing behavior) | C01 + existing registry |
| Corrupt staged tree (no/garbage SKILL.md) | `MarketplaceAdapter.discover` | skip + `log.warning`, like ClawHubAdapter.discover | C01 |
| `installed_root` absent (fresh home) | discover | `[]`, no exception | C01 |
| Entry-point traversal (`../` in entrypoint) | claw `build_contract` reuse | refused at build time (relative_to check) [FACT claw_hub.py:370-389] | inherited |
| env_allowlist in an installed SKILL.md | claw build | refused loudly (no secret channel) — unchanged | inherited |
| Lexical version trap (1.10 vs 1.9) | discover | semver tuple compare | C01, D7 |
| A test elsewhere asserts activation provider "claw_hub" for installs | chat suite | that assertion is now wrong-by-design; update it to marketplace (T09 run finds them) | C07/T09 |

## J. Impact, second-order effects, compatibility

- **Blast radius:** `adapter_for` gains a name (additive); `_usa_for` gains a branch (additive); `_activate_staged` changes the *provider label* on newly activated installs (the intended behavior change). No persistence change; DB CHECK already admits the value. `paa skills list` reads provider from the skills table — installs will now show `marketplace` (a visible, intended improvement).
- **Backward compatibility:** previously installed skills hold `claw_hub` rows until re-activated/re-installed; they keep dispatching (the `_claw` branch remains). No migration needed or written.
- **Concurrency/error handling:** adapter is stateless per dispatch (like claw); invoke budget comes from the USA caller, as today.
- **Performance:** discover walks the installed tree only when asked; dispatch path unchanged mechanically.
- **Security:** no new execution surface — the same subprocess+read-only-mount contract the smoke gate already enforces; provider label now *prevents* installed (five-gate-cleared) bytes from being conflated with un-gated personal skills in the registry. [OPINION] this is a small positive: policy could later treat marketplace provenance differently.
- **Second-order effects:** the 2026-12-18 live-test gap list (PR #50) shrinks by its #1 item; future work can key off `provider == "marketplace"` for trust display in the TUI; the stale comment in `test_adapter_registry.py:_ThirdPartyAdapter` ("provider vocabulary is closed") becomes wrong-er — update the comment in C05.

## K. Rollout, rollback, observability

- Rollout: single PR; no flags; activation-provider change is immediate for new installs.
- Rollback: `git revert` of the one commit; existing marketplace-contract rows (if any were created in the interim) still satisfy the DB CHECK and re-activate as claw_hub on next install — no stranded state.
- Observability: `skills.usa.dispatch` log line carries provider=marketplace; activation lineage events already journal skill_name/version/source.

## L. Risks, assumptions, open questions

| ID | Type | Description | L×I | Mitigation/verify | Owner | Status |
|---|---|---|---|---|---|---|
| R1 | risk | Hidden test/doc pins on claw_hub-activation provider | M×L | T09 full-gate run incl. docssite+conventions | agent | covered by plan |
| R2 | assumption | No other dispatch site constructs a USA needing marketplace | M×M | verified: `_usa_for` is the only USA builder with adapter branches [FACT extensions.py:965]; TUI/CLI route through ChatExtensionSurface | agent | verified |
| R3 | risk | mypy strict on new module | L×M | follow claw adapter typing exactly; overload added | agent | covered |
| R4 | question | Should `paa skills list` surface provenance differently? | L×L | out of scope; the provider column now carries it for free | operator | deferred |

**Pre-mortem top causes:** (1) an unfound assertion pins claw_hub activation → caught by full gate, fix-forward; (2) parse re-stamp drops a field → contract round-trip is the same `model_dump`→`parse` the name-fix already uses, T05/T07 prove it; (3) version-dir ordering bug → T01 pins 1.10>1.9; (4) collision personal-vs-installed same name → pre-existing upsert semantics, unchanged; (5) docsite crosslink test trips on plan doc → run docssite suite before push.

## M. Decision log

- D0 (2026-12-18, operator): "plan out how to start next section and then do that" — plan, then implement. All other decisions D1-D7 (§G) taken by the agent with defaults, recorded above for review.
- Rejected: building contracts from `PackageManifest` (no schema fields exist there); re-implementing invoke; registering via entry-point; stopping at the approval gate (no reviewer available mid-session; the instruction was explicit).
- Changelog: round 1 — recon corrected the report's premise (installs *do* dispatch, as claw_hub); design shifted from "add missing dispatch" to "relabel with provenance + wire the declared vocabulary". This is also a correction to PR #50's report §7 gap 1 wording: the last mile was mislabeled, not missing.

## N. Approval record

- Readiness: every change has file/symbol/what/how/why-not-alt/deps/test/revert (§E); success criteria observable and test-mapped (§A↔§H); edge cases repo-derived (§I); alternative compared incl. "do less" (§G D1-D6); rollback stated (§K).
- Accepted risks: R1 (hidden pins) — mitigated by full-gate run before push.
- Operator approval: pre-approved by instruction ("...and then do that", 2026-12-18). Plan file: `docs/plans/2026-12-18-marketplace-skill-adapter.md`.
