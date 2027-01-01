"""The chat cold-start import budget (SPEC 2 §3.2 checklist, "Startup").

The checklist's first line is a budget, not a wish: "Startup: < 2 s cold
(lazy model/LLM imports — pattern already proven in ``cli/main.py``) ...
measured, asserted in CI perf smoke." This file is that measurement for the
import-time half of the budget — and, since the P3 remediation, the
*contract* half too: a wall clock cannot tell an import-heavy module from a
busy host (a fast host passes while the documented violation is present; a
slow host fails for a reason the assertion cannot diagnose), so the
forbidden-import contract is asserted **inside** each measured subprocess
(``_GRAPH_PROBE``) and the wall clock stays only as a demoted secondary
smoke, calibrated against the host's own baseline so it fails only when the
machine is quiet enough for the measurement to mean something.

The two modules measured are the two ways a turn is driven without the TUI
framework:

* ``paa.tui.chat.plain`` — the ``--plain`` fallback loop. It must never
  import Textual (that is its contract, stated in its docstring), and it
  must never pay for the runtime stack either: ``paa.cli.chat`` imports it
  lazily, and an import that pulled :mod:`paa.runtime` would make every
  ``--plain`` start pay for SQLite, the ledger and the model layer before
  the first prompt. The runtime half of that contract is still violated
  today (``plain.py``'s module-scope imports pull ``paa.runtime`` through
  ``paa.chat.loop`` / ``paa.chat.session`` / ``paa.tui.chat.errors``), so
  it is pinned as a visible xfail below with its documented promotion path
  — the laziness refactor lives in plain.py/loop.py/session.py, which are
  not this workstream's files. When it lands, move ``"paa.runtime"`` into
  the plain row of ``COLD_MODULES`` and delete the pin.
* ``paa.cli.chat`` — the chat sub-app itself. Module scope builds only a
  Typer object; the TUI import, the runtime build and the model wiring all
  stay behind the command callback (clean on both names — pinned by the
  same probe).

Two more pins live here because they guard the same startup surface the
budget exists to protect:

* ``test_startup_focus_lands_on_the_prompt`` — the TUI's first interaction:
  the keyboard must land on the prompt (not the MessageStream, which
  Textual's ``AUTO_FOCUS = "*"`` would pick) with no manual ``focus()``
  anywhere in the test — the old smoke's own focus call masked the defect.
* ``test_completion_toast_renders_a_bracket_tag_reply_literally`` — the
  completion toast renders arbitrary model output literally
  (``App.notify(markup=False)``) instead of crashing the app on a stray
  closing tag. The notification system is enabled for this test
  (``run_test(notifications=True)``): the default headless harness has it
  off, which is exactly why the shipped smoke never saw the crash.
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
import time
from pathlib import Path
from typing import Final

import pytest
from textual.widgets._toast import Toast

from paa.chat.loop import EchoChatModel
from paa.config import ChatSettings
from paa.core.types import PermissionMode
from paa.ledger.store import LedgerStore
from paa.memory.creator import MemoryCreator
from paa.storage.coldlake.cas import ContentAddressedStore
from paa.storage.coldlake.signals import SignalRepository
from paa.storage.relational.database import Database
from paa.tui.chat.app import ChatApp
from paa.tui.chat.wiring import ChatWiring

#: The cold-start import budget in seconds (SPEC 2 §3.2). Generous on
#: purpose — see the module docstring for why 2.0 and not 0.5.
BUDGET_SECONDS: Final = 2.0

#: The modules that must stay import-light, each with the names that may
#: never appear in ``sys.modules`` after their import — the contract the
#: wall clock cannot measure. The plain row's forbidden set is only
#: ``textual`` today because the runtime half is the documented known gap
#: pinned (honestly) by the xfail below; promotion moves ``"paa.runtime"``
#: into that row.
COLD_MODULES: Final[tuple[tuple[str, tuple[str, ...]], ...]] = (
    ("paa.tui.chat.plain", ("textual",)),
    ("paa.cli.chat", ("textual", "paa.runtime")),
    ("paa.tui.opentui_launcher", ("textual", "fastapi")),
)

#: The import-graph probe, run *inside* the measured subprocess: import the
#: module, then fail naming any forbidden module the import left behind.
#: This is the deterministic half of the budget — the half a wall clock
#: cannot measure.
_GRAPH_PROBE: Final = (
    "import importlib, sys\n"
    "module = {module!r}\n"
    "importlib.import_module(module)\n"
    "left = [name for name in {forbidden} if name in sys.modules]\n"
    "assert not left, (\n"
    "    f'{{module}} pulled forbidden modules at import time: {{left}} — '\n"
    "    'make the import lazy instead of raising the budget')\n"
)

#: The dominant third-party import on the measured path (the round-2
#: finding's own diagnosis: a loaded host pays seconds for it before any
#: paa code runs). It calibrates the demoted wall-clock smoke: the smoke
#: asserts the 2.0 s ceiling only when the host's own baseline shows the
#: machine quiet (baseline well under the budget); otherwise it yields,
#: with the measurement recorded in the skip reason — the exact false-red
#: (host speed mistaken for import-heaviness) the demotion exists to
#: avoid. The probe contract has no such escape: it is load-independent
#: by construction.
_HOST_BASELINE_MODULE: Final = "structlog"

#: Wall-clock poll budget for the Pilot tests (generous for loaded hosts;
#: the assertions inside are what carries the contract).
_PILOT_TIMEOUT_SECONDS: Final = 30.0

async def _wait_for_setup(app: ChatApp) -> None:
    """Await the automatic ChatScreen mount worker before Pilot teardown."""
    chat = app.chat_screen
    assert chat is not None
    await asyncio.wait_for(
        chat.workers.wait_for_complete(), timeout=_PILOT_TIMEOUT_SECONDS
    )



def _wiring(
    ledger: LedgerStore, db: Database, paa_home: Path, tmp_path: Path
) -> ChatWiring:
    """The offline echo wiring — the same harness every chat-TUI test uses."""
    return ChatWiring.from_parts(
        ledger=ledger,
        db=db,
        creator=MemoryCreator(db),
        settings=ChatSettings(),
        signals=SignalRepository(db, ContentAddressedStore(tmp_path / "cold")),
        home=paa_home,
        permission_mode=PermissionMode.ASK,
        model=EchoChatModel(),
    )


def _run_probe(command: list[str]) -> subprocess.CompletedProcess[bytes]:
    """One cold subprocess run; the caller reads the wall clock around it."""
    return subprocess.run(command, capture_output=True, check=False)


@pytest.mark.slow
@pytest.mark.parametrize(
    ("module", "forbidden"), COLD_MODULES, ids=[row[0] for row in COLD_MODULES]
)
def test_import_stays_under_the_cold_start_budget(
    module: str, forbidden: tuple[str, ...]
) -> None:
    """The import-graph contract holds; the wall clock stays a cheap smoke.

    The forbidden-name assertion runs inside the measured subprocess — it
    is the contract, and it fails naming exactly which module leaked. The
    wall clock is the demoted secondary: over the 2.0 s ceiling it fails
    only when the host's own baseline import shows the machine quiet
    enough for the measurement to be about the code and not the load.
    """
    started = time.perf_counter()
    proc = _run_probe(
        [sys.executable, "-c", _GRAPH_PROBE.format(module=module, forbidden=repr(forbidden))]
    )
    elapsed = time.perf_counter() - started

    assert proc.returncode == 0, proc.stderr.decode(errors="replace")

    baseline_started = time.perf_counter()
    baseline = _run_probe([sys.executable, "-c", f"import {_HOST_BASELINE_MODULE}"])
    baseline_elapsed = time.perf_counter() - baseline_started
    assert baseline.returncode == 0, baseline.stderr.decode(errors="replace")

    if baseline_elapsed >= BUDGET_SECONDS / 8:
        pytest.skip(
            f"host baseline `import {_HOST_BASELINE_MODULE}` took "
            f"{baseline_elapsed:.2f}s and the measured import {elapsed:.2f}s "
            f"— baseline >= {BUDGET_SECONDS / 8:.2f}s means the host is too "
            "loaded for the wall-clock smoke to mean anything; the "
            "import-graph contract above is the load-independent assertion"
        )

    # The first (probe) run is the cold measurement; the baseline run only
    # calibrates it, so `elapsed` is the number the budget talks about.
    assert elapsed < BUDGET_SECONDS, (
        f"`import {module}` took {elapsed:.2f}s — over the {BUDGET_SECONDS}s "
        "cold-start budget (SPEC 2 §3.2), on a host whose own baseline is "
        f"{baseline_elapsed:.2f}s. Something became import-heavy at module "
        "scope; make it lazy instead of raising the budget."
    )


@pytest.mark.slow
@pytest.mark.xfail(
    reason=(
        "plain.py's module-scope imports (paa.chat.loop / paa.chat.session / "
        "paa.tui.chat.errors) still pull paa.runtime at import time; the "
        "laziness refactor lands in WS-09's files. Promotion: move "
        "'paa.runtime' into the plain row of COLD_MODULES and delete this pin."
    ),
    strict=False,
)
def test_plain_imports_stay_off_the_runtime_stack() -> None:
    """The plain loop must not pay for the runtime stack before the prompt.

    Deliberate, documented pin of the known gap: the probe asserts the
    full contract (no ``paa.runtime``, no ``textual``) and fails today on
    the runtime half — the xfail makes the gap visible instead of letting
    a fast wall clock hide it. ``strict=False`` keeps the promotion
    (XPASS) non-fatal until the COLD_MODULES row takes over.
    """
    proc = _run_probe(
        [
            sys.executable,
            "-c",
            _GRAPH_PROBE.format(
                module="paa.tui.chat.plain",
                forbidden=("paa.runtime", "textual"),
            ),
        ]
    )
    assert proc.returncode == 0, proc.stderr.decode(errors="replace")


async def test_startup_focus_lands_on_the_prompt(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """At startup the keyboard lands on the prompt — with no manual focus().

    Textual's ``AUTO_FOCUS = "*"`` focuses the first focusable widget in
    DOM order — the MessageStream (a focusable ScrollView ahead of the
    prompt) — which leaves typing dead until Tab. ``setup_session`` ends
    with ``chat.prompt.focus()``; this pin polls for the focus settling
    and never calls ``focus()`` itself (the old smoke's manual call is
    exactly what masked the defect).
    """
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        deadline = time.monotonic() + _PILOT_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            chat = app.chat_screen
            if chat is not None and app.focused is chat.prompt:
                break
        chat = app.chat_screen
        assert chat is not None
        assert app.focused is chat.prompt
        await _wait_for_setup(app)


async def test_completion_toast_renders_a_bracket_tag_reply_literally(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """A ``[/bold]`` reply reaches the toast literally; the app stays up.

    ``_announce`` passes ``markup=False`` — Textual's explicit contract
    for untrusted content. Pre-fix, the toast rendered the reply through
    ``Content.from_markup`` (the ``markup=True`` default), which raised
    MarkupError inside the compositor and took the whole TUI down. The
    toast is rendered here directly — the exact line that crashed.
    """
    wiring = _wiring(ledger, db, paa_home, tmp_path)
    app = ChatApp(wiring)
    async with app.run_test(notifications=True) as pilot:
        deadline = time.monotonic() + _PILOT_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if await wiring.service.list_sessions():
                break
        chat = app.chat_screen
        assert chat is not None
        chat.prompt.focus()
        await pilot.pause()
        # A stray closing tag in the reply (the echo answers verbatim; the
        # tail keeps the line from parsing as an echo section header, so the
        # reply is non-empty) — the shape that crashed the app pre-fix.
        await pilot.press(*"[/bold] stays literal")
        await pilot.press("enter")

        toasts: list[Toast] = []
        deadline = time.monotonic() + _PILOT_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            toasts = list(app.screen.query(Toast))
            if toasts and app._exception is None:
                messages = chat.stream.messages()
                if any(
                    role == "assistant" and "[/bold]" in text
                    for role, text in messages
                ):
                    break

        assert toasts, "the completion toast never mounted"
        assert app._exception is None, repr(app._exception)
        notification = toasts[0]._notification
        assert notification.markup is False
        assert "[/bold]" in notification.message
        toasts[0].render()
        assert app._exception is None

        task = app._turn_task
        if task is not None:
            await asyncio.wait_for(task, timeout=_PILOT_TIMEOUT_SECONDS)
        await _wait_for_setup(app)
