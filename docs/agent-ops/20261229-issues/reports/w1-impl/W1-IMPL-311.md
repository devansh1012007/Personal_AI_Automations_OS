# W1-IMPL-311 — Implementation: issue #311 (Claude Code ACP bridge, enforced pin)

<!-- ORCH-DIGEST:START -->
agent: W1-IMPL-311 | role: IMPL | task: W1-IMPL-311 | issue: #311
status: DONE
code_commits: b3d21fdb, 2fd71af0, 99f37210, d25c9d33, 2f9408ed (branch fix/311-claude-code-acp-bridge-pin @ 69f76506) | files_changed: 10 (src/paa/acp/claude_agent.py new, src/paa/thread/harness.py, src/paa/thread/harness_runner.py, tests/acp/test_claude_agent_adapter.py new, tests/thread/test_harness.py, tests/thread/test_harness_rows.py, README.md STATUS, CHANGELOG.md, docs/adr/0060-external-harness-boundary-honesty.md; src/paa/agents/manifest.py and tests/agents/test_dispatch.py end identical to main)
tests: added 54, changed 3 (two registry snapshots + one rows test); scoped run: pytest tests/agents tests/thread tests/acp tests/conventions -q -p no:cacheprovider -> exit 0, no failures; ruff check src + new test -> 0; mypy src -> 0 (338 files); scripts/status.py --write/--check -> matches
findings: BLOCKER 0 | MAJOR 0 | MINOR 2 (commit-message trailer defect below; thread door not guarded) | NIT 0   (implementer)
verdict: N/A (IMPL)
ownership_violations: none (the earlier ids-set edit in test_dispatch.py was made under ORCH DECISION 09:44:17Z and is reverted to main by ORCH DECISION 10:04:23Z: `git diff origin/main -- tests/agents/test_dispatch.py` -> empty)
deferred_dependencies: none. One thing the orchestrator must decide: the five commit messages carry `Task:/Agent:/Wave:/Report:` on ONE line with literal `
` separators (bash kept `
` literal); `--amend`/`rebase` are forbidden to me, so a reword is the orchestrator's call
out_of_scope_findings: 4
least_confident_about: the npm global-install layout the resolver assumes (bin symlink -> dist/index.js with the exec bit set; package.json one dir above) — never observed, only inferred from npm's bin-links and package.json `bin`
confidence: high on the enforcement mechanism (every branch tested); med on real-host operability (no global install was made)
<!-- ORCH-DIGEST:END -->

