<!-- ORCH-DIGEST:START -->
agent: W1-IMPL-304 | role: IMPL | task: W1-IMPL-304 | issue: #304
status: PARTIAL (every brief item done; "DONE under D4" — the live check is deliberately NOT run, opencode posture stays unverified)
code_commits: b157f97b (Step 0 merge) · 3eb27deb · aeae708f · 387f3c87 | files_changed: 9 (src/paa/thread/harness.py, src/paa/agents/manifest.py, src/paa/acp/client.py, src/paa/cli/acp.py, tests/acp/test_client_mediation.py, tests/acp/test_opencode_permission_ask_live.py, tests/thread/test_harness_rows.py, README.md, CHANGELOG.md)
tests: added 2 (TestTheRealWriteAskShape), changed 4 (3 parametrised row pins + the live test body); scoped run: pytest tests/acp tests/thread -o addopts="" -q -> 542 passed, 4 skipped; ruff 0 / mypy 0 / tests/conventions 277 passed / status --check OK
findings: BLOCKER 0 | MAJOR 1 (F-1 escalated, not fixed: allow_always-before-allow_once over-grant in _select_permission_option) | MINOR 1 (F-2 accept_edits vs edit) | NIT 4 (§11)
verdict: N/A (implementer)
ownership_violations: none
deferred_dependencies: 1 (D-1: a pipe-level fake-agent case needs a new tests/acp/fake_agent.py scenario — outside write-set; NEED posted)
out_of_scope_findings: 6
least_confident_about: vendor-flag semantics behind approval_mode="auto-accept" (acceptEdits / -s workspace-write are [ASSUMED], unprobed) and whether the forwarded env satisfies a real opencode install (live test unrun by D4)
confidence: med-high (protocol/source facts and gate results verified; live posture unverified by decision)
<!-- ORCH-DIGEST:END -->

# W1-IMPL-304 — Implementation report — issue #304 (extend PR #548)

Run 20261229-issues, wave 1. Implementer W1-IMPL-304. Worktree
`/home/z/projects/PAA/wt/fix-304-acp-residual`, branch `fix/304-acp-write-terminal-residual`.
Brief: `briefs/W1-IMPL-304.md`; common: `briefs/W1-COMMON.md`; standing orders binding.
Operator decision D4 is binding: documentation + fake-agent mediation test; the opencode row's
posture stays "unverified"; NO live opencode run; do NOT advertise `fs.writeTextFile`/`terminal`.

Evidence tags per STANDING-ORDERS §6. Line numbers are re-verified in this worktree after Step 0.

## 0. Reading log (in the mandated order)

1. Brief `W1-IMPL-304.md`, `W1-COMMON.md`, `STANDING-ORDERS.md`, `REPORT-TEMPLATES.md` — read.
2. `AGENTS.md` (worktree, in full, 575 lines) — read.
3. `W0-INV-05-issue304.md` §3 (A.1–A.4), §5.3, §8, §12, §13 — read. The report's paths are
   `main@8eeaf897` / PR `f12ce287`; every one is treated as a hypothesis to re-verify below.

## 1. Task and acceptance criteria (restated)

Complete PR #548 so it can honestly close #304 under D4:

