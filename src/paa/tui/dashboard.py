"""Renderers — turn a :class:`CommandResult` and a runtime snapshot into Rich output.

Each ``render_*`` function is pure given its inputs: it draws into a
:class:`rich.console.Console` and returns nothing. Testable with a captured
:class:`rich.console.StringIOConsole`. The runner drives the loop; these are
presentational only.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from rich.console import Group
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from paa.core.types import ComplexityModality
from paa.improvement.reflection import format_reflection_health
from paa.ledger.replay import TaskPhase
from paa.sandbox.base import sandbox_report_rows
from paa.tui.snapshot import Snapshot
from paa.tui.theme import DEFAULT_THEME, TOKEN_KINDS, Theme

__all__ = [
    "render_dashboard",
    "render_doctor",
    "render_help",
    "render_ledger",
    "render_status",
    "render_transcript",
]


def _phase_colour(phase: TaskPhase, theme: Theme) -> str:
    """One phase's colour, read through the active theme (W9B-4).

    A phase the enum grows without a token for falls back to the
    ``unknown`` token rather than raising mid-render — the dashboard
    loop must not die for a palette gap, and ``unknown`` is the honest
    colour for a phase the theme never heard of.
    """
    token = f"dashboard.phase.{phase.value.lower()}"
    if token in TOKEN_KINDS:
        return theme.colour(token)
    return theme.colour("dashboard.phase.unknown")


def render_help(theme: Theme = DEFAULT_THEME) -> Panel:
    lines = [
        "paa dashboard — command reference",
        "",
        "new <goal>          submit a task and let the agent work",
        "drive <id>          drive a queued task to completion right now",
        # #119: the cancel command and the Ctrl+C contract are commands a
        # reader of help must see to discover the abort path at all — the
        # same reason the quit spellings are all listed (see #145).
        "cancel              abort the in-flight drive",
        "Ctrl+C              aborts the in-flight drive; at the prompt it quits",
        "status <id>         show the projection of a lineage",
        "ledger <id>         walk the event chain for <id>",
        "gate <id> [--approve|--reject]   clear or reject a human gate",
        "doctor              show which backends are live",
        "refresh / r         refresh this snapshot",
        "help                this message",
        "dashboard refreshes after each command; status/ledger accept historical IDs",
        # Every spelling the dispatcher answers with QUIT is listed here
        # (#145): a user who reads help must see the same set the input
        # accepts — the test pins the two surfaces together. The next line
        # states the input model the issue tripped over: `q` is prompt
        # input that quits only once Enter submits it.
        "q / :q / :quit / quit / exit / quit!   exit the dashboard",
        "press Enter to submit a command; Ctrl+D also leaves",
        "",
        "Tip: ``ledger`` shows every event in chronological order — that's the "
        "'explain why' view.",
    ]
    body = Text("\n".join(lines), style=theme.colour("dashboard.text"))
    return Panel(
        body, title="[bold]help[/bold]", border_style=theme.colour("dashboard.border")
    )


def _has_panel_data(value: Any) -> bool:
    """Hide empty panel shells while preserving meaningful false/zero values."""
    if value is None:
        return False
    if isinstance(value, (dict, list, tuple, set, str)):
        return len(value) > 0
    return True


def render_dashboard(snapshot: Snapshot, theme: Theme = DEFAULT_THEME) -> Panel:
    header = Text(
        "paa — command dashboard",
        style=theme.colour("dashboard.header"),
        justify="center",
    )
    # The footer is the one surface BOTH dashboard states render, so the
    # quit cue lives here (#145): the runner is a line-based input() REPL,
    # a bare `q` keypress does nothing until Enter submits it, and nothing
    # on screen named a quit spelling — Ctrl+C was the only discoverable
    # exit. `q` names the primary spelling; help lists every one. Keep the
    # copy to 76 cells: at 80 cols the panel leaves exactly 76 cells of
    # content width, and a folded footer would bury the quit cue on a
    # second centred line.
    footer = Text(
        "type a command and press Enter — q quits; refresh to poll the runtime again.",
        justify="center",
        style=theme.colour("dashboard.muted"),
    )

    # Empty panels are omitted so a clean installation does not spend its
    # first screen on five bordered placeholders.
    panel_specs = (
        (snapshot.attention_top, _panel_attention),
        (snapshot.memory_browser_counts, _panel_memory),
        (snapshot.decision_tracker, _panel_decisions),
        (snapshot.autonomy_state, _panel_autonomy),
        (snapshot.agent_monitor, _panel_agents),
    )
    panels: list[Any] = [
        render_panel(value, theme)
        for value, render_panel in panel_specs
        if not _is_empty_panel(value)
    ]

    if not snapshot.rows:
        muted = theme.colour("dashboard.muted")
        # Text never parses console markup: the theme colour rides the
        # `style=` argument, not a bracketed tag inside the string (which
        # would render as literal "[grey50]…[/grey50]" junk).
        empty_label = (
            f"tasks unavailable — {snapshot.tasks_error}"
            if snapshot.tasks_error
            else "no active tasks"
        )
        empty = Text(empty_label, justify="center", style=muted)
        # ``type(x or 'n/a')`` would print the *string's* class name —
        # "vector: str" — whenever no vector store is live, so the label
        # takes the type off the object itself and falls back to "n/a".
        vector = snapshot.runtime_info.get("vector_store")
        vector_label = type(vector).__name__ if vector is not None else "n/a"
        summary = Text(
            # The builder supplies `policy_mode` (see runner._build_info);
            # there is no `mode` key, and a wrong key here would render
            # "mode: ?" on the default first screen forever.
            f"mode: {snapshot.runtime_info.get('policy_mode', '?')}   "
            f"vector: {vector_label}",
            justify="center",
            style=muted,
        )
        extras: list[Any] = panels or [
            Text("no additional panels have data yet", style=muted, justify="center")
        ]
        return Panel(
            Group(header, empty, summary, *extras, footer),
            border_style=theme.colour("dashboard.border"),
        )

    table = Table(expand=True, box=None, show_header=True, header_style="bold")
    table.add_column("id", overflow="fold")
    table.add_column("phase", no_wrap=False)
    table.add_column("mod", no_wrap=True)
    table.add_column("att", justify="right")
    table.add_column("tok", justify="right")
    table.add_column("goal", overflow="fold")
    for row in snapshot.rows:
        table.add_row(
            _short_id(row.correlation_id),
            Text(row.phase.value, style=_phase_colour(row.phase, theme)),
            row.modality.value,
            str(row.attempts),
            str(row.tokens_consumed),
            # goal_preview is caller-supplied text: Text makes it literal
            # (the markup=False precedent from W1 P-001 at render time). A
            # str cell would parse "[red]" as style and crash on "[/red]".
            Text(row.goal_preview or ""),
        )

    return Panel(
        Group(header, table, *panels, footer),
        border_style=theme.colour("dashboard.border"),
    )


def _is_empty_panel(value: Any) -> bool:
    return value is None or (isinstance(value, (list, tuple, dict)) and len(value) == 0)


def _panel_no_data(name: str, theme: Theme) -> Panel:
    return Panel(
        Text("No data yet", style=theme.colour("dashboard.muted")),
        title=name,
        border_style=theme.colour("dashboard.border"),
    )


def _cell_text(value: Any) -> Text:
    # ``-`` for null (the same empty rendering the ledger view prints); Text
    # keeps hostile strings literal (see render_dashboard).
    return Text("-" if value is None else str(value))


def _panel_attention(value: Any, theme: Theme) -> Panel:
    name = "attention_top"
    if _is_empty_panel(value):
        return _panel_no_data(name, theme)
    if isinstance(value, dict):
        # A {id: score} mapping: rank by score descending when numeric so
        # the row order is the attention order, not the dict order.
        def _score(item: tuple[str, Any]) -> float:
            try:
                return float(item[1])
            except (TypeError, ValueError):
                return 0.0

        items = sorted(value.items(), key=_score, reverse=True)
        table = Table(show_header=True, header_style="bold", expand=True)
        table.add_column("rank", justify="right")
        table.add_column("id", overflow="fold")
        table.add_column("score", justify="right")
        for rank, (cid, score) in enumerate(items, start=1):
            table.add_row(str(rank), _cell_text(cid), _cell_text(score))
        return Panel(table, title=name, border_style=theme.colour("dashboard.border"))
    if isinstance(value, (list, tuple)):
        # Ranked rows: list order *is* the ranking (P-07 fills this). Dict
        # entries render one row per key; scalars render one row each.
        if value and isinstance(value[0], dict):
            columns: list[str] = []
            for item in value:
                if isinstance(item, dict):
                    for key in item:
                        if key not in columns:
                            columns.append(key)
            table = Table(show_header=True, header_style="bold", expand=True)
            table.add_column("rank", justify="right")
            for key in columns:
                table.add_column(key, overflow="fold")
            for rank, item in enumerate(value, start=1):
                row: list[Any] = [str(rank)]
                if isinstance(item, dict):
                    for key in columns:
                        row.append(_cell_text(item.get(key)))
                else:
                    # Mixed list (first entry was a dict, this one is not):
                    # a malformed panel must not crash the loop.
                    row.append(_cell_text(item))
                    row.extend([_cell_text(None)] * (len(columns) - 1))
                table.add_row(*row)
            return Panel(table, title=name, border_style=theme.colour("dashboard.border"))
        table = Table(show_header=True, header_style="bold", expand=True)
        table.add_column("rank", justify="right")
        table.add_column("value", overflow="fold")
        for rank, item in enumerate(value, start=1):
            table.add_row(str(rank), _cell_text(item))
        return Panel(table, title=name, border_style=theme.colour("dashboard.border"))
    return Panel(Text(str(value)), title=name, border_style=theme.colour("dashboard.border"))


def _counts_table(title: str, counts: dict[Any, Any]) -> Table:
    table = Table(show_header=True, header_style="bold")
    table.add_column(title, overflow="fold")
    table.add_column("count", justify="right")
    # Deterministic total order: count descending, then name ascending, so
    # the rendered ranking is reproducible across runs and substrates.
    # Non-numeric counts sort as 0 rather than raising.
    def _order(key: Any) -> tuple[float, str]:
        raw = counts[key]
        count = float(raw) if isinstance(raw, (int, float)) else 0.0
        return (-count, str(key))

    for key in sorted(counts, key=_order):
        table.add_row(_cell_text(key), _cell_text(counts[key]))
    return table


def _panel_memory(value: Any, theme: Theme) -> Panel:
    name = "memory_browser_counts"
    if _is_empty_panel(value):
        return _panel_no_data(name, theme)
    if isinstance(value, dict) and ("total" in value or "by_domain" in value):
        total = value.get("total", 0)
        by_domain = value.get("by_domain") or {}
        by_status = value.get("by_status") or {}
        chunks: list[Any] = [Text(f"total: {total}")]
        if isinstance(by_domain, dict) and by_domain:
            chunks.append(_counts_table("domain", by_domain))
        if isinstance(by_status, dict) and by_status:
            chunks.append(_counts_table("status", by_status))
        return Panel(Group(*chunks), title=name, border_style=theme.colour("dashboard.border"))
    if isinstance(value, dict):
        # A plain {domain: count} mapping from a different caller.
        return Panel(
            _counts_table("domain", value),
            title=name,
            border_style=theme.colour("dashboard.border"),
        )
    return Panel(Text(str(value)), title=name, border_style=theme.colour("dashboard.border"))


def _panel_decisions(value: Any, theme: Theme) -> Panel:
    name = "decision_tracker"
    if _is_empty_panel(value):
        return _panel_no_data(name, theme)
    if isinstance(value, (list, tuple)):
        table = Table(show_header=True, header_style="bold", expand=True)
        table.add_column("id", overflow="fold")
        table.add_column("decision", overflow="fold")
        table.add_column("reason", overflow="fold")
        for item in value:
            if isinstance(item, dict):
                table.add_row(
                    _cell_text(item.get("correlation_id")),
                    _cell_text(item.get("policy_decision")),
                    _cell_text(item.get("policy_reason")),
                )
            else:
                table.add_row(_cell_text(item), _cell_text(None), _cell_text(None))
        return Panel(table, title=name, border_style=theme.colour("dashboard.border"))
    return Panel(Text(str(value)), title=name, border_style=theme.colour("dashboard.border"))


def _panel_autonomy(value: Any, theme: Theme) -> Panel:
    name = "autonomy_state"
    if _is_empty_panel(value):
        return _panel_no_data(name, theme)
    if isinstance(value, dict):
        mode = value.get("mode", "?")
        awaiting = value.get("awaiting_gates", 0)
        ids = value.get("awaiting_ids") or []
        chunks: list[Any] = [Text(f"mode: {mode}")]
        chunks.append(Text(f"awaiting gates: {awaiting}"))
        if isinstance(ids, (list, tuple)) and ids:
            for cid in ids:
                chunks.append(Text(f"  {_short_id(cid)}"))
        return Panel(Group(*chunks), title=name, border_style=theme.colour("dashboard.border"))
    return Panel(Text(str(value)), title=name, border_style=theme.colour("dashboard.border"))


def _panel_agents(value: Any, theme: Theme) -> Panel:
    name = "agent_monitor"
    if _is_empty_panel(value):
        return _panel_no_data(name, theme)
    if isinstance(value, dict):
        agents = value.get("agents") or []
        roles = value.get("recent_roles") or []
        chunks: list[Any] = []
        if isinstance(agents, (list, tuple)):
            chunks.append(Text(f"agents: {', '.join(str(a) for a in agents) or 'none'}"))
        else:
            chunks.append(_cell_text(agents))
        if isinstance(roles, (list, tuple)) and roles:
            chunks.append(Text(f"recent roles: {', '.join(str(r) for r in roles)}"))
        return Panel(Group(*chunks), title=name, border_style=theme.colour("dashboard.border"))
    if isinstance(value, (list, tuple)):
        single: list[Any] = [Text(f"agents: {', '.join(str(a) for a in value) or 'none'}")]
        return Panel(Group(*single), title=name, border_style=theme.colour("dashboard.border"))
    return Panel(Text(str(value)), title=name, border_style=theme.colour("dashboard.border"))


def _short_id(cid: Any) -> str:
    s = str(cid)
    return s[:8] + "…" if len(s) > 11 else s


def render_status(
    projection: dict[str, Any],
    theme: Theme = DEFAULT_THEME,
    *,
    rollup: str = "",
) -> Panel:
    """The status panel for one lineage, with the #87 rollup beside the phase.

    ``rollup`` is the pre-derived run-level suffix (``" (dry-run)"`` / ``""
    " (completed-with-skips)""`` — see :func:`paa.tui.runner
    ._lineage_rollup_suffix`): the phase line is the summary's status word,
    so the caveat rides beside it exactly as the drive echo and the CLI
    task doors print theirs. The default appends nothing, so a caller that
    cannot derive the label (a plain projection dict, a read that failed)
    prints the phase word alone rather than guessing.
    """
    phase = projection.get("phase", TaskPhase.CREATED).value
    modality = projection.get("modality", ComplexityModality.STANDARD).value
    steps = f"{len(projection.get('completed_steps', []))}/{len(projection.get('plan_steps', []))}"
    errors = projection.get("errors", []) or []
    muted = theme.colour("dashboard.muted")
    # content below is a str, so Rich parses it as markup: ledger payloads
    # (error messages, verdicts, awaiting reasons) land here verbatim and a
    # bare "[/red]" would raise MarkupError and kill the dashboard loop.
    # Escape every payload-sourced field — the rule render_dashboard enforces
    # — while the fixed labels and the styled "none" fallback stay markup.
    error_text = "\n".join(
        f"- {escape(str(e.get('event', '?')))}: "
        f"{escape(str(e.get('message') or e.get('reason') or ''))}"
        for e in errors[:5]
    ) or f"[{muted}]none[/{muted}]"

    content = (
        f"correlation: {escape(str(projection.get('correlation_id', '-')))}\n"
        f"session: {escape(str(projection.get('session_id') or '-'))}\n"
        f"phase: {phase}{rollup}\n"
        f"modality: {modality}\n"
        f"steps: {steps} done\n"
        f"attempts: {projection.get('attempts', 0)}\n"
        f"tokens consumed: {projection.get('tokens_consumed', 0)}\n"
        f"policy: {escape(str(projection.get('policy_decision') or '-'))}\n"
        f"validation verdict: {escape(str(projection.get('validation_verdict') or '-'))}\n"
        f"awaiting: {escape(str(projection.get('awaiting_reason') or '-'))}\n"
        f"\nerrors:\n{error_text}"
    )
    return Panel(
        content,
        title="[bold]status[/bold]",
        border_style=theme.colour("dashboard.border"),
    )


def render_ledger(
    events: list[Any], correlation_id: str, theme: Theme = DEFAULT_THEME
) -> Panel:
    if not events:
        muted = theme.colour("dashboard.muted")
        return Panel(
            Text(f"no events for {correlation_id}", style=muted),
            title="[bold]ledger[/bold]",
        )
    lines: list[str] = []
    for i, e in enumerate(events, start=1):
        etype = getattr(e, "event_type", None)
        when = getattr(e, "recorded_at", None)
        when_s = when.strftime("%H:%M:%S") if isinstance(when, datetime) else "-"
        # getattr only guards a *missing* attribute: LedgerEvent.agent_role
        # is str | None and the store round-trips a NULL column as None, so a
        # present-but-None value must be normalised too — formatting None
        # with a format spec raises TypeError and kills the whole loop.
        agent = getattr(e, "agent_role", None) or "-"
        raw_version = getattr(e, "state_version", None)
        version = "-" if raw_version is None else raw_version
        lines.append(
            f"{i:>2}. v{version:<4} [{etype.value if etype else '?'}] agent={agent:<18} {when_s}"
        )
    body = Text("\n".join(lines))
    return Panel(
        body,
        title=f"[bold]ledger[/bold]  {correlation_id[:8]}…",
        border_style=theme.colour("dashboard.border"),
    )


def _type_label(value: Any) -> str:
    if isinstance(value, str):
        return value
    return type(value).__name__ if value else "none"


def render_doctor(info: dict[str, Any], theme: Theme = DEFAULT_THEME) -> Panel:
    table = Table(show_header=True, header_style="bold", expand=True)
    table.add_column("component", style=theme.colour("dashboard.accent"))
    table.add_column("status")
    table.add_row("version", info.get("version", "?"))
    table.add_row("home", str(info.get("home", "?")))
    table.add_row("permission mode", info.get("policy_mode", "?"))
    table.add_row("relational", info.get("relational", "?"))
    vector = info.get("vector_store")
    graph = info.get("graph_store")
    queue = info.get("queue")
    vector_label = _type_label(vector)
    graph_label = _type_label(graph)
    queue_label = _type_label(queue)
    model_router = info.get("model_router")
    mr_label = _type_label(model_router)
    table.add_row("vector", vector_label)
    table.add_row("graph", graph_label)
    table.add_row("queue", queue_label)
    table.add_row("model router", mr_label)
    sandbox = info.get("sandbox")
    facts = info.get("sandbox_facts") or {}
    if sandbox is not None:
        # The same formatter the CLI uses, so the two surfaces of one runtime
        # cannot disagree about the same host.
        rows = sandbox_report_rows(facts)
        if rows:
            for label, value in rows:
                table.add_row(label, value)
        else:
            # A backend that reported no facts at all still has a name and a
            # level; showing nothing would look like "no sandbox". The level
            # is compared against ``None`` and not for truthiness:
            # ``IsolationLevel.NONE`` is 0, and 0 is falsy.
            level = getattr(sandbox, "isolation_level", None)
            sb_name = sandbox.name if not isinstance(sandbox, str) else sandbox
            table.add_row(
                "sandbox",
                f"{sb_name} ({getattr(level, 'name', '?')})" if level is not None else sb_name,
            )
    else:
        muted = theme.colour("dashboard.muted")
        table.add_row("sandbox", f"[{muted}]none (dry-run)[/{muted}]")
    open_tasks = len(info.get("open_tasks", []))
    table.add_row("open tasks", str(open_tasks))
    # PLAN:integration-fix:P013 — the TUI mirror of the CLI doctor's
    # reflection row, fed by the runner's info dict (same label, same value
    # strings as format_reflection_health). Missing keys render disabled,
    # which matches the ReflectionSettings default.
    table.add_row("reflection.last_run_age_days", _reflection_doctor_value(info))
    return Panel(table, border_style=theme.colour("dashboard.border"))


def _reflection_doctor_value(info: dict[str, Any]) -> str:
    """The doctor reflection value from a runner info dict (P013 mirror).

    Renders the shared :func:`format_reflection_health` rule (the same one
    the CLI doctor uses) over the runner-populated keys, so the two
    surfaces of one home cannot disagree about the same week. Missing
    keys render ``disabled`` — the ReflectionSettings default. Only the
    dashboard's key adaptation lives here; the formatted value itself is
    the shared formatter's, never a second spelling of it.
    """
    health = {
        "enabled": info.get("reflection_enabled", False),
        "last_run_age_days": info.get("reflection_last_run_age_days"),
        "stale": info.get("reflection_stale", False),
    }
    return format_reflection_health(health)


def render_transcript(
    lines: list[str], hint: str | None = None, theme: Theme = DEFAULT_THEME
) -> Group:
    rendered: list[Any] = []
    for line in lines:
        # The muted set is the same prefix shape as before the theme seam:
        # transcript lines the dashboard itself prefixed stay de-emphasised.
        style = (
            theme.colour("dashboard.muted")
            if any(line.startswith(p) for p in ("> ", "(", "[", "→"))
            else theme.colour("dashboard.text")
        )
        rendered.append(Text(line, style=style))
    if hint is not None:
        rendered.append(Text(hint, style=theme.colour("dashboard.hint")))
    if not rendered:
        rendered.append(
            Text("(no transcript yet)", style=theme.colour("dashboard.empty"))
        )
    return Group(*rendered)
