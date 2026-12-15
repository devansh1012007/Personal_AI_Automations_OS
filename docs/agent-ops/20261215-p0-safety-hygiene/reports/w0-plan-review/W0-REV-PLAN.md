<!-- ORCH-DIGEST:START -->
agent: W0-REV-PLAN | scope: plan 2026-12-15-paa-next-phases | verdict: APPROVE WITH CHANGES
findings: BLOCKER 0 | MAJOR 2 | MINOR 8 | NIT 2
claims_audit: 27 claims checked / 3 inaccurate or stale (§0.2 .coverage correction, P2-3 framing, P4-3 restatement)
band_aids_found: none (plan review; the plan's own P0-5 acceptance explicitly demands fail-first, which is the right shape)
top_3_risks: (1) P0-7 board move silently de-locks the repo's most-cited content because the citation lock excludes docs/agent-ops/ and the plan never resolves the scope decision; (2) P0-3 lockfile conversion underdetermined against ci.yml's bespoke pip/venv machinery — budget and install-site list missing; (3) P2-3 acceptance test can pass today via existing compose/DelegationGraph depth guards — false-green delegation containment.
optimizations: DO-NOW 2 | DO-LATER 3 | NOT-WORTH-IT 1 (see §7 of this report)
reversal_check: reasoned-only (plan review; each finding carries a suggested plan change; no code changed by this agent)
confidence: high for Phase 0 (every load-bearing P0 claim verified directly against the tree at bfcd61b/1b534b6); med for P1/P2 design (premises verified, but investigation wave reports are pending); low for P3–P7 (sequencing-only per brief)
<!-- ORCH-DIGEST:END -->

# Independent plan review — W0-REV-PLAN · run 20261215-p0-safety-hygiene

- Reviewer: W0-REV-PLAN (independent planner-reviewer; did not write the plan; read-only everywhere except this report + COMMS appends).
- Plan under review: `docs/plans/2026-12-15-paa-next-phases.md` (§0–§13 operator spec; Appendix A/B orchestrator additions audited too).
- Tree state reviewed: branch `ops/20261215-p0-safety-hygiene`, HEAD `bfcd61b` (= baseline `1b534b6` + campaign docs commits `7cf8bba`/`bfcd61b`; `git diff --stat 1b534b6 bfcd61b` touches no `src/` files, so every file/line citation below is valid at the baseline too — [RAN `git diff --stat 1b534b6 bfcd61b` → 18 files, all under docs/ + AGENTS.md]).
- COMMS last line read at start: `[2026-12-15T13:40:39Z] W0-INV-01 -> ORCH | START | …` (no conflicts posted since). Re-read before finishing: unchanged apart from the three START lines.
- Method: steelman first, then attack; every load-bearing claim greps/reads the actual tree. Labels: FACT (verified here, with `file:line` or command output), INFERENCE (derived from verified facts), UNVERIFIED (could not check from inside the repo).

---

## 1. Verdict

**APPROVE WITH CHANGES.** Every load-bearing Phase 0 claim I could verify against the tree is accurate (ledger counts, F-17-07 asymmetry, static creds, unpinned npm, no lockfile, missing gitignore patterns, AGENTS.md size, dead citation, the three CI install shapes), and the phase ordering and dependency graph are sound — but two acceptance criteria are not fail-first as written (P2-3) or are vacuous for the very item they gate (P0-7's citation lock), and P0-2/P0-3/P0-6/P0-8 need small completeness fixes before coder dispatch. No critical findings.

## 2. Plan in my words

The plan is a ten-week operator roadmap: make the repo's claims true before chasing new capability. Phase 0 (1–2 days) removes the exposures an audit already named — rotate a chat-exposed PAT (operator), ignore secret file patterns and untrack a compiled `.coverage`, introduce a Python lockfile and pin an unpinned npm install, close the F-17-07 observe/record env-refusal parity gap, sweep five known doc-truth defects, shrink AGENTS.md by moving the ~78 KB live work board out, and stop committing static test credentials. Phase 1 (parallel with Phase 2) wires the existing-but-dead effect machinery to real producers so `paa rollback` actually compensates file mutations, with an ordering invariant (capture → journal PROPOSED carrying the effect → mutate → COMPLETED) and a structural CI guard so no future mutating tool ships unclassified. Phase 2 makes containment claims honest: refuse silent sandbox degradation on unattended runs, record isolation level, wire or delete the unwired RecursionGuard, add quotas, authenticate the API's gate/submit endpoints, and settle two policy decisions. Phase 3 is the first real model run against a real repository and closes the nine §11 owner decisions behind gate G-A; Phase 4 hardens CI enforcement (bundle-head binding, trusted-context verification); Phase 5 time-boxes two integration spikes; Phase 6 is the pilot with a pre-registered kill gate G-B; Phase 7 (team product) runs only if G-B passes. A 15%-capped backlog-triage track and a recruitment track run alongside from day one.

## 3. Missing inputs / unverified premises

1. **The Wave 0 investigation reports (W0-INV-01, W0-INV-02) do not exist yet** — my review runs before them. Everything below is my own verification; where the plan rests on a claim I could not check, I say so. Confidence labels in the digest reflect this.
2. **PAT exposure** (P0-1): cannot be verified from inside the repo — by construction. The audit's pickaxe scan found the token in neither history nor tree (`PAA_Repo_Audit_2026-12-15.md:68,83`), so the only exposure is the chat log. Plan correctly treats rotation as true and operator-owned. UNVERIFIED here by necessity; correct handling.
3. **Board-recorded gate numbers** (Appendix A: ruff/mypy 267 files/pytest 7,353 = 7,105+246+2 xfail): I matched them to board rows (`AGENTS.md:592`, board tail "final gate at 3d74f34 green … CI 17/17") but did not re-run the suite (full-suite runs are out of my scope per standing orders). FACT that the board records them; the numbers themselves remain the board's claims — exactly as the plan itself says (§0.2 third bullet).
4. **npm registry availability of a ≥2-week-old `@anthropic-ai/claude-code` version** (P0-4): UNVERIFIED (no network assumption made); trivially checkable at execution time.
5. **P1-4's "workspace jail" validation semantics**: the jail concept is referenced in the plan and in `rpc_host.py` grant vocabulary, but I did not deep-read the jail enforcement code. UNVERIFIED — flag for the P1 investigator.
6. **P1 acceptance 7's "under 10% capture overhead"**: the plan itself marks this a hypothesis. UNVERIFIED, self-declared.

## 4. Findings (ordered by severity)

### F-001 [MAJOR] P2-3's acceptance test can pass today — not fail-first, and the "wire it" option risks a duplicate guard
- **Problem:** The plan says (§4 P2-3) RecursionGuard is unwired and proposes "wire it into the session spawn path … with a test that a child spawning past the limit is refused," offering delete-and-cite-the-delegation-graph as the alternative. But production already enforces depth/cycle/node-count at two layers: `pipelines/compose.py:409–418` (cycle via `_stack`, depth via `MAX_COMPOSITION_DEPTH`, both raising `RecursionGuardError`) and `agents/delegation.py:1–28` (a `DelegationGraph` per correlation enforcing depth, cycle, and node count "before the callee runs"). The audit itself says this (`PAA_Repo_Audit:110`: "Delegation/compose layers enforce depth; RecursionGuard itself not wired"). A test of "a child spawning past the limit is refused" can be satisfied today by the in-process layers — green without any change.
- **Consequence:** A false-green acceptance (violates the fail-first discipline the plan applies to P0-5 and demands repo-wide), or a wired `RecursionGuard` that double-guards alongside `DelegationGraph` and drifts from it.
- **Evidence:** `src/paa/sandbox/recursion.py:28–36` (self-documents: "no production path constructs RecursionGuard"; compose raises its own RecursionGuardError); `src/paa/pipelines/compose.py:409–418`; `src/paa/agents/delegation.py:8–15`; `src/paa/core/types.py` LOCKDOWN unrelated but compose depth verified by read. `RecursionGuard(` construction found only in `tests/sandbox/test_recursion.py` (grep over the whole repo).
- **Suggested plan change:** Scope P2-3 to the one boundary the in-process guards cannot see — the **cross-process session spawn** (depth carried in the child environment, re-asserted on re-entry) — and require the acceptance test to target that boundary with fail-first evidence (a child that exceeds the limit in-process must already refuse; the new test must fail before the wiring for the process-boundary case). Add one sentence reconciling the wired guard with `DelegationGraph`/`MAX_COMPOSITION_DEPTH` (who owns which layer) so the guard is not duplicated.

### F-002 [MAJOR] P0-7: moving the board into `docs/agent-ops/` takes it out of the citation lock's scope — the acceptance criterion passes vacuously and the repo's most-cited content de-locks
- **Problem:** The citation lock (`tests/conventions/test_docs_references.py:24–40`) is in scope for "every markdown file under `docs/`, plus `README.md` and `AGENTS.md`" and **excludes `docs/agent-ops/` with a stated reason** ("a reference in it was true when the run wrote it and is allowed to have rotted"). P0-7 moves the live board (AGENTS.md lines 566–918, ~79 KB, verified by byte count) into `docs/agent-ops/`. P0-7's only lock-related instruction is "update the citation lock," and the acceptance list's "docs-references lock green" is trivially satisfied *because* the board left scope — the opposite of what hygiene wants. Additionally, at least four **in-scope** citations point into the board region and will break when AGENTS.md shrinks below those line numbers: `docs/Audit/FINDINGS_REGISTER.md:311` (AGENTS.md:575) and `docs/Audit/agent-23-docs-hygiene.md:60,294,295` (AGENTS.md:822, :575, :566–571, :583–616, :883–915). I counted 123 `AGENTS.md:NNN` references repo-wide in lock scope; only these ~4 are ≥566 (board region) — [RAN grep over docs/ README.md tests/].
- **Consequence:** Either the implementer "updates the lock" by quietly narrowing scope (a hygiene regression disguised as a green build, of exactly the rot class the lock exists to stop), or breaks the lock on the four in-scope refs and has no budgeted work item for re-anchoring.
- **Evidence:** `tests/conventions/test_docs_references.py:24–40` (scope + exclusions); `AGENTS.md:566` ("## Live work state — the coordination board") through `:918`; board bytes [RAN `awk 'NR>=566' AGENTS.md | wc -c` → 79,307]; the four audit-doc citations listed above.
- **Suggested plan change:** Make P0-7 name the decision explicitly (it is operator-level): (a) extend the lock's scope to the new board file notwithstanding the `docs/agent-ops/` exclusion rationale, (b) put the board somewhere the lock already covers (e.g., `docs/board.md`), or (c) accept deliberate de-locking with a documented reason in the lock's exclusion list. Whichever is chosen, P0-7's work items must include re-anchoring the four in-scope board-region citations, and the acceptance should be "lock green **with** the board file's lock status decided and the four re-anchors done," not bare "lock green."

### F-003 [MINOR] P0-6's "stale rows (H1, H3.1, H3.6)" are audit shorthand, not row IDs in the target file
- **Problem:** `docs/Audit/VISION_GAP_REGISTER.md` (49 lines, verified) has no rows labeled H1/H3.1/H3.6; its rows are named by roadmap item text ("Real-model end-to-end task (Horizon 1 exit)", "Human-attention measurement (Horizon 3)", …). The H-numbers are ROADMAP Horizon item ids used by `docs/Audit/agent-24-vision-roadmap.md:105–111` (H1.2/H1.3/H1.4/H3.1/H3.6) and by the audit's line 50. An implementer cannot mechanically resolve which register rows to re-mark.
- **Consequence:** Guesswork or a wrong-row edit; the acceptance ("docs-references lock green") does not measure row truthfulness at all — the lock only checks `path:line` mechanics, and the dead citation P0-6 also fixes lives in `docs/plans/`, which the lock **excludes** (verified in the test's scope list), so the lock cannot catch its fix or regression either.
- **Evidence:** grep of `docs/Audit/VISION_GAP_REGISTER.md` for `H1\b|H3\.1|H3\.6` → no matches; `docs/Audit/agent-24-vision-roadmap.md:105–111`; audit line 50.
- **Suggested plan change:** P0-6 should carry the resolved mapping (e.g., "H1 → the 'Real-model end-to-end task (Horizon 1 exit)' row; H3.1 → attest row; H3.6 → evals row — confirm against the Wave-0 docs investigation") and an acceptance that is content-checkable (e.g., each re-marked row names the later wave that delivered it).

### F-004 [MINOR] P0-2's work-item bullet omits the `.coverage` untrack that §0.2's correction-of-the-correction explicitly keeps in P0-2
- **Problem:** §2's P0-2 bullet reads only "Add `*.pem`, `*.key`, `credentials*.json`, `id_rsa*`." The §0.2 nested correction says "The untrack fix stays in P0-2," and the campaign board repeats it ("gitignore + `.coverage` untrack", `AGENTS.md:912`). An implementer reading only the §2 bullet would add four patterns and stop. Verified: `.coverage` IS tracked at baseline ([RAN `git ls-tree -r -l 1b534b6 -- .coverage` → blob 18f99fd, 122,880 bytes]) and `.gitignore` has no `.coverage` entry ([RAN `grep -n coverage .gitignore` → no match]) — so the plan's §0.2 first "correction" (not tracked) is wrong, the orchestrator's correction-of-the-correction is right, and the untrack additionally needs a `.gitignore` entry or the file reappears as untracked noise and can be re-added by a careless bulk add.
- **Consequence:** Half-done P0-2; the compiled binary stays in git or returns.
- **Evidence:** `git ls-tree 1b534b6 -- .coverage`; `git ls-files .coverage` at HEAD → `.coverage`; `.gitignore` tail (no `.coverage`); plan §0.2 and §2 P0-2.
- **Suggested plan change:** Fold into the P0-2 bullet: "add the four secret patterns, **plus `.coverage`**, and `git rm --cached .coverage`." Optionally note that no tracked file matches the new secret patterns today ([RAN `git ls-files | grep -E '\.pem$|\.key$|credentials[^/]*\.json$|id_rsa'` → none]), so the ignore additions break nothing tracked.

### F-005 [MINOR] P0-3: "CI installs from it" is underdetermined against seven real install sites and one deliberate design choice in ci.yml
- **Problem:** Install sites today: ci.yml matrix shapes `""`/`[dev]`/`[all]` (`ci.yml:99–121`, install at :365), the gate-tooling step that derives pytest/ruff/mypy/hypothesis versions **from pyproject's dev extra at runtime** (`ci.yml:373–397`, explicitly "a second copy of that list is a second place to forget to update it"), four more ci.yml jobs (`:526,543,594,644,695`), `deploy.yml:80,150`, `eval-integration.yml:39` (plus the npm install at :36, P0-4's target). A `uv.lock` is invisible to plain `pip install -e .` — adopting it means switching those steps to `uv sync`/`uv pip` with the lock, reworking the bespoke venv-without-pip fallback and retry wrapper (`ci.yml:320–365`), and deciding whether gate-tooling pins come from the lock or stay pyproject-derived (if they stay, the gate tools remain floating while the acceptance still reads green).
- **Consequence:** Half-converted state (matrix locked, deploy/eval floating) passes the acceptance as worded; the "three install shapes" criterion (`ci.yml:99–121`, verified) is measurable but does not name the other sites; budget risk to P0's 1–2 day estimate.
- **Evidence:** the ci.yml/deploy.yml/eval-integration.yml lines above; `uv 0.13.12` present ([RAN `uv --version`]); Appendix A claims uv availability — verified.
- **Suggested plan change:** P0-3 should enumerate the install sites it converts (or explicitly declare the ones that stay pip-based and why), state the gate-tooling decision (lock-derived pins recommended), and keep the orchestrator's Wave-2 "deep item" treatment. The acceptance stays "green on all three shapes" but adds "every listed install site consumes the lock or is named as an exception."

### F-006 [MINOR] P0-8 covers Garage's static credentials but not SeaweedFS's in the same script
- **Problem:** P0-8 says "Generate the Garage `rpc_secret` and admin token at test-env startup instead of committing them (`scripts/test-env.sh:170-206`)." The citation range is accurate, and within it SeaweedFS's identity credentials are also committed static literals: `scripts/test-env.sh:170` (`accessKey: "paa-test-key"`, `secretKey: "paa-test-secret"` in the heredoc) and `:239` (exported as `PAA_TEST_S3_ACCESS_KEY/SECRET_KEY`). Test-only values, but the plan's own objective ("make current config truthful," no committed static creds) is inconsistent as scoped.
- **Consequence:** Either a follow-up finding (the audit's Track B would re-raise it) or an inconsistent acceptance.
- **Evidence:** `scripts/test-env.sh:170,190,201,239` (grep-verified exact lines).
- **Suggested plan change:** Extend P0-8 to generate both backends' credentials at startup (the script already exports `GARAGE_RPC_SECRET` after generation — the pattern exists), or state why SeaweedFS dev-only keys stay static.

### F-007 [MINOR] P2-1's "unattended" signal is undefined
- **Problem:** P2-1 refuses the process-sandbox degrade "when the run is unattended (daemon, CI, automation)," but no unattended/headless concept exists in the runtime today ([RAN grep for `unattended|headless` in `src/paa/config.py`, `src/paa/cli/main.py` → only interactive-wizard/dashboard options]). TTY-sniffing is the obvious wrong proxy (CI often has a TTY; daemons may not).
- **Consequence:** The refusal either never fires (daemon path not detected) or blocks legitimate interactive-adjacent flows; acceptance "an unattended run … refuses by name" is not implementable without first defining the signal.
- **Evidence:** grep results above; `src/paa/sandbox/__init__.py:115–117` ("auto never fails, it degrades") confirms the degrade premise is real. `PAA_ALLOW_PROCESS_SANDBOX` does not exist yet ([RAN grep in src/ → no match]), so no flag collision — the plan proposes it as new, correctly.
- **Suggested plan change:** Define the signal: an explicit opt-out at the entry points that are unattended by construction (daemon, `paa record run` in CI, automation mode) rather than environment sniffing.

### F-008 [MINOR] P1-7's structural guard covers only the built-in tool registry — custom host tool sets escape by design
- **Problem:** "Mutating" is a name-glob classification: `DEFAULT_MUTATING_TOOLS` is a glob tuple (`write*`, `edit*`, `bash*`, `shell*`, `*delete*`, `send_*`, `submit_task`, …) at `src/paa/coder/permissions.py:208–223`, and the code explicitly allows callers to override the set (`ToolPermissionPolicy(mutating_tools=…)`, `permissions.py:203–206`; `agent.py:254`, `pipeline.py:204` extend with `MUTATING_RUNTIME_TOOLS`). A CI guard that "enumerates every tool flagged mutating" can enumerate the built-in registry only.
- **Consequence:** "A new mutating tool without a decision fails CI" holds for built-ins; a host (MCP/skill/skill-adapter tool) that passes a custom set is not enumerated — the guarantee the acceptance implies is broader than what the guard can deliver.
- **Evidence:** the permissions.py/agent.py/pipeline.py lines above.
- **Suggested plan change:** State the guard's boundary in the plan, and have the guard assert the *default set* coverage (fail on any newly registered built-in tool whose name matches no decision) while docs carry the custom-set caveat.

### F-009 [NIT] P1-4's second line anchor is three lines off
- **Problem/Evidence:** `rpc_host.py:1160` is exactly the completion door (`await self._journal.call_completed(seq, spec.method, result)`); `pipelines/sandboxed.py:276` sits in the comment block above the actual `call_completed` at `:279`. Drift, not substance.
- **Suggested plan change:** None needed for the orchestrator; the implementer anchors on the call, not the number.

### F-010 [MINOR] P0-4 has no acceptance criterion and no test would catch re-unpinning
- **Problem:** The acceptance list (§2) covers P0-1 (401), P0-3 (lockfile shapes), P0-5 (parity test), and the docs checks — P0-4 (npm pin) has nothing: no assertion that `eval-integration.yml` pins an exact version, so nothing fails if a future edit re-unpins. The workflow is dispatch-only with no fork-PR exposure (audit line 78), so severity is low, but the repo's own pattern is to lock workflow shape with tests (`tests/ci/test_workflow_shape.py`).
- **Consequence:** Silent regression to the pre-P0 state.
- **Suggested plan change:** One conventions-style assertion (exact-version literal present in `eval-integration.yml`) added to the P0 acceptance.

### F-011 [NIT] §0.2's first correction is factually wrong but is already annotated inline
- **Problem/Evidence:** The plan's "correction" of the audit (".coverage … is not tracked") is disproven at the baseline ([FACT, `git ls-tree 1b534b6 -- .coverage`]); the orchestrator's correction-of-the-correction sits directly beneath it and is correct. The document is self-inconsistent by construction but the net work item (P0-2 untrack) is right.
- **Suggested plan change:** Keep the annotation; no action. (Recorded so Appendix B can state the final truth once.)

### F-012 [MINOR] P4-3 lists four assertions that already exist — the plan should target the actual residual
- **Problem:** P4-3 says "Extend `tests/ci/test_workflow_shape.py` to assert no `pull_request_target`, SHA-pinned actions, least-privilege permissions and the trusted-context property." All four already exist and pass: `tests/ci/test_workflow_shape.py:102–104` (no pull_request_target), `:148–156` (digest pinning), `:112–117` (permissions: contents: read and nothing wider), `:136–220` (trusted-context/strict-fail properties). The genuine residual is stated in `bundle-verify.yml:21–24` and the audit (line 42): on `pull_request`, the workflow **file** itself is PR-authored (merge ref) — the `workflow_run`/merge-queue pattern (P4-2) is what closes it.
- **Consequence:** An implementer could re-test existing properties, ship green, and claim the item done without touching the real gap.
- **Suggested plan change:** Rewrite P4-3 as "extend the shape test to the workflow_run pattern's new properties (workflow-file authenticity, artifact provenance from the PR, required-check reporting)" and keep the existing four as regression guards.

## 5. Assumption table

| # | Plan assumption (location) | Status | Evidence |
|---|---|---|---|
| 1 | `.coverage` git-tracked at baseline (§0.2 correction-of-the-correction, App. A) | **Verified TRUE** | `git ls-tree -r -l 1b534b6 -- .coverage` → blob 122,880 B; `git ls-files .coverage` lists it; `git check-ignore` no match. Plan §0.2's first correction is FALSE (F-011). |
| 2 | AGENTS.md ≈116 KB (§2 P0-7, App. A: 116,535 B) | Verified TRUE | `git cat-file -s 1b534b6:AGENTS.md` → 116535; at HEAD bfcd61b → 117,511 B (campaign registration +976 B). |
| 3 | Board lives in AGENTS.md (P0-7) | Verified TRUE | `AGENTS.md:566` "## Live work state — the coordination board" through `:918`; board bytes 79,307 (→ AGENTS.md minus board ≈ 38.2 KB < 40 KB target: arithmetic feasible but ~1.8 KB headroom). |
| 4 | No lockfile (§0.1, P0-3) | Verified TRUE | No `uv.lock`/`*.lock`/`requirements*.txt` at root; audit line 76 concurs ("all deps ranged"). |
| 5 | `eval-integration.yml:36` installs `@anthropic-ai/claude-code` unpinned (§0.1, P0-4) | Verified TRUE | grep → exact line 36; only npm install in workflows. |
| 6 | Ledger: 673 rows, 599 REMAINING, all MEDIUM(210)/LOW(389); 4 CRITICAL + 69 HIGH fixed (§0.1) | Verified TRUE | [RAN python csv parse] → 673 rows; REMAINING 599 (MEDIUM 210, LOW 389); FIXED 74 = 4 CRITICAL + 69 HIGH + 1 MEDIUM. |
| 7 | F-17-07: `observe` refuses reserved child env, `record run --env` does not (P0-5) | Verified TRUE | `src/paa/cli/observe.py:169–171` refusal; `src/paa/cli/record.py:136–155` only KEY=VAL shape check; test template exists at `tests/observe/test_cli.py:125–137`. |
| 8 | Static creds at `scripts/test-env.sh:170-206` (P0-8) | Verified TRUE (+ F-006 extension) | `:170` SeaweedFS keys, `:190` Garage rpc_secret, `:201` admin_token, `:239` exports. |
| 9 | Dead citation `docs/plans/2026-11-21-pipeline-platform-spec.md:7` (P0-6) | Verified TRUE | Line 7 cites `2026-11-12-next-spec-2.md`; file absent (`ls` → No such file). |
| 10 | "IN DISCUSSION" header on `2026-12-13-evidence-runtime-implementation.md` (P0-6) | Verified TRUE | `:3` "- Status: IN DISCUSSION". |
| 11 | VISION_GAP_REGISTER rows H1/H3.1/H3.6 stale (P0-6) | Partially verified | File exists at `docs/Audit/`; row *staleness* is the audit's finding (audit:50) — not re-verified row-by-row here; the H-id mapping is indirect (F-003). |
| 12 | No effect producers; nothing outside `src/paa/effects/` uses capture_prior/EffectSpec (§0.1, P1-1) | Verified TRUE | `capture_prior` only in `effects/files.py`/`effects/rollback.py`; `EffectSpec` only in `effects/*` + the attach point `pipelines/journal.py:372–385`; `fs_write_tools.py` contains no effect code. |
| 13 | RecursionGuard unwired (§0.1, P2-3) | Verified TRUE (class) with F-001 caveat | `RecursionGuard(` constructed only in `tests/sandbox/test_recursion.py`; `sandbox/recursion.py:28–36` self-documents; compose/delegation already enforce depth (F-001). |
| 14 | Three CI install shapes (acceptance, P0-3) | Verified TRUE | `ci.yml:99–121` matrix extras `""`/`"[dev]"`/`"[all]"`. |
| 15 | venv versions pytest 9.2.0 / mypy 2.4.1 / ruff 0.17.6; uv 0.13.12 (App. A) | Verified TRUE | [RAN] all four version checks match. |
| 16 | Board gate numbers (7,353 collected etc., CI 17/17) (App. A) | Consistent, not re-run | `AGENTS.md:592` + board tail record them verbatim; suite not re-run (out of scope), as the plan itself states. |
| 17 | PAT exposure (P0-1) | UNVERIFIED by necessity | Not in repo/history per audit pickaxe (:68,:83); chat-log exposure assumed true; operator action. |
| 18 | `PAA_ALLOW_NON_LOOPBACK` exists (P2-5) / `PAA_ALLOW_PROCESS_SANDBOX` is new (P2-1) | Verified TRUE | `src/paa/cli/main.py:881,906`, `config.py:1093`; no match anywhere for the new flag. |
| 19 | Gate/submit endpoints unauthenticated; "any local user can approve a gate" (P2-5) | Verified (endpoints) + INFERENCE (threat) | `api/app.py:124–125` `/tasks`, `:181–182` `/gate` — no auth middleware found (grep auth/bearer/token → none). Multi-user-host risk follows if bound to loopback on a shared machine. |
| 20 | Lockdown egress check "unreachable" / reasons shadowed (P2-6, D3) | Verified TRUE (ordering) | `agents/policy.py:250–258` runs `_check_permissions` before `_check_lockdown`; `core/types.py:548` LOCKDOWN grants only `SANDBOX_RUN` → a declared-NET_EGRESS step fails with the generic "permissions not granted" reason before the lockdown branch's true reason (:321–322). Content-pattern branch (:318) is reachable; the plan's "so it is reachable" is slightly imprecise but the substance (recorded reason is not the true one) holds. |
| 21 | Four pattern widenings match real pattern gaps (P2-6, D4) | Verified TRUE | `policy.py:62` `TRUNCATE\s+TABLE` (misses `TRUNCATE x` without TABLE), `:63` `git push.*--force` (misses `-f`); AGENTS.md:512–513 names the same four findings. |
| 22 | P1 machinery exists (journal hooks, CAS store, kinds, rollback CLI) | Verified TRUE | `coder/journal.py:9–16` (PROPOSED→execute→COMPLETED/FAILED/DENIED), `pipelines/journal.py:372–385` (effect attach point, versioned), `effects/files.py:92–136` (sha256 CAS capture), `effects/spec.py:75–87` (`file_write`/`file_edit`/`irreversible` — no `file_delete` yet, as P1-2 assumes), `cli/main.py:309` rollback; "ledger-before-side-effect" is the repo's own contract term (`coder/journal.py` head, audit agent-03:120–121). |
| 23 | P3/P4 premises (G1 runbook, 403 blocker, spec §10 boxes 1–13, §11 nine decisions, workflow-shape test, live_server_pass.py) | Verified TRUE | `docs/operations/2026-11-09-next-spec/g1-decision.md` exists; audit:33 (403); `NEW_PRODUCT_SPEC.md` §10 at :567 with exactly 13 checkboxes, §11 at :591 with exactly 9 numbered decisions, §9.2 :542, §13.2 :653; `tests/ci/test_workflow_shape.py` and `scripts/live_server_pass.py` exist. |
| 24 | P1-4 anchors `rpc_host.py:1160` / `sandboxed.py:276` | Verified (1160 exact; 276 ≈ 279) | See F-009. |
| 25 | npm pin "≥2 weeks old" available | UNVERIFIED | Registry check at execution; trivial. |
| 26 | P1 capture overhead <10% ≤1 MB | UNVERIFIED (self-declared hypothesis) | Plan acceptance 7 handles it by requiring measurement. |
| 27 | Workspace "jail" validation for P1-4 | UNVERIFIED | Jail enforcement code not deep-read here; flag for P1 investigator. |

## 6. Parallelism and ownership check

**Within P0 (this run's waves):** the five agent-executable items partition cleanly by file — P0-2 (`.gitignore`, index), P0-3 (`ci.yml`/`deploy.yml`/`eval-integration.yml` installs + new `uv.lock`), P0-4 (`eval-integration.yml:36` — **note**: P0-3 and P0-4 both touch `eval-integration.yml`; one owner or sequenced edits, trivial), P0-5 (`cli/record.py` + `tests/recorder/test_cli.py`), P0-6 (`docs/plans/*2026-11-21*`, `docs/plans/*2026-12-13*`, `docs/Audit/VISION_GAP_REGISTER.md`), P0-7 (`AGENTS.md` + new board file + **owns `tests/conventions/test_docs_references.py`**), P0-8 (`scripts/test-env.sh`). The one real ownership rule to enforce: **P0-6 must not touch the citation-lock test** (it belongs to P0-7), and **P0-7 lands after P0-6's doc edits** so the re-anchor pass sees final content. The run's own wave plan (Wave 1 surface fixes → Wave 2 board move + lockfile, per `AGENTS.md:916–917` and COMMS) already encodes this.

**P1 ∥ P2 after P0:** file-disjoint in the main (`fs_write_tools.py`/`effects/*`/`coder/journal.py` vs `sandbox/*`/`api/*`/`agents/policy.py`), with three soft collisions the plan should name: (1) **P1-3 and P1-7 share the "classified irreversible" vocabulary** — one owner or a contract note, else the guard and the classification drift; (2) **P1-1 and P1-2 both touch the TOOL_CALL payload schema** (P1-1 makes effects ride it; P1-2 is itself "a payload schema bump") — sequence P1-1 before P1-2 under one schema version bump, not two; (3) **P2-6 edits AGENTS.md's operator-rules section after P0-7 shrank it** — fine sequentially, but the 40 KB budget (only ~1.8 KB headroom after the board move, §5 row 3) must be respected by P2-6's edits.

**Hidden shared-file conflict the plan misses:** P0-7's board move invalidates the four in-scope AGENTS.md:566+ citations (F-002) — the re-anchor work is unbudgeted and sits at the seam of P0-6 and P0-7.

## 7. Test strategy gaps

1. **No fail-first path for P2-3** (F-001) — the only Phase-2 acceptance that can pass pre-fix.
2. **P0-4 has no catching test** (F-010) — the pin can silently regress.
3. **P0-6's acceptance measures the wrong thing** (F-003) — the lock is mechanical, excludes `docs/plans/` (where the dead citation lives), and cannot see row truthfulness. Suggest content-level acceptance per row.
4. **P0-7's acceptance is vacuous for its own core risk** (F-002) — "lock green" passes because the board left scope. Suggest: lock status of the board file decided + four re-anchors + a byte-budget check (`AGENTS.md < 40 KB` is stated and measurable — good).
5. **P0-2 has no assertion** that the new patterns actually ignore (a one-line `git check-ignore` probe in a conventions test would do; hygiene-level).
6. **P0-5 is the model item** — explicit fail-first, template test exists (`tests/observe/test_cli.py:130`), natural home `tests/recorder/test_cli.py`. No change needed.
7. **P1's test design is the strongest part of the plan** (kill -9 drills, digest-mismatch refusal, exactly-once settle, structural guard, measured overhead) — the only gap is the guard's boundary (F-008) and the D1 option-A cost (manifest hashing every shell call is O(workspace); the plan should require the same measured-overhead treatment for whichever D1 option is chosen).
8. **P0-3's acceptance is measurable but mechanism-blind** (F-005) — "green from the lockfile" should name which steps consume the lock.

## 8. Pre-mortem (top three failure scenarios)

1. **The board move "succeeds" but hygiene regresses.** P0-7 lands; the lock goes green because the board silently left its scope; the four in-scope citations get re-anchored by line-number fudging; six months later the board's `path:line` citations rot with nothing to catch them. *Does the plan cover it?* Partially ("update the citation lock") — it must resolve the scope decision explicitly (F-002) before dispatch.
2. **The lockfile item eats the phase.** The implementer discovers `uv.lock` is invisible to the seven pip install sites and ci.yml's hand-rolled venv/retry/tooling machinery; P0's 1–2 day budget becomes the whole week; half-converted CI passes the acceptance while `deploy.yml`/`eval-integration.yml` still float. *Covered?* Partially — the run's board already defers P0-3 to Wave 2 as deep; the plan needs the install-site list and the gate-tooling decision (F-005).
3. **Delegation containment gets a fake-green test.** P2-3's implementer writes the depth-limit test, it passes against the existing compose/DelegationGraph enforcement, and the "wired" RecursionGuard double-guards nothing at the process boundary. *Covered?* No — the plan must scope the test to the cross-process spawn path and demand fail-first evidence (F-001).

## 9. Second-order effects

- **P0-2 ignore patterns:** future legitimate fixtures named `*.key`/`credentials*.json` become silently invisible; a conventions note or `!` allowlist escape should be stated once (trivial).
- **P0-3 lock adoption:** changes the documented install story (README/quick-start); `scripts/status.py --check` compares a generated block — if any generated text mentions install commands, the lock change must regenerate it (UNVERIFIED whether it does; cheap to check at execution).
- **P0-7:** the board's per-wave commit workflow (orchestrator commits board updates each wave close) must repoint at the new board path; every agent's write instructions cite AGENTS.md sections — those pointers need the same re-anchor treatment as the four audit citations.
- **P0-8 dynamic creds:** anything consuming fixed `PAA_TEST_S3_ACCESS_KEY` values (compose env, docs) must now read the script's exports — the `GARAGE_RPC_SECRET` export pattern already exists, so this is mechanical, but every consumer needs the sweep.
- **P2-5 bearer token:** all client surfaces (CLI/TUI/daemon) learn to read `PAA_HOME`'s token file; an untokened workflow break is a *desired* refusal here, but the plan should name the migration for existing local automation.
- **P2-6 widenings:** more blocked patterns → the `false_blocks` metric on the P3 run is the right check (plan already says so); the reordered lockdown check changes recorded refusal reasons → goldens updated (plan already says so). Second-order: other tests asserting the old refusal text will also fail — the plan's golden-update note should say "and any other assertion pinning the old reason string."

## 10. Questions for the orchestrator

1. **[BLOCKING for Wave 2 / P0-7 dispatch]** Which citation-lock outcome for the moved board: (a) extend lock scope to the board file despite the `docs/agent-ops/` exclusion rationale, (b) place the board outside `docs/agent-ops/` (e.g., `docs/board.md`), or (c) accept deliberate de-locking with a documented reason in the lock's exclusion list? (F-002.)
2. [Non-blocking] Confirm P0-3's install-site list (all seven pip sites vs the three matrix shapes) and the gate-tooling pin source (lock vs pyproject). (F-005.)
3. [Non-blocking] Confirm P0-8 covers SeaweedFS keys or records why they stay static. (F-006.)
4. [Non-blocking] Confirm P2-3's boundary (cross-process spawn only) and its fail-first test design. (F-001.)
5. [Non-blocking] P2-1: is the unattended signal an explicit entry-point flag (recommended) or an environment heuristic? (F-007.)
6. [Non-blocking] D1 decision input: option A's per-shell-call manifest hash cost on large workspaces should be measured under the same acceptance-7 overhead rule before choosing. (No defect — the plan already offers option B.)

## 11. What the plan gets right

- **Phase 0's factual base is solid.** I verified every §0.1 claim independently (findings: assumptions table rows 1–10, 12–14): ledger counts exact, F-17-07 real, static creds real, unpinned npm real, no lockfile real, missing gitignore patterns real, AGENTS.md size exact. One wrong sub-claim (§0.2's `.coverage` correction) is already rebutted inline by the orchestrator's correction-of-the-correction, and the net work item survives.
- **The risky-two call is correct.** P0-3 (lockfile vs bespoke CI plumbing) and P0-7 (board move vs citation lock) are exactly the two items where the codebase pushes back; the run's wave plan defers both to Wave 2.
- **P0-5 is specified the way every item should be:** named refusal, named parity test, explicit fail-before/pass-after acceptance, and the template test already exists in-tree.
- **P1's undo design is honest and grounded in real machinery** — the ordering invariant matches the repo's own "ledger-before-side-effect" contract (`coder/journal.py` head), the attach point exists (`pipelines/journal.py:372–385`), the CAS capture exists (`effects/files.py`), the compensation vocabulary exists (`file_write`/`file_edit`/`irreversible`), and the scope-out (external effects stay reported-not-fixed) is stated rather than implied.
- **P2's containment items target verified seams:** auto-degrade is real (`sandbox/__init__.py:115–117`), the API really has unauthenticated gate/submit endpoints, the lockdown reason-shadowing is a real ordering fact, and the four pattern widenings match the actual regex gaps.
- **Sequencing is sound.** P1∥P2 after P0; P3 needs P1+model key; P4 needs P3 evidence; P5 needs P3; P6 needs P3+P4+recruited teams; P7 needs gate G-B; recruitment (Track A) starts at P0/P1 because lead time dominates — all consistent with the phase contents, and each phase ends in a third-party-verifiable artifact, not just a green build.
- **The plan self-corrects honestly** (§0.2 corrections with provenance, the 15% triage cap, hypothesis-labeled defaults, a kill gate with pre-registered metrics).

## 12. Scratch files

None. Directory `/tmp/planrev-W0-REV-PLAN/` was created but no files were written to it; all work was done via in-place commands whose outputs are quoted in this report.
