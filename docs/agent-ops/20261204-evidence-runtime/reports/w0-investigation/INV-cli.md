<!-- ORCH-DIGEST:START -->
agent: W0-INV-cli | domain: CLI surfaces, reviewer report formats, GitHub Action, run summary states | status: PARTIAL
items: 0 verified EXISTS / 0 ALREADY-FIXED / 0 NOT-REPRODUCIBLE / 2 PARTIAL / 0 MISCLASSIFIED (plus 3 MISSING: P1.1, §6.2, §6.3)
proposed_tasks: 4 (SURFACE 2, DEEP 2)
top_risks: No GitHub Action exists (P1.1 MISSING — only a doc template); no stable JSON schema and only a producer-side Markdown body (P1.3 PARTIAL); no 11-item run-summary renderer (§6.2 MISSING) and no 6-state report vocabulary (§6.3 MISSING); the forbidden "green badge hides T1-only" failure is PRESENT today (paa verify prints green "verified" while T1-only/asserted-only is only a yellow warning line)
cross_domain_conflicts: INV-capture (verify exit-code vocabulary is P0.3/INV-capture's; §6.3 state mapping consumes it), INV-policy (doctor/init probe ownership; §6.1 step 5 reuses doctor facts)
out_of_plan_discoveries: 2
confidence: med (evidence gathered from source; no runtime executed per read-only mandate)
last_comms_line_read: 2026-12-04T17:06:07Z
<!-- ORCH-DIGEST:END -->

# Investigation report — W0-INV-cli — P1.1 / P1.3 / §6

## 0. Scope and method

Read-only investigation. No pytest, no containers, no DB, no network. Files
examined: `src/paa/cli/{main,attest,record,observe,init_wizard}.py`,
`src/paa/attest/{verify,format,bundle}.py`, `src/paa/recorder/{record,core}.py`,
`src/paa/observe/{observer,bundle,pipeline}.py`,
`docs/interfaces/attested-bundle-spec.md`, `docs/modules/cli.md`,
`.github/workflows/ci.yml`, `ARCHITECTURE.md`, `NEW_PRODUCT_SPEC.md`,
`tests/attest/test_cli.py`. Commands: `grep`/`git log`/`git show`/`read` only.

What I did **not** verify: I did not run `paa verify`, `paa record`, `paa attest`
or any test (read-only mandate; no runtime). Every behavioural claim below is
`[VERIFIED path:line]` from source reading, not `[RAN …]`. Exit-code claims are
read from the `typer.Exit(...)` calls, not observed. I did not audit the verifier
internals (INV-capture's domain) beyond the CLI-facing surface, nor the doctor's
probe internals (INV-policy's domain) beyond how `paa init` reuses them.

Method note on the docs-reference lock: my report lives under
`docs/agent-ops/`, which the lock **excludes** by its own scope rule
(`tests/conventions/test_docs_references.py` — `docs/agent-ops/` is the run
trail, "a reference was true when it was written and is allowed to have rotted
since"). I still cite `path:line` carefully so a later fix wave can re-anchor.

---

## 1. Per plan item

### P1.1 — GitHub Action that verifies an untrusted bundle, fails closed, never merges

- **Existence verdict:** MISSING
- **Evidence:**
  - No action code exists anywhere in the tree. `[VERIFIED]` `grep -rn
    "action\.yml|action\.yaml" ` over the whole repo returns exactly one hit,
    and it is a *gap row*, not an action: `ARCHITECTURE.md:539` — `| GitHub
    Action | standalone verifier CLI and JSON output | new action.yml/action
    code, docs, verifier CLI | CI token scope, fork PR trust and artifact path
    traversal |`. `glob action/**` and `glob .github/actions/**` return
    nothing.
  - The only CI workflow is `.github/workflows/ci.yml`, whose jobs are `ci`
    (gate matrix), `status (--check)`, and `embed image separation`
    `[VERIFIED .github/workflows/ci.yml:60,482,541]`. There is no
    `verify-attestation` job and no `pull_request`-triggered bundle-verification
    workflow. `grep "verify|attest|bundle"` over `ci.yml` finds only the
    `paa[attest]` *extra* install comments (`:14,15,108,109`), never a verify
    step.
  - `git log --all -- 'action.yml' 'action.yaml' '.github/actions/**'` returns
    empty — no action was ever committed, on any branch.
  - The **only** artefact resembling an Action is a documentation *snippet*:
    `docs/interfaces/attested-bundle-spec.md:206-230`, a `name:
    verify-attestation` `on: workflow_dispatch` job that `pip install -e
    ".[attest]"` then `paa verify "${{ inputs.bundle }}" --trust "${{
    secrets.ATTEST_SIGNER_PUBLIC_KEY_B64 }}"`. `[VERIFIED
    docs/interfaces/attested-bundle-spec.md:208-230]`. The CLI docstrings repeat
    that the real Action is deferred to that interface doc:
    `src/paa/cli/attest.py:22-23` ("the interface doc carries the Action that
    verifies for real") and `:230-232` ("the Action template in the interface
    doc runs the verification for real").
  - The snippet is **not** the spec's Action. Measured against P1.1's six
    requirements: it is `workflow_dispatch` only (not `pull_request`), so it
    never "downloads the bundle as an untrusted artifact" from a PR
    (spec §4.3 step 3); it is not a *reusable* action (no `action.yml` with
    `runs.using`, so a repo cannot `uses:` it); it does not check the required
    evidence policy (signature/key, allowed signer, repo/workspace identity,
    capture tier, required tests, final HEAD, policy profile — spec §4.3 step 5);
    it does not post a PR summary (spec §4.3 step 6); it fails closed only via
    the process exit code, with no branch-protection/never-merge statement and
    no fork-PR safety (P1.1 "Test malicious artifacts and fork PRs").
- **Root cause chain:** symptom (no Action) → mechanism (the verifier CLI and
  JSON output it would wrap *do* exist — `paa verify` `[VERIFIED
  src/paa/cli/attest.py:283-372]`, `verify_bundle` `[VERIFIED
  src/paa/attest/verify.py:296-639]`) → origin (the Action was scoped as "the
  first integration" in the spec but the product waves built the *engine*
  (C7.2) and only documented the wrapper; `ARCHITECTURE.md:539` records it as
  an open row). No earlier fix attempted it; nothing regressed.
- **Blast radius:** the Action is a *new* artefact, so the blast radius is the
  seams it would consume, all of which already exist and are stable:
  `verify_bundle` (72 grep hits across `src`/`tests`, incl. `evals/runner.py`,
  `evals/scoring.py`, `cli/attest.py`, `improve/`), `VerificationResult` (25
  hits), the `--trust` key-pin path `[VERIFIED src/paa/attest/verify.py:566-591]`,
  and the `--workspace` equivalence check `[VERIFIED
  src/paa/attest/verify.py:653-712]`. A new `action.yml` + a thin
  `verify-attestation` workflow + a required-evidence checker are additive; no
  existing contract changes. The one contract that must be *added* (not
  changed) is the required-evidence policy input (P1.2's `.paa/policy.yaml` is
  the natural home but is itself MISSING — INV-policy's row).
- **Fix options:**
  - **Option A — thin composite `action.yml` + `pull_request` workflow that
    shells out to `paa verify` and a new `paa verify --policy <file>` required-
    evidence gate.** Pros: reuses the whole verifier and CLI verbatim; the
    Action is a 40-line composite; fork-PR safety is a workflow `permissions:`
    + `pull_request` (not `pull_request_target`) choice; fail-closed is the
    existing exit code plus a policy-gate exit. Cons: needs the required-
    evidence policy surface (depends on P1.2 / INV-policy) and a pinned PAA
    version/digest input. Effort: M.
  - **Option B — a small Python entrypoint `paa ci verify` that reads the
    untrusted bundle path + trust config, runs `verify_bundle`, applies the
    required-evidence checks, prints the Markdown/JSON report, and returns a
    documented exit code; the Action is a one-line `run: paa ci verify …`.**
    Pros: the policy logic is testable in-process (no shell), the Action stays
    trivial, and the same entrypoint serves a local `paa ci verify` for the
    operator. Cons: adds a CLI door (hotspot `cli/main.py`, single-writer).
    Effort: M.
  - **Option C — author the Action as a Docker/`runs.using: docker` action
    bundling the `paa[attest]` image.** Pros: fully pinned, no setup-python
    drift. Cons: heaviest to build/audit, contradicts "narrower, self-hostable,
    easier to audit" (spec §4.3 rationale). Effort: L.
  - **Recommended: B** (with the Action as a one-line wrapper). **Why:** it
    puts the required-evidence policy in one testable place, keeps the Action a
    thin wrapper exactly as the brief demands ("adds the Action as a thin
    wrapper"), and reuses `verify_bundle`/`VerificationResult` unchanged. The
    pinned-version/digest requirement is met by the workflow pinning the PAA
    install (by tag+digest), and fork-PR safety by using `pull_request` with
    read-only `permissions:` and never `pull_request_target`.
- **Long-run test:**
  - *Source:* the required-evidence checker is pure data-in/verdict-out over
    `VerificationResult` + a policy file; no network, no DB.
  - *Load (100x / concurrency / partial failure):* the Action runs one bundle
    per PR; a matrix of N bundles is N independent `paa ci verify` calls — no
    shared state. Partial failure = one bundle's missing evidence fails only
    that check, exit non-zero, others unaffected.
  - *Hostile input:* the untrusted bundle is exactly what `verify_bundle`
    already treats as hostile bytes (bounded reads `MAX_BLOB_BYTES`,
    `MAX_MANIFEST_DEPTH`, algorithm-confusion refusal `[VERIFIED
    src/paa/attest/verify.py:99-117,540-554]`); the policy file must be
    schema-validated and unknown keys refused (P1.2 rule).
  - *Operability:* the Action prints the per-check verdict and a Markdown
    summary; rollback = delete the workflow; migrate = bump the pinned PAA
    digest.
  - *Reversal:* if the required-evidence gate is reverted, a test that feeds a
    T1-only bundle with a policy requiring T2 must flip from fail-closed to
    pass — that test is the reversal guard.
- **Classification:** DEEP (new CI surface + new policy input + fork-PR trust
  reasoning; crosses into P1.2/INV-policy).
- **WRITE-SET:** `action.yml` (new), `.github/workflows/verify-attestation.yml`
  (new), `src/paa/cli/ci.py` (new) + one registration line in
  `src/paa/cli/main.py` (HOTSPOT — single-writer), `docs/interfaces/attested-
  bundle-spec.md` (replace the snippet with the real Action), `tests/cli/test_ci.py`
  (new). **CONTRACT-SET:** the required-evidence policy file shape (shared with
  P1.2/INV-policy). **DEPENDS-ON:** INV-policy's P1.2 policy-file decision;
  INV-capture's P0.3 exit-code vocabulary. **ENV-SET:** none (CI provides the
  bundle + trust secret).
- **Test plan:** boundary (bundle with no evidence rows; policy requiring a
  test command that is absent); malformed (truncated manifest, non-object
  manifest — already covered by `verify_bundle`); hostile (flipped byte, forged
  key, algorithm downgrade — reuse `tests/attest`); concurrency (two bundles,
  no shared state); idempotency (re-run on same bundle → same verdict); partial
  failure (one required condition missing → that condition fails, exit 1);
  authz (a fork PR with a read-only token cannot write; `pull_request_target`
  never used). Each must fail before the fix (no Action exists → the "Action
  fails closed on a T1-only bundle" test has nothing to run).
- **Conflicts/ordering:** must run after INV-policy settles P1.2 (policy file)
  and INV-capture settles P0.3 exit codes; touches hotspot `cli/main.py`
  (coordinate single-writer). No conflict with INV-capture/INV-harness files.
- **Acceptance criteria (measurable):**
  1. `action.yml` exists with `runs.using: composite` (or `docker`) and a
     pinned PAA install (tag **and** digest).
  2. A `pull_request` workflow uses it with `permissions: contents: read` and
     never `pull_request_target`.
  3. Given a bundle that is T1-only and a policy requiring T2, the Action exits
     non-zero and posts a summary naming the unmet condition (fail closed).
  4. Given a valid bundle + matching trust key + all required evidence, the
     Action exits 0 and posts the Markdown summary.
  5. A test feeds a path-traversal / oversized / forged-key bundle and the
     Action refuses (exit non-zero) without executing bundle contents.

### P1.3 — Reviewer report format (CLI text + JSON schema + Markdown)

- **Existence verdict:** PARTIAL
- **Evidence:**
  - **CLI text: EXISTS.** `paa verify` prints one line per named check with
    ✓/✗ and a final verdict line `[VERIFIED src/paa/cli/attest.py:336-369]`.
    `paa record verify` prints a six-row check table `[VERIFIED
    src/paa/cli/record.py:288-305]`.
  - **JSON: PARTIAL (ad-hoc, no schema).** `paa verify --json` prints a
    `json.dumps` dict of `{ok, bundle_id, chain_root, key_id, algorithm,
    created_at, evidence_count, observed_tests, asserted_tests, approvals,
    checks[], warnings[]}` `[VERIFIED src/paa/cli/attest.py:314-335]`. `paa
    record run --json` and `paa record verify --json` print their own ad-hoc
    dicts `[VERIFIED src/paa/cli/record.py:182-200,274-287]`. There is **no
    JSON Schema file** anywhere: `glob **/*.schema.json` returns nothing, and no
    `$schema`/`jsonschema` reference exists in `src/paa/attest`. The shape is
    stable *de facto* but not *contracted* — a CI consumer has no versioned
    schema to validate against, and the three `--json` dicts have three
    different shapes.
  - **Markdown: PARTIAL (producer-side PR body only).** `paa attest pr` emits a
    Markdown body — goal, requester, chain root, key id, observed/asserted test
    split, approvals/evidence counts, and the verify command `[VERIFIED
    src/paa/cli/attest.py:441-501]`, tests `[VERIFIED
    tests/attest/test_cli.py:383-408]`. It is a *producer-side PR comment*, not
    a reviewer report: it has no verdict state, no per-check table, no
    unknown/missing section, and it refuses (exit 2) rather than rendering a
    report for a non-verifying bundle `[VERIFIED src/paa/cli/attest.py:249-274]`.
- **Root cause chain:** symptom (no contracted JSON, no reviewer Markdown) →
  mechanism (the *data* is all present in `VerificationResult` and the bundle
  sections; only the *renderers* are missing) → origin (C7.2 built the verifier
  + a CLI text/JSON surface + a producer PR body; the reviewer-facing report
  formats were never a separate deliverable). No regression.
- **Blast radius:** `verify_bundle` (72 hits), `VerificationResult` (25 hits),
  `_pr_body` (5 hits). Adding a JSON Schema + a reviewer Markdown renderer is
  additive; the existing `--json` dicts can stay (they are consumed by
  `tests/attest/test_cli.py:130-143` and `evals`). The one risk is *drift*
  between the ad-hoc dicts and a new schema — mitigated by generating the
  schema from the same dataclass.
- **Fix options:**
  - **Option A — add `docs/interfaces/verify-result.schema.json` (JSON Schema
    v2020-12) for the `paa verify --json` object, and a `paa verify --format
    markdown` renderer that emits the reviewer report (per-check table +
    verdict state + unknown/missing + exact diff/commit identity).**
    Pros: schema is a versioned contract CI can validate; Markdown reuses the
    check list. Cons: two renderers to keep in step with the dataclass. Effort: M.
  - **Option B — a single `paa report <bundle>` door that emits text|json|
    markdown from one `VerificationResult`, with the JSON schema generated from
    the dataclass (`dataclasses` → schema) and a golden-file test.**
    Pros: one source of truth for all three formats; schema cannot drift from
    the dataclass. Cons: new CLI door (hotspot). Effort: M.
  - **Recommended: B.** **Why:** P1.3's whole point is *one* reviewer report in
    *three* formats; a single door with a generated schema makes drift
    structurally impossible and gives §6.2/§6.3 a single renderer to extend.
- **Long-run test:**
  - *Source:* pure function of `VerificationResult` + bundle sections.
  - *Load:* one report per bundle; no shared state.
  - *Hostile:* untrusted fields already inert-escaped in the Markdown path
    (`_md_scalar`, `_plain_text` `[VERIFIED src/paa/cli/attest.py:389-427]`);
    the JSON path must reject non-UTF-8 (already guarded in `verify_bundle`).
  - *Operability:* `--format` switch; rollback = drop the door.
  - *Reversal:* a golden-file test that asserts the schema validates the
    emitted JSON fails if the renderer is reverted to the ad-hoc dict.
- **Classification:** DEEP (new contract — a versioned JSON Schema — plus a new
  renderer; touches the reviewer/CI contract).
- **WRITE-SET:** `src/paa/cli/attest.py` (add `--format`/report renderer) or a
  new `src/paa/cli/report.py` + `cli/main.py` registration (HOTSPOT),
  `docs/interfaces/verify-result.schema.json` (new),
  `docs/interfaces/attested-bundle-spec.md` (document the schema + Markdown),
  `tests/attest/test_cli.py` (golden + schema-validation tests).
  **CONTRACT-SET:** the JSON Schema (new versioned contract).
  **DEPENDS-ON:** §6.3 state vocabulary (the Markdown/JSON must carry the state).
  **ENV-SET:** none.
- **Test plan:** boundary (empty checks; zero tests); malformed (non-object
  manifest → INVALID report, not a traceback); hostile (inert-escape tests
  already exist `[VERIFIED tests/attest/test_cli.py:410-465]`); idempotency
  (same bundle → byte-identical report); schema (the emitted JSON validates
  against the committed schema); partial failure (a failed check appears in the
  Markdown table with ✗). Must fail before: no schema file / no markdown
  renderer exists.
- **Conflicts/ordering:** consumes §6.3 states; coordinate with INV-capture
  (P0.3 JSON is adjacent but distinct — P0.3 is the *verifier* JSON, P1.3 is
  the *reviewer report* formats). Hotspot `cli/main.py`.
- **Acceptance criteria (measurable):**
  1. `docs/interfaces/verify-result.schema.json` exists and validates the
     `paa verify --json` output (a test asserts this).
  2. `paa verify --format markdown` (or `paa report`) emits a Markdown report
     with a per-check table and a verdict state line.
  3. All three formats carry the same `bundle_id`, `chain_root`, `key_id`, and
     verdict (a test asserts cross-format equality).
  4. The schema is versioned (`$id`/version field) and documented in the
     interface spec.

### §6.1 — First-run path (install → init → doctor → select harness+repo → start safe → view tier/sandbox → bundle → verify)

- **Existence verdict:** PARTIAL
- **Evidence:**
  - Step 1 (install): out of scope for a source tree (packaging).
  - Step 2 (`paa init` and `paa doctor`): **EXISTS.** `paa init` is the
    onboarding wizard `[VERIFIED src/paa/cli/main.py:1362-1391`,
    `src/paa/cli/init_wizard.py:424-491]`; `paa doctor` reports live backends +
    sandbox isolation `[VERIFIED src/paa/cli/main.py:406-534]`.
  - Step 5 (view capture tier / sandbox facts): **PARTIAL.** `paa doctor` shows
    sandbox isolation rows `[VERIFIED src/paa/cli/main.py:435-452]`; the
    wizard's sandbox step reuses the doctor's own probe and states degradation
    `[VERIFIED src/paa/cli/init_wizard.py:382-421]`. But neither surface shows a
    *capture tier* for a run — `evidence_tier` is a per-pipeline declaration
    (`[VERIFIED src/paa/pipelines/slots.py:112,367,497]`), not a first-run
    readout.
  - Steps 3, 4, 6, 7 (select harness+repo; start under default safe profile;
    produce bundle; verify): **MISSING as a guided path.** The wizard ends at
    the scaffold door `paa pipeline new my-first-loop` — "printed, never run"
    `[VERIFIED src/paa/cli/init_wizard.py:81,485-490]`. There is no single
    command that selects a harness+repo, starts a run under the default safe
    profile, produces a bundle, and verifies it. The operator must separately
    know `paa record run -- <harness>` `[VERIFIED src/paa/cli/record.py:82-219]`
    (or `paa observe` `[VERIFIED src/paa/cli/observe.py:147-217]`), then `paa
    attest build` `[VERIFIED src/paa/cli/attest.py:88-220]`, then `paa verify`
    `[VERIFIED src/paa/cli/attest.py:283-372]`. The pieces exist; the *chain*
    does not.
- **Root cause chain:** symptom (no guided first-run to a first bundle) → the
  wizard was scoped (polish roadmap §1) as *configure only* ("the wizard
  configures, it does not author" `[VERIFIED src/paa/cli/init_wizard.py:9-11]`)
  → origin: the "first valid bundle in <10 min" target (spec §6.1) is a product
  target, and the run/attest/verify doors were built as separate surfaces. No
  regression.
- **Blast radius:** the wizard (`init_wizard.py`, 491 lines) + `paa doctor` +
  `paa record`/`paa observe`/`paa attest`/`paa verify`. A "first-run" chain is
  additive (a new `paa first-run` or a `paa init --walkthrough` that shells the
  existing doors); no existing contract changes. `grep "paa init"` in docs ≈
  the wizard row in `docs/modules/cli.md:35,59-76`.
- **Fix options:**
  - **Option A — a `paa first-run` door that walks the seven steps, reusing
    `run_wizard` + `_build_runtime` + `RecorderCore.record` + `build_bundle` +
    `verify_bundle`, and stops at the first refusal.**
    Pros: one command, reuses every seam, honest step-by-step output. Cons: new
    CLI door (hotspot); overlaps the wizard. Effort: M.
  - **Option B — extend `paa init` with an opt-in `--walkthrough` that, after
    configuring, offers to run a trivial recorded command, build a bundle, and
    verify it.**
    Pros: one entrypoint for the operator; the wizard already ends at a "door".
    Cons: the wizard's stated boundary is "configures, does not author" — this
    bends it; interactive-only. Effort: M.
  - **Recommended: A.** **Why:** keeps the wizard's boundary intact and gives
    the "first valid bundle" its own measurable door; the <10-min target becomes
    a timed test of `paa first-run`.
- **Long-run test:** Source = composition of existing pure-ish doors; Load = one
  run; Hostile = a harness that crashes (the chain must still produce a
  verifiable crash bundle — `paa record`'s own contract); Operability = each
  step prints and the chain stops at the first refusal; Reversal = a test that
  `paa first-run` yields a `paa verify`-green bundle fails if the chain is
  reverted.
- **Classification:** SURFACE (a guided composition of existing doors; no new
  contract).
- **WRITE-SET:** `src/paa/cli/first_run.py` (new) + `cli/main.py` (HOTSPOT),
  `docs/modules/cli.md`, `tests/cli/test_first_run.py` (new).
  **CONTRACT-SET:** none new. **DEPENDS-ON:** §6.2 summary (the chain should
  print it). **ENV-SET:** none.
- **Test plan:** boundary (a harness that exits non-zero still yields a
  verifiable bundle); malformed (a bad workspace path refuses step 1); hostile
  (a harness that emits a secret → `paa record` refuses, chain stops);
  idempotency (re-run → same verdict); partial failure (no sandbox → step 5
  degrades honestly, chain continues); the <10-min target as a soft timing
  assertion (not a hard gate).
- **Conflicts/ordering:** after §6.2 (so the chain can print the summary);
  hotspot `cli/main.py`.
- **Acceptance criteria (measurable):**
  1. `paa first-run -- <trivial-cmd>` produces a bundle that `paa verify`
     returns exit 0 on.
  2. Each of the seven §6.1 steps is printed in order, with the sandbox/capture
     facts stated (not silent).
  3. A crashing harness still yields a verifiable crash bundle (exit non-zero,
     bundle verifies).

### §6.2 — Run summary: the 11 required items IN ORDER

- **Existence verdict:** MISSING
- **Evidence:**
  - No renderer emits the 11 items. `grep "Outcome and run|final commit/diff|
    requester assurance"` over `src` returns **0** hits. The only occurrences of
    the 11-item list are the spec (`NEW_PRODUCT_SPEC.md:361-372`) and this run's
    brief/ledger.
  - The closest surfaces, measured against the 11 items:
    - `paa record run` summary prints state, exit code, duration, record dir,
      observe bundle, attest bundle `[VERIFIED src/paa/cli/record.py:201-216]`
      — items 1 (partial: state, no run id) and 11 (partial: bundle *location*,
      no digest/signer/trust). Items 2–10 absent.
    - `paa observe` prints state, exit, duration, bundle path, correlation id
      `[VERIFIED src/paa/cli/observe.py:205-215]` — item 1 partial, item 11
      partial. Items 2–10 absent.
    - `paa verify` prints the check table + counts `[VERIFIED
      src/paa/cli/attest.py:336-369]` — item 8 partial (tests observed/asserted
      counts, not exit statuses), item 11 partial (chain root/key id, no bundle
      location/signer-trust *status*). Items 2–7, 9, 10 absent.
    - `paa attest pr` Markdown has goal/requester/chain root/key/tests/approvals
      /evidence `[VERIFIED src/paa/cli/attest.py:475-500]` — items 3 (requester,
      partial), 4 (policy label, partial), 8 (counts, partial), 11 (chain
      root/key, partial). Items 1, 2, 5, 6, 7, 9, 10 absent.
  - The *data* for all 11 items exists in the bundle sections (mandate, diff,
    commands, tests, approvals, evidence) `[VERIFIED
    docs/interfaces/attested-bundle-spec.md:91-101]` and in `VerificationResult`
    `[VERIFIED src/paa/attest/verify.py:133-156]`; only the ordered renderer is
    missing.
- **Root cause chain:** symptom (no 11-item summary) → mechanism (each surface
  renders a *subset* tuned to its own purpose) → origin: the summary was never a
  single deliverable; the spec §6.2 list post-dates the individual doors. No
  regression.
- **Blast radius:** `VerificationResult` (25 hits), the six bundle sections
  (read via `read_section` `[VERIFIED src/paa/attest/verify.py:642-650]`), and
  the three CLI surfaces above. A new `render_run_summary(result, bundle_dir)`
  is additive; the existing summaries can stay or delegate to it.
- **Fix options:**
  - **Option A — `render_run_summary(bundle_dir) -> str` in `src/paa/attest`
    (or `cli/attest.py`) that reads the manifest + sections + `verify_bundle`
    and emits the 11 items in order; wire it into `paa record run`,
    `paa observe`, and `paa verify` behind a `--summary` flag.**
    Pros: one renderer, three surfaces gain it; data all from the bundle.
    Cons: touches three CLI files. Effort: M.
  - **Option B — a `paa summary <bundle>` door that prints only the 11-item
    summary.**
    Pros: isolated, testable. Cons: a fourth door; the operator must know to run
    it. Effort: S–M.
  - **Recommended: A** (with B as the isolated fallback). **Why:** the summary
    must be what the operator sees *at the end of a run*, not a separate
    command they forget; one renderer keeps the order honest and testable.
- **Long-run test:** Source = pure over bundle bytes; Load = one per run;
  Hostile = inert-escape every untrusted field (reuse `_md_scalar`/`_plain_text`
  or a text equivalent); Operability = the 11 items are labelled and ordered;
  Reversal = a test asserting the exact 11-item order fails if the renderer is
  reverted.
- **Classification:** SURFACE (a renderer over existing data; no new contract).
- **WRITE-SET:** `src/paa/attest/verify.py` or new `src/paa/attest/summary.py`,
  `src/paa/cli/{record,observe,attest}.py` (wire the flag), `tests/attest/`
  (order + content tests). **CONTRACT-SET:** none new. **DEPENDS-ON:** §6.3
  states (item 1 "outcome" should carry the state). **ENV-SET:** none.
- **Test plan:** boundary (empty diff; zero tests → items 7/8 say "none");
  malformed (missing section → item says "missing", not a traceback); hostile
  (a field with newlines/backticks stays one inert line); idempotency
  (byte-identical on re-run); order (assert the 11 labels appear in the exact
  spec order); partial failure (git unavailable → item 2 states it honestly).
  Must fail before: no renderer exists.
- **Conflicts/ordering:** before §6.1 (the first-run chain prints it); with §6.3
  (item 1 carries the state). Hotspot `cli/main.py` only if a new door is added.
- **Acceptance criteria (measurable):**
  1. A renderer emits exactly the 11 items, in the spec's order (1→11), each
     labelled.
  2. Item 2 names the repo + final commit/diff identity from the diff section.
  3. Item 6 names the capture tier + mediation coverage (observed vs asserted).
  4. Item 8 names each command/test with its exact exit status.
  5. Item 11 names bundle location + digest + signer/trust status.
  6. A test asserts the order and the presence of all 11 labels.

### §6.3 — Report states (6) + the forbidden "green badge hides T1-only" failure

- **Existence verdict:** MISSING (and the forbidden failure is **PRESENT** today)
- **Evidence:**
  - The six states appear **nowhere** in `src`: `grep
    "VERIFIED_WITH_WARNINGS|POLICY_REJECTED|UNKNOWN_OUTCOME"` over `src` returns
    **0** hits. The `INVALID` hits are all JSON-RPC error codes
    (`mcp/protocol.py`, `acp/protocol.py`, `paa_pipeline/client.py`) and an
    unrelated `SignatureState.INVALID` (`marketplace/signing.py:45`) — none is a
    report state. The `INCOMPLETE` hit is a migration comment
    (`storage/relational/migrations.py:78`).
  - `paa verify` collapses the verdict to a boolean: `verdict = "verified" if
    result.ok else "FAILED"` `[VERIFIED src/paa/cli/attest.py:345]`, printed
    green/red. `result.ok = all(c.ok for c in checks)` `[VERIFIED
    src/paa/attest/verify.py:627]`. Warnings are a **separate** yellow block
    `[VERIFIED src/paa/cli/attest.py:363-369]`.
  - **Forbidden failure CONFIRMED.** A T1-only / asserted-only bundle that
    passes every integrity door produces `ok=True` → a **green "verified"**
    headline, while the T1-only condition is only a yellow *warning* line:
    `verify.py:607-610` appends `"every test row is asserted: no observe bundle
    witnessed a test run"` to `warnings`, and `:619-624` appends git-unavailable
    caveats — none of which clear `ok`. So the single green "verified" badge
    **hides** a T1-only capture and an unresolved (git-unavailable) external
    action, which is exactly the §6.3 last-line prohibition ("No single green
    'success' badge should hide a T1-only capture or an unresolved external
    action"). `[VERIFIED src/paa/attest/verify.py:600-627, src/paa/cli/attest.py:345,363-369]`.
  - The exit code is likewise binary: `if not result.ok: raise typer.Exit(1)`
    `[VERIFIED src/paa/cli/attest.py:371-372]`; the hostile-input path also
    exits 1 `[VERIFIED src/paa/cli/attest.py:302-312]`. There is no distinct
    exit for "valid-with-warnings" vs "valid" vs "policy-rejected" vs
    "invalid" (P0.3 wants four stable codes — INV-capture's row, but §6.3's
    state mapping must consume it).
- **Root cause chain:** symptom (no 6-state vocabulary; green badge hides
  T1-only) → mechanism (the verifier models *integrity* (`ok`) and *warnings*
  as two independent facts, and the CLI prints integrity as a green verdict
  while warnings are visually subordinate) → origin: the spec's six states were
  never mapped onto the `ok`+`warnings` pair. This is a real defect against
  §6.3, not just a missing feature.
- **Blast radius:** `VerificationResult.ok`/`.warnings` (25 hits),
  `cli/attest.py:345,363-369` (the verdict print), `evals/scoring.py` (consumes
  `VerificationResult` for the evidence check `[VERIFIED
  src/paa/evals/scoring.py:143+]`), and every doc that says "exit 0 = every door
  held" (`docs/interfaces/attested-bundle-spec.md:229`). Mapping `ok+warnings`
  → a state is additive *if* done as a new field; changing the exit-code
  semantics is the risky part (consumers: CI, evals).
- **Fix options:**
  - **Option A — add `state: str` to `VerificationResult`, computed as:
    `INVALID` if any of manifest/blobs/chain/signature fails; `POLICY_REJECTED`
    if the key pin fails (or a policy gate, once P1.1 lands); `VERIFIED` if
    `ok and not warnings`; `VERIFIED_WITH_WARNINGS` if `ok and warnings`
    (T1-only, asserted-only, git-unavailable, hmac-fallback); `INCOMPLETE` /
    `UNKNOWN_OUTCOME` when required evidence is missing / an effect is
    unreconciled (consumes the policy + evidence rows). Print the state as the
    headline, not a bare green "verified". Map to exit codes (0 VERIFIED,
    0/1 VERIFIED_WITH_WARNINGS per policy, 1 INCOMPLETE/POLICY_REJECTED, 2
    INVALID).**
    Pros: single source of truth; the green-badge failure is structurally
    impossible because T1-only → VERIFIED_WITH_WARNINGS, never VERIFIED. Cons:
    touches the exit-code contract (consumers). Effort: M.
  - **Option B — keep `ok` but make the CLI print the *weakest* fact as the
    headline (e.g. `VERIFIED_WITH_WARNINGS (T1-only)` in yellow) without a new
    field.**
    Pros: minimal. Cons: the state is recomputed at each render site (drift);
    CI still has only the boolean. Effort: S.
  - **Recommended: A.** **Why:** §6.3 demands *unambiguous states* consumed by
    CI and humans alike; a single `state` field on `VerificationResult` is the
    one place that can be tested and consumed by P1.1's Action and P1.3's
    report. The exit-code mapping must be coordinated with INV-capture (P0.3).
- **Long-run test:** Source = pure over `ok`+`warnings`+policy; Load = one per
  verify; Hostile = a bundle that is intact but T1-only must yield
  VERIFIED_WITH_WARNINGS, never VERIFIED (the reversal test); Operability = the
  state is printed and documented; Reversal = the "T1-only is not VERIFIED"
  test fails if the mapping is reverted to the green boolean.
- **Classification:** DEEP (changes the verdict contract consumed by CI/evals;
  the forbidden-failure fix is a correctness change, not cosmetic).
- **WRITE-SET:** `src/paa/attest/verify.py` (add `state` to
  `VerificationResult`), `src/paa/cli/attest.py` (print the state; map exit
  codes), `docs/interfaces/attested-bundle-spec.md` (document the six states +
  exit codes), `tests/attest/` (state-per-scenario tests). **CONTRACT-SET:** the
  exit-code vocabulary (shared with P0.3/INV-capture). **DEPENDS-ON:** INV-capture
  (P0.3 exit codes). **ENV-SET:** none.
- **Test plan:** each of the six states from a constructed bundle (INVALID =
  flipped byte; POLICY_REJECTED = wrong pinned key; VERIFIED = clean T2 bundle;
  VERIFIED_WITH_WARNINGS = T1-only / asserted-only / git-unavailable /
  hmac-fallback; INCOMPLETE = required evidence row absent; UNKNOWN_OUTCOME =
  an unreconciled effect); the **reversal test** (T1-only → not VERIFIED); exit
  code per state; idempotency. Must fail before: no `state` field exists and the
  green "verified" hides T1-only.
- **Conflicts/ordering:** with INV-capture (exit codes); before P1.1 (the Action
  consumes the state) and P1.3 (the report carries the state) and §6.2 (item 1
  carries the state). Hotspot: `cli/attest.py` (not `main.py`).
- **Acceptance criteria (measurable):**
  1. `VerificationResult` carries a `state` field with exactly the six spec
     values.
  2. A T1-only bundle yields `VERIFIED_WITH_WARNINGS` (yellow), never a green
     `VERIFIED` — the forbidden failure is gone (asserted by a test).
  3. Each of the six states is produced by a constructed bundle in tests.
  4. The state and its exit code are documented in the interface spec.
  5. `paa verify` prints the state as the headline line.

---

## 2. Duplicates / shared root causes across items

- **One renderer, three formats, six states, eleven items** are all the *same*
  missing layer: a reviewer-facing report built from `VerificationResult` +
  bundle sections. P1.3 (formats), §6.2 (11 items), §6.3 (states) share the
  root cause "no single report renderer"; a fix wave should build **one**
  `render_report(result, bundle_dir, format)` and have §6.2/§6.3/P1.3 all
  consume it, rather than three parallel renderers.
- **§6.1 and §6.2** share "the operator meets the doors but not the chain": the
  first-run path (§6.1) should *end* by printing the §6.2 summary.
- **P1.1 and P1.3** share the CI consumer: the Action (P1.1) is the first
  consumer of the JSON schema + Markdown report (P1.3) + states (§6.3).

## 3. Out-of-plan discoveries (not auto-added to scope)

1. **The verifier's `--json` output is not a stable contract** — three different
   ad-hoc dicts (`verify`, `record run`, `record verify`) with no schema. This
   is P1.3's problem but also a latent CI hazard: a consumer that parses
   `paa verify --json` today has no versioned guarantee. (Folded into P1.3.)
2. **`paa attest pr` refuses (exit 2) for a non-verifying bundle instead of
   rendering a report** `[VERIFIED src/paa/cli/attest.py:249-274]` — correct
   for a *producer* PR body, but it means there is no Markdown *reviewer*
   report for a rejected bundle, which §6.3 (POLICY_REJECTED / INVALID states)
   needs. (Folded into §6.3/P1.3.)

## 4. Assumptions and unknowns

- [ASSUMED] The six §6.3 states map onto `ok`+`warnings`+policy as in Option A;
  the exact INCOMPLETE vs UNKNOWN_OUTCOME split depends on INV-capture's
  evidence-row model (which rows are "required" vs "unreconciled").
- [UNKNOWN] Whether P0.3's "stable exit codes for invalid, valid-with-warnings,
  valid, policy-rejected" (INV-capture) will be implemented as four codes or
  two; §6.3's mapping must follow whatever INV-capture decides.
- [UNKNOWN] The required-evidence policy input for P1.1 (repo/workspace
  identity, capture tier, required tests, final HEAD, policy profile) has no
  home until P1.2 (`.paa/policy.yaml`, INV-policy) lands; P1.1 is blocked on it
  for the "required evidence" half (the "verify + trust key" half is
  unblocked).
- I did not run any command; all verdicts are source-read, not observed.

## 5. Recommended task breakdown and ordering

1. **§6.3 state vocabulary + exit-code mapping** (DEEP) — first, because P1.1,
   P1.3 and §6.2 all consume the state; unblocks the forbidden-failure fix.
   Coordinate exit codes with INV-capture.
2. **§6.2 11-item summary renderer** (SURFACE) — second; consumes the state for
   item 1; data all from the bundle.
3. **P1.3 JSON schema + Markdown reviewer report** (DEEP) — third; one renderer
   over the state + 11 items; the schema is the versioned CI contract.
4. **P1.1 GitHub Action** (DEEP) — last; thin wrapper over `paa verify` + the
   required-evidence gate (needs P1.2 from INV-policy); consumes P1.3's schema
   + §6.3's state + §6.2's summary.
   - **§6.1 first-run path** (SURFACE) can land any time after §6.2 (it prints
     the summary); it is independent of the CI chain.

Ordering rationale: the state (§6.3) is the keystone; the summary (§6.2) and
report (P1.3) are renderers over it; the Action (P1.1) is the outermost
consumer. Building them in this order means each layer has a stable input and
no renderer is written twice.