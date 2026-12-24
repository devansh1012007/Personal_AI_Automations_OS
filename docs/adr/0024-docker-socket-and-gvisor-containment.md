# ADR-0024: The daemon holds the Docker socket, and tool containers run under gVisor

## Status

Accepted; amended 2026-12-22 after issue #52 exposed the daemon's gVisor DNS incompatibility.

*Amended 2026-12-21 by the issue #52 fix (`fix(52): keep the gvisor sandbox posture
— daemon off runsc, workers pinned; docs+tests`, riding PR #76). One accepted
consequence below stated that the `docker-compose.gvisor.yml` override runs the
daemon under `runsc`; it does not any more. The amendment at the end of this
record restates that consequence and its reason; everything else stands.*

## Context

RFC §13 specifies gVisor (`runsc`) as the containment substrate for anything the runtime
executes on the runtime's behalf, and ADR-0006 made the sandbox backend pluggable because
the machine the runtime was first built on could not run gVisor at all. ADR-0019 then
introduced the Docker server topology, whose `DockerSandbox` requests `--runtime=runsc`
*when the daemon reports it registered* and reports `IsolationLevel.VM` only when that is
true.

Two things were left unbuilt, and both are prerequisites for the tool surface the user
asked for (MCP servers and plugins whose tool executions stay inside a container):

**1. The daemon could not launch a container at all.** The `paa` runtime image is
`python:3.12-slim` with no Docker client, and `docker-compose.yml` mounted only the `paa`
data volume — no `/var/run/docker.sock`. The `DockerSandbox` backend was therefore
unreachable in the server topology: the code was correct, and the deployment could not
exercise it. Separately, `DockerSandbox.DEFAULT_IMAGE` named `paa/base_worker:v4.1`, and
**no Dockerfile in the repository built that image** — the recorded default and the
executed default were the same string pointing at nothing.

**2. There was no "the tool is contained" story to point at.** The plan in
`docs/MCP_AND_PLUGINS.md` requires every third-party tool execution — an MCP server, a
plugin command — to happen inside a gVisor container, with the host only ever speaking a
protocol to it. That needs three things the deployment did not have: a container image
that can host an MCP server, a container runtime the daemon can ask for, and a daemon
that can reach the Docker daemon at all.

The initial choice was explicit: the socket in the `paa` container (simple, effectively
host root), the daemon itself under `runsc`, the official gVisor release, and HTTP-transport
MCP alongside stdio. Issue #52 later superseded the daemon-runtime part of that choice:
the pinned gVisor sandbox network stack cannot reach Docker's embedded DNS on the
user-defined Compose network, so putting the daemon under `runsc` prevents it from
resolving its backing services. Socket placement, the official release, and MCP transport
choices remain unchanged.

## Decision

**The `paa` container mounts `/var/run/docker.sock` and carries the Docker client.**

- The client is Docker's **official static build**, pinned by SHA-256 and verified at
  image-build time — never a hand-dropped binary of unknown provenance, and never an apt
  package. The static build is used rather than `docker-ce-cli` for two reasons that are
  about the future, not the present: a package version is spelled per distribution release
  (`5:29.9.1-1~debian.13~trixie`), so pinning one couples the image to a codename, and
  Docker's `stable` channel prunes old package versions, so a pinned package version
  eventually stops existing and the build breaks for a reason that has nothing to do with
  this code. The static tarball is architecture-independent of the distro and Docker keeps
  it. Docker publishes no checksum for the static tarballs, so the digest is recorded in
  the Dockerfile — the same trust model as every other pinned download, and a strictly
  stronger one than "apt installed whatever was newest this morning". The daemon package is
  deliberately not installed: this container talks to the host's daemon, it does not run
  one.
- The socket's group GID is added to the container's `paa` user as a supplementary group
  (`group_add`), because the socket is `root:<docker-gid>` mode `0660` and the container's
  uid 10001 is not in the host's `docker` group. The GID is **configuration** (`DOCKER_GID`),
  not something baked into the image, because it is a property of the host.
- **The socket is host root and that is accepted deliberately.** Anyone who can talk to it
  can start a privileged container on the host. The mitigations are that the daemon is the
  only holder, the daemon runs as a non-root user with no capabilities of its own, and
  the containers it launches are hardened (`--read-only`, `--cap-drop ALL`,
  `--no-new-privileges`, and `--network none` whenever the network is denied). The
  alternative — a socket proxy exposing only the container verbs — was considered and
  deferred; the executor-sidecar design (the daemon never holds the socket at all) is the
  real fix and is more work.

**gVisor is registered with the Docker daemon, with the host Unix socket named
explicitly.**

```json
{ "runtimes": { "runsc": {
    "path": "/usr/local/bin/runsc",
    "runtimeArgs": [
      "--host-uds=all" ] } } }
