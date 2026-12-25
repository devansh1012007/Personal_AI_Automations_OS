"""Tests for the rendering layer — every ``render_*`` function draws without error."""

from __future__ import annotations

import asyncio
import io
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from rich.console import Console

from paa.core.types import ComplexityModality, CorrelationId
from paa.ledger.replay import TaskPhase
from paa.tui.dashboard import (
    render_dashboard,
    render_doctor,
    render_help,
    render_ledger,
    render_status,
)
from paa.tui.snapshot import CorrelationRow, Snapshot
from paa.tui.theme import DEFAULT_THEME


def _console() -> Console:
    buf = io.StringIO()
    return Console(file=buf, width=100, force_terminal=False)


def test_help_renders() -> None:
    console = _console()
    console.print(render_help())
    out = console.file.getvalue()
    assert "command" in out.lower()
    assert "new <goal>" in out
    assert "drive <id>" in out
    assert "gate" in out
    assert "doctor" in out
    assert "refresh / r" in out
    # The abort path is help-panel surface too (issue #119): the cancel
    # command line and the Ctrl+C contract line ship as strings a reader of
    # help must see, so removing either must fail this pin (R-W2-101).
    assert "cancel" in out
    assert "Ctrl+C" in out
    assert "at the prompt it quits" in out


def _row(cid_str: str = "12345678-1234-1234-1234-123456789012") -> Snapshot:
    uid = CorrelationId(uuid.UUID(cid_str))
    return Snapshot(rows=[
        CorrelationRow(
            correlation_id=uid,
            phase=TaskPhase.EXECUTING,
            modality=ComplexityModality.STANDARD,
            attempts=2,
            tokens_consumed=4096,
            created_at="12:34:56",
            goal_preview="summarise today's notes",
        )
    ])


def test_empty_dashboard_renders() -> None:
    console = _console()
    console.print(render_dashboard(Snapshot(rows=[])))
    out = console.file.getvalue()
    assert "no active tasks" in out.lower()
    assert "No data yet" not in out


def test_task_read_failure_is_not_reported_as_empty_state() -> None:
    console = _console()
    console.print(
        render_dashboard(
            Snapshot(rows=[], tasks_error="ledger read failed (StorageError)")
        )
    )
    out = console.file.getvalue().lower()
    assert "tasks unavailable" in out
    assert "storageerror" in out
    assert "no active tasks" not in out


def test_dashboard_with_rows() -> None:
    console = _console()
    snapshot = _row()
    console.print(render_dashboard(snapshot))
    out = console.file.getvalue()
    assert "EXECUTING" in out
    assert "summarise" in out
    assert "4,096" in out or "4096" in out  # depends on table formatting


def test_status_renders_projection() -> None:
    cid = "12345678-1234-1234-1234-123456789012"
    proj: dict[str, Any] = {
        "correlation_id": cid,
        "phase": TaskPhase.VALIDATING,
        "modality": ComplexityModality.COMPLEX,
        "completed_steps": [0, 1],
        "plan_steps": [0, 1, 2],
        "attempts": 1,
        "tokens_consumed": 8192,
        "policy_decision": "AUTO_APPROVE",
        "validation_verdict": "PASS",
        "awaiting_reason": None,
    }
    console = _console()
    console.print(render_status(proj))
    out = console.file.getvalue()
    assert "VALIDATING" in out
    assert "PASS" in out
    assert "COMPLEX" in out


def test_status_empty_errors() -> None:
    cid = "12345678-1234-1234-1234-123456789012"
    proj: dict[str, Any] = {
        "correlation_id": cid,
        "phase": TaskPhase.CREATED,
        "completed_steps": [],
        "plan_steps": [],
        "errors": [],
    }
    console = _console()
    console.print(render_status(proj))
    out = console.file.getvalue()
    assert "none" in out.lower()


class TestStatusRollup:
    """#87: the status panel's phase line carries the run-level rollup.

    ``rollup`` is derived by the caller from the lineage's own step rows
    (``_lineage_rollup_suffix``); the panel appends exactly what it is
    given, and nothing when it is given nothing — a plain projection
    prints the phase word alone.
    """

    def test_a_dry_run_lineage_says_so_beside_the_phase(self) -> None:
        proj: dict[str, Any] = {
            "phase": TaskPhase.COMMITTED,
            "completed_steps": [0],
            "plan_steps": [0],
            "errors": [],
        }
        console = _console()
        console.print(render_status(proj, rollup=" (dry-run)"))
        out = console.file.getvalue()
        assert "phase: COMMITTED (dry-run)" in out

    def test_a_plain_projection_prints_the_phase_word_alone(self) -> None:
        proj: dict[str, Any] = {
            "phase": TaskPhase.COMMITTED,
            "completed_steps": [0],
            "plan_steps": [0],
            "errors": [],
        }
        console = _console()
        console.print(render_status(proj))
        out = console.file.getvalue()
        assert "phase: COMMITTED" in out
        assert "phase: COMMITTED (" not in out


def test_ledger_empty() -> None:
    cid = "12345678-1234-1234-1234-123456789012"
    console = _console()
    console.print(render_ledger([], cid))
    out = console.file.getvalue()
    assert "no events" in out.lower()


