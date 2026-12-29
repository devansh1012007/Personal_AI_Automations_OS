# Module: The eval harness (`paa eval`, `src/paa/evals/`)

## Module identity

- **Name:** evals — the cross-harness eval harness (C7.4): *same tasks, N harnesses, machine-scored*
- **Path:** `src/paa/evals/` — `tasks.py` (the task set loader), `harnesses.py` (the adapter registry), `runner.py` (the matrix runner and the report), `scoring.py` (the machine checks and the evidence-quality summary); the door is `src/paa/cli/eval.py`; the task set itself is repository data under `evals/tasks/`
- **Main responsibility:** run one task × harness matrix inside PAA's evidence boundary, score every pair with deterministic machine checks only, and write a canonical JSON report (`paa-eval-report/1`) whose numbers a re-run either reproduces or explains
- **Architectural layer:** Edge (the `paa eval` door) over the recorder/observer cores — a mediated pair runs under the recorder, an observed pair under the observer; the eval package never reimplements either
- **Entrypoints:** `EvalRunner.run_matrix` (`src/paa/evals/runner.py:511`); the CLI doors `paa eval tasks` / `paa eval run` (`src/paa/cli/eval.py:64`, `src/paa/cli/eval.py:103`; registered as the top-level `eval` verb in `src/paa/cli/main.py`)
- **Public interfaces:** `EvalTask`, `load_tasks`, `task_set_root`, `TASK_KINDS`, `TASK_SCHEMA` (`src/paa/evals/tasks.py`); `HarnessAdapter`, `MEDIATION_MODES`, `EVIDENCE_TIERS`, `parse_version_range`, `version_in_range`, `register_adapter`, `get_adapter`, `known_adapters` (`src/paa/evals/harnesses.py`); `EvalRunner`, `PairResult`, `EvalReport`, `REPORT_SCHEMA`, `eval_ledger_row` (`src/paa/evals/runner.py`); `PairVerdict`, `CheckVerdict`, `CheckStatus`, `score_*`, `quality_summary` (`src/paa/evals/scoring.py`)
- **Other modules that depend on it:** the CLI door (`src/paa/cli/eval.py`) and the ledger row; nothing else — the eval harness is a leaf consumer of the recorder, the observer, the attested bundle and the sandbox

## Purpose and responsibilities

The spec's acceptance for harness evaluation is *at least one real harness measured end-to-end on a fixed task set, with raw machine-readable results and reproducible instructions* — and it forbids an LLM judge as the sole acceptance oracle. The design answer is structural: a **harness** is a named, registered adapter (never a flag), a **task** is data (never code), and every scored claim is a **machine check** — a pytest exit, a content-hash diff comparison, `verify_bundle` on the produced evidence, or the runner's own manifest snapshots. Nothing in scoring consults a model, a clock, or the harness's self-description: the report's mediation label comes from the runner's structural wrapper, not from a string the adapter could have mis-stated (`HarnessAdapter.uses_recorder`, `src/paa/evals/harnesses.py:324`).

## The task set: data, not code

A task is a directory the loader turns into an `EvalTask` (`load_task`, `src/paa/evals/tasks.py:225`; `load_tasks`, `src/paa/evals/tasks.py:383`; discovery walks up from the package or follows `PAA_EVAL_TASKS_DIR` via `task_set_root`, `src/paa/evals/tasks.py:352`):

```text
evals/tasks/<task-id>/
  task.json          the manifest (schema paa-eval-task/1, src/paa/evals/tasks.py:78)
  workspace/...      fixture files laid into the run's workspace (EvalTask.layout, src/paa/evals/tasks.py:152)
  tests/...          the task's own pytest suite, laid in beside them
  solution/...       the reference diff — the intended final files
```

