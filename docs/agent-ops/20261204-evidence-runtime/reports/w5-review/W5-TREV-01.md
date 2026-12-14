<!-- ORCH-DIGEST:START -->
agent: W5-TREV-01 | task: T-013 (test review of the repository policy loader tests) | status: DONE
verdict: APPROVE-WITH-CHANGES | severity: BLOCKER 0 / MAJOR 1 / MINOR 4 / NIT 1
counts: 70/70 tests claimed = 70 collected, 70 passed ×2 runs (deterministic); ruff clean on both files; 13 mutation classes judged — 9 CAUGHT, 1 PARTIAL, 3 NONE; 3 impl-report claims audited — all 3 supported (incl. fail-before 58/70 arithmetic reproduced exactly); 1 impl claim dented (§8 "hostile file yields the same reasons deterministically" — deep-nest RecursionError escapes)
top risks: R1 T-W5-001 deep-nesting TOML bomb crashes the loader with a raw RecursionError outside the refusal vocabulary (probe-verified; untested hostile class, sketch would fail today); R2 T-W5-002 golden digest hex unpinned (payload-construction drift invisible); R3 T-W5-003 float/datetime budget coercion unpinned
files_changed: 1 (reports/w5-review/W5-TREV-01.md NEW — review only, no code touched)
confidence: high (suite run twice by reviewer; hostile probes executed against the real loader; runtime-fact citations spot-checked in source)
last_comms_line_read: 2026-12-14T19:54:15Z (ORCH WAVE-START wave 5)
<!-- ORCH-DIGEST:END -->

# Test review — W5-TREV-01 — T-013 `tests/ledger/test_repo_policy.py`

Reviewed work product: `tests/ledger/test_repo_policy.py` (NEW, 538 lines) as the tests for
`src/paa/ledger/repo_policy.py` (NEW, 645 lines), base `b5dd53d`..HEAD (`ee3fd13`). READ-ONLY
review: no code changed. Judge: would these tests catch real bugs?

## 1. Verdict

**APPROVE-WITH-CHANGES** — BLOCKER 0 / MAJOR 1 / MINOR 4 / NIT 1.

The suite is genuinely strong work product: 10 class-per-invariant groups, 70 collected items,
every refusal class asserted with the offending token's name in `reasons`, the authority ceiling
pinned to the *owning subsystems' constants by import* (not re-declared), zero mocks, real
`tomllib` parse path on real files in `tmp_path`, real `chmod`-based unreadable case with an
honest root skipif, and a fail-before claim whose arithmetic I reproduced exactly (§4). The gaps
are one untested hostile class that also falsifies a report claim (MAJOR), plus unpinned
behaviors a future refactor could silently change (MINORs).

## 2. Reviewer runs (scoped, read-only)

```
[RAN] .venv/bin/python -m pytest tests/ledger/test_repo_policy.py -q   (×2)
   -> run 1: 70 passed [100%]; run 2: 70 passed [100%] — deterministic
[RAN] .venv/bin/python -m pytest tests/ledger/test_repo_policy.py --collect-only -q
   -> tests/ledger/test_repo_policy.py: 70  (claim "70 tests" exact)
[RAN] .venv/bin/python -m ruff check tests/ledger/test_repo_policy.py src/paa/ledger/repo_policy.py
   -> All checks passed!
[RAN] hostile probes against the real loader (temp files, not the repo):
   deep-nested array ("[" × 100000)  -> RecursionError ESCAPES (not RepoPolicyRefusal)
   max_capture_bytes = 8388608.0     -> REFUSED "must be an integer (got float)"
   max_capture_bytes = 1979-05-27T07:32:00Z -> REFUSED "must be an integer (got datetime)"
   [[harness]] versions = []         -> ACCEPTED (asymmetric vs ["1.2.3"] refusal)
   UTF-8 BOM prefix                  -> REFUSED "invalid TOML" (tomllib's no-BOM stance)
   comment-only file                 -> REFUSED, 9 named reasons (version + 8 groups)
   ["hällucinated"] unknown table    -> REFUSED, name rendered verbatim
   golden digest (reviewer-computed) -> 12d616a1a944eb4eed33f69c6883c1a7406e37ce2f1d5261c15ff8f4c2b07de3
```

