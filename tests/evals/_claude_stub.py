"""A deterministic stub binary standing in for the vendor harness (T-006 tests).

``write_claude_stub`` generates a self-contained script into ``tmp_path`` that
the tests point ``PAA_EVAL_HARNESS_BIN`` at. The launcher under test then execs
it exactly where it would exec the vendor binary, so every seam is exercised —
binary resolution, the version gate, the MCP-config hand-off, signal
forwarding — with no vendor surface at all.

The stub asserts NOTHING about vendor flags: it reads whatever argv it is
given (the version probe is detected by the presence of the probe flag in its
argv; the MCP config is found by scanning argv for anything that json-parses
with an ``mcpServers`` key — design D1-VF VF-6's own drift-survival rule). A
vendor-flag change therefore updates the launcher's VENDOR FACTS block, not
this stub.

Modes:
``cooperate``
    answers the version probe; then reports its argv as one JSON line on
    stdout; then, only when the TEST injected ``PAA_EVAL_TASK_DIR`` (the
    documented ``EvalRunner(child_env=...)`` seam — never the adapter's
    allowlist), performs the recorded-fake dance against the MCP server the
    config names: initialize, read ``TASK.md``, write each solution file
    through the proxy, close the proxy, exit 0. Without the task env it is
    the bare launcher-contract probe and exits 0 having spawned nothing.
``ignore-term``
    answers the version probe, then announces its pid on the readiness file
    named by ``PAA_TEST_STUB_READY``, ignores SIGTERM, and sleeps a bounded
    60 s (for the launcher's cancel contract).
``exit-3``
    answers the version probe, then exits 3 (an honest failed row).
``slow-version``
    sleeps 60 s BEFORE answering the version probe (the bounded-probe pin).
``version-fail``
    answers the version probe with the banner, then exits 3 — a probe
    that printed a supported-looking version but failed (issue #264's
    nonzero-exit pin).
"""

from __future__ import annotations

import sys
from pathlib import Path

_STUB_TEMPLATE = '''\
"""Generated stub vendor binary — see tests/evals/_claude_stub.py (T-006)."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import sys
import time
from pathlib import Path

VERSION = "@VERSION@"
MODE = "@MODE@"
PROTOCOL_VERSION = "2024-11-05"
SLEEP_SECONDS = 60


def _announce_ready() -> None:
    ready = os.environ.get("PAA_TEST_STUB_READY", "")
    if not ready:
        return
    try:
        Path(ready).write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    except OSError:
        pass


async def _dance(server: dict, solution: Path) -> int:
    proc = await asyncio.create_subprocess_exec(
        server["command"],
        *server["args"],
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
    )

    async def _send(message: dict) -> None:
        assert proc.stdin is not None
        proc.stdin.write((json.dumps(message) + "\\n").encode("utf-8"))
        await proc.stdin.drain()

    async def _recv() -> dict:
        assert proc.stdout is not None
        line = await proc.stdout.readline()
        if not line:
            raise RuntimeError("the record proxy died before answering")
        reply = json.loads(line)
        if "error" in reply:
            raise RuntimeError(
                f"the record proxy refused the call: {reply['error'].get('message')}"
            )
        return reply

    async def _call(request_id: int, tool: str, arguments: dict) -> dict:
        await _send(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            }
        )
        reply = await _recv()
        result = reply.get("result") or {}
        if result.get("isError"):
            raise RuntimeError(f"the {tool} call failed: {result.get('content')}")
        return result

    try:
        await _send(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": PROTOCOL_VERSION},
            }
        )
        reply = await _recv()
        agreed = (reply.get("result") or {}).get("protocolVersion")
        if agreed != PROTOCOL_VERSION:
            raise RuntimeError(
                f"proxy pinned protocol {agreed!r}, not {PROTOCOL_VERSION!r}"
            )
        await _call(2, "read_file", {"path": "TASK.md"})
        files = sorted(path for path in solution.rglob("*") if path.is_file())
        for index, path in enumerate(files, start=3):
            await _call(
                index,
                "write_file",
                {
                    "path": path.relative_to(solution).as_posix(),
                    "content": path.read_text(encoding="utf-8"),
                },
            )
    finally:
        if proc.stdin is not None:
            proc.stdin.close()
        code = await proc.wait()
    return 0 if code == 0 else 1


def _cooperate(argv: list[str]) -> int:
    # The argv report is the tests' window on the launcher contract; it
    # carries the MCP config and cwd and NEVER an environment value.
    print(json.dumps({"argv": argv, "cwd": os.getcwd()}), flush=True)
    config = None
    for element in argv:
        try:
            parsed = json.loads(element)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict) and "mcpServers" in parsed:
            config = parsed
            break
    if config is None:
        print("stub: no MCP config found in argv", file=sys.stderr)
        return 1
    task_dir = os.environ.get("PAA_EVAL_TASK_DIR", "")
    solution = Path(task_dir) / "solution" if task_dir else None
    if solution is None or not solution.is_dir():
        # Bare mode: the launcher contract (argv shape) was the point;
        # the recorded-fake dance needs the task env the TEST injects.
        return 0
    server = config["mcpServers"]["paa-record"]
    return asyncio.run(_dance(server, solution))


def main() -> int:
    argv = sys.argv[1:]
    if "--version" in argv:
        if MODE == "slow-version":
            time.sleep(SLEEP_SECONDS)
        print(VERSION, flush=True)
        if MODE == "version-fail":
            return 3
        return 0
    if MODE == "exit-3":
        return 3
    if MODE == "ignore-term":
        _announce_ready()
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        deadline = time.monotonic() + SLEEP_SECONDS
        while time.monotonic() < deadline:
            time.sleep(0.5)
        return 0
    return _cooperate(argv)


if __name__ == "__main__":
    raise SystemExit(main())
'''


def write_claude_stub(
    tmp_path: Path, *, version: str = "1.2.3", mode: str = "cooperate"
) -> Path:
    """Generate the stub binary into ``tmp_path`` and return its path.

    The shebang is the calling test interpreter, so the stub execs
    deterministically on any host (no ``/usr/bin/env`` dependency, no PATH
    requirement inside the sandbox's minimal three-dir PATH).
    """
    known_modes = ("cooperate", "ignore-term", "exit-3", "slow-version", "version-fail")
    if mode not in known_modes:
        raise ValueError(f"stub mode {mode!r} is not one of {known_modes}")
    stub = tmp_path / "claude-stub.py"
    stub.write_text(
        f"#!{sys.executable}\n" + _STUB_TEMPLATE.replace("@VERSION@", version).replace(
            "@MODE@", mode
        ),
        encoding="utf-8",
    )
    stub.chmod(0o755)
    return stub
