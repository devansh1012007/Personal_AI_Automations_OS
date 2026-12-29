# Architecture Decision Records

Every place where this implementation departs from the v4.0 RFC is recorded
here, with the reasoning and the trade-off accepted. The rule is: **no silent
deviations**. If the code does something the RFC did not ask for, there is an
ADR explaining why, and the source cites it inline as
`SPEC DEVIATION (docs/adr/NNNN)`.

The records fall into four classes:

| Class | Meaning |
|---|---|
| **Hardware/platform** | The RFC assumed a workstation with CUDA and Docker. The target is a Windows laptop with a 2 GB AMD iGPU, ~3.5 GB free RAM, and no Docker. |
| **Correctness** | The RFC's specification, taken literally, does not work — a constraint that deadlocks, a formula with wrong dimensions, an index that grows without bound. |
| **Direction** | The user explicitly asked for something different from the RFC. |
| **Honesty** | The record states a limit — what the architecture cannot buy — rather than a departure from the RFC. |

## Index

| ADR | Title | Class |
|---|---|---|
| [0001](0001-sqlite-over-postgres.md) | SQLite (WAL) as the relational substrate | Hardware |
| [0002](0002-embedded-vector-store.md) | Qdrant embedded mode, with a numpy fallback | Hardware |
| [0003](0003-graph-engine.md) | KuzuDB embedded, with a SQLite recursive-CTE fallback | Hardware |
| [0004](0004-content-addressed-cold-lake.md) | Content-addressed filesystem store instead of MinIO | Hardware |
| [0005](0005-durable-queue-over-redis.md) | SQLite-backed durable queue instead of Redis Streams | Hardware |
| [0006](0006-sandbox-without-gvisor.md) | Pluggable sandbox; gVisor is unavailable on Windows | Hardware |
| [0007](0007-model-provider-abstraction.md) | Provider abstraction instead of pinned vLLM + Llama-3-8B | Hardware |
| [0008](0008-idempotency-key-with-attempt.md) | Idempotency key must include an attempt counter | **Correctness** |
| [0009](0009-peak-rss-not-integral.md) | Peak RSS, not the integral of memory over time | **Correctness** |
| [0010](0010-head-projection-not-partial-index.md) | Bounded head projection; `EXECUTION_COMPLETED` is not terminal | **Correctness** |
| [0011](0011-optional-router.md) | The router is optional, not mandatory | Direction |
| [0012](0012-attention-score-division.md) | `A_score` denominator cannot be a raw probability | **Correctness** |
| [0013](0013-hybrid-retrieval-decay.md) | Temporal decay applies to the whole retrieval score | **Correctness** |
| [0014](0014-memory-domains-consolidated.md) | 18 memory domains map to 6 mechanisms | Direction |
| [0015](0015-capability-ceiling.md) | On matching Claude Code: what architecture can and cannot buy | **Honesty** |
| [0016](0016-friction-score-denominator.md) | The friction score's denominator cannot be zero | **Correctness** |
| [0017](0017-meta-learning-what-is-real.md) | On meta-learning: what is real here and what is not | **Honesty** |
| [0018](0018-mediated-delegation.md) | Agents can call each other without deadlocking | Direction |
| [0019](0019-docker-server-deployment.md) | Dual embedded/server topology for the Docker deployment | Direction |
| [0020](0020-provider-keys-from-dotenv.md) | Provider API keys resolve from `.env`, not only the environment | **Correctness** |
| [0021](0021-transport-retry.md) | Transport retry for transient model-endpoint failures | **Correctness** |
| [0022](0022-coder-memory-writes.md) | The coder agent's memory writes go through the cold lake | **Correctness** |
| [0023](0023-like-pattern-escaping.md) | Every `LIKE` pattern that interpolates text comes from one helper | **Correctness** |
| [0024](0024-docker-socket-and-gvisor-containment.md) | The daemon holds the Docker socket; tool containers run under gVisor | Direction |
| [0025](0025-postgres-dialect-seam.md) | The relational substrates are interchangeable only through a dialect seam | **Correctness** |
| [0026](0026-s3-cold-lake-substrate.md) | The cold lake's blob substrate is S3, not MinIO | **Correctness** |
| [0028](0028-pure-python-json-schema-subset.md) | A pure-Python JSON Schema subset, with boolean schemas honoured | **Correctness** |
| [0029](0029-entity-resolution-parity.md) | Entity resolution is the same answer on both substrates | **Correctness** |
| [0030](0030-deployment-image-contract.md) | The deployment fetches what the compose file actually runs | **Correctness** |
| [0031](0031-container-start-and-work-budgets.md) | The container's start is not charged to the work | **Correctness** |
| [0032](0032-blob-error-vocabulary.md) | The blob substrate's failures are named in a vocabulary of their own | **Correctness** |
| [0033](0033-s3-live-server-suite.md) | The S3 substrate is tested against two S3 servers, not against a mock | **Correctness** |
| [0034](0034-hard-stop-escalation-parks-the-task.md) | A hard stop parks the task until a human rules | **Correctness** |
| [0035](0035-unqualified-delete-rule-and-the-plan-s-position.md) | The unqualified-delete rule's answer must not depend on where the step sits | **Correctness** |
| [0036](0036-allocator-and-attention-loop.md) | The allocator is a ledger-wired loop around the ADR-0012 score, off by default | **Correctness** |
| [0037](0037-tier-layer-and-replay.md) | The T0–T4 tier layer is fact state folded by a tier-dict helper, never by TaskProjection | **Correctness** |
| [0038](0038-dual-vault-and-fence-precedence.md) | The dual vault is 15 managed files plus 2 governance files, fenced by conflict error, never last-writer | Direction |
| [0039](0039-coder-semantic-fallback.md) | Coder recall falls back to vectors on a keyword miss, and the four touch copies become one | **Correctness** |
| [0040](0040-cost-gate-advisory-only.md) | The memory-cost gate advises and never deletes | **Correctness** |
| [0041](0041-coding-specialist-pilot.md) | One coding specialist first; the depth-block emits the existing rollback event | Direction |
| [0042](0042-embeddings-derived-image.md) | The embeddings image is derived, installs online with retries, and pins the runtime tag | Hardware |
| [0043](0043-graph-edge-count-reconciliation.md) | The graph has 12 edge types; "9 extra" is a phantom | **Correctness** |
| [0044](0044-stored-normalisation-closes-adr-0029.md) | Stored normalisation closes ADR-0029 limitations (a), (c) and (d) | **Correctness** |
| [0045](0045-coder-work-tools.md) | Coder work tools (frozen Workspace API) | Direction |
| [0046](0046-coder-event-forward-compatibility.md) | Coder event forward compatibility (v field, _NO_PHASE_CHANGE, ToolJournal freeze) | Correctness |
| [0047](0047-host-git-integrity-gate.md) | Host-git integrity gate (deny table over repo-local config) | Security |
| [0050](0050-pipeline-host-and-call-journal.md) | Pipeline resumption is host-side call-journal replay, with divergence detection | Correctness |
| [0051](0051-facade-and-capability-tokens.md) | The pipeline facade is typed calls over minted capabilities — no `emit`, no `checkpoint` | Correctness |
| [0052](0052-manifest-slots-overlays-tighten-only.md) | Pipeline manifests declare, slots compose, and overlays only ever tighten | Direction |
| [0053](0053-acp-v1-minimal.md) | ACP v1 minimal — server + mediated client on the shared framing kit | Direction |
| [0054](0054-effect-registry-v1.md) | Effect registry v1 — effects as ledger rows, compensation as new authorized work | **Correctness** |
| [0055](0055-paa-pipeline-1-frozen.md) | `paa-pipeline/1` frozen — one wire, three users, additive-only within the major | Correctness |
| [0056](0056-policy-profiles-over-mode-taxonomy.md) | Policy profiles are a vocabulary over the mode taxonomy — four names resolve to enforcement, and `read_only` joins the grant matrix | Direction |
| [0057](0057-repository-policy-file.md) | The repository policy file is strict TOML loaded by `repo_policy.py` — refuse unknown keys and unsupported capabilities, never exceed the runtime's own authority | Security |
| [0058](0058-p3-section11-recommended-defaults.md) | The §11 nine decisions — the plan's recommended defaults, proposed (owner confirms each) | Direction |
| [0059](0059-subagent-manifests-dispatcher.md) | Subagent manifests and the deterministic dispatcher | Direction |
| [0060](0060-external-harness-boundary-honesty.md) | External-harness boundary honesty — the tier cap and the bypass list | Honesty |
| [0061](0061-ambient-intake-guard.md) | Ambient intake guard — data is never instructions (guard-only v1; no production producer) | Security |
| [0062](0062-harness-engineer-config-only-v1.md) | The harness engineer — config-scope only in v1 | Direction |
| [0063](0063-signal-session-column.md) | The chat signal's session column: derived from the payload, backfilled by v10, never the truth (#107) | Direction |
| [0064](0064-compose-defaults-embeddings-image.md) | The compose default builds the embeddings image; the base stays torch-free (#58) | Direction |
**Which of these records have a body.** The files on disk are 0008, 0010, 0015,
0019–0026, 0028–0047 and 0050–0064 — every one of them marked Accepted except
ADR-0058, whose body is the §11 decision sheet and stays Proposed until the owner
confirms each default. The other rows are **index-only**: the decision was taken
and is recorded — in `README.md`'s account of the RFC's departures, and, for
0001–0014, 0016 and 0018, in the source's own `SPEC DEVIATION (docs/adr/NNNN)`
citation — but the record itself is still to be written, which the ROADMAP's
cross-cutting *Docs* item asks for. A row in this index is a claim that **a
decision was taken**, not that a document exists; the number is spoken for either
way, because a source comment cites it, and writing the body changes the row and
not the number. The number line has two holes beyond the index-only rows: 0027 is
reserved for a decision not yet taken (see below), and 0048–0049 are unassigned —
no row claims them and no file holds them.

> ADR 0027 is reserved for the tool-containment and MCP client layer
> (`docs/MCP_AND_PLUGINS.md`). It is not indexed here because it does not
> exist yet: an ADR records a decision that has been made, and the
> decisions that will fill it have not been taken. The container
> containment that *has* been decided — the Docker socket, gVisor, the
> `--user` invariant — is recorded in
> [0024](0024-docker-socket-and-gvisor-containment.md).

## Template

```markdown
# ADR-NNNN: Title

## Status
Accepted | Superseded by ADR-MMMM

## Context
What the RFC specifies, and what forced a decision.

## Decision
What we do instead.

## Consequences
What this costs, and what it would take to move back to the RFC's design.
```
