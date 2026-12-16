# WS-2 — isolation fact in the bundle + advisory doctor row (P2-2) — DONE

commit `86d2063` · files: `src/paa/attest/bundle.py`, `src/paa/recorder/core.py`, `src/paa/sandbox/base.py`, `tests/attest/test_bundle.py`, `tests/sandbox/test_base.py`

## What changed
1. **Bundle (the report artifact):** `build_bundle` gains the additive keyword `isolation: Mapping | None`. The recorder passes `self._sandbox.describe()` at its attest call site, so the signed mandate section carries `{"backend", "isolation_level", "real_containment"}` — a reviewer reads *advisory containment* off the bundle itself. Standalone `paa attest` (no process run) omits the key — the golden mandate shape is never widened with a null. A half-named fact (missing `real_containment` etc.) is refused loudly with the named reason. Verifier compatibility confirmed: `verify.py` checks digests/chain/section-order, not the mandate's key set — a bundle with the fact verifies; flipping the mandate blob breaks verification (the fact is inside the signed surface).
2. **Doctor:** `sandbox_report_rows` (the one render `paa doctor` and the init wizard share) adds a `containment` row from the backend's own `real_containment` fact: advisory language with the ADR-0006 pointer for the process backend, real-containment language for namespace isolation, no row when a backend's self-report omits the fact (a guessed class is exactly the false claim Phase 2 exists to prevent).
3. **Run summaries:** already carry `backend`/`isolation_level` (recorder/core.py:366-367/409-410/428-429, pre-existing) — now reconcilable against the bundle's fact and the ledger's `child_spawned` event (all three name the same backend vocabulary).

## Scope decision recorded (the plan's "record the isolation level in the mandate")
The Mandate *ledger event* stays schema v1: the mandate is granted at task-submit time, while the sandbox is selected at run time — a grant-time schema cannot truthfully carry a post-grant runtime fact. The isolation fact lands where run context lives: the bundle's mandate section (additive key, signed), the doctor render, and the flight record (pre-existing). Disclosed in the campaign SUMMARY.

## Evidence
- `pytest tests/attest/ tests/sandbox/ tests/recorder/` → **510 passed**; `pytest tests/cli/` (doctor + init wizard render) → **274 passed**.
- New tests: signed-chain flip test (mandate blob byte-flip → verify fails), golden-unchanged test, half-named refusal test, 3 row-rendering tests.
- `ruff` + `mypy` clean on all five touched files.
