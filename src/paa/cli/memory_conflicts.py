"""Operator commands for inspecting and resolving quarantined memory conflicts."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

import typer
from rich.table import Table
from rich.text import Text

if TYPE_CHECKING:
    from paa.runtime import Runtime

app = typer.Typer(
    name="conflicts",
    help="Inspect unresolved memory contradictions and record a human tie-break.",
)

_CHOICES = ("incumbent", "challenger", "both", "neither")


def _run_runtime(callback: Callable[[Runtime], Awaitable[None]]) -> None:
    """Build and close the same Runtime used by every other memory command."""
    from paa.cli.main import _run, _run_with_runtime

    _run(_run_with_runtime(callback))


@app.command("list")
def list_conflicts(
    limit: int = typer.Option(
        100, "--limit", min=1, max=500, help="Maximum unresolved conflicts to show."
    ),
) -> None:
    """List unresolved contradictions, oldest first, with their full IDs."""

    async def _do(rt: Runtime) -> None:
        from paa.cli.main import console
        from paa.memory.contradiction import ContradictionDetector
        from paa.storage.relational.database import loads

        rows = await ContradictionDetector(rt.db).open_conflicts(limit=limit)
        if not rows:
            console.print("[dim]no unresolved conflicts[/dim]")
            return

        table = Table(
            "buffer ID",
            "entity ID",
            "predicate",
            "score",
            "challenger value",
            "detected at",
            title="unresolved memory conflicts",
        )
        for row in rows:
            challenger = loads(row.get("challenger_fact"), {}) or {}
            score_value = row.get("conflict_score")
            score = (
                f"{float(score_value):.3f}"
                if isinstance(score_value, (int, float))
                else "invalid"
            )
            table.add_row(
                Text(str(row.get("id") or "")),
                Text(str(row.get("entity_id") or "")),
                Text(str(row.get("predicate") or "")),
                score,
                Text(str(challenger.get("object_value") or "<missing>")),
                Text(str(row.get("detected_at") or "")),
            )
        console.print(table)
        console.print("Full conflict IDs (copy one for resolve):", markup=False)
        for row in rows:
            console.print(str(row.get("id") or ""), markup=False)

    _run_runtime(_do)


@app.command("resolve")
def resolve_conflict(
    buffer_id: str = typer.Argument(
        ..., help="Full conflict buffer ID returned by list."
    ),
    choice: str = typer.Argument(
        ..., help="Human decision: incumbent, challenger, both, or neither."
    ),
    restore_confidence: float = typer.Option(
        0.9,
        "--restore-confidence",
        min=0.0,
        max=1.0,
        help="Fallback confidence for legacy conflict snapshots without C0.",
    ),
) -> None:
    """Apply and record a human tie-break for one unresolved conflict."""
    normalized_choice = choice.strip().lower()
    if normalized_choice not in _CHOICES:
        from paa.cli.main import console

        console.print(
            "invalid choice; expected one of: " + ", ".join(_CHOICES),
            style="red",
            markup=False,
        )
        raise typer.Exit(2)

    async def _do(rt: Runtime) -> None:
        from paa.cli.main import console
        from paa.memory.contradiction import ContradictionDetector

        detector = ContradictionDetector(rt.db)
        try:
            await detector.resolve(
                buffer_id,
                normalized_choice,
                restore_confidence=restore_confidence,
            )
        except KeyError:
            console.print(
                f"no unresolved conflict with ID {buffer_id!r}",
                style="red",
                markup=False,
            )
            raise typer.Exit(1) from None
        console.print(
            f"resolved conflict {buffer_id} with choice {normalized_choice}",
            markup=False,
        )

    _run_runtime(_do)
