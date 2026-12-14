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
| `bundle` | — (required) | Path to the attested bundle directory. Missing is a named refusal. |
| `signer_public_key_b64` | `""` | The signer's base64 Ed25519 public key (the documented `ATTEST_SIGNER_PUBLIC_KEY_B64` naming), passed to `paa verify --trust`. **Empty is a refusal**, not a self-asserted pass — on fork pull requests secrets are unavailable and the step must go red. |
| `expected_head` | `""` | Full commit sha the bundle's signed diff identity must carry. Wire `${{ github.event.pull_request.head.sha || github.sha }}`. **Empty is a refusal**: commit binding cannot be skipped. |
| `paa_pin` | `v4.2.0` | The pinned verifier: `v<semver>` (tagged release) or a full 40-hex commit digest. Anything else (a branch, `main`) is refused. A tag is a mutable ref — the 40-hex digest is the stronger pin. |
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
  trusted ref (the event-time tip of the PR's base branch, or `github.sha` on
  a dispatch) into `paa-verify-trusted/` and runs
  `uses: ./paa-verify-trusted/.github/actions/paa-verify` — this action's
  PR-authored copy is never executed. The honest residual: the workflow *file*
  itself is still PR-authored on that trigger, so a pull request that edits
  the workflow can bypass every gate — the mode is enforcement-grade against
  bundle tampering and advisory against workflow tampering. The designated
  follow-up for full trusted-ref enforcement is the `workflow_run` /
  merge-queue pattern; verifier-side `paa verify --expect-head` stays
  recorded (A-009 follow-up).

## Tests

`tests/ci/` holds the workflow-shape lint (triggers ⊆ {pull_request,
workflow_dispatch}, no privileged-fork trigger, `permissions: contents: read`,
pinned actions, trusted-checkout gate wiring, no merge/deploy capability,
`paa verify` only), the binding-script units (match → 0; every refusal class
→ non-zero with its named reason), the summary escaping/bounding units, the
strict-default fail-closed pins, and the fork-PR shapes. Run them with:

```
.venv/bin/python -m pytest tests/ci -q
```
