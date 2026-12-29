# Brief — W0-INV-03 (Investigator, read-only) · wave 0 · run 20261229-issue-sweep

## 1. Role and mission
Mission: establish which parts of issue #311 (third-party Claude Code ACP bridges need version and
digest pinning) are already fixed on `main`, what is missing (is an actual pinned bridge BINDING
present, or only the enforcement?), and the REAL pin facts for `@zed-industries/claude-code-acp`.
Why: no PR exists; we must open one PR that fully closes #311 without inventing facts.
Your role: read-only investigator.

## 2. Required reading (in this order)
1. `.../templates/STANDING-ORDERS.md` (binding)  [RUN = /home/z/projects/PAA/download/ops-20261229-issues]
2. `/home/z/projects/PAA/Personal_AI_Automations_OS/AGENTS.md` (in full)
3. Issue text: `RUN/issues/311.md`
4. Report template: `RUN/templates/REPORT-TEMPLATES.md` (Investigation)
5. Repo (read-only, `main` @ 8eeaf897, has `.venv`): `/home/z/projects/PAA/Personal_AI_Automations_OS`
   Key: `src/paa/thread/harness.py` — the row model (`third_party_acp_bridge`, `package_name`,
   `version`, `package_digest`, `approval_mode`, `_ACP_BRIDGE_APPROVAL_MODES`, the `ACP_BRIDGE_UNPINNED`
   refusals, `verified`, `evidence_tier_cap`, `known_bypass_paths`), every row that sets
   `third_party_acp_bridge=True` (is there one?), `docs/adr/0060-*.md` (verified-facts check the
   registry runs — find the code that performs it: grep `verified_facts`, `HARNESS_FACTS_UNVERIFIED`),
   `tests/thread/test_harness_rows.py`, `tests/thread/test_harness.py`.
6. History: `git show 8a337df9 --stat` and `git show 0329902e` (the two #311 commits on main).

## 3. Task
A. Acceptance audit of the issue's "Fix": (1) pick ONE bridge — is any bridge chosen/bound on main?
   (2) pin exact version AND digest in the binding — what exactly does `package_digest` have to be
   (lowercase hex of WHICH artifact: the npm tarball? a binary?) — read the validator; (3) record the
   bridge's approval mode in the row — what are the allowed modes and what does the chosen bridge
   actually support (claude-code-acp reads Claude Code's `permissionMode`? report what the package
   README says, fetched read-only); (4) "Do not accept a bridge that is not pinned" — is refusal
   fail-closed and tested (whitespace, wrong length, uppercase, unknown mode)?
   Classify DONE / PARTIAL / MISSING with `path:line`.
B. External facts (read-only network): `https://registry.npmjs.org/@zed-industries/claude-code-acp`
   (latest 0.16.2). Report `bin`, `dependencies` (it depends on `@anthropic-ai/claude-agent-sdk`), the
   tarball URL, `dist.integrity` (sha512), `dist.shasum`; download the tarball to `/tmp/inv-311/`,
   compute **sha256** of the tarball; inspect its `package.json` `bin` entry and `README` for the
   approval/permission mode semantics and the ACP client capabilities it expects. Report facts only.
C. Is the digest in the harness a sha256 of the npm tarball? Then the sha512 `integrity` is a different
   scheme — state exactly which the code needs and how an implementer can produce it reproducibly
   (document the command). Note any supply-chain caveat honestly (npm tarball sha256 is stable; the
   transitive `claude-agent-sdk` dependency is NOT pinned by it — what does that imply for a
   fail-closed binding and for the row's `verified`/`evidence_tier_cap`?).
D. Patterns: how is an existing verified or unverified row declared and tested (e.g. the opencode-acp
   manifest row / codex-acp PR row `origin/fix/303-codex-acp-adapter:src/paa/acp/codex.py`)? Which
   registry snapshot tests must change when a row is added? Exact scoped pytest commands.

## 4. Ownership
WRITE-SET: only `RUN/reports/w0-investigation/W0-INV-03-issue311.md`. READ-ONLY: everything else.
FORBIDDEN: git state changes, repo edits, `gh`. Scratch only under `/tmp/inv-311/`; list every file.

## 5. Deliverables
Report (ORCH-DIGEST first) ending with a precise recommended change list and test plan for a new PR
that fully closes #311. Final message ≤ 10 lines: `STATUS | W0-INV-03 | #311 | report | none | blockers`.