def test_ledger_with_events() -> None:
    cid = "12345678-1234-1234-1234-123456789012"
    class FakeEvent:
        event_type = type("ET", (), {"value": "TASK_REQUESTED"})()
        agent_role = "planner"
        state_version = 1
        recorded_at = datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC)

    console = _console()
    console.print(render_ledger([FakeEvent()], cid))
    out = console.file.getvalue()
    assert "TASK_REQUESTED" in out
    assert "v1" in out
    assert "planner" in out
    # The pinned recorded_at must render whole — the malformed
    # "%H:%:%S" format dropped the minute and emitted "03:%:05".
    assert "03:04:05" in out
    assert "%" not in out


def test_doctor_renders() -> None:
    info = {
        "home": "/tmp/paa",
        "policy_mode": "ask",
        "relational": "sqlite",
        "vector_store": "VectorStoreX",
        "graph_store": "GraphStoreY",
        "queue": "QueueZ",
        "model_router": "RouterA",
        "sandbox": "SubprocessBackend",
        "open_tasks": ["12345678-..."],
    }
    console = _console()
    console.print(render_doctor(info))
    out = console.file.getvalue()
    assert "SQLite" in out or "sqlite" in out
    assert "VectorStoreX" in out
    assert "open tasks" in out


def test_doctor_renders_the_shared_sandbox_rows() -> None:
    """The TUI must use the *same* renderer as the CLI.

    Two copies of the vocabulary drift, and a runtime that tells the
    operator two different things about the same host — depending on which
    surface they opened — is worse than either of them being wrong alone,
    because the operator has no way to tell which to believe. This test is
    what would notice if the TUI grew its own copy again.
    """
    info = {
        "home": "/tmp/paa",
        "policy_mode": "ask",
        "relational": "sqlite",
        "vector_store": "VectorStoreX",
        "graph_store": "GraphStoreY",
        "queue": "QueueZ",
        "model_router": "RouterA",
        "sandbox": "docker",
        "sandbox_facts": {
            "backend": "docker",
            "isolation_level": "NAMESPACE",
            "daemon": "reachable, but 'runsc' is not registered",
            "container_runtime": "runsc",
            "runtime_available": False,
            "image": "paa/base_worker:v4.1",
            "image_present": True,
        },
        "open_tasks": [],
    }
    console = _console()
    console.print(render_doctor(info))
    out = console.file.getvalue()
    assert "docker daemon" in out
    assert "oci runtime" in out
    assert "sandbox image" in out
    # The same words the CLI uses, character for character.
    assert "NOT registered" in out
    assert "NAMESPACE" in out
    assert "paa/base_worker:v4.1" in out


# ---------------------------------------------------------------------------
# P006 panels (T-006-P006) — appended, existing tests untouched above.
# ---------------------------------------------------------------------------


def test_p006_all_null_panels_collapse_into_compact_empty_state() -> None:
    console = _console()
    console.print(render_dashboard(Snapshot(rows=[])))
    out = console.file.getvalue()
    assert "no active tasks" in out.lower()
    assert "no additional panels have data yet" in out.lower()
    assert "attention_top" not in out
    assert "memory_browser_counts" not in out
    assert "decision_tracker" not in out
    assert "autonomy_state" not in out
    assert "agent_monitor" not in out
    assert "No data yet" not in out


def test_p006_populated_panels_render_rows() -> None:
    console = _console()
    snapshot = Snapshot(
        rows=[
            CorrelationRow(
                correlation_id=CorrelationId(uuid.UUID("12345678-1234-1234-1234-123456789012")),
                phase=TaskPhase.EXECUTING,
                modality=ComplexityModality.STANDARD,
                attempts=1,
                tokens_consumed=10,
                created_at="12:34:56",
                goal_preview="goal",
            )
        ],
        runtime_info={},
        attention_top=[
            {"correlation_id": "aaaa-1", "score": 0.9},
            {"correlation_id": "bbbb-2", "score": 0.5},
        ],
        memory_browser_counts={
            "total": 3,
            "by_domain": {"semantic": 2, "episodic": 1},
            "by_status": {"indexed": 3},
        },
        decision_tracker=[
            {
                "correlation_id": "12345678-1234-1234-1234-123456789012",
                "policy_decision": "AUTO_APPROVE",
                "policy_reason": "low risk",
            }
        ],
        autonomy_state={"mode": "ask", "awaiting_gates": 1, "awaiting_ids": ["12345678-x"]},
        agent_monitor={"agents": ["planner", "worker"], "recent_roles": ["worker"]},
    )
    console.print(render_dashboard(snapshot))
    out = console.file.getvalue()
    # Ranked attention rows keep list order.
    assert "aaaa-1" in out and "bbbb-2" in out
    assert out.index("aaaa-1") < out.index("bbbb-2")
    assert "semantic" in out and "total: 3" in out
    assert "AUTO_APPROVE" in out and "low risk" in out
    assert "mode: ask" in out and "awaiting gates: 1" in out
    assert "planner" in out and "worker" in out
    assert out.count("No data yet") == 0


def test_p006_one_null_panel_does_not_hide_the_others() -> None:
    console = _console()
    snapshot = Snapshot(
        rows=[],
        runtime_info={},
        attention_top=None,
        memory_browser_counts={"total": 1, "by_domain": {"semantic": 1}, "by_status": {}},
        decision_tracker=None,
        autonomy_state={"mode": "auto", "awaiting_gates": 0, "awaiting_ids": []},
        agent_monitor={"agents": ["planner"], "recent_roles": []},
    )
    console.print(render_dashboard(snapshot))
    out = console.file.getvalue()
    assert out.count("No data yet") == 0
    assert "attention_top" not in out
    assert "decision_tracker" not in out
    assert "semantic" in out
    assert "mode: auto" in out
    assert "planner" in out


