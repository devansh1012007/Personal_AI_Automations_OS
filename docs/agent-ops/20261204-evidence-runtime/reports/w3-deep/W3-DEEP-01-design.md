<!-- ORCH-DIGEST:START -->
agent: W3-DEEP-01 | task: T-008+T-009 design | status: DONE
code_commits: none (read-only design agent) | report_commit: none (ORCH commits at wave boundary)
files_changed: 1 (reports/w3-deep/W3-DEEP-01-design.md) + 3 append-only COMMS lines
contracts_changed: none landed; SPECIFIED: paa-report/1 (T-009) + report-module seam (T-008), both declared in COMMS CONTRACT lines for the implementers and W4
tests: added 0, changed 0; scoped run: NOT-RUN (design agent; no code changed; every cited line re-verified by direct read at 21d4a4a)
ownership_violations: none (only my report dir + COMMS appends written)
deferred_dependencies: none
out_of_scope_findings: 3 (click 8.1.8 mix_stderr still unfixed at HEAD; docs/modules/cli.md already carries pre-rotted record.py:264 citation; PINNED_ANCHORS has no cli pins — new ones should be added when the seam lands)
temporary_mitigation: no
deep_issue_flag: yes
least_confident_about: the exact field list of paa-report/1 items 4/5 (profile/version and harness identity) — designed from what T-005/T-006 actually landed at this HEAD, but the implementer must keep the named-absence rule if a fact is not derivable
confidence: high (every path:line in this record was re-verified against source at 21d4a4a this session; W0R line numbers that had shifted were re-anchored, shifts noted inline)
last_comms_line_read: 2026-12-14T02:14:07Z
<!-- ORCH-DIGEST:END -->

# Design decision record — W3-DEEP-01 — T-008 (§6.2 renderer + §6.1 step 3 + capture tier) + T-009 (`paa-report/1`)

Run: 20261204-evidence-runtime · wave 3 · branch `evrt/w3-report-layer` (read-only for this agent) · all source citations verified at HEAD `21d4a4a` on 2026-12-14 [RAN `git branch --show-current` -> `evrt/w3-report-layer`; `git log --oneline -2` -> 21d4a4a "docs(ops): W2.5 merged as PR #14" / 84bbb2c]. The W0R investigation (`reports/w0r-investigation/W0R-INV-cli.md`) was done at `574ed36`; W2 (T-005 profiles, T-006 harness adapter) and W2.5 (T-007) merged since, and **several of its line numbers have shifted — every citation below was re-checked by direct read at this HEAD**, with the shifts noted where they matter.

---

## 0. The spec, quoted verbatim (the contract this record designs against)

**P1.3** [VERIFIED NEW_PRODUCT_SPEC.md:309-316]:

> #### P1.3 Reviewer report format
>
> Produce:
> - CLI text summary;
> - JSON schema for CI and tooling;
> - Markdown summary for PR body/comment.
>
> Do not build a new web app to display these formats in P1.

**§6.1 first-run path** [VERIFIED NEW_PRODUCT_SPEC.md:346-357]:

> 1. Install PAA.
> 2. Run `paa init` and `paa doctor`.
> 3. Select a supported harness and repository.
> 4. Start a run under the default safe profile.
> 5. View the actual capture tier and sandbox facts.
> 6. Produce a bundle.
> 7. Verify the bundle locally or on another machine.
>
> **Target onboarding objective:** first valid bundle in under 10 minutes on a supported machine. This is a product target to test, not a current measured result.

**§6.2 run summary** [VERIFIED NEW_PRODUCT_SPEC.md:359-374]:

> A completed run summary must show, in this order:
> 1. Outcome and run ID.
> 2. Repository and final commit/diff identity.
> 3. Mandate basis and requester assurance.
> 4. Policy profile/version.
> 5. Harness name/version and sandbox backend/level.
> 6. Capture tier and mediation coverage.
> 7. Changes detected.
> 8. Commands/tests and exact exit statuses.
> 9. Approvals and policy denials.
> 10. Unknown/missing evidence.
> 11. Bundle location, digest and signer/trust status.
>
> A user should not have to read 1,000 lines of logs to understand whether a run is acceptable.

**§6.3 report states** [VERIFIED NEW_PRODUCT_SPEC.md:376-386]: the six states `VERIFIED` / `VERIFIED_WITH_WARNINGS` / `POLICY_REJECTED` / `INCOMPLETE` / `UNKNOWN_OUTCOME` / `INVALID`, plus "No single green 'success' badge should hide a T1-only capture or an unresolved external action." The landed exit contract maps them to exits: `EXIT_BY_STATE = {VERIFIED:0, VERIFIED_WITH_WARNINGS:3, POLICY_REJECTED:4, INVALID:1, INCOMPLETE:5, UNKNOWN_OUTCOME:6}` [VERIFIED src/paa/cli/attest.py:52-59; doc table landed in W1R at docs/interfaces/attested-bundle-spec.md:159-184 "The exit-code contract (§6.3)"]. **ORCH-adopted default respected: §6.3 consumes this landed contract; T-008/T-009 render states, never re-derive or remap them.**

---

## D1. Design decision record (written BEFORE coding)

### D1.0 Problem and constraints

- No `run_summary` symbol exists in `src/` or `tests/` (W0R §1.1; unchanged — [RAN `rg run_summary src/ tests/` at 21d4a4a -> only docs prose hits]). The three run-level tails each render a subset their own verb owns; items 6 and 7 of §6.2 appear on **no** run surface.
- No `src/paa/report/` module exists [RAN `ls src/paa/` -> 30 entries, no `report`, no `review`].
- No versioned report contract: three unversioned `--json` dicts and one producer-only Markdown body (evidence in D1.4).
- Constraints (binding): `cli/main.py` exactly one writer per wave — **T-008** in W3 [VERIFIED docs/plans/2026-12-13-evidence-runtime-implementation.md:25 constraint; :60 wave-3 rows; campaign 00-mission per plan :44]; versioned contracts get schema-version discipline + golden tests **before any consumer lands** (plan §A reversibility note, :26 — T-011 in W4 is the first consumer); `paa-record/1` evolves additively; no new dependency without a decision (ADR-0028 determinism rule — the JSON-Schema subset in `paa.validation.schema_validator` is deliberate [VERIFIED src/paa/validation/schema_validator.py:13-27]); citation lock scope = all of `docs/` + README.md + AGENTS.md minus `docs/agent-ops/` + `docs/plans/` [VERIFIED tests/conventions/test_docs_references.py:188 `assert set(EXCLUDED_DIRECTORIES) == {"docs/agent-ops", "docs/plans"}`].

### D1.1 The `src/paa/report/` module seam (T-008 + T-009)

**Decision: Option C from W0R §B.1 (layered model over "whatever exists"), adopted unchanged because its premises all still hold at this HEAD.** Three files land in sequence; T-008 owns the first two, T-009 appends the third and extends the second:

