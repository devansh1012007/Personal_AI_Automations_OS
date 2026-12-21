"""A minimal REAL ACP v1 agent: JSON-RPC 2.0, newline-delimited, over stdio.

Speaks exactly the surface ``paa.acp.client.AcpClient`` drives —
``initialize``, ``session/new``, ``session/prompt`` (one streamed
``session/update``, then ``end_turn``) — and answers nothing else (the
honest -32601). Pure stdlib so the child needs no package install.
"""

from __future__ import annotations

import json
import sys

PROTOCOL_VERSION = 1
SESSION_ID = "smoke-session-1"


def reply(message_id: int, result: dict[str, object]) -> None:
    sys.stdout.write(
        json.dumps({"jsonrpc": "2.0", "id": message_id, "result": result}) + "\n"
    )


def reply_error(message_id: int, code: int, message: str) -> None:
    sys.stdout.write(
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": message_id,
                "error": {"code": code, "message": message},
            }
        )
        + "\n"
    )


def notify(method: str, params: dict[str, object]) -> None:
    sys.stdout.write(
        json.dumps({"jsonrpc": "2.0", "method": method, "params": params}) + "\n"
    )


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
            continue  # a response or notification aimed at us — nothing to do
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
            # One streamed update, then the turn ends. The update's shape is
            # the agent's choice; the client only forwards it to the sink.
            notify(
                "session/update",
                {
                    "sessionId": SESSION_ID,
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {
                            "type": "text",
                            "text": "smoke agent saw the prompt",
                        },
                    },
                },
            )
            reply(int(message_id), {"stopReason": "end_turn"})
        else:
            reply_error(int(message_id), -32601, f"method not found: {method}")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
