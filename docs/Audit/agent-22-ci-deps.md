# Agent 22 — CI, Integration Tests, Install Shapes & Dependency Compatibility

Audit date: current checkout. Read-only audit; no files under `/tmp/paa-full-audit/repo` were modified, no tests run, no network access.

## Scope assigned

`.github/`, `pyproject.toml`, `tests/integration/`, `tests/deployment/`, `tests/conventions/`, `Dockerfile`, `Dockerfile.embed`, `docker-compose.yml`, `docker-compose.gvisor.yml`, `deploy/`, `examples/` — plus the required docs (`AGENTS.md`, `docs/development/`, `docs/deployment/`, `docs/adr/0019`, `docs/adr/0030`) and the wave-4 cross-reference: verify from the CI side that the Redis queue backend is never executed by any gate, and that AGENTS.md's documented verification gates match what CI actually runs.

## Files actually reviewed (exact list, with LOC)

LOC = `wc -l`. "(targeted)" = key sections read, not every line.

| File | LOC |
|---|---|
| .github/workflows/ci.yml | 660 |
| pyproject.toml | 203 |
| AGENTS.md | 919 |
| docs/development/testing-and-quality.md | 130 |
| docs/development/developer-workflow.md | 127 |
| docs/deployment/docker.md | 1,068 (targeted: sections cited by tests) |
| docs/adr/0019-docker-server-deployment.md | 96 |
| docs/adr/0030-deployment-image-contract.md | 662 (targeted: Status + Decision + outline) |
| docs/adr/0042-embeddings-derived-image.md | 96 |
| Dockerfile | 266 |
| Dockerfile.embed | 120 |
| docker-compose.yml | 393 |
| docker-compose.gvisor.yml | 77 |
| .env.example | 205 |
| .dockerignore | 31 |
| deploy/fetch-images.sh | 1,363 (targeted: header/contract 1–80) |
| deploy/worker/Dockerfile | 67 |
| deploy/toolbox/Dockerfile | 121 |
| deploy/docker/daemon.json | 10 |
| deploy/postgres/initdb/01-extensions.sql | 8 |
| scripts/status.py | 362 (targeted: 1–120) |
| tests/deployment/test_compose_config.py | 434 |
| tests/deployment/test_compose_env.py | 479 |
| tests/deployment/test_daemon_config.py | 144 |
| tests/deployment/test_dockerfile_embed.py | 81 |
| tests/deployment/test_fetch_images.py | 2,541 (targeted: docstring + structure) |
| tests/deployment/test_live_server_pass.py | 408 |
| tests/integration/conftest.py | 147 |
| tests/integration/test_end_to_end.py | 453 |
| tests/conventions/test_docs_references.py | 376 |
| tests/conventions/test_import_conventions.py | 1,710 (targeted: tolerance table, probes) |
| tests/conventions/test_markdown_links.py | 713 (targeted: docstring) |
| tests/api/conftest.py | 145 |
| tests/tui/conftest.py | 18 |
| tests/attest/conftest.py | 14 |
| tests/storage/test_queue.py | 804 (targeted: redis sections 660–804) |
| tests/storage/test_s3_live.py | 1,078 (targeted: skip/marker/fixture logic) |
| tests/storage/test_postgres_migrations.py | 860 (targeted: marker/guard logic) |
| tests/sandbox/test_docker_backend.py | 963 (targeted: seam/skip logic) |
| tests/sandbox/test_win32.py | 375 (targeted: contract approach) |
| tests/pipelines/test_examples.py | 190 (targeted: test inventory) |
| examples/shell-pipeline/pipeline.sh | 115 |
| examples/tdd-loop/README.md | 95 |
| examples/tdd-loop/pipeline.toml | 68 |
| examples/tree-of-thought/pipeline.toml | 72 |
| src/paa/__init__.py | 12 |
| targeted src greps for version/image-tag literals (chat/loop.py:1037, mcp/host.py:394, skills/adapters/mcp.py:170, pipelines/slots.py:222-490, pipelines/builtin.py:765, pipelines/compose.py:687, src/paa/coder/pipeline.py:662, improve/pipeline.py:887-888, observe/bundle.py:309, observe/observer.py:346, observe/pipeline.py:320, sandbox/docker_backend.py:91, src/paa/ledger/events.py:213, storage/relational/schema_*.sql:58/69) | — |

## Execution paths traced

