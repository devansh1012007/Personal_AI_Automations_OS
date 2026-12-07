# PAA Full Repository Audit — Repository Coverage

Measured on the current checkout (clone of `devansh1012007/Personal_AI_Automations_OS`, default branch, 2026-12-03, via `gh repo clone --depth 1`).

## Measured inventory (independently verified)

| Measure | Value |
|---|---|
| Total tracked files (excl. `.git`) | 1,186 |
| First-party source (`src/**.py`) | **255 files, 111,338 LOC** |
| Tests + evals (`tests/**`, `evals/**`) | 309 files, 111,837 LOC (ratio 1.00:1) |
| Documentation (`*.md`) | 559 files, 98,113 LOC |
| Config / infra / deploy / CI | 77+ files (pyproject, Dockerfile ×2, compose ×2, `.github/`, `deploy/`) |
| Largest module | `src/paa/pipelines/` (15 files, 11,578 LOC) |
| Other large modules | `storage/` 15,373 (32 files) · `cli/` 6,205 · `coder/` 7,863 · `tui/` 7,016 · `memory/` 5,873 · `sandbox/` 5,540 |

The user-reported "111K+ LOC" claim is **confirmed**: src is exactly 111,338 LOC (tests roughly double it; docs nearly match it). No vendored/generated trees exist to exclude; the two-package wheel (`paa` + frozen `paa_pipeline`) is deliberate (ADR-0055).

## File ownership (every first-party file assigned)

| Agent | Primary scope | src LOC owned |
|---|---|---|
| 01 architecture | `core/`, `paa_pipeline/`, `__init__`, pyproject, import graph | ~2.4K (+graph over 255) |
| 02 task lifecycle | `thread/`, `agents/`, `effects/`, `cli/thread.py` | 5,962 |
| 03 ledger events | `ledger/{events,store}.py`, `core/types.py` | ~2.8K |
| 04 replay/recovery | `ledger/{replay,recovery}.py`, `pipelines/replay.py`, `memory/tier.py` | ~3.6K |
| 05 mandates/policy | `ledger/mandate.py`, `agents/policy.py`, `coder/permissions.py`, `attest/` | ~4.5K |
| 06 sandbox | `sandbox/` (9 files) + Dockerfile ×2 + compose ×2 + `deploy/` | 5,540 + configs |
| 07 memory | `memory/` (9 files, tier.py secondary to 04) | 5,873 |
| 08 context/tokens | `context/`, `improve/`, `improvement/` | 5,752 |
| 09 relational | `storage/relational/` (12 files incl. 2 SQL schemas) | ~5K |
| 10 vector | `storage/vector/` (5 files), `models/embeddings.py` | ~2.5K |
| 11 graph | `storage/graph/` (4 files) | 1,634 |
| 12 queue/coldlake | `storage/queue/` + `storage/coldlake/` (12 files) | 5,205 |
| 13 models | `models/` (11 files), `coder/model_adapter.py` | 4,559 |
| 14 skills/mcp | `skills/` (11), `mcp/` (4), `marketplace/` (5) | 7,288 |
| 15 pipelines | `pipelines/` (15 files) + `paa_pipeline/` wire parity | 11,578 |
| 16 coder loop | `coder/` (17 files), `cli/coder.py` | 7,863 |
| 17 CLI/API/ACP | `cli/`, `api/`, `acp/`, `docssite/`, daemon | 10,596 |
| 18 chat/TUI | `chat/` (6), `tui/` (18) | 10,439 |
| 19 observability | `observability/`, `observe/`, `recorder/`, `cli/{observe,record}.py` | 5,790 |
| 20 performance | cross-cutting hotspots (24 files primary, 24 supporting) | ~7,900 |
| 21 test quality | `tests/{ledger,core,effects,attest,adversarial,memory,storage,models,runtime,recorder,observe,observability}/` | 60 of 60 files visited |
| 22 CI/deps | `.github/`, pyproject, `tests/{integration,deployment,conventions}/`, Dockerfiles, compose, deploy, examples | 47 files |
| 23 docs hygiene | all 559 `.md` (programmatic triage + ~60 deep reads), `.env.example` | 559 |
| 24 vision/roadmap | VISION, ROADMAP, plans, next-spec, `evals/` + `src/paa/evals/` + `tests/evals/` | 45+ files |
| 25 validation | `validation/` (7), `coder/git_integrity.py`, `attest/verify.py`+`format.py`, `core/json_schema.py` | 20 fully + 14 traced |
| 26 adversarial | cross-cutting scenarios A–O (39 files, ~25,000 LOC) | — |
| 27 challenger | verification pass over all reports vs source; coverage reconciliation | all 255 |

**Explicit citation check (script-verified):** 255/255 first-party source files are explicitly cited by path in at least one agent report. Files listed in no report's "reviewed" section: **none**.

## Dual-reviewed critical paths (independent reviewers)

| Path | Reviewers |
|---|---|
| Ledger store/events/hash chain | 03 + 04 + 26 (+ 09 substrate layer) |
| Replay/recovery | 04 + 20 (cost) + 26 (scenarios A/F/H/K) |
| Mandates/policy gates | 05 + 26 (+ call-site confirmation by 16/17) |
| Sandbox containment | 06 + 26 (+ 16 shell/git tools) |
| Validation/AST/patch | 25 + 26 (scenario J) |
| Memory lifecycle | 07 + 04 (tier replay) + 12 (cold-lake ordering) |
| Queue | 12 + 09 (substrate premise) + 22 (CI gate) + 21 (test side) |
| Vector reconciliation | 10 + 07 (curator) + 20 (cost) |
| Attest/verify evidence | 05 + 19 + 25 + 26 (scenario J) |
| Pipelines runtime | 15 + 03/04 (event mechanics) + 02 (thread integration) |

## Convergent findings (independent discovery — high-confidence signals)

- `COALESCE(text, uuid)` PG break: **07 + 09 + 21** (three agents, two discovered independently)
- Workspace snapshotter never wired: **04 + 21 + 24 + 26** (four agents)
- Boot O(total-ledger) sweep: **04 + 20 + 26**
- Pipeline attempt-counter restart: **03 + 15 + 26** (mechanism refined across all three)
- Critique idempotency suppression: **02 + 15**
- Policy tool-table hole on pipeline door: **05 + 16 + 14**
- Usage-accounting dead end: **13 + 19**
- Redis gate absence: **21 + 22**

## Exclusions and why

- `.git/`, `__pycache__/`, caches: not first-party source.
- No third-party/vendored code exists to exclude; optional extras (`qdrant-client`, `kuzu`, `torch`, `textual`, `fastapi`, `redis`) were not installed in the audit sandbox — backend parity claims against them are marked runtime-unverified where relevant (F-11-05, F-07-01, F-12-02 caveat, F-10 Qdrant threshold parity).
- The project's test suite was **not executed** (2-CPU/4 GB audit box; verification-gate claims were audited statically via CI workflow + pyproject + agent-22's workflow trace).

## Unreviewed areas

None. Every first-party source file is explicitly cited; tests were audited by suite; docs were triaged 100% programmatically with deep reads of every top-level document and all 37 ADRs; CI/deploy/examples were audited by agent-22.

**Remaining runtime-unverified items** (disclosed, not coverage gaps): PostgreSQL behavioral confirmation of two High findings (F-09-01/F-07-01 COALESCE; F-09-03 lock TypeError), live Qdrant score-threshold parity, WSL2 client-death semantics, whether `paa/base_worker:v4.1` and `paa/toolbox:v1` images build. Each is named in its finding's "Missing test" with the exact check to run.
