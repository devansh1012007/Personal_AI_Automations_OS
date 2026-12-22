# PR: Interop platform — manifest dispatch, attested sandbox harness, conformance

Branch: `feat/interop-manifest-dispatch-harness-conformance` → `main`

> **CLOSED — merged as PR #70** (merge commit 35783ab6, 2026-12-21T11:36Z).
> Final head ec78ab40, all 10 CI checks green; CI on main post-merge success
> 2026-12-21T11:36:44Z. Residual debt is tracked as the 20261221-completion
> run's C-list C1–C7; operator-gated items unchanged (§10.5 vendor smoke,
> §16.7 live evidence, Droid continuation, ADR-0058 confirmations).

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
  - **§10.3 conformance report artifact** —
    `scripts/harness_conformance_report.py` +
    `docs/agent-ops/reports/harness-conformance-20261221.json` (+ `.md`):
    the machine-readable report the spec asks for — 2 shipped adapters ×
    the twelve-task corpus under the real subprocess sandbox and real
    ledger, every check HELD / BREACHED / NOT_APPLICABLE-with-a-reason, the
    naive harness's missing mediation STATED (never scored as a pass).
    **CONFORMANT.**
  - **§10.4 ADR-0059 routing corpus** — `paa/evals/routing_corpus.py` +
    `evals/routing/routing_corpus.json` (50 labelled subtasks over the
    REAL §5.3 dispatcher: routing correctness, refusal correctness,
    evidence-tier honesty) + `scripts/routing_corpus_eval.py` +
    `docs/agent-ops/reports/routing-corpus-20261221.md` (+ `.json`) +
    the CI-enforcing `tests/agents/test_routing_corpus.py`. **50/50 match.**
  - `scripts/acp_live_smoke.py` + `scripts/acp_stub_agent.py` +
    `docs/agent-ops/reports/acp-live-smoke-20261221.md` — the real `AcpClient`
    against a real agent subprocess under the real `SubprocessSandbox`: real
    stdio JSON-RPC, handshake v1 pin, session lifecycle, streamed updates into
    the sink, teardown ladder returning a `SandboxResult`
    (exit_code=-15, killed_reason='closed'). The smoke also exercises
    §10.5 step 6 over the real wire: one mediated `fs/read_text_file`
    INSIDE the workspace is served, one OUTSIDE the jail is refused with
    the typed `-32602` — both attested by the agent's own streamed
    report, not assumed. **All steps PASS.**
  - Independent fresh-context code review (subagent) found 2 blockers +
    5 highs + 6 minors; every blocker and high is fixed in this PR:
    gate-10 budget-reservation leak (release-on-refusal, with a
    counterweight test that success keeps the reserve held),
    `package_trust` injection seam on the orchestrator (fail-closed
    default documented), ACP `memory_mb` constructor knob (default 2048
    per the recorded OpenCode evidence), an ordering-detecting
    refusal-before-credentials test, byte-accurate encoded-byte caps,
    the ref/metadata digest-identity cross-check, and the
    routing-eval report's audit-claim overclaim.

## Gates at HEAD

- `ruff check src tests` — clean.
- `mypy src` — clean (305 files).
- `pytest tests/models tests/agents tests/storage tests/conventions` — green
  (incl. the 9-test conformance suite and the 4-test routing-corpus suite).
- `scripts/verify_code_map_refs.py` — **did NOT verify at the final head**: 15
  CODE_MAP.md anchors went stale when review-fix insertions shifted lines
  (commit 886cee83 records it; re-run 2026-12-21: "15 broken reference(s)");
  re-pinned in-run by W1-IMPL-01 (8dbe7443; verifier now exits 0).
- Conventions doc-lock tests — green.

## Known deferrals (recorded, not silent)

- Adapters declare text-only v1 (honest capability claims; growth = grow the
  pin test with the conversion code).
- The model-router eval runs ledger-less (crossings honestly flagged
  unaudited); the MODEL_ESCALATED wiring itself is covered by the Wave 4-5
  ledger tests.
- `validate_blocks_for_adapter`/declaration-missing seams are exported but
  reachable only from tests today (fail-closed behavior still fires in
  production paths).
- **§10.5 credential-backed live OpenCode ACP smoke is NOT in this PR.** The
  committed smoke (`scripts/acp_live_smoke.py`) is a real-process,
  real-sandbox run against a scripted stdlib ACP agent — real framing,
  handshake pin, mediation allow/deny, teardown — but it is NOT vendor
  evidence: no pinned OpenCode 1.19.6 binding, no provider credential, no
  real-model behavior. Per spec §10.3/§12.4 it runs in a protected
  self-hosted/manual workflow with an explicitly selected credential; a
  skipped credentialed check is not a live integration pass, and §16.7's
  live evidence remains owed before the platform is called complete.
- §5.3 check-order deviation, documented: the tier/mediation filters (5)
  run before the per-candidate walk's binding gate (4), so a candidate
  failing both refuses `TIER_REFUSED` — deterministic, no-fall-through
  either way (`src/paa/agents/dispatch.py` module docstring).
- T2 evidence is attested from the adapter's ledger wire, not from
  observing the client's own journalling; a host that miswires the
  factory/ledger pair could overstate a tier (`AcpSubagentAdapter`
  docstring names the choice; production wiring pairs them).
- Missing provider usage reads as zero on the legacy `complete()` int
  shape (spec §9.3's "unknown, not zero" is honored on the structured
  path, which carries `usage=None`); the legacy shape is a known fidelity
  limit on the response type.
- The routing corpus's expected values are pinned to the dispatcher's
  documented deterministic behavior, including the most-specific-row
  tie-break and the delegation-shape gates' expressed-authority
  activation; a contract change that moves a tie-break must update the
  corpus WITH the code change (the CI test fails otherwise).
