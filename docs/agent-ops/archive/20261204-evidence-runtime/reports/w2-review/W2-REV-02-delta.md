<!-- ORCH-DIGEST:START -->
agent: W2-REV-02 | scope: wave-2 delta review (9 commits) + claims-audit of W2-IMPR-02 | verdict: APPROVE — all code deltas sound; 1 doc MAJOR (c55e1e1 wrong re-anchors) needs a follow-up, no code rework
commits: 69859eb APPROVE | 0bec90b APPROVE | fb88235 APPROVE | 6893bb2 APPROVE | b8d8cf0 APPROVE | 161848b APPROVE | ed72609 APPROVE | 203cb87 APPROVE | c55e1e1 CHANGES (docs-only)
claims: 4 verified of W2-IMPR-02 (E doors untouched+exist, B golden keys, A profile-arm precedence, D 11/11 vectors) | scoped: profiles+MCP-refusal 25 passed; fresh_interpreter+classified 4 passed
confidence: high — load-bearing citations re-read against HEAD; full gate not re-run per orders
<!-- ORCH-DIGEST:END -->

# W2-REV-02 — delta review (read-only)

Fixes the W2-REV-01 findings: R-W2-002 (ceiling unwired 4/5 mints), R-W2-010 (import cycle, BLOCKER),
R-W2-001 (`&>` false negative), W2-TREV-01 §6 P1-1..4. All addressed; one doc commit ships wrong citations.

## 1. 69859eb — profile ceiling at four sibling mints (HIGHEST RISK) → APPROVE

- Complete: grep shows exactly five `CapabilitySet.mint` sites in src — coder `pipeline.py:234`, observe
  `:115`, builtin `:320`, chat `loop.py:463`, improve `:178` — every one mints through
  `compute_grants(<ask>, profile_ceiling)`. R-W2-002's "4/5" closed; no unwrapped mint remains.
- Design conformance (D1.8/D1.9): ceiling is `PROFILE_CAPABILITY_CEILING.get(profile)` with
  `CI_VERIFY_ONLY: frozenset()` (`pipelines/base.py:308`). Facade surface: empty mint → `require()` raises
  wire **−32006** (base.py:278-291); MCP surface stays −32002 via the ceiling branch — per-surface wire code
  matches design Amendment 1 exactly.
- Doors fail CLOSED, verified in diff: chat test asserts `require(THINK)` −32006 **and**
  `agent_ctx.policy_profile is CI_VERIFY_ONLY` (the review's named second half — payload stamp/sensitive gate
  read it); coder/improve assert −32006 on THINK/COMMIT; observe asserts `list(_grants) == []` + THINK
  refused (pin on an already-closed door — passes pre-wiring by design, stated honestly).
- Tighten-only: other profiles/`None` → `.get` is None → `compute_grants` no-ops; both halves tested per door
  (`test_no_profile_keeps_the_full_ask`). Fail-closed construction: profile read from lru-cached settings at
  mint time, no host parameter to forget. NIT: `if profile is not None` guard redundant — harmless.
- [RAN] profiles+MCP-refusal scoped: **25 passed**.

## 2. 0bec90b — `find -delete` + vectorized table → APPROVE

- Not special-casing: row is `(r"\bfind\b.*\s-delete\b")` beside rm — generic shape; read forms carry no
  `-delete`, `-exec rm` hits the rm row; `\s-delete\b` excludes `-nodelete` tokens.
- 11 rows counted in `_READ_ONLY_MUTATION_PATTERNS`; every row's label present among vectors in
  test_policy.py (11/11) — the table comment is now true. Vector asserts STATUS_BLOCKED + exact label through
  the real gate. Refusal-first: fail-before quoted (test ran before the row); live probe three-way consistent.

## 3. fb88235 — import cycle → APPROVE (structural)

- `PolicyProfile` moves to `core/types.py` (leaf), profiles.py re-exports — digests hash the spec, not the
  module path, so byte-identical. agents/base.py drops bottom import + `model_rebuild()`; TYPE_CHECKING keeps
  only `LedgerStore` (class C); `paa.config` classified A with a real conversion proof (Settings re-entry).
- [RAN] `pytest tests/conventions/test_import_conventions.py -k "fresh_interpreter or classified"` →
  **4 passed** — the exact two tests that failed pre-fix. (Full conventions dir >120s; out of budget.)

## 4. 6893bb2 — payload goldens → APPROVE

- Byte-complete golden per profile + totality guard (`set == set(PolicyProfile)`); the 8 keys equal
  `profile_payload` exactly (profiles.py:168-177). Any key add/drop/rename trips the golden — M4 survivor dead.
