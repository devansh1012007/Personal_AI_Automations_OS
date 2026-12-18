# Brief — W4-IMPL-02 — T-011: the fail-closed GitHub Action (P1.1)

Repo: `/home/z/my-project/Personal_AI_Automations_OS` · Branch: `evrt/w4-review-ci` (verify with `git branch --show-current` before every commit; never switch) · Venv: `.venv/bin/python` · Campaign: `docs/agent-ops/archive/20261204-evidence-runtime/`

## 1. Mission (the why)

NEW_PRODUCT_SPEC.md P1.1 [284-292, verbatim]: *"Verify uploaded bundle using a pinned PAA version or digest. / Support explicit repository trust configuration. / Check repository and commit binding. / Render a concise PR comment/check summary. / Fail closed for required policy/evidence conditions. / No automatic merge/deploy. / Test malicious artifacts and fork PRs."*

Today the only "Action" is a commented template at `docs/interfaces/attested-bundle-spec.md:206-230` — unpinned install, no reusable `action.yml`, no repo/commit binding, no PR summary, no fork-PR surface. You build the real composite action + a thin workflow + local tests. Failure looks like: any path where a tampered, missing, or foreign bundle can produce a green CI step, or any merge/deploy capability in the action.

You work alongside W4-IMPL-01 (T-010, the review stage). It solely owns `src/paa/cli/main.py`, `src/paa/cli/observe.py`, `src/paa/review/`, `tests/review/`, and all W4 source-citation remaps — READ-ONLY for you.

## 2. ORCH decision A-009 (binding): head binding is report-side this wave

W0R-INV-cli §1.5 point 3 offers two shapes: a verifier-side `paa verify --expect-head <sha>` door (tamper-resistant, but it would edit `src/paa/cli/attest.py` and shift the citation mass) vs the Action comparing the report's diff identity against the CI event's head. **Decision: report-side this wave.** You make ZERO source edits (`src/**` is read-only for you), so no citation remap and no file conflict. The comparison logic lives in a small, locally unit-testable script inside your action directory; the bundle's signature protects the head value; the Action fails closed on mismatch/missing. Record in your report that a verifier-side `--expect-head` additive option is the designated follow-up (it is backward-compatible when it lands).

## 3. Required reading (in this order)

1. `docs/agent-ops/archive/20261204-evidence-runtime/templates/STANDING-ORDERS.md`.
2. `docs/agent-ops/archive/20261204-evidence-runtime/00-mission.md` (hotspots, A-001..A-009).
3. `reports/w0r-investigation/W0R-INV-cli.md` §1.5 (lines ~127-144) — the verified gap analysis you implement. Key facts (re-verify what you build on):
   - `.github/` has exactly `workflows/ci.yml` (6 jobs, triggers push/pull_request/workflow_dispatch, top-level `permissions: contents: read`, **no `pull_request_target` anywhere**) and `deploy.yml`.
   - The exit contract you consume: `EXIT_BY_STATE = {VERIFIED:0, VERIFIED_WITH_WARNINGS:3, POLICY_REJECTED:4, INVALID:1, INCOMPLETE:5, UNKNOWN_OUTCOME:6}` at `src/paa/cli/attest.py:52-59`; `VERIFIED_WITH_WARNINGS` is deliberately non-zero so a T1-only bundle cannot read green to CI. **Consume the `paa verify` door only — NEVER `paa record verify`** (its exits are 0/1/2, no §6.3 contract, `record.py:267-341`).
   - Verifier hostile posture you rely on: bounded reads (`MAX_BLOB_BYTES` 64 MiB, `MAX_MANIFEST_DEPTH` 64, verify.py:118-124), never executes bundle content (verify.py:362-364), hostile-input exit 1 (attest.py:366-385). The verifier posts nothing — your action owns any summary writing.
   - Trust: no repo-level trust config exists (`config.py` has no trust/signer keys); trust today is a per-invocation `--trust` key pin [attest.py:351-355]. Your action exposes explicit trust inputs; do not pretend to enforce a policy file that doesn't exist (T-013 is W5).