| # | Criterion (from the brief "Scope") | Where it lands |
|---|---|---|
| S0 | Bring the branch up to date: `git fetch origin` + `git merge origin/main`, conflicts resolved ONLY as listed | merge commit |
| S1 | Live test forwards credentials/state from explicitly operator-provided env names; SKIPs when none configured; selects `TOOL_CALL_PROPOSED` rows with `payload["tool"] == "edit"`; asserts `end_turn`; keeps `assert not written` | `tests/acp/test_opencode_permission_ask_live.py` |
| S2 | `approval_mode` set to its honest value on each ACP-capable row (opencode: `None` + D4 reason; claude-code/codex: CLI posture); drop "if driven via ACP" from rows with no ACP path; name `OPENCODE_PERMISSION` / `permission.edit="allow"` as the posture-suppressing bypass | `src/paa/thread/harness.py`, `src/paa/agents/manifest.py` |
| S3 | Fake-agent case: ask named `"edit"` with `rawInput={filepath,diff}` and option ids `once/always/reject`; pins PAA's half of the real wire shape | `tests/acp/test_client_mediation.py` |
| S4 | Docstrings: "T2 front" → "mediated front (T1-capped until the per-agent live check passes)" | `src/paa/cli/acp.py`, `src/paa/acp/client.py` |
| S5 | `tests/thread/test_harness_rows.py` expectations updated; README STATUS regenerated; CHANGELOG bullet (Security/Changed) | those files |
| S6 | Report carries a ticket-ready note for a SEPARATE issue (terminal/write mediation surface) — not implemented | this report |

(Sections below are appended as work proceeds.)

## 2. Step 0 — bring the branch up to date (DONE, merge commit `b157f97b`)

- `[RAN git branch --show-current -> fix/304-acp-write-terminal-residual]` before every git write; `git config user.email`
  -> `100227472+devansh1012007@users.noreply.github.com` (the noreply address W1-COMMON requires).
