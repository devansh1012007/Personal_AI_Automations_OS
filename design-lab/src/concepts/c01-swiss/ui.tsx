// ─────────────────────────────────────────────────────────────────────────────
// Concept 01 · Swiss Precision — shared UI primitives
// Flush-left grotesque, hairline rules, one red. No shadows, no radius, no
// decoration: every element here exists to carry fact.
// ─────────────────────────────────────────────────────────────────────────────

import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import type { TaskPhase } from '../../data/types'

// ── System context ──────────────────────────────────────────────────────────

export type ChapterId = 'overview' | 'executions' | 'evidence' | 'recovery' | 'authority'

export interface SwSystem {
  /** Queue a polite screen-reader announcement. */
  announce: (msg: string) => void
  /** Open the hash-inspect dialog for a full digest. */
  inspectHash: (hash: string, label: string) => void
  /** Open a run dossier (optionally in a specific chapter). */
  openRun: (runId: string, chapter?: ChapterId) => void
}

export const SwCtx = createContext<SwSystem>({
  announce: () => {},
  inspectHash: () => {},
  openRun: () => {},
})

export const useSw = () => useContext(SwCtx)

// ── Formatters (tabular, honest) ────────────────────────────────────────────

/** `2026-12-11T09:41:07Z` → `2026-12-11 09:41:07Z` */
export const fmtTime = (iso: string): string =>
  `${iso.slice(0, 10)} ${iso.slice(11, 19)}Z`

/** Clock part only: `09:41:07` */
export const fmtClock = (iso: string): string => iso.slice(11, 19)

/** Duration: 504000 → `8m 24s`; 240 → `0.24s` */
export const fmtDur = (ms: number): string => {
  if (ms >= 60_000) {
    const m = Math.floor(ms / 60_000)
    const s = Math.round((ms % 60_000) / 1000)
    return s === 0 ? `${m}m` : `${m}m ${s}s`
  }
  return `${(ms / 1000).toFixed(ms < 1000 ? 2 : 1)}s`
}

export const fmtInt = (n: number): string => n.toLocaleString('en-US')

export const fmtBytes = (b: number): string => {
  if (b >= 1024 * 1024) return `${(b / (1024 * 1024)).toFixed(2)} MiB`
  if (b >= 1024) return `${(b / 1024).toFixed(1)} KiB`
  return `${b} B`
}

export const trunc = (s: string, n = 8): string => (s.length > n ? `${s.slice(0, n)}…` : s)

export const prefersReducedMotion = (): boolean =>
  typeof window !== 'undefined' &&
  window.matchMedia('(prefers-reduced-motion: reduce)').matches

/** Verification state for the index: from the bundle, or an honest fallback. */
export const verificationOf = (run: { bundle?: { verification: { state: string } }; status: string }): string => {
  if (run.bundle) return run.bundle.verification.state
  if (run.status === 'blocked') return 'BLOCKED'
  if (run.status === 'unknown') return 'UNKNOWN_OUTCOME'
  return '—'
}

// ── Small typographic pieces ────────────────────────────────────────────────

export function Kicker({ children }: { children: ReactNode }) {
  return <p className="sw-kicker">{children}</p>
}

export function ChapterHead({
  num,
  kicker,
  title,
  lead,
  keyFact,
}: {
  num: string
  kicker: string
  title: string
  lead: ReactNode
  keyFact?: ReactNode
}) {
  return (
    <header className="sw-chapthead">
      <p className="sw-kicker">
        <span className="sw-red">Chapter {num}</span> · {kicker}
      </p>
      <h1 className="sw-h1">{title}</h1>
      <p className="sw-lead">{lead}</p>
      {keyFact != null && <p className="sw-keyfact">{keyFact}</p>}
    </header>
  )
}

export function SectionTitle({
  num,
  title,
  right,
  id,
}: {
  num?: string
  title: string
  right?: ReactNode
  id?: string
}) {
  return (
    <div className="sw-sec-head">
      {num != null && <span className="sw-sec-num">{num}</span>}
      <h2 className="sw-sec-title" id={id}>
        {title}
      </h2>
      {right != null && <div className="sw-sec-right">{right}</div>}
    </div>
  )
}

export function Dot({ tone }: { tone: 'green' | 'amber' | 'red' | 'grey' }) {
  return <span className={`sw-dot sw-dot--${tone}`} aria-hidden="true" />
}

export function Token({
  children,
  tone = 'ink',
}: {
  children: ReactNode
  tone?: 'ink' | 'red' | 'dim'
}) {
  return <span className={`sw-token sw-token--${tone}`}>{children}</span>
}

/** Status → dot tone. Blocked/unknown get red; incomplete gets amber. */
export function statusDotTone(status: string): 'green' | 'amber' | 'red' | 'grey' {
  if (status === 'committed' || status === 'recovered') return 'green'
  if (status === 'incomplete' || status === 'unknown') return 'amber'
  if (status === 'blocked') return 'red'
  return 'grey'
}

// ── Hash inspect button ─────────────────────────────────────────────────────

export function HashButton({
  hash,
  chars = 8,
  label,
  inline = false,
}: {
  hash: string
  chars?: number
  label: string
  inline?: boolean
}) {
  const { inspectHash } = useSw()
  return (
    <button
      type="button"
      className={`sw-hash${inline ? ' sw-hash--inline14' : ''}`}
      onClick={() => inspectHash(hash, label)}
      title={`Inspect full digest — ${label}`}
    >
      {hash.slice(0, chars)}…
    </button>
  )
}

// ── Focusable scroll region for tables ──────────────────────────────────────

export function Scroll({
  label,
  children,
}: {
  label: string
  children: ReactNode
}) {
  return (
    <div className="sw-scroll" tabIndex={0} role="region" aria-label={label}>
      {children}
    </div>
  )
}

