"""Session naming policy (#62, ADR-0064): who names a session, and how.

The split the issue asks for, stated once:

* **Manual mode** (the default, ``PAA_CHAT__SESSION_NAMING=manual``) does
  nothing on its own — a session carries a name only when the operator
  gives it one (``/rename <name>``, ``/new <name>``, ``paa chat --name``,
  or the service's ``name=`` argument).
* **Auto mode** (``PAA_CHAT__SESSION_NAMING=auto``) asks the *model* for a
  short title after the session's first completed turn, and falls back to
  the deterministic below when the model cannot answer.

Two rules hold in both modes, and they are what makes the feature safe
rather than surprising:

1. **The user's rename wins until changed.** Auto naming runs only when the
   lineage carries no ``CHAT_SESSION_NAMED`` row yet — so an operator name
   set at creation (or any rename, whenever it happens) suppresses the
   model's title permanently; the operator's word is not a suggestion the
   model gets to overrule. A mode switch (``/naming auto``) is honoured on
   the next completed turn for a still-unnamed session.
2. **Never crash, never block the turn.** Auto naming is a post-turn
   nicety: every failure in this module degrades to a name (the
   deterministic fallback) or to ``None`` (skip), and the service wraps the
   whole hook so a ledger or model failure costs the *name*, never the
   turn's already-recorded outcome.

The echo seam (``PAA_CHAT__MODEL=echo``, the offline default) is treated as
"no model for naming": :class:`~paa.chat.loop.EchoChatModel` answers a title
prompt by echoing it back, so asking it for a title produces a title-shaped
echo of the instruction — the deterministic fallback is the honest offline
answer instead, and it keeps the auto path byte-stable in tests.

Determinism discipline: every pure function here is a function of its
arguments — no clock, no randomness — the same contract
:func:`~paa.chat.loop.render_chat_prompt` states, for the same replay
reason.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from paa.chat.session import SESSION_NAME_MAX_CHARS

if TYPE_CHECKING:
    from paa.chat.loop import ChatModel

__all__ = [
    "FALLBACK_NAME_CHARS",
    "NAME_PROMPT_CONVERSATION_CHARS",
    "fallback_session_name",
    "model_session_name",
    "render_name_prompt",
]

#: How much of the first user message rides the name prompt. The model needs
#: the *shape* of the conversation to title it, not the whole thing; the bound
#: keeps the naming call's prompt a rounding error next to any real turn.
NAME_PROMPT_CONVERSATION_CHARS: Final = 400

#: The fallback name's bound. Deliberately the same budget the payload bound
#: (:data:`~paa.chat.session.SESSION_NAME_MAX_CHARS`) would apply anyway — a
#: fallback name that the ledger would have to cut to fit is a fallback that
#: silently disagrees with itself.
FALLBACK_NAME_CHARS: Final = SESSION_NAME_MAX_CHARS

#: The instruction every name prompt carries. One line, so the model's reply
#: is one line; "reply with the title only" because the reply is used as the
#: name, not parsed out of a longer answer.
_NAME_PROMPT_RULES: Final = (
    "Summarize this conversation as a session title.\n"
    "Rules: at most 6 words; plain text; no quotes; no trailing punctuation; "
    "reply with the title only."
)


def render_name_prompt(first_user_message: str) -> str:
    """The deterministic one-shot prompt a model is asked to title a session.

    Pure function of its argument (no clock, no randomness), like every
    prompt render in the chat package: the same conversation titles the
    same, whether it is named now or replayed later.
    """
    snippet = " ".join(first_user_message.split())[:NAME_PROMPT_CONVERSATION_CHARS]
    return f"{_NAME_PROMPT_RULES}\n\nConversation:\nuser: {snippet}\n"


def fallback_session_name(first_user_message: str) -> str:
    """The deterministic name for a session no model titled (#62).

    The first user message, collapsed to one line and cut at the payload's
    own name bound — the honest offline answer: the message that opened the
    session is the best one-line summary that needs no model, no network
    and no clock. Always non-empty for a non-empty input because the
    service only calls it with the turn's real text.
    """
    single_line = " ".join(first_user_message.split())
    return single_line[:FALLBACK_NAME_CHARS]


def _parse_model_name(reply: str) -> str | None:
    """The usable title in a model reply, or ``None`` when there is none.

    The first non-empty line, bounded by the payload's own name bound; a
    reply of whitespace, or one whose every line is empty, is not a title.
    Quotes are stripped because the prompt asked the model not to add them
    — a model that added them anyway should not cost the operator a name
    that renders as ``"quoted"`` in a session list.
    """
    for line in reply.splitlines():
        title = line.strip().strip('"\'').strip()
        if title:
            return " ".join(title.split())[:SESSION_NAME_MAX_CHARS]
    return None


async def model_session_name(model: ChatModel, first_user_message: str) -> str | None:
    """Ask the model seam for a session title; ``None`` when it cannot.

    One non-streaming call through the same seam the turns use
    (``on_delta=None``: a title is not a reply, and nothing renders it as
    one). Any failure — a raising provider, an unusable reply — returns
    ``None`` for the caller's fallback to take; naming is never allowed to
    turn a model outage into a chat outage.
    """
    try:
        reply = await model.reply(render_name_prompt(first_user_message), on_delta=None)
    except Exception:
        return None
    return _parse_model_name(reply.text)
