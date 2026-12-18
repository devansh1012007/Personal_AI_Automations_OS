> **Status:** ARCHIVED 2026-12-18 — executed/superseded; see the claim tables in the 2026-12-18 documentation-truth sweep and docs/plans/2026-12-18-ambient-orchestrator.md §0.

# The W6–W9 execution plan

**This is the detailed plan for the remaining substrate-track work** in
`docs/MCP_AND_PLUGINS.md` §"The substrate track (W3–W8)" — **W6** (the suites
that would have caught the above) and **W7** (the cleanup the review found) —
and for the ROADMAP's own Phase 0 (**`docs/ROADMAP.md` 0.1–0.5**, called
**W9** here).

**W8 is done.** The gate is zero, the final whole-diff review happened, and the
commits split. What is left is W6, W7 and the ROADMAP's Phase 0.

The track document states *what* each item is for and *why* it matters. This
document states **the exact changes**, each with the evidence that forces it,
and — because the work is executed by several agents in parallel — **the
wave structure, the disjoint write-sets and the acceptance criteria** each
task is held to.

**Status: complete.** W6, W7 and W9 (ROADMAP Phase 0 0.1–0.5) all closed in the `20261022-w6-w7-w9` run on branch `ops/20261022-w6-w7-w9`; gate at close ruff 0, mypy 0 (138 files), 2907 passed / 235 skipped / 4 xfailed. The baseline at `02f3636` is `ruff` **0**,
`mypy` **0**, **1915 passed / 233 skipped** without a database and **2070 / 78**
with a live PostgreSQL.

---

## 0. The rules this plan obeys

| Rule | Source | What it means here |
|---|---|---|
| The gate is zero and must stay zero | `AGENTS.md` | `ruff check src tests` → 0 findings, `mypy src` → 0 errors. No `# noqa`, no `# type: ignore`, no ruff ignore widened, no `pyproject.toml` rule relaxed. A finding that is genuinely not a finding is **deleted**, not silenced. |
| A deviation from the RFC needs an ADR | `AGENTS.md` | Three new ADRs (0032 the blob error vocabulary, 0033 the live S3 suite, 0034 CI) and one amendment (0030, the compose contract). |
| One command per environment; a heavy dependency is never imported at module scope | `AGENTS.md` | The S3 suite guards `boto3` with `importlib.util.find_spec` and a `requires_s3` marker. |
| The `dev` extra must resolve the extras the gate needs | `AGENTS.md` | `paa[s3]` joins `paa[api]` in `dev`, on the same argument: *"there is no environment in which the gate can pass while the S3 path is untested."* |
| Disjoint write-sets per wave | the wave protocol | The ownership table is checked mechanically: `cut -f2 ownership/W<N>.tsv \| sort \| uniq -d` must print nothing. |
| A test must fail without the fix | `AGENTS.md` | Every task names the test that fails before it. |
| Never touch another project's containers | the operator's directive | The S3 suite starts **its own** containers with unique names; it never touches `paa-stack-*`, `mindspace-testdb`, `debugging_humans-*`, `paa-agent-postgres` or `paa-research-pg`. |
| Docstrings carry the reasoning | `AGENTS.md` | Every new function carries *why*, and the measured numbers. |

### The evidence this plan rests on

All of it was measured on this host against the repository's own code, not
inferred.

* **The S3 path has no error vocabulary at all.** `src/paa/storage/` has no
  `errors.py`; the only neutral vocabulary is `relational/errors.py` — relational
  concepts that cannot express "absent", "forbidden", "unreachable" or
  "corrupt".
* **Raw botocore exceptions escape from six sites** in
  `src/paa/storage/coldlake/minio_backend.py`: `:194-196`, `:197`, `:309-310`,
  `:398-404`, plus `:145-152` and `:362-364`. And `put()` on a missing bucket
  raises a raw `ClientError` while `put_stream()` on the same condition raises
  `StorageError` — a divergence *inside one class*.
* **Every S3 test runs against a stub.** 23 tests, 100 % `StubS3Client`
  (`tests/storage/test_minio_backend.py:34`); the stub has no `head_bucket`, no
  `create_bucket`, no `list_objects_v2`. `boto3` is **not installed** in
  `.venv` and **not** in the `dev` extra.
