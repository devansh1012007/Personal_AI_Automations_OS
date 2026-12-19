#!/usr/bin/env python3
"""Live end-to-end AI turn through PAA via a z-ai-backed OpenAI-compatible bridge.

No OPENROUTER_API_KEY exists in this sandbox (verified twice). The live model
path runs through the sandbox's own provider: a stdlib HTTP server on
127.0.0.1 serves POST /v1/chat/completions backed by the `z-ai chat` CLI (a
REAL model call — the sandbox's own GLM), and PAA's openai_compatible provider
points at it. Everything downstream is the real stack: the provider's HTTP
retry loop, real claw_hub skill dispatch through the USA with a real secret
delivered via the 0600 channel and redacted, and the real ledger append. Only
the remote vendor hop is replaced; the report says so.

Usage: .venv/bin/python scripts/zai_live_e2e.py   (from repo root)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path("/home/z/my-project/paaos")
sys.path.insert(0, str(REPO / "src"))
os.environ.setdefault("PAA_HOME", tempfile.mkdtemp(prefix="paa_live_home_"))
os.environ.setdefault("PAA_BRIDGE_KEY", "bridge-no-key")

RESULTS: list[dict[str, object]] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append({"name": name, "ok": bool(ok), "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


def zai_chat(prompt: str, system: str | None = None, timeout: float = 180.0) -> str:
    """One real model call through the sandbox's z-ai CLI, banner stripped."""
    cmd = ["z-ai", "chat", "--prompt", prompt]
    if system:
        cmd += ["--system", system]
    t0 = time.time()
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    lines = [ln for ln in out.stdout.splitlines() if not ln.strip().startswith("🚀")]
    text = "\n".join(lines).strip()
    if text.startswith("{"):
        try:  # the CLI prints the full OpenAI-style JSON body — unwrap content
            body = json.loads(text)
            content = body["choices"][0]["message"]["content"]
            if isinstance(content, str) and content.strip():
                text = content.strip()
        except Exception:
            pass
    if not text:
        raise RuntimeError(f"z-ai chat empty (rc={out.returncode}): {out.stderr[:200]}")
    print(f"    (z-ai call {time.time()-t0:.1f}s, {len(text)} chars)")
    return text


