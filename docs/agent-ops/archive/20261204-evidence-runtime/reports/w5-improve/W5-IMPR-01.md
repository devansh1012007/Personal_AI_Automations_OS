<!-- ORCH-DIGEST:START -->
agent: W5-IMPR-01 | task: T-013 improve (apply W5-REV-01 + W5-TREV-01 findings to the repository policy loader) | status: DONE
verdict: ALL MAJORS FIXED / minors fixed-or-dispositioned | counts: scoped 80/80 (was 70, +10), tests/ledger 348 exit 0 (338 baseline + 10 new), ruff clean both files, mypy src 0 (267 files), status regenerated
top fixes: R-W5-001+T-W5-001 deep-nest RecursionError now a named refusal at the parse boundary; R-W5-002 the "196 passed" claim corrected via this report + one COMMS line (actual 338, own baseline reproduced); new MAX_POLICY_FILE_BYTES=1MiB bounded read; versions=[] stance pinned as REFUSE
files_changed: 4 code/adr (repo_policy.py, test_repo_policy.py, adr/0057 one-sentence reword, README status regen) + 2 ops docs (this report, COMMS append)
commits: code ef40649 + docs commit (this report + COMMS CORRECTION line)
tests_added: 10 (deep-nest refusal, oversize refusal, empty-versions stance, duplicate-wildcard, digest hex+payload pin, budget-float, budget-datetime, UTF-8 BOM, comment-only, unicode-key verbatim) — fail-before quoted for the 4 behavior fixes; the 6 pin tests pin already-correct behavior (no fail-before applies)
dispositions: FIXED R-W5-001/T-W5-001, R-W5-002 (correction), R-W5-003/T-W5-004, R-W5-007/T-W5-005, R-W5-004 (wording), T-W5-002, T-W5-003; DEFERRED R-W5-005 (NIT, reason), R-W5-006 (NIT, reason), T-W5-006 remainder (CRLF, symlink — reasons); out_of_scope: same-shaped RecursionError gap in report/schema.py read_report (different module, not in write-set)
confidence: high — every behavior fix has a quoted fail-before run against the pre-fix loader on this tree; acceptance commands run verbatim post-fix
<!-- ORCH-DIGEST:END -->

# Improve report — W5-IMPR-01 — T-013 (repository policy loader)

Branch `evrt/w5-repo-policy` (verified `git branch --show-current` before every commit; nothing
pushed). Applies W5-REV-01 + W5-TREV-01 to `src/paa/ledger/repo_policy.py` and
`tests/ledger/test_repo_policy.py`. Write-set honored exactly; full suite never run.

## 1. Commits

- Code commit: `ef40649` — `src/paa/ledger/repo_policy.py`, `tests/ledger/test_repo_policy.py`,
  `docs/adr/0057-repository-policy-file.md` (one-sentence digest reword, R-W5-004), `README.md`
  (status regen; line counts changed: repo_policy.py 645→714, test file 538→667).
- Docs commit: this report + the COMMS.md CORRECTION line (the commit itself; no self-named SHA).
- Note: COMMS.md carried two already-appended-but-uncommitted reviewer DONE lines
  (W5-REV-01 20:24:24Z, W5-TREV-01 20:41:00Z) in the working tree before my append; committing
  COMMS.md includes them — they are the campaign's own records, left for me to carry, and this
  is disclosed here rather than silently dropped or re-orderable (append-only log).

## 2. Per-finding dispositions

### R-W5-001 + T-W5-001 (MAJOR) — deep-nest TOML bomb escaped as raw RecursionError — FIXED

Root fix at the loader's parse boundary (`load_repo_policy`): a dedicated `except RecursionError`
arm after the `(UnicodeDecodeError, tomllib.TOMLDecodeError)` arm converts the escape into the
refusal vocabulary, honest and bounded:

> policy file is too deeply nested/structured to parse safely (RecursionError: maximum recursion
> depth exceeded) — the parser hit its recursion limit before it could name a defect

Module contract restored: every defect is a `RepoPolicyRefusal`; the refusal rides `reasons`/
`source`/`kind` and is ledger-writable like every other. `MemoryError` needs no separate arm: the
new `MAX_POLICY_FILE_BYTES` read cap (R-W5-007) bounds the input to 1 MiB, below any realistic
parser memory blow-up — disposition recorded here rather than adding an untestable catch.

**Fail-before (honest mechanism, verbatim)** — new test `test_deep_nesting_bomb_refused_not_crashed`
run against the pre-fix loader (constant-only staging commit not landed; behavior absent):

```
E           RecursionError: maximum recursion depth exceeded
../../.local/.../tomllib/_parser.py:286: RecursionError
!!! Recursion error detected, but the origin of the recursion could not be located.
FAILED tests/ledger/test_repo_policy.py::TestHostileFileBounds::test_deep_nesting_bomb_refused_not_crashed
```

