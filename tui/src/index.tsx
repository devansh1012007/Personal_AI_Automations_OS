import { createCliRenderer } from "@opentui/core";
import { render } from "@opentui/solid";
import { ControlPlaneClient } from "./bridge/client";
import { App } from "./App";
import { TERMINAL_RESTORE_SEQUENCE } from "./utils/terminal_caps";

let activeRenderer: Awaited<ReturnType<typeof createCliRenderer>> | undefined;
let activeClient: ControlPlaneClient | undefined;
let restored = false;
let exiting = false;

function restoreTerminalState(): void {
  if (restored) return;
  restored = true;
  try {
    activeRenderer?.destroy();
  } catch {
    // Best-effort cleanup during shutdown or crash recovery.
  }
  try {
    if (process.stdout.isTTY) {
      process.stdout.write(TERMINAL_RESTORE_SEQUENCE);
    }
  } catch {
    // Ignore write errors if stdout is already closed.
  }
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
  process.exit(0);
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
  console.error("Fatal TUI error:", error);
  process.exit(1);
}

process.on("SIGINT", handleExit);
process.on("SIGTERM", handleExit);
process.on("uncaughtException", handleFatalError);
process.on("unhandledRejection", handleFatalError);

async function main(): Promise<void> {
  const baseUrl = process.env.PAA_CP_URL?.trim();
  const token = process.env.PAA_CP_TOKEN?.trim();

  const client =
    baseUrl && token
      ? new ControlPlaneClient({ baseUrl, token })
      : undefined;
  activeClient = client;

  const renderer = await createCliRenderer({
    exitOnCtrlC: false,
    useMouse: true,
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

void main().catch(handleFatalError);