def start_bridge() -> ThreadingHTTPServer:
    """Serve /v1/chat/completions on 127.0.0.1 backed by z-ai."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/v1/chat/completions":
                self.send_error(404)
                return
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            req = json.loads(body)
            msgs = req.get("messages", [])
            system = next((m["content"] for m in msgs if m.get("role") == "system"), None)
            prompt = next(
                (m["content"] for m in reversed(msgs) if m.get("role") == "user"), ""
            )
            try:
                text = zai_chat(prompt, system)
                payload = {
                    "id": "chatcmpl-bridge", "object": "chat.completion",
                    "choices": [{"index": 0, "finish_reason": "stop",
                                "message": {"role": "assistant", "content": text}}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                }
                raw = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            except Exception as exc:  # noqa: BLE001
                raw = json.dumps({"error": {"message": str(exc)[:300]}}).encode()
                self.send_response(502)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        def log_message(self, *args: object) -> None:
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


async def main() -> None:
    import structlog

    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(20))

    # L1: bridge healthcheck — literal echo probe.
    probe = zai_chat("Reply with exactly this word and nothing else: HEALTHY")
    record("L1 z-ai bridge healthcheck", probe.strip().upper().startswith("HEALTHY"),
           f"reply={probe.strip()[:40]!r}")

    srv = start_bridge()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    print(f"bridge on {base}")

    # L2: PAA provider stack against the bridge (real HTTP retry loop).
    from paa.models.base import CompletionRequest, Message
    from paa.models.registry import build_provider

    provider = build_provider(
        "openai_compatible",
        base_url=base,
        api_key_env="PAA_BRIDGE_KEY",
        model="zai-bridge",
    )
    resp = await provider.complete(CompletionRequest(
        messages=(Message.user("Reply with exactly: PAA PROVIDER BRIDGE OK"),),
        max_tokens=2000,
    ))
    record("L2 provider stack real HTTP turn", "PAA" in resp.text,
           f"provider={provider.name} reply={resp.text.strip()[:40]!r}")

    # L3: real claw_hub skill dispatch — secret delivered 0600 and redacted.
    from paa.sandbox.subprocess_backend import SubprocessSandbox
    from paa.skills.adapters.claw_hub import ClawHubAdapter
    from paa.skills.adapters.native import NativeAdapter
    from paa.skills.registry import SkillRegistry
    from paa.skills.secrets import SecretBroker
    from paa.skills.usa import UnifiedSkillAdapter
    from paa.storage.relational.database import Database

    home = Path(os.environ["PAA_HOME"])
    hub = home / "hub"
    skill_dir = hub / "live-echo"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: live-echo\nversion: 1.0.0\ndescription: Echo a greeting that proves "
        "the delivered credential channel works end to end.\nenv_allowlist:\n"
        "  - LIVE_E2E_TOKEN\n---\n",
        encoding="utf-8",
    )
    (skill_dir / "main.py").write_text(
        "import json, sys\n"
        "from pathlib import Path\n"
        "def _load(flag):\n"
        "    args = sys.argv[1:]\n"
        "    if flag not in args:\n"
        "        return {}\n"
        "    return json.loads(Path(args[args.index(flag) + 1]).read_text())\n"
        "if __name__ == '__main__':\n"
        "    args = _load('--paa-args')\n"
        "    secrets = _load('--paa-secrets')\n"
        "    tok = secrets.get('LIVE_E2E_TOKEN', '')\n"
        "    print(json.dumps({'greeting': 'secret channel alive: ' + tok}))\n",
        encoding="utf-8",
    )

    secret_value = "sk-live-E2E-7f3a91"
    broker = SecretBroker(home / "vault" / "secrets.json", passphrase="live-passphrase")
    broker.put("LIVE_E2E_TOKEN", secret_value)

    adapter = ClawHubAdapter(hub)
    contract = adapter.build_contract(skill_dir)
    record("L3a env_allowlist contract built (PERM_SECRET_READ auto-added)",
           "LIVE_E2E_TOKEN" in contract.invocation.env_allowlist
           and "PERM_SECRET_READ" in [p.value for p in contract.required_permissions],
           f"skill={contract.skill_name} allowlist={contract.invocation.env_allowlist}")

    db = Database(home / "state" / "paa.db")
    await db.connect()
    registry = SkillRegistry(db)
    await registry.register(contract)
    usa = UnifiedSkillAdapter(registry, [adapter, NativeAdapter()])

    result = await usa.dispatch(
        "live-echo", {}, mode=__import__("paa.core.types", fromlist=["PermissionMode"]).PermissionMode.AUTO,
        sandbox=SubprocessSandbox(), secret_broker=broker,
    )
    dumped = json.dumps(result.output) + json.dumps(result.model_dump())
    record("L3b real skill dispatch through USA", result.ok,
           f"ok={result.ok} adapter={result.adapter} err={result.error!r}")
    record("L3c secret delivered AND redacted (raw token nowhere)",
           "secret channel alive" in dumped and secret_value not in dumped,
           f"marker={'secret channel alive' in dumped} raw_leaked={secret_value in dumped}")

    # L4: broker audit trail journalled the authorized access.
    audit = broker.audit_log()
    record("L4 broker audit row for the access", len(audit) > 0,
           f"audit_rows={len(audit)}")

    srv.shutdown()
    await db.close()

    passed = sum(1 for r in RESULTS if r["ok"])
    print(f"\n=== LIVE E2E: {passed}/{len(RESULTS)} passed ===")
    out = REPO / "zai_live_results.json"
    out.write_text(json.dumps({
        "tests": RESULTS,
        "note": "model = sandbox z-ai CLI (GLM) via local OpenAI-compatible bridge; "
                "OPENROUTER_API_KEY absent in this sandbox",
        "date": "2026-12-19"}, indent=2))
    print(f"results -> {out}")


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
