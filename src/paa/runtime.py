"""Composition root — the one place the whole runtime is wired together.

Every other module is a part. This is where the parts become a system: it
constructs the ledger, storage substrates, model router, the agent hierarchy and
the orchestrator, hands each collaborator its dependencies, and exposes a single
handle to drive a task from request to commit.

Two design rules make this tractable:

**Everything is injected.** :meth:`Runtime.build` accepts overrides for every
collaborator, so a test can swap a real Qdrant store for a fake, or the model
router for an :class:`~paa.models.EchoProvider`-backed one, without touching the
wiring. The integration suite is the proof this pays off.

**Optional backends degrade, they do not crash.** A minimal install has no
qdrant, no kuzu, no redis. Each is attempted and, on ImportError or connection
failure, replaced by its in-process fallback with a logged warning. The runtime
must boot on a laptop with nothing but the core dependencies installed.

The known interface seam is the model layer. The reasoning agents speak a narrow
:class:`~paa.agents.reasoning.ModelLike` protocol (``complete_structured(prompt,
schema)``); the router speaks ``CompletionRequest`` plus routing context.
:class:`RouterModelAdapter` bridges the two and is the only place that coupling
lives.
"""

from __future__ import annotations

import contextlib
import inspect
import math
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import structlog

from paa.agents.context_agents import PlannerContextBuilder, WorkerContextBuilder
from paa.agents.orchestrator import ChiefOrchestrator, TaskRequest
from paa.agents.policy import PolicyRiskAgent
from paa.agents.reasoning import CriticReviewer, StrategicPlanner, TaskRouter, WorkerCell
from paa.agents.specialists.coding import CodingSpecialist
from paa.config import Settings, get_settings
from paa.core.errors import PaaError
from paa.core.types import (
    ComplexityModality,
    CorrelationId,
    EventType,
    PermissionMode,
    new_correlation_id,
)
from paa.ledger.events import LedgerEvent
from paa.ledger.mandate import (
    Mandate,
    MandateBasis,
    effective_policy_version,
    implicit_mandate,
    require_explicit_mandate,
)
from paa.ledger.recovery import RecoveryEngine, RecoveryReport
from paa.ledger.store import LedgerStore
from paa.models.base import TurnUsage, redact
from paa.observability import (
    ExecutionRunRepository,
    MetricsRegistry,
    Span,
    Tracer,
    bind_correlation,
)
from paa.pipelines.base import PipelineStatus
from paa.pipelines.registry import DEFAULT_PIPELINE
from paa.storage.relational import get_database
from paa.storage.relational.base import RelationalBackend

if TYPE_CHECKING:
    from paa.agents.base import Agent
    from paa.ledger.replay import TaskProjection
    from paa.models.router import EscalatingModelRouter

__all__ = [
    "CriticValidatorAdapter",
    "RouterModelAdapter",
    "Runtime",
    "TurnUsageRecorder",
]

log = structlog.get_logger(__name__)

#: How long boot waits for the sandbox probe to answer.
#:
#: It has to be **longer than the whole "auto" probe walk**, not merely than
#: one backend's own probe timeout: ``get_sandbox("auto")`` probes
#: sequentially (docker -> WSL -> subprocess), and the Docker and WSL
#: healthchecks bound themselves at 20s and 15s respectively, so the walk can
#: legitimately spend ~35s before any backend gives out. An outer bound below
#: that sum would cancel the *inner* wait mid-walk — and a cancelled probe
#: leaves the daemon child it started running (neither backend kills its child
#: on cancellation, only on its own timeout): a leaked process per boot, the
#: exact leak the bound exists to prevent. 40s keeps the inner probe the one
#: that gives out first on every host, worst case included.
_SANDBOX_PROBE_BOUND_SECONDS = 40.0


class _ValidationVerdict:
    """The minimal shape the critic reads back: ``.passed`` and ``.findings``."""

    __slots__ = ("findings", "passed")

    def __init__(self, passed: bool, findings: list[dict[str, Any]]) -> None:
        self.passed = passed
        self.findings = findings


class CriticValidatorAdapter:
    """Adapts the deterministic validation engine to the critic's call shape.

    The critic calls ``validate(output_dict)`` and reads ``.passed`` /
    ``.findings``; the engine wants a :class:`ValidationArtifact`. This maps the
    worker's output dict onto an artifact (patch, source files, payload+schema)
    and flattens the report back down. It is the seam that lets the critic's
    LLM verdict sit *behind* deterministic checks — RFC §13's requirement that
    a model can never override a failing AST scan or schema check.
    """

    def __init__(self, engine: Any, *, workspace_root: Any = None) -> None:
        self._engine = engine
        self._workspace_root = workspace_root

    async def validate(self, output: dict[str, Any]) -> _ValidationVerdict:
        from paa.validation.engine import ValidationArtifact

        # F04: the workspace the step ran in is per-call, not a build-time
        # constant. The worker's jail is chosen per task (declared metadata ->
        # threaded workspace -> fresh scratch) and the worker's output declares
        # the tree it ran in; the static ``_workspace_root`` built into this
        # adapter is only the fallback for outputs that declared no workspace.
        # Wiring the static root unconditionally resolved and jailed every
        # path in the diff against the wrong tree (false "target file does not
        # exist" rejects, and a containment jail widened to the whole root).
        artifact = ValidationArtifact(
            source_files=dict(output.get("source_files", {})),
            patch=output.get("patch") or None,
            payload=output.get("payload"),
            payload_schema=output.get("payload_schema"),
            workspace_path=output.get("workspace_path") or self._workspace_root,
        )
        report = await self._engine.validate(artifact)
        findings: list[dict[str, Any]] = []
        for check in getattr(report, "checks", []):
            if not check.passed:
                findings.append(check.to_payload())
        if not report.passed and not findings:
            # The refusal was the absence: no check ran and failed, so there
            # is no failing-check payload to forward — but the engine's skip
            # reasons are the operator's diagnostic for exactly this verdict
            # ("a gate that checked nothing has not passed anything",
            # engine.py's honest-artifact rule), and dropping them here made
            # the one refusal whose reason lives in the skips reach the critic
            # — and the ledger — as ``findings=[]``: a rejection with no
            # recorded cause. Synthesising one finding keeps the refusal's
            # own accounting; the check payload shape matches the failed
            # checks' ``to_payload()`` so consumers see one vocabulary.
            skips = [
                f"{check.name}: {check.skip_reason}"
                for check in getattr(report, "checks", [])
                if check.skipped and check.skip_reason
            ]
            reason = "; ".join(skips)
            findings.append(
                {
                    "check": "artifact",
                    "message": "no checks ran — the artifact enabled none"
                    + (f" ({reason})" if reason else ""),
                }
            )
        return _ValidationVerdict(passed=bool(report.passed), findings=findings)


class RouterModelAdapter:
    """Presents the agents' :class:`ModelLike` surface over the escalation router.

    The agents call ``complete_structured(prompt, schema, **kwargs)`` with a
    plain string prompt. The router needs a ``CompletionRequest`` and the
    routing context (modality, permission mode, correlation id) that decides
    *whether* to escalate. The agents forward that context as keyword arguments;
    this adapter unpacks it, builds the request, and calls the router.

    A provider that never escalates (Echo, or a lone local model) ignores the
    routing kwargs entirely, so the same adapter works with or without a
    frontier tier configured.
    """

    def __init__(
        self,
        router: EscalatingModelRouter,
        *,
        permission_mode: PermissionMode = PermissionMode.ASK,
        usage_recorder: TurnUsageRecorder | None = None,
    ) -> None:
        self._router = router
        self._default_mode = permission_mode
        # The usage feeder (T-309, INV-06 §(c)): ``None`` keeps the
        # adapter exactly the bridge it was — a hand-wired model seam with
        # no spend estimate behind it — so every existing construction is
        # unchanged behaviour.
        self._usage_recorder = usage_recorder

    async def complete_structured(
        self, prompt: str, schema: dict[str, Any], **kwargs: Any
    ) -> dict[str, Any]:
        """The agents' dict contract, over the usage-surfacing router call.

        The call is the router's ``complete_structured_with_usage`` —
        routing, escalation and audit behaviour byte-identical to the
        payload-only method — and the surfaced
        :class:`~paa.models.base.TurnUsage` is forwarded to the usage
        recorder exactly once, keyed by the correlation id the caller
        already threaded here. The returned value stays the bare ``dict``
        every agent depends on: usage accounting is the adapter's half,
        never the contract's. A turn whose provider reported nothing
        forwards the honest unknown (``None``), never a fabricated zero.
        """
        from paa.models.base import CompletionRequest, Message

        request = CompletionRequest(
            messages=(Message.user(prompt),),
            max_tokens=int(kwargs.get("max_tokens", 1024)),
        )
        correlation_id = kwargs.get("correlation_id")
        try:
            turn = await self._router.complete_structured_with_usage(
                request,
                schema,
                modality=kwargs.get("modality", ComplexityModality.STANDARD),
                permission_mode=kwargs.get("permission_mode", self._default_mode),
                correlation_id=correlation_id,
                reason=kwargs.get("reason"),
            )
        except Exception:
            if self._usage_recorder is not None:
                self._usage_recorder.record_failure(correlation_id)
            raise
        if self._usage_recorder is not None:
            # The one production feed of CostEstimator.record_usage (T-309,
            # INV-06 §(c)): each surfaced turn is fed exactly once, at the
            # call site that surfaced it — the router's own aggregate is fed
            # from the same numbers inside the router, so one call site feeds
            # both consumers of the same ``StructuredTurn`` and no path
            # re-feeds a turn (the no-double-count rule by construction).
            usage = turn.usage
            if usage is None and turn.provider is not None:
                usage = TurnUsage(
                    provider=turn.provider,
                    model=turn.model,
                    escalated=turn.escalated,
                )
            self._usage_recorder.record(correlation_id, usage)
        return turn.payload


def _usage_key(correlation_id: uuid.UUID | str | None) -> uuid.UUID | None:
    """Normalise a correlation id to the usage recorder's key.

    The agents thread either the typed id or its string form; either maps
    to the one ``uuid.UUID`` the run door attached. ``None`` for an absent
    id — and for a string that is not a UUID at all, which cannot be
    attributed to any run and is counted as unattributed rather than
    crashing the model call over bookkeeping.
    """
    if isinstance(correlation_id, uuid.UUID):
        return correlation_id
    if isinstance(correlation_id, str):
        try:
            return uuid.UUID(correlation_id)
        except ValueError:
            return None
    return None


def _token_usage_status(usage: dict[str, Any]) -> str:
    """Classify usage without turning missing provider reports into measured zeroes."""
    reported = int(usage.get("reported_samples", 0))
    unreported = int(usage.get("unreported_samples", 0))
    partial = int(usage.get("partial_samples", 0))
    failed = int(usage.get("failed_calls", 0))
    if reported == 0:
        if unreported > 0:
            return "unreported"
        if failed > 0:
            return "failed_without_usage"
        return "not_observed"
    if unreported > 0 or partial > 0 or failed > 0:
        return "partial"
    return "complete"


