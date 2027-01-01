import type { CustomSlashCommand } from "./custom_loader.ts";

export type CommandCategory =
  | "control_plane"
  | "composer"
  | "cli_tasks"
  | "cli_runtime"
  | "cli_memory_skills"
  | "cli_attest_eval"
  | "custom";

export type CommandActionType =
  | "view"
  | "modal"
  | "composer"
  | "cli_dispatch"
  | "task_route"
  | "custom_template";

export interface SlashCommandDef {
  name: string;
  aliases?: string[];
  category: CommandCategory;
  description: string;
  usage: string;
  shortcut?: string;
  badge?: string;
  actionType: CommandActionType;
  cliArgv?: string[];
  customCommand?: CustomSlashCommand;
}

export interface AutocompleteItem {
  id: string;
  label: string;
  insertText: string;
  detail: string;
  badge?: string;
}

export const SLASH_COMMANDS: ReadonlyArray<SlashCommandDef> = [
  // --- Control-Plane Commands ---
  {
    name: "/dashboard",
    aliases: ["/dash"],
    category: "control_plane",
    description: "Switch to the tasks and gates dashboard view",
    usage: "/dashboard",
    shortcut: "Ctrl+D",
    actionType: "view",
  },
  {
    name: "/news",
    aliases: ["/home", "/chat"],
    category: "control_plane",
    description: "Switch to the News AI control-plane chat view",
    usage: "/news",
    actionType: "view",
  },
  {
    name: "/diff",
    aliases: ["/changes"],
    category: "control_plane",
    description: "Open interactive Git diff viewer and code review interface",
    usage: "/diff [all|unstaged|staged|last_turn] [base_branch]",
    actionType: "view",
  },
  {
    name: "/monitor",
    aliases: ["/agents", "/ps"],
    category: "control_plane",
    description: "Open the Agent Monitor command center (agents, processes, errors)",
    usage: "/monitor",
    actionType: "view",
  },
  {
    name: "/compact",
    category: "control_plane",
    description: "Compact older conversation turns in the active session",
    usage: "/compact [keep_recent]",
    actionType: "composer",
  },
  {
    name: "/queue",
    category: "control_plane",
    description: "Show queued prompts or clear the prompt queue",
    usage: "/queue [clear]",
    actionType: "composer",
  },
  {
    name: "/model",
    aliases: ["/models"],
    category: "control_plane",
    description: "Open the active model and provider picker modal",
    usage: "/model [provider/model]",
    shortcut: "Ctrl+M",
    actionType: "modal",
  },
  {
    name: "/settings",
    aliases: ["/config", "/prefs"],
    category: "control_plane",
    description: "Open control-plane settings and permission policy modal",
    usage: "/settings",
    shortcut: "Ctrl+,",
    actionType: "modal",
  },
  {
    name: "/sub_agent",
    aliases: ["/subagent"],
    category: "control_plane",
    description: "Open the sub-agent picker to inspect or jump to a worker",
    usage: "/sub_agent [agent_id]",
    actionType: "modal",
  },
  {
    name: "/task",
    aliases: ["/tasks"],
    category: "control_plane",
    description: "Jump to a task thread (/<task_name> also routes dynamically)",
    usage: "/task <task_id>",
    actionType: "task_route",
  },
  {
    name: "/sessions",
    aliases: ["/resume"],
    category: "control_plane",
    description: "Open the session picker to switch or resume a conversation",
    usage: "/sessions",
    shortcut: "Ctrl+O",
    actionType: "modal",
  },
  {
    name: "/search",
    aliases: ["/find"],
    category: "control_plane",
    description: "Search messages and tool outputs in the current transcript",
    usage: "/search",
    shortcut: "Ctrl+F",
    actionType: "modal",
  },
  {
    name: "/theme",
    category: "control_plane",
    description: "Open the theme picker or switch directly to a named theme",
    usage: "/theme [name]",
    actionType: "modal",
  },
  {
    name: "/help",
    aliases: ["/?", "/shortcuts"],
    category: "control_plane",
    description: "Open keyboard shortcuts and command reference modal",
    usage: "/help [command]",
    shortcut: "F1",
    actionType: "modal",
  },
  {
    name: "/clear",
    aliases: ["/cls"],
    category: "control_plane",
    description: "Clear the active view transcript",
    usage: "/clear",
    actionType: "composer",
  },
  {
    name: "/quit",
    aliases: ["/exit", "/q"],
    category: "control_plane",
    description: "Exit the PAA terminal UI",
    usage: "/quit",
    shortcut: "Ctrl+C",
    actionType: "composer",
  },

  // --- Composer Commands ---
  {
    name: "/vim",
    category: "composer",
    description: "Toggle Vim keybindings in the composer",
    usage: "/vim [on|off]",
    actionType: "composer",
  },
  {
    name: "/stash",
    category: "composer",
    description: "Stash the current composer draft for later",
    usage: "/stash",
    shortcut: "Ctrl+S",
    actionType: "composer",
  },
  {
    name: "/stash-pop",
    aliases: ["/pop"],
    category: "composer",
    description: "Restore the most recently stashed composer draft",
    usage: "/stash-pop",
    actionType: "composer",
  },
  {
    name: "/editor",
    aliases: ["/edit"],
    category: "composer",
    description: "Open the composer draft in $EDITOR",
    usage: "/editor",
    shortcut: "Ctrl+G",
    actionType: "composer",
  },
  {
    name: "/attach",
    aliases: ["/file"],
    category: "composer",
    description: "Attach a local file, directory, note, or skill to the prompt",
    usage: "/attach <path>",
    actionType: "composer",
  },
  {
    name: "/verbosity",
    aliases: ["/v"],
    category: "control_plane",
    description: "Set or cycle transcript verbosity (compact, normal, detailed, debug)",
    usage: "/verbosity [compact|normal|detailed|debug]",
    actionType: "composer",
  },
  {
    name: "/retry",
    category: "control_plane",
    description: "Retry the last failed or cancelled prompt",
    usage: "/retry",
    actionType: "composer",
  },

  // --- CLI Quick Commands: Tasks ---
  {
    name: "/submit",
    category: "cli_tasks",
    description: "Submit a new goal or task to the PAA runtime",
    usage: "/submit <goal>",
    actionType: "cli_dispatch",
    cliArgv: ["submit"],
  },
  {
    name: "/run",
    category: "cli_tasks",
    description: "Execute a task or pending step through the runtime",
    usage: "/run [task_id]",
    actionType: "cli_dispatch",
    cliArgv: ["run"],
  },
  {
    name: "/status",
    category: "cli_tasks",
    description: "Show status of active or specified PAA tasks",
    usage: "/status [task_id]",
    actionType: "cli_dispatch",
    cliArgv: ["status"],
  },
  {
    name: "/rollback",
    category: "cli_tasks",
    description: "Roll back a task checkpoint or applied change",
    usage: "/rollback <task_id> [checkpoint]",
    actionType: "cli_dispatch",
    cliArgv: ["rollback"],
  },
  {
    name: "/gate",
    category: "cli_tasks",
    description: "Inspect or answer a pending approval gate",
    usage: "/gate [list|approve|reject] [gate_id]",
    actionType: "cli_dispatch",
    cliArgv: ["gate"],
  },
  {
    name: "/recover",
    category: "cli_tasks",
    description: "Recover an interrupted or stalled task run",
    usage: "/recover [task_id]",
    actionType: "cli_dispatch",
    cliArgv: ["recover"],
  },
  {
    name: "/runs",
    category: "cli_tasks",
    description: "List and inspect recent execution runs",
    usage: "/runs [subcommand] [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["runs"],
  },
  {
    name: "/pipeline",
    category: "cli_tasks",
    description: "Manage and execute PAA pipelines",
    usage: "/pipeline [subcommand] [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["pipeline"],
  },
  {
    name: "/hierarchy",
    category: "cli_tasks",
    description: "Inspect task hierarchy and parent-child tree",
    usage: "/hierarchy [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["hierarchy"],
  },
  {
    name: "/inbox",
    category: "cli_tasks",
    description: "Show pending inbox items and triage queue",
    usage: "/inbox [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["inbox"],
  },

  // --- CLI Quick Commands: Runtime ---
  {
    name: "/version",
    category: "cli_runtime",
    description: "Print installed PAA CLI and runtime version",
    usage: "/version",
    actionType: "cli_dispatch",
    cliArgv: ["version"],
  },
  {
    name: "/doctor",
    category: "cli_runtime",
    description: "Run diagnostics across providers, storage, and environment",
    usage: "/doctor [flags]",
    actionType: "cli_dispatch",
    cliArgv: ["doctor"],
  },
  {
    name: "/mode",
    category: "cli_runtime",
    description: "View or change the runtime execution mode",
    usage: "/mode [mode]",
    actionType: "cli_dispatch",
    cliArgv: ["mode"],
  },
  {
    name: "/agent",
    category: "cli_runtime",
    description: "Inspect or manage registered runtime agents",
    usage: "/agent [subcommand] [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["agent"],
  },
  {
    name: "/observe",
    category: "cli_runtime",
    description: "Inspect telemetry, traces, and runtime observations",
    usage: "/observe [subcommand] [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["observe"],
  },
  {
    name: "/improve",
    category: "cli_runtime",
    description: "Run self-improvement analysis and proposals",
    usage: "/improve [subcommand] [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["improve"],
  },
  {
    name: "/verify",
    category: "cli_runtime",
    description: "Run verification checks on workspace artifacts or runs",
    usage: "/verify [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["verify"],
  },
  {
    name: "/review",
    category: "cli_runtime",
    description: "Review diffs, outputs, or task deliverables",
    usage: "/review [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["review"],
  },
  {
    name: "/init",
    category: "cli_runtime",
    description: "Initialize PAA workspace configuration in this directory",
    usage: "/init [flags]",
    actionType: "cli_dispatch",
    cliArgv: ["init"],
  },
  {
    name: "/mcp",
    category: "cli_runtime",
    description: "Manage Model Context Protocol (MCP) servers and tools",
    usage: "/mcp [subcommand] [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["mcp"],
  },
  {
    name: "/acp",
    category: "cli_runtime",
    description: "Manage Agent Client Protocol (ACP) clients and bridges",
    usage: "/acp [subcommand] [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["acp"],
  },
  {
    name: "/serve",
    category: "cli_runtime",
    description:
      "PAA server daemon (non-interactive; long-running servers must be started in an external shell)",
    usage: "/serve [flags]",
    actionType: "cli_dispatch",
    cliArgv: ["serve"],
  },

  // --- CLI Quick Commands: Memory & Skills ---
  {
    name: "/memory",
    category: "cli_memory_skills",
    description: "Query, inspect, or resolve conflicts in PAA memory",
    usage: "/memory [subcommand] [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["memory"],
  },
  {
    name: "/thread",
    category: "cli_memory_skills",
    description: "List, inspect, or manage conversation threads",
    usage: "/thread [subcommand] [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["thread"],
  },
  {
    name: "/skills",
    category: "cli_memory_skills",
    description: "List, inspect, or manage installed PAA skills",
    usage: "/skills [subcommand] [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["skills"],
  },
  {
    name: "/profile",
    category: "cli_memory_skills",
    description: "Inspect or update user and project profiles",
    usage: "/profile [subcommand] [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["profile"],
  },
  {
    name: "/backup",
    category: "cli_memory_skills",
    description: "Export, import, or verify PAA state backups",
    usage: "/backup [export|import|verify] [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["backup"],
  },

  // --- CLI Quick Commands: Attest & Eval ---
  {
    name: "/attest",
    category: "cli_attest_eval",
    description: "Build or verify cryptographic attestation bundles",
    usage: "/attest [build|pr] [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["attest"],
  },
  {
    name: "/record",
    category: "cli_attest_eval",
    description: "Record or replay execution sessions",
    usage: "/record [subcommand] [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["record"],
  },
  {
    name: "/eval",
    category: "cli_attest_eval",
    description: "Run evaluation suites and compare results",
    usage: "/eval [subcommand] [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["eval"],
  },
  {
    name: "/ledger",
    category: "cli_attest_eval",
    description: "Inspect or query the append-only event ledger",
    usage: "/ledger [subcommand] [args...]",
    actionType: "cli_dispatch",
    cliArgv: ["ledger"],
  },
];

