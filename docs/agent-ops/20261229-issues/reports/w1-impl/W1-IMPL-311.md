# W1-IMPL-311 — Implementation: issue #311 (Claude Code ACP bridge, enforced pin)

<!-- ORCH-DIGEST:START -->
agent: W1-IMPL-311 | role: IMPL | task: W1-IMPL-311 | issue: #311
status: IN-PROGRESS
code_commits: none yet | files_changed: 0
tests: added 0, changed 0; scoped run: NOT-RUN yet
findings: BLOCKER 0 | MAJOR 0 | MINOR 0 | NIT 0   (implementer; not a review)
verdict: N/A (IMPL)
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: 0
least_confident_about: (to fill at the end)
confidence: (to fill at the end)
<!-- ORCH-DIGEST:END -->

Worktree: `/home/z/projects/PAA/wt/fix-311-claude-acp-bridge`, branch `fix/311-claude-code-acp-bridge-pin`,
base `69f76506` (main). [RAN `git branch --show-current` -> fix/311-claude-code-acp-bridge-pin;
`git log --oneline -1` -> 69f76506 Merge pull request #577; `git status --short` -> empty]

Reading done in the required order: task brief, W1-COMMON, STANDING-ORDERS, AGENTS.md (573 lines, full),
W0-INV-03 §3, §6-9, §10, §11, W0-INV-08 §3, §4, §8, ADR-0060, `src/paa/acp/opencode.py`.

(sections 1-14 follow as work proceeds; this file is appended to, not rewritten)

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