## 3. Mutation table (binding: plausible bug → catching test)

| # | Plausible bug | Caught by | Result |
| --- | --- | --- | --- |
| M1 | Unknown top-level key accepted as extra data (extras check dropped) | `TestUnknownKeysRefusedByName.test_unknown_top_level_key_is_named` (exact reason string) | CAUGHT |
| M2 | Unknown *nested* key accepted inside a group | 8 parametrized `test_unknown_nested_key_is_named` cases, one per group | CAUGHT |
| M3 | Wrong version passes (`==` dropped / prefix match / int coercion) | `TestVersionGating` ×5: empty, no-version, `paa-repo-policy/2`, `policy_version = 1`, case-shift; asserts `REPO_POLICY_VERSION` named in the refusal | CAUGHT |
| M4 | Authority ceiling bypassed via a *renamed* key (`max_bytes`, `root`, `waive`) | rename ⇒ unknown ⇒ named: M2's `[budgets] max_tokens`, `[trust] cas`, `[approvals] waive_after` cases | CAUGHT |
| M5 | Traversal path normalized into acceptance (`resolve()` first, `..` stripped) | `TestTraversalShapes` ×8 (mid-path `..`, both separators, absolute/drive/tilde) + `test_toml_escapes_do_not_smuggle_traversal` | CAUGHT |
| M6 | bool-as-int budget (`True` → 1 through `isinstance(int)`) | `TestTypeMismatches[budget-bool]` — the sharpest type trap, explicitly pinned | CAUGHT |
| M7 | Approval waiver accepted (`required = false` / `'yes'`) | `TestTheAuthorityCeiling[waive-approvals]` + `TestTypeMismatches[required-str-bool]` | CAUGHT |
| M8 | `bypass` harness mode accepted (ceiling widened to the recorder's `POLICY_MODES`) | `test_bypass_harness_mode_refused` **and** `test_accepted_vocabularies_are_runtime_facts` (double pin: mode ∉ derived ceiling ∧ ceiling ⊆ `POLICY_MODES` ∧ bypass ∉ ceiling) | CAUGHT |
| M9 | Refusal swallows the offending key's name (generic message) | every refusal test asserts the needle (key name, value, repr'd path, `'claude'`) inside `reasons` | CAUGHT |
| M10 | Missing group silently defaulted | `TestAllNineGroupsRequired` ×8 (exact reason per group) + aggregate test counting ≥9 reasons | CAUGHT |
| M11 | Golden/payload drift (digest construction change, ordering change) | digest determinism + payload **key-set** only — the digest *hex* and exact payload *values* are unpinned | **PARTIAL → T-W5-002** |
| M12 | Deep-nesting TOML bomb (deep array ⇒ `RecursionError`) escapes the refusal vocabulary | **NONE** (probe-verified escape) | **NONE → T-W5-001** |
| M13 | float/datetime budget coercion introduced later (`int(x)`-style patch) | str/bool pinned; float/datetime **not** pinned by any test | **NONE → T-W5-003** |
| M14 | `versions = []` semantics flip (wildcard-equivalent ↔ refused) | **NONE** (probe: currently ACCEPTED; no test pins the stance) | **NONE → T-W5-004** |

## 4. Claims audit (W5-IMPL-01-T-013.md)

1. **"70 tests"** — SUPPORTED. `--collect-only` = exactly 70; 70 passed on both reviewer runs.
2. **"fail-before: gate disabled → 58/70 FAILED (§7)"** — SUPPORTED, arithmetic reproduced. The
   described disable (`if reasons:` → `if False and reasons:`) leaves exactly 12 survivors:
   7 parse/os-level (missing ×2, both-refusals-are-PaaError, broken-file invalid-TOML,
   undecodable, unreadable, duplicate-table via tomllib) + 4 golden/immutability/digest (the
   per-group parsers still return correct values for *valid* files with the gate off) + 1
   loader-independent vocabulary test. 70 − 12 = 58. The survivor list in §7 matches this
   decomposition exactly. Reversal property is real: a permissive dict-read revert fails every
   refusal class and every field-level assert.
