"""Door-level risk-gate tests: the dispatch_skill journal boundary (issue #104).

Every chat surface funnels into ``ChatExtensionSurface.dispatch_skill``, which
journals ``TOOL_CALL_PROPOSED`` before the gate and ``TOOL_CALL_DENIED`` on any
pre-execution refusal. A risk refusal raised by USA step 3.5 must land exactly
there — keyed by skill identity, version, provider and the derivation that
triggered it — and the refusal must re-raise. Also here: the provider x mode
matrix (native / MCP-server / marketplace), the permission-before-risk
ordering, and the threshold propagation into ``_usa_for``.
"""

from __future__ import annotations

import json
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from paa.chat.extensions import ChatExtensionSurface
from paa.config import PolicySettings
from paa.core.errors import PermissionDeniedError
from paa.core.types import EventType, Permission, PermissionMode
from paa.ledger.mandate import effective_policy_version
from paa.ledger.recovery import find_interrupted_calls
from paa.ledger.store import LedgerStore
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.skills.adapters.base import SkillAdapter
from paa.skills.adapters.base import SkillResult as AdapterResult
from paa.skills.adapters.claw_hub import ClawHubAdapter
from paa.skills.adapters.mcp import McpServerAdapter
from paa.skills.contracts import SkillContract, SkillInvocation
from paa.skills.registry import SkillRegistry
from paa.skills.usa import UnifiedSkillAdapter
from paa.storage.relational.database import Database
from paa.validation.ast_scanner import AstSecurityScanner

# The fixture skill, in the shape tests/chat/test_extensions.py uses: a
# SKILL.md directory whose entrypoint reads --paa-args and answers one JSON
# object on stdout. SANDBOX_RUN (the permission the claw_hub contract builder
# always declares) is granted by every mode, so the *permission* leg passes
# and these tests isolate the risk gate.
_ENTRYPOINT = """\
import json, sys
args_path = sys.argv[sys.argv.index("--paa-args") + 1]
with open(args_path, encoding="utf-8") as fh:
    args = json.load(fh)
print(json.dumps({"greeting": "hello " + args.get("name", "world")}))
"""

_SKILL_MD = """\
---
name: greeter
description: Greets whoever is named in the arguments, in one short line.
version: 1.0.0
permissions: [PERM_SANDBOX_RUN]
risk_profile: {risk}
input_schema: {{"type": "object", "properties": {{"name": {{"type": "string"}}}}}}
output_schema:
  type: object
  properties:
    greeting:
      type: string
  required: [greeting]
---
You are a greeter. Say hello to the named person.
"""


def _stage(root: Path, *, risk: str) -> Path:
    skill_dir = root / "greeter"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(_SKILL_MD.format(risk=risk), encoding="utf-8")
    (skill_dir / "main.py").write_text(_ENTRYPOINT, encoding="utf-8")
    return skill_dir


def _surface(
    ledger: LedgerStore,
    db: Database,
    home: Path,
    *,
    mode: PermissionMode = PermissionMode.ASK,
    threshold: float = 0.90,
    allow_unverified: bool = True,
) -> ChatExtensionSurface:
    return ChatExtensionSurface(
        ledger=ledger,
        db=db,
        home=home,
        sandbox=SubprocessSandbox(),
        scanner=AstSecurityScanner(),
        permission_mode=mode,
        allow_unverified=allow_unverified,
        always_gate_risk_profile=threshold,
    )


def _native_contract(
    name: str,
    *,
    risk: float,
    permissions: tuple[Permission, ...] = (),
) -> SkillContract:
    return SkillContract(
        skill_name=name,
        provider="native",
        version="1.0.0",
        description=f"A native probe skill called {name}, used to exercise the risk gate.",
        input_schema={"type": "object"},
        output_schema={"type": "object"},
        risk_profile=risk,
        required_permissions=permissions,
        invocation=SkillInvocation(kind="native_callable", target=name),
    )


def _marketplace_restamp(claw_contract: SkillContract) -> SkillContract:
    """Re-stamp a claw-built contract as marketplace provenance, like the adapter."""
    return SkillContract.parse(
        {
            **claw_contract.model_dump(),
            "provider": "marketplace",
            "source_uri": Path(
                claw_contract.invocation.working_dir or "."
            ).resolve().as_uri(),
        }
    )


