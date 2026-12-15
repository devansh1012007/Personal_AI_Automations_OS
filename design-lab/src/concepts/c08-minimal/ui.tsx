// ─────────────────────────────────────────────────────────────────────────────
// Concept 08 · Modernist Minimalism (Stille) — shared primitives & vocabulary
//
// The quiet parts: dots, hairlines, hashes, bars, and words. Every component
// here is deliberately almost nothing — spacing, weight and wording carry the
// hierarchy. Data comes only from ../../data/scenario (shared, seeded, mock).
// ─────────────────────────────────────────────────────────────────────────────
import {
  createContext,
  useContext,
  useRef,
  type CSSProperties,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
} from 'react'

import { RUNS } from '../../data/scenario'
import type { MediationMode, Run, RunScenarioStatus, Severity } from '../../data/types'

// ── Areas ────────────────────────────────────────────────────────────────────

export type MnArea = 'overview' | 'runs' | 'evidence' | 'recovery' | 'authority'

export const AREAS: { id: MnArea; label: string }[] = [
  { id: 'overview', label: 'Overview' },
  { id: 'runs', label: 'Runs' },
  { id: 'evidence', label: 'Evidence' },
  { id: 'recovery', label: 'Recovery' },
  { id: 'authority', label: 'Authority' },
]

// ── System context ───────────────────────────────────────────────────────────

export interface MnSys {
  area: MnArea
  goArea: (a: MnArea) => void
  runId: string
  openRun: (id: string, area?: MnArea) => void
  stepRun: (dir: -1 | 1) => void
  announce: (msg: string) => void
  copy: (text: string) => void
  openPalette: () => void
  verifyTick: number
  requestVerify: () => void
}

export const MnCtx = createContext<MnSys | null>(null)

export function useMn(): MnSys {
  const v = useContext(MnCtx)
  if (!v) throw new Error('useMn used outside MnCtx provider')
  return v
}

// ── Formatting (UTC, quiet) ──────────────────────────────────────────────────

const dateFmt = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC',
})
const timeFmt = new Intl.DateTimeFormat('en-GB', {
  hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false, timeZone: 'UTC',
})

export const fmtDate = (iso: string): string => dateFmt.format(new Date(iso))
export const fmtTime = (iso: string): string => timeFmt.format(new Date(iso))
export const fmtDateTime = (iso: string): string => `${fmtDate(iso)}, ${fmtTime(iso)} UTC`

