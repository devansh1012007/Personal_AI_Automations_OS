#!/usr/bin/env bash
# The no-root test environment: every server-gated suite, on one sandbox.
#
# Brings up the four servers the default suite skips without (Redis,
# PostgreSQL with pg_trgm + pgvector, two distinct S3 implementations),
# prints the environment variables that un-skip their suites, and starts
# nothing that needs root. Servers run under /tmp; rerunning is safe.
#
# The suites themselves stay skip-gated (that is their contract with a
# laptop); this script is how a sandbox meets the contract instead.
#
# Prerequisites (one-off):
#   pip install -e ".[dev]" qdrant-client kuzu psycopg psycopg_pool boto3 \
#       sentence-transformers pgserver redislite
#   pip install torch --index-url https://download.pytorch.org/whl/cpu
#
# Usage:
#   scripts/test-env.sh up      # start every server, print the env line
#   scripts/test-env.sh status  # what is up
#   scripts/test-env.sh down    # stop everything started here
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUN=/tmp/paa-test-env
mkdir -p "$RUN"

# One interpreter, resolved once: the ping check and the keeper must use
# the same python. `redis_ping`'s raw-socket check used `$(command -v
# python)` while the keeper had its own python-or-python3 fallback — on a
# host that ships only python3, every ping failed, so `status` reported
# "redis: down" and `up_redis` said FAILED while the server was up: a
# false status, which is exactly what the finding is about.
PYBIN="$(command -v python || command -v python3 || true)"
if [ -z "$PYBIN" ]; then
    echo "test-env: no python interpreter found (need python or python3)" >&2
    exit 1
fi

# ---- Redis (redislite ships a real redis-server) --------------------
# redislite tears the server it spawned down when the owning python exits
# (its atexit shutdown), so the old shape here — a heredoc python that
# constructed Redis() and returned — killed the server it had just
# started before the ping loop ran, and "redis: up" was printed after 20
# failed pings (audit WS-H12 #6). The fix: a keeper process owns the
# client and parks in signal.pause(); the server lives as long as the
# keeper, and `down` TERMs the keeper, whose handler shuts the server
# down explicitly.
redis_ping() {
    # A real PING. With redis-cli when it is installed, a raw socket
    # otherwise — the check must not silently pass because a tool is
    # missing, and must not silently fail for the same reason.
    if command -v redis-cli >/dev/null 2>&1; then
        redis-cli -h 127.0.0.1 -p 6379 ping 2>/dev/null | grep -q PONG
    else
        "$PYBIN" -c 'import socket
s = socket.create_connection(("127.0.0.1", 6379), 1.0)
s.sendall(b"*1\r\n$4\r\nPING\r\n")
raise SystemExit(0 if b"+PONG" in s.recv(64) else 1)' 2>/dev/null
    fi
}

up_redis() {
    if redis_ping; then
        echo "redis: already up on 6379"; return
    fi
    cat >"$RUN/redis-keeper.py" <<'PY'
"""Own the redislite server for as long as the shell needs it.

redislite shuts the server down when the owning python exits (atexit),
so a heredoc that constructs Redis() and returns kills the server it
just started (audit WS-H12 #6). This process parks holding the client;
SIGTERM shuts the server down explicitly so `down` is real cleanup, not
an orphan.
"""
import os, signal, sys
import redislite

r = redislite.Redis(serverconfig={
    "port": "6379", "bind": "127.0.0.1", "save": "", "appendonly": "no",
})

def _stop(signum, frame):
    try:
        r.shutdown()
    finally:
        sys.exit(0)

signal.signal(signal.SIGTERM, _stop)
signal.signal(signal.SIGINT, _stop)
print("keeper: pid=%d owning the redislite server" % os.getpid(), flush=True)
signal.pause()
PY
    # Probe for one interpreter that can actually import redislite. The
    # sandbox's default `python` is a venv without it while the project
    # venv has it; a wrong interpreter made the old heredoc shape die
    # silently in its log. Nothing importable: fail fast and honest here —
    # no nohup, no 20x0.5s ping loop against a keeper that died on
    # ImportError.
    local cand keeper_bin=""
    for cand in "$PYBIN" python python3; do
        if "$cand" -c 'import redislite' >/dev/null 2>&1; then
            keeper_bin="$cand"
            break
        fi
    done
    if [ -z "$keeper_bin" ]; then
        echo "redis: no interpreter has redislite importable (pip install redislite)" >&2
        return 1
    fi
    nohup "$keeper_bin" "$RUN/redis-keeper.py" >"$RUN/redis.log" 2>&1 &
    echo $! >"$RUN/redis.pid"
    for _ in $(seq 20); do
        redis_ping && break
        sleep 0.5
    done
    if redis_ping; then
        echo "redis: up on 6379 (redislite, keeper $(cat "$RUN/redis.pid"))"
    else
        echo "redis: FAILED to come up on 6379 (log: $RUN/redis.log)" >&2
        return 1
    fi
}