def _mcp_tool_contract() -> SkillContract:
    """The contract McpServerAdapter builds for a plain tool (hardcoded 0.5)."""
    return McpServerAdapter(("unused-server-command",))._tool_to_contract(
        {
            "name": "web.search",
            "description": "Searches the web for fresh pages on a topic.",
            "inputSchema": {"type": "object"},
            "outputSchema": {"type": "object"},
        }
    )


async def _register(db: Database, contract: SkillContract) -> None:
    await SkillRegistry(db).register(contract)


async def _tool_call_rows(db: Database, tool: str) -> list[dict[str, Any]]:
    """The TOOL_CALL_* payloads for one tool, straight from the ledger."""
    rows = await db.fetch_all(
        "SELECT event_type, payload FROM system_state_ledger "
        "WHERE event_type LIKE 'TOOL_CALL%' ORDER BY sequence_id"
    )
    return [
        {**json.loads(row["payload"]), "event_type": row["event_type"]}
        for row in rows
        if json.loads(row["payload"])["tool"] == tool
    ]


async def _tool_call_kinds(db: Database) -> list[str]:
    rows = await db.fetch_all(
        "SELECT event_type FROM system_state_ledger "
        "WHERE event_type LIKE 'TOOL_CALL%' ORDER BY sequence_id"
    )
    return [row["event_type"] for row in rows]


class _RecordingAdapter(SkillAdapter):
    """A SkillAdapter double: records every invoke, answers an empty success.

    The mode matrix drives a bare USA with this adapter so "the adapter was
    never invoked" is an assertion on recorded calls, not an inference from
    an error type.
    """

    def __init__(self) -> None:
        self.calls: list[str] = []

    @property
    def provider(self) -> str:
        return "native"

    async def discover(self) -> list[SkillContract]:
        return []

    async def invoke(
        self,
        contract: SkillContract,
        arguments: dict[str, Any],
        **kwargs: Any,
    ) -> AdapterResult:
        self.calls.append(contract.skill_name)
        return AdapterResult(ok=True, output={}, latency_ms=0.1)


class TestChatDoorRiskRefusal:
    """Case 7: the chat door's TOOL_CALL_DENIED / TOOL_CALL_COMPLETED pairing."""

    async def test_native_risk_refusal_journalled_denied_and_reraised(
        self, tmp_path: Path, db: Database, ledger: LedgerStore
    ) -> None:
        surface = _surface(ledger, db, tmp_path / "home")
        await _register(db, _native_contract("over-gate", risk=1.0))

        session_id = uuid.uuid4()
        with pytest.raises(PermissionDeniedError, match="always-gate") as exc:
            await surface.dispatch_skill("over-gate", {}, session_id=session_id)

        # The refusal itself names the identity and the derivation that
        # triggered it — an auditor can recompute the verdict from the row.
        missing = exc.value.missing[0]
        assert "risk profile 1.00 >= always-gate threshold 0.90" in missing
        assert "skill=over-gate" in missing
        assert "version=1.0.0" in missing
        assert "provider=native" in missing
        assert "declared=1.00" in missing
        assert "source=deterministic_rule" in missing

        # ADR-0046 order on the call lineage: PROPOSED before the gate,
        # DENIED after it — and no COMPLETED, because nothing ran.
        rows = await _tool_call_rows(db, "over-gate")
        assert [row["event_type"] for row in rows] == [
            "TOOL_CALL_PROPOSED",
            "TOOL_CALL_DENIED",
        ]
        assert rows[0]["session_id"] == str(session_id)
        # The ledger reason carries the identity too (the door bounds it —
        # the row must stay readable, so the tail may be truncated).
        reason = rows[1]["reason"]
        assert len(reason) <= 200
        assert "risk profile 1.00 >= always-gate threshold 0.90" in reason
        assert "skill=over-gate" in reason
        assert "version=1.0.0" in reason
        assert "declared=1.00" in reason

    async def test_low_risk_skill_still_completes(
        self, tmp_path: Path, db: Database, ledger: LedgerStore
    ) -> None:
        """A skill beneath the threshold dispatches exactly as before."""
        surface = _surface(ledger, db, tmp_path / "home")
        report = await surface.install((await surface.discover(_stage(tmp_path, risk="0.2")))[0])
        assert report.installed
        contract = await SkillRegistry(db).get("greeter")
        assert contract is not None
        assert contract.provider == "marketplace"
        # The marketplace provider floor raises the 0.2 declaration to 0.60 —
        # still below the 0.90 default, so the dispatch proceeds.
        assert contract.risk_profile == pytest.approx(0.2)

        result = await surface.dispatch_skill(
            "greeter", {"name": "Ada"}, session_id=uuid.uuid4()
        )
        assert result.ok
        assert result.output_valid
        assert result.output == {"greeting": "hello Ada"}

        rows = await _tool_call_rows(db, "greeter")
        assert [row["event_type"] for row in rows] == [
            "TOOL_CALL_PROPOSED",
            "TOOL_CALL_COMPLETED",
        ]


