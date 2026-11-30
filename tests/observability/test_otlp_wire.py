"""The OTLP wire proof — bridged mode, over a real wire, where the extra is.

Why this file exists
--------------------
The polish roadmap's validation row (C5.5,
``docs/plans/2026-11-27-polish-roadmap.md`` §4 row 1) asks for "a run
whose spans arrive at a collector". Not a run whose spans *would* arrive:
the exporter is exercised against an HTTP endpoint that actually receives
the POSTs, because the alternative — a fake transport injected under the
exporter — proves the exporter's calls and not the wire, and the wire is
the part that can break.

The collector is a threading stdlib HTTP server on loopback answering
``POST /v1/traces`` — the honest receiver for the exporter the bridge
configures (``opentelemetry.exporter.otlp.proto.http``, OTLP over HTTP,
not gRPC). The bodies are OTLP protobuf, decoded with the proto package
that exporter itself depends on, so the assertions read what a real
collector would read.

What is asserted is the same correspondence as the standalone-ring proof
in ``test_correspondence.py``, read at the collector instead of the ring:
the run's spans arrive carrying the lineage's ``correlation_id``, the
trace id on the wire is byte-identical to the trace id in the run row the
runtime wrote (the join ``hot_serving_execution_runs.trace_id`` → span,
made across a real socket), the tree structure survives the bridge (the
drive span parented on the run span), and the wire holds exactly the
spans the ring holds for that trace. The ledger is still the assertion
target: the proof first reads the lineage's own rows and confirms the run
committed, then asks whether the collector agrees.

Skipping is loud and by name: without the ``otel`` extra there is no
exporter to prove, and this module says so at import
(:func:`pytest.importorskip` with a named reason) rather than passing
vacuously. CI's ``gate (all)`` installs every extra, so the proof runs
there for real.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import AsyncIterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "opentelemetry.exporter.otlp.proto.http.trace_exporter",
    reason="the OTLP wire proof needs the otel extra (paa[otel]): the bridged "
    "mode's OTLP/HTTP exporter. CI's gate (all) installs every extra, so the "
    "proof runs there for real; a plain dev install skips here loudly and by "
    "name — never as a silent pass.",
)

from paa.config import Settings, reset_settings_cache
from paa.core.errors import PaaError
from paa.core.types import EventType, PermissionMode
from paa.ledger.replay import TaskPhase
from paa.runtime import Runtime

#: The batch processor's flush cadence, shortened for the proof. The
#: default schedule delay is 5s — honest for production, and it would make
#: this proof wait 5s for the POST it is waiting for. Read from the
#: environment at BatchSpanProcessor construction, which happens lazily on
#: the first bridged span — after this module's fixtures have set it.
_BSP_SCHEDULE_DELAY_MS = "200"

#: How long to wait for the collector to receive the spans before failing
#: with whatever actually arrived. Generous on purpose: the flush cadence
#: is 200ms and a loaded CI runner can be slower than a laptop.
_WIRE_DEADLINE_SECONDS = 10.0

_SUMMARY_PATCH_COMMAND = (
    "import sys; sys.stdout.write('--- /dev/null\\n"
    "+++ b/summary.txt\\n"
    "@@ -0,0 +1 @@\\n"
    "+notes: three items\\n"
    "')"
)


class ScriptedModel:
    """A deterministic ``ModelLike`` — the integration suite's shape."""

    def __init__(self) -> None:
        self.calls = 0

    async def complete_structured(
        self, prompt: str, schema: dict[str, Any], **kw: Any
    ) -> dict[str, Any]:
        self.calls += 1
        props = schema.get("properties", {})
        if "execution_steps" in props:
            return {
                "execution_steps": [
                    {
                        "index": 0,
                        "action": "write the summary file",
                        "agent": "worker",
                        "mutates": True,
                        "command": ["python3", "-c", _SUMMARY_PATCH_COMMAND],
                    }
                ],
                "step_requirements": {},
            }
        if "verdict" in props:
            return {"verdict": "PASS", "findings": []}
        if "sub_requests" in props:
            return {"modality": "STANDARD", "sub_requests": [prompt], "candidate_agents": []}
        return {}


