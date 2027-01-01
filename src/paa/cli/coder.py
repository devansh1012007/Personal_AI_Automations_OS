"""``paa agent`` — drive the runtime with a tool-using model.

This is the only command that assembles :mod:`paa.coder` into something runnable.
Everything it does is composition: build a real
:class:`~paa.runtime.Runtime`, let the model see the runtime's ledger through
:mod:`paa.coder.runtime_tools`, and gate every call through the permission
policy. There is no hidden policy here — the flags map one-to-one onto
:class:`~paa.coder.permissions.ToolPermissionPolicy` arguments.

Provider selection is entirely ``PAA_MODELS__*`` configuration, so this command
never names a vendor. To run against OpenRouter::

    export OPENROUTER_API_KEY=sk-or-...
    export PAA_MODELS__LOCAL_PROVIDER=openrouter
    export PAA_MODELS__LOCAL_MODEL=nvidia/nemotron-3-ultra-550b-a55b:free
    export PAA_MODELS__ESCALATION_PROVIDER=none
    paa agent --list-tools                          # catalogue, no tokens spent
    paa agent "which backends are live, and what is open?"

Note the ``LOCAL_PROVIDER`` slot holds a hosted model here. That is a naming
artefact of the router's two-tier shape (first tier / second tier), not a claim
about locality: :class:`~paa.models.base.ModelProvider.tier` still comes from
the registry row, which declares ``openrouter`` as
:class:`~paa.models.base.ModelTier.FRONTIER`, so the privacy accounting and the
``leaves_machine`` flag in any escalation record stay truthful.

**Sessions are the operator's memory.** Except for ``--list-tools``, each run
prints the session id and two ways to pick it up again — ``--resume <id>`` and
``--continue`` (the most recent transcript, by the timestamp of its last turn).
Without that line a conversation is a one-shot: the next invocation starts a
fresh session with a fresh id and the model has no idea the last one happened.
"""

from __future__ import annotations

import asyncio
import json
import math
import uuid
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from paa.coder.completion import verify_requested_artifacts
from paa.coder.permissions import PermissionMode
from paa.coder.shell_tools import BASH_TOOL_NAME
from paa.core.errors import PaaError
from paa.core.types import ComplexityModality
from paa.ledger.store import LedgerStore


def _print_transcript(session: Any) -> None:
    """Render the durable, post-hook transcript as a compact step trace."""
    console.print("[bold]session transcript[/bold]")
    for turn in session.turns:
        role = getattr(turn.role, "value", str(turn.role))
        if role == "tool_call":
            detail = json.dumps(turn.tool_arguments, sort_keys=True, ensure_ascii=False)
            label = f"tool -> {turn.tool_name or 'unknown'}"
        elif role == "tool_result":
            detail = turn.content
            label = f"tool <- {turn.tool_name or 'unknown'}"
        else:
            detail = turn.content
            label = role
        if len(detail) > 2_000:
            detail = detail[:2_000] + "... [truncated]"
        console.print(f"[cyan]{escape(label)}[/cyan] {escape(detail)}")


__all__ = ["register_agent"]

console = Console()


def _resume_session(session_id: str, transcript_dir: Path) -> Any:
    """Resume one named transcript, refusing what ``Session.resume`` hides.

    ``Session.resume`` on a missing transcript returns a fresh *empty*
    session rather than raising: an unknown id would print "resumed session
    <id>", hand the model zero prior turns (silent context loss) and create
    a brand-new ``<typo-id>.jsonl`` on the first turn. The ``--continue``
    branch asks the directory whether anything exists; the explicit
    ``--resume`` branch must be held to the same standard, and refuses
    naming the sessions that do exist. (A torn final line is tolerated by
    the replay itself — skipped, not raised — so a crash residue never
    blocks a resume here.)
    """
    from paa.coder.session import Session

    known = Session.list_sessions(transcript_dir)
    if session_id not in known:
        # The id is operator input; escaped so the refusal cannot be crashed
        # by the bracketed token it is naming.
        console.print(
            f"[red]no session {escape(repr(session_id))} under {transcript_dir}[/red] — "
            "a resume of an unknown id would start an empty session"
        )
        if known:
            console.print(f"[dim]known sessions: {', '.join(known)}[/dim]")
        raise typer.Exit(1)
    return Session.resume(session_id, transcript_dir)