# ---- PostgreSQL (pgserver's binaries; pg_trgm compiled from the PG source,
#      pgvector built from a pinned release when pgserver omits it) ----
# The package is located through the RUNNING interpreter, not a hardwired
# minor version: the prerequisites block pins no python version, and a
# `lib/python3.12/...` path in a 3.11/3.13 venv made `up_postgres` fail with
# the misleading "pgserver not installed" even when pgserver was installed
# for the interpreter in use. `|| true` keeps a missing pgserver flowing
# into the honest `-x` guard below — that guard is the real signal.
PGBIN="$($PYBIN -c 'import pgserver, os; print(os.path.join(os.path.dirname(pgserver.__file__), "pginstall", "bin"))' 2>/dev/null || true)"
PGVECTOR_VERSION="0.8.0"
PGVECTOR_SHA256="867a2c328d4928a5a9d6f052cd3bc78c7d60228a9b914ad32aa3db88e9de27b0"
up_postgres() {
    [ -x "$PGBIN/pg_ctl" ] || { echo "postgres: pgserver not installed"; return 1; }
    if [ -S "$RUN/pg/.s.PGSQL.5432" ] && "$PGBIN/pg_isready" -q -h "$RUN/pg" 2>/dev/null; then
        echo "postgres: already up on $RUN/pg"; return
    fi
    rm -rf "$RUN/pg" && mkdir -p "$RUN/pg"
    "$PGBIN/initdb" -D "$RUN/pg" -U postgres --auth=trust -E UTF8 >"$RUN/pg-initdb.log" 2>&1
    "$PGBIN/pg_ctl" -D "$RUN/pg" -l "$RUN/pg-server.log" \
        -o "-k $RUN/pg -p 5432 -c listen_addresses=" start >/dev/null
    # pg_trgm is a contrib extension the pgserver build omits; compile it
    # from the matching source against the shipped server headers.
    if ! ls "$PGBIN/../share/postgresql/extension/" 2>/dev/null | grep -q "^pg_trgm.control"; then
        local ver="$("$PGBIN/pg_config" --version | grep -oE '[0-9]+\.[0-9]+')"
        curl -sSL "https://ftp.postgresql.org/pub/source/v${ver}/postgresql-${ver}.tar.bz2" -o "$RUN/pgsrc.tar.bz2"
        tar -xjf "$RUN/pgsrc.tar.bz2" -C "$RUN"
        cp -r "$RUN/postgresql-${ver}/contrib/pg_trgm" "$RUN/trgm-build"
        (cd "$RUN/trgm-build" && make USE_PGXS=1 PG_CONFIG="$PGBIN/pg_config" -j2 >/dev/null \
            && make USE_PGXS=1 PG_CONFIG="$PGBIN/pg_config" install >/dev/null)
    fi
    # pgvector is a third-party extension the pgserver build may omit; build
    # it from a pinned release tag against the shipped server headers.
    if [ ! -f "$PGBIN/../share/postgresql/extension/vector.control" ]; then
        (
            pgv_tmp="$(mktemp -d "$RUN/pgvector-build.XXXXXX")"
            trap 'rm -rf "$pgv_tmp"' EXIT
            curl -fsSL --retry 5 \
                "https://github.com/pgvector/pgvector/archive/refs/tags/v${PGVECTOR_VERSION}.tar.gz" \
                -o "$pgv_tmp/pgvector.tar.gz"
            echo "${PGVECTOR_SHA256}  $pgv_tmp/pgvector.tar.gz" | sha256sum -c -
            tar -xzf "$pgv_tmp/pgvector.tar.gz" -C "$pgv_tmp"
            cd "$pgv_tmp/pgvector-${PGVECTOR_VERSION}"
            make PG_CONFIG="$PGBIN/pg_config" -j2 >/dev/null
            make PG_CONFIG="$PGBIN/pg_config" install >/dev/null
        )
    fi
    "$PGBIN/psql" -h "$RUN/pg" -p 5432 -U postgres -d postgres \
        -v ON_ERROR_STOP=1 \
        -c "CREATE EXTENSION IF NOT EXISTS pg_trgm;" \
        -c "CREATE EXTENSION IF NOT EXISTS vector;" >/dev/null
    echo "postgres: up (socket $RUN/pg, trust auth, pg_trgm + vector present)"
}

