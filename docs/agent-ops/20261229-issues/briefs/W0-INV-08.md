# Brief — W0-INV-08 (Investigator, read-only) · wave 0 · run 20261229-issue-sweep

## 1. Role and mission
Mission: produce the ONE shared architectural map of the ACP (Agent Client Protocol) seam in PAA that
five of the six issues touch (#290, #303, #304, #311, #416), so that five implementers working in five
worktrees converge on the same patterns instead of five divergent ones. Your role: read-only
investigator. You do NOT audit the individual issues (other investigators do); you map the ground.

## 2. Required reading (in this order)
1. `RUN/templates/STANDING-ORDERS.md` (binding)  [RUN = /home/z/projects/PAA/download/ops-20261229-issues]
2. `/home/z/projects/PAA/Personal_AI_Automations_OS/AGENTS.md` (in full)
3. Report template: `RUN/templates/REPORT-TEMPLATES.md` (Investigation)
4. Repo (read-only, `main` @ 8eeaf897, has `.venv`): `/home/z/projects/PAA/Personal_AI_Automations_OS`.
   Read: `src/paa/acp/{__init__,protocol,client,server,fs,opencode}.py`, `src/paa/agents/acp_adapter.py`,
   `src/paa/agents/manifest.py` (manifest rows, `resume`, external manifests), `src/paa/thread/harness.py`
   (the row model in full: every field, every validator, the registry, `_ACP_BRIDGE_APPROVAL_MODES`,
   `known_bypass_paths`, `evidence_tier_cap`, `verified`), `src/paa/thread/engine.py` and
   `record.py`/`journal.py` (segments, stints, handoff — what is persisted per turn), `src/paa/pipelines/acp_client.py`,
   `src/paa/cli/acp.py`, `docs/adr/0053-*.md`, `docs/adr/0060-*.md`, `docs/adr/README.md` (index),
   `tests/acp/conftest.py` and `tests/acp/fake_agent.py` (the test harness for ACP), `tests/thread/conftest.py`.

## 3. Task (produce a map, not opinions)
A. Process/protocol flow: how a mediated ACP session is started end-to-end — from a harness row →
   resolver/binding → process spawn (sandbox? `SandboxSession`?) → `initialize` → `session/new` →
   `session/prompt` → `session/cancel`/close. Name every function with `path:line`. Which side is
   the client (PAA) and which the agent? What is the v1-minimal surface the client implements and
   deliberately omits (quote `client.py` ~line 39-41)? What does `clientCapabilities` advertise and why?
B. Row model: a table of EVERY `HarnessRow` field, its type, validator rule and meaning; the registry
   of rows (names, verified, tier caps, approval posture); the ADR-0060 verified-facts check (code
   location; what facts it checks; `HARNESS_FACTS_UNVERIFIED`). How are `known_bypass_paths` used
   downstream (grep)? Where is the T1/T2 tier defined and what does a T2 claim require?
C. Pinning pattern: how the opencode binding pins/verifies its binary (version range, probe, sha256?),
   how the PR rows do it (`origin/fix/303-codex-acp-adapter:src/paa/acp/codex.py`, and the #311
   fields on main) — is there a SHARED helper for "resolve → verify pin → spawn same path" or does
   each binding reimplement it? Report the pattern an implementer should follow and any duplication.
D. Session/segment persistence: what exactly is persisted when an ACP turn completes (ledger events,
   record rows, journal lines); where the agent's `sessionId` could be stored replayably; what
   `resume='vendor-session'` in manifests means today and who reads it (grep) — is it dead config?
E. Notification flow: how `session/update` notifications are consumed (tool calls → journal), and
   whether extension notifications (`_meta`, `_codex/rawEvent`, `_codex/accountUsage`) are passed
   through, ignored, or refused (see `test_extensions_transport.py`); where usage/budget accounting
   reads token counts.
F. Test harness map: `tests/acp/fake_agent.py` (what it can do: session/load? permissions? extensions?),
   `tests/acp/conftest.py` fixtures, `serve_child.py`, the live-test convention (`PAA_ACP_LIVE`), and the
   scoped commands per test file. Which fakes/spies would implementers need to extend and who else
   depends on them (so parallel edits to `fake_agent.py` collide — say so).
G. Cross-issue write-set matrix: for the five issues, the likely files each must touch, and every
   file where two or more issues collide (expected: `src/paa/thread/harness.py`, `src/paa/acp/client.py`,
   `src/paa/agents/acp_adapter.py`, `tests/acp/fake_agent.py`, `README.md` status block, `CHANGELOG.md`,
   `tests/thread/test_harness_rows.py`). For each collision, recommend the sequencing that makes each
   PR mergeable after the previous ones (which issue should merge first and why).
H. Invariants and contracts that must be preserved (schema parity if a column is added; canonical JSON
   hashing; `EventType` additions list per AGENTS.md; enums `class X(str, enum.Enum)`).

## 4. Ownership
WRITE-SET: only `RUN/reports/w0-investigation/W0-INV-08-acp-map.md`. READ-ONLY: everything else.
FORBIDDEN: git state changes, repo edits, `gh`. Scratch only under `/tmp/inv-map/`; list every file.

## 5. Deliverables
Report (ORCH-DIGEST first) — the map with `path:line` everywhere, a glossary of 10-15 terms
(row, binding, resolver, stint, segment, tier, posture, manifest …), the collision matrix, and the
recommended merge order. Final message ≤ 10 lines: `STATUS | W0-INV-08 | ACP map | report | none | blockers`.
