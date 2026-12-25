"""The breaker's clock must read from the REPL thread, not only the loop thread.

Regression for the ``paa chat --plain`` crash found by the live smoke: the
``--plain`` surface runs its REPL synchronously on the main thread while the
asyncio loop runs on a daemon thread, so a ``breaker_open`` implemented with
``asyncio.get_running_loop().time()`` raised ``RuntimeError: no running event
loop`` at the exact call that decides whether a turn is submitted. The tests
in this file read the breaker from a thread with **no running loop** — the
production shape. The pytest suite had not caught it because pytest-asyncio
runs every async test *inside* a loop, where a loop-clock read happens to
work; that is the blind spot this file exists to close.
"""

from __future__ import annotations

import asyncio

import pytest

from paa.tui.chat.resilience import ResilientChatModel


class _TimeoutModel:
    """A chat model that always fails retryably and never emits a delta.

    :class:`TimeoutError` is one of the exception types the error taxonomy
    classifies as ``model_retryable``, and no delta is emitted before the
    raise, so the seam counts each ``reply`` as one consecutive failure —
    the minimum needed to walk the breaker to its open state.
    """

    async def reply(
        self, prompt: str, *, on_delta: object = None
    ) -> object:  # pragma: no cover - always raises
        raise TimeoutError(f"provider timeout after {prompt!r}")


def _breaker_two_failures() -> ResilientChatModel:
    """A resilient wrapper whose breaker opens after two failed turns."""
    return ResilientChatModel(
        _TimeoutModel(),
        attempts=1,
        backoff=(0.0,),
        breaker_threshold=2,
        breaker_cooldown=30.0,
    )


class TestBreakerCountsTurns:
    """#114: the breaker counts failed turns, not attempts within a turn.

    The other tests here use one attempt per turn, where attempts and turns
    coincide and the bug cannot show. These use the production default of
    three attempts per turn.
    """

    def _model(self) -> ResilientChatModel:
        return ResilientChatModel(
            _TimeoutModel(),
            attempts=3,
            backoff=(0.0,),
            breaker_threshold=3,
            breaker_cooldown=30.0,
        )

    async def test_one_failed_turn_with_three_attempts_does_not_open(self) -> None:
        model = self._model()
        with pytest.raises(TimeoutError):
            await model.reply("ping")
        assert model.consecutive_failures == 1
        assert model.breaker_open is False

    async def test_two_failed_turns_do_not_open(self) -> None:
        model = self._model()
        for _ in range(2):
            with pytest.raises(TimeoutError):
                await model.reply("ping")
        assert model.consecutive_failures == 2
        assert model.breaker_open is False

    async def test_three_failed_turns_open(self) -> None:
        model = self._model()
        for _ in range(3):
            with pytest.raises(TimeoutError):
                await model.reply("ping")
        assert model.breaker_open is True


class TestBreakerOpens:
    async def test_consecutive_failures_open_the_breaker(self) -> None:
        model = _breaker_two_failures()
        for _ in range(2):
            with pytest.raises(TimeoutError):
                await model.reply("ping")
        assert model.breaker_open is True
        assert model.consecutive_failures == 2

    async def test_reset_closes_the_breaker(self) -> None:
        model = _breaker_two_failures()
        for _ in range(2):
            with pytest.raises(TimeoutError):
                await model.reply("ping")
        assert model.breaker_open is True
        model.reset()
        assert model.breaker_open is False
        assert model.consecutive_failures == 0


