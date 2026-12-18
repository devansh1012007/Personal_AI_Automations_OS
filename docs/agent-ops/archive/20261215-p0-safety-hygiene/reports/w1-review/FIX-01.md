# W1-FIX-01 — citation re-anchor repair (T-GATE-1)

Agent: W1-FIX-01 · Wave: 1 · Branch: `ops/20261215-p0-safety-hygiene` (verified) · Commit: `001381e`

## Gate evidence

`/tmp/gate-w1-2-pytest.log` → re-verified locally before the fix:

```
FAILED tests/conventions/test_docs_references.py::test_every_referenced_line_is_not_blank
  docs/Audit/FINDINGS_REGISTER.md:136: 'src/paa/cli/record.py:253-254' — the cited line of src/paa/cli/record.py is blank
```

At HEAD, `src/paa/cli/record.py:253-254` is the blank separator after the `record_run(...)` call (wave 1 shifted lines: `000bff3` inserted the reserved-key refusal +21 lines, `6dfc304` touched the same region).

## What the sentence claims

Register row F-19-04 (line 136) cites `src/paa/cli/record.py:253-254 (`` `e``…` — the cell is stored clipped, per register convention. The canonical finding text (`docs/Audit/agent-19-observability.md:96`, F-19-04 "Location:") shows what the citation pairs with: `src/paa/cli/record.py:137-143 (no reserved-key filter) and src/paa/**recorder**/record.py:249-250 (`` `env.update(dict(child_env) …) ``)` — the caller-allowlist merge that unconditionally wins over the sandbox's safe base env.

## Root cause of the rot (content-first archaeology)

- `env.update` has **never** existed in any committed revision of `src/paa/cli/record.py` (checked `63c5a0e`, `b951f8f`, `5af7ebc`, `5af7ebc~1`): the register row transcribed the module wrong at creation (`cli/` instead of `recorder/`).
- The re-point commit `5af7ebc` ("re-point the citations the P3 wave shifted") moved `249-250 → 253-254` (+4) on the wrong module blindly, perpetuating the rot.
- Wave 1's `000bff3` shift landed the (still wrong) citation on blank lines; the lock caught it exactly as designed.

## Where the content lives at HEAD

`env.update(dict(child_env) …)` now lives in `src/paa/recorder/core.py` (it had already moved out of `recorder/record.py` before wave 1):

```
$ sed -n '292p' src/paa/recorder/core.py
        env.update(dict(child_env) if child_env else {})
```

Non-blank, and it is exactly the quoted statement (`env.update(dict(child_env) …)`).

## Old vs new anchor (one line, `docs/Audit/FINDINGS_REGISTER.md:136`)

- Old: `src/paa/cli/record.py:253-254` (`(`e``…` = `` `env.update(dict(child_env) …) ``) — blank at HEAD; module wrong since row creation.
- New: `src/paa/recorder/core.py:292` — same statement at HEAD.
- The sibling citation on the same line, `src/paa/cli/record.py:137-143`, was left untouched: the lock test passes it (non-blank) and the brief scopes repair to citations the lock actually breaks.

## Sibling sweep

`grep -n "cli/record\.py:[0-9]" docs/Audit/FINDINGS_REGISTER.md` → only line 136. `recorder/record.py` citations (lines 135, 137: F-19-03, F-19-05) are a different file and pass the lock. No other citation in the register cites `cli/record.py` line numbers.

## Verification (verbatim)

```
$ /home/z/my-project/venvs/paa/bin/python -m pytest tests/conventions/test_docs_references.py tests/conventions/test_markdown_links.py -q
...................                                                      [100%]
exit=0
```

19 tests, fully green (summary line suppressed by pytest config; exit code 0). Pre-fix run of `test_docs_references.py` alone reproduced the gate failure verbatim.

## Out-of-scope observations (for a later wave; NOT changed here)

1. The surviving sibling citation `record.py:137-143 (no reserved-key filter)` is semantically stale: at HEAD the env loop (now ~152-172) **has** the reserved-key refusal (`000bff3`), so F-19-04's substance appears FIXED — the row's status (`OPEN`) and that citation should be updated by a status-update pass, which is outside W1-FIX-01's write-set (citation re-anchors only).
2. `docs/Audit/VISION_GAP_REGISTER.md:29` still lists F-19-04 as an open env-downgrade gap (same out-of-scope disposition).

## Commits

- `001381e` — docs(audit): re-anchor the record.py citation the wave-1 insertion shifted (`docs/Audit/FINDINGS_REGISTER.md`, 1 line).
- (this commit) — docs-only: this report + COMMS lines.

COMMS: DONE at `2026-12-15T15:50:14Z` (re-posted as CORRECTION `2026-12-15T15:50:37Z` — first line's timestamp lacked the `[...]` brackets the header format requires; no COMMS lines were edited in place). Last COMMS line read before committing: W1-REV-02 DONE `2026-12-15T15:33:03Z`.