- `[RAN git fetch origin -> origin/main 69f7650631bea056c449781ab1c1585f84a4bc75]` (the brief's main). Before the real
  merge I previewed the conflicts read-only: `[RAN git merge-tree --write-tree --name-only origin/main HEAD -> exit 1,
  conflicts exactly README.md + tests/acp/test_client_mediation.py]`, i.e. only the two files the brief lists.
- `[RAN git merge origin/main -> exit 1; UU README.md, UU tests/acp/test_client_mediation.py; everything else auto-merged]`
  (172 index entries, all `M `/`A ` from main). No other conflict → no `merge --abort` needed.
- Resolution, exactly as the brief lists:
  - README.md: `git show origin/main:README.md > README.md` (main's file wholesale), then
    `[RAN .venv/bin/python scripts/status.py --write -> "337 src files, 189,489 physical lines; 11,744 tests collected"]`
    (main's block: 11,737; +7 = the PR's 7 tests). `[RAN diff <(git show origin/main:README.md) README.md -> line 329 only]`.
  - `tests/acp/test_client_mediation.py`: conflict `:774-1039` = two adjacent end-of-file additions. Kept BOTH: main's
    `TestJournalLineageCorrelation` (batch-3, 4 tests) at the position it holds on main, then the PR's
    `test_initialize_advertises_read_only_client_capabilities` + `TestTheWriteResidual` (2 tests) appended after two
    blank lines. Evidence that nothing was lost: `[RAN diff main-file vs resolved -> "905a906,1038" (a pure append of 133
    lines)]`, `[RAN diff PR-file vs resolved -> "28a29 import uuid" + "770a772,905" (a pure insertion)]`,
    `def test_` counts `8eeaf897=35, origin/main=39, HEAD(PR)=38, merged=42 = 35+4+3`.
- `[RAN uv sync --frozen --extra dev -> exit 0]` (fastapi/hypothesis/dotenv/uvicorn bumped to the lock's pins; uv.lock and
  pyproject.toml unchanged by me — their `M ` state is main's merge).
- Confirmation runs on the merged tree: `[RAN pytest tests/acp/test_client_mediation.py --collect-only -o addopts="" -q
  -> 42 collected]`; `[RAN pytest tests/acp/test_client_mediation.py -q -p no:cacheprovider -> 42 dots, all pass]`;
  `[RAN pytest tests/acp tests/thread -o addopts="" -q -p no:cacheprovider -> 540 passed, 4 skipped in 38.23s]`
  (the 4 skips: `TestArgvMatchesTheVerifiedFacts` ×3 without the vendor binaries + the live test). Note: with the
  project's `addopts="-q ..."`, a bare `-q` hides pytest's summary line; `-o addopts=""` shows it.
- Merge commit `b157f97b` (parents `f12ce287`, `69f76506`), clean tree afterwards. No further merges will be run.

### Step 0 re-verification of W0-INV-05 hypotheses (merged tree `b157f97b`)
- `[VERIFIED src/paa/thread/harness.py:847-878]` OPENCODE row now carries `version_range=">=1.19.6,<3.0.0"` — this came
  from main (batch-3), resolving INV-05 §10's `[UNKNOWN]` "where `>=1.19.6,<3.0.0` originates": `origin/main` has it at
  its own line 853; the merge-base `8eeaf897` had `==1.19.6`. The `==1.19.6` exact gate INV-05 cited at `cli/acp.py:373`
  / `acp/opencode.py` — re-checked below in §5 before relying on it.
- The `approval_mode` field: `[VERIFIED harness.py:466-468, 518-527]` — any non-`None` value is validated against
  `_ACP_BRIDGE_APPROVAL_MODES` (`interactive`/`mediated`/`auto-accept`/`deny`, `:96-101`) on EVERY row; only the
  "must be non-None" requirement is gated on `third_party_acp_bridge` (`:554-560`). So setting it on the real rows is
  shape-checked for free.
- `docs/interfaces/opencode-support.md:13,16,25,28` cite `src/paa/thread/harness.py:741` and `:748` as "the opencode
  thread row comment / binding"; on main and on the merged tree those lines are the **claude-code** comment block
  (`[RAN git show origin/main:src/paa/thread/harness.py | sed -n 739,750p]`). Pre-existing semantic drift the lock
  cannot see (the lines exist and are non-blank). Out of scope (docs are not in my write-set); recorded in §11.

## 3. Verification that the gap exists (own evidence, before editing)

- Rows `[VERIFIED src/paa/thread/harness.py:767-771, 818-822 @b157f97b]`: claude-code and codex sentences began
  "if driven via ACP, client advertises fs.readTextFile only" while their own comments say "No ``acp`` subcommand
  exists" (`:745`, `:782`) — a path that does not exist. `approval_mode` was `None` on all three rows.
- Fake-agent pin `[VERIFIED tests/acp/fake_agent.py:236-252]`: the loopback ask is `{name: <tool_name>,
  rawInput: {command: ...}, options: allow-1 / reject-1}`; the PR drove it with `tool_name="write"` — a shape opencode
  never sends.
- opencode's real shape, re-verified from the v1.19.6 source (fetched read-only to `/tmp/w1-304/api/`, never executed):
  `[VERIFIED oc-tool_write.ts:54-64]` `ctx.ask({permission: "edit", patterns, always: ["*"], metadata: {filepath, diff}})`
  then its own `fs.writeWithDirs` — the agent writes in its own process after the ask;
  `[VERIFIED oc-acp_permission.ts:20-24]` options `once`/`allow_once`, `always`/`allow_always`, `reject`/`reject_once`;
  `[:63-70]` `toolName: permission.permission` (so `name == "edit"`) with `input: permission.metadata`
  (`rawInput == {filepath, diff}`); `[:56-59]` no `requestPermission` → auto-reject; `[:85-86, :99-115]`
  `fs/write_text_file` is a post-approval mirror only, and only if the client advertises it;
  `[VERIFIED oc-permission_index.ts:28-37]` an unmatched rule defaults to `action: "ask"`; `[:204-212]` `edit|write|
  apply_patch` map to category `"edit"`; `[VERIFIED oc-config_config.ts:559-565]` `OPENCODE_PERMISSION` JSON-merges into
  `result.permission`, and `:567-575` a `tools.write/edit/patch` boolean sets `perms.edit = "allow"|"deny"` — the
  posture-suppressing bypass now named in the opencode row.
- Live test `[VERIFIED tests/acp/test_opencode_permission_ask_live.py:53-58 @b157f97b]` passed no `env=` to
  `client.start`, while `[VERIFIED src/paa/sandbox/base.py:851, :908]` sets `HOME=<workspace>` and merges only
  `spec.env` — the child had no credential or state root (`HOME` is reserved, `:691-728`). `:68-72,80` asserted on
  ANY `TOOL_CALL_PROPOSED` row.
- "T2" wording `[VERIFIED src/paa/cli/acp.py:11,268,389; src/paa/acp/client.py:2 @b157f97b]` while all three bindings
  cap at T1 (`harness.py:762,813,864`).

## 4. Approach chosen, and what changed

Approach: finish the PR's stated scope — record postures truthfully in both registries, pin PAA's half of the REAL ask
shape at the mediation boundary, make the opt-in live check runnable-in-principle but keep it unrun (D4), and stop the
"T2" overstatement. No client behaviour was changed; nothing is advertised.

Rejected: advertising `fs.writeTextFile`/`terminal` (D4; INV-05 §5.3 — opencode uses the write mirror only post-approval
and never the terminal, so no mediation gain); changing `_select_permission_option` to prefer `*_once` (behaviour change
outside the brief's scope — escalated as F-1 below); a new `fake_agent.py` scenario (outside my write-set — NEED posted).

| File | Change | Commit |
|---|---|---|
| `src/paa/thread/harness.py` | claude-code / codex: sentence now "no ACP path (no acp subcommand): the CLI is launched with …" + `approval_mode="auto-accept"` (the launch flag's own posture); opencode: sentence names "approval_mode left None by operator decision D4 … no live opencode run … source asks under the edit category … not exercised against an installed build" and the bypass `OPENCODE_PERMISSION` / `permission.edit="allow"`; a 2-line comment in the row says `approval_mode` stays `None` on purpose. `approval_mode` field docstring (3 lines, line-neutral) no longer says "third-party ACP bridge" only. | `3eb27deb` |
| `src/paa/agents/manifest.py` | the three manifest sentences mirror the bindings verbatim | `3eb27deb` |
| `tests/thread/test_harness_rows.py` | the parametrised pin now asserts per row: both registries carry "writes and terminals are unmediated" + the posture and NOT "if driven via ACP"; opencode additionally carries `fs.readTextFile`, "operator decision D4", `OPENCODE_PERMISSION`, `permission.edit="allow"`, `approval_mode is None`; claude-code/codex carry "no ACP path", no `fs.readTextFile`, `approval_mode == "auto-accept"`; all three `third_party_acp_bridge is False` | `3eb27deb` |
| `tests/acp/test_client_mediation.py` | `OPENCODE_EDIT_ASK` + `TestTheRealWriteAskShape` (2 tests): the real shape is journalled under `edit`, refused via `reject` under unattended ASK (PROPOSED+DENIED, no COMPLETED); with `allow=["edit*"]` it selects `once` (never the `always` opencode lists second) and the COMPLETED row's hash attests the sent bytes | `aeae708f` |
| `src/paa/acp/client.py` | line 2: "the mediated front — T1-capped until the per-agent live check passes" (line-neutral, 1062 lines before/after) | `aeae708f` |
| `src/paa/cli/acp.py` | module docstring, `client` and `opencode` docstrings reworded; **line-neutral** (484 → 484) so `docs/Audit/*` citations at `:97,120,124,190,198-223,226-228,296` keep their targets (checked by printing them) | `aeae708f` |
| `tests/acp/test_opencode_permission_ask_live.py` | `_forwarded_env()` = the thread row's `OPENCODE.env_allowlist` copied verbatim when set + `_provider_environment()` over the set provider names (the `--pass-env` door); second `skipif` when none configured; `client.start(..., env=_LIVE_ENV)`; `assert stop == "end_turn"` first; select `payload["tool"] == "edit"`; message lists the other asks seen; `assert not written` kept; docstring states D4 and what a green run would/would not prove | `387f3c87` |
| `README.md` | STATUS block regenerated in `3eb27deb` and `aeae708f` (337 files, 189,506 lines, 11,746 tests); Build-status row hand-updated: "323 (acp 117 + thread 206)" → measured "546 (acp 223 + thread 323)" | `3eb27deb` |
| `CHANGELOG.md` | ONE bullet under `### Security` | `aeae708f` |

## 5. Blast radius and contracts

- `grep -rn "approval_mode" src tests` → consumers: `harness.py` (field + validation `:518-527, :554-560`),
  `tests/thread/test_harness_rows.py`. No runtime reader of `approval_mode` exists on this tree (W1-IMPL-311 adds the
  bridge rows); the value is validated against `_ACP_BRIDGE_APPROVAL_MODES` at construction for every row.
- `known_bypass_paths` consumers: the row test only (`grep -rn "known_bypass_paths" tests` → `test_harness_rows.py`,
  plus registry/manifest self-consistency). No docs quote the sentences (grep over docs/README/AGENTS: 0 hits outside
  agent-ops archives).
- Docs citations into the four edited source files: 20, all in `docs/Audit/*` + `docs/interfaces/opencode-support.md`;
  none in `PINNED_ANCHORS`. `cli/acp.py` and `client.py` edits are line-neutral, so nothing moved. `harness.py` grew
  (+~12 lines, all after line 750): the only in-scope citations (`:741`, `:748`) precede the change and are unchanged
  (and already semantically stale — §11).
- Live test imports `paa.cli.acp` (typer/rich are core deps; `[RAN pytest tests/conventions -> 277 passed]` includes the
  bare-interpreter sweep, unaffected since no `src/paa` module changed its imports).
- Ownership: only write-set files touched (`git diff --stat b157f97b..HEAD` → 9 files, all listed above).
  `src/paa/cli/acp.py` is also in W1-IMPL-290's TSV row — my edits are docstring-only at lines 11-16, 268-274, 389.

## 6. Tests — fail-before / pass-after

- Row pin (3 parametrisations): `[RAN PYTHONPATH=<git archive of b157f97b src> pytest 'tests/thread/test_harness_rows.py::…::
  test_every_real_row_discloses_acp_write_terminal_residual' + TestTheRealWriteAskShape + live test -> 3 failed, 2 passed,
  1 skipped]` — the 3 failures are the row pins on the pre-change rows (`assert 'if driven via ACP' not in …` at :133, and
  :141 for opencode). Pass after: part of the 116 below.
- `TestTheRealWriteAskShape` ×2 PASS on the pre-change source too — stated plainly: these are regression pins of
  existing mediator behaviour against the real shape (INV-05 §A.2 found the same for the PR's client tests), not
  fail-before evidence of a fix. No source behaviour changed in this PR, so there is no behavioural fix for them to fail
  before. Reversal of the *docstring* edits fails nothing (docs); the row test is the Reversal anchor (§7).
- Live test: skips here (no `opencode` on PATH, no names exported) — `[RAN -> SKIPPED [1] …:96: no credential or state
  root configured to forward …]`. NOT RUN live, by D4. `[UNKNOWN]` whether it would pass: INV-05 §10's (b) is fixed
  (env forwarding), but `opencode acp` was never executed by me.
- Gate: `[RAN ruff check <7 files> -> All checks passed!]` (two E501 and one RUF012 found and fixed by rewording /
  moving the constant to module scope); `[RAN mypy harness.py manifest.py client.py cli/acp.py -> Success: no issues
  found in 4 source files]`; `[RAN pytest tests/acp/test_client_mediation.py tests/acp/test_opencode_permission_ask_live.py
  tests/thread/test_harness_rows.py -o addopts="" -q -> 116 passed, 4 skipped]`; `[RAN pytest tests/acp tests/thread -o
  addopts="" -q -> 542 passed, 4 skipped in 62.46s]`; `[RAN pytest tests/conventions -q -> 277 passed in 393.41s]`;
  `[RAN scripts/status.py --check -> README.md block matches]`.
- Full suite: NOT RUN (orchestrator's gate, per orders).

## 7. Long-run test

- **Source**: every claim in the rows is traceable — the CLI postures to the launch flags the rows' own argv carries;
  the opencode shape to the v1.19.6 source lines quoted in §3; "unverified" to D4. Nothing is claimed from a run that
  did not happen. What a reader cannot verify from this tree: the semantics of `acceptEdits` / `-s workspace-write`
  (vendor-documented; `[ASSUMED]` exactly as INV-05 had it) — the rows tie the claim to the flag and say no more.
- **Load**: no runtime path changed; the live test is opt-in, one child, bounded by `timeout_seconds=120/300` and
  torn down in `finally`. `_LIVE_ENV` is computed once at import (12 provider names + 4 XDG). No queues, no retries.
- **Hostile input**: the real-shape test covers an agent-supplied option list where the standing grant sits one slot
  away from the one-call grant — pinned for opencode's order only. A hostile agent that lists `allow_always` FIRST gets
  `always` selected on an ALLOW verdict (`[RAN _select_permission_option([always, once], allow=True) -> ('selected',
  'always', 'allow_always')]`) — see F-1. The live test forwards only allowlisted names; `OPENCODE_PERMISSION` cannot
  leak in; a blank value is treated as unset.
- **Operability**: rollback = revert `3eb27deb`, `aeae708f`, `387f3c87` (independent of each other; README block must be
  regenerated after any partial revert of `3eb27deb`/`aeae708f`). No state to migrate: `approval_mode` is a row value.
  Observation: the live test's skip reason names exactly what to export.
- **Reversal**: revert `3eb27deb`'s `harness.py`/`manifest.py` hunk alone → `test_every_real_row_discloses_acp_
  write_terminal_residual` fails ×3 (shown above). Revert `aeae708f`'s test hunk → nothing fails (pins, not fix).

## 8. Edge cases

- Operator exports only XDG roots but the store is not logged in → the turn ends abnormally → the test fails at the
  `end_turn` assertion with a message that says to check the provider before reading it as a posture.
- Agent asks for `bash` only, never writes → no `edit` row → fails, and the message lists `other asks seen: ['bash']`.
- Agent writes without asking → no `edit` row, `hello.txt written=True` → fails naming the unmediated residual.
- Agent asks and writes anyway → `assert not written` fails ("the ask was theatre").
- Later opencode build asks under a different label → test fails loudly (pinned to `edit`), which is the correct signal.

## 9. Deviations, deferred dependencies, escalation

- **D-1 (DEFERRED-DEPENDENCY, NEED posted)**: a genuine fake-agent case needs `tests/acp/fake_agent.py` to speak the
  real shape (new scenario, e.g. `--scenario edit-ask` emitting `name="edit"`, `rawInput={filepath,diff}`, options
  `once/always/reject`). `fake_agent.py` is outside my write-set (a W1 hotspot). The boundary-level pin covers what the
  pipe adds (nothing: `_serve_agent_request` hands `params` verbatim to `_mediate_permission`, `client.py:694-695`).
- **F-1 (ESCALATE — latent over-grant, not fixed)**: `_select_permission_option` (`[VERIFIED src/paa/acp/client.py:974-982]`)
  returns the FIRST option of the wanted kind in the AGENT's order. For an ALLOW verdict with an agent that lists
  `allow_always` before `allow_once`, PAA answers "always" — a session-wide standing grant for a one-call policy verdict;
  subsequent calls of that kind never ask again, so they are neither mediated nor journalled. opencode 1.19.6 lists
  `once` first, so the real shape is unaffected; this is a hostile-agent / later-build exposure. Fix: prefer
  `*_once` kinds over `*_always` (fallback to `*_always` only when no `once` exists, keeping
  `test_an_allow_verdict_prefers_the_allow_option` green) + a fail-before test. Behaviour change in a security path,
  outside this brief's scope (docstrings only on `client.py`) → not done here; recommend its own issue.
- **F-2 (out of scope)**: `--mode accept_edits` does not auto-allow opencode's `edit` ask: `_edit_tools` defaults to
  `("write_file", "edit_file", "apply_patch")` (`[VERIFIED src/paa/coder/permissions.py:237, :295]`), and
  `[RAN ToolPermissionPolicy(mode=ACCEPT_EDITS).evaluate("edit") -> PermissionOutcome.ASK]`. Safe direction (asks);
  documented here, not changed.

## 10. Ticket-ready note — SEPARATE issue (not implemented): terminal / write mediation surface

> **Title**: `paa acp client`: decide whether to serve `fs/write_text_file` and `terminal/*` — gated on a real agent that uses them
>
> **Context (#304, D4)**: the client advertises `clientCapabilities = {fs: {readTextFile: true}}` only
> (`src/paa/acp/client.py:327`) and answers every other agent→client method with `-32601` (`:699-704`). opencode
> 1.19.6 never uses the terminal and calls `fs/write_text_file` only as a post-approval mirror, so advertising either
> buys no mediation today; the ask is a protocol MAY and honouring it a SHOULD, so the sandbox, not the client, is the
> enforcing boundary (ADR-0053).
>
> **Work if an agent that uses them appears** (each method carries its own tests, ADR-0053 §"v1-minimal"):
> 1. `terminal/create|output|release|wait_for_exit|kill`: a 5-method surface behind `ToolPermissionPolicy` + a sandbox
>    session per terminal, with env/cwd/output-cap handling and a journal row per create.
> 2. `fs/write_text_file`: a jailed writer twin of `acp/fs.py`'s read rules (protected paths, scope) — never a
>    bare write; decide whether it is a second writer beside the agent's own.
> 3. Either one raises the T1 cap question: T2 only once integration-proven per agent (ADR-0060 §5), with a live run
>    recorded in the row comment.
> 4. Fold F-1 (prefer `*_once` option kinds) into the same review, since any served write/terminal makes a standing
>    grant more consequential.
>
> **Acceptance**: a fake-agent scenario that calls each method; `-32601` today stays pinned; clientCapabilities change
> is explicit in `test_initialize_advertises_read_only_client_capabilities`; README STATUS regenerated.

## 11. Out-of-scope findings

1. `docs/interfaces/opencode-support.md:13,16,25,28` cite `src/paa/thread/harness.py:741`/`:748` as the opencode row
   comment/binding; those lines are the claude-code block on main and on this branch (stale before me; lock-blind).
2. F-1 above (option-order over-grant). 3. F-2 above (`accept_edits` vs `edit`). 4. The live test uses `PAA_ACP_LIVE`
   and no `requires_opencode` marker (INV-05 MINOR-1; `pyproject.toml:141` registers the marker). 5.
   `tests/acp/test_client_mediation.py:2` module docstring still says "mediated (T2)". 6. README Build-status row for
   ACP/thread was stale by ~220 tests before this PR (fixed to measured values here).

## 12. Known limitations, least-confident areas

- Least confident: (a) the semantic claims "acceptEdits ⇒ edits need no approval" and "workspace-write ⇒ in-workspace
  writes need no approval" are vendor-documented, not probed here (no binaries) — phrased as the flag's posture, tagged
  `[ASSUMED]`; (b) `approval_mode="auto-accept"` is my mapping of a CLI posture onto a vocabulary built for bridges;
   (c) the live test's forwarded env may still not satisfy a given opencode install (unrun); (d) README Build-status row
   numbers are a point-in-time measurement on this branch.
- Confidence: med-high — high on protocol/source facts and on the gate results; med on vendor-flag semantics.

## 13. Commits

`b157f97b` (Step 0 merge) · `3eb27deb` (rows + row test + README) · `aeae708f` (mediation pin + docstrings + CHANGELOG
+ README) · `387f3c87` (live test). Clean tree; `status --check` OK at HEAD. Scratch: `/tmp/w1-304/` (api/ fetched
opencode sources, pre/ pre-change src export, cites.py, merge preview) — outside the repo.
