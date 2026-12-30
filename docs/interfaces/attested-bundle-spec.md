# The attested change bundle (`paa-attest-bundle/1`)

**Status: built (SPEC 2 §3.1 C7.2, H3.1 attested change bundle).** `paa attest
build` gathers the mandate, the diff, the commands run, the tests actually run,
the approvals and a hash chain over all of it, signs the header covering the
chain root, sections, blob index and key claims with the algorithm it
declares, and leaves a **self-contained directory** a reviewer can verify
offline on a clean machine: `paa verify <dir>`. The builder is
`src/paa/attest/bundle.py`, the verifier is `src/paa/attest/verify.py`, and
the format facts both sides share live in `src/paa/attest/format.py`. The
command entry points are `src/paa/cli/attest.py`.

The bundle is the spec's answer to "agents mostly fail by succeeding wrongly":
one artifact that says *who asked for this work*, *what the change is*, *what
actually ran* (and whether anybody *witnessed* it, or it is merely asserted),
*who signed off*, and *that these bytes are the ones that were signed* —
checkable without the producer's database and without trusting the producer.

## Where bundles live

`$PAA_HOME/attest/<id>/` (or `--out`). The directory is the artifact; copy it,
attach it, `tar` it — verification reads only what it contains.

## The directory shape

```text
<bundle-dir>/
  manifest.json                     the signed index
  blobs/<aa>/<bb>/<sha256>.bin      content-addressed payloads, raw
  staging/                          the CAS writer's scratch (absent after a copy;
                                    the verifier never needs or creates it)
```

Every payload — the six sections and any embedded observe bundles — is stored
by the cold lake's content-addressing contract
(`paa.storage.coldlake.cas.ContentAddressedStore`, ADR-0004): a blob's name
**is** the SHA-256 of its raw bytes, so every read can verify what it got.
Blobs are written raw (`.bin`), not zstd-compressed: a transparency artifact
should be inspectable with `sha256sum` and a text editor.

## The manifest

```json
{
  "schema": "paa-attest-bundle/1",
  "phase": "final",
  "bundle_id": "9f3c…",
  "created_at": "2026-11-25T02:51:07.412+00:00",
  "tool_version": "4.1.0",
  "sections": [
    { "name": "mandate", "sha256": "…" },
    { "name": "diff", "sha256": "…" },
    { "name": "commands", "sha256": "…" },
    { "name": "tests", "sha256": "…" },
    { "name": "approvals", "sha256": "…" },
    { "name": "evidence", "sha256": "…" }
  ],
  "blobs": [
    { "sha256": "…", "bytes": 598, "role": "evidence:observe:0f1e…" },
    { "sha256": "…", "bytes": 505, "role": "section:mandate" }
  ],
  "chain": ["<step-0>", "<step-1>", "…"],
  "chain_root": "<last step>",
  "signature": {
    "algorithm": "ed25519",
    "key_id": "sha256 of the public key's base64 text",
    "public_key_b64": "…",
    "claims": {
      "algorithm": "ed25519",
      "key_id": "sha256 of the public key's base64 text",
      "public_key_b64": "…"
    },
    "value_b64": "…",
    "signed_over": "sha256 of the exact signed bytes"
  },
  "notes": { "workspace": "/abs/path", "diff_since": null, "signing_secure": true },
  "redaction": {
    "v": 1,
    "schema": "paa-redaction-rules/1",
    "rules": [ { "id": "aws-keys", "target": "transcript", "reason": "…" } ],
    "omissions": [ { "rule": "aws-keys", "target": "transcript", "where": "run-1:stdout", "matches": 2 } ]
  }
}
```

