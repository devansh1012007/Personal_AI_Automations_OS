import { createCliRenderer } from "@opentui/core";
import { render } from "@opentui/solid";
import { ControlPlaneClient } from "./bridge/client";
import { App } from "./App";
import {
  detectTerminalCapabilities,
  TERMINAL_RESTORE_SEQUENCE,
} from "./utils/terminal_caps";

let activeRenderer: Awaited<ReturnType<typeof createCliRenderer>> | undefined;
let activeClient: ControlPlaneClient | undefined;
let restored = false;
let exiting = false;

export function restoreTerminalState(
  stdout: { isTTY?: boolean; write: (chunk: string) => unknown } = process.stdout,
  stdin: { isTTY?: boolean; setRawMode?: (mode: boolean) => unknown } = process.stdin,
): void {
  if (restored) return;
  restored = true;
  try {
    activeRenderer?.destroy();
  } catch {
    // Best-effort cleanup during shutdown or crash recovery.
  }
  try {
    if (stdin?.isTTY && typeof stdin.setRawMode === "function") {
      stdin.setRawMode(false);
    }
  } catch {
    // Ignore raw-mode restoration errors if stdin is already closed.
  }
  try {
    if (stdout?.isTTY) {
      stdout.write(TERMINAL_RESTORE_SEQUENCE);
    }
  } catch {
    // Ignore write errors if stdout is already closed.
  }
}

function flushAndExit(code: number): void {
  const done = () => process.exit(code);
  try {
    if (process.stdout.isTTY) {
      process.stdout.write("", done);
      setTimeout(done, 50).unref?.();
      return;
    }
  } catch {
    // Fall through to immediate exit.
  }
  done();
}

function handleExit(): void {
  if (exiting) return;
  exiting = true;
  try {
    activeClient?.disconnect();
  } catch {
    // Best-effort disconnect on exit.
  }
  restoreTerminalState();
  teardownProcessHandlers();
  flushAndExit(0);
}

function handleFatalError(error: unknown): void {
  if (exiting) return;
  exiting = true;
  try {
    activeClient?.disconnect();
  } catch {
    // Best-effort disconnect on crash.
  }
  restoreTerminalState();
  teardownProcessHandlers();
  console.error("Fatal TUI error:", error);
  flushAndExit(1);
}

function handleProcessExit(): void {
  restoreTerminalState();
}

export function teardownProcessHandlers(): void {
  process.off("SIGINT", handleExit);
  process.off("SIGTERM", handleExit);
  process.off("SIGHUP", handleExit);
  process.off("exit", handleProcessExit);
  process.off("uncaughtException", handleFatalError);
  process.off("unhandledRejection", handleFatalError);
}

process.on("SIGINT", handleExit);
process.on("SIGTERM", handleExit);
process.on("SIGHUP", handleExit);
process.on("exit", handleProcessExit);
process.on("uncaughtException", handleFatalError);
process.on("unhandledRejection", handleFatalError);

async function main(): Promise<void> {
  const baseUrl = process.env.PAA_CP_URL?.trim();
  const token = process.env.PAA_CP_TOKEN?.trim();
  const caps = detectTerminalCapabilities();

  const client =
    baseUrl && token
      ? new ControlPlaneClient({ baseUrl, token })
      : undefined;
  activeClient = client;

  const screenMode =
    caps.presentationMode === "fullscreen" ? "alternate-screen" : "main-screen";
  const renderer = await createCliRenderer({
    exitOnCtrlC: false,
    useMouse: caps.presentationMode !== "plain",
    screenMode,
    enableMouseMovement: false,
  });
  activeRenderer = renderer;

  await render(
    () => (
      <App
        client={client}
        onExit={handleExit}
        initialState={
          client
            ? undefined
            : {
                connectionStatus: "disconnected",
                statusMessage: "Offline/demo mode (set PAA_CP_URL & PAA_CP_TOKEN)",
                sessionTitle: "Local Demo Session",
                status: {
                  app_name: "PAA",
                  version: "0.1.0",
                  connection_status: "disconnected",
                  project_name: "paa-repo",
                  repo_root: process.cwd(),
                  git_branch: "main",
                  active_model: "echo",
                  active_provider: "echo",
                  active_agent: "News AI",
                  permission_policy: "ASK",
                  context_tokens_used: 1200,
                  context_tokens_limit: 32000,
                  pending_gates_count: 0,
                  active_tasks_count: 0,
                },
              }
        }
      />
    ),
    renderer,
  );
}

if (import.meta.main) {
  void main().catch(handleFatalError);
}
