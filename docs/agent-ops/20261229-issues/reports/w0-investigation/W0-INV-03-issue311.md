# W0-INV-03 — Investigation: issue #311 (Claude Code ACP bridge pinning)

<!-- ORCH-DIGEST:START -->
agent: W0-INV-03 | role: INV | task: W0-INV-03 | issue: #311
status: DONE
code_commits: none | files_changed: 1 (/home/z/projects/PAA/download/ops-20261229-issues/reports/w0-investigation/W0-INV-03-issue311.md)
tests: added 0, changed 0; scoped run: pytest tests/thread/test_harness_rows.py tests/thread/test_harness.py -q -p no:cacheprovider -> 84 passed, 3 skipped (baseline only, nothing changed)
findings: BLOCKER 0 | MAJOR 2 | MINOR 3 | NIT 2   (investigator)
verdict: N/A (INV)
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: 6
least_confident_about: the launch-time digest check design (a tarball sha256 cannot be re-derived from an installed tree; the implementer must choose an enforceable artifact definition)
confidence: high on repo facts and registry digests (every claim read or run); med on the bridge recommendation (package internals were read, never executed)
<!-- ORCH-DIGEST:END -->

Repo under investigation: `/home/z/projects/PAA/Personal_AI_Automations_OS`, branch `main` @
`8eeaf8978aba16b82bf1e946db237e22d61aaf46` [RAN `git rev-parse HEAD`; `git branch --show-current` -> main;
`git status --short` -> empty]. Read-only throughout: no git write commands, no `gh`, no installs, no
downloaded code executed. Network: exactly four GETs (2 packuments, 2 tarballs).

## 1. Question and scope

Which parts of #311 are fixed on `main`, what is missing (is a pinned bridge *bound*, or only the
*enforcement*?), and the real pin facts for `@zed-industries/claude-code-acp`. The brief assumed that
package is the candidate ("latest 0.16.2"); I verified that against the registry and it changes the
recommendation (section 10). No missing inputs. Not done, by budget: adversarial validator inputs were
reasoned from the regex, not executed (section 3.4); `ruff`/`mypy` not run (nothing changed);
`tests/acp/test_opencode_probe.py` and `tests/thread/test_harness.py` beyond lines 55-80 not read.

## 2. Summary

- `main` carries ONLY the enforcement: the `third_party_acp_bridge` schema, a construction-time validator
  and 24 tests (commits `8a337df9`, `0329902e`, both ancestors of HEAD). **No bridge is bound** — no
  registry row sets `third_party_acp_bridge=True`; `@zed-industries/claude-code-acp` appears only in a
  docstring. No remote branch exists for #311.
- `package_digest` is validated for *shape* and then **never consumed**: nothing at launch computes a hash
  of any artifact. The launch gate (`ensure_facts_verified`) checks the `verified` boolean only; the only
  artifact-level launch check is the `--version` probe against `version_range`.
- `approval_mode` is a recorded label; nothing reads it at runtime.
- The brief's candidate `@zed-industries/claude-code-acp` is **deprecated in all 73 versions** (renamed to
  `@agentclientprotocol/claude-agent-acp`, last publish 2026-02-17). It has **no `--version` flag**, so
  PAA's default launch probe would time out on it. The successor 0.120.1 is live, supports `--version`,
  and I recorded its verified digests too.
- Both tarballs I downloaded are byte-identical to the registry attestation (sha1 = `dist.shasum`,
  base64 sha512 = `dist.integrity`), so the sha256 values below are the real pins.
- Decision needed before implementation: which bridge, and *which artifact* `package_digest` names.

## 3. Acceptance criteria of the issue (verbatim), status

### 3.1 "pick one bridge" — MISSING

- [VERIFIED src/paa/thread/harness.py:868-875] `_REGISTRY` holds exactly `fake-alpha`, `fake-beta`,
  `fake-recorded`, `claude-code`, `codex`, `opencode`.
