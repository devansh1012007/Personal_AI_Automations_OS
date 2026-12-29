<!-- ORCH-DIGEST:START -->
agent: W1-IMPR-304-B | role: IMPR | task: W1-IMPR-304-B | issue: #304
status: DONE (R-304-001 MAJOR FIXED; one DEFERRED-DEPENDENCY escalated with its exact file list: the structured `option_kind`/`option_id` journal keys need a TOOL_CALL payload-version bump that does not live in the journal module alone)
code_commits: 871e1413 (the fix) + 74bf9b98 (malformed-toolCall pins), branch fix/304-acp-write-terminal-residual on top of 03a15e08 | files_changed: 7 (src/paa/acp/client.py, src/paa/cli/acp.py `--allow` help only, tests/acp/test_client_mediation.py, tests/acp/fake_agent.py, docs/adr/0053-acp-v1-minimal.md, CHANGELOG.md, README.md) — src/paa/coder/journal.py NOT touched (see §1 R-304-009)
tests: added 46 items (net +43 in tests/acp: 78 -> 121 in test_client_mediation.py; 3 old items folded into parametrised tables), changed 2 (the two `TestTheLedgerAttestsTheSelectedOption` asserts tightened to the exact new text); fail-before on 03a15e08's selector: 29 failed / 89 passed; scoped gate on HEAD: `pytest tests/acp tests/thread tests/conventions -p no:cacheprovider` -> 919 passed, 4 skipped; ruff 0 / mypy 0 on the 4 touched files; `scripts/status.py --check` OK
findings: BLOCKER 0 open | MAJOR 1/1 FIXED (R-304-001) | MINOR: R-304-002/003/006/008/010 FIXED by A, R-304-004 FIXED in my files + 1 line DEFERRED, R-304-009 harm CLOSED by the fix / keys DEFERRED-DEPENDENCY | NIT: R-304-007/012 DEFERRED (outside write-set), R-304-011 REJECTED (report-only); T001/T004 FIXED by A; T002/T003/T006/T007/T008 FIXED; T005 as R-304-009; T009/T010/T012 DEFERRED; T011 REJECTED
verdict: n/a (improver)
ownership_violations: none (`journal.py` left at `TOOL_CALL_PAYLOAD_VERSION = 2` on purpose — bumping it alone is not the safe part)
deferred_dependencies: (1) TOOL_CALL v2->3 bump for `option_kind`/`option_id` — exact list in §5; (2) `src/paa/cli/acp.py:398` "verified OpenCode ACP server" -> "version-pinned"; (3) row-text precision R-304-005/007/012 in `thread/harness.py` + `agents/manifest.py` (+ the D4 literal locked at `tests/thread/test_harness_rows.py:141`)
out_of_scope_findings: 2 (CHANGELOG rule tension, §6; `_select_permission_option` return arity unchanged so the other doors' reimplementations — INV-08 — need the same rule, CONTRACT posted)
least_confident_about: the symmetric `reject_always` decision (a lone standing refusal -> `cancelled`, not selected) — a judgement made by the same per-call argument, pinned but not operator-ratified
confidence: high on the selector (fail-before 29, reversal identical, 8 mutants all die incl. the implementer's own F-1 proposal and MU4) / med on live-opencode consequences of `cancelled` vs a reject option (D4: never run)
<!-- ORCH-DIGEST:END -->

# W1-IMPR-304-B · #304 · improvement: the option-selector bug (R-304-001) + journal attestation + leftovers

Worktree `/home/z/projects/PAA/wt/fix-304-acp-residual`, branch `fix/304-acp-write-terminal-residual`,
start HEAD `03a15e08` (W1-IMPR-304-A's real-wire-shape fix, base `69f76506`), end HEAD **`74bf9b98`**
(`871e1413` fix + `74bf9b98` pins). Operator D4 binding held: no live opencode run; the opencode
row's posture stays "unverified"; no row text touched. Worktree clean after every command.

Label convention: **FACT** = read in the worktree or reproduced by a command shown here;
**INFERENCE** = follows from cited facts but not exercised; **UNVERIFIED** = not checked.

## 0. Inputs read (in the brief's order) and what I verified before changing anything

briefs/W1-IMPR-304-B.md; briefs/W1-COMMON.md; templates/STANDING-ORDERS.md;
reports/w1-review/W1-REV-304.md (R-304-001..012); reports/w1-review/W1-TREV-304.md (R-304-T001..012,
P1/P2/P3 sketches); reports/w1-improve/W1-IMPR-304-A.md (§8 deferred items); AGENTS.md (573 lines).

- [VERIFIED `src/paa/acp/client.py:1011-1036` @03a15e08] the old selector: `wanted = _ALLOW_OPTION_KINDS
  if allow else _REJECT_OPTION_KINDS` with `_ALLOW_OPTION_KINDS = ("allow_once","allow_always")`, inner loop
  `for option in options` — the agent's order. Reproduced on the real frame before touching anything: the
  existing suite failed exactly 1 test once the selector changed (`test_an_allow_verdict_prefers_the_allow_option`,
  the one asserting `("selected","a","allow_always")` for a lone standing door) — the over-grant pin.
- [VERIFIED `src/paa/coder/permissions.py:230-251`] `ToolPermissionPolicy.__init__` has `mode`, `allow`,
  `deny`, `ask`, `edit_tools`, `mutating_tools` and nothing else; `[RAN grep -i "always|standing|scope|persist"
  src/paa/coder/permissions.py src/paa/cli/acp.py]` -> only prose hits ("an explicit deny always wins"). **No
  operator decision for a standing grant exists in the policy vocabulary** — so none is invented (brief rule).
- [VERIFIED `docs/adr/0046-coder-event-forward-compatibility.md:245-246`] "**No new fields inside an existing
  `v`** without bumping it in the same commit" (rule 4). [VERIFIED `src/paa/ledger/recovery.py:851`] the
  sweep's FAILED close hardcodes `"v": 2`; [RAN grep] ~10 test files pin `v == 2` on TOOL_CALL rows
  (§5) — the bump does NOT live in the journal module alone → ESCALATE, no stopgap (brief rule).
- [VERIFIED `tests/conventions/test_docs_references.py` + `src/paa/docsgraph.py:147-150`] the docs lock:
  `docs/Audit/agent-17-cli-api-acp.md:94` cites `tests/acp/test_client_mediation.py:194` (A re-pointed it to
  `test_close_kills_the_whole_session`) → **nothing before line 194 of the test file may shift**; no pinned
  anchor involves `cli/acp.py`, `client.py`, `journal.py` or ADR-0053. Kept: the test file's lines 1-194 are
  byte-identical to A's (the new module constants sit after `TestPermissionMediation`, new classes at the end).

## 1. Finding-by-finding disposition

| Finding | Sev | Disposition | Evidence / commit |
|---|---|---|---|
| **R-304-001** one-call ALLOW becomes a standing `allow_always` by agent order | **MAJOR** | **FIXED** | `client.py::_select_permission_option` takes only `allow_once` / `reject_once`, first usable *of that kind* wherever listed; standing kinds never returned in either direction; a standing door offered instead is refused by name in the DENIED row (§2.1). Fail-before **29 failed / 89 passed** on 03a15e08's selector (§3.1). `871e1413` |
| R-304-009 / R-304-T005 journal cannot tell once from always | MINOR | **harm CLOSED by the fix; structured keys DEFERRED-DEPENDENCY** | After the fix a COMPLETED row is *structurally* a one-call grant (the selector has no other allow kind to return — `client.py` journal branch `kind == _ALLOW_ONCE_KIND`), and every fail-closed DENIED row names the standing door's kind and id in plaintext in `reason`. `option_kind`/`option_id` as payload keys need TOOL_CALL v2→3 (ADR-0046 rule 4): the bump touches `ledger/recovery.py` + 9 test files + 3 docs outside my write-set → NEED posted 12:21:38Z with the exact list (§5). NOT stopgapped (no keys written at v2). |
| R-304-T002 the `once` pin is order-fitted; no ordering case | MAJOR | **FIXED** | 29 fail-before anchors: always-first → `once` at unit, `_dispatch` and real-pipe level; only-always → reject/cancelled + DENIED by name; id-less-once-next-to-always; one id under two kinds |
| R-304-T003 `test_an_allow_verdict_prefers_the_allow_option` asserts the over-grant | MAJOR | **FIXED** | rewritten as `lone-standing-door-is-not-the-allow-option` inside the parametrised table (never deleted); fails on the old selector |
| R-304-T006 `INVALID_PARAMS` branches unpinned | MINOR | **FIXED (pins)** | `test_an_empty_or_non_list_options_is_refused_before_any_row` (empty list / string / null) + `test_an_absent_or_non_object_tool_call_is_refused_before_any_row` (absent / string / null) — `INVALID_PARAMS`, no row. Pre-existing behaviour: they PASS on today's code (§3.3), by construction |
| R-304-T007 weak `optionId` guard (MU4 survived) | MINOR | **FIXED** | `test_only_an_object_with_a_nonempty_string_kind_and_id_is_a_door` (6 cases); [RAN against the MU4 mutant `if not option_id:` -> **3 failed** (int-id, bool-id, list-id)] |
| R-304-T008 / R-304-006 real-shape pin bypasses the wire | MINOR | **FIXED by A** (verified: `TestTheRealFrame` through `_dispatch`, int + string ids) | — |
| A's NEED 2: `--allow` help lacks the kind vocabulary | — | **FIXED** | `src/paa/cli/acp.py` `--allow` help (§2.4); rendered with `paa acp client --help` |
| A's NEED 1: ADR-0053 `:107`, `:158-159` cite `toolCall.name` | — | **FIXED** | both lines corrected in place; dated amendment appended (§2.5); `[RAN grep "toolCall.name\|no tool name\|tool name" docs/adr/0053-acp-v1-minimal.md]` -> nothing |
| R-304-002 / 003 / 008 / 010 live test: forwarded XDG, lifetime budget, skip reason, `written` | MINOR/NIT | **FIXED by A** (not re-litigated; the live module was not touched by me) | A's report §1 |
| R-304-004 leftover overclaim wording | MINOR | **FIXED in my files** (A: test header, live docstring) · `cli/acp.py:398` "Drive the verified OpenCode ACP server" → **DEFERRED** | outside the "`--allow` help" write-set; one-line NEED posted |
| R-304-005 claude `auto-accept` edits-only; opencode sentence about a door the row does not launch | MINOR | **DEFERRED** | `thread/harness.py` + `agents/manifest.py` row text, outside write-set; NEED posted |
| R-304-007 ephemeral "D4" id in product data; copies drifted | NIT | **DEFERRED** | same rows + `tests/thread/test_harness_rows.py:141` literal lock; NEED posted |
| R-304-011 report inaccuracies in W1-IMPL-304 | NIT | **REJECTED (nothing to fix in code)** | report-only inaccuracies in another agent's report; recorded, no tree change |
| R-304-012 bypass list omits `tools.write/edit: true` | NIT | **DEFERRED** | same rows (harness.py:883-884, manifest.py:489-490); NEED posted |
| R-304-T001 BLOCKER (fictional `toolCall.name`) | BLOCKER | **FIXED by A** (verified: the fixture `OPENCODE_EDIT_ASK` is the real shape; my new cases build on it) | — |
| R-304-T004 live no-ask outcome not attributable | MAJOR | **FIXED by A** (`judge_turn`) | — |
| R-304-T009 skip machinery / two opt-in vocabularies | MINOR | marker + single skip reason **FIXED by A**; vocabulary unification **DEFERRED** (out of scope) | — |
| R-304-T010 row test chain masks assertions | NIT | **DEFERRED** | `tests/thread/test_harness_rows.py`, outside write-set |
| R-304-T011 redundant negative asserts | NIT | **REJECTED (harmless)** | exact-equality already implies them; no change |
| R-304-T012 oversized ask ends the session | NIT | **DEFERRED** | pre-existing 4 MiB cap vs opencode `content`; a design decision (refuse-and-keep vs kill), not a one-liner |
| TREV P1-2/3/4 ordering, only-always, id-less-once | — | **FIXED** | the unit + wire tables above |
| TREV P1-5 journal attestation keys | — | **DEFERRED-DEPENDENCY** | as R-304-009 (exact list §5) |
| TREV P1-6 label-independent live selector | — | **FIXED by A** | — |
| TREV P2-2 reject ordering; decide a lone `reject_always` | — | **FIXED / DECIDED** | `reject_once` first wherever listed; a lone `reject_always` → `cancelled` (per-call refusal; no standing state minted), DENIED reason notes it |
| TREV P2-3 / P2-4 malformed asks / malformed option items | — | **FIXED (pins)** | 3 + 3 INVALID_PARAMS cases; `junk-around-the-door`, `junk-kinds`, `null-and-missing-id` |
| TREV P2-5 non-string truthy id | — | **FIXED** | MU4 killed (above) |
| TREV P2-6 / P2-7 | — | **FIXED by A** | — |
| TREV P2-8 fake agent speaks the real frame | — | **PARTIAL: `--options` added (the real opencode triple, standing first, over the real child)**; the generic `--ask-frame <file>` door **DEFERRED** (the real frame is already pinned through `_dispatch`; the standing-door cases now run over the real pipe) |
| TREV P2-9 row test one assertion per element | — | **DEFERRED** | outside write-set |
| TREV P2-10 `--mode accept_edits` on the ACP client | — | **DEFERRED** | A's FINDING (feature no-op; own issue: `coder/permissions.py` + `cli/acp.py`) |
| TREV P3-1 oversized ask | — | **DEFERRED** | as R-304-T012 |
| TREV P3-2 skip machinery | — | marker + single reason **FIXED by A**; vocabulary unification **DEFERRED** | — |
| TREV P3-3 case-variant labels | — | **REJECTED (moot)** | the policy keys on the schema enum `kind`; `"Edit"` is off-schema → refused by name (A's `off-schema` case pins it) |
| TREV P3-4 flood > 32 asks | — | **DEFERRED** | pre-existing #278 behaviour; not re-verified here |
| TREV P3-5 whitespace-only `optionId` | — | **REJECTED (deliberately unchanged)** | a non-empty string per the schema (`PermissionOption.optionId: string`); refusing it would invent a rule; selectable today and after — documented, not pinned |

## 2. Code changes per file, with rationale

### 2.1 `src/paa/acp/client.py` (+~170/−80 in two regions)

- **Constants (`:161-183`)**: `_ALLOW_OPTION_KINDS`/`_REJECT_OPTION_KINDS` (two-member tuples, membership =
  agent order) replaced by `_ALLOW_ONCE_KIND = "allow_once"`, `_REJECT_ONCE_KIND = "reject_once"`,
  `_STANDING_ALLOW_KIND = "allow_always"`. The comment states the rule (a verdict is per call; what `always`
  does inside opencode 1.19.6 — `permission/index.ts:143-151` `approved.push({permission, pattern: "*", allow})`)
  and why none is ever minted. The journal branch now reads `kind == _ALLOW_ONCE_KIND` — the selector and the
  branch share one constant, so a COMPLETED row IS a one-call grant by construction (M5 below dies on 11 tests).
- **`_door(option) -> tuple[str, str] | None` (new)**: the ONE classifier of a usable option — an object whose
  `kind` and `optionId` are both non-empty strings; everything else is not a door and not an error. The
  selector and the refusal reason both go through it, so they cannot disagree about "usable". `_doors(options)`
  lists them in the agent's order.
- **`_select_permission_option`**: first usable `allow_once` (allow verdict) / `reject_once` (deny verdict)
  **wherever it sits**; an allow verdict with no once door fails closed onto `reject_once`; else `cancelled`.
  The standing kinds are never returned, in either direction — a deny is per call too, and `reject_always`
  would mint the mirror of the over-grant: a standing refusal inside the agent that silences every later ask of
  that category (never mediated, never journalled, the operator's later `--allow` dead for the process).
  Return arity `(outcome, option_id, kind)` unchanged — the kind still attests which door was taken (one id may
  be offered under two kinds).
- **`_refusal_reason(decision, *, options, option)` (new, replaces `_fail_closed_reason`)**: the journalled
  text for every "no". Allow verdict: `{outcome}: {offer} (rule)` — the wire outcome FIRST (`failed closed onto
  the reject_once option 'reject'` / `answered with the cancelled outcome`), then the agent's offer read through
  `_doors`: `the agent offered only the standing allow_always option 'always'` | `the standing allow_always
  option 'always' and an id-less allow_once option` | `the agent's allow_once option carries no usable
  optionId` | `the agent offered no allow option`; the rule `(one call per allow, never a standing grant)`
  last so the 200-char bound can only cut it, never a name. [RAN the texts] with opencode's own ids: 189 / 174 /
  199 / 115 / 121 chars — all whole. Deny verdict: `_denial_reason(decision, wire=…)` with a `cancelled`
  clause placed right after the policy's own reason and before the remediation clause (ASK + cancelled is 246
  chars → the remediation tail is cut, the facts lead).
- **`_shown(option_id)`**: echoed ids go through `_truncate_field(…, 64)` — redacted and bounded, as A did for
  `kind`. The old text echoed the agent's `optionId` unredacted into the ledger (a secret-shaped id would land
  in a row). Pinned: `sk-proj-…` → `'***REDACTED***'`; a 500-char id → bounded; M7 (no redaction) dies.
- **`_MAX_KIND_CHARS` → `_MAX_ECHO_CHARS`** (A's constant, 2 users): renamed because it now bounds ids too;
  value and behaviour unchanged.
- **Module docstring + `_mediate_permission` docstring**: "an allow selects its one-call allow option — never a
  standing `allow_always`" replaces "an allow selects its allow option" (R-304-009's "never … always" claim is now
  true of the code, not of opencode's list order).

### 2.2 `tests/acp/test_client_mediation.py` (+557/−?) — lines 1-194 untouched (docs lock)

- `TestOptionSelection` (5 → 24 items): the module constants `_ONCE/_ALWAYS/_REJECT/_ALWAYS_REJECT` (opencode's
  triple + the schema's fourth kind); `test_an_allow_verdict_takes_the_once_door_whatever_the_order` (10 cases incl.
  the rewritten over-grant case); `test_a_deny_verdict_takes_the_once_reject_whatever_the_order` (5);
  `test_one_option_id_under_two_kinds_is_attested_as_the_once_kind`; the pre-existing cancelled / id-less tests;
  `test_only_an_object_with_a_nonempty_string_kind_and_id_is_a_door` (6, the MU4 killer).
- `TestTheLedgerAttestsTheSelectedOption` (2, changed): asserts tightened from substrings to the exact new
  reason text (fail-before on the old text).
- `TestStandingOptionsAreNeverTaken` (22, new): through `_dispatch` on the real `OPENCODE_EDIT_ASK` with the
  options swapped — always-first → `once` + COMPLETED `edit` + `result_sha256 == _outcome_sha256(reply)`;
  only-always → `reject` + DENIED naming `allow_always 'always'` + the rule, under ASK+`--allow edit*` AND
  BYPASS × both list orders (4); only-always with no reject → `cancelled` + DENIED by name; id-less once next to a
  valid always → `reject`, never `always`, the row names both doors; one id under two kinds → granted as once;
  the same id as a standing kind only → `cancelled`; deny verdict: `reject_always` never taken, lone →
  `cancelled` + noted in the row, under a deny rule AND unattended ASK (6); secret-shaped / oversized standing id
  redacted and bounded; empty / string / null `options` → `INVALID_PARAMS`, no row (3); absent / string / null
  `toolCall` → `INVALID_PARAMS`, no row (3, commit 2).
- `TestTheStandingDoorOverThePipe` (2, new): `fake_agent.py --options always-first|only-always` through a real
  child + `SubprocessSandbox` + NDJSON; the AGENT's observed reply (`optionId == "once"` / `"reject"`), and the
  ledger beside it.

### 2.3 `tests/acp/fake_agent.py` (+44/−?) — `--options` only

`OPTION_LISTS` (`pair` = the existing `allow-1`/`reject-1` vocabulary, the default — every existing test
unchanged; `always-first` = opencode's `always`/`once`/`reject` with the standing door first; `only-always`),
threaded into `Agent.__init__` and `ask_permission`. Stdlib-only, zero paa imports, lines 1-19 (the docstring
cited by `docs/Audit/agent-24-vision-roadmap.md:400`) untouched.

### 2.4 `src/paa/cli/acp.py` — the `--allow` help only (+9 lines at `:246-257`)

"Rules match the ask's ACP kind category in the tool-name vocabulary: `'bash(git *)'` for a shell ask
(execute), `'edit*'` for file writes (edit), `'delete'`, `'edit_move'` for a move, `'read'`, `'search'`,
`'think'`, `'fetch'`, `'switch_mode'`. An 'other' or missing kind matches no rule. Grants one call per ask; the
agent's standing allow-always option is never taken." [RAN `COLUMNS=100 paa acp client --help` -> renders]. All
lock-scope citations into `cli/acp.py` are ≤ `:223` (before the edit) → unaffected; `tests/conventions` green.
`:398` ("verified OpenCode ACP server") is outside this write-set → NEED.

### 2.5 `docs/adr/0053-acp-v1-minimal.md` (+55/−?) — A's NEED, one owner per section

- `:103-112` (Decision §5): "an allow selects the agent's own one-call allow option and a deny its one-call
  reject option — never a standing `allow_always` / `reject_always` … A call whose `kind` is the schema's
  `other`, is off-schema or is absent is denied without a policy lookup."
- `:160-162` (Consequences, the #279 blind spot): "`toolCall.kind` and `rawInput` — no ACP frame carries a
  `name`; see the 2026-12-29 amendment".
- Appended `## Amendment 2026-12-29 (#304)`: the permission key is the ask's `kind` (A's text, condensed) AND the
  door rule (this commit), with the deferred structured keys named. [RAN the docs lock] — first run FAILED on
  my own `permission/index.ts:143-151` (parsed as a repo path) → reworded; `test_docs_references.py` 11 passed.
  No lock-scope citation points into ADR-0053 beyond `:1-17`.

### 2.6 `CHANGELOG.md` (+13/−?) — one new `### Security` bullet (the standing-grant fix); and one clause corrected

The same issue's earlier Security bullet said "The loopback suite pins PAA's half of the real ask shape
(category `edit`, options `once/always/reject`)" — now "…, the one-call `once` door taken whatever the agent's
order" (brief: "Correct … the CHANGELOG claim (R-304-009)"). No other bullet touched (see §6 for the rule tension).

### 2.7 `README.md` — STATUS block regenerated by `scripts/status.py --write` in BOTH test commits

`337 files, 189,703 physical lines; 11,846 tests collected` at HEAD (11,803 → 11,843 after commit 1, +43 net
new tests; → 11,846 after commit 2, +3 pins; +123 lines = `client.py` + `cli/acp.py`). Build-status row `:307`
hand-measured `646 (acp 323 + thread 323)` [RAN collect-only → `323 tests collected` / `323 tests collected`].

## 3. Test evidence

### 3.1 Fail-before (the brief's requirement, recorded)

[RAN `PYTHONPATH=/tmp/impr-304-b/reversal/src pytest tests/acp/test_client_mediation.py -o addopts="" -q -p
no:cacheprovider --tb=no -rf`] with `reversal/src/paa/acp/client.py` = `git show 03a15e08:src/paa/acp/client.py`
(the rest of `src/` and all of `tests/` from the working tree, so the new `fake_agent.py --options` is in play)
→ **29 failed, 89 passed (15.19 s)**. First failure text on the old selector: `assert ('selected', 'always',
'allow_always') == ('selected', 'once', 'allow_once')` (the unit table) and, over the real pipe,
`{'outcome': {'outcome': 'selected', 'optionId': 'always'}}` observed by the agent.

The 29 fail-before anchors (`/tmp/impr-304-b/failed.txt`):
`TestOptionSelection::…whatever_the_order[always-first, reject-first, reject-then-only-always, only-always-with-reject,
only-always-alone, only-standing-doors, idless-once-next-to-always, lone-standing-door-is-not-the-allow-option]` (8),
`…takes_the_once_reject_whatever_the_order[always-reject-first, lone-standing-refusal, opencode-like-with-standing-refusal]`
(3), `…one_option_id_under_two_kinds…` (1); `TestTheLedgerAttestsTheSelectedOption` ×2 (the tightened text);
`TestStandingOptionsAreNeverTaken::test_always_listed_first_still_takes_the_once_door`,
`test_only_always_offered_is_refused_by_name[ask|bypass × always|reject-listed-first]` (4),
`test_only_always_with_no_reject_is_cancelled_and_names_the_door`,
`test_an_idless_once_door_never_falls_through_to_a_valid_always`,
`test_the_same_id_offered_only_as_the_standing_kind_is_no_door`,
`test_a_secret_shaped_or_oversized_standing_id_is_redacted_and_bounded`,
`test_a_deny_verdict_takes_reject_once_never_reject_always[deny-rule|unattended-ask × standing-reject-listed-first,
lone-standing-reject]` (4); `TestTheStandingDoorOverThePipe` ×2.

### 3.2 The 19 new items that PASS on today's selector (regression pins — stated plainly)

The brief's rule ("every added test must FAIL on today's code") cannot hold for a behaviour that is already
right; these pin it and kill the named mutant instead: `…whatever_the_order[once-first, idless-once-alone]`,
`…once_reject…[once-reject-first, no-reject-door]` (order variants the old selector happened to get right);
`test_only_an_object…[int-id, bool-id, list-id, junk-around-the-door, junk-kinds, null-and-missing-id]` (6);
`test_one_option_id_under_two_kinds_grants_once` (the wire reply is identical; the unit case is the anchor);
`…reject_always[deny-rule|unattended-ask-standing-reject-listed-last]` (2); `INVALID_PARAMS` ×6 (3 `options`,
3 `toolCall`; commit 2). [RAN the whole file against the old selector → these are the complement of the 29.]

### 3.3 Reversal

The fail-before run IS the reversal: `client.py` at 03a15e08 with the new tests → 29 fail; with the fix → 121
passed. Nothing else in the tree changed between the two runs.

### 3.4 Mutants of the final selector (each a copy of `src/` with one edit; mediation file as oracle)

| Mutant | Result |
|---|---|
| M2 prefer `allow_always` for an allow | 43 failed |
| M3 allow falls back to `reject_always` too | 1 failed (`only-standing-doors`) |
| M4 deny falls back to `reject_always` | 7 failed |
| M4b = MU4 truthy-id guard (`if not option_id`) | 3 failed |
| M5 journal branch keyed on the verdict | 11 failed |
| M6 id-less clause dropped | 2 failed |
| M7 ids echoed unredacted | 1 failed |
| **M9 = the implementer's own F-1 proposal ("prefer once, else grant always"), which SURVIVED the whole suite before (TREV MU9)** | **16 failed** |

### 3.5 Gate on HEAD `74bf9b98`

- [RAN `ruff check --no-cache` on `client.py`, `cli/acp.py`, `test_client_mediation.py`, `fake_agent.py`] → All
  checks passed. [RAN `mypy` on `client.py`, `cli/acp.py`] → no issues. [RAN grep on the diff for `noqa|cast(|type:
  ignore`] → none.
- [RAN `pytest tests/acp tests/thread tests/conventions -p no:cacheprovider`] → **919 passed, 4 skipped
  (250.83 s)** — the live opencode check (named skip, all three preconditions listed) + the three installed-binary
  probes. (`tests/acp` 323 + `tests/thread` 323 + `tests/conventions` 277 collected.)
- [RAN `pytest tests/agents/test_acp_adapter.py tests/agents/test_acp_transcript_digest.py
  tests/agents/test_adapter_usage_attestation.py tests/thread/test_harness_runner.py
  tests/pipelines/test_acp_client_resume.py tests/conventions/test_import_conventions.py`] → 84 passed (the other
  `AcpClient` consumers; none drives a permission ask).
- [RAN `scripts/status.py --write`] in each test commit; [RAN `--check`] → matches.
- [RAN `git branch --show-current` before each commit] → `fix/304-acp-write-terminal-residual`; `git status --short`
  empty after.

## 4. Residual risks for the delta reviewer

1. **`reject_always` is never taken either** (a deny is per call). A lone `reject_always` → `cancelled`. This is
   my judgement by symmetry, not an operator decision; if a standing refusal is ever wanted it needs a policy knob
   that does not exist. An agent that offers ONLY `reject_always` under an unattended ASK gets the 246-char reason
   cut at 200 (facts first, remediation tail cut) — cosmetic, pinned as `startswith` + clause `in`.
2. **The id-less+standing+reject reason is 199 chars** with opencode's ids; any longer ids cut the trailing rule
   clause, never a name (by construction: outcome → names → rule). Pinned with opencode's ids as exact text.
3. **Journal keys still absent.** A COMPLETED row is a one-call grant structurally, but an auditor cannot read the
   `optionId` in plaintext (only its hash in `result_sha256`); the DENIED path is fully readable. The v3 bump is
   escalated with its list (§5) — do not let it land as a journal.py-only edit (the sweep at `recovery.py:851`
   hardcodes 2).
4. **`_MAX_KIND_CHARS` renamed** to `_MAX_ECHO_CHARS` (A's constant; same value, 2 users).
5. **CHANGELOG**: I edited one clause of the SAME issue's earlier Security bullet (the brief told me to correct
   the claim; W1-COMMON rule 12 says never touch other bullets). If the orchestrator reads rule 12 strictly,
   revert that clause (`git diff 03a15e08..871e1413 -- CHANGELOG.md`, hunk 2) — the new bullet stands alone.
6. **`cancelled` as a refusal**: relies on every ACP agent treating `cancelled` as "not granted" (the spec's only
   other outcome; opencode's `selectedReply` denies it — source-read, D4: never run). The old code already relied on
   it for the no-option case.
7. **Live test untouched by me**; its `is_write_ask` selector keys on PROPOSED rows, which my change does not alter.
8. **A's `move → edit_move` and `other`-refused-under-BYPASS** remain as A left them (their residual risks 1-2).
9. `cli/acp.py:398` "verified" wording, R-304-005/007/012 row text, R-304-T010 row-test chain: outside my
   write-set, NEED posted.

## 5. Deferred dependencies — exact text

**DEFERRED-DEPENDENCY (NEED posted 2026-12-29T12:21:38Z):**

1. **TOOL_CALL v2→3 for `option_kind`/`option_id`.** In my write-set: `src/paa/coder/journal.py` —
   `TOOL_CALL_PAYLOAD_VERSION = 3`, an optional `details: Mapping[str, Any]` on `after()`/`denied()` that writes the
   two keys only when known (absent, never null), the module docstring (`:20-28`). Outside my write-set:
   `src/paa/ledger/recovery.py:851` (hardcoded `"v": 2`, the sweep's FAILED close — import the constant or bump);
   `tests/ledger/test_coder_events.py` (`:75,:87,:94,:103,:154` golden rows, `:238` exact DENIED key set, `:239`,
   `:336` version table) — ADR-0046's own named tripwire; `tests/coder/test_journal.py` (`:132,:155,:186,:703,:756`
   + key-set pins); `tests/coder/test_blobbing.py` (`:357,:601`); `tests/coder/test_recovery_chaos.py`
   (`:557,:990,:1019,:1039,:1057`); `tests/effects/test_producer.py` (`:306,:307,:666`);
   `tests/effects/test_registry_ordering.py` (`:60,:70`); `tests/ledger/test_replay.py` (`:330,:346`);
   `tests/mcp_server/test_protocol.py` (`:714`); `docs/adr/0046-coder-event-forward-compatibility.md` (a dated
   amendment like the 2026-12-15 one), `docs/modules/ledger.md:83-84`, `docs/modules/effects.md:46`. Then
   `client.py` passes `{"option_kind": kind, "option_id": option}` on both rows and the TREV's P1-5 tests land.
   A bump of `journal.py` alone breaks ~10 pins and desynchronises the sweep — not the safe part; nothing was bumped.
2. `src/paa/cli/acp.py:398`: "Drive the verified OpenCode ACP server" → "Drive the version-pinned OpenCode ACP
   server" (R-304-004; one line; `:407-408` "verified build" can stay — the BUILD is version-verified).
3. Row-text precision R-304-005/007/012 (`thread/harness.py:764, :879-884, :883-884`; `agents/manifest.py:424-429,
   :484-490`; the `"operator decision D4"` literal locked at `tests/thread/test_harness_rows.py:141`).

## 6. Out-of-scope findings

- CHANGELOG rule tension (§4.5) — flagged for the orchestrator, not actioned further.
- INV-08's four reimplementations of the selection across #290/#303/#311/#416: only `client.py` is fixed here; a
  CONTRACT line went to ALL so no wave fixes it twice and none of them keeps an agent-order scan.

## 7. Long-run test

- **Source**: the rule is stated once in `client.py` at `_ALLOW_ONCE_KIND` (per-call verdict; opencode's
  `always` semantics cited to `permission/index.ts:143-151`), in ADR-0053's amendment, in `--allow`'s help, in the
  CHANGELOG and in the tests' docstrings. "No standing-grant knob exists" is verified against
  `ToolPermissionPolicy.__init__`, not assumed.
- **Load** (100x, concurrency, partial failure): the selection is one pass over the options list through `_doors`
  (O(n) in the agent's list, bounded by the 4 MiB line cap as before) — no I/O, no state, no queue; the per-ask
  task set and `_MAX_AGENT_REQUESTS` untouched. Partial failure: a ledger that raises in `journal.before` surfaces
  as `INTERNAL_ERROR` exactly as before; nothing moved. The fake agent's `--options` adds one argparse choice.
- **Hostile input**: `always`-first / alone / with a lone reject / id-less once next to a valid always / one id under
  two kinds / `reject_always` variants — all refused or granted per the rule (29 anchors). Malformed options
  (non-objects, junk kinds, null/missing/whitespace ids, truthy non-string ids) → skipped, never an error; empty or
  non-list `options`, absent or non-object `toolCall` → `INVALID_PARAMS` before any row. Agent strings echoed into
  the ledger (ids, kinds) are redacted and bounded to 64 chars; the reason to 200.
- **Operability** (observe, roll back, migrate): observe — a refused standing door is greppable in the ledger
  (`allow_always` + the id + "never a standing grant"); a COMPLETED row after this change IS a one-call grant.
  Roll back — revert `871e1413`/`74bf9b98` independently; the 29 anchors fail again (the fail-before run); README
  must be regenerated after a partial revert. Migrate — no persisted format changes (`TOOL_CALL_PAYLOAD_VERSION`
  untouched at 2; the only visible change is the `reason` text on some DENIED rows and the selected option itself).
- **Reversal**: which test fails if the fix is reverted — the 29 above (unit, `_dispatch`, and the two real-pipe
  cases). Which test fails if the fix is reverted and the old `test_an_allow_verdict_prefers_the_allow_option`
  restored — it, by `lone-standing-door-is-not-the-allow-option`.

## 8. Could not verify; cleanup record

- Not verified: the live behaviour of opencode 1.19.6 (D4) — that `cancelled` is honoured as a refusal by the
  binary (source-read only), that its `always` push happens exactly as the source says in a running process. The
  full `pytest tests/` suite and `mypy src` were not run (orchestrator's gate). `gh`/push: none.
- Cleanup: `/tmp/impr-304-b/` (`reversal/` = a copy of `src/` with 03a15e08's `client.py`; `mutants/` = 8 copies of
  `src/` with one edit each; `fail-before.txt`, `failed.txt`, `all*.txt`, `commit-msg*.txt`, `mypy/` cache) removed
  at the end — verified gone by `ls`. No process left running; no fixed ports; `~/.paa` untouched.
- Files written by this agent: this report; four lines in `RUN/COMMS.md` (START, CONTRACT, NEED, DONE). Nothing
  else outside `/tmp/impr-304-b/`.
