<!-- ORCH-DIGEST:START -->
agent: W1-DREV-304 | role: DREV (independent delta review, READ-ONLY on source) | issue: #304 | run 20261229-issues wave 1
scope: 387f3c87..74bf9b98 only — 03a15e08 (A: kind-keyed policy, real-shape fixtures, live check) · 871e1413 (B: one-call door, `--allow` help, ADR-0053 amendment) · 74bf9b98 (malformed-ask pins); 8 files
verdict: APPROVE-WITH-CHANGES — no BLOCKER/MAJOR in the improvement; 3 MINOR + 2 NIT recommended in it (R-304-D001/002/003/005/006); one pre-existing MAJOR surfaced, queued for its own issue (R-304-D004 `--mode accept_edits` no-op)
blind pass first: yes — diff + context read, selector enumerated exhaustively, reversals/mutants in a scratch worktree, BEFORE the improver reports
tests (read-only, real worktree): changed files 4x green (144 passed, 1 skipped); `tests/acp tests/thread` 642 passed, 4 skipped; `tests/conventions` 277 passed; ruff 0 (src+tests) / mypy 0 (337 files); `scripts/status.py --check` matches
reversal (scratch /tmp/drev-304, removed): selector hunk reverted → 28 fail · kind-keying hunk reverted → 54 fail · guards removed → 6 fail · M9 "prefer once, else grant always" → 16 fail (matches B)
selector: 32,552 hostile option lists × both verdicts — only `allow_once`/`reject_once`/`None` ever returned; zero grants on the deny path; every grant backed by an option the agent listed AS `allow_once` with that id
journal-bump deferral: HOLDS for the hazard (a COMPLETED row is a one-call grant by construction) — does NOT hold as "every DENIED row names the kind" (a plain deny row names neither kind nor id; a refused lone `reject_always` is never named) → the v3 keys stay worth doing
CHANGELOG: the one edited clause is exactly true; no other bullet touched (per-commit hunks checked)
still open: `cli/acp.py:398` "verified"; R-304-005/007/012 row text; journal v3 keys; `_summarize_tool_update` `name` read (out of diff)
files written: this report only; scratch worktree + /tmp diffs deleted; real worktree clean at 74bf9b98
<!-- ORCH-DIGEST:END -->

# W1-DREV-304 · delta review of the #304 improvement commits

Worktree `/home/z/projects/PAA/wt/fix-304-acp-residual`, branch `fix/304-acp-write-terminal-residual`, HEAD `74bf9b98`.
IMPROVE_BASE `387f3c87`. Label convention: **FACT** = read in the tree or reproduced by a command shown here;
**INFERENCE** = follows from cited facts, not exercised; **UNVERIFIED** = not checked here.

## 1. Verdict

The two fixes are real, load-bearing and independently reversal-tested, and the tests that pin them fail when the
code is reverted (§5). The selector cannot return a standing kind under any input I could construct (§3.1). The
real-frame keying makes an operator's `--allow 'edit*'` / `bash(...)` rule meet opencode's ask, and the live check
can no longer mislabel a label rename as "no ask". What keeps this from a plain APPROVE is a handful of
observability/precision gaps inside the improvement (D001–D003, D005–D006) and one pre-existing functional gap the
improvement makes visible but did not cause (D004).

## 2. Method (W-REVIEW-COMMON order, delta scope)

1. Protocols + AGENTS.md; `git diff 387f3c87..HEAD -- . ':!README.md'` read in full (source, then tests, CHANGELOG, ADR).
2. Break-it pass on the selector and the journal text; exhaustive enumeration; policy table per kind per mode.
3. Scratch worktree `/tmp/drev-304` (`git worktree add --detach`, used, `git worktree remove --force`): the selector
   hunk reverted, the kind-keying hunk reverted, the two guards removed, M9 applied — each restored by re-patching
   the file (no git state change inside the scratch); removed and verified gone.
4. Only then: improver reports A/B, then `W1-REV-304.md` and `W1-TREV-304.md` → §6 claims audit.

## 3. Blind-pass findings (formed before the reports)