3. **"authority ceiling as cited constants"** — SUPPORTED. Six constants, each citing its owning
   subsystem; citations spot-checked true: `observe/bundle.py:56 EVIDENCE_TIER = "T1"`;
   `recorder/core.py:87 POLICY_MODES = ("ask", "accept_edits", "plan", "bypass")` (bypass present
   in the recorder, absent from the profile-layer ceiling — the sharpest case, tested both as a
   refusal and as a vocabulary subset); `config.py:579 Field(default=8MiB, ge=4096)`;
   `cli/attest.py:373-375 --trust` single option (`MAX_TRUST_ROOTS == 1`);
   `ledger/profiles.py` recorder_modes plan/accept_edits/ask/None.
4. **DENTED claim (feeds T-W5-001)**: §8 "A hostile file yields the same reasons deterministically"
   and §16 "no blanket try/catch" — the deep-nesting probe raises a raw `RecursionError` that is
   neither a `RepoPolicyRefusal` nor caught, violating the module contract "every other defect is
   `RepoPolicyRefusal`". §10's performance note covers multi-*MB* cost but not multi-*thousand-
   depth* nesting.

## 5. Missing hostile classes — prioritized ready-to-write sketches

Per-group "file cannot grant more authority" proof status: version ✔ (`TestVersionGating`),
harness ✔ (bypass + pinned versions + vocabulary subset), capture ✔ (T2/T0/live + `EVIDENCE_TIER`
pin), trust ✔ (2 roots + `MAX_TRUST_ROOTS` pin), exclusions ✔ (traversal set = the blinding
authority), approvals ✔ (waiver + unknown token), budgets ✔ (over/under/bool + `ge`/default pin),
retention ✔ (auto/sync); `[tests]` is restriction-only by design (grants nothing — no ceiling to
prove; only its shape, where the blank-command refusal is untested, folded into T-W5-006).

| P | Sketch (name) | Assertion (ready to write) | Severity link |
| --- | --- | --- | --- |
| P1 | `test_deep_nesting_bomb_refused_not_crashed` — file body: `"x = " + "["*100_000 + "]"*100_000` + valid golden remainder | `pytest.raises(RepoPolicyRefusal)` with "invalid TOML" or a named depth reason; **fails today**: `RecursionError` escapes — this test *is* the impl repair driver | T-W5-001 (MAJOR) |
| P2 | `test_float_budget_refused` — `max_capture_bytes = 8388608.0` | refusal contains `"must be an integer (got float)"` | T-W5-003 (MINOR) |
| P2 | `test_datetime_budget_refused` — `max_capture_bytes = 1979-05-27T07:32:00Z` | refusal contains `"got datetime"` (TOML-native type never coerced) | T-W5-003 (MINOR) |
| P2 | `test_the_digest_value_is_pinned` — golden | `repo_policy_digest(p) == "12d616a1a944eb4eed33f69c6883c1a7406e37ce2f1d5261c15ff8f4c2b07de3"` and `repo_policy_payload(p) == {…exact literal…}` (reviewer-computed hex above) | T-W5-002 (MINOR) |
| P3 | `test_oversized_policy_refused` — e.g. 16 MiB of repeated table entries | `pytest.raises(RepoPolicyRefusal)` naming a size ceiling (requires an impl cap — none exists today; `read_bytes` is unbounded) | T-W5-005 (MINOR) |
| P3 | `test_empty_versions_list_stance_is_pinned` — `[[harness]] versions = []` | pin the decided stance explicitly (today: ACCEPTED as wildcard-equivalent — asymmetric vs `["1.2.3"]` refusal) | T-W5-004 (MINOR) |
| P3 | `test_utf8_bom_refused` — `b"\xef\xbb\xbf" + golden` | refusal "invalid TOML" (pins tomllib's no-BOM behavior against a later BOM-stripping patch) | T-W5-006 (NIT) |
| P3 | `test_comment_only_file_refused` — `"# nothing\n"` | refusal contains "missing required key: policy_version" | T-W5-006 (NIT) |
| P4 | `test_crlf_policy_loads_identically` — golden with `\r\n` | loads; digest equal to the LF golden's | T-W5-006 (NIT) |
| P4 | `test_unicode_unknown_key_named_verbatim` — `["hällucinated"]` | refusal names `hällucinated` unchanged (no mojibake/ASCII slicing) | T-W5-006 (NIT) |
| P4 | `test_policy_via_symlink_documents_follow` — symlink → valid file | pins that `is_file()` follows symlinks (documents caller-side responsibility) | T-W5-006 (NIT) |

Also unpinned (fold into NIT): blank trust root `roots = [" "]`, duplicate
`[approvals] permissions`, missing `required` inside a present `[approvals]`, blank
`[tests] required = ['  ']`, `harness = []` inline empty array ("declares no identities"), and
the `str`-path overload of `load_repo_policy` (every test passes `Path`).

## 6. Findings

- **T-W5-001 (MAJOR)** — Hostile class untested AND loader contract hole: a deeply nested TOML
  array escapes with a raw `RecursionError` (probe-verified, 100k depth), not a
  `RepoPolicyRefusal`. The suite has no deep-nesting case, so the escape is invisible to CI, and
  the report's §8/§16 claims are dented. Fix is impl-side (convert to a named refusal or bound
  nesting) + the P1 sketch. Not BLOCKER: core refusal/ceiling behavior itself is thoroughly
  tested; this is a bounded-input edge outside the nine-group contract.