def test_p006_hostile_strings_render_literally_without_markup_crash() -> None:
    # A bare "[/red]" in a str cell / Panel(str) raises MarkupError and kills
    # the loop. Text cells render it literally. ANSI escapes pass through
    # (documented passthrough, not stripped — W1 FINDING), so assert only
    # that the render succeeds and the payload text survives.
    hostile = "[red]hacked[/red] \x1b[31mpwned\x1b[0m"
    console = _console()
    snapshot = Snapshot(
        rows=[
            CorrelationRow(
                correlation_id=CorrelationId(uuid.UUID("12345678-1234-1234-1234-123456789012")),
                phase=TaskPhase.EXECUTING,
                modality=ComplexityModality.STANDARD,
                attempts=1,
                tokens_consumed=10,
                created_at="12:34:56",
                goal_preview=hostile,
            )
        ],
        runtime_info={},
        decision_tracker=[
            {
                "correlation_id": "12345678-1234-1234-1234-123456789012",
                "policy_decision": "CLEAR",
                "policy_reason": hostile,
            }
        ],
    )
    console.print(render_dashboard(snapshot))
    out = console.file.getvalue()
    assert "hacked" in out and "pwned" in out
    # Literal, not parsed: the markup tags are visible in the output.
    assert "[red]hacked[/red]" in out


def test_p006_panel_builder_isolates_a_raising_source() -> None:
    # Per-panel isolation at the data-source level: one source raising
    # empties only its panel. Driven through the shared builder the TUI and
    # /health both use, with a fake runtime whose db blows up the counts
    # query while the ledger stays readable.
    import asyncio
    from types import SimpleNamespace

    from paa.tui.runner import build_panel_fields

    class ExplodingDb:
        async def fetch_all(self, _sql: str, _params: Any = ()) -> list[Any]:
            raise RuntimeError("counts exploded")

    class FakeLedger:
        async def open_correlations(self) -> list[Any]:
            return []

        async def read_correlation(self, _cid: Any) -> list[Any]:
            return []

    settings = SimpleNamespace(policy=SimpleNamespace(mode=SimpleNamespace(value="ask")))
    rt = SimpleNamespace(db=ExplodingDb(), ledger=FakeLedger(), agents={})
    panels = asyncio.run(build_panel_fields(settings, rt))
    assert panels["attention_top"] is None
    assert panels["memory_browser_counts"] is None
    assert panels["decision_tracker"] == []
    assert panels["autonomy_state"] == {
        "mode": "ask",
        "awaiting_gates": 0,
        "awaiting_ids": [],
    }
    assert panels["agent_monitor"] == {"agents": [], "recent_roles": []}


# ---------------------------------------------------------------------------
# Reflection doctor mirror (P013 wiring — REV-W4 R-W4-003)
# ---------------------------------------------------------------------------
#
# The doctor row renders the same value as the CLI doctor — the shared
# format_reflection_health rule over health the runner collects from
# reflection_health(settings.home). Hand-built info dicts pin the RENDER
# contract (enabled+running, enabled+stale, disabled); the runner-level
# tests below pin the population: a real marker file under tmp_path flows
# through _build_info into the renderer's keys, so a runner that stops
# populating them fails here rather than rendering "disabled" forever.


def _doctor_info(**keys: Any) -> dict[str, Any]:
    info: dict[str, Any] = {
        "home": "/tmp/paa",
        "policy_mode": "ask",
        "relational": "sqlite",
        "vector_store": "VectorStoreX",
        "graph_store": "GraphStoreY",
        "queue": "QueueZ",
        "model_router": "RouterA",
        "sandbox": "SubprocessBackend",
        "open_tasks": [],
    }
    info.update(keys)
    return info


def test_reflection_enabled_and_running_renders_the_age_not_disabled() -> None:
    """Enabled + recently run: the row shows an age, never "disabled".

    This is the R-W4-003 tripwire: before the runner populated the keys,
    the mirror rendered "disabled" in every state — a state the value
    could never come from this info dict.
    """
    console = _console()
    console.print(
        render_doctor(
            _doctor_info(
                reflection_enabled=True,
                reflection_last_run_age_days=2.5,
                reflection_stale=False,
            )
        )
    )
    out = console.file.getvalue()
    assert "reflection.last_run_age_days" in out
    assert "2.5d" in out
    assert "disabled" not in out
    assert "stale" not in out


def test_reflection_enabled_and_stale_renders_the_stale_value() -> None:
    console = _console()
    console.print(
        render_doctor(
            _doctor_info(
                reflection_enabled=True,
                reflection_last_run_age_days=9.25,
                reflection_stale=True,
            )
        )
    )
    out = console.file.getvalue()
    assert "9.2d (stale)" in out


def test_reflection_disabled_renders_disabled() -> None:
    console = _console()
    console.print(render_doctor(_doctor_info()))
    out = console.file.getvalue()
    assert "reflection.last_run_age_days" in out
    assert "disabled" in out


