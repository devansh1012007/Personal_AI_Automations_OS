# 01-work-ledger — 20261229-issues (source of truth for resume)

## Status at last save (2026-12-29 ~07:20Z): WAVE 0 IN PROGRESS — NO CODE CHANGES COMMITTED YET

### Plan coverage
| Issue | PR | Disposition |
|---|---|---|
| #290 | NEW branch fix/290-opencode-probe-hygiene | T-290 (INV W0-INV-01 running; report partial in reports/w0-investigation/) |
| #303 | #558 extend | T-303 (INV W0-INV-02 running; report partial) |
| #304 | #548 extend | T-304 (INV W0-INV-05 NOT STARTED; brief ready at briefs/W0-INV-05.md) |
| #307 | NEW branch fix/307-listing-surface | T-307 (INV W0-INV-04 running; report partial) |
| #311 | NEW branch fix/311-claude-code-acp-bridge-pin | T-311 (INV W0-INV-03 running; report partial) |
| #416 | #550 extend | T-416 (INV W0-INV-06 NOT STARTED; brief ready) |
| CI/conventions mechanics | — | W0-INV-07 NOT STARTED; brief ready |
| ACP cross-cutting map | — | W0-INV-08 NOT STARTED; brief ready |

### Resume procedure (for the next session)
1. gh CLI lives in /tmp (lost on recycle). Reinstall: download gh_2.63.2_linux_amd64.tar.gz to /tmp/gh-install,
   store the PAT (user supplied it in chat) in /tmp/gh-install/.gh-token (mode 600), use GH_TOKEN + GH_CONFIG_DIR.
2. Clone repo to /home/z/projects/PAA/Personal_AI_Automations_OS; git config user.name devansh1012007,
   user.email 100227472+devansh1012007@users.noreply.github.com; credential helper via gh auth git-credential.
3. Worktrees (recreate if lost): `git worktree add -q /home/z/projects/PAA/wt/fix-303-codex-acp -b fix/303-codex-acp-adapter --track origin/fix/303-codex-acp-adapter`
   (same for fix/304-acp-write-terminal-residual, fix/416-acp-client-session-load; new branches fix/290-opencode-probe-hygiene,
   fix/307-listing-surface, fix/311-claude-code-acp-bridge-pin from origin/main). Each: `uv venv --python 3.12 -q && uv sync --frozen --extra dev -q`.
4. Read reports in reports/w0-investigation/ (W0-INV-01/02 were ~22KB, near-complete; 03/04 partial — RE-RUN INV-03, INV-04, then launch INV-05..08, max 4 concurrent).
5. Then: write plan → ask the user the open decisions (see 00-mission.md §Assumptions + "Questions for operator" below) → waves:
   implement (1 agent/issue, in its worktree) → REV + TREV reviewers → IMPR → delta review → optimisation → push → CI → auto-merge in order.
6. Push the run trail with /home/z/projects/PAA/scripts/sync-run-trail.sh after every wave (branch ops/20261229-issues already exists).

