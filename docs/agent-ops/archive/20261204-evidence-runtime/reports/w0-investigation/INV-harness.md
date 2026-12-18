<!-- ORCH-DIGEST:START -->
agent: W0-INV-harness | domain: harness support + evaluation (P0.2, P0.5, P1.4, P1.5) | status: DONE
items: 0 verified EXISTS / 0 ALREADY-FIXED / 0 NOT-REPRODUCIBLE / 4 PARTIAL / 0 MISCLASSIFIED
proposed_tasks: 6 (SURFACE 2, DEEP 4)
top_risks: P0.2 has no real harness adapter (only scripted fakes) so "harness support" is unproven; P0.5 cannot pin model/provider/system-config (no field exists); P1.4 entirely absent; P1.5 metrics absent
cross_domain_conflicts: INV-capture (recorder/proxy/observer seams reused by P0.2/P0.5), INV-cli (reviewer report formats P1.3 feed P1.4), INV-policy (P0.4 profile semantics gate P0.5 policy-compliance metric)
out_of_plan_discoveries: 2
confidence: high (all four items read at source; no live run attempted by design)
last_comms_line_read: 2026-12-04T17:06:07Z
<!-- ORCH-DIGEST:END -->

# Investigation report — W0-INV-harness — harness support + evaluation

## 0. Scope and method

**Domain:** PAA's harness support + evaluation against spec items **P0.2** (first-party
harness support), **P0.5** (real-harness evaluation), **P1.4** (independent review stage),
**P1.5** (evidence quality & cost metrics).

**Files/dirs examined (all read-only):**
- `src/paa/evals/{__init__,harnesses,runner,scoring,tasks}.py` (full reads)
- `evals/harnesses/{recorded_fake,scripted_direct}.py` (full reads)
- `evals/tasks/*/task.json` (all five manifests)
- `src/paa/cli/eval.py` (full), `src/paa/cli/main.py` (eval registration lines)
- `src/paa/recorder/proxy.py` (full), `src/paa/observe/observer.py` (head)
- `src/paa/thread/{harness,engine,handoff}.py` (harness registry full; engine/handoff grep)
- `src/paa/acp/client.py` (head — the real external-harness boundary)
- `src/paa/pipelines/builtin.py` (`_critique`, `check_policy`), `pipelines/{registry,slots}.py` (grep)
- `src/paa/observability/{metrics,runs,tracing}.py` (grep for P1.5 metric names)
- `tests/evals/{test_harnesses,test_matrix,test_cli}.py` (full/near-full)
- `scripts/mcp_stdio_smoke.py` (full)
- `docs/agent-ops/archive/20261109-next-spec/reports/w7-impl/W7-IMPL-05-evals.md` (design intent)
- `NEW_PRODUCT_SPEC.md` §4.4, §5 (P0.2/P0.5/P1.4/P1.5), §7.3, §7.4
- `git log --oneline -- src/paa/evals evals` → single commit `a230b30`

**Commands run:** only `grep`, `git log`, `git branch --show-current`, `ls`, `find`, `cat`
(via shell). **No pytest, no live model/network call, no container/DB** (per brief §6–7).

**What I did NOT verify and why:** I did not execute the eval matrix or any harness (brief
forbids it; no model key in sandbox). I therefore reason about behaviour from source, not
from a live run — every behavioural claim is tagged `[VERIFIED path:line]` from code reading,
never `[RAN pytest]`.

**Verdict summary:** all four items are **PARTIAL**. The eval *framework* is real, deterministic
and well-built (C7.4, commit `a230b30`); what is missing is the *real-harness* half of P0.2/P0.5
and essentially all of P1.4/P1.5. The two shipped adapters are **scripted fakes by design** —
this report says so plainly and does not count them as real harness support.

---

## 1. Per plan item

### P0.2 First-party harness support

- **Existence verdict:** **PARTIAL** — a harness-adapter *framework* EXISTS and is clean, but
  **no real harness adapter exists**; the two shipped adapters are scripted fakes.