function normalizeAlias(alias: string): string {
  return alias.startsWith("/") ? alias.toLowerCase() : `/${alias.toLowerCase()}`;
}

function fuzzySubsequenceScore(needle: string, haystack: string): number {
  if (!needle) return 0;
  let nIdx = 0;
  let consecutive = 0;
  let score = 0;

  for (let hIdx = 0; hIdx < haystack.length && nIdx < needle.length; hIdx++) {
    if (haystack[hIdx] === needle[nIdx]) {
      consecutive += 1;
      score += 2 + consecutive;
      if (hIdx === 0 || haystack[hIdx - 1] === "-" || haystack[hIdx - 1] === "_" || haystack[hIdx - 1] === " ") {
        score += 3;
      }
      nIdx += 1;
    } else {
      consecutive = 0;
    }
  }

  return nIdx === needle.length ? score : 0;
}

interface IndexedCommand {
  cmd: SlashCommandDef;
  index: number;
  fullName: string;
  bareName: string;
  aliases: string[];
  bareAliases: string[];
  desc: string;
}

const INDEXED_COMMANDS: IndexedCommand[] = SLASH_COMMANDS.map((cmd, index) => {
  const fullName = cmd.name.toLowerCase();
  const bareName = fullName.slice(1);
  const aliases = (cmd.aliases ?? []).map((a) => normalizeAlias(a));
  const bareAliases = aliases.map((a) => a.slice(1));
  return {
    cmd,
    index,
    fullName,
    bareName,
    aliases,
    bareAliases,
    desc: cmd.description.toLowerCase(),
  };
});