class OtlpHttpCollector:
    """An in-process OTLP/HTTP receiver: the honest wire for this proof.

    A threading stdlib server on an ephemeral loopback port — a real
    socket, a real POST, a real 200 — answering at ``/v1/traces``, the
    path the OTLP/HTTP trace exporter posts to. The bodies are decoded
    with the protobuf definitions the exporter itself serialises with, so
    a green assertion means what a collector would have received.
    """

    def __init__(self) -> None:
        self._posts: list[tuple[str, bytes]] = []
        posts = self._posts

        class _Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", 0))
                posts.append((self.path, self.rfile.read(length)))
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_args: object) -> None:
                pass  # the receiver is infrastructure, not test output

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    @property
    def endpoint(self) -> str:
        """The OTLP/HTTP trace endpoint: base URL plus the signal path."""
        return f"http://127.0.0.1:{self._server.server_address[1]}/v1/traces"

    def decoded_spans(self) -> list[dict[str, Any]]:
        """Every span received so far, as a collector would read it."""
        from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
            ExportTraceServiceRequest,
        )

        spans: list[dict[str, Any]] = []
        for _path, body in list(self._posts):
            request = ExportTraceServiceRequest.FromString(body)
            for resource_spans in request.resource_spans:
                resource = {
                    kv.key: kv.value.string_value for kv in resource_spans.resource.attributes
                }
                for scope_spans in resource_spans.scope_spans:
                    for span in scope_spans.spans:
                        spans.append(
                            {
                                "name": span.name,
                                "trace_id": bytes(span.trace_id),
                                "span_id": bytes(span.span_id),
                                "parent_span_id": bytes(span.parent_span_id),
                                "attributes": {
                                    kv.key: kv.value.string_value for kv in span.attributes
                                },
                                "status_code": span.status.code,
                                "resource": resource,
                            }
                        )
        return spans

    def wait_for_spans(
        self, names: set[str], *, seconds: float = _WIRE_DEADLINE_SECONDS
    ) -> list[dict[str, Any]]:
        """Poll until every named span has arrived (or the deadline does)."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            spans = self.decoded_spans()
            if names <= {span["name"] for span in spans}:
                return spans
            time.sleep(0.05)
        # The deadline, not a silent empty: the caller's next assertion
        # fails against what actually arrived.
        return self.decoded_spans()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
async def bridged_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[Runtime, OtlpHttpCollector]]:
    """A real Runtime whose tracer is bridged to a real in-process collector."""
    monkeypatch.setenv("OTEL_BSP_SCHEDULE_DELAY", _BSP_SCHEDULE_DELAY_MS)
    collector = OtlpHttpCollector()

    home = tmp_path / "paa_home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    reset_settings_cache()

    settings = Settings(home=home)
    settings.policy.mode = PermissionMode.AUTO
    settings.sandbox.backend = "subprocess"
    settings.observability.otlp_endpoint = collector.endpoint
    settings.observability.service_name = "paa-wire-proof"
    rt = await Runtime.build(
        settings,
        model_adapter=ScriptedModel(),
        run_recovery=False,
        enable_optional_backends=False,
    )
    try:
        yield rt, collector
    finally:
        await rt.close()
        collector.close()
        reset_settings_cache()


class TestTheWireProof:
    """A run whose spans arrive at a collector, asserted against the ledger."""

    async def test_a_committed_runs_spans_arrive_with_the_correlation_identity(
        self, bridged_runtime: tuple[Runtime, OtlpHttpCollector]
    ) -> None:
        rt, collector = bridged_runtime
        cid = await rt.submit("summarise the notes")
        outcome = await rt.run(cid)

        # -- the ledger first: the run this proof is about really committed --
        assert outcome.phase is TaskPhase.COMMITTED
        chain = [e.event_type for e in await rt.ledger.read_correlation(cid)]
        assert chain[-1] is EventType.MUTATION_COMMITTED

        # -- the run row: the trace id the wire must carry ------------------
        rows = await rt.runs.query_runs(correlation_id=cid)
        assert len(rows) == 1
        row = rows[0]
        assert row.exit_code == 0

        # -- the wire: the spans arrived, with the identity they claim ------
        spans = collector.wait_for_spans({"task.run", "task.execute"})
        task_run = next(s for s in spans if s["name"] == "task.run")
        task_execute = next(s for s in spans if s["name"] == "task.execute")

        # The join, made across a real socket: the trace id in the run row
        # is the trace id the collector received.
        assert task_run["trace_id"] == uuid.UUID(row.trace_id).bytes
        assert task_run["attributes"]["correlation_id"] == str(cid)
        assert task_run["resource"]["service.name"] == "paa-wire-proof"

        # The tree survived the bridge: the drive is parented on the door,
        # on the same trace.
        assert task_execute["trace_id"] == task_run["trace_id"]
        assert task_execute["parent_span_id"] == task_run["span_id"]
        assert task_execute["attributes"]["correlation_id"] == str(cid)

        # The wire holds exactly the spans the ring holds for this trace —
        # every one arrived, and nothing arrived that the ring lacks.
        ring_ids = {bytes.fromhex(s.span_id) for s in rt.tracer.spans_for_trace(row.trace_id)}
        wire_ids = {s["span_id"] for s in spans if s["trace_id"] == task_run["trace_id"]}
        assert wire_ids == ring_ids

    async def test_a_failed_run_crosses_the_wire_as_an_error_span(
        self, bridged_runtime: tuple[Runtime, OtlpHttpCollector]
    ) -> None:
        """The error half, on the wire: a refused dispatch is a span-ERROR.

        The ledger's chain for this lineage never reaches a terminal
        event (the manager door refused the goal before the orchestrator
        drove anything); the span and the run row say the same thing, and
        the collector sees the ERROR status a collector reads as failure.
        """
        rt, collector = bridged_runtime
        cid = await rt.submit("not json at all", pipeline="builtin.manager")

        with pytest.raises(PaaError, match="must be the JSON decomposition"):
            await rt.run(cid)

        chain = [e.event_type for e in await rt.ledger.read_correlation(cid)]
        assert not any(event.value in {"MUTATION_COMMITTED"} for event in chain)

        rows = await rt.runs.query_runs(correlation_id=cid)
        assert len(rows) == 1
        assert rows[0].exit_code == 1

        spans = collector.wait_for_spans({"task.run"})
        task_run = next(
            s for s in spans if s["name"] == "task.run" and s["attributes"].get(
                "correlation_id"
            )
            == str(cid)
        )
        from opentelemetry.proto.trace.v1.trace_pb2 import Status as PbStatus

        assert task_run["status_code"] == PbStatus.STATUS_CODE_ERROR
        assert task_run["trace_id"] == uuid.UUID(rows[0].trace_id).bytes