// ── Lifecycle phase strip ───────────────────────────────────────────────────

export interface PhaseEntry {
  phase: TaskPhase
  at: string
  note?: string
}

export function PhaseStrip({
  phases,
  onJump,
}: {
  phases: PhaseEntry[]
  onJump: (phase: TaskPhase) => void
}) {
  const seen = new Set<string>()
  const segs = phases.filter((p) => {
    if (seen.has(p.phase)) return false
    seen.add(p.phase)
    return true
  })
  const terminal = phases.length > 0 ? phases[phases.length - 1].phase : undefined
  return (
    <div className="sw-phase" role="group" aria-label="Lifecycle phases — activate a segment to jump to its event">
      {segs.map((p) => (
        <button
          key={p.phase}
          type="button"
          className={`sw-phase-seg${p.phase === terminal ? ' is-terminal' : ''}`}
          onClick={() => onJump(p.phase)}
          title={`Jump to the event that marked ${p.phase}`}
        >
          <span className="sw-phase-name">{p.phase}</span>
          <span className="sw-phase-at">{fmtClock(p.at)}</span>
        </button>
      ))}
    </div>
  )
}

// ── Tiny inline duration bar ────────────────────────────────────────────────

export function Bar({ value, max }: { value: number; max: number }) {
  const w = max > 0 ? Math.max(2, Math.round((value / max) * 100)) : 2
  return (
    <span className="sw-bar" aria-hidden="true">
      <span style={{ width: `${w}%` }} />
    </span>
  )
}

// ── Sparkline — hand-built SVG, ink strokes 1.5px, log scale ────────────────

export function Sparkline({
  values,
  label,
  height = 104,
}: {
  values: number[]
  label: string
  height?: number
}) {
  const W = 640
  const H = height
  const padX = 8
  const padTop = 18
  const padBottom = 20
  if (values.length === 0) return null
  const max = Math.max(...values)
  const min = Math.min(...values)
  const lo = Math.log10(Math.max(min, 1))
  const hi = Math.log10(Math.max(max, 10))
  const span = hi - lo || 1
  const x = (i: number) =>
    padX + (values.length === 1 ? 0 : (i / (values.length - 1)) * (W - padX * 2))
  const y = (v: number) =>
    H - padBottom - ((Math.log10(Math.max(v, 1)) - lo) / span) * (H - padTop - padBottom)
  const pts = values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ')
  return (
    <div className="sw-sparkwrap">
      <svg
        className="sw-spark"
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={`${label} — fastest ${fmtDur(min)}, slowest ${fmtDur(max)}, log scale`}
      >
        <line className="sw-spark-grid" x1={padX} y1={H - padBottom} x2={W - padX} y2={H - padBottom} />
        <line className="sw-spark-grid" x1={padX} y1={padTop} x2={W - padX} y2={padTop} />
        <polyline points={pts} />
        {values.map((v, i) => (
          <circle key={i} cx={x(i)} cy={y(v)} r={2.25} />
        ))}
        <text x={padX} y={H - 6}>
          min {fmtDur(min)}
        </text>
        <text x={W - padX} y={H - 6} textAnchor="end">
          max {fmtDur(max)} · log scale
        </text>
      </svg>
    </div>
  )
}

// ── Hash inspect dialog ─────────────────────────────────────────────────────

export interface HashDialogState {
  hash: string
  label: string
}

export function HashDialog({
  state,
  onClose,
}: {
  state: HashDialogState | null
  onClose: () => void
}) {
  const { announce } = useSw()
  const dialogRef = useRef<HTMLDivElement>(null)
  const [copied, setCopied] = useState(false)
  const lastFocus = useRef<Element | null>(null)

  useEffect(() => {
    if (!state) return
    lastFocus.current = document.activeElement
    setCopied(false)
    const t = window.setTimeout(() => dialogRef.current?.focus(), 0)
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose()
        return
      }
      // Simple focus trap: keep Tab cycling inside the dialog.
      if (e.key === 'Tab' && dialogRef.current) {
        const focusables = dialogRef.current.querySelectorAll<HTMLElement>(
          'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])',
        )
        if (focusables.length === 0) return
        const first = focusables[0]
        const last = focusables[focusables.length - 1]
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault()
          last.focus()
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault()
          first.focus()
        }
      }
    }
    document.addEventListener('keydown', onKey)
    return () => {
      window.clearTimeout(t)
      document.removeEventListener('keydown', onKey)
      if (lastFocus.current instanceof HTMLElement) lastFocus.current.focus()
    }
  }, [state, onClose])

  if (!state) return null

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(state.hash)
      setCopied(true)
      announce('Full digest copied to clipboard')
    } catch {
      setCopied(false)
      announce('Copy failed — select the digest text directly')
    }
  }

  return (
    <div
      className="sw-overlay"
      onClick={onClose}
      role="presentation"
    >
      <div
        ref={dialogRef}
        className="sw-dialog"
        role="dialog"
        aria-modal="true"
        aria-label={state.label}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <p className="sw-kicker">{state.label}</p>
        <p className="sw-dialog-title">sha256 · 64 hex</p>
        <pre className="sw-dialog-hash">{state.hash}</pre>
        <div className="sw-dialog-actions">
          <button type="button" className="sw-btn sw-btn--solid" onClick={copy}>
            {copied ? 'Copied' : 'Copy digest'}
          </button>
          <button type="button" className="sw-btn" onClick={onClose}>
            Close
          </button>
        </div>
        <p className="sw-dialog-note">
          Truncated digests are shown as 8 hex characters throughout. Mock data — no runtime connected.
        </p>
      </div>
    </div>
  )
}