### R-304-D001 [MINOR] A standing `reject_always` offered on a deny is refused, but its DENIED row names neither the door nor the rule
- Location: `src/paa/acp/client.py:1162-1168` and `:1182` (deny branch of `_refusal_reason`/`_denial_reason`);
  claim text `:1069-1070` ("The standing kinds are never taken, in either direction"), ADR-0053 amendment
  (`docs/adr/0053-acp-v1-minimal.md:216-224`: "in a DENIED row whose reason names the standing door, the outcome that
  crossed the wire, and the rule").
- Evidence [RAN]: deny verdict, options `[{"kind":"reject_always","optionId":"never"}]` → wire `cancelled`; row =
  `denied by policy: denied by rule: edit*; answered with the cancelled outcome (the agent offered no usable
  reject_once option)` — no `reject_always`, no `'never'`, no rule clause. A plain deny with `reject_once` selected →
  `denied by policy: denied by rule: edit*` (no kind, no id). Only the `allow_always` branch names kind + id + outcome
  + rule (189 chars with opencode's ids). The test at `tests/acp/test_client_mediation.py:1830-1858` pins the weaker
  text for the standing-reject cases (`startswith` + the `cancelled` clause only).
- Why it matters: the must-do/ADR sentence promises symmetry ("in either direction … names the standing door"); a
  reader grepping the ledger for a standing refusal PAA did not mint finds nothing. Safe direction, observability only.
- Recommended fix (DO NOW, S): in the deny branch, when `option is None` and `_doors(options)` holds a
  `reject_always`, say so — `; answered with the cancelled outcome (the agent offered the standing reject_always
  option 'never' and no usable reject_once option) (one call per refusal, never a standing rule)`; tighten the
  `lone-standing-reject` case to the exact text. Amend the ADR sentence if left as is.

### R-304-D002 [MINOR] One id under two kinds: the COMPLETED row attests a one-call grant the wire cannot carry
- Location: `src/paa/acp/client.py:1085-1094` (first usable of the wanted kind wins by the agent's `kind` label),
  `:869` (wire carries `optionId` only); pins `tests/acp/test_client_mediation.py:390` and `:1777`
  (`test_one_option_id_under_two_kinds_grants_once`, whose docstring concedes "the wire reply alone cannot tell them apart").
- Evidence [RAN]: options `[{"kind":"allow_always","optionId":"allow"},{"kind":"allow_once","optionId":"allow"}]`,
  allow verdict → `selected`/`allow`/`allow_once`, COMPLETED row, hash of `{"optionId":"allow"}` — byte-identical to
  the reply a standing grant of the same id would produce. INFERENCE: the agent resolves the id against its own
  list, so a sloppy agent listing one id under both kinds can open the standing door while PAA's ledger reads "one-call".
- Why it matters: this is the one way "a COMPLETED row IS a one-call grant" (`:875-876`) can be true of PAA and false
  of the agent. opencode's ids are distinct (`once`/`always`/`reject`, UNVERIFIED here — D4), so the exposure is
  the hostile/sloppy agent, who can in any case ignore the answer; the cost is journal truth, not containment.
- Recommended fix (DO NOW or LATER, S, low risk): treat an `optionId` that appears under more than one usable kind as
  not a door (ambiguous → skip in `_doors`); flip `:1777` to assert `cancelled` + a row naming the ambiguity.

### R-304-D003 [MINOR] Live judge can still label a refused non-edit ask as "the agent wrote without asking — the unmediated residual"
- Location: `tests/acp/test_opencode_permission_ask_live.py:298-309` (`judge_turn`, `written` branch).
- Evidence [READ]: with `written=True`, if no PROPOSED row matches `is_write_ask` the verdict is "no edit-class ask
  crossed the boundary … the agent wrote without asking: record that as the row's approval posture (#304), it is the
  unmediated residual" — regardless of whether other asks crossed and were refused. Case: the model writes
  `hello.txt` through a shell ask (`command`/`cwd`, not the write shape), PAA refuses it, the agent runs it anyway
  → recorded as "unmediated residual" when the truth is "wrote past a refusal". The `observed` tail names the labels
  and reasons, so the detail contradicts the headline; the FAIL verdict is right, the posture text an operator would
  copy is not. Table row `{"proposed": [], …, "written": True} → "unmediated residual"` is the only one pinned.
- Also here: `stop` is never consulted (a non-`end_turn` turn is measured or skipped the same way — acceptable, but
  the old `end_turn` guard is gone with no replacement), and a prompt-level error (provider outage surfacing as a
  JSON-RPC error rather than a message chunk) is an exception, not a named skip — INFERENCE, never run (D4).
- Recommended fix (DO NOW, XS): when `written` and `asks` is non-empty and every ask is denied, return "the agent
  wrote past the refusal of its (non-edit-shaped) ask …" — reserve "unmediated residual" for `asks == []`.

### R-304-D004 [MAJOR — PRE-EXISTING, outside the diff, surfaced by the kind table] `--mode accept_edits` is a no-op at the ACP front
- Location: `src/paa/cli/acp.py:296-300` (policy built without `edit_tools`), `src/paa/coder/permissions.py:237, :295`
  (`_edit_tools = ("write_file","edit_file","apply_patch")`; the ACP `edit` kind maps to the label `edit`,
  `client.py:205`).
- Evidence [RAN]: `ToolPermissionPolicy(mode=ACCEPT_EDITS).evaluate(t)` → `ask` for every ACP label
  (`edit`, `edit_move`, `delete`, `bash`, …) — identical to ASK; under the client that is `denied_unattended` for
  every edit. `grep -n "ACCEPT_EDITS\|accept_edits" tests/acp/*.py` → nothing. A's report F-2 and B's TREV P2-10
  both deferred it.
- Why it matters: `--mode accept_edits` is offered by both ACP doors with the help "ask, accept_edits, plan, bypass"
  and the enum's docstring "Auto-allow file edits in the workspace"; an operator who selects it gets every edit
  refused. Fail-closed direction, so not a security hole — a documented mode that does nothing. Not caused by this
  improvement, but the improvement wrote the kind→label table and the `--allow` help and did not reconcile this.
- Recommended fix (own issue, M): pass `edit_tools=("edit", "edit_move", …)` at the ACP doors or document the mode as
  equivalent to `ask` there; pin one test. Do not block this delta on it.

### R-304-D005 [NIT] "the 200-character bound cuts the rule, never a name" is false for two long ids
- Location: `src/paa/acp/client.py:1150-1151` (comment), B's report §2.1.
- Evidence [RAN]: options `allow_always:"a"*64` + `reject_once:"r"*64` → reason cut at 200: `… reject_once option
  'rrr…r': the agent offered only the standing allow_always option 'aaaaa` — the standing id truncated mid-quote, the
  rule clause gone. The kind (`allow_always`) is never cut (it ends by char 174 at the widest). opencode's ids are
  short (189 chars whole); only the comment overstates.

### R-304-D006 [NIT] The second ACP door's `--allow` help is stale; the "verified" wording is still there
- Location: `src/paa/cli/acp.py:382` (`paa acp opencode --allow` → "Pre-allow rule, repeatable."; RAN `--help`) vs
  the client door's new vocabulary text `:246-257` (RAN renders). `:398` "Drive the verified OpenCode ACP server"
  — still open (B's NEED 2).

Not filed (recorded): `_summarize_tool_update` (`client.py:1018-1020`) still reads `name`/`tool` on `session/update`
frames → `ACP_TOOL_CALL_OBSERVED.tool` is `None` for a real agent (pre-existing, outside the diff; A posted it);
`locations` is never read by the client (FACT, grep) — the ADR records the cross-check as a follow-up.

## 4. The must-dos, answered

| Question | Answer | Evidence |
|---|---|---|
| Selector returns only `allow_once`/`reject_once` wherever listed | **Yes** | FACT: exhaustive 32,552 lists (len 0–3 over a 24-entry hostile vocabulary: both standing kinds, missing/empty/int/bool/list/null ids, case- and whitespace-variants, `allow`, `always`, non-str kinds, non-dict entries) × allow∈{T,F}: kind ∈ {`allow_once`,`reject_once`,None} in every case; 3,556 grants, 0 on the deny path, 0 not backed by an `allow_once` entry with that exact id |
| standing `allow_always` refused with a row naming kind + redacted id, wire outcome, rule | **Yes** (189 chars with opencode's ids; secret-shaped id → `'***REDACTED***'`, 500-char id bounded — `:1860`) | FACT, RAN |
| standing `reject_always` likewise | **No — outcome only** | R-304-D001 |
| `once` w/o id next to valid `always` | cancelled→`reject_once`/`cancelled`, never `always`; row names both doors (`:1752`) | FACT |
| one id under two kinds | taken as the once kind; wire identical either way | R-304-D002 |
| empty list | wire: `INVALID_PARAMS` before any row (`:811-812`, pinned `:1887`); unit: `cancelled` | FACT |
| non-dict options / truthy non-string id | not doors, skipped, never an error (`:1031-1053`, pinned `:450`) | FACT |
| reject-first ordering | `once`/`reject_once` taken wherever they sit | FACT, exhaustive |
| kind outside the vocabulary | never selected → `cancelled` | FACT |
| `allow=False` ever selects an allow kind | **Never** (exact `== "reject_once"`; fallback only under `allow`) | FACT, exhaustive |
| policy keys on `kind`: edit→`edit*`, execute→`bash(...)`, read→read-only, other/off-schema/absent→`unclassified` under BYPASS | **Yes** | FACT: `ToolPermissionPolicy.evaluate` per kind per mode [RAN] — PLAN denies `edit`/`edit_move`/`delete`/`bash`, allows `read`/`search`/`think`/`fetch`/`switch_mode`; BYPASS allows all nine; `other`/`42`/`"refactor"`/absent/null → label `unclassified`, DENY, policy never consulted, also under BYPASS (`:1445`, `:1524`) |
| fixtures match the ACP `ToolCallUpdate` shape (no `name`) | **In the tree, yes**; against SDK 0.21.0 — **UNVERIFIED here** (no SDK in `.venv`, no network, no opencode on PATH). A and the TREV report the same tarball sha256 `f19a8134…` and the same field list | FACT: `grep '"name"'` in `tests/acp/{test_client_mediation,fake_agent}.py` → only the schema-required option `name` labels (`:1192-1194`, `:1634-1636`) and the deliberate negative fixture `:1501` |
| `rawInput`/`locations` used for paths | `rawInput`: yes — it is the policy's `arguments`, flattened by `_render_args`, so a path-bearing rule matches the path value the agent put there. `locations`: never read | FACT (grep) |
| `title` display-only, never parsed into a tool name | **Yes** in the ask path (`:821-822` reads `kind` only; `:1524` pins it) | FACT |
| live: label-independent selector + loopback contract | yes (`:103`; `TestTheLiveCheckSelector` fires on `write`/`edit`/`apply_patch` metadata shapes, silent on bash/read/diff-only) | FACT |
| live: forwarded-XDG-config guard | yes for the forwarded root (`:143-180`, JSONC-aware, unreadable/legacy-dir → skip); **not** for an ancestor project config (TREV §6 asked for it) — negligible under a pytest tmp workspace | FACT |
| live: unbounded lifetime; one skip reason | `_SESSION_LIFETIME_S = None` (`:92`) + invariant test; RAN: one reason naming all three preconditions, 23 passed 1 skipped | FACT |
| live: still able to record a false "unmediated residual"? | **Yes, in one case** — a write after a refused non-edit ask (D003) | READ |
| journal-bump deferral | **Holds for COMPLETED** (always `allow_once` by construction; D002 is the caveat). **Does not hold for "every DENIED row names the kind"**: a plain deny names neither kind nor id, a refused standing `reject_always` is unnamed (D001). Sound to defer; the v3 keys remain the only way to get kind+id on every row | FACT |
| `cli/acp.py:398` "verified"; R-304-005/007/012 | still open — FACT: none of `thread/harness.py`, `agents/manifest.py`, `cli/acp.py:398` is in the diff stat | FACT |
| CHANGELOG clause edited by B | "… options `once/always/reject`, the one-call `once` door taken whatever the agent's order" — exactly true (both orders pinned at wire and pipe level: `:1685`, `:1981`, `TestTheRealFrame` once-first); only that clause changed in the earlier bullet; the other two hunks are new bullets (A: Fixed; B: Security) | FACT (per-commit `git show`) |

## 5. Reversal and mutation (scratch worktree, HEAD tests as the oracle)

| Mutation | Result |
|---|---|
| selector body → the 387f3c87 implementation (two kind tuples, agent-order scan) | **28 failed**: `TestOptionSelection` (12), `TestStandingOptionsAreNeverTaken` (14), `TestTheStandingDoorOverThePipe` ×2 — unit, wire and pipe level |
| kind read → the pre-#304 `toolCall.get("name")` | **54 failed** (all 31 `TestTheRealFrame` cases, `TestTheWriteResidual`, `TestPermissionMediation` ×3, the journal tests, …) |
| both `INVALID_PARAMS` guards removed | 6 failed (the 74bf9b98 pins, exactly) |
| M9 "prefer once, else grant always" (the implementer's F-1) | 16 failed — B's figure reproduced |

## 6. Claims audit (improver reports, read after §3)

| Claim | Verdict |
|---|---|
| A: `_select_permission_option` byte-identical at 03a15e08 | TRUE — FACT: `diff` of the function text vs 387f3c87 → identical |
| A: no `toolCall.name` left in the suite except option labels + negative fixture | TRUE — FACT (grep) |
| A: SDK schema / opencode source facts (no `name`; `toToolKind`; ids `once/always/reject`; `{filepath, diff}` from all three writing tools; `config.ts:272-274, :566-578`; `global.ts:13`) | **UNVERIFIED here** (no network/SDK/binary). Internal consistency: A, TREV and B's code comments agree on ids and field list |
| A: "every writing tool asks `{filepath, diff}`" corrects the TREV's `edit`-tool claim | UNVERIFIED; the live selector's coverage of `edit` depends on it (D4: never run) |
| A: fail-before 39 failed / 34 passed on 387f3c87's `client.py` | not re-run; my selective kind-hunk revert → 54 fail at HEAD (superset incl. B's tests) |
| A: R-304-002 FIXED incl. "(or an ancestor project `opencode.json{,c}` above the workspace)" (TREV §6) | PARTIAL — XDG root only (see §4) |
| A: 323 / 323 / 277 collected; ruff 0 / mypy 0; status check OK; `docs/Audit…:194` is `test_close_kills_the_whole_session` | TRUE — FACT, all reproduced |
| A: `--mode accept_edits` no-op; `_summarize_tool_update` reads `name`; conformance probe's `name` | TRUE — FACT (D004 and §3); all outside this diff, correctly deferred/posted |
| B: 29 fail-before on 03a15e08's selector | consistent with my 28 on the selective revert (the 2 text-tightened journal tests pass when only the selector is reverted) |
| B: "After the fix a COMPLETED row is structurally a one-call grant" | TRUE — FACT (exhaustive + `:878`) |
| B: "every fail-closed DENIED row names the standing door's kind and id in plaintext" | **FALSE on the deny path** — R-304-D001. B's own §4.3 "the DENIED path is fully readable" is true of the refusal, not of the kind |
| B: "the bound can only cut the rule, never a name" | FALSE for two 64-char ids — R-304-D005 |
| B: reason texts 189/174/199/115/121 chars with opencode ids | 189 reproduced; the id-less+standing case is pinned `len(reason) <= 200` (`:1752`) |
| B: M9 → 16 failed; MU4 → 3 failed; lines 1-194 of the test file untouched; ADR grep clean; `journal.py` untouched; CHANGELOG: one clause + one bullet, nothing else | TRUE — FACT (M9 reproduced; first diff hunk at `@@ -294`; grep 0; diff stat; per-commit hunks) |
| B: CHANGELOG quotes `approved.push({permission, pattern: "*", allow})`; A's report quotes `{permission, pattern, action: "allow"}` | two spellings of one call in the PR's own artifacts — UNVERIFIED which is verbatim; NIT |
| B: "`cancelled` is honoured as a refusal by opencode (`selectedReply` denies it)" | UNVERIFIED (D4) — INFERENCE: the ACP outcome vocabulary offers nothing else; pre-existing reliance |
| DEFERRED journal v3 (ORCH): MAJOR may not be deferred without an orchestrator decision | it was the orchestrator's decision and the hazard argument holds (§4); the plaintext argument is overstated (D001/D002) |

## 7. Regressions, scope, band-aid hunt

- **Regressions**: nothing the first review approved is broken. Changed files 4× green (3× exit 0 + 144 passed/1
  skipped); `tests/acp tests/thread` 642 passed, 4 skipped (the live check + three installed-binary probes);
  `tests/conventions` 277 passed. `ruff check src tests` 0; `mypy src` 0 in 337 files; `scripts/status.py --check`
  matches (README says 11,846 collected; collect-only 323/323/277 agrees with B).
- **Scope**: 8 files. In the implementer's write-set: CHANGELOG, README, `client.py`, `cli/acp.py`, the two test
  files. Extended by the improver briefs: `fake_agent.py` (A), ADR-0053 (B). Outside every literal write-set:
  `docs/Audit/agent-17-cli-api-acp.md:94` — one `path:line` re-point forced by the docs lock (`:194` verified).
  README STATUS regenerated in all three commits (each touches `tests/`).
- **CHANGELOG coherent**: two new bullets (Security, Fixed) + one corrected clause; the Security bullet's "the
  DENIED row names the standing option, the outcome … and the rule" is true of the `allow_always` branch only.
- **Band-aids on the improvement**: none found. No `noqa`/`cast`/`type: ignore` added; no new `if
  TYPE_CHECKING:` (conventions classification half green); no swallowed errors, sleeps, flags or one-call-site
  special cases — the rule lives once at `_ALLOW_ONCE_KIND`/`_REJECT_ONCE_KIND` and the selector and the journal
  branch share the constant. The id-less-door computation in `_refusal_reason` re-uses `_door` (one classifier).
  Weakened tests: none — the old over-grant pin was rewritten, not deleted; the live test's `end_turn`
  assertion was dropped for `judge_turn` (D003 notes the loss). `_strip_jsonc` is a 40-line hand parser in a test
  module; its undecidable cases skip (conservative), acceptable.

## 8. Long-run test (independent)

- **Source**: every field the client reads is cited to the SDK schema and opencode at tag by A; UNVERIFIED here but
  cross-consistent with the TREV. `_KIND_TOOLS` is a `MappingProxyType` table with one test row per entry.
- **Load**: one dict lookup + one pass over the options per ask; no I/O, no state; the per-ask task set is untouched.
- **Hostile**: §3.1 and §4. `kind` non-string → unclassifiable without a lookup error; secret-shaped kind and ids
  redacted and bounded (64) before the 200-char cut; a frame carrying the old `name` key is not classified by it.
- **Operability**: a refused standing door is greppable (`allow_always` + id); a COMPLETED row is a one-call grant
  (D002 caveat); roll back per commit — the 28/54 anchors fail; README must be regenerated after a partial revert.
  No persisted format change (`TOOL_CALL_PAYLOAD_VERSION` untouched at 2).
- **Reversal**: which test fails if the fix is reverted — §5.

## 9. Optimisation table

| # | Location | Evidence | Impact | Effort | Risk | Verdict |
|---|---|---|---|---|---|---|
| 1 | deny-branch row names a refused standing reject door | D001 | ledger symmetry the ADR promises | S | none | DO NOW |
| 2 | refuse an id offered under two kinds | D002 | journal truth vs the agent's resolution | S | low (opencode ids distinct) | DO NOW (or LATER with the v3 bump) |
| 3 | `judge_turn`: "wrote past a refusal" vs "wrote without asking" | D003 | honest posture text | XS | none | DO NOW |
| 4 | ACP doors: `edit_tools` for the kind labels, or document `accept_edits`≡`ask` | D004 | a documented mode works | M | medium (shared coder policy) | own issue (DO LATER) |
| 5 | `paa acp opencode --allow` help; `cli/acp.py:398` wording | D006 | consistency | XS | none | DO NOW |
| 6 | guard: ancestor project config above the workspace | TREV §6 | live-check honesty | XS | none | DO LATER |
| 7 | journal `option_kind`/`option_id` (TOOL_CALL v3) | R-304-009/T005 | plaintext kind+id on every row | M | medium (10 pins + sweep) | DO LATER (deferral sound) |
| 8 | `_summarize_tool_update` `name`/`tool` read | A's finding | observed-payload label is `None` for real agents | S | low | DO LATER (out of diff) |
| 9 | `other` can never be pre-allowed, even under BYPASS | ADR decision | UX for a BYPASS operator | M | — | NOT WORTH IT now (recorded decision) |

## 10. What remains open

- R-304-004: `src/paa/cli/acp.py:398` "verified OpenCode ACP server" (one line; B's NEED).
- R-304-005 / 007 / 012: row text in `thread/harness.py` + `agents/manifest.py` (+ the D4 literal lock) — untouched.
- Journal v3 keys `option_kind`/`option_id` — orchestrator-deferred; keep the exact file list in B §5; do not land it
  as a `journal.py`-only edit (`ledger/recovery.py:851` hardcodes 2).
- `_summarize_tool_update` `name`/`tool` read; `pipelines/conformance.py` fictional `name`; `--mode accept_edits`
  no-op (D004) — A's posted findings, all outside this diff.
- R-304-T010/T012/P3-4 (row-test chain, oversized ask, flood) — deferred by B as outside its write-set.
- Not verifiable here: the SDK schema and every opencode-source fact (D4, no network), and the live behaviour of
  the binary.

## 11. Cleanup record

Scratch worktree `/tmp/drev-304` removed (`git worktree remove --force` + `prune`; `git worktree list` shows none;
`ls /tmp/drev-304*` → nothing). Nothing written in the real worktree (`git status --short` empty, HEAD `74bf9b98`).
No `gh`, no push, no full suite, no live run, no agents spawned. Files written: this report only.
