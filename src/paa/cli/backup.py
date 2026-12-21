"""``paa backup`` — the portability doors over one format (spec §6.1, INV-09).

Three verbs over one directory format, ``paa-backup/1``:

``paa backup export <dir>``
    Writes the portable set from this install: manifest + per-table
    full-row JSONL + blobs + user-data file trees, cut at a
    page-consistent SQLite snapshot boundary. Secrets never travel (the
    attest key, broker credentials, the API token, ``.env`` are
    excluded by path; secret-shaped *rows* refuse the export at the
    source). D-005 rulings are binding scope: telemetry and queue state
    are excluded as derived/machine-local, and a Postgres-backed store
    refuses fail-closed (v1 is SQLite-first — an honest error naming the
    scope, not a backup that pretends to a snapshot it cannot make).
``paa backup import <dir>``
    Restores a set into an *empty* install, idempotently at every
    durable boundary — an interrupted import re-runs and converges,
    with no duplicate effects (fault class 10's whole contract).
``paa backup verify <dir>``
    Checks a set against its own manifest offline — digests, chain
    recomputation, counts — so "a backup containing data but no way to
    verify or restore it" (spec §6.1's refusal) can never be produced
    by these doors.

Exit codes follow the tree's door contract: ``0`` success, ``1`` the
artifact failed its own verification (a tampered or rotted backup), and
``2`` a caller-input refusal (the CLI's ``refused:`` vocabulary — a
non-empty target, an unbooted home, an unsupported version).
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from paa.backup.errors import BackupRefusal, BackupVerificationError
from paa.config import get_settings

__all__ = ["backup_app"]

backup_app = typer.Typer(
    name="backup",
    help="Portable backup doors: export a paa-backup/1 set, import it into an "
    "empty install, verify it offline.",
    no_args_is_help=True,
)

console = Console()


def _refuse(prefix: str, exc: BaseException) -> None:
    """Print one named refusal and exit 2 — never a traceback."""
    console.print(f"[red]{prefix} refused:[/red] {exc}")
    raise typer.Exit(2) from exc


@backup_app.command("export")
def backup_export(
    out_dir: Path = typer.Argument(
        ..., help="Fresh directory to write the paa-backup/1 set into."
    ),
    exclude_workspaces: bool = typer.Option(
        False,
        "--exclude-workspaces",
        help="Skip the workspaces/ tree (it can be huge and host-mutated; the "
        "manifest still records the host paths the restored rows reference).",
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the summary as JSON."),
) -> None:
    """Export a portable backup set from this install.

    The ledger cut is the snapshot's max sequence_id; events appended
    after the cut are not in this backup. The set is staged and then
    published by one rename, so a refusal mid-export leaves nothing
    behind at the target.
    """

    from paa.backup.exporter import export_backup

    try:
        result = export_backup(
            get_settings(), out_dir, include_workspaces=not exclude_workspaces
        )
    except BackupVerificationError as exc:
        console.print(f"[red]backup export failed:[/red] {exc}")
        raise typer.Exit(1) from exc
    except BackupRefusal as exc:
        # Deliberately after the subclass: a verification failure of the
        # *payload* is exit 1; a caller-input refusal is exit 2.
        _refuse("backup export", exc)
    except OSError as exc:
        # An unwritable path is the caller's environment, not a runtime
        # failure: a named refusal, exit 2, nothing half-written.
        _refuse("backup export", exc)

    if as_json:
        console.print_json(
            json.dumps(
                {
                    "schema": "paa-backup/1",
                    "path": str(out_dir),
                    "boundary": result.boundary,
                    "ledger_rows": result.ledger_rows,
                    "table_rows": result.table_rows,
                    "blobs": result.blob_count,
                    "blob_bytes": result.blob_bytes,
                    "files": result.file_count,
                    "file_bytes": result.file_bytes,
                    "skipped_symlinks": result.skipped_symlinks,
                }
            )
        )
    else:
        console.print(
            f"[green]exported[/green] {result.ledger_rows} ledger row(s), "
            f"{result.blob_count} blob(s), {result.file_count} file(s) → {out_dir} "
            f"(boundary seq {result.boundary})"
        )
        if result.skipped_symlinks:
            console.print(
                f"[yellow]skipped {result.skipped_symlinks} symlink(s)[/yellow] — "
                "a backup carries the tree's own bytes, never a pointer's target"
            )


@backup_app.command("import")
def backup_import(
    backup_root: Path = typer.Argument(
        ..., help="The paa-backup/1 directory (the one with manifest.json)."
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the report as JSON."),
) -> None:
    """Restore a backup set into THIS install (which must be empty).

    Idempotent at every durable boundary: an import interrupted at any
    phase re-runs and converges with no duplicate effects. The
    verification report prints even on success — chain verdict, blob
    references, provenance and key availability are facts the operator
    needs at restore time.
    """

    async def _do() -> object:
        from paa.backup.importer import import_backup

        return await import_backup(get_settings(), backup_root)

    try:
        report = asyncio.run(_do())
    except BackupVerificationError as exc:
        console.print(f"[red]backup import failed:[/red] {exc}")
        raise typer.Exit(1) from exc
    except BackupRefusal as exc:
        _refuse("backup import", exc)

    ok = bool(getattr(report, "ok", False))
    if as_json:
        console.print_json(json.dumps(_report_payload(report)))
    else:
        colour = "green" if ok else "red"
        console.print(
            f"[{colour}]restored[{colour}] {getattr(report, 'ledger_rows', 0)} "
            f"ledger row(s), {getattr(report, 'blobs_placed', 0)} blob(s) placed, "
            f"{getattr(report, 'files_restored', 0)} file(s) → from {backup_root}"
        )
        for line in _report_lines(report):
            console.print(line)
    if not ok:
        raise typer.Exit(1)


@backup_app.command("verify")
def backup_verify(
    backup_root: Path = typer.Argument(
        ..., help="The paa-backup/1 directory to check offline."
    ),
    against_home: bool = typer.Option(
        False,
        "--against-home",
        help="Add the signing-key availability check for THIS install's home.",
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the report as JSON."),
) -> None:
    """Verify a backup set against its own manifest — no home needed.

    Every table, blob and file digest is re-hashed and the ledger chain
    is recomputed from the full-row JSONL, so a set that edited its rows
    and re-hashed its manifest still fails: the chain is recomputed from
    the payload, not trusted from the manifest.
    """

    from paa.backup.verifier import verify_backup

    try:
        report = verify_backup(
            backup_root,
            home=get_settings().home if against_home else None,
        )
    except BackupVerificationError as exc:
        console.print(f"[red]backup verify failed:[/red] {exc}")
        raise typer.Exit(1) from exc
    except BackupRefusal as exc:
        _refuse("backup verify", exc)

    if as_json:
        console.print_json(json.dumps(_report_payload(report)))
    else:
        table = Table("what", "count")
        table.add_row("ledger boundary (max seq)", str(report.boundary))
        for name, rows in sorted(report.table_rows.items()):
            table.add_row(f"table {name}", str(rows))
        table.add_row("blobs verified", str(report.blobs_verified))
        table.add_row("files verified", str(report.files_verified))
        console.print(table)
        for line in _report_lines(report):
            console.print(line)

    if not report.ok:
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# Report rendering — shared by import and verify
# ---------------------------------------------------------------------------


def _report_payload(report: object) -> dict[str, object]:
    """The machine-readable form of either report object."""
    return {
        "path": str(getattr(report, "root", getattr(report, "backup_root", ""))),
        "boundary": getattr(report, "boundary", None),
        "ok": bool(getattr(report, "ok", False)),
        "ledger_rows": getattr(report, "ledger_rows", None),
        "table_rows": getattr(report, "table_rows", {}),
        "chain_problems": getattr(report, "chain_problems", {}),
        "missing_blob_refs": getattr(report, "missing_blob_refs", []),
        "provenance_present": getattr(report, "provenance_present", []),
        "provenance_absent": getattr(report, "provenance_absent", []),
        "key_report": getattr(report, "key_report", None),
        "unknown_top_level": list(getattr(report, "unknown_top_level", ())),
        "unknown_tables": list(getattr(report, "unknown_tables", ())),
    }


def _report_lines(report: object) -> list[str]:
    """The human-readable facts either report prints, verdicts included."""
    lines: list[str] = []
    chain_problems: dict[str, list[str]] = getattr(report, "chain_problems", {})
    if chain_problems:
        lines.append("[red]chain problems:[/red]")
        for correlation, problems in list(chain_problems.items())[:10]:
            for problem in problems[:5]:
                lines.append(f"  {correlation[:12]}… {problem}")
    else:
        lines.append("[green]chain integrity: ok[/green]")
    for ref in getattr(report, "missing_blob_refs", [])[:10]:
        lines.append(f"[red]missing blob:[/red] {ref}")
    unknown_top = getattr(report, "unknown_top_level", ())
    if unknown_top:
        lines.append(
            f"[yellow]manifest fields unknown to this build (additive-only, "
            f"survived):[/yellow] {', '.join(unknown_top)}"
        )
    unknown_tables = getattr(report, "unknown_tables", ())
    if unknown_tables:
        lines.append(
            f"[yellow]tables carried but not imported (unknown to this "
            f"build):[/yellow] {', '.join(unknown_tables)}"
        )
    for path in getattr(report, "provenance_absent", [])[:10]:
        lines.append(f"[yellow]provenance absent here:[/yellow] {path}")
    key_report = getattr(report, "key_report", None)
    if key_report:
        lines.append(f"[blue]key availability:[/blue] {key_report}")
    return lines
