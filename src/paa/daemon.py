"""The background daemon — what makes the runtime *ambient* rather than one-shot.

A single :class:`Runtime` is driven by four cooperating loops plus a one-time
boot recovery:

1. **Boot recovery** runs first, before any new work is accepted, so a task that
   was mid-flight when the process died is reconstructed from the ledger and
   re-queued (RFC §7). This is why recovery is a precondition of serving, not a
   background chore.
2. **The dispatch loop** claims queued tasks and runs them through the
   orchestrator. Claiming (not just reading) means a crash mid-task leaves the
   message reclaimable, so no task is silently dropped.
3. **The ingestion loop** drains raw signals into hot serving via the memory
   creator, isolating one poison signal from the batch.
4. **The maintenance loop** runs memory curation on its interval, then a
   retention tick (spec §6.2's lifecycle, T-306): the two share the loop
   but not the lock — retention never touches ``hot_serving_active_facts``,
   so it runs *after* the curation pass, outside ``_curation_lock``.
5. **The reflection loop** runs the weekly reflection pass when due, serialized
   after the maintenance prune by a shared lock (never parallel to it).
6. **The allocation loop** (PLAN:integration-fix:P007, ADR-0036) runs one
   attention-allocation pass per interval when ``allocator.enabled``, also
   serialized after the maintenance prune by the same lock; disabled (the
   default) the tick returns without touching the ``workers:alloc`` queue.
7. **The ambient loop** (ADR-0061, #425) polls the channel adapters on its
   interval only while ``ambient.enabled`` — default off, so a deployment that
   never turned it on pays one early return per tick and no poll, journal row
   or network call. Each trigger is journalled (received, then decided)
   before anything is sent; the digest is folded at ``digest_times`` and
   delivered through the Telegram adapter; its window advances only on a
   confirmed delivery, or when the channel is unconfigured — there is nothing
   to deliver to and nothing a retry could change.

Each loop is independent and supervised: one loop raising does not stop the
others, because a stalled maintenance pass must not take ingestion down with it.
Shutdown is cooperative — an ``asyncio.Event`` the loops check between cycles —
so a stop request drains cleanly rather than tearing work off mid-flight.
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from typing import TYPE_CHECKING, Any

import structlog

from paa.models.base import redact

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence
    from datetime import datetime

    from paa.ambient import (
        ChannelAdapter,
        Digest,
        IntakePolicy,
        RuleMatcher,
        SendResult,
        TelegramAdapter,
    )
    from paa.ambient.notify import PushNotifier, PushOutcome
    from paa.config import AmbientSettings
    from paa.context.allocator import AllocationResult
    from paa.core.types import EligibilityDecidedPayload, TriggerReceivedPayload
    from paa.ledger.events import LedgerEvent
    from paa.ledger.watchdog import StallVerdict
    from paa.memory.creator import MemoryCreator
    from paa.memory.curator import CurationPhase, CurationReport
    from paa.retention.sweeper import RetentionReport
    from paa.runtime import Runtime

__all__ = ["Daemon"]

log = structlog.get_logger(__name__)

# F05: the cooperative-drain grace for ``stop()``. In-flight ``run(cid)``
# work gets this long to finish after the stop event is set before any
# straggler is cancelled; a module constant (not a settings field) because
# it is a shutdown-liveness bound, not policy, and tests can monkeypatch it
# short.
_DRAIN_GRACE_SECONDS = 30.0


class Daemon:
    """Runs the runtime's background loops until stopped."""

    def __init__(
        self,
        runtime: Runtime,
        *,
        dispatch_interval: float = 0.5,
        ingestion_interval: float = 1.0,
        maintenance_interval: float = 6 * 3600.0,
        reflection_poll_interval: float = 3600.0,
        allocation_interval: float = 60.0,
        ambient_interval: float = 30.0,
        ambient_adapters: Sequence[ChannelAdapter] | None = None,
        ambient_rule_matcher: RuleMatcher | None = None,
        ambient_policy: IntakePolicy | None = None,
        telegram_adapter: TelegramAdapter | None = None,
        watchdog_interval: float = 60.0,
        watchdog_stale_after_s: float = 300.0,
        watchdog_clock: Callable[[], datetime] | None = None,
        notifier: PushNotifier | None = None,
        claim_batch: int = 4,
    ) -> None:
        self._rt = runtime
        self._dispatch_interval = dispatch_interval
        self._ingestion_interval = ingestion_interval
        self._maintenance_interval = maintenance_interval
        self._reflection_poll_interval = reflection_poll_interval
        # PLAN:integration-fix:P007 (ADR-0036) — the allocation tick cadence.
        # DECISION: 60s, between the ingestion cadence (1s, claim-based) and
        # the reflection poll (1h). It is advisory only — the gatherer ranks
        # without it — so a minute-scale cadence costs nothing and a hot
        # 1 Hz claim over an operator-fed queue would wake the loop needlessly.
        self._allocation_interval = allocation_interval
        self._ambient_interval = ambient_interval
        self._telegram_adapter = telegram_adapter
        self._ambient_adapters: tuple[ChannelAdapter, ...] | None = (
            tuple(ambient_adapters) if ambient_adapters is not None else None
        )
        self._ambient_rule_matcher: RuleMatcher | None = ambient_rule_matcher
        self._ambient_policy: IntakePolicy | None = ambient_policy
        self._next_digest_at: datetime | None = None
        self._last_digest_at: datetime | None = None
        self._watchdog_interval = watchdog_interval
        self._watchdog_stale_after_s = watchdog_stale_after_s
        self._watchdog_clock = watchdog_clock
        self._notifier = notifier
        self._last_stalled_cid: str | None = None
        self._claim_batch = claim_batch
        # PLAN:integration-fix:P013: serialises the curator prune tick
        # (maintenance loop) against the weekly reflection pass (reflection
        # loop), so the playbook write never runs parallel to a prune.
        self._curation_lock = asyncio.Lock()
        self._curate_next_phase: CurationPhase | None = None
        # First-tick preview flag (REV R-W2-002): the first curator tick is a
        # dry-run preview; later ticks delete. In-memory only — a daemon
        # restart previews again (documented limit, R-W2-005).
        self._curate_preview_done: bool = False
        # Same first-tick preview discipline for the retention tick (T-306):
        # the first retention pass in this daemon's lifetime is a dry-run
        # report even when the operator has flipped
        # ``RetentionSettings.dry_run`` off — the deletes then run from the
        # second tick on. In-memory only; a daemon restart previews again.
        self._retention_preview_done: bool = False
        self._stop = asyncio.Event()
        self._tasks: list[asyncio.Task[None]] = []

    async def start(self) -> None:
        """Run boot recovery, then launch the loops. Returns once they're running."""
        await self._rt.boot_recovery()
        self._stop.clear()
        self._tasks = [
            asyncio.create_task(self._supervise("dispatch", self._dispatch_loop)),
            asyncio.create_task(self._supervise("ingestion", self._ingestion_loop)),
            asyncio.create_task(self._supervise("maintenance", self._maintenance_loop)),
            asyncio.create_task(self._supervise("reflection", self._reflection_loop)),
            asyncio.create_task(self._supervise("allocation", self._allocation_loop)),
            asyncio.create_task(self._supervise("ambient", self._ambient_loop)),
            asyncio.create_task(self._supervise("watchdog", self._watchdog_loop)),
        ]
        log.info("daemon.started", loops=len(self._tasks), cleanup=_SCRATCH_CLEANUP_NOTE)

    async def stop(self) -> None:
        """Signal shutdown and wait for the loops to drain."""
        self._stop.set()
        # F05: cooperative drain — give in-flight work (a multi-step
        # ``self._rt.run(cid)``) the grace period to finish instead of tearing
        # it off mid-flight with an immediate cancel (a CancelledError inside
        # an in-flight run is exactly the tear the module docstring says does
        # not happen, and ``_claim_and_run``'s ``except Exception`` cannot
        # catch it). Loops between cycles exit immediately (``_sleep`` wakes
        # on the stop event), so the grace only ever delays shutdown when real
        # work is in flight; only stragglers still running after the grace are
        # cancelled, so ``stop()`` always returns. A torn-off straggler's
        # claim lapses and the dispatch-cycle reap + boot sweep redeliver it
        # (F01/F02).
        if self._tasks:
            done, pending = await asyncio.wait(self._tasks, timeout=_DRAIN_GRACE_SECONDS)
            for task in pending:
                task.cancel()
            for task in (*done, *pending):
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        self._tasks = []
        log.info("daemon.stopped")

    async def run_forever(self) -> None:
        """Start and block until stopped (the ``paa serve`` daemon path)."""
        await self.start()
        try:
            await self._stop.wait()
        finally:
            await self.stop()

    # -- supervision -------------------------------------------------------

    async def _supervise(self, name: str, loop: Callable[[], Awaitable[None]]) -> None:
        """Run a loop, restarting it on unexpected error so one failing loop
        cannot silently take the daemon down."""
        while not self._stop.is_set():
            try:
                await loop()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.error("daemon.loop_crashed", loop=name, error=redact(str(exc)))
                await self._sleep(1.0)

    async def _sleep(self, seconds: float) -> None:
        """Sleep that wakes early on shutdown."""
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._stop.wait(), timeout=seconds)

    # -- loops -------------------------------------------------------------

    async def _dispatch_loop(self) -> None:
        while not self._stop.is_set():
            claimed = await self._claim_and_run()
            # If nothing was waiting, back off; if we drained a batch, loop hot.
            await self._sleep(0 if claimed else self._dispatch_interval)

    async def _claim_and_run(self) -> int:
        """Claim queued tasks and run the batch concurrently (issue #406)."""
        if self._rt.queue is None:
            # No queue backend: nothing to drain. Sleep out the interval.
            await self._sleep(self._dispatch_interval)
            return 0

        from paa.storage.queue.base import StreamName

        # F01/F02: reap expired claims at the top of every dispatch pass,
        # before the claim. Reaping is a single cheap conditional UPDATE that
        # returns lapsed claims to ``ready`` with their attempts bump, so a
        # claim stranded by a crash (or a double failure) is redelivered and
        # poison messages can actually reach the dead-letter ceiling instead
        # of inflating the ``depth()`` that feeds backpressure and
        # load-shedding forever. Defensive: a reap failure is logged and the
        # claim attempt still runs — the supervisor would otherwise restart
        # the loop and re-lose the cycle.
        try:
            await self._rt.queue.reclaim_expired()
        except Exception as exc:
            log.warning("daemon.reclaim_failed", error=redact(str(exc)))

        messages = await self._rt.queue.claim(
            StreamName.ORCHESTRATOR_CORE, "daemon", limit=self._claim_batch
        )
        # #406: the claimed batch runs concurrently, not one-after-another.
        # Each message's run/ack pair becomes its own task and the pass
        # gathers them: four independent lineages — each with its own
        # correlation id and ledger lineage — no longer serialise into 4x
        # the latency of the slowest sandbox step. A failing lineage nacks
        # only its own message (the per-message handler catches its own
        # run failures), so one poison payload cannot cost its batch-mates
        # their settlement. The claim limit is the concurrency bound: one
        # pass holds at most ``claim_batch`` messages and awaits the whole
        # batch before claiming again, so a semaphore sized to match it
        # could never block — and the model router's own
        # ``max_concurrent_streams`` semaphore still bounds concurrent
        # model calls across the lineages (RFC §6.2's memory bound).
        runs = [asyncio.create_task(self._run_claimed(msg)) for msg in messages]
        outcomes = await asyncio.gather(*runs, return_exceptions=True)
        # Log every failing outcome before raising the first: a substrate
        # that refuses one settlement (SQLite under disk pressure) usually
        # refuses several in the same batch, and raising on the first would
        # leave the rest unlogged and undiagnosable. Raising still surfaces
        # only the first failure to the supervisor — exactly as the
        # sequential loop did, after the batch has drained so the restart
        # orphans no half-run task; each failed message's claim lapses and
        # the next pass's reap redelivers it (F01/F02).
        failure: BaseException | None = None
        for msg, outcome in zip(messages, outcomes, strict=True):
            if not isinstance(outcome, BaseException):
                continue
            # Only a settlement refusal or a cancellation can reach here:
            # the per-message handler catches every run failure and nacks
            # its own message, so what lands in ``outcomes`` is the queue
            # refusing an ack/nack, or the batch task itself being cancelled.
            log.error(
                "daemon.batch_settlement_failed",
                message_id=msg.id,
                error=redact(str(outcome)),
            )
            if failure is None:
                failure = outcome
        if failure is not None:
            raise failure
        return len(messages)

    async def _ingestion_loop(self) -> None:
        creator = self._memory_creator()
        while not self._stop.is_set():
            processed = 0
            if creator is not None:
                try:
                    report = await creator.run_batch(limit=25)
                    processed = report.claimed
                except Exception as exc:
                    log.error("daemon.ingestion_failed", error=redact(str(exc)))
                # C02: drain the pending-embedding backlog after each batch.
                # drain_pending_embeddings never flips facts to terminal
                # ``failed`` on sink errors, but isolate the call so a
                # substrate hiccup cannot stall ingestion.
                try:
                    await creator.drain_pending_embeddings()
                except Exception as exc:
                    log.error("daemon.embedding_drain_failed", error=redact(str(exc)))
            await self._sleep(0 if processed else self._ingestion_interval)

    async def _maintenance_loop(self) -> None:
        # Wait one interval before the first pass — a fresh boot has nothing to
        # curate, and running heavy maintenance during startup would compete
        # with recovery. The cadence is this loop's own maintenance_interval
        # (6h default); MemorySettings.decay_sweep_interval_hours and
        # curation_window_start_hour are not wired here (see C06 scope).
        await self._sleep(self._maintenance_interval)
        while not self._stop.is_set():
            try:
                # PLAN:integration-fix:P013: the curation lock serialises
                # the prune tick against the weekly reflection pass (which
                # acquires the same lock) — never parallel; reflection runs
                # after the prune completes.
                async with self._curation_lock:
                    await self._run_curation_tick()
            except Exception as exc:
                log.error("daemon.maintenance_failed", error=redact(str(exc)))
            # T-306 (spec §6.2): the retention tick runs after curation, in
            # its own supervisor-visible try — a failing retention phase must
            # never cost the next curation tick, and vice versa. Outside the
            # curation lock on purpose: retention never touches
            # hot_serving_active_facts, so it cannot interleave with the
            # curator's own DELETE phases on that table (INV-10's design).
            try:
                await self._run_retention_tick()
            except Exception as exc:
                log.error("daemon.retention_failed", error=redact(str(exc)))
            await self._sleep(self._maintenance_interval)

    async def _reflection_loop(self) -> None:
        # PLAN:integration-fix:P013 — the weekly reflection loop, supervised
        # like the others. Unlike maintenance it does not sleep first: with
        # no last-run marker the pass is due immediately, so the first
        # iteration checks (and on first boot, runs) before any sleep. The
        # delay after each check is then the time until the next due point
        # (or the poll interval while disabled / after a failure), so the
        # loop fires once per weekly interval instead of tight-looping.
        while not self._stop.is_set():
            try:
                await self._run_reflection_tick()
            except Exception as exc:
                log.error("daemon.reflection_failed", error=redact(str(exc)))
            await self._sleep(self._reflection_delay_seconds())

    async def _run_reflection_tick(self, *, now: datetime | None = None) -> bool:
        """Run one weekly reflection pass if due; return whether it ran.

        The pass is gated by ``ReflectionSettings.enabled`` and the
        file-based last-run marker (see :mod:`paa.improvement.reflection`).
        ``run_weekly`` itself guards each domain's playbook write against
        ``VaultConflictError`` (skipped + logged per rule), so a fenced
        human edit never aborts the tick; any other failure propagates to
        the loop, which logs it and keeps the daemon alive. The marker is
        written only after the pass completes, so a crash mid-pass leaves
        no marker and the next tick re-runs.
        """
        settings = self._rt.settings
        if not settings.reflection.enabled:
            return False
        from paa.improvement.reflection import (
            ReflectionEngine,
            reflection_health,
            write_reflection_last_run,
        )
        from paa.storage.relational.database import utc_now

        when = now or utc_now()
        if not reflection_health(settings.home, enabled=True, now=when)["due"]:
            return False
        # Ordering (plan §J): the pass acquires the curation lock the
        # maintenance loop holds around its prune tick, so the weekly
        # playbook write runs after the prune, never parallel to it.
        async with self._curation_lock:
            engine = ReflectionEngine(self._rt.ledger, vault_path=settings.storage.vault_path)
            report = await engine.run_weekly(now=when)
            write_reflection_last_run(settings.home, when)
        log.info(
            "daemon.reflection_completed",
            domains=len(report.domains),
            rules_written=len(report.rules_written),
        )
        return True

    async def _allocation_loop(self) -> None:
        # PLAN:integration-fix:P007 — the attention-allocation loop, supervised
        # like the reflection loop. The tick itself is gated by
        # ``AllocatorSettings.enabled`` (default ``False``), so a deployment
        # that never sets the field pays only one early-return per interval
        # and the ``workers:alloc`` queue is never claimed.
        while not self._stop.is_set():
            try:
                await self._run_allocation_tick()
            except Exception as exc:
                log.error("daemon.allocation_failed", error=redact(str(exc)))
            await self._sleep(self._allocation_interval)

    async def _run_allocation_tick(self) -> AllocationResult | None:
        """Run one attention-allocation pass; return its result or ``None``.

        Gated by ``AllocatorSettings.enabled`` and delegated to
        :meth:`ChiefOrchestrator.run_allocation` (chain: daemon ->
        orchestrator -> :func:`paa.context.allocator.allocate_attention`),
        which guards the queue claim itself: a down queue degrades to an
        ``underfed`` result, never a raise (R-W4-007), and claim-failure
        underfed semantics are preserved here because the result is logged,
        never reinterpreted. The curation lock serialises the pass after the
        maintenance prune exactly like the reflection tick (never parallel
        to it). A tick failure propagates to :meth:`_allocation_loop`, which
        logs ``daemon.allocation_failed`` and keeps the daemon alive.
        """
        settings = self._rt.settings
        if not settings.allocator.enabled:
            return None
        async with self._curation_lock:
            result = await self._rt.orchestrator.run_allocation(
                settings=self._rt.settings.allocator
            )
        log.info(
            "daemon.allocation_completed",
            outcome=result.outcome,
            claimed=result.claimed,
            scored=result.scored,
            poisoned=result.poisoned,
            emitted=result.emitted,
            notified=result.notified,
            acked=result.acked,
            nacked=result.nacked,
        )
        return result

    async def _ambient_loop(self) -> None:
        # ADR-0061 / issue #425 — the ambient intake loop, supervised like
        # allocation. Gated by ``AmbientSettings.enabled`` (default ``False``),
        # so a disabled deployment pays one early-return per interval without
        # polling any adapter, journaling, or touching the network.
        while not self._stop.is_set():
            try:
                await self._run_ambient_tick()
            except Exception as exc:
                log.error("daemon.ambient_failed", error=redact(str(exc)))
            await self._sleep(self._ambient_interval)

    def _resolved_ambient_adapters(self) -> tuple[ChannelAdapter, ...]:
        """Return injected adapters or construct the default Telegram + Schedule pair."""
        if self._ambient_adapters is not None:
            return self._ambient_adapters
        from paa.ambient import ScheduleAdapter

        tg = self._telegram_adapter or _default_telegram_adapter(self._rt.settings.ambient)
        self._telegram_adapter = tg
        self._ambient_adapters = (tg, ScheduleAdapter())
        return self._ambient_adapters

    async def _send_ambient_notification(self, message: str) -> SendResult:
        """Route one outbound ambient message through the Telegram adapter."""
        from paa.ambient import TRANSPORT_ERROR, SendResult, TelegramAdapter

        adapter = self._telegram_adapter
        if adapter is None:
            for candidate in self._resolved_ambient_adapters():
                if isinstance(candidate, TelegramAdapter):
                    adapter = candidate
                    break
        if adapter is None:
            adapter = _default_telegram_adapter(self._rt.settings.ambient)
        try:
            result = await asyncio.to_thread(adapter.send, message)
        except Exception as exc:
            log.warning("daemon.ambient_notification_failed", error=redact(str(exc)))
            return SendResult(delivered=False, reason=TRANSPORT_ERROR)
        if result.delivered:
            log.info("daemon.ambient_notification_sent")
        else:
            log.info("daemon.ambient_notification_refused", reason=result.reason)
        return result

    async def _run_ambient_tick(self, *, now: datetime | None = None) -> int:
        """Poll adapters, journal decisions, push eligible cases, and fold digests.

        Returns the number of triggers processed in this tick. While
        ``AmbientSettings.enabled`` is ``False``, returns ``0`` without polling
        any adapter, appending to the ledger, or sending any notification.
        """
        settings = self._rt.settings.ambient
        if not settings.enabled:
            return 0

        from datetime import UTC, datetime

        from paa.ambient import (
            CHANNEL_UNCONFIGURED,
            DECISION_TASK_CREATED,
            IntakePolicy,
            build_digest,
            build_rule_matcher,
            evaluate,
            next_digest_run,
            should_push,
        )
        from paa.core.types import EventType
        from paa.ledger.events import LedgerEvent

        when = now if now is not None else datetime.now(UTC)
        # #431 declared the rules in ``PAA_AMBIENT__RULES`` and #425 ran the
        # loop; without this the uninjected default was an empty matcher and
        # every configured rule was ignored — each trigger refused as
        # ``refused_no_matching_rule``. The injected matcher stays the seam
        # tests and embeddings use; the operator's rows are the product's.
        matcher = (
            self._ambient_rule_matcher
            if self._ambient_rule_matcher is not None
            else build_rule_matcher(settings)
        )
        policy = (
            self._ambient_policy
            if self._ambient_policy is not None
            else IntakePolicy()
        )
        processed = 0
        for adapter in self._resolved_ambient_adapters():
            try:
                triggers = await asyncio.to_thread(adapter.poll)
            except Exception as exc:
                log.warning(
                    "daemon.ambient_poll_failed",
                    channel=adapter.channel,
                    error=redact(str(exc)),
                )
                continue
            for payload in triggers:
                decision = evaluate(payload, settings, matcher, policy, now=when)
                cid = _trigger_lineage(payload.trigger_id)
                received = await self._rt.ledger.append(
                    LedgerEvent.create(
                        cid,
                        EventType.TRIGGER_RECEIVED,
                        payload=payload.to_received().to_payload(),
                        attempt=0,
                        discriminator=f"trigger:{payload.trigger_id}:received",
                    )
                )
                await self._rt.ledger.append(
                    LedgerEvent.create(
                        cid,
                        EventType.ELIGIBILITY_DECIDED,
                        payload=decision.to_event_payload().to_payload(),
                        attempt=0,
                        discriminator=f"trigger:{payload.trigger_id}:decided",
                        causation_id=received.event_id,
                    )
                )
                processed += 1
                if (
                    decision.decision == DECISION_TASK_CREATED
                    and decision.requires_approval
                    and should_push("needs_approval", settings, now=when)
                ):
                    await self._send_ambient_notification(
                        f"PAA approval required: {payload.trigger_id} "
                        f"({decision.mandate_template_ref})"
                    )

        if settings.digest_times:
            if self._next_digest_at is None:
                self._next_digest_at = next_digest_run(settings, when)
                self._last_digest_at = when
            elif when >= self._next_digest_at:
                since = self._last_digest_at or datetime.min.replace(tzinfo=UTC)
                rows = await self._rt.ledger.events_since(
                    since,
                    event_types=(
                        EventType.TRIGGER_RECEIVED,
                        EventType.ELIGIBILITY_DECIDED,
                    ),
                )
                parsed = [
                    item
                    for row in rows
                    if (item := _parse_ambient_event(row)) is not None
                ]
                digest = build_digest(parsed, generated_at=when)
                result = await self._send_ambient_notification(_format_digest(digest))
                if result.delivered or result.reason == CHANNEL_UNCONFIGURED:
                    self._last_digest_at = when
                    self._next_digest_at = next_digest_run(settings, when)

        return processed

    def _reflection_delay_seconds(self, *, now: datetime | None = None) -> float:
        """How long the reflection loop sleeps before its next check.

        Not due (fresh marker) -> the time remaining until the weekly due
        point. Due (a failed tick left no marker, or the marker aged out
        between checks) or disabled -> the poll interval, so a retry happens
        within the hour and an operator enabling the flag takes effect
        without a daemon restart.
        """
        settings = self._rt.settings
        if not settings.reflection.enabled:
            return self._reflection_poll_interval
        from paa.improvement.reflection import (
            REFLECTION_INTERVAL_DAYS,
            reflection_last_run_age_days,
        )

        age = reflection_last_run_age_days(settings.home, now=now)
        if age is None or age > REFLECTION_INTERVAL_DAYS:
            return self._reflection_poll_interval
        return max(0.0, (REFLECTION_INTERVAL_DAYS - age) * 86400.0)

    # -- collaborators -----------------------------------------------------

    def _memory_creator(self) -> MemoryCreator | None:
        """Build the memory creator, or ``None`` when it cannot be built.

        ``None`` is not a daemon failure: the ingestion loop then has nothing
        to drain, and the dispatch and maintenance loops carry on regardless.
        """
        try:
            from paa.memory.creator import MemoryCreator

            return self._rt.memory_creator or MemoryCreator(self._rt.db)
        except Exception as exc:
            log.warning("daemon.memory_creator_unavailable", error=redact(str(exc)))
            return None

    def _archive_writer(self) -> Any:
        """The decay-eviction archive writer: the cold-lake signals recorder.

        INV-10 F-2's fix: evicted facts are compressed to a one-line
        ``memory_eviction`` signal in the cold lake *before* deletion, so the
        decay docstring's "nothing is truly lost" is what production does.
        The recorder needs the shared db and a blob store; the store comes
        from the same factory as :meth:`_cold_lake_store`, built once per
        tick (a maintenance-tick cadence, not a hot path). Degrade to
        ``None`` — never raise — on an unavailable lake: the curator's decay
        phase then deletes without summaries exactly as it did before this
        wiring existed, and the warning below says so.
        """
        try:
            from paa.storage.coldlake import get_blob_store
            from paa.storage.coldlake.signals import SignalRepository

            cas = get_blob_store(self._rt.settings.storage)
            return SignalRepository(self._rt.db, cas)
        except Exception as exc:
            log.warning("daemon.archive_writer_unavailable", error=redact(str(exc)))
            return None

    async def _run_retention_tick(self) -> RetentionReport | None:
        """Run one retention sweep (spec §6.2, T-306), gated and previewed.

        Gated by ``RetentionSettings.enabled`` (off = exactly today's
        behaviour); first tick in a daemon's lifetime is a forced dry-run
        preview (the curator's own discipline — these deletes run for the
        first time in production); later ticks follow the operator's
        ``dry_run``. The preview is consumed only when the report's summed
        domain errors are zero: the sweeper never raises (failures are
        isolated into ``report.<domain>.errors``), so a domain erroring on
        every tick keeps the daemon in preview — the curation tick's own
        ``completed_fully and errors == 0`` gate, mirrored — and logs
        ``daemon.retention_preview_incomplete`` so the liveness trap is
        visible rather than silent. Observability mirrors curation: one
        ``daemon.retention_started`` and one ``daemon.retention_completed``
        per tick, carrying the full ``RetentionReport.summary()`` — preview
        counts are would-delete counts.

        The sweeper is built from the runtime's own parts: the shared db,
        the queue (``None``-able — a degraded tick reports it and moves on,
        like every optional backend here), the runs repository, the cold-lake
        blob store (the same factory the runtime's recovery wiring uses,
        degrade-never-raise), and ``home`` for the vacuum marker. A raising
        sweep propagates to the maintenance loop, which logs
        ``daemon.retention_failed`` and keeps the daemon alive.
        """
        from paa.retention import RetentionSweeper

        settings = self._rt.settings.retention
        if not settings.enabled:
            return None
        dry_run = settings.dry_run or not self._retention_preview_done
        log.info("daemon.retention_started", dry_run=dry_run)
        sweeper = RetentionSweeper(
            self._rt.db,
            settings,
            queue=self._rt.queue,
            runs=self._rt.runs,
            blob_store=self._cold_lake_store(),
            home=self._rt.settings.home,
        )
        report = await sweeper.sweep(dry_run=dry_run)
        domain_errors = sum(
            domain.errors
            for domain in (
                report.queue_done,
                report.queue_dead,
                report.recovery_marks,
                report.execution_runs,
                report.cold_lake,
                report.db_maintenance,
            )
        )
        if dry_run and domain_errors == 0:
            # Consume the preview after a tick whose every domain succeeded —
            # the curation tick's own gate (``completed_fully and
            # errors == 0``) mirrored. The sweeper never raises: a failing
            # domain is isolated into ``report.<domain>.errors``, so "returned
            # without raising" says nothing about whether the preview was
            # clean, and a domain erroring on every tick would otherwise
            # graduate the tick to wet without that domain ever having
            # previewed cleanly — preview-forever is the safe direction, and
            # the warning below makes it visible. With the operator's own
            # ``dry_run`` still set the ticks stay dry anyway (the class-level
            # flag governs); once it is flipped off, the next tick runs wet.
            self._retention_preview_done = True
        elif dry_run:
            log.warning("daemon.retention_preview_incomplete", errors=domain_errors)
        log.info("daemon.retention_completed", **report.summary())
        return report

    def _cold_lake_store(self) -> Any:
        """The cold-lake blob store, degrade-never-raise.

        The same factory the runtime's recovery wiring uses
        (``_try_blob_store``); a second instance over the same directory is
        the intended use (the CAS is stateless over its root). Unavailable
        here means the retention tick sweeps the DB domains and reports the
        cold-lake domain degraded — never a failed boot.
        """
        try:
            from paa.storage.coldlake import get_blob_store

            return get_blob_store(self._rt.settings.storage)
        except Exception as exc:
            log.warning("daemon.cold_lake_unavailable", error=redact(str(exc)))
            return None

    async def _run_curation_tick(self) -> CurationReport | None:
        """Run one curation pass, degrading to a bare decay sweep if needed.

        C04: the daemon maintenance loop schedules ``MemoryCurator`` so decay,
        prune-edges, consolidate, orphans, reconcile-vectors, and analyze
        actually execute in production. The curator's own ``run_maintenance``
        budget/resume contract is preserved: the budget is the existing
        ``MemorySettings.curation_max_runtime_hours`` (2.0h default, no new
        config), and a budget-stopped pass records ``stopped_early_at`` in
        ``self._curate_next_phase`` so the next tick resumes there instead of
        restarting at DECAY and starving later phases.

        Budget wording matters (REV R-W2-005): the budget is checked
        *between* phases, never inside one, so the worst-case wall time is
        the budget plus the longest single phase duration — it is not a hard
        7200s cap. Resume is in-memory only: a daemon restart drops the
        cursor back to DECAY and previews again; a zero or tiny budget will
        keep stopping at the same phase (no progress is made until a tick
        has budget left for that phase). An invalid ``start_phase`` is reset
        to DECAY inside ``run_maintenance`` with a warning, so a stale
        cursor cannot wedge every later tick.

        Wiring is read from the real runtime: settings from
        ``runtime.settings.memory`` and the vector store from
        ``runtime.vector_store`` (``None``-able by the degrade-never-raise
        factory — reconcile then no-ops). The archive writer is the
        cold-lake signals recorder built over the same blob-store factory
        (T-306's fix for INV-10 F-2: the old wiring resolved
        ``getattr(runtime, "archive_writer", None)`` — an attribute Runtime
        never exposed — so every production eviction deleted without the
        cold-lake summary the decay docstring promises; the recorder speaks
        exactly the ``record(channel=..., raw_payload=..., external_id=...)``
        protocol ``_archive_batch`` calls, and its ``(channel,
        external_id)`` idempotency means a repeated eviction of the same
        fact id is a no-op, not a duplicate row). A recorder that cannot be
        built (an unreachable S3 lake) warns and degrades to ``None`` — the
        eviction path then behaves as it did before this fix, visibly. The
        decay phase still runs inside the curator.

        R3 safety: the delete phases run for the first time in production, so
        the first tick is a dry-run preview — counts are logged, nothing is
        deleted — and later ticks delete. Every tick is observable —
        ``daemon.curation_started`` and ``daemon.curation_completed`` carry
        the budget and the full ``CurationReport.summary()`` counts (preview
        counts are would-delete counts). If curator construction fails,
        the tick falls back to a bare ``DecaySweeper.sweep()`` with a warning,
        and the fallback honours the same preview discipline: its sweep is
        ``dry_run`` on the first tick and it consumes the preview flag after
        that successful preview, so the next tick deletes. A fallback sweep
        that raises propagates to the loop and does not consume the preview.
        A ``run_maintenance`` exception is never masked by a fallback sweep
        (that would double-run decay); it propagates to the loop, which logs
        ``daemon.maintenance_failed`` and keeps the daemon alive. This tick
        runs in the maintenance task only — never inline in ingestion.

        Liveness trade-off (R-W4-002): ``MemoryCurator.run_maintenance``
        isolates failures per phase (``report.errors`` increments and the
        loop continues), while ``CurationReport.completed_fully`` is false
        whenever a phase errors. The daemon additionally gates the preview
        flag on ``completed_fully and errors == 0`` as a defensive invariant.
        One permanently-erroring phase
        therefore blocks every delete forever (preview-forever, the safe
        direction): ``CurationReport`` carries no per-phase outcome fields,
        so the daemon cannot know whether the DECAY phase itself previewed
        cleanly or was the one that errored, and relaxing to
        ``completed_fully``-only could delete phases that were never
        successfully previewed. The incomplete preview is logged loudly
        (``daemon.curation_preview_incomplete``) with the full summary;
        the proper recovery (per-phase tracking) needs a curator.py report
        field and is out of this wave's write-set. Budget stops are distinct:
        they resume cleanly via ``_curate_next_phase`` and can still
        complete on a later tick.
        """
        settings = self._rt.settings.memory
        budget = settings.curation_max_runtime_hours * 3600.0
        dry_run = not self._curate_preview_done
        try:
            from paa.memory.curator import MemoryCurator

            curator = MemoryCurator(
                self._rt.db,
                settings=settings,
                cost_gate=self._rt.settings.cost_gate,
                vector_store=self._rt.vector_store,
                archive_writer=self._archive_writer(),
            )
        except Exception as exc:
            log.warning("daemon.curator_unavailable", error=redact(str(exc)))
            from paa.memory.decay import DecaySweeper

            # FINAL-02: forward the injected runtime settings' explicit floor
            # exactly as the curator path does (curator.py:135), instead of
            # letting DecaySweeper fall back to the global singleton. An
            # unset (None) floor still defers to the global read inside
            # DecaySweeper, so default deployments are byte-identical;
            # without this the fallback tick would silently mix settings
            # sources whenever the runtime Settings differ from the global.
            await DecaySweeper(
                self._rt.db,
                prune_confidence_floor=settings.explicit_prune_floor(),
            ).sweep(dry_run=dry_run)
            if dry_run:
                # R-W4-001: consume the preview after a *successful* fallback
                # preview so the next tick deletes. Without this a permanently
                # broken curator degraded to preview-forever (retention never
                # ran). Each fallback tick already warns via
                # ``curator_unavailable`` above, and the sweep logs its
                # would-delete counts, so the operator sees every fallback
                # tick. A raising sweep propagates and never reaches here, so
                # the preview is only consumed on success.
                self._curate_preview_done = True
            return None
        phase = self._curate_next_phase
        log.info(
            "daemon.curation_started",
            budget_seconds=budget,
            start_phase=phase.value if phase is not None else None,
            dry_run=dry_run,
        )
        report = await curator.run_maintenance(
            budget_seconds=budget, start_phase=phase, dry_run=dry_run
        )
        self._curate_next_phase = report.stopped_early_at
        if report.completed_fully and report.errors == 0:
            self._curate_preview_done = True
        elif dry_run:
            # R-W4-002: the preview was not fully previewed (budget stop or a
            # phase error). Stay in preview — the safe direction — but make
            # the liveness trap visible instead of silent: without this line a
            # permanently-erroring phase blocks deletes with no daemon-level
            # signal beyond the per-tick summary carried in
            # ``daemon.curation_completed`` below.
            log.warning(
                "daemon.curation_preview_incomplete",
                dry_run=dry_run,
                completed_fully=report.completed_fully,
                errors=report.errors,
                stopped_early_at=(
                    report.stopped_early_at.value if report.stopped_early_at else None
                ),
            )
        log.info("daemon.curation_completed", dry_run=dry_run, **report.summary())
        return report

    # -- dispatch helpers ---------------------------------------------------

    async def _run_claimed(self, msg: Any) -> None:
        """Run one claimed message and settle it — the per-task body of #406.

        The body of the old sequential for-loop in :meth:`_claim_and_run`,
        lifted out unchanged so the whole batch can run as concurrent tasks
        without disturbing a line of the settlement contract:

        * a payload without a ``correlation_id`` can never be run — logged
          and nacked into the dead-letter store, never silently acked (F06);
        * a run that raises is logged and nacked with the growing backoff
          computed from the claim snapshot's ``attempts`` (F07), so only
          *this* message is retried — its batch-mates settle independently;
        * the ack lands only after its own run completes, in its own task,
          so completion order — not claim order — decides which settlement
          lands first. Safe because every lineage is its own ledger lineage:
          delivery is at-least-once (``queue/base.py``), and a redelivery
          of a lineage whose run already completed is re-run as a no-op —
          the property ``tests/daemon/test_intake_exactly_once.py`` pins.

        ``msg`` is deliberately ``Any`` rather than
        ``paa.storage.queue.base.QueueMessage``: the runtime's own queue
        seam is ``Any`` (``Runtime.queue``), this module reaches the queue
        only through that seam, and a top-of-file import for one annotation
        would renumber every ``daemon.py:NNN`` citation the docs lock pins
        below it (the reason ``StreamName`` is imported at call scope).
        """
        cid = msg.payload.get("correlation_id")
        try:
            if not cid:
                # F06: a claimed message without a correlation_id can
                # never be run — log it and nack it so the queue's
                # delivery-attempt budget parks it in the inspectable
                # dead-letter store instead of silently acking it away
                # (the only silent drop path in this loop, firing exactly
                # on payload corruption, which is when a trace matters).
                log.warning(
                    "daemon.message_dropped", message_id=msg.id, stream=msg.stream
                )
                await self._rt.queue.nack(msg.id, "missing correlation_id")
                return
            await self._rt.run(cid)
            await self._rt.queue.ack(msg.id)
        except Exception as exc:
            redacted_error = redact(str(exc))
            log.error("daemon.task_failed", correlation_id=cid, error=redacted_error)
            # #433: the failure push rides the per-message handler, so a
            # batch-mate's failure is reported once per failed lineage
            # whichever task settles first.
            await self._emit_push(
                "failure",
                f"Task {cid} failed: {redacted_error}",
                correlation_id=str(cid),
            )
            # F07: growing backoff from the claim snapshot's attempts
            # field (1s -> 2s -> 4s ..., capped at 60s) so a
            # deterministically failing task is no longer re-claimed and
            # fully re-run back-to-back at zero delay until the ceiling.
            # The missing-cid nack above keeps the default 0: it never
            # re-runs anything, so its only cost is the bounded attempt
            # bookkeeping on the way to the DLQ.
            await self._rt.queue.nack(
                msg.id,
                redacted_error,
                retry_delay_seconds=min(60.0, 2.0 ** min(msg.attempts, 6)),
            )

    # -- watchdog & ambient push (issue #433, ADR-0061 §6) -----------------

    async def _watchdog_loop(self) -> None:
        """Periodic ledger-stall watchdog loop (issue #433, ADR-0061 §6).

        Sleeps one interval before the first check so boot recovery and
        initial dispatch settle before judging any open lineage stalled.
        """
        await self._sleep(self._watchdog_interval)
        while not self._stop.is_set():
            try:
                await self._run_watchdog_tick()
            except Exception as exc:
                log.error("daemon.watchdog_failed", error=redact(str(exc)))
            await self._sleep(self._watchdog_interval)

    async def _run_watchdog_tick(self) -> StallVerdict | None:
        """Run one stall-watchdog check and push ``blocked_on_operator`` once per stall."""
        ledger = getattr(self._rt, "ledger", None)
        if ledger is None:
            return None
        from paa.ledger.watchdog import StallWatchdog, WatchdogStatus

        verdict = await StallWatchdog(
            ledger,
            stale_after_s=self._watchdog_stale_after_s,
            now=self._watchdog_clock,
        ).check()
        if verdict.status is WatchdogStatus.STALLED:
            cid = verdict.correlation_id
            if cid != self._last_stalled_cid:
                outcome = await self._emit_push(
                    "blocked_on_operator",
                    f"Watchdog {verdict.render()}",
                    correlation_id=cid,
                )
                # Mark the stall as alerted only when the push actually went
                # out. A marker set before the await would let a tick that
                # lands inside quiet hours (or over a refusing channel:
                # ``channel_unconfigured`` / ``transport_error``) consume
                # the once-per-stall alert, so the blocked_on_operator push
                # would never fire for that stall — with no digest producer
                # running in v1, the alert is dropped, not absorbed. Leaving
                # the marker unset keeps retrying on every tick while the
                # stall persists, and the dedup below still holds once a
                # push succeeds or the stall clears.
                if outcome is not None and outcome.pushed:
                    self._last_stalled_cid = cid
        else:
            self._last_stalled_cid = None
        return verdict

    def _resolve_notifier(self) -> PushNotifier | None:
        """Return the injected/runtime notifier or build the default Telegram one."""
        if self._notifier is not None:
            return self._notifier
        from paa.ambient.notify import PushNotifier, build_default_push_notifier

        shared = getattr(self._rt, "push_notifier", None)
        if isinstance(shared, PushNotifier):
            self._notifier = shared
            return self._notifier
        settings = getattr(self._rt, "settings", None)
        if settings is None:
            return None
        self._notifier = build_default_push_notifier(settings.ambient)
        return self._notifier

    async def _emit_push(
        self,
        case: str,
        message: str,
        *,
        correlation_id: str | None = None,
    ) -> PushOutcome | None:
        """Emit one push event off the event loop without crashing the calling loop."""
        notifier = self._resolve_notifier()
        if notifier is None:
            return None
        try:
            return await notifier.notify_async(
                case,
                message,
                correlation_id=correlation_id,
            )
        except Exception as exc:
            log.warning(
                "daemon.push_error",
                case=case,
                correlation_id=correlation_id,
                error=type(exc).__name__,
            )
            return None

