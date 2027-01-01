import type {
  ChatSessionDetailResponse,
  ChatSessionSummary,
  ChatTurnResponse,
  CliDispatchResponse,
  CompactSessionResponse,
  ConnectionStatus,
  ControlPlaneStatus,
  ControlPlaneWsFrame,
  DashboardSummaryResponse,
  DiffScope,
  GitDiffSnapshot,
  GitRevertFileResponse,
  LedgerEventView,
  MonitoringSummaryResponse,
  OpenGateView,
  ProviderProbeResponse,
  ProviderRemoveResponse,
  ProvidersCatalogResponse,
  ProviderSummary,
  ProviderUpsertRequest,
  SelectModelResponse,
  SettingsPatchApplyResponse,
  SettingsPatchPreviewResponse,
  SettingsResetResponse,
  SettingsSchemaResponse,
  TaskStatusResponse,
  TurnStreamEvent,
} from "./types.ts";

export interface ControlPlaneClientOptions {
  baseUrl: string;
  token: string;
  fetchImpl?: typeof fetch;
  wsFactory?: (url: string, headers: Record<string, string>) => WebSocket;
  initialReconnectDelayMs?: number;
  maxReconnectDelayMs?: number;
}

export class ControlPlaneApiError extends Error {
  readonly status: number;
  readonly body: string;

  constructor(status: number, statusText: string, body: string) {
    super(
      body
        ? `Control-plane request failed (${status} ${statusText}): ${body}`
        : `Control-plane request failed (${status} ${statusText})`,
    );
    this.name = "ControlPlaneApiError";
    this.status = status;
    this.body = body;
  }
}

export class ControlPlaneClient {
  private readonly baseUrl: string;
  private readonly token: string;
  private readonly fetchImpl: typeof fetch;
  private readonly wsFactory: (
    url: string,
    headers: Record<string, string>,
  ) => WebSocket;
  private readonly initialReconnectDelayMs: number;
  private readonly maxReconnectDelayMs: number;

  private activeWs: WebSocket | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private reconnectAttempt = 0;
  private shouldReconnect = false;
  private lastSeq = 0;
  private sessionAbortController = new AbortController();

  constructor(options: ControlPlaneClientOptions) {
    this.baseUrl = options.baseUrl.replace(/\/+$/, "");
    this.token = options.token;
    this.fetchImpl = options.fetchImpl ?? fetch;
    this.wsFactory =
      options.wsFactory ??
      ((url: string, headers: Record<string, string>) =>
        new (WebSocket as unknown as new (
          url: string,
          init?: { headers?: Record<string, string> },
        ) => WebSocket)(url, { headers }));
    this.initialReconnectDelayMs = options.initialReconnectDelayMs ?? 250;
    this.maxReconnectDelayMs = options.maxReconnectDelayMs ?? 5000;
  }

  get lastSequenceId(): number {
    return this.lastSeq;
  }

  private getAuthHeaders(extra?: Record<string, string>): Record<string, string> {
    return {
      Authorization: `Bearer ${this.token}`,
      ...extra,
    };
  }

  private async requestJson<T>(
    path: string,
    init?: {
      method?: string;
      body?: unknown;
      query?: Record<string, string | number | boolean | undefined>;
      signal?: AbortSignal;
    },
  ): Promise<T> {
    const url = new URL(`${this.baseUrl}${path}`);
    if (init?.query) {
      for (const [key, value] of Object.entries(init.query)) {
        if (value !== undefined) {
          url.searchParams.set(key, String(value));
        }
      }
    }

    const headers = this.getAuthHeaders(
      init?.body !== undefined ? { "Content-Type": "application/json" } : undefined,
    );

    const sessionSignal = this.sessionAbortController.signal;
    let signal: AbortSignal = sessionSignal;
    let cleanup: (() => void) | undefined;
    if (init?.signal) {
      if (init.signal.aborted) {
        signal = init.signal;
      } else if (sessionSignal.aborted) {
        signal = sessionSignal;
      } else {
        const combined = new AbortController();
        const abortFromInit = () => combined.abort(init.signal?.reason);
        const abortFromSession = () => combined.abort(sessionSignal.reason);
        init.signal.addEventListener("abort", abortFromInit, { once: true });
        sessionSignal.addEventListener("abort", abortFromSession, { once: true });
        cleanup = () => {
          init.signal?.removeEventListener("abort", abortFromInit);
          sessionSignal.removeEventListener("abort", abortFromSession);
        };
        signal = combined.signal;
      }
    }

    try {
      const response = await this.fetchImpl(url.toString(), {
        method: init?.method ?? "GET",
        headers,
        body: init?.body !== undefined ? JSON.stringify(init.body) : undefined,
        signal,
      });

      if (!response.ok) {
        const text = await response.text().catch(() => "");
        throw new ControlPlaneApiError(response.status, response.statusText, text);
      }

      return (await response.json()) as T;
    } finally {
      cleanup?.();
    }
  }

