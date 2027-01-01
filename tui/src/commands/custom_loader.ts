import { readdirSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { basename, join } from "node:path";

export type CustomCommandScope = "project" | "global";

export interface CustomCommandArgDef {
  name: string;
  required?: boolean;
  default?: string;
  choices?: string[];
}

export interface CustomSlashCommand {
  name: string;
  description: string;
  aliases: string[];
  usage: string;
  args: CustomCommandArgDef[];
  permission?: string;
  agent?: string;
  template: string;
  scope: CustomCommandScope;
  sourcePath?: string;
}

function stripQuotes(value: string): string {
  const trimmed = value.trim();
  if (
    (trimmed.startsWith('"') && trimmed.endsWith('"')) ||
    (trimmed.startsWith("'") && trimmed.endsWith("'"))
  ) {
    return trimmed.slice(1, -1);
  }
  return trimmed;
}

function parseInlineStringArray(value: string): string[] {
  const trimmed = value.trim();
  if (!trimmed.startsWith("[") || !trimmed.endsWith("]")) {
    return trimmed ? [stripQuotes(trimmed)] : [];
  }
  const inner = trimmed.slice(1, -1).trim();
  if (!inner) {
    return [];
  }
  return inner
    .split(",")
    .map((item) => stripQuotes(item))
    .filter((item) => item.length > 0);
}

function parseBoolean(value: string): boolean | undefined {
  const normalized = value.trim().toLowerCase();
  if (normalized === "true") return true;
  if (normalized === "false") return false;
  return undefined;
}

interface ParsedFrontmatter {
  description?: string;
  aliases: string[];
  usage?: string;
  args: CustomCommandArgDef[];
  permission?: string;
  agent?: string;
}

function parseFrontmatter(block: string): ParsedFrontmatter {
  const result: ParsedFrontmatter = {
    aliases: [],
    args: [],
  };
  const lines = block.split(/\r?\n/);
  let currentSection: "aliases" | "args" | null = null;
  let currentArg: CustomCommandArgDef | null = null;

  const flushArg = () => {
    if (currentArg && currentArg.name) {
      result.args.push(currentArg);
    }
    currentArg = null;
  };

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (!trimmed || trimmed.startsWith("#")) {
      continue;
    }

    const indent = rawLine.length - rawLine.trimStart().length;

    // Top-level key: value
    if (indent === 0) {
      const colonIdx = trimmed.indexOf(":");
      if (colonIdx === -1) {
        continue;
      }
      flushArg();
      currentSection = null;
      const key = trimmed.slice(0, colonIdx).trim();
      const val = trimmed.slice(colonIdx + 1).trim();

      switch (key) {
        case "description":
          result.description = stripQuotes(val);
          break;
        case "usage":
          result.usage = stripQuotes(val);
          break;
        case "permission":
          result.permission = stripQuotes(val);
          break;
        case "agent":
          result.agent = stripQuotes(val);
          break;
        case "aliases":
          if (val) {
            result.aliases = parseInlineStringArray(val);
          } else {
            currentSection = "aliases";
          }
          break;
        case "args":
          if (!val) {
            currentSection = "args";
          }
          break;
        default:
          break;
      }
      continue;
    }

    // Nested list items
    if (currentSection === "aliases" && trimmed.startsWith("- ")) {
      const alias = stripQuotes(trimmed.slice(2));
      if (alias) {
        result.aliases.push(alias);
      }
      continue;
    }

    if (currentSection === "args") {
      if (trimmed.startsWith("- ")) {
        flushArg();
        const itemBody = trimmed.slice(2).trim();
        const colonIdx = itemBody.indexOf(":");
        if (colonIdx !== -1) {
          const itemKey = itemBody.slice(0, colonIdx).trim();
          const itemVal = itemBody.slice(colonIdx + 1).trim();
          if (itemKey === "name") {
            currentArg = { name: stripQuotes(itemVal) };
          } else {
            currentArg = { name: "" };
          }
        } else {
          currentArg = { name: stripQuotes(itemBody) };
        }
        continue;
      }

      if (currentArg) {
        const colonIdx = trimmed.indexOf(":");
        if (colonIdx === -1) {
          continue;
        }
        const argKey = trimmed.slice(0, colonIdx).trim();
        const argVal = trimmed.slice(colonIdx + 1).trim();
        if (argKey === "name") {
          currentArg.name = stripQuotes(argVal);
        } else if (argKey === "required") {
          const parsedBool = parseBoolean(argVal);
          if (parsedBool !== undefined) {
            currentArg.required = parsedBool;
          }
        } else if (argKey === "default") {
          currentArg.default = stripQuotes(argVal);
        } else if (argKey === "choices") {
          currentArg.choices = parseInlineStringArray(argVal);
        }
      }
    }
  }

  flushArg();
  return result;
}

function normalizeCommandName(filename: string): string {
  const base = basename(filename).replace(/\.md$/i, "").trim().toLowerCase();
  if (!base) {
    return "";
  }
  return base.startsWith("/") ? base : `/${base}`;
}

