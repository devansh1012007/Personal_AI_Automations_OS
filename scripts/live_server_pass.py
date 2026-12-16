"""The Docker live-server pass (polish roadmap §4 row 2; W9B-3).

What CI proves and what this pass proves — they are different claims:

* CI's ``gate (all)`` proves the TESTS pass against live postgres, seaweedfs
  and rustfs (service containers, per-run buckets).
* This pass proves the DEPLOYMENT: the compose stack as the operator
  configured it (``docker-compose.yml``, optionally layered with the gVisor
  override) boots the runtime, the runtime binds the SERVER backends rather
  than the laptop's embedded fallbacks, the ingestion API answers on the
  host's loopback, and real work flows end-to-end through the daemon over
  the live substrate. CI cannot substitute for this: CI proves the tests;
  the pass proves the deployment.

Usage, on the Docker host from the repo root, after
``cp .env.example .env`` (filled in) and ``docker compose up -d --build``::

    .venv/bin/python scripts/live_server_pass.py [options]

Checks, each named, each carrying its evidence into the report:

1. ``compose-up``    every compose service reports up/healthy.
2. ``health``        ``GET /health`` answers ``ok`` with the runtime version.
3. ``backends``      the LIVE substrate is the server topology the compose
                     file configures — the relational backend is the
                     Postgres class (not the laptop's SQLite), the queue is
                     the Redis class (not SQLite), the vector store is the
                     Qdrant class (not the numpy fallback). The full backends
                     map is printed as evidence either way.
4. ``daemon-loop``   one well-formed signal, ingested through the API,
                     reaches a TERMINAL sync_status without this script
                     forcing the drain — the daemon's own 1.0s ingestion
                     loop claimed and processed it. This is the one part of
                     the deployment no API door can prove on its own: the
                     API can drain a batch itself; only the daemon proves
                     the daemon.
5. ``memory-read``   the drained signal's fact is readable through
                     ``GET /memory/facts`` — the loop closed in the hot
                     serving store, over the live relational substrate.
6. ``sandbox``       ``paa doctor`` inside the container reports the
                     container sandbox backend, not the silent subprocess
                     degradation (a deployment that degraded would run
                     untrusted plan steps on the host while looking
                     healthy). Skippable with ``--no-sandbox`` for a
                     deployment that deliberately runs subprocess isolation.

``--with-task GOAL`` adds check 7: a real task through
``POST /tasks {run: true}`` driven to a terminal phase. This check needs the
operator's model provider configured — a deployment without one is a
legitimate configuration (``.env.example`` says so) and the pass stays
honest by making the task loop opt-in rather than by silently skipping it.

The report lists every check with its evidence; a check that cannot run
REFUSES (exit 1), it never passes silently — the fail-closed rule the
installer's gates learned in W9A-1.

Exit codes: 0 the pass held; 1 a check refused (named); 2 usage.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import uuid4

#: The server topology the compose file configures
#: (``PAA_STORAGE__BACKEND_RELATIONAL=postgres`` &c). The pass compares the
#: LIVE classes from ``/health`` against these names: the health endpoint
#: reports ``type(rt.db).__name__`` — the object the runtime actually holds,
#: not the configured setting — which is exactly the honest read this check
#: needs (the doctor's own rule: never overstate).
SERVER_TOPOLOGY: dict[str, str] = {
    "relational": "PostgresDatabase",
    "queue": "RedisMessageQueue",
    "vector": "QdrantVectorStore",
}

#: The laptop fallbacks the deployment must NOT be running. Named here so a
#: wrong answer can say which fallback it saw, not just "not postgres".
LAPTOP_FALLBACKS: dict[str, str] = {
    "relational": "Database",
    "queue": "SqliteMessageQueue",
    "vector": "NumpyVectorStore",
}

#: Terminal signal states (``src/paa/storage/coldlake/signals.py``'s own
#: vocabulary). ``processing`` is NOT terminal — the daemon may be mid-batch.
TERMINAL_SIGNAL_STATES = frozenset({"processed", "malformed", "quarantined"})

#: How long the daemon-loop check waits, in seconds. The daemon's ingestion
#: loop wakes every 1.0s; the generous budget covers a slow first batch
#: (embedding backlogs drain after the batch) without turning the pass into
#: a nap.
DEFAULT_DAEMON_TIMEOUT_S = 120.0


class PassRefused(Exception):
    """A check refused. The message is the check's evidence line."""


