"""``paa pipeline`` — the registry's window: list, inspect, run, trace.

The C6.5 / P4-lite surface over :mod:`paa.pipelines.registry`:

* ``list`` — every registered pipeline (builtin + local) with its trust
  level; off-contract local manifests are named, not hidden;
* ``inspect`` — one pipeline's manifest-shaped declaration: the
  capability ask, the limits, the typed params, the slots;
* ``run`` — drive one **runnable** (in-process) pipeline once. Local
  manifests are listed and inspected but not executed: running an
  out-of-process pipeline is P3's RPC transport, and the refusal says
  so rather than pretending. Selection is explicit and mandate-scoped
  (``--allow``), never scored;
* ``trace`` — one lineage's pipeline-shaped rows: ``PIPELINE_RUN_*``
  and ``PIPELINE_CALL_*`` for a pipeline run, ``CHAT_TURN_*`` for a
  chat session, with an honest fallback for task lineages (the
  builtin's runs are recorded in the task vocabulary — the
  pipeline-vocabulary integration is the RPC transport's work, and the
  trace says which vocabulary it is reading, not a generic "events").
* ``new`` — the authoring door (P7, W9-C9.5): scaffold the four files
  a new pipeline starts from — manifest, entrypoint, README, test
  skeleton — into ``PAA_HOME/pipelines/<name>/`` (or ``--path``),
  proven through the closed parser before success is reported
  (:mod:`paa.pipelines.scaffold`); refusals name their reason, and the
  install door (``cli/main.py``) is what makes the result runnable.
* ``fork`` — layer 5 of the customisation ladder (spec §4): derive a
  new manifest + entry from a registered pipeline's declaration, with
  the provenance note the closed contract can carry (header comment and
  description prefix). Same conventions, same parse-back lock, same
  exit contract as ``new``.
* ``diff`` — a readable, structural diff of two registered pipelines'
  declarations (id, name, trust, capabilities, entry, resources, and
  the rest of the manifest vocabulary). Exit codes carry the verdict:
  0 identical, 1 different, 2 refused — so a script can diff two forks
  without parsing rendered tables.
"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Any

import rich.markup
import typer
from rich.console import Console
from rich.table import Table

from paa.pipelines.base import rollup_label, rollup_suffix
from paa.pipelines.overlay import Overlay, OverlayError, load_overlay, tightened_limits
from paa.pipelines.registry import (
    PipelineRegistry,
    PipelineSelectionError,
    select,
)
from paa.pipelines.slots import PipelineDeclaration

app = typer.Typer(help="List, inspect, run and trace pipelines.")
console = Console()

_PIPELINE_EVENT_TYPES = {
    "PIPELINE_RUN_STARTED",
    "PIPELINE_RUN_COMPLETED",
    "PIPELINE_RUN_FAILED",
    "PIPELINE_RUN_DIVERGED",
    "PIPELINE_CALL_PROPOSED",
    "PIPELINE_CALL_COMPLETED",
    "PIPELINE_CALL_FAILED",
    "CHAT_TURN_PROPOSED",
    "CHAT_TURN_COMPLETED",
    "CHAT_TURN_FAILED",
    "CHAT_TURN_CANCELLED",
}


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# list / inspect
# ---------------------------------------------------------------------------


@app.command("list")
def list_pipelines() -> None:
    """Every registered pipeline, with its trust level."""
    registry = PipelineRegistry.default()
    table = Table("name", "version", "trust", "runnable", "description")
    for row in registry.list():
        table.add_row(
            row.name,
            row.version,
            row.trust,
            "yes" if row.runnable else "no (P3)",
            row.declaration.description,
        )
    console.print(table)
    for name, reason in registry.local_errors.items():
        console.print(f"[red]off-contract manifest:[/red] {name} — {reason}")


@app.command()
def inspect(
    name: str = typer.Argument(..., help="A registered pipeline's name."),
) -> None:
    """One pipeline's declaration: the ask, the limits, the params, the slots."""
    registry = PipelineRegistry.default()
    row = registry.get(name)
    if row is None:
        known = ", ".join(sorted(r.name for r in registry.list())) or "(none)"
        console.print(f"[red]no registered pipeline named {name!r}[/red] — {known}")
        raise typer.Exit(1)
    d: PipelineDeclaration = row.declaration
    console.print(f"[bold]{d.name}[/bold] {d.version}  trust={row.trust}  "
                  f"runtime {d.requires_runtime}  runnable={row.runnable}  "
                  f"resume={d.resume}  evidence={d.evidence_tier}")
    if d.description:
        console.print(f"[dim]{d.description}[/dim]")
    if d.goal_contract:
        # The goal's grammar is part of the ask: stated once on the
        # declaration, rendered here (shape and a concrete example) so an
        # operator can learn it before a refusal has to teach it (#139).
        # Escaped because the contract carries literal JSON brackets.
        console.print(f"goal: {rich.markup.escape(d.goal_contract)}")

    if d.capabilities:
        table = Table("capability", "ask")
        for key, value in d.capabilities.items():
            table.add_row(key, repr(value))
        console.print("capabilities:", table)
    if d.params:
        table = Table("param", "type", "default", "range", "description")
        for key, spec in d.params.items():
            lo = "" if spec.minimum is None else str(spec.minimum)
            hi = "" if spec.maximum is None else str(spec.maximum)
            rng = f"{lo}..{hi}" if (lo or hi) else "any"
            table.add_row(key, spec.type, repr(spec.default), rng, spec.description)
        console.print("params:", table)
    if d.slots:
        table = Table("slot", "interface", "default")
        for slot in d.slots.values():
            table.add_row(slot.name, slot.interface, slot.default)
        console.print("slots:", table)
    limits = d.limits
    console.print(
        "limits: "
        + ", ".join(
            f"{key}={getattr(limits, key)}"
            for key in ("max_tokens", "max_wall_s", "max_calls", "max_sub_runs")
        )
    )


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------


def _parse_sets(sets: list[str]) -> dict[str, str]:
    """Split ``key=value`` options; the declaration decides the coercion.

    Coercing here would guess a type the declaration may disagree with —
    a ``str`` param whose value happens to be ``"true"`` would silently
    become a bool. Splitting first and coercing in :func:`_validate_sets`
    against the declared type keeps ``--set`` on the same closed contract
    the overlay loader enforces.
    """
    out: dict[str, str] = {}
    for item in sets:
        if "=" not in item:
            console.print(f"[red]--set expects key=value, got {item!r}[/red]")
            raise typer.Exit(1)
        key, _, raw = item.partition("=")
        out[key] = raw
    return out