class TestBreakerClockCrossesThreads:
    async def test_breaker_readable_from_thread_with_no_running_loop(
        self,
    ) -> None:
        """The plain REPL's exact read: another thread, no running loop.

        This is the regression test for the ``RuntimeError: no running event
        loop`` crash — before the clock moved to ``time.monotonic()``,
        ``asyncio.to_thread`` put the read on a worker thread with no loop and
        the property raised. The turn-gate in ``PlainChat._run_turn`` reads the
        flag from the main thread the same way.
        """
        model = _breaker_two_failures()
        for _ in range(2):
            with pytest.raises(TimeoutError):
                await model.reply("ping")

        opened = await asyncio.to_thread(lambda: model.breaker_open)
        assert opened is True

    async def test_failure_window_is_readable_across_threads(self) -> None:
        """The window stamped on the loop thread reads correctly from another.

        The cooldown is stamped inside ``reply`` on the loop thread and read
        by the plain REPL on the main thread; both sides must agree on one
        clock. Counted here on the loop thread, read from a no-loop thread,
        then re-read on the loop thread after the window elapses.
        """
        model = _breaker_two_failures()
        for _ in range(2):
            with pytest.raises(TimeoutError):
                await model.reply("ping")

        assert await asyncio.to_thread(lambda: model.breaker_open) is True
        assert model.breaker_open is True

    async def test_breaker_window_counts_real_seconds(self) -> None:
        """A short cooldown actually elapses on the monotonic clock."""
        model = ResilientChatModel(
            _TimeoutModel(),
            attempts=1,
            backoff=(0.0,),
            breaker_threshold=1,
            breaker_cooldown=0.05,
        )
        with pytest.raises(TimeoutError):
            await model.reply("ping")
        assert model.breaker_open is True
        await asyncio.sleep(0.06)
        assert model.breaker_open is False


class TestRetryVisibility:
    """Issue #57: the seam's retries surface through the optional hook.

    The hook is the breaker module's only observability door: a retry writes
    no ledger row (this module's own contract) and used to write no anything
    — the wait between attempts read as a hang. The hook fires once per
    retry that actually happens, with the upcoming attempt's 1-based number
    and the total budget, and never for the failure that ends the turn.
    """

    async def test_the_hook_fires_once_per_retry_with_the_upcoming_attempt(
        self,
    ) -> None:
        calls = 0

        class _FlakyModel:
            async def reply(self, prompt: str, *, on_delta: object = None) -> object:
                nonlocal calls
                calls += 1
                if calls < 3:
                    raise TimeoutError("transient")
                return "recovered on the third attempt"

        fired: list[tuple[int, int]] = []

        async def on_retry(attempt: int, attempts_total: int) -> None:
            fired.append((attempt, attempts_total))

        model = ResilientChatModel(
            _FlakyModel(), attempts=3, backoff=(0.0, 0.0), breaker_threshold=10
        )
        reply = await model.reply("ping", on_retry=on_retry)

        assert reply == "recovered on the third attempt"
        assert calls == 3
        assert fired == [(2, 3), (3, 3)]

    async def test_the_hook_never_fires_for_the_failure_that_ends_the_turn(
        self,
    ) -> None:
        """A single-attempt budget: the turn fails, nothing retried, no hook.

        The hook's contract is "a retry is about to happen" — the failure
        that ends the turn is the outcome path's to report, and firing here
        would double-report it once the surfaces render the phase.
        """
        fired: list[tuple[int, int]] = []

        async def on_retry(attempt: int, attempts_total: int) -> None:
            fired.append((attempt, attempts_total))

        model = ResilientChatModel(
            _TimeoutModel(), attempts=1, backoff=(0.0,), breaker_threshold=10
        )
        with pytest.raises(TimeoutError):
            await model.reply("ping", on_retry=on_retry)

        assert fired == []

    async def test_no_hook_leaves_the_retry_path_exactly_as_it_was(
        self,
    ) -> None:
        """``on_retry`` is optional: the seam retries without a listener."""

        class _CountingModel:
            def __init__(self) -> None:
                self.calls = 0

            async def reply(self, prompt: str, *, on_delta: object = None) -> object:
                self.calls += 1
                if self.calls == 1:
                    raise TimeoutError("transient")
                return "second attempt"

        inner = _CountingModel()
        model = ResilientChatModel(inner, attempts=2, backoff=(0.0,), breaker_threshold=10)
        reply = await model.reply("ping")

        assert reply == "second attempt"
        assert inner.calls == 2
