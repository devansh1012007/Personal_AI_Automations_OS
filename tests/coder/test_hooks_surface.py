"""The enum-surface lock: every HookEvent member has a firing site in ``src``.

``HookEvent`` is the public surface of the hook capability: an operator reads
the enum, registers a hook for a point that matters to them, and trusts the
runtime to reach it. A declared member with no emitter is a hook that
*silently never runs* — the failure direction the audit called "open, not
closed" (issue #92, findings-ledger row w1_a26). The four members that had
exactly this property — ``SESSION_START``, ``SESSION_END``, ``STOP``,
``SUBAGENT_STOP`` — were removed alongside this lock, so a member now either
fires or cannot be declared in the first place.

A member counts as *fired* when a ``HookContext(event=HookEvent.<NAME>)``
construction exists in ``src/paa``: a context exists to be dispatched by
``HookRegistry.fire``, and every firing site in the tree (``loop.py`` and
``pipeline.py``) is exactly that shape. The scan is AST-based, not a text
grep, so it cannot be fooled by the member's name appearing in a comment, a
docstring, or a ``command_hook`` default parameter — a *reference* is not an
*emission*. The half this lock cannot see is a context constructed but never
dispatched; the behavioural tests in ``test_loop.py`` pin that half.

The enum is imported and the tree is walked from this file's repository, so
the runtime members and the scanned source are read from one tree and cannot
disagree about what is under test.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from paa.coder.hooks import HookEvent, HookRegistry

#: The tree the lock scans — this file's repository, not the import path's.
SRC_PAA = Path(__file__).resolve().parents[2] / "src" / "paa"


def _called_name(call: ast.Call) -> str:
    """The name a call is written with — bare or qualified (``self.x(...)``)."""
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return ""


def _events_constructed_into_contexts() -> set[str]:
    """Member names reaching a ``HookContext`` construction in ``src/paa``."""
    constructed: set[str] = set()
    for path in sorted(SRC_PAA.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or _called_name(node) != "HookContext":
                continue
            for keyword in node.keywords:
                if keyword.arg != "event":
                    continue
                value = keyword.value
                if (
                    isinstance(value, ast.Attribute)
                    and isinstance(value.value, ast.Name)
                    and value.value.id == "HookEvent"
                ):
                    constructed.add(value.attr)
    return constructed


def test_every_hook_event_member_is_fired_somewhere() -> None:
    """No member is declared without an emitter that reaches a context.

    This is the reversal pin for the removal: re-adding a member without
    wiring it fails here, naming it, before a reader can be misled by the
    enum.
    """
    fired = _events_constructed_into_contexts()
    unfired = sorted(member.name for member in HookEvent if member.name not in fired)
    assert not unfired, (
        "HookEvent members with no firing site in src/paa — a hook registered "
        f"for one of them silently never runs: {', '.join(unfired)}. Either "
        "wire the event (construct a HookContext carrying it and dispatch it "
        "through HookRegistry.fire) or remove the member from the enum."
    )


def test_retired_session_event_values_fail_loudly() -> None:
    """A stale string naming a retired event is refused, not silently mapped.

    The four retired values were constructible by value before the removal,
    so an old persisted payload or config naming one resolved to a member
    whose hooks never ran. The lookup now raises instead — the closed
    failure direction the audit asked for.
    """
    for retired in ("session_start", "session_end", "stop", "subagent_stop"):
        with pytest.raises(ValueError):
            HookEvent(retired)


def test_the_registry_dispatch_covers_exactly_the_enum() -> None:
    """The dispatch dict is built from the enum, not a hard-coded list.

    A member the dict did not know about would raise on ``register``, so the
    removal must need — and does need — no ``HookRegistry`` change.
    """
    registry = HookRegistry()
    for member in HookEvent:
        assert registry.count(member) == 0