def _validate_sets(
    sets: dict[str, Any], declaration: PipelineDeclaration
) -> dict[str, Any]:
    """Coerce to the declared types under the same tighten-only rules.

    Returns the typed params rather than merely validating them: a value
    that survives this function is one the runner may actually use.
    """
    out: dict[str, Any] = {}
    for key, raw in sets.items():
        spec = declaration.params.get(key)
        if spec is None:
            console.print(
                f"[red]{declaration.name} declares no param {key!r}[/red]"
            )
            raise typer.Exit(1)
        if not isinstance(raw, str):
            console.print(f"[red]param {key!r} must be given as key=value[/red]")
            raise typer.Exit(1)
        if spec.type == "int":
            try:
                value: Any = int(raw)
            except ValueError:
                console.print(f"[red]param {key!r} must be an int[/red]")
                raise typer.Exit(1) from None
            if spec.minimum is not None and value < spec.minimum:
                console.print(
                    f"[red]param {key!r}={value} is below the declared "
                    f"minimum {spec.minimum}[/red]"
                )
                raise typer.Exit(1)
            if spec.maximum is not None and value > spec.maximum:
                console.print(
                    f"[red]param {key!r}={value} is above the declared "
                    f"maximum {spec.maximum}[/red]"
                )
                raise typer.Exit(1)
        elif spec.type == "bool":
            if raw.lower() not in ("true", "false"):
                console.print(f"[red]param {key!r} must be true or false[/red]")
                raise typer.Exit(1)
            value = raw.lower() == "true"
        elif spec.type == "str":
            value = raw
        else:  # declarations are built from the closed type set; kept honest
            console.print(f"[red]param {key!r} has an unknown type[/red]")
            raise typer.Exit(1)
        out[key] = value
    return out


def _refuse_unhonoured_overlay(
    overlay: Overlay | None,
    pipeline: str,
    *,
    params: frozenset[str] = frozenset(),
    slots: frozenset[str] = frozenset(),
    limits: frozenset[str] = frozenset(),
) -> None:
    """Refuse overlay sections this one-shot runner cannot actually apply.

    An overlay that is validated, announced as applied and then ignored
    is worse than no overlay: the operator believes a budget or a slot
    changed when it did not. The runner names exactly what it honours;
    anything else is a loud refusal before a runtime is built.
    """
    if overlay is None:
        return
    refused: list[str] = []
    for section, honoured in (
        ("params", params),
        ("slots", slots),
        ("limits", limits),
    ):
        extra = set(getattr(overlay, section)) - set(honoured)
        if extra:
            refused.append(f"{section}: {', '.join(sorted(extra))}")
    if overlay.capabilities:
        refused.append("capabilities: " + ", ".join(sorted(overlay.capabilities)))
    if refused:
        console.print(
            f"[red]{pipeline} cannot honour this overlay:[/red] " + "; ".join(refused)
        )
        raise typer.Exit(1)


@app.command()
def run(
    name: str = typer.Argument(..., help="The pipeline to run."),
    goal: str = typer.Option(..., "--goal", help="The goal or message to drive."),
    set_param: list[str] = typer.Option(
        None, "--set", help="A param override, key=value (tighten-only rules apply)."
    ),
    overlay_path: Path | None = typer.Option(
        None, "--overlay", help="A tighten-only overlay file to apply."
    ),
    allow: list[str] = typer.Option(
        None, "--allow", help="The mandate's pipeline scope (repeatable)."
    ),
    mode: str = typer.Option(
        "ask", "--mode", help="ask | plan | accept_edits | bypass (coder loop)."
    ),
    yes: bool = typer.Option(
        False, "--yes", help="Auto-approve permission prompts (the coder loop)."
    ),
    gate: list[str] = typer.Option(
        None,
        "--gate",
        help=(
            "A validation gate command, shell-split (repeatable) — the "
            "improve loop's deterministic validator."
        ),
    ),
) -> None:
    """Run one in-process pipeline once. Local manifests refuse (P3)."""

    registry = PipelineRegistry.default()
    try:
        row = select(name, registry=registry, allowed=allow or None)
    except PipelineSelectionError as exc:
        console.print(f"[red]{exc.message}[/red]")
        raise typer.Exit(1) from exc

    if not row.runnable:
        console.print(
            f"[red]{row.name} is a local manifest[/red] — listed and inspected, "
            "not executed: running an out-of-process pipeline is the RPC "
            "transport's work (P3)."
        )
        raise typer.Exit(1)

    # ``--gate`` is the improve loop's own option, the same way ``--mode``
    # and ``--yes`` are the coder loop's: named on the shared door, refused
    # for every pipeline whose validator it is not.
    if gate and row.name != "improve.reflection-loop":
        console.print(
            f"[red]--gate is the improve loop's validation gate list;[/red] "
            f"{row.name} has no deterministic validation gates"
        )
        raise typer.Exit(1)

    declaration = row.declaration
    overlay: Overlay | None = None
    if overlay_path is not None:
        try:
            overlay = load_overlay(overlay_path, declaration)
        except OverlayError as exc:
            console.print(f"[red]overlay refused at load:[/red] {exc.message}")
            raise typer.Exit(1) from exc
        # What each one-shot runner can actually honour, stated once.
        # Chat applies its params, its one slot and max_tokens; the coder
        # loop applies params; the task path honours no overlay at all.
        honoured: dict[
            str, tuple[frozenset[str], frozenset[str], frozenset[str]]
        ] = {
            "builtin.chat": (
                frozenset(declaration.params),
                frozenset({"context_provider"}),
                frozenset({"max_tokens"}),
            ),
            "coder.tool-loop": (
                frozenset(declaration.params),
                frozenset(),
                frozenset(),
            ),
            # The T1 adapter honours its three declared knobs and nothing
            # else. Its capability ask and slot set are both empty, so an
            # overlay that tries to open either is refused as a widening.
            "builtin.observe": (
                frozenset(declaration.params),
                frozenset(),
                frozenset(),
            ),
            # The guarded loop honours its two declared knobs (the
            # reflection window and the validation wall budget) and
            # nothing else — its capability ask is commit-only.
            "improve.reflection-loop": (
                frozenset(declaration.params),
                frozenset(),
                frozenset(),
            ),
            # The composition manager honours its four declared limits
            # (the delegation budget and count) and nothing else: no
            # params, no slots — the decomposition is the operator's
            # word, carried as JSON in the goal.
            "builtin.manager": (
                frozenset(),
                frozenset(),
                frozenset({"max_tokens", "max_wall_s", "max_calls", "max_sub_runs"}),
            ),
            # The externally-driven session honours nothing an overlay
            # could tighten: no params, no slots, and no limits the
            # facade can enforce — the session is externally paced, and
            # the disciplines that bind are the server's own per-call
            # policy gate and tool caps.
            "builtin.mcp-host": (
                frozenset(),
                frozenset(),
                frozenset(),
            ),
            # The ACP mediator honours its three declared knobs (the
            # agent command, the exchange's wall budget, the child's
            # memory ceiling) and nothing else — its capability ask is
            # empty, so an overlay that tries to open one is refused as
            # a widening.
            "builtin.acp-client": (
                frozenset(declaration.params),
                frozenset(),
                frozenset(),
            ),
        }
        h_params, h_slots, h_limits = honoured.get(
            row.name, (frozenset(), frozenset(), frozenset())
        )
        _refuse_unhonoured_overlay(
            overlay, row.name, params=h_params, slots=h_slots, limits=h_limits
        )
        if (
            row.name == "builtin.chat"
            and overlay.slots.get("context_provider") == "none"
        ):
            console.print(
                "[red]builtin.chat cannot run with context_provider='none'[/red]"
            )
            raise typer.Exit(1)

    params: dict[str, Any] = dict(
        _validate_sets(_parse_sets(set_param or []), declaration)
    )
    if overlay is not None:
        collisions = sorted(set(params) & set(overlay.params))
        if collisions:
            console.print(
                "[red]--set and overlay both set "
                + ", ".join(collisions)
                + " — the overlay cannot silently replace an explicit --set; "
                "drop one of the two values[/red]"
            )
            raise typer.Exit(1)
        params.update(overlay.params)
        # Announce only after every refusal — overlay sections and --set
        # ranges alike — has passed. An aborted run must not claim an
        # overlay was applied.
        console.print(f"[dim]overlay applied: {sorted(overlay.slots) or 'no slots'}, "
                      f"{sorted(overlay.limits) or 'no limits'} tightened[/dim]")

    _run(
        _dispatch_selected(
            row, goal, params=params, overlay=overlay, allow=allow, mode=mode,
            yes=yes, gates=gate,
        )
    )


