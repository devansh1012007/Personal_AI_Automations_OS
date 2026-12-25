"""The chat status channel: phase vocabulary, one sink (issue #57).

The delta sink (:data:`paa.chat.loop.DeltaSink`) carries the *reply*; this
module's sink carries *what the turn is doing right now*. The difference is
the one the issue filed: a user watching a turn could not tell whether the
system was idle, slow, stuck, or working, because the only live signal was
the reply itself — which arrives once, at the end.

The channel is **transport-only**, exactly like ``on_delta``: a phase is
fired from the same code point as the ledger row that already attests the
step (``MEMORY_RECALL_CONSULTED`` for the recall, ``MEMORY_SIGNAL_EXTRACTED``
for the remember), and the sink writes nothing to the ledger — no new
``EventType``, no payload field, no replay-visible state. A turn's ledger
footprint cannot tell whether a surface listened to the phases or not.

The vocabulary is deliberately closed and small — the phases the issue
names that a chat turn actually passes through:

* ``retrieving`` — the semantic recall consult.
* ``consulting_context`` — the episodic read plus the bundle build.
* ``thinking`` — the model call (where the wait lives).
* ``tool_call`` — an ``@use-skill`` round, with the skill's name.
* ``writing_memory`` — the remember step.
* ``retrying`` — a retryable model failure re-attempted inside the seam,
  with the upcoming attempt number.

Terminal outcomes (failed, cancelled) are *not* phases: both surfaces
already report them through their own single-report site (microcopy plus
journal row on the plain loop, the system line in the TUI), and firing them
here would print every failure twice. The issue's "error/retry" ask is
carried by ``retrying`` above and by the outcome paths that already exist.

One rendering helper (:func:`format_phase`) serves every surface, so the
plain loop's dim note, the TUI's status row and any future surface cannot
disagree about what a phase reads as — the same "one bound, one helper"
discipline :mod:`paa.tui.chat.render` holds for text shaping.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Final

__all__ = [
    "PHASE_ATTEMPTS_TOTAL_KEY",
    "PHASE_ATTEMPT_KEY",
    "PHASE_CONSULTING_CONTEXT",
    "PHASE_LABELS",
    "PHASE_RETRIEVING",
    "PHASE_RETRYING",
    "PHASE_SKILL_KEY",
    "PHASE_THINKING",
    "PHASE_TOOL_CALL",
    "PHASE_WRITING_MEMORY",
    "RetrySink",
    "StatusSink",
    "format_phase",
]

#: An async sink for one status phase. Receives the phase key (one of the
#: ``PHASE_*`` constants) and a detail mapping whose keys are phase-specific
#: (a skill name for ``tool_call``, the attempt for ``retrying`` — empty
#: otherwise). ``None`` means "no status wanted"; a turn's ledger footprint
#: is identical either way.
StatusSink = Callable[[str, Mapping[str, Any]], Awaitable[None]]

#: The retry hook the chat model seam accepts
#: (``paa.tui.chat.resilience.ResilientChatModel.reply``): receives the
#: upcoming attempt's number (1-based) and the total attempt budget, and
#: nothing else — the failure's text is the outcome path's to report exactly
#: once. Stated beside :data:`StatusSink` because the two are one channel:
#: the hook's only consumer converts it into a ``retrying`` phase.
RetrySink = Callable[[int, int], Awaitable[None]]

#: The semantic recall consult — fired where ``MEMORY_RECALL_CONSULTED``
#: is journalled for the facts read.
PHASE_RETRIEVING: Final = "retrieving"

#: The episodic read plus the context-bundle build — the turn assembling
#: what it is about to hand the model.
PHASE_CONSULTING_CONTEXT: Final = "consulting_context"

#: The model call. This is the phase the wait budget lives in: everything
#: before it is local substrate work, everything after it is the reply.
PHASE_THINKING: Final = "thinking"

#: One ``@use-skill`` round. Detail key :data:`PHASE_SKILL_KEY` carries the
#: skill's name — the "which tool" of the issue's wording.
PHASE_TOOL_CALL: Final = "tool_call"

#: The remember step — fired where ``MEMORY_SIGNAL_EXTRACTED`` is journalled.
PHASE_WRITING_MEMORY: Final = "writing_memory"

#: A retryable model failure being re-attempted inside the chat model seam.
#: Detail carries the upcoming attempt number and the total attempt budget,
#: never the failure's text (that is the outcome path's to report).
PHASE_RETRYING: Final = "retrying"

#: Detail key for the skill name on ``tool_call``.
PHASE_SKILL_KEY: Final = "skill"

#: Detail key for the upcoming attempt number on ``retrying``.
PHASE_ATTEMPT_KEY: Final = "attempt"

#: Detail key for the total attempt budget on ``retrying``.
PHASE_ATTEMPTS_TOTAL_KEY: Final = "attempts_total"

#: One readable line per phase — the label map every surface renders through.
#: Labels are lowercase sentence fragments (the surfaces set their own
#: emphasis); none ends in punctuation so a surface can append timing or
#: ellipses without a double mark.
PHASE_LABELS: Final[Mapping[str, str]] = {
    PHASE_RETRIEVING: "retrieving memory",
    PHASE_CONSULTING_CONTEXT: "consulting context",
    PHASE_THINKING: "thinking",
    PHASE_TOOL_CALL: "running skill",
    PHASE_WRITING_MEMORY: "writing memory",
    PHASE_RETRYING: "retrying the model",
}


def format_phase(phase: str, detail: Mapping[str, Any] | None = None) -> str:
    """One readable line for a phase event, for any surface.

    ``tool_call`` renders its skill name (``running skill greeter`` — the
    wording the inline status this channel replaced used, kept so a reader
    of the old transcript still recognises the line); ``retrying`` renders
    its attempt budget (``retrying the model — attempt 2 of 3``); every
    other phase is its label. An unknown phase key renders as the key
    itself — a future vocabulary addition must not crash a surface that
    was written against the older one.
    """
    resolved = detail or {}
    label = PHASE_LABELS.get(phase, phase)
    if phase == PHASE_TOOL_CALL:
        skill = resolved.get(PHASE_SKILL_KEY)
        return f"{label} {skill}" if isinstance(skill, str) and skill else label
    if phase == PHASE_RETRYING:
        attempt = resolved.get(PHASE_ATTEMPT_KEY)
        total = resolved.get(PHASE_ATTEMPTS_TOTAL_KEY)
        if isinstance(attempt, int) and isinstance(total, int):
            return f"{label} — attempt {attempt} of {total}"
        return label
    return label
