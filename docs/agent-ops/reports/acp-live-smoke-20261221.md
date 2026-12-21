# Live ACP smoke — Wave 7

The real `AcpClient` driven against a real agent subprocess
(`scripts/acp_stub_agent.py`) under the real `SubprocessSandbox`
containment: real pipes, real JSON-RPC framing, real teardown.
No protocol-level fakes anywhere in this run.

**Result: PASS**

| step | evidence |
|---|---|
| start | real subprocess opened under SubprocessSandbox |
| initialize | handshake pinned v1, capabilities={'loadSession': False} |
| new_session | sessionId='smoke-session-1' |
| prompt+stream | turn one stopReason=end_turn, 1 update(s) reached the sink |
| fs-read-allowed | agent's fs/read_text_file INSIDE the workspace was served over the real wire (agent reported 'inside-read:ok:bytes=15') |
| fs-read-denied | agent's fs/read_text_file OUTSIDE the workspace jail was refused with the typed -32602 (agent reported 'outside-read:refused:code=-32602') |
| close | teardown ladder completed, exit_code=-15, killed_reason='closed' |

What this attests beyond the protocol-level unit tests: the
newline-delimited stdio framing matches the client's reader, the
handshake version pin survives a real agent reply, streamed
`session/update` payloads cross the wire into the sink while a
turn is in flight, a second turn on the same session works, and
the teardown ladder kills the process tree and returns a
`SandboxResult` with an exit code.

Reproduce: `python scripts/acp_live_smoke.py`
