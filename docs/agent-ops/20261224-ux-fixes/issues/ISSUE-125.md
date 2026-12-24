# #125: [TUI] Live stream re-render is O(n²) per turn; active-block scan and ledger table fills block the event loop

Labels: enhancement, priority: low, area: tui

**Perf (low-medium).** Live-stream path is quadratic: `_flush_stream` re-joins the whole accumulated buffer (`app.py:716-724`), `update_streaming` re-sanitizes and re-wraps the FULL text each flush (`widgets.py:258-264`), and `_active_block` linear-scans all blocks per flush (`widgets.py:310-314`). Long replies and 10k-block resumed sessions stutter. `LedgerScreen._render_filtered_events` (`screens.py:530-557`) also adds every row synchronously on the event loop. Related to #107 (replay/recall scale) but this is the live UI path.
**Fix:** track the active block index; append-only delta rendering (sanitize incrementally like TerminalSanitizer); chunk/paginate DataTable fills.

