"""The RPC pipeline host — the ``paa-pipeline/1`` wire, pinned (W9-C9.3 / P3).

The tests drive a **real child** written **with the child SDK**
(:mod:`paa_pipeline` — the fixture script below imports it and nothing
from ``paa``, which is the SDK's own boundary) through a real
:class:`~paa.sandbox.subprocess_backend.SubprocessSandbox` over a real
ledger — the same shape ``tests/pipelines/test_sandboxed.py`` pinned for
the installed adapter, because the property under test is a wire contract
and a wire contract is only real between two processes.

What is pinned, per the spec's own anchors (§5):

* the happy path — ``pipeline.initialize`` (pinned protocol string,
  granted *names*, limits, resume facts) → ``pipeline.run`` → the child's
  capability calls journalled ``PIPELINE_CALL_*`` in arrival order with
  the transport's ``seq``/``token`` params stripped before the
  fingerprint (a fingerprint that included the token would differ
  run-to-run and ride the ledger, both forbidden) → the final result
  folded under the sandboxed adapter's own bounds and the driver's
  ``PIPELINE_RUN_*`` rows landing around it exactly as they do for every
  other runner;
* cancel within the grace period — ``pipeline.cancel`` lands, the SDK
  cancels the pipeline coroutine, ``pipeline.run`` answers ``-32005``
  and the run resolves :class:`PipelineCancelledError`;
* an ungranted capability is refused ``-32006`` **and the host never
  minted that token**: the child's ``PAA_PIPELINE_TOKENS`` env held no
  ``think`` entry, which is the out-of-band delivery rule making the
  absent-token and forged-token cases one refusal;
* the child's stderr is captured for the transcript and never journalled;
* determinism — two runs of the same child against the same facade shape
  make the identical call sequence (seq, method, fingerprint) and the
  identical recorded results, which is the population replay's divergence
  check feeds on;
* the version pins — the SDK re-states ``paa-pipeline/1`` and the token
  channel *because* it must not import them, so this test holds the two
  copies equal; and the host refuses a declared runtime range that
  excludes the facade version **before any child is launched**.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

import paa_pipeline
from paa.core.errors import SandboxError
from paa.core.types import EventType
from paa.ledger.store import LedgerStore
from paa.pipelines.base import (
    FACADE_RUNTIME_VERSION,
    PIPELINE_PROTOCOL,
    Capability,
    CapabilitySet,
    PipelineArtifact,
    PipelineCancelledError,
    PipelineResult,
    PipelineStatus,
)
from paa.pipelines.journal import CallJournal, CallOutcome, fingerprint, read_call_journal
from paa.pipelines.rpc_host import (
    _WIRE_METHODS,
    BEARER_ENV,
    TOKENS_ENV,
    RpcPipelineError,
    RpcPipelineHost,
    _fold_run_result,
    _range_satisfied,
)
from paa.pipelines.slots import PipelineDeclaration
from paa.sandbox.base import (
    IsolationLevel,
    Sandbox,
    SandboxResult,
    SandboxSession,
    SandboxSpec,
)
from paa.sandbox.subprocess_backend import SubprocessSandbox, SubprocessSandboxSession

#: The SDK's own root, handed to the fixture child the way
#: ``tests/acp/serve_child.py`` bootstraps ``src/``: the sandbox's env
#: allowlist does not carry the parent's PYTHONPATH, so the child puts the
#: tree on its own path before importing the SDK.
_SDK_ROOT = Path(paa_pipeline.__file__).resolve().parents[1]

#: The fixture child's declared identity — the initialize handshake
#: refuses a child that answers anything else.
_CHILD_NAME = "fixture.rpc"
_CHILD_VERSION = "1.0.0"

#: The P3.4 language proof's child: the repository's own example, driven
#: like any other child. POSIX shell, no SDK, no imports — see the honest
#: header in the script itself for the fixed-shape boundary it states.
_SHELL_PROOF = (
    Path(__file__).resolve().parents[2] / "examples" / "shell-pipeline" / "pipeline.sh"
)
_SHELL_NAME = "shell.demo"
_SHELL_VERSION = "0.1.0"

#: One script, three modes: the run's ``params`` pick the behaviour, the
#: way a real pipeline's typed params would. ``happy`` is the full
#: conversation (heartbeat, both determinism aids, one token-carrying
#: capability call, the §3.2 ``use_skill`` exception, one memory write, a
#: stderr line, artifacts in the final result); ``sleep`` parks inside
#: ``pipeline.run`` so a cancel lands mid-flight; ``ungranted`` calls a
#: capability the run was not granted and reports the refusal.
_CHILD = '''\
"""The fixture pipeline child: the SDK's serve loop, nothing from paa."""
from __future__ import annotations

import asyncio
import json
import os
import sys

sys.path.insert(0, "__SRC__")

from paa_pipeline import PipelineCtx, RpcError, serve


async def pipeline(ctx: PipelineCtx):
    mode = ctx.params.get("mode", "happy")
    if mode == "happy":
        await ctx.progress("working")
        now = await ctx.now()
        rng = await ctx.random()
        thought = await ctx.think("what shall we do?", role="worker")
        skill = await ctx.use_skill("greet", {"who": "world"})
        await ctx.remember({"fact": "the fixture ran"})
        print("child stderr: happy path", file=sys.stderr)
        return {
            "status": "completed",
            "summary": "thought: " + str(thought["answer"]),
            "metrics": {
                "now": now,
                "random": rng,
                "skill": skill,
                "recorded_calls": ctx.recorded_calls,
            },
            "artifacts": [{"kind": "report", "sha256": "deadbeef"}],
        }
    if mode == "sleep":
        await ctx.progress("working")
        await asyncio.sleep(30)
        return {"status": "completed", "summary": "slept"}
    if mode == "big_result":
        # A legitimate-shaped answer whose single frame is past the
        # transport's ceiling — the metrics blob rides the wire verbatim
        # (the SDK caps the summary; metrics it does not). The run's
        # verdict is the oversized frame, not a misleading "child exited".
        return {
            "status": "completed",
            "summary": "big",
            "metrics": {"blob": "x" * (2 * 1024 * 1024)},
        }
    if mode == "ungranted":
        try:
            await ctx.think("no token for this")
        except RpcError as exc:
            tokens = json.loads(os.environ.get("__TOKENS_ENV__", "{}"))
            return {
                "status": "completed",
                "summary": "refused",
                "metrics": {
                    "refusal_code": exc.code,
                    "think_token_issued": "think" in tokens,
                },
            }
        return {"status": "failed", "summary": "the call was not refused"}
    if mode == "declare":
        reply = await ctx.declare_effects(
            [{"path": "made/by-child.txt", "action": "created"}]
        )
        return {
            "status": "completed",
            "summary": "declared",
            "metrics": {"declared": reply["declared"], "kind": reply["kind"]},
        }
    if mode == "declare_then_fail":
        # R-W1-101's wire twin: the child performs its mutation, declares
        # it through the journalled method, and THEN fails the run. The
        # declare call's row is independent of the run verdict — the
        # mutations are real, so the effect stands for rollback.
        with open("leaked.txt", "w", encoding="utf-8") as fh:
            fh.write("leaked bytes")
        await ctx.declare_effects([{"path": "leaked.txt", "action": "created"}])
        return {"status": "failed", "summary": "died after declaring"}
    if mode == "declare_pipelined":
        kinds = []
        for name in ("a.txt", "b.txt", "c.txt"):
            reply = await ctx.declare_effects([{"path": name, "action": "created"}])
            kinds.append(reply["kind"])
        return {
            "status": "completed",
            "summary": "declared three",
            "metrics": {"declared": len(kinds)},
        }
    if mode == "declare_escape":
        try:
            await ctx.declare_effects([{"path": "../outside.txt", "action": "created"}])
        except RpcError as exc:
            return {
                "status": "completed",
                "summary": "refused",
                "metrics": {
                    "code": exc.code,
                    "named_jail": "escapes the workspace jail" in exc.message,
                },
            }
        return {"status": "failed", "summary": "the declare was not refused"}
    if mode == "declare_two":
        try:
            await ctx.declare_effects(
                [
                    {"path": "a.txt", "action": "created"},
                    {"path": "b.txt", "action": "created"},
                ]
            )
        except RpcError as exc:
            return {
                "status": "completed",
                "summary": "refused",
                "metrics": {
                    "code": exc.code,
                    "one_per_call": "one declared effect per declare call" in exc.message,
                },
            }
        return {"status": "failed", "summary": "the declare was not refused"}
    if mode == "declare_big":
        try:
            await ctx.declare_effects(
                [{"path": f"f{i}.txt", "action": "created"} for i in range(65)]
            )
        except RpcError as exc:
            return {
                "status": "completed",
                "summary": "refused",
                "metrics": {
                    "code": exc.code,
                    "bounded": "exceed the 64-entry bound" in exc.message,
                },
            }
        return {"status": "failed", "summary": "the declare was not refused"}
    if mode == "effects_in_reply":
        return {
            "status": "completed",
            "summary": "declared in the reply",
            "effects": [{"path": "x.txt", "action": "created"}],
        }
    return {"status": "failed", "summary": "unknown mode " + str(mode)}


