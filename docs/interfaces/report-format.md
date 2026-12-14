# The report format: `paa-report/1`

**Status:** Landed (wave 3, T-009). **Version:** `paa-report/1`. **Supersedes:** the unversioned `--json` shapes the verify door emitted before wave 3 — which remain, byte-compatible, as additive supersets (see the old-keys pin).

## What it is

`paa-report/1` is the versioned contract for the evidence report the `paa verify` door emits with `--json`: a machine-readable superset of the human output, carrying the §6.2 eleven-item run summary and the §6.3 verdict vocabulary. It is produced by the renderer in `src/paa/report/` and validated by the hand-written schema in `src/paa/report/schema.py` — a validator-subset schema (no `$ref`, deliberately: the repo pins contracts with explicit shapes and golden round-trips, not generated JSON-Schema drafts).

## The shape

| Field | Meaning | Where it is produced |
|---|---|---|
| `report` | the literal version tag `paa-report/1` | `src/paa/report/schema.py` (the tag constant) |
| `items` | the eleven §6.2 summary items, in spec order | `src/paa/report/model.py` (the item model) + `src/paa/report/render.py` |
| verdict/state fields | the §6.3 six-state vocabulary the verifier emits (`EXIT_BY_STATE`, exit codes 0/1/3/4/5/6) | `src/paa/cli/attest.py` (the verify door) |

Old keys of the pre-wave-3 `--json` object are all still present; the contract is additive-only. The pin is `tests/report/test_schema.py` (the old-keys guard) — an old consumer reading the new `--json` keeps working, and the test fails if any legacy key disappears.

## Validation and hostile input

`validate_report` refuses: a wrong or missing version tag, a non-object, missing required fields, and oversized payloads — a structured refusal, never a traceback. The round-trip golden validates a real renderer output end-to-end.

## The human doors

- `paa verify` (human output) renders the 11-item block below the verdict headline (wave 3 move 3, commit `c7bf056`).
- `paa attest pr` builds its Markdown body through the same renderer's Markdown projection; its refusal doors are unchanged and pinned.
- Every untrusted bundle string passes through the console-escape discipline (`src/paa/report/escape.py`) before it reaches a Rich console — `183e891` closed the last raw-print path.

## Honesty rules carried over from the spec

The report does not upgrade absence into failure or failure into success: items whose evidence is absent render as named absences (the same honesty the quality metrics use), and `not_applicable` is a stated vocabulary, never a silent skip. The report tells you what was requested, which policy applied, what was actually witnessed, what remains unknown — and whether the evidence bundle has been altered since it was produced.
