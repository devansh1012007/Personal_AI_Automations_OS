"""The interactive driver — polls the runtime and renders the dashboard.

What the runner owns:

* the :class:`Runtime` (built once at start, closed once at exit)
* a :class:`rich.console.Console` (to stdout)
* one command line at a time read from stdin via a *daemon* worker thread so
  the asyncio loop is never blocked on terminal input — and deliberately never
  an executor thread, whose non-daemon CPython >= 3.9 workers are joined at
  teardown and would pin process exit on a read still blocked in ``input()``
  (see :func:`_read_on_daemon_thread` for the full contract)

Every iteration:

1. gather rows + info into a :class:`Snapshot`, render the dashboard
2. read one command line (a DRIVE runs as a loop-owned :class:`asyncio`
   task in the background, so the loop is never parked inside
   ``rt.run`` — commands and redraws keep being served while the agent
   runs, and the run stays observable and cancellable, issue #119)
3. dispatch it (pure) then execute any side effect (``new`` / ``drive`` /
   ``gate``) against the runtime
4. render inline panels for ``status`` / ``ledger`` / ``doctor`` / ``help``
5. sleep a beat before repeating

The dashboard is a stable snapshot while the operator is typing. It is
redrawn after each command, never concurrently with a blocking stdin read;
this avoids moving the prompt or appending repeated dashboard copies to the
terminal scrollback. On a terminal the redraw is in place: after a first
full-screen clear, each later render erases only the rows the previous one
occupied, so the command output printed below the dashboard survives every
refresh instead of being wiped a beat later (issue #211). The loop ends on
``q``/``:quit``, on EOF (Ctrl-D), or on Ctrl+C at the prompt.

Side effects produce a message (``output = await _execute(...)``); display
results are :class:`rich.console.Group` panels returned from a helper. Both get
printed between dashboard redraws, so the operator always sees fresh state when
they type a command.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import signal
import threading
import uuid
from collections.abc import Callable
from typing import Any, NamedTuple

import structlog
from rich.console import Console, Group, RenderableType
from rich.control import Control

# ControlType is *defined* in rich.segment (rich.control re-imports it);
# mypy's strict no-implicit-reexport only accepts the defining module.
from rich.segment import ControlType
from rich.text import Text

from paa import __version__
from paa.core.approver import asserted_approver
from paa.core.types import ComplexityModality, CorrelationId, EventType
from paa.improvement.reflection import reflection_health
from paa.ledger.replay import TaskPhase
from paa.ledger.replay import project as project_lineage
from paa.models.base import redact
from paa.pipelines.base import (
    RUN_ROLLUP_COMPLETED,
    rollup_suffix,
    step_rollup_label,
)
from paa.sandbox.base import collect_sandbox_facts
from paa.tui.dashboard import (
    render_dashboard,
    render_doctor,
    render_help,
    render_ledger,
    render_status,
)
from paa.tui.dispatcher import CommandKind, CommandResult, dispatch
from paa.tui.snapshot import CorrelationRow, Snapshot
from paa.tui.theme import DEFAULT_THEME, Theme

__all__ = ["build_panel_fields", "run_tui"]

log = structlog.get_logger(__name__)

# Keep the pause between command responses without refreshing while stdin is
# active. The dashboard is redrawn after the next command is received.
INLINE_PAUSE_SECONDS = 0.25

# PLAN:integration-fix:P006 — bound on how many open lineages a panel scans
# per build. The dashboard rebuilds for each completed command; an unbounded
# per-row scan would grow without limit as open tasks grow. The counts panel
# is a single bounded COUNT query (see FactRepository.count_facts_by_domain)
# and is not subject to this limit.
_PANEL_SCAN_LIMIT = 50


async def _gather_rows(
    rt: Any, *, errors: list[str] | None = None
) -> list[CorrelationRow]:
    """Gather active rows and report read/projection failures separately."""
    rows: list[CorrelationRow] = []
    failures = errors if errors is not None else []
    try:
        if hasattr(rt.ledger, "read_correlation"):
            from paa.ledger.recovery import open_task_correlations

            heads = await open_task_correlations(
                rt.ledger,
                limit=_PANEL_SCAN_LIMIT,
                newest_first=True,
                page_size=1_000,
                max_scanned=1_000,
            )
            # Select the freshest N tasks within a 1,000-lineage scan budget,
            # then preserve the table's previous oldest-to-newest display order.
            heads.reverse()
        else:
            # Minimal test doubles expose only the old head-list contract.
            heads = await rt.ledger.open_correlations()
    except Exception as exc:  # pragma: no cover - defensive
        log.warning("tui.rows_failed", error=str(exc))
        failures.append(f"ledger read failed ({type(exc).__name__})")
        return rows
    for head in heads:
        cid = _correlation_id_of(head)
        try:
            proj = await project_lineage(rt.ledger, cid)
        except Exception as exc:  # pragma: no cover - surface in .errors
            log.warning("tui.project_failed", correlation_id=str(cid), error=str(exc))
            failures.append(
                f"lineage {str(cid)[:8]} projection failed ({type(exc).__name__})"
            )
            continue
        mod = proj.modality or ComplexityModality.STANDARD
        request = proj.request or {}
        goal_text = (
            str(request.get("goal") or "")
            if isinstance(request, dict)
            else str(request)
        )
        goal = goal_text[:60]
        rows.append(
            CorrelationRow(
                correlation_id=CorrelationId(cid),
                phase=proj.phase,
                modality=mod,
                attempts=proj.attempts,
                tokens_consumed=proj.tokens_consumed,
                created_at=(
                    proj.created_at.strftime("%H:%M:%S")
                    if proj.created_at
                    else None
                ),
                goal_preview=goal + ("…" if len(goal) == 60 else ""),
            )
        )
    return rows


async def _build_info(
    settings: Any, rt: Any, *, errors: list[str] | None = None
) -> dict[str, Any]:
    sandbox = rt.sandbox
    # The TUI and the CLI must not disagree about the same fact. The CLI
    # probes the backend before it renders the isolation level, because the
    # level is derived from the probe; the TUI has to do the same or it
    # reports a stale "not probed" forever.
    #
    # The collector is the *same* one the CLI uses, so a failed diagnostic is
    # normalised identically on both surfaces. Doing it here instead would
    # put the two back on the "one of them lies" footing that the shared
    # renderer exists to prevent — and would let a backend that breaks its
    # own contract take the TUI down.
    sandbox_facts: dict[str, Any] = {}
    if sandbox is not None:
        sandbox_facts = await collect_sandbox_facts(sandbox)
        if sandbox_facts.get("diagnostic_error"):
            log.warning(
                "tui.sandbox_diagnostics_failed", error=sandbox_facts["diagnostic_error"]
            )
    # Same head-vs-id contract _gather_rows honours (WS-H11): the real
    # LedgerStore returns CorrelationHead objects and ``str(head)`` is its
    # ``__repr__`` (``CorrelationHead(<uuid> v<n> <event>)``), not the id. The
    # info dict feeds the dashboard "open tasks" row and the ``/health``
    # mirror, which consume id strings.
    try:
        if hasattr(rt.ledger, "read_correlation"):
            from paa.ledger.recovery import open_task_correlations

            heads = await open_task_correlations(rt.ledger, limit=None)
        else:
            heads = await rt.ledger.open_correlations()
        open_tasks = [str(_correlation_id_of(head)) for head in heads]
    except Exception as exc:  # pragma: no cover - defensive
        log.warning("tui.open_tasks_failed", error=str(exc))
        open_tasks = []
        failures = errors if errors is not None else []
        failure = f"ledger read failed ({type(exc).__name__})"
        if failure not in failures:
            failures.append(failure)
    # REV-W4 R-W4-003: the doctor mirror's three reflection keys. The CLI
    # doctor renders reflection_health(settings.home, enabled=...), and the
    # TUI renders the same helper's output through the shared formatter, so
    # the two surfaces answer about the same home. A settings object without
    # a reflection block (e.g. the injected test fakes) reads as disabled —
    # the ReflectionSettings default — rather than breaking the 2s tick.
    _reflection = getattr(settings, "reflection", None)
    _enabled = getattr(_reflection, "enabled", False)
    _health = reflection_health(settings.home, enabled=bool(_enabled))
    return {
        # The CLI doctor prints __version__ directly (cli/main.py); the TUI
        # mirror reads this key, so the two surfaces answer the same version
        # and the doctor's "?" fallback stays only for hand-built dicts.
        "version": __version__,
        "home": str(settings.home),
        "policy_mode": settings.policy.mode.value,
        # The live substrate, not the configured one — see the note on the
        # doctor's relational row.
        "relational": type(rt.db).__name__,
        "vector_store": rt.vector_store,
        "graph_store": rt.graph_store,
        "queue": rt.queue,
        "model_router": rt.model_router,
        "sandbox": sandbox,
        "sandbox_facts": sandbox_facts,
        "open_tasks": open_tasks,
        "reflection_enabled": _health["enabled"],
        "reflection_last_run_age_days": _health["last_run_age_days"],
        "reflection_stale": _health["stale"],
    }


def _correlation_id_of(head: Any) -> Any:
    """The uuid inside an ``open_correlations`` entry, or the entry itself.

    ``LedgerStore.open_correlations`` returns :class:`CorrelationHead`
    (``head.correlation_id``), while the test fake returns plain id strings.
    Both are accepted so the panel builders work against the real ledger and
    the fakes without a special case per caller.
    """
    return getattr(head, "correlation_id", head)


async def _memory_browser_counts(rt: Any) -> dict[str, Any]:
    """Live-fact counts for the memory browser panel.

    Imported function-locally so the TUI module stays importable without the
    memory stack on the path (the same lazy pattern as the cold-lake factory
    in ``api/app.py``). One bounded aggregate query per call.
    """
    from paa.memory.facts import FactRepository

    if rt.db is None:
        raise RuntimeError("memory browser has no relational backend")
    return await FactRepository(rt.db).count_facts_by_domain()


async def _attention_top(settings: Any, rt: Any) -> list[dict[str, Any]] | None:
    """Live allocator decisions (``ATTENTION_ALLOCATED`` events) ranked by score.

    PLAN:integration-fix:P007b (P-006 -> P-007 fill) — the panel is the
    ledger's own record of what the allocator decided, read back from the
    open lineages (bounded by ``_PANEL_SCAN_LIMIT``, same scan shape as
    :func:`_decision_tracker`). The allocator folds to nothing in
    ``TaskProjection`` (the decision IS the record, ADR-0036), so this reads
    the raw events, not the projection. Rank is the allocator's total order
    (score descending, ``item_id`` ascending); the bound is
    ``AllocatorSettings.max_results`` (default 5). No events -> ``None``,
    which renders "No data yet": an empty allocator is honest-null, never
    a synthesised score. Per-lineage read failures skip that lineage only.

    Freshness (REV R-W5-003): the scan window is the *most recent*
    ``_PANEL_SCAN_LIMIT`` open lineages (``open_correlations`` is
    ``updated_at`` ASC, so the freshest sit at the tail — taking the head
    of the list as before would let the oldest lineages crowd out every
    fresh decision once more than 50 lineages are open). Events within a
    lineage are read in replay order (``state_version`` ASC) and entries
    are deduped by ``item_id`` with later events winning, so an item
    re-allocated on a later tick appears once, with its latest score (not
    its best score).

    Terminal lineages are *not* scanned: only ``is_terminal = 0`` heads are
    returned, so a decision whose lineage later closes (e.g.
    ``MUTATION_COMMITTED``) vanishes from this panel. That is accepted by
    design — the panel shows in-flight attention, not history — and this
    sentence is the contract; read the ledger for the full record.
    """
    allocator_settings = getattr(settings, "allocator", None)
    bound = getattr(allocator_settings, "max_results", 5) if allocator_settings else 5
    bound = int(bound) if isinstance(bound, int) and bound >= 1 else 5
    by_item: dict[str, dict[str, Any]] = {}
    heads = await rt.ledger.open_correlations()
    # Most recent window: open_correlations is updated_at ASC, so the
    # freshest lineages are the tail of the list.
    for head in heads[-_PANEL_SCAN_LIMIT:]:
        cid = _correlation_id_of(head)
        try:
            events = await rt.ledger.read_correlation(cid)
        except Exception as exc:
            log.warning(
                "tui.project_failed", correlation_id=str(cid), error=redact(str(exc))
            )
            continue
        for event in events:
            if getattr(event, "event_type", None) != EventType.ATTENTION_ALLOCATED:
                continue
            payload = getattr(event, "payload", None)
            if not isinstance(payload, dict):
                continue
            score = payload.get("score")
            if not isinstance(score, (int, float)) or isinstance(score, bool):
                continue
            item_id = str(payload.get("item_id"))
            # Scan order is oldest -> newest, so overwriting keeps the
            # latest event per item (later events win).
            by_item[item_id] = {
                "item_id": item_id,
                "score": float(score),
                "correlation_id": str(cid),
                "inputs": payload.get("inputs"),
            }
    if not by_item:
        return None
    entries = list(by_item.values())
    entries.sort(key=lambda entry: (-entry["score"], str(entry["item_id"])))
    return entries[:bound]


async def _decision_tracker(rt: Any) -> list[dict[str, Any]]:
    """Recent raw POLICY_* decisions from open lineages.

    Quality/outcome scores do not exist (``hot_serving_evaluation_results``
    is schema-only, never written), so only the raw ``policy_decision`` /
    ``policy_reason`` pair is surfaced; nothing is synthesised. Per-lineage
    projection failures are tolerated (that lineage is skipped), mirroring
    ``_gather_rows``; only a catastrophic ledger failure escapes to the
    per-panel isolation wrapper.

    Freshness: the scan window is the *most recent* ``_PANEL_SCAN_LIMIT``
    open lineages — ``open_correlations`` is ``updated_at`` ASC, so the
    freshest sit at the tail, the same window :func:`_attention_top`
    applies. Taking the head (as this panel once did) would let the oldest
    lineages crowd out every fresh decision once more than 50 lineages are
    open.
    """
    entries: list[dict[str, Any]] = []
    heads = await rt.ledger.open_correlations()
    # Most recent window, not the oldest: see the freshness note above.
    for head in heads[-_PANEL_SCAN_LIMIT:]:
        cid = _correlation_id_of(head)
        try:
            proj = await project_lineage(rt.ledger, cid)
        except Exception as exc:
            log.warning(
                "tui.project_failed", correlation_id=str(cid), error=redact(str(exc))
            )
            continue
        if proj.policy_decision is None:
            continue
        entries.append(
            {
                "correlation_id": str(cid),
                "policy_decision": proj.policy_decision,
                "policy_reason": proj.policy_reason,
            }
        )
    return entries


async def _autonomy_state(settings: Any, rt: Any) -> dict[str, Any]:
    """Permission mode plus the count of open awaiting-human gates.

    The **count** scans every open lineage: it is a count, not a panel of
    rows, and a 50-row window would cap it at the oldest lineages exactly
    when the queue is largest — a gate parked on a recent lineage could
    read as absent. ``awaiting_ids`` (the panel's row list) stays bounded
    to the freshest ``_PANEL_SCAN_LIMIT`` entries, the same freshness
    window :func:`_attention_top` applies: ``open_correlations`` is
    ``updated_at`` ASC, so the freshest sit at the tail and the oldest
    must not crowd them out.
    """
    mode = settings.policy.mode.value
    heads = await rt.ledger.open_correlations()
    awaiting_ids: list[str] = []
    for head in heads:
        cid = _correlation_id_of(head)
        try:
            proj = await project_lineage(rt.ledger, cid)
        except Exception as exc:
            log.warning(
                "tui.project_failed", correlation_id=str(cid), error=redact(str(exc))
            )
            continue
        if proj.phase == TaskPhase.AWAITING_HUMAN:
            awaiting_ids.append(str(cid))
    return {
        "mode": mode,
        "awaiting_gates": len(awaiting_ids),
        "awaiting_ids": awaiting_ids[-_PANEL_SCAN_LIMIT:],
    }


async def _agent_monitor(rt: Any) -> dict[str, Any]:
    """Coarse agent view: loaded agents plus recent roles from open lineages.

    No per-agent counters exist (``hot_serving_agent_registry`` is schema-only,
    never written), so this is deliberately coarse and writes no state. Recent
    roles are the last event's ``agent_role`` per scanned lineage (bounded by
    ``_PANEL_SCAN_LIMIT``); per-lineage read failures are tolerated.

    Freshness: the scan window is the *most recent* ``_PANEL_SCAN_LIMIT``
    open lineages — ``open_correlations`` is ``updated_at`` ASC, so the
    freshest sit at the tail, the same window :func:`_attention_top`
    applies; the oldest lineages must not crowd out the fresh ones.
    """
    agents = sorted(str(k) for k in rt.agents)
    recent_roles: list[str] = []
    heads = await rt.ledger.open_correlations()
    # Most recent window, not the oldest: see the freshness note above.
    for head in heads[-_PANEL_SCAN_LIMIT:]:
        cid = _correlation_id_of(head)
        try:
            events = await rt.ledger.read_correlation(cid)
        except Exception as exc:
            log.warning(
                "tui.ledger_failed", correlation_id=str(cid), error=redact(str(exc))
            )
            continue
        label = getattr(events[-1], "agent_role", None) if events else None
        if label and label not in recent_roles:
            recent_roles.append(str(label))
    return {"agents": agents, "recent_roles": recent_roles}


async def build_panel_fields(settings: Any, rt: Any) -> dict[str, Any]:
    """Collect the five P006 panel fields with per-panel isolation.

    PLAN:integration-fix:P006 — one builder, two surfaces. The TUI fills its
    :class:`Snapshot` from this and the API ``/health`` mirrors the same dict
    (additive, same names), so the two surfaces cannot disagree about the
    same runtime fact — the same one-source pattern ``sandbox_report_rows``
    uses for the doctor panel.

    ``attention_top`` reads the allocator's own ledger decisions
    (``ATTENTION_ALLOCATED`` events; see :func:`_attention_top`) and is
    ``None`` exactly when the allocator has decided nothing — a null that
    renders "No data yet" is correct while a computed score would be a
    fake. Each field is collected under its own try/except: a raising
    source empties only its panel (logged, not silent) and never kills
    the 2s tick loop or the health response.
    """
    fields: dict[str, Any] = {
        "attention_top": None,
        "memory_browser_counts": None,
        "decision_tracker": None,
        "autonomy_state": None,
        "agent_monitor": None,
    }
    try:
        fields["attention_top"] = await _attention_top(settings, rt)
    except Exception as exc:
        log.warning(
            "tui.panel_failed", panel="attention_top", error=redact(str(exc))
        )
    try:
        fields["memory_browser_counts"] = await _memory_browser_counts(rt)
    except Exception as exc:
        log.warning(
            "tui.panel_failed",
            panel="memory_browser_counts",
            error=redact(str(exc)),
        )
    try:
        fields["decision_tracker"] = await _decision_tracker(rt)
    except Exception as exc:
        log.warning(
            "tui.panel_failed", panel="decision_tracker", error=redact(str(exc))
        )
    try:
        fields["autonomy_state"] = await _autonomy_state(settings, rt)
    except Exception as exc:
        log.warning(
            "tui.panel_failed", panel="autonomy_state", error=redact(str(exc))
        )
    try:
        fields["agent_monitor"] = await _agent_monitor(rt)
    except Exception as exc:
        log.warning(
            "tui.panel_failed", panel="agent_monitor", error=redact(str(exc))
        )
    return fields


async def _read_on_daemon_thread(fn: Callable[[], str | None]) -> str | None:
    """Run one blocking read on a dedicated daemon thread; await it back.

    Why this must never be an executor thread (WS-H11): the default executor's
    CPython >= 3.9 workers are *non-daemon* and joined twice at teardown —
    ``loop.shutdown_default_executor()`` inside ``asyncio.run``, then
    ``concurrent.futures.thread._python_exit`` at interpreter exit — so a read
    still blocked in ``input()`` hung process exit forever, and
    ``read_task.cancel()`` could not unblock it. A daemon thread is never
    joined at shutdown: a read abandoned mid-``input()`` dies with the process
    instead of pinning it.

    Cancellation works in two layers: cancelling the awaited future (what
    :func:`run_tui`'s ``finally: read_task.cancel()`` does through
    :func:`asyncio.wrap_future`) marks a read that has not started yet as
    cancelled — the ``set_running_or_notify_cancel`` gate below means it never
    starts, so no orphan thread is left behind — while a read already blocked
    simply dies with the process.
    """
    fut: concurrent.futures.Future[str | None] = concurrent.futures.Future()

    def _worker() -> None:
        if not fut.set_running_or_notify_cancel():
            # Cancelled before the read started: no read, no orphan thread.
            return
        try:
            result = fn()
        except BaseException as exc:
            # Re-raised in the awaiting caller through the chained future —
            # the same propagation `asyncio.to_thread` gave this read.
            fut.set_exception(exc)
        else:
            fut.set_result(result)

    threading.Thread(name="paa-tui-stdin-read", daemon=True, target=_worker).start()
    return await asyncio.wrap_future(fut)


async def _read_line(stdin: Any, muted: str) -> str | None:
    """Read one line from stdin; return None on EOF (Ctrl-D) and on nothing else.

    ``stdin`` is either a callable returning one line (tests inject a reader;
    production uses :func:`input`) or ``None`` to read from the real terminal.
    The blocking read runs on a *daemon* thread (see
    :func:`_read_on_daemon_thread` for why it must never be an executor
    thread) so the asyncio loop is not held — and so a read abandoned at
    teardown can never pin process exit.

    This function never times out — a read, once started, stays in flight
    until it yields a line or EOF. The command-driven dashboard does not
    redraw until this one read completes, so output never collides with the
    operator's active input line.
    """
    if callable(stdin):
        return await _read_on_daemon_thread(stdin)

    def _real_read() -> str | None:
        # input() prints its argument verbatim — markup is Console.print's
        # job — so the styled prompt is printed by a Console (which parses
        # it) and the read happens with no prompt at all; the operator sees
        # a styled "paa>" instead of the literal "[dim]paa>[/dim]".
        Console().print(f"[{muted}]paa>[/{muted}] ", end="")
        try:
            return input()
        except EOFError:
            return None

    return await _read_on_daemon_thread(_real_read)


class CommandOutput(NamedTuple):
    """One command's plain-text message and the theme token that styles it.

    Plain on purpose: the loop prints ``text`` as a ``Text``, which never parses
    markup, so anything shaped like ``[red]`` would reach the screen literally.
    """

    text: str
    style: str = "dashboard.success"


def _install_interrupt_handler(
    loop: asyncio.AbstractEventLoop, on_interrupt: Callable[[], None]
) -> Callable[[], None] | None:
    """Route SIGINT to ``on_interrupt`` on the loop; return the uninstaller.

    The loop-level hook converts Ctrl+C into a loop event so the first
    interrupt can cancel an in-flight drive (issue #119) instead of raising
    KeyboardInterrupt out of ``asyncio.run`` and killing the dashboard — the
    plain chat's documented first-interrupt-stops-the-turn contract. Three
    installation paths, in order:

    * Unix: ``loop.add_signal_handler(SIGINT, ...)`` — the loop runs the
      callback on its own thread, and CPython swaps the Python-level SIGINT
      handler for a no-op, so no KeyboardInterrupt is raised at all.
    * Loops without signal support (the Windows shape, where
      ``add_signal_handler`` raises ``NotImplementedError``): bridge an
      OS-level ``signal.signal`` handler to the loop thread via
      ``call_soon_threadsafe``.
    * Impossible installs (not the main thread, no wakeup fd) degrade to
      ``None`` and never raise — the loop then runs without the hook, and
      KeyboardInterrupt still reaches the caller the pre-fix way.
    """
    try:
        loop.add_signal_handler(signal.SIGINT, on_interrupt)
    except NotImplementedError:
        previous = signal.getsignal(signal.SIGINT)

        def _os_interrupt(sig: int, frame: Any) -> None:
            # Runs on the OS's signal delivery thread: hop to the loop
            # thread; a closed loop has nothing left to wake.
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(on_interrupt)

        try:
            signal.signal(signal.SIGINT, _os_interrupt)
        except (ValueError, OSError):
            return None  # e.g. not the main thread — degrade, never raise

        def _uninstall_bridge() -> None:
            signal.signal(signal.SIGINT, previous)

        return _uninstall_bridge
    except (RuntimeError, ValueError, OSError):
        # NotImplementedError is a RuntimeError subclass — the clause above
        # handles it first; what lands here (not the main thread, no wakeup
        # fd) cannot install any handler — degrade, never raise.
        return None

    def _uninstall_loop_handler() -> None:
        # The loop may already be gone — the OS default returns with it.
        with contextlib.suppress(NotImplementedError, RuntimeError, ValueError):
            loop.remove_signal_handler(signal.SIGINT)

    return _uninstall_loop_handler


def _erase_rows(console: Console, first_row: int, rows: int) -> None:
    """Erase ``rows`` screen lines starting at ``first_row``, in place.

    Every line is addressed absolutely (CUP to column 0 of the row) and
    erased with EL2 (erase entire line), so bytes outside ``[first_row,
    first_row + rows)`` never change. That region discipline is what keeps
    both halves of issue #211 honest: a full ED2 (``console.clear()``) erases
    the command output below the dashboard ~0.25 s after it was printed,
    while no erase at all lets every redraw append another dashboard copy
    (the pre-d665f26df append). The erase ends by parking the cursor at
    ``first_row`` so the print that follows rewrites the erased region.
    EL2 rides rich's :class:`~rich.control.Control`, which is a no-op on a
    dumb terminal; the callers hold the ``console.is_terminal`` guard that
    keeps every erase off a piped stream.
    """
    for row in range(first_row, first_row + rows):
        console.control(Control.move_to(0, row), Control((ControlType.ERASE_IN_LINE, 2)))
    console.control(Control.move_to(0, first_row))


class _DriveSlot:
    """The one in-flight DRIVE task the loop owns (issue #119).

    One drive at a time: the runtime has no per-cid concurrency guard, so
    the UI owns the invariant it always had implicitly — sequential side
    effects. The slot is loop-local state, never module state, so two
    dashboards can never fight over one slot.
    """

    def __init__(self) -> None:
        self.task: asyncio.Task[Any] | None = None
        self.cid: str | None = None

    def busy(self) -> bool:
        """A drive is in flight (created, not yet harvested)."""
        return self.task is not None and not self.task.done()


def _reap_drive(slot: _DriveSlot, suffix: str = "") -> CommandOutput | None:
    """Harvest a *finished* drive task and clear the slot.

    Returns the :class:`CommandOutput` to echo, or ``None`` when there is
    nothing to reap. The loop prints the echo only after a read has
    completed, so a drive outcome never lands under the operator's active
    prompt (the pinned no-redraw-while-stdin-is-active contract). A cancelled
    drive is the operator's cancel, not a failure; a refused one (``PaaError``
    out of ``rt.run``) is reported like the pre-fix inline refusal was — plain
    text with the error severity, never literal markup. ``suffix`` is the
    #87 run-level rollup the caller derived from the lineage's own rows —
    the same caveat vocabulary the CLI's task doors print beside the phase
    word, passed in because the reaper is sync and the derivation is not.
    """
    task = slot.task
    if task is None or not task.done():
        return None
    cid = slot.cid or "unknown"
    slot.task = None
    slot.cid = None
    if task.cancelled():
        return CommandOutput(f"cancelled {cid}")
    exc = task.exception()
    if exc is not None:
        return CommandOutput(redact(str(exc)), "dashboard.error")
    outcome = task.result()
    summary = f"ran {cid} -> {outcome.phase.value}{suffix}"
    err = getattr(outcome, "error", None)
    if err:
        return CommandOutput(f"{summary}\nerror: {redact(str(err))}", "dashboard.error")
    # A failed outcome is a failure: ``ok=False`` must not ride the success
    # token — it renders with the pending severity until the truth lands.
    if not getattr(outcome, "ok", False):
        return CommandOutput(summary, "dashboard.outcome.pending")
    return CommandOutput(summary)


async def _execute(rt: Any, result: CommandResult, drive: _DriveSlot) -> CommandOutput | None:
    """Run a side-effecting command; return what to tell the operator, or None.

    ``drive`` is the loop-owned slot the DRIVE branch parks its task in;
    pass :class:`_DriveSlot()` for direct/unit calls.
    """
    args = result.args
    cid_raw = args.get("correlation_id")

    match result.kind:
        case CommandKind.NEW if "goal" in args:
            goal = args["goal"]
            cid = await rt.submit(goal, modality=ComplexityModality.STANDARD)
            return CommandOutput(f"submitted {cid}\n{goal}")
        case CommandKind.DRIVE:
            if not cid_raw:
                return CommandOutput("drive requires an id", "dashboard.error")
            if drive.busy():
                # One drive at a time (issue #119): the runtime has no
                # per-cid concurrency guard, so the UI owns the invariant.
                return CommandOutput(
                    f"already driving {drive.cid or 'a task'}: one drive at a time",
                    "dashboard.error",
                )
            # The run must be a task, never an inline await: parking the
            # loop inside rt.run froze the dashboard for the whole agent
            # run (issue #119). The loop observes the task alongside its
            # command read and echoes the outcome when it finishes.
            task = asyncio.ensure_future(rt.run(_parse_correlation_id(cid_raw)))
            drive.task = task
            drive.cid = cid_raw
            return CommandOutput(f"driving {cid_raw} (cancel or Ctrl+C aborts)")
        case CommandKind.CANCEL:
            drive_task = drive.task
            if drive_task is None or drive_task.done():
                return CommandOutput("no drive in flight", "dashboard.error")
            # Cancel, then await the unwind: the runtime closes the run row
            # shielded on cancellation (Runtime._run_recorded catches
            # BaseException), so the row's FAILED write lands before this
            # echo — the plain chat's _wait_turn_unwound discipline. Only
            # the drive's own CancelledError is swallowed (the _stop_turn
            # idiom, chat/app.py); one aimed at this loop still propagates.
            drive_task.cancel()
            try:
                await drive_task
            except asyncio.CancelledError:
                if not drive_task.cancelled():
                    raise
            except BaseException:
                # A drive that lost no race at all — it failed outright
                # before the cancel landed — raises here; the slot is
                # cleared so the failure is reported once (by this raise,
                # the same shape a mid-read refusal takes), not again by
                # the post-read reap.
                drive.task = None
                drive.cid = None
                raise
            # Whether the cancel won or the drive completed first, the slot
            # still owns the finished task, and _reap_drive reports the truth
            # for both: "cancelled {cid}" when the cancel won, the
            # outcome/exception when the drive completed instead — a
            # completed drive must never be misreported as cancelled and
            # have its outcome discarded.
            reaped = _reap_drive(
                drive, suffix=await _drive_rollup_suffix(rt, drive)
            )
            # The None arm is unreachable — the await above finished the
            # task — but the reaper returns Optional, so it is narrowed.
            return reaped
        case CommandKind.GATE:
            if cid_raw is None:
                # Dead code on the loop path — dispatch() already refuses a
                # flagless `gate` with usage — but _execute is a door tests
                # and future callers drive directly, and a bare assert here
                # crashed that path where the house shape is the same
                # usage-error return the flagless decision form below takes.
                return CommandOutput("gate requires a correlation id", "dashboard.error")
            # The dispatcher carries the decision tri-state ("y"/"n"/""):
            # "" means no --approve/--reject flag was given. A bare
            # `gate <id>` must never record a decision — collapsing it to
            # False would terminally reject the task — so refuse the
            # flagless form with usage instead.
            decision = args.get("approved", "")
            if not decision:
                return CommandOutput("gate requires --approve or --reject", "dashboard.error")
            approved: bool | None = decision == "y"
            # The dispatcher parses --note into args["note"]; the operator's
            # rationale rides clear_human_gate into the ledger record.
            note: str | None = args.get("note")
            state = await rt.orchestrator.clear_human_gate(
                _parse_correlation_id(cid_raw),
                approved=approved,
                note=note,
                approver=asserted_approver(),
            )
            return CommandOutput(f"gate cleared: {state.phase.value}")
        case CommandKind.QUIT:
            return CommandOutput("quitting")
        case (
            CommandKind.HELP
            | CommandKind.REFRESH
            | CommandKind.IGNORE
            | CommandKind.STATUS
            | CommandKind.LEDGER
            | CommandKind.DOCTOR
        ):
            # No side effect to run here: the next loop iteration redraws, and
            # _display_panels renders the view. Raising would propagate out of
            # run_tui and kill the dashboard on the first `status` / `doctor`.
            return None
        case _:
            raise ValueError(f"unhandled kind: {result.kind}")


async def _display_panels(rt: Any, result: CommandResult, theme: Theme) -> list[Any]:
    """Build Rich panels for purely-display commands."""
    panels: list[Any] = []
    kind = result.kind

    if kind == CommandKind.DOCTOR:
        info = await _build_info(rt.settings, rt)
        panels.append(render_doctor(info, theme))
    elif kind == CommandKind.STATUS:
        cid = result.args.get("correlation_id")
        if cid:
            proj = await _latest_projection(rt, cid)
            if proj is not None:
                # #87: the status panel's phase line carries the same
                # run-level rollup the drive echo does, derived from the
                # lineage's own step rows — the panel is the TUI's summary
                # of the run's state, so a dry-run or skipped-part run
                # must not read as fully-executed there either.
                rollup = await _lineage_rollup_suffix(rt, cid, proj.get("phase"))
                panels.append(render_status(proj, theme, rollup=rollup))
            else:
                panels.append(
                    Text(
                        f"no task projection found for {cid} "
                        "(task missing or ledger read failed)",
                        style=theme.colour("dashboard.error"),
                    )
                )
    elif kind == CommandKind.LEDGER:
        cid = result.args.get("correlation_id")
        if cid:
            events = await _latest_events(rt, cid)
            if events:
                panels.append(render_ledger(events, cid, theme))
            else:
                panels.append(
                    Text(
                        f"no ledger events found for {cid} "
                        "(task missing or ledger read failed)",
                        style=theme.colour("dashboard.error"),
                    )
                )
    elif kind == CommandKind.HELP:
        panels.append(render_help(theme))
    # NEW / DRIVE / GATE / QUIT / IGNORE carry no extra view: their side
    # effects and messages are already echoed to the transcript, so they
    # fall through to the (empty) panel list — no "(no extra view)"
    # filler between the echo and the next dashboard.
    return panels


async def _latest_projection(rt: Any, cid: str) -> dict[str, Any] | None:
    try:
        proj = await project_lineage(rt.ledger, _parse_correlation_id(cid))
        return dict(proj.model_dump())
    except Exception as exc:
        log.warning("tui.status_failed", correlation_id=cid, error=str(exc))
        return None


async def _latest_events(rt: Any, cid: str) -> list[Any]:
    try:
        return list(await rt.ledger.read_correlation(_parse_correlation_id(cid)))
    except Exception as exc:  # pragma: cover - defensive
        log.warning("tui.ledger_failed", correlation_id=cid, error=str(exc))
        return []


async def _lineage_rollup_suffix(rt: Any, cid: str | None, phase: Any) -> str:
    """The #87 run-level rollup suffix for a TUI summary's status word.

    The same derivation the CLI's task doors print (:func:`step_rollup_label`
    over the lineage's own ``EXECUTION_COMPLETED`` rows, with the plain
    ``completed`` word suppressed — the phase word already says it): only a
    ``COMMITTED`` lineage earns a caveat (``dry-run``,
    ``completed-with-skips``), every other phase is its own honest answer, a
    runtime without a ledger (a test double, a stripped build) appends
    nothing rather than guessing, and a read that fails appends nothing
    rather than minting a wrong run-level status on a summary the operator
    is about to trust.
    """
    if str(getattr(phase, "value", phase)) != TaskPhase.COMMITTED.value:
        return ""
    ledger = getattr(rt, "ledger", None)
    if ledger is None or not cid:
        return ""
    try:
        events = await ledger.read_correlation(_parse_correlation_id(cid))
    except Exception:
        return ""
    label = step_rollup_label(events)
    if label == RUN_ROLLUP_COMPLETED:
        return ""
    return rollup_suffix(TaskPhase.COMMITTED.value, label)


async def _drive_rollup_suffix(rt: Any, slot: _DriveSlot) -> str:
    """The #87 rollup suffix for a *finished* drive's outcome echo.

    Runs before :func:`_reap_drive` clears the slot, reading the outcome
    the finished task still holds: a cancelled or failed drive has no
    rollup to add (its echo already says what happened), and an in-flight
    one has no outcome yet.
    """
    task = slot.task
    if task is None or not task.done() or task.cancelled() or task.exception() is not None:
        return ""
    return await _lineage_rollup_suffix(rt, slot.cid, getattr(task.result(), "phase", None))


def _parse_correlation_id(value: str) -> CorrelationId:
    try:
        return CorrelationId(uuid.UUID(value))
    except ValueError as exc:
        raise ValueError(f"invalid correlation id: {value!r}") from exc


async def run_tui(
    *, stdin: Any = None, rt: Any = None, theme: Theme | None = None
) -> None:
    """Run the interactive dashboard until the operator quits.

    If ``rt`` is not provided, a real :class:`Runtime` is built from settings.
    A runtime can be injected for tests (in which case ``Runtime.build`` is
    never invoked — useful for keeping test runs offline). ``theme`` is the
    active data theme every render reads through (W9B-4); ``None`` is the
    shipped default — visually identical to the pre-theme literals.
    """
    from paa.config import get_settings, reset_settings_cache

    # Reset BEFORE the read: capturing first kept whatever Settings the
    # process had already cached, while the reset made Runtime.build (below)
    # construct a different instance — two Settings objects for one session.
    reset_settings_cache()
    settings = get_settings()

    if rt is None:
        from paa.runtime import Runtime

        rt = await Runtime.build(run_recovery=False)
    active = theme if theme is not None else DEFAULT_THEME
    console = Console()
    # One command read in flight at a time. The dashboard remains stable while
    # the read owns stdin; a fresh snapshot is rendered after the command is
    # handled, so concurrent writes cannot move the prompt.
    read_task: asyncio.Task[str | None] | None = None
    # The loop-owned DRIVE task (issue #119) — see _DriveSlot.
    drive = _DriveSlot()
    quit_requested = False
    # Rows the previous dashboard render occupied (None until the first
    # frame). The in-place redraw erases exactly this band so the prompt row
    # and the command output below it survive the refresh (#211); the first
    # frame takes the full-screen clear instead, as before d665f26df's fix.
    band_rows: int | None = None
    # Rows the current command's output spans below the prompt row, and
    # whether the previous command's output still sits there — the next
    # output print retires it first, so the region shows exactly the newest
    # command's output, with no stale tail from a shorter predecessor.
    output_rows = 0
    output_fresh = True

    def emit_output(renderable: RenderableType) -> None:
        """Print one command's output below the prompt row, in place.

        The loop prints command results between redraws; on a terminal the
        first output of a command first erases the previous command's output
        rows (``_erase_rows`` — never a screen clear) and parks the cursor one
        row below the dashboard band, where the read thread drew the prompt.
        The output printed there then survives every dashboard refresh — the
        erases of later frames never reach past the band — until the *next*
        command's output replaces it, which is exactly the "recent command
        output stays reachable" half of issue #211. On a non-terminal console
        (piped logs, CI) this is a plain append: the ``is_terminal`` guard
        keeps cursor and erase codes out of that stream. ``output_rows`` is
        measured with ``render_lines``, which counts soft-wrapped rows, so the
        retirement erase spans precisely what was printed.
        """
        nonlocal output_rows, output_fresh
        if console.is_terminal and band_rows is not None:
            if output_fresh:
                _erase_rows(console, band_rows + 1, output_rows)
                output_rows = 0
                output_fresh = False
            output_rows += len(console.render_lines(renderable))
        console.print(renderable)

    def on_interrupt() -> None:
        """First Ctrl+C mid-drive cancels the run; at the prompt it quits.

        The two sides mirror the plain chat's interrupt contract (issue
        #119): the first interrupt while a drive is in flight cancels it
        and keeps the dashboard; an interrupt with no drive in flight
        cancels the pending read, or — when no read exists yet — is acted
        on before the loop parks on the next read, and quits, exactly like
        ``q`` / Ctrl-D.
        """
        nonlocal quit_requested
        if drive.busy():
            drive_task = drive.task
            if drive_task is not None:
                drive_task.cancel()
        else:
            quit_requested = True
            if read_task is not None and not read_task.done():
                read_task.cancel()

    uninstall_interrupt = _install_interrupt_handler(
        asyncio.get_running_loop(), on_interrupt
    )
    try:
        while True:
            task_errors: list[str] = []
            rows = await _gather_rows(rt, errors=task_errors)
            info = await _build_info(settings, rt, errors=task_errors)
            # PLAN:integration-fix:P006 — panels come from the one shared
            # builder so this surface and /health cannot disagree. The builder
            # never raises (per-panel isolation), so a panel source failure
            # refreshes as "No data yet" instead of killing the tick loop.
            panels = await build_panel_fields(settings, rt)
            snapshot = Snapshot(
                rows=rows,
                runtime_info=info,
                attention_top=panels["attention_top"],
                memory_browser_counts=panels["memory_browser_counts"],
                decision_tracker=panels["decision_tracker"],
                autonomy_state=panels["autonomy_state"],
                agent_monitor=panels["agent_monitor"],
                tasks_error="; ".join(task_errors[:3]) or None,
            )
            if console.is_terminal:
                if band_rows is None:
                    # First frame: reset the whole screen — whatever is on it
                    # predates this session. Clearing only between completed
                    # reads (never over an active input() prompt, never letting
                    # snapshots scroll forever) is the d665f26df contract.
                    console.clear()
                else:
                    # Redraw in place (#211): erase exactly the rows the
                    # previous renderable occupied, before the next one is
                    # built and printed. The prompt row and the command output
                    # below the band survive the refresh, and no stale
                    # dashboard copy scrolls anywhere.
                    _erase_rows(console, 0, band_rows)
            renderable: RenderableType = render_dashboard(snapshot, active)
            if drive.busy():
                # Heartbeat while a drive is in flight (issue #119): one
                # bounded progress line per redraw, in the render slot only
                # — the read that follows owns the terminal, and nothing is
                # printed under an active prompt. It rides the same
                # renderable (not a separate print) so the in-place erase
                # above retires it together with the dashboard instead of
                # leaving one stale heartbeat line per refresh.
                muted = active.colour("dashboard.muted")
                renderable = Group(
                    renderable,
                    Text(
                        f"driving {drive.cid or 'a task'}… "
                        "(cancel or Ctrl+C aborts)",
                        style=muted,
                    ),
                )
            console.print(renderable)
            if console.is_terminal:
                # Rows the print just occupied — rich soft-wraps to the
                # console width and render_lines counts the wrapped rows,
                # so this is the true screen height of the render: exactly
                # what the next frame erases and what survives measurement
                # pins.
                band_rows = len(console.render_lines(renderable))

            if quit_requested:
                # The flag's single polling point (issue #119, R-W2-001):
                # an interrupt can land at any await — during the gathers or
                # the render above (no read exists yet to cancel), or while
                # a command was executing (no read exists again) — so it is
                # consulted here, right before the loop would park on the
                # next read. Parking with the flag set would defer the quit
                # until input arrives, and the operator would have to
                # interrupt a second time.
                break
            if read_task is None:
                read_task = asyncio.create_task(
                    _read_line(stdin, active.colour("dashboard.muted"))
                )
            current_read = read_task
            # Park until a line arrives, while also observing the drive:
            # the run finishes whenever it finishes, and the loop must see
            # it without ever parking inside rt.run (issue #119).
            while True:
                waitees: set[asyncio.Task[Any]] = {current_read}
                drive_task = drive.task
                if drive_task is not None and not drive_task.done():
                    waitees.add(drive_task)
                done, _pending = await asyncio.wait(
                    waitees, return_when=asyncio.FIRST_COMPLETED
                )
                if current_read in done:
                    break
                # The drive finished while the read still owns stdin: its
                # outcome is reaped and echoed only after the read
                # completes — the pinned contract that nothing renders
                # under the operator's active prompt — so keep waiting.
            if current_read.cancelled():
                # The interrupt path cancelled the read (quit at the
                # prompt); nothing left to process.
                break
            raw = current_read.result()
            read_task = None
            # A completed read starts a new command turn: whatever it prints
            # below the prompt row replaces the previous turn's output region
            # (emit_output retires it first) — REFRESH and other silent
            # commands print nothing, so their predecessor's output stays.
            output_fresh = True
            if drive.task is not None and drive.task.done():
                # Echo the drive outcome now that the read has completed —
                # whether it finished mid-read or together with the line.
                # The #87 rollup rides beside the phase word, derived from
                # the lineage's own rows before the reaper clears the slot.
                reaped = _reap_drive(
                    drive, suffix=await _drive_rollup_suffix(rt, drive)
                )
                if reaped is not None:
                    emit_output(Text(reaped.text, style=active.colour(reaped.style)))
            if raw is None:
                break

            try:
                result = dispatch(raw, snapshot)
            except ValueError as exc:
                error = active.colour("dashboard.error")
                # A Text carries the operator's raw token ("unknown
                # command: …") without markup parsing, so a literal
                # "[/red]" can never raise MarkupError out of the loop —
                # the Text form of the old escaped-markup print.
                emit_output(Text(str(exc), style=error))
                await asyncio.sleep(INLINE_PAUSE_SECONDS)
                continue

            try:
                output = await _execute(rt, result, drive)
                if output:
                    emit_output(Text(output.text, style=active.colour(output.style)))

                for panel in await _display_panels(rt, result, active):
                    emit_output(panel)
            except Exception as exc:
                # A refusing new/drive/gate raises here (a double-approve
                # hits "task is not awaiting human attestation", a LOCKDOWN
                # submit refuses the implicit mandate, a drive of a foreign
                # pipeline refuses loudly) — print the refusal and keep the
                # loop alive, the same shape as the dispatch-error path and
                # the CLI's PaaError handling. A Text carries the raw message
                # with no markup parsing. A QUIT that somehow raised
                # re-prompts instead of exiting: the safe direction.
                error = active.colour("dashboard.error")
                emit_output(Text(str(exc), style=error))
                await asyncio.sleep(INLINE_PAUSE_SECONDS)
                continue

            if result.kind is CommandKind.QUIT:
                break

            await asyncio.sleep(INLINE_PAUSE_SECONDS)
    finally:
        if uninstall_interrupt is not None:
            # Restore the OS default first: a Ctrl+C during teardown then
            # behaves exactly as it did before this handler existed.
            uninstall_interrupt()
        if read_task is not None and not read_task.done():
            read_task.cancel()
        # The interrupt-quit path breaks the loop before the post-read reap,
        # so a drive that already finished — including one that ended with
        # an exception — can still sit unreaped in the slot. Harvest it
        # here: the outcome is echoed (the honest, ledger-backed truth about
        # the run) and the exception is retrieved, never left for the GC to
        # warn "Task exception was never retrieved".
        if drive.task is not None and drive.task.done():
            reaped = _reap_drive(drive, suffix=await _drive_rollup_suffix(rt, drive))
            if reaped is not None:
                console.print(Text(reaped.text, style=active.colour(reaped.style)))
        drive_task = drive.task
        if drive_task is not None and not drive_task.done():
            # Leaving with a drive still in flight (EOF / quit) cancels it
            # and waits for the unwind: the runtime's run row is closed
            # shielded on cancellation (Runtime._run_recorded catches
            # BaseException), and the await lets that write land before
            # rt.close() — the plain chat's _wait_turn_unwound discipline.
            drive_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await drive_task
        await rt.close()


# Late import kept at module scope so tests that import runner without a real
# Runtime still succeed; run_tui builds it lazily unless rt is injected.