* **RustFS is not in the repo** — five prose mentions, no image, no service, no
  test. The image *is* on this host (`rustfs/rustfs:latest`, v1.0.3, S3 on
  9000, credentials from `RUSTFS_ACCESS_KEY` / `RUSTFS_SECRET_KEY`).
* **SeaweedFS publishes no host port** (`docker-compose.yml:337-338`) and is
  reachable only at the bridge IP `172.21.0.4:8333` — so a host-side suite must
  start **its own** container, exactly as the PostgreSQL suite does.
* **W7's MinIO half is already clean.** Every `minio` occurrence in a tracked
  file is a deliberate alias, a historical reference, or the deliberately
  un-renamed filename. **Zero** live stale references. The W7 sentence *"the
  `BlobStore` protocol and the cold lake's own store disagree"* is **stale** —
  the signature mismatch was fixed in `03f635a`; what remains is behavioural.
* **`if TYPE_CHECKING:` blocks in `src/paa/`** — the count is **41** at the base
  commit, not 48; and the number that is load-bearing for a **real runtime
  cycle** is **one**, not nine. Both figures were wrong in the first draft of
  this plan, and both were corrected by measurement: an AST sweep over the tree
  plus converting each block one at a time and watching what breaks. The one
  cycle-load-bearing block is `src/paa/storage/coldlake/cas.py:64` —
  `coldlake/base.py` imports `cas` for `BlobRef` at runtime, so a runtime
  `cas → base` closes the loop. The other classes are **one** optional extra
  (`api/app.py:44`, `fastapi`), **ten** deliberate lazinesses (each naming a
  heavy first-party module, with the import-time cost measured per module),
  **four** guards that buy nothing (standard library only) and **sixteen**
  first-party, cheap and inert. The "leftover" W7 names is a specific family
  of **eight**, left behind by commit `1c9ffa3`. The full classification is a
  **table in the tree**, not prose in a report: `TYPE_CHECKING_CLASSES` in
  `tests/conventions/test_import_conventions.py`, checked for completeness
  against the same AST sweep it was derived from.
* **About 26 wrong `path:line` references** in the docs (nine of fifteen in
  `docs/operations/configuration-and-environment.md`, about seventeen in
  `docs/operations/deployment-and-runtime.md`, and three that point past the
  end of their file). `README.md` carries three mutually-contradicting test
  counts.
* **A malformed JSON-Schema keyword value crashes the validator** — reproduced:
  `{"type": "string", "minLength": "abc"}` raises
  `TypeError: '<' not supported between instances of 'int' and 'str'`. The
  deterministic gate crashes instead of rejecting.
* **The marketplace's HTTP registry lets the server choose the local exception
  type** — reproduced: a JSON-array body raises
  `AttributeError: 'list' object has no attribute 'get'`; an entry with an
  unknown key raises `TypeError: RegistryEntry.__init__() got an unexpected
  keyword argument …`.
* **An API key leaks on the escalation path** — `StructuredOutputError.schema_errors`
  is stored unredacted (`models/base.py:108`), rendered by `PaaError.__str__`
  (`core/errors.py:46-50`), and copied verbatim into the `MODEL_ESCALATED`
  ledger payload (`models/router.py:623`) and the `model.escalated` log line
  (`models/router.py:664-668`). Reproduced live: the key appears in both.
* **`HARD_STOP_ESCALATE_TO_USER` does not park the task** — the orchestrator
  emits `AWAITING_HUMAN_ATTESTATION` during hydration and then continues to
  `MUTATION_COMMITTED` — the pipeline's run now checks the phase after
  *every* parking stage (`src/paa/pipelines/builtin.py:607`, ADR-0034).

## 1. What is already done — nobody redoes it

