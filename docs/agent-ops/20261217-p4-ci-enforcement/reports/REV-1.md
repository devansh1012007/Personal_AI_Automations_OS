# REV-1 — independent review of the P4 work (2026-12-17)

Scope: WS-1..WS-4 diffs, tests, workflows — read as code a hostile PR
author would read them. Method: YAML parse of all three gate files, bash
extraction + execution of every run script (the test_action_steps
discipline extended to the new workflow), the conclusion-mapping matrix
driven end to end, the payload builder executed, the report-side vs
verifier-side vocabularies diffed line by line.

## Verdict: APPROVE WITH CHANGES (2 MAJOR fixed in-campaign, 3 MINOR, 2 NIT)

| Finding | Severity | Disposition |
|---|---|---|
| The probe's `printf | python3 <<'PY'` fed python's program from the heredoc while the pipe fed the same stdin — the artifact index never reached the script, and a present artifact would silently probe `absent-honest` in every real CI run. A gate that always says "no bundle delivered" is a fail-open hole wearing a named-skip costume. | MAJOR | FIXED: the index rides argv (`python3 - "$body" <<'PY'`); pinned by the executed probe matrix (4 tests) that were RED against the pipe form |
| The posting mapped `artifact + skipped` (upstream step failed, verify never ran) to a GREEN check — a red job posting a green required check | MAJOR | FIXED: success ONLY on an explicit success outcome; `artifact/skipped → failure` pinned as its own test row + the job-verdict step mirrors the same rule |
| The probe step asserted red on absent-broken in the review draft tests, but the shipped design reds at the posting/job steps (the probe records the verdict) | MINOR | FIXED in the tests (the step's contract is the output line, not the exit) |
| The stub-curl harness served a fixed response regardless of response.json placement | MINOR | FIXED (response serves from the calls dir) |
| Unused import + import order in the new test module | NIT | FIXED (ruff --fix; ruff clean across src+tests) |
| `test_the_paa_pin_default...` name said "tagged release" while asserting the digest | NIT | FIXED (renamed to immutable-pin; the P4 hardening documented inline) |

## Verified properties (no action)

- YAML validity of all three gate files (parsed, not eyeballed).
- Every run script in the trusted workflow passes `bash -n`; the heredoc
  terminators land at column 0 after YAML dedent (verified by extraction,
  not by reading).
- The payload builder produces valid JSON for all four inputs (executed).
- The report-side (binding_check cmd_check) and verifier-side
  (_expected_head_check) refusal vocabularies agree: the mismatch line,
  the shape line, the no-expectation line — one language, two doors.
- The R-W4-002 residual closure is real: the workflow_run file runs from
  the default branch; the only PR-authored input is the artifact, fetched
  by run id; no `pull_request` event context anywhere in the trusted
  file's live lines.
- Backward compatibility: absent option runs no check row (pinned);
  v4.2.0 remains a valid dispatch pin shape (resolve step unchanged).

## Residuals, disclosed

- The neutral conclusion's treatment by branch protection (does a
  required check with conclusion `neutral` satisfy protection?) is a
  GitHub behavior to verify live after merge — scheduled into the
  post-merge drill; if neutral does NOT satisfy, the fallback is posting
  conclusion `skipped` or `success` with the named-skip title.
- The live tamper drill (plan acceptance line 2) runs after merge.
