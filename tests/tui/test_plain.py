"""The plain surface's REPL contract: degrade, and wait out the cancel.

Two MEDIUM findings live here:

* slash-command (and setup) substrate failures used to escape ``run()`` as
  raw tracebacks, killing the whole REPL — while a *turn* hitting the same
  error renders as one line of microcopy. The degrade-never-raise rule now
  covers the slash path too.
* Ctrl+C during a stream used to return to the prompt before the service's
  shielded cancel had completed: ``turn.cancel()`` on the concurrent future
  is instantaneous and ``turn.result()`` on a cancelled future raises at
  once, so a new turn could be submitted while the old one was still
  unwinding. The cancel now waits out the loop-thread task's unwind.
"""

from __future__ import annotations

import asyncio
import threading
import time
import uuid
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from dotenv import dotenv_values
from rich.cells import cell_len
from rich.console import Console

from paa.core.errors import StorageError
from paa.pipelines.base import PipelineStatus
from paa.tui.chat.journal import Journal
from paa.tui.chat.plain import PlainChat
from paa.tui.chat.render import (
    RAIL_STATEMENT_WIDTH,
    TerminalSanitizer,
    sanitize,
    truncate_cells,
)


@pytest.fixture
def loop_thread() -> Any:
    """A real event loop on a daemon thread — the production shape."""
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, name="paa-chat-test", daemon=True)
    thread.start()
    yield loop
    loop.call_soon_threadsafe(loop.stop)
    thread.join(timeout=5)
    loop.close()


class _FakeWiring:
    """The wiring surface PlainChat touches (no substrate behind it)."""

    def __init__(self, service: Any) -> None:
        self.service = service
        self.settings = SimpleNamespace(
            model="echo",
            cross_session_episodic=False,
            save_model_choice=False,
            session_naming="manual",
        )
        self.permission_mode = SimpleNamespace(value="ask")
        self.home = None
        self.db = None
        self.model_source: str | None = None
        self.resilient = SimpleNamespace(breaker_open=False, reset=lambda: None)

    def with_naming(self, mode: str) -> _FakeWiring:
        """The /naming switch's fake half (#62): the same wiring, new mode."""
        wiring = _FakeWiring(self.service)
        wiring.settings = SimpleNamespace(
            model="echo",
            cross_session_episodic=False,
            save_model_choice=False,
            session_naming=mode,
        )
        wiring.model_source = self.model_source
        return wiring


def _chat(loop: Any, service: Any) -> PlainChat:
    wiring = _FakeWiring(service)
    console = Console(file=StringIO(), width=120, markup=False, force_terminal=False)
    return PlainChat(wiring, loop, journal=Journal(None), console=console)


def _feed(monkeypatch: pytest.MonkeyPatch, lines: list[str]) -> None:
    source = iter(lines)
    monkeypatch.setattr("builtins.input", lambda *_a, **_k: next(source))


def _events(chat: PlainChat) -> list[str]:
    return [str(row.get("event")) for row in chat._journal.ring]


class _FoldingService:
    """create_session works; the /sessions ledger fold fails."""

    work_tools: Any = None

    async def create_session(self, name: str | None = None) -> uuid.UUID:
        return uuid.uuid4()

    async def list_sessions(self) -> list[Any]:
        raise StorageError("the ledger fold exploded", substrate="ledger")


class _BrokenSetupService:
    """The session create itself fails (a read-only ledger at boot)."""

    work_tools: Any = None

    async def create_session(self, name: str | None = None) -> uuid.UUID:
        raise StorageError("the ledger is read-only", substrate="ledger")

    async def list_sessions(self) -> list[Any]:
        return []


class _ParkingService:
    """A turn that parks mid-stream and unwinds slowly on cancel."""

    def __init__(self) -> None:
        self.parked = threading.Event()
        self.unwind_done = threading.Event()

    async def create_session(self, name: str | None = None) -> uuid.UUID:
        return uuid.uuid4()

    async def send(
        self, session_id: Any, text: str, on_delta: Any = None, on_status: Any = None
    ) -> Any:
        if on_delta is not None:
            await on_delta("partial reply")
        self.parked.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            # The service's own shielded CHAT_TURN_CANCELLED write: awaited
            # work on the loop thread before the task actually dies.
            await asyncio.sleep(0.25)
            self.unwind_done.set()
            raise


