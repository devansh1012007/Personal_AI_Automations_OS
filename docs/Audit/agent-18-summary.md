# Agent 18 Audit Summary — Chat Engine & Textual TUI

**Full report:** `agents/agent-18-chat-tui.md` (44,728 bytes) · **Skill:** `skills/agent-18-chat-tui/SKILL.md`

## Scope
Audit the chat pipeline and TUI: conversation continuity, task visibility, cancellation, approval interaction, error surfacing, long-conversation behavior, and plain-terminal fallback.

## Assigned primary scope
- src/paa/chat/
- src/paa/tui/
- tests/chat/
- tests/tui/

## Files reviewed (report lists ~34 referenced entries; exact list in full report)

## Findings summary
**Total: 23** — Low: 11, Medium: 8, High: 2, Nit: 2

## Key findings
- **F-18-01** — `gate <id>` without a flag in `paa tui` silently REJECTS the pending human gate
- **F-18-02** — The `paa chat` product never wires the extension surface — skills installed from its own Loop Console can never be dispatched by its turns
- **F-18-03** — Console install passes `allow_unverified=True` unconditionally; one Enter on an auto-highlighted row installs unsigned code
- **F-18-04** — Plain surface sanitizes per-delta: an ANSI escape split across a 12-char chunk boundary reaches the terminal raw
- **F-18-05** — Switching or creating a session while a turn streams: the old turn's completion mutates the new session's UI and its reply is never rendered
- **F-18-06** — Ledger screen re-reads and re-verifies the entire lineage on every filter keystroke; the table is unbounded
- **F-18-07** — Every send re-folds the whole session lineage: O(n) per turn, O(n^2) over a conversation
- **F-18-08** — Verified cross-reference: chat's token budget is only a packing ceiling — the model call ignores `budget`, and chat bypasses the model router entirely
- **F-18-09** — Verified cross-reference: the deliberate floor bypass is real; its residual is that consult rows can record facts the packet dropped
- **F-18-10** — `paa tui` stdin reader threads accumulate: each 20 s of silence strands another thread blocked in `input()`
- **F-18-11** — `--note` on the `paa tui` gate command is accepted and silently dropped, while the dispatcher comment claims it is carried through
- **F-18-12** — Unhandled worker exceptions crash the whole chat app (Textual default), against the surface's own "no raw traceback" rule

## Tests inspected
- tests/chat/test_loop.py (419 LOC) — real end-to-end on the shipped echo seam: two-turn recall proof, ledger-before-effect ordering, payload discipline (secret never in payloads), token budget, cancel-mid-stream incl. recovery-sweep interaction (252-282), failure redaction, facade shape, streaming on/off. Strong.
- tests/chat/test_chat_events.py (612) — golden payloads, discriminator idempotency, phase inertness, tier-fold immunity, store round-trip, recovery sweep chat lineages. Strong.
- tests/chat/test_sessions.py (484) — episodic fence refusal rows, semantic-global with provenance, resume/end/list, total fold, replay properties, journal idempotency. Strong.
- tests/chat/test_context_bundle.py (257) + test_overlay_slot.py (104) — golden determinism, budget, quarantine exclusion, provid...

## Conclusions
The chat engine core is in notably good shape: ledger-before-effect ordering, opaque-message payload discipline, the cancel-not-failed contract with a shielded terminal row, the cross-session episodic fence with recorded refusals, and replay-deterministic prompt/bundle construction are all real, implemented as documented, and well tested offline. The two wave-2 cross-references both verify: the floor bypass is deliberate and confined (F-18-09), and the budget/router story is that chat is registry-direct with a packing-only ceiling (F-18-08).

The weaknesses concentrate at the seams, not the core. The most consequential defect is that the chat product never wires the extension surface (F-18-02): the TUI ships a console that installs "chat capabilities" the TUI's own turns can never call. The second is the dashboard's flag-less `gate` command recording a terminal rejection (F-18-01) — a one-line mapping bug with destructive reach. The third cluster is the plain surface's per-delta sanitization (F-18-04) and the console's unconditional unverified-opt-in (F-18-03), both of which weaken stated security postures at their edges. Performance findings (F-18-06/07/18) share one root shape: full-lineage or full-text recomputation on hot paths, which will surface exactly on the long conversations the design otherwise handles well (virtualized stream, bounded resume window).

TUI widget internals are sound: the one-widget virtualized MessageStream is careful about count/render consistency...
