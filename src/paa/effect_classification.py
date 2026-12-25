"""The classification registry: every mutating built-in's undo decision, as data.

P-107's problem, stated once: the system had **two axes that never met**.
Mutation *classification* is a set of string globs
(:data:`paa.coder.permissions.DEFAULT_MUTATING_TOOLS`, fnmatch-matched at
policy level, plus the three runtime names in
:data:`paa.coder.agent.MUTATING_RUNTIME_TOOLS`); effect *attachment* is
producer code at each tool. Nothing connected them, so a new mutating tool
was refused in PLAN mode if its name matched a glob — and minted no effect
either way, leaving ``paa rollback`` blind to it. The plan review's F-008
names the honest boundary of any fix; this module is the declarative bridge
the plan's sentence demands: *"enumerate every tool flagged mutating and
assert each attaches an effect or is explicitly classified irreversible."*

This module is a **record, not an enforcement path**: no runtime code
consumes it — the guard test (``tests/conventions/test_tool_effect_guard.py``)
is the consumer, and the coverage matrix in ``docs/modules/effects.md`` is
the reader-facing projection, derived row-for-row from
:data:`TOOL_EFFECT_DECISIONS`. Three rules keep the record honest:

1. **One row per mutating built-in, no more, no less.** The registry covers
   exactly the names the default set classifies mutating — the six glob
   matches (``write_file``/``edit_file``/``apply_patch``/``bash``/
   ``git_stage``/``git_commit``) plus the three runtime-tuple names
   (``submit_task``/``run_task``/``remember_fact``). A read-only tool
   carries no row (nothing to decide), and a row for a read-only name would
   misstate the mutating universe this module is the record of.
2. **The outcome vocabulary is three words and each earns its place.**
   ``effect`` — a producer mints a compensable effect spec before the
   mutation lands (the ledger-before-side-effect point); ``coarse`` — the
   only honest record for a mutation no per-file vocabulary can express
   (shell drift: a whole-tree snapshot, restored only under explicit
   coarse authorization); ``irreversible`` — the mutation is reported, not
   fixed, with the reason named (repo state, ledger lineage, memory
   writes — none of them is a workspace file the file jail could restore).
3. **A ``deferred`` row is a surface, never a tool name.**
   :data:`DEFERRED_CLASSIFICATIONS` records tracked gaps (the facade
   tool-loop door today: the same classified tools mint nothing through
   that path, an owned Wave-2 wiring ticket). Keying a deferred row by a
   tool *name* would buy silence for a mutating tool without a decision —
   the guard refuses exactly that, so ``deferred`` cannot become the
   escape hatch.

Why this module lives at the package top level
----------------------------------------------

The build spec (W0-INV-02 §P-107 Option A) placed the registry in
``paa/coder/`` with the import-direction argument: ``src/paa/effects/``
must never import ``src/paa/coder/`` (a cycle would close the moment
``coder`` imports ``effects`` for the producers). The landed README prose
(and the matrix that follows it) cites the registry at
``src/paa/effect_classification.py`` — the top level of the package — and
that is the location kept here, for a reason the spec's own rule makes
stronger, not weaker: the registry must import **both sides** (the globs
from ``paa.coder.permissions`` + ``paa.coder.agent``, the kinds from
``paa.effects.spec``), so it can live in neither of them — in ``coder/``
it would re-export sibling state under a second name, in ``effects/`` it
would open the forbidden ``effects → coder`` import. A leaf module at the
top of the package imports both directions and is imported by neither:
the dependency graph stays a tree, the hotspot files of the wave
(``permissions.py``, ``agent.py``) are read, never edited, and the wave-1
producers keep their single seam.

The boundary this registry cannot see (F-008, binding)
-------------------------------------------------------

The registry asserts the **default** mutating set over the **built-in**
catalogue only. A host passing ``ToolPermissionPolicy(mutating_tools=...)``
**replaces** the default outright (``permissions.py:242``), so a
custom-set host's mutating universe is invisible here: such a host must
extend this registry or re-assert coverage itself. ``coder/pipeline.py``
states the in-code half of the same honesty for the three runtime names
(its in-place clamp re-adds any of the three a host-minted gate missed);
this docstring and the coverage matrix state the docs half. Nothing short
of policy construction knowing about this module could close that gap —
and that would be an enforcement-path change this SURFACE task explicitly
does not make.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from fnmatch import fnmatch
from types import MappingProxyType
from typing import Final, Literal

from paa.coder.agent import MUTATING_RUNTIME_TOOLS
from paa.coder.permissions import DEFAULT_MUTATING_TOOLS
from paa.effects.spec import EffectKind

__all__ = [
    "DEFERRED_CLASSIFICATIONS",
    "TOOL_EFFECT_DECISIONS",
    "DeferredClassification",
    "EffectDecision",
    "Outcome",
    "unclassified_mutating_tools",
]


#: The closed outcome vocabulary. ``effect``: a producer mints a compensable
#: effect before the mutation (the direct loop's capture seam or the
#: pipeline door's declare validator). ``coarse``: the mutation is recorded
#: as whole-tree drift — honest about scope, restorable only under an
#: explicit coarse authorization. ``irreversible``: reported, not fixed.
Outcome = Literal["effect", "coarse", "irreversible"]


@dataclass(frozen=True)
class EffectDecision:
    """One mutating tool's undo classification: outcome, kind, named reason.

    ``kind`` is the :class:`~paa.effects.spec.EffectKind` the attached effect
    carries — ``None`` when no single kind answers (``apply_patch`` picks the
    hunk's kind per entry: ``file_write`` CREATE, ``file_edit`` MODIFY,
    ``file_delete`` DELETE) or when the decision mints no effect at all (the
    ``irreversible`` rows). ``reason`` names the producer or the named
    irreversibility ground, because a classification without its evidence is
    an opinion — the coverage matrix's rows are these reasons, verified.
    """

    outcome: Outcome
    kind: EffectKind | None
    reason: str

    def __post_init__(self) -> None:
        if not self.reason.strip():
            raise ValueError("an EffectDecision without a reason is an opinion")
        if self.outcome == "irreversible" and self.kind is not None:
            # An irreversible decision mints no effect; carrying a kind
            # would imply a compensable record the tool never attaches.
            raise ValueError(
                f"irreversible decisions mint no effect, kind must be None: {self.kind}"
            )
        if self.outcome == "coarse" and self.kind is not EffectKind.WORKSPACE_DRIFT:
            # "coarse" is the workspace_drift decision's word — a coarse
            # row for any other kind would misname the only coarse surface.
            raise ValueError(
                "coarse is the workspace_drift surface; kind must be WORKSPACE_DRIFT"
            )
        if self.outcome == "effect" and self.kind not in (
            EffectKind.FILE_WRITE,
            EffectKind.FILE_EDIT,
            EffectKind.FILE_DELETE,
            None,
        ):
            # An effect row names the compensable kind its producer mints
            # (None only for the per-hunk case, reason naming the kinds).
            raise ValueError(
                f"effect decisions carry a compensable kind or None: {self.kind}"
            )


def _is_mutating(tool_name: str) -> bool:
    """The default-set classification, spelled once for the whole module.

    A name is mutating-classified when any ``DEFAULT_MUTATING_TOOLS`` glob
    fnmatches it or it is one of ``MUTATING_RUNTIME_TOOLS`` — the exact
    predicate the policy's own ``_is_mutating`` applies at
    ``ToolPermissionPolicy`` construction time. Restated here (not imported
    from the policy, which offers no public seam for it) so the registry
    and the guard read one definition of the mutating universe.
    """
    return any(fnmatch(tool_name, pat) for pat in DEFAULT_MUTATING_TOOLS) or (
        tool_name in MUTATING_RUNTIME_TOOLS
    )


#: The registry: every mutating built-in tool name → its effect decision.
#: Nine rows — the six glob matches plus the three runtime-tuple names —
#: each naming its producer or its irreversibility ground. This map is the
#: single source the guard reads and the coverage matrix is derived from;
#: a future mutating tool with no row here fails CI naming itself.
TOOL_EFFECT_DECISIONS: Final[Mapping[str, EffectDecision]] = MappingProxyType(
    {
        # -- effect-producing: the loop's capture seam mints the v2 kinds ---
        # write_file: plan_file_effect captures the prior bytes (a creation
        # needs none) and mints file_write with remove/restore BEFORE the
        # PROPOSED row — the ledger-before-side-effect point.
        "write_file": EffectDecision(
            outcome="effect",
            kind=EffectKind.FILE_WRITE,
            reason=(
                "the loop's capture seam mints file_write via "
                "plan_file_effect (coder/fs_write_tools.py:197) — prior "
                "bytes to the blob store before PROPOSED, remove for a "
                "creation, digest-verified restore for an overwrite"
            ),
        ),
        # edit_file: an edit cannot mutate anything but an existing regular
        # file, so the prior bytes always exist — file_edit with restore.
        "edit_file": EffectDecision(
            outcome="effect",
            kind=EffectKind.FILE_EDIT,
            reason=(
                "the loop's capture seam mints file_edit via "
                "plan_file_effect (coder/fs_write_tools.py:197) — prior "
                "bytes of the existing regular file to the blob store "
                "before PROPOSED, digest-verified restore"
            ),
        ),
        # apply_patch: kind is per-hunk (CREATE→file_write, MODIFY→file_edit,
        # DELETE→file_delete — DELETE stores bytes AND mode), so no single
        # kind answers; single-file patches only — a multi-file patch
        # mints nothing (one optional effect key cannot carry a spec per
        # touched file; the disclosed D-b boundary).
        "apply_patch": EffectDecision(
            outcome="effect",
            kind=None,
            reason=(
                "the loop's capture seam plans the patch and mints the "
                "hunk's kind — CREATE→file_write / MODIFY→file_edit / "
                "DELETE→file_delete (plan_file_effect, "
                "coder/fs_write_tools.py:265) — single-file patches only; "
                "the multi-file boundary is disclosed, not papered over"
            ),
        ),
        # -- coarse: the only surface no per-file vocabulary can express ---
        # bash: the pre-call manifest pair AND a restorable tree mirror are
        # captured before the shell runs; the settle step confirms the
        # workspace_drift candidate on drift, clears it on a no-drift
        # outcome; plain rollback reports it unreversed, --coarse executes
        # the whole-tree restore_snapshot.
        "bash": EffectDecision(
            outcome="coarse",
            kind=EffectKind.WORKSPACE_DRIFT,
            reason=(
                "T-103: the pre-call manifest pair and restorable mirror "
                "are captured before the shell runs (capture_pre_manifest, "
                "coder/shell_tools.py:361); the loop's settle step confirms "
                "the workspace_drift candidate on drift and clears it on a "
                "no-drift outcome — restore is coarse-only (restore_snapshot "
                "under an explicit --coarse authorization)"
            ),
        ),
        # -- irreversible, reasons named: none is a workspace file the ---
        # -- file jail could restore                                     ---
        # git_stage: the index is repository state outside the workspace
        # jail; the compensable vocabulary carries only workspace-relative
        # file compensations.
        "git_stage": EffectDecision(
            outcome="irreversible",
            kind=None,
            reason=(
                "repo state — the git index lives outside the workspace "
                "jail; the compensation vocabulary is workspace-file-shaped "
                "(coder/git_tools.py:638), reported, not fixed"
            ),
        ),
        # git_commit: commit history is repository state; there is no
        # honest "un-commit" in a system whose ledger never edits history.
        "git_commit": EffectDecision(
            outcome="irreversible",
            kind=None,
            reason=(
                "repo state — commit history lives outside the workspace "
                "jail and the ledger never edits history (the same rule "
                "rollback itself obeys); reported, not fixed"
            ),
        ),
        # submit_task: records task lineage in the ledger; a child's own
        # effects belong to the child's own scope (cancel-not-undo).
        "submit_task": EffectDecision(
            outcome="irreversible",
            kind=None,
            reason=(
                "ledger lineage — submit_task records task lineage "
                "(coder/runtime_tools.py:306); a child's effects belong to "
                "the child's own scope, cancel-not-undo"
            ),
        ),
        # run_task: executes a task whose own effects land on its own
        # lineages; the parent's scope cannot retroactively undo them.
        "run_task": EffectDecision(
            outcome="irreversible",
            kind=None,
            reason=(
                "ledger lineage — run_task executes a task whose effects "
                "land on the child's own lineages (coder/runtime_tools.py"
                ":345); the parent's scope cannot retroactively undo them"
            ),
        ),
        # remember_fact: writes durable memory state; no compensation
        # vocabulary exists for it and none is pretended.
        "remember_fact": EffectDecision(
            outcome="irreversible",
            kind=None,
            reason=(
                "memory writes — remember_fact writes durable memory state "
                "(coder/runtime_tools.py:532); no compensation vocabulary "
                "exists for it and none is pretended"
            ),
        ),
    }
)


@dataclass(frozen=True)
class DeferredClassification:
    """A tracked gap: a surface whose undo coverage is deferred, honestly.

    The registry's word for "not covered, and everyone knows": the subject
    is a *surface* — a door, a path, a wiring ticket — never a tool name
    (keying one by a tool name would silence the guard for that tool; the
    guard refuses it). ``reason`` states why zero effects are minted on the
    surface; ``follow_up`` names the owner and ticket that will close it.
    """

    reason: str
    follow_up: str

    def __post_init__(self) -> None:
        if not self.reason.strip() or not self.follow_up.strip():
            raise ValueError(
                "a DeferredClassification without a reason and a follow-up "
                "is a shrug, not a classification"
            )


#: The deferred surfaces: undo coverage that is tracked, owned, and named —
#: disclosed here rather than implied away. Keyed by surface, never by tool
#: name, so a deferred row cannot become the guard's escape hatch.
DEFERRED_CLASSIFICATIONS: Final[Mapping[str, DeferredClassification]] = (
    MappingProxyType(
        {
            # The facade tool-loop door: the same classified tools mint
            # nothing on this path — the facade's journal ctx is built
            # without the capture seam (no effect, no manifest fields),
            # so undo claims hold on the direct loop, not here.
            "coder.tool-loop facade": DeferredClassification(
                reason=(
                    "the facade builds its tool journal ctx without the "
                    "capture seam (_journal_ctx_for constructs ToolCtx with "
                    "no effect and no manifest fields, coder/pipeline.py:657) "
                    "— the same tools classified above mint nothing on this "
                    "path"
                ),
                follow_up=(
                    "W1-IMPL-01 D7 follow-up 1 (the Wave-2 facade wiring "
                    "ticket): wire the facade's ctx-build through the same "
                    "capture seam as the direct loop"
                ),
            ),
            # The chat work-tools door (issue #64): the same classified
            # tools are reachable from a chat turn when the host binds a
            # workspace, but the door's dispatch builds its ToolCtx
            # without the capture seam (paa/chat/work_tools.py constructs
            # ToolCtx with pre/post/patch intents only — no effect, no
            # manifest fields), so nothing on this path mints a
            # compensable effect and undo claims hold on the direct loop.
            "chat work-tools door": DeferredClassification(
                reason=(
                    "the chat work-tools door (paa/chat/work_tools.py) "
                    "journals TOOL_CALL_* rows and runs the coder gate "
                    "order, but builds its ToolCtx without the capture "
                    "seam — the same tools classified above mint nothing "
                    "on this path, exactly the facade door's gap"
                ),
                follow_up=(
                    "Wave-2 chat wiring ticket: route the door's ctx-build "
                    "through the same capture seam as the direct loop"
                ),
            ),
        }
    )
)


def unclassified_mutating_tools(catalogue_names: Iterable[str]) -> list[str]:
    """Every mutating-classified name absent from the registry, sorted.

    The guard's one question, as a function: given a catalogue of tool
    names, which of them does the default set classify mutating (any
    ``DEFAULT_MUTATING_TOOLS`` glob, or the ``MUTATING_RUNTIME_TOOLS``
    tuple) while :data:`TOOL_EFFECT_DECISIONS` carries no row? A future
    mutating tool lands here — the failure the guard turns into CI red
    with the tool's name in the message. Read-only and already-classified
    names stay silent: the helper reports exactly the uncovered mutating
    surface, nothing else, which is what makes its answer auditable.
    """
    return sorted(
        name
        for name in catalogue_names
        if _is_mutating(name) and name not in TOOL_EFFECT_DECISIONS
    )