export function fmtDur(ms: number): string {
  if (ms < 1000) return `${ms} ms`
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`
  const m = Math.floor(ms / 60_000)
  const s = Math.round((ms % 60_000) / 1000)
  return s === 0 ? `${m}m` : `${m}m ${String(s).padStart(2, '0')}s`
}

export const fmtBytes = (n: number): string => `${n.toLocaleString('en-US')} B`
export const fmtInt = (n: number): string => n.toLocaleString('en-US')

export function prefersReduced(): boolean {
  return typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

// ── Status vocabulary (honest, exactly as the runtime says it) ───────────────

export type Tone = 'green' | 'amber' | 'red' | 'blue' | 'ink'

export const STATUS_TONE: Record<RunScenarioStatus, Tone> = {
  committed: 'green',
  blocked: 'red',
  recovered: 'ink',
  incomplete: 'amber',
  unknown: 'amber',
}

export const STATUS_LABEL: Record<RunScenarioStatus, string> = {
  committed: 'Committed',
  blocked: 'Blocked',
  recovered: 'Recovered',
  incomplete: 'Incomplete',
  unknown: 'Unknown',
}

export const SEV_TONE: Record<Severity, Tone> = {
  info: 'blue',
  warning: 'amber',
  critical: 'red',
}

export const SEV_LABEL: Record<Severity, string> = {
  info: 'Low',
  warning: 'Medium',
  critical: 'Critical',
}

/** Tiers are vocabulary, not decoration: Mediated (T2) / Observed (T1). */
export function tierText(mediation: MediationMode): string {
  return mediation === 'mediated' ? 'Mediated (T2)' : 'Observed (T1)'
}

export interface VInfo {
  text: string
  tone: Tone
  detail: string
}

/** The run's verification truth — never invents a state the data does not hold. */
export function runVerification(run: Run): VInfo {
  if (run.bundle) {
    const st = run.bundle.verification.state
    return {
      text: st,
      tone: st === 'VERIFIED' ? 'green' : 'amber',
      detail: `exit ${run.bundle.verification.exit_code} · verified ${fmtDateTime(run.bundle.verification.verified_at)}`,
    }
  }
  if (run.status === 'unknown') {
    return { text: 'UNKNOWN_OUTCOME', tone: 'amber', detail: 'outcome parked for a human decision — not graded' }
  }
  if (run.status === 'blocked') {
    return { text: 'No bundle', tone: 'ink', detail: 'the lineage terminated BLOCKED before attestation' }
  }
  return { text: 'No bundle', tone: 'ink', detail: 'no attested evidence bundle exists for this run' }
}

// ── Primitives ───────────────────────────────────────────────────────────────

/** The only glyph in the system: a 6px status dot, always paired with words. */
export function Dot({ tone }: { tone: Tone }) {
  return <span className={`mn-dot mn-dot--${tone}`} aria-hidden="true" />
}

/** A tiny inline bar — 4px, ink at 20% track, ink fill. The number sits beside it. */
export function Bar({ pct }: { pct: number }) {
  const w = Math.max(3, Math.min(100, pct))
  return (
    <span className="mn-bar" aria-hidden="true">
      <span className="mn-bar-fill" style={{ width: `${w}%` }} />
    </span>
  )
}

/** A digest: 10 characters, tabular, copy-on-click. The full value never renders inline. */
export function Hash({ value, label = 'digest' }: { value: string; label?: string }) {
  const { copy } = useMn()
  const short = value.slice(0, 10)
  return (
    <button
      type="button"
      className="mn-hash"
      title={`Copy ${label} ${value}`}
      aria-label={`Copy ${label} ${short}…`}
      onClick={() => copy(value)}
    >
      {short}…
    </button>
  )
}

/** An honest quiet empty state — named, never blanked. */
export function Empty({ children }: { children: ReactNode }) {
  return <p className="mn-empty">{children}</p>
}

/** Content is separated by hairlines and spacing only. */
export function Section({
  id, title, aside, children,
}: { id: string; title: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <section className="mn-section" aria-labelledby={id}>
      <div className="mn-section-head">
        <h2 id={id}>{title}</h2>
        {aside ? <div className="mn-section-aside mn-noprint">{aside}</div> : null}
      </div>
      {children}
    </section>
  )
}

/** View header: h1, lead, and the one serif-italic human note. */
export function ViewHead({ title, lead, note }: { title: string; lead: string; note?: string }) {
  return (
    <header className="mn-viewhead">
      <h1>{title}</h1>
      <p className="mn-lead">{lead}</p>
      {note ? <p className="mn-note">{note}</p> : null}
    </header>
  )
}

/** The run's facts as a definition list — mandate, harness, workspace, duration, verification. */
export function FactSheet({ run }: { run: Run }) {
  const v = runVerification(run)
  return (
    <dl className="mn-dl">
      <div className="mn-dl-row">
        <dt>Mandate</dt>
        <dd>
          {run.mandate.id} · {run.mandate.basis} · {run.mandate.policy.label} ·{' '}
          {run.mandate.requester_asserted.id} (asserted)
        </dd>
      </div>
      <div className="mn-dl-row">
        <dt>Harness</dt>
        <dd>
          {run.task.harness} {run.task.harness_version} · {run.task.modality}
        </dd>
      </div>
      <div className="mn-dl-row">
        <dt>Workspace</dt>
        <dd>
          {run.workspace.path} · {run.sandbox.backend} / {run.sandbox.isolation} · network denied
        </dd>
      </div>
      <div className="mn-dl-row">
        <dt>Duration</dt>
        <dd>
          {fmtDur(run.duration_ms)} · {fmtDate(run.started_at)}
          {run.ended_at
            ? `, ${fmtTime(run.started_at)} – ${fmtTime(run.ended_at)} UTC`
            : `, ${fmtTime(run.started_at)} UTC — not ended`}
        </dd>
      </div>
      <div className="mn-dl-row">
        <dt>Verification</dt>
        <dd>
          <Dot tone={v.tone} /> {v.text} <span className="mn-grey">— {v.detail}</span>
        </dd>
      </div>
    </dl>
  )
}

/** A quiet prev/next control for walking the five runs. */
export function RunSwitcher({ run }: { run: Run }) {
  const { stepRun } = useMn()
  const idx = RUNS.findIndex((r) => r.id === run.id)
  const prevRef = useRef<HTMLButtonElement>(null)
  const nextRef = useRef<HTMLButtonElement>(null)
  const hasPrev = idx > 0
  const hasNext = idx >= 0 && idx < RUNS.length - 1

  const step = (dir: -1 | 1) => {
    stepRun(dir)
    // If this direction just ran out, the clicked button will be disabled —
    // keep keyboard users inside the control by moving focus across.
    const stillHas = dir === -1 ? idx - 1 > 0 : idx + 1 < RUNS.length - 1
    window.setTimeout(() => {
      if (!stillHas) {
        if (dir === -1) nextRef.current?.focus()
        else prevRef.current?.focus()
      }
    }, 0)
  }

  return (
    <span className="mn-switch">
      <button ref={prevRef} type="button" className="mn-linkbtn" disabled={!hasPrev} onClick={() => step(-1)}>
        ← Previous
      </button>
      <span className="mn-sep" aria-hidden="true">·</span>
      <button ref={nextRef} type="button" className="mn-linkbtn" disabled={!hasNext} onClick={() => step(1)}>
        Next →
      </button>
    </span>
  )
}

/** List-row entrance: 180ms fade + 4px translate, 40ms stagger, capped at six rows. */
export function stagger(i: number): CSSProperties {
  return { '--mn-i': String(Math.min(i, 6)) } as unknown as CSSProperties
}

/** j/k or ↑↓ move real focus through a list of rows. */
export function handleListKeys(e: ReactKeyboardEvent<HTMLElement>, selector: string): void {
  if (!['j', 'k', 'ArrowDown', 'ArrowUp'].includes(e.key)) return
  const root = e.currentTarget
  const rows = Array.from(root.querySelectorAll<HTMLButtonElement>(selector))
  if (!rows.length) return
  const cur = rows.findIndex((r) => r === document.activeElement)
  let next = -1
  if (e.key === 'j' || e.key === 'ArrowDown') next = Math.min(cur + 1, rows.length - 1)
  else if (e.key === 'k' || e.key === 'ArrowUp') next = Math.max(cur - 1, 0)
  if (next < 0) return
  e.preventDefault()
  rows[next]?.focus()
}

/** Small helper: focus an element by id, used by roving lists. */
export function focusId(id: string): void {
  ;(document.getElementById(id) as HTMLButtonElement | null)?.focus()
}
