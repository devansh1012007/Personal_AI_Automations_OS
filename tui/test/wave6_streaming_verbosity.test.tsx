import { describe, expect, test } from "bun:test";
import { testRender } from "@opentui/solid";
import { ControlPlaneClient } from "../src/bridge/client";
import type {
  ChatTurnResponse,
  TranscriptMessage,
  TurnStreamEvent,
} from "../src/bridge/types";
import { parseSlashInput } from "../src/commands/registry";
import { ErrorPanel, WarningPanel } from "../src/components/ErrorWarningPanel";
import { StatusFooter } from "../src/components/StatusFooter";
import { TranscriptPane } from "../src/components/TranscriptPane";
import { createControlPlaneStore } from "../src/state/store";
import { App } from "../src/App";

function findTextCoords(
  frame: string,
  needle: string,
): { x: number; y: number } {
  const lines = frame.split("\n");
  for (let y = 0; y < lines.length; y++) {
    const x = lines[y]!.indexOf(needle);
    if (x >= 0) {
      return { x: x + Math.floor(needle.length / 2), y };
    }
  }
  throw new Error(`Could not find "${needle}" in frame:\n${frame}`);
}

function createNdjsonResponse(events: TurnStreamEvent[]): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const ev of events) {
        controller.enqueue(encoder.encode(`${JSON.stringify(ev)}\n`));
      }
      controller.close();
    },
  });
  return new Response(stream, {
    status: 200,
    headers: { "Content-Type": "application/x-ndjson" },
  });
}

function makeMockClient(overrides?: Partial<ControlPlaneClient>): ControlPlaneClient {
  const base = {
    connectStream: () => {},
    disconnect: () => {},
    getStatus: async () => ({
      app_name: "PAA",
      version: "0.6.0",
      connection_status: "connected",
      project_name: "demo",
      repo_root: "/repo",
      git_branch: "main",
      active_model: "echo",
      active_provider: "echo",
      active_agent: "News AI",
      permission_policy: "ASK",
      context_tokens_used: 10,
      context_tokens_limit: 1000,
      pending_gates_count: 0,
      active_tasks_count: 0,
    }),
    getDashboard: async () => ({ tasks: [] }),
    listWorkspaceFiles: async () => ({ files: [] }),
    getSkillsCatalog: async () => ({ skills: [] }),
    createSession: async () => ({
      session_id: "sess-1",
      name: "News AI",
      scope: "global",
      status: "active",
      model: "echo",
      turns_completed: 0,
      tokens_consumed: 0,
      created_at: null,
    }),
    sendTurn: async (
      sessionId: string,
      message: string,
    ): Promise<ChatTurnResponse> => ({
      session_id: sessionId,
      turn_id: "t-1",
      status: "completed",
      reply: `echo:${message}`,
      error: null,
      tokens_consumed: 5,
      bundle_tokens: 15,
      token_ceiling: 1000,
      session_name: "News AI",
      duration_ms: 42,
    }),
  };
  return { ...base, ...overrides } as unknown as ControlPlaneClient;
}

