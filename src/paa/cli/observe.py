"""``paa observe`` — run any CLI, watch honestly, classify the aftermath (C7.1).

The T1 front door: ``paa observe -- pytest -q`` runs the harness under
the sandbox's one-shot contract and leaves a complete observation
bundle — manifest diff, git's view, transcript, crash classification —
under ``PAA_HOME/observe/<run-id>/bundle.json``, with the run journalled
on its own lineage as ``builtin.observe`` (``resume="none"``,
``evidence_tier="T1"``), traceable with ``paa pipeline trace``.

The exit code is the observed CLI's fate: ``0`` only for a clean exit.
A crashed or failed harness is a *successful observation* with a failed
subject, and the distinction is the whole point of the artifact — so
the command says ``signalled``/``timed_out``/… on the console and exits
``1``, never pretending the harness succeeded.

``paa pipeline run builtin.observe`` is the same run through the
registry's front door: :func:`run_observe_pipeline` is the shared
driver, so both doors journal identically and leave the same bundle.
"""

from __future__ import annotations

import asyncio
import shlex
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

import typer
from rich.console import Console

from paa.sandbox.base import RESERVED_CHILD_ENV

if TYPE_CHECKING:
    from paa.pipelines.base import PipelineResult
    from paa.report.model import RunReport

console = Console()

#: The child environment is built from scratch by the sandbox, with a
#: deliberately short PATH and no host toolchain. An ``--env`` value may
#: add ordinary variables, but it must never be able to put a writable
#: directory ahead of that PATH or preload a library into the child.
#:
#: The reserved set itself is promoted to :func:`paa.sandbox.base` (T-006,
#: design record D1-B1) so every allowlist door shares one canonical set;
#: this name stays a private alias, byte-identical object, identical
#: refusal behavior below.
_RESERVED_CHILD_ENV = RESERVED_CHILD_ENV


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


async def run_observe_pipeline(
    command: list[str],
    *,
    workspace: Path,
    timeout_s: int,
    memory_mb: int,
    transcript_cap_kb: int,
    child_env: dict[str, str] | None = None,
    unattended: bool = False,
) -> tuple[uuid.UUID, PipelineResult]:
    """One ``builtin.observe`` run on its own lineage — the shared driver.

    Both doors (``paa observe`` and ``paa pipeline run builtin.observe``)
    come through here so the journal rows, the facade and the bundle are
    identical whichever front door the operator chose. Raises
    :class:`~paa.core.errors.PaaError` when the goal is not a runnable
    command; the caller decides how that prints.

    ``unattended`` (P2-1) reaches the sandbox factory: an unattended
    observe run refuses the advisory-containment degrade instead of
    warning — the exact spot the subprocess backend used to be selected
    with only a warning. The default keeps the interactive door's warning.
    """
    from paa.cli.main import _build_runtime
    from paa.config import get_settings
    from paa.core.types import new_correlation_id
    from paa.observe.pipeline import ObserveFacade, ObservePipeline
    from paa.pipelines.base import PipelineTask
    from paa.pipelines.journal import CallJournal
    from paa.sandbox import get_sandbox

    settings = get_settings()
    sandbox = await get_sandbox(
        settings.sandbox,
        unattended=unattended,
        allow_process_sandbox=settings.allow_process_sandbox,
    )

    rt = await _build_runtime()
    try:
        run_id = new_correlation_id()
        journal = CallJournal(rt.ledger, run_id)
        await journal.run_started(
            ObservePipeline.name,
            ObservePipeline.version,
            run_kind="observe",
            resume="none",
            evidence_tier="T1",
        )
        try:
            facade = ObserveFacade(
                sandbox=sandbox,
                journal=journal,
                workspace=workspace.resolve(),
                bundle_home=settings.home,
                child_env=child_env or None,
            )
            task = PipelineTask(
                correlation_id=run_id,
                session_id=None,
                # The goal is the command line, quoted so an argv word
                # with spaces survives the pipeline's own shlex round
                # trip exactly (``builtin.observe`` splits it back).
                goal=" ".join(shlex.quote(part) for part in command),
                params={
                    "timeout_s": timeout_s,
                    "memory_mb": memory_mb,
                    "transcript_cap_kb": transcript_cap_kb,
                },
            )
            result = await ObservePipeline().run(task, facade)
        except Exception as exc:
            from paa.core.errors import PaaError

            # A foreign exception's text can carry the observed argv (with
            # any secret in it); name its type, never its payload.
            reason = (
                exc.message if isinstance(exc, PaaError) else type(exc).__name__
            )
            await journal.run_failed(reason)
            raise

        await journal.run_completed(
            result.status.value, metrics=dict(result.metrics)
        )
        return run_id, result
    finally:
        await rt.close()