# One write-once secret generator for the Garage block: create $1 (a path
# under $RUN) holding $2 random bytes as lowercase hex — but only when the
# file is missing or EMPTY. `-s` is the whole write-once contract (P0-8): an
# empty or missing file is (re)generated; a NON-EMPTY file is never touched,
# even if it looks corrupt (a truncated write, ENOSPC) — regenerating a
# secret against the persisted garage-meta dir it created is the worse
# failure, so corruption is for the operator to diagnose, never auto-rotated.
# openssl is used when present; the /dev/urandom fallback keeps a bare host
# booting (both paths emit hex-only bytes, so the sed substitution stays
# injection-free). The file lands mode 0600.
generate_garage_secret() {
    local file="$1" nbytes="$2"
    if [ ! -s "$file" ]; then
        openssl rand -hex "$nbytes" >"$file" 2>/dev/null \
            || { head -c "$nbytes" /dev/urandom | od -An -tx1 | tr -d ' \n' \
                >"$file"; }
        chmod 600 "$file"
    fi
}

# ---- Two distinct S3 implementations (SeaweedFS + Garage), no docker ----
up_s3() {
    mkdir -p "$RUN"
    if ! curl -s -o /dev/null http://127.0.0.1:9000/; then
        # The seaweed tarball is not a clean single-dir archive; extract
        # just the binary. MinIO's OSS server is archived (410 Gone), so
        # SeaweedFS + Garage are the two distinct implementations.
        if [ ! -x "$RUN/weed" ]; then
            curl -sSL -o "$RUN/seaweed.tar.gz" \
                https://github.com/seaweedfs/seaweedfs/releases/download/3.90/linux_amd64.tar.gz
            tar -xzf "$RUN/seaweed.tar.gz" -C "$RUN" weed
            chmod +x "$RUN/weed"
        fi
        cat > "$RUN/seaweed-s3.json" <<'EOF'
{"identities": [{"name": "paa-test",
  "credentials": [{"accessKey": "paa-test-key", "secretKey": "paa-test-secret"}],
  "actions": ["Admin", "Read", "Write", "List", "Tagging"]}]}
EOF
        mkdir -p "$RUN/seaweed-data"
        ("$RUN/weed" server -ip 127.0.0.1 -dir="$RUN/seaweed-data" -volume.max 0 \
            -filer -s3 -s3.port 9000 -s3.config "$RUN/seaweed-s3.json" \
            -master.port 9333 -volume.port 8080 >"$RUN/seaweed.log" 2>&1 &)
    fi
    if ! curl -s -o /dev/null http://127.0.0.1:9020/; then
        [ -x "$RUN/garage" ] || { curl -sSL -o "$RUN/garage" \
            "https://garagehq.deuxfleurs.fr/_releases/v1.0.1/x86_64-unknown-linux-musl/garage" \
            && chmod +x "$RUN/garage"; }
        mkdir -p "$RUN/garage-meta" "$RUN/garage-data"
        # P0-8: the cluster secret and the admin token are generated once and
        # stored write-once under $RUN (the home garage-creds and redis.pid
        # already use) instead of being committed literals. Write-once is the
        # load-bearing half: `down` never wipes garage-meta/garage-data, so a
        # restart runs against the meta dir the original secret created — a
        # per-up rotation would break restart-with-persisted-data. The whole
        # contract (write-once guard, openssl + urandom fallback, 0600 mode)
        # lives in generate_garage_secret above, so both files share one
        # implementation and the shape tests can execute it verbatim.
        generate_garage_secret "$RUN/garage.rpc_secret" 32
        generate_garage_secret "$RUN/garage.admin_token" 24
        PAA_RPC_SECRET="$(cat "$RUN/garage.rpc_secret")"
        PAA_ADMIN_TOKEN="$(cat "$RUN/garage.admin_token")"
        cat > "$RUN/garage.toml" <<'EOF'
metadata_dir = "GARAGE_RUN/garage-meta"
data_dir = "GARAGE_RUN/garage-data"
db_engine = "lmdb"
replication_mode = "none"
rpc_bind_addr = "127.0.0.1:3901"
rpc_public_addr = "127.0.0.1:3901"
rpc_secret = "RPC_SECRET_PLACEHOLDER"
[s3_api]
s3_region = "us-east-1"
api_bind_addr = "127.0.0.1:9020"
root_domain = ".s3.garage.localhost"
[s3_web]
bind_addr = "127.0.0.1:3902"
root_domain = ".web.garage.localhost"
index = "index.html"
[admin]
api_bind_addr = "127.0.0.1:3903"
admin_token = "ADMIN_TOKEN_PLACEHOLDER"
EOF
        sed -i -e "s|GARAGE_RUN|$RUN|g" -e "s|RPC_SECRET_PLACEHOLDER|$PAA_RPC_SECRET|g" \
            -e "s|ADMIN_TOKEN_PLACEHOLDER|$PAA_ADMIN_TOKEN|g" "$RUN/garage.toml"
        # The assembled toml carries both secrets after the sed — the cat
        # heredoc created it under the operator's umask (typically 0644) and
        # nothing tightened it — so the restrictive mode is set HERE, after
        # the last write that puts a secret into the file (R-W1-001; a
        # script-wide umask 077 was rejected: it would also tighten
        # unrelated files like redis.pid and the logs).
        chmod 600 "$RUN/garage.toml"
        ("$RUN/garage" -c "$RUN/garage.toml" server >"$RUN/garage.log" 2>&1 &)
        sleep 3
        # Kept-and-fixed, not dropped: the old export carried a committed
        # literal and nothing read it (the CLI calls use -c). It now exports
        # the generated values, and the admin token gains its own name for
        # future admin-API consumers.
        export GARAGE_RPC_SECRET="$PAA_RPC_SECRET"
        export GARAGE_ADMIN_TOKEN="$PAA_ADMIN_TOKEN"
        local node
        node=$("$RUN/garage" -c "$RUN/garage.toml" status | grep -oE '^[0-9a-f]{16}' | head -1)
        "$RUN/garage" -c "$RUN/garage.toml" layout assign -z dc1 -c 1G "$node" >/dev/null 2>&1 || true
        "$RUN/garage" -c "$RUN/garage.toml" layout apply --version 1 >/dev/null 2>&1 || true
        if ! "$RUN/garage" -c "$RUN/garage.toml" key info paa-test >/dev/null 2>&1; then
            "$RUN/garage" -c "$RUN/garage.toml" key create paa-test >"$RUN/garage-key.txt" 2>&1
            # The key file carries the S3 secret key material: mode 0600 like
            # every other secret-bearing file in this block (R-W1-001).
            chmod 600 "$RUN/garage-key.txt"
        fi
        "$RUN/garage" -c "$RUN/garage.toml" key allow --create-bucket paa-test >/dev/null 2>&1 || true
        GK=$(grep -oE 'GK[0-9a-f]{24}' "$RUN/garage-key.txt" | head -1 || true)
        GS=$(grep -oE 'Secret key: [0-9a-f]{64}' "$RUN/garage-key.txt" | cut -d' ' -f3 || true)
        echo "$GK $GS" > "$RUN/garage-creds"
    fi
    echo "s3: seaweedfs on :9000, garage on :9020"
}

