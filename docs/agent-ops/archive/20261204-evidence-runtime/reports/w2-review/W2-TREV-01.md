<!-- ORCH-DIGEST:START -->
agent: W2-TREV-01 | scope: wave2/tests — T-005 profiles+ledger, T-006 claude-code adapter+eval harness | verdict: APPROVE-WITH-CHANGES (tests) — but wave GATE IS RED: 6 pytest failures + stale README status block, all implementation-side, see R-W2T-008..010
tests_reviewed: 51 | fail-before/pass-after confirmed: 0 / reasoned: 49 / not-possible: 2
findings: BLOCKER 1 | MAJOR 2 | MINOR 3 | NIT 2
flaky_suspects: none material (2 low-risk, see §4)
missing_edge_cases: P1 4 | P2 7 | P3 5
mutation_survivors: 4 of 10 plausible bugs not caught (§3)
changed_behavior_without_tests: none in the wave's own surfaces; BUT see R-W2T-008 (fresh-interpreter import cycle introduced by agents/base.py:471 bottom-import — uncovered by any test until the conventions probe caught it at the gate)
confidence: med-high (all scoped runs green ×2 byte-identical; fail-before reasoned from import surface + impl reports, not independently re-proven; gate-log analysis complete)
<!-- ORCH-DIGEST:END -->

# Test quality review — W2-TREV-01

## 0. Method

1. Read STANDING-ORDERS.md, review-tests.md template, COMMS.md (84 lines, full history), both W2 design records, both W2 implementation reports.
2. Read the full wave diff `git diff 454a400..HEAD -- tests/` [RAN: 13 files, +2086/-9] and every new/changed test file in full.
3. Read the implementation under test for each test seam: `src/paa/ledger/profiles.py`, `src/paa/agents/policy.py` (`_check_read_only`, `_READ_ONLY_MUTATION_PATTERNS`, `_needs_gate` sensitive branch), `src/paa/agents/orchestrator.py` (admission refusal :490-529), `src/paa/pipelines/base.py` (`compute_grants`, `PROFILE_CAPABILITY_CEILING`), `src/paa/pipelines/builtin.py` (four emitters + `_profile_evidence_keys`), `src/paa/mcp/server.py` (`_journal_auth_refusal` :701-741, `_policy_ceiling` :831-851), `src/paa/config.py` (`_profile_implies_its_mode` :463-495), `src/paa/sandbox/base.py` (`RESERVED_CHILD_ENV` :675-701), `src/paa/evals/harnesses.py` (4 additive fields + parser + claude-code row), `evals/harnesses/claude_code.py` (launcher), `tests/evals/_claude_stub.py`, `tests/evals/conftest.py`, `tests/mcp_server/conftest.py`.
4. Mutation thinking over both tasks (10 plausible bugs, §3), judged against the actual assertions — survivors named.
5. Gate log `/tmp/gate_w2_1.log` read first per brief; scoped runs deferred until GATE_W2_DONE (still running at review start; ruff/mypy already clean in the log, pytest phase had reached ~32% with isolated F marks whose identities the log had not yet printed).

Fail-before posture: T-005's report contains a per-file fail-before table (W2-IMPL-01 §2, ModuleNotFoundError/exit-code headlines). T-006's report claims fail-before "quoted in §7" but **§7 is empty** ("appended as work proceeds") — the only T-006 fail-before evidence is the pinning statement in the test file docstring. I did not independently reproduce fail-before in a temp clone (read-only posture + gate contention); this is the largest unverified claim, see §7. The *reasoning* is strong for 49/51 tests: on the pre-implementation tree the T-006 test files cannot even import (`EVIDENCE_TIERS`, `parse_version_range`, `version_in_range`, `CLAUDE_CODE` absent from `paa.evals.harnesses` — [VERIFIED 454a40..HEAD adds them]) and T-005's `paa.ledger.profiles` did not exist.

## 1. Per test/suite assessment

Counts: ~51 test functions (≈126 parametrized cases). "Fails w/o fix" = reasoned from import surface + report fail-before tables (no independent reproduction).

### tests/ledger/test_profiles.py (new, 20 cases) — T-005 Tier A vocabulary
| Test | Asserts behavior? | Fails without fix? | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| test_four_profiles_resolve | Y — enum values byte-equal spec strings, in order | Y (no module at all) | Y | N | the golden-d discipline: 5th member = 5-file change, this row is one of them |
| test_unknown_profile_refused_not_normalized ×7 | Y — refuses `READ_ONLY`, `" read_only"`, `read-only`, `../read_only`, `""`, injection string | Y | Y | N | also pins refusal names the whole vocabulary + `repr(hostile)` — good teach-the-operator pin |
| test_the_four_bindings | Y — profile→mode row per spec | Y | Y | N | |
| test_total_and_injective | Y — 4 distinct modes | Y | Y | N | blocks the swap-two-rows mutation only partially (see §3 M1 — actually the explicit per-row binding test catches swaps; this catches collisions) |
| test_read_only_grants_exclude_every_write_permission | Y — grants == {SANDBOX_RUN, SECRET_READ} exactly | Y | Y | N | the strongest grant pin: equality, not subset |
| test_workspace_write_allows_workspace_writes_and_denies_external | Y | Y | Y | N | |
| test_ask_on_sensitive_sensitive_set_gates | Y — Q4 set verbatim | Y | Y | N | |
| test_sensitive_set_is_empty_elsewhere | Y | Y | Y | N | |
| test_ci_verify_only_refuses_agent_exec | Y — allow_agent_exec False + recorder_mode None | Y | Y | N | |
| test_every_profile_is_network_closed | Y — allow_network False ×4 | Y | Y | N | default restated; cheap anti-regression |
| test_recorder_modes_mirror_policy_modes | Y — mapped == {plan, accept_edits, ask} ⊆ recorder POLICY_MODES | Y | Y | N | import-by-test to keep ledger free of recorder dep — honest, documented |
| test_digest_is_deterministic_and_distinct | Y — recompute == PROFILE_DIGESTS, 4 distinct | Y | Y | N | **self-consistent by construction**: catches payload-vs-digest divergence but not payload-field drops (§3 M4) |
| test_digest_covers_the_effective_grants | Y — payload keys profile/mode/grants/v pinned | Y | Y | N | grants == sorted(...) — good; but payload shape pin is PARTIAL (missing allow_network/allow_agent_exec/sensitive_permissions keys) — R-W2T-002 |
| test_ci_verify_only_payload_names_the_absent_harness | Y | Y | Y | N | |