def _report_close_failure(component: str, exc: Exception) -> None:
    """Log one component's teardown failure — and never raise doing it.

    Issue #379: the log write goes to the same stream the process is
    unwinding on, and that stream can already be gone. When the consumer of
    the CLI's output — a black-box verification harness, a ``| head`` —
    stops reading mid-command, the next ``print(file=stderr, flush=True)``
    raises :class:`BrokenPipeError`. Raised from a ``close()`` handler's
    own warning call, that exception replaces the one being handled and
    aborts the teardown loop: every component after the failing one —
    ``db`` last — is never closed. The relational substrate's aiosqlite
    worker threads are non-daemon and only stop when their connection is
    closed, so the interpreter then blocks forever in
    ``threading._shutdown`` waiting for them, and ``paa doctor`` never
    terminates (``timeout`` exit 124). A close failure must be reported,
    but reporting it must never become the thing that prevents the close.
    """
    try:
        log.warning("runtime.close_error", component=component, error=str(exc))
    except Exception:
        # The stream itself is gone — there is nowhere left to report to,
        # and the components still queued behind this one have to close.
        return


class TurnUsageRecorder:
    """The runtime's usage feeder — per-run spend estimates keyed by run.

    INV-06 (c)'s missing production piece, landed (T-309): the router
    surfaces one :class:`~paa.models.base.TurnUsage` per structured call,
    and the only spend arithmetic is the recorder's
    :class:`~paa.recorder.spend.CostEstimator` — this observer is the
    production feeder between the two. The model adapter forwards every
    surfaced usage here keyed by the correlation id of the run that
    burned it; the run door (:meth:`Runtime._run_recorded`) attaches one
    estimator per driven run, logs its honesty block when the run ends,
    and detaches it — so the recorder's memory holds exactly the
    in-flight runs, and the estimate a run closes on is that run's own
    reported usage and nothing else.

    Honesty rules (INV-06 (d)), held by construction:

    * **One call, one feed.** The adapter is the single feeder and feeds
      each surfaced turn exactly once at the call site that surfaced it;
      no path re-feeds a turn, so two calls with byte-identical usage
      numbers (an echo provider's deterministic estimates) are two
      genuine samples, never a double charge of one — the dedup INV-06
      wants at the feeder is structural here, not a content digest.
    * **Unknown stays unknown** (D-009): a turn whose provider reported
      nothing feeds the ``(None, None)`` sample the estimator itself
      counts as unreported, never a fabricated zero.
    * **Unattributed samples are counted, not guessed.** A call with no
      correlation id — or one whose correlation has no attached run, like
      the memory creator's extractor, which calls the model outside any
      driven run — feeds no estimator: usage that cannot be attributed
      to a run cannot price one, and the counter says so instead of a
      silent drop.
    * **A floor, freshly opened per drive.** Each run's estimator starts
      at the floor with no seeding — the runtime-side twin of the
      recorder proxy's own rule (no usage-bearing event exists to seed
      it from) — so a resumed drive's estimate is what THIS drive
      reported, never a guess at prior drives.

    Lock-free by design: every feed rides the event loop thread (the
    adapter's async call sites), so the estimator map needs no lock.
    """

    def __init__(
        self,
        *,
        prompt_usd_per_mtok: float = 0.0,
        completion_usd_per_mtok: float = 0.0,
        metrics: MetricsRegistry | None = None,
    ) -> None:
        from paa.recorder.spend import CostEstimator

        # Constructing one estimator up front validates the price table
        # loudly here — a negative or non-finite price is refused at
        # wiring time, not discovered mid-run (the estimator's own rule).
        CostEstimator(
            prompt_usd_per_mtok=prompt_usd_per_mtok,
            completion_usd_per_mtok=completion_usd_per_mtok,
        )
        self._prompt_usd_per_mtok = float(prompt_usd_per_mtok)
        self._completion_usd_per_mtok = float(completion_usd_per_mtok)
        self._metrics = metrics
        self._estimators: dict[uuid.UUID, Any] = {}
        self._run_usage: dict[uuid.UUID, dict[str, Any]] = {}
        self._unattributed = 0

    def attach(self, correlation_id: uuid.UUID) -> None:
        """Open one run's estimate; a second attach mid-run is a no-op.

        The same estimator keeps accumulating — re-opening the estimate
        mid-run would silently drop everything the run reported before
        the second attach.
        """
        from paa.recorder.spend import CostEstimator

        if correlation_id in self._estimators:
            return
        self._estimators[correlation_id] = CostEstimator(
            prompt_usd_per_mtok=self._prompt_usd_per_mtok,
            completion_usd_per_mtok=self._completion_usd_per_mtok,
        )
        self._run_usage[correlation_id] = {
            "reported_prompt_tokens": 0,
            "reported_completion_tokens": 0,
            "reported_samples": 0,
            "unreported_samples": 0,
            "partial_samples": 0,
            "failed_calls": 0,
            "escalated_calls": 0,
            "provider_usage": {},
        }

    def detach(self, correlation_id: uuid.UUID) -> dict[str, Any]:
        """Close one run's estimate and return its honesty block.

        The block is the estimator's own recordable form (ceiling, prices,
        estimate, reported/unreported samples) plus the process-wide
        ``samples_unattributed`` count — the counter has no run of its
        own to ride on, so it rides every run's block. Detaching is the
        bound on the recorder's memory: the map holds exactly the
        in-flight runs.
        """
        estimator = self._estimators.pop(correlation_id, None)
        usage = self._run_usage.pop(correlation_id, {})
        if estimator is None:
            return {"samples_unattributed": self._unattributed, **usage}
        return {
            **estimator.to_json(),
            **usage,
            "samples_unattributed": self._unattributed,
        }

    @property
    def unattributed_samples(self) -> int:
        """How many surfaced samples could not be attributed to any run.

        The counter behind the honesty rule: a sample with no correlation
        id, or one whose run already closed, is counted here rather than
        dropped -- the operator-visible form of "usage we saw but could
        not price".
        """
        return self._unattributed

    def _safe_counter(self, name: str, value: float = 1.0, /, **labels: str) -> None:
        """Update the metrics registry without letting telemetry break a model call."""
        if self._metrics is None:
            return
        try:
            self._metrics.counter(name, value, **labels)
        except Exception as exc:
            log.debug(
                "runtime.usage_metric_update_failed",
                metric=name,
                error=redact(str(exc)),
            )

    def record_failure(self, correlation_id: uuid.UUID | str | None) -> None:
        """Record a failed call without misclassifying it as unknown usage.

        A failed provider call returned no usage sample, so it is not an
        unreported-sample increment. Provider identity is omitted because
        no response exists and guessing from a concurrent or prior call would
        misattribute the failure.
        """
        key = _usage_key(correlation_id)
        summary = self._run_usage.get(key) if key is not None else None
        if summary is not None:
            summary["failed_calls"] += 1
        if self._metrics is not None:
            self._safe_counter("model_failures", provider="unknown", model="unknown")

    def record(self, correlation_id: uuid.UUID | str | None, usage: TurnUsage | None) -> None:
        """Feed one surfaced usage sample to its run and the runtime metrics.

        Missing usage is recorded as unknown, not as a measured zero. Provider
        and model labels are taken from the router's actual selected provider;
        when a caller cannot attribute a sample, the metrics label says
        "unknown" rather than guessing which model served it.
        """
        key = _usage_key(correlation_id)
        if key is None:
            self._unattributed += 1
            if self._metrics is not None:
                self._safe_counter(
                    "model_unattributed_calls", provider="unknown", model="unknown"
                )
            return
        estimator = self._estimators.get(key)
        summary = self._run_usage.get(key)
        if estimator is None or summary is None:
            self._unattributed += 1
            if self._metrics is not None:
                self._safe_counter(
                    "model_unattributed_calls", provider="unknown", model="unknown"
                )
            return

        provider = usage.provider if usage is not None and usage.provider else "unknown"
        model = usage.model if usage is not None and usage.model else "unknown"
        labels = {"provider": provider, "model": model}
        provider_key = f"{provider}/{model}"
        provider_summary = summary["provider_usage"].setdefault(
            provider_key,
            {
                "provider": provider,
                "model": model,
                "calls": 0,
                "reported_samples": 0,
                "unreported_samples": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "escalated_calls": 0,
            },
        )
        provider_summary["calls"] += 1
        if self._metrics is not None:
            self._safe_counter("model_calls", **labels)

        if usage is None or not usage.reported:
            estimator.record_usage(None, None)
            summary["unreported_samples"] += 1
            provider_summary["unreported_samples"] += 1
            if self._metrics is not None:
                self._safe_counter("model_unreported_calls", **labels)
            return

        estimator.record_usage(usage.prompt_tokens, usage.completion_tokens)
        summary["reported_samples"] += 1
        provider_summary["reported_samples"] += 1
        if usage.prompt_tokens is None or usage.completion_tokens is None:
            summary["partial_samples"] += 1
        if usage.prompt_tokens is not None:
            summary["reported_prompt_tokens"] += usage.prompt_tokens
            provider_summary["prompt_tokens"] += usage.prompt_tokens
            if self._metrics is not None:
                self._safe_counter("model_prompt_tokens", usage.prompt_tokens, **labels)
        if usage.completion_tokens is not None:
            summary["reported_completion_tokens"] += usage.completion_tokens
            provider_summary["completion_tokens"] += usage.completion_tokens
            if self._metrics is not None:
                self._safe_counter("model_completion_tokens", usage.completion_tokens, **labels)
        if usage.escalated:
            summary["escalated_calls"] += 1
            provider_summary["escalated_calls"] += 1
            if self._metrics is not None:
                self._safe_counter("model_escalations", **labels)