async def _dispatch_selected(
    row: Any,
    goal: str,
    *,
    params: dict[str, Any] | None = None,
    overlay: Overlay | None = None,
    allow: list[str] | None = None,
    mode: str = "ask",
    yes: bool = False,
    gates: list[str] | None = None,
) -> None:
    """Drive the selected row on its own one-shot driver — the one table.

    Every door that routes a goal through a named pipeline (this verb's
    ``run``, and ``paa submit --pipeline`` via :func:`route_through_pipeline`)
    comes through here, so the two doors cannot drift apart on which
    pipeline runs on which driver. A row neither table knows lands in the
    named refusal: the builtins are not the only names these doors can be
    asked to run.
    """
    if params is None:
        params = {}
    if row.name == "builtin.plan-execute-critique":
        await _run_task_pipeline(row.name, goal, allow)
    elif row.name == "builtin.chat":
        await _run_chat_pipeline(goal, params, overlay, row.declaration)
    elif row.name == "coder.tool-loop":
        await _run_coder_pipeline(goal, params, mode, yes)
    elif row.name == "builtin.observe":
        await _run_observe_pipeline(goal, params)
    elif row.name == "builtin.manager":
        await _run_manager_pipeline(goal, params, row.declaration, overlay, allow)
    elif row.name == "improve.reflection-loop":
        await _run_improve_pipeline(goal, params, gates)
    elif row.name == "builtin.mcp-host":
        await _run_mcp_host_pipeline(goal)
    elif row.name == "builtin.acp-client":
        await _run_acp_client_pipeline(goal, params)
    else:
        console.print(
            f"[red]no run path for {row.name!r} — installed pipelines run "
            "through the sandboxed adapter / RPC transport, not this door (P3)[/red]"
        )
        raise typer.Exit(1)


async def route_through_pipeline(
    name: str, goal: str, *, allow: list[str] | None = None
) -> None:
    """Route one goal through a named pipeline — the submit door's path.

    ``paa submit --pipeline <name>`` lands here after its own flag checks:
    the same explicit, mandate-scoped selection ``paa pipeline run`` runs
    (the named pipeline *is* the mandate's scope — a run the operator did
    not name never happens from this door), the same runnable refusal for
    a local manifest, and the same driver table. Selection is never scored
    and the scope is never widened here.
    """
    registry = PipelineRegistry.default()
    try:
        row = select(name, registry=registry, allowed=allow)
    except PipelineSelectionError as exc:
        console.print(f"[red]pipeline refused:[/red] {exc.message}")
        raise typer.Exit(1) from exc
    if not row.runnable:
        console.print(
            f"[red]{row.name} is a local manifest[/red] — listed and inspected, "
            "not executed: running an out-of-process pipeline is the RPC "
            "transport's work (P3)."
        )
        raise typer.Exit(1)
    await _dispatch_selected(row, goal, allow=allow)


async def _run_task_pipeline(name: str, goal: str, allow: list[str] | None) -> None:
    """The builtin task pipeline: the runtime's own submit → run path."""
    from paa.cli.main import _build_runtime, _task_rollup_label
    from paa.core.errors import PaaError
    from paa.ledger.mandate import explicit_mandate

    rt = await _build_runtime()
    try:
        mandate = explicit_mandate(
            kind="cli",
            requester_id="operator",
            policy=rt.settings.policy,
            pipelines=list(allow) if allow else None,
        )
        try:
            cid = await rt.submit(goal, mandate=mandate)
        except PaaError as exc:
            console.print(f"[red]mandate refused:[/red] {exc.message}")
            raise typer.Exit(1) from exc
        console.print(f"[bold]correlation:[/bold] {cid}")
        outcome = await rt.run(cid)
        colour = "green" if outcome.ok else "yellow"
        # #87: the task door's rollup — same derivation and same suffix as
        # ``paa run``/``paa submit --run``, stated once per door so the two
        # doors that print the same phase word cannot drift on the caveat.
        label = await _task_rollup_label(rt, cid, outcome)
        console.print(
            f"[{colour}]phase: {outcome.phase.value}"
            f"{rollup_suffix(outcome.phase.value, label)}[/{colour}]"
        )
        if outcome.error:
            console.print(f"[red]error:[/red] {outcome.error}")
    finally:
        await rt.close()


