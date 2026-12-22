"""The ACP transcript digest — the whole observed stream, attested (C5).

The adapter keeps a bounded preview of the child's streamed text, but the
``transcript_digest`` attests every ``session/update`` params object the
adapter *observed* — hashed as ``canonical_json(params) + b"\\n"`` in arrival
order, before any shape filtering, so malformed frames the preview skips are
still attested and two different frame sequences yielding the same final text
still digest differently. The sink-level tests drive the collector directly
(len-tracking pins the O(1) memory story); the adapter-level tests drive the
protocol-level fake client from ``test_acp_adapter.py``'s harness.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from paa.acp.protocol import INVALID_PARAMS, AcpError
from paa.agents.acp_adapter import (
    _MAX_RESULT_CHARS,
    AcpSubagentAdapter,
    _text_collector,
    _TranscriptAttestation,
)
from paa.agents.dispatch import DispatchMandate, EnforcementObligations
from paa.agents.invocation import AdapterKind, InvocationContext, InvocationOutcome
from paa.agents.manifest import SubagentManifest
from paa.coder.permissions import ToolPermissionPolicy
from paa.ledger.events import canonical_json
from paa.ledger.store import LedgerStore
from paa.sandbox.base import IsolationLevel, Sandbox, SandboxResult, SandboxSpec

_WS = "workspace"


class SteppedClock:
    """A clock each call advances by one step — deterministic time, no sleeps."""

    def __init__(self, start: float = 0.0, step: float = 1.0) -> None:
        self.now = start
        self.step = step

    def __call__(self) -> float:
        value = self.now
        self.now += self.step
        return value


class _FakeAcpClient:
    """The AcpClient async surface, faked at the protocol level (compact)."""

    def __init__(
        self,
        *,
        updates: tuple[dict[str, Any], ...] = (),
        error_at: str | None = None,
        error: Exception | None = None,
    ) -> None:
        self.updates = updates
        self.error_at = error_at
        self.error = error

    async def start(self, sandbox: Sandbox, **kwargs: Any) -> None:
        if self.error_at == "start":
            assert self.error is not None
            raise self.error

    async def initialize(self, *, timeout_seconds: float = 10.0) -> dict[str, Any]:
        if self.error_at == "initialize":
            assert self.error is not None
            raise self.error
        return {}

    async def new_session(self, *, timeout_seconds: float = 10.0) -> str:
        return "session-1"

    async def prompt(
        self,
        session_id: str,
        text: str,
        *,
        on_update: Any = None,
        timeout_seconds: float = 60.0,
    ) -> str:
        for update in self.updates:
            if on_update is not None:
                await on_update(update)
        if self.error_at == "prompt":
            assert self.error is not None
            raise self.error
        return "end_turn"

    async def cancel(self, session_id: str) -> None:
        return None

    async def close(self) -> Any:
        return None


class _BudgetBurner(_FakeAcpClient):
    """Streams its updates, then burns the wall clock and raises the nested
    timeout — the adapter's own budget check maps that to TIMEOUT, so the
    result carries the digest of the frames the dying turn already streamed."""

    def __init__(self, clock: SteppedClock, updates: tuple[dict[str, Any], ...]) -> None:
        super().__init__(updates=updates)
        self._clock = clock

    async def prompt(
        self,
        session_id: str,
        text: str,
        *,
        on_update: Any = None,
        timeout_seconds: float = 60.0,
    ) -> str:
        for update in self.updates:
            if on_update is not None:
                await on_update(update)
        for _ in range(60):
            self._clock()  # the wall clock is gone before the nested timeout fires
        raise TimeoutError("the child exceeded its wall clock")


class _NoSandbox(Sandbox):
    """A sandbox value the fake client never uses (no spawn happens)."""

    @property
    def name(self) -> str:
        return "fake"

    @property
    def isolation_level(self) -> IsolationLevel:
        return IsolationLevel.NONE

    async def run(self, spec: SandboxSpec) -> SandboxResult:
        raise AssertionError("never runs one-shot sandboxes")

    async def open(self, spec: SandboxSpec) -> Any:
        raise AssertionError("opens no duplex session itself")

    async def healthcheck(self) -> bool:
        return True


def _manifest() -> SubagentManifest:
    return SubagentManifest(
        id="acp-child",
        version="3",
        capabilities=frozenset({"refactor"}),
        harness_kind="acp",
        mediation_mode="mediated",
        evidence_tier="T2",
        resume="park",
        write_scope=frozenset({_WS}),
        env_allowlist=frozenset(),
        known_bypass_paths=frozenset(),
        expertise="labelled",
        binding_id="fake-alpha",
        wall_clock_limit_s=1800,
    )


def _ctx(tmp_path: Path) -> InvocationContext:
    from paa.core.types import PolicyProfile

    return InvocationContext(
        invocation_id="inv-1",
        correlation_id="corr-1",
        parent_task_id="parent-1",
        child_task_id="child-1",
        manifest=_manifest(),
        mandate=DispatchMandate(
            policy=PolicyProfile.WORKSPACE_WRITE,
            allowed_write_scope=frozenset({_WS}),
            budget_remaining=5,
            resume_policy="park",
        ),
        obligations=EnforcementObligations(
            wall_clock_limit_s=14,
            wall_clock_enforced_by="paa",
            spend_cap=None,
            spend_enforced_by="paa",
        ),
        adapter_kind=AdapterKind.ACP,
        task_prompt="do the bounded thing",
        timeout_s=14,
        env_release={},
        task_context=str(tmp_path),
    )


def _adapter(
    client: _FakeAcpClient, ledger: LedgerStore, clock: SteppedClock | None = None
) -> AcpSubagentAdapter:
    def factory(command: tuple[str, ...]) -> _FakeAcpClient:
        return client

    return AcpSubagentAdapter(
        sandbox=_NoSandbox(),
        policy=ToolPermissionPolicy(),
        ledger=ledger,
        client_factory=factory,
        clock=clock or SteppedClock(step=1.0),
    )


def _expected_digest(frames: tuple[dict[str, Any], ...]) -> str:
    hasher = hashlib.sha256()
    for frame in frames:
        hasher.update(canonical_json(frame).encode("utf-8") + b"\n")
    return hasher.hexdigest()


def _text_frame(text: str) -> dict[str, Any]:
    return {"update": {"content": {"type": "text", "text": text}}}


class TestTheDigestSeesTheWholeStream:
    async def test_two_sequences_with_the_same_final_text_digest_differently(
        self, tmp_path, ledger
    ) -> None:
        # The preview story cannot tell these apart: both keep "ab". The
        # digest can — one frame "ab" vs two frames "a","b" — and that is
        # the asymmetry Option A exists to close (fails while the digest is
        # hard-None: both digests are None and equal).
        one_frame = await _adapter(
            _FakeAcpClient(updates=(_text_frame("ab"),)), ledger
        ).invoke(_ctx(tmp_path))
        two_frames = await _adapter(
            _FakeAcpClient(updates=(_text_frame("a"), _text_frame("b"))), ledger
        ).invoke(_ctx(tmp_path))

        assert one_frame.result_text == two_frames.result_text == "ab"
        assert one_frame.transcript_digest != two_frames.transcript_digest
        assert one_frame.transcript_digest == _expected_digest((_text_frame("ab"),))
        assert two_frames.transcript_digest == _expected_digest(
            (_text_frame("a"), _text_frame("b"))
        )

    async def test_zero_frames_is_honest_none(self, tmp_path, ledger) -> None:
        result = await _adapter(_FakeAcpClient(), ledger).invoke(_ctx(tmp_path))

        assert result.outcome is InvocationOutcome.COMPLETED
        assert result.transcript_digest is None  # nothing observed, nothing attested

    async def test_an_identical_replayed_sequence_digests_identically(
        self, tmp_path, ledger
    ) -> None:
        frames = (_text_frame("a"), {"junk": True}, _text_frame("b"))
        first = await _adapter(_FakeAcpClient(updates=frames), ledger).invoke(
            _ctx(tmp_path)
        )
        second = await _adapter(_FakeAcpClient(updates=frames), ledger).invoke(
            _ctx(tmp_path)
        )

        assert first.transcript_digest == second.transcript_digest
        assert first.transcript_digest == _expected_digest(frames)

    async def test_arrival_order_changes_the_digest(self, tmp_path, ledger) -> None:
        forward = (_text_frame("a"), _text_frame("b"))
        backward = (_text_frame("b"), _text_frame("a"))
        result = await _adapter(_FakeAcpClient(updates=forward), ledger).invoke(
            _ctx(tmp_path)
        )

        assert result.transcript_digest == _expected_digest(forward)
        assert result.transcript_digest != _expected_digest(backward)

    async def test_the_digest_reaches_the_invocation_result(self, tmp_path, ledger) -> None:
        frames = (_text_frame("done"),)
        result = await _adapter(_FakeAcpClient(updates=frames), ledger).invoke(
            _ctx(tmp_path)
        )

        # The two digests attest different things: result_digest over the
        # 4000-char kept preview, transcript_digest over the observed stream.
        assert result.transcript_digest == _expected_digest(frames)
        assert result.transcript_digest != result.result_digest


class TestFramesOnDyingTurns:
    async def test_a_timeout_carries_the_digest_of_the_frames_observed(
        self, tmp_path, ledger
    ) -> None:
        frames = (_text_frame("partial"),)
        clock = SteppedClock(step=1.0)
        client = _BudgetBurner(clock, frames)
        result = await _adapter(client, ledger, clock=clock).invoke(_ctx(tmp_path))

        assert result.outcome is InvocationOutcome.TIMEOUT
        assert result.transcript_digest == _expected_digest(frames)

    async def test_a_lost_pipe_after_frames_carries_the_digest(
        self, tmp_path, ledger
    ) -> None:
        frames = (_text_frame("half"), {"update": "not a dict"})
        client = _FakeAcpClient(
            updates=frames, error_at="prompt", error=ConnectionError("stream closed")
        )
        result = await _adapter(client, ledger).invoke(_ctx(tmp_path))

        assert result.outcome is InvocationOutcome.OUTCOME_UNKNOWN
        assert result.transcript_digest == _expected_digest(frames)

    async def test_an_agent_error_after_frames_carries_the_digest(
        self, tmp_path, ledger
    ) -> None:
        frames = (_text_frame("half"),)
        client = _FakeAcpClient(
            updates=frames,
            error_at="prompt",
            error=AcpError(INVALID_PARAMS, "agent error"),
        )
        result = await _adapter(client, ledger).invoke(_ctx(tmp_path))

        assert result.outcome is InvocationOutcome.FAILED
        assert result.transcript_digest == _expected_digest(frames)


class TestTheSinkIsBounded:
    async def test_ten_thousand_tiny_updates_keep_memory_flat(self) -> None:
        # Len-tracking, not a memory probe: the preview's parts list may
        # only grow with KEPT text (bounded by the 4000-char cap), never
        # with the frame count — the hasher folds each frame and keeps
        # nothing, so 10k frames grow nothing but the digest.
        parts: list[str] = []
        transcript = _TranscriptAttestation()
        sink = _text_collector(parts, transcript)
        for _ in range(10_000):
            await sink(_text_frame("x"))

        assert len(parts) <= _MAX_RESULT_CHARS
        assert len("".join(parts)) <= _MAX_RESULT_CHARS
        assert transcript.digest is not None

    async def test_malformed_frames_are_hashed_but_not_kept(self) -> None:
        parts: list[str] = []
        transcript = _TranscriptAttestation()
        sink = _text_collector(parts, transcript)
        malformed = [
            {"sessionId": "s", "junk": 1},
            {"update": "not-a-dict"},
            {"update": {"content": "not-a-dict"}},
            {"update": {"content": {"text": 3}}},
        ]
        for frame in malformed:
            await sink(frame)
        await sink(_text_frame("kept"))

        assert parts == ["kept"]  # the preview skipped every malformed frame
        assert transcript.digest == _expected_digest((*malformed, _text_frame("kept")))

    async def test_a_non_json_native_frame_folds_deterministically(self) -> None:
        # Not reachable from the wire (params are JSON-decoded), but a caller
        # handing the sink a Python object must not raise into the mediation
        # nor hash non-deterministic bytes: the frame is counted and its
        # container's type named — twice, identically.
        parts: list[str] = []
        transcript = _TranscriptAttestation()
        sink = _text_collector(parts, transcript)
        await sink({"unserializable": object()})  # type: ignore[dict-item]

        assert transcript.digest is not None
        first = transcript.digest
        transcript2 = _TranscriptAttestation()
        sink2 = _text_collector([], transcript2)
        await sink2({"unserializable": object()})  # type: ignore[dict-item]
        assert first == transcript2.digest


class TestThePreviewCap:
    async def test_ten_thousand_frames_through_the_adapter_cap_the_preview(
        self, tmp_path, ledger
    ) -> None:
        updates = tuple(_text_frame("x") for _ in range(10_000))
        result = await _adapter(_FakeAcpClient(updates=updates), ledger).invoke(
            _ctx(tmp_path)
        )

        assert len(result.result_text) == _MAX_RESULT_CHARS  # the 4000-char cap
        assert result.result_digest == hashlib.sha256(
            result.result_text.encode("utf-8")
        ).hexdigest()
        assert result.transcript_digest == _expected_digest(updates)

    async def test_the_digest_is_not_the_preview(self, tmp_path, ledger) -> None:
        # result_digest attests the bounded preview; transcript_digest
        # attests the observed stream — different artifacts, different bytes.
        updates = tuple(_text_frame("x") for _ in range(5_000))
        result = await _adapter(_FakeAcpClient(updates=updates), ledger).invoke(
            _ctx(tmp_path)
        )

        assert result.result_digest is not None
        assert result.transcript_digest is not None
        assert result.result_digest != result.transcript_digest