describe("Wave 6C: TranscriptVerbosity & slash registry", () => {
  const sampleMessages: TranscriptMessage[] = [
    {
      id: "sys-routine",
      role: "system",
      author: "SYSTEM",
      content: "Routine heartbeat ok",
      timestamp: "10:00:00",
      sequence_id: 1,
    },
    {
      id: "sys-err",
      role: "system",
      author: "ERROR",
      content: "Disk quota exceeded",
      timestamp: "10:00:01",
      failed: true,
      severity: "error",
      retryPrompt: "retry me",
      sequence_id: 2,
    },
    {
      id: "asst-1",
      role: "assistant",
      author: "PAA",
      content: "All checks completed.",
      timestamp: "10:00:02",
      duration_ms: 321,
      sequence_id: 3,
      tool_cards: [
        {
          id: "tc-ok",
          tool_name: "read_file",
          status: "success",
          summary: "Loaded README.md contents cleanly",
          duration_ms: 12,
          collapsed: true,
        },
        {
          id: "tc-fail",
          tool_name: "run_tests",
          status: "error",
          summary: "1 test failed",
          duration_ms: 99,
          collapsed: true,
        },
      ],
    },
  ];

  test("compact hides routine system messages and non-error tool cards", async () => {
    const setup = await testRender(
      () => <TranscriptPane messages={sampleMessages} verbosity="compact" />,
      { width: 100, height: 30 },
    );
    await setup.renderOnce();
    const frame = setup.captureCharFrame();
    expect(frame).not.toContain("Routine heartbeat ok");
    expect(frame).toContain("Disk quota exceeded");
    expect(frame).toContain("run_tests");
    expect(frame).not.toContain("read_file");
    setup.renderer.destroy();
  });

  test("normal shows routine system messages and collapsed tool cards", async () => {
    const setup = await testRender(
      () => <TranscriptPane messages={sampleMessages} verbosity="normal" />,
      { width: 100, height: 30 },
    );
    await setup.renderOnce();
    const frame = setup.captureCharFrame();
    expect(frame).toContain("Routine heartbeat ok");
    expect(frame).toContain("read_file");
    expect(frame).toContain("▸");
    setup.renderer.destroy();
  });

  test("detailed auto-expands tool cards and shows duration_ms", async () => {
    const setup = await testRender(
      () => <TranscriptPane messages={sampleMessages} verbosity="detailed" />,
      { width: 100, height: 30 },
    );
    await setup.renderOnce();
    const frame = setup.captureCharFrame();
    expect(frame).toContain("read_file");
    expect(frame).toContain("321ms");
    expect(frame).toContain("▾");
    setup.renderer.destroy();
  });

  test("debug displays sequence/id/role metadata", async () => {
    const setup = await testRender(
      () => <TranscriptPane messages={sampleMessages} verbosity="debug" />,
      { width: 120, height: 30 },
    );
    await setup.renderOnce();
    const frame = setup.captureCharFrame();
    expect(frame).toContain("[seq:3 id:asst-1 role:assistant]");
    expect(frame).toContain("[seq:1 id:sys-routine role:system]");
    setup.renderer.destroy();
  });

  test("/verbosity, /v, and /retry parse via slash registry", () => {
    expect(parseSlashInput("/verbosity debug").matchedDef?.name).toBe("/verbosity");
    expect(parseSlashInput("/v compact").matchedDef?.name).toBe("/verbosity");
    expect(parseSlashInput("/retry").matchedDef?.name).toBe("/retry");
  });

  test("store cycleTranscriptVerbosity cycles through all 4 levels", () => {
    const store = createControlPlaneStore();
    expect(store.state.transcriptVerbosity).toBe("normal");
    expect(store.cycleTranscriptVerbosity()).toBe("detailed");
    expect(store.cycleTranscriptVerbosity()).toBe("debug");
    expect(store.cycleTranscriptVerbosity()).toBe("compact");
    expect(store.cycleTranscriptVerbosity()).toBe("normal");
  });
});

describe("Wave 6C: Streaming renderer, Error/Warning panels & StatusFooter", () => {
  test("TranscriptPane shows THINKING... when streaming empty and STREAMING... with deltas", async () => {
    const store = createControlPlaneStore();
    store.appendMessage({
      id: "stream-1",
      role: "assistant",
      author: "PAA",
      content: "",
      timestamp: "10:01:00",
      streaming: true,
    });

    const setup = await testRender(
      () => <TranscriptPane messages={store.state.messages} />,
      { width: 100, height: 24 },
    );
    await setup.renderOnce();
    expect(setup.captureCharFrame()).toContain("THINKING...");

    store.appendMessageDelta("stream-1", "Hello ");
    store.appendMessageDelta("stream-1", "world");
    await setup.renderOnce();
    const mid = setup.captureCharFrame();
    expect(mid).toContain("STREAMING...");
    expect(mid).toContain("Hello world");

    store.finalizeStreamingMessage("stream-1", { duration_ms: 250 });
    await setup.renderOnce();
    const done = setup.captureCharFrame();
    expect(done).not.toContain("STREAMING...");
    expect(done).toContain("250ms");
    setup.renderer.destroy();
  });

  test("ErrorPanel and WarningPanel sanitize ANSI controls and expose Retry/Copy", async () => {
    let retried = 0;
    let copied = "";
    const setup = await testRender(
      () => (
        <box flexDirection="column" width="100%">
          <ErrorPanel
            title="Turn"
            message={"Boom \x1b[31mred\x1b[0m"}
            onRetry={() => {
              retried += 1;
            }}
            onCopy={(text) => {
              copied = text;
            }}
          />
          <WarningPanel title="Attach" message={"Missing \x1b[33mfile\x1b[0m"} />
        </box>
      ),
      { width: 100, height: 20 },
    );
    await setup.renderOnce();
    const frame = setup.captureCharFrame();
    expect(frame).toContain("ERROR");
    expect(frame).toContain("WARNING");
    expect(frame).toContain("Boom red");
    expect(frame).toContain("Missing file");
    expect(frame).not.toContain("\x1b[");

    const retryPos = findTextCoords(frame, "[Retry]");
    await setup.mockMouse.click(retryPos.x, retryPos.y);
    const copyPos = findTextCoords(frame, "[Copy]");
    await setup.mockMouse.click(copyPos.x, copyPos.y);
    expect(retried).toBe(1);
    expect(copied).toContain("Boom red");
    setup.renderer.destroy();
  });

  test("StatusFooter displays execution state, detail, [Stop] when busy, and verbosity badge", async () => {
    let stopped = 0;
    const setup = await testRender(
      () => (
        <StatusFooter
          tokensUsed={120}
          tokensLimit={1000}
          breakpoint="standard"
          pendingGatesCount={0}
          activeTasksCount={1}
          executionState="executing"
          executionDetail="Streaming..."
          verbosity="detailed"
          onStop={() => {
            stopped += 1;
          }}
        />
      ),
      { width: 120, height: 6 },
    );
    await setup.renderOnce();
    const frame = setup.captureCharFrame();
    expect(frame).toContain("EXECUTING");
    expect(frame).toContain("Streaming...");
    expect(frame).toContain("[Stop]");
    expect(frame).toContain("verb:detailed");

    const stopPos = findTextCoords(frame, "[Stop]");
    await setup.mockMouse.click(stopPos.x, stopPos.y);
    expect(stopped).toBe(1);
    setup.renderer.destroy();
  });
});

