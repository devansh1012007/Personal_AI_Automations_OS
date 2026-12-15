"""The declared-effects validator — the one shared door both completion doors import.

ADR-0054's effect door attaches an :class:`~paa.effects.spec.EffectSpec` to a
``PIPELINE_CALL_COMPLETED`` row; until P-104 the only producers were host-side
call sites, and a pipeline child that mutated its workspace had no honest way
into the ledger (both completion doors passed ``effect=None``, and the one-shot
adapter dropped every result key it did not know). This module is the
P-104 door's validation half: a child may **declare** what it did to its
workspace; the host validates the declaration fail-closed and **mints** every
effect itself. The child supplies facts, never ids and never owners — the
determinism invariant (``EffectSpec``'s id derives from ``(lineage, seq)``) is
host-owned by construction.

The two doors share this validator so they cannot drift:

* the one-shot adapter (:mod:`paa.pipelines.sandboxed`) extracts an optional
  ``effects`` list from the child's parsed result and plans the mints before
  its single completion row is written;
* the RPC transport (:mod:`paa.pipelines.rpc_host`) serves the additive wire
  method ``ctx.effects.declare`` (ADR-0055 §2: new methods may be added) as a
  journalled call — PROPOSED, then validate, then COMPLETED with the minted
  effect riding that row, so the owner-must-be-call invariant holds trivially
  (the declare call *is* the owner).

Fail-closed, all-or-nothing: any violation — a malformed entry, a path that
cannot be a compensation path, a duplicate, a path that resolves outside the
workspace jail (an in-jail symlink collapsing outside included) — refuses the
WHOLE declare with a named reason and zero effect rows. A partially validated
declare is a silently wrong ledger. The refusal's reason names a *category*
and never echoes the declared path: the declared path rides the effect record
only for an accepted declare (the compensation record's designed content), and
nowhere else — not in a params preview (shape-only, journal.py:163-194), not
in a reason, not in a wire error.

The v1 honesty rules (the brief's, restated):

* ``created`` → :attr:`EffectKind.FILE_WRITE` with a ``remove`` compensation —
  honest, because removing a creation needs no prior bytes;
* ``modified`` → :attr:`EffectKind.IRREVERSIBLE` with no compensation — the
  host holds no prior bytes in v1 (the capture handshake is the listed
  follow-up), and an effect that pretended to a restore it cannot perform is
  the dangerous kind of wrong; ``paa rollback`` reports it with its owner,
  never "fixes" it;
* the declare is only meaningful against a workspace the host actually holds:
  the one-shot adapter refuses declares when it runs on its ephemeral scratch
  directory (an effect jailed to a deleted root can never be compensated
  against any operator-named ``--workspace``).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from paa.core.errors import SandboxError
from paa.effects.spec import (
    _MAX_PATH_CHARS,
    CompensationAction,
    CompensationSpec,
    EffectKind,
    EffectSpec,
)
from paa.pipelines.base import InvalidCallParamsError
from paa.sandbox.base import assert_inside_workspace, resolve_workspace

__all__ = [
    "DECLARE_METHOD",
    "MAX_DECLARE_ENTRIES",
    "DeclaredEffect",
    "DeclaredEffectRefused",
    "PlannedEffect",
    "mint_declared_effect",
    "parse_declared_effects",
    "plan_declared_effects",
    "validate_against_jail",
]

#: The journal method name both doors use for declared-effect rows. The RPC
#: wire says ``ctx.effects.declare`` and journals ``effects_declare`` (the
#: transport strips the ``ctx.`` prefix the way it does for every method); the
#: one-shot adapter journals each declared effect beyond the first on a row of
#: the same name, so one declare vocabulary reads the same in
#: ``paa pipeline trace`` on both doors.
DECLARE_METHOD = "effects_declare"

#: The declared-list bound, checked before any per-entry work. A hostile or
#: runaway child cannot make the door parse an unbounded list; the raw value
#: is already bounded upstream (the sandbox's stdout capture on the one-shot
#: door, the frame ceiling on the wire), so the bound is the door's own cheap
#: refusal, not a memory guard.
MAX_DECLARE_ENTRIES = 64

#: The one-word actions a declaration may carry, mapped to what the host
#: mints. ``created`` is compensable (remove needs no prior bytes);
#: ``modified`` is honest-irreversible in v1 (no prior bytes to restore from).
_DECLARED_ACTIONS: dict[str, tuple[EffectKind, CompensationAction | None]] = {
    "created": (EffectKind.FILE_WRITE, CompensationAction.REMOVE),
    "modified": (EffectKind.IRREVERSIBLE, None),
}

#: The path categories that mean *escape* — a traversal-shaped, absolute or
#: drive-letter path is refused with the jail's own reason, because that is
#: what it is: a claim the workspace jail exists to refuse, detected here at
#: the data level (before any filesystem check) as well as at resolve time.
_ESCAPE_SHAPED = re.compile(r"^[A-Za-z]:")


class DeclaredEffectRefused(InvalidCallParamsError):
    """A declared effect the door refuses — the whole declare goes with it.

    Subclasses :class:`~paa.pipelines.base.InvalidCallParamsError` so the
    frozen wire table stays frozen (-32007, "a capability call's parameters
    failed their schema" — exactly what a refused declaration is) and the
    RPC transport's existing failure path journals the bounded reason and
    answers the named error without a new wire code.

    The message names the reason *category* and never the declared path
    (the no-echo rule): the path rides :attr:`declared_path` for in-process
    diagnostics only — a payload is not diagnostics.
    """

    def __init__(self, reason: str, *, path: str | None = None) -> None:
        super().__init__(f"declared effect refused ({reason})")
        self.reason = reason
        self.declared_path = path


@dataclass(frozen=True, slots=True)
class DeclaredEffect:
    """One validated declaration: a workspace-relative path and its action."""

    path: str
    action: str

    @property
    def kind(self) -> EffectKind:
        return _DECLARED_ACTIONS[self.action][0]

    def to_param(self) -> dict[str, str]:
        """The declare row's param entry (the row stores a shape preview)."""
        return {"path": self.path, "action": self.action}


@dataclass(frozen=True, slots=True)
class PlannedEffect:
    """One planned mint: the row it rides, the declaration, the minted spec."""

    seq: int
    declared: DeclaredEffect
    spec: EffectSpec


def parse_declared_effects(raw: Any) -> tuple[DeclaredEffect, ...]:
    """The declared list as validated data, or a named whole-declare refusal.

    Total over the *presence* question — an absent or ``None`` value reads as
    no declaration (a child that never declares is byte-identical) — and
    fail-closed over everything else: the list shape, the entry bound, each
    entry's strict v1 shape (exactly ``path`` and ``action``; unknown fields
    refuse, because a 1.x host silently interpreting a field it does not know
    could record a wrong effect), the action vocabulary, and the data-level
    path rules (``paa.effects.spec``'s, mirrored: bounded, workspace-relative,
    posix, normalized — a path that could never be compensated honestly is
    refused here rather than discovered at rollback time).
    """
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise DeclaredEffectRefused("declared effects must be a list")
    if len(raw) > MAX_DECLARE_ENTRIES:
        raise DeclaredEffectRefused(
            f"declared effects exceed the {MAX_DECLARE_ENTRIES}-entry bound"
        )
    declared: list[DeclaredEffect] = []
    for entry in raw:
        if (
            not isinstance(entry, dict)
            or set(entry) != {"path", "action"}
            or not isinstance(entry["path"], str)
            or not isinstance(entry["action"], str)
        ):
            raise DeclaredEffectRefused(
                "declared effect entry must carry exactly 'path' and 'action'"
            )
        path = entry["path"]
        if entry["action"] not in _DECLARED_ACTIONS:
            raise DeclaredEffectRefused("declared action must be 'created' or 'modified'")
        _validate_declared_path(path)
        declared.append(DeclaredEffect(path=path, action=entry["action"]))
    return tuple(declared)


def _validate_declared_path(path: str) -> None:
    """The data-level half of the jail, before any filesystem check.

    Mirrors ``paa.effects.spec._validate_relative_path`` (the CompensationSpec
    constructor's own rules) so a minted compensation survives that module's
    invariants by construction; the categories name what the operator needs
    to know, and the escape-shaped classes (traversal, absolute, drive-letter)
    refuse with the jail's reason because that is the claim they violate.
    """
    if not path:
        raise DeclaredEffectRefused("declared path must not be empty", path=path)
    if len(path) > _MAX_PATH_CHARS:
        raise DeclaredEffectRefused(
            f"declared path exceeds {_MAX_PATH_CHARS} chars", path=path
        )
    # The escape-shaped classes come FIRST: a backslash-led path (``\etc/x``)
    # is both non-posix and absolute-on-Windows, and the jail claim it
    # violates is the louder refusal.
    if "\x00" in path:
        raise DeclaredEffectRefused("declared path contains a NUL byte", path=path)
    if path.startswith("/") or path.startswith("\\") or _ESCAPE_SHAPED.match(path):
        raise DeclaredEffectRefused("path escapes the workspace jail", path=path)
    if "\\" in path:
        raise DeclaredEffectRefused(
            "declared path must be posix (no backslashes)", path=path
        )
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise DeclaredEffectRefused("path escapes the workspace jail", path=path)


def validate_against_jail(
    declared: Sequence[DeclaredEffect], workspace: Path | None
) -> None:
    """The filesystem half of the jail, over every entry, before any mint.

    The whole declare refuses (zero partial mints) when the door holds no
    caller-named workspace (the one-shot adapter's ephemeral-scratch
    premise), when the workspace root is missing or not a directory
    (:func:`paa.sandbox.base.resolve_workspace` refuses — the same rule the
    rollback executor will apply against this root later), or when any
    declared path resolves outside the root — an in-workspace symlink
    collapsing outside included, because both sides are fully resolved
    (:func:`paa.sandbox.base.assert_inside_workspace`). A declared path that
    does not (yet) exist passes: v1 validates the claim's *aim*, not its
    history — the false-claim residual is the coarse manifest layer's check.
    Duplicate declared paths refuse too: two remove compensations for one
    file is a silently wrong ledger.
    """
    if workspace is None:
        raise DeclaredEffectRefused(
            "the door holds no caller-named workspace; declared effects "
            "cannot be jailed or compensated against an ephemeral scratch root"
        )
    try:
        root = resolve_workspace(workspace)
    except SandboxError:
        raise DeclaredEffectRefused(
            "the run's workspace root is missing or not a directory"
        ) from None
    seen: set[str] = set()
    for entry in declared:
        if entry.path in seen:
            raise DeclaredEffectRefused("duplicate declared path", path=entry.path)
        seen.add(entry.path)
        try:
            assert_inside_workspace(root / entry.path, root)
        except SandboxError:
            raise DeclaredEffectRefused(
                "path escapes the workspace jail", path=entry.path
            ) from None


def mint_declared_effect(declared: DeclaredEffect, run_id: uuid.UUID, seq: int) -> EffectSpec:
    """The host-minted spec for one validated declaration on one call row.

    ``EffectSpec.for_call`` derives the deterministic id and the owner
    reference, so the child cannot supply either; ``created`` mints a
    compensable ``file_write`` whose remove compensation records no prior
    content (nothing existed to capture), ``modified`` mints an honest
    ``irreversible`` with no compensation (the v1 capture boundary).
    """
    kind, action = _DECLARED_ACTIONS[declared.action]
    compensation = (
        CompensationSpec(action, declared.path) if action is not None else None
    )
    return EffectSpec.for_call(run_id, seq, kind, compensation)


def plan_declared_effects(
    raw: Any,
    *,
    workspace: Path | None,
    run_id: uuid.UUID,
    first_seq: int,
) -> list[PlannedEffect]:
    """Validate the whole declare and mint every effect, or refuse it whole.

    The one-shot door's orchestrator: parse (shape, bound, path rules), jail
    (every entry, before any mint), then mint with deterministic seqs from
    ``first_seq`` — the first effect rides the door's own completion row, the
    rest ride the ``effects_declare`` rows the door journals after it
    (:meth:`paa.pipelines.journal.CallJournal.call_completed` carries one
    effect per row, and the deterministic id admits exactly one effect per
    ``(lineage, seq)``, so a multi-entry declare needs one row per effect).
    Each plan names the row (``seq``) the caller must journal its spec on.
    """
    declared = parse_declared_effects(raw)
    if not declared:
        return []
    validate_against_jail(declared, workspace)
    return [
        PlannedEffect(
            seq=first_seq + index,
            declared=entry,
            spec=mint_declared_effect(entry, run_id, first_seq + index),
        )
        for index, entry in enumerate(declared)
    ]