async def _run_chat_pipeline(
    goal: str,
    params: dict[str, Any],
    overlay: Overlay | None,
    declaration: PipelineDeclaration,
) -> None:
    """One chat turn, offline-capable, journaled as a pipeline run.

    The one-shot driver writes the ``PIPELINE_RUN_*`` lifecycle rows on
    the fresh session's lineage — the host's job, not the service's: a
    multi-turn conversation is a session (its vocabulary is
    ``CHAT_TURN_*``), and only a pipeline-shaped invocation carries the
    pipeline-vocabulary wrapper. Two such runs are two lineages, each
    recoverable on its own.

    Validated params, tightened limits and the resolved slot are applied
    *here*, before the service is built — never inside the loader, and
    never announced without being honoured. A turn that fails writes
    ``PIPELINE_RUN_FAILED``, not a false ``COMPLETED``: the ledger must
    not claim a run succeeded when the model did not answer.
    """
    from paa.chat.loop import ChatLoop
    from paa.chat.service import ChatService
    from paa.cli.main import _build_runtime
    from paa.models.base import redact
    from paa.pipelines.base import PipelineStatus
    from paa.pipelines.journal import CallJournal
    from paa.pipelines.slots import resolve_context_provider

    def _declared_int(key: str) -> int | None:
        value = params.get(key)
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            console.print(f"[red]{key!r} must be an int[/red]")
            raise typer.Exit(1)
        return value

    rt = await _build_runtime()
    try:
        base = rt.settings.chat
        update: dict[str, Any] = {}
        recall_k = _declared_int("recall_k")
        if recall_k is not None:
            update["recall_k"] = min(base.recall_k, recall_k)
        last_k = _declared_int("last_k_turns")
        if last_k is not None:
            update["last_k_turns"] = min(base.last_k_turns, last_k)

        # A --set and an overlay may only tighten what the operator
        # configured: the min() is the arithmetic half of tighten-only.
        budgets = [
            budget
            for budget in (
                base.token_budget,
                _declared_int("tokens_budget"),
                tightened_limits(declaration.limits, overlay).max_tokens
                if overlay is not None
                else None,
            )
            if budget is not None and budget > 0
        ]
        if budgets:
            update["token_budget"] = min(budgets)

        provider = None
        if overlay is not None:
            ref = overlay.slots.get("context_provider")
            if ref is not None:
                try:
                    provider = resolve_context_provider(ref)
                except ValueError as exc:
                    console.print(f"[red]context slot refused:[/red] {exc}")
                    raise typer.Exit(1) from exc

        service = ChatService.from_runtime(
            rt, settings=base.model_copy(update=update), context_provider=provider
        )
        session_id = await service.create_session()
        # Printed before the turn: even a failed run needs its lineage id
        # so the operator can `paa pipeline trace` it.
        console.print(f"[dim]session: {session_id}[/dim]")
        journal = CallJournal(rt.ledger, session_id)
        await journal.run_started(ChatLoop.name, ChatLoop.version)
        try:
            result = await service.send(session_id, goal)
        except Exception as exc:
            reason = redact(f"{type(exc).__name__}: {exc}")
            await journal.run_failed(reason)
            console.print(f"[red]run failed:[/red] {reason}")
            raise typer.Exit(1) from exc
        if result.status != PipelineStatus.COMPLETED.value:
            reason = result.error or f"chat turn ended with status {result.status!r}"
            await journal.run_failed(reason)
            console.print(f"[red]turn failed:[/red] {reason}")
            raise typer.Exit(1)
        await journal.run_completed(
            "completed",
            metrics={"turn_id": result.turn_id, "tokens": result.tokens_consumed},
        )
        # The reply is untrusted model output, never console markup: printed
        # with markup disabled so a reply containing ``[/bold]`` renders
        # literally instead of crashing the CLI after the turn was already
        # journalled as completed.
        console.print(result.reply, markup=False)
    finally:
        await rt.close()


async def _run_coder_pipeline(
    goal: str, params: dict[str, Any], mode: str, yes: bool
) -> None:
    """One coder tool-loop run on the coder CLI's own wiring.

    ``CoderAgent.build`` builds the model, the tools and the session
    exactly as ``paa agent`` does; the difference is the driver —
    :class:`~paa.coder.pipeline.CoderToolLoopPipeline` on a
    host-minted facade, with a :class:`CallJournal` making the run a
    pipeline-shaped, traceable lineage.
    """
    from paa.cli.coder import always_yes, prompt_yes
    from paa.coder.agent import MUTATING_RUNTIME_TOOLS, CoderAgent
    from paa.coder.journal import LedgerToolJournal
    from paa.coder.permissions import (
        DEFAULT_MUTATING_TOOLS,
        PermissionMode,
        ToolPermissionPolicy,
    )
    from paa.coder.pipeline import CoderLoopFacade, CoderToolLoopPipeline
    from paa.coder.runtime_tools import READ_ONLY_TOOLS
    from paa.coder.session import Session
    from paa.config import get_settings
    from paa.core.types import new_correlation_id
    from paa.models.base import redact
    from paa.pipelines.base import PipelineTask
    from paa.pipelines.journal import CallJournal
    from paa.storage.coldlake import get_blob_store

    try:
        resolved_mode = PermissionMode(mode.lower())
    except ValueError:
        console.print(f"[red]unknown mode {mode!r}[/red]")
        raise typer.Exit(1) from None

    settings = get_settings()
    session = Session(session_id=str(uuid.uuid4()), transcript_dir=settings.home / "sessions")
    built = await CoderAgent.build(
        settings, session=session, mode=resolved_mode,
        confirm=always_yes if yes else prompt_yes,
    )
    try:
        run_id = new_correlation_id()
        journal = CallJournal(built.runtime.ledger, run_id)
        await journal.run_started(
            CoderToolLoopPipeline.name, CoderToolLoopPipeline.version
        )
        facade = CoderLoopFacade(
            model=built.model,
            tools=built.tools,
            session=built.session,
            run_id=run_id,
            call_journal=journal,
            # The journal the classic loop runs with (``CoderAgent.build``
            # mints the same one over the runtime's ledger): without it, every
            # ``use_skill`` effect here is skipped by the ``tool_journal is
            # None`` gates — mutating runtime tools execute with no
            # TOOL_CALL_* row and stay invisible to crash recovery.
            tool_journal=LedgerToolJournal(
                built.runtime.ledger,
                run_id,
                blob_store=get_blob_store(settings.storage),
            ),
            confirm=always_yes if yes else prompt_yes,
            # The same policy composition ``CoderAgent.build`` mints for the
            # classic loop: the standing read-only allow and the runtime
            # tools the filesystem/shell globs miss — without the latter,
            # plan mode would let submit_task/run_task/remember_fact through.
            permissions=ToolPermissionPolicy(
                mode=resolved_mode,
                allow=[*READ_ONLY_TOOLS],
                mutating_tools=(*DEFAULT_MUTATING_TOOLS, *MUTATING_RUNTIME_TOOLS),
            ),
        )
        task = PipelineTask(
            correlation_id=run_id, session_id=None, goal=goal, params=params
        )
        try:
            result = await CoderToolLoopPipeline().run(task, facade)
        except Exception as exc:
            # The chat door's pattern: a model/provider failure (or a replay
            # divergence) must close the run row it opened — a lineage stuck
            # at PIPELINE_RUN_STARTED with no terminal row is the dangling
            # state this door exists to avoid — and reach the operator as a
            # named refusal, not a traceback. The reason is redacted
            # (exception text can carry secret-shaped values) and escaped
            # (it is data, never console markup).
            reason = redact(f"{type(exc).__name__}: {exc}")
            await journal.run_failed(reason)
            console.print(f"[red]run failed:[/red] {rich.markup.escape(reason)}")
            raise typer.Exit(1) from exc
        await journal.run_completed(
            result.status.value, metrics=dict(result.metrics)
        )
        colour = "green" if result.status.value == "completed" else "yellow"
        # The summary IS the model's final text for the tool loop: escaped,
        # because a reply carrying a bracket token must never be read as
        # Rich markup (the run is already journalled when this prints). The
        # #87 rollup rides the status word: the coder loop owns no sandbox
        # facts, so the label restates the word and the suffix stays empty.
        suffix = rollup_suffix(
            result.status.value, rollup_label(result.status, result.metrics)
        )
        console.print(
            f"[{colour}]{result.status.value}{suffix}[/{colour}] "
            f"{rich.markup.escape(result.summary)}"
        )
        console.print(f"[dim]correlation: {run_id}[/dim]")
        console.print(f"[dim]session: {built.session.session_id}[/dim]")
    finally:
        await built.runtime.close()