def register_agent(app: typer.Typer) -> None:
    """Attach the ``agent`` command to the CLI."""

    @app.command("agent")
    def agent(
        prompt: str | None = typer.Argument(
            None, help="What the agent should do or investigate. Required unless --list-tools."
        ),
        mode: str = typer.Option(
            "ask",
            "--mode",
            help="ask | plan (read-only) | accept_edits | bypass.",
        ),
        yes: bool = typer.Option(
            False,
            "--yes",
            help="Auto-approve every ASK. Without this the agent stops and waits.",
        ),
        max_steps: int = typer.Option(25, "--max-steps", help="Cap on think→act cycles."),
        verbose: bool = typer.Option(
            False, "--verbose", help="Print the post-hook per-step session transcript."
        ),
        allow: list[str] = typer.Option(
            None, "--allow", help="Pre-allow a rule, e.g. `read_ledger`."
        ),
        deny: list[str] = typer.Option(
            None, "--deny", help="Refuse a tool outright. Wins even under --mode bypass."
        ),
        resume: str = typer.Option(
            None, "--resume", help="Resume a transcript by session id."
        ),
        continue_last: bool = typer.Option(
            False,
            "--continue",
            help="Resume the most recent session instead of starting a new one.",
        ),
        modality: str | None = typer.Option(
            None,
            "--modality",
            help="SIMPLE|STANDARD|COMPLEX|MAX — compared against the escalation floor.",
        ),
        list_tools: bool = typer.Option(
            False, "--list-tools", help="Print the tool catalogue and exit."
        ),
        timeout: float | None = typer.Option(
            None,
            "--timeout",
            help="Whole-call bound on every provider HTTP request this run "
            "(seconds). Opt-in; without it no timeout is introduced. "
            "Must be a positive, finite number. Overrides "
            "PAA_MODELS__CALL_TIMEOUT_SECONDS for this invocation.",
        ),
        workspace: str | None = typer.Option(
            None,
            "--workspace",
            help="Jailed working tree for filesystem/shell/git tools. "
            "Without it only ledger/memory tools are offered.",
        ),
        chat_session: str | None = typer.Option(
            None,
            "--chat-session",
            help="Read-only chat session UUID whose ledger lineage is handed off as context.",
        ),
    ) -> None:
        """Run one turn of the tool-using agent against this runtime."""

        try:
            resolved_mode = PermissionMode(mode.lower())
        except ValueError:
            console.print(
                f"[red]unknown mode {escape(repr(mode))}[/red] — "
                f"expected one of {', '.join(m.value for m in PermissionMode)}"
            )
            raise typer.Exit(1) from None

        # Refused with the other flag checks, before anything is built: the
        # mandate's Scope would otherwise raise a bare ValueError the
        # ``except PaaError`` handler below cannot catch.
        if max_steps < 0:
            console.print(
                f"[red]--max-steps must be non-negative[/red] — got {max_steps}"
            )
            raise typer.Exit(1)

        # The opt-in bound is a wall clock, so a non-positive value is a
        # mistake, not a request for the tightest possible timeout. Refused
        # before anything is built, exactly like ``--max-steps`` above — and
        # the settings field behind it is ``gt=0`` for the same reason.
        if timeout is not None and timeout <= 0:
            console.print(
                f"[red]--timeout must be a positive number of seconds[/red] "
                f"— got {timeout}"
            )
            raise typer.Exit(1)

        # A non-finite value is the same class of mistake by a different
        # route, and the guard above cannot catch either: every comparison
        # with ``nan`` is False, and ``inf`` compares positive. ``nan`` would
        # cut every attempt instantly; ``inf`` (or anything that overflows
        # to it, like ``1e400``) arms a bound that can never fire. Refused
        # at this boundary — the same refusal the settings field's
        # validator makes on the daemon's env-only spelling of the knob,
        # which has no CLI guard of its own.
        if timeout is not None and not math.isfinite(timeout):
            console.print(
                f"[red]--timeout must be a finite number of seconds[/red] "
                f"— got {timeout}"
            )
            raise typer.Exit(1)

        # The two ways of naming a session are mutually exclusive: ``--resume``
        # names one explicitly, ``--continue`` means "the newest one". Both
        # were checked before anything is built, because a flag typo that
        # costs a runtime build is a flag typo worth catching first.
        if resume and continue_last:
            console.print(
                "[red]--resume and --continue are mutually exclusive[/red] — pick one"
            )
            raise typer.Exit(1)

        # ``--list-tools`` returns before any session context is built, so
        # pairing it with ``--chat-session`` would validate the UUID, print
        # the catalogue, and silently discard the explicitly-passed lineage.
        # The same refuse-before-anything-is-built discipline as the flag
        # checks above: a flag the operator typed is a flag worth honouring.
        if list_tools and chat_session is not None:
            console.print(
                "[red]--list-tools and --chat-session are mutually exclusive[/red] — "
                "the catalogue listing takes no session context"
            )
            raise typer.Exit(1)

        # ``as_modality`` is the same tolerant coercion the runtime tools use
        # on a model's own modality argument, so the CLI and the tools agree
        # on what "complex" means. It returns ``None`` for anything it cannot
        # parse, which for a flag the operator typed is a mistake, not a
        # request to guess.
        from paa.coder.runtime_tools import as_modality

        resolved_modality = ComplexityModality.STANDARD
        if modality is not None:
            parsed = as_modality(modality)
            if parsed is None:
                console.print(
                    f"[red]unknown modality {escape(repr(modality))}[/red] — "
                    f"expected one of {', '.join(m.value for m in ComplexityModality)}"
                )
                raise typer.Exit(1)
            resolved_modality = parsed

        # UUID *format* is validated here — before anything is built — so a
        # typo costs one refusal, not a runtime build. Whether the UUID
        # names a real chat lineage is validated later, after the build,
        # against the ledger (and before any authority row is recorded).
        resolved_chat_session: uuid.UUID | None = None
        if chat_session is not None:
            try:
                resolved_chat_session = uuid.UUID(chat_session)
            except ValueError:
                console.print(
                    f"[red]invalid --chat-session {escape(repr(chat_session))}[/red] — "
                    "expected a valid chat session UUID"
                )
                raise typer.Exit(1) from None

        if prompt is None and not list_tools:
            console.print("[red]a prompt is required unless --list-tools is given[/red]")
            raise typer.Exit(1)

        async def _do() -> None:
            from paa.coder.agent import CoderAgent
            from paa.coder.session import Session
            from paa.config import get_settings

            settings = get_settings()
            if timeout is not None:
                # The flag maps onto the durable setting for THIS invocation
                # (issue #136): an explicit ``--timeout`` beats the ambient
                # ``PAA_MODELS__CALL_TIMEOUT_SECONDS`` the way any explicit
                # flag beats its setting, and the providers built below read
                # one knob either way. ``model_copy`` rather than mutating:
                # the cached settings object is shared process-wide.
                settings = settings.model_copy(
                    update={
                        "models": settings.models.model_copy(
                            update={"call_timeout_seconds": float(timeout)}
                        )
                    }
                )
            transcript_dir = settings.home / "sessions"
            session = None
            if resume:
                session = _resume_session(resume, transcript_dir)
                console.print(f"[dim]resumed session {session.session_id}[/dim]")
            elif continue_last:
                # ``Session.resume`` on a missing file returns an *empty*
                # session rather than raising, so the "is there anything to
                # continue?" question has to be asked of the directory, not of
                # the resume itself.
                latest = Session.latest_session(transcript_dir)
                if latest is None:
                    console.print(
                        "[red]no previous session to continue[/red] — "
                        f"no transcripts under {transcript_dir}"
                    )
                    raise typer.Exit(1)
                session = _resume_session(latest, transcript_dir)
                console.print(f"[dim]continued session {session.session_id}[/dim]")

            # The workspace string is resolved at this boundary (the
            # operator's typed input) so ``CoderAgent.build`` receives the
            # canonical jailed value, never a raw string. An unresolvable
            # workspace (missing, not a directory, uncanonicalisable)
            # fails before any runtime is built.
            from paa.coder.workspace import Workspace, resolve_workspace

            resolved_workspace: Workspace | None = None
            if workspace is not None:
                try:
                    resolved_workspace = Workspace(root=resolve_workspace(workspace))
                except PaaError as exc:
                    console.print(f"[red]invalid workspace[/red] {escape(exc.message)}")
                    raise typer.Exit(1) from exc

            built = await CoderAgent.build(
                settings,
                session=session,
                workspace=resolved_workspace,
                mode=resolved_mode,
                allow=list(allow or []),
                deny=list(deny or []),
                confirm=always_yes if yes else prompt_yes,
                max_steps=max_steps,
                modality=resolved_modality,
            )
            try:
                router = built.runtime.model_router
                if router is not None:
                    frontier = f", frontier {router.frontier.name}" if router.frontier else ""
                    console.print(
                        f"[dim]model: {router.local.name} / {router.local.model} "
                        f"(tier {router.local.tier.name}){frontier}[/dim]"
                    )

                # The opt-in bound, announced before the first model call — a
                # stall is only observable as "still nothing on stdout", so
                # the operator has to know a bound exists before it fires,
                # not after (issue #136). The effective knob is printed (env
                # set but no flag shows the line too — that is the point).
                if settings.models.call_timeout_seconds is not None:
                    console.print(
                        f"[dim]call timeout: "
                        f"{settings.models.call_timeout_seconds:g}s "
                        "(PAA_MODELS__CALL_TIMEOUT_SECONDS / --timeout)[/dim]"
                    )

                if list_tools:
                    _print_tools(built.tools)
                    return

                # The chat handoff is resolved and validated BEFORE the
                # mandate is recorded: a well-formed UUID with no ledger
                # lineage is the likely typo case (the id is pasted by
                # hand), and it must exit 1 without appending anything to
                # the append-only ledger — an explicit-authority row for a
                # coder session that never runs a turn is pollution, not
                # audit. Same refuse-before-anything-is-recorded order as
                # the flag checks above the runtime build.
                effective_prompt = prompt or ""
                if resolved_chat_session is not None:
                    handoff = await _load_chat_handoff_context(
                        built.runtime.ledger, resolved_chat_session
                    )
                    if handoff is None:
                        console.print(
                            f"[red]chat session {escape(str(resolved_chat_session))} "
                            "not found[/red] — no ledger events recorded for this UUID"
                        )
                        raise typer.Exit(1)
                    console.print(
                        f"[dim]chat handoff: {escape(str(resolved_chat_session))} "
                        "(read-only)[/dim]"
                    )
                    effective_prompt = (
                        f"{handoff}\n\n{effective_prompt}"
                        if effective_prompt
                        else handoff
                    )

                # The operator running `paa agent` is the explicit
                # requester for this session (N2.4): the mandate is
                # recorded before the first model turn, on the runtime's
                # ledger, and the server stamps the effective policy
                # version. `session_id` names the coder session, so the
                # ledger knows which session the authority covers.
                # After the --list-tools branch: a catalogue listing must
                # stay read-only, so it records no authority.
                from paa.core.types import EventType, new_correlation_id
                from paa.ledger.events import LedgerEvent
                from paa.ledger.mandate import explicit_mandate

                mandate = explicit_mandate(
                    kind="coder",
                    requester_id="operator",
                    policy=settings.policy,
                    workspace=(
                        str(resolved_workspace.root) if resolved_workspace else None
                    ),
                    permission_mode=resolved_mode.value,
                    budget=max_steps,
                )
                await built.runtime.ledger.append(
                    LedgerEvent(
                        correlation_id=new_correlation_id(),
                        event_type=EventType.MANDATE_GRANTED,
                        payload=mandate.granted_payload(
                            session_id=built.session.session_id
                        ),
                    )
                )
                console.print(
                    "[dim]mandate: explicit (requester asserted: "
                    "coder/operator)[/dim]"
                )

                result = await built.ask(effective_prompt)
                if verbose:
                    _print_transcript(built.session)
                console.print()
                # A model final turn is a loop stop reason, not a proof that
                # explicit file deliverables exist. Check only unambiguous
                # requested paths; never infer content correctness.
                verification = verify_requested_artifacts(
                    prompt or "", resolved_workspace
                )
                # PLAN mode refuses the mutating tools by design, so a named
                # deliverable legitimately does not exist after a plan run:
                # its absence is the mode doing its job, not an incomplete
                # request. The verification is therefore downgraded to a note
                # — the same honesty, without a false failure — rather than
                # counted against the exit code. The note itself is gated on
                # incompleteness: the presence check runs in this operator
                # process in every mode, so a requested file that already
                # existed was verified present even under PLAN, and the
                # blanket "not created or verified" would overclaim there.
                incomplete = (
                    verification is not None
                    and not verification.complete
                    and resolved_mode is not PermissionMode.PLAN
                )
                if verification is not None:
                    if resolved_mode is PermissionMode.PLAN and not verification.complete:
                        console.print(
                            "[dim]plan mode is read-only: requested file "
                            "deliverables are not created or verified[/dim]"
                        )
                    elif verification.workspace_unavailable:
                        console.print(
                            "[red]deliverables unverifiable[/red]: "
                            "named file targets require --workspace"
                        )
                    else:
                        console.print(
                            f"[{'yellow' if incomplete else 'green'}]deliverables: "
                            f"{len(verification.present)}/{len(verification.requested)} "
                            "requested files present[/]"
                        )
                        if verification.missing:
                            missing = ", ".join(verification.missing)
                            console.print(
                                f"[yellow]missing: {escape(missing)}[/yellow]"
                            )
                        else:
                            console.print(
                                "[dim]file presence checked; content and semantic "
                                "correctness are not independently verified[/dim]"
                            )
                # The model's final text is data: escape it before Rich renders.
                console.print(escape(result.final_text) or "[dim](no final text)[/dim]")
                console.print(
                    f"[dim]{result.steps} steps, {result.tool_calls} tool calls, "
                    f"{result.denied_calls} denied, stopped: {result.stopped_reason}[/dim]"
                )
                if incomplete:
                    console.print(
                        "[red]incomplete request: one or more explicit file "
                        "deliverables are missing; resume the session to continue[/red]"
                    )
                    raise typer.Exit(1)
            except PaaError as exc:
                # A model failure (timeout, provider down, modality blocked) must be
                # reported cleanly rather than dumped as a traceback. The agent's
                # own transcript still records every attempt; this only cleans up the
                # CLI output the operator sees.
                _render_error(exc, floor=settings.models.escalate_at_or_above.value)
                raise typer.Exit(1) from exc
            finally:
                # Keep recovery hints on failure, too. Listing tools runs no
                # turn, so its fresh session id has no transcript to resume.
                if not list_tools:
                    # One command per line so the id stays copyable.
                    session_id = built.session.session_id
                    console.print(f"[dim]session {session_id}[/dim]")
                    console.print(f"[dim]  resume:   paa agent --resume {session_id}[/dim]")
                    console.print("[dim]  continue: paa agent --continue[/dim]")
                await built.close()

        asyncio.run(_do())


