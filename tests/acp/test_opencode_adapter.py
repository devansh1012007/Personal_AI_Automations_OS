"""Offline tests for OpenCode ACP discovery and provider credential forwarding.

The version-gate tests model the CLI door's probe contract exactly: the
`--version` banner ends in a *real* newline (the historical mocks carried a
literal backslash-n, the very slip the resolver itself carried, so the strip
path was never exercised), and the refusals are asserted on the operator's
three questions — which version was seen, which range is required, and what
to install about it. The `--help` tests state the registry's own pin and are
pinned to it, so the day a re-verification re-pins the row, the help has to
follow or this suite fails.
"""

from __future__ import annotations

import subprocess

import pytest

from paa.acp import opencode as opencode_module
from paa.cli.acp import _provider_environment
from paa.core.errors import PaaError
from paa.thread.harness import get_binding

#: The registry row the resolver gates on — imported, not restated, so these
#: tests can never drift from the pin the thread harness actually enforces.
_VERIFIED_RANGE = get_binding("opencode").version_range


def test_resolver_checks_the_pinned_version_and_acp_subcommand(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(opencode_module.shutil, "which", lambda name: "/opt/opencode")
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        calls.append(list(command))
        if command[-1] == "--version":
            return subprocess.CompletedProcess(command, 0, "1.19.6\n", "")
        return subprocess.CompletedProcess(command, 0, "OpenCode ACP server", "")

    monkeypatch.setattr(opencode_module.subprocess, "run", fake_run)

    assert opencode_module.resolve_opencode_acp_command() == ("/opt/opencode", "acp")
    assert calls == [
        ["/opt/opencode", "--version"],
        ["/opt/opencode", "acp", "--help"],
    ]


def test_resolver_refuses_an_unverified_version(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(opencode_module.shutil, "which", lambda name: "/opt/opencode")

    def fake_run(command, **kwargs):
        return subprocess.CompletedProcess(command, 0, "opencode v1.20.0\n", "")

    monkeypatch.setattr(opencode_module.subprocess, "run", fake_run)

    with pytest.raises(PaaError, match="outside the verified ACP adapter range"):
        opencode_module.resolve_opencode_acp_command()


def test_resolver_refuses_when_opencode_is_not_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(opencode_module.shutil, "which", lambda name: None)

    with pytest.raises(PaaError, match="not on PATH"):
        opencode_module.resolve_opencode_acp_command()


def _banner_run(stdout: str, stderr: str = "", returncode: int = 0):
    """A `subprocess.run` stand-in answering one fixed `--version` probe."""

    def fake_run(command, **kwargs):
        return subprocess.CompletedProcess(command, returncode, stdout, stderr)

    return fake_run


def _resolved(monkeypatch: pytest.MonkeyPatch, fake_run) -> PaaError:
    """Resolve with `opencode` on PATH and this probe stand-in, return the refusal."""

    monkeypatch.setattr(opencode_module.shutil, "which", lambda name: "/opt/opencode")
    monkeypatch.setattr(opencode_module.subprocess, "run", fake_run)
    with pytest.raises(PaaError) as raised:
        opencode_module.resolve_opencode_acp_command()
    return raised.value


def test_mismatch_refusal_quotes_the_observed_version_and_the_verified_range(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The refusal's message names both versions, not only the details' key=value."""

    exc = _resolved(monkeypatch, _banner_run("opencode v2.4.4\n"))
    assert "2.4.4" in exc.message
    assert _VERIFIED_RANGE in exc.message


def test_mismatch_refusal_carries_the_install_the_verified_build_remedy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The refusal says what to do about it, not only that it failed."""

    exc = _resolved(monkeypatch, _banner_run("opencode v2.4.4\n"))
    assert "install the verified OpenCode build and retry" in exc.message
    assert exc.details["hint"] == f"required version range: {_VERIFIED_RANGE}"


def test_mismatch_refusal_strips_the_probe_output_in_actual(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The stdout/stderr join is a real newline, so `.strip()` actually strips."""

    for stdout in ("opencode v2.4.4\n", "opencode v2.4.4\n\n"):
        exc = _resolved(monkeypatch, _banner_run(stdout))
        assert exc.details["actual"] == "opencode v2.4.4", stdout


def test_unparseable_version_banner_gets_its_own_named_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A banner with no X.Y.Z is a parse failure, not a capability failure."""

    exc = _resolved(monkeypatch, _banner_run("unknown flag: --version\n"))
    assert "no parseable version" in exc.message
    assert exc.details["version_range"] == _VERIFIED_RANGE


def test_empty_version_output_is_the_unparseable_named_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A silent, successful probe is still a parse failure, never a crash."""

    exc = _resolved(monkeypatch, _banner_run(""))
    assert "no parseable version" in exc.message


def test_nonzero_version_probe_exit_gets_its_own_named_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed probe is not folded into the version-mismatch refusal."""

    exc = _resolved(monkeypatch, _banner_run("", returncode=2))
    assert "exited unsuccessfully" in exc.message
    assert exc.details["exit_code"] == 2


def test_version_reported_only_on_stderr_is_still_parsed_and_quoted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The stdout/stderr join exists precisely for this case: the banner on stderr."""

    exc = _resolved(monkeypatch, _banner_run("", "opencode v2.4.4\n"))
    assert "2.4.4" in exc.message
    assert exc.details["actual"] == "opencode v2.4.4"


def test_markup_banner_cannot_ride_into_the_refusal_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The quoted token is the parser's digits-and-dots match, never the raw line."""

    exc = _resolved(monkeypatch, _banner_run("[bold]2.4.4[/bold]\n"))
    assert "2.4.4" in exc.message
    assert "[" not in exc.message
    assert "]" not in exc.message


def test_version_probe_spawn_failure_is_the_capability_failed_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_run(command, **kwargs):
        raise OSError("no such executable")

    exc = _resolved(monkeypatch, fake_run)
    assert "capability probe failed" in exc.message
    assert exc.details["error_type"] == "OSError"


def test_version_probe_timeout_is_the_capability_failed_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_run(command, **kwargs):
        raise subprocess.TimeoutExpired(["opencode", "--version"], 5)

    exc = _resolved(monkeypatch, fake_run)
    assert "capability probe failed" in exc.message
    assert exc.details["error_type"] == "TimeoutExpired"


def test_only_explicitly_allowlisted_provider_credentials_are_forwarded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key-value")
    assert _provider_environment(["OPENROUTER_API_KEY"]) == {
        "OPENROUTER_API_KEY": "test-key-value"
    }

    with pytest.raises(ValueError, match="allowlisted"):
        _provider_environment(["AWS_SECRET_ACCESS_KEY"])


def test_missing_explicit_provider_credential_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    with pytest.raises(ValueError, match="not set"):
        _provider_environment(["ANTHROPIC_API_KEY"])