- [RAN `grep -rn third_party_acp_bridge` over *.py/*.md/*.toml ->] only `harness.py:427` (field),
  `harness.py:505` (validator) and `tests/thread/test_harness_rows.py` (synthetic rows). No row sets it.
- [RAN `grep -rn claude-code-acp` ->] only `harness.py:437` (docstring example) and the synthetic test
  package name `example-scope/synthetic-claude-code-acp`.
- [RAN `git branch -r | grep -i "acp|opencode|codex|claude|303|311|bridge"` ->] 15 branches, none for
  311. [RAN `git log --all --grep=311` ->] the two commits above plus SHA false-positives.

### 3.2 "pin the exact version and its digest in the binding (the same ADR-0060 verified-facts check the registry already runs)" — PARTIAL (schema + version enforced; digest declared only)

Validator, read in full:
- Version: `_EXACT_VERSION_PIN_RE = r"==\s*(\d+)\.(\d+)\.(\d+)\Z"` [VERIFIED harness.py:104], applied with
  `.fullmatch(self.version_range.strip())` [harness.py:517]; the general comparator grammar runs first on
  each comma token [harness.py:456-465]. Floating/empty ranges are refused [harness.py:518-523].
- Digest: `_PACKAGE_DIGEST_RE = r"(sha256:[0-9a-f]{64}|sha512:[0-9a-f]{128})\Z"` [harness.py:107], applied with
  `.fullmatch` whenever `package_digest is not None` — on ANY row, bridge or not [harness.py:486-494];
  `None` on a bridge row is refused [harness.py:524-530].
- **Which artifact?** The code never says: "digest of the third-party ACP bridge artifact"
  [harness.py:439-441], "pinned third-party bridge artifact" [harness.py:106]. It is a lowercase-hex
  string of a SHA-256 (64) or SHA-512 (128); nothing ties it to the tarball, a binary or a file.
- **Never enforced.** [RAN `grep -rn package_digest src/paa/thread tests/thread` ->] only the validator
  lines. The launch path is `HarnessRunner.prepare` [VERIFIED src/paa/thread/harness_runner.py:77-98]:
  `get_binding(require_verified=True)` -> `ensure_facts_verified` which returns iff `self.verified`
  [harness.py:643-660, check at :652] -> `ensure_backend_can_run` -> `command_for` ->
  `verify_installed_version(binary=argv[0])` [harness.py:563-641] which runs `argv[0]` + `version_args`
  (default `("--version",)`, harness.py:399) in a 10 s sandbox, parses the first `X.Y.Z`
  [src/paa/evals/harnesses.py:127,172-186] and applies `version_in_range` [harnesses.py:189-201].
  So the *version* pin is launch-enforced; the *digest* pin is not.
- The "ADR-0060 verified-facts check the registry already runs" is `HARNESS_FACTS_UNVERIFIED`
  [harness.py:654-660], reached via `get_binding(..., require_verified=True)` [harness.py:883-901]. It
  is a boolean gate on `verified`; it compares nothing to an installed artifact.
- The only digest-vs-artifact code in the tree lives on an unmerged branch
  `origin/fix/303-codex-acp-adapter:src/paa/acp/codex.py` (`_sha256_file` over the PATH binary,
  `hmac.compare_digest`) [VERIFIED via `git show`]. It hashes a Go-style binary, not an npm tarball.

### 3.3 "record the bridge's approval mode in the row" — PARTIAL (vocabulary + validation exist; no row records a real mode; semantics undefined)

- Allowed modes [harness.py:95-100]: `interactive`, `mediated`, `auto-accept`, `deny`. Bridge rows must
  carry one [harness.py:531-537]; membership enforced on any row [harness.py:495-504].
- Nothing reads `approval_mode` at runtime [RAN `grep -rn approval_mode src` ->] harness.py only. The
  field docstrings [harness.py:443-445] give no decision rule for choosing a mode.
- What `@zed-industries/claude-code-acp@0.16.2` actually does (read from the tarball, never executed;
  paths relative to `/tmp/inv-311/extracted-0.16.2/package/dist/`):
  - every session starts at `permissionMode = "default"` [acp-agent.js:768];
  - `canUseTool` asks the ACP *client* via `client.requestPermission(...)` for every tool [acp-agent.js:574-660]
    unless mode is `bypassPermissions`, or `acceptEdits` for edit/write tools [acp-agent.js:631-640];
  - modes advertised to the client: `default`, `acceptEdits`, `plan`, `dontAsk`, plus `bypassPermissions`
    only when `ALLOW_BYPASS = !IS_ROOT || !!process.env.IS_SANDBOX` [acp-agent.js:32-33, 880-909]; the
    client can switch with `setSessionMode` [acp-agent.js:488-500];
  - README (1565 bytes) mentions only "Tool calls (with permission requests)" and the launch line
    `ANTHROPIC_API_KEY=sk-... claude-code-acp`; it never uses the words approval or permissionMode.
  - So the honest record for a PAA-mediated run is `interactive` (the bridge asks its client; PAA is the
    client). `mediated` is defensible only once the ACP mediation is integration-proven (ADR-0060 §5,
    [docs/adr/0060-external-harness-boundary-honesty.md:13]). This is a judgement call, not a code fact.

### 3.4 "Do not accept a bridge that is not pinned" — DONE at construction; coverage gaps

Fail-closed at construction [harness.py:505-537]: package_name (incl. padding, commit `0329902e`),
exact version, digest presence, mode presence. Tests [tests/thread/test_harness_rows.py:396-571]:
- covered: package_name `None/""/"   "/leading/trailing/both` (:458-482); ranges
  `"", >=, <=, >, <, ">=1.0.0,<2.0.0"` (:484-501); digest `None, "", "sha256:short", "md5:"+32,
  "sha256:"+"A"*64 (uppercase hex), "sha512:"+64 (wrong length)` (:503-527); mode missing (:529-540),
  `"yolo"` (:542-553); non-bridge rows with bad digest/mode (:555-571); pinned-but-unverified refuses at
  the launch gate (:441-456).
- NOT covered [VERIFIED by reading the regex; NOT RAN]: digest with leading/trailing whitespace or
  newline (rejected — `fullmatch`, no whitespace in the pattern); uppercase *prefix* `SHA256:`/`SHA512:`
  (rejected — literal lowercase); `sha256:` with 128 hex or any non-hex char (rejected);
  whitespace-padded `approval_mode` (rejected by membership). No test pins these.
- Asymmetry (finding M-2): a whitespace-padded `version_range` (`" ==1.2.3 "`) is **accepted** for bridge
  rows because of `.strip()` at [harness.py:517] and :458, whereas padded `package_name` is refused.

## 4. Root cause for what is missing

The two commits on main implemented the *refusal* half of the issue and stopped. Nothing binds a bridge
because binding one requires facts the tree did not have (a real version + digest + a probe-compatible
binary), and the validator was written without defining the artifact the digest names — so no launch-time
check could be written against it. The 303 branch shows the maintainer's own pattern for "no verified
facts yet": an honestly unverified row (`verified=False`, `version_range=""`) whose resolver pins
`None` and refuses `CODEX_ACP_UNPINNED`.

## 5. Affected files and flows

- `src/paa/thread/harness.py` — rows, validator, `verify_installed_version`, `ensure_facts_verified`,
  `get_binding`, `_REGISTRY` (:868-875).
- `src/paa/thread/harness_runner.py:77-98` — the single launch seam; `verify_version` default `True` (:46).
- `src/paa/agents/acp_adapter.py:241-260, 373-393` — ACP adapter resolves the binding and calls
  `runner.prepare`; `evidence_tier_achieved` is T2 only when a ledger is wired and the turn answered (:344-348).
- `src/paa/agents/manifest.py:231-264` — `_check_binding`: binding must exist; tier above cap refused.
  Shipped external rows: `claude-code`, `codex`, `opencode` (:409-476); no ACP manifest row on main.
- `src/paa/acp/opencode.py:23-141` — sibling resolver: version probe + capability probe, returns argv.
- `docs/adr/0060-external-harness-boundary-honesty.md:13` — §5, the verified-facts rule.
- Callers of `get_binding(..., require_verified=True)`: [RAN grep] acp/opencode.py:58, agents/command_adapter.py:291,
  agents/acp_adapter.py:384, api/app.py:793, thread/harness_runner.py:79, agents/dispatch.py:902,
  thread/engine.py:787, 898, 1102.

## 6. Existing patterns to follow

- Verified ACP row + manifest row: `origin/feat/302-opencode-acp-manifest` [VERIFIED via `git diff main...origin/...`]:
  `OPENCODE_ACP = HarnessBinding(name="opencode-acp", argv_factory=_opencode_acp_argv, env_factory=_marker_env,
  host_path_argv=True, env_allowlist=OPENCODE.env_allowlist, version_range=OPENCODE.version_range,
  evidence_tier_cap="T1", known_bypass_paths=..., verified=True, verified_at=...)` and
  `_OPENCODE_ACP = SubagentManifest(harness_kind="acp", mediation_mode="mediated", evidence_tier="T1",
  binding_id="opencode-acp")` appended to `_SHIPPED_ROWS`. Row comment states the T1 cap honestly.
  Avoid copying its test shape: it adds `if name == "opencode-acp":` special-cases inside
  `test_harness_rows.py:160-171` (special-casing inputs for tests). Prefer a separate tuple.
- Unverified fail-closed placeholder + resolver that hashes the installed artifact:
  `origin/fix/303-codex-acp-adapter:src/paa/acp/codex.py` and its `_UNVERIFIED_ROWS` test pattern
  (`test_harness_rows.py` diff: a row that must *raise* `HARNESS_FACTS_UNVERIFIED`).
- Verified-facts record: vendor rows carry a dated comment and `verified_at` [harness.py:716-747].

## 7. Invariants to preserve

- Unverified rows refuse under `require_verified` with the named `HARNESS_FACTS_UNVERIFIED` (ADR-0060 §5).
- T2 only with an integration test; otherwise `evidence_tier_cap="T1"` [harness.py:28-30].
- `env_allowlist` names-only, outside `RESERVED_CHILD_ENV` [harness.py:471-485].
- No `# noqa`, no `cast`, no test weakening (AGENTS.md, STANDING-ORDERS §8).
- Registry is "grow-by-one-row" [harness.py:865-867]; the child env is built from scratch by the sandbox,
  so nothing reaches the bridge unless allowlisted.

## 8. Test landscape

Exist and pass (section 9). Missing: (a) any test of a *real* pinned row; (b) whitespace-padded digest /
uppercase prefix / non-hex digest / padded mode; (c) a launch-time digest check and its tests (mismatch,
unreadable artifact, absent package, wrong name); (d) a test that `version_args`/probe behaviour matches
the bridge (the deprecated 0.16.2 has no `--version` and would hang the probe until its 10 s timeout).

Exact scoped commands (run from the worktree, its own `.venv`):
```
.venv/bin/python -m pytest tests/thread/test_harness_rows.py tests/thread/test_harness.py -q -p no:cacheprovider
.venv/bin/python -m pytest tests/agents/test_dispatch.py -q -p no:cacheprovider      # if a manifest row is added
.venv/bin/python -m pytest tests/acp -q -p no:cacheprovider                         # if a resolver is added
.venv/bin/python -m pytest tests/conventions/test_remediation_progress.py -q -p no:cacheprovider  # README status block
```
Registry snapshot tests that MUST change when a harness row is added:
- `tests/thread/test_harness.py:60-67` exact `known_harnesses()` tuple (both sibling branches edited it).
- `tests/thread/test_harness_rows.py:48` `_REAL_ROWS` (set assertion :62) — or add `_ACP_ROWS`;
  `test_every_shipped_row_passes_the_gate` :302-304 requires `verified=True`; `TestTheBindingCarriesTheTaskBrief`
  :151-171 and `TestEnvFacts` :187/:276 iterate `_REAL_ROWS + _FAKE_ROWS`.
- If a manifest row is added: `tests/agents/test_dispatch.py:266-274` (ids set) and :287-289 (binding ids).
- README `<!-- STATUS:BEGIN -->` block [README.md:328-331] carries a generated test count
  ("11,509 tests collected", `scripts/status.py`); adding tests changes it. [UNKNOWN] which test fails if
  not regenerated — BOARD.md:220 records a CI `status (--check)` job that did fail on a stale block.

## 9. Baseline results

[RAN `cd <main clone> && .venv/bin/python -m pytest tests/thread/test_harness_rows.py tests/thread/test_harness.py -p no:cacheprovider`
-> `84 passed, 3 skipped in 1.01s`]; the 3 skips are the vendor-binary argv tests (`shutil.which` guards).
[RAN `... tests/thread/test_harness_rows.py::TestThirdPartyAcpBridgePinning -v` -> `24 passed in 0.77s`].
No pre-existing failures. No `ruff`/`mypy` run (nothing changed).

## 10. External facts (read-only GETs; every hash below computed on the downloaded bytes)

### 10.1 `@zed-industries/claude-code-acp` — DEPRECATED
- Packument GET `https://registry.npmjs.org/@zed-industries/claude-code-acp` -> 200, 238,832 bytes.
- `dist-tags.latest = 0.16.2`, published `2026-02-17T10:06:59.990Z`; 73 versions, **all 73 carry
  `deprecated`**: "This package has been renamed to @agentclientprotocol/claude-agent-acp. Please migrate
  to continue receiving updates." Packument `time.modified = 2026-11-17T11:31:41Z` [ASSUMED: the date the
  deprecation was applied]. The deprecation predates issue #311 (created 2026-12-26).
- 0.16.2 manifest: `bin = {"claude-code-acp": "dist/index.js"}`; `dependencies` (all exact):
  `diff 8.0.3`, `minimatch 10.2.1`, `@agentclientprotocol/sdk 0.14.1`,
  `@modelcontextprotocol/sdk 1.26.0`, `@anthropic-ai/claude-agent-sdk 0.2.44`; `type: module`;
  `gitHead e5b836820bcc1350699d53c488bd1a1a7223d86c`; published by GitHub Actions OIDC trusted publisher;
  `dist.fileCount 24`, `unpackedSize 173708`; provenance attestation
  `https://registry.npmjs.org/-/npm/v1/attestations/@zed-industries%2fclaude-code-acp@0.16.2` (SLSA v1).
- `dist.tarball = https://registry.npmjs.org/@zed-industries/claude-code-acp/-/claude-code-acp-0.16.2.tgz`
  (GET -> 200, 40,282 bytes); `dist.shasum = 150d98a70553e6e1fc4a52923b2549bdfff7a29f`;
  `dist.integrity = sha512-D8BJe6CCD49RtNFbZYPsfZOpQI8Z/EzhyYC9zAGMwN/HVunEtVY2sXqYl1iDSkkayzhqABfaDkDZfeqDM1T/aA==`.
- **sha256 of the tarball: `4713b3bba04650850929e4db1e680073d03bf55dcdf8bfcb3bb1cbd82bcfa99e`**
  **sha512 hex: `0fc0497ba0820f8f51b4d15b6583ec7d93a9408f19fc4ce1c980bdcc018cc0dfc756e9c4b55636b17a989758834a491acb386a0017da0e40d97dea833354ff68`**
  [RAN `sha1sum` == `dist.shasum`; `openssl dgst -sha512 -binary | openssl base64 -A` == `dist.integrity`]
  — the download is the attested artifact.
- Contents: 24 files (LICENSE, README.md, package.json, dist/*.js + *.d.ts(+.map)); no lockfile.
  `dist/index.js` (756 B, sha256 `d882c0b26c3fba5fa516177ea8264315ddc5a8fa62307b211fc7d98477211715`):
  shebang `#!/usr/bin/env node`; loads `/etc/claude-code/managed-settings.json` and injects its `env`
  map into `process.env` [utils.js:86-100, settings.js:167-176]; **no argv parsing and no `--version`
  anywhere** [RAN `grep -n "argv\|--version" dist/*.js` -> none]; immediately `runAcp()` and
  `process.stdin.resume()` — a `--version` probe starts the agent and waits on stdin.
- ACP client capabilities it reads [acp-agent.js:44, 52, 840-850]: `fs.readTextFile`, `fs.writeTextFile`,
  `terminal`, `_meta["terminal-auth"]`; `_meta.disableBuiltInTools`; `_meta.claudeCode.options` spreads
  client-supplied SDK options (hooks, mcpServers, systemPrompt) into the query [acp-agent.js:770-828].
  Env inputs: `ANTHROPIC_API_KEY` (README), `MAX_THINKING_TOKENS`, `CLAUDE_CODE_EXECUTABLE`
  (redirects the Claude Code binary the SDK spawns [acp-agent.js:793-795]), `IS_SANDBOX` (enables
  `bypassPermissions`). `settingSources: ["user","project","local"]` reads `<cwd>/.claude/settings.json`
  [acp-agent.js:777, settings.js:183-225] — a workspace-controlled settings surface.

### 10.2 `@agentclientprotocol/claude-agent-acp` — the live successor
- Packument GET -> 200, 1,991,326 bytes. `latest = 0.120.1` (published `2026-12-26T11:13:59.725Z`),
  `preview = 0.120.2-preview.9`; 557 versions, 0 deprecated; created 2026-03-26; very high release churn.
- 0.120.1: `bin = {"claude-agent-acp": "dist/index.js"}`; `dependencies`: `@agentclientprotocol/sdk 2.16.0`,
  `@anthropic-ai/claude-agent-sdk 0.3.355`, `diff 9.0.0`, `zod 4.6.7`; `engines.node >=22`;
  `minimumClaudeCodeVersion 2.1.327`; `gitHead 0c7c1c053dfd69ebf7d984efb4c068d5a5090eb8`; 552 files.
- `dist.tarball = https://registry.npmjs.org/@agentclientprotocol/claude-agent-acp/-/claude-agent-acp-0.120.1.tgz`
  (GET -> 200, 1,027,691 bytes); `dist.shasum = c20399688509c9f20d73544852f5989d202893b7`;
  `dist.integrity = sha512-nGiRJyubVQaToGCUtegc8QZHwOr/Nobkkq1VEa9PqYwYQehn9IyrxY5VWtyIBOrXTjvDl2mwFoNlAW27Lf9ALA==`.
- **sha256 of the tarball: `5d583e2cb1828d1a3dc4d7790634fa5a32848d3935efb8fcd61c0624eda591fd`**
  **sha512 hex: `9c6891272b9b550693a06094b5e81cf10647c0eaff3686e492ad5511af4fa98c1841e867f48cabc58e555adc8804ead74e3bc39769b0168365016dbb2dff402c`**
  [RAN same cross-checks -> both match]. No lockfile inside.
- `dist/index.js:42-45`: `--version`/`-v` prints `packageJson.version` (`0.120.1`) and exits 0 —
  compatible with PAA's default probe; `--cli` forwards to the wrapped native CLI [:11-40].
- It spawns a separate Claude Code binary [dist/claude-cli.js `claudeCliPath`]: `CLAUDE_CODE_EXECUTABLE`
  env first, then a bundled CLI, then the SDK's platform package. README mentions managed settings,
  `CLAUDE_CODE_EXECUTABLE`, `--include=optional`, and a permission extension.
- Permission semantics were NOT read for 0.120.1 (budget); its README still says "Tool calls (with
  permission requests)" [README.md:11, 28]. [UNKNOWN] exact mode set — must be read before recording a mode.

### 10.3 Which digest the code needs and how to produce it

- The regex wants `sha256:<64 lowercase hex>` or `sha512:<128 lowercase hex>`. npm's `dist.integrity`
  (`sha512-<base64>`) and `dist.shasum` (sha1) are both **refused shapes** — neither can be pasted.
- Reproducible commands (verified above on both tarballs):
  ```
  curl -fsSL <dist.tarball> -o x.tgz && sha256sum x.tgz            # -> the `sha256:` pin value
  sha512sum x.tgz                                                  # -> the `sha512:` pin value
  sha1sum x.tgz                                                    # must equal dist.shasum
  openssl dgst -sha512 -binary x.tgz | openssl base64 -A           # must equal dist.integrity
  ```
- A published version's tarball bytes are stable on the npm registry [ASSUMED: npm policy forbids
  republishing a version; not verified from a spec].

## 11. Risks (ranked), decision, unknowns, out-of-scope, scratch

### Risks
1. **MAJOR — choosing the issue's named package binds a dead bridge.** All versions deprecated, frozen
   since 2026-02-17, and no `--version`, so `verify_installed_version` would refuse it by timeout
   (`harness.py:605-608`) unless the row bypasses the probe (`verify_version=False`) — which would also
   drop the only artifact-level check. The issue text is a hypothesis here (STANDING-ORDERS §5).
2. **MAJOR — the digest is a declaration with no enforcement.** Closing #311 fully needs a launch-time
   check, and a tarball sha256 **cannot be re-derived from an installed tree** (npm stores an unpacked
   directory; mtimes and gzip framing are gone). Options, in my order of preference:
   a. define `package_digest` as the tarball sha256 (provenance pin: what was reviewed) AND add a
      resolver (`src/paa/acp/<bridge>.py`, the opencode.py shape) that checks the installed
      `package.json` `name`/`version` against `package_name`/`version_range`, and hashes the installed
      entry file(s) listed in a small repo-owned manifest derived from the tarball
      (e.g. `dist/index.js`, `dist/acp-agent.js`) with `hmac.compare_digest`; state in
      `known_bypass_paths` that `node_modules/` and the spawned Claude CLI are outside the pin;
   b. install from the pinned tarball under PAA control and hash the tarball before unpacking (full
      enforcement; needs network/install at deploy, which PAA's "no install" posture may forbid);
   c. digest-as-declaration only — leaves the issue's "pin ... its digest" as paperwork. Not recommended.
3. **Supply chain the tarball sha256 does not cover** (brief §C): exact `dependencies` in `package.json`
   are version pins, but their *integrity* is npm's, not PAA's; `claude-agent-sdk` brings its own
   transitive deps and a platform package holding the Claude Code binary; `CLAUDE_CODE_EXECUTABLE` can
   redirect it (must never enter `env_allowlist`); `/etc/claude-code/managed-settings.json` and
   `<cwd>/.claude/settings.json` inject env/settings. Consequence for the row: `evidence_tier_cap="T1"`
   (no ACP integration test exists; ADR-0060 §5), `verified=True` only after an installed-version probe
   (the facts above come from tarball bytes, not an installed run), and every uncovered surface named in
   `known_bypass_paths`. `approval_mode="interactive"` for 0.16.2 (section 3.3).
4. **MINOR** — 0.120.1 is three days old with ~daily releases; a pin will age fast. Pin, do not float.
5. **MINOR** — `parse_reported_version` takes the first `X.Y.Z` anywhere; a Node warning on stdout before
   the version line would be misread. Keep the probe env minimal as opencode.py does.

### Decisions required from the orchestrator before the PR
- D1: bridge = `@agentclientprotocol/claude-agent-acp@0.120.1` (recommended) vs the deprecated
  `@zed-industries/claude-code-acp@0.16.2` (only if the issue must be closed literally; then
  `version_args` must be handled and the row honestly notes it is frozen).
- D2: artifact definition for `package_digest` (option a/b/c above).

### Recommended change list (for the implementing agent, after D1/D2)
1. `src/paa/thread/harness.py`: add one row, e.g. `CLAUDE_AGENT_ACP = HarnessBinding(name="claude-agent-acp",
   argv_factory=_claude_agent_acp_argv (resolver), env_factory=_marker_env, host_path_argv=True,
   env_allowlist=("ANTHROPIC_API_KEY",), version_range="==0.120.1", evidence_tier_cap="T1",
   known_bypass_paths=(...section 11.3 surfaces...), verified=True, verified_at="<probe date>",
   third_party_acp_bridge=True, package_name="@agentclientprotocol/claude-agent-acp",
   package_digest="sha256:5d583e2c…", approval_mode="<read from 0.120.1 first>")`; register in `_REGISTRY`;
   dated verification comment. Fix M-2 (refuse padded `version_range` for bridge rows) only if in scope.
2. `src/paa/acp/claude_agent.py`: resolver in the opencode.py shape (scratch HOME, minimal env, bounded
   timeout, no raw output in error details — #290) implementing D2.
3. `src/paa/agents/manifest.py`: `_CLAUDE_AGENT_ACP` manifest row (`harness_kind="acp"`,
   `mediation_mode="mediated"`, `evidence_tier="T1"`, bypass paths mirrored) in `_SHIPPED_ROWS`.
4. Tests: snapshot updates listed in section 8; `tests/acp/test_claude_agent_adapter.py` (right pin
   passes; wrong version, wrong digest, unreadable, absent, wrong package name each refuse by name);
   `test_harness_rows.py`: a real-row test (name/version/digest shape/mode/cap) plus the uncovered
   hostile inputs (padded digest, uppercase prefix, non-hex, padded mode, padded version).
5. Regenerate the README status block; ADR-0060 row comment / docs reference to the new row.

### Unknowns
- 0.120.1's permission mode set and `--version` output on a real Node 22+ host (read, not run).
- Whether the sandbox backend can execute a host `node` + npm global shim (`host_path_argv=True` rows
  refuse on real containment backends, harness.py:662-686) — same constraint as the vendor rows.
- Whether npm tarballs are guaranteed immutable (assumed policy).

### Out-of-scope findings (FINDING, not acted on)
1. 87 `# noqa` directives exist in `src/paa` [RAN `grep -rn "# noqa" src/paa | wc -l`], incl. two
   `# noqa: S603` at `src/paa/acp/opencode.py:74,120`, against AGENTS.md's "no noqa was added" framing.
2. `approval_mode` refusal lacks the `ACP_BRIDGE_UNPINNED:` prefix the other bridge refusals carry
   [harness.py:499-503].
3. `docs/agent-ops/CODE_MAP.md:50` cites `harness.py` lines that have drifted (`_REGISTRY` "689-696",
   actually 868-875; `HARNESS_FACTS_UNVERIFIED` "487-504", actually 654-660).
4. The issue text names a deprecated package as the example bridge.
5. `feat/302` branch test special-cases `opencode-acp` inside shared fixtures (test smell, not on main).
6. `CHANGELOG.md` and `docs/agent-ops/BOARD.md` carry no trace of #311.

### Scratch files (all under /tmp/inv-311/, nothing written to the repo)
- `pkgmeta/claude-code-acp.registry.json` (238,832 B, sha256 04b8f7c9623f95aa02782de729713a9a692035c673b8b3c7ea8f89898067d6f9)
- `pkgmeta/claude-agent-acp.registry.json` (1,991,326 B, sha256 5c14045dc26ec548e94c84bb92d260a51d2734359bc91cfb273343ccbe055651)
- `tarball/claude-code-acp-0.16.2.tgz` (40,282 B)
- `tarball/claude-agent-acp-0.120.1.tgz` (1,027,691 B)
- `extracted-0.16.2/package/**` (24 files)
- `extracted-agent-0.120.1/package/**` (552 files)
All parsed with `python -I` from cwd `/tmp`; none executed.
