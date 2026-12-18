# Mission — run 20261217-p5-integration-spikes (Phase 5, time-boxed)

**Plan:** `docs/plans/2026-12-15-paa-next-phases.md` §7 (5A droid, 5B CodeLayer).
**Branch:** stacked on `ops/20261217-p3-runnable-drills`.
**Objective:** learn what PAA can actually claim underneath each product, instead
of cloning either — spec §13.2's own rule.

## Scope delivered

- 5A: the installer downloaded and inspected (never piped to a shell); droid
  1.36.0 installed to a scratch HOME; the wrap, the ACP handshake and the
  auth posture all observed live; the T1/T2 capability matrix with evidence;
  the DROID adapter registered (observed/T1, version-ranged, bypasses named)
  + the launcher + its stub tests.
- 5B: the launch-path map from the public sources; the three wrappers
  evaluated with tiers; the approval-coexistence question stated; the
  operator-run continuations named. A negative-result deliverable by the
  plan's own criteria (no live session possible in this sandbox).

## The honest boundary

5A's T2 claims wait on one authenticated run (FACTORY_API_KEY — operator
gate); 5B's live verification is operator-run entirely. Neither is fuzzed.
