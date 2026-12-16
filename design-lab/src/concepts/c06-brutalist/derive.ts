// ─────────────────────────────────────────────────────────────────────────────
// CONCEPT 06 — NEO-BRUTALIST ENGINEERING · derived helpers
//
// Pure derivations over the shared seeded scenario. No visual code here:
// status→color mapping (with the honesty rules baked in), formatters, the
// cross-run event feed, and the workspace_write permission grid.
// ─────────────────────────────────────────────────────────────────────────────

import { RUNS } from '../../data/scenario'
import type {
  ChangedFile, LedgerEvent, Permission, Run, RunScenarioStatus, ToolCall,
} from '../../data/types'

// ── status words & block colors ──────────────────────────────────────────────

/** The oversized word for a run's terminal condition. */
export function statusWord(run: Run): string {
  switch (run.status) {
    case 'committed': return 'COMMITTED'
    case 'blocked': return 'BLOCKED'
    case 'recovered': return 'ROLLED_BACK'
    case 'incomplete': return 'INCOMPLETE'
    case 'unknown': return 'UNKNOWN'
  }
}

/**
 * Block color for a run's status. UNKNOWN is PINK — its own hazard state,
 * deliberately NOT the red of denials/fails.
 */
export function statusColor(run: Run): 'acid' | 'red' | 'black' | 'amber' | 'pink' {
  switch (run.status) {
    case 'committed': return 'acid'
    case 'blocked': return 'red'
    case 'recovered': return 'black'
    case 'incomplete': return 'amber'
    case 'unknown': return 'pink'
  }
}

export type BlockColor = 'bone' | 'black' | 'acid' | 'pink' | 'red' | 'green' | 'cobalt' | 'amber'

/** Verification state string exactly as the runtime would print it. */
export function verificationLabel(run: Run): string {
  if (run.bundle) return run.bundle.verification.state
  if (run.status === 'unknown') return 'UNKNOWN_OUTCOME'
  return 'NO BUNDLE'
}

export function verificationColor(run: Run): BlockColor {
  const v = verificationLabel(run)
  if (v === 'VERIFIED' || v === 'VERIFIED_WITH_WARNINGS') return 'acid'
  if (v === 'INCOMPLETE' || v === 'POLICY_REJECTED' || v === 'INVALID') return 'amber'
  if (v === 'UNKNOWN_OUTCOME') return 'pink'
  return 'bone' // NO BUNDLE — bone block, black text
}

export const STATUS_CHIP_COLORS: Record<RunScenarioStatus, BlockColor> = {
  committed: 'acid',
  blocked: 'red',
  recovered: 'black',
  incomplete: 'amber',
  unknown: 'pink',
}

// ── phases ───────────────────────────────────────────────────────────────────

/** Terminal phase entry (last in the sequence). */
export function terminalPhase(run: Run): Run['phases'][number] {
  return run.phases[run.phases.length - 1]
}

// ── formatters ───────────────────────────────────────────────────────────────

export const sha8 = (sha: string): string => sha.slice(0, 8)

export function fmtTime(iso: string): string {
  return iso.slice(11) // 09:41:07Z
}

export function fmtDate(iso: string): string {
  return iso.slice(0, 10) // 2026-12-11
}

export function fmtDur(ms: number): string {
  if (ms < 1000) return `${ms}ms`
  const s = Math.round(ms / 1000)
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  const r = s % 60
  if (m < 60) return r ? `${m}m ${r}s` : `${m}m`
  return `${Math.floor(m / 60)}h ${m % 60}m`
}

export function fmtBytes(b: number): string {
  if (b < 1024) return `${b} B`
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KiB`
  return `${(b / (1024 * 1024)).toFixed(1)} MiB`
}

export function fmtNum(n: number): string {
  return n.toLocaleString('en-US')
}

/** A mock ledger stamp for UI-recorded mock decisions (clearly marked MOCK). */
export function mockStampNow(): string {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}Z`
}

// ── tests / files ────────────────────────────────────────────────────────────

export function testCounts(run: Run): { observed: number; asserted: number; pass: number; fail: number } {
  const observed = run.bundle
    ? run.bundle.observed_tests
    : run.tests.filter((t) => t.source === 'observed').length
  const asserted = run.bundle
    ? run.bundle.asserted_tests
    : run.tests.filter((t) => t.source === 'asserted').length
  return {
    observed,
    asserted,
    pass: run.tests.filter((t) => t.state === 'pass').length,
    fail: run.tests.filter((t) => t.state === 'fail').length,
  }
}