- **T-W5-002 (MINOR)** — Golden drift only partially pinned: digest determinism + payload key-set
  pass, but a change to payload *construction* (e.g. dropping `sorted()` on
  `gated_permissions`, altering `"v"`) changes downstream digests silently. Pin the hex + exact
  payload dict (sketch P2).
- **T-W5-003 (MINOR)** — TOML-native coercion traps unpinned: float and datetime budgets are
  correctly refused today but no test would fail if a coercion were introduced for exactly those
  types (str/bool are pinned).
- **T-W5-004 (MINOR)** — `[[harness]] versions = []` is accepted (probe) while `["1.2.3"]` is
  refused as unsupported; either stance is defensible, but nothing pins it, so a silent flip is
  invisible.
- **T-W5-005 (MINOR)** — No oversized-file refusal: `read_bytes()` unbounded; a 2 GB
  `policy.toml` is fully buffered and parsed. Spec doesn't demand a cap, so this is a
  hardening/test-sketch item, not a defect claim.
- **T-W5-006 (NIT)** — Small unpinned behaviors (all verified correct today): BOM, comment-only,
  CRLF, unicode key naming, symlink-following, blank/duplicate sub-cases, str-path overload.

## 7. Determinism / isolation / over-mocking / reversal

- **Determinism**: `tmp_path` fixtures everywhere; no network; no wall-clock, sleep, or
  `datetime.now`; the only env dependence is the honest root-`euid` skipif on the chmod test.
  Two reviewer runs: identical 70/70.
- **Over-mocking**: none — zero mocks/stubs/patches. Every case exercises the real `tomllib`
  parse path on a real file, and every refusal assertion checks a real raise
  (`pytest.raises(RepoPolicyRefusal)` + reason needles), plus a real `OSError` path (chmod 000)
  for unreadable.
- **Reversal**: verified. The claimed gate-disable leaves exactly the 12 tests that don't depend
  on the gate; a full permissive dict-read revert fails every refusal class and every
  field-level golden assert (~63/70). The suite would notice the loader reverting.

## 8. Reviewer files changed

`reports/w5-review/W5-TREV-01.md` (this file) — 1 file. No source, test, or config edits
(READ-ONLY review).