@dataclass
class Runtime:
    """A fully wired, running cognitive runtime.

    Obtain one from :meth:`build`; it is an async context manager, so the usual
    shape is::

        async with await Runtime.build() as rt:
            cid = await rt.submit("summarise today's signals")
            outcome = await rt.run(cid)
    """

    settings: Settings
    db: RelationalBackend
    ledger: LedgerStore
    orchestrator: ChiefOrchestrator
    recovery: RecoveryEngine
    model_router: EscalatingModelRouter | None = None
    vector_store: Any = None
    graph_store: Any = None
    queue: Any = None
    embedder: Any = None
    """The embedder backing ``vector_store`` (ADR-0039).

    Stored on the runtime beside ``vector_store`` rather than left as a
    build-local: the coder ``recall_facts`` vector tier needs an embedder to
    embed the query, and building a second one per query would reload the
    (heavy) sentence-transformer model each time, while reaching through
    the memory creator's private sink breaks whenever the sink is absent.
    ``None`` when the vector backend degraded (minimal install) — every
    fallback caller degrades to its keyword-only result in that case.
    """
    agents: dict[str, Agent] = field(default_factory=dict)
    sandbox: Any = None
    """The containment backend the worker executes plan steps in.

    Exposed on the runtime rather than reached for through the worker's
    private ``_sandbox``: the sandbox is a *runtime* property, not an agent
    implementation detail, and the diagnostic surface (``paa doctor``) needs
    to ask it what containment it would actually deliver. The tool layer
    needs the same instance for the same reason.
    """
    memory_creator: Any = None
    """Memory Creator (RFC §2.1 agent 8): cold lake -> hot serving, in real time.

    Built in :meth:`build` with its extractor wired from
    ``settings.memory.extraction_model``:
    an LLM-backed extractor when the flag is non-empty (supplied by T-003's
    ``LLMFactExtractor``), else the rule-based default.
    """
    tracer: Tracer = field(default_factory=Tracer)
    """The span tracer (RFC §10). Every run through :meth:`run` opens one
    span named ``task.run`` carrying the lineage's ``correlation_id``, so
    the span tree joins to the ledger lineage that caused it — the
    SPAN-to-EVENT correspondence the observability subsystem claims, and
    the one tests/observability asserts against the ledger's own rows.
    Standalone ring by default; an ``otlp_endpoint`` in
    ``settings.observability`` bridges the same spans to a collector.
    """
    metrics: MetricsRegistry = field(default_factory=MetricsRegistry)
    """The runtime-owned metrics registry shared by tracing and model usage."""

    runs: ExecutionRunRepository | None = None
    """Execution-run rows (RFC §10.2) — derived state, never truth.

    One row per run through :meth:`run`, keyed by the run span's trace id
    and joined to the ledger lineage by ``correlation_id``. ``None`` only
    on a hand-constructed Runtime; :meth:`build` always wires it.
    """
    specialist_registry: Any = None
    """The specialist install registry (C1) behind the orchestrator's
    package-trust boundary — operator state read at every consult, not
    truth.

    Held on the runtime so :meth:`close` can release its dedicated
    synchronous connection; ``None`` when the wiring degraded (a
    PostgreSQL backend, a boot-time failure) — the boundary then refuses
    package-bound rows fail-closed and everything else is unchanged.
    """
    _boot_report: Any = None
    usage_recorder: TurnUsageRecorder | None = None
    """The runtime's per-run usage feeder (T-309, INV-06 §(c)).

    ``None`` on a hand-constructed Runtime, and when :meth:`build` was
    given an injected ``model_adapter`` — the injector owns its model's
    usage then. Wired beside the adapter that feeds it: every structured
    call the adapter bridges forwards the surfaced
    :class:`~paa.models.base.TurnUsage` here keyed by the correlation id
    the agents already thread, and the run door opens/closes one
    :class:`~paa.recorder.spend.CostEstimator` per driven run — the
    production reachability ``record_usage`` never had before T-309.
    """

    # -- lifecycle ---------------------------------------------------------

    async def __aenter__(self) -> Runtime:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def close(self) -> None:
        """Release every resource, in reverse dependency order."""
        # Close the OTLP BatchSpanProcessor worker thread with the runtime
        # rather than relying on the Tracer's weak-ref atexit fallback
        # (runtimes are often released before process exit).
        try:
            self.tracer.shutdown()
        except Exception as exc:  # telemetry teardown must not mask runtime shutdown
            # Through the never-raising reporter, for the same reason the
            # component loop below uses it: the tracer failure and its
            # report both race the same dying stream (issue #379).
            _report_close_failure("tracer", exc)

        for closer, name in (
            (getattr(self.graph_store, "close", None), "graph"),
            (getattr(self.vector_store, "close", None), "vector"),
            (getattr(self.queue, "close", None), "queue"),
            (self._close_model_layer, "model_router"),
            (getattr(self.specialist_registry, "close", None), "specialist_registry"),
            (lambda: _close_sandbox(self.sandbox), "sandbox"),
            (self.db.close, "db"),
        ):
            if closer is None:
                continue
            try:
                await closer()
            except Exception as exc:  # teardown must not mask the real error
                # Reported through the never-raising helper (issue #379): a
                # warning that itself raises here would skip every component
                # queued after the failing one — ``db`` last, whose aiosqlite
                # worker threads never stop and hang the process at exit.
                _report_close_failure(name, exc)

    async def _close_model_layer(self) -> None:
        """Release the model layer's HTTP sessions — named at every step.

        The primary path is the router's own ``aclose`` (the shipped
        :class:`~paa.models.router.EscalatingModelRouter` has one, and it
        already contains per-provider failures). A router **without** an
        ``aclose`` — a stub, an older wiring — used to make this teardown
        entry a permanent silent no-op while every client the providers
        created leaked its pool, so the fallback closes the known
        session-owning provider attributes (``local`` / ``frontier``)
        through **their own** ``aclose`` — never by severing a client
        attribute directly, which would break
        :class:`~paa.models._http.HttpModelProvider`'s ownership rule (a
        client the caller injected stays the caller's). In the fallback
        one provider failing to close is warned about and the rest still
        close; a raising router ``aclose`` is contained by the
        per-entry handler in :meth:`close`, so it cannot prevent the
        remaining teardown steps. Every step is logged at debug — the
        layer's state as ``runtime.close_model_layer`` and each released
        provider as ``runtime.close_model_session`` — so a teardown that
        released nothing says so instead of passing silently.
        """
        router = self.model_router
        if router is None:
            log.debug("runtime.close_model_layer", state="absent")
            return
        closer = getattr(router, "aclose", None)
        if closer is not None:
            log.debug("runtime.close_model_layer", state="router_aclose")
            await closer()
            return
        released = 0
        for attr in ("local", "frontier"):
            provider = getattr(router, attr, None)
            session_closer = getattr(provider, "aclose", None)
            if session_closer is None:
                continue
            try:
                await session_closer()
            except Exception as exc:  # one dead endpoint must not mask the rest
                log.warning(
                    "runtime.close_error",
                    component=f"model_router.{attr}",
                    error=str(exc),
                )
                continue
            released += 1
            log.debug("runtime.close_model_session", component=f"model_router.{attr}")
        if released == 0:
            log.debug("runtime.close_model_layer", state="nothing_to_release")

    # -- driving tasks -----------------------------------------------------

    async def submit(
        self,
        goal: str,
        *,
        modality: ComplexityModality | None = None,
        required_slots: list[str] | None = None,
        workspace_path: str | None = None,
        target_agent: str | None = None,
        mandate: Mandate | None = None,
        pipeline: str | None = None,
        pending_approval: bool = False,
    ) -> CorrelationId:
        """Record a task and return its lineage id. Does not execute it.

        ``mandate`` is the recorded authority for the task (N2.4,
        ADR-0046). ``None`` — the default, so every existing call site is
        unchanged — submits under an implicit mandate: the runtime
        proceeds, and the lineage's head event says plainly that no
        authority was asserted, so ``paa doctor`` counts it separately
        rather than as coverage.

        ``pipeline`` names the pipeline this task runs under — the
        explicit, mandate-scoped selection the C6.5 rule fixed (never
        scored). It is validated by
        :func:`paa.pipelines.registry.select` **before any event is
        emitted**: an unknown name, or one outside the mandate's pipeline
        scope, raises :class:`PipelineSelectionError` and leaves zero
        trace. ``None`` — the default — submits the default task
        pipeline. The selection is recorded on the ``TASK_REQUESTED``
        payload, and :meth:`run` reads it back to dispatch.

        Two refusals can follow, each recorded as a ``MANDATE_REFUSED``
        event before raising :class:`PaaError`, never silently:

        * **stale policy** — the mandate's policy version does not match
          the effective policy as of this submit, i.e. the policy changed
          after the mandate was created (mid-run). Work is not silently
          applied under new rules for a grant made under old ones.
        * **strict mode** — ``policy.require_explicit_mandate`` is set, or
          the mode is ``LOCKDOWN`` (which forces it), and the mandate's
          basis is not ``explicit``.

        A refusal is its own lineage (no work proceeded under it). Its
        correlation id is carried in the exception's ``details`` so the
        caller can find the refusal record again.

        ``pending_approval`` records the task parked on the human gate —
        ``AWAITING_HUMAN_ATTESTATION`` lands inside the orchestrator's
        submit, *before* the queue leg, and no queue message is minted, so
        an ambient daemon (``paa serve``) cannot claim and run it: the
        release path — ``clear_human_gate`` — is the only door back into
        flight (#306). It is a refusal-grade combination with ``run``-style
        synchronous execution at the API edge, which checks the pair
        before calling here.

        The submit door opens a usage window of its own (the run door's
        twin, ``runtime.submit_usage``): the orchestrator's intake can burn
        one model call — the TaskRouter's classification consult (#404) —
        before any run door exists to attribute it to. The window prices
        that spend at the door that burned it rather than letting it fall
        to the unattributed counter, which is where a call outside any
        driven run would otherwise land.
        """
        effective = effective_policy_version(self.settings.policy)
        resolved = mandate if mandate is not None else implicit_mandate(self.settings.policy)
        if pipeline is not None:
            # Selection is explicit and mandate-scoped, the registry's own
            # rule, and it happens before any event is emitted: a name that
            # cannot run is a caller error that leaves zero trace — the
            # same rule the install gates follow.
            from paa.pipelines.registry import PipelineRegistry, select

            select(
                pipeline,
                registry=PipelineRegistry.default(),
                allowed=resolved.scope.pipelines,
            )
        if resolved.policy_version != effective:
            refused = await self._refuse_mandate(resolved, reason="policy_changed")
            raise PaaError(
                "mandate policy version does not match the effective policy",
                reason="policy_changed",
                refusal_correlation_id=str(refused),
                mandate_policy_version=resolved.policy_version.sha256,
                effective_policy_version=effective.sha256,
            )
        if require_explicit_mandate(self.settings.policy) and (
            resolved.basis is not MandateBasis.EXPLICIT
        ):
            refused = await self._refuse_mandate(
                resolved, reason="require_explicit_mandate"
            )
            raise PaaError(
                "an explicit mandate is required in this permission mode",
                reason="require_explicit_mandate",
                refusal_correlation_id=str(refused),
                basis=resolved.basis.value,
            )
        # The submit door's usage window (the ``_run_recorded`` twin): the
        # lineage key is minted here — not inside the orchestrator — so the
        # estimator for this window is open before the intake consult can
        # burn a model call under it, and the window closes with its own
        # honesty block however the submit itself ends. A recorder-less
        # runtime (an injected model adapter owns its own usage story)
        # opens nothing and logs nothing, exactly like the run door.
        cid = new_correlation_id()
        recorder = self.usage_recorder
        usage_key = _usage_key(cid)
        if recorder is not None and usage_key is not None:
            recorder.attach(usage_key)
        try:
            return await self.orchestrator.submit(
                TaskRequest(
                    goal=goal,
                    modality=modality,
                    required_slots=required_slots,
                    workspace_path=workspace_path,
                    target_agent=target_agent,
                    mandate=resolved,
                    pipeline=pipeline,
                ),
                pending_approval=pending_approval,
                correlation_id=cid,
            )
        finally:
            if recorder is not None and usage_key is not None:
                log.info("runtime.submit_usage", **recorder.detach(usage_key))

    async def _refuse_mandate(self, mandate: Mandate, *, reason: str) -> CorrelationId:
        """Record a mandate refusal and return its lineage id.

        A refusal is its own lineage — no ``TASK_REQUESTED`` follows it,
        because no work proceeded under the refused mandate. Emitted
        through :meth:`LedgerStore.append` like every other event, so the
        refusal is hash-chained and replayable.
        """
        correlation_id = new_correlation_id()
        await self.ledger.append(
            LedgerEvent(
                correlation_id=correlation_id,
                event_type=EventType.MANDATE_REFUSED,
                payload=mandate.refused_payload(session_id=None, reason=reason),
            )
        )
        return correlation_id

    async def run(self, correlation_id: CorrelationId | uuid.UUID) -> Any:
        """Drive a submitted task to a terminal phase.

        One selection, recorded once: :meth:`submit` writes the operator's
        pipeline onto the ``TASK_REQUESTED`` payload, and this door reads it
        back from the lineage — the ledger is the truth, so a run after a
        restart dispatches the same way. A task that named no pipeline (or
        named the default task pipeline) is driven by the orchestrator,
        unchanged. A task that named ``builtin.manager`` is driven as a
        composition run on the same lineage, with the same host-minted
        runners ``paa pipeline run`` uses — the one runner table, stated
        once in :func:`paa.pipelines.compose.default_host_runners`, so the
        two doors cannot drift apart — and under the **same mandate scope**
        the submit door validated the selection against: the lineage's
        ``MANDATE_GRANTED`` scope bounds every child delegation the same
        way ``select`` bounded the top-level choice, so a composition can
        never widen the authority it runs under. Any other registered pipeline owns
        its models and its session, so it runs through its own one-shot
        door; reaching it here is refused loudly with that door named,
        never silently ignored — the selection was the operator's word.

        The run is *observed* as well as driven (RFC §10): one span named
        ``task.run`` carrying the lineage's ``correlation_id`` opens for
        the whole drive, and one execution-run row keyed by that span's
        trace id is written to ``hot_serving_execution_runs`` — opened
        before the dispatch runs and closed after it, so a process killed
        mid-run leaves the ``IN_FLIGHT`` row the recovery sweep resolves.
        The join the observability subsystem claims — run row → span (by
        trace id) → ledger lineage (by correlation id) — is real for every
        run through this door. A telemetry failure (row write, span
        bookkeeping) never fails the run: the row is derived state and the
        ledger is the truth.
        """
        run_telemetry: dict[str, Any] = {}
        span: Span | None = None
        try:
            async with self.tracer.span(
                "task.run", correlation_id=str(correlation_id)
            ) as span:
                # The logging-side join: every log line emitted inside this
                # drive carries the correlation id and the trace id as fields
                # rather than as prose (RFC §10), so a log line, a span and a
                # ledger row about the same work can be ordered against each
                # other after the fact.
                with bind_correlation(correlation_id, span.trace_id):
                    return await self._run_recorded(
                        correlation_id, span, run_telemetry=run_telemetry
                    )
        finally:
            # The span context has finished by this point, so the registry
            # snapshot includes this run's duration observation. The second
            # finish is intentionally additive: ExecutionRunRepository keeps
            # the original end time and exit code while filling telemetry.
            await self._persist_run_telemetry(run_telemetry, span)

    async def _run_recorded(
        self,
        correlation_id: CorrelationId | uuid.UUID,
        span: Span,
        *,
        run_telemetry: dict[str, Any] | None = None,
    ) -> Any:
        """The dispatch, wrapped in its execution-run row.

        The row is opened *before* the dispatch runs, with ``ended_at``
        null — a process killed mid-run leaves evidence the run started,
        which is the row the recovery sweep needs and the row an in-memory
        buffer would have lost (:meth:`ExecutionRunRepository.start_run`'s
        own rule). ``BaseException`` is caught so a cancellation closes the
        row too; if the close itself is cancelled the row stays
        ``IN_FLIGHT``, which is exactly the crash-mid-run state the sweep
        exists to resolve. The re-raise is untouched.
        """
        trace_id = await self._open_run_row(correlation_id, span)
        # Baseline the declared workspace *before* the dispatch can hand it to
        # a sandbox (WS-H5 / FX-12 follow-up). Without this mark a crash mid-run
        # left the sweep nothing to reconcile against: no drift could ever be
        # detected on the execution path, only at sweep re-queue time. The
        # rollback semantics stay coherent with the replay: a restore rewinds
        # completed steps to the restore point (the STATE_ROLLBACK_TRIGGERED
        # fold's restored_step_index), so rolling back to the run-start baseline
        # re-runs exactly the steps whose outputs it removed. Never fails the
        # run — integrity is degraded, not the task.
        await self._checkpoint_workspace(correlation_id)
        recorder = self.usage_recorder
        # The usage feeder's run half (T-309, INV-06 §(c)): the run's
        # estimator opens with the run, so every sample the adapter
        # forwards for this correlation lands in this run's estimate
        # and none other. A second attach mid-run is the recorder's own
        # no-op. The key is ``_usage_key``'s one normal form — the same one
        # ``TurnUsageRecorder.record`` feeds under: the ambient caller (the
        # daemon's claim loop) hands the queue payload's JSON string
        # straight through this door, and attaching the raw object would
        # file every queue-dispatched run's usage as unattributed.
        usage_key = _usage_key(correlation_id)
        if recorder is not None and usage_key is not None:
            recorder.attach(usage_key)
        usage_block: dict[str, Any] = {}
        try:
            try:
                outcome = await self._dispatch(correlation_id)
            except BaseException as exc:
                span.set_attribute("outcome.phase", "FAILED")
                await self._close_run_row(
                    trace_id, exit_code=1, error_detail=f"{type(exc).__name__}: {exc}"
                )
                raise
            phase = getattr(outcome, "phase", None)
            status = getattr(outcome, "status", None)
            if phase is not None:
                span.set_attribute("outcome.phase", phase.value)
            elif isinstance(status, PipelineStatus):
                # A ``PipelineResult`` carries no ``phase``: its terminal word is
                # the status enum itself.
                span.set_attribute("outcome.phase", status.value)
            # ``ok`` is the TaskOutcome's own reading of the ledger's terminal
            # event (COMMITTED or not). A ``builtin.manager`` composition returns
            # a ``PipelineResult`` instead, which has no ``ok``: compose returns
            # FAILED and NEEDS_HUMAN results without raising, so only COMPLETED
            # closes the row as a success on that door.
            if hasattr(outcome, "ok"):
                ok = bool(outcome.ok)
            elif isinstance(status, PipelineStatus):
                ok = status is PipelineStatus.COMPLETED
            else:
                ok = True
            exit_code = 0 if ok else 1
            await self._close_run_row(trace_id, exit_code=exit_code)
            return outcome
        finally:
            if recorder is not None:
                # The run's spend honesty block — the runtime-side twin of
                # the recorder proxy's ``proxy_closed`` block: what the
                # estimate reached, whether estimation was even active, and
                # the samples that could not be attributed to any run. It
                # rides the log line the drive's bind_correlation context
                # already keys (RFC §10), never fails the run, and the
                # detach bounds the recorder's memory to the in-flight runs
                # — including on the failure path, which re-raises. The
                # detach closes the same normalised key the attach opened
                # under — the pair must agree or the estimator is orphaned
                # in the map and its estimate never reaches the block.
                if usage_key is not None:
                    usage_block = recorder.detach(usage_key)
                else:
                    # An id that is not a UUID at all opened no estimator:
                    # the block is the counter alone, the same answer
                    # ``detach`` gives for a key with no estimator.
                    usage_block = {
                        "samples_unattributed": recorder.unattributed_samples
                    }
                log.info("runtime.usage", **usage_block)
            if run_telemetry is not None:
                run_telemetry["trace_id"] = trace_id
                run_telemetry["correlation_id"] = str(correlation_id)
                run_telemetry["usage"] = usage_block

    async def _dispatch(self, correlation_id: CorrelationId | uuid.UUID) -> Any:
        """The dispatch itself: read the recorded selection and drive it."""
        from paa.pipelines.compose import ManagerPipeline

        pipeline = await self._recorded_request_field(correlation_id, "pipeline")
        if pipeline is None or pipeline == DEFAULT_PIPELINE:
            return await self.orchestrator.run(correlation_id)
        if pipeline == ManagerPipeline.name:
            import json

            from paa.pipelines.base import PipelineTask
            from paa.pipelines.compose import default_host_runners, run_composition
            from paa.pipelines.registry import PipelineRegistry

            registry = PipelineRegistry.default()
            goal = await self._recorded_request_field(correlation_id, "goal")
            text = goal if isinstance(goal, str) else ""
            # The manager door's own contract, the same one the CLI parses:
            # the goal carries the operator's decomposition as JSON. The
            # shape it must take is stated once, on the manager's
            # declaration (``goal_contract``), and rendered into both
            # refusals below — the same source the CLI door and ``pipeline
            # inspect`` render from (#139).
            manager_row = registry.get(ManagerPipeline.name)
            # Unreachable while the built-ins ship (the manager row is
            # registered in every registry); kept honest anyway: the
            # refusals degrade to their pre-contract wording rather than
            # crash on a row that is somehow absent.
            contract = (
                manager_row.declaration.goal_contract if manager_row else None
            )
            goal_shape = f" {contract}" if contract else ""
            try:
                decomposition = json.loads(text) if text.strip() else None
            except json.JSONDecodeError as exc:
                raise PaaError(
                    f"a builtin.manager task's goal must be the JSON "
                    f"decomposition:{goal_shape} (parse failed: {exc})",
                    actual=ManagerPipeline.name,
                ) from exc
            if not isinstance(decomposition, dict):
                raise PaaError(
                    f"a builtin.manager task's goal must be a JSON object:"
                    f"{goal_shape}",
                    actual=ManagerPipeline.name,
                )
            task = PipelineTask(
                correlation_id=(
                    correlation_id
                    if isinstance(correlation_id, uuid.UUID)
                    else uuid.UUID(str(correlation_id))
                ),
                session_id=None,
                goal=text,
                request=decomposition,
            )
            # The composition runs under the mandate it was submitted with:
            # the lineage's grant is the truth, and its pipeline scope bounds
            # every child selection (run_composition enforces it on the
            # manager's own selection and on every delegation). A lineage
            # with no recorded grant degrades to unconstrained — the shape
            # every pre-mandate event replays as.
            allowed = await self._recorded_mandate_pipelines(correlation_id)
            _, result = await run_composition(
                self.ledger,
                task,
                runners=default_host_runners(registry),
                registry=registry,
                allowed=allowed,
            )
            return result
        raise PaaError(
            f"pipeline {pipeline!r} runs through its own one-shot door "
            "(paa pipeline run or the chat surface): its driver owns its "
            "models and its session, and the task lineage runs the default "
            "task pipeline and builtin.manager",
            actual=pipeline,
        )

    async def _checkpoint_workspace(
        self, correlation_id: CorrelationId | uuid.UUID
    ) -> None:
        """Baseline the declared workspace before this run may mutate it.

        The execution-path half of the WS-H5 / FX-12 fix: the sweep already
        checkpoints a lineage it re-queues, but a *fresh* run established no
        mark at all, so a crash mid-run left the next sweep nothing to
        reconcile against and the rollback path could never fire for work
        that was never resumed. This reads the lineage's projection — the
        ledger is the truth about where the workspace is, the same read the
        dispatch itself is about to make — and records the mark.

        Degradation is the whole contract, per the repo's law for integrity
        features: any failure here (no workspace declared, the projection
        unreadable, the snapshotter absent or its capture failing) is warned
        about and swallowed. A run must never fail because its baseline
        could not be taken — that would trade a recoverable crash for a
        guaranteed one.
        """
        from pathlib import Path

        try:
            projection = await self.project(correlation_id)
            if projection.is_terminal or not projection.workspace_path:
                # Terminal lineages cannot be mutated by this dispatch, and a
                # task that declared no workspace has nothing to baseline —
                # its steps run in per-lineage scratch jails instead.
                return
            cid = (
                correlation_id
                if isinstance(correlation_id, uuid.UUID)
                else uuid.UUID(str(correlation_id))
            )
            await self.recovery.checkpoint(
                cid, projection.state_version, Path(projection.workspace_path)
            )
        except Exception as exc:
            log.warning(
                "runtime.workspace_checkpoint_failed",
                correlation_id=str(correlation_id),
                error=redact(str(exc)),
            )

    async def _open_run_row(
        self, correlation_id: CorrelationId | uuid.UUID, span: Span
    ) -> str | None:
        """Open the run row for this drive, keyed by the span's trace id.

        The row adopts the span's trace id so the join run row → span tree
        matches on both substrates (the repository normalises it to the
        canonical hyphenated form — see :meth:`ExecutionRunRepository.start_run`).
        Failures are logged and swallowed: the row is derived state and the
        ledger is the truth, and a telemetry failure must never fail the
        run it observes. Returns ``None`` when no row was opened, which
        :meth:`_close_run_row` reads as "nothing to close".
        """
        if self.runs is None:
            return None
        try:
            return await self.runs.start_run(
                correlation_id=correlation_id,
                agent_role="orchestrator",
                permission_mode=self.settings.policy.mode,
                trace_id=span.trace_id,
            )
        except Exception as exc:
            log.warning("runtime.run_row_open_failed", error=redact(str(exc)))
            return None

    async def _close_run_row(
        self, trace_id: str | None, *, exit_code: int, error_detail: str | None = None
    ) -> None:
        """Close the run row. The same never-break rule as the open."""
        if trace_id is None or self.runs is None:
            return
        try:
            await self.runs.finish_run(
                trace_id, exit_code=exit_code, error_detail=error_detail
            )
        except Exception as exc:
            log.warning("runtime.run_row_close_failed", error=redact(str(exc)))

    async def _persist_run_telemetry(
        self, run_telemetry: dict[str, Any], span: Span | None
    ) -> None:
        """Persist a finished span and evidence-backed run telemetry.

        Process-wide counters are labelled as cumulative; model usage is
        scoped to this run. Resource peaks are read from whitelisted
        per-step watchdog facts already carried by the ledger, never
        estimated from a process-wide high-water mark.
        """
        trace_id = run_telemetry.get("trace_id")
        if not isinstance(trace_id, str) or self.runs is None or span is None:
            return

        usage = run_telemetry.get("usage")
        if not isinstance(usage, dict):
            usage = {}
        providers = usage.get("provider_usage")
        if not isinstance(providers, dict):
            providers = {}
        provider_record = next(iter(providers.values())) if len(providers) == 1 else None
        model_used = (
            provider_record.get("model")
            if isinstance(provider_record, dict)
            and isinstance(provider_record.get("model"), str)
            and provider_record.get("model") != "unknown"
            else None
        )

        reported = int(usage.get("reported_samples", 0))
        unreported = int(usage.get("unreported_samples", 0))
        partial = int(usage.get("partial_samples", 0))
        failed = int(usage.get("failed_calls", 0))
        tokens_consumed: int | None = None
        if reported > 0 and unreported == 0 and partial == 0 and failed == 0:
            tokens_consumed = int(usage.get("reported_prompt_tokens", 0)) + int(
                usage.get("reported_completion_tokens", 0)
            )
        token_usage_status = _token_usage_status(usage)

        has_provider_identity = any(
            isinstance(item, dict)
            and (
                item.get("provider") not in (None, "unknown")
                or item.get("model") not in (None, "unknown")
            )
            for item in providers.values()
        )
        escalated: bool | None = (
            bool(usage.get("escalated_calls", 0)) if has_provider_identity else None
        )
        resource_measurements: list[dict[str, Any]] = []
        skill_names: set[str] = set()
        evidence_status = "available"
        correlation_value = run_telemetry.get("correlation_id")
        if isinstance(correlation_value, str):
            try:
                events = await self.ledger.read_correlation(uuid.UUID(correlation_value))
                for event in events:
                    payload = event.payload
                    resource = payload.get("resource_usage")
                    if isinstance(resource, dict):
                        peak = resource.get("peak_rss_mb")
                        measured_peak: float | None = None
                        if isinstance(peak, (int, float)) and not isinstance(peak, bool):
                            try:
                                candidate = float(peak)
                            except OverflowError:
                                candidate = float("inf")
                            if math.isfinite(candidate) and candidate >= 0:
                                measured_peak = candidate
                        resource_measurements.append(
                            {
                                "step_index": payload.get("step_index"),
                                "event_type": event.event_type.value,
                                "peak_rss_mb": measured_peak,
                                "availability": resource.get(
                                    "availability",
                                    "measured" if measured_peak is not None else "not_reported",
                                ),
                            }
                        )
                    skill = payload.get("skill_name")
                    if isinstance(skill, str) and skill.strip():
                        skill_names.add(skill.strip()[:128])
            except Exception as exc:
                evidence_status = "ledger_read_failed"
                log.warning("runtime.run_evidence_read_failed",
                    correlation_id=correlation_value, error=redact(str(exc))
                )
        else:
            evidence_status = "correlation_id_unavailable"

        measured_peaks = [
            item["peak_rss_mb"]
            for item in resource_measurements
            if isinstance(item.get("peak_rss_mb"), (int, float))
            and not isinstance(item.get("peak_rss_mb"), bool)
        ]
        peak_rss_mb = max(measured_peaks) if measured_peaks else None
        resource_availability = (
            "measured" if peak_rss_mb is not None
            else "not_reported" if not resource_measurements
            else "measurement_unavailable"
        )
        for measurement in resource_measurements:
            sample = measurement.get("peak_rss_mb")
            try:
                if isinstance(sample, (int, float)) and not isinstance(sample, bool):
                    self.metrics.observe("sandbox_step_peak_rss_mb", float(sample))
                else:
                    self.metrics.counter("sandbox_steps_unmeasured")
            except Exception as exc:
                log.debug(
                    "runtime.sandbox_metric_update_failed",
                    error=redact(str(exc)),
                )

        skill_name = next(iter(skill_names)) if len(skill_names) == 1 else None
        span_payload = span.to_dict()
        if span_payload.get("error") is not None:
            span_payload["error"] = redact(str(span_payload["error"]))

        try:
            metric_snapshot = self.metrics.snapshot()
        except Exception as exc:
            metric_snapshot = {}
            log.warning(
                "runtime.metrics_snapshot_failed",
                error=redact(str(exc)),
            )

        telemetry = {
            "schema": "paa-run-telemetry/1",
            "scope": "run",
            "span": span_payload,
            "model_usage": usage,
            "token_usage_status": token_usage_status,
            "metrics_scope": "runtime_process_cumulative",
            "metrics": metric_snapshot,
            "resource_usage": {
                "scope": "sandbox_steps",
                "peak_rss_mb": peak_rss_mb,
                "availability": resource_availability,
                "evidence_status": evidence_status,
                "measurements": resource_measurements,
            },
            "skill_attribution": {
                "skill_name": skill_name,
                "skill_names": sorted(skill_names),
                "availability": (
                    "single_skill" if len(skill_names) == 1
                    else "multiple_skills" if len(skill_names) > 1
                    else "not_reported"
                ),
            },
        }
        try:
            await self.runs.finish_run(
                trace_id,
                exit_code=None,
                telemetry=telemetry,
                tokens_consumed=tokens_consumed,
                peak_rss_mb=peak_rss_mb,
                model_used=model_used,
                escalated=escalated,
                skill_name=skill_name,
            )
        except Exception as exc:
            log.warning("runtime.run_telemetry_persist_failed",
                trace_id=trace_id, error=redact(str(exc))
            )

    async def _recorded_request_field(
        self, correlation_id: CorrelationId | uuid.UUID, field: str
    ) -> Any:
        """Read one field of the recorded task request from its lineage.

        The ledger is the truth: a dispatch after a restart reads the same
        selection the submit recorded, not a value this process remembers.
        """
        for event in await self.ledger.read_correlation(correlation_id):
            if event.event_type is not EventType.TASK_REQUESTED:
                continue
            request = event.payload.get("request")
            if isinstance(request, dict):
                return request.get(field)
            return None
        return None

    async def _recorded_mandate_pipelines(
        self, correlation_id: CorrelationId | uuid.UUID
    ) -> tuple[str, ...] | None:
        """The pipeline scope of the lineage's recorded mandate.

        The grant is the lineage's head event, so the first
        ``MANDATE_GRANTED`` carries the authority this dispatch must run
        under; its ``scope.pipelines`` is absent when the mandate is
        unconstrained, and the scope is inherited unchanged — never
        widened — by the composition this dispatch drives.
        """
        for event in await self.ledger.read_correlation(correlation_id):
            if event.event_type is not EventType.MANDATE_GRANTED:
                continue
            scope = event.payload.get("scope")
            pipelines = scope.get("pipelines") if isinstance(scope, dict) else None
            if isinstance(pipelines, list):
                return tuple(str(name) for name in pipelines)
            return None
        return None

    async def submit_and_run(self, goal: str, **kwargs: Any) -> Any:
        """Convenience: submit then run, the common one-shot path."""
        cid = await self.submit(goal, **kwargs)
        return await self.run(cid)

    async def project(self, correlation_id: CorrelationId | uuid.UUID) -> TaskProjection:
        """Current replayed state of a lineage."""
        from paa.ledger.replay import project

        return await project(self.ledger, correlation_id)

    async def boot_recovery(self) -> Any:
        """Run the post-crash sweep. Called by :meth:`build`; safe to re-run.

        F02: right after the orchestrator's ledger boot sweep, reap the
        queue's lapsed claims. The ledger sweep re-queues open *task
        lineages* as new rows but never retires the old claimed rows, so each
        crash previously left up to ``claim_batch`` phantom rows that
        survived every restart and monotonically inflated the ``depth()``
        that feeds backpressure and API load-shedding. The reap is
        getattr-guarded and degrade-never-raise — a queue without (or with a
        broken) reaper cannot block boot; a non-zero reap count is logged.

        Single-flight (D1 / fault class 6): the sweep itself now takes a
        cross-process lease, so this boot can come up *beside* a daemon
        whose sweep is already running — the report then says so
        (``skipped_reason``), this log restates it at the runtime boundary,
        and the boot proceeds without waiting: a CLI one-shot must never
        deadlock against the daemon, and the ledger being authoritative
        means the daemon's sweep (or the next boot) recovers the work.
        """
        report = await self.orchestrator.boot()
        if isinstance(report, RecoveryReport) and report.skipped_reason:
            log.info("runtime.boot_sweep_deferred", reason=report.skipped_reason)
        self._boot_report = report
        queue = self.queue
        reap = getattr(queue, "reclaim_expired", None)
        if queue is not None and reap is not None:
            try:
                reclaimed = int(await reap())
            except Exception as exc:
                log.warning(
                    "runtime.queue_reclaim_failed_at_boot", error=redact(str(exc))
                )
            else:
                if reclaimed:
                    log.info("runtime.queue_reclaimed_at_boot", reclaimed=reclaimed)
        return self._boot_report

    # -- construction ------------------------------------------------------

    @classmethod
    async def build(
        cls,
        settings: Settings | None = None,
        *,
        model_router: EscalatingModelRouter | None = None,
        model_adapter: Any = None,
        run_recovery: bool = True,
        enable_optional_backends: bool = True,
        unattended: bool = False,
    ) -> Runtime:
        """Construct and start a runtime from configuration.

        ``unattended=True`` (the ``paa serve`` daemon) propagates to the
        sandbox acquire: an unattended boot refuses an advisory-containment
        degrade instead of silently landing on the subprocess backend
        (P2-1) — unless ``PAA_ALLOW_PROCESS_SANDBOX=1`` is set. Interactive
        CLI boots keep the default and keep the warning.

        ``model_router=None`` builds the configured provider (Ollama local,
        Anthropic escalation by default).

        ``model_adapter`` overrides the model seam directly with anything
        satisfying :class:`~paa.agents.reasoning.ModelLike`. This is the seam
        the agents actually depend on, so a test injects a *scripted* model
        here — one that returns real plans and verdicts — rather than an Echo
        router, whose minimal-schema-instance outputs cannot drive a plan. When
        given, the router is not built at all.

        ``enable_optional_backends=False`` skips vector/graph/queue entirely —
        used by tests that want the leanest possible wiring.
        """
        settings = settings or get_settings()
        settings.ensure_directories()

        # The substrate is *selected by configuration*, never by code: the
        # factory reads ``storage.backend_relational`` and builds the SQLite
        # or the PostgreSQL backend. Hard-coding the SQLite class here is what
        # made ``PAA_STORAGE__BACKEND_RELATIONAL=postgres`` a setting the
        # runtime silently ignored — the deployment advertised a Postgres
        # topology and used a local file, and the diagnostic that reported
        # the backend read the *setting* rather than the object, so it
        # agreed with the advertisement and not with the process.
        db = get_database(settings)
        await db.connect()
        # F12: everything from here to the return runs after the substrate
        # connection is open, and until the Runtime object exists there is
        # nothing for ``close()`` / ``__aexit__`` to run on — a boot-sweep,
        # agent-constructor or router-build failure used to escape ``build``
        # with the substrate connection orphaned until GC. Wrap the whole
        # post-connect construction: ``BaseException`` so a cancellation
        # mid-build closes the connection too, and
        # ``contextlib.suppress(Exception)`` so a failing close cannot mask
        # the original error.
        try:
            ledger = LedgerStore(db)

            metrics = MetricsRegistry()

            # The model seam. An explicit adapter wins; otherwise build the
            # configured router and wrap it. Building the router is skipped entirely
            # when an adapter is injected, so a test never touches a provider.
            if model_adapter is None:
                if model_router is None:
                    from paa.models import get_model_router

                    model_router = get_model_router(settings, ledger_store=ledger)
                # The usage feeder (T-309, INV-06 §(c)): one recorder for
                # the whole runtime, priced from the operator's own price
                # table (``settings.cost`` — default zero prices keep
                # estimation honestly off, exactly the estimator's rule).
                # The run door attaches one estimator per driven run; the
                # adapter is the one feeder, so the CostEstimator path is
                # production-reachable with exactly one feed per call.
                usage_recorder = TurnUsageRecorder(
                    prompt_usd_per_mtok=settings.cost.prompt_usd_per_mtok,
                    completion_usd_per_mtok=settings.cost.completion_usd_per_mtok,
                    metrics=metrics,
                )
                model_adapter = RouterModelAdapter(
                    model_router,
                    permission_mode=settings.policy.mode,
                    usage_recorder=usage_recorder,
                )
            else:
                # An injected model seam owns its own usage story; the run
                # door then has no recorder to drive, and the injected
                # adapter's calls are none of this wiring's business.
                usage_recorder = None

            vector_store = graph_store = queue = None
            embedder = None
            if enable_optional_backends:
                vector_store, embedder = _try_vector(settings)
                if vector_store is not None:
                    # The vector package's own wiring contract
                    # (``paa/storage/vector/__init__.py``) requires
                    # ``ensure_rfc_collections()`` before the first upsert or
                    # search. Boot skipped it, so every fresh home logged
                    # ``memory.embedding_enqueue_failed`` ("collection does not
                    # exist") and the first facts written never reached the index
                    # — recall silently degraded from the very first turn.
                    # Degrade-never-raise, like every optional backend: a store
                    # that cannot create its collections warns and stays wired;
                    # facts keep ``embedding_status='pending'`` rows (the durable
                    # queue), so the drain retry path re-enqueues them later.
                    try:
                        await vector_store.ensure_rfc_collections()
                    except Exception as exc:
                        log.warning(
                            "runtime.vector_collections_unavailable",
                            error=redact(str(exc)),
                        )
                graph_store = _try_graph(settings, db)
                queue = _try_queue(settings, db)

            # The containment backend is acquired here rather than inside
            # ``_build_agents`` so the runtime owns it: the diagnostic surface
            # (``paa doctor``) has to ask the sandbox what containment it would
            # actually deliver, and reaching into the worker's private attribute
            # to do that is how a diagnostic ends up lying.
            sandbox = await _acquire_sandbox(settings, unattended=unattended)

            agents = await _build_agents(
                settings=settings,
                db=db,
                model_adapter=model_adapter,
                vector_store=vector_store,
                graph_store=graph_store,
                embedder=embedder,
                sandbox=sandbox,
            )
            memory_creator = _build_memory_creator(
                settings,
                db,
                model_adapter,
                vector_store=vector_store,
                embedder=embedder,
                ledger=ledger,
            )

            recovery = RecoveryEngine(
                ledger,
                db,
                # WS-H5 / FX-12 follow-up: without a snapshotter the sweep's
                # workspace reconciliation compared the filesystem against
                # nothing and every recovery reported RESUMED with no drift
                # detection. The adapter delegates to paa.validation.workspace
                # and degrades to None below rather than failing the boot.
                snapshotter=_try_snapshotter(settings),
                requeuer=queue,
                max_attempts=settings.queue.max_delivery_attempts,
                # RX-12B follow-up (N2.6, fidelity-only): an oversized
                # pipeline-call outcome row is journalled as a blob stub
                # carrying none of its payload fields. With the store threaded
                # the sweep resolves and digest-verifies the stub; without it
                # the scan still reads the seq from the sealed discriminator
                # ``call:<seq>:KIND``, so an unwired runtime loses resolution
                # fidelity, never correctness. Degrades to None below rather
                # than failing the boot.
                blob_store=_try_blob_store(settings),
            )

            backpressure = None
            if queue is not None:
                from paa.storage.queue.backpressure import BackpressureController

                backpressure = BackpressureController(settings.queue)

            # The observability wiring: one tracer for the whole runtime (the
            # standalone ring by default, the OTLP bridge when an endpoint is
            # configured), and the run-row repository on the same db the ledger
            # uses — run rows are derived from what the run does, so they must
            # land in the same store the ledger lands in.
            tracer = Tracer(settings, metrics=metrics)
            runs = ExecutionRunRepository(db)

            # The specialist install wiring (C1): the registry-backed trust
            # boundary for dispatch gate 10, plus the package-bound manifest
            # rows installed records project to. Degrade-never-raise — see
            # ``_wire_specialists``; ``None`` on either seam is the
            # orchestrator's documented default (fail-closed for bound rows,
            # the shipped registry for the manifest store).
            specialist_boundary, specialist_rows, specialist_registry = _wire_specialists(
                db, settings
            )

            # The thread engine the orchestrator's delegation link runs over
            # (#300) — the same construction the CLI's thread door builds
            # (``paa.cli.thread._build_engine``: the ledger, the home, the
            # sandbox), built here because this is the composition root: the
            # one place the engine is handed in, so a run through the
            # runtime's own door is a run whose delegated external children
            # open or reuse a thread under the task lineage. The memory half
            # is deliberately absent: it serves ``run_segment``'s context
            # assembly, which the orchestrator never drives — it links
            # threads, the CLI's door runs them — and the engine is
            # stateless per call, so the engine a later ``paa thread run``
            # builds over this same runtime loses nothing by the difference.
            from paa.thread.engine import ThreadEngine

            thread_engine = ThreadEngine(
                ledger=ledger,
                home=settings.home,
                sandbox=sandbox,
            )
            # The memory hub's recall door for an external child's prompt
            # (#408): the same FactRepository the coder's recall_facts tool
            # reads, built over the same db the ledger writes — the
            # orchestrator gets the door, never the substrate.
            from paa.memory.facts import FactRepository

            orchestrator = ChiefOrchestrator(
                ledger,
                context_builder=agents["context_builder_planner"],
                worker_context_builder=agents["context_builder_worker"],
                planner=agents["strategic_planner"],
                policy=agents["policy_risk"],
                worker=agents["worker"],
                critic=agents["critic"],
                router=agents.get("router"),
                coding=agents.get("coding"),
                queue=queue,
                backpressure=backpressure,
                recovery=recovery,
                permission_mode=settings.policy.mode,
                policy_profile=settings.policy.profile,
                tracer=tracer,
                subagent_registry=specialist_rows,
                package_trust_boundary=specialist_boundary,
                thread_engine=thread_engine,
                fact_repository=FactRepository(db),
            )

            runtime = cls(
                settings=settings,
                db=db,
                ledger=ledger,
                orchestrator=orchestrator,
                recovery=recovery,
                model_router=model_router,
                vector_store=vector_store,
                graph_store=graph_store,
                queue=queue,
                embedder=embedder,
                agents=agents,
                sandbox=sandbox,
                memory_creator=memory_creator,
                tracer=tracer,
                metrics=metrics,
                runs=runs,
                specialist_registry=specialist_registry,
                usage_recorder=usage_recorder,
            )
            _bind_coding_specialist(runtime)
            if run_recovery:
                await runtime.boot_recovery()

            log.info(
                "runtime.built",
                vector=type(vector_store).__name__ if vector_store else None,
                graph=type(graph_store).__name__ if graph_store else None,
                queue=type(queue).__name__ if queue else None,
                mode=settings.policy.mode.value,
            )
            return runtime
        except BaseException:
            with contextlib.suppress(Exception):
                await db.close()
            raise