#: Fixed uuid5 namespace for deterministic ambient trigger lineages (ADR-0061
#: / ADR-0008): redelivering the same ``trigger_id`` after a restart derives
#: the exact same lineage and idempotency keys.
_TRIGGER_NAMESPACE = uuid.UUID("58d29a7e-6d31-4f8b-9a44-1b0c5d3e9f20")


def _trigger_lineage(trigger_id: str) -> uuid.UUID:
    """Return the deterministic ledger correlation id for ``trigger_id``."""
    return uuid.uuid5(_TRIGGER_NAMESPACE, trigger_id)


def _parse_ambient_event(
    event: LedgerEvent,
) -> TriggerReceivedPayload | EligibilityDecidedPayload | None:
    """Convert a journaled ledger row into the typed payload ``build_digest`` folds."""
    from datetime import datetime

    from paa.core.types import (
        EligibilityDecidedPayload,
        EventType,
        TriggerReceivedPayload,
    )

    p = event.payload
    if event.event_type is EventType.TRIGGER_RECEIVED:
        return TriggerReceivedPayload(
            trigger_id=str(p["trigger_id"]),
            channel=str(p["channel"]),
            sender=str(p["sender"]),
            sender_known=bool(p["sender_known"]),
            content_digest=str(p["content_digest"]),
            content_preview=str(p["content_preview"]),
            received_at=datetime.fromisoformat(str(p["received_at"])),
            untrusted_source=bool(p["untrusted_source"]),
            v=int(p["v"]),
        )
    if event.event_type is EventType.ELIGIBILITY_DECIDED:
        mandate_id = p.get("mandate_id")
        reason = p.get("reason")
        return EligibilityDecidedPayload(
            trigger_id=str(p["trigger_id"]),
            decision=str(p["decision"]),
            reason=str(reason) if reason is not None else None,
            decided_at=datetime.fromisoformat(str(p["decided_at"])),
            mandate_id=str(mandate_id) if mandate_id is not None else None,
            requires_approval=bool(p["requires_approval"]),
            v=int(p["v"]),
        )
    return None


