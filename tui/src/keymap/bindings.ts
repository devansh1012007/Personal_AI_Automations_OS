import { Keymap, type KeymapEvent, type KeymapHost } from "@opentui/keymap";
import { registerDefaultKeys } from "@opentui/keymap/addons";
import type { ActiveModal } from "../bridge/types.ts";

export type ControlPlaneKeyAction =
  | "open_palette"
  | "open_model"
  | "open_settings"
  | "open_sessions"
  | "open_search"
  | "open_help"
  | "open_which_key"
  | "view_dashboard"
  | "view_news_ai"
  | "cycle_focus"
  | "scroll_up"
  | "scroll_down"
  | "close_modal"
  | "toggle_sidebar";

export interface KeyActionContext {
  activeModal?: ActiveModal;
  focusedPane?: "transcript" | "composer" | "sidebar";
  composerEmpty?: boolean;
}

export interface KeymapTarget {
  readonly id: string;
}

export interface ControlPlaneKeyEvent extends KeymapEvent {
  defaultPrevented: boolean;
  propagationStopped: boolean;
  preventDefault(): void;
  stopPropagation(): void;
}

export const COMMAND_HINTS: ReadonlyArray<{ keys: string; label: string }> = [
  { keys: "Ctrl+K", label: "Palette" },
  { keys: "Ctrl+O", label: "Sessions" },
  { keys: "Ctrl+F", label: "Search" },
  { keys: "Ctrl+X", label: "Leader" },
  { keys: "Ctrl+M", label: "Model" },
  { keys: "Ctrl+,", label: "Settings" },
  { keys: "Ctrl+D", label: "Dashboard" },
  { keys: "Tab", label: "Focus" },
  { keys: "F1/?", label: "Help" },
  { keys: "Esc", label: "Close" },
];

const BINDINGS: ReadonlyArray<{
  key: string;
  action: ControlPlaneKeyAction;
  desc: string;
}> = [
  { key: "ctrl+k", action: "open_palette", desc: "Open command palette" },
  { key: "ctrl+o", action: "open_sessions", desc: "Open session picker" },
  { key: "ctrl+f", action: "open_search", desc: "Open transcript search" },
  { key: "f1", action: "open_help", desc: "Open help modal" },
  { key: "ctrl+x", action: "open_which_key", desc: "Open leader key menu" },
  { key: "ctrl+m", action: "open_model", desc: "Open model selector" },
  { key: "ctrl+,", action: "open_settings", desc: "Open settings studio" },
  { key: "ctrl+d", action: "view_dashboard", desc: "Open dashboard view" },
  { key: "ctrl+n", action: "view_news_ai", desc: "Open News AI view" },
  { key: "tab", action: "cycle_focus", desc: "Cycle pane focus" },
  { key: "pageup", action: "scroll_up", desc: "Scroll transcript up" },
  { key: "pagedown", action: "scroll_down", desc: "Scroll transcript down" },
  { key: "escape", action: "close_modal", desc: "Close active modal" },
  { key: "ctrl+l", action: "toggle_sidebar", desc: "Toggle sidebar" },
];

interface HeadlessHostController {
  host: KeymapHost<KeymapTarget, ControlPlaneKeyEvent>;
  press(event: ControlPlaneKeyEvent): void;
}

