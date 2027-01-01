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
import { resolveKeyAction } from "./keymap/bindings";
import {
  createControlPlaneStore,
  type ControlPlaneState,
} from "./state/store";
import { computeBreakpoint, THEME } from "./theme/palette";
import { ComposerShell } from "./components/ComposerShell";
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

/**
 * Root OpenTUI SolidJS shell composing all 15 chrome elements in a responsive
 * Flexbox multi-pane layout (`compact` / `standard` / `wide`).
 */
export const App: Component<AppProps> = (props) => {
  const store = createControlPlaneStore(props.initialState);
  const { state, setState } = store;

  const dimensions = useTerminalDimensions();
  const breakpoint = createMemo(() => computeBreakpoint(dimensions().width));

  const [composerValue, setComposerValue] = createSignal("");
  let scrollBoxEl: ScrollBoxRenderable | undefined;
  let textareaEl: TextareaRenderable | undefined;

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
        setState("statusMessage", "Palette requested");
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

  // Focus composer textarea whenever focusedPane moves to "composer".
  createEffect(() => {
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

    onCleanup(() => {
      client.disconnect();
    });
  });

  const handleSubmitTurn = async (text: string) => {
    const trimmed = text.trim();
    if (!trimmed) return;

    setComposerValue("");
    store.appendMessage({
      id: `user-${Date.now()}`,
      role: "user",
      author: "YOU",
      content: trimmed,
      timestamp: new Date().toISOString().slice(11, 19),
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
        timestamp: new Date().toISOString().slice(11, 19),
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

      {/* Elements 11–13: ComposerShell */}
      <ComposerShell
        value={composerValue()}
        attachments={state.attachments}
        focused={state.focusedPane === "composer"}
        onInput={setComposerValue}
        onSubmit={(text) => void handleSubmitTurn(text)}
        onRemoveAttachment={(id) => store.removeAttachment(id)}
        onRequestAttach={() => setState("statusMessage", "Attach picker (Wave 3)")}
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
    </box>
  );
};
