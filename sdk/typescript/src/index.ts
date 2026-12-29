/**
 * @paa/pipeline-client — host side of `paa-pipeline/1` in TypeScript.
 * Spawn a child, initialize, run, serve ctx calls, close. NDJSON JSON-RPC 2.0 over stdio;
 * stderr is never protocol. PAA holds the protocol, not the agent (ungranted caps -> -32006).
 */
import { spawn } from "node:child_process";
import { createInterface } from "node:readline";

/** The frozen protocol version (ADR-0055), pinned by test against the Python child SDK. */
export const PROTOCOL_VERSION = "paa-pipeline/1";
export const TOKENS_ENV = "PAA_PIPELINE_TOKENS";

export const INVALID_REQUEST = -32600;
export const METHOD_NOT_FOUND = -32601;
export const INVALID_PARAMS = -32602;
export const INTERNAL_ERROR = -32603;
export const CANCELLED = -32005;
export const CAPABILITY_NOT_GRANTED = -32006;

export const PIPELINE_METHODS = {
  initialize: "pipeline.initialize",
  run: "pipeline.run",
  cancel: "pipeline.cancel",
  shutdown: "pipeline.shutdown",
} as const;

export const CTX_METHODS = [
  "ctx.think", "ctx.call_agent", "ctx.use_skill", "ctx.recall", "ctx.remember",
  "ctx.gate", "ctx.plan.submit", "ctx.policy.check", "ctx.commit", "ctx.sub_run",
  "ctx.effects.declare", "ctx.now", "ctx.random", "ctx.progress",
] as const;

export type CtxMethod = (typeof CTX_METHODS)[number];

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

export class RpcError extends Error {
  constructor(readonly code: number, readonly message: string, readonly data?: unknown) {
    super(`[${code}] ${message}`);
    this.name = "RpcError";
  }
}

/** Raised when the pipeline child exits or its stdio pipe fails while requests are in flight. */
export class ConnectionError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ConnectionError";
  }
}

export type CtxHandler = (
  method: CtxMethod,
  params: Record<string, unknown>,
  token: string | undefined,
) => Promise<unknown> | unknown;

export interface SpawnOptions {
  /** Any `paa-pipeline/1` child: a module that calls `paa_pipeline.client.serve()`. */
  command: string[];
  /** Capability tokens, delivered out of band via PAA_PIPELINE_TOKENS — never on the wire. */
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
  private exitReason?: string;

  private constructor(child: ReturnType<typeof spawn>) {
    this.child = child;
    this.exited = new Promise<number>((resolve) => {
      child.once("close", (code, signal) => {
        this.failPending(`child exited (${signal ?? code ?? -1})`);
        resolve(code ?? -1);
      });
      child.on("error", (err) => {
        this.failPending(`child process error: ${err.message}`);
        resolve(-1);
      });
    });
    // Tradeoff: rejects immediately on exit before stdout finishes draining at close.
    child.once("exit", (code, signal) => this.failPending(`child exited (${signal ?? code ?? -1})`));
    child.stdin?.on("error", (err) => this.failPending(`stdin error: ${err.message}`));
    child.stdout?.on("error", (err) => this.failPending(`stdout error: ${err.message}`));
    if (child.stdout) createInterface({ input: child.stdout }).on("line", (line) => this.dispatch(line));
    // The child's logs: not the protocol — a stderr fault must not fail pending requests.
    child.stderr?.on("error", () => undefined);
    child.stderr?.on("data", () => undefined);
  }

  private failPending(reason: string): void {
    if (this.exitReason === undefined) this.exitReason = reason;
    const error = new ConnectionError(this.exitReason);
    for (const pending of this.pending.values()) pending.reject(error);
    this.pending.clear();
  }

  private writeFrame(frame: Record<string, unknown>): void {
    const stdin = this.child.stdin;
    if (this.exitReason !== undefined || !stdin || stdin.destroyed || stdin.writableEnded) return;
    const payload = `${JSON.stringify(frame)}\n`; // outside catch: bad frame must not kill child
    try {
      stdin.write(payload, (err) => {
        if (err) this.failPending(`stdin write error: ${err.message}`);
      });
    } catch (err) {
      this.failPending(`stdin write error: ${(err as Error).message}`);
    }
  }

  static spawn(options: SpawnOptions): PipelineClient {
    const [bin, ...args] = options.command;
    const child = spawn(bin, args, {
      cwd: options.cwd,
      // Tokens travel out of band — the env var the child reads at initialize; never on the wire, never in a log.
      env: { ...(options.env ?? process.env), [TOKENS_ENV]: JSON.stringify(options.tokens ?? {}) },
      stdio: ["pipe", "pipe", "pipe"],
    });
    return new PipelineClient(child);
  }

  /** One host→child request; fails fast with ConnectionError if the child has exited or dies mid-run. */
  private request(method: string, params: Record<string, unknown>): Promise<Record<string, unknown>> {
    if (this.exitReason !== undefined) return Promise.reject(new ConnectionError(this.exitReason));
    const stdin = this.child.stdin;
    if (!stdin || stdin.destroyed || stdin.writableEnded) {
      return Promise.reject(new ConnectionError("child stdin is closed"));
    }
    const id = this.nextId++;
    return new Promise<Record<string, unknown>>((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      try {
        this.writeFrame({ jsonrpc: "2.0", id, method, params });
      } catch (err) {
        this.pending.delete(id);
        reject(err as Error);
      }
    });
  }

  async initialize(task?: Record<string, unknown>, params?: Record<string, unknown>): Promise<InitializeResult> {
    const reply = await this.request(PIPELINE_METHODS.initialize, {
      protocol: PROTOCOL_VERSION, task: task ?? {}, params: params ?? {}, resume: {},
    });
    if (reply.error) throw rpcErrorOf(reply);
    return reply.result as InitializeResult;
  }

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

  async cancel(): Promise<void> { await this.call(PIPELINE_METHODS.cancel); }

  /** Graceful close: shutdown request, then wait for the child to exit. */
  async shutdown(): Promise<number> {
    try { await this.call(PIPELINE_METHODS.shutdown); } catch {}
    this.child.stdin?.end();
    return this.exited;
  }

  /** Hard close: kill the child (the host-side answer to a wedged run) and wait. */
  async kill(): Promise<number> {
    this.child.kill();
    return this.exited;
  }

  async call(method: string, params: Record<string, unknown> = {}): Promise<unknown> {
    const reply = await this.request(method, params);
    if (reply.error) throw rpcErrorOf(reply);
    return reply.result;
  }

  private dispatch(line: string): void {
    const text = line.trim();
    if (!text) return;
    let message: Record<string, unknown>;
    // The protocol's frames are JSON; junk is not ours to answer.
    try { message = JSON.parse(text) as Record<string, unknown>; } catch { return; }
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
    this.writeFrame(reply);
  }
}
