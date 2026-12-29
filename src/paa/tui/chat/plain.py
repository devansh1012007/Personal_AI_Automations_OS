"""``paa chat --plain`` — the no-Textual fallback loop.

SPEC 2 §3.2's chat surface, degraded on purpose: this module drives the **same**
:class:`~paa.chat.service.ChatService` the TUI drives, over the **same**
:class:`~paa.tui.chat.wiring.ChatWiring` (breaker on the model seam, signals on
the cold lake, ledger under everything), and it never imports Textual — not at
module scope, not anywhere — so ``paa chat --plain`` works with the ``[tui]``
extra not installed. The ledger cannot tell which surface drove a turn; the
differences are presentation only:

* replies stream as plain text through the terminal, no markdown render;
* only the conversation prints; per-turn diagnostics stay collapsed until
  ``/details`` asks for them (``/details full`` adds the memory rail);
* Ctrl+C follows the TUI's Esc contract, not the usual REPL one: the first
  interrupt stops the streaming turn (the service writes
  ``CHAT_TURN_CANCELLED``, shielded — this surface only has to *cancel*), and
  the REPL keeps running; Ctrl+C at the prompt or Ctrl+D leaves;
* the slash set is the subset that makes sense without screens
  (:data:`PLAIN_SLASH_COMMANDS`); an unknown slash is a one-line error;
* the transcript is *not* replayed on resume — the plain surface says so in
  that case instead of pretending. The lineage, the cold lake and the facts
  carry everything; the TUI replays them, this loop does not.

Shape: the asyncio world runs on a dedicated loop in a daemon thread and the
REPL runs synchronously on the main thread. That split is what makes the
contract above work without touching signal handlers: ``input()`` runs on the
main thread (where :mod:`readline` editing is active), the service streams from
the loop thread while the operator's thread waits on the turn, and a Ctrl+C
raises :class:`KeyboardInterrupt` in the main thread — interrupting either the
prompt or the wait, which is exactly the two cases the contract distinguishes.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
import time
import uuid
from concurrent.futures import CancelledError as FutureCancelledError
from concurrent.futures import Future
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal, cast

from rich.console import Console

from paa import __version__
from paa.chat.loop import CHAT_CAPABILITIES, build_chat_model
from paa.chat.session import (
    NAME_SOURCE_MODEL,
    NAME_SOURCE_USER,
    SessionNotFoundError,
    bound_session_name,
)
from paa.core.errors import PaaError
from paa.memory.facts import FactRepository
from paa.models.registry import UnknownProviderError
from paa.pipelines.base import PipelineStatus
from paa.tui.chat.errors import NO_SESSION_NOTE, ErrorKind, classify, microcopy
from paa.tui.chat.journal import Journal, journal_for_home
from paa.tui.chat.render import (
    RAIL_STATEMENT_WIDTH,
    TerminalSanitizer,
    fmt_tokens,
    sanitize,
    tools_note,
    truncate_cells,
)
from paa.tui.chat.wiring import ChatWiring
from paa.tui.commands import Surface, resolve_command, slash_help_map
from paa.tui.dashboard import fmt_age

if TYPE_CHECKING:
    from collections.abc import Coroutine, Mapping

    from paa.chat.service import TurnResult
    from paa.config import Settings
    from paa.memory.facts import Fact
    from paa.runtime import Runtime

__all__ = ["PLAIN_SLASH_COMMANDS", "run_plain_session"]

#: The prompt the operator types after. Two roles, two labels — the same role
#: words the TUI's stream labels lines with.
_PROMPT: Final = "you: "

#: The assistant's streaming label, printed once per turn before the deltas.
_REPLY_LABEL: Final = "assistant: "

#: The slash set that makes sense without screens, derived from the shared
#: command table (:data:`paa.tui.commands.COMMANDS`). Each entry is dispatched
#: in :meth:`PlainChat._dispatch_slash`; anything else is a one-line error.
PLAIN_SLASH_COMMANDS: Final[dict[str, str]] = slash_help_map(Surface.PLAIN)

#: Facts shown in the plain memory rail per turn (the TUI rail's own bound).
_RAIL_FACT_LIMIT: Final[int] = 12

#: The rail's statement bound (display cells) is shared with the TUI rail:
#: :data:`paa.tui.chat.render.RAIL_STATEMENT_WIDTH`, truncated through the
#: same :func:`paa.tui.chat.render.truncate_cells` — one bound, one helper,
#: both surfaces. It used to live here as a codepoint bound next to a
#: parity comment the codepoint measurement had silently made false
#: (issue #122); the shared home is what keeps the claim true.

#: readline history bound, when the platform provides readline.
_HISTORY_LINES: Final[int] = 500

#: Where the plain surface's readline history lives — under PAA_HOME, as
#: terminal comfort state rather than substrate state. The cold lake keeps
#: the transcript verbatim already, so this file adds no data class, but it
#: is plaintext, un-rotated and un-attested: it exists so the next run's ↑
#: recalls what this run typed, and nothing else.
_HISTORY_FILE: Final = "chat_history"

#: Silence a provider call may own before the reply line says it is waiting:
#: a first delta inside the window (the offline echo, a warm provider) keeps
#: the line clean; past it, the wait is owned on the same line (issue #53).
_THINKING_AFTER_SECONDS: Final[float] = 0.3

#: The one-shot prefix written before the first delta when the call ran long.
_THINKING_PREFIX: Final = "thinking… "


def _prime_readline(home: Path | None) -> None:
    """Enable readline line-editing for ``input()`` when the platform has it.
    Importing :mod:`readline` is what wires the GNU hooks into ``input()`` —
    there is nothing to call for the editing itself; the calls here bound the
    history so a long session cannot eat memory and bind Tab to the plain
    slash set's completer.

    With a home, the previous run's history file (``_HISTORY_FILE``) is
    folded in at boot so ↑ recalls across runs, not just within one; a
    missing file is simply a first run. The exit-side counterpart is
    :func:`_write_history`, called from :meth:`PlainChat.run`'s finally.
    """
    try:
        import readline
    except ImportError:  # pragma: no cover — platform-specific
        return
    with contextlib.suppress(Exception):
        readline.set_history_length(_HISTORY_LINES)
        readline.set_completer(_slash_completer)
        readline.parse_and_bind("tab: complete")
    if home is not None and (home / _HISTORY_FILE).is_file():
        # A history file that predates the length cap or grew past it loads
        # whole; the cap bounds what this run writes back out.
        with contextlib.suppress(OSError):
            readline.read_history_file(str(home / _HISTORY_FILE))


def _write_history(home: Path | None) -> None:
    """Persist the edited history for the next run (run()'s exit side).

    Writing the whole bounded history — never appending to the file that was
    loaded at boot — keeps a run's exit idempotent: load-then-append would
    grow the file by its own length every run. A failed write is not the
    operator's problem at exit (read-only PAA_HOME, vanished directory): the
    REPL leaves quietly either way, and the ledger keeps every turn.
    """
    if home is None:
        return
    try:
        import readline
    except ImportError:  # pragma: no cover — platform-specific
        return
    with contextlib.suppress(OSError):
        readline.write_history_file(str(home / _HISTORY_FILE))


def _slash_completer(text: str, state: int) -> str | None:
    """Tab-completion over the plain slash set, offered only after a ``/``.

    readline calls this with ``state`` counting 0, 1, 2 … until it returns
    ``None`` — the classic generator-shaped protocol. A buffer without the
    leading slash completes nothing: a message is not a command, and
    offering the slash set while the operator types prose would be noise.
    The candidates are exactly :data:`PLAIN_SLASH_COMMANDS`'s keys, so what
    Tab offers is what ``/help`` lists — one source, no drift.
    """
    if not text.startswith("/"):
        return None
    matches = sorted(name for name in PLAIN_SLASH_COMMANDS if name.startswith(text))
    return matches[state] if state < len(matches) else None


class PlainChat:
    """The ``--plain`` surface: one service, one loop thread, no Textual.

    All substrate work runs on the loop thread (:meth:`_submit`); the main
    thread only reads input, waits on futures, and prints. Every print goes
    through one of the bounded helpers, never a bare ``print`` — the same
    "no raw traceback, bounded text" rule the TUI applies.
    """

    def __init__(
        self,
        wiring: ChatWiring,
        loop: asyncio.AbstractEventLoop,
        *,
        session_id: uuid.UUID | None = None,
        journal: Journal | None = None,
        console: Console | None = None,
        name: str | None = None,
    ) -> None:
        self._wiring = wiring
        self._loop = loop
        self._session_id = session_id
        self._journal = journal if journal is not None else journal_for_home(wiring.home)
        self._console = console if console is not None else Console(markup=False)
        self._turn_fut: Future[TurnResult] | None = None
        self._turn_task: asyncio.Task[TurnResult] | None = None
        self._stop = False
        self._reply_open = False
        self._last_result: TurnResult | None = None
        # ``paa chat --plain --name`` (#62): spent in _setup_session on
        # whichever lineage the boot lands on, exactly the TUI's rule.
        self._initial_name: str | None = name
        # Display cache of the session's name and its source (#62), updated
        # at every point the lineage's name can change — setup, /new, /rename
        # and auto naming's TurnResult — so the boot header and the notes
        # never re-fold the lineage to say what they already know.
        self._session_name: str | None = None
        self._session_name_source: str | None = None

    # -- entry -------------------------------------------------------------------

    def run(self) -> None:
        """Set the session up, then serve turns until Ctrl+C / Ctrl+D / /quit."""
        self._journal.log(
            "ui.started",
            surface="plain",
            version=__version__,
            model=self._wiring.settings.model,
            policy=self._wiring.permission_mode.value,
        )
        _prime_readline(self._wiring.home)
        # The work door's ASK half (issue #64, M3): when the host bound a
        # workspace, this surface owns the confirm — a y/N read. Reading
        # ChatService.work_tools directly (issue #432) keeps the contract
        # typed rather than silently falling back to _deny_confirm on rename.
        work = self._wiring.service.work_tools
        if work is not None:
            work.bind_confirm(self._confirm_tool_call)
        try:
            try:
                self._submit(self._setup_session()).result()
            except Exception as exc:
                # Setup is substrate work (a ledger append); degrade like a
                # turn would — one line, never a traceback that ends the
                # session. The REPL stays alive so /new can retry.
                kind = classify(exc)
                self._note(microcopy(kind, exc))
                self._journal.log(
                    "chat.setup_error",
                    kind=kind.value,
                    error=f"{type(exc).__name__}: {exc}",
                )
            while not self._stop:
                try:
                    line = input(_PROMPT)
                except EOFError:  # Ctrl+D — the quiet way out
                    break
                except KeyboardInterrupt:  # Ctrl+C at the prompt — leave
                    break
                text = line.strip()
                if not text:
                    continue
                if text.startswith("/"):
                    self._dispatch_slash(text)
                else:
                    self._run_turn(text)
        finally:
            self._journal.log("ui.exit", surface="plain")
            _write_history(self._wiring.home)

    # -- loop bridge -------------------------------------------------------------

    def _submit(self, coro: Coroutine[Any, Any, Any]) -> Future[Any]:
        """Run one coroutine on the loop thread; the caller waits on the result."""
        return asyncio.run_coroutine_threadsafe(coro, self._loop)

    def _submit_degrading(self, coro: Coroutine[Any, Any, Any]) -> None:
        """Run one slash command's coroutine, degrading on substrate errors.

        Same contract as the turn path: a failed ledger fold or a failed
        memory read is classified microcopy plus one journal row — never a
        raw traceback out of ``run()``. A transient read-only ``/sessions``
        failure must not end the session.
        """
        try:
            self._submit(coro).result()
        except Exception as exc:
            kind = classify(exc)
            self._note(microcopy(kind, exc))
            self._journal.log(
                "chat.slash_error",
                kind=kind.value,
                error=f"{type(exc).__name__}: {exc}",
            )

    def _short_id(self) -> str:
        return str(self._session_id)[:8] if self._session_id else "?"

    # -- session -----------------------------------------------------------------

    async def _setup_session(self) -> None:
        """Create or resume the session (same degrade as the TUI's setup)."""
        if self._session_id is None:
            self._session_id = await _create_session(
                self._wiring.service, name=self._initial_name, mandate_ref="plain-chat"
            )
            self._session_name = self._initial_name
            self._session_name_source = (
                NAME_SOURCE_USER if self._initial_name else None
            )
            self._journal.log(
                "chat.session_created", session_id=str(self._session_id)
            )
            self._initial_name = None
            return
        try:
            record = await self._wiring.service.resume_session(self._session_id)
        except SessionNotFoundError as exc:
            # A bad --resume id must not brick the loop: say what happened,
            # start fresh — the same degrade :meth:`ChatApp.setup_session` takes.
            self._session_id = await _create_session(
                self._wiring.service, name=self._initial_name, mandate_ref="plain-chat"
            )
            self._session_name = self._initial_name
            self._session_name_source = (
                NAME_SOURCE_USER if self._initial_name else None
            )
            self._note(
                f"could not resume — {exc.message}. Started a new session instead; "
                "check the id with /sessions."
            )
            self._journal.log(
                "chat.session_created", session_id=str(self._session_id)
            )
            self._initial_name = None
            return
        self._session_name = record.name
        self._session_name_source = record.name_source
        # ``--name`` on a resumed lineage is a rename (#62): the boot was
        # handed the operator's word for a session that may already have one.
        if self._initial_name is not None:
            try:
                record = await self._wiring.service.rename_session(
                    self._session_id, self._initial_name
                )
                self._session_name = record.name
                self._session_name_source = record.name_source
            except Exception as exc:
                self._note(microcopy(classify(exc), exc))
        self._initial_name = None
        name_bit = f" — {record.name}" if record.name else ""
        self._note(
            f"resumed session {self._short_id()}{name_bit} — "
            f"{record.turns_proposed} turn(s) on the ledger; the plain surface "
            "does not replay transcripts (the cold lake keeps them verbatim)"
        )
        self._journal.log("chat.session_resumed", session_id=str(self._session_id))

    async def _new_session(self, name: str | None = None) -> None:
        """``/new`` — one lineage, one header line (the TUI's wording).

        ``name`` (#62) is the operator's word for the fresh lineage —
        ``/new planning`` — written as its first ``CHAT_SESSION_NAMED`` row.
        """
        sid = await _create_session(self._wiring.service, name=name, mandate_ref="plain-chat")
        self._session_id = sid
        self._session_name = name
        self._session_name_source = NAME_SOURCE_USER if name else None
        self._last_result = None
        self._journal.log("chat.session_created", session_id=str(sid))
        named_bit = f" named '{name}'" if name else ""
        self._note(
            f"session {str(sid)[:8]} started{named_bit} — isolated; semantic facts "
            "are global with provenance, this session's turns stay inside it"
        )

    async def _rename_session(self, argument: str) -> None:
        """``/rename`` — show this session's name, or set it (#62).

        The TUI's contract on the plain surface: bare shows the name and its
        origin; with an argument, one ``CHAT_SESSION_NAMED`` row through the
        service, source ``user``. Substrate failures degrade to microcopy
        (the ``_submit_degrading`` wrapper applies).
        """
        if self._session_id is None:
            self._note("no session yet — nothing to rename. Next: /new <name>.")
            return
        name = bound_session_name(argument)
        if not argument or not name:
            current = self._session_name or "(unnamed)"
            origin = f" set by {self._session_name_origin()}" if self._session_name else ""
            self._note(
                f"session name: {current}{origin} — set with /rename <name> "
                f"(naming mode: {self._wiring.settings.session_naming}, see /naming)"
            )
            return
        record = await self._wiring.service.rename_session(
            self._session_id, name, source=NAME_SOURCE_USER
        )
        self._session_name = record.name
        self._session_name_source = record.name_source
        self._note(
            f"session renamed to '{record.name}' — one CHAT_SESSION_NAMED row on "
            "the lineage; the ledger keeps every name it ever had"
        )
        self._journal.log("ui.session_renamed", surface="plain", name=record.name)

    def _session_name_origin(self) -> str:
        """Which side of the naming split chose the cached name (#62)."""
        if self._session_name_source == NAME_SOURCE_MODEL:
            return "the model (auto naming)"
        return "you"

    def _naming_command(self, argument: str) -> None:
        """``/naming`` — show the naming mode, or switch it (#62).

        The TUI's contract, plain surface: bare names the mode; ``manual``/
        ``auto`` rebuilds the wiring with the new mode (nothing is written
        to .env — ``PAA_CHAT__SESSION_NAMING`` is the operator's own door).
        """
        if not argument:
            current = self._wiring.settings.session_naming
            detail = (
                "the model names an unnamed session after its first turn; "
                "your rename still wins"
                if current == "auto"
                else "names come from you (/rename, /new <name>, --name)"
            )
            self._note(f"session naming: {current} — {detail}")
            return
        requested = argument.strip().lower()
        if requested not in ("manual", "auto"):
            self._note(
                f"unknown naming mode '{argument}' — manual or auto. The setting "
                "lives in PAA_CHAT__SESSION_NAMING."
            )
            return
        mode = cast(Literal["manual", "auto"], requested)
        try:
            self._wiring = self._wiring.with_naming(mode)
        except Exception as exc:
            self._note(microcopy(ErrorKind.MODEL_PERMANENT, exc))
            return
        self._note(
            f"session naming set to {mode} — applies from the next completed turn "
            "of an unnamed session; the ledger and this session's turns are "
            "unchanged."
        )
        self._journal.log("ui.naming_set", surface="plain", mode=mode)

    # -- turns -------------------------------------------------------------------

    def _run_turn(self, text: str) -> None:
        """Drive one turn from the main thread: submit, wait, print outcomes.

        Ctrl+C while waiting cancels the turn (the service records
        CHAT_TURN_CANCELLED shielded on the loop thread) and the REPL
        continues; the wait itself survives the interrupt, so the cancel is
        awaited to completion before the prompt returns.
        """
        session_id = self._session_id
        if session_id is None:
            # Why a visible refusal and not silence (issue #120): setup failed
            # at boot and nothing retried since, so every line typed here was
            # dropped forever with zero feedback — the REPL looked alive but
            # was dead. One dim note naming the recovery door + one journal
            # row; /new really is the retry (a healthy substrate recovers).
            self._note(NO_SESSION_NOTE)
            self._journal.log(
                "chat.turn_refused", surface="plain", reason="no-session"
            )
            return
        if self._turn_fut is not None and not self._turn_fut.done():
            self._note(
                "already streaming — one turn at a time. Press Ctrl+C to stop "
                "the current turn first."
            )
            return
        if self._wiring.resilient.breaker_open:
            self._note(
                "model calls are paused — 3 turns in a row failed. Next: "
                "/model echo for the offline path, or restart paa chat."
            )
            return
        self._journal.log("chat.turn_submitted", session_id=str(session_id))
        turn = self._submit(self._drive_tracked(text))
        self._turn_fut = turn
        try:
            try:
                turn.result()
                return
            except KeyboardInterrupt:
                # First interrupt during a stream: stop the turn, keep the
                # REPL. ``turn.cancel()`` only *requests* cancellation and
                # the concurrent future is already terminal, so the wait
                # below goes to the loop-thread task: the prompt returns
                # only after the service's shielded CHAT_TURN_CANCELLED
                # write has actually completed.
                turn.cancel()
                self._wait_turn_unwound()
                self._end_reply()
                self._note(microcopy(ErrorKind.CANCELLED, asyncio.CancelledError()))
                self._journal.log("chat.turn_cancelled", session_id=str(session_id))
                return
        except (FutureCancelledError, asyncio.CancelledError):
            # The future was cancelled without a KeyboardInterrupt around
            # ``turn.result()`` — the waiter just sees the cancelled future
            # raise. (The concurrent future's CancelledError is its own
            # Exception class here, distinct from asyncio's, so both are
            # named.) Cancellation is a *request*: the loop-thread task is
            # still unwinding — reaching its next await point and running
            # the service's shielded CHAT_TURN_CANCELLED write — while this
            # handler already runs. Waiting it out here (the slot is only
            # cleared in the ``finally`` below) keeps both contracts of the
            # Ctrl+C path: the prompt returns only after the ledger row
            # exists, and a new turn can be submitted only once the old one
            # has actually stopped. Same note, same ledger row.
            self._wait_turn_unwound()
            self._end_reply()
            self._note(microcopy(ErrorKind.CANCELLED, asyncio.CancelledError()))
            self._journal.log("chat.turn_cancelled", session_id=str(session_id))
            return
        except Exception as exc:
            self._end_reply()
            kind = classify(exc)
            self._note(microcopy(kind, exc))
            self._journal.log(
                "chat.turn_error",
                kind=kind.value,
                error=f"{type(exc).__name__}: {exc}",
            )
            return
        finally:
            self._turn_fut = None
            self._turn_task = None

    async def _drive_tracked(self, text: str) -> TurnResult:
        """The turn coroutine, wrapped to expose its loop-thread task.

        ``asyncio.run_coroutine_threadsafe`` hides the task behind a
        concurrent future whose ``cancel()`` returns before the underlying
        task has even begun unwinding; keeping the task here is what lets
        the Ctrl+C path wait out the unwind (the shielded ledger write).
        """
        self._turn_task = asyncio.current_task()
        return await self._drive(text)

    def _wait_turn_unwound(self, *, timeout: float = 30.0) -> None:
        """Block until the cancelled turn's task has finished unwinding.

        Waiting on the cancelled concurrent future would return at once
        (it is already CANCELLED), while the task keeps running on the loop
        thread — reaching its next await point, running the service's
        shielded cancel, and only then dying. The wait below rides a fresh
        loop-thread coroutine so the "one turn at a time" guard and the
        cancel microcopy are only reached once the ledger row exists.
        A stuck loop must not hold the prompt forever, hence the bound
        (the same 30 s the shutdown path grants ``runtime.close()``).
        """
        task = self._turn_task
        if task is None or task.done():
            return
        with contextlib.suppress(Exception):
            self._submit(self._await_unwound(task)).result(timeout=timeout)

    async def _await_unwound(self, task: asyncio.Task[TurnResult]) -> None:
        """Await ``task`` to completion on the loop thread, outcome swallowed."""
        with contextlib.suppress(BaseException):
            await task

    async def _confirm_tool_call(
        self, tool: str, args: dict[str, Any], reason: str
    ) -> bool:
        """The work door's ASK, answered by a y/N read (the plain consent).

        Runs on the loop thread — printing here is the same thread every
        turn line already prints from — but the read must not block the
        loop the turns run on, so it happens on a worker thread. The args
        line is the full non-secret rendering — shown locally only, secret
        keys masked, the ledger's TOOL_CALL rows still redacted. An
        unreadable prompt is a refusal — never a silent approval.
        """
        from paa.coder.journal import args_for_display
        from paa.tui.chat.render import sanitize_tool_args

        self._print_dim(
            f"? {tool} wants to run — {reason or 'policy asks for confirmation'}"
        )
        shown = sanitize_tool_args(args_for_display(tool, args))
        self._print_dim(f"  args (shown locally only — not stored): {shown}", highlight=False)
        self._write_raw("  allow? [y/N] ")
        try:
            answer = await asyncio.to_thread(input)
        except (EOFError, OSError):
            return False
        return answer.strip().lower() in {"y", "yes"}

    async def _drive(self, text: str) -> TurnResult:
        """The turn coroutine (loop thread): send, then print the outcome lines.

        A failed turn is *reported where it is waited on*: this coroutine
        only closes the streaming line and re-raises — the microcopy note
        and the ``chat.turn_error`` journal row are written once, by
        :meth:`_run_turn`, never twice.

        The turn's live phases (issue #57) print as dim one-line notes
        through the same :meth:`_note` every other system note takes —
        readable while the turn runs, never part of the reply text. The
        reply label is written lazily, at the first delta, so a phase note
        that lands before any reply text never strands an empty
        ``assistant: `` line.
        """
        session_id = self._session_id
        if session_id is None:
            raise PaaError("no session yet — setup has not run")
        sanitizer = TerminalSanitizer()
        started = time.monotonic()
        first_delta_seen = False

        async def sink(delta: str) -> None:
            # First delta only: the reply label lands here (lazily — see the
            # docstring), then, if the provider call outlasted
            # _THINKING_AFTER_SECONDS, the wait is owned on the reply line
            # itself — same line, no flicker; a fast model never sees the
            # prefix. Never the word "streaming": until this delta, nothing
            # was streaming.
            nonlocal first_delta_seen
            if not first_delta_seen:
                first_delta_seen = True
                self._write_raw(_REPLY_LABEL)
                if time.monotonic() - started > _THINKING_AFTER_SECONDS:
                    self._write_raw(_THINKING_PREFIX)
            self._write_raw(sanitizer.feed(delta))

        async def on_status(phase: str, detail: Mapping[str, Any]) -> None:
            # Lifecycle phases stay in the journal and /details. They are
            # implementation chatter, not part of the conversation shown to
            # the operator.
            del phase, detail

        try:
            result = await self._wiring.service.send(
                session_id, text, on_delta=sink, on_status=on_status
            )

        except asyncio.CancelledError:
            raise  # the service already recorded CHAT_TURN_CANCELLED, shielded
        except Exception:
            # No print, no journal row here: the exception surfaces through
            # the concurrent future into ``_run_turn``'s handler, which is
            # the single report site (printing it here too reported every
            # turn error twice and wrote two identical journal rows).
            self._end_reply()
            raise
        finally:
            sanitizer.finish()
        self._end_reply()
        if result.status == PipelineStatus.COMPLETED.value:
            # One ring row per dispatched tool call (issue #64): the plain
            # journal shows what the turn used, matching the TUI's rows —
            # the ledger's TOOL_CALL_* lineages stay the audit of record.
            for name, outcome in result.skill_outcomes:
                self._journal.log(
                    "chat.tool_call",
                    surface="plain",
                    skill=name,
                    outcome=outcome,
                    turn_id=result.turn_id,
                )
            self._journal.log(
                "chat.turn_completed",
                session_id=str(session_id),
                turn_id=result.turn_id,
                recalled=len(result.recalled_fact_ids),
                tokens=result.tokens_consumed,
                tools=len(result.skill_calls),
            )
            self._last_result = result
            # Auto naming's one-way note (#62): the service named the session
            # on this turn's completion; the cache adopts it and one dim line
            # says so — the ledger row is the truth this mirrors.
            session_name = getattr(result, "session_name", None)
            if session_name is not None:
                self._session_name = session_name
                self._session_name_source = NAME_SOURCE_MODEL
        else:
            self._journal.log(
                "chat.turn_failed",
                session_id=str(session_id),
                turn_id=result.turn_id,
                reason=result.error,
                tools=len(result.skill_calls),
            )
            self._last_result = result
            self._note(
                f"✗ turn failed — {result.error or 'unknown reason'}"
                f"{tools_note(result.skill_calls, result.skill_outcomes, completed=False)}"
            )
        return result

    async def _print_rail(self, result: TurnResult) -> None:
        """The memory rail, plain form: indented dim lines after the turn.

        The same content the TUI's :class:`~paa.tui.chat.widgets.MemoryRail`
        renders — consulted facts with confidence and times cited, captured
        signals, the budget line — computed from the same substrate reads.
        Statements truncate by display cells through the shared
        :func:`paa.tui.chat.render.truncate_cells` at the shared
        :data:`RAIL_STATEMENT_WIDTH`, so a wide-glyph statement occupies at
        most the bound on this surface exactly as it does on the TUI's rail
        (issue #122: the old codepoint slice let a CJK statement render at
        twice the bound here).
        """
        facts: list[Fact] = []
        repo = FactRepository(self._wiring.db)
        for fact_id in result.recalled_fact_ids[:_RAIL_FACT_LIMIT]:
            try:
                fact = await repo.get_fact(fact_id)
            except Exception:
                fact = None
            if fact is not None:
                facts.append(fact)
        lines = ["consulted  —  none served"] if not facts else ["consulted"]
        for fact in facts:
            statement = fact.statement.replace("\n", " ")
            statement = truncate_cells(statement, RAIL_STATEMENT_WIDTH)
            line = f"▸ {statement}  {fact.confidence:.2f}"
            if fact.use_count:
                line += f" · cited {fact.use_count}\u00d7"
            lines.append(line)
        if result.signal_ids:
            lines.append("captured this turn")
            for signal_id in result.signal_ids:
                lines.append(f"▸ signal {signal_id[:12]}… → extracted")
        lines.append(
            f"budget {fmt_tokens(result.bundle_tokens)}/"
            f"{fmt_tokens(result.token_ceiling)} tokens"
        )
        for line in lines:
            self._print_dim(f"  {line}")

    # -- slash commands ------------------------------------------------------------

    def _dispatch_slash(self, raw: str) -> None:
        parts = raw.split(maxsplit=1)
        command = parts[0].lower()
        argument = parts[1].strip() if len(parts) > 1 else ""
        self._journal.log(
            "ui.slash", surface="plain", command=command, argument=argument
        )
        canonical = resolve_command(command, Surface.PLAIN)
        if canonical == "new":
            self._submit_degrading(self._new_session(argument or None))
        elif canonical == "rename":
            self._submit_degrading(self._rename_session(argument))
        elif canonical == "naming":
            self._naming_command(argument)
        elif canonical == "sessions":
            self._submit_degrading(self._show_sessions())
        elif canonical == "memory":
            self._submit_degrading(self._show_memory())
        elif canonical == "model":
            self._model_command(argument)
        elif canonical == "policy":
            self._show_policy()
        elif canonical == "details":
            self._submit_degrading(self._show_details(full=argument == "full"))
        elif canonical == "tasks":
            self._submit_degrading(self._show_open_tasks())
        elif canonical == "gates":
            self._submit_degrading(self._show_open_gates())
        elif canonical == "help":
            self._print_help()
        elif canonical == "quit":
            self._stop = True
        else:
            self._note(
                f"unknown command '{command}' — not in the plain set. /help "
                "lists what this build supports."
            )

    async def _show_details(self, *, full: bool) -> None:
        """/details — the last turn's diagnostics, on request only (#55).

        The tool segment (issue #64) names the skills the turn ran — or
        attempted, when the turn failed mid-dispatch — with per-call status
        for the calls that returned, so a refused or failed tool call is
        visible on this surface too, not only in the ledger's
        ``TOOL_CALL_*`` lineages.
        """
        result = self._last_result
        if result is None:
            self._note("Details — no turn yet in this session.")
            return
        completed = result.status == PipelineStatus.COMPLETED.value
        self._note(
            f"Details — model:{self._wiring.settings.model} · {result.status} · "
            f"recalled {len(result.recalled_fact_ids)} fact(s) · signals "
            f"{len(result.signal_ids)} · budget {result.bundle_tokens}/"
            f"{result.token_ceiling} tokens"
            f"{tools_note(result.skill_calls, result.skill_outcomes, completed=completed)}"
        )
        if full:
            await self._print_rail(result)
            for name, outcome in result.skill_outcomes:
                self._print_dim(f"  ▸ tool {name} — {outcome}")
            for name in result.skill_calls[len(result.skill_outcomes) :]:
                # A call the dispatch raised on has no outcome row: the
                # turn's own failure status is its outcome, named as such.
                self._print_dim(f"  ▸ tool {name} — attempted (turn failed)")

    async def _show_sessions(self) -> None:
        """``/sessions`` — every session folded from the ledger, newest first."""
        records = await self._wiring.service.list_sessions()
        if not records:
            self._note("no sessions on the ledger yet — say something, or /new.")
            return
        for record in records:
            fence = "isolated" if not record.cross_session_episodic else "cross-session"
            cancelled = (
                f", {record.turns_cancelled} cancelled" if record.turns_cancelled else ""
            )
            failed = f", {record.turns_failed} failed" if record.turns_failed else ""
            started = (
                record.created_at.strftime("%Y-%m-%d %H:%M UTC")
                if record.created_at
                else "unknown"
            )
            # The name leads when the session has one (#62) — the same shape
            # the TUI's SessionCard renders, so both surfaces read alike.
            if record.name:
                origin = " · auto" if record.name_source == NAME_SOURCE_MODEL else ""
                head = f"▸ {record.name}{origin} · session {str(record.session_id)[:12]}…"
            else:
                head = f"▸ session {str(record.session_id)[:12]}…"
            self._console.print(
                f"{head}  [{record.status}]  {fence}",
                markup=False,
            )
            self._console.print(
                f"  model:{record.model or 'unknown'} · turns "
                f"{record.turns_proposed} ({record.turns_completed} ok{failed}"
                f"{cancelled}) · {fmt_tokens(record.tokens_consumed)} tok · "
                f"started {started}",
                markup=False,
            )

    async def _show_memory(self) -> None:
        """/memory — the snapshot the TUI dashboard renders, as lines."""
        kpis, funnel, curator, facts = await self._wiring.memory_snapshot()
        self._console.print("MEMORY — the substrate's own numbers", markup=False)
        self._print_dim(f"  {kpis}")
        self._print_dim(f"  {funnel}")
        self._print_dim(f"  {curator}")
        if not facts:
            self._print_dim(
                "  no facts yet — turns that state durable things fill this"
            )
            return
        for fact in facts[:_RAIL_FACT_LIMIT]:
            self._print_dim(
                f"  ▸ {fact.id[:12]}  conf {fact.confidence:.2f} · "
                f"cited {fact.use_count}\u00d7  {truncate_cells(fact.statement, 60)}"
            )
        if len(facts) > _RAIL_FACT_LIMIT:
            self._print_dim(f"  … and {len(facts) - _RAIL_FACT_LIMIT} more (hot tables)")

    async def _show_open_tasks(self) -> None:
        """``/tasks`` — the open tasks on the substrate's ledger, as lines.

        The plain twin of the Textual ``/tasks``: the same wiring read model
        (``GET /tasks``'s fold) rendered as lines, so an operator without
        screens still sees the open set — id, phase, goal — without knowing
        a correlation id (#307).
        """
        tasks = await self._wiring.open_tasks()
        if not tasks:
            self._note("no open tasks — the ledger's open set is empty.")
            return
        self._console.print("OPEN TASKS — newest first", markup=False)
        for task in tasks:
            requester = (
                f"  · requester {task.requester}" if task.requester else ""
            )
            self._print_dim(
                f"  ▸ {task.correlation_id[:12]}…  {task.phase}  "
                f"{truncate_cells(task.goal, 60)}{requester}"
            )

    async def _show_open_gates(self) -> None:
        """``/gates`` — the questions waiting for a human, as lines.

        The plain twin of the Textual ``/gates``: the same wiring read model
        (``GET /gates``'s fold, question read from the attestation event)
        rendered as lines — id, role, question, how long it has waited
        (#307).
        """
        gates = await self._wiring.open_gates()
        if not gates:
            self._note("no gates waiting — nothing is parked on a human question.")
            return
        self._console.print("OPEN GATES — longest-waiting first", markup=False)
        for gate in gates:
            self._print_dim(
                f"  ▸ {gate.correlation_id[:12]}…  {gate.role}: "
                f"{truncate_cells(gate.question, 60)}"
                f"  · waiting {fmt_age(gate.age_seconds)}"
            )
    def _show_policy(self) -> None:
        """/policy — the grants in effect, as lines (issue #318).

        The TUI's ``/policy`` opens the policy screen, whose grants block
        names the capabilities minted per turn, the permission mode and the
        session fence. This surface has no screens, so the same facts render
        as lines — the POLICY microcopy's tail sends ``/policy`` here, and
        an advertised door must open. The denial log the screen pairs them
        with stays a ledger read on this surface: each refusal already
        names its rule in the chat, and the ledger keeps every row. The tail
        also mirrors the microcopy's recovery door — the env key that
        actually changes the mode — so seeing the policy ends with a way
        to change it.
        """
        mode = self._wiring.permission_mode.value
        fence = (
            "isolated"
            if not self._wiring.settings.cross_session_episodic
            else "cross-session episodic ON"
        )
        grants = ", ".join(sorted(capability.value for capability in CHAT_CAPABILITIES))
        self._note(f"policy in effect — permission mode: {mode} · session fence: {fence}")
        self._print_dim(f"  capabilities (minted per turn): {grants}")
        self._print_dim(
            "  denials name the rule that fired and are recorded in the ledger; "
            "change the mode with PAA_POLICY__MODE in your .env file"
        )

    def _model_command(self, argument: str) -> None:
        """/model — show the model, or set it for subsequent turns."""
        if argument == "save":
            self._save_model_choice()
            return
        if not argument:
            note = (
                "  (offline, deterministic)"
                if self._wiring.settings.model == "echo"
                else ""
            )
            from paa.config import chat_model_source_label

            label = chat_model_source_label(
                getattr(self._wiring, "model_source", None)
            )
            self._note(
                f"model: {self._wiring.settings.model}{note}"
                f"{f' ({label})' if label else ''} — set with /model "
                "<name> (e.g. /model echo); the change applies from the next "
                "turn, session and memory unchanged"
            )
            return
        try:
            build_chat_model(self._wiring.settings.model_copy(update={"model": argument}))
        except (UnknownProviderError, ValueError) as exc:
            self._note(microcopy(ErrorKind.MODEL_PERMANENT, exc))
            return
        try:
            self._wiring = self._wiring.with_model(argument)
        except Exception as exc:
            self._note(microcopy(ErrorKind.MODEL_PERMANENT, exc))
            return
        self._wiring.resilient.reset()
        self._note(
            f"model set to {argument} — subsequent turns use it. The session, "
            "its facts and the ledger are unchanged."
        )
        self._journal.log("ui.model_set", surface="plain", model=argument)

    def _save_model_choice(self) -> None:
        """/model save — persist the current model as PAA_CHAT__MODEL (opt-in).

        The write goes through :func:`paa.config.set_env_key` (one key,
        atomic, nothing else in the file touched) and the confirmation names
        the exact file written — the CWD ``.env``, the same file config
        itself reads on the next boot.
        """
        if not getattr(self._wiring.settings, "save_model_choice", False):
            self._note(
                "model persistence is opt-in: set PAA_CHAT__SAVE_MODEL_CHOICE=1 "
                "(env or .env) and retry. Nothing was written."
            )
            return
        from pathlib import Path

        from paa.config import CHAT_MODEL_ENV_KEY, set_env_key

        path = Path.cwd() / ".env"
        try:
            set_env_key(path, CHAT_MODEL_ENV_KEY, self._wiring.settings.model)
        except OSError as exc:
            self._note(microcopy(ErrorKind.STORAGE, exc))
            return
        self._note(
            f"saved model {self._wiring.settings.model} to {path} as "
            f"{CHAT_MODEL_ENV_KEY} — the next `paa chat` boots with it"
        )
        self._journal.log(
            "ui.model_saved",
            surface="plain",
            model=self._wiring.settings.model,
            path=str(path),
        )

    def _print_help(self) -> None:
        """/help — the plain set, no more (honesty beats a borrowed list)."""
        self._note("commands (plain surface):")
        for name, help_text in PLAIN_SLASH_COMMANDS.items():
            self._print_dim(f"  {name}  —  {help_text}")

    # -- output --------------------------------------------------------------------

    def _write_raw(self, text: str) -> None:
        """Stream text without a newline (reply deltas). Never raises."""
        try:
            self._console.file.write(text)
            self._console.file.flush()
            self._reply_open = True
        except (OSError, ValueError):
            # A closed stdout must not kill the turn: the ledger keeps the
            # reply whatever the terminal does.
            self._reply_open = False

    def _end_reply(self) -> None:
        """Close the streaming line (one newline; none if it self-closed)."""
        if self._reply_open:
            self._write_raw("\n")
        self._reply_open = False

    def _print_dim(self, text: str, *, highlight: bool = True) -> None:
        """One indented, dim line — the rail's and hints' house shape.

        ``highlight=False`` is for the one line that can run to the
        sanitizer's whole budget — the consent's args line. The default
        highlighter is a regex pass whose cost grows with the square of
        the run it scans, so a 100k-char ``write_file`` body would hold
        the prompt for the better part of a minute before the operator
        saw the very line they are being asked to approve.
        """
        with contextlib.suppress(OSError, ValueError):
            self._console.print(text, style="dim", markup=False, highlight=highlight)

    def _note(self, text: str) -> None:
        """One system note line — sanitized, like the TUI's system lines."""
        self._end_reply()
        self._print_dim(sanitize(text))


def run_plain_session(
    settings: Settings,
    *,
    session_id: uuid.UUID | None = None,
    journal: Journal | None = None,
    console: Console | None = None,
    model_source: str | None = None,
    workspace: Path | None = None,
    work_mode: str | None = None,
    name: str | None = None,
) -> None:
    """Run the plain chat REPL to completion (Ctrl+C at prompt / Ctrl+D / /quit).

    Builds the runtime **on the loop thread** (the service's connections are
    loop-bound, so the loop that drives the turns must be the loop that built
    them), serves the REPL on the caller's thread, and always shuts the
    runtime down before returning. ``KeyboardInterrupt`` is consumed here —
    leaving is the normal way out: a prompt-time Ctrl+C, and a second
    interrupt during a stream alike. The first interrupt during a stream
    cancels the turn and is consumed by the turn wait; a second one in the
    cancel window lands at this same door and also just leaves — it is not
    re-raised to the caller.

    ``workspace``/``work_mode`` are the tool door's opt-in (issue #64, the
    CLI's ``--workspace``/``--mode``); ``None`` keeps chat exactly what it
    was — no work tools offered or dispatched.
    """
    loop = asyncio.new_event_loop()
    thread = threading.Thread(
        target=loop.run_forever, name="paa-chat-plain", daemon=True
    )
    thread.start()
    runtime: Runtime | None = None
    try:
        runtime = asyncio.run_coroutine_threadsafe(
            _build_runtime(settings), loop
        ).result()
        wiring = ChatWiring.from_runtime(
            runtime,
            settings=settings.chat,
            model_source=model_source,
            workspace=workspace,
            work_mode=work_mode,
        )
        chat = PlainChat(
            wiring,
            loop,
            session_id=session_id,
            journal=journal,
            console=console,
            name=name,
        )
        with contextlib.suppress(KeyboardInterrupt):
            chat.run()
            # A second Ctrl+C during a stream lands here (the first one
            # cancelled the turn and was consumed): leaving is the outcome.
    finally:
        if runtime is not None:
            with contextlib.suppress(Exception):
                asyncio.run_coroutine_threadsafe(runtime.close(), loop).result(
                    timeout=30
                )
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=10)
        loop.close()


async def _build_runtime(settings: Settings) -> Runtime:
    """Build the runtime on the loop thread (the plain surface's CLI path)."""
    from paa.runtime import Runtime

    return await Runtime.build(settings)


async def _create_session(
    service: Any,
    *,
    name: str | None = None,
    mandate_ref: str = "plain-chat",
) -> Any:
    """Call ``service.create_session`` passing ``mandate_ref`` when accepted (#430)."""
    import inspect

    sig = inspect.signature(service.create_session)
    kwargs: dict[str, Any] = {}
    if name is not None or "name" in sig.parameters:
        kwargs["name"] = name
    if "mandate_ref" in sig.parameters or any(
        p.kind is inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
    ):
        kwargs["mandate_ref"] = mandate_ref
    return await service.create_session(**kwargs)
