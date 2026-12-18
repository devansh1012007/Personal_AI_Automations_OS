/**
 * @paa/pipeline-client — the host side of `paa-pipeline/1` in TypeScript.
 *
 * Spawn a pipeline child, initialize it, drive one run, serve the ctx calls the
 * child makes, and close. The wire is what `paa_pipeline.client` (the
 * Python child SDK) speaks, byte for byte: newline-delimited JSON-RPC 2.0,
 * UTF-8, one message per line; request ids are small integers, monotonic
 * per direction, the two id spaces independent. stderr is never protocol.
 *
 * The honest boundary: **PAA holds the protocol, not the agent.** The frozen
 * v1 contract is pinned by test against the Python side; the host serves the
 * ctx surface it grants and never widens it (an ungranted capability answers
 * -32006).
 */
import { spawn } from "node:child_process";
import { createInterface } from "node:readline";

/** The frozen protocol version (ADR-0055). Pinned by test against the Python child SDK. */
export const PROTOCOL_VERSION = "paa-pipeline/1";

/** The env var the launcher delivers capability tokens in: one JSON object, capability name → opaque token. */
export const TOKENS_ENV = "PAA_PIPELINE_TOKENS";

/** JSON-RPC reserved + pipeline-platform error codes the host side emits or recognises. */
export const INVALID_REQUEST = -32600;
export const METHOD_NOT_FOUND = -32601;
export const INVALID_PARAMS = -32602;
export const INTERNAL_ERROR = -32603;
export const CANCELLED = -32005;
export const CAPABILITY_NOT_GRANTED = -32006;

/** The host→child methods, exactly as the Python child SDK answers them. */
export const PIPELINE_METHODS = {
  initialize: "pipeline.initialize",
  run: "pipeline.run",
  cancel: "pipeline.cancel",
  shutdown: "pipeline.shutdown",
} as const;

/** The child→host ctx methods, exactly as the Python child SDK issues them. */
export const CTX_METHODS = [
  "ctx.think", "ctx.call_agent", "ctx.use_skill", "ctx.recall", "ctx.remember",
  "ctx.gate", "ctx.plan.submit", "ctx.policy.check", "ctx.commit", "ctx.sub_run",
  "ctx.effects.declare", "ctx.now", "ctx.random", "ctx.progress",
] as const;

export type CtxMethod = (typeof CTX_METHODS)[number];

/** The final result a run answers with (the closed status vocabulary is the protocol's). */
export interface FinalResult {
  status: "completed" | "failed" | "needs_human";
  summary?: string;
  metrics?: Record<string, unknown>;
  artifacts?: Array<{ kind: string; sha256?: string }>;
  effects?: unknown;
}

export interface InitializeResult {
  ok: boolean;
  name: string;
  version: string;
}

/** One error the host refused or the child failed with; `code` is the wire error code. */
export class RpcError extends Error {
  constructor(
    readonly code: number,
    readonly message: string,
    readonly data?: unknown,
  ) {
    super(`[${code}] ${message}`);
    this.name = "RpcError";
  }
}

/** Serves the child's ctx calls. `token === undefined` means the capability was not granted. */
export type CtxHandler = (
  method: CtxMethod,
  params: Record<string, unknown>,
  token: string | undefined,
) => Promise<unknown> | unknown;

export interface SpawnOptions {
  /** The child command: any `paa-pipeline/1` child (a `python -m paa.pipeline serve`-style host, or your own `serve()` entry). */
  command: string[];
  /** Capability tokens, delivered out of band via PAA_PIPELINE_TOKENS (never on the wire). */
  tokens?: Record<string, string>;
  cwd?: string;
  env?: NodeJS.ProcessEnv;
}

type Pending = { resolve: (m: Record<string, unknown>) => void; reject: (e: Error) => void };

function errorOf(id: number, code: number, message: string, data?: unknown) {
  const error: Record<string, unknown> = { code, message };
  if (data !== undefined) error.data = data;
  return { jsonrpc: "2.0", id, error };
}

function rpcErrorOf(reply: Record<string, unknown>): RpcError {
  const error = (reply.error ?? {}) as Record<string, unknown>;
  return new RpcError(Number(error.code ?? INTERNAL_ERROR), String(error.message ?? ""), error.data);
}

export class PipelineClient {
  private child;
  private pending = new Map<number, Pending>();
  private nextId = 0;
  private ctxHandler?: CtxHandler;
  private exited: Promise<number>;

  private constructor(child: ReturnType<typeof spawn>) {
    this.child = child;
    this.exited = new Promise<number>((resolve) => {
      child.on("close", (code) => resolve(code ?? -1));
    });
    createInterface({ input: child.stdout! }).on("line", (line) => this.dispatch(line));
    child.stderr?.on("data", () => undefined); // the child's logs: not the protocol
  }

