# Agent 20 Audit Summary — Performance, Scalability & Resource Management

**Full report:** `agents/agent-20-performance.md` (45,917 bytes) · **Skill:** `skills/agent-20-performance/SKILL.md`

## Scope
Find measurable inefficiencies and unbounded growth: hot loops, N+1 queries, full-ledger scans, replay cost, index growth, blocking calls in async paths, memory bloat — with file/line evidence and reasoned impact.

## Assigned primary scope
- Cross-cutting hotspots: src/paa/ledger/store.py + replay.py
- src/paa/storage/ (relational/database.py, vector/numpy_backend.py, graph/sqlite_backend.py, queue/sqlite_backend.py)
- src/paa/context/gatherer.py + allocator.py + budget.py
- src/paa/memory/curator.py + facts.py
- src/paa/tui/ (app state growth)
- scripts/
- tests/ (perf benchmarks if present)

## Files reviewed (report lists ~45 referenced entries; exact list in full report)

## Findings summary
**Total: 14** — Medium: 5, Low: 4, High: 3, Improvement: 1, Nit: 1

## Key findings
- **F-20-01** — Every chat turn scans and JSON-parses the entire chat cold-lake channel to fetch 6 recent turns
- **F-20-02** — Chat send re-reads and re-folds the full session lineage on every message (O(n) per turn, O(n²) per session)
- **F-20-03** — Boot sweep verifies every chain and double-reads every open lineage from genesis, and runs on every `paa chat`/`paa skills`/`paa mcp`/`paa acp` start — boot cost is O(total ledger events), snapshots are never written
- **F-20-04** — One chat turn's semantic recall runs a 10k-row LIKE table scan per query token
- **F-20-05** — Evicted and superseded facts are never deleted from the vector index; curator reconciliation is a silent no-op on both backends, so vector search cost grows with facts-ever-created
- **F-20-06** — TUI message stream: unbounded block list plus O(n) work per ~30 ms streaming flush
- **F-20-07** — Cold-lake signals stranded in `processing` are never reclaimed — permanent intake loss after any mid-batch crash
- **F-20-08** — TUI memory dashboard materialises up to 10,000 fact rows to display 200
- **F-20-09** — No retention, purge, or VACUUM is ever scheduled; done queue messages and processed signals accumulate in the ledger's own database file
- **F-20-10** — Idle daemon polls take a `BEGIN IMMEDIATE` write transaction ~3×/second even when there is nothing to claim
- **F-20-11** — PostgreSQL pool size is hard-coded (1..8) with no configuration surface; bursty subtask fan-out degrades to PoolTimeout errors
- **F-20-12** — No scale, growth, or performance test exists anywhere in the suite

## Tests inspected
- `tests/ledger/` — `test_recovery.py` (1517 LOC), `test_replay.py` (447), `test_recovery_tier_phantom_p009.py`, `test_tier_replay_p009.py`: exercise `boot_sweep` and the fold on small ledgers; associativity/property tests for replay correctness; **no** growth or snapshot-wiring assertion (the `save_snapshot` path is tested only directly, e.g. tests/ledger/test_replay.py:221-243 per agent-04).
- `tests/chat/test_chat_events.py:478-575`, `tests/chat/test_loop.py:282`, `tests/coder/test_recovery_chaos.py:384-488`, `tests/pipelines/test_journal.py:466-528`, `tests/observe/test_pipeline.py:277-301` — boot_sweep behavioural coverage for the per-family exemptions (correct); all on toy ledgers; none counts rows read.
- `tests/chat/test_sessions.py` — episodic fence correctness incl. cross-session ...

## Conclusions
The substrate layer is in markedly better shape than the checklist feared: the ledger append path has **no** per-append fsync (WAL + `synchronous=NORMAL`, database.py:307-311), its per-append head lookup is index-covered (schema_sqlite.sql:76-77), the queue claim is atomic and partial-index-covered, the recursive CTE is depth-bounded (default 2 hops), the curator is budgeted and keyset-paginated, the embedder and numpy store keep blocking work off the event loop (`to_thread`), heavy optional deps are nowhere on the CLI import path (textual/torch/qdrant/psycopg all lazy), the SQLite schema indexes cover essentially every hot WHERE (verified table-by-table against the queries), and the gatherer/budget pair is pure, deterministic, and O(n log n). Async hygiene holds across every path traced: no `requests`, no sync sqlite in `async def`, zstd compression stays inside the CAS write path off the loop.

The real cost centre is the **event-sourced state machine's read side**: because every surface derives state by full replay and the cold lake filters sessions after fetching, per-turn and per-boot costs grow linearly with total history on exactly the paths users wait for — boot (`paa chat`), each chat message (full lineage re-fold + unbounded channel scan), and recall (scan-per-token). Three of these (F-20-01, F-20-02, F-20-03) are High and share one root-cause class: state is re-derived from genesis at every touch, while the mitigation machinery (snapshots, head projections, session...