async def _run_manager_pipeline(
    goal: str,
    params: dict[str, Any],
    declaration: PipelineDeclaration,
    overlay: Overlay | None,
    allow: list[str] | None,
) -> None:
    """One ``builtin.manager`` composition run, host-minted end to end.

    The goal carries the operator's decomposition as JSON, in the
    shape the declaration's ``goal_contract`` field states once (with
    a concrete example) and both refusals below embed — the
    decomposition is the operator's word, never a model's guess, so
    the front door is a string the operator can write, save and
    replay. The workers are the registered builtins' own one-shot
    drivers, minted as in-process runners (the C8.2 rule: composition
    runs host code; a local manifest's command is never executed),
    the limits come from the declaration tightened by any overlay, and
    the run journals on its own lineage as a pipeline-shaped
    composition — traceable with ``paa pipeline trace``.
    """
    import json

    from paa.cli.main import _build_runtime
    from paa.core.types import new_correlation_id
    from paa.pipelines.base import PipelineStatus, PipelineTask
    from paa.pipelines.compose import default_host_runners, run_composition
    from paa.pipelines.overlay import tightened_limits
    from paa.pipelines.registry import PipelineRegistry

    # The declared goal contract, rendered into both refusals below so
    # the parse error names the shape it wanted instead of the bare
    # parser position (#139). A declaration without one (every
    # free-text pipeline — unreachable on this manager-only door)
    # degrades to the same refusal wording as before the field existed.
    contract = declaration.goal_contract
    goal_shape = f" {rich.markup.escape(contract)}" if contract else ""

    try:
        request = json.loads(goal) if goal.strip() else None
    except json.JSONDecodeError as exc:
        console.print(
            f"[red]the goal must be the JSON decomposition:{goal_shape}[/red]"
        )
        # The parser's own detail, kept — a real syntax error deep inside
        # a long goal still points at the offending position.
        console.print(f"[dim]parse failed: {exc}[/dim]")
        raise typer.Exit(1) from exc
    if not isinstance(request, dict):
        console.print(
            f"[red]the goal must be a JSON object:{goal_shape}[/red]"
        )
        raise typer.Exit(1)

    limits = (
        tightened_limits(declaration.limits, overlay) if overlay is not None
        else declaration.limits
    )
    run_id = new_correlation_id()
    rt = await _build_runtime()
    try:
        ledger = rt.ledger

        # The host-minted runners: the one table every composition door
        # shares (this door and Runtime.run's), stated once in compose so
        # the two cannot drift apart.
        registry = PipelineRegistry(local_dir=None)
        runners = default_host_runners(registry)
        task = PipelineTask(
            correlation_id=run_id,
            session_id=None,
            goal="compose",
            request={**request, **params},
        )
        try:
            _, result = await run_composition(
                ledger,
                task,
                runners=runners,
                registry=registry,
                limits=limits,
                allowed=tuple(allow) if allow else None,
            )
        except Exception as exc:  # the composition's own control errors
            console.print(f"[red]composition refused:[/red] {exc}")
            raise typer.Exit(1) from exc
        colour = "green" if result.status is PipelineStatus.COMPLETED else "yellow"
        # The aggregate summary and each child's summary carry worker output
        # (for a coder child, the model's final text): escaped, so hostile
        # or merely bracket-bearing text is never read as console markup.
        # The #87 rollup rides the aggregate word — for a stub composition
        # the word is already ``not_implemented`` (#106) and the suffix
        # stays empty; a completed aggregate with skip-marked members gets
        # the caveat beside the word.
        suffix = rollup_suffix(
            result.status.value, rollup_label(result.status, result.metrics)
        )
        console.print(
            f"[{colour}]{result.status.value}{suffix}[/{colour}] "
            f"{rich.markup.escape(result.summary)}"
        )
        for child in result.metrics.get("children", []):
            console.print(
                f"  [dim]- {child['pipeline']}: {child['status']} — "
                f"{rich.markup.escape(str(child['summary']))}[/dim]"
            )
        console.print(f"[dim]correlation: {run_id}[/dim]")
        if result.status is not PipelineStatus.COMPLETED:
            raise typer.Exit(1)
    finally:
        await rt.close()


