"""``paa acp`` — the ACP fronts (SPEC 2 §6, C7.6).

Two commands, one wire vocabulary (:mod:`paa.acp.protocol`), one framing kit
(:mod:`paa.mcp.protocol`):

* ``paa acp serve`` — the **T1** front: a stdio Agent Client Protocol
  server over PAA's chat loop, spawned by an editor (Zed is the reference
  ACP client). Initialize, ``session/new`` bound to the editor's cwd,
  streamed ``session/update`` chunks, working cancel, a scoped
  ``fs/read_text_file``.
* ``paa acp client -- <agent-cmd>`` — the **T2** front: spawn an external
  ACP agent behind a :class:`~paa.sandbox.base.SandboxSession`, drive one
  turn with streamed updates, and mediate — the agent's permission asks are
  decided by the deterministic tool policy (an ``ask`` resolves to a
  recorded ``denied_unattended``), its file reads are served from the
  workspace jail, everything mediated lands in the ledger.

Both commands write protocol frames to stdout and nothing else when they are
speaking a protocol (``serve``); the client renders a human-readable
transcript, because its stdout is a *display*, not a wire.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import rich.markup
import typer
from rich.console import Console

if TYPE_CHECKING:
    from paa.chat.extensions import ChatExtensionSurface
    from paa.runtime import Runtime

console = Console()

app = typer.Typer(
    name="acp",
    help="Agent Client Protocol v1: serve PAA to editors, or mediate an external agent.",
    no_args_is_help=True,
)

#: The policy modes the client front accepts (the recorder's own set — one
#: vocabulary for every mediated surface).
_POLICY_MODES = ("ask", "accept_edits", "plan", "bypass")


class _StdoutSink:
    """The :class:`paa.mcp.protocol.FrameSink` for real stdio.

    Writes through ``sys.stdout.buffer`` — the raw byte stream — so
    text-mode translation can never rewrite a frame. The same discipline
    ``paa mcp serve`` and ``paa record proxy`` state for their own writes.
    """

    def __init__(self) -> None:
        self._buffer = sys.stdout.buffer

    def write(self, data: bytes) -> None:
        self._buffer.write(data)

    async def drain(self) -> None:
        self._buffer.flush()


async def _stdin_reader() -> tuple[asyncio.StreamReader, asyncio.ReadTransport]:
    """Return stdin's stream reader and its transport for explicit teardown."""
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader()
    protocol = asyncio.StreamReaderProtocol(reader)
    # An eager fileno check: a stdin that is not a real file descriptor (a
    # test harness's stand-in most often) cannot be wrapped by any event
    # loop, and the proactor's failure to wrap one is asynchronous - the
    # transport never delivers EOF and the session waits forever. Refuse
    # here, where every platform behaves the same, instead of hanging
    # there: a server that cannot hear its client must refuse to start.
    try:
        sys.stdin.fileno()
    except (AttributeError, OSError, ValueError) as exc:
        raise SystemExit(
            "paa acp serve must be spawned with a pipe on stdin; see your "
            "editor's ACP agent configuration."
        ) from exc
    try:
        transport, _ = await loop.connect_read_pipe(lambda: protocol, sys.stdin)
    except (NotImplementedError, ValueError) as exc:
        raise SystemExit(
            "paa acp serve must be spawned with a pipe on stdin; see your "
            "editor's ACP agent configuration."
        ) from exc
    return reader, transport


@app.command("serve")
def serve(
    unattended: bool = typer.Option(
        False,
        "--unattended",
        help="Declare this serve unattended (CI/automation): refuse the "
        "silent advisory-containment degrade instead of warning (P2-1). "
        "An editor-spawned server has nobody watching the sandbox it gets; "
        "the refusal is the point. Override with PAA_ALLOW_PROCESS_SANDBOX=1.",
    ),
) -> None:
    """Serve PAA's chat loop over stdio as an ACP agent (JSON-RPC 2.0, NDJSON).

    Chat-only, no workspace tools: session cwd jails fs/read_text_file reads,
    but prompt turns do not wire coder file-write, shell, or git tools.
    """
    from paa.acp.server import ACPServer
    from paa.chat.service import ChatService
    from paa.runtime import Runtime
    from paa.sandbox import ProcessSandboxRefused

    async def _serve() -> None:
        # ``unattended`` propagates into the runtime build (P2-1): the
        # sandbox is acquired inside ``Runtime.build``, and an unattended
        # boot refuses the advisory-containment degrade there — the exact
        # spot the subprocess backend used to be selected with only a
        # warning.
        runtime = await Runtime.build(unattended=unattended)
        try:
            server = ACPServer(
                chat=ChatService.from_runtime(
                    runtime, extensions=_extension_surface(runtime)
                )
            )
            reader, stdin_transport = await _stdin_reader()
            try:
                await server.serve(reader, _StdoutSink())
            finally:
                stdin_transport.close()
        finally:
            await runtime.close()

    try:
        asyncio.run(_serve())
    except ProcessSandboxRefused as exc:
        # stdout is the protocol wire (this module's own rule): the refusal
        # goes to stderr and exits 2, the named-refusal code the record
        # door holds. The PROCESS_SANDBOX_UNATTENDED token prefixes the
        # backend/hatch message so every door's refusal greps the same.
        print(
            f"paa acp serve refused: PROCESS_SANDBOX_UNATTENDED — {exc}",
            file=sys.stderr,
        )
        raise typer.Exit(2) from exc