const COMMAND_BY_TOKEN = new Map<string, SlashCommandDef>();
for (const entry of INDEXED_COMMANDS) {
  COMMAND_BY_TOKEN.set(entry.fullName, entry.cmd);
  for (const alias of entry.aliases) {
    if (!COMMAND_BY_TOKEN.has(alias)) {
      COMMAND_BY_TOKEN.set(alias, entry.cmd);
    }
  }
}

function scoreCommand(entry: IndexedCommand, q: string): number {
  const { bareName, fullName, aliases, bareAliases, desc } = entry;

  if (bareName === q || fullName === q) return 1000;
  if (bareAliases.includes(q) || aliases.includes(q)) return 900;

  if (bareName.startsWith(q) || fullName.startsWith(q)) {
    return 700 - (bareName.length - q.length);
  }
  for (const a of bareAliases) {
    if (a.startsWith(q)) {
      return 620 - (a.length - q.length);
    }
  }

  const nameIdx = bareName.indexOf(q);
  if (nameIdx !== -1) {
    return 500 - nameIdx;
  }
  for (const a of bareAliases) {
    const idx = a.indexOf(q);
    if (idx !== -1) {
      return 430 - idx;
    }
  }

  const descIdx = desc.indexOf(q);
  if (descIdx !== -1) {
    return 300 - Math.min(descIdx, 120);
  }

  const fuzzyName = fuzzySubsequenceScore(q, bareName);
  if (fuzzyName > 0) {
    return 150 + fuzzyName;
  }
  for (const a of bareAliases) {
    const fuzzyAlias = fuzzySubsequenceScore(q, a);
    if (fuzzyAlias > 0) {
      return 120 + fuzzyAlias;
    }
  }
  const fuzzyDesc = fuzzySubsequenceScore(q, desc);
  if (fuzzyDesc > 0) {
    return 50 + Math.min(fuzzyDesc, 60);
  }

  return 0;
}