def observe(
    command: list[str] = typer.Argument(
        ..., help="The command to observe, e.g. -- pytest -q."
    ),
    workspace: Path = typer.Option(
        Path("."), "--workspace", "-w", help="The workspace the CLI runs in."
    ),
    timeout_s: int = typer.Option(
        600, "--timeout-s", help="Wall-clock budget for the observed run."
    ),
    memory_mb: int = typer.Option(
        512, "--memory-mb", help="Memory ceiling for the observed child (MB)."
    ),
    transcript_cap_kb: int = typer.Option(
        2048, "--transcript-cap-kb", help="Per-stream transcript cap (KiB)."
    ),
    env: list[str] = typer.Option(
        None, "--env", help="An env var for the child, KEY=VAL (repeatable)."
    ),
    as_json: bool = typer.Option(
        False, "--json", help="Print the bundle's summary as JSON."
    ),
    unattended: bool = typer.Option(
        False,
        "--unattended",
        help="Declare this observation unattended (CI/automation): refuse the "
        "silent advisory-containment degrade instead of warning (P2-1). "
        "Override with PAA_ALLOW_PROCESS_SANDBOX=1.",
    ),
) -> None:
    """Observe one command and classify what it left behind."""

    import json

    from paa.core.errors import PaaError
    from paa.sandbox import ProcessSandboxRefused

    child_env: dict[str, str] = {}
    for item in env or []:
        if "=" not in item:
            console.print(f"[red]--env expects KEY=VAL, got {item!r}[/red]")
            raise typer.Exit(2)
        key, _, val = item.partition("=")
        if not key or key.upper() in _RESERVED_CHILD_ENV:
            console.print(
                f"[red]--env refuses reserved child key {key!r}[/red] — "
                "the sandbox owns PATH, HOME, temp and loader variables"
            )
            raise typer.Exit(2)
        child_env[key] = val

    try:
        run_id, result = _run(
            run_observe_pipeline(
                command,
                workspace=workspace,
                timeout_s=timeout_s,
                memory_mb=memory_mb,
                transcript_cap_kb=transcript_cap_kb,
                child_env=child_env,
                unattended=unattended,
            )
        )
    except ProcessSandboxRefused as exc:
        console.print(f"[red]observe refused: PROCESS_SANDBOX_UNATTENDED[/red] {exc}")
        raise typer.Exit(2) from exc
    except PaaError as exc:
        console.print(f"[red]observe refused:[/red] {exc.message}")
        raise typer.Exit(2) from exc

    if as_json:
        console.print_json(json.dumps(result.metrics))
    else:
        colour = "green" if result.status.value == "completed" else "yellow"
        # #87: the run-level rollup on the state line — `dry-run` when the
        # observed child ran on the dry-run backend, derived from the run's
        # own bundle (the child facts the run just wrote). The same label
        # rides §6.2 item 1 below, so the quick line and the block cannot
        # disagree.
        label = observe_rollup_label(result)
        console.print(
            f"[{colour}]{result.metrics['state']}[/{colour}] "
            f"exit={result.metrics['exit_code']} "
            f"{result.metrics['duration_ms']:.0f} ms"
            f" · {label}"
        )
        # The §6.2 run-summary block (the W3-deferred tail wiring, T-010
        # task 2): the eleven items rendered from what the observe bundle
        # actually carries — each a named fact or a named absence, never a
        # blank or a guessed value, and a hostile or unreadable bundle is a
        # named absence, never a traceback. The builder owns the I/O; the
        # renderer is a pure function of the model. markup=False so a
        # bundle string can never speak rich's markup language. The block
        # renders *above* the pointer lines (T-010 repair, W4-FIX-01): the
        # pinned contract is that the correlation id is the tail's last
        # line, and the pipeline-trace door parses exactly that.
        from paa.report import render_text

        console.print(
            render_text(
                _observe_summary_report(run_id, command, result.metrics, rollup=label)
            ),
            markup=False,
        )
        if result.metrics.get("state") != "clean_exit":
            from paa.report.failure import failure_tail

            for line in failure_tail(str(result.metrics.get("bundle_path") or "")):
                console.print(line, markup=False, highlight=False)
        console.print(f"[dim]bundle: {result.metrics['bundle_path']}[/dim]")
        console.print(f"[dim]correlation: {run_id}[/dim]")
    if result.status.value != "completed":
        raise typer.Exit(1)


