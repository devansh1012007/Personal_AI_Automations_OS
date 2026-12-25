<!-- GENERATED: docs/Audit/remediation/progress.md is generated from docs/Audit/remediation/findings-ledger.csv by scripts/remediation_progress.py; hand edits are not supported. -->

# Remediation progress

Generated from the findings ledger (`findings-ledger.csv`); hand edits are not supported. The counts below are computed from the ledger, not typed, and the document deliberately carries no generation date — the numbers move when the ledger moves. Regenerate with `python scripts/remediation_progress.py --write`; `--check` fails CI when the committed document drifts from the ledger.

## Current status

| Severity | Total | Fixed | Wontfix-documented | Remaining |
|---|---|---|---|---|
| CRITICAL | 4 | 4 | 0 | 0 |
| HIGH | 69 | 69 | 0 | 0 |
| MEDIUM | 211 | 211 | 0 | 0 |
| LOW | 389 | 379 | 10 | 0 |
| **Total** | **673** | **663** | **10** | **0** |

Every one of the 673 findings carries a terminal status: 663 fixed, 10 wontfix-documented, 0 remaining open.

By status (the ledger's own vocabulary):

| Status | Rows |
|---|---|
| FIXED-ON-TOUCH | 587 |
| FIXED-PR5 | 41 |
| FIXED-P1 | 33 |
| WONTFIX-DOCUMENTED | 10 |
| FIXED-PR234 | 1 |
| REOPENED-FIXED | 1 |

## Deliberate non-fixes (WONTFIX-DOCUMENTED)

The 10 deliberate non-fixes — each closed with its rationale in the ledger row — are (path, current line, the row's title):

```text
src/paa/agents/reasoning.py:435 — WorkerCell fabricates a success result when no sandbox is configured; the `dry_run` flag it emits is consumed nowhere — intentional+documented (in-code warning, dry_run+telemetry; fail-closed flip owned by pipelines/builtin.py)
src/paa/api/app.py:217 — `duplicate` flag is a TOCTOU race and redundant with `record()`'s own dedupe — documented known-limit (app.py:353-365): advisory pre-check under the concurrent window; honest fix needs record()'s incumbent seam (storage/coldlake/signals.py)
src/paa/coder/hooks.py:39 — four declared hook events are never fired anywhere in the codebase — intentional+documented: HookEvent docstring declares the four unwired events so the surface does not churn
src/paa/memory/curator.py:435 — reconcile phase is skipped in dry-run (no preview count) and, as shipped, never does any work in production — documented deviation: retain_only is a write hook (no read-only preview possible); the prod no-op is visible via curator.vector_reconcile_unsupported
src/paa/memory/facts.py:1055 — `search_facts_by_text` binds the raw, unfolded term, so recall differs per substrate with no fold and no recorded limitation — recorded limitation (facts.py:1102-1108): the unfolded raw binding needs a folded search column (schema change, beyond LOW)
src/paa/pipelines/rpc_host.py:936 — replayed `ctx.use_skill` calls execute unconditionally; the transport never applies the classification replay.py says owns them — spec §3.2 by design: use_skill's record lives in the facade's TOOL_CALL_* vocabulary, never the transport's PIPELINE_CALL_* table (documented in three modules, wire stance pinned)
src/paa/storage/relational/schema_sqlite.sql:244 — FTS candidate identity is keyed on the entity table's implicit `rowid`, which SQLite VACUUM may renumber — FTS5 external-content rowid join is the documented sync pattern; VACUUM rowid stability probed empirically (SQLite 3.54.1, all shapes); a real fix needs schema churn beyond LOW
src/paa/storage/vector/qdrant_backend.py:129 — 147,550-556 — `api_key`/`timeout_seconds` parameters are unreachable from configuration, so an auth-requiring Qdrant server cannot be used — documented spec deviation: StorageSettings carries no API-key field by seam design; the direct-construction escape hatch (QdrantVectorStore(url=..., api_key=...)) is documented
tests/attest/conftest.py:14 — conftest-level importorskip hard-crashes when pytest is invoked directly on tests/attest on a minimal install — conftest docstring documents the invocation constraint itself; a crash-free minimal-install story needs a collect_ignore seam coordinated across tests/api + tests/tui
tests/memory/test_dual_vault_p010.py:393 — test deliberately pins an unfixed production bug in `_load_anti_goals` — deliberate characterization pin documented in the test body; the fix lives in src/paa/runtime (outside the batch write-set)
```

## History

The dated sections below are the hand-written campaign record, preserved
verbatim from the file as it stood before generation (issue #93). Each is
dated, and each table is the count as of its own date — a historical
record, not the current count. The current count is the generated one
above; it moves when the ledger moves.

Branch state: main @ bb0be34 (post-pull), fix branch `audit/automated-fixes` @ 1338fb9
(38 commits: 36 fix/test + 2 docs), PR #5 open. Re-validation of 44 pull-affected
findings: 0 fixed upstream, 0 new CRITICAL/HIGH.

### Snapshot 2026-12-08 (the header table of the hand-written file)

| Severity | Total | Fixed | Remaining |
|---|---|---|---|
| CRITICAL | 4 | 4 | 0 |
| HIGH | 69 | 69 | 0 |
| MEDIUM | 211 | 1 | 210 |
| LOW | 389 | 0 | 389 |
| **Total** | **673** | **74** | **599** |

### P1 completion (2026-12-08)

All 33 remaining HIGH findings are fixed (12 workstreams, WS-H1..WS-H12,
one branch each, merged as merge commits preserving per-finding history;
ledger rows annotated FIXED-P1 with the fix commit). The full suite on
merged main: 5773 passed, 245 skipped, 0 failed; coverage 86% (floor 84
in CI). Wave 3 additionally cleared the 11 known pre-existing failures
(evidence chain x4, docs conventions x4 + docssite x2, TUI x1) that
surfaced after the upstream evidence-runtime merge and the audit-docs
corpus. Strict CI now gates every push: lint/type/tests x3 install
shapes, coverage floor, pip-audit, packaging (build + twine), README
status lock, embed-image parity. Deployment (deploy.yml) publishes the
docssite to GitHub Pages on main, and on v* tags: dist + SBOM + GitHub
Release, and GHCR images with pinned-tag parity assertions.

### Track B rule-2 reconciliation (2026-12-17)

Campaign `docs/agent-ops/archive/20261217-trackb-boundary-mediums/` (W0-INV + ledger flip):
all 30 open boundary-module MEDIUMs (sandbox, policy, ledger, attest/verify, recorder —
`effects` had none) — plus the LOW sharing the dryrun site — verified fixed in the live
tree with row-by-row file:line evidence and covering tests (see the campaign's W0-INV
report; fix commits blame-cited per row). Rows flipped to `FIXED-ON-TOUCH` with
`line_after_pull` re-anchored to the handling code's current lines.

| Severity | Total | Fixed | Remaining |
|---|---|---|---|
| CRITICAL | 4 | 4 | 0 |
| HIGH | 69 | 69 | 0 |
| MEDIUM | 211 | 31 | 180 |
| LOW | 389 | 1 | 388 |
| **Total** | **673** | **105** | **568** |

**Boundary MEDIUMs remaining: zero** — the plan §9 rule-2 target, now measured against
live code instead of stale rows. The 180 open MEDIUMs sit outside the security boundary
modules; the 388 open LOWs stay for the P3 themed sweeps / judgement triage.

### P2 wave-1 reconciliation (2026-12-18)

Campaign `docs/agent-ops/archive/20261218-p2m-verify/` (wave 1: storage, tui, coder —
three isolated-worktree subagent verifications, row-by-row evidence in
`reports/W1-*.md`): all 51 open MEDIUM rows in those modules (storage 222-241,
tui 246-262, coder 116-129) verified fixed in the live tree by the earlier P2
wave series (WS-M1 `ff05510`, WS-M2 `036ac0a`, WS-M4 `ec66b76`); every covering
test run and passing; rows flipped to `FIXED-ON-TOUCH`. No production or test
file changed — the reconciliation is the deliverable.

| Severity | Total | Fixed | Remaining |
|---|---|---|---|
| CRITICAL | 4 | 4 | 0 |
| HIGH | 69 | 69 | 0 |
| MEDIUM | 211 | 82 | 129 |
| LOW | 389 | 1 | 388 |
| **Total** | **673** | **156** | **517** |

### P2 waves 2-4 reconciliation (2026-12-18) — MEDIUMs closed

The same campaign continued the sweep: wave 2 (cli 12, pipelines 11, skills 10),
wave 3 (models+memory 15, validation+marketplace 13, agents+improvement 12),
wave 4 (tests 14, chat/evals/thread/acp/api 16, small modules 26) — 129 rows.
All but two verified ALREADY-FIXED live (the WS-M5..M15 series and the recovery
re-applies had closed them; the ledger had not been flipped). The two real gaps:

- **row 88 (agents/reasoning.py):** `StrategicPlanner.plan` read a `_tokens` key
  no provider sets — planning calls were never charged against the context
  budget. Fixed test-first (`bb7d502`, PR audit/p2m-agents-improvement): the
  planner now charges the shared CharEstimator over prompt sent + plan received.
- **four missing covering-test pins** (rows 75, 77, 134's contract statement,
  202) landed on `audit/p2m-small`, plus row 111's door-level pin
  (`audit/p2m-cli`, merged PR #38) and row 149's newest-window pin.

Row 82 (WorkerContextBuilder available-but-unwired) was reopened by issue
#82 and closed `FIXED-ON-TOUCH` by the docs reconciliation (`5a351cc9` +
`b1367045`, branch `fix/82-worker-context-builder`): the module docstring and
the five docs that restated the enforcement claim now say the builder is
available-but-unwired — the worker receives no retrieved-context packet at
all — and a wiring-disclosure test pins the disclosure. The wiring itself
stays deferred to its owners (the `pipelines/builtin.py` execute stage).

| Severity | Total | Fixed | Remaining |
|---|---|---|---|
| CRITICAL | 4 | 4 | 0 |
| HIGH | 69 | 69 | 0 |
| MEDIUM | 211 | 211 | 0 |
| LOW | 389 | 1 | 388 |
| **Total** | **673** | **285** | **388** |

**MEDIUMs remaining: zero.** The open ledger is the 388 LOWs for the P3 themed
sweeps (doc drift, error-message quality, dead code, judgement triage).

### P3 LOW sweep (2026-12-18) — campaign complete

Twelve worktree batches (L01-L12, PRs #42/#43/#44) dispositioned all 388 open
LOW rows: 369 verified fixed live (≈84 covering-test pins added, test-only
commits), 6 REAL fixed in the sweep, 12 `WONTFIX-DOCUMENTED` with rationale
(row 288 carries the `--host-uds` narrowing recipe as backlog). Row-level
disposition: `docs/agent-ops/archive/20261218-p2m-verify/reports/W5-low.md`.

| Severity | Total | Fixed | Remaining |
|---|---|---|---|
| CRITICAL | 4 | 4 | 0 |
| HIGH | 69 | 69 | 0 |
| MEDIUM | 211 | 211 | 0 |
| LOW | 389 | 377 | 0 (12 wontfix-documented) |
| **Total** | **673** | **661** | **0 (12 wontfix-documented)** |

**Every one of the 673 audit findings now carries a terminal status. The
remediation campaign is complete** — the plan's remaining work is operator-gated
by its own rules (G1 real-model run, the P6 pilot, recruitment), not by findings.
