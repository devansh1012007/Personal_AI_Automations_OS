"""``paa chat`` — the chat surface sub-app (SPEC 2 §3.1 C4.4).

``paa chat`` opens the Textual TUI; ``paa chat --plain`` runs the terminal-only
fallback loop. The two are the same product on the same substrate — same
:class:`~paa.chat.service.ChatService`, same ledger contract, same memory —
and this module is the seam that picks the front-end:

* The TUI lives behind a lazy import **and** an installed-module probe, because
  Textual is the ``[tui]`` extra, not a core dependency: without it the command
  says what to install (or to run ``--plain``) instead of dying with an
  ``ImportError`` traceback. The refusal's bracketed literals are escaped
  before they reach the console — rich would otherwise read ``[tui]`` as a
  markup tag and swallow it, rendering the hint as ``pip install 'paa'``
  (issue #58) — and the hint names the container fix (rebuild the image; the
  project's images carry the extra) because a pip install there is ephemeral.
* ``--plain`` never imports :mod:`paa.tui.chat.app` at all
  (:mod:`paa.tui.chat.plain` is deliberately Textual-free), so the fallback
  works on a bare ``pip install paa``.
* ``--session``/``--resume`` name a session lineage by id; resume is the
  substrate's native re-read, so both spellings are aliases of one option.
  ``--name <text>`` (#62) gives the session a display name — the fresh
  lineage's first one, or a rename of the resumed one — as one bounded
  ``CHAT_SESSION_NAMED`` row on the session's own lineage.
* ``--model`` names a registry row for the turn model; ``echo`` (the default)
  is offline and deterministic, so a chat demo needs no network and no key.
* ``--theme`` names a palette the chat app renders through (W9B-4, polish
  roadmap §2): one of the builtins (``default``, ``high-contrast``, ``light``,
  ``dracula``, ``paper``, ``solarized-dark``)
  or a ``PAA_HOME/themes/<name>.toml`` override. The name is resolved to
  :class:`paa.tui.theme.Theme` **before the runtime is built** — a theme typo
  costs a lookup, not a boot (the ``--session`` rule) — and the loaded theme
  is data, so the resolution works without the ``[tui]`` extra too. The plain
  loop refuses the flag rather than silently ignoring it: it has no palette
  to pick (plain text, one dim rail), and an accepted-but-ignored flag is a
  quiet lie.
* ``--console`` opens the app on the Loop Console screen (C8.5) — loop
  management first (registry panel, install/fork through the gates,
  conformance), with Esc climbing back to the conversation. It is a TUI
  screen, so it refuses the ``--plain`` combination rather than silently
  opening a surface the plain loop does not have.
* ``--workspace`` (issue #64) is the tool door's opt-in: a path bound as the
  jailed tree for the coder work catalogue (file read/edit, shell, git),
  offered to the agent only when the flag is given. ``--mode`` names the
  coder policy's own mode for that door (``ask`` | ``accept_edits`` |
  ``plan``) and requires ``--workspace``; the runtime-wide policy mode is
  untouched. ASK confirmations are answered interactively on both surfaces
  (the TUI's modal, the plain loop's y/N read) — a headless host never
  sees one, because the door denies by default.

The module-level ``app`` is the standard typer sub-app export, wired into the
root CLI by the orchestrator (see ``paa.cli.main``).
"""

from __future__ import annotations

import asyncio
import importlib.util
import logging
import os
import uuid
from logging.handlers import RotatingFileHandler
from typing import TYPE_CHECKING, Final

import typer
from rich.console import Console
from rich.markup import escape

if TYPE_CHECKING:
    from pathlib import Path

    from paa.config import Settings
    from paa.tui.theme import Theme

__all__ = ["app"]

console = Console()

#: Rotation bounds for the TUI's runtime log (INV-10 F-4): the redirect was
#: a plain append-open, so a long-lived chat session grew ``runtime.log``
#: without bound. v1 ships fixed constants rather than knobs — the
#: ``RetentionSettings`` knobs the retention work documented as "no knob
#: in v1" belong to the config owner — but the bound itself must not wait
#: on them: 10 MB per file, five files, a 60 MB ceiling in total.
_RUNTIME_LOG_MAX_BYTES: Final[int] = 10 * 1024 * 1024
_RUNTIME_LOG_BACKUP_COUNT: Final[int] = 5


