"""Contract-level tests for ``SkillInvocation.server_url`` (ADR-0063).

The URL rides a persisted registry row that is writable through the chat
surface, so the *validator* is the security boundary. These tests pin every
branch of it: https accepted, loopback-only http, refusal of cleartext
non-loopback endpoints, fragments and userinfo, and the round-trip through
``SkillContract.model_validate`` so old rows (``server_url`` absent → ``None``
→ stdio transport) keep parsing unchanged.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from paa.skills.contracts import SkillContract, SkillInvocation


def _payload(**overrides: Any) -> dict[str, Any]:
    base = {
        "skill_name": "remote-echo",
        "provider": "mcp_server",
        "version": "1.0.0",
        "description": "A remote MCP tool used to pin the server_url contract.",
        "input_schema": {"type": "object"},
        "output_schema": {"type": "object"},
        "risk_profile": 0.2,
        "invocation": {
            "kind": "mcp_tool",
            "target": "echo",
            "server_command": ("uvx", "mcp-server-fetch"),
        },
    }
    base.update(overrides)
    return base


def _invocation(**overrides: Any) -> dict[str, Any]:
    base = {
        "kind": "mcp_tool",
        "target": "echo",
        "server_command": ("uvx", "mcp-server-fetch"),
    }
    base.update(overrides)
    return base


class TestServerUrlValidator:
    """Every branch of ``SkillInvocation._validated_server_url``."""

    def test_https_is_accepted(self) -> None:
        inv = SkillInvocation.model_validate(_invocation(server_url="https://mcp.example.com/mcp"))
        assert inv.server_url == "https://mcp.example.com/mcp"

    def test_http_loopback_is_accepted_for_dev_and_tests(self) -> None:
        for host in ("127.0.0.1", "localhost", "[::1]"):
            inv = SkillInvocation.model_validate(
                _invocation(server_url=f"http://{host}:8080/mcp")
            )
            assert inv.server_url is not None and host.strip("[]") in inv.server_url

    def test_cleartext_non_loopback_http_is_refused(self) -> None:
        with pytest.raises(ValidationError, match="loopback"):
            SkillInvocation.model_validate(_invocation(server_url="http://mcp.example.com/mcp"))

    def test_non_http_scheme_is_refused(self) -> None:
        with pytest.raises(ValidationError, match="http"):
            SkillInvocation.model_validate(_invocation(server_url="ftp://example.com"))

    def test_fragment_and_userinfo_are_refused(self) -> None:
        with pytest.raises(ValidationError, match="fragment"):
            SkillInvocation.model_validate(_invocation(server_url="https://e.com/mcp#top"))
        with pytest.raises(ValidationError, match="userinfo"):
            SkillInvocation.model_validate(_invocation(server_url="https://u:p@e.com/mcp"))

    def test_none_is_the_stdio_default(self) -> None:
        inv = SkillInvocation.model_validate(_invocation())
        assert inv.server_url is None


class TestContractRoundTrip:
    """``server_url`` survives persistence; old rows parse unchanged."""

    def test_parse_round_trip_with_server_url(self) -> None:
        contract = SkillContract.model_validate(
            _payload(invocation=_invocation(server_url="https://mcp.example.com/mcp"))
        )
        dumped = contract.model_dump()
        reparsed = SkillContract.model_validate(dumped)
        assert reparsed.invocation.server_url == "https://mcp.example.com/mcp"

    def test_old_rows_without_server_url_still_parse(self) -> None:
        contract = SkillContract.model_validate(_payload())
        assert contract.invocation.server_url is None
        assert contract.invocation.server_command == ("uvx", "mcp-server-fetch")
