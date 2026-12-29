<!-- ORCH-DIGEST:START -->
agent: W1-IMPR-304-A | role: IMPR | task: W1-IMPR-304-A | issue: #304
status: DONE (one DEFERRED-DEPENDENCY outside my write-set: ADR-0053 amendment + one help clause — NEED posted)
code_commits: 03a15e08 (branch fix/304-acp-write-terminal-residual, on top of 387f3c87) | files_changed: 7 (src/paa/acp/client.py, tests/acp/test_client_mediation.py, tests/acp/fake_agent.py, tests/acp/test_opencode_permission_ask_live.py, CHANGELOG.md, README.md, docs/Audit/agent-17-cli-api-acp.md — the last one a docs-lock citation re-point only)
tests: added 57, changed 13 (fixture/shape rewrites incl. the 2 PR pins replaced by TestTheRealFrame and the live test); scoped run: `pytest tests/acp tests/thread -q -p no:cacheprovider` -> 599 passed, 4 skipped (30.59 s); `pytest tests/conventions -q -p no:cacheprovider` -> 277 passed (exit 0); ruff 0 / mypy 0 on touched files; `scripts/status.py --check` OK
findings disposition: R-304-T001 BLOCKER FIXED (kind-keyed policy, real-shape fixtures, label-independent live check) · R-304-002 FIXED (forwarded-config guard + true docstring) · R-304-003 FIXED (unbounded lifetime, invariant pinned) · R-304-004 FIXED in my files ("(T2)" header, "verified build" wording) · R-304-006 FIXED (real frame through `_dispatch`) · R-304-008/009/010 FIXED-PARTIAL (one skip reason listing all preconditions; `requires_opencode` marker; `written` in every message) · R-304-T004 FIXED (label-independent, three outcomes told apart) · NOT MINE (second improver): R-304-001/T002/T003/T007, P1-2/3/4 · DEFERRED: R-304-009/T005 journal attestation (journal payload contract — version bump needed) · R-304-005/007/012 row-text precision (harness/manifest rows, not in my scope, no `name` claim in them) · R-304-T005 journal kind slot
verdict: n/a (improver)
ownership_violations: none (`_select_permission_option` byte-identical; `fake_agent.py` edited only for the name->real-shape emission as the brief extends)
deferred_dependencies: ADR-0053:107,:158-159 amendment text and a `--allow` help clause in src/paa/cli/acp.py:246-248 (both outside my write-set; NEED posted 11:19:00Z, CORRECTION 11:19:15Z)
out_of_scope_findings: 4 (conformance probe's fictional `name`; `_summarize_tool_update` reads `name`; `--mode accept_edits` no-op on the ACP client; the TREV's `edit`-tool metadata claim corrected — all writing tools ask `{filepath, diff}`)
least_confident_about: the live behaviour of the opencode 1.19.6 binary (D4: never run) — every wire-shape claim is SDK schema + source-at-tag + loopback; and the `move -> edit_move` label choice
confidence: high on the schema and the mediation change (schema fetched and hashed, 39 fail-before, reversal identical, mutation-checked selector) / med on live-test predictions
<!-- ORCH-DIGEST:END -->

# W1-IMPR-304-A · #304 · improvement: the BLOCKER — the real wire shape (R-304-T001)

Worktree `/home/z/projects/PAA/wt/fix-304-acp-residual`, branch `fix/304-acp-write-terminal-residual`,
start HEAD `387f3c87` (base `69f76506`), end HEAD **`03a15e08`**. Operator D4 binding held: no live
opencode run; the opencode row's approval posture stays "unverified" and its row text was not touched.

Label convention: **FACT** = read in the worktree or reproduced by a command shown here;
**INFERENCE** = follows from cited facts but not exercised; **UNVERIFIED** = not checked.

## 0. Schema verification (done before any code; every fetch listed)

Scratch `/tmp/impr-304-a/` — untrusted downloads only; read as data with `Read`/`grep` and
`python3 -I` fed a path argument; nothing executed from inside it. Removed at the end (§9).