# ---------------------------------------------------------------------------
# Optional-backend construction. Each returns a working object or None/fallback,
# never raises — a missing extra must degrade the runtime, not stop it booting.
# ---------------------------------------------------------------------------


def _try_vector(settings: Settings) -> tuple[Any, Any]:
    try:
        from paa.models import get_embedder
        from paa.storage.vector import get_vector_store

        store = get_vector_store(settings)
        embedder = get_embedder(settings.models)
        return store, embedder
    except Exception as exc:
        log.warning("runtime.vector_unavailable", error=str(exc))
        return None, None


def _try_graph(settings: Settings, db: RelationalBackend) -> Any:
    try:
        from paa.storage.graph import get_graph_store

        return get_graph_store(settings.storage, db)
    except Exception as exc:
        log.warning("runtime.graph_unavailable", error=str(exc))
        return None


def _try_queue(settings: Settings, db: RelationalBackend) -> Any:
    try:
        from paa.storage.queue import get_queue

        return get_queue(settings, db)
    except Exception as exc:
        log.warning("runtime.queue_unavailable", error=str(exc))
        return None


def _try_snapshotter(settings: Settings) -> Any:
    """Build the workspace snapshotter recovery's sweep reconciles against.

    WS-H5 / FX-12 follow-up: the boot sweep compares each lineage's workspace
    against its last checkpoint and rolls drift back — but only when the
    engine was given a :class:`~paa.ledger.recovery.WorkspaceSnapshotter`.
    The adapter (see :mod:`paa.validation.workspace`) mirrors every tree it
    checkpoints into a content-addressed backup area; it needs nowhere to put
    those mirrors but a directory it may create, so the backup root is derived
    here from the runtime state area (``<home>/state``, the same directory the
    SQLite database lives in, which ``settings.ensure_directories`` has
    already created by this point) rather than inside any workspace — a
    restore deletes everything under the workspace the manifest does not
    list, so the backups must live where that sweep can never reach them.

    Same contract as every ``_try_*`` above: a working snapshotter or ``None``,
    never a raise. ``None`` costs drift detection (the engine warns and skips
    reconciliation, exactly as before this wiring existed) and must never cost
    the boot.
    """
    try:
        from paa.validation.workspace import WorkspaceSnapshotterAdapter

        return WorkspaceSnapshotterAdapter(
            backup_root=settings.home / "state" / "workspace_restore_backups"
        )
    except Exception as exc:
        log.warning("runtime.snapshotter_unavailable", error=str(exc))
        return None


