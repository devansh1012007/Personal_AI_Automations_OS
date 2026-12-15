// ─────────────────────────────────────────────────────────────────────────────
// c04-industrial — derived mappings & formatters
// Everything the console renders from the shared seeded scenario lives here.
// All estimates that are NOT in the data are explicitly marked MOCK in the UI.
// ─────────────────────────────────────────────────────────────────────────────

import type {
  LedgerEvent, Permission, Run, RunScenarioStatus, TaskPhase, TestResult,
} from '../../data/types'

// ── Types ────────────────────────────────────────────────────────────────────

export type Tone = 'lime' | 'amber' | 'red' | 'white' | 'off'
export type BayId = 'OVERVIEW' | 'EXECUTION' | 'EVIDENCE' | 'RECOVERY' | 'AUTHORITY'

export interface MockApproval {
  decision: 'approved' | 'changes_requested'
  note: string
  at: string
}

export interface DecisionEntry {
  at: string
  text: string
}

// ── Annunciator semantics ────────────────────────────────────────────────────

const STATUS_META: Record<RunScenarioStatus, { label: string; tone: Tone }> = {
  committed: { label: 'COMMITTED', tone: 'lime' },
  blocked: { label: 'BLOCKED', tone: 'red' },
  recovered: { label: 'ROLLED_BACK', tone: 'amber' },
  // The work committed cleanly; the PROOF is what is incomplete — shown by the
  // verification tile (INCOMPLETE, amber) so the pair tells the honest story.
  incomplete: { label: 'COMMITTED', tone: 'lime' },
  unknown: { label: 'UNKNOWN_OUTCOME', tone: 'amber' }, // UNKNOWN ≠ FAILURE — never red
}

export const VERIFY_TONE: Record<string, Tone> = {
  VERIFIED: 'lime',
  VERIFIED_WITH_WARNINGS: 'amber',
  POLICY_REJECTED: 'red',
  INCOMPLETE: 'amber',
  UNKNOWN_OUTCOME: 'amber',
  INVALID: 'red',
}

export interface WallTiles {
  status: { label: string; tone: Tone }
  verify: { label: string; tone: Tone }
  policy: { label: string; tone: Tone }
}

export function runWallTiles(run: Run): WallTiles {
  const status = STATUS_META[run.status]
  const verify = run.bundle
    ? {
        label: run.bundle.verification.state,
        tone: VERIFY_TONE[run.bundle.verification.state] ?? 'white',
      }
    : { label: 'NOT ATTESTED', tone: 'white' as Tone }
  const denied = run.policy.find((p) => p.decision === 'STATUS_BLOCKED')
  const gated = run.policy.find((p) => p.requires_human_gate)
  const policy = denied
    ? { label: `DENIED · ${denied.permission}`, tone: 'red' as Tone }
    : gated
      ? { label: 'HUMAN GATE', tone: 'amber' as Tone }
      : { label: 'POLICY CLEARED', tone: 'lime' as Tone }
  return { status, verify, policy }
}

// ── Phases ───────────────────────────────────────────────────────────────────

export const PHASE_TONE: Partial<Record<TaskPhase, Tone>> = {
  COMMITTED: 'lime',
  AWAITING_HUMAN: 'amber',
  FAILED: 'amber',
  ROLLED_BACK: 'amber',
  BLOCKED: 'red',
  ABANDONED: 'red',
}

export function terminalPhase(run: Run): { phase: TaskPhase; tone: Tone } {
  const p = run.phases[run.phases.length - 1].phase
  return { phase: p, tone: PHASE_TONE[p] ?? 'white' }
}

// ── Event classification ─────────────────────────────────────────────────────

export type EventClass = 'LIFECYCLE' | 'TOOL' | 'POLICY'

const POLICY_EVENT_TYPES = new Set(['POLICY_CLEARED', 'POLICY_BLOCKED', 'SECURITY_VIOLATION'])
const ALARM_EVENT_TYPES = new Set([
  'TOOL_CALL_DENIED', 'EXECUTION_FAILED', 'VALIDATION_FAILED', 'SECURITY_VIOLATION', 'POLICY_BLOCKED',
])

export function eventClass(e: LedgerEvent): EventClass {
  if (e.event_type.startsWith('TOOL_CALL')) return 'TOOL'
  if (POLICY_EVENT_TYPES.has(e.event_type)) return 'POLICY'
  return 'LIFECYCLE'
}

export function isAlarmEvent(e: LedgerEvent): boolean {
  return ALARM_EVENT_TYPES.has(e.event_type)
}

// ── Formatters ───────────────────────────────────────────────────────────────

export const fmtInt = (n: number): string => n.toLocaleString('en-US')

export const fmtTime = (iso: string): string => `${iso.slice(11, 19)}Z`

export const fmtStamp = (iso: string): string => `${iso.slice(5, 10)} ${iso.slice(11, 19)}Z`

export function fmtDur(ms?: number | null): string {
  if (ms == null) return '—'
  if (ms < 1000) return `${ms} MS`
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} S`
  return `${(ms / 60_000).toFixed(1)} MIN`
}

export function fmtBytes(n: number): string {
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / (1024 * 1024)).toFixed(1)} MB`
}