class _RotatingRuntimeLog:
    """A file-like facade over a :class:`RotatingFileHandler` (INV-10 F-4).

    Both halves of the logging stack need a *stream* — structlog's
    ``PrintLoggerFactory(file=...)`` and stdlib's ``StreamHandler(stream=...)``
    — while size-based rotation is a ``logging.Handler`` behaviour. This
    facade gives both halves the one object: every ``write`` routes through
    the handler's ``handle`` (rollover check included), so the file the TUI's
    F12 drawer reads is always the current log and the older ones roll to
    ``runtime.log.1`` .. ``runtime.log.N``, capped at the backup count. The
    handler's terminator is emptied — the writers being adapted already
    supply their own newlines (structlog's renderer output and stdlib's
    ``StreamHandler`` terminator), and a second one would double-space the
    file — so bytes pass through exactly as written.
    """

    def __init__(self, path: Path, *, max_bytes: int, backup_count: int) -> None:
        self._handler = RotatingFileHandler(
            path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8"
        )
        self._handler.setFormatter(logging.Formatter("%(message)s"))
        self._handler.terminator = ""

    def write(self, text: str) -> int:
        record = logging.LogRecord(
            name="paa.cli.chat",
            level=logging.INFO,
            pathname=__file__,
            lineno=0,
            msg=text,
            args=None,
            exc_info=None,
        )
        self._handler.handle(record)
        return len(text)

    def flush(self) -> None:
        self._handler.flush()

    def isatty(self) -> bool:
        return False

    def close(self) -> None:
        self._handler.close()


#: Holds the TUI's runtime-log file handle open for the process lifetime —
#: structlog writes to whatever stream it was last configured with, and a
#: handle that went out of scope would be closed by the interpreter's final
#: GC pass mid-session, turning every later log line into a raised
#: ``ValueError`` on a closed file.
_log_handle: object | None = None

app = typer.Typer(
    name="chat",
    help="Talk to the runtime with persistent memory (dashboard; --plain for terminals only).",
    invoke_without_command=True,
)


def _parse_session_id(value: str | None) -> uuid.UUID | None:
    """The operator's session id, or ``None`` to start a fresh lineage.

    A malformed id is refused before anything is built — a flag typo that
    costs a runtime build is a flag typo worth catching first (the same rule
    ``paa agent`` applies to its mutually-exclusive resume flags).
    """
    if value is None:
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        # The value is operator input, never markup: escaped so a bracketed
        # token cannot crash the refusal it is being named in (the attest
        # door's discipline: data text is printed literally or not at all).
        console.print(
            f"[red]not a session id:[/red] {escape(repr(value))} — expected a UUID "
            "(see the ids /sessions prints)"
        )
        raise typer.Exit(1) from None


def _resolved_settings(model: str | None) -> tuple[Settings, str]:
    """Process settings with the chat-model resolution applied (issue #56).

    Returns the settings *and* the source that chose the chat model. The
    documented precedence lives in :func:`paa.config.resolve_chat_model`
    (``--model`` > ``PAA_CHAT__MODEL`` > ``PAA_MODELS__LOCAL_PROVIDER`` >
    the echo default), so the attribution printed here and carried into the
    wiring cannot drift apart.

    The copy is detached from the cached settings (``get_settings`` is
    ``lru_cache``d and its return value is shared) so a one-shot command can
    carry an override without writing anything back into the cache.
    """
    from pydantic import ValidationError

    from paa.config import get_settings, resolve_chat_model

    try:
        base = get_settings()
    except ValidationError as exc:
        # A configuration error the operator caused is not a crash, and a
        # traceback for "you set PAA_API_HOST to a public address" tells
        # them less than the message the validator wrote. The root
        # callback defers exactly this refusal to the command that needs
        # the settings (main's ``_settings_or_refuse`` discipline, local
        # here because the import graph is one-way: ``main`` imports the
        # chat sub-app, never the reverse).
        detail = "; ".join(str(err.get("msg", "")) for err in exc.errors())
        console.print(f"[red]invalid configuration:[/red] {detail}")
        raise typer.Exit(1) from exc
    effective, source = resolve_chat_model(model, base.chat, base.models)
    if effective == base.chat.model:
        return base, source
    return (
        base.model_copy(
            update={"chat": base.chat.model_copy(update={"model": effective})}
        ),
        source,
    )