| Item | State |
|---|---|
| W1, W2 (substrate contract, error vocabulary, migrations) | done |
| W3, W4, W5 | done — ADR-0029/0030/0031, each with its own independent review |
| W8 (the gate, the final review, the split commits) | done — the gate is zero |
| **W6 bullet 1** — the cross-engine parity suite | **done by W3** — `tests/storage/test_entity_parity.py`, 129 cases against a live PostgreSQL |
| **W6 bullet 2** — the PostgreSQL contract suite | **done** — `tests/storage/test_postgres_contract.py`, `tests/storage/test_postgres_migrations.py` |
| **W6 bullet 4** — the fetch-images ↔ compose parity test | **half done by W4** — `tests/deployment/test_fetch_images.py:568` compares the script's `--list` against an independent reader over the **real** compose file. Eight residual gaps (§2.2) |
| **W7 bullet 1** — the `BlobStore` disagreement | **stale as written** — the signatures match (fixed in `03f635a`); the residue is behavioural (raw `OSError` / `ZstdError` escapes, the error-class divergence) and is folded into T-001 |
| **W7 bullet 2** — the S3 error path is not neutral | **true** — T-001 |
| **W7 bullet 3** — the `TYPE_CHECKING` leftovers | **true, and narrower than it looks** — T-004 |
| **W7 bullet 4** — the stale comments and documentation | **the MinIO half is clean; the line-number rot is not** — T-010 |

---

## 2. W6 — the suites

### 2.1 T-002 — the parametrised S3 lifecycle and failure-mode suite

