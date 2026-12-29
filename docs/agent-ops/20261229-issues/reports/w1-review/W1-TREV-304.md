<!-- ORCH-DIGEST:START -->
agent: W1-TREV-304 | role: TREV | task: W1-TREV-304 | issue: #304
status: DONE
code_commits: none | files_changed: 1 (/home/z/projects/PAA/download/ops-20261229-issues/reports/w1-review/W1-TREV-304.md; one FINDING line appended to RUN/COMMS.md per standing order 21)
tests: added 0, changed 0; scoped run: `pytest tests/acp/test_client_mediation.py tests/acp/test_opencode_permission_ask_live.py tests/thread/test_harness_rows.py -p no:cacheprovider -o addopts=` -> 3x `116 passed, 4 skipped` (14.41 s / 9.62 s / 9.71 s, real worktree, read-only)
findings: BLOCKER 1 | MAJOR 3 | MINOR 5 | NIT 3   (test-quality reviewer)
verdict: REJECT (tests) — upgradeable to APPROVE-WITH-CHANGES once P1-1 … P1-6 of §7 land
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: 3 (the `toolCall.name` fiction is repo-wide: ADR-0053:159, `pipelines/conformance.py:2404-2407`, `fake_agent.py`, `_summarize_tool_update` journals `tool: None` for real frames; oversized ask kills the session; two opt-in vocabularies for opencode)
least_confident_about: the live behaviour of the v1.19.6 *binary* — the wire-shape proof is source+schema+scratch reproduction, not a live run (D4); key names in the journal-attestation sketch are proposals
confidence: high (SDK schema + opencode source at tag + scratch reproduction agree) / med (live-test predictions are inference)
<!-- ORCH-DIGEST:END -->

# W1-TREV-304 · #304 · TEST-quality review (READ-ONLY on source)

Subject: the tests of PR #548's branch — worktree `/home/z/projects/PAA/wt/fix-304-acp-residual`,
branch `fix/304-acp-write-terminal-residual` @ `387f3c87`; base = `origin/main` = merge-base = `69f76506`.

Label convention: **FACT** = read in the worktree or reproduced by a command shown here; **INFERENCE** =
follows from cited facts but not exercised; **UNVERIFIED** = not checked here.

## 0. Method (protocol W-TREV-COMMON steps 1–7, in order)

- **Step 1 — inventory.** `[RAN git diff origin/main..HEAD --stat -- tests/]` -> 3 files, +416/−0:
  `tests/acp/test_client_mediation.py` +200, `tests/acp/test_opencode_permission_ask_live.py` +160 (new file),
  `tests/thread/test_harness_rows.py` +56. Nine new test items (5 + 1 + 3 parametrisations). Read all three in full, plus
  `tests/acp/fake_agent.py:195-252`, `tests/conftest.py:40-53` (`ledger` fixture), `tests/acp/conftest.py`.
- **Step 2 — per test.** Read the units under test in context: `src/paa/acp/client.py` (:103-175 constants,
  :235-266 `start`, :308-330 `initialize`, :551-623 `_dispatch`, :686-719 `_serve_agent_request`, :721-809
  `_mediate_permission`, :957-982 `_select_permission_option`, :997-1014 `_fail_closed_reason`),
  `src/paa/coder/journal.py` (:107 version, :175-203 preview, :424-645 `LedgerToolJournal`), `src/paa/coder/permissions.py`
  (:227-327), `src/paa/thread/harness.py:751-889` (the three rows), `src/paa/mcp/protocol.py:214-235`, `src/paa/cli/acp.py:180-215`.
- **Step 3 — fail-before.** Scratch worktree `/tmp/trev-304/pre` at `69f76506` (`uv sync --frozen --extra dev -q`, 7.1 s);
  scratch `client.py` blob `f4eecea6` = `origin/main`'s, differing from HEAD only at docstring line 2. §3.
- **Step 4 — mutation thinking.** 11 selector mutants run in the scratch tree with the scratch venv, PR's test file
  as the oracle; plus the fixture-reorder check, plus the real-frame experiment (§4, §5).
- **Step 5 — flakiness.** 3 × read-only runs in the real worktree (§3.3).
- **Step 6 — edge cases.** P1/P2/P3 with sketches (§7). The sketches were run: 14 fail on the current selector,
  all 35 pass on a scratch-only implementation of the fix (§7.0).
- **Step 7 — rules.** No source edit in the real worktree; no `gh`; no full suite; `git status --short` empty
  before and after every command in the real worktree; scratch under `/tmp/trev-304/` only, removed afterwards (§12).
- **External facts (downloaded as untrusted data, read with Read/grep, never executed):** opencode `v1.19.6`
  `packages/opencode/src/acp/tool.ts` and `package.json` from
  `raw.githubusercontent.com/anomalyco/opencode/v1.19.6/…`; `@agentclientprotocol/sdk@0.21.0` tarball from
  `registry.npmjs.org` (sha256 `f19a8134c9060c3673bd58293597c6dd34004c626c7ecc09ef281af367f683f2`); the four
  opencode files the investigator had downloaded under `/tmp/w1-304/api/` (`permission.ts`, `permission/index.ts`,
  `tool/write.ts`, `config/config.ts`) read as data.
- **Inputs taken as given (not re-derived):** the code reviewer's R-304-001 (selector takes the first allow-kind
  option in agent order), and their live-test findings R-304-002/003 (forwarded XDG roots carry opencode config;
  lifetime budget < prompt budget). Both re-checked where cheap: `subprocess_backend.py:1135-1138` ("arms a
  **lifetime** deadline… `None` arms nothing"), `config/config.ts:272-274` (global config merged from
  `$XDG_CONFIG_HOME/opencode/{config.json,opencode.json,opencode.jsonc}`).
- **Blind pass first:** §1–§5 were formed before `reports/w1-impl/W1-IMPL-304.md` was opened (§8 is the claims audit).

## 1. Verdict, in one paragraph

