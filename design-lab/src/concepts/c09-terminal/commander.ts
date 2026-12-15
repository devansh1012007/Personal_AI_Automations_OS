// ─────────────────────────────────────────────────────────────────────────────
// Concept 09 · Retro-Futurist Terminal — the command line vocabulary.
// help · open · verify · decide · approve · changes · find · keys · clear
// ─────────────────────────────────────────────────────────────────────────────

export interface CmdSpec {
  name: string
  usage: string
  desc: string
}

export const CMDS: CmdSpec[] = [
  { name: 'help', usage: 'HELP', desc: 'list all commands' },
  { name: 'open', usage: 'OPEN <RUN-ID>', desc: 'mount a run — e.g. OPEN RUN-7F3A2C (Tab completes ids)' },
  { name: 'verify', usage: 'VERIFY', desc: 're-run mock verification on the selected run (F3)' },
  { name: 'decide', usage: 'DECIDE INSPECT|DISCARD|ESCALATE', desc: 'record the run-5b6f30 human decision' },
  { name: 'approve', usage: 'APPROVE [NOTE]', desc: 'record an approval for the selected run' },
  { name: 'changes', usage: 'CHANGES [NOTE]', desc: 'request changes on the selected run' },
  { name: 'find', usage: 'FIND <TEXT>', desc: 'search runs and ledger events — results in the inspector' },
  { name: 'keys', usage: 'KEYS', desc: 'show the keyboard map' },
  { name: 'clear', usage: 'CLEAR', desc: 'clear this console and the event log' },
]

export const KEY_LINES: string[] = [
  'KEYBOARD MAP:',
  '  F1–F5 / ALT+1–5 ... SWITCH SECTION (STATUS · RUN · EVIDENCE · RECOVERY · AUTHORITY)',
  '  J / K / ARROWS ...... MOVE SELECTION INSIDE THE ACTIVE PANE',
  '  ENTER / O ........... INSPECT THE SELECTED ROW',
  '  G ................... RESUME OR REPLAY THE EVENT LOG',
  '  TAB ................. COMPLETE COMMANDS AND RUN IDS',
  '  UP / DOWN AT PROMPT . COMMAND HISTORY',
  '  ANY KEY AT BOOT ..... SKIP THE BOOT SEQUENCE',
]

/** Close-command suggestions for unknown input. */
export function cmdSuggest(name: string): string[] {
  const n = name.toLowerCase()
  if (!n) return []
  const starts = CMDS.map((c) => c.name).filter((c) => c.startsWith(n))
  if (starts.length) return starts.slice(0, 4)
  const fuzzy = CMDS.map((c) => c.name).filter((c) => c.includes(n) || n.includes(c))
  return fuzzy.slice(0, 4)
}

function commonPrefix(list: string[]): string {
  if (!list.length) return ''
  let prefix = list[0]
  for (const s of list) {
    while (!s.startsWith(prefix)) prefix = prefix.slice(0, -1)
  }
  return prefix
}

export interface Completion {
  next: string
  matches: string[]
}

/**
 * Tab completion:
 *  - bare prompt → command names
 *  - `open <partial>` → run ids
 *  - `decide <partial>` → inspect | discard | escalate
 */
export function tabComplete(value: string, runIds: string[]): Completion | null {
  const trimmed = value
  const m = /^(\S+)(\s+)(\S*)$/.exec(trimmed)
  if (!m) {
    if (!trimmed) return null
    const names = CMDS.map((c) => c.name)
    const matches = names.filter((n) => n.startsWith(trimmed.toLowerCase()))
    if (!matches.length) return null
    if (matches.length === 1) return { next: `${matches[0]} `, matches }
    return { next: commonPrefix(matches), matches }
  }
  const [, cmd, sp, partial] = m
  const c = cmd.toLowerCase()
  let pool: string[] = []
  if (c === 'open') pool = runIds
  else if (c === 'decide') pool = ['inspect', 'discard', 'escalate']
  else return null
  const matches = pool.filter((id) => id.startsWith(partial.toLowerCase()))
  if (!matches.length) return null
  if (matches.length === 1) return { next: `${cmd}${sp}${matches[0]} `, matches }
  return { next: `${cmd}${sp}${commonPrefix(matches)}`, matches }
}
