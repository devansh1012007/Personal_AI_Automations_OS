<!-- ORCH-DIGEST:START -->
agent: W1-IMPL-304 | role: IMPL | task: W1-IMPL-304 | issue: #304
status: IN-PROGRESS (report started before Step 0)
code_commits: none yet | files_changed: 0
tests: added 0, changed 0; scoped run: NOT-RUN yet
findings: BLOCKER 0 | MAJOR 0 | MINOR 0 | NIT 0
verdict: N/A (implementer)
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: 0
least_confident_about: (updated at the end)
confidence: (updated at the end)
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
