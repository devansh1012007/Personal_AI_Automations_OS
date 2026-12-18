# W2-FIX-01 — citation re-anchor repair (T-GATE-2)

Agent: W2-FIX-01 · Wave: 2 · Branch: `ops/20261215-p0-safety-hygiene` (verified) · Commit: `eb45929`

## Gate evidence (pre-fix, verbatim)

`/home/z/my-project/venvs/paa/bin/python -m pytest tests/conventions/test_docs_references.py -q`:

```
docs/Audit/agent-22-ci-deps.md:167: 'ci.yml:610-668' — the cited line of .github/workflows/ci.yml is blank
docs/Audit/agent-22-ci-deps.md:196: 'ci.yml:610' — the cited line of .github/workflows/ci.yml is blank
docs/Audit/agent-23-docs-hygiene.md:86: 'README.md:50-68' — the cited line of README.md is blank
docs/architecture/overview.md:146: 'README.md:221' — the cited line of README.md is blank
```

Exactly the four W2-IMPL-01 enumerated at `16:20:01Z` (its FINDING predicted the fourth, `architecture/overview.md:146`). 1 failed / 18 passed. Fixes are re-anchors only — every claim's content still exists at HEAD; no sentence needed rewording.

## Shift archaeology (content-first, per the citation doctrine)

- `ci.yml` — wave 2's `a6e86d8` (gate-matrix uv conversion, ci.yml +91/−8) shifted the docker job down by 83 lines (build steps were at `789`/`809` at `a6e86d8^`; `872`/`892` at HEAD).
- `README.md` — the same commit's one prose sentence (the uv.lock paragraph, HEAD :47-48) shifted everything below by exactly +2 (`paa init` 50→52, block fence 68→70, the step-completion lesson 222→224).
- Two of the four (`ci.yml:610-668`, `ci.yml:610`) were **already content-stale before wave 2** (at `a6e86d8^` line 610 is the audit-job comment `# waivers for "probably fine".` — non-blank, so the lock passed them): the audit was cut when ci.yml was shorter (the F-22-08 "wrong without being broken" class). Wave 2's shift landed line 610 on blank and made the rot mechanically visible. The two README citations were content-correct pre-shift; wave 2 broke them mechanically.

## Re-anchors (before → after)

| Doc:line | Finding | Was (blank at HEAD) | Now | Content re-read at HEAD |
|---|---|---|---|---|
| `docs/Audit/agent-22-ci-deps.md:167` | F-22-07 — "CI's only docker invocations are build/run assertions" | `ci.yml:610-668` | `ci.yml:872-930` | :872 `retry docker build -t "$PAA_BASE_IMAGE" -f Dockerfile .`; :930 `docker run --rm "$PAA_EMBED_IMAGE" pip check`. Grep confirms every docker invocation at HEAD (builds :872/:892, runs :902/:917/:922/:930) sits inside this span; :818 is a comment and :848-849 are compose-pin greps, not docker CLI. |
| `docs/Audit/agent-22-ci-deps.md:196` | F-22-09 — "CI builds the runtime image" | `ci.yml:610` | `ci.yml:872` | `retry docker build -t "$PAA_BASE_IMAGE" -f Dockerfile .` — the base/runtime image build. |
| `docs/Audit/agent-23-docs-hygiene.md:86` | F-23-03 — "the README's Quick start itself … uses `paa observe`, `paa record`, `paa attest`, `paa verify`" | `README.md:50-68` | `README.md:52-70` | :52 `paa init …` (block's first command), :70 closing fence; `observe` :59, `record` :60/:62, `attest` :63, `verify` :65 — same anchor semantics as the old one (first command → closing fence), +2. |
| `docs/architecture/overview.md:146` | bare citation backing "`EXECUTION_COMPLETED` fires **per step**, not per task, and is not terminal (ADR-0010)" | `README.md:221` | `README.md:224` | :224 `3. **Step completion vs. task completion (ADR-0010):** EXECUTION_COMPLETED can occur per step and must not be treated as a terminal event for the whole task.` — exact claim. (Old :221 pointed at the "bounded recovery index" lesson even pre-shift — content-stale; now truthful.) |

No `PINNED_ANCHORS` entry covers any of the four (checked `tests/conventions/test_docs_references.py:131-174`), so no test-side change was needed or made.

## Verification (verbatim, post-fix)

```
$ /home/z/my-project/venvs/paa/bin/python -m pytest tests/conventions/test_docs_references.py tests/conventions/test_markdown_links.py
...................                                                      [100%]
19 passed in 3.49s
exit=0
```

```
$ /home/z/my-project/venvs/paa/bin/python -m paa.docssite --check
docs site render gate
  [PASS] defects: none
  [PASS] determinism: 181 pages identical across two renders
  [PASS] citation-links: 4964 links hold
  [PASS] no-prose: layout literals are labels and markup
exit=0
```

## Out-of-scope observations (NOT changed here)

1. The sibling citations on `agent-22-ci-deps.md:196` (`ci.yml:129-145`, `:167-209`, `:237`) still pass the lock: re-read, they land non-blank inside the postgres (:129/:145) and S3 (:167/:209, :237) service regions. Whether they are exactly content-pinned is the F-22-08 blind-spot class, outside this rider's "citations the lock breaks" mandate.
2. W2-IMPL-02's NEED (`16:12:08Z`) on `AGENTS.md:8-11` setup wording remains open and is a recorded ORCH follow-up per W2-IMPL-01's REPLY — untouched here.
3. The tree carried W2-IMPL-01/02's uncommitted COMMS lines (COMMS.md :76-83); rule 8 leaves COMMS commits to ORCH, so both my commits use explicit pathspecs and those lines remain uncommitted, byte-untouched.

## Commits

- `eb45929` — docs(audit): re-anchor citations the wave-2 ci/README shifts moved (3 files, 4 lines: agent-22 ×2, agent-23 ×1, overview ×1).
- (this commit) — docs-only: this report.

COMMS: START + DONE posted via `printf` single-line appends (not committed; ORCH owns COMMS commits). Last COMMS line read before committing: W2-IMPL-01 DONE `2026-12-15T16:20:02Z`.