(100k-deep array `"["*100_000 + "]"*100_000`; raw traceback escaped `pytest.raises(RepoPolicyRefusal)`.)

### R-W5-002 (MAJOR) — implementer report's "196 passed" does not reproduce — CORRECTED

I cannot edit the committed implementer report (`22f2498` — immutable history; a rewrite would
need a forbidden rebase). Treatment: **CORRECTION recorded here** + **one single-line CORRECTION**
appended to `COMMS.md` referencing §11 of `reports/w5-impl/W5-IMPL-01-T-013.md`. My own baseline
run of the exact scoped command **before** any of my edits, on this tree:

```
[RAN] .venv/bin/python -m pytest tests/ledger -q   (pre-improve baseline)
   -> exit 0; progress-only output (this repo's pytest -q prints no summary line):
      4 × 72 dots + 50 dots = 338 tests, all passing
```

338 — matching the reviewer's count, not the claimed 196. Post-improve the same command yields
**348** (338 + my 10 new tests), exit 0 — see §3. Direction was conservative (more passed than
claimed, none failed), so the scoped-green conclusion stands; the verbatim number was the defect.

### R-W5-003 + T-W5-004 (MINOR) — `versions = []` silently accepted — FIXED (stance: REFUSE)

Pinned stance, chosen for consistency: every other empty declaration in this loader is refused
(`harness = []`, `[tests] required = []`, `[trust] roots = []`) — so an empty versions allow-list
is refused as **"grants nothing yet declares an allow-list"**:

> [harness] versions declares an empty allow-list — it grants nothing; omit the key entirely (the
> wildcard is the default) or declare ['*']

Same finding family, fixed in the same arm: duplicate entries (`['*','*']`) refused like duplicate
identities. Fail-before verbatim: `Failed: DID NOT RAISE RepoPolicyRefusal` for both
`test_empty_versions_allow_list_refused` and `test_duplicate_wildcard_versions_refused`
(probe-accepted before, refused now). Pinned by `TestHarnessVersionsStance` (2 tests).

### R-W5-007 + T-W5-005 (MINOR) — no oversize cap — FIXED (bounded read)

New named constant `MAX_POLICY_FILE_BYTES: Final[int] = 1_048_576` (1 MiB, ~1000× the largest
honest policy; the documented example is <1 KB). The loader stats the file and refuses **before
buffering**, then re-checks `len(raw)` after the read (TOCTOU growth still binds); both paths share
one named refusal (`_oversize_refusal`):

> policy file is 1121288 bytes, over the MAX_POLICY_FILE_BYTES limit of 1048576 bytes — a policy is
> a small declaration, not a data blob

