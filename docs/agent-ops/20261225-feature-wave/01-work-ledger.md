# 01-work-ledger — 20261225-feature-wave

## Wave state
- W0 investigation: 9/9 reports (reports/w0-investigation/ISSUE-{57,58,61,62,64,87,109,110,111}.md)
- W1 implementation: 9/9 PRs created. Agent mortality was extreme (sandbox recycles killed
  agents repeatedly); the orchestrator (T. Z.ai) finished the surviving tails directly:
  pin repins, main merges, gate verification, PR creation for 57/64/109, mypy fixes for 62,
  union merges for 62/64/110, redaction-compose merge for 110.
- Owner merged: #252 (111) 15:36, #254 (61) 15:39, #255 (58) 17:19, #256 (87) 17:37.
- Open at last check: #253 (110), #257 (62), #258 (64), #259 (57), #260 (109).

## 13→9 issue board
| Issue | PR | State |
|---|---|---|
| 111 | #252 | MERGED ✅ |
| 61 | #254 | MERGED ✅ |
| 58 | #255 | MERGED ✅ |
| 87 | #256 | MERGED ✅ |
| 62 | #257 | OPEN, CLEAN, checks green on head |
| 110 | #253 | OPEN, syncing with main (owner merges keep moving main) |
| 64 | #258 | OPEN, green on head, re-syncing |
| 57 | #259 | OPEN, CI running on latest head |
| 109 | #260 | OPEN, CI running on latest head |

## W1 implementation notes (per issue)
- 57: status channel (chat/status.py + on_status threading) + TUI status row/spinner +
  real SSE/NDJSON provider streaming + test migration; RenderResult import fix; doc repins.
- 58: compose paa→Dockerfile.embed/paa/runtime:embed, paa-init unchanged, 2 test locks moved,
  prewarm RUN, [tui] message Rich-escape fix, ADR + docs rewrite. (MERGED)
- 61: dock:bottom fix + input-cursor vars + :focus wash removal + 3 new themes +
  /theme picker. (MERGED)
- 62: CHAT_SESSION_NAMED event (4 frozensets), fold name, service rename/create_session(name),
  --name, /rename + /naming + SessionCard, session_naming config + auto-title.
- 64: skill_calls visible on TUI/plain, tools_enabled default-off, native read-only tools
  via existing dispatch, workspace coder door behind coder gate order, confirm modal, MCP verified.
- 87: run-level rollup derived at print time (CLI+observe+TUI+report item 1 enrichment),
  dry-run backend fact in telemetry, curator honesty in doctor rows. (MERGED)
- 109: OpenCode ==1.19.6 adapter row (mediated T2, XDG allowlist, declared bypasses) +
  stdlib launcher + golden path + chaos matrix + opt-in integration + support-boundary docs.
- 110: RecorderCore.record loads .paa/policy.toml fail-closed, digest binding into record
  + bundle (additive keys + policy-as-evidence-blob), verify --policy + POLICY_REJECTED,
  composite-action additive input, enforcement matrix, test matrix.
- 111: versioned TOML redaction rules + --redact, engine at 5 seams before hashing/signing,
  additive signed redaction section, omission accounting + canary matrix. (MERGED)

## Next
- W2 review: reviewer agents per open PR (253, 257, 258, 259, 260) once CI green on heads.
- W3 improve: fix findings. W4: re-review + optimization verdicts.