def _try_blob_store(settings: Settings) -> Any:
    """Build the cold-lake store the recovery sweep resolves blob stubs with.

    RX-12B follow-up (N2.6 plumbing): a pipeline-call outcome whose payload
    passed the inline limit is journalled as a blob stub, and the
    interrupted-call scan reads a call's ``seq`` out of that payload. A store
    here lets the sweep resolve and verify the stub (
    :func:`paa.ledger.events.resolve_blobbed_payload` checks the digest and the
    canonical bytes); without one the scan falls back to the sealed
    discriminator ``call:<seq>:KIND``, the identity that survives blobbing by
    design — resolution fidelity, never correctness.

    Same contract as every ``_try_*`` above: a working store or ``None``,
    never a raise. ``None`` costs fidelity only and must never cost the
    boot. The import stays lazy so a laptop install without the S3 extra
    stays importable, and an S3 deployment whose server is unreachable at
    boot (the store's constructor ensures the bucket exists, a network
    round trip) degrades here rather than failing to start — the sweep
    still answers through the discriminator, and the pipelines journal
    re-threading the same factory on its own paths is unaffected.
    """
    try:
        from paa.storage.coldlake import get_blob_store

        return get_blob_store(settings.storage)
    except Exception as exc:
        log.warning("runtime.blob_store_unavailable", error=str(exc))
        return None


