// ─────────────────────────────────────────────────────────────────────────────
// Concept 09 · Retro-Futurist Terminal — shared types, context contract,
// formatting and terminal-native chart helpers. Prefix: rt.
// ─────────────────────────────────────────────────────────────────────────────

import { createContext, useContext } from 'react'
import type { BundleSectionName, Run, RunScenarioStatus, TaskPhase, ToolCall } from '../../data/types'

export type SectionId = 'status' | 'run' | 'evidence' | 'recovery' | 'authority'

export const SECTIONS: { key: SectionId; fk: string; label: string; alt: string }[] = [
  { key: 'status', fk: 'F1', label: 'STATUS', alt: '1' },
  { key: 'run', fk: 'F2', label: 'RUN', alt: '2' },
  { key: 'evidence', fk: 'F3', label: 'EVIDENCE', alt: '3' },
  { key: 'recovery', fk: 'F4', label: 'RECOVERY', alt: '4' },
  { key: 'authority', fk: 'F5', label: 'AUTHORITY', alt: '5' },
]

export type DecisionKind = 'INSPECT WORKSPACE' | 'DISCARD WORKSPACE' | 'ESCALATE'

export interface DecisionRecord {
  at: string
  kind: DecisionKind
  by: string
}

/** A session-recorded approval (mock — appended by APPROVE / CHANGES). */
export interface ApprovalEntry {
  runId: string
  approver: string
  decision: 'approved' | 'changes_requested'
  note: string
  at: string
  session: boolean
}

/** Shape used by the APPROVALS pane (seed rows + session rows). */
export interface ApprovalView {
  runId: string
  approver: string
  decision: 'approved' | 'rejected' | 'changes_requested'
  note: string
  at: string
  session: boolean
}

export interface VerifyAnim {
  runId: string
  step: number
  done: boolean
}

export type InspectTarget =
  | { t: 'none' }
  | { t: 'run'; runId: string }
  | { t: 'event'; runId: string; seq: number }
  | { t: 'tool'; runId: string; callId: string }
  | { t: 'policy'; runId: string; polId: string }
  | { t: 'file'; runId: string; path: string }
  | { t: 'test'; runId: string; name: string }
  | { t: 'bsec'; runId: string; name: BundleSectionName }
  | { t: 'check'; runId: string; name: string }
  | { t: 'report'; runId: string; n: number }
  | { t: 'attention'; id: string }
  | { t: 'workspace'; path: string }
  | { t: 'agent'; role: string }
  | { t: 'mandate'; runId: string }
  | { t: 'approval'; entry: ApprovalView }
  | { t: 'find'; q: string }

export interface ConsoleLine {
  id: number
  tone: 'in' | 'out' | 'err' | 'sys'
  text: string
}

/** Everything the panes need from the shell. */
export interface Sys {
  reduced: boolean
  run: Run
  section: SectionId
  goSection: (s: SectionId, focusFirst?: boolean) => void
  setRunId: (id: string) => void
  inspectTarget: InspectTarget
  inspect: (t: InspectTarget) => void
  announce: (msg: string) => void
  copySha: (sha: string) => void
  decide: (kind: DecisionKind) => void
  triggerVerify: () => void
  verifyAnim: VerifyAnim | null
  approvals: ApprovalEntry[]
  decisions: DecisionRecord[]
  activePane: string | null
  setActivePane: (id: string) => void
  selOf: (paneId: string, count: number) => number
  setSelOf: (paneId: string, idx: number) => void
  logVisible: number
  setLogVisible: (n: number) => void
  logCleared: boolean
  setLogCleared: (b: boolean) => void
}

const RtCtx = createContext<Sys | null>(null)
export const RtProvider = RtCtx.Provider

export function useRt(): Sys {
  const ctx = useContext(RtCtx)
  if (!ctx) throw new Error('useRt must be used inside the Concept 09 provider')
  return ctx
}

// ── formatting ──────────────────────────────────────────────────────────────

/** ISO → HH:MM:SS (dim timestamp column). */
export const fmtT = (iso: string): string => (iso.length >= 19 ? iso.slice(11, 19) : iso)

