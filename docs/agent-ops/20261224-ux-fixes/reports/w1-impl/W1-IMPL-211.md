<!-- ORCH-DIGEST:START -->
agent: W1-IMPL-211 | task: T-211 | status: IN_PROGRESS
code_commits: (pending) | pr: (pending)
files_changed: (pending) | tests: added (pending), changed 0 | scoped_run: pending
contracts_changed: none | status_block_regen: pending
ownership_violations: none | deferred_dependencies: none
confidence: pending
<!-- ORCH-DIGEST:END -->

# W1-IMPL-211 — implementation report (issue #211: TUI dashboard redraw)

Worktree: /home/z/my-project/work/wt/issue-211, branch fix/211-tui-dashboard-redraw,
based on current main @ 91283a9d (NOT 593ee0aa as the brief said — every INV-211
path:line claim was re-verified against current code before editing; drift noted below).

## 0. Working notes (appended as I go)

- Read brief, ISSUE-211.md, INV-211.md (design document), AGENTS.md (full).
- Verified d665f26df IS in current history (`git show d665f26df --stat`: runner.py +4 lines,
  the `if console.is_terminal: console.clear()` pair).
- Re-verified INV claims against 91283a9d (line drift: all named lines still hold —
  runner.py:926-930 clear+print pair, :74-76 INLINE_PAUSE_SECONDS, :765-776 REFRESH→None,
  :781-823 _display_panels, :989-1023 dispatch/output path, cli/main.py:1235-1241 run_tui wiring).
- rich 15.0.0 facts verified in venv: `Console.control(*Control)`, `Control.move_to(x,y)`
  → `\x1b[{y+1};{x+1}H`, `Control((ControlType.ERASE_IN_LINE, 2))` → `\x1b[2K`,
  `Control.clear()` → `\x1b[2J` + `Control.home()` → `\x1b[H`; `ControlType.CLEAR`'s
  formatter takes NO parameter, so ED0 (`\x1b[0J`) is NOT constructible through rich's
  Control — the output-region retire must use per-row CUP+EL like the band erase.
- Verified empirically: `len(console.render_lines(renderable))` == the number of "\n"
  `console.print(renderable)` emits (Panel/Group/Table, widths 40/80/100, wrapped lines
  included) — so render_lines is the row-count measurement for the erase band.
- Found the existing console-injection seam: tests/tui/test_runner_drive.py
  `_captured_console` monkeypatches `paa.tui.runner.Console` — so NO run_tui signature
  change is needed for tests (INV offered an additive `console` kwarg; the existing seam
  is the smaller change — deviation noted).

(placeholder — body being appended below as phases complete)