  /**
   * Spawn the child and start reading its wire. The command is any
   * `paa-pipeline/1` child — a `python -m paa.pipeline serve`-style host,
   * or your own module that calls `paa_pipeline.client.serve()`.
   */
  static spawn(options: SpawnOptions): PipelineClient {
    const [bin, ...args] = options.command;
    const child = spawn(bin, args, {
      cwd: options.cwd,
      // The tokens travel out of band, in the env var the child SDK
      // reads at initialize — never on the wire, never in a log.
      env: {
        ...(options.env ?? process.env),
        [TOKENS_ENV]: JSON.stringify(options.tokens ?? {}),
      },
      stdio: ["pipe", "pipe", "pipe"],
    });
    return new PipelineClient(child);
  }

  /** One host→child request; resolves with the reply frame (result or error inside). */
  private request(method: string, params: Record<string, unknown>): Promise<Record<string, unknown>> {
    const id = this.nextId++;
    let resolve!: (m: Record<string, unknown>) => void;
    let reject!: (e: Error) => void;
    const promise = new Promise<Record<string, unknown>>((res, rej) => {
      resolve = res;
      reject = rej;
    });
    this.pending.set(id, { resolve, reject });
    this.child.stdin!.write(`${JSON.stringify({ jsonrpc: "2.0", id, method, params })}\n`);
    return promise;
  }

  /** The handshake: pins the protocol major; a mismatching child is refused here, at wiring time. */
  async initialize(task?: Record<string, unknown>, params?: Record<string, unknown>): Promise<InitializeResult> {
    const reply = await this.request(PIPELINE_METHODS.initialize, {
      protocol: PROTOCOL_VERSION,
      task: task ?? {},
      params: params ?? {},
      resume: {},
    });
    if (reply.error) throw rpcErrorOf(reply);
    return reply.result as InitializeResult;
  }

  /** Drive one run to its final result, serving ctx calls through `ctx` while it runs. */
  async run(ctx?: CtxHandler): Promise<FinalResult> {
    this.ctxHandler = ctx;
    try {
      const reply = await this.request(PIPELINE_METHODS.run, {});
      if (reply.error) throw rpcErrorOf(reply);
      return reply.result as FinalResult;
    } finally {
      this.ctxHandler = undefined;
    }
  }

  /** Cancel the in-flight run; the child answers it with the -32005 error. */
  async cancel(): Promise<void> {
    await this.call(PIPELINE_METHODS.cancel);
  }

  /** Graceful close: shutdown request, then wait for the child to exit. */
  async shutdown(): Promise<number> {
    try {
      await this.call(PIPELINE_METHODS.shutdown);
    } catch {
    }
    this.child.stdin?.end();
    return this.exited;
  }

  /** Hard close: kill the child (the host-side answer to a wedged run) and wait. */
  async kill(): Promise<number> {
    this.child.kill();
    return this.exited;
  }

  /** A raw call — the escape hatch for additive v1 methods; the shaped verbs above prefer. */
  async call(method: string, params: Record<string, unknown> = {}): Promise<unknown> {
    const reply = await this.request(method, params);
    if (reply.error) throw rpcErrorOf(reply);
    return reply.result;
  }

  /** Route one inbound line: a reply to a host request, or a child request to serve. */
  private dispatch(line: string): void {
    const text = line.trim();
    if (!text) return;
    let message: Record<string, unknown>;
    try {
      message = JSON.parse(text) as Record<string, unknown>;
    } catch {
      return; // the protocol's frames are JSON; junk is not ours to answer
    }
    if (typeof message.id !== "number") return;
    if (typeof message.method === "string") {
      void this.serve(message as { id: number; method: string });
      return;
    }
    const pending = this.pending.get(message.id);
    if (pending) {
      this.pending.delete(message.id);
      pending.resolve(message);
    }
  }

  /** Serve one child ctx request: the handler, or the honest refusal the protocol names. */
  private async serve(message: { id: number; method: string }): Promise<void> {
    const params = (message.params ?? {}) as Record<string, unknown>;
    const token = typeof params.token === "string" ? params.token : undefined;
    let reply: Record<string, unknown>;
    if (!this.ctxHandler) {
      reply = errorOf(message.id, INVALID_REQUEST, "no run is active on this host");
    } else if (!CTX_METHODS.includes(message.method as CtxMethod)) {
      reply = errorOf(message.id, METHOD_NOT_FOUND, `unknown method ${JSON.stringify(message.method)}`);
    } else {
      try {
        const result = await this.ctxHandler(message.method as CtxMethod, params, token);
        reply = { jsonrpc: "2.0", id: message.id, result: result ?? null };
      } catch (error) {
        reply = error instanceof RpcError
          ? errorOf(message.id, error.code, error.message, error.data)
          : errorOf(message.id, INTERNAL_ERROR, `internal error: ${(error as Error).name}`);
      }
    }
    this.child.stdin!.write(`${JSON.stringify(reply)}\n`);
  }
}
