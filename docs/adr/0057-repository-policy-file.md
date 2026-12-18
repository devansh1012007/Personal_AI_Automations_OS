# ADR-0057: The repository policy file is strict TOML loaded by `repo_policy.py` — refuse unknown keys and unsupported capabilities, never exceed the runtime's own authority

## Status

Accepted

*Recorded 2026-12-14 by wave 5 of the 20261204-evidence-runtime campaign
(task T-013, P1.2) over the `evrt/w5-repo-policy` tree. The design record is
`docs/agent-ops/archive/20261204-evidence-runtime/reports/w5-impl/W5-IMPL-01-T-013.md`;
the investigation record is `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0r-investigation/W0R-INV-policy.md`
(§4.6).*

## Context

NEW_PRODUCT_SPEC.md:294-307 (P1.2) defers the repository policy file until
"policy semantics stabilize", then requires it to declare nine groups —
policy version; allowed harness identities/versions; required capture tier;
approved signer trust roots; required tests and commands; file/path
exclusions; approval requirements; maximum run/resource budgets; and
retention/export settings — under two binding sentences:

> The file cannot grant more authority than the local runtime or CI runner
> actually possesses. Unknown keys and unsupported capabilities must be
> refused, not ignored.

The stabilization precondition held at wave 5: P0.4 landed the profile
vocabulary (ADR-0056, `src/paa/ledger/profiles.py`), and the operator gave
the wave-5 go-ahead. The open format question (plan §L Q11: YAML dep vs JSON
vs TOML) is decided here.

Three facts forced the shape of the decision.

**1. No PyYAML, and hand-rolling a YAML subset for a security file is a
trap.** PyYAML is not a dependency of this project and ADR-0030's compose
reader exists precisely because parsing a hostile file with a hand-written
reader means the refusal set grows with every construct (anchors, merge keys,
custom tags). TOML via stdlib `tomllib` (Python ≥3.11, verified in the
investigation) gives a spec-compliant parser with no new dependency, no
anchors, no tags, and duplicate-table detection for free. **Decision: the
file is `.paa/policy.toml`, parsed with `tomllib`; this supersedes Q11.**
The spec's "``.paa/policy.yaml`` or equivalent" clause is the "equivalent"
half.

**2. Trust configuration does not exist in the repo today.** The only trust
surface is the per-invocation pin: `paa attest verify --trust` accepts one
signer key (base64 or key-file path). A policy file that could name several
approved trust roots would therefore declare a trust *store* the runtime
does not possess — exactly the authority the spec forbids granting.

**3. The landed policy vocabulary is the ceiling, not the file.** The
runtime's capture tier is `T1` (`paa.observe.bundle.EVIDENCE_TIER`); the
profile layer grants exactly the recorder modes `plan`/`accept_edits`/`ask`
(the `PROFILE_SPECS` rows — the recorder's own `POLICY_MODES` also contains
`bypass`, but no PAA profile ever selects it); the sandbox capture budget is
`max_capture_bytes = 8 MiB, ge=4096`; evidence leaves the machine only as
hand-packed offline bundles. Each policy declaration must map to one of
these facts or be refused.

## Decision

**1. One module, one gate.** `src/paa/ledger/repo_policy.py` loads
`.paa/policy.toml` into a frozen `RepoPolicy` and refuses everything else in
a single pass that collects *all* named reasons (the `validate_report` gate
pattern): an operator sees every defect at once, not one per retry.

**2. Strict-refusal semantics.** A missing file is `RepoPolicyMissing` — a
named absence, distinct from "broken policy file" (`paa` callers ask for the
file explicitly, so absence is a refusal too, but never a parse error).
Every other defect is `RepoPolicyRefusal` (a `PaaError` whose `reasons` ride
the structured details, so the refusal is ledger-writable via
`to_payload()`): invalid TOML (including duplicate tables, which `tomllib`
itself rejects); unreadable/undecodable bytes; wrong/missing
`policy_version`; unknown keys — top-level or inside any group — each
*named*; value-type mismatches *named*; traversal-shaped exclusion paths
(absolute, drive/UNC, tilde, `..` segments across both separators) *named*;
duplicate or path-shaped `[[harness]]` identities *named*; and every
unsupported capability *named together with the runtime fact that bounds it*.