  private buildWsUrl(): string {
    const parsed = new URL(`${this.baseUrl}/ws/control-plane`);
    parsed.protocol = parsed.protocol === "https:" ? "wss:" : "ws:";
    if (this.lastSeq > 0) {
      parsed.searchParams.set("since_seq", String(this.lastSeq));
    }
    return parsed.toString();
  }

  getStatus(): Promise<ControlPlaneStatus> {
    return this.requestJson<ControlPlaneStatus>("/control-plane/status");
  }

  getDashboard(): Promise<DashboardSummaryResponse> {
    return this.requestJson<DashboardSummaryResponse>("/control-plane/dashboard");
  }

  getTaskStatus(correlationId: string): Promise<TaskStatusResponse> {
    return this.requestJson<TaskStatusResponse>(
      `/tasks/${encodeURIComponent(correlationId)}`,
    );
  }

  getTaskLedger(correlationId: string): Promise<LedgerEventView[]> {
    return this.requestJson<LedgerEventView[]>(
      `/ledger/${encodeURIComponent(correlationId)}`,
    );
  }

  listOpenGates(limit?: number): Promise<OpenGateView[]> {
    return this.requestJson<OpenGateView[]>("/gates", {
      query: limit !== undefined ? { limit } : undefined,
    });
  }

  clearTaskGate(
    correlationId: string,
    approved: boolean,
    note?: string,
  ): Promise<TaskStatusResponse> {
    return this.requestJson<TaskStatusResponse>(
      `/tasks/${encodeURIComponent(correlationId)}/gate`,
      {
        method: "POST",
        body: {
          approved,
          note: note ?? "",
          approver: { kind: "operator", id: "tui-user" },
        },
      },
    );
  }

  recordTaskCorrection(
    correlationId: string,
    correction: string,
  ): Promise<{ status: string }> {
    return this.requestJson<{ status: string }>(
      `/tasks/${encodeURIComponent(correlationId)}/correction`,
      {
        method: "POST",
        body: { correction },
      },
    );
  }

  listSessions(): Promise<ChatSessionSummary[]> {
    return this.requestJson<ChatSessionSummary[]>("/chat/sessions");
  }

  createSession(name?: string): Promise<ChatSessionSummary> {
    return this.requestJson<ChatSessionSummary>("/chat/sessions", {
      method: "POST",
      body: name ? { name } : {},
    });
  }

  getSession(id: string): Promise<ChatSessionDetailResponse> {
    return this.requestJson<ChatSessionDetailResponse>(
      `/chat/sessions/${encodeURIComponent(id)}`,
    );
  }

  sendTurn(
    sessionId: string,
    message: string,
    attachments?: string[],
    signal?: AbortSignal,
  ): Promise<ChatTurnResponse> {
    const body =
      attachments && attachments.length > 0
        ? { message, attachments }
        : { message };
    return this.requestJson<ChatTurnResponse>(
      `/chat/sessions/${encodeURIComponent(sessionId)}/turns`,
      {
        method: "POST",
        body,
        signal,
      },
    );
  }

