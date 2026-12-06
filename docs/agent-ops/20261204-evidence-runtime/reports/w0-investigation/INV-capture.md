<!-- ORCH-DIGEST:START -->
agent: W0-INV-capture | domain: capture+verify (P0.1, P0.3) | status: DONE
items: 0 verified EXISTS / 0 ALREADY-FIXED / 0 NOT-REPRODUCIBLE / 2 PARTIAL / 0 MISCLASSIFIED
proposed_tasks: 4 (SURFACE 2, DEEP 2)
top_risks: P0.3 has no distinct exit code for valid-with-warnings vs valid vs policy-rejected (only 0/1/2); P0.1 T2 events lack an explicit request/call id (causal linkage is positional only)
cross_domain_conflicts: INV-harness (P0.2 real-harness adapter is the gate for P0.1's "real harness completes a task" acceptance); INV-cli (exit-code vocabulary + report states are shared surfaces)
out_of_plan_discoveries: 3
confidence: high (every verdict backed by path:line; no pytest run per orders)
last_comms_line_read: 2026-12-04T17:00:35Z
<!-- ORCH-DIGEST:END -->

# Investigation report — W0-INV-capture — P0.1 golden-path capture + P0.3 verifier contract

## 0. Scope and method

Investigating spec items **P0.1** (golden-path run capture) and **P0.3** (verifier contract +
reviewer output) against the mature tree at BASE_SHA 474d4571 on branch
`ops/20261204-evidence-runtime`.

Method: READ-ONLY. `read`, `grep`, `git log`. No pytest, no containers, no network (per brief
§7 and standing order 16). Every claim below is tagged `[VERIFIED path:line]`, `[RAN cmd -> result]`,
`[ASSUMED]`, or `[UNKNOWN]`.

Files read in full: `src/paa/recorder/{record,core,proxy,tools}.py`, `src/paa/observe/observer.py`,
`src/paa/attest/{verify,format,bundle}.py`, `src/paa/cli/{record,attest}.py`,
`docs/interfaces/record-format.md`. Spec sections P0.1/P0.3/§3.1/§4.1–4.2/§6.3 read verbatim.

I did **not** run the recorder/observe/attest suites (brief §6 trap; standing order 16). Test
coverage is established by reading test *names* and assertions, not by executing them; every such
claim is tagged accordingly.

---

## 1. Per plan item

### P0.1 Golden-path run capture

- **Existence verdict:** **PARTIAL.** The whole capture spine exists and is substantial; five of
  the six P0.1 bullets are fully met. Two sub-requirements are partial: (a) an explicit **policy
  digest** as a recorded fact, and (b) **stable sequence identity + causal linkage** for mediated
  T2 events (sequence identity exists via the chain `seq`; *causal linkage* between a `tool_call`
  and its `tool_result` is positional/argv-echo only, with no request/call id journalled).

- **Evidence (per P0.1 bullet):**

  1. *One documented command that starts a real harness under PAA* — **EXISTS.**
     `paa record run -- <harness-cmd>` is the documented front door
     `[VERIFIED docs/interfaces/record-format.md:3-8,16]`, `[VERIFIED README.md:58]`,
     `[VERIFIED src/paa/cli/record.py:82-131]`. The command runs any argv under a
     `SandboxSession` for its whole life `[VERIFIED src/paa/recorder/core.py:251-300]`.

  2. *Run ID, mandate, policy digest, workspace identity, sandbox facts, before/after state
     recorded* — **PARTIAL (policy digest missing).**
     - Run ID: `run_id` in summary + `run_started` event `[VERIFIED src/paa/recorder/record.py:376-386]`.
     - Mandate: `goal` recorded and carried into the attested bundle's mandate section
       `[VERIFIED src/paa/recorder/core.py:468-491]`, `[VERIFIED src/paa/attest/bundle.py:730-745]`.
     - Policy: recorded **verbatim** as a `policy_config` event + `summary.policy`
       `[VERIFIED src/paa/recorder/core.py:235]`, `[VERIFIED src/paa/recorder/record.py:538-567]`.
       **No standalone policy digest field exists** — `[RAN grep -rniE "policy_digest|policy digest|policy_sha" src/paa/recorder src/paa/attest src/paa/observe -> 0 matches]`.
       The policy is tamper-evident *only transitively* (it is inside the hash chain, so the chain
       root covers it); the spec names a policy digest as its own recorded fact.
     - Workspace identity: `workspace` path + `snapshot_before` manifest digest + git head
       `[VERIFIED src/paa/recorder/core.py:237-247]`.
     - Sandbox facts: `child_spawned` (backend, isolation_level, budgets) + `child_exit`
       (memory_enforcement, peak_rss) `[VERIFIED src/paa/recorder/core.py:260-300]`.
     - Before/after state: `snapshot_before`/`snapshot_after` events + the observe bundle
       `[VERIFIED src/paa/recorder/core.py:302-355]`.

  3. *Every mediated tool request and result has stable sequence identity and causal linkage* —
     **PARTIAL.** Each `tool_call`/`tool_result` event carries a stable chain `seq` and `prev`
     `[VERIFIED src/paa/recorder/record.py:111-112,418-468]` — that is stable *sequence identity*
     and order. But the **causal link** between a request and its result is *implicit*: the proxy
     appends `tool_call` then `tool_result` adjacently, and the normalised argv is echoed into the
     `tool_result` so command rows cannot mis-pair across concurrent writers
     `[VERIFIED src/paa/recorder/proxy.py:283-336]`. The harness's JSON-RPC `id` is read in
     `handle_message` `[VERIFIED src/paa/recorder/proxy.py:188,202]` but **not passed into
     `_handle_call`** `[VERIFIED src/paa/recorder/proxy.py:222,275-287]`, so it is never journalled.
     There is no explicit `call_id` / `request_id` field on the events.

  4. *T1 observations kept separate from T2 mediated events* — **EXISTS.** The observe bundle (T1
     floor) is a separate artifact from the `tool_call`/`tool_result` (T2) events; the honesty block
     states the split once `[VERIFIED src/paa/recorder/core.py:88-100,324-367]`; the record "never
     infers a tool call from a file change" `[VERIFIED docs/interfaces/record-format.md:105-108]`.

  5. *Timeouts, signals, crashes, partial records → explicit verifiable terminal/unknown
     classifications* — **EXISTS.** `classify_outcome` maps killed_reason/exit-code to
     `CLEAN_EXIT / ERROR_EXIT / SIGNALLED / TIMED_OUT / RESOURCE_KILLED` with `recoverable=False`
     and `resume="none"` `[VERIFIED src/paa/observe/observer.py:81-225]`; a crashed recorder leaves
     `phase="started"` as the crash marker `[VERIFIED src/paa/recorder/record.py:352-358,636-639]`;
     a torn final line is reported, never dropped `[VERIFIED src/paa/recorder/record.py:214-220]`.

  6. *Existing record format reused and evolved additively* — **EXISTS.** `paa-record/1`,
     additive-only within `/1` `[VERIFIED src/paa/recorder/record.py:86-109]`; the attested bundle
     and observe bundle are reused, not re-invented `[VERIFIED src/paa/recorder/core.py:56-66,423-492]`.

  - **Acceptance (spec P0.1):** "a real harness can complete a repository task" is **gated on
    P0.2** (real-harness adapter — INV-harness domain); the recorder is harness-neutral and will
    run any argv, but no first-party adapter is in this domain. "a non-cooperating harness is
    correctly reported as observed-only" — mechanism EXISTS
    `[VERIFIED src/paa/recorder/core.py:28-38,356-367]`. "killing the harness leaves a verifiable
    crash/outcome record" — mechanism EXISTS (classify_outcome + child_exit + crash marker), but the
    kill-mid-run chaos proof lives in the recorder test suite which I did **not** run
    `[ASSUMED — tests/recorder/test_core.py exists, not executed]`.

- **Root cause chain (the two partials):**
  - *Policy digest:* symptom = no `policy_digest` field; mechanism = the policy is journalled
    verbatim and is covered by the chain root, so a separate digest was never added; origin = the
    format's design folds "what was in force" into the chain rather than emitting a standalone
    digest. Earlier work (C7.3) did not need one because the chain already makes the policy
    tamper-evident. The gap is spec-vocabulary, not integrity.
  - *Causal linkage:* symptom = request/result paired only by adjacency + argv echo; mechanism =
    `_handle_call` receives `params` (name/arguments) and the JSON-RPC `id` is dropped at the
    dispatch boundary; origin = the proxy was built to journal the *effect* (the argv that ran)
    rather than the *transport* (the JSON-RPC id). Adequate for single-writer sequential calls;
    weaker if two requests are ever in flight or a reader wants to join call→result by id.

- **Blast radius (grep counts):**
  - `EVENT_KINDS` — 3 files (`record.py`, `recorder/__init__.py`, +pyc) `[RAN grep -rln -> record.py, __init__.py]`. Adding a kind touches `record.py` only (closed vocabulary is local).
  - `tool_call`/`tool_result` producers/consumers — `recorder/{record,proxy,core}.py`, `improvement/distillation.py`, `acp/client.py` `[RAN grep -rln -> 6 source files]`. A `call_id` field is additive (new optional data key) and would not break the closed *kind* vocabulary; consumers that read `data` keys are tolerant.
  - `RecorderCore` / `.record(` — `recorder/core.py` + 7 unrelated `.record(` matches (memory/chat/mcp/coder/api are different `record` methods) `[RAN grep -rln -> recorder/core.py is the only RecorderCore]`.
  - Attested-bundle command rows read `tool_result` argv only `[VERIFIED src/paa/recorder/core.py:448-462]` — a new `call_id` key is ignored by that path (no change needed).
  - Docs: `record-format.md` event table would gain a row/field note.

- **Fix options:**
  - **Option A (recommended) — additive `call_id` on T2 events + a `policy_digest` summary/event field.**
    (1) In `proxy.handle_message`, thread `request_id` into `_handle_call`; stamp it as `call_id`
    on both the `tool_call` and the `tool_result`/`policy_denied` data (and echo it in the JSON-RPC
    reply). (2) In `RunRecord.create`/summary, add `policy_digest = sha256(canonical_json(policy))`
    and emit it in the `policy_config` event data. Both are *additive* keys inside `/1` (no schema
    bump, no new `EventType`, no migration), honouring A-003.
    Pros: closes both partials with the smallest possible change; no format version bump; fully
    backward-compatible (old records simply lack the keys, readers treat them as optional).
    Cons: touches the hot `proxy.py`/`record.py` files (single-writer: recorder is not a CLI hotspot,
    so low collision risk). Effort: ~1 day incl. tests.
  - **Option B — sequence-pair table.** Add an explicit `call_link` event kind pairing seq N (call)
    to seq M (result). Pros: first-class causal edge. Cons: new `EVENT_KINDS` entry (closed-vocabulary
    change, `/2` territory), heavier, more to verify; rejected — over-engineers a link that
    `call_id` already expresses additively.
  - **Option C — do nothing on causal linkage; document "positional pairing is the contract."**
    Pros: zero code. Cons: leaves the spec bullet unmet and the acceptance reviewer cannot join
    call→result by a stable id across concurrency. Rejected.
  - **Recommended: A.** Why: it is the only option that closes both partials without a format bump
    and keeps the "additive within /1" rule; the policy-digest half is a pure add, the call_id half
    is a pure add.

- **Long-run test:**
  - *Source:* `call_id`/`policy_digest` are pure functions of recorded data — deterministic.
  - *Load (100x / concurrency):* the existing `flock` + tail-verify append path is unchanged; a new
    test should drive 2 concurrent proxies (or interleaved calls) and assert call→result joins by
    `call_id` with zero duplicate effects — the recorder chaos matrix already has the harness
    `[ASSUMED tests/recorder/test_proxy.py]`.
  - *Hostile input:* a tampered `call_id`/`policy_digest` breaks the chain at that line (covered by
    the existing chain tests) `[VERIFIED tests/attest/test_verify.py:171-208 test names]`.
  - *Operability:* `paa record verify` already reports per-check; new fields ride existing checks.
  - *Reversal:* reverting the `call_id` add makes the new join test fail; reverting `policy_digest`
    makes the "policy digest present and matches recomputed" test fail.

- **Classification:** **SURFACE.** Additive data keys on existing events + one summary field; no new
  event kind, no schema/migration, no new module.

- **WRITE-SET:** `src/paa/recorder/proxy.py`, `src/paa/recorder/record.py` (+ tests
  `tests/recorder/test_proxy.py`, `tests/recorder/test_record.py`), `docs/interfaces/record-format.md`.
  **CONTRACT-SET:** `paa-record/1` (additive keys only — no bump). **DEPENDS-ON:** P0.2 real-harness
  adapter (INV-harness) for the live "real harness completes a task" acceptance; the recorder
  mechanism itself is independent. **ENV-SET:** none new.

- **Test plan (must fail before the fix):**
  - boundary: a `tool_call` and its `tool_result` carry the same `call_id` (new test, fails now — no such field).
  - concurrency: two interleaved calls produce two distinct `call_id`s, each result joins the right call.
  - idempotency: re-driven `paa record verify` over a record with the new fields stays green.
  - hostile: flip one byte in a `tool_result` → chain breaks (existing test reused).
  - policy digest: `sha256(canonical_json(summary.policy))` equals the recorded `policy_digest` (new test, fails now).

- **Conflicts/ordering:** shares `record.py`/`proxy.py` with nobody else in this wave (recorder is not
  a hotspot). Must-run-before/after: none. INV-harness owns P0.2 adapters — coordinate the live
  acceptance. No `core/types.py`/`replay.py`/`recovery.py` touch (no new EventType).

- **Acceptance criteria (measurable):**
  1. `grep -E '"call_id"' src/paa/recorder/proxy.py` shows the id stamped on both `tool_call` and `tool_result`/`policy_denied`.
  2. A record summary contains `policy_digest` and `sha256(canonical_json(policy)) == policy_digest` (test green).
  3. A new test joins call→result by `call_id` under 2 concurrent writers with 0 mis-pairs.
  4. `paa record verify` stays exit 0 on a finalised record carrying the new fields; all prior recorder tests still pass.

---

### P0.3 Verifier contract and reviewer output

- **Existence verdict:** **PARTIAL.** The offline, read-only, JSON-emitting, trust-pinned verifier
  exists and is strong. Five of seven P0.3 bullets are fully met. Two are partial: (a) **stable exit
  codes for the four outcome classes** (invalid / valid-with-warnings / valid / policy-rejected) —
  only `0`/`1`/`2` exist, and warnings do **not** change the exit code; there is **no**
  `POLICY_REJECTED` verify state at all. (b) **Exact binding of test records to the same final
  workspace/diff/commit identity** — the verifier checks evidence-blob *existence/hash/index*, and
  (with `--workspace`) the *current checkout* vs the attested manifest, but it does **not**
  cross-check that an embedded observe/test bundle's own manifest equals the diff section's manifest.

- **Evidence (per P0.3 bullet):**

  1. *Read-only verifier with machine-readable JSON* — **EXISTS.** `--json` emits a structured
     verdict `[VERIFIED src/paa/cli/attest.py:314-335]`; `verify_bundle` returns a `VerificationResult`
     of named `CheckResult`s `[VERIFIED src/paa/attest/verify.py:124-157,296-639]`.

  2. *Stable exit codes for invalid, valid-with-warnings, valid, policy-rejected* — **PARTIAL.**
     The CLI uses `0` (ok) / `1` (verify failed or hostile input) / `2` (usage / attest-build / pr
     refused) `[VERIFIED src/paa/cli/attest.py:312,371-372; RAN grep -c "raise typer.Exit" -> 4]`.
     `valid-with-warnings` still exits `0` — `warnings` is a separate tuple that never changes
     `result.ok` `[VERIFIED src/paa/attest/verify.py:600-624,626-639]`. There is **no**
     `POLICY_REJECTED` / `INCOMPLETE` / `UNKNOWN_OUTCOME` verify state (the §6.3 six-state vocabulary
     is not implemented as exit codes or a `state` field). `[RAN grep -rniE "VERIFIED_WITH_WARNINGS|POLICY_REJECTED|UNKNOWN_OUTCOME|INCOMPLETE" src/paa/attest -> 0 matches]`.

  3. *Public key supplied through an explicit trust input or trusted policy file* — **EXISTS.**
     `--trust <base64|keyfile>` `[VERIFIED src/paa/cli/attest.py:285-289]`; `_resolve_trust_key`
     accepts base64 / key file / bare-key file `[VERIFIED src/paa/attest/verify.py:263-293]`; no pin
     ⇒ `self-asserted key`, never `trusted` `[VERIFIED src/paa/attest/verify.py:567-591]`.

  4. *No settings loading, network calls or code execution during offline verification* — **EXISTS.**
     The module docstring states the discipline and the code honours it: verify imports only
     hashing/json/zstandard/format/marketplace-signing; the workspace manifest walk is a *local*
     import inside the optional check `[VERIFIED src/paa/attest/verify.py:1-58,680-687]`. Test
     `test_verify_works_with_no_paa_database_and_creates_none` pins it
     `[VERIFIED tests/attest/test_verify.py:575]`. (Note: `verify_bundle` itself loads no settings;
     the *producer* `build_bundle` does — correct split.)

  5. *Human summary short, consistent, honest about limits* — **EXISTS.** Per-check lines + a
     one-line verdict + warnings (self-asserted key, all-asserted tests, git-unavailable caveat)
     `[VERIFIED src/paa/cli/attest.py:336-369]`, `[VERIFIED src/paa/attest/verify.py:600-624]`.

  6. *Exact binding to repository, commit/HEAD, diff hash and tests where supported* — **PARTIAL.**
     Commit/HEAD: `git_facts.head` in the diff section `[VERIFIED src/paa/attest/bundle.py:363,425-434]`.
     Diff hash: the diff text is inside the `diff` section blob (content-addressed by its sha256)
     `[VERIFIED src/paa/attest/bundle.py:380,744-755]`. Workspace content identity: full manifest
     `[VERIFIED src/paa/attest/bundle.py:750-754]`. **Repository identity (remote URL) is not
     captured** — `[RAN grep -rniE "remote|repository|repo_url|origin" src/paa/attest -> only prose/'not a repository' matches, no remote field]`. **Test-to-diff/commit consistency is not
     enforced** — verify checks evidence rows for hash/index membership
     `[VERIFIED src/paa/attest/verify.py:434-465]` but never compares an embedded observe bundle's
     manifest to the diff section's manifest (spec §4.2 step 4). "where supported" softens this, but
     the relationship *is* provable from the bytes and is not checked.

  7. *Hostile-archive tests (malformed, oversized, decompression bomb, path traversal, symlink,
     duplicate field, invalid UTF-8, algorithm confusion)* — **PARTIAL (2 of 8 not covered).**
     Present: malformed/non-object manifest `[VERIFIED tests/attest/test_verify.py:395]`; oversized +
     decompression bomb `[VERIFIED tests/attest/test_verify.py:514,529]`; duplicate index entry —
     the code detects a repeated `(digest, role)` pair
     `[VERIFIED src/paa/attest/verify.py:413-415]` and `test_an_extra_index_entry_fails:275`
     pins the exact-set check, but a *byte-identical duplicate* row is not pinned by a
     dedicated test `[ASSUMED — not confirmed by name]`;
     invalid UTF-8 / lone surrogate / deep nesting / huge int `[VERIFIED tests/attest/test_verify.py:403,418,443,456]`;
     algorithm confusion (HMAC relabelled ed25519) `[VERIFIED tests/attest/test_verify.py:326,357]`.
     **Not covered by a dedicated test:** *path traversal* and *symlink*. Path traversal is
     *structurally* blocked (digest regex `_HEX64_RE` gates the blob path
     `[VERIFIED src/paa/attest/verify.py:214-217]`) but not pinned by a test; symlink is *bounded*
     (a symlink blob is read then hash-checked, so it fails unless the target matches the digest)
     but `is_file()` follows symlinks `[VERIFIED src/paa/attest/verify.py:218]` and no test pins the
     behaviour. `[RAN grep -rniE "traversal|symlink" tests/attest -> 0 matches]`.

  - **Acceptance (spec P0.3):** "an independent verifier on a clean machine checks a bundle from a
    real run and fails after any signed byte or referenced digest is modified" — mechanism EXISTS and
    is well pinned `[VERIFIED tests/attest/test_verify.py:171-208,614-664]`; the "real run" half is
    gated on P0.1/P0.2 producing a real bundle (cross-domain).

- **Root cause chain (the two partials):**
  - *Exit codes:* symptom = warnings share exit `0` with clean-valid, and no `POLICY_REJECTED` state;
    mechanism = `result.ok = all(checks)` and the CLI exits `0/1` on `ok`; `warnings` is decorative
    to the exit code; origin = the verifier was built as a pure *integrity/origin* checker, and the
    §6.3 six-state *report* vocabulary was left to the (not-yet-built) report layer / GitHub Action
    (INV-cli). The states exist conceptually (warnings list, self-asserted key) but are not projected
    onto a stable exit-code contract.
  - *Test-to-diff binding:* symptom = no cross-check of embedded bundle manifest vs diff manifest;
    mechanism = evidence rows are validated for existence/hash/index only; origin = the format can
    prove the relationship but the verifier does not yet walk into evidence blobs to compare
    manifests (it deliberately treats blobs as opaque bytes for the size bound).

- **Blast radius (grep counts):**
  - `verify_bundle` callers — `attest/{__init__,verify}.py`, `cli/attest.py`, `evals/{runner,scoring}.py` `[RAN grep -rln -> 5 source files]`. Changing the *return shape* (adding a `state`/exit-code mapping) is additive; callers that read `.ok`/`.checks` are unaffected.
  - `VerificationResult` fields consumed in `cli/attest.py` (`.ok`,`.checks`,`.warnings`, counts) `[VERIFIED src/paa/cli/attest.py:314-369]` — additive `state` field is safe.
  - `evals/scoring.py` consumes `verify_bundle(...).ok` `[VERIFIED src/paa/evals/scoring.py]` — an added field does not break it; an exit-code change is CLI-only.
  - Exit-code vocabulary is shared with INV-cli (§6 report states, GitHub Action) — **coordinate**.
  - Hostile tests live in `tests/attest/test_verify.py` (40 tests) `[RAN grep -c -> 40]`.

- **Fix options:**
  - **Option A (recommended) — add a `state` field + stable exit-code map, and a test-to-diff
    consistency check; add the two missing hostile tests.**
    (1) In `verify_bundle`, derive a `state` from the checks + warnings using the §6.3 vocabulary
    (`INVALID` if any integrity check fails; `POLICY_REJECTED` if a policy/denial signal is present;
    `VERIFIED_WITH_WARNINGS` if ok but warnings; `VERIFIED` if ok and no warnings; `INCOMPLETE` /
    `UNKNOWN_OUTCOME` per evidence-completeness). (2) In `cli/attest.py::verify`, map `state` to a
    stable exit code (e.g. 0 VERIFIED, 3 VERIFIED_WITH_WARNINGS, 4 POLICY_REJECTED, 1 INVALID,
    5 INCOMPLETE/UNKNOWN — exact numbers to be pinned with INV-cli). (3) Add a consistency check:
    for each embedded observe/test evidence blob, parse its `manifest`/`git.head` and compare to the
    `diff` section's manifest/head, reporting drift as a failed `consistency` check. (4) Add
    `test_path_traversal_blob_name_is_refused` and `test_symlink_blob_is_hash_bound` to
    `tests/attest/test_verify.py`.
    Pros: closes both partials; the `state`/exit-code projection is exactly what §6.3 and the
    GitHub Action (INV-cli) need; the consistency check makes "test records refer to the same final
    identity" provable. Cons: exit-code numbers are a cross-domain contract (must agree with INV-cli);
    the consistency check adds a bounded parse of evidence blobs (still within `MAX_BLOB_BYTES`).
    Effort: ~1.5 days incl. tests.
  - **Option B — warnings-only exit code, no `POLICY_REJECTED`.** Add a distinct exit for
    valid-with-warnings but leave policy-rejection to the report layer. Pros: smaller. Cons: leaves
    the §6.3 `POLICY_REJECTED` state unimplemented at the verifier boundary; rejected.
  - **Option C — document exit `0/1/2` as the contract and push all six states to the report layer
    (INV-cli).** Pros: zero verifier change. Cons: the spec names the *verifier's* exit codes
    explicitly; pushing them entirely to the report layer leaves the verifier unable to express
    "valid-with-warnings" vs "valid" to CI. Rejected as the sole fix; the `state` field in A is the
    minimal verifier-side enabler.
  - **Recommended: A.** Why: it is the smallest change that makes the verifier express the §6.3
    states and binds tests to the attested identity, while the actual exit-code *numbers* are
    finalised jointly with INV-cli (the shared surface).

- **Long-run test:**
  - *Source:* `state` is a pure function of checks+warnings — deterministic.
  - *Load:* unchanged; verify is single-shot per bundle.
  - *Hostile:* the two new tests (traversal, symlink) + existing bomb/oversized/utf/algorithm tests;
    a tampered evidence-bundle manifest must now fail the new `consistency` check.
  - *Operability:* `paa verify --json` gains `state`; exit code becomes CI-actionable.
  - *Reversal:* reverting the `state`/exit-code map makes the new exit-code test fail; reverting the
    consistency check makes the "test manifest ≠ diff manifest ⇒ fail" test fail.

- **Classification:** **SURFACE.** Additive `state` field + a CLI exit-code map + one bounded
  consistency check + two tests. No format bump, no new module, no migration.

- **WRITE-SET:** `src/paa/attest/verify.py`, `src/paa/cli/attest.py`, `tests/attest/test_verify.py`,
  `tests/attest/test_cli.py`, `docs/interfaces/attested-bundle-spec.md`. **CONTRACT-SET:**
  `paa-attest-bundle/1` (no bump — `state` is a verifier output, not a bundle field); the **exit-code
  vocabulary is shared with INV-cli**. **DEPENDS-ON:** INV-cli (exit-code numbers + §6.3 report
  states + GitHub Action). **ENV-SET:** none new.

- **Test plan (must fail before the fix):**
  - boundary: VERIFIED (clean) → exit 0; VERIFIED_WITH_WARNINGS (all-asserted tests) → distinct non-zero.
  - policy-rejected: a bundle carrying a denial/policy signal → `POLICY_REJECTED` exit (new).
  - consistency: an evidence bundle whose manifest ≠ diff manifest → failed `consistency` check (new).
  - hostile: path-traversal blob name refused; symlink blob hash-bound (new); existing bomb/oversized/utf/algorithm reused.
  - idempotency: verify twice → identical `state`/exit; `test_the_verifier_never_mutates_the_bundle` reused.

- **Conflicts/ordering:** exit-code numbers and §6.3 state names are a **shared contract with
  INV-cli** — must be decided once. `attested-bundle-spec.md` is a hotspot (version-bump discipline);
  no bump needed here but coordinate any doc edit. Must-run-after: P0.1 (so a real bundle exists for
  the end-to-end acceptance).

- **Acceptance criteria (measurable):**
  1. `paa verify --json` output includes a `state` field ∈ the §6.3 vocabulary.
  2. Four distinct exit codes exist for VERIFIED / VERIFIED_WITH_WARNINGS / POLICY_REJECTED / INVALID (test green), agreed with INV-cli.
  3. A tampered evidence-bundle manifest fails a `consistency` check (test green).
  4. `tests/attest/test_verify.py` contains path-traversal and symlink tests, both green.
  5. All 40 existing verify tests still pass; `paa verify` on a clean real-run bundle exits 0.

---

## 2. Duplicates / shared root causes across items

- P0.1's "explicit verifiable terminal/unknown classification" and P0.3's §6.3 state vocabulary are
  the **same vocabulary problem** seen from two sides: the recorder classifies a *run* (CrashClass),
  the verifier classifies a *bundle* (§6.3 states). Neither currently projects onto a single stable
  exit-code/state contract — fix once, reuse in both (P0.1 uses CrashClass internally; P0.3 emits §6.3).
- Both partials are "the mechanism exists, the spec's named fact is not emitted as its own field":
  policy digest (P0.1) and test-to-diff binding (P0.3) are both *derivable from bytes already
  present* but not surfaced as a first-class recorded/checked fact.

## 3. Out-of-plan discoveries (not auto-added to scope)

1. **Prior Audit findings corroborate the exit-code/honesty theme** — `docs/Audit/VISION_GAP_REGISTER.md:29`
   lists F-19-03 ("verify_record ok ignores problems"), F-19-05 ("1 MiB wedge"), F-19-08 (argv
   redaction), F-17-07 (`record run --env` lacks the reserved-key refusal `observe` has). These are
   adjacent to P0.1/P0.3 but are separate defects; I did **not** re-verify them with fresh path:line
   (brief §6 trap) — tagged `[ASSUMED]` for the implementer to confirm. F-17-07 in particular is a
   real capture-hygiene gap (`paa record run --env LD_PRELOAD=…`) that INV-policy/INV-cli may own.
2. `verify_record` (the *record* door) and `verify_bundle` (the *bundle* door) are two verifiers with
   two return shapes; the §6.3 state vocabulary, if added, should be consistent across both.
3. The recorder is harness-neutral; the "real harness" acceptance is entirely P0.2's adapter (INV-harness).

## 4. Assumptions and unknowns

- `[ASSUMED]` The recorder/observe/attest test suites pass on this tree (I did not run them per orders);
  all "test exists" claims are from test *names*/assertions read, not executed.
- `[UNKNOWN]` Whether F-19-03/05/08 are still live (not re-verified).
- `[ASSUMED]` Exit-code numbers for §6.3 states are not yet fixed anywhere; INV-cli will co-own them.
- `[UNKNOWN]` Whether a real-harness adapter (P0.2) is in scope for the pilot (operator-gated, A-002).

## 5. Recommended task breakdown and ordering

1. **T-A (P0.1, SURFACE):** additive `call_id` on T2 events + `policy_digest` summary field + tests + record-format doc. No dependencies.
2. **T-B (P0.3, SURFACE):** `state` field + stable exit-code map (numbers agreed with INV-cli) + test-to-diff `consistency` check + path-traversal/symlink tests + spec doc. Coordinate exit codes with INV-cli; run after T-A for the end-to-end bundle.
3. Coordinate with INV-harness (P0.2) for the live "real harness completes a task / non-cooperating = observed-only / kill = crash record" acceptance — mechanism is done here, the live adapter is theirs.
4. Hand the exit-code + §6.3 state contract to INV-cli (GitHub Action, report states) as the single shared vocabulary.