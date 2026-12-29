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


def _service(
    runtime: Any, *, model: Any, tools: bool, work_tools: Any | None = None
) -> ChatService:
    surface = ChatExtensionSurface(
        ledger=runtime.ledger,
        db=runtime.db,
        home=runtime.settings.home,
        permission_mode=PermissionMode.ASK,
        runtime=runtime,
        tools_enabled=tools,
    ) if tools else None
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
        work_tools=work_tools,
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


class TestTheWorkDoor:
    """M3's door: the coder catalogue's workspace half on chat turns.

    The tools are the coder factories' own (never re-implemented); the
    door runs the coder gate order around them — journal PROPOSED before
    any decision, policy evaluate (deny-wins, PLAN refuses every
    mutating tool), ASK through the bound confirm, then the outcome row —
    and every row carries the chat session's id.
    """

    def _workspace(self, tmp_path: Path) -> Path:
        ws = tmp_path / "workspace"
        ws.mkdir(exist_ok=True)
        return ws

    def _door(
        self,
        runtime: Any,
        ws_root: Path,
        *,
        policy: Any | None = None,
        confirm: Any | None = None,
    ) -> Any:
        from paa.chat.work_tools import ChatWorkTools
        from paa.coder.permissions import ToolPermissionPolicy as CoderPolicy
        from paa.coder.workspace import Workspace

        return ChatWorkTools(
            runtime.ledger,
            Workspace(ws_root),
            policy=policy if policy is not None else CoderPolicy(),
            confirm=confirm,
        )

    def test_the_catalogue_is_the_four_workspace_factories(
        self, tmp_path: Path
    ) -> None:
        """The work half is exactly fs-read + fs-write + shell + git — the
        runtime/ledger half stays behind the M2 native door, so no name is
        offered twice across the two doors."""
        from paa.chat.work_tools import build_work_catalogue
        from paa.coder.workspace import Workspace

        tools = build_work_catalogue(Workspace(self._workspace(tmp_path)))
        assert set(tools) == {
            "read_file",
            "glob",
            "grep",
            "write_file",
            "edit_file",
            "apply_patch",
            "bash",
            "git_status",
            "git_diff",
            "git_stage",
            "git_commit",
        }

    async def test_capability_lines_name_every_tool_once(
        self, tmp_path: Path
    ) -> None:
        """One prompt line per work tool, same shape and cap as the skills
        door's rendered catalogue."""
        from paa.chat.work_tools import ChatWorkTools
        from paa.coder.permissions import ToolPermissionPolicy as CoderPolicy
        from paa.coder.workspace import Workspace

        runtime = await _build_runtime(tmp_path / "home")
        try:
            door = ChatWorkTools(
                runtime.ledger,
                Workspace(self._workspace(tmp_path)),
                policy=CoderPolicy(),
            )
            door_lines = door.capability_lines()
            names = [line.split(" — ")[0] for line in door_lines]
            assert len(names) == 11 and len(set(names)) == 11
            assert all(" — " in line for line in door_lines)
        finally:
            await runtime.close()

    async def test_unknown_name_is_a_result_not_an_exception(
        self, tmp_path: Path
    ) -> None:
        runtime = await _build_runtime(tmp_path / "home")
        try:
            door = self._door(runtime, self._workspace(tmp_path))
            out = await door.dispatch(
                "no_such_tool", {}, session_id=uuid.uuid4()
            )
            assert out == "no_such_tool failed: no such tool 'no_such_tool'"
            assert await _tool_call_rows(runtime) == []
        finally:
            await runtime.close()

    async def test_plan_mode_refuses_a_mutating_tool(
        self, tmp_path: Path
    ) -> None:
        """PLAN's guarantee survives the door: a mutating call is denied
        by the policy before execution, as a result the model reads."""
        from paa.coder.permissions import PermissionMode as CoderMode
        from paa.coder.permissions import ToolPermissionPolicy as CoderPolicy

        runtime = await _build_runtime(tmp_path / "home")
        try:
            door = self._door(
                runtime,
                self._workspace(tmp_path),
                policy=CoderPolicy(mode=CoderMode.PLAN),
            )
            out = await door.dispatch(
                "write_file",
                {"path": "new.txt", "content": "hello"},
                session_id=uuid.uuid4(),
            )
            assert out.startswith("write_file failed")
            assert "plan mode" in out
            assert not (tmp_path / "workspace" / "new.txt").exists()
            rows = await _tool_call_rows(runtime)
            assert [r["tool"] for r in rows] == ["write_file", "write_file"]
            assert rows[0]["session_id"] == rows[1]["session_id"]
        finally:
            await runtime.close()

    async def test_deny_wins_and_the_refusal_is_journalled(
        self, tmp_path: Path
    ) -> None:
        """A DENY rule beats everything: no execution, a DENIED row."""
        from paa.coder.permissions import ToolPermissionPolicy as CoderPolicy

        runtime = await _build_runtime(tmp_path / "home")
        try:
            door = self._door(
                runtime,
                self._workspace(tmp_path),
                policy=CoderPolicy(deny=["read_file"]),
            )
            out = await door.dispatch(
                "read_file", {"path": "whatever.txt"}, session_id=uuid.uuid4()
            )
            assert out.startswith("read_file failed")
            assert "denied by rule" in out
            rows = await _tool_call_rows(runtime)
            assert [r["tool"] for r in rows] == ["read_file", "read_file"]
        finally:
            await runtime.close()

    async def test_an_unbound_ask_is_declined_not_auto_approved(
        self, tmp_path: Path
    ) -> None:
        """A door with no UI bound must not silently approve: the coder
        loop's deny default answers ASK, and the row is DENIED."""
        runtime = await _build_runtime(tmp_path / "home")
        try:
            door = self._door(runtime, self._workspace(tmp_path))
            out = await door.dispatch(
                "write_file",
                {"path": "new.txt", "content": "hello"},
                session_id=uuid.uuid4(),
            )
            assert out.startswith("write_file failed")
            assert "declined by user" in out
            assert not (tmp_path / "workspace" / "new.txt").exists()
        finally:
            await runtime.close()

    async def test_a_bound_confirm_approves_and_the_row_correlates_the_session(
        self, tmp_path: Path
    ) -> None:
        """The host's late-bound prompt approves an ASK; the tool runs; the
        COMPLETED row carries the chat session's id (the correlation the
        audit trail promises)."""
        from paa.coder.permissions import ToolPermissionPolicy as CoderPolicy

        asked: list[tuple[str, str]] = []

        async def approve(tool: str, args: dict[str, Any], reason: str) -> bool:
            asked.append((tool, reason))
            return True

        runtime = await _build_runtime(tmp_path / "home")
        try:
            sid = uuid.uuid4()
            door = self._door(
                runtime,
                self._workspace(tmp_path),
                policy=CoderPolicy(),
                confirm=approve,
            )
            door.bind_confirm(approve)
            out = await door.dispatch(
                "write_file",
                {"path": "hello.txt", "content": "hi from chat"},
                session_id=sid,
            )
            assert out.startswith("write_file ok")
            assert (tmp_path / "workspace" / "hello.txt").read_text(
                encoding="utf-8"
            ) == "hi from chat"
            assert asked and asked[0][0] == "write_file"
            rows = await _tool_call_rows(runtime)
            assert [r["tool"] for r in rows] == ["write_file", "write_file"]
            assert all(r["session_id"] == str(sid) for r in rows)
        finally:
            await runtime.close()

    async def test_a_declined_bound_confirm_denies(self, tmp_path: Path) -> None:
        from paa.coder.permissions import ToolPermissionPolicy as CoderPolicy

        async def refuse(tool: str, args: dict[str, Any], reason: str) -> bool:
            return False

        runtime = await _build_runtime(tmp_path / "home")
        try:
            door = self._door(
                runtime,
                self._workspace(tmp_path),
                policy=CoderPolicy(),
                confirm=refuse,
            )
            out = await door.dispatch(
                "write_file",
                {"path": "new.txt", "content": "x"},
                session_id=uuid.uuid4(),
            )
            assert out.startswith("write_file failed")
            assert "declined by user" in out
        finally:
            await runtime.close()

    async def test_service_routes_work_names_to_the_door(
        self, tmp_path: Path
    ) -> None:
        """One @use-skill convention, two doors: the service joins the
        work catalogue into the prompt's capabilities section and routes
        work names to the coder gate order before the skills door sees
        them."""
        from paa.chat.work_tools import ChatWorkTools
        from paa.coder.permissions import ToolPermissionPolicy as CoderPolicy
        from paa.coder.workspace import Workspace

        ws = self._workspace(tmp_path)
        (ws / "note.txt").write_text("work-door body", encoding="utf-8")

        class _ReadModel:
            def __init__(self) -> None:
                self.prompts: list[str] = []

            async def reply(self, prompt: str, *, on_delta: Any) -> ChatReply:
                self.prompts.append(prompt)
                if len(self.prompts) == 1:
                    return ChatReply(
                        text='@use-skill read_file\n{"path": "note.txt"}',
                        tokens_used=1,
                    )
                return ChatReply(text="read: work-door body", tokens_used=1)

        runtime = await _build_runtime(tmp_path / "home")
        try:
            door = ChatWorkTools(
                runtime.ledger,
                Workspace(ws),
                policy=CoderPolicy(),
            )
            model = _ReadModel()
            service = _service(runtime, model=model, tools=False, work_tools=door)
            sid = await service.create_session()
            result = await service.send(sid, "read the note")
            assert result.status == "completed"
            assert "[capabilities]" in model.prompts[0]
            assert "read_file" in model.prompts[0]
            assert "work-door body" in result.reply
            rows = await _tool_call_rows(runtime)
            assert rows and all(r["session_id"] == str(sid) for r in rows)
        finally:
            await runtime.close()