async def test_runner_build_info_populates_the_reflection_keys(tmp_path: Any) -> None:
    """_build_info is the runner's side of the mirror: it must supply the keys.

    A marker written just now (enabled) flows through reflection_health to
    the info dict: enabled=True, an age near zero, stale=False. A home
    with no marker reports unknown (None age) rather than a fabricated
    one. Both are the same data the CLI doctor renders from the same home.
    """
    from types import SimpleNamespace

    from paa.improvement.reflection import write_reflection_last_run
    from paa.storage.relational.database import utc_now
    from paa.tui.runner import _build_info

    write_reflection_last_run(tmp_path, utc_now())

    class _Ledger:
        async def open_correlations(self) -> list[Any]:
            return []

    settings = SimpleNamespace(
        home=str(tmp_path),
        policy=SimpleNamespace(mode=SimpleNamespace(value="ask")),
        reflection=SimpleNamespace(enabled=True),
    )
    rt = SimpleNamespace(
        db=SimpleNamespace(),
        ledger=_Ledger(),
        sandbox=None,
        vector_store=None,
        graph_store=None,
        queue=None,
        model_router=None,
    )
    info = await _build_info(settings, rt)
    assert info["reflection_enabled"] is True
    assert isinstance(info["reflection_last_run_age_days"], float)
    assert info["reflection_last_run_age_days"] < 1.0
    assert info["reflection_stale"] is False


async def test_runner_build_info_without_a_marker_reports_unknown(tmp_path: Any) -> None:
    from types import SimpleNamespace

    from paa.tui.runner import _build_info

    class _Ledger:
        async def open_correlations(self) -> list[Any]:
            return []

    settings = SimpleNamespace(
        home=str(tmp_path),
        policy=SimpleNamespace(mode=SimpleNamespace(value="ask")),
        reflection=SimpleNamespace(enabled=True),
    )
    rt = SimpleNamespace(
        db=SimpleNamespace(),
        ledger=_Ledger(),
        sandbox=None,
        vector_store=None,
        graph_store=None,
        queue=None,
        model_router=None,
    )
    info = await _build_info(settings, rt)
    assert info["reflection_enabled"] is True
    assert info["reflection_last_run_age_days"] is None
    assert info["reflection_stale"] is False


# ---------------------------------------------------------------------------
# attention_top fill (P007b — P-006 -> P-007)
# ---------------------------------------------------------------------------
# The panel reads the allocator's own ATTENTION_ALLOCATED ledger events
# from open lineages, ranked score-desc, bounded by allocator.max_results.
# Empty allocator -> None ("No data yet") so the W3 honest-null pins stay.


async def test_attention_top_ranked_from_allocator_events(db: Any, ledger: Any) -> None:
    from types import SimpleNamespace

    from paa.core.types import EventType, new_correlation_id
    from paa.ledger.events import LedgerEvent
    from paa.tui.runner import build_panel_fields

    cid = new_correlation_id()
    await ledger.append(LedgerEvent.create(cid, EventType.TASK_REQUESTED, payload={}))
    for item_id, score in (("low-item", 0.1), ("high-item", 0.9), ("mid-item", 0.5)):
        await ledger.append(
            LedgerEvent.create(
                cid,
                EventType.ATTENTION_ALLOCATED,
                payload={
                    "item_id": item_id,
                    "score": score,
                    "inputs": {"K": 0.5},
                    "message_id": f"m-{item_id}",
                    "top_n": [item_id],
                },
                discriminator=item_id,
            )
        )
    settings = SimpleNamespace(
        policy=SimpleNamespace(mode=SimpleNamespace(value="ask")),
        allocator=SimpleNamespace(max_results=2),
    )
    rt = SimpleNamespace(db=db, ledger=ledger, agents={})
    panels = await build_panel_fields(settings, rt)
    top = panels["attention_top"]
    assert isinstance(top, list) and len(top) == 2
    assert [row["item_id"] for row in top] == ["high-item", "mid-item"]
    assert [row["score"] for row in top] == [0.9, 0.5]
    assert top[0]["correlation_id"] == str(cid)


async def test_attention_top_empty_allocator_stays_null(db: Any, ledger: Any) -> None:
    from types import SimpleNamespace

    from paa.core.types import EventType, new_correlation_id
    from paa.ledger.events import LedgerEvent
    from paa.tui.runner import build_panel_fields

    cid = new_correlation_id()
    await ledger.append(LedgerEvent.create(cid, EventType.TASK_REQUESTED, payload={}))
    settings = SimpleNamespace(
        policy=SimpleNamespace(mode=SimpleNamespace(value="ask")),
        allocator=SimpleNamespace(max_results=5),
    )
    rt = SimpleNamespace(db=db, ledger=ledger, agents={})
    panels = await build_panel_fields(settings, rt)
    assert panels["attention_top"] is None


# ---------------------------------------------------------------------------
# attention_top freshness (REV R-W5-003): dedupe by item, latest wins, the
# scan window is the most recent lineages, and a closed lineage drops out
# (documented by design in _attention_top's docstring).
# ---------------------------------------------------------------------------


async def _alloc(ledger: Any, cid: Any, item_id: str, score: float) -> None:
    from paa.core.types import EventType
    from paa.ledger.events import LedgerEvent

    await ledger.append(
        LedgerEvent.create(
            cid,
            EventType.ATTENTION_ALLOCATED,
            payload={"item_id": item_id, "score": score, "inputs": {}},
            discriminator=f"{item_id}-{score}",
        )
    )


