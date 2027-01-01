import { createCliRenderer } from "@opentui/core";
import { render } from "@opentui/solid";
import { ControlPlaneClient } from "./bridge/client";
import { App } from "./App";

async function main(): Promise<void> {
  const baseUrl = process.env.PAA_CP_URL?.trim();
  const token = process.env.PAA_CP_TOKEN?.trim();

  const client =
    baseUrl && token
      ? new ControlPlaneClient({ baseUrl, token })
      : undefined;

  const renderer = await createCliRenderer({
    exitOnCtrlC: false,
    useMouse: true,
    enableMouseMovement: false,
  });

  let exiting = false;
  const handleExit = () => {
    if (exiting) return;
    exiting = true;
    client?.disconnect();
    renderer.destroy();
    process.exit(0);
  };

  process.on("SIGINT", handleExit);
  process.on("SIGTERM", handleExit);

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

void main();