describe("Wave 6C: ControlPlaneClient attachments & NDJSON streaming", () => {
  test("sendTurn sends attachments only when provided", async () => {
    const bodies: string[] = [];
    const fetchImpl = (async (_input: RequestInfo | URL, init?: RequestInit) => {
      bodies.push(String(init?.body ?? ""));
      return new Response(
        JSON.stringify({
          session_id: "s-1",
          turn_id: "t-1",
          status: "completed",
          reply: "ok",
          error: null,
          tokens_consumed: 1,
          bundle_tokens: 1,
          token_ceiling: 100,
          session_name: null,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }) as typeof fetch;

    const client = new ControlPlaneClient({
      baseUrl: "http://127.0.0.1:8765",
      token: "tok",
      fetchImpl,
    });

    await client.sendTurn("s-1", "plain");
    await client.sendTurn("s-1", "with files", ["src/a.ts", "README.md"]);
    expect(JSON.parse(bodies[0]!)).toEqual({ message: "plain" });
    expect(JSON.parse(bodies[1]!)).toEqual({
      message: "with files",
      attachments: ["src/a.ts", "README.md"],
    });
  });

  test("sendTurnStream parses NDJSON events incrementally and forwards attachments", async () => {
    let capturedUrl = "";
    let capturedBody = "";
    const fetchImpl = (async (input: RequestInfo | URL, init?: RequestInit) => {
      capturedUrl = String(input);
      capturedBody = String(init?.body ?? "");
      return createNdjsonResponse([
        {
          type: "turn.started",
          session_id: "s-1",
          turn_id: "t-9",
          attachments_applied: ["notes.md"],
        },
        { type: "turn.state", state: "thinking", detail: "Reasoning" },
        { type: "turn.delta", delta: "Hel" },
        { type: "turn.delta", delta: "lo!" },
        {
          type: "turn.completed",
          response: {
            session_id: "s-1",
            turn_id: "t-9",
            status: "completed",
            reply: "Hello!",
            error: null,
            tokens_consumed: 4,
            bundle_tokens: 12,
            token_ceiling: 1000,
            session_name: "News AI",
            duration_ms: 88,
            attachments_applied: ["notes.md"],
          },
        },
      ]);
    }) as typeof fetch;

    const client = new ControlPlaneClient({
      baseUrl: "http://127.0.0.1:8765",
      token: "tok",
      fetchImpl,
    });

    const received: TurnStreamEvent[] = [];
    const result = await client.sendTurnStream("s-1", "hi", {
      attachments: ["notes.md"],
      onEvent: (ev) => received.push(ev),
    });

    expect(capturedUrl).toBe("http://127.0.0.1:8765/chat/sessions/s-1/turns/stream");
    expect(JSON.parse(capturedBody)).toEqual({
      message: "hi",
      attachments: ["notes.md"],
    });
    expect(received.map((e) => e.type)).toEqual([
      "turn.started",
      "turn.state",
      "turn.delta",
      "turn.delta",
      "turn.completed",
    ]);
    expect(result.reply).toBe("Hello!");
    expect(result.duration_ms).toBe(88);
  });
});

describe("Wave 6C: App integration (Esc abort, /retry, attachment preservation, /verbosity)", () => {
  test("Esc aborts active streaming turn and marks state CANCELLED while preserving attachments", async () => {
    let signalAborted = false;
    let resolveStarted!: () => void;
    const started = new Promise<void>((r) => {
      resolveStarted = r;
    });

    const client = makeMockClient({
      sendTurnStream: async (_sid, _msg, opts) => {
        resolveStarted();
        return new Promise<ChatTurnResponse>((_resolve, reject) => {
          opts.signal?.addEventListener("abort", () => {
            signalAborted = true;
            reject(new DOMException("Aborted", "AbortError"));
          });
        });
      },
    });

    const setup = await testRender(
      () => (
        <App
          client={client}
          initialState={{
            sessionId: "sess-1",
            attachments: [
              { id: "att-1", label: "spec.md", path: "/repo/spec.md", kind: "file" },
            ],
          }}
        />
      ),
      { width: 120, height: 32 },
    );
    await setup.renderOnce();

    setup.mockInput.typeText("Run long task");
    setup.mockInput.pressEnter();
    await started;
    await setup.renderOnce();

    setup.mockInput.pressEscape();
    await new Promise((r) => setTimeout(r, 20));
    await setup.renderOnce();

    expect(signalAborted).toBe(true);
    const frame = setup.captureCharFrame();
    expect(frame).toContain("CANCELLED");
    expect(frame).toContain("spec.md");
    setup.renderer.destroy();
  });

  test("failed turn preserves attachments, renders ErrorPanel [Retry], and /retry re-sends with attachments", async () => {
    const calls: Array<{ msg: string; attachments?: string[] }> = [];
    let shouldFail = true;

    const client = makeMockClient({
      sendTurnStream: async (sid, msg, opts) => {
        calls.push({ msg, attachments: opts.attachments });
        if (shouldFail) {
          shouldFail = false;
          throw new Error("Upstream timeout");
        }
        opts.onEvent({ type: "turn.delta", delta: "Recovered!" });
        return {
          session_id: sid,
          turn_id: "t-retry",
          status: "completed",
          reply: "Recovered!",
          error: null,
          tokens_consumed: 2,
          bundle_tokens: 12,
          token_ceiling: 1000,
          session_name: "News AI",
          duration_ms: 55,
        };
      },
    });

    const setup = await testRender(
      () => (
        <App
          client={client}
          initialState={{
            sessionId: "sess-1",
            attachments: [
              { id: "att-1", label: "notes.md", path: "/repo/notes.md", kind: "file" },
            ],
          }}
        />
      ),
      { width: 120, height: 34 },
    );
    await setup.renderOnce();

    setup.mockInput.typeText("Summarize notes");
    setup.mockInput.pressEnter();
    await new Promise((r) => setTimeout(r, 30));
    await setup.renderOnce();

    const failFrame = setup.captureCharFrame();
    expect(failFrame).toContain("ERROR");
    expect(failFrame).toContain("Upstream timeout");
    expect(failFrame).toContain("[Retry]");
    expect(failFrame).toContain("notes.md");

    setup.mockInput.typeText("/retry");
    setup.mockInput.pressEnter();
    await new Promise((r) => setTimeout(r, 30));
    await setup.renderOnce();

    const okFrame = setup.captureCharFrame();
    expect(okFrame).toContain("Recovered!");
    expect(calls.length).toBe(2);
    expect(calls[0]).toEqual({ msg: "Summarize notes", attachments: ["/repo/notes.md"] });
    expect(calls[1]).toEqual({ msg: "Summarize notes", attachments: ["/repo/notes.md"] });
    setup.renderer.destroy();
  });

  test("/verbosity slash command updates StatusFooter badge", async () => {
    const setup = await testRender(() => <App />, { width: 120, height: 30 });
    await setup.renderOnce();
    expect(setup.captureCharFrame()).toContain("verb:normal");

    setup.mockInput.typeText("/verbosity debug");
    setup.mockInput.pressEnter();
    await setup.renderOnce();
    expect(setup.captureCharFrame()).toContain("verb:debug");
    setup.renderer.destroy();
  });
});