async def main() -> None:
    await serve(pipeline, name="__NAME__", version="__VERSION__")


asyncio.run(main())
'''

#: The fixture child's §6.3 bearer — distinctive on purpose so the
#: never-in-the-journal/never-in-the-ledger assertions can grep for it.
_FIXTURE_BEARER = "fixture-run-bearer-0123456789abcdef"

#: The happy path's grant set: THINK, USE_SKILL and REMEMBER, so the run
#: exercises one token-carrying call per journaling rule (journalled,
#: the §3.2 exception, journalled) and nothing it was not granted.
_HAPPY_GRANTS = (Capability.THINK, Capability.USE_SKILL, Capability.REMEMBER)


def _child_script(root: Path) -> Path:
    """Write the fixture child and return its path (one per test run)."""
    script = root / f"rpc-child-{uuid.uuid4().hex[:6]}.py"
    script.write_text(
        _CHILD.replace("__SRC__", str(_SDK_ROOT))
        .replace("__TOKENS_ENV__", TOKENS_ENV)
        .replace("__NAME__", _CHILD_NAME)
        .replace("__VERSION__", _CHILD_VERSION),
        encoding="utf-8",
    )
    return script


#: A child that has not started serving when a cancel can land: the
#: handshake window, made deterministic — nothing reads the wire until
#: the sleep ends, so a cancel fired mid-window arrives before
#: ``pipeline.run`` was ever sent.
_LATE_CHILD = '''\
"""A fixture child that has not started serving when a cancel lands."""
from __future__ import annotations

import asyncio
import sys
import time

sys.path.insert(0, "__SRC__")

time.sleep(10)  # the handshake window: nothing is served until this ends

from paa_pipeline import PipelineCtx, serve


async def pipeline(ctx: PipelineCtx):
    return {"status": "completed", "summary": "late"}