def test_slash_failure_degrades_and_the_repl_survives(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    chat = _chat(loop_thread, _FoldingService())
    _feed(monkeypatch, ["/sessions", "/quit"])

    chat.run()  # must return; a raw traceback here killed the whole REPL

    out = chat._console.file.getvalue()  # type: ignore[attr-defined]
    assert "storage error" in out.lower()
    assert "chat.slash_error" in _events(chat)
    # The REPL ran on after the failure: the session was created, the slash
    # was dispatched, and /quit (a later line) is what ended the run.
    assert "chat.session_created" in _events(chat)
    assert "ui.exit" in _events(chat)


def test_setup_failure_degrades_headerless_and_the_repl_still_opens(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    chat = _chat(loop_thread, _BrokenSetupService())
    _feed(monkeypatch, ["/quit"])

    chat.run()  # must return; the setup error must not end the session

    out = chat._console.file.getvalue()  # type: ignore[attr-defined]
    assert "storage error" in out.lower()
    assert "paa chat — plain surface" not in out
    assert "chat.setup_error" in _events(chat)


def test_sessionless_turns_refuse_visibly_and_the_repl_survives(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #120: a sessionless REPL refuses each line out loud, not silently.

    After a failed setup the REPL used to drop every subsequent message with
    zero feedback — alive-looking, functionally dead. Each typed line now
    yields exactly one note that names the recovery door (``/new``, which is
    in the plain slash set), the refusal is journaled, and no turn is ever
    submitted while sessionless.
    """
    chat = _chat(loop_thread, _BrokenSetupService())
    _feed(monkeypatch, ["are you alive?", "still there?", "/quit"])

    chat.run()  # must return; refusing a line is not dying

    out = chat._console.file.getvalue()  # type: ignore[attr-defined]
    # The one-time setup degrade note, still exactly once — no duplicates.
    assert out.lower().count("storage error") == 1
    # One refusal note per typed message, each naming the recovery door.
    refusals = [line for line in out.splitlines() if "no session yet" in line]
    assert len(refusals) == 2, out
    assert all("/new" in line for line in refusals)
    assert "chat.turn_refused" in _events(chat)
    assert "chat.turn_submitted" not in _events(chat)
    assert "ui.exit" in _events(chat)  # /quit still ends the run


class _HealedByNewService:
    """The boot substrate is read-only; create_session heals on the retry.

    The refusal note names ``/new`` as the recovery door, so the door itself
    stays under test: the first create_session (boot) fails exactly like
    ``_BrokenSetupService``; the second one (/new) succeeds — the shape of a
    transient outage (a lock released, the disk remounted read-write).
    """

    work_tools: Any = None

    def __init__(self) -> None:
        self._broken = True

    async def create_session(self, name: str | None = None) -> uuid.UUID:
        if self._broken:
            self._broken = False
            raise StorageError("the ledger is read-only", substrate="ledger")
        return uuid.uuid4()

    async def list_sessions(self) -> list[Any]:
        return []

    async def send(
        self, session_id: Any, text: str, on_delta: Any = None, on_status: Any = None
    ) -> Any:
        if on_delta is not None:
            await on_delta(f"echo: {text}")
        return SimpleNamespace(
            turn_id="turn-1",
            status=PipelineStatus.COMPLETED.value,
            reply=f"echo: {text}",
            error=None,
            recalled_fact_ids=(),
            signal_ids=(),
            tokens_consumed=1,
            bundle_tokens=0,
            skill_calls=(),
            skill_outcomes=(),
            token_ceiling=0,
        )


def test_new_recovers_the_plain_repl_after_a_failed_setup(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #120 companion: the refusal note's promise — ``/new`` — is true.

    The note advertises ``/new`` as the way back in; this pins that the door
    really opens after the boot failure — the session is created, the next
    message is a real turn, and exactly one refusal ever happened. The /new
    path itself predates the fix; the guarded property is that the note
    never names a door that is shut.
    """
    chat = _chat(loop_thread, _HealedByNewService())
    _feed(monkeypatch, ["anybody home?", "/new", "i am back", "/quit"])

    chat.run()  # must return

    out = chat._console.file.getvalue()  # type: ignore[attr-defined]
    events = _events(chat)
    # Boot degrade said once; the sessionless message refused once — no dupes.
    assert out.lower().count("storage error") == 1
    assert out.count("no session yet") == 1
    # /new reopened the door: session created, one real turn completed.
    assert "chat.session_created" in events
    assert events.count("chat.turn_submitted") == 1
    assert "chat.turn_completed" in events
    assert "echo: i am back" in out
    assert "ui.exit" in events  # /quit still ends the run


def test_cancel_waits_out_the_shielded_unwind(loop_thread: Any) -> None:
    """The Ctrl+C sequence (cancel, then wait) returns only after the unwind.

    ``turn.cancel()`` on the concurrent future is instantaneous and waiting
    on that cancelled future raises at once — the old code's "awaited:
    the service's shielded cancel completes" comment was false. The wait
    must ride the loop-thread task to completion instead.
    """
    service = _ParkingService()
    chat = _chat(loop_thread, service)
    chat._session_id = uuid.uuid4()

    worker = threading.Thread(target=chat._run_turn, args=("hello",), daemon=True)
    worker.start()
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        if service.parked.is_set() and chat._turn_task is not None:
            break
        time.sleep(0.01)
    assert service.parked.is_set(), "the turn never started streaming"
    assert chat._turn_task is not None
    assert chat._turn_fut is not None

    # The two statements of the KeyboardInterrupt branch, in order:
    chat._turn_fut.cancel()
    # cancel() alone does not unwind the task — the shielded write is still
    # pending (the old bug: the prompt returned here).
    assert not service.unwind_done.is_set()
    chat._wait_turn_unwound(timeout=10)
    # ... and the wait returns only once the unwind has completed.
    assert service.unwind_done.wait(timeout=0.0)

    worker.join(timeout=10)
    assert not worker.is_alive()
    # The finally reset both handles: the one-turn-at-a-time guard can fire
    # again (and does, since _turn_fut is None) — but only after the unwind.
    assert chat._turn_fut is None and chat._turn_task is None


def test_wait_turn_unwound_is_a_noop_without_a_live_turn(loop_thread: Any) -> None:
    chat = _chat(loop_thread, _ParkingService())
    chat._wait_turn_unwound()  # no task: returns at once
    assert True


def test_wait_turn_unwound_times_out_instead_of_hanging(loop_thread: Any) -> None:
    """A stuck loop must not hold the prompt forever — the wait is bounded."""
    service = _ParkingService()
    chat = _chat(loop_thread, service)
    chat._session_id = uuid.uuid4()

    worker = threading.Thread(target=chat._run_turn, args=("hello",), daemon=True)
    worker.start()
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        if service.parked.is_set() and chat._turn_task is not None:
            break
        time.sleep(0.01)

    started = time.monotonic()
    chat._wait_turn_unwound(timeout=0.05)
    assert time.monotonic() - started < 5.0
    # The task is still unwinding (it was never cancelled here) — the wait
    # simply gave up. Clean up: cancel the turn and let the worker finish.
    assert chat._turn_fut is not None
    chat._turn_fut.cancel()
    worker.join(timeout=10)
    assert not worker.is_alive()


@pytest.mark.parametrize(
    "sequence",
    [
        "\x1b[2J",
        "\x1b[31m",
        "\x1b]0;hostile title\x07",
        "\x1bPdevice control\x1b\\",
        "\x1bM",
        "\x9b2J",
        "\x9dhostile title\x9c",
        "\x90device control\x9c",
    ],
)
def test_terminal_sanitizer_handles_every_chunk_boundary(sequence: str) -> None:
    for boundary in range(len(sequence) + 1):
        sanitizer = TerminalSanitizer()
        rendered = (
            sanitizer.feed("before " + sequence[:boundary])
            + sanitizer.feed(sequence[boundary:] + " after")
        )
        assert rendered == "before  after", (sequence, boundary, rendered)


# ---------------------------------------------------------------------------
# Issue #53: the plain surface names the echo fallback at boot, and a slow
# first delta owns its silence on the reply line instead of a bare hanging
# label.
# ---------------------------------------------------------------------------


class _StreamShapeService:
    """create_session works; send streams one delta after ``delay`` seconds."""

    def __init__(self, delay: float) -> None:
        self._delay = delay

    async def create_session(self, name: str | None = None) -> uuid.UUID:
        return uuid.uuid4()

    async def send(
        self, session_id: Any, text: str, on_delta: Any = None, on_status: Any = None
    ) -> Any:
        await asyncio.sleep(self._delay)
        if on_delta is not None:
            await on_delta("the late reply")
        return SimpleNamespace(
            turn_id="turn-1",
            status=PipelineStatus.COMPLETED.value,
            reply="the late reply",
            error=None,
            recalled_fact_ids=(),
            signal_ids=(),
            tokens_consumed=1,
            bundle_tokens=0,
            skill_calls=(),
            skill_outcomes=(),
            token_ceiling=0,
        )


def _chat_with_output(loop: Any, service: Any) -> tuple[PlainChat, StringIO]:
    """The same harness ``_chat`` builds, with the output buffer handed back."""
    wiring = _FakeWiring(service)
    buffer = StringIO()
    console = Console(file=buffer, width=120, markup=False, force_terminal=False)
    return PlainChat(wiring, loop, journal=Journal(None), console=console), buffer


def test_echo_boot_note_stays_off_the_plain_surface(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plain surface no longer says it is on the echo — the note is gone."""
    chat, out = _chat_with_output(loop_thread, _FoldingService())
    _feed(monkeypatch, ["/quit"])

    chat.run()

    rendered = out.getvalue()
    assert "echo model" not in rendered


def test_slow_first_delta_prints_the_thinking_prefix(loop_thread: Any) -> None:
    """A provider call past the threshold owns its silence on the reply line."""
    chat, out = _chat_with_output(loop_thread, _StreamShapeService(delay=0.4))
    chat._session_id = uuid.uuid4()

    chat._run_turn("hello")

    rendered = out.getvalue()
    reply_line = next(line for line in rendered.splitlines() if "the late reply" in line)
    assert reply_line.startswith("assistant: thinking… the late reply")


def test_instant_first_delta_stays_clean(loop_thread: Any) -> None:
    """A fast first delta never shows the wait (echo turns stay clean)."""
    chat, out = _chat_with_output(loop_thread, _StreamShapeService(delay=0.0))
    chat._session_id = uuid.uuid4()

    chat._run_turn("hello")

    rendered = out.getvalue()
    assert "thinking" not in rendered
    assert "assistant: the late reply" in rendered


# ---------------------------------------------------------------------------
# Issue #57: the turn's live phases stay off the transcript entirely, and
# the reply label is written lazily at the first delta so no pre-reply
# output strands an empty "assistant: " line.
# ---------------------------------------------------------------------------


class _PhaseFiringService:
    """A turn that fires the plain phase flow around one streamed reply."""

    async def create_session(self) -> uuid.UUID:
        return uuid.uuid4()

    async def send(
        self, session_id: Any, text: str, on_delta: Any = None, on_status: Any = None
    ) -> Any:
        if on_status is not None:
            await on_status("retrieving", {})
            await on_status("consulting_context", {})
            await on_status("thinking", {})
        if on_delta is not None:
            await on_delta("the streamed reply")
        if on_status is not None:
            await on_status("writing_memory", {})
        return SimpleNamespace(
            turn_id="turn-1",
            status=PipelineStatus.COMPLETED.value,
            reply="the streamed reply",
            error=None,
            recalled_fact_ids=(),
            signal_ids=(),
            tokens_consumed=1,
            bundle_tokens=0,
            skill_calls=(),
            skill_outcomes=(),
            token_ceiling=0,
        )


def test_live_phases_stay_out_of_the_transcript_and_the_reply_line_stays_whole(
    loop_thread: Any,
) -> None:
    chat, out = _chat_with_output(loop_thread, _PhaseFiringService())
    chat._session_id = uuid.uuid4()

    chat._run_turn("hello")

    rendered = out.getvalue()
    # Lifecycle phases stay out of the conversation transcript.
    for note in (
        "retrieving memory",
        "consulting context",
        "thinking",
        "writing memory",
    ):
        assert note not in rendered
    assert "assistant: the streamed reply" in rendered
    # The reply label is written at the first delta, so the pre-reply notes
    # never strand an empty "assistant: " line: the label and the reply text
    # share one line.
    assert "assistant: the streamed reply" in rendered


def test_a_turn_without_a_status_sink_prints_no_phase_notes(
    loop_thread: Any,
) -> None:
    """The old shape — no ``on_status`` — renders exactly the reply it did."""
    chat, out = _chat_with_output(loop_thread, _StreamShapeService(delay=0.0))
    chat._session_id = uuid.uuid4()

    chat._run_turn("hello")

    rendered = out.getvalue()
    assert "retrieving memory" not in rendered
    assert "consulting context" not in rendered
    assert "writing memory" not in rendered


def test_sanitize_removes_c1_controls_and_keeps_readable_whitespace() -> None:
    assert sanitize("alpha\r\nbeta\t\x00\x1b[2Jgamma\x9b2Jdelta") == (
        "alpha\nbeta\tgammadelta"
    )


def test_terminal_sanitizer_bounds_the_whole_stream() -> None:
    sanitizer = TerminalSanitizer()
    assert len(sanitizer.feed("a" * 60_000)) == 60_000
    assert len(sanitizer.feed("b" * 60_000)) == 40_000
    assert sanitizer.feed("overflow") == ""


# ---------------------------------------------------------------------------
# /model attribution and persistence (issue #56): a bare /model says where
# the model choice came from, and /model save persists it only when the
# operator opted in.
# ---------------------------------------------------------------------------


class TestModelAttribution:
    def _run(
        self,
        loop_thread: Any,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        lines: list[str],
        *,
        model_source: str | None = None,
        model: str = "echo",
        save_model_choice: bool = False,
    ) -> str:
        chat = _chat(loop_thread, _FoldingService())
        chat._wiring.model_source = model_source
        chat._wiring.settings.model = model
        chat._wiring.settings.save_model_choice = save_model_choice
        monkeypatch.chdir(tmp_path)
        _feed(monkeypatch, [*lines, "/quit"])
        chat.run()
        return chat._console.file.getvalue()  # type: ignore[attr-defined]

    def test_a_bare_model_shows_the_source_attribution(
        self, loop_thread: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """/model renders "(from …)" — the wiring's model_source, verbatim."""
        out = self._run(
            loop_thread, monkeypatch, tmp_path, ["/model"], model_source="chat-env"
        )
        assert "model: echo" in out
        assert "(from PAA_CHAT__MODEL)" in out

    def test_a_bare_model_names_the_adoption_source(
        self, loop_thread: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        out = self._run(
            loop_thread,
            monkeypatch,
            tmp_path,
            ["/model"],
            model="ollama",
            model_source="models-local-provider",
        )
        assert "model: ollama (from PAA_MODELS__LOCAL_PROVIDER)" in out

    def test_an_untracked_wiring_omits_the_parenthetical(
        self, loop_thread: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """``model_source=None`` invents no attribution."""
        out = self._run(
            loop_thread, monkeypatch, tmp_path, ["/model"], model_source=None
        )
        assert "model: echo" in out
        assert "(from" not in out

    def test_the_header_no_longer_carries_the_model_with_its_source(
        self, loop_thread: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        out = self._run(
            loop_thread,
            monkeypatch,
            tmp_path,
            [],
            model="ollama",
            model_source="cli-flag",
        )
        assert "model:ollama (from --model)" not in out


class TestModelSave:
    def test_save_with_opt_in_writes_paa_chat_model_and_confirms(
        self, loop_thread: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """/model save persists to the CWD .env through set_env_key."""
        chat = _chat(loop_thread, _FoldingService())
        chat._wiring.settings.model = "ollama"
        chat._wiring.settings.save_model_choice = True
        monkeypatch.chdir(tmp_path)
        _feed(monkeypatch, ["/model save", "/quit"])
        chat.run()

        env = tmp_path / ".env"
        assert env.is_file(), "the opt-in save must write the CWD .env"
        assert dotenv_values(env)["PAA_CHAT__MODEL"] == "ollama"
        out = chat._console.file.getvalue()  # type: ignore[attr-defined]
        assert "saved model ollama" in out
        assert str(env) in out
        assert "ui.model_saved" in _events(chat)

    def test_save_updates_an_existing_env_file_in_place(
        self, loop_thread: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """A second save moves the key, never duplicates it."""
        chat = _chat(loop_thread, _FoldingService())
        chat._wiring.settings.save_model_choice = True
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".env").write_text(
            "# operator's own comment\nPAA_HOME=/tmp/one\n", encoding="utf-8"
        )
        _feed(monkeypatch, ["/model save", "/quit"])
        chat.run()

        body = (tmp_path / ".env").read_text(encoding="utf-8")
        assert body.count("PAA_CHAT__MODEL=") == 1
        assert "# operator's own comment" in body

    def test_save_without_opt_in_writes_nothing(
        self, loop_thread: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """Default off: the door refuses by name and touches no file.

        Rewriting the operator's config is their word, not a slash
        command's side effect — the refusal says exactly how to opt in.
        """
        chat = _chat(loop_thread, _FoldingService())
        chat._wiring.settings.save_model_choice = False
        monkeypatch.chdir(tmp_path)
        _feed(monkeypatch, ["/model save", "/quit"])
        chat.run()

        assert not (tmp_path / ".env").exists()
        out = chat._console.file.getvalue()  # type: ignore[attr-defined]
        assert "opt-in" in out
        assert "Nothing was written." in out
        assert "ui.model_saved" not in _events(chat)


# ---------------------------------------------------------------------------
# Issue #122: the rail and /memory truncate by DISPLAY CELLS — the same
# helper (render.truncate_cells) and the same bound the TUI rail truncates
# with. The old code measured codepoints, so a 40-codepoint CJK statement
# (80 display cells) put 33 codepoints + "…" = 67 cells into the 34-cell
# bound, and /memory's [:60] saw only 40 codepoints — under the bound in
# codepoints — and served all 80 cells with no ellipsis at all.
# ---------------------------------------------------------------------------


class _FactRepositoryStub:
    """FactRepository stand-in: one shared fact served for every id.

    The rail path reads nothing else (``get_fact`` on the ids the turn
    recalled); monkeypatched over ``paa.tui.chat.plain.FactRepository`` so
    the statement truncation is under test, not the substrate read.
    """

    fact: Any = None

    def __init__(self, db: Any) -> None:
        self._db = db

    async def get_fact(self, fact_id: str) -> Any:
        return self.fact


def _drive(loop: Any, coro: Any) -> Any:
    """Run one coroutine on the loop thread to completion (run()'s own bridge)."""
    return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout=10)


def _turn_result(fact_id: str) -> SimpleNamespace:
    """A completed-turn shape carrying one recalled fact id."""
    return SimpleNamespace(
        recalled_fact_ids=(fact_id,),
        signal_ids=(),
        bundle_tokens=0,
        skill_calls=(),
        skill_outcomes=(),
        token_ceiling=0,
    )


def _rail_statement(loop: Any, monkeypatch: pytest.MonkeyPatch, source: str) -> str:
    """The statement text the plain rail renders for a one-fact turn."""
    chat = _chat(loop, _FoldingService())
    monkeypatch.setattr(
        _FactRepositoryStub, "fact", SimpleNamespace(statement=source, confidence=0.5, use_count=3)
    )
    monkeypatch.setattr("paa.tui.chat.plain.FactRepository", _FactRepositoryStub)
    _drive(loop, chat._print_rail(_turn_result("fact-cjk")))
    out = chat._console.file.getvalue()  # type: ignore[attr-defined]
    fact_line = next(line for line in out.splitlines() if "▸" in line)
    return fact_line.split("▸ ", 1)[1].split("  ", 1)[0]


def test_print_rail_truncates_cjk_statements_by_display_cells(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #122's rail half: the statement is ≤ 34 cells, not ≤ 34 codepoints.

    Pre-fix the line carried 33 CJK codepoints + "…" — 67 display cells into
    the 34-cell bound, and a 30-codepoint CJK statement (60 cells) was not
    even considered over the bound. The TUI renders the same statement at
    33 cells; the parity the source comment claimed was false.
    """
    statement = _rail_statement(loop_thread, monkeypatch, "界" * 40)

    assert cell_len(statement) <= RAIL_STATEMENT_WIDTH
    assert statement.endswith("…")
    # 16 CJK glyphs + the ellipsis — never the 33 the codepoint slice kept.
    assert statement.count("界") <= 17


class _SnapshotWiring(_FakeWiring):
    """Fake wiring whose memory_snapshot serves one CJK-statemented fact."""

    def __init__(self, facts: list[Any]) -> None:
        super().__init__(service=None)
        self._facts = facts

    async def memory_snapshot(self) -> tuple[str, str, str, list[Any]]:
        return ("kpis line", "funnel line", "curator line", self._facts)


def test_show_memory_truncates_cjk_statements_by_display_cells(
    loop_thread: Any,
) -> None:
    """Issue #122's /memory half: the preview is 60 cells, not 60 codepoints.

    Pre-fix ``fact.statement[:60]`` measured codepoints: a 40-codepoint
    CJK statement was under the bound and served whole — 80 display cells,
    no ellipsis — and anything longer was hard-cut at 60 codepoints (120
    cells). The fix keeps the one-line shape but bounds it at 59 cells +
    the ellipsis marking the cut.
    """
    wiring = _SnapshotWiring(
        [SimpleNamespace(id="f" * 20, statement="界" * 40, confidence=0.5, use_count=3)]
    )
    buffer = StringIO()
    console = Console(file=buffer, width=120, markup=False, force_terminal=False)
    chat = PlainChat(wiring, loop_thread, journal=Journal(None), console=console)

    _drive(loop_thread, chat._show_memory())

    out = buffer.getvalue()
    memory_line = next(line for line in out.splitlines() if "conf " in line)
    statement = memory_line.rsplit("\u00d7  ", 1)[1]
    assert cell_len(statement) <= 60
    assert statement.endswith("…")
    # 29 CJK glyphs + the ellipsis — never the 60 codepoints the slice kept.
    assert statement.count("界") <= 30


def test_plain_rail_statement_matches_the_shared_truncation_of_the_tui_bound(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The parity the rail comment claims, now by construction.

    For the same source statement the plain rail renders exactly
    ``truncate_cells(source, RAIL_STATEMENT_WIDTH)`` — the same helper and
    the same bound ``MemoryRail.set_consulted`` truncates through (the TUI
    row is additionally cut at 32 whole-row cells, which is that surface's
    own bound, not a plain-surface concern). The codepoint slice made this
    false for every wide-glyph statement; ASCII happened to agree because
    a codepoint is a cell there, which is exactly why the drift hid.
    """
    for source in ("x" * 40, "界" * 40):
        statement = _rail_statement(loop_thread, monkeypatch, source)
        assert statement == truncate_cells(source, RAIL_STATEMENT_WIDTH)


# ---------------------------------------------------------------------------
# Issue #122's readline wins: history persists across runs under PAA_HOME,
# and Tab completes the plain slash set. Both are terminal comfort state —
# in-memory editing already worked in-session; nothing crossed runs before.
# ---------------------------------------------------------------------------


def test_readline_history_persists_across_runs_under_paa_home(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """One run writes the history file; the next boots from it, idempotently.

    The exit write is the whole bounded history, never an append: the second
    run loads the line at boot and writes it back exactly once — a
    load-then-append design would grow the file by its own length every run.
    """
    readline = pytest.importorskip("readline")
    if not hasattr(readline, "clear_history"):  # pragma: no cover — GNU-only
        pytest.skip("readline.clear_history is GNU readline only")

    def loaded_lines() -> list[str]:
        """What a boot would fold in, measured through readline itself.

        The file's on-disk format escapes spaces (``\040``) and is not the
        contract; the lines the next run's ``read_history_file`` hands back
        are.
        """
        readline.clear_history()
        readline.read_history_file(str(tmp_path / "chat_history"))
        return [
            readline.get_history_item(i + 1)
            for i in range(readline.get_current_history_length())
        ]

    wiring = _FakeWiring(_FoldingService())
    wiring.home = tmp_path
    buffer = StringIO()
    console = Console(file=buffer, width=120, markup=False, force_terminal=False)
    readline.clear_history()
    try:
        readline.add_history("persisted prompt")
        chat = PlainChat(wiring, loop_thread, journal=Journal(None), console=console)
        _feed(monkeypatch, ["/quit"])
        chat.run()

        assert (tmp_path / "chat_history").is_file()
        assert loaded_lines() == ["persisted prompt"]

        readline.clear_history()
        chat2 = PlainChat(wiring, loop_thread, journal=Journal(None), console=console)
        _feed(monkeypatch, ["/quit"])
        chat2.run()

        # The second run loaded the line at boot and wrote the whole history
        # back exactly once — a load-then-append design would have grown it.
        assert loaded_lines() == ["persisted prompt"]
    finally:
        readline.clear_history()


def test_readline_history_stays_absent_without_a_home(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A wiring without a home (the test fakes, and nothing real) writes no file.

    The REPL's contract is comfort state *under PAA_HOME* — a stray file in
    the process CWD would be a different, undeclared contract.
    """
    pytest.importorskip("readline")

    chat = _chat(loop_thread, _FoldingService())  # _FakeWiring.home is None
    _feed(monkeypatch, ["/quit"])
    monkeypatch.chdir(tmp_path)
    chat.run()

    assert not (tmp_path / "chat_history").exists()


def test_slash_completer_offers_only_the_plain_slash_set() -> None:
    """Tab completes the slash set, and only the slash set.

    readline's protocol walks ``state`` 0..n until ``None``; a buffer that
    is not slash-led completes nothing — a message is not a command.
    """
    from paa.tui.chat.plain import _slash_completer

    assert _slash_completer("/m", 0) == "/memory"
    assert _slash_completer("/m", 1) == "/model"
    assert _slash_completer("/m", 2) is None
    # The full set for the bare slash, /details first (sorted, deterministic;
    # the /details command itself arrived from main with the 8b092839 merge,
    # /naming + /rename joined it with issue #62, /tasks + /gates with issue
    # #307, and /policy with issue #318) — twelve names, then ``None``.
    offers = [_slash_completer("/", state) for state in range(13)]
    assert offers == [
        "/details",
        "/gates",
        "/help",
        "/memory",
        "/model",
        "/naming",
        "/new",
        "/policy",
        "/quit",
        "/rename",
        "/sessions",
        "/tasks",
        None,
    ]
    assert _slash_completer("hello there", 0) is None
    assert _slash_completer("", 0) is None


def test_prime_readline_registers_the_completer_and_binds_tab() -> None:
    """_prime_readline wires the completer into the live readline instance."""
    readline = pytest.importorskip("readline")
    from paa.tui.chat.plain import _prime_readline, _slash_completer

    _prime_readline(None)
    assert readline.get_completer() is _slash_completer


# ---------------------------------------------------------------------------
# Main (post-divergence): diagnostics collapse until /details is asked for,
# and conversation logging is quieted unless debugging. Kept verbatim from
# the merge; unrelated to #122 but same file, same append point.
# ---------------------------------------------------------------------------


def test_diagnostics_are_collapsed_until_details_is_asked_for(loop_thread: Any) -> None:
    """A turn prints the conversation only; /details opens the diagnostics (#55)."""
    chat, out = _chat_with_output(loop_thread, _StreamShapeService(delay=0.0))
    chat._session_id = uuid.uuid4()

    chat._run_turn("hello")
    assert "the late reply" in out.getvalue()
    assert "budget" not in out.getvalue()
    assert "consulted" not in out.getvalue()

    chat._dispatch_slash("/details")
    assert "Details" in out.getvalue() and "budget" in out.getvalue()
    assert "consulted" not in out.getvalue()

    chat._dispatch_slash("/details full")
    assert "consulted" in out.getvalue()


@pytest.mark.parametrize(("level", "expected"), [("INFO", "WARNING"), ("DEBUG", None)])
def test_conversation_logging_is_quieted_unless_debugging(
    monkeypatch: pytest.MonkeyPatch, level: str, expected: str | None
) -> None:
    from paa.config import ObservabilitySettings
    from paa.observability import logging as paa_logging

    seen: list[str] = []
    monkeypatch.setattr(
        paa_logging, "configure_logging", lambda s: seen.append(s.log_level.upper())
    )
    paa_logging.quiet_for_conversation(ObservabilitySettings(log_level=level))
    assert seen == ([expected] if expected else [])


# ---------------------------------------------------------------------------
# Issue #64, M1: /details names the tools the last turn ran — with
# per-call status on ``full`` — and the failed-turn note names the attempted
# call. Same helper as the TUI's system line (render.tools_note), so the
# two surfaces cannot disagree about what a tool-using turn looks like.
# ---------------------------------------------------------------------------


class _ToolUsingService:
    """A service whose completed turn ran two tools, one of which failed."""

    async def create_session(self) -> uuid.UUID:
        return uuid.uuid4()

    async def send(
        self, session_id: Any, text: str, on_delta: Any = None, on_status: Any = None
    ) -> Any:
        return SimpleNamespace(
            turn_id="turn-tools",
            status=PipelineStatus.COMPLETED.value,
            reply="done",
            error=None,
            recalled_fact_ids=(),
            signal_ids=(),
            tokens_consumed=1,
            bundle_tokens=0,
            token_ceiling=0,
            skill_calls=("greeter", "echo"),
            skill_outcomes=(("greeter", "completed"), ("echo", "failed")),
        )


class _ToolRefusingService:
    """A service whose turn died mid-dispatch on the first tool call."""

    async def create_session(self) -> uuid.UUID:
        return uuid.uuid4()

    async def send(
        self, session_id: Any, text: str, on_delta: Any = None, on_status: Any = None
    ) -> Any:
        return SimpleNamespace(
            turn_id="turn-refused",
            status=PipelineStatus.FAILED.value,
            reply="",
            error="PermissionDeniedError: missing ['PERM_SANDBOX_RUN']",
            recalled_fact_ids=(),
            signal_ids=(),
            tokens_consumed=1,
            bundle_tokens=0,
            token_ceiling=0,
            skill_calls=("greeter",),
            skill_outcomes=(),
        )


# ---------------------------------------------------------------------------
# Session naming (#62): /rename, /naming, /new <name>, the boot --name, the
# named /sessions listing, and the auto-naming note — the plain surface's
# half of the feature the TUI carries.
# ---------------------------------------------------------------------------


class _NamingService:
    """A service fake that records the naming doors the loop calls."""

    work_tools: Any = None

    def __init__(self) -> None:
        self.created_with: str | None = None
        self.renamed: tuple[str, str] | None = None
        self.session_name: str | None = None
        self._named = False

    async def create_session(self, name: str | None = None) -> uuid.UUID:
        self.created_with = name
        return uuid.uuid4()

    async def rename_session(
        self, session_id: Any, name: str, source: str = "user"
    ) -> Any:
        self.renamed = (name, source)
        return SimpleNamespace(name=name, name_source=source)

    async def list_sessions(self) -> list[Any]:
        return []

    async def send(
        self, session_id: Any, text: str, on_delta: Any = None, on_status: Any = None
    ) -> Any:
        if on_delta is not None:
            await on_delta(f"echo: {text}")
        # The real service names the session on THIS turn only; the fake
        # mirrors that, so the note-under-test (printed once) is honest.
        named_this_turn = None
        if self.session_name is not None and not self._named:
            self._named = True
            named_this_turn = self.session_name
        return SimpleNamespace(
            turn_id="turn-1",
            status=PipelineStatus.COMPLETED.value,
            reply=f"echo: {text}",
            error=None,
            recalled_fact_ids=(),
            signal_ids=(),
            tokens_consumed=1,
            bundle_tokens=0,
            skill_calls=(),
        skill_outcomes=(),
        token_ceiling=0,
            session_name=named_this_turn,
        )


class _ToolRefusingService:
    """A service whose turn died mid-dispatch on the first tool call."""

    async def create_session(self) -> uuid.UUID:
        return uuid.uuid4()

    async def send(
        self, session_id: Any, text: str, on_delta: Any = None, on_status: Any = None
    ) -> Any:
        return SimpleNamespace(
            turn_id="turn-refused",
            status=PipelineStatus.FAILED.value,
            reply="",
            error="PermissionDeniedError: missing ['PERM_SANDBOX_RUN']",
            recalled_fact_ids=(),
            signal_ids=(),
            tokens_consumed=1,
            bundle_tokens=0,
            token_ceiling=0,
            skill_calls=("greeter",),
            skill_outcomes=(),
        )


def test_details_names_the_turns_tool_calls_with_status(
    loop_thread: Any,
) -> None:
    """/details carries the tools segment; ``full`` lists per-call status."""
    chat, out = _chat_with_output(loop_thread, _ToolUsingService())
    chat._session_id = uuid.uuid4()

    chat._run_turn("use the tools")

    chat._dispatch_slash("/details")
    rendered = out.getvalue()
    assert "tools 2 (greeter, echo: failed)" in rendered

    chat._dispatch_slash("/details full")
    rendered = out.getvalue()
    assert "▸ tool greeter — completed" in rendered
    assert "▸ tool echo — failed" in rendered
    # One journal row per dispatched call, with its outcome.
    tool_rows = [row for row in chat._journal.ring if row.get("event") == "chat.tool_call"]
    assert [(row.get("skill"), row.get("outcome")) for row in tool_rows] == [
        ("greeter", "completed"),
        ("echo", "failed"),
    ]
    assert any(
        row.get("event") == "chat.turn_completed" and row.get("tools") == 2
        for row in chat._journal.ring
    )


def test_a_failed_turn_names_the_attempted_tool(loop_thread: Any) -> None:
    """A refusal raises out of the dispatch: the failure note names the call."""
    chat, out = _chat_with_output(loop_thread, _ToolRefusingService())
    chat._session_id = uuid.uuid4()

    chat._run_turn("use the tools")

    rendered = out.getvalue()
    assert "✗ turn failed — PermissionDeniedError" in rendered
    assert "tools 1 attempted (greeter)" in rendered

    chat._dispatch_slash("/details full")
    rendered = out.getvalue()
    assert "▸ tool greeter — attempted (turn failed)" in rendered


class _FakeDoor:
    """The work door surface run() touches: the late-bound confirm."""

    def __init__(self) -> None:
        self.confirm: Any = None

    def bind_confirm(self, confirm: Any) -> None:
        self.confirm = confirm


class _DoorAwareService:
    """create_session works; the service exposes a work-tools door."""

    def __init__(self) -> None:
        self.work_tools = _FakeDoor()

    async def create_session(self) -> uuid.UUID:
        return uuid.uuid4()

    async def list_sessions(self) -> list[Any]:
        return []


def test_run_binds_the_plain_consent_to_the_work_door(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A workspace-bound wiring means the plain loop owns the ASK half:
    run() binds its y/N read as the door's confirm before serving turns."""
    service = _DoorAwareService()
    chat = _chat(loop_thread, service)
    _feed(monkeypatch, ["/quit"])

    chat.run()

    assert service.work_tools.confirm == chat._confirm_tool_call


def test_run_requires_service_to_expose_work_tools_attribute(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #432: reading ChatService.work_tools directly fails loudly on a
    contract mismatch instead of silently falling back to _deny_confirm."""

    class _MissingDoorService:
        async def create_session(self) -> uuid.UUID:
            return uuid.uuid4()

        async def list_sessions(self) -> list[Any]:
            return []

    chat = _chat(loop_thread, _MissingDoorService())
    _feed(monkeypatch, ["/quit"])

    with pytest.raises(AttributeError, match="work_tools"):
        chat.run()


def _out(chat: PlainChat) -> str:
    return chat._console.file.getvalue()  # type: ignore[attr-defined]


def test_plain_rename_sets_and_reports_the_name(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _NamingService()
    chat = _chat(loop_thread, service)
    _feed(monkeypatch, ["/rename apollo planning", "/rename", "/quit"])

    chat.run()

    out = _out(chat)
    assert service.renamed == ("apollo planning", "user")
    assert "session renamed to 'apollo planning'" in out
    assert "session name: apollo planning" in out
    assert "set by you" in out


def test_plain_rename_whitespace_is_the_bare_form(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _NamingService()
    chat = _chat(loop_thread, service)
    _feed(monkeypatch, ["   /rename   \t ", "/quit"])

    chat.run()

    assert service.renamed is None
    assert "session name: (unnamed)" in _out(chat)


def test_plain_new_with_a_name_creates_a_named_lineage(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _NamingService()
    chat = _chat(loop_thread, service)
    _feed(monkeypatch, ["/new fresh start", "/quit"])

    chat.run()

    assert service.created_with == "fresh start"
    assert "named 'fresh start'" in _out(chat)


def test_plain_boot_name_is_spent_on_the_session(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``paa chat --plain --name`` reaches the same door (the constructor
    hands it to the setup the way the TUI does)."""
    service = _NamingService()
    wiring = _FakeWiring(service)
    console = Console(file=StringIO(), width=120, markup=False, force_terminal=False)
    chat = PlainChat(wiring, loop_thread, name="boot name", console=console,
                     journal=Journal(None))
    _feed(monkeypatch, ["/quit"])

    chat.run()

    assert service.created_with == "boot name"


def test_the_plain_consent_reads_y_and_n(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bound read answers the ASK: y/yes allow, anything else (and an
    unreadable prompt) refuses — a prompt that cannot be answered must
    not silently approve."""
    chat = _chat(loop_thread, _DoorAwareService())

    async def ask(answer: str | None) -> bool:
        if answer is None:
            monkeypatch.setattr(
                "builtins.input",
                lambda *_a, **_k: (_ for _ in ()).throw(EOFError),
            )
        else:
            _feed(monkeypatch, [answer])
        return await chat._confirm_tool_call("bash", {"command": "ls"}, "ask mode")

    assert asyncio.run_coroutine_threadsafe(ask("y"), loop_thread).result(10)
    assert asyncio.run_coroutine_threadsafe(ask("yes"), loop_thread).result(10)
    assert not asyncio.run_coroutine_threadsafe(ask("n"), loop_thread).result(10)
    assert not asyncio.run_coroutine_threadsafe(ask(""), loop_thread).result(10)
    assert not asyncio.run_coroutine_threadsafe(ask(None), loop_thread).result(10)
    out = chat._console.file.getvalue()
    assert "bash wants to run" in out
    assert "allow? [y/N]" in out
    # Issue #314's acceptance criterion on the plain surface: the args line
    # renders the command text itself (full non-secret values, the "shown
    # locally only — not stored" label), not the ledger's redacted preview.
    assert "args (shown locally only — not stored): bash(command=ls)" in out


def test_the_plain_consent_marks_an_over_budget_args_line(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A giant args line is cut with a visible marker on the plain surface.

    ``sanitize`` alone stops emitting at ``MAX_TEXT_CHARS`` with no sign,
    so an operator approving a 150k-char ``write_file`` body would read a
    silently-truncated prefix as the whole argument — the nominal-consent
    harm issue #314 exists to remove. The consent line renders through
    ``sanitize_tool_args`` instead, and pinning that on the surface (not
    only on the helper) is what keeps a revert to plain ``sanitize`` from
    passing the suite.
    """
    chat = _chat(loop_thread, _DoorAwareService())
    giant = "echo " + "a" * 150_000
    rendered = f"bash(command={giant})"
    _feed(monkeypatch, ["n"])

    async def refuse() -> bool:
        return await chat._confirm_tool_call("bash", {"command": giant}, "ask mode")

    assert not asyncio.run_coroutine_threadsafe(refuse(), loop_thread).result(10)
    # The console folds the line at its width; with the fold's newlines
    # removed, the args line — everything before the raw prompt — ends in
    # the marker. The 10 s wait doubles as the guard on the quadratic
    # default highlighter the line opts out of (``_print_dim``).
    shown = chat._console.file.getvalue().replace("\n", "")
    args_line = shown.split("allow? [y/N]", 1)[0]
    assert "args (shown locally only — not stored): bash(command=echo " in args_line
    assert args_line.rstrip().endswith(f"… [truncated; {len(rendered)} chars total]")


def test_plain_naming_shows_and_switches_the_mode(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _NamingService()
    chat = _chat(loop_thread, service)
    _feed(monkeypatch, ["/naming", "/naming auto", "/naming banana", "/quit"])

    chat.run()

    out = _out(chat)
    assert "session naming: manual" in out
    assert "session naming set to auto" in out
    assert "unknown naming mode 'banana'" in out
    assert chat._wiring.settings.session_naming == "auto"


def test_plain_auto_naming_stays_silent(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = _NamingService()
    service.session_name = "apollo planning"
    chat = _chat(loop_thread, service)
    _feed(monkeypatch, ["hello", "again", "/quit"])

    chat.run()

    out = _out(chat)
    assert "session named 'apollo planning' (auto)" not in out


class _ListingService(_NamingService):
    """/sessions with one named and one unnamed session."""

    async def list_sessions(self) -> list[Any]:
        return [
            SimpleNamespace(
                session_id=uuid.UUID(int=1),
                created_at=None,
                status="active",
                scope="personal",
                model="echo",
                cross_session_episodic=False,
                turns_proposed=1,
                turns_completed=1,
                turns_failed=0,
                turns_cancelled=0,
                tokens_consumed=7,
                name="apollo planning",
                name_source="model",
            ),
            SimpleNamespace(
                session_id=uuid.UUID(int=2),
                created_at=None,
                status="active",
                scope="personal",
                model="echo",
                cross_session_episodic=False,
                turns_proposed=0,
                turns_completed=0,
                turns_failed=0,
                turns_cancelled=0,
                tokens_consumed=0,
                name=None,
                name_source=None,
            ),
        ]


def test_plain_sessions_listing_leads_with_the_name(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    chat = _chat(loop_thread, _ListingService())
    _feed(monkeypatch, ["/sessions", "/quit"])

    chat.run()

    out = _out(chat)
    assert "▸ apollo planning · auto · session 00000000-000…" in out
    assert "▸ session 00000000-000…" in out  # the unnamed one is unchanged


# ---------------------------------------------------------------------------
# Issue #307: the plain surface's /tasks and /gates — the open set as lines.
# ---------------------------------------------------------------------------


class _OpenWorkWiring(_FakeWiring):
    """Fake wiring whose ``open_tasks``/``open_gates`` serve the listing rows."""

    def __init__(self, tasks: list[Any], gates: list[Any]) -> None:
        super().__init__(service=None)
        self._tasks = tasks
        self._gates = gates

    async def open_tasks(self) -> list[Any]:
        return self._tasks

    async def open_gates(self) -> list[Any]:
        return self._gates


def _open_work_chat(
    loop: Any, tasks: list[Any], gates: list[Any]
) -> PlainChat:
    wiring = _OpenWorkWiring(tasks, gates)
    console = Console(file=StringIO(), width=120, markup=False, force_terminal=False)
    return PlainChat(wiring, loop, journal=Journal(None), console=console)


def test_slash_tasks_lists_the_open_set(loop_thread: Any) -> None:
    """``/tasks`` — id, phase and goal, so no correlation id is needed (#307)."""
    chat = _open_work_chat(
        loop_thread,
        tasks=[
            SimpleNamespace(
                correlation_id=str(uuid.uuid4()),
                phase="AWAITING_HUMAN",
                goal="ship the release",
                requester=None,
            )
        ],
        gates=[],
    )

    _drive(loop_thread, chat._show_open_tasks())

    out = _out(chat)
    assert "OPEN TASKS — newest first" in out
    assert "AWAITING_HUMAN" in out
    assert "ship the release" in out


def test_slash_gates_lists_the_question_and_waiting_age(loop_thread: Any) -> None:
    """``/gates`` — the question itself, plus role and waiting age (#307)."""
    chat = _open_work_chat(
        loop_thread,
        tasks=[],
        gates=[
            SimpleNamespace(
                correlation_id=str(uuid.uuid4()),
                role="worker",
                question="which region should the deploy target?",
                age_seconds=125.0,
            )
        ],
    )

    _drive(loop_thread, chat._show_open_gates())

    out = _out(chat)
    assert "OPEN GATES — longest-waiting first" in out
    assert "worker: which region should the deploy target?" in out
    assert "waiting 2m" in out


def test_slash_tasks_and_gates_state_the_empty_case(loop_thread: Any) -> None:
    """An empty open set answers with the honest note, not silence."""
    chat = _open_work_chat(loop_thread, tasks=[], gates=[])

    _drive(loop_thread, chat._show_open_tasks())
    _drive(loop_thread, chat._show_open_gates())

    out = _out(chat)
    assert "no open tasks" in out
    assert "no gates waiting" in out


def test_slash_tasks_and_gates_are_in_the_dispatched_set(
    loop_thread: Any,
) -> None:
    """The dispatch table routes both commands (not just the help listing)."""
    chat = _open_work_chat(
        loop_thread,
        tasks=[
            SimpleNamespace(
                correlation_id=str(uuid.uuid4()),
                phase="QUEUED",
                goal="queued goal",
                requester="devansh",
            )
        ],
        gates=[],
    )

    chat._dispatch_slash("/tasks")

    out = _out(chat)
    assert "queued goal" in out
    assert "requester devansh" in out
# Issue #318: the plain surface speaks the same plain vocabulary as the
# rewritten microcopy, and the door the POLICY tail advertises opens here.
# ---------------------------------------------------------------------------


def test_policy_is_in_the_plain_set_and_names_the_mode_and_the_door_out(
    loop_thread: Any,
) -> None:
    """/policy renders the active permission mode, in plain terms (#318).

    The POLICY microcopy's tail says "see the active policy with /policy" —
    on this surface the door has to open, not answer "unknown command".
    The rendering mirrors the TUI policy screen's grants block: the
    permission mode, the session fence, the capabilities minted per turn,
    and the env key that actually changes the mode.
    """
    chat, out = _chat_with_output(loop_thread, _FoldingService())

    chat._dispatch_slash("/policy")

    rendered = out.getvalue()
    assert "unknown command '/policy'" not in rendered
    assert "policy in effect — permission mode: ask" in rendered
    assert "session fence: isolated" in rendered
    assert "recall, remember, think" in rendered
    assert "PAA_POLICY__MODE" in rendered
    # The command is journaled like every slash this surface dispatches.
    assert any(
        row.get("event") == "ui.slash" and row.get("command") == "/policy"
        for row in chat._journal.ring
    )


def test_the_open_breaker_refusal_is_plain_terms(
    loop_thread: Any,
) -> None:
    """The paused-models refusal speaks plain terms, not the breaker's name (#318).

    The shared MODEL_RETRYABLE microcopy already says the app "pauses model
    calls; /doctor resumes them" — the gate a paused surface renders for the
    next turn must describe the same mechanism with the same words. This
    surface has no /doctor, so the recovery doors it names are the ones it
    owns: /model echo, or restarting the chat.
    """
    chat, out = _chat_with_output(loop_thread, _FoldingService())
    chat._wiring.resilient.breaker_open = True  # type: ignore[attr-defined]
    chat._session_id = uuid.uuid4()

    chat._run_turn("hello")

    rendered = out.getvalue()
    assert "model calls are paused — 3 turns in a row failed" in rendered
    assert "/model echo for the offline path, or restart paa chat" in rendered
    assert "circuit" not in rendered
    assert chat._turn_fut is None  # refused at the gate: no turn was submitted