async def test_attention_top_same_item_twice_keeps_latest(
    db: Any, ledger: Any
) -> None:
    """Same item allocated twice: one row, and the LATER score wins (not
    the best score)."""
    from types import SimpleNamespace

    from paa.core.types import EventType, new_correlation_id
    from paa.ledger.events import LedgerEvent
    from paa.tui.runner import _attention_top

    cid = new_correlation_id()
    await ledger.append(LedgerEvent.create(cid, EventType.TASK_REQUESTED, payload={}))
    await _alloc(ledger, cid, "dup-item", 0.8)
    await _alloc(ledger, cid, "dup-item", 0.2)
    settings = SimpleNamespace(allocator=SimpleNamespace(max_results=5))
    rt = SimpleNamespace(db=db, ledger=ledger, agents={})
    top = await _attention_top(settings, rt)
    assert top is not None and len(top) == 1
    assert top[0]["item_id"] == "dup-item"
    assert top[0]["score"] == 0.2


async def test_attention_top_later_lineage_wins_across_lineages(
    db: Any, ledger: Any
) -> None:
    """The same item on a newer lineage supersedes the older lineage's
    entry — later events win, even with a lower score."""
    from types import SimpleNamespace

    from paa.core.types import EventType, new_correlation_id
    from paa.ledger.events import LedgerEvent
    from paa.tui.runner import _attention_top

    cid_old = new_correlation_id()
    await ledger.append(
        LedgerEvent.create(cid_old, EventType.TASK_REQUESTED, payload={})
    )
    await _alloc(ledger, cid_old, "shared-item", 0.9)
    cid_new = new_correlation_id()
    await ledger.append(
        LedgerEvent.create(cid_new, EventType.TASK_REQUESTED, payload={})
    )
    await _alloc(ledger, cid_new, "shared-item", 0.3)
    settings = SimpleNamespace(allocator=SimpleNamespace(max_results=5))
    rt = SimpleNamespace(db=db, ledger=ledger, agents={})
    top = await _attention_top(settings, rt)
    assert top is not None and len(top) == 1
    assert top[0]["score"] == 0.3
    assert top[0]["correlation_id"] == str(cid_new)


async def test_attention_top_window_is_most_recent_lineages(
    db: Any, ledger: Any, monkeypatch: Any
) -> None:
    """A stale oldest lineage must not crowd out a fresh one: with the
    window at 2 and 3 open lineages, the freshest two show, the oldest
    (highest score) does not."""
    from types import SimpleNamespace

    from paa.core.types import EventType, new_correlation_id
    from paa.ledger.events import LedgerEvent
    from paa.tui.runner import _attention_top

    monkeypatch.setattr("paa.tui.runner._PANEL_SCAN_LIMIT", 2)
    cids = [new_correlation_id() for _ in range(3)]
    for cid, item, score in (
        (cids[0], "stale-item", 1.0),
        (cids[1], "mid-item", 0.5),
        (cids[2], "fresh-item", 0.1),
    ):
        await ledger.append(
            LedgerEvent.create(cid, EventType.TASK_REQUESTED, payload={})
        )
        await _alloc(ledger, cid, item, score)
    settings = SimpleNamespace(allocator=SimpleNamespace(max_results=5))
    rt = SimpleNamespace(db=db, ledger=ledger, agents={})
    top = await _attention_top(settings, rt)
    assert top is not None
    assert [row["item_id"] for row in top] == ["mid-item", "fresh-item"]


async def test_attention_top_terminal_lineage_drops_out(
    db: Any, ledger: Any
) -> None:
    """Documented behavior: once the lineage closes (terminal event), its
    decisions vanish from the panel, which shows in-flight attention only."""
    from types import SimpleNamespace

    from paa.core.types import EventType, new_correlation_id
    from paa.ledger.events import LedgerEvent
    from paa.tui.runner import _attention_top

    cid = new_correlation_id()
    await ledger.append(LedgerEvent.create(cid, EventType.TASK_REQUESTED, payload={}))
    await _alloc(ledger, cid, "closed-item", 0.7)
    await ledger.append(
        LedgerEvent.create(cid, EventType.MUTATION_COMMITTED, payload={})
    )
    settings = SimpleNamespace(allocator=SimpleNamespace(max_results=5))
    rt = SimpleNamespace(db=db, ledger=ledger, agents={})
    top = await _attention_top(settings, rt)
    assert top is None


# ---------------------------------------------------------------------------
# MEDIUM fixes (P2 wave WS-M2): the runtime_info key, Text-vs-markup, and
# the status error rows' own payload keys.
# ---------------------------------------------------------------------------


def test_empty_dashboard_renders_the_policy_mode_not_a_question_mark() -> None:
    """The builder supplies ``policy_mode``; a ``mode`` key never exists."""
    console = _console()
    console.print(render_dashboard(Snapshot(rows=[], runtime_info={"policy_mode": "ask"})))
    out = console.file.getvalue()
    assert "mode: ask" in out
    assert "mode: ?" not in out


def test_empty_dashboard_falls_back_without_the_key() -> None:
    console = _console()
    console.print(render_dashboard(Snapshot(rows=[], runtime_info={})))
    out = console.file.getvalue()
    assert "mode: ?" in out


