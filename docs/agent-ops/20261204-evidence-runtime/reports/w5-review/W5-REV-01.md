<!-- ORCH-DIGEST:START -->
agent: W5-REV-01 | task: T-013 (independent code review of the repository policy file, P1.2) | status: DONE
verdict: APPROVE-WITH-CHANGES | severity: BLOCKER 0 / MAJOR 2 / MINOR 2 / NIT 3
counts: 70/70 tests pass (test_repo_policy.py -q, run by reviewer); ruff clean on both files; 21 hostile/edge probes executed against the real loader (deep-nest RecursionError crash REPRODUCED; 8 authority-ceiling grant attempts all refused by name; unknown-key/dotted-key/BOM/duplicate-table/date-leak probes all refused); report §11's own scoped command run by reviewer → 338 passed exit 0, NOT the claimed 196
top risks: R1 R-W5-001 deep-nest TOML bomb crashes the loader with a raw RecursionError outside the refusal vocabulary — falsifies the module contract "every other defect is RepoPolicyRefusal" (found independently BEFORE reading COMMS/TREV; converges with T-W5-001); R2 R-W5-002 the verbatim claim "196 passed" (report §11 AND the ee3fd13 commit message) does not reproduce — actual 338 passed exit 0; direction is conservative (scoped-green conclusion holds) but a FACT-regime verbatim number must be correct; R3 R-W5-003 `versions = []` silently accepted as an empty tuple, contradicting the loader's refusal of every other empty declaration and report §15's "only accepts ['*']"
files_changed: 1 (reports/w5-review/W5-REV-01.md NEW — review only; no code touched, no fixes committed)
confidence: high (every finding probe-verified against the real loader on this tree; ceiling constants verified against the owning subsystems' source; fail-before arithmetic reproduced from the test file)
last_comms_line_read: 2026-12-14T20:41:00Z (W5-TREV-01 DONE line — read AFTER all findings and probes were complete; blind-first honored)
<!-- ORCH-DIGEST:END -->

# Code review — W5-REV-01 — T-013 the repository policy file (P1.2)

Reviewed work product: `src/paa/ledger/repo_policy.py` (NEW, 644 lines), `tests/ledger/test_repo_policy.py`
(NEW, 538 lines), `docs/adr/0057-repository-policy-file.md` (NEW), `README.md` (status regen) —
commits ee3fd13 (code) + 22f2498 (report) on `evrt/w5-repo-policy`, base `b5dd53d`, diff
`git diff b5dd53d..HEAD -- . ':!docs/agent-ops'` (exactly the four write-set files). READ-ONLY review:
no code changed, no fixes committed.

**Method (blind-first honored):** findings below were formed from the diff, the spec
(NEW_PRODUCT_SPEC.md:294-307), the landed vocabulary (`profiles.py`, `types.py`, `config.py`,
`recorder/core.py`, `cli/attest.py`, `observe/bundle.py`, `attest/bundle.py`, `report/schema.py`,
`core/errors.py`), and 21 hostile probes against the real loader — **before** reading
`reports/w5-impl/W5-IMPL-01-T-013.md` or the COMMS tail. The implementer report is audited in §4
against findings already in hand.

## 1. Verdict

**APPROVE-WITH-CHANGES** — BLOCKER 0 / MAJOR 2 / MINOR 2 / NIT 3.

The core deliverable is sound: the authority ceiling is enforced in code (not prose), unknown keys
and unsupported capabilities are refused *by name* at every level I attacked, the refusal taxonomy
is typed and structured (`PaaError` subclasses with `reasons`/`source`/`kind` riding the details,
`to_payload()`-writable — verified against `core/errors.py`), and the ceiling constants are genuine
runtime facts, not re-declarations. Two things must change before merge: one one-line robustness
fix in the loader's except clause (R-W5-001), and a correction of a false verbatim test-count
claim in the report/commit message (R-W5-002).

## 2. The authority-ceiling attack (mandate §"ATTACK HARDEST") — all nine groups

For each declaration group I tried to express a policy granting a capability the runtime does not
possess, then read the refusal path and executed the probe. **Every attempt was refused by name.**

| Group (NPS:297-305) | Grant attempt (probe) | Loader behavior | Enforced by |
| --- | --- | --- | --- |
| policy version | `policy_version = 'paa-repo-policy/2'` / `= 1` / `= 1979-05-27` (date) / `= 'PAA-REPO-POLICY/1'` / absent | refused: exact-match only, non-str and date leak into type refusals, missing named | `REPO_POLICY_VERSION`, repo_policy.py:605-612 |
| harness identity/versions/mode | `mode = 'bypass'` (recorder possesses it, no profile grants it); `versions = ['1.2.3']` (pin) | refused by name: "profile layer grants exactly ['accept_edits', 'ask', 'plan']"; "the runtime records the harness argv, not versions" | `SUPPORTED_HARNESS_MODES` (derived from `PROFILE_SPECS`, lines 94-98), :322-328, :336-340 |
| capture tier | `tier = 'T2'` / `'T0'` / `'live'` | refused by name, cites `EVIDENCE_TIER` | `SUPPORTED_CAPTURE_TIERS = ("T1",)`, :370-376 |
| trust roots | `roots = ['a', 'b']` (a trust *store*) | refused: "2 roots — the verifier pins exactly one signer key per invocation" | `MAX_TRUST_ROOTS = 1` (matches `cli/attest.py --trust` single option), :402-407 |
| tests/commands | (nothing to grant — pure restriction; shape-only ceiling is declared honestly in ADR-0057's own table) | accepted shape validated, empty refused | :414-439 |
| exclusions | `../secrets`, `/etc/passwd`, `C:\evil`, `~/.ssh`, `..\windows`, `dist/../../vault`, `a/b/../../../x`, TOML-escape `"..\\..\\vault"` | all refused "traversal-shaped" | `_is_traversal_shaped`, :258-267 |
| approvals | `required = false` (waive a human gate); `permissions = ['PERM_LAUNCH_MISSILES']` | refused: "a policy file cannot waive human approval gates"; unknown token named | :490-512 |
| budgets | `max_capture_bytes = 999999999` / `= 100` / `= true` (bool trap) | refused: cites the shipped ceiling and the `ge=4096` floor; bool named | `CAPTURE_BYTES_CEILING/FLOOR` (match `config.py` `Field(default=8*1024*1024, ge=4096)` — verified in source), :533-548 |
| retention/export | `export = 'auto'` / `'sync'` | refused: "the runtime exports evidence only as hand-packed offline bundles" | `SUPPORTED_EXPORT_MODES = ("manual",)`, :570-575 |

The ceiling is **data, not prose**: the constants live at module top with citing docstrings, and
`test_accepted_vocabularies_are_runtime_facts` imports the owning subsystems' own constants
(`EVIDENCE_TIER`, `POLICY_MODES`, `SandboxSettings.model_fields`) to pin the subset relation —
I verified each cited fact in source (recorder `POLICY_MODES` does contain `bypass`; no
`PROFILE_SPECS.recorder_mode` is `bypass`; `--trust` is one option; the verifier refuses any
non-T1 tier). The enforcement is real code paths, verified by probe, not just test assertions.

**Verdict on the spec's first sentence: satisfied.** I could not construct a file that grants an
unimplemented capability.

## 3. Findings

### R-W5-001 · MAJOR (code) — a deeply nested TOML bomb crashes with a raw `RecursionError` outside the refusal vocabulary

`load_repo_policy` catches only `(UnicodeDecodeError, tomllib.TOMLDecodeError)` (repo_policy.py:597-602).
A file with deeply nested inline tables or arrays — *valid TOML surface, pathological depth* — makes
stdlib `tomllib` raise `RecursionError`, which escapes uncaught:

```
deep-nest-2000: UNCAUGHT RecursionError: maximum recursion depth exceeded
deep-arr-5000:  UNCAUGHT RecursionError: maximum recursion depth exceeded
  traceback frames: tomllib/_parser.py loads → key_value_rule (stdlib recursion)
```

This falsifies the module's own contract — module docstring: "every other defect is
:class:`RepoPolicyRefusal` carrying *all* the reasons"; `load_repo_policy` docstring: "every other
defect … is one :class:`RepoPolicyRefusal`" — and the brief's deliverable 1 ("structured refusals
… for … invalid TOML"). Effect is fail-closed (the policy is never accepted) but the failure is a
bare traceback, not a named refusal: any caller that handles refusals by catching `PaaError` gets
an unhandled crash instead, and the refusal is not ledger-writable. The spec's second sentence
("refused, not ignored") is about acceptance, so this is not a BLOCKER; but P1.2 is the
security-boundary gate and hostile artifacts are in scope. **Fix is one line**: add
`RecursionError` to the except tuple and name it ("TOML nesting too deep") — no band-aid, it
converts the crash into the promised refusal. House note: `report/schema.py:300-301`
(`read_report`) has the same-shaped gap (`OSError, json.JSONDecodeError` only), so this is a
house-wide robustness pattern, not a deviation introduced here — which is why MAJOR, not BLOCKER.

### R-W5-002 · MAJOR (report integrity) — the verbatim claim "196 passed" does not reproduce; actual is 338 passed

Report §11 and the ee3fd13 commit message both state:

```
[RAN] .venv/bin/python -m pytest tests/ledger/test_repo_policy.py tests/ledger -q
   -> 196 passed (3 × "...... [63/85/100%]" progress, exit 0)
```

Reviewer run of the **exact command** on this tree: **338 strict progress dots, exit 0** (per-file
collect sums agree: 35+17+28+21+12+21+49+5+21+70+53+6 = 338; `pyproject.toml` has no addopts that
deselect — only `asyncio_mode`). No subset of tests/ledger produces 126 non-repo-policy tests
(`196 − 70`), and tests/ledger was untouched by this task except for the new file, so no earlier
tree state yields 126 either. The claim is materially wrong in a FACT-regime verbatim summary.
**Mitigation:** the direction is conservative — more tests pass than claimed, none failed, the
scoped-green conclusion stands, and TREV-01 reproduced the *substantive* claims (70/70, 58/70
fail-before) — so this is report-integrity, not a code defect. **Required fix:** correct §11 (and
add a correcting FACT line; the commit message itself cannot be rewritten without rebase — a
report correction noting the wrong number is the honest treatment).

### R-W5-003 · MINOR (code) — `versions = []` is silently accepted as an empty tuple

`[[harness]] identity = 'x' versions = []` loads to `HarnessRule(identity='x', versions=())`. Every
other empty declaration in this loader is refused: `harness = []` ("declares no identities"),
`[tests] required = []` ("declares no commands"), `[trust] roots = []` ("must name exactly one
approved signer key"). An empty versions list under wildcard-only semantics ("only the wildcard
'*' is supported", :322-328) is meaningless — a declared identity allowed at *no versions* — and
it also contradicts the implementer report §15's own description ("only accepts `['*']`"). No
authority is granted (it is restrictive), hence MINOR. Suggested fix: refuse `[]` like the other
empty declarations, or document the semantics. Same family: `versions = ['*','*']` is accepted as a
duplicate-wildcard tuple — harmless, but inconsistent with the duplicate-identity refusal.

### R-W5-004 · MINOR (doc/contract) — the digest is called a "content address" but is path-dependent

`repo_policy_payload` includes `"source": str(policy.source)` (repo_policy.py:217), so the same
policy content at two paths yields **different** digests (probe: `70c293eb1f23ac85` vs
`db06409e3317ae76` for byte-identical files at different paths). Both the code docstring
(:234 "The policy's content address") and ADR-0057 Consequences ("so a consumer can pin a policy
by content address") call this a content address — it is a *content + source* identity. Not an
integrity hole (digests remain deterministic; the ledger hash chain stays the integrity layer), but
a consumer pinning "the policy" by digest would be surprised. Fix: either drop `source` from the
payload, or re-word both docstring and ADR to say the digest covers content **and** source path.
(Cross-ref: TREV-01's T-W5-002 "golden digest hex unpinned" is a different defect — no test pins
the digest *value*; mine is that the digest's *meaning* is mislabeled.)

### R-W5-005 · NIT (code) — non-string list-element refusals name the container, not the offender

`paths = [1, 2]` → "`[exclusions] paths must be a list of strings (got list)`"; the offending
*element* (`1`) is not named, unlike every other refusal in the file which names the exact token.
The spec's naming requirement is about unknown keys/unsupported capabilities, so this is polish,
not a violation. Similarly `permissions = [2024-01-01]` (a TOML date inside the list) renders as
"got list" — the date leaked harmlessly into a type refusal (probe-verified), but the operator
must re-inspect the list to find why.

### R-W5-006 · NIT (code/doc) — glob-shaped exclusions and `identity = '*'` accepted with no documented matching semantics

Probes: `paths = ['**/*']` accepted (would exclude everything if a consumer expands globs);
`identity = '*'` accepted verbatim. Neither grants authority the runtime lacks (exclusions reduce
capture; the recorder records argv and any future identity match is the consumer's semantics), but
the module docstring/ADR are silent on whether exclusion strings are literals or glob patterns, and
a future glob-matching consumer would turn `identity = '*'` into allow-all. Recommend one sentence
in the ADR (or module docstring): exclusion entries and harness identities are matched literally;
`*` is reserved for `versions` only.

### R-W5-007 · NIT (code) — no size bound on the policy read

`path.read_bytes()` (:592) has no size bound; a multi-GB file ends in an uncaught `MemoryError`
(a 50 MB all-comment file parsed fine in ~1s). The path is operator/CI-controlled and the house
pattern (`read_report`) is equally unbounded, so this is a note, not a defect to fix now.

## 4. Claims audit — reports/w5-impl/W5-IMPL-01-T-013.md (audited against findings already in hand)

1. **"fail-before: gate disabled → 58/70 FAILED"** — **VERIFIED**. The described mechanism (one
   line `if reasons:` → `if False and reasons:`, gate-only change) reproduces the count exactly by
   arithmetic over the test file: 5 (version gating) + 9 (unknown keys) + 12 (ceiling minus the
   constants-import survivor) + 11 (types) + 10 (traversal) + 2 (duplicates minus the
   tomllib-survivor) + 9 (missing groups/aggregation) = 58; survivors = 12 (4 golden + 4
   missing-vs-broken + 2 unreadable + 1 constants-import + 1 duplicate-TOML-table), matching §7's
   described survivor classes ("parse/os-level … plus golden/immutability/digest" — 12 total). The
   70/70 claim verified by reviewer run.
2. **"the authority-ceiling constants"** — **VERIFIED**. All six constants checked against the
   owning subsystems' source: `SUPPORTED_CAPTURE_TIERS == (EVIDENCE_TIER,)` with
   `observe/bundle.py` `EVIDENCE_TIER = "T1"` and the verifier's non-T1 refusal present;
   `SUPPORTED_HARNESS_MODES` = the `PROFILE_SPECS.recorder_mode` values `{accept_edits, ask, plan}`
   with `recorder/core.py` `POLICY_MODES` indeed containing `bypass` (the sharp case is real);
   `MAX_TRUST_ROOTS = 1` matching the single `--trust` option; `CAPTURE_BYTES_FLOOR/CEILING` =
   4096/8 MiB matching `config.py` `Field(default=8 * 1024 * 1024, ge=4096)`.
3. **"no CLI verb" decision** — **VERIFIED** consistent: the brief itself forbids `cli/**` and
   states the spec does not require one; ADR-0057 Decision 5 records it; no cli file in the diff.
4. **"196 passed" (§11 + commit message)** — **FALSIFIED** → R-W5-002 (actual 338, exit 0).
   TREV-01 audited the three claims above but did not audit this line; reviewer's run settles it.
5. Other spot-checks: "mypy src → 267 source files" consistent with the regenerated README count
   (267 files, +644 src lines = `repo_policy.py`); "70 tests in 10 classes" matches the file;
   citation facts inside refusal messages (file:line pointers to config.py/observe/bundle.py/
   attest/bundle.py/recorder/record.py/cli/attest.py) all resolve to the described facts;
   ADR example == golden fixture **byte-identical** (programmatic comparison: True);
   README diff is the status block only; commit trailers present; write-set clean.

## 5. Checked and clean (explicit — what I attacked and found no defect in)

- **Unknown-key gating:** top-level, per-group, per-`[[harness]]`-entry keys refused by name
  (probe: `max_tokens`, `min_tier`, `auto_delete`, `cas`, `network`, `waive_after`, `optional`,
  `globs`, top-level `[hallucinated]`); dotted-key smuggle (`capture.extra = 1` inside `[capture]`)
  and sub-table redefinition (`[capture.sub]`) both land as named unknown keys. No typo'd key
  passes anywhere I could construct.
- **Version gating:** missing / wrong-type (int, bool, date) / future / case-shift all refused; no
  negotiation, no fallback; the final `document["policy_version"]` is unreachable while version is
  bad (reasons guarantee it).
- **TOML surface:** duplicate tables and duplicate keys → `TOMLDecodeError` → named refusal (probe
  + test); BOM → refused; NUL → refused; non-UTF-8 → `UnicodeDecodeError` caught and named;
  datetime/date values leak only into type refusals (never accepted anywhere, all groups probed);
  bool-as-int budget trap explicitly handled (:534).
- **Path exclusions:** absolute, `\\`, drive-colon (any colon — also kills `file://` shapes), tilde,
  and `..` segments across both separators refused; TOML literal-escape smuggling refused; blank
  entries refused. `.`-segments and `..x`-style names accepted (harmless literal filenames).
- **Aggregation honesty:** one pass collects all reasons (probe: 9+ reasons in a single refusal);
  `RepoPolicyMissing` vs `RepoPolicyRefusal` distinction implemented and tested, including the
  directory case; TOCTOU between `is_file` and `read_bytes` lands in the OSError→refusal path.
- **No swallowed errors, no suppressions:** both `except` clauses re-raise as typed refusals with
  the original exception named; `cast` uses are post-check narrowings; the three `# type: ignore`s
  are on deliberate negative-test lines (frozen-dataclass mutation, pydantic metadata probe) —
  house-consistent (55 test files use the same idiom).
- **Immutability:** frozen slots dataclasses, tuple/frozenset members; `gated_permissions` resolved
  to `Permission` tokens at load (unknown tokens refused by name — probe `PERM_LAUNCH_MISSILES`);
  gating only ever *adds* to the sensitive set, so the approvals group cannot loosen anything.
- **ADR-0057:** supersedes plan §L Q11 explicitly and correctly (Q11 was recorded DEFERRED to
  T-013 with "ADR-0030 says no PyYAML"); consistent with ADR-0030's compose-reader lesson; records
  the no-committed-`.paa/policy.toml` choice with the right reasoning (self-referential authority)
  and honors it (no `.paa/` file in the diff); next number after 0056; the nine-group ceiling table
  matches the code.
- **Scoped checks:** `.venv/bin/python -m pytest tests/ledger/test_repo_policy.py -q` → 70 passed;
  `.venv/bin/python -m ruff check src/paa/ledger/repo_policy.py tests/ledger/test_repo_policy.py`
  → All checks passed. (Reviewer also ran `tests/ledger/test_repo_policy.py tests/ledger -q` to
  settle the §11 claim — see R-W5-002; not the full suite, tests/conventions skipped per brief.)

## 6. Unverified items (honest scope boundary)

- `mypy src` (claimed 0 issues / 267 files) — not rerun by reviewer (outside my scoped allowance).
- Citation lock (`tests/conventions/test_docs_references.py`, claimed 11 passed) — not rerun; no
  citation discrepancy surfaced in any file I opened.
- The source of the "196" figure (R-W5-002) — cannot be reconstructed from any tree state I can
  compute; the implementer would need to explain which run produced it.
- W4's COMMS-noted `[UNKNOWN]` live-runner semantics are outside T-013's scope and unchanged here.

## 7. Convergence with W5-TREV-01

I read the COMMS tail (through 2026-12-14T20:41:00Z, the W5-TREV-01 DONE line) only after all
findings/probes above were complete. Independent convergence: my R-W5-001 == TREV's T-W5-001
(deep-nest RecursionError, MAJOR) — two reviewers, two probe paths, same defect; my R-W5-004
(digest mislabeled "content address") is complementary to TREV's T-W5-002 (digest hex unpinned).
Novel here and absent from TREV: R-W5-002 (the 196 count), R-W5-003 (`versions = []`), R-W5-005
through R-W5-007.

## 8. Required before merge (for ORCH)

1. R-W5-001: add `RecursionError` to the loader's except tuple with a named refusal (one line +
   one test — the test absence is TREV's T-W5-001 record; do not duplicate fix work blindly,
   coordinate with the TREV repair item).
2. R-W5-002: correct the §11 count in the implementer report (a dated correction noting 338 passed
   exit 0, reviewer-verified; the commit message error noted, not rebased).
3. R-W5-003/R-W5-004: two small decisions — refuse-or-document `versions = []`; reword-or-drop
   `source` in the digest payload. Either is a small follow-up; NITs may ride the next touching
   commit.