# ---------------------------------------------------------------------------
# The two seams everything runs through — injectable so the suite can drive
# the whole pass against fakes (this sandbox has no Docker; the operator's
# host does; the logic must be provable here and merely RUN there).
# ---------------------------------------------------------------------------

ComposeRunner = Callable[[list[str]], str]
"""Run one compose argv (``["ps", "--format", "json"]``), return stdout."""


def _real_compose_runner(compose_cmd: list[str]) -> ComposeRunner:
    """Run compose argv via subprocess; raise PassRefused on failure."""

    def run(argv: list[str]) -> str:
        proc = subprocess.run(  # noqa: S603  # argv is fixed: the operator's own --compose flag + literal subcommands
            [*compose_cmd, *argv],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if proc.returncode != 0:
            raise PassRefused(
                f"{' '.join([*compose_cmd, *argv])} exited {proc.returncode}: "
                f"{proc.stderr.strip()[:400]}"
            )
        return proc.stdout

    return run


Fetcher = Callable[[str, str, dict[str, Any] | None], tuple[int, Any]]
"""``(method, path, json_body) -> (status, body)``; body is parsed JSON or text."""


def _resolve_token() -> str | None:
    """The bearer token for the live pass (P2-5).

    Resolution mirrors the app's own order — ``PAA_API_TOKEN`` first, then
    the token file at ``PAA_HOME/api-token`` — because the pass runs
    against an API whose mutating routes refuse requests without it. The
    compose deployment now requires the env token; a local ``paa serve``
    has the file. ``None`` means no token could be found: the pass still
    runs (read-only checks would pass), and the first mutating check
    reports the 401 it gets — which is the honest result.
    """
    explicit = os.environ.get("PAA_API_TOKEN")
    if explicit is not None:
        return explicit
    home = os.environ.get("PAA_HOME")
    if home:
        token_path = Path(home) / "api-token"
        if token_path.is_file():
            return token_path.read_text(encoding="utf-8").strip()
    return None


def _real_fetcher(base_url: str) -> Fetcher:
    """Do HTTP against the live API with urllib (stdlib-only on the host)."""

    token = _resolve_token()

    def fetch(method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(  # noqa: S310  # the operator's own loopback URL, audited in main()
            f"{base_url}{path}",
            data=data,
            method=method,
            headers=headers,
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
                raw = resp.read().decode()
                return resp.status, _maybe_json(raw)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode()
            return exc.code, _maybe_json(raw)
        except urllib.error.URLError as exc:
            raise PassRefused(f"{method} {path} unreachable: {exc.reason}") from exc

    return fetch


def _maybe_json(raw: str) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        return raw


# ---------------------------------------------------------------------------
# The checks. Each returns an evidence string on success and raises
# PassRefused on refusal — never a silent pass.
# ---------------------------------------------------------------------------


def check_compose_up(run: ComposeRunner) -> str:
    """1. Every compose service reports up/healthy."""
    out = run(["ps", "--format", "json"])
    # Compose v2 emits either a JSON array or one object per line depending
    # on version; both are handled rather than pinned, because the operator's
    # compose version is not ours to choose.
    services: list[dict[str, Any]] = []
    stripped = out.strip()
    if stripped.startswith("["):
        services = list(json.loads(stripped))
    else:
        for line in stripped.splitlines():
            if line.strip():
                services.append(json.loads(line))
    if not services:
        raise PassRefused("compose ps reports no services — is the stack up?")
    bad: list[str] = []
    for svc in services:
        name = str(svc.get("name", svc.get("Service", "?")))
        # ``State`` (v2 ps --format json) is the honest field: "running",
        # "exited", "paused"...; Health is tri-state and absent when the
        # service defines no healthcheck (qdrant defines none).
        state = str(svc.get("State", "")).lower()
        health = str(svc.get("Health", "") or "").lower()
        if state != "running" or health in {"unhealthy", "starting"}:
            bad.append(f"{name}: state={state or '?'} health={health or 'none'}")
    if bad:
        raise PassRefused("services not up: " + "; ".join(bad))
    names = sorted(str(s.get("name", "?")) for s in services)
    return f"{len(services)} services up/healthy: {', '.join(names)}"


def check_health(fetch: Fetcher) -> str:
    """2. GET /health answers ok with the version."""
    status, body = fetch("GET", "/health")
    if status != 200:
        raise PassRefused(f"/health answered {status}: {str(body)[:300]}")
    if not isinstance(body, dict) or body.get("status") != "ok":
        raise PassRefused(f"/health is not ok: {str(body)[:300]}")
    version = body.get("version", "?")
    return f"/health ok, runtime version {version}"


def check_backends(fetch: Fetcher) -> str:
    """3. The live substrate is the server topology, not the laptop fallbacks."""
    status, body = fetch("GET", "/health")
    if status != 200 or not isinstance(body, dict):
        raise PassRefused(f"/health answered {status} re-reading backends")
    backends = body.get("backends") or {}
    wrong: list[str] = []
    for key, expected in SERVER_TOPOLOGY.items():
        live = str(backends.get(key) or "none")
        if live != expected:
            fallback = LAPTOP_FALLBACKS.get(key, "?")
            if live == fallback:
                wrong.append(f"{key} is the LAPTOP fallback ({live}), expected {expected}")
            else:
                wrong.append(f"{key} is {live!r}, expected {expected}")
    if wrong:
        raise PassRefused(
            "the live substrate is not the server topology: " + "; ".join(wrong)
        )
    # The evidence line carries the whole map, including the surfaces this
    # check does not pin (graph stays embedded by design; model_router is
    # the operator's choice) — a pass that printed only what it asserted
    # would be a summary, not evidence.
    rendered = ", ".join(f"{k}={v}" for k, v in sorted(backends.items()))
    return f"server topology live: {rendered}"


def check_daemon_loop_with_subject(
    fetch: Fetcher, subject: str, timeout_s: float
) -> str:
    """4. One signal reaches a terminal state via the daemon's own loop.

    Bound to a caller-chosen subject so the driver can thread the subject
    into the memory-read check without parsing it back out of an evidence
    string — evidence is for humans; data flows through data.
    """
    payload = {
        "channel": "live-server-pass",
        "payload": {
            "facts": [
                {"subject": subject, "predicate": "proves", "object": "daemon-loop"}
            ]
        },
        "external_id": f"pass-{uuid4().hex[:12]}",
    }
    status, body = fetch("POST", "/signals", payload)
    if status != 201 or not isinstance(body, dict):
        # 503 is the cold-lake-not-configured answer; anything else is the
        # API refusing. Both are refusals, named with what came back.
        raise PassRefused(f"POST /signals answered {status}: {str(body)[:300]}")
    signal_id = str(body["signal_id"])
    if body.get("duplicate"):
        # external_id is unique per run; a duplicate means the id collided
        # with an earlier run's, which would make the rest of this check
        # assert someone else's signal. Refuse rather than trust it.
        raise PassRefused(f"signal {signal_id} reported duplicate — rerun the pass")

    deadline = time.monotonic() + timeout_s
    last_status = "unprocessed"
    while time.monotonic() < deadline:
        status, body = fetch("GET", "/memory/signals?limit=50")
        if status != 200 or not isinstance(body, list):
            raise PassRefused(f"GET /memory/signals answered {status}")
        row = next((r for r in body if str(r.get("id")) == signal_id), None)
        if row is None:
            # The newest-first list holds 50; our just-written signal is at
            # the head. Missing means the store we wrote to and the store we
            # are reading are not the same store — refuse loudly.
            raise PassRefused(f"signal {signal_id} vanished from /memory/signals")
        last_status = str(row.get("sync_status", "?"))
        if last_status in TERMINAL_SIGNAL_STATES:
            if last_status != "processed":
                detail = row.get("error_detail") or "?"
                raise PassRefused(
                    f"signal {signal_id} reached terminal state {last_status} "
                    f"(error_detail: {str(detail)[:300]})"
                )
            return f"signal {signal_id} processed by the daemon's own loop"
        time.sleep(2.0)
    raise PassRefused(
        f"signal {signal_id} still {last_status!r} after {timeout_s:.0f}s — "
        "the daemon's ingestion loop did not drain it"
    )


def check_memory_read(fetch: Fetcher, subject: str) -> str:
    """5. The drained signal's fact is readable through /memory/facts."""
    status, body = fetch("GET", f"/memory/facts?entity={subject}")
    if status != 200 or not isinstance(body, list):
        raise PassRefused(f"GET /memory/facts answered {status}")
    if not body:
        raise PassRefused(
            f"no facts readable for entity {subject!r} — the loop did not close"
        )
    fact = body[0]
    return (
        f"fact readable: {fact.get('entity_id')} "
        f"{fact.get('predicate')} {fact.get('object_value')}"
    )


def check_sandbox(run: ComposeRunner, service: str) -> str:
    """6. The container's own doctor reports the container sandbox backend.

    ``paa doctor`` inside the container builds its own runtime from the same
    environment — the same substrate the daemon runs on — and its sandbox
    row reports the live backend. A deployment silently degraded to the
    subprocess backend would run untrusted plan steps on the host while
    looking healthy: this check exists to catch exactly that.

    The check goes through the compose runner's own service door so the
    operator's ``--compose`` flag (files, project name) applies here too.
    """
    out = run(["exec", "-T", service, "paa", "doctor"])
    # The doctor renders a Rich table; the sandbox row's value carries the
    # backend name and isolation level, e.g. "docker (VM)" or
    # "subprocess (PROCESS)". Parse the row label, not the layout.
    for line in out.splitlines():
        if "sandbox" in line and (
            "docker" in line or "subprocess" in line or "none" in line
        ):
            if "subprocess" in line or "none" in line:
                raise PassRefused(
                    f"the container's sandbox degraded: {line.strip()[:200]} — "
                    "untrusted plan steps would run without container isolation"
                )
            return f"container sandbox: {line.strip()[:200]}"
    raise PassRefused(
        "could not find the sandbox row in the container doctor's output — "
        "report this, the parser or the surface changed"
    )


def check_task(fetch: Fetcher, goal: str, timeout_s: float) -> str:
    """7 (--with-task). A real task to a terminal phase, needing the model."""
    status, body = fetch(
        "POST",
        "/tasks",
        {"goal": goal, "run": True, "modality": "SIMPLE"},
    )
    if status != 201 or not isinstance(body, dict):
        raise PassRefused(f"POST /tasks answered {status}: {str(body)[:300]}")
    cid = str(body["correlation_id"])
    phase = str(body.get("phase", "?"))
    deadline = time.monotonic() + timeout_s
    while phase not in {"COMMITTED", "FAILED", "ABANDONED"} and time.monotonic() < deadline:
        status, body = fetch("GET", f"/tasks/{cid}")
        if status != 200 or not isinstance(body, dict):
            raise PassRefused(f"GET /tasks/{cid} answered {status}")
        phase = str(body.get("phase", "?"))
        time.sleep(2.0)
    if phase != "COMMITTED":
        # The ledger tail is the evidence a failed task owes its operator.
        tail = ""
        status, events = fetch("GET", f"/ledger/{cid}")
        if status == 200 and isinstance(events, list):
            kinds = [str(e.get("event_type", e.get("type", "?"))) for e in events[-8:]]
            tail = f"; ledger tail: {' > '.join(kinds)}"
        raise PassRefused(f"task {cid} ended in phase {phase}{tail}")
    return f"task {cid} COMMITTED"


# ---------------------------------------------------------------------------
# The driver
# ---------------------------------------------------------------------------


def run_pass(
    fetch: Fetcher,
    compose: ComposeRunner | None,
    *,
    with_task: str | None = None,
    with_sandbox: bool = True,
    service: str = "paa",
    daemon_timeout_s: float = DEFAULT_DAEMON_TIMEOUT_S,
    task_timeout_s: float = 300.0,
) -> tuple[bool, list[str]]:
    """Run every requested check; ``(held, report_lines)``.

    The report lines are the pass's evidence either way; ``held`` is False
    the moment any check refuses. Checks after a refusal still run when they
    can (an operator wants the whole picture, not the first wart), except
    where one check's output feeds the next.
    """
    lines: list[str] = []
    held = True

    def record(name: str, ok: bool, evidence: str) -> None:
        nonlocal held
        held = held and ok
        lines.append(f"[{'PASS' if ok else 'FAIL'}] {name}: {evidence}")

    def attempt(name: str, fn: Callable[[], str]) -> None:
        try:
            record(name, True, fn())
        except PassRefused as exc:
            record(name, False, str(exc))

    if compose is not None:
        attempt("compose-up", lambda: check_compose_up(compose))
    attempt("health", lambda: check_health(fetch))
    attempt("backends", lambda: check_backends(fetch))

    # The daemon-loop and memory-read pair: the loop names the subject the
    # read must find, so a refused loop skips the read (its input is gone).
    subject_holder: list[str] = []

    def daemon_loop() -> str:
        subject = f"live-pass-{uuid4().hex[:8]}"
        subject_holder.append(subject)
        return check_daemon_loop_with_subject(fetch, subject, daemon_timeout_s)

    attempt("daemon-loop", daemon_loop)
    if subject_holder and held:
        attempt("memory-read", lambda: check_memory_read(fetch, subject_holder[0]))
    elif subject_holder:
        # The loop refused; the read has no fact to find. Record why rather
        # than silently skipping: the fail-closed rule.
        record(
            "memory-read",
            False,
            "skipped — the daemon loop did not deliver a processed signal to read",
        )

    if with_sandbox and compose is not None:
        attempt("sandbox", lambda: check_sandbox(compose, service))
    elif with_sandbox:
        record(
            "sandbox",
            False,
            "skipped — no compose runner wired; the sandbox check needs the container",
        )

    if with_task is not None:
        attempt("task", lambda: check_task(fetch, with_task, task_timeout_s))

    return held, lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="live_server_pass",
        description=(
            "The Docker live-server pass: prove the deployment, not the tests. "
            "Run it on the Docker host after `docker compose up -d --build`."
        ),
    )
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8787",
        help="The ingestion API base URL (default: the compose-published loopback).",
    )
    parser.add_argument(
        "--compose",
        default="docker compose",
        help="The compose command, split on spaces (default: 'docker compose').",
    )
    parser.add_argument(
        "--no-compose",
        action="store_true",
        help="Skip the compose-up and sandbox checks (only the API surface).",
    )
    parser.add_argument(
        "--service",
        default="paa",
        help="The runtime service name for in-container checks (default: paa).",
    )
    parser.add_argument(
        "--no-sandbox",
        action="store_true",
        help="Skip the container sandbox check (a deployment deliberately on "
        "subprocess isolation).",
    )
    parser.add_argument(
        "--with-task",
        metavar="GOAL",
        default=None,
        help="Also drive one real task to COMMITTED (needs the model provider).",
    )
    parser.add_argument(
        "--daemon-timeout-s",
        type=float,
        default=DEFAULT_DAEMON_TIMEOUT_S,
        help="Budget for the daemon-loop check (default: 120s).",
    )
    parser.add_argument(
        "--task-timeout-s",
        type=float,
        default=300.0,
        help="Budget for the --with-task check (default: 300s).",
    )
    parser.add_argument("--json", action="store_true", help="Emit the report as JSON.")
    args = parser.parse_args(argv)

    base_url = args.base_url.rstrip("/")

    # The loopback audit: the ingestion API is loopback-only by design
    # (Settings._enforce_loopback; the compose file binds the host port to
    # 127.0.0.1). A pass pointed at someone else's PAA would ingest signals
    # and read facts from a runtime the operator does not own — the same
    # trust boundary the runtime itself enforces, applied at this script's
    # own edge.
    from urllib.parse import urlparse

    parsed = urlparse(base_url)
    host = (parsed.hostname or "").lower()
    if host not in {"127.0.0.1", "localhost", "::1"}:
        print(
            f"refusing base-url {base_url!r}: the ingestion API is loopback-only "
            "by design; point the pass at your own deployment",
            file=sys.stderr,
        )
        return 2

    fetch = _real_fetcher(base_url)
    compose = None if args.no_compose else _real_compose_runner(args.compose.split())
    held, lines = run_pass(
        fetch,
        compose,
        with_task=args.with_task,
        with_sandbox=not args.no_sandbox,
        service=args.service,
        daemon_timeout_s=args.daemon_timeout_s,
        task_timeout_s=args.task_timeout_s,
    )

    if args.json:
        print(json.dumps({"held": held, "report": lines}, indent=2))
    else:
        print("Docker live-server pass" + ("" if held else " — REFUSED"))
        for line in lines:
            print(f"  {line}")
    return 0 if held else 1


if __name__ == "__main__":
    raise SystemExit(main())