def _check_model(settings: Settings) -> None:
    """Resolve the chat model at wiring time, not mid-conversation.

    A typo must surface as a clean refusal here, the same way
    :func:`paa.chat.loop.build_chat_model` surfaces it to the wiring — not as
    a failed turn after the operator typed a message.
    """
    from paa.chat.loop import build_chat_model
    from paa.models.registry import UnknownProviderError

    try:
        build_chat_model(settings.chat)
    except (UnknownProviderError, ValueError) as exc:
        # Both fragments are operator-derived (the --model value, and an
        # error message that echoes it) and never markup.
        console.print(
            f"[red]unknown model {escape(repr(settings.chat.model))}[/red] — {escape(str(exc))}. "
            "Names resolve through the model registry (PAA_MODELS__*); "
            "'echo' always works offline."
        )
        raise typer.Exit(1) from exc


def resolve_theme_option(name: str | None) -> Theme:
    """The ``--theme`` door lookup, shared by ``paa chat`` and ``paa dashboard``.

    ``None`` (the flag absent) falls back to the persisted palette
    ``PAA_CHAT__THEME`` (issue #61's ``/theme save`` key) before the shipped
    default — the ``--model`` precedence shape: the flag wins over the key,
    the key wins over the default. A name resolves through
    :func:`paa.tui.theme.resolve_theme` against ``PAA_HOME`` (a per-user
    ``themes/<name>.toml`` wins over a builtin, loudly: the loaded theme's
    ``source`` names the file). A name that does not resolve — unknown, or a
    user file the loader refuses — is a named refusal (exit 1) carrying the
    loader's own message (the unknown-name one lists every selectable name),
    and it fires here, before the runtime is built, because a theme typo
    should cost a lookup, not a boot (the ``--session`` flag's own rule).

    Defined in this module (not ``paa.cli.main``) because the import graph
    is one-way: ``main`` imports the chat sub-app, never the reverse.
    """
    from paa.config import get_settings
    from paa.tui.theme import DEFAULT_THEME, ThemeError, resolve_theme

    settings = get_settings()
    if name is None:
        # The persisted key is read through the same settings shape every
        # other PAA_CHAT__* key uses — a blank value is "not persisted",
        # same as ``None``.
        name = settings.chat.theme or None
    if name is None:
        return DEFAULT_THEME
    try:
        return resolve_theme(name, home=settings.home)
    except ThemeError as exc:
        # The loader's message embeds the raw --theme value; escaped so the
        # refusal prints it literally instead of interpreting (or crashing
        # on) a bracketed token as Rich markup.
        console.print(f"[red]theme refused:[/red] {escape(exc.message)}")
        raise typer.Exit(1) from None


async def _run_tui(
    settings: Settings,
    session_id: uuid.UUID | None,
    *,
    start_on_console: bool = False,
    theme: Theme | None = None,
    model_source: str | None = None,
    workspace: Path | None = None,
    work_mode: str | None = None,
    name: str | None = None,
) -> None:
    """Build the runtime, wire the chat surface, run the Textual app.

    ``theme`` is the resolved data theme the app renders through; ``None``
    is the app's own default (the shipped palette), so the no-``--theme``
    start and the explicit ``--theme default`` start are identical.
    ``workspace``/``work_mode`` are the M3 tool door's opt-in (see the
    module docstring); ``None`` keeps chat exactly what it was.
    """
    from paa.runtime import Runtime
    from paa.tui.chat.app import ChatApp
    from paa.tui.chat.wiring import ChatWiring

    runtime = await Runtime.build(settings)
    try:
        wiring = ChatWiring.from_runtime(
            runtime,
            settings=settings.chat,
            model_source=model_source,
            workspace=workspace,
            work_mode=work_mode,
        )
        _redirect_runtime_logs_to_file(wiring.home)
        chat_app = ChatApp(
            wiring,
            session_id=session_id,
            start_on_console=start_on_console,
            theme=theme,
            name=name,
        )
        await chat_app.run_async()
    finally:
        await runtime.close()