  async sendTurnStream(
    sessionId: string,
    message: string,
    opts: {
      attachments?: string[];
      signal?: AbortSignal;
      onEvent: (ev: TurnStreamEvent) => void;
    },
  ): Promise<ChatTurnResponse> {
    const url = new URL(
      `${this.baseUrl}/chat/sessions/${encodeURIComponent(sessionId)}/turns/stream`,
    );
    const headers = this.getAuthHeaders({
      "Content-Type": "application/json",
      Accept: "application/x-ndjson, application/json",
    });

    const body =
      opts.attachments && opts.attachments.length > 0
        ? { message, attachments: opts.attachments }
        : { message };

    const sessionSignal = this.sessionAbortController.signal;
    let signal: AbortSignal = sessionSignal;
    let cleanup: (() => void) | undefined;
    if (opts.signal) {
      if (opts.signal.aborted) {
        signal = opts.signal;
      } else if (sessionSignal.aborted) {
        signal = sessionSignal;
      } else {
        const combined = new AbortController();
        const abortFromInit = () => combined.abort(opts.signal?.reason);
        const abortFromSession = () => combined.abort(sessionSignal.reason);
        opts.signal.addEventListener("abort", abortFromInit, { once: true });
        sessionSignal.addEventListener("abort", abortFromSession, { once: true });
        cleanup = () => {
          opts.signal?.removeEventListener("abort", abortFromInit);
          sessionSignal.removeEventListener("abort", abortFromSession);
        };
        signal = combined.signal;
      }
    }

    try {
      const response = await this.fetchImpl(url.toString(), {
        method: "POST",
        headers,
        body: JSON.stringify(body),
        signal,
      });

      if (!response.ok) {
        const text = await response.text().catch(() => "");
        throw new ControlPlaneApiError(response.status, response.statusText, text);
      }

      if (!response.body) {
        const fallback = (await response.json()) as ChatTurnResponse;
        opts.onEvent({ type: "turn.completed", response: fallback });
        return fallback;
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let completed: ChatTurnResponse | null = null;
      let streamError: string | null = null;

      const handleLine = (rawLine: string) => {
        const line = rawLine.trim();
        if (!line) return;
        let parsed: TurnStreamEvent;
        try {
          parsed = JSON.parse(line) as TurnStreamEvent;
        } catch {
          return;
        }
        if (!parsed || typeof parsed !== "object" || typeof parsed.type !== "string") {
          return;
        }
        opts.onEvent(parsed);
        if (parsed.type === "turn.completed") {
          completed = parsed.response;
        } else if (parsed.type === "turn.error") {
          streamError = parsed.error;
        }
      };

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let newlineIdx = buffer.indexOf("\n");
        while (newlineIdx !== -1) {
          handleLine(buffer.slice(0, newlineIdx));
          buffer = buffer.slice(newlineIdx + 1);
          newlineIdx = buffer.indexOf("\n");
        }
      }
      buffer += decoder.decode();
      if (buffer.trim()) {
        handleLine(buffer);
      }

      if (streamError) {
        throw new Error(streamError);
      }
      if (!completed) {
        throw new Error("Turn stream ended without turn.completed event");
      }
      return completed;
    } finally {
      cleanup?.();
    }
  }

  getSettingsSchema(): Promise<SettingsSchemaResponse> {
    return this.requestJson<SettingsSchemaResponse>("/settings/schema");
  }

  previewSettings(
    updates: Record<string, unknown>,
  ): Promise<SettingsPatchPreviewResponse> {
    return this.requestJson<SettingsPatchPreviewResponse>("/settings/preview", {
      method: "POST",
      body: { updates, persist: false },
    });
  }

  applySettings(
    updates: Record<string, unknown>,
    persist: boolean,
  ): Promise<SettingsPatchApplyResponse> {
    return this.requestJson<SettingsPatchApplyResponse>("/settings", {
      method: "PATCH",
      body: { updates, persist },
    });
  }

  resetSetting(fieldName: string): Promise<SettingsResetResponse> {
    return this.requestJson<SettingsResetResponse>(
      `/settings/${encodeURIComponent(fieldName)}`,
      {
        method: "DELETE",
      },
    );
  }

  getProviders(probeLocal?: boolean): Promise<ProvidersCatalogResponse> {
    return this.requestJson<ProvidersCatalogResponse>("/providers", {
      query: probeLocal !== undefined ? { probe_local: probeLocal } : undefined,
    });
  }

  upsertProvider(payload: ProviderUpsertRequest): Promise<ProviderSummary> {
    return this.requestJson<ProviderSummary>("/providers", {
      method: "POST",
      body: payload,
    });
  }

  removeProvider(providerId: string): Promise<ProviderRemoveResponse> {
    return this.requestJson<ProviderRemoveResponse>(
      `/providers/${encodeURIComponent(providerId)}`,
      {
        method: "DELETE",
      },
    );
  }

  probeProvider(providerId: string): Promise<ProviderProbeResponse> {
    return this.requestJson<ProviderProbeResponse>(
      `/providers/${encodeURIComponent(providerId)}/probe`,
      {
        method: "POST",
      },
    );
  }

  selectModel(
    providerId: string,
    modelId: string,
    persist = true,
  ): Promise<SelectModelResponse> {
    return this.requestJson<SelectModelResponse>("/providers/select-model", {
      method: "POST",
      body: {
        provider_id: providerId,
        model_id: modelId,
        persist,
      },
    });
  }

  dispatchCli(
    argv: string[],
    timeoutSeconds?: number,
  ): Promise<CliDispatchResponse> {
    return this.requestJson<CliDispatchResponse>("/cli/dispatch", {
      method: "POST",
      body:
        timeoutSeconds !== undefined
          ? { argv, timeout_seconds: timeoutSeconds }
          : { argv },
    });
  }

