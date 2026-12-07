---
name: paa-sandbox-change
description: Use when touching a sandbox backend, container launch, child environment, work budgets, or Docker image builds in this repository.
---

# Sandbox changes

## Two invariants a change must not break

- **The container's uid is never 0, and `--user` is always passed.** Omitting the flag
  means "whatever the image says", and an image that says nothing runs as root. The uid
  is the workspace owner when known and not root, otherwise the image's declared user,
  otherwise `10001:10001`. A root-owned workspace must not select `--user 0:0`.
- **The isolation level and `memory_enforcement` follow the *effective* runtime**, not
  the requested one. A host that asks for `runsc` but has not registered it runs under
  `runc` with a real cgroup cap, and the record must say `"cgroup"` - and `NAMESPACE`
  rather than `VM`.

## The child environment is built from scratch

`build_child_env` sets `PATH=/usr/local/bin:/usr/bin:/bin` deliberately. The host's
`PATH` leaks the developer's toolchain and can put an attacker-writable directory ahead
of the system ones. Never widen it to make a test pass; a host without `python` in a
system directory is a broken host, not a broken sandbox.

## Selection and degradation

- The backend modules are `subprocess_backend.py`, `docker_backend.py`, `wsl_backend.py`
  and `dryrun_backend.py`, all built on `base.py`'s contract.
  `runtime.py::_acquire_sandbox` bounds its probe at 30 seconds
  (`_SANDBOX_PROBE_BOUND_SECONDS`, deliberately above the backends' own 20 s/15 s
  healthcheck timeouts), then falls back to subprocess. The factory logs the
  degradation; it never raises.
- Never import a heavy dependency at module scope in a core path.

## The Docker deployment's footguns

- The daemon holds the Docker socket (ADR-0024). The socket's GID must be a
  supplementary group of the container user: `docker-compose.yml` passes
  `group_add: ["${DOCKER_GID:-999}"]`; set `DOCKER_GID=$(stat -c %g /var/run/docker.sock)`.
- Under gVisor the daemon also needs `runtimeArgs: ["--host-uds=all"]` - a bind-mounted
  Unix socket does not pass through by itself. Both socket spellings are listed because
  `/var/run` is a symlink to `/run` on the host but not necessarily in the container. Keep
  `deploy/docker/daemon.json`, `docker-compose.gvisor.yml`, and `docs/deployment/docker.md`
  in step.
- The socket is host root. That is deliberate, recorded, and reversible - but a daemon
  compromise is a host compromise. Do not "simplify" it away without an ADR.

## Image builds are network-fragile by nature

Every network operation in every Dockerfile retries; only a persistent failure stops a
build.

- apt: `-o Acquire::Retries=10` on both `update` and `install`.
- pip: `PIP_RETRIES=10`, `PIP_TIMEOUT=120`, plus an outer `retry()` shell loop (5
  attempts, growing backoff) - pip's own retry covers a request that failed mid-flight,
  the loop covers a download pip considered complete and turned out not to be.
- Plain downloads: the same retry loop, and verify the SHA-256 *after* the download.

The runtime image is three stages: `wheelhouse` (wheels extracted from the project's own
metadata with `tomllib`, never a hand-maintained list), `builder` (installs from it with
`--no-index`, i.e. offline, then `pip check`), `runtime` (venv, Docker client, non-root
user). Do not "simplify" the builder back to a networked `pip install`: the offline
install is what turns a stale wheelhouse into a build failure instead of a broken image.

## Verify

`tests/sandbox/` covers the invariants, including the kill -9 drills and the budget
tests; run it plus the gate (`paa-quality-gate`). `docs/modules/sandbox.md` records the
measured truth - update it when behavior changes.