async def _run_observe_pipeline(goal: str, params: dict[str, Any]) -> None:
    """One ``builtin.observe`` run through the registry's own door.

    The goal is the observed command line (the pipeline splits it); the
    knobs come from the declaration's params. This is the same driver
    ``paa observe`` uses, so both doors journal identically and leave
    the same T1 bundle — first-class in the registry is a fact, not a
    promise (spec §6).
    """
    import shlex

    from paa.cli.observe import run_observe_pipeline
    from paa.core.errors import PaaError

    try:
        argv = shlex.split(goal)
        run_id, result = await run_observe_pipeline(
            argv,
            workspace=Path("."),
            timeout_s=int(params.get("timeout_s", 600)),
            memory_mb=int(params.get("memory_mb", 512)),
            transcript_cap_kb=int(params.get("transcript_cap_kb", 2048)),
        )
    except (PaaError, ValueError) as exc:
        # The shared driver's documented refusals — an unparseable goal
        # (including a shell line shlex cannot split), a sandbox that cannot
        # spawn — must print the `paa observe` door's own refusal and exit
        # code, not a traceback: the docstrings promise both doors behave
        # identically for the same bytes.
        message = getattr(exc, "message", "") or str(exc)
        console.print(f"[red]observe refused:[/red] {rich.markup.escape(message)}")
        raise typer.Exit(2) from exc
    # #87: the observe rollup says when the observed child ran on the
    # dry-run backend — the same derivation the `paa observe` door prints,
    # from the run's own bundle (the child facts the run just wrote).
    from paa.cli.observe import observe_rollup_label

    label = observe_rollup_label(result)
    colour = "green" if result.status.value == "completed" else "yellow"
    console.print(
        f"[{colour}]{result.metrics['state']}[/{colour}] {result.summary}"
        f" · {label}"
    )
    console.print(f"[dim]bundle: {result.metrics['bundle_path']}[/dim]")
    console.print(f"[dim]correlation: {run_id}[/dim]")
    if result.status.value != "completed":
        raise typer.Exit(1)


async def _run_acp_client_pipeline(goal: str, params: dict[str, Any]) -> None:
    """One ``builtin.acp-client`` exchange through the registry's own door.

    The goal is the prompt the configured agent is driven with; the knobs
    come from the declaration's params (``agent_command`` is required — a
    run without one refuses by name, it does not guess an agent). The
    sandbox is the configured backend's, the workspace is the process's
    own directory, and the run journals on its own lineage exactly as
    ``builtin.observe``'s door does — the transcript is attested by hash,
    never carried as text.
    """
    from paa.cli.main import _build_runtime
    from paa.config import get_settings
    from paa.core.types import new_correlation_id
    from paa.models.base import redact
    from paa.pipelines.acp_client import AcpClientPipeline, AcpExchangeFacade
    from paa.pipelines.base import PipelineTask
    from paa.pipelines.journal import CallJournal
    from paa.sandbox import get_sandbox

    settings = get_settings()
    sandbox = await get_sandbox(settings.sandbox)
    rt = await _build_runtime()
    try:
        run_id = new_correlation_id()
        journal = CallJournal(rt.ledger, run_id)
        await journal.run_started(
            AcpClientPipeline.name,
            AcpClientPipeline.version,
            run_kind="acp-exchange",
            resume="none",
            evidence_tier="T2",
        )
        try:
            facade = AcpExchangeFacade(
                sandbox=sandbox,
                journal=journal,
                workspace=Path(".").resolve(),
                ledger=rt.ledger,
            )
            task = PipelineTask(
                correlation_id=run_id, session_id=None, goal=goal, params=params
            )
            result = await AcpClientPipeline().run(task, facade)
        except Exception as exc:
            # The chat door's pattern: a refusal or a failed exchange must
            # close the run row it opened and reach the operator as a
            # named message, not a traceback. The reason is redacted
            # (exception text can carry secret-shaped values) and escaped
            # (it is data, never console markup).
            reason = redact(f"{type(exc).__name__}: {exc}")
            await journal.run_failed(reason)
            console.print(f"[red]run failed:[/red] {rich.markup.escape(reason)}")
            raise typer.Exit(1) from exc
        await journal.run_completed(result.status.value, metrics=dict(result.metrics))
        colour = "green" if result.status.value == "completed" else "yellow"
        # #87: the rollup rides the status word (empty suffix when the label
        # restates it — the acp exchange owns no dry-run facts beyond the
        # sandbox the run already journalled).
        suffix = rollup_suffix(
            result.status.value, rollup_label(result.status, result.metrics)
        )
        console.print(
            f"[{colour}]{result.status.value}{suffix}[/{colour}] "
            f"{rich.markup.escape(result.summary)}"
        )
        transcript = next(
            (a.sha256 for a in result.artifacts if a.kind == "acp_transcript"), None
        )
        if transcript:
            console.print(f"[dim]transcript: {transcript}[/dim]")
        console.print(f"[dim]correlation: {run_id}[/dim]")
        if result.status.value != "completed":
            raise typer.Exit(1)
    finally:
        await rt.close()


async def _run_improve_pipeline(
    goal: str, params: dict[str, Any], gates: list[str] | None
) -> None:
    """One ``improve.reflection-loop`` run through the registry's door.

    The goal is the repository to improve; the knobs come from the
    declaration's params; the gates come from ``--gate``. This is the
    same driver ``paa improve`` uses, so both doors journal identically
    and leave the same artifacts (the observe pattern, restated for the
    loop whose operator inputs — gate commands, a human approver — do
    not fit a typed-param runner on their own).
    """
    from paa.cli.improve import _split_gates, run_improve_pipeline
    from paa.core.errors import PaaError

    validators = _split_gates(gates or [])
    try:
        run_id, result = await run_improve_pipeline(
            Path(goal),
            validators=validators,
            params=params,
        )
    except PaaError as exc:
        console.print(f"[red]improve refused:[/red] {exc.message}")
        raise typer.Exit(2) from exc

    colour = "green" if result.status.value == "completed" else "yellow"
    # #87: the rollup rides the status word; the improve loop's metrics name
    # their own stopped-reason on the line below, so the suffix only fires
    # when a skip/dry-run fact actually exists.
    suffix = rollup_suffix(
        result.status.value, rollup_label(result.status, result.metrics)
    )
    console.print(
        f"[{colour}]{result.status.value}{suffix}[/{colour}] {result.summary}"
    )
    console.print(f"[dim]stopped: {result.metrics.get('stopped_reason')}[/dim]")
    if result.metrics.get("bundle_dir"):
        console.print(f"[dim]bundle: {result.metrics['bundle_dir']}[/dim]")
    console.print(f"[dim]correlation: {run_id}[/dim]")
    if result.status.value != "completed":
        raise typer.Exit(1)


