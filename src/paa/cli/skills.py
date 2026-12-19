"""``paa skills`` — the chat extension surface's operator door (SPEC 2 §8, C8.4).

The verbs follow the flow :mod:`paa.chat.extensions` owns — discover,
install through the five gates, activate — plus the two reads an operator
needs to aim them:

* ``paa skills install <source-dir>`` — install every skill a
  Claw-Hub/OpenClaw-shaped directory offers (``--name`` picks one);
  ``--personal`` reads ``PAA_HOME/skills/personal`` instead of a path.
  Local skill directories are unsigned, so the signature gate refuses
  without ``--allow-unverified`` — the opt-in is the operator's word,
  never this command's default. A skill that declares ``env_allowlist``
  secrets likewise refuses without ``--allow-secrets``.
* ``paa skills list`` — the capability catalogue a chat turn would see
  (policy-filtered, so a mode-refused capability never reads "live"),
  plus the marketplace's installed-package rows.
* ``paa skills activate <name>`` — (re-)activate an installed skill.
* ``paa skills mcp -- <command>`` — expose a self-hosted MCP server's
  tools as chat capabilities through the sandboxed adapter;
  ``--url`` switches to the streamable-HTTP transport, with
  ``--bearer-secret`` naming (by name, never value) its credential.
* ``paa skills import-harness [<dir>]`` — copy skills and commands from
  a Claude Code / opencode layout into ``PAA_HOME`` (defaults to
  scanning ``~/.claude`` and ``~/.config/opencode``). Importing stages
  files; it never activates — the five-gate installer still runs.

Every command runs a real runtime and leaves its EXTENSION_* rows in the
ledger: the CLI is the operator's hand on the same flow the chat service
serves, not a side door around it.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import rich.markup
import typer
from rich.console import Console
from rich.table import Table

if TYPE_CHECKING:
    from paa.chat.extensions import ChatExtensionSurface
    from paa.runtime import Runtime

__all__ = ["app"]

console = Console()

app = typer.Typer(
    name="skills",
    help="The chat extension surface: install, list and activate capabilities.",
    no_args_is_help=True,
)


def _surface(runtime: Runtime, *, allow_unverified: bool) -> ChatExtensionSurface:
    """The extension surface over a built runtime.

    The operator decisions the surface cannot make itself are made here,
    from this command's flags: the unsigned-install opt-in and the AST
    scanner. The sandbox, the permission mode and ``PAA_HOME`` come from
    the runtime, the same as every other surface that executes code.
    """
    from paa.chat.extensions import ChatExtensionSurface
    from paa.validation.ast_scanner import AstSecurityScanner

    return ChatExtensionSurface(
        ledger=runtime.ledger,
        db=runtime.db,
        home=runtime.settings.home,
        sandbox=runtime.sandbox,
        scanner=AstSecurityScanner(),
        permission_mode=runtime.settings.policy.mode,
        allow_unverified=allow_unverified,
    )


async def _build_runtime() -> Runtime:
    from paa.runtime import Runtime

    return await Runtime.build()


@app.command("install")
def install(
    source: str | None = typer.Argument(
        None,
        help="A Claw-Hub/OpenClaw-shaped source directory: a hub of skill "
        "subdirectories or one skill directory (the layout 'claw pull' produces).",
    ),
    name: str | None = typer.Option(
        None, "--name", help="Install only the skill with this name."
    ),
    personal: bool = typer.Option(
        False,
        "--personal",
        help="Read the personal skills dir (PAA_HOME/skills/personal) instead of a path.",
    ),
    allow_unverified: bool = typer.Option(
        False,
        "--allow-unverified",
        help="Local skill directories are unsigned; this opt-in is what the "
        "signature gate needs. The other four gates still run.",
    ),
    allow_secrets: bool = typer.Option(
        False,
        "--allow-secrets",
        help="A skill that declares env_allowlist secrets refuses without this "
        "opt-in; the names it may read are the operator's word, never a default.",
    ),
    no_activate: bool = typer.Option(
        False, "--no-activate", help="Install without activating (activate later by name)."
    ),
) -> None:
    """Install skills through the five-gate installer, then activate them."""
    from paa.core.errors import PaaError

    if source is None and not personal:
        console.print(
            "[red]a source is required:[/red] a directory path, or --personal for "
            "the personal skills dir."
        )
        raise typer.Exit(2)
    if source is not None and personal:
        console.print(
            f"[red]--personal cannot take a source path: "
            f"{rich.markup.escape(source)}[/red] — the personal skills dir is "
            "read instead of the named path; drop one of the two."
        )
        raise typer.Exit(2)

    async def _run() -> None:
        runtime = await _build_runtime()
        try:
            surface = _surface(runtime, allow_unverified=allow_unverified)
            discovered = await surface.discover(
                source if not personal else None, personal=personal
            )
            if name is not None:
                discovered = [s for s in discovered if s.contract.skill_name == name]
                if not discovered:
                    # Escaped like every skill-derived line here: the name is
                    # operator input, rich reads brackets as markup, and a
                    # ``[/...]``-shaped name would replace the refusal with a
                    # MarkupError crash.
                    console.print(
                        f"[red]no skill named "
                        f"{rich.markup.escape(repr(name))} in that source[/red]"
                    )
                    raise typer.Exit(1)
            if not discovered:
                where = (
                    "the personal skills dir"
                    if personal
                    else rich.markup.escape(repr(source))
                )
                console.print(f"[dim]no skills discovered in {where}[/dim]")
                return
            for skill in discovered:
                report = await surface.install(
                    skill, activate=not no_activate, allow_secrets=allow_secrets
                )
                if report.installed:
                    gate_names = [gate.value for gate in report.install.passed_gates]
                    gate_names += [
                        f"{gate.value} (n/a)" for gate, _ in report.install.na_gates
                    ]
                    gates = ", ".join(gate_names)
                    activation = report.activation
                    pipeline_note = (
                        f" — coding loop: {rich.markup.escape(activation.pipeline)}"
                        if activation is not None and activation.pipeline
                        else ""
                    )
                    console.print(
                        f"[green]installed[/green] "
                        f"{rich.markup.escape(report.skill_name)} "
                        f"(gates: {gates}){pipeline_note}"
                    )
                    staged = surface.staged_dir(report.skill_name, skill.contract.version)
                    console.print(
                        f"  staged at {rich.markup.escape(str(staged))}"
                    )
                else:
                    gate = (
                        report.install.refused_at.value
                        if report.install.refused_at is not None
                        else "unknown"
                    )
                    console.print(
                        f"[red]refused[/red] "
                        f"{rich.markup.escape(report.skill_name)} at the {gate} gate: "
                        f"{rich.markup.escape(str(report.install.reason))}"
                    )
                    raise typer.Exit(1)
        except PaaError as exc:
            console.print(f"[red]{rich.markup.escape(str(exc))}[/red]")
            raise typer.Exit(1) from exc
        finally:
            await runtime.close()

    asyncio.run(_run())


@app.command("list")
def list_skills() -> None:
    """Show the capability catalogue a chat turn sees, and installed packages."""
    from paa.chat.extensions import render_capability_lines

    async def _run() -> None:
        runtime = await _build_runtime()
        try:
            surface = _surface(runtime, allow_unverified=False)
            contracts = await surface.capability_catalogue()
            lines = render_capability_lines(contracts)
            table = Table(
                "capability",
                title=f"chat capability catalogue ({len(lines)} live, "
                f"policy-filtered)",
            )
            for line in lines:
                table.add_row(line)
            console.print(table)

            rows = await runtime.db.fetch_all(
                "SELECT package_name, version, kind, publisher, signature_state "
                "FROM marketplace_packages ORDER BY package_name"
            )
            if rows:
                packages = Table(
                    "package",
                    "version",
                    "kind",
                    "publisher",
                    "signature",
                    title="installed packages (the five-gate record)",
                )
                for row in rows:
                    packages.add_row(
                        str(row["package_name"]),
                        str(row["version"]),
                        str(row["kind"]),
                        str(row["publisher"]),
                        str(row["signature_state"]),
                    )
                console.print(packages)
        finally:
            await runtime.close()

    asyncio.run(_run())


@app.command("activate")
def activate(
    skill_name: str = typer.Argument(..., help="The installed skill to activate."),
    allow_secrets: bool = typer.Option(
        False,
        "--allow-secrets",
        help="A skill that declares env_allowlist secrets refuses without this "
        "opt-in; the names it may read are the operator's word, never a default.",
    ),
) -> None:
    """(Re-)activate an installed skill as a chat capability."""
    from paa.core.errors import PaaError

    async def _run() -> None:
        runtime = await _build_runtime()
        try:
            surface = _surface(runtime, allow_unverified=False)
            try:
                activation = await surface.activate(skill_name, allow_secrets=allow_secrets)
            except PaaError as exc:
                console.print(f"[red]{rich.markup.escape(str(exc))}[/red]")
                raise typer.Exit(1) from exc
            pipeline_note = (
                f" — coding loop: {activation.pipeline}" if activation.pipeline else ""
            )
            console.print(
                f"[green]activated[/green] {activation.skill_name} "
                f"v{activation.version} ({activation.provider}){pipeline_note}"
            )
        finally:
            await runtime.close()

    asyncio.run(_run())


@app.command("mcp")
def mcp(
    server_command: list[str] = typer.Argument(
        None,
        help="The MCP server argv, after '--' (stdio transport).",
    ),
    url: str | None = typer.Option(
        None,
        "--url",
        help="Streamable-HTTP endpoint instead of a stdio command (https, or "
        "plain http for loopback hosts only).",
    ),
    bearer_secret: str | None = typer.Option(
        None,
        "--bearer-secret",
        help="The NAME of the bearer credential the HTTP server resolves "
        "through the secret broker at invoke time — never the value itself.",
    ),
) -> None:
    """Expose a self-hosted MCP server's tools as chat capabilities."""
    from paa.core.errors import PaaError

    if url is None and not server_command:
        console.print("[red]an MCP server is required:[/red] a command after '--', or --url")
        raise typer.Exit(2)
    if url is not None and server_command:
        console.print(
            "[red]--url cannot take a server command:[/red] the HTTP transport "
            "replaces the stdio child; drop one of the two."
        )
        raise typer.Exit(2)

    async def _run() -> None:
        runtime = await _build_runtime()
        try:
            surface = _surface(runtime, allow_unverified=False)
            try:
                activations = await surface.install_mcp_server(
                    server_command if url is None else None,
                    url=url,
                    bearer_secret=bearer_secret,
                )
            except PaaError as exc:
                console.print(f"[red]{rich.markup.escape(str(exc))}[/red]")
                raise typer.Exit(1) from exc
            for activation in activations:
                console.print(
                    f"[green]activated[/green] {activation.skill_name} "
                    f"v{activation.version} (mcp_server)"
                )
            if not activations:
                console.print(
                    "[dim]no granted tools: the server exposed none the active "
                    "policy allows[/dim]"
                )
        finally:
            await runtime.close()

    asyncio.run(_run())