def _wire_specialists(db: RelationalBackend, settings: Settings) -> tuple[Any, Any, Any]:
    """(C1) The specialist install wiring: registry, boundary, manifest rows.

    Returns ``(package_trust_boundary, subagent_registry, install_registry)``
    for the orchestrator's two injection seams plus the runtime's own close
    hook, or ``(None, None, None)`` — never a raise — when the wiring cannot
    be built. ``None`` costs the *installed-package* dispatches only: gate 10
    keeps its documented fail-closed default (``UNTRUSTED_PACKAGE`` for a
    package-bound row) and every shipped unbound row dispatches exactly as
    before, so a boot this degrades on is a boot that still works.

    The shape is INV-04 Option A: a DB-backed
    :class:`~paa.marketplace.specialist_registry.SpecialistInstallRegistry`
    over the installer's own evidence table (plus the module-owned
    revocation store and the additive ``package_digest`` column), wrapped in
    the existing
    :class:`~paa.marketplace.specialist_runtime.RegistryPackageTrustBoundary`
    and passed to ``ChiefOrchestrator(package_trust_boundary=...)`` — the
    seam the orchestrator has carried since WS3, which the ambient runtime
    simply never fed. The installed records are projected into a manifest
    registry through the *existing* ``SubagentRegistry.register`` (the
    raised refusals — a binding or tier overclaim, a manifest id already
    taken — are operator-facing: they are logged as warnings and the one
    offending record is skipped, so one bad package cannot cost the others
    their trust wiring, and no refusal is weakened to let one through).

    The registry serves the embedded SQLite backend (a synchronous read
    path over the local file the Protocol's sync surface needs); a
    PostgreSQL backend gets the warning and the fail-closed default — a
    named follow-up, not a silent ignore.

    Last, the C6 boot reconcile sweep (recovers abandoned replacement
    transactions via the per-package ``flock`` lock, tx marker, and row
    digest verification, then reclaims orphaned ``<version>`` dirs) runs
    here, after the DB is connected, in its own degrade-never-raise guard
    so a sweep failure can never cost the wiring.
    """
    registry: Any = None
    try:
        from paa.agents.manifest import shipped_registry
        from paa.marketplace.specialist_registry import (
            SpecialistInstallRegistry,
            manifest_row,
        )
        from paa.marketplace.specialist_runtime import RegistryPackageTrustBoundary

        path = getattr(db, "path", None)
        if not isinstance(path, Path):
            log.warning(
                "runtime.specialist_registry_unavailable",
                backend=type(db).__name__,
                detail="the specialist registry v1 serves the embedded sqlite "
                "backend; package-bound rows fail closed on postgres",
            )
            return None, None, None
        registry = SpecialistInstallRegistry(path, settings.home)
        registry.ensure_tables()
        boundary = RegistryPackageTrustBoundary(registry)
        rows = shipped_registry()
        for record in registry.installed_records():
            try:
                rows.register(manifest_row(record))
            except PaaError as exc:
                # The registry's own refusals (manifest.py) are
                # operator-facing boundary conditions: logged, and the one
                # offending record stays undispatchable rather than being
                # widened to fit.
                log.warning(
                    "runtime.specialist_manifest_refused",
                    manifest=record.manifest_id,
                    package=record.declaration.package_name,
                    error=redact(str(exc)),
                )
        try:
            removed = registry.reconcile_staging()
            if removed:
                log.info("runtime.specialist_orphans_reclaimed", removed=removed)
        except Exception as exc:
            log.warning("runtime.specialist_reconcile_failed", error=redact(str(exc)))
        return boundary, rows, registry
    except Exception as exc:
        # The registry's dedicated connection, if one opened before the
        # failure, is this failure's to close — degrade-never-raise must not
        # be degrade-and-leak.
        if registry is not None:
            with contextlib.suppress(Exception):
                # Sync arm, sync close: the async ``close()`` cannot be
                # awaited here, and calling it un-awaited closes nothing
                # (a dropped coroutine) — ``dispose`` is the synchronous
                # release of the same connection.
                registry.dispose()
        log.warning("runtime.specialist_wiring_unavailable", error=redact(str(exc)))
        return None, None, None


