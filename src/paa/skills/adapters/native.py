"""In-process callables — the fast path (RFC §8, ``provider='native'``).

Not every capability needs a sandbox. A pure function that reformats a date, a
lookup against an already-loaded table, a deterministic transform — routing those
through a subprocess would cost more in process spawn than the work itself, and
would gain nothing: there is no untrusted code to contain, because the callable
is first-party code registered in the repository, not downloaded.

So the native adapter trades containment for latency *deliberately and only for
first-party code*. The contract still exists and the output is still validated
against ``output_schema`` (by the USA, the single place that owns the schema
gate), because "we wrote it" is not "it cannot regress". What is skipped is the
sandbox, not the contract.

The one rule: a native callable takes a single ``dict`` of arguments and returns
a ``dict``. Sync or async are both accepted — an async callable is awaited, a
sync one is offloaded to a thread so a slow native skill cannot stall the event
loop.
"""

from __future__ import annotations

import asyncio
import contextvars
import inspect
import time
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

import structlog

from paa.skills.adapters.base import SkillAdapter, SkillResult

if TYPE_CHECKING:
    from paa.sandbox.base import Sandbox
    from paa.skills.adapters.base import SecretProvider
    from paa.skills.contracts import SkillContract

__all__ = ["NativeAdapter", "NativeCallable"]

log = structlog.get_logger(__name__)

#: Size of the adapter-owned executor that runs blocking native skills. A
#: dedicated, bounded pool rather than the process-wide default one: a native
#: skill that outlives its budget cannot be killed (a running thread cannot be
#: cancelled), so each hung call permanently occupies a worker — and it must
#: occupy *this* adapter's worker, not a thread of the shared default executor
#: that every other ``asyncio`` offload in the process depends on.
_EXECUTOR_MAX_WORKERS = 8


class _SkillTimeout(Exception):
    """A ``TimeoutError`` the *callable itself* raised, not the dispatch budget.

    ``TimeoutError`` is the builtin the budget's :func:`asyncio.wait_for`
    raises — but ordinary library code raises it too (``socket.timeout`` *is*
    ``TimeoutError`` since 3.10), so a bare one raised by the skill used to be
    misattributed to the budget — and with no budget armed it rendered the
    nonsensical "native skill exceeded Nones timeout". :meth:`_call` re-marks
    the callable's own as this sentinel behind the await, leaving a bare
    ``TimeoutError`` to mean exactly one thing: the budget expired.
    """


#: A native skill: arguments in, result mapping out. May be sync or async.
NativeCallable = Callable[[dict[str, Any]], "dict[str, Any] | Awaitable[dict[str, Any]]"]