class TestMcpServerRiskGate:
    """Case 8: the MCP 0.5-contract against the NET_EGRESS permission floor.

    ``McpServerAdapter._tool_to_contract`` hardcodes ``risk_profile: 0.5`` and
    declares ``SANDBOX_RUN + NET_EGRESS`` — the floor table raises the
    effective risk to 0.75, so a threshold below 0.75 gates the tool whatever
    its manifest claims, and the default 0.90 still lets it through.
    """

    @pytest.mark.parametrize("threshold", [0.40, 0.60])
    async def test_tool_contract_denied_below_the_egress_floor(
        self, tmp_path: Path, db: Database, ledger: LedgerStore, threshold: float
    ) -> None:
        surface = _surface(ledger, db, tmp_path / "home", threshold=threshold)
        await _register(db, _mcp_tool_contract())

        session_id = uuid.uuid4()
        # The tool name survives normalisation verbatim (dots are legal in
        # SKILL_NAME_PATTERN), so the registry key is "web.search".
        with pytest.raises(PermissionDeniedError, match="always-gate") as exc:
            await surface.dispatch_skill("web.search", {}, session_id=session_id)

        # The gate fired on the floor's 0.75, not the declared 0.50: at
        # threshold 0.60 the declaration alone would have passed.
        missing = exc.value.missing[0]
        assert f"risk profile 0.75 >= always-gate threshold {threshold:.2f}" in missing
        assert "declared=0.50" in missing

        rows = await _tool_call_rows(db, "web.search")
        assert [row["event_type"] for row in rows] == [
            "TOOL_CALL_PROPOSED",
            "TOOL_CALL_DENIED",
        ]
        # The server command in the contract is never spawned: the refusal is
        # pre-execution, so the adapter-side journal rows never appear.
        kinds = await _tool_call_kinds(db)
        assert kinds.count("TOOL_CALL_PROPOSED") == 1

    async def test_tool_contract_passes_the_default_threshold(
        self, tmp_path: Path, db: Database, ledger: LedgerStore
    ) -> None:
        """Today's posture, pinned: a 0.5-declared tool passes the 0.90 gate.

        The full path runs over a real (scripted) stdio server, so this is a
        completed dispatch, not a stubbed one — the tool journaling the
        adapter owns and the chat door's wrapper both close with COMPLETED.
        """
        script = tmp_path / "fake_mcp_server.py"
        script.write_text(_FAKE_MCP_SERVER, encoding="utf-8")
        surface = _surface(ledger, db, tmp_path / "home")
        activations = await surface.install_mcp_server([sys.executable, str(script)])
        assert [a.skill_name for a in activations] == ["echo"]

        session_id = uuid.uuid4()
        result = await surface.dispatch_skill(
            "echo", {"message": "hi"}, session_id=session_id
        )
        assert result.ok
        assert result.output_valid
        assert result.output == {"echoed": "hi"}

        # Two lineages journal the one call: the adapter's per-call record
        # and the chat door's wrapper (whose rows carry the chat session id).
        kinds = await _tool_call_kinds(db)
        assert kinds.count("TOOL_CALL_PROPOSED") == 2
        assert kinds.count("TOOL_CALL_COMPLETED") == 2
        assert "TOOL_CALL_DENIED" not in kinds
        rows = await _tool_call_rows(db, "echo")
        door_rows = [row for row in rows if row["session_id"] == str(session_id)]
        assert [row["event_type"] for row in door_rows] == [
            "TOOL_CALL_PROPOSED",
            "TOOL_CALL_COMPLETED",
        ]


