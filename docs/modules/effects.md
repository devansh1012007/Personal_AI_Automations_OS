# Module: Effects (`src/paa/effects/`)

## Module identity

- **Name:** effects — the effect registry v2 and the rollback service (W9-C9.2, ADR-0054; v2 = the T-101 producer bump, 20261215-p1-make-undo-real)
- **Path:** `src/paa/effects/`
- **Main responsibility:** Every journalled side effect is a *record* in the ledger (an `EffectSpec` riding the effect-bearing row that performed it — the pipeline door's `PIPELINE_CALL_COMPLETED`, and since v2 the coder's `TOOL_CALL_COMPLETED`/sweep-carried `TOOL_CALL_FAILED`), the registry is a **reader** that derives a scope's effects and the already-compensated set from those rows, and `paa rollback` settles a scope's uncompensated effects as **new, separately authorized, journalled actions** — never an undo, never history editing.
- **Architectural layer:** Core / ledger reader (no store of its own)
- **Entrypoints:** `EffectSpec.for_call()` / `EffectSpec.for_tool_call()` (`effects/spec.py:574`, `effects/spec.py:598`); `capture_prior()` / `capture_prior_for_delete()` (`effects/files.py:244`, `effects/files.py:408`); `apply_compensation()` / `apply_snapshot_compensation()` (`effects/files.py:482`, `effects/files.py:621`); `EffectRegistry.effects_for_scope()` / `compensated_effect_ids()` (`effects/registry.py:155`, `effects/registry.py:194`); `rollback_scope()` (`effects/rollback.py:195`)
- **Public interfaces:** `EffectKind`, `CompensationAction`, `CompensationSpec`, `OwnerRef`, `EffectSpec`, `effect_id_for`, `effect_id_for_tool_call`, `EFFECT_PAYLOAD_VERSION` (`spec.py`); `CompensationOutcome`, `capture_prior`, `capture_prior_for_delete`, `apply_compensation`, `apply_snapshot_compensation`, `workspace_backup_dir` (`files.py`); `EffectRegistry`, `EffectRegistryError`, `ScopeEffect`, `EFFECT_BEARING_EVENT_TYPES` (`registry.py`); `EffectOutcome`, `RollbackRefused`, `RollbackReport`, `rollback_scope`, the `STATUS_*` words (`rollback.py`)
- **Other modules that depend on it:** `pipelines/journal.py` (the pipeline writing door, at module scope — the spec imports nothing beyond the stdlib, so no cycle); `ledger/recovery.py` (the sweep's window-2 carry re-serializes an effect through `EffectSpec.from_payload` → `to_payload`); the coder's producer seam (`coder/loop.py` mints effects via `coder/fs_write_tools.plan_file_effect` and rides them on `TOOL_CALL_*` payloads through `coder/journal.py`). Nothing else writes or reads effects: the package stays at the edge of the ledger.

## Purpose and responsibilities

The README states the rule this package implements: *"Not every effect is reversible. A delivered email cannot generally be unsent; PAA must preserve those facts in the ledger and treat a correction or compensation as a new, separately authorized action."* The VISION appendix proposes the full object model (owner, operation identity, recovery information, authority provenance, lifecycle state); the module takes the slice that can be **true rather than aspirational**, and states every boundary:

1. **Effects are ledger rows, not a second store.** An effect is a versioned `effect` field on an effect-bearing payload: the pipeline door writes it on `PIPELINE_CALL_COMPLETED` (`pipelines/journal.py:366`, ADR-0054, payload `v` stays 1 there — that vocabulary is additive-only); the coder's producer rides it on `TOOL_CALL_PROPOSED` **before** the mutation and copies the identical spec onto `TOOL_CALL_COMPLETED` / `TOOL_CALL_FAILED` (`coder/journal.py:499`, `:580`). The registry holds no state; a rebuilt process reconstructs the identical view because there is nothing else to reconstruct.
2. **Compensation is data, never code.** A `CompensationSpec` is one of four actions — `remove`, `restore`, `recreate`, `restore_snapshot` — plus only the fields its action's invariant table requires (`effects/spec.py:274`): never a callable, never a model judgment. The rollback is exactly the operation that must be deterministic: no model, no heuristic, no ordering beyond the ledger's own replay order.
3. **Rollback is new authorized work.** Each compensation is a fresh journalled run (`run_kind="rollback"`, `effects/rollback.py:269`) whose completion rows carry `compensates: <effect_id>` — the reference the idempotency derivation reads back. A re-run after a crash completes exactly the remainder; a second run after success is an honest no-op.
4. **Irreversible effects are reported, not "fixed".** The report names the effect, its owner call, and states plainly that no compensation exists. A report that overstates recovery is worse than none.

## Effect payload v2 (ADR-0046 rule 4: one bump, additive, old rows read forever)

`EFFECT_PAYLOAD_VERSION = 2` (`effects/spec.py:79`). Writers write 2; readers branch on `v` and accept both 1 and 2 forever (`EffectSpec.from_payload`, `effects/spec.py:650`) — a v1 row replays identically on a new binary, and anything else (including `True` and `1.0`, which compare equal to a version but declare none) reads as *no effect*. `canonical_json` and the ADR-0008 discriminator scheme are untouched: field additions only, so every stored digest still verifies.

- **Kinds** (`EffectKind`, `effects/spec.py:113`): `file_write`, `file_edit` (v1), plus v2's `file_delete` (a workspace file was removed — compensation puts the deleted bytes *and* permission mode back) and `workspace_drift` (a shell call mutated the tree in ways no per-file record expresses — compensation is a coarse whole-tree restore executed only under an explicit coarse authorization). `irreversible` stays the honest marker for everything else. The compensable set `_COMPENSABLE_KINDS` (`:157`) gains both new kinds — they are compensable-*in-data*; the `workspace_drift` *execution* gate (plain rollback reports it `unreversed`, `effects/rollback.py:110`; a `--coarse --yes` authorization executes it inside the one walk — landed, `effects/rollback.py:300`) belongs to the rollback walk's own coarse leg.
- **Actions** (`CompensationAction`, `effects/spec.py:138`): `remove`, `restore` (v1), plus `recreate` (bytes **and** mode back) and `restore_snapshot` (whole-tree reset to a recorded manifest).
- **The construction invariant table** (`CompensationSpec`, `effects/spec.py:274`; every violation refused at construction, and `from_payload` reads a violation as *no compensation*, never crashes):

| action | path | prior_sha256 | prior_bytes_ref | prior_mode | manifest_ref | manifest_hash |
|---|---|---|---|---|---|---|
| `remove` | required | None | None | None | None | None |
| `restore` | required | required (64-hex) | required (64-hex) | None | None | None |
| `recreate` | required | required | required | required (`0..0o7777` int, not bool — `_validate_prior_mode`, `effects/spec.py:259`) | None | None |
| `restore_snapshot` | **must be None** | None | None | None | required (64-hex) | required (64-hex) |

  `prior_mode` is stored as the int `st_mode & 0o7777` — never the raw `st_mode`, whose OS-dependent high bits would make the record non-portable. `manifest_ref`/`manifest_hash` address the pre-call manifest blob; **no field ever carries an absolute path** (paths are workspace-relative and bounded at 1024 chars, `_MAX_PATH_CHARS`, `effects/spec.py:110`).
- **Owner v2** (`OwnerRef`, `effects/spec.py:448`): gains an optional `discriminator`. `OWNER_EVENT_TYPES` (`:94`) widens to `{PIPELINE_CALL_COMPLETED, TOOL_CALL_COMPLETED, TOOL_CALL_FAILED}` — the producer's COMPLETED rows and the recovery sweep's effect-carrying FAILED closes are owners; `TOOL_CALL_PROPOSED` and `TOOL_CALL_DENIED` are deliberately NOT (a not-yet-executed call's effect must never read as compensable — the window-1 phantom rule). A pipeline owner resolves through `call:<seq>:COMPLETED` without a discriminator; a tool-call owner carries `f"{session_id}:{call_id}:COMPLETED"` — the exact ADR-0008 discriminator the owner row has — and a discriminator whose suffix does not match its owner kind is refused at construction. `seq` stays required for human display (`{lineage}/call:{seq}`); **ordering never relies on it**.
- **Effect ids** stay deterministic per owner family: a pipeline owner keeps `effect_id_for(lineage, seq)` byte-identical (`effects/spec.py:167`); a coder owner derives `sha256("<lineage>|<session_id>:<call_id>")` via `effect_id_for_tool_call` (`:183`). This is load-bearing: the facade path (`cli/pipeline.py`) journals `PIPELINE_CALL_*` and `TOOL_CALL_*` rows onto **one correlation with two independent seq counters**, so a seq-only id would collide across the journals — the discriminator-derived material keeps the two id families disjoint for every input both accept. `EffectSpec.__post_init__` branches on the owner's discriminator: no discriminator → the `(lineage, seq)` check (unchanged); a discriminator → the session:call derivation. `EffectSpec.for_tool_call` (`:598`) mints the whole consistent set (id + discriminated owner) so a caller cannot mistype either half.

## Producer wiring (T-101): capture → PROPOSED(effect) → mutate → COMPLETED(same effect)

The coder's file tools feed the registry through the loop's journal-ctx seam — the ordering invariant is structural, not a discipline:

1. **Capture** (`coder/loop.py:508` `_capture_for_journal`, running strictly between the PRE hook and `journal.before`): for `write_file`/`edit_file`/single-file `apply_patch`, `plan_file_effect` (`coder/fs_write_tools.py:201`) jails the target and calls `capture_prior_for_mutation` (`effects/files.py:341`, the posture seam) — the write vocabulary `capture_prior` (bytes → blob store) or, for a delete hunk, `for_delete=True` (bytes **and** mode) — always *before* the mutation, inside the target's `per_path_lock` (`effects/files.py:160`, the capture→plan window the producer owns). Over the capture cap the two-branch decision is live at this seam: under the default (non-rollback-required) posture the mutation *proceeds* with its effect recorded `irreversible` carrying the decision's named reason (mint log `coder.effect_irreversible` — the frozen v2 payload has no reason slot); a rollback-required posture refuses the call by name (`CaptureCapExceeded`, `effects/files.py:386`). No production caller represents a rollback-required posture yet — the `require_rollback` parameter waits for the profiles module's field. The blob store and lineage are read duck-typed off the journal (`coder/journal.py:462`, `:474`): zero `ToolJournal` protocol change; a journal without them simply produces no effects (the pre-bump behavior).
2. **PROPOSED carries the effect** (`coder/journal.py:499`): payload `v: 2` (`TOOL_CALL_PAYLOAD_VERSION`, `coder/journal.py:107`) with the optional `effect` field — durable before permission, ASK, and execution (the ledger-before-side-effect point). A shell call's PROPOSED instead carries the pre-call manifest pair (`workspace_manifest_ref`/`workspace_manifest_hash`) captured by `BashTool.capture_pre_manifest` (`coder/shell_tools.py:983`) — the *reference* is the durable thing pre-call; the drift effect itself is minted as a PROPOSED-time candidate and settled at outcome (confirmed on drift, cleared on a no-drift outcome — the T-103 settle step, `coder/loop.py:657`).
3. **The mutation** (`tool.run`) happens only after PROPOSED landed.
4. **COMPLETED/FAILED carry the same effect** (`coder/journal.py:580`): the identical spec, derived once at ctx build. A capture failure (a directory at the target, an unreadable prior, a blob-store failure) is a **refusal, not a proceed**: `TOOL_CALL_DENIED("capture_failed: …")` alone, disk untouched — a mutation without a captured prior is exactly the lost-undo bug class the producer exists to kill. `TOOL_CALL_DENIED` never carries an effect or manifest fields (a denied call never executed).

**Crash windows vs the recovery sweep** (`ledger/recovery.py`):

- **Window 1** (kill between capture and mutation): the orphaned PROPOSED is closed `FAILED(reason="interrupted")` as before; the registry does *not* read the PROPOSED row, so no phantom compensable effect exists — and the carried compensation would be a verified no-op (`absent`/`already_prior`) if ever executed.
- **Window 2** (kill between mutation and COMPLETED): `find_interrupted_calls` (`ledger/recovery.py:734`) re-serializes the PROPOSED's `effect` through `EffectSpec.from_payload` → `to_payload` (`_carried_effect`, `ledger/recovery.py:714`) and `close_interrupted_calls` (`:825`) copies it onto the FAILED close (payload `v: 2`, optional `effect`, absent when the PROPOSED had none). The safe default is *always carry*: the compensation machinery is refuse-don't-guess, so even an unknown on-disk state cannot be "fixed" with wrong bytes. A malformed or fact-id-smuggling effect reads as absent and is never copied verbatim. The sweep still settles exactly once (discriminator-deduped) and never executes compensations itself — compensation remains a separately authorized action.

## `effects/files.py` — the compensable surface

`capture_prior` (`effects/files.py:244`) is the write/edit capture half (unchanged v1 behavior: prior bytes only, no mode). v2 adds:

- `capture_prior_for_delete` (`effects/files.py:408`) — reads bytes **and** `st_mode & 0o7777`, stores the bytes, returns the `recreate` spec. It refuses non-regular, absent and escaping targets exactly like `capture_prior`'s guard (a delete of nothing is not a state a compensation can capture honestly).
- `apply_compensation`'s `recreate` arm (`effects/files.py:467`) — jailed target → fetch blob → **verify the fetched bytes against `prior_sha256` before anything is written** (refuse-don't-guess) → `mkdir(parents=True)` → write → `os.chmod` → `recreated`; idempotent (`already_prior`) only when bytes **and** mode already match — bytes alone would skip a mode the compensation exists to restore.
- `apply_snapshot_compensation` (`effects/files.py:621`) — the `workspace_drift` executor half: fetch the manifest blob → parse `{entries, manifest_hash}` → verify `WorkspaceSnapshot.hash_manifest(entries) == manifest_hash` → restore through `WorkspaceSnapshot.restore(..., remove_extraneous=True)` (a true restore, not an overlay), verifying the backup tree before touching the target. Idempotent in outcome (`already_prior` once the live manifest hashes to the recorded one; a re-run after a mid-restore crash converges). The backup tree lives at `<paa-home>/workspace-backups/<effect_id>` (`workspace_backup_dir`, `effects/files.py:217`) — derived from data the caller holds, so the payload never carries an absolute path.
- `CompensationOutcome.path` is `None` for a `restore_snapshot` outcome (a whole-tree reset names no single file), and `apply_compensation` refuses a pathless spec by name (`apply_snapshot_compensation` is the executor for those).

## `effects/registry.py` — the reader

`EffectRegistry` (`effects/registry.py:109`) is constructed with the store (and the blob store when the deployment has one) and holds nothing else. `effects_for_scope` (`:155`) reads the scope's lineage, keeps the widened `EFFECT_BEARING_EVENT_TYPES` (`:83`) — `PIPELINE_CALL_COMPLETED`, `TOOL_CALL_COMPLETED`, `TOOL_CALL_FAILED` — parses the `effect` field totally, and returns the effects **newest-first by the row's `state_version`**, not by `owner.seq`: the ledger's replay order is the true LIFO, and on a facade lineage the pipeline and tool journals carry two independent seq counters that would order such a scope wrongly. For a pure-pipeline scope the state_version order *is* the seq order, so the existing rollback goldens hold unchanged. `compensated_effect_ids` (`:194`) scans effect-bearing rows across *all* lineages for `compensates` references — the idempotency oracle, recomputed from the ledger on every run; the whole-store scan now also walks TOOL_CALL rows, bounded by the same saturation refusal (`_SCAN_LIMIT`, `:67`). Two refusals rather than degradations: a blobbed row that cannot be resolved raises `EffectRegistryError` (`:90`) — an effect reading as absent is one a rollback would re-compensate, a compensation reading as absent is one it would double-compensate — and a saturated scan refuses rather than read a prefix.

## `effects/rollback.py` — the service behind `paa rollback`

`rollback_scope` (`effects/rollback.py:195`) derives effects and the compensated set, then walks newest-first. Per uncompensated compensable effect: `call_proposed` → capture the compensation's **own** prior (`:439` — the restore is itself a file write with its own effect, so rolling back a rollback lineage reverses it; and when the walk's own prior state is over the capture cap, the walk's own effect is the `irreversible` marker with the cap reason while the compensation it settles still executes — R-W2-001's walk half) → the file work → `call_completed` carrying both the run's own effect and `compensates` (`:492`). One failing compensation does not stop the walk: it is journalled `call_failed` and reported, and a re-run retries exactly the unsettled remainder. `RollbackReport` (`:138`) never overstates — the status words (`:102`): `compensated`, `already_compensated`, `irreversible`, `failed`, plus `unreversed` (`:110`) for a `restore_snapshot` compensation a plain walk reports but does not execute — and `exit_code` (`:172`) is derived from the entries, so the summary and the shell code cannot disagree. A compensable effect with no workspace root or no blob store is refused up front (`RollbackRefused`, `:113`, `:250`). The v2 kinds ride the same walk (`file_delete` compensates via `apply_compensation`'s recreate arm). A `workspace_drift` effect's `restore_snapshot` compensation executes **only under the coarse authorization** (`coarse=True`, the CLI's `--coarse --yes` — `effects/rollback.py:300`): inside this one walk, at its newest-first position interleaved LIFO with the per-file compensations, sharing the exactly-once `compensates` oracle — never a second walk. Its own effect is the honest `irreversible` marker (a whole-tree restore carries no per-file compensation; reversing it is a new coarse action). On a plain walk the drift effect is reported `unreversed` with the `--coarse` rerun hint: the authorization is the operator's, never assumed.

