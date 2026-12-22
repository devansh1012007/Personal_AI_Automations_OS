# Brief W3-IMPL-04 — Retry after authorization/policy change (Task T-304: D1 class 3)

## Why
INV-08: fault class 3 (retry after authorization or policy changes) PARTIAL — submit-time refusal is pinned; but resume/redelivery of a task whose grant was minted under an OLD policy profile runs under the old grant, undocumented and unpinned. The spec demands the expected result be explicit: resume / refuse / reconcile / compensate / park.

## Required reading
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-08-fault-matrix.md` — §class 3 rows
3. The mandate/policy machinery: `src/paa/ledger/mandate.py`, `src/paa/agents/policy.py` (the policy agent + profile machinery), policy profile projection, and the resume/redelivery path in recovery (`src/paa/ledger/recovery.py` — READ ONLY, sibling T-302 owns it this wave; if your fix needs a recovery.py change, post a NEED in COMMS and design around it)

## Task
1. Establish the CURRENT semantics with evidence: when a task resumes or a trigger redelivers after the active policy profile or mandate authority CHANGED, what grant governs the continued work? Where is the mandate snapshot pinned (ledger event at submit? runtime re-read of current policy?). Read the code paths and the existing tests INV-08 names.
2. Decide the honest semantics per the spec's expected-result vocabulary — the mandate is recorded at submit and replay-safe; the likely correct answer is: a resumed run continues under its ORIGINAL mandate (the authority trail must not silently rewrite), while any NEW work spawned by the retry must obtain a fresh grant under the current policy; a policy that now DENIES what the old grant allowed must refuse new effects at the enforcement boundary (which is exactly what per-call policy checks do). Verify which of these the code actually guarantees.
3. Pin with fail-first tests: (a) resume-after-profile-change keeps the original mandate's authority trail unchanged; (b) a newly-denied action is refused at enforcement despite the old grant; (c) redelivery does not mint a widened grant. Fix at the root if any guarantee is missing (the fix belongs in the mandate/policy enforcement layer — if it requires recovery.py or orchestrator.py edits, post NEED and stop that sub-item).
4. Document the decision (explicit: which faults resume, which refuse, which park) for T-308's register.

## Ownership
WRITE-SET: `src/paa/ledger/mandate.py`, `src/paa/agents/policy.py`, policy-profile files, `tests/ledger/**` (mandate/policy tests only — sweep tests are T-302's), `tests/agents/**` (policy tests), + your report `docs/agent-ops/20261221-completion/reports/w3-impl/W3-IMPL-04-T-304.md`. FORBIDDEN: ledger/recovery.py, runtime.py, thread/**, ambient/daemon, storage/queue*, models/adapters, backup.

## Verify
Scoped: `.venv/bin/python -m pytest tests/ledger/test_mandate.py tests/agents -q` (policy subset) green + new tests; ruff; mypy. Commit code then report (trailers Task: T-304, Agent: W3-IMPL-04, Wave: 3). Final message ≤8 lines.