### tests/ledger/test_policy_events.py (new, 12) — T-005 golden payloads
| Test | Asserts behavior? | Fails without fix? | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| test_golden_rows_cover_all_emitters / test_every_golden_row_carries_v1 / test_source_names_the_decider / test_action_and_target_are_plan_scoped / test_golden_payloads_round_trip_canonical_json | Y — but these five assert the *literal dict in the test file*, not the emitter | Y (import) / reasoned | Y | N | self-referential rows: they pin the frozen contract shape and the canonical_json reorder-stability; they do NOT prove the emitters write it — that is TestEmitterPayloads' job. Acceptable golden pattern, but note R-W2T-001 (digest-row absence in golden) |
| test_profile_fields_absent_when_no_profile | Y — real orchestrator run, no-profile → 3 keys absent + v/source/action/target + **exact plan digest recomputed from steps** | Y | Y (ledger fixture, fake agents) | No — real ledger, real emitters, only the agents are fakes | the `_plan_digest` recomputation is the right anti-drift pin |
| test_profile_fields_present_when_configured | Y — profile/digest/version stamped on POLICY_CLEARED | Y | Y | No | |
| test_blocked_and_security_violation_share_shape | Y — one builder, both event types, identical v/source/action/target slices | Y | Y | No | also pins the error-spread ordering indirectly (payload keys survive) |
| test_attested_clearance_names_the_human_gate | Y — source=human_gate + profile keys on the attested row | Y | Y | No | real gate→clear→re-run flow |
| test_gate_question_carries_v1_and_source | Y — v/source on AWAITING_HUMAN_ATTESTATION + **no `decision` key** | Y | Y | No | the negative-space pin (fold must not learn decision on gate rows) is exactly right |
| test_pre_t005_payloads_replay_identically | Y — legacy blocked row vs profiled blocked row fold to identical projections (model_dump minus envelope) | reasoned (pinning; would pass pre-T-005 for the legacy half, red for the profiled half without additive keys being fold-ignored) | Y | N | replay-totality companion to the Hypothesis suite |
| test_the_agent_clearance_legacy_shape_replays | Y | reasoned (pinning) | Y | N | |

### tests/pipelines/test_profile_grants.py (new, 6) — T-005 facade ceiling
| Test | Asserts behavior? | Fails without fix? | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| test_ci_verify_only_ceiling_is_empty | Y | Y | Y | N | |
| test_other_profiles_constraint_is_none | Y — absent-key convention `.get() is None` | Y | Y | N | |
| test_unknown_profile_is_unconstrained | Y — string key bypasses enum | Y | Y | N | documents `compute_grants`' None convention against a hostile key |
| test_require_raises_32006_on_empty_ceiling | Y — real CapabilitySet.mint + require → wire -32006 | Y | Y | N | `compute_grants(_BUILTIN_ASK, ceiling)` — the `_BUILTIN_ASK` restatement defeats the empty∩empty tautology; good |
| test_other_profiles_keep_the_full_ask | Y | Y | Y | N | |
| test_read_only_mode_row_exists_and_denies_writes | Y — matrix row pinned directly | Y | Y | N | defence-in-depth backstop |

### tests/mcp_server/test_policy_profile_refusal.py (new, 3) — T-005 MCP doors
| Test | Asserts behavior? | Fails without fix? | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| test_mcp_ci_verify_only_refuses_with_32002 | Y — real server, tools/call → -32002 + TOOL_CALL_DENIED journalled on its lineage | Y | Y | No (real server+ledger, echo model) | **conflated inputs**: sets `permission_mode=LOCKDOWN` AND profile — a `_policy_ceiling` mutation keyed on the mode still passes (§3 M3); no test drives profile≠None with mode≠LOCKDOWN |
| test_auth_refusal_gains_source_and_profile_keys | Y — emitter 5: v/source always + 3 profile keys iff configured | Y | Y | No | |
| test_auth_refusal_without_profile_stays_v1_shape | Y — 3 keys absent, source still lands | reasoned (pinning) | Y | No | |