async def _run_mcp_host_pipeline(goal: str) -> None:
    """One ``builtin.mcp-host`` session through the registry's own door.

    The goal is the operator's label for the harness they are about to
    attach (it rides the session row's params, fingerprint-attested and
    shape-previewed, and nothing else); the session itself serves on
    this process's stdin/stdout — the same pipes ``paa mcp serve``
    serves, driven through the same shared driver, so both doors
    journal identically. The token resolves exactly as ``paa mcp
    serve`` resolves it (``--token-env``'s env-then-dotenv rule; the
    name is configured, never the value). Summary lines print only
    after EOF — while the session lives, stdout is the wire.
    """
    from paa.cli.main import _build_runtime
    from paa.cli.mcp import _resolve_token, _stdin_reader, _StdoutSink
    from paa.mcp.host import run_mcp_host_session
    from paa.mcp.server import MCPServer

    rt = await _build_runtime()
    try:
        server = await MCPServer.from_runtime(
            rt, expected_token=await _resolve_token(None)
        )
        reader, stdin_transport = await _stdin_reader()
        try:
            run_id, result = await run_mcp_host_session(
                server,
                rt.ledger,
                reader=reader,
                sink=_StdoutSink(),
                harness=goal,
            )
        finally:
            stdin_transport.close()
        colour = "green" if result.status.value == "completed" else "yellow"
        # #87: the rollup rides the status word; the session's own summary
        # follows, escaped below it as on every door above.
        suffix = rollup_suffix(
            result.status.value, rollup_label(result.status, result.metrics)
        )
        console.print(
            f"[{colour}]{result.status.value}{suffix}[/{colour}] {result.summary}"
        )
        console.print(f"[dim]correlation: {run_id}[/dim]")
    finally:
        await rt.close()


# ---------------------------------------------------------------------------
# trace
# ---------------------------------------------------------------------------


@app.command()
def trace(
    correlation_id: str = typer.Argument(
        ..., help="A pipeline run's lineage id (or a chat session id)."
    ),
) -> None:
    """One lineage's pipeline-shaped rows, with their outcomes."""

    async def _do() -> None:
        from paa.cli.main import _build_runtime

        try:
            resolved = uuid.UUID(correlation_id)
        except ValueError as exc:
            console.print(f"[red]not a UUID: {correlation_id!r}[/red]")
            raise typer.Exit(1) from exc
        rt = await _build_runtime()
        try:
            events = await rt.ledger.read_correlation(resolved)
            if not events:
                console.print(f"[red]no lineage recorded for {correlation_id}[/red]")
                raise typer.Exit(1)

            rows = [
                e for e in events if e.event_type.value in _PIPELINE_EVENT_TYPES
            ]
            table = Table("v", "event", "detail")
            for e in rows:
                p = e.payload
                if e.event_type.value.startswith("PIPELINE_CALL"):
                    detail = (
                        f"seq {p.get('seq')} {p.get('method')} "
                        f"{(p.get('fingerprint') or '')[:12]}"
                    )
                elif e.event_type.value.startswith("PIPELINE_RUN"):
                    detail = str(p.get("pipeline") or p.get("status") or "")
                else:
                    detail = str(p.get("turn_id") or "")
                table.add_row(str(e.state_version), e.event_type.value, detail)
            if rows:
                console.print(table)
            else:
                # The honest fallback: the builtin's task lineages record
                # their runs in the task vocabulary, not the pipeline one.
                console.print(
                    "[dim]no PIPELINE_* or CHAT_TURN_* rows on this lineage; "
                    "the builtin task pipeline records its runs as task events "
                    "(CONTEXT_HYDRATED, PLAN_COMPILED, ... MUTATION_COMMITTED) — "
                    "see `paa ledger` for the full chain[/dim]"
                )
        finally:
            await rt.close()

    _run(_do())


# ---------------------------------------------------------------------------
# new — the authoring door (P7, W9-C9.5)
# ---------------------------------------------------------------------------


@app.command()
def new(
    name: str = typer.Argument(
        ..., help="The pipeline's name; it becomes the directory's name."
    ),
    path: Path | None = typer.Option(
        None,
        "--path",
        help="The parent directory to scaffold under (default: "
        "PAA_HOME/pipelines, the registry's local dir — `paa pipeline "
        "list` sees the row the moment it lands).",
    ),
    force: bool = typer.Option(
        False,
        "--force",
        help="Overwrite the scaffold's own four files when the target "
        "exists — never anything else, and never another pipeline's "
        "manifest.",
    ),
) -> None:
    """Scaffold a new pipeline: manifest, entrypoint, README, test skeleton.

    The zero-infrastructure start: the four files land under
    ``PAA_HOME/pipelines/<name>/`` where the registry reads them, so the
    next command can be ``paa pipeline list``. Running what you wrote is
    the install door's — ``paa pipeline install <dir>
    --allow-unverified`` drives the gates, the six-check conformance
    standard and the capability review, and stages the bytes runnable.
    Exit codes: 0 created, 1 refused (the reason is named), 2 usage.
    """
    from paa.config import get_settings
    from paa.pipelines.scaffold import ScaffoldError, scaffold_pipeline

    parent = path if path is not None else get_settings().home / "pipelines"
    try:
        report = scaffold_pipeline(name, parent, force=force)
    except ScaffoldError as exc:
        console.print(f"[red]scaffold refused:[/red] {exc.message}")
        raise typer.Exit(1) from exc

    console.print(f"[green]scaffolded[/green] {report.name} -> {report.directory}")
    for filename in report.files:
        console.print(f"  {filename}")
    console.print("next steps:")
    console.print(
        f"  1. edit {report.directory / 'pipeline.py'} — fill in the marked sections"
    )
    console.print(
        f"  2. run {report.directory / 'test_pipeline.py'} with pytest — keep it green"
    )
    console.print(
        f"  3. `paa pipeline list` — the registry reads {report.name} (trust: local)"
    )
    console.print(
        f"  4. `paa pipeline install {report.directory} --allow-unverified` — "
        "gates, conformance, review; then it is runnable"
    )


# ---------------------------------------------------------------------------
# fork — the authoring door's layer-5 twin (spec §4, P4.2)
# ---------------------------------------------------------------------------


