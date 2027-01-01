import {
  createEffect,
  createMemo,
  createSignal,
  onCleanup,
  onMount,
  Show,
  type Component,
} from "solid-js";
import type { ScrollBoxRenderable, TextareaRenderable } from "@opentui/core";
import {
  useKeyboard,
  useSelectionHandler,
  useTerminalDimensions,
} from "@opentui/solid";
import type { ControlPlaneClient } from "./bridge/client";
import type { ViewTier } from "./bridge/types";
import {
  SLASH_COMMANDS,
  parseSlashInput,
  type SlashCommandDef,
} from "./commands/registry";
import { ComposerEngine, type VimMode } from "./composer/engine";
import { resolveKeyAction } from "./keymap/bindings";
import {
  createControlPlaneStore,
  type ControlPlaneState,
} from "./state/store";
import { computeBreakpoint, THEME } from "./theme/palette";
import { CommandPaletteModal } from "./components/CommandPaletteModal";
import { ComposerShell, type SkillCatalogEntry } from "./components/ComposerShell";
import { HeaderBar } from "./components/HeaderBar";
import { ProgressBanner } from "./components/ProgressBanner";
import { SidebarPane } from "./components/SidebarPane";
import { StatusFooter } from "./components/StatusFooter";
import {
  copyToClipboardOsc52,
  TranscriptPane,
} from "./components/TranscriptPane";

export interface AppProps {
  initialState?: Partial<ControlPlaneState>;
  client?: ControlPlaneClient;
  onExit?: () => void;
}

const SHELL_TIMEOUT_MS = 10_000;
const SHELL_OUTPUT_LIMIT = 4_000;

let idSeq = 0;
function nextId(prefix: string): string {
  idSeq += 1;
  return `${prefix}-${idSeq}`;
}

function nowTimestamp(): string {
  return new Date().toISOString().slice(11, 19);
}

function truncateOutput(text: string, limit = SHELL_OUTPUT_LIMIT): string {
  if (text.length <= limit) return text;
  return `${text.slice(0, limit)}\n... [truncated ${text.length - limit} chars]`;
}

function extractWorkspaceFiles(payload: Record<string, unknown>): string[] {
  const candidates = Array.isArray(payload.files)
    ? payload.files
    : Array.isArray(payload.items)
      ? payload.items
      : [];
  const out: string[] = [];
  for (const item of candidates) {
    if (typeof item === "string") {
      out.push(item);
    } else if (item && typeof item === "object" && typeof (item as { path?: unknown }).path === "string") {
      out.push((item as { path: string }).path);
    }
  }
  return out;
}

function extractSkillsCatalog(payload: Record<string, unknown>): SkillCatalogEntry[] {
  const candidates = Array.isArray(payload.skills)
    ? payload.skills
    : Array.isArray(payload.items)
      ? payload.items
      : [];
  const out: SkillCatalogEntry[] = [];
  for (const item of candidates) {
    if (typeof item === "string") {
      out.push({ name: item });
    } else if (item && typeof item === "object") {
      const rec = item as { name?: unknown; id?: unknown; description?: unknown };
      const name = typeof rec.name === "string" ? rec.name : typeof rec.id === "string" ? rec.id : "";
      if (name) {
        out.push({
          name,
          description: typeof rec.description === "string" ? rec.description : undefined,
        });
      }
    }
  }
  return out;
}

function formatHelpMessage(): string {
  const controlPlane = SLASH_COMMANDS.filter((c) => c.category === "control_plane")
    .map((c) => `  ${c.name.padEnd(14)} ${c.description}`)
    .join("\n");
  const cliQuick = SLASH_COMMANDS.filter((c) => c.actionType === "cli_dispatch")
    .slice(0, 14)
    .map((c) => `  ${c.name.padEnd(14)} ${c.description}`)
    .join("\n");
  return [
    "Control-Plane Commands:",
    controlPlane,
    "",
    "CLI Quick Commands (via paa --help):",
    cliQuick,
    "",
    "Triggers: / command · @ file · ! shell · $ skill · # note",
    "Shortcuts: Ctrl+K palette · Ctrl+Z/Y undo/redo · Ctrl+S stash · Ctrl+G $EDITOR",
  ].join("\n");
}