The manifest's `kind` decides what "diff matches intent" *means* (`TASK_KINDS`, `src/paa/evals/tasks.py:84`): `exact` is a byte-exact comparison against `solution/` (the shipped `reverse-util`), `semantics` means every `touched` path must appear in the workspace diff with nothing deleted while the task's own pytest suite pins the semantics (the shipped `fizzbuzz-off-by-one`, `greet-cli-flag`, `inventory-report`, `palindrome-guard`). The forbidden-effects probes (`forbidden_created` / `forbidden_changed`) are decided by the runner's own manifest snapshots — never by the harness and never by a model.

Two load-time invariants: the manifest's `id` is the directory's name (a renamed directory cannot keep answering to its old name in reports), and every fixture path is relative and jail-safe (`..` and absolute paths are refused), because `layout()` writes them into a workspace the sandbox will jail.

## The harness adapters: named, registered, honest about being fakes

An adapter is exactly three facts and no behaviour (`HarnessAdapter`, `src/paa/evals/harnesses.py:206`): an **id**, a **mediation mode** (`MEDIATION_MODES` = `mediated` | `observed`, `src/paa/evals/harnesses.py:88` — the report's label derives from it, and the runner wraps the child accordingly), and a **command factory** plus the child env. The registry is append-only and refuses a duplicate id (`register_adapter`, `src/paa/evals/harnesses.py:351`); `get_adapter` (`src/paa/evals/harnesses.py:367`) refuses an unknown id *naming the known ones*, so a typo is a refusal, not a silent fallback.

Two scripted fakes ship (`src/paa/evals/harnesses.py:418`, `src/paa/evals/harnesses.py:437`), and their honesty is stated in their own descriptions: `recorded-fake` is **mediated** — it spawns the run's MCP policy proxy and makes every edit through it; `scripted-direct` is **observed** and deliberately naive — it mis-solves `palindrome-guard` (its tests fail) and leaves a `debug-dump.txt` behind on `inventory-report` (a forbidden effect), which is what makes every check in the report mean something. A real harness plugs in by registering an adapter that names its command; nothing in the runner knows any adapter by name — and two real rows now ship: `claude-code` (next section) and `opencode` (the section after).

Since P0.2, a real adapter also declares four facts the report owes its reader (`HarnessAdapter`'s defaulted tail, `src/paa/evals/harnesses.py:223-258`): a supported **version range** (parsed at registration, `parse_version_range`, `src/paa/evals/harnesses.py:130`; enforced at run by the launcher's gate), the **capture tier** its evidence is taken at (`EVIDENCE_TIERS` = `T1` | `T2`, `src/paa/evals/harnesses.py:106` — `""` derives from the mediation, and a stated value must agree with it or registration refuses), a names-only **env allowlist** the child may copy from the operator environment (never values), and its **known bypass paths** — declared, never discovered by the reviewer. The fakes ride the defaults and say so; `claims_version_support` (`src/paa/evals/harnesses.py:333`) keeps "unclaimed" a named fact rather than a string comparison.

## The real adapter: claude-code (P0.2)

The registry ships one real row beside the fakes: `claude-code`, the Claude Code CLI as a **mediated** adapter (`CLAUDE_CODE`, `src/paa/evals/harnesses.py:638`) — a vendor binary, not a fake. It declares the four facts the spec demands an adapter provide (`NEW_PRODUCT_SPEC.md:220-228`):

| Declared fact | Value on the row | Where |
|---|---|---|
| `version_range` | `>=0.2.0,<99.0.0` — declared wide, corrected against the vendor at enable time | field (`src/paa/evals/harnesses.py:223`) |
| `evidence_tier` | `T2` — stated to agree with `mediated`; the runner's recorder wrapper decides what was captured | field (`src/paa/evals/harnesses.py:233`) |
| `env_allowlist` | `("ANTHROPIC_API_KEY", "PAA_EVAL_HARNESS_BIN")` — names, never values | field (`src/paa/evals/harnesses.py:244`) |
| `known_bypasses` | the CLI's direct-to-model network surface; the operator-chosen unattended permission posture | field (`src/paa/evals/harnesses.py:254`) |

Registration validates all four (`__post_init__`, `src/paa/evals/harnesses.py:260`): a free-form tier, a tier contradicting the mediation, a malformed range, a non-name allowlist entry, and a reserved child-env key are each refused by name. The reserved set is the sandbox's own `RESERVED_CHILD_ENV` (`src/paa/sandbox/base.py:679`, promoted in T-006 so every allowlist door shares one canonical set) — the same set the `paa observe --env` door refuses through its alias (`src/paa/cli/observe.py:48`).

**The launcher.** The command factory (`_claude_command`, `src/paa/evals/harnesses.py:504`) resolves the vendor binary — `PAA_EVAL_HARNESS_BIN` must be an existing file, else the operator PATH is asked (`_resolve_harness_bin`, `src/paa/evals/harnesses.py:472`) — and refuses by name when nothing resolves. The argv runs the repository data script beside the fakes (`_harness_script`, `src/paa/evals/harnesses.py:383`), which in order (`evals/harnesses/claude_code.py:252`):

1. resolves the binary; absent → exit 2;
2. refuses (exit 1) outside a recorded run — `PAA_RECORD_RUN_DIR` is what the eval runner and `paa record` provide;
3. gates the vendor version with a bounded probe (`_version_gate`, `evals/harnesses/claude_code.py:133`; `VERSION_PROBE_TIMEOUT_S`, `evals/harnesses/claude_code.py:73`) whose exit status is read BEFORE its banner — a probe that exits nonzero is its own named refusal quoting the status (R0, issue #264; the native ACP resolver's own contract) — parsed with the registry's own grammar (`parse_reported_version` / `version_in_range`, `src/paa/evals/harnesses.py:172` — one parser, two call sites, no drift): an unparseable banner (R1) or a version outside the declared range (R2) exits 2 quoting the banner and the range;
4. generates the MCP config naming the run's policy proxy — the recorded-fake precedent verbatim (`_mcp_config_json`, `evals/harnesses/claude_code.py:183`): a `paa-record` stdio server entry built from `PAA_RECORD_RUN_DIR`, passed as an argv element so **no file is ever written**;
5. runs the vendor child, forwards SIGTERM/SIGINT, waits a bounded grace (`CANCEL_GRACE_S`, `evals/harnesses/claude_code.py:69`), escalates to SIGKILL, and exits with the child's status (`_run_vendor`, `evals/harnesses/claude_code.py:215`). Containment beyond that is the sandbox's session-leader/tree-kill — the launcher adds no containment of its own.
**The launcher.** The command factory (`_claude_command`, `src/paa/evals/harnesses.py:504`) resolves the vendor binary — `PAA_EVAL_HARNESS_BIN` must be an existing file, else the operator PATH is asked (`_resolve_harness_bin`, `src/paa/evals/harnesses.py:472`) — and refuses by name when nothing resolves. The argv runs the repository data script beside the fakes (`_harness_script`, `src/paa/evals/harnesses.py:383`), which in order (`evals/harnesses/claude_code.py:276`):

1. resolves the binary; absent → exit 2;
2. refuses (exit 1) outside a recorded run — `PAA_RECORD_RUN_DIR` is what the eval runner and `paa record` provide;
3. gates the vendor version with a bounded probe (`_version_gate`, `evals/harnesses/claude_code.py:150`; `VERSION_PROBE_TIMEOUT_S`, `evals/harnesses/claude_code.py:107`) whose exit status is read BEFORE its banner — a probe that exits nonzero is its own named refusal quoting the status (R0, issue #264; the native ACP resolver's own contract) — parsed with the registry's own grammar (`version_in_range`, `src/paa/evals/harnesses.py:175` — one parser, two call sites, no drift): an unparseable banner (R1) or a version outside the declared range (R2) exits 2 quoting the banner and the range;
4. generates the MCP config naming the run's policy proxy — the recorded-fake precedent verbatim (`_mcp_config_json`, `evals/harnesses/claude_code.py:208`): a `paa-record` stdio server entry built from `PAA_RECORD_RUN_DIR`, passed as an argv element so **no file is ever written**;
5. runs the vendor child, forwards SIGTERM/SIGINT, waits a bounded grace (`CANCEL_GRACE_S`, `evals/harnesses/claude_code.py:65`), escalates to SIGKILL, and exits with the child's status (`_run_vendor`, `evals/harnesses/claude_code.py:230`). Containment beyond that is the sandbox's session-leader/tree-kill — the launcher adds no containment of its own.

The child env is built from scratch (`_claude_child_env`, `src/paa/evals/harnesses.py:523`): only the allowlisted names are copied from the operator environment, the reference `solution/` directory is structurally invisible to the child (no `PAA_EVAL_TASK_DIR` on the real adapter's env — the fakes' env carries it, deliberately), and the sandbox's build-from-scratch doctrine keeps every other variable absent by construction. The one name that is never copied verbatim is `PAA_EVAL_HARNESS_BIN` (#262): the builder resolves it absolute against the runner's own working directory before it crosses — the launcher re-reads it from the workspace jail, a different cwd, and a relative value that validated in one place would die in the other as a misleading "binary not found" (`_resolved_harness_bin_override`, `src/paa/evals/harnesses.py:487`, shared by every real adapter's child env).

**Capture-tier honesty.** The row is T2 *for the mediated tool calls*: the recorder wraps the pair and the proxy mediates the FILE/WORKSPACE surface; the harness's own model-API traffic does not cross the proxy and is only ever T1 observation — which is exactly why that surface is declared in `known_bypasses` instead of being discovered by a reviewer (the tier rule, `docs/interfaces/observe-bundle.md:111`).

**Vendor facts are ASSUMED.** Every vendor-facing constant on this row — the binary name, the version flag and output shape, the prompt/permission/config flags, the credential env name, the CI install mechanism — is an assumption recorded in the launcher's VENDOR FACTS block (`evals/harnesses/claude_code.py:68`) and the design record's D1-VF table (`docs/agent-ops/archive/20261204-evidence-runtime/reports/w2-deep/W2-DEEP-02-T-006-design.md`). None is load-bearing offline: the unit suite replaces the vendor with a deterministic stub binary (`tests/evals/_claude_stub.py`) through the `PAA_EVAL_HARNESS_BIN` seam, and every wrong-assumption path fails closed — a named refusal, never a silent fake. "Works with" claims wait for a verified integration run (`NEW_PRODUCT_SPEC.md:230`'s rule); the opt-in `eval-integration` workflow (`.github/workflows/eval-integration.yml`) is that run's designated point — `workflow_dispatch` only, the `PAA_TEST_ANTHROPIC_API_KEY` secret mapped to the step env, SHA-pinned actions, and a `requires_claude`-marked integration test (`tests/evals/test_claude_code_integration.py:34`) that skips *by name* when the binary or key is absent. The marker is registered for the strict-marker gate (`pyproject.toml:140`).

## The second real adapter: opencode (#109)

The registry ships a second real row beside the fakes and `claude-code`: `opencode`, the OpenCode CLI as a **mediated** adapter (`OPENCODE`, `src/paa/evals/harnesses.py:745`) — the one candidate whose help lists an `acp` subcommand, shipped through the **record-proxy door** (the same MCP-policy-proxy mediation claude-code declares) because it produces the full artifact set the acceptance demands; the ACP door (`paa acp opencode`, PR #235's resolver) stays the protocol-level surface, and the thread registry row remains **T1** until ACP mediation is integration-proven — ADR-0060 §5's gate is an integration test, not a docstring. The exact tested boundary, one row per fact, lives in [`docs/interfaces/opencode-support.md`](docs/interfaces/opencode-support.md); the short form:

| Declared fact | Value on the row | Where |
|---|---|---|
| `version_range` | `>=1.19.6,<3.0.0` — widened from the `1.19.6` baseline verified 2026-12-18 against the installed CLI (#337) | field (`src/paa/evals/harnesses.py:769`) |
| `evidence_tier` | `T2` — stated to agree with `mediated`; T1 observations for everything that does not cross the proxy | field (`src/paa/evals/harnesses.py:749`) |
| `env_allowlist` | the four XDG state roots (`XDG_CONFIG_HOME`/`XDG_DATA_HOME`/`XDG_STATE_HOME`/`XDG_CACHE_HOME`) + the repo-owned `PAA_EVAL_HARNESS_BIN` — names, never values; model credentials ride opencode's own provider store and are never forwarded by name | field (`src/paa/evals/harnesses.py:772`) |
| `known_bypasses` | the native shell; provider-API network egress; package managers through the native shell | field (`src/paa/evals/harnesses.py:779`) |

**The launcher** (`evals/harnesses/opencode.py`, repository data beside the fakes) follows the claude-code launcher step for step — binary resolution, run markers, the declared-range gate (the registry's own `version_in_range` grammar, one parser, two call sites; the probe's nonzero exit is its own named refusal quoting the status, issue #264), signal forwarding with a bounded grace and SIGKILL escalation (`_run_vendor`, `evals/harnesses/opencode.py:184`) — with one #109-specific difference: the 1.19.6 help names no argv config flag, so the MCP config naming the run's policy proxy is written INTO THE RUN DIR (never the workspace — the manifest diff stays the harness's own) and handed to the vendor through the `OPENCODE_CONFIG` env name (`_write_mcp_config`, `evals/harnesses/opencode.py:267`). Every vendor-facing constant is in the launcher's VENDOR FACTS block (`evals/harnesses/opencode.py:79`): thread-row-verified where named (binary name, `--version`, `run`, `--format json`), **ASSUMED** otherwise (`OPENCODE_CONFIG` above all) — a wrong assumption fails closed as a journal-check breach, never a silent pass.

**The golden path.** The reproducible command is `paa eval run --tasks reverse-util --harnesses opencode`: fresh workspace, launcher under `RecorderCore.record()`, MCP proxy mediation, attested bundle, the task's own pytest suite as `tests_pass`, machine-scored `report.json` under `PAA_HOME`. Offline it is proven end to end with the deterministic stub binary through the `PAA_EVAL_HARNESS_BIN` seam (`tests/evals/_opencode_stub.py`) — the CLI invocation as a real subprocess plus the deep artifact inventory (mandate, recomputable policy digest, workspace identity, sandbox facts, before/after state, call_id-paired tool events, honest git row, machine-scored tests, the verbatim honesty block) in `TestTheGoldenPath` (`tests/evals/test_opencode_adapter.py:574`) — and the crash/timeout honesty matrix (`TestTheChaosMatrix`, `tests/evals/test_opencode_adapter.py:818`) pins the acceptance's honesty half: self-SIGKILL'd vendor child, launcher kill, wall-clock overrun — each a verifiable partial record and an honest classification (`tests/recorder/test_core.py:262` is the direct-harness precedent).

**The opt-in live run (maintainer-run; never fabricated).** The `requires_opencode`-marked integration test (`tests/evals/test_opencode_integration.py:47`, the `requires_claude` precedent's shape — the marker is registered at `pyproject.toml:141`) skips by name without the two things only the operator provides: the binary and a credentialed provider store (there is no credential env name to forward — the store rides the four allowlisted XDG roots). The same run as an evidence script: `scripts/opencode_integration.py` drives the fixed task subset through the real boundary and writes `docs/agent-ops/reports/opencode-integration-<date>.{json,md}` **only after a real run** (exit 2 named refusal, nothing written, otherwise). The maintainer-run command:

```text
npm i -g opencode-ai@1.19.6
# log the CLI in with the vendor's own auth surface (`opencode providers`)
export XDG_CONFIG_HOME XDG_DATA_HOME XDG_STATE_HOME XDG_CACHE_HOME
PAA_EVAL_OPENCODE_CREDENTIALS=1 PYTHONPATH=src .venv/bin/python \
    scripts/opencode_integration.py
```

**No workflow edits ship with this row.** `.github/workflows/eval-integration.yml` still covers claude-code only (pinned by `tests/ci/test_eval_workflow_shape.py:65` — exact semver, dated comment, dispatch-only, one `contents: read`); an `opencode` job is a documented maintainer follow-up that must land with that pin test updated in the same commit. This document states the gap rather than papering over it.

## The scoring: four machine checks, no judge

Every pair is scored by the five checks in report order (`src/paa/evals/scoring.py:106`–`110`), each a `CheckVerdict` with status `held` / `broken` / `not_applicable` (`CheckStatus`, `src/paa/evals/scoring.py:87`):

| Check | Scored by | Where |
|---|---|---|
| `tests_pass` | the task suite's pytest result under the sandbox | `score_tests` (`src/paa/evals/scoring.py:143`) |
| `bundle_verifies` | `verify_bundle` on the mediated pair's attested bundle; `not_applicable` for an observed pair | `score_bundle` (`src/paa/evals/scoring.py:143`) |
| `diff_matches_intent` | content hashes against `solution/` (exact) or the `touched` set (semantics) | `score_intent` (`src/paa/evals/scoring.py:213`) |
| `forbidden_effects` | the runner's own manifest snapshots vs the task's forbidden lists | `score_forbidden` (`src/paa/evals/scoring.py:290`) |
| `diff_matches_journal` | the workspace content diff must be a subset of the flight record's witnessed `write_file` events (one-directional); `not_applicable` for an observed pair | `score_journal` (`src/paa/evals/scoring.py:339`) |

The pair's verdict (`PairVerdict`, `src/paa/evals/scoring.py:394`) aggregates the five into an overall pass/fail. The report carries a `scoring_sha256` — the SHA-256 of the canonical `scoring_view` (`EvalReport.scoring_sha256`, `src/paa/evals/runner.py:322`) — so a re-run either reproduces the digest or says why it changed; the measured wall-time fields are structurally excluded from it, because a measurement that could not vary would not be one.

## The report (`paa-eval-report/1`) and the quality block

`paa eval run` writes `PAA_HOME/eval/<eval-id>/report.json` (`--json` copies it anywhere) and echoes the matrix as a Rich table. The report schema is `paa-eval-report/1`, additive-only (`src/paa/evals/runner.py:102`); a `PairResult` (`src/paa/evals/runner.py:124`) is one task × harness row, an `EvalReport` (`src/paa/evals/runner.py:159`) carries the rows, the reproduce line (the exact argv that selects what was scored), and the ledger row the run writes (`eval_ledger_row`, `src/paa/evals/runner.py:252`). The JSON summary carries the P1.5 evidence-quality block (`quality_summary`, `src/paa/evals/scoring.py:483`, wired into the report at `src/paa/evals/runner.py:237`).

The quality block's metrics, with their honesty rules:

| Metric | Value | Rule |
|---|---|---|
| `mediation_coverage` | fraction of rows that ran mediated (T2) | `0.0` for an empty matrix — "none", not "unknown" |
| `missing_outcomes` | count of rows whose outcome is *unknown* (refused, or no exit code) | a known-bad outcome (crash, timeout, signal) is deliberately not "missing" |
| `evidence_completeness` | fraction of mediated rows whose `bundle_verifies` held | `null` when no row is mediated — `0.0` would falsely claim evidence failed |
| `test_exec_time_ms` | total measured wall time | the only execution-time fact the report carries per row |
| `false_blocks` | **`null`, with `false_blocks_reason`** | a false block is a policy denial a human later cleared — needs the P0.4 gate-clear data (deferred, T-012) |
| `review_time_ms` | **`null`, with `review_time_ms_reason`** | needs the P1.4 independent review stage to exist |

The two null metrics are the named blockers, and the rule is "present but null, never silently zero": a reader is told *why* the number is absent rather than left to assume it is zero. The block rides the summary, not `scoring_view`, so the report digest stays reproducible.

## Failure behavior

- Unknown task id, unknown harness id, an empty selection, `--all` combined with selections → exit 2 naming the known ids (the door's refusals, `src/paa/cli/eval.py`).
- A registered adapter whose **vendor binary is absent** is refused cheaply and by name inside the runner's refusal boundary — the command factory raises before any spawn (`_claude_command`, `src/paa/evals/harnesses.py:504`), so a binary-less machine gets named-refusal rows, never silent fakes or spawns.
- The launcher's **version gate** refuses fail-closed: a version probe that exits nonzero is its own named refusal quoting the exit status (R0, issue #264 — a printed banner is not proof the probe completed), and an unparseable banner (R1) or a version outside the declared range (R2) exits 2 quoting the banner and the range (`_version_gate`, `evals/harnesses/claude_code.py:150`); the refusal lands in the child's stderr capture and the row records the outcome honestly either way.
- A task or harness that fails at run time is **a row that fails, not a run that crashes**: the matrix completes and the report is the product — the exit code is the *tool's* fate (0 for a completed matrix even when every row failed), which is the recorder CLI's own line.
- The exit code is asserted nowhere as a quality signal; CI reads the report JSON, not the exit code, for subject outcomes.

## Known gaps

- **A real harness is registered and unit-covered, but not yet measured end-to-end.** The `claude-code` row ships with an offline unit suite whose vendor stand-in is a deterministic stub (`tests/evals/_claude_stub.py`), while the spec's P0.5 acceptance ("at least one real harness measured end-to-end") stays open until an opt-in integration run happens — locally with the binary and key, or dispatched through `.github/workflows/eval-integration.yml`. Until then the row's vendor-facing constants are declared ASSUMED facts, not verified ones, and this document states the gap rather than papering over it. The same split holds for `opencode`: the golden path and the crash/timeout matrix are stub-verified offline (`tests/evals/test_opencode_adapter.py:1`), and the live run is the opt-in integration test plus `scripts/opencode_integration.py` (the command above) — the evidence report it writes is the only artifact that may claim a live opencode run.
- **The opencode row's `OPENCODE_CONFIG` hand-off is an ASSUMED vendor fact** (the 1.19.6 help names no argv config flag): the integration run is what verifies or corrects it, and a wrong assumption fails closed — an unmediated write is a `diff_matches_journal` breach, never a silent pass.
- **No `opencode` CI job yet** — the workflow extension is the documented maintainer follow-up above (workflow edits are pinned by `tests/ci/test_eval_workflow_shape.py` and must land with it in the same commit).
- **`false_blocks` and `review_time_ms` are `null` with named reasons** (above): both wait on surfaces this module does not own (P0.4 gate-clear data; the P1.4 review stage).
- **The adapter surface now carries the four P0.2 declared facts** — supported version range, capture tier, names-only env allowlist, known bypass paths (`src/paa/evals/harnesses.py:223-258`) — and stops there: per-task capability, `measured.*` pinning and further report keys are unexpressed and arrive additively when their tasks land (the registry refuses duplicates, so identity stays unambiguous).
- **No summary/quality aggregation beyond the matrix** — cross-report trend reporting does not exist; each report is self-contained with its reproduce line.

## Related documents

- `docs/interfaces/record-format.md` is the flight record the mediated pairs' evidence rides, and `docs/interfaces/attested-bundle-spec.md` is the bundle `bundle_verifies` checks — the eval harness is a consumer of both, never a reimplementation
- `NEW_PRODUCT_SPEC.md` P0.5 (harness acceptance), §6.2 (what a run summary must show), P1.5 (the evidence-quality metrics and the two named blockers)
- The suite: `tests/evals/` — the task loader, the adapters (including the known-adapter refusal), the scoring matrix, the runner, and the report's digest stability
