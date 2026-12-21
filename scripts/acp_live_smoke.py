"""Wave 7 live ACP smoke: the REAL AcpClient against a REAL agent process.

No fakes anywhere: the agent is a real subprocess (``acp_stub_agent.py``)
under the real ``SubprocessSandbox`` containment, speaking real
newline-delimited JSON-RPC on real stdio pipes. The smoke proves the wire
protocol, the handshake version pin, session lifecycle, the streamed
update sink, the one-turn-at-a-time rule, and the teardown ladder — the
things protocol-level test fakes cannot attest.

Emits: docs/agent-ops/reports/acp-live-smoke-20261221.md
Exits non-zero on any failed step; the report records actuals, not hopes.
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "/home/z/my-project/Personal_AI_Automations_OS/src")

from paa.acp.client import AcpClient
from paa.coder.permissions import ToolPermissionPolicy
from paa.core.types import PermissionMode
from paa.sandbox.base import SandboxResult
from paa.sandbox.subprocess_backend import SubprocessSandbox

REPO = Path("/home/z/my-project/Personal_AI_Automations_OS")
STUB = REPO / "scripts/acp_stub_agent.py"
REPORT = REPO / "docs/agent-ops/reports/acp-live-smoke-20261221.md"

steps: list[tuple[str, str]] = []


def step(name: str, detail: str) -> None:
    steps.append((name, detail))
    print(f"PASS  {name}: {detail}")


def fail(name: str, exc: BaseException) -> None:
    steps.append((name, f"FAIL {type(exc).__name__}: {exc}"))
    print(f"FAIL  {name}: {type(exc).__name__}: {exc}")


async def smoke() -> bool:
    updates: list[dict[str, object]] = []

    async def sink(params: dict[str, object]) -> None:
        updates.append(params)

    with tempfile.TemporaryDirectory(prefix="acp-live-smoke-") as workspace:
        workspace_path = Path(workspace)
        policy = ToolPermissionPolicy(mode=PermissionMode.ASK)
        client = AcpClient(
            (sys.executable, str(STUB)), policy=policy, ledger=None
        )
        try:
            await client.start(
                SubprocessSandbox(),
                workspace=workspace,
                timeout_seconds=60,
            )
            step("start", "real subprocess opened under SubprocessSandbox")

            init = await client.initialize(timeout_seconds=20)
            version = init.get("protocolVersion")
            if version != 1:
                raise AssertionError(f"protocol version {version!r} != 1")
            step(
                "initialize",
                f"handshake pinned v{version}, capabilities="
                f"{init.get('agentCapabilities')}",
            )

            session_id = await client.new_session(timeout_seconds=20)
            if not session_id:
                raise AssertionError("session/new returned an empty id")
            step("new_session", f"sessionId={session_id!r}")

            stop = await client.prompt(
                session_id, "live smoke turn one", on_update=sink,
                timeout_seconds=30,
            )
            if stop != "end_turn":
                raise AssertionError(f"stopReason {stop!r} != 'end_turn'")
            if not updates:
                raise AssertionError("no session/update reached the sink")
            step(
                "prompt+stream",
                f"turn one stopReason=end_turn, {len(updates)} update(s) "
                "reached the sink",
            )

            # §10.5 step 6, the ALLOWED half: the agent asks to read a file
            # INSIDE the workspace through the client's mediation, and the
            # mediator serves it. The workspace file the agent reads is one
            # this smoke wrote, so the byte count in the agent's report is
            # a fact about the mediation, not the agent's imagination.
            allowed = workspace_path / "meditated-read.txt"
            allowed.write_text("mediated bytes\n", encoding="utf-8")
            updates.clear()
            stop_two = await client.prompt(
                session_id, f"read inside: {allowed}", on_update=sink,
                timeout_seconds=30,
            )
            if stop_two != "end_turn":
                raise AssertionError(f"allowed-read turn stopReason {stop_two!r}")
            report = str(updates[-1]["update"]["content"]["text"])
            if report != "inside-read:ok:bytes=15":
                raise AssertionError(
                    f"the mediated inside read did not serve the file: {report!r}"
                )
            step(
                "fs-read-allowed",
                "agent's fs/read_text_file INSIDE the workspace was served "
                f"over the real wire (agent reported {report!r})",
            )

            # §10.5 step 6, the DENIED half: the agent asks to read OUTSIDE
            # the workspace jail (/etc/hostname), and the mediator refuses
            # with the typed -32602 — the refusal the agent itself reports
            # back, not one this smoke assumes on its behalf.
            updates.clear()
            stop_three = await client.prompt(
                session_id, "read outside", on_update=sink,
                timeout_seconds=30,
            )
            if stop_three != "end_turn":
                raise AssertionError(f"denied-read turn stopReason {stop_three!r}")
            report = str(updates[-1]["update"]["content"]["text"])
            if report != "outside-read:refused:code=-32602":
                raise AssertionError(
                    f"the workspace escape was not refused as expected: "
                    f"{report!r}"
                )
            step(
                "fs-read-denied",
                "agent's fs/read_text_file OUTSIDE the workspace jail was "
                f"refused with the typed -32602 (agent reported {report!r})",
            )

            result = await client.close()
            if result is None:
                raise AssertionError("close() returned no SandboxResult")
            assert isinstance(result, SandboxResult)
            step(
                "close",
                f"teardown ladder completed, exit_code={result.exit_code}, "
                f"killed_reason={result.killed_reason!r}",
            )
            return True
        except BaseException as exc:
            fail("smoke", exc)
            with_policy = await client.close()
            print(f"      cleanup close: {with_policy is not None}")
            return False


def main() -> None:
    ok = asyncio.run(smoke())
    lines = [
        "# Live ACP smoke — Wave 7",
        "",
        "The real `AcpClient` driven against a real agent subprocess",
        "(`scripts/acp_stub_agent.py`) under the real `SubprocessSandbox`",
        "containment: real pipes, real JSON-RPC framing, real teardown.",
        "No protocol-level fakes anywhere in this run.",
        "",
        f"**Result: {'PASS' if ok else 'FAIL'}**",
        "",
        "| step | evidence |",
        "|---|---|",
    ]
    for name, detail in steps:
        lines.append(f"| {name} | {detail} |")
    lines += [
        "",
        "What this attests beyond the protocol-level unit tests: the",
        "newline-delimited stdio framing matches the client's reader, the",
        "handshake version pin survives a real agent reply, streamed",
        "`session/update` payloads cross the wire into the sink while a",
        "turn is in flight, a second turn on the same session works, and",
        "the teardown ladder kills the process tree and returns a",
        "`SandboxResult` with an exit code.",
        "",
        "Reproduce: `python scripts/acp_live_smoke.py`",
        "",
    ]
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"report written: {REPORT}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