def _render_error(exc: PaaError, *, floor: str | None = None) -> None:
    """Print a runtime failure as one message plus indented detail bullets.

    :meth:`paa.core.errors.PaaError.__str__` flattens every detail into a
    single parenthesised line, which is unreadable for the failures the model
    router raises: the facts an operator needs (which rule blocked the
    escalation, what the provider actually said) are buried in a wall of
    ``key='value'`` pairs. The structured ``details`` mapping is rendered
    instead.

    Nothing is dropped. The keys rendered here are the ones worth reading
    first; a detail this function does not recognise is still printed, and an
    error carrying none of them falls back to the raw string.
    """
    details = exc.details
    # Every message/bullet below embeds provider- or model-controlled data;
    # escaped so the error report cannot be crashed or truncated by the
    # very text it exists to report.
    console.print(f"[red]error:[/red] {escape(exc.message)}")

    bullets: list[str] = []
    consumed: set[str] = set()

    reasons = details.get("escalation_block_reasons")
    if isinstance(reasons, list) and reasons:
        bullets.append("escalation blocked: " + ", ".join(str(r) for r in reasons))
        consumed.add("escalation_block_reasons")
        # The singular reason is the first entry of the list; showing both
        # would repeat the same rule in two shapes.
        consumed.add("escalation_block_reason")
    elif details.get("escalation_block_reason"):
        bullets.append(f"escalation blocked: {details['escalation_block_reason']}")
        consumed.add("escalation_block_reason")

    unavailable = details.get("escalation_unavailable_reason")
    if unavailable:
        bullets.append(f"escalation unavailable: {unavailable}")
    elif details.get("frontier_configured") is True:
        bullets.append("escalation available: a frontier provider is configured")
    consumed.update({"escalation_unavailable_reason", "frontier_configured"})

    underlying = details.get("underlying_message")
    if underlying:
        kind = details.get("underlying_error")
        suffix = f" ({kind})" if kind else ""
        bullets.append(f"provider failure: {underlying}{suffix}")
        consumed.add("underlying_message")
        consumed.add("underlying_error")

    status = details.get("underlying_status_code")
    if status is not None:
        bullets.append(f"provider status: {status}")
        consumed.add("underlying_status_code")

    # The opt-in whole-call bound's own detail (issue #136): named as a
    # timeout — with the knob's two spellings — rather than falling into the
    # generic leftover rendering, so the operator reading the failure learns
    # both *that* a bound fired and *how* to change it. Covers the router's
    # ``underlying_timeout_seconds`` wrapping and the provider's own
    # top-level ``timeout_seconds`` for the paths that surface it directly.
    timeout_seconds = details.get("underlying_timeout_seconds", details.get("timeout_seconds"))
    if timeout_seconds is not None:
        # Whose timeout fired decides which knob the hint names. The
        # opt-in bound's error says so in its own message ("model call
        # exceeded the opt-in call timeout", copied verbatim into
        # ``underlying_message`` by the router's wrapping); the legacy
        # per-attempt httpx timeout carries a different message and is
        # governed by the *request* timeout setting. Naming the wrong knob
        # would point the operator at a setting that cannot change the
        # failure being reported — the hint has to name the seconds that
        # actually ran out.
        failure_message = str(details.get("underlying_message") or exc.message)
        if "opt-in call timeout" in failure_message:
            bullets.append(
                f"call timed out after {timeout_seconds}s "
                "(PAA_MODELS__CALL_TIMEOUT_SECONDS / --timeout)"
            )
        else:
            bullets.append(
                f"request timed out after {timeout_seconds}s "
                "(PAA_MODELS__REQUEST_TIMEOUT_SECONDS)"
            )
        consumed.update({"timeout_seconds", "underlying_timeout_seconds"})

    provider = details.get("provider")
    underlying_provider = details.get("underlying_provider")
    if provider:
        bullets.append(f"provider: {provider}")
        consumed.add("provider")
        # The underlying error names its own provider, and that provider IS
        # the local one the router was calling — the same fact under a second
        # name. The catch-all below would render it as "provider provider:
        # ...", so it is consumed here instead. A name that *disagrees* with
        # the top-level one is a contradiction rather than a repetition, and
        # that is worth showing.
        if underlying_provider and underlying_provider != provider:
            bullets.append(f"provider (underlying): {underlying_provider}")
    elif underlying_provider:
        # No top-level provider, but the failure still names one.
        bullets.append(f"provider: {underlying_provider}")
    if underlying_provider is not None:
        consumed.add("underlying_provider")

    modality = details.get("modality")
    permission_mode = details.get("permission_mode")
    if modality or permission_mode:
        parts: list[str] = []
        if modality:
            floor_note = f" (floor {floor})" if floor else ""
            parts.append(f"modality {modality}{floor_note}")
        if permission_mode:
            parts.append(f"permission mode {permission_mode}")
        bullets.append(", ".join(parts))
    consumed.update({"modality", "permission_mode"})

    # Any other detail the provider carried (``underlying_body_excerpt`` and
    # friends) is still worth a line.
    for key, value in sorted(details.items()):
        if key.startswith("underlying_") and key not in consumed:
            bullets.append(f"provider {key.removeprefix('underlying_')}: {value}")
            consumed.add(key)

    # ``policy_reason`` repeats the first block reason and ``escalation_allowed``
    # is implied by the block: showing them twice makes the output look like it
    # has more to say than it does.
    consumed.update({"policy_reason", "escalation_allowed"})

    leftover = {k: v for k, v in details.items() if k not in consumed}
    if leftover:
        rendered = ", ".join(f"{k}={v!r}" for k, v in sorted(leftover.items()))
        bullets.append(f"details: {rendered}")

    if not bullets:
        extra = str(exc)
        if extra != exc.message:
            console.print(f"[dim]{escape(extra)}[/dim]")
        return

    for bullet in bullets:
        console.print(f"  [dim]•[/dim] {escape(bullet)}")


