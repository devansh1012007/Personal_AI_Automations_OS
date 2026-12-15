# Work ledger — 20261215-p0-safety-hygiene (orchestrator-owned; source of truth for resume)

## Plan coverage

| Plan item | Summary | Disposition |
|---|---|---|
| P-001 (plan §2 P0-1) | Rotate the chat-exposed PAT | OPERATOR action — deferred to owner, recorded open (cannot be done by agents) |
| P-002 (P0-2) | `.gitignore` patterns (`*.pem`, `*.key`, `credentials*.json`, `id_rsa*`) + untrack `.coverage` | T-102 |
| P-003 (P0-3) | Introduce `uv.lock`; CI installs from it; pip-audit stays | T-202 |
| P-004 (P0-4) | Pin `@anthropic-ai/claude-code` to exact version ≥2 weeks old | T-102 |
| P-005 (P0-5) | F-17-07: reserved-child-env refusal for `paa record run --env` + parity test | T-101 |
| P-006 (P0-6) | Doc truth sweep (dead ref, IN DISCUSSION header, VISION_GAP_REGISTER stale rows) — SPEC 2 flip is D7/owner, NOT executed | T-103 |
| P-007 (P0-7) | Shrink AGENTS.md <40 KB: board → `docs/agent-ops/`, citation re-anchor, PINNED_ANCHORS | T-201 |
| P-008 (P0-8) | Dynamic Garage `rpc_secret` + admin token at test-env startup | T-102 |
| Plan §3–§13 (Phases 1–7) | Out of scope for this run | Deferred to later runs by plan design |

## Tasks

| Task | Plan items | Domain | Class | Root cause (1 line) | Write-set | Contract-set | Env-set | Depends on | Conflicts (C#) | Wave | Agent | Status | Code commits | Report |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| T-000 | — | ops | SURFACE | n/a (registration) | run folder + plan doc + AGENTS.md row | none | none | — | — | 0 | orchestrator | DONE (init commit) | (init) | — |
| T-001 | plan overall | plan-review | SURFACE | plan must be verified vs code before implementation | own report only | none | none | — | — | 0 | W0-REV-PLAN | IN PROGRESS | — | reports/w0-plan-review/W0-REV-PLAN.md |
| T-002 | P-002/3/4/5/8 | hygiene/code | SURFACE | verify each item's existence/root cause/blast radius before edits | own report only | none | none | — | — | 0 | W0-INV-01 | IN PROGRESS | — | reports/w0-investigation/W0-INV-01-hygiene-code.md |
| T-003 | P-006/7 | docs/board | SURFACE | map citation lock + board move blast radius before edits | own report only | none | none | — | — | 0 | W0-INV-02 | IN PROGRESS | — | reports/w0-investigation/W0-INV-02-docs-board.md |
| T-101 | P-005 | cli | SURFACE | `record run --env` lacks the reserved-child-env refusal `observe` has | src/paa/cli/** (record path), tests/** (parity test) | CLI behavior (new refusal) | none | T-002 | C4 (needs investigation) | 1 | W1-IMPL-01 | PENDING | — | reports/w1-impl/W1-IMPL-01-T-101.md |
| T-102 | P-002/4/8 | hygiene | SURFACE | static secrets + unpinned dep + missing ignore patterns | `.gitignore`, `.github/workflows/eval-integration.yml`, `scripts/test-env.sh`, `.coverage` (untrack) | test-env startup behavior | none | T-002 | — | 1 | W1-IMPL-02 | PENDING | — | reports/w1-impl/W1-IMPL-02-T-102.md |
| T-103 | P-006 | docs | SURFACE | stale doc truth (dead ref, stale header, stale rows) | 3 doc files (see brief) | none | none | T-003 | — | 1 | W1-IMPL-03 | PENDING | — | reports/w1-impl/W1-IMPL-03-T-103.md |
| T-201 | P-007 | docs/board | DEEP | AGENTS.md 116 KB carries the board; board must move; citations must re-anchor | `AGENTS.md`, board destination file, `tests/conventions/test_docs_references.py`, citation re-anchors | AGENTS.md line numbers (all citers) | docs-references lock | T-000, T-003, W1 closed | C1/C6 (AGENTS.md) | 2 | W2-IMPL-01 | PENDING | — | reports/w2-impl/W2-IMPL-01-T-201.md |
| T-202 | P-003 | deps/ci | DEEP | no lockfile; CI installs floating ranges | `uv.lock` (new), `pyproject.toml` (if needed), `.github/workflows/ci.yml` (+ deploy.yml if it installs) | CI install steps | none | T-002 | — | 2 | W2-IMPL-02 | PENDING | — | reports/w2-impl/W2-IMPL-02-T-202.md |
| T-REV-N | — | review | — | independent code review of wave N diff | own report only | — | — | wave N impl | — | N | W<N>-REV-01 | PENDING | — | reports/w<N>-review/REV-01.md |
| T-TREV-N | — | review | — | independent test review of wave N | own report only | — | — | wave N impl | — | N | W<N>-TREV-01 | PENDING | — | reports/w<N>-review/TREV-01.md |
| T-IMPR-N | — | improve | — | act on wave N review findings | per triage | — | — | T-REV-N | — | N | W<N>-IMPR-01 | PENDING | — | reports/w<N>-improve/IMPR-01.md |
| T-GATE-N | — | verify | — | full repo gate after wave N | gates/gate-wN-*.md | — | — | wave N close | — | N | orchestrator | PENDING | — | gates/gate-wN-1.md |
| T-MERGE | all P0 | ops | — | PR, merge, post-merge verify, board close-out | SUMMARY.md, board | — | — | all | — | final | orchestrator | PENDING | — | SUMMARY.md |

## Waves

### Wave 0 (investigation + plan review, read-only)
- WAVE_BASE_SHA: (init commit SHA)
- Agents: W0-INV-01, W0-INV-02, W0-REV-PLAN
- Ownership file: n/a (read-only wave; agents write only their own report files)
- Pre-mortem: investigators could mis-scope the citation-lock blast radius (AGENTS.md is cited by line number across in-scope docs) → W0-INV-02 must enumerate citers exhaustively; the plan reviewer may flag P0-3/P0-7 as DEEP (already classified) or find plan-vs-code contradictions → dispositions recorded before Wave 1 dispatch.
- Gate results: n/a (read-only)
- Status: IN PROGRESS

## Deep dives
| Task | Agent | Design approved by | Report | Reviewers |
|---|---|---|---|---|
| T-201 | W2-IMPL-01 | orchestrator (after W0-INV-02 report) | reports/w2-impl/W2-IMPL-01-T-201.md | W2-REV-01 + W2-TREV-01 |
| T-202 | W2-IMPL-02 | orchestrator (after W0-INV-01 report) | reports/w2-impl/W2-IMPL-02-T-202.md | W2-REV-01 + W2-TREV-01 |

## Deferred / open items
- P-001 PAT rotation — operator action; ledger row stays open until the owner confirms rotation.
- D7 SPEC 2 APPROVED-LANDED flip — owner decision; deliberately not executed in T-103.
- CI green-from-lockfile on all three install shapes — verified on GitHub CI post-merge; local gate is the pre-merge authority.

## Out-of-plan discoveries
(recorded as investigators report them)

## Temporary mitigations (user-approved)
none

## Assumptions
see 00-mission.md (A-001..A-004)