def _redirect_runtime_logs_to_file(home: Path | None) -> None:
    """Point structlog at ``PAA_HOME/logs/runtime.log`` before the TUI starts.

    The root CLI callback sends diagnostics to stderr — the right default for
    every one-shot command. A full-screen Textual app is the one surface where
    that is wrong: the app owns the terminal, and an INFO line mid-conversation
    (``memory.signal_processed`` fires every turn) lands raw escape-less text
    into the middle of the painted screen. The file keeps the trace the F12
    drawer promises (the journal stays the chat surface's own event stream;
    this file is the substrate's) without touching the operator's terminal.
    The stream is the rotating facade (INV-10 F-4): the trace is bounded
    (``_RUNTIME_LOG_MAX_BYTES`` x backup count), not an append-only file
    that grows for as long as the daemon-lived session runs.

    Boot diagnostics printed *before* this redirect already went to stderr —
    visible, honest, and finished before the first paint. No home means no
    redirect: the app degrades to stderr rather than losing its logs.
    """
    global _log_handle
    if home is None:
        return
    from paa.observability.logging import configure_logging

    try:
        logs = home / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        _log_handle = _RotatingRuntimeLog(
            logs / "runtime.log",
            max_bytes=_RUNTIME_LOG_MAX_BYTES,
            backup_count=_RUNTIME_LOG_BACKUP_COUNT,
        )
    except OSError:
        return  # unwritable home: stderr stays, the turn must not pay for it
    configure_logging(stream=_log_handle)


