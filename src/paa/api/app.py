"""FastAPI ingestion app — the runtime's edge.

RFC §9 boundary: this layer is a **type-safe parser and validator only**. It
does not hold application state, make model calls, or write to operational
tables directly. A request becomes either a ledger event (via the orchestrator)
or a cold-lake row (via the signal repository), and nothing more.

Three guarantees enforced here:

* **Loopback only.** ``Settings.api_host`` is validated to be loopback unless
  ``PAA_ALLOW_NON_LOOPBACK=1``, so the RFC's "no public edge ingestion" rule is
  a startup check, not a deployment note.
* **Bearer auth on every mutating route (P2-5, D2).** Even on loopback, any
  local user can otherwise approve a gate or submit a task — the loopback
  bind constrains the *network* path, not the *principal*. The token is
  resolved once at ``create_app``: ``PAA_API_TOKEN`` when set, else
  ``PAA_HOME/api-token`` (generated, mode 0600, if absent). Non-loopback
  binds refuse to start without the explicit env value (the settings
  validator). Read-only routes stay open.
* **Backpressure, not collapse.** When the queue is deep, non-essential
  ingestion returns HTTP 429 rather than accepting work the runtime cannot keep
  up with (RFC §6.2).

FastAPI is imported lazily inside :func:`create_app` so the rest of the package
imports without the ``api`` extra installed. Typing this module needs that
extra too: the route decorators carry FastAPI's real types, and the ``dev``
extra installs it.
"""

from __future__ import annotations

import hmac
import os
import secrets
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

import structlog

from paa import __version__
from paa.api.schemas import (
    GateRequest,
    HealthResponse,
    LedgerEventView,
    SignalRequest,
    SignalResponse,
    TaskRequestBody,
    TaskStatusResponse,
    TaskSubmitResponse,
)
from paa.core.errors import PaaError
from paa.memory.touch import touch_recalled
from paa.models.base import redact

if TYPE_CHECKING:
    from fastapi import FastAPI

    from paa.runtime import Runtime

__all__ = ["create_app"]

log = structlog.get_logger(__name__)

#: The bearer-token file the app resolves when ``PAA_API_TOKEN`` is unset
#: (P2-5). Mode 0600 by construction; the directory is the settings home.
API_TOKEN_FILENAME = "api-token"


def resolve_api_token(home: Path, explicit: str | None) -> str:
    """The bearer token the mutating routes will require (P2-5).

    Resolution order: the operator's explicit ``PAA_API_TOKEN`` first (used
    verbatim, nothing written); else the token file at ``home/api-token`` —
    read if present, generated and stored (mode 0600) if absent. A token
    that cannot be read or written is a startup failure, not a warning: an
    app that authenticates against a token it could not establish is an
    app whose gate approvals are up for grabs to any local user.
    """
    if explicit is not None:
        if not explicit.strip():
            # The env shape PAA_API_TOKEN= (empty) is a *value*, not an
            # absence — pydantic-settings hands the empty string straight
            # through — and authenticating against "Bearer " is either a
            # silent lockout or, on stacks that preserve trailing OWS, a
            # token any request carries. Refuse it as loudly as the empty
            # *file* below: the one security boundary this module owns.
            raise PaaError(
                "PAA_API_TOKEN is set but empty — an empty token is not a "
                "credential; set a real value or unset the variable to "
                "fall back to the token file"
            )
        return explicit
    token_path = home / API_TOKEN_FILENAME
    if token_path.exists():
        token = token_path.read_text(encoding="utf-8").strip()
        if token:
            return token
        raise PaaError(
            f"{token_path} is empty — the API cannot authenticate against a "
            "blank token; delete the file to regenerate, or set PAA_API_TOKEN"
        )
    token = secrets.token_urlsafe(32)
    # Write with mode 0600 from the first byte: never create-then-chmod,
    # which leaves a window where the secret is group-readable.
    fd = os.open(token_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, token.encode("utf-8"))
    finally:
        os.close(fd)
    log.info("api.api_token_generated", path=str(token_path), mode="0600")
    return token


