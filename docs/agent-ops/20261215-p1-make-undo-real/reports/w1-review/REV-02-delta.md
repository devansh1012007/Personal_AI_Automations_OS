<!-- ORCH-DIGEST:START -->
agent: W1-REV-02 | scope: delta review of the wave-1 IMPROVEMENT commits only (4f717dc..HEAD = 1280b5b + 4c554ca + d9d384f) | status: DONE
verdict: APPROVE-WITH-CHANGES — all five verification items pass except one MINOR truth defect in the R-W1-108 mutant-verification claim (the described mutant empirically SURVIVES the new pin; evidence below). The landed code, docs, and disclosures are truthful and green; the correction needed is a forward claim-correction, not a code change.
findings: 0 BLOCKER / 0 MAJOR / 1 MINOR (R-W1-201) / 1 NIT (R-W1-202) / 0 new code defects
blockers_major_open: none
confidence: high — every claim re-verified against HEAD source by direct read (15+ anchors), scoped suites re-run in this environment (test_protocol.py 29 passed; the four touched test files 123 passed; docs-lock 19 passed), and the one disputed mutant-kill claim DISPROVEN by an empirical /tmp mutant run (real tree untouched, verified `paa.__file__` = /tmp/rev2-mut/src/paa/__init__.py)
<!-- ORCH-DIGEST:END -->

# Delta review — W1-REV-02 (wave 1, run 20261215-p1-make-undo-real)

**Branch:** `ops/20261215-p1-make-undo-real` (verified `git branch --show-current`)
**Delta range:** `4f717dc..HEAD` — three commits: `1280b5b` (tests, 5 files), `4c554ca` (docs, 7 files), `d9d384f` (report SHA-fill, 1 file).
**Mode:** read-only; no commits made, nothing pushed. COMMS START `2026-12-15T22:30:45Z`; last line read at start: W1-IMPR-01 DONE `22:22:37Z`.
**Inputs:** the improver's report `reports/w1-improve/IMPR-01.md` treated as hypotheses (standing orders §4), verified against HEAD source.

---

## 1. The mcp_server payload-contract pin — TRUTHFUL v2 ✓ (one claim in a sibling finding excepted, §6)

**The pin asserts the new shape** (`tests/mcp_server/test_protocol.py:400-426` at HEAD): `payload["v"] == 2` for both rows, exact key-set equality for PROPOSED (10 keys) and COMPLETED (7 keys), optional `effect`/manifest fields pinned absent-not-null on this door.

**Every half of it checks out against the writers:**
- `TOOL_CALL_PAYLOAD_VERSION = 2` (`src/paa/coder/journal.py:107`), used by all four writers (`:509, :557, :598, :629`).
- PROPOSED's 10-key base dict (`journal.py:508-519`) is key-for-key the test's proposed set; the optional `effect` (`:525-526`) and the manifest pair (`:527-532`, both-or-neither) ride only when the ctx carries them.
- COMPLETED's 7-key dict (`journal.py:597-605`) matches; optional `effect` at `:611-612`.
- The absent-not-null expectation is truthful *for this door*: the MCP server builds a bare `ToolCtx` (`src/paa/mcp/server.py:773-780`) with no `effect`/`workspace_manifest_*` arguments, and nothing between `:782` and the `after()` close assigns one — so on the MCP door those fields are always absent, never null. The "when present" side is genuinely pinned elsewhere: `GOLDEN_PROPOSED_WITH_EFFECT` / `GOLDEN_COMPLETED_WITH_EFFECT` / `GOLDEN_PROPOSED_WITH_MANIFEST` exist and assert exact-dict equality against the journal (`tests/ledger/test_coder_events.py:168, 184, 189, 213, 230`), with the effect sub-payload carrying `"v": 2` (`:154`). Not a weakening: exact key-set equality kills key loss, phantom keys, and null-substitution, all of which the old `v==1` probe could not.
- **Sibling scan verified**: `test_policy_profile_refusal.py:96,111` pins POLICY_BLOCKED `v==1` and `test_tools.py:78` pins MEMORY_SIGNAL_EXTRACTED `v==1` — both v1 families, correctly untouched (only the TOOL_CALL_* and EFFECT payloads bumped).
- **Mutation spot-check (reasoned from the diff, as briefed)**: mutant "version regression" (`"v": TOOL_CALL_PAYLOAD_VERSION` → `1`) necessarily REDs on `assert payload["v"] == 2` (`assert 1 == 2`); phantom-effect and key-loss mutants necessarily RED on the set-equality asserts. The claimed failure modes and file:line (`test_protocol.py:403/426`) are consistent with the diff. [RAN pytest tests/mcp_server/test_protocol.py → **29 passed in 1.68s** — the mandated re-run, green.]

