# INV-84 — investigation report · `--host-uds=all` in `deploy/docker/daemon.json` (issue #84)

Investigator: INV-84, wave 0, run 20261224-ux-fixes. Read-only; nothing outside this report was
edited. Repo: /home/z/my-project/work/PAA @ main (BASE_SHA 593ee0aa per mission).

<!-- ORCH-DIGEST:START -->
agent: INV-84 | task: T-84 | status: DONE
existence: EXISTS
classification: SURFACE
root_cause: gVisor's runsc registration in deploy/docker/daemon.json:6 grants category `--host-uds=all` (open|create) to EVERY container under runsc — the untrusted workers — while the only legitimate host-UDS consumer (the `paa` daemon container) is off runsc (issue #52) and needs at most `open`; the flag became a pure overgrant when the daemon left runsc and was never re-narrowed.
write_set: deploy/docker/daemon.json, docker-compose.gvisor.yml, docker-compose.yml(comment), docs/deployment/docker.md, deploy/docker/README.md, tests/deployment/test_daemon_config.py, AGENTS.md(gVisor bullet), docs/MCP_AND_PLUGINS.md, docs/adr/0024(amendment), docs/Audit/remediation/findings-ledger.csv(row 288 flip), README.md(status counts via scripts/status.py --write)
contracts_changed: none (no code/schema/event; the changed contract is the deployment-config string enforced by tests/deployment/test_daemon_config.py:116,132 — `--host-uds=all` -> `--host-uds=open` across the three enforced carriers)
recommended_fix: narrow the category `all` -> `open` (NOT an explicit socket list — runsc's grammar has none) as ONE coordinated change exactly per the audit-ledger row 288 recipe, flipping the two test assertions to positive-for-open/negative-for-all.
top_risks: (1) drift between enforced vs unenforced carriers (deploy/docker/README.md, docker-compose.yml comment, AGENTS.md, MCP docs are NOT covered by the agreement test today); (2) breaking the documented "daemon back under runsc" escape hatch if `none` is chosen instead of `open`; (3) README status-block count rot when tests are added.
confidence: high
<!-- ORCH-DIGEST:END -->

---

## 0. Method and evidence base

Read in order per the brief: `docs/agent-ops/20261224-ux-fixes/issues/ISSUE-84.md`, `AGENTS.md`
(full, 573 lines), then every suspected path and its documented/tested carriers, the audit ledger
rows, git history, the sandbox backend source, and the gVisor flag grammar itself. Test
inspection was `--collect-only` only (per rules). Every claim below carries a tag:
`[VERIFIED path:line]`, `[RAN cmd -> result]`, `[ASSUMED]`, or `[UNKNOWN]`.

## 1. EXISTENCE — the defect is real and present in current main

**Verdict: EXISTS** (and the issue's *suggested fix mechanism* is infeasible — see §4; the repo
already adjudicated this exact finding and recorded the implementable recipe).

The current file, in full [VERIFIED deploy/docker/daemon.json:1-10]:

```json
{
  "runtimes": {
    "runsc": {
      "path": "/usr/local/bin/runsc",
      "runtimeArgs": [
        "--host-uds=all"
      ]
    }
  }
}
```

Line 6 is `"--host-uds=all"` [VERIFIED deploy/docker/daemon.json:6]. The issue's framing is
confirmed by three independent repo statements:

- AGENTS.md: "**Under gVisor the socket also needs `runtimeArgs: ["--host-uds=all"]`** in the
  Docker daemon's runtime registration" [VERIFIED AGENTS.md:254-255].
- Audit ledger: row 288 — "LOW,deploy/docker/daemon.json,6,`--host-uds=all` grants untrusted
  sandbox workers more than the documented need" [VERIFIED audit/consolidated.csv:288]; the
  remediation twin adds the recorded fix recipe (quoted in §4.1 below)
  [VERIFIED docs/Audit/remediation/findings-ledger.csv:288].
- Issue #84 itself: "`--host-uds=all` gives untrusted sandbox workers access to every host Unix
  domain socket. The workers need only specific sockets."
  [VERIFIED docs/agent-ops/20261224-ux-fixes/issues/ISSUE-84.md:7].

**The overgrant, precisely.** `--host-uds` is a flag on the *runsc runtime registration*, so it
applies to **every container Docker starts under runsc** [VERIFIED docs/adr/0024:88-94, and
docker-compose.gvisor.yml:30-35]. In the current topology exactly one class of container runs
under runsc: the sandbox **worker** containers, because the gVisor override pins
`PAA_SANDBOX__CONTAINER_RUNTIME=runsc` and deliberately leaves the `paa` daemon on the default
runtime [VERIFIED docker-compose.gvisor.yml:100-109; ADR-0024:315-321; docs/MCP_AND_PLUGINS.md:963-969].
Therefore `=all` grants host-UDS manipulation to precisely the *untrusted* containers — the
opposite of the intent recorded everywhere else in the tree ("the boundary this containment is
actually about" [VERIFIED docs/MCP_AND_PLUGINS.md:967]).

**What `all` means.** gVisor's own flag grammar [RAN `curl raw.githubusercontent.com/google/gvisor/master/runsc/config/config.go` -> result]:

```go
// HostUDSNone doesn't allows UDS from the host to be manipulated.
HostUDSNone HostUDS = 0x0
// HostUDSOpen allows UDS from the host to be opened, e.g. connect(2).
HostUDSOpen HostUDS = 0x1
// HostUDSCreate allows UDS from the host to be created, e.g. bind(2).
HostUDSCreate HostUDS = 0x2
// HostUDSAll allows all form of communication with the host through UDS.
HostUDSAll = HostUDSOpen | HostUDSCreate
```

and the flag registration [RAN same fetch, runsc/config/flags.go:161 -> result]:
`"controls permission to access host Unix-domain sockets. Values: none|open|create|all, default: none"`.
The repo states the pinned build `release-20261012.0` takes the same category set
(`none|open|create|all`) [VERIFIED docs/adr/0024:96-99; docs/deployment/docker.md:191-193;
tests/deployment/test_daemon_config.py:99-102]. So `=all` lets any runsc container both
**connect to** every host Unix socket and **create** host-side Unix sockets. That is the
"more than the documented need" of audit row 288.

**Git history — prior fix attempts.** daemon.json has exactly two commits
[RAN `git log --oneline --follow -- deploy/docker/daemon.json` -> `108c37fb` (introduction,
"feat(deploy): the daemon holds the Docker socket; tool containers run under gVisor") and
`4fc3c1a0` ("fix(deploy): the gVisor registration the pinned build actually accepts")]:
`4fc3c1a0` (2026-10-21) renamed the removed `--hostuds=<path>` (per-path!) spelling to the
category form and **chose `all`** — at that date the `paa` daemon itself ran under runsc and
legitimately needed to open the socket, so `all` was the faithful translation of the old
per-path grant [VERIFIED git show 4fc3c1a0 commit message; ADR-0024:5-11]. The later issue #52
fix (2026-12-21) moved the daemon off runsc, which made the flag **dormant for the daemon**
[VERIFIED docs/MCP_AND_PLUGINS.md:991-998: "the flag is dormant for it — the registration keeps
`--host-uds=all` ... so that putting the daemon back under runsc does not half-work"] and left
`=all` as a pure overgrant for the workers. No commit has ever narrowed it: the LOW sweep of
2026-12-18 dispositioned row 288 `WONTFIX-DOCUMENTED` with the narrowing recipe recorded in the
row as backlog [VERIFIED docs/Audit/remediation/findings-ledger.csv:288;
docs/agent-ops/archive/20261218-p2m-verify/reports/W5-low.md:36-41;
docs/agent-ops/BOARD.md:429-433]. Issue #84 is that backlog item being pulled forward.

## 2. ROOT CAUSE — symptom -> mechanism -> origin

- **Symptom:** `deploy/docker/daemon.json:6` grants `--host-uds=all`, giving untrusted
  runsc worker containers full host Unix-socket reach (connect AND create).
- **Mechanism:** `--host-uds` is a *runtime-registration* flag, i.e. daemon-global for every
  container started with `--runtime=runsc` — it cannot be scoped per container, per image, or
  per socket path. The only containers that run under runsc in this deployment are the
  untrusted workers/tool containers; the one container that ever *needs* host-UDS access (the
  `paa` daemon, to reach the bind-mounted `/var/run/docker.sock`) is on the default runtime,
  where a bind mount + `group_add` suffices and no gVisor permission is involved
  [VERIFIED AGENTS.md:245-253; docker-compose.yml:221-253; docker-compose.gvisor.yml:100-109].
  The flag therefore has no active legitimate consumer and its entire live effect is the
  overgrant; it is retained deliberately *only* so the documented escape hatch — putting the
  daemon back under runsc — does not "half-work" [VERIFIED ADR-0024:353-355;
  docs/MCP_AND_PLUGINS.md:991-998].
- **Origin:** commit `4fc3c1a0` translated the old per-path flag `--hostuds=<path>` (removed
  from the pinned runsc) into the category grammar and picked `all` because at that time the
  daemon ran under runsc and needed connect access to the socket. The issue #52 amendment
  (PR #76, 2026-12-21) removed the daemon from runsc but kept the registration "exactly as
  recorded" for the escape hatch [VERIFIED ADR-0024:302-355, esp. 353-355], leaving `all`
  as a stale maximal grant whose live bearers are the untrusted workers.

**What the workers actually need (asked by the brief): ZERO host Unix sockets.** The
`DockerSandbox` backend assembles `docker create` flags itself, and the only mounts it ever
grants a worker container are: the workspace bind (`-v <host>:/workspace:rw`), read-only
`-v <host>:/mnt/roN:ro` mounts, `--tmpfs /tmp` and optional exec tmpfs paths
[VERIFIED src/paa/sandbox/docker_backend.py:886-955 — flags list contains no socket mount; the
volume assembly at :952-957 is workspace + read-only mounts only]. Env is an explicit allowlist
[VERIFIED docker_backend.py:959-986]. The only host Unix socket mounted anywhere in the stack
is `/var/run/docker.sock`, into the `paa` service alone
[VERIFIED docker-compose.yml:247; repo-wide `rg 'docker\.sock'` -> docker-compose.yml:247 is the
only `volumes:` hit; no `DOCKER_HOST` anywhere in compose/deploy]. Postgres/Redis/Qdrant/
SeaweedFS are TCP services on compose networks, not UDS [VERIFIED docker-compose.yml services
block]. The MCP/toolbox containers are launched by the same backend with the same flag set
(no socket mounts) [VERIFIED docker_backend.py:826-834 + ADR-0024:127-135]. So the worker
need-list is empty; the *daemon's* need (in the runsc escape hatch) is connect-only = `open`.

## 3. BLAST RADIUS

Literal `--host-uds=all` occurrences [RAN `rg -c '\-\-host\-uds=all'` (repo root) -> 35 matches
in 18 files]. Fix-facing carriers (must move in step, else the tree contradicts itself):

| # | File | Lines | Role | Enforced by test? |
|---|------|-------|------|-------------------|
| 1 | `deploy/docker/daemon.json` | 6 | the actual runtime registration | YES (test:116) |
| 2 | `docker-compose.gvisor.yml` | 27 (block), 37, 46 (prose) | install block + "category, not a path" prose | YES (test:132) |
| 3 | `docs/deployment/docker.md` | 184 (block), 187, 232, 1039 (block), 1045 | guide: install block, §`--host-uds`, troubleshooting | YES (test:132) |
| 4 | `deploy/docker/README.md` | 60 (block), 54-74 prose | the ready-to-copy explanation beside the file | **NO — unenforced gap** |
| 5 | `docker-compose.yml` | 242 (comment) | "Under gVisor the socket also needs `--host-uds=all`" | NO |
| 6 | `AGENTS.md` | 254-255 | rules-file gVisor bullet; also names the three-in-step at 261-263 | NO (but AGENTS.md is the conventions authority) |
| 7 | `docs/MCP_AND_PLUGINS.md` | 82, 984 (block), 994, 1087 (block), 1701 | design doc; explicitly says the registration keeps `=all` in step | NO |
| 8 | `tests/deployment/test_daemon_config.py` | 116, 132 | the two assertions that pin `=all` (see §6) | — |

Adjacent (must NOT be edited as if current truth; they are records): `docs/adr/0024-docker-
socket-and-gvisor-containment.md` :85 (decision block), :96-99, :309, :353-355 (amendment
prose that says the registration "stays exactly as recorded") — house style amends ADRs with a
dated amendment paragraph (precedent: the issue #52 amendment) rather than rewriting the
decision [VERIFIED ADR-0024:302-355]; `audit/consolidated.csv:288` and
`docs/Audit/remediation/findings-ledger.csv:288` (audit records; row 288's *status* column is
the remediation campaign's flip target [VERIFIED docs/Audit/remediation/README.md:47;
progress.md:108]); `docs/plans and audits/MCP_AND_PLUGINS.md` (3) and
`docs/plans/archive/2026-11-08-agents-update.md:50` (dated proposals; `docs/plans/` is excluded
from the docs-reference lock [VERIFIED AGENTS.md:495-498]); `docs/Audit/agent-06-sandbox-security.md:58`,
`agent-22-*.md` (audit reports, historical); `docs/agent-ops/**` (run trail, excluded
[VERIFIED AGENTS.md:495-496]); the current run's brief/issue/mission files.

Consumers/queries: the flag is consumed by (a) the host's `dockerd` at registration (operator
copies the file to `/etc/docker/daemon.json` [VERIFIED deploy/docker/README.md:39-44]), and
(b) `tests/deployment/test_daemon_config.py` (6 tests collected
[RAN `pytest tests/deployment/test_daemon_config.py --collect-only -q` -> 6]). No `src/paa`
code reads `--host-uds` or daemon.json [RAN rg over src/ -> only the sandbox docs/comment
mentions; `src/paa/sandbox/base.py:321` is unrelated `/run/../etc` validation prose]. No
scripts/ references [RAN repo-wide grep -> no scripts/ hits]. README.md:317 pins the
deployment suite count "185" [VERIFIED README.md:317; RAN collection of tests/deployment ->
20+10+6+5+95+18+19+6+6 = 185, currently exact] — adding tests regenerates that block via
`scripts/status.py --write` [VERIFIED docs/agent-ops/20261224-ux-fixes/00-mission.md:33-34, 52].

Related doc-truth defect noticed while here (flag for a docs pass, not this PR): AGENTS.md:256-257
and deploy/docker/README.md:70-72 say "**Both** socket spellings are listed", but
docker-compose.yml has only ever mounted ONE spelling
(`/var/run/docker.sock:/var/run/docker.sock`) [VERIFIED docker-compose.yml:247; RAN
`git show 108c37fb -- docker-compose.yml` -> single mount since introduction]. The prose is
about gVisor's path-matching, but "are listed" names a state that does not exist.

## 4. FIX OPTIONS

### The issue's suggestion, evaluated first (the hypothesis, not an order)

"Replace `all` with an explicit list of the sockets the workers need" is **not implementable**:
runsc's `--host-uds` takes a category (`none|open|create|all`), and the only per-path spelling
that ever existed — `--hostuds=<path>` — was removed before the pinned build; a runtime handed
it exits 2 and the daemon reports a failed shim task [VERIFIED gVisor master flags.go
registration string (above); ADR-0024:96-104; docker-compose.gvisor.yml:37-38 ("there is no
spelling that names one socket to grant — the permission is the runtime's, all sockets or
none"); docs/deployment/docker.md:191-200]. The repo has already been through exactly this
 misunderstanding and corrected it in commit `82937d1` (row 293: a NOTE that "contradicted
itself about per-socket spellings that do not exist in gVisor's grammar; rewritten to the
all-or-none category truth") [VERIFIED docs/agent-ops/archive/20261218-p2m-verify/reports/W5-low.md:34].
So the *defect* in the issue is real (EXISTS), but its *fix mechanism* is wrong; the
implementable least-privilege form is the category narrowing.

### Option A — narrow the category `all` -> `open` (RECOMMENDED; the audit row 288 recipe)

The remediation ledger records the intended change verbatim
[VERIFIED docs/Audit/remediation/findings-ledger.csv:288]: "the least-privilege narrowing
--host-uds=all -> open is real but must move as ONE coordinated change (deploy/docker-daemon.json
+ docker-compose.gvisor.yml + compose comment + docs/deployment/docker.md + the two
daemon-config test assertions) because test_the_host_uds_flag_agrees_with_the_compose_override
enforces the three-way agreement; recipe recorded here".

- What it buys: worker containers lose the ability to **create** host Unix sockets
  (`bind(2)` on host paths — a persistent host-side footprint). What remains is connect(2) to
  any host UDS whose path/permissions the sandboxed app can name — that residual is the limit
  of gVisor's grammar, not a choice available to us.
- What it preserves: the documented escape hatch — putting the `paa` daemon back under runsc
  needs connect-only, which `open` provides, so the hatch does not half-work, exactly the
  property ADR-0024:353-355 records [VERIFIED].
- It also finally makes `docs/deployment/docker.md:232` ("it permits the sandbox to connect to
  host Unix-domain sockets") literally true — today that sentence describes `all` as if it were
  `open`.

### Option B — `none` (or drop `runtimeArgs`)

Worker containment becomes airtight (their true need is zero host UDS, §2). Cost: the escape
hatch breaks — a daemon deliberately put back under runsc could no longer open the bind-mounted
docker socket, contradicting the deliberate, recorded posture [VERIFIED ADR-0024:353-355;
docs/MCP_AND_PLUGINS.md:991-998] and requiring the hatch's docs to grow a second manual step.
This exceeds the issue's own "the workers need only specific sockets" intent (it changes a
documented operator decision) and goes beyond the recorded backlog recipe. Not recommended
without the operator's word; note AGENTS.md's "two policy decisions are open" pattern —
posture changes of this kind get adjudicated, not smuggled [VERIFIED AGENTS.md:505-516].

### Option C — executor sidecar (the ADR-named "real fix")

Removes the socket from the daemon entirely; explicitly deferred as more work
[VERIFIED AGENTS.md:264-266; ADR-0024:205-208]. Out of scope for issue #84; the narrowing is
the recorded interim.

**Recommendation: Option A.** It is the repo's own pre-adjudicated recipe, it is the maximal
narrowing expressible in the runtime's grammar, and it keeps every documented consumer working.

## 5. WRITE-SET / CONTRACT-SET / DEPENDS-ON / ENV-SET

**WRITE-SET (Option A, minimum to keep the tree self-consistent):**

1. `deploy/docker/daemon.json` — runtimeArgs `["--host-uds=all"]` -> `["--host-uds=open"]`
   (must stay plain JSON, no comments, unknown top-level keys refused by the daemon
   [VERIFIED deploy/docker/README.md:6-24; tests/deployment/test_daemon_config.py:79-93]).
2. `docker-compose.gvisor.yml` — header install block :27, and the prose :37/:46 that says the
   category is `all` and that daemon.json "carries the same `--host-uds=all` entry".
3. `docs/deployment/docker.md` — :184 block, :187 category sentence, :232 flag sentence,
   :1039 troubleshooting block, :1045 spelling sentence.
4. `deploy/docker/README.md` — :60 block (+ the §"What the runtimeArgs are for" prose, which
   should gain the `open`/`create` distinction and state why `open` is sufficient).
5. `docker-compose.yml` — the comment at :242-243 ("Under gVisor the socket also needs
   `--host-uds=all`") — named explicitly in the audit row 288 recipe ("compose comment").
6. `tests/deployment/test_daemon_config.py` — the two assertions (:116, :132) + new negative
   assertions (§6). (+1 or +2 test functions → README status count regeneration, below.)
7. `AGENTS.md` — the gVisor bullet :254-255 (the rules file must not carry the stale `=all`);
   keep the three-in-step sentence :261-263 intact. In-place substitution keeps the line
   numbering stable — AGENTS.md line citations elsewhere are a lock
   [VERIFIED AGENTS.md:391-397; tests/conventions/test_docs_references.py per AGENTS.md:488-498].
8. `docs/MCP_AND_PLUGINS.md` — :82, :984, :994, :1087, :1701 (it states the registration
   "keeps `--host-uds=all` (in step across ...)" — that sentence is the doc's own step-lock).
9. `docs/adr/0024-docker-socket-and-gvisor-containment.md` — do **not** rewrite the decision
   block; append a short dated amendment ("the registration narrowed `all` -> `open` by issue
   #84, because the workers need no host UDS and the daemon needs connect-only when it is put
   back under runsc"), mirroring the issue #52 amendment precedent [VERIFIED ADR-0024:302-355].
10. `docs/Audit/remediation/findings-ledger.csv` — flip row 288's terminal status to FIXED with
    the fix commit (the campaign's row-flip pattern [VERIFIED BOARD.md:425-436;
    docs/Audit/remediation/README.md:47]). Optionally note it in BOARD.md:432-433.
11. `README.md` — only if test counts change: `PYTHONPATH=src venv-dev/bin/python
    scripts/status.py --write` [VERIFIED 00-mission.md:33-34, 52, 59].

**CONTRACT-SET: none** in code — no Python signature, schema, event, env var, or file format
changes. The only "contract" changed is the deployment-config string pinned by
`tests/deployment/test_daemon_config.py` (three-way agreement across daemon.json /
docker-compose.gvisor.yml / docs/deployment/docker.md), which the same PR updates.

**DEPENDS-ON:** nothing code-side. Cross-cutting locks that watch these files:
`tests/conventions/test_docs_references.py` (path:line promises in docs markdown;
`docs/agent-ops/` and `docs/plans/` excluded [VERIFIED AGENTS.md:488-498]) — in-place line
substitution avoids renumbering; the README status `--check` CI job (counts) [VERIFIED
00-mission.md:33]; ruff/mypy are unaffected (docs+JSON only, no src/tests Python semantics
change beyond the test file itself).

**ENV-SET:** none — all involved tests are static file reads (no Docker, no runsc, no
network); they run in every CI install shape.

## 6. TEST PLAN

Where: `tests/deployment/test_daemon_config.py` (the established home; 6 tests collected
today [RAN --collect-only -> 6]). Existing relevant tests:

- `test_the_runsc_runtime_is_registered_with_the_host_uds_flag` — currently
  `assert "--host-uds=all" in args` (:116) and `assert not any("hostuds" in arg ...)` (:119)
  [VERIFIED tests/deployment/test_daemon_config.py:96-119].
- `test_the_host_uds_flag_agrees_with_the_compose_override` — loop over
  `docker-compose.gvisor.yml` and `docs/deployment/docker.md` asserting `"--host-uds=all" in
  text` (:129-132) [VERIFIED tests/deployment/test_daemon_config.py:122-132].

**Changes / additions (fail-before-fix by construction):**

1. **Flip the positive pin**: `assert "--host-uds=open" in args` (replaces :116) — this FAILS
   against current main (the file says `all`), i.e. it is the pre-fix failing test.
2. **New negative pins (the issue's "deployment test that fails if `all` returns")**:
   `assert "--host-uds=all" not in args` on the parsed daemon.json args, and
   `assert "--host-uds=all" not in text` for every carrier the agreement loop reads. This is
   the regression net: any revert of the narrowing fails the suite. (The existing
   `--hostuds` absence check at :119 stays — the *other* way the registration rots.)
3. **Extend the three-way agreement loop** to include `deploy/docker/README.md` and
   `docker-compose.yml` (today unenforced — §3 gap): assert each contains `--host-uds=open`
   and not `--host-uds=all`. Rationale: the row-288 recipe already names the compose comment,
   and the README beside daemon.json is the operator's actual copy source.
4. **Assert the category shape** (hostile/edge): args are exactly one `--host-uds=` token and
   its value is in `{open, all, create, none}` grammar — pins that nobody "invents" a
   per-path value like `--host-uds=/var/run/docker.sock`, which runsc would exit 2 on (the
   daemon does not validate runtime flags at registration, so bad flags surface only as failed
   shim tasks [VERIFIED ADR-0024:99-104; docs/deployment/docker.md:1043-1048]).
5. **Keep as-is**: valid-JSON test, unknown-top-level-key test (the daemon refuses to start
   on unknown directives [VERIFIED tests/deployment/test_daemon_config.py:73-93;
   deploy/docker/README.md:6-24]), both-files-ship test.
6. **Docs-references lock** continues to hold path:line promises — run
   `tests/conventions/test_docs_references.py` in the same PR; in-place substitution preferred
   over line-insertions (AGENTS.md citation discipline [VERIFIED AGENTS.md:391-397]).
7. **Full local gate** for the implementer (per AGENTS.md:26-28 and mission baseline):
   `ruff check src tests` (0), `mypy src` (0), `pytest tests/ -q`, plus
   `python scripts/status.py --write` if counts moved.

Must-fail-before-fix: item 1 (and only it) — items 2-4 are new regression nets that pass
post-fix and fail on any regression; the current suite passes today because it pins the *bad*
value, which is precisely why the change must be one coordinated commit (audit row 288's
"ONE coordinated change" warning: change daemon.json without the test flip and the suite goes
red on :116/:132; change the test without daemon.json and likewise).

## 7. CLASSIFICATION

**SURFACE.** One domain (deployment/gVisor posture), no src/ code, no schema/ledger/event/
contract change, no concurrency/auth/data-loss surface; the write-set is ~10 files but they
are config+docs+one test file carrying one string in step. The security *flavor* is real
(Security label on the issue) but the mechanics are a coordinated string substitution with
test flips. Not DEEP: nothing cross-domain moves (the sandbox backend code is untouched; its
invariants — never-uid-0, effective-runtime honesty [VERIFIED AGENTS.md:274-282] — are
unaffected by a daemon-side runtime registration).

## 8. CONVENTIONS that constrain the fix

- **The ledger is truth / no code change here** — nothing in `src/paa` reads this flag; the
  fix is deployment config + docs + tests [VERIFIED §2/§3].
- **Three-in-step is a *test-enforced* invariant**: AGENTS.md:261-263 + ADR-0024:106-109 +
  `test_the_host_uds_flag_agrees_with_the_compose_override` — the fix must move all enforced
  carriers in one commit or CI is red; the *unenforced* carriers (README, compose comment,
  AGENTS.md, MCP docs) are discipline (extend the test per §6.3 to make them enforced).
- **daemon.json must stay plain JSON, known directives only** (daemon refuses to start on an
  unknown top-level key) [VERIFIED deploy/docker/README.md:6-24;
  tests/deployment/test_daemon_config.py:79-93].
- **ADR discipline**: deviations get recorded, decisions get *amended* not rewritten
  (issue #52 amendment precedent) [VERIFIED ADR-0024:302-355; AGENTS.md:231-233 "A deviation
  from the RFC without an ADR is a review failure"].
- **path:line promises** in docs are lock-checked; AGENTS.md line renumbering breaks citations
  — edit in place [VERIFIED AGENTS.md:488-503, 391-397].
- **README status block**: counts regenerate via `scripts/status.py --write` when tests are
  added [VERIFIED 00-mission.md:33-34; README.md:317 currently exact at 185].
- **No new deps, uv.lock frozen, no Makefile** — irrelevant here but stated for completeness
  [VERIFIED 00-mission.md:38, 55-60].
- **Mandatory workflow**: investigation (this report) -> atomic implementation -> independent
  reviewer per phase -> final review before PR [VERIFIED AGENTS.md:518-563].
- Test conventions: static file tests, function-scoped, no markers needed; they run in all
  three CI install shapes (no extras) [VERIFIED AGENTS.md:454-466].

## 9. ACCEPTANCE CRITERIA (measurable)

1. `jq -r '.runtimes.runsc.runtimeArgs' deploy/docker/daemon.json` -> `["--host-uds=open"]`
   exactly; `grep -c 'host-uds=all' deploy/docker/daemon.json` -> 0.
2. `rg -c '\-\-host\-uds=all'` over the fix-facing set {deploy/docker/daemon.json,
   deploy/docker/README.md, docker-compose.yml, docker-compose.gvisor.yml,
   docs/deployment/docker.md, docs/MCP_AND_PLUGINS.md, AGENTS.md,
   tests/deployment/test_daemon_config.py} -> 0 matches. (Historical records — ADR decision
   block, plans/, agent-ops/, audit reports, audit CSV *finding text* — may retain it; the
   ADR carries a dated amendment instead.)
3. `tests/deployment/test_daemon_config.py` contains a positive pin for `--host-uds=open`
   and negative pins (`all` absent from every carrier incl. deploy/docker/README.md and
   docker-compose.yml; `hostuds` absent; category value grammar-checked), and
   `pytest tests/deployment/test_daemon_config.py -q` is green; pre-fix, the flipped positive
   pin fails against current main (fail-before-fix demonstrated in the PR body).
4. ADR-0024 carries an amendment naming issue #84 and the `all -> open` rationale.
5. findings-ledger row 288 status flipped to FIXED citing the fix commit; BOARD/README notes
   updated if the campaign bookkeeping requires.
6. If test counts changed: README status block regenerated and `status --check` green.
7. Full gate green: ruff 0 findings, mypy 0 errors, `pytest tests/ -q` no new failures vs
   baseline [VERIFIED 00-mission.md:62-64].
8. The three enforced carriers + the two newly-enforced carriers all assert the same flag —
   i.e. the strengthened agreement test passes and would fail on any single-file drift.

---

### Appendix — one residual for the operator (outside this issue)

`open` still lets a runsc container connect(2) to any host UDS it can name and reach by
permission. The *per-socket* isolation the issue imagines is not expressible in runsc's
grammar; the structural fix that actually removes the exposure is the executor sidecar
(daemon never holds the socket; workers never gain host-UDS reach), which ADR-0024 and
AGENTS.md both name as the real, deferred fix [VERIFIED AGENTS.md:264-266; ADR-0024:205-208].
Suggest filing it separately if the residual `open` reach is judged material.