def test_theme_styles_ride_the_style_argument_never_markup_text() -> None:
    """``rich.text.Text`` does not parse markup — the old f"[{muted}]…"
    strings rendered the literal brackets as visible junk."""
    muted = DEFAULT_THEME.colour("dashboard.muted")
    console = _console()
    console.print(render_dashboard(Snapshot(rows=[])))
    console.print(render_dashboard(_row()))  # the populated view's footer
    console.print(render_ledger([], "12345678-1234-1234-1234-123456789012"))
    out = console.file.getvalue()
    assert "no active tasks" in out
    assert "no events for 12345678-1234-1234-1234-123456789012" in out
    assert "type a command and press Enter" in out
    assert f"[{muted}]" not in out
    assert f"[/{muted}]" not in out


# ---------------------------------------------------------------------------
# Issue #145 — the quit affordance must be visible: the footer names it,
# help lists every accepted spelling, and `q` stays ordinary prompt input.
# ---------------------------------------------------------------------------


def test_the_dashboard_footer_names_the_quit_command() -> None:
    """#145 — every dashboard state renders a footer that names the quit cue.

    The runner is a line-based ``input()`` REPL, so a bare ``q`` keypress
    does nothing until Enter submits it — and nothing on screen named any
    quit spelling, leaving Ctrl+C as the only discoverable exit. The footer
    is the one surface both states render, so the quit cue lives there.
    """
    for snapshot in (_row(), Snapshot(rows=[])):
        console = _console()
        console.print(render_dashboard(snapshot))
        out = console.file.getvalue()
        assert "type a command and press Enter" in out
        assert "q quits" in out


def test_the_footer_quit_cue_fits_one_line_at_80_cols() -> None:
    """A footer that folds at the common terminal width buries the quit cue
    on a second centered line — the hint must stay one line at 80 cols."""
    buf = io.StringIO()
    console = Console(file=buf, width=80, force_terminal=False)
    console.print(render_dashboard(_row()))
    footer_lines = [
        line for line in buf.getvalue().splitlines() if "type a command" in line
    ]
    assert len(footer_lines) == 1
    assert "q quits" in footer_lines[0]
    # The filter above matches only the FIRST line of a folded footer — the
    # wrapped tail carries none of the head text, so the count alone cannot
    # detect a fold. The footer's last word must stay on that same line or
    # the tail has wrapped to a second centered line (verified: at width 79
    # it does, and this assert is what catches it).
    assert "again." in footer_lines[0]


def test_help_lists_every_quit_spelling_the_dispatcher_accepts() -> None:
    """#145 — help and the dispatcher must not drift apart on quit spellings.

    Every spelling below must dispatch to QUIT, and the help line must
    carry the whole set verbatim: per-spelling substring asserts cannot
    catch partial drift (``quit`` hides inside ``:quit``), so the exact
    line is asserted — removal or reorder of any spelling fails it. If
    the dispatcher grows a quit spelling, this list and the help line
    grow in the same commit.
    """
    from paa.tui.dispatcher import CommandKind, dispatch

    console = _console()
    console.print(render_help())
    out = console.file.getvalue()
    for spelling in ("q", ":q", ":quit", "quit", "exit", "quit!"):
        assert dispatch(spelling, Snapshot(rows=[])).kind is CommandKind.QUIT
    assert "q / :q / :quit / quit / exit / quit!" in out


async def test_run_tui_keeps_running_when_q_is_ordinary_input(
    monkeypatch: Any, paa_home: Any
) -> None:
    """#145 pin — a `q` inside ordinary input is not a quit.

    A bare `q` keypress is ordinary prompt input in the line-based model;
    the loop must keep running on a q-bearing non-quit line and quit only
    on the exact submitted `q` line.
    """
    from paa.tui.runner import run_tui

    console = _captured_console(monkeypatch)
    rt = _LoopRuntime()
    lines = iter(["qq", "q"])

    def reader() -> str | None:
        try:
            return next(lines)
        except StopIteration:
            return None

    await run_tui(stdin=reader, rt=rt)
    out = console.file.getvalue()
    assert "unknown command: qq" in out
    assert rt.closed is True


def test_status_errors_render_the_payloads_own_keys() -> None:
    """Projection error rows are ``{"event": …, "message": …}`` — the old
    ``event_type``/``reason`` keys never existed, so every row was "- ?: "."""
    proj: dict[str, Any] = {
        "correlation_id": "12345678-1234-1234-1234-123456789012",
        "phase": TaskPhase.FAILED,
        "modality": ComplexityModality.STANDARD,
        "completed_steps": [],
        "plan_steps": [],
        "errors": [
            {"event": "EXECUTION_FAILED", "message": "the tool exploded"},
            {"event": "VALIDATION_FAILED", "verdict": "FAIL_REJECT_RETRY"},
        ],
    }
    console = _console()
    console.print(render_status(proj))
    out = console.file.getvalue()
    assert "- EXECUTION_FAILED: the tool exploded" in out
    assert "VALIDATION_FAILED" in out
    assert "- ?: " not in out


# ---------------------------------------------------------------------------
# P3 remediation wave (WS-08) — regression pins for the runner/dashboard/
# dispatcher/theme findings. Each pin names the finding it closes.
# ---------------------------------------------------------------------------