| File | Owner | Contents |
|---|---|---|
| `src/paa/report/model.py` | **T-008** | `RunReport` — a plain (pydantic, `extra="forbid"`) model of the 11 items. Each field is a *named fact or a named absence*: `value` + `present: bool` + `absence_reason: str` + `provenance: Literal["signed","live","derived"]`. Builders: `from_record_outcome(outcome, *, observe_bundle=None, verification=None)`; `from_thread_record(record)`; `from_verification(result, bundle_dir)`. Constants: `REPORT_ITEMS` — the ordered tuple of the 11 spec labels (verbatim from §6.2, numbered), the single source of the order. |
| `src/paa/report/render.py` | **T-008** (text) / **T-009** (Markdown + JSON) | `render_text(report) -> str` — pure, colour-free, markup-free: the 11 labelled lines in `REPORT_ITEMS` order, each `N. <label>: <value>` or `N. <label>: missing (<absence_reason>)`. T-009 appends `render_markdown(report) -> str` and `report_payload(report) -> dict` (the `paa-report/1` JSON) **without touching** `render_text`'s output. Local `_flat_text(value)` (ANSI/Cc/Cf/Zl/Zp flattening) duplicating the `_console_text` semantics until T-009 lifts the canonical helpers (D1.4.4). |
| `src/paa/report/schema.py` | **T-009** | `REPORT_SCHEMA = "paa-report/1"` (the contract tag), `REPORT_JSON_SCHEMA` (hand-written dict restricted to the validator's keyword subset — D1.4.2), `read_report(path)` refusing a foreign/absent tag (the `read_summary` pattern, D1.4.3), and the round-trip helpers. |

**Layering rule:** `paa.report` imports from `paa.recorder`, `paa.attest`, `paa.observe`, `paa.thread`, `paa.evals.harnesses`, `paa.ledger` — **never from `paa.cli.*`**. The escaping helpers live in `cli/attest.py` today [VERIFIED src/paa/cli/attest.py:456-487 `_console_text`/`_plain_text`]; a renderer that imported them would point the report layer at a CLI module (upward edge). Mechanism: T-008 duplicates the minimal flattener locally; T-009 (whose write-set already includes `cli/attest.py`) lifts `_console_text`/`_plain_text`/`_longest_backtick_run`/`_md_scalar` verbatim into `src/paa/report/escape.py`, re-imports them in `attest.py` (zero behavior change — the W2-IMPR parity-test pattern), deletes `render.py`'s local copy. A parity test pins the two implementations equal until the lift.

**What the tails do (T-008 wiring, append-mostly discipline so existing pins survive):**

- `paa record run` human tail [VERIFIED src/paa/cli/record.py:239-273 at HEAD; W0R cited 186-204/205-220 — T-005's `--profile` option and resolution block (record.py:114-120, 157-205) shifted everything below it]: keep the coloured state headline (259-264, `green if clean_exit else yellow`) verbatim; **replace** the dim path lines (265-273) with one call: `console.print(render_text(from_record_outcome(outcome, observe_bundle=…)), markup=False)` — the observe bundle is loaded via `read_bundle` [VERIFIED src/paa/observe/bundle.py:445-502] when `outcome.observe_bundle_path` exists and parses, else passed as `None` (the model names the absence; a hostile/unreadable bundle is a named absence, never a traceback — D2 row 1). The `--json` door (239-257) is **unchanged** — it is the run door's machine contract, pinned by `tests/recorder/test_cli.py` (D7), not the reviewer report. Exit contract unchanged: non-`clean_exit` → `typer.Exit(1)` [VERIFIED record.py:275-276].
- `paa thread show` human tail [VERIFIED src/paa/cli/thread.py:378-419 — unchanged from W0R]: keep the header lines (400-405: `thread:`/`title`/`workspace`/`status`/`mandate:`/`ledger:`) and the segment table (406-419); **append** `render_text(from_thread_record(record))` after the table, `markup=False`. Thread granularity is honest: item 1 renders `outcome: <thread status> · thread <id>`; per-segment facts stay in the existing table; the block states thread-level facts (workspace, mandate basis/assurance, harness identities, capture tiers of the segments' record dirs, evidence pointers).
- `paa observe` tail [VERIFIED src/paa/cli/observe.py:195-205; W0R cited 212-224 — the file shrank in W2 (W2-REV-01 COMMS 19:22:04Z)]: **NOT in T-008's write-set** (plan E T-008 lists `cli/{record,thread}.py` tails only [VERIFIED plan E :76]). Its tail already prints state/exit/duration/bundle/correlation; wiring it is a one-line follow-up posted to COMMS for W4 (whose task owns `observe.py` or the next sole-writer window), not a silent expansion here.
- `paa verify` / `paa attest pr` — **T-009's wiring** (D1.4.4–D1.4.5); attest.py is not in T-008's write-set.

**Invariants that must hold (checked by D7's goldens):**
1. The 11 items render in exactly the §6.2 order, from `REPORT_ITEMS`, on every door.
2. Every item is a named fact or a named absence — never a blank, never a guessed value.
3. No untrusted string reaches a console/Markdown path unescaped.
4. The renderer is a pure function of its inputs: no I/O inside `render_text`/`render_markdown`/`report_payload`; all I/O happens in the model builders.
5. The renderer never computes or upgrades a §6.3 state — it carries `VerificationResult.state` / `RecordOutcome.state` / `ThreadStatus` as data.
6. `paa-record/1`, `paa-attest-bundle/1`, `paa-observe-bundle/1`, `paa-thread/1` are read, never written, by the report layer.

### D1.2 The 11-item renderer, in order — item-by-item map (source symbol + door)

Verdicts per item below supersede the W0R map only where W2 landed new data (items 4/5/6); everything else re-verified unchanged. Doors: **record** = `paa record run` tail; **thread** = `paa thread show` block; **verify** = `paa verify` human block (T-009); **doctor** = `paa doctor` host row; **pr** = `paa attest pr` body (T-009).

**1. "Outcome and run ID."** — Sources: `RecordOutcome.state` + `run_id` [VERIFIED src/paa/recorder/core.py:186-195 — note `attest_bundle_id` (193) also exists now, W1 addition]; `VerificationResult.state` [VERIFIED src/paa/attest/verify.py:180-207, `state: str = STATE_INVALID` at 207, derived by `_derive_state` :451]; `ThreadRecord.status` [VERIFIED src/paa/thread/record.py:148]. Record tail today prints state only; `run_id` is **JSON-only** [VERIFIED record.py:243 vs the human tail 259-273]. Doors: record (item gains `run <run_id>` — closes the JSON-only gap), thread (`thread <id>` + status), verify (§6.3 state headline stays the command's own line at attest.py:419-435; the block repeats it as item 1 with `bundle_id`). Provenance: live.

**2. "Repository and final commit/diff identity."** — Sources: observe bundle `git` block — `GitChanges.head_before/head_after/commits/status` [VERIFIED src/paa/observe/bundle.py:265-299 (W0R cited observer.py:443-446; the dataclass lives in bundle.py at HEAD), loaded by `read_bundle` :470-483]; bundle diff section via `read_section` [VERIFIED src/paa/attest/verify.py:888] whose facts are built by `_git_facts(workspace, since)` [VERIFIED src/paa/attest/bundle.py:353-407 — head/status/commits-since, `rev-parse --end-of-options` hardening, refuse-empty-diff rule]; thread: `record.workspace` [VERIFIED thread/record.py:145] only. Doors: record (head_after + commits count from the observe bundle when loadable; named absence when not), thread (workspace; commit identity named absent at thread level), verify + pr (diff head from the signed section — provenance `signed`). 
**3. "Mandate basis and requester assurance."** — Sources: the `MANDATE_GRANTED` v1 payload carried verbatim in `ThreadRecord.mandate` [VERIFIED thread/record.py:149 + docstring 136-138]: `basis`, `requester_asserted{kind,id}`, `identity_assurance` (always `"asserted"` in v0), `policy_label`, `policy_version` sha [VERIFIED src/paa/ledger/mandate.py:206-227, esp. 192-196 ("There is no other value to offer") and 223-225]; the attested bundle's `mandate` section (what `_pr_body` already reads [VERIFIED attest.py:540, 550-553, 564-566]). The existing `_mandate_line` [VERIFIED thread.py:138-151] stays as the one-line header; the block item adds `assurance=asserted` (the field the header line omits). Record-run door: **named absence** — a wrap run has a goal, not a mandate (`--goal`, record.py:103-107): render `missing (unmandated wrap run; goal: <goal>)`. Doors: thread (basis+requester+assurance), verify + pr (from the signed mandate section), record (named absence). Provenance: signed (verify/pr) / live (thread).
**4. "Policy profile/version."** — Sources (T-005 landed — this item is now completable, where W0R could only see `policy_label`): the record summary's `policy` dict + `policy_digest` [VERIFIED src/paa/recorder/record.py:742-743; `PolicySpec.profile` rides in it — core.py:135,146]; the profile vocabulary `PROFILE_SPECS` + `profile_payload` [VERIFIED src/paa/ledger/profiles.py:125-154, 157-179]; thread mandate `policy_label` + `policy_version` sha [VERIFIED mandate.py:224-225]; the doctor already renders the pair — `policy profile` row with `PROFILE_DIGESTS` short sha [VERIFIED src/paa/cli/main.py:469-478]. Doors: record (`profile <name|none (mode-only)> · digest sha256:<12>` from the summary), thread (`label <policy_label> · version sha256:<12>`), verify/pr (`policy_label` from the signed mandate section). `ci_verify_only` never reaches the recorder [VERIFIED record.py:181-188 refusal], so the recorder-side item never sees it; the report still lists the vocabulary only as data, never as a claim. Provenance: live/derived (digest is recomputable — the verifier recomputes it [VERIFIED record.py:847-916 digest doors]).
**5. "Harness name/version and sandbox backend/level."** — Sources: `HarnessAdapter` **now carries** `version_range` [VERIFIED src/paa/evals/harnesses.py:171-179] and `evidence_tier` [VERIFIED :181-190, consistency-validated against `mediation` at :208-243] with the real `claude-code` adapter registered [VERIFIED :482-514; fakes at 368/387] — W0R's blocker (T-006 gap) is closed at this HEAD; sandbox facts: record summary `containment` block (`backend`, `isolation_level`) [VERIFIED core.py:409-410, 426-429] and `sandbox_report_rows` [VERIFIED src/paa/sandbox/base.py:942; doctor renders them main.py:494-512]. Honest semantics: `paa record run` wraps a **raw command** — the model renders `harness: <argv[0]> (unregistered command; version unclaimed)` unless the verb grows an adapter linkage (it does not in W3); `thread show` looks up `segment.harness` [VERIFIED thread/record.py:103] in the adapter registry (`get_adapter`) and renders name + version_range + tier when registered, `unregistered` otherwise. Doors: record (argv + containment backend/level), thread (registry lookup per segment), verify (named absence — the bundle carries no harness identity today; do not invent one). Provenance: live/derived.
**6. "Capture tier and mediation coverage."** — **THE item absent everywhere** (W0R map: MISSING on all run surfaces; "capture tier" appears nowhere in src/ — the code says `evidence_tier`). Decision (W0R §B.3 adopted): **two named facts, never one badge** — the §6.3 prohibition [NPS:386] and the doctor's own three-ways-counted rule [VERIFIED main.py:514-516 mandate-basis comment] both forbid folding. Sources: observed tier = `ObserveBundle.evidence_tier` [VERIFIED bundle.py:376, default `EVIDENCE_TIER` "T1", round-tripped at :493]; mediated coverage = the record's event histogram `counts` [VERIFIED record.py:557 counter; summary carries `counts` :689] over the proxy kinds `tool_call`/`tool_result`/`policy_denied` [VERIFIED record.py:126 vocabulary]; host capability = the doctor's mcp-proxy presence probe [VERIFIED main.py:627-636]. Doors: record tail — `observed: T1 (observe bundle present) · mediated: <n> proxied calls (k denials)` or `mediated: none (unmediated run)`; thread — per-segment tier from each segment's `record_run_dir` [VERIFIED thread/record.py:122] when readable, `n/a (record unreadable)` otherwise; doctor — one new host row (D1.3). Provenance: derived. Never "T2" from T1-only facts (plan B glossary :30: "Never infer T2 from T1").
**7. "Changes detected."** — Sources: `GitChanges.dirty/status/commits` [VERIFIED bundle.py:283-287 `dirty` property]; the bundle's diff section (verify). Doors: record (`changes: dirty (N commits, M status lines)` / `clean` / `git unavailable (<reason>)` — GitChanges' own honesty field [VERIFIED bundle.py:268-275]), verify + pr (from the signed diff section), thread (per-segment via record dirs when readable; else named absence). Provenance: signed (verify) / live (record).
**8. "Commands/tests and exact exit statuses."** — Sources: bundle `commands`/`tests` sections carry per-entry argv/source/exit_code/state [VERIFIED docs/interfaces/attested-bundle-spec.md:91-101]; `VerificationResult.observed_tests/asserted_tests` counts [VERIFIED verify.py:199-200]; record tail: `SandboxResult.exit_code` + duration [VERIFIED core.py:189; rendered record.py:262-263]; thread: per-segment `exit` column incl. `-` for open segments [VERIFIED thread.py:415]. Doors: verify + pr — per-entry rows with exact exit statuses (this is the item the count-only verify tail under-renders); record — the harness's own exit; thread — table unchanged, block summarizes green/red counts. Provenance: signed.
**9. "Approvals and policy denials."** — Sources: `VerificationResult.approvals` count [VERIFIED verify.py:201]; the approvals section rows (decisions) via `read_section`; policy denials = `counts["policy_denied"]` [VERIFIED record.py:126, proxy.py:449 appends `policy_denied`]. Doors: verify + pr (approval decisions list — today only a count is rendered [VERIFIED attest.py:436-442, 571]); record (`policy denials: <n>` when the record is mediated); thread (named absence at thread level unless segment records say otherwise). Provenance: signed (verify) / live (record). W0R's PARTIAL (counts only, no decisions) is completed on the verify/pr door only.
**10. "Unknown/missing evidence."** — Sources: `VerificationResult.warnings` [VERIFIED verify.py:202, rendered attest.py:443-449]; `RecordOutcome.attest_error` [VERIFIED core.py:194, rendered record.py:272-273 today]; open thread segment marker [VERIFIED thread.py:414]. Doors: all — every absence named anywhere in the block also aggregates here (`missing evidence: <list>`), so item 10 is the one-line roll-up a reviewer reads first. Provenance: live/signed.
**11. "Bundle location, digest and signer/trust status."** — Sources: record tail already prints the three locations [VERIFIED record.py:265-266 (record dir, observe bundle)] and the attest path + verify hint [VERIFIED :267-271]; the digest is `attest_bundle_id` [VERIFIED core.py:193] — rendered now (W0R noted "no digest"); trust status: the verify door's rule — `--trust` pins, else "self-asserted" [VERIFIED attest.py:14-15 module docstring, 351-355 option; the pr body states the same at :581-582]. Doors: record (locations + attest bundle id + `trust: self-asserted (no --trust at verify time)` — the tail cannot know a future verify's trust, so it states the key fact, not a claim), verify (chain root + key id + algorithm + trust — the headline already carries these [VERIFIED attest.py:426-435]; the block adds `trust: trusted (pinned by --trust)` / `self-asserted`), pr (same, from the manifest signature [VERIFIED attest.py:534, 554, 567-569]). Provenance: signed.

**Net flip check (W0R acceptance criterion):** items 1,4,5,6,7,10 gain their missing fields on the record tail; items 2,3,9 complete on thread/verify; item 6 exists nowhere today and lands on three surfaces. The golden order test (D7) is the reversal guard for the whole map.

### D1.3 The capture-tier row — surfaces decision

The investigator's operator-surfaces finding (W0R §1.2: three candidate surfaces; doctor has no such row today) resolves as follows — **BOTH doctor and record tail land in T-008**:

1. **`paa doctor` — one new host-capability row**, added as the **last row of the table** (after `sandbox adapter` at [VERIFIED main.py:651], before `console.print(table)` at :652 — the SKILL.md append-at-section-end rule; the P0.6 limitation rows 615-647 stay untouched above it). Row text derives from the probes the doctor already ran, so it cannot disagree with them:
   - `capture tier: T2 mediation available (mcp proxy present)` — when the `paa.recorder.proxy` probe passes [VERIFIED main.py:627-631];
   - `capture tier: T1 observed only (no proxy on this host)` — when it reports ABSENT [VERIFIED main.py:632-636];
   - dry-run sandbox ⇒ append `; dry-run — nothing executes` (the `_sandbox_adapter_status` precedent [VERIFIED main.py:669-689]).
   T-006's adapter tiers are per-adapter declared facts [VERIFIED harnesses.py:181-190]; the doctor row is the **host's** capability — the two never merge into one number.
2. **`paa record run` tail — the run-facts row** (item 6 of the block, D1.2 #6): observed + mediated, from the observe bundle + counts.
3. **`paa thread show` — segment tier cell/line** from each segment's record dir when readable (`n/a` otherwise). No `paa pipeline inspect` change [it already prints `evidence={d.evidence_tier}` — VERIFIED src/paa/cli/pipeline.py:107].

### D1.4 §6.1 step 3 + T-009 contract details

#### D1.4.1 §6.1 step 3 — "Select a supported harness and repository" in the init wizard

**The R5 constraint, read first as ordered** [VERIFIED tests/cli/test_init.py, 511 lines, whole file read]: the wizard's tested contract pins (a) the exact numbered checklist labels `"1. home directory"` … `"5. permission mode"` [test_init.py:240-255, literals at 247-253]; (b) the **exact** set of six `.env` keys a first run writes [test_init.py:310-331, `env_file_values(target) == expected` dict equality]; (c) a second run writes nothing and reports exactly `len(_WIZARD_KEYS)` = 6 "already set:" lines [test_init.py:357-373]; (d) when all six keys come from the environment, **no `.env` file exists at all** [test_init.py:380-401, `assert not (tmp_path / ".env").exists()`]; (e) the non-interactive default is the tested path — `--interactive` is deliberately not CI-driveable [test_init.py:21-23].

**Decision: a sixth checklist step "harness and repository" that PROBES and REPORTS, and writes no new key.** A new settings key for a default harness would require `config.py` (not in T-008's write-set) and would break pins (b)/(c)/(d) mechanically. Selection therefore surfaces as *reported facts + the door that acts on them*, consistent with the wizard's charter ("the wizard configures, it does not author" — [VERIFIED init_wizard.py:78-82 `_SCAFFOLD_OFFER` comment; printed never run at :539-544]) and with §6.1 step 3's substance (the operator *can* select: the step names the supported harnesses and the repository, and the run doors take `--harness` [VERIFIED thread.py:225-227]).

Mechanics:
- `WizardStep` gains a `probes_harness: bool = False` flag beside `probes_sandbox` [VERIFIED init_wizard.py:248]; the step is appended **last** in `_checklist`'s list literal [VERIFIED init_wizard.py:251-342 — the five steps at 261-274/275-288/289-303/304-327/328-341; the docstring's "order is load-bearing" :252-259 stays true: the new step depends on nothing and blocks nothing, so appending preserves the dependency order].
- The probe (`_report_harness_probe(console)`, rendered by the walk at [VERIFIED init_wizard.py:519-524] like the sandbox step): 
  1. **Registered harnesses**: iterate the adapter registry [VERIFIED harnesses.py:299-304 `register_adapter`; duplicate-id refusal :304] rendering `id · mediation · evidence_tier · version_range · known_bypasses count` — all declared facts, escaped [the probe discipline of `_report_sandbox_probe` :448-453: "a backend's self-report is data"].
  2. **Repository**: one `git rev-parse --is-inside-work-tree` + `--abbrev-ref HEAD` in the cwd with a bounded timeout; `repository: <cwd> (git, branch <b>)` or the honest `repository: not a git repository — bundle diff evidence needs one` (GitChanges' own honesty shape [VERIFIED bundle.py:268-275]); git absent ⇒ named, never swallowed.
  3. **The door line**: `start a run: paa record run -- <harness-cmd>` and `paa thread new <title> --harness <id>` (§6.1 steps 4-6's entry points) — printed, like the scaffold offer.
- **Knowingly updated test (exactly one)**: `test_the_checklist_walks_the_doctors_own_order` gains the literal `"6. harness and repository"` (positions==sorted still holds). Pins (b)/(c)/(d) pass unchanged **because the step writes nothing**; `_WIZARD_KEYS` [test_init.py:52-59] is untouched. New tests: probe content (registered adapters listed, bypasses disclosed, repository named, git-absent named), and a step-failure test (git missing ⇒ exit still 0 — a probe that cannot answer is a named line, not a refusal; the walk's exit contract [VERIFIED init_wizard.py:470-478 docstring "0 configured; 1 a step refused"] covers write failures only, catch block at :525-530).

#### D1.4.2 T-009 — the `paa-report/1` contract

**Which existing schema-pin pattern it follows, cited exactly** (the W0R §1.3 table, re-verified at this HEAD): the in-repo **constant + read-refusal + golden-literal pattern** —

| Contract | Constant | Read refusal | Golden test |
|---|---|---|---|
| `paa-record/1` | `RECORD_SCHEMA = "paa-record/1"` [VERIFIED src/paa/recorder/record.py:109] | `read_summary` raises unless the tag matches [VERIFIED record.py:242-258, refusal text at 253-256] | literal asserted in tests (tamper tests write the tag by hand, e.g. tests/recorder/test_record.py:293,303) |
| `paa-attest-bundle/1` | `ATTEST_SCHEMA` [VERIFIED src/paa/attest/format.py:40] | `read_manifest` refuses a foreign tag [VERIFIED src/paa/attest/bundle.py:969-979] | `pytest.raises(ValueError, match="paa-attest-bundle/1")` [VERIFIED tests/attest/test_bundle.py:201; also test_verify.py:243] |
| `paa-observe-bundle/1` | `BUNDLE_SCHEMA` [VERIFIED src/paa/observe/bundle.py:53] | `read_bundle` refuses [VERIFIED bundle.py:445-455] | `pytest.raises(ValueError, match="paa-observe-bundle/1")` [VERIFIED tests/observe/test_bundle.py:276] |
| `paa-thread/1` | `THREAD_RECORD_SCHEMA = "paa-thread/1"` [VERIFIED src/paa/thread/record.py:61] | `load_thread` refuses [VERIFIED thread/record.py:318-321] | `assert raw["schema"] == THREAD_RECORD_SCHEMA == "paa-thread/1"` [VERIFIED tests/thread/test_record.py:71; refusal :102; CLI json door asserts it too — tests/thread/test_cli.py:122] |
| `paa-eval-report/1` | `REPORT_SCHEMA` [VERIFIED src/paa/evals/runner.py:112, with the comment "Additive changes only within ``/1``" :111] | task-manifest loader refuses a foreign tag [VERIFIED src/paa/evals/tasks.py:228] | `assert on_disk["schema"] == "paa-eval-report/1"` [VERIFIED tests/evals/test_matrix.py:147] |

`paa-report/1` is the sixth member: constant in `src/paa/report/schema.py`, `read_report()` refuses absent/foreign tags with the same "not a `paa-report/1` … (schema=…)" sentence shape, golden test asserts the literal.

**The JSON schema document is a hand-written dict constant, not `model_json_schema()` output.** Evidence: the repo's validator implements a pure-Python JSON-Schema subset (ADR-0028 deviation) [VERIFIED schema_validator.py:13-27]; unsupported keywords are **ignored, not guessed** [VERIFIED schema_validator.py:25-27, 76]; the supported keyword table [VERIFIED src/paa/core/json_schema.py:158-192 KEYWORD_SPECS] contains `type/properties/required/additionalProperties/items/prefixItems/enum/min-max*/pattern/uniqueItems/anyOf/oneOf/allOf/not/$defs` + annotation keywords [VERIFIED :198-209] — but **not `$ref`**. A pydantic `model_json_schema()` emits `$defs` + `$ref` links and (with `extra="forbid"`) `additionalProperties: false`; validating that document through `SchemaValidator` would silently ignore the `$ref` linkage and validate weaker than the model — a schema that lies by leniency. Decision: `REPORT_JSON_SCHEMA` is written by hand in the supported subset, and D7's tests bind the three together (payload validates through `SchemaValidator` **and** round-trips through the pydantic model **and** the hand schema refuses a mutated payload), so neither validator can drift from the other. No new dependency [ADR-0028 constraint; `validate_instance` at VERIFIED schema_validator.py:201, `SchemaValidator` class :462-466].

**Field list (v1, additive thereafter — the runner.py:111 discipline):** top-level `schema: "paa-report/1"`, `report_version: 1`, `bundle_id`, `state` (§6.3 vocabulary — the six states, never a new string), `exit_code` (the `EXIT_BY_STATE` mapping [VERIFIED attest.py:52-59] — restated, never recomputed), `generated_at`, and eleven item blocks keyed `items: {1..11}` each `{value, present, absence_reason, provenance}` — the model's own shape, so JSON, text and Markdown are projections of one object. `items[6].value` is the two-fact capture row (D1.2 #6); `items[11].value` carries location + digest + trust status.

**Version negotiation (D2 row):** none is built. `/1` is the only version; `read_report` refuses a foreign or absent tag (named refusal, the `read_summary` sentence shape); a future `/2` would add a new constant and make readers accept both — the W0 out-of-plan note that `paa-eval-report/1`'s "Additive changes only within /1" is the repo's only negotiation mechanism, and it is sufficient here. No `format`/media-type machinery, no capability exchange.

#### D1.4.3 The three unversioned `--json` dicts and the producer Markdown: WRAP or REPLACE?

Evidence at this HEAD (all re-verified): `paa verify --json` = `{ok, state, bundle_id, chain_root, key_id, algorithm, created_at, evidence_count, observed_tests, asserted_tests, approvals, checks[], warnings[]}` [VERIFIED attest.py:387-409 — `state` landed in W1]; `paa record run --json` = `{run_id, run_dir, state, exit_code, events, observe_bundle, attest_bundle, attest_error}` [VERIFIED record.py:239-257]; `paa record verify --json` = `{run_dir, ok, phase, events, chain_root, histogram, problems}` [VERIFIED record.py:361-374]. None carries a schema tag. The only Markdown producer is `_pr_body` [VERIFIED attest.py:524-585]: bundle/goal/requested-by/chain/signature/test counts/approvals count/evidence count + fenced verify command, every untrusted value through `_md_scalar` [VERIFIED attest.py:502-510]; **no §6.3 state, no per-check table, no diff identity, no capture tier**; it refuses (exit 2) rather than rendering a failed bundle [VERIFIED attest.py:303-307, with the two-read tamper guard :309-333].

**Decision: REPLACE, in three scoped moves — not wrap.**
1. **`paa verify --json` becomes the `paa-report/1` payload, additively.** The dict gains `"schema": "paa-report/1"` and `"report_version": 1` plus the item blocks; **every existing key keeps its name and shape** (the additive-keys-only evolution the sibling contracts use). Rationale: P1.3's "JSON schema for CI and tooling" is precisely this door's output (the exit-code contract doc says CI reads the exit code and the spec table [VERIFIED attested-bundle-spec.md:159-184]; T-011's Action consumes this door — W0R §1.5.5 "the Action must consume the `paa verify` door… never `paa record verify`" [their COMMS 2026-12-13T14:28:20Z; `paa record verify` has no §6.3 exit contract, exits 0/1/2 only — VERIFIED record.py:393-394 exit 1, :359 exit 2]). The other two dicts stay run-door contracts, unchanged and untagged — they are producer-side summaries, not reviewer reports, and both are pinned by tests (D7); re-labeling them would break their consumers for no spec gain.
2. **`paa attest pr`'s body is produced by the report Markdown renderer, with the command's doors unchanged.** `_pr_body`'s internals (524-585) are replaced by `render_markdown(from_verification(result, bundle_dir))`; the integrity doors, the failed-verification refusal (exit 2), the two-read tamper guard and `--out` semantics stay byte-for-byte in behavior. What the body GAINS: the §6.3 state headline, the per-check table, the diff identity and the capture-tier row (items 2/6/8/9's signed facts — exactly what W0R found missing). The refused-rendering posture for POLICY_REJECTED/INVALID bundles is **kept** in W3 (a body describing an artifact as attested must not be produced for a tampered one — [VERIFIED attest.py:287-290]; a rejected-bundle *report* is T-011/T-010 follow-up territory, recorded in D7).
3. **`paa verify`'s human door gains the 11-item block** built from `VerificationResult` + the bundle's sections via `read_section` [VERIFIED verify.py:888], rendered after the existing check rows and state headline [VERIFIED attest.py:410-449], `markup=False` (the door's own discipline, :416-418, 433-434). The three formats then share one model — the W0R §2 "one data layer, three renderers, one contract" conclusion, landed.

#### D1.4.4 The escape lift (mechanism, D1.1)

T-009 lifts `_console_text`/`_plain_text`/`_longest_backtick_run`/`_md_scalar` [VERIFIED attest.py:456-510] verbatim into `src/paa/report/escape.py`; `attest.py` imports them (its `_pr_body`/`_md_command` keep working unchanged); `render.py`'s T-008 local `_flat_text` is deleted in favor of the canonical one. Parity test (hostile corpus: ANSI escapes, bidi overrides, backtick runs, lone surrogates) asserts old and new implementations agree before the delete — the corpus doubles as D7's Markdown-inertness golden.

### D1.5 What was explicitly NOT done and why

- **No new CLI verb** (`paa report <dir>`): it would need `cli/main.py` after T-008's window and has no consumer until T-011; T-010 (W4) owns the next main.py window and can add the verb over the same model. The doors that exist suffice for P1.3.
- **No `observe.py` tail wiring** (write-set boundary, D1.1); **no `paa record verify` changes** — its 0/1/2 exit contract is W0R-INV-capture's open ORCH question, not mine to resolve [their COMMS line; VERIFIED record.py:330-359, 393-394].
- **No JSON Schema *file* committed** (W0R §B.2 Option 1 rejected): zero `*.schema.json` precedent in the repo [RAN glob at 574ed36 per W0R; unchanged at this HEAD — no new one is created]; the hand-written `REPORT_JSON_SCHEMA` constant + a packaging-job emitter later is Option 2.
- **No web app** (P1.3's own prohibition [NPS:316]).
- **No policy-denial *decisions* backfill on record tails beyond the count** — the ledger's POLICY_* decision vocabulary is T-005's landed payload shape; the report renders what the record carries, and the verify/pr doors carry the decisions.

---

## D2. Failure-mode table

| Failure / abuse scenario | Behavior before | Behavior after | Covered by test |
|---|---|---|---|
| Attest step failed / no bundle on a finished run | tail prints red `attest failed: <err>` (record.py:272-273); items 2/7/9/11 absent silently | block renders item 11 `attested bundle: none (attest failed: <escaped err>)`; items 2/7/9 named absences; exit contract unchanged (275-276) | `test_a_run_without_an_attested_bundle_names_the_absence` |
| Observe bundle unreadable / hostile JSON at the record tail | tail prints paths only; a hostile bundle would break any naive renderer | builder catches (OSError, ValueError, UnicodeError) → `observe bundle: unreadable (<type>)`; item 2/6/7 named absences — the `record_verify` unreadable-record posture [VERIFIED record.py:332-359] mirrored | `test_a_hostile_observe_bundle_is_a_named_absence` |
| Hostile field values (ANSI/bidi/backticks/newlines) in harness argv, attest_error, warnings, bundle strings | tails print raw into rich (record.py:273 prints attest_error unescaped; thread table cells raw) | every string through `_flat_text` (console) / `_plain_text`+`_md_scalar` (Markdown) — the attest.py:456-510 discipline, parity-tested | `test_a_hostile_harness_string_renders_inert` + T-009's Markdown corpus test |
| Renderer on a missing/partial run dir (`paa record run` killed early → phase started, empty counts) | not applicable today (tail renders from the live outcome) | named absences; item 6 `mediated: none (unmediated run)`; never a KeyError on a missing counts key (`counts.get`, defaults) | `test_a_partial_record_renders_named_absences` |
| Wizard step failure (git missing; registry probe raises) | wizard has no such step | probe lines name the failure (`repository: not a git repository…`, `harness registry: <error named>`), exit stays 0 — a probe is not a write; the walk's refusal contract covers write failures only [VERIFIED init_wizard.py:518-530] | `test_the_harness_step_names_a_missing_git_and_still_exits_zero` |
| Schema round-trip on hostile input (foreign tag; extra keys; wrong types) | no reader exists | `read_report` refuses foreign/absent tag (record.py:253-256 sentence shape); pydantic `extra="forbid"` rejects unknown keys; `SchemaValidator` rejects type violations — all named errors, exit 2 door shape | `test_a_foreign_report_tag_is_refused_not_reinterpreted`, `test_a_report_with_extra_keys_is_refused` |
| Version negotiation (a future `/2`, or a `/1` payload missing `report_version`) | n/a | `/1` reader refuses missing `report_version`/foreign tag; `/2` is additive-new-tag later (D1.4.2) — no in-place reinterpretation, the `read_summary` invariant | same refusal tests |
| `paa verify --json` consumer pinned to the old keys | dict is unversioned, unstable by construction | all old keys present and unchanged (additive pin test); new keys added only | `test_paa_verify_json_is_paa_report_1_and_supersets_the_old_keys` |
| Markdown injection via bundle fields into PR body | `_md_scalar` already inert [VERIFIED attest.py:502-510] | renderer reuses the same helpers (D1.4.4); fence longer than any backtick run; controls flattened; lone surrogate refused [VERIFIED attest.py:481-487] | T-009 Markdown corpus golden |
| Doctor row overstates (dry-run host claims T2) | no row exists | row derives only from the probes already run (proxy presence + sandbox facts); dry-run appends the honest suffix (D1.3) | `test_the_doctor_reports_the_capture_tier_capability` (probe patched both ways, the test_doctor.py:58-78 `_invoke` pattern) |
| Item 6 folded into one green badge (the §6.3 prohibition) | n/a | two named facts, never one badge, on all three surfaces (D1.2 #6) | `test_the_capture_tier_row_names_observed_and_mediated_separately` |

---

## D3. Load and scalability analysis

- The renderer is pure and O(items + entries): one render per tail invocation; no caching, no shared state, no background work. 100× (a hundred runs summarized, or the Action matrix over N bundles — W0R §C Load) = N independent builds; nothing contends.
- I/O added per record tail: one `read_bundle` of the observe bundle (single JSON file, already capped by the observer's own transcript caps [VERIFIED bundle.py:335-350 `capped_stream`]) and one summary read (`read_summary`, record.py:242). Per verify tail: the sections `read_section` already reads for the checks — no new blob I/O beyond what `verify_bundle` performs, bounded by `MAX_BLOB_BYTES` 64 MiB / `MAX_MANIFEST_DEPTH` 64 [VERIFIED verify.py:118-124 per W0R §1.5.6; bounds unchanged at HEAD]. Memory: the report holds scalars and small lists (counts histogram, section entries) — no diff or transcript bodies are copied into the model (item 7 renders counts/heads, not diff text; a renderer that copied the diff would be the 1,000-line summary the spec forbids).
- Hot path: none (post-run diagnostic). Backpressure: none (no queues). What changes at 10×/100×: nothing structural; the Markdown/JSON renderers are the same object graph — T-011's Action may render per PR comment, still one render per bundle.

## D4. Security / threat model

- **Trust boundaries:** bundle bytes, record summary/events, harness argv/stdout, attest_error, warning strings are all untrusted. Mitigations: every string passes the flattener before any console/table/print; Markdown values pass `_md_scalar` (inert single-line code span, fence longer than any backtick run [VERIFIED attest.py:502-510]); console prints from the renderer use `markup=False` (the door discipline the tails already hold [VERIFIED thread.py:180-187, attest.py:416-418]); the report layer never executes bundle content — it only reads JSON/sections, the verifier's own §4.2 rule [VERIFIED verify.py:362-364 per W0R, unchanged].
- **Attacker capabilities considered:** a harness that emits markup-laden output (existing tails already disable markup for captured streams [VERIFIED thread.py:180-187]); a bundle crafted to spoof a second verdict or clear the terminal (the `_console_text` Cc/Cf/Zl/Zp flattening exists for exactly this [VERIFIED attest.py:460-467]); a PR body that escapes its fence via a path/value full of backticks (`_md_command`'s max(3, …) fence [VERIFIED attest.py:513-521]); a report consumer trusting `state` from an unverified source (the report is *derived from* verified input on the verify/pr doors; the record-tail door renders the run's own outcome and labels trust as self-asserted — it upgrades nothing).
- **Residual risk:** the record tail's block renders live (unsigned) facts with `provenance: live` — a reader must not mistake the block for a verified verdict; the item text carries the state word only from the actual outcome, and item 11 names trust honestly. The JSON payload's `state`/`exit_code` on the verify door come from the verified result only.

## D5. Rollout, migration and rollback plan

- **Ordering:** T-008 first (model + text renderer + three tail/wizard/doctor wirings + tests), then T-009 (schema + JSON/Markdown + attest.py wiring + `docs/interfaces/report-format.md`) — sequential, same branch, no overlap on any file except `render.py`, which T-009 only **appends to**.
- **Flags:** none — no masking flag is needed; the old tails' lines are replaced/extended in place, and every door's exit contract is untouched (record.py:275-276; attest.py:451-453; thread.py list/show refusals; wizard 0/1).
- **Compatibility window:** the only byte-level consumers are tests (updated knowingly, listed in D7) and docs citations (remapped in the same commits, §J below). External consumers of `paa verify --json` get additive keys only; the additive pin test is the compatibility guard. `paa-report/1` lands **with** its goldens before any consumer (T-011, W4) — the plan's reversibility rule [VERIFIED plan :26].
- **Migration:** none (no stored format changes; the report is generated at read time — the `EvalReport` precedent, a read-time artifact [W0R §1.3]).
- **Rollback:** revert the task's commits (two clean units); no data to migrate back; the citation remap travels with each unit so a revert restores the old citations with the old line numbers. Point of no return: none in W3 (T-011 binding is W4; nothing external consumes `/1` in W3).
- **Wave mechanics:** `scripts/status.py --write` regenerates the README block after the wave's edits (machine-enforced by the CI `status` job [W0R §2; VERIFIED plan :23, :131]); implementers never hand-edit the README block.

## D6. Observability

- The feature **is** observability: the 11-item block is the operator-facing summary; the doctor's capture-tier row is the host-facing capability line; `paa verify --json`'s versioned payload is the machine-facing one. No new log lines, metrics or alerts are added by T-008/T-009 (the report layer logs nothing — a pure projection).
- Failure visibility: every degraded path renders a *named absence* on an operator surface (D2) instead of a silent gap — that is the observable. The `RunReport.provenance` field makes signed-vs-live auditable in the JSON door.
- Wave-level: scoped gate outputs quoted in the implementers' reports (repo rule); COMMS CONTRACT lines declare the seam for W4's T-010/T-011 brief writers.

## D7. Open risks, follow-ups, and the exact test list

**Ticket-ready risks / follow-ups:**
1. **Citation remap mass (highest cost).** Any `cli/main.py` edit shifts the ~191 hotspot citations (116 in `docs/Audit/*`) [W0R §A, at 574ed36]; T-008's main.py doctor-row insertion and tail edits in `record.py`/`thread.py`/`init_wizard.py` shift citations that already exist in `docs/modules/cli.md` (e.g. it cites `cli/record.py:264` for `record verify` — **already pre-rotted**: the command sits at record.py:320 at HEAD [VERIFIED record.py:320-324 vs docs/modules/cli.md:45]) and `docs/operations/configuration-and-environment.md` (`init_wizard.py:134`, `init_wizard.py:424` [VERIFIED cli.md:64,76 — actual: append_setting 134-161 ✓ still true; run_wizard walk-write region now 470-545, `:424` now points inside `_apply_entry`]). T-008 must run the conventions test + a docsgraph citation audit after each file edit and re-anchor from content (SKILL.md mechanical-pass discipline). New load-bearing citations (the tail line ranges) should be **added as PINNED_ANCHORS** entries — the table has zero cli pins today [VERIFIED test_docs_references.py:131-174] — per the SKILL.md rule W0R quoted.
2. **click 8.1.8 `mix_stderr` environment failure still present at HEAD** — `tests/cli/test_pipeline_new_cli.py::TestTheExitContract::test_usage_is_exit_2` reads `Result.stderr` which raises under click 8.1.8 [VERIFIED test_pipeline_new_cli.py:70-77; W0R §3.1 analysis]. Not T-008/T-009's file; scoped runs under `/home/z/.venv` will show 1 environment failure in tests/cli — implementers must quote it as pre-existing, not chase it; ORCH still owns the reconciliation (W0R finding #1).
3. **Rejected-bundle reviewer report** (POLICY_REJECTED/INVALID Markdown): deliberately out of W3 (D1.5); T-011's Action needs the JSON (which carries state) more than the Markdown; ticket for W4 with the `verify --json` additive model as the vehicle.
4. **`paa observe` tail wiring** — one-line follow-up, posted to COMMS as a NEED for W4 (write-set boundary, D1.1).
5. **`attest pr` body bytes change** → docs that quote the body's sections (`docs/Audit/agent-25-validation-integrity.md:106` cites `cli/attest.py:301-363`) must be re-anchored in T-009's remap.
6. **Item 4/5 sparsity** on unregistered-command runs: the named-absence rule is the honest answer; if ORCH later wants `record run` to name an adapter (a `--harness` linkage), that is a recorder-surface change outside W3.

**Exact tests (names + files; each fails before its fix):**

T-008 — new file `tests/report/test_render.py` (module docstring states the pinned §6.2 order):
- `test_the_run_summary_shows_the_eleven_items_in_the_spec_order` — golden over a synthetic `RecordOutcome` + loaded observe bundle fixture: asserts the exact 11 labelled lines in order. **Fails before** (no module).
- `test_a_run_without_an_attested_bundle_names_the_absence` — attest-failed fixture; asserts item 11's named absence + unchanged exit semantics live in the CLI (not the renderer).
- `test_the_capture_tier_row_names_observed_and_mediated_separately` — mediated run (counts with tool_call/policy_denied) vs unmediated fixture.
- `test_a_hostile_harness_string_renders_inert` — escape parity corpus (also pins the T-009 lift target).
- `test_a_thread_summary_carries_the_mandate_and_workspace` — items 2/3/4/5 at thread granularity from a real `ThreadRecord`.
- `test_a_partial_record_renders_named_absences` — empty counts / phase-started fixture.
- Door tests: `tests/recorder/test_cli.py` gains `test_the_record_tail_shows_the_eleven_items_in_order` + `test_the_json_door_still_carries_the_run_contract` (pins the unchanged `--json` dict keys); `tests/thread/test_cli.py` gains `test_show_appends_the_summary_block_after_the_table`.
- Wizard: `tests/cli/test_init.py` — **update** `test_the_checklist_walks_the_doctors_own_order` (+6th label; the one knowing update, D1.4.1) and add `test_the_harness_step_reports_registered_adapters_and_the_repository`, `test_the_harness_step_names_a_missing_git_and_still_exits_zero`, `test_the_harness_step_writes_nothing` (pins (b)/(c)/(d) survive: exact keys, no new writes).
- Doctor: `tests/cli/test_doctor.py` gains `test_the_doctor_reports_the_capture_tier_capability` (proxy probe patched both ways, per the file's `_invoke` pattern [VERIFIED test_doctor.py:58-78]).

T-009 — new file `tests/report/test_schema.py`:
- `test_the_report_json_carries_the_paa_report_1_tag` — golden fixture, asserts the literal (the thread/test_record.py:71 pattern).
- `test_the_report_payload_validates_against_the_committed_schema_constant` — `SchemaValidator.validate_instance(payload, REPORT_JSON_SCHEMA)` [VERIFIED schema_validator.py:201].
- `test_the_report_round_trips_through_the_pydantic_model` — `RunReport.model_validate(report_payload(...))` equality.
- `test_a_foreign_report_tag_is_refused_not_reinterpreted` + `test_a_report_with_extra_keys_is_refused` — `read_report` + `extra="forbid"`.
- `test_the_markdown_renders_every_untrusted_value_inert` — the hostile corpus through `render_markdown` (fence/control-char/Unicode classes from the attest tests).
- `test_paa_verify_json_is_paa_report_1_and_supersets_the_old_keys` — invokes `paa verify --json` on the standard fixture bundle; asserts old keys unchanged + schema tag + item blocks (the additive pin; **fails before** the tag/fields land).
- `test_attest_pr_body_is_the_report_markdown` — body == `render_markdown(...)` for the same fixture; existing `attest pr` refusal tests (tests/attest) must stay green untouched.
- `test_the_three_formats_agree_on_bundle_id_and_state` — text/JSON/Markdown cross-check.

**Which fail before:** all of the above fail before their unit lands (the T-008 goldens fail at import/collection of the missing module; the T-009 door pins fail on the unversioned payload). Reversion guard: reverting T-008 kills the order golden; reverting T-009 kills the tag/round-trip/additive pins.

---

## Write-set declarations (sequential: T-008 then T-009)

**T-008 (first; sole `cli/main.py` writer of wave 3):**
- MAY create/modify: `src/paa/report/__init__.py`, `src/paa/report/model.py`, `src/paa/report/render.py` (text renderer + local `_flat_text` only); `src/paa/cli/record.py` (human tail 259-273 region only); `src/paa/cli/thread.py` (`show` block append); `src/paa/cli/init_wizard.py` (new step + probe, appended in `_checklist`); `src/paa/cli/main.py` (doctor capture-tier row only, appended as the last table row); `docs/modules/cli.md` (+ re-anchor the docs its edits shift); `tests/report/test_render.py` (new); `tests/recorder/test_cli.py`; `tests/thread/test_cli.py`; `tests/cli/test_init.py`; `tests/cli/test_doctor.py`. MAY run `scripts/status.py --write` at unit end (generated README block only).
- FORBIDDEN: `src/paa/cli/attest.py`, `src/paa/cli/observe.py`, `src/paa/attest/**`, `src/paa/recorder/**`, `src/paa/observe/**`, `src/paa/thread/**`, `src/paa/evals/**`, `src/paa/ledger/**`, `src/paa/config.py`, `src/paa/core/**`, `docs/interfaces/**` (report-format.md is T-009's), `tests/attest/**`, `tests/conventions/**` (run, don't edit), `README.md` (gate-regenerated), everything not listed above. No commits to any file outside this list; NEED/DEFERRED-DEPENDENCY via COMMS otherwise.

**T-009 (second; after T-008 lands):**
- MAY create/modify: `src/paa/report/schema.py` (new); `src/paa/report/escape.py` (new — the lift, D1.4.4); `src/paa/report/render.py` (**append** `render_markdown`/`report_payload` only; `render_text` output unchanged); `src/paa/cli/attest.py` (`_pr_body` internals, `verify` human block append, `verify --json` additive fields + tag, helper imports after the lift); `docs/interfaces/report-format.md` (new — beside `record-format.md`/`observe-bundle.md`); `tests/report/test_schema.py` (new); `tests/attest/**` (updated goldens/additive pins only); citation re-anchors its attest.py edits shift (e.g. docs/Audit/agent-25).
- FORBIDDEN: `src/paa/cli/main.py` (W3's window is spent), `src/paa/cli/{record,thread,observe}.py`, `src/paa/cli/init_wizard.py`, `src/paa/report/model.py` (interface frozen by T-008; changes need a COMMS CONTRACT to the T-008 owner/ORCH), all the T-008 forbidden list above.
- Both: never weaken/skip a pinned test to make a door pass (standing orders §7); quote scoped gate output; commit code before docs, trailers per standing orders §15.

---

## Self-check against the brief's non-negotiables

1. Read-only honored — writes: this record + 3 COMMS appends. ✓ 2. Every claim tagged; every line number re-verified at 21d4a4a this session (shifts vs W0R noted inline). ✓ 3. The 11 items quoted verbatim (§0) and mapped item-by-item with EXISTS/PARTIAL/MISSING lineage and source symbol + door per item (D1.2). ✓ 4. ORCH defaults respected: new `src/paa/report/`; T-008 sole main.py writer; §6.3 six-state contract consumed via landed `EXIT_BY_STATE` [VERIFIED attest.py:52-59]; `paa-report/1` follows the constant+read-refusal+golden pattern cited exactly (D1.4.2 table). ✓ 5. Written early, ORCH-DIGEST first, appended as verified. ✓