def _extension_surface(runtime: Runtime) -> ChatExtensionSurface | None:
    """The extension surface the ACP-served chat carries (C8.4).

    An editor's session is a chat session like any other host's, so it
    sees the same capability catalogue a ``paa chat`` turn would:
    installed skills and MCP-tool rows, policy-filtered, dispatchable
    through the ``@use-skill`` convention. The surface is the one
    ``paa skills`` constructs over the same live runtime — same ledger,
    same db, same sandbox, same journal — with the one operator decision
    this front cannot make itself settled conservatively:
    ``allow_unverified=False``, because the ACP door is a *consumer* of
    installed capabilities, not an installer — installing through an
    editor session would be the signature gate's opt-in made by somebody
    other than the operator, so the front does not offer it. Installs
    happen through ``paa skills install``; the editor sees what that
    installed, and nothing more.

    The runtime's own policy still governs every dispatch: a capability
    the mode would refuse never reaches the prompt, and a directive for
    one that slipped past a mid-turn mode change is refused at the USA's
    gate and journalled ``TOOL_CALL_DENIED``.
    """
    from paa.cli.skills import _surface

    return _surface(runtime, allow_unverified=False)


_PROVIDER_ENV_ALLOWLIST = frozenset(
    {
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "OPENROUTER_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "MISTRAL_API_KEY",
        "GROQ_API_KEY",
        "DEEPSEEK_API_KEY",
        "XAI_API_KEY",
        "TOGETHER_API_KEY",
        "FIREWORKS_API_KEY",
        "PERPLEXITY_API_KEY",
    }
)


def _provider_environment(names: list[str] | None) -> dict[str, str]:
    """Forward only explicitly named provider credentials to an ACP child."""
    import os

    requested = list(dict.fromkeys(names or []))
    unsupported = sorted(set(requested) - _PROVIDER_ENV_ALLOWLIST)
    if unsupported:
        raise ValueError(
            "only allowlisted provider credential names may be forwarded: "
            + ", ".join(unsupported)
        )
    missing = [name for name in requested if not os.environ.get(name)]
    if missing:
        raise ValueError(
            "requested provider credentials are not set in the environment: "
            + ", ".join(missing)
        )
    return {name: os.environ[name] for name in requested}