1. **CI workflow vs documented gates.** AGENTS.md:22-28 documents the three gate commands (`ruff check src tests`, `mypy src`, `pytest tests/ -q`); AGENTS.md:454-486 documents the CI matrix of install shapes and the service containers. `.github/workflows/ci.yml` implements exactly this: one `gate` job, matrix over `minimal` / `dev` / `all` install shapes (ci.yml:95-118), `ruff` (407-408), `mypy` with the minimal-shape exclusion `src/paa/(api|tui)` (410-449, matching AGENTS.md:465-466), `pytest tests/ -o addopts="--strict-markers --strict-config" -q` (451-452, deliberately re-spelling the strictness that the `-o addopts=` override drops, ci.yml:397-404). Two more jobs: `status` (481-538, runs `scripts/status.py --check` in the dev shape) and `embed-image` (540-660). Every gate AGENTS.md claims exists in CI, and no gate lies in its name.
2. **Service containers.** ci.yml:120-209 declares three real, digest-pinned, health-checked servers: postgres:16 (129-145), SeaweedFS (167-183), RustFS (194-209) — two *different programs* speaking S3 so the live suite can prove the servers are distinguishable (test_s3_live.py). Env exported at ci.yml:237-243 (`PAA_TEST_POSTGRES_DSN`, labelled `PAA_TEST_S3_*`). No redis service. Traced to `tests/storage/test_queue.py:718-731`: the redis suite does `importorskip("redis")` then `ping()` `redis://127.0.0.1:6379/0` and `pytest.skip` on any failure — confirms and extends wave-4 agent-21 from the CI side (finding F-22-01).
3. **Extras × shapes.** `paa[redis]`, `paa[postgres]`, `paa[vector]`, `paa[graph]`, `paa[embeddings]`, `paa[otel]` are only in `all` (pyproject.toml:99-101); `dev` carries api/s3/attest/tui (63-98). Net effect: `requires_vector/graph/embeddings/postgres` tests execute only in the `all` job; `requires_api/s3/attest` in dev+all; redis behavioral tests execute nowhere in any shape.
4. **Image pipeline.** Dockerfile: wheelhouse→builder→runtime, requirement list extracted from pyproject metadata via tomllib (58-78), offline `--no-index` install (140), `pip check` (144), digest-pinned `python:3.12-slim` bases (34/109/147), static docker CLI pinned by SHA-256 (184-232), non-root uid 10001 (241-244), loopback healthcheck (258-261). Dockerfile.embed: `FROM paa/runtime:4.1` (58), online install of `.[embeddings]` with the retry convention (114), `USER root`→install→`USER paa` (86/120), locked by tests/deployment/test_dockerfile_embed.py and asserted by the CI embed-image job (578, 624-660). ADR-0030 (compose is the single source of truth; digest-pin for pulled images) and ADR-0042 (derived image, tag pin, online install) both match the implementation.
5. **Deployment config safety net.** tests/deployment: compose env→settings-field resolution (test_compose_config.py:224-248), host-path-map regression (250-309), sandbox-backend pin + overrideability (312-343), compose-model-defaults == `ModelSettings` defaults (346-380), paa-init build==paa build (383-415), every credential `:?`-guarded and documented in .env.example (test_compose_env.py:224-339), legacy MINIO names rejected both sides (342-403), daemon.json JSON/known-directives/`--host-uds=all` triple agreement (test_daemon_config.py), fetch-images.sh↔compose parity (test_fetch_images.py), live-server-pass harness against scripted fakes (test_live_server_pass.py).
6. **Install-shape integrity.** `dev` self-referentially resolves `paa[api]/[s3]/[attest]/[tui]` (pyproject.toml:75-97) so the documented setup runs those suites — verified truthful. CI gate tooling is derived from the `dev` extra itself, excluding `paa[` entries (ci.yml:386). Whole-directory collection guards verified: tests/api/conftest.py:31 (`importorskip("fastapi")`), tests/tui/conftest.py:18, tests/attest/conftest.py:14.
7. **tests/integration.** conftest builds a *real* `Runtime` (real ledger, real storage, real subprocess sandbox, real validation); only the model is scripted (tests/storage/conftest.py:1-8, 37-88). test_end_to_end.py drives full lifecycle, exact event sequence (53-65), crash/restart recovery, human-gate parking, deterministic security blocks with a structural no-model-in-policy-loop proof (199-204), token ceiling, zero-network posture. Coder-loop integration lives in tests/coder (test_agent.py builds `CoderAgent.build` on a real runtime; test_new_integration.py pins mutating-tool policy coverage). No in-process fake substitutes for a backend in tests/integration.
8. **tests/conventions.** test_import_conventions.py: six-half lock on `RelationalBackend` resolution, subprocess import sweep with an `OPTIONAL_EXTRA_MODULES` tolerance table that is *verified against the tree* (each entry's packages are blocked and the module must then fail — AGENTS.md:420-444 truthful). test_docs_references.py: mechanical path:line lock + `PINNED_ANCHORS` content pins + non-vacuity tests; admits the "wrong without being broken" blind spot (52-60). test_markdown_links.py: link+anchor lock, same scope.
9. **Adversarial sweep for faked success:** `continue-on-error`, `if: always()`, `|| true`, `set +e` — **zero occurrences** in ci.yml (grep verified). No job fakes success. All `uses:` actions pinned by commit SHA. No skip exists at the CI-job level; all skips are test-level and labelled.
10. **Examples validity.** `paa pipeline list/inspect/new/install --allow-unverified` all exist (src/paa/cli/pipeline.py:86/93/860, src/paa/cli/main.py:2280/1048-1050); examples/shell-pipeline is protocol-driven by tests/pipelines/test_rpc_host.py (pipeline.sh:26-27); examples/tdd-loop and tree-of-thought manifests are exercised by tests/pipelines/test_examples.py (contract, registration, install door, six-check standard).

## Findings

### [F-22-01] Redis queue backend — the compose deployment's default dispatch backend — is never executed by any gate
- Severity: High
- Confidence: confirmed
- Category: testing
- Component: storage/queue (RedisMessageQueue) + CI + compose
- Location: .github/workflows/ci.yml:120-209 (services: postgres, seaweedfs, rustfs — no redis); ci.yml:237-243 (no redis env); tests/storage/test_queue.py:718-731 (`_redis_queue_or_skip`: `importorskip("redis")` then skip on any ping failure against the hardcoded `redis://127.0.0.1:6379/0` at :725); pyproject.toml:63-98 (`dev` has no `paa[redis]`), :99-101 (`all` does), :121-132 (no `requires_redis` marker); docker-compose.yml:119-120 (`PAA_STORAGE__BACKEND_QUEUE: redis` is the server topology's default); AGENTS.md:173-174 (documented convention: extras-gated tests use a `requires_*` marker **and** a guard — the redis live tests have neither; the file contains zero `pytest.mark` usages).
- Root cause: the redis behavioral suite was written to skip without a server, but no gate ever supplies one (no CI service, no documented local gate, no marker to select it), so the four real-behavior tests (enqueue/claim/ack round-trip :734-750, concurrent exactly-once claims :752-768, nack→dead-letter :771-788, distributed lock :790-800) are permanently skipped. Everything else touching redis is an import/factory smoke (test_queue.py:696-718) or a string in a fake (tests/deployment/test_live_server_pass.py:74).
- Trigger: any defect in RedisMessageQueue claim/ack/dead-letter/lock logic.
- Expected: green CI should mean the backend that the documented deployment (`docker compose up`, docker-compose.yml:119) selects by default has been executed at least once.
- Actual: the compose topology's primary queue path ships with zero executed tests. ADR-0019:88-92 honestly recorded "the server path is … not yet integration-tested here"; live postgres and S3 suites were later added (ADR-0033, CI services), redis never was.
- Impact: production-only failure mode in the documented deployment's dispatch fabric — e.g., a claim duplication or dead-letter regression passes every gate.
- Recommended fix: add a `redis` service container to the gate job (digest-pinned, health-checked) + export a labelled `PAA_TEST_REDIS_*` convention (matching the postgres/s3 pattern), add a `requires_redis` marker to pyproject and to the redis tests, and consider `paa[redis]` in `dev` (or document that redis coverage lives only in the `all` shape).
- Missing test: a CI-executed redis round-trip (the four existing tests, given a service); plus a conventions test asserting every extras-gated live suite carries its `requires_*` marker (would have caught the marker absence).

### [F-22-02] Python version matrix is a single version; `requires-python >=3.11` is tested only on 3.12
- Severity: Medium
- Confidence: confirmed
- Category: testing / consistency
- Component: CI + packaging
- Location: pyproject.toml:10 (`requires-python = ">=3.11"`), :194 (mypy `python_version = "3.11"`); .github/workflows/ci.yml:264,600,662,740,791,981 (`python-version: "3.12"` — the only version, in every job); Dockerfile:34,109,147, deploy/worker/Dockerfile:31, deploy/toolbox/Dockerfile:66,69 (all images built on `python:3.12-slim`).
- Root cause: CI's matrix is over install shapes only (ci.yml:50-57 says so explicitly); the version dimension was never added.
- Trigger: a contributor on 3.11 (the metadata floor) or 3.13+ hits a version-specific break (stdlib behavior change, wheel availability).
- Expected: the oldest supported interpreter (3.11) — and ideally current stable — runs the gate.
- Actual: nothing anywhere executes 3.11 or 3.13; mypy type-checks *as if* 3.11 but under a 3.12 runtime.
- Impact: the declared support floor is unverified; a 3.11-only regression ships green.
- Recommended fix: add 3.11 to the gate matrix (one extra job in the dev shape is enough).
- Missing test: a version-dimension matrix job.

### [F-22-03] No platform jobs: the documented Windows setup path and sandbox are never run by CI
- Severity: Medium
- Confidence: confirmed
- Category: testing
- Component: CI + sandbox/_win32
- Location: .github/workflows/ci.yml:93,578,649,729,780,838,970 (`runs-on: ubuntu-latest` — the only platform); README.md:48 (documented Windows invocation `.venv\Scripts\python.exe`); README.md:203-214 (original dev environment Windows 11; "Windows uses Job Object caps, workspace jail, and AST pre-scan", ADR-0006); tests/sandbox/test_win32.py:1-28 (Windows code is contract-tested on Linux by flipping the platform constant).
- Root cause: AGENTS.md:454-486 documents CI without platform jobs (so the doc doesn't lie), but the README-documented Windows usage and the Windows-only sandbox containment code (src/paa/sandbox/_win32) are never executed on Windows by any gate.
- Trigger: a Windows-specific API change (Job Object, WSL probe) breaks real Windows behavior while all gates stay green.
- Expected: at least one CI job on windows-latest running the suite (the repo's own origin machine was Windows).
- Actual: only ubuntu. The win32 tests honestly verify degradation contracts off-Windows, but never the real containment behavior.
- Impact: the platform README:44 tells users to use has no automated verification; weaker-than-documented Windows isolation could regress silently.
- Recommended fix: windows-latest job (dev shape); macOS optional.
- Missing test: a Windows matrix job executing the real `_win32` paths.

### [F-22-04] Version is not single-sourced: two canonical sources plus ~15 code literals and 4 image-tag literals, nothing ties them
- Severity: Medium
- Confidence: confirmed
- Category: consistency
- Component: packaging + deployment images
- Location: pyproject.toml:7 (`version = "4.1.0"`) vs `src/paa/__init__.py:10` (`__version__ = "4.1.0"`) — no `dynamic` version, and no test asserts they agree; further literals: src/paa/chat/loop.py:1037, src/paa/mcp/host.py:394, src/paa/skills/adapters/mcp.py:170, src/paa/pipelines/slots.py:222,244,307,349,399,439,490, src/paa/pipelines/builtin.py:765, src/paa/pipelines/compose.py:687, src/paa/coder/pipeline.py:662, src/paa/improve/pipeline.py:887-888, src/paa/observe/bundle.py:309, src/paa/observe/observer.py:346, src/paa/observe/pipeline.py:320; image tags `paa/base_worker:v4.1`: src/paa/sandbox/docker_backend.py:91, src/paa/ledger/events.py:213, src/paa/storage/relational/schema_sqlite.sql:58, schema_postgres.sql:69, deploy/worker/Dockerfile:2,28; `paa/runtime:4.1`: docker-compose.yml:67,86, Dockerfile.embed:58, ci.yml:560. Tests hardcode the same strings (tests/pipelines/test_builtin.py:121, tests/deployment/test_dockerfile_embed.py:31).
- Root cause: version bumps are manual multi-site edits. The only lock that exists is the Dockerfile.embed FROM-pin test — which itself hardcodes "4.1", so it *fails loudly* on a bump but propagates nothing.
- Trigger: a version bump (e.g. 4.2) that updates pyproject but misses `__init__.py` or any image tag.
- Expected: one source of truth; the pipeline compatibility gate (src/paa/pipelines/packages.py checks manifests against the running version) and the wheel metadata agree.
- Actual: wheel metadata comes from pyproject; runtime compat checks and `paa version` come from `__init__.py`; the recorded `allocated_worker_image` comes from the SQL defaults. A drift produces a package whose metadata and self-reported version disagree, and compose/Dockerfile.embed/ci.yml silently keep building the old-tagged image.
- Impact: split-brain versioning risk at every release; pipeline compat decisions computed against a stale number.
- Recommended fix: hatch `dynamic = ["version"]` from `paa.__version__` (or vice versa) + a conventions test asserting pyproject version == `paa.__version__` (and optionally that image tags embed the current major.minor).
- Missing test: a version-agreement conventions test.

### [F-22-05] No lockfile; all dependency constraints are open-ended minimums resolved fresh on every run
- Severity: Medium
- Confidence: confirmed
- Category: dependency compatibility / reproducibility
- Component: pyproject + CI + Dockerfile wheelhouse
- Location: pyproject.toml:20-33 (core deps: `pydantic>=2.9`, `pydantic-settings>=2.6`, `aiosqlite>=0.20`, `numpy>=1.26`, `zstandard>=0.23`, `structlog>=24.4`, `typer>=0.12`, `rich>=13.9`, `httpx>=0.27`, `python-dotenv>=1.0` — no upper bounds anywhere in :20-101; extras at :37-62 same form); no uv.lock/requirements lock exists at repo root (glob verified); .github/ contains only `workflows/` — no dependabot/renovate config; CI installs with plain `pip install -e ".${extras}"` (ci.yml:357) and the Docker wheelhouse re-resolves per pyproject-invalidating build (Dockerfile:104).
- Root cause: the repo deliberately pins *images* by digest but not *python dependencies*; every CI run and every image build resolves today's latest allowed versions.
- Trigger: an upstream release (pydantic, numpy, fastapi, hypothesis…) that changes behavior or breaks — CI flips red with no repo change, or stays green while behavior drifts from the last audited resolution.
- Expected: reproducible installs, or a documented policy for dependency churn.
- Actual: green CI proves only the resolution that ran that day; the Dockerfile's own comments call the wheelhouse "every dependency wheel, once" (Dockerfile:9-12) but the wheel *set* is not frozen.
- Impact: non-reproducible images, flaky-gate risk, and audit results (including this one) attached to a moving target.
- Recommended fix: commit `uv.lock` and install `--locked`/`--frozen` in CI and in the wheelhouse builder; keep `>=` minimums for consumers, lock for build reproducibility.
- Missing test/process: a lockfile + CI installs gated on it (the embed job's `pip check` verifies consistency of the *resolved* set, not its identity).

### [F-22-06] `paa/base_worker:v4.1` and `paa/toolbox:v1` are never built by any gate
- Severity: Medium
- Confidence: confirmed
- Category: testing / deployment
- Component: deploy/worker, deploy/toolbox, CI
- Location: .github/workflows/ci.yml:581-622 (embed-image job builds only `Dockerfile` and `Dockerfile.embed`); grep for `deploy/worker|deploy/toolbox|base_worker|toolbox` across tests/** and .github/** — **no matches**; AGENTS.md:268-272 ("Two container images, both built from this repo"); src/paa/sandbox/docker_backend.py:91 (`DEFAULT_IMAGE = "paa/base_worker:v4.1"`) — the image every containerised plan step runs in.
- Root cause: the CI image job exists to assert the embeddings separation (ADR-0042) and stops there; the worker/toolbox Dockerfiles (deploy/worker/Dockerfile:31 digest-pinned base; deploy/toolbox/Dockerfile:66,69 two digest-pinned bases, node-copy glibc guard at :90) have no build verification anywhere — no CI step, and no deployment test even reads them.
- Trigger: any break in those Dockerfiles (base digest rotated away upstream, apt failure pattern change, the node symlinks) lands on the operator's `docker build` at deploy time.
- Expected: green CI means every image the deployment contract names can be built.
- Actual: only the runtime and embed images are proven buildable; the sandbox worker image — the untrusted-workload boundary — and the MCP toolbox are not. The DockerSandbox tests never touch a real daemon (all `docker` calls go through the monkeypatched `_exec` seam, tests/sandbox/test_docker_backend.py:12).
- Impact: a broken plan-step image = the containerised sandbox path is down on a fresh deployment, discovered after compose is up.
- Recommended fix: extend the CI image job with `docker build deploy/worker` and `docker build deploy/toolbox` (+ a trivial `docker run` smoke of each image's own CMD).
- Missing test: CI build job for the two deploy images.

### [F-22-07] docker-compose.yml is never validated as Compose/YAML by any gate
- Severity: Medium
- Confidence: confirmed
- Category: testing
- Component: tests/deployment + CI
- Location: tests/deployment/test_compose_config.py:15-18 ("No YAML parser is needed — and none is wanted") with the hand-rolled reader at :104-157; tests/deployment/test_compose_env.py:143-205 (a second hand-rolled reader); tests/deployment/test_fetch_images.py (a third, independent Python reader); grep for `docker compose|compose config` across .github/, tests/, scripts/ — **no matches** (CI's only docker invocations are build/run assertions, ci.yml:965-1023).
- Root cause: the design intentionally avoids PyYAML (not a dependency) and holds the readers to the file via parity tests — but all readers are line-regex based and can agree on a file Compose itself would refuse (a YAML syntax error, a mis-indented block both regex readers skip, a key shape none of them model).
- Trigger: a syntactically broken or structurally unexpected docker-compose.yml edit.
- Expected: `docker compose -f docker-compose.yml -f docker-compose.gvisor.yml config -q` (needs no services, runs on ubuntu-latest) somewhere in the gate.
- Actual: no gate ever asks Compose to parse its own deployment file; ADR-0030's "the compose file is the single source of truth" (:75) is enforced against hand-rolled readers only.
- Impact: a deployment-entrypoint syntax error ships green; the operator finds it at `docker compose up`.
- Recommended fix: one CI step running `docker compose config -q` over both files (it would also validate the merge ADR-0030 describes); the three text readers keep their contract roles.
- Missing test: a compose-parse CI step.

### [F-22-08] The path:line lock's admitted blind spot has live instances in docs/development
- Severity: Low
- Confidence: confirmed
- Category: docs / testing
- Component: tests/conventions/test_docs_references.py + docs/development
- Historical location in the pre-rewrite testing guide (retained as audit provenance, not a live line anchor; the guide was subsequently replaced): `docs/development/testing-and-quality.md` (then-current line 14) cited `AGENTS.md:16` for the verify-order block (actual: AGENTS.md:22-28; line 16 is a sentence about the dev extra); :59 cites `AGENTS.md:92` for the Hypothesis rule (actual :183-187); :103-104 cites `AGENTS.md:97` for observability coverage (line 97 is the storage-parity heading); :123 cites `AGENTS.md:144` (settings-prefix bullet; actual stale-refs note at AGENTS.md:328-329); docs/development/developer-workflow.md:23 cites `config.py:45` for PAA_HOME (line 42 is `"dotenv_value",`); :74-75 cites `AGENTS.md:108` for the ScriptedModel reference (actual :216); :88 cites `core/types.py:273` for `TERMINAL_EVENTS` (line 273 is a discriminator comment); :99 cites `AGENTS.md:124` for the comments-why rule (actual :231-233); :103 cites `AGENTS.md:41` for the EventType checklist (actual :88-91); testing-and-quality.md:48-49 cite `config.py:1763`/`config.py:1763` for `reset_settings_cache`/`reset_dotenv_cache`.
- Root cause: exactly the failure mode AGENTS.md:393-397 warns about (a rule inserted mid-file renumbers a dozen citations) and test_docs_references.py:52-60 documents as beyond the lock — "wrong without being broken". The `PINNED_ANCHORS` table (:130-173) covers architecture/module docs only, not docs/development.
- Trigger: any reader following these citations lands on unrelated content; AGENTS.md's own line-number promise erodes.
- Expected: content pins (or a sweep) for the docs/development citations.
- Actual: 9 stale citations verified against the current checkout (contents compared by this audit).
- Impact: Low — docs trust, not behavior.
- Recommended fix: re-point the nine citations and add docs/development entries to `PINNED_ANCHORS`.
- Missing test: content pins for the docs/development citations (the mechanism already exists — `PINNED_ANCHORS`).

### [F-22-09] ADR-0019's consequence section is stale in the opposite direction: it understates today's coverage
- Severity: Low
- Confidence: confirmed
- Category: docs
- Component: docs/adr/0019-docker-server-deployment.md
- Location: docs/adr/0019:88-92 — "The server path is correct-by-construction, **not yet integration-tested here** … Docker is not installed on the dev box … `PostgresDatabase`, `S3BlobStore` and the Compose stack are unit-tested against stubs/mocks".
- Root cause: the ADR predates the live-server suites and CI. Today: `PostgresDatabase` runs against a real postgres:16 service in CI (tests/storage/test_postgres_migrations.py:74-85 + ci.yml:129-145, env :237), `S3BlobStore` runs against two real S3 servers (tests/storage/test_s3_live.py:130-142 + ci.yml:167-209), and CI builds the runtime image (ci.yml:965).
- Trigger: a reader (or reviewer) trusting the ADR concludes the server backends are stub-tested only.
- Expected: an amendment note (the file format supports one — ADR-0030 carries three).
- Actual: unamended. The one part of :88-92 still true is the part that matters most: the queue's server backend remains untested (see F-22-01).
- Impact: Low — documentation trust; also masks *where* the real gap is.
- Recommended fix: amend ADR-0019's Consequences with the live-suite additions and an explicit pointer that redis remains gate-untested.
- Missing test: n/a (docs).

### [F-22-10] pytest "strict" config is almost complete: `xfail_strict` is unset and CI re-spells strictness by hand on every addopts override
- Severity: Low
- Confidence: confirmed
- Category: testing / consistency
- Component: pyproject pytest config + CI pytest step
- Location: pyproject.toml:120 (`addopts = "-q --strict-markers --strict-config"`), :121-132 (markers), :133 (`filterwarnings = ["error::DeprecationWarning:paa.*"]`) — but no `xfail_strict` anywhere in pyproject (grep verified); the suite's single xfail is tests/agents/test_policy.py:161 and XPASSes silently today; ci.yml:397-404 + :452 override `addopts` and must re-spell `--strict-markers --strict-config` manually each time (the comment at :400-404 acknowledges the hazard); scripts/status.py:88 uses `-o addopts=""` (collection only — harmless).
- Root cause: strictness lives in two places (pyproject addopts + each CI override) instead of in ini options that survive overrides (`-o addopts=` does not drop `filterwarnings` or marker registration, only addopts — the CI comment correctly identifies what must survive).
- Trigger: a future override that forgets the flags silently drops marker enforcement; an XPASSing xfail hides a fixed bug.
- Expected: `xfail_strict = true` (matching the repo's own "a suite that skips says nothing" ethos) and CI strictness derived, not re-spelled.
- Actual: XPASS = pass; strictness duplicated at each override site.
- Impact: Low.
- Recommended fix: set `xfail_strict = true` in `[tool.pytest.ini_options]`; optionally a conventions test pinning the CI pytest spelling to the pyproject addopts.
- Missing test: none critical; the conventions suite could pin the CI flags.

### [F-22-11] ADR-0042 describes CI running the real-embedder parity suite inside the embed image; CI does not
- Severity: Low
- Confidence: likely
- Category: docs / consistency
- Component: docs/adr/0042 + CI embed-image job
- Location: docs/adr/0042:61-67 — "CI asserts the separation. Inside the embed image, `import sentence_transformers` succeeds … the real-embedder parity suite (the A5b criterion) **runs only inside the embed image**, and its skip in a base-image run is logged"; the actual job (ci.yml:964-1095) performs four `docker run` assertions (torch-free :1013-1022, hash-fallback marker :1027, import :1041, `pip check` :1043-1049) and never runs pytest inside `PAA_EMBED_IMAGE`; the parity suite itself (tests/storage/test_vector.py:1048, `requires_embeddings`) runs on the *host* in the gate's `all` shape.
- Root cause: the ADR's CI description was written broader than the implemented job.
- Trigger: a reader auditing the embed image's real-embedder behavior (model download/selection inside the image) would assume it is CI-proven.
- Expected: either the job runs the parity suite inside the image, or the ADR says only the import/pip-check separation is CI-proven.
- Actual: divergence between ADR text and workflow.
- Impact: Low — the load-bearing separation (base torch-free, embed has the real backend) IS asserted; the unclaimed part is the in-image parity run.
- Recommended fix: amend ADR-0042:61-67 to match the job, or add a `docker run $PAA_EMBED_IMAGE pytest tests/storage/test_vector.py -m requires_embeddings` step.
- Missing test: the in-image parity pytest run.

## Tests inspected

- tests/deployment (6 files; 93 test functions in the directory): compose-config (settings-resolution/parity tests incl. the host-path-map regression and boot-probe bound), compose-env (credential-guard/documentation tests, role-based credential comparison), daemon-config (JSON/known-directive/host-uds triple agreement), dockerfile-embed (5 static locks), fetch-images (compose↔script parity over a shape corpus, stub-docker behaviours, digest-on-RepoDigests-not-Id), live-server-pass (18 tests against scripted fakes — green path, every refusal shape, fail-closed sequencing, loopback edge).
- tests/integration (2 files, real runtime): conftest fixtures + 13 end-to-end tests across lifecycle, recovery, human gates, security, token ceiling, schema-validation integrity, zero-network posture, idempotent boot.
- tests/conventions (3 files): import-conventions lock (six halves; tolerance table self-verifying against the tree), docs-references lock (mechanical + pinned anchors + non-vacuity), markdown-links lock (scope drift pinned against the other lock).
- tests/storage/test_queue.py (redis sections — the finding), test_s3_live.py (marker+server guard, labelled servers, distinguishability test), test_postgres_migrations.py (`requires_postgres` + DSN guard, creates/drops its own DB).
- tests/api|tui|attest conftests (whole-directory importorskip guards), tests/sandbox/test_docker_backend.py (seam-based, no live daemon), tests/sandbox/test_win32.py (platform-constant flipping contract tests), tests/pipelines/test_examples.py (examples contract/registration/install).
- Enforced by conventions: RelationalBackend resolution, TYPE_CHECKING classification, docs path:line existence, markdown link targets+anchors, JSON-schema keyword table. **Not enforced anywhere**: the AGENTS.md:173-174 "marker + guard" convention for extras-gated suites (no test checks that a live-server suite carries its `requires_*` marker — the hole F-22-01 fell through), CI-workflow↔pyproject agreement (tooling derivation is code, not locked), version single-sourcing.

## Conclusions

1. **AGENTS.md's CI claims are truthful.** Every documented gate (three commands, install-shape matrix, minimal-shape mypy exclusion, postgres + two S3 service containers with the exact env spellings, no Makefile/no pre-commit) exists in `.github/workflows/ci.yml` and matches the documentation in detail. No gate lies in its name. No `continue-on-error`, no `if: always()`, no `|| true` — no job fakes success; all actions are SHA-pinned; all pulled images digest-pinned.
2. **The service containers are real, not mocked** — and unusually good: two *different* S3 implementations to prevent same-mind agreement, per-run DB/bucket creation on a server-named DSN/endpoint, digest pins, health checks.
3. **tests/integration and tests/deployment are genuinely strong** (real runtime, fail-closed harness semantics, credential `:?` guards, settings-resolution locks). The deployment story's weakest link is not what is tested but what is never executed: **redis (F-22-01)** — the one server backend whose behavioral tests are permanently skipped, and which is also the compose topology's default. This confirms and sharpens wave-4 agent-21 from the CI side.
4. **The gate's remaining holes are coverage-shaped, not honesty-shaped**: one Python version, one platform, no lockfile, two unbuilt deploy images, an unvalidated compose file, and a duplicated version. None is hidden — each is visible by reading ci.yml/pyproject — but "green CI" currently proves less than the repo's stated invariant ("green CI must mean every documented gate ran") suggests for the deployment path.
5. **tests/conventions is exemplary** in mechanism (non-vacuity tests, self-verifying tolerance tables, pinned anchors) and honest about its blind spot — which this audit then populated with nine concrete instances (F-22-08).

## Unresolved concerns

1. Whether `paa/base_worker:v4.1` and `paa/toolbox:v1` currently build at all — no gate or test can answer; needs one operator/CI build (F-22-06).
2. Whether `runtime._try_queue` silently degrades the compose topology to the sqlite queue when redis is misconfigured (AGENTS.md:105-106: factories "degrade, they never raise") — cross-module with agent-21; if true, the untested backend (F-22-01) is also skippable at runtime in the shipped topology, silently.
3. The actions/checkout SHA `3d3c42e5…` labelled "v7.0.1" and setup-python `6d4fd22b…` "v7.1.0" (ci.yml:250,257) — the pinning practice is right, but this audit cannot verify offline that the SHAs correspond to the labelled releases (supply-chain assertion, not verifiable here).
4. Dockerfile.embed installs the tree's current source over whatever local `paa/runtime:4.1` exists; outside CI, a stale local tag yields a derived image mixing old base deps with new source (`pip check` catches dependency inconsistency, not provenance) — flagged for the deployment-docs owner.
5. `docs/deployment/docker.md` (1,068 LOC) was sampled only at the sections the deployment tests cite; a full read is delegated to whoever owns the deployment-docs slice.
6. Whether numpy>=1.26 / pydantic>=2.9 etc. actually install on Python 3.11 and 3.13 (F-22-02) cannot be verified offline; it is exactly what the missing matrix job would answer.
