"""Ledger-driven rollback: compensation as new, separately authorized work.

``paa rollback <scope>`` walks a scope's effect rows **newest-first** and
compensates each one — but the word "rollback" is the command's name, not
its nature. README's Temporal composability rule is explicit: a
compensation is *"a new, separately authorized action"*, never an undo,
never history editing. What that means mechanically here:

* every compensation executes on a **fresh lineage** (a new uuid per
  run), journalled through the same
  :class:`~paa.pipelines.journal.CallJournal` vocabulary every pipeline
  call uses — ``run_started(run_kind="rollback")``, then per effect
  ``call_proposed`` → the file work → ``call_completed`` whose payload
  carries ``compensates: <effect_id>``. Riding the existing vocabulary is
  what buys crash-sweep behaviour for free: a rollback lineage is a
  pipeline-run lineage, the boot sweep already skips it
  (``SKIPPED_PIPELINE_LINEAGE``) and already closes a ``PROPOSED`` row a
  kill left dangling as ``interrupted``;
* the compensated set is **derived from the ledger at every run** (every
  ``PIPELINE_CALL_COMPLETED`` row carrying ``compensates``), never held
  in process state — so a re-run after a crash skips what completed,
  resumes what did not, and cannot double-compensate;
* each executed compensation that mutates a file registers **its own
  effect** (the restore is itself a file write, with its own captured
  prior state), so the ledger's account stays complete: rolling back a
  rollback lineage reverses the rollback, and no file mutation by this
  machinery goes unrecorded — and when the walk's own prior state is
  over the capture cap, the walk's own effect is the honest
  ``irreversible`` marker with the cap reason instead of a failed
  capture: the walk is *new authorized work*, not a posture-required
  mutation, and the effect it settles was honest when minted (its own
  small prior is what gets restored);
* **irreversible effects are reported, not "fixed"** — the report names
  the effect, its owner call, and states plainly that no compensation
  exists. A report that overstates recovery is worse than none.
* a ``restore_snapshot`` compensation (the whole-tree ``workspace_drift``
  undo) is executed **only under a coarse authorization**
  (``coarse=True``, the CLI's ``--coarse`` with ``--yes``): inside this
  same one walk, at its newest-first position among the per-file
  compensations, sharing the exactly-once ``compensates`` oracle — never
  a second walk. A plain walk still reports it ``unreversed``, not
  executed: the whole-tree restore is separately authorized, and a
  coarse restore's *own* effect is the honest ``irreversible`` marker —
  reversing a whole-tree restore is a new coarse action, not a per-file
  compensation this walk could honestly carry.

Determinism is total: no model, no heuristic, no ordering beyond the
seq-descending walk. Failures are per-effect — one compensation failing
does not stop the walk; the failure is recorded (``call_failed``) and
reported, and a re-run retries exactly the effects whose compensation is
not recorded as completed.

Exit contract (the CLI maps it): ``0`` at least one compensation executed
this run; ``1`` nothing to roll back (scope absent, no effects, all
already compensated, every attempt failed, or — on a plain walk — only
``unreversed`` drift remains, its restore needing the coarse
authorization); ``2`` usage (the refusal this module raises as
:class:`RollbackRefused`).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import structlog

from paa.core.errors import PaaError
from paa.effects.files import (
    CaptureCapExceeded,
    apply_compensation,
    apply_snapshot_compensation,
    capture_prior,
    workspace_backup_dir,
)
from paa.effects.registry import EffectRegistry
from paa.effects.spec import CompensationAction, CompensationSpec, EffectKind, EffectSpec
from paa.ledger.events import BlobStoreLike
from paa.ledger.store import LedgerStore
from paa.pipelines.journal import CallJournal

__all__ = [
    "EffectOutcome",
    "RollbackRefused",
    "RollbackReport",
    "rollback_scope",
]

log = structlog.get_logger(__name__)

#: The rollback run's journal identity. A rollback *is* a pipeline-shaped
#: run on the platform's own vocabulary — ``run_kind="rollback"`` is what
#: distinguishes it in the ledger, and the pipeline-lineage boot-sweep
#: exemption is what keeps a rollback lineage from ever being requeued as
#: task work.
_ROLLBACK_PIPELINE = "effects.rollback"
_ROLLBACK_VERSION = "1.0.0"

#: Status vocabulary of one walked effect, as the report carries it.
STATUS_COMPENSATED = "compensated"
STATUS_ALREADY = "already_compensated"
STATUS_IRREVERSIBLE = "irreversible"
STATUS_FAILED = "failed"
#: Recorded-but-not-executed on a plain walk: a ``restore_snapshot``
#: compensation names no file to capture or apply (the invariant table —
#: path is None only there), and the whole-tree restore needs the coarse
#: authorization, so the plain walk reports it and moves on.
STATUS_UNREVERSED = "unreversed"


class RollbackRefused(PaaError):
    """The rollback cannot run honestly; the reason is named."""


@dataclass(frozen=True, slots=True)
class EffectOutcome:
    """One walked effect's fate, as data for the report."""

    effect_id: str
    kind: str
    status: str
    owner_call: str
    detail: str

    def to_json(self) -> dict[str, Any]:
        return {
            "effect_id": self.effect_id,
            "kind": self.kind,
            "status": self.status,
            "owner_call": self.owner_call,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class RollbackReport:
    """What one rollback run did — the doctor rule applied to recovery.

    The report never overstates: an effect recorded as irreversible says
    so; an already-compensated effect says so; a failed compensation says
    it failed. ``newly_compensated`` is the exit contract's basis, and
    ``exit_code`` is derived, not stored, so the two cannot disagree.
    """

    scope: str
    rollback_lineage: str
    entries: list[EffectOutcome] = field(default_factory=list)

    @property
    def newly_compensated(self) -> int:
        return sum(1 for e in self.entries if e.status == STATUS_COMPENSATED)

    @property
    def already_compensated(self) -> int:
        return sum(1 for e in self.entries if e.status == STATUS_ALREADY)

    @property
    def irreversible(self) -> int:
        return sum(1 for e in self.entries if e.status == STATUS_IRREVERSIBLE)

    @property
    def failed(self) -> int:
        return sum(1 for e in self.entries if e.status == STATUS_FAILED)

    @property
    def unreversed(self) -> int:
        return sum(1 for e in self.entries if e.status == STATUS_UNREVERSED)

    @property
    def exit_code(self) -> int:
        """0 iff this run compensated at least one effect; else 1."""
        return 0 if self.newly_compensated > 0 else 1

    def to_json(self) -> dict[str, Any]:
        return {
            "scope": self.scope,
            "rollback_lineage": self.rollback_lineage,
            "summary": {
                "effects": len(self.entries),
                "compensated": self.newly_compensated,
                "already_compensated": self.already_compensated,
                "irreversible": self.irreversible,
                "failed": self.failed,
                # Additive (the plan's summary has always counted it): an
                # executed plain walk can leave drift effects ``unreversed``
                # — the summary must not hide what the entries say.
                "unreversed": self.unreversed,
            },
            "entries": [e.to_json() for e in self.entries],
        }


async def rollback_scope(
    store: LedgerStore,
    scope: uuid.UUID,
    *,
    workspace_root: Path | None = None,
    blob_store: BlobStoreLike | None = None,
    coarse: bool = False,
    paa_home: Path | str | None = None,
) -> RollbackReport:
    """Compensate one scope's uncompensated effects, newest-first.

    The scope is the effect-bearing lineage (in v1, a pipeline run's id —
    ADR-0054 states the task-to-runs resolution boundary). The walk is
    deterministic: effects in seq-descending order, each uncompensated
    one executed as a journalled call on a fresh rollback lineage, the
    compensated set derived from the ledger before the walk begins. A
    compensable effect with no workspace root or no blob store refuses
    up front — a rollback that silently skipped file compensations would
    be the exact overstatement this module refuses to make.

    ``coarse`` authorizes the ``restore_snapshot`` compensations to
    execute **inside this one walk** — at their newest-first position,
    interleaved LIFO with the per-file compensations, sharing the same
    exactly-once ``compensates`` oracle (never a second walk: a coarse
    pass that re-walked the tree would break the LIFO subsumption the
    one-walk order exists to give). A coarse restoration needs the paa
    home (``paa_home`` — where the drift effect's pre-call mirror tree
    lives, :func:`paa.effects.files.workspace_backup_dir`); its own
    effect is the honest ``irreversible`` marker (the whole-tree restore
    carries no per-file compensation — reversing it is a new coarse
    action). Without ``coarse``, a ``restore_snapshot`` effect is
    reported ``unreversed`` exactly as before: the authorization is the
    operator's, never assumed.
    """
    registry = EffectRegistry(store, blob_store=blob_store)
    effects = await registry.effects_for_scope(scope)
    compensated = await registry.compensated_effect_ids()

    pending = [
        e
        for e in effects
        if e.spec.effect_id not in compensated
        and e.spec.kind is not EffectKind.IRREVERSIBLE
        and e.spec.compensation is not None
        # A restore_snapshot compensation is not a per-file one — the
        # plain walk reports it unreversed (no capture, no apply), so it
        # never needs the workspace/blob pair this refusal demands. Under
        # a coarse authorization it joins the pending set: the whole-tree
        # restore executes, jailed to the same root.
        and (
            coarse
            or e.spec.compensation.action is not CompensationAction.RESTORE_SNAPSHOT
        )
    ]
    if pending and (workspace_root is None or blob_store is None):
        raise RollbackRefused(
            "compensable file effects need a workspace (--workspace, the jail's "
            "root) and a blob store (where a restore's prior bytes live)",
            scope=str(scope),
            pending=len(pending),
        )
    if any(
        e.spec.compensation is not None
        and e.spec.compensation.action is CompensationAction.RESTORE_SNAPSHOT
        for e in pending
    ) and paa_home is None:
        raise RollbackRefused(
            "coarse restorations need the paa home (where the pre-call mirror "
            "trees live) — the runtime's settings home, by default",
            scope=str(scope),
        )

    lineage = uuid.uuid4()
    journal = CallJournal(store, lineage, blob_store=blob_store)
    await journal.run_started(
        _ROLLBACK_PIPELINE, _ROLLBACK_VERSION, run_kind="rollback"
    )

    entries: list[EffectOutcome] = []
    seq = 0
    for item in effects:
        spec = item.spec
        owner = f"{spec.owner.lineage}/call:{spec.owner.seq}"
        if spec.effect_id in compensated:
            entries.append(
                EffectOutcome(
                    effect_id=spec.effect_id,
                    kind=spec.kind.value,
                    status=STATUS_ALREADY,
                    owner_call=owner,
                    detail="compensation recorded in the ledger; skipped",
                )
            )
            continue
        if spec.kind is EffectKind.IRREVERSIBLE or spec.compensation is None:
            entries.append(
                EffectOutcome(
                    effect_id=spec.effect_id,
                    kind=spec.kind.value,
                    status=STATUS_IRREVERSIBLE,
                    owner_call=owner,
                    detail=(
                        "no compensation exists for this effect; reported, not fixed"
                    ),
                )
            )
            continue

        comp = spec.compensation
        if comp.action is CompensationAction.RESTORE_SNAPSHOT:
            # The invariant table (spec.py): path is None only for a
            # restore_snapshot — a whole-tree reset makes no per-file
            # claim, so a plain walk has nothing to capture or apply,
            # and executing the restore without the coarse authorization
            # would assume the operator's decision. Reported, like every
            # other effect this walk cannot honestly undo.
            if not coarse:
                entries.append(
                    EffectOutcome(
                        effect_id=spec.effect_id,
                        kind=spec.kind.value,
                        status=STATUS_UNREVERSED,
                        owner_call=owner,
                        detail=(
                            "workspace drift recorded; rerun with --coarse to "
                            "restore the pre-call snapshot"
                        ),
                    )
                )
                continue
            # Coarse-authorized: the snapshot restore joins THIS walk at
            # its newest-first position (interleaved LIFO with the per-file
            # compensations, one exactly-once oracle — never a second
            # walk). Its own effect is the irreversible marker: the
            # whole-tree restore carries no per-file compensation, and
            # reversing it is a new coarse action, not this walk's to
            # promise.
            seq += 1
            await journal.call_proposed(
                seq,
                "effects.compensate",
                {
                    "effect_id": spec.effect_id,
                    "action": comp.action.value,
                    "manifest_hash": comp.manifest_hash,
                },
            )
            if workspace_root is None or blob_store is None or paa_home is None:
                # Unreachable — the pre-walk refusals name this case — but
                # restated so the branch's precondition is local. A dangling
                # PROPOSED row is closed by the boot sweep, like any
                # interrupted call.
                raise RollbackRefused(
                    "a coarse restoration needs a workspace, a blob store and "
                    "the paa home",
                    scope=str(scope),
                )
            try:
                outcome = apply_snapshot_compensation(
                    workspace_root,
                    comp,
                    blob_store,
                    backup_dir=workspace_backup_dir(paa_home, spec.effect_id),
                )
            except (PaaError, OSError, ValueError) as exc:
                coarse_reason = (
                    exc.message if isinstance(exc, PaaError) else type(exc).__name__
                )
                await journal.call_failed(seq, "effects.compensate", coarse_reason)
                entries.append(
                    EffectOutcome(
                        effect_id=spec.effect_id,
                        kind=spec.kind.value,
                        status=STATUS_FAILED,
                        owner_call=owner,
                        detail=f"compensation failed: {coarse_reason}",
                    )
                )
                continue
            own_effect = EffectSpec.for_call(
                lineage, seq, EffectKind.IRREVERSIBLE
            )
            await journal.call_completed(
                seq,
                "effects.compensate",
                outcome.to_result(),
                effect=own_effect,
                compensates=spec.effect_id,
            )
            entries.append(
                EffectOutcome(
                    effect_id=spec.effect_id,
                    kind=spec.kind.value,
                    status=STATUS_COMPENSATED,
                    owner_call=owner,
                    detail=(
                        f"{outcome.outcome} (restore_snapshot — the whole tree; "
                        "the walk's own effect is irreversible)"
                    ),
                )
            )
            continue
        if comp.path is None:
            # Unreachable — the construction invariant table refuses a
            # pathless compensation on every action but restore_snapshot,
            # reported above — restated locally (the same discipline as
            # apply_compensation's own guard) so the per-file leg below
            # meets a named refusal, never a TypeError on None.
            raise RollbackRefused(
                "per-file compensation has no recorded path", scope=str(scope)
            )

        seq += 1
        await journal.call_proposed(
            seq,
            "effects.compensate",
            {
                "effect_id": spec.effect_id,
                "action": comp.action.value,
                "path": comp.path,
                "prior_sha256": comp.prior_sha256,
            },
        )
        if workspace_root is None or blob_store is None:
            # Unreachable — the pre-walk refusal names this case — but
            # restated here so the branch's precondition is local, not
            # three screens up. A dangling PROPOSED row is closed by the
            # boot sweep, like any interrupted call.
            raise RollbackRefused(
                "compensable file effects need a workspace and a blob store",
                scope=str(scope),
            )
        own_comp: CompensationSpec | None = None
        failure_reason: str | None = None
        try:
            # The compensation's own effect: capture the file's current
            # state *before* compensating, so the restore this run is
            # about to perform is itself reversible — the ledger keeps a
            # complete account of every file this machinery touches. The
            # one exception with its own decision is the cap: over it, the
            # walk records its own effect irreversible (below) rather than
            # failing the compensation — every other capture failure
            # (a non-file target, an unreadable prior) still fails the
            # compensation, as it always has.
            own_comp = capture_prior(workspace_root, comp.path, blob_store)
        except CaptureCapExceeded as exc:
            # R-W2-001's walk half: the file's CURRENT state exceeds the
            # capture cap, so the walk's own restore would not be
            # reversible *by capture*. The walk is new authorized work, not
            # a posture-required mutation — and the effect it settles was
            # honest when minted: its own recorded prior (captured under
            # the cap at mint time) is exactly what the compensation below
            # restores. So the compensation proceeds and the walk's OWN
            # effect is the irreversible marker carrying the cap reason —
            # the plan's ``would_compensate`` and the executed walk's
            # ``compensated`` finally agree on the same scope.
            own_comp = None
            own_cap_reason = (
                f"capture cap exceeded ({exc.details.get('size')} > "
                f"{exc.details.get('cap')} bytes); the walk's own prior "
                "state was not captured — the walk's own effect is the "
                "irreversible marker, the compensation it settles is not "
                "failed"
            )
            log.info(
                "effects.rollback_own_capture_irreversible",
                path=comp.path,
                reason=own_cap_reason,
            )
        except (PaaError, OSError, ValueError) as exc:
            failure_reason = (
                exc.message if isinstance(exc, PaaError) else type(exc).__name__
            )
        if failure_reason is None:
            try:
                outcome = apply_compensation(workspace_root, comp, blob_store)
            except (PaaError, OSError, ValueError) as exc:
                failure_reason = (
                    exc.message if isinstance(exc, PaaError) else type(exc).__name__
                )
        if failure_reason is not None:
            await journal.call_failed(seq, "effects.compensate", failure_reason)
            entries.append(
                EffectOutcome(
                    effect_id=spec.effect_id,
                    kind=spec.kind.value,
                    status=STATUS_FAILED,
                    owner_call=owner,
                    detail=f"compensation failed: {failure_reason}",
                )
            )
            continue
        own_effect = (
            EffectSpec.for_call(lineage, seq, EffectKind.FILE_WRITE, own_comp)
            if own_comp is not None
            else EffectSpec.for_call(lineage, seq, EffectKind.IRREVERSIBLE)
        )
        await journal.call_completed(
            seq,
            "effects.compensate",
            outcome.to_result(),
            effect=own_effect,
            compensates=spec.effect_id,
        )
        detail = f"{outcome.outcome} ({comp.action.value} {comp.path})"
        if own_comp is None:
            detail += (
                "; own prior over the capture cap — the walk's own effect "
                "recorded irreversible"
            )
        entries.append(
            EffectOutcome(
                effect_id=spec.effect_id,
                kind=spec.kind.value,
                status=STATUS_COMPENSATED,
                owner_call=owner,
                detail=detail,
            )
        )

    status = (
        "completed" if not any(e.status == STATUS_FAILED for e in entries) else "partial"
    )
    await journal.run_completed(
        status,
        metrics={
            "effects": len(entries),
            "compensated": sum(1 for e in entries if e.status == STATUS_COMPENSATED),
            "already": sum(1 for e in entries if e.status == STATUS_ALREADY),
            "irreversible": sum(1 for e in entries if e.status == STATUS_IRREVERSIBLE),
            "failed": sum(1 for e in entries if e.status == STATUS_FAILED),
        },
    )
    return RollbackReport(scope=str(scope), rollback_lineage=str(lineage), entries=entries)
