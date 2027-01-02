"""The ``paa`` command line — the first way a human drives the runtime.

Every command except ``serve`` is one-shot: it builds a :class:`Runtime`, does
one thing, prints a result, and closes cleanly. ``serve`` is the long-running
path — it stands up the API and the background daemon over a single shared
runtime.

Design choices worth knowing:

* **``paa ledger`` is the "explain why it did that" command.** It walks a task's
  event chain, which is the DoD's explainability requirement made usable from a
  terminal.
* **``paa doctor`` never lies about isolation or backends.** It reports what is
  actually live (embedded vs server, real sandbox vs subprocess), because a
  status command that overstates the security posture is worse than none.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from paa import __version__
from paa.cli.acp import app as acp_app
from paa.cli.attest import attest_app
from paa.cli.attest import verify as verify_command
from paa.cli.backup import backup_app
from paa.cli.chat import app as chat_app
from paa.cli.chat import resolve_theme_option
from paa.cli.coder import register_agent
from paa.cli.eval import eval_app
from paa.cli.improve import improve as improve_command
from paa.cli.mcp import app as mcp_app
from paa.cli.observe import observe as observe_command
from paa.cli.pipeline import app as pipeline_app
from paa.cli.profile import profile_app
from paa.cli.record import record_app
from paa.cli.skills import app as skills_app
from paa.cli.thread import thread_app
from paa.core.types import ComplexityModality, EventType, PermissionMode
from paa.ledger.profiles import PROFILE_DIGESTS
from paa.ledger.recovery import open_task_correlations
from paa.memory.touch import touch_recalled
from paa.models.base import redact
from paa.pipelines.base import (
    RUN_ROLLUP_COMPLETED,
    rollup_label,
    rollup_suffix,
    step_rollup_label,
)
from paa.sandbox.base import collect_sandbox_facts, sandbox_report_rows

if TYPE_CHECKING:
    from paa.config import Settings
    from paa.memory.facts import Fact
    from paa.runtime import Runtime

app = typer.Typer(
    name="paa",
    help="Personal Autonomous Cognitive Operating System Runtime.",
    no_args_is_help=True,
    add_completion=False,
)
# Redirected stdout (the CLI test runner, CI pipes) has no console mode for
# rich's VT probe to read, so a Windows build misdetects it as a "legacy
# console" and reports one cell less than the real width — 79 instead of 80
# under the test runner. A rendered table then re-flows differently than on
# every other platform (the runs table's model column loses the cell that
# holds ``test-mo…``); opting out of the legacy compensation keeps non-tty
# output at the same 80 cells everywhere, while real terminals — Windows
# Terminal included, where the probe succeeds — keep being measured exactly
# as before. Linux never enters the legacy path, so nothing changes there.
console = Console(legacy_windows=False)


@app.callback()
def _configure_cli_logging() -> None:
    """The CLI entry point's log configuration: stderr, at the settings level.

    Unconfigured structlog prints to **stdout** at every level, which corrupts
    the two surfaces whose stdout is a protocol: ``paa mcp serve`` (JSON-RPC
    frames only — the "stdout discipline" in ``docs/interfaces/mcp-server.md``)
    and ``paa chat`` (the conversation itself). :mod:`paa.tui.chat.journal`'s
    design note already states the intent — "the runtime's own log
    configuration belongs to the CLI entry point" — this callback is that
    sentence made true. Diagnostics go to stderr; stdout stays a surface.

    Skipped under the test runner (``PYTEST_CURRENT_TEST``): an in-process
    ``CliRunner`` invocation would otherwise install the production level
    filter (INFO) into the suite's global structlog, silently dropping the
    DEBUG events other tests capture with
    ``structlog.testing.capture_logs`` — the suite owns log configuration
    inside pytest; the real-process behaviour is proven by
    ``scripts/mcp_stdio_smoke.py``, which spawns the command as a child.

    Idempotent and cheap: :func:`configure_logging` re-resolves on every call
    (``cache_logger_on_first_use=False``), so a later surface (the chat TUI
    redirecting to a file) can still reconfigure without fighting a stale
    cache.
    """
    import os

    if "PYTEST_CURRENT_TEST" in os.environ:
        return

    from paa.observability.logging import configure_logging

    try:
        from paa.config import get_settings

        configure_logging(get_settings())
    except Exception:
        # Bad settings must surface through the *command* that needs them —
        # with its own "invalid configuration" message and exit code, not as
        # a traceback from a logging callback that ran first. Logging falls
        # back to defaults (stderr, INFO), which is all this callback needs.
        configure_logging()


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


async def _build_runtime(
    *, run_recovery: bool = False, unattended: bool = False
) -> Runtime:
    # Imported here rather than at module scope: the runtime pulls in the
    # agent hierarchy, the ledger and the storage stack, and a CLI that only
    # prints its version should not pay for that. The annotation names the
    # class through a ``TYPE_CHECKING`` import, so the runtime import stays
    # lazy — the name is needed to *type* the return, not to run the
    # function.
    from paa.runtime import Runtime

    # Bad settings must refuse cleanly, not crash: every one-shot command
    # reaches ``Settings`` through this door, and a configuration error the
    # operator caused is a named refusal (the ``serve`` door's own
    # ``invalid configuration: …``, exit 1), never a ``ValidationError``
    # traceback. ``get_settings`` is cached, so this is the same object
    # ``Runtime.build`` reads — the pre-flight costs a dictionary hit.
    _settings_or_refuse()
    # ``unattended`` rides to the sandbox acquire (P2-1): the daemon door
    # refuses an advisory-containment degrade; every interactive caller
    # keeps the default (and the warning).
    return await Runtime.build(run_recovery=run_recovery, unattended=unattended)


def _finding_messages(findings: Any, limit: int = 4) -> list[str]:
    """One human line per finding, from the shapes the ledger actually carries.

    The findings on a rejection come from two vocabularies — the engine's
    check payloads (a ``check`` name plus a nested ``findings`` list of rule
    violations) and the refusal synthesis / model answers (flat dicts with a
    ``message``). A CLI line is a hint, not a report, so only the first few
    messages are rendered and long values are cut hard.
    """
    if not isinstance(findings, list):
        return []
    out: list[str] = []
    for item in findings[:limit]:
        if not isinstance(item, dict):
            out.append(str(item)[:200])
            continue
        label = item.get("check") or item.get("rule")
        direct = item.get("message")
        if isinstance(direct, str) and direct:
            out.append(f"{label}: {direct}" if label else direct)
            continue
        nested = item.get("findings")
        if isinstance(nested, list):
            for sub in nested[:3]:
                if isinstance(sub, dict) and isinstance(sub.get("message"), str):
                    where = sub.get("rule") or sub.get("severity") or "finding"
                    out.append(
                        f"{label}: {where} {sub['message']}"
                        if label
                        else f"{where} {sub['message']}"
                    )
    return out


def _rejection_reason(payload: Mapping[str, Any]) -> str | None:
    """Format one ``VALIDATION_FAILED`` payload's recorded reason (issue #205).

    The payload carries the critic's verdict and findings; the CLI's job is
    to render them as one line a user can act on — the reason the rejection
    was recorded for in the first place.
    """
    verdict = payload.get("verdict")
    if not isinstance(verdict, str):
        return None
    messages = _finding_messages(payload.get("findings"))
    if messages:
        return f"{verdict} — {'; '.join(messages)}"
    return verdict


def _last_validation_reason(errors: list[dict[str, Any]]) -> str | None:
    """The most recent recorded validation reason of a task, or ``None``.

    Walks the projection's ``errors`` list backwards: the newest rejection
    is the one a user staring at a FAILED task needs named, and older ones
    are the retry history the ledger still keeps.
    """
    for entry in reversed(errors):
        if entry.get("event") == EventType.VALIDATION_FAILED.value:
            reason = _rejection_reason(entry)
            if reason:
                return reason
    return None


def _outcome_reason(outcome: Any) -> str | None:
    """The reason line for a finished task: rejection first, error second.

    A rejected step's ``VALIDATION_FAILED`` reason says what to fix; the
    task-level ``error`` ("step exhausted its retry budget") only says that
    it could not. The richer record wins when both exist.
    """
    projection = getattr(outcome, "projection", None)
    reason = _last_validation_reason(list(getattr(projection, "errors", None) or []))
    if reason:
        return reason
    error = getattr(outcome, "error", None)
    if isinstance(error, dict):
        message = error.get("message")
        if isinstance(message, str):
            return message
    return None


async def _task_rollup_label(rt: Runtime, correlation_id: uuid.UUID, phase: Any) -> str:
    """The task door's #87 rollup label, or ``""`` when it cannot be derived.

    Only a ``COMMITTED`` task gets one: every other phase is its own honest
    answer and nothing "silent-succeeded". A plain ``completed`` label is
    suppressed too — ``COMMITTED`` beside ``(completed)`` is the phase
    vocabulary restated, not new information; only the caveats
    (``dry-run``, ``completed-with-skips``) are worth the reader's eye.
    The label is derived from the lineage's own step rows — never stored —
    and a read that fails appends nothing rather than guessing, so a
    telemetry hiccup cannot mint a wrong run-level status on a summary the
    operator is about to trust.
    """
    if str(getattr(phase, "value", "")) != "COMMITTED":
        return ""
    try:
        events = await rt.ledger.read_correlation(correlation_id)
    except Exception:  # pragma: no cover - the run just used this ledger
        return ""
    label = step_rollup_label(events)
    return "" if label == RUN_ROLLUP_COMPLETED else label


# ---------------------------------------------------------------------------


@app.command()
def version() -> None:
    """Print the runtime version."""
    console.print(f"paa {__version__}")


@app.command()
def submit(
    goal: str = typer.Argument(..., help="What you want the runtime to do."),
    modality: str | None = typer.Option(None, help="SIMPLE|STANDARD|COMPLEX|MAX"),
    run: bool = typer.Option(True, help="Run to completion now (else just queue)."),
    agent: str | None = typer.Option(None, help="Target a specific agent, bypassing routing."),
    pipeline: str | None = typer.Option(
        None,
        "--pipeline",
        help="Route the goal through a named pipeline instead of the "
        "default plan-execute-critique path — the same explicit, "
        "mandate-scoped selection as `paa pipeline run <name> --allow "
        "<name>`, from the submit door.",
    ),
) -> None:
    """Submit a task and (by default) run it to a terminal state."""

    # Converted at the door, before anything is built: a bad flag costs no
    # runtime build, and the refusal mirrors the ``mode`` command's
    # except-ValueError pattern.
    try:
        mod = ComplexityModality(modality.upper()) if modality else None
    except ValueError:
        console.print(
            f"[red]unknown modality {modality!r}[/red] — "
            f"expected one of {', '.join(m.value for m in ComplexityModality)}"
        )
        raise typer.Exit(1) from None

    # The named-pipeline routing has its own path, so the options that
    # only mean something on the default task pipeline are refused here,
    # at the door — an option silently ignored is an operator belief the
    # run will not honour.
    if pipeline is not None:
        if agent is not None:
            console.print(
                "[red]--pipeline and --agent are mutually exclusive[/red] — "
                "a named pipeline brings its own agents"
            )
            raise typer.Exit(1)
        if not run:
            console.print(
                "[red]--pipeline runs the named pipeline now[/red] — queueing "
                "(run=false) is the default task pipeline's path"
            )
            raise typer.Exit(1)
        if modality is not None:
            console.print(
                "[red]--modality applies to the default task pipeline[/red] — "
                "a named pipeline runs its own path"
            )
            raise typer.Exit(1)

    async def _do() -> None:
        from paa.core.errors import PaaError
        from paa.ledger.mandate import explicit_mandate

        if pipeline is not None:
            from paa.cli.pipeline import route_through_pipeline

            # The named pipeline IS the mandate's scope: the same
            # explicit, mandate-scoped selection `paa pipeline run
            # <name> --allow <name>` runs, from the submit door. A
            # refusal — an unknown name, a local manifest — is named
            # here before any runtime is built.
            await route_through_pipeline(pipeline, goal, allow=[pipeline])
            return

        rt = await _build_runtime()
        try:
            # An operator at the CLI is the explicit requester: the CLI
            # asserts it, and the server stamps the effective policy
            # version, so the record cannot claim a policy it never saw.
            mandate = explicit_mandate(
                kind="cli", requester_id="operator", policy=rt.settings.policy
            )
            try:
                cid = await rt.submit(
                    goal, modality=mod, target_agent=agent, mandate=mandate
                )
            except PaaError as exc:
                console.print(f"[red]mandate refused:[/red] {exc.message}")
                raise typer.Exit(1) from exc
            console.print(f"[bold]correlation:[/bold] {cid}")
            if run:
                outcome = await rt.run(cid)
                # ``Runtime.run`` returns a TaskOutcome for the default task
                # pipeline, but a builtin.manager lineage comes back as a
                # PipelineResult (status/summary) — the run itself finished
                # either way, so report the shape that actually arrived.
                phase = getattr(outcome, "phase", None)
                if phase is not None:
                    colour = "green" if outcome.ok else "yellow"
                    # #87: the run-level rollup — a COMMITTED task whose
                    # steps ran on the dry-run backend must not read as
                    # executed work. The suffix is empty for a plain
                    # completed run, so the honest lifecycle tests' pinned
                    # lines are unchanged.
                    label = await _task_rollup_label(rt, cid, phase)
                    console.print(
                        f"[{colour}]phase: {phase.value}"
                        f"{rollup_suffix(phase.value, label)}[/{colour}]"
                    )
                    if outcome.error:
                        console.print(f"[red]error:[/red] {outcome.error}")
                else:
                    colour = (
                        "green"
                        if outcome.status.value == "completed"
                        else "yellow"
                    )
                    suffix = rollup_suffix(
                        outcome.status.value, rollup_label(outcome.status, outcome.metrics)
                    )
                    console.print(
                        f"[{colour}]status: {outcome.status.value}{suffix}[/{colour}]"
                        f" {outcome.summary}"
                    )
            else:
                console.print("[dim]queued (run with the daemon or `paa run <id>`)[/dim]")
        finally:
            await rt.close()

    _run(_do())


@app.command()
def run(correlation_id: str = typer.Argument(..., help="A queued task's id.")) -> None:
    """Drive an already-submitted task to a terminal state."""

    async def _do() -> None:
        rt = await _build_runtime()
        try:
            resolved = await _resolve_task(rt, correlation_id)
            outcome = await rt.run(resolved)
            # The two shapes ``submit`` prints: a builtin.manager lineage
            # returns a PipelineResult, which carries no ``phase``.
            phase = getattr(outcome, "phase", None)
            if phase is not None:
                # #87: same rollup as the submit door — a planning-only
                # (dry-run backend) task that reaches COMMITTED says so on
                # the one line the user reads.
                label = await _task_rollup_label(rt, resolved, phase)
                console.print(f"phase: {phase.value}{rollup_suffix(phase.value, label)}")
                # Issue #205: a FAILED task must say why, not just that it
                # failed — the recorded rejection reason (or, failing that,
                # the task-level error) is one line the user can act on.
                reason = _outcome_reason(outcome)
                if reason:
                    # The reason is model-controlled text: a stray ``[/...]``
                    # in it would otherwise close this markup span and mangle
                    # or crash the line (acp.py prints chunks with
                    # ``markup=False`` for the same reason; ``escape`` is the
                    # one-line form used by the TUI surfaces).
                    console.print(f"[red]reason:[/red] {escape(reason)}")
            else:
                suffix = rollup_suffix(
                    outcome.status.value, rollup_label(outcome.status, outcome.metrics)
                )
                console.print(
                    f"status: {outcome.status.value}{suffix} {outcome.summary}"
                )
        finally:
            await rt.close()

    _run(_do())


@app.command()
def status(correlation_id: str = typer.Argument(...)) -> None:
    """Show the current replayed state of a task."""

    async def _do() -> None:
        rt = await _build_runtime()
        try:
            resolved = await _resolve_task(rt, correlation_id)
            p = await rt.project(resolved)
            # #87: the status door prints the phase word as its summary of
            # the run, so the run-level rollup rides beside it — the same
            # derivation the submit/run doors print, so a dry-run or
            # skipped-part run cannot read as fully-executed here either.
            label = await _task_rollup_label(rt, resolved, p.phase)
            table = Table(show_header=False, box=None)
            table.add_row("phase", f"{p.phase.value}{rollup_suffix(p.phase.value, label)}")
            table.add_row("modality", p.modality.value)
            table.add_row("steps", f"{len(p.completed_steps)}/{len(p.plan_steps)} done")
            table.add_row("attempts", str(p.attempts))
            table.add_row("tokens", str(p.tokens_consumed))
            # Issue #205: the validation row names the recorded verdict and
            # the most recent rejection's reason — without it a FAILED task's
            # cause was invisible to ``paa status`` though the ledger held it.
            if p.validation_verdict is not None:
                reason = _last_validation_reason(p.errors)
                row = (
                    f"{p.validation_verdict} — {reason}" if reason else p.validation_verdict
                )
                table.add_row("validation", row)
            if p.awaiting_reason:
                table.add_row("awaiting", p.awaiting_reason)
            if p.policy_reason:
                table.add_row("policy", p.policy_reason)
            console.print(table)
        finally:
            await rt.close()

    _run(_do())


class _LedgerDoorGroup(typer.core.TyperGroup):
    """``paa ledger`` is two doors behind one name, and this class is the hinge.

    ``paa ledger <correlation-id>`` — the walk the module docstring names —
    predates the export door; the export needs the group form
    (``paa ledger export <out.jsonl>``). A plain click group would break the
    walk (an id is not a subcommand), so this group resolves *any* first
    word that is not a registered subcommand — a correlation id, which is
    what it always was — to the ``show`` command unchanged. One surface,
    both doors, no ``paa ledger show <id>`` migration the docs would have
    to chase.
    """

    def resolve_command(
        self, ctx: Any, args: list[str]
    ) -> tuple[str | None, Any, list[str]]:
        first = str(args[0]) if args else ""
        if first and not first.startswith("-") and first not in self.commands:
            # The legacy walk: the first positional is the correlation id.
            # Resolved to ``show`` with the FULL arg list — the id is
            # ``show``'s own positional, not the subcommand name.
            return "show", self.get_command(ctx, "show"), list(args)
        return super().resolve_command(ctx, args)


ledger_app = typer.Typer(
    name="ledger",
    help="Ledger doors: walk a task's chain (`paa ledger <id>`), export it as JSONL.",
    no_args_is_help=True,
    cls=_LedgerDoorGroup,
)


@ledger_app.command("show")
def ledger_show(correlation_id: str = typer.Argument(...)) -> None:
    """Walk a task's event chain — the 'explain why it did that' view.

    Reachable both ways it has always been: ``paa ledger <id>`` (the
    original form, still the one the docs name) or ``paa ledger show <id>``
    (the explicit group spelling the export door introduced).
    """

    async def _do() -> None:
        rt = await _build_runtime()
        try:
            resolved = await _resolve_task(rt, correlation_id)
            events = await rt.ledger.read_correlation(resolved)
            if not events:
                # A lineage with a head but no events is an anomaly, not a
                # missing task: the head row is written in the same
                # transaction as the events, so this cannot happen without a
                # damaged ledger. Say which of the two it is.
                console.print("[red]no events recorded for this task[/red]")
                raise typer.Exit(1)
            table = Table("v", "event", "agent", "when")
            for e in events:
                table.add_row(
                    str(e.state_version),
                    e.event_type.value,
                    e.agent_role or "-",
                    e.recorded_at.strftime("%H:%M:%S"),
                )
            console.print(table)
            # The mandate is the lineage's head event (N2.4): name it in
            # full so the authority for this task is visible without
            # opening the raw payload. A lineage with no grant says so by
            # the absence. A head mandate is the first event; scanning the
            # whole chain first is what "shows mandate at head" means and
            # stays correct if the record sits behind another event.
            from paa.ledger.mandate import head_mandate_summary

            summary = head_mandate_summary(events)
            if summary:
                console.print(f"[bold]mandate:[/bold] {summary}")
            # Issue #205: the walk is the "explain why it did that" view, and
            # a rejection it cannot explain is the one case that view exists
            # for — name the most recent recorded validation reason, the same
            # record ``paa run``/``paa status`` surface.
            for event in reversed(events):
                if event.event_type is EventType.VALIDATION_FAILED:
                    reason = _rejection_reason(event.payload)
                    if reason:
                        # Model-controlled text inside a markup line — see the
                        # ``reason:`` site above; escaped the same way.
                        console.print(f"[bold]rejection:[/bold] {escape(reason)}")
                    break
            ok, problems = await rt.ledger.verify_chain(resolved)
            colour = "green" if ok else "red"
            detail = "ok" if ok else str(problems)
            console.print(f"chain integrity: [{colour}]{detail}[/{colour}]")
        finally:
            await rt.close()

    _run(_do())


@ledger_app.command("export")
def ledger_export(
    out_path: Path = typer.Argument(
        ..., help="Where the JSONL lands (parents are created)."
    ),
    since: str = typer.Option(
        None,
        "--since",
        help="Export only events with sequence_id above this cursor (an "
        "incremental export resumes exactly here — the previous export's "
        "last seq). Default: the whole ledger.",
    ),
    as_json: bool = typer.Option(
        False, "--json", help="Print the export summary as JSON."
    ),
) -> None:
    """Export the ledger as ``paa-export/1`` JSONL: one event per line, seq order.

    Every line carries the event's stored chain digest, so the file is a
    faithful copy a consumer can tamper-check against — not a
    re-verification claim. An empty ledger writes an empty file and says
    so; a non-integer ``--since`` is refused, never silently ignored.
    """

    from paa.ledger.export import parse_since

    try:
        bound = parse_since(since)
    except ValueError as exc:
        console.print(f"[red]ledger export refused:[/red] {exc}")
        raise typer.Exit(2) from exc

    async def _do() -> tuple[list[Any], int]:
        from paa.ledger.export import export_jsonl

        rt = await _build_runtime()
        try:
            events = await rt.ledger.events_after(bound)
            return events, await export_jsonl(rt.ledger, out_path, since=since)
        finally:
            await rt.close()

    try:
        result = _run(_do())
    except OSError as exc:
        # An unwritable path is the caller's environment, not a runtime
        # failure: a named refusal, exit 2, nothing half-written (the
        # export opens the file only after the read).
        console.print(f"[red]ledger export refused:[/red] {exc}")
        raise typer.Exit(2) from exc

    events, count = result
    last_seq = events[-1].sequence_id if events else None
    if as_json:
        console.print_json(
            json.dumps(
                {
                    "schema": "paa-export/1",
                    "path": str(out_path),
                    "events": count,
                    "since_seq": bound,
                    "last_seq": last_seq,
                }
            )
        )
    else:
        console.print(
            f"[green]exported[/green] {count} event(s) → {out_path} "
            f"(since seq {bound}, last seq {last_seq})"
        )


@app.command()
def rollback(
    scope: str = typer.Argument(
        ..., help="The lineage whose effects to compensate (a task or run id)."
    ),
    workspace: Path | None = typer.Option(
        None,
        "--workspace",
        "-w",
        help="The workspace root file effects are jailed to (required when the "
        "scope has compensable file effects).",
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the report as JSON."),
    execute: bool = typer.Option(
        False,
        "--yes",
        help="Execute the compensations. Without it the command is a dry run: "
        "it prints the plan and touches nothing — no files, no ledger rows, "
        "no rollback lineage.",
    ),
    coarse: bool = typer.Option(
        False,
        "--coarse",
        help="Include the coarse whole-tree workspace-drift restore in the "
        "plan; with --yes it executes inside the one rollback walk "
        "(newest-first, interleaved with the per-file compensations). "
        "Without --coarse, drift effects are reported unreversed.",
    ),
) -> None:
    """Show what a rollback would do; do it only when told (--yes).

    The DEFAULT is a dry run (plan P-105 — the default changed from
    execute): it prints the plan newest-first — every effect with its
    owner call, the irreversible ones named as unfixable, drift effects
    reported unreversed with the --coarse hint — and exits 0 when the
    plan has actionable compensations, 1 when it has none (unknown
    scope, no effects, all already compensated, only irreversibles or
    unreversed drift), 2 when it cannot run honestly as asked (a scope
    that is not an id, or compensable effects without --workspace). A
    dry run touches nothing: no files, no ledger rows, no lineage.

    --yes executes exactly as the verb always has: it walks the scope's
    effect rows newest-first and settles each one as a fresh, journalled
    action on its own lineage; effects already settled are skipped, so a
    re-run after a crash completes the remainder without
    double-compensating; irreversible effects are reported, not
    "fixed". Exit 0 = at least one effect compensated this run; exit 1
    = nothing to roll back; exit 2 = the rollback cannot run honestly
    as asked (a scope that is not an id, compensable file effects
    without --workspace, or an unresolvable blob).

    --coarse adds the coarse whole-tree restore (the workspace_drift
    kind's restore_snapshot compensation) to the plan, and with --yes
    executes it INSIDE the one rollback walk — newest-first, interleaved
    LIFO with the per-file compensations, sharing the walk's
    exactly-once oracle (never a second walk). Per-file compensations
    execute under plain --yes exactly as before; plain --yes reports a
    drift effect unreversed, its restore waiting for the coarse
    authorization (the two-layer truth).
    """

    async def _do() -> None:
        from paa.effects.registry import EffectRegistry, EffectRegistryError
        from paa.effects.rollback import RollbackRefused, rollback_scope
        from paa.storage.coldlake import get_blob_store

        try:
            resolved = uuid.UUID(scope)
        except ValueError:
            console.print(
                f"[red]usage: {scope!r} is not a task or lineage id (a uuid)[/red]"
            )
            raise typer.Exit(2) from None

        rt = await _build_runtime()
        try:
            if not await rt.ledger.read_correlation(resolved):
                console.print(f"[red]no such task or lineage: {scope}[/red]")
                raise typer.Exit(1)
            try:
                if not execute:
                    # THE PLAN (the default): derived from the ledger
                    # through the same registry readers the walk uses —
                    # the derivation is reused, not re-implemented — and
                    # rendered in the future tense. Nothing is minted,
                    # appended, or written by construction.
                    registry = EffectRegistry(
                        rt.ledger, blob_store=get_blob_store(rt.settings.storage)
                    )
                    effects = await registry.effects_for_scope(resolved)
                    compensated = await registry.compensated_effect_ids()
                    pairs = _rollback_plan_outcomes(
                        effects, compensated, coarse=coarse
                    )
                    outcomes = [outcome for outcome, _ in pairs]
                    pending = [
                        outcome
                        for outcome in outcomes
                        if outcome.status == PLAN_WOULD_COMPENSATE
                    ]
                    if pending and workspace is None:
                        # The same named refusal the walk raises: a plan
                        # that cannot be executed honestly says so.
                        raise RollbackRefused(
                            "compensable file effects need a workspace "
                            "(--workspace, the jail's root) and a blob store "
                            "(where a restore's prior bytes live)",
                            scope=str(resolved),
                            pending=len(pending),
                        )
                    counts = _rollback_plan_counts(outcomes)
                    if as_json:
                        console.print_json(
                            json.dumps(_rollback_plan_json(str(resolved), outcomes))
                        )
                    else:
                        if not pairs:
                            console.print(
                                f"no effects recorded for scope {resolved}"
                            )
                        else:
                            table = Table(
                                "effect",
                                "kind",
                                "owner call",
                                "action",
                                "status",
                                "detail",
                            )
                            plan_palette = {
                                PLAN_WOULD_COMPENSATE: "cyan",
                                "already_compensated": "dim",
                                "irreversible": "yellow",
                                "unreversed": "magenta",
                            }
                            for outcome, action in pairs:
                                status = outcome.status
                                styled = (
                                    f"[{plan_palette[s]}]{s}[/{plan_palette[s]}]"
                                    if (s := status) in plan_palette
                                    else status
                                )
                                table.add_row(
                                    outcome.effect_id[:12],
                                    outcome.kind,
                                    outcome.owner_call,
                                    action,
                                    styled,
                                    outcome.detail,
                                )
                            console.print(table)
                        console.print(
                            f"{counts['would_compensate']} would compensate, "
                            f"{counts['already_compensated']} already, "
                            f"{counts['irreversible']} irreversible, "
                            f"{counts['unreversed']} unreversed — dry run: "
                            "nothing executed, nothing written (pass --yes "
                            "to execute)"
                        )
                    raise typer.Exit(
                        0 if counts["would_compensate"] > 0 else 1
                    )
                report = await rollback_scope(
                    rt.ledger,
                    resolved,
                    workspace_root=workspace,
                    blob_store=get_blob_store(rt.settings.storage),
                    coarse=coarse,
                    paa_home=rt.settings.home,
                )
            except RollbackRefused as exc:
                # The named refusal (missing --workspace, an unresolvable
                # blob) is a usage error: the operator can act on it.
                console.print(f"[red]rollback refused:[/red] {exc}")
                raise typer.Exit(2) from exc
            except EffectRegistryError as exc:
                # The registry's own refusals (an unresolvable blobbed row,
                # a saturated scan) are usage-shaped too: a plan built on a
                # truncated read would understate the work, so it is
                # refused, never prefixed.
                console.print(f"[red]rollback refused:[/red] {exc}")
                raise typer.Exit(2) from exc
            if as_json:
                # "mode" is additive (P-105): every pre-existing key is
                # unchanged, so machine consumers of the executed report
                # keep reading it as before.
                console.print_json(
                    json.dumps({**report.to_json(), "mode": "execute"})
                )
            else:
                table = Table("effect", "kind", "status", "owner call", "detail")
                for entry in report.entries:
                    colour = {
                        "compensated": "green",
                        "already_compensated": "dim",
                        "irreversible": "yellow",
                        "failed": "red",
                        # The plan's palette for the same word — an
                        # unreversed drift effect is reported, not
                        # executed, and the executed table must not
                        # render it like a success.
                        "unreversed": "magenta",
                    }.get(entry.status)
                    status = (
                        f"[{colour}]{entry.status}[/{colour}]" if colour else entry.status
                    )
                    table.add_row(
                        entry.effect_id[:12],
                        entry.kind,
                        status,
                        entry.owner_call,
                        entry.detail,
                    )
                if report.entries:
                    console.print(table)
                # The unreversed count rides the same additive key the
                # JSON summary gained: a plain --yes walk that leaves
                # drift unreversed must not hide it in the count line —
                # the two-layer truth is the operator's to see.
                console.print(
                    f"{report.newly_compensated} compensated, "
                    f"{report.already_compensated} already, "
                    f"{report.irreversible} irreversible, "
                    f"{report.failed} failed, "
                    f"{report.unreversed} unreversed — rollback lineage "
                    f"{report.rollback_lineage}"
                )
            raise typer.Exit(report.exit_code)
        finally:
            await rt.close()

    _run(_do())


@app.command()
def gate(
    correlation_id: str = typer.Argument(...),
    approve: bool = typer.Option(False, "--approve/--reject", help="Clear or reject the gate."),
    note: str | None = typer.Option(None),
    approver: str | None = typer.Option(
        None, help="Asserted approver id (default: your OS user name). Not authenticated."
    ),
) -> None:
    """Clear a task parked on a human-attestation gate."""
    from paa.core.approver import asserted_approver

    async def _do() -> None:
        from paa.core.errors import PaaError

        rt = await _build_runtime()
        try:
            resolved = await _resolve_task(rt, correlation_id)
            state = await rt.orchestrator.clear_human_gate(
                resolved,
                approved=approve,
                note=note,
                approver=asserted_approver(approver),
            )
            console.print(f"phase: {state.phase.value}")
        except PaaError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc
        finally:
            await rt.close()

    _run(_do())


@app.command()
def recover() -> None:
    """Run the post-crash boot sweep and report what it did."""

    async def _do() -> None:
        rt = await _build_runtime(run_recovery=False)
        try:
            report = await rt.boot_recovery()
            if report is None:
                console.print("[dim]no recovery engine configured[/dim]")
                return
            console.print(json.dumps(report.summary(), indent=2))
        finally:
            await rt.close()

    _run(_do())


@app.command()
def doctor() -> None:
    """Report which backends and sandbox are actually live. Never overstates."""

    async def _do() -> None:
        # Through the shared refusal door, not a bare get_settings(): the
        # doctor is exactly the run that meets a misconfigured host, and a
        # raw ValidationError traceback tells the operator less than the
        # validator's own message (the serve door's rule, mirrored here).
        settings = _settings_or_refuse()
        rt = await _build_runtime()
        try:
            table = Table("component", "status")
            table.add_row("version", __version__)
            table.add_row("home", str(settings.home))
            table.add_row("permission mode", settings.policy.mode.value)
            # The configured profile beside the mode it implies (T-005,
            # ADR-0056): the operator sees the effective posture on the same
            # table that already shows the live substrate. The validator at
            # settings load guarantees the pair is consistent, so this row
            # can never contradict the one above.
            configured_profile = settings.policy.profile
            table.add_row(
                "policy profile",
                (
                    f"{configured_profile.value} "
                    f"(sha256:{PROFILE_DIGESTS[configured_profile][:12]})"
                    if configured_profile
                    else "none (mode-only)"
                ),
            )
            # The live substrate, not the configured one. This row used to
            # print ``settings.storage.backend_relational`` — the *setting* —
            # so a deployment configured for Postgres reported "postgres"
            # while the process was using a local SQLite file. A diagnostic
            # that reads a setting instead of the object it describes is a
            # diagnostic that lies, and this one lies about the substrate
            # the ledger is stored in.
            table.add_row("relational", type(rt.db).__name__)
            table.add_row("vector", type(rt.vector_store).__name__ if rt.vector_store else "none")
            table.add_row("graph", type(rt.graph_store).__name__ if rt.graph_store else "none")
            table.add_row("queue", type(rt.queue).__name__ if rt.queue else "none")
            # The cold-lake row (issue #54): the runtime degrades a broken
            # blob store to ``None`` at boot (``runtime.blob_store_unavailable``)
            # — recovery fidelity only, by design — so a SeaweedFS deployment
            # whose credentials drifted used to boot "healthy" with nothing on
            # this table saying why the lake was gone. The row builds through
            # the same factory the boot sweep and the repositories use, so it
            # reports what a write would actually meet, and a refusal prints
            # the error's own details plus the remediation.
            table.add_row("cold lake", _cold_lake_status(settings.storage))
            table.add_row(
                "model router",
                type(rt.model_router).__name__ if rt.model_router else "none",
            )
            sandbox = rt.sandbox
            facts: dict[str, Any] = {}
            if sandbox is not None:
                # ORDERING IS LOAD-BEARING. ``diagnose()`` is what asks the
                # Docker daemon whether the requested OCI runtime is
                # registered, and the isolation level is derived from that
                # answer. Reading the level first would print a stale
                # snapshot — "NAMESPACE" — on the row directly above
                # "runsc (registered)", which is how a diagnostic ends up
                # contradicting itself.
                facts = await _sandbox_facts(sandbox)
                rows = sandbox_report_rows(facts)
                if rows:
                    for label, value in rows:
                        table.add_row(label, value)
                else:
                    table.add_row("sandbox", "none (dry-run)")
            else:
                table.add_row("sandbox", "none (dry-run)")
            # The capture-side honest limit (P-106) beside the substrates it
            # bounds: the cap is a configured *field* (EffectsSettings), so
            # the operator sees the envelope a prior-state capture refuses
            # past — the same row discipline every knob on this table
            # follows (visible, or it does not count as configured).
            table.add_row(
                "capture cap",
                f"{settings.effects.max_capture_bytes} bytes per prior state",
            )
            table.add_row(
                "open tasks",
                str(len(await open_task_correlations(rt.ledger, limit=None))),
            )
            # Mandate basis counts (N2.4, D-8): three separate facts, never
            # folded into one coverage percentage — an implicit mandate is
            # evidence that no authority was recorded, not evidence of one.
            from datetime import UTC, datetime

            from paa.ledger.mandate import count_bases

            mandate_events = await rt.ledger.events_since(
                datetime(1970, 1, 1, tzinfo=UTC),
                event_types=[EventType.MANDATE_GRANTED, EventType.MANDATE_REFUSED],
                limit=100_000,
            )
            counts = count_bases(mandate_events)
            table.add_row("mandate explicit", str(counts.explicit))
            table.add_row("mandate inferred", str(counts.inferred))
            table.add_row("mandate implicit", str(counts.implicit))
            table.add_row("mandate refused", str(counts.refused))
            # H3.3 — the ledger-stall watchdog row. The same verdict the
            # daemon computes (the injectable clock defaults to the real UTC
            # wall clock here), rendered as the named verdict plus its
            # evidence — the window is stated beside the answer, because a
            # "healthy" without its window is a claim, not a fact.
            from paa.ledger.watchdog import StallWatchdog

            watchdog_verdict = await StallWatchdog(
                rt.ledger, stale_after_s=300.0
            ).check()
            table.add_row(
                "ledger watchdog",
                f"{watchdog_verdict.render()} [window 300s]",
            )
            # PLAN:integration-fix:P013 — weekly reflection staleness (T14):
            # the same health format the TUI mirror renders, computed from
            # the live home + enabled flag, not from a setting readout alone.
            from paa.improvement.reflection import (
                format_reflection_health,
                reflection_health,
            )

            table.add_row(
                "reflection.last_run_age_days",
                format_reflection_health(
                    reflection_health(settings.home, enabled=settings.reflection.enabled)
                ),
            )
            # SPEC 2 §3.1 C4.6 — the chat/MCP product surface, under the same
            # rule as every row above: report what is actually live, never
            # what configuration wishes were live. The model check is a
            # registry *lookup*, deliberately not a network call; a key is
            # reported by its environment-variable NAME only, never a value.
            import importlib.util

            from paa.config import (
                chat_model_source_label,
                resolve_chat_model,
                resolved_env_or_dotenv,
            )
            from paa.models.registry import UnknownProviderError, resolve_spec

            effective_model, model_source = resolve_chat_model(
                None, settings.chat, settings.models
            )
            source_note = chat_model_source_label(model_source)
            chat_model = effective_model
            if chat_model == "echo":
                if source_note:
                    table.add_row("chat model", f"echo ({source_note})")
                else:
                    table.add_row(
                        "chat model",
                        "echo (offline fallback declared; no network, no key)",
                    )
            else:
                try:
                    spec = resolve_spec(chat_model)
                except UnknownProviderError as exc:
                    table.add_row("chat model", f"unresolved — {exc}")
                else:
                    key_row = next(
                        (
                            name
                            for name in spec.api_key_env
                            if resolved_env_or_dotenv(name)
                        ),
                        None,
                    )
                    if key_row is not None:
                        table.add_row(
                            "chat model",
                            f"{spec.name} ok ({key_row} set; {source_note})",
                        )
                    elif spec.api_key_env:
                        table.add_row(
                            "chat model",
                            f"{spec.name} ok "
                            f"(key env {'/'.join(spec.api_key_env)} unset; "
                            f"{source_note})",
                        )
                    else:
                        table.add_row(
                            "chat model",
                            f"{spec.name} ok "
                            f"(local row; no key env; {source_note})",
                        )
            mcp_token_env = settings.mcp.token_env
            if resolved_env_or_dotenv(mcp_token_env):
                table.add_row(
                    "mcp token env",
                    f"{mcp_token_env} set (initialize must present it)",
                )
            else:
                table.add_row(
                    "mcp token env",
                    f"{mcp_token_env} unset — the spawn pipe is the trust boundary "
                    "(whoever spawned `paa mcp serve` is the only writer)",
                )
            # Presence probe only, and this row can never fail the doctor:
            # the plain surface needs no extra at all, so a missing Textual
            # is a capability note, not a broken runtime. The note is escaped
            # before it enters the table: rich reads ``[tui]`` as a markup
            # tag, and a diagnostic that renders its own suggestion wrong is
            # a diagnostic that lies.
            import rich.markup

            if importlib.util.find_spec("textual") is not None:
                table.add_row("chat tui", "textual installed")
            else:
                table.add_row(
                    "chat tui",
                    rich.markup.escape(
                        'not installed — `paa chat --plain` works; '
                        '`uv tool install "paa[tui]"` enables the TUI'
                    ),
                )
            # P0.6 named limitations. A missing security component is reported
            # as its own row, never silently omitted: an operator must be able
            # to see that the AST gate, the policy proxy, the signing key or
            # real containment is absent, rather than infer it from a docstring.
            # Each row is a presence probe; none can fail the doctor.
            if importlib.util.find_spec("paa.validation.ast_scanner") is not None:
                table.add_row("ast scanner", "present (deterministic Python pre-scan)")
            else:
                table.add_row(
                    "ast scanner",
                    "ABSENT — Python source runs without the static security gate",
                )
            if importlib.util.find_spec("paa.recorder.proxy") is not None:
                table.add_row(
                    "mcp proxy",
                    "available (`paa record proxy` mediates tool calls through policy)",
                )
            else:
                table.add_row(
                    "mcp proxy",
                    "ABSENT — tool calls are not mediated by the policy proxy",
                )
            # Signing key: presence and *path* only — the key material is never
            # read into the diagnostic, and a private key must never reach the
            # operator's terminal (SPEC §8.2.4 secret minimization).
            key_path = settings.home / "attest" / "attest-key.json"
            if key_path.exists():
                table.add_row("signing key", f"present ({key_path})")
            else:
                table.add_row(
                    "signing key",
                    f"absent ({key_path} — generated on first `paa attest`)",
                )
            # Sandbox adapter: degraded/unsupported is named, not hidden. The
            # isolation level is on the sandbox row above; this row says whether
            # the adapter is fit for real containment at all.
            table.add_row("sandbox adapter", _sandbox_adapter_status(sandbox, facts))
            # The host's capture-tier capability — the doctor's half of §6.2
            # item 6 ("capture tier and mediation coverage"), the fact that
            # appeared on no operator surface before the report layer. Derived
            # ONLY from the probes this doctor already ran (the mcp-proxy
            # presence row above, the sandbox's own isolation report), so the
            # row cannot disagree with them; a dry-run host appends the honest
            # suffix the adapter row already teaches. This is the HOST's
            # capability — a harness adapter's declared evidence_tier is a
            # different fact and the two never merge into one number.
            table.add_row("capture tier", _capture_tier_status(sandbox, facts))
            console.print(table)
        finally:
            await rt.close()

    _run(_do())


async def _sandbox_facts(sandbox: Any) -> dict[str, Any]:
    """The backend's self-report, for :func:`sandbox_report_rows` to render.

    A thin wrapper over :func:`collect_sandbox_facts`, so the CLI and the TUI
    normalise a failed diagnostic the same way — the difference between the
    two surfaces is how they *draw* the facts, not how they obtain them.
    """
    return await collect_sandbox_facts(sandbox)


def _cold_lake_status(storage: Any) -> str:
    """Probe the cold-lake store through the runtime's own factory.

    ``paa.storage.coldlake.get_blob_store`` is the one seam every consumer
    goes through (the boot sweep, the signal and artifact repositories), so
    the doctor asks it directly: what it answers is what a write would meet.
    An S3 construction is the boot-time probe itself — ``ensure_bucket`` is
    part of the store's construction — so a credential drift surfaces here
    as the same refusal the boot degraded to ``None``, and the row renders
    the refusal instead of hiding it. The factory is imported lazily, the
    same way its callers import it, so a laptop install without the ``s3``
    extra keeps working.
    """
    from paa.storage.coldlake import get_blob_store

    try:
        store = get_blob_store(storage)
    except Exception as exc:
        return _cold_lake_failure_status(exc, storage)
    close = getattr(store, "close", None)
    if close is not None:
        close()
    if storage.backend_coldlake in ("s3", "minio"):
        return (
            f"ok — {type(store).__name__} "
            f"(bucket={storage.s3_bucket}, endpoint={storage.s3_endpoint})"
        )
    return f"ok — {type(store).__name__} ({storage.cold_lake_path})"


def _cold_lake_failure_status(exc: Exception, storage: Any) -> str:
    """Render a failed cold-lake construction as the doctor's honest row.

    A refusal (``AccessDenied``) is the issue-#54 shape: the env-var NAMES
    are named — from the settings, never the values — beside the error's own
    details (``str(PaaError)`` carries the bucket, the op, the s3_code) and
    the identity-mismatch reading, so the row is the fix and not just the
    fact. Everything else keeps the doctor's existing tone: the error, named.
    """
    from paa.core.errors import PaaError
    from paa.storage.coldlake.errors import AccessDenied

    if isinstance(exc, AccessDenied):
        return (
            f"refused — {exc}; credential env names "
            f"{storage.s3_access_key_env}/{storage.s3_secret_key_env} "
            "(values are never printed) — compare the credentials the client "
            "signs with against the identity the server loaded; after editing "
            ".env recreate the compose containers (restart does not re-read .env)"
        )
    if isinstance(exc, PaaError):
        return f"unavailable — {exc}"
    return f"failed — {type(exc).__name__}: {exc}"



def _sandbox_adapter_status(sandbox: Any, facts: Mapping[str, Any]) -> str:
    """Name the sandbox adapter's fitness for real containment (P0.6).

    A diagnostic-surface reading of the facts the backend already reported: it
    never re-probes and never raises. The point is that "degraded" and
    "unsupported" are *named*, so an operator does not read a bare
    "subprocess (PROCESS)" and assume the adapter confines a hostile workload.
    """
    if sandbox is None:
        return "unsupported (no sandbox backend — dry-run; nothing is contained)"
    if facts.get("diagnostic_error"):
        return "degraded (diagnostics failed — the adapter could not report itself)"
    level = str(facts.get("isolation_level", "?"))
    if level == "NONE":
        return "degraded (dry-run: nothing executes, nothing is contained)"
    if facts.get("real_containment") is not True:
        return (
            f"degraded ({level}: no syscall boundary; "
            "a confused agent is stopped, a hostile one is not)"
        )
    return f"supported ({level}: real containment)"


def _capture_tier_status(sandbox: Any, facts: Mapping[str, Any]) -> str:
    """The host's capture-tier capability row (§6.2 item 6, host half).

    The same discipline as :func:`_sandbox_adapter_status`: derived only from
    what the doctor's probes already reported — the mcp-proxy presence probe
    and the sandbox's own isolation report — so the row can neither re-probe,
    nor raise, nor disagree with the rows above it. Two named facts, never one
    badge: the tier names its source (the proxy's presence or absence), and a
    host that cannot execute anything says so instead of advertising a tier.
    """
    import importlib.util

    if importlib.util.find_spec("paa.recorder.proxy") is not None:
        tier = "T2 mediation available (mcp proxy present)"
    else:
        tier = "T1 observed only (no proxy on this host)"
    if sandbox is None or str(facts.get("isolation_level", "?")) == "NONE":
        return f"{tier}; dry-run — nothing executes"
    return tier


@app.command()
def serve(
    host: str | None = typer.Option(None, help="Bind host (must be loopback)."),
    port: int | None = typer.Option(None, help="Bind port."),
) -> None:
    """Start the API and the background daemon over one shared runtime."""

    async def _do() -> None:
        import uvicorn

        from paa.api import create_app
        from paa.daemon import Daemon

        settings = _settings_or_refuse()
        # The bind address is settled *before* anything is built or started.
        # A refused bind must not have opened the database, started the
        # daemon, or left a half-started server behind to be cleaned up.
        bind_host = _resolve_bind_host(host, settings)

        # The unattended daemon boot (P2-1): the shared runtime refuses an
        # advisory-containment degrade — named, exit 1, nothing started —
        # unless PAA_ALLOW_PROCESS_SANDBOX=1 (the escape hatch the message
        # carries). The refusal lands *before* the daemon, the API or the
        # database is opened, mirroring the bind-address discipline above.
        from paa.sandbox import ProcessSandboxRefused

        try:
            rt = await _build_runtime(run_recovery=False, unattended=True)
        except ProcessSandboxRefused as exc:
            console.print(f"[red]serve refused:[/red] {exc}")
            raise typer.Exit(1) from exc
        daemon = Daemon(rt)
        api = create_app(rt)

        await daemon.start()
        config = uvicorn.Config(
            api,
            host=bind_host,
            # None is the unset sentinel: an explicit --port 0 (OS-assigned)
            # is a real choice and must not be replaced by the configured
            # port — ``or`` would invert the documented precedence.
            port=settings.api_port if port is None else port,
            log_level=settings.observability.log_level.lower(),
        )
        server = uvicorn.Server(config)
        console.print(
            f"[green]paa serving[/green] on http://{config.host}:{config.port} "
            f"(daemon running)"
        )
        # P2-5: the operator needs to know where the credential lives —
        # the mutating endpoints refuse requests without it. The env token
        # and the file token live in different places; the banner says the
        # true one (REV-1 M-8).
        if settings.api_token is not None:
            console.print(
                "[dim]api auth: all endpoints except /health require the bearer token "
                "set in PAA_API_TOKEN[/dim]"
            )
        else:
            console.print(
                f"[dim]api auth: all endpoints except /health require the bearer token at "
                f"{settings.home / 'api-token'} (mode 0600)[/dim]"
            )
        try:
            await server.serve()
        finally:
            await daemon.stop()
            await rt.close()

    try:
        _run(_do())
    except KeyboardInterrupt:
        console.print("\n[dim]shutting down[/dim]")


@app.command()
def mode(
    new_mode: str | None = typer.Argument(
        None, help="ask|auto|supervised|lockdown|safe|high_risk|read_only"
    ),
) -> None:
    """Show or set the permission mode (persisted via env/.env)."""
    if new_mode is None:
        from paa.config import get_settings

        current = get_settings().policy.mode
        console.print(
            f"Current permission mode: [bold]{current.value.lower()}[/bold] "
            f"(PAA_POLICY__MODE={current.value})"
        )
        console.print(
            "Valid values: ask|auto|supervised|lockdown|safe|high_risk|read_only. "
            "Set one with `paa mode <value>`, or put PAA_POLICY__MODE=<VALUE> in "
            "your environment or .env."
        )
        return
    try:
        resolved = PermissionMode(new_mode.upper())
    except ValueError:
        console.print(f"[red]unknown mode {new_mode!r}[/red]")
        raise typer.Exit(1) from None
    console.print(
        f"Set [bold]PAA_POLICY__MODE={resolved.value}[/bold] in your environment "
        f"or .env to run in {resolved.value} mode."
    )


def _run_dashboard(theme: str | None) -> None:
    """Resolve the palette and run the interactive terminal dashboard."""
    from paa.tui.runner import run_tui

    selected = resolve_theme_option(theme)
    asyncio.run(run_tui(theme=selected))


@app.command("dashboard")
def dashboard(
    theme: str | None = typer.Option(
        None,
        "--theme",
        help="Palette the dashboard renders through — a builtin (default, "
        "high-contrast, light, dracula, paper, solarized-dark) or a "
        "PAA_HOME/themes/<name>.toml override. A persisted "
        "PAA_CHAT__THEME (the shared --theme door's key) also applies.",
    ),
) -> None:
    """Run the interactive dashboard until you quit."""
    _run_dashboard(theme)


@app.command("tui", hidden=True)
def tui_compat(
    theme: str | None = typer.Option(
        None,
        "--theme",
        help="Palette the dashboard renders through — a builtin (default, "
        "high-contrast, light, dracula, paper, solarized-dark) or a "
        "PAA_HOME/themes/<name>.toml override. A persisted "
        "PAA_CHAT__THEME (the shared --theme door's key) also applies. "
        "Compatibility alias for `paa dashboard`.",
    ),
) -> None:
    """Compatibility alias for the renamed ``paa dashboard`` command."""
    _run_dashboard(theme)


def correlation_id_uuid(value: str) -> uuid.UUID:
    """The canonical UUID for a task id, or a clean refusal.

    A UUID has two spellings — the hyphenated one and the 32-character hex
    one — and the ledger stores the hyphenated form. Every command that
    takes a task id therefore coerces its argument *once*, here, and uses
    the resolved UUID for every lookup it makes afterwards. A command that
    handed the raw argument to one lookup and the canonical one to another
    answered the same id two different ways.
    """
    try:
        return uuid.UUID(value)
    except ValueError:
        console.print(f"[red]invalid correlation id: {value}[/red]")
        raise typer.Exit(1) from None


async def _resolve_task(rt: Runtime, correlation_id: str) -> uuid.UUID:
    """The canonical id of a task that exists.

    The one place a task id is turned into a lineage: the argument is
    coerced once, and a lineage that does not exist is reported as "no such
    task" rather than left to the replay.

    The replay's own refusal — "cannot replay an empty history without an
    initial projection" — is an *invariant*, not a message an operator can
    act on, and it is what a lineage-less id used to produce. The head
    projection is the cheap existence check: one primary-key lookup, and it
    is written in the same transaction as the events, so a lineage with
    events always has one.
    """
    resolved = correlation_id_uuid(correlation_id)
    if await rt.ledger.head(resolved) is None:
        console.print("[red]no such task[/red]")
        raise typer.Exit(1)
    return resolved


def _settings_or_refuse() -> Settings:
    """The process settings, or a clean refusal.

    ``Settings`` refuses a non-loopback ``api_host`` unless the escape hatch
    is set, and it does so by *raising*: a configuration error the operator
    caused is not a crash, and a traceback for "you set PAA_API_HOST to a
    public address" tells them less than the message the validator wrote.
    The validator's own wording is kept, because it names the field and the
    override.
    """
    from pydantic import ValidationError

    from paa.config import get_settings

    try:
        return get_settings()
    except ValidationError as exc:
        detail = "; ".join(str(err.get("msg", "")) for err in exc.errors())
        console.print(f"[red]invalid configuration:[/red] {detail}")
        raise typer.Exit(1) from exc


def _resolve_bind_host(host: str | None, settings: Settings) -> str:
    """The address the ingestion API will bind, refused unless it is loopback.

    ``--host`` and ``Settings.api_host`` are two spellings of one decision —
    the address this process listens on — and the RFC's "no public edge
    ingestion" rule is a property of the *bind*, not of the field the bind
    was spelled in. The settings model guards the field; the flag reached the
    same socket without ever passing that guard, which made the easier path
    to a public listener the unguarded one.

    So the flag goes through the same validator, and the same escape hatch
    (``PAA_ALLOW_NON_LOOPBACK=1``, read as ``Settings.allow_non_loopback``):
    a deliberate non-loopback bind is still possible, it just has to be
    deliberate through *both* doors.
    """
    from pydantic import ValidationError

    from paa.config import Settings

    resolved = host or settings.api_host
    if resolved == settings.api_host or settings.allow_non_loopback:
        # Either the very address the settings were built with — which the
        # validator has already vetted, since a non-loopback ``api_host``
        # cannot survive construction without the escape hatch — or the
        # escape hatch itself, which is the operator saying so on purpose.
        return resolved

    try:
        # The rule itself rather than a copy of it: building the settings
        # with the candidate address runs ``Settings._enforce_loopback``,
        # the only place that knows which addresses count as loopback. The
        # escape hatch is forced off because it was handled above.
        Settings(api_host=resolved, allow_non_loopback=False)
    except ValidationError:
        console.print(
            f"[red]refusing to bind {resolved!r}: the ingestion API is loopback-only.[/red] "
            "Set PAA_ALLOW_NON_LOOPBACK=1 to bind a non-loopback address deliberately."
        )
        raise typer.Exit(1) from None
    return resolved


#: ``paa agent`` lives in its own module because it is the one command that
#: assembles :mod:`paa.coder` into something runnable; registering it here keeps
#: the composition in ``coder/`` and the CLI surface here.
register_agent(app)


async def _run_with_runtime(
    fn: Callable[[Runtime], Awaitable[None]],
) -> None:
    """Build a runtime, hand it to ``fn``, and always close it.

    Every memory command repeated ``build runtime -> try/finally close``.
    That lifecycle is centralized here so a command's body expresses only its
    own business logic. The runtime is closed even if ``fn`` raises: a CLI
    command is a one-shot lineage and must release its DB handle whatever
    happens, matching the ledger-is-the-truth rule.
    """
    rt = await _build_runtime()
    try:
        await fn(rt)
    finally:
        await rt.close()


def _render_fact_table(rows: list[Fact], title: str) -> None:
    """Render the six-column fact table shared by ``memory facts`` and ``memory search``.

    Both commands print the same columns in the same order and format, so the
    rendering lives here once rather than being duplicated. Rows are
    :class:`paa.memory.facts.Fact` objects whose ``confidence`` and
    ``importance`` are already decayed.
    """
    table = Table(
        "entity",
        "predicate",
        "object",
        "confidence",
        "importance",
        "domain",
        title=title,
    )
    for f in rows:
        table.add_row(
            f.entity_name or f.entity_id,
            f.predicate,
            f.object_value,
            f"{f.confidence:.2f}",
            f"{f.importance:.2f}",
            f.domain,
        )
    console.print(table)


runs_app = typer.Typer(
    name="runs",
    help="Inspect queryable execution-run history and production telemetry.",
    no_args_is_help=True,
)


@runs_app.command("list")
def runs_list(
    limit: int = typer.Option(20, "--limit", help="Maximum rows to display (1-100)."),
    correlation_id: str | None = typer.Option(
        None, "--correlation-id", help="Filter to one task lineage."
    ),
    only_finished: bool = typer.Option(
        False, "--finished-only", help="Exclude runs that have not finished."
    ),
) -> None:
    """List recent execution runs and their telemetry summary."""
    if not 1 <= limit <= 100:
        console.print("[red]--limit must be between 1 and 100[/red]")
        raise typer.Exit(2)

    resolved_correlation: uuid.UUID | None = None
    if correlation_id is not None:
        try:
            resolved_correlation = uuid.UUID(correlation_id)
        except ValueError:
            console.print("[red]invalid correlation id[/red] — expected a UUID")
            raise typer.Exit(2) from None

    async def _do(rt: Runtime) -> None:
        if rt.runs is None:
            console.print("[red]run history is unavailable[/red]")
            raise typer.Exit(1)
        rows = await rt.runs.query_runs(
            correlation_id=resolved_correlation,
            only_finished=only_finished,
            limit=limit,
        )
        if not rows:
            console.print("[dim]no execution runs[/dim]")
            return

        table = Table(
            "trace",
            "correlation",
            "status",
            "started",
            "duration",
            "model",
            "tokens",
            "peak RSS",
            title="execution runs",
        )
        for row in rows:
            telemetry = row.telemetry or {}
            usage_state = telemetry.get("token_usage_status")
            tokens = (
                str(row.tokens_consumed) if usage_state == "complete" else "unknown"
            )
            table.add_row(
                row.trace_id[:12],
                str(row.correlation_id)[:12],
                row.status,
                row.started_at.isoformat(timespec="seconds"),
                f"{row.duration_ms} ms" if row.duration_ms is not None else "—",
                row.model_used or "—",
                tokens,
                f"{row.peak_rss_mb:.1f} MB" if row.peak_rss_mb is not None else "—",
            )
        console.print(table)

    _run(_run_with_runtime(_do))


@runs_app.command("show")
def runs_show(
    trace_id: str = typer.Argument(..., help="Trace UUID from paa runs list."),
) -> None:
    """Print the full run record, including its bounded telemetry snapshot."""
    try:
        resolved_trace_id = str(uuid.UUID(trace_id))
    except ValueError:
        console.print("[red]invalid trace id[/red] — expected a UUID")
        raise typer.Exit(2) from None

    async def _do(rt: Runtime) -> None:
        if rt.runs is None:
            console.print("[red]run history is unavailable[/red]")
            raise typer.Exit(1)
        row = await rt.runs.get_run(resolved_trace_id)
        if row is None:
            console.print("[red]no execution run found for that trace id[/red]")
            raise typer.Exit(1)
        console.print_json(json.dumps(row.to_trace_json(), default=str, sort_keys=True))

    _run(_run_with_runtime(_do))

memory_app = typer.Typer(
    name="memory",
    help="Read and query memory (facts, search, signals, drain, world-model, conflicts).",
)

from paa.cli.memory_conflicts import app as memory_conflicts_app  # noqa: E402

memory_app.add_typer(memory_conflicts_app, name="conflicts")


@memory_app.command("facts")
def facts(
    entity: list[str] = typer.Argument(
        ...,
        help=(
            "Entity name to list live facts for "
            "(multi-word names may be unquoted; use '--' before a leading '-')."
        ),
    ),
) -> None:
    """List live facts for an entity, resolved by name then queried by id."""
    entity_name = " ".join(" ".join(entity).split())
    if not entity_name:
        console.print("[dim]no facts[/dim]")
        return

    async def _do(rt: Runtime) -> None:
        from paa.memory.facts import FactRepository

        repo = FactRepository(rt.db)
        resolved = await repo.resolve_entity(entity_name)
        if resolved is None:
            console.print(f"unknown entity: {entity_name}", style="red", markup=False)
            raise typer.Exit(1)
        rows = await repo.query_facts(entity_id=resolved.id)
        if not rows:
            console.print("[dim]no facts[/dim]")
            return
        await touch_recalled(rt.db, [f.id for f in rows])
        _render_fact_table(rows, title=f"facts for {entity_name}")

    _run(_run_with_runtime(_do))


@memory_app.command("search")
def search(
    text: str = typer.Argument(
        ..., help="Text to match against fact predicates and object values."
    ),
) -> None:
    """Keyword search over fact predicates and object values."""

    async def _do(rt: Runtime) -> None:
        from paa.memory.facts import FactRepository

        repo = FactRepository(rt.db)
        try:
            rows = await repo.search_facts_by_text(text)
        except ValueError as exc:
            console.print(f"[red]invalid search text:[/red] {exc}")
            raise typer.Exit(1) from exc
        if not rows:
            console.print("[dim]no matches[/dim]")
            return
        await touch_recalled(rt.db, [f.id for f in rows])
        _render_fact_table(rows, title=f"search: {text}")

    _run(_run_with_runtime(_do))


#: Rendered-char ceilings for the default ``memory signals`` table. Six
#: columns of full ISO timestamps (32 chars each) plus an unbounded
#: external_id overflow an 80-column terminal, where rich crops every
#: cell to ``…`` and only the id column stays usable (issue #143). The
#: default view fits: 8 + 12 + 16 + 11 + 16 content chars plus the table's
#: box and padding stays at 79 of 80 columns. Status needs all 11 chars
#: (``unprocessed``/``quarantined`` are the schema CHECK's longest values,
#: so a legitimate status never truncates — the bound only stops a corrupt
#: row from blowing the layout). ``--wide`` and ``--json`` carry the
#: unbounded values.
_SIGNAL_ID_CHARS = 8
_SIGNAL_CHANNEL_CHARS = 12
_SIGNAL_EXTERNAL_ID_CHARS = 16
_SIGNAL_STATUS_CHARS = 11

#: The one-character cut marker for bounded cells, the house style's marker
#: (pipelines/journal.py previews, backup/verifier.py digest cuts). Bracket-
#: free by nature, so the console's markup parser cannot consume it.
_SIGNAL_CUT = "…"


def _bounded_cell(value: str, limit: int) -> str:
    """Cut ``value`` to ``limit`` rendered chars, marking the cut with ``…``.

    Head and tail survive — a tail is usually what identifies an external
    id (serial numbers live at the end), so a bounded value stays greppable
    — and the marker keeps the cut honest rather than silent. Deterministic:
    the same value and limit always render the same string.
    """
    if len(value) <= limit:
        return value
    keep = limit - len(_SIGNAL_CUT)
    head = keep - keep // 2
    tail = keep // 2
    return f"{value[:head]}{_SIGNAL_CUT}{value[len(value) - tail:]}"


def _compact_signal_time(value: Any) -> str:
    """Render a stored signal timestamp at minute precision, ``2026-12-21 13:04``.

    ``from_iso`` accepts both shapes the column has on the two substrates
    (the TEXT ISO string SQLite hands back and the ``datetime`` a Postgres
    ``TIMESTAMPTZ`` column does), so the default view renders the same on
    both. A value that does not parse is returned verbatim: a row whose
    timestamp cannot be parsed is exactly the row an operator needs to see
    uncut, not fabricated into something plausible.
    """
    # Imported here rather than at module top (the ``_do``-body lazy-import
    # style this file already uses for ``FactRepository`` and friends): one
    # top-level import line would shift every ``path:line`` citation into
    # this 2,300-line file by one, and the import cost is one sys.modules
    # hit per row after the first.
    from paa.storage.relational.database import from_iso

    try:
        moment = from_iso(value)
    except (TypeError, ValueError):
        return str(value)
    return moment.strftime("%Y-%m-%d %H:%M")


def _signal_json_time(value: Any) -> str | None:
    """A stored signal timestamp as the ISO string the ``--json`` door prints.

    SQLite stores the column as TEXT and hands the string back verbatim —
    "as stored" means pass-through. A Postgres ``TIMESTAMPTZ`` column hands
    back a ``datetime``, which ``json.dumps`` refuses outright, so it is
    normalised through ``to_iso`` (the substrate's own serialisation) and
    the record is the same shape on both substrates. ``None`` — the
    unprocessed row's ``processed_at`` — stays ``null`` in the output.
    """
    if value is None:
        return None
    # Same lazy-import reason as ``_compact_signal_time`` above.
    from paa.storage.relational.database import from_iso, to_iso

    if isinstance(value, str):
        return value
    return to_iso(from_iso(value))


@memory_app.command("signals")
def signals(
    status: list[str] = typer.Option(
        None, "--status", "-s", help="Filter by sync_status (repeatable)."
    ),
    wide: bool = typer.Option(
        False,
        "--wide",
        help=(
            "Full-detail table: the full id, ISO timestamps, uncut "
            "external_id, and the processed_at column. Needs a wide terminal."
        ),
    ),
    as_json: bool = typer.Option(
        False,
        "--json",
        help="Print the signals as JSON (takes precedence over --wide).",
    ),
) -> None:
    """List cold-lake signals and their processing status."""

    async def _do(rt: Runtime) -> None:
        clauses: list[str] = []
        params: list[str] = []
        if status:
            # Parameterized IN: every placeholder is bound to a value from
            # ``status`` (already validated as ``list[str]`` by typer), so no
            # user text reaches the SQL string itself. ``escape_like`` is not
            # needed here because nothing is interpolated into a LIKE pattern.
            clauses.append("sync_status IN (" + ", ".join("?" for _ in status) + ")")
            params.extend(status)
        # ``+`` binds tighter than the conditional, but parenthesize so the
        # intent is obvious to the next reader.
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        # ORDER BY received_at DESC, id DESC is a total order (id is unique),
        # so the LIMIT 50 cut is reproducible on both SQLite and PostgreSQL.
        rows = await rt.db.fetch_all(
            "SELECT id, channel, external_id, sync_status, received_at, processed_at "
            "FROM cold_lake_signals "
            + where
            + " ORDER BY received_at DESC, id DESC LIMIT 50",
            params,
        )
        if as_json:
            # Machine door (the same door ``record``/``thread``/``observe``
            # open): the six SQL columns the query selected, field order
            # fixed by the SELECT. The id is ``str()``-ed and the stamps go
            # through ``_signal_json_time`` because the server substrate
            # hands back a ``UUID`` and ``datetime`` objects, which
            # ``json.dumps`` refuses. Zero rows is an empty list, not
            # prose — a caller parsing this output must never have to
            # branch on wording.
            console.print_json(
                json.dumps(
                    [
                        {
                            "id": str(r["id"]),
                            "channel": r["channel"],
                            "external_id": r["external_id"],
                            "sync_status": r["sync_status"],
                            "received_at": _signal_json_time(r["received_at"]),
                            "processed_at": _signal_json_time(r["processed_at"]),
                        }
                        for r in rows
                    ]
                )
            )
            return
        if not rows:
            console.print("[dim]no signals[/dim]")
            return
        if wide:
            # --wide is the operator's explicit choice to spend width: the
            # full-detail table, id included and nothing cut, which is
            # exactly the table that overflows an 80-column terminal
            # (issue #143).
            table = Table(
                "id",
                "channel",
                "external_id",
                "status",
                "received_at",
                "processed_at",
                title="cold-lake signals",
            )
            for r in rows:
                table.add_row(
                    str(r["id"]),
                    str(r["channel"]),
                    str(r["external_id"] or "-"),
                    str(r["sync_status"]),
                    str(r["received_at"]),
                    str(r["processed_at"] or "-"),
                )
            console.print(table)
            return
        table = Table(
            "id",
            "channel",
            "external_id",
            "status",
            "received_at",
            title="cold-lake signals",
        )
        for r in rows:
            table.add_row(
                str(r["id"])[:_SIGNAL_ID_CHARS],
                _bounded_cell(str(r["channel"]), _SIGNAL_CHANNEL_CHARS),
                _bounded_cell(str(r["external_id"] or "-"), _SIGNAL_EXTERNAL_ID_CHARS),
                _bounded_cell(str(r["sync_status"]), _SIGNAL_STATUS_CHARS),
                _compact_signal_time(r["received_at"]),
            )
        console.print(table)
        # processed_at is deliberately not a default column (``status``
        # already answers "has it been processed?"), and bounded cells are
        # cuts — say where the full values live instead of letting the
        # omission read as "there is no more detail".
        console.print(
            "[dim]--wide shows processed_at and full values; "
            "--json is machine-readable[/dim]"
        )

    _run(_run_with_runtime(_do))


#: Max rendered chars for the drain error line (ADR-0036 §P01). The drain
#: except block prints exception text to the operator console; exception text
#: can carry secret-shaped values and is unbounded, so it is redacted via
#: :func:`paa.models.base.redact` and cut to this many rendered chars, marker
#: included. Truncation happens AFTER redaction: slicing first could split a
#: ``sk-`` token and leak the remainder. PLAN:integration-fix:P001
_MAX_DRAIN_ERROR_CHARS = 200

#: Appended when the redacted drain error exceeded ``_MAX_DRAIN_ERROR_CHARS``.
#: Carries the T01 "redaction best-effort" note (ADR-0036 §P01); bracket-free
#: so the console's markup parser cannot consume it.
_TRUNCATION_MARKER = "... [truncated; redaction best-effort]"


@memory_app.command("drain")
def drain(
    limit: int = typer.Option(
        25, "--limit", help="Max signals to claim in this batch."
    ),
) -> None:
    """Run one MemoryCreator batch over unprocessed cold-lake signals."""

    async def _do(rt: Runtime) -> None:
        # _build_memory_creator always returns a MemoryCreator, so
        # rt.memory_creator is never None from a normal build; the defensive
        # ``or MemoryCreator(rt.db)`` fallback was dead code.
        creator = rt.memory_creator
        report = await creator.run_batch(limit=limit)
        # C02: drain the pending-embedding backlog after the signal batch.
        # drain_pending_embeddings leaves facts pending (never terminal
        # ``failed``) on sink errors; isolate the call so the batch report
        # still prints.
        try:
            await creator.drain_pending_embeddings()
        except Exception as exc:
            # PLAN:integration-fix:P001
            safe = redact(str(exc))
            if len(safe) > _MAX_DRAIN_ERROR_CHARS:
                safe = safe[: _MAX_DRAIN_ERROR_CHARS - len(_TRUNCATION_MARKER)]
                safe = f"{safe}{_TRUNCATION_MARKER}"
            # markup=False: the exception text is data, never console markup;
            # a '[/red]' in it would otherwise crash the command (MarkupError).
            console.print(f"embedding drain failed: {safe}", style="red", markup=False)
        summary = report.summary()
        table = Table(
            "claimed",
            "processed",
            "ignored",
            "malformed",
            "quarantined",
            "errors",
            "facts_written",
            title="drain batch report",
        )
        table.add_row(
            str(summary["claimed"]),
            str(summary["processed"]),
            str(summary["ignored"]),
            str(summary["malformed"]),
            str(summary["quarantined"]),
            str(summary["errors"]),
            str(summary["facts_written"]),
        )
        console.print(table)

    _run(_run_with_runtime(_do))


@memory_app.command("world-model")
def world_model(
    doc: str = typer.Argument(..., help="Belief document filename (e.g. current_focus.md)."),
) -> None:
    """Print the managed section of a belief document."""

    async def _do(rt: Runtime) -> None:
        from paa.memory.world_model import BeliefDocument, WorldModel

        try:
            belief_doc = BeliefDocument(doc)
        except ValueError:
            console.print(f"[red]no such belief document: {doc}[/red]")
            raise typer.Exit(1) from None
        wm = WorldModel(rt.settings.storage.vault_path)
        text = wm.read_managed(belief_doc)
        console.print(text or "[dim]no managed section[/dim]")

    _run(_run_with_runtime(_do))


# ---------------------------------------------------------------------------
# The pipeline package install door (C8.6, SPEC 2 Wave 8; the hub half is
# W9 C9.1) — a self-contained additive block: everything the door needs is
# defined or imported here, so the block moves as one unit at merge time.
# The flow itself lives in ``paa.pipelines.packages``; this is only its
# terminal surface, shaped after ``paa skills install`` (the same unsigned
# opt-in, the same exit-code contract) with the three things a pipeline
# package adds: the pinned git ref, the hub a hub: source is read from, and
# the capability review a human answers at a prompt.
# ---------------------------------------------------------------------------


@pipeline_app.command("install")
def pipeline_install(
    source: str = typer.Argument(
        ...,
        help=(
            "A pipeline package source: a local directory, git+<scheme>://… "
            "at a pinned --ref (a commit SHA or a tag), a signed .paapkg, or "
            "hub:<name>[@<version>] read from the --hub directory or URL."
        ),
    ),
    ref: str | None = typer.Option(
        None,
        "--ref",
        help="The pinned git ref for a git source: a commit SHA or a tag. A "
        "moving branch is refused — the bytes would change under the gates "
        "that cleared them.",
    ),
    hub: str | None = typer.Option(
        None,
        "--hub",
        help="The hub a hub:<name> source is read from: a directory in the "
        "LocalDirectoryRegistry format (what `paa pipeline publish` writes) "
        "or an http(s):// URL. The hub is untrusted — what it serves rides "
        "the same gates as every other source, and its index entry's "
        "publisher signature is checked before them.",
    ),
    allow_unverified: bool = typer.Option(
        False, "--allow-unverified",
        help="Opt-in for unsigned local/git/hub sources; other gates still run.",
    ),
    allow_weak_isolation: bool = typer.Option(
        False, "--allow-weak-isolation",
        help="Opt-in to run the smoke gate on process-level isolation (< NAMESPACE).",
    ),
    # (keep line count stable for docs references)
) -> None:
    """Install a pipeline package: gates, conformance, review, then stage.

    The flow runs unmodified from the runtime: the five gates, the
    six-check conformance standard driven against the gated bytes, and
    the capability review — a prompt a human answers, refusal by
    default, never model-decided. A hub source (hub:<name>[@<version>]
    with --hub) is read through the registry client and trusted the
    same way: not at all, until every stage has passed.
    """
    from paa.core.errors import PaaError
    from paa.pipelines.packages import (
        install_pipeline_package,
        terminal_review_approver,
    )

    async def _do() -> None:
        from paa.validation.ast_scanner import AstSecurityScanner

        runtime = await _build_runtime()
        try:
            report = await install_pipeline_package(
                source,
                ref=ref,
                hub=hub,
                ledger=runtime.ledger,
                db=runtime.db,
                home=runtime.settings.home,
                sandbox=runtime.sandbox,
                scanner=AstSecurityScanner(),
                permission_mode=runtime.settings.policy.mode,
                allow_unverified=allow_unverified, allow_weak_isolation=allow_weak_isolation,
                approver=terminal_review_approver(who="cli"),
            )
        except PaaError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc
        finally:
            await runtime.close()

        if report.installed:
            gates = ", ".join(report.gates)
            origin = f"source: {report.source}"
            if report.source_ref:
                origin += f" @ {report.source_ref[:12]}"
            console.print(
                f"[green]installed[/green] {report.package_name} "
                f"v{report.version} ({origin}; gates: {gates})"
            )
            if report.staged is not None:
                console.print(
                    f"  staged at {report.staged} — `paa pipeline list` "
                    "reads the registry row the layout gives"
                )
            return
        console.print(
            f"[red]refused[/red] {report.package_name} at the "
            f"{report.stage or 'unknown'} stage: {report.reason}"
        )
        raise typer.Exit(1)

    _run(_do())


@pipeline_app.command("publish")
def pipeline_publish(
    source: str = typer.Argument(
        ...,
        help=(
            "The pipeline to publish: a directory carrying a pipeline.toml, "
            "or the name of an installed pipeline — its staged bytes are "
            "re-packaged, minus the local review artifact."
        ),
    ),
    version: str | None = typer.Option(
        None,
        "--version",
        help="Which staged version of an installed pipeline to publish; the "
        "newest when omitted. A directory's version is its pipeline.toml's "
        "own — this option refuses on a directory source.",
    ),
    hub: str | None = typer.Option(
        None,
        "--hub",
        help="The hub directory to publish into (the LocalDirectoryRegistry "
        "format an install reads back). Publishing to a remote URL is "
        "refused — an upload protocol is its own row.",
    ),
    key: str | None = typer.Option(
        None,
        "--key",
        help="The publisher key file (JSON with private_b64/public_b64). "
        "Default: PAA_HOME/keys/publisher.json, generated on first use — "
        "the private half never leaves PAA_HOME.",
    ),
    allow_unverified: bool = typer.Option(
        False,
        "--allow-unverified",
        help="Publish unsigned instead of refusing. The install side's "
        "escape hatch, mirrored: a hub entry without a publisher "
        "signature installs only under the same opt-in.",
    ),
) -> None:
    """Publish a pipeline package to a hub: build, sign, write the index.

    The package is a pipeline-kind .paapkg built from the source's own
    declaration (the same closed contract the install flow parses
    under), signed with the operator's publisher key; the declaration's
    compatibility range is checked against the running version before
    anything is written, and a refusal leaves the hub exactly as it
    was. Exit codes: 0 published; 1 refused with the reason named;
    2 usage.
    """
    from paa.core.errors import PaaError
    from paa.pipelines.publish import publish_pipeline_package

    if hub is None:
        # Usage, not refusal: the verb was invoked without its
        # destination, and a refusal reason is for bytes the flow judged.
        console.print(
            "[red]usage:[/red] a publish needs --hub <dir> — the "
            "LocalDirectoryRegistry format an install reads back"
        )
        raise typer.Exit(2)

    async def _do() -> None:
        try:
            report = await publish_pipeline_package(
                source,
                hub=hub,
                key=key,
                version=version,
                allow_unverified=allow_unverified,
            )
        except PaaError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1) from exc

        if report.published:
            signed = "signed" if report.signed else "unsigned (--allow-unverified)"
            console.print(
                f"[green]published[/green] {report.package_name} "
                f"v{report.version} to {report.hub} ({signed})"
            )
            if report.key_generated:
                console.print(
                    "  a new publisher identity was generated; the private "
                    "key stays under PAA_HOME and is never published"
                )
            console.print(
                f"  {report.package_path} — install it elsewhere with "
                f"`paa pipeline install hub:{report.package_name}"
                f"@{report.version} --hub {report.hub}`"
            )
            return
        which = f" v{report.version}" if report.version else ""
        console.print(
            f"[red]refused[/red] {report.package_name}{which}: {report.reason}"
        )
        raise typer.Exit(1)

    _run(_do())

# ---------------------------------------------------------------------------
# ``paa pipeline test`` — the conformance door (SPEC 2 pipeline platform
# P3.5): the six-check standard, driven against a named registered
# pipeline on a throwaway ledger, rendered with the standard's own
# renderer. The boundary is stated in the help: this door drives the
# IN-PROCESS runners; the sandboxed package runner and the RPC host are
# exercised by their own suites (tests/pipelines), not re-driven here.
# ---------------------------------------------------------------------------


@pipeline_app.command("test")
def pipeline_test(
    pipeline: str = typer.Argument(
        ...,
        help=(
            "A registered pipeline name (see `paa pipeline list`), or 'all' "
            "for every runnable in-process pipeline."
        ),
    ),
) -> None:
    """Run the six-check conformance standard for one pipeline.

    The checks run on a throwaway ledger — the operator's ledger is
    never written. A registered pipeline without a conformance runner
    reads RED, never missing. This door drives the in-process runners;
    the sandboxed and RPC transports are exercised by their own suites.
    """
    import tempfile
    from pathlib import Path

    async def _do() -> None:
        from paa.ledger.store import LedgerStore
        from paa.pipelines.conformance import (
            every_builtin_conformance,
            render_reports,
            run_named_conformance,
        )
        from paa.pipelines.registry import PipelineRegistry
        from paa.storage.relational.database import Database

        if pipeline == "all":
            with tempfile.TemporaryDirectory(prefix="paa-conformance-") as scratch:
                db = Database(Path(scratch) / "conformance.db")
                await db.connect()
                try:
                    reports = await every_builtin_conformance(
                        LedgerStore(db), Path(scratch)
                    )
                finally:
                    await db.close()
        else:
            registry = PipelineRegistry.default()
            if registry.get(pipeline) is None:
                known = ", ".join(
                    sorted(row.name for row in registry.list())
                ) or "(none)"
                console.print(
                    f"[red]no registered pipeline named {pipeline!r}; "
                    f"registered: {known}[/red]"
                )
                raise typer.Exit(1)
            with tempfile.TemporaryDirectory(prefix="paa-conformance-") as scratch:
                db = Database(Path(scratch) / "conformance.db")
                await db.connect()
                try:
                    report = await run_named_conformance(
                        pipeline, ledger=LedgerStore(db), scratch=Path(scratch)
                    )
                finally:
                    await db.close()
                reports = [report]

        console.print(render_reports(reports))
        if all(report.passed for report in reports):
            raise typer.Exit(0)
        raise typer.Exit(1)

    _run(_do())


app.add_typer(memory_app, name="memory")
app.add_typer(runs_app, name="runs")

app.add_typer(chat_app, name="chat")
app.add_typer(mcp_app, name="mcp")
app.add_typer(pipeline_app, name="pipeline")

# ``paa observe`` is a single command, not a group: the front door reads
# ``paa observe -- pytest -q``, so the command is registered directly
# rather than nested behind a one-command sub-app.
app.command(name="observe")(observe_command)

# ``paa improve`` likewise (C8.1): the guarded self-improvement loop's
# front door is a single command — the cycle has one verb, and its
# evidence surfaces are the artifacts it leaves (``paa improve --json``
# and the attested bundle ``paa verify`` checks). The registry's own
# door, ``paa pipeline run improve.reflection-loop``, drives the same
# shared driver.
app.command(name="improve")(improve_command)

# ``paa verify`` likewise: the spec's own front door (H3.1) is a verb a
# reviewer types on a clean machine, not a subcommand of the producer's
# ``attest`` group. ``paa attest build | pr`` is the producer side.
app.add_typer(attest_app, name="attest")
app.command(name="verify")(verify_command)

# ``paa record`` is a group because the flight recorder has three doors
# over one record format (C7.3): ``run`` wraps the harness, ``proxy`` is
# the MCP server its tool calls ride, and ``verify`` checks the chain.
app.add_typer(record_app, name="record")

# ``paa eval`` is a group because the eval harness has two doors over one
# task set (C7.4): ``tasks`` lists what can be scored, ``run`` scores it.
app.add_typer(eval_app, name="eval")

# ``paa thread`` is a group because the control plane has five verbs over
# one thread record (C7.5): new, run, swap, show, list.
app.add_typer(thread_app, name="thread")

# ``paa acp`` is a group because ACP v1 has two fronts over one wire
# vocabulary (C7.6): ``serve`` is PAA as the agent behind an editor, and
# ``client`` is the mediated spawn of an external agent.
app.add_typer(acp_app, name="acp")

# ``paa skills`` is a group because the chat extension surface (C8.4) has
# four verbs over one flow: ``install`` drives discover → five-gate
# install → activate, ``list`` reads the capability catalogue a chat turn
# sees, ``activate`` re-activates by name, and ``mcp`` exposes a
# self-hosted MCP server's tools as chat capabilities.
app.add_typer(skills_app, name="skills")

# ``paa profile`` is a group because P0.4 has three doors over one
# vocabulary (C7 convention): ``list`` shows the shipped set, ``show``
# resolves one profile (or the configured one) to its enforcement facts,
# and ``set`` prints the env line — the same print-don't-write contract
# ``paa mode`` uses, because persistence is the operator's .env, not a
# hidden state mutation by a read verb.
app.add_typer(profile_app, name="profile")

# ``paa ledger`` is a group (H2.2) whose hinge is ``_LedgerDoorGroup``:
# ``paa ledger <correlation-id>`` keeps resolving to the walk exactly as it
# always has (the group maps any non-subcommand first word to ``show``),
# and ``paa ledger export <out.jsonl>`` is the new machine door over the
# whole ledger. Defined beside the other commands, registered here with
# the rest of the groups.
app.add_typer(ledger_app, name="ledger")

# ``paa backup`` is a group because portability (spec §6.1) is three verbs
# over one directory format (``paa-backup/1``, INV-09): ``export`` writes
# the set (snapshot-cut tables + blobs + files, secrets excluded by path
# and by shape), ``import`` restores it into an empty install idempotently
# at every durable boundary (fault class 10), and ``verify`` checks a set
# against its own manifest offline. The ledger's own JSONL consumer-view
# door (``paa ledger export``) is deliberately separate: two doors, two
# contracts — the consumer view carries stored digests; the backup set
# carries the full rows a restore re-seals from.
app.add_typer(backup_app, name="backup")


# ---------------------------------------------------------------------------
# ``paa review`` — the P1.4 independent review stage's front door (T-010,
# wave 4). One verb over one attested bundle: read the bundle's signed diff
# section, run the deterministic analyzer over the diff text, print the
# findings as evidence. The door's exit contract is only about *its own
# execution* — 0 when a paa-review/1 artifact was produced (however damning
# its findings), 1 when the stage refused or its artifact failed its own
# contract, 2 for usage — and never a verdict on the reviewed change:
# findings are evidence, not authorization, and nothing the verify door
# consumes (``EXIT_BY_STATE``, ``VerificationResult``, any state) is
# reachable from here, so findings cannot become a pass. The command is
# defined here, above ``paa init``, with its module import lazy so no line
# above it moves (the documentation cites this file by line number, and the
# init block below stays pinned last). It prints through its own
# emoji-off, highlight-off console because a finding's excerpt is untrusted
# text — the same rule that makes ``paa verify``'s console ``emoji=False``
# (no :shortcode: substitution in hostile details).
# ---------------------------------------------------------------------------

review_console = Console(emoji=False, highlight=False)

_SEVERITY_STYLES = {
    "critical": "bold red",
    "warning": "yellow",
    "info": "dim",
}


@app.command()
def review(
    bundle: Path = typer.Argument(
        ..., help="The attested bundle directory (the one with manifest.json)."
    ),
    as_json: bool = typer.Option(
        False, "--json", help="Print the paa-review/1 artifact as JSON."
    ),
) -> None:
    """Inspect a bundle's exact final diff; report structured findings.

    Reads the bundle's signed diff section (the exact final diff, not a
    live recompute) and runs the deterministic analyzer over the diff
    text — a pure scan that names patterns (credential shapes, binary
    blobs, traversal-shaped paths, oversized hunks, mass deletions), never
    judges correctness, and never executes bundle content. Findings are
    evidence, not authorization to merge: the exit code is 0 whenever an
    artifact was produced, whatever the findings say, and 1 only when the
    stage itself refused (an unreadable manifest, a missing or unreadable
    diff section, a diff over the review budget) or its own artifact
    failed its contract. ``--json`` prints the validated ``paa-review/1``
    payload for CI and tooling.
    """
    from paa.review.model import (
        EVIDENCE_NOTE,
        ReviewRefused,
        from_attested_bundle,
        review_payload,
    )
    from paa.review.schema import validate_review

    try:
        result = from_attested_bundle(bundle)
    except ReviewRefused as exc:
        review_console.print(f"review refused: {exc}", markup=False, style="red")
        raise typer.Exit(1) from exc

    payload = review_payload(result)
    ok, problems = validate_review(payload)
    if not ok:
        # A producer that emits an artifact its own contract refuses is a
        # bug to fail loudly on — and still says nothing about the change.
        review_console.print(
            "review artifact failed its own contract: " + "; ".join(problems),
            markup=False,
            style="red",
        )
        raise typer.Exit(1)

    if as_json:
        review_console.print_json(json.dumps(payload))
        raise typer.Exit(0)

    target = result.target
    review_console.print(
        f"review of bundle {target.bundle_id[:12] or 'unknown'}… — "
        "findings are evidence, not authorization",
        markup=False,
        style="bold",
    )
    review_console.print(f"evidence note: {EVIDENCE_NOTE}", markup=False, style="dim")
    review_console.print(
        f"reviewed diff section {target.diff_section_sha256[:12]}… "
        f"(text sha256 {target.diff_sha256[:12]}…) · head "
        f"{target.head[:12] or 'unknown'} · "
        f"{result.diff_stats.get('added', 0)} added / "
        f"{result.diff_stats.get('deleted', 0)} deleted lines across "
        f"{result.diff_stats.get('files', 0)} files",
        markup=False,
        style="dim",
    )
    if result.findings:
        review_console.print(
            f"{len(result.findings)} finding(s)"
            + (" (truncated at the artifact budget)" if result.findings_truncated else "")
            + ":",
            markup=False,
        )
        for finding in result.findings:
            line = f"{finding.severity.upper():<8} {finding.id}: {finding.detail}"
            if finding.excerpt:
                line += f" · excerpt: {finding.excerpt}"
            review_console.print(
                line,
                markup=False,
                style=_SEVERITY_STYLES.get(finding.severity, "white"),
            )
    else:
        review_console.print(
            "no findings emitted (the analyzer matched no pattern in this "
            "diff — that is a fact about the patterns, not a verdict)",
            markup=False,
        )
    for note in result.not_applicable:
        review_console.print(f"not applicable: {note}", markup=False, style="yellow")
    review_console.print(
        f"review produced a paa-review/1 artifact in {result.review_time_ms:.1f} ms "
        "(exit 0 — the findings are evidence; `paa verify` owns the verdict)",
        markup=False,
        style="dim",
    )
    raise typer.Exit(0)


# ---------------------------------------------------------------------------
# ``paa init`` — the onboarding wizard (W9 C9.6, polish roadmap §1): a
# single command, defined here at the file's end and imported lazily so no
# line above it moves (the documentation cites this file by line number,
# and the conventions lock holds those citations). The substance lives in
# ``paa.cli.init_wizard``; the sandbox step reuses the doctor's own probe
# helpers, so the wizard and ``paa doctor`` cannot report different truths
# on the same host.
# ---------------------------------------------------------------------------


@app.command()
def init(
    interactive: bool = typer.Option(
        False,
        "--interactive",
        help="Prompt before writing anything (the default run writes only "
        "unset keys and never changes a set one).",
    ),
) -> None:
    """Configure a first run: the doctor's checklist, written to .env.

    Walks the doctor's own checklist in order — home directory, storage
    backend, sandbox backend probe (the degradation stated, never silent),
    model provider (the offline echo provider: a first loop that works
    with no key, and says so), permission mode — writing each unset key
    into the .env of the current directory with the why as a comment
    beside it. The sixth step, harness and repository, is a probe like the
    sandbox step: it reports the supported harnesses and the repository,
    and writes no key. A key that is already set is reported with its
    current value and left untouched: an operator's configured runtime is
    production, not a setup artifact. Ends at the scaffold door,
    `paa pipeline new` — printed, not run. Exit codes: 0 configured,
    1 a step refused (named), 2 usage.
    """
    from paa.cli.init_wizard import run_wizard

    async def _do() -> int:
        return await run_wizard(console, interactive=interactive)

    code = _run(_do())
    if code:
        raise typer.Exit(code)


if __name__ == "__main__":
    app()


# ---------------------------------------------------------------------------
# The rollback verb's plan half (P-105). Defined here, at the module's end,
# so the door's body stays where the docs cite it; the verb resolves these
# names at call time. The derivation reuses the landed registry readers and
# the landed walk's status words verbatim — it is the walk's decision table
# rendered in the future tense, not a second derivation of the effect set.
# ---------------------------------------------------------------------------

#: The plan's actionable status: an uncompensated, compensable effect the
#: operator can settle with ``--yes`` (or ``--coarse --yes``, for the drift
#: rows). The other statuses reuse the walk's own words
#: (``paa.effects.rollback``): ``already_compensated``, ``irreversible``,
#: ``unreversed``.
PLAN_WOULD_COMPENSATE = "would_compensate"


def _rollback_plan_outcomes(
    effects: list[Any], compensated: set[str], *, coarse: bool
) -> list[tuple[Any, str]]:
    """The dry-run's per-effect decisions, newest-first, as
    ``(EffectOutcome, action)`` pairs.

    The decision table is the landed walk's (:mod:`paa.effects.rollback`),
    verbatim — same order (the registry's replay order), same status words,
    same refusal-free treatment of what this run would not touch — renamed
    only for the future tense on the rows that would be executed. The
    ``action`` column is the rendering of what ``--yes`` would do to each
    effect.
    """
    from paa.effects.rollback import (
        STATUS_ALREADY,
        STATUS_IRREVERSIBLE,
        STATUS_UNREVERSED,
        EffectOutcome,
    )
    from paa.effects.spec import CompensationAction, EffectKind

    pairs: list[tuple[Any, str]] = []
    for item in effects:
        spec = item.spec
        owner = f"{spec.owner.lineage}/call:{spec.owner.seq}"
        if spec.effect_id in compensated:
            pairs.append(
                (
                    EffectOutcome(
                        effect_id=spec.effect_id,
                        kind=spec.kind.value,
                        status=STATUS_ALREADY,
                        owner_call=owner,
                        detail="compensation recorded in the ledger; skipped",
                    ),
                    "none",
                )
            )
            continue
        if spec.kind is EffectKind.IRREVERSIBLE or spec.compensation is None:
            pairs.append(
                (
                    EffectOutcome(
                        effect_id=spec.effect_id,
                        kind=spec.kind.value,
                        status=STATUS_IRREVERSIBLE,
                        owner_call=owner,
                        detail=(
                            "no compensation exists for this effect; reported, not fixed"
                        ),
                    ),
                    "none (irreversible)",
                )
            )
            continue
        comp = spec.compensation
        if comp.action is CompensationAction.RESTORE_SNAPSHOT:
            if coarse:
                pairs.append(
                    (
                        EffectOutcome(
                            effect_id=spec.effect_id,
                            kind=spec.kind.value,
                            status=PLAN_WOULD_COMPENSATE,
                            owner_call=owner,
                            detail=(
                                "would restore the pre-call snapshot of the whole "
                                "workspace (restore_snapshot)"
                            ),
                        ),
                        "restore_snapshot (whole tree)",
                    )
                )
            else:
                pairs.append(
                    (
                        EffectOutcome(
                            effect_id=spec.effect_id,
                            kind=spec.kind.value,
                            status=STATUS_UNREVERSED,
                            owner_call=owner,
                            detail=(
                                "workspace drift recorded; rerun with --coarse to "
                                "restore the pre-call snapshot"
                            ),
                        ),
                        "restore_snapshot (coarse, not authorized)",
                    )
                )
            continue
        pairs.append(
            (
                EffectOutcome(
                    effect_id=spec.effect_id,
                    kind=spec.kind.value,
                    status=PLAN_WOULD_COMPENSATE,
                    owner_call=owner,
                    detail=f"would {comp.action.value} {comp.path}",
                ),
                f"{comp.action.value} {comp.path}",
            )
        )
    return pairs


def _rollback_plan_counts(outcomes: list[Any]) -> dict[str, int]:
    """The plan's summary counts, keyed by the plan's status vocabulary."""
    from paa.effects.rollback import (
        STATUS_ALREADY,
        STATUS_IRREVERSIBLE,
        STATUS_UNREVERSED,
    )

    return {
        "effects": len(outcomes),
        "would_compensate": sum(
            1 for o in outcomes if o.status == PLAN_WOULD_COMPENSATE
        ),
        "already_compensated": sum(1 for o in outcomes if o.status == STATUS_ALREADY),
        "irreversible": sum(1 for o in outcomes if o.status == STATUS_IRREVERSIBLE),
        "unreversed": sum(1 for o in outcomes if o.status == STATUS_UNREVERSED),
    }


def _rollback_plan_json(scope: str, outcomes: list[Any]) -> dict[str, Any]:
    """The plan as JSON: ``mode: "plan"`` plus an explicit-null lineage —
    nothing was minted, and the report says so rather than omitting the
    key the executed report carries."""
    return {
        "mode": "plan",
        "scope": scope,
        "rollback_lineage": None,
        "summary": _rollback_plan_counts(outcomes),
        "entries": [o.to_json() for o in outcomes],
    }


@app.command()
def hierarchy(
    correlation_id: str = typer.Argument(..., help="Task or thread lineage UUID."),
    role: str | None = typer.Option(
        None,
        "--role",
        "-r",
        help="Filter/target nodes matching an agent role, manifest id, or harness kind.",
    ),
    as_json: bool = typer.Option(
        False,
        "--json",
        help="Emit the full task-hierarchy projection as JSON.",
    ),
) -> None:
    """Show the parent/child task hierarchy projected from delegation and thread events (#383)."""

    async def _do() -> None:
        from paa.ledger.hierarchy import project_task_hierarchy_from_ledger

        try:
            cid = uuid.UUID(correlation_id)
        except ValueError:
            console.print("[red]invalid correlation id[/red]")
            raise typer.Exit(1) from None

        rt = await _build_runtime()
        try:
            proj = await project_task_hierarchy_from_ledger(rt.ledger, cid)
            if proj is None:
                console.print("[red]no such task[/red]")
                raise typer.Exit(1)

            role_filter = role.strip() if role and role.strip() else None
            matched = proj.nodes_by_role(role_filter) if role_filter is not None else None

            if as_json:
                payload = proj.to_dict()
                if role_filter is not None and matched is not None:
                    payload["role_filter"] = role_filter
                    payload["matched_node_ids"] = [n.node_id for n in matched]
                typer.echo(json.dumps(payload, indent=2))
                return

            console.print(proj.format_tree(), markup=False)
            summary_parts = [
                f"children={proj.child_count}",
                f"segments={proj.segment_count}",
                f"active={len(proj.active_node_ids)}",
                f"blocked={len(proj.blocked_node_ids)}",
                f"handoffs={len(proj.handoffs)}",
            ]
            console.print(f"[dim]{' | '.join(summary_parts)}[/dim]")

            if role_filter is not None and matched is not None:
                if not matched:
                    console.print(f"[yellow]no nodes matched role={role_filter!r}[/yellow]")
                else:
                    matched_table = Table(title=f"Role filter: {role_filter}")
                    matched_table.add_column("node_id")
                    matched_table.add_column("parent_id")
                    matched_table.add_column("role")
                    matched_table.add_column("status")
                    for node in matched:
                        matched_table.add_row(
                            node.node_id,
                            node.parent_id or "-",
                            node.role,
                            node.status,
                        )
                    console.print(matched_table)

            if proj.handoffs:
                handoff_table = Table(title="Handoff history")
                handoff_table.add_column("seq")
                handoff_table.add_column("kind")
                handoff_table.add_column("from")
                handoff_table.add_column("to")
                handoff_table.add_column("target")
                handoff_table.add_column("detail")
                for h in proj.handoffs:
                    handoff_table.add_row(
                        str(h.sequence_id) if h.sequence_id is not None else "-",
                        h.kind,
                        h.from_role or "-",
                        h.to_role or "-",
                        h.target_id or "-",
                        h.detail or "-",
                    )
                console.print(handoff_table)
        finally:
            await rt.close()

    _run(_do())


@app.command()
def inbox(
    include_terminal: bool = typer.Option(
        False,
        "--all",
        help="Include completed/terminal tasks alongside active and blocked ones.",
    ),
    limit: int = typer.Option(50, "--limit", help="Maximum inbox items to return."),
    as_json: bool = typer.Option(False, "--json", help="Emit the task inbox as JSON."),
) -> None:
    """Show the centralized ledger-backed task inbox (status, owner, blockers) (#382)."""

    async def _do() -> None:
        from paa.ledger.inbox import list_inbox_items

        rt = await _build_runtime()
        try:
            items = await list_inbox_items(
                rt.ledger, include_terminal=include_terminal, limit=limit
            )
            if as_json:
                typer.echo(
                    json.dumps(
                        {"items": [it.to_dict() for it in items], "total": len(items)},
                        indent=2,
                    )
                )
                return
            if not items:
                console.print("[dim]inbox is empty[/dim]")
                return
            table = Table(title=f"Task inbox ({len(items)})")
            table.add_column("id")
            table.add_column("status")
            table.add_column("active_role")
            table.add_column("next_action")
            table.add_column("blockers")
            for it in items:
                table.add_row(
                    it.correlation_id[:8],
                    it.status,
                    it.active_role,
                    it.next_action,
                    "; ".join(it.blockers) if it.blockers else "-",
                )
            console.print(table)
        finally:
            await rt.close()

    _run(_do())


from paa.cli.exec_cmd import exec_app as _exec_app  # noqa: E402

app.add_typer(_exec_app, name="exec")