The nine new tests are well-built *as pins* — concrete values, real child processes and real ledger, no sleeps,
function-scoped isolation — and exactly one of them is a fail-before anchor (the row-disclosure test, ×3). But the
PR's stated purpose is "PAA's mediation half is pinned against the real wire shape", and it is not: the fixture
`OPENCODE_EDIT_ASK` carries `toolCall.name = "edit"`, a key that **no ACP frame has** (SDK 0.21.0 `ToolCallUpdate`
has `kind`/`title`, not `name`; opencode v1.19.6's `pendingToolCall` emits no `name`). PAA's mediator keys the policy
and the journal label on `toolCall.name`, so against the frame opencode actually sends every ask is journalled
`unnamed` and refused under ASK, under `--allow edit*` and under BYPASS; the live test's `payload["tool"] == "edit"`
selector therefore finds nothing and a real run would report a **false "unmediated residual"** posture. On the
confirmed MAJOR (R-304-001): the current tests do **not** catch it — the `once` pin passes on the buggy selector by
opencode's list order alone, the suite has no always-first / always-only case, one pre-existing test asserts the
over-grant, and a mutant implementing the implementer's own proposed fallback survives the whole suite. REJECT until
the P1 list lands.

## 2. Per-test table (protocol step 2)

| # | Test (file:line) | Asserts behaviour with specific values? | Fails without the fix? | Deterministic / isolated? | Over-mocked? Mock = real contract? | Skip honest? |
|---|---|---|---|---|---|---|
| 1 | `test_initialize_advertises_read_only_client_capabilities` (`test_client_mediation.py:908-942`) | Yes — `caps == {"fs": {"readTextFile": True}}` (exact), then two negative asserts | No — pins pre-existing `client.py:327` (passes on main; FACT §3.1) | Yes — no child; `("true",)` argv; function-scoped ledger | Transport mocked (`client.call`), the unit `initialize()` is not; mock returns the full reply envelope, matching the real `call` → `_result_of`. The 2 negative asserts are redundant after the exact-equality one | n/a |
| 2 | `TestTheWriteResidual::test_a_write_tool_call_is_mediated_only_through_the_permission_ask` (:954-992) | Yes — `{"outcome":"selected","optionId":"reject-1"}`, PROPOSED `tool == "write"`, DENIED reason ⊇ `denied_unattended`, no COMPLETED; then `allow=["write*"]` → `allow-1` + COMPLETED | No — pre-existing behaviour | Yes — real child, real `SubprocessSandbox`, `timeout_seconds=None`, tree killed in `close`, fresh ledger | Not mocked. Vocabulary is the fake agent's (`name="write"`, `rawInput={command}`), not ACP's; proves the *ask* is mediated, not that a write is blocked (the agent never writes) — the docstring says so honestly | n/a |
| 3 | `TestTheWriteResidual::test_a_write_or_terminal_request_cannot_ride_the_fs_door` (:995-1032) | Yes — `[-32601, -32601]`, message ⊇ `fs/read_text_file`, `out.txt` absent | No — pre-existing | Yes | `_send` captured (transport); calls `_serve_agent_request` directly, not the read loop `_dispatch` | n/a |
| 4 | `TestTheRealWriteAskShape::test_an_edit_ask_under_unattended_ask_is_rejected_under_its_category` (:1073-1087) | Yes — exact reply `{"outcome":{"outcome":"selected","optionId":"reject"}}`; PROPOSED `== ["edit"]`; one DENIED `denied_unattended`; no COMPLETED | No — passes on main | Yes | No mocks — but **the fixture is not the real wire shape** (has `name`, lacks `kind`/`title`/`status`/`locations`/`content`; §4). The `edit` label it pins never appears for a real frame | n/a |
| 5 | `TestTheRealWriteAskShape::test_a_pre_allowed_edit_ask_selects_once_and_attests_it` (:1089-1105) | Yes — `optionId == "once"`, COMPLETED `== ["edit"]`, `result_sha256 == _outcome_sha256(sent)`, no DENIED | **No** — passes on the buggy selector *and* on the fix (FACT §3.2, §5); order-fitted; docstring "never … `always`" is false | Yes | No mocks; fixture fiction; direct `_mediate_permission` call | n/a |
| 6 | `test_an_opencode_acp_write_requires_a_permission_ask` (`test_opencode_permission_ask_live.py:101-160`) | Yes — `stop == "end_turn"`; ≥1 PROPOSED row with `tool == "edit"`; `hello.txt` absent | n/a — never run here (D4) | Isolated (tmp workspace, child torn down in `finally`); not deterministic by nature (live provider) | Not mocked — but the selector key does not match the label the mediator writes for the real frame (`unnamed`): a real run FAILS with the "the agent wrote without asking — record that as the row's approval posture" message while the file was, in fact, refused (FACT §4.2) | Skip is honest here (named, env-gated, exit 0) but it steers to XDG roots that can carry the suppressor (R-304-002); no `requires_opencode` marker |
| 7–9 | `test_every_real_row_discloses_acp_write_terminal_residual[claude-code\|codex\|opencode]` (`test_harness_rows.py:109-150`) | Yes — required phrases present in BOTH copies (`harness.py` and `manifest.py`), absent phrases, `approval_mode` values (`None` / `"auto-accept"`) | **Yes** — the only fail-before anchor: fails on main at `:120` ×3 (FACT §3.1) | Yes | Text assertions on product data — for a "disclosure" requirement the text *is* the product surface (ADR-0060 §5); acceptable. Chains of `assert … in text`: only the first is fail-before-provable (§3.1); `"operator decision D4"` literal locked (`:141`; a rename fails 1) | The installed-binary probes skip by name (`:153`, `:165`, `:179`) |

Totals: 9 new items; 3 fail-before anchors (one function); 5 pins of pre-existing behaviour (one of them order-fitted,
two of them on a fictional frame); 1 opt-in live test that would mis-report on a real run.

## 3. Fail-before proof and flakiness (protocol steps 3 and 5)

### 3.1 The PR's test files against pre-PR code (scratch, FACT)

`[RAN /tmp/trev-304/pre/.venv/bin/python -m pytest tests/acp/test_client_mediation.py tests/acp/test_opencode_permission_ask_live.py tests/thread/test_harness_rows.py -p no:cacheprovider -rs -v -o addopts=]`
-> **3 failed, 113 passed, 4 skipped** (15.51 s).

- **FAIL** (pin the PR's row-text change; the only fail-before evidence in the PR):
  `test_every_real_row_discloses_acp_write_terminal_residual[claude-code-CLI posture: --permission-mode acceptEdits]`,
  `[codex-…]`, `[opencode-approval posture: unverified]` — each at `tests/thread/test_harness_rows.py:120`
  (`assert "writes and terminals are unmediated" in joined`). On main the rows carry only three bypass strings
  (`native shell…`, `network egress…`, `package managers…`). Because the test is a chain of `assert … in text`, the
  later assertions (posture string, `"if driven via ACP"` absent, `approval_mode`, the D4 sentence) are *masked*; two
  cheap scratch mutations show they are real, though: HEAD's `harness.py` + main's `manifest.py` -> 3 failures on the
  manifest copy's first phrase; dropping the literal `operator decision D4` from both copies -> 1 failure (opencode).
- **PASS on pre-PR code** (regression pins of pre-existing behaviour — fine, and the implementer said so):
  `test_initialize_advertises_read_only_client_capabilities`, `TestTheWriteResidual` ×2, `TestTheRealWriteAskShape` ×2.
- **SKIP**: the live test (`:96`, named env skip) — never ran.

### 3.2 Do the current tests catch the confirmed MAJOR? (scratch, FACT) — No.

- The scratch tree's selector is byte-identical to HEAD's (docstring aside) — so "passes on main" == "passes on the buggy selector".
- Fixture-only mutant: with `OPENCODE_EDIT_ASK["options"]` reordered to `always, once, reject` and **code unchanged**,
  `test_a_pre_allowed_edit_ask_selects_once_and_attests_it` fails: `{'optionId': 'always'} != {'optionId': 'once'}`.
  The pin is true only because opencode lists `once` first.
- A scratch-only implementation of the fix (kinds narrowed to `("allow_once",)` / `("reject_once",)`, kind + id journalled)
  applied: the PR's whole mediation file -> **1 failed / 43 passed**, the failure being
  `TestOptionSelection::test_an_allow_verdict_prefers_the_allow_option` (:277-284), which asserts that a lone
  `allow_always` door is *selected*. All five PR-added mediation tests pass on both the buggy and the fixed selector:
  **if a fix is added and later reverted, no test in this PR fails.**
- MU9 below ("prefer `once`, else grant `always`" — the implementer's own F-1 proposal) survives the whole file.

### 3.3 Flakiness (real worktree, read-only, FACT)

`[RAN <wt>/.venv/bin/python -m pytest <3 files> -q -p no:cacheprovider -o addopts=]` ×3 ->
`116 passed, 4 skipped in 14.41s` (first run with `--durations=12 -rs`), `… in 9.62s`, `… in 9.71s`. Same four skips each
time (live `:96`; binary probes `:153/:165/:179`). Slowest item `TestClientCancel::test_cancel_reaches_the_agent_and_resolves_the_turn`
4.55 s (pre-existing, bounded polls). No variance; `git status --short` empty after every run.

## 4. R-304-T001 — the "real wire shape" is not on the wire (FACT, reproduced)

### 4.1 What the real frame is

- **SDK 0.21.0** (the version opencode 1.19.6 pins — `packages/opencode/package.json:57` `"@agentclientprotocol/sdk": "0.21.0"`):
  `schema.json` `$defs.ToolCallUpdate.properties` = `_meta, content, kind, locations, rawInput, rawOutput, status, title,
  toolCallId`; `required: ["toolCallId"]`. **No `name`.** `ToolKind` = `read|edit|delete|move|search|execute|think|fetch|
  switch_mode|other`; `PermissionOptionKind` = `allow_once|allow_always|reject_once|reject_always`.
  `dist/acp.js:1181-1197` `sendRequest` -> `sendMessage({jsonrpc, id, method, params})`: params are sent as-is (no strip, no add).
- **opencode v1.19.6 `packages/opencode/src/acp/tool.ts:124-138`** `pendingToolCall({toolCallId, toolName, state})` returns
  `{toolCallId, title: toolTitle(toolName, state.input, state.title), kind: toToolKind(toolName), status: "pending",
  locations: toLocations(toolName, state.input, cwd), rawInput: rawInput(toolName, state.input, cwd)}`. `toolName` lands in
  `kind` (`toToolKind("edit") == "edit"`, :49-53) and `title`. **No `name` property exists.**
- **`acp/permission.ts:61-70`** calls `connection.requestPermission({sessionId, toolCall: await permissionToolCall({toolCallId,
  toolName: permission.permission, input: permission.metadata}), options: permissionOptions})`; `permissionToolCall`
  (:118-137) = `{...pendingToolCall(...), locations: permissionLocations(...), ...(content.length ? {content} : {})}`
  — for the `edit` permission `content` is a `diff` object carrying the whole old/new text (:183-217). `selectedReply`
  (:219-223): only `once`/`always` are approvals.
- So the frame PAA receives for a `write` of `hello.txt` is:

  ```json
  {"jsonrpc":"2.0","id":7,"method":"session/request_permission","params":{
    "sessionId":"…","toolCall":{"toolCallId":"…","title":"/ws/hello.txt","kind":"edit","status":"pending",
      "locations":[{"path":"/ws/hello.txt"}],
      "rawInput":{"filepath":"/ws/hello.txt","diff":"@@ -1,0 +1,1 @@\n+hello\n"},
      "content":[{"type":"diff","path":"/ws/hello.txt","oldText":"","newText":"hello"}]},
    "options":[{"optionId":"once","kind":"allow_once","name":"Allow once"},
               {"optionId":"always","kind":"allow_always","name":"Always allow"},
               {"optionId":"reject","kind":"reject_once","name":"Reject"}]}}
  ```

  and the fixture at `test_client_mediation.py:1044-1062` is `{toolCallId, name: "edit", rawInput: {filepath, diff}}` — one key too many (`name`), four too few for what matters (`kind`, `title`, `status`, `locations`).
- Where the error entered the chain: INV-05 §3 ("`:61-70` forwards the ask with `toolName: permission.permission` (so
  `name="edit"`…)" — line 167 of its report), the implementer's §3 ("`[:63-70]` `toolName: permission.permission` (so
  `name == "edit"`)", tagged VERIFIED), the brief's own item 3 ("ask named `"edit"`"), and the code reviewer's "matches the
  v1.19.6 source point for point" — all read `permission.ts` and inferred the object; nobody read `pendingToolCall`.

### 4.2 Reproduction (scratch tree, pristine selector; `tests/acp/test_trev_304_realframe.py`)

Pushed through the real read-loop door (`client._dispatch(json.dumps(frame))`, `_send` captured, real `LedgerStore`):

| Policy | Journal label (`TOOL_CALL_PROPOSED.tool`) | Reply to the agent | Rows |
|---|---|---|---|
| `ASK` | `unnamed` | `{"outcome":"selected","optionId":"reject"}` | PROPOSED + DENIED "denied by policy: tool call carried no name: the policy cannot classify it" |
| `ASK` + `allow=["edit*"]` (operator pre-allow) | `unnamed` | `… "optionId":"reject"` | 0 COMPLETED |
| `BYPASS` | `unnamed` | `… "optionId":"reject"` | 0 COMPLETED |
| bash-shaped real frame (`kind: "execute"`, `rawInput: {command: "git status --short"}`) + `allow=["bash(git status*)"]` | `unnamed` | `… "optionId":"reject"` | 0 COMPLETED |
| the live test's filter `e.payload.get("tool") == "edit"` over the rows | — | — | **selects nothing** |

Mechanism: `client.py:748-766` — `raw_name = tool_call.get("name")` → not a non-empty string → `tool = "unnamed"`,
`named = False` → `decision = _UNNAMED_DECISION` (DENY, :155-159) *without consulting the policy*. Safe direction
(fail closed; nothing is ever over-granted) — but: (a) the operator's `--allow`/`--mode bypass` never reach an opencode
ask through `paa acp client`; (b) the journal never shows `edit` for a real ask; (c) the live test's first failing
assertion would be `assert edit_asks` at `:149` with "… the agent wrote without asking — record that as the row's
approval posture (#304), it is the unmediated residual" *while its own message would print `hello.txt written=False`* —
a false verdict from the test whose purpose is to produce the evidence that flips the row. (INFERENCE for the binary:
source at tag + schema; the live run is D4-forbidden and UNVERIFIED.)

Same assumption elsewhere (out of this PR's scope; see §10): ADR-0053 line 159 ("made on the tool name … `toolCall.name`
and `rawInput`" — and two lines later it names `kind` and `locations` as the protocol's structured fields);
`pipelines/conformance.py:2404-2407` (PAA's conformance probe *sends* `name`); `fake_agent.py:241-249`;
`client.py:944-950` `_summarize_tool_update` → `[RAN]` on a real `tool_call` update → `'tool': None`.

### 4.3 Consequences for the confirmed MAJOR (R-304-001)

On the real wire today the `always` over-grant is **unreachable for opencode** — not because PAA prefers `once`, but
because nothing is ever allowed (`unnamed`). The fix "prefer `*_once`, fail closed on only-`always`" is still right
(other agents, later builds, and the moment the label is fixed), but any test that claims to exercise the allow path
against "the real shape" is exercising a frame that never arrives. Order of work the tests should force: settle the label
question with a real-frame test first (P1-1), then the ordering tests on the real frame (P1-2/3).

## 5. Mutation thinking on the selection function (protocol step 4; scratch tree, FACT)

Oracle: the PR's `tests/acp/test_client_mediation.py` (44 items) run against each mutant of the pristine selector.

| Mutant | Change | Caught by | Verdict |
|---|---|---|---|
| MU1 tuple swap (`_ALLOW_OPTION_KINDS = ("allow_always","allow_once")`, loop unchanged) | — | nothing — **equivalent mutant**: the inner loop walks the *agent's* list and tuple membership is order-independent | A "fix" that only reorders the tuple is a silent no-op and every test stays green; P1 tests must fail on it (they do: always-first → `always` on this code) |
| MU1b always-wins whenever offered (a first pass for `allow_always`) | picks `always` whenever present | **1**: `test_a_pre_allowed_edit_ask_selects_once_and_attests_it` | caught — by the order-fitted pin alone |
| MU2 reverse agent-order scan (`reversed(options)`) | last allow-kind in the list wins | **1**: same test | caught by coincidence of this fixture's order |
| MU3 no fail-closed fallback (`for kinds in (wanted,)`) | allow + no allow door → `cancelled` | 3 (`TestOptionSelection` ×2, `TestTheLedgerAttestsTheSelectedOption` ×1) | caught |
| MU4 weak optionId guard (`if option_id:`) | truthy non-string ids (e.g. `123`) selected and sent | **nothing — SURVIVED** | gap (P2-5) |
| MU5 journal keyed on the verdict | COMPLETED whenever verdict ALLOW (pre-#274 bug) | 2 (`TestTheLedgerAttestsTheSelectedOption` ×2) | caught |
| MU6 ASK treated as allow (`is not DENY`) | unattended ask allowed through the `once` door | 5 | caught |
| MU7 fail-closed reason drops the selected kind/option | DENIED reason no longer names what was selected | 1 | caught |
| MU8 guessed optionId default (`option_id or "once"`) | a door with no id is fabricated and "selected" | 2 | caught |
| MU9 prefer `once`, else grant `always` (the implementer's F-1 proposal, "keeping `test_an_allow_verdict_prefers_the_allow_option` green") | order-independent, but a lone `always` door is granted | **nothing — SURVIVED** | the suite cannot tell the intended fix from a fix that keeps the over-grant |
| MU10 the narrow fix (standing kinds leave the selectable set) | always-only → reject | **1**: `test_an_allow_verdict_prefers_the_allow_option` (:277-284) — which asserts `("selected","a","allow_always")` for a lone `allow_always` door, i.e. **pins the over-grant** | that test must be rewritten (offer `allow_once`), never deleted |
| Fixture-only reorder (code unchanged) | `always` listed first | 1 (the PR's pin) | order-fitting proven (§3.2) |

Five-plus plausible bugs named and run; two survive. One more, not run: `client.py:800` keyed on `kind in _ALLOW_OPTION_KINDS`
while the selector is changed to treat `allow_always` as fail-closed — if the fix narrows `_ALLOW_OPTION_KINDS` itself (as
MU10 does) the two stay one table, which is exactly what the comment at :143-147 asks for; if it branches inside the
selector instead, a `allow_always` selection could be journalled COMPLETED as a refusal-mis-record. The P1-5 journal
tests would catch that (DENIED row required for always-only).

### 5.1 Mutation thinking on the live test's two selection points (`payload["tool"] == "edit"` / `end_turn`)

Not runnable here (opt-in, D4); reasoned, with the scratch evidence of §4.2:

| # | Mutation of the live test | What a real run would show | Caught by |
|---|---|---|---|
| L1 | `EDIT_ASK_TOOL = "write"` | filter never matches the mediator's label for the write ask → `assert edit_asks` fails with the false "wrote without asking" text | visible failure, mis-attributed; nothing in the loopback pins the constant to the mediator's label |
| L2 | filter dropped (any PROPOSED row — the pre-`387f3c87` shape) | a `bash` ask (denied) satisfies it; agent never attempts the write; `assert not written` passes too → **false green** | nothing today; the implementer's §8 case "asks for bash only" relies on the label filter, which does not fire on real frames (labels are `unnamed`) |
| L3 | `assert not written` removed | "the agent honours the rejection" unpinned | brief says keep it — kept |
| L4 | `end_turn` precondition dropped | a cancelled / errored turn read as a posture | the precondition is load-bearing, but `end_turn` alone does **not** discriminate: if the build surfaces a provider/auth failure as a normal turn (message "provider not found", no tool call), `stop == "end_turn"` holds, no ask crossed, and the message says "wrote without asking … unmediated residual" — INFERENCE; the error surface of `session/prompt` is UNVERIFIED (no binary). `updates` is collected and never read (`:109-113`; write-only) |
| L5 | lifetime budget kept at 120 s | a slow provider is killed at 120 s (`subprocess_backend.py:1135-1138`) → `ConnectionError`/`TimeoutError` from `prompt(timeout_seconds=300)`, not a verdict | R-304-003; nothing pins budgets |
| L6 | policy accidentally permissive | the agent is allowed and writes → `assert not written` fails (after the ask assert passes) — message says "the ask was answered with a rejection, yet hello.txt exists" (wrong reason, right verdict) | caught |
| L7 | XDG roots forwarded with a `permission.edit="allow"` config | the agent never asks → "wrote without asking … unmediated residual" — the opposite of the truth (posture was *suppressed*) | R-304-002; nothing pins the guard |

## 6. The live test: what to assert, what to pin (must-do)

- **Assert-what.** Three concrete assertions (`end_turn`, an `edit`-labelled PROPOSED row, `not written`) — each says
  what the opposite would mean. The second is keyed on a label the mediator does not produce for the real frame (§4).
  The test proves "the agent asked *and* PAA's answer was a refusal *and* the agent honoured it" only if the selected
  row is tied to the write; today it is tied to a fiction.
- **Over-mocked?** No mocks; real `opencode acp` through `resolve_opencode_acp_command()`. The *model* of the wire is
  wrong, not the wire.
- **Honest skip?** Honest here: named reasons, exit 0, nothing hidden (the body never ran). Two defects in the skip
  machinery: stacked `skipif`s report the env reason first and point at the XDG roots (`:96-100`, R-304-008); the module
  reads `os.environ` at import (`:82`) so the skip decision is untestable; and no `requires_opencode` marker although
  `pyproject.toml:141` registers one (a second opt-in vocabulary, `PAA_EVAL_*`, lives there). A wrong-version binary
  raises `PaaError` inside the body (FAIL, not skip) — decide and pin (P3-2).
- **What tests should pin for the forwarded-XDG defect (R-304-002):** (a) a pure, tested guard — when any forwarded
  `XDG_CONFIG_HOME` carries `$XDG_CONFIG_HOME/opencode/{config.json,opencode.json,opencode.jsonc}` with a `permission`
  or `tools` key (or an ancestor project `opencode.json{,c}` above the workspace), the live test **skips by name**
  ("forwarded config carries a permission rule — the default posture is not measurable"), and the failure message
  lists the forwarded names and the config path; (b) the docstring corrected ("`OPENCODE_PERMISSION` cannot; a
  permission rule in a config under a forwarded root can"); (c) a loopback case table over the guard (sketch P2-6).
- **What tests should pin for the budget defect (R-304-003):** the budgets become module constants and one loopback
  test pins the invariant "the session lifetime is unbounded or ≥ both handshakes + the prompt budget" (sketch P2-7);
  `timeout_seconds=None` at `:119-121`, as every loopback test in the sibling file does.
- **What tests should pin for §4:** the live test's row selector must be *label-independent* (the write tool's
  `rawInput` shape, visible in the redacted preview as `filepath=` and `diff=` — `[RAN]`
  `args_preview_redacted("edit", {"filepath": "/ws/hello.txt", "diff": "+hello"})` -> `edit(diff=<str len=6
  sha256=640d0f8d>, filepath=<str len=13 sha256=604375d7>)`; the `edit` tool's `{filePath, oldString, newString}` and
  `apply_patch`'s `{diff}` do not match), and a loopback contract test must prove the selector fires on the row the
  mediator writes for the REAL frame (sketches P1-6, P1-1).

## 7. Missing edge cases — prioritised (protocol step 6)

### 7.0 Validation of the sketches (FACT)

Written as `tests/acp/test_trev_304_sketches.py` in the scratch tree and run twice: against the current selector ->
**14 failed / 21 passed** (the 14 are the ordering, standing-grant and attestation cases; the 21 are pre-existing
fail-closed behaviours: empty list → `cancelled` at unit level, junk items skipped, malformed asks → `INVALID_PARAMS`
with no rows, opencode's real order through `_dispatch` → `once`); against a scratch-only fix -> **35 passed**. The
journal-attestation sketches passed only after adding `details` to `LedgerToolJournal.after/denied` in the scratch copy —
the real journal API has no slot for the kind (§7 P1-5).

### P1 — must add before the PR may say "pinned against the real wire shape" or close #304

**P1-1. The REAL opencode frame, end to end through the read loop** (fails today for the right reason: label `unnamed`).

```python
#: What opencode v1.19.6 emits for a `write` of hello.txt (acp/tool.ts:124-138 pendingToolCall +
#: acp/permission.ts:61-70,118-137). `toolName` (the permission category) is in `kind` and `title`; ACP's
#: ToolCallUpdate (SDK 0.21.0 schema.json) has NO `name`. `content` is omitted: PAA never reads it.
REAL_OPENCODE_EDIT_ASK: dict[str, Any] = {
    "sessionId": "agent-session-edit",
    "toolCall": {"toolCallId": "call-edit", "title": "/ws/hello.txt", "kind": "edit", "status": "pending",
                 "locations": [{"path": "/ws/hello.txt"}],
                 "rawInput": {"filepath": "/ws/hello.txt", "diff": "@@ -1,0 +1,1 @@\n+hello\n"}},
    "options": OPENCODE_OPTIONS,   # once / always / reject with kinds allow_once / allow_always / reject_once
}

async def _over_the_wire(ledger, policy, frame, monkeypatch) -> dict[str, Any]:
    client = AcpClient(("unused-agent",), policy=policy, ledger=ledger)
    sent: list[dict[str, Any]] = []
    async def capture(message): sent.append(message)
    monkeypatch.setattr(client, "_send", capture)
    client._dispatch(json.dumps(frame))            # the read loop's own door, not _mediate_permission
    tasks = list(client._request_tasks); assert len(tasks) == 1
    await asyncio.gather(*tasks); assert len(sent) == 1
    return sent[0]

@pytest.mark.parametrize("request_id", [7, "req-7"], ids=["int-id", "string-id"])
async def test_the_real_frame_under_an_explicit_edit_allow_takes_the_once_door(ledger, monkeypatch, request_id):
    reply = await _over_the_wire(ledger, ToolPermissionPolicy(mode=PermissionMode.ASK, allow=["edit*"]),
                                 {"jsonrpc": "2.0", "id": request_id, "method": "session/request_permission",
                                  "params": dict(REAL_OPENCODE_EDIT_ASK)}, monkeypatch)
    assert reply == {"jsonrpc": "2.0", "id": request_id, "result": {"outcome": {"outcome": "selected", "optionId": "once"}}}
    proposed = await tool_events(ledger, EventType.TOOL_CALL_PROPOSED)
    assert [e.payload["tool"] for e in proposed] == ["edit"]      # the label the policy judged
    assert not await tool_events(ledger, EventType.TOOL_CALL_DENIED)

async def test_a_real_bash_frame_under_an_explicit_allow_rule_is_allowed(ledger, monkeypatch):
    frame = {..., "toolCall": {"toolCallId": "c", "title": "git status --short", "kind": "execute", "status": "pending",
                               "locations": [{"path": "/ws"}], "rawInput": {"command": "git status --short", "cwd": "/ws"}}}
    reply = await _over_the_wire(ledger, ToolPermissionPolicy(mode=PermissionMode.ASK, allow=["bash(git status*)"]), frame, monkeypatch)
    assert reply["result"]["outcome"]["optionId"] == "once"
```

Case table: real frame × {ASK → `reject`, no COMPLETED; `allow=["edit*"]` → `once` + COMPLETED labelled `edit`; BYPASS → `once`;
real bash frame + allow rule → `once`}. Today all four resolve `unnamed`/`reject`. Until the label derivation is decided,
the SAME cases must exist as a *characterisation* test asserting today's behaviour (`unnamed`, DENIED "cannot classify")
so that the row text, CHANGELOG and README say the truth: through `paa acp client` PAA today refuses every real ask,
including pre-allowed ones, and no allow path against opencode is verified. The decision itself (derive a label from
`kind`/`title`? refuse with a dedicated reason?) belongs to the code owner; ADR-0053:159-162 must change with it.

**P1-2. Ordering: `always` listed before `once`** — unit, mediation and wire levels.

```python
ALWAYS_FIRST = [{"kind": "allow_always", "optionId": "always"}, {"kind": "allow_once", "optionId": "once"}, {"kind": "reject_once", "optionId": "reject"}]
assert _select_permission_option(ALWAYS_FIRST, allow=True) == ("selected", "once", "allow_once")

async def test_always_before_once_still_takes_the_once_door(ledger):
    client = AcpClient(("unused-agent",), policy=ToolPermissionPolicy(mode=PermissionMode.ASK, allow=["edit*"]), ledger=ledger)
    response = await client._mediate_permission(1, dict(REAL_OPENCODE_EDIT_ASK, options=ALWAYS_FIRST))
    assert response["result"] == {"outcome": {"outcome": "selected", "optionId": "once"}}
    completed = await tool_events(ledger, EventType.TOOL_CALL_COMPLETED)
    assert len(completed) == 1 and completed[0].payload["tool"] == "edit"
    assert completed[0].payload["result_sha256"] == _outcome_sha256(response["result"])
    assert not await tool_events(ledger, EventType.TOOL_CALL_DENIED)

# and the same options through _dispatch: reply["result"] == {"outcome": {"outcome": "selected", "optionId": "once"}}
```

**P1-3. Only `always` offered — fail closed, and say why.**

```python
ONLY_ALWAYS = [{"kind": "allow_always", "optionId": "always"}, {"kind": "reject_once", "optionId": "reject"}]
assert _select_permission_option(ONLY_ALWAYS, allow=True) == ("selected", "reject", "reject_once")
assert _select_permission_option(ONLY_ALWAYS[:1], allow=True) == ("cancelled", None, None)

async def test_only_always_offered_fails_closed_and_says_why(ledger):
    response = await client._mediate_permission(1, dict(REAL_OPENCODE_EDIT_ASK, options=ONLY_ALWAYS))   # policy allow=["edit*"]
    assert response["result"] == {"outcome": {"outcome": "selected", "optionId": "reject"}}
    assert not await tool_events(ledger, EventType.TOOL_CALL_COMPLETED)
    denied = await tool_events(ledger, EventType.TOOL_CALL_DENIED)
    assert "allow_always" in denied[0].payload["reason"] and "standing" in denied[0].payload["reason"]

async def test_only_always_without_reject_is_cancelled_and_journalled_denied(ledger):
    response = await client._mediate_permission(1, dict(REAL_OPENCODE_EDIT_ASK, options=ONLY_ALWAYS[:1]))
    assert response["result"] == {"outcome": {"outcome": "cancelled"}}
    assert "cancelled" in (await tool_events(ledger, EventType.TOOL_CALL_DENIED))[0].payload["reason"]
```
The reason text is the improver's; the sketch pins that it names the standing kind. `TestOptionSelection::test_an_allow_verdict_prefers_the_allow_option`
(:277-284) must be rewritten to offer `allow_once` — as written it is the one test that *requires* the over-grant.

**P1-4. The once door is not a door unless it has an id — never fall through to `always`** (a hostile-agent path today: `[RAN]`
`_select_permission_option([{"kind": "allow_once"}, {"kind": "allow_always", "optionId": "always"}, {"kind": "reject_once", "optionId": "reject"}], allow=True)`
-> `("selected", "always", "allow_always")` on the current code).

```python
assert _select_permission_option([{"kind": "allow_once"}, {"kind": "allow_always", "optionId": "always"}, {"kind": "reject_once", "optionId": "reject"}], allow=True) == ("selected", "reject", "reject_once")
```

**P1-5. Journal attestation of the selected kind and id — including one id under two kinds.** Needs an API slot:
`LedgerToolJournal.after(ctx, ok, result_sha)` / `denied(ctx, reason)` (`journal.py:548,580`) carry no details; add an
optional `details: Mapping[str, Any]` (or a `ToolCtx` field), bump `TOOL_CALL_PAYLOAD_VERSION` (2 → 3, `journal.py:107`,
ADR-0046) and update the tests that pin the v2 shape (≥12 files mention the version; the exact set UNVERIFIED — grep
`TOOL_CALL_PAYLOAD_VERSION`/`"v": 2`). Key names below are proposals.

```python
async def test_the_completed_row_names_the_selected_kind_and_id(ledger):
    await client._mediate_permission(1, dict(REAL_OPENCODE_EDIT_ASK))          # allow=["edit*"]
    (row,) = await tool_events(ledger, EventType.TOOL_CALL_COMPLETED)
    assert (row.payload["option_id"], row.payload["option_kind"]) == ("once", "allow_once")

SAME_ID_TWICE = [{"kind": "allow_always", "optionId": "allow"}, {"kind": "allow_once", "optionId": "allow"}]
async def test_one_option_id_under_two_kinds_attests_the_once_kind(ledger):
    response = await client._mediate_permission(1, dict(REAL_OPENCODE_EDIT_ASK, options=SAME_ID_TWICE))
    assert response["result"] == {"outcome": {"outcome": "selected", "optionId": "allow"}}
    (row,) = await tool_events(ledger, EventType.TOOL_CALL_COMPLETED)
    assert row.payload["option_kind"] == "allow_once"       # the id alone cannot say; :969-972 says so

async def test_a_fail_closed_denial_names_the_reject_kind_and_id(ledger):
    await client._mediate_permission(1, dict(REAL_OPENCODE_EDIT_ASK, options=ONLY_ALWAYS))
    (row,) = await tool_events(ledger, EventType.TOOL_CALL_DENIED)
    assert (row.payload["option_id"], row.payload["option_kind"]) == ("reject", "reject_once")
```
Also pin the version bump and that a PROPOSED row (written before the decision) carries neither key.

**P1-6. The live test must be false-verdict-proof, and the loopback must prove its selector.**

```python
# tests/acp/test_opencode_permission_ask_live.py
#: Keys of the write tool's ask metadata (opencode v1.19.6 tool/write.ts:58-61), as the redacted preview renders them.
WRITE_ASK_INPUT_KEYS = ("filepath=", "diff=")

def is_write_ask(payload: Mapping[str, Any]) -> bool:
    """A PROPOSED row for the `write` tool's ask, by the shape of its input — independent of the label."""
    preview = str(payload.get("args_preview_redacted", ""))
    return all(key in preview for key in WRITE_ASK_INPUT_KEYS)

# --- in the test body, replacing :138-160 ---
proposed = await ledger.events_since(…, event_types=[EventType.TOOL_CALL_PROPOSED], descending=True)
write_asks = [e for e in proposed if is_write_ask(e.payload)]
labels = sorted({str(e.payload.get("tool")) for e in proposed})
reasons = sorted({str(e.payload.get("reason")) for e in denied})
tool_updates = [u for u in updates if u["update"].get("sessionUpdate") in ("tool_call", "tool_call_update")]
last_text = "".join(u["update"]["content"]["text"] for u in updates
                    if u["update"].get("sessionUpdate") == "agent_message_chunk")[-400:]
written = (workspace / "hello.txt").exists()
if not write_asks and not tool_updates and not written:
    pytest.skip(f"inconclusive: the turn ended {stop!r} without any tool call — provider/message: {last_text!r}")
assert write_asks, (f"no write-tool ask crossed the boundary (stop={stop!r}, written={written}, labels seen: {labels}, "
                     f"reasons: {reasons}, tool updates: {len(tool_updates)}, last agent message: {last_text!r})")
for ask in write_asks:                       # unattended ASK refuses every ask; the row must say so
    assert any(d.payload.get("call_id") == ask.payload["call_id"] for d in denied), "a write ask was not refused"
assert not written, f"the asks were refused, yet hello.txt exists (labels: {labels})"
```
The first assertion now distinguishes the three cases the current message conflates: PAA refused an `unnamed` ask
(labels `['unnamed']`, reason "cannot classify"), the agent never asked (a tool update without an ask), or a provider
failure (no tool call at all → named skip, not a posture). And in the loopback:

```python
# tests/acp/test_client_mediation.py — the live check's selector against the mediator's real row
async def test_the_live_checks_write_ask_selector_matches_the_mediators_row_for_the_real_frame(ledger, monkeypatch):
    from .test_opencode_permission_ask_live import is_write_ask
    await _over_the_wire(ledger, ToolPermissionPolicy(mode=PermissionMode.ASK), REAL_FRAME, monkeypatch)
    rows = await tool_events(ledger, EventType.TOOL_CALL_PROPOSED)
    assert [is_write_ask(e.payload) for e in rows] == [True]        # FAILS today: the real frame's preview matches, but
    assert not is_write_ask({"tool": "bash", "args_preview_redacted": "bash(command=<str len=2 sha256=…>)"})
    assert not is_write_ask({"tool": "edit", "args_preview_redacted": "edit(filePath=…, newString=…, oldString=…)"})
```
(With the shape-based selector this contract passes today even though the label is `unnamed` — which is the point: the live
test stops depending on a label the mediator does not produce. If the team prefers the label-based selector, this
contract test fails until P1-1's label decision lands — either way it cannot be vacuous.)

### P2 — should add

**P2-1. Real frame through `_dispatch`** (routing, envelope, id echo for int and string ids) instead of direct
`_mediate_permission` — R-304-006; helper `_over_the_wire` above. Cheap, deterministic, no child.
**P2-2. Reject ordering.** `reject_always` before `reject_once` under a deny verdict → `reject_once`; decide and pin what a
lone `reject_always` does (a standing refusal is safe but hides later asks from the journal). `[RAN]` current:
`("selected", "always-reject", "reject_always")`.
**P2-3. Malformed asks — every branch of `client.py:738-745` is unpinned** (`[RAN grep -rn "requires 'options'\|requires a 'toolCall'" tests/]` -> nothing):

```python
@pytest.mark.parametrize("params", [
    {**_ask([])},                                   # empty options
    _ask({"kind": "allow_once", "optionId": "once"}),  # options is an object
    _ask("allow_once"), _ask(None),                 # string / null
    {"sessionId": "s", "toolCall": {...}},          # options absent
    _ask(ONLY_ALWAYS) | {"toolCall": "edit"},       # toolCall not an object
    {"sessionId": "s", "options": ONLY_ALWAYS},     # toolCall absent
], ids=[...])
async def test_a_malformed_ask_is_refused_invalid_params_and_leaves_no_row(ledger, monkeypatch, params):
    reply = await _over_the_wire(ledger, ToolPermissionPolicy(mode=PermissionMode.BYPASS), {"jsonrpc": "2.0", "id": 9, "method": "session/request_permission", "params": params}, monkeypatch)
    assert reply["id"] == 9 and reply["error"]["code"] == INVALID_PARAMS
    assert "session/request_permission requires" in reply["error"]["message"]
    for kind in (EventType.TOOL_CALL_PROPOSED, EventType.TOOL_CALL_COMPLETED, EventType.TOOL_CALL_DENIED):
        assert not await tool_events(ledger, kind)
```
FACT today: each returns `INVALID_PARAMS` and writes no row (the raise precedes `journal.before`). Note for the owner:
an unjournalled refusal is an audit blind spot — pre-existing, out of scope.
**P2-4. Malformed option items** — `["allow_once", None, 42, {"kind":"allow_once","optionId":"once"}]` under BYPASS → `once`,
PROPOSED + COMPLETED; `[{"kind": "allow_once"}, {"kind": 5, "optionId": "x"}, "junk"]` → `{"outcome": {"outcome": "cancelled"}}`,
PROPOSED + DENIED (both pass today — regression pins).
**P2-5. Non-string truthy `optionId` is not selectable** (MU4 survived): `[{"kind": "allow_once", "optionId": 123}, {"kind": "reject_once", "optionId": "reject"}]` → `("selected", "reject", "reject_once")`.
**P2-6. Forwarded-config guard (R-304-002) — pure helper + table.**

```python
_OPENCODE_CONFIG_FILES = ("config.json", "opencode.json", "opencode.jsonc")   # config/config.ts:272-274
_POSTURE_KEYS = ("permission", "tools")

def forwarded_config_reason(env: Mapping[str, str]) -> str | None:
    """A named skip reason when a forwarded XDG root can change the ask posture; None = the default posture is measurable."""
    root = env.get("XDG_CONFIG_HOME", "").strip()
    if not root: return None
    for name in _OPENCODE_CONFIG_FILES:
        path = Path(root) / "opencode" / name
        if not path.is_file(): continue
        try: data = _load_jsonc(path)             # JSONC-tolerant; comment-stripping + trailing commas
        except ValueError: return f"forwarded opencode config {path} is unreadable — not the default posture"
        if isinstance(data, dict) and any(k in data for k in _POSTURE_KEYS):
            return f"forwarded opencode config {path} carries {'/'.join(k for k in _POSTURE_KEYS if k in data)} — it can set permission.edit=allow"
    return None

@pytest.mark.parametrize(("files", "expected_none"), [
    ({}, True),                                             # no opencode dir
    ({"opencode/opencode.json": '{"model": "x"}'}, True),   # no posture key
    ({"opencode/opencode.json": '{"permission": {"edit": "allow"}}'}, False),
    ({"opencode/opencode.jsonc": '// c\n{"tools": {"write": true}}'}, False),
    ({"opencode/config.json": "{not json"}, False),         # unreadable -> refuse to measure
])
def test_forwarded_config_guard(tmp_path, files, expected_none):
    for rel, text in files.items():
        p = tmp_path / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text)
    assert (forwarded_config_reason({"XDG_CONFIG_HOME": str(tmp_path)}) is None) == expected_none
    assert forwarded_config_reason({}) is None
```
then `@pytest.mark.skipif(forwarded_config_reason(_LIVE_ENV) is not None, reason=forwarded_config_reason(_LIVE_ENV) or "")`,
and the docstring sentence corrected. Consider also an ancestor `opencode.json{,c}` above the workspace (project config, `config.ts:421,440`).
**P2-7. Budget invariant (R-304-003).**

```python
_HANDSHAKE_TIMEOUT_S, _PROMPT_TIMEOUT_S = 60.0, 300.0
_SESSION_LIFETIME_S: float | None = None    # subprocess_backend.py:1135-1138: a lifetime kill; None arms nothing

def test_the_agent_outlives_its_own_budgets() -> None:
    assert _SESSION_LIFETIME_S is None or _SESSION_LIFETIME_S >= 2 * _HANDSHAKE_TIMEOUT_S + _PROMPT_TIMEOUT_S
```
**P2-8. The fake agent speaks the real frame (pipe-level end-to-end; needs `tests/acp/fake_agent.py` in someone's write-set —
the implementer's D-1 NEED).** Generic door rather than a hard-coded scenario, so every P1 case can run through the real
child + sandbox + NDJSON:

```python
# fake_agent.py: new flag --ask-frame <file under the workspace>; new scenario "ask-frame"
if scenario == "ask-frame":
    with open(self._ask_frame, encoding="utf-8") as fh: params = json.load(fh)
    reply = self.request(session_id, "session/request_permission", params)
    self.update(session_id, json.dumps({"ask": _shaped(reply)}))      # what the agent OBSERVED on the wire
    self.result(request_id, {"stopReason": "end_turn"}); return

# tests/acp/test_client_mediation.py
async def test_the_real_frame_over_a_real_pipe_selects_once(ledger, tmp_path):
    frame = REAL_OPENCODE_EDIT_ASK
    (tmp_path / "frame.json").write_text(json.dumps(frame))
    agent = await drive(ledger, tmp_path, scenario="ask-frame", policy=ToolPermissionPolicy(mode=PermissionMode.ASK, allow=["edit*"]))
    assert (await agent.final_report())["ask"]["result"] == {"outcome": {"outcome": "selected", "optionId": "once"}}
    completed = await tool_events(ledger, EventType.TOOL_CALL_COMPLETED)
    assert [e.payload["tool"] for e in completed] == ["edit"]
```
**P2-9. Row test: one assertion per disclosure element** — parametrise over the required phrases so each is
individually fail-before-provable, and keep the two-copy loop. Once P1-1 is settled the opencode sentence must stop
saying "unmediated unless the agent asks permission" as if a granted ask were possible: through `paa acp client` today
PAA cannot honour any pre-allow for a real frame.
**P2-10. `--mode accept_edits` against the real frame** (the implementer's F-2): `[RAN by implementer]` `ACCEPT_EDITS` → `ASK` for
`"edit"`; pin the real-frame behaviour under `ACCEPT_EDITS` so the feature no-op (or its fix) is a decision, not an accident.

### P3

- **P3-1. Oversized ask.** opencode's `edit` ask carries `content` with the whole old and new text; a write that pushes the
  NDJSON line past `_MAX_LINE_BYTES` (4 MiB, `client.py:171,542-545`) raises `ConnectionError` and ends the read loop
  (`_fail_pending`) — the session dies instead of the ask being refused. Pre-existing; pin or decide (refuse the ask,
  keep the session).
- **P3-2. Live-test skip machinery.** One `skipif` whose reason lists every missing precondition (R-304-008); a wrong-version
  binary → decide skip-with-resolver-message vs FAIL and pin it with `monkeypatch` on `shutil.which` / the resolver; add
  `@pytest.mark.requires_opencode` (AGENTS.md convention; `pyproject.toml:141`) and unify the opt-in vocabulary.
- **P3-3. Case-variant labels.** `name: "Edit"` (fictional shape) → `--allow edit*` does not match → ASK → denied (fail
  closed; pre-existing). Pin only if a label normalisation is ever added.
- **P3-4. Flood.** > `_MAX_AGENT_REQUESTS` (32) concurrent asks → dropped unanswered (`:573-586`), agent left to its
  own timeout (opencode has none on the permission await: `permission/index.ts:98-105`). Fail closed; probably covered by
  the #278 tests — UNVERIFIED.
- **P3-5. Unicode / whitespace ids.** non-ASCII `optionId` round-trips; `"optionId": " "` is truthy and selectable today
  (`:980`) — decide whether whitespace-only is an id.

## 8. Claims audit (implementer's test claims; `reports/w1-impl/W1-IMPL-304.md`, read after §1–§7 were written)

| # | Claim (§) | Status | Evidence |
|---|---|---|---|
| C1 | "`[:63-70]` `toolName: permission.permission` (so `name == "edit"`) … `rawInput == {filepath, diff}`" — VERIFIED (§3) | **FALSE for `name`** | §4.1: `permission.ts` passes `toolName` to `permissionToolCall` → `pendingToolCall` (`tool.ts:124-138`) → `kind` + `title`; SDK schema has no `name`; the mediator reads `name` (`client.py:748`) → `unnamed` (§4.2). `rawInput` part TRUE |
| C2 | `TestTheRealWriteAskShape` ×2 pass on pre-change source — "regression pins … not fail-before evidence" (§6) | TRUE, honestly stated | §3.1 (both PASSED on main) |
| C3 | "Reversal … Revert `aeae708f`'s test hunk → nothing fails (pins, not fix)" (§7) | TRUE | and symmetric: the fix itself breaks no PR test (§3.2) |
| C4 | Live test "NOT RUN live, by D4 … `[UNKNOWN]` whether it would pass" (§6) | honest; now answerable | it would FAIL with a false posture message (§4.2; INFERENCE for the binary) |
| C5 | "the boundary-level pin covers what the pipe adds (nothing: `_serve_agent_request` hands `params` verbatim)" (D-1, §9) | MISLEADING | the pipe adds routing (`METHOD_REQUEST_PERMISSION` match), the JSON-RPC envelope and the verbatim id echo (`protocol.py:214-216`); unpinned for the real shape (R-304-006, P2-1) |
| C6 | F-1 fix proposal: "prefer `*_once` … fallback to `*_always` only when no `once` exists, keeping `test_an_allow_verdict_prefers_the_allow_option` green" (§9) | **DISAGREE — and it would have needed no new test** | MU9 (exactly this) survives the whole file; the "kept green" test asserts the over-grant (`:277-284`, MU10) |
| C7 | D-1 sketch: a fake-agent scenario emitting `name="edit"`, `rawInput={filepath,diff}`, ids `once/always/reject` (§9) | **FALSE shape** | must emit `kind`/`title`/`status`/`locations` and no `name` (P2-8) |
| C8 | "`Agent asks for bash only, never writes → no edit row → fails, and the message lists other asks seen: ['bash']`" (§8) | TRUE for the fictional shape; misleading on the real wire | real labels are `unnamed` → `other_tools == ['unnamed']` and the message still says "wrote without asking" |
| C9 | "`the turn ends abnormally → the test fails at the end_turn assertion`" when the store is not logged in (§8) | UNVERIFIED assumption | depends on whether `session/prompt` errors or returns `end_turn` with an apology (§5.1 L4); the fix is to read `updates`, not to trust `end_turn` |
| C10 | "the live test is opt-in, one child, bounded by `timeout_seconds=120/300`" (§7) | MISLEADING | 120 is a lifetime kill < the 300 s prompt (`subprocess_backend.py:1135-1138`) |
| C11 | `[RAN pytest <3 files> -> 116 passed, 4 skipped]` (§6) | VERIFIED | my 3 runs: identical |
| C12 | Row pin fail-before "3 failed, 2 passed, 1 skipped" against `b157f97b` src, failing at `:133`/`:141` (§6) | CONSISTENT (different base) | against pure `origin/main` the first assertion `:120` fails (§3.1); both say the row test is the anchor |
| C13 | §11.5 "`tests/acp/test_client_mediation.py:2` still says '(T2)'" listed out-of-scope | MIS-CLASSIFIED (file is in its write-set) — as the code reviewer found | n/a |

## 9. Findings (test quality; IDs `R-304-Tnnn`)

### R-304-T001 [BLOCKER] The "real wire shape" fixture is fictional: `toolCall.name` is not an ACP field; every real opencode ask is refused as `unnamed`, and the live test would record a false posture
- Location: `tests/acp/test_client_mediation.py:1044-1062` (`OPENCODE_EDIT_ASK`), `:1059-1105` (class docstring
  "pinned at the mediation boundary"), `:1093-1095` ("never … `always`, which opencode lists second");
  `tests/acp/test_opencode_permission_ask_live.py:58` (`EDIT_ASK_TOOL`), `:146` (selector), `:149-154` (message);
  consumer `src/paa/acp/client.py:748-766`; claim text CHANGELOG (Security bullet) / README row "options `once/always/reject`".
- Evidence: §4 (SDK schema, opencode source at tag, scratch reproduction: `unnamed` + `reject` under ASK, `--allow edit*`
  and BYPASS; live selector selects nothing). Posted to COMMS 10:45:58Z as FINDING → ALL.
- Why it matters: the PR's purpose under D4 is to pin PAA's half of the real ask shape; the pin is of a frame that never
  arrives, so the operator's `--allow`/bypass path against opencode is not pinned, not verified and — on the current
  mediator — not functional; the live test, the designated evidence for flipping the row, would produce a false
  "unmediated residual" verdict on its first real run; the ordering MAJOR is masked for opencode by this defect.
- Recommended: P1-1 (real-frame tests, incl. a characterisation of today's `unnamed` refusal until the label decision
  lands), P1-6 (label-independent live selector + loopback contract), correct the class docstring/CHANGELOG/README/row text,
  and open the label decision as its own ticket with ADR-0053:159-162 — do not close #304 on "pinned" before it is answered.

### R-304-T002 [MAJOR] The `once` pin is order-fitted and the suite has no ordering case — the confirmed MAJOR (R-304-001) is invisible to every test
- Location: `test_client_mediation.py:1089-1105`; `TestOptionSelection` `:273-311`.
- Evidence: §3.2 (passes on buggy selector and on the fix; fixture-reorder fails on unchanged code), §5 (MU1b/MU2 caught
  only by that pin; MU9 survives).
- Why it matters: the docstring asserts a property ("never the agent's session-wide `always`") the code does not have; the
  reversal test fails — reverting a fix fails nothing. P1-2/P1-3/P1-4 give the fail-before anchors (14 sketches fail today, §7.0).

### R-304-T003 [MAJOR] `TestOptionSelection::test_an_allow_verdict_prefers_the_allow_option` asserts the over-grant
- Location: `test_client_mediation.py:277-284` — a lone `allow_always` door, `allow=True` → `("selected", "a", "allow_always")`.
- Evidence: MU10 (the narrow fix) fails only this test; the implementer's F-1 proposal was explicitly designed to "keep it green" (§8 C6).
- Recommended: rewrite to offer `allow_once` (keep a second case asserting a lone `allow_always` is *not* taken — P1-3). Never delete.

### R-304-T004 [MAJOR] Live test: the no-ask outcome is not attributable — `end_turn` plus a label filter cannot tell "PAA refused it (`unnamed`)" or "the provider failed" from "the agent wrote without asking"
- Location: `test_opencode_permission_ask_live.py:109-113` (write-only `updates`), `:133-136`, `:146-154`.
- Evidence: §4.2 (filter selects nothing for the real frame), §5.1 L1/L2/L4 (false red and false green paths).
- Recommended: P1-6 — shape-based selection, require a matching DENIED row, include labels/reasons/last message in the
  message, named skip for "no tool call attempted".

### R-304-T005 [MINOR] The journal cannot attest once vs `always`, and no test asks it to
- Location: `client.py:799-808`, `journal.py:548,580` (no details slot), `client.py:969-972` (docstring admits the id cannot be reconstructed).
- Evidence: P1-5 sketches `KeyError: 'option_kind'` / `'option_id'` on current code (§7.0). Same-id-under-two-kinds is the case where the id lies.
- Recommended: P1-5 with the version bump.

### R-304-T006 [MINOR] The `INVALID_PARAMS` branches of `_mediate_permission` are unpinned anywhere in `tests/`
- Location: `client.py:738-745`. Evidence: grep empty; P2-3/P2-4 sketches pass today (21 pre-existing pins).
- Why: an empty/absent `options` or non-object `toolCall` is the simplest hostile ask; nothing proves it is refused, not approved, and leaves no row.

### R-304-T007 [MINOR] Weak `optionId` guard survives (MU4): a truthy non-string id is selected and sent
- Location: `client.py:979-981`. Recommended: P2-5.

### R-304-T008 [MINOR] The "real shape" pin bypasses the wire
- Location: `test_client_mediation.py:1059-1105` (direct `_mediate_permission`), vs the `_dispatch` door at `:551-623` and the
  capture pattern 30 lines above (`:995-1032`). Agrees with R-304-006; P2-1 helper; P2-8 for the real pipe.

### R-304-T009 [MINOR] Live-test skip machinery: no `requires_opencode` marker, a second opt-in vocabulary, stacked skip reasons, import-time env snapshot, wrong-version binary FAILs instead of a named skip
- Location: `test_opencode_permission_ask_live.py:82-100`; `pyproject.toml:141`. The skip here is honest (named, exit 0);
  these are operability defects of the skip, not a hidden failure. R-304-008; P3-2, P2-6.

### R-304-T010 [NIT] Row test: chain of `assert … in text` masks every assertion after the first; the literal `"operator decision D4"` is locked at `:141`
- Evidence: §3.1 (masking; D4 rename → 1 failure). Agrees with R-304-007. P2-9.

### R-304-T011 [NIT] `test_initialize_advertises_read_only_client_capabilities`: two negative asserts redundant after the exact-equality one; pins pre-existing behaviour (passes on main)
- Location: `test_client_mediation.py:940-942` (exact equality, then the two redundant negatives). Harmless.

### R-304-T012 [NIT] Oversized ask ends the session (4 MiB line cap vs opencode's `content` carrying whole texts) — unpinned, pre-existing
- Location: `client.py:171,542-545`; `permission.ts:183-217`. P3-1.

Out of scope (recorded, not counted): (1) the `toolCall.name` fiction is repo-wide — ADR-0053:159, `pipelines/conformance.py:2404-2407`
(PAA's own conformance probe sends `name`), `fake_agent.py:241-249`, `_summarize_tool_update` (`client.py:944-950`, `[RAN]`
→ `'tool': None` on a real `tool_call` update); (2) two opt-in vocabularies for opencode (`PAA_ACP_LIVE` vs `PAA_EVAL_*`);
(3) the invite in the live test's skip reason points at the XDG roots (R-304-008) while they can carry the suppressor (R-304-002).

## 10. Long-run test (independent) and dimension checklist

- **Source**: every fixture value except `toolCall.name` traces to a source line (options to `permission.ts:20-24`, `rawInput` to
  `write.ts:58-61`); `name` traces to a misread. The row test's phrases trace to `harness.py`/`manifest.py` text.
- **Load / Hostile**: hostile-agent asks — always-first, always-only, once-without-id-next-to-always (all over-grant today),
  malformed `options`/`toolCall` (refused, unjournalled), flood (dropped). The live test forwards allowlisted names only.
- **Operability**: live test opt-in; its first real run would be a false red (§4.2); budgets mismatch; skip reasons steer to XDG.
  Rollback: revert per commit; README regen after a partial revert. No state to migrate.
- **Reversal**: revert `3eb27deb` rows → `test_every_real_row_discloses_acp_write_terminal_residual` ×3 fails. Revert
  `aeae708f` tests → nothing. Add a selector fix and revert it → **nothing in this PR fails** today (§3.2); after P1-2/3/4/5,
  the 14 sketch cases fail.
- **Band-aids**: none in the tests (no sleeps, no swallowed errors, no weakened test — the PR only adds). One order-fitted
  pin with a false docstring sentence, and one fictional fixture presented as "the real shape".
- **Dimensions**: correctness vs acceptance — the D4 scope (docs + fake-agent test) is met in letter, not in substance for
  "pinned against the real wire shape"; root cause vs symptom — the ordering pin treats the symptom (opencode's order);
  regression/compat — none; concurrency — none; error handling — unpinned `INVALID_PARAMS`; security — T001/T002/T005;
  performance — none; rollback — per commit; observability — T005; maintainability — ruff/mypy untouched by this review
  (code reviewer ran 0/0 on the changed files); docs — CHANGELOG/README/ADR-0053 carry the `name`/`pinned` claims.

## 11. Cross-issue interactions (shared seam)

- `client.py::_select_permission_option` and `_mediate_permission` serve every `paa acp client -- <agent>`; INV-08 counts four
  reimplementations across #290/#303/#311/#416. The `toolCall.name` question is bigger than the selector: any adapter or
  bridge (#303 codex-acp, #311 claude bridge) that keys policy on `toolCall.name` will label every real ask `unnamed`.
  COMMS line posted for ALL at 10:45:58Z.
- `tests/acp/test_client_mediation.py` is the shared test file (main's journal tests + the PR's); P1 additions land there
  (`TestOptionSelection`, a `TestTheRealFrame` class) — merge order 307 → 290 → 304 → 311 → 416 → 303 means #304's P1 tests
  should be written against whichever selector lands first if #290 touches `client.py`.
- `tests/thread/test_harness_rows.py` is also edited by W1-IMPL-311 (bridge rows) — the PR's test is additive; no conflict expected.
- README STATUS block / CHANGELOG Security bullet: both must change when the `pinned` sentence is corrected.

## 12. Could not verify; cleanup record

- **Not verified**: the live behaviour of the opencode 1.19.6 binary (D4: no live run; the pinned binary under
  `/tmp/inv-304` was gone) — the wire-shape proof is source-at-tag + SDK schema + scratch reproduction; binary == tag source is
  INFERENCE. How opencode surfaces a provider failure over `session/prompt` (error vs `end_turn`). Whether the #278 flood tests
  cover concurrent asks (P3-4). The exact set of tests pinning the `TOOL_CALL_*` v2 payload for P1-5's version bump.
  `mypy`/`ruff` not re-run (code reviewer: 0/0 on the changed files).
- **Cleanup (FACT)**: `git -C /home/z/projects/PAA/wt/fix-304-acp-residual worktree remove --force /tmp/trev-304/pre` ->
  "worktree removed"; `rm -rf /tmp/trev-304` -> gone (`ls` ENOENT); `git worktree list | grep -c trev-304` -> `0`;
  real worktree afterwards `387f3c87` on `fix/304-acp-write-terminal-residual`, `git status --short` empty. The scratch's
  `src/` was pristine at removal (only `tests/` differed). Downloads (SDK tarball, two opencode files) lived under
  `/tmp/trev-304/dl/` and are deleted with it; re-fetch by the URLs in §0, SDK sha256 above.
- **Files written by this agent**: this report; one line appended to `RUN/COMMS.md`. Nothing else outside `/tmp/trev-304/`.