## 2. R-W1-001's docs — accurate against the code ✓ (3 spot-check claims + anchor sweep)

**Claim 1 — EFFECT_PAYLOAD_VERSION=2**: `src/paa/effects/spec.py:79` (`EFFECT_PAYLOAD_VERSION = 2`), reader accepts `(1, 2)` via `_SUPPORTED_EFFECT_VERSIONS` (`:85`). Doc claim (ADR-0054 amendment, ledger.md §"Coder tool-call payloads") matches. ✓

**Claim 2 — kinds/actions vocab**: `EffectKind` = `file_write, file_edit, file_delete, workspace_drift, irreversible` (`spec.py:131-135`); `CompensationAction` = `remove, restore, recreate, restore_snapshot` (`spec.py:151-154`). ADR-0054's amendment says v1 was write/edit + remove/restore and v2 widens with `file_delete`/`workspace_drift` + `recreate`/`restore_snapshot` — exactly the delta between the v1 docstring ("file_write/file_edit are the v1 compensable kinds", spec.py header) and the enum. ✓

**Claim 3 — the sweep carry**: `close_interrupted_calls` (`src/paa/ledger/recovery.py:754`) + `_carried_effect` (`:643`) exist with the described semantics — the docstrings state the window-2 carry and that the copy is *not* verbatim (round-trips through `EffectSpec.from_payload` → `to_payload`, malformed reads as absent). ledger.md's sentence ("copies the PROPOSED's effect through the total reader … never copied verbatim") is content-true. ✓

