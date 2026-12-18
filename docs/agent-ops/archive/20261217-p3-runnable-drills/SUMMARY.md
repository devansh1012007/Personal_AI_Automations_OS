# SUMMARY — run 20261217-p3-runnable-drills (Phase 3, the runnable subset)

**Branch:** `ops/20261217-p3-runnable-drills` · **BASE:** main @ 9ca6590 · **Merged as PR #32** (`2f35022d`, 2026-12-17) after CI green + the trusted gate's first live neutral check.

## What this run delivered

The G1 drill floor (P3-3/P3-4) executed live, the honest-machinery fix it surfaced, and the instruments for the operator-gated half:

| Item | Delivered | Evidence |
|---|---|---|
| P3-3 kill −9 drill | a valid partial record with the truthful refusal ("the run died before its last word"), exit 1 | `docs/operations/2026-12-17-g1-evidence/` (README table + raw artifacts) |
| P3-3 flipped-byte drill | exit 1, `blobs: section:diff: content does not hash to its name` | same |
| P3-3 non-cooperating harness | zero mediated tool_call events; the T1 floor stated in the record's own honesty block | same |
| P3-4 clean-machine verify | fresh venv from the built release wheel, `env -i`, nonexistent PAA_HOME never created, exit 3 with the honest T1 warnings (deviation stated: no container in this sandbox) | same |
| Fix-on-touch honesty fix | a missing ed25519 backend no longer produces the FALSE "signature does not verify" refusal; the named backend-absent refusal, still fail-closed | `tests/attest/test_verify.py::TestTheMissingBackendRefusal` (2 tests; the drill caught it live) |
| P3-5 reviewer sheet | the five questions verbatim + the timing instruction | `docs/operations/2026-12-17-g1-evidence/reviewer-sheet.md` |
| P3-7 the nine §11 decisions | ADR-0058, PROPOSED (the plan's recommended defaults; owner confirms each) | `docs/adr/0058-p3-section11-recommended-defaults.md` |
| P3-1/P3-2/P3-6 | documented operator-gated with their instruments named (model key; the g1 run book; live_server_pass on a Docker host) | the evidence README's operator-gated section |

## What this run did NOT do (stated)

The real G1 run, the golden path, the live-server pass, the reviewer's
answers, the §10 boxes — all operator-gated; none simulated. The first
trusted-gate live run rode this PR itself (the P4 campaign's citation).