The suite runs **the same lifecycle against two independent S3 servers** —
SeaweedFS (the deployment's) and RustFS (a different implementation) — because
the point is not "does S3 work" but "does *this client* work against an S3
server that is not the one it was written against".

* **A test-owned server per session.** Two containers, unique names, published
  loopback ports, a uniquely-named bucket per run
  (`paa_s3_test_{pid}_{uuid8}`, mirroring `tests/storage/conftest.py:58`),
  dropped in teardown. The deployment's `paa-stack-seaweedfs-1` and its
  `paa-cold-lake` bucket are **never** touched.
* **The env convention**, following the house pattern: `PAA_TEST_S3_ENDPOINT`,
  `PAA_TEST_S3_ACCESS_KEY`, `PAA_TEST_S3_SECRET_KEY`, `PAA_TEST_S3_BUCKET`. The
  variable names the **server**; the fixture makes its own bucket. The suite
  **skips** when they are absent — a test that fails for a missing server fails
  for the wrong reason.
* **The marker**: `requires_s3`, registered in `pyproject.toml`, plus an
  `importlib.util.find_spec("boto3")` guard. And `paa[s3]` joins the `dev`
  extra.
* **The lifecycle** (per server): put → get → get_stream → exists → stat →
  delete → dedup (a second put is a no-op) → empty payload → uncompressed → a
  payload above the 1 MiB spool boundary → a unicode digest refused → a
  traversal-shaped digest refused.
* **The failure modes**: missing bucket, missing object, permission denied
  (wrong credentials), endpoint unreachable, corrupt content at the key
  (overwritten out-of-band with a raw client), and a zstd frame that is not a
  frame.
* **On the list step**: the `BlobStore` protocol has **no** list operation, and
  `S3BlobStore` has no `list_objects_v2` call. The decision is **not to widen
  the protocol for a test's convenience** — the suite asserts the object is
  really present and really gone through a **raw boto3 client**, and the
  asymmetry is recorded in ADR-0032. Enumeration is not part of a
  content-addressed store's contract; the CAS's `iter_blobs` is a local-store
  convenience, not a substrate requirement.
* **No mock.** The stub stays for the *unit* tests; the live suite is the thing
  that would have caught the six raw-escape sites.

### 2.2 T-003 — the fetch-images ↔ compose parity, closed

W4's parity test is real, but it has eight holes. The important one is **G1**:
`docker-compose.gvisor.yml` is not in the parity test at all, and the script
has **no merge semantics** — it reads exactly one file — while the documented
gVisor command runs a merged stack the script never sees. Today the two
coincide *by accident*, because the override's `paa` service declares no
`image:`.

| Gap | What it is | Disposition |
|---|---|---|
| G1 | the gVisor override is invisible to the script and to the parity test | **T-003 fixes it** — the script takes compose files, merged in order |
| G2 | the parity test compares two hand-rolled readers, not Compose | **recorded, not fixed** — the module's own docstring already calls it "a shape lock, not an equivalence proof" |
| G3 | the service-name set is duplicated in the test (`pulled == {postgres, redis, qdrant, seaweedfs}`) | **T-003 fixes it** — derive the set, do not hard-code it |
| G4 | nothing pins the image strings; bumping a digest changes the deployment with zero test failures | **T-003 fixes it** — assert every pulled image *is* digest-pinned, not *which* digest |
| G5 | a service with both `image:` and `build:` is exempt from the pin rule, and the exemption is untested | **T-003 fixes it** — pin the exemption as intended |
| G6 | the Dockerfile base images are in neither the compose file nor the plan | **recorded** — they are fetched by `docker build`, not by the script; ADR-0030 already scopes it |
| G7 | the readers' blind spots (`profiles:`, `extends:`, anchors, a multi-line `image:`) are untested | **T-003 fixes it** — the reader corpus gains those shapes |
| G8 | `PAA_COMPOSE_FILE` and `PAA_FETCH_*` are documented nowhere outside the script's own header | **T-003 fixes it** — `.env.example` and `docs/deployment/docker.md` |

---

## 3. W7 — the cleanup

### 3.1 T-001 — the blob substrate gets a neutral error vocabulary *(DEEP)*

ADR-0025 established the rule for the relational substrates: **the translation
happens at the substrate boundary, once, and the repository layer catches a
concept rather than a driver's exception.** The blob substrate never got one,
and the `BlobStore` protocol **declares no error behaviour at all** — which is
precisely why the divergence between `put()` and `put_stream()` on a missing
bucket went unnoticed.

* **A new `src/paa/storage/coldlake/errors.py`**: the blob vocabulary
  (`NotFound`, `AccessDenied`, `Unreachable`, `Corrupt`, `NotSupported`, …),
  every member a `paa.core.errors.StorageError`, each carrying the `substrate`
  that produced it.
* **The translation at the boundary**, mirroring
  `storage/relational/connection.py::translate_sqlite_error` — **idempotent**
  (an error that is already ours comes back unchanged), and it must not
  swallow a `PaaError` that is not ours.
* **The six raw-escape sites closed**, and the `put` / `put_stream` divergence
  on a missing bucket resolved to **one** answer.
* **The `BlobStore` protocol gains an error clause** — what each method raises
  when the object is absent, when the server refuses, when the bytes are
  corrupt. A contract that is silent about failure is what made the divergence
  invisible.
* **The CAS's residue too**: a raw `OSError` from `get_stream`, and a raw
  `zstandard.ZstdError` from a corrupt frame.
* **The `sha256=key` mislabelling** — `_body`'s not-found path passes the
  **S3 key** where the contract says the **digest**.
* **ADR-0032** records the vocabulary, the idempotence rule, the boundary, and
  what was deliberately *not* done (no list operation; no rewrite of the two
  implementations' internals).

### 3.2 T-004 — the `TYPE_CHECKING` leftover

Commit `1c9ffa3` made `memory/creator.py` a **runtime** import of
`RelationalBackend` and left **eight siblings** under `TYPE_CHECKING` — the
same dependency, expressed two ways, inside one family. T-004 converts the
family, which is provably cycle-free (`paa.storage.relational.base` has no
heavy dependency at module scope), and adds a **convention lock** — the same
kind of source-shape assertion W4 wrote for *"the script carries no hand-copied
image table"*. The other ~22 vestigial blocks are **documented and deferred**,
with the cycle proof, because converting them is a separate change to the
import graph and nine of them are load-bearing for reasons the sweep must not
undo.

### 3.3 T-010 — the stale documentation, and the checker that stops it returning

Fixing ~26 wrong `path:line` references without a guard means they rot again
inside a month. T-010 does both: the sweep, and a **docs-reference checker** in
the suite that extracts every `path:line` from `docs/**/*.md` and asserts the
file exists, the line exists, and **the line is not blank** (a blank cited line
is almost always a wrong reference — that is how the stale `cli/main.py`
line-209 cite and `daemon.py:61` were found). The sweep covers the five documents W7 names, the
two worst offenders in `docs/operations/`, the three out-of-range references,
README's three contradictory test counts, and ADR-0019's stale paragraph.

### 3.4 Two findings the recon added

* **T-005 (inside 0.1)** — the malformed JSON-Schema keyword value. A
  model-supplied schema with `minLength: "abc"` **crashes** the deterministic
  gate. The fix is a policy, not a patch: a keyword whose value has the wrong
  type is a **schema error**, reported like any other, never a `TypeError`.
* **T-011** — the marketplace's HTTP registry lets the server choose the local
  exception type. The remote body is untrusted: a malformed body must produce
  the project's own error, with the server's text bounded and never
  interpolated into a message that reaches a log. (It is also the largest
  attack surface in the design, per the ROADMAP — worth closing now rather than
  after a storefront exists.)

---

## 4. W9 — the ROADMAP's Phase 0

The ROADMAP was written when the repo had 755 tests. It now has 2148
collected, and three of the five items are **already substantially done** — the
plan says so rather than pretending otherwise.

| Item | ROADMAP clause | State today | What this plan adds |
|---|---|---|---|
| **0.1** validation | AST scanner catches each forbidden construct; unparseable source is *rejected* not skipped; patch apply+rollback restores exact bytes; path-traversal patches refused; workspace manifest is deterministic | **~8 % covered** — one of five clauses has any test | `test_ast_scanner.py` (all **19** rule names, the 42 denied modules, the 38 denied attributes, the 7 denied builtins — the module's own docstring calls "unparseable source is REJECTED, never skipped" *"the single most important line in the module"* and **no test asserts it**), `test_patch.py` (`safe_relative_path` — described as *"the one function in this module that must be correct"* — has **zero** tests; the four escape classes including the symlink escape a string-only check misses; the rollback restores **exact bytes**), `test_workspace.py` (the manifest's determinism claim: sorted entries, `/` separators, bytes-not-text — the real manifest is untested because `tests/conftest.py:56` uses a *fake*), `test_engine.py`, `test_test_runner.py` ("never report a false pass"), plus the malformed-keyword fix |
| **0.2** agents | the exact ledger event sequence; a real 3-node cycle; LOCKDOWN / SAFE / anti-goal-0.82; the critic's deterministic FAIL cannot be overridden | **two of four** — the critic rule is covered twice (unit + integration), LOCKDOWN and SAFE are covered; the **exact sequence** is a six-of-ten subsequence, the cycle is covered only at the graph level, and the **0.82 cosine path has zero coverage** | the **exact** ten-event sequence for the happy path, the failure path, the block path and the gate path (and the `CRITIQUE_CONCLUDED` idempotency trap that makes a naive list assertion brittle); a **mediated** three-node cycle — which must run at **`MAX`** modality, because at STANDARD and COMPLEX the *depth* ceiling fires first and a test written at the default would pass even if `would_cycle` were deleted; the 0.82 cosine path with an injected embedder (exercisable with no server); the six untested irreversible patterns; and the **`HARD_STOP_ESCALATE_TO_USER` defect** |
| **0.3** models | LOCKDOWN never escalates (spy provider, zero frontier calls); exactly one `MODEL_ESCALATED`; the semaphore caps concurrency; no API key in logs or exceptions | **three of four** — the event count is covered; the *policy* is covered but no test makes a call under LOCKDOWN; the semaphore's **behaviour** is untested; and the key-leak claim is **violated** | the **spy test** (the frontier's `complete()` must be called **zero** times, the local's exactly once, and `force_escalate=True` must not bypass LOCKDOWN); the **semaphore** test (assert `max_in_flight == 2`, not `<=` — `<=` passes with a broken semaphore that serialises everything); the **key-leak fix** on the escalation path and the test that fails before it; and the `escalation_seq` defect (the counter is **per router instance**, so a restarted router re-uses `escalation:1` and the ledger's idempotency key **silently suppresses** the second audit record) |
| **0.4** observability | percentiles against hand-computed values; run repository round-trips; a failing exporter never breaks the traced operation | **~55 %** — the exporter rule is covered; the percentiles are *labelled* but not *valued* (one test compares the function against itself); `finish_run` is used as setup and never asserted | the percentile **algorithm** pinned (a hypothesis property over the rank formula, plus hand-computed values — p95 of `[1..5]` = 4.8); `finish_run`'s returned row; the `COALESCE` non-destructive partial finish; all six `query_runs` filters; `purge_older_than` ("unfinished runs are never purged regardless of age"); `logging.py`'s **zero** coverage; and the `BaseException` asymmetry in `Tracer._safely` |
| **0.5** CI | GitHub Actions: the full suite + `ruff` + `mypy --strict` on every push, a matrix over the optional extras | **nothing exists** — verified: no `.github/`, no Makefile, no tox, no pre-commit | a workflow that mirrors the repo's **network-fragility conventions** (the Dockerfiles already encode them), installs `.[dev]` (not `.` — otherwise the whole `tests/api/` directory skips at import, which is the exact failure the `dev` extra was widened to prevent), runs a **PostgreSQL service container** and exports `PAA_TEST_POSTGRES_DSN`, and — the landmine — installs **`python-is-python3`**, because the sandbox builds its child `PATH` as `/usr/local/bin:/usr/bin:/bin` and `actions/setup-python`'s tool-cache interpreter is not on it. Without that line, six assertions fail on the runner for a reason that has nothing to do with the code |

---

## 5. The wave plan

Three waves. Wave 1 is the substrate; wave 2 is the module suites; wave 3 is
the records, the documentation and the CI.

| Task | Item | Domain | Class | Write-set | Wave |
|---|---|---|---|---|---|
| **T-001** | W7-b2 | storage/coldlake | **DEEP** | `src/paa/storage/coldlake/{errors,minio_backend,base,cas,__init__}.py`, `tests/storage/{test_blob_errors,test_minio_backend,test_blobstore_contract}.py`, `docs/adr/0032-*.md` | 1 |
| **T-003** | W6-b4 | deploy | SURFACE | `deploy/fetch-images.sh`, `tests/deployment/test_fetch_images.py`, `docker-compose*.yml`, `docs/adr/0030-*.md`, `docs/deployment/docker.md`, `.env.example` | 1 |
| **T-004** | W7-b3 | core imports | SURFACE | `src/paa/memory/{contradiction,decay,curator}.py`, `src/paa/marketplace/installer.py`, `src/paa/skills/registry.py`, `src/paa/agents/{policy,context_agents}.py`, `tests/conventions/test_import_conventions.py` | 1 |
| **T-002** | W6-b3 | storage + deploy | SURFACE | `tests/storage/test_s3_live.py`, `tests/storage/conftest.py`, `pyproject.toml`, `docs/adr/0033-*.md` | 2 |
| **T-005** | 0.1 | validation | SURFACE | `src/paa/validation/schema_validator.py`, `tests/validation/*` | 2 |
| **T-006** | 0.2 | agents | SURFACE | `src/paa/agents/orchestrator.py`, `tests/agents/*`, `tests/integration/test_end_to_end.py` | 2 |
| **T-007** | 0.3 | models | SURFACE | `src/paa/models/{router,base}.py`, `tests/models/*` | 2 |
| **T-008** | 0.4 | observability | SURFACE | `src/paa/observability/{runs,logging}.py`, `tests/observability/*` | 2 |
| **T-011** | W7-new | marketplace | SURFACE | `src/paa/marketplace/registry_client.py`, `tests/marketplace/*` | 2 |
| **T-010** | W7-b4 | docs | SURFACE | `docs/**` (named files), `README.md`, `docs/adr/0019-*.md`, `tests/conventions/test_docs_references.py` | 3 |
| **T-009** | 0.5 | ci | SURFACE | `.github/workflows/*.yml` | 3 |
| **T-012** | — | records | lead | `docs/adr/README.md`, `docs/MCP_AND_PLUGINS.md`, `AGENTS.md`, `docs/ROADMAP.md` | 3 |

**Why this order.** T-001 precedes T-002 because the live suite's failure-mode
assertions must name an error the code actually raises; the vocabulary is what
makes them nameable. T-010 is **last** because the code moves the cited lines —
sweeping the docs before the code settles would rot them again inside the same
run. T-009 is **last** because a red CI on its first push is noise, and its
content depends on the suite's final shape.

### The pre-mortem, per wave

* **Wave 1** — *How could this go wrong?* T-001 and T-004 both touch
  `src/paa/storage/coldlake/` and `src/paa/agents/`. ⟹ **T-001 owns the whole
  `coldlake/` package; T-004 owns the eight family files and is forbidden from
  `coldlake/__init__.py`**, whose vestigial block it defers. T-001 and T-003
  both want `docs/deployment/docker.md` ⟹ T-001 does not touch it.
  *Second risk:* T-004 converts eight imports to runtime and creates a cycle
  that only shows up under a specific import order ⟹ the acceptance criterion
  is "every module in `src/paa` imports cleanly in a **fresh interpreter**",
  checked by a subprocess, not by the test session's already-imported state.
* **Wave 2** — *How could this go wrong?* Five agents writing tests at once,
  and the suite's runtime is the shared resource. ⟹ every agent runs only
  **scoped** test files; the full suite is the **gate's** job and it runs only
  when no writer is active. The PostgreSQL-backed tests need a server ⟹ the
  `PAA_TEST_POSTGRES_DSN` convention (each test makes and drops its own
  database); the S3 suite's own containers carry unique names. *Second risk:*
  the agents collide on `pyproject.toml` ⟹ **T-002 owns it alone**; T-009 must
  not touch it.
* **Wave 3** — *How could this go wrong?* The docs checker fails on references
  the sweep did not reach, and the sweep's own edits move a line the checker
  reads ⟹ the checker is written **after** the sweep, in the same task, and the
  improve step is the last change. *Second risk:* the CI workflow's first run
  is red for an environment reason ⟹ the workflow's steps are run locally, in
  order, before the commit.

### The commit plan

One commit per task, in wave order, each message carrying the *measured* "why"
in the body and the trailers (`Task:`, `Agent:`, `Wave:`, `Report:`), then one
docs commit for the records. Each commit's tree is verified **gate-green at
that commit** — the W3–W5 run proved the gate can hold at every commit, and
the property is worth keeping.

### The gate

After every wave, with no writer active:

```bash
.venv/bin/python -m ruff check src tests
.venv/bin/python -m mypy src
.venv/bin/python -m pytest tests/ -o addopts="--strict-markers --strict-config"
```

…and the same three with `PAA_TEST_POSTGRES_DSN` set, and — for W6 — with
`PAA_TEST_S3_*` set against both servers.

---

## 6. The decisions taken

| # | The fork | Decision |
|---|---|---|
| **D-1** | Does the fetch-images script take **more than one** compose file? The gVisor override is invisible to it today. | **Yes** — a repeatable `--compose <path>` flag, merged in file order, later wins. `PAA_COMPOSE_FILE` stays as the single-file spelling. |
| **D-2** | Which S3 servers, and how are they obtained? | **SeaweedFS + RustFS, both test-owned containers** with published loopback ports and a per-run bucket. Never the deployment's. |
| **D-3** | Does the S3 live suite run in CI? | **SeaweedFS as a service container, yes; RustFS, yes but behind the same env var** — both skip cleanly when the variable is absent. |
| **D-4** | The `HARD_STOP_ESCALATE_TO_USER` path: should the task **park**, or is the escalation **advisory**? | **Park.** The event's name, the directive's name and the RFC all say the task waits for a human; the current behaviour is the phase map overwriting the event. This is a behaviour change on a live path, so it gets its own ADR. |
| **D-5** | The docs sweep: all of `docs/`, or the W7-named five? | **All of `docs/`** — a partial sweep leaves the rot, and the checker flags whatever the sweep missed. |
| **D-6** | Does the `BlobStore` contract grow a **list** operation? | **No.** Enumeration is not part of a content-addressed store's contract; the live suite uses a raw client for that one assertion and ADR-0032 records the asymmetry. |

**D-1…D-6 were taken as the plan's recommendations.** They are recorded here so
a later reader can see which forks were closed by reasoning and which by
default; a different answer to any of them is a change to the plan, not a
change to the code.

## 7. What this run will not do

Stated so the boundary is not mistaken for an omission.

* **The MCP / plugin track (Phase 1 and later) is not started.** It is a
  different track, and the substrate track exists so the MCP work does not
  have to discover the substrate's behaviour.
* The ~22 `TYPE_CHECKING` blocks outside the eight-file family are **deferred
  with the cycle proof**, not silently skipped.
* The `BlobStore` contract does not grow a list operation.
* The ROADMAP's "755 tests" figure and `README.md`'s three counts are
  re-baselined against the real collection in the records commit.
* `docs/MCP_AND_PLUGINS.md` §4's status lines for W6 and W7 are rewritten to
  **past tense** in the records commit, as W3–W5's were.