| # | Fetch | Result |
|---|---|---|
| 1 | `GET https://registry.npmjs.org/@agentclientprotocol/sdk/0.21.0` | http 200, 3,307 B; `dist.tarball` = `…/sdk/-/sdk-0.21.0.tgz` |
| 2 | `GET` that tarball → `/tmp/impr-304-a/sdk-0.21.0.tgz`, extracted to `sdk-extract/` | http 200, 143,695 B; **sha256 `f19a8134c9060c3673bd58293597c6dd34004c626c7ecc09ef281af367f683f2`** (same digest W1-TREV-304 recorded) |
| 3 | `raw.githubusercontent.com/anomalyco/opencode/v1.19.6/packages/opencode/src/acp/tool.ts` | http 200, 364 lines, sha256 `decfa2d51b4edcf5a2259b754e1d6528b4d42aeff1309981c5ec19ff09d45e3e` |
| 4 | `…/acp/permission.ts` | http 200, 254 lines, sha256 `b83f1b30015f92f432e56a444a7304e131b1824b06870e7842c70db6bd969743` |
| 5 | `…/tool/write.ts` | http 200, sha256 `861de91cc67849e138c32a697c8eb1abab8e4912bfd97811ea1866b8e9af4096` |
| 6 | `…/tool/edit.ts` | http 200, sha256 `f84d9d242137e1f18ce912188efb7a97b71bf4f255e0a69f16a1fe9d1ff236d4` |
| 7 | `…/tool/apply_patch.ts` | http 200, sha256 `9bc5a1384a5e1b1cdd21943cb529dcde6e5e596706dee2111ccdb999d6b0ba22` |
| 8 | `…/permission/index.ts` | http 200, sha256 `5b9e4aa65290a39363722b9fae4c68080188d8ed76896afa0d96cd9dbfd2821d` |
| 9 | `…/config/config.ts` | http 200, sha256 `839c934f014c29a40f06cafd8bf2da1f0b2976ecd9e3e0f71b859792837ab14d` |
| 10 | `…/packages/core/src/global.ts` | http 200, sha256 `37c9aae045e01cd246cd9d8c489e84ea4849b6297d3a6f9ff9b1bca57f85c013` |
| — | Nine probe paths that 404'd while locating `Global` (`tool/patch.ts`, `global/index.ts`, `util/global.ts`, …) | deleted; 14-byte bodies, nothing read |

**Schema facts** [RAN `python3 -I` over `package/schema/schema.json`]:

- `$defs.ToolCallUpdate.properties` = `_meta, content, kind, locations, rawInput, rawOutput, status, title, toolCallId`;
  `required = ["toolCallId"]`. **No `name` property.** `kind`: `anyOf [ToolKind, null]`.