- Shape per paa-ledger-event? N/A correctly: payload is not stamped into events (digest+name+version only,
  docstring states it) — the golden's job is digest identity, which it does.

## 5. b8d8cf0 — MCP discrimination → APPROVE

- ASK+ci_verify_only refuses because `_policy_ceiling` (server.py:849-851) checks the profile arm **before**
  the LOCKDOWN mode arm — a mode-keyed mutation cannot satisfy the row (ASK never implies LOCKDOWN); the
  −32002 choice matches design Amendment 1. Pairing half delegated to two named existing pins, correctly.

## 6. 203cb87 / 161848b / ed72609 → APPROVE

- 203cb87: sketch's seven comparator rows verbatim (`<=`/`>`/`==` both sides, `>=` boundary); quoted one-arm
  mutations flip exactly one row each. 161848b: generic `(r"&>")` row; comment proves `2>&1` can't match and
  `>&file` hits the generic row — no literal special-case. ed72609: report-print step declares `PAA_HOME` in
  step env — exactly W2-REV-01's DO-NOW item.

## 7. c55e1e1 — citation remap → CHANGES REQUIRED (docs-only)

Claims "re-anchored... content verification (each pinned citation re-read)". Sampled vs HEAD:

- **WRONG — builtin.py 792→884**: sentence cites `ctx.call_agent(WORKER, ..., agent_ctx.child())`; :884 is
  `bypassed_planner=True` inside `submit_plan`. The call is at **:929** (verified verbatim).
- **WRONG — tests/agents/test_orchestrator.py 973-983→979-989**: sentence cites the COMMITTED+VALIDATION_FAILED
  asserts; :979-989 is the fake policy stub. Asserts are at **:997-999**.
- RIGHT: agents/base.py 256-274→265-284 (child() at :267); chat/loop.py:372-384 (build_chat_model, no router)
  verified verbatim.
- **STALE, untouched — reasoning.py:459** (left in prose): at HEAD :459 is a docstring; the workspace consumer
  is **:650**. Worse, F-02-01's mechanism is false at HEAD — metadata is set (reasoning.py:560/:601) and
  `child()` copies metadata (base.py:285-290) — yet the register row still reads OPEN/confirmed. Pre-existing
  staleness (fixed in the fb6796c-era code), but the remap pass drove past it while claiming verification.
- Root cause: the conventions citation lock (11 green) does not scope docs/Audit/ records — "lock green" is
  vacuous for this commit's riskiest files.

Impact: docs-only, no code path affected; the commit message overstates its verification. DO-NOW: re-anchor
:929 and :997-999; re-verify F-02-01 (fixed → resolved with :650/:285 citations); add docs/Audit/ to the
lock's scope or record the exemption.

## 8. Claims-audit — W2-IMPR-02 (4 verified, ≥3 required)

1. **E (doors covered, untouched)**: VERIFIED — four `TestTheProfileCeiling` classes in 69859eb's diff;
   `git diff 69859eb..HEAD` on all four files empty; scoped run green. Quoted fail-before (161848b worktree:
   coder/chat/improve DID NOT RAISE, observe passes by design) matches the code shape.
2. **B (golden, one-failure mutation)**: VERIFIED — golden keys == profile_payload keys; every digest hashes
   this dict, so a single key drop must fail exactly the golden (`1 failed, 20 passed` as quoted).
3. **A (disambiguation discriminates)**: VERIFIED — profile arm precedes mode arm, so ASK+ci_verify_only is
   reachable only through the profile arm; quoted mode-keyed survivor (memory_remember SUCCEEDS) is exactly
   the predicted behavior.
4. **D (11/11 vectors, TDD hole)**: VERIFIED — 11 rows, every label among the vectors; find row generic; the
   quoted fail-before matches the regex semantics.

No claim found false or unsupported. Caveat: "citation lock green" claims are true but the lock's scope
excludes docs/Audit/, where c55e1e1's errors live.

## 9. Verdict & risks

**APPROVE** the delta set for the wave gate; c55e1e1 needs one follow-up docs commit (no code rework, no
full-gate re-run).

Top risks: (1) docs/Audit/ citations untrustworthy until §7's DO-NOW lands; lock scope gap makes future
remaps unverifiable; (2) observe door is a design pin, not a refusal proof — acceptable, honestly documented;
(3) mint-time posture read: a mid-process profile change after facade construction cannot re-tighten an
existing mint — acceptable (settings lru-cached; posture is process-lifetime).

Evidence this session: profiles+MCP-refusal 25 passed; fresh_interpreter+classified 4 passed. Full gate not
re-run per orders.
