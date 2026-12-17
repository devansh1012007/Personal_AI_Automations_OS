# G1 evidence pack — the P3 runnable subset (2026-12-17)

Phase 3 of the adopted plan (`docs/plans/2026-12-15-paa-next-phases.md` §5)
is *operator-gated by design*: P3-1/P3-2 need a working model key (the G1
403 history stands; no key exists in this sandbox) and P3-6 needs a Docker
host (this sandbox has none). What this pack carries is every P3 item that
**is** runnable without those gates, executed live on 2026-12-17, plus the
prepared instruments for the operator's gated items. Each drill's raw
artifacts sit next to this README; every command is the exact one that ran.

## The drills (P3-3, live)

| Drill | Plan line | Command | Outcome (observed, not asserted) |
|---|---|---|---|
| **kill −9 mid-run** | P3-3 bullet 1 | `paa record run --workspace <ws> --goal "drill: kill -9 mid-run" -- sleep 60`, then `pkill -9 -f "paa record run"` at ~8 s | `paa record verify` → chain ok / sequence ok / torn tail ok, **FAILED finalised — "the run died before its last word (phase=started is the crash marker)"**, exit 1. A valid partial record with a truthful outcome: the honesty block, chain and crash marker all survived the kill. Artifacts: `drill1-killed-run-record.json[l]`, `drill1-verify-output.txt` |
| **one flipped signed byte** | P3-3 bullet 2 | build a valid bundle in a git workspace; flip one byte at the middle of a section blob; `paa verify bundle-tampered` | exit 1, `✗ blobs: section:diff: content does not hash to its name` — the named door, not a traceback. Artifact: `drill2-verify-output.txt` |
| **non-cooperating harness** | P3-3 bullet 3 | `paa record run -- bash -c 'echo i-am-not-mcp; sleep 1' --no-attest` | run completes, phase=final; the chain carries **zero** tool_call events; the record's honesty block states the mediated/T2 surface vs the T1 floor verbatim; the observe bundle (T1) is the only witness. Labelled T1, never fully mediated — by construction, not by claim. Artifact: `drill3-non-cooperating-record.json` |
| **clean-machine verify** | P3-4 | `python -m build --wheel`; fresh venv; `pip install "paa[attest] @ file:///<wheel>"`; `env -i` with `PAA_HOME` pointing at a **nonexistent** path; `paa verify bundle` | exit 3 (VERIFIED_WITH_WARNINGS — the T1-only + empty-diff warnings, the honest grade), the nonexistent `PAA_HOME` was never created: the verifier read the bundle and nothing else. **Deviation stated:** "container or VM" is the plan's words; this sandbox has no Docker, so the clean machine is a fresh venv from the built release wheel with a scrubbed environment — same claim shape (no PAA settings, no network use, no model), weaker isolation boundary. Artifact: `drill4-clean-machine-verify.txt` |

**A fix-on-touch finding the drills surfaced (Track B, fixed in this campaign):**
the first clean-machine run (wheel *without* the `[attest]` extra) produced
`signature does not verify under the declared algorithm (ed25519)` — a false
statement: the signature does verify; the *backend* was absent. The verifier
now names the backend absence ("the ed25519 signing backend is unavailable …
the signature cannot be checked on this machine — refuse, never guess"),
still fail-closed, pinned by `tests/attest/test_verify.py::
TestTheMissingBackendRefusal`. The plan's own rule (§9.1) made this
fix-on-touch: the drills ran through `paa verify`.

## The operator-gated items (prepared, not run)

- **P3-1 / P3-2** (the real G1 run + golden path): the run book is
  `docs/operations/2026-11-09-next-spec/g1-decision.md`; the adapter is the
  claude-code one (`paa` harness registry); the blocker is the model key —
  a 403 on paid models is the recorded history. Everything the drills prove
  above (kill survival, tamper refusal, T1 honesty, clean-machine verify) is
  machinery this run will reuse; nothing else in this repo blocks it.
- **P3-5 reviewer test**: the sheet is ready —
  `reviewer-sheet.md` beside this README (the five questions, verbatim from
  the plan, with the timing instruction). Needs one human who did not run
  the task; the operator recruits them.
- **P3-6 live-server pass**: `scripts/live_server_pass.py` exists and is
  documented (usage: on the Docker host, after `cp .env.example .env` filled
  in and `docker compose up -d --build`). This sandbox has no Docker host —
  operator-run, one command, the report files itself.
- **P3-7 the nine §11 decisions**: proposed as
  `docs/adr/0058-p3-section11-recommended-defaults.md` — the plan's
  recommended defaults recorded as an ADR **proposal**, each line marked
  "owner confirms"; they are hypotheses, not decisions, until the operator
  says so.

## What this pack closes and what it cannot

The plan's §10 boxes 1–10 close only with the real run; this pack closes
none of them and does not claim to. What it proves is the P3-3/P3-4 drill
floor: the recorder survives a kill truthfully, the tamper matrix refuses
by name, a non-cooperating harness is T1-never-mediated, and a
release-wheel verifier on a scrubbed machine verifies a bundle without
touching anything else. Those are the floors the real run will stand on.
