# Plan: Skill platform gap closure (remote MCP, skill secrets, harness import)

- **Status:** in progress on `feat/skill-platform-gaps` (recreated after a second
  sandbox recycle; content identical to the reviewed plan of the same date).
- **Date:** 2026-12-19.
- **Base:** `main` at 4bccf89 (PR #49 head, merged).
- **Author:** coding agent (coordinator), per the coding-with-subs workflow.
- **Reviewed by:** planner-reviewer pass on 2026-12-19 — objections D1–D11 recorded
  below with resolutions; no critical objection remained open.
- **Scope source:** the two 2026-12-19 completion specifications
  (master + interop) the operator supplied, §7.3 and §7.4 — the two
  "remaining integration seams" this branch closes. The other workstreams of
  those specs are sequenced elsewhere and explicitly operator-gated; this
  branch does not start them.

---

## 1. Problem statement

PAA's skill platform has three honest gaps that the 2026-12-19 master spec
names as remaining integration seams:

1. **Remote MCP is unreachable** (§7.3). The MCP adapter speaks JSON-RPC only
   over a spawned child's stdio. Hosted MCP servers — most of the MCP
   ecosystem — cannot attach. `docs/"plans and audits"/MCP_AND_PLUGINS.md` §3.13
   H4/Decision 7 already put a streamable-HTTP transport in scope.
2. **Skills cannot receive secrets** (§7.4). The claw_hub adapter refuses
   `env_allowlist` loudly because no delivery channel exists: production chat
   dispatch wires no secret broker at all, and the RFC's `system_call`
   `get_secret` proxy has no sandbox-side half. Credential broker v0 exists
   (master spec §3 "delivered") but nothing consumes it on the skill path.
3. **Harness assets do not import** (master spec §7.5, PR #50 live report).
   Claude Code / opencode skill directories and command `.md` files cannot
   enter PAA's own formats, so the plugin ecosystems stay one-way.

Non-goals: multi-user tenancy, outbound sends, new event types, a second
package/signature system, changing the five-gate installer, touching the
thread/ACP/harness paths (owned by `feat/interop-manifest-dispatch-harness-conformance`),
or starting any workstream of the interop spec (operator-gated sequencing).

## 2. Chosen approach (and rejected alternatives)

One branch, five atomic phases, each independently testable and committed
green locally. A0 anchors the shared contract first because both A1 and the
chat wiring depend on `SkillInvocation.server_url`.

- **A0** `contracts.py`: add `server_url` + https/loopback validator. Old rows
  parse unchanged (`None` → stdio). A1/B2 depend on it.
- **A1** MCP client/adapter streamable-HTTP mode (ADR-0063): one POST per
  conversation message, JSON or SSE reply, session-id echo, bearer resolved
  host-side from the broker, HTTP mode never spawns, sandbox/permission
  surface unchanged. Stdio byte-identical.
- **A2** claw_hub secrets channel (ADR-0064): accept `env_allowlist`,
  auto-add `PERM_SECRET_READ`, 0600 `secrets.json` in the per-call workspace,
  `--paa-secrets` argv, redaction of plaintexts from stdout/output before the
  result is built.
- **A3** Pure-library harness importer (`paa.skills.importer`): scan →
  normalize names → atomic copy / frontmatter-strip copy → report. The
  five-gate installer stays the security boundary.
- **A4** ADR-0063 + ADR-0064 + multi-user runbook (the master spec §9.2 asks
  the docs to stop overclaiming; the runbook records the per-PAA_HOME pattern).
- **B2** Wiring: production `SecretBroker` into chat dispatch, MCP `--url`
  attach through `install_mcp_server`, `allow_secrets` activation opt-in,
  slash-command seam in `ChatService.send`, CLI `import-harness` verb +
  `--allow-secrets`.
- **B4** Docs sweep: security-model §7/§12 honest rewrite, module docs, CLI
  docs, stale audit rows (F-23-01), README. Citation gate green.

Rejected: putting the URL in the registry row without the validator (the row
is chat-writable, so the validator *is* the boundary); a per-adapter secrets
mailbox API (the workspace file is one-shot, wiped in the existing `finally`);
delivering secrets via child env (`/proc/<pid>/environ` leaks to every
grandchild); importing harness assets through the marketplace adapter (those
are different trust paths — the importer only stages into the personal drop
zone); a full `system_call` proxy (RFC §786 remains the long-term channel,
ADR-0064 records the deviation).

## 3. Reviewer objections D1–D11 (planner-reviewer pass, resolved)

- **D1 SSRF**: `server_url` validator (https / loopback-only http, no
  userinfo/fragment) + `NET_EGRESS` still required in permissions. Resolved
  in A0; pinned by `test_mcp_http.py`.
- **D2 bearer storage**: the token is configured as a secret *name*; resolved
  host-side at invoke through the broker, never in the registry row. A1.
- **D3 sandbox honesty**: HTTP mode never opens a sandbox session (there is no
  local process), but the bound-sandbox requirement and refusal surface stay
  uniform. A1 + ADR-0063 says remote execution is outside containment by
  nature, gated by `NET_EGRESS`.
- **D4 session-id trust**: captured at initialize, echoed on every POST;
  server-initiated requests (the GET stream) are refused — the plugins plan's
  recorded §7B decision.
- **D5 redaction bypass via JSON escapes**: redaction runs on the parsed
  output tree (post-`json.loads`, escapes gone) plus plain replace on stdout.
  A2.
- **D6 secrets file race**: file created with `os.open(O_CREAT|O_WRONLY|O_TRUNC,
  0o600)` so the restrictive mode applies at inode creation — no chmod window.
  A2.
- **D7 TOCTOU on imported skills**: the importer only stages into the
  personal drop zone; the five-gate installer still scans/validates before
  anything runs. A3.
- **D8 overwrite safety**: atomic copy (temp sibling + `os.replace`); refuse
  overwrite when content differs; byte-identical re-import is a no-op skip.
  A3.
- **D9 `$0` is 0-based in Claude Code, 1-based in PAA**: frontmatter stripped,
  body preserved, warning recorded on `$0`. A3.
- **D10 broker wiring breadth**: the lazy production broker covers chat
  dispatch (the surface models use); ACP doors and TUI dispatch pass through
  the same `dispatch_skill`/USA path. A2/B2.
- **D11 opt-in at activation**: a skill declaring `env_allowlist` requires an
  explicit `allow_secrets=True` (CLI `--allow-secrets`) to install/activate —
  the `allow_unverified` precedent. B2.

## 4. Phases, ownership and done criteria

| Phase | Owner | Files owned | Done when |
|---|---|---|---|
| A0 | coordinator | `contracts.py`, `test_mcp_http.py` (contract tests) | validator tests green, old rows parse, committed |
| A1 | coder | `adapters/mcp.py`, `test_mcp_http.py` (wire tests) | new tests + 36 stdio tests green, ruff/mypy clean, committed |
| A2 | coder | `adapters/claw_hub.py`, `test_claw_hub.py`, `test_claw_secrets.py` | delivery/redaction/refusal tests green, committed |
| A3 | coder | `importer.py`, `test_importer.py` | 9 importer tests + mutation check green, committed |
| A4 | docs coder | ADR 0063/0064, `runbooks/multi-user.md`, `adr/README.md` | conventions gates green, committed |
| B2 | coder | `chat/extensions.py`, `chat/service.py`, `cli/skills.py` + tests | T1–T7 tests green, committed |
| B4 | docs coder | security-model, module docs, CLI docs, audit rows | citation/links/docssite gates green, committed |
| C | coordinator | full tree | full gates ≥ baseline (8242/258/1), live AI run, senior review, bundle |

## 5. Test commands

- Focused: `.venv/bin/python -m pytest tests/skills/ tests/chat/ tests/cli/ -q -p no:cacheprovider`
- Conventions: `.venv/bin/python -m pytest tests/conventions/ tests/docssite/ -q`
- Full: `.venv/bin/python -m pytest -q -p no:cacheprovider` (baseline: 8242 passed / 258 skipped / 1 xfailed on main @ 4bccf89)
- Quality: `.venv/bin/python -m ruff check src tests && .venv/bin/python -m mypy src`
- Live AI: the z-ai OpenAI-compatible bridge end-to-end turn (chat → skill →
  secrets → ledger). `OPENROUTER_API_KEY` is not set in this sandbox (verified
  by env + filesystem sweep); the live test therefore runs the real model path
  through the sandbox's own provider: a local OpenAI-compatible shim backed
  by the `z-ai` CLI serves `POST /v1/chat/completions` on 127.0.0.1, and PAA's
  `openai_compatible_provider` points at it. This exercises the real HTTP
  provider stack, the real chat service turn, real skill dispatch with a real
  token delivered through the secrets channel, and the real ledger —
  everything except the remote vendor network hop, which stays honestly
  labelled in the report.

## 6. Risks and rollback

Each phase is one commit, green before the next starts; `git revert` of a phase
is the rollback. The feature branch never touches main. After each commit the
coordinator writes a `git bundle` + `format-patch` backup outside the repo
tree (`/home/z/my-project/paaos-backup/`) so a sandbox recycle cannot eat work
(sandbox was recycled twice this session; the second one cost the tree).

## 7. Spec mapping (added after the recycle)

- Master spec §7.3 "Remote MCP transports" → A0/A1/B2/MCP CLI (this branch).
- Master spec §7.4 "Broker-backed credentials for installed skills" → A2/B2
  (this branch).
- Master spec §7.5 "Additional harness ecosystems" → A3 importer (first
  measured step: import, not adapter claims).
- Master spec §8.4 / interop spec §14 "docs match runtime" → A4/B4.
- Interop workstreams 1–6, G1 product proof, lifecycle/pilot items → NOT this
  branch; sequenced per the specs' own dependency order and operator gates
  (§11/§12). The coordinator's final report lists them as the next backlog.