def _format_digest(digest: Digest) -> str:
    """Render an ambient :class:`Digest` into plain operator briefing text."""
    lines = [
        f"PAA Ambient Digest ({digest.generated_at.isoformat()})",
        (
            f"created={len(digest.created)} refused={len(digest.refused)} "
            f"pending_approvals={len(digest.pending_approvals)} "
            f"undecided={len(digest.undecided)}"
        ),
    ]
    for entry in digest.refused:
        lines.append(
            f"- refused {entry.trigger_id} ({entry.channel}/{entry.sender}): "
            f"{entry.decision} ({entry.reason or 'unspecified'})"
        )
    for created in digest.created:
        marker = " [approval required]" if created in digest.pending_approvals else ""
        lines.append(f"- created {created.trigger_id} -> {created.mandate_id}{marker}")
    for unknown in digest.undecided:
        lines.append(f"- undecided {unknown.trigger_id}")
    return "\n".join(lines)


def _default_telegram_adapter(settings: AmbientSettings) -> TelegramAdapter:
    """Build the default Telegram adapter; unconfigured means no transport."""
    from paa.ambient import HttpxTelegramTransport, TelegramAdapter

    tg = settings.telegram
    transport = (
        HttpxTelegramTransport(bot_token=tg.bot_token)
        if settings.enabled and tg.bot_token
        else None
    )
    return TelegramAdapter(tg, transport=transport)
#: The scratch-cleanup posture the daemon states once, at every startup
#: (issue #412): undeclared-workspace tasks run in per-lineage scratch
#: dirs, each removed when a run ends its lineage (the worker's
#: ``release_scratch``, called from the orchestrator's lineage discard)
#: and LRU-capped inside the worker — so platform /tmp cleanup is the
#: *fallback*, for a dir leaked by a crash between allocation and
#: release, not the owner of the lifecycle. It rides the ``started`` event
#: as a field rather than a second log line — one line swapped for one
#: line shifts nothing — and it is defined here, at the file's tail,
#: beside nothing a doc cites, because daemon.py is cited by line number
#: over a hundred times and an insertion above this point silently
#: renumbers those citations — the same discipline the orchestrator's
#: dispatch tail follows.
_SCRATCH_CLEANUP_NOTE = (
    "per-task scratch dirs are removed when a run ends their lineage and "
    "LRU-capped in the worker; platform /tmp cleanup is the fallback for "
    "a dir leaked by a crash between allocation and release"
)
