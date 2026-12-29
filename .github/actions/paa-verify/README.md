# paa-verify — the P1.1 composite action

Verifies an attested change bundle in CI with a **pinned** `paa` release, binds
it to the CI event's commit, and fails closed. It consumes **only** the
`paa verify` door (`EXIT_BY_STATE`: VERIFIED 0, VERIFIED_WITH_WARNINGS 3,
INVALID 1, POLICY_REJECTED 4, INCOMPLETE 5, UNKNOWN_OUTCOME 6) — never
the `paa record` verify door, whose exits (0/1/2) carry no §6.3 contract. It posts
nothing: the only rendering surface is the job's own `$GITHUB_STEP_SUMMARY`.

## Inputs

| input | default | meaning |
|---|---|---|
| `bundle` | — (required) | Path to the attested bundle directory. Missing is a named refusal — on `workflow_dispatch` always a red step; on `pull_request` the thin workflow's detection step may name a loud skip before this action is ever called (see Named skips below). |
| `signer_public_key_b64` | `""` | The signer's base64 Ed25519 public key (the documented `ATTEST_SIGNER_PUBLIC_KEY_B64` naming), passed to `paa verify --trust`. **Empty is a refusal**, not a self-asserted pass — on fork pull requests secrets are unavailable and the step must go red. |
| `expected_head` | `""` | Full commit sha the bundle's signed diff identity must carry. Wire `${{ github.event.pull_request.head.sha || github.sha }}`. **Empty is a refusal**: commit binding cannot be skipped. |
| `paa_pin` | `75de5d641595d24dae74d772cdff961c5bb9d528` | The pinned verifier: `v<semver>` (tagged release) or a full 40-hex commit digest. Anything else (a branch, `main`) is refused. A tag is a mutable ref — the 40-hex digest is the stronger pin, and the digest is what the manifest defaults to (P4-1, so the installed verifier carries the `--expect-head` door). |
| `policy` | `""` | Optional path to the trusted repository policy (the `.paa/policy.toml` shape, e.g. `paa-verify-trusted/.paa/policy.toml`), passed to `paa verify --policy` (issue #110): the bundle's signed mandate must carry that policy's digest, the policy's single trust root pins the signer, and its required checks must appear as observed green rows. Empty passes no flag — a bundle not governed by a policy is not graded against one. Needs a `paa_pin` whose release carries the `--policy` door. |
| `strict` | `"true"` | `true`: any state other than `VERIFIED` fails, including the deliberate exit 3 (`VERIFIED_WITH_WARNINGS`). `false`: exit 3 is accepted as a warned pass; the summary still names it. |

## Outputs

`verdict` — the §6.3 state name the door graded (empty when a gate refused
before the door ran); `exit_code` — the door's exit code (same condition).

## The binding check (ORCH decision A-009, report-side)

`binding_check.py` compares the `paa-report/1` payload emitted by
`paa verify <bundle> --trust <key> --json` against the expected head: item 2
(the §6.2 "Repository and final commit/diff identity", provenance `signed`)
must carry exactly one full commit sha equal to `expected_head`. The script
is self-contained (stdlib only) so it keeps matching the pinned release's
wire shape; `tests/ci/` pins its constants against the live `paa` package.
The verifier-side `paa verify --expect-head <sha>` option is the designated
follow-up (backward-compatible when it lands).

Refusals are always named. The classes the script refuses: missing/foreign
`report` tag, wrong `report_version`, duplicate JSON keys (never collapsed),
oversized payloads (> 1 MiB), missing required fields, states outside the §6.3
vocabulary, `exit_code`/`state` disagreement, an absent or non-`signed` diff
identity, a short-prefix head, and — the point of the whole check — a head
that differs from the CI event's commit.

## Trust boundary (stated honestly)

Who runs the gates is a property of the **caller**, not the trigger:

- **`workflow_dispatch`** — the operator dispatched the run on a trusted
  checkout; the workflow file, this action and its script are all trusted.
  Enforcement-grade end to end.
- **`pull_request`** — GitHub runs the workflow file from the PR's merge ref,
  and a local `uses: ./path` action resolves from the job workspace, so a
  naive wiring would execute PR-authored gate code against PR-authored
  evidence. The thin workflow counters the main vector: it checks out the
  trusted ref (the live head of the base repository's default branch, or
  `github.sha` on a dispatch) into `paa-verify-trusted/` and runs
  `uses: ./paa-verify-trusted/.github/actions/paa-verify` — this action's
  PR-authored copy is never executed. The honest residual: the workflow *file*
  itself is still PR-authored on that trigger, so a pull request that edits
  the workflow can bypass every gate — the mode is enforcement-grade against
  bundle tampering and advisory against workflow tampering. The designated
  follow-up for full trusted-ref enforcement is the `workflow_run` /
  merge-queue pattern; verifier-side `paa verify --expect-head` stays
  recorded (A-009 follow-up).

## Named skips on pull_request (A-010)

The caller's `pull_request` path adds a **detection step before this action
runs**. It checks (a) that the trusted gate exists on the trusted checkout
(`paa-verify-trusted/.github/actions/paa-verify/action.yml`) and (b) that the
bundle exists in the tree under test (the resolved `bundle` path), and gates
the verify step on both. Each absent condition on a pull_request is a **named,
loud skip** — the detection step's name, a line in `$GITHUB_STEP_SUMMARY`, and
a job log line — never silent, never a fake green:

- **Gate absent on the base ref (bootstrap).** The trusted checkout is the
  live head of the default branch, so the pull request that INTRODUCES this
  action cannot run it — that branch predates it and GitHub's own error is
  "Can't find 'action.yml' … under `paa-verify-trusted/.github/actions/
  paa-verify`". The skip says so: *the trusted paa-verify gate is not on the
  base ref yet — introduced by this branch; it enforces from the next pull
  request after merge.*
- **No bundle in the tree under test.** An ordinary pull request of this
  bundle-less repo carries no `attested-bundle/`, and a check that is ALWAYS
  red is a dishonest signal (alarm fatigue), not a strict one. The skip names
  the path: *no attested bundle at <path> — the gate enforces when a producer
  commits one; workflow_dispatch enforces fail-closed.*

A bundle that IS present still gets the **full fail-closed strict
verification**, byte-identical to the shipped shape — every refusal below is
untouched. `workflow_dispatch` skips nothing: the detection step forces both
conditions present there, so a missing bundle on a dispatch remains the red
refusal this README describes. Fail closed (P1.1) keeps binding evidence
conditions the action actually grades; "a bundle is required" is repo policy,
which is the designated T-013/P1.2 role, not this action's.

## Tests

`tests/ci/` holds the workflow-shape lint (triggers ⊆ {pull_request,
workflow_dispatch}, no privileged-fork trigger, `permissions: contents: read`,
pinned actions, trusted-checkout gate wiring, no merge/deploy capability,
`paa verify` only), the binding-script units (match → 0; every refusal class
→ non-zero with its named reason), the summary escaping/bounding units, the
strict-default fail-closed pins, the named-skip pins (the detection step
executed for real: skip outputs + summary lines on pull_request, forced-
present outputs on dispatch), and the fork-PR shapes. Run them with:

```
.venv/bin/python -m pytest tests/ci -q
```
