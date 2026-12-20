"""The command subagent adapter — a verified binding through the sandbox
boundary (spec §5.2).

One layer above the thread harness registry: a
:class:`~paa.agents.invocation.SubagentAdapter` that launches **only** the
verified thread/harness binding a manifest names — never a free-form shell
command. The argv comes from the binding's own ``command_for`` (the registry
row the operator verified, per ADR-0060 §5), resolved through
:func:`paa.thread.harness.get_binding` with ``require_verified=True``: a
manifest whose ``binding_id`` does not resolve to a VERIFIED row is refused
with the named ``ADAPTER_BINDING_REFUSED`` before any process exists. That
is the whole command surface: the adapter assembles no argv of its own, and
nothing here accepts a command string from a model, a payload or a package.
The delegated task travels the same boundary: the binding's own argv
mechanism delivers it (the vendor rows' trailing prompt slot), and an
invocation with no task content at all is refused with the named
``ADAPTER_TASK_REQUIRED`` before anything spawns — a command child with
nothing to do would exit 0 and the journal would attest a completed
delegation that delegated nothing.

The run itself goes through the existing sandbox boundary — the same one-shot
:class:`~paa.sandbox.base.SandboxSpec` contract
:mod:`paa.thread.engine` runs thread segments under: jailed cwd, explicit
env allowlist, wall clock, memory ceiling, default-deny network. The child
environment is **exactly** ``ctx.env_release`` — forwarded verbatim or not at
all, never widened (the sandbox builds its own reserved bootstrap set around
it; the adapter adds nothing, not even the thread stint's marker
variables — those are thread-scoped facts and this invocation is not a
thread segment).

Evidence is the **T1 observed** floor, stated as such (ADR-0060 §3.3): the
workspace's content manifest (:class:`~paa.validation.workspace.WorkspaceSnapshot`,
the same vocabulary the thread engine's crash truth and the recovery sweep
trust) is captured before the spawn and after the exit, so the run's
worktree drift is two digests PAA computed itself — bytes on disk, not a
witness of every action the harness took. The full **T3 contained** story
(a recorded :class:`~paa.sandbox.base.SandboxSession` under the recorder) is
a v1 deferral: the one-shot ``run`` path this adapter reuses is the thread
engine's plainly-contained story, and claiming T3 for it would be exactly
the tier lie the manifest registry refuses at registration time.

Outcomes map honestly (never invent a completion): exit 0 → ``COMPLETED``;
the sandbox's wall-clock kill → ``TIMEOUT``; any other kill reason or a
non-zero exit → ``FAILED``; a sandbox that cannot even start the process →
``FAILED`` (nothing ran); an unexpected failure whose process fate cannot be
attested → ``OUTCOME_UNKNOWN``. Parent cancellation propagates after the
sandbox's own tree reaping — the backend's run contract reaps an
externally-cancelled child exactly like a timed-out one.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from paa.agents.invocation import (
    InvocationContext,
    InvocationOutcome,
    InvocationResult,
)
from paa.core.errors import PaaError, SandboxError

if TYPE_CHECKING:  # pragma: no cover - import for type checking only
    from paa.sandbox.base import Sandbox, SandboxResult
    from paa.thread.harness import HarnessBinding

__all__ = [
    "ADAPTER_BINDING_REFUSED",
    "ADAPTER_NO_WORKSPACE",
    "ADAPTER_TASK_REQUIRED",
    "ADAPTER_WALL_CLOCK_UNBOUNDED",
    "CommandSubagentAdapter",
]

#: The named adapter refusals — the same vocabulary the ACP adapter raises,
#: so a host (and a journal reader) matches one reason vocabulary across
#: both external adapters.
ADAPTER_BINDING_REFUSED: Final = "ADAPTER_BINDING_REFUSED"
ADAPTER_NO_WORKSPACE: Final = "ADAPTER_NO_WORKSPACE"
ADAPTER_TASK_REQUIRED: Final = "ADAPTER_TASK_REQUIRED"
ADAPTER_WALL_CLOCK_UNBOUNDED: Final = "ADAPTER_WALL_CLOCK_UNBOUNDED"

#: Evidence tiers, weakest first (ADR-0060). This adapter attests T1.
_TIERS: Final = ("T1", "T2", "T3")

#: The cap on the child's captured stdout preview. The digest is over the
#: full captured stdout; the ledger keeps the bounded head, never a
#: transcript.
_MAX_RESULT_CHARS: Final = 4000
_MAX_DETAIL_CHARS: Final = 300

#: The resource envelope the thread engine runs its own segments under
#: (``run_segment``'s defaults) — reused here so a command child is never a
#: wider claim than the thread path it mirrors.
_MEMORY_MB: Final = 512
_CPU_CORES: Final = 0.5


def _default_clock() -> float:
    return time.monotonic()


@dataclass(frozen=True, slots=True)
class CommandSubagentAdapter:
    """Launch a verified thread-harness binding and normalize its outcome.

    Collaborators are injected at construction and read-only: the sandbox
    the child runs contained in (a :class:`~paa.sandbox.base.Sandbox` —
    the one-shot ``run`` contract is the whole surface this adapter uses,
    and the binding's own backend-compatibility check reads the same
    object's declared isolation), and the clock the journal's instants come
    from (an injectable seam — tests step time, they never sleep).
    """

    sandbox: Sandbox
    clock: Callable[[], float] = _default_clock

    async def invoke(self, ctx: InvocationContext) -> InvocationResult:
        """Run the verified binding the host-minted context describes.

        The refusal order is the honesty order: binding first, then the
        delegated task, then workspace, then wall clock — every refusal
        raises before anything spawns, and the caller's finally-block
        releases the reservation the admitted dispatch took.
        """
        binding = self._verified_binding(ctx)
        binding.ensure_backend_can_run(self.sandbox)
        task_prompt = self._task_of(ctx)
        workspace = self._workspace_of(ctx)
        timeout_s = self._wall_clock_of(ctx)
        started_at = self.clock()
        before_digest = await self._workspace_digest(workspace)
        outcome = InvocationOutcome.OUTCOME_UNKNOWN
        exit_state: str | None = None
        stdout = ""
        detail = ""
        spawn_reached = False
        try:
            from paa.sandbox.base import SandboxSpec
            from paa.thread.harness import BindingContext

            argv = binding.command_for(
                BindingContext(
                    workspace=workspace,
                    # The binding context rides the invocation's own
                    # identities: the correlation in the thread slot, the
                    # invocation id in the segment slot — attribution
                    # markers, never a minted thread record. The delegated
                    # task rides the binding's declared argv mechanism: the
                    # binding decides where its brief goes (the vendor
                    # rows' trailing prompt slot); the adapter only
                    # refuses to spawn a contentless child.
                    thread_id=ctx.correlation_id,
                    segment_id=ctx.invocation_id,
                    task_prompt=task_prompt,
                )
            )
            result = await self.sandbox.run(
                SandboxSpec(
                    command=argv,
                    workspace_path=workspace,
                    env=dict(ctx.env_release),
                    timeout_seconds=timeout_s,
                    memory_mb=_MEMORY_MB,
                    cpu_cores=_CPU_CORES,
                    allow_network=False,
                    parent_task_id=ctx.parent_task_id,
                )
            )
            spawn_reached = True
            stdout = result.stdout
            outcome, exit_state, detail = _outcome_of_result(result)
        except asyncio.CancelledError:
            # Parent cancellation: the sandbox's run contract reaps the
            # process tree on the way out (the same reaping a timed-out run
            # gets). Propagate; the host records the CANCELLED fate.
            raise
        except SandboxError as exc:
            # The sandbox could not be established: nothing ran, a
            # deterministic failure — not an unknown fate.
            outcome = InvocationOutcome.FAILED
            exit_state = "spawn_refused"
            detail = _bounded(f"{type(exc).__name__}: {exc}")
        except Exception as exc:
            # Any other failure leaves the child's fate unattested by
            # anything this adapter holds — the process may or may not have
            # started — so the outcome is unknown, never a guessed
            # completion and never a claimed kill.
            outcome = InvocationOutcome.OUTCOME_UNKNOWN
            exit_state = None
            detail = _bounded(
                f"the child's fate could not be attested: {type(exc).__name__}: {exc}"
            )
        ended_at = self.clock()
        after_digest = await self._workspace_digest(workspace)
        if after_digest is None and spawn_reached:
            detail = _bounded(
                (detail + "; " if detail else "")
                + "the post-run workspace digest could not be computed"
            )
        return self._result(
            ctx,
            outcome,
            stdout=stdout,
            exit_state=exit_state,
            started_at=started_at,
            ended_at=ended_at,
            detail=detail,
            before_digest=before_digest,
            after_digest=after_digest,
            bypass_paths=frozenset(ctx.manifest.known_bypass_paths)
            | frozenset(binding.known_bypass_paths),
        )

    # -- the runnable facts --------------------------------------------------

    def _verified_binding(self, ctx: InvocationContext) -> HarnessBinding:
        """The binding the manifest names, refused unless its facts verified.

        The adapter's own launch gate, mirroring the ACP adapter's: an
        unknown or unverified row raises the named refusal before any child
        process exists. This is what makes ``binding_id`` a promise the
        runtime checks instead of a string the payload trusts.
        """
        from paa.thread.harness import get_binding

        binding_id = ctx.manifest.binding_id or ""
        try:
            return get_binding(binding_id, require_verified=True)
        except PaaError as exc:
            raise PaaError(
                "the command manifest's harness binding does not resolve to "
                "a verified row",
                reason=ADAPTER_BINDING_REFUSED,
                manifest_id=ctx.manifest.id,
                binding_id=binding_id,
                original=exc.message,
            ) from exc

    @staticmethod
    def _task_of(ctx: InvocationContext) -> str:
        """The delegated task the child is driven with, or the named refusal.

        A command child with no task content is refused before anything
        spawns: its argv would run the binding's brief with nothing to do,
        exit 0, and the journal would attest a completed delegation that
        delegated nothing — a no-op wearing a completion. Fail closed.
        """
        task_prompt = (ctx.task_prompt or "").strip()
        if not task_prompt:
            raise PaaError(
                "the invocation context carries no task for the command child",
                reason=ADAPTER_TASK_REQUIRED,
                invocation_id=ctx.invocation_id,
                manifest_id=ctx.manifest.id,
            )
        return task_prompt

    def _workspace_of(self, ctx: InvocationContext) -> Path:
        """The jailed workspace the host declared on the context.

        A command child without a declared workspace is refused: a harness
        launched into no directory is not a run this adapter can attest
        anything about.
        """
        from paa.sandbox.base import resolve_workspace

        declared = (ctx.task_context or "").strip()
        if not declared:
            raise PaaError(
                "the invocation context declares no workspace for the external child",
                reason=ADAPTER_NO_WORKSPACE,
                invocation_id=ctx.invocation_id,
                manifest_id=ctx.manifest.id,
            )
        return resolve_workspace(Path(declared))

    @staticmethod
    def _wall_clock_of(ctx: InvocationContext) -> float:
        """The wall-clock bound the host minted, or the named refusal.

        Spec §3.4: PAA enforces wall-clock deadlines. A missing bound is not
        silently read as unlimited authority for an external child.
        """
        if ctx.timeout_s is None or ctx.timeout_s <= 0:
            raise PaaError(
                "an external child requires a wall-clock bound the host did not mint",
                reason=ADAPTER_WALL_CLOCK_UNBOUNDED,
                invocation_id=ctx.invocation_id,
                manifest_id=ctx.manifest.id,
            )
        return float(ctx.timeout_s)

    # -- the evidence ----------------------------------------------------------

    async def _workspace_digest(self, workspace: Path) -> str | None:
        """The workspace's content-manifest digest, or ``None`` when it
        genuinely cannot be computed.

        ``None`` is honest-absent (a capture failure is a gap in the
        guarantee, surfaced in the result's detail), never a placeholder for
        unknown. The capture runs in a thread because it walks the tree.
        """
        from paa.validation.workspace import WorkspaceSnapshot

        def capture() -> str:
            return WorkspaceSnapshot.capture(workspace).manifest_hash

        try:
            return await asyncio.to_thread(capture)
        except OSError:
            return None

    def _result(
        self,
        ctx: InvocationContext,
        outcome: InvocationOutcome,
        *,
        stdout: str,
        exit_state: str | None,
        started_at: float,
        ended_at: float,
        detail: str,
        before_digest: str | None,
        after_digest: str | None,
        bypass_paths: frozenset[str],
    ) -> InvocationResult:
        """The one result shape every exit path returns.

        The evidence tier is the T1 floor this adapter can actually attest —
        observed bytes on disk, bounded output, the sandbox's own exit
        record — capped by the manifest's declared tier. The worktree
        digests are the adapter's own manifests, computed before and after
        the run; a missing digest is honest-absent.
        """
        result_digest = (
            hashlib.sha256(stdout.encode("utf-8")).hexdigest() if stdout else None
        )
        tier = "T1"
        if ctx.manifest.evidence_tier in _TIERS:
            tier = _TIERS[min(_TIERS.index(tier), _TIERS.index(ctx.manifest.evidence_tier))]
        return InvocationResult(
            outcome=outcome,
            evidence_tier_achieved=tier,
            result_digest=result_digest,
            result_text=stdout[:_MAX_RESULT_CHARS],
            transcript_digest=None,
            worktree_before_digest=before_digest,
            worktree_after_digest=after_digest,
            bypass_paths=bypass_paths,
            exit_state=exit_state,
            started_at=started_at,
            ended_at=ended_at,
            detail=detail,
        )


def _outcome_of_result(result: SandboxResult) -> tuple[InvocationOutcome, str | None, str]:
    """Map the sandbox's own record onto the outcome vocabulary.

    The sandbox is total — a killed run still returns a result saying how it
    died — so every fate except a post-spawn adapter surprise is known here.
    """
    exit_code = result.exit_code
    if result.timed_out:
        return (
            InvocationOutcome.TIMEOUT,
            None,
            "the child exceeded its wall clock; the sandbox killed and reaped it",
        )
    if result.killed_reason is not None:
        return (
            InvocationOutcome.FAILED,
            f"killed:{result.killed_reason}",
            "the sandbox killed the child",
        )
    if exit_code == 0:
        return InvocationOutcome.COMPLETED, "exit_0", ""
    return (
        InvocationOutcome.FAILED,
        f"exit_{exit_code}",
        _bounded(f"the child exited {exit_code}"),
    )


def _bounded(text: str) -> str:
    """One bounded line for the ledger-safe detail field."""
    return text[:_MAX_DETAIL_CHARS]
