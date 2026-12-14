<!-- ORCH-DIGEST:START -->
agent: W3-REV-01 | scope: wave-3 diff 84bbb2c..HEAD — T-008 (report module + 11-item renderer + tails + doctor row + wizard step 6) + T-009 (paa-report/1 + escape lift + verify/pr doors) | verdict: APPROVE-WITH-CHANGES (code is sound and honestly tested; the MAJORs are docs drift + one design move silently dropped — none structural)
findings: MAJOR 2 | MINOR 2 | NIT 2
claims_audit: 3 claims checked (W3-IMPL-02 UNIT LOG) / 3 true / 0 false; W3-IMPL-01 report carries ZERO landed-work claims (stale PARTIAL — unauditable, R-W3-004)
band_aids_found: none (two rewritten pr-body goldens and the wizard order-test update are documented, property-preserving adaptations — verified line-by-line)
top_3_risks: (1) docs/modules/cli.md citation remap is mechanical-delta only — 4 sampled citations rotted, incl. the brief's named pre-rotted record.py:264 the wave was ordered to re-anchor; conventions gate cannot catch it; (2) design/COMMS move "paa verify human door gains 11-item block" (D1.4.3 move 3) not landed and not recorded as a deviation — W4 will follow the design and find nothing; (3) docs/interfaces/report-format.md (T-009 write-set deliverable) missing — the contract has code but no interface doc beside its siblings.
confidence: high (blind pass over the full diff; every claim probed at source; scoped re-run green; full gate GREEN — PYTEST/RUFF/MYPY/STATUS all exit 0)
<!-- ORCH-DIGEST:END -->

# Code review — W3-REV-01

**Run:** 20261204-evidence-runtime · wave 3 · branch `evrt/w3-report-layer` (verified current; NOT switched). HEAD `eb125a4`.
**Scope reviewed:** `git diff 84bbb2c..HEAD -- src/paa tests/` (+ docs remap set) — 18 files, +2991/−152.
**Blind-pass discipline:** findings R-W3-001..006 formed from the diff + source probes BEFORE opening the impl reports; design record W3-DEEP-01 was the binding spec; reports opened only for §3 (claims audit).
**Headline evidence:** [RAN] scoped suites `tests/report tests/cli tests/attest tests/recorder/test_cli.py tests/thread/test_cli.py` → **442 passed, 0 failed** (after GATE_W3_DONE; never the full suite) · full gate GREEN: PYTEST_EXIT=0, RUFF_EXIT=0 (262 files), MYPY_EXIT=0, STATUS_EXIT=0 · citation re-resolution ×5 · wizard key-set probe · escape-discipline grep of every attest/record/thread print site.

## 1. Blind-pass findings

### R-W3-001 [MAJOR] The cli.md citation remap failed its "content re-anchor" claim — sampled 4, all rotted
- The brief/design ordered: mechanical first pass **then content re-anchor**, and specifically re-anchor the known pre-rotted `docs/modules/cli.md` `cli/record.py:264`. Landed diff remaps only by the wave's line deltas; `record.py:264` is **unchanged** while `record_verify` now sits at `record.py:321→323` [RAN grep].
- `cli/main.py:854` (memory_app): base 84bbb2c already had memory_app at **934** (citation 823 was pre-rotted); wave remap applied +31 → lands on unrelated prose; truth **965** [RAN `sed -n 854p; git show 84bbb2c | grep -n`].
- `cli/main.py:675` (invalid correlation id): line is a `"""`; truth 823 [RAN]. `cli/main.py:1391` (init door registration): line is pipeline help text; truth ~1524 (`def init` 1527) [RAN].
- Why the gate can't catch it: conventions tests enforce in-file + non-blank only; cli.md citations are not load-bearing pins [VERIFIED test_docs_references.py:205-276]. Design D-risk §243 prescribed a docsgraph audit per file edit — not done.

### R-W3-002 [MAJOR] T-009 move 3 — "paa verify human door gains the 11-item block" — not landed, not recorded as a deviation
- Binding design D1.4.3 move 3 + COMMS CONTRACT 2026-12-14T02:28:10Z (T-009 line) declare the verify human door gains the block after the check rows. Landed `attest.py` verify human path (checks, state headline, tests/approvals, warnings) has **no** `render_text`/report call [VERIFIED attest.py:436-472].
- W3-IMPL-02's report records no deviation (§12 empty, digest fields "pending"). The JSON door carries the report; the human reviewer surface doesn't. Needs: land it in W4 or amend the design + COMMS with a named deferral.

### R-W3-003 [MINOR] `docs/interfaces/report-format.md` missing from the T-009 write-set
- Design §284 lists it ("new — beside record-format.md/observe-bundle.md"); `docs/interfaces/` has neither [RAN ls]. The schema docstring is good but the interface contract has no home; W4's T-011 consumer will cite code, not a doc.

### R-W3-004 [MINOR] Wave-3 impl report hygiene: W3-IMPL-01 is stale PARTIAL, W3-IMPL-02 digest contradicts its own unit log
- W3-IMPL-01-T-008.md: ORCH-DIGEST `status: PARTIAL`, `code_commits: none yet`, all §5–§17 "(appended…)" — yet 5 code commits landed (`05db241…586dc4f`). Zero claims to audit for T-008.
- W3-IMPL-02-T-009.md: UNIT LOG complete and true, but digest still `status: PARTIAL`/`code_commits: pending`/`tests: pending`.

