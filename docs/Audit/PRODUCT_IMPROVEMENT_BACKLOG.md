# PAA Full Repository Audit — Product Improvement Backlog

Prioritized from the verified findings register (386 findings). Each item: problem → improvement → acceptance criteria. Architecture philosophy respected: smallest change that restores the documented guarantee; no sophistication for its own sake.

## P0 — Critical correctness and safety

| # | Item | From findings | Acceptance criteria |
|---|---|---|---|
| P0-1 | Close the host-git integrity gate bypass: deny `extensions.worktreeConfig`, refuse subdirectory `.gitattributes` filter directives, or run the probe with a config that exposes worktree config | F-25-01 (Critical, reproduced) | Worktree-config filter scenario fails the gate in a test; probe sees every config source that can define filters |
| P0-2 | Stop recording success for unexecuted work: replace `default_host_runners` stubs with real one-shot drivers, or journal an explicit `DELEGATION_PARKED` | F-15-01 (High) | `paa pipeline run builtin.manager` produces no `COMPLETED` rows for delegations whose worker code did not run |
| P0-3 | Decouple the SUPERVISED human gate from planner-authored flags: compute mutation risk from the tool table, not `mutates:false`; ignore self-declared `risk_profile` for always-gate | F-05-01, F-27-02, F-14-01 | A destructive step with a lying planner flag still gates; risk-gate test suite covers the lying-planner case |
| P0-4 | Fix the pipeline policy hole: build the pipeline-door policy with `MUTATING_RUNTIME_TOOLS` (or fail the door when absent) | F-05-02/F-16-02 (High, confirmed at production call site) | `submit_task`/`run_task`/`remember_fact` are denied or gated on `paa pipeline run coder.tool-loop` in PLAN mode |
| P0-5 | Make digest canonicalization and storage serialization the same function (single serializer for datetime/set/BaseModel/NaN); add PG-side `json_valid` parity | F-03-01, F-09-04 | Round-trip test: any appendable payload verifies on both substrates; NaN rejected identically |
| P0-6 | Bind evidence trust: verifier must check observed-row blob bytes against the claimed command/exit semantics (or refuse observed rows from unsigned bundles) | F-26-15, F-05-07, F-19-03 | Fabricated-bundle test (claim success, command never ran) fails offline verification |

## P1 — Core reliability

| # | Item | From findings | Acceptance criteria |
|---|---|---|---|
| P1-1 | Wire the `WorkspaceSnapshotter` in `Runtime.build()`; call `checkpoint()` at the documented boundaries | F-04-02 + 3 aliases | Recovery sweep restores a drifted workspace in an integration test |
| P1-2 | Fix resume attempt accounting: thread the orchestrator attempt counter through requeue (no restart at 0); make the `attempts` ceiling reachable | F-15-04 + F-03-04 + F-26-01 | Crash-resume test: attempts grows; ceiling fires; provider not silently re-invoked without a ledger row |
| P1-3 | Add a sweep/single-instance lock (wire `SqliteDistributedLock` or a pid/lease file); refuse double-drive | F-26-11, F-17-05 | Two concurrent boots test: one sweeps, one waits; no double requeue |
| P1-4 | Bound the recovery sweep: remove the oldest-first 1,000-lineage silent cut; order by resumability | F-04-01 | Test with 1,500 open lineages: resumable ones are not skipped |
| P1-5 | Fix `COALESCE(text, uuid)` on PG (cast or separate statement); unblock PG memory search | F-07-01/F-09-01 | PG smoke: keyword search returns facts |
| P1-6 | Queue truth: wire `reclaim_expired` (or delete it), add the S3 `region` setting, decide sqlite-queue-over-PG support explicitly | F-12-01, F-12-02, F-09-02 | Stale claims reaped in test; S3 backend builds from settings alone; config matrix documented |
| P1-7 | Vector reconciliation: implement `retain_only` in both backends; persist embedder provenance; add a re-index path | F-10-01, F-10-02 | Decayed-fact vectors removed in test; embedder switch forces re-index or refuses mixed corpus |
| P1-8 | Fix chat/TUI integrity bugs: `gate <id>` default approval mapping; session-switch mid-turn rail mutation; torn-line session resume | F-18-01, F-18-05, F-16-03 | Each has a regression test; torn final line resumes with a warning |
| P1-9 | ACP client cleanup: close sandbox sessions on every error path | F-17-02 | Timeout test leaves no orphaned process tree |
| P1-10 | Recorder/verify honesty: `ok` must include the problems list; bound journal event size; redact argv secrets before signing bundles | F-19-03, F-19-05, F-19-08 | Tampered-chain test fails; >1MiB event degrades gracefully; secrets test on bundle build |

