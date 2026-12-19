# ADR-0063: MCP streamable-HTTP transport — remote servers attach without a local shim

- **Status:** Accepted (2026-12-19)
- **Context:** The MCP adapter spoke JSON-RPC only over a spawned child's stdio
  (`MCPClient` in `src/paa/skills/adapters/mcp.py`). That wire reaches servers you
  can spawn — a local binary under a sandbox session — and nothing else: hosted
  remote MCP servers, which are most of the MCP ecosystem, could not attach at
  all. The repo's approved design already put HTTP-transport MCP in scope:
  `docs/MCP_AND_PLUGINS.md:855` opens §3.13 ("HTTP-transport MCP: a different
  containment model") and `docs/MCP_AND_PLUGINS.md:857` records Decision 7
  ("HTTP-transport MCP is in scope"). The same plan called the client stdio-only
  and listed streamable HTTP as new code (`docs/MCP_AND_PLUGINS.md:906`), so the
  gap was acknowledged, not accidental.
- **Decision:**
  1. **One wire addition, no new provider.** `SkillInvocation` gained
     `server_url` (`src/paa/skills/contracts.py:507`); `None` — the default on
     old rows — keeps stdio transport. The validator lives beside the field
     (`src/paa/skills/contracts.py:512`) and enforces: https required; plain
     `http` only for literal loopback hosts (`127.*`, `localhost`, `::1`) as a
     dev/tests affordance; fragments and userinfo refused
     (`src/paa/skills/contracts.py:530`). The rationale is recorded in the
     validator's own docstring: the URL rides a persisted registry row writable
     through the chat surface, so it is attacker-influenceable in the
     single-user threat model and https is load-bearing proof of transport
     integrity.
  2. **HTTP mode in `MCPClient`.** Every conversation message is one POST with
     `Accept: application/json, text/event-stream`
     (`src/paa/skills/adapters/mcp.py:647`); responses are parsed as a single
     JSON body or an SSE stream of `data:` frames, capped at 4 MiB
     (`_MAX_HTTP_BODY`, `src/paa/skills/adapters/mcp.py:218`) — the same figure
     the stdio side caps a `Content-Length` body at, so neither transport can
     pin host memory. `Mcp-Session-Id` is captured at `initialize`
     (`src/paa/skills/adapters/mcp.py:605`) and echoed on every later POST of
     that session.
  3. **No server-initiated requests.** The GET stream is refused — the plan's
     recorded §7B decision, restated in the module docstring
     (`src/paa/skills/adapters/mcp.py:126`): this runtime is the sole
     initiator, so a client-side GET stream would exist only to receive
     requests this client refuses to service anyway. Only the POST reply
     stream is read.
  4. **Redirects are not followed** (`follow_redirects=False`,
     `src/paa/skills/adapters/mcp.py:664`): a 3xx would silently move the
     bearer token to a destination the validator never checked
     (`src/paa/skills/adapters/mcp.py:627`). TLS verification stays on.
  5. **The bearer token is a secret *name*, resolved host-side.** It is
     configured as a name and resolved through the bound SecretBroker /
     SecretProvider at invoke time (`src/paa/skills/adapters/base.py:46`
     defines the narrowed `SecretProvider` protocol adapters receive); the
     value is never stored in the registry row and never logged. Bearer-declaring
     contracts add `PERM_SECRET_READ` to their required permissions
     (`src/paa/core/types.py:760`), so the existing permission-mode gates apply
     unchanged.
  6. **Containment honesty.** HTTP mode never opens a sandbox session — there
     is no local process — but the bound-sandbox requirement and the
     `[SANDBOX_RUN, NET_EGRESS]` permission set stay, so the permission gates
     (LOCKDOWN refuses `NET_EGRESS`) remain in force
     (`src/paa/skills/adapters/mcp.py:143` names it: an HTTP tool executes
     outside sandbox containment *by construction*, which is exactly why the
     manifest leg still demands the permission). Remote execution is outside
     the sandbox by nature, and this ADR says so rather than pretending the
     container wall covers it.
- **Consequences:** Remote MCP endpoints attach without a local shim. No
  server-initiated requests exist (recorded as a follow-up in the plan, §7B).
  The URL rides a registry column and is trusted under the single-user threat
  model — tamper-with-own-db is out of scope, the same as any contract row.
  The stdio transport is byte-identical to what shipped before; every
  addition is behind the `server_url` field's `None` default.
- **References:** `docs/MCP_AND_PLUGINS.md` §3.13 (Decision 7, §7B, H4);
  ADR-0024 (the socket/containment lineage); ADR-0064 (the secret channel the
  bearer resolution rides).
