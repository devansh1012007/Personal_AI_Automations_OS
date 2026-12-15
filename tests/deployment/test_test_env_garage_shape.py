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
existing ``sed`` placeholder mechanism. The assembled ``garage.toml`` (which
carries both secrets after the sed) and ``garage-key.txt`` (which carries the
S3 secret key) are chmod'ed 0600 as well — R-W1-001, closing the gap the
first pass left: the source secret files were 0600 but the derived files
inherited the operator's umask.

Why write-once and not per-``up`` rotation: ``down`` pkills garage but never
wipes ``$RUN/garage-meta`` / ``$RUN/garage-data`` — restart-with-persisted-data
is the script's promise — and a regenerated ``rpc_secret`` against an existing
meta dir is the break the investigation flagged as its top risk for this item.
The ``[ ! -s ]`` guard makes rotation impossible while the file exists (a
non-empty file), so the secret always matches the meta dir it created. The
SeaweedFS keys one block over are explicitly out of scope (orchestrator
decision, Track B) and stay static.

Most of these are structural shape locks over the raw script text — the
``test_test_env_redis.py`` pattern (slice the section between its seam
markers). The generation logic goes one step further: TREV-01 (R-W1-101)
showed a text-only lock lets a mangled ``/dev/urandom`` fallback ship green
(mutations S7/S8: ``head -c 16``, a dropped ``tr -d ' \n'``), so
``TestTheGenerationFunctionExecutes`` below runs the script's real
``generate_garage_secret`` — sliced verbatim from the script at test time —
in a bash subshell and pins its output contract (hex shape, byte counts,
mode 0600, write-once). No server is started and nothing is downloaded; the
subshell PATH is built from explicit symlinks so the openssl path and the
fallback path are both exercised deterministically.

Fail-before discipline: the no-static-literal, generation, placeholder and
export assertions all failed against the pre-fix script (verbatim RED runs
in the T-102 report); the scope guards — the seaweed slice keeps its static
keys, and ``down`` keeps never touching the Garage data dirs — were green
before and after, and lock what this change must NOT do.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import ClassVar

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "test-env.sh"

# A committed 64-hex literal (the old rpc_secret). Note this cannot match the
# script's own *grep patterns* for hex of that width — `Secret key: [0-9a-f]{64}`
# contains no run of 64 hex characters, only the notation for one.
STATIC_64HEX = re.compile(r"[0-9a-f]{64}")
STATIC_ADMIN_TOKEN = "paa-test-admin-token"

# The shared write-once generator the Garage block calls. Its definition is
# sliced verbatim from the script at test time — what the behavior tests
# execute is exactly what ships, not a replica that could drift.
GENERATION_FUNCTION_NAME = "generate_garage_secret"

BASH = shutil.which("bash") or "/bin/bash"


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


def _generation_function_text() -> str:
    """The verbatim source of the script's generate_garage_secret function."""
    text = _script_text()
    start = text.index(f"{GENERATION_FUNCTION_NAME}() {{")
    end = text.index("\n}", start)
    return text[start : end + 2]


def _isolated_bin(tmp_path: Path, tools: tuple[str, ...]) -> str:
    """A PATH whose single bin dir holds exactly the named host tools.

    Symlinks resolved from the host: the subshell can call these and nothing
    else, so ``openssl``'s absence is simulated by simply not linking it,
    deterministically, on any host that happens to have it.
    """
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for tool in tools:
        host = shutil.which(tool)
        assert host, f"{tool} missing on this host; cannot build the isolated PATH"
        os.symlink(host, bindir / tool)
    return str(bindir)