  listWorkspaceFiles(
    query?: string,
    limit?: number,
  ): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>("/workspace/files", {
      query: { query, limit },
    });
  }

  getSkillsCatalog(): Promise<Record<string, unknown>> {
    return this.requestJson<Record<string, unknown>>("/skills/catalog");
  }

  getGitDiff(
    scope: DiffScope = "all",
    baseBranch?: string,
  ): Promise<GitDiffSnapshot> {
    const query: Record<string, string | undefined> = { scope };
    if (baseBranch) {
      query.base_branch = baseBranch;
    }
    return this.requestJson<GitDiffSnapshot>("/git/diff", { query });
  }

  revertGitFile(path: string): Promise<GitRevertFileResponse> {
    return this.requestJson<GitRevertFileResponse>("/git/revert-file", {
      method: "POST",
      body: { path },
    });
  }

  getMonitoringSummary(sessionId?: string): Promise<MonitoringSummaryResponse> {
    return this.requestJson<MonitoringSummaryResponse>("/monitoring/summary", {
      query: sessionId ? { session_id: sessionId } : undefined,
    });
  }

  compactSession(
    sessionId: string,
    keepRecent?: number,
  ): Promise<CompactSessionResponse> {
    return this.requestJson<CompactSessionResponse>(
      `/chat/sessions/${encodeURIComponent(sessionId)}/compact`,
      {
        method: "POST",
        body: keepRecent !== undefined ? { keep_recent: keepRecent } : {},
      },
    );
  }

  connectStream(
    onFrame: (frame: ControlPlaneWsFrame) => void,
    onStatus?: (status: ConnectionStatus) => void,
  ): void {
    this.disconnect();
    this.shouldReconnect = true;
    this.reconnectAttempt = 0;
    this.openSocket(onFrame, onStatus, false);
  }

  private openSocket(
    onFrame: (frame: ControlPlaneWsFrame) => void,
    onStatus: ((status: ConnectionStatus) => void) | undefined,
    isReconnect: boolean,
  ): void {
    if (!this.shouldReconnect) {
      return;
    }

    onStatus?.(isReconnect ? "reconnecting" : "connecting");
    const ws = this.wsFactory(this.buildWsUrl(), this.getAuthHeaders());
    this.activeWs = ws;

    ws.addEventListener("open", () => {
      if (this.activeWs !== ws) {
        return;
      }
      this.reconnectAttempt = 0;
      onStatus?.("connected");
    });

    ws.addEventListener("message", (event: MessageEvent) => {
      if (this.activeWs !== ws) {
        return;
      }
      if (typeof event.data !== "string") {
        return;
      }
      let frame: ControlPlaneWsFrame;
      try {
        const parsed = JSON.parse(event.data) as ControlPlaneWsFrame;
        if (!parsed || typeof parsed !== "object" || typeof parsed.type !== "string") {
          return;
        }
        frame = parsed;
      } catch {
        return;
      }

      if (frame.type === "ledger.event" && typeof frame.sequence_id === "number") {
        if (frame.sequence_id <= this.lastSeq) {
          return;
        }
        this.lastSeq = frame.sequence_id;
      }

      onFrame(frame);
    });

    const scheduleReconnect = () => {
      if (this.activeWs !== ws) {
        return;
      }
      this.activeWs = null;
      if (!this.shouldReconnect) {
        onStatus?.("disconnected");
        return;
      }
      onStatus?.("reconnecting");
      const rawDelay = this.initialReconnectDelayMs * 2 ** this.reconnectAttempt;
      const cappedDelay = Math.min(rawDelay, this.maxReconnectDelayMs);
      if (rawDelay < this.maxReconnectDelayMs) {
        this.reconnectAttempt += 1;
      }
      const jitterFactor = 0.8 + Math.random() * 0.4;
      const delay = Math.max(1, Math.round(cappedDelay * jitterFactor));
      this.reconnectTimer = setTimeout(() => {
        this.reconnectTimer = null;
        this.openSocket(onFrame, onStatus, true);
      }, delay);
    };

    ws.addEventListener("close", scheduleReconnect);
    ws.addEventListener("error", () => {
      // Close event handles reconnect scheduling; guard avoids double timers.
    });
  }

  disconnect(): void {
    this.shouldReconnect = false;
    this.sessionAbortController.abort();
    this.sessionAbortController = new AbortController();
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    const ws = this.activeWs;
    this.activeWs = null;
    if (ws) {
      ws.close();
    }
  }
}
