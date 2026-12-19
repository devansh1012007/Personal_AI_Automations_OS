"""Offline tests for OpenCode ACP discovery and provider credential forwarding."""

from __future__ import annotations

import subprocess

import pytest

from paa.acp import opencode as opencode_module
from paa.cli.acp import _provider_environment
from paa.core.errors import PaaError


def test_resolver_checks_the_pinned_version_and_acp_subcommand(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(opencode_module.shutil, "which", lambda name: "/opt/opencode")
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        calls.append(list(command))
        if command[-1] == "--version":
            return subprocess.CompletedProcess(command, 0, "1.19.6\\n", "")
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
        return subprocess.CompletedProcess(command, 0, "1.20.0\\n", "")

    monkeypatch.setattr(opencode_module.subprocess, "run", fake_run)

    with pytest.raises(PaaError, match="does not match the verified ACP adapter"):
        opencode_module.resolve_opencode_acp_command()


def test_resolver_refuses_when_opencode_is_not_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(opencode_module.shutil, "which", lambda name: None)

    with pytest.raises(PaaError, match="not on PATH"):
        opencode_module.resolve_opencode_acp_command()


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
