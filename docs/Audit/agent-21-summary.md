# Agent 21 Audit Summary — Test Quality: Backend, Integrity & Adversarial Suites

**Full report:** `agents/agent-21-test-quality.md` (37,790 bytes) · **Skill:** `skills/agent-21-test-quality/SKILL.md`

## Scope
Judge whether tests actually prove the system works: find weak assertions, source-string asserts, over-mocking, order dependence, missing fault injection, and green-but-meaningless coverage.

## Assigned primary scope
- tests/ledger/
- tests/core/
- tests/effects/
- tests/attest/
- tests/adversarial/
- tests/memory/
- tests/storage/
- tests/models/
- tests/runtime/
- tests/recorder/
- tests/observe/
- tests/observability/

## Files reviewed (report lists ~112 referenced entries; exact list in full report)

## Findings summary
**Total: 13** — Medium: 5, Low: 4, High: 2, Improvement: 1, Nit: 1

## Key findings
- **F-21-01** — Keyword fact search (`search_facts_by_text`) is unowned by its own suite and never executes on PostgreSQL
- **F-21-02** — The workspace drift→rollback half of crash recovery is only proven against a fake, and is never wired in the composed runtime
- **F-21-03** — The WSL sandbox backend (409 LOC, production NAMESPACE isolation tier) has one trivial test
- **F-21-04** — The replay-totality Hypothesis property guarantees ordering coverage but always generates empty payloads
- **F-21-05** — The Redis queue backend is never executed by any test run, including CI
- **F-21-06** — The memory behavior suites are SQLite-only; the tier/decay pipeline never runs on PostgreSQL
- **F-21-07** — Structural source assertions: annotation-string pins and AST call-wiring proofs (enumerated per checklist item 2)
- **F-21-08** — Concurrent-append is proven single-process only; the cross-writer race exists only as a scripted fake
- **F-21-09** — `FakeSnapshotter._contents` is a session-global mutable registry shared across every test
- **F-21-10** — The autouse `_quiet_logs` fixture globally disables stdlib warnings and never restores them
- **F-21-11** — Wall-clock retry-budget assertions carry only 0.1 s of slack
- **F-21-12** — Residual fault-injection gaps in an otherwise strong crash matrix

## Tests inspected
- **Suites that exercise fakes instead of the real implementation**: the *only* structural case is F-21-02 (recovery × FakeSnapshotter; real implementation never composed in any test, and unwired in production). Everywhere else the fake sits at a documented boundary with the real thing covered elsewhere: FakeBlobStore in effects (real stores: test_blobstore_contract/test_blob_errors/test_s3_live), `EchoProvider`/httpx `MockTransport` in models (real provider wire-format code asserted on request bytes), `ScriptedLLMExtractor`/`_FakeEmbedder`/`_FakeVectorStore` in memory (real DB + real `NumpyVectorStore` in the e2e tests, tests/memory/test_e2e_remember_recall.py:152-210), `DryRunSandbox` in adversarial probe 6 (deliberately, to assert honesty flags). `tests/storage/test_minio_backend.py` us...

## Conclusions
This is an unusually strong test suite judged on the dimension this audit cares about: the deep-read files overwhelmingly drive **real implementations** (real SQLite ledger, real subprocesses, real git, real Ed25519, real httpx request bytes, real workspace filesystems) and fake only leaf collaborators at documented boundaries; assertions target outcomes and world state, not call wiring; the fault-injection discipline (Kill9 seams, injected `db.execute` crashes, torn tails, tamper matrices) is deliberate and idempotency is asserted, not hoped for. The adversarial suite genuinely attacks. The quality problems that remain are concentrated in one theme: **the suite proves several guarantees against configurations the composed product never creates** — the recovery snapshotter (F-21-02), the WSL containment tier (F-21-03), the Redis dispatch fabric (F-21-05), the server substrate for fact search and memory behavior (F-21-01, F-21-06) — and one property suite that guarantees less than its docstring claims (F-21-04). None of these is a demonstrated runtime defect; all are gaps between "the tests are green" and "the system is proven".