asyncio.run(serve(pipeline, name="__NAME__", version="__VERSION__"))
'''


def _late_child_script(root: Path) -> Path:
    """Write the late-serving child and return its path."""
    script = root / f"rpc-child-late-{uuid.uuid4().hex[:6]}.py"
    script.write_text(
        _LATE_CHILD.replace("__SRC__", str(_SDK_ROOT))
        .replace("__NAME__", _CHILD_NAME)
        .replace("__VERSION__", _CHILD_VERSION),
        encoding="utf-8",
    )
    return script


def _declaration(requires_runtime: str = ">=4.1,<5") -> PipelineDeclaration:
    """The fixture child's declaration, as a registry row would carry it."""
    return PipelineDeclaration(
        name=_CHILD_NAME,
        version=_CHILD_VERSION,
        requires_runtime=requires_runtime,
        description="the RPC wire fixture child",
        trust="installed",
        resume="journal",
        evidence_tier="unrated",
    )


class _DeterministicFacade:
    """The wire-shaped facade double: fixed answers, heartbeats recorded.

    Every answer is a constant (the clock is a fixed datetime, the
    entropy a fixed float) because the facade is the run's source of both
    — a real facade reads the recorded journal on resume — and the
    determinism test's double-run equality is only meaningful against a
    facade that does not invent new answers between runs.
    """

    def __init__(self) -> None:
        self.progresses: list[str] = []

    async def think(
        self,
        prompt: str,
        *,
        schema: dict[str, Any] | None = None,
        role: str = "worker",
        budget: int | None = None,
    ) -> dict[str, Any]:
        return {"answer": "consider: " + prompt, "role": role}

    async def use_skill(self, name: str, args: dict[str, Any]) -> str:
        return "skill-ok"

    async def recall(self, query: str, *, k: int = 10) -> list[dict[str, Any]]:
        return [{"query": query, "k": k}]

    async def remember(self, fact: dict[str, Any]) -> None:
        return None

    async def submit_plan(self, steps: list[dict[str, Any]]) -> None:
        return None

    async def commit(self, *, steps_completed: int, tokens_consumed: int) -> None:
        return None

    async def sub_run(self, name: str, task_input: dict[str, Any]) -> PipelineResult:
        return PipelineResult(
            status=PipelineStatus.COMPLETED, summary="sub: " + name
        )

    async def now(self) -> datetime:
        return datetime(2026, 1, 1, 12, 0, 0)

    async def random(self) -> float:
        return 0.5

    async def progress(self, status: str) -> None:
        self.progresses.append(status)


class _CountingSandbox(SubprocessSandbox):
    """A subprocess sandbox that counts opens — the refusal-before-launch pin."""

    def __init__(self) -> None:
        super().__init__()
        self.opens = 0

    async def open(self, spec: SandboxSpec) -> SubprocessSandboxSession:
        self.opens += 1
        return await super().open(spec)


def _build(
    ledger: LedgerStore,
    script: Path,
    workspace: Path,
    capabilities: tuple[Capability, ...],
    *,
    declaration: PipelineDeclaration | None = None,
    sandbox: Sandbox | None = None,
    run_bearer: str | None = _FIXTURE_BEARER,
) -> tuple[RpcPipelineHost, _DeterministicFacade]:
    """One wired host: real sandbox, real journal, deterministic facade.

    ``run_bearer`` is the §6.3 launch fact the integration's mint hands
    the host; the default is the fixture bearer so the real SDK child's
    initialize handshake completes — a host that mints no bearer would be
    refused closed at the handshake, which is exactly the child-side
    fail-closed test below.
    """
    run_id = uuid.uuid4()
    facade = _DeterministicFacade()
    host = RpcPipelineHost(
        sandbox=sandbox if sandbox is not None else SubprocessSandbox(),
        journal=CallJournal(ledger, run_id),
        facade=facade,
        grants=CapabilitySet(run_id, capabilities),
        declaration=declaration if declaration is not None else _declaration(),
        command=(sys.executable, str(script)),
        workspace=workspace,
        run_bearer=run_bearer,
    )
    return host, facade


class TestProtocolPins:
    """The two copies of the frozen vocabulary, held equal by test."""

    def test_the_sdk_restates_the_frozen_protocol_and_token_channel(self) -> None:
        """The SDK cannot import these; the test is what keeps them one."""
        assert paa_pipeline.PROTOCOL_VERSION == PIPELINE_PROTOCOL
        assert paa_pipeline.TOKENS_ENV == TOKENS_ENV
        assert paa_pipeline.BEARER_ENV == BEARER_ENV

    def test_the_wire_fold_refuses_the_host_only_status(self) -> None:
        """The frozen three stay the wire's vocabulary, enum or no enum.

        ``not_implemented`` resolves — the enum knows it (#106) — but the
        fold accepts only the frozen three, so a child reaching for a
        host-minted word folds to FAILED with the closed vocabulary named,
        while a reply carrying any of the three still resolves to itself.
        The enum grew a fourth member; the wire did not.
        """
        refused = _fold_run_result({"status": "not_implemented", "summary": "x"})
        assert refused.status is PipelineStatus.FAILED
        assert "host-only" in refused.summary
        assert "frozen three" in refused.summary
        for word in ("completed", "failed", "needs_human"):
            folded = _fold_run_result({"status": word, "summary": "s"})
            assert folded.status.value == word

    async def test_a_range_excluding_the_facade_version_is_refused_before_launch(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """The spec's rule: refuse at run time, before any child is launched."""
        script = _child_script(tmp_path)
        sandbox = _CountingSandbox()
        host, _ = _build(
            ledger,
            script,
            tmp_path,
            (Capability.THINK,),
            declaration=_declaration(">=5,<6"),
            sandbox=sandbox,
        )
        with pytest.raises(RpcPipelineError, match="excludes this facade version"):
            await host.run("go")
        assert sandbox.opens == 0  # no child was ever spawned to be refused

    def test_a_padded_range_reads_like_the_install_and_publish_doors(self) -> None:
        """A bound of ``4.1`` means ``4.1.*`` at every door of the platform.

        The manifest parser accepts ``>=4.1.0`` and the install/publish
        comparison pads both sides; the run door pads too, so the same
        declared range cannot be installable on one door and unlaunchable
        on the other.
        """
        assert _range_satisfied(">=4.1.0,<5", FACADE_RUNTIME_VERSION)
        assert _range_satisfied("==4.1.0", FACADE_RUNTIME_VERSION)
        assert _range_satisfied(">=4.1,<5", FACADE_RUNTIME_VERSION)
        assert _range_satisfied(">=4.1.1", FACADE_RUNTIME_VERSION) is False
        assert _range_satisfied(">=5,<6", FACADE_RUNTIME_VERSION) is False
        assert _range_satisfied("garbage", FACADE_RUNTIME_VERSION) is False


class TestHappyPath:
    """initialize → run → calls journalled → final result folded and journalled."""

    async def test_the_conversation_journals_as_the_pipeline_vocabulary(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        script = _child_script(tmp_path)
        host, facade = _build(ledger, script, tmp_path, _HAPPY_GRANTS)
        journal = host.journal
        run_id = journal.run_id
        await journal.run_started(_CHILD_NAME, _CHILD_VERSION, run_kind="rpc")
        result = await host.run("say hello")
        await journal.run_completed(result.status.value, metrics=dict(result.metrics))

        assert result.status is PipelineStatus.COMPLETED
        assert result.summary == "thought: consider: what shall we do?"
        assert result.metrics == {
            "now": "2026-01-01T12:00:00",
            "random": 0.5,
            "skill": "skill-ok",
            "recorded_calls": 0,
        }
        assert result.artifacts == [PipelineArtifact(kind="report", sha256="deadbeef")]
        assert host.child_name == _CHILD_NAME
        assert host.child_version == _CHILD_VERSION
        assert facade.progresses == ["working"]

        records = await read_call_journal(ledger, run_id)
        # use_skill is the spec §3.2 exception: served through the facade,
        # journalled by the facade implementation's TOOL_CALL_* vocabulary
        # rather than the transport's — so seq 4 exists on the wire and not
        # in these rows. progress never appears: it carries no seq.
        assert [(r.seq, r.method) for r in records] == [
            (1, "now"),
            (2, "random"),
            (3, "think"),
            (5, "remember"),
        ]
        assert all(r.outcome is CallOutcome.COMPLETED for r in records)
        think = records[2]
        # The fingerprint is over the call's own params — seq and token
        # were stripped before anything was journalled, so the digest a
        # replay compares against never depended on the run's secrets.
        assert think.fingerprint == fingerprint(
            "think", {"prompt": "what shall we do?", "role": "worker"}
        )
        assert think.result == {
            "answer": "consider: what shall we do?",
            "role": "worker",
        }

        events = await ledger.read_correlation(run_id)
        kinds = [event.event_type for event in events]
        assert EventType.PIPELINE_RUN_STARTED in kinds
        assert EventType.PIPELINE_CALL_PROPOSED in kinds
        assert EventType.PIPELINE_CALL_COMPLETED in kinds
        assert EventType.PIPELINE_RUN_COMPLETED in kinds


class TestCancelWithinGrace:
    """``pipeline.cancel`` → the SDK stops itself → the run resolves cancelled."""

    async def test_cancel_lands_mid_run_and_resolves_the_run_cancelled(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        script = _child_script(tmp_path)
        host, facade = _build(ledger, script, tmp_path, (Capability.THINK,))
        task = asyncio.create_task(host.run("slow goal", params={"mode": "sleep"}))
        # Aim at a run that is visibly mid-flight: the heartbeat is the
        # child's first act inside pipeline.run, so its arrival on the
        # facade proves the run request is live.
        for _ in range(400):  # a 20 s ceiling; the child needs well under 2 s
            if facade.progresses:
                break
            await asyncio.sleep(0.05)
        assert facade.progresses == ["working"]

        await host.cancel("test cancel")

        # The match pins the PATH: the SDK's -32005 reply ("stopped itself
        # within the grace period"), not the post-grace process-tree kill —
        # a regression that silently resolves via the 5 s kill path now
        # fails loudly instead of passing ~5 s slower.
        with pytest.raises(
            PipelineCancelledError, match="stopped itself within the grace period"
        ):
            await task


class TestFrameCeiling:
    """A single frame past the ceiling is a named verdict, not a death."""

    async def test_an_oversized_frame_names_itself_instead_of_child_exited(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """A legitimate >64 KiB answer cannot kill the run silently.

        The reassembly buffer's ceiling is explicit and well above any
        legitimate payload; a frame past it stops the transport with a
        refusal that names the frame, never the old blanket "the pipeline
        child exited before answering pipeline.run" for a child that is
        still alive.
        """
        from paa.pipelines.rpc_host import _MAX_FRAME_BYTES

        assert _MAX_FRAME_BYTES > 64 * 1024  # the default limit, restated
        script = _child_script(tmp_path)
        host, _ = _build(ledger, script, tmp_path, (Capability.THINK,))
        with pytest.raises(RpcPipelineError) as excinfo:
            await host.run("big", params={"mode": "big_result"})
        message = str(excinfo.value)
        assert "frame larger than" in message
        assert str(_MAX_FRAME_BYTES) in message
        assert "exited before answering" not in message


class TestCancelRaces:
    """cancel never unwinds instead of cancelling."""

    async def test_cancel_during_the_handshake_resolves_the_run_cancelled(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """A cancel that lands before ``pipeline.run`` is sent yields the
        documented cancelled verdict, never a raw ConnectionError from
        the handshake's dead stream."""
        script = _late_child_script(tmp_path)
        run_id = uuid.uuid4()
        host = RpcPipelineHost(
            sandbox=SubprocessSandbox(),
            journal=CallJournal(ledger, run_id),
            facade=_DeterministicFacade(),
            grants=CapabilitySet(run_id, (Capability.THINK,)),
            declaration=_declaration(),
            command=(sys.executable, str(script)),
            workspace=tmp_path,
            cancel_grace_s=0.5,
        )
        task = asyncio.create_task(host.run("go"))
        # The child has not started serving (it sleeps first): wait until
        # the launch happened and the initialize request is in flight.
        for _ in range(100):
            if host._session is not None and host._pending:
                break
            await asyncio.sleep(0.05)
        assert host._session is not None and host._pending

        await host.cancel("during handshake")

        with pytest.raises(PipelineCancelledError):
            await task

    async def test_a_run_future_that_resolves_with_an_error_mid_grace_does_not_unwind_cancel(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """A dead stream that lands during the grace window keeps its own
        verdict; cancel proceeds to its close instead of raising."""
        script = _child_script(tmp_path)
        host, _ = _build(ledger, script, tmp_path, (Capability.THINK,))
        loop = asyncio.get_running_loop()

        # Whitebox: no child is launched; the pieces cancel() touches are
        # stubbed, and the run future is resolved with an exception while
        # the grace wait is pending — the race the grace-wait used to
        # lose (it re-raised ConnectionError and skipped its own close).
        host._session = object()  # type: ignore[assignment]
        closed: list[bool] = []

        async def fake_request(
            method: str, params: Any, *, timeout_seconds: Any = None
        ) -> dict[str, Any]:
            return {"ok": True}

        async def fake_close() -> None:
            closed.append(True)
            return None

        host._request = fake_request  # type: ignore[method-assign]
        host._close = fake_close  # type: ignore[method-assign]
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        host._run_future = future

        async def die_soon() -> None:
            await asyncio.sleep(0.05)
            if not future.done():
                future.set_exception(ConnectionError("the child died mid-grace"))

        kicker = asyncio.create_task(die_soon())
        await host.cancel("mid-grace death")  # must not raise
        await kicker
        assert closed == [True]  # the tail's close still happened
        # The resolved future's own verdict stands; cancel did not overwrite it.
        assert isinstance(future.exception(), ConnectionError)


class TestUngrantedCapability:
    """-32006, and the token was never issued to begin with."""

    async def test_an_ungranted_call_is_refused_and_never_minted_a_token(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        script = _child_script(tmp_path)
        # recall granted, think not: the mint covers the granted set only,
        # so the child's env carries no think token to present or forge.
        host, _ = _build(ledger, script, tmp_path, (Capability.RECALL,))
        result = await host.run("no think for you", params={"mode": "ungranted"})

        assert result.status is PipelineStatus.COMPLETED  # the child folded the refusal
        assert result.metrics["refusal_code"] == -32006
        assert result.metrics["think_token_issued"] is False

        records = await read_call_journal(ledger, host.journal.run_id)
        think = [record for record in records if record.method == "think"]
        assert len(think) == 1
        assert think[0].outcome is CallOutcome.FAILED
        # The PROPOSED row landed before the grant check — a refused call
        # is still a call the record saw — and the failure names the rule.
        assert think[0].error == "capability is not granted to this run"


class TestStderrCapture:
    """The child's stderr reaches the transcript and never the ledger."""

    async def test_stderr_is_captured_and_never_journalled(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        script = _child_script(tmp_path)
        host, _ = _build(ledger, script, tmp_path, _HAPPY_GRANTS)
        result = await host.run("say hello")
        assert result.status is PipelineStatus.COMPLETED

        captured = host.child_stderr
        assert captured is not None
        assert "child stderr: happy path" in captured

        events = await ledger.read_correlation(host.journal.run_id)
        for event in events:
            assert "child stderr" not in json.dumps(event.payload, default=str)


class TestDeterminism:
    """Two runs, one call sequence — the population replay compares."""

    async def _drive(
        self, ledger: LedgerStore, script: Path, workspace: Path
    ) -> tuple[RpcPipelineHost, PipelineResult]:
        host, _ = _build(ledger, script, workspace, _HAPPY_GRANTS)
        result = await host.run("same goal")
        assert result.status is PipelineStatus.COMPLETED
        return host, result

    async def test_two_runs_make_the_identical_call_sequence(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        script = _child_script(tmp_path)
        first_host, first = await self._drive(ledger, script, tmp_path)
        second_host, second = await self._drive(ledger, script, tmp_path)

        assert second.summary == first.summary
        assert second.metrics == first.metrics
        assert second.artifacts == first.artifacts

        first_records = await read_call_journal(ledger, first_host.journal.run_id)
        second_records = await read_call_journal(ledger, second_host.journal.run_id)
        assert [(r.seq, r.method, r.fingerprint) for r in first_records] == [
            (r.seq, r.method, r.fingerprint) for r in second_records
        ]
        assert [r.result for r in first_records] == [r.result for r in second_records]


class TestShellLanguageProof:
    """P3.4: the protocol doc alone, spoken by POSIX shell with no SDK.

    The spec's own done-when for the language proof — "a 100-line
    TypeScript or shell pipeline with no PAA SDK, only the protocol doc" —
    read strictly: the child under test is the repository's example
    script, not a fixture written beside the test, so what is pinned is
    the artifact an author would actually copy. The skip guard is the
    spec's own "(skipped where the runtime is absent)": a Windows host
    with no bash cannot run the proof, and pretending otherwise would be
    the quietest way not to test it.
    """

    def _declaration(self) -> PipelineDeclaration:
        return PipelineDeclaration(
            name=_SHELL_NAME,
            version=_SHELL_VERSION,
            requires_runtime=">=4.1,<5",
            description="the P3.4 shell language proof",
            trust="installed",
            resume="journal",
            evidence_tier="unrated",
        )

    @pytest.mark.skipif(shutil.which("bash") is None, reason="no bash to drive")
    async def test_the_shell_child_completes_the_whole_conversation(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        bash = shutil.which("bash")
        assert bash is not None  # the skipif guard owns the None case
        run_id = uuid.uuid4()
        facade = _DeterministicFacade()
        host = RpcPipelineHost(
            sandbox=SubprocessSandbox(),
            journal=CallJournal(ledger, run_id),
            facade=facade,
            grants=CapabilitySet(run_id, (Capability.THINK,)),
            declaration=self._declaration(),
            command=(bash, str(_SHELL_PROOF)),
            workspace=tmp_path,
        )
        journal = host.journal
        await journal.run_started(_SHELL_NAME, _SHELL_VERSION, run_kind="rpc")
        result = await host.run("say it in shell")
        await journal.run_completed(result.status.value, metrics=dict(result.metrics))

        # The final result folds under the shared bounds like any child's:
        # the summary carries both halves the shell extracted itself — the
        # recorded clock it was served, and the think answer it received.
        assert result.status is PipelineStatus.COMPLETED
        assert result.summary == "now=2026-01-01T12:00:00 think=yes"
        assert result.metrics == {"ctx_calls": 2}
        assert result.artifacts == [PipelineArtifact(kind="shell-demo")]
        assert host.child_name == _SHELL_NAME
        assert host.child_version == _SHELL_VERSION

        captured = host.child_stderr
        assert captured is not None
        assert "protocol doc alone" in captured

        records = await read_call_journal(ledger, host.journal.run_id)
        assert [(r.seq, r.method) for r in records] == [(1, "now"), (2, "think")]
        assert all(r.outcome is CallOutcome.COMPLETED for r in records)
        # The determinism aid's served clock, and the think result — both
        # extracted by sed from the fixed shapes, both landed intact.
        assert records[0].result == "2026-01-01T12:00:00"
        assert records[1].result == {
            "answer": "consider: what shall we do?",
            "role": "worker",
        }
        # The think fingerprint is the same digest the SDK child's think
        # produces: transport-independent identity, shell or SDK.
        assert records[1].fingerprint == fingerprint(
            "think", {"prompt": "what shall we do?", "role": "worker"}
        )


class TestShellTokenForAnchorsTheKey:
    """#371: the proof's ``token_for()`` — the name must START a key.

    The script's own header honestly declares it handles fixed shapes,
    not general JSON; #371's complaint was that the sed behind
    ``token_for()`` left that boundary looser than declared — the key
    name was matched anywhere in the tokens object, so a longer key
    (an ``overthink`` offered where ``think`` was asked for) could
    satisfy the lookup by position instead of by boundary. The fix
    anchors the match: the quote that opens the name must follow ``{``
    or ``,`` (spaces tolerated for a producer that pretty-prints).

    What is pinned here is the wire-visible half: the script itself,
    driven unattended with the whole conversation pre-scripted on stdin
    (the frozen order the proof reads it in), must put the exact
    granted key's nonce — and nothing a longer key could offer — into
    the ``ctx.think`` request's token param. The host-delivered compact
    shape is already pinned above by ``TestShellLanguageProof`` over a
    real host; these cases cover the anchoring the host itself can
    never emit, because its grants are the frozen capability names and
    its serializer is pinned compact.
    """

    @pytest.mark.skipif(shutil.which("bash") is None, reason="no bash to drive")
    @pytest.mark.parametrize(
        ("tokens", "expected"),
        [
            # The frozen wire shape: compact, exactly as the host writes it.
            ('{"think":"deadbeef"}', "deadbeef"),
            # A producer that pretty-prints (spaces after ":") is still read.
            ('{"think": "deadbeef"}', "deadbeef"),
            # Spaces after "{" too — the anchor tolerates them, not requires them.
            ('{ "think": "deadbeef"}', "deadbeef"),
            # #371's named case: a longer key never satisfies the lookup.
            ('{"overthink":"zzz"}', ""),
            # A flat multi-key object yields the exact entry, whichever side.
            ('{"now":"clock","think":"deadbeef"}', "deadbeef"),
            # Nothing granted: nothing sent — the honest -32006 outcome upstream.
            ("", ""),
        ],
    )
    def test_the_think_request_carries_the_exact_keys_nonce(
        self, tokens: str, expected: str
    ) -> None:
        """One tokens env, one conversation, one ``ctx.think`` frame to inspect."""
        bash = shutil.which("bash")
        assert bash is not None  # the skipif guard owns the None case
        # The frozen conversation order the proof reads stdin in:
        # initialize, run, the ctx.now reply, the ctx.think reply,
        # shutdown — every line pre-scripted so the child runs to its
        # final result with no live host answering it.
        conversation = "\n".join(
            (
                '{"jsonrpc":"2.0","id":1,"method":"pipeline.initialize",'
                '"params":{"protocol":"paa-pipeline/1"}}',
                '{"jsonrpc":"2.0","id":2,"method":"pipeline.run","params":{}}',
                '{"jsonrpc":"2.0","id":0,"result":"2026-01-01T12:00:00"}',
                '{"jsonrpc":"2.0","id":1,"result":{"answer":"consider"}}',
                '{"jsonrpc":"2.0","id":3,"method":"pipeline.shutdown"}',
            )
        ) + "\n"
        outcome = subprocess.run(
            [bash, str(_SHELL_PROOF)],
            input=conversation,
            capture_output=True,
            text=True,
            timeout=30,
            env={**os.environ, TOKENS_ENV: tokens},
        )
        assert outcome.returncode == 0, outcome.stderr
        think = [
            line for line in outcome.stdout.splitlines() if '"method":"ctx.think"' in line
        ]
        # Exactly one think request, carrying exactly the queried key's entry.
        assert len(think) == 1
        token = re.search(r'"token":"([^"]*)"', think[0])
        assert token is not None
        assert token.group(1) == expected


# ---------------------------------------------------------------------------
# The declared-effects wire door: ctx.effects.declare (P-104, Option A)
# ---------------------------------------------------------------------------


class TestDeclaredEffectsWire:
    """The journalled declare call: own seq, host-minted effect, named refusals."""

    async def _drive_mode(
        self, tmp_path: Path, ledger: LedgerStore, mode: str
    ) -> tuple[PipelineResult, RpcPipelineHost, list[Any]]:
        script = _child_script(tmp_path)
        host, _ = _build(ledger, script, tmp_path, ())
        journal = host.journal
        run_id = journal.run_id
        await journal.run_started(_CHILD_NAME, _CHILD_VERSION, run_kind="rpc")
        result = await host.run("declare", params={"mode": mode})
        await journal.run_completed(result.status.value, metrics=dict(result.metrics))
        records = await read_call_journal(ledger, run_id)
        return result, host, records

    async def _payloads(self, ledger: LedgerStore, run_id: uuid.UUID) -> dict[int, dict[str, Any]]:
        rows: dict[int, dict[str, Any]] = {}
        for event in await ledger.read_correlation(run_id):
            if event.event_type.value == "PIPELINE_CALL_COMPLETED":
                rows[event.payload["seq"]] = dict(event.payload)
        return rows

    async def test_ctx_effects_declare_journals_its_own_call(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """The declare is a journalled call whose row carries the minted effect.

        The effect's owner is the declare call itself (the seq the child
        burned), so the owner-must-be-call invariant holds trivially — and
        the reply tells the child what was recorded, in bounded vocabulary.
        """
        result, host, records = await self._drive_mode(tmp_path, ledger, "declare")
        run_id = host.journal.run_id

        assert result.status is PipelineStatus.COMPLETED
        assert result.metrics == {"declared": 1, "kind": "file_write"}
        assert [(r.seq, r.method) for r in records] == [(1, "effects_declare")]
        assert records[0].outcome is CallOutcome.COMPLETED
        assert records[0].result == {"status": "completed", "declared": 1, "kind": "file_write"}
        rows = await self._payloads(ledger, run_id)
        effect = rows[1]["effect"]
        assert effect["kind"] == "file_write"
        # The owner's identity fields are the door's contract; the schema's
        # own additive optional owner fields (discriminator, null for a
        # pipeline owner) are pinned by the schema's tests, not this one.
        owner = dict(effect["owner"])
        owner.pop("discriminator", None)
        assert owner == {
            "lineage": str(run_id),
            "seq": 1,
            "event_type": "PIPELINE_CALL_COMPLETED",
        }
        assert effect["compensation"]["action"] == "remove"
        assert effect["compensation"]["path"] == "made/by-child.txt"

    async def test_pipelined_declares_serialize_in_seq_order(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """K declare calls: K rows, K deterministic ids, row order == seq order."""
        result, host, records = await self._drive_mode(
            tmp_path, ledger, "declare_pipelined"
        )
        run_id = host.journal.run_id
        assert result.status is PipelineStatus.COMPLETED
        assert result.metrics == {"declared": 3}
        assert [(r.seq, r.method) for r in records] == [
            (1, "effects_declare"),
            (2, "effects_declare"),
            (3, "effects_declare"),
        ]
        rows = await self._payloads(ledger, run_id)
        assert [rows[seq]["effect"]["owner"]["seq"] for seq in (1, 2, 3)] == [1, 2, 3]
        assert [rows[seq]["effect"]["compensation"]["path"] for seq in (1, 2, 3)] == [
            "a.txt",
            "b.txt",
            "c.txt",
        ]

    async def test_a_declared_effect_outside_the_jail_refuses_over_the_wire(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """`../outside` refuses: named error, FAILED row, zero effect rows."""
        result, host, records = await self._drive_mode(tmp_path, ledger, "declare_escape")
        run_id = host.journal.run_id

        # The child saw the named refusal over the wire (the frozen -32007
        # invalid-params code; no new wire code was minted for this door).
        assert result.status is PipelineStatus.COMPLETED
        assert result.metrics == {"code": -32007, "named_jail": True}
        assert [(r.seq, r.method) for r in records] == [(1, "effects_declare")]
        assert records[0].outcome is CallOutcome.FAILED
        assert "escapes the workspace jail" in (records[0].error or "")
        rows = await self._payloads(ledger, run_id)
        assert rows == {}  # zero COMPLETED rows: nothing rode the ledger
        for event in await ledger.read_correlation(run_id):
            assert "../outside.txt" not in json.dumps(dict(event.payload))

    async def test_a_two_entry_declare_refuses_the_whole_call(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """One effect per journalled call: a 2-entry declare refuses whole."""
        result, host, records = await self._drive_mode(tmp_path, ledger, "declare_two")
        assert result.metrics == {"code": -32007, "one_per_call": True}
        assert records[0].outcome is CallOutcome.FAILED
        assert "one declared effect per declare call" in (records[0].error or "")
        rows = await self._payloads(ledger, host.journal.run_id)
        assert rows == {}

    async def test_an_oversized_declare_is_bounded(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """The 64-entry bound refuses before any per-entry work."""
        result, _host, records = await self._drive_mode(tmp_path, ledger, "declare_big")
        assert result.metrics == {"code": -32007, "bounded": True}
        assert "exceed the 64-entry bound" in (records[0].error or "")

    async def test_a_reply_carrying_declared_effects_fails_the_run(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """The run reply stays effect-free — enforced, never silently folded.

        A child that declares in its final result instead of calling the
        journalled method gets a named refusal (the fold's silent drop was
        the bug this door exists to fix).
        """
        result, _host, records = await self._drive_mode(
            tmp_path, ledger, "effects_in_reply"
        )
        assert result.status is PipelineStatus.FAILED
        assert "ctx.effects.declare" in result.summary
        assert [(r.seq, r.method) for r in records] == []  # nothing journalled

    async def test_a_failed_child_that_declared_keeps_its_effect(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """R-W1-101's wire twin: the declare outlives the run's failure.

        The wire child performed its mutation, declared it through the
        journalled method, and THEN returned ``status: "failed"``. The
        declare call's row is its own call — it completed and carries the
        minted effect regardless of the run verdict, and the rollback
        reader's walk surfaces the compensable effect. A regression that
        gates the declare (or its settlement) on the run's status would
        silently drop the undo for exactly the runs that need it.
        """
        result, host, records = await self._drive_mode(
            tmp_path, ledger, "declare_then_fail"
        )
        run_id = host.journal.run_id

        assert result.status is PipelineStatus.FAILED
        # The declare call itself RESOLVED: one journalled row, COMPLETED,
        # carrying the effect the host minted.
        assert [(r.seq, r.method) for r in records] == [(1, "effects_declare")]
        assert records[0].outcome is CallOutcome.COMPLETED
        rows = await self._payloads(ledger, run_id)
        effect = rows[1]["effect"]
        assert effect["kind"] == "file_write"
        assert effect["compensation"]["path"] == "leaked.txt"
        from paa.effects.registry import EffectRegistry

        effects = await EffectRegistry(ledger).effects_for_scope(run_id)
        assert len(effects) == 1
        assert effects[0].spec.compensation is not None
        assert effects[0].spec.compensation.path == "leaked.txt"


# ---------------------------------------------------------------------------
# The child SDK's own fold: a success reply can never kill the run task
# ---------------------------------------------------------------------------


class _GatedReader(io.TextIOBase):
    """A stdin stand-in for driving :func:`paa_pipeline.serve` in-process.

    Feeds ``lines``, then holds EOF until the gate releases. The serve loop
    reads on an executor thread, so a blocking readline is safe; holding
    EOF until the run reply landed keeps the drive deterministic — EOF
    before the reply would cancel the run task in the loop's ``finally``
    and race the assertion.
    """

    def __init__(self, lines: list[str], gate: threading.Event) -> None:
        self._lines = list(lines)
        self._gate = gate

    def readable(self) -> bool:
        return True

    def readline(self) -> str:
        if self._lines:
            return self._lines.pop(0)
        self._gate.wait(timeout=10)
        return ""  # EOF, only once the run reply has been observed


class _WatchingWriter(io.StringIO):
    """A stdout stand-in that releases the gate when a run reply lands."""

    def __init__(self, gate: threading.Event, run_id: int) -> None:
        super().__init__()
        self._gate = gate
        self._run_id = run_id

    def write(self, s: str) -> int:
        try:
            message = json.loads(s)
        except json.JSONDecodeError:
            pass
        else:
            if isinstance(message, dict) and message.get("id") == self._run_id:
                self._gate.set()
        return super().write(s)


async def _drive_child(pipeline: Any) -> dict[str, Any]:
    """Initialize + run one in-process child, and return the run reply.

    The §6.3 bearer's env variable is set for the duration of the serve
    loop — the in-process stand-in for what ``_launch`` delivers to a real
    child — and restored afterwards so no test leaks the variable.
    """
    gate = threading.Event()
    saved = os.environ.get(paa_pipeline.BEARER_ENV)
    os.environ[paa_pipeline.BEARER_ENV] = _FIXTURE_BEARER
    try:
        stdin = _GatedReader(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 0,
                        "method": "pipeline.initialize",
                        "params": {
                            "protocol": paa_pipeline.PROTOCOL_VERSION,
                            "resume": {},
                        },
                    }
                )
                + "\n",
                json.dumps(
                    {"jsonrpc": "2.0", "id": 1, "method": "pipeline.run"}
                )
                + "\n",
            ],
            gate,
        )
        stdout = _WatchingWriter(gate, 1)
        await paa_pipeline.serve(
            pipeline, name="t", version="0", stdin=stdin, stdout=stdout
        )
    finally:
        if saved is None:
            os.environ.pop(paa_pipeline.BEARER_ENV, None)
        else:
            os.environ[paa_pipeline.BEARER_ENV] = saved
    replies = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
    run_reply = next(m for m in replies if m.get("id") == 1)
    assert "error" not in run_reply, run_reply
    return run_reply["result"]


class TestTheChildSideFold:
    """A result the wire cannot encode folds to a named failure, never a hang.

    The success reply used to sit outside the crash-fold ``try``: a metric
    ``json.dumps`` cannot encode (a ``datetime``, a ``Decimal``) — or a
    non-string ``status`` (``{"status": ["completed"]}`` raises
    ``TypeError: unhashable type`` against the status frozenset) — unwound
    out of the run task after the pipeline had already succeeded, no reply
    was ever sent for ``pipeline.run``, and the host hung until its wall
    clock folded the run into an infra/budget failure. The module's own
    contract is that a pipeline-authoring error folds to a ``failed`` final
    result so the host never has to guess.
    """

    async def test_a_non_encodable_metric_folds_to_a_named_failure(self) -> None:
        """The non-JSON metric is dropped at the fold, the run completes."""
        import datetime

        async def pipeline(ctx: paa_pipeline.PipelineCtx):
            return {
                "status": "completed",
                "summary": "junk",
                "metrics": {"at": datetime.datetime.now()},
            }

        result = await _drive_child(pipeline)
        assert result["status"] == "completed"
        assert result["metrics"] == {}  # the non-scalar metric was dropped

    async def test_a_non_string_status_folds_to_a_named_failure(self) -> None:
        async def pipeline(ctx: paa_pipeline.PipelineCtx):
            return {"status": ["completed"], "summary": "junk"}

        result = await _drive_child(pipeline)
        assert result["status"] == "failed"
        assert "status" in result["summary"]

    async def test_a_valid_result_still_replies_completed(self) -> None:
        async def pipeline(ctx: paa_pipeline.PipelineCtx):
            return {"status": "completed", "summary": "fine", "metrics": {"n": 1}}

        result = await _drive_child(pipeline)
        assert result["status"] == "completed"
        assert result["metrics"] == {"n": 1}

    def test_the_metrics_fold_carries_json_scalars_only(self) -> None:
        """The child's metrics type bound mirrors the host's own fold."""
        import datetime
        from decimal import Decimal

        from paa_pipeline.client import _final_result

        out = _final_result(
            {
                "status": "completed",
                "summary": "s",
                "metrics": {
                    "n": 1,
                    "when": datetime.datetime.now(),
                    "cost": Decimal("1.5"),
                    "nested": {"a": 1},
                    "flag": True,
                    "none": None,
                },
            }
        )
        assert out["metrics"] == {"n": 1, "flag": True, "none": None}

    async def test_the_sdk_carries_the_effects_field(self) -> None:
        """The child no longer strips what the pipeline declared (test plan 9).

        The SDK cannot validate the declarations (the no-``paa`` boundary
        puts validation at the host's door), so the fold carries the list
        verbatim — the wire, not the SDK, is the validation boundary.
        """
        effects = [{"path": "made/x.txt", "action": "created"}]

        async def pipeline(ctx: paa_pipeline.PipelineCtx):
            return {"status": "completed", "summary": "declared", "effects": effects}

        result = await _drive_child(pipeline)
        assert result["status"] == "completed"
        assert result["effects"] == effects

    async def test_a_pipeline_that_never_declares_replies_without_the_field(self) -> None:
        """The old shape is byte-identical: no effects key on the reply."""

        async def pipeline(ctx: paa_pipeline.PipelineCtx):
            return {"status": "completed", "summary": "plain"}

        result = await _drive_child(pipeline)
        assert "effects" not in result

    async def test_a_non_encodable_effects_field_folds_to_a_named_failure(self) -> None:
        """A non-JSON declaration cannot ride the wire; the fold names it."""
        import datetime

        async def pipeline(ctx: paa_pipeline.PipelineCtx):
            return {
                "status": "completed",
                "summary": "junk",
                "effects": [{"path": datetime.datetime.now(), "action": "created"}],
            }

        result = await _drive_child(pipeline)
        assert result["status"] == "failed"
        assert "effects" in result["summary"]


class _FlakyProposedJournal(CallJournal):
    """A journal whose PROPOSED append fails once, then behaves.

    The double subclasses the real journal, so the retry leg below proves
    the retry lands in a ledger that never saw the failed write.
    """

    def __init__(self, ledger: LedgerStore, run_id: uuid.UUID) -> None:
        super().__init__(ledger, run_id)
        self.fail_proposed = True

    async def call_proposed(
        self, seq: int, method: str, params: dict[str, Any]
    ) -> Any:
        if self.fail_proposed:
            self.fail_proposed = False
            raise OSError("the ledger write failed")
        return await super().call_proposed(seq, method, params)


class TestTheSeqBurnRollsBack:
    """A PROPOSED append that fails un-burns the seq instead of stranding it.

    The wire seq is validated (and burned) before the append; a journal
    write that fails must roll the burn back, or the child's retry of the
    same seq dies on monotonicity forever — a transport that breaks its
    own seq chain on the first ledger hiccup.
    """

    def _host(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> tuple[RpcPipelineHost, _FlakyProposedJournal, CapabilitySet]:
        run_id = uuid.uuid4()
        grants = CapabilitySet(run_id, (Capability.THINK,))
        journal = _FlakyProposedJournal(ledger, run_id)
        host = RpcPipelineHost(
            sandbox=SubprocessSandbox(),
            journal=journal,
            facade=_DeterministicFacade(),
            grants=grants,
            declaration=_declaration(),
            command=(sys.executable, "unused-no-child-is-launched"),
            workspace=tmp_path,
        )
        return host, journal, grants

    async def test_a_failed_append_rolls_the_seq_back_and_the_retry_lands(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        host, journal, grants = self._host(tmp_path, ledger)
        spec = _WIRE_METHODS["ctx.think"]

        with pytest.raises(OSError):
            await host._serve_call(1, spec, {"seq": 1, "prompt": "hi"})
        assert host._last_seq == 0  # the burn rolled back with the failed write

        # The child's retry of the same seq re-passes monotonicity now: the
        # append lands, the token check passes, the call is journalled. No
        # child is wired, so the post-journal send raises ConnectionError —
        # the journal row is what this leg pins.
        journal.fail_proposed = False
        token = grants.token_for(Capability.THINK)
        assert token is not None
        with pytest.raises(ConnectionError):
            await host._serve_call(
                2, spec, {"seq": 1, "token": token.nonce, "prompt": "hi"}
            )
        assert host._last_seq == 1
        records = await read_call_journal(ledger, journal.run_id)
        assert [(r.seq, r.outcome) for r in records] == [(1, CallOutcome.COMPLETED)]


class TestTheClosePropagatesItsOwnCancellation:
    """A close that is itself cancelled cancels its drain, then re-raises.

    Reaping the child tasks is not permission to absorb the close's own
    cancellation: a cancellation swallowed here would strand a shutdown
    that never completes and never says why.
    """

    def _host(self, tmp_path: Path, ledger: LedgerStore) -> RpcPipelineHost:
        run_id = uuid.uuid4()
        return RpcPipelineHost(
            sandbox=SubprocessSandbox(),
            journal=CallJournal(ledger, run_id),
            facade=_DeterministicFacade(),
            grants=CapabilitySet(run_id, ()),
            declaration=_declaration(),
            command=(sys.executable, "unused-no-child-is-launched"),
            workspace=tmp_path,
        )

    async def test_a_cancelled_close_cancels_the_drain_then_reraises(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        host = self._host(tmp_path, ledger)
        blocked = asyncio.Event()
        serve_task = asyncio.create_task(blocked.wait())
        host._serve_tasks = {serve_task}

        closer = asyncio.create_task(host._close())
        await asyncio.sleep(0.05)
        assert not closer.done()  # inside the drain, not timed out of it

        closer.cancel()
        with pytest.raises(asyncio.CancelledError):
            await closer
        # The drain cancelled the child task before propagating.
        with pytest.raises(asyncio.CancelledError):
            await serve_task
        # Idempotent: the second close answers without re-raising.
        assert await host._close() is None


# ---------------------------------------------------------------------------
# The §6.3 bearer's delivery channel (spec §6.3, wave-2 C3a)
# ---------------------------------------------------------------------------


class _StagedReader(io.TextIOBase):
    """A stdin stand-in whose staged lines may each wait on a gate first.

    The deterministic-ordering harness for a child that issues its own
    requests: a host reply consumed before the child registered the call's
    pending future would be dropped by the serve loop's no-pending-future
    path, so a staged reply is gated on the call's own outgoing frame —
    the gate makes "the reply came after the request" a fact of the
    harness, not of the thread scheduling. EOF is held (like
    :class:`_GatedReader`) until the run reply has been observed.
    """

    def __init__(
        self,
        staged: list[tuple[str, threading.Event | None]],
        eof_gate: threading.Event,
    ) -> None:
        self._staged = list(staged)
        self._eof_gate = eof_gate

    def readable(self) -> bool:
        return True

    def readline(self) -> str:
        if not self._staged:
            self._eof_gate.wait(timeout=10)
            return ""  # EOF, only once the run reply has been observed
        line, gate = self._staged.pop(0)
        if gate is not None:
            gate.wait(timeout=10)
            if not gate.is_set():
                return ""  # the awaited frame never landed: EOF, not a lie
        return line


class _FrameWatchingWriter(io.StringIO):
    """A stdout stand-in that gates on a run reply and one named frame.

    Sets the run gate when the run's reply lands (like
    :class:`_WatchingWriter`) and the frame gate the instant the named
    method's outgoing request is written — the signal a staged reply to
    that request may be released.
    """

    def __init__(
        self,
        run_gate: threading.Event,
        run_id: int,
        frame_gate: threading.Event,
        frame_method: str,
    ) -> None:
        super().__init__()
        self._run_gate = run_gate
        self._run_id = run_id
        self._frame_gate = frame_gate
        self._frame_method = frame_method

    def write(self, s: str) -> int:
        try:
            message = json.loads(s)
        except json.JSONDecodeError:
            pass
        else:
            if isinstance(message, dict):
                if message.get("id") == self._run_id:
                    self._run_gate.set()
                if message.get("method") == self._frame_method:
                    self._frame_gate.set()
        return super().write(s)


class _EofSession(SandboxSession):
    """A typed session double whose stream is already at EOF.

    The launch-env tests below need a spec captured, not a child run: the
    ``open`` they intercept must still answer the contract's full session
    shape (``read`` at EOF, ``close`` returning a result) so the host's
    own close path drains normally.
    """

    @property
    def pid(self) -> int | None:
        return None

    @property
    def alive(self) -> bool:
        return False

    async def read(self, *, timeout: float | None = None) -> bytes:  # noqa: ASYNC109 - mirrors
        # the SandboxSession.read contract under test; the double's EOF
        # answer ignores the budget the contract deliberately carries.
        return b""  # EOF: the read loop folds immediately, nothing is served

    async def write(self, data: bytes) -> None:
        return None

    async def close(self) -> SandboxResult:
        return SandboxResult(exit_code=None, killed_reason="closed")


class _CapturingSandbox(Sandbox):
    """A sandbox that records the ``SandboxSpec`` it was asked to open.

    The launch env is the property under test, so the open is answered with
    a session at EOF instead of a real child: the spec is built the same
    way a launching one is, and nothing downstream needs a live process.
    """

    def __init__(self) -> None:
        self.spec: SandboxSpec | None = None

    @property
    def name(self) -> str:
        return "capturing"

    @property
    def isolation_level(self) -> IsolationLevel:
        return IsolationLevel.PROCESS

    async def run(self, spec: SandboxSpec) -> SandboxResult:
        raise SandboxError(
            "the capturing sandbox never runs one-shots", backend=self.name
        )

    async def open(self, spec: SandboxSpec) -> SandboxSession:
        self.spec = spec
        return _EofSession()

    async def healthcheck(self) -> bool:
        return True


class TestBearerDelivery:
    """The run-scoped bearer's env channel, both sides of the wire.

    Host side: ``_launch`` delivers the bearer through the reserved
    ``BEARER_ENV`` variable beside the capability nonces, and only when the
    integration minted one. Child side: ``serve()`` reads the variable at
    ``pipeline.initialize``, feeds it through ``ctx.set_token``, and refuses
    the handshake closed — naming the variable — when the launcher
    delivered none, so a run never starts silently without authority.
    """

    async def test_launch_delivers_the_bearer_beside_the_capability_tokens(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        sandbox = _CapturingSandbox()
        host, _ = _build(
            ledger, tmp_path / "unused.py", tmp_path, (Capability.THINK,), sandbox=sandbox
        )
        await host._launch()
        try:
            assert sandbox.spec is not None
            assert set(sandbox.spec.env) == {TOKENS_ENV, BEARER_ENV}
            assert sandbox.spec.env[BEARER_ENV] == _FIXTURE_BEARER
            tokens = json.loads(sandbox.spec.env[TOKENS_ENV])
            # The nonce's channel is unchanged: one entry, granted name only.
            assert set(tokens) == {"think"}
            assert isinstance(tokens["think"], str) and tokens["think"]
        finally:
            await host._close()

    async def test_launch_without_a_bearer_fact_omits_the_variable(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """No minted token → no variable: the child then fails the handshake
        closed by name (pinned on the child side below), never a blank."""
        sandbox = _CapturingSandbox()
        host, _ = _build(
            ledger,
            tmp_path / "unused.py",
            tmp_path,
            (Capability.THINK,),
            sandbox=sandbox,
            run_bearer=None,
        )
        await host._launch()
        try:
            assert sandbox.spec is not None
            assert set(sandbox.spec.env) == {TOKENS_ENV}
            assert BEARER_ENV not in sandbox.spec.env
        finally:
            await host._close()

    async def test_a_blank_bearer_fact_is_refused_at_construction(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        run_id = uuid.uuid4()
        with pytest.raises(RpcPipelineError, match="non-empty bearer string"):
            RpcPipelineHost(
                sandbox=SubprocessSandbox(),
                journal=CallJournal(ledger, run_id),
                facade=_DeterministicFacade(),
                grants=CapabilitySet(run_id, (Capability.THINK,)),
                declaration=_declaration(),
                command=(sys.executable, "unused-no-child-is-launched"),
                workspace=tmp_path,
                run_bearer="",
            )

    async def test_initialize_without_the_bearer_env_refuses_closed(
        self, tmp_path: Path
    ) -> None:
        """The child names the missing variable; the pipeline never runs."""
        ran: list[bool] = []

        async def pipeline(ctx: paa_pipeline.PipelineCtx) -> dict[str, Any]:
            ran.append(True)
            return {"status": "completed", "summary": "should not happen"}

        gate = threading.Event()
        stdin = _GatedReader(
            [
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 0,
                        "method": "pipeline.initialize",
                        "params": {"protocol": paa_pipeline.PROTOCOL_VERSION, "resume": {}},
                    }
                )
                + "\n",
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "pipeline.run"}) + "\n",
            ],
            gate,
        )
        stdout = _WatchingWriter(gate, 1)
        saved = os.environ.pop(paa_pipeline.BEARER_ENV, None)
        try:
            await paa_pipeline.serve(
                pipeline, name="t", version="0", stdin=stdin, stdout=stdout
            )
        finally:
            if saved is not None:
                os.environ[paa_pipeline.BEARER_ENV] = saved
        replies = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
        initialize = next(m for m in replies if m.get("id") == 0)
        assert initialize["error"]["code"] == -32600
        assert paa_pipeline.BEARER_ENV in initialize["error"]["message"]
        # The run request is answered with the reserved refusal (no ctx was
        # ever built), and the pipeline function itself never executed.
        run = next(m for m in replies if m.get("id") == 1)
        assert run["error"]["code"] == -32600
        assert ran == []

    async def test_the_env_bearer_attaches_to_the_reshaped_calls(
        self, tmp_path: Path
    ) -> None:
        """Initialize ok; the bearer rides the three reshaped calls' token param.

        The reply to the child's outgoing call is staged behind the call's
        own frame (``_StagedReader`` below) — a reply the reader consumed
        before the call registered would be dropped by the loop's
        no-pending-future path, and the gate makes the ordering a fact of
        the harness instead of a scheduling race.
        """
        seen: dict[str, Any] = {}

        async def pipeline(ctx: paa_pipeline.PipelineCtx) -> dict[str, Any]:
            seen["bearer"] = getattr(ctx, "_bearer", None)
            result = await ctx.call_agent("sub.a", "research", {"task": "x"}, "k")
            return {
                "status": "completed",
                "summary": "ok",
                "metrics": {"state": result["state"]},
            }

        run_gate = threading.Event()
        call_gate = threading.Event()
        stdin = _StagedReader(
            [
                (
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": 0,
                            "method": "pipeline.initialize",
                            "params": {
                                "protocol": paa_pipeline.PROTOCOL_VERSION,
                                "resume": {},
                            },
                        }
                    )
                    + "\n",
                    None,
                ),
                (
                    json.dumps(
                        {"jsonrpc": "2.0", "id": 2, "method": "pipeline.run"}
                    )
                    + "\n",
                    None,
                ),
                # The host's reply to the child's outgoing call. Ids are
                # per-direction: the child's first request carries id 0 —
                # the same number the host's initialize used in its own
                # direction — and the reply echoes it. Consumed only once
                # the call's own frame has landed.
                (
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": 0,
                            "result": {
                                "state": "dispatched",
                                "child_task_id": "child-1",
                            },
                        }
                    )
                    + "\n",
                    call_gate,
                ),
            ],
            run_gate,
        )
        stdout = _FrameWatchingWriter(run_gate, 2, call_gate, "ctx.call_agent")
        saved = os.environ.get(paa_pipeline.BEARER_ENV)
        os.environ[paa_pipeline.BEARER_ENV] = _FIXTURE_BEARER
        try:
            await paa_pipeline.serve(
                pipeline, name="t", version="0", stdin=stdin, stdout=stdout
            )
        finally:
            if saved is None:
                os.environ.pop(paa_pipeline.BEARER_ENV, None)
            else:
                os.environ[paa_pipeline.BEARER_ENV] = saved
        replies = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
        initialize = next(m for m in replies if m.get("id") == 0)
        assert initialize["result"]["ok"] is True
        assert seen["bearer"] == _FIXTURE_BEARER
        call = next(m for m in replies if m.get("method") == "ctx.call_agent")
        assert call["params"]["token"] == _FIXTURE_BEARER
        assert call["params"]["seq"] == 1
        # The bearer is the only secret on the frame — nothing else carries
        # it, and the run reply completed on the served dispatch result.
        run = next(m for m in replies if m.get("id") == 2)
        assert run["result"]["metrics"] == {"state": "dispatched"}

    async def test_a_bearer_carrying_host_completes_the_real_handshake(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """End-to-end: ``_launch`` env → the real SDK child's initialize ok."""
        script = _child_script(tmp_path)
        host, _ = _build(ledger, script, tmp_path, _HAPPY_GRANTS)
        result = await host.run("say hello")
        assert result.status is PipelineStatus.COMPLETED
        assert host.child_name == _CHILD_NAME


def test_dispatch_is_total_over_hostile_frames() -> None:
    """A malformed frame from a child must not end the read loop (issue #296).

    An unhashable reply id used to raise TypeError at the pending-table pop,
    and oversized integers / deep nesting raised ValueError / RecursionError
    out of json.loads. Each escaped _read_loop and failed every run.
    """
    import asyncio

    host = object.__new__(RpcPipelineHost)
    loop = asyncio.new_event_loop()
    try:
        pending = loop.create_future()
        host._pending = {7: pending}
        host._dispatch('{"id": [1], "result": {}}')
        host._dispatch('{"id": {"nested": true}, "result": {}}')
        host._dispatch("[" * 70_000)
        host._dispatch("1" * 5_000)
        assert not pending.done()
        host._dispatch('{"id": 7, "result": {"ok": true}}')
        assert pending.result()["result"] == {"ok": True}
    finally:
        loop.close()