## P2 — Product usability

| # | Item | From findings | Acceptance criteria |
|---|---|---|---|
| P2-1 | Regenerate README/ROADMAP/VISION status text from code facts; fix the ACP contradiction | F-23-01, F-23-02, F-24-01/02 | Status claims cite measured numbers; a re-check script or ADR-0056 process exists |
| P2-2 | Truthful exits: `paa submit`/`paa run` exit non-zero on failed tasks; invalid config refuses with named error on doctor/chat/tui/mcp/eval (not traceback) | F-17-04, F-17-03 | Exit-code contract tests per command |
| P2-3 | Make `.env`-only keys work for Anthropic/Gemini (or stop doctor claiming them "set") | F-13-03/F-17-01 | Doctor + provider agree on key availability; documented workflow works end-to-end |
| P2-4 | Daemon single-instance guard + pid/lock + honest double-start error | F-17-05 | Double `paa serve` test: second instance exits with actionable message |
| P2-5 | Chat wires the extension surface; console install stops defaulting `allow_unverified=True` | F-18-02, F-18-03 | Skills installed via Loop Console execute on the next turn; unsigned install requires explicit flag |
| P2-6 | Record token evictions; label raw retrieved memory as untrusted in packets (not "VERIFIED CONTEXT") | F-08-04, F-08-05 | Packet includes eviction record; provenance labels tested |
| P2-7 | Graph tier: either wire entity-ID resolution (+ an edge writer) or park the planner graph tier explicitly behind a flag | F-11-01/F-11-02 | Graph context returns a path when edges exist, or is absent from packets with a doc note |

## P3 — Architecture and maintainability

| # | Item | From findings | Acceptance criteria |
|---|---|---|---|
| P3-1 | Break the heavy-`__init__` memory import in foundation layers (move shared vocabulary to `core`); remove the function-local import dodge | F-01-02 | Import graph test: ledger imports no memory modules |
| P3-2 | Usage accounting: write run rows (tokens/model/escalated) and consume them in one operator command | F-13-05, F-19-02, F-19-01 | `paa status` (or doctor) shows real token totals; ≥1 metric series emitted |
| P3-3 | Boot cost: write snapshots + verify only the tail (bounded verify); stop replay-from-genesis per CLI start | F-20-03/F-04-03, F-26-09 | Boot time test with synthetic 10k-event ledger: bounded, not O(n) |
| P3-4 | Chat cold-lake episodic reads bounded (limit/window); stream re-render amortized | F-20-01, F-20-02, F-20-06 | Per-turn latency test independent of history length |
| P3-5 | Journal reconciliation: define and test ledger-vs-journal parity for coder/pipeline/thread journals; journal `ctx.use_skill` or forbid it in the frozen wire | F-15-02, F-16 journals | Parity property test; frozen-protocol fix or version note |
| P3-6 | Dependency hygiene: declare `markdown_it`; lockfile policy decision; single-source the version | F-01-03, F-22-04, F-22-05 | Import check passes with only declared deps; version test |

## P4 — Vision and future capabilities

| # | Item | From findings | Acceptance criteria |
|---|---|---|---|
| P4-1 | One live frontier-model end-to-end task through submit → coder → attest → verify (unblocks G1 and Horizon 1 exit) | F-24-05/06 | Eval row: MUTATION_COMMITTED on a real repo; bundle verifies offline |
| P4-2 | Credential broker design (skills secrets allowlist is self-declared) | F-14-02 | ADR + enforcement point at call time |
| P4-3 | Retention/compaction lifecycle owner: ledger pruning policy, cold-lake retention intent, WAL checkpoints, vector index bounds | F-20-03, F-10-01, F-12-01 | ADR + one operator command; growth test at synthetic scale |
| P4-4 | Data portability: ledger export/import + backup/restore runbook | agent-03 unresolved; F-24 unowned | Round-trip test on synthetic ledger |
| P4-5 | Attention measurement spike (Horizon 3) after metrics exist | F-19-01, F-24 | Decision note + first measured metric |
| P4-6 | Event envelope versioning + export (roadmap items parked today) | agent-03 gap | ADR; export tool round-trips |

## Explicitly NOT recommended now

- Universal dependency resolver / hot harness replacement (README correctly parks them).
- A web dashboard or multi-user mode (non-goals; product sequencing respected).
- Rewriting the queue on PG (server topology already chose Redis; make it proven instead — P1-6).
- Graph feature expansion before the ID-space fix (P2-7): more graph code on a broken ID path adds surface, not value.
