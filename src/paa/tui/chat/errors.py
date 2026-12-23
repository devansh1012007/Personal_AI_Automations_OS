"""The chat error taxonomy: classify, then microcopy.

SPEC 2 §3.2's rule: **microcopy is what happened + why + next action**, and
no raw traceback ever reaches the screen. The service layer raises whatever
the substrate raises; this module is where the chat surface decides what the
operator sees. Four categories, one function each:

* ``model_retryable`` — timeout / rate-limit / provider unavailable. The app
  retries inline with backoff and opens a circuit breaker after three
  consecutive failures.
* ``model_permanent`` — configuration (unknown model name, credential shape).
  A doctor hint, never a retry. It is assigned by the explicit call sites
  (``/model`` and its kin) and never derived from :func:`classify`: the
  substrate folds permanent credential failures into the same
  :class:`~paa.models.base.ModelUnavailableError` as transient ones, so no
  structural rule can separate them — and the classification is structural,
  never string sniffing.
* ``policy`` — a named rule refused the action. The microcopy carries the
  rule name and how clearance is granted.
* ``storage`` / ``session`` — substrate trouble and unknown-session trouble.

The classification is structural (exception *type*), not string sniffing —
one exception type per category is the substrate's own vocabulary:
:class:`~paa.models.base.ModelUnavailableError` is already "the routable
failure" by its own docstring, :class:`~paa.core.errors.PolicyViolation`
carries ``.rule``, and :class:`~paa.core.errors.StorageError` /
:class:`SessionNotFoundError <paa.chat.session.SessionNotFoundError>` are
the ledger/substrate pair. Cancellation is not an error at all — the caller
asks for it — but it is classified so the same microcopy path renders it.
"""

from __future__ import annotations

import asyncio
import enum

from paa.chat.session import SessionNotFoundError
from paa.core.errors import PolicyViolation, StorageError
from paa.models.base import ModelUnavailableError
from paa.pipelines.base import CapabilityNotGrantedError

__all__ = [
    "ECHO_NOTICE",
    "NEW_DURING_SETUP_NOTE",
    "NO_SESSION_NOTE",
    "SESSION_STARTING_NOTE",
    "ErrorKind",
    "classify",
    "microcopy",
]

#: Boot microcopy for the declared default (issue #53): ``paa chat`` with no
#: model named boots the offline deterministic echo, and nothing used to say
#: so — the surface looked exactly like a hung real model. One shared
#: constant so both surfaces (TUI and plain) announce it identically, in the
#: house what-happened + why + next-action shape.
ECHO_NOTICE = (
    "echo model — chat is running the offline deterministic echo model: "
    "replies are echoes of your message, not a real model's answer. Next: "
    "/model <name> to switch now, --model <name> at launch, or set "
    "PAA_CHAT__MODEL in .env"
)

#: Pre-setup refusal note for the TUI (issue #120): ``Enter`` during the
#: session-creation window used to do nothing at all — the prompt kept the
#: text but no line explained the dead key. The wording must say the setup is
#: *in flight* (the ``ChatScreen.on_mount`` worker): a failed TUI setup exits
#: the app, so this state is never a dead one. One shared constant so both
#: the guard site and the tests name it identically; kept to one short line
#: because system lines render single-line (issue #113). ``/new`` is
#: deliberately NOT named here (review R-W2-001): it is refused while the
#: worker is in flight, and advertising a shut door is the dishonesty this
#: issue exists to remove — the in-flight wording ends at the landing Enter.
SESSION_STARTING_NOTE = (
    "session starting… — your text is kept; Enter again when it lands"
)

#: Refusal note for ``/new`` typed while the mount worker still owes the app
#: its session (issue #120, review R-W2-001): an unguarded /new ran its own
#: ``create_session`` racing the in-flight one — two lineages on the ledger,
#: one orphaned, and the announced session could differ from the attached
#: one. One shared constant so the guard site and the tests name it
#: identically; one short line so the actionable tail is never ellipsized.
NEW_DURING_SETUP_NOTE = (
    "session still starting — /new would open a stray lineage; retry once it lands"
)