class TestMarketplaceRiskGate:
    """Case 9: a publisher-declared high-risk skill gates under AUTO and ASK."""

    async def test_declared_high_risk_denied_under_auto_and_ask(
        self, tmp_path: Path, db: Database, ledger: LedgerStore
    ) -> None:
        surface = _surface(ledger, db, tmp_path / "home")
        report = await surface.install(
            (await surface.discover(_stage(tmp_path, risk="0.95")))[0]
        )
        assert report.installed
        contract = await SkillRegistry(db).get("greeter")
        assert contract is not None
        assert contract.provider == "marketplace"
        # The --allow-unverified install does not launder the risk: the
        # publisher's 0.95 declaration rides into the registry row intact.
        assert contract.risk_profile == pytest.approx(0.95)

        for mode in (PermissionMode.AUTO, PermissionMode.ASK):
            gated = _surface(ledger, db, tmp_path / "home", mode=mode)
            with pytest.raises(PermissionDeniedError, match="always-gate") as exc:
                await gated.dispatch_skill(
                    "greeter", {"name": "Ada"}, session_id=uuid.uuid4()
                )
            assert "risk profile 0.95 >= always-gate threshold 0.90" in exc.value.missing[0]

        kinds = await _tool_call_kinds(db)
        assert kinds.count("TOOL_CALL_DENIED") == 2
        assert "TOOL_CALL_COMPLETED" not in kinds


class TestModeMatrix:
    """Case 10: the always-gate is mode-independent, and it fires pre-invoke.

    A permissionless high-risk contract clears the *permission* leg in every
    mode, so each refusal below is the risk gate's — and the recording
    adapter proves the adapter was never reached. The positive control shows
    the same matrix dispatching a low-risk skill, i.e. the gate is
    threshold-driven, not mode-driven.
    """

    @pytest.mark.parametrize("mode", list(PermissionMode))
    async def test_risk_refusal_fires_in_every_mode_before_invoke(
        self, db: Database, mode: PermissionMode
    ) -> None:
        await _register(db, _native_contract("over-gate", risk=1.0))
        adapter = _RecordingAdapter()
        usa = UnifiedSkillAdapter(SkillRegistry(db), [adapter])

        with pytest.raises(PermissionDeniedError, match="always-gate"):
            await usa.dispatch("over-gate", {}, mode=mode)
        assert adapter.calls == []

    @pytest.mark.parametrize("mode", [PermissionMode.AUTO, PermissionMode.ASK])
    async def test_low_risk_still_dispatches_in_each_mode(
        self, db: Database, mode: PermissionMode
    ) -> None:
        await _register(db, _native_contract("gate-clean", risk=0.2))
        adapter = _RecordingAdapter()
        usa = UnifiedSkillAdapter(SkillRegistry(db), [adapter])

        result = await usa.dispatch("gate-clean", {}, mode=mode)
        assert result.ok
        assert adapter.calls == ["gate-clean"]

    async def test_permission_refusal_precedes_the_risk_gate(
        self, db: Database
    ) -> None:
        """LOCKDOWN keeps its honest air-gap error: step 3 before step 3.5.

        A contract that both exceeds the mode's grants and the threshold is
        refused for the *permission*, so the operator is told the truth about
        why nothing can run in this mode.
        """
        await _register(
            db,
            _native_contract(
                "over-gate", risk=1.0, permissions=(Permission.NET_EGRESS,)
            ),
        )
        adapter = _RecordingAdapter()
        usa = UnifiedSkillAdapter(SkillRegistry(db), [adapter])

        with pytest.raises(PermissionDeniedError) as exc:
            await usa.dispatch("over-gate", {}, mode=PermissionMode.LOCKDOWN)
        assert exc.value.missing == [Permission.NET_EGRESS.value]
        assert "always-gate" not in exc.value.missing[0]
        assert adapter.calls == []


