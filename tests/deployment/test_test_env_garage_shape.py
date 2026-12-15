"""``scripts/test-env.sh`` generates its Garage secrets write-once; none are committed.

P0-8 / T-102. The no-root bring-up script committed two static credentials
inside the ``garage.toml`` heredoc — ``rpc_secret = "9a52a01c…ac9"`` (64 hex)
and ``admin_token = "paa-test-admin-token"`` — plus the same 64-hex value
re-exported as ``GARAGE_RPC_SECRET`` (a vestigial export: the garage CLI calls
all pass ``-c "$RUN/garage.toml"`` and nothing reads the variable). A cluster
gossip secret and an admin token living forever in git history is exactly the
standing hole the audit flagged.

The fix generates both secrets at ``up`` with ``openssl rand`` (a documented
``/dev/urandom`` fallback when openssl is absent), stores them **write-once**
under the script's own run dir (the home ``garage-creds`` and ``redis.pid``
already use), mode 0600, and substitutes them into the heredoc through the
existing ``sed`` placeholder mechanism.

Why write-once and not per-``up`` rotation: ``down`` pkills garage but never
wipes ``$RUN/garage-meta`` / ``$RUN/garage-data`` — restart-with-persisted-data
is the script's promise — and a regenerated ``rpc_secret`` against an existing
meta dir is the break the investigation flagged as its top risk for this item.
The ``[ ! -s ]`` guard makes rotation impossible while the file exists (a
non-empty file), so the secret always matches the meta dir it created. The
SeaweedFS keys one block over are explicitly out of scope (orchestrator
decision, Track B) and stay static.

These are structural shape locks over the raw script text — the
``test_test_env_redis.py`` pattern (slice the section between its seam
markers). They never start a server and never download anything: the Garage
block is asserted, not executed. Fail-before discipline: the no-static-literal,
generation, placeholder and export assertions all failed against the pre-fix
script (verbatim RED runs in the T-102 report); the scope guards — the seaweed
slice keeps its static keys, and ``down`` keeps never touching the Garage data
dirs — were green before and after, and lock what this change must NOT do.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "test-env.sh"

# A committed 64-hex literal (the old rpc_secret). Note this cannot match the
# script's own *grep patterns* for hex of that width — `Secret key: [0-9a-f]{64}`
# contains no run of 64 hex characters, only the notation for one.
STATIC_64HEX = re.compile(r"[0-9a-f]{64}")
STATIC_ADMIN_TOKEN = "paa-test-admin-token"

RPC_SECRET_FILE = '$RUN/garage.rpc_secret'
ADMIN_TOKEN_FILE = '$RUN/garage.admin_token'


def _script_text() -> str:
    return SCRIPT.read_text()


def _garage_section() -> str:
    """The Garage bring-up block inside up_s3, from its guard to its last line."""
    text = _script_text()
    start = text.index("if ! curl -s -o /dev/null http://127.0.0.1:9020/")
    end = text.index('echo "s3: seaweedfs on :9000, garage on :9020"')
    return text[start:end]


def _seaweed_section() -> str:
    """The SeaweedFS block (and its banner), from the S3 seam to the Garage guard."""
    text = _script_text()
    start = text.index("# ---- Two distinct S3")
    end = text.index("if ! curl -s -o /dev/null http://127.0.0.1:9020/")
    return text[start:end]


def _down_section() -> str:
    """The `down` case body."""
    text = _script_text()
    start = text.index("\ndown)")
    end = text.index(";;", start)
    return text[start:end]


class TestNoStaticGarageSecretLiterals:
    """The two committed credentials are gone from the Garage block."""

    def test_no_static_rpc_secret_literal(self):
        match = STATIC_64HEX.search(_garage_section())
        assert not match, (
            f"a 64-hex literal is committed in the garage section "
            f"({match.group(0)!r} at offset {match.start()}) — P0-8 moved the "
            "rpc_secret to startup generation; it must not return"
        )

    def test_no_static_admin_token_literal(self):
        assert STATIC_ADMIN_TOKEN not in _garage_section(), (
            'the committed admin token ("paa-test-admin-token") is back in the '
            "garage section — P0-8 replaced it with a generated write-once value"
        )


class TestSecretsAreGeneratedWriteOnce:
    """Generation, the write-once guard, the fallback and the 0600 mode are all there."""

    def test_generation_uses_openssl_with_an_urandom_fallback(self):
        section = _garage_section()
        assert "openssl rand -hex 32" in section, (
            "rpc_secret generation (openssl rand -hex 32) missing"
        )
        assert "openssl rand -hex 24" in section, (
            "admin_token generation (openssl rand -hex 24) missing"
        )
        assert "/dev/urandom" in section, (
            "the documented /dev/urandom fallback for hosts without openssl "
            "is missing"
        )

    def test_both_secret_files_are_write_once_guarded(self):
        section = _garage_section()
        for secret_file in (RPC_SECRET_FILE, ADMIN_TOKEN_FILE):
            # `-s` (exists and non-empty): the file is written once; a second
            # `up` — including the restart-after-`down` case that must match
            # the persisted meta dir — never regenerates it.
            assert f'[ ! -s "{secret_file}" ]' in section, (
                f"{secret_file} lost its write-once guard; per-up rotation "
                "against persisted garage-meta is the break this design exists "
                "to prevent"
            )

    def test_generated_files_get_restrictive_mode(self):
        section = _garage_section()
        for secret_file in (RPC_SECRET_FILE, ADMIN_TOKEN_FILE):
            assert f'chmod 600 "{secret_file}"' in section, (
                f"{secret_file} is not written mode 0600"
            )

    def test_secret_files_live_in_the_run_dir(self):
        # The run dir is the script's own state home (where garage-creds and
        # redis.pid already live) — never the repo tree.
        section = _garage_section()
        assert "$RUN/garage.rpc_secret" in section
        assert "$RUN/garage.admin_token" in section


class TestTheHeredocCarriesPlaceholdersFilledBySed:
    """The config heredoc stays quoted; secrets ride the existing sed mechanism."""

    def test_placeholders_replaced_the_literals(self):
        section = _garage_section()
        assert 'rpc_secret = "RPC_SECRET_PLACEHOLDER"' in section
        assert 'admin_token = "ADMIN_TOKEN_PLACEHOLDER"' in section

    def test_sed_fills_both_placeholders(self):
        section = _garage_section()
        assert '"s|RPC_SECRET_PLACEHOLDER|$PAA_RPC_SECRET|g"' in section
        assert '"s|ADMIN_TOKEN_PLACEHOLDER|$PAA_ADMIN_TOKEN|g"' in section

    def test_the_heredoc_stays_quoted(self):
        # A quoted heredoc (`<<'EOF'`) expands nothing, so a secret can never
        # leak in through shell expansion inside the block itself — the
        # substitution must go through sed, which the assertions above pin.
        assert "cat > \"$RUN/garage.toml\" <<'EOF'" in _garage_section()

    def test_both_generated_values_are_exported(self):
        # The old export was vestigial but kept-and-fixed, not dropped: it now
        # exports the generated values (and the admin token gains its own name
        # for future admin-API consumers).
        section = _garage_section()
        assert 'export GARAGE_RPC_SECRET="$PAA_RPC_SECRET"' in section
        assert 'export GARAGE_ADMIN_TOKEN="$PAA_ADMIN_TOKEN"' in section


class TestTheScopeGuards:
    """What this change must NOT do: touch SeaweedFS, or break down's promise."""

    def test_the_seaweed_block_is_untouched_and_out_of_scope(self):
        # Track B's decision recorded as a lock: the SeaweedFS keys remain the
        # static localhost test-server identity creds this fix deliberately
        # did not rotate. If they are ever rotated, update this test with the
        # plan-deviation note.
        section = _seaweed_section()
        assert '"accessKey": "paa-test-key"' in section
        assert '"secretKey": "paa-test-secret"' in section
        # ...and the Garage assertions above cannot fire on this block: the
        # slices do not overlap.
        assert STATIC_ADMIN_TOKEN not in section
        assert STATIC_64HEX.search(section) is None

    def test_down_preserves_the_garage_data_dirs(self):
        # The invariant that makes write-once safe: `down` pkills the servers
        # but never wipes garage-meta/garage-data, so a restart keeps the same
        # meta dir and the same (never-regenerated) secret keeps matching.
        down = _down_section()
        assert "garage-meta" not in down and "garage-data" not in down, (
            "`down` learned to wipe the Garage data dirs; with persisted meta "
            "gone, restart-with-data — and the write-once secret design — is "
            "broken by definition"
        )
