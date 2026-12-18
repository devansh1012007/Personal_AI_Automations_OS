# @paa/pipeline-client

The host-side TypeScript client for the frozen `paa-pipeline/1` protocol:
spawn a pipeline child over stdio, initialize it, drive one run, serve
its `ctx.*` calls, close gracefully.

```ts
import { PipelineClient, PROTOCOL_VERSION } from "@paa/pipeline-client";

const client = PipelineClient.spawn({
  command: ["python", "-m", "my_pipeline_module"], // any paa-pipeline/1 child
  tokens: { think: "<run token>" },                // out of band via PAA_PIPELINE_TOKENS
});
await client.initialize({ goal: "write the tests" });
const result = await client.run(async (method, params, token) => {
  if (token === undefined) throw new RpcError(-32006, "capability is not granted to this run");
  if (method === "ctx.now") return new Date().toISOString();
  throw new RpcError(-32006, "capability is not granted to this run");
});
await client.shutdown();
```

The wire mirrors `src/paa_pipeline/client.py` exactly: newline-delimited
JSON-RPC 2.0, one message per line, `protocol` pinned at
`paa-pipeline/1`, tokens out of band, ids monotonic per direction. The
protocol constants and error codes (`-32006` included) are pinned by a
Python test against the Python SDK, so the two sides cannot drift.

**The honest boundary: PAA holds the protocol, not the agent.** This SDK
knows what a pipeline child may call and in what shape; it knows nothing
about what a pipeline child *is*. It serves the ctx surface you grant,
answers an ungranted capability with `-32006`, and never widens the
contract for a child that asks nicely.

No runtime dependencies. Build with `npm run build` (TypeScript only;
`dist/` is not checked in).
