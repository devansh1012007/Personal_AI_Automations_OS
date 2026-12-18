<!-- ORCH-DIGEST:START -->
agent: W0R-INV-cli | domain: CLI/CI (T-008 §6.2 run summary, T-009 paa-report/1, T-010 review stage, T-011 GitHub Action) | status: DONE
items: 4 verified / 0 ALREADY-FIXED / 0 NOT-REPRODUCIBLE / 1 PARTIAL / 0 MISCLASSIFIED
proposed_tasks: 4 (SURFACE 1, DEEP 3)
top_risks: (1) 191 docs path:line citations land in the 5 hotspot files (116 in docs/Audit/*) — any cli/main.py edit shifts them; (2) scoped baseline is RED under this venv: tests/cli/test_pipeline_new_cli.py::TestTheExitContract::test_usage_is_exit_2 fails via click 8.1.8 mix_stderr (environment-sensitive, see §3.1); (3) paa-report/1 is a versioned contract that must land WITH its schema+golden tests before the T-011 Action consumes it
cross_domain_conflicts: none blocking. T-002R (W0R-INV-capture) owns verify.py/exit codes — my report consumes their contract, does not change it; T-005 (policy) owns the §6.2 item-4 vocabulary (policy profile/version). Cross-read of capture's COMMS (2026-12-13T14:28:20Z): the `paa record verify` door has NO §6.3 exit contract (0/1/2 only, record.py:267-341) and needs an ORCH decision — my domain is unaffected as long as T-009/T-011 consume the `paa verify` door only (EXIT_BY_STATE, cli/attest.py:52-59); T-011 must NOT route through `paa record verify`
out_of_plan_discoveries: 3 (click 8.1.8 CliRunner failure; docs/Audit citation mass; repo has zero *.schema.json + no jsonschema dep — paa-report/1 must follow the in-repo constant+golden pattern)
confidence: high (every claim source-verified at 574ed36; one test outcome flagged ASSUMED-environment pending background baseline)
last_comms_line_read: 2026-12-13T15:07:00Z (last line is my own DONE; siblings W0R-INV-evals DONE 14:23:07Z and W0R-INV-capture DONE 14:28:20Z read and cross-referenced)
<!-- ORCH-DIGEST:END -->

# Investigation report — W0R-INV-cli — CLI/CI domain (T-008/T-009/T-010/T-011)

## 0. Scope and method

- **Tree state:** branch `evrt/w1r-reconcile-harden`, HEAD `574ed36`, code identical to `d1772bd`. [RAN `git branch --show-current` -> `evrt/w1r-reconcile-harden`; `git log --oneline -3` -> 574ed36 / d1772bd / 316468f]
- **Required reading done in order:** STANDING-ORDERS.md, AGENTS.md (rules section, gate section, citation-lock section), `.opencode/skills/paa-docs-and-adr/SKILL.md`, plan sections C/E/I/J/K, `NEW_PRODUCT_SPEC.md:284-330` + `:340-390` (acceptance sentences quoted below verbatim), stale baseline `reports/w0-investigation/INV-cli.md`, `docs/interfaces/attested-bundle-spec.md`, report template.
- **Method:** read-only source reading with `path:line` verification of every plan claim in my domain; one grep-backed citation-surface audit executed through the repo's own `paa.docsgraph` machinery (the same module `tests/conventions/test_docs_references.py` uses) from a `/tmp` script; one scoped pytest run the brief explicitly permits (`tests/cli tests/attest`). No branch switch, no commit, no writes outside my report + COMMS.
- **What I did NOT do:** full suite (a background run owns it), `paa verify`/`paa record run` live execution (no runtime), verifier-internals audit beyond the CLI/report-facing surface (INV-capture's domain), doctor probe internals (INV-policy's domain), evals scoring internals beyond the runner seams (INV-evals' domain).
- **Environment note:** the repo-local `.venv` does not import `paa` (ModuleNotFoundError); the background baseline and my scoped run both use `/home/z/.venv/bin/python` (editable install of THIS tree, `paa 4.2.0`, click 8.1.8 / typer 0.23.1 — versions checked [RAN `python -c "import click, typer"` -> click 8.1.8 typer 0.23.1]).

### Verbatim acceptance sentences (the contracts T-008..T-011 implement)

`NEW_PRODUCT_SPEC.md` (unchanged since `474d457` per plan C history):

- **P1.1** (284-292): "Verify uploaded bundle using a pinned PAA version or digest. / Support explicit repository trust configuration. / Check repository and commit binding. / Render a concise PR comment/check summary. / Fail closed for required policy/evidence conditions. / No automatic merge/deploy. / Test malicious artifacts and fork PRs." [VERIFIED NEW_PRODUCT_SPEC.md:284-292]
- **P1.3** (309-316): "Produce: CLI text summary; JSON schema for CI and tooling; Markdown summary for PR body/comment. … Do not build a new web app to display these formats in P1." [VERIFIED NEW_PRODUCT_SPEC.md:309-316]
- **P1.4** (318-320): "Allow a second harness or deterministic analyzer to inspect the exact final diff and return structured findings. The review result is evidence, not authorization to merge. A model cannot convert a failing test or denied action into a pass." [VERIFIED NEW_PRODUCT_SPEC.md:318-320]
- **§6.1** (348-357): seven steps — 1 Install PAA; 2 Run `paa init` and `paa doctor`; 3 Select a supported harness and repository; 4 Start a run under the default safe profile; 5 View the actual capture tier and sandbox facts; 6 Produce a bundle; 7 Verify the bundle locally or on another machine. "Target onboarding objective: first valid bundle in under 10 minutes … a product target to test, not a current measured result." [VERIFIED NEW_PRODUCT_SPEC.md:348-357]
- **§6.2** (361-374): "A completed run summary must show, in this order: 1. Outcome and run ID. 2. Repository and final commit/diff identity. 3. Mandate basis and requester assurance. 4. Policy profile/version. 5. Harness name/version and sandbox backend/level. 6. Capture tier and mediation coverage. 7. Changes detected. 8. Commands/tests and exact exit statuses. 9. Approvals and policy denials. 10. Unknown/missing evidence. 11. Bundle location, digest and signer/trust status. A user should not have to read 1,000 lines of logs to understand whether a run is acceptable." [VERIFIED NEW_PRODUCT_SPEC.md:361-374]
- **§6.3** (378-386): six states `VERIFIED` / `VERIFIED_WITH_WARNINGS` / `POLICY_REJECTED` / `INCOMPLETE` / `UNKNOWN_OUTCOME` / `INVALID`, plus "No single green 'success' badge should hide a T1-only capture or an unresolved external action." [VERIFIED NEW_PRODUCT_SPEC.md:378-386]

---

## 1. Per plan item

### 1.1 Claim block 1 (plan C:45 → T-008): no `run_summary` symbol; the two tails; the 11-item map

- **Existence verdict:** verified with one nuance (the "only #1 and #11" clause is true of the `paa record run` tail but understates `paa thread show`, which carries partial data for items 2/3/4/5).
- **Evidence:**
  - **`run_summary` symbol: absent.** [RAN `rg run_summary` over the whole repo -> 3 hits, all prose in docs: plan C:45, `reports/w0-investigation/INV-cli.md`, my brief. Zero hits in `src/` or `tests/`.] [VERIFIED — grep run at 574ed36]
  - **`paa record run` tail:** exactly as the plan says, at [VERIFIED src/paa/cli/record.py:205-220]: line 206-211 prints state (green if `clean_exit` else yellow) + `exit=` + duration ms; 212 `record: <run_dir>`; 213 `observe bundle: <path>`; 214-218 attested bundle path + `verify: paa verify <dir>` hint; 219-220 red `attest failed: <error>`. The `--json` door at [VERIFIED src/paa/cli/record.py:186-204] prints `{run_id, run_dir, state, exit_code, events, observe_bundle, attest_bundle, attest_error}` — note `run_id` and `attest_error` are **JSON-only**; the human tail does not print them. Exit contract: non-`clean_exit` → `typer.Exit(1)` [VERIFIED src/paa/cli/record.py:222-223].
  - **`paa thread show` tail:** exactly as the plan says, at [VERIFIED src/paa/cli/thread.py:378-419]: command 378-383; human lines 400-405 (`thread:`/`title`/`workspace`/`status`/`mandate:`/`ledger:`); segment table 406-419 (columns `segment, harness, started, ended, exit, packet, evidence`). The mandate line comes from `_mandate_line` [VERIFIED src/paa/cli/thread.py:138-151]: `basis=… requester=<kind>:<id> policy=<policy_label> workspace=<scope.workspace>`. `--json` door prints `{"schema": "paa-thread/1", **record.model_dump()}` [VERIFIED src/paa/cli/thread.py:394-398]. The outcome tail shared by `run`/`swap` (`_print_outcome`, thread.py:154-201) prints bounded stdout, segment fate, packet hash, evidence pointer; `_exit_code_of` = 0 only clean+untimed-out [VERIFIED src/paa/cli/thread.py:203-205].
  - **`paa observe` tail (third run-level surface the plan does not name):** [VERIFIED src/paa/cli/observe.py:212-224] — state/exit/duration, `bundle: <path>`, `correlation: <run_id>`. Same shape as record's tail minus the record dir.
  - **Audit shift confirmed:** the stale baseline cited the record tail at `record.py:201-216` and the wizard at `init_wizard.py:424-491`; both moved (audit campaign PRs #8–#11). The plan's current citations (205-220, 470-545, 378-419) are correct at this HEAD. [VERIFIED by direct read]

#### The §6.2 11-item map (item-by-item; EXISTS = fully present on an operator surface, PARTIAL = some fields, MISSING = absent everywhere)

| # | Spec item (order is load-bearing) | `record run` tail (record.py:205-220) | `thread show` (thread.py:400-419) | `observe` tail (observe.py:215-224) | `verify` / `attest pr` | Verdict | Where the data already lives |
|---|---|---|---|---|---|---|---|
| 1 | Outcome and run ID | state only (208); run_id JSON-only (190) | status only (403) | state only (217) | `verify` prints §6.3 state headline (attest.py:426-435) | **PARTIAL** | `RecordOutcome.state/.run_id` [VERIFIED src/paa/recorder/core.py:163-180]; §6.3 state on `VerificationResult.state` [VERIFIED src/paa/attest/verify.py:179-207] |
| 2 | Repository and final commit/diff identity | MISSING | `workspace:` (402) + mandate scope workspace (150) — no commit/diff id | MISSING | diff section carries head/status/commits [VERIFIED src/paa/attest/bundle.py:353-407] | **PARTIAL** (thread show workspace only) | bundle `diff.git.head`, `_git_facts` |
| 3 | Mandate basis and requester assurance | MISSING | `mandate:` line = basis + requester kind:id + policy_label (404, 138-151) | MISSING | `attest pr` renders "Requested by (asserted) … under policy …" [VERIFIED src/paa/cli/attest.py:565-566] | **PARTIAL** | mandate section of bundle; `ThreadRecord.mandate` |
| 4 | Policy profile/version | MISSING (policy_digest stamped in record, never rendered) | `policy=<policy_label>` inside mandate line — a label, not a profile/version | MISSING | — | **PARTIAL** (label only) | `policy_digest` + `policy_config` event at the append choke point [VERIFIED src/paa/recorder/record.py:596-603]; profile vocabulary is T-005 (W2) |
| 5 | Harness name/version and sandbox backend/level | MISSING (runs a raw command; no harness identity) | `harness` column (407/412) — name only, no version; no sandbox | MISSING | — | **PARTIAL** (name only) | `HarnessAdapter` has no version_range/evidence_tier fields [VERIFIED src/paa/evals/harnesses.py:60-68] (T-006); sandbox rows via `sandbox_report_rows` [VERIFIED src/paa/cli/main.py:488-491] |
| 6 | Capture tier and mediation coverage | MISSING | MISSING | MISSING | — | **MISSING** on run surfaces | observe bundle `evidence_tier="T1"` [VERIFIED src/paa/observe/bundle.py:376,53]; recorder flight record = `paa-record/1` T2 [VERIFIED src/paa/attest/verify.py:830-843]; mediation coverage metric absent (T-012) |
| 7 | Changes detected | MISSING | MISSING | MISSING | diff section + `--workspace` drift check [VERIFIED src/paa/attest/verify.py:899-967] | **MISSING** on run tails | observe `GitChanges` [VERIFIED src/paa/observe/observer.py:443-446]; bundle diff section |
| 8 | Commands/tests and exact exit statuses | harness's own exit code only (209) | per-segment exit (415) | exit code (218) | `verify` counts observed/asserted, not statuses (436-442); sections carry `exit_code` per row [VERIFIED docs/interfaces/attested-bundle-spec.md:97-98] | **PARTIAL** | bundle `commands`/`tests` sections (argv, source, exit_code, state) |
| 9 | Approvals and policy denials | MISSING | MISSING | MISSING | `attest pr` approvals count (571); `verify` approvals count (439) | **PARTIAL** (counts only, no decisions) | approvals section rows; POLICY_* ledger rows (T-005 adds profile/digest/target/source) |
| 10 | Unknown/missing evidence | red `attest failed` line only (219-220) | yellow `open` marker on running segment (414) | MISSING | `verify` warnings block (443-449) | **PARTIAL** | `VerificationResult.warnings`; `RecordOutcome.attest_error` |
| 11 | Bundle location, digest and signer/trust status | locations only: record dir (212), observe path (213), attest dir (215) + verify hint (216-218) — no digest, no trust status | `evidence` column = record_run_dir (417); packet sha short (416) | bundle path (221) | `verify` headline = bundle id + chain + key id + algorithm (426-435), trust via `--trust` else "self-asserted" | **PARTIAL** (location everywhere; digest/trust only on `verify`) | manifest `chain_root`/`signature.key_id`; `EXIT_BY_STATE` [VERIFIED src/paa/cli/attest.py:52-59] |

- **Net:** the plan's "only #1 (partial) and #11 (location only) exist" is accurate **for the `record run` tail**, and the claim's spirit (no ordered renderer; no surface shows all 11) is fully confirmed — no surface emits the items in order, and items 6 and 7 are absent from every run-level surface. But as a statement about both tails it undercounts: `thread show` already carries partials for 2/3/4/5, which T-008 can complete rather than invent. Classification of the claim: **PARTIAL (verified, with that nuance)**.
- **Root cause chain:** symptom (no 11-item ordered summary) → mechanism (each tail renders the subset its own verb owns; the summary was never a deliverable) → origin (spec §6.2 post-dates the doors; W0 finding stands unchanged at this HEAD).
- **Blast radius for T-008:** new `src/paa/report/` module; the three tails (`cli/record.py`, `cli/thread.py`, `cli/observe.py`) delegate to it; `cli/main.py` only if a new verb is added (plan makes T-008 the sole cli/main.py writer of W3); existing tail pins: `tests/recorder/test_cli.py:40-109` (artifact set + exit contract), `tests/thread/test_record.py` (record model), thread CLI tests. `run_id`/`attest_error` currently JSON-only — the human tail must gain them (spec item 1). Golden order test (exact 1→11 label order) is the reversal guard.
- **Fix options:** see §B.1 (three seam options; recommend Option C).
- **Long-run test:** Source = renderer is a pure function of `RecordOutcome` (+ optional bundle verification); Load = one render per run, no shared state; Hostile = every untrusted field flattened through the existing `_console_text`/`_plain_text` discipline [VERIFIED src/paa/cli/attest.py:456-487]; Operability = 11 labelled items in order, missing data named ("missing", not blank); Reversal = the 11-label order golden fails if the renderer is reverted.
- **Classification:** SURFACE (renderer over data that already exists; the only new contract is paa-report/1 itself, which is T-009's).
- **WRITE-SET:** `src/paa/report/` (new), `src/paa/cli/{record,thread,observe}.py` tails, `cli/main.py` (sole writer, only if a door is added), `docs/modules/cli.md`, `tests/report/` + existing tail tests. **DEPENDS-ON:** T-006 (harness identity for item 5), T-005 (item 4 vocabulary), T-002R (state/exit pins). **CONTRACT-SET:** none new beyond T-009's.
- **Acceptance criteria:** every row of the map above flips to EXISTS on one ordered renderer; the order test asserts 1→11; item 1 carries run id + §6.3 state; item 11 carries location + digest + trust status; capture-tier row present (item 6).

### 1.2 Claim block 2 (plan C:46 → §6.1): init wizard steps, harness/repo step, capture-tier row

- **Existence verdict:** verified (with one surface nuance).
- **Evidence:**
  - **`run_wizard` exists at exactly [VERIFIED src/paa/cli/init_wizard.py:470-545]** (file is 546 lines). It builds settings, builds the runtime up front (495-508), walks `_checklist` steps (519-524), writes unset keys to `.env` with why-comments, and ends at the scaffold door **printed, never run**: `_SCAFFOLD_OFFER = "paa pipeline new my-first-loop"` [VERIFIED src/paa/cli/init_wizard.py:82, 539-544].
  - **Exactly 5 steps, in order home/storage/sandbox/provider/mode:** `_checklist` at [VERIFIED src/paa/cli/init_wizard.py:251-342] — "home directory" (261-274, `PAA_HOME`), "storage backend" (275-288, `PAA_STORAGE__BACKEND_RELATIONAL=sqlite`), "sandbox backend probe" (289-303, `PAA_SANDBOX__BACKEND=auto`, `probes_sandbox=True`), "model provider" (304-327, echo + escalation none), "permission mode" (328-341, `PAA_POLICY__MODE=ASK`). The docstring states the order is load-bearing. **No harness/repo selection step exists** — §6.1 step 3 is absent, as the plan says.
  - **The wizard reuses the doctor's probe:** `_report_sandbox_probe` renders `collect_sandbox_facts` + `sandbox_report_rows` — "the same helpers `paa doctor` uses — so the two surfaces cannot disagree on the same host" [VERIFIED src/paa/cli/init_wizard.py:430-467; doctor at src/paa/cli/main.py:446-638].
  - **Capture-tier row on operator surfaces: absent from all run/host surfaces the plan names**, with one nuance: `paa pipeline inspect` prints `evidence={d.evidence_tier}` for *pipelines* [VERIFIED src/paa/cli/pipeline.py:104-107], and the chat TUI shows evidence tier [VERIFIED src/paa/tui/chat/screens.py:650,955]. But `paa doctor` (rows enumerated at main.py:458-634: version, home, permission mode, relational/vector/graph/queue/model router, sandbox rows, open tasks, mandate counts, reflection, chat model, mcp token, chat tui, ast scanner, mcp proxy, signing key, sandbox adapter) has **no capture-tier/mediation row**; nor do `record run`/`thread show`/`observe` tails. The phrase "capture tier" appears nowhere in `src/` [RAN `rg "capture tier|capture-tier|Capture tier" src/` -> 0 hits]; the code says `evidence_tier`.
  - **Surfaces that would carry the capture-tier row** (the brief's question):
    1. **`paa doctor`** — capability-level row, beside the existing P0.6 limitation rows (main.py:598-634). The ingredients are already probed there: "mcp proxy available" (610-614) implies T2 mediation is *possible*; its absence = T1-only host. One row like `capture tier: T2 mediated (proxy present)` / `capture tier: T1 observed only (no proxy)` derived from the same presence probes cannot disagree with the limitation rows.
    2. **`paa record run` tail** — run-level: the run *was* observed (observe bundle, tier T1) and *mediated* iff the proxy joined (recorder proxy events in `RecordOutcome.counts` [VERIFIED src/paa/recorder/core.py:176]; flight record kind `paa-record/1` [VERIFIED src/paa/attest/verify.py:830-843]). Two named facts (observed / mediated), never folded into one badge — the same three-ways-counted rule the doctor already applies to mandate bases (main.py:497-513).
    3. **`paa thread show`** — segment-level: the `evidence` column already points at the record dir; a tier cell (or a column) reuses the same derivation.
  - **Plan C:46's "bundle+verify work end-to-end"** (not my § to prove, but confirmed by the tails): `record run` builds record → observe bundle → attest bundle and prints the verify hint [VERIFIED record.py:212-218]; the W1 W0-baseline's "wizard ends at a printed door" finding stands.
- **Root cause chain:** the wizard was scoped as *configure only* (init_wizard.py docstring lineage; stale baseline W0 §6.1); §6.1 step 3 (select harness+repo) has no home because `HarnessAdapter` carries no identity/version fields (T-006's gap) and no registry of the operator's repositories exists.
- **Blast radius for T-008:** `cli/init_wizard.py` (add step between mode and the scaffold offer, or extend the checklist structurally — the checklist is a list literal, so appending is the insert-shift-safe move per SKILL.md), `cli/main.py` doctor row, the three tails for the run-level row; docs/modules/cli.md + docs/operations/configuration-and-environment.md (they cite init_wizard.py:134 and :424 today [VERIFIED via docsgraph citation audit, §A]).
- **Long-run test:** Hostile = a tier row that cannot be derived (no proxy, dry-run sandbox) must say so, not default to the strongest claim; Reversal = removing the row flips the doctor golden; Operability = doctor and record tail cannot disagree (both derive from the same probes/events).
- **Classification:** SURFACE.
- **DEPENDS-ON:** T-006 (real adapter identity) for §6.1 step 3; nothing for the tier row.

### 1.3 T-009 (P1.3 `paa-report/1`): no stable JSON schema; only producer-side Markdown — verified

- **Existence verdict:** verified (the gap the plan claims reproduces exactly).
- **Evidence:**
  - **No JSON Schema anywhere.** [RAN glob/ls for `**/*.schema.json` -> none; `rg -l "jsonschema|\$schema" src/ pyproject.toml` -> no JSON-Schema *file*; ADR-0028 deviation recorded in src/paa/validation/schema_validator.py:7-18 — the repo deliberately implements a pure-Python JSON-Schema subset (`SchemaValidator` + the keyword table in `src/paa/core/json_schema.py:158-209`) instead of depending on `jsonschema`.]
  - **Three ad-hoc `--json` dicts, three shapes, none versioned:** `paa verify --json` {ok, **state**, bundle_id, chain_root, key_id, algorithm, created_at, evidence_count, observed_tests, asserted_tests, approvals, checks[], warnings[]} [VERIFIED src/paa/cli/attest.py:387-409]; `paa record run --json` {run_id, run_dir, state, exit_code, events, observe_bundle, attest_bundle, attest_error} [VERIFIED src/paa/cli/record.py:186-204]; `paa record verify --json` {run_dir, ok, phase, events, chain_root, histogram, problems} [VERIFIED src/paa/cli/record.py:308-321]. None carries a schema tag. (Nuance vs the stale baseline: W1 landed the `state` field in the verify dict — the forbidden green-badge failure is fixed — but the dict is still ad-hoc/unversioned, so the P1.3 gap stands.)
  - **`paa attest pr` render path (the only Markdown producer):** command `attest_pr` [VERIFIED src/paa/cli/attest.py:265-346] — verify first (integrity doors, no `--trust`), refuse exit 2 on hostile input (291-302) or any failed check (303-307), render `_pr_body`, **verify again** (313, the two-read tamper guard), write `--out` (334-343) or print with markup=False. `_pr_body` [VERIFIED src/paa/cli/attest.py:524-585] renders: Bundle (id/tool/created_at), Goal, Requested by (asserted) under policy, Chain root, Signed (algorithm/key), Tests observed/asserted/green counts, Approvals count, Evidence artifacts count, plus the fenced verify command — every untrusted value through `_md_scalar` (inert single-line code span, fence longer than any backtick run, 502-510). **No §6.3 state, no per-check table, no diff/commit identity, no capture tier** — a producer-side PR body, not the reviewer report P1.3 wants. It refuses (exit 2) rather than rendering a rejected bundle's report (303-307) — so there is still no Markdown *reviewer* report for POLICY_REJECTED/INVALID bundles (W0 out-of-plan discovery #2, still true).
  - **How the repo pins sibling contracts (the pattern `paa-report/1` must follow):**
    | Contract | Constant (source of truth) | Refusal on foreign tag | Golden test |
    |---|---|---|---|
    | `paa-record/1` | `RECORD_SCHEMA` [VERIFIED src/paa/recorder/record.py:109] | `read_summary` raises unless tag matches (242-258); closed event vocabulary (582-587) | tests/recorder/test_record.py:52 |
    | `paa-attest-bundle/1` | `ATTEST_SCHEMA` [VERIFIED src/paa/attest/format.py:40] | manifest door refuses a foreign tag [VERIFIED src/paa/attest/verify.py:556-563] | tests/attest/test_bundle.py:137 |
    | `paa-observe-bundle/1` | `BUNDLE_SCHEMA` [VERIFIED src/paa/observe/bundle.py:53] | loader refuses (bundle.py:449 area) | tests/observe/test_bundle.py:210,223 |
    | `paa-thread/1` | `THREAD_RECORD_SCHEMA` [VERIFIED src/paa/thread/record.py:61] | load refuses foreign tag (294 area) | tests/thread/test_record.py:71 (asserts the literal too) |
    | `paa-eval-report/1` | `REPORT_SCHEMA` [VERIFIED src/paa/evals/runner.py:102, "Additive changes only within /1"] | tasks loader refuses foreign tag [VERIFIED src/paa/evals/tasks.py:197-200] | tests/evals/test_matrix.py:125 |
  - **Where a `paa-report/1` module would live:** the plan's `src/paa/report/` (Q13 default, unoverridden). The closest in-repo analogue is `EvalReport` (dataclass + `to_json()` + schema constant + canonical-JSON golden) — a read-time artifact exactly like the run report. A *validated* schema (for CI) can ride `paa.validation.schema_validator` + `paa.core.json_schema` with **no new dependency**; the owning interface doc slot is `docs/interfaces/` beside `record-format.md` / `observe-bundle.md` (e.g. `report-format.md`).
- **Root cause chain:** C7.2 built verifier + producer PR body; the reviewer-facing formats were never a deliverable; W1 added the `state` vocabulary the report must now carry.
- **Classification:** DEEP (a versioned contract; per plan §A reversibility note, `paa-report/1` gets schema-version discipline and golden tests *before* any consumer lands — T-011 is that consumer).
- **WRITE-SET:** `src/paa/report/schema.py` (or model module), `src/paa/cli/attest.py` or `src/paa/report/` renderer (not both — pick one owner), `docs/interfaces/report-format.md` (new), `tests/report/` (round-trip + golden + version-pinning). **DEPENDS-ON:** T-008 (the 11 items ARE the report body), §6.3 states (landed), T-002R (exit-code table in the interface spec — the contract doc the report must not contradict [VERIFIED docs/interfaces/attested-bundle-spec.md:45-76 (manifest), 91-101 (sections), 136-157 (doors), 206-230 (Action template), 232-238 (programmatic API)]).
- **Acceptance criteria:** JSON carries `schema: "paa-report/1"`; a golden test pins the shape; the emitted JSON validates against the committed schema through `SchemaValidator`; all three formats carry the same bundle id/state; the Markdown is inert-escaped by construction.

### 1.4 T-010 (P1.4 review stage): no independent analyzer review stage over the final diff — verified

- **Existence verdict:** verified MISSING.
- **Evidence:**
  - **No `src/paa/review/` package.** [RAN `ls src/paa/` -> 30 entries, no `review`; `ls src/paa/review` -> No such file or directory.] `rg -l review src/paa` hits are prose only (coder loop comments, evals scoring, publish gates) — no review *stage* symbol, no `paa review` verb, no `paa-review/1` tag [RAN `rg "paa-review"` src/ -> 0 hits].
  - **The spec sentence maps onto these seams (all exist, none is wired into a review path):**
    1. **"the exact final diff"** — three producers of the same fact: `_git_facts(workspace, since)` — status/diff/head/commits-since, with the `rev-parse --end-of-options` hardening and the refuse-empty-diff-after-HEAD rule [VERIFIED src/paa/attest/bundle.py:353-407]; the observe bundle's `GitChanges` before/after [VERIFIED src/paa/observe/observer.py:443-446]; and the *signed* diff section inside a bundle (read back via `read_section` [VERIFIED src/paa/attest/verify.py:893-896]). A reviewer stage over the **bundle's diff section** is tamper-evident; over a fresh `_git_facts` it is live-but-unsigned. Spec P1.4 says "exact final diff" — the bundle's signed section is the exact one; a live recompute must be *compared* to it, not substituted for it.
    2. **"a second harness or deterministic analyzer"** — the two shapes map to two existing patterns: a *deterministic analyzer* = a pure function over diff text (nothing executes bundle content — the §4.2 rule the verifier already holds [VERIFIED src/paa/attest/verify.py:362-364]); a *second harness* = the `HarnessAdapter` registry pattern (id/mediation/command/child_env, duplicate-id refusal) [VERIFIED src/paa/evals/harnesses.py:60-121] — note T-006 must add `version_range`/`evidence_tier` before a review harness can honestly report item-5 facts.
    3. **"structured findings"** — a `paa-review/1` artifact following the `REPORT_SCHEMA` pattern (§1.3 table), or structured output through the router: `ModelRouter.complete_structured(request, schema)` validates the model's answer against a schema and escalates on schema failure [VERIFIED src/paa/models/router.py:489-509] — the natural door for a model-driven reviewer, with `permission_mode` fail-closed semantics [VERIFIED src/paa/models/router.py:458-466].
    4. **"evidence, not authorization to merge"** — findings must ride the record/ledger as additive evidence (the `paa-record/1` additive-key pattern [VERIFIED src/paa/recorder/record.py:596-603]) and must never clear an exit code or a §6.3 state: exits stay `EXIT_BY_STATE` [VERIFIED src/paa/cli/attest.py:52-59] and "A model cannot convert a failing test or denied action into a pass" falls out structurally if the review stage has no write path into `VerificationResult`/`RecordOutcome.state`.
    5. **Cost accounting** — `review_time_ms` is one of T-012's two null metrics [VERIFIED plan E T-012 row; src/paa/evals/scoring.py nulls per plan C:42], so the review stage should measure its own wall time at the seam (the `PairResult.measured` block pattern [VERIFIED src/paa/evals/runner.py:123-155]).
- **Classification:** DEEP (new module, new contract, a second model-call path — plan J flags the cost).
- **WRITE-SET:** `src/paa/review/` (new), `cli/main.py` (sole writer, review door), `src/paa/evals/scoring.py` (T-012 consumes `review_time_ms`), `tests/review/`. **DEPENDS-ON:** T-002R, T-006 (harness identity if the reviewer is a harness), T-008 (the summary should carry the findings row, item 10 adjacency).
- **Acceptance criteria:** given a bundle (or workspace diff), the stage returns `paa-review/1` findings; findings are inert-escaped evidence; reverting the stage changes no exit code (the "not authorization" reversal test).

### 1.5 T-011 (P1.1 GitHub Action): no action.yml; ci.yml 6 jobs + deploy.yml — verified

- **Existence verdict:** verified MISSING.
- **Evidence:**
  - **`.github/` contains only `workflows/{ci.yml, deploy.yml}`** [RAN `ls -la .github/ .github/workflows/` -> ci.yml (39,009 B), deploy.yml (10,006 B)]. **No `action.yml`/`action.yaml` anywhere** [RAN `rg --files -g 'action.yml' -g 'action.yaml' .` -> nothing].
  - **ci.yml has exactly the plan's 6 jobs:** `gate` (line 87), `status` (489), `coverage` (560), `audit` (612), `packaging` (663), `embed-image` (721). Triggers: `push`, `pull_request`, `workflow_dispatch` [VERIFIED .github/workflows/ci.yml:71-73]; top-level `permissions: contents: read` [VERIFIED :77-78]; **no `pull_request_target` anywhere** [RAN `rg pull_request_target .github/workflows/` -> none]. `gate` is a 3-shape matrix (minimal/dev/all) with pinned-by-digest postgres service and mypy exclusions documented in-file [VERIFIED ci.yml:87-140+].
  - **deploy.yml has 3 jobs** (`pages` 37, `release` 115, `images` 213; triggers push/workflow_dispatch/release) [VERIFIED] — the plan's "(pages/release/images)" matches.
  - **The only "Action" is the commented template** at [VERIFIED docs/interfaces/attested-bundle-spec.md:206-230]: `workflow_dispatch`-only, `pip install -e ".[attest]"` **unpinned**, `paa verify "${{ inputs.bundle }}" --trust "${{ secrets.ATTEST_SIGNER_PUBLIC_KEY_B64 }}"`, "Exit code is CI's verdict: 0 only when every door held." The CLI docstring repeats the deferral [VERIFIED src/paa/cli/attest.py:22-23, 272-274]. Measured against P1.1's seven bullets it is not the Action: no pin (contradicts "pinned PAA version or digest"), no reusable `action.yml` (nothing to `uses:`), no repo/commit binding, no PR comment, no trust configuration beyond one secret, no fork-PR surface.
  - **What a composite action consuming `paa-report/1` needs (gap analysis):**
    1. **Inputs:** bundle path (artifact download), signer trust material (secret or repo variable — note the existing template's `ATTEST_SIGNER_PUBLIC_KEY_B64` naming), **pinned PAA version or digest** (P1.1 sentence 1; `pip install "paa[attest]==<ver>"` with hash-pinned wheel from the `packaging` job's output, or a digest-pinned image from the `images` job — both jobs already exist in ci.yml/deploy.yml to pin against), optional expected head sha.
    2. **Explicit repository trust configuration:** **no repo-level trust config exists** — `config.py` has no trust/signer keys [RAN `rg -i "trust|signer" src/paa/config.py` -> 0 hits]; trust is a per-invocation `--trust` key pin [VERIFIED src/paa/cli/attest.py:351-355]. The Action's trust config must therefore be action inputs (allowed signer key ids / trust roots) or wait for P1.2's `.paa/policy.*` (T-013, deferred) — the W0 baseline's "P1.1 blocked on P1.2 for the required-evidence half" finding still holds.
    3. **Repository and commit binding:** the verifier already cross-checks embedded observe bundles' head/workspace/count against the attested diff (`_consistency_check` [VERIFIED src/paa/attest/verify.py:347-448]) and can check a checkout against the attested manifest (`_workspace_check` [VERIFIED src/paa/attest/verify.py:899-967]). What does **not** exist is binding the *CI event's* commit (`github.event.pull_request.head.sha`) to the bundle's `diff.git.head` — either a new `paa verify --expect-head <sha>` door or the Action reads the paa-report JSON and compares (verifier-side is the tamper-resistant choice).
    4. **PR comment/check summary:** consume the paa-report/1 Markdown (T-009's producer) — the Action only needs to paste it into a check/PR comment via `GITHUB_OUTPUT`/github-script; the verifier must never grow a network surface ("It posts nothing" [VERIFIED docs/interfaces/attested-bundle-spec.md:201-204]).
    5. **Fail closed:** exit codes already exist and are stable — `EXIT_BY_STATE = {VERIFIED:0, VERIFIED_WITH_WARNINGS:3, POLICY_REJECTED:4, INVALID:1, INCOMPLETE:5, UNKNOWN_OUTCOME:6}` [VERIFIED src/paa/cli/attest.py:52-59]; `VERIFIED_WITH_WARNINGS` is deliberately non-zero so a T1-only bundle cannot read green to CI [VERIFIED attest.py:45-51]. Fail-closed = the Action must treat any non-zero (and any missing/foreign report) as failure. T-002R (W1R, INV-capture's report) pins exits 4/5/6 before T-011 trusts them. **Door choice matters:** W0R-INV-capture found the `paa record verify` door has NO §6.3 exit contract (exits 0/1/2 only, record.py:267-341 — their COMMS 2026-12-13T14:28:20Z) — the Action must consume the `paa verify` door (this exit table), never `paa record verify`.
    6. **Fork-PR safety / hostile artifacts:** `pull_request` (never `pull_request_target`), `permissions: contents: read`, and the verifier's existing hostile-input posture: bounded blob reads `MAX_BLOB_BYTES` 64 MiB + `MAX_MANIFEST_DEPTH` 64 [VERIFIED src/paa/attest/verify.py:118-124], never executes bundle content [VERIFIED verify.py:362-364], hostile-input exit 1 [VERIFIED attest.py:366-385].
    7. **No automatic merge/deploy:** structural — a composite action cannot merge; no merge step in the plan.
- **Classification:** DEEP (CI trust surface; plan risk "med-high (CI trust)").
- **WRITE-SET:** `.github/actions/paa-verify/action.yml` (plan's path), a thin `pull_request` workflow, `docs/interfaces/attested-bundle-spec.md` (replace the 206-230 template), tests (workflow-shape lint + entrypoint unit tests; malicious-artifact classes come from tests/attest via T-002R). **DEPENDS-ON:** T-009 (report schema), T-002R (exit pins + spec exit table), P1.2/T-013 for required-evidence policy (or action-input fallback).

---

## 2. Duplicates / shared root causes across items

- **One data layer, three renderers, one contract.** T-008 (11 items), T-009 (formats), T-010 (findings row) all want the same thing the W0 baseline concluded and this re-verification still supports: a single `src/paa/report/` layer whose model is built from `RecordOutcome` + (optionally) `VerificationResult` + bundle sections, rendered to text/JSON/Markdown. The §6.3 state vocabulary and `EXIT_BY_STATE` (landed in W1) are the inputs that were missing when W0 wrote that conclusion.
- **The harness-identity hole spans domains:** §6.2 item 5 and §6.1 step 3 both need `HarnessAdapter.version_range`/`evidence_tier` (T-006, INV-evals/capture boundary) — T-008 cannot complete items 5/6 without it; plan E already orders T-006 before T-008.
- **The trust hole spans domains:** T-011's "repository trust configuration" and "required policy/evidence conditions" have no home until T-013/P1.2 (INV-policy). The Action can land fail-closed without them (verify + pin + bind + report) but must not pretend to enforce a policy file that doesn't exist.
- **cli/main.py single-writer discipline:** T-008 (W3) and T-010 (W4) each own one wave of main.py edits; every main.py edit shifts the 191 citations in §A and changes `scripts/status.py`'s source-line count (README block must be regenerated with `scripts/status.py --write` — machine-enforced by the CI `status` job [VERIFIED scripts/status.py:1-60; AGENTS.md:454-466 gate section]).

## 3. Out-of-plan discoveries (not auto-added to scope)

1. **The scoped baseline is red under this interpreter, for an environment reason.** [RAN `/home/z/.venv/bin/python -m pytest tests/cli tests/attest -q -p no:cacheprovider` -> 334 collected, **333 passed, 1 failed**, exit 1.] The failure is `tests/cli/test_pipeline_new_cli.py::TestTheExitContract::test_usage_is_exit_2`: it asserts `"Missing argument" in missing_name.stderr` after `CliRunner().invoke(...)`, but with **click 8.1.8** the default `mix_stderr=True` leaves `Result.stderr_bytes = None`, so `Result.stderr` raises `ValueError("stderr not separately captured")` (click/testing.py:150 — seen in the traceback). click's 8.2 line removed `mix_stderr` and captures stderr separately, so this test passes on newer click; click is unpinned (no pin in pyproject.toml, no uv.lock) [ASSUMED for the exact version threshold; the 8.1.8 failure mechanism itself is VERIFIED by the traceback]. The background full-suite baseline uses the same `/home/z/.venv/bin/python`, so it will likely report this same failure — the orchestrator should reconcile (fix the test to `CliRunner(mix_stderr=False)` — compatible across 8.1/8.2 — or pin click) before W3/W4 quote the baseline. Not my write-set.
2. **The docs-citation mass is mostly the audit campaign's.** 116 of the 191 hotspot citations live in `docs/Audit/*` (agent-17-cli-api-acp alone has 30). Those files are *inside* the citation lock's scope (only `docs/agent-ops/` and `docs/plans/` are excluded [VERIFIED tests/conventions/test_docs_references.py:186-188]). The W1R→W4 remap must therefore cover docs/Audit too, not just the "core" docs. Full inventory in §A.
3. **`PINNED_ANCHORS` has zero entries into the five hotspot files** [VERIFIED tests/conventions/test_docs_references.py:131-174 — all pins target runtime.py / orchestrator.py / ledger / reasoning / policy / marketplace]. So T-008/T-010 cannot break a pinned anchor, but the repo's own convention (SKILL.md "Add an entry when a citation must not drift silently") suggests new load-bearing citations for the report seam (e.g. the tails' line ranges) should be *added* as pins when they land.

## 4. Assumptions and unknowns

- [ASSUMED] The click-version threshold (8.2 removes `mix_stderr`) — verified only that 8.1.8 fails and that no pin exists; the background baseline run on the same interpreter is the decisive datapoint.
- [ASSUMED] §6.2 item 4's "profile/version" will be the T-005 profile vocabulary; until T-005 lands, the report can only render `policy_label` + `policy_digest` (both already recorded).
- [UNKNOWN] Whether T-008's renderer should read the bundle (signed bytes) or the live `RecordOutcome` first — §B.1 Option C resolves this as "model over whatever exists", but the implementer should decide with the W1R exit-code pins in hand.
- [UNKNOWN] The exact `paa-report/1` field list — I deliberately do not propose one; T-008's golden order test and T-009's schema should be designed together, and the versioned contract must not contradict `attested-bundle-spec.md` (manifest/sections/doors as cited in §1.3).
- I did not run the full suite; the background run owns the pass/fail baseline beyond my scoped 334-test window.

## 5. Recommended task breakdown and ordering

1. **T-002R first (W1R, other agent)** — pins exits 4/5/6 and the consistency-failure path; T-008's item 1, T-011's fail-closed door and the spec's exit table all consume it.
2. **T-008 (SURFACE)** — `src/paa/report/` model+text renderer; wire the three tails; capture-tier row (doctor + record tail + thread show); §6.1 step 3 rides T-006's adapter identity. Golden 11-order test is the reversal guard. cli/main.py single-writer for W3.
3. **T-009 (DEEP)** — `paa-report/1` schema module + JSON/Markdown renderers + golden round-trip + `SchemaValidator`-based validation test + `docs/interfaces/report-format.md`; land **before** T-011 (contract before consumer).
4. **T-010 (DEEP)** — `src/paa/review/` over the signed diff section (or fresh `_git_facts` compared to it); deterministic analyzer first, second-harness adapter second; `paa-review/1`; findings never touch exit codes.
5. **T-011 (DEEP, last)** — composite action + thin `pull_request` workflow; pinned install; `--expect-head` (or report-side binding); consume paa-report/1 Markdown; fail-closed on any non-zero/foreign report; malicious-artifact tests reuse T-002R's classes.
6. **Environment reconciliation (ORCH)** — the click 8.1.8 failure (§3.1) needs a decision before any wave quotes a green baseline.

Ordering rationale: same as the W0 baseline's conclusion (state → summary → report → Action) with W1's landing having already delivered the state layer; the only new constraint this re-verification adds is the citation-mass remap cost (§A) and the environment finding (§3.1).

---

## A. Citation surface — every `path:line` citation into the five hotspot files (the T-008/T-010 remap map)

[RAN `/tmp/w0r-inv-cli/citations.py` via paa.docsgraph (the lock's own machinery) -> 191 citations across 33 documents.] Counts per document; the lock scope is all of `docs/` + README.md + AGENTS.md minus `docs/agent-ops/` + `docs/plans/` [VERIFIED tests/conventions/test_docs_references.py:27-49, 186-188].

| Document (lock scope) | Citations into hotspots |
|---|---|
| docs/Audit/agent-17-cli-api-acp.md | 30 |
| docs/Audit/FINDINGS_REGISTER.md | 18 |
| docs/Audit/agent-23-docs-hygiene.md | 12 |
| docs/backend/overview.md | 12 |
| docs/modules/cli.md | 16 |
| docs/Audit/agent-25-validation-integrity.md | 8 |
| docs/Audit/agent-19-observability.md | 7 |
| docs/Audit/agent-24-vision-roadmap.md | 7 |
| docs/Audit/agent-13-models.md | 5 |
| docs/Audit/agent-26-adversarial.md | 6 |
| docs/architecture/repository-map.md | 9 |
| docs/Audit/agent-01-architecture.md | 2 |
| docs/Audit/agent-02-task-lifecycle.md | 2 |
| docs/Audit/agent-07-memory.md | 3 |
| docs/Audit/agent-10-vector.md | 2 |
| docs/Audit/agent-19-summary.md | 2 |
| docs/Audit/agent-20-performance.md | 4 |
| docs/Audit/agent-27-challenger.md | 1 |
| docs/Audit/agent-03-ledger-events.md | 1 |
| docs/Audit/agent-04-replay-recovery.md | 1 |
| docs/Audit/agent-05-mandates-policy.md | 1 |
| docs/Audit/agent-06-sandbox-security.md | 1 |
| docs/Audit/agent-08-context-tokens.md | 1 |
| docs/Audit/agent-09-relational.md | 1 |
| docs/Audit/agent-22-ci-deps.md | 1 |
| docs/README.md | 8 |
| docs/adr/0036-allocator-and-attention-loop.md | 1 |
| docs/architecture/component-interactions.md | 1 |
| docs/backend/request-lifecycle.md | 2 |
| docs/flows/workflow-01-submit-and-run.md | 1 |
| docs/flows/workflow-02-human-gate.md | 1 |
| docs/flows/workflow-03-crash-recovery.md | 1 |
| docs/interfaces/integrations-and-communication.md | 1 |
| docs/interfaces/mcp-server.md | 1 |
| docs/memory-polish/plans/Plan1.md | 1 |
| docs/modules/authoring.md | 1 |
| docs/modules/daemon.md | 1 |
| docs/modules/effects.md | 2 |
| docs/modules/improve.md | 2 (attest/verify.py:508 + cli/main.py:1028) |
| docs/modules/ledger.md | 1 |
| docs/modules/pipelines.md | 6 |
| docs/operations/configuration-and-environment.md | 3 (init_wizard.py:134, cli/main.py:311, init_wizard.py:424) |
| docs/operations/deployment-and-runtime.md | 3 |
| docs/reviews/documentation-audit.md | 1 |
| **Total** | **191** (116 in docs/Audit/*, 75 elsewhere) |

Remap discipline (from SKILL.md, binding on the implementer): mechanical old+delta pass is only a first pass; re-anchor against the merged tree; fix pre-rotted citations from content; prefer appending registrations at the end of a section. Note `docs/modules/cli.md` is the owning module doc and `docs/README.md`/`docs/architecture/repository-map.md`/`docs/backend/*` are the reader-facing docs most likely to be re-cited by T-008's new surfaces. PINNED_ANCHORS: no entries into any of the five hotspot files [VERIFIED tests/conventions/test_docs_references.py:131-174], so no pin re-reads are forced — but new load-bearing citations should be added as pins (SKILL.md rule).

## B. Design options for the report module seam (T-008/T-009)

### B.1 Where the renderer lives and what it reads

- **Option A — bundle-view renderer (`render_run_summary(bundle_dir, result)`):** everything from the signed artifact + `VerificationResult` (the W0 baseline's option A, modernized). Pros: single source of truth = signed bytes; items 2/7/8/9/11 come straight from sections; works offline/on-another-machine (§6.1 step 7). Cons: a run whose attest step failed has **no bundle** — §6.2 must still render honestly (`attest_error` is a first-class outcome, record.py:219-220), so a second degraded path is needed; heavier I/O on every tail; `thread show` (multi-segment) doesn't map to one bundle.
- **Option B — outcome-view renderer (`render_run_summary(outcome)`):** everything from `RecordOutcome` (+ thread record). Pros: zero new I/O; covers the attest-failed path; thread segments map naturally. Cons: items 2/7/8/9/11 lose the signed-section detail (e.g. exact per-command exit statuses live in the bundle sections, not in `RecordOutcome`); the same run rendered from the bundle later could disagree with the tail.
- **Option C (recommended) — layered model over "whatever exists":** `src/paa/report/` = `model.py` (builds a `RunReport` from `RecordOutcome` + optional `VerificationResult` + optional bundle sections; every item is a *named fact or a named absence*), `render.py` (text/Markdown/JSON from the model), `schema.py` (the `paa-report/1` constant + pydantic model + `to_json`). The tails construct the model from what the verb holds (record: outcome+bundle-if-built; thread: record+segments; observe: outcome) and delegate rendering. Pros: one ordered renderer, all three formats (T-009) from one model, the attest-failed path is a modeled state not an exception, thread show reuses partials it already has (items 2/3/4/5). Cons: two data sources means the model must state *which* source each item came from (signed vs live) — a labelling rule the golden test should pin. **Why:** it is the only option that renders §6.2 honestly for every terminal state (clean, crashed, attest-refused) without pretending the bundle always exists, and it makes T-009's versioned contract a property of the model rather than of a render path.

### B.2 How `paa-report/1` pins itself

- **Option 1 — hand-written JSON Schema file** in `docs/interfaces/` (the W0 baseline's option A). Pros: a consumer-validatable artifact. Cons: **no precedent in this repo** (zero `*.schema.json`), a second shape to keep in step with the model, and the repo's own determinism rule (ADR-0028) means CI validation would go through `SchemaValidator` anyway.
- **Option 2 (recommended) — pydantic model + constant + golden tests, validated by the repo's own validator:** `REPORT_SCHEMA = "paa-report/1"` in `src/paa/report/schema.py`; `RunReport` pydantic model; `to_json()` carries the tag; a golden test pins a serialized fixture; a second test runs the emitted JSON through `paa.validation.schema_validator` against `RunReport.model_json_schema()` (no new dependency, ADR-0020-consistent); the schema *document* (human-facing) lands in `docs/interfaces/report-format.md` beside `record-format.md`. Pros: one source of truth; drift structurally impossible; follows the four sibling contracts' pattern exactly (§1.3 table). Cons: the schema file is generated at test time, not committed — if an external CI consumer wants a literal schema file, the packaging job can emit one (later decision).

### B.3 The capture-tier row (item 6 / §6.1 step 5)

Render **two named facts, never one badge** (the §6.3 prohibition and the doctor's mandate-count rule both forbid folding): `observed: T1 (observe bundle present)` and `mediated: T2 (n proxy events in flight record)` / `mediated: none (unmediated run)`. Derivation: observe bundle tier field [VERIFIED observe/bundle.py:376] + `RecordOutcome.counts` policy-event keys [VERIFIED recorder/core.py:176] + the doctor's existing proxy presence probe for the host-level row [VERIFIED main.py:610-619].

## C. Long-run answers (per standing orders §8), summarized

- **Source:** every renderer is a pure function of recorded/signed bytes; no network, no DB.
- **Load:** one render per run/segment; N bundles = N independent verifications (Action matrix).
- **Hostile input:** all untrusted fields through `_console_text`/`_plain_text`/`_md_scalar` (existing discipline); the review stage never executes diff content; the Action treats the bundle as hostile bytes the verifier already bounds (64 MiB / depth 64).
- **Operability:** the 11 items are labelled and ordered; missing data renders as a named absence; rollback = revert commit per task; status block regen per wave.
- **Reversal:** T-008's golden 11-order test; T-009's schema round-trip test; T-010's "findings never change an exit" test; T-011's "T1-only bundle + non-zero exit ⇒ fail closed" test.
