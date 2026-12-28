"""A deterministic stub binary standing in for the OpenCode vendor CLI (#109 tests).

``write_opencode_stub`` generates a self-contained script into ``tmp_path``
that the tests point ``PAA_EVAL_HARNESS_BIN`` at. The launcher under test
then execs it exactly where it would exec the vendor binary, so every seam is
exercised — binary resolution, the version gate, the config written into the
run dir and handed over through ``OPENCODE_CONFIG``, signal forwarding — with
no vendor surface at all.

The stub asserts NOTHING about vendor flags: it reads whatever argv it is
given (the version probe is detected by the probe flag in its argv) and finds
its MCP config the way the real vendor is ASSUMED to — through the
``OPENCODE_CONFIG`` env name, loading the JSON file it names and scanning for
an ``mcp`` key. A vendor-config change therefore updates the launcher's
VENDOR FACTS block, not this stub.

Modes:
``cooperate``
    answers the version probe; then reports its argv, cwd, the config path
    and the parsed config as one JSON line on stdout; then, only when the
    TEST injected ``PAA_EVAL_TASK_DIR`` (the documented
    ``EvalRunner(child_env=...)`` seam — never the adapter's allowlist),
    performs the recorded-fake dance against the MCP server the config
    names: initialize, read ``TASK.md``, write each solution file through
    the proxy, close the proxy, exit 0. Without the task env it is the bare
    launcher-contract probe and exits 0 having spawned nothing.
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
``crash``
    answers the version probe, performs ONE mediated write through the
    proxy named in the config (``before-the-kill.txt``), closes the proxy,
    then SIGKILLs ITSELF — a vendor child that dies mid-task; the launcher
    observes the death and maps it to exit 137 (the crash-honesty matrix).
``crash-parent``
    answers the version probe, performs the same one mediated write, closes
    the proxy, then SIGKILLs ITS PARENT — the launcher, which is the
    recorded child — so the flight record sees the recorded subject die by
    signal (the ``signalled`` classification, the recorder chaos matrix's
    own case, through the adapter).
``overrun``
    answers the version probe, then sleeps a bounded 60 s without touching
    anything — a vendor child that overruns the wall clock (the timeout
    case: the sandbox's deadline, not the launcher, ends it).
"""

from __future__ import annotations

import sys
from pathlib import Path

