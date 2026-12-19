#!/usr/bin/env python3
"""Deep live tests: real MCP stdio server + real claw_hub skill directory.

Runs against the repo at /tmp/paaos with the repo venv's interpreter.
Covers:
  D1  A real (in-repo, subprocess) MCP server: discover tools -> contracts,
      invoke echo tool through the adapter, timeout handling.
  D2  A real claw_hub-format skill directory (SKILL.md + main.py): discover
      via ClawHubAdapter, invoke under SubprocessSandbox, verify output
      validation + reliability through the USA.
  D3  Full 5-model OpenRouter battery through the USA (nemotron x3, flint,
      glm-5.3) with schema-gated structured output.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/paaos")
sys.path.insert(0, str(REPO / "src"))
os.environ.setdefault("PAA_HOME", tempfile.mkdtemp(prefix="paa_home_"))

import structlog  # noqa: E402

structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(20))

RESULTS: list[dict] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append({"name": name, "ok": ok, "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


# ---------------------------------------------------------------------------
# D1: real MCP stdio server round-trip
# ---------------------------------------------------------------------------

FAKE_SERVER = r'''
import sys, json, time

# A minimal but real JSON-RPC 2.0 MCP server over stdio, line-framed.
def send(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    req = json.loads(line)
    m = req.get("method", "")
    rid = req.get("id")
    if m == "initialize":
        send({"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": "2024-11-05",
            "serverInfo": {"name": "paa-test-server", "version": "0.1.0"},
            "capabilities": {"tools": {}},
        }})
    elif m == "tools/list":
        send({"jsonrpc": "2.0", "id": rid, "result": {"tools": [
            {
                "name": "echo",
                "description": "Echo the message back as JSON.",
                "inputSchema": {"type": "object",
                                "properties": {"message": {"type": "string"}},
                                "required": ["message"]},
                "outputSchema": {"type": "object"},
            },
            {
                "name": "add",
                "description": "Add two integers.",
                "inputSchema": {"type": "object",
                                "properties": {"a": {"type": "integer"},
                                               "b": {"type": "integer"}},
                                "required": ["a", "b"]},
                "outputSchema": {"type": "object"},
            },
        ]}})
    elif m == "tools/call":
        name = req["params"]["name"]
        args = req["params"].get("arguments", {})
        if name == "echo":
            out = {"echoed": args.get("message", "")}
        elif name == "add":
            out = {"sum": args.get("a", 0) + args.get("b", 0)}
        else:
            out = {"error": "unknown tool"}
        send({"jsonrpc": "2.0", "id": rid, "result":
              {"content": [{"type": "text", "text": json.dumps(out)}],
               "structured": out, "isError": False}})
    elif m == "notifications/initialized":
        pass
    else:
        send({"jsonrpc": "2.0", "id": rid,
              "error": {"code": -32601, "message": "unknown method " + m}})
'''


async def d1_mcp() -> None:
    print("\n=== D1: Real MCP stdio server round-trip ===")
    from paa.sandbox.subprocess_backend import SubprocessSandbox
    from paa.skills.adapters.mcp import McpServerAdapter

    tmp = Path(tempfile.mkdtemp(prefix="paa_d1_"))
    server = tmp / "server.py"
    server.write_text(FAKE_SERVER)

    adapter = McpServerAdapter(
        (sys.executable, str(server)), sandbox=SubprocessSandbox()
    )
    contracts = await adapter.discover()
    names = [c.skill_name for c in contracts]
    record(
        "D1a MCP discover: 2 tools mapped to contracts",
        set(names) == {"echo", "add"},
        f"contracts={names}",
    )

    echo = next((c for c in contracts if c.skill_name == "echo"), None)
    if echo is not None:
        res = await adapter.invoke(
            echo, {"message": "hello paa"}, sandbox=None, timeout=10.0
        )
        ok = res.ok and "hello paa" in json.dumps(res.output)
        record(
            "D1b MCP invoke echo tool returns structured output",
            ok,
            f"ok={res.ok} output={json.dumps(res.output)[:80]} "
            f"latency={res.latency_ms:.0f}ms",
        )

        add = next((c for c in contracts if c.skill_name == "add"), None)
        res2 = await adapter.invoke(
            add, {"a": 19, "b": 23}, sandbox=None, timeout=10.0
        )
        record(
            "D1c MCP invoke add tool (19+23=42)",
            res2.ok and res2.output.get("sum") == 42,
            f"ok={res2.ok} output={json.dumps(res2.output)[:60]}",
        )

        # timeout handling: a server that hangs is a timeout sample
        hang = tmp / "hang.py"
        hang.write_text(
            "import sys, time\n"
            "for line in sys.stdin:\n"
            "    time.sleep(60)\n"
        )
        slow_adapter = McpServerAdapter(
            (sys.executable, str(hang)), sandbox=SubprocessSandbox()
        )
        t0 = asyncio.get_event_loop().time()
        res3 = await slow_adapter.invoke(
            echo, {"message": "x"}, sandbox=None, timeout=0.5
        )
        wall = asyncio.get_event_loop().time() - t0
        record(
            "D1d MCP hang becomes timeout sample within budget",
            (not res3.ok) and wall < 3.0 and "timed out" in (res3.error or "").lower(),
            f"ok={res3.ok} wall={wall:.2f}s error={res3.error!r}"[:120],
        )


# ---------------------------------------------------------------------------
# D2: real claw_hub-format skill directory
# ---------------------------------------------------------------------------

SKILL_MD = """---
name: wordcount
description: Count words and characters in the supplied text sample.
version: 1.0.0
permissions: [PERM_SANDBOX_RUN]
input_schema: {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}
output_schema: {"type": "object", "properties": {"words": {"type": "integer"}, "chars": {"type": "integer"}}, "required": ["words", "chars"]}
---
Count the words and characters in the arguments file's "text" field.
"""

MAIN_PY = '''\
import json, sys

path = None
args = sys.argv[1:]
for i, a in enumerate(args):
    if a == "--paa-args" and i + 1 < len(args):
        path = args[i + 1]
if path is None:
    print(json.dumps({"error": "no --paa-args"}))
    sys.exit(1)
with open(path) as fh:
    data = json.load(fh)
text = data.get("text", "")
print(json.dumps({
    "words": len(text.split()),
    "chars": len(text),
}))
'''


async def d2_claw_hub() -> None:
    print("\n=== D2: Real claw_hub skill directory ===")
    from paa.sandbox.subprocess_backend import SubprocessSandbox
    from paa.skills.adapters.claw_hub import ClawHubAdapter
    from paa.skills.registry import SkillRegistry
    from paa.skills.usa import UnifiedSkillAdapter
    from paa.storage.relational.database import Database
    from paa.core.types import PermissionMode

    hub = Path(tempfile.mkdtemp(prefix="paa_d2_"))
    skill_dir = hub / "wordcount"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text(SKILL_MD)
    (skill_dir / "main.py").write_text(MAIN_PY)

    adapter = ClawHubAdapter(hub)
    contracts = await adapter.discover()
    record(
        "D2a claw_hub discover reads SKILL.md frontmatter",
        len(contracts) == 1 and contracts[0].skill_name == "wordcount",
        f"contracts={[c.skill_name for c in contracts]}",
    )
    if not contracts:
        return
    contract = contracts[0]

    sandbox = SubprocessSandbox()
    res = await adapter.invoke(
        contract, {"text": "the quick brown fox jumps"}, sandbox=sandbox, timeout=15.0
    )
    record(
        "D2b claw_hub invoke under sandbox returns validated output",
        res.ok and res.output.get("words") == 5 and res.output.get("chars") == 25,
        f"ok={res.ok} output={json.dumps(res.output)[:80]} exit={res.exit_code}",
    )

    # full USA round trip: register the contract, dispatch through the USA
    tmp = Path(tempfile.mkdtemp(prefix="paa_d2b_"))
    db = Database(tmp / "d2.db")
    await db.connect()
    try:
        registry = SkillRegistry(db)
        await registry.register(contract)
        usa = UnifiedSkillAdapter(registry, [adapter])
        r = await usa.dispatch(
            "wordcount",
            {"text": "ambient harness orchestrator"},
            mode=PermissionMode.AUTO,
            sandbox=sandbox,
            timeout=15.0,
        )
        w = (await registry.get("wordcount")).reliability_weight
        record(
            "D2c USA dispatch of claw_hub skill end-to-end",
            r.ok and r.output_valid and r.output["words"] == 3 and w > 0.5,
            f"ok={r.ok} schema_valid={r.output_valid} output={json.dumps(r.output)[:60]} "
            f"reliability={w:.2f} adapter={r.adapter}",
        )
    finally:
        await db.close()


# ---------------------------------------------------------------------------
# D3: full 5-model battery through the USA
# ---------------------------------------------------------------------------


async def d3_models() -> None:
    print("\n=== D3: Full 5-model OpenRouter battery through the USA ===")
    key = os.environ.get("OPENROUTER_API_KEY", "")
    if not key:
        record("D3 model battery", False, "no OPENROUTER_API_KEY")
        return
    from paa.models.base import CompletionRequest, Message
    from paa.models.registry import build_provider
    from paa.skills.adapters.native import NativeAdapter
    from paa.skills.contracts import SkillContract, SkillInvocation
    from paa.skills.registry import SkillRegistry
    from paa.skills.usa import UnifiedSkillAdapter
    from paa.core.types import PermissionMode
    from paa.storage.relational.database import Database

    models = [
        "nvidia/nemotron-3.5-lightning:free",
        "nvidia/nemotron-3.5-super-vl:free",
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
        "recursive/flint-v1.1:free",
        "z-ai/glm-5.3:free",
    ]
    tmp = Path(tempfile.mkdtemp(prefix="paa_d3_"))
    db = Database(tmp / "d3.db")
    await db.connect()
    try:
        registry = SkillRegistry(db)
        native = NativeAdapter()
        usa = UnifiedSkillAdapter(registry, [native])

        for model in models:
            slug = (
                "m_"
                + "".join(
                    ch if ch.isalnum() else "_" for ch in model.replace(":", "-")
                ).lower()
            )
            c = SkillContract(
                skill_name=slug,
                provider="native",
                version="1.0.0",
                description=f"Echo skill backed by {model} via OpenRouter.",
                input_schema={
                    "type": "object",
                    "properties": {"prompt": {"type": "string"}},
                    "required": ["prompt"],
                },
                output_schema={
                    "type": "object",
                    "properties": {"echo": {"type": "string"}},
                    "required": ["echo"],
                },
                risk_profile=0.1,
                required_permissions=(),
                reliability_weight=0.5,
                invocation=SkillInvocation(kind="native_callable", target=slug),
            )
            await registry.register(c)

            def make_fn(m: str):
                async def fn(args):
                    provider = build_provider("openrouter", model=m)
                    req = CompletionRequest(
                        messages=(Message.user("Reply with exactly: " + args["prompt"]),),
                        max_tokens=2000,
                    )
                    resp = await provider.complete(req)
                    return {"echo": resp.text.strip()}

                return fn

            native.register(c, make_fn(model))
            import time as _t

            t0 = _t.perf_counter()
            try:
                r = await usa.dispatch(
                    slug,
                    {"prompt": "PAA full battery OK."},
                    mode=PermissionMode.AUTO,
                )
                wall = _t.perf_counter() - t0
                w = (await registry.get(slug)).reliability_weight
                good = r.ok and r.output_valid and r.output["echo"].startswith("PAA")
                record(
                    f"D3 {model}",
                    good,
                    f"latency={wall:.1f}s schema_valid={r.output_valid} "
                    f"reliability={w:.2f}",
                )
            except Exception as exc:  # noqa: BLE001
                record(f"D3 {model}", False, f"{type(exc).__name__}: {exc}"[:140])
    finally:
        await db.close()


async def main() -> None:
    await d1_mcp()
    await d2_claw_hub()
    await d3_models()
    passed = sum(1 for r in RESULTS if r["ok"])
    failed = len(RESULTS) - passed
    print(f"\n=== DEEP SUMMARY: {passed} passed, {failed} failed ===")
    out = Path("/tmp/paaos/paa_deep_results.json")
    out.write_text(json.dumps(RESULTS, indent=2, default=str))
    print(f"results written to {out}")


if __name__ == "__main__":
    asyncio.run(main())