@app.command("import-harness")
def import_harness(
    source: str | None = typer.Argument(
        None,
        help="The harness directory to scan (Claude Code / opencode layout). "
        "Defaults to ~/.claude and ~/.config/opencode, whichever exists.",
    ),
) -> None:
    """Import skills and commands from an external harness's directories.

    Skills land in PAA_HOME/skills/personal and commands in
    PAA_HOME/commands, byte-identical, never overwriting anything that
    differs. Importing is *staging*, not activation: an imported skill
    still passes the five-gate installer before any chat turn runs it.
    """
    from pathlib import Path

    from paa.core.errors import PaaError
    from paa.skills.importer import ImportReport, import_harness_assets

    def _default_sources() -> list[Path]:
        candidates = [Path.home() / ".claude", Path.home() / ".config" / "opencode"]
        return [c for c in candidates if c.exists()]

    sources = [Path(source)] if source is not None else _default_sources()
    if source is None and not sources:
        console.print(
            "[red]no harness directory found:[/red] pass a source directory, "
            "or create ~/.claude or ~/.config/opencode."
        )
        raise typer.Exit(2)

    async def _run() -> None:
        runtime = await _build_runtime()
        try:
            home = runtime.settings.home
            report = ImportReport()
            for candidate in sources:
                report += import_harness_assets(
                    candidate,
                    personal_dir=home / "skills" / "personal",
                    commands_dir=home / "commands",
                )
            console.print(
                f"[green]imported[/green] {report.copied_skills} skill(s) to "
                f"{rich.markup.escape(str(home / 'skills' / 'personal'))}, "
                f"{report.copied_commands} command(s) to "
                f"{rich.markup.escape(str(home / 'commands'))}"
            )
            for line in report.skipped:
                console.print(f"[dim]skipped: {rich.markup.escape(line)}[/dim]")
            for line in report.warnings:
                console.print(f"[yellow]warning: {rich.markup.escape(line)}[/yellow]")
            console.print(
                "[dim]imported skills still pass the five-gate installer "
                "(paa skills install --personal) before a chat turn runs them[/dim]"
            )
        except PaaError as exc:
            console.print(f"[red]{rich.markup.escape(str(exc))}[/red]")
            raise typer.Exit(1) from exc
        finally:
            await runtime.close()

    asyncio.run(_run())