def _captured_console(monkeypatch: Any) -> Console:
    """Swap the runner's Console for a captured one; return it for asserts.

    run_tui builds its own ``Console()`` (to stdout); a loop-driven test
    monkeypatches the name in ``paa.tui.runner`` so everything it prints
    lands in a StringIO this helper hands back.
    """
    buf = io.StringIO()
    captured = Console(file=buf, width=200, force_terminal=False)
    monkeypatch.setattr("paa.tui.runner.Console", lambda: captured)
    return captured


class _HeadsLedger:
    """Fake ledger: fixed ASC correlation heads, canned events per id."""

    def __init__(
        self, heads: list[str], events: dict[str, list[Any]] | None = None
    ) -> None:
        self.heads = heads
        self.events = events or {}

    async def open_correlations(self) -> list[str]:
        return list(self.heads)

    async def read_correlation(self, cid: Any) -> list[Any]:
        return list(self.events.get(str(cid), []))


class _LoopRuntime:
    """Minimal runtime fake that drives run_tui's loop end-to-end.

    Empty ledger (no rows, every panel "No data yet"), no backends, and a
    close() recorder so a pin can tell the loop survived (closed only after
    the quit, never mid-session).
    """

    def __init__(self) -> None:
        self.ledger = _HeadsLedger([])
        self.db = None
        self.sandbox = None
        self.vector_store = None
        self.graph_store = None
        self.queue = None
        self.model_router = None
        self.agents: dict[str, Any] = {}
        self.settings = SimpleNamespaceHome()
        self.orchestrator: Any = None
        self.closed = False

    async def close(self) -> None:
        self.closed = True


class SimpleNamespaceHome:
    """The two Settings attributes _build_info reads on the loop path."""

    def __init__(self) -> None:
        self.home = "/tmp/paa-tui-loop-test"
        self.policy = type("_Policy", (), {"mode": type("_Mode", (), {"value": "ask"})()})()


# F01 + F06 — a NULL agent_role row renders "-" and the whole timestamp.
async def test_ledger_null_role_event_renders_dash_not_typeerror() -> None:
    from paa.core.types import EventType, new_correlation_id
    from paa.ledger.events import LedgerEvent

    cid = new_correlation_id()
    event = LedgerEvent.create(
        cid,
        EventType.TASK_REQUESTED,
        payload={},
        agent_role=None,
        state_version=None,
        recorded_at=datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC),
    )
    assert event.agent_role is None  # the store's NULL round-trip shape
    console = _console()
    console.print(render_ledger([event], str(cid)))
    out = console.file.getvalue()
    assert "agent=-" in out  # not a TypeError out of the format spec
    assert "v-" in out
    assert "03:04:05" in out  # F06: minutes render, no stray "%:" garbage
    assert "%" not in out


# F02 — the dispatch error echo escapes the operator's markup.
async def test_run_tui_survives_markup_in_the_operators_input(
    monkeypatch: Any, paa_home: Any
) -> None:
    from paa.tui.runner import run_tui

    console = _captured_console(monkeypatch)
    rt = _LoopRuntime()
    lines = iter(["[/red]x", "q"])

    def reader() -> str | None:
        try:
            return next(lines)
        except StopIteration:
            return None

    await run_tui(stdin=reader, rt=rt)
    out = console.file.getvalue()
    # The tokens rendered literally (escaped, not parsed), and the loop
    # survived to the quit — closed once, at teardown, not mid-session.
    assert "unknown command: [/red]x" in out
    assert rt.closed is True


# F03 — a refusing gate prints its PaaError instead of killing the loop.
async def test_run_tui_survives_a_refused_gate_command(
    monkeypatch: Any, paa_home: Any
) -> None:
    from paa.core.errors import PaaError
    from paa.tui.runner import run_tui

    console = _captured_console(monkeypatch)
    rt = _LoopRuntime()

    class _RefusingOrchestrator:
        async def clear_human_gate(
            self,
            cid: Any,
            *,
            approved: bool,
            note: str | None,
            approver: Any = None,
        ) -> Any:
            raise PaaError("task is not awaiting human attestation")

    rt.orchestrator = _RefusingOrchestrator()
    lines = iter(["gate 12345678-1234-1234-1234-123456789012 --approve", "q"])

    def reader() -> str | None:
        try:
            return next(lines)
        except StopIteration:
            return None

    await run_tui(stdin=reader, rt=rt)
    out = console.file.getvalue()
    assert "task is not awaiting human attestation" in out
    # The refusal did not end the session: the loop ran on to the quit.
    assert rt.closed is True


# F05 — a None vector store renders "n/a", never the string's class name.
def test_empty_dashboard_vector_store_none_renders_n_a() -> None:
    console = _console()
    console.print(
        render_dashboard(
            Snapshot(rows=[], runtime_info={"policy_mode": "ask", "vector_store": None})
        )
    )
    out = console.file.getvalue()
    assert "vector: n/a" in out
    assert "vector: str" not in out


# F07 — _build_info supplies the version the doctor row reads.
async def test_runner_build_info_supplies_the_version_the_doctor_row_reads(
    tmp_path: Any,
) -> None:
    from types import SimpleNamespace

    from paa import __version__
    from paa.tui.runner import _build_info

    class _Ledger:
        async def open_correlations(self) -> list[Any]:
            return []

    settings = SimpleNamespace(
        home=str(tmp_path),
        policy=SimpleNamespace(mode=SimpleNamespace(value="ask")),
        reflection=SimpleNamespace(enabled=True),
    )
    rt = SimpleNamespace(
        db=SimpleNamespace(),
        ledger=_Ledger(),
        sandbox=None,
        vector_store=None,
        graph_store=None,
        queue=None,
        model_router=None,
    )
    info = await _build_info(settings, rt)
    assert info["version"] == __version__
    console = _console()
    console.print(render_doctor(info))
    out = console.file.getvalue()
    assert "version" in out
    assert __version__ in out