```

The `runtimeArgs` are not decoration. gVisor does not let a container open a host Unix
socket merely because it was bind-mounted in; the permission must be given to the
*runtime*. Without it, the Docker client inside the `paa` container fails with a
permission error that reads like a socket problem and not like a gVisor problem, and the
whole gVisor path looks half-working. This is the single most likely way to get the
deployment wrong, which is why `deploy/docker/daemon.json` carries it and
`docker-compose.gvisor.yml` documents it.

**The flag's spelling changed, and the old one fails in a way that misleads.** The
pinned build (`release-20261012.0`) spells the permission `--host-uds` and takes a
*category* — `none|open|create|all` — rather than a path. The older `--hostuds=<path>`
is gone: a runtime handed it exits 2 with "flag provided but not defined", and the
daemon reports `failed to create shim task … did not terminate successfully: exit
status 2`. The daemon does **not** validate a runtime's flags when it registers one,
so `docker info` lists `runsc` and the deployment looks configured while nothing can
start. A registration that lists a runtime is therefore not evidence that the runtime
works; the evidence is a container that starts under it.

Four files carry the flag — `deploy/docker/daemon.json`, `docker-compose.gvisor.yml`,
`docs/deployment/docker.md` and `docs/MCP_AND_PLUGINS.md` — and they must agree; a test
asserts that the first three carry the same one, and that the removed spelling is
absent.

**The installation is more than one binary.** The release tarball ships `runsc`
*and* a `gvisor-bin/` directory of sidecars — `gvisor_sentry`, `checkpointgofer`,
`runsc-fd-parking`, `runsc-metric-server` — and the tarball's own
`containerd-shim-runsc-v1`. `runsc` looks for the sentry next to itself, at
`<dir-of-runsc>/gvisor-bin/gvisor_sentry`, and a runtime with no sentry beside it
fails with `sidecar "gvisor_sentry" not usable: stat …: no such file or directory`.
Installing only `runsc` — which is what the procedure used to say — therefore produces
a runtime that is registered and cannot start a container. The whole set goes in.

**`deploy/docker/daemon.json` is plain JSON, and the explanation lives beside it.** The
Docker daemon has no comment syntax and *refuses to start* on a top-level key it does not
recognise — so a `_comment` key in that file would stop the host's Docker the moment an
operator followed the documented install procedure. The prose is in
`deploy/docker/README.md`, and `tests/deployment/test_daemon_config.py` asserts that every
top-level key is one the daemon knows.

**Two container images, with different jobs.**

- `paa/base_worker:v4.1` (`deploy/worker/Dockerfile`) — the image the sandbox backend
  launches for a *plan step*. It runs untrusted work, so it is deliberately minimal.
- `paa/toolbox:v1` (`deploy/toolbox/Dockerfile`) — the image MCP servers and plugin
  commands run in. It carries a Node runtime, because the overwhelming majority of
  published MCP servers are npm packages started with `npx`. The `paa` package is
  **not** installed in it: a plugin that imported it would expect a database connection
  and a ledger handle, and the container has neither.

Both run as a non-root uid, and the sandbox backend passes `--user` derived from
the workspace's owner, so the container can write the workspace it is given
without running as container-root. (Before Phase 0, the container ran as the
image's default — root — and the `--user` flag did not exist; both the
Dockerfiles and this ADR claimed otherwise, and the review caught it.)

**The container's uid is never 0, and the flag is never omitted.** `--user` is always
passed. Omitting it means "whatever the image says", and an image that says nothing runs
as root — so the flag is an invariant rather than a convenience. The uid is the
workspace's owner when that owner is known and not root; otherwise the image's own
declared user, when it declares one that is not root; otherwise the uid every image in
this repository ships. A **root-owned workspace** is refused at the first step:
`--user 0:0` would put the workload back in container-root, and the exact harm `--user`
exists to prevent — root-owned files in a directory the operator owns — is what would
happen. The first draft of this ADR said "not as root" without saying what happens when
the workspace *is* root-owned, and the review caught that too.

**The data directory is a host bind mount, not a named volume.** The Docker
daemon resolves a bind mount's source against the *host* filesystem, so the
workspace path the runtime knows is not the path the daemon must be given. With
a named volume that path cannot be translated at all, and the failure is silent:
the daemon creates an empty, root-owned directory in its place and the workload
runs against nothing. The fix is two halves — a host bind mount at a known path
(`PAA_DATA_DIR`), and `PAA_SANDBOX__HOST_PATH_MAP` telling the backend how to
translate the runtime's view into the host's.

The map is a **string**, not a tuple of pairs, and that is load-bearing.
`pydantic-settings` decodes a complex-typed field from an environment variable as JSON,
so a tuple field would demand `[["/data","/srv/paa/data"]]` in the environment. The
compose file said `/data=/srv/paa/data` — the obvious spelling — and the result was a
settings error at import: the container died before it could serve a request, and before
it could run the `paa doctor` that would have explained why. The field is therefore a
plain string with `NoDecode`, parsed by the settings layer, and a malformed entry is
reported by the doctor rather than raised at import. It is still **strict** at the point
of use: a broken entry refuses the run rather than being skipped, because a skipped entry
means the daemon is handed the runtime's own path and answers by creating an empty,
root-owned directory in its place.

**Three networks, declared before any tool container exists.** `paa_net` (the runtime and
its substrate, with external routing for model escalation), `paa_tools` (`internal: true`
— a container attached only to it has *no* external routing at all), and
`paa_tools_egress` (egress, but never `paa_net`). A tool container joins **exactly one**
of the last two; a container on both would route its egress through the wrong one.

Compose creates only the networks a service attaches to, so `paa_tools_egress` is
*declared* but materialises only once something joins it — and the tool containers are
launched by the runtime through the Docker API, not by Compose, so the runtime creates
the network it needs. The declaration is the reservation; the creation is the tool
layer's job.

**A networked container names its network.** `SandboxSpec.network` and
`SandboxSettings.default_container_network` exist so that "has network access"
is not the same thing as "is on the Docker default bridge" — the default bridge
reaches the host's gateway address and the internet, which is more than
"networked" implies. The backend names the network explicitly and refuses to
start a container on a network that does not exist, rather than letting Docker
fail with a message that reads like a workload error.

## Consequences

**The daemon can now launch containers, and `paa doctor` can prove it.** The runtime owns
the sandbox as a first-class attribute (`Runtime.sandbox`) rather than being reached for
through the worker's private `_sandbox`, and `Sandbox.diagnose()` reports the container
runtime, whether the daemon actually has it, and the image — the three facts that decide
what containment a run gets. A backend that reports `NAMESPACE` because `runsc` was asked
for and is not registered now *says so*, instead of looking like a weaker configuration
choice.

**The socket is the weakest link in the chain.** It is a deliberate, recorded, and
reversible decision, but it is real: a compromise of the `paa` daemon is a compromise of
the host. The path to removing it is the executor sidecar, in which the daemon talks to a
service that owns the socket over the loopback API and never holds it itself.

**Issue #52 narrows the original gVisor decision.** On the pinned `release-20261012.0`
with its default sandbox network stack, a container cannot reach Docker's embedded DNS
at `127.0.0.11` on the user-defined `paa_net` bridge. Running the daemon under `runsc`
therefore prevents it from resolving Postgres, Redis, Qdrant and SeaweedFS and causes a
boot crash-loop. The Compose override leaves the daemon on Docker's default runtime and
continues to request `runsc` for the worker containers through
`PAA_SANDBOX__CONTAINER_RUNTIME`. This is a documented containment trade-off: worker
executions remain behind gVisor, but the daemon's own syscall surface is not bounded by
gVisor while it holds the Docker socket. Revisit the daemon runtime only when a supported
runsc network mode can resolve Compose service names, or when the executor sidecar removes
the daemon's direct socket access. See `docs/deployment/docker.md` and issue #52.

> **Amended.** The parenthetical was true when this record was written and is not true
> now: the override deliberately does **not** run the daemon under `runsc` — under
> gVisor's sandbox netstack the daemon cannot resolve its backing services (issue #52) —
> so the daemon's syscall surface is bounded by the container boundary alone. See the
> Amendment at the end of this record.

**gVisor strengthens the syscall boundary, and does not weaken the resource
ceiling.** Docker's `--memory` and `--cpus` are *daemon*-level limits: the daemon
caps the container's cgroup and refuses to start a container whose limit it cannot
apply. The OCI runtime in charge does not change that.

**This was measured, and the first draft of this ADR was wrong.** The draft claimed
that gVisor's cgroup delegation is limited enough on a cgroup v2 host that `--memory`
is not a hard ceiling, and that the ledger's `"gvisor"` string should be read as
"gVisor did the accounting" rather than "the cap was enforced to the byte". That
was gVisor's own documentation, taken on authority; the claim had not been measured,
and the ADR said so.

It has now been measured on this host, with `runsc` registered. With `--memory 256m`
and a process that touches 512 MiB:

==================  ==========  ========  =========================
runtime            exit code   OOMKilled  cgroup ``memory.events``
==================  ==========  ========  =========================
``runc``           137         true      ``oom 1 oom_kill 1``
``runsc`` (gVisor) 137         true      ``oom 1 oom_kill 1``
==================  ==========  ========  =========================

and in both cases ``memory.peak`` reached ``memory.max`` exactly. The kernel's own
``oom_kill`` counter is what fired, under gVisor as much as under runc. So the cap
was a hard ceiling in both, and the ledger's mechanism field now says `"cgroup"` for
both — a claim the host's own accounting supports, rather than one it contradicts.

Which runtime ran the container is a different fact and is recorded separately:
``isolation_level`` says ``VM`` under gVisor and ``NAMESPACE`` under runc. The
syscall boundary and the resource ceiling are two questions, and conflating them is
what the weaker claim did.

The mechanism follows the **effective** runtime, not the requested one. A host that asks
for gVisor but has not registered it runs the container under runc, with the same
cgroup cap and a different isolation level.

**The tool image needs an exec-capable scratch path, and `/tmp` must stay
`noexec`.** npm's cache holds the executable shims `npx` installs, so an
`npx`-started MCP server fails with `Permission denied` (exit 126) when the cache
is on a `noexec` mount. The answer is not to weaken `/tmp`: `SandboxSpec.exec_tmpfs`
gives those workloads their own writable, exec-capable path (`/run`), and the
toolbox image points npm's cache there. The paths are validated, because a tmpfs mount
*replaces* the path it is mounted on: mounting over `/usr` would not give the workload a
scratch directory, it would give it an empty filesystem where the image's own binaries
were.

**The recorded worker image and the executed worker image can no longer drift.** They were
the same string pointing at an image nobody had built. Now the string names a Dockerfile
in this repository, and `tests/storage/test_schema_parity.py` asserts that the
backend's default, the ledger event's default and both SQL schema defaults are the
same string — the link the parity test did not previously make.

**The doctor renders one report, and both surfaces render it.** The facts are produced by
the sandbox package, so their vocabulary belongs there too: `sandbox_report_rows` in
`paa/sandbox/base.py` is the single renderer, used by `paa doctor` and by the TUI
dashboard alike. Two renderers with two copies of the vocabulary drift, and a runtime
that tells the operator two different things about the same host — depending on which
surface they opened — is worse than either of them being wrong alone, because the
operator has no way to tell which to believe.

The same principle decides what a backend with nothing extra to report says. The base
`Sandbox.diagnose()` returns the backend's *identity* — its name and its isolation
level — rather than an empty dict. An empty dict would have rendered as "none
(dry-run)" for a subprocess backend, which is not merely unhelpful but **false**: the
workload does run, on the host, at `PROCESS` isolation. "What containment will my run
actually get" is the question that row exists to answer, and it has to answer it
honestly on every backend, not only on the one this ADR is about.

**Moving back is a configuration change, which was the point.** The socket mount, the
`group_add`, and the `runtimeArgs` are all in the compose files and one JSON file. A
deployment that decides the socket is too much can remove the mount and fall back to the
subprocess backend, and the runtime will report the weaker containment truthfully rather
than pretending.

---

## Amendment — the daemon is off runsc, and the override pins only the workers

*Amended 2026-12-21, by the issue #52 fix (commit `fix(52): keep the gvisor sandbox
posture — daemon off runsc, workers pinned; docs+tests`, riding PR #76). Everything
above still stands: the socket mount, the `group_add`, the static Docker client, the
`--host-uds=all` registration and its spelling, the `--user` invariant, the two images,
the networks, and the cgroup measurement. This amendment changes one consequence — the
daemon does **not** run under `runsc`, and the override no longer says it does.*

### What changed

`docker-compose.gvisor.yml` no longer sets `runtime: runsc` on the `paa` service — the
line is present but commented out, with the reason beside it. What the override pins
instead is `PAA_SANDBOX__CONTAINER_RUNTIME=runsc`, so the **sandboxed worker containers**
the daemon launches request runsc. The daemon container itself runs on the host's default
runtime, and `tests/deployment/test_compose_config.py` pins the override to this shape, so
the daemon going back under runsc is a deliberate, reviewed act rather than a line that
drifts in.

### Why

gVisor's default sandbox network stack cannot reach Docker's embedded DNS resolver at
`127.0.0.11` — the only server that answers container *names* on a user-defined bridge.
A daemon under runsc therefore cannot resolve `postgres`, `redis`, `qdrant` or
`seaweedfs`, and crash-loops at boot (issue #52, measured on `release-20261012.0`):

```text
error connecting in 'pool-1': failed to resolve host 'postgres':
[Errno -3] Temporary failure in name resolution
```

A `dns:` entry does not substitute: on a user-defined network the container's
`resolv.conf` points at `127.0.0.11` regardless of `dns:` (the entry only sets what the
embedded resolver forwards *external* queries to), and no upstream DNS server knows
Docker's service names. On the same network a `runc` container resolves the same names
fine — routing is not the problem, the embedded resolver is. The boundary the RFC §13
containment is actually about — the untrusted **worker** containers — is therefore still
runsc's job, and the daemon keeps its namespace isolation and, with it, its DNS.
`docs/deployment/docker.md` ("Why the daemon container is not under runsc") carries the
full measurement, and if a future runsc reaches the embedded resolver under its sandbox
netstack, re-enabling `runtime: runsc` on the `paa` service (with the seccomp option) is
the documented, deliberate change.

### The consequence that changed

This record's accepted consequence said the daemon should run under `runsc` as well
"so the daemon's own syscall surface is bounded". That consequence is withdrawn: the
daemon's syscall surface is now bounded by the **container boundary alone** — the
namespaces, the non-root user with no capabilities of its own — and not by runsc. The
socket-is-host-root cost is unchanged and still accepted, and the `--host-uds=all`
registration stays exactly as recorded above, because the docker socket mount still needs
it under gVisor the moment the daemon is put back under runsc.

---

## Amendment — the host-UDS category is narrowed from `all` to `open`

*Amended 2026-12-24 by the issue #84 fix (`fix(sandbox): narrow the runsc host-uds
grant from all to open (#84)`, riding the issue #84 PR). Everything above stands —
the socket mount, the `group_add`, the static Docker client, the registration's
`--host-uds` spelling, the `--user` invariant, the two images, the networks, and the
cgroup measurement — except one word of the registration: its category is `open`
now, not `all`.*

### What changed

The `runtimeArgs` of the runsc registration — in `deploy/docker/daemon.json`,
`docker-compose.gvisor.yml`, `docs/deployment/docker.md`, `deploy/docker/README.md`,
the base compose file's socket comment, `AGENTS.md` and `docs/MCP_AND_PLUGINS.md` —
grant `open` instead of `all`, as one coordinated change (the audit-ledger row 288
recipe, pulled forward by issue #84). The agreement test
(`test_the_host_uds_flag_agrees_with_the_compose_override` in
`tests/deployment/test_daemon_config.py`) pins the new value across five carriers and
asserts `all` is absent from each, and the registration test asserts `open` is present
and `all` is absent from the file itself — a revert to `all` fails the suite.

### Why

`all` was chosen when this record was written because the `paa` daemon itself ran
under `runsc` then and needed to open the Docker socket — it was the faithful
translation of the removed per-path `--hostuds=<path>` grant. The issue #52 amendment
above then moved the daemon off runsc, and the flag became a pure overgrant: the only
containers it binds are the **untrusted worker and tool containers**, which mount no
host Unix socket at all, while the one would-be consumer (the daemon, in the escape
hatch) needs connect-only. `open` is exactly that: the hatch stays fully working —
a daemon deliberately put back under runsc can still open the bind-mounted socket —
and the workers lose the `create` right (`bind(2)` on host paths) that nothing in
this design ever needed. The grammar (`none|open|create|all`) has no per-socket form,
so `open` is the least the runtime can express; the residual — a runsc container can
still *connect* to any host Unix socket it can name and reach — is the grammar's floor,
and the structural removal of that reach is the executor-sidecar path named above.