### R-W3-005 [NIT] attest build success path still prints manifest-derived strings raw, markup enabled
- `attest.py:245-256`: `result.bundle_id`, `result.key_id`, `result.bundle_dir`, `result.chain_root` interpolate into `console.print` with markup **on** and no `_console_text` — pre-existing at base, untouched by the T-009 prep whose claim was honestly narrower ("warning paths, pr body, verify output"). escape.py's docstring says "every surface"; build's success surface is the residual hole.

### R-W3-006 [NIT] Small docstring/export staleness in the new module
- `paa/report/__init__.py` says JSON/Markdown "land in T-009" (future tense) and exports neither `render_markdown`/`report_payload` nor the schema constants (doors import submodules directly — fine, but the package face is half-open). Record tail prints the block with `markup=False` but without `highlight=False` (attest doors set both; cosmetic inconsistency only — controls already flattened by `_console_text`).

## 2. Priority-order verification (all five checked at source)

1. **11-item renderer — PASS.** `REPORT_ITEMS` matches NEW_PRODUCT_SPEC.md:359-374 **verbatim** (incl. trailing full stops) [model.py:54-67]; the golden hard-codes the spec order *independently* of the constant and asserts both agree [test_render.py:36-51, 148-169]. Absence handling is honest: named absences everywhere (unmandated wrap run item 3, unregistered harness item 5, `observed unknown (…)`/`mediated none` in item 6, roll-up item 10, `missing (none)` sentinel); no value is ever guessed; hostile observe bundle → named absence, not a traceback [test_render.py:231-247]. Secrets: record builder renders `harness_argv[0]` only; bundle build-time `_refuse_secrets` covers command rows/diffs/mandate [bundle.py:387,798], so item 8's full argv from a signed bundle is source-guarded.
2. **Wizard step 6 — PASS.** `WizardStep(label="harness and repository", entries=(), probes_harness=True)` — empty entries means `_apply_entry` never runs for it [init_wizard.py:359, 643-646]; the probe prints registry-declared facts + two bounded git rev-parse calls (absolute `shutil.which` binary, timeout=10, named failures, `rich.markup.escape`) and writes no key. Pinned by `test_the_harness_step_writes_nothing` (exact six-key `env_file_values` equality + `_WIZARD_KEYS` set equality) and the missing-git named-failure test; the five original pins survive untouched.
3. **paa-report/1 — PASS.** Tag + `REPORT_VERSION` constants; `read_report` refuses absent/foreign tags with the read_summary sentence; `validate_report` refuses by name (non-object, foreign tag, wrong version, missing fields, oversized/undersized items, wrong item shape/provenance/dupes) then double-walks the committed schema; strict loader refuses unknown fields (extra="forbid") while the wire schema is deliberately additive. No `$ref`/`model_json_schema()`: pinned by `SchemaValidator(strict_keywords=True).unsupported_keywords(...) == set()` + `"$ref" not in json.dumps(...)` [test_schema.py:174-184]. **Old-keys compat guard:** `test_paa_verify_json_is_paa_report_1_and_supersets_the_old_keys` asserts every old key, old-first ordering, shape, and full payload `validate_report` round-trip; failed bundles add zero report keys and keep the exit contract [test_cli.py pass].
4. **Escape discipline — PASS with R-W3-005 residual.** Helpers lifted verbatim into `paa/report/escape.py` (diff-identical to the removed attest bodies), equivalence pinned by `test_the_flattener_matches_the_attest_escape_discipline`. Every door: record tail + thread show print `render_text(...)` with `markup=False` (values flattened in the renderer); verify human/JSON, pr body (`_md_scalar` everywhere, check rows included), attest warnings — escaped. Grep found no bundle-derived string bypassing it on the wave-3 surfaces except R-W3-005 (pre-existing).
5. **Band-aid hunt — CLEAN.** The rewritten pr-body hostile-markdown tests and the backtick-fence test are stricter than the originals (heading-start assertions, fence parity, span-closed invariants) and document the T-009 golden update; the JSON-door run contract is re-pinned with exact key-set equality; no skipped/weakened assertions in the diff.

## 3. Claims audit (3 claims, W3-IMPL-02 UNIT LOG)

| Claim | Verdict |
|---|---|
| Unit A: hand-written `paa-report/1` schema (validator subset, no `$ref`), hostile-input gate, JSON/Markdown projections (`0e98411`) | TRUE [schema.py:91-128, 140-237; render.py:48-120; strict-scan test] |
| Unit B: verify --json additive superset (tag+items, old keys pinned), pr body via report Markdown, refusal doors unchanged (`66b4339`) | TRUE as stated — but the same contract line's "verify human door gains 11-item block" did not land (R-W3-002) |
| Scoped at close: tests/report+attest+cli exit 0; ruff 0; mypy 262/0; status block regenerated + green | TRUE [RAN 442 passed incl. those dirs; gate RUFF/MYPY/STATUS_EXIT=0; README status block diff] |

## 4. Verdict

**APPROVE-WITH-CHANGES.** The report layer itself (renderer, model, schema, doors, wizard step, doctor row) is spec-faithful, honest about absent data, and well pinned — merge-worthy. Before wave 4: (a) re-anchor the cli.md citations from content and add cli pins to PINNED_ANCHORS (R-W3-001); (b) land or formally defer the verify human block (R-W3-002); (c) write report-format.md (R-W3-003); (d) append the impl-report unit logs/digests (R-W3-004). R-W3-005/006 are DO-LATER.
