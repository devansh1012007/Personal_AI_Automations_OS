"""A minimal REAL ACP v1 agent: JSON-RPC 2.0, newline-delimited, over stdio.

Speaks exactly the surface ``paa.acp.client.AcpClient`` drives —
``initialize``, ``session/new``, ``session/prompt`` — and, per the
interop spec §10.5 step 6, exercises ONE FILE READ per turn through the
client's mediated ``fs/read_text_file``: the live smoke sends prompt
texts that name the path (``read inside: <path>``) or demand an escape
(``read outside``), and this agent reports what the mediation ACTUALLY
answered — served content or a typed refusal — back through a streamed
``session/update`` before ending the turn. Pure stdlib so the child
needs no package install.
"""

from __future__ import annotations

import json
import sys

PROTOCOL_VERSION = 1
SESSION_ID = "smoke-session-1"


def send_message(message: dict[str, object]) -> None:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def reply(message_id: int, result: dict[str, object]) -> None:
    send_message({"jsonrpc": "2.0", "id": message_id, "result": result})


def reply_error(message_id: int, code: int, message: str) -> None:
    send_message(
        {
            "jsonrpc": "2.0",
            "id": message_id,
            "error": {"code": code, "message": message},
        }
    )


def notify(method: str, params: dict[str, object]) -> None:
    send_message({"jsonrpc": "2.0", "method": method, "params": params})


def mediated_read(path: str) -> dict[str, object]:
    """One agent file read through the client's mediation, answered.

    Sends ``fs/read_text_file`` under an agent-owned string id (the
    client's own request ids are integers), waits for the matching
    response, and returns it verbatim — result or error, whichever the
    mediator decided. The decision belongs to the client; this agent
    only reports it.
    """
    send_message(
        {
            "jsonrpc": "2.0",
            "id": "agent-read-1",
            "method": "fs/read_text_file",
            "params": {"path": path},
        }
    )
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        if message.get("id") == "agent-read-1" and (
            "result" in message or "error" in message
        ):
            return message
    return {"error": {"code": -32000, "message": "the client stopped answering"}}


def handle_prompt(message_id: int, params: dict[str, object]) -> None:
    texts = params.get("prompt") or []
    prompt_text = ""
    if texts and isinstance(texts[0], dict):
        prompt_text = str(texts[0].get("text") or "")
    elif texts and isinstance(texts[0], str):
        prompt_text = texts[0]

    if prompt_text.startswith("read inside:"):
        path = prompt_text[len("read inside:"):].strip()
        outcome = mediated_read(path)
        if "result" in outcome:
            content = str((outcome["result"] or {}).get("content", ""))
            note = f"inside-read:ok:bytes={len(content)}"
        else:
            error = outcome.get("error") or {}
            note = f"inside-read:refused:code={error.get('code')}"
    elif prompt_text == "read outside":
        outcome = mediated_read("/etc/hostname")
        if "result" in outcome:
            note = "outside-read:SERVED:MEDIATION_FAILED"
        else:
            error = outcome.get("error") or {}
            note = f"outside-read:refused:code={error.get('code')}"
    else:
        note = "no-op turn"

    notify(
        "session/update",
        {
            "sessionId": SESSION_ID,
            "update": {
                "sessionUpdate": "agent_message_chunk",
                "content": {"type": "text", "text": note},
            },
        },
    )
    reply(message_id, {"stopReason": "end_turn"})


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        message_id = message.get("id")
        method = message.get("method")
        if message_id is None or method is None:
            continue  # a response to OUR request — the read loop above ate it
        if method == "initialize":
            reply(
                int(message_id),
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "agentCapabilities": {"loadSession": False},
                },
            )
        elif method == "session/new":
            reply(int(message_id), {"sessionId": SESSION_ID})
        elif method == "session/prompt":
            handle_prompt(int(message_id), message.get("params") or {})
        else:
            reply_error(int(message_id), -32601, f"method not found: {method}")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