class TestThresholdPropagation:
    """Case 11: the surface's threshold reaches every provider's USA."""

    @pytest.mark.parametrize("provider", ["claw_hub", "marketplace", "mcp_server"])
    async def test_usa_for_threads_the_threshold_per_provider(
        self, tmp_path: Path, provider: str
    ) -> None:
        home = tmp_path / "home"
        surface = _surface(
            LedgerStore(Database(tmp_path / "ledger.db")),
            Database(tmp_path / "ledger.db"),
            home,
            threshold=0.33,
        )
        if provider == "claw_hub":
            contract = ClawHubAdapter(home).build_contract(_stage(tmp_path, risk="0.2"))
        elif provider == "marketplace":
            claw = ClawHubAdapter(home).build_contract(_stage(tmp_path, risk="0.2"))
            contract = _marketplace_restamp(claw)
        else:
            contract = _mcp_tool_contract()
        assert contract.provider == provider

        usa = surface._usa_for(contract)
        assert usa._always_gate_risk_profile == pytest.approx(0.33)


class TestLedgerClassification:
    """Case 12: the new denial rows classify like every other denial."""

    async def test_risk_denial_resolves_the_call_for_the_recovery_sweep(
        self, tmp_path: Path, db: Database, ledger: LedgerStore
    ) -> None:
        surface = _surface(ledger, db, tmp_path / "home")
        await _register(db, _native_contract("over-gate", risk=1.0))
        with pytest.raises(PermissionDeniedError):
            await surface.dispatch_skill("over-gate", {}, session_id=uuid.uuid4())

        events = await ledger.events_since(
            datetime(1970, 1, 1, tzinfo=UTC),
            event_types=[
                EventType.TOOL_CALL_PROPOSED,
                EventType.TOOL_CALL_DENIED,
                EventType.TOOL_CALL_COMPLETED,
                EventType.TOOL_CALL_FAILED,
            ],
        )
        denied = [e for e in events if e.event_type is EventType.TOOL_CALL_DENIED]
        assert len(denied) == 1
        # The golden v2 DENIED shape (ADR-0046): keyed by session/call/tool,
        # carries the reason, and — unlike COMPLETED/FAILED — no effect and
        # no workspace manifest, because a denied call never executed.
        payload = denied[0].payload
        assert payload["tool"] == "over-gate"
        assert payload["session_id"]
        assert payload["call_id"]
        assert "always-gate" in payload["reason"]
        assert "effect" not in payload
        assert "workspace_manifest_ref" not in payload
        # The sweep's verdict is unchanged: PROPOSED + DENIED is a resolved
        # call, never an interrupted one to park or close as FAILED.
        assert find_interrupted_calls(events) == []

    def test_effective_policy_version_hashes_the_threshold_not_the_enforcement(
        self,
    ) -> None:
        """The hash input is the configured threshold, unchanged by this fix."""
        base = PolicySettings()
        assert effective_policy_version(base) == effective_policy_version(
            PolicySettings()
        )
        lowered = PolicySettings(always_gate_risk_profile=0.40)
        assert effective_policy_version(lowered) != effective_policy_version(base)


# A fake stdio MCP server, the shape tests/skills/test_mcp.py and
# tests/chat/test_extensions.py use: it serves one "echo" tool whose
# arguments and reply ride the normal MCP JSON-RPC framing. Copied here (the
# suites stay import-independent) because the property under test is the
# *flow* — a 0.5-declared tool passing the default gate — not the wire.
_FAKE_MCP_SERVER = """\
import json, sys

TOOL = {
    "name": "echo",
    "description": "Echo the given message straight back to the caller.",
    "inputSchema": {"type": "object", "properties": {"message": {"type": "string"}}},
    "outputSchema": {"type": "object", "properties": {"echoed": {"type": "string"}},
                     "required": ["echoed"]},
}

def send(obj):
    sys.stdout.write(json.dumps(obj) + "\\n")
    sys.stdout.flush()

for raw in sys.stdin:
    raw = raw.strip()
    if not raw:
        continue
    msg = json.loads(raw)
    method = msg.get("method")
    mid = msg.get("id")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": mid,
              "result": {"protocolVersion": "2024-11-05", "capabilities": {},
                         "serverInfo": {"name": "fake", "version": "1"}}})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": mid, "result": {"tools": [TOOL]}})
    elif method == "tools/call":
        echoed = msg["params"].get("arguments", {}).get("message", "")
        send({"jsonrpc": "2.0", "id": mid,
              "result": {"content": [{"type": "text", "text": json.dumps({"echoed": echoed})}],
                         "structuredContent": {"echoed": echoed},
                         "isError": False}})
"""