The **chain** walks the six sections in the fixed order above. Step *i* is
`sha256(canonical_json({prev, section, sha256}))` folding from `"genesis"`; the
root is the last step. The **signature** is over the canonical JSON of the
signed header: `schema`, `bundle_id`, `created_at`, `tool_version`, `sections`,
`chain_root`, `blobs`, `notes`, `signature_claims` — plus `redaction` when the
manifest carries one (see
[“Explicit redaction before signing”](#explicit-redaction-before-signing-111)).
`signed_over` is the
SHA-256 of those exact bytes, and the stateless helpers in
`paa.attest.format` dispatch strictly on the *signed* algorithm claim — an
HMAC tag relabelled `ed25519` is never sent to the symmetric branch. The
outer `algorithm`, `key_id` and `public_key_b64` copies are conveniences;
`signature.claims` is the signed authority and the two must agree. The
`redaction` block appears **only** when the operator supplied rules — a
rule-less bundle keeps the pre-#111 signed shape, byte for byte.

## The sections

| Section | Contents | Honesty rules |
|---|---|---|
| `mandate` | Who asked (asserted, `-asserted` naming), basis, the content-addressed policy version, scope, and the goal. Additively (issue #110): the repository-policy binding `repo_policy` (`{"source": <where `.paa/policy.toml` lived>, "digest": <its canonical digest>}`) when a repository policy governed the run. | Identity is *asserted*, never authority (the mandate module's own rule). An empty goal is refused at build. The binding is present only when a policy was in force — never a null-widened golden — and `paa verify --policy <file>` grades a bundle against the trusted policy through it. |
| `diff` | git's own view (head, status, diff, commits since `--diff-since`) plus the workspace's full content manifest (path/size/SHA-256 per file). | `git.available=false` with a reason is an honest answer; a failed `status`/`diff` after HEAD resolves **refuses the build** rather than signing an empty clean diff. `--diff-since` is resolved through `rev-parse --end-of-options` to an object id before `git log`, so an option-looking token cannot make git write a file. An empty diff is reported as a warning, and every signed git caveat also appears in the `paa verify` verdict. |
| `commands` | One row per command: argv, `source`, `exit_code`, `state`, `evidence_sha256`. | `observed` rows cite an embedded T1 bundle; `asserted` rows say so in the note. Never collapsed. |
| `tests` | The same row shape, for test commands. | `command_green` is `exit_code == 0` — "the test command exited zero", no stronger claim. A bundle whose tests are all asserted carries a warning in the verdict. |
| `approvals` | Sign-offs: approver (asserted), decision (`approved`/`rejected`/`changes_requested`), note, time. | Rejections are *recorded*, not refused — an attested rejection is more evidence, not less. |
| `evidence` | The embedded `paa-observe-bundle/1` bundles: run id, digest, tier, command, outcome. | Only `phase="final"` observe bundles with `evidence_tier="T1"` and `resume="none"` are accepted — a `started` bundle is the observer's crash marker, and a resumed or lower-tier run is not a fresh witness. |
| `evidence` (recorder rows) | Since C7.3, the evidence section also carries `paa-record/1` flight records: run id, digest, event count, chain root. | Embedded by the recorder at close; the blob is the record as of the attestation point, and the live record's `record_finalised` event cites the blob's digest, so the extension is visible. |

## The recorder's rows (C7.3, additive)

`paa record run` builds its bundle through two additive inputs to the
builder, both held to the observed/asserted rule:

- **`extra_evidence`** — arbitrary artifact files stored as
  content-addressed blobs with caller-supplied row fields (which must name
  their own `kind`). The recorder embeds its hash-chained flight record
  this way, as a `paa-record/1` evidence row carrying the event count and
  chain root.
- **`observed_command_rows`** — commands a flight record *witnessed
  executing* through the policy proxy. Each row cites the record blob's
  digest, and the builder **refuses any row whose `evidence_sha256` names
  no blob in the bundle** — an "observed" row must be backed by bytes the
  bundle actually carries, or the citation is exactly the quietly-false
  receipt this format exists to catch.

A bundle from the recorder therefore distinguishes three kinds of command
row: the harness command line itself (observed, T1, from the embedded
observe bundle), the mediated tool calls (observed, backed by the flight
record blob), and anything the operator asserted — same section, different
words, counted separately.

## The two-phase write

The manifest is written twice: a `phase="started"` skeleton before any
evidence is gathered, the `phase="final"` record after the signature. A
manifest still saying `started` is the crash marker for a build that never came
back, and `paa verify` refuses it. Writes are atomic against a **process crash**
(`<name>.tmp` + rename: a reader sees the old file or the new one, never a
splice). There is no file/parent-directory `fsync`, so this is not a
power-loss durability guarantee.

## Verification — the doors

`paa verify <dir>` (offline; reads the bundle and nothing else):

| Check | What it proves | What breaks it |
|---|---|---|
| `manifest` | Parses, `paa-attest-bundle/1`, `phase="final"`. | A started skeleton, a foreign schema. |
| `blobs` | The signed index is an exact set: every entry exists, hashes to its name and matches its declared size, and no signed section or evidence blob is omitted, added or relabelled. | **One flipped byte, anywhere**, or a changed evidence count. |
| `chain` | The re-walked sections reproduce `chain_root`. | A substituted, renamed or reordered section. |
| `signature` | The claim fields agree with the signed copies, `signed_over` reproduces the signed bytes, and the signature verifies under the declared algorithm with the embedded public key. | Any manifest edit after signing, including an algorithm downgrade. |
| `key` | With `--trust <key>`: the embedded key **is** the pinned one. Without: reported `self-asserted`, never `trusted`. | A re-signed bundle from a different key. |
| `expected-head` (P4-1, optional) | With `--expect-head <sha>`: the signed diff section's `git.head` **is** exactly the expected 40/64-hex commit sha — *a valid bundle for the wrong run is refused by name*. | A bundle from a different commit, a bundle whose git was absent, a non-sha expectation. |
| `redaction` (#111, conditional) | Runs only when the manifest carries a signed `redaction` block: the version, schema tag, closed target vocabulary and omission ledger are all interpretable — every omission cites a declared rule. | An omission citing an undeclared rule, a target outside the vocabulary, a foreign schema tag. |

**Integrity and origin are separate facts, on purpose.** A bundle re-signed by
an attacker's key is *intact* (the signature covers exactly what was signed)
and *untrusted* (it fails the pin) at the same time. Without a pin the verdict
says `self-asserted key` — integrity checked, origin not claimed — because a
verifier that conflated the two would let anyone buy trust with a keygen.

The optional `--workspace <dir>` check recomputes that directory's content
manifest and compares it to the diff section's, naming the drift
(created/modified/deleted) instead of a bare mismatch — "verify on a clean
checkout" means *this checkout, shown to match or shown how it doesn't*.

The optional `--expect-head <sha>` check (P4-1, A-009's verifier-side half,
now landed) takes the expected commit sha from a trusted source outside the
bundle — the CI event's head, a base-ref file, a signed PR annotation, a
dispatch input — and binds the bundle's signed diff identity to it. The
refusal vocabulary is the same one the report-side binding speaks
(`binding_check.py check`): a missing expectation, a shape-invalid sha, a
bundle whose git was unavailable at build time, and a head mismatch each
refuse by name. Absent option, no check row — the door is exactly as
backward-compatible as A-009 required.

## The exit-code contract (§6.3)

`paa verify` grades every bundle into one of the spec's six unambiguous
report states (NEW_PRODUCT_SPEC.md §6.3) and maps the state to a stable,
distinct exit code — the numbers a CI consumer reads, never the prose
(`EXIT_BY_STATE` in `src/paa/cli/attest.py`; the same mapping serves the
`--json` door). The state is a verifier *output*, projected from the
checks and warnings at read time; it is never a bundle field.

| Exit | State | When |
|---|---|---|
| `0` | `VERIFIED` | Every door held and no caveat applies — no missing optional evidence, not T1-only. |
| `1` | `INVALID` | A signature, schema, chain, digest or consistency check fails — including the hostile-input refusals: a malformed artifact gets a structured verdict, never a traceback. |
| `2` | — (not a §6.3 state) | Usage/refusal exit at the attest and verify doors (`paa attest` sub-doors and the standalone `paa verify`): a malformed command line, an `attest build` refusal (the signing key cannot load, or the build refuses the material — secrets, an unreadable or hostile workspace, unusable evidence — printed as `attest refused`), and `paa attest pr` refusing to render a bundle that does not verify. |
| `3` | `VERIFIED_WITH_WARNINGS` | Integrity holds but a caveat applies: a T1-only run, tests that are all asserted, a forgeable dev-fallback signature, a signed git honesty caveat, or a signed redaction summary with omissions (#111). Non-zero on purpose — a T1-only capture or a redacted bundle must never read as a plain green success. |
| `4` | `POLICY_REJECTED` | The bundle is intact and a recorded approval decision is `rejected` — the format records rejections, never refuses them, and the state grades them. |
| `5` | `INCOMPLETE` | Required evidence is missing: the signed diff section says the workspace manifest was truncated. |
| `6` | `UNKNOWN_OUTCOME` | An embedded observe bundle classifies the run as `signalled`/`timed_out`/`resource_killed` with the workspace changed — a side effect that may have occurred and cannot be reconciled. |

The precedence is the honest one (`_derive_state` in
`src/paa/attest/verify.py`): `INVALID` outranks everything, because a
policy or evidence signal in an artifact that does not verify is itself
untrustworthy; then `POLICY_REJECTED` (a definite negative), then
`UNKNOWN_OUTCOME` (uncertainty), then `INCOMPLETE` (a gap); only an
intact bundle with no caveat is `VERIFIED`, and any remaining caveat
makes it `VERIFIED_WITH_WARNINGS`.

## The signing key

`$PAA_HOME/attest/attest-key.json` (or `--key`): Ed25519, generated on first
use when the `paa[attest]` extra supplies `cryptography`, mode `0600`. Mode
`0600` is enforced on **load** too: a group/world-readable existing key is
refused with `chmod 600` in the message, because a key anyone can read makes
every later signature forgeable. The private half never leaves the producer.
An existing key must match the host's algorithm: a symmetric dev key cannot
be reused on a host that can sign Ed25519, because that is how a verifier is
tricked into checking the wrong scheme. Building under the HMAC dev fallback
is **refused** unless `--insecure-fallback-signing` is passed; the fallback is
labelled `hmac-dev-fallback` in the signed claims and `paa verify` refuses it
by default — anyone who can verify that bundle can forge it.

## Secrets are refused — or redacted by explicit rule (#111)

A bundle is portable and publishable, so high-confidence secret shapes
(provider API keys, GitHub/Slack tokens, private-key blocks and named
`*_SECRET`/`*_TOKEN`/`*_PASSWORD` assignments) in the goal, argv, approval
notes, git status/diff or an embedded observe bundle **refuse the build**.
The refusals name the *kind* found and never echo the value — error text is
itself a place secrets get copied into tickets. That fail-closed default is
**unchanged**: without a rule that actually covers the secret, the build
refuses exactly as it always has.

## Explicit redaction before signing (#111)

The product spec's privacy requirements (NEW_PRODUCT_SPEC.md §8.4) call for
the middle path between leaking and abandoning the bundle: the operator
supplies a **versioned rule document** (`paa-redaction-rules/1`, JSON, via
`paa attest build --redact <file>`) and the builder redacts *the copies going
into the bundle* — before blob creation, hashing and signing — recording every
omission in the signed manifest.

```json
{
  "schema": "paa-redaction-rules/1",
  "rules": [
    {
      "id": "aws-keys",
      "target": "transcript",
      "pattern": "AKIA[0-9A-Z]{16}",
      "replacement": "[REDACTED]",
      "reason": "operator scrubbed provider keys from transcripts"
    }
  ]
}
```

`target` is a **closed vocabulary** — the only fields redaction may touch:
`transcript` (observe-bundle transcript stdout/stderr text), `diff` (the
working-tree diff text), `git_status` (the porcelain status text),
`evidence_file` (bytes of an extra evidence file) and `argv` (command argv in
asserted and observed rows and embedded observe bundles). The request fields
(goal, requester, approvals) are **never redactable**: an operator-supplied
secret there is still a refusal. Rules are validated at the door — a bad
regex, an unknown target, a duplicate or missing id, or a rule whose id,
reason or replacement *is itself* secret-shaped is refused before anything is
written. The rule **patterns are never recorded in the artifact**: a pattern
can be written against a literal secret value, so echoing it would put the
secret inside the signature.

The design rules the implementation holds:

- **The source is never rewritten.** Redaction transforms only the bytes on
  their way into the bundle; the workspace, the observe-bundle files and the
  evidence files on disk keep their original content and hashes. A redacted
  observe bundle is stored as a *copy* whose transcript hashes are recomputed
  over the redacted text and which carries its own `redaction` marker saying
  it is not the observer's original file.
- **Redaction runs before hashing and signing**, consistently across the
  supported evidence — the same rules apply to transcripts, command output
  (transcript streams), diffs, git status, extra evidence files and argv. The
  secret doors then scan the *redacted* text: a rule that covers the secret
  lets the build proceed (the omission is disclosed); a rule that does not
  still refuses. When redaction changes an evidence blob's digest, observed
  command rows cite the bytes the bundle actually carries, and the omission
  ledger records the change.
- **Omissions are accounted for.** The signed `redaction` block in the
  manifest lists the rule set (ids, targets, reasons) and an omission ledger —
  one entry per application: rule id, target, where (run id / stream / row /
  path) and match count. A non-UTF-8 evidence file a rule would have to
  rewrite is refused by name rather than mangled.
- **Absence is not proof of no activity.** Both the builder's output and the
  verifier's verdict carry the warning that evidence was redacted under rule
  and that the redacted material is *omitted by rule*, not evidence that no
  activity occurred. A redacted bundle is a caveat-bearing bundle: the
  verifier emits the warning (from signed facts only, so it cannot be stripped
  without breaking the signature) and grades the bundle
  `VERIFIED_WITH_WARNINGS` — exit 3, never a plain green.
- **The verifier checks the ledger.** A `redaction` door runs when (and only
  when) the manifest carries the block: it validates the version, schema tag,
  the closed target vocabulary, and that every omission cites a declared
  rule. A producer-side inconsistency that was signed as-is — an omission
  naming an undeclared rule — refuses by name. Any edit of the block after
  signing breaks the signature, because the block is inside the signed bytes.

## `paa attest pr`

Verifies the bundle first (integrity doors only, with no `--trust` pin) and
refuses with exit 2 if any door fails: a paste-ready summary of a started,
tampered or fallback-signed bundle would be a quietly-false artifact. For a
bundle that verifies, it emits the PR comment body — the goal, chain root,
key id, observed/asserted test split and exact verification command — to the
console or `--out <file>`. Every untrusted value is rendered as an inert,
single-line markdown code span with a fence longer than any backtick run in
the value; newlines and C0/DEL controls are flattened so no scalar can become
a heading, link, reference definition or HTML block. (U+2028/U+2029 and bidi
controls stay literal but inert inside the code span.) It verifies again
after rendering, because the renderer reads the manifest a second time. A
local writer who rewrites the directory between the first check and that
second check — or before the `--out` write — can still show a body whose
bytes differ from both checks; every field stays inert-escaped, but the
reviewer's final act is still `paa verify` immediately before publishing.
It **posts
nothing**: this runtime has no network surface for posting, and a command
that pretended to publish would be exactly the artifact the attestation
exists to catch.

## The GitHub Action that verifies for real

The commented template this section once carried (a `workflow_dispatch`-only
sketch with an unpinned `pip install -e` and no commit binding) is now the
real thing: the composite action `.github/actions/paa-verify/action.yml` with
its verdict/binding script `.github/actions/paa-verify/binding_check.py`, run
by the thin workflow `.github/workflows/bundle-verify.yml`. It implements the
spec's P1.1 (NEW_PRODUCT_SPEC.md:284-292) as named mechanisms:

- **Pinned verifier.** The `paa_pin` input names the paa release the action
  installs before verifying: a tagged version (`v<semver>`, the default —
  *never* `main`, and a branch name is not an installable pin) or a full
  40-hex commit digest. The trust tradeoff is stated where the choice is
  made: a tag is a mutable ref, so the digest pin is the stronger shape; the
  strongest form — a release wheel checked against a `sha256:` digest —
  needs the release-asset plumbing and stays a recorded follow-up, not a
  fake. And the gates themselves are trusted by construction of the caller,
  not by the trigger: for a `pull_request` event GitHub runs the workflow
  file from the PR's merge ref and resolves a local `uses: ./path` action
  from the job workspace, so the thin workflow checks out the trusted ref
  (the live head of the base repository's default branch, or the dispatched
  commit) into `paa-verify-trusted/` and runs the composite action from that
  checkout — the PR-authored copy of the action files never executes. The
  honest residual is stated where the boundary lives
  (`bundle-verify.yml`'s header and the action README): the workflow *file*
  is still PR-authored on that trigger, so a pull request that edits the
  workflow can bypass every gate — `pull_request` is enforcement-grade
  against bundle tampering and advisory against workflow tampering, while
  `workflow_dispatch` from the trusted ref is enforcement-grade end to end.
  The `workflow_run` / merge-queue trusted-ref pattern is the designated
  follow-up for full fork enforcement.
- **Explicit trust configuration.** `signer_public_key_b64` mirrors the
  documented `ATTEST_SIGNER_PUBLIC_KEY_B64` naming and is passed to
  `paa verify --trust`. Empty trust material is a named refusal — on a fork
  pull request secrets are unavailable by GitHub's fork model, and the
  honest verdict there is a red step ("trust material unavailable"), never a
  silently self-asserted pass. There is no repo-level trust policy file in
  the runtime yet; the action does not pretend to enforce one.
- **Repository and commit binding.** ORCH decision A-009, completed by
  P4-1: **both** doors now bind. The verifier-side `paa verify --expect-head
  <sha>` (wired by the action since P4-1) binds the signed diff section's
  `git.head` inside the door itself; `binding_check.py check` reads the
  `paa-report/1` payload the JSON door emitted and requires item 2 — the §6.2
  *signed* diff identity — to carry exactly one full commit sha equal to the
  CI event's head (`github.event.pull_request.head.sha`). A mismatch, an
  absent or non-`signed` identity, or a missing expected head all refuse by
  name — one refusal vocabulary, two doors.
  `--workspace` is deliberately not wired: the PR checkout is GitHub's merge
  ref, which legitimately differs from the producer's workspace — a workspace
  diff there would be a false red, not an honest check.
- **A concise check summary.** The action writes `$GITHUB_STEP_SUMMARY`:
  the verdict plus the §6.2 items that matter (outcome/run id, changes
  detected, bundle digest and signer/trust status), every value an inert,
  bounded code span under the same escape discipline the pr body uses. The
  verifier itself posts nothing — the action adds no network surface and no
  API call.
- **Fail closed.** The action consumes the `paa verify` door *only* (the
  exit table above; never `paa record verify`, whose exits carry no §6.3
  contract). Strict mode is the default: any state other than `VERIFIED`
  fails — including the deliberate exit 3, so a T1-only bundle cannot read
  green. `strict: false` accepts `VERIFIED_WITH_WARNINGS` as a warned pass
  and is an explicit operator choice. Missing bundle, missing or foreign
  report tag, duplicate JSON keys (never collapsed), oversized payloads,
  states outside the §6.3 vocabulary, an `exit_code`/`state` disagreement,
  and every refusal above go red with the reason printed and summarized.
- **Named skips on `pull_request` (A-010), never silent.** The workflow owns
  the call: before it invokes the action, a detection step checks (a) that
  the trusted gate exists on the trusted checkout
  (`paa-verify-trusted/.github/actions/paa-verify/action.yml`) and (b) that
  the bundle exists in the tree under test (the resolved `bundle` path), and
  gates the verify step on both. Each absent condition on a `pull_request`
  becomes a NAMED, loud skip — the detection step's name, a
  `$GITHUB_STEP_SUMMARY` line, and a job log line — rather than a raw error
  or a permanently red check: the first live run (run 49365261397) showed
  the bootstrap case failing raw with GitHub's "Can't find 'action.yml'
  … under `paa-verify-trusted/.github/actions/paa-verify`" error, because
  the base ref predates the very pull request that introduces the action;
  and every ordinary PR of this bundle-less repo would otherwise be red
  forever, which is a dishonest signal (alarm fatigue), not a strict one.
  The gate-absent skip says the gate "is not on the base ref yet —
  introduced by this branch; it enforces from the next pull request after
  merge"; the bundle-absent skip names the path and that
  "`workflow_dispatch` enforces fail-closed". A bundle that IS present still
  gets the full fail-closed strict verification above, byte-identical.
  `workflow_dispatch` skips nothing — a missing bundle there remains a red
  step, end to end.
- **No automatic merge/deploy.** Structural: a composite action has no
  merge capability and none is added; the steps are checkout, setup-python,
  pinned install, verify, verdict gate, binding check, summary.
- **Tested.** `tests/ci/` holds the workflow-shape lint (triggers ⊆
  {`pull_request`, `workflow_dispatch`; no `pull_request_target` anywhere;
  `permissions: contents: read`; digest-pinned actions; no
  merge/deploy capability), the binding-script units (match → 0, every
  hostile class → non-zero with its named reason, mirroring the malicious
  classes in the attest suites), the named-skip pins (the detection step
  executed for real: loud named skips with summary lines on `pull_request`,
  forced-present outputs on `workflow_dispatch`), and the fork-PR shapes (the
  only secret on the `pull_request` path is the trust material the action
  refuses when it is empty).

## Consuming bundles programmatically

`paa.attest.verify.verify_bundle(dir, trust_key=..., workspace=...)` returns a
`VerificationResult` (named checks, summary facts) without touching a
database; `read_manifest` / `read_section` are the read-only accessors. The
builder (`paa.attest.bundle.build_bundle`) is producer-side and may touch the
runtime's settings — that asymmetry is the point.