#: Sessionless refusal note for the plain REPL (issue #120): after a failed
#: setup every typed line was dropped forever with zero feedback — the REPL
#: looked alive but was dead. Here the setup is *dead*, not in flight, so the
#: wording differs from the TUI's on purpose: ``/new`` (in the plain slash
#: set) is the recovery door, and the note stays one short line so the
#: actionable tail is never ellipsized.
NO_SESSION_NOTE = (
    "no session yet — setup failed at boot; /new starts one now, or /quit leaves"
)


class ErrorKind(str, enum.Enum):
    """The four taxonomy categories plus the two non-error outcomes."""

    MODEL_RETRYABLE = "model_retryable"
    MODEL_PERMANENT = "model_permanent"
    POLICY = "policy"
    STORAGE = "storage"
    SESSION = "session"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


def classify(exc: BaseException) -> ErrorKind:
    """Map one exception onto the taxonomy. Total over any exception.

    The map never yields :attr:`ErrorKind.MODEL_PERMANENT`: that kind is
    assigned by the explicit call sites only, never derived here — the
    module docstring has the reason.
    """
    if isinstance(exc, asyncio.CancelledError):
        return ErrorKind.CANCELLED
    if isinstance(exc, (PolicyViolation, CapabilityNotGrantedError)):
        return ErrorKind.POLICY
    if isinstance(exc, (StorageError, SessionNotFoundError)):
        return ErrorKind.STORAGE if isinstance(exc, StorageError) else ErrorKind.SESSION
    if isinstance(exc, ModelUnavailableError):
        return ErrorKind.MODEL_RETRYABLE
    # Transport-shaped failures (timeout, connection, rate limit) are the
    # provider layer's retryable set; httpx is a core dependency but its
    # class names are checked lazily so this module stays cheap to import.
    for name in ("TimeoutException", "ConnectError", "ReadError", "WriteError"):
        candidate = _httpx_error(name)
        if candidate is not None and isinstance(exc, candidate):
            return ErrorKind.MODEL_RETRYABLE
    if isinstance(exc, TimeoutError):
        return ErrorKind.MODEL_RETRYABLE
    return ErrorKind.UNKNOWN


def _httpx_error(name: str) -> type[Exception] | None:
    """One httpx transport error class, or ``None`` (httpx never imported here)."""
    try:
        import httpx
    except ImportError:  # pragma: no cover — httpx is a core dependency
        return None
    return getattr(httpx, name, None)


def _reason(exc: BaseException) -> str:
    """A one-line, bounded reason. Redaction is the raise site's job (the
    ledger and :mod:`paa.models.base` already scrub); here it is only bounded
    so the message stream stays one line."""
    text = f"{type(exc).__name__}: {exc}".strip()
    return text if len(text) <= 160 else text[:157] + "…"


def microcopy(kind: ErrorKind, exc: BaseException) -> str:
    """What happened + why + next action, per the spec's microcopy rule."""
    reason = _reason(exc)
    if kind is ErrorKind.CANCELLED:
        return (
            "turn stopped — you cancelled it (Esc); the ledger recorded "
            "CHAT_TURN_CANCELLED, so a replay shows the stop honestly"
        )
    if kind is ErrorKind.MODEL_RETRYABLE:
        return (
            f"model error, turn failed — {reason}. Retries with backoff run "
            "inside the model seam before this line, and none are left for "
            "this turn. 3 straight failed turns open a circuit — /doctor "
            "resets it"
        )
    if kind is ErrorKind.MODEL_PERMANENT:
        return (
            f"model configuration error — {reason}. Next: /model echo to fall "
            "back offline, or check the provider row in PAA_MODELS__*"
        )
    if kind is ErrorKind.POLICY:
        rule = getattr(exc, "rule", None) or getattr(exc, "capability", "policy")
        return (
            f"denied by policy — rule {rule!r} refused the action ({reason}). "
            "Next: ask the operator to grant it (PAA_POLICY__MODE / the "
            "session mandate); the denial is on the ledger either way"
        )
    if kind is ErrorKind.STORAGE:
        return (
            f"storage error — {reason}. The turn was not lost: the ledger "
            "holds every row written before the failure. Next: /doctor, or "
            "check the relational backend"
        )
    if kind is ErrorKind.SESSION:
        return (
            f"session error — {reason}. Next: /sessions to pick a live one, "
            "or /new to start over"
        )
    return (
        f"unexpected error — {reason}. Next: F12 opens the log drawer; the "
        "structured trace of this turn is in PAA_HOME/logs/chat.log"
    )
