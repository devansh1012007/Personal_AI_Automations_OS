"""Command messages are plain text with a severity, never literal markup (#118)."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

from paa.tui.dispatcher import CommandKind, CommandResult
from paa.tui.runner import _DriveSlot, _execute, _reap_drive

CID = str(uuid.uuid4())


def _runtime(*, ok: bool, error: str | None) -> Any:
    async def run(_cid: object) -> Any:
        return SimpleNamespace(ok=ok, error=error, phase=SimpleNamespace(value="FAILED"))

    return SimpleNamespace(run=run)


async def test_missing_id_and_missing_gate_flag_are_plain_errors() -> None:
    for kind, args in (
        (CommandKind.DRIVE, {}),
        (CommandKind.GATE, {"correlation_id": CID, "approved": ""}),
    ):
        output = await _execute(SimpleNamespace(), CommandResult(kind, args), _DriveSlot())
        assert output is not None
        assert output.style == "dashboard.error"
        assert "[" not in output.text


async def test_a_failed_drive_shows_its_error_to_the_operator() -> None:
    result = CommandResult(CommandKind.DRIVE, {"correlation_id": CID})
    slot = _DriveSlot()
    await _execute(_runtime(ok=False, error="sandbox [/red] refused"), result, slot)
    await slot.task
    reaped = _reap_drive(slot)
    assert reaped is not None
    assert "sandbox [/red] refused" in reaped.text
    assert reaped.style == "dashboard.error"


async def test_an_unfinished_drive_is_not_styled_as_success() -> None:
    result = CommandResult(CommandKind.DRIVE, {"correlation_id": CID})
    slot = _DriveSlot()
    await _execute(_runtime(ok=False, error=None), result, slot)
    await slot.task
    reaped = _reap_drive(slot)
    assert reaped is not None
    assert reaped.style == "dashboard.outcome.pending"
