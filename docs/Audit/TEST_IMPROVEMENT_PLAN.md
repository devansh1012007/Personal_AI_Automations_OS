# PAA Full Repository Audit — Test Improvement Plan

Authors: agent-21 (12 suites, 60/60 files visited) + agent-22 (CI gates) + orchestrator.

## What the tests are actually like (honest assessment)

The suite is unusually healthy by agent-project standards: no over-mocked suites found, no `inspect.getsource` string assertions, no xfails, no `try/except pass`, no `continue-on-error` CI patterns, and `tests/adversarial/` genuinely attacks boundaries with world-state checks (agent-21's words, verified). CI implements every gate AGENTS.md documents — service containers are real (postgres:16, SeaweedFS, RustFS), actions are SHA-pinned, matrix shapes match (agent-22).

The remaining weakness is one theme: **guarantees are proven against configurations the product never wires.**

| Proof | Configuration actually shipped |
|---|---|
| Workspace drift→rollback via `FakeSnapshotter` | `Runtime.build()` wires no snapshotter; `checkpoint()` zero callers (F-21-02/F-04-02) |
| Queue exclusivity tested on SQLite | Server topology runs Redis — never executed by any gate (F-21-05/F-22-01: no redis service, no `paa[redis]` in dev, no marker, loopback skip) |
| Memory keyword search tested on SQLite only | `search_facts_by_text` cannot even plan on PostgreSQL (F-07-01/F-09-01/F-21-01) |
| Sandbox tested on subprocess + docker | WSL backend: 1 test, 33 LOC vs 409 source LOC (F-21-03/F-06-10) |
| Replay totality Hypothesis property | Generates **empty payloads only** — payload corruption never sampled (F-21-04) |
| Postgres behavioral parity | SQL shapes tested, execution never (F-09-01, F-09-03) |

## Highest-value test improvements (ordered)

1. **PostgreSQL smoke job (kills two Highs in one gate).** Service container already exists in CI. Add a job that runs the memory-search, lock-acquire, and queue-claim paths against real PG: would have caught F-07-01/F-09-01 (COALESCE type error), F-09-03 (datetime-vs-str TypeError), and the NaN acceptance divergence (F-09-04).
2. **Redis queue gate.** Add the redis service + `requires_redis` marker (AGENTS.md:173-174's own convention) and assert claim exclusivity + nack ceiling under two consumers: covers F-09-02/F-12-03 and makes the server topology's default backend proven for the first time.
3. **Resume-after-crash property test with non-empty payloads.** Extend the replay-totality Hypothesis strategy to guarantee malformed/malicious payload rows (not maybe-sample them): covers F-15-04/F-03-04 (attempt-counter restart → unbounded resume loops), F-03-03/F-04-05 (non-total fold), F-26-01 (invisible provider re-invocation).
4. **Concurrent-boot test.** Two `Runtime.build()` + recovery sweeps against one ledger; assert no lineage is driven twice and no `TOOL_CALL_PROPOSED` in a live session is closed (covers F-26-11, F-26-16 — today nothing prevents it).
5. **WSL backend unit tests.** Command assembly/quoting (F-06-02 injection site), honesty of `network_severed` when `unshare` is absent (F-06-01), effective-isolation recording (F-06-12).
6. **Git-integrity gate adversarial tests.** Worktree-config bypass (F-25-01, Critical), subdirectory `.gitattributes` filters, probe TOCTOU: the gate's threat model is documented (git_tools.py:73-85) but untested against its own listed vectors.
7. **AST-scanner bypass suite.** One test per bypass class found by agent-25 (aliasing, `globals()['__builtins__']`, dunder chains, `partial`, wildcard imports): pins the verdicts the suite currently *asserts as correct behavior* (F-25-02/F-25-03 are test-pinned).
8. **Metrics emission test.** Assert at least one emission per RFC §10.1 series — today 17/17 series are dead (F-19-01) and no test notices.
9. **Verifier semantic test.** A bundle whose observed blob hashes fine but does not correspond to the claimed command/exit must fail verification (covers F-26-15/F-05-07/F-19-03).
10. **Version single-sourcing test.** One test asserting pyproject version == `__init__` == image tags (F-22-04).

## Skips that silently disable important paths

- Redis queue tests: skip on loopback ping failure (F-21-05) — on any dev machine without redis, the entire queue behavior layer is unexercised.
- No postgres-gated behavioral tests run locally without services; two Highs live exactly there.
- `paa[otel]` absent from `dev` extra (agent-21 unresolved; deliberate-or-not needs an owner decision).
- Platform: `_win32.py` (Windows Job Objects) has minimal coverage; Linux CI proves nothing about Windows paths — F-06 platform-equivalence risk.

## Suite-hygiene notes (non-urgent)

- Suite is 111,837 LOC — same size as src. Runtime on the documented 2-CPU/3.5GB target machine should be measured once (agent-20's boot-cost findings suggest CI minutes are also growing with ledger-sized fixtures).
- Three large suites were outline-skimmed by agent-21 (disclosed): tests/storage, tests/models deep-dives, tests/core — their High-relevant parts were read; a second pass could harvest more Nits but the thematic conclusion is stable.
- Positive practices worth keeping: adversarial suite's world-state assertions, honest skip markers, fixtures-based integration with only the model scripted, deterministic eval scoring tests.