4. `docs/interfaces/report-format.md` + `src/paa/report/schema.py` — the `paa-report/1` shape your action parses (`report` tag, `items`, state/exit fields). The JSON door is `paa verify <bundle> --json`.
5. `docs/interfaces/attested-bundle-spec.md` — you REPLACE the commented template section (~206-230) with the real Action reference (the doc's exit-code table from W1R stays).
6. `.github/workflows/ci.yml` — the house workflow conventions (pinned actions by digest where present, permissions shape, naming).
7. `docs/agent-ops/archive/20261204-evidence-runtime/templates/report-implementation.md` — your report template.

## 4. Ownership

WRITE-SET (may edit):
- `.github/actions/paa-verify/action.yml` — NEW composite action (+ any helper scripts/`README` inside that directory).
- `.github/workflows/bundle-verify.yml` — NEW thin workflow (name it as you see fit; `pull_request` + `workflow_dispatch` triggers ONLY).
- `docs/interfaces/attested-bundle-spec.md` — replace the template section with the real Action doc.
- `tests/ci/` — NEW test package (workflow-shape lint + binding-script unit tests + malicious-report classes).
- `docs/modules/ci.md` or similar new module doc if the docssite corpus needs it (check `src/paa/docsgraph.py` scope rules first; a new doc under `docs/modules/` enters the citation lock — only add citations that resolve).

READ-ONLY: everything else. FORBIDDEN: `src/**` (all of it — A-009), `pyproject.toml`, `README.md` (status block is W4-IMPL-01's), `.github/workflows/ci.yml` and `deploy.yml` (read for conventions; edit only if a change is strictly required and then post `NEED` first — expected: not needed).

## 5. Deliverables

### The composite action `.github/actions/paa-verify/`
- Inputs (explicit, all fail-closed defaults): bundle path; signer trust material (base64 public key input mirroring the documented `ATTEST_SIGNER_PUBLIC_KEY_B64` naming; passed to `paa verify --trust`); **pinned PAA install** (input naming a version/digest/ref — P1.1 bullet 1; the action installs that exact pin before verifying; document the trust tradeoff of a mutable-ref default and default to a tagged version, not `main`); expected head sha (optional input wired from `github.event.pull_request.head.sha`); strict mode input (default strict: any non-VERIFIED state fails).
- Steps: checkout (pinned action), set up Python (pinned), install the pinned PAA shape (`pip install -e ".[attest]"` shape or versioned install per the pin input — quote exactly what the pin protects), run `paa verify <bundle> --trust <key> --json` capturing both the human door exit and the JSON report, run the binding check script, write a concise `$GITHUB_STEP_SUMMARY` (verdict + exit + the §6.2 items that matter: outcome/run id, changes detected, bundle digest/signer status — escaped, bounded; no network posting; the verifier itself posts nothing).
- Fail closed: verify exit ≠ 0 (including the deliberate 3 = VERIFIED_WITH_WARNINGS under strict default), missing/unparseable/foreign `paa-report/1` tag, head mismatch, missing trust material → the action step fails with a named reason. No merge/deploy capability anywhere (structural — a composite action cannot merge; do not add one).
- Fork-PR safety: the thin workflow uses `pull_request` (never `pull_request_target`), minimal `permissions: contents: read`, and never requires secrets on the fork path (GitHub's fork model: secrets unavailable on fork PRs — the action must fail with a named "trust material unavailable" refusal, not skip).

### The binding script (locally unit-testable)
- A small Python script inside `.github/actions/paa-verify/` (e.g. `binding_check.py`) that takes the report JSON path + expected head and exits 0/non-zero with a named reason. It must refuse: missing file, wrong/missing `report` tag, oversized payload, non-object/malformed fields, missing diff identity, mismatched head, and duplicate-key JSON (python json dupes collapse — state honestly how you handle it or refuse via a duplicate-detection parse).

### Tests (`tests/ci/`, house style)
- Workflow-shape lint: parse your workflow + action YAML (stdlib-safe: tests may use a tiny hand parser or the yaml lib ONLY if already a dependency — check `pyproject.toml` first; if no yaml lib exists, assert on the raw text with structural greps, house pattern) asserting: triggers ⊆ {pull_request, workflow_dispatch}, no `pull_request_target`, `permissions: contents: read`, no merge/deploy step, the verify command targets `paa verify`.
- Binding-script units: match → 0; mismatch → non-zero + reason; missing/foreign/oversized/dup-key report → non-zero + reason. Malicious classes mirror the T-002R hostile suites (read `tests/attest/` for the established class list).
- Fork-PR simulation: a shape test proving no secret is referenced on the pull_request path, and a unit proving the trust-missing refusal.
- Fail-before evidence: where a test pins behavior you implemented, show it fails against the pre-fix state (e.g. run the binding script against a tampered fixture before the check exists — or state the precise mechanism if the script is new-file-only).

## 6. Acceptance criteria (measurable)

1. `paa verify` is the only PAA door your action invokes; grep proves no `paa record verify` in `.github/`.
2. Every P1.1 bullet maps to a named mechanism in your action + a test or a documented honest limitation (e.g. pinned install shape).
3. The full new-surface test scope passes: `.venv/bin/python -m pytest tests/ci -q` plus `.venv/bin/python -m ruff check tests/ci .github` — wait: ruff scope is `src tests` by gate; run `.venv/bin/python -m ruff check tests/ci` and note `.github/` scripts are not in the gate (keep them clean anyway); `.venv/bin/python -m mypy src` unchanged (you make no source edits — assert that with `git diff --name-only origin/main...HEAD -- src/` empty before your final commit).
4. `docs/interfaces/attested-bundle-spec.md` template section replaced; citation lock green (`pytest tests/conventions -q`) — if your doc edit shifts any citation you fix it (your doc edits are prose-replacements; line-shift risk is minimal but check).
5. Commit protocol (STANDING-ORDERS §11-15): verify branch; explicit-path `git add`; code/docs commit with trailers `Task: T-011` / `Agent: W4-IMPL-02` / `Wave: 4` / `Report: ...`; report as separate docs-only commit naming the code SHA. Do NOT run the full pytest suite (orchestrator's gate); do NOT push.

## 7. Long-run test (answer in your report)

Source / Load (large reports, huge bundles) / Hostile input (tampered bundle, hostile report fields, fork artifacts) / Operability (who debugs a red step, what the logs say) / Reversal (which test fails if the binding check is deleted?).

## 8. Stop conditions

Same failing approach 3× → `BLOCKED`. Needed edit outside write-set (e.g. you conclude a verifier-side door is truly required) → do NOT edit source: post `NEED` to COMMS, report `DEFERRED-DEPENDENCY` with the exact change required, and land the rest (action + workflow + tests with the input wired but comparison report-side).

## 9. Report

Start `reports/w4-impl/W4-IMPL-02-T-011.md` early, append as you work, ORCH-DIGEST block at top. Final message ≤ 8 lines: `STATUS | agent | task | report path | commit SHAs | blockers`.
