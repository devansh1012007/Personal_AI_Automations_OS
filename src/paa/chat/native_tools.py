"""The built-in read-only tools as chat capabilities (issue #64, M2).

The chat extension surface already dispatches anything the skills
registry holds — skills, MCP tools, and (after this module) first-party
callables under the ``native`` provider — through the one USA door: the
permission check fires before any sandbox boots, the always-gate risk
threshold applies, and every dispatch journals its ``TOOL_CALL_*`` rows.
What chat never had was a *built-in* catalogue: the coder agent's
ledger/memory reads (``check_runtime``, ``list_tasks``, ``task_status``,
``read_ledger``, ``verify_ledger``, ``recall_facts``) exist, are tested,
and were unreachable from a chat turn.

This module closes exactly that gap by *bridging*, never re-implementing:
:func:`paa.coder.runtime_tools.build_runtime_tools` builds the tools, the
names offered are the read-only half of that catalogue (derived as the
intersection with :data:`~paa.coder.runtime_tools.READ_ONLY_TOOLS`, never
re-spelled), and each tool is registered onto the extension surface as a
``provider='native'`` skill contract whose callable is the tool's own
``run`` — in-process, first-party code, the exact trade the
:class:`~paa.skills.adapters.native.NativeAdapter` exists to make
(deliberately no sandbox for first-party code; the contract's input
schema and the USA's output gate still apply).

Everything else comes for free from the existing door: the
``[capabilities]`` prompt section lists the tools, the ``@use-skill``
directive dispatches them, the policy filter and the risk floors gate
them, and the coder journal audits them. Mutating built-ins are **not**
offered here — the read-only set only; the work catalogue (file edits,
shell, git) is a separate door (M3) with its own permission vocabulary.

The registration is gated by ``ChatSettings.tools_enabled`` (default off)
and is the host's word: the surface is constructed with the runtime and
the flag, and the registration happens lazily — the first time a turn
could actually use the catalogue — because the registry write is async
and the wiring that builds the surface is not.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Final

import structlog
from pydantic import ValidationError

from paa.coder.runtime_tools import READ_ONLY_TOOLS
from paa.core.errors import PaaError
from paa.skills.contracts import SkillContract

if TYPE_CHECKING:
    from paa.chat.extensions import ChatExtensionSurface
    from paa.runtime import Runtime

__all__ = ["BUILTIN_TOOLS_VERSION", "builtin_read_only_tool_names", "register_builtin_tools"]

log = structlog.get_logger(__name__)

#: Version stamped on every built-in tool's contract. A fixed semver, not
#: the runtime's: the contracts are idempotent on ``(skill_name,
#: version)`` + content, so a re-registration across processes is a no-op,
#: and the catalogue's behaviour changes only with the code that ships it.
BUILTIN_TOOLS_VERSION: Final = "1.0.0"


def builtin_read_only_tool_names(runtime: Runtime) -> list[str]:
    """The read-only half of the runtime's own tool catalogue, by name.

    Derived, never re-spelled: the intersection of what
    :func:`paa.coder.runtime_tools.build_runtime_tools` builds with
    :data:`~paa.coder.runtime_tools.READ_ONLY_TOOLS` — the six
    ledger/memory reads — so a new read-only runtime tool joins the chat
    catalogue the moment it joins the coder's, and a new *mutating* one
    never does. The set is also the honest boundary: ``submit_task`` /
    ``run_task`` / ``remember_fact`` stay off the chat door in this wave
    (chat taking ledger actions is a separate decision, tracked in the
    PR's scope boundary).
    """
    from paa.coder.runtime_tools import build_runtime_tools

    return sorted(set(build_runtime_tools(runtime)) & set(READ_ONLY_TOOLS))


async def register_builtin_tools(surface: ChatExtensionSurface, runtime: Runtime) -> list[str]:
    """Register the read-only built-ins on the surface as native skills.

    A name an operator-installed capability already holds is **skipped**:
    :meth:`ChatExtensionSurface.register_native_skill` refuses to clobber
    a non-native row, and that refusal is one more degraded tool here —
    the operator's install wins over the shipped catalogue by precedence.

    Per-tool registration failures degrade — one tool's contract being
    unparseable (a description under the contract's 20-char floor, say)
    is logged and skipped, and the rest still register — because the
    chat surface's posture is degrade-never-raise. The caller (the
    surface's lazy ensure) runs this at most once per surface.
    """
    registered: list[str] = []
    from paa.coder.runtime_tools import build_runtime_tools

    tools = build_runtime_tools(runtime)
    for name in builtin_read_only_tool_names(runtime):
        tool = tools[name]
        try:
            contract = SkillContract(
                skill_name=name,
                provider="native",
                version=BUILTIN_TOOLS_VERSION,
                description=tool.description,
                input_schema=tool.schema(),
                output_schema={"type": "object"},
                risk_profile=0.0,
                required_permissions=(),
                invocation={
                    "kind": "native_callable",
                    "target": name,
                },
            )
            await surface.register_native_skill(contract, _callable_for(tool))
        except (ValidationError, ValueError, PaaError) as exc:
            log.warning(
                "chat.builtin_tool_refused",
                tool=name,
                error=str(exc)[:200],
            )
            continue
        registered.append(name)
    if registered:
        log.info("chat.builtin_tools_registered", tools=registered)
    return registered


def _callable_for(tool: Any) -> Any:
    """The native callable that runs one coder tool and returns its JSON.

    The coder tools return their result as a JSON *string* (the loop feeds
    a tool's return straight back to the model); the native adapter's
    contract is ``dict -> dict``, so this wrapper parses the tool's JSON
    once. A tool that raised is the adapter's ``ok=False`` result (its
    own error handling — ``skills/adapters/native.py`` — reports the
    exception text without the traceback), and a tool returning non-dict
    JSON is refused by the adapter's own dict check the same way.
    """

    async def run(arguments: dict[str, Any]) -> dict[str, Any]:
        text = await tool.run(arguments)
        payload: dict[str, Any] = json.loads(text)
        return payload

    return run