let registeredCustomCommands: CustomSlashCommand[] = [];
let registeredCustomIndexed: IndexedCommand[] = [];
const CUSTOM_COMMAND_BY_TOKEN = new Map<string, SlashCommandDef>();

function toCustomSlashCommandDef(cmd: CustomSlashCommand): SlashCommandDef {
  return {
    name: cmd.name.startsWith("/") ? cmd.name : `/${cmd.name}`,
    aliases: cmd.aliases,
    category: "custom",
    description: cmd.description,
    usage: cmd.usage,
    badge: `[${cmd.scope}]`,
    actionType: "custom_template",
    customCommand: cmd,
  };
}

function buildIndexedList(commands: ReadonlyArray<SlashCommandDef>, offset = 0): IndexedCommand[] {
  return commands.map((cmd, i) => {
    const fullName = cmd.name.toLowerCase();
    const bareName = fullName.slice(1);
    const aliases = (cmd.aliases ?? []).map((a) => normalizeAlias(a));
    const bareAliases = aliases.map((a) => a.slice(1));
    return {
      cmd,
      index: offset + i,
      fullName,
      bareName,
      aliases,
      bareAliases,
      desc: cmd.description.toLowerCase(),
    };
  });
}

export function setCustomCommands(commands: ReadonlyArray<CustomSlashCommand>): void {
  registeredCustomCommands = commands.slice();
  const defs = registeredCustomCommands.map(toCustomSlashCommandDef);
  registeredCustomIndexed = buildIndexedList(defs, INDEXED_COMMANDS.length);
  CUSTOM_COMMAND_BY_TOKEN.clear();
  for (const entry of registeredCustomIndexed) {
    CUSTOM_COMMAND_BY_TOKEN.set(entry.fullName, entry.cmd);
    for (const alias of entry.aliases) {
      if (!CUSTOM_COMMAND_BY_TOKEN.has(alias)) {
        CUSTOM_COMMAND_BY_TOKEN.set(alias, entry.cmd);
      }
    }
  }
}

export function getCustomCommands(): CustomSlashCommand[] {
  return registeredCustomCommands.slice();
}

