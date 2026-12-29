# Brief — W1-IMPL-311 (implementer, design note first) · wave 1 · issue #311
Read W1-COMMON.md first. Mission: bind ONE Claude Code ACP bridge with real version + digest pinning that is ENFORCED at launch
(operator decision D3: `@agentclientprotocol/claude-agent-acp@0.120.1`, not the deprecated package the issue names). Failure =
a pin that is only paperwork, or a row that claims more than was verified.
Worktree/branch: /home/z/projects/PAA/wt/fix-311-claude-acp-bridge · fix/311-claude-code-acp-bridge-pin (fast-forwarded to main 69f76506; if not, `git merge --ff-only origin/main`).
Required reading: W0-INV-03 report §3, §6-9, §10 (facts + §10.3 digest commands), §11 (risks, option a/b/c), "Recommended change list";
W0-INV-08 §3 (row model), §4 (pinning duplication), §8 (invariants); docs/adr/0060-*.md; src/paa/acp/opencode.py (the resolver shape to mirror —
note sibling issue #290 is hardening it in parallel: identity re-check before spawn; mirror the SAME approach in your resolver).
## Step 1 — design record in your report BEFORE coding (≤ 40 lines)
Adopt INV-03 option (a): `package_digest` = sha256 of the npm tarball (provenance pin; value in INV-03 §10.2 — re-derive it yourself:
download the tarball to /tmp/impl-311/, `sha256sum`, compare). Resolver `src/paa/acp/claude_agent.py` in the opencode.py shape
(scratch HOME, minimal env, bounded timeout, NO raw output in error details): checks installed `package.json` `name`/`version`
against `package_name`/`version_range`, then hashes the installed entry file(s) named in a small repo-owned manifest derived
from the tarball (list them with their sha256 in your report) with `hmac.compare_digest`; resolve once, probe, spawn the SAME path,
re-check identity before spawn. `known_bypass_paths` must name what the pin does not cover (node_modules/, the spawned Claude CLI,
`CLAUDE_CODE_EXECUTABLE` — never in env_allowlist, managed/cwd settings files). `evidence_tier_cap="T1"`.
`verified=True` ONLY if you actually observed the version: you MAY extract the pinned tarball under /tmp/impl-311/ and run
`node <extracted>/dist/index.js --version` (or the bin) ONCE to record the output; never install into the repo or globally;
never run anything else from it. Record `verified_at`, `approval_mode` (read 0.120.1's flags/README first; if its modes are
unknown, use the honest unverified value the vocabulary allows and say so).
## Step 2 — implement
`CLAUDE_AGENT_ACP` HarnessBinding (resolver argv_factory, env allowlist ANTHROPIC_API_KEY only, version_range `==0.120.1`,
third_party_acp_bridge=True, package_name, package_digest, approval_mode, known_bypass_paths, tier T1, dated comment) registered in
`_REGISTRY`; a launch-time digest check at `HarnessRunner.prepare` for bridge rows (this seam is what #303 will reuse);
manifest row in `src/paa/agents/manifest.py` (harness_kind acp, mediated, T1, bypass paths mirrored); refuse padded
`version_range` for bridge rows (M-2) if in scope. ADR-0060 comment / docs reference for the new row.
## Tests
`tests/acp/test_claude_agent_adapter.py` (right pin passes; wrong version, wrong digest, unreadable, absent, wrong package name,
replaced binary → each refuses by name); `tests/thread/test_harness.py` sorted names tuple; `tests/thread/test_harness_rows.py`
real-row test + hostile inputs (padded digest, uppercase prefix, non-hex, padded mode, padded version); launch-time check fails closed.
README STATUS; CHANGELOG (Security).
## Ownership
WRITE-SET: new `src/paa/acp/claude_agent.py`, `src/paa/thread/harness.py` (new row + registry + validator only), `src/paa/thread/harness_runner.py`
(digest check), `src/paa/agents/manifest.py` (one new row), the tests named, docs/adr reference, CHANGELOG, README STATUS.
FORBIDDEN: `src/paa/acp/opencode.py`, `codex.py`, existing vendor rows' bypass text (owned by #304/#290), `client.py`.
Report: /home/z/projects/PAA/download/ops-20261229-issues/reports/w1-impl/W1-IMPL-311.md