def _build_memory_creator(
    settings: Settings,
    db: RelationalBackend,
    model_adapter: Any,
    *,
    vector_store: Any = None,
    embedder: Any = None,
    ledger: Any = None,
) -> Any:
    """Build the Memory Creator with its extractor wired from configuration.

    Extraction is rule-based by default (``settings.memory.extraction_model``
    empty, unchanged behavior). When the flag is non-empty the LLM-backed
    extractor (``LLMFactExtractor``, supplied by T-003) is used; it is resolved
    lazily so a configured-but-not-yet-implemented extractor degrades to the
    rule-based default rather than crashing boot.

    C01: when ``vector_store`` and ``embedder`` are both available (the
    :func:`_try_vector` result threaded from :meth:`Runtime.build`), a
    ``VectorEmbeddingSink`` is attached so new facts are embedded. DECISION:
    keyword-only params thread the already-built pair rather than rebuilding
    inside this function — rebuilding would double-construct the store and
    needlessly reload the embedder, and keyword-only defaults keep the
    existing 3-positional-arg calls (tests) working unchanged. When either
    is missing, or construction fails, the creator degrades to
    ``embedding_sink=None`` with a warning, matching the degrade-never-raise
    factory pattern; boot must not fail on a missing vector extra.
    """
    import paa.memory.creator as _creator_mod

    MemoryCreator = _creator_mod.MemoryCreator
    extractor: Any = None
    if settings.memory.extraction_model:
        try:
            extractor_cls = getattr(_creator_mod, "LLMFactExtractor", None)
            if extractor_cls is not None:
                extractor = extractor_cls(
                    model=model_adapter,
                    max_retries=settings.models.max_transport_retries,
                    timeout=settings.models.request_timeout_seconds,
                )
        except Exception as exc:  # degradation path: never crash boot on a model
            log.warning("runtime.llm_extractor_unavailable", error=redact(str(exc)))

    embedding_sink: Any = None
    if vector_store is not None and embedder is not None:
        try:
            embedding_sink = _creator_mod.VectorEmbeddingSink(vector_store, embedder)
        except Exception as exc:  # degradation path: never crash boot on vectors
            # PLAN:integration-fix:P001
            log.warning("memory.embedding_sink", status="degraded", error=redact(str(exc)))
            embedding_sink = None
    else:
        # Plain missing-backends case is expected on intentional minimal
        # installs (enable_optional_backends=False or D2a degrade-never-raise)
        # and when _try_vector already warned with runtime.vector_unavailable.
        # Keep it debug so an intentional minimal boot does not train
        # operators to ignore the one case that matters (R-W1-003).
        log.debug("memory.embedding_sink", status="degraded")
    if embedding_sink is not None:
        embedder_name = getattr(embedder, "model_name", type(embedder).__name__)
        log.info("memory.embedding_sink", status="wired", embedder=embedder_name)
    # F13: forward the runtime's own drain cap. The creator resolves the cap
    # from the process-wide ``get_settings()`` singleton when the kwarg is
    # absent, which silently mixed settings sources whenever a runtime's
    # Settings differ from the cached global (a real path: the chat CLI and
    # the coder forward caller Settings) — the same settings-source discipline
    # as the daemon's DecaySweeper forward (FINAL-02) and curator.py. Default
    # deployments pass the same value from both sources, so they are
    # byte-identical.
    return MemoryCreator(
        db,
        extractor=extractor,
        embedding_sink=embedding_sink,
        ledger=ledger,
        drain_max_per_second=settings.memory.drain_max_per_second,
    )