### Questions for operator (ask after Wave 0 completes)
Q1 [blocking] Confirm "1 PR per issue" = extend the 3 existing partial PRs (#558/#548/#550) to full scope and switch Refs→Closes, rather than opening second PRs? (default: yes)
Q2 [blocking] #303/#311 pins: may the PRs pin REAL current versions/digests verified from the npm registry (codex-acp 2.18.0, claude-code-acp 0.16.2) and run the downloaded binary once for --version in CI-less local verification, keeping evidence_tier honest per ADR-0060? (default: pin real facts; mark verified only what was executed)
Q3 [important] #304: the live opencode permission-ask check needs the pinned opencode build (~download). Run it in the sandbox and record the observed posture, or leave the row "unverified" and close #304 on the documentation+fake-agent test? (default: attempt the live run)
Q4 [important] Merge order of overlapping ACP PRs; default #307 → #290 → #311 → #303 → #304 → #416 (each regenerates README status block after the previous merge; CI backlog is ~40 queued runs, expect slow cycles).
Q5 [nice-to-know] Run trail branch ops/20261229-issues: merge a SUMMARY into main at the end via the last PR, or leave it unmerged as backup? (default: leave unmerged)

### Facts already established (orchestrator-verified)
- Branch protection: 9 required checks, strict up-to-date, 0 approvals, enforce_admins=true (no bypass possible), ruleset requires attributed commits.
- CI runs on PR #558/#548 are queued behind ~40 runs; #550 is CONFLICTING (456 behind main) with a failed run on f93a0ba3.
- README STATUS block (scripts/status.py --check) and Build-status table counts are regenerated per PR → guaranteed conflicts; CHANGELOG per PR.
- npm reachable: @agentclientprotocol/codex-acp latest 2.18.0; @zed-industries/claude-code-acp latest 0.16.2 (sha512 integrity present; sha256 of tarball computable).
- Baseline on main 8eeaf897: ruff 0 / mypy 0 (334 files) / status OK / full pytest NOT completed (killed at 39% at step limit; rerun).

### Wave 0 batch A results (final)
- W0-INV-01 #290 DONE → report complete. (a) banner out of details DONE, (b) single which+realpath pin, same path probed+exec'd DONE,
  (c) PARTIAL: no identity check before spawn (in-place replacement undetected; shebang interpreter resolved on sandbox PATH at spawn).
  Residual leak: `__cause__` from `evals/harnesses.py:185` carries the banner; sibling leaks `thread/harness.py:638`, `evals/harnesses/opencode.py:164-170`.
  Baseline `tests/acp/test_opencode_probe.py` + `test_opencode_adapter.py` → 20 passed. PR #290 must add: identity re-check before spawn, cause-chain redaction, regression tests.
- W0-INV-02 #303 DONE → report complete. PR #558: pins None/verified=False; session ids on segment + raw-event/usage MISSING; exec row kept.
  codex.py hashes `dist/index.js` (Node bundle), not the Rust binary; version pin never checked at runtime; real `codex` from floating `@openai/codex ^0.180.0`.
  FACTS (re-computed, matched registry): npm tarball sha256 f48fb195…ceb13; dist/index.js sha256 7ea64aff…7301f; codex 0.180.0 linux-x64 binary sha256 046cfe6d…ec51b.
  Ran here: `codex-acp --version` → 2.18.0; `codex --version` → codex-cli 0.180.0. The official adapter has NO _codex/rawEvent/accountUsage/nativeSessionId (those are the savid Go adapter);
  2.18.0 supports session/load and standard token_usage/usage_update. Structural gap: thread engine runs bindings as one-shot subprocesses (stdin DEVNULL) → row not runnable as a segment; PR duplicates #311 pin fields.
  OPERATOR DECISIONS NEEDED: which adapter (official @agentclientprotocol/codex-acp vs savid Go); approval_mode value; add a second digest over the resolved `codex` binary.
- W0-INV-03 #311, W0-INV-04 #307: reports partial on disk — RE-RUN both next session.
- Baseline full pytest: killed at 39% (step limit) — rerun next session; ruff/mypy/status baseline are recorded in 00-mission.md.
- W0-INV-03 #311 DONE (final) → report complete. main has ONLY enforcement: no row sets third_party_acp_bridge=True; package_digest shape-validated but never consumed at launch; approval_mode never read.
  KEY FACT: @zed-industries/claude-code-acp (the issue's example) is DEPRECATED in all 73 versions, frozen since 2026-02-17, and ships no --version flag (PAA's default probe would refuse it by timeout).
  Live successor: @agentclientprotocol/claude-agent-acp@0.120.1 (supports --version); tarballs cross-checked against registry attestation; real sha256 pins in report (5d583e2c… 0.120.1, 4713b3bb… 0.16.2).
  Baseline: tests/thread/test_harness_rows.py + test_harness.py → 84 passed, 3 skipped; bridge class 24 passed.
  OPERATOR DECISIONS: D1 which bridge to bind (recommend successor @agentclientprotocol/claude-agent-acp, not the dead package); D2 what artifact package_digest names at launch (options ranked in report §11).
- Remaining Wave 0: W0-INV-04 #307 (report partial on disk — re-run), W0-INV-05 #304, W0-INV-06 #416, W0-INV-07 CI/conventions, W0-INV-08 ACP map (briefs ready, NOT started).
- W0-INV-04 #307 DONE → report complete; verdict PARTIAL, not DONE. Routes/auth/gate read model/chat `/tasks` `/gates` are on main and exercised; `gate_history` has 3 orchestrator callers (issue claim stale).
  GAPS for the close-#307 PR: GET /tasks filters only phase+requester (mandate basis/policy_version/scope not filterable); dashboard open-task table not fed from listing.py and gate rows use own scan;
  chat listings print a 12-char id prefix no gate door accepts; UNAUTHENTICATED /health returns redacted gate question text (SECURITY — fix);
  no CHANGELOG entry; five path:line citations in docs/interfaces/api-reference.md are wrong; cleared/rejected-gate exclusion and future-dated age clamp are verified by probe but pinned by NO test.
  Tests run: tests/api/test_listing.py 8 passed; tests/tui/test_runner_panels.py 3 passed; 8 listing TUI tests passed; tests/tui/test_wiring.py -k ... 2 passed. Report §12 = exact PR contents.
- BATCH A COMPLETE (4/4 DONE). BATCH B launching: W0-INV-05 #304, W0-INV-06 #416, W0-INV-07 CI/conventions, W0-INV-08 ACP map.
- W0-INV-05 #304 DONE → report complete (296 lines). Live permission-ask check NOT runnable here as written: opencode not on PATH and the opt-in test forwards no provider credentials; only `--version` was executed on the fetched pinned build. Operator Q3 therefore resolves to: close #304 on documentation + fake-agent mediation test with the row kept "unverified" (or wire credentials + opencode onto PATH for a live run) — DECISION PENDING.
- STILL RUNNING at save: W0-INV-06 #416, W0-INV-07 CI/conventions, W0-INV-08 ACP map (reports append to reports/w0-investigation/ as they work; re-run any that are incomplete). Full pytest baseline re-running → baseline/pytest-main-full.txt (last line `pytest exit=N`).
- W0-INV-06 #416 DONE → report complete. Trial merge (left conflicted in /tmp/inv-416/trial, may not survive recycle): exactly 2 conflicts — README.md status line (:329-333) and docs/Audit/agent-27-challenger.md (:54-63); 12/14 PR files auto-merge (main never touched acp/client.py, protocol.py, pipelines, fake agent).
  Resolution recipe: README = take main, regenerate via scripts/status.py; agent-27 = take main's hunk, re-apply citation acp/client.py:430-458; CHANGELOG entry moves to `### Added`. Merged-tree scoped pytest: 300 passed, exit 0; docs lock 1 failed/121 passed, purely on the marker lines.
  Acceptance: (1) session/load DONE in PR; (3) already true at client level on main (test_client_mediation.py:644-652) but no door keeps the client alive; (2) PARTIAL (pipeline COMPLETED result_json verbatim; CLI console-only); (4) MISSING — `paa thread run` never drives ACP; resume needs `vendor_session_id` on Segment + THREAD_SEGMENT_ENDED (mirroring record_run_id's sibling record_run_dir) fed from vendor stdout.
  Key fact: thread records are JSON files (paa-thread/1), not SQL → no schema parity-lock change. Change list + test plan: report §13-14. NOT VERIFIED: ACP LoadSessionResponse shape and vendor stdout JSON shapes (flagged ASSUMED/UNKNOWN §10) — an implementer must read protocol.py / the vendored ACP schema before coding.
- STILL RUNNING at save: W0-INV-07 CI/conventions, W0-INV-08 ACP map (reports append to reports/w0-investigation/; re-run if incomplete). Baseline pytest → baseline/pytest-main-full.txt (done when last line reads `pytest exit=N`).
- W0-INV-08 ACP map DONE → report complete (sections A–H, glossary, collision matrix, merge order §7.3, 9 out-of-scope findings at the end).
  Key findings: NO shared "resolve → verify pin → spawn" helper (four reimplementations) and nothing checks `package_digest` at launch; `resume='vendor-session'` is dead config; `paa thread run` never opens an ACP session → the #303/#416 "session on the segment" work needs a launch path that does not exist yet.
  Recommended merge order: #290 → #304 → #311 → #416 → #303 (DIFFERS from mission A-003; reasoning in report §7.3) — operator Q4 should use this order.
  Computed conflicts: #303 and #304 merge cleanly into main (clash only on README.md); #416 clashes on README.md + docs/Audit/agent-27-challenger.md only (agrees with INV-06).
  Brief corrections for implementers: `PAA_ACP_LIVE` exists ONLY on the #304 branch; `test_extensions_transport.py` covers the server-front skill surface, NOT `_meta`/`_codex` notifications.
  Baseline: `pytest tests/acp tests/thread -p no:cacheprovider` → 473 passed, 3 skipped (vendor binaries absent); ruff clean on the seam files. Not run: mypy, tests/conventions, status --check.
- WAVE 0 STATUS at save: 7/8 DONE. W0-INV-07 CI/conventions still running (report partial on disk; re-run if incomplete — its findings are needed for the implementer mechanics checklist and for why PR #548/#550 CI failed).
- W0-INV-07 CI/conventions PARTIAL → report complete for A–F; limits: 13/15 conventions files surveyed from docstrings only, TYPE_CHECKING_CLASSES not read, conventions suite collected (275) but NOT executed; `gh run view --log-failed` returned 0 bytes (logs not retrieved; diagnosis from job/step JSON + local reproduction).
  CI forensics: all `gate (*)` jobs PASSED on every run (no pytest/ruff/mypy defect). `status (--check)` failed on 5802eb85 + f93a0ba3 only because the README STATUS block was not regenerated after adding tests (fixed by regenerate commits). bb3141a1 failed ONLY on `secret scan (gitleaks)`; root cause NOT determined — reproduced the pinned gitleaks 8.28.0 scan on 8 heads → "no leaks found"; now passes in CI on f12ce287/40deda1f → classed TRANSIENT.
  BLOCKER (operational): gitleaks is NOT a required context, but `bundle-verify (trusted)` IS; it is posted by bundle-verify-required.yml (workflow_run from bundle-verify) and every such run on main is stuck QUEUED → the check never posts → NOTHING CAN MERGE until the Actions queue drains. Monitor before expecting any auto-merge.
  Status block: only the generated block is enforced (CI job `status`; no pytest test); regenerate with `scripts/status.py --write` in the SAME commit as added tests. Build-status table is hand-maintained and unpinned. --collect-only ≈ 33 s.
  Merge hazards: README STATUS line touched by #303/#304/#416; tests/thread/test_harness_rows.py by #303+#304; #416 does NOT touch harness.py. INV-07 order: #307 → #303 → #304 → #311 → #290 → #416.
- WAVE 0 COMPLETE: 8/8 reports on disk (7 DONE, INV-07 PARTIAL). RECONCILE next: merge-order disagreement — INV-08 says #290 → #304 → #311 → #416 → #303; INV-07 says #307 → #303 → #304 → #311 → #290 → #416; BOTH put #416 (PR #550) LAST. Operator Q5 must settle the rest.
- STALE STATE WARNING: main moved to `151ba09c` (PR #575 dependabot, uv.lock/pyproject only) after our clone → all PRs are BEHIND under strict protection; PR #550 head is now `c0bf18b8` (one commit past our local ref). Next session: `git fetch origin` FIRST, re-read ledger, then update every worktree branch from main before any implementation.
- BASELINE (main 8eeaf897, dev shape, CI addopts): full pytest finished → 11240 passed 270 skipped 2 xfailed 3 warnings pytest exit=0  (file: baseline/pytest-main-full.txt). Compare every gate against this; any new failure is a regression.

## PHASE 2 — Synthesis (2026-12-29, after operator decisions D1–D5)
STATE CHANGE since Wave 0: main moved 8eeaf897 → 151ba09c → 69f76506 (integrate/batch-3 = PR #577 merged 08:32Z).
PR #550 (→#416) was MERGED into main via batch-3 → session/load is on main; issue #416 still OPEN and still in the target search.
=> #416 gets a NEW follow-up PR on branch fix/416-acp-session-resume (the only way to keep one PR per issue; deviation from D1 noted).
PRs #558 (#303) and #548 (#304) are now DIRTY (behind main) — must re-merge main + regenerate README STATUS before implementation.
CI queue drained (0 queued/0 running) → bundle-verify (trusted) can post again. gh reinstalled in /tmp (host recycled); venvs intact.

| Task | Issue | PR | Worktree / branch | Class | Depends on | Wave |
|---|---|---|---|---|---|---|
| T-307 | #307 listing surface | NEW | wt/fix-307-listing-surface · fix/307-listing-surface | SURFACE | none | 1 |
| T-290 | #290 opencode probe | NEW | wt/fix-290-opencode-probe · fix/290-opencode-probe-hygiene | SURFACE | none | 1 |
| T-304 | #304 write/terminal residual | #548 extend | wt/fix-304-acp-residual · fix/304-acp-write-terminal-residual | SURFACE | main re-merge | 1 |
| T-311 | #311 claude-agent-acp bridge pin | NEW | wt/fix-311-claude-acp-bridge · fix/311-claude-code-acp-bridge-pin | DEEP-lite (security; design note first) | #290 merged first (order) | 1 (impl) |
| T-416 | #416 vendor session resume | NEW follow-up | wt/fix-416-session-load · fix/416-acp-session-resume | DEEP (thread engine) | wave 2; design first | 2 |
| T-303 | #303 codex-acp binding | #558 extend | wt/fix-303-codex-acp · fix/303-codex-acp-adapter | DEEP | #311 pin seam, #416 segment field | 2/3 |
MERGE ORDER (D5 + INV-08 hard constraints): #307 → #290 → #304 → #311 → #416 → #303. Each later PR: merge main, `scripts/status.py --write`, keep both CHANGELOG bullets.
UNIFIED DESIGN: ONE segment field `Segment.vendor_session_id` + ONE additive journal key `vendor_session_id` (T-416 defines; T-303 reuses — do not add acp_session_id/native_session_id).
T-311 D2 choice: option (a) — package_digest = npm tarball sha256 (provenance pin) + resolver checks installed package.json name/version + hashes installed entry files from a repo-owned manifest (hmac.compare_digest); known_bypass_paths names node_modules/ + spawned Claude CLI; tier T1.
## Wave 1 (T-307, T-290, T-304, T-311) — cycle: IMPL → gate → REV+TREV → IMPR → re-gate → delta review → OPT → close
- WAVE_BASE_SHA: origin/main 69f76506 (+ per-branch merge of main)
- Agents: W1-IMPL-307/290/304/311 (parallel, 4 = cap)
- Pre-mortem: (1) reports predate main's move → every path:line must be re-verified (in briefs); (2) README STATUS + CHANGELOG collisions → regenerate per branch, orchestrator merges; (3) harness.py edited by 3 branches in different regions → order + re-merge; (4) status (--check) forgotten → checklist item 1 in brief; (5) disk 5.7G fine.
- Status: DISPATCHED 2026-12-29 (4 implementers running; W-REVIEW-COMMON + W2-DEEP-416 briefs prepared)
- W1 DISPOSITION 09:44Z: W1-IMPL-311 NEED answered — write-set extended to tests/agents/test_dispatch.py exact-ids assertion; bounded scratch 'npm install --ignore-scripts' authorised for the --version probe (verified=False if it fails).
- W1 COLLECT: W1-IMPL-304 DONE (4 commits b157f97b,3eb27deb,aeae708f,387f3c87; ruff 0/mypy 0; tests/acp+thread 542 passed 4 skipped; conventions 277; status OK; full suite NOT run). ESCALATED: _select_permission_option first-kind-wins → standing 'always' from a one-time approval (client.py ~968-982) → routed to W1-REV-304 M1. NEED deferred: fake_agent.py pipe-level scenario. Spawned W1-REV-304.
- W1 DISPOSITION 10:04Z: W1-IMPL-311 PARTIAL (b3d21fdb,2fd71af0,99f37210; verified=True via observed --version 0.120.1; 54 tests; ruff/mypy 0; conventions exit 0). NEED answered: routing must not change → remove the bridge manifest from _SHIPPED_ROWS, restore test_dispatch.py; bridge is opt-in. Implementer resumed via message.
- W1 COLLECT: W1-IMPL-307 DONE (bf432a3c,cc7a590e,0328a1cc; 13+4 tests each fail-under-break; ruff/mypy 0; scoped 200 + conventions 277; status OK; full suite NOT run). DEFERRED with evidence: dashboard open-task table via list_open_tasks (view lacks fields). M8 (/health) left for operator. Spawned W1-REV-307 + full gate.
- W1 COLLECT: W1-IMPL-311 DONE (b3d21fdb,2fd71af0,99f37210,d25c9d33,2f9408ed; routing ruling applied: manifest + test_dispatch byte-identical to main; ruff 0; mypy 0 (338); tests/agents+thread+acp+conventions exit 0; status OK; full suite NOT run). NOTE for publish: 5 commit bodies carry literal \n in trailers → reword (filter-branch) right before push. Spawned W1-REV-311 + full gate.
- W1 REVIEW: W1-REV-304 DONE → APPROVE-WITH-CHANGES (B0/M1/m6/n5). R-304-001 MAJOR CONFIRMED (reproduced): _select_permission_option takes the FIRST allow-kind → standing 'always' grant from a per-call ALLOW (client.py:148, :974-982); fix in this PR (prefer *_once regardless of order; fail closed on only-always; journal selected kind; fix docstring/CHANGELOG R-304-009). R-304-002 live test forwards XDG roots carrying opencode config (permission.edit=allow can reach agent — contradicts docstring); R-304-003 live budget 120s < prompt 300s. Spawned W1-TREV-304.
- W1 REVIEW: W1-REV-311 DONE → APPROVE-WITH-CHANGES (B0/M1/m5/n4). M1: pin enforced on every launch (prepare sole caller; exact name/version; 5 digests compare_digest; identity both sides of each read; bare argv refused; probe cannot be switched off; tarball sha256 + 5 entry digests re-derived equal; 142 passed/3 skipped). R-311-001 MAJOR: 172/177 first-party dist/*.js in the entry's import closure are unpinned and NOT declared → row text overclaims (text fix). R-002 TOCTOU on ACP door (execute re-check never reached); R-003 empty-identities PinnedArgv passes the seam (harden); R-004 env gate = manifest allowlist on ACP door; R-005 .strip() in resolver. Spawned W1-TREV-311.
- W1 COLLECT: W1-IMPL-290 DONE (f12e33ae,ef341091,9c3b52ab,39c0c9a2,6612fc3f,ad99d8a1,2a42217d; tests/acp+thread 574 passed 3 skipped; evals 30; conventions 277; ruff/mypy 0; status OK). Flagged: identity includes st_ctime_ns + sha256 beyond the brief (same-tick same-size rewrite defeats a stat tuple). Deferred: fd-based exec (needs client.py + sandbox). 7 out-of-scope findings in COMMS. Vendor fact: opencode-ai@1.19.6 bin is a hard-linked native ELF, not a node launcher. Spawned W1-REV-290.
- W1 GATE: fix/304 @ 387f3c67 full suite → 1 FAILED / 11475 passed / 271 skipped / 2 xfailed (40 min under 3× parallel load) — triage pending (see gate-w1-304.txt).
- W1 GATE TRIAGE: fix/304 failure = tests/sandbox/test_session.py::TestMemoryCeiling::test_a_breaching_child_is_killed_by_the_envelope_not_the_clock → passes 3/3 in isolation; PR touches no sandbox file; baseline on main passed it → LOAD FLAKE under 3× parallel suites. Disposition: gate-w1-304 green relative to baseline. RULE from now: run full suites ONE at a time. Note: gate-w1-307 started at bf432a3c (not final HEAD 0328a1cc) → re-run after improvement.
- W1 REVIEW: W1-TREV-304 DONE → REJECT on tests (B1/M3/m5/n3). R-304-T001 BLOCKER: fixture fictional — ACP ToolCallUpdate has no 'name'; opencode emits kind/title/status/locations/rawInput; client keys policy on toolCall.name (client.py:748-766) → real frames journalled 'unnamed' and refused under ASK/--allow/BYPASS (pre-existing on main). Only 3/120 PR tests fail on main (fail-before weak). Spawned W1-IMPR-304-A (BLOCKER + live test); R-304-001 selector fix follows as W1-IMPR-304-B.
- W1 REVIEW: W1-REV-307 DONE → APPROVE-WITH-CHANGES (B0/M0/m4/n6). M1: YES legit close (dashboard-table deferral honest: view lacks columns). 21/22 breaks reproduced; 28 mutants, 26 killed — survivors: /tasks limit cap (G21), last-grant-wins (G24). DO NOW: R-307-001 policy_version is a sha256 string not object (listing.py:37-39 + api-reference:115-116); R-307-002 api-reference /health citations (:25-28,:42); R-307-003 pin limit cap; R-307-006 CHANGELOG redaction wording. DO LATER: R-307-004 MandateRequestBody.id unbounded (schemas.py). Spawned W1-TREV-307.
- W1 REVIEW: W1-REV-290 DONE → APPROVE-WITH-CHANGES (B0/M0/m2/n7). M1: KEEP SHA-256 (one fd, fstat before/after, compared at cli/acp.py:319 right before start; ~0.2-0.5 s/launch; residual named). DO NOW: R-290-001 FIFO swapped in hangs _fingerprint/_read_head forever (main failed cleanly) ; R-290-002 '#!/usr/bin/env -S NAME=value cmd' falsely refused. claude_code.py echo out-of-scope (its test :458 pins the echo). Spawned W1-TREV-290.
- W1 REVIEW: W1-TREV-311 DONE → APPROVE-WITH-CHANGES (M2/m7/n1; 29/40 mutants killed; no flakiness). P1: empty-identities PinnedArgv passes (R-003); disclosure test overclaims (R-001); env-shebang branch untested; ACP door never driven with the bridge row; R-311-005 is the SPACED-PIN disagreement (== X.Y.Z with spaces refuses a correct install). Spawned W1-IMPR-311.
- W1 IMPROVE: W1-IMPR-304-A DONE (03a15e08). R-304-T001 FIXED: policy keyed on real ToolCallUpdate.kind (schema verified from hashed SDK 0.21.0 tarball); off-schema kinds refused by name incl. BYPASS; fixtures match schema; live check label-independent + XDG-config guard + unbounded lifetime. Fail-before 39 failed; reversal fails identical 39. tests/acp+thread 599 passed 4 skipped; conventions 277; ruff/mypy 0; status OK. DEFERRED to B: ADR-0053 :107,:158-159 cite toolCall.name; cli/acp.py --allow help; journal option_kind (payload-version bump). Spawned W1-IMPR-304-B.
- W1 REVIEW: W1-TREV-307 DONE → APPROVE-WITH-CHANGES (B0/M4/m5/n6). Fail-before: only 3/13 API tests fail on main (others pin pre-existing); 4/4 chat pins load-bearing. Mutants: limit cap, last-grant-wins, /gates sort, last-attestation-is-open-gate, token case-fold, Rich suffixes, width cut survive. BROKEN TODAY: newline in goal forges a row at col 0 (both chat surfaces); ESC bytes reach a piped plain session; rows 122/368 cells > 120. CONTRACT: listing reads LAST MANDATE_GRANTED, runtime seeds from FIRST (runtime.py:1396-1410, orchestrator.py:1733-1738). Spawned W1-IMPR-307 (incl. sanitise/width/survivors/contract aligned to the runtime's effective grant).