## `pipelines/journal.py` — the pipeline door (ADR-0054, frozen)

`call_completed` (`pipelines/journal.py:366`) accepts an optional `EffectSpec` and a `compensates` effect-id reference. The door **aborts before appending** when the spec's owner is not the call it rides — the same abort rule as a non-monotonic seq — because an effect ridden by the wrong row would misattribute ownership. That vocabulary's payload `v` stays **1** (ADR-0050/0055 additive-only): only the *effect field's* own schema bumped to v2, and the door never double-attaches for bytes a coder tool already covered (a child run using the coder file tools produces TOOL_CALL effects; the parent door records at most a reference). A rollback lineage — written through this same journal — inherits the pipeline lineage's sweep exemption (`RecoveryOutcome.SKIPPED_PIPELINE_LINEAGE`, `ledger/recovery.py:222`).

## Inputs and outputs

| Operation | Input | Output | Side effects |
|---|---|---|---|
| `EffectSpec.for_call(lineage, seq, kind, compensation)` | a pipeline call about to complete | `EffectSpec` | none (pure) |
| `EffectSpec.for_tool_call(lineage, seq, kind, compensation, session_id=, call_id=)` | a coder tool call about to execute | `EffectSpec` (discriminated owner) | none (pure) |
| `capture_prior(root, rel_path, blob_store)` | workspace + path | `CompensationSpec` (restore/remove) | prior bytes to the blob store |
| `capture_prior_for_delete(root, rel_path, blob_store)` | workspace + path about to be deleted | `CompensationSpec` (recreate, bytes+mode) | prior bytes to the blob store |
| `EffectRegistry.effects_for_scope(scope)` | a lineage uuid | `list[ScopeEffect]` newest-first by `state_version` | none (read) |
| `EffectRegistry.compensated_effect_ids()` | — | `set[str]` | none (read) |
| `apply_compensation(root, spec, blob_store)` | workspace + per-file spec | `CompensationOutcome` | one jailed file write/unlink/chmod |
| `apply_snapshot_compensation(root, spec, blob_store, backup_dir=)` | workspace + snapshot spec | `CompensationOutcome` | a verified whole-tree restore |
| `rollback_scope(store, scope, …)` | ledger + workspace | `RollbackReport` | a fresh rollback lineage of journalled calls |

