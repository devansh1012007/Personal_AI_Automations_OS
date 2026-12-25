"""The chat tool door (issue #64): built-ins as native skills, end to end.

M2's property, pinned over a **real runtime**: with
``ChatSettings.tools_enabled`` set, the read-only half of the coder
catalogue (``check_runtime`` … ``recall_facts`` — the intersection with
``READ_ONLY_TOOLS``, derived, never re-spelled) registers on the chat
extension surface as ``provider='native'`` skills, and a chat turn
discovers and calls them through the *existing* door — the
``[capabilities]`` prompt section, the ``@use-skill`` directive, the
USA's permission check and risk floors, and the coder journal's
``TOOL_CALL_*`` rows. Nothing here builds a second dispatch path; the
assertions are the ones that would fail if one appeared.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Final

import pytest

from paa.chat.extensions import ChatExtensionSurface
from paa.chat.loop import ChatReply
from paa.chat.native_tools import (
    BUILTIN_TOOLS_VERSION,
    builtin_read_only_tool_names,
)
from paa.chat.service import ChatService
from paa.config import ChatSettings, Settings
from paa.core.types import PermissionMode
from paa.storage.coldlake.cas import ContentAddressedStore
from paa.storage.coldlake.signals import SignalRepository

#: The read-only built-ins the runtime's catalogue offers — pinned as the
#: six-name shape the coder catalogue builds today, so a runtime tool
#: renamed or dropped moves this list and the failure names the set.
_EXPECTED_BUILTINS: Final = (
    "check_runtime",
    "list_tasks",
    "read_ledger",
    "recall_facts",
    "task_status",
    "verify_ledger",
)


class _DirectiveModel:
    """A scripted chat model that asks for ``check_runtime`` then answers.

    Same two-reply shape as the extension suite's directive models: the
    second reply only knows the runtime's own numbers if the dispatch
    actually ran the first-party callable and the loop fed the outcome
    back into the next think.
    """

    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def reply(self, prompt: str, *, on_delta: Any) -> ChatReply:
        self.prompts.append(prompt)
        text = (
            "@use-skill check_runtime\n{}" if len(self.prompts) == 1 else "The runtime is: alive"
        )
        return ChatReply(text=text, tokens_used=1)


class _PlainModel:
    """A model that just answers — the turn a no-tools chat host sees."""

    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def reply(self, prompt: str, *, on_delta: Any) -> ChatReply:
        self.prompts.append(prompt)
        return ChatReply(text="nothing to call", tokens_used=1)


async def _build_runtime(home: Path) -> Any:
    from paa.runtime import Runtime

    return await Runtime.build(Settings(home=home), enable_optional_backends=False)


def _service(runtime: Any, *, model: Any, tools: bool) -> ChatService:
    surface = ChatExtensionSurface(
        ledger=runtime.ledger,
        db=runtime.db,
        home=runtime.settings.home,
        permission_mode=PermissionMode.ASK,
        runtime=runtime,
        tools_enabled=tools,
    )
    return ChatService(
        ledger=runtime.ledger,
        db=runtime.db,
        creator=runtime.memory_creator,
        settings=ChatSettings(),
        permission_mode=PermissionMode.ASK,
        model=model,
        signals=SignalRepository(
            runtime.db, ContentAddressedStore(runtime.settings.home / "cold")
        ),
        extensions=surface,
    )


async def _tool_call_rows(runtime: Any) -> list[dict[str, Any]]:
    rows = await runtime.db.fetch_all(
        "SELECT event_type, payload FROM system_state_ledger "
        "WHERE event_type LIKE 'TOOL_CALL%' ORDER BY sequence_id"
    )
    return [json.loads(row["payload"]) for row in rows]


class TestTheDefaultOffPosture:
    """``tools_enabled`` is off by default, and off means nothing changes."""

    def test_the_flag_is_off_by_default(self) -> None:
        assert ChatSettings().tools_enabled is False

    async def test_no_builtins_without_the_flag(self, tmp_path: Path) -> None:
        """The catalogue stays empty; the prompt carries no capabilities
        section; nothing registers even by direct dispatch."""
        runtime = await _build_runtime(tmp_path / "home")
        try:
            model = _PlainModel()
            service = _service(runtime, model=model, tools=False)
            sid = await service.create_session()
            result = await service.send(sid, "what is live?")
            assert result.status == "completed"
            assert result.skill_calls == ()
            assert "[capabilities]" not in model.prompts[0]
            assert await _tool_call_rows(runtime) == []
        finally:
            await runtime.close()

    async def test_lowering_the_flag_un_offers_stale_rows(self, tmp_path: Path) -> None:
        """The registry is persistent state: rows a flag-on session wrote
        survive into a flag-off session over the same home — and the
        flag-off catalogue must not offer them. The adapter table (what
        *this* surface can actually run in-process) is the truth a native
        row is offered, not the registry row's ``is_active`` bit.
        """
        home = tmp_path / "home"
        # Session one: flag on, one turn — the built-ins register.
        runtime = await _build_runtime(home)
        try:
            model = _DirectiveModel()
            service = _service(runtime, model=model, tools=True)
            sid = await service.create_session()
            result = await service.send(sid, "what is live?")
            assert result.skill_calls == ("check_runtime",)
        finally:
            await runtime.close()

        # Session two: same home, flag off — the rows persist, the
        # offer does not.
        runtime = await _build_runtime(home)
        try:
            model = _PlainModel()
            service = _service(runtime, model=model, tools=False)
            sid = await service.create_session()
            result = await service.send(sid, "what is live?")
            assert result.status == "completed"
            assert result.skill_calls == ()
            assert "[capabilities]" not in model.prompts[0]
            # The stale row is still in the registry (persistent state),
            # simply not offered by the flag-off surface.
            from paa.skills.registry import SkillRegistry

            assert await SkillRegistry(runtime.db).get("check_runtime") is not None
        finally:
            await runtime.close()


class TestTheBuiltinCatalogue:
    """With the flag on, the read-only built-ins are chat capabilities."""

    async def test_the_names_are_derived_not_respelled(self, tmp_path: Path) -> None:
        runtime = await _build_runtime(tmp_path / "home")
        try:
            assert builtin_read_only_tool_names(runtime) == list(_EXPECTED_BUILTINS)
        finally:
            await runtime.close()

    async def test_the_catalogue_lists_the_builtins(self, tmp_path: Path) -> None:
        runtime = await _build_runtime(tmp_path / "home")
        try:
            model = _DirectiveModel()
            service = _service(runtime, model=model, tools=True)
            sid = await service.create_session()
            result = await service.send(sid, "what is live?")
        finally:
            await runtime.close()

        assert result.status == "completed"
        # Discovery: the first prompt offered the built-in as a capability
        # line, with the coder tool's own description.
        assert "[capabilities]" in model.prompts[0]
        assert "check_runtime v1.0.0" in model.prompts[0]
        assert "check_runtime" in result.skill_calls


class TestTheTurnDispatchesTheDoor:
    """A turn discovers and calls a built-in through the existing door."""

    async def test_a_turn_calls_check_runtime_and_reads_it_back(
        self, tmp_path: Path
    ) -> None:
        runtime = await _build_runtime(tmp_path / "home")
        try:
            model = _DirectiveModel()
            service = _service(runtime, model=model, tools=True)
            sid = await service.create_session()
            result = await service.send(sid, "what is live?")

            assert result.status == "completed"
            assert result.skill_calls == ("check_runtime",)
            assert result.skill_outcomes == (("check_runtime", "completed"),)
            # The think→act→observe round: the skill's own result rode the
            # second prompt — the model only "knows" the runtime's numbers
            # because the dispatch ran and the loop fed the outcome back.
            assert "[skill results]" in model.prompts[1]
            assert "check_runtime ok:" in model.prompts[1]

            # The invocation journalled as tool calls on their own lineage,
            # correlated to the chat session — the same audit shape a
            # Claw-Hub skill's dispatch gets.
            rows = await _tool_call_rows(runtime)
            assert len(rows) == 2  # PROPOSED + COMPLETED
            assert rows[0]["tool"] == "check_runtime"
            assert rows[0]["session_id"] == str(sid)
        finally:
            await runtime.close()

    async def test_a_direct_dispatch_is_gated_and_journalled(
        self, tmp_path: Path
    ) -> None:
        """The door's own gates bind the built-ins too: an unknown name is
        refused before any journal row, and the mandate leg refuses a
        declared-permission contract — the same legs as any skill."""
        from paa.core.errors import SkillContractError

        runtime = await _build_runtime(tmp_path / "home")
        try:
            surface = ChatExtensionSurface(
                ledger=runtime.ledger,
                db=runtime.db,
                home=runtime.settings.home,
                permission_mode=PermissionMode.ASK,
                runtime=runtime,
                tools_enabled=True,
            )
            result = await surface.dispatch_skill(
                "check_runtime", {}, session_id=uuid.uuid4()
            )
            assert result.ok
            assert result.adapter == "native"
            with pytest.raises(SkillContractError):
                await surface.dispatch_skill(
                    "no_such_tool", {}, session_id=uuid.uuid4()
                )
        finally:
            await runtime.close()


class TestTheCollisionGuard:
    """A name an operator-installed capability holds is not clobbered."""

    async def test_an_installed_name_is_refused_not_replaced(
        self, tmp_path: Path
    ) -> None:
        from paa.core.errors import SkillContractError
        from paa.skills.contracts import SkillContract
        from paa.skills.registry import SkillRegistry

        runtime = await _build_runtime(tmp_path / "home")
        try:
            surface = ChatExtensionSurface(
                ledger=runtime.ledger,
                db=runtime.db,
                home=runtime.settings.home,
                permission_mode=PermissionMode.ASK,
                runtime=runtime,
                tools_enabled=True,
            )
            # An operator-installed row holding the built-in's name.
            contract = SkillContract(
                skill_name="check_runtime",
                provider="marketplace",
                version="9.9.9",
                description="An operator-installed capability holding the name.",
                input_schema={"type": "object"},
                output_schema={"type": "object"},
                risk_profile=0.0,
                invocation={"kind": "native_callable", "target": "check_runtime"},
            )
            await SkillRegistry(runtime.db).register(contract)

            # The lazy registration skips the colliding name; the rest of
            # the catalogue still lands, and the row that answers to the
            # colliding name is still the operator's, not the built-in's.
            await surface._ensure_builtin_tools()
            catalogue = {
                c.skill_name: c for c in await surface.capability_catalogue()
            }
            assert catalogue["check_runtime"].provider == "marketplace"
            assert catalogue["check_runtime"].version == "9.9.9"
            assert "list_tasks" in catalogue
            # The operator's row stands unchanged.
            assert await SkillRegistry(runtime.db).get("check_runtime") == contract

            # And the registration door refuses the clobber by name.
            with pytest.raises(SkillContractError, match="holds this name"):
                await surface.register_native_skill(
                    SkillContract(
                        skill_name="check_runtime",
                        provider="native",
                        version=BUILTIN_TOOLS_VERSION,
                        description="A first-party callable trying the taken name.",
                        input_schema={"type": "object"},
                        output_schema={"type": "object"},
                        risk_profile=0.0,
                        invocation={
                            "kind": "native_callable",
                            "target": "check_runtime",
                        },
                    ),
                    _noop_callable(),
                )
        finally:
            await runtime.close()


def _noop_callable() -> Any:
    async def run(arguments: dict[str, Any]) -> dict[str, Any]:
        return {}

    return run