def _print_tools(tools: dict[str, Any]) -> None:
    table = Table("tool", "description")
    for name, tool in sorted(tools.items()):
        table.add_row(name, str(tool.description).split(". Use")[0].split(". These")[0])
    console.print(table)


async def always_yes(tool: str, arguments: dict[str, Any], reason: str) -> bool:
    """``--yes``: approve a gated call, announcing it so the transcript shows it."""
    console.print(f"[yellow]auto-approved[/yellow] {escape(tool)} ({escape(reason)})")
    return True


async def prompt_yes(tool: str, arguments: dict[str, Any], reason: str) -> bool:
    """Ask the operator. Runs the blocking read on a worker thread.

    Only state-changing calls reach this prompt. The read-only half of the
    catalogue is standing-allowed in ASK mode, so what arrives here are the
    tools that write: ``submit_task`` and ``run_task`` write to the ledger and
    can execute work, ``remember_fact`` writes to the memory tables, and the
    work tools (``write_file`` / ``edit_file`` / ``apply_patch`` / ``bash``
    / ``git_stage`` / ``git_commit``, offered only when ``--workspace`` was
    given) change the working tree or repository. A denied call never gets
    here — it is refused outright.

    The prompt is honest about what an approval means. For ``bash`` the
    words "workspace" would overstate the boundary: the tool jails the
    child's *cwd* only — the script itself can name any path this host user
    can reach, including the protected paths (``.git``, ``.env*``) the fs
    and git tools refuse, and on a subprocess backend the network is not
    severed. The operator approves the command as written, not a confined
    execution, so the caveat is printed before the y/N read, every time.
    """

    def _ask() -> bool:
        console.print(
            f"[yellow]permission required[/yellow] {escape(tool)} — {escape(reason)}"
        )
        if tool == BASH_TOOL_NAME:
            console.print(
                "[dim]note[/dim] a shell command is not confined to the workspace: "
                "only its working directory is jailed. The script itself can read or "
                "write any path this host user can reach — including protected paths "
                "(.git, .env*) and paths outside the workspace — and on a subprocess "
                "backend the network is not severed."
            )
        # The arguments are what the operator is being asked to approve, so
        # they are printed as JSON rather than as a raw dict repr: a
        # parameter-less tool would otherwise show a bare ``{}``, and a
        # parameterised one a ``{'goal': '...'}`` blob.
        if arguments:
            console.print_json(json.dumps(arguments, default=str, sort_keys=True))
        try:
            return input("allow? [y/N] ").strip().lower() in {"y", "yes"}
        except EOFError:
            return False

    return await asyncio.to_thread(_ask)