## Failure behavior

- Malformed `effect` field on a ledger row → reads as *no effect*; the row stays, the hash chain still attests it. An effect payload whose `v` is not 1 or 2 (or is `True`/`1.0`) reads as no effect — never a raise.
- A `compensation` field that fails its action's invariant table (mode out of range, `restore_snapshot` with a path, `recreate` without a mode, manifest pair on a per-file action) → reads as no effect, never a compensation the rollback cannot honour.
- A sweep-carried effect that fails to re-parse → absent on the FAILED close (and never copied verbatim), never smuggled into tier state.
- A blobbed row that cannot be resolved (no blob store, or the blob fails) → `EffectRegistryError` refusing the derivation — never a silent absence.
- Compensated-set scan at the 10,000-row ceiling → refusal naming the limit, never a prefix read.
- Compensable effects without `--workspace` / blob store → `RollbackRefused` (CLI exit 2), before any effect is walked.
- One compensation failing (digest mismatch, unwritable target) → `call_failed` + a `failed` report row; the walk continues.
- A recreate/snapshot whose bytes do not verify against their recorded digests → named `SandboxError`, nothing written (refuse-don't-guess).
- A kill mid-walk → the boot sweep closes the dangling `PROPOSED` row as `interrupted` (carrying its effect where it had one); the re-run derives the remainder from the ledger and settles each effect exactly once (the kill-9 drill pins all four walk boundaries).

## What the undo machinery can do — the coverage matrix (T-107)

R-W1-002's mandatory disclosure, extended into the full P-107 matrix: every
row names the code that proves it, and the rows are derived from — and pinned
to — the classification registry (`src/paa/effect_classification.py`,
`TOOL_EFFECT_DECISIONS` at `src/paa/effect_classification.py:175` and
`DEFERRED_CLASSIFICATIONS` at `src/paa/effect_classification.py:324`), the
single declarative source the guard reads. The guard
(`tests/conventions/test_tool_effect_guard.py`) enumerates the built-in tool
catalogue and fails CI, **naming the tool**, when a name matching the default
mutating set (`src/paa/coder/permissions.py:207`, plus the three runtime names
at `src/paa/coder/agent.py:82`) carries no row. "Reversible" = `paa rollback
<scope>` finds a compensable effect and executes its compensation.
"Reported, not fixed" = the mutation is surfaced and nothing pretends to undo
it — a report that overstates recovery is worse than none (ADR-0054's rule).

### Reversible

| Surface | Producer that records the effect | Compensation | Code that proves it |
|---|---|---|---|
| `write_file` / `edit_file` through the **direct loop** (`paa agent`) | the loop's capture seam → `plan_file_effect` (`capture_prior` stores the prior bytes) → the effect rides `TOOL_CALL_PROPOSED`, then the identical spec on `COMPLETED`/`FAILED` | restore (digest-verified) or remove | `src/paa/coder/fs_write_tools.py:197`, `src/paa/coder/journal.py:499`, `src/paa/coder/journal.py:580` |
| file creation (`write_file` on an absent path; an `apply_patch` CREATE hunk) | the same seam → `capture_prior` reads an absent target as a `remove` compensation (a creation needs no prior bytes) | remove | `src/paa/effects/files.py:244` |
| single-file `apply_patch` MODIFY / DELETE hunks | the same seam, per hunk: MODIFY → `capture_prior` (`file_edit`); DELETE → `capture_prior_for_delete` (bytes **and** mode, `file_delete`) | restore / recreate (bytes and mode back) | `src/paa/coder/fs_write_tools.py:281`, `src/paa/effects/files.py:393` |
| pipeline child-declared **created files** (one-shot door + RPC wire door) | the shared validator → the host mints `file_write` with a `remove` compensation on `PIPELINE_CALL_COMPLETED` / `effects_declare` rows | remove | `src/paa/pipelines/effects_declare.py:37` |
| shell calls (`bash`) — **coarse only** | pre-call: the manifest pair **and a restorable tree mirror** captured before the shell runs (T-103's candidate-at-capture); the loop's settle step confirms the `workspace_drift` candidate on drift and clears it on a no-drift outcome (the cleared and denied mirrors are pruned — R-W2-002's GC, `src/paa/effects/files.py:709`) | `restore_snapshot` — a whole-tree restore executed **only** under explicit coarse authorization (`paa rollback --coarse --yes` — landed: inside the one walk, newest-first, sharing the exactly-once oracle); plain rollback reports it `unreversed` | `src/paa/coder/shell_tools.py:983`, kind `src/paa/effects/spec.py:134`, executor `src/paa/effects/files.py:621`, statuses `src/paa/effects/rollback.py:102` |

### Reported, not fixed

| Surface | Why nothing undoes it | Code that proves it |
|---|---|---|
| `git_stage` / `git_commit` | repo state (the index, commit history) is outside the workspace jail; the compensable kinds carry only workspace-relative file compensations | `src/paa/coder/git_tools.py:638`, `src/paa/coder/git_tools.py:699` |
| `submit_task` / `run_task` / `remember_fact` | ledger/queue lineage and memory state — the lifecycle vocabulary's cancel-not-undo rule; a child task's effects belong to the child's own scope | `src/paa/coder/agent.py:82`, `src/paa/coder/runtime_tools.py:306` |
| child-declared `modified` files (v1) | the host holds no prior bytes, so the honest kind is `irreversible` with no compensation — reported with its owner, never "fixed" | `src/paa/pipelines/effects_declare.py:39` |
| multi-file `apply_patch` | one optional `effect` key cannot carry a spec per touched file, so a multi-file patch mints no effect (in-session `PatchJournal` undo unaffected) | `src/paa/coder/fs_write_tools.py:271` |
| external effects (API calls, MCP tools, messages, migrations) | scope-out by design (A-002): the report names the effect and its owner; a correction is a new, separately authorized action | `src/paa/effects/rollback.py:104` (the `irreversible` status word) |

### Deferred, tracked: the doors without capture seams

| Surface | Why zero effects | Follow-up |
|---|---|---|
| the `coder.tool-loop` path (`paa pipeline run coder.tool-loop`) | the facade builds its tool journal ctx **without the capture seam** (`_journal_ctx_for` constructs `ToolCtx` with no effect and no manifest fields, `src/paa/coder/pipeline.py:657`), so the same tools classified above mint nothing on this path — undo claims hold on the direct loop, not here | W1-IMPL-01 D7 follow-up 1 (the Wave-2 wiring ticket); classified `deferred` in `DEFERRED_CLASSIFICATIONS` (`src/paa/effect_classification.py:324`); the guard refuses a deferred row keyed by a tool name, so `deferred` cannot silence the guard |
| the chat work-tools door (`paa chat --workspace`, issue #64) | the door journals `TOOL_CALL_*` rows and runs the coder gate order (deny-wins, PLAN-refuses-mutating, ASK confirm), but its dispatch builds `ToolCtx` without the capture seam (`src/paa/chat/work_tools.py`), so the same classified tools mint nothing on this path — undo claims hold on the direct loop, not the conversation | Wave-2 chat wiring ticket: route the door's ctx-build through the same capture seam as the direct loop; classified `deferred` in `DEFERRED_CLASSIFICATIONS` (`src/paa/effect_classification.py:345`) |

### The two-layer truth (door vs manifest layer)

Undo coverage is a property of **(tool × door)**, never of the tool name
alone — the matrix above is honest only when both layers are named:

1. **The door layer** decides whether an effect exists at all. The same
   classified tool mints effects through the direct loop's journal ctx (the
   capture seam) and mints **nothing** through the facade door's ctx — which
   is why the facade path is a `deferred` row rather than a false "yes".
2. **The manifest layer** sees what per-file effects cannot. A `bash` call's
   `TOOL_CALL_PROPOSED` row carries the pre-call whole-tree manifest pair
   (and, since T-103, the restorable mirror) regardless of which files the
   script touched — the coarse layer whose restore is the snapshot executor
   under an explicit coarse authorization, and whose plain-rollback verdict
   is `unreversed`, not silence.

The F-008 boundary (the plan review's amendment, binding): the guard asserts
the **default** mutating set over the **built-in** catalogue only. A host
passing `ToolPermissionPolicy(mutating_tools=...)` **replaces** the default
outright (`src/paa/coder/permissions.py:242`); the guard cannot see a custom
set — a custom-set host must extend the registry or re-assert coverage itself
(`src/paa/coder/pipeline.py:202` clamps the three runtime tools back into a
host-minted gate, the in-code half of the same honesty).

The ledger's deferred list carries the open rows this matrix states: the
facade capture wiring (D7.1) is owned and ticketed; the multi-file
`apply_patch` per-file effect door remains the disclosed D7 follow-up 3 —
disclosed here rather than implied away.

## Known gaps

- `workspace_drift` has its kind, action, executor, producer, and (T-IMPR-2) its coarse execution leg in place — the shell's pre-call capture mints the PROPOSED-time candidate, the loop's settle step confirms it on drift and clears it on a no-drift outcome, and `paa rollback --coarse --yes` executes the whole-tree restore **inside the one walk** (newest-first, interleaved LIFO with the per-file compensations, one exactly-once oracle). Plain rollback (bare or `--yes`) still reports a drift effect `unreversed` with the `--coarse` rerun hint: the coarse authorization is the operator's to give. The coarse restore's own effect on the rollback lineage is the honest `irreversible` marker — reversing a whole-tree restore is a new coarse action, not a per-file compensation the walk could honestly carry.
- The scope is the effect-bearing call's own lineage; resolving a *task* to its runs' lineages is left to the operator (ADR-0054 states the boundary).
- A multi-file `apply_patch` mints **no** per-file effect: the payload carries exactly one optional `effect` object, so a multi-file patch cannot honestly claim per-file coverage (disclosed boundary; in-session undo via `PatchJournal` is unaffected).
- The facade path (`cli/pipeline.py` + `coder/pipeline.py`) builds its tool journal ctx without the capture helpers, so tool calls journalled through `coder.tool-loop` facade runs produce no effects until the facade's ctx-build calls the same seam (Wave-2 follow-up, outside this module's files).
- **In-jail symlinks are captured as links, never followed** (the landed T-106 semantics): a write-capture records the *link itself* as the prior state — `remove` with `prior_sha256: None` (`src/paa/effects/files.py:282`, `os.lstat`-decided) — and the target's bytes are never read through it; a delete of a symlink target is **refused by name** (`src/paa/effects/files.py:446`: `recreate` puts a regular file back, which would materialize a file where a link stood — the silent topology change the delete vocabulary refuses); a dangling link at a write target captures as `remove`. A link-aware `recreate`-as-link is the schema's P1-2 deferred boundary (needs a v2+ schema shape), not a behavior this module silently approximates.
- **The one-shot door's synthesized declare rows have a narrow effect-loss window**: the first declared effect rides the entrypoint row, but each extra effect rides its own `effects_declare` PROPOSED → COMPLETED pair — and a crash between those two appends leaves an outcome-less PROPOSED that carries **no effect field** (the pipeline PROPOSED shape has no effect slot). The sweep then closes the call FAILED without an effect: that declared path's compensation is permanently lost (up to 63 rows exposed on one declare). Narrow (in-process, adjacent awaits), disclosed here rather than hidden; the structural fix — an effect-carrying declare PROPOSED row — is ADR-0050-governed Wave-2 work. The coder path does not have this hole: its sweep carry copies the PROPOSED effect.
- **`WorkspaceSnapshot.restore(remove_extraneous=True)` prunes extraneous files, not directories**: drift that grew a directory tree is emptied of its files but the empty directory husks remain after a snapshot restore. Manifest identity (the idempotency oracle's read) counts files only, so a re-run reports `already_prior` regardless — the residual is topology, not content, and belongs to the Wave-2 drift owner's polish.
- The compensated-set scan refuses at ten thousand rows; a ledger past that size owes the derivation an index before rollback works at all — a loud refusal in place of a silent truncation.
- External effects default to the `irreversible` marker unless the call site declared a compensation the data vocabulary can carry — an email that was sent is *reported*, not reversed.

## Related documents

- [`docs/adr/0054-effect-registry-v1.md`](../adr/0054-effect-registry-v1.md) — the decision this module implements
- [`docs/adr/0046-coder-event-forward-compatibility.md`](../adr/0046-coder-event-forward-compatibility.md) — the payload-`v` rule the v2 bump follows (field additions in the same commit as the bump; golden rows are the tripwire)
- [`docs/adr/0050-pipeline-host-and-call-journal.md`](../adr/0050-pipeline-host-and-call-journal.md) — the journal whose rows carry the effect field
- [`pipelines.md`](pipelines.md) — the call journal, replay and the vocabulary the rollback rides
- [`ledger.md`](ledger.md) — the store under both readers
- [`coder.md`](coder.md) — the loop seam that captures priors and rides effects on TOOL_CALL rows
- [`sandbox.md`](sandbox.md) — the workspace jail the compensation executor reuses
- [`cli.md`](cli.md) — the verb's exit contract in the CLI surface
- The done-when as tests: `tests/effects/test_spec.py` (91), `tests/effects/test_files_delete.py` (21 — incl. the 0o4755 executor boundary and the OS-cannot-name-it pin), `tests/effects/test_registry_ordering.py` (3), `tests/effects/test_producer.py` (12 — ordering, windows, shell pre-capture), `tests/effects/test_journal_door.py` (6), `tests/ledger/test_coder_events.py` (43 — the v2 goldens), `tests/ledger/test_replay.py` (the replay-total property over effect-bearing payloads), `tests/coder/test_recovery_chaos.py` (the sweep-carry drills), `tests/pipelines/test_sandboxed.py` (31 — incl. the failed-child-declares, exactly-64 and unicode-path door pins), `tests/pipelines/test_rpc_host.py` (26 — incl. the wire failed-child-declares twin), `tests/pipelines/test_effects_declare.py` (45 — incl. the parse-layer escape pin), `tests/effects/test_rollback.py` / `test_rollback_chaos.py` (the kill-9 walk)
