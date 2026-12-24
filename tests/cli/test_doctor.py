"""The ``paa doctor`` chat/MCP rows (SPEC 2 §3.1 C4.6).

The doctor's charter is "never overstates": every row reports what is live,
not what configuration wishes were live. These tests pin the three product
surface rows to that charter:

* **chat model** — ``echo`` is the declared offline fallback and always
  passes; any other registry row is resolved through
  :func:`paa.models.registry.resolve_spec` (a dict lookup, deliberately not a
  network call) and its API key is reported by env-var *name* only — a test
  asserts the value never reaches the output.
* **mcp token env** — the configured ``PAA_MCP__TOKEN_ENV`` variable is
  reported set/unset without its value, with the unset case naming the
  spawn-pipe trust boundary.
* **chat tui** — a ``find_spec`` presence probe for Textual. The probe is
  monkeypatched both ways: the row must render the install hint when the
  extra is absent and must never fail the doctor in either state.

Each invocation drives the real command, which builds a real Runtime against
an isolated ``PAA_HOME`` — the same wiring the rest of the CLI suite exercises.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from typer.testing import CliRunner

from paa.cli.main import app
from paa.storage.coldlake.errors import AccessDenied

runner = CliRunner()


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test gets a throwaway home, the echo provider, and clean chat/MCP env."""
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "echo")
    monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
    monkeypatch.setenv("PAA_POLICY__MODE", "AUTO")
    monkeypatch.setenv("PAA_SANDBOX__BACKEND", "subprocess")
    # A wide console so the table renders each cell on one line: assertions
    # pin row *content*, and a wrapped cell would split a phrase across the
    # box-drawing borders (the same trick the escalation-rendering tests use).
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.delenv("PAA_CHAT__MODEL", raising=False)
    monkeypatch.delenv("PAA_MCP__TOKEN_ENV", raising=False)
    monkeypatch.delenv("PAA_MCP_TOKEN", raising=False)
    from paa.config import reset_settings_cache

    reset_settings_cache()