case "${1:-up}" in
up)
    up_redis
    up_postgres
    up_s3
    sleep 8  # raft elections
    if [ -f "$RUN/garage-creds" ]; then
        read -r GK GS < "$RUN/garage-creds"
    else
        GK="GK-see-garage-key.txt"; GS="see-garage-key.txt"
    fi
    cat <<EOF

Run the suite with:

  PAA_TEST_POSTGRES_DSN='postgresql://postgres:@/postgres?host=$RUN/pg' \\
  PAA_TEST_S3_ENDPOINT=http://127.0.0.1:9000 \\
  PAA_TEST_S3_ACCESS_KEY=paa-test-key PAA_TEST_S3_SECRET_KEY=paa-test-secret \\
  PAA_TEST_S3_GARAGE_ENDPOINT=http://127.0.0.1:9020 \\
  PAA_TEST_S3_GARAGE_ACCESS_KEY=$GK \\
  PAA_TEST_S3_GARAGE_SECRET_KEY=$GS \\
  python -m pytest tests/ -o addopts=""
EOF
    ;;
status)
    redis_ping && echo "redis: up on 6379" || echo "redis: down"
    "$PGBIN/pg_isready" -h "$RUN/pg" 2>/dev/null || echo "postgres: down"
    curl -s -o /dev/null -w "seaweedfs(9000): %{http_code}\n" http://127.0.0.1:9000/ || echo "seaweedfs: down"
    curl -s -o /dev/null -w "garage(9020): %{http_code}\n" http://127.0.0.1:9020/ || echo "garage: down"
    ;;