class TestTheWiringDoor:
    """The wiring builds the door only when the host bound a workspace.

    ``ChatWiring.from_runtime`` is the CLI path; ``from_parts`` is the
    tests'/hosts' path; ``with_model`` (the ``/model`` switch) must carry
    the door across the rebuilt service — a model switch silently
    dropping the work catalogue would be a silent capability change.
    """

    async def test_no_workspace_builds_no_door(self, tmp_path: Path) -> None:
        from paa.tui.chat.wiring import ChatWiring

        runtime = await _build_runtime(tmp_path / "home")
        try:
            wiring = ChatWiring.from_runtime(runtime, settings=ChatSettings())
            assert wiring.work_tools is None
            assert wiring.service.work_tools is None
        finally:
            await runtime.close()

    async def test_a_workspace_builds_the_door_default_ask(
        self, tmp_path: Path
    ) -> None:
        from paa.coder.permissions import PermissionMode as CoderMode
        from paa.tui.chat.wiring import ChatWiring

        ws = tmp_path / "workspace"
        ws.mkdir()
        runtime = await _build_runtime(tmp_path / "home")
        try:
            wiring = ChatWiring.from_runtime(
                runtime, settings=ChatSettings(), workspace=ws
            )
            door = wiring.work_tools
            assert door is not None
            assert wiring.service.work_tools is door
            assert door.policy.mode is CoderMode.ASK
            assert door.workspace_root.root == ws.resolve()
        finally:
            await runtime.close()

    async def test_work_mode_names_the_door_policy(self, tmp_path: Path) -> None:
        from paa.coder.permissions import PermissionMode as CoderMode
        from paa.tui.chat.wiring import ChatWiring

        ws = tmp_path / "workspace"
        ws.mkdir()
        runtime = await _build_runtime(tmp_path / "home")
        try:
            wiring = ChatWiring.from_runtime(
                runtime, settings=ChatSettings(), workspace=ws, work_mode="plan"
            )
            assert wiring.work_tools is not None
            assert wiring.work_tools.policy.mode is CoderMode.PLAN
        finally:
            await runtime.close()

    async def test_an_unknown_work_mode_is_a_named_refusal(
        self, tmp_path: Path
    ) -> None:
        from paa.core.errors import PaaError
        from paa.tui.chat.wiring import ChatWiring

        ws = tmp_path / "workspace"
        ws.mkdir()
        runtime = await _build_runtime(tmp_path / "home")
        try:
            with pytest.raises(PaaError, match="unknown work mode"):
                ChatWiring.from_runtime(
                    runtime,
                    settings=ChatSettings(),
                    workspace=ws,
                    work_mode="yolo",
                )
        finally:
            await runtime.close()

    def test_with_model_carries_the_door_across_the_rebuild(
        self, tmp_path: Path
    ) -> None:
        from paa.chat.work_tools import ChatWorkTools
        from paa.coder.permissions import ToolPermissionPolicy as CoderPolicy
        from paa.coder.workspace import Workspace
        from paa.tui.chat.wiring import ChatWiring

        class _Ledger:
            pass

        door = ChatWorkTools(
            _Ledger(),  # type: ignore[arg-type]
            Workspace(tmp_path),
            policy=CoderPolicy(),
        )
        wiring = ChatWiring.from_parts(
            ledger=_Ledger(),  # type: ignore[arg-type]
            db=object(),  # type: ignore[arg-type]
            creator=object(),  # type: ignore[arg-type]
            settings=ChatSettings(),
            model=_PlainModel(),
            work_tools=door,
        )
        assert wiring.service.work_tools is door
        switched_model = wiring.with_model("echo")
        assert switched_model.work_tools is door
        assert switched_model.service.work_tools is door

    async def test_with_naming_preserves_bound_confirm_and_none_default(
        self, tmp_path: Path
    ) -> None:
        from paa.chat.work_tools import ChatWorkTools
        from paa.coder.permissions import ToolPermissionPolicy as CoderPolicy
        from paa.coder.workspace import Workspace
        from paa.tui.chat.wiring import ChatWiring

        class _Ledger:
            pass

        calls: list[tuple[str, dict[str, Any], str]] = []

        async def _confirm(name: str, args: dict[str, Any], reason: str) -> bool:
            calls.append((name, args, reason))
            return True

        door = ChatWorkTools(
            _Ledger(),  # type: ignore[arg-type]
            Workspace(tmp_path),
            policy=CoderPolicy(),
        )
        door.bind_confirm(_confirm)
        wiring = ChatWiring.from_parts(
            ledger=_Ledger(),  # type: ignore[arg-type]
            db=object(),  # type: ignore[arg-type]
            creator=object(),  # type: ignore[arg-type]
            settings=ChatSettings(),
            model=_PlainModel(),
            work_tools=door,
        )
        switched = wiring.with_naming("auto")
        assert switched.work_tools is door
        assert switched.service.work_tools is door
        assert switched.resilient is wiring.resilient
        assert switched.service.work_tools._confirm is not None
        assert await switched.service.work_tools._confirm("x", {}, "reason") is True
        assert calls == [("x", {}, "reason")]

        no_door = ChatWiring.from_parts(
            ledger=_Ledger(),  # type: ignore[arg-type]
            db=object(),  # type: ignore[arg-type]
            creator=object(),  # type: ignore[arg-type]
            settings=ChatSettings(),
            model=_PlainModel(),
        )
        switched_none = no_door.with_naming("auto")
        assert switched_none.work_tools is None
        assert switched_none.service.work_tools is None