class NativeAdapter(SkillAdapter):
    """Runs registered Python callables in-process.

    Callables are held in an instance-local table rather than a global registry
    so tests get a clean slate per adapter and two runtimes cannot clobber each
    other's registrations.
    """

    def __init__(self) -> None:
        self._callables: dict[str, NativeCallable] = {}
        self._contracts: dict[str, SkillContract] = {}
        # Adapter-owned executor for blocking callables — created lazily by
        # ``ThreadPoolExecutor`` (no threads until first use), and its idle
        # workers exit once the adapter itself is collected, so an adapter with
        # no ``close()`` lifecycle leaks nothing.
        self._executor = ThreadPoolExecutor(
            max_workers=_EXECUTOR_MAX_WORKERS, thread_name_prefix="paa-native-skill"
        )

    @property
    def provider(self) -> str:
        return "native"

    def register(self, contract: SkillContract, fn: NativeCallable) -> None:
        """Bind a callable to its contract under ``contract.skill_name``.

        The contract must declare ``provider='native'`` and its invocation
        ``target`` names the callable for the ledger; the binding here is what
        makes the target resolvable. Re-registering the same name replaces the
        binding, which is what a hot-reload during development wants.
        """
        if contract.provider != "native":
            raise ValueError(
                f"NativeAdapter only serves provider='native', "
                f"got {contract.provider!r} for {contract.skill_name!r}"
            )
        self._callables[contract.skill_name] = fn
        self._contracts[contract.skill_name] = contract
        log.debug("skills.native.registered", skill=contract.skill_name)

    async def discover(self) -> list[SkillContract]:
        """The contracts of every currently registered callable."""
        return list(self._contracts.values())

    async def invoke(
        self,
        contract: SkillContract,
        arguments: dict[str, Any],
        *,
        sandbox: Sandbox | None = None,
        timeout: float | None = None,  # noqa: ASYNC109 - deliberate per-call budget
        secret_broker: SecretProvider | None = None,
    ) -> SkillResult:
        """Call the bound function and capture its outcome.

        ``sandbox`` is accepted for interface uniformity and ignored — the whole
        point of this adapter is that there isn't one. A callable that raises is
        caught and reported as ``ok=False``; the exception text is surfaced but
        the traceback is not, because a traceback can render locals and a local
        might be a credential.

        A callable that declares a ``get_secret`` parameter receives the bound
        :class:`~paa.skills.adapters.base.SecretProvider`'s ``get_secret`` — this
        is the in-process form of RFC §8.2's secret proxy. The proxy is the
        USA's narrowed one: it carries the *contract's* declared permissions
        (``SECRET_READ`` must be in ``required_permissions``) and, when the
        contract declares an ``env_allowlist``, resolves only those names — so
        the callable can *ask* for any secret but gets a working resolver only
        for what its contract declared and the mode permits.

        About ``timeout``: it releases the *caller*, not the work.
        :func:`asyncio.wait_for` cancels only the awaiting coroutine — a sync
        callable already running on a thread keeps running to completion,
        unobserved and unbudgeted, after the caller has been told ``ok=False``.
        That is inherent to threads (they cannot be killed) and is stated here
        rather than papered over; what the adapter controls, it does control —
        the hung call occupies one worker of this adapter's own bounded
        executor (see :data:`_EXECUTOR_MAX_WORKERS`), never a thread of the
        process-wide default pool.
        """
        fn = self._callables.get(contract.skill_name)
        if fn is None:
            return SkillResult(
                ok=False,
                error=f"no native callable registered under {contract.skill_name!r}",
            )

        started = time.perf_counter()
        try:
            output = await self._call(fn, arguments, timeout, secret_broker)
        except TimeoutError:
            # The only bare ``TimeoutError`` ``_call`` can raise is the budget's
            # own ``wait_for`` expiry — the callable's own is re-marked as
            # :class:`_SkillTimeout` inside — so the budget was necessarily
            # armed here and the message is never "exceeded Nones timeout".
            return SkillResult(
                ok=False,
                error=f"native skill exceeded {timeout}s timeout",
                latency_ms=(time.perf_counter() - started) * 1000.0,
            )
        except _SkillTimeout as exc:
            # The callable's own timeout, attributed to the skill: rendered
            # named for the builtin it really is, like any other exception.
            return SkillResult(
                ok=False,
                error=f"TimeoutError: {exc}",
                latency_ms=(time.perf_counter() - started) * 1000.0,
            )
        except Exception as exc:  # a native skill may raise anything; a sample still
            return SkillResult(
                ok=False,
                error=f"{type(exc).__name__}: {exc}",
                latency_ms=(time.perf_counter() - started) * 1000.0,
            )

        latency_ms = (time.perf_counter() - started) * 1000.0
        if not isinstance(output, dict):
            return SkillResult(
                ok=False,
                error=f"native skill must return a dict, got {type(output).__name__}",
                latency_ms=latency_ms,
            )
        return SkillResult(ok=True, output=output, latency_ms=latency_ms, exit_code=0)

    async def _call(
        self,
        fn: NativeCallable,
        arguments: dict[str, Any],
        timeout: float | None,  # noqa: ASYNC109 - deliberate per-call budget
        secret_broker: SecretProvider | None,
    ) -> Any:
        """Await an async callable or offload a sync one, under ``timeout``.

        Injects ``get_secret`` only for callables that ask for it, so the common
        pure-function skill keeps its simple ``(arguments) -> dict`` signature.
        The injected resolver is the USA's narrowed proxy — the allowlist and
        the declared-permission gate live there, not here.

        A ``TimeoutError`` raised *by the callable itself* is re-marked as
        :class:`_SkillTimeout` inside :meth:`_awaited`, so the only bare
        ``TimeoutError`` that can reach :meth:`invoke` from here is the budget's
        own :func:`asyncio.wait_for` expiry.
        """
        kwargs: dict[str, Any] = {}
        if secret_broker is not None and "get_secret" in inspect.signature(fn).parameters:
            kwargs["get_secret"] = secret_broker.get_secret
        if timeout is None:
            return await self._awaited(fn, arguments, kwargs)
        # A timeout releases the caller, not the work: a thread that has
        # already started cannot be cancelled, so a sync skill that outlives
        # its budget keeps running to completion (on the adapter's executor,
        # bounded) while the caller sees ok=False. See :meth:`invoke`.
        return await asyncio.wait_for(self._awaited(fn, arguments, kwargs), timeout=timeout)

    async def _awaited(
        self,
        fn: NativeCallable,
        arguments: dict[str, Any],
        kwargs: dict[str, Any],
    ) -> Any:
        """Run ``fn`` and drain any awaitable it returns, re-marking its timeouts.

        A sync callable's result is checked with :func:`inspect.isawaitable` and
        awaited here, inside the caller's budget: a callable object whose
        ``__call__`` is ``async def`` is invisible to
        :func:`inspect.iscoroutinefunction`, and so is a plain sync function
        returning a coroutine — routing either to the executor alone left an
        un-awaited coroutine and reported the never-run skill as "must return a
        dict, got coroutine". Draining the awaitable here honours the module
        contract "sync or async are both accepted" under one budget.
        """
        try:
            if inspect.iscoroutinefunction(fn):
                result: Any = fn(arguments, **kwargs)
            else:
                # Blocking native skills run on this adapter's own bounded executor,
                # never on the process-wide default one — a hung skill then costs
                # this adapter a worker instead of starving every other
                # ``asyncio`` offload in the process. The context is copied
                # explicitly: ``run_in_executor`` alone does not propagate
                # contextvars the way ``asyncio.to_thread`` does, and this path
                # must be a drop-in for it.
                loop = asyncio.get_running_loop()
                context = contextvars.copy_context()
                result = await loop.run_in_executor(
                    self._executor,
                    lambda: context.run(fn, arguments, **kwargs),
                )
            if inspect.isawaitable(result):
                return await result
            return result
        except TimeoutError as exc:
            # Raised by the callable (or the awaitable it returned), not by the
            # budget's ``wait_for``: re-mark it so only a genuine budget expiry
            # can reach :meth:`invoke`'s budget arm.
            raise _SkillTimeout(str(exc)) from exc
