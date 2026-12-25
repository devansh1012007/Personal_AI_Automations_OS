"""``paa record`` — the harness-neutral flight recorder's front doors (C7.3).

Three commands, one record format (``paa-record/1``,
:mod:`paa.recorder.record`):

* ``paa record run -- <harness-cmd>`` — the wrap door the spec names
  ``paa record <harness-cmd>``: the harness runs under a
  :class:`~paa.sandbox.base.SandboxSession` for its whole life, every
  effect lands in the hash-chained flight record, and at close the run
  leaves its observe bundle (the T1 floor) and an attested change
  bundle a reviewer can ``paa verify`` on a clean machine.
* ``paa record proxy --run-dir <dir>`` — the MCP door a harness's tool
  calls ride: journalled, decided by the run's policy, executed under
  containment. Spawned by the harness (its MCP config names this
  command; the run's env carries the stanza in ``PAA_RECORD_PROXY_CMD``).
* ``paa record verify <run-dir>`` — the reviewer's door over the chain
  itself: schema, sequence, every link, the summary, the phase.

The exit code of ``run`` is the harness's fate — ``0`` only for a clean
exit — because a crashed harness is a *successful recording* of a
failed subject, and the distinction is the artifact's whole point.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

import rich.markup
import typer
from rich.console import Console

console = Console()

record_app = typer.Typer(
    help="The harness-neutral flight recorder (C7.3): run, proxy, verify.",
    no_args_is_help=True,
)


class _StdoutSink:
    """The :class:`paa.mcp.protocol.FrameSink` for real stdio.

    Writes through ``sys.stdout.buffer`` — the raw byte stream — so
    text-mode translation can never rewrite a frame. The same class the
    MCP server's CLI uses; duplicated here rather than imported from a
    command module because a CLI's private plumbing is not another
    CLI's contract.
    """

    def __init__(self) -> None:
        self._buffer = sys.stdout.buffer

    def write(self, data: bytes) -> None:
        self._buffer.write(data)

    async def drain(self) -> None:
        self._buffer.flush()


def _resolve_harness(command: list[str], workspace: Path) -> list[str]:
    """Turn a bare harness name into the path the operator's own shell would run.

    The child ``PATH`` is deliberately minimal, so ``codex`` installed under
    ``~/.local/bin`` would not be found there. The operator typed this command,
    so it is looked up on their ``PATH``; the child's ``PATH`` is not changed.
    Names the sandbox can already find are left alone. A hit inside the
    workspace or through a relative ``PATH`` entry is never substituted: the
    workspace is what the harness may rewrite.
    """
    from paa.sandbox.base import child_search_path

    if not command or os.path.dirname(command[0]):
        return command
    name = command[0]
    if shutil.which(name, path=child_search_path()) is not None:
        return command
    found = shutil.which(name)
    if found is None or not os.path.isabs(found):
        return command
    candidates = (Path(os.path.abspath(found)), Path(found).resolve())
    if any(path.is_relative_to(workspace) for path in candidates):
        return command
    # stderr, so --json output on stdout stays parseable.
    Console(stderr=True).print(
        f"resolved {name!r} on your PATH to {found}", markup=False, soft_wrap=True
    )
    return [found, *command[1:]]


async def _stdin_reader() -> asyncio.StreamReader:
    """A stream reader over stdin, the asyncio way (the mcp serve pattern)."""
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader()
    protocol = asyncio.StreamReaderProtocol(reader)
    # An eager fileno check: a stdin that is not a real file descriptor (a
    # test harness's stand-in most often) cannot be wrapped by any event
    # loop, and the proactor's failure to wrap one is asynchronous - the
    # transport never delivers EOF and the session waits forever. Refuse
    # here, where every platform behaves the same, instead of hanging
    # there: a recorder that cannot hear its client must refuse to start.
    try:
        sys.stdin.fileno()
    except (AttributeError, OSError, ValueError) as exc:
        raise SystemExit(
            "paa record proxy must be spawned with a pipe on stdin; see "
            "your harness's MCP server configuration."
        ) from exc
    try:
        await loop.connect_read_pipe(lambda: protocol, sys.stdin)
    except (NotImplementedError, ValueError) as exc:
        raise SystemExit(
            "paa record proxy must be spawned with a pipe on stdin; see "
            "your harness's MCP server configuration."
        ) from exc
    return reader


# ---------------------------------------------------------------------------
# run — the wrap door
# ---------------------------------------------------------------------------


@record_app.command("run")
def record_run(
    command: list[str] = typer.Argument(
        ..., help="The harness command to record, e.g. -- claude."
    ),
    workspace: Path = typer.Option(
        Path("."), "--workspace", "-w", help="The workspace the harness runs in."
    ),
    timeout_s: int = typer.Option(
        3600, "--timeout-s", help="Lifetime budget for the whole recorded session."
    ),
    memory_mb: int = typer.Option(
        1024,
        "--memory-mb",
        min=1,
        help="Memory ceiling for the harness tree (MB).",
    ),
    transcript_cap_kb: int = typer.Option(
        2048, "--transcript-cap-kb", help="Per-stream transcript cap (KiB)."
    ),
    goal: str = typer.Option(
        None,
        "--goal",
        help="The mandate's goal for the attested bundle (default: the command line).",
    ),
    mode: str | None = typer.Option(
        None,
        "--mode",
        help="Policy mode for mediated tool calls: ask, accept_edits, plan, "
        "bypass. Default: the profile's mapped mode, else ask.",
    ),
    profile: str | None = typer.Option(
        None,
        "--profile",
        help="Policy profile for the run (P0.4): read_only, workspace_write, "
        "ask_on_sensitive. ci_verify_only is refused here — it allows no "
        "agent execution.",
    ),
    allow: list[str] = typer.Option(
        None, "--allow", help="Pre-allow rule, e.g. 'bash(git *)' (repeatable)."
    ),
    deny: list[str] = typer.Option(
        None, "--deny", help="Deny rule — always wins over allow (repeatable)."
    ),
    ask: list[str] = typer.Option(
        None, "--ask", help="Force-ask rule (resolves to a recorded denial)."
    ),
    no_attest: bool = typer.Option(
        False, "--no-attest", help="Skip the attested bundle at close."
    ),
    quiet: bool = typer.Option(
        False, "--quiet", "-q", help="Do not relay the harness's stdout live."
    ),
    env: list[str] = typer.Option(
        None, "--env", help="An env var for the harness, KEY=VAL (repeatable)."
    ),
    as_json: bool = typer.Option(
        False, "--json", help="Print the run's summary as JSON."
    ),
    unattended: bool = typer.Option(
        False,
        "--unattended",
        help="Declare this wrap unattended (CI/automation): refuse the "
        "silent advisory-containment degrade instead of warning "
        "(P2-1). Nobody is watching a CI wrap; the refusal is the point. "
        "Override with PAA_ALLOW_PROCESS_SANDBOX=1.",
    ),
    tool_call_limit: int | None = typer.Option(
        None,
        "--tool-call-limit",
        min=0,
        help="Per-run tool-call quota (P2-4): the (N+1)th mediated call is "
        "refused deterministically with a policy_denied ledger event. "
        "Default: unbounded.",
    ),
    cost_ceiling_usd: float | None = typer.Option(
        None,
        "--cost-ceiling-usd",
        min=0,
        help="Per-run spend ceiling in USD (P2-4): when the run's cumulative "
        "estimated cost crosses it, mediated calls are refused with a "
        "policy_denied row naming COST_CEILING_EXCEEDED. The estimate is "
        "usage tokens at PAA_COST__* per-million-token prices — a floor "
        "over reported usage, never the bill; with prices at their zero "
        "default the ceiling never trips and the run's record says so. "
        "Default: no ceiling.",
    ),
    accept_mode: str | None = typer.Option(
        None,
        "--accept-mode",
        help="How this run's unattended ask surface resolves an ask (H3.2): "
        "off (refuse every ask, by name), observe (record asks, never "
        "auto-approve), auto (the existing recorded denial). Default: unset "
        "— asks resolve to the recorded denial exactly as before.",
    ),
    repo_policy_path: Path | None = typer.Option(
        None,
        "--repo-policy",
        help="The repository policy file governing this run (.paa/policy.toml "
        "shape). Default: discovered at <workspace>/.paa/policy.toml — absent "
        "means no policy in force; a discovered-but-broken file refuses the "
        "run (fail closed). Explicitly naming a missing file also refuses.",
    ),
) -> None:
    """Record one harness session: contained, journalled, attested at close."""
    from paa.config import get_settings
    from paa.core.errors import PaaError
    from paa.core.types import AcceptMode
    from paa.recorder.core import POLICY_MODES, PolicySpec, RecorderCore, RecordOutcome
    from paa.sandbox import get_sandbox
    from paa.sandbox.base import RESERVED_CHILD_ENV, IsolationLevel

    # The accept mode is validated at the vocabulary, not by string compare:
    # an unknown label is a usage refusal naming the three values (the same
    # rule --mode holds above).
    accept_mode_value: AcceptMode | None = None
    if accept_mode is not None:
        try:
            accept_mode_value = AcceptMode(accept_mode)
        except ValueError:
            console.print(
                f"[red]--accept-mode must be one of off, observe, auto; got {accept_mode!r}[/red]"
            )
            raise typer.Exit(2) from None

    child_env: dict[str, str] = {}
    for item in env or []:
        if "=" not in item:
            console.print(f"[red]--env expects KEY=VAL, got {item!r}[/red]")
            raise typer.Exit(2)
        key, _, val = item.partition("=")
        if not key:
            console.print(f"[red]--env expects KEY=VAL, got {item!r}[/red]")
            raise typer.Exit(2)
        if key.upper() in RESERVED_CHILD_ENV:
            # The observe door's refusal, byte-identical for every reserved
            # key (F-17-07): the sandbox owns PATH, HOME, temp and loader
            # variables, and build_child_env is caller-wins, so a reserved
            # key here would replace what the sandbox built rather than add
            # to it. The canonical set is shared so this third env door
            # cannot grow its own idea of "reserved". One deliberate
            # divergence, not covered by that claim: the empty-key shape
            # ``=value`` keeps the malformed-KEY=VAL refusal above, where
            # observe's combined guard prints this reserved wording for
            # ``''`` — same exit 2 either way (the choice is documented in
            # the IMPL-01 report §9).
            console.print(
                f"[red]--env refuses reserved child key {key!r}[/red] — "
                "the sandbox owns PATH, HOME, temp and loader variables"
            )
            raise typer.Exit(2)
        child_env[key] = val

    from paa.ledger.profiles import PROFILE_SPECS, resolve

    # The profile resolves first (T-005, ADR-0056 D1.5/D1.9 iii): an unknown
    # label refuses with the full vocabulary, and the one profile that
    # forbids agent execution refuses the wrap itself — mediating a harness
    # is agent execution, whatever mode the taxonomy maps it to. The
    # refusal keys off the spec's data (recorder_mode is None), not a name
    # comparison, so the data table stays the single mapping truth.
    profile_obj = None
    if profile is not None:
        try:
            profile_obj = resolve(profile)
        except PaaError:
            console.print(f"[red]unknown profile {profile!r}[/red]")
            console.print(
                "[red]one of: read_only, workspace_write, ask_on_sensitive, "
                "ci_verify_only[/red]"
            )
            raise typer.Exit(1) from None

    # The profile implies its recorder mode (the second taxonomy's leg of
    # the mapping, D1.5); an explicit conflicting --mode is a refusal, not
    # a precedence puzzle — the same fail-closed rule the settings-load
    # validator applies to PAA_POLICY__MODE vs PAA_POLICY__PROFILE.
    if profile_obj is not None:
        mapped = PROFILE_SPECS[profile_obj].recorder_mode
        if mapped is None:
            console.print(
                "[red]profile ci_verify_only refuses agent execution — only "
                "bundle and policy verification may run (paa verify)[/red]"
            )
            raise typer.Exit(1) from None
        if mode is not None and mode != mapped:
            console.print(
                f"[red]--profile {profile_obj.value} maps to mediated mode "
                f"{mapped!r}; --mode {mode!r} conflicts with it — pass only "
                "one[/red]"
            )
            raise typer.Exit(2) from None
        recorder_mode = mapped
    else:
        if mode is None:
            mode = "ask"
        if mode not in POLICY_MODES:
            console.print(
                f"[red]--mode must be one of {POLICY_MODES}, got {mode!r}[/red]"
            )
            raise typer.Exit(2)
        recorder_mode = mode

    # The repository policy (issue #110) — loaded and validated ONCE, at
    # the run boundary, before any harness spawns. Discovery is the
    # default: ``<workspace>/.paa/policy.toml``; an absent file means no
    # policy in force (the run continues unencumbered), while a file that
    # exists but is malformed or demands an unsupported capability refuses
    # the whole run, naming every reason — a governed tree never silently
    # degrades to ungoverned. ``--repo-policy`` is the explicit door: the
    # operator named the file, so a missing one is a refusal too.
    from paa.ledger.repo_policy import (
        RUNTIME_EVIDENCE_TIER,
        discover_repo_policy,
        enforce_run_boundary,
        harness_identity,
        select_repo_policy,
    )

    try:
        repo_pol = (
            select_repo_policy(repo_policy_path)
            if repo_policy_path is not None
            else discover_repo_policy(workspace)
        )
        if repo_pol is not None:
            enforce_run_boundary(
                repo_pol,
                identity=harness_identity(command),
                recorder_mode=recorder_mode,
                evidence_tier=RUNTIME_EVIDENCE_TIER,
            )
    except PaaError as exc:
        console.print(
            f"[red]record refused:[/red] {rich.markup.escape(exc.message)}"
        )
        # The policy refusals collect every reason in one pass; the door
        # prints them all — an operator fixes the file (or the run's flags)
        # once, not once per retry.
        for reason in exc.details.get("reasons") or []:
            console.print(f"[red]-[/red] {rich.markup.escape(str(reason))}")
        raise typer.Exit(2) from None

    async def _run() -> RecordOutcome:
        from paa.sandbox import ProcessSandboxRefused

        settings = get_settings()
        try:
            # ``--unattended`` is the explicit entry-point opt-out the plan
            # review demands (F-007): CI and automation declare it; an
            # interactive run never passes it and keeps the warning.
            sandbox = await get_sandbox(
                settings.sandbox,
                unattended=unattended,
                allow_process_sandbox=settings.allow_process_sandbox,
            )
        except ProcessSandboxRefused as exc:
            raise PaaError(str(exc)) from exc
        core = RecorderCore(sandbox, home=settings.home)
        argv = list(command)
        # Only a host process can run a host path; inside a container the
        # name has to resolve against the image.
        if sandbox.isolation_level is IsolationLevel.PROCESS:
            argv = _resolve_harness(argv, workspace.resolve())
        return await core.record(
            argv,
            workspace=workspace.resolve(),
            timeout_s=float(timeout_s),
            memory_mb=memory_mb,
            transcript_cap_kb=transcript_cap_kb,
            policy=PolicySpec(
                mode=recorder_mode,
                allow=tuple(allow or []),
                deny=tuple(deny or []),
                ask=tuple(ask or []),
                profile=profile_obj.value if profile_obj is not None else None,
                tool_call_limit=tool_call_limit,
                # The spend ceiling rides the run's own price basis, stamped
                # from the operator's PAA_COST__* settings at spawn time —
                # the proxy re-derives the estimate from the summary, never
                # from config that may have changed since.
                cost_ceiling_usd=cost_ceiling_usd,
                cost_prompt_usd_per_mtok=settings.cost.prompt_usd_per_mtok,
                cost_completion_usd_per_mtok=settings.cost.completion_usd_per_mtok,
                accept_mode=accept_mode_value,
            ),
            child_env=child_env,
            goal=goal,
            repo_policy=repo_pol,
            attest=not no_attest,
            # ``--json`` is a machine door: the relayed harness output
            # would corrupt the payload, and the artifacts carry the
            # full transcript either way.
            quiet=quiet or as_json,
        )

    try:
        outcome = asyncio.run(_run())
    except PaaError as exc:
        console.print(f"[red]record refused:[/red] {rich.markup.escape(exc.message)}")
        raise typer.Exit(2) from exc

    if as_json:
        console.print_json(
            json.dumps(
                {
                    "run_id": outcome.run_id,
                    "run_dir": str(outcome.run_dir),
                    "state": outcome.state,
                    "exit_code": outcome.result.exit_code,
                    "events": outcome.record.counts,
                    "observe_bundle": str(outcome.observe_bundle_path),
                    "attest_bundle": (
                        str(outcome.attest_bundle_dir)
                        if outcome.attest_bundle_dir
                        else None
                    ),
                    "attest_error": outcome.attest_error,
                }
            )
        )
    else:
        colour = "green" if outcome.state == "clean_exit" else "yellow"
        console.print(
            f"[{colour}]{outcome.state}[/{colour}] "
            f"exit={outcome.result.exit_code} "
            f"{outcome.result.duration_ms:.0f} ms"
        )
        # The §6.2 run-summary block replaces the dim path lines: the
        # eleven items, in the spec's order, each a named fact or a named
        # absence over "whatever exists" — the run id, the capture tier,
        # the changes, the trust statement. The builder owns the I/O (it
        # loads the observe bundle from the outcome, naming the absence
        # when the file is missing or hostile); the renderer is pure
        # text, printed markup=False so a hostile value in the record
        # never speaks rich's markup language.
        from paa.report import from_record_outcome, render_text

        console.print(render_text(from_record_outcome(outcome)), markup=False)
        if outcome.state != "clean_exit":
            from paa.report.failure import failure_tail

            for line in failure_tail(outcome.observe_bundle_path or ""):
                console.print(line, markup=False, highlight=False)

    if outcome.state != "clean_exit":
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# proxy — the MCP door
# ---------------------------------------------------------------------------


@record_app.command("proxy")
def record_proxy(
    run_dir: Path = typer.Option(
        ..., "--run-dir", help="The recorded run's directory (its record.json)."
    ),
    unattended: bool = typer.Option(
        False,
        "--unattended",
        help="Declare this proxy unattended (CI/automation): refuse the "
        "silent advisory-containment degrade instead of warning (P2-1). "
        "Override with PAA_ALLOW_PROCESS_SANDBOX=1.",
    ),
) -> None:
    """Serve the run's mediated toolset over MCP stdio (the harness spawns this)."""
    from paa.config import get_settings
    from paa.core.errors import PaaError
    from paa.recorder.proxy import RecordProxy
    from paa.sandbox import ProcessSandboxRefused, get_sandbox

    async def _serve() -> None:
        settings = get_settings()
        try:
            sandbox = await get_sandbox(
                settings.sandbox,
                unattended=unattended,
                allow_process_sandbox=settings.allow_process_sandbox,
            )
        except ProcessSandboxRefused as exc:
            raise PaaError(str(exc)) from exc
        proxy = RecordProxy(run_dir, sandbox)
        reader = await _stdin_reader()
        await proxy.serve(reader, _StdoutSink())

    try:
        asyncio.run(_serve())
    except PaaError as exc:
        print(f"paa record proxy: {exc.message}", file=sys.stderr)
        raise typer.Exit(2) from exc
    except SystemExit:
        raise
    except Exception as exc:  # a proxy that dies says why, on stderr
        print(f"paa record proxy: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise typer.Exit(1) from exc


# ---------------------------------------------------------------------------
# verify — the reviewer's door over the chain
# ---------------------------------------------------------------------------


@record_app.command("verify")
def record_verify(
    run_dir: Path = typer.Argument(..., help="The recorded run's directory."),
    as_json: bool = typer.Option(False, "--json", help="Print the verdict as JSON."),
) -> None:
    """Verify a flight record: schema, sequence, every chain link, the summary."""

    from paa.core.errors import PaaError
    from paa.recorder.record import verify_record

    try:
        verdict = verify_record(run_dir)
    except (PaaError, OSError, UnicodeDecodeError, ValueError) as exc:
        # The verifier's whole purpose is an honest verdict on a damaged or
        # tampered record — and a summary whose bytes cannot even be decoded
        # is damaged in exactly the class this door exists to judge.
        # ``read_summary`` catches OSError/JSONDecodeError, but a non-UTF-8
        # record.json raises UnicodeDecodeError (a ValueError) past both it
        # and the command. A traceback is not a verdict: report the failure
        # as this command's own output instead, and exit 2 — the "could not
        # judge" code, distinct from a judged-and-failed record's exit 1.
        detail = f"{type(exc).__name__}: {exc}"
        if as_json:
            console.print_json(
                json.dumps(
                    {
                        "run_dir": str(run_dir),
                        "ok": False,
                        "phase": "unknown",
                        "events": 0,
                        "chain_root": None,
                        "histogram": {},
                        "problems": [f"record unreadable ({detail})"],
                    }
                )
            )
        else:
            console.print("  [red]FAILED[/red]  summary (unreadable)")
            console.print(f"[red]-[/red] record unreadable ({detail})")
        raise typer.Exit(2) from exc

    if as_json:
        console.print_json(
            json.dumps(
                {
                    "run_dir": str(verdict.run_dir),
                    "ok": verdict.ok,
                    "phase": verdict.phase,
                    "events": verdict.events,
                    "chain_root": verdict.chain_root,
                    "histogram": verdict.histogram,
                    "problems": list(verdict.problems),
                }
            )
        )
    else:
        checks = [
            ("schema", verdict.schema_ok),
            ("sequence", verdict.seq_ok),
            ("chain", verdict.chain_ok),
            ("summary", verdict.summary_ok),
            ("torn tail", not verdict.torn_tail),
            ("finalised", verdict.phase == "final"),
        ]
        for label, ok in checks:
            mark = "[green]ok[/green]" if ok else "[red]FAILED[/red]"
            console.print(f"  {mark}  {label}")
        console.print(
            f"\n{verdict.events} events, chain root "
            f"{(verdict.chain_root or '—')[:16]}…, phase {verdict.phase}"
        )
        for problem in verdict.problems:
            console.print(f"[red]-[/red] {problem}")
    if not verdict.ok:
        raise typer.Exit(1)