# F08 — quoted goals group into one token and are stored unmangled; an
# apostrophe inside a goal stays content (the reason posix=True is refused).
def test_dispatcher_quotes_group_but_do_not_persist() -> None:
    from paa.tui.dispatcher import CommandKind, dispatch

    snapshot = _row()
    quoted = dispatch('new "fix the bug"', snapshot)
    assert quoted.kind is CommandKind.NEW
    assert quoted.args["goal"] == "fix the bug"

    apostrophe = dispatch("new summarise today's notes", snapshot)
    assert apostrophe.args["goal"] == "summarise today's notes"

    cid = "12345678-1234-1234-1234-123456789012"
    drive = dispatch(f'drive "{cid}"', snapshot)
    assert drive.kind is CommandKind.DRIVE
    assert drive.args["correlation_id"] == cid

    gate = dispatch(f'gate {cid} --approve --note "checked and safe"', snapshot)
    assert gate.args["note"] == "checked and safe"


# F09 — the goal preview truncates for a dict request (the normal shape).
async def test_gather_rows_truncates_the_goal_preview(db: Any, ledger: Any) -> None:
    from types import SimpleNamespace

    from paa.core.types import EventType, new_correlation_id
    from paa.ledger.events import LedgerEvent
    from paa.tui.runner import _gather_rows

    cid = new_correlation_id()
    await ledger.append(
        LedgerEvent.create(cid, EventType.TASK_REQUESTED, payload={"goal": "g" * 70})
    )
    rows = await _gather_rows(SimpleNamespace(ledger=ledger))
    assert len(rows) == 1
    assert rows[0].goal_preview == "g" * 60 + "…"


# F10 — _decision_tracker/_agent_monitor scan the FRESHEST lineages, not the
# oldest 50 (the window _attention_top already established).
async def test_decision_tracker_and_agent_monitor_scan_the_most_recent_lineages(
    db: Any, ledger: Any, monkeypatch: Any
) -> None:
    from types import SimpleNamespace

    from paa.core.types import EventType, new_correlation_id
    from paa.ledger.events import LedgerEvent
    from paa.tui.runner import _agent_monitor, _decision_tracker

    monkeypatch.setattr("paa.tui.runner._PANEL_SCAN_LIMIT", 2)
    cids = [new_correlation_id() for _ in range(3)]  # appended oldest -> newest
    roles = ("role-oldest", "role-mid", "role-newest")
    for idx, cid in enumerate(cids):
        await ledger.append(
            LedgerEvent.create(cid, EventType.TASK_REQUESTED, payload={})
        )
        await ledger.append(
            LedgerEvent.create(
                cid,
                EventType.POLICY_CLEARED,
                payload={"decision": f"D{idx}", "reason": f"r{idx}"},
                agent_role=roles[idx],
            )
        )
    rt = SimpleNamespace(ledger=ledger, agents={})
    decisions = await _decision_tracker(rt)
    assert [entry["policy_decision"] for entry in decisions] == ["D1", "D2"]
    monitor = await _agent_monitor(rt)
    assert monitor["recent_roles"] == ["role-mid", "role-newest"]


# F12 — side-effect commands print no "(no extra view)" placeholder panel.
def test_side_effect_commands_have_no_placeholder_panel() -> None:
    from types import SimpleNamespace

    from paa.tui.dispatcher import CommandKind, CommandResult
    from paa.tui.runner import _display_panels

    rt = SimpleNamespace()
    for kind in (
        CommandKind.NEW,
        CommandKind.DRIVE,
        CommandKind.GATE,
        CommandKind.QUIT,
        CommandKind.IGNORE,
    ):
        panels = asyncio.run(
            _display_panels(rt, CommandResult(kind=kind), DEFAULT_THEME)
        )
        assert panels == [], f"{kind} must print no placeholder panel"


# F14 — theme_names never advertises a name resolve_theme refuses.
def test_theme_names_never_lists_a_name_resolve_theme_refuses(tmp_path: Any) -> None:
    from paa.tui.theme import (
        BUILTIN_THEME_NAMES,
        ThemeError,
        resolve_theme,
        theme_names,
    )

    themes = tmp_path / "themes"
    themes.mkdir()
    (themes / "dusk.toml").write_text(
        '[theme]\n"dashboard.muted" = "dim"\n', encoding="utf-8"
    )
    (themes / ".hidden.toml").write_text("", encoding="utf-8")
    (themes / "my theme.toml").write_text("", encoding="utf-8")

    names = theme_names(tmp_path)
    assert names == [*BUILTIN_THEME_NAMES, "dusk"]
    # Every advertised name must resolve — the docstring's no-drift contract.
    for name in names:
        assert resolve_theme(name, home=tmp_path).name == name
    with pytest.raises(ThemeError):
        resolve_theme(".hidden", home=tmp_path)
    with pytest.raises(ThemeError):
        resolve_theme("my theme", home=tmp_path)