def _invoke(monkeypatch: pytest.MonkeyPatch, *, textual: bool) -> str:
    """Run ``paa doctor`` with the Textual presence probe forced to ``textual``.

    The probe is patched on :mod:`importlib.util` — the exact seam the doctor
    uses — so the row is deterministic regardless of how this environment is
    installed. The real :func:`importlib.util.find_spec` is kept for every
    other name, because the runtime build itself probes optional packages.
    """
    real_find_spec = importlib.util.find_spec

    def fake_find_spec(name: str, *args: object, **kwargs: object) -> object:
        if name == "textual":
            # The doctor only asks "is it there?", so a truthy sentinel is
            # enough — the spec object itself is never touched.
            return object() if textual else None
        return real_find_spec(name, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(importlib.util, "find_spec", fake_find_spec)
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0, result.output
    return result.stdout


def _row_line(out: str, name: str) -> str:
    """The named row's line, from the table the doctor rendered.

    The autouse fixture pins ``COLUMNS`` wide enough that each cell renders
    on one line, so a row IS one line — and an assertion about one row
    reads that row's own line, never the whole table: other rows'
    statuses legitimately carry the same words (the gate's "mandate
    refused" has nothing to do with the cold lake).
    """
    for line in out.splitlines():
        cells = line.split("│")
        if len(cells) >= 3 and cells[1].strip() == name:
            return line
    raise AssertionError(f"no {name!r} row in the doctor's table:\n{out}")


@pytest.mark.slow
class TestChatModelRow:
    """The chat model row: echo declared, registry resolution, key by name."""

    def test_the_echo_default_is_the_declared_offline_fallback(self) -> None:
        # Issue #56: the row now names the *source* of the choice. The
        # fixture's PAA_MODELS__LOCAL_PROVIDER=echo leaves chat at its
        # default, so the row points at the doors that configure a model.
        result = runner.invoke(app, ["doctor"])
        assert result.exit_code == 0
        assert "echo (default; configure with paa init or --model)" in result.stdout

    def test_an_adopted_local_provider_is_attributed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """PAA_MODELS__LOCAL_PROVIDER reaches chat when chat is unset (#56)."""
        monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "ollama")
        from paa.config import reset_settings_cache

        reset_settings_cache()

        out = _invoke(monkeypatch, textual=True)

        assert (
            "ollama ok (local row; no key env; from PAA_MODELS__LOCAL_PROVIDER)"
            in out
        )

    def test_a_known_hosted_model_reports_a_set_key_by_name_only(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PAA_CHAT__MODEL", "anthropic")
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-a-real-key")
        from paa.config import reset_settings_cache

        reset_settings_cache()

        out = _invoke(monkeypatch, textual=True)

        assert "anthropic ok" in out
        assert "ANTHROPIC_API_KEY set" in out
        # The charter: the name is reportable, the value never is.
        assert "sk-ant-not-a-real-key" not in out

    def test_a_known_hosted_model_with_the_key_unset_says_so(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PAA_CHAT__MODEL", "anthropic")
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        from paa.config import reset_settings_cache

        reset_settings_cache()

        out = _invoke(monkeypatch, textual=True)

        assert "anthropic ok" in out
        assert "ANTHROPIC_API_KEY unset" in out

    def test_a_key_present_only_in_the_cwd_dotenv_reports_set(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The doctor's key probe takes the second hop: ``./.env`` (issue #144).

        The row resolves the key through the shared
        :func:`paa.config.resolved_env_or_dotenv` — environment first, then the
        ``.env`` of the current working directory — so the exact deployment
        issue #144 described (``paa`` run from a foreign CWD, the key living
        in the repository's ``.env``) must report ``set``, not ``unset``: a
        doctor that understates a working key sends the operator hunting a
        credential that exists. The value itself still never renders.
        """
        (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=sk-ant-from-dotenv\n")
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("PAA_CHAT__MODEL", "anthropic")
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        from paa.config import reset_dotenv_cache, reset_settings_cache

        reset_dotenv_cache()
        reset_settings_cache()
        try:
            out = _invoke(monkeypatch, textual=True)
        finally:
            reset_dotenv_cache()

        assert "anthropic ok" in out
        assert "ANTHROPIC_API_KEY set" in out
        # The charter: the name is reportable, the value never is.
        assert "sk-ant-from-dotenv" not in out

    def test_an_unknown_model_is_reported_not_crashed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A typo in ``PAA_CHAT__MODEL`` is a doctor row, not a traceback.

        The doctor's whole point is to survive a misconfigured deployment and
        describe it; the unresolved row names the error, which carries the
        list of known providers.
        """
        monkeypatch.setenv("PAA_CHAT__MODEL", "not-a-provider")
        from paa.config import reset_settings_cache

        reset_settings_cache()

        out = _invoke(monkeypatch, textual=True)

        assert "unresolved" in out
        assert "not-a-provider" in out

    def test_a_local_row_reports_that_no_key_is_needed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PAA_CHAT__MODEL", "ollama")
        from paa.config import reset_settings_cache

        reset_settings_cache()

        out = _invoke(monkeypatch, textual=True)

        assert "ollama ok" in out
        assert "no key env" in out


@pytest.mark.slow
class TestMCPTokenRow:
    """The MCP token row: set/unset by name, with the unset reminder."""

    def test_the_default_token_env_unset_names_the_spawn_pipe_boundary(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        out = _invoke(monkeypatch, textual=True)

        assert "PAA_MCP_TOKEN unset" in out
        assert "spawn pipe is the trust boundary" in out

    def test_a_configured_token_env_that_is_set_is_reported_by_name(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PAA_MCP__TOKEN_ENV", "MY_HARNESS_TOKEN")
        monkeypatch.setenv("MY_HARNESS_TOKEN", "super-secret-token-value")
        from paa.config import reset_settings_cache

        reset_settings_cache()

        out = _invoke(monkeypatch, textual=True)

        assert "MY_HARNESS_TOKEN set" in out
        assert "super-secret-token-value" not in out


@pytest.mark.slow
class TestChatTuiRow:
    """The Textual row: a presence probe that can never fail the doctor."""

    def test_installed_reports_installed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        out = _invoke(monkeypatch, textual=True)

        assert "textual installed" in out

    def test_missing_is_a_pass_with_the_plain_fallback_note(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The row renders the escape hatch, and the doctor still exits 0.

        ``paa[tui]`` is escaped before it reaches the table — rich would
        otherwise eat the bracketed extra name as a markup tag and the note
        would recommend installing a package that does not exist.
        """
        out = _invoke(monkeypatch, textual=False)

        assert "not installed" in out
        assert "`paa chat --plain` works" in out
        assert 'uv tool install "paa[tui]"' in out


@pytest.mark.slow
class TestCaptureCapRow:
    """The effects capture-cap row (T-R-W2-002, P-106): a configured
    field is a visible field.

    ``EffectsSettings.max_capture_bytes`` is a settings *field*, not a
    bare env read, so it renders on this table beside the substrates it
    bounds — the same row discipline every knob here follows (visible,
    or it does not count as configured). The default is the 1 MiB the
    field pins; an env override moves the row, proving the table reads
    the live settings, not a constant.
    """

    def test_the_default_cap_row_reports_one_mebibyte(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        out = _invoke(monkeypatch, textual=True)

        assert "capture cap" in out
        assert "1048576 bytes per prior state" in out

    def test_an_env_override_moves_the_row(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PAA_EFFECTS__MAX_CAPTURE_BYTES", "2097152")
        from paa.config import reset_settings_cache

        reset_settings_cache()

        out = _invoke(monkeypatch, textual=True)

        assert "capture cap" in out
        assert "2097152 bytes per prior state" in out
        assert "1048576 bytes per prior state" not in out


@pytest.mark.slow
class TestCaptureTierRow:
    """The capture-tier row (§6.2 item 6, host half): derived only from the
    probes the doctor already ran, never a green badge.

    The probe is monkeypatched both ways on the exact seam the doctor uses
    (``importlib.util.find_spec``), so the row is deterministic regardless of
    how this environment is installed — the ``_invoke`` pattern above.
    """

    def _invoke_with_proxy(
        self, monkeypatch: pytest.MonkeyPatch, *, proxy: bool
    ) -> str:
        real_find_spec = importlib.util.find_spec

        def fake_find_spec(name: str, *args: object, **kwargs: object) -> object:
            if name == "paa.recorder.proxy":
                return object() if proxy else None
            return real_find_spec(name, *args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(importlib.util, "find_spec", fake_find_spec)
        result = runner.invoke(app, ["doctor"])
        assert result.exit_code == 0, result.output
        return result.stdout

    def test_the_doctor_reports_the_capture_tier_capability_proxy_present(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        out = self._invoke_with_proxy(monkeypatch, proxy=True)
        assert "capture tier" in out
        assert "T2 mediation available (mcp proxy present)" in out

    def test_the_doctor_reports_the_capture_tier_capability_proxy_absent(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No proxy on the host: T1 observed only — the row never upgrades
        a T1-only host to T2 (the glossary's own rule)."""
        out = self._invoke_with_proxy(monkeypatch, proxy=False)
        assert "T1 observed only (no proxy on this host)" in out
        assert "T2 mediation available" not in out

    def test_a_dry_run_host_appends_the_honest_suffix(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A host that executes nothing does not advertise a tier without
        the suffix — the same honesty the adapter row already teaches."""
        monkeypatch.setenv("PAA_SANDBOX__BACKEND", "dryrun")
        from paa.config import reset_settings_cache

        reset_settings_cache()
        out = self._invoke_with_proxy(monkeypatch, proxy=True)
        assert (
            "T2 mediation available (mcp proxy present); dry-run — nothing executes"
            in out
        )


@pytest.mark.slow
class TestInvalidConfigurationRefusal:
    """A configuration error is a named refusal, on every one-shot door.

    The validator's own message is the thing the operator can act on; a raw
    ``ValidationError`` traceback tells them less than the message it wrote.
    ``serve`` already refused this way — the doctor (and every command that
    builds a runtime) must hold the same line, precisely because the doctor
    is the one run designed to meet a misconfigured host.
    """

    def test_doctor_refuses_non_loopback_settings_cleanly(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PAA_API_HOST", "0.0.0.0")
        monkeypatch.delenv("PAA_ALLOW_NON_LOOPBACK", raising=False)
        from paa.config import reset_settings_cache

        reset_settings_cache()

        result = runner.invoke(app, ["doctor"])

        assert result.exit_code == 1
        assert "invalid configuration" in result.stdout
        assert "not loopback" in result.stdout

    def test_a_runtime_building_command_refuses_the_same_way(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Every door that builds a runtime shares the refusal boundary."""
        import uuid as _uuid

        monkeypatch.setenv("PAA_API_HOST", "0.0.0.0")
        monkeypatch.delenv("PAA_ALLOW_NON_LOOPBACK", raising=False)
        from paa.config import reset_settings_cache

        reset_settings_cache()

        result = runner.invoke(app, ["status", str(_uuid.uuid4())])

        assert result.exit_code == 1
        assert "invalid configuration" in result.stdout


@pytest.mark.slow
class TestColdLakeRow:
    """The cold-lake row (issue #54): the substrate the boot degraded silently.

    ``Runtime._try_blob_store`` degrades a broken blob store to ``None`` at
    boot, so a SeaweedFS deployment whose credentials drifted used to answer
    "healthy" on every row of this table while the lake was simply gone. The
    row builds through the same factory (``paa.storage.coldlake.get_blob_store``,
    monkeypatched here on the exact seam the doctor imports it through), so it
    reports what a write would actually meet: the store type on success, the
    refusal's details plus the credential env-var NAMES and the remediation on
    a 403 — and never a secret value.
    """

    def _set_s3_storage(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Point the cold lake at S3, with fake secret values in the env.

        The values are set on purpose: the row must name the env-var NAMES and
        must never render the values, and a test that never set them would
        prove nothing.
        """
        monkeypatch.setenv("PAA_STORAGE__BACKEND_COLDLAKE", "s3")
        monkeypatch.setenv("PAA_STORAGE__S3_ENDPOINT", "http://seaweedfs:8333")
        monkeypatch.setenv("PAA_S3_ACCESS_KEY", "fake-access-value")
        monkeypatch.setenv("PAA_S3_SECRET_KEY", "fake-secret-value")
        from paa.config import reset_settings_cache

        reset_settings_cache()

    def test_a_refused_head_bucket_prints_the_details_and_the_fix(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._set_s3_storage(monkeypatch)

        def fake_get_blob_store(_settings: object) -> object:
            raise AccessDenied(
                "the substrate refused the request",
                substrate="s3",
                bucket="paa-cold-lake",
                op="head_bucket",
                s3_code="403",
                http_status=403,
                driver_error="ClientError",
            )

        monkeypatch.setattr(
            "paa.storage.coldlake.get_blob_store", fake_get_blob_store
        )

        out = _invoke(monkeypatch, textual=True)

        assert "cold lake" in out
        assert "refused" in out
        assert "head_bucket" in out
        assert "paa-cold-lake" in out
        assert "403" in out
        assert "PAA_S3_ACCESS_KEY" in out
        assert "PAA_S3_SECRET_KEY" in out
        assert "compare" in out
        assert "recreate" in out
        # The charter: the names are reportable, the values never are.
        assert "fake-access-value" not in out
        assert "fake-secret-value" not in out

    def test_a_working_s3_store_reports_the_type_and_the_endpoint(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._set_s3_storage(monkeypatch)

        class _FakeS3Store:
            def close(self) -> None:
                return None

        monkeypatch.setattr(
            "paa.storage.coldlake.get_blob_store", lambda _settings: _FakeS3Store()
        )

        out = _invoke(monkeypatch, textual=True)

        # The row, not the whole table: the doctor's row reads
        # "ok — <type> (bucket=…, endpoint=…)", and other rows' wording is
        # none of this test's business.
        row = _row_line(out, "cold lake")
        assert "ok — _FakeS3Store" in row
        assert "bucket=paa-cold-lake" in row
        assert "endpoint=http://seaweedfs:8333" in row

    def test_the_filesystem_default_reports_the_store_and_the_path(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        out = _invoke(monkeypatch, textual=True)

        row = _row_line(out, "cold lake")
        assert "ContentAddressedStore" in row
        assert "ok" in row
        # The absence is the row's own: other rows say "refused" about
        # themselves (the gate's "mandate refused"), and a whole-table
        # search would fail on words this row never said.
        assert "refused" not in row

    def test_an_s3_backend_without_an_endpoint_is_reported_not_crashed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``s3`` selected with no endpoint is the factory's own refusal.

        ``NotSupported`` is raised before any network call, so the row renders
        the refusal the boot degraded away — the doctor still exits 0.
        """
        monkeypatch.setenv("PAA_STORAGE__BACKEND_COLDLAKE", "s3")
        monkeypatch.delenv("PAA_STORAGE__S3_ENDPOINT", raising=False)
        from paa.config import reset_settings_cache

        reset_settings_cache()

        out = _invoke(monkeypatch, textual=True)

        assert "cold lake" in out
        assert "unavailable" in out
        assert "s3_endpoint" in out