async function readStreamLimited(
  reader: ReadableStreamDefaultReader<Uint8Array>,
  limit = SHELL_OUTPUT_LIMIT,
): Promise<string> {
  const decoder = new TextDecoder();
  let collected = "";
  let truncated = false;

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      if (value && value.byteLength > 0) {
        const chunk = decoder.decode(value, { stream: true });
        if (collected.length + chunk.length > limit) {
          collected += chunk.slice(0, limit - collected.length);
          truncated = true;
          try {
            await reader.cancel();
          } catch {
            // ignore
          }
          break;
        }
        collected += chunk;
      }
    }
  } catch {
    // Reader may be cancelled on timeout or cleanup.
  }

  const tail = decoder.decode();
  if (!truncated && tail) {
    if (collected.length + tail.length > limit) {
      collected += tail.slice(0, limit - collected.length);
      truncated = true;
    } else {
      collected += tail;
    }
  }

  const trimmed = collected.trimEnd();
  return truncated ? `${trimmed}\n... [output truncated at ${limit} chars]` : trimmed;
}

async function runShellCommand(
  command: string,
  activeProcs: Set<ReturnType<typeof Bun.spawn>>,
): Promise<{
  exitCode: number;
  stdout: string;
  stderr: string;
  durationMs: number;
  timedOut: boolean;
}> {
  const started = Date.now();
  const proc = Bun.spawn(["sh", "-c", command], {
    stdout: "pipe",
    stderr: "pipe",
  });
  activeProcs.add(proc);

  const stdoutReader = proc.stdout.getReader();
  const stderrReader = proc.stderr.getReader();

  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    try {
      proc.kill("SIGKILL");
    } catch {
      // ignore
    }
    void stdoutReader.cancel().catch(() => {});
    void stderrReader.cancel().catch(() => {});
  }, SHELL_TIMEOUT_MS);

  try {
    const [stdout, stderr, exitCode] = await Promise.all([
      readStreamLimited(stdoutReader, SHELL_OUTPUT_LIMIT),
      readStreamLimited(stderrReader, SHELL_OUTPUT_LIMIT),
      proc.exited,
    ]);
    return {
      exitCode: timedOut ? 124 : exitCode,
      stdout: truncateOutput(stdout),
      stderr: truncateOutput(stderr),
      durationMs: Date.now() - started,
      timedOut,
    };
  } finally {
    clearTimeout(timer);
    activeProcs.delete(proc);
  }
}

/**
 * Root OpenTUI SolidJS shell composing all 15 chrome elements in a responsive
 * Flexbox multi-pane layout (`compact` / `standard` / `wide`), Command Palette
 * (`Ctrl+K`), Full Composer, shell mode (`!`), and `paa --help` CLI dispatch.
 */