def observe_rollup_label(result: PipelineResult) -> str:
    """The observe door's #87 run-level rollup, from the run's own bundle.

    The observe bundle's ``child`` mapping names the backend the observed
    command actually ran on — the one honest source for "this clean exit
    executed nothing": a run on the dry-run backend (a planning-only
    deployment, ``PAA_SANDBOX__BACKEND=dryrun``) returns the canned
    ``exit_code=0`` and reads as ``clean_exit`` all the way up, so the
    label is what stops it reading as real execution. Every other shape
    falls back to the pipeline-word derivation — ``completed`` for a clean
    run, the state word's own failure pass-through otherwise. An unreadable
    or missing bundle cannot prove a dry-run, so it degrades to the
    pipeline word rather than guessing.
    """
    from pathlib import Path as _Path

    from paa.observe.bundle import read_bundle
    from paa.pipelines.base import RUN_ROLLUP_DRY_RUN, rollup_label

    bundle_path = _Path(str(result.metrics.get("bundle_path") or ""))
    if bundle_path.is_file():
        try:
            if read_bundle(bundle_path).child.get("backend") == "dryrun":
                return RUN_ROLLUP_DRY_RUN
        except (OSError, ValueError, KeyError, TypeError, UnicodeError):
            pass  # an unreadable bundle degrades, never raises
    return rollup_label(result.status, result.metrics)