- `ToolKind` = `read | edit | delete | move | search | execute | think | fetch | switch_mode | other`
  (descriptions: edit "Modifying files or content", delete "Removing files or data", move "Moving or
  renaming files", search "Searching for information", execute "Running commands or code", think
  "Internal reasoning or planning", fetch "Retrieving external data", switch_mode "Switching the current
  session mode", other "Other tool types (default)"). The enum's own description: "Tool kinds help
  clients choose appropriate icons and optimize how they display tool execution progress." — an
  agent-reported category, not a security field. The trust model (ADR-0053's blind spot: the agent's
  report cannot be verified; the sandbox is the enforcing boundary) is unchanged by keying on it.
- `title`: `string | null`, "Update the human-readable title." `rawInput`: unconstrained. `locations`:
  `ToolCallLocation[] | null`, `{path: string (required), line?: uint32}`. `PermissionOption.required =
  [optionId, name, kind]`; `PermissionOptionKind` = `allow_once | allow_always | reject_once | reject_always`.

**opencode v1.19.6 source facts** (read as data):

- `acp/tool.ts:124-138` `pendingToolCall()` → `{toolCallId, title, kind: toToolKind(toolName), status:
  "pending", locations, rawInput}` — **no `name`**. `toToolKind` (:38-71): `bash|shell → execute`,
  `webfetch → fetch`, `edit|apply_patch|patch|write → edit`, `grep|glob|… → search`, `read → read`,
  `task → think`, default `→ other` — it never emits `delete`, `move` or `switch_mode`. `rawInput()`
  (:272-277) enriches shell input with `cwd`; `toLocations` (:73-101).
- `acp/permission.ts:20-24` options `once`/`always`/`reject` with kinds `allow_once`/`allow_always`/
  `reject_once`; `:61-70` `toolName: permission.permission` (the permission *category*) → `kind` +
  `title`; `:219-223` only `once`/`always` approve.
- **Every writing tool asks with the same metadata**: `write.ts:54-61`, `edit.ts:102-109` and
  `:145-152`, `apply_patch.ts:206-214` all call `ctx.ask({permission: "edit", …, metadata: {filepath,
  diff, …}})` (`apply_patch` adds a `files` list). This corrects W1-TREV-304's claim that the `edit`
  tool's ask metadata is `{filePath, oldString, newString}` — those keys belong to the tool's own
  input (`tool.ts` `diffContent`), not to its `ctx.ask` metadata. Consequence: the live check's
  `filepath=`/`diff=` shape selector covers `write`, `edit` **and** `apply_patch` asks alike.
- `permission/index.ts:143-151` `always` → `approved.push({permission, pattern, action: "allow"})`
  per pattern of `info.always` (the second improver's domain, R-304-001).
- `config/config.ts:272-274` loads `config.json`, `opencode.json`, `opencode.jsonc` from
  `Global.Path.config`; `core/src/global.ts:13` `const config = path.join(xdgConfig!, "opencode")`
  (and `:64` `OPENCODE_CONFIG_DIR` overrides it — an env flag the child never receives, the env being
  built from the forwarded names only). `config.ts:566-578` maps `tools.*` into `permission`
  (`write|edit|patch` → `perms.edit`). `:276-284` a legacy `config` *directory* there is imported.

## 1. Finding-by-finding disposition

| Finding | Severity | Disposition | Evidence / commit |
|---|---|---|---|
| **R-304-T001** `toolCall.name` is fictional; every real ask `unnamed` + refused under ASK/allow/BYPASS; live selector finds nothing | BLOCKER | **FIXED** | §2.1: `_KIND_TOOLS` keys the policy on `kind` (`client.py:185-206, :800-820, :1051-1067`); fail-before **39 failed / 34 passed** on `387f3c87`'s client (`/tmp` log, reproduced below), reversal identical; fixtures real (`test_client_mediation.py:1057`, `fake_agent.py:239-317`); live selector label-independent (`test_opencode_permission_ask_live.py:100-107`). `03a15e08` |
| R-304-T001 (live test) false "unmediated residual" verdict | BLOCKER | **FIXED** | `judge_turn` (`:258-335`) + offline table (`:555`) — refused / no tool call / wrote without asking told apart; `fs/read_text_file` rows are reads, not asks |
| R-304-T004 no-ask outcome not attributable | MAJOR | **FIXED** | same `judge_turn`: `written` and the stop reason in every message; a non-`end_turn` turn with no write is a named skip, a written file is a failure whatever the stop |
| R-304-006 "real shape" pin bypasses the wire | MINOR | **FIXED** | `_over_the_wire` (`test_client_mediation.py:1088`) pushes the full JSON-RPC request through `_dispatch`; int and string ids echoed (`:1128`) |
| R-304-002 forwarded XDG roots carry opencode's permissions; docstring false | MINOR | **FIXED** | `forwarded_config_reason` (`:143-180`): `permission`/`tools` key in `$XDG_CONFIG_HOME/opencode/{config.json,opencode.json,opencode.jsonc}` → named skip; unreadable, or the legacy `config/` dir → named skip; docstring corrected (`:1-48`); table test `:428` |
| R-304-003 lifetime budget 120 s < prompt 300 s | MINOR | **FIXED** | `_SESSION_LIFETIME_S = None` (`:92`), handshakes 60 s, prompt 300 s; invariant test `:399` |
| R-304-008 stacked skip reasons, env reason first | NIT | **FIXED** | one `skipif`, reason from `live_skip_reason` (`:233-255`) naming every missing precondition; pinned `:457`; the run here prints all three |
| R-304-009 / R-304-T005 journal cannot attest once vs `always`, no kind on the row | MINOR | **DEFERRED** | needs `details` on `LedgerToolJournal.after/denied` + `TOOL_CALL_PAYLOAD_VERSION` 2→3 (ADR-0046) — a journal payload contract change outside my ownership (brief §8); `_select_permission_option` is the second improver's; `option_kind` should land with it |
| R-304-010 `end_turn` message omits `written` | NIT | **FIXED** | `written` is in `observed` for every verdict |
| R-304-004 "(T2)" header; "verified build" wording | MINOR | **FIXED in my files** | `test_client_mediation.py:1` header; live docstring says "version-pinned OpenCode build"; `cli/acp.py:389` is outside my scope (see NEED) |
| R-304-T009 no `requires_opencode` marker | MINOR | **FIXED** | `@pytest.mark.requires_opencode` on the live test (`:341`); `PAA_ACP_LIVE` kept as the opt-in (unifying the two vocabularies is out of scope) |
| R-304-T003/MU4-style pins, P1-2/3/4/5 ordering + attestation | MAJOR | **NOT MINE** | `_select_permission_option` byte-identical to `387f3c87` [RAN `git diff 387f3c87..HEAD -- src/paa/acp/client.py` hunks: constants, `_mediate_permission`, `_unclassified_decision` only]; the second improver's brief owns them. `TestOptionSelection` untouched; `OPENCODE_EDIT_ASK` kept its name so their `dict(OPENCODE_EDIT_ASK, options=…)` sketches still apply |
| R-304-005/007/012 row-text precision; R-304-T009 NIT; R-304-T006 malformed-ask pins (P2-3); P2-2, P2-4, P2-5, P2-9..P3-5 | various | **DECLINED (out of scope / not fail-before)** | rows live in `thread/harness.py` + `agents/manifest.py` (not in my scope; they make no `name` claim — "asks under the edit category" is true of opencode's permission category). The malformed-ask pins pass on today's code (TREV §7.0: 21 pre-existing) and the brief requires new tests to fail on today's code; noted for the delta reviewer |

## 2. Code changes per file, with rationale

### 2.1 `src/paa/acp/client.py` (+108/−10)

- **Module docstring (:24-38)**: new "What the policy is keyed on" paragraph stating the schema
  (no `name`), the `kind` → vocabulary mapping, that the title is never consulted, and that
  `other`/off-schema/absent kinds are refused **by name**, under BYPASS too.
- **`_KIND_TOOLS` (:185-199)** — `Final[Mapping[str, str]]` as `MappingProxyType` (the repo's
  convention, `effect_classification.py:175`). The decision table, with evidence:

  | `kind` | policy key | why |
  |---|---|---|
  | `edit` | `edit` | matches `edit*` in `DEFAULT_MUTATING_TOOLS`; `--allow 'edit*'` meets opencode's `write`/`edit`/`apply_patch` asks (all `kind: "edit"`, `toToolKind`) |
  | `execute` | `bash` | the shell class, under the name the CLI's own help example `'bash(git *)'` is written in; PLAN's `bash*` glob refuses it |
  | `delete` | `delete` | matches the policy's `*delete*` mutating glob → PLAN refuses |
  | `move` | `edit_move` | a rename is a filesystem change; **no `move*` glob exists in the mutating set**, so a bare `move` would be *allowed* by PLAN ("plan mode allows read-only tools") — filed under the write-class so PLAN refuses it; `--allow 'edit'` (no star) still excludes moves, `--deny 'edit_move'`/`'*move*'` targets them |
  | `read`, `search`, `think`, `fetch`, `switch_mode` | their own names | non-mutating per the schema descriptions; mediated normally (ASK asks, BYPASS/PLAN allow) |
  | `other`, off-schema, non-string, `null`, absent | — | unclassifiable: `_unclassified_decision` — the policy is never consulted |

  Evidence for "BYPASS must mediate a well-formed frame": the brief's own rule; and today's
  behaviour (fail-before run) refused an `edit`/`execute` frame under BYPASS as `unnamed`.
- **`_UNCLASSIFIED_TOOL = "unclassified"` (:202)** replaces the label `unnamed`: a real frame is
  never "named" — what is missing is a classifiable *kind*. Journal-visible change; the only in-repo
  consumer of the label `unnamed` was the old test (`grep`'d: `client.py`, `test_client_mediation.py`
  only).
- **`_mediate_permission` (:800-820)**: `tool_kind = tool_call.get("kind")`; `tool =
  _KIND_TOOLS.get(tool_kind) if isinstance(tool_kind, str) else None` (a non-string kind is
  unclassifiable, not a lookup error — an unhashable kind would otherwise raise); `None` → label
  `unclassified` + `_unclassified_decision(tool_kind)`; else `self._policy.evaluate(tool, arguments)`.
  `rawInput` stays the arguments unchanged; `title`/`locations` are not read (display fields; no
  journal slot — see DEFERRED). The `name` read is **gone**: a frame carrying `name: "edit"` and no
  `kind` is unclassified (pinned).
- **`_unclassified_decision(kind)` (:1051-1067)**: DENY with the reason stated once —
  `tool call carried no kind: the policy cannot classify it` when the kind is `None`/absent/empty,
  else `tool call kind <kind>repr: the policy cannot classify it`, the kind redacted (`redact`) and
  bounded (`_MAX_KIND_CHARS = 64`) because it is agent-controlled bytes going into the ledger; the
  journalled reason keeps the existing `denied by policy: ` prefix (`_denial_reason`), as the old
  `unnamed` refusal did.
- **`_select_permission_option`, `_ALLOW_OPTION_KINDS`, `_REJECT_OPTION_KINDS`**: untouched
[RAN `diff` of the function text against `git show 387f3c87:src/paa/acp/client.py` → IDENTICAL].

### 2.2 `tests/acp/fake_agent.py` (+61/−10) — the `name`→real-shape emission only

`ask_permission` emits `{toolCallId, status: "pending", kind, title, locations, rawInput}`:
`execute` → `rawInput {command, cwd}` (as `tool.ts` `rawInput` enriches it), title = command,
`locations [{path: cwd}]`; `edit`/`read`/`delete`/`move` → `{filepath[, diff]}` under the workspace,
title and `locations` = the path; other kinds → `{}`; `--no-kind` omits `kind` entirely. Flags:
`--tool-kind` (default `execute`), `--no-kind` (replaces `--unnamed-tool`), `--tool-path`, `--tool-command`
(`--tool-name` removed). `import os` moved to the module top (stdlib-only still; zero paa imports).

### 2.3 `tests/acp/test_client_mediation.py` (+543/−26)

- Header "(T2)" → plain (R-304-004). `drive()` takes `tool_kind`/`tool_path`/`no_kind`.
- `_execute_call()` (:164) builds a real bash-shaped `ToolCallUpdate`; the three `_ask()` helpers
  (`TestTheJournalIdsAreMinted`, `TestTheLedgerAttestsTheSelectedOption`,
  `TestJournalLineageCorrelation`) now carry it — no `toolCall.name` anywhere in the suite
  [RAN `grep -n '"name"' tests/acp/test_client_mediation.py tests/acp/fake_agent.py` → the three
  schema-required option `name` labels at :1068-1070 and the deliberate negative fixture at :1377
  ("the fictional name key is not a classification"); `fake_agent.py`: none].
- `OPENCODE_EDIT_ASK` (:1057-1072) = the real opencode write ask (kind/title/status/locations/rawInput,
  once/always/reject); `_wire_request` (:1075), `_over_the_wire` (:1088 — `_dispatch`, one task,
  reply captured at `_send`), `_labels`.
- `TestUnattendedPolicyWiring` → `--no-kind` under BYPASS: `reject-1`, label `unclassified`,
  "carried no kind". `TestTheWriteResidual` → `tool_kind="edit"`, `allow=["edit*"]`, label `edit`.
- **`TestTheRealFrame` (:1116-1425)** — the P1-1 cases through the read loop:
  `--allow edit*` → `once` + PROPOSED/COMPLETED `edit` + hash attests the sent bytes, int and string
  ids echoed (2); ASK → `reject`, label `edit`, reason `denied_unattended` + "ask mode asks by
  default" and **not** "cannot classify"; BYPASS → `once` + COMPLETED `edit`; real bash frame +
  `bash(git status*)` → `once` + COMPLETED `bash`; `deny edit*` under BYPASS → reject + "denied by
  rule: edit*"; `ask bash(curl *)` under BYPASS → denied_unattended; PLAN → "plan mode forbids
  mutating tools"; every other kind under BYPASS → `once` under its own label (7, incl.
  `move → edit_move`); PLAN refuses exactly `delete`/`move` and allows the rest (7); unclassifiable
  kinds refused by name even under BYPASS — `other`, off-schema `refactor`, non-string `42`,
  secret-shaped kind redacted (4); absent and explicit-null kind → "carried no kind" (2); the
  fictional `name: "edit"` is not a classification (1); the title is never the policy key (2).
- **`TestTheLiveCheckSelector` (:1426-)** — the contract with the live check: the selector fires on
  the mediator's real row for `write`/`edit` and `apply_patch` metadata (2) and stays silent on bash,
  read-shaped and diff-only asks (3).

### 2.4 `tests/acp/test_opencode_permission_ask_live.py` (+561/−30, `ruff format` applied — the file is new)

- Docstring rewritten: true about the config bypass (R-304-002), "version-pinned build", the frame
  has no `name`, "green run attests the ACP door, not the thread row's `opencode run`".
- `is_write_ask` (:103) — shape, not label. `forwarded_config_reason` (:143) + `_load_opencode_config`
  / `_strip_jsonc` (:182-231: comments and trailing commas outside string bodies; JSON first).
  `live_skip_reason` (:233). `judge_turn` (:261) — the verdict as text: `None` = measured;
  `inconclusive:` = skip; else failure — `written` first (wrote past the rejection / wrote without
  asking), then unrefused asks (a failure: under unattended ASK every ask must leave a DENIED row),
  then the three inconclusive cases.
- Budgets (:90-92) unbounded lifetime; `_SKIP_REASON` computed once at import; `requires_opencode`
  marker; the body raises the resolver's own `PaaError` for a wrong-version binary (a failure with
  the remedy — decided, documented at :345-347, not pinned: it is `resolve_opencode_acp_command`'s
  already-pinned refusal).
- Offline pins that always run (23): budgets invariant; selector negatives; the guard table (7);
  the reason names file and key; the skip reason table (4); `judge_turn` table (8); message content.

### 2.5 `CHANGELOG.md` (+12): one `### Fixed` bullet (first under the heading). The PR's earlier
Security bullet left untouched (its sentence is true now that the loopback pins the real shape).

### 2.6 `README.md`: Build-status row 307 hand-measured `603 (acp 280 + thread 323)`
[RAN collect-only → `280 tests collected` / `323 tests collected`]; STATUS block regenerated by
`scripts/status.py --write` → `337 files, 189,580 physical lines; 11,803 tests collected` (+57 = my
57 new tests; +74 lines = `client.py`).

### 2.7 `docs/Audit/agent-17-cli-api-acp.md:94`: `test_client_mediation.py:163` → `:194`. The new
test lines pushed the cited line onto a blank one and the docs-reference lock failed
(`test_every_referenced_line_is_not_blank`); re-pointed by reading the target — `:194` is
`async def test_close_kills_the_whole_session`, the test the sentence names (the old `:163` was
already mid-`test_handshake_session_and_streamed_updates`, pre-existing drift). No content change.

## 3. Test evidence — fail-before, reversal, mutations

**Fail-before** [RAN `.venv/bin/python -m pytest tests/acp/test_client_mediation.py -o addopts="" -q --tb=no -rf`
against `387f3c87`'s `client.py` with the real-shape fake agent and fixtures] → **39 failed, 34 passed
(11.81 s)**. First failure text: `…'tool': 'unnamed'… and 'unnamed' == 'bash'`. The 39: 3
`TestPermissionMediation` (bash label, pre-allow `allow-1`, ask rule), `TestUnattendedPolicyWiring`,
2 `TestTheLedgerAttestsTheSelectedOption` (now on the real bash shape), `TestJournalLineageCorrelation`
(fs-read label still `fs/read_text_file`, the permission row `unnamed`), `TestTheWriteResidual`, and all
31 `TestTheRealFrame` cases. The 34 that pass are pins of pre-existing behaviour (deny rule → refused
either way, journal-id minting, fs, stream, cancel, option selection, envelope).

**Reversal** [RAN the two test files with `PYTHONPATH=/tmp/impr-304-a/reversal/src`, a copy of `src/`
whose `client.py` is `git show 387f3c87:…` (1 occurrence of `tool_call.get("name")`)] → **39 failed,
62 passed, 1 skipped**, and the failing-id set is **identical** to the fail-before list
(`diff` → IDENTICAL). The `TestTheLiveCheckSelector` contract passes under the reverted client —
label-independent by design, which is the property; non-vacuity shown by mutation instead:

**Mutations of `is_write_ask`** [RAN on `TestTheLiveCheckSelector` + the live module]:
keyed on `command=` → 3 failed (both positives + the bash negative); `return True` → 4 failed
(the three negatives + the offline negatives). Restored (sha256 matched the backup).

**Live module's offline pins**: new tests of new helpers — they did not exist before, so their
"fail-before" is trivial (AttributeError); the behavioural proof is the mutation runs and the
TREV's reproduced R-304-002/003 reasoning. Stated plainly: the live body never ran here (D4).

**Mutation check of the fix itself** (the reversal above is exactly that): reverting `client.py`
fails 39 tests; nothing else changes.

## 4. Optimisations applied / declined

| # | Item | Verdict |
|---|---|---|
| 1 | Kind → policy-key table; `name` read removed; unclassifiable refused by name | **APPLIED** (§2.1) |
| 2 | Real-shape fixtures + `_dispatch` helper; P1-1 cases incl. BYPASS/PLAN/deny/ask-rule | **APPLIED** |
| 3 | Label-independent live selector + loopback contract; `judge_turn` pure and tested offline | **APPLIED** |
| 4 | Forwarded-config guard (JSONC-aware) instead of dropping `XDG_CONFIG_HOME` | **APPLIED**; dropping the root would also drop the operator's provider config (opencode's auth/config live under the forwarded roots) and could make the agent unable to reach a provider at all |
| 5 | Unbounded session lifetime; one skip reason; `requires_opencode` marker | **APPLIED** |
| 6 | Journal `option_kind`/`kind` on TOOL_CALL rows (R-304-009/T005, P1-5) | **DECLINED — out of ownership**: needs `LedgerToolJournal.after/denied(details=…)` + `TOOL_CALL_PAYLOAD_VERSION` 2→3 (ADR-0046) + the ≥12 files pinning v2. Should land with the second improver's selector change |
| 7 | `_summarize_tool_update` reading `name`/`tool` on `session/update` frames | **DECLINED** — FINDING posted; different event (`ACP_TOOL_CALL_OBSERVED`, v1) and outside the brief's identity item |
| 8 | `pipelines/conformance.py:2404-2407` fictional `name` | **DECLINED** — FINDING posted (dead scenario: the probe drives only `stream`/`die`/`hang`) |
| 9 | `--mode accept_edits` no-op for ACP (`edit_tools` default is `write_file/edit_file/apply_patch`) | **DECLINED** — `coder/permissions.py` / `cli/acp.py`; FINDING posted (F-2 of W1-IMPL-304) |
| 10 | Path-aware argument rules for edit asks (reviewer's #14) | **DECLINED — NOT WORTH IT** (L, high risk), as the reviewer judged; `rawInput` stays the flattened arguments |
| 11 | Row-text precision (R-304-005/007/012) | **DECLINED** — not in scope; rows make no `name` claim |

## 5. Scoped commands and results (all in the worktree at `03a15e08` unless noted)

- [RAN `pytest tests/acp tests/thread -o addopts="" -q -p no:cacheprovider -rs`] → **599 passed,
  4 skipped (30.59 s)**. Skips: the live test (one reason listing all three missing preconditions) and
  the three installed-binary probes in `test_harness_rows.py`.
- [RAN `pytest tests/conventions -q -p no:cacheprovider`] run 1 → 1 failed (`test_docs_references::
  test_every_referenced_line_is_not_blank`, the shifted citation) → re-pointed → run 2 → **exit 0**
  (277 items, 4 lines of 72/72/72/61 dots, no F).
- [RAN `pytest tests/agents/test_acp_adapter.py tests/agents/test_acp_transcript_digest.py
  tests/agents/test_adapter_usage_attestation.py tests/thread/test_harness_runner.py`] → 58 passed
  (the other `AcpClient` consumers; none drives a permission ask).
- [RAN `ruff check --no-cache` on the 4 code files] → All checks passed. [RAN `mypy src/paa/acp/client.py`]
  → no issues. [RAN `grep` on the diff for `noqa|cast(|type: ignore`] → none added.
- [RAN `scripts/status.py --write`] → wrote the block; [RAN `scripts/status.py --check`] → matches.
- [RAN `git branch --show-current` before the commit] → `fix/304-acp-write-terminal-residual`;
  `git status --short` empty after.

## 6. Residual risks for the delta reviewer

1. **`move → edit_move`** is the one label I had to choose rather than read off an existing glob.
   It is documented at the table and pinned under BYPASS and PLAN; if the owner prefers another
   spelling, `_KIND_TOOLS` + two parametrisations are the whole change.
2. **`other` is refused even under BYPASS.** opencode maps `websearch`, `external_directory` and
   anything not in `toToolKind`'s switch to `other`; under `paa acp client` those asks are refused
   as `unclassified` and **cannot be pre-allowed** (the policy is never consulted). This is the
   brief's explicit instruction ("other → unknown/fail-closed") and the schema's own "default"
   bucket; it is a UX consequence worth knowing for a BYPASS operator.
3. **`fetch` and `switch_mode` are mediated as non-mutating**: PLAN and BYPASS allow them. A fetch
   is network egress, which is the sandbox's boundary (`allow_network=False` by default), not the
   policy's; `switch_mode` lets the agent change its own mode when pre-allowed or under BYPASS — the
   agent's internal posture is not PAA's to verify (ADR-0053's blind spot), and under ASK it is
   refused like everything else.
4. **Label rename `unnamed` → `unclassified`** is journal-visible; nothing in-repo consumed
   `unnamed` besides the old test. ADR-0053:107 still says "A call with no tool name is denied" (NEED).
5. **The live test was never run** (D4). What is proven: the selector fires on the mediator's real
   rows; `judge_turn` on synthetic rows; the budgets. What is not: that opencode's binary emits the
   tag's shape, that a provider failure arrives as `end_turn` + message (it would be an inconclusive
   skip either way), and that `apply_patch`'s metadata reaches the frame verbatim (source-read only).
6. **`_summarize_tool_update`** still reads `name`/`tool` on `session/update` frames →
   `ACP_TOOL_CALL_OBSERVED.tool` is `None` for real agents (FINDING posted).
7. **Journal attestation of `option_kind`** still absent (DEFERRED, §1) — a standing `always` is
   invisible in the ledger until the second improver's change lands with a version bump.
8. **`--mode accept_edits`** still a no-op on the ACP client (FINDING posted).
9. The conformance probe's fictional `name` would be refused as `unclassified` if its dead
   `permission` scenario were ever driven (FINDING posted).
10. Second improver: `_select_permission_option` is untouched; on the real frame the `always`-first
    over-grant (R-304-001) is now **reachable** for opencode too — this fix unmasks it. Their P1-2/3/4
    tests should be written against `OPENCODE_EDIT_ASK` (real shape, same name).

## 7. Long-run test

- **Source**: every field name on the wire is read from the hashed SDK tarball and the opencode
  sources at tag (§0); every key the live selector uses (`filepath`, `diff`) is cited to three
  tool files; the kind table cites the schema enum and `toToolKind`. The one TREV claim I
  corrected (`edit`'s metadata) is recorded with line numbers.
- **Load** (100x, concurrency, partial failure): the mediation path adds one dict lookup per ask — no
  new I/O, no state, no queue; concurrency unchanged (the per-ask task set and `_MAX_AGENT_REQUESTS`
  are untouched). Partial failure: a ledger that raises in `journal.before` still surfaces as
  `INTERNAL_ERROR` exactly as before (nothing moved). The live check runs one child, torn down in
  `finally`; its lifetime is unbounded, bounded only by the prompt's 300 s — the same posture as
  every loopback test in the sibling file.
- **Hostile input**: `kind` non-string (unhashable) → unclassifiable, no exception; off-schema,
  secret-shaped (redacted, bounded to 64 before the 200-char reason cut), empty, `null`, absent →
  refused by name; a frame carrying the old `name` key is not classified by it; the title is never
  read. `rawInput` non-dict → `{}` as before. JSONC parser: string bodies with `//`/escapes are kept;
  an undecidable config skips. All pinned except `rawInput` (pre-existing).
- **Operability** (observe, roll back, migrate): observe — the DENIED row's reason names the kind
  ("`tool call kind 'other'`", "`carried no kind`"), the PROPOSED row's label is the class; a new
  class is a one-line table entry with a test row. Roll back — revert `03a15e08`; the 39 tests fail
  again (reversal run); README must be regenerated after a partial revert. Migrate — no persisted
  format changes (journal payload v2 untouched); the only visible change is the label string.
- **Reversal**: which test fails if the fix is reverted — every one of the 31 `TestTheRealFrame`
  cases, `TestTheWriteResidual`, `TestUnattendedPolicyWiring`, the 3 `TestPermissionMediation`
  label/allow cases and the 2 journal tests on the real bash shape (39, identical to fail-before).

## 8. Out-of-scope findings and deferred dependencies (exact text)

**DEFERRED-DEPENDENCY (NEED posted):**

1. `docs/adr/0053-acp-v1-minimal.md` — two stale claims (`:107` "A call with no tool name is denied
   without a policy lookup"; `:158-159` "(`toolCall.name` and `rawInput`)"). Proposed **Amendment
   2026-12-29 (#304): the permission key is the ask's `kind`** (append after the 2026-12-28 amendment):
   > A `session/request_permission` ask carries a `ToolCallUpdate` (ACP SDK 0.21.0
   > `schema.json`) — `toolCallId`, `title`, `kind`, `status`, `locations`, `rawInput` — and no
   > `name`; the field §Decision named as the key never existed, and until #304 every real ask was
   > refused as unclassifiable under every mode. The policy is now keyed on the `kind`'s category,
   > mapped onto the tool-name vocabulary the rules are written in (`edit` → `edit*`, `execute` →
   > `bash(...)`, `delete`, `move` → `edit_move`, the rest under their own names), over `rawInput` as
   > the arguments; the title is never consulted. An ask whose `kind` is the schema's `other`, is
   > off-schema or absent is denied without a policy lookup, by name, under BYPASS too. The blind
   > spot in Consequences is unchanged in kind — the `kind` is as agent-reported as a name would
   > have been — and the locations cross-check remains a candidate follow-up.
2. `src/paa/cli/acp.py:246-248` — the `--allow` help should say which names the rules match for an
   ACP agent: one clause, e.g. "rules match the call's ACP `kind` category — `bash(...)` for shell,
   `edit*` for file writes (write/edit/apply_patch), `delete`, `edit_move`, `read`, `search`, `think`,
   `fetch`, `switch_mode`; an `other` or missing kind is refused by name".

**FINDINGS (posted to ALL):** `pipelines/conformance.py:2404-2407` fictional `name` (dead scenario);
`client.py::_summarize_tool_update` reads `name`/`tool` → `tool: None` on real frames;
`--mode accept_edits` no-op on the ACP client. Also noted, not posted: the TREV's §4.1/§6 claim about
the `edit` tool's ask metadata is wrong (§0) — harmless to their conclusions, which erred on the
narrow side.

## 9. Cleanup record

- No process started is still running (the two background conventions runs completed; no servers).
- `/tmp/impr-304-a/` removed at the end: SDK metadata + tarball + `sdk-extract/`; the ten opencode
  source files listed in §0; `commit-msg.txt`; `fail-before-ids.txt`, `reversal-ids.txt`;
  `conventions.log`, `conventions2.log`; `head_mediation.py`, `live_backup.py`; `reversal/` (a copy
  of `src/` with `387f3c87`'s `client.py`); `mypy/` cache. Verified gone by `ls`.
- Files written by this agent: this report; four lines in `RUN/COMMS.md` (START, NEED, FINDING,
  CORRECTION) + DONE at the end. Nothing else outside `/tmp/impr-304-a/`. No `gh`, no push, no full
  suite, no live opencode run; `_select_permission_option` untouched; `git status --short` empty.