Worktree: `/home/z/projects/PAA/wt/fix-311-claude-acp-bridge`, branch `fix/311-claude-code-acp-bridge-pin`,
base `69f76506` (main). [RAN `git branch --show-current` -> fix/311-claude-code-acp-bridge-pin;
`git log --oneline -1` -> 69f76506 Merge pull request #577; `git status --short` -> empty]

Reading done in the required order: task brief, W1-COMMON, STANDING-ORDERS, AGENTS.md (573 lines, full),
W0-INV-03 §3, §6-9, §10, §11, W0-INV-08 §3, §4, §8, ADR-0060, `src/paa/acp/opencode.py`.


## External facts (re-derived in this worktree run; network = read-only GETs to registry.npmjs.org only)

- GET `https://registry.npmjs.org/@agentclientprotocol/claude-agent-acp/-/claude-agent-acp-0.120.1.tgz` -> 200, 1,027,691 B.
  [RAN `sha256sum` -> `5d583e2cb1828d1a3dc4d7790634fa5a32848d3935efb8fcd61c0624eda591fd`] (equals INV-03 §10.2).
  Cross-checks against the registry's own attestation: [RAN `sha1sum` -> `c20399688509c9f20d73544852f5989d202893b7` == `dist.shasum`];
  [RAN `openssl dgst -sha512 -binary | openssl base64 -A` -> `nGiRJyub…27Lf9ALA==` == `dist.integrity`]. The bytes are the attested artifact.
- GET version metadata (3,555 B): name `@agentclientprotocol/claude-agent-acp`, version `0.120.1`, `bin={"claude-agent-acp":"dist/index.js"}`,
  `engines.node >=22`, `minimumClaudeCodeVersion 2.1.327`, deps all exact (`@agentclientprotocol/sdk 2.16.0`,
  `@anthropic-ai/claude-agent-sdk 0.3.355`, `diff 9.0.0`, `zod 4.6.7`), `dist.fileCount 552`, provenance attestation present, not deprecated.
- Deprecated predecessor confirmed: GET `…/@zed-industries/claude-code-acp/0.16.2` carries `deprecated` ("renamed to
  @agentclientprotocol/claude-agent-acp"). Operator decision D3 selects the successor; the deprecated package is not bound.
- Tarball members [RAN `tar -tzf`]: 552 files, all under `package/`, no absolute or `..` names, regular files only (no links/devices).
  No exec bits in the tarball (`dist/index.js` is 0644 there; npm's bin-links set the bit on install — [ASSUMED], not observed).
- `dist/index.js:42-45` (read): `--version`/`-v`, when `--cli` is absent, prints `packageJson.version` and exits 0 — before
  `applyManagedPolicyEnv()` (:51) and before `serveAcp` (:82). So `--version` starts no agent and reads stdin never.
- **The one allowed execution** [RAN `env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/tmp/impl-311/scratch-home … /usr/bin/node
  /tmp/impl-311/extracted/package/dist/index.js --version` -> exit 1, stdout empty, stderr `ERR_MODULE_NOT_FOUND: Cannot find package
  '@agentclientprotocol/sdk' imported from …/dist/hide-claude-auth.js` (19 lines; Node v24.24.0)]. The `--version` branch is never
  reached because an extracted tarball has no `node_modules` and `npm install` is forbidden. Scratch HOME stayed empty. **The version
  was therefore NOT observed by a run**; `0.120.1` is read from the attested `package.json` and the code that prints it.
- Env the dist reads [RAN grep `process.env\.`]: CLAUDE_CODE_EXECUTABLE, IS_SANDBOX, CLAUDE_AGENT_ACP_PROTOCOL, CLAUDE_AGENT_LOGS,
  MAX_THINKING_TOKENS, ANTHROPIC_BASE_URL/MODEL…, CLAUDE_CONFIG_DIR; `ANTHROPIC_API_KEY` is consumed by the Claude child, not the bridge.
- Permission semantics 0.120.1 (read, never run): `permissions/modes.js:3` `ALLOW_BYPASS = !IS_ROOT || !!process.env.IS_SANDBOX`;
  `session-mode.js:16-27` default start mode `auto` when offered else `default` ("Manual: always ask"); `buildAvailableModes` (:371-417)
  = default/acceptEdits/plan (+auto, +bypassPermissions); non-bypass tool calls reach `client.requestPermission`
  (`v1/acp-agent.js:7201-7217`, `v2/agent.js:281`); `v2/agent.js:1166` `settingSources: ["user","project","local"]`; README §"Trusted
  folders": `<cwd>/.claude/settings.json`/`settings.local.json` run the hooks/apiKeyHelper the workspace names; `managed-policy.js:38-56`
  injects managed-settings env into `process.env`; `claude-cli.js:22-33` `CLAUDE_CODE_EXECUTABLE` redirects the Claude CLI.

## Design record (written BEFORE any code; ≤ 40 lines)

1. Artifact: `package_digest` = tarball sha256 (provenance: what was reviewed); it cannot be re-derived from an unpacked tree, so it is
   declared on the row and enforced through a repo-owned manifest of **entry-file digests** taken from the same attested bytes:
   `dist/index.js` f766071b…f4cb9 · `dist/agent-command.js` 8d49cc7d…8033a · `dist/claude-cli.js` 45a23cf9…e1bfa ·
   `dist/managed-policy.js` bbdaf455…e6b9e · `dist/serve.js` 29e1103a…ed8dc (full values in `src/paa/acp/claude_agent.py`; these are
   index.js's static first-party imports — the chain that decides what runs before any ACP traffic).
2. Resolver `src/paa/acp/claude_agent.py`, opencode.py shape: `get_binding(require_verified=True)`; `shutil.which` → `Path.resolve()`
   once; nearest `package.json` (bounded walk, ≤64 KiB, JSON object) name == `package_name` and version **exactly** the pin
   (`==X.Y.Z`, string equality — a `-preview` suffix must not hide behind the X.Y.Z parser); the entry must BE the manifest's entry
   (a shim pointing elsewhere is refused); every manifest file: present, regular, ≤1 MiB, `hmac.compare_digest(sha256, expected)`;
   shebang interpreter must be on `child_search_path()` (mirrors #290's item 3); returns argv[0] = the realpath'd entry (the SAME path the
   probe and the spawn use). Refusals are `ThreadError` (a `PaaError`) prefixed `ACP_BRIDGE_UNAVAILABLE` / `ACP_BRIDGE_PIN_MISMATCH`;
   no subprocess runs in the resolver, so no raw output can reach details.
3. **Deviation from the letter of "probe in the resolver"**: the `--version` probe stays the one `HarnessRunner.prepare` already runs
   *in the sandbox* (`verify_installed_version`: scratch cwd, from-scratch env, 10 s bound). Reasons: a host probe needs
   `subprocess.run` → the repo convention is `# noqa: S603` (forbidden here); the sync `argv_factory` cannot await; and a second
   execution per launch buys nothing. The row's `--version` is still probed on the same realpath'd path on every launch.
4. Launch seam `HarnessRunner.prepare` (what #303 reuses): a bridge row MUST hand back a `PinnedArgv` (a `tuple` subclass carrying the
   package root + the stat identities captured right after the digest check) — a plain argv is refused `ACP_BRIDGE_UNPINNED`; bridge rows
   always probe (`verify_version=False` does not apply to a pin) and the probe env carries no forwarded credential; after the probe the
   identities are re-checked (`ACP_BRIDGE_REPLACED`), and again in `execute` right before the sandbox spawn. No new field on the frozen
   `HarnessBinding` — the docs lock pins `harness.py:741,748` (`docs/interfaces/opencode-support.md`, not mine), so harness.py gains
   nothing before line 748: the row is appended after `fake-recorded`, its factory imports the resolver lazily, M-2 is fixed in place.
5. Row `claude-agent-acp`: `third_party_acp_bridge=True`, `package_name`, `package_digest="sha256:5d58…"`, `version_range="==0.120.1"`,
   `approval_mode="interactive"` (the bridge asks its ACP client; PAA's mediation of those asks is not integration-proven, so cap T1),
   `env_allowlist=("ANTHROPIC_API_KEY",)`, `host_path_argv=True`, **`verified=False`, `verified_at=None`** — the version was read, not
   observed (see the one allowed execution above). Dated comment states what was verified, what was not, and the exact flip procedure.
6. `known_bypass_paths` name what the pin does NOT cover: node_modules/ dependencies; the spawned Claude CLI / CLAUDE_CODE_EXECUTABLE
   (never in the allowlist); network egress; managed settings; workspace settings files; the client-selectable auto/bypass modes;
   the unpinned `node` interpreter. Manifest row: harness_kind acp, mediated, T1, bypass paths mirrored, binding_id `claude-agent-acp`.

## Amendment to the design record (after ORCH DECISION 2026-12-29T09:44:17Z)

Item 5 changed: the ORCH authorised, under /tmp/impl-311 only, `npm install --ignore-scripts --no-audit --no-fund
--omit=dev` on the extracted package, then ONE `node dist/index.js --version`.
[RAN `npm_config_cache=/tmp/impl-311/npm-cache npm install --prefix /tmp/impl-311/extracted/package --ignore-scripts
--no-audit --no-fund --omit=dev` -> "added 110 packages in 41s", exit 0; cache isolated under /tmp/impl-311, nothing
global, `--ignore-scripts` so no lifecycle script ran.]
[RAN `env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/tmp/impl-311/scratch-home /usr/bin/node
/tmp/impl-311/extracted/package/dist/index.js --version` -> stdout `0.120.1`, stderr empty, exit 0; sha256 of
dist/index.js f766071b…f4cb9 (the manifest's value) before and after; package.json unchanged (2,619 B, same deps);
no process left behind.] **The version was observed.** So the row ships `verified=True`, `verified_at="2026-12-29"`,
and the row's comment records both what was observed and what was not (global install layout, a live ACP session,
the spawned Claude CLI). Everything else in the design record stands.

## 1. Task and acceptance criteria (restated)
Bind ONE Claude Code ACP bridge (D3: `@agentclientprotocol/claude-agent-acp@0.120.1`) with real version + digest pinning
ENFORCED at launch: tarball-sha256 provenance pin; launch-time check of installed package name/version + entry-file
digests with `hmac.compare_digest`; resolve once / probe / spawn the same path with an identity re-check before spawn;
honest `known_bypass_paths`; tier T1; `verified=True` only if the version was actually observed. Row registered,
manifest row, M-2 if in scope, ADR-0060 reference, tests, README STATUS, CHANGELOG (Security).

## 2. Verification that the gap existed (own evidence, worktree @ 69f76506)
- [VERIFIED src/paa/thread/harness.py:509-553 (base)] `package_digest` read only by the validator; [RAN grep
  `package_digest` over src/paa and tests -> no consumer outside the validator and synthetic tests]: a bridge row with a
  wrong-but-well-formed digest and `verified=True` launched. No row set `third_party_acp_bridge` [RAN grep].
- [VERIFIED src/paa/thread/harness_runner.py:105-144 (base)] `prepare` = verified-flag gate + `argv[0] --version`
  probe only; nothing hashed anything.
- M-2 confirmed: base line 540 applied `.strip()` before the exact-pin check [VERIFIED].

## 3. Approach chosen and why (alternatives rejected)
INV-03 option (a), as the brief directs. Rejected: (b) install from the tarball under PAA control (needs network at
deploy; outside "no install" posture and my scope); (c) declaration-only (paperwork); re-hashing the tarball at
launch (impossible from an unpacked tree); checking npm's hidden lockfile `integrity` (a record, as forgeable as
package.json — paperwork); a new `HarnessBinding` field for the manifest (impossible under the docs lock on
harness.py:741,748, see §10). Deviation: no host `--version` probe in the resolver (design record item 3).

## 4. What changed (per file, why)
- `src/paa/acp/claude_agent.py` (new, 372 lines): the resolver + `ENTRY_FILES` manifest (5 entry files, sha256 each;
  re-derive command in the comment) + `BINDING_NAME`/`BIN_NAME`. Checks in order: verified row -> bridge pin present ->
  `which` -> `Path.resolve()` once -> nearest package.json (<=8 levels, <=64 KiB, JSON object with string name/version) ->
  name == package_name -> version == pin (string equality) -> entry IS the manifest entry -> each manifest file: present,
  regular, <=1 MiB, identity equal on both sides of the read, `hmac.compare_digest(sha256, expected)` -> shebang
  interpreter on `child_search_path()` -> returns `PinnedArgv`. Refusals: `ThreadError` prefixed `ACP_BRIDGE_UNAVAILABLE`
  / `ACP_BRIDGE_PIN_MISMATCH` / `ACP_BRIDGE_UNPINNED`; no subprocess, so no output anywhere in details.
- `src/paa/thread/harness_runner.py`: `_Identity`, `file_identity` (dev, ino, size, mtime_ns, ctime_ns, mode;
  `follow_symlinks=False`), `PinnedArgv` (tuple subclass — `__slots__` is impossible on tuple subclasses, so the five
  facts ride `__dict__`), `ensure_unchanged` -> `ACP_BRIDGE_REPLACED`. `prepare`: bridge row + plain argv -> refused
  `ACP_BRIDGE_UNPINNED`; bridge rows always probe, probe env = None (no forwarded credential); `ensure_unchanged` after
  the probe. `execute`: `ensure_unchanged` before the recorder/sandbox spawn.
- `src/paa/thread/harness.py`: M-2 fix in place (line count preserved); `_claude_agent_acp_argv` (lazy import — a
  module-scope import would close the cycle harness -> claude_agent -> harness_runner -> harness); `CLAUDE_AGENT_ACP`
  row with dated verification comment; `_REGISTRY` entry. Nothing before line 748 changed in length (docs lock).
- `src/paa/agents/manifest.py`: `_CLAUDE_AGENT_ACP` (harness_kind acp, mediated, T1, env `ANTHROPIC_API_KEY`,
  bypass paths mirrored) appended to `_SHIPPED_ROWS`.
- `docs/adr/0060-…md`: one Implementation-note bullet (no `path:line` citations). `CHANGELOG.md`: one Security bullet.
- README STATUS regenerated (337 -> 338 files; 11,737 -> 11,791 tests).

## 5. Blast radius and contracts
- [RAN grep `require_verified=True` src/paa -> 10 call sites] unchanged; `get_binding` contract untouched.
- `prepare` behaviour change for bridge rows only: plain argv refused; probe mandatory; probe env without forwarded
  credentials. Non-bridge rows: identical (`test_a_non_bridge_row_is_untouched_by_the_seam`).
- `PreparedHarness.argv` may now be a `PinnedArgv` (a `tuple`): `SandboxSpec.command`, `recorder.record`, `Sandbox.run`
  and the ACP adapter consume it unchanged (it is a tuple).
- Dispatch: the manifest row joins the external pool; `claude-agent-acp` sorts before `claude-code`, so it becomes the
  first external candidate for `refactor`/`test-fix` (dispatch walks ids in sorted order). **Not decided by me** —
  surfaced as NEED/MAJOR; `tests/agents/test_dispatch.py:302-303` asserts the old winner and is outside my write-set.
- Lines 741 and 748 of harness.py are byte-identical to base [RAN sed]; `tests/conventions` passes (exit 0).

## 6. Tests (what each proves; fail-before/pass-after)
`tests/acp/test_claude_agent_adapter.py` (new; synthetic tree whose package.json carries the REAL row's name and pin;
the entry-file manifest is substituted with the digests of the synthetic bytes because the real tarball is not in the
repo — the mechanism is under test, the digests were verified against the tarball in §External facts):
- right pin -> `PinnedArgv(argv==(realpath'd dist/index.js),),` 5 identities; unverified row -> HARNESS_FACTS_UNVERIFIED
  before any read; PATH empty -> ACP_BRIDGE_UNAVAILABLE with the exact install line; versions 0.120.0/0.120.2/
  0.120.1-preview.1/"" -> "outside the pinned range" (observed, range, harness in details); other package name ->
  "belongs to package"; replaced entry -> digest refusal, sentinel bytes absent from message and details; modified
  serve.js / absent claude-cli.js / directory / unreadable (chmod 000, skipped as root) / oversized entry -> named;
  decoy shim inside the same package -> "not the package's pinned entry"; no package.json / invalid JSON / array /
  string / missing fields / oversized package.json -> refused; interpreter off the sandbox PATH (details carry the
  interpreter and "/usr/local/bin:/usr/bin:/bin"); no shebang -> refused; replaced after the check -> ACP_BRIDGE_REPLACED.
- Launch seam: probe runs on the resolved entry with `env == {}` while the launch env keeps ANTHROPIC_API_KEY; probe
  not switchable off; file rewritten during the probe -> ACP_BRIDGE_REPLACED naming the file; file replaced after
  prepare -> refused at execute, no launch spec; bare-argv bridge row -> ACP_BRIDGE_UNPINNED before any probe; non-bridge
  row untouched.
`tests/thread/test_harness_rows.py`: registry set with `_ACP_ROWS`; real-row test (name, `==0.120.1`, tarball sha256,
shape, `interactive`, T1, verified 2026-12-29, `--version` args, allowlist, CLAUDE_CODE_EXECUTABLE absent, host path);
bypass surfaces present; manifest mirror (kind, mode, tier, binding, bypass set, env set); the row resolves only through
its resolver (PATH empty -> ACP_BRIDGE_UNAVAILABLE); hostile inputs: padded/uppercase/non-hex/128-hex digests (8),
padded/relabelled approval_mode (4), padded version_range (6) all refused; `== 1.2.3` still constructs.
`tests/thread/test_harness.py`: sorted names tuple gains `claude-agent-acp` first; unknown-name refusal lists it.
`tests/agents/test_dispatch.py` (ORCH-extended): exact ids set gains the row; renamed "...four external rows".
- Fail-before evidence: [RAN with the M-2 line temporarily reverted in my working copy -> the padded-version test
  FAILED for `==1.2.3\n`, `\t==1.2.3`, `== 1.2.3\n` (and the leading/trailing variants); restored, passes].
  The seam and resolver tests cannot run against base at all (no `PinnedArgv`, no `paa.acp.claude_agent`).
- Commands/results: [RAN `pytest tests/acp/test_claude_agent_adapter.py tests/thread/test_harness.py
  tests/thread/test_harness_rows.py tests/thread/test_harness_runner.py tests/acp/test_opencode_probe.py
  tests/acp/test_opencode_adapter.py -q -p no:cacheprovider` -> all pass]; [RAN same with tests/agents/test_dispatch.py
  -> 1 failed (the :302 assertion), rest pass]; [RAN `ruff check src tests/acp/test_claude_agent_adapter.py` -> "All
  checks passed!"]; [RAN `mypy src` -> "Success: no issues found in 338 source files"]; [RAN
  `pytest tests/conventions -q -p no:cacheprovider` -> exit 0]; [RAN `scripts/status.py --write` then `--check` ->
  "README.md block matches the generated block"].

## 7. Long-run test
- Source: the pin's source is the attested tarball; the row declares it, the manifest encodes it, the resolver
  enforces it on every launch. Re-derivation commands are in the `ENTRY_FILES` comment. A reviewer without the
  tarball can verify the mechanism but not the five digests — stated plainly.
- Load: per launch the resolver reads a few KiB and hashes ~21 KiB (5 files) plus 10 stats; `PinnedArgv` carries
  five tuples; no shared mutable state (identities travel with the argv, not in the singleton resolver), so 100x
  concurrent launches on one host are independent; a half-installed tree refuses in O(5 stats). A replaced file
  refuses by name; a vanished one too (`FileNotFoundError` -> ACP_BRIDGE_REPLACED "vanished").
- Hostile: padded/uppercase/non-hex digests, padded mode and version, prerelease-suffixed version, decoy shim,
  hostile package.json (oversized, non-object, non-string fields), directory/unreadable/oversized entry, missing
  shebang, interpreter off PATH, replacement before/during/after the probe — each refuses by name; details never
  carry file bytes (sentinel test).
- Operability: refusals name the harness, the file, the observed version/package and the install line; observe
  with `--version` on the shim; roll back = revert the three commits (no schema, no ledger event, no state);
  migration = none. Unseating the pin: change `version_range`, `package_digest`, `ENTRY_FILES` together after
  re-deriving from the new tarball.
- Reversal: revert b3d21fdb -> `tests/acp/test_claude_agent_adapter.py` fails to import (no resolver, no
  `PinnedArgv`), the rows test fails (no row), `known_harnesses()` tuple fails; revert only the M-2 hunk -> the padded
  version test fails (RAN, above).

## 8. Edge cases and abuse scenarios
npm layouts the resolver does not accept, deliberately fail-closed: Windows `.cmd` shims (`.cmd` resolves to a
non-JS file whose "package root" walk may still succeed — then the digest check fails); pnpm/yarn layouts with
symlinked store dirs (`resolve()` lands in the store, whose parent holds the package.json — passes only if the
bytes match, which is the point); a `bin` shim whose target is outside the package (refused: no package.json or
name mismatch); a `package.json` of exactly 65,536 B accepted, 65,537 refused. TOCTOU: identity is
(dev, ino, size, mtime_ns, ctime_ns, mode) — a same-size rewrite that restores mtime still changes ctime; a
rename-over replacement changes ino. Residual: the ACP adapter's `client.start` is outside my ownership, so for that
door the last re-check is the end of `prepare` (microseconds before the spawn); the thread path re-checks in `execute`.

## 9. Commands run
See §External facts (GETs, sha256/sha1/sha512, tar listing/extraction, the two `--version` invocations, the authorised
npm install) and §6 (tests, ruff, mypy, conventions, status). Git: three commits with explicit paths, branch verified
before each (`git branch --show-current` -> fix/311-claude-code-acp-bridge-pin); no other git write commands.

## 10. Deviations, deferred dependencies
- Deferred: `tests/agents/test_dispatch.py:302-303` (`assert decision.manifest_id == "claude-code"`) fails because the
  new row sorts first. NEED posted 2026-12-29T09:50:49Z; not edited (outside the extended write-set). Either edit the
  assertion (and accept that the pinned bridge becomes the first external candidate) or give `_CLAUDE_AGENT_ACP`
  capabilities that do not collide with `refactor`/`test-fix` — an operator/orchestrator decision, not mine.
- Deviation from the letter of the brief: no host probe inside the resolver (design record item 3) — the sandboxed
  probe in `prepare` is the probe; it runs on the same resolved path on every launch and cannot be switched off.
- Constraint met rather than deviated: no new `HarnessBinding` field because `docs/interfaces/opencode-support.md`
  (not mine) pins `harness.py:741,748`; the docs lock passes.

## 11. Out-of-scope findings (FINDING; not acted on)
1. Dispatch picks external candidates by sorted id, so adding any alphabetically-early external row silently changes
   routing (`src/paa/agents/dispatch.py` registry-order walk; `tests/agents/test_dispatch.py:302`).
2. `HarnessBinding.verify_installed_version` forwards the row's allowlisted credentials to the `--version` probe for
   every non-bridge row and still carries `actual=output[:160]` (harness.py ~:661) — #290's file, mentioned for them.
3. `paa/acp/opencode.py` and 5 other src sites use `# noqa: S603`; a host probe in a new resolver cannot follow
   that convention under the no-noqa rule — which is why this resolver has no host subprocess.
4. `CLAUDE_AGENT_LOGS` and `CLAUDE_AGENT_ACP_PROTOCOL` are env inputs of the bridge; neither is allowlisted, which is
   correct, but the row comment could name them.

## 12. Known limitations, rollback
- What the pin does NOT cover: everything under node_modules/ (version-pinned by package.json, integrity is npm's);
  the Claude Code CLI the SDK spawns (platform package or `CLAUDE_CODE_EXECUTABLE`); network egress; managed settings;
  workspace settings files; the client-selectable auto/bypass modes; the `node` interpreter; the npm shim. All are in
  `known_bypass_paths`. The tarball sha256 itself is never re-derived at launch — it is provenance.
- Never observed: a real `npm i -g` (shim symlink, exec bit on `dist/index.js`), so a real host may refuse with
  "exited unsuccessfully" (exit 126/127) if npm did not set the exec bit or `node` is not under /usr/local/bin|/usr/bin;
  the shebang check names the PATH case before any child runs.
- The thread-engine door (`paa thread run --harness claude-agent-acp`) would spawn a stdio ACP server that no client
  drives; the row is meant for the ACP adapter door (manifest harness_kind acp). Not guarded (out of scope).
- Rollback: revert the three commits; no state, schema or ledger change.

## 13. Least-confident areas for the reviewer
The assumed npm layout (bin symlink -> dist/index.js; package.json one directory above the entry); the tuple-subclass
`PinnedArgv` as the carrier (chosen so the frozen `HarnessBinding` and the typed `argv_factory` contract stay as they
are); `approval_mode="interactive"` recorded from code + README, never from a live session.

## 14. Commits
b3d21fdb feat(acp): bind the pinned Claude Agent ACP bridge and enforce the pin at launch
2fd71af0 test(acp): prove the bridge pin refuses by name and regenerate the status block
99f37210 docs(adr): record the enforced bridge pin in ADR-0060 and the changelog

## Scratch files (all under /tmp/impl-311/, 10,667 files, ~820 MB; nothing in the repo)
- tarball/claude-agent-acp-0.120.1.tgz (1,027,691 B, sha256 5d583e2c…591fd) · meta/claude-agent-acp-0.120.1.registry.json
  (3,555 B) · meta/claude-code-acp-0.16.2.registry.json (3,414 B)
- extracted/package/** (552 tarball files) + extracted/package/node_modules/** (110 packages, `--ignore-scripts`) +
  extracted/package/package-lock.json (written by npm)
- npm-cache/** (424 MB, the isolated npm cache) · npm-install.stdout/stderr · version-probe.{stdout,stderr,exit}
  (first, failed) · version-probe-2.{stdout,stderr,exit} (observed) · scratch-home/ scratch-cwd/ (empty) ·
  harness.py.keep (copy used for the fail-before check)
Executed from the download: exactly two `--version` invocations of dist/index.js (one per brief/ORCH decision), nothing else.

## Routing decision (ORCH DECISION 2026-12-29T10:04:23Z — supersedes the manifest-row part of §1, §4, §5, §6 and the §10 deferred dependency)

"DEFAULT ROUTING MUST NOT CHANGE." Dispatch walks manifest ids in sorted order (`src/paa/agents/dispatch.py`),
and `claude-agent-acp` sorts before `claude-code`, so a shipped manifest row made the pinned bridge the router's
default external pick for every `refactor`/`test-fix` task — where it would fail closed on any install without the
npm package (`ACP_BRIDGE_UNAVAILABLE`). Done, as instructed:
1. `_CLAUDE_AGENT_ACP` removed from `_SHIPPED_ROWS` and its definition deleted (nothing else referenced it).
   [RAN `git diff origin/main -- src/paa/agents/manifest.py` -> empty] The manifest module is byte-identical to main.
2. `tests/agents/test_dispatch.py` restored to main's exact content by editing both spots back (no git restore
   command used). [RAN `git diff origin/main -- tests/agents/test_dispatch.py` -> empty]
3. The reason is stated in three places: the `CLAUDE_AGENT_ACP` row comment (harness.py, after line 748 — the
   docs-locked lines 741/748 are untouched), the ADR-0060 implementation note, and the CHANGELOG Security bullet.
   Wording: the bridge is **not** a shipped subagent target because the pinned npm package is not present on most
   installs and the row would otherwise fail closed as the router's default pick; explicit selection (a manifest or
   thread that binds `claude-agent-acp` by name) is the intended use; making it a delegated default is a separate
   operator decision. The row description now says "opt-in".
4. What remains exactly as delivered: the pinned `HarnessBinding` row (verified 2026-12-29), the resolver
   `src/paa/acp/claude_agent.py`, and the launch-time pin seam in `HarnessRunner.prepare`/`execute`.
5. Tests: `test_the_manifest_row_mirrors_the_binding` replaced by
   `test_the_bridge_is_not_a_shipped_subagent_target` (binding registered + verified, absent from
   `shipped_registry().ids()`). [RAN `pytest tests/agents tests/thread tests/acp tests/conventions -q -p
   no:cacheprovider` -> exit 0, no F/E in the progress output; the per-directory counts were not captured —
   pyproject's `-q` suppresses the summary]; [RAN `ruff check src …` -> "All checks passed!"; `mypy src` -> "Success:
   no issues found in 338 source files"; `scripts/status.py --write` then `--check` -> "README.md block matches the
   generated block"].
6. Commits: d25c9d33 `fix(agents): keep the pinned bridge out of the shipped subagent registry` (manifest.py,
   harness.py comment, rows test, restored test_dispatch.py, README STATUS — same commit as the test change) and
   2f9408ed `docs(adr): state why the pinned bridge is an opt-in binding` (CHANGELOG, ADR-0060).

## Commit-message defect (reported, not fixable by me)
The `-m` paragraphs were double-quoted in bash, so the trailer paragraph landed as ONE line with literal `\n`
separators: `Task: W1-IMPL-311\nAgent: W1-IMPL-311\nWave: 1\nReport: reports/w1-impl/W1-IMPL-311.md` [RAN `git log
-1 --format=%B`]. `Refs #311`, `Signed-off-by: devansh1012007 <100227472+…>` and `Co-Authored-By: Z CLI <noreply@z.ai>`
are present as their own lines (signed-off and co-authored separated by a blank line, so `%(trailers)` shows only the
last paragraph). All five commits share this. `--amend`/`rebase`/`reset` are forbidden to me, so I did not rewrite
history; a reword of the five unpushed commits is the orchestrator's call. Later commits in this run should quote
trailer paragraphs with `$'…'` or one `-m` per trailer.

## Commits (final)
b3d21fdb feat(acp): bind the pinned Claude Agent ACP bridge and enforce the pin at launch
2fd71af0 test(acp): prove the bridge pin refuses by name and regenerate the status block
99f37210 docs(adr): record the enforced bridge pin in ADR-0060 and the changelog
d25c9d33 fix(agents): keep the pinned bridge out of the shipped subagent registry
2f9408ed docs(adr): state why the pinned bridge is an opt-in binding