def create_app(runtime: Runtime) -> FastAPI:
    """Build the FastAPI app bound to an already-built :class:`Runtime`.

    The runtime is injected rather than built here so the app and the daemon
    share one runtime (one database, one ledger) and so tests can pass a
    runtime wired with fakes.
    """
    from fastapi import Depends, FastAPI, Header, HTTPException

    app = FastAPI(
        title="PAA Ingestion API",
        version=__version__,
        summary="Local-first cognitive runtime — ingestion edge",
    )

    # -- the bearer token every mutating route requires (P2-5, D2) ----
    api_token = resolve_api_token(runtime.settings.home, runtime.settings.api_token)
    app.state.api_token = api_token

    def _require_bearer_token(
        authorization: str | None = Header(default=None),
    ) -> None:
        """401 unless the request carries this run's bearer token.

        The loopback bind constrains the network path, not the principal:
        without the token check, any local user could approve a gate or
        submit work. Read-only routes do not carry this dependency.
        """
        supplied = authorization or ""
        expected = f"Bearer {api_token}"
        if not hmac.compare_digest(supplied.encode(), expected.encode()):
            raise HTTPException(
                status_code=401,
                detail=(
                    "the mutating endpoints require the API bearer token "
                    "(Authorization: Bearer <token>; PAA_HOME/api-token, mode "
                    "0600 — or the PAA_API_TOKEN the operator set)"
                ),
            )

    _auth = [Depends(_require_bearer_token)]


    # -- health --------------------------------------------------------
    @app.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        # Count actual open tasks. Chat, coder, pipeline and extension audit
        # lineages remain in the append-only ledger but are not runnable work.
        from paa.ledger.recovery import open_task_correlations

        open_tasks = len(await open_task_correlations(runtime.ledger, limit=None))
        # PLAN:integration-fix:P006 — additive panel fields from the one
        # shared builder the TUI uses (tui.runner.build_panel_fields), so
        # both surfaces read the same runtime fact the same way. Imported
        # function-locally to keep the TUI out of this module's import time.
        # The builder never raises (per-panel isolation), so a failing panel
        # source is null here, never a 500.
        from paa.tui.runner import build_panel_fields

        panels = await build_panel_fields(runtime.settings, runtime)
        return HealthResponse(
            status="ok",
            version=__version__,
            backends={
                # The *live* substrate, named from the object the runtime
                # actually holds. The relational backend was missing here
                # entirely, which made the one thing the deployment is most
                # particular about — the ledger's substrate — invisible.
                "relational": type(runtime.db).__name__,
                "vector": type(runtime.vector_store).__name__ if runtime.vector_store else None,
                "graph": type(runtime.graph_store).__name__ if runtime.graph_store else None,
                "queue": type(runtime.queue).__name__ if runtime.queue else None,
                "model_router": (
                    type(runtime.model_router).__name__ if runtime.model_router else None
                ),
            },
            open_tasks=open_tasks,
            attention_top=panels["attention_top"],
            memory_browser_counts=panels["memory_browser_counts"],
            decision_tracker=panels["decision_tracker"],
            autonomy_state=panels["autonomy_state"],
            agent_monitor=panels["agent_monitor"],
        )

    # -- task submission ----------------------------------------------
    @app.post("/tasks", response_model=TaskSubmitResponse, status_code=201,
           dependencies=_auth)
    async def submit_task(body: TaskRequestBody) -> TaskSubmitResponse:
        if not await _admit(runtime, essential=False):
            raise HTTPException(
                status_code=429, detail="runtime under backpressure; retry shortly"
            )
        # The client's mandate asserts the requester and basis only; the
        # server stamps the effective policy version, so the authority
        # cannot claim a policy the runtime never had (N2.4). A refused
        # mandate is a conflict with the effective policy, not a server
        # failure — 409 with the refusal recorded in the ledger.
        from paa.core.errors import PaaError

        try:
            mandate = _mandate_from_body(body.mandate, runtime)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=redact(str(exc))) from exc
        try:
            cid = await runtime.submit(
                body.goal,
                modality=body.modality,
                required_slots=body.required_slots,
                workspace_path=body.workspace_path,
                target_agent=body.target_agent,
                mandate=mandate,
            )
        except PaaError as exc:
            raise HTTPException(status_code=409, detail=redact(str(exc))) from exc
        if body.run:
            outcome = await runtime.run(cid)
            return TaskSubmitResponse(
                correlation_id=str(cid), phase=outcome.phase.value, queued=False
            )
        return TaskSubmitResponse(correlation_id=str(cid), phase="QUEUED", queued=True)

    @app.get("/tasks/{correlation_id}", response_model=TaskStatusResponse, dependencies=_auth)
    async def task_status(correlation_id: str) -> TaskStatusResponse:
        cid = _parse_uuid(correlation_id)
        await _require_task_lineage(cid)
        p = await runtime.project(cid)
        return TaskStatusResponse(
            correlation_id=p.correlation_id,
            phase=p.phase.value,
            modality=p.modality.value,
            plan_steps=len(p.plan_steps),
            completed_steps=p.completed_steps,
            current_step_index=p.current_step_index,
            attempts=p.attempts,
            tokens_consumed=p.tokens_consumed,
            awaiting_reason=p.awaiting_reason,
            policy_reason=p.policy_reason,
            errors=p.errors,
            is_terminal=p.is_terminal,
        )

    @app.post("/tasks/{correlation_id}/gate", response_model=TaskStatusResponse,
           dependencies=_auth)
    async def clear_gate(correlation_id: str, body: GateRequest) -> TaskStatusResponse:
        cid = _parse_uuid(correlation_id)
        await _require_task_lineage(cid)
        from paa.core.errors import PaaError

        try:
            await runtime.orchestrator.clear_human_gate(
                cid,
                approved=body.approved,
                note=body.note,
                approver=body.approver.model_dump(),
            )
        except PaaError as exc:
            raise HTTPException(status_code=409, detail=redact(str(exc))) from exc
        return await task_status(correlation_id)

    @app.post("/tasks/{correlation_id}/correction", status_code=202,
           dependencies=_auth)
    async def record_correction(correlation_id: str, body: dict[str, Any]) -> dict[str, str]:
        """Record a user correction for one lineage.

        Hand-validated here rather than by a pydantic body model — the
        schemas module is not this file's to edit, and the raw dict admits
        values the ledger payload must never carry. A missing, null,
        non-string or empty ``correction`` is a 422 (a coercion here would
        store ``"None"`` or a repr into the ``USER_CORRECTION`` payload the
        reflection engine consumes); an unknown correlation id is a 404 via
        ``ledger.head``, like ``task_status``.
        """
        cid = _parse_uuid(correlation_id)
        await _require_task_lineage(cid)
        correction = body.get("correction")
        if not isinstance(correction, str) or not correction:
            raise HTTPException(
                status_code=422, detail="correction must be a non-empty string"
            )
        await runtime.orchestrator.record_correction(cid, correction)
        return {"status": "recorded"}

    # -- ledger (explainability) --------------------------------------
    @app.get("/ledger/{correlation_id}", response_model=list[LedgerEventView], dependencies=_auth)
    async def ledger(correlation_id: str) -> list[LedgerEventView]:
        cid = _parse_uuid(correlation_id)
        events = await runtime.ledger.read_correlation(cid)
        if not events:
            raise HTTPException(status_code=404, detail="no such task")
        return [
            LedgerEventView(
                sequence_id=e.sequence_id,
                state_version=e.state_version,
                event_type=e.event_type.value,
                agent_role=e.agent_role,
                recorded_at=e.recorded_at.isoformat(),
                payload=e.payload,
            )
            for e in events
        ]

    # -- raw signal ingestion -----------------------------------------
    # Built once per app, not once per request: with an S3 cold lake the
    # store construction opens a boto3 client and performs a synchronous
    # ``_ensure_bucket()`` round trip — per request that was an unclosed
    # heavyweight client plus a blocking network call on the event loop,
    # for every ingest and every list. The runtime builds its stores once
    # in ``Runtime.build``; the edge reuses this one.
    signal_repo = _signal_repo(runtime)

    @app.post("/signals", response_model=SignalResponse, status_code=201,
           dependencies=_auth)
    async def ingest_signal(body: SignalRequest) -> SignalResponse:
        from paa.core.errors import StorageError

        # Signal ingestion is essential-ish but still shed under hard overload.
        if not await _admit(runtime, essential=False):
            raise HTTPException(status_code=429, detail="ingestion under backpressure")
        repo = signal_repo
        if repo is None:
            raise HTTPException(status_code=503, detail="cold lake not configured")
        # record() is idempotent on (channel, external_id) and reports the
        # insert-vs-incumbent outcome in the same operation the unique index
        # arbitrates: `created` is False for the pre-check hit AND for the
        # race loser whose INSERT the unique index rejected. `duplicate` is
        # its exact negation — no pre-read here, so two concurrent deliveries
        # of one external_id can never both answer duplicate=false (#292).
        # Reported via the flag rather than a status code so the endpoint's
        # return type stays a clean model (dynamic status needs a Response
        # injection, which `from __future__ import annotations` + a
        # lazily-imported FastAPI type cannot express).
        try:
            result = await repo.record(body.channel, body.payload, body.external_id)
        except StorageError as exc:
            # A payload that is not valid JSON is the client's error, not the
            # server's: ``SignalRequest.payload`` admits a raw string, and the
            # repository refuses one that does not parse. Mapped like every
            # other client-input failure in this file — 4xx with the redacted
            # reason, never an unhandled 500.
            raise HTTPException(status_code=400, detail=redact(str(exc))) from exc
        return SignalResponse(
            signal_id=result.signal.id,
            channel=result.signal.channel,
            duplicate=not result.created,
        )

    # -- memory recall ----------------------------------------------------
    from paa.api.schemas import BatchReportView, FactView, SignalView
    from paa.memory.creator import MemoryCreator
    from paa.memory.facts import FactRepository

    @app.get("/memory/facts", response_model=list[FactView], dependencies=_auth)
    async def list_facts(entity: str | None = None) -> list[FactView]:
        """Live facts for an entity, ranked by effective confidence."""
        if not await _admit(runtime, essential=False):
            raise HTTPException(status_code=429, detail="memory under backpressure")
        facts = await FactRepository(runtime.db).query_facts(entity_id=entity)
        await touch_recalled(runtime.db, [f.id for f in facts])
        return [
            FactView(
                id=f.id,
                entity_id=f.entity_id,
                predicate=f.predicate,
                object_value=f.object_value,
                confidence=f.confidence,
                domain=f.domain,
                source_signal_id=f.source_signal_id,
            )
            for f in facts
        ]

    @app.get("/memory/search", response_model=list[FactView], dependencies=_auth)
    async def search_facts(q: str) -> list[FactView]:
        """Keyword fallback over fact predicates and object values."""
        if not await _admit(runtime, essential=False):
            raise HTTPException(status_code=429, detail="memory under backpressure")
        try:
            facts = await FactRepository(runtime.db).search_facts_by_text(query=q)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=redact(str(exc))) from exc
        await touch_recalled(runtime.db, [f.id for f in facts])
        return [
            FactView(
                id=f.id,
                entity_id=f.entity_id,
                predicate=f.predicate,
                object_value=f.object_value,
                confidence=f.confidence,
                domain=f.domain,
                source_signal_id=f.source_signal_id,
            )
            for f in facts
        ]

    @app.get("/memory/signals", response_model=list[SignalView], dependencies=_auth)
    async def list_signals(status: str | None = None) -> list[SignalView]:
        """Cold-lake signals, optionally filtered by sync_status."""
        if not await _admit(runtime, essential=False):
            raise HTTPException(status_code=429, detail="memory under backpressure")
        repo = signal_repo
        if repo is None:
            raise HTTPException(status_code=503, detail="cold lake not configured")
        try:
            signals = await repo.list(status=status, limit=50)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=redact(str(exc))) from exc
        return [
            SignalView(
                id=s.id,
                channel=s.channel,
                external_id=s.external_id,
                sync_status=s.sync_status,
                received_at=s.received_at.isoformat(),
                processed_at=s.processed_at.isoformat() if s.processed_at else None,
                error_detail=s.error_detail,
            )
            for s in signals
        ]

    @app.post("/memory/drain", response_model=BatchReportView, status_code=200,
            dependencies=_auth)
    async def drain_memory(limit: int = 25) -> BatchReportView:
        """Run one MemoryCreator batch over unprocessed cold-lake signals."""
        if not await _admit(runtime, essential=False):
            raise HTTPException(status_code=429, detail="memory under backpressure")
        # Server-side clamp. The query param carries no bound and the substrate
        # does no range validation either: on SQLite `LIMIT -1` means
        # *unbounded*, so limit=-1 (or any huge value) claims the whole
        # unprocessed backlog in one request — against the endpoint's
        # one-batch semantics, and a crash mid-batch would strand every row it
        # flipped to `processing` (this claim path has no queue visibility
        # timeout).
        limit = max(1, min(limit, 500))
        creator = runtime.memory_creator or MemoryCreator(runtime.db)
        report = await creator.run_batch(limit=limit)
        # C02: drain the pending-embedding backlog after the signal batch
        # so facts committed while the sink was absent/erroring get indexed.
        try:
            await creator.drain_pending_embeddings()
        except Exception as exc:
            log.error("api.embedding_drain_failed", error=redact(str(exc)))
        return BatchReportView(**report.summary())

    log.info("api.app_created", version=__version__)

    async def _require_task_lineage(cid: uuid.UUID) -> None:
        """Reject audit-only ledger histories from task-control endpoints."""
        if await runtime.ledger.head(cid) is None:
            raise HTTPException(status_code=404, detail="no such task")
        from paa.ledger.recovery import is_task_lineage

        # Classification needs only the lineage's distinct kinds — one
        # bounded read, never the event rows a rejection scan used to pull.
        kinds = await runtime.ledger.read_correlation_event_types(cid)
        if not is_task_lineage(cid, kinds):
            raise HTTPException(status_code=404, detail="no such task")

    return _register_inbox_routes(_register_hierarchy_routes(app, runtime, _auth), runtime, _auth)


