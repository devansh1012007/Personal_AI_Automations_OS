<!-- ORCH-DIGEST:START -->
agent: W2-DEEP-02 | domain: T-006 design (P0.2 first-party harness support) | status: IN-PROGRESS -> DONE at append time
items: design record D1..D7 + implementer write-set declaration; every repo fact verified at source (path:line); every vendor fact isolated and tagged ASSUMED
proposed_decisions: 1 real adapter row (claude-code, Option A per W0R-INV-evals C7) + 4 additive HarnessAdapter fields + launcher-as-data-script + shared reserved-env set promoted to sandbox/base.py
top_risks: (1) ALL vendor-facing constants (binary name, CLI flags, MCP-config shape, credential env name) are ASSUMED — count 8, isolated in D1-VF; (2) two write-set deltas vs plan §E row T-006 need ORCH blessing: pyproject.toml (strict-markers forces the new requires_claude marker) + src/paa/sandbox/base.py (shared reserved-set promotion to avoid a fourth divergent env door); (3) the full mediated stub test runs real subprocess+proxy trees — slowest new test in the eval suite
open_questions: Q-W2-1 bless the sandbox/base.py promotion (fallback designed: evals-local set + equality pin against cli/observe's set); Q-W2-2 confirm the secret repo name PAA_TEST_ANTHROPIC_API_KEY (Q12 default applied); Q-W2-3 T-007 contract: reproduce argv must stay selection-only when measured pins land
confidence: high on repo facts (every one re-verified at HEAD 4d61c98); vendor facts carry explicit ASSUMED tags and a verification checklist for the implementer
last_comms_line_read: 2026-12-13T16:38:30Z (ORCH W1R WAVE-END)
<!-- ORCH-DIGEST:END -->

# DESIGN DECISION RECORD — W2-DEEP-02 — T-006 (P0.2 first-party harness support)

**Method note.** Written before any implementation code exists, per the brief. The implementer codes from this record alone. Repository facts are tagged `[VERIFIED path:line]` (verified by this agent at HEAD `4d61c98`, branch `evrt/w1r-reconcile-harden`, 2026-12-13). External Claude Code CLI facts are tagged **[ASSUMED]** and live in exactly one place (§ D1-VF); nothing vendor-specific is allowed to leak into the repo-facing design without passing through that table. The investigation baseline is `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0r-investigation/W0R-INV-evals.md` (cited W0R-INV §Cn below); every claim of that report I rely on was re-verified at source, not taken on trust.

**Verified environment.** [RAN `git branch --show-current` -> `evrt/w1r-reconcile-harden`]; [RAN `git log --oneline -1` -> `4d61c98` docs-only campaign row on top of the W1R code close]. [RAN scoped reads of every file cited below — no test suites were run, per brief §4 (PR #12 gate owns the tree)].

---

## 0. The acceptance sentences this design must satisfy (NEW_PRODUCT_SPEC.md:211-230, quoted)

> "Support one or two real harnesses selected by pilot users. Candidate order: 1. Claude Code CLI …" [VERIFIED NEW_PRODUCT_SPEC.md:213-216]

> "Each adapter must provide: exact command and supported version range; environment variable allowlist and secret handling; workspace argument semantics; MCP/proxy configuration strategy; lifecycle and cancellation behavior; known bypass paths; tests using a real installed harness in an opt-in integration job; an explicit capture tier." [VERIFIED NEW_PRODUCT_SPEC.md:220-228]

> "Do not claim 'works with every ACP/MCP agent' based on protocol support alone." [VERIFIED NEW_PRODUCT_SPEC.md:230]

Mapping (each checklist item -> design element):

| P0.2 checklist item | Design element |
|---|---|
| exact command + supported version range | D1-A fields `command` (existing factory) + `version_range` (new, parsed, hostile-refused); runtime gate in the launcher (D1-C3) |
| environment variable allowlist + secret handling | D1-A field `env_allowlist` (names only) + D1-B jail mechanic (build-from-scratch + reserved-set refusal, reusing observe precedent) + D1-VF credential isolation |
| workspace argument semantics | D1-C2 launcher argv contract: the child's cwd IS the workspace (sandbox jail), the prompt instructs the harness to work in place; no separate project-dir flag is passed — vendor flag alternatives listed ASSUMED in D1-VF |
| MCP/proxy configuration strategy | D1-C4: launcher generates the MCP config naming the run's `paa record proxy` child, from `PAA_RECORD_RUN_DIR` — the recorded_fake dance at one indirection [VERIFIED evals/harnesses/recorded_fake.py:102-150] |
| lifecycle and cancellation behavior | D1-C5 launcher signal-forwarding + bounded grace kill; sandbox owns tree-kill containment [VERIFIED subprocess_backend.py:293-340]; declared, not a dead hook |
| known bypass paths | D1-A field `known_bypasses` (declared tuple; honesty rule: direct-network paths are T1 facts, never hidden under a T2 label) |
| tests with a real installed harness, opt-in integration job | D7 integration test (`requires_claude` marker + named skip) + D1-E opt-in CI job (exact YAML) |
| explicit capture tier | D1-A field `evidence_tier` (vocabulary T1/T2 reused from the tree — NOT minted: [VERIFIED src/paa/observe/bundle.py:56 `EVIDENCE_TIER = "T1"`]; [VERIFIED docs/interfaces/observe-bundle.md:111 "Mediated (`T2`) and contained (`T3`) belong to later adapters"]; [VERIFIED docs/interfaces/mcp-server.md:35 `evidence_tier = "T2"` for mediated calls]) |

Mission direction is fixed by A-005/Q8: `claude-code` is the chosen row [RAN COMMS read -> line `[2026-12-13T14:12:36Z] ORCH -> ALL | DECISION | W0R … defaults adopted: Q8=claude-code adapter row, … Q12=workflow_dispatch+secret`], and the plan row T-006 says the same [VERIFIED docs/plans/2026-12-13-evidence-runtime-implementation.md:74]. Option B (generic descriptor-driven adapter) is rejected for the reason W0R-INV §C7 gives: SPEC §7.4 forbids extracting a generalized adapter abstraction before three concrete integrations prove the interface; Option C (observed-only first cut) is rejected as an under-delivery of the mediation story — but the implementer MAY land in two steps (fields+fakes' tier first, row second) inside one commit series, mirroring W0R-INV §C7's "C as A's first checkpoint".

---

## D1. Design decisions

### D1-VF. The vendor-facts table (THE single isolate — every ASSUMED external constant lives here)

Everything in this table is **[ASSUMED]** — external knowledge about the Claude Code CLI that this repository nowhere states. The implementer must re-check each at enable time against the vendor's docs and record the outcome in the implementation report. Nothing outside this table (and the one constants block in `evals/harnesses/claude_code.py` that mirrors it) may name a vendor flag, binary name, or credential env name.

| # | Vendor fact | Assumed value | Where it is used | How to verify / fallback if wrong |
|---|---|---|---|---|
| VF-1 | Binary name on PATH | `claude` | launcher binary resolution (D1-C3); integration-test skip gate; CI job install step | `command -v claude` after install; fallback: operator sets `PAA_EVAL_HARNESS_BIN` (repo-owned name, always works) |
| VF-2 | Version probe flag + output shape | `claude --version` prints a string containing `X.Y.Z` | launcher version gate | run it; the parser extracts the first `\d+\.\d+\.\d+` token; if the vendor prints `X.Y` only, the refusal text (D1-C3-R2) fires honestly and VF-2 must be corrected — the gate is designed to fail closed, not to guess |
| VF-3 | Non-interactive run flag | `-p "<prompt>"` (print/one-shot mode) | launcher argv assembly | vendor docs; fallback: any flag that runs one prompt to completion without interactive TTY |
| VF-4 | Permission posture for unattended edits | `--permission-mode acceptEdits` | launcher argv assembly | vendor docs; MUST be a mode that still goes through MCP/policy for tool calls; if the vendor only offers "bypass all permissions", that vendor posture MUST be added to `known_bypasses` and the row re-labelled honestly (see D1-A5) |
| VF-5 | MCP server attach flag | `--mcp-config <json-string>` accepting an inline JSON document as the flag's next argv element | launcher config wiring | vendor docs; if the vendor requires a **file path**, the launcher falls back to writing the config under the run dir's sibling temp path and deleting it on exit (residual risk documented in D2-FM9; the JSON content is identical) |
| VF-6 | MCP server config shape | `{"mcpServers": {"<name>": {"command": str, "args": [str, ...]}}}` — stdio server entries | launcher config generation; stub parser | vendor docs (this is the widely-used Claude Desktop/Code MCP shape); the stub (D7) parses by *scanning argv for anything that json-parses with an `mcpServers` key*, so a shape change with the same key survives; a different key needs a one-line stub + launcher change |
| VF-7 | Credential env name | `ANTHROPIC_API_KEY` | `env_allowlist` on the row; integration-test skip gate; CI secret mapping | the only in-repo anchor is the sandbox docstring's leakage rationale naming this variable [VERIFIED src/paa/sandbox/base.py:200-205]; spec §11.1 names no credential [VERIFIED NEW_PRODUCT_SPEC.md:595]; verify against the vendor at enable time |
| VF-8 | CI install mechanism | `npm install -g @anthropic-ai/claude-code` (package name and global-bin location `/usr/local/bin/claude`) | CI job step (D1-E) | vendor docs / the job's own first run; the job sets `PAA_TEST_CLAUDE_BIN`-style discovery defensively: the step resolves the binary with `command -v claude` and exports `PAA_EVAL_HARNESS_BIN` from it, so VF-1 being wrong degrades to a named skip, not a false green |

Count of ASSUMED vendor facts: **8** (VF-1..VF-8). None of them is load-bearing for the offline unit suite (D7 shows why: the stub binary and the runner seam replace the vendor everywhere the vendor would appear).

The launcher script carries this table as a commented constants block, e.g.:

```python
# ==== VENDOR FACTS — ASSUMED, not verified against the vendor (design record D1-VF) ====
# Every constant below is an external Claude Code CLI fact this repo does not own.
# The integration test and docs disclose them as ASSUMED; verify at enable time.
VENDOR_BINARY_NAME = "claude"              # VF-1
VENDOR_VERSION_FLAG = "--version"          # VF-2
VENDOR_PROMPT_FLAG = "-p"                  # VF-3
VENDOR_PERMISSION_FLAG = "--permission-mode"   # VF-4
VENDOR_PERMISSION_VALUE = "acceptEdits"        # VF-4
VENDOR_MCP_CONFIG_FLAG = "--mcp-config"    # VF-5
VENDOR_PROMPT_TEXT = (...)                  # the run's instruction: read TASK.md, complete it, exit
```

The repo-owned names (`PAA_EVAL_HARNESS_BIN`, `PAA_RECORD_RUN_DIR`, `PAA_EVAL_TASK_ID`, …) are NOT vendor facts — they are in-repo constants with citations in D1-B/D1-C.

### D1-A. The additive `HarnessAdapter` fields (exact names, types, defaults, validation)

`HarnessAdapter` is a frozen slots dataclass whose five fields are `harness_id`, `mediation`, `description`, `command`, `child_env` [VERIFIED src/paa/evals/harnesses.py:60-68]. T-006 appends **four** defaulted keyword fields AFTER `child_env` (order matters only for positional construction; the shipped fakes and every scratch adapter in tests construct with keywords or 5 positional args ≤ 5, so defaults keep them constructing byte-identically — the W0R-INV §C1 reversal test):

```python
EVIDENCE_TIERS: tuple[str, ...] = ("T1", "T2")
# T3 ("contained") is named by the bundle docs as belonging to later adapters —
# the eval runner's two wrappers are ObserverCore (T1) and RecorderCore (T2), so
# the eval vocabulary is exactly these two today. [VERIFIED observe-bundle.md:111]

version_range: str = ""
"""Declared supported harness-version range, or "" for "no version claim".

Grammar: comma-separated comparators, each `>=|>|<=|<|==` + exactly three
dot-separated integer components ("X.Y.Z"). "" is honest "unclaimed" (the
fakes); a real adapter with a version-dependent contract does not get to
ship "". Parsed and refused at REGISTRATION, enforced at RUN (D1-C3).
"""

evidence_tier: str = ""
"""The capture tier this adapter's evidence is taken at: "T1" (observed
from outside) or "T2" (mediated through the policy proxy). "" derives from
mediation at construction; a stated value must AGREE with mediation —
mediated -> "T2", observed -> "T1" — because the runner's wrapper decides
what was captured (runner.py:392-422) and a label contradicting the
wrapper is the mis-statement the mediation vocabulary already refuses
[harnesses.py:70-77]. The redundancy with `mediation` is deliberate and
required: NEW_PRODUCT_SPEC.md:228 demands the adapter *declare* the tier.
"""

env_allowlist: tuple[str, ...] = ()
"""Names — NEVER values — of operator-environment variables this adapter's
child_env may copy into the child. Enforced: reserved names refused at
registration (D1-B), the row's child_env copies only these names from
os.environ at run time, and the runner's sandbox then builds the actual
child env from scratch (build_child_env) so an unlisted variable is absent
by construction [VERIFIED sandbox/base.py:666-719]."""

known_bypasses: tuple[str, ...] = ()
"""Declared bypass paths, each one sentence, each a fact a reviewer can
check a run against. Empty is honest for the scripted fakes (they have no
network surface); a real adapter ships non-empty or explains why not."""
```

**Validation added to `__post_init__` (harnesses.py:70-77 grows, exact refusal texts):**

1. `evidence_tier` — if `""`: derive `("T2" if mediation == "mediated" else "T1")` and write it back with `object.__setattr__` (precedent for derived-field write-back inside a frozen slots dataclass: [VERIFIED src/paa/improve/gate.py:100-104 `object.__setattr__(self, "note", ...)`] on a `@dataclass(frozen=True, slots=True)` at gate.py:68). If non-empty and not in `EVIDENCE_TIERS`: raise `EvalError(f"adapter {self.harness_id!r} declares evidence_tier {self.evidence_tier!r}, which is not one of {EVIDENCE_TIERS} — the tier is the honesty label the bundle docs and the report cite, so it cannot be a free-form string")`. If non-empty and contradicting mediation: raise `EvalError(f"adapter {self.harness_id!r} declares evidence_tier {self.evidence_tier!r} but runs {self.mediation!r} — the runner wraps a mediated pair in the recorder and an observed pair in the observer, so the tier must be {"T2" if ... else "T1"}; a label contradicting the wrapper is a lie the report would repeat")`.
2. `version_range` — if `!= ""`: `parse_version_range(self.version_range)` (D1-A2); a `ValueError` from the parser becomes `EvalError(f"adapter {self.harness_id!r} declares version_range {self.version_range!r}, which is not a supported range: {reason} — the range is a contract with the operator, not prose")`.
3. `env_allowlist` — for each name: empty or containing `=` → `EvalError(f"adapter {self.harness_id!r} declares env_allowlist entry {name!r}, which is not an environment-variable name — the allowlist carries names, never values")`; name in `RESERVED_CHILD_ENV` (D1-B) → `EvalError(f"adapter {self.harness_id!r} declares env_allowlist entry {name!r}, which is a reserved child-environment key — the sandbox owns PATH, HOME, temp and loader variables (paa observe refuses the same names; a child env is built from scratch and the allowlist can only ADD names, never recover those)")`; duplicates → `EvalError(f"adapter {self.harness_id!r} declares env_allowlist entry {name!r} twice — a duplicated name is a bug, not a priority")`.

**Derived property (new):** `claims_version_support -> bool` = `self.version_range != ""` (used by the launcher-gate tests and the docs table; trivial but named, so no string-comparison sprinkles).

**Module docstring + `__all__`:** the docstring's "exactly three facts and no behaviour" sentence [VERIFIED harnesses.py:5] must grow the honest addendum: *"and, since P0.2, four declared facts a real adapter owes the report: its supported version range, its capture tier, its env allowlist (names only), and its known bypass paths — the two fakes carry the defaults and say so."* `__all__` gains `"EVIDENCE_TIERS"`, `"parse_version_range"`, `"version_in_range"` (the parser pair is public so the launcher imports the SAME grammar the registry validated — one parser, two call sites, no drift).

**D1-A2. The version-range grammar and parser (stdlib-only, exact):**

```python
_VERSION_COMPARATOR_RE = re.compile(r"(>=|<=|==|>|<)\s*(\d+)\.(\d+)\.(\d+)\Z")

def parse_version_range(range_str: str) -> tuple[tuple[str, int, int, int], ...]:
    """Parse a declared version range into comparators; ValueError names the first bad token."""
    if range_str.strip() == "":
        raise ValueError("an empty range is 'no claim' and must ride the default, not the parser")
    comparators = []
    for token in range_str.split(","):
        token = token.strip()
        m = _VERSION_COMPARATOR_RE.fullmatch(token)
        if m is None:
            raise ValueError(f"comparator {token!r} is not '<op>X.Y.Z' with op in >=|<=|==|>|<")
        op = m.group(1); ver = (int(m.group(2)), int(m.group(3)), int(m.group(4)))
        comparators.append((op, *ver))
    return tuple(comparators)

def version_in_range(reported: str, range_str: str) -> bool:
    """True iff the first X.Y.Z token in `reported` satisfies every comparator."""
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", reported)
    if m is None:
        raise ValueError(f"no X.Y.Z version found in {reported!r}")
    ver = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return all(_cmp(ver, op, v) for op, v in _apply_ops(parse_version_range(range_str)))
```

(Exact comparison semantics: `>=`/`<=`/`==`/`>`/`<` as plain tuple-of-int comparison; conjunction over all comparators. Leading zeros are accepted by the regex and normalised by `int()` — "01.2.3" is 1.2.3, stated here so nobody calls it a bug. Python ints are unbounded, so an absurd digit run cannot overflow — it can only fail the X.Y.Z *shape* check if it carries dots; D3 bounds the input instead.)

**D1-A3. The `claude-code` registry row (exact construction, appended AFTER the two fakes at harnesses.py module bottom):**

```python
CLAUDE_CODE = register_adapter(
    HarnessAdapter(
        harness_id="claude-code",
        mediation="mediated",
        evidence_tier="T2",                       # stated explicitly (P0.2:228), equals the derived value
        description=(
            "The Claude Code CLI, one real harness (a vendor binary, not a fake): the "
            "launcher resolves the binary, gates its version against the declared range, "
            "generates the MCP config that points every tool call at the run's policy "
            "proxy, and forwards signals. Its CLI flags and env names are ASSUMED vendor "
            "facts — see evals/harnesses/claude_code.py's VENDOR FACTS block. Known "
            "bypasses are declared on the adapter, not discovered by the reviewer."
        ),
        command=_claude_command,                  # D1-C1: refuses (scored) when no binary resolves
        child_env=_claude_child_env,              # D1-C2: the jail, names-only copies
        version_range=">=0.2.0,<99.0.0",          # ASSUMED floor/ceiling pending VF-2 verification —
                                                  # deliberately wide; the RANGE MECHANIC is the
                                                  # deliverable, the numbers are declared-then-corrected
        env_allowlist=("ANTHROPIC_API_KEY", "PAA_EVAL_HARNESS_BIN"),   # VF-7 for the first; repo-owned for the second
        known_bypasses=(
            "the CLI's native tool calls reach its own model API directly over the "
            "network; PAA mediates the FILE/WORKSPACE surface through the record proxy "
            "and observes the rest from outside — the run is captured at T2 for mediated "
            "tool calls plus T1 observations, and any tool call that does not cross the "
            "proxy is only ever T1 evidence (spec honesty rules, docs/interfaces/"
            "observe-bundle.md:111)",
            "a permission mode that skips per-call prompts (VF-4's value) is trusted "
            "posture the OPERATOR chose; it is recorded here so no report reader mistakes "
            "unattended auto-approval for a PAA policy decision",
        ),
    )
)
```

Registration-order contract: appended after the fakes, so `known_adapters()` stays `("recorded-fake", "scripted-direct", "claude-code")` and the pinned `ids[:2]` order test [VERIFIED tests/evals/test_harnesses.py:63-69] and the matrix test's `known_adapters()[:2]` slice [VERIFIED tests/evals/test_matrix.py:51-52] both hold unchanged. **Blast-radius pins that DO move:** tests/evals/test_harnesses.py:45-47 (refusal probe) — new expected refusal text in D1-D; tests/evals/test_harnesses.py:71-86 (script-exists tuple) — gains `"claude-code"`. Everything else in tests/evals survives: test_matrix slices [:2] [VERIFIED test_matrix.py:51]; test_cli.py pins only door refusals, and `--all` with `--tasks` is refused as "refuses company" before any adapter runs [VERIFIED tests/evals/test_cli.py:54-59]; test_eval_runner.py slices [:2] at :215 and names adapters explicitly elsewhere [VERIFIED test_eval_runner.py:215, 165-184, 245-253].

**D1-A4. Why four fields and not the plan row's named two.** The plan §E row T-006 names only `version_range`/`evidence_tier` [VERIFIED plan:74]. The two extra fields (`env_allowlist`, `known_bypasses`) exist because NEW_PRODUCT_SPEC.md:220-228 requires the adapter to *provide* exactly those facts, and a fact the report cannot read is a fact the report cannot be honest about. They are defaulted so the fakes construct unchanged; W0R-INV §C7 Option A recommends the same four. This is a plan delta, declared in the write-set section for ORCH visibility (not a silent scope growth).

**D1-A5. Honesty rule for tiers vs bypasses (spec §7.3-adjacent, W0R-INV C1/C7).** A mediated row whose harness also talks to the network outside the proxy is NOT demoted automatically — the row's tier label stays T2 *for the mediated tool calls* with the T1 remainder disclosed via `known_bypasses`, mirroring the mcp-server wording that T2 is "for the mediated tool calls only" [VERIFIED docs/interfaces/mcp-server.md:35-37]. What is forbidden is *concealment*: `known_bypasses` empty on a real adapter with a known network surface is a docs-tested honesty failure (D7 test list).

### D1-B. The env allowlist mechanic (reusing the two precedents, named)

The contract has three doors today — sandbox build (enforcement), observe `--env` (named refusal), record `--env` (NO refusal — F-17-07 OPEN) [VERIFIED W0R-INV §C5: cli/observe.py:41-67 vs cli/record.py:141-147 + recorder/core.py:272-273]. T-006 must not become a fourth divergent door and must not follow the record door.

**D1-B1. One canonical set, one home.** `RESERVED_CHILD_ENV` is promoted to `src/paa/sandbox/base.py` (module-level frozenset, content byte-identical to cli/observe.py:41-67's set: PATH, HOME, TMPDIR, TEMP, TMP, LD_PRELOAD, LD_AUDIT, LD_LIBRARY_PATH, DYLD_INSERT_LIBRARIES, DYLD_LIBRARY_PATH, DYLD_FRAMEWORK_PATH, PYTHONPATH, PYTHONHOME, PYTHONSTARTUP, SYSTEMROOT, COMSPEC, USERPROFILE, APPDATA, LOCALAPPDATA). `src/paa/cli/observe.py` re-points its private name as an alias (`_RESERVED_CHILD_ENV = RESERVED_CHILD_ENV` — one line, same object, same refusal behavior at observe.py:187-192; all observe tests stay green by identity). `paa.evals.harnesses` imports it from `paa.sandbox.base` — layering-clean (evals already sits over the sandbox via the recorder/observer; importing cli from evals is NOT acceptable: `paa.cli.__init__` eagerly imports `main`/typer [VERIFIED src/paa/cli/__init__.py:1-7], dragging the whole CLI into a dataclass import). Rationale for sandbox/base.py as the home: it already owns the build-from-scratch doctrine and names the exact secret-leakage threat in `SandboxSpec.env`'s docstring [VERIFIED base.py:192-223, esp. 200-205]. **This touches sandbox/base.py — a write-set delta; ORCH blessing requested (Q-W2-1), fallback below.**
**Fallback if ORCH refuses the sandbox touch:** define `RESERVED_CHILD_ENV` in `src/paa/evals/harnesses.py` (content-identical) and pin equality in tests: `assert RESERVED_CHILD_ENV == cli_observe._RESERVED_CHILD_ENV` (an import in a TEST, not in prod code — divergence becomes a red test instead of a silent drift). The record prefers the promotion; the fallback keeps the ship date.

**D1-B2. The row's `child_env` IS the jail (build-from-scratch, names-only copies).** Exact implementation in harnesses.py:

```python
def _claude_child_env(task: EvalTask, workspace: Path) -> dict[str, str]:
    """The claude-code child env: names-only copies plus the adapter's own facts.

    Built up from empty, mirroring build_child_env's rule ("an unlisted
    variable is absent by construction", sandbox/base.py:666-719): the only
    operator values that can appear are the allowlisted names, copied
    verbatim from THIS process's environment; nothing from os.environ is
    inherited wholesale. The adapter's own contributions carry no secrets:
    the version range is a declared contract and the harness bin is a path.
    """
    env: dict[str, str] = {
        "PAA_EVAL_HARNESS_RANGE": CLAUDE_CODE.version_range,
    }
    for name in CLAUDE_CODE.env_allowlist:
        if name in os.environ:
            env[name] = os.environ[name]
    leaked = RESERVED_CHILD_ENV.intersection(env)
    if leaked:
        raise EvalError(
            f"the claude-code adapter's child env would carry reserved "
            f"key(s) {', '.join(sorted(leaked))} — the sandbox owns PATH, "
            "HOME, temp and loader variables; this is a bug in the adapter, "
            "not an operator error"
        )
    return env
```

Notes: (a) the runner merges `adapter.child_env` UNDER `self._child_env` and the `PAA_HOME` default at runner.py:383-390, and the sandbox then builds the real child env from scratch with "caller allowlist wins" [VERIFIED base.py:716-718] — so the adapter allowlist composes with, never replaces, the sandbox bootstrap; (b) the recorder adds `PAA_RECORD_*` for mediated pairs at recorder/core.py:272-282 [VERIFIED], which is why the launcher can find the run dir without the adapter carrying it; (c) `PAA_EVAL_TASK_ID`/`PAA_EVAL_TASK_DIR` are deliberately NOT in this env — the fake's env `_task_env` [VERIFIED harnesses.py:149-161] hands the task DIRECTORY (which contains `solution/`) to the child, and a real model harness must not see the reference solution: `EvalTask.layout` writes only `files` + `tests` into the workspace [VERIFIED tasks.py:151-168; W0R-INV §C2]. The prompt points the harness at `TASK.md` in the workspace instead (the module docstring's own sentence about real harnesses, harnesses.py:153-156).

**D1-B3. Where enforcement does NOT live (yet):** the runner's merge point (runner.py:383-384) is runner.py — T-007's file, forbidden to T-006 (brief §3 write-set). The one real adapter is self-jailing (D1-B2) and registration-time validation refuses any *future* adapter that declares a reserved name, so the invariant holds without touching the runner. **CONTRACT for T-007/ORCH:** when T-007 touches runner.py, add the one-line belt (`env = dict(adapter.child_env(...))` then refuse `RESERVED_CHILD_ENV.intersection(env)` with the same message shape as D1-B2) so a *non-self-jailing future adapter* cannot silently bypass the jail. Filed as COMMS CONTRACT, not a T-006 dependency.

### D1-C. The claude-code launcher (`evals/harnesses/claude_code.py`, repository data beside the fakes)

**D1-C0. Why a launcher at all, and why in the data tree.** The runner builds `adapter.command(task, workspace)` BEFORE `RecorderCore.record` creates the run dir [VERIFIED runner.py:377-401 vs recorder/core.py:272-282] — so the argv cannot embed the run dir; only the child, at start, can read `PAA_RECORD_RUN_DIR` and wire the MCP config. A launcher (like the fakes: [VERIFIED harnesses.py:129-146 `_harness_script`]) in the task-set data tree is the repo's established shape (`task_set_root()/harnesses/<name>.py`, lazily located, missing script = scored refusal [VERIFIED harnesses.py:129-146]). Plan §E/F rows say `evals/harnesses/<real>.py` [VERIFIED plan:74,98] — the brief's "src/paa/evals/harnesses/claude_code.py" alternative would collide with the existing module file `src/paa/evals/harnesses.py` (a package and a module cannot share the name); the data-tree launcher is the only coherent layout and keeps every vendor constant OUT of `src/`.

**D1-C1. The command factory (refuses cheaply, inside the runner's refusal boundary):**

```python
def _claude_command(task: EvalTask, workspace: Path) -> tuple[str, ...]:
    script = _harness_script("claude_code.py")          # reuse: missing script = scored refusal
    if not _resolve_harness_bin():
        raise EvalError(
            "the claude-code adapter cannot run: no harness binary — set "
            "PAA_EVAL_HARNESS_BIN to an absolute path or put 'claude' on the "
            "operator PATH (the registry's refusal for an unknown *adapter id* "
            "is get_adapter's; this refusal is about the binary, and both are "
            "named, never silent)"
        )
    return (sys.executable, "-u", str(script))
```

`_resolve_harness_bin()`: `os.environ.get("PAA_EVAL_HARNESS_BIN")` (must be an existing file, else refuse) else `shutil.which(VENDOR_BINARY_NAME)` [ASSUMED VF-1]. The factory runs inside the refusal boundary — "an adapter whose script has gone missing is a *failed subject* (a scored row, a recorded refusal), not a crash" [VERIFIED runner.py:377-385 comment] — so a binary-less machine gets five cheap named-refusal rows, not spawns. This preserves the doctrine the plan §I row demands: "Real harness absent on machine → named refusal, never silent fake" [VERIFIED plan:139].

**D1-C2. Workspace argument semantics (P0.2:223).** The child's cwd IS the jail workspace (sandbox: "cwd is the resolved workspace jail" [VERIFIED subprocess_backend.py:296-299]; SandboxSpec "The one writable directory" [VERIFIED base.py:214-216]). The launcher passes NO project-dir flag: the prompt text instructs the harness to work in the current directory and to read `TASK.md` from it. Vendor project-dir flags (`--add-dir`/`--cwd`-style, if any) stay OUT of the design — passing one would aim the harness outside the jail, which is a `known_bypasses`-class fact, not a default. [ASSUMED implicit: the vendor CLI operates on its cwd — verified cheaply by the integration run; if it needs an explicit cwd flag, VF-5-style addition.]

**D1-C3. The version gate (runtime, fail-closed).** First thing the launcher does after resolving the bin: run `[bin, VENDOR_VERSION_FLAG]` [ASSUMED VF-2] with `subprocess.run(..., capture_output=True, timeout=15.0)` (bounded probe — a hanging version banner must not eat the pair's 70% subject budget [VERIFIED runner.py:368-375]). Then `version_in_range(stdout, os.environ["PAA_EVAL_HARNESS_RANGE"])`. Refusal texts, exact:
- R1 (unparseable): `claude-code adapter: could not parse an X.Y.Z version from <shaped repr of first 200 chars of output> — refusing (the declared range is <range>; if the vendor's version format changed, correct the VENDOR FACTS block, do not loosen the gate)` → exit 2.
- R2 (outside): `claude-code adapter: harness version <ver> is outside the declared supported range <range> — refusing to run (the range is a contract with the operator, not a suggestion; correct version_range if the contract changed)` → exit 2.
Both print to stderr and exit nonzero — the row records the refusal honestly either way (nonzero exit -> error_exit + failing checks; the launcher text lands in the child's stderr capture, bounded by the sandbox's capture cap).

**D1-C4. MCP/proxy configuration strategy (P0.2:224).** The launcher reads `PAA_RECORD_RUN_DIR` (recorder-provided [VERIFIED recorder/core.py:145-160]). Absent → refuse like the fakes: `claude-code adapter: needs a recorded run's PAA_RECORD_RUN_DIR (the eval runner and `paa record` provide it)` → exit 1. Present → generate the config JSON:

```json
{"mcpServers": {"paa-record": {"command": "<sys.executable of the child>",
                               "args": ["-c", "from paa.cli.main import app; app()",
                                        "record", "proxy", "--run-dir", "<run_dir>"]}}}
```

and pass it to the vendor CLI as the config flag's value [ASSUMED VF-5/VF-6]. The proxy-command shape is the recorded_fake precedent verbatim [VERIFIED evals/harnesses/recorded_fake.py:105-115 spawns `sys.executable -c "from paa.cli.main import app; app()" record proxy --run-dir <run_dir>`] and the recorder's own stanza documents the same command for humans [VERIFIED recorder/core.py:145-160 `PAA_RECORD_PROXY_CMD` = `paa record proxy --run-dir <quoted>`]. Using `sys.executable` instead of bare `paa` is deliberate: the child PATH is the sandbox's minimal three-dir PATH [VERIFIED base.py:704], and the runner's `child_env` seam forwards `PYTHONPATH` so the grandchild imports the SAME checkout the scorer did [VERIFIED tests/evals/conftest.py `src_on_path` docstring + runner.py:313-321 comment]. The config carries NO secrets (only a path + argv) — pinned by test (D7).

**D1-C5. Lifecycle and cancellation (P0.2:225) — declared behavior, no dead hooks.** `HarnessAdapter` gains NO callable lifecycle fields: a hook the runner never calls is dead API, and the runner is T-007's file. The lifecycle contract is instead *implemented where it runs and declared where it is checked*:

- The launcher runs the vendor binary as its own child (not `os.exec`), installs SIGTERM/SIGINT handlers, forwards the signal to the child, waits a bounded grace (`CANCEL_GRACE_S = 5.0`, module constant), escalates to SIGKILL on the child, and exits with the child's exit status. If the vendor spawned the proxy, the proxy's stdin dies with the vendor process (stdio MCP server EOF semantics — the fakes close the proxy's stdin to end it [VERIFIED recorded_fake.py:147-150]).
- **Containment on SIGKILL is the SANDBOX's job, not the launcher's:** the subprocess session makes the root a session leader and reaps the whole group when the root dies or the deadline fires — "an orphaned grandchild is precisely the leak the tree-kill exists to prevent (Gate G-H1)" [VERIFIED subprocess_backend.py:293-340, esp. 307-308 and the `_watch_task` description]. The design therefore does NOT add prctl/pdeathsig tricks; the tree-kill fact is cited as the containment boundary and pinned by the existing sandbox tests, plus the adapter cancel test (D7) pins the *graceful* half.
- The adapter's *declared* lifecycle text lives on the row (description, D1-A3) and in docs/modules/eval.md: "cancel = the sandbox's deadline (70% of the pair budget, runner.py:368-375) kills the whole tree with `killed_reason=\"timeout\"`; a graceful cancel is the launcher's signal-forwarding path; the record classifies the outcome (`timed_out` / crash classes) either way — the acceptance sentence 'killing the harness leaves a verifiable crash/outcome record' (NEW_PRODUCT_SPEC.md:209) is the recorder's existing behavior, verified by tests/evals + tests/recorder, not new code."
- Container backends: the same spec/timeout flow passes `SandboxSpec` to whichever backend [VERIFIED recorder/core.py:276-282]; the launcher's signal handling is POSIX-shaped (Windows: the launcher still works — `signal.SIGTERM` handling is guarded, and the sandbox's Windows Job Object is the enforcement [VERIFIED base.py:685-702, subprocess_backend.py:299-301]); the integration test runs on ubuntu-latest only (D1-E).

### D1-D. `get_adapter` refusal-pin update (exact new test expectation)

`get_adapter`'s refusal is unchanged code [VERIFIED harnesses.py:113-121]: `no harness adapter named {harness_id!r} — known harnesses: {known}` with `known` = sorted registry. After registration the sorted registry is `claude-code, recorded-fake, scripted-direct`. The pinned probe changes from the now-registered id to one that stays unregistered:

```python
def test_the_refusal_names_the_known_harnesses(self) -> None:
    with pytest.raises(EvalError, match=r"known harnesses:.*claude-code"):
        get_adapter("codex")
```

`"codex"` is deliberate: it is the spec's own candidate #2 [VERIFIED NEW_PRODUCT_SPEC.md:215], so the probe cannot silently rot into a registered id again without someone noticing the name means something. If T-006 later grows a codex row, this test moves with it the same way.

### D1-E. The opt-in CI job (exact YAML shape, new file `.github/workflows/eval-integration.yml`)

Conventions copied from the two existing workflows: quoted `"on":` (YAML 1.1 quirk documented at ci.yml:66-73 [VERIFIED]); `permissions: contents: read` [VERIFIED ci.yml:76-77]; explicit `timeout-minutes` on every job [VERIFIED ci.yml:89]; concurrency group naming with `cancel-in-progress` chosen per semantics — `false` here, deploy.yml's keep-going precedent, because a dispatched integration run's value survives supersession [VERIFIED deploy.yml:19-21 via W0R-INV §C6]; actions pinned by commit SHA with a version comment — **reusing the exact pins already in ci.yml** (no new vendor surface): `actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1` and `actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0` [VERIFIED ci.yml:251,258]. NO artifact-upload action is introduced (that would add an unverified SHA); the report is small and is printed to the log instead (D6). Secret per Q12 default + PAA_TEST_* convention: repo secret `PAA_TEST_ANTHROPIC_API_KEY`, exposed to the step env as `ANTHROPIC_API_KEY` and reaching the child ONLY through the adapter's allowlist (D1-B2); the job never echoes it; standing order 17 [VERIFIED STANDING-ORDERS.md:32] and R2's "never log values" [VERIFIED plan:168].

```yaml
name: eval-integration

# `"on":` quoted for the YAML 1.1 boolean quirk — same reason as ci.yml.
"on":
  workflow_dispatch:
    inputs:
      tasks:
        description: "comma-separated task ids (default: the exact-diff task)"
        required: false
        default: "reverse-util"

# An opt-in job never fires on push/PR: this file has no other trigger, so
# the gate's behavior is untouched by construction (not by `if:`).
permissions:
  contents: read

concurrency:
  group: eval-integration-${{ github.ref }}
  cancel-in-progress: false   # a dispatched evidence run's value survives supersession

jobs:
  claude-code:
    name: claude-code (opt-in integration)
    runs-on: ubuntu-latest
    timeout-minutes: 20
    # No job-level env for the binary path: a job-level `env:` cannot read a
    # value a step writes to GITHUB_ENV (job-level env is evaluated before any
    # step runs), so the install step below exports PAA_EVAL_HARNESS_BIN itself.
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0
        with:
          python-version: "3.12"
      - name: Install the harness binary (vendor step — ASSUMED VF-8)
        run: |
          npm install -g @anthropic-ai/claude-code
          echo "PAA_EVAL_HARNESS_BIN=$(command -v claude)" >> "$GITHUB_ENV"
      - name: Install paa with the extras the evidence boundary needs
        run: python -m pip install -e ".[dev]"
      - name: Run the opt-in integration suite (named skip if the binary/key are absent)
        env:
          ANTHROPIC_API_KEY: ${{ secrets.PAA_TEST_ANTHROPIC_API_KEY }}
          PAA_HOME: ${{ github.workspace }}/.paa-eval-home
        run: |
          python -m pytest tests/evals/test_claude_code_integration.py -q -p no:cacheprovider
      - name: Print the report (bounded; the report is the product)
        if: always()
        run: |
          for f in "$PAA_HOME"/eval/*/report.json; do
            [ -f "$f" ] && cat "$f"
          done
```

Design points, exactly: (1) pytest — not the eval exit code — is the authority, because the runner's exit code "is asserted nowhere as a quality signal; CI reads the report JSON" [VERIFIED docs/modules/eval.md:73-74]; the integration test asserts the row's verdict so a failing row fails pytest. (2) `if: always()` on the print step keeps the evidence visible on a red run. (3) A missing secret yields an empty env var → the integration module's `skipif` fires → the job shows the *named skip* in its log, not a silent green: "A suite that skips says nothing… and it says it quietly" is the doctrine the skip must violate on purpose [VERIFIED ci.yml:16-19 wording + D7]. (4) `python-version: "3.12"` matches the repo's runtime floor (tomllib/3.12 evidence in COMMS [RAN COMMS read -> line `[2026-12-13T14:22:28Z] … tomllib importable in 3.12.16 venv`]).

### D1-F. Docs edits (docs/modules/eval.md; the adapter contract is documented NOWHERE else)

[VERIFIED docs/interfaces/ contains only api-reference/attested-bundle-spec/integrations-and-communication/mcp-server/observe-bundle/record-format — no adapter contract page; RAN `ls docs/interfaces/`]. The adapter contract therefore lives in the module doc + the dataclass docstrings, and T-006 extends `docs/modules/eval.md` (created in W1R with verified citations [RAN COMMS read -> line `[2026-12-13T16:55:00Z] W1-IMPL-05R … 4fafd34 (docs/modules/eval.md, 28 verified citations)`]):

1. **"The harness adapters" section** [VERIFIED eval.md:33-37]: append a paragraph introducing the four declared facts (version range, tier, env allowlist names-only, known bypasses) with citations to `harnesses.py` post-registration line numbers, and name the third row.
2. **New section "The real adapter: claude-code (P0.2)"**: the row's facts table (id/mediation/tier/version_range/allowlist/bypasses), the launcher's contract (binary resolution, version gate refusal texts, MCP config generation from `PAA_RECORD_RUN_DIR`, signal forwarding), and the **honesty paragraph**: every vendor-facing constant is an ASSUMED fact recorded in `evals/harnesses/claude_code.py`'s VENDOR FACTS block and design record D1-VF; "works with" claims are limited to what a verified integration run shows [NEW_PRODUCT_SPEC.md:230's rule].
3. **"Known gaps"** [VERIFIED eval.md:75-80]: the first bullet ("No real harness is measured yet") must change to the honest two-part state — a real adapter is *registered and unit-covered*, but the P0.5 end-to-end measurement remains open until an opt-in integration run happens (locally with the binary/key or in the eval-integration workflow); the fourth bullet ("adapter surface is minimal by design") is rewritten to name the four new fields. No gap may be silently deleted.
4. **"Failure behavior"** [VERIFIED eval.md:69-73]: add the two named refusals (no-binary factory refusal; launcher version-gate refusal) with their exit semantics.
5. Citation discipline: every `path:line` added must resolve at the implementation commit — the docssite suite verifies corpus citations [VERIFIED tests/docssite/test_render.py:53-56,235], so the implementer runs `python -m pytest tests/docssite -q` scoped after editing and fixes shifted line numbers (the registry edits WILL shift harnesses.py lines; recompute before writing).

**No interface-spec changes:** `paa-eval-report/1` is additive-only within `/1` [VERIFIED runner.py:101-102] and T-006 adds NO keys to it (the tier/bypasses/range are registry facts; if the report ever wants to carry them, that is T-008's §6.2 render or a knowingly-bumped addition — see D5).

---

## D2. Failure-mode table

| # | Failure / abuse scenario | Behavior before T-006 | Behavior after T-006 | Covered by test |
|---|---|---|---|---|
| FM1 | Binary absent, adapter requested (`paa eval run --harnesses claude-code` or default selection) | `get_adapter("claude-code")` refuses "no harness adapter named 'claude-code' — known harnesses: recorded-fake, scripted-direct" [VERIFIED harnesses.py:113-121] | The row exists; the COMMAND FACTORY refuses "no harness binary — set PAA_EVAL_HARNESS_BIN …" inside the refusal boundary → a scored refusal row (`subject_state="refused"`), matrix keeps its other rows [VERIFIED runner.py:377-385, 423-429] | `test_the_command_factory_refuses_a_missing_binary_as_a_scored_refusal` (new); behavior precedent pinned at test_eval_runner.py:165-184 |
| FM2 | Version outside declared range | n/a (no version concept) | Launcher probe → R2 refusal, exit 2, named version + range; the row fails honestly; the gate never loosens itself (fail-closed) | `test_the_launcher_gates_the_version_outside_the_range` (stub reports 9.9.9) |
| FM3 | Version output unparseable / vendor format drift | n/a | R1 refusal, exit 2, quoting ≤200 chars of the offending output (bounded) | `test_the_launcher_refuses_an_unparseable_version_banner` |
| FM4 | Operator env leakage (hostile env: PATH poisoned, LD_PRELOAD set, secret-bearing names beyond the allowlist) | n/a (no real adapter) | `child_env` copies ONLY allowlisted names from os.environ into a fresh dict; the sandbox then builds the child env from scratch so nothing else crosses [VERIFIED base.py:666-719]; reserved names are refused at registration (D1-B1 validation) and the adapter's own guard re-refuses at run (D1-B2) | `test_the_child_env_copies_only_allowlisted_names_from_a_hostile_environment`, `test_a_reserved_name_in_the_allowlist_is_refused_at_registration` |
| FM5 | Secret exposure in config/output | n/a | The MCP config JSON contains only the proxy command+argv (no env, no key); launcher prints no values; the key exists only in the child's process env (the vendor's own requirement, VF-7) | `test_the_mcp_config_and_launcher_output_carry_no_credential_values` (fake key `paa-fake-key-do-not-log` absent from stdout/stderr/config) |
| FM6 | Bypass: harness reaches the network directly (native API calls, web tools) | n/a | Not hidden: `known_bypasses` declares it; tier stays T2 for mediated tool calls with T1 remainder disclosed (D1-A5); a reviewer can check the record's journalled calls against the declared surface | `test_the_real_adapter_declares_non_empty_known_bypasses` + docs honesty paragraph (docssite render) |
| FM7 | Cancel mid-run (SIGTERM to the launcher) | n/a | Launcher forwards to the vendor child, waits `CANCEL_GRACE_S`, escalates SIGKILL; sandbox tree-kill reaps the group if the root dies [VERIFIED subprocess_backend.py:307-308, 333-340]; record classifies the outcome (verifiable crash/outcome record, NEW_PRODUCT_SPEC.md:209) | `test_the_launcher_cancels_a_child_that_ignores_sigterm_within_the_grace` (stub `ignore-term` mode) |
| FM8 | Non-zero exit / crash of the vendor binary | n/a | Launcher exits with the child's status; runner scores `error_exit`/crash class; the suite still runs on the measured remainder [VERIFIED runner.py:446-463] | `test_a_failing_stub_yields_an_honest_failed_row` (stub exits 3) |
| FM9 | Launcher SIGKILLed mid-run with a VF-5 file-path fallback config in the workspace | n/a (JSON-string primary design writes nothing) | Primary design: no file ever written. Fallback (only if VF-5 requires a file): created under the run dir's sibling temp and deleted before exit; if a SIGKILL races the deletion the file MAY appear in the manifest — accepted residual risk, recorded here and in the docs (exact-task rows would fail `diff_matches_intent` loudly rather than silently) | Fallback-only: not unit-pinned; the primary design's "no writes" is pinned by `test_the_launcher_writes_nothing_into_the_workspace` |
| FM10 | Huge vendor output (chatty banner, huge tool results) | fakes are quiet | The sandbox's bounded captures own every channel (stderr capture is bounded by design [VERIFIED subprocess_backend.py:318-321]; transcripts capped at `--transcript-cap-kb`, default 2048 [VERIFIED observe-bundle.md:111 table]); the launcher's version probe reads ≤ the banner (bounded `capture_output` + timeout 15s); the launcher adds no unbounded buffering | existing sandbox caps (cited) + `test_the_launcher_bounds_the_version_probe` (stub emits 5 MB banner → probe still returns in bounded time, refusal R1) |
| FM11 | Adapter registered twice / future adapter declares reserved env name or lying tier | duplicate id refused [VERIFIED harnesses.py:97-105] | Registration-time validation refuses all four new contracts with the named texts (D1-A) | `test_a_duplicate_claude_code_id_is_refused`, `test_an_adapter_claiming_t1_while_mediated_is_refused`, `test_an_adapter_with_t3_is_refused`, hostile-range parametrize |
| FM12 | `paa eval run` on a machine with no vendor binary, default selection | 2 harnesses × N tasks all run fakes | claude-code rows refuse cheaply (FM1) — the matrix completes, report is the product, exit code stays the tool's fate [VERIFIED eval.md:71-73] | FM1's test + the door's existing refusals unchanged [VERIFIED test_cli.py:24-57] |

---

## D3. Load and scalability

- **Per-pair cost:** the launcher adds two bounded subprocess ops per run (version probe ≤15s; vendor run bounded by the subject's 70% budget share [VERIFIED runner.py:368-375]) and one small JSON config in memory (≤ a few KB — server name + argv). At 10×/100× matrix size nothing changes per pair; wall time scales linearly in pairs and the pair budget caps each one.
- **Output bounds:** every capture channel is already bounded by the sandbox (stderr bounded capture; transcript cap 2048 KB default [VERIFIED observe-bundle.md:111]) — the design adds no new unbounded reader. The version probe bounds its own read (D2-FM10). The MCP config is generated, not accumulated.
- **Retries:** none added. A version probe timeout or a refused run is a scored refusal; retrying an eval pair is the operator re-running with a fresh eval id (one-pair-one-workspace refuses re-runs by design [VERIFIED runner.py:348-353]) — blanket retry would mask vendor flakiness the report exists to *record*.
- **Registry cost:** four new field validations run once per adapter construction (five registrations total) — O(names × comparators), nanoseconds.
- **CI cost:** the opt-in job is dispatch-only; it adds zero minutes to push/PR CI. Its own bound is 20 minutes, dominated by the vendor install + one real harness run.

---

## D4. Security / threat model

- **Trust boundary:** the adapter runs a VENDOR BINARY as the subject. Its output is untrusted data: it lands in the workspace (scored by content-hash machine checks, never trusted), in the record (journalled through our proxy for mediated calls), and in the child's stdout/stderr (bounded captures). Nothing the binary prints is ever parsed into a scored fact — the four checks read the workspace, the suite, and the bundles [VERIFIED scoring.py:81-84 via W0R-INV §C2/C3].
- **Secret minimization:** the child env is built from scratch by the sandbox ("an unlisted variable is absent by construction", [VERIFIED base.py:666-677]) and the adapter allowlist adds exactly two names (D1-B2). The credential (VF-7, ASSUMED name) reaches the vendor child because that is the vendor's own required channel; it ALSO reaches the vendor-spawned proxy grandchild via inherited env — the proxy is PAA's own code and does not log env values; residual risk accepted and *stated in docs*, not hidden. The launcher never prints env values; the MCP config carries no env at all; tests pin both (FM5).
- **The operator env is the source of the allowlisted values:** copying `ANTHROPIC_API_KEY` from `os.environ` means the value lives in the runner process anyway (it was already there); the adapter adds no new custodian. In CI the value arrives as `secrets.PAA_TEST_ANTHROPIC_API_KEY` mapped to the step env — GitHub masks it in logs; the job's steps are reviewed to never `echo` it (standing order 17; R2).
- **Jail integrity:** cwd is the workspace jail [VERIFIED subprocess_backend.py:296-299]; the design passes NO project-dir/`--add-dir` style flag that could aim the vendor outside it (D1-C2); `known_bypasses` discloses the vendor's native network surface (FM6). The solution/ directory is structurally invisible to the child (D1-B2 note) — the adapter must NOT let the prompt or env leak it; the stub tests pin that `PAA_EVAL_TASK_DIR` is absent from the real adapter's child env.
- **YAML/workflow surface:** `permissions: contents: read`; no `pull_request_target`; dispatch-only (no untrusted-fork trigger); npm install runs in the job's own ephemeral runner — a compromised vendor package cannot reach repo secrets beyond the one key the job legitimately holds, and cannot persist.
- **What the integration test may log:** report JSON (paths, verdicts, digests), pytest output, the child's stderr tail — never env values; the test asserts the fake-key absence invariant (FM5) so the pattern cannot regress silently.

---

## D5. Rollout, migration and rollback

- **Additive by construction:** four defaulted fields + one registration + one data-tree script + one new test file + one new workflow file + doc edits. Old adapters construct unchanged (defaults); old reports unchanged byte-for-byte for unchanged selections (no `scoring_view`/`_summary`/`verdict_sha256` inputs touched — the T-006 fields are registry facts that ride NO report key; the ledger row payload is built from `harness_id`/`mediation` only [VERIFIED runner.py:280-292] and gains nothing). `REPORT_SCHEMA` stays `paa-eval-report/1` [VERIFIED runner.py:102].
- **Ordering:** (1) fields + validation + parser + tests (fakes' tier derivation covered); (2) launcher script + row registration + pin updates (D1-D + script-exists tuple); (3) unit suite green offline; (4) integration test + marker + workflow file; (5) docs. Steps 1-3 must land before T-007 starts (same-file adjacency: runner.py is T-007's; harnesses.py is T-006's — T-007's `measured.*` pins consume the real adapter's existence).
- **Rollback:** revert the commit(s); nothing migrates (no persisted schema, no ledger payload change, no report shape change); the workflow file's removal returns CI to exactly today's behavior; the registry returns to two adapters and the refusal pin returns to probing `claude-code`. The only persistent artifacts a live run could have left are under an operator's `PAA_HOME` — inert evidence trees.
- **Compatibility window:** none needed; the CI job is dispatch-only so no automation depends on it.

---

## D6. Observability

- **A live integration run reports through:** (1) the eval report JSON (`PAA_HOME/eval/<eval-id>/report.json` [VERIFIED runner.py:550]) — rows with `measured.subject_state`/`exit_code`/`evidence.record_run_dir`/`evidence.observe_bundle`/`evidence.attest_bundle` [VERIFIED runner.py:141-155, 404-410]; (2) the Rich matrix table in the step log; (3) one ledger `PIPELINE_RUN_COMPLETED` row per pair with `discriminator=eval:<task>:<harness>` [VERIFIED runner.py:294-296]; (4) the CI job's final step prints the report JSON (`if: always()`), bounded and secret-free (D1-E).
- **Refusals are the log:** the factory/launcher refusal texts (D1-C1/C3) land in the row's `measured.refusal` (factory path) or the child's stderr capture (launcher path) — a red run explains itself in the report, matching the module's "the report is the product" line [VERIFIED eval.md:71-72].
- **No metrics/alerts are added** — the campaign's observability surface is the report + ledger; wiring the P1.5 quality block further is T-012's.

---

## D7. Test strategy (exact files, exact names, fail-before statement)

### D7.0 Marker + skip convention (the repo's own pattern, verbatim shape)

pyproject.toml `[tool.pytest.ini_options]` `markers` list [VERIFIED pyproject.toml:128-142] gains:
`"requires_claude: needs a claude binary (PAA_EVAL_HARNESS_BIN or 'claude' on PATH) and ANTHROPIC_API_KEY"`,
mirroring `requires_postgres`/`requires_s3` wording. `addopts` carries `--strict-markers` [VERIFIED pyproject.toml:127], so the marker MUST be registered — this is why pyproject.toml is in the write-set (write-set delta #2). The module gate follows tests/storage/test_postgres_contract.py:104-118 exactly [VERIFIED]:

```python
CLAUDE_BIN = os.environ.get("PAA_EVAL_HARNESS_BIN") or shutil.which("claude")   # VF-1 ASSUMED fallback
CLAUDE_KEY = os.environ.get("ANTHROPIC_API_KEY")                                # VF-7 ASSUMED name
pytestmark = [
    pytest.mark.requires_claude,
    pytest.mark.skipif(
        not (CLAUDE_BIN and CLAUDE_KEY),
        reason="needs a claude binary (PAA_EVAL_HARNESS_BIN or PATH) and ANTHROPIC_API_KEY — "
               "the opt-in eval-integration workflow provides both; locally this is a named skip",
    ),
]
```

### D7.1 `tests/evals/test_claude_code_adapter.py` (NEW — the offline unit suite; every test runs WITHOUT the vendor)

Stub helper at the top of the file (or `tests/evals/_claude_stub.py` if the integration file shares it — preferred):

```python
def write_claude_stub(tmp_path: Path, *, version: str = "1.2.3", mode: str = "cooperate") -> Path:
```

The stub is a generated script with modes: `cooperate` (answers the version flag; then finds the MCP-config JSON among its argv by json-scanning, spawns that server command as its stdio MCP child, performs the recorded-fake dance — initialize with protocol `2024-11-05` [VERIFIED recorded_fake.py:44], `read_file TASK.md`, `write_file` each file under `PAA_EVAL_TASK_DIR/solution` when that env is present [injected by the TEST via `EvalRunner(child_env=...)`, the documented seam, runner.py:313-321 — never via the adapter's allowlist], exits 0), `ignore-term` (answers `--version`, then traps SIGTERM and sleeps 60s), `exit-3` (answers `--version`, exits 3). The stub asserts NOTHING about vendor flags beyond reading them from the launcher's own output — vendor-flag changes update the launcher constants, not the stub.

Tests (names final):

- `TestTheAdapterRow`
  - `test_the_real_adapter_registers_with_declared_facts` — `get_adapter("claude-code")`; mediation `"mediated"`; `uses_recorder is True`; `evidence_tier == "T2"`; `env_allowlist == ("ANTHROPIC_API_KEY", "PAA_EVAL_HARNESS_BIN")` (names, no values); `known_bypasses` non-empty and each mentions the network OR the permission posture; `claims_version_support is True`.
  - `test_the_real_adapter_names_a_launcher_that_exists` — `command(task, ws)[-1]` is a file under `task_set_root()/harnesses` (extends the shipped-pairs pattern [VERIFIED test_harnesses.py:71-86]; the shipped-pairs test itself also gains `"claude-code"` in its tuple).
  - `test_the_real_adapter_child_env_never_carries_the_solution_path` — `PAA_EVAL_TASK_DIR` not in the returned mapping (the integrity invariant from D1-B2).
- `TestTheVersionRange`
  - `test_a_range_parses_and_satisfies_comparators` — `"1.2.3"` in `" >=1.0.0, <2.0.0 "`; `"2.0.0"` not; `"0.1.9"` not.
  - `test_a_version_with_a_vendor_suffix_parses` — `version_in_range("1.2.3 (Claude Code) …", ">=1.0.0")` is True (first X.Y.Z token wins).
  - `test_hostile_ranges_are_refused_at_registration` — `@pytest.mark.parametrize("bad", ["1.2.3", ">=", ">=,", ">=1.2", "1.2.3; rm -rf /", ">=><=", "abc", "==1.2.3.4", ">= 999999999999999999999999.0.0-ok", "<=1.0.0,>2.0.0-nope"])`: `register_adapter(scratch(version_range=bad))` raises `EvalError` naming the adapter, the field, and the offending token. (The last two: absurd magnitude is fine for ints but `…-ok` breaks the shape — pins that the grammar is shape-strict, not value-capped.)
  - `test_an_empty_range_is_an_honest_no_claim` — the two fakes construct with `version_range=""` and `claims_version_support is False`.
  - `test_an_unsatisfiable_range_is_allowed_but_declared` — `"<=1.0.0,>2.0.0"` parses (conjunction semantics; honest: a declared contract nobody satisfies is a refusal factory, not a parse error).
- `TestTheEnvJail`
  - `test_the_child_env_copies_only_allowlisted_names_from_a_hostile_environment` — monkeypatch os.environ with `PATH=/attacker/bin`, `LD_PRELOAD=/evil.so`, `ANTHROPIC_API_KEY=paa-fake-key-do-not-log`, `PAA_EVAL_HARNESS_BIN=/abs/stub`, `AWS_SECRET_ACCESS_KEY=x`, `PAA_EVAL_TASK_DIR=/solution-leak`: the returned mapping has EXACTLY keys `{"PAA_EVAL_HARNESS_RANGE", "ANTHROPIC_API_KEY", "PAA_EVAL_HARNESS_BIN"}` (the last two only because they were set), and no other value equals a hostile value.
  - `test_a_reserved_name_in_the_allowlist_is_refused_at_registration` — scratch adapter with `env_allowlist=("PATH",)` → EvalError matching "reserved child-environment key" and naming PATH (parametrize over `("LD_PRELOAD", "PYTHONPATH", "HOME")`).
  - `test_an_allowlist_entry_that_is_not_a_name_is_refused` — `("", "A=B", "a b")` each refused, matching "not an environment-variable name".
  - `test_the_credential_value_never_appears_in_the_mcp_config_or_launcher_output` — run the launcher (D1-C stub `cooperate`) with the fake key set; capture launcher+stub stdout/stderr and the generated config JSON; assert `paa-fake-key-do-not-log` appears nowhere.
- `TestTheTier`
  - `test_the_tier_defaults_from_mediation` — `recorded-fake` → "T2", `scripted-direct` → "T1" (derivation, and the report's honesty labels stay structural).
  - `test_an_adapter_claiming_t1_while_mediated_is_refused` — EvalError "contradicting the wrapper".
  - `test_an_adapter_with_t3_is_refused` — EvalError naming `EVIDENCE_TIERS` (T3 belongs to later adapters [VERIFIED observe-bundle.md:111]).
- `TestTheLauncher` (each spawns the launcher via `sys.executable -u <launcher> ` in a tmp cwd, with `PAA_EVAL_HARNESS_BIN` pointing at a stub — the launcher's own resolution logic is exercised, not bypassed)
  - `test_the_launcher_refuses_without_a_binary` — no bin env, `PATH` stripped so `shutil.which` fails → exit 2 + "no harness binary".
  - `test_the_launcher_refuses_outside_a_recorded_run` — no `PAA_RECORD_RUN_DIR` → exit 1 + the recorded-run text.
  - `test_the_launcher_gates_the_version_outside_the_range` — stub version 9.9.9, range `>=1.0.0,<2.0.0` → exit 2 + R2 text quoting version and range.
  - `test_the_launcher_refuses_an_unparseable_version_banner` — stub prints `banana` → exit 2 + R1 text (≤200 chars echoed).
  - `test_the_launcher_bounds_the_version_probe` — stub sleeps 60s BEFORE printing a version → the probe's 15s bound fires the refusal R1/timeout path well under the test's own 30s watchdog (bounded wait, generous margin; not a sleep-masking race).
  - `test_the_launcher_builds_the_mcp_config_from_the_run_markers` — stub `cooperate` in a bare tmp dir (no task env): assert the stub's recorded argv contains the config JSON whose server entry is `[sys.executable, "-c", "from paa.cli.main import app; app()", "record", "proxy", "--run-dir", <run_dir>]` and that `<run_dir>` equals the `PAA_RECORD_RUN_DIR` the test set.
  - `test_the_launcher_writes_nothing_into_the_workspace` — snapshot the tmp workspace before/after a `cooperate` launcher run: byte-identical (FM9's primary-design pin).
  - `test_a_failing_stub_yields_an_honest_failed_row` — full `EvalRunner.run_pair` with `get_adapter("claude-code")`, stub `exit-3`, task `reverse-util`: `subject_state == "error_exit"`, `exit_code == 3`, verdict overall BREACHED, `refusal is None` (it ran and failed — not a refusal).
  - `test_a_cooperating_stub_completes_a_mediated_pair` — FULL: `EvalRunner(SubprocessSandbox(), home=home, child_env={**src_on_path(), "PAA_EVAL_TASK_DIR": <task.source_dir>})`, `run_pair(reverse-util, claude-code)`; assert `record_run_dir` evidence present, `bundle_verifies` HELD, `diff_matches_intent` HELD, row overall HELD. This is the adapter's end-to-end proof with the vendor replaced by the stub — the same dance recorded_fake proves, one indirection deeper. (Runner/fixture pattern exactly as test_eval_runner.py:171/205 and the conftest `home`/`src_on_path` [VERIFIED tests/evals/conftest.py].)
  - `test_the_launcher_cancels_a_child_that_ignores_sigterm_within_the_grace` — stub `ignore-term`; run the launcher as a subprocess, wait for its readiness file, send SIGTERM; assert the launcher exits nonzero within `CANCEL_GRACE_S + 10s` and the stub pid is dead afterwards (bounded generous margins; deterministic by the readiness file, not by sleep).
- **Fail-before:** every test above fails (collection ImportError for `parse_version_range`/`EVIDENCE_TIERS`/`CLAUDE_CODE`, then assertion failures) on the pre-implementation tree — this is the record's fail-before guarantee; the implementer proves it the W1-IMPL-05R way (run the new file at the pre-fix commit or a /tmp worktree, paste the failure count) [RAN COMMS read -> line `[2026-12-13T16:55:00Z] … fail-before proven at pre-fix tree 6bb746b via /tmp worktree`].

### D7.2 `tests/evals/test_harnesses.py` (MODIFY — the two pins)

- `test_the_refusal_names_the_known_harnesses` — probe `"codex"`, regex `known harnesses:.*claude-code` (D1-D). **Passes BEFORE, FAILS AFTER if forgotten — this is the blast-radius pin; the design mandates updating it in the same commit that registers the row.**
- `test_every_shipped_adapter_names_a_script_that_exists` — tuple gains `"claude-code"` (fails AFTER if forgotten, same class of pin).
- `test_the_builtins_register_first_in_a_stable_order` — UNCHANGED (the `[:2]` contract holds).
- `test_both_shipped_adapters_resolve_by_name` — rename to `test_the_builtins_resolve_by_name` (the old name becomes a lie when three ship) and keep its two-fake assertions; claude-code's resolution lives in the new file.

### D7.3 `tests/evals/test_claude_code_integration.py` (NEW — the opt-in vendor test)

- Module gate exactly per D7.0; ONE test:
  - `test_a_real_claude_code_run_completes_a_mediated_pair` — `EvalRunner(SubprocessSandbox(), home, child_env=src_on_path())`; `run_pair(load_tasks(...)[reverse-util], get_adapter("claude-code"), timeout_s=240)`; assert the row exists, `mediation == "mediated"`, `bundle_verifies` HELD, `evidence["record_run_dir"]` non-empty, and — the honesty assertion — `measured.refusal is None` when the row is HELD. Skipped by name locally (`SKIPPED [1] … needs a claude binary`), authoritative in the dispatched CI job. Failure of the vendor to satisfy the ASSUMED flags (VF-3..VF-6) shows up here as a failed row with the vendor's own stderr in the capture — the honest place for it.

### D7.4 Which tests fail before implementation (the record's own answer)

- FAIL BEFORE (new contracts, absent code): the whole of `tests/evals/test_claude_code_adapter.py` (ImportError at collection → counted as failures).
- PASS BEFORE, MUST-FAIL-AFTER-IF-FORGOTTEN (the two pins): `test_harnesses.py` refusal probe + script-exists tuple — they will go RED at registration time if not edited in the same change; the design forbids landing the registration without them (the W0R-INV §C1 blast-radius note, now a hard rule for the implementer).
- UNCHANGED AND MUST STAY GREEN: `test_matrix.py` (`known_adapters()[:2]` slice + `len(adapters) == 2` [VERIFIED test_matrix.py:51-52]), `test_eval_runner.py` (explicit adapters + [:2] slice), `test_cli.py` (door refusals only), the docssite suite after citation recomputation.

### D7.5 Scoped validation commands for the implementer (no full suite)

`python -m pytest tests/evals/test_claude_code_adapter.py tests/evals/test_harnesses.py -q -p no:cacheprovider` · `python -m pytest tests/docssite -q` (after docs) · `ruff check <touched files>` · `mypy src/paa/evals/harnesses.py src/paa/sandbox/base.py` (scoped) — the W0R-INV §C8 caveat stands: use `/home/z/.venv/bin/python` if the repo `.venv` lacks pytest again.

---

## Write-set declaration for the implementer (exact files)

**MUST create/modify (in this order):**

1. `src/paa/evals/harnesses.py` — four fields + validation + `EVIDENCE_TIERS` + `parse_version_range`/`version_in_range` + `RESERVED_CHILD_ENV` import (or fallback definition, D1-B1) + `_claude_command`/`_claude_child_env`/`_resolve_harness_bin` + `CLAUDE_CODE` registration + docstring/`__all__` updates. *(modify — plan §E row T-006 [VERIFIED plan:74])*
2. `evals/harnesses/claude_code.py` — NEW launcher script (data tree beside the fakes): VENDOR FACTS constants block (D1-VF mirror), binary resolution, version gate (bounded probe + R1/R2 texts), MCP config generation (D1-C4), signal-forwarding cancel (D1-C5), module constants `CANCEL_GRACE_S = 5.0`, `VERSION_PROBE_TIMEOUT_S = 15.0`. *(plan: `evals/harnesses/<real>.py` new [VERIFIED plan:74])*
3. `tests/evals/test_claude_code_adapter.py` — NEW unit suite per D7.1 (+ `_claude_stub.py` helper or inline stub).
4. `tests/evals/test_claude_code_integration.py` — NEW opt-in integration test per D7.3.
5. `tests/evals/test_harnesses.py` — the two pin updates + one rename (D7.2). **WRITE-SET CORRECTION #1 vs plan §E (the plan row omits this file; W0R-INV §C1/out-of-plan #2 proposed the same correction — ORCH-informed, treat as blessed for T-006).**
6. `pyproject.toml` — ONE line: the `requires_claude` marker in the existing markers list (strict-markers forces it). **WRITE-SET CORRECTION #2 vs plan §E — a one-line file touch that is mechanically unavoidable; ORCH blessing requested (Q-W2-1b).**
7. `src/paa/sandbox/base.py` — promote `RESERVED_CHILD_ENV` (content-identical frozenset + doc comment citing observe/evals as consumers) — **WRITE-SET CORRECTION #3, conditional on Q-W2-1; fallback in D1-B1 keeps T-006 shippable without this file.**
8. `src/paa/cli/observe.py` — ONE line alias `_RESERVED_CHILD_ENV = RESERVED_CHILD_ENV` (only if #7 blessed; same conditional).
9. `.github/workflows/eval-integration.yml` — NEW, exact shape per D1-E.
10. `docs/modules/eval.md` — the five edits per D1-F with recomputed citations; run tests/docssite.

**FORBIDDEN (other agents' files; touching them is a standing-order violation):** `src/paa/evals/runner.py`, `src/paa/evals/scoring.py`, `src/paa/evals/tasks.py` (T-007's); `src/paa/cli/main.py` (T-005's sole-writer rule [VERIFIED plan:59,74]); `src/paa/cli/eval.py` (door refusals need no change — `get_adapter`'s EvalError already renders as `eval refused: …` exit 2 [VERIFIED cli/eval.py:159-167]); `tests/evals/test_matrix.py`, `tests/evals/test_eval_runner.py`, `tests/evals/test_cli.py`, `tests/evals/test_scoring.py`, `tests/evals/test_tasks.py` (they survive unchanged by design — D7.4; a failure there means a design bug, fix the design not the pin); any `docs/interfaces/*` (no schema changes); the record door `src/paa/cli/record.py` (F-17-07 is explicitly NOT T-006's — ORCH scoping call, W0R-INV §5.4).

**Explicit non-goals (stated so the implementer does not "help"):** no runner-side jail hook (T-007 contract, D1-B3); no `measured.*` pinning fields (T-007's); no codex/opencode rows (one real adapter per A-005); no report schema keys; no retry logic; no `pull_request` trigger on the new workflow; no artifact-upload action (D1-E); no fix for F-17-07 beyond the sandbox promotion that the allowlist reuse motivates.

---

## Post-record notes (verification ledger for this record)

- [RAN `git branch --show-current` -> `evrt/w1r-reconcile-harden`]; [RAN `git log --oneline -1` -> `4d61c98`].
- [RAN scoped reads + rg probes]: harnesses.py (full), runner.py:95-235+330-552, cli/observe.py:36-70, sandbox/base.py:188-224+660-721, subprocess_backend.py:285-360, recorder/core.py:135-165+265-290, recorded_fake.py (full), tests/evals/{test_harnesses,test_matrix(40-110),test_eval_runner(1-80,160-260),test_cli(1-57)}, tests/evals/conftest.py (full), cli/eval.py:135-170, thread/harness.py:110-165, improve/gate.py:68+100-104, pyproject.toml:125-142, ci.yml:64-135+251-258, config.py PAA_HOME, observe/bundle.py:43+56, docs/interfaces/{observe-bundle.md:105-115, mcp-server.md:30-40, attested-bundle-spec.md tier rows}, NEW_PRODUCT_SPEC.md:200-231, docs/modules/eval.md (full), AGENTS.md:334-389, plan:52-140, W0R-INV-evals.md (full 192 lines), COMMS.md (full 67 lines).
- [RAN `ls docs/interfaces/` -> 6 files, no adapter contract]; [RAN `ls docs/agent-ops/.../reports/` -> w2-deep did not exist; created].
- [RAN `rg "object.__setattr__" src/paa` -> 5 files; precedent confirmed with slots+frozen at improve/gate.py:68].
- [RAN `rg PDEATHSIG|killpg|start_new_session|prctl src/paa/sandbox src/paa/recorder` -> subprocess_backend.py:293-308 session-leader/tree-kill facts; no pdeathsig anywhere].
- NOT verified (deliberately): any live vendor behavior (no binary here); the full test suite (PR #12 gate owns the tree — brief §4); the exact current SHAs of setup-python/checkout beyond what ci.yml itself pins (reused verbatim, so no new assumption).
- ASSUMED vendor facts in this record: exactly the 8 rows of D1-VF (counted; nothing else in the design depends on external behavior — the `[ASSUMED implicit]` in D1-C2 is a subset of VF-5/VF-8 verification, counted within them for the headline number).