export function fileChurn(files: ChangedFile[]): { additions: number; deletions: number } {
  return files.reduce(
    (acc, f) => ({ additions: acc.additions + f.additions, deletions: acc.deletions + f.deletions }),
    { additions: 0, deletions: 0 },
  )
}

// ── tier / source labels (exact terminology) ─────────────────────────────────

export function tierLabel(tc: ToolCall): 'T2 MEDIATED' | 'T1 OBSERVED' {
  return tc.tier === 'T2' ? 'T2 MEDIATED' : 'T1 OBSERVED'
}

// ── cross-run event feed (for the marquee ticker) ────────────────────────────

export interface FeedItem {
  runId: string
  runLabel: string
  event: LedgerEvent
}

export function recentEvents(limit = 14): FeedItem[] {
  const items: FeedItem[] = []
  for (const run of RUNS) {
    for (const event of run.events) items.push({ runId: run.id, runLabel: run.label, event })
  }
  items.sort((a, b) => (a.event.recorded_at < b.event.recorded_at ? 1 : -1))
  return items.slice(0, limit)
}

/** Ticker tag color for an event type — status colors only where meaningful. */
export function eventTone(eventType: string): 'red' | 'acid' | 'pink' | 'amber' | 'bone' {
  if (eventType.includes('DENIED') || eventType.includes('VIOLATION') || eventType.includes('BLOCKED') || eventType.includes('FAILED') || eventType.includes('ROLLBACK')) return 'red'
  if (eventType.includes('VERIF') || eventType === 'EXTENSION_INSTALLED' || eventType === 'MUTATION_COMMITTED' || eventType === 'POLICY_CLEARED') return 'acid'
  if (eventType.includes('AWAITING_HUMAN')) return 'pink'
  if (eventType.includes('RECOVERY') || eventType.includes('REPLAY')) return 'amber'
  return 'bone'
}

// ── permission grid (workspace_write profile) ────────────────────────────────

export interface PermissionCell {
  permission: Permission
  granted: boolean
  /** Exercised in the seeded scenario (an approval/denial record exists). */
  seen: 'approved' | 'denied' | null
}

const ALL_PERMISSIONS: Permission[] = [
  'PERM_SANDBOX_RUN', 'PERM_WRITE_HOT', 'PERM_WRITE_COLD', 'PERM_NET_EGRESS',
  'PERM_EXTERNAL_WRITE', 'PERM_FILE_DELETE', 'PERM_SCHEMA_MIGRATE', 'PERM_SECRET_READ',
  'PERM_MODEL_ESCALATE', 'PERM_CROSS_SESSION_READ',
]

const GRANTED_BY_WORKSPACE_WRITE = new Set<Permission>([
  'PERM_SANDBOX_RUN', 'PERM_WRITE_HOT', 'PERM_WRITE_COLD',
])

/**
 * The 10 permissions vs the workspace_write profile. Grants exercised in the
 * scenario are marked SEEN; the rest is the profile table (labelled as such).
 */
export function permissionGrid(): PermissionCell[] {
  const seen = new Map<Permission, 'approved' | 'denied'>()
  for (const run of RUNS) {
    for (const dec of run.policy) {
      if (dec.decision === 'STATUS_APPROVED') seen.set(dec.permission, 'approved')
      else if (!seen.get(dec.permission)) seen.set(dec.permission, 'denied')
    }
  }
  return ALL_PERMISSIONS.map((permission) => ({
    permission,
    granted: GRANTED_BY_WORKSPACE_WRITE.has(permission),
    seen: seen.get(permission) ?? null,
  }))
}

// ── diff lines ───────────────────────────────────────────────────────────────

export type DiffLineKind = 'file' | 'meta' | 'hunk' | 'add' | 'del' | 'ctx'

export interface DiffLine {
  kind: DiffLineKind
  text: string
}

export function parseDiff(diff: string): DiffLine[] {
  if (!diff.trim()) return []
  return diff.split('\n').map((text) => {
    if (text.startsWith('diff --git')) return { kind: 'file' as const, text }
    if (text.startsWith('index ') || text.startsWith('--- ') || text.startsWith('+++ ')) return { kind: 'meta' as const, text }
    if (text.startsWith('@@')) return { kind: 'hunk' as const, text }
    if (text.startsWith('+')) return { kind: 'add' as const, text }
    if (text.startsWith('-')) return { kind: 'del' as const, text }
    return { kind: 'ctx' as const, text }
  })
}