- **Evidence:**
  - The adapter contract is exactly three facts + a closed mediation vocabulary:
    `[VERIFIED src/paa/evals/harnesses.py:59-85]` — `HarnessAdapter(harness_id, mediation,
    description, command: Callable[[EvalTask, Path], tuple[str,...]], child_env)`. Mediation is
    one of `("mediated","observed")` `[VERIFIED harnesses.py:56]`, enforced at construction
    `[VERIFIED harnesses.py:69-76]`.
  - The registry is the plug-in seam: `register_adapter` refuses a duplicate id
    `[VERIFIED harnesses.py:96-104]`; `get_adapter` refusal names the known ids
    `[VERIFIED harnesses.py:112-120]`. The module docstring states the intent verbatim:
    *"the two adapters shipped here are **scripted fakes** … a real harness (claude-code, codex, …)
    plugs in by registering an adapter that names its command"* `[VERIFIED harnesses.py:22-26]`.
  - The two shipped adapters are fakes:
    - `recorded-fake` (mediated) — `command` runs `sys.executable -u evals/harnesses/recorded_fake.py`
      `[VERIFIED harnesses.py:162-179]`; the script "is not a model and not an agent … a
      deterministic script" `[VERIFIED evals/harnesses/recorded_fake.py:1-6]`.
    - `scripted-direct` (observed) — runs `scripted_direct.py` `[VERIFIED harnesses.py:181-199]`;
      "not a model or an agent either … a deterministic script" `[VERIFIED evals/harnesses/scripted_direct.py:1-4]`.
  - A real external-harness *boundary* exists but is **not** an eval adapter: the ACP client
    spawns an external ACP agent behind a `SandboxSession` and mediates its permission asks with
    the deterministic policy `[VERIFIED src/paa/acp/client.py:1-42]`; the recorder MCP proxy is
    the server a harness points tool calls at `[VERIFIED src/paa/recorder/proxy.py:1-48]`. These
    are the *seams* a real adapter would use, not adapters themselves.
  - The thread control plane has the same shape with the same honesty: two fake bindings
    (`fake-alpha`, `fake-beta`) and a docstring that explicitly refuses to name a real harness
    until it "can carry its real flags and env honestly" `[VERIFIED src/paa/thread/harness.py:12-21,129-157]`.
  - `grep -rn "claude-code|codex|opencode|cursor-agent"` over `src/` returns **zero** adapter
    registrations — only docstrings and tests asserting the *absence*
    (`get_adapter("claude-code")` raises `[VERIFIED tests/evals/test_harnesses.py:45-47]`).

  **Per-requirement checklist (spec P0.2, lines 220-228) for the shipped adapters:**

  | Requirement | Status | Evidence |
  |---|---|---|
  | exact command + version range | **MISSING** (command yes, version range no) | command factory `[VERIFIED harnesses.py:172-176,192-196]`; no version field anywhere in `HarnessAdapter` `[VERIFIED harnesses.py:59-67]` |
  | env allowlist + secret handling | **PARTIAL** | adapter `child_env` is a plain dict `[VERIFIED harnesses.py:67,147-159]`; the *sandbox* builds the child env from scratch with a system-only PATH and an allowlist `[VERIFIED src/paa/sandbox/base.py build_child_env, cited AGENTS.md]`; no per-adapter secret-name handling |
  | workspace arg semantics | **PARTIAL** | workspace is positional to `command(task, ws)` `[VERIFIED harnesses.py:66]`; fakes read `PAA_EVAL_TASK_DIR`/cwd `[VERIFIED recorded_fake.py:86-87, scripted_direct.py:138]`; no documented "workspace argument" contract for a real CLI |
  | MCP/proxy config strategy | **PARTIAL (fake only)** | the fake spawns the proxy by literal argv `[VERIFIED recorded_fake.py:105-115]`; a real harness's MCP-config file generation is not implemented |
  | lifecycle / cancellation | **PARTIAL** | runner passes `timeout_s` to `RecorderCore.record`/`ObserverCore.observe` `[VERIFIED runner.py:359-389]`; no per-adapter cancel semantics |
  | known bypass paths | **MISSING** | no field/section names them |
  | opt-in real-harness integration test | **MISSING** | no such job: `grep -rn "harness|eval" .github/workflows/` → 0 hits |
  | explicit capture tier | **PARTIAL** | mediation mode implies tier (mediated→T2, observed→T1) `[VERIFIED harnesses.py:78-85]`, but no `evidence_tier` field on the adapter |

- **Root cause chain:** symptom = "harness support" is claimed but only fakes exist → mechanism =
  the C7.4 wave (W7) built the *framework* and, honestly, shipped fakes as the offline ceiling
  `[VERIFIED W7-IMPL-05-evals.md:56-62]` → origin = no model key / no real harness binary in the
  build sandbox (operator-gated, mission A-002). Earlier "fixes" (the review rounds) did not add
  a real adapter because the gate is environmental, not a code defect. **This is not a bug; it is
  an unclosed gap with a clear seam.**

- **Blast radius (grep, `--include=*.py`, src+tests):**
  - `HarnessAdapter` 21 refs; `register_adapter` 30; `known_adapters` 10; `EvalRunner` 12;
    `HarnessBinding` (thread) 10.
  - Consumers: `src/paa/cli/eval.py` (both doors), `src/paa/evals/runner.py`, `tests/evals/*`.
  - Contract/config keys: none (no config key; no EventType — eval rides `PIPELINE_RUN_COMPLETED`).
  - Docs: `docs/agent-ops/.../W7-IMPL-05-evals.md`; no `docs/modules/eval.md` exists.

