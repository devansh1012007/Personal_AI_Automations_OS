# ACP evidence residuals (transcript digest + T3 command evidence) — W0-INV-07 — C5

ORCH-DIGEST:START
status: DONE
task: C5 recon — ACP transcript digest + T3-contained command evidence
confidence: high
files_changed: 1 (this report only)
commits: none — read-only
tests: pytest tests/agents/{test_acp_adapter,test_command_adapter,test_child_lifecycle}.py -> 53 passed; tests/acp/test_client_mediation.py -> 22 passed; tests/thread/test_engine.py -> 29 passed
needs_followup: (a) transcript_digest gap is two-sided (adapters hard-None + terminal-row emitter ignores the field); (b) T3 needs a policy decision (RecorderCore wiring + T3-capped verified binding row) before code; (c) brief's SHA eff14b40 does not exist (real: 4c5b62b0 + 62fdf5a1); (d) no tests pin the 4000-char preview cap in either adapter
contracts_changed: none (report proposes one additive payload key: SUBAGENT_CHILD_FINISHED `transcript_digest?`)
ownership_violations: 0
digest_lines: 18
ORCH-DIGEST:END

## Verification of the claim

- Brief's cited Wave-2 commit `eff14b40` does not exist in this repo. [RAN git rev-parse eff14b40 -> fatal: ambiguous argument] The real Wave-2 adapter footprint: `4c5b62b0` (feat(agents): external invocation adapters (ACP + verified command binding) — acp_adapter.py 502 + command_adapter.py 365 lines, +867) and `62fdf5a1` (orchestrator adapter registry + external child lifecycle journal, +684/-16 in orchestrator.py). [RAN git show --stat 4c5b62b0 / 62fdf5a1 -> files above]
- Claim (a) "ACP transcript digest is deferred to a bounded preview — no full-digest artifact" — VERIFIED at three layers:
  - Adapter: `_MAX_RESULT_CHARS = 4000` caps the streamed-text preview; `result_digest` is sha256 over exactly the kept bytes; `transcript_digest=None` hardcoded [VERIFIED src/paa/agents/acp_adapter.py:98-101, 296-317, 46-48 ("no transcript digest (nothing is attested that was not kept)")]
  - Contract: `InvocationResult.transcript_digest` field exists [VERIFIED src/paa/agents/invocation.py:122]; internal adapter docstring declares it honestly None [VERIFIED src/paa/agents/internal_adapter.py:66-69]
  - Journal: `_emit_child_terminal` writes result/worktree digests, `evidence_tier_achieved`, `bypass_paths`, `usage_note` — never `transcript_digest`; and the payload contract in `paa/core/types.py` documents no such key [VERIFIED src/paa/agents/orchestrator.py:1896-1908; src/paa/core/types.py:458-471]. So even a filled field would not reach the ledger — the gap is two-sided.
- Claim (b) "T3-contained command evidence not recorded (only T1) for the command adapter" — VERIFIED and root-caused (see below): tier is hardcoded `T1` [VERIFIED src/paa/agents/command_adapter.py:344-346], and the execution path (`sandbox.run` one-shot) produces no T3-shaped artifact [VERIFIED src/paa/agents/command_adapter.py:163-174, 36-40 docstring].
- Tier vocabulary: ADR-0060 — T1 observed (manifest facts + worktree diff), T2 mediated (permission asks/file reads crossed ACP/record-proxy boundary, journalled), T3 contained ("the run executed inside `SandboxSession` under the recorder") [VERIFIED docs/adr/0060-external-harness-boundary-honesty.md:6-9].
- Scoped tests, all green at this checkout: [RAN .venv/bin/python -m pytest tests/agents/test_acp_adapter.py tests/agents/test_command_adapter.py tests/agents/test_child_lifecycle.py -> 53 passed in 1.62s]; [RAN pytest tests/acp/test_client_mediation.py -> 22 passed in 5.59s]; [RAN pytest tests/thread/test_engine.py -> 29 passed in 4.39s].
- NOT verified: live ACP/OpenCode behavior (no service containers this session); the interop spec's §5.2 was checked textually only (no ACP wire run). The harness-conformance reports of 2026-12-21 were not re-run.

## Root cause / design

### 1. ACP transcript digest

What the bounded preview holds today: `_text_collector`'s sink keeps only string `update.content.text` chunks, capped at 4000 chars, malformed updates skipped [VERIFIED src/paa/agents/acp_adapter.py:497-520]; the ACP client deliberately does NOT journal the streamed transcript — "observing a harness's full flight is the recorder's job (C7.3); this adapter journals the *boundary*" [VERIFIED src/paa/acp/client.py:29-37; docs/adr/0053-acp-v1-minimal.md:110-112]. The client journals the mediation boundary as `TOOL_CALL_PROPOSED → DENIED/COMPLETED` rows via `LedgerToolJournal.before/after/denied` (ADR-0046 family) [VERIFIED src/paa/acp/client.py:588-620, 641-660; tests/acp/test_client_mediation.py:190-259].

Design options for a full transcript digest:

