# Phases P2 and P3 - Medium (210) and Low (389) Severity Remediation

## Phase P2 - module batches (210 MEDIUM)

| Module | Count |
|---|---|
| src/paa/storage | 20 |
| src/paa/tui | 17 |
| src/paa/cli | 15 |
| tests | 15 |
| src/paa/coder | 14 |
| src/paa/pipelines | 11 |
| src/paa/agents | 10 |
| src/paa/skills | 10 |
| src/paa/sandbox | 9 |
| src/paa/models | 8 |
| src/paa/memory | 7 |
| src/paa/validation | 7 |
| src/paa/ledger | 6 |
| src/paa/marketplace | 6 |
| src/paa/improvement | 5 |
| src/paa/attest | 4 |
| src/paa/chat | 4 |
| src/paa/evals | 4 |
| src/paa/recorder | 4 |
| src/paa/thread | 4 |
| src/paa/config.py | 3 |
| src/paa/improve | 3 |
| src/paa/observability | 3 |
| src/paa/observe | 3 |
| src/paa/runtime.py | 3 |
| src/paa/acp | 2 |
| src/paa/api | 2 |
| src/paa/core | 2 |
| src/paa/docssite | 2 |
| .env.example | 1 |
| deploy | 1 |
| pyproject.toml | 1 |
| src/paa/context | 1 |
| src/paa/docsgraph.py | 1 |
| src/paa/mcp | 1 |
| src/paa_pipeline/client.py | 1 |

Batch execution recipe (one branch per module batch):

1. Filter the ledger slice to the module, sort by path.
2. Group consecutive findings sharing a recurring pattern.
3. Write the shared pattern test first, then fix; at most five findings per commit,
   each with its own regression test.
4. Run the module's focused suite + the shared regression matrix.
5. Annotate the ledger rows with the fix commit; merge when the slice is empty.

Recurring patterns and standard fixes:

| Pattern | Cue in ledger | Standard fix + shared test |
|---|---|---|
| Exception-scope gaps | uncaught / raw traceback | Widen try to first fallible call; catch taxonomy error; no-raw-traceback test |
| Buffering/limit mismatch | uncapped / unbounded / fully buffered | Bound at the read site (streaming), not post-hoc slicing; exceed-cap test |
| Cache invalidation gaps | cached forever / permanently / stale | TTL or invalidation at the state transition; toggle-and-recover test |
| Leaked children on timeout/cancel | leak / no kill / survives / orphan | Kill in except/cancel path with captured pid/pgid; leak-detector assertion |
| Encoding/control-char asymmetry | non-UTF-8 / C1 control | One shared sanitizer for display vs serialisation; table-driven test |
| Contract drift vs docstring | contradicting / documented vocabulary / dead wiring | Fix the code to the documented contract; doc-reference test where cheap |

Expected batch counts: storage 20 (2-3 batches), tui 17, cli 16, coder 14, pipelines 11,
agents 10, skills 10, sandbox 9 (reuses WS-H1 CI jobs), models 8, memory 7, validation 7,
ledger 6, marketplace 6, plus smaller modules - roughly 40 batch commits, 12-15 days.

## Phase P3 - themed sweeps (389 LOW)

| Module | Count |
|---|---|
| tests | 71 |
| src/paa/tui | 32 |
| src/paa/storage | 29 |
| src/paa/cli | 22 |
| src/paa/coder | 22 |
| src/paa/pipelines | 20 |
| src/paa/skills | 14 |
| src/paa/agents | 13 |
| src/paa/models | 11 |
| src/paa/thread | 11 |
| src/paa/validation | 11 |
| src/paa/memory | 10 |
| src/paa/sandbox | 10 |
| src/paa/evals | 8 |
| src/paa/recorder | 8 |

Four theme passes, one PR per theme with the ledger slice attached:

1. Documentation drift - docstrings naming nonexistent functions, examples pinning
   pre-fix behaviour: script-generated candidate list, verified by grep, bulk commits
   of up to twenty rows.
2. Error-message quality - standardise on the P2 error taxonomy (contract, offending
   value, remedy).
3. Dead code and tautological checks - delete with a referenced decision note; one
   finding per commit so reverts stay trivial.
4. Judgement items (naming, ergonomics) - triage to wontfix-documented or backlog
   issues; the ledger status column records the decision.

Estimated 6-8 days; the tests/ slice (71 findings) rides along with the P1/P2 work
touching the same suites.