# ---------------------------------------------------------------------------


def _mandate_from_body(body: Any, runtime: Runtime) -> Any:
    """The server-side mandate for a submission body, or ``None``.

    The client asserts the requester and basis; the effective policy
    version is stamped here from the runtime's own settings. ``None`` (no
    mandate in the body) stays ``None`` — the runtime submits it as
    implicit, which strict mode may then refuse.

    The run's quotas (P2-4) ride the scope: ``tool_call_limit`` and
    ``cost_ceiling_usd`` come validated off the request model (non-negative
    or ``None``), so the API grant path can mint a scoped mandate without
    ever hand-rolling a second validation — a value the edge accepted is a
    value :class:`~paa.ledger.mandate.Scope` already accepts.
    """
    if body is None:
        return None
    from paa.ledger.mandate import (
        Mandate,
        MandateBasis,
        RequesterAsserted,
        Scope,
        effective_policy_version,
    )

    return Mandate(
        requester_asserted=RequesterAsserted(kind=body.kind, id=body.id),
        basis=MandateBasis(body.basis),
        policy_version=effective_policy_version(runtime.settings.policy),
        scope=Scope(
            workspace=body.workspace,
            permission_mode=runtime.settings.policy.mode.value,
            budget=body.budget,
            tool_call_limit=body.tool_call_limit,
            cost_ceiling_usd=body.cost_ceiling_usd,
        ),
    )


