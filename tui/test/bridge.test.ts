import { describe, expect, test } from "bun:test";
import { ControlPlaneApiError, ControlPlaneClient } from "../src/bridge/client";
import type {
  ConnectionStatus,
  ControlPlaneWsFrame,
  LedgerEventFrame,
} from "../src/bridge/types";
import { createControlPlaneStore } from "../src/state/store";

class MockWebSocket {
  readonly url: string;
  readonly headers: Record<string, string>;
  closed = false;
  private listeners = new Map<string, Array<(event: unknown) => void>>();

  constructor(url: string, headers: Record<string, string>) {
    this.url = url;
    this.headers = headers;
  }

  addEventListener(type: string, listener: (event: unknown) => void): void {
    const existing = this.listeners.get(type) ?? [];
    existing.push(listener);
    this.listeners.set(type, existing);
  }

  emit(type: string, event: unknown = {}): void {
    for (const listener of this.listeners.get(type) ?? []) {
      listener(event);
    }
  }

  close(): void {
    this.closed = true;
    this.emit("close");
  }
}

describe("ControlPlaneClient", () => {
  test("sends Bearer auth header and parses JSON responses", async () => {
    const requests: Array<{ url: string; init?: RequestInit }> = [];
    const fetchImpl: typeof fetch = (async (input, init) => {
      requests.push({ url: String(input), init });
      return new Response(
        JSON.stringify({
          app_name: "PAA OS",
          version: "4.2.0",
          connection_status: "connected",
          project_name: "paa",
          repo_root: "/repo",
          git_branch: "main",
          active_model: "echo",
          active_provider: "echo",
          active_agent: "News AI",
          permission_policy: "ASK",
          context_tokens_used: 120,
          context_tokens_limit: 1500,
          pending_gates_count: 1,
          active_tasks_count: 2,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }) as typeof fetch;

    const client = new ControlPlaneClient({
      baseUrl: "http://127.0.0.1:8765/",
      token: "secret-token",
      fetchImpl,
    });

    const status = await client.getStatus();
    expect(status.app_name).toBe("PAA OS");
    expect(status.pending_gates_count).toBe(1);
    expect(requests[0]?.url).toBe("http://127.0.0.1:8765/control-plane/status");
    const headers = requests[0]?.init?.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer secret-token");
  });

  test("throws ControlPlaneApiError on non-2xx responses", async () => {
    const fetchImpl = (async () =>
      new Response("unauthorized", {
        status: 401,
        statusText: "Unauthorized",
      })) as unknown as typeof fetch;

    const client = new ControlPlaneClient({
      baseUrl: "http://127.0.0.1:8765",
      token: "bad-token",
      fetchImpl,
    });

    await expect(client.getDashboard()).rejects.toBeInstanceOf(
      ControlPlaneApiError,
    );
  });

  test("routes mutating REST methods with expected payloads", async () => {
    const calls: Array<{ url: string; method?: string; body?: string }> = [];
    const fetchImpl: typeof fetch = (async (input, init) => {
      calls.push({
        url: String(input),
        method: init?.method,
        body: typeof init?.body === "string" ? init.body : undefined,
      });
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }) as typeof fetch;

    const client = new ControlPlaneClient({
      baseUrl: "http://127.0.0.1:8765",
      token: "tok",
      fetchImpl,
    });

    await client.createSession("alpha");
    await client.sendTurn("s-1", "hello");
    await client.previewSettings({ "chat.model": "gpt-4o" });
    await client.applySettings({ "chat.model": "gpt-4o" }, true);
    await client.getProviders(true);
    await client.selectModel("openai", "gpt-4o", false);
    await client.dispatchCli(["doctor"], 15);
    await client.listWorkspaceFiles("store", 20);
    await client.getSkillsCatalog();

    expect(calls[0]).toEqual({
      url: "http://127.0.0.1:8765/chat/sessions",
      method: "POST",
      body: JSON.stringify({ name: "alpha" }),
    });
    expect(calls[1]).toEqual({
      url: "http://127.0.0.1:8765/chat/sessions/s-1/turns",
      method: "POST",
      body: JSON.stringify({ message: "hello" }),
    });
    expect(calls[2]?.method).toBe("POST");
    expect(calls[3]?.method).toBe("PATCH");
    expect(calls[4]?.url).toBe("http://127.0.0.1:8765/providers?probe_local=true");
    expect(calls[5]?.body).toBe(
      JSON.stringify({ provider_id: "openai", model_id: "gpt-4o", persist: false }),
    );
    expect(calls[6]?.body).toBe(
      JSON.stringify({ argv: ["doctor"], timeout_seconds: 15 }),
    );
    expect(calls[7]?.url).toBe(
      "http://127.0.0.1:8765/workspace/files?query=store&limit=20",
    );
    expect(calls[8]?.url).toBe("http://127.0.0.1:8765/skills/catalog");
  });

  test("tracks ?since_seq= across WebSocket reconnects and forwards stream.gap", async () => {
    const sockets: MockWebSocket[] = [];
    const frames: ControlPlaneWsFrame[] = [];
    const statuses: ConnectionStatus[] = [];

    const client = new ControlPlaneClient({
      baseUrl: "http://127.0.0.1:8765",
      token: "ws-secret",
      initialReconnectDelayMs: 5,
      maxReconnectDelayMs: 20,
      wsFactory: (url, headers) => {
        const ws = new MockWebSocket(url, headers);
        sockets.push(ws);
        return ws as unknown as WebSocket;
      },
    });

    client.connectStream(
      (frame) => frames.push(frame),
      (status) => statuses.push(status),
    );

    expect(sockets.length).toBe(1);
    expect(sockets[0]?.url).toBe("ws://127.0.0.1:8765/ws/control-plane");
    expect(sockets[0]?.headers.Authorization).toBe("Bearer ws-secret");

    sockets[0]?.emit("open");
    const ledgerFrame: LedgerEventFrame = {
      type: "ledger.event",
      sequence_id: 42,
      state_version: 3,
      correlation_id: "cid-12345678",
      event_type: "TASK_REQUESTED",
      agent_role: "News AI",
      recorded_at: "2027-01-01T00:00:00Z",
      payload: { goal: "ship tui" },
    };
    sockets[0]?.emit("message", { data: JSON.stringify(ledgerFrame) });
    sockets[0]?.emit("message", {
      data: JSON.stringify({ type: "stream.gap", dropped: 7 }),
    });

    expect(client.lastSequenceId).toBe(42);
    expect(frames).toHaveLength(2);
    expect(frames[1]).toEqual({ type: "stream.gap", dropped: 7 });

    // Simulate drop -> reconnect with ?since_seq=42
    sockets[0]?.close();
    await new Promise((resolve) => setTimeout(resolve, 25));

    expect(sockets.length).toBe(2);
    expect(sockets[1]?.url).toBe(
      "ws://127.0.0.1:8765/ws/control-plane?since_seq=42",
    );
    expect(statuses).toContain("connecting");
    expect(statuses).toContain("connected");
    expect(statuses).toContain("reconnecting");

    client.disconnect();
    expect(sockets[1]?.closed).toBe(true);
  });

  test("drops duplicate or stale ledger.event frames with sequence_id <= lastSeq", () => {
    const sockets: MockWebSocket[] = [];
    const frames: ControlPlaneWsFrame[] = [];

    const client = new ControlPlaneClient({
      baseUrl: "http://127.0.0.1:8765",
      token: "ws-secret",
      wsFactory: (url, headers) => {
        const ws = new MockWebSocket(url, headers);
        sockets.push(ws);
        return ws as unknown as WebSocket;
      },
    });

    client.connectStream((frame) => frames.push(frame));
    sockets[0]?.emit("open");

    const makeFrame = (seq: number): LedgerEventFrame => ({
      type: "ledger.event",
      sequence_id: seq,
      state_version: seq,
      correlation_id: `cid-${seq}`,
      event_type: "TASK_REQUESTED",
      agent_role: "News AI",
      recorded_at: "2027-01-01T00:00:00Z",
      payload: { goal: `goal ${seq}` },
    });

    sockets[0]?.emit("message", { data: JSON.stringify(makeFrame(10)) });
    sockets[0]?.emit("message", { data: JSON.stringify(makeFrame(10)) });
    sockets[0]?.emit("message", { data: JSON.stringify(makeFrame(5)) });
    sockets[0]?.emit("message", { data: JSON.stringify(makeFrame(11)) });

    expect(client.lastSequenceId).toBe(11);
    expect(frames).toHaveLength(2);
    expect((frames[0] as LedgerEventFrame).sequence_id).toBe(10);
    expect((frames[1] as LedgerEventFrame).sequence_id).toBe(11);

    client.disconnect();
  });

  test("aborts in-flight requests on disconnect() and uses fresh signal afterwards", async () => {
    let capturedSignal: AbortSignal | undefined;
    let callCount = 0;

    const fetchImpl: typeof fetch = (async (_input, init) => {
      callCount += 1;
      const signal = init?.signal ?? undefined;
      if (callCount === 1) {
        capturedSignal = signal;
        return new Promise<Response>((_resolve, reject) => {
          signal?.addEventListener("abort", () => {
            reject(new DOMException("Aborted", "AbortError"));
          });
        });
      }
      expect(signal?.aborted).toBe(false);
      return new Response(
        JSON.stringify({
          app_name: "PAA OS",
          version: "4.2.0",
          connection_status: "connected",
          project_name: "paa",
          repo_root: "/repo",
          git_branch: "main",
          active_model: "echo",
          active_provider: "echo",
          active_agent: "News AI",
          permission_policy: "ASK",
          context_tokens_used: 0,
          context_tokens_limit: 1000,
          pending_gates_count: 0,
          active_tasks_count: 0,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }) as typeof fetch;

    const client = new ControlPlaneClient({
      baseUrl: "http://127.0.0.1:8765",
      token: "tok",
      fetchImpl,
    });

    const inFlight = client.getStatus();
    expect(capturedSignal?.aborted).toBe(false);

    client.disconnect();
    expect(capturedSignal?.aborted).toBe(true);
    await expect(inFlight).rejects.toThrow();

    const recovered = await client.getStatus();
    expect(recovered.app_name).toBe("PAA OS");
  });
});

describe("createControlPlaneStore", () => {
  test("applies ledger events, manages attachments, focus, modals, and sidebar", () => {
    const store = createControlPlaneStore();

    store.addAttachment({
      id: "att-1",
      label: "store.ts",
      path: "tui/src/state/store.ts",
      kind: "file",
    });
    store.addAttachment({
      id: "att-1",
      label: "store.ts",
      path: "tui/src/state/store.ts",
      kind: "file",
    });
    expect(store.state.attachments).toHaveLength(1);
    store.removeAttachment("att-1");
    expect(store.state.attachments).toHaveLength(0);

    store.applyLedgerEvent({
      type: "ledger.event",
      sequence_id: 1,
      state_version: 1,
      correlation_id: "task-abc-1234",
      event_type: "TASK_REQUESTED",
      agent_role: "News AI",
      recorded_at: "2027-01-01T01:00:00Z",
      payload: { goal: "Verify bridge" },
    });
    store.applyLedgerEvent({
      type: "ledger.event",
      sequence_id: 2,
      state_version: 2,
      correlation_id: "task-abc-1234",
      event_type: "PLAN_COMPILED",
      agent_role: "planner",
      recorded_at: "2027-01-01T01:00:05Z",
      payload: { summary: "3 steps ready" },
    });
    store.applyLedgerEvent({
      type: "ledger.event",
      sequence_id: 3,
      state_version: 3,
      correlation_id: "task-abc-1234",
      event_type: "AWAITING_HUMAN_ATTESTATION",
      agent_role: "planner",
      recorded_at: "2027-01-01T01:00:10Z",
      payload: { summary: "Approve gate" },
    });

    expect(store.state.lastSeq).toBe(3);
    expect(store.state.tasks).toHaveLength(1);
    expect(store.state.tasks[0]?.phase).toBe("planned");
    expect(store.state.activeProgress?.percent).toBe(25);
    expect(store.state.status.pending_gates_count).toBe(1);
    expect(store.state.messages).toHaveLength(3);

    store.setViewTier("dashboard");
    expect(store.state.viewTier).toBe("dashboard");
    store.setActiveModal("model");
    expect(store.state.activeModal).toBe("model");

    expect(store.state.focusedPane).toBe("composer");
    store.cycleFocus();
    expect(store.state.focusedPane).toBe("transcript");
    store.cycleFocus();
    expect(store.state.focusedPane).toBe("sidebar");
    store.toggleSidebar();
    expect(store.state.sidebarVisible).toBe(false);
    expect(store.state.focusedPane).toBe("composer");
  });

  test("ignores duplicate or replayed ledger events with sequence_id <= lastSeq", () => {
    const store = createControlPlaneStore();

    store.applyLedgerEvent({
      type: "ledger.event",
      sequence_id: 5,
      state_version: 5,
      correlation_id: "task-dup-1",
      event_type: "TASK_REQUESTED",
      agent_role: "News AI",
      recorded_at: "2027-01-01T02:00:00Z",
      payload: { goal: "Run once" },
    });
    store.applyLedgerEvent({
      type: "ledger.event",
      sequence_id: 6,
      state_version: 6,
      correlation_id: "task-dup-1",
      event_type: "AWAITING_HUMAN_ATTESTATION",
      agent_role: "planner",
      recorded_at: "2027-01-01T02:00:05Z",
      payload: { summary: "Gate once" },
    });

    // Replayed / duplicate frames must be ignored
    store.applyLedgerEvent({
      type: "ledger.event",
      sequence_id: 5,
      state_version: 5,
      correlation_id: "task-dup-1",
      event_type: "TASK_REQUESTED",
      agent_role: "News AI",
      recorded_at: "2027-01-01T02:00:00Z",
      payload: { goal: "Run once" },
    });
    store.applyLedgerEvent({
      type: "ledger.event",
      sequence_id: 6,
      state_version: 6,
      correlation_id: "task-dup-1",
      event_type: "AWAITING_HUMAN_ATTESTATION",
      agent_role: "planner",
      recorded_at: "2027-01-01T02:00:05Z",
      payload: { summary: "Gate once" },
    });

    expect(store.state.lastSeq).toBe(6);
    expect(store.state.status.active_tasks_count).toBe(1);
    expect(store.state.status.pending_gates_count).toBe(1);
    expect(store.state.messages).toHaveLength(2);
  });

  test("ignores malformed WebSocket JSON frames without throwing", () => {
    const sockets: MockWebSocket[] = [];
    const frames: ControlPlaneWsFrame[] = [];

    const client = new ControlPlaneClient({
      baseUrl: "http://127.0.0.1:8765",
      token: "ws-secret",
      wsFactory: (url, headers) => {
        const ws = new MockWebSocket(url, headers);
        sockets.push(ws);
        return ws as unknown as WebSocket;
      },
    });

    client.connectStream((frame) => frames.push(frame));
    sockets[0]?.emit("open");

    sockets[0]?.emit("message", { data: "not-json{" });
    sockets[0]?.emit("message", { data: "null" });
    sockets[0]?.emit("message", { data: "42" });
    sockets[0]?.emit("message", { data: JSON.stringify({}) });
    sockets[0]?.emit("message", { data: JSON.stringify({ type: 123 }) });
    sockets[0]?.emit("message", { data: JSON.stringify({ type: "pong" }) });

    expect(frames).toEqual([{ type: "pong" }]);
    client.disconnect();
  });

  test("decrements active_tasks_count on MUTATION_COMMITTED and EXECUTION_FAILED and clamps at 0", () => {
    const store = createControlPlaneStore();

    store.applyLedgerEvent({
      type: "ledger.event",
      sequence_id: 1,
      state_version: 1,
      correlation_id: "task-1",
      event_type: "TASK_REQUESTED",
      agent_role: "News AI",
      recorded_at: "2027-01-01T03:00:00Z",
      payload: { goal: "First" },
    });
    store.applyLedgerEvent({
      type: "ledger.event",
      sequence_id: 2,
      state_version: 2,
      correlation_id: "task-2",
      event_type: "TASK_REQUESTED",
      agent_role: "News AI",
      recorded_at: "2027-01-01T03:00:01Z",
      payload: { goal: "Second" },
    });
    expect(store.state.status.active_tasks_count).toBe(2);

    store.applyLedgerEvent({
      type: "ledger.event",
      sequence_id: 3,
      state_version: 3,
      correlation_id: "task-1",
      event_type: "MUTATION_COMMITTED",
      agent_role: "planner",
      recorded_at: "2027-01-01T03:00:02Z",
      payload: { summary: "Done" },
    });
    expect(store.state.tasks[0]?.status).toBe("completed");
    expect(store.state.status.active_tasks_count).toBe(1);

    // Duplicate terminal transition must not decrement twice
    store.applyLedgerEvent({
      type: "ledger.event",
      sequence_id: 4,
      state_version: 4,
      correlation_id: "task-1",
      event_type: "MUTATION_COMMITTED",
      agent_role: "planner",
      recorded_at: "2027-01-01T03:00:03Z",
      payload: { summary: "Done again" },
    });
    expect(store.state.status.active_tasks_count).toBe(1);

    store.applyLedgerEvent({
      type: "ledger.event",
      sequence_id: 5,
      state_version: 5,
      correlation_id: "task-2",
      event_type: "EXECUTION_FAILED",
      agent_role: "planner",
      recorded_at: "2027-01-01T03:00:04Z",
      payload: { summary: "Boom" },
    });
    expect(store.state.tasks[1]?.status).toBe("failed");
    expect(store.state.status.active_tasks_count).toBe(0);
  });

  test("strips ANSI escape sequences and control chars from untrusted ledger payloads", () => {
    const store = createControlPlaneStore();

    store.applyLedgerEvent({
      type: "ledger.event",
      sequence_id: 1,
      state_version: 1,
      correlation_id: "task-ansi",
      event_type: "TASK_REQUESTED",
      agent_role: "\x1b[31mNews AI\x1b[0m",
      recorded_at: "2027-01-01T04:00:00Z",
      payload: {
        goal: "Ship\x1b]0;evil\x07\x1b[2J safe\r\nnow\x00",
      },
    });
    store.applyLedgerEvent({
      type: "ledger.event",
      sequence_id: 2,
      state_version: 2,
      correlation_id: "task-ansi",
      event_type: "PLAN_COMPILED",
      agent_role: "planner",
      recorded_at: "2027-01-01T04:00:01Z",
      payload: { summary: "\x1b[32m3 steps\x1b[0m ready" },
    });

    expect(store.state.tasks[0]?.goal).toBe("Ship safe\nnow");
    expect(store.state.activeProgress?.label).toBe("3 steps ready");
    expect(store.state.messages[0]?.author).toBe("News AI");
    expect(store.state.messages[0]?.content).toBe("[TASK_REQUESTED] Ship safe\nnow");
    expect(store.state.messages[1]?.content).toBe("[PLAN_COMPILED] 3 steps ready");
  });

  test("setTaskLedger eviction caps cache size at MAX_CACHED_TASK_LEDGERS (20)", () => {
    const store = createControlPlaneStore();
    for (let i = 0; i < 25; i++) {
      store.setTaskLedger(`t-${i}`, []);
    }
    expect(Object.keys(store.state.taskLedgers).length).toBeLessThanOrEqual(20);
    // Re-updating an existing key when at capacity must stay <= 20
    store.setTaskLedger("t-24", []);
    expect(Object.keys(store.state.taskLedgers).length).toBe(20);
    // Updating the oldest key and inserting a new key must still stay <= 20
    store.setTaskLedger("t-25", []);
    expect(Object.keys(store.state.taskLedgers).length).toBe(20);
  });
});