export function getCustomCommandByToken(
  token: string,
  customCommands?: ReadonlyArray<CustomSlashCommand>,
): CustomSlashCommand | undefined {
  const norm = normalizeAlias(token.trim());
  if (customCommands) {
    for (const cmd of customCommands) {
      const cmdName = normalizeAlias(cmd.name);
      if (cmdName === norm) return cmd;
      if (cmd.aliases.some((a) => normalizeAlias(a) === norm)) return cmd;
    }
    return undefined;
  }
  return CUSTOM_COMMAND_BY_TOKEN.get(norm)?.customCommand;
}

export function getAllCommands(
  customCommands?: ReadonlyArray<CustomSlashCommand>,
): SlashCommandDef[] {
  const customDefs = (customCommands ?? registeredCustomCommands).map(
    toCustomSlashCommandDef,
  );
  return [...SLASH_COMMANDS, ...customDefs];
}

export function searchCommands(
  query: string,
  category?: CommandCategory | "all",
  customCommands?: ReadonlyArray<CustomSlashCommand>,
): SlashCommandDef[] {
  const customPool = customCommands
    ? buildIndexedList(customCommands.map(toCustomSlashCommandDef), INDEXED_COMMANDS.length)
    : registeredCustomIndexed;
  const combined =
    customPool.length > 0 ? [...INDEXED_COMMANDS, ...customPool] : INDEXED_COMMANDS;

  const pool =
    !category || category === "all"
      ? combined
      : combined.filter((entry) => entry.cmd.category === category);

  const normalized = query.trim().replace(/^\/+/, "").toLowerCase();
  if (!normalized) {
    return pool.map((entry) => entry.cmd);
  }

  const scored: Array<{ cmd: SlashCommandDef; score: number; index: number }> = [];
  for (let i = 0; i < pool.length; i++) {
    const entry = pool[i]!;
    const score = scoreCommand(entry, normalized);
    if (score > 0) {
      scored.push({ cmd: entry.cmd, score, index: entry.index });
    }
  }

  scored.sort((a, b) => (b.score !== a.score ? b.score - a.score : a.index - b.index));
  return scored.map((entry) => entry.cmd);
}

function tokenizeQuoted(input: string): string[] {
  const tokens: string[] = [];
  let current = "";
  let inQuote: '"' | "'" | null = null;
  let escaping = false;

  for (let i = 0; i < input.length; i++) {
    const ch = input[i]!;

    if (escaping) {
      current += ch;
      escaping = false;
      continue;
    }

    if (ch === "\\" && inQuote !== "'") {
      escaping = true;
      continue;
    }

    if (inQuote) {
      if (ch === inQuote) {
        inQuote = null;
      } else {
        current += ch;
      }
      continue;
    }

    if (ch === '"' || ch === "'") {
      inQuote = ch;
      continue;
    }

    if (/\s/.test(ch)) {
      if (current.length > 0) {
        tokens.push(current);
        current = "";
      }
      continue;
    }

    current += ch;
  }

  if (current.length > 0) {
    tokens.push(current);
  }

  return tokens;
}

const TASK_SLUG_PATTERN = /^\/[a-zA-Z0-9][a-zA-Z0-9._-]*$/;

export function parseSlashInput(
  input: string,
  customCommands?: ReadonlyArray<CustomSlashCommand>,
): {
  command: string;
  args: string[];
  matchedDef: SlashCommandDef | null;
  isTaskRoute: boolean;
} {
  const trimmed = input.trimStart();
  if (!trimmed.startsWith("/")) {
    return { command: "", args: [], matchedDef: null, isTaskRoute: false };
  }

  const tokens = tokenizeQuoted(trimmed);
  if (tokens.length === 0) {
    return { command: "", args: [], matchedDef: null, isTaskRoute: false };
  }

  const rawCommand = tokens[0]!.toLowerCase();
  const args = tokens.slice(1);

  let matchedDef: SlashCommandDef | null = COMMAND_BY_TOKEN.get(rawCommand) ?? null;
  if (!matchedDef) {
    if (customCommands) {
      const custom = getCustomCommandByToken(rawCommand, customCommands);
      if (custom) {
        matchedDef = toCustomSlashCommandDef(custom);
      }
    } else {
      matchedDef = CUSTOM_COMMAND_BY_TOKEN.get(rawCommand) ?? null;
    }
  }

  const isTaskRoute =
    matchedDef === null && rawCommand.length > 1 && TASK_SLUG_PATTERN.test(rawCommand);

  return {
    command: rawCommand,
    args,
    matchedDef,
    isTaskRoute,
  };
}