_STUB_TEMPLATE = '''\
"""Generated stub vendor binary — see tests/evals/_opencode_stub.py (#109)."""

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
        Path(ready).write_text(
            json.dumps({"pid": os.getpid(), "ppid": os.getppid()}), encoding="utf-8"
        )
    except OSError:
        pass


def _load_config() -> tuple[str, dict | None]:
    """The config the launcher handed over, read the way the vendor is
    ASSUMED to read it: the OPENCODE_CONFIG env name, a JSON file path."""
    path = os.environ.get("OPENCODE_CONFIG", "")
    if not path:
        return "", None
    try:
        with open(path, encoding="utf-8") as handle:
            loaded = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return path, None
    return path, loaded if isinstance(loaded, dict) else None


async def _dance(server_argv: list, solution: Path) -> int:
    proc = await asyncio.create_subprocess_exec(
        server_argv[0],
        *server_argv[1:],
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


async def _one_mediated_write(server_argv: list) -> None:
    """The crash modes' pre-kill fact: one write through the proxy, so the
    partial record carries a journalled tool call and a workspace file the
    journal accounts for."""
    proc = await asyncio.create_subprocess_exec(
        server_argv[0],
        *server_argv[1:],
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
        assert line, "the record proxy died before answering"
        return json.loads(line)

    try:
        await _send(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": PROTOCOL_VERSION},
            }
        )
        await _recv()
        await _send(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "write_file",
                    "arguments": {"path": "before-the-kill.txt", "content": "survives"},
                },
            }
        )
        await _recv()
    finally:
        if proc.stdin is not None:
            proc.stdin.close()
        # ``asyncio``'s Process.wait() takes no timeout argument — the
        # bounded form is wait_for around it.
        await asyncio.wait_for(proc.wait(), timeout=60)


def _server_argv(config: dict | None) -> list | None:
    if not isinstance(config, dict):
        return None
    mcp = config.get("mcp")
    if not isinstance(mcp, dict):
        return None
    entry = mcp.get("paa-record")
    if not isinstance(entry, dict):
        return None
    command = entry.get("command")
    if isinstance(command, list) and command:
        return command
    return None


def _cooperate(argv: list[str]) -> int:
    # The argv report is the tests' window on the launcher contract; it
    # carries the config path and content and NEVER an environment value.
    config_path, config = _load_config()
    print(
        json.dumps(
            {
                "argv": argv,
                "cwd": os.getcwd(),
                "config_path": config_path,
                "config": config,
            }
        ),
        flush=True,
    )
    server = _server_argv(config)
    if server is None:
        print("stub: no MCP config found through OPENCODE_CONFIG", file=sys.stderr)
        return 1
    task_dir = os.environ.get("PAA_EVAL_TASK_DIR", "")
    solution = Path(task_dir) / "solution" if task_dir else None
    if solution is None or not solution.is_dir():
        # Bare mode: the launcher contract (argv shape, config hand-off)
        # was the point; the recorded-fake dance needs the task env the
        # TEST injects.
        return 0
    return asyncio.run(_dance(server, solution))


def _with_config_server(action) -> int:
    _config_path, config = _load_config()
    server = _server_argv(config)
    if server is None:
        print("stub: no MCP config found through OPENCODE_CONFIG", file=sys.stderr)
        return 1
    asyncio.run(action(server))
    return 0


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
    if MODE == "overrun":
        deadline = time.monotonic() + SLEEP_SECONDS
        while time.monotonic() < deadline:
            time.sleep(0.5)
        return 0
    if MODE == "crash":
        # One mediated write, then the vendor child dies by SIGKILL.
        code = _with_config_server(_one_mediated_write)
        if code != 0:
            return code
        print("about to self-destruct", flush=True)
        os.kill(os.getpid(), signal.SIGKILL)
    if MODE == "crash-parent":
        # One mediated write, then the recorded child (the launcher, the
        # stub's parent) dies by SIGKILL — the signalled classification.
        code = _with_config_server(_one_mediated_write)
        if code != 0:
            return code
        print("about to destruct the launcher", flush=True)
        os.kill(os.getppid(), signal.SIGKILL)
        deadline = time.monotonic() + SLEEP_SECONDS
        while time.monotonic() < deadline:
            time.sleep(0.5)
        return 0
    return _cooperate(argv)


if __name__ == "__main__":
    raise SystemExit(main())
'''


def write_opencode_stub(
    tmp_path: Path, *, version: str = "1.19.6", mode: str = "cooperate"
) -> Path:
    """Generate the stub binary into ``tmp_path`` and return its path.

    The shebang is the calling test interpreter, so the stub execs
    deterministically on any host (no ``/usr/bin/env`` dependency, no PATH
    requirement inside the sandbox's minimal three-dir PATH). The default
    version is the registry row's verified pin so a cooperating stub passes
    the gate by default; each test that WANTS a refusal picks its own.
    """
    known_modes = (
        "cooperate",
        "ignore-term",
        "exit-3",
        "slow-version",
        "version-fail",
        "crash",
        "crash-parent",
        "overrun",
    )
    if mode not in known_modes:
        raise ValueError(f"stub mode {mode!r} is not one of {known_modes}")
    stub = tmp_path / "opencode-stub.py"
    stub.write_text(
        f"#!{sys.executable}\n" + _STUB_TEMPLATE.replace("@VERSION@", version).replace(
            "@MODE@", mode
        ),
        encoding="utf-8",
    )
    stub.chmod(0o755)
    return stub
