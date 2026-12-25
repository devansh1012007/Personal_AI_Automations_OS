"""Command messages are plain text with a severity, never literal markup (#118)."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

from paa.ledger.replay import TaskPhase
from paa.tui.dispatcher import CommandKind, CommandResult
from paa.tui.runner import (
    _drive_rollup_suffix,
    _DriveSlot,
    _execute,
    _reap_drive,
)

CID = str(uuid.uuid4())


def _runtime(*, ok: bool, error: str | None) -> Any:
    async def run(_cid: object) -> Any:
        return SimpleNamespace(ok=ok, error=error, phase=SimpleNamespace(value="FAILED"))

    return SimpleNamespace(run=run)


def _committed_runtime(step_backend: str | None) -> Any:
    """A runtime whose committed drive left step rows naming a backend.

    ``step_backend`` is the word each ``EXECUTION_COMPLETED`` row's
    ``resource_usage`` names — the #87 fact that decides the rollup label
    (``dryrun`` for the dry-run backend, anything else for real execution).
    ``None`` means the lineage has no step rows at all.
    """

    async def run(_cid: object) -> Any:
        return SimpleNamespace(ok=True, error=None, phase=TaskPhase.COMMITTED)

    async def read_correlation(_cid: object) -> list[Any]:
        if step_backend is None:
            return []
        return [
            SimpleNamespace(
                event_type=SimpleNamespace(value="EXECUTION_COMPLETED"),
                payload={"resource_usage": {"backend": step_backend}},
            )
        ]

    return SimpleNamespace(
        run=run, ledger=SimpleNamespace(read_correlation=read_correlation)
    )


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


class TestDriveRollupEcho:
    """#87: the drive echo carries the run-level rollup beside the phase.

    The loop derives the suffix from the lineage's own step rows (the
    same derivation the CLI's task doors print) before the reaper clears
    the slot, so a dry-run run cannot read as real execution in the TUI's
    run summary either.
    """

    async def test_a_dry_run_drive_echoes_the_rollup_word(self) -> None:
        rt = _committed_runtime(step_backend="dryrun")
        result = CommandResult(CommandKind.DRIVE, {"correlation_id": CID})
        slot = _DriveSlot()
        await _execute(rt, result, slot)
        await slot.task
        suffix = await _drive_rollup_suffix(rt, slot)
        reaped = _reap_drive(slot, suffix=suffix)
        assert reaped is not None
        assert reaped.text == f"ran {CID} -> COMMITTED (dry-run)"

    async def test_a_plain_committed_drive_echoes_no_suffix(self) -> None:
        rt = _committed_runtime(step_backend="subprocess")
        result = CommandResult(CommandKind.DRIVE, {"correlation_id": CID})
        slot = _DriveSlot()
        await _execute(rt, result, slot)
        await slot.task
        suffix = await _drive_rollup_suffix(rt, slot)
        reaped = _reap_drive(slot, suffix=suffix)
        assert reaped is not None
        assert reaped.text == f"ran {CID} -> COMMITTED"
        assert "(" not in reaped.text

    async def test_a_lineage_without_step_rows_appends_nothing(self) -> None:
        rt = _committed_runtime(step_backend=None)
        result = CommandResult(CommandKind.DRIVE, {"correlation_id": CID})
        slot = _DriveSlot()
        await _execute(rt, result, slot)
        await slot.task
        suffix = await _drive_rollup_suffix(rt, slot)
        assert suffix == ""
        reaped = _reap_drive(slot, suffix=suffix)
        assert reaped is not None
        assert reaped.text == f"ran {CID} -> COMMITTED"

    async def test_a_ledger_read_that_fails_appends_nothing(self) -> None:
        async def run(_cid: object) -> Any:
            return SimpleNamespace(ok=True, error=None, phase=TaskPhase.COMMITTED)

        async def read_correlation(_cid: object) -> list[Any]:
            raise RuntimeError("ledger read refused")

        rt = SimpleNamespace(
            run=run, ledger=SimpleNamespace(read_correlation=read_correlation)
        )
        result = CommandResult(CommandKind.DRIVE, {"correlation_id": CID})
        slot = _DriveSlot()
        await _execute(rt, result, slot)
        await slot.task
        assert await _drive_rollup_suffix(rt, slot) == ""
        reaped = _reap_drive(slot, suffix=await _drive_rollup_suffix(rt, slot))
        assert reaped is not None
        assert reaped.text == f"ran {CID} -> COMMITTED"