async def _load_chat_handoff_context(
    ledger: LedgerStore,
    session_id: uuid.UUID,
) -> str | None:
    """Read a chat session's ledger lineage read-only for coder handoff.

    Returns ``None`` when the ledger has no events for ``session_id``. Never
    appends to the ledger or mutates session state.
    """
    from paa.core.types import EventType

    events = await ledger.read_correlation(session_id)
    if not events:
        return None

    scope: str | None = None
    mandate_ref: str | None = None
    model: str | None = None
    name: str | None = None
    turns: list[str] = []

    for ev in events:
        payload = ev.payload if isinstance(ev.payload, dict) else {}
        if ev.event_type is EventType.CHAT_SESSION_STARTED:
            scope = str(payload["scope"]) if "scope" in payload else scope
            mandate_ref = (
                str(payload["mandate_ref"]) if payload.get("mandate_ref") else mandate_ref
            )
            model = str(payload["model"]) if "model" in payload else model
        elif ev.event_type is EventType.CHAT_SESSION_NAMED:
            if payload.get("name"):
                name = str(payload["name"])
        elif ev.event_type is EventType.CHAT_TURN_COMPLETED:
            tid = str(payload.get("turn_id", ""))
            status = str(payload.get("status", "completed"))
            if tid:
                turns.append(f"{tid} ({status})")

    lines = [f"[chat session handoff: {session_id}]"]
    if name:
        lines.append(f"name: {name}")
    meta: list[str] = []
    if scope:
        meta.append(f"scope={scope}")
    if mandate_ref:
        meta.append(f"mandate_ref={mandate_ref}")
    if model:
        meta.append(f"model={model}")
    if meta:
        lines.append("metadata: " + ", ".join(meta))
    if turns:
        lines.append("completed turns: " + ", ".join(turns[-10:]))
    return "\n".join(lines)
