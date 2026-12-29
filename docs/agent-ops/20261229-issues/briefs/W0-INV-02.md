# Brief — W0-INV-02 (Investigator, read-only) · wave 0 · run 20261229-issue-sweep

## 1. Role and mission
Mission: determine exactly what PR #558 (branch `fix/303-codex-acp-adapter`, open, "Refs #303")
delivers against the full scope of issue #303, what remains, and the REAL external facts (exact
version + digest) needed to pin the Codex ACP adapter. Why: the issue must be fully fixed by ONE PR
(the existing #558); we must neither under-deliver nor invent facts. Your role: read-only investigator.

## 2. Required reading (in this order)
1. `/home/z/projects/PAA/download/ops-20261229-issues/templates/STANDING-ORDERS.md` (binding)
2. `/home/z/projects/PAA/Personal_AI_Automations_OS/AGENTS.md` (in full)
3. Issue text: `/home/z/projects/PAA/download/ops-20261229-issues/issues/303.md`
4. Report template: `.../templates/REPORT-TEMPLATES.md` (Investigation)
5. Repo (read-only, on `main`, has `.venv`): `/home/z/projects/PAA/Personal_AI_Automations_OS`.
   The PR branch is fetched as `origin/fix/303-codex-acp-adapter`. Read PR content with
   `git diff origin/main...origin/fix/303-codex-acp-adapter` and
   `git show origin/fix/303-codex-acp-adapter:src/paa/acp/codex.py` (never check it out).
   PR files: `src/paa/acp/codex.py` (new, 161 lines), `src/paa/thread/harness.py` (+42),
   `tests/acp/test_codex_adapter.py`, `tests/thread/test_harness_rows.py`.
6. Context on main: `src/paa/thread/harness.py` (the CODEX exec row, the row model, ADR-0060
   verified-facts fields `verified`, `evidence_tier_cap`), `docs/adr/0060-*.md`, `src/paa/agents/manifest.py`
   (external manifests and `resume='vendor-session'`), `src/paa/agents/acp_adapter.py`,
   `src/paa/thread/engine.py` + `src/paa/thread/record.py` (how a segment/stint records ids —
   where a `sessionId` / `nativeSessionId` could live), `src/paa/acp/client.py` (what the client
   receives from the agent: session/update notifications, `_meta` extensions).

## 3. Task
A. Scope audit: for EACH item in the issue's "Fix" paragraph — (1) codex-acp binding with the adapter
   pinned to an exact version AND digest; (2) ACP `sessionId` and `nativeSessionId` stored on the
   segment so a later stint can resume the native thread; (3) raw-event (`_codex/rawEvent`) and usage
   (`_codex/accountUsage`) notifications used for tracking and budget; (4) exec row kept as fallback —
   classify DONE / PARTIAL / MISSING with `path:line` evidence in the PR branch.
B. The PR currently ships `CODEX_ACP_PINNED_VERSION = None` and `CODEX_ACP_PINNED_SHA256 = None`
   (fail-closed until verified). Determine the exact semantic of the digest in `codex.py` (of WHICH
   bytes: the Rust binary? the npm tarball? a per-platform optional package?) and what the code
   would need to verify at runtime.
C. External facts (read-only network; report exactly what you fetched): the npm registry is reachable —
   `https://registry.npmjs.org/@agentclientprotocol/codex-acp` (dist-tags latest 2.18.0). Fetch the
   packument for 2.18.0 and report: `dependencies`/`optionalDependencies` (platform binaries?), `bin`,
   `dist.integrity` (sha512), `dist.shasum`; then download the tarball(s) to `/tmp/inv-303/` and
   compute **sha256** of the npm tarball and of any bundled/optional binary that `bin` points to.
   Also try `https://api.github.com/repos/zed-industries/codex-acp/releases` (may 404 — report).
   Determine whether the package's actual agent binary is a separate platform package
   (e.g. `@agentclientprotocol/codex-acp-linux-x64`); if so, fetch its packument, download, sha256,
   and whether the binary runs in this sandbox (`--version`; it is Linux x86_64). Report facts only.
D. ADR-0060 honesty: what does the repo require for a row to be `verified=True`? What evidence tier
   could a sandbox-verified binary legitimately claim, and what must stay unverified?
E. Test landscape and exact scoped commands. Also note how `tests/thread/test_harness_rows.py` pins
   rows (any registry snapshot that must be updated when a row changes).

## 4. Ownership
WRITE-SET: only `.../reports/w0-investigation/W0-INV-02-issue303.md`. READ-ONLY: everything else.
FORBIDDEN: git state changes, repo edits, `gh`. Scratch only under `/tmp/inv-303/`; list every file.

## 5. Deliverables
Report (ORCH-DIGEST first). End with a precise recommended change list for completing #303 in PR #558
(files, symbols, what; where the segment stores ids; how raw-event/usage notifications flow) and a
test plan. Final message ≤ 10 lines: `STATUS | W0-INV-02 | #303 | report | none | blockers`.