async def _acquire_sandbox(settings: Settings, *, unattended: bool = False) -> Any:
    """Select a sandbox backend without letting a slow probe stall boot.

    ``get_sandbox("auto")`` probes docker then WSL; a cold WSL VM can take
    10-15s to answer its healthcheck. Boot must not wait for that
    indefinitely, so the probe is bounded — on timeout or any failure it
    degrades to the always-available subprocess backend. This mirrors the
    factory's own philosophy (auto degrades, never fails) while making the
    degradation *fast*.

    The bound is **longer than the whole auto walk's probe budget** (the
    Docker and WSL healthchecks sum to ~35s), so an inner probe is what
    gives out first and it can clean up after itself. A shorter outer
    bound would cancel the inner wait instead, and a cancelled wait leaves
    the daemon's child process running.

    **Unattended boots do not degrade silently (P2-1).** When
    ``unattended=True`` and ``PAA_ALLOW_PROCESS_SANDBOX`` is unset, a probe
    timeout or failure *refuses* rather than falls back to subprocess:
    the daemon nobody is watching is the exact hazard the refusal exists
    for. Interactive boots keep the fast degrade.
    """
    import asyncio

    from paa.config import SandboxSettings
    from paa.sandbox import ProcessSandboxRefused, get_sandbox

    try:
        return await asyncio.wait_for(
            get_sandbox(
                settings.sandbox,
                unattended=unattended,
                allow_process_sandbox=settings.allow_process_sandbox,
            ),
            timeout=_SANDBOX_PROBE_BOUND_SECONDS,
        )
    except ProcessSandboxRefused:
        # The walk itself refused (unattended + weak backend): pass the
        # refusal through untouched — the message already names the
        # backend, the advisory containment and the escape hatch.
        raise
    except TimeoutError:
        # A bare TimeoutError carries no message, and this log line is the
        # one that announces a containment downgrade. It has to say *why*.
        log.warning(
            "runtime.sandbox_probe_fell_back_to_subprocess",
            error=(
                f"the sandbox probe did not answer within "
                f"{_SANDBOX_PROBE_BOUND_SECONDS}s"
            ),
        )
    except Exception as exc:
        log.warning("runtime.sandbox_probe_fell_back_to_subprocess", error=str(exc))
    if unattended and not settings.allow_process_sandbox:
        raise ProcessSandboxRefused(backend="subprocess", isolation="PROCESS")
    try:
        return await get_sandbox(SandboxSettings(backend="subprocess"))
    except Exception as inner:
        log.warning("runtime.sandbox_unavailable", error=str(inner))
        return None


async def _build_agents(
    *,
    settings: Settings,
    db: RelationalBackend,
    model_adapter: Any,
    vector_store: Any,
    graph_store: Any,
    embedder: Any,
    sandbox: Any = None,
) -> dict[str, Agent]:
    """Construct the core agent hierarchy, each with its dependencies."""
    anti_goals = _load_anti_goals(settings)

    planner_ctx = PlannerContextBuilder(
        db=db, vector_store=vector_store, graph_store=graph_store, embedder=embedder
    )
    worker_ctx = WorkerContextBuilder(
        db=db, vector_store=vector_store, graph_store=graph_store, embedder=embedder
    )
    planner = StrategicPlanner(model=model_adapter)
    policy = PolicyRiskAgent(
        db=db,
        vector_store=vector_store,
        embedder=embedder,
        settings=settings.policy,
        workspace_root=settings.storage.workspace_root,
        anti_goals=anti_goals,
    )
    # The critic runs deterministic validation first, model second. The
    # engine's verdict is authoritative and can only downgrade (RFC §13).
    validator = None
    try:
        from paa.validation.engine import DeterministicValidationEngine

        validator = CriticValidatorAdapter(
            DeterministicValidationEngine(),
            workspace_root=settings.storage.workspace_root,
        )
    except Exception as exc:
        log.warning("runtime.validator_unavailable", error=str(exc))
    critic = CriticReviewer(model=model_adapter, validation_engine=validator)
    router = TaskRouter(model=model_adapter, min_agents=3)

    worker = WorkerCell(sandbox=sandbox)
    agents: dict[str, Agent] = {
        "context_builder_planner": planner_ctx,
        "context_builder_worker": worker_ctx,
        "strategic_planner": planner,
        "policy_risk": policy,
        "critic": critic,
        "router": router,
        "worker": worker,
    }
    # Wiring status of the worker context builder (#413): ``Runtime.build``
    # passes ``worker_ctx`` to ``ChiefOrchestrator`` as
    # ``worker_context_builder``, which populates
    # ``StageAgents.worker_context_builder``. Before each plan step,
    # ``BuiltinPlanExecuteCritique._execute_steps`` dispatches
    # ``AgentRole.CONTEXT_BUILDER_WORKER`` so the worker packet is hydrated
    # with both hard rules enforced:
    # 1. no narrative domains enter the sandbox worker packet;
    # 2. no vacant required primitives (``hydration_required`` refuses cleanly).
    # It also stays registered under ``context_builder_worker`` so explicit
    # delegation by name (``mediate_delegation``) remains available alongside
    # the wired built-in pipeline stage.
    # ADR-0041 pilot: the coding specialist registers only when its nested
    # toggle is on. Disabled means absent (not a placeholder): delegation to
    # "coding" then returns the orchestrator's no-agent failure. The router is
    # consulted at intake when the choice is real and bypassed when the
    # caller names the target or a modality (ADR-0011; the call site is
    # ``ChiefOrchestrator._route_request``, issue #404).
    if settings.specialists.coding.enabled:
        agents["coding"] = CodingSpecialist(model=model_adapter)
    return agents


def _load_anti_goals(settings: Settings) -> list[str]:
    """Read anti-goal lines from the vault, if the file exists.

    Missing file is not an error — a fresh install has no anti-goals yet, and
    the policy agent simply has nothing extra to refuse. The read is
    ``errors="replace"`` (F14): an operator-saved file in a legacy encoding
    (cp1252 is the default Notepad ANSI code page on the documented Windows
    target) decodes lossily — U+FFFD on the bad bytes — instead of raising
    ``UnicodeDecodeError`` out of ``_build_agents`` → ``Runtime.build`` and
    aborting boot over a policy-supplement file. Fence behaviour is
    deliberately untouched: this stays the fence-unaware line reader the
    WS-15 anti-goals tests pin.
    """
    path = settings.storage.vault_path / "anti_goals.md"
    if not path.exists():
        return []
    lines = [
        line.strip().lstrip("-* ").strip()
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    return [line for line in lines if line]


def _bind_coding_specialist(runtime: Runtime) -> None:
    """Attach runtime-owned coder tools and journals to the coding specialist (#305)."""
    coding = runtime.agents.get("coding")
    if not isinstance(coding, CodingSpecialist):
        return

    def _tools_factory(workspace: Path | None) -> dict[str, Any]:
        from paa.coder.runtime_tools import build_runtime_tools

        tools: dict[str, Any] = dict(build_runtime_tools(runtime))
        if workspace is not None and workspace.is_dir():
            # ``build_work_tools`` lives in ``paa.coder.agent`` (there is no
            # ``paa.coder.work_tools`` module) and takes the runtime itself —
            # it pulls the sandbox off the runtime internally and merges the
            # filesystem/shell/git catalogues bound to this one workspace
            # into the same single ``{name: Tool}`` dict the coder loop
            # composes through.
            from paa.coder.agent import build_work_tools
            from paa.coder.workspace import Workspace

            tools.update(build_work_tools(runtime, Workspace(workspace)))
        return tools

    coding.bind_runtime(
        ledger=runtime.ledger,
        # A real cold-lake store, not a field the Runtime never had: the
        # classic coder loop wires ``get_blob_store(settings.storage)``
        # exactly so an oversized journal payload (a >8 KB tool call —
        # ordinary coding work) is journalled as a blob instead of raising
        # out of ``facade.think`` and aborting the whole delegation. Same
        # degrade-never-raise factory the recovery engine's wiring uses
        # (``_try_blob_store``); a second CAS instance over the same root
        # is the intended use.
        blob_store=_try_blob_store(runtime.settings),
        tools_factory=_tools_factory,
        transcript_dir=runtime.settings.home / "coder" / "transcripts",
        model_router=runtime.model_router,
    )
async def _close_sandbox(sandbox: Any) -> None:
    """Release the sandbox backend, supporting both async and sync closers.

    Prefers ``aclose`` over ``close`` when present, awaits any awaitable
    result, and safely skips backends (or test doubles) that omit both.
    """
    if sandbox is None:
        return
    closer = getattr(sandbox, "aclose", None) or getattr(sandbox, "close", None)
    if closer is None:
        return
    result = closer()
    if inspect.isawaitable(result):
        await result
