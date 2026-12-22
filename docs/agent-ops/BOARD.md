# PAA coordination board

Moved verbatim from AGENTS.md “Live work state” (566-918) on 2026-12-15; an old AGENTS.md:NNN board citation maps to BOARD.md:NNN−561 (this file's 4-line preamble shifts the investigation's −564 sketch by 3); verify by reading, per the house rule.

## Live work state — the coordination board

**Who writes here:** the orchestrator agent and every subagent working in this tree.
Update your row in place when you start, and again when you finish; a row that says
"verified" must name its evidence (command + result). Rows for finished work move to
the archive at the bottom. Keep prose out — this is a register, not a report.

### Environment (this development sandbox)

- Repo: `/home/z/my-project/Personal_AI_Automations_OS`, branch `main` @ f4777d7
  at this snapshot; **current main is 6eb89d0c (PR #72 + PR #77 merged
  2026-12-21; that head's CI is unverified from this sandbox — the verified
  statement is for 35783ab6, the PR #70 interop platform campaign merge,
  verified 2026-12-21: evidence, per the 20261221-completion mission's B1 record
  at docs/agent-ops/20261221-completion/00-mission.md:11: the full `ci` run on
  main for 35783ab6 completed success 2026-12-21T11:36:44Z,
  `bundle-verify-required` success on main after the merge (multiple runs,
  latest 12:50:27Z), and PR #70's checks green at final head ec78ab40 — gate
  minimal/dev/all, coverage floor 84, status, packaging, pip-audit, embed
  separation, ChatApp lifecycle, bundle-verify — with `bundle-verify (trusted)`
  skipping by design in untrusted contexts; no `gh` CLI in this sandbox, so the
  GitHub-side facts are the orchestrator's B1 record)** — the rows
  below were captured at the PR #18 campaign close-out merge and later closes
  (PRs #19–#45) are recorded in the archive sections and in
  `docs/audit/remediation/progress.md`. The sandbox was
  recycled again before this docs update — the first update pass's working tree
  was lost unpushed; its patch survived in `download/docs-update-backup/` and is
  applied here (the register discipline earning its keep again). The venv is
  repo-local `.venv/` (Python 3.12.16), rebuilt with the documented setup
  (`uv venv --python 3.12` + `uv pip install -e ".[dev]"`) — the documented dev
  shape (dev resolves `paa[api]`/`paa[s3]`/`paa[attest]`/`paa[tui]`;
  vector/graph/embeddings and the postgres driver stay uninstalled — their
  suites skip by name for exactly that, 76 dependency skips in tests/storage
  alone; an earlier rebuild of the same shape also lived outside the repo at
  `/home/z/my-project/venvs/paa`). pytest 9.2.0 / mypy 2.5.0 / ruff 0.17.8
  (re-measured 2026-12-21: `--version` on the repo-local venv; uv.lock holds
  mypy 2.4.1 / ruff 0.17.7 and the dev extra carries the floors ruff>=0.14 /
  mypy>=1.13, so CI installs the gate tooling from those floors, not from this
  venv's exact versions). No service containers this session:
  `scripts/test-env.sh` was not brought up, so server-gated suites skip by
  design; CI's gate (all) job is the authority for those paths.
- Current checkout (verified 2026-12-21): `/home/z/my-project/paa` on branch
  `ops/20261221-completion`, cut from main @ 35783ab6 — the sandbox was
  recycled again; the repo path above is the pre-recycle location.
- Full gate on the pre-edit tree (2026-12-15): `ruff check src tests` → All
  checks passed!; `mypy src` → Success: no issues found in 267 source files;
  `pytest tests/ -q` → 7,353 collected = **7,105 passed / 246 skipped / 2
  xfailed / 0 failed**, exit 0 (warnings only: the rpc_host subprocess-teardown
  PytestUnraisableExceptionWarning noise); `scripts/status.py --check` →
  "README.md block matches the generated block".
- Full gate on the patched tree (the push, 2026-12-15, repo-local `.venv`):
  ruff → All checks passed!; mypy → Success: no issues found in 267 source
  files; `pytest tests/ -q` → 7,353 collected = **7,100 passed / 251 skipped /
  2 xfailed / 0 failed**, exit 0 (same warnings only); `tests/conventions` →
  41 passed after the Environment-section edit; `scripts/status.py --check` →
  "README.md block matches the generated block". The ±5 skip delta against the
  pre-edit run is skip variance between the two dev-shape venv rebuilds —
  0 failed in both; CI's gate (all) is the authority for the env-gated paths.
- Historical per-close gate numbers (Wave 7/8/9, the audit rounds, the
  evidence-runtime waves) live in the archived campaign rows below and in CI —
  do not re-derive them here. CI run evidence for the campaign close: 17/17
  jobs green on PRs #16/#17 (including the new bundle-verify workflow), and the
  close-out's final state at 3d74f34: ruff 0 / mypy 0 (267 files) / full pytest
  exit 0 (~7,270 collected) — `docs/agent-ops/archive/20261204-evidence-runtime/SUMMARY.md`.
- The pytest 9 double `-q` note still applies: addopts plus a manual `-q`
  suppresses the summary line — count with a single `-q` or read the dots.

### Archived campaign: W6-LOOPS — SPEC 2 Wave 6: loops everywhere (2026-11-24, closed)

Owner ask: work everything the satisfaction report left "not started / partial" in the
P and C sections, in wave order. Scope: Wave 6 (C6.1-C6.6 = P1.3, P1.5, P2, P4-lite,
conformance v0), then Wave 7 as capacity allows. C5.1/G1 stays operator-blocked; P5
stays gated on a first outside author (the spec's own rule).

**WAVE 6 CLOSED (2026-11-24):** all six rows done, G-LOOPS gate met — three
pipelines on one facade, conformance + chaos + overlay green, protocol still draft
(freezing waits for P3's RPC run, per the spec's own rule). The W6-CLOSE row below
stays this tree's evidence; the successor campaign is W7-EVIDENCE.

| Task ID | Agent | Assignment | Status | Evidence / notes |
|---|---|---|---|---|
| W6-C6.2 | orchestrator | CallJournal + PIPELINE_RUN_*/CALL_* events per ADR-0046/0050 | **done** | commit 1e7906d; W6-IMPL-01 report; 23 tests, replay property green |
| W6-C6.1 | orchestrator | coder.tool-loop on the facade; use_skill -> existing ToolJournal | **done** | this commit; W6-IMPL-02 report; tests/coder 484 passed unchanged, S1 dry-run all checks held (after uninstalling sandbox-injected ddtrace — see report §13) |
| W6-C6.3 | orchestrator | replay/divergence logic + kill -9 chaos for chat and coder | **done** | commit f535071; ReplayView+ServedToolResults on the facade; coder chaos matrix (5 boundaries: sweep twice → resume, zero duplicate effects) + chat redelivery chaos (3 tests); 22 tests |
| W6-C6.4 | orchestrator | slots + overlay loader, tighten-only at load | **done** | commit b87234e; slots.py declarations + overlay.py loader (every widening rejected at load by name); chat context-provider slot; the behaviour proof as a test; 31 tests |
| W6-C6.5 | orchestrator | registry v0 + paa pipeline list/inspect/run/trace | **done** | commit b5390ea; builtin+local sources, mandate pipeline scope (Scope.pipelines, golden payload preserved), selection explicit→scope→default; CLI list/inspect/run/trace driven live in tests; 29 tests |
| W6-C6.6 | orchestrator | conformance v0 for all registered pipelines | **done** | commit 215cb25 (landed ccf0793), then remediated here; six-check standard in each pipeline's own vocabulary; all three GREEN. Applied here from patch `0006` and then remediated: the builtin no-secrets pass and the coder unknown-outcome fake pass became honest, pinned n/a rows; no-secrets now proves hash attestation; cancel, budget, double-run and the RED-row path are genuinely asserted. Focused gate: `tests/pipelines/test_conformance.py` 5 passed; `tests/pipelines tests/cli tests/chat tests/coder` 869 passed / 1 skipped; a new runnable builtin without a runner now renders RED by name instead of being silently skipped |
| W6-CLOSE | orchestrator | G-LOOPS gate evidence + truth pass + deliverables | **done** | applied here from patch `0007` (landed ccf0793); docs truth pass repointed this tree's longer `ledger/replay.py` and the local CLI anchors to their real lines, docs-reference lock 5 passed + conventions 34 passed; final full suite 4,439 passed / 240 skipped / 1 xfailed / 3 pre-existing failures outside W6; protocol still draft (freezing waits for P3's RPC run — the spec's own rule) |

### Archived campaign: W7-EVIDENCE — SPEC 2 Wave 7: the moat goes external (2026-11-24, closed 2026-11-25)

Owner ask: continue down the satisfaction report's "not started / partial" list in
wave order; Wave 7 rows as capacity allows, C7.1 first (it is also the pipeline
spec's P1.4: the fourth pipeline the rule of three was waiting on).

**WAVE 7 CLOSED (2026-11-25):** all six rows done — observe (C7.1), attest
(C7.2), record (C7.3) landed through the hardened main line; evals (C7.4),
thread (C7.5) and ACP v1 (C7.6) landed on feature branches and integrated on
`wave-7f` (three merges, registration unions in `cli/main.py`, 42 drifted
citations re-anchored). Full gate at the close: 5,242 collected = 5,237
passed / 4 by-design skips / 1 xfail / 0 failures, every environment gate
open; mypy 221 files clean; ruff clean. The successor movable item is P3
(the RPC host/protocol run) — everything else left is operator-gated or
author-gated by the spec's own rules.

| Task ID | Agent | Assignment | Status | Evidence / notes |
|---|---|---|---|---|
| W7-C7.1 | orchestrator | `paa observe` — H3.2 observer mode, T1 evidence tier, pipeline #4 per P1.4: run any CLI in a workspace, record manifest diff + git changes + transcript, classify state after a crash; `paa-observe-bundle/1` (two-phase atomic write, `resume="none"`, `evidence_tier="T1"`), `builtin.observe` on the facade with an empty capability ask, one shared driver for `paa observe` and `paa pipeline run builtin.observe`, `[evidence] declares_tier` on manifests | **done** | landed ccf0793 (patch `0020`) with local hardening: reserved `--env` keys refused, argv secrets kept out of failed-journal reasons, missing git recorded not fatal, canonical-hash/atomic-write claims stated honestly; 63 observe tests; `PYTHONPATH=src .venv/bin/python -m pytest tests/ -q -o addopts=` → 4,506 passed / 240 skipped / 1 xfailed / **3 pre-existing failures** in the untracked `tests/test_git_host_exec_gate.py`; `mypy src` 0 issues / 186 files; `ruff check src tests` only those same 3 pre-existing findings; docs lock 5 passed; patch-author SHAs, counts and `/home/z/...` paths are not adopted |
| W7-C7.2 | orchestrator | attested change bundle + `paa verify` (H3.1) | **done** | landed f5555b6 (patch `0021`) with local hardening: algorithm-aware signature dispatch + signed blob index, hostile-manifest verdicts, bounded decompression; git option injection closed via `rev-parse --end-of-options`, false-clean git refused, key mode checked on load, T1/`resume="none"` enforced, portable secrets refused, PR body verified before rendering with inert code-span escaping and terminal-safe refusals; `paa[attest]`/`requires_attest` added. 92 attest tests; focused `tests/attest` + conventions 126 passed; final full suite 4,599 passed / 239 skipped / 1 xfailed / **3 pre-existing failures** in untracked `tests/test_git_host_exec_gate.py`; `mypy src` 0 issues / 191 files; `ruff check src tests` only those same 3 findings; status lock matches; author-host claims and untrusted `.bin` evidence not adopted/committed |
| W7-C7.3 | orchestrator | `paa record` — the harness-neutral flight recorder | **done** | landed by this merge (63c5a0e, built on the pre-hardening attest); W7-IMPL-03 report; `paa-record/1`: append-only, crash-safe hash-chained NDJSON (digest covers schema/seq/at/kind/data/prev, genesis seed; two-phase summary, torn-tail reported not dropped) + the sequential-writer handoff (core ↔ proxy append under flock, tail digest verified, one chain no splice); `src/paa/recorder/{record,tools,proxy,core}.py` + `paa record run\|proxy\|verify`; the MCP policy proxy over the shared framing kit (tool_call → shape → run's recorded policy → execute sandbox/jailed → tool_result/policy_denied; unattended ask = denied_unattended with the raw decision kept; deny wins; no token, reasoning stated); the harness under a real SandboxSession with live stdout relay; mediated vs observed never collapsed (the honesty block states it where the code enforces it); attest builder +2 additive validated params (extra_evidence, observed_command_rows backed by bundle blobs) — closes the C7.2 command-row-extractor finding; done-when met as a real chain: fake harness (real child) → real proxy subprocess over real stdio → real chain → `verify_bundle` green; chaos: self-SIGKILL → signalled, overrun → timed_out, both finalised+verifying; non-cooperating harness → T1 floor, zero proxy events; 50 recorder tests, full gate 4,769 collected = 4,525/243/1x/0 exit 0 (+50 exactly; one textual-gated TUI skip un-skipped), mypy 197 files, ruff clean; docs/interfaces/record-format.md + attest-spec additive section + 95 citation files re-anchored |
| W7-C7.4 | orchestrator | cross-harness eval harness | **done** | landed a230b30 (merged a0d666f onto wave-7f); W7-IMPL-05 report; `src/paa/evals/`: `tasks.py` (EvalTask + TASK_SCHEMA; five repository tasks under `evals/tasks/`, incl. two designed discriminators — palindrome-guard trips a naive direct-write harness on its forbidden path, fizzbuzz-off-by-one separates harnesses that run the tests they were given from ones that ship a plausible wrong fix), `harnesses.py` (adapter registry; two scripted fakes — recorded-fake mediated through the `paa record proxy` MCP loop, scripted-direct unmediated), `runner.py` (matrix inside the evidence boundary, journalled, canonical REPORT_SCHEMA), `scoring.py` (four deterministic checks: tests-pass, bundle-verifies — honestly N/A for plain adapters, never silently passed, diff-matches-intent, no-forbidden-effects); `paa eval run\|tasks` CLI; no new EventType — the matrix journals PIPELINE_RUN_COMPLETED on its own lineage (the ADR-0046 pricing rule); 62 tests incl. the 2×5 matrix end-to-end with a real per-harness distinction in the report; **demo artifact delivered** (`paa-eval-demo/`: the live 2×5 matrix report — recorded-fake 5/5 mediated with verifying bundles, scripted-direct 2/5 tripping all three designed discriminators) |
| W7-C7.5 | orchestrator | `paa thread` | **done** | landed eea1b4f (merged 2e8fa7e onto wave-7f); W7-IMPL-06 report; `src/paa/thread/`: `record.py` (ThreadRecord/Segment, durable JSON under PAA_HOME/threads, append-only invariants enforced by the methods), `journal.py` (four new event types — THREAD_CREATED, THREAD_SEGMENT_STARTED carrying packet_sha256, THREAD_SEGMENT_ENDED, THREAD_HARNESS_SWAPPED; replay folds without requeue, the boot sweep taught), `handoff.py` (content-addressed HandoffPacket: mandate + gathered memory + ledger tail + git summary — "context intact" is a checkable fact), `harness.py` (registry + fake-alpha/fake-beta), `engine.py`; `paa thread new\|run\|swap\|show\|list`; the swap acceptance: start on fake-alpha, swap to fake-beta mid-task — same thread id and mandate, the second packet carries the first segment's effects, the packet-hash chain intact, the ledger ordered and unbroken; 99 tests + ledger 161 green with the new vocabulary; **demo artifact delivered** (`paa-thread-demo/`: the live swap — new/run/swap/show/ledger through the real CLI, both handoff packets, the ledger chain ordered with `chain integrity: ok`) |
| W7-C7.6 | orchestrator | ACP v1 | **done** | landed e4290c4 (merged fa626aa onto wave-7f); W7-IMPL-07 report + ADR-0053; `src/paa/acp/` on the shared framing kit (one framing codebase, three fronts — MCP server, MCP client, ACP): `protocol.py` (initialize with pinned version, session/new, session/prompt, streaming session/update, session/cancel, fs/read_text_file, JSON-RPC error envelopes), `server.py` (T1 stdio front: the editor spawns PAA; prompts drive the chat service; cancel wired to the loop's real cancellation — a stop, not an ACK), `client.py` (T2 front: external ACP agent behind a SandboxSession, its permission asks mediated through the deterministic tool policy — the recorder-proxy pattern applied to ACP; unattended ask = recorded refusal), `fs.py` (scoped by the coder protected-path rules); `paa acp serve` / `paa acp client --`; 90 tests incl. the streaming acceptance over real subprocess pipes and the cancel acceptance (ACKed, chunks actually stop, session stays usable, children reaped); **demo artifact delivered** (`paa-acp-demo/`: the wire transcript of a live initialize → session/new → streaming turn → mid-flight cancel → usable-after-cancel → EOF session, 13 frames) |
| W7-CLOSE | orchestrator | integrate C7.4/C7.5/C7.6, full gate, deliverables | **done** | wave-7f integration: evals/thread/acp each on its own branch over the H-1 fix (0662027), merged in sequence (a0d666f, 2e8fa7e, fa626aa — the cli/main.py registration union resolved by hand, the recovery table row kept on thread's shifted lines, repo-map re-anchored); 42 drifted `cli/main.py` citations re-anchored onto the union (d366655, docs lock green); full gate 5,242 collected = **5,237 passed / 4 skipped / 1 xfailed / 0 failures** with every environment gate open; mypy 221 files / 0 issues; ruff clean; conventions 34; demo artifacts regenerated for all six rows (`paa-observe-demo-bundle.json`, `paa-attest-demo-bundle/`, `paa-record-demo/`, `paa-eval-demo/`, `paa-thread-demo/`, `paa-acp-demo/`); deliverables regenerated as `paa-wave7-complete.*` + the 6th-edition report |

### Archived campaign: W8-DEEPEN — SPEC 2 Wave 8: the looping OS (2026-11-26, closed 2026-11-27)

Owner ask: "start wave 7 and setup CI". Wave 7 is closed and pushed (ebbb439),
so the next movable wave per the SPEC 2 wave map (`docs/plans/2026-11-21-next-spec-2.md` §2)
is **Wave 8 — deepen: the looping OS**; that is what opened. The CI half was
literal and urgent: the gate had been red on **every push since C4.4's TUI
landed** (all 24 recorded runs failed) — `textual` sat in no CI install shape.

| Task ID | Agent | Assignment | Status | Evidence / notes |
|---|---|---|---|---|
| W8-CI | orchestrator | repair the CI gate — red on every push since the chat TUI (C4.4) landed | **done** | root cause, one dependency in the wrong place: `textual` (the `[tui]` extra) was in NO install shape. `gate (dev)`/`gate (all)` ran `mypy src` without it → 19 `Any`-subclass/no-any-return artefacts in 3 files (`tui/chat/widgets.py`, `screens.py`, `app.py`; measured identical in the dev and minimal CI jobs and reproduced locally: `Found 19 errors in 3 files (checked 221 source files)`); `status (--check)` died at `pytest --collect-only` importing `tests/tui/test_chat_app.py` (a collection ERROR, worse than a skip — it aborts the suite). Fix: (1) `paa[tui]` added to `dev` and `tui` to `all` (`pyproject.toml`, the same documented argument as api/s3/attest — the documented dev install must be able to run what the CLI advertises); (2) `tests/tui/conftest.py` — `pytest.importorskip("textual", reason="needs the tui extra")`, the `tests/api` pattern, so the minimal shape SKIPS the directory instead of erroring; (3) the minimal shape's mypy exclude widened to `src/paa/(api|tui)` with both measurements written into the step (`mypy src --exclude src/paa/(api|tui)` → Success, 202 files — measured, on a textual-less install); (4) README status block regenerated for the shape the status job pins: 221 files / 91,230 lines / **5,203 collected** (`scripts/status.py --write`, `--check` green); (5) the stale extras lists updated in `ci.yml`'s header/status comments and `status.py`'s docstring. Local verification: ruff 0; `mypy src` 221 files 0 issues; full suite `pytest tests/ -o addopts="--strict-markers --strict-config" -q` → **4,958 passed / 245 env-gated skipped / 1 xfailed / 0 failures** (no service containers this session — by-design skips; CI's gate job runs postgres+seaweedfs+rustfs and is the authority there); minimal simulation (textual uninstalled): collection exits 0 with tests/tui skipped, mypy-with-exclude Success 202 files, mypy-without-exclude reproduces the 19/3 measurement |
| W8-CI2 | orchestrator | the first green runner run: fix the latent failures the gate had never reached (pytest had never completed on a runner — every one of the 24 recorded runs failed before it) | **done** | four failures, each reproduced locally before the fix. (1) `tests/thread/test_cli.py` imported `click.testing` — click is not core (typer 0.29 vendors its own); the minimal shape died at collection. Fixed: import `Result` from `typer.testing`, which re-exports it. (2) `tests/deployment/test_fetch_images.py` (≈21 tests + collateral, day-one: the Nov 21 run failed the same set) — root cause MEASURED on the runner via the fix's own diagnostic: `/usr/bin/timeout` on ubuntu-26.04 is **uutils coreutils 0.10.0** (the Rust rewrite Ubuntu now ships), so the script's `grep -q "GNU coreutils"` gate refused a compatible implementation and no GNU timeout exists anywhere on that image. Fixed both sides: the script's gate (`require_coreutils_timeout`) now accepts a banner naming GNU *or* uutils coreutils — both speak `timeout <seconds> <command>`, the only form the script uses; busybox names neither banner and stays refused — and the test provisions a compatible timeout by banner (`_coreutils_timeout()`: walk PATH then /usr/bin, lazily, failure names every candidate's banner), with the not-found and wrong-implementation messages and the two docs (ADR-0030, deployment/docker.md) updated to the measured truth. (3) recorder/evals (4 tests: record front-door artifact set, both done-when bundles, the 2×5 acceptance matrix) need real Ed25519 — reproduced by uninstalling cryptography: exactly those 4 fail; fixed with `pytest.importorskip("cryptography", ...)` at the four sites, the tests/attest line — minimal skips labelled, dev/all run them. (4) conventions: `OPTIONAL_EXTRA_MODULES` gained the four `paa.tui.chat` modules (checkable — the blocker test proves they need textual), and the A-classified cycle proof defers extra-blocked controls by name (`paa.tui.chat.screens` on minimal; `paa.storage.coldlake.cas` still proven); plus `tests/coder/test_agent.py`'s two `--help` assertions read the help through `_plain()` (ANSI stripped, line breaks removed) — measured on the runner: `--max-steps` is split by Rich's styled rendering there and intact on every terminal-less host, and the assertions are about content. Local: minimal shape — coder/recorder/evals/deployment/conventions 284 passed + 4 attest skips, 0 failures; dev shape — ruff 0, mypy 221 files 0 issues, the affected suites 821 passed / 1 skip, the complement 4,137 passed / 244 env-gated skips / 1 xfail, 0 failures; README status lock green (5,203 collected, unchanged). **CLOSED GREEN: run 45786883743 on 83ed958 — the repository's first fully green CI run** (all 24 prior runs failed): gate (minimal) 4,746 passed / 257 labelled skips / 1 xfail; gate (dev) 5,001 passed / 244 env-gated skips / 1 xfail; gate (all) **5,237 passed / 8 skips / 1 xfail** with postgres+seaweedfs+rustfs live and every extra installed — the same 5,237 as the Wave 7 close gate; status (--check) and embed image separation green |
| W8-C8.1 | orchestrator | self-improvement loop, guarded: reflection → patch proposal → deterministic validation → human gate → commit, as a pipeline; every improvement an attested change (C7.2) | **done** | `improve.reflection-loop` registered (slots `_improve_declaration`; capability ask `commit` only — the determinism rule made machine-readable), the five stages in `src/paa/improve/` (pipeline/proposal/validation/gate/gitcommit, +2,036 lines): reflection over the real ledger (the Weekly Reflection Engine's own `analyze_window`), a deterministic proposal (full-content artifact, `prior_sha256` jail, managed fence — never auto-applied), validation as real gate-command subprocesses on a scratch copy (exit codes only, argv never journalled — fingerprinted, digests-only), a human gate with refusal-by-default, and a commit that lands only as a C7.2 attested bundle behind the host-git integrity gate. Both refusal paths first-class: red gate → `stopped: validation_failed`, tree untouched; refusing human → proposal recorded, nothing applied (`tests/improve/test_cycle.py::TestTheRefusalPaths`); happy path → `verify_bundle` ok, approvals==1 (`TestTheHappyPath`); crash discipline: re-driven completed cycle lands nothing twice (`TestTheReplay`). Both doors CLI-tested (12 tests: `paa improve` exit 0/1/2 paths + `--json`; `paa pipeline run improve.reflection-loop` + `--gate` refused for foreign pipelines); door parity decided and pinned: the shared runner never grows `--insecure-fallback-signing` (test-pinned + `docs/modules/improve.md`). Six-check `improve_conformance` (the first mutating-call pipeline: real D-6), registry pins `TestTheImprovementLoop`, 5→6 declaration pin. Honesty line in module docstring + docs: prototypical few-shot classification ≠ gradient meta-learning (ADR-0017). No new EventType (rides `PIPELINE_CALL_*`/`PIPELINE_RUN_*`). Gates on the branch: full chunked suite 5,039 passed / 245 env-gated skips / 1 xfail / 0 failures; ruff 0; mypy 228 files 0 issues |
| W8-C8.2 | orchestrator | hierarchy and delegation: `ctx.sub_run` composition with budget halving and recursion guard — manager loops delegating to worker loops | **done** | layer 4 implemented: `src/paa/pipelines/compose.py` (835 lines — `halve_budget`, `SubRunComposer`, `ManagerPipeline`, `CompositionHost`, `run_composition`); `BuiltinPipelineFacade.sub_run` now grant-checks then delegates (the ungranted refusal stays the default for workers); `builtin.manager` registered (slots; sub_run ask names the four workers). Halving semantics pinned per key: tokens/wall_s/calls `max(1, remaining//2)` with wallet remainder; `max_sub_runs` `remaining//2` NO floor (0 = may-not-compose); None stays None; `MAX_COMPOSITION_DEPTH=8`; cycle = name-stack membership (A→B→A refuses). Child grants from the child's own declaration only (anti-laundering pinned). Child isolation: failed/crashed child → failed child result, parent continues; control errors propagate; cancel journalled then re-raised. Manager demo over two different workers (`TestTheManagerDemo`) + end-to-end CLI (`TestManagerRun`: two delegations, correlation traces PIPELINE_RUN_STARTED→sub_run rows→COMPLETED). Replay: recorded child results served with zero re-execution, no new rows; changed call → `PipelineDivergedError` + `PIPELINE_RUN_DIVERGED`. `manager_conformance` six checks (the first REAL D-6: sub_run is a mutating journaled call; unknown-outcome refusal before any worker executes), GREEN 5→6. No new EventType (sub_run rides `PIPELINE_CALL_*`, method="sub_run"). 24-test `tests/pipelines/test_compose.py` + 4 CLI tests. Gates on the branch: chunked suite 4,986 passed / 245 env-gated skips / 1 xfail / 0 failures; ruff 0; mypy 222 files 0 issues |
| W8-C8.3 | orchestrator | coder re-scoped as the preliminary loop — the fallback coding loop when no external harness is attached; kept deliberately small; external harnesses arrive via `paa record`/`paa thread` instead | **done** | the re-scope is machine-readable where selection vocabulary lives: `coder.tool-loop`'s declaration re-scoped (`pipelines/slots.py::_coder_declaration` — description + docstring carry the position, surfaced by `paa pipeline inspect coder.tool-loop`); `CODING_FALLBACK_PIPELINE = "coder.tool-loop"` exported beside `DEFAULT_PIPELINE` in `pipelines/registry.py` (the registry is the one place that answers "which pipelines exist"; C8.4's chat extension surface and C8.5's Loop Console are the consuming rows); 4 pins in `tests/pipelines/test_registry.py::TestTheCodingFallback` — the fallback is registered, explicitly selectable, NOT the task default (two defaults, two meanings), and the declaration carries the position. Docs: `AGENTS.md` coder section, `docs/modules/coder.md` (Position paragraph), `docs/coder-agent.md` (Position in the OS section). Gates: focused `tests/pipelines` + `tests/conventions` 208 passed (docs lock green — no re-anchoring needed: the in-scope `AGENTS.md` citations stop at line 217, the coder-section insert starts at 342); ruff 0; mypy 221 files 0 issues; full suite as in W8-CI (the 4 new tests are in the 5,203 collected / 4,958 passed) |
| W8-C8.4 | orchestrator | extension surface for chat: Claw-Hub/OpenClaw discovery → install → activate through the 5-gate installer, personal skills dir, MCP tools as chat capabilities, ACP as a chat transport | **done** | the real flow at last: `src/paa/chat/extensions.py` (986 lines — `ChatExtensionSurface`): discover (ClawHubAdapter over a hub dir or the personal skills dir `PAA_HOME/skills/personal`) → install through ALL five gates (the smoke gate now really stages+runs the entrypoint under sandbox, JSON on stdout required; refusal = zero trace by construction) → staged bytes at `skills/installed/<name>/<ver>` → activation rebuilds the contract FROM THE STAGED BYTES (what the smoke gate ran is what a chat turn executes) → surfaced as chat capabilities via the `@use-skill` directive in `chat/loop.py` (≤3 rounds/turn, `[capabilities]`/`[skill results]` prompt sections, default prompts byte-identical). E2E pinned: `tests/chat/test_extensions.py::test_the_flow` (all 5 gates asserted in order, registry row, catalogue, scripted @use-skill turn, TOOL_CALL_PROPOSED→COMPLETED); zero-trace refusal pinned (AST-blocked: no marketplace row, no staged files, no registry row, exactly one `EXTENSION_REFUSED`); MCP tools as capabilities (`install_mcp_server` → catalogue → real stdio server child dispatched from a turn); ACP as a chat transport (production `serve()` loop: session/prompt streams the skill result, prompts carry the sections — `tests/acp/test_extensions_transport.py`). `paa skills install/list/activate/mcp` CLI (10 tests; the tests caught and fixed a real defect: activate-by-name after `--no-activate` now reads the staged bytes). `CODING_FALLBACK_PIPELINE` consumed at `chat/extensions.py::resolve_coding_pipeline` (activation of a `kind: coding` skill with no harness attached selects it by name; recorded in the `EXTENSION_ACTIVATED` payload — golden-pinned). Three new events (`EXTENSION_INSTALLED/REFUSED/ACTIVATED`) with v=1 goldens, ADR-0008 discriminators, replay-total property (Hypothesis, 60 examples), `_NO_PHASE_CHANGE`, `SKIPPED_EXTENSION_LINEAGE` recovery exemption — shape-checked, not event-sniffing (converse pinned). Delimitations stated in-test: stdio process boundary (`serve_child.py`) and streaming chunk shape not covered. Gates on the branch: chunked suite 4,989 passed / 245 env-gated skips / 1 xfail / 0 failures; ruff 0; mypy 223 files 0 issues |
| W8-CI3 | orchestrator | the first runner round over the W8 triple merge: fix the three failures the dev branch gates had never seen | **done** | run 45840762470 on bf2318d, all in the C8.1 surface, each reproduced locally before the fix. (1) the two `--help` assertions in `tests/cli/test_improve_cli.py` read `--gate` from raw stdout — the W8-CI2 Rich measurement applies to `--gate` exactly as it did to `--max-steps` (the runner's styled help wraps the token mid-token; intact on every terminal-less host). Fixed with the same `_plain()` helper (ANSI stripped, line breaks removed, the `tests/coder/test_agent.py` precedent) — assertions are about content. (2) `tests/improve/test_cycle.py::TestTheHappyPath` asserted `verify_bundle(...).ok` — but a bundle signed with `--insecure-fallback-signing` is REFUSED by verify on every host by design (`format.py::verify_attestation_signature`: the symmetric fallback is never trusted by default). On the minimal shape the cycle commits via the fallback, so the test now asserts the honest per-shape verdict: full green on a host with real Ed25519; on a fallback-only host the signature check fails naming `hmac-dev-fallback` while every other check passes — reproduced locally by uninstalling cryptography: exactly that test failed, fixed, both shapes green (minimal 19 passed + 1 labelled skip; dev 76 passed). **CLOSED GREEN: run 45842646553 on 3edd179** — all five jobs: gate (minimal) / gate (dev) / gate (all) / status (--check) / embed image separation; gate (all) with postgres+seaweedfs+rustfs live and every extra installed: **5,377 passed / 8 skips / 1 xfail** (+140 over the Wave 7 close), mypy 231 files 0 issues |
| W8-C8.5 | orchestrator | Loop Console: TUI extension of `paa chat` for loop management — registry panel (trust, tier, version), install/activate/fork, conformance run, evidence-tier badges | **done** | `src/paa/tui/chat/console.py` (633 lines — the console service) on the C4.4 kit (screens.py +598: the console screen; app.py: the ctrl+b door and `start_on_console`; wiring). The registry panel reads `PipelineRegistry.list()` row-for-row — trust/version cells plus bracketed evidence-tier badges (`[T1]` on builtin.observe, `[in-process]` on builtin.chat; `TestTheRegistryPanel`). Install/activate drive the C8.4 `ChatExtensionSurface` WHOLE — the five gates named in the status line, staged bytes, `EXTENSION_INSTALLED/ACTIVATED` ledger rows (`TestTheInstallThroughTheGates`), and the AST-gate refusal renders with zero trace pinned (`✗ refused greeter at the ast_scan gate … nothing landed`); activate flips a staged row live (`TestTheActivate`). Fork pinned to the two mechanisms the kit already offers: a skill fork copies the gated staged bytes into `PAA_HOME/skills/personal/<name>` (registers nothing; re-installing the copy goes back through all five gates), a pipeline fork seeds a personal declaration overlay via `render_fork_overlay` that the tighten-only loader (ADR-0052) loads unchanged — any widening is refused by the loader, not the console (`TestTheFork`, both modal outcomes, taken-name refused inside the still-open modal); a local-manifest fork was rejected deliberately (the manifest contract requires all four `[limits]` as concrete ints and five of six builtins are unbounded). The conformance run drives the six-check runner on a throwaway ledger and renders the standard's own `render_reports` — honest per-check verdicts, `ok` and `n/a` marks distinct, the operator's ledger proven unwritten (`TestTheConformanceRun`). The console is a view + thin dispatcher: no new authority, no new gate, no new event type. `paa chat --console` door CLI-tested (help names it; `--console --plain` exits 2 naming the CLI verbs the plain operator has). The pilot-enabling bug fixes the relaunch found and kept: `action_` bindings (C4.4's bare `show_*` names were dead keys), `RowKey.value` (textual 8.x `str()` is the object repr), first-candidate highlight in the install modal. `paa.tui.chat.console` TYPE_CHECKING classified C with the measured price (+223.2 ms — the extension surface + conformance stack + sandbox, imported inside action bodies). Module doc `docs/modules/console.md`, citations verified against the merged tree. Gates on the branch: tests/tui 87, tests/pipelines 203, tests/chat 123, tests/marketplace 56, tests/cli 120, tests/conventions 34 — 0 failures; ruff 0; mypy 232 files 0 issues |
| W8-C8.6 | orchestrator | `pipeline` package kind + local/git distribution (P5-lite): enable the kind in `package.py`; local dirs + pinned git URLs through the gates; signed `.paapkg` behind the same gates | **done** | the `pipeline` kind in `marketplace/package.py` (`_VALID_KINDS` + `PIPELINE_KIND`) with the v7 `ck_market_kind` migration over both schemas and hostile-manifest verdicts pinned (`tests/storage/test_marketplace_kind_migration.py`). Two events (`PIPELINE_PACKAGE_INSTALLED`/`REFUSED`, `core/types.py:419`) with v=1 goldens, replay/recovery coverage, and `SKIPPED_PIPELINE_PACKAGE_LINEAGE` — the N2.3 exemption's fifth mirror, so a recorded install or refusal never re-queues as resumable task work (`tests/ledger/test_pipeline_package_events.py`). The loading contract, pinned: **installed code is never imported into this process** — the gates clear bytes, and the bytes execute as a sandboxed subprocess speaking the `--paa-args` JSON-in / JSON-on-stdout contract (`SandboxedPipelineRunner`, `pipelines/sandboxed.py`; the honest gap — an installed pipeline cannot call `ctx.think` in v1 because a subprocess holds no facade tokens — is stated in the review artifact and the docs as exactly the spec's P5/P3 boundary). The install flow (`pipelines/packages.py`, 1,206 lines): one install action, one fresh lineage, six stages — source (local dir / `git+<scheme>://` at a pinned SHA-or-tag ref; a moving branch is refused after the clone, before any byte is read; host-side git with literal argv, an allowlisted environment and a wall budget) → declaration (the same closed `declaration_from_manifest` contract + the `pipeline.py` entrypoint it pins) → the five gates unmodified in their order (an unsigned local/git source installs only on the operator's explicit `--allow-unverified`) → conformance (the six checks against the gated bytes; a RED report refuses the install after the gates and unregisters their marketplace row — zero trace is the whole flow's) → capability review (the C8.1 human-gate pattern: a deterministic `CapabilityReview` artifact naming the declaration's ask, the conformance verdict and the content hash; an unwired seam refuses; a terminal walk-away refuses) → stage (`PAA_HOME/pipelines/installed/<name>/<version>/` — staging IS registration; the registry's `_scan_installed` makes the row appear, trust `installed`, runnable). A refusal at any stage leaves zero trace by construction. `install_pipeline_package` is the one-call door shared by the CLI and the tests; `paa pipeline install <dir|git-url> [--ref <sha|tag>] [--allow-unverified]` CLI-tested (exit 0 installed / 1 refused with the stage named / 2 usage — the skills door's contract). The hosted marketplace stays parked, per the spec's own gating sentence: `registry_client.py` untouched, no publish verb, pinned by test (`tests/pipelines/test_packages.py` never imports the registry client). The 85-citation insert-shift re-anchor over the C8.6 source inserts (`recovery.py`/`types.py`/`registry.py`/`conformance.py`/`cli/main.py`); `paa.pipelines.packages` TYPE_CHECKING classified E — the same `sandbox.base` + `ast_scanner` pair as `paa.chat.extensions`, measured -1.3 ms. Module doc `docs/modules/pipelines.md`, citations verified against the merged tree. Gates on the branch: tests/pipelines (test_packages 725 lines, test_sandboxed 477), tests/marketplace, tests/storage (the migration), tests/ledger (the goldens), tests/cli (the door) — 0 failures; ruff 0; mypy 233 files 0 issues |
| W8-CI4 | orchestrator | the runner round over the W8 double merge: fix the two failure classes the local gates had never seen | **done** | run 45881332685 on 313e85a, both classes root-caused from the runner's own output before the fix. (1) gate (all) only, 13 failures, one root cause: the v7 guard wrote `constraint_schema = '$schema$'` — but `_render_comparison` writes the schema in as a quoted *literal*, so the rendered guard read `constraint_schema = ''public''` (empty string, bare word, empty string) → `syntax error at or near "public"`, breaking the whole postgres migration chain (every test that migrates forward from an old shape; the runner's error dump names the doubled quotes itself). Fixed: the placeholder written unquoted, exactly as every other schema-scoped guard in the module writes it (`AND table_schema = $schema$` — the renderer supplies the quotes); the step's docstring corrected — it described the placeholder's value as `'$schema$'`, the very misreading that produced the bug; the fix mechanically re-verified: `_render_comparison` over the fixed guard yields `constraint_schema = 'public'`, no doubling. (2) all three shapes, 1 failure: `tests/cli/test_chat_console_cli.py::test_help_names_the_console_flag` read `--console`/`Loop Console`/`conformance` from raw stdout — the runner's Rich-styled help wraps tokens mid-token, the third instance of the class (`--max-steps` in W8-CI2, `--gate` in W8-CI3). Fixed with the `_plain()` helper (ANSI stripped, line breaks removed, the `tests/coder/test_agent.py` precedent) — the assertions are about content. Local: CLI + storage suites green, ruff 0, mypy 234 files 0 issues. Round 2 (run 45883044080 on 69e476d): all three gates green, status red — the fix round's own docstring lines had moved the src line count under the pinned block; the block regenerated (234 files / 101,049 lines / 5,461 collected). **CLOSED GREEN: run 45884698511 on 55077ba** — all five jobs; gate (all) with postgres+seaweedfs+rustfs live and every extra installed: **5,495 passed / 8 skips / 1 xfail** (+118 over the W8-CI3 green), mypy 234 files 0 issues |

**Wave 8 is closed — all eight rows landed** (W8-CI/CI2/CI3/CI4 + C8.1–C8.6; C8.5 and C8.6 delivered via the checkpoint-restart subagent pattern — the agents' runs were cut off twice by tool deadlines, and the work survived because every green unit was committed to its feature branch the moment it was green).

### Archived campaign: W9-MARKETPLACE — the deferred work (2026-11-27, closed 2026-11-27)

Owner ask: "make market place and everything that was differed [deferred]". That is an
explicit operator order, and it lifts the pipeline spec's P5 gating sentence ("do not
start it without a real author asking") — the operator is the author asking. Scope, per
the spec's own deferred list (`docs/plans/2026-11-21-next-spec-2.md` §8, the pipeline
spec's P3/P5/P6/P7, and the Known-left register above): the hosted marketplace
(P5 full — publish, signed distribution, compatibility checks, the loop economy), the
Wave 9 cooldown rows that are code (container-default verification + the effect
registry with ledger-driven rollback), P3 (the RPC step protocol, then freezing
`paa-pipeline/1`), P6's remaining adapter (`builtin.mcp-host`), P7 (the authoring kit),
and the multi-user/polish design docs — design-level only, because the spec's own rule
(no team features before single-user daily use is proven, G1's spirit) is an operator
gate this sandbox cannot lift. C5.1/G1 real-model S1 stays operator-blocked (no model
key). The parked-forever-unless-ordered items stay parked; only what the spec defers
*and* the order names moves.

Delivery pattern this wave: parallel feature worktrees, subagents, and — new this wave
— every feature branch is PUSHED to the remote the moment it lands green, after the
first attempt's branches were lost to a full sandbox recycle (the checkpoint-restart
lesson extended: green units must survive not only agent deadlines but host loss).

| Task ID | Agent | Assignment | Status | Evidence / notes |
|---|---|---|---|---|
| W9-C9.1 | subagent (feat/marketplace) | the hosted marketplace: `paa pipeline publish` (build + sign a `pipeline`-kind `.paapkg`, write it to a hub in the `LocalDirectoryRegistry` format, publisher identity pinned), hub-source install through the same six stages, manifest compatibility checks (`requires_paa`, protocol version) at publish and install, the loop-economy round trip (install → fork → publish → install) pinned end-to-end | **done** | five green commits on feat/marketplace (3ac512b publish core: manifest gains requires_paa + protocol as signed fields, the hub index round-trip through LocalDirectoryRegistry, publish_pipeline_package with the operator keypair under PAA_HOME/keys; 2e773bd the hub source hub:<name>[@<version>] --hub <dir|url> through the registry clients, the same seven stages; 56fb1f0 both doors `paa pipeline publish` + `install --hub`, exit 0/1/2; 3ba519d the loop economy pinned end-to-end — install → fork → publish → clean-home install → run, all gates green at every hop; 7f71752 docs + the C8.6 park marker retired for the three-truth replacement: a hub is untrusted, hub installs ride the same stages, an install never publishes back — pinned by a hub byte-snapshot). Branch gates: ruff 0; mypy 235 files 0 issues; pipelines+marketplace+cli+conventions 516 passed; ledger 199 passed |
| W9-C9.2 | subagent (feat/effects) | the effect registry + `paa rollback` (Wave 9's core): scope-owned effects with compensation paths declared as data, compensation executed as NEW separately authorized journaled actions (README §Temporal composability's own rule), irreversible effects reported not "fixed", crash-safe resume with no double compensation; plus the container-default line (auto already prefers docker — pin it with a test, document the measured truth) | **done** | nine green commits on feat/effects (2278b55 the effect registry v1 — EffectSpec riding journaled-call payloads, the ledger-derived index, no second store; 08619be the rollback walk pinned — newest-first, per-effect partial failure with re-run completing the remainder, double-rollback honest no-op, irreversible effects reported with their owner call; b826296 the kill-9-mid-rollback chaos drill — four walk boundaries, sweep twice, each effect settled exactly once; 0aad497 the `paa rollback` door exit 0/1/2 + --json; 2d00d34 ADR-0054; a56545a/b36bb93 the container-default pins + sandbox.md's measured truth; f5dac1a/ad80a5c/d8389b0 the module doc, the README implementation-status truth, the citation re-anchor). No new EventType — the effect rides the existing journal payloads. Branch gates: ruff 0; mypy 239 files 0 issues |
| W9-C9.3 | subagent (feat/rpc) | P3 the step protocol: `pipelines/rpc_host.py` (NDJSON JSON-RPC over the shared framing kit, child launch, token out-of-band, cancel with process-tree kill, stderr capture), the `paa_pipeline` child SDK (~200 lines), a shell language proof with no SDK, `paa pipeline test` (the conformance door), then freeze `paa-pipeline/1` to v1 (the three-users rule: in-process facade + sandboxed runner + RPC host) | **done** | six green commits on feat/rpc (c308557 the RPC host v1 — paa-pipeline/1 over the shared framing kit, token out-of-band via env, initialize/run/cancel/shutdown, grace-then-tree-kill, budget -32001 counted only after the token check, ungranted -32006, divergence -32004 on resume, stderr captured; the paa_pipeline child SDK as a SECOND package importing nothing from paa, its independent protocol pin held equal by test; 1f7ce3d ADR-0055 — the freeze under the three-users rule; fee6c87 the shell language proof, 115 lines of POSIX with no SDK driven through the host; 83f46e9 the budget-accounting fix; ea670bb `paa pipeline test` — the six-check door with the runner map moved to conformance.py as the ONE contract (NAMED_CONFORMANCE_RUNNERS), the console delegating lazily; b9f30d8 the docs). Branch gates: ruff 0; mypy 237 files 0 issues |
| W9-C9.4 | subagent (feat/mcphost) | P6's last adapter: `builtin.mcp-host` — an externally-driven MCP session landed on the pipeline platform (`resume="none"`, a declared tier, conformance); the six-tool server and its policy/journaling already exist (`src/paa/mcp/server.py`), the row is the pipeline-shaped registration | **done** | three green commits on feat/mcphost (1840393 the session wrapper; 478529b the registration — declaration, both doors, the six-check vocabulary; f8aebfc the position docs). The six-tool server's own policy/journaling UNTOUCHED; resume=none; mcp_host_conformance drives the UNCHANGED server in-process over its own framing. The integration added the map entry the auto-merge could not know about (builtin.mcp-host in NAMED_CONFORMANCE_RUNNERS). Branch gates: ruff 0; mypy 235 files 0 issues |
| W9-C9.5 | subagent (feat/authoring) | P7 the authoring kit: `paa pipeline new` scaffolds (manifest + entrypoint + test skeleton + conformance config), the worked tree-of-thought and TDD examples, the protocol compatibility matrix | **done** | five green commits on feat/authoring (fa56e47 the scaffold core — four rendered files with the parse-back lock (the written manifest must pass declaration_from_manifest before success is reported), named refusals, the proofs: the scaffold installs green through the five gates and all six checks; f0ab7e3 the `paa pipeline new` door; 97d80c8 the two worked examples — tdd-loop and tree-of-thought as complete pipelines; 0b4b265 docs/modules/authoring.md with the protocol compatibility matrix and the stated gaps; dfa286e the C9.6 design pair rides this branch). Branch gates: ruff 0; mypy 235 files 0 issues |
| W9-C9.6 | orchestrator | the multi-user + polish design docs (per-user memory namespaces + policy separation; themes/init/docs-site roadmap) — design-level only, the spec's own rule | **done** | the design pair, design-level only per the spec's own rule: docs/plans/2026-11-27-multi-user-design.md (a user IS a home — the namespace inventory, the global-floor-vs-per-user-ceiling policy argument, the G1-extended gate that must lift first) and docs/plans/2026-11-27-polish-roadmap.md (paa init ending on the scaffold door, themes as data riding the overlay loader's shape, the docs site as a rendered view never a copy, the two validation rows: observability end-to-end + the Docker live-server pass) |
| W9-INT | orchestrator | integration on wave-9f: merges, the full gate, board evidence, push, CI green | **done** | five merges in overlap order (effects → marketplace → rpc → mcphost → authoring), every conflict resolved with the union that keeps both sides' truth; the merge's own fixes: PIPELINE_PROTOCOL single-sourced (registry re-exports base.py's frozen constant), the canonical runner map gains builtin.mcp-host, the console.md markers resolved, the insert-shift re-anchor across four docs; the README status block regenerated (245 files / 106,781 lines / 5,664 collected); local full gate: ruff 0, mypy 245 files 0 issues, full suite exit 0 (5,419 passed dots, no service containers — CI's gate (all) is the authority there). The runner round: run 46073274685 on 272398f failed with three classes, each root-caused from the runner's own output — (1) all shapes, 2 failures: the authoring door's usage/help assertions read raw stderr/stdout where the runner's Rich inserts ANSI codes mid-token (the FOURTH instance of the class; fixed with `_plain()`); (2) minimal only, 2 failures: publish-from-installed tests lacked the signing_is_secure guard their siblings carry (the dev fallback cannot authenticate a staged-version publish; guard added, the tests/attest pattern); (3) minimal only, 1 failure: the unsigned-hub-entry refusal asserts the per-shape honest verdict (a real backend names the missing signature, the fallback names why it cannot authenticate one — the W8-CI3 improve precedent). **CLOSED GREEN: run 46074820598 on 704acf7** — all five jobs: gate (minimal) 5,163 passed / 274 labelled skips / 1 xfail; gate (dev) 5,462 passed / 244 env-gated skips / 1 xfail; gate (all) with postgres+seaweedfs+rustfs live and every extra installed: **5,698 passed / 8 skips / 1 xfail** (+203 over the Wave 8 close), mypy 245 files 0 issues; status (--check) and embed image separation green |

**Wave 9 is closed — all seven rows landed** (C9.1–C9.6 + INT; the deferred work the operator ordered: the hosted marketplace, the effect registry with `paa rollback`, the RPC step protocol with `paa-pipeline/1` frozen, the mcp-host adapter, the authoring kit, and the two design docs). Delivery notes: five parallel feature worktrees, subagent runs cut off repeatedly by tool deadlines and recovered by the checkpoint-restart pattern, every branch pushed to the remote the moment it was green — the rule adopted after the first attempt's branches were lost entirely to a sandbox recycle.

### Archived campaign: W9A-REVIEW — the external review round (2026-11-28, closed 2026-11-28)

The operator returned a ranked review of the closed Wave 9 tree: six findings, from a
High (the installer fails open) to hygiene. Every finding was verified against the code
before a line was changed, and fixed in rank order on wave-9a — one finding delegated to
a subagent branch (feat/registration) because its files were disjoint from the rest.

| Task ID | Agent | Assignment | Status | Evidence / notes |
|---|---|---|---|---|
| W9A-1 | orchestrator | (High) the installer fails open: the smoke gate passed with no sandbox configured and on a failed sandbox health check, the AST gate passed with no scanner, and `install()` appended SMOKE_TEST to `passed_gates` unconditionally — a package whose gate never ran was reported as having passed it, against the ledger-is-truth rule | **done** | 2424566: every gate fails closed — the AST gate refuses when no scanner is wired, the smoke gate refuses when no sandbox is wired or the sandbox fails its own health check (the log-and-skip is gone), and an entrypointless package records the smoke gate as not-applicable in the new `na_gates` field, never in `passed_gates`; the honest n/a renders at both install doors (cli/skills, the console screen). Four new tests pin each refusal shape; the marketplace tests now wire the production shape (real scanner, real sandbox, a JSON-emitting entrypoint) |
| W9A-2 | orchestrator | (Medium) two execution paths: `Runtime.run()` called `orchestrator.run` directly, so a task submitted through the core runtime could not choose a pipeline while the chat and CLI surfaces could | **done** | e58c88e: one selection door — `Runtime.submit(pipeline=...)` validates the explicit, mandate-scoped selection through `registry.select` BEFORE any event (unknown or out-of-scope raises `PipelineSelectionError` with zero trace), `TaskRequest.pipeline` rides the `TASK_REQUESTED` payload only-when-set (old events replay identically), and `Runtime.run` reads the choice back from the lineage to dispatch: default task pipeline through the orchestrator unchanged, `builtin.manager` as a composition run on the same lineage through the new shared `default_host_runners` (one runner table for this door and `paa pipeline run`, which now consumes it too), any other pipeline refused loudly with its one-shot door named. Six tests in tests/runtime/test_pipeline_selection.py |
| W9A-3 | orchestrator | (Medium) the extensibility audit was stale (it said pipeline registry/packages/SDK were unsupported — Waves 6-9 shipped them; its `runtime.py` line-209 cite had drifted twice) and ~350 docs carry line-coupled citations that rot on every change | **done** | aea7b49: a dated re-audit section flips the nine stale rows with current evidence and names what honestly remains open (third-party in-process loops stay behind the RPC boundary — deliberate); the stale matrix rows and three closed blockers carry closure notes; the orphaned staler root copy of the audit and the broken one-shot `_remap_citations.py` are gone; 135 drifted citations re-pointed by a content-anchored remap plus the hand fixes the tool flagged (the component-interactions dispatch chain, boot_recovery, build, the optional-backend ranges, transaction/_reader/trust_key); and the conventions lock gains `PINNED_ANCHORS` — load-bearing citations pinned to the text that must sit on the cited line, closing the lock's own documented blind spot ("wrong without being broken") |
| W9A-4 | subagent (feat/registration) | (Medium) extension registration is closed: three adapters imported by name with no entry-point or plugin discovery, and `assert len(reports) == 7` meant adding a pipeline broke tests by design | **done** | five commits on feat/registration (22958a2 the registration surface — `register_adapter`/`adapter_for` with loud duplicate refusal, the three builtins seeded through the same door, `paa.skill_adapters` entry-point discovery where one broken plugin is warned and skipped; 91dccd2 its suite; 6d985f8 the kind-driven choices in chat/extensions consume the registry, with per-modality constructor args staying at the call sites; bdaddeb+b0cd5ef the exact-count pins relaxed to derived counts — `== 7` becomes `len(BUILTIN_DECLARATIONS)` through the registry binding, with a proof test that an eighth monkeypatched declaration grows the reports by exactly one RED gap row and the derived count follows), merged as 263cea3 |
| W9A-5 | orchestrator | (unverified, possible resource leak) tests/storage/test_errors.py produced an aiosqlite worker thread failing with "Event loop is closed"; production connection handling needed checking | **done** | db2fe17: the audit found the write/rollback/replace paths already close what they abandon, and one real leak — `connect()`'s reader-pool opening loop sat outside the failure boundary, so a reader that could not open stranded the write connection and the readers before it (each a worker thread; a stranded one is exactly the teardown noise). The loop is inside the boundary now: connect either returns a fully connected database or closes everything it opened, pinned by a regression test. The exact teardown message did not reproduce in this Linux sandbox (the missing pytest summary line is environment-wide here); the source leak is fixed regardless |
| W9A-6 | orchestrator | (Low) hygiene: ~6.4 MB of git bundles committed (one a "(1).bundle" duplicate with spaces), a 140 KB PDF report, a malformed `# noqa` at migrations.py:559, and a Windows-only venv path in the README while CI runs Linux | **done** | daef1ac: the four delivery artefacts leave the tree (they were workspace hand-offs, not sources; history still carries them — a filter-repo pass is available if the operator wants the bytes gone from history too); the migrations comment no longer spells a literal directive shape ruff parses as malformed; the README's quick start and testing blocks use the POSIX venv path CI actually runs with the Windows path noted inline |
| W9A-INT | orchestrator | integration on wave-9a: merge, full gate, board, push, CI | **done** | the registration branch merged clean (263cea3); local gate: ruff (src tests) 0, mypy 246 files 0 issues, full suite exit 0. Pre-existing debt observed and NOT touched this round: `ruff check .` (wider than CI's scoped gate) flags 18 errors in `scripts/pipeline_journal_spike.py` — a P0-era spike outside the enforced gate. The runner round: run 46122197516 on 3bcfec7 failed only `status (--check)` — the README's generated status block was stale for the round's tree (the exact failure mode that job exists to catch); regenerated with `scripts/status.py --write` (b5dee75). **CLOSED GREEN: run 46123140983 on b5dee75** — all five jobs: gate (minimal) and gate (dev) green, gate (all) with postgres+seaweedfs+rustfs live and every extra installed: **5,725 passed / 8 skipped / 1 xfailed** (+27 over the Wave 9 close), mypy 246 files 0 issues; status (--check) and embed image separation green |

**The review round is closed — all six findings fixed** (the High first: the installer now fails closed; the two execution paths are one selection door recorded in the ledger; the audit tells the current truth and the citation lock now sees semantic drift; registration is open; the one real connection leak is fixed; the artefacts are gone from the tree).

### Archived campaign: W9B-POLISH — the cooldown polish built (2026-11-30, closed 2026-11-30)

The operator ordered the not-yet-done work. The board's own audit of what remains:
the C9.6 design pair (`docs/plans/2026-11-27-polish-roadmap.md`,
`docs/plans/2026-11-27-multi-user-design.md`) is DESIGN by the spec's own rule —
the polish roadmap's rows are the buildable remainder, in the roadmap's own
suggested order (init unblocks adoption; the validation rows prove the runtime
before its surface is polished; themes; the docs site renders a corpus that
should stop moving first). Multi-user stays gated on the G1 extension
(single-user daily use proven) — the operator's own runs, not this campaign's.
The named debt from W9A-INT rides row zero. Base branch: **wave-9b** (from
6b78a7b). Push-on-green rule in force AT EVERY GREEN COMMIT, not at campaign
close — the round's first attempt lost three green commits to a sandbox recycle
by holding them for the integration push, the exact failure mode the rule
exists to prevent.

| Task ID | Agent | Assignment | Status | Evidence / notes |
|---|---|---|---|---|
| W9B-0 | orchestrator | the named debt: `ruff check .` (wider than CI's scoped `src tests` gate) flags 18 errors across three P0-era scripts (`pipeline_journal_spike.py` 9, `record_demo.py` 6, `pipeline_manifest_check.py` 3) — fix them mechanically so the wider gate is green too | **done** | b8cddc3: en-dashes hyphenated, long JSON-RPC literals wrapped, the manifest check's chained and/or parenthesized with its type-mismatch test named (`type_is_wrong`), the demo's subprocess calls on the drill script's own house pattern (resolved git via shutil.which, argv-fixed `noqa: S603` with the justification inline); `ruff check .` now All checks passed (the full tree, not just src+tests); both checkable scripts re-run green (spike exit 0, manifest check exit 0), record_demo compiles |
| W9B-1 | subagent (feat/init) | `paa init` — the onboarding wizard (polish roadmap §1) | **done** | 3 green commits on feat/init (ead9e8c the wizard core — the .env writer appends only unset keys with the why beside each, never overwrites a set one, quotes values dotenv would misread; the walk renders the five doctor steps in roadmap order, states the sandbox degradation the factory only logs, defaults to the offline echo pair with the no-key truth spoken, ends at the scaffold door printed never run; non-interactive default with --interactive the asking half; exit 0/1/2, refusals named, runtime built before any write; 17 tests; 0b7880e the door at main.py's end-append (zero drift of the ~30 cited lines above), 4 door tests; 7225c42 the docs — configuration guide, cli.md beside paa agent, README quick start opens with paa init). Branch gates: ruff 0, mypy 247 files 0, cli+config+conventions 260 passed |
| W9B-2 | subagent (feat/otel) | observability validated (C5.5, polish roadmap §4 row 1) | **done** | 5 green commits on feat/otel with TWO real findings found and fixed: FINDING 1 (3c35c95) — observability was dead wiring from the runtime's side (no span ever created, no run row ever written outside the package's own tests); Runtime.run now opens the task.run span carrying correlation_id, binds the log context, writes the execution-run row keyed by the span's trace id (row failures swallowed — telemetry must never fail the run it observes), the orchestrator nests task.execute with ERROR on failure; FINDING 2 (221109a) — the OTLP bridge destroyed span identity at egress (every finished span re-run through start_as_current_span AFTER it ended — fresh trace id, no parent); the bridge is identity-preserving now (id generator fed from a ContextVar, NonRecordingSpan parent, wall-clock re-anchor, ALWAYS_ON because the ring decided); 6040a02 the SPAN-to-EVENT correspondence asserted ledger-first (3 tests: committed join, per-run trace ids, the error half); 2493b06 the OTLP wire proof over a real socket (threading HTTP receiver, protobuf-decoded, trace ids byte-identical, extra-gated skip by name); a3ae6d5 the docs truth — 'built but untested, exercised nowhere' replaced with the wired door + 190 tests + the wire proof, the 126-citation insert-shift re-anchor, and the one historical runtime.py line-209 quote kept in a non-citation form. Branch gates: ruff 0, mypy 246 files 0, conventions+observability+runtime 247 passed |
| W9B-3 | orchestrator | the Docker live-server pass (polish roadmap §4 row 2): the operator-run confirmation CI cannot substitute for — build the harness + runbook (`scripts/live_server_pass.py` + docs/operations section) that drives `paa serve` under the compose topology with the live S3/postgres stack, checks the health surface, runs one green loop end-to-end, and emits a pass/fail report with evidence; the sandbox has no Docker, so the pass itself is the operator's to run and the harness is tested mocked | **done** | 66bc42c: six named checks each carrying evidence (compose-up, health, backends — the live substrate pinned to PostgresDatabase/RedisMessageQueue/QdrantVectorStore with the laptop fallbacks NAMED when seen, daemon-loop — one signal to a terminal sync_status through the daemon's own 1.0s loop, never a forced drain, memory-read, sandbox — the container's own doctor so a silent subprocess degradation cannot look healthy) + opt-in --with-task (a model-less deployment is legitimate); a check that cannot run refuses exit 1 named — the fail-closed rule; the two seams (Fetcher, ComposeRunner) injectable, 18 tests against fakes shaped like the real surfaces (green path, every refusal shape, fail-closed sequencing, the loopback audit at the script's own edge); deployment+conventions suites 177 passed; the runbook in docs/operations, the README row honest |
| W9B-4 | subagent (feat/themes) | themes as data (polish roadmap §2) | **done** | 5 green commits on feat/themes (5c1fc57 the theme model + builtins with the default pinned to today's literals by regression test; b73ac05 the loader in the overlay's shape — every key validated against the closed token inventory, unknown keys refuse at load naming file+key, values validated against the renderer that draws them with suppress-capable attributes refused; 14b551d the rendering seam — dashboard/chat/runner read through the active theme, no layout changes; f98b213 the doors `paa chat --theme` + `paa tui --theme` with named refusals and the plain-loop refusal, plus the 23-doc citation re-anchor for the 60 new cli lines). The boundary made mechanical: the token inventory carries only colour slots — no layout/verbosity/content field exists to set. Branch gates: ruff 0, mypy 247 files 0, tui+cli 174 passed, conventions 36 passed |
| W9B-5 | subagent (feat/docssite) | the docs site (polish roadmap §3) | **done** | 2 green commits on feat/docssite (1f69e7e the citation graph moved to paa.docsgraph — one implementation, the conventions suite imports it back; 400fa10 the generator + the gate: render.py renders the conventions-scoped corpus as HTML pages with the generated index, the matrix page from authoring.md's own section, the ADR index page, nav and per-page source links; links.py turns every path:line citation into a cross-link — in-site when the cited file renders, an exact line-anchored GitHub URL otherwise; layout.py is markup/CSS/labels only with the no-prose boundary walked by the gate — module-level constants, docstrings excluded, limits stated; the door `python -m paa.docssite --check` runs the four gates — defects, determinism (106 pages identical), 1669 citation links hold, the no-prose walk — and --out writes the git-ignored tree; 54 tests incl. the gate-door tests; the docsgraph extension the cross-links need, conventions 37 passed) |
| W9B-INT | orchestrator | integration on wave-9b: merges, the full gate, board evidence, push, CI green | **done** | the five-way merge in overlap order (otel → themes → init → docssite, with the themes and docssite tails merged after the stale remote-tracking refs were refreshed — the first pass had merged branches at pre-push heads); the merge's own fixes: the six double-re-anchor conflicts resolved by re-reading the merged tree (runtime/orchestrator numbers keep the otel shifts, cli numbers take the themes shifts, and the citations both sides had already let rot — adr/0036's P-001 drain sites, the Daemon construction, the audit's submit chain — re-pointed at their real content, one chain one truth with component-interactions); the bridge's IdGenerator ignore for the dev-shape mypy; the board's own evidence row un-cited; local full gate: ruff (src tests) 0, mypy 255 files 0 issues, full suite exit 0 **5,630 passed / 246 env-gated skips / 1 xfailed** (no service containers this session — CI's gate (all) is the authority there); the README status block regenerated (255 files / 111,333 lines / 5,875 collected). The runner round: run 46444449712 on c31eec1 failed twice — (1) minimal, 2 failures: the chat theme-flow tests sat behind the door's Textual probe (the door refuses before the captured runner without the [tui] extra) — they now skip loudly by name where the extra is absent, the OTLP-wire-proof pattern; (2) gate (all), 1 failure: the bridge's IdGenerator ignore was the dev shape's alone and became unused with the extra installed — the code list now carries both ([misc,unused-ignore]), verified green in BOTH shapes locally; run 46446920921 on f078286 fixed both gates and failed only status (--check) — the runner round's own line moves (the exact failure mode that job exists to catch), regenerated. **CLOSED GREEN: run 46450751684 on e4857a0 — all five jobs: gate (minimal), gate (dev), gate (all), status (--check), embed image separation all success** |

### Archived campaign: T-VERIFY (2026-11-24, complete)

See git history 5e0a0d8..8d4eecf and the delivered satisfaction report
(paa-pipeline-platform-spec-satisfaction-report.pdf). T-VERIFY-1..3d all done;
deliverables: paa-pipeline-platform-work.patch, paa-format-patch-series/ (16),
the report PDF, this board.

### (archived) T-VERIFY — task rows (2026-11-24)

Owner ask was: check whether `docs/plans/2026-11-21-pipeline-platform-spec.md` (the
uploaded copy is byte-identical) is satisfied on `main`, and deliver the `.patch`
files plus a done/left report. Audit range: `5e0a0d8..8d4eecf` (16 commits:
P0 → P1.1 → P1.2 → SPEC-2 W4 C4.1–C4.7 → W5 C5.2–C5.5 close).

| Task ID | Agent | Assignment | Status | Evidence / notes |
|---|---|---|---|---|
| T-VERIFY-1 | orchestrator | Audit the spec phase-by-phase; produce the report | **done** | report built, QA'd (pdf_qa WARN-only, stat-box false positives), visually verified by subagents |
| T-VERIFY-2a | subagent | Full-suite chunk A (storage, coder, cli, tui, runtime, core, daemon, integration — 1,561 tests) | **verified** | `1318 passed, 244 skipped in 46.71s`, exit 0. Note: the 2 cold-start budget tests in `tests/tui/test_chat_startup.py` flake under CPU contention (wall-clock import budget 2.0 s) and pass in isolation/clean runs — load-induced, not regressions. |
| T-VERIFY-2b | subagent | Full-suite chunk B (validation, context, memory, sandbox — 1,435 tests) | **verified** | `1435 passed in 68.13s`, exit 0; sandbox kill -9 drills all green |
| T-VERIFY-2c | subagent | Full-suite chunk C (models, agents, observability, ledger, deployment, skills, chat, api, mcp_server, conventions, pipelines, marketplace, improvement, root — 1,485 tests) | **verified** | `1484 passed, 1 xfailed in 140.40s`, exit 0; the xfail is the known LOCKDOWN air-gap ordering decision (`tests/agents/test_policy.py::TestLockdown`) |
| T-VERIFY-3b | subagent | Visual QA of the 12-page report (all pages read as images) | **verified** | PASS: no duplication/blank/placeholder/overlap; TOC 16/16 page numbers match footers; 3 cosmetic findings |
| T-VERIFY-3c | subagent | Re-check after cosmetic fixes (caption orphan, status-column breaks, filename wrap) | **verified** | caption + status fixed; filename fixed after column widening (text-layer verified one line) |
| T-VERIFY-3d | subagent | Content-accuracy review of the report against the tree | **verified** | APPROVED after fixes: caught 5 stale/misread numbers (base.py 508→518, ADR-0051 166→172, orchestrator churn −575 → net −355, test_session 201 tests is the directory not the file, mcp.py +630 → +546/−84); all corrected and regenerated |

### Verified-facts register (do not re-verify; cite instead)

- P0.4 spike: `scripts/pipeline_journal_spike.py` → 11 PASS, exit 0 (replay serves
  recorded results with zero re-execution; a changed call is flagged DIVERGED).
- P0.3 manifest check: `scripts/pipeline_manifest_check.py` → all tighten-only
  widening rejections PASS, exit 0.
- P0.5: `docs/EXTENSIBILITY_PIPELINES.md` carries the superseded banner and the
  corrected test count.
- P1.1/P1.2 artifacts exist: `src/paa/pipelines/base.py` (518 lines: `Pipeline`,
  `CapabilityFacade`, `CapabilityToken`/`CapabilitySet`, `compute_grants`,
  divergence/unknown-outcome errors), `src/paa/pipelines/builtin.py` (808 lines:
  `PipelineHost`, `BuiltinPipelineFacade`, `BuiltinPlanExecuteCritique`;
  `src/paa/agents/orchestrator.py` net -355 lines, 1,212 to 857).
- SPEC-2 W4 live: `paa chat --plain` echo-model two-turn recall works (fact stored
  turn 1, recalled turn 2); `scripts/mcp_stdio_smoke.py` → SMOKE OK (6 tools,
  `chat_send`, remember→search hit, spawn path per `docs/interfaces/mcp-server.md`).
- Gates: mypy `src/paa` → 0 issues in 173 files at the 2026-11-24 capture;
  re-measured 2026-12-18 as **267 `src/paa` files** (the module count grew with the
  coder/eval/record/acp additions). ruff `src tests` → clean.
  ruff 0.17.6 flags 13 findings under `scripts/` (F401, RUF002 en-dash) — version
  drift + scope: the documented gate is `ruff check src tests`, which passes.
  Re-measured 2026-12-21 post-PR-#70 (the 20261221-completion baseline, recorded
  at docs/agent-ops/20261221-completion/00-mission.md:7-9; source count re-run
  by this agent: `find src -name '*.py' | wc -l` → 305): mypy `src` → no issues
  in 305 source files; ruff `src tests` → clean; `scripts/status.py --check` →
  README block matches (re-run by this agent 2026-12-21, exit 0).
- Collection: re-collected 2026-12-21 post-PR-#70: **9,250 tests**
  (`pytest --collect-only -q -o addopts=""` → "9250 tests collected in 39.11s",
  re-run by this agent). The 2026-12-18 figure: **8,096 tests collected
  (verified 2026-12-18 via `pytest --collect-only -q -o addopts=""`)**; the
  2026-11-24 snapshot below is kept
  for provenance: 4,481 collected, **full-suite result (chunked, 2026-11-24): 4,237 passed /
  243 env-gated skipped / 1 xfailed / 0 failed** (chunk A 1,318+244, chunk B
  1,435, chunk C 1,484+1x) — an exact match with the W5 close claim in
  `docs/plans/2026-11-21-next-spec-2.md`.
- ADR-recorded decisions for the spec's §12 open questions: R3 default + R2 kept
  for the built-in (ADR-0050); `ctx.use_skill` reuses `TOOL_CALL_*` (ADR-0051);
  tighten-only overlays (ADR-0052). Still open: NDJSON-vs-LSP framing and first
  non-Python language (both P3-time), first outside author (P5 gate), sequencing
  deltas documented in the SPEC-2 plan §2.

### Known left (vs the spec's phases) — do not re-derive

- ~~P1.3, P1.5, P2, P4-lite, conformance v0~~ → **done in Wave 6** (C6.1-C6.6;
  the rule of three was met: builtin + chat + coder.tool-loop on the facade).
- ~~P1.4 (observe as pipeline #4)~~ → **done in Wave 7** (C7.1, landed: `builtin.observe`
  on the facade, `resume="none"`, `evidence_tier="T1"`, conformance ×4;
  gate evidence is in the W7 row above).
- ~~H3.1 (attested change bundle + `paa verify`)~~ → **done in Wave 7** (C7.2,
  landed: `paa-attest-bundle/1`, `paa attest build|pr`, `paa verify` offline,
  hardened here — algorithm-aware signature dispatch, hostile-manifest
  verdicts, git option injection closed; gate evidence is in the W7 row above).
- Wave 7 rest: ~~C7.3 `paa record`~~ → **done in Wave 7** (C7.3, landed by this
  merge: `paa-record/1` chain, the MCP policy proxy, the SandboxSession wrap,
  the attested bundle at close — `paa record run|proxy|verify`). ~~C7.4 evals~~,
  ~~C7.5 `paa thread`~~, ~~C7.6 ACP v1~~ → **done in Wave 7** on the wave-7f
  integration branch: C7.4 the cross-harness eval harness (`paa eval`, five
  tasks × two adapters, deterministic four-check scoring), C7.5 the local-first
  control plane (`paa thread`, content-addressed handoff packets, four ledger
  event types, mid-thread harness swap with the chain unbroken), C7.6 ACP v1
  (`paa acp serve` + the mediated client on the shared framing kit, ADR-0053).
  **Wave 7 is closed — all six rows landed.**
- ~~P3 (RPC host/protocol), the P6 mcp-host adapter, P7 (authoring kit)~~ →
  **done in Wave 9** (C9.3 the RPC host + ADR-0055 freezing `paa-pipeline/1`,
  C9.4 `builtin.mcp-host`, C9.5 the authoring kit); the hosted marketplace
  (P5) shipped on the operator's explicit order (C9.1) — the ask lifted the gate.
- ~~P4 (CI enforcement hardening): the verifier-side `paa verify
  --expect-head` (A-009) and the trusted workflow_run pattern~~ → **done
  2026-12-17, PR #31** (the P4 campaign row above); branch protection
  carries `bundle-verify (trusted)`; the tamper drill (PR #33, closed
  unmerged) is the live acceptance evidence.
- ~~P5 (the integration spikes)~~ → **the spike round done 2026-12-17,
  PR #32**: the droid adapter registered (T1, version-ranged) with the
  authenticated continuation named; CodeLayer documented honestly as a
  non-integration until an operator session.
- P3's real run (G1) + P6 (pilot, kill gate G-B) + P7 (team product) stay
  operator-gated by the plan's own rules: reviewer, Docker host, recruitment
  (the model-key item resolved 2026-12-18 — the supplied OpenRouter key
  recovered and verified, plan 2026-12-18 §0.6). The instruments are in place
  (run book, reviewer sheet, live_server_pass, ADR-0058 proposals, the droid
  continuation).
- ~~P5-lite (the `pipeline` package kind, local-dir + pinned-git distribution,
  signed `.paapkg` through the five gates)~~ → **done in Wave 8** (C8.6); publishing
  to a hub and the loop economy followed in Wave 9 (C9.1) — what stays conditional
  is the commercial layer (payments, reputation), not signed distribution.
- C5.1/G1 real-model S1: model-key side RESOLVED 2026-12-18 (the supplied
  OpenRouter key had one stray trailing hex digit; the recovered key verified
  working and the registry-path run is green on five free models via
  `scripts/openrouter_free_probe.py` — plan 2026-12-18 §0.6); the run book's
  harness + operator session remain,
  `docs/operations/2026-11-09-next-spec/g1-decision.md`.
- Track B rule 2 (zero open MEDIUMs in boundary modules): **MET 2026-12-17, PR #35**
  — the W0-INV reconciliation found all 30 boundary MEDIUMs already fixed live; the
  ledger now says so (31 rows FIXED-ON-TOUCH, `line_after_pull` re-anchored). The
  number to report from now on is the boundary count (zero), not total REMAINING
  (568: 180 off-boundary MEDIUMs for module batches, 388 LOWs for themed sweeps).
- **Tail closed 2026-12-18 (PRs #37–#45): the old "568 remaining" figure is dead —
  ALL 673 audit findings now carry a terminal status** (41 FIXED-PR5 + 33 FIXED-P1 +
  586 FIXED-ON-TOUCH + 13 WONTFIX-DOCUMENTED); the running count and per-row
  dispositions live in `docs/audit/remediation/progress.md`.


### Deliverables of the Wave 7 campaign (download/ artifacts)

- **The Wave 7 deliverables lived outside the repository** (under the sandbox's
  `download/` directory, not in git): the combined patch/bundle, the per-commit
  patch series, the demo bundles (observe, attest, record, eval, thread, acp) and
  the satisfaction-report PDF. **None of them are reproducible from a fresh clone** —
  the artifacts were never committed, and only this board and the campaign reports
  (under `docs/agent-ops/archive/`) record that they once existed. Do not cite them
  as evidence a reader can check.

### Archive (finished rows)

### Closed campaign: AMBIENT-ORCHESTRATOR — the ambient orchestrator spec + the docs-truth sweep (2026-12-18, merged as the feat/ambient-orchestrator-v1 PR)

- Plan: `docs/plans/archive/2026-12-18-ambient-orchestrator.md` (archived 2026-12-21); ADRs 0059-0062; campaign
  summary `docs/agent-ops/20261218-ambient-orchestrator/SUMMARY.md`.
- Landed: shell protected-path enforcement + adversarial suite (flag True);
  thread crash truth + the worktree merge gate; SubagentManifest + the
  deterministic dispatcher; verified harness rows claude-code/codex/opencode;
  the ambient layer (TRIGGER_RECEIVED/ELIGIBILITY_DECIDED — the D-1 producer,
  intake guard, Telegram adapter config-gated, digest, notification policy);
  pipeline fork/diff/--pipeline + builtin.acp-client + the TypeScript SDK;
  usage surfacing + the cost ceiling + tool_call_limit grant path; the
  unattended refusal on the remaining doors; the JSONL ledger export; the
  ledger-stall watchdog (H3.3); credential broker v0; connector manifests;
  the harness engineer's config-only gate. Docs truth: the sweeps' false
  claims fixed or archived; `docs/user_guide.md` written and indexed.
- G1 resolved 2026-12-18 (operator): the model battery (`scripts/openrouter_model_battery.py` — flint 7/7 default free model, glm 6/7 with the reported 429 flakiness reproduced, lightning 6/7 fallback, on the key's 1,000-requests/day allowance) + the real harness session — opencode 1.19.6 + `recursive/flint-v1.1:free` through `paa thread run` (thread `c8abd222-6679-4161-a4c5-2aabd17cde28`): 24 s, $0 cost, artifacts verified (`ALL OK`), ledger chain ok; run harness segments with `--memory-mb 2048` and seed opencode's provider store in the workspace (HOME is pinned there). Still open (operator): P6/P7, multi-user tenancy.

### Closed campaign: INTEROP-PLATFORM — the interop completion spec, Waves 0–7 (2026-12-18 → 2026-12-21, closed — merged as PR #70)

- Plans: `docs/plans/2026-12-19-paa-master-completion-spec.md` §5 + the sub-spec
  `docs/plans/archive/2026-12-19-interop-platform-completion-spec.md` (archived
  2026-12-21); run folder
  `docs/agent-ops/20261218-interop-platform-pr/` (PR body + tranche README; the
  00_MASTER_PLAN/PROGRESS trackers lived outside the repo at download/interop-plan/
  and died with the recycled sandbox).
- Merged as **PR #70** (merge commit 35783ab6, 2026-12-21T11:36Z); final head
  ec78ab40 with all 10 CI checks green; CI on main post-merge success
  2026-12-21T11:36:44Z. Waves (all SHAs verified ancestors of 35783ab6 with
  `git merge-base --is-ancestor`; the audit's pre-rebase wave SHAs
  44ffe564/eff14b40/ef3e4d1c/e13e8878 do not resolve in-repo): W1 delegated
  authority f2524f57/6308d045/054a1a3c (+review closes 64495495/6be14a6d);
  W2 external dispatch 4c5b62b0/62fdf5a1; W3 pipeline RPC a3626cb1/73c0036a;
  W4 specialist packages 5debe3ab/41f58ff9/2058008d/bcad1a9b/8cefbbda; W5
  discovery+negotiation 0664698f/241d6c59/59186669/4ac713e7; W6 typed multimodal
  6b72c049/c87cc9af/29b7883b/e9e195eb/a773de7f; W7 conformance+evals
  20fa8484/8ecc01b4/e7194f7a.
- Residual debt carried to the 20261221-completion run's C-list C1–C7
  (00-mission.md; C1–C6 land in that run's Waves 2–3, C7 deferred with its
  gate — D-004). Operator-gated, untouched: §10.5 credential-backed vendor
  OpenCode smoke, §16.7 live evidence, Droid authenticated continuation,
  ADR-0058 confirmations (ADR-0058 stays Proposed — the operator's sheet).
- Known drift at merge: docs/agent-ops/CODE_MAP.md anchors predate the
  review-fix insertions — 15 broken refs (`scripts/verify_code_map_refs.py`,
  re-run 2026-12-21); re-pin was task B2 of the 20261221-completion run and
  landed in-run (W1-IMPL-01, commit 8dbe7443; verifier now exits 0).

### Closed campaign: P2-MEDIUM-VERIFY — the audit ledger's MEDIUM reconciliation, all 180 rows (2026-12-18, closed — waves landed as PRs #37/#38/#39/#40 + the bookkeeping PR)

- Run dir: `docs/agent-ops/archive/20261218-p2m-verify/`; plan basis:
  `docs/audit/remediation/phase-p2-p3-medium-low.md` (the P2 module-batch recipe).
  Branches: `ops/20261218-p2m-verify-w1` (wave 1 bookkeeping, PR #37) and the
  batch branches `audit/p2m-cli` (PR #38), `audit/p2m-agents-improvement` (PR #39),
  `audit/p2m-small` (PR #40), plus this bookkeeping branch (waves 2-4).
- Scope: ALL 180 open MEDIUM rows (storage, tui, coder, cli, pipelines, skills,
  models, memory, validation, marketplace, agents, improvement, tests, chat,
  evals, thread, acp, api, config, improve, observability, observe, runtime,
  core, docssite, context, docsgraph, mcp, paa_pipeline, deploy, pyproject,
  .env.example) — verified module batch by module batch by twelve isolated-worktree
  subagent runs against the live tree (handling code read per row, covering tests
  run; the tests slice additionally mutation-checked its covering tests).
- Verdict: 179 of 180 ALREADY-FIXED by the earlier WS-M1..M15 series and the
  recovery re-applies — the rows had never been flipped. The two real finds:
  **row 88** (`StrategicPlanner.plan` was free against the context budget —
  fixed test-first, `bb7d502`) and the missing covering-test pins (rows 75/77/
  111/134/149/202). Row 82 is `WONTFIX-DOCUMENTED` per the plan's judgement rule.
- Disposition: rows flipped to `FIXED-ON-TOUCH` with fix commits cited; evidence
  per row in `reports/W1-*.md` / `W2.md` / `W3.md` / `W4.md`; remediation README
  and progress.md updated. **MEDIUMs remaining: zero.** The open ledger is the
  388 LOWs for the P3 themed sweeps.
- **LOW sweep (2026-12-18, waves L01-L12, PRs #42/#43/#44 + the bookkeeping PR):**
  all 388 open LOW rows dispositioned — 369 verified fixed live (≈84 covering-test
  pins added, test-only commits), 6 REAL fixed in the sweep (rows 576/577/578 tui,
  339 cli, 674 + 293 doc truths), 12 `WONTFIX-DOCUMENTED` with rationale (row 288
  carries the `--host-uds` least-privilege recipe as backlog). Evidence per batch:
  `reports/W5-low.md`. **Every one of the 673 audit findings now carries a terminal
  status (41 FIXED-PR5 + 33 FIXED-P1 + 586 FIXED-ON-TOUCH + 13 WONTFIX-DOCUMENTED)
  — the remediation campaign is complete.**


### Archived campaign: EVRT — the evidence-runtime implementation (2026-12-13, closed 2026-12-14)

- Run dir: `docs/agent-ops/archive/20261204-evidence-runtime/` (SUMMARY.md is the close-out; plan:
  `docs/plans/2026-12-13-evidence-runtime-implementation.md`; spec: `NEW_PRODUCT_SPEC.md`).
- All five wave gates DONE and merged: W1R reconcile+pin (T-000/T-002R, PR #12), W2
  authority+harness (T-005 policy profiles, T-006 claude-code adapter, PR #13), W2.5
  eval pinning (T-007, PR #14), W3 report layer (T-008 the 11-item run summary, T-009
  `paa-report/1`, PR #15), W4 review+CI+metrics (T-010 the independent review stage,
  T-011 the fail-closed GitHub Action, T-012 tail metrics, PR #16), W5 repo policy
  (T-013 `paa-repo-policy/1`, PR #17); close-out PR #18 (e545bed).
- Final evidence at the close: every BLOCKER/MAJOR review finding FIXED with fail-before
  evidence (W4: 5 MAJORs; W5: 3 MAJORs + the report-claim CORRECTION), dispositions in
  the ledger; two live CI runs at 17/17; final gate at 3d74f34 green (ruff 0 / mypy 0 in
  267 files / full pytest exit 0 / status --check green).
- Residual, operator-gated by design: §10 pilot criteria, §11 open decisions, the
  verifier-side `paa verify --expect-head` (A-009, designated additive follow-up), the
  trusted-checkout workflow_run/merge-queue pattern, P2 / multi-user G1 / H4 / H5 gates.

### Closed campaign: P4-CI-ENFORCEMENT — the next-phases spec, Phase 4 (2026-12-17, closed — merged as PR #31)

- Run dir: `docs/agent-ops/archive/20261217-p4-ci-enforcement/`; adopted plan:
  `docs/plans/2026-12-15-paa-next-phases.md` §6 (P4-1..P4-4). Branch:
  `ops/20261217-p4-ci-enforcement` @ BASE `195fdf1`; merged as `eac791f`.
- Scope: the verifier-side `paa verify --expect-head` door (A-009, both
  doors now bind; the composite action passes the option; the default paa_pin
  hardened to the WS-1 40-hex digest), the trusted `workflow_run` gate
  (`bundle-verify-required.yml`: file from the default branch, artifact
  consumed BY RUN ID, the `bundle-verify (trusted)` check-run posting with
  the A-010 named-skip vocabulary), the shape tests + the executed-script
  tests (16, stubbed curl), the marketplace readiness checklist, and the
  Track B boundary disposition (6 fixed-with-tests / 17 open, the zero-by-P4
  target honestly not met).
- REV-1 APPROVE-WITH-CHANGES with both majors fixed in-campaign (the probe's
  stdin double-feed — found by EXECUTING the script; the skipped→green
  mapping). Branch protection now requires 9 contexts including
  `bundle-verify (trusted)`.
- Live evidence after merge: PR #32 carried the trusted gate's first real
  run (absent-honest → neutral named-skip check, satisfies protection,
  PR merged); the tamper drill PR #33 proved the acceptance line — its own
  gate tampered green, the trusted check RED (`trust material unavailable` —
  the repo has no ATTEST_SIGNER_PUBLIC_KEY_B64 secret yet, the named
  fail-closed refusal), BLOCKED, closed unmerged. Full close-out in the
  campaign SUMMARY.md.

### Closed campaign: P3-RUNNABLE + P5-SPIKES — Phases 3 (runnable subset) and 5 (2026-12-17, closed — merged as PR #32)

- Run dirs: `docs/agent-ops/archive/20261217-p3-runnable-drills/`,
  `docs/agent-ops/archive/20261217-p5-integration-spikes/`; merged as `2f35022d`.
- P3 scope: the G1 drill floor live (kill −9 → truthful partial record;
  flipped byte → named refusal; non-cooperating harness → T1 floor with
  zero mediated events; clean-machine verify from the built wheel —
  container deviation stated), the missing-backend honesty fix (drill
  catch, 2 tests), the reviewer sheet, ADR-0058 (the nine §11 defaults,
  PROPOSED — owner confirms), the operator-gated items documented with
  their instruments. Evidence pack:
  `docs/operations/2026-12-17-g1-evidence/`.
- P5 scope: the droid spike (installer inspected not piped; wrap proven T1
  live; ACP handshake to droid's named auth refusal; the DROID adapter
  registered observed/T1 with version range + FACTORY_API_KEY allowlist +
  launcher + 8 stub tests) and the CodeLayer statement (the three wrappers,
  the approval-coexistence question, the honest negative result).
- Operator-gated remainder, do not re-derive: the real G1 harness run (the
  model-key side resolved 2026-12-18 — plan 2026-12-18 §0.6; the harness
  session remains),
  the reviewer's five answers, live_server_pass on a Docker host, the
  ADR-0058 confirmations, and the droid authenticated continuation
  (FACTORY_API_KEY). P6 (pilot recruitment, kill gate G-B) is human-gated
  by design; P7 waits on G-B.

### Closed campaign: P2-CONTAINMENT-HONESTY — the next-phases spec, Phase 2 (2026-12-17, closed — merged as PR #28)

- Run dir: `docs/agent-ops/archive/20261217-p2-containment-honesty/`; adopted plan:
  `docs/plans/2026-12-15-paa-next-phases.md` §4 (P2-1..P2-6; D2/D3/D4 by the
  plan's recommendations). Branch: `ops/20261217-p2-containment-honesty` @ BASE
  `5f8b2c9`.
- Scope: the unattended advisory-containment refusal (P2-1), the isolation
  fact on the bundle/doctor/report surfaces (P2-2), the cross-process
  RecursionGuard wiring (P2-3), the per-run tool-call quota with a ledger
  record (P2-4), API bearer auth on the mutating routes (P2-5), the lockdown
  reorder + the four pattern widenings (P2-6).
- Verification: every workstream fail-first RED at BASE; independent review
  REV-1 APPROVE-WITH-CHANGES (1B/2M/7m/4n) with the blocker + both majors
  FIXED in the improvement pass (598f408); ruff clean; mypy clean (269
  files); conventions 76/76 after ~90 citation re-anchors; status --check
  green (regen committed); full-suite numbers in the PR body.
- Status: **CLOSED — merged as PR #28** (`9c8f818`, 2026-12-16T22:41:53Z); CI
  16/16 green pre-merge on head `751593d` (the gate-minimal shape caught one
  unguarded uvicorn import in the new serve tests; the api-extra skip guard
  landed and the rerun went green). Disclosed: the cost ceiling (no
  signal at the recorder seam), the mandate-event v1 decision, the other
  unattended doors, `Scope.tool_call_limit`'s missing API grant path — all
  recorded in SUMMARY.md with reasons.

- Run dir: `docs/agent-ops/archive/20261215-p1-make-undo-real/`; adopted plan:
  `docs/plans/2026-12-15-paa-next-phases.md` §3 (this campaign executes Phase 1 only;
  Phase 2 is next). Branch: `ops/20261215-p1-make-undo-real` @ BASE `35def25`.
- Scope: P-101..P-107 + acceptance 1-8 — the coder file-tool effect producers
  (payload v2, `file_delete`), shell `workspace_drift` (D1 option A), both pipeline
  completion doors, the rollback dry-run/`--yes`/`--coarse` UX (the coarse restore
  executes inside the one walk), the capture limits (1 MiB cap, posture seam, per-path
  lock, symlink-as-link), the classification registry + structural guard, and the
  README/docs coverage matrix.
- Verification: final local gate green 2026-12-16 — ruff clean, mypy clean (269 files),
  pytest 7,461 passed / 246 skipped / 2 xfailed / 0 failed (7,709 collected),
  status --check green, docs lock 11/11; W2-FIN-01 integration verdict **GO** (plan
  acceptance 8/8 + 1 disclosed operator-run gap: the demo-run exit criterion);
  reviews REV-01 APPROVE-WITH-CHANGES (DO-NOWs all landed) / TREV-01 APPROVE (15/17
  mutants caught). Run interrupted twice by infra and recovered both times (insured
  backups + recovery agents; the lost untracked files recreated with fail-first
  evidence) — see SUMMARY.md.
- Status: **CLOSED — merged as PR #24** (merge commit `10ae2aac`, 2026-12-16T10:08:45Z);
  CI 16/16 green pre-merge on head `3e04e9f8` (required 8/8: gate minimal/dev/all,
  status --check, coverage floor 84, pip-audit, packaging, embed separation);
  post-merge verify on main: ruff clean / mypy clean 269 files / status --check green /
  main CI run 49771581782 success 15m21s. Rider merges in the same close-out:
  PR #19 conflict resolution (`f914acbd` zero-delta vs main) merged as `f7dd5e05`;
  design-lab PR #23 merged as `f7aaacc4`. Phase 2 (Containment honesty, P2-1..P2-6)
  is the next campaign — plan §4. The PAT-rotation operator item (P0-1/A-001) stays open.

### Closed campaign: P0-SAFETY-HYGIENE — the next-phases spec, Phase 0 (2026-12-15, merged as PR #21)

- Run dir: `docs/agent-ops/archive/20261215-p0-safety-hygiene/`; adopted plan:
  `docs/plans/2026-12-15-paa-next-phases.md` (P0→P7; this campaign executes Phase 0 only).
  Branch: `ops/20261215-p0-safety-hygiene` @ BASE `1b534b6`; wave 1 closed green; wave 2 opened at `9f8de28` — the board moved to this file during wave 2 (2026-12-15).
- Scope: P0-2..P0-8 agent-executable items (gitignore + `.coverage` untrack, npm pin,
  F-17-07 parity refusal, doc truth sweep, AGENTS.md shrink + board move, dynamic test
  creds, `uv.lock`). P0-1 (PAT rotation) is operator-owned and stays open; the SPEC 2
  approval flip stays with the owner (decision D7).
- Workflow: the wave-orchestrator skill + `paa-agent-ops` + `paa-quality-gate`. Wave 0 =
  read-only investigation (W0-INV-01, W0-INV-02) + independent plan review (W0-REV-PLAN);
  Wave 1 = surface fixes (F-17-07, hygiene trio, doc sweep); Wave 2 = board move +
  lockfile (the two DEEP items). Evidence: run ledger, `gates/`, `reports/`.

### Closed campaign: TRACKB-BOUNDARY-MEDIUMS — the plan §9 rule-2 reconciliation (2026-12-17, closed — merged as PR #35)

- Run dir: `docs/agent-ops/archive/20261217-trackb-boundary-mediums/`; merged as `15740d1`.
- W0-INV verified all 30 boundary-module REMAINING MEDIUMs against the live tree
  (`1edf7c9`): **all 30 were already fixed** (fixes landed in earlier campaigns
  without the rows being flipped); row-by-row file:line evidence, covering tests,
  blame-cited commits. Two DECIDED residuals recorded (row 3 `warn` decides nothing
  by design; row 23's three-homes recursion split).
- The flip: 31 ledger rows (30 MEDIUM + the co-site LOW) → `FIXED-ON-TOUCH`,
  `line_after_pull` re-anchored to the handling code, `fix_commits` cited; README
  status table gains the on-touch column (673 → 105 fixed / 568 remaining).
  **Boundary MEDIUMs remaining: zero** — the §9 rule-2 target, measured against live
  code. Track B rule 5 from now on: report the boundary count (zero), not 568.
- The one coverage gap closed: the `paa attest build` CLI-door test (a group-readable
  key refused, exit 2, no traceback; the fallback flag never softens a permission
  refusal) — plus the README status regen CI's status job caught (7,817 → 7,819).
- The 180 open MEDIUMs sit outside the boundary; the 388 LOWs wait for the P3 themed
  sweeps / judgement triage (Track B rules 3-4).