- **Option A (recommended): streaming digest, no retention.** Extend the update sink to feed a running `hashlib.sha256()` with `canonical_json(update_params)` + b"\n" per observed frame (arrival order), while keeping today's bounded preview unchanged. `transcript_digest = hasher.hexdigest()` when ≥1 frame was observed, else honest-None. Add the additive payload key `transcript_digest?` to the SUBAGENT_CHILD_FINISHED contract (`_emit_child_terminal` + `paa/core/types.py` doc block). Properties: O(1) memory (hasher + 4000-char preview), no new storage, no retention policy question, replay-safe (additive key; the replay fold treats SUBAGENT_CHILD_* as no-phase-change payload-only rows, so no fold change) [VERIFIED src/paa/ledger/replay.py:555-565], idempotency key unchanged (terminal discriminator is child+fate). Privacy: raw frames never persisted — only the 64-hex digest, satisfying master spec §4.2 ("Do not include secrets, raw credentials, or private model prompts that are outside the evidence contract") and ADR-0053's boundary accountability. Design note to decide explicitly: hash every received `session/update` params object BEFORE shape-filtering, so the digest attests the whole observed stream, not just usable text (the current collector's tolerance skips malformed updates; the digest should not).
- **Option B (rejected): persist the full transcript (cold-lake CAS artifact or bundle blob).** The machinery exists (`storage/coldlake/artifacts.py` ArtifactArchive + CAS; the recorder's run_dir) but it (i) contradicts the ACP client's stated privacy boundary and §4.2, (ii) imports D3/§6.2 retention/compaction obligations, (iii) turns a hostile child's unbounded update stream into a storage DoS unless capped, and (iv) duplicates the recorder's job (C7.3). If a future wave wants full-flight artifacts, that is a recorder/E-list feature, not C5.
- **Option C (rejected): per-update ledger rows.** Unbounded row growth per invocation (a child streaming millions of updates bloats the chain), violates the one-terminal-row-per-child shape, and journals raw prompt content the boundary deliberately excludes.

Size bounds under Option A: update frames are unbounded in count but bounded in memory (streaming hash); the preview stays 4000 chars; the terminal row grows by one 64-char key. Note the honest asymmetry to document: the command adapter already digests the FULL captured stdout (sandbox-capped at `max_capture_bytes`) [VERIFIED src/paa/agents/command_adapter.py:91-94, 341-343; src/paa/sandbox/subprocess_backend.py:412-416], while ACP digests only the 4000-char kept preview — Option A closes exactly that asymmetry (digest over full observed stream, keep bounded preview for the row).

### 2. T3-contained command evidence

Root cause of "T1 only" — two independent blockers, both structural, so the omission is honest, not accidental:

1. **Execution-path blocker.** The command adapter runs the child via the one-shot `sandbox.run(SandboxSpec)` — the thread engine's *non-record* path ("the plainly contained story: jailed cwd, allowlisted env, wall clock, memory ceiling — and no evidence beyond the packet, the ledger and the stdout relayed after the fact") [VERIFIED src/paa/agents/command_adapter.py:21-40; src/paa/thread/engine.py:778-791]. T3 per ADR-0060 requires "inside `SandboxSession` under the recorder". The machinery to do a T3-shaped run EXISTS in the platform — `RecorderCore.record()` opens a live `SandboxSession`, hash-chained flight record, manifest/git snapshots before/after, observe bundle, proxy door — reachable today via `paa thread run --record` [VERIFIED src/paa/recorder/core.py:1-38; src/paa/thread/engine.py:758-776; src/paa/cli/thread.py:13-16] — but the command adapter does not route through it, and the one-shot `run` path has no session object and no recorder seam. **So: T3 is reachable in the platform, not wired into the command adapter path** — "not reachable through this adapter's current code, not 'reachable but unrecorded'".
2. **Registry blocker.** Even a wired adapter could not attest T3 for any shipped binding: all three built-in command bindings hard-declare `evidence_tier_cap="T1"` [VERIFIED src/paa/thread/harness.py:554, 586, 621], and the manifest registry refuses a manifest above the binding's cap with `TIER_OVERCLAIM` [VERIFIED src/paa/agents/manifest.py:254-263]. Per ADR-0060, "the gate for upgrading a tier is an integration test, not a docstring" — a T3 command binding needs a new verified row whose facts were integration-proven.

What a T3 claim would require as evidence: sandbox mediation proof (the SandboxSession's own facts — backend, isolation level, pid, whole-tree kill), a command journal (argv + env allowlist released + exit fate — partially present in the child lifecycle rows today), and process-tree evidence (RecorderCore's flight record + observe bundle, with the honesty block distinguishing witnessed/proxy-mediated command rows from observed ones). Design shape: mirror `run_segment`'s `record=True` branch — the adapter gains a recorder-mediated execution path (or a binding whose `argv_factory` wraps its argv in `paa record run --`), attests `T3` only when the run went through the live session + recorder artifacts and the manifest/binding caps allow; everything else stays T1. Open policy question for the implementer: ADR-0060's T3 (SandboxSession under recorder) vs the eval vocabulary's T2 (RecorderCore = "mediated", `EVIDENCE_TIERS=("T1","T2")` [VERIFIED src/paa/evals/harnesses.py:75-81]) — the two taxonomies disagree about where RecorderCore sits; the C5 implementer should reconcile with ADR-0060 as the authority (T3) and note the eval-side exception, or get an operator ruling.

### 3. Blast radius, write-sets, fail-first tests

Fix 1 (ACP transcript digest) — write-set:
- `src/paa/agents/acp_adapter.py` (sink → dual hash+preview; result construction) — `transcript_digest` refs: 4 in src, 0 in tests [RAN rg -c transcript_digest]
- `src/paa/agents/orchestrator.py:1896-1908` (`_emit_child_terminal` — 5 refs, 4 call sites) — HOTSPOT file (single writer per wave, 00-mission)
- `src/paa/core/types.py` payload-contract doc (additive key; 9 SUBAGENT_CHILD mentions)
- `docs/agent-ops/CODE_MAP.md` orchestrator row re-pin (its `:1841`/`:1618` anchors shift; `scripts/verify_code_map_refs.py` + tests/conventions lock)
- Tests: `tests/agents/test_acp_adapter.py` (538 lines), `tests/agents/test_child_lifecycle.py` (21 SUBAGENT_CHILD refs)
Fail-first: (1) two different update-frame sequences yielding the same final text produce different digests — fails today (always None); (2) zero frames → honest-None and the terminal row omits the key; (3) a filled transcript_digest reaches the FINISHED row payload (journal contract); (4) identical replayed frame sequence → identical digest; (5) hostile: 10k tiny updates keep adapter memory flat (no list growth) and malformed frames are hashed but not kept.

Fix 2 (T3 command evidence) — write-set:
- `src/paa/agents/command_adapter.py` (recorder-mediated path + tier computation from artifacts)
- `src/paa/agents/orchestrator.py` `_build_adapter_registry` (wire the recorder seam / home)
- `src/paa/thread/harness.py` (verified T3-capped binding row — operator-gated fact per ADR-0060 §5; existing rows at :554/:586/:621 stay T1)
- Tests: `tests/agents/test_command_adapter.py`, `tests/agents/test_child_lifecycle.py`, `tests/thread/test_harness_rows.py`
Fail-first: (1) a recorder-mediated run attests T3 and the terminal row carries the session/flight-record/bundle evidence fields — unconstructible today; (2) the same binding without the recorder seam stays T1 (tier honesty regression); (3) a manifest above the binding cap still refuses TIER_OVERCLAIM; (4) recorder artifacts land in the run dir and the terminal row cites them by digest.

## Changes / findings

None — read-only investigator; no source edits, no commits. All findings above. Key facts for the W2 implementer: the transcript-digest gap is two-sided (adapter + terminal-row emitter), and the T3 residual needs a policy decision (recorder wiring + a T3-capped verified binding row) before any code.

## Long-run test (Source/Load/Hostile/Operability/Reversal)

- Source: who computes the digest — the adapter (Option A) over the stream it observes; the ledger stores only hex. No new trust source; binding facts remain registry-verified.
- Load (100x, concurrency, partial failure): streaming hash is O(1) memory per invocation; concurrent children each own a hasher; a child dying mid-stream still yields the digest of the frames actually observed (partial-failure honest), timeout path included — but decide whether OUTCOME_UNKNOWN/TIMEOUT rows also carry the digest (recommend: yes when frames were observed; the row already carries result_digest conditionally).
- Hostile input: unbounded update count/size (memory flat); malformed frames (hashed, not kept — deliberate); injected content never persisted raw (§4.2); oversized detail strings still bounded at 300.
- Operability: additive payload key — old ledger rows replay unchanged (no-phase-change fold); `paa verify`/bundle unaffected; rollback = revert commit, rows written with the key remain readable without it (forward-compat tolerant parse precedent: `_persisted_dispatch_mandate`).
- Reversal: reverting Fix 1 fails the "digest reaches the FINISHED row" test and the two-streams-different-digest test; reverting Fix 2 fails the T3-attestation and tier-honesty regression tests.

## Out-of-scope findings

- The brief's commit SHA `eff14b40` is wrong (no such SHA; real wave-2 commits `4c5b62b0` + `62fdf5a1`) — posted as COMMS FINDING.
- Neither adapter has a test pinning the 4000-char preview cap (`_MAX_RESULT_CHARS`: acp_adapter 4 refs, command_adapter 2 refs; no truncation test in either suite) [RAN rg -n "4000|truncat|cap" tests/agents/test_{acp,command}_adapter.py -> no preview-cap hit] — the implementer should add one alongside C5 work.
- Tier-taxonomy drift: ADR-0060 places RecorderCore-mediated runs at T3 while the eval harness vocabulary caps at T2 for the same RecorderCore wrapper [VERIFIED src/paa/evals/harnesses.py:75-81 vs docs/adr/0060:9] — needs a one-line ADR/evals reconciliation when C5 lands.
- COMMS read points honoured: read at start (last line read: W0-INV-04 START @ 2026-12-21T13:14:12Z) and again before finishing (no new agent-relevant lines beyond own posts).
