# Brief — W1-IMPR-304-A (improver) · wave 1 · issue #304 · the BLOCKER: real wire shape
Read W1-COMMON.md and templates/STANDING-ORDERS.md first. Worktree/branch: /home/z/projects/PAA/wt/fix-304-acp-residual ·
fix/304-acp-write-terminal-residual @ 387f3c87 (no other writer touches it while you work). Operator D4 binding (no live opencode run).
Mission: make PAA's ACP mediation recognise a REAL tool call. Today the client keys its policy on `toolCall.name`
(src/paa/acp/client.py ~:748-766); the real protocol never sends `name` — ACP SDK 0.21.0 `ToolCallUpdate` carries `toolCallId`,
`title`, `kind` (read|edit|execute|other), `status`, `content`, `locations`, `rawInput`, `rawOutput`; opencode v1.19.6
(`acp/tool.ts:124-138 pendingToolCall`) emits `kind`/`title`/`status`/`locations`/`rawInput`. Result (reproduced read-only by the test
reviewer): a real frame is journalled `unnamed` and REFUSED under ASK, under `--allow edit*` and under BYPASS; the PR's tests pass only because their
fixture invents a `name` key. Failure = closing #304 on a mediation that cannot see a real write.
Required reading: reports/w1-review/W1-TREV-304.md (R-304-T001 BLOCKER; the P1 list with 14 sketches; the live-test pins) and
reports/w1-review/W1-REV-304.md (R-304-002 XDG-config bypass, R-304-003 live budget); the client's policy/dispatch code in context; the
issue text (#304); AGENTS.md. Verify the schema yourself before coding — read-only GET of the ACP schema (the `@agentclientprotocol/sdk`
schema JSON on unpkg/jsdelivr or the spec site) into /tmp/impr-304-a/ (list every fetch in the report); never trust memory.
## Scope (this agent owns ONLY these; a second improver handles the option-selector bug R-304-001 afterwards — do not touch `_select_permission_option`)
1. Tool-call identity: derive the policy key from the REAL shape — `kind` as the category (edit → write-class, execute → shell-class, read → read-only,
   other → unknown/fail-closed), `rawInput.filepath`/`locations` for the path, `title` only for display — following how the existing policy globs
   (`DEFAULT_MUTATING_TOOLS`/allow lists) are keyed, so `--allow edit*` and a real `edit` frame MEET. Never guess a tool name from `title` prose.
   Unnamed/unknown kinds stay fail-closed BY NAME (a journal row that says why), but a well-formed `edit`/`execute` frame must be mediated normally,
   including under BYPASS (bypass means no policy check — not "refuse because unrecognised"). Decide with evidence and document.
2. Replace the fictional fixtures in tests/acp/test_client_mediation.py (and the fake agent's emission in tests/acp/fake_agent.py — WRITE-SET EXTENDED
   for this file ONLY for the `name`→real-shape change) with frames that match the schema (kind/title/status/rawInput/locations), plus the real opencode
   v1.19.6 ask shape (option ids once/always/reject). Add the TREV's P1 cases for the real frame: under allow, ASK, BYPASS through `_dispatch`.
3. Live test (tests/acp/test_opencode_permission_ask_live.py): selection must not depend on the invented `payload["tool"]`/name — select by the
   real shape; make it label-independent enough to tell "refused as unnamed", "provider failed", "wrote without asking" apart; skip-when-forwarded-config
   carries permission/tools config (R-304-002) — or stop forwarding the XDG config dirs that carry opencode's own permissions; lifetime budget ≥
   handshakes + prompt (R-304-003). Add a loopback contract test (a local fake speaking the real shape) if cheap.
4. Fix the row/comment text that claimed the fictional shape; CHANGELOG (Security/Fixed) bullet; README STATUS regenerated with the tests.
## Gate before DONE
ruff + mypy on touched files; `pytest tests/acp tests/thread -q -p no:cacheprovider`; `pytest tests/conventions -q -p no:cacheprovider`; `scripts/status.py --check`.
## Commit
Write the message to a temp file and use `git commit -F <file> -- <paths>` (avoid literal \n). Trailers per W1-COMMON; `Refs #304`.
Report: /home/z/projects/PAA/download/ops-20261229-issues/reports/w1-improve/W1-IMPR-304-A.md (Improvement template: finding-by-finding disposition).