**3. The authority ceiling is data.** The loader's accepted vocabularies are
constants, each citing its owning subsystem, and the tests import the owning
subsystems' constants to prove the subset relation cannot drift:

| Group (NPS:297-305) | Ceiling constant | Runtime fact |
| --- | --- | --- |
| policy version | `REPO_POLICY_VERSION` | the loader itself: exactly `paa-repo-policy/1` |
| harness identities/versions | `SUPPORTED_HARNESS_MODES`, wildcard-only versions | `PROFILE_SPECS` recorder modes; the recorder records argv, not versions — a pin is unsupported; `bypass` is possessed by the recorder but granted by no profile, so a file cannot reach it |
| required capture tier | `SUPPORTED_CAPTURE_TIERS` | `EVIDENCE_TIER = "T1"`; the verifier refuses any other tier |
| signer trust roots | `MAX_TRUST_ROOTS = 1` | `paa attest verify --trust` pins exactly one key per invocation |
| required tests/commands | shape only | pure restriction — the group grants nothing |
| file/path exclusions | traversal-shape rules | an exclusion may only point inside the tree |
| approval requirements | `required` must be literal `true` | a waiver would grant the authority to skip a human gate |
| run/resource budgets | `CAPTURE_BYTES_FLOOR`/`CEILING` | `max_capture_bytes = Field(default=8MiB, ge=4096)` |
| retention/export | `SUPPORTED_EXPORT_MODES` | the only export path is the hand-packed offline bundle |

**4. No committed `.paa/policy.toml`.** This repository does not ship a
repo-enforcing policy file: committing one would change the repository's own
runtime semantics, which is T-013's explicit out-of-scope, and a policy file
inside the tree it governs makes "the file cannot grant more authority than
the runtime possesses" self-referential. The documented example lives as the
golden fixture in `tests/ledger/test_repo_policy.py` and verbatim below;
copy it, review every value, own every line.

**5. No CLI verb.** P1.2 requires the file and its refusals, not a new
command surface; a future `paa policy` verb is a separate decision.

## Example

```toml
# .paa/policy.toml — the documented repository policy example (P1.2).
# NOT committed at a repository root: a repo-enforcing policy file changes
# the repository's own runtime semantics (ADR-0057). Copy it, review every
# value, own every line.

policy_version = "paa-repo-policy/1"

[[harness]]
identity = "claude"
versions = ["*"]
mode = "plan"

[[harness]]
identity = "codex"
versions = ["*"]

[capture]
tier = "T1"

[trust]
roots = ["fixture-signer-key-not-a-real-secret"]

[tests]
required = ["pytest tests/ledger -q"]

[exclusions]
paths = ["dist/", "coverage/", "*.pem"]

[approvals]
required = true
permissions = ["PERM_SCHEMA_MIGRATE"]

[budgets]
max_capture_bytes = 8388608

[retention]
export = "manual"
```

## Consequences

* A hostile or hand-edited policy file cannot widen the runtime's authority:
  every capability-carrying value is checked against a cited runtime fact,
  and anything the runtime lacks is refused by name. The loader cannot be
  used to reach `bypass`, a second trust root, a stronger capture tier, an
  auto-export, or a waived approval gate — those refusals are pinned by
  `tests/ledger/test_repo_policy.py`.
* All nine groups are *required* declarations. A file that declares fewer
  than nine groups is refused ("missing required declaration group"), which
  is the strictest honest reading of "It should declare". A future
  minimal-policy use case needs a loader version decision, not a silent
  relaxation.
* The version tag is the evolution path: a `/2` adds a new
  `REPO_POLICY_VERSION` constant and an accepted-version set — never an
  in-place reinterpretation, mirroring the `paa-report/1` discipline.
* `tomllib` is read-only (no dump); the loader reads, never writes policy
  files — there is no writer to drift from the schema.
* The digest (`repo_policy_digest`) composes with the
  profile/mandate/record digest family (same `canonical_json` +
  SHA-256 construction) so a consumer can pin a policy by digest. The digest
  covers the canonical payload, which includes the policy's source *path*: it
  is a content-and-origin identity, not a pure content address (byte-identical
  content at two paths digests differently).