@app.command("client")
def client(
    agent_command: list[str] = typer.Argument(
        ..., help="The external ACP agent argv, after '--'."
    ),
    workspace: Path = typer.Option(
        Path.cwd(),
        "--workspace",
        help="The agent's workspace jail: its cwd, and the root its file reads are scoped to.",
    ),
    prompt: str = typer.Option(
        ..., "--prompt", help="The one prompt turn to drive (v1: one turn per run)."
    ),
    session_id: str = typer.Option(
        "",
        "--session-id",
        help="Resume a prior agent session by the id a previous run printed "
        "(session/load) instead of creating a new one; the id is printed after "
        "every run so a later run can continue the agent's thread.",
    ),
    timeout_s: float = typer.Option(
        120.0, "--timeout", help="Budget on the prompt turn, seconds."
    ),
    mode: str = typer.Option(
        "ask",
        "--mode",
        help="Policy mode for mediated tool calls: ask, accept_edits, plan, bypass.",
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
    pass_env: list[str] = typer.Option(
        None,
        "--pass-env",
        help="Forward an explicitly named provider credential (allowlisted; repeatable).",
    ),
    unattended: bool = typer.Option(
        False,
        "--unattended",
        help="Declare this client unattended (CI/automation): refuse the "
        "silent advisory-containment degrade instead of warning (P2-1). "
        "Override with PAA_ALLOW_PROCESS_SANDBOX=1.",
    ),
) -> None:
    """Drive one mediated prompt turn through an external ACP agent (the T2 front).

    The agent's session id is printed after the turn (``session id: ...``):
    pass it back with ``--session-id`` to resume that agent session instead
    of starting a fresh one — the one-door form of #416's multi-turn resume.
    """
    from paa.acp.client import AcpClient, handshake_timeout_for
    from paa.coder.permissions import PermissionMode, ToolPermissionPolicy
    from paa.config import get_settings
    from paa.core.errors import PaaError
    from paa.runtime import Runtime
    from paa.sandbox import ProcessSandboxRefused, get_sandbox

    if not agent_command:
        console.print("[red]no agent command: paa acp client -- <agent-cmd>[/red]")
        raise typer.Exit(2)
    if mode not in _POLICY_MODES:
        console.print(f"[red]--mode must be one of {_POLICY_MODES}, got {mode!r}[/red]")
        raise typer.Exit(2)
    # The same trim the pipeline gives its ``session_id`` param: the id is
    # pasted back from this command's own output and a terminal selection can
    # carry the surrounding whitespace, which no agent will answer to.
    session_id = session_id.strip()
    policy = ToolPermissionPolicy(
        mode=PermissionMode(mode),
        allow=list(allow or []),
        deny=list(deny or []),
        ask=list(ask or []),
    )
    try:
        child_env = _provider_environment(pass_env)
    except ValueError as exc:
        console.print(f"[red]acp client refused:[/red] {exc}")
        raise typer.Exit(2) from exc
    # The budget is validated at the door, before a sandbox, a runtime or an
    # agent exists: the handshakes derive their own clock from it (#420), and
    # a non-positive or non-finite ``--timeout`` must refuse here, in the
    # door's own vocabulary — not surface as a ValueError after the agent
    # has already spawned, outside every except clause below.
    try:
        handshake_timeout = handshake_timeout_for(timeout_s)
    except ValueError as exc:
        console.print(f"[red]acp client refused:[/red] {exc}")
        raise typer.Exit(2) from exc

    async def _run() -> tuple[str, str]:
        settings = get_settings()
        # P2-1 at this door: the ``--unattended`` declaration reaches the
        # factory, which refuses the advisory-containment degrade instead of
        # warning — the exact spot the subprocess backend was selected with
        # only a warning.
        sandbox = await get_sandbox(
            settings.sandbox,
            unattended=unattended,
            allow_process_sandbox=settings.allow_process_sandbox,
        )
        # The runtime is built for the ledger the mediation journals into —
        # an unjournalled boundary is the thing this front exists to prevent.
        runtime = await Runtime.build()
        try:
            acp = AcpClient(agent_command, policy=policy, ledger=runtime.ledger)
            try:
                await acp.start(sandbox, workspace=workspace.resolve(), env=child_env)

                async def render(update: dict[str, Any]) -> None:
                    _render_update(console, update)

                await acp.initialize(timeout_seconds=handshake_timeout)
                if session_id:
                    loaded = await acp.load_session(session_id, timeout_seconds=handshake_timeout)
                else:
                    loaded = await acp.new_session(timeout_seconds=handshake_timeout)
                stop = await acp.prompt(
                    loaded, prompt, on_update=render, timeout_seconds=timeout_s
                )
                return stop, loaded
            finally:
                # Unconditional teardown: a timeout or a failed turn must
                # not orphan the agent tree. close() is idempotent and safe
                # even if start() failed (session is None).
                await acp.close()
        finally:
            await runtime.close()

    try:
        stop, live_session_id = asyncio.run(_run())
    except ProcessSandboxRefused as exc:
        console.print(
            f"[red]acp client refused: PROCESS_SANDBOX_UNATTENDED[/red] {exc}"
        )
        raise typer.Exit(2) from exc
    except (PaaError, ConnectionError, TimeoutError, RuntimeError) as exc:
        console.print(f"[red]acp client failed:[/red] {rich.markup.escape(str(exc))}")
        hint = _duplex_hint(exc)
        if hint:
            console.print(hint, markup=False, highlight=False)
        raise typer.Exit(1) from exc
    colour = "green" if stop == "end_turn" else "yellow"
    # ``stop`` is the agent's ``stopReason`` byte for byte — the client returns
    # whatever string the agent sent — so it is escaped like every other
    # agent-controlled value this door prints (_render_update's rule).
    console.print(f"[{colour}]stop reason: {rich.markup.escape(stop) or 'none'}[/{colour}]")
    # The id is the resume handle: a later ``--session-id`` run continues
    # this agent session (session/load) instead of re-priming a new one.
    console.print(f"[dim]session id: {rich.markup.escape(live_session_id)}[/dim]")


@app.command("opencode")
def opencode(
    prompt: str = typer.Option(..., "--prompt", help="The one prompt turn to drive."),
    workspace: Path = typer.Option(
        Path.cwd(),
        "--workspace",
        help="Workspace jail used by the OpenCode ACP session.",
    ),
    timeout_s: float = typer.Option(120.0, "--timeout", help="Budget on the prompt turn, seconds."),
    mode: str = typer.Option(
        "ask",
        "--mode",
        help="Policy mode for mediated tool calls: ask, accept_edits, plan, bypass.",
    ),
    allow: list[str] = typer.Option(None, "--allow", help="Pre-allow rule, repeatable."),
    deny: list[str] = typer.Option(None, "--deny", help="Deny rule; deny always wins."),
    ask: list[str] = typer.Option(
        None, "--ask", help="Force-ask rule; unattended asks are refused."
    ),
    pass_env: list[str] = typer.Option(
        None,
        "--pass-env",
        help="Explicit provider credential to forward (for example OPENROUTER_API_KEY).",
    ),
    unattended: bool = typer.Option(
        False,
        "--unattended",
        help="Refuse if the selected sandbox degrades to advisory process containment.",
    ),
    session_id: str = typer.Option(
        "",
        "--session-id",
        help="Resume an existing ACP session via session/load instead of starting a new one.",
    ),
) -> None:
    """Drive the verified OpenCode ACP server through PAA's T2 mediator.

    This is distinct from the existing one-shot `opencode run` harness
    binding. Provider credentials are forwarded only when their environment
    variable names are explicitly selected from PAA's fixed allowlist.

    The door is pinned to the thread harness registry's verified OpenCode
    build, currently >=1.19.6,<3.0.0 — the pin moves only after ADR-0060 §5's
    per-installed-version re-verification, so other installed versions are
    refused by name with the install-the-verified-build remedy. The
    verified build of record installs as `npm i -g opencode-ai@1.19.6`
    (the ambient campaign's G1 channel).
    """
    from paa.acp.opencode import resolve_opencode_acp_command
    from paa.core.errors import PaaError

    try:
        command = resolve_opencode_acp_command()
    except PaaError as exc:
        # The refusal carries no raw banner anywhere (#290): its message
        # quotes only the parser's digits-and-dots token, the registry's
        # range and fixed prose, and its details report the banner's
        # length — bracket-free by construction, the same reason the
        # harness gate's version refusals may be printed unescaped.
        console.print(f"[red]opencode ACP refused:[/red] {exc}")
        raise typer.Exit(2) from exc

    client(
        agent_command=list(command),
        workspace=workspace,
        prompt=prompt,
        timeout_s=timeout_s,
        mode=mode,
        allow=allow,
        deny=deny,
        ask=ask,
        pass_env=pass_env,
        unattended=unattended,
        session_id=session_id,
    )


def _duplex_hint(exc: Exception) -> str | None:
    """The workaround for a backend that cannot hold an ACP session open.

    The switch is left to the operator on purpose: falling back by itself
    would trade a container for advisory process containment unasked.
    """
    from paa.core.errors import PaaError

    if not (isinstance(exc, PaaError) and exc.details.get("duplex_unsupported")):
        return None
    return (
        "ACP needs a two-way session, which this sandbox backend cannot provide. "
        "To run it with the subprocess backend, set PAA_SANDBOX__BACKEND=subprocess "
        "and run the command again. That is weaker, advisory containment (no "
        "container), and --unattended refuses it."
    )


def _render_update(out: Console, update: dict[str, Any]) -> None:
    """One streamed ``session/update`` payload, rendered for a human.

    The mediation's journal is the ledger's business; this rendering is the
    operator's live view — message chunks inline, tool calls as titled
    rows, anything else as a dim one-liner (v1 emits message chunks only,
    but an agent's future variants must not render as silence).
    """
    inner = update.get("update")
    if not isinstance(inner, dict):
        return
    kind = inner.get("sessionUpdate")
    if kind == "agent_message_chunk":
        content = inner.get("content") or {}
        text = content.get("text") if isinstance(content, dict) else None
        if isinstance(text, str) and text:
            out.print(text, end="", markup=False, highlight=False)
            # Only a trailing space needs the flush: rich already emits the
            # chunk's own trailing newline even with ``end=""``, so breaking
            # on "\n" too double-spaced every prose chunk.
            if text.endswith(" "):
                out.print()
        return
    if kind in ("tool_call", "tool_call_update"):
        title = inner.get("title") or inner.get("toolCallId") or kind
        status = inner.get("status")
        # title/status/kind are agent-controlled bytes: escaped before they
        # are interpolated into markup, so a bracketed title renders verbatim
        # and a ``[/x]``-shaped one cannot turn the row into a MarkupError —
        # which the update sink would swallow as silence.
        title = rich.markup.escape(str(title))
        suffix = (
            f" [dim]({rich.markup.escape(str(status))})[/dim]" if status else ""
        )
        out.print(f"[cyan]tool:[/cyan] {title}{suffix}", markup=True)
        return
    out.print(f"[dim]{rich.markup.escape(str(kind))}[/dim]", markup=True)