/** milliseconds → MM:SS (run wall clock). */
export function fmtDur(ms: number): string {
  const s = Math.round(ms / 1000)
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
}

/** milliseconds → compact duration for row cells (e.g. 35.1S / 240MS). */
export function fmtMs(ms: number): string {
  if (ms <= 0) return '0MS'
  if (ms < 1000) return `${ms}MS`
  return `${(ms / 1000).toFixed(ms >= 10000 ? 0 : 1)}S`
}

export const shortSha = (sha: string): string => `${sha.slice(0, 8)}…`

export const fmtBytes = (b: number): string => (b >= 1024 ? `${(b / 1024).toFixed(1)} KB` : `${b} B`)

export const fmtNum = (n: number): string => n.toLocaleString('en-US')

export const fmtDT = (iso: string): string => iso.replace('T', ' ')

// ── terminal-native charts ──────────────────────────────────────────────────

/** bar cells for a ratio; guarantees a visible trace for non-zero ratios. */
export function barCells(ratio: number, width = 10): [number, number] {
  const clamped = Math.max(0, Math.min(1, ratio))
  let n = Math.round(clamped * width)
  if (clamped > 0 && n === 0) n = 1
  return [n, width - n]
}

const SPARK_CHARS = ['▁', '▂', '▃', '▄', '▅', '▆', '▇']

export function spark(vals: number[]): string {
  if (!vals.length) return ''
  const max = Math.max(...vals)
  const min = Math.min(...vals)
  const span = max - min || 1
  return vals.map((v) => SPARK_CHARS[Math.min(6, Math.round(((v - min) / span) * 6))]).join('')
}

// ── status vocabulary (glyphs always paired with words) ────────────────────

export const STATUS_GLYPH: Record<RunScenarioStatus, string> = {
  committed: '◆',
  blocked: '⊘',
  recovered: '↺',
  incomplete: '△',
  unknown: '?',
}

export const STATUS_WORD: Record<RunScenarioStatus, string> = {
  committed: 'COMMITTED',
  blocked: 'BLOCKED',
  recovered: 'RECOVERED',
  incomplete: 'INCOMPLETE',
  unknown: 'UNKNOWN',
}

/** Tier column label for tables: `T2·MEDIATED` / `T1·OBSERVED`. */
export function tierLabel(tc: Pick<ToolCall, 'tier'>): string {
  return tc.tier === 'T2' ? 'T2·MEDIATED' : 'T1·OBSERVED'
}

/** Exact provenance words for data-value contexts. */
export function tierExact(tc: Pick<ToolCall, 'tier' | 'mediation'>): string {
  return tc.tier === 'T2' ? 'Mediated (T2)' : 'Observed (T1)'
}

/** Unique phase sequence reached by the lineage. */
export function phaseChain(run: Run): TaskPhase[] {
  const seen: TaskPhase[] = []
  for (const p of run.phases) {
    if (!seen.includes(p.phase)) seen.push(p.phase)
  }
  return seen
}

export function coverageOf(run: Run): { t2: number; t1: number; asserted: number } {
  return {
    t2: run.toolCalls.filter((c) => c.tier === 'T2').length,
    t1: run.toolCalls.filter((c) => c.tier === 'T1').length,
    asserted: run.tests.filter((t) => t.source === 'asserted').length,
  }
}

/** Verification state of a run, or an honest dash when no bundle exists. */
export function verifState(run: Run): string {
  return run.bundle?.verification.state ?? '—'
}

/** Seed bundle approvals + session approvals, for the selected run. */
export function combinedApprovals(run: Run, session: ApprovalEntry[]): ApprovalView[] {
  const seed: ApprovalView[] = (run.bundle?.approvals ?? []).map((a) => ({
    runId: run.id,
    approver: a.approver_asserted.id,
    decision: a.decision,
    note: a.note,
    at: a.recorded_at,
    session: false,
  }))
  const mine = session.filter((a) => a.runId === run.id)
  return [...seed, ...mine]
}