export function parseCustomCommandMarkdown(
  filename: string,
  raw: string,
  scope: CustomCommandScope,
  sourcePath?: string,
): CustomSlashCommand | null {
  try {
    const name = normalizeCommandName(filename);
    if (!name || name === "/") {
      return null;
    }

    let frontmatter: ParsedFrontmatter = { aliases: [], args: [] };
    let body = raw;

    const fmMatch = raw.match(/^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/);
    if (fmMatch) {
      frontmatter = parseFrontmatter(fmMatch[1] ?? "");
      body = raw.slice(fmMatch[0].length);
    }

    const template = body.trim();
    if (!template) {
      return null;
    }

    const aliases = frontmatter.aliases
      .map((a) => (a.startsWith("/") ? a : `/${a}`))
      .filter((a) => a.length > 1);

    const defaultUsage =
      frontmatter.args.length > 0
        ? `${name} ${frontmatter.args
            .map((a) => (a.required ? `<${a.name}>` : `[${a.name}]`))
            .join(" ")}`
        : name;

    return {
      name,
      description:
        frontmatter.description || `Custom ${scope} command (${name})`,
      aliases,
      usage: frontmatter.usage || defaultUsage,
      args: frontmatter.args,
      permission: frontmatter.permission,
      agent: frontmatter.agent,
      template,
      scope,
      sourcePath,
    };
  } catch {
    return null;
  }
}

function readCommandsFromDir(
  dir: string,
  scope: CustomCommandScope,
): CustomSlashCommand[] {
  const commands: CustomSlashCommand[] = [];
  let entries: string[];
  try {
    entries = readdirSync(dir);
  } catch {
    return commands;
  }

  for (const entry of entries.sort()) {
    if (!entry.toLowerCase().endsWith(".md")) {
      continue;
    }
    const fullPath = join(dir, entry);
    try {
      const raw = readFileSync(fullPath, "utf-8");
      const parsed = parseCustomCommandMarkdown(entry, raw, scope, fullPath);
      if (parsed) {
        commands.push(parsed);
      }
    } catch {
      // Skip unreadable or malformed markdown files safely.
    }
  }
  return commands;
}

export function loadCustomSlashCommands(
  projectRoot: string,
  homeDir: string = homedir(),
): CustomSlashCommand[] {
  const byName = new Map<string, CustomSlashCommand>();

  // Load global commands first so project-level commands take precedence.
  if (homeDir) {
    const globalDir = join(homeDir, ".paa", "commands");
    for (const cmd of readCommandsFromDir(globalDir, "global")) {
      byName.set(cmd.name, cmd);
    }
  }

  if (projectRoot) {
    const projectDir = join(projectRoot, ".paa", "commands");
    for (const cmd of readCommandsFromDir(projectDir, "project")) {
      byName.set(cmd.name, cmd);
    }
  }

  return Array.from(byName.values());
}

export function expandCustomCommandTemplate(
  cmd: CustomSlashCommand,
  args: string[] | Record<string, string>,
): string {
  const namedValues: Record<string, string> = {};
  let positional: string[] = [];

  if (Array.isArray(args)) {
    positional = args;
    for (let i = 0; i < cmd.args.length; i++) {
      const def = cmd.args[i];
      if (!def) continue;
      namedValues[def.name] = args[i] ?? def.default ?? "";
    }
  } else {
    for (const def of cmd.args) {
      namedValues[def.name] = args[def.name] ?? def.default ?? "";
    }
    for (const [k, v] of Object.entries(args)) {
      namedValues[k] = v;
    }
    positional = cmd.args.map((def) => namedValues[def.name] ?? "");
  }

  const allArgs = Array.isArray(args)
    ? args.join(" ")
    : positional.filter(Boolean).join(" ");

  let expanded = cmd.template;
  expanded = expanded.replace(/\$ARGUMENTS\b/g, allArgs);
  expanded = expanded.replace(/\{\{\s*args\s*\}\}/g, allArgs);

  // Positional replacements ($1, $2, ...)
  expanded = expanded.replace(/\$(\d+)\b/g, (_match, idxStr: string) => {
    const idx = Number.parseInt(idxStr, 10) - 1;
    if (idx >= 0 && idx < positional.length) {
      return positional[idx] ?? "";
    }
    const def = cmd.args[idx];
    return def?.default ?? "";
  });

  // Named replacements ({{name}} and $name)
  for (const [key, value] of Object.entries(namedValues)) {
    const escapedKey = key.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    expanded = expanded.replace(
      new RegExp(`\\{\\{\\s*${escapedKey}\\s*\\}\\}`, "g"),
      value,
    );
    expanded = expanded.replace(new RegExp(`\\$${escapedKey}\\b`, "g"), value);
  }

  return expanded;
}

export function getCustomCommandArgCompletions(
  cmd: CustomSlashCommand,
  partialArg: string,
): string[] {
  const needle = partialArg.trim().toLowerCase();
  const candidates: string[] = [];

  for (const arg of cmd.args) {
    if (arg.choices && arg.choices.length > 0) {
      for (const choice of arg.choices) {
        if (!needle || choice.toLowerCase().startsWith(needle)) {
          candidates.push(choice);
        }
      }
    }
  }

  return Array.from(new Set(candidates));
}