down)
    pkill -f "weed server" 2>/dev/null || true
    pkill -f "garage.*garage.toml" 2>/dev/null || true
    [ -x "$PGBIN/pg_ctl" ] && "$PGBIN/pg_ctl" -D "$RUN/pg" stop -m fast >/dev/null 2>&1 || true
    # TERM the keeper; its handler shuts the redislite server it owns down.
    [ -f "$RUN/redis.pid" ] && kill -TERM "$(cat "$RUN/redis.pid")" 2>/dev/null || true
    # The one bare redis-cli call left: resolved from PATH, or from
    # redislite's bundled binary (redislite ships bin/redis-cli inside the
    # package, which is not on the system PATH), and skipped cleanly when
    # neither exists — a missing tool must not make `down` lie or hang.
    REDIS_CLI="$(command -v redis-cli || "$PYBIN" -c 'import redislite, os; print(os.path.join(os.path.dirname(redislite.__file__), "bin", "redis-cli"))' 2>/dev/null || true)"
    if [ -n "$REDIS_CLI" ]; then
        "$REDIS_CLI" -h 127.0.0.1 -p 6379 shutdown nosave 2>/dev/null || true
    fi
    echo "down"
    ;;
*)
    echo "usage: $0 {up|status|down}" >&2; exit 2 ;;
esac