async def _admit(runtime: Runtime, *, essential: bool) -> bool:
    """Backpressure gate. Returns whether the request may proceed.

    Essential control-plane traffic is always admitted; only discretionary
    ingestion is shed, and only when the queue crosses the shed threshold.
    """
    if essential or runtime.queue is None:
        return True
    try:
        from paa.storage.queue.backpressure import BackpressureController
        from paa.storage.queue.base import StreamName

        depth = await runtime.queue.depth(StreamName.ORCHESTRATOR_CORE)
        controller = BackpressureController(runtime.settings.queue)
        state = controller.assess(depth)
        return controller.should_accept(StreamName.RAW_TELEMETRY, state)
    except Exception:
        # A backpressure probe failure must not block ingestion outright.
        return True


def _signal_repo(runtime: Runtime) -> Any:
    """Build the one ``SignalRepository`` the app reuses across requests.

    Called once per :func:`create_app`, not once per request: the store
    comes from the *factory*, not from a direct construction — the factory
    reads ``storage.backend_coldlake`` and builds the local
    content-addressed store or the S3 client accordingly. Constructing the
    filesystem store here directly — which is what this used to do — meant
    that a deployment configured for S3 silently kept its payloads on the
    container's own disk, and the object store it had been given went
    unused. (And constructing it *per request* meant a fresh S3 client and
    a blocking bucket round trip on the event loop for every call, which
    is why the app now builds it once and closes over it.)
    """
    try:
        from paa.storage.coldlake import get_blob_store
        from paa.storage.coldlake.signals import SignalRepository

        cas = get_blob_store(runtime.settings.storage)
        return SignalRepository(runtime.db, cas)
    except Exception as exc:
        log.warning("api.signal_repo_unavailable", error=redact(str(exc)))
        return None


