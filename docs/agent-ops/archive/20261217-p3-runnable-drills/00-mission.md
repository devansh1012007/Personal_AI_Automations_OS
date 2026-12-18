# Mission — run 20261217-p3-runnable-drills (Phase 3, the runnable subset)

**Plan:** `docs/plans/2026-12-15-paa-next-phases.md` §5 (P3). **Branch:** `ops/20261217-p3-runnable-drills` · BASE origin/main @ 9ca6590.
**Objective:** execute every P3 item runnable without the operator gates,
and prepare instruments for the gated ones — honest about which is which.

## Scope

- P3-3 failure drills (kill −9, flipped byte, non-cooperating harness) — live CLI drills.
- P3-4 clean-machine verification — fresh venv from the built release wheel, `env -i`, nonexistent PAA_HOME (deviation from "container or VM": no Docker in this sandbox — stated in the evidence README).
- Fix-on-touch (Track B §9.1): the drills run through `paa verify`, so the false "signature does not verify" refusal for a MISSING ed25519 backend (caught live by drill 4's first run) is fixed with a named backend-absent refusal + tests.
- P3-5 reviewer sheet (prepared; the human is operator-recruited).
- P3-7 the nine §11 decisions as a PROPOSED ADR (owner confirms).
- P3-1/P3-2/P3-6 documented operator-gated (model key; Docker host) with their run instruments named.

## Not in scope (stated)

The real G1 run, the golden path, the live-server pass, the reviewer's
answers, the §10 boxes — all operator-gated; none is simulated.