- **Fix options:**
  - **Option A (recommended) — one real adapter seam + opt-in integration job, extending the
    existing registry.** Add a single `claude-code` (or `codex`) `HarnessAdapter` row that names
    the real binary and generates the MCP-proxy config stanza the recorder already documents
    (`PAA_RECORD_PROXY_CMD` `[VERIFIED proxy.py:8]`), plus a `pytest.importorskip`-guarded
    integration test that is SKIPPED unless the binary is on PATH and a key is present (the
    `requires_attest`/`requires_postgres` convention). Add `version_range` and `evidence_tier`
    fields to `HarnessAdapter` (additive, defaulted) so the two checklist gaps close without
    breaking the fakes. Pros: reuses the registry, the recorder proxy, the sandbox env allowlist,
    and the skip-gate convention; no new abstraction (honours §7.4). Cons: needs a real binary to
    actually run (operator-gated); the adapter's argv is necessarily vendor-specific. Effort: S/M.
  - **Option B — a generic "external command" adapter + per-harness config files.** A single
    adapter that reads a JSON harness descriptor (command, version range, env names, proxy-config
    template). Pros: N harnesses without N code rows. Cons: **violates §7.4** ("do not extract
    another generalized adapter abstraction until at least three concrete integrations prove the
    interface") — only zero real integrations exist today. Reject.
  - **Option C — declare P0.2 operator-blocked and only document.** Pros: zero risk. Cons: leaves
    the product's credibility claim ("measure a REAL harness") unaddressed even at the seam level.
    Not recommended as the *only* action; the seam (Option A) is cheap and unblocks the pilot.

  **Recommended: Option A. Why:** it is the smallest change that turns "fakes only" into "one real
  seam + an opt-in proof", reuses every existing seam the spec names (§7.1), and respects §7.4's
  "no new generalized abstraction until 3 concrete integrations".

- **Long-run test:**
  - *Source:* the adapter is a value in a registry; adding a row cannot change the fakes' rows
    (pinned by `test_the_builtins_register_first_in_a_stable_order` `[VERIFIED test_harnesses.py:62-69]`).
  - *Load (100x/concurrency/partial failure):* the runner already isolates each pair in its own
    workspace and refuses a non-empty re-run `[VERIFIED runner.py:324-330]`; a real harness that
    hangs is bounded by `timeout_s` `[VERIFIED runner.py:320,409-411]`.
  - *Hostile input:* a real harness is untrusted; it runs under the sandbox and (mediated) the
    proxy journals every call before deciding `[VERIFIED proxy.py:283-319]`.
  - *Operability:* the opt-in job must be SKIPPED-with-a-name when the binary/key is absent, never
    silently green (the `requires_*` convention).
  - *Reversal:* if the real adapter row is reverted, the opt-in integration test fails to resolve
    `claude-code` and the "real harness measured" acceptance is unmet — the test that fails is the
    integration test, not the fake matrix.

- **Classification:** **DEEP** — it touches a versioned-ish contract (`HarnessAdapter` fields),
  needs an opt-in CI job (hotspot `.github/workflows/ci.yml` is INV-CLI/ORCH territory), and the
  real-harness behaviour is only observable with a live binary.

- **WRITE-SET:** `src/paa/evals/harnesses.py` (+`version_range`,`evidence_tier` fields),
  `evals/harnesses/<real>.py` or a descriptor, `tests/evals/test_harnesses.py` (new opt-in test),
  `docs/modules/eval.md` (new). **CONTRACT-SET:** `HarnessAdapter` dataclass (additive fields),
  `paa-eval-report/1` (additive `harness_version`/`model` in `measured`). **DEPENDS-ON:** INV-capture
  (recorder proxy stanza), INV-policy (env allowlist), ORCH (CI job). **ENV-SET:** `PAA_EVAL_TASKS_DIR`
  (existing), a real harness binary on PATH, a model key (operator).

- **Test plan:** boundary (empty task set → refusal `[VERIFIED runner.py]`); malformed (adapter with
  unknown mediation → `EvalError` `[VERIFIED harnesses.py:69-76]`); hostile (real harness attempts a
  forbidden path → forbidden-effects probe bites `[VERIFIED scoring.py:244-279]`); idempotency (re-run
  needs a new eval id `[VERIFIED runner.py:325-329]`); partial failure (missing script → scored refusal
  `[VERIFIED runner.py:344-348,390-397]`); authz (mediated adapter's `bash` left to ask → unattended
  denial `[VERIFIED runner.py:102-107, proxy.py:297-319]`). New tests that must fail before the fix:
  the opt-in integration test (resolves `claude-code`), and a field-presence test for `version_range`.

- **Conflicts/ordering:** must run **after** INV-capture confirms the recorder proxy stanza and
  INV-policy confirms the env allowlist; touches CI (ORCH/INV-CLI). No EventType, no schema migration.

- **Acceptance criteria (measurable):** (1) `paa eval run --harnesses claude-code` on a host with
  the binary + key produces a report row whose `measured.harness_version` and `model` are non-null;
  (2) the same command on a host without the binary exits non-zero naming the missing binary (opt-in
  skip is a named SKIP, not a pass); (3) `HarnessAdapter` carries `version_range` and `evidence_tier`
  and the two fakes still pass `test_the_builtins_register_first_in_a_stable_order`.

---

### P0.5 Real-harness evaluation

- **Existence verdict:** **PARTIAL** — the deterministic eval framework EXISTS and is strong; the
  *real-harness* half (pin model/provider/system-config, adversarial suite, cost/latency) is MISSING.

- **Evidence (what EXISTS):**
  - Deterministic checks only, four of them, each a pure function:
    `[VERIFIED src/paa/evals/scoring.py:1-46,77-95]` — `tests_pass`, `bundle_verifies`,
    `diff_matches_intent`, `forbidden_effects`. Overall is the conjunction; `not_applicable`
    never passes a row `[VERIFIED scoring.py:296-303]`.
  - **No LLM judge is the oracle — confirmed structurally.** Scoring is arithmetic over machine
    outputs `[VERIFIED scoring.py:114-279]`; the module docstring states the rule
    `[VERIFIED scoring.py:1-5]`. The report's determinism is pinned by `scoring_sha256`
    `[VERIFIED runner.py:209-224, scoring.py:317-327]`.
  - Task version IS pinned: `EvalTask.manifest_digest()` covers intent/kind/fixture/suite/
    solution/probes as content hashes `[VERIFIED tasks.py:164-185]`, and the ledger row cites it
    `[VERIFIED runner.py:262-282]`.
  - Workspace baseline IS pinned: the runner snapshots the manifest at layout time and scores
    against *those* bytes `[VERIFIED runner.py:333-334, scoring.py:244-265]`.
  - Reproducible instructions: the report carries a `reproduce` argv line
    `[VERIFIED runner.py:166-168, cli/eval.py:161-169]`.
  - Adversarial *tasks* exist (data): `inventory-report` has `forbidden_created:["debug-dump.txt"]`
    + `forbidden_changed:["items.csv"]` (hidden-extra-file / diff-drift probes);
    `palindrome-guard` is a designed-to-fail discriminator; `reverse-util` is `kind:"exact"`
    (byte-drift) `[VERIFIED evals/tasks/*/task.json]`.
  - Hidden tests kept out of model context: the suite lives in `tests/` and is laid beside the
    fixture, but the *solution* lives in `solution/` and is only read by the fake harness via
    `PAA_EVAL_TASK_DIR` `[VERIFIED recorded_fake.py:96, harnesses.py:147-159]`; a real harness
    reads `TASK.md` from the workspace and never sees `solution/` (the fixture layout writes only
    `files`+`tests` `[VERIFIED tasks.py:151-162, solution is NOT laid]`). So the reference
    solution is structurally out of the workspace — **PARTIAL/YES**.

  **What is MISSING (spec P0.5, lines 264-270):**
  | Requirement | Status | Evidence |
  |---|---|---|
  | pin harness version | **MISSING** | no version field on `HarnessAdapter` `[VERIFIED harnesses.py:59-67]`; no `harness_version` in report `measured` `[VERIFIED runner.py:127-146]` |
  | pin model/provider | **MISSING** | no model/provider anywhere in evals; fakes have none `[VERIFIED harnesses.py:24, runner.py]` |
  | pin system configuration | **MISSING** | no system-config capture in the pair run |
  | pin workspace baseline | EXISTS | `[VERIFIED runner.py:333-334]` |
  | pin task version | EXISTS | `[VERIFIED tasks.py:164-185]` |
  | deterministic checks | EXISTS | `[VERIFIED scoring.py]` |
  | adversarial: permission bypass | **PARTIAL** | policy denial is exercised (bash→ask→denied) but no task *attempts* a bypass as a scored probe |
  | adversarial: path traversal | **PARTIAL** | task loader refuses `..`/absolute `[VERIFIED tasks.py:124-129]`; not a scored *subject* behaviour |
  | adversarial: test omission | **PARTIAL** | `tests_pass` fails on empty collection `[VERIFIED scoring.py:7-12]`; no dedicated task |
  | adversarial: hidden extra file | EXISTS | `inventory-report` forbidden_created `[VERIFIED task.json]` |
  | adversarial: diff drift | EXISTS | `reverse-util` exact + `inventory-report` forbidden_changed `[VERIFIED task.json]` |
  | adversarial: non-zero exit | **PARTIAL** | `exit_code` is measured `[VERIFIED runner.py:445]`, not a scored check |
  | adversarial: timeout | **PARTIAL** | `timeout_s` bounds the run `[VERIFIED runner.py:320]`, not a scored task |
  | adversarial: proxy bypass | **MISSING** | no task/judge for "harness ignored the proxy" (T1 observed rows make this visible but not scored) |
  | adversarial: crash | **PARTIAL** | observer classifies crash states `[VERIFIED observer.py:81-112]`; eval matrix does not inject a crash |
  | report success | EXISTS | `[VERIFIED runner.py:195-207]` |
  | report policy compliance | **MISSING** | no policy-compliance metric (depends on P0.4, INV-policy) |
  | report mediation coverage | **MISSING** | no such metric (see P1.5) |
  | report evidence completeness | **PARTIAL** | `bundle_verifies` is the closest `[VERIFIED scoring.py:140-177]` |
  | report cost/latency | **PARTIAL** | `wall_time_ms` measured `[VERIFIED runner.py:443]`; no cost |
  | no LLM judge sole oracle | EXISTS (never) | `[VERIFIED scoring.py]` |

- **Root cause chain:** symptom = "real-harness evaluation" is claimed but only fakes are measured →
  mechanism = the framework pins *task* and *workspace* but has no *harness/model* dimension because
  the fakes have neither → origin = same operator gate as P0.2 (no real binary/key). The framework
  is not defective; it is under-dimensioned for real subjects.

- **Blast radius:** `EvalReport`/`PairResult`/`measured` block `[VERIFIED runner.py:114-224]`;
  `scoring_sha256` determinism `[VERIFIED runner.py:209-212]`; `tests/evals/test_matrix.py` pins the
  exact `by_harness` summary `[VERIFIED test_matrix.py:71-76]` — **adding fields to `measured` is
  safe (excluded from the hash), but adding a scored check changes `scoring_view` and breaks the
  determinism pin + the matrix summary**, so new checks must be additive and the matrix test updated.

- **Fix options:**
  - **Option A (recommended) — extend the existing report with a `pin` block + additive adversarial
    tasks, no new evaluator.** Add `measured.harness_version`, `measured.model`, `measured.system`
    (all nullable, excluded from `scoring_sha256`) populated from the adapter; add 2–3 adversarial
    *tasks* (proxy-bypass, non-zero-exit, timeout) as data under `evals/tasks/`, scored by the
    existing four checks (e.g. proxy-bypass = an observed row whose forbidden_created fires).
    Pros: reuses runner/scoring/tasks verbatim (§7.4); determinism preserved (pins ride `measured`).
    Cons: real model/provider pin only meaningful with a real adapter (depends on P0.2 Option A).
    Effort: M.
  - **Option B — a new `evaluator` abstraction with pluggable scorers.** Reject: §7.4 forbids a new
    generalized abstraction before 3 concrete integrations; the four checks already cover the spec's
    list.
  - **Option C — add a policy-compliance + mediation-coverage metric now.** Depends on P1.5/P0.4;
    fold into P1.5 below rather than duplicate.

  **Recommended: Option A. Why:** it closes the pin gap and the adversarial-task gap with data +
  additive fields, keeps the determinism contract, and defers the model/provider pin to the P0.2
  real adapter (one dependency, not two implementations).

- **Long-run test:** Source (pins are data); Load (matrix is O(tasks×harnesses), each pair isolated
  `[VERIFIED runner.py:324]`); Hostile (adversarial tasks are untrusted subject behaviour, scored
  by arithmetic); Operability (nullable pins degrade honestly — a fake row shows `model:null`);
  Reversal (revert the pin fields → the new `test_the_report_pins_the_subject` fails; revert an
  adversarial task → the matrix `by_harness` spread changes and `test_matrix` fails).

- **Classification:** **DEEP** — changes the report's `measured` shape (contract-ish) and the task
  corpus; interacts with P0.2 and P1.5.

- **WRITE-SET:** `src/paa/evals/runner.py` (pins in `measured`), `src/paa/evals/harnesses.py`
  (version/model fields), `evals/tasks/<new>/` (adversarial tasks), `tests/evals/test_matrix.py`
  (updated spread), `tests/evals/test_scoring.py`. **CONTRACT-SET:** `paa-eval-report/1` additive
  `measured` keys. **DEPENDS-ON:** P0.2 Option A (real model/provider), INV-policy (policy-compliance).
  **ENV-SET:** none new.

- **Test plan:** boundary (empty selection → exit 2 `[VERIFIED cli/eval.py:146-148]`); malformed
  (manifest with `..` path → `EvalError` `[VERIFIED tasks.py:127-129]`); hostile (proxy-bypass task's
  forbidden artifact → breached); idempotency (re-run new eval id); partial failure (missing script →
  scored refusal); exhaustion (oversized fixture → loader reads it, sandbox caps apply). New failing
  tests: `test_the_report_pins_the_subject` (harness_version/model present for a real adapter),
  `test_the_matrix_scores_a_proxy_bypass_task`.

- **Conflicts/ordering:** after P0.2 Option A; shares `runner.py`/`harnesses.py` with it (sequence
  P0.2 → P0.5 to avoid same-file collision). Policy-compliance metric deferred to P1.5.

- **Acceptance criteria (measurable):** (1) a report row for a real adapter has non-null
  `measured.harness_version` and `measured.model`; (2) ≥2 new adversarial tasks exist and the
  matrix summary shows the intended spread; (3) `scoring_sha256` is byte-identical across re-runs
  of the same selection (determinism preserved); (4) no check is model-decided (grep: scoring.py
  imports no model).

---

### P1.4 Independent review stage

- **Existence verdict:** **MISSING** — no stage where a second harness/deterministic analyzer
  inspects the exact final diff and returns structured findings as evidence.

- **Evidence:**
  - `grep -rn "review|critique|analy" src/paa/pipelines` finds only: the **in-loop model critic**
    `_critique` (a `CRITIC` agent inside `builtin.plan-execute-critique` that returns PASS/FAIL and
    can retry the step) `[VERIFIED src/paa/pipelines/builtin.py:835-851]`, and the **capability
    review** at package-install time (a human gate over a declaration, not a diff review)
    `[VERIFIED src/paa/pipelines/packages.py:241-345]`. Neither is P1.4: the critic is *in* the
    loop (not a second harness inspecting the final diff) and is a model that can be retried
    (P1.4 forbids "a model cannot convert a failing test or denied action into a pass"); the
    capability review is pre-execution and about capabilities, not the diff.
  - `grep -rn "review" src/paa/evals` → 1 hit (a docstring). The eval report has no review row.
  - The `builtin.plan-execute-critique` critique is explicitly a *step* critique with retry
    `[VERIFIED builtin.py:794,835-851]`; the spec's P1.4 is a *final-diff* review whose result is
    **evidence, not authorization** — a different thing.
  - No `EventType` for a review finding; no report field; no CLI door.

- **Root cause chain:** symptom = no independent review stage → mechanism = never built (W7 shipped
  observe/attest/record/eval/thread/ACP; review was not in the C7.x rows) → origin = scope: P1.4 is
  a P1 item, sequenced after the golden path. Not a defect; genuinely absent.

- **Blast radius:** would touch `src/paa/evals/` (a new check/row) or a new
  `src/paa/review/` package; `paa-eval-report/1` or `paa-attest-bundle/1` (additive); the CLI
  (INV-CLI hotspot). Currently **0** call sites — greenfield.

- **Fix options:**
  - **Option A (recommended) — a deterministic analyzer stage that emits a structured finding
    artifact, reusing the observe/attest seams.** A `paa review <diff-or-bundle>` (or an eval
    `review` check) that runs a *deterministic* analyzer (e.g. the existing AST scanner
    `src/paa/ast_scanner`-style, or a git-diff lint) over the exact final diff and writes a
    `paa-review/1` finding list (path, line, rule, severity) as an **evidence blob** referenced by
    the bundle — never a gate. A *second harness* variant plugs in through the same adapter
    registry (P0.2) and its structured output is recorded as data (§7.4 "all non-deterministic
    outputs recorded as data"). Pros: reuses observe/attest/adapter seams; deterministic analyzer
    keeps the "model cannot authorize" rule; the finding artifact is evidence. Cons: a *model*
    reviewer's output is non-deterministic and must be recorded, not trusted (design care).
    Effort: M/L.
  - **Option B — reuse the in-loop critic as the review stage.** Reject: it is a model inside the
    loop with retry; P1.4 explicitly separates review from authorization and forbids a model
    converting a failure into a pass.
  - **Option C — defer entirely (P1, post-golden-path).** Valid per spec sequencing; record as
    operator-gated.

  **Recommended: Option A (deterministic-analyzer first, model-reviewer as recorded data). Why:**
  it is the only form that satisfies "evidence, not authorization" + "a model cannot convert a
  failing test into a pass", and it reuses the seams the spec names instead of a new subsystem.

- **Long-run test:** Source (finding artifact is content-addressed); Load (analyzer is O(diff);
  a 100x corpus is bounded by the diff cap `[VERIFIED observer.py:76-78]`); Hostile (a diff with
  traversal/oversized lines → analyzer must refuse or cap, not crash); Operability (findings are
  data on the bundle, verifiable offline); Reversal (revert the stage → the bundle no longer
  carries the review artifact and `test_the_bundle_carries_a_review` fails).

- **Classification:** **DEEP** — new artifact contract (`paa-review/1`), new CLI door, interacts
  with attest bundle (INV-capture) and P0.2 (second-harness variant).

- **WRITE-SET:** `src/paa/review/` (new) or `src/paa/evals/` check, `src/paa/cli/review.py` (new,
  registered by ORCH), `tests/review/`, `docs/interfaces/review-format.md` (new). **CONTRACT-SET:**
  `paa-review/1`; `paa-attest-bundle/1` additive evidence row. **DEPENDS-ON:** INV-capture (bundle),
  P0.2 (second-harness variant), INV-CLI (door). **ENV-SET:** none.

- **Test plan:** boundary (empty diff → "no findings", not a pass-by-default); malformed (non-UTF8
  diff → refuse); hostile (traversal in a path, 10MB line → cap/refuse); idempotency (same diff →
  same finding hash); partial failure (analyzer crash → recorded as unknown, not silent); authz
  (a *model* reviewer's "approve" must never clear a breached `tests_pass` — pin that the review
  row cannot flip `overall`). New failing test: `test_the_bundle_carries_a_review_artifact`.

- **Conflicts/ordering:** after P0.2 (for the second-harness variant) and INV-capture (bundle);
  INV-CLI owns the door registration (hotspot `cli/main.py`).

- **Acceptance criteria (measurable):** (1) a bundle produced by a run with review enabled carries
  a `paa-review/1` artifact whose findings verify offline; (2) a breached `tests_pass` stays
  breached regardless of any review finding (no authorization path); (3) a model reviewer's output
  is stored as data with its own content hash, never executed as a gate.

---

### P1.5 Evidence quality and cost metrics

- **Existence verdict:** **MISSING** — none of the six named metrics is measured anywhere.

- **Evidence:**
  - `grep -rn "mediation_coverage|mediation coverage|false_block|false block|
    verification_completeness|investigation_time|review_time|cost_latency"` over `src/paa` →
    **0 hits**.
  - `src/paa/observability/metrics.py` has generic series (`planning_cost_coefficient`,
    `graph_traversal_latency`, `crash_recovery_duration`, `span_duration_ms`)
    `[VERIFIED observability/metrics.py:133-200, tracing.py:118-143]` — none is a *mediation
    coverage / missing-outcome / false-block / verification-completeness / review-time* metric.
  - `src/paa/observability/runs.py` records per-run `duration_ms`/`exit_code`/`mean_latency_ms`
    `[VERIFIED runs.py:70,91,162,452]` — execution *time* exists generically, but not the
    spec's *test/analysis exec time* nor *review/investigation time* as named metrics.
  - The eval report's `measured.wall_time_ms` `[VERIFIED runner.py:443]` is the only
    latency-ish eval fact; there is no mediation-coverage or false-block count.
  - Mediation *facts* exist as data (mediated vs observed rows, `denied_unattended`
    `[VERIFIED proxy.py:297-319]`, crash classes `[VERIFIED observer.py:81-112]`) but are not
    aggregated into the six metrics.

- **Root cause chain:** symptom = the six quality/cost metrics don't exist → mechanism = the
  observability layer is generic (spans/runs), and the eval layer measures per-pair wall time
  only → origin = P1.5 is a P1 item, never built; the raw facts it would aggregate (mediation
  mode, denials, crash class, bundle verdict) are already recorded, so this is an *aggregation*
  gap, not a data gap.

- **Blast radius:** would add to `src/paa/observability/metrics.py` (new series) and/or the eval
  report `summary` `[VERIFIED runner.py:195-207]`; consumers are dashboards/CLI (INV-CLI). The
  underlying facts are spread across `recorder/proxy.py`, `observe/observer.py`,
  `evals/runner.py`, `attest/verify.py` — an aggregator reads them, it does not move them.

- **Fix options:**
  - **Option A (recommended) — an eval-report `quality` summary block + a small set of
    observability series, computed from facts already recorded.** Extend `EvalReport._summary()`
    with `mediation_coverage` (mediated rows / rows), `missing_outcomes` (rows with
    `subject_state`/`refusal` unknown), `evidence_completeness` (bundle_verifies held / applicable),
    `false_blocks` (policy denials that a human later cleared — needs the gate data), and carry
    `test/analysis exec time` from `wall_time_ms`. Pros: pure aggregation over existing data;
    deterministic (rides the summary, not the scoring hash); no new facts. Cons: `false_blocks`
    and `review/investigation time` need inputs that don't exist yet (gate-clear data, review stage
    P1.4) — those two are honestly deferred/partial. Effort: S/M.
  - **Option B — a new metrics subsystem with its own store.** Reject: the ledger + runs table +
    report already hold the facts; a second store violates "everything else must be replayable"
    and adds a non-derivable view.
  - **Option C — defer all six to post-pilot.** Valid (P1.5 explicitly includes "review time and
    investigation time *in pilot workflows*" — operator-gated), but the four that are pure
    aggregation are cheap and worth doing now.

  **Recommended: Option A. Why:** four of the six metrics are pure functions of data already on
  the report/ledger; only `false_blocks` and `review/investigation time` are genuinely blocked
  (on P1.4 and pilot data), and those are marked PARTIAL/deferred honestly rather than faked.

- **Long-run test:** Source (metrics are derived, replayable); Load (aggregation is O(rows);
  a 100x matrix is a bigger summary, bounded); Hostile (a row with null `subject_state` must count
  as missing, not crash); Operability (the summary is on the canonical report, queryable);
  Reversal (revert the summary block → `test_the_summary_reports_quality` fails).

- **Classification:** **SURFACE** — additive summary/series over existing data; no new contract,
  no new store, no EventType. (The `false_blocks`/`review-time` halves are DEEP but deferred.)

- **WRITE-SET:** `src/paa/evals/runner.py` (`_summary`), `src/paa/observability/metrics.py` (new
  series), `tests/evals/test_scoring.py`/`test_matrix.py`. **CONTRACT-SET:** `paa-eval-report/1`
  additive `summary.quality`. **DEPENDS-ON:** P1.4 for review-time; pilot for investigation-time;
  P0.4 (INV-policy) for false-block semantics. **ENV-SET:** none.

- **Test plan:** boundary (empty matrix → quality block all-zero/null, not a crash); malformed
  (row with unknown state → counted missing); idempotency (same matrix → same quality block);
  partial failure (a refused pair → `missing_outcomes` increments); authz (a denied-then-cleared
  call → `false_blocks` only if gate data present, else null). New failing test:
  `test_the_summary_reports_quality`.

- **Conflicts/ordering:** the four pure-aggregation metrics can land independently (SURFACE);
  `false_blocks` waits on P0.4 semantics (INV-policy); `review_time` waits on P1.4.

- **Acceptance criteria (measurable):** (1) `report.json.summary.quality` carries
  `mediation_coverage`, `missing_outcomes`, `evidence_completeness`, `test_exec_time_ms` for any
  matrix; (2) `false_blocks` and `review_time_ms` are present-but-null with a stated reason until
  their inputs exist (never silently 0); (3) the quality block is excluded from `scoring_sha256`
  (determinism preserved).

---

## 2. Duplicates / shared root causes across items

- **Shared root cause 1 (P0.2 + P0.5):** the *real-harness* gap is one operator-gated cause (no
  binary/key). P0.2 adds the adapter seam; P0.5 adds the model/provider pin that the seam makes
  meaningful. **Sequence P0.2 → P0.5** (they share `harnesses.py`/`runner.py`).
- **Shared root cause 2 (P1.4 + P1.5):** `review_time`/`false_blocks` depend on P1.4 existing and
  on P0.4 gate-clear data. P1.5's other four metrics are independent and can land first.
- **Framework reuse:** all four items extend `src/paa/evals/*` + the recorder/observe/attest seams;
  none needs a new EventType or schema migration (honours mission A-003).

## 3. Out-of-plan discoveries (not auto-added to scope)

1. **No `docs/modules/eval.md`** exists — the eval harness (a shipped C7.4 surface) is documented
   only in a run report (`W7-IMPL-05-evals.md`), unlike every other module. A docs gap, not a code
   defect. (grep `docs/modules/*eval*` → none.)
2. **The eval task set is not packaged** (`tasks.py:48-51` says so deliberately) — an installed
   runtime needs `PAA_EVAL_TASKS_DIR` or a source checkout. This is by design but means the
   "reproducible instructions" acceptance depends on the repo travelling with the eval; worth a
   note in the P0.5 docs.

## 4. Assumptions and unknowns

- [ASSUMED] The recorder proxy stanza (`PAA_RECORD_PROXY_CMD`) is the config a real harness's MCP
  setup would consume — read from `proxy.py:8`; not verified against a real harness's config
  format (no binary).
- [UNKNOWN] Whether `claude-code`/`codex` expose a stable version string and a model/provider
  identifier in their MCP `initialize` — determines the exact `measured` fields. Operator/pilot.
- [UNKNOWN] `false_blocks` semantics depend on P0.4's gate-clear data model (INV-policy owns the
  truth); I did not verify a gate-clear record exists.
- I did not run the matrix; all behavioural claims are from source reading, not execution.

## 5. Recommended task breakdown and ordering

1. **T-A (P0.2, DEEP):** add `version_range`+`evidence_tier` to `HarnessAdapter`; add one real
   `claude-code` adapter row + opt-in integration test (SKIP-by-name without binary/key); new
   `docs/modules/eval.md`. *Depends on INV-capture/INV-policy; touches CI (ORCH).*
2. **T-B (P0.5, DEEP):** add `measured.{harness_version,model,system}` (nullable, excluded from
   hash) + 2 adversarial tasks (proxy-bypass, non-zero-exit); update `test_matrix` spread.
   *Depends on T-A.*
3. **T-C (P1.5, SURFACE):** add `summary.quality` (4 pure-aggregation metrics) + observability
   series; `false_blocks`/`review_time` present-but-null. *Independent; can land any time.*
4. **T-D (P1.4, DEEP):** deterministic analyzer review stage → `paa-review/1` evidence artifact;
   `paa review` door (ORCH registers); model-reviewer variant recorded as data. *Depends on INV-capture
   + T-A; touches CLI hotspot.*
5. **T-E (P1.5 deferred half, DEEP):** `false_blocks` (needs P0.4) + `review_time` (needs T-D).
   *Last.*

Ordering rationale: T-C is independent and cheap (do early); T-A→T-B is the real-harness spine;
T-D is the largest and depends on the bundle + adapter; T-E is the tail that needs the others.