"""Production T3 wiring: the command slot's adapter carries the recorder.

``_build_adapter_registry`` hands ``CommandSubagentAdapter`` the
``RecorderCore`` built over the very sandbox the registry selected, with the
runtime's home as its record root — the CONTRACT line W2-IMPL-04 posted
("T3 is production-reachable once _build_adapter_registry passes
``recorder=RecorderCore(same sandbox, home=runtime home)`` to
``CommandSubagentAdapter`` — your file, so wiring is yours to place"), so
every delegated command child is recorder-mediated in production: a live
SandboxSession, the flight record, the observe bundle, and the T3 evidence
ceiling for bindings whose cap allows it. Tier honesty is untouched — the
binding's cap stays the authority on what a row may attest, and the shipped
T1-capped bindings keep attesting T1 — so this file pins only the wiring
facts: the recorder exists on the command slot only, rides the same sandbox
instance the external slots selected, and roots its run directories under
the runtime's home.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

import paa.agents.orchestrator as orchestrator_module
from paa.agents.command_adapter import CommandSubagentAdapter
from paa.agents.invocation import AdapterKind
from paa.agents.orchestrator import ChiefOrchestrator
from paa.core.types import PermissionMode
from paa.recorder.core import RecorderCore
from paa.sandbox.base import IsolationLevel, Sandbox, SandboxSpec

if TYPE_CHECKING:  # pragma: no cover - import for type checking only
    from paa.ledger.store import LedgerStore


class _FakeSandbox(Sandbox):
    """A containment backend that only needs to exist to be selected.

    The registry wiring never executes through it — construction only — so
    the double refuses both execution contracts loudly rather than
    fabricating a result; what the wiring consumes is the *identity*: one
    instance, handed to both the command adapter and its recorder.
    """

    @property
    def name(self) -> str:
        return "fake"

    @property
    def isolation_level(self) -> IsolationLevel:
        return IsolationLevel.NONE

    async def run(self, spec: SandboxSpec) -> Any:
        raise AssertionError("the wiring double never executes")

    async def open(self, spec: SandboxSpec) -> Any:
        raise AssertionError("the wiring double never opens sessions")

    async def healthcheck(self) -> bool:
        return True


@pytest.fixture
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A throwaway PAA home, resolved exactly the way the runtime does."""
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    from paa.config import reset_settings_cache

    reset_settings_cache()
    yield home
    reset_settings_cache()


async def test_the_command_slot_carries_a_recorder_over_the_registry_sandbox(
    ledger: LedgerStore, isolated_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The wiring CONTRACT, fail-first: without the pass-through the command
    # slot's adapter carries no recorder (the seam W2-IMPL-04 landed stays
    # production-dormant) and this pin goes red. With it: one RecorderCore,
    # built over the same sandbox instance the registry selected — no second
    # backend with its own isolation facts — rooting its run directories
    # under the runtime home (PAA_HOME honored, the get_settings()
    # resolution Runtime.build itself defaults to).
    sandbox = _FakeSandbox()

    async def fake_sandbox() -> Sandbox | None:
        return sandbox

    monkeypatch.setattr(orchestrator_module, "_external_child_sandbox", fake_sandbox)
    orchestrator = ChiefOrchestrator(ledger, permission_mode=PermissionMode.AUTO)
    registry = await orchestrator._adapter_registry()

    command = registry[AdapterKind.COMMAND]
    assert isinstance(command, CommandSubagentAdapter)
    recorder = command.recorder
    assert isinstance(recorder, RecorderCore)
    assert recorder._sandbox is sandbox  # the same instance, not a twin
    assert recorder.run_dir_for("run1") == isolated_home / "record" / "run1"


async def test_the_acp_slot_stays_unmediated(
    ledger: LedgerStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The recorder seam is the command slot's only: ACP children keep their
    # mediated-client story — no recorder rides an ACP adapter (the ACP
    # path's evidence is the transcript digest, a different artifact class).
    sandbox = _FakeSandbox()

    async def fake_sandbox() -> Sandbox | None:
        return sandbox

    monkeypatch.setattr(orchestrator_module, "_external_child_sandbox", fake_sandbox)
    orchestrator = ChiefOrchestrator(ledger, permission_mode=PermissionMode.AUTO)
    registry = await orchestrator._adapter_registry()

    acp = registry[AdapterKind.ACP]
    assert getattr(acp, "recorder", None) is None


async def test_a_sandboxless_registry_keeps_the_refusing_placeholders(
    ledger: LedgerStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    # No containment backend -> no recorder exists to wire: the external
    # slots keep the fail-closed refusing placeholders — the pre-existing
    # behavior the wiring must not perturb (nothing is constructed, so
    # nothing is recorder-mediated either).
    async def no_sandbox() -> None:
        return None

    monkeypatch.setattr(orchestrator_module, "_external_child_sandbox", no_sandbox)
    orchestrator = ChiefOrchestrator(ledger, permission_mode=PermissionMode.AUTO)
    registry = await orchestrator._adapter_registry()

    for kind in (AdapterKind.COMMAND, AdapterKind.ACP):
        assert registry[kind].__class__.__name__ == "_UnregisteredAdapter"
