## P3 (runnable subset) + P5 integration spikes

Adopted plan: `docs/plans/2026-12-15-paa-next-phases.md` §5 (P3) and §7 (P5). Campaign dirs: `docs/agent-ops/archive/20261217-p3-runnable-drills/` and `docs/agent-ops/archive/20261217-p5-integration-spikes/`.

### What this PR delivers

**P3 — every item runnable without the operator gates, executed live** (evidence pack `docs/operations/2026-12-17-g1-evidence/`, raw artifacts committed beside the README):
- **P3-3 drills:** kill −9 mid-recorded-run → valid partial record, truthful `FAILED finalised — the run died before its last word`, exit 1; one flipped signed byte → exit 1, `blobs: content does not hash to its name`; non-cooperating harness → zero mediated tool_call events, the T1 floor stated in the record's own honesty block.
- **P3-4 clean-machine verify:** fresh venv from the built release wheel, `env -i`, PAA_HOME at a nonexistent path (never created) → exit 3 with the honest T1 warnings. Deviation stated: no Docker in this sandbox, so "clean machine" is a wheel-venv + scrubbed env, not a container.
- **Fix-on-touch (Track B §9.1):** the drills caught a live honesty bug — a missing ed25519 backend produced the FALSE refusal "signature does not verify under the declared algorithm" (drill 4's first run, wheel without `[attest]`). Fixed: the refusal names the backend absence, still fail-closed; two tests pin it.
- **P3-5 reviewer sheet** (five questions verbatim, timing instruction) — operator recruits the human.
- **P3-7 ADR-0058**: the nine §11 decisions as the plan's recommended defaults, **Proposed** (owner confirms each).
- P3-1/P3-2/P3-6 documented operator-gated (model key / Docker host) with their instruments named.

**P5-A Factory droid (version-pinned: 1.36.0, linux/x64):** installer downloaded and inspected (never piped to a shell — SHA-verified, fail-closed, lands one file, no profile edits); the wrap proven live T1 (`paa record run -- droid exec` — honest 11-item summary, advisory containment named, unmediated effects visible T1-only); the ACP handshake proven to droid's named auth refusal (`paa acp client -- droid acp`); the T1/T2 capability matrix with evidence; **the DROID adapter registered** (observed/T1, `>=1.36.0,<2.0.0`, `FACTORY_API_KEY` allowlist, bypasses named) + the launcher `evals/harnesses/droid.py` + 8 stub-binary tests.

**P5-B CodeLayer:** the launch-path map (riptide daemon + per-agent mirror plugins), the three wrappers evaluated with coverage tiers, the approval-coexistence question stated precisely, the operator-run continuations. A negative-result deliverable per the plan's own kill criteria — no live session possible in this sandbox, and nothing is fuzzed.

### Local gate
ruff clean · mypy strict clean (269 files) · tests/attest + tests/evals + tests/ci green (498) · conventions 141/141 after the merge re-anchors · status --check green (regen committed) · docs lock green.
