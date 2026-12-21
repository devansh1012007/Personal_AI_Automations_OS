# PR: Interop platform — manifest dispatch, attested sandbox harness, conformance

Branch: `feat/interop-manifest-dispatch-harness-conformance` → `main`

## What this PR delivers (per wave)

- **Wave 0-1 (recon + ledger/replay/journal core)**: canonical event vocabulary,
  journalled ledger with replay determinism, blob sizing rules, idempotency-key
  semantics; docs locks written with content-verified citations.
- **Wave 2 (dispatch + adapters)**: spec-order §5.3 candidate selection (10
  checks, refusal codes MANIFEST_INCOMPATIBLE / BINDING_UNVERIFIED /
  TIER_REFUSED / MEDIATION_REFUSED), the three adapters (internal, ACP, command)
  with honest tier attestation, task-prompt delivery through the verified
  binding, STARTED rows carrying granted capabilities + delegated write-domain
  digest + manifest digest, exactly one terminal row per invocation.
- **Wave 3 (ledger hardening)**: mixed-traffic flood accounting, no
  double-journal, no lock held across refusals, bearer delivery channel
  deferred; optimizer pass on the verify rescan.
- **Wave 4-5 (routing + observability)**: escalation policy as pure data
  (modality floor, forbidden modes, block-reason list), MODEL_ESCALATED audit
  events with honest unaudited-flagging, provider usage counters.
- **Wave 6 (typed content blocks, spec §9)**: closed per-type block shapes with
  provenance/access vocabularies and per-type bounds; `Message.blocks` with the
  join rule; request-level block caps incl. `MAX_TOTAL_ENCODED_BYTES`;
  `adapter_blocks.py` seam (`AdapterBlockDeclaration`,
  `BlocksUnsupportedError`/`MODALITY_UNSUPPORTED`, `validate_request_blocks`);
  all five adapters declare honest v1 text-only capability and open `complete()`
  with seam validation BEFORE credentials and HTTP;
  `CompletionResponse.output_blocks`/`tool_calls` tails with
  model-generated-only provenance and omit-when-empty serialization; double
  adversarial review (4 P1s + 1 P2, all fixed: re-validating `with_*` builders,
  closed metadata keys + value cap, structured-path pre-credential validation,
  media-only system turn).
- **Wave 7 (conformance + evals, this PR's closing evidence)**:
  - `tests/models/test_provider_conformance.py` — cross-provider parity over
    the §9 seam: wire-identical bodies for blocks vs legacy requests on all
    five adapters, uniform refusal-before-IO (zero transport touches), empty
    output tails, canonical-JSON round trip of blocks-carrying messages.
  - `scripts/routing_eval.py` + `docs/agent-ops/reports/routing-eval-20261221.md`
    (+ `.json`) — deterministic 50-task corpus through the real escalation
    policy: **50/50 expected-vs-actual match**; documents the real rules
    (COMPLEX escalation floor, LOCKDOWN air-gap serves local instead of
    crossing, SIMPLE cannot buy its way up) and the unaudited-escalation
    limitation of the ledger-less eval run.
  - `scripts/acp_live_smoke.py` + `scripts/acp_stub_agent.py` +
    `docs/agent-ops/reports/acp-live-smoke-20261221.md` — the real `AcpClient`
    against a real agent subprocess under the real `SubprocessSandbox`: real
    stdio JSON-RPC, handshake v1 pin, session lifecycle, streamed updates into
    the sink, two turns on one session, teardown ladder returning a
    `SandboxResult` (exit_code=-15, killed_reason='closed'). **All steps PASS.**

## Gates at HEAD

- `ruff check src tests` — clean.
- `mypy src` — clean (304 files).
- `pytest tests/models tests/agents tests/storage tests/conventions` — green
  (incl. the 9-test conformance suite).
- `scripts/verify_code_map_refs.py` — every reference verifies.
- Conventions doc-lock tests — green.

## Known deferrals (recorded, not silent)

- Adapters declare text-only v1 (honest capability claims; growth = grow the
  pin test with the conversion code).
- Routing eval runs ledger-less (crossings honestly flagged unaudited); the
  MODEL_ESCALATED wiring itself is covered by Wave 4-5 tests.
- `validate_blocks_for_adapter`/declaration-missing seams are exported but
  reachable only from tests today (fail-closed behavior still fires in
  production paths).