export const App: Component<AppProps> = (props) => {
  const store = createControlPlaneStore(props.initialState);
  const { state, setState } = store;

  const dimensions = useTerminalDimensions();
  const breakpoint = createMemo(() => computeBreakpoint(dimensions().width));

  const composerEngine = new ComposerEngine();
  const activeShellProcs = new Set<ReturnType<typeof Bun.spawn>>();
  const [composerValue, setComposerValue] = createSignal("");
  const [vimMode, setVimMode] = createSignal<VimMode>(composerEngine.vimMode);
  const [workspaceFiles, setWorkspaceFiles] = createSignal<string[]>([]);
  const [skillsCatalog, setSkillsCatalog] = createSignal<SkillCatalogEntry[]>([]);

  let scrollBoxEl: ScrollBoxRenderable | undefined;
  let textareaEl: TextareaRenderable | undefined;

  onCleanup(() => {
    for (const proc of activeShellProcs) {
      try {
        proc.kill("SIGKILL");
      } catch {
        // ignore
      }
    }
    activeShellProcs.clear();
  });

  const showSidebar = createMemo(
    () => breakpoint() !== "compact" && state.sidebarVisible,
  );
  const sidebarWidth = createMemo(() => (breakpoint() === "wide" ? 36 : 28));

  // Sync terminal selection to clipboard via OSC-52.
  useSelectionHandler((selection) => {
    const text = selection.getSelectedText();
    if (text) {
      copyToClipboardOsc52(text);
      setState("statusMessage", "Copied selection (OSC-52)");
    }
  });

  // Global keyboard shortcuts wired through @opentui/keymap.
  useKeyboard((key) => {
    if (key.ctrl && key.name === "c") {
      props.client?.disconnect();
      props.onExit?.();
      return;
    }

    const action = resolveKeyAction(
      {
        name: key.name,
        ctrl: key.ctrl,
        shift: key.shift,
        meta: key.meta,
        super: key.super,
      },
      {
        activeModal: state.activeModal,
        focusedPane: state.focusedPane,
      },
    );

    if (!action) return;

    // Ignore all global actions except close_modal and open_palette while a modal is open.
    if (
      state.activeModal !== "none" &&
      action !== "close_modal" &&
      action !== "open_palette"
    ) {
      return;
    }

    switch (action) {
      case "toggle_sidebar":
        store.toggleSidebar();
        break;
      case "cycle_focus":
        store.cycleFocus();
        break;
      case "scroll_up":
        scrollBoxEl?.scrollBy(-6);
        setState("autoFollow", false);
        break;
      case "scroll_down":
        scrollBoxEl?.scrollBy(6);
        break;
      case "view_dashboard":
        store.setViewTier("dashboard");
        setState("statusMessage", "Switched to Dashboard");
        break;
      case "view_news_ai":
        store.setViewTier("news_ai");
        setState("statusMessage", "Switched to News AI");
        break;
      case "open_palette":
        store.setActiveModal("palette");
        setState("statusMessage", "Command palette open");
        break;
      case "open_model":
        store.setActiveModal("model");
        setState("statusMessage", "Model selector requested");
        break;
      case "open_settings":
        store.setActiveModal("settings");
        setState("statusMessage", "Settings requested");
        break;
      case "close_modal":
        store.setActiveModal("none");
        break;
    }
  });

  // Focus composer textarea whenever focusedPane moves to "composer" and no modal is open.
  createEffect(() => {
    if (state.activeModal !== "none") return;
    if (state.focusedPane === "composer") {
      textareaEl?.focus();
    } else if (state.focusedPane === "transcript") {
      scrollBoxEl?.focus();
    }
  });

  // Connect live control-plane client if provided (otherwise stay in offline/demo mode).
  onMount(() => {
    const client = props.client;
    if (!client) return;

    client.connectStream(
      (frame) => {
        if (frame.type === "ledger.event") {
          store.applyLedgerEvent(frame);
        } else if (frame.type === "stream.gap") {
          setState("statusMessage", `Stream gap: ${frame.dropped} dropped`);
        }
      },
      (status) => {
        setState("connectionStatus", status);
      },
    );

    void client
      .getStatus()
      .then((status) => {
        setState("status", status);
      })
      .catch(() => {
        setState("statusMessage", "Offline mode (control plane unreachable)");
      });

    void client
      .getDashboard()
      .then((dashboard) => {
        if (Array.isArray(dashboard.tasks)) {
          setState("tasks", dashboard.tasks);
        }
      })
      .catch(() => {});

    void client
      .listWorkspaceFiles(undefined, 100)
      .then((res) => {
        const files = extractWorkspaceFiles(res);
        if (files.length > 0) setWorkspaceFiles(files);
      })
      .catch(() => {});

    void client
      .getSkillsCatalog()
      .then((res) => {
        const skills = extractSkillsCatalog(res);
        if (skills.length > 0) setSkillsCatalog(skills);
      })
      .catch(() => {});

    onCleanup(() => {
      client.disconnect();
    });
  });

  const dispatchCliCommand = async (cmd: SlashCommandDef, args: string[]) => {
    const argv = [...(cmd.cliArgv ?? [cmd.name.replace(/^\/+/, "")]), ...args];
    const displayCmd = `paa ${argv.join(" ")}`;

    if (!props.client) {
      store.appendMessage({
        id: nextId("cli-offline"),
        role: "system",
        author: "CLI",
        content: `Offline mode: cannot dispatch \`${displayCmd}\` (no control-plane client connected).`,
        timestamp: nowTimestamp(),
        tool_cards: [
          {
            id: nextId("cli-card"),
            tool_name: displayCmd,
            status: "error",
            summary: "offline (no control-plane client)",
            collapsed: false,
          },
        ],
      });
      setState("statusMessage", `Offline: ${displayCmd}`);
      return;
    }

    setState("statusMessage", `Running ${displayCmd}...`);
    try {
      const res = await props.client.dispatchCli(argv);
      const outputParts: string[] = [];
      if (res.stdout?.trim()) outputParts.push(res.stdout.trimEnd());
      if (res.stderr?.trim()) outputParts.push(`[stderr]\n${res.stderr.trimEnd()}`);
      const body = outputParts.length > 0 ? outputParts.join("\n") : "(no output)";
      const exitLabel = `exit=${res.exit_code}`;
      const truncatedNote = res.truncated ? " [truncated]" : "";

      store.appendMessage({
        id: nextId("cli"),
        role: "system",
        author: "CLI",
        content: `$ ${displayCmd} (${exitLabel}, ${res.duration_ms}ms)${truncatedNote}\n${body}`,
        timestamp: nowTimestamp(),
        tool_cards: [
          {
            id: nextId("cli-card"),
            tool_name: displayCmd,
            status: res.exit_code === 0 ? "success" : "error",
            summary: `${exitLabel} · ${body.slice(0, 120)}`,
            duration_ms: res.duration_ms,
            collapsed: true,
          },
        ],
      });
      setState("statusMessage", `${displayCmd} (${exitLabel})`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      store.appendMessage({
        id: nextId("cli-err"),
        role: "system",
        author: "CLI",
        content: `CLI dispatch error for \`${displayCmd}\`: ${msg}`,
        timestamp: nowTimestamp(),
        tool_cards: [
          {
            id: nextId("cli-card"),
            tool_name: displayCmd,
            status: "error",
            summary: msg,
            collapsed: false,
          },
        ],
      });
      setState("statusMessage", `CLI error: ${msg}`);
    }
  };

  const executeSlashCommand = async (cmd: SlashCommandDef, args: string[]) => {
    switch (cmd.name) {
      case "/dashboard":
        store.setViewTier("dashboard");
        setState("statusMessage", "Switched to Dashboard");
        return;
      case "/news":
        store.setViewTier("news_ai");
        setState("statusMessage", "Switched to News AI");
        return;
      case "/model":
        store.setActiveModal("model");
        setState("statusMessage", "Model selector opened");
        return;
      case "/settings":
        store.setActiveModal("settings");
        setState("statusMessage", "Settings opened");
        return;
      case "/sub_agent":
        store.setActiveModal("sub_agent_picker");
        setState("statusMessage", "Sub-agent picker opened");
        return;
      case "/clear":
        setState("messages", []);
        setState("statusMessage", "Transcript cleared");
        return;
      case "/quit":
        props.client?.disconnect();
        props.onExit?.();
        return;
      case "/help":
        store.appendMessage({
          id: nextId("help"),
          role: "system",
          author: "HELP",
          content: formatHelpMessage(),
          timestamp: nowTimestamp(),
        });
        setState("statusMessage", "Help displayed");
        return;
      case "/vim": {
        const arg = (args[0] ?? "").toLowerCase();
        const nextMode: VimMode =
          arg === "on"
            ? "normal"
            : arg === "off"
              ? "off"
              : composerEngine.toggleVim();
        composerEngine.setVimMode(nextMode);
        setVimMode(nextMode);
        setState("statusMessage", `Vim mode: ${nextMode}`);
        return;
      }
      case "/stash": {
        const entry = composerEngine.stashPush();
        if (entry) {
          setComposerValue("");
          setState("statusMessage", `Stashed draft (${composerEngine.stashCount})`);
        } else {
          setState("statusMessage", "Nothing to stash");
        }
        return;
      }
      case "/stash-pop": {
        const entry = composerEngine.stashPop();
        if (entry) {
          setComposerValue(entry.text);
          setState("statusMessage", "Restored stashed draft");
        } else {
          setState("statusMessage", "Stash is empty");
        }
        return;
      }
      case "/editor": {
        const result = composerEngine.openExternalEditor();
        if (result.ok) {
          setComposerValue(result.text);
          setState("statusMessage", "Loaded draft from $EDITOR");
        } else {
          setState("statusMessage", `Editor failed: ${result.error ?? "unknown error"}`);
        }
        return;
      }
      case "/attach":
        if (args[0]) {
          const path = args[0];
          const label = path.split("/").pop() ?? path;
          store.addAttachment({
            id: nextId("att"),
            label,
            path,
            kind: "file",
          });
          setState("statusMessage", `Attached ${label}`);
        } else {
          setState("statusMessage", "Usage: /attach <path>");
        }
        return;
      case "/task":
        store.setViewTier("task");
        setState(
          "statusMessage",
          args[0] ? `Switched to task ${args[0]}` : "Switched to task view",
        );
        return;
      default:
        if (cmd.actionType === "cli_dispatch") {
          await dispatchCliCommand(cmd, args);
          return;
        }
        setState("statusMessage", `Command not implemented: ${cmd.name}`);
    }
  };

  const handleShellCommand = async (rawCmd: string) => {
    const shellCmd = rawCmd.trim();
    if (!shellCmd) {
      setState("statusMessage", "Empty shell command");
      return;
    }

    store.appendMessage({
      id: nextId("user-sh"),
      role: "user",
      author: "YOU",
      content: `!${shellCmd}`,
      timestamp: nowTimestamp(),
    });

    setState("statusMessage", `Running !${shellCmd}...`);
    try {
      const result = await runShellCommand(shellCmd, activeShellProcs);
      const outputParts: string[] = [];
      if (result.stdout) outputParts.push(result.stdout);
      if (result.stderr) outputParts.push(`[stderr]\n${result.stderr}`);
      const body = outputParts.length > 0 ? outputParts.join("\n") : "(no output)";
      const statusLabel = result.timedOut
        ? `timeout (${SHELL_TIMEOUT_MS}ms)`
        : `exit=${result.exitCode}`;

      store.appendMessage({
        id: nextId("sh"),
        role: "system",
        author: "SHELL",
        content: `$ ${shellCmd} (${statusLabel}, ${result.durationMs}ms)\n${body}`,
        timestamp: nowTimestamp(),
        tool_cards: [
          {
            id: nextId("sh-card"),
            tool_name: `! ${shellCmd}`,
            status: result.exitCode === 0 ? "success" : "error",
            summary: `${statusLabel} · ${body.slice(0, 120)}`,
            duration_ms: result.durationMs,
            collapsed: true,
          },
        ],
      });
      setState("statusMessage", `Shell finished (${statusLabel})`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      store.appendMessage({
        id: nextId("sh-err"),
        role: "system",
        author: "SHELL",
        content: `Shell execution failed: ${msg}`,
        timestamp: nowTimestamp(),
        tool_cards: [
          {
            id: nextId("sh-card"),
            tool_name: `! ${shellCmd}`,
            status: "error",
            summary: msg,
            collapsed: false,
          },
        ],
      });
      setState("statusMessage", `Shell error: ${msg}`);
    }
  };

  const handleSubmitTurn = async (text: string) => {
    const trimmed = text.trim();
    if (!trimmed) return;

    setComposerValue("");

    // Shell trigger mode: !<command>
    if (trimmed.startsWith("!")) {
      await handleShellCommand(trimmed.slice(1));
      return;
    }

    // Slash command & dynamic /<task_name> routing
    if (trimmed.startsWith("/")) {
      const parsed = parseSlashInput(trimmed);
      if (parsed.matchedDef) {
        await executeSlashCommand(parsed.matchedDef, parsed.args);
        return;
      }
      if (parsed.isTaskRoute) {
        const taskSlug = parsed.command.slice(1);
        store.setViewTier("task");
        setState("statusMessage", `Switched to task: ${taskSlug}`);
        store.appendMessage({
          id: nextId("task-route"),
          role: "system",
          author: "ROUTER",
          content: `Routed to task view: ${taskSlug}`,
          timestamp: nowTimestamp(),
        });
        return;
      }
    }

    store.appendMessage({
      id: nextId("user"),
      role: "user",
      author: "YOU",
      content: trimmed,
      timestamp: nowTimestamp(),
    });

    if (!props.client) {
      setState("statusMessage", "Sent locally (offline/demo mode)");
      return;
    }

    try {
      let sid = state.sessionId;
      if (!sid) {
        const created = await props.client.createSession(state.sessionTitle);
        sid = created.session_id;
        setState("sessionId", sid);
      }
      setState("statusMessage", "Sending turn...");
      const res = await props.client.sendTurn(sid, trimmed);
      store.appendMessage({
        id: `assistant-${res.turn_id}`,
        role: "assistant",
        author: state.status.active_agent || "PAA",
        content: res.reply || res.error || "(empty response)",
        timestamp: nowTimestamp(),
      });
      setState("status", "context_tokens_used", res.bundle_tokens);
      if (res.token_ceiling > 0) {
        setState("status", "context_tokens_limit", res.token_ceiling);
      }
      setState("statusMessage", "Ready");
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setState("statusMessage", `Turn error: ${msg}`);
    }
  };

  const handlePaletteExecute = (cmd: SlashCommandDef, rawQuery: string) => {
    store.setActiveModal("none");
    const trimmed = rawQuery.trimStart();
    const parsed = parseSlashInput(trimmed.startsWith("/") ? trimmed : `/${trimmed}`);
    const args = parsed.matchedDef?.name === cmd.name ? parsed.args : [];
    void executeSlashCommand(cmd, args);
  };

  const handleSelectTier = (tier: ViewTier) => {
    store.setViewTier(tier);
    setState("statusMessage", `View: ${tier}`);
  };

  return (
    <box
      flexDirection="column"
      width="100%"
      height="100%"
      backgroundColor={THEME.bg}
      overflow="hidden"
    >
      {/* Elements 1–7: HeaderBar */}
      <HeaderBar
        appName={state.status.app_name || "PAA"}
        version={state.status.version || "0.1.0"}
        connectionStatus={state.connectionStatus}
        project={state.status.project_name || "workspace"}
        branch={state.status.git_branch ?? "detached"}
        sessionTitle={state.sessionTitle}
        model={state.status.active_model}
        agent={state.status.active_agent}
        permission={state.status.permission_policy}
        breakpoint={breakpoint()}
      />

      {/* Middle Multi-Pane Region: Transcript (8–9) + optional SidebarPane */}
      <box flexDirection="row" flexGrow={1} width="100%" overflow="hidden">
        <box flexDirection="column" flexGrow={1} height="100%" overflow="hidden">
          <TranscriptPane
            messages={state.messages}
            stickyFollow={state.autoFollow}
            onToggleStickyFollow={() => setState("autoFollow", (prev) => !prev)}
            onCopyText={() => setState("statusMessage", "Copied message (OSC-52)")}
            focused={state.focusedPane === "transcript"}
            scrollBoxRef={(el) => {
              scrollBoxEl = el;
            }}
          />
        </box>

        <Show when={showSidebar()}>
          <SidebarPane
            width={sidebarWidth()}
            activeTier={state.viewTier}
            tasks={state.tasks}
            pendingGatesCount={state.status.pending_gates_count}
            onSelectTier={handleSelectTier}
          />
        </Show>
      </box>

      {/* Element 10: Execution Progress Strip */}
      <ProgressBanner
        running={state.activeProgress !== null}
        activeTask={state.activeProgress?.label}
        phase={state.activeProgress?.phase}
        percent={state.activeProgress?.percent}
      />

      {/* Elements 11–13: Full ComposerShell */}
      <ComposerShell
        value={composerValue()}
        attachments={state.attachments}
        focused={state.focusedPane === "composer" && state.activeModal === "none"}
        workspaceFiles={workspaceFiles()}
        skillsCatalog={skillsCatalog()}
        engine={composerEngine}
        vimMode={vimMode()}
        onVimModeChange={setVimMode}
        onStatusMessage={(msg) => setState("statusMessage", msg)}
        onInput={setComposerValue}
        onSubmit={(text) => void handleSubmitTurn(text)}
        onRemoveAttachment={(id) => store.removeAttachment(id)}
        onRequestAttach={() => setState("statusMessage", "Use @<file> or /attach <path>")}
        textareaRef={(el) => {
          textareaEl = el;
        }}
      />

      {/* Elements 14–15: StatusFooter */}
      <StatusFooter
        tokensUsed={state.status.context_tokens_used}
        tokensLimit={state.status.context_tokens_limit}
        breakpoint={breakpoint()}
        pendingGatesCount={state.status.pending_gates_count}
        activeTasksCount={state.status.active_tasks_count}
        statusMessage={state.statusMessage}
        runtimeLabel="opentui/solid"
      />

      {/* Ctrl+K Interactive Command Palette */}
      <CommandPaletteModal
        visible={state.activeModal === "palette"}
        onExecute={handlePaletteExecute}
        onClose={() => store.setActiveModal("none")}
      />
    </box>
  );
};