def _parse_uuid(value: str) -> uuid.UUID:
    from fastapi import HTTPException

    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="invalid correlation id") from exc


def _register_hierarchy_routes(app: FastAPI, runtime: Runtime, auth: list[Any]) -> FastAPI:
    """Register GET /tasks/{correlation_id}/hierarchy (#383) on ``app``."""
    from fastapi import HTTPException

    from paa.api.schemas import TaskHierarchyResponse
    from paa.ledger.hierarchy import project_task_hierarchy_from_ledger

    @app.get(
        "/tasks/{correlation_id}/hierarchy",
        response_model=TaskHierarchyResponse,
        dependencies=auth,
    )
    async def task_hierarchy(
        correlation_id: str,
        role: str | None = None,
    ) -> TaskHierarchyResponse:
        cid = _parse_uuid(correlation_id)
        proj = await project_task_hierarchy_from_ledger(runtime.ledger, cid)
        if proj is None:
            raise HTTPException(status_code=404, detail="no such task")
        payload = proj.to_dict()
        role_filter = role.strip() if role and role.strip() else None
        if role_filter is not None:
            payload["role_filter"] = role_filter
            payload["matched_node_ids"] = [n.node_id for n in proj.nodes_by_role(role_filter)]
        return TaskHierarchyResponse.model_validate(payload)

    return app