@app.command()
def fork(
    source: str = typer.Argument(
        ..., help="The registered pipeline to fork (any trust level)."
    ),
    name: str = typer.Argument(
        ..., help="The fork's name; it becomes the directory's name."
    ),
    path: Path | None = typer.Option(
        None,
        "--path",
        help="The parent directory to fork under (default: "
        "PAA_HOME/pipelines, the registry's local dir — `paa pipeline "
        "list` sees the row the moment it lands).",
    ),
    force: bool = typer.Option(
        False,
        "--force",
        help="Overwrite the fork's own four files when the target "
        "exists — never anything else, and never another pipeline's "
        "manifest.",
    ),
) -> None:
    """Fork a registered pipeline: manifest + entry derived from its ask.

    Layer 5 of the customisation ladder (spec §4): copy a pipeline and
    edit it when the layers below are not enough. The fork's manifest
    carries the source's declaration vocabulary — capabilities, limits,
    params, slots, resume — under a new name, with the provenance note
    ("forked from <source>") in the manifest metadata the closed contract
    can carry: the header comment and the description prefix. An unknown
    source refuses by name; the same parse-back lock and exit contract as
    ``new`` apply. Exit codes: 0 forked, 1 refused (the reason is named),
    2 usage.
    """
    from paa.config import get_settings
    from paa.pipelines.scaffold import ScaffoldError, fork_pipeline

    registry = PipelineRegistry.default()
    row = registry.get(source)
    if row is None:
        known = ", ".join(sorted(r.name for r in registry.list())) or "(none)"
        console.print(
            f"[red]no registered pipeline named {source!r} to fork[/red] — {known}"
        )
        raise typer.Exit(1)

    parent = path if path is not None else get_settings().home / "pipelines"
    try:
        report = fork_pipeline(source, row.declaration, name, parent, force=force)
    except ScaffoldError as exc:
        console.print(f"[red]fork refused:[/red] {exc.message}")
        raise typer.Exit(1) from exc

    console.print(
        f"[green]forked[/green] {report.source} -> {report.name} -> "
        f"{report.directory}"
    )
    for filename in report.files:
        console.print(f"  {filename}")
    console.print("next steps:")
    console.print(
        f"  1. edit {report.directory / 'pipeline.py'} — the fork runs your "
        "code, not the source's"
    )
    console.print(
        f"  2. `paa pipeline diff {source} {report.name}` — see exactly what "
        "the fork declares"
    )
    console.print(
        f"  3. `paa pipeline list` — the registry reads {report.name} (trust: local)"
    )
    console.print(
        f"  4. `paa pipeline install {report.directory} --allow-unverified` — "
        "gates, conformance, review; then it is runnable"
    )


# ---------------------------------------------------------------------------
# diff — the structural compare (P4.2)
# ---------------------------------------------------------------------------


def _entry_of(row: Any) -> str:
    """Where the row's work happens: the manifest's [run], or in-process.

    A builtin has no manifest file; a local or installed row's [run]
    section (minus ``resume``, which the declaration carries) is the
    entry the installer's sandbox would drive. Pure local reads — diff
    never executes anything.
    """
    if row.trust == "builtin":
        return "in-process"
    import tomllib

    try:
        parsed = tomllib.loads(Path(row.source).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return "unreadable manifest"
    run = {
        key: value
        for key, value in parsed.get("run", {}).items()
        if key != "resume"
    }
    if not run:
        return "(no entry declared)"
    return rich.markup.escape(repr(run))


def _diff_rows(row_a: Any, row_b: Any) -> list[tuple[str, str, str, bool]]:
    """The compared fields, in reading order: (field, value_a, value_b, same).

    The field set is the manifest's own vocabulary plus the registry's
    two facts (trust, source) — structural, renderable, and the same
    order for every pair, so two diffs of the same pair are byte-stable.
    """
    d_a, d_b = row_a.declaration, row_b.declaration

    def capabilities_of(d: Any) -> str:
        return repr({key: d.capabilities[key] for key in sorted(d.capabilities)})

    def limits_of(d: Any) -> str:
        return repr(
            {key: getattr(d.limits, key) for key in
             ("max_tokens", "max_wall_s", "max_calls", "max_sub_runs")}
        )

    def params_of(d: Any) -> str:
        return repr(
            {
                key: (
                    spec.type,
                    spec.default,
                    spec.minimum,
                    spec.maximum,
                )
                for key, spec in sorted(d.params.items())
            }
        )

    def slots_of(d: Any) -> str:
        return repr(
            {key: (slot.interface, slot.default) for key, slot in sorted(d.slots.items())}
        )

    fields: list[tuple[str, str, str]] = [
        ("name", d_a.name, d_b.name),
        ("version", d_a.version, d_b.version),
        ("trust", row_a.trust, row_b.trust),
        ("source", row_a.source, row_b.source),
        ("description", d_a.description, d_b.description),
        ("requires_runtime", d_a.requires_runtime, d_b.requires_runtime),
        ("resume", d_a.resume, d_b.resume),
        ("evidence_tier", d_a.evidence_tier, d_b.evidence_tier),
        ("capabilities", capabilities_of(d_a), capabilities_of(d_b)),
        ("limits", limits_of(d_a), limits_of(d_b)),
        ("params", params_of(d_a), params_of(d_b)),
        ("slots", slots_of(d_a), slots_of(d_b)),
        ("entry", _entry_of(row_a), _entry_of(row_b)),
    ]
    return [
        (field, value_a, value_b, value_a == value_b)
        for field, value_a, value_b in fields
    ]


@app.command()
def diff(
    a: str = typer.Argument(..., help="The first registered pipeline."),
    b: str = typer.Argument(..., help="The second registered pipeline."),
    quiet: bool = typer.Option(
        False,
        "--quiet",
        help="Print nothing; the exit code is the whole answer (scripting mode).",
    ),
) -> None:
    """A readable, structural diff of two pipelines' declarations.

    Compares what the registry holds for each: identity (name, version),
    trust and source, and the manifest vocabulary — capabilities, limits
    (resources), params, slots, resume, evidence tier and the entry.
    Pure local reads; nothing runs.

    Exit codes, the contract scripts can rely on: 0 the two are
    structurally identical, 1 they differ, 2 refused (an unknown name).
    ``--quiet`` prints nothing and keeps the same codes.
    """
    registry = PipelineRegistry.default()
    row_a = registry.get(a)
    row_b = registry.get(b)
    if row_a is None or row_b is None:
        unknown = a if row_a is None else b
        known = ", ".join(sorted(r.name for r in registry.list())) or "(none)"
        console.print(f"[red]no registered pipeline named {unknown!r}[/red] — {known}")
        raise typer.Exit(2)

    rows = _diff_rows(row_a, row_b)
    if not quiet:
        console.print(f"[bold]{a}[/bold] vs [bold]{b}[/bold]")
        for field, value_a, value_b, same in rows:
            if same:
                console.print(f"  = {field}: {value_a}")
            else:
                console.print(f"  [red]- {field}: {rich.markup.escape(value_a)}[/red]")
                console.print(f"  [green]+ {field}: {rich.markup.escape(value_b)}[/green]")
    differing = any(not same for _, _, _, same in rows)
    raise typer.Exit(1 if differing else 0)