@app.callback(invoke_without_command=True)
def chat(
    ctx: typer.Context,
    plain: bool = typer.Option(
        False,
        "--plain",
        help="Run the terminal-only surface (no Textual needed; same service, "
        "plain streaming, indented memory rail).",
    ),
    textual: bool = typer.Option(
        False,
        "--textual",
        help="Force the legacy Textual TUI instead of the default OpenTUI front-end.",
    ),
    session: str | None = typer.Option(
        None,
        "--session",
        "--resume",
        help="Resume a session lineage by id — the ledger is re-read; the TUI "
        "replays the transcript from the cold lake.",
    ),
    name: str | None = typer.Option(
        None,
        "--name",
        help="Name the session (#62): the fresh lineage's display name, or a "
        "rename of the resumed one. In-session, /rename and /naming do the "
        "same without a reboot.",
    ),
    model: str | None = typer.Option(
        None,
        "--model",
        help="Registry model name backing the turns. Precedence: this flag > "
        "PAA_CHAT__MODEL > PAA_MODELS__LOCAL_PROVIDER > 'echo' (offline).",
    ),
    open_console: bool = typer.Option(
        False,
        "--console",
        help="Open on the Loop Console screen (C8.5): the pipeline registry "
        "(trust, tier, version), install/activate/fork through the real "
        "gates, and the six-check conformance run. Esc returns to the chat.",
    ),
    theme: str | None = typer.Option(
        None,
        "--theme",
        help="Palette the chat app renders through — a builtin (default, "
        "high-contrast, light, dracula, paper, solarized-dark) or a "
        "PAA_HOME/themes/<name>.toml override. /theme switches it live; "
        "PAA_CHAT__THEME persists a choice. "
        "F2 still toggles the high-contrast escape hatch.",
    ),
    workspace: str | None = typer.Option(
        None,
        "--workspace",
        help="Jailed working tree for the agent's file/shell/git tools "
        "(issue #64). Opt-in: without it chat offers no work tool at all.",
    ),
    work_mode: str | None = typer.Option(
        None,
        "--mode",
        help="Coder policy mode for the --workspace tool door: ask (confirm "
        "anything risky), accept_edits (auto-allow workspace edits), plan "
        "(read-only: every mutating tool is refused). Requires --workspace.",
    ),
) -> None:
    """Open the chat surface: OpenTUI by default on TTY, --textual, or --plain."""
    if ctx.invoked_subcommand is not None:
        # The sub-app has no subcommands today; keep the door honest if one
        # is ever added — the callback must not run its setup for it.
        return

    if textual and plain:
        console.print(
            "[red]--textual and --plain cannot be combined[/red] — pick one "
            "surface (or omit both for the default OpenTUI front-end)."
        )
        raise typer.Exit(2)

    if open_console and plain:
        console.print(
            "[red]--console is a TUI screen of the chat app[/red] — the plain "
            "loop has no console. Drop --plain, or manage loops with "
            "[bold]paa skills[/bold] and [bold]paa pipeline[/bold] instead."
        )
        raise typer.Exit(2)

    if theme is not None and plain:
        console.print(
            "[red]--theme picks the palette the chat app renders through[/red] "
            "— the plain loop has no palette to pick (plain text, one dim "
            "rail). Drop --plain to select a theme, or run the plain loop "
            "as-is."
        )
        raise typer.Exit(2)

    parsed_session = _parse_session_id(session)
    settings, model_source = _resolved_settings(model)
    _check_model(settings)

    # The tool door's flag checks, before anything is built (the --theme
    # rule: a flag typo costs a check, not a boot).
    if work_mode is not None and workspace is None:
        console.print(
            "[red]--mode tunes the --workspace tool door[/red] — give a "
            "workspace to jail the tools into, or drop --mode."
        )
        raise typer.Exit(2)
    resolved_workspace: Path | None = None
    if workspace is not None:
        from paa.coder.workspace import resolve_workspace
        from paa.core.errors import PaaError

        try:
            resolved_workspace = resolve_workspace(workspace)
        except PaaError as exc:
            console.print(f"[red]invalid workspace[/red] {escape(exc.message)}")
            raise typer.Exit(1) from exc

    if plain:
        # The plain door's own refusal arm (issue #127): run_plain_session
        # builds the runtime inside the loop thread and re-raises substrate
        # failures out here, so the same tuple the TUI door uses applies —
        # a boot failure is a refusal on both surfaces.
        from pydantic import ValidationError

        from paa.core.errors import PaaError
        from paa.observability.logging import quiet_for_conversation
        from paa.tui.chat.plain import run_plain_session

        # Same rule as the CLI callback: under pytest the suite owns logging.
        if "PYTEST_CURRENT_TEST" not in os.environ:
            quiet_for_conversation(settings)

        try:
            run_plain_session(
                settings,
                session_id=parsed_session,
                model_source=model_source,
                workspace=resolved_workspace,
                work_mode=work_mode,
                name=name,
            )
        except KeyboardInterrupt:
            console.print("[dim]left paa chat[/dim]")
        except (
            PaaError,
            ConnectionError,
            TimeoutError,
            RuntimeError,
            ValidationError,
        ) as exc:
            console.print(f"[red]chat failed to start:[/red] {exc}")
            raise typer.Exit(1) from exc
        return

    import sys

    is_interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if is_interactive and not textual and not open_console:
        from paa.tui.opentui_launcher import is_opentui_available

        opentui_ok, opentui_reason = is_opentui_available()
        if opentui_ok:
            from pydantic import ValidationError

            from paa.core.errors import PaaError

            try:
                exit_code = asyncio.run(
                    _run_opentui(
                        settings,
                        parsed_session,
                        model=settings.chat.model,
                    )
                )
            except KeyboardInterrupt:  # pragma: no cover — the TUI handles Ctrl+C itself
                console.print("[dim]left paa chat[/dim]")
                return
            except (
                PaaError,
                ConnectionError,
                TimeoutError,
                RuntimeError,
                ValidationError,
            ) as exc:
                console.print(f"[red]chat failed to start:[/red] {exc}")
                raise typer.Exit(1) from exc
            if exit_code != 0:
                raise typer.Exit(exit_code)
            return

        detail = opentui_reason or "unavailable"
        if importlib.util.find_spec("textual") is not None:
            console.print(
                f"[dim]OpenTUI unavailable ({escape(detail)}); falling back to Textual.[/dim]"
            )
        else:
            console.print(
                f"[dim]OpenTUI unavailable ({escape(detail)}); falling back to --plain.[/dim]"
            )
            from pydantic import ValidationError

            from paa.core.errors import PaaError
            from paa.observability.logging import quiet_for_conversation
            from paa.tui.chat.plain import run_plain_session

            if "PYTEST_CURRENT_TEST" not in os.environ:
                quiet_for_conversation(settings)

            try:
                run_plain_session(
                    settings,
                    session_id=parsed_session,
                    model_source=model_source,
                    workspace=resolved_workspace,
                    work_mode=work_mode,
                    name=name,
                )
            except KeyboardInterrupt:
                console.print("[dim]left paa chat[/dim]")
            except (
                PaaError,
                ConnectionError,
                TimeoutError,
                RuntimeError,
                ValidationError,
            ) as exc:
                console.print(f"[red]chat failed to start:[/red] {exc}")
                raise typer.Exit(1) from exc
            return

    # The theme resolves on the TUI path only, after the plain early-return
    # (the plain loop has no palette — the combination already refused above;
    # resolving here would also make a plain start pay the ledger import
    # chain for nothing, the import budget test_chat_startup pins) and
    # before the Textual probe and the runtime build: it is pure data, the
    # cheapest refusal left on the path, and a typo must not wait for a
    # boot to surface.
    selected_theme = resolve_theme_option(theme)

    if importlib.util.find_spec("textual") is None:
        # The extra's name is data, not markup: rich reads ``[tui]`` as a tag
        # and swallows it, which rendered this hint as ``pip install 'paa'``
        # — a command that installs nothing the hint promised (issue #58).
        # The doctor's Textual row escapes the same literal
        # (``src/paa/cli/main.py:1083-1100``). The hint also has to be honest
        # in a container, where a pip install is ephemeral: the project's
        # images carry the extra, so the fix there is a rebuild, and
        # ``--plain`` needs no extra at all.
        install = "pip install 'paa[tui]'"
        console.print(
            f"[red]the chat TUI needs Textual[/red] — install the {escape('[tui]')} extra: "
            f"{escape(install)} on a host. In a container, rebuild the image (the "
            "project's images carry the extra) or run "
            "[bold]paa chat --plain[/bold] for the terminal-only surface, which "
            "needs nothing extra."
        )
        raise typer.Exit(1)

    from pydantic import ValidationError

    from paa.core.errors import PaaError

    try:
        asyncio.run(
            _run_tui(
                settings,
                parsed_session,
                start_on_console=open_console,
                theme=selected_theme,
                model_source=model_source,
                workspace=resolved_workspace,
                work_mode=work_mode,
                name=name,
            )
        )
    except KeyboardInterrupt:  # pragma: no cover — the TUI handles Ctrl+C itself
        console.print("[dim]left paa chat[/dim]")
    except (
        PaaError,
        ConnectionError,
        TimeoutError,
        RuntimeError,
        ValidationError,
    ) as exc:
        # The surfaces' no-traceback contract, the acp door's tuple: a
        # startup substrate failure (runtime build, wiring, app mount) is
        # a refusal, not a crash report. The TUI's own turn loop handles
        # its errors in place; this arm is the boot path. The settings
        # validator's class is here for the mid-boot revalidation case —
        # a config error is a config error wherever it surfaces.
        console.print(f"[red]chat failed to start:[/red] {exc}")
        raise typer.Exit(1) from exc


async def _run_opentui(
    settings: Settings,
    session_id: uuid.UUID | None,
    *,
    model: str | None = None,
) -> int:
    """Build the runtime and run the Bun/OpenTUI front-end supervisor."""
    from paa.runtime import Runtime
    from paa.tui.opentui_launcher import launch_opentui_chat

    runtime = await Runtime.build(settings)
    try:
        return await asyncio.to_thread(
            launch_opentui_chat,
            runtime,
            session_id=str(session_id) if session_id is not None else None,
            model=model,
        )
    finally:
        await runtime.close()
