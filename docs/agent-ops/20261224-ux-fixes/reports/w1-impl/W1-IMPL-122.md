<!-- ORCH-DIGEST:START -->
agent: W1-IMPL-122 | task: T-122 | status: IN_PROGRESS
code_commits: (pending) | pr: (pending)
files_changed: 0 | tests: added 0, changed 0 | scoped_run: pending
contracts_changed: none | status_block_regen: pending
ownership_violations: none | deferred_dependencies: none
confidence: high
<!-- ORCH-DIGEST:END -->

# W1-IMPL-122 — implementation report (append-as-you-go)

Task: implement GitHub issue #122 — "[Chat] Plain rail truncates by codepoints, TUI by
display cells — CJK overflow; parity claim is false" — per the verified investigation
INV-122 (design document) and the orchestrator decisions in brief W1-IMPL-122.

Worktree: /home/z/my-project/work/wt/issue-122, branch fix/122-cjk-truncation-parity,
based on current main @ 91283a9d (the brief said 593ee0aa; see drift notes below).

## Path/line drift re-verification (against 91283a9d, before any edit)

Every INV-122 path:line claim was re-verified against current code before editing:

- plain.py `_RAIL_STATEMENT_WIDTH` constant + false parity comment: still at :88-90 ✓
- plain.py `_print_rail` codepoint truncation: still at :476-479 ✓ (len > 34, slice 33 + "…")
- plain.py `_show_memory` `statement[:60]` codepoint slice: still at :562-565 ✓ (no ellipsis)
- plain.py `_prime_readline` (no persistence, no completer): still :104-118 ✓
- widgets.py `from rich.cells import cell_len, set_cell_size`: :33 ✓
- widgets.py `_truncate_cells`: :82-88 ✓ (body identical to INV-122's quote)
- widgets.py `set_consulted` statement truncation: :726-727 (`_truncate_cells(statement, 34)`),
  whole-row `Text.truncate(32, overflow="ellipsis")` at :731-735 ✓
- app.py `[:60]` sites: DRIFTED — INV-122 cited :1034 and :1291; current code has them at
  **:1093** (`show_context` provenance line) and **:1350** (`open_fact_detail` sibling facts).
  Verified by grep `statement\[:60\]`: exactly 3 hits in src (app.py:1093, app.py:1350,
  plain.py:565). Same defect class, new line numbers — noted, everything else in the issue
  and investigation holds verbatim.
- tests/tui/test_widgets.py imports `_truncate_cells` from widgets: :21 ✓, tests at :69-77 ✓
- rich 15.0.0 in the dev venv; textual 8.2.8 present ✓
- mypy strict + warn_unreachable; ruff select E,F,I,UP,B,SIM,RUF,ASYNC,S; line-length 100 ✓

## Existence re-check (own evidence, current HEAD)

[RAN probe on the venv] `set_cell_size('界'*40, 33)` → 16 CJK + pad; `cell_len` of a
34-codepoint CJK statement is 80 cells. Pre-fix plain rail for `"界"*40`:
`len(40) > 34` → `statement[:33] + "…"` = 33 CJK codepoints + "…" = **67 display cells**
rendered into a 34-cell bound; the TUI renders the same statement at 33 cells
(16 CJK + "…" after rstrip). The parity comment at plain.py:88-89 is false in current
code, exactly as the issue says. (Section continues below; full test evidence after the
red/green runs.)

(Work in progress — sections appended as the work proceeds.)
