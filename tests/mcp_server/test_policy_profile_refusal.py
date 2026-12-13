"""The MCP surface under a policy profile (T-005, D1.8/D1.9 ii' + emitter 5).

``ci_verify_only``'s ceiling is the empty set, so every tools/call is
refused through the *existing* ceiling-difference branch —
``PermissionDeniedError``, wire -32002, the operator's posture named. The
auth-refusal journal (``_journal_auth_refusal``) gains ``source`` always,
plus the three profile keys when the server was constructed with one —
additive keys, the existing POLICY_BLOCKED query surface unchanged.
"""

from __future__ import annotations

from paa.core.types import EventType, PermissionMode
from paa.ledger.profiles import PROFILE_DIGESTS, PROFILE_VERSION, PolicyProfile
from paa.mcp.protocol import AUTH_REQUIRED, PERMISSION_DENIED
from tests.mcp_server.conftest import error_code

INITIALIZE = {
    "protocolVersion": "2024-11-05",
    "capabilities": {},
    "clientInfo": {},
}


class TestTheCeilingRefusal:
    async def test_mcp_ci_verify_only_refuses_with_32002(self, mcp) -> None:
        """Empty ceiling -> -32002, with the posture named (D1.9 ii')."""
        h = mcp(
            permission_mode=PermissionMode.LOCKDOWN,
            policy_profile=PolicyProfile.CI_VERIFY_ONLY,
        )
        await h.initialize()
        sid = await h.service.create_session(scope="mcp")
        response = await h.call(
            "tools/call",
            {
                "name": "memory_remember",
                "arguments": {"statement": "x", "session_id": str(sid)},
            },
        )
        assert error_code(response) == PERMISSION_DENIED

        # The refusal is journalled (TOOL_CALL_DENIED) on its own lineage,
        # exactly as every other policy-caused miss is.
        lineage = await h.tool_call_lineage()
        denied = [
            e for e in await h.events(lineage) if e.event_type is EventType.TOOL_CALL_DENIED
        ]
        assert len(denied) == 1


class TestTheModeProfileDisambiguation:
    """The ceiling is keyed on the *profile*, never on the mode it implies.

    W2-TREV-01 §3 M3: ``ci_verify_only`` implies LOCKDOWN, so a test that
    sets both (as ``TestTheCeilingRefusal`` above does) survives a mutation
    that keys the ceiling on the *mode* — the conflation the sketch calls a
    mode-keyed mutation. This row discriminates: ASK mode with a
    ``ci_verify_only`` profile must still refuse every call (the profile arm
    of ``_policy_ceiling`` fires; its mode is not LOCKDOWN), and — the other
    half of the same discrimination — a LOCKDOWN mode with *no* profile
    keeps its read ceiling (the air-gap row, already pinned by
    ``test_tools.py::test_lockdown_refuses_writes_and_model_calls`` and
    ``test_protocol.py::test_denial_never_executes_the_tool``). Two keys,
    two refusal rows, neither implies the other.
    """

    async def test_ask_mode_with_ci_verify_only_profile_still_refuses(self, mcp) -> None:
        """Profile-keyed: ci_verify_only refuses under a non-LOCKDOWN mode."""
        h = mcp(
            permission_mode=PermissionMode.ASK,
            policy_profile=PolicyProfile.CI_VERIFY_ONLY,
        )
        await h.initialize()
        sid = await h.service.create_session(scope="mcp")
        response = await h.call(
            "tools/call",
            {
                "name": "memory_remember",
                "arguments": {"statement": "x", "session_id": str(sid)},
            },
        )
        assert error_code(response) == PERMISSION_DENIED


class TestTheAuthRefusalStamp:
    async def test_auth_refusal_gains_source_and_profile_keys(self, mcp) -> None:
        """Emitter 5: source always; the profile keys iff configured."""
        h = mcp(expected_token="secret-token", policy_profile=PolicyProfile.CI_VERIFY_ONLY)
        response = await h.call("initialize", {**INITIALIZE, "token": "wrong-token"})
        assert error_code(response) == AUTH_REQUIRED

        refusals = await h.refusal_lineages()
        assert refusals, "the auth refusal was not journaled"
        payload = refusals[0].payload
        assert payload["v"] == 1
        assert payload["source"] == "deterministic_rule"
        assert payload["profile"] == "ci_verify_only"
        assert payload["profile_digest"] == PROFILE_DIGESTS[PolicyProfile.CI_VERIFY_ONLY]
        assert payload["profile_version"] == PROFILE_VERSION

    async def test_auth_refusal_without_profile_stays_v1_shape(self, mcp) -> None:
        """No profile -> the three keys are absent; ``source`` still lands."""
        h = mcp(expected_token="secret-token")
        response = await h.call("initialize", {**INITIALIZE, "token": "wrong-token"})
        assert error_code(response) == AUTH_REQUIRED

        refusals = await h.refusal_lineages()
        assert refusals
        payload = refusals[0].payload
        assert payload["v"] == 1
        assert payload["source"] == "deterministic_rule"
        for key in ("profile", "profile_digest", "profile_version"):
            assert key not in payload, key
