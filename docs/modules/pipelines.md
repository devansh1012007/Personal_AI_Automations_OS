# Module: The pipeline platform (`src/paa/pipelines/`)

## Module identity

- **Name:** pipelines — the pipeline platform: declarations, host, journal, registry, conformance, distribution (C8.6), the hosted economy (C9.1) and the authoring kit (C9.5)
- **Path:** `src/paa/pipelines/`
- **Main responsibility:** The vocabulary every structured run speaks (SPEC 2's pipeline platform, `docs/plans/archive/2026-11-21-pipeline-platform-spec.md`): a closed declaration contract (ADR-0052), a capability-granting host and facade, a ledger-backed call journal with replay (ADR-0050), a registry of what exists, a six-check conformance standard, the `pipeline` package kind installed from local dirs, pinned git URLs, signed `.paapkg` files and hub listings through the marketplace's five gates (C8.6) — and, since C9.1 lifted the spec's P5 gate by operator order, the hosted half: a publish flow that builds and signs packages into a hub, and hub-source installs that read them back through the same stages; and — since C9.5, the spec's P7 — the authoring kit: `paa pipeline new` scaffolds the four files a new pipeline starts from, proven through the closed parser before success is reported ([`authoring.md`](authoring.md) carries the kit, its worked examples and the protocol compatibility matrix).
- **Architectural layer:** Core / orchestration vocabulary
- **Entrypoints:** `PipelineRegistry.default()` and `select()` (`pipelines/registry.py:427`, `pipelines/registry.py:550`); `declaration_from_manifest()` (`pipelines/registry.py:240`); `SandboxedPipelineRunner` (`pipelines/sandboxed.py:171`); `plan_declared_effects()` (`pipelines/effects_declare.py:286`); `install_pipeline_package()` (`pipelines/packages.py:1509`); `publish_pipeline_package()` (`pipelines/publish.py:309`); the CLI doors `paa pipeline …` (`cli/pipeline.py:48`), `paa pipeline install` (`src/paa/cli/main.py:1875`) and `paa pipeline publish` (`cli/main.py:2025`), `paa pipeline test` (`cli/main.py:2083`) and `paa pipeline new` (`src/paa/cli/pipeline.py:825`)
- **Public interfaces:** `PipelineDeclaration`, `ParamSpec`, `SlotDeclaration`, `declaration_for` (`slots.py`); `Capability`, `CapabilitySet`, `compute_grants`, `Pipeline`, `CapabilityFacade`, `PipelineResult`, `RunLimits`, `PipelineTask` (`base.py`); `BuiltinPipelineFacade` (`builtin.py`); `SubRunComposer`, `ManagerPipeline`, `run_composition` (`compose.py`); `CallJournal`, `fingerprint`, `read_call_journal` (`journal.py`); `ReplayView`, `ReplayAction` (`replay.py`); `Overlay`, `load_overlay`, `tightened_limits` (`overlay.py`); `PipelineRegistry`, `RegisteredPipeline`, `LocalManifestError` (`registry.py`); `ConformanceCheck`, `ConformanceReport`, `CHECK_NAMES`, `installed_conformance`, `every_builtin_conformance` (`conformance.py`); `SandboxedPipelineRunner`, `PIPELINE_ENTRYPOINT`, `ENTRYPOINT_METHOD` (`sandboxed.py`); `plan_declared_effects`, `parse_declared_effects`, `validate_against_jail`, `mint_declared_effect`, `DeclaredEffect`, `DeclaredEffectRefused`, `MAX_DECLARE_ENTRIES`, `DECLARE_METHOD` (`effects_declare.py`); `PipelinePackageInstaller`, `CapabilityReview`, `ReviewApprover`, `render_review`, `terminal_review_approver`, `refuse_review`, `install_pipeline_package`, `compatibility_refusal`, `registry_for_hub` (`packages.py`); `PublishReport`, `PipelinePublishError`, `load_or_generate_publisher_key`, `publish_pipeline_package` (`publish.py`); `SCAFFOLD_FILES`, `ScaffoldError`, `ScaffoldReport`, `scaffold_pipeline` (`scaffold.py`); `RpcPipelineHost` (`rpc_host.py`)
- **Other modules that depend on it:** `agents/orchestrator.py`, `chat/` (loop, service, extensions), `coder/pipeline.py`, `improve/pipeline.py`, `observe/pipeline.py`, `mcp/` (protocol, server, host), `tui/chat/`, and the CLI (`cli/pipeline.py`, `cli/main.py`, `cli/improve.py`, `cli/observe.py`)

## Purpose and responsibilities

A pipeline is a *declared, journalled, replayable* way to structure a run. The
declaration is a closed TOML contract (`pipeline.toml`, ADR-0052): identity,
`run` facts (`resume`, the external-harness shape), an `evidence` tier, a
`capabilities` ask, `limits`, typed `params` and slot wiring. The host is the
capability authority: a pipeline runs only with the grants its mandate
allows (`compute_grants`, `pipelines/base.py:259`), and a foreign ask is
refused by name — never scored, never auto-approved.

Three rules the module holds at all costs:

1. **The journal is the pipeline's memory, and it is ledger-before-effect.**
   Every capability call is PROPOSED before the effect and COMPLETED/FAILED
   after (`CallJournal`, `pipelines/journal.py:201`); a crash between them
   leaves the unknown outcome the D-6 rule refuses to auto-repeat
   (`OutcomeUnknownError`, `pipelines/base.py:198`).
2. **Replay never re-executes what it can serve, and never resyncs what
   diverged** (ADR-0050). `ReplayView` (`pipelines/replay.py:120`) reads the
   record; a changed call halts the run with `PIPELINE_RUN_DIVERGED`, and the
   host never resyncs.
3. **No gate is ever model-decided** (SPEC 2 §9). Selection is explicit and
   mandate-scoped (`pipelines/registry.py:550`); overlays tighten only
   (`pipelines/overlay.py:352`); and the distribution flow's capability
   review is a recorded human decision (`pipelines/packages.py:334`), never a
   model's.

## Internal implementation

### `pipelines/slots.py` — the declaration and the builtins' asks
`PipelineDeclaration` (`pipelines/slots.py:86`) is the closed vocabulary;
the seven in-process builtins declare through it — plan-execute-critique
(`:203`), chat (`:240`), coder (`:286`), observe (`:335`), improve (`:378`,
the C8.1 ask: `commit` and nothing else) and manager (`:422`). The seventh
is P6's last adapter: `builtin.mcp-host` (`:460`, W9-C9.4) — the
externally-driven MCP session, whose declaration states the two facts that
separate every external-harness adapter from the in-process six:
`resume = "none"` (spec §6 — the host refuses to mark such a run
recoverable) and `evidence_tier = "T2"`, the mediated-calls tier, with the
capability ask restating the six tools' own `TOOL_MANIFEST` union (derived
in `mcp/host.py`, so it cannot drift); the session's own shape is
documented in [`interfaces/mcp-server.md`](../interfaces/mcp-server.md).
Slot refs declare the interface they satisfy (`CONTEXT_PROVIDER_INTERFACE`,
`:156`) and a bad ref is refused at load, not at call time.