export const shortHash = (h: string): string => `${h.slice(0, 10)}…${h.slice(-4)}`

export function fmtVal(n: number): string {
  return n >= 100 ? fmtInt(Math.round(n)) : String(Math.round(n * 10) / 10)
}

export function fmtGaugeTick(n: number): string {
  if (n >= 1000) {
    const k = n / 1000
    return `${k >= 10 || n % 1000 === 0 ? Math.round(k) : k.toFixed(1)}K`
  }
  return String(n)
}

export const prefersReducedMotion = (): boolean =>
  typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches

// ── MOCK estimates (marked MOCK everywhere they are shown) ───────────────────
// Derived plausibly from event volume; the runtime is NOT connected.

export const MOCK_TOKENS_USED: Record<string, number> = {
  'run-7f3a2c': 61_400,
  'run-91bd0e': 9_800,
  'run-c447a1': 14_200,
  'run-e8d92b': 11_900,
  'run-5b6f30': 16_500,
}

export const MOCK_PEAK_RSS_MB: Record<string, number> = {
  'run-7f3a2c': 1_188,
  'run-91bd0e': 312,
  'run-c447a1': 624, // over the 512 MB cap → gauge pegs, OVER CAP lamp
  'run-e8d92b': 441,
  'run-5b6f30': 1_104,
}

// ── Permission matrix (workspace_write profile, consistent with the data) ────
// Grants are evidenced by policy decision records where one exists.

export const WORKSPACE_WRITE_MATRIX: { perm: Permission; granted: boolean; evidenced?: string }[] = [
  { perm: 'PERM_SANDBOX_RUN', granted: true, evidenced: 'pol-01' },
  { perm: 'PERM_WRITE_HOT', granted: true, evidenced: 'pol-02' },
  { perm: 'PERM_WRITE_COLD', granted: true },
  { perm: 'PERM_NET_EGRESS', granted: false, evidenced: 'pol-d1' },
  { perm: 'PERM_EXTERNAL_WRITE', granted: false },
  { perm: 'PERM_FILE_DELETE', granted: false, evidenced: 'pol-d2' },
  { perm: 'PERM_SCHEMA_MIGRATE', granted: false },
  { perm: 'PERM_SECRET_READ', granted: false },
  { perm: 'PERM_MODEL_ESCALATE', granted: false },
  { perm: 'PERM_CROSS_SESSION_READ', granted: false },
]

// ── Tests ────────────────────────────────────────────────────────────────────

export interface TestGroup {
  name: string
  tests: TestResult[]
  pass: number
  fail: number
}

function testGroupName(n: string): string {
  if (n.includes('::')) return n.split('::')[0]
  if (n.startsWith('…')) return '… 31 MORE'
  const seg = n.split('/')
  return seg.length > 2 ? seg.slice(0, 2).join('/') : n
}

export function groupTests(tests: TestResult[]): TestGroup[] {
  const map = new Map<string, TestResult[]>()
  for (const t of tests) {
    const g = testGroupName(t.name)
    const arr = map.get(g)
    if (arr) arr.push(t)
    else map.set(g, [t])
  }
  return [...map.entries()].map(([name, ts]) => ({
    name,
    tests: ts,
    pass: ts.filter((t) => t.state === 'pass').length,
    fail: ts.filter((t) => t.state === 'fail').length,
  }))
}

// ── Diff parsing ─────────────────────────────────────────────────────────────

export type DiffLineT = 'file' | 'meta' | 'hunk' | 'add' | 'del' | 'ctx'

export interface DiffLine {
  t: DiffLineT
  text: string
}

export interface DiffBlock {
  path: string
  lines: DiffLine[]
}

export function parseDiff(diff: string): DiffBlock[] {
  const blocks: DiffBlock[] = []
  let cur: DiffBlock | null = null
  for (const raw of diff.split('\n')) {
    if (raw.startsWith('diff --git ')) {
      const m = raw.match(/^diff --git a\/(\S+) b\/(\S+)$/)
      cur = { path: m ? m[2] : raw.slice(11), lines: [{ t: 'file', text: raw }] }
      blocks.push(cur)
    } else if (cur) {
      const t: DiffLineT = raw.startsWith('---') || raw.startsWith('+++') || raw.startsWith('index ')
        ? 'meta'
        : raw.startsWith('@@')
          ? 'hunk'
          : raw.startsWith('+')
            ? 'add'
            : raw.startsWith('-')
              ? 'del'
              : 'ctx'
      cur.lines.push({ t, text: raw })
    }
  }
  return blocks
}

// ── Honest empty state for lineages with no attested bundle ─────────────────

export const NO_BUNDLE_NOTE: Record<string, string> = {
  blocked:
    'The lineage terminated BLOCKED before attestation. Both proposals are journaled with their decisions; neither effect occurred, so there is nothing attested to verify. The denied proposals are exhibited in the AUTHORITY bay.',
  recovered:
    'A rolled-back lineage has no attested bundle. The workspace was reconciled against the checkpoint manifest and compensation was authored as a new, separately authorized lineage. The full record is in the RECOVERY bay.',
  unknown:
    'The outcome is parked for a human decision before attestation. Nothing re-runs and the workspace is preserved as evidence. The decision console is in the RECOVERY bay.',
}