def _observe_summary_report(
    run_id: uuid.UUID,
    command: list[str],
    metrics: dict[str, Any],
    *,
    rollup: str = "",
) -> RunReport:
    """The §6.2 eleven-item model over what this observe run actually left.

    The observe bundle is this very run's own artifact (``live`` provenance
    — nothing here is a signed section; the observe bundle is not an
    attestation). The builder loads it from the path the pipeline reported
    and names the absence when it is missing or hostile; the trusted facts
    this module already holds (the argv, the pipeline metrics) ride even
    when the bundle is unreadable, with the bundle-sourced parts named as
    missing. Nothing is guessed, nothing upgraded: an observe run is T1,
    unmandated, and policy-less, and the items say so.
    """
    import shlex as _shlex
    from datetime import UTC, datetime
    from pathlib import Path as _Path
    from typing import cast

    from paa.observe.bundle import read_bundle
    from paa.report.model import Item, ItemKey, RunReport

    def _fact(value: str) -> Item:
        return Item(value=value, present=True)

    def _absent(reason: str) -> Item:
        return Item(value="", present=False, absence_reason=reason)

    bundle_path = _Path(str(metrics.get("bundle_path") or ""))
    bundle = None
    bundle_state = "absent"
    if bundle_path.is_file():
        try:
            bundle = read_bundle(bundle_path)
            bundle_state = "loaded"
        except (OSError, ValueError, KeyError, TypeError, UnicodeError) as exc:
            bundle_state = f"unreadable ({type(exc).__name__})"

    child = dict(bundle.child) if bundle is not None else {}
    git = bundle.git if bundle is not None else None
    bundle_workspace = bundle.workspace if bundle is not None else ""
    argv = _shlex.join(command)

    # 1. Outcome and run ID — the pipeline's own state, this run's id, and
    #    the #87 rollup label (the run-level status, beside the state word
    #    the door already prints). An empty label — a caller that could not
    #    derive one — appends nothing rather than guessing.
    item1 = _fact(
        f"{metrics.get('state', 'unknown')} · run {run_id}"
        + (f" · {rollup}" if rollup else "")
    )

    # 2. Repository and final commit/diff identity — the bundle's git view,
    #    whose own ``available=False`` honesty field is the rendering.
    if git is not None and git.available:
        item2 = _fact(
            f"workspace {bundle_workspace} · head {git.head_after or 'unknown'} · "
            f"{len(git.commits or ())} commits since before the run"
        )
    elif git is not None:
        item2 = _fact(f"git unavailable ({git.reason or 'no reason given'})")
    else:
        item2 = _absent(f"observe bundle {bundle_state}")

    # 3. Mandate basis and requester assurance — an observe run carries a
    #    command, not a mandate; the absence is the honest answer.
    item3 = _absent("unmandated observe run (a recorded command, not a mandate)")

    # 4. Policy profile/version — the observe door runs no policy engine.
    item4 = _absent("the observe door runs no policy engine")

    # 5. Harness name/version and sandbox backend/level — the argv is this
    #    module's own trusted input; the backend facts are the bundle's.
    if child:
        item5 = _fact(
            f"command {argv} · backend {child.get('backend', 'unknown')} · "
            f"isolation {child.get('isolation_level', 'unknown')}"
        )
    else:
        item5 = _fact(
            f"command {argv} · backend/isolation unknown (observe bundle {bundle_state})"
        )

    # 6. Capture tier and mediation coverage — T1, stated without dressing.
    item6 = _fact(
        f"{metrics.get('evidence_tier', 'T1')} · mediation none (the observer "
        "watches stdout/stderr, the manifest and git; it mediates nothing)"
    )

    # 7. Changes detected — the classifier's counts and git's dirty flag.
    dirty = metrics.get("git_dirty")
    item7 = _fact(
        f"{metrics.get('files_created', 0)} created · "
        f"{metrics.get('files_modified', 0)} modified · "
        f"{metrics.get('files_deleted', 0)} deleted · git dirty: "
        f"{'unknown' if dirty is None else dirty}"
    )

    # 8. Commands/tests and exact exit statuses — one command, no tests.
    item8 = _fact(
        f"{argv} → exit {metrics.get('exit_code', 'unknown')} · "
        "no tests asserted or observed"
    )

    # 9. Approvals and policy denials — nothing in an observe run grants or
    #    denies anything.
    item9 = _absent("no approvals or denials are witnessed by an observe run")

    # 10. Unknown/missing evidence — the bundle's own honesty fields, each
    #     named, bounded so a hostile manifest cannot flood the line.
    unknowns: list[str] = []
    if bundle is None:
        unknowns.append(
            f"observe bundle {bundle_state}: its facts are missing from "
            "items 2, 5, 7 and 10"
        )
    else:
        if bundle.phase != "final":
            unknowns.append(f"bundle phase is {bundle.phase!r}, not final")
        for stream_name, stream in (
            ("stdout", bundle.transcript_stdout),
            ("stderr", bundle.transcript_stderr),
        ):
            if stream is not None and stream.truncated:
                unknowns.append(f"{stream_name} transcript truncated at the cap")
        manifest = bundle.manifest or {}
        if manifest.get("before_incomplete") or manifest.get("after_incomplete"):
            unknowns.append("the manifest walk was incomplete")
        manifest_errors = manifest.get("manifest_errors") or ()
        for error in list(manifest_errors)[:5]:
            unknowns.append(f"manifest error: {error}")
        if len(manifest_errors) > 5:
            unknowns.append(
                f"manifest errors: {len(manifest_errors) - 5} more not shown"
            )
    item10 = _fact("none witnessed") if not unknowns else _fact("; ".join(unknowns))

    # 11. Bundle location, digest and signer/trust status — an observe
    #     bundle is unsigned by construction, and the item says so.
    if bundle is not None:
        item11 = _fact(
            f"{bundle_path} · sha256:{bundle.sha256()[:12]}… · "
            "unsigned T1 observation (not an attestation)"
        )
    else:
        item11 = _fact(f"{bundle_path} · observe bundle {bundle_state}")

    items: dict[str, Item] = {
        "1": item1,
        "2": item2,
        "3": item3,
        "4": item4,
        "5": item5,
        "6": item6,
        "7": item7,
        "8": item8,
        "9": item9,
        "10": item10,
        "11": item11,
    }
    return RunReport(
        generated_at=datetime.now(UTC).isoformat(),
        state=str(metrics.get("state", "")),
        bundle_id=str(run_id),
        exit_code=(
            metrics["exit_code"]
            if isinstance(metrics.get("exit_code"), int)
            else None
        ),
        items=cast(dict[ItemKey, Item], items),
    )