### `pipelines/base.py` — capabilities, grants, the pipeline and facade protocols
The `Capability` enum (`pipelines/base.py:101`) is the closed ask vocabulary;
`CapabilitySet`/`CapabilityToken` (:229, :215) are what a facade hands a
pipeline; `Pipeline` (`:423`) and `CapabilityFacade` (:451) are the two
sides of every execution. `PipelineStatus` (`:318`) is the terminal
vocabulary — the frozen child-facing three (`completed`/`failed`/
`needs_human`, ADR-0055 §5) plus one host-minted member,
`not_implemented`, the honest non-success for a delegation that was
recorded but never executed (#106): a child may never emit it — the
child-facing doors pin their accepted set as a literal, never derived
from the enum, so a host-only word cannot silently widen the freeze
(ADR-0055's amendment).

### `pipelines/builtin.py` — the in-process host
`BuiltinPipelineFacade` (`pipelines/builtin.py:308`) grants, journals and
gates for the in-process builtins; `BuiltinPlanExecuteCritique` (`:570`) is
the reference pipeline the RFC's core loop runs.

### `pipelines/compose.py` — sub-runs and the manager (C8.2)
`SubRunComposer` (`pipelines/compose.py:363`) drives child runs with halved
budgets (`halve_budget`, `:274`) under a composition host whose grants never
exceed the parent's; `ManagerPipeline` (`:645`) is the delegating built-in
whose aggregate counts the four child statuses — a composition bearing a
recorded-not-executed child (`not_implemented`) is never `completed`
(#106). The manager's delegations run concurrently (#405): one task per
delegation, launched in the operator's order under
`MAX_DELEGATION_CONCURRENCY` in-flight slots, with `run_child` untouched —
its guards, wallet halving and seq assignment are synchronous up to the first
`await`, so each child's grant is the grant the sequential loop computed; a
refused delegation drains its in-flight siblings to their journalled
outcomes and then propagates its control error to the root.

### `pipelines/journal.py` — the call journal
`CallJournal` (`pipelines/journal.py:201`) writes the `PIPELINE_RUN_*` /
`PIPELINE_CALL_*` rows on one run lineage; `fingerprint` (`:149`) is the
SHA-256 over `{method, params}` that makes a call's identity; the fold
(`fold_call_journal`, `:494`; `read_call_journal`, `:586`) is what recovery
and `paa pipeline trace` read. Params ride the PROPOSED row as fingerprint +
shape + digest — never as raw text.

### `pipelines/replay.py` — the decision table
`ReplayView` (`pipelines/replay.py:120`) answers `serve_or_execute`
(`:208`) per call: SERVE the recorded result, DIVERGE (halt, never resync),
OUTCOME-UNKNOWN (refuse to auto-repeat a mutating call), or FAIL (the
recorded failure stands).

### `pipelines/overlay.py` — tighten-only overlays
An `Overlay` (`pipelines/overlay.py:103`) may narrow params, slots,
capabilities and limits; a widening attempt is refused at load
(`WideningOverlayError`, `:91`).

### `pipelines/registry.py` — what exists, and at what trust
`PipelineRegistry` (`pipelines/registry.py:402`) merges three sources:
builtins (trust `builtin`), the operator's flat `PAA_HOME/pipelines/<name>/`
manifests (trust `local`, listed but not runnable — running an
out-of-process declaration is the RPC transport's, `pipelines/rpc_host.py`), and the installer's
`installed/<name>/<version>/` stagings (trust `installed`, **runnable** —
`_scan_installed`, `pipelines/registry.py:561`). Staging *is* registration.
`declaration_from_manifest` (`:240`) is the one closed parser all three
layouts and the package flow share; off-contract manifests are named in
`local_errors`, never silently dropped. Since #411 so is a local manifest's
truthy ask for a capability the in-process facade does not serve
(`BuiltinPipelineFacade.SERVED_CAPABILITIES`): a falsy ask (`recall = false`,
`sub_run = []`) is not an ask, and an installed package keeps such an ask for
the RPC transport.

### `pipelines/conformance.py` — the six-check standard
`CHECK_NAMES` (`pipelines/conformance.py:80`): double-run call-sequence
equality, divergence halt, unknown-outcome never auto-repeats, cancel within
grace, budget exhaustion, no secrets in journal. Each vocabulary instantiates
the checks in its own terms and may mark a check `n/a` with a pointer to
where the property is pinned — a masked green is the thing the standard
exists to stop. `every_builtin_conformance` (`:3164`) is the CI entry.
`installed_conformance` (`:2856`) drives the six checks through the sandboxed
adapter against an installed package's own bytes; its no-secrets row states
the honest split — the goal rides the args file and the PROPOSED fingerprint,
never a host-written payload text, while the child's own answer rides the
recorded result ADR-0050 serves back. The external-harness adapters
instantiate the same six in their own vocabulary: `observe_conformance`
drives the bundle writer, and `mcp_host_conformance` (`:1827`, W9-C9.4)
drives the UNCHANGED MCP server in-process over its own framing — four
checks real (the deterministic `mcp.session` call, the classified transport
death, the between-frames cancel, the no-secrets scan with the server's own
`args_sha256` as the positive control), two honest `n/a` (no replay exists
to diverge — `resume="none"` by declaration — and no budget exists at the
session layer to exhaust; the binding disciplines are the server's per-call
policy gate and caps).

### `pipelines/sandboxed.py` — the loading contract, pinned
**Installed code is never imported into this process.** The gates clear
*bytes*; those bytes execute as a sandboxed subprocess speaking the
`--paa-args` JSON-in / JSON-on-stdout contract (`PIPELINE_ENTRYPOINT`,
`pipelines/sandboxed.py:109`; `ENTRYPOINT_METHOD`, `:115`).
`SandboxedPipelineRunner` (`:171`) drives one run per journal: replay check,
PROPOSED, sandboxed execution (`_execute`, `:364`), classified outcome.

**The declared-effects door (P-104).** The child's result may carry an
optional `effects` list — `{path, action: "created"|"modified"}`
declarations for workspace files it wrote. The runner validates the whole
list *before* the completion row is written (through the shared validator
below) and mints every effect itself — the child never supplies ids or
owners; the first effect rides the entrypoint completion row (`:341`), each
further one rides its own journalled `effects_declare` row (the effect id is
deterministic from `(lineage, seq)`, so one row carries one effect). Any
violation refuses the whole declare: one `call_failed` row whose reason
names the category (never the declared path), zero effect rows, a failed
run. The runner's `workspace` constructor parameter is what makes the door
honest: the historical default runs on an ephemeral scratch directory that
is deleted before the door executes — an effect jailed there could never be
compensated against any operator-named `--workspace` — so a declare on the
default refuses by name, and a caller that names a real jail gets
compensable effects. The recorded result shape is unchanged
(`{status, summary, metrics}`; the effects ride the row's `effect` field,
never `result_json`).

The honest gap — an installed pipeline cannot call `ctx.think` in v1, because a
subprocess holds no facade tokens — is the RPC transport's territory
(`pipelines/rpc_host.py`, which carries tokens out-of-band), exactly
where the spec's P5 placed executable package loading.

### `pipelines/effects_declare.py` — the declared-effects validator, one door both transports import
`plan_declared_effects` (`pipelines/effects_declare.py:286`) is the single
path from a child's declaration to a minted effect, so the two transports
cannot drift into a jail that holds on one wire and not the other. Parsing
(`parse_declared_effects`, `:157`) is shape-strict and bounded: exactly
`{path, action}`, the closed action vocabulary (`created` → `file_write`
with a `remove` compensation; `modified` → `irreversible`, because the host
holds no prior bytes in v1 — the capture handshake is the listed follow-up),
the 64-entry bound (`MAX_DECLARE_ENTRIES`, `:95`), and the
CompensationSpec-grade path rules (bounded, workspace-relative, posix,
no NUL, no traversal). The jail half (`validate_against_jail`, `:228`)
uses the same containment the rollback executor will apply later —
`resolve_workspace` + `assert_inside_workspace`, both sides resolved, so an
in-jail symlink collapsing outside refuses. A refusal is a
`DeclaredEffectRefused` (`:112`): the whole declare goes, the reason names
the *category* and never echoes the declared path, and the class rides the
frozen `-32007` invalid-params wire code — no new wire vocabulary.
`mint_declared_effect` (`:270`) is the only mint, and it mints through
`EffectSpec.for_call` — host-minted ids and owners, by construction.

**The two-layer truth (stated, not papered over).** The declare door covers
only declarations the host actually saw. A host that dies between the
declared mutation and the declare's arrival leaves the effects unrecorded —
the re-drive is refused by D-6 before the child ever runs again, so nothing
new is declared, and the coarse workspace-manifest comparison layer is the
backstop that still sees that drift. The door also trusts the child about
*what it did* (a false `created` claim on a pre-existing in-jail file would
record a remove compensation) while never trusting it about *where it may
point* — the jail is enforced, the claim is not; the manifest layer is the
cross-check.

### `pipelines/rpc_host.py` — the streaming step protocol (C9.3, P3)
`RpcPipelineHost` (`pipelines/rpc_host.py:1159`) is the third transport: a
child process speaking **`paa-pipeline/1`** — NDJSON JSON-RPC 2.0 over the
child's stdin/stdout on the shared framing kit (`paa/mcp/protocol.py`, the
same kit ACP rides), the capability **token** delivered out-of-band via an
environment variable, stderr drained continuously into the run transcript.
The host side owns the rules the protocol demands: the declared
version-range check at `pipeline.initialize` (a range excluding the facade
version is refused, named), budget enforcement (`-32001` — counters move
*after* the token check, so an ungranted call never consumes budget), the
token check (`-32006` — the host never issues tokens for ungranted
capabilities), divergence on resume (`-32004` — a call sequence that stops
matching the journal halts the run, mirroring the in-process facade), and
cancel's grace-then-process-tree-kill. The protocol version itself is
`PIPELINE_PROTOCOL` (`pipelines/base.py:97`), **frozen at `paa-pipeline/1`**
by ADR-0055 under the spec's own three-users rule — the in-process facade,
the C8.6 sandboxed runner, and this RPC host all speak it; additive-only
within the major from here.

**The declared-effects wire method (P-104, additive per ADR-0055 §2 —
"new methods may be added").** `ctx.effects.declare`
(`pipelines/rpc_host.py:805`) is a journalled call with its own seq: the
child declares `{"effects": [{path, action}]}`, the host validates the
whole declare through the shared validator against *its* workspace jail,
mints the effect itself, and rides it on the declare row's own completion
(`_execute_declare`, `:2458`) — the declare call *is* the owner, so the
journal's owner-must-be-call invariant holds trivially. v1 carries one
declared effect per declare call (the seq stream is the child's; a run
declaring K effects pipelines K declare calls) — a larger list refuses the
whole call by name. The child SDK mirrors the method
(`src/paa_pipeline/client.py:190`), and its final-result fold passes an
`effects` field through verbatim (`src/paa_pipeline/client.py:234`) — but the
`pipeline.run` *reply* stays effect-free, enforced rather than assumed: a
reply carrying declared effects fails the run with a reason naming the
declare method, because silently folding them away is the pre-P-104 bug
this door exists to fix. A child that never declares behaves exactly as
today; a host at 1.x serving a child that ignores the new method is the
ADR's own tolerance rule.

**Reshaped RPC surface status (spec §6.2–§6.4, #295): fail-closed / not wired
in production.** The reshaped methods (`ctx.call_agent`, `ctx.gate`,
`ctx.policy.check`) are implemented on `RpcPipelineHost`, which accepts
`token_verifier: TokenVerifier | None = None` (`pipelines/rpc_host.py:1189`).
When no verifier is configured, `_verify_bearer`
(`pipelines/rpc_host.py:2183-2198`) fails closed with
`TokenAuthUnavailableError` (`-32019`). Today `RpcPipelineHost` has no
production construction site in `src/paa/` (CLI/runtime run-door wiring is
deferred), and `TokenLedger` (`pipelines/run_tokens.py:174`) — the sole
`TokenVerifier` implementation — is only imported by the marketplace
specialist runtime. Readers and integrators should **not** expect the reshaped
methods to succeed in the shipped CLI/runtime without an explicit host
construction passing a `TokenVerifier` (e.g. a per-process `TokenLedger`,
including run-end revocation).

The child side ships as a **second package**: `paa_pipeline`
(`src/paa_pipeline/`, ~645 lines) — an async client, a `ctx` object
exposing the facade method names as journaled calls carrying `{seq,
token}`, and determinism helpers. It imports **nothing** from `paa`: the
child side of a wire protocol must stay dependency-light, and the SDK pins
the same `paa-pipeline/1` string independently (held equal by test — it
cannot import the constant, so the test is the weld).

**The language proof (P3.4):** `examples/shell-pipeline/pipeline.sh`
(115 lines of POSIX shell, no SDK) speaks the protocol from the doc alone —
fixed-shape JSON via printf/awk (the header comment states the honest
boundary: the protocol's fixed shapes, not general JSON), initialize →
run → one ctx call → final result. A test drives it through the RPC host
(skip-if-no-bash) — proof the protocol is a protocol, not a Python API.

### `pipelines/conformance.py` — the `paa pipeline test` door
The named-conformance map `NAMED_CONFORMANCE_RUNNERS`
(`pipelines/conformance.py:2318`) is THE contract every caller resolves a
pipeline name through — the Loop Console and the CLI door both; a pipeline
registered without a runner earns `no_runner_report`
(`:2830`) — RED, never missing. `run_named_conformance` (`:2317`) drives
one name on a caller-provided throwaway ledger; `paa pipeline test
<name|all>` renders the standard's own `render_reports` and exits 0/1.
The door drives the in-process runners; the sandboxed and RPC transports
are exercised by their own suites — stated in the help, not implied.

### `pipelines/packages.py` — the install flow (C8.6, the P5-lite)
One install action, one fresh lineage, six stages
(`PipelinePackageInstaller.install`, `pipelines/packages.py:1040`):

### `pipelines/packages.py` — the install flow (C8.6's P5-lite, C9.1's hub)
One install action, one fresh lineage, seven stages
(`PipelinePackageInstaller.install`, `pipelines/packages.py:1040`):

1. **source** — a local directory, a `git+<scheme>://` URL at a *pinned* ref
   (a commit SHA or a tag; a moving branch is refused after the clone,
   before any byte is read — `_resolve_git`, `:557`), a signed `.paapkg`
   unpacked through the hardened loader, or — since C9.1 — a **hub**
   listing (`hub:<name>[@<version>]` with `--hub <dir-or-url>`;
   `_resolve_hub_source`, `:760`). Host-side git runs with literal
   argv, an allowlisted environment and a wall budget (`_run_git`,
   `:503`). The hub resolves the version FIRST — newest satisfiable,
   the index entry's own `requires_paa` restatement the first filter,
   refusing on ambiguity by naming the candidates — then fetches
   through the registry client (`registry_for_hub`, `:713`: a
   `LocalDirectoryRegistry` directory or an `HttpRegistry` URL, both
   untrusted) and checks the entry's vouch before any gate is asked
   to trust a byte: `verify()` against the entry's `(publisher_key,
   signature)` first, then the manifest's own restatement — a key
   cannot sign the claim about itself, so a package may restate one
   publisher while another key's signature authenticates its bytes,
   and the install refuses rather than pick which to believe. Every
   vouch branch is the operator's `--allow-unverified` to override.
2. **declaration** — `pipeline.toml` parsed by the same closed contract
   (`declaration_from_manifest`), plus the `pipeline.py` entrypoint it pins.
3. **compatibility** — the manifest's `requires_paa` range against the
   RUNNING version (`compatibility_refusal`, `:1606`; one comparison,
   shared with the publish flow): a package that excludes this runtime
   refuses pre-gates, named. The signed manifest is the copy the
   install refuses against — a hub's index may claim anything.
4. **the five gates** — the marketplace installer, unmodified in its order
   (signature, content hash, AST scan, permissions, smoke test). An unsigned
   local/git source installs only on the operator's explicit
   `--allow-unverified` opt-in.
5. **conformance** — the six-check standard against the gated bytes; a RED
   report refuses the install *after* the gates, unregistering their
   marketplace row so the zero-trace rule is the whole flow's.
6. **capability review** — the C8.1 human-gate pattern: a deterministic
   `CapabilityReview` artifact (`pipelines/packages.py:246`) listing the
   declaration's ask, the conformance verdict and the content hash; a human
   approves or refuses through the `ReviewApprover` seam. An unwired seam
   refuses (`refuse_review`, `:285`); the rendered review states the v1
   limit honestly — the ask is recorded, not minted (`render_review`,
   `:301`).
7. **stage** — the gated bytes (and the review artifact,
   `REVIEW_ARTIFACT_NAME`, `:153`) land under
   `PAA_HOME/pipelines/installed/<name>/<version>/` (`_stage`, `:1434`),
   which is what makes the registry row appear.

A refusal at any stage leaves zero trace by construction: no marketplace
row, no staged files, no registry row — only the `PIPELINE_PACKAGE_REFUSED`
event that says it was tried. The two events (`PIPELINE_PACKAGE_INSTALLED` /
`PIPELINE_PACKAGE_REFUSED`, `core/types.py:419`) ride their own fresh
lineage, carry `v: 1` payloads, and ship with goldens and replay/recovery
coverage (ADR-0046; `tests/ledger/test_pipeline_package_events.py`).

### `pipelines/scaffold.py` — the authoring kit (C9.5, the spec's P7)
`scaffold_pipeline` (`pipelines/scaffold.py:501`) renders the four files a
new pipeline starts from — manifest, entrypoint, README, test skeleton
(`SCAFFOLD_FILES`, `:76`) — into `PAA_HOME/pipelines/<name>/` (the
registry's local dir, so the row is listable the moment it lands) or an
operator's `--path`. The parse-back lock (`:549`): the manifest just
written is parsed back through the same closed parser before success is
reported, so a scaffold is never born broken. Every refusal is a named
`ScaffoldError` (`:98`) before any byte is written: an unscaffoldable
name, the reserved `installed`, a taken target, a `--force` facing a
foreign or unparseable manifest. The kit never runs what it writes —
that is the install door's, behind the gates. The worked examples
(`examples/tdd-loop/`, `examples/tree-of-thought/`), the protocol
compatibility matrix and the v1 boundaries (no TypeScript SDK — the
spec's own P7 list carries one; `paa pipeline test` arrives with the RPC
transport) are documented in [`authoring.md`](authoring.md).

## The one-call doors and the CLI

`install_pipeline_package` (`pipelines/packages.py:1509`) is the single
driver — the CLI's door and the tests' door are the same function, so both
leave identical rows and identical staging. The terminal surface is
`paa pipeline install <dir|git-url> [--ref <sha|tag>] [--allow-unverified]`
(`src/paa/cli/main.py:1875`): the five gates run, conformance runs, and the capability
review is a prompt a human answers (`terminal_review_approver`,
`pipelines/packages.py:291`; a walk-away is a refusal, not an error). Exit
codes follow the skills door's contract: 0 installed, 1 refused (the stage
named), 2 usage. The authoring door rides the same contract:
`paa pipeline new <name> [--path <dir>] [--force]` (`src/paa/cli/pipeline.py:825`)
exits 0 with the receipt (the four files, the next steps, each a real
door) or 1 with the refusal's named reason.

`install_pipeline_package` (`pipelines/packages.py:1509`) is the single
install driver — the CLI's door and the tests' door are the same function,
so both leave identical rows and identical staging. `publish_pipeline_package`
(`pipelines/publish.py:309`) is the single publish driver, and it touches no
ledger and no database at all: publishing is a host-side operator action
(the C7.2 host-git precedent), so a refusal leaves only the report it came
back on.

The terminal surfaces are `paa pipeline install <dir|git-url|.paapkg|hub:name>
[--ref] [--hub <dir-or-url>] [--allow-unverified]` (`src/paa/cli/main.py:1875`) and
`paa pipeline publish <dir-or-installed-name> [--version] [--hub <dir>]
[--key <path>] [--allow-unverified]` (`cli/main.py:2025`). The install door
runs the five gates, the conformance standard and the capability-review
prompt (`terminal_review_approver`, `pipelines/packages.py:334`; a walk-away
is a refusal, not an error). The publish door builds and signs the package,
writes it through `LocalDirectoryRegistry.publish`, surfaces the first-use
publisher-key notice, and names the install command for the next hop. Exit
codes follow the skills door's contract on both verbs: 0 installed/published,
1 refused (the reason named), 2 usage.

## The hosted economy (C9.1): the loop, end to end

The spec parked the hosted marketplace behind "Do not start it without a
real author asking" (`docs/plans/archive/2026-11-21-pipeline-platform-spec.md:431`);
the W9 operator order ("make market place and everything that was
deferred") lifted the gate — the operator is the author asking. What the
order bought:

- **Publish** (`pipelines/publish.py`): a directory or an *installed*
  pipeline's staged bytes (minus the local review artifact) become a
  `pipeline`-kind `.paapkg` — the declaration parsed by the same closed
  contract, the manifest built by the same `_build_manifest`
  (`pipelines/packages.py:1721`), carrying `requires_paa` and `protocol`
  inside `signing_bytes` so the signed manifest is the copy an install
  refuses against. Publisher keys live under `PAA_HOME/keys`
  (`load_or_generate_publisher_key`, `pipelines/publish.py:190`; mode 0600,
  generated on first use, private half never travels). The compatibility
  floor is checked against the running version before anything is written;
  an unsigned publish refuses unless `--allow-unverified` (the install
  escape hatch's flag and meaning, mirrored); a remote hub URL refuses
  (there is no upload protocol — its own row).
- **Hub install**: `hub:<name>[@<version>] --hub <dir-or-url>` rides the
  seven stages above unmodified; the registry client is the only new
  dependency, and it is read as untrusted input (version resolution, the
  vouch check, the fetch, and every refusal are the flow's own words —
  bounded and quoted where the hub's data is named). The flow never
  writes a hub back: only the publish door does, so an install cannot
  turn a read into a redistribution.
- **The loop economy**, pinned end-to-end by test
  (`TestTheLoopEconomy`, `tests/pipelines/test_packages.py`): install
  (local dir) → fork (the C8.5 pattern — staged bytes copied to a personal
  location and changed) → publish the fork signed → install it on a CLEAN
  `PAA_HOME` from that hub with no opt-in (the vouch verifies pre-gates,
  all five gates green, `signature_state` `valid` under the trusted
  publisher key) → run. What comes back answers in the fork's own voice.

## Inputs and outputs

| Operation | Input | Output | Side effects |
|---|---|---|---|
| `PipelineRegistry.default()` | `PAA_HOME` | registry rows (builtin + local + installed) | none (read at construction) |
| `declaration_from_manifest(path)` | a `pipeline.toml` | `PipelineDeclaration` | none |
| `SandboxedPipelineRunner.run(goal)` | staged dir, declaration, journal, sandbox | `PipelineResult` | `PIPELINE_RUN_*`/`CALL_*` rows; one sandboxed child |
| `install_pipeline_package(source, …)` | local dir / pinned git URL / `.paapkg` / `hub:<name>` + `--hub` | `PipelineInstallReport` | gates' marketplace row (unregistered on later refusal), staged bytes, `PIPELINE_PACKAGE_*` event |
| `publish_pipeline_package(source, hub, …)` | a directory or an installed name | `PublishReport` | hub `.paapkg` + index entry (only when every check passed; no ledger events) |
| `installed_conformance(…)` | staged bytes, declaration, sandbox | `ConformanceReport` | six real runs on their own lineages |
| `scaffold_pipeline(name, parent, force)` | a name, a parent dir | `ScaffoldReport` | four files under `parent/name`, nothing else |

## Failure behavior

- Off-contract declaration (unknown section, undeclarable capability, bad
  `run.resume`) → `LocalManifestError` / a `declaration`-stage refusal,
  before any gate runs.
- A `requires_paa` range that excludes the running version (or does not
  parse) → a `compatibility`-stage refusal pre-gates — on both ends of the
  economy: the publish flow refuses to write the package, the install flow
  refuses to stage it.
- Unpinned or moving git ref, unresolvable ref, non-URL → `source`-stage
  refusal; the clone's words are never logged or raised.
- A hub that cannot be opened or searched, holds no such package, is
  ambiguous about `(name, version)`, serves a package whose signature does
  not verify under the entry's publisher key, or serves bytes whose
  restatement disagrees with the entry → `source`-stage refusal, the
  project's own words, bounded where the hub's data is quoted; zero trace.
- Unsigned source without the opt-in, invalid signature, tampered payload,
  AST-blocked code, ungranted permission, failed smoke → the refusing gate's
  name, zero trace.
- RED conformance report or a refusing human → refusal *after* the gates,
  with the gates' marketplace row unregistered again.
- A publish refusal (unreadable key, insecure fallback without the opt-in,
  off-contract source, unknown installed name, remote hub URL) → the reason
  on the report, the hub left exactly as it was.
- Cancelled run → the call row closes `FAILED('cancelled')` before the
  `CancelledError` propagates; exhausted containment clock → a `FAILED` run
  by rule, never a crash.
- A declared effect that fails validation — malformed entry, over-bound
  list or path, duplicate path, a path that escapes the workspace jail
  (in-jail symlink collapsing outside included) → the WHOLE declare
  refuses: one `call_failed` row whose reason names the category (never
  the declared path), zero effect rows, a failed run result naming the
  reason. Over RPC the same refusal answers the frozen `-32007` wire
  error; a `pipeline.run` reply that carries declared effects fails the
  run with the reason naming `ctx.effects.declare`.

## Known gaps

- An installed pipeline cannot call facade capabilities (`ctx.think` et
  al.) through the sandboxed adapter in v1 — it has no token path. The RPC
  host (`pipelines/rpc_host.py`) is the token-carrying transport; wiring
  the installed-package runner onto it is the follow-on, stated in the
  review artifact so no human approves a silent no-op.
- The declared-effects door does not cover unknown outcomes (the two-layer
  truth above: declarations that die with a crashed attempt stay unrecorded,
  and the coarse workspace-manifest layer is the backstop); a declared
  `modified` file is honest-irreversible in v1 (no prior bytes — the
  `ctx.effects.capture` handshake is the listed follow-up); a false
  `created` claim against a pre-existing in-jail file is recorded as
  claimed (the jail is enforced, the claim is not).
- The registry keeps one version per installed name (the last scan wins);
  there is no multi-version pinning surface yet.
- `paa pipeline run` drives the in-process builtins; running an *installed*
  pipeline goes through the sandboxed adapter's callers (the install flow's
  conformance and any host that mints a journal) — a first-class
  `paa pipeline run <installed>` door is P3-shaped work.
- Publishing to a remote (`http(s)://`) hub is refused: `HttpRegistry`
  has a `publish` verb on the wire but no server to talk to, and an upload
  protocol with authentication is its own row. Key rotation (re-keying a
  publisher identity and re-signing a catalogue) is likewise deferred;
  `--key` is the manual seam, not a workflow.

## Related documents

- `docs/adr/0050-pipeline-host-and-call-journal.md` — the host, the journal,
  replay and D-6
- `docs/adr/0052-manifest-slots-overlays-tighten-only.md` — the declaration
  contract this module enforces
- `docs/adr/0046-coder-event-forward-compatibility.md` — the v-golden event
  discipline the package events follow
- `docs/plans/archive/2026-11-21-pipeline-platform-spec.md` — the phased plan (P4
  registry, P5 distribution, the gated hosted economy)
- [`authoring.md`](authoring.md) — the authoring kit (P7): the scaffold,
  the worked examples, the protocol compatibility matrix
- [`marketplace.md`](marketplace.md) — the five-gate installer and the signed
  package form the flow rides
- [`ledger.md`](ledger.md) — the store under the call journal
- [`sandbox.md`](sandbox.md) — the containment the smoke gate, the runner and
  the conformance standard execute under
- The done-when as tests: `tests/pipelines/test_packages.py` (the flow, all
  refusal paths, the hub sources and the loop economy),
  `tests/pipelines/test_publish.py` (the publish flow),
  `tests/pipelines/test_scaffold.py` (the authoring scaffold and its
  refusal paths), `tests/pipelines/test_examples.py`
  (the worked references through the whole install flow),
  `tests/pipelines/test_rpc_host.py` (the RPC host, the shell proof),
  `tests/pipelines/test_sandboxed.py`,
  `tests/pipelines/test_registry.py`, `tests/cli/test_pipeline_install_cli.py`,
  `tests/cli/test_pipeline_publish_cli.py`, `tests/cli/test_pipeline_new_cli.py`
  and `tests/cli/test_pipeline_test_cli.py` (the doors),
  `tests/ledger/test_pipeline_package_events.py` (the goldens)