Fail-before verbatim: a **valid** 1.12 MiB policy (comment padding + golden) loaded today —
`test_oversized_policy_refused_before_parse`: `E  Failed: DID NOT RAISE RepoPolicyRefusal`. The
test additionally asserts the refusal is a size refusal (`"invalid TOML" not in reason`), i.e. the
file is never parsed. ADR-0057 was left untouched for this decision (it lives in code docs; the
ADR's nine-group ceiling table is unaffected).

### R-W5-004 (MINOR) — digest mislabeled "content address" — FIXED (wording; payload unchanged)

Chose re-word over dropping `source` (dropping would change digest values — a breaking change to
payload v1). `repo_policy_digest` docstring now states it is a **content-and-origin identity, NOT a
pure content address** (byte-identical content at two paths digests differently, by design — where
the declaration lives is part of what was validated). ADR-0057 Consequences got the matching
one-sentence reword ("pin a policy by digest … content-and-origin identity, not a pure content
address"). No behavior change, no digest change.

### T-W5-002 (MINOR) — digest hex + payload construction unpinned — FIXED (pin test)

`TestTheGoldenDigestIsPinned` pins the exact payload dict (all 12 keys, exact values, sorted
`gated_permissions`) and the digest hex **at a fixed source path** via `dataclasses.replace` —
necessary correction to the sketch as written: the payload includes the source path, so a literal
hex pin against `tmp_path` could never hold. Reviewer hex recomputed on this tree and pinned:
`eb942fbf3a126ec4d757abc6fcf3f0294d857209ae82c4c40a8f94ac82204c23`. Pin test — passes before and
after by construction; no fail-before applies.

### T-W5-003 (MINOR) — float/datetime budget coercion unpinned — FIXED (pin tests)

Probe-verified before touching code: both are already refused (`must be an integer (got float)` /
`(got datetime)`); the gap was tests. Added param cases `budget-float`
(`max_capture_bytes = 8388608.0`) and `budget-datetime` (`= 1979-05-27T07:32:00Z`) to
`TestTypeMismatches`. No fail-before applies (pins existing correct behavior).

### T-W5-006 (NIT) sketches — 3 added, 2 deferred

- ADDED (pins, pass before & after): `test_utf8_bom_refused`, `test_comment_only_file_refused`,
  `test_unicode_unknown_key_is_named_verbatim` (`hällucinated` named verbatim — no mojibake).
- DEFERRED `test_crlf_policy_loads_identically`: the sketch as written is **wrong**, not just
  expensive — the payload includes the source path, so two files at different paths can never share
  a digest; the meaningful CRLF pin (same path, swapped line endings, same fixed-source digest) is
  marginal value for the window. Recorded for the next touching commit.
- DEFERRED `test_policy_via_symlink_documents_follow`: pins `is_file()` symlink-following, which is
  stdlib behavior with platform variance (Windows symlink privileges); documents caller-side
  responsibility only. Not worth CI surface in this window.

### R-W5-005 (NIT) — non-string list elements name the container, not the offender — DEFERRED

Reason: pure polish (fail-closed is intact — the container type refusal still refuses); naming the
offending element means threading element-type checks through every `_is_string_list` call site
(7 sites) — real diff surface in a security-gate module inside an 18-minute improve window. The
spec's naming requirement concerns unknown keys/unsupported capabilities, which are all named.
Owner may ride the next touching commit.

### R-W5-006 (NIT) — glob/identity matching semantics undocumented — DEFERRED

Reason: the fix is a *semantic declaration* ("exclusion entries and identities match literally;
`*` reserved for `versions`") that no in-tree consumer currently exercises — no exclusion
consumer expands globs today, and inventing binding matching semantics unilaterally in an improve
window risks wrong-once-recorded decisions. Recommended as a one-sentence owner-approved ADR/doc
addition.

### out_of_scope_findings

- `report/schema.py:300-301` (`read_report`) has the same-shaped `RecursionError` gap (W5-REV-01
  §3 house note). Different module, outside my write-set — recorded for its owner; T-013's fix
  here is the pattern to copy.
- ee3fd13's commit message carries the same wrong "196" — noted, not rebased (R-W5-002).

## 3. Acceptance checks (verbatim, post-fix)

```
[RAN] .venv/bin/python -m pytest tests/ledger/test_repo_policy.py -q
   -> exit 0; 72 dots + 8 dots = 80 passed (was 70; +10 new)
[RAN] .venv/bin/python -m pytest tests/ledger -q
   -> exit 0; 4 × 72 dots + 60 dots = 348 passed (338 baseline + 10 new; no summary line —
      this repo's pytest -q prints progress only)
[RAN] .venv/bin/python -m ruff check src/paa/ledger/repo_policy.py tests/ledger/test_repo_policy.py
   -> All checks passed!  (after fixing 2 sort-order nits my insertions introduced — ruff --fix)
[RAN] .venv/bin/python -m mypy src
   -> Success: no issues found in 267 source files
[RAN] .venv/bin/python scripts/status.py --write
   -> status: wrote generated block to README.md  (1-line status change: file/line counts)
```

Fail-before run (pre-fix loader, new behavior tests only):

```
[RAN] .venv/bin/python -m pytest tests/ledger/test_repo_policy.py -q -k "HostileFileBounds or HarnessVersionsStance"
   -> exit 1; FAILED ...::TestHarnessVersionsStance::test_empty_versions_allow_list_refused
              FAILED ...::TestHarnessVersionsStance::test_duplicate_wildcard_versions_refused
              FAILED ...::TestHostileFileBounds::test_deep_nesting_bomb_refused_not_crashed  (raw RecursionError)
              FAILED ...::TestHostileFileBounds::test_oversized_policy_refused_before_parse (DID NOT RAISE)
```

## 4. Files changed

| File | Change |
| --- | --- |
| `src/paa/ledger/repo_policy.py` | parse-boundary `RecursionError` → named refusal; `MAX_POLICY_FILE_BYTES` + stat/TOCTOU bounded read; `versions=[]`/duplicate-wildcard refusals; digest docstring reword; module docstring bullets; `__all__` +1 |
| `tests/ledger/test_repo_policy.py` | +10 tests (4 new classes/cases: `TestHostileFileBounds`, `TestHarnessVersionsStance`, `TestTheGoldenDigestIsPinned`, unicode-key; +2 budget param cases); 538→667 lines |
| `docs/adr/0057-repository-policy-file.md` | one-sentence digest reword (R-W5-004) — no decision table change |
| `README.md` | status regen (counts) |
| `docs/agent-ops/.../COMMS.md` | ONE single-line CORRECTION (R-W5-002) |
| `docs/agent-ops/.../reports/w5-improve/W5-IMPR-01.md` | this report |
