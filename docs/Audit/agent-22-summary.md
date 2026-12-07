# Agent 22 Audit Summary — CI, Integration Tests, Install Shapes & Dependency Compatibility

**Full report:** `agents/agent-22-ci-deps.md` (34,938 bytes) · **Skill:** `skills/agent-22-ci-deps/SKILL.md`

## Scope
Audit the CI workflow against the documented verification gates, integration coverage, dependency pinning/extras matrix, and whether green CI actually proves the gates were run.

## Assigned primary scope
- .github/
- pyproject.toml
- tests/integration/
- tests/deployment/
- tests/conventions/
- Dockerfile
- Dockerfile.embed
- docker-compose.yml
- docker-compose.gvisor.yml
- deploy/
- examples/

## Files reviewed (report lists ~60 referenced entries; exact list in full report)

## Findings summary
**Total: 11** — Medium: 6, Low: 4, High: 1

## Key findings
- **F-22-01** — Redis queue backend — the compose deployment's default dispatch backend — is never executed by any gate
- **F-22-02** — Python version matrix is a single version; `requires-python >=3.11` is tested only on 3.12
- **F-22-03** — No platform jobs: the documented Windows setup path and sandbox are never run by CI
- **F-22-04** — Version is not single-sourced: two canonical sources plus ~15 code literals and 4 image-tag literals, nothing ties them
- **F-22-05** — No lockfile; all dependency constraints are open-ended minimums resolved fresh on every run
- **F-22-06** — `paa/base_worker:v4.1` and `paa/toolbox:v1` are never built by any gate
- **F-22-07** — docker-compose.yml is never validated as Compose/YAML by any gate
- **F-22-08** — The path:line lock's admitted blind spot has live instances in docs/development
- **F-22-09** — ADR-0019's consequence section is stale in the opposite direction: it understates today's coverage
- **F-22-10** — pytest "strict" config is almost complete: `xfail_strict` is unset and CI re-spells strictness by hand on every addopts override
- **F-22-11** — ADR-0042 describes CI running the real-embedder parity suite inside the embed image; CI does not

## Tests inspected
- tests/deployment (6 files; 93 test functions in the directory): compose-config (settings-resolution/parity tests incl. the host-path-map regression and boot-probe bound), compose-env (credential-guard/documentation tests, role-based credential comparison), daemon-config (JSON/known-directive/host-uds triple agreement), dockerfile-embed (5 static locks), fetch-images (compose↔script parity over a shape corpus, stub-docker behaviours, digest-on-RepoDigests-not-Id), live-server-pass (18 tests against scripted fakes — green path, every refusal shape, fail-closed sequencing, loopback edge).
- tests/integration (2 files, real runtime): conftest fixtures + 13 end-to-end tests across lifecycle, recovery, human gates, security, token ceiling, schema-validation integrity, zero-network posture, ide...

## Conclusions
1. **AGENTS.md's CI claims are truthful.** Every documented gate (three commands, install-shape matrix, minimal-shape mypy exclusion, postgres + two S3 service containers with the exact env spellings, no Makefile/no pre-commit) exists in `.github/workflows/ci.yml` and matches the documentation in detail. No gate lies in its name. No `continue-on-error`, no `if: always()`, no `|| true` — no job fakes success; all actions are SHA-pinned; all pulled images digest-pinned.
2. **The service containers are real, not mocked** — and unusually good: two *different* S3 implementations to prevent same-mind agreement, per-run DB/bucket creation on a server-named DSN/endpoint, digest pins, health checks.
3. **tests/integration and tests/deployment are genuinely strong** (real runtime, fail-closed harness semantics, credential `:?` guards, settings-resolution locks). The deployment story's weakest link is not what is tested but what is never executed: **redis (F-22-01)** — the one server backend whose behavioral tests are permanently skipped, and which is also the compose topology's default. This confirms and sharpens wave-4 agent-21 from the CI side.
4. **The gate's remaining holes are coverage-shaped, not honesty-shaped**: one Python version, one platform, no lockfile, two unbuilt deploy images, an unvalidated compose file, and a duplicated version. None is hidden — each is visible by reading ci.yml/pyproject — but "green CI" currently proves less than the repo's stated invariant ("green ...