**Citation validity**: every source anchor I opened in the new ledger.md/coder.md/ADR sections resolves to the cited content — `journal.py:107/:499/:548/:580`, `test_coder_events.py:67`, `replay.py:150` (`_PHASE_MAP` — the fold-keys-off-event-type claim), `registry.py:83` (`EFFECT_BEARING_EVENT_TYPES` — the completed/failed-only claim), `recovery.py:643/:754`, `loop.py:479` (`_capture_for_journal`) / `:349` (the call site) / `:697-699` (ToolCtx's three new optional fields), `fs_write_tools.py:197`, `effects/files.py:176`, `shell_tools.py:360`, `spec.py:94` (`OWNER_EVENT_TYPES`) / `:183` (`effect_id_for_tool_call`), and the registry's state_version ordering (`registry.py:156-183`). The ADR-0055 re-anchor lands on `tests/pipelines/test_rpc_host.py:420` = `class TestProtocolPins` whose docstring is verbatim the cited sentence. **[RAN pytest tests/conventions/test_docs_references.py tests/conventions/test_markdown_links.py → 19 passed.]** The per-file test-count claims in effects.md's done-when line (21/31/26/45) match actual collection exactly (counted via `pytest --collect-only`: 21, 31, 26, 45).

**R-W1-002's honesty (item 3 of the mandate)** — covered here because it rides the same docs commit: the coverage matrix's "No" rows are each code-true: the facade `coder/pipeline.py:657-668` builds `ToolCtx` without any effect/manifest field (zero effects minted — "no capture seam" is literally true); the shell branch mints no effect (`coder/loop.py:512-520` — "nothing mints one here"); child-declared `modified` maps to `(EffectKind.IRREVERSIBLE, None)` (`effects_declare.py:102`); the multi-file `apply_patch` no-per-file-effect row is pre-existing disclosed text. The facade tool-loop gap is stated plainly in three places (effects.md matrix + Known gaps, coder.md Known gaps) with the Wave-2 ticket named. No over-claim found: nothing in the landed docs says shell drift or facade runs are undoable today.

## 3. The new tests — exist, assert behavior, fail-without-fix reasoning ✓ (except the R-W1-108 kill claim, §6)

- **failed-child-declares, one-shot door** (`test_sandboxed.py::test_a_failed_child_that_declares_still_lands_compensable_effects`): real child writes `leaked.txt`, returns `status: "failed"`; the door plans declares unconditionally after the child resolves (`sandboxed.py:317` — verified, no status gate), first effect rides the entrypoint row. The pin asserts FAILED verdict + COMPLETED entrypoint row + `rows[1]["effect"]` compensation + registry walk. **Fails without**: the feared regression (gating `plan_declared_effects` on `status == "completed"`) drops the effect → `rows[1]["effect"]` KeyErrors — exactly the improver's claimed failure mode, consistent from the diff. ✓
- **wire twin** (`test_rpc_host.py::test_a_failed_child_that_declared_keeps_its_effect`, mode `declare_then_fail`): asserts `[(1, "effects_declare")]` COMPLETED + effect + compensable registry walk — pins the declare's independence from the run verdict. ✓
- **P2 pins**: `0o4755` capture→delete→recreate round-trip (asserts `prior_mode == 0o4755` and restored `S_IMODE == 0o4755` — dies if privileged modes stop riding or the executor drops chmod); exactly-64 through the door (records equality `(1, ENTRYPOINT) + 2..64 effects_declare`, 64 payloads, registry `owner.seq == 64..1` — the `>` → `>=` bound mutant necessarily REDs at the records assert, previously only killable at the validator layer); unicode path end-to-end + two-capture manifest determinism; nested-dir truth pin (extraneous file pruned, husk remains — matches the verified `workspace.py` prune behavior and is honestly disclosed in effects.md, not aspirational); ENAMETOOLONG honest pin (`errno == 36` + the empty-`d/` husk partial state, with an explicit re-read-if-wrapped docstring). All 123 tests in the four touched files **[RAN → 123 passed in 13.21s]**.
- **R-W1-108 parse-layer pin**: the class exists, calls `_validate_declared_path` directly (no jail), and the drive-letter attribution test (`exc.value.reason == "path escapes the workspace jail"`) is a genuinely new, uniquely-attributed assertion. But its headline claim — see §6 — does not hold.

## 4. Scoped suites re-run in this environment

```
[RAN pytest tests/mcp_server/test_protocol.py -p no:cacheprovider -> 29 passed in 1.68s]   (mandated re-run)
[RAN pytest tests/pipelines/test_sandboxed.py tests/pipelines/test_rpc_host.py
      tests/pipelines/test_effects_declare.py tests/effects/test_files_delete.py
      -W ignore::pytest.PytestUnraisableExceptionWarning -> 123 passed in 13.21s]
[RAN pytest tests/conventions/test_docs_references.py tests/conventions/test_markdown_links.py
      -> 19 passed]
```
No failures; no new warnings beyond the pre-existing unraisable-exception hygiene item the improver already triaged (TREV note).

## 5. Commit hygiene ✓

- `git log 4f717dc..HEAD` shows exactly 3 commits, all trailers complete (`Task: T-IMPR-1`, `Agent: W1-IMPR-01`, `Wave: 1`, `Report: …`), and each commit's file list exactly matches its message scope (tests commit: 5 test files; docs commit: modules ×3 + adr ×3 + report; SHA-fill commit: report only). No COMMS.md committed (protocol rule 8 ✓). No forbidden operations visible in the delta (no amend/reset/etc.).
- `d9d384f` is a disclosed placeholder-fill (`<filled at close>` → real SHAs, verbatim diff inspected) — clean. Observation, not a finding: the digest's `report_commit: 4c554ca` line is now one commit stale (the report also rode `d9d384f`); self-referential and harmless.

## 6. Findings

### R-W1-201 [MINOR] — the R-W1-108 mutant-kill claim is false as described; the described mutant survives the new pin
**Claim under test** (commit message 1280b5b bullet 3; IMPR-01 §1 R-W1-108 row; §5.4; COMMS DONE `22:22:37Z` "survivor mutant now RED"): *"the narrow mutant that previously survived everything (removing only `path.startswith("/")`) now goes RED on the new pin (8 cases fail: 7 param + 1 drive-letter)"*.

**Evidence — empirically disproven** (in `/tmp/rev2-mut`, a copy; `paa.__file__` verified as `/tmp/rev2-mut/src/paa/__init__.py`; real tree untouched):
```
[RAN mutant M1: effects_declare.py:217 reduced to
     if path.startswith("\\") or _ESCAPE_SHAPED.match(path):
   i.e. ONLY path.startswith("/") removed — exactly the described mutant
 -> pytest tests/pipelines/test_effects_declare.py::TestParseLayerEscapeRules
 -> 8 passed, 0 failed   (ALL GREEN — the "survivor" still survives)]
[RAN harness sanity mutant M2: line 217 → if False:  (whole escape rule off)
 -> 3 FAILED: [\\etc/passwd], [C:temp/x.txt], drive-letter attribution test]
```

**Why M1 is unkillable by any behavior-level test**: every absolute posix path (`/a/b.txt` included) splits into a leading `""` part, so the traversal-parts rule (`effects_declare.py:223-224`) re-refuses it with the **identical** category message; the `startswith("/")` sub-condition is logically subsumed — dead code, not a coverage gap. The new pin's own docstring admits this ("doubly redundant"). The drive-letter class is attributed to `_ESCAPE_SHAPED` (`:109`, `^[A-Za-z]:`), which M1 keeps. The improver's claimed kill counts are also arithmetically unachievable under the described mutant (max 3 cases can ever fail: `\\etc/passwd` via posix-rule message mismatch, `C:temp/x.txt` DID-NOT-RAISE, drive-letter attribution), yet §1 claims 8 and §5.4 claims 5 (`/etc/passwd + 3 siblings` — but `/etc/passwd` cannot fail under any escape-line mutant while the traversal rule stands).

**Impact**: none on shipped behavior — the pin is real, green, and adds direct parse-layer coverage plus the drive-letter attribution; the src rule is redundant, not wrong; all suites pass. The defect is evidentiary: a mutant-verification claim entered the commit message, the report, and COMMS that a re-run does not support — exactly the class of claim standing orders §5 exists to police, and the same pass correctly REJECTED history-rewriting for R-W1-003.

**Required disposition**: forward CORRECTION only (consistent with the pass's own R-W1-003 treatment) — (a) a CORRECTION COMMS line from W1-IMPR-01 or an ORCH-recorded correction; (b) a correction note in the report path (addendum, not a history edit). Optionally, Wave-2 src honesty: delete the dead `startswith("/")` sub-condition or make the escape classes' messages distinguishable — either makes the claim true in the only way it can be.

### R-W1-202 [NIT] — IMPR-01 §5.4 internal arithmetic inconsistency
Same root as R-W1-201: §5.4's "FAILED x8 — …[/etc/passwd] (+ 3 sibling params) and the drive-letter attribution test" enumerates 5, while §1 claims "7 param + 1 drive-letter" = 8; neither is achievable under the described mutant (max 3, M2 evidence). Fold into R-W1-201's correction.

## 7. What I did not verify
- The improver's five /tmp mutants beyond the two I re-derived (M1 disproven, M2 sanity); the gate-pin mutants B/C were verified by reasoning from the diff only (set-equality asserts make them necessarily RED — no empirical re-run).
- The scoped 1641-test ×2 determinism claim (I re-ran the mandated pin suite + the four touched files + docs-lock; the full scoped set was not re-run per standing orders §15 economy).
- The 8.8 ms median capture-cost figure (W0 benchmark provenance; the doc's hedging — "measured, not aspirational", Wave-2 instrument distinguished — is internally consistent and no counter-evidence found in the delta).
- docssite `--check` and ruff/mypy were not re-run (out of the mandated scope; the delta touches tests + docs only, and the docs-lock I did re-run is the citation gate).

## 8. Reversal note
Revert `1280b5b` → the gate test REDs again on `v == 1` (original failure), the new pins vanish; revert `4c554ca` → the disclosure prose vanishes with no citation breakage (docs-lock still green — verified by construction: the new prose is not citation-targeted except the ADR-0055 re-anchor, which points at pre-existing test content). Each new test's kill-power is analyzed in §3/§6 above.