def _run_generation(
    tmp_path: Path, calls: Sequence[tuple[str, int]], path_dir: str
) -> Path:
    """Execute the script's real generation function in a bash subshell.

    The subshell mirrors the script's own execution conditions (``set -euo
    pipefail``, the function sourced verbatim, the same call lines the
    Garage block uses) and nothing else — no servers, no downloads.
    """
    run = tmp_path / "run"
    run.mkdir(exist_ok=True)
    script = "\n".join(
        [
            "set -euo pipefail",
            f"RUN={shlex.quote(str(run))}",
            _generation_function_text(),
            *[f'{GENERATION_FUNCTION_NAME} "$RUN/{name}" {n}' for name, n in calls],
            "",
        ]
    )
    proc = subprocess.run(
        [BASH, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env={"PATH": path_dir},
    )
    assert proc.returncode == 0, (
        f"generation subshell failed (exit {proc.returncode}): "
        f"{proc.stderr or proc.stdout!r}"
    )
    return run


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
    """The Garage block wires the shared write-once generator in correctly.

    The generation contract itself (write-once guard, openssl + fallback,
    0600 mode) lives in one shared function; its text is locked here and its
    behavior is executed by ``TestTheGenerationFunctionExecutes`` below —
    the Garage block's job is to call it with the right file names and byte
    counts, which is what these assertions pin.
    """

    def test_the_garage_block_calls_the_generation_function(self):
        section = _garage_section()
        assert f'{GENERATION_FUNCTION_NAME} "$RUN/garage.rpc_secret" 32' in section, (
            "rpc_secret is not generated through the shared write-once function "
            "(32 random bytes -> 64 hex)"
        )
        assert f'{GENERATION_FUNCTION_NAME} "$RUN/garage.admin_token" 24' in section, (
            "admin_token is not generated through the shared write-once function "
            "(24 random bytes -> 48 hex)"
        )

    def test_the_generation_function_uses_openssl_with_an_urandom_fallback(self):
        function_text = _generation_function_text()
        assert 'openssl rand -hex "$nbytes"' in function_text, (
            "secret generation (openssl rand -hex) missing from "
            "generate_garage_secret"
        )
        assert "/dev/urandom" in function_text, (
            "the documented /dev/urandom fallback for hosts without openssl "
            "is missing"
        )

    def test_the_write_once_guard_lives_in_the_shared_function(self):
        # `-s` (exists and non-empty): the file is written once; a second
        # `up` — including the restart-after-`down` case that must match
        # the persisted meta dir — never regenerates it. One function owns
        # the guard, so both secret files inherit it and neither call site
        # can grow a private, drifting copy.
        assert '[ ! -s "$file" ]' in _generation_function_text(), (
            "generate_garage_secret lost its write-once guard; per-up rotation "
            "against persisted garage-meta is the break this design exists "
            "to prevent"
        )

    def test_generated_files_get_restrictive_mode(self):
        # The chmod belongs to the function (the moment the secret exists on
        # disk); the executed tests below stat the result, which is the real
        # lock — this text assert only pins that the step did not vanish.
        assert 'chmod 600 "$file"' in _generation_function_text(), (
            "generate_garage_secret no longer lands its file mode 0600"
        )

    def test_the_assembled_secret_bearing_files_get_restrictive_mode(self):
        # R-W1-001: after the sed fills the placeholders, garage.toml carries
        # both secrets and garage-key.txt carries the S3 secret key — both
        # were created under the operator's umask (typically 0644), so each
        # needs its own explicit 0600 after its last write. (A script-wide
        # umask 077 was rejected on purpose: it would also tighten unrelated
        # files like redis.pid and the logs.)
        section = _garage_section()
        toml_chmod = section.index('chmod 600 "$RUN/garage.toml"')
        key_chmod = section.index('chmod 600 "$RUN/garage-key.txt"')
        # Placement, not just presence: the mode must be set AFTER the last
        # write that puts the secret into the file.
        assert toml_chmod > section.index("s|RPC_SECRET_PLACEHOLDER|$PAA_RPC_SECRET|g"), (
            "garage.toml is chmod'ed before the sed fills it with the secrets"
        )
        assert key_chmod > section.index("key create paa-test"), (
            "garage-key.txt is chmod'ed before the key create writes it"
        )

    def test_secret_files_live_in_the_run_dir(self):
        # The run dir is the script's own state home (where garage-creds and
        # redis.pid already live) — never the repo tree.
        section = _garage_section()
        assert "$RUN/garage.rpc_secret" in section
        assert "$RUN/garage.admin_token" in section


class TestTheGenerationFunctionExecutes:
    """R-W1-101 / TREV P1-1: the generation logic is EXECUTED, not just read.

    TREV-01's mutations S7/S8 sailed through every text lock: a fallback
    emitting 32 hex instead of 64 (``head -c 16``) and a fallback corrupting
    its own output (dropped ``tr -d ' \n'``) both shipped green while every
    assertion only read the script's text. These tests run the real function
    — sliced verbatim from the script — and pin the contract both generation
    paths must satisfy: valid lowercase hex at the right width, mode 0600,
    and the write-once semantics (empty regenerated, non-empty kept).
    """

    RPC_CALLS: ClassVar[tuple[tuple[str, int], ...]] = (
        ("garage.rpc_secret", 32),
        ("garage.admin_token", 24),
    )

    def test_the_openssl_path_yields_valid_hex_secrets_with_mode_0600(
        self, tmp_path: Path
    ) -> None:
        if shutil.which("openssl") is None:
            pytest.skip(
                "openssl absent on this host; the fallback test covers this machine"
            )
        run = _run_generation(
            tmp_path, self.RPC_CALLS, _isolated_bin(tmp_path, ("openssl", "chmod"))
        )
        rpc = (run / "garage.rpc_secret").read_text().strip()
        token = (run / "garage.admin_token").read_text().strip()
        assert re.fullmatch(r"[0-9a-f]{64}", rpc), (
            f"openssl-path rpc_secret is not 64 lowercase hex: {rpc!r} "
            "(32 random bytes must render as 64 hex — mutation S7's 32-hex "
            "shape breaks Garage)"
        )
        assert re.fullmatch(r"[0-9a-f]{48}", token), (
            f"openssl-path admin_token is not 48 lowercase hex: {token!r}"
        )
        for name in ("garage.rpc_secret", "garage.admin_token"):
            mode = os.stat(run / name).st_mode & 0o777
            assert oct(mode) == "0o600", f"{name} landed mode {oct(mode)}, not 0600"

    def test_the_urandom_fallback_yields_valid_hex_secrets_with_mode_0600(
        self, tmp_path: Path
    ) -> None:
        # openssl is deliberately NOT linked into the private bin dir: the
        # fallback pipeline (head/od/tr) is all the subshell gets. These are
        # exactly the mutations TREV-01 proved ship green today (S7: wrong
        # byte count; S8: mangled hex).
        run = _run_generation(
            tmp_path, self.RPC_CALLS, _isolated_bin(tmp_path, ("head", "od", "tr", "chmod"))
        )
        rpc = (run / "garage.rpc_secret").read_text().strip()
        token = (run / "garage.admin_token").read_text().strip()
        assert re.fullmatch(r"[0-9a-f]{64}", rpc), (
            f"urandom-fallback rpc_secret is not 64 lowercase hex: {rpc!r} — "
            "the fallback pipeline is mangled (TREV mutation S7/S8 class)"
        )
        assert re.fullmatch(r"[0-9a-f]{48}", token), (
            f"urandom-fallback admin_token is not 48 lowercase hex: {token!r}"
        )
        for name in ("garage.rpc_secret", "garage.admin_token"):
            mode = os.stat(run / name).st_mode & 0o777
            assert oct(mode) == "0o600", f"{name} landed mode {oct(mode)}, not 0600"

    def test_a_second_run_does_not_regenerate_the_secrets(
        self, tmp_path: Path
    ) -> None:
        """Write-once across a simulated re-``up`` (the restart-with-data case)."""
        bin_dir = _isolated_bin(tmp_path, ("openssl", "chmod"))
        if shutil.which("openssl") is None:
            pytest.skip(
                "openssl absent on this host; the fallback test covers this machine"
            )
        first = _run_generation(tmp_path, self.RPC_CALLS, bin_dir)
        rpc_before = (first / "garage.rpc_secret").read_bytes()
        token_before = (first / "garage.admin_token").read_bytes()
        # A second invocation against the same $RUN — same files, new subshell.
        second = _run_generation(tmp_path, self.RPC_CALLS, bin_dir)
        assert (second / "garage.rpc_secret").read_bytes() == rpc_before, (
            "the second run regenerated garage.rpc_secret; per-up rotation "
            "against persisted garage-meta is the break this design exists "
            "to prevent"
        )
        assert (second / "garage.admin_token").read_bytes() == token_before, (
            "the second run regenerated garage.admin_token"
        )

    def test_an_empty_secret_file_is_regenerated(self, tmp_path: Path) -> None:
        """The `-s` contract's honest half: empty/missing means (re)generate."""
        bin_dir = _isolated_bin(tmp_path, ("openssl", "chmod"))
        if shutil.which("openssl") is None:
            pytest.skip(
                "openssl absent on this host; the fallback test covers this machine"
            )
        run = tmp_path / "run"
        run.mkdir()
        (run / "garage.rpc_secret").touch()  # exists, zero bytes — the -s gap
        generated = _run_generation(
            tmp_path, [("garage.rpc_secret", 32)], bin_dir
        )
        rpc = (generated / "garage.rpc_secret").read_text().strip()
        assert re.fullmatch(r"[0-9a-f]{64}", rpc), (
            f"an empty secret file was not regenerated (got {rpc!r}); a `-e` "
            "regression would feed an empty rpc_secret to the toml"
        )

    def test_a_non_empty_secret_file_is_never_touched_even_if_corrupt(
        self, tmp_path: Path
    ) -> None:
        """The write-once contract covers generation, not corruption repair.

        A non-empty corrupt file (interrupted write, ENOSPC) is kept as-is —
        regenerating against the persisted meta dir is the worse failure, so
        the operator diagnoses corruption; the script never auto-rotates.
        """
        bin_dir = _isolated_bin(tmp_path, ("openssl", "chmod"))
        if shutil.which("openssl") is None:
            pytest.skip(
                "openssl absent on this host; the fallback test covers this machine"
            )
        run = tmp_path / "run"
        run.mkdir()
        corrupt = b"truncated-not-hex-garbage"
        (run / "garage.rpc_secret").write_bytes(corrupt)
        generated = _run_generation(
            tmp_path, [("garage.rpc_secret", 32)], bin_dir
        )
        assert (generated / "garage.rpc_secret").read_bytes() == corrupt, (
            "generate_garage_secret rotated a non-empty file; the write-once "
            "contract must never regenerate against a (possibly persisted) file"
        )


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