def _register_inbox_routes(app: FastAPI, runtime: Runtime, auth: list[Any]) -> FastAPI:
    """Register centralized task inbox & agent router endpoints (#382)."""
    from fastapi import HTTPException

    from paa.api.schemas import (
        InboxItemView,
        InboxListResponse,
        InboxRouteRequest,
        InboxRouteResponse,
        InboxSwitchRequest,
        RouteDecisionView,
    )
    from paa.ledger.inbox import (
        list_inbox_items,
        project_inbox_item,
        record_agent_switch,
        route_operator_message,
    )

    @app.get("/inbox", response_model=InboxListResponse, dependencies=auth)
    async def get_inbox(
        include_terminal: bool = False,
        limit: int = 50,
    ) -> InboxListResponse:
        clamped = max(1, min(limit, 200))
        items = await list_inbox_items(
            runtime.ledger, include_terminal=include_terminal, limit=clamped
        )
        views = [InboxItemView(**it.to_dict()) for it in items]
        return InboxListResponse(items=views, total=len(views))

    @app.post(
        "/inbox/{correlation_id}/route",
        response_model=InboxRouteResponse,
        dependencies=auth,
    )
    async def route_inbox_message(
        correlation_id: str,
        body: dict[str, Any],
    ) -> InboxRouteResponse:
        cid = _parse_uuid(correlation_id)
        try:
            req = InboxRouteRequest.model_validate(body)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        events = await runtime.ledger.read_correlation(cid)
        if not events:
            raise HTTPException(status_code=404, detail="no such task")
        item = project_inbox_item(events, correlation_id=cid)
        try:
            decision = route_operator_message(item, req.message, requested_role=req.role)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return InboxRouteResponse(
            item=InboxItemView(**item.to_dict()),
            decision=RouteDecisionView(**decision.to_dict()),
        )

    @app.post(
        "/inbox/{correlation_id}/switch",
        response_model=InboxItemView,
        dependencies=auth,
    )
    async def switch_inbox_agent(
        correlation_id: str,
        body: dict[str, Any],
    ) -> InboxItemView:
        cid = _parse_uuid(correlation_id)
        try:
            req = InboxSwitchRequest.model_validate(body)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        events = await runtime.ledger.read_correlation(cid)
        if not events:
            raise HTTPException(status_code=404, detail="no such task")
        before = project_inbox_item(events, correlation_id=cid)
        try:
            await record_agent_switch(
                runtime.ledger,
                cid,
                from_role=before.active_role,
                to_role=req.to_role,
                reason=req.reason,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        updated = project_inbox_item(await runtime.ledger.read_correlation(cid), correlation_id=cid)
        return InboxItemView(**updated.to_dict())

    return app
