# Brief W2-IMPL-04 — ACP transcript digest (adapter side) + T3 command evidence (Task T-204: plan item C5)

## Why
PR #70 Wave-2 named residuals: (a) the ACP adapter hard-codes `transcript_digest=None` — the whole observed session/update stream is unattested while the command adapter already digests its full captured stdout (asymmetry); (b) T3-contained command evidence is not recorded — all command bindings cap at T1 and the adapter rides the non-record one-shot sandbox path, though the recorder machinery (RecorderCore/SandboxSession) exists in the platform; (c) no tests pin the 4000-char preview caps.

## Required reading
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-07-acp-evidence.md` — IN FULL; Option A is the approved design; its §T3 root-cause and design shape are binding
3. `src/paa/agents/acp_adapter.py` (esp. :46-48 honest-None docstring, :98-101 `_MAX_RESULT_CHARS=4000`, :296-317 sink/result), `src/paa/agents/invocation.py:122` (the existing `InvocationResult.transcript_digest` field), `src/paa/agents/command_adapter.py` (:21-40, :91-94, :341-343), `src/paa/thread/harness.py` (:554, :586, :621 T1 caps; the registry's TIER_OVERCLAIM refusal at manifest.py:254-263), `src/paa/recorder/core.py`, `src/paa/thread/engine.py:758-791` (record vs non-record paths; run_segment's record=True branch is the pattern)

## Implementation contract
1. **ACP transcript digest — Option A (binding):** extend the ACP adapter's update sink to feed a running `hashlib.sha256()` with `canonical_json(update_params) + b"\n"` per observed frame in ARRIVAL ORDER, hashing every received `session/update` params object BEFORE shape-filtering (the digest attests the whole observed stream, not just usable text — the collector's tolerance skips malformed updates; the digest must not). Keep today's bounded preview unchanged. `transcript_digest = hasher.hexdigest()` when ≥1 frame observed, else honest-None. O(1) memory (hasher + 4000-char preview — no list growth). Timeout/OUTCOME_UNKNOWN results also carry the digest when frames were observed. The ledger row emission + payload-contract doc is sibling W2-IMPL-03's (orchestrator.py `_emit_child_terminal` + core/types.py) — your adapters fill the field; post a COMMS CONTRACT line with the exact field name (`transcript_digest`) and semantics when landed.
2. **T3 command evidence:** per INV-07's design shape — mirror `run_segment`'s `record=True` branch: give the command adapter a recorder-mediated execution path (or a binding whose `argv_factory` wraps its argv in `paa record run --` — pick the shape INV-07 recommends after reading the code); attest T3 ONLY when the run went through the live SandboxSession + recorder artifacts AND the binding row's cap allows; everything else stays T1. Add the T3-capped verified binding row(s) with integration-proven facts (ADR-0060 rule: "the gate for upgrading a tier is an integration test, not a docstring" — your integration test IS the proof). TIER_OVERCLAIM stays authoritative for overclaims.
3. **Taxonomy reconciliation (policy ruling, ORCH decision D-010):** ADR-0060 is the authority (T3 = inside SandboxSession under the recorder; RecorderCore = T3). The evals vocabulary (`src/paa/evals/harnesses.py:75-81` `EVIDENCE_TIERS=("T1","T2")`, RecorderCore="mediated"=T2) DISAGREES. Do NOT change the evals vocabulary this wave; implement per ADR-0060 and add a note (report + code comment near the evals vocabulary) flagging the drift for a future operator ruling. If you find this reconciliation changes what you can honestly attest, say so in the report rather than guessing.
4. **Pin the preview caps:** add the missing tests for the 4000-char preview cap in both adapters (INV-07 finding: nothing pins them today).

## Tests (fail-first, per INV-07's list)
- Two different update-frame sequences yielding the same final text produce different digests (fails today — always None); zero frames → honest-None; identical replayed sequence → identical digest; 10k tiny updates keep adapter memory flat (no list growth — assert via len-tracking or memory probe as the existing tests do); malformed frames are hashed but not kept; a filled digest reaches InvocationResult and (via W2-IMPL-03's emit) the FINISHED row — coordinate the cross-agent integration test in COMMS if needed, or pin your half (adapter fills field) and leave the row test to T-203.
- T3: a recorder-mediated command run attests T3 with the SandboxSession facts + observe bundle present; a non-record run of the same binding stays T1; a manifest above the binding's cap still refuses TIER_OVERCLAIM; tier honesty regression green.
- Preview caps pinned in both adapters.
- Existing suites stay green: `tests/agents/test_acp_adapter.py`, `tests/agents/test_child_lifecycle.py`, `tests/agents` dispatch tests, `tests/thread` (29 at recon) — record outcomes.

## Ownership
WRITE-SET: `src/paa/agents/acp_adapter.py`, `src/paa/agents/command_adapter.py`, `src/paa/agents/invocation.py` (ONLY if a field/type adjustment is needed — coordinate in COMMS), `src/paa/thread/harness.py` (binding rows), recorder glue if the design requires a seam in `src/paa/recorder/**` or `src/paa/thread/engine.py` (minimal, surgical), `tests/agents/**`, `tests/thread/**`, + your report. FORBIDDEN: `src/paa/agents/orchestrator.py` and `src/paa/core/types.py` (W2-IMPL-03 owns — the emit and contract doc are his), pipelines/**, runtime.py, marketplace/**, CODE_MAP.md.

## Verification
Scoped: `.venv/bin/python -m pytest tests/agents tests/thread tests/acp -q` + ruff + mypy. Record outcomes. No full suite.

## Deliverables
Report `docs/agent-ops/20261221-completion/reports/w2-impl/W2-IMPL-04-T-204.md` (ORCH-DIGEST; long-run test answers; the T3 shape you chose and why). Commits: code then report; trailers Task: T-204, Agent: W2-IMPL-04, Wave: 2. Final message ≤8 lines.