### tests/cli/test_profile_cli.py (new, 16) — T-005 Tier C
| Test | Asserts behavior? | Fails without fix? | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| TestProfileList ×2 | Y — 4 names in spec order + exactly four 12-hex digest prefixes | Y | Y | N | digest-count regex `[0-9a-f]{12}` could over-match prose hex; 4-row pin holds today |
| TestProfileShow ×9 (incl. 5 hostile) | Y — enforcement facts, "no harness"/"agent execution refused" honesty, unset "none (mode-only)", exit 1 + exact two-line refusal | Y | Y (show-unknown/hostile need no env) | N | `test_profile_show_prints_none_when_unset` correctly resets settings cache around the invoke |
| TestProfileSet ×2 | Y — env line printed, exit 1 on unknown | Y | Y | N | **no pin that no file is written** (print-don't-write contract asserted only by absence of an assertion — see §6 P2-4) |
| test_doctor_row_shows_profile (slow) | Y — doctor renders "policy profile … read_only" | Y | Y | N | env providers pinned (echo/none/dryrun) — offline |
| TestTheRecordDoorRefusal ×2 | Y — `record run --profile ci_verify_only` exit 1 + refusal names `paa verify`; unknown profile refused | Y | Y | N | the mediated door tail is honestly pinned |

### tests/agents/test_policy.py additions (7) — T-005 teeth
| Test | Asserts behavior? | Fails without fix? | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| test_read_only_blocks_declared_writes | Y — matrix-row refusal via real PolicyRiskAgent | Y | Y | N | exact reason prefix "READ_ONLY" |
| test_read_only_blocks_undeclared_rm | Y — undeclared `rm -rf` refused by the statement scan | Y | Y | N | **exact** reason equality pins the pattern label |
| test_read_only_blocks_git_mutation_allows_git_read | Y — commit/branch mutate blocked; status/branch --list/log allowed | Y | Y | N | the branch negative-lookbehind's list-forms pinned |
| test_read_only_blocks_redirection_but_not_fd_dup | Y — 4 real-redirect vectors blocked, `2>&1`/`>&2`/`->`/`sort <` allowed | Y | Y | N | best vector set in the wave; matches the regex's documented contract |
| test_read_only_never_gates_clean_plans | Y — approved, no gate | Y | Y | N | guards the refusal-first policy from over-blocking + the READ_ONLY no-gate branch |
| test_ask_on_sensitive_gates_declared_sensitive_capability | Y — NET_EGRESS-declared step gates at risk 0.1 | Y | Y | N | reason names capability + "sensitive" |
| test_ask_on_sensitive_leaves_benign_plans_ungated | Y | Y | Y | N | |

### tests/agents/test_orchestrator.py additions (2) — T-005 admission door
| Test | Asserts behavior? | Fails without fix? | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| test_ci_verify_only_admission_emits_policy_blocked_before_planning | Y — refusal precedes planning (only submission pair + POLICY_BLOCKED; no PLAN_COMPILED/CONTEXT_*), exact reason, v/source/action/task-target + 3 profile keys, terminal-event membership | Y | Y | No (real orchestrator+ledger, fakes only for agents) | mode is AUTO here — deliberately unconfounded with the mode-vs-profile ambiguity (contrast the MCP test) |
| test_a_profiled_task_other_than_ci_verify_only_runs_normally | Y — READ_ONLY profile → COMMITTED | Y | Y | No | kills the "refuse all profiles" mutation |

### tests/test_config_settings.py additions (18) — T-005 settings door
| Test | Asserts behavior? | Fails without fix? | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| test_profile_default_is_none | Y — default None + mode default unchanged | Y | Y | N | |
| test_profile_env_round_trips | Y — env → enum | Y | Y | N | reset_settings_cache discipline correct in try/finally |
| test_profile_with_matching_mode_parses | Y | Y | Y | N | |
| test_policy_profile_conflicting_mode_refused ×5 | Y — load-time ValidationError + the D1.4 message fragments | Y | Y | N | covers the incomparable-pairs matrix incl. the subtle ask_on_sensitive+READ_ONLY |
| test_unknown_profile_value_refused_at_settings ×5 | Y — fail-closed at load (the investigator's UNKNOWN closed) | Y | Y | N | |
| test_profile_only_binds_its_mode ×4 | Y — profile-only assigns its mode | Y | Y | N | |
| test_an_explicit_untouched_default_is_not_an_operator_choice | Y — programmatic profile binds mode | Y | Y | N | pins the `model_fields_set` decidable rule |

### tests/evals/test_claude_code_adapter.py (new, 41 cases) — T-006
| Test | Asserts behavior? | Fails without fix? | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| test_the_real_adapter_registers_with_declared_facts | Y — id/mediation/tier/allowlist names-only/no reserved/bypasses declared/version claim | Y (import) | Y | N | allowlist asserted as exact tuple, not membership |
| test_the_real_adapter_names_a_launcher_that_exists | Y | Y | Y | N | stand-in binary file is the right seam isolation |
| test_the_command_factory_refuses_a_missing_binary_as_a_named_refusal | Y — EvalError names "no harness binary" + PAA_EVAL_HARNESS_BIN, PATH emptied | Y | Y | N | |
| test_the_real_adapter_child_env_never_carries_the_solution_path | Y — no PAA_EVAL_TASK_DIR/ID | Y | Y | N | the integrity invariant at the adapter seam |
| TestTheVersionRange (14) | Y — grammar + hostile set (10) + empty-is-no-claim + unsatisfiable-allowed | Y | Y | N | hostile set is strong; **positive-boundary coverage gap for `<=`/`>`/`==`** (§3 M5) |
| TestTheEnvJail (9) | Y — hostile env copied allowlist-only (exact key set), reserved names refused incl. case, non-names refused, credential never in stdout/stderr/report/config, config carries only {command,args} | Y | Y | No (real adapter; the "hostile env" is monkeypatched, which is the unit under test) | strongest security file in the wave |
| TestTheTier (4) | Y — vocabulary, derivation, contradiction refusal, T3 refused | Y | Y | N | |
| TestTheLauncher (10) | Y — real subprocess of the launcher data-script: no-binary exit 2, no-run-dir exit 1, version outside range exit 2 + banner echo, unparseable exit 2, bounded probe (slow), MCP config from run markers (exact argv), writes-nothing (byte snapshot), failing stub → honest error_exit row exit 3, cooperating stub → HELD mediated pair, SIGTERM-ignoring child killed within grace | Y | mostly (2 slow; subprocess stack) | No — the stub stands in for the *vendor*, every PAA seam is real | stub's drift-survival rule (scan for mcpServers, ignore vendor flags) is the right fidelity trade — see §4 for flakiness |
| tests/evals/test_harnesses.py (2 changed) | Y — refusal probe moved to "codex" (spec's candidate #2, rot-proof), script-exists pin now covers claude-code via stand-in bin | reasoned | Y | N | the codex probe is a genuinely good rot-proof: it fails the day a codex row lands, forcing a conscious update |

### tests/evals/test_claude_code_integration.py (new, 1) — T-006 opt-in
| Test | Asserts behavior? | Fails without fix? | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| test_a_real_claude_code_run_completes_a_mediated_pair | Y — real vendor, bundle_verifies HELD, harness/mediation labels, **HELD⇒refusal is None honesty invariant** | not-possible offline | env-gated skipif + requires_claude marker | No | correct skip hygiene (named reason, who provides inputs); timeout 240s generous |

### tests/mcp_server/conftest.py (modified)
Additive `policy_profile` kwarg threaded to `MCPServer` — matches the production wiring argument list [VERIFIED server.py:474,492]. No existing test affected (default None). Clean.

## 2. Coverage of changed lines/branches, error paths, boundaries

- `profiles.py`: all four spec rows, resolve() refusal path (only path), profile_payload fields (partial — see R-W2T-002), digest determinism/distinctness, version constant. **Not covered**: exact payload dict per profile (golden); refusal for non-str input (e.g. `resolve(None)` → TypeError not PaaError — minor).
- `policy.py _check_read_only`: READ_ONLY mode gate, declared-write refusal, undeclared rm/git/redirect vectors, statement-view scan implicitly (same-line operator covered by `x>file` and `[">>", "log"]`). **Not covered**: 6 of 10 pattern rows have no vector (tee, sed -i, mkdir/mv/cp family, npm/yarn/pip install, apt, package-install row) despite the code comment claiming "Every pattern carries a test vector" — R-W2T-004.
- `_needs_gate` sensitive branch: declared-sensitive gating + benign pass-through. Not covered: sensitive-gate precedence vs `always_gate`/operator `gate` rules; undeclared sensitive shapes (documented scope).
- `orchestrator.py :499-529`: full refusal branch incl. payload + discriminator + re-projection; normal-profile control. Not covered: double `run()` after refusal (re-emission idempotency — POLICY_BLOCKED is terminal so the sweep should settle once, but only the constant membership is asserted, not the sweep behavior).
- `pipelines/base.py compute_grants` profile leg + ceiling: covered incl. None convention and hostile key. `builtin.py` mint wiring: covered transitively via orchestrator runs (READ_ONLY → COMMITTED, CI_VERIFY_ONLY → blocked at admission before mint).
- `mcp/server.py`: ceiling refusal (-32002 + journal), auth-refusal stamp with/without profile. Not covered: profile-set-but-not-CI tools/call (any-profile refusal mutation survives — §3 M3); -32006 vs -32002 choice for the profile arm (asserted -32002; the CapabilityNotGrantedError alternative branch unexercised for profiles).
- `config.py _profile_implies_its_mode`: all three cases (bind/match/refuse) + hostile labels + programmatic path. Well covered.
- `evals/harnesses.py` registration validation: mediation (pre-existing), tier vocab/derivation/contradiction, version-range hostile parse ×10 + empty, env-name grammar ×3, reserved names ×4 incl. case, duplicate allowlist names (**untested** — the duplicate branch harnesses.py:264-269 has no test), registry duplicate-id (pre-existing). Launcher: 6 refusal/refusal-adjacent paths + config assembly + writes-nothing + cancel + exit mapping (positive exit only).
- Stub fidelity: cooperate (bare + dance), exit-3, slow-version, ignore-term. **Not modeled**: huge stdout (the launcher never captures vendor output, so the runner's capture path is the boundary — untested with a high-volume emitter), SIGINT forward, vendor writing to the workspace, non-UTF-8 version banner (decode errors="replace" path untested).
- **Hypothesis replay totality (the brief's question)**: `tests/ledger/test_replay.py::TestProperties::test_replay_never_raises_on_any_ordering` still passes — but its payload factory emits `{}` for every generated event (test_replay.py:22-29; POLICY_CLEARED row in HAPPY_PATH:37 carries only `decision`), so the totality property was **not extended** over the new additive payload fields. Totality-with-new-fields is pinned only by the pairwise legacy-vs-profiled comparison in `test_pre_t005_payloads_replay_identically`. Complementary, not redundant — see P2-7.

## 3. Mutation thinking

Ten plausible bugs; whether the suite catches each:

| # | Plausible bug | Caught? | By which test |
|---|---|---|---|
| M1 | Swapped profile→mode bindings (e.g. READ_ONLY spec carries SAFE) | **YES** | test_the_four_bindings (per-row), test_profile_only_binds_its_mode ×4 (settings), test_read_only_grants_exclude_every_write (grant equality) |
| M2 | Admission refusal fires after planning, or refuses all profiles / none | **YES** | TestProfileAdmission (event-order + exact non-submission list + READ_ONLY-runs-normally) |
| M3 | MCP `_policy_ceiling` keyed on the *mode* (LOCKDOWN) instead of the profile, or refuses every profile | **PARTIALLY — SURVIVOR** | The new test sets LOCKDOWN **and** ci_verify_only, so a mode-keyed mutation passes it; pre-existing LOCKDOWN tests (test_tools.py:406, test_protocol.py:414) catch the "LOCKDOWN→frozenset" variant but NOT "any profile → frozenset" (no MCP test calls tools with profile=read_only/workspace_write). Missing: profile-without-LOCKDOWN success test (§6 P1-1) |
| M4 | Digest canonicalization drift: a field dropped from `profile_payload` (digests stay self-consistent — PROFILE_DIGESTS recomputed from the same dict), or `canonical_json` byte-format change (all digests drift together) | **NO — SURVIVOR** | test_digest_is_deterministic_and_distinct is tautologically safe; test_digest_covers_the_effective_grants pins only 4 of 8 payload keys; nothing pins exact digest hex or the full payload dict. A stored `profile_digest` from build N mismatches build N+1 for the same rules — the "digest is the rules' identity" property breaks silently (§6 P1-2) |
| M5 | version_range comparator off-by-one: `<=`→`<`, `>`→`>=`, or `==` mis-arm | **NO — SURVIVOR** | Param set covers `>=` and `<` both sides (2.0.0 out, 0.1.9 out, 1.2.3 in) but never a satisfying `<=`/`>`/`==` bound: "<=1.0.0,>2.0.0" is unsatisfiable so both arms are exercised only negatively (§6 P1-3) |
| M6 | Env-allowlist bypass via alias: allowlist entry "Path"/"path "/non-name forms, or child_env copying a reserved key | **YES** | reserved-case test ("Path"), reserved-param ×3, non-name param ×3, hostile-env exact-key-set test, plus `_claude_child_env`'s own intersection re-check |
| M7 | READ_ONLY pattern regression (a pattern row broken/drifting — e.g. sed regex or the tee row) | **NO — SURVIVOR** | Vectors exist only for rm/git/redirect rows; tee, sed -i, mkdir/mv/cp/chmod family, package-install and apt rows have zero vectors, so breaking them ships green (and contradicts the code comment "Every pattern carries a test vector") (§6 P1-4) |
| M8 | Workflow/launcher secret leak: credential value reaches stdout/stderr/MCP config/argv report | **YES** | test_the_credential_value_never_appears_in_the_mcp_config_or_launcher_output (stdout, stderr, report JSON, config JSON, config key-set) — argv *and* config surfaces both swept; env-copy surface covered by TestTheEnvJail |
| M9 | Inverted refusal precedence in `_policy_ceiling` (mode arm before profile arm) or refusal using -32006 instead of -32002 | **YES (first) / NO (second)** | The -32002 assertion catches the precedence inversion for the ci_verify_only+LOCKDOWN conflation; the wire-code swap to -32006 would be caught by `error_code(response) == PERMISSION_DENIED` — but only through the same conflated inputs as M3 |
| M10 | Stub-fidelity gap treated as contract: launcher starts forwarding signals only after spawn; a SIGTERM landing in the spawn window is delivered late | **NO — known/raced edge** | No test sends SIGTERM between launcher start and vendor spawn (the cancel test waits for the stub's readiness file first). The launcher installs handlers before spawn (claude_code.py:228-231) so the window is theoretical — but a test would pin it (§6 P3-5) |

Mutation survivors: 4/10 (M3, M4, M5, M7) — none blocker-grade, all pin-able with the §6 sketches.

## 4. Flakiness evidence and test-suite health

- Subprocess usage is disciplined: every spawn is bounded (`subprocess.run(timeout=…)` for the probe; `proc.wait(timeout=…)`; Popen + readiness-file handshake with a 15 s deadline and a finally-kill). No sleeps-as-sync except the stub's deliberate 60 s hang (which the bound kills).
- `test_the_launcher_bounds_the_version_probe` — wall-clock assertion `elapsed < 30.0` against a 15 s probe bound: ~15 s of headroom for launcher startup (python -u + paa imports). Low risk, but it is the one test whose red state could be machine-speed, not behavior. If it ever flakes, widen the *assertion* margin, never the probe bound.
- `test_the_launcher_cancels_a_child_that_ignores_sigterm_within_the_grace` — signal-forwarding race is well-contained: handlers are installed before spawn, the readiness file proves the vendor child is live before SIGTERM, and the launcher SIGKILLs within the 5 s grace so `proc.wait(15)` is comfortable. The `ProcessLookupError` probe on the stub pid is correct (stub reaped by init after the launcher dies). Low risk.
- `test_a_cooperating_stub_completes_a_mediated_pair` — heaviest offline test: launcher → stub → proxy grandchild → SQLite ledger → attest bundle (cryptography). All deterministic data, 120 s budget, recorded-fake precedent proven elsewhere. One theoretical break: the stub's `_recv` json-parses *every* proxy stdout line (no skip-non-JSON tolerance, unlike `_stub_report`) — if the CLI ever prints a banner in proxy mode, this row fails. Not a sleep/race; a coupling risk. Low-medium.
- Registry/env hygiene: hostile adapters all raise in `__post_init__` *before* `register_adapter` writes [VERIFIED harnesses.py — construction precedes registration in every refusal test], so the module-global `_REGISTRY` stays unpolluted; `monkeypatch` covers every env mutation; settings-cache resets are in try/finally. Good.
- No per-test network, no fixed ports, no shared state beyond `src/` `__pycache__` from the PYTHONPATH seam (pre-existing pattern).

## 5. Findings (R-W2T-nnn)

| ID | Sev | Location | Evidence | Recommended fix |
|---|---|---|---|---|
| R-W2T-001 | MAJOR | tests/evals/test_claude_code_adapter.py:11-16 (pinning statement) + reports/w2-impl/W2-IMPL-02-T-006.md §7 | The docstring claims "The failure run is quoted in the T-006 implementation report"; report §7 is literally "(appended as work proceeds)" — no failure output exists anywhere in the report. The wave's fail-before discipline (which T-005's report actually documents, §2 table) is asserted, not evidenced, for T-006 | Either append the quoted fail-before run to the T-006 report §7 or independently re-prove it (temp clone of 454a400 + collect) and quote that in the report; one of the two must exist before this wave's evidence claim is load-bearing |
| R-W2T-002 | MAJOR | tests/ledger/test_profiles.py:182-194 | The profile-digest payload shape pin is partial: `profile`, `permission_mode`, `grants`, `v` asserted; `allow_network`, `allow_agent_exec`, `sensitive_permissions`, `recorder_mode` (except CI's None) unpinned. Field-drop from `profile_payload` mutates every digest self-consistently and ships green (§3 M4) — this is the exact drift the digest exists to prevent | Add one golden test: `profile_payload(p) == {exact dict}` per profile (4 rows), written once; any payload change then forces a deliberate test edit (the file's own 5-file-change discipline, applied to itself) |
| R-W2T-003 | MINOR | tests/mcp_server/test_policy_profile_refusal.py:26-49 + tests/agents/test_orchestrator.py contrast | MCP refusal test conflates inputs (LOCKDOWN + ci_verify_only) while the orchestrator test deliberately does not (AUTO + profile); the profile-keyed-vs-mode-keyed ambiguity is unpinned on the MCP surface (§3 M3/M9) | Add: `mcp(permission_mode=PermissionMode.ASK, policy_profile=PolicyProfile.CI_VERIFY_ONLY)` → still -32002; `mcp(permission_mode=PermissionMode.LOCKDOWN)` (no profile) → a read-capability tool call still succeeds (pre-existing tests cover LOCKDOWN reads, but one profile-vs-mode row on the *new* door makes the precedence self-documenting) |
| R-W2T-004 | MINOR | src/paa/agents/policy.py:340-348 vs tests/agents/test_policy.py:TestReadOnlyProfileTeeth | Code comment: "Every pattern carries a test vector in tests/agents/test_policy.py::TestReadOnlyProfileTeeth" — false for 6 of 10 rows (tee, sed -i, filesystem-mutation family, package installation ×2 rows, apt). Breaking any of those rows ships green (§3 M7) | Either add the missing vectors (one parametrized test, ~10 lines) or fix the comment to name the covered subset; the comment is the contract, tests must honor it |
| R-W2T-005 | MINOR | tests/ledger/test_policy_events.py:43 | Cross-module import `from tests.agents.test_orchestrator import _FakeAgent, _orchestrator` couples the ledger golden suite to the orchestrator test's private helpers; a refactor of that harness silently breaks ledger collection (the T-005 fail-before for mcp conftest showed how collection-blocking propagates) | Acceptable short-term; longer-term move `_FakeAgent`/`_orchestrator` into tests/agents/conftest.py or a tests/_harness.py shared module (needs a tiny follow-up ticket — outside my write-set) |
| R-W2T-006 | NIT | tests/evals/test_claude_code_adapter.py:397-401 | `elapsed < 30.0` wall-clock assertion (see §4) — the only speed-coupled assertion in the wave | Widen to `elapsed < VERSION_PROBE_TIMEOUT_S + 20` via importing the constant, or drop the wall-clock leg and keep the refusal-text "timed out" pin (which already proves the bound fired) |
| R-W2T-007 | NIT | tests/cli/test_profile_cli.py:103-107 | "Print-don't-write" is asserted only by the absence of a write assertion; nothing pins that `profile set` leaves no `.env`/state file behind | Add `tmp_path`/`paa_home` + snapshot-or-exists assertion on the env-file path the mode verb documents (one line) |

### 5b. Gate-log findings (outside test scope, BLOCKING the wave gate — for ORCH)

The gate (`/tmp/gate_w2_1.log`, GATE_W2_DONE present) finished RED: `PYTEST_EXIT=1` with 6 failures and `STATUS_EXIT=1`. None of the failures are in the wave's test files — all are implementation-side regressions the W2 edits induced:

| ID | Sev | Location | Evidence | Recommended fix |
|---|---|---|---|---|
| R-W2T-008 | **BLOCKER** | src/paa/agents/base.py:471 (the T-005 bottom-import `from paa.ledger.profiles import PolicyProfile`) | Fresh-interpreter `import paa.agents.reasoning` raises ImportError (circular): reasoning → agents/base → ledger/__init__ (eager) → replay → paa.memory.domains → paa.memory/__init__ → creator → paa.agents.reasoning (partially initialized). [RAN `.venv/bin/python -c "import paa.agents.reasoning"` → traceback, verified]. Gate probe: test_import_conventions.py:875 "modules that do not import in a fresh interpreter: paa.agents.reasoning". W2-IMPL-01's CORRECTION verified config/ledger/profiles-first orders only — the *reasoning-first* order was never tried | Same class of fix as config.py's: import `paa.ledger.profiles` inside the annotation consumer (TYPE_CHECKING + `model_rebuild`, or a property-level lazy import), or make `paa/ledger/__init__.py` lazy. Also audit the sibling entry points (`import paa.memory.creator`) |
| R-W2T-009 | MAJOR | docs citations + tests/conventions/test_docs_references.py (3 failures) + tests/docssite/test_crosslinks.py (1 failure) | Gate log enumerates: agent-17-cli-api-acp.md:115 cites observe.py:216-217 but observe.py is now 205 lines (the T-006 RESERVED_CHILD_ENV promotion shrank it); agent-02-task-lifecycle.md citations now land on blank lines in builtin.py/base.py/pipelines/base.py/orchestrator.py/test_orchestrator.py:973-983 (the T-005 insertions shifted anchors); component-interactions.md load-bearing anchors drifted (orchestrator.py:309 `async def submit(`, :462 `async def run(`, policy.py:242 `async def handle(` — the exact PINNED_ANCHORS set) | The known mechanic (W0R-INV-cli FINDING): docs-citation remap + `scripts/status.py --write`; the W2 implementers regenerated neither. This needs the docs-owning wave agent, not a reviewer edit |
| R-W2T-010 | MAJOR | README.md status block + scripts/status.py | Gate: `STATUS_EXIT=1`, "README.md block differs from the generated block" — README says 124,764 src lines / 6,901 tests; regeneration says 125,096 / 6,943 (the wave's +332 src lines / +42 tests). W1R-104 precedent: the README owner must run `python scripts/status.py --write` | One regeneration + commit by the wave's status-block owner |

## 6. Missing edge cases and tests (prioritized)

Ready-to-write sketches; file + fixture reuse + exact assertion + expected failure mode given.

**P1 (must add)**

1. **MCP profile-vs-mode disambiguation row** — `tests/mcp_server/test_policy_profile_refusal.py`, reuse `mcp` fixture:
   ```python
   async def test_mcp_ask_mode_with_ci_verify_only_profile_still_refuses(self, mcp) -> None:
       h = mcp(permission_mode=PermissionMode.ASK, policy_profile=PolicyProfile.CI_VERIFY_ONLY)
       await h.initialize(); sid = await h.service.create_session(scope="mcp")
       response = await h.call("tools/call", {"name": "memory_remember", "arguments": {"statement": "x", "session_id": str(sid)}})
       assert error_code(response) == PERMISSION_DENIED
   ```
   Expected failure mode without the fix: passes only if `_policy_ceiling` keys on profile; today passes *vacuously* with a mode-keyed mutation. (Pairs with a `LOCKDOWN`-without-profile read success row already covered by test_tools.py:406 — cite it in the docstring.)
2. **Profile-digest payload golden** — `tests/ledger/test_profiles.py`, class `TestTheProfileDigest`:
   ```python
   EXPECTED_PAYLOADS = {  # frozen; one row per profile, full dict
       PolicyProfile.READ_ONLY: {"v": 1, "profile": "read_only", "permission_mode": "READ_ONLY",
           "grants": ["PERM_SANDBOX_RUN", "PERM_SECRET_READ"], "recorder_mode": "plan",
           "allow_network": False, "allow_agent_exec": True, "sensitive_permissions": None},
       # ... 3 more rows, byte-complete ...
   }
   def test_payload_golden_is_complete(self) -> None:
       for profile, expected in EXPECTED_PAYLOADS.items():
           assert profile_payload(profile) == expected, profile
   ```
   Failure mode: any field added/dropped/reordered-in-effect (digest-visible) forces a deliberate golden edit. Close R-W2T-002 and M4.
3. **Comparator positive boundaries** — `tests/evals/test_claude_code_adapter.py::TestTheVersionRange`:
   ```python
   @pytest.mark.parametrize(("ver", "rng", "want"), [
       ("1.0.0", "<=1.0.0", True), ("1.0.1", "<=1.0.0", False),   # <= both sides
       ("2.0.0", ">1.0.0", True), ("1.0.0", ">1.0.0", False),     # > both sides
       ("1.2.3", "==1.2.3", True), ("1.2.4", "==1.2.3", False),   # == both sides
       ("1.0.0", ">=1.0.0", True),                                # >= boundary
   ])
   def test_comparator_boundaries_are_exact(self, ver, rng, want) -> None:
       assert version_in_range(ver, rng) is want
   ```
   Failure mode: any `<`↔`<=`, `>`↔`>=` swap or `==` mis-arm flips exactly one row. Close M5.
4. **READ_ONLY pattern-table vectors for the uncovered rows** — `tests/agents/test_policy.py::TestReadOnlyProfileTeeth`, one parametrized test reusing `_profile_ctx(PermissionMode.READ_ONLY, PolicyProfile.READ_ONLY)`:
   ```python
   @pytest.mark.parametrize(("command", "label"), [
       (["tee", "out.txt"], "file write via tee"),
       (["sed", "-i", "s/a/b/", "f.txt"], "in-place edit"),
       (["mkdir", "d"], "filesystem mutation"),
       (["mv", "a", "b"], "filesystem mutation"),
       (["npm", "install", "x"], "package installation"),
       (["apt-get", "install", "-y", "x"], "system package mutation"),
       (["find", ".", "-delete"], None),  # documents the known hole: currently APPROVED
   ])
   ```
   For the six covered rows: assert `STATUS_BLOCKED` + exact label (failure mode: pattern-row regression). For `find . -delete`: assert the *current* verdict and mark it in a comment as the accepted hole OR (better) add the pattern `(r"\bfind\b.*\s-delete\b", "file removal via find")` + vector in the same commit — refusal-first says add it. Close M7 and R-W2T-004.

**P2 (should add)**

1. **Admission idempotency on re-run** — `tests/agents/test_orchestrator.py::TestProfileAdmission`: run() twice on the same cid; assert exactly one POLICY_BLOCKED with discriminator `profile-admission` and `attempt=0` redelivery safety. Failure mode: a non-terminal refusal duplicates rows.
2. **profile set writes nothing** — extend `tests/cli/test_profile_cli.py::TestProfileSet` with `paa_home` + `assert not (paa_home / ".env").exists()` and cwd `.env` snapshot. Close R-W2T-007.
3. **Undeclared sensitive shape under ask_on_sensitive** — `tests/agents/test_policy.py`: a `curl https://…` step with NO `required_permissions`, risk 0.1. Document-and-pin the current verdict (APPROVED, ungated) with a comment citing the declared-only scope (Q4/D1.6), or gate it — either way the behavior stops being implicit.
4. **version banner from stderr / non-UTF-8 banner** — `tests/evals/test_claude_code_adapter.py`: stub mode printing garbage bytes on stdout (e.g. `b"\xff\xfe1.2.3"`), assert the launcher's refusal still fires (decode errors="replace" path) and never tracebacks.
5. **Duplicate allowlist-name refusal** — the `harnesses.py:264-269` duplicate-name branch has no test: `register_adapter(_scratch_adapter(env_allowlist=("A", "A")))` → EvalError "twice".
6. **Emitter profile keys on the MCP TOOLS path journalled denial** — assert the TOOL_CALL_DENIED journal under ci_verify_only also carries the three profile keys (today only the auth-refusal journal is pinned for stamps; the ceiling-refusal journal payload is asserted only by count).
7. **Extend the Hypothesis totality strategy over the new payload fields** — `tests/ledger/test_replay.py::TestProperties`: make the POLICY_* events in the generated sequences carry the T-005 additive keys (`v/source/action/target/profile/profile_digest/profile_version` on some draws), e.g. extend `make` with a `t005: bool` draw:
   ```python
   @given(st.lists(st.tuples(st.sampled_from([...]), st.booleans()), min_size=1, max_size=25))
   def test_replay_never_raises_on_any_ordering(seq):
       events = [make(cid, et, i + 1, **(T005_KEYS if with_t005 and et in POLICY_TYPES else {})) for i, (et, with_t005) in enumerate(seq)]
       state = replay(events)  # must stay total
   ```
   Failure mode: any fold that starts *reading* a T-005 key (e.g. a `decision`-shaped key on gate rows — exactly what test_gate_question_carries_v1_and_source warns about) crashes or phases wrongly on generated histories.

**P3 (nice to have)**

1. `resolve(None)` / non-string labels → assert PaaError (not TypeError) or document TypeError as honest.
2. Range tokens `","`, `"  "`, `">=1.0.0,,"` in the hostile param set (whitespace-only range currently hits the empty-refusal — worth one row each).
3. Launcher exit-code mapping for a signal-killed child (`_exit_code` 128+N) — stub mode that dies by SIGSEGV equivalent; assert exit code mapping (128+15).
4. Huge vendor stdout (stub emitting ~10 MB) through `run_pair` — pins the runner's capture behavior and no deadlock (the launcher inherits pipes; the sandbox reads them).
5. SIGTERM-in-spawn-window probe (M10): kill the launcher between process start and stub readiness; assert no orphaned stub survives (bounded wait + pid probe).

## 7. What I could not verify

- **Fail-before for T-006** was not independently reproduced (R-W2T-001): no temp-clone/collect run against 454a400 was performed — my posture is read-only and the shared gate was mid-run; the reasoning (missing imports on the old tree) is strong but the *quotation* claimed by the test docstring does not exist in the implementation report.
- **Fail-before for T-005** taken from W2-IMPL-01 §2 (per-file table with headlines); plausible and consistent with the import surface, not re-run by me.
- The opt-in integration test (vendor) and the eval-integration workflow: unexecutable here by design; only the skip hygiene and marker registration were verified [VERIFIED pyproject.toml:140, test file pytestmark].
- I did not verify whether R-W2T-008's import cycle also breaks `import paa.memory.creator` as an entry point (the trace suggests it does; not run — implementation-side, needs the owning agent's fix first).

## 8. Commands run and results (verbatim)

All runs after GATE_W2_DONE appeared in /tmp/gate_w2_1.log; never the full suite.

```
[RAN] tail/grep /tmp/gate_w2_1.log
     -> ruff: "All checks passed! RUFF_EXIT=0"; mypy: "Success: no issues found in 257 source files MYPY_EXIT=0"
     -> pytest phase: 6 FAILED (all tests/conventions + tests/docssite; zero failures in
        tests/{ledger,evals,pipelines,mcp_server,cli,agents} or tests/test_config_settings.py)
     -> PYTEST_EXIT=1; "status: README.md block differs from the generated block" STATUS_EXIT=1
     -> GATE_W2_DONE present

[RAN] .venv/bin/python -m pytest tests/ledger tests/evals -q -p no:cacheprovider
     -> exit=0; 329 outcomes: 328 dots + 1 skip (the requires_claude integration test), 0 F

[RAN] .venv/bin/python -m pytest tests/ledger/test_policy_events.py tests/ledger/test_profiles.py \
      tests/pipelines/test_profile_grants.py tests/mcp_server/test_policy_profile_refusal.py \
      tests/cli/test_profile_cli.py tests/evals/test_claude_code_adapter.py \
      tests/evals/test_claude_code_integration.py -q -p no:cacheprovider   (twice)
     -> run1 exit=0, run2 exit=0, outputs byte-IDENTICAL (diff empty); 99 outcomes: 98 passed + 1 skip

[RAN] .venv/bin/python -m pytest tests/agents/test_policy.py tests/agents/test_orchestrator.py \
      tests/test_config_settings.py tests/mcp_server/test_policy_profile_refusal.py \
      tests/mcp_server/test_protocol.py tests/mcp_server/test_tools.py tests/cli/test_profile_cli.py \
      -q -p no:cacheprovider
     -> exit=0; 251 passed, 0 F (includes the pre-existing LOCKDOWN MCP rows that de-confound M3)

[RAN] .venv/bin/python -c "import paa.agents.reasoning"
     -> ImportError: cannot import name 'ModelLike' from partially initialized module
        'paa.agents.reasoning' (trace through agents/base.py:471 -> paa/ledger/__init__.py:16 ->
        replay.py:28 -> paa/memory/__init__.py:31 -> creator.py:68)  [evidence for R-W2T-008]
```