function createHeadlessKeymapHost(): HeadlessHostController {
  const root: KeymapTarget = { id: "root" };
  let focused: KeymapTarget | null = root;
  const keyPressListeners = new Set<(event: ControlPlaneKeyEvent) => void>();
  const keyReleaseListeners = new Set<(event: ControlPlaneKeyEvent) => void>();
  const focusListeners = new Set<(target: KeymapTarget | null) => void>();
  const destroyListeners = new Set<() => void>();

  const makeCommandEvent = (): ControlPlaneKeyEvent => ({
    name: "",
    ctrl: false,
    shift: false,
    meta: false,
    super: false,
    defaultPrevented: false,
    propagationStopped: false,
    preventDefault() {
      this.defaultPrevented = true;
    },
    stopPropagation() {
      this.propagationStopped = true;
    },
  });

  const host: KeymapHost<KeymapTarget, ControlPlaneKeyEvent> = {
    metadata: {
      platform: "unknown",
      primaryModifier: "ctrl",
      modifiers: {
        ctrl: "supported",
        shift: "supported",
        meta: "supported",
        super: "unknown",
        hyper: "unknown",
      },
    },
    rootTarget: root,
    isDestroyed: false,
    getFocusedTarget: () => focused,
    getParentTarget: () => null,
    isTargetDestroyed: () => false,
    onKeyPress(listener) {
      keyPressListeners.add(listener);
      return () => {
        keyPressListeners.delete(listener);
      };
    },
    onKeyRelease(listener) {
      keyReleaseListeners.add(listener);
      return () => {
        keyReleaseListeners.delete(listener);
      };
    },
    onFocusChange(listener) {
      focusListeners.add(listener);
      return () => {
        focusListeners.delete(listener);
      };
    },
    onDestroy(listener) {
      destroyListeners.add(listener);
      return () => {
        destroyListeners.delete(listener);
      };
    },
    onTargetDestroy: () => () => {},
    createCommandEvent: makeCommandEvent,
  };

  return {
    host,
    press(event: ControlPlaneKeyEvent) {
      for (const listener of keyPressListeners) {
        listener(event);
      }
    },
  };
}

function normalizeEvent(input: Partial<KeymapEvent> & { name: string }): ControlPlaneKeyEvent {
  return {
    name: input.name.toLowerCase(),
    ctrl: Boolean(input.ctrl),
    shift: Boolean(input.shift),
    meta: Boolean(input.meta),
    super: Boolean(input.super),
    hyper: input.hyper,
    defaultPrevented: false,
    propagationStopped: false,
    preventDefault() {
      this.defaultPrevented = true;
    },
    stopPropagation() {
      this.propagationStopped = true;
    },
  };
}

export interface ControlPlaneKeymapInstance {
  keymap: Keymap<KeymapTarget, ControlPlaneKeyEvent>;
  resolve: (
    event: Partial<KeymapEvent> & { name: string },
    context?: KeyActionContext,
  ) => ControlPlaneKeyAction | null;
  dispose: () => void;
}

export function createControlPlaneKeymap(
  onAction?: (action: ControlPlaneKeyAction) => void,
): ControlPlaneKeymapInstance {
  const { host, press } = createHeadlessKeymapHost();
  const keymap = new Keymap<KeymapTarget, ControlPlaneKeyEvent>(host);
  registerDefaultKeys(keymap);

  let lastResolved: ControlPlaneKeyAction | null = null;
  let activeContext: KeyActionContext = { activeModal: "none" };

  const bindings = BINDINGS.map((binding) => ({
    key: binding.key,
    cmd: () => {
      if (
        binding.action === "close_modal" &&
        (!activeContext.activeModal || activeContext.activeModal === "none")
      ) {
        return;
      }
      lastResolved = binding.action;
      onAction?.(binding.action);
    },
  }));

  const unregister = keymap.registerLayer({
    priority: 100,
    bindings,
  });

  return {
    keymap,
    resolve(event, context) {
      lastResolved = null;
      activeContext = context ?? { activeModal: "none" };
      const normalized = normalizeEvent(event);
      if (
        (normalized.name === "?" || normalized.name === "question") &&
        !normalized.ctrl &&
        !normalized.meta &&
        (!activeContext.activeModal || activeContext.activeModal === "none") &&
        activeContext.composerEmpty === true
      ) {
        lastResolved = "open_help";
        onAction?.("open_help");
        return lastResolved;
      }
      press(normalized);
      return lastResolved;
    },
    dispose() {
      unregister();
    },
  };
}

const defaultResolver = createControlPlaneKeymap();

export function resolveKeyAction(
  event: Partial<KeymapEvent> & { name: string },
  context?: KeyActionContext,
): ControlPlaneKeyAction | null {
  return defaultResolver.resolve(event, context);
}
