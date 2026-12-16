// ─────────────────────────────────────────────────────────────────────────────
// Concept 17 · Soft Instrument — shared UI system
// Atelier Plié. Neumorphism with discipline: one field, one light source.
// Raised = extrusion, pressed = groove, flat = no shadow. Text always at
// full espresso-ink contrast; every state carries a WORD, never color alone.
// ─────────────────────────────────────────────────────────────────────────────

import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import type { Run, RunScenarioStatus } from '../../data/types'
import { RUNS } from '../../data/scenario'

// ── System context ──────────────────────────────────────────────────────────

export type ChapterId = 'cluster' | 'recorder' | 'assay' | 'hatch' | 'console'

export interface PlSystem {
  /** Queue a polite screen-reader announcement. */
  announce: (msg: string) => void
  /** Open the digest-inspect dialog (full 64-hex + copy). */
  inspectDigest: (hash: string, label: string) => void
  /** Open a run's console, optionally on a specific instrument area. */
  openRun: (runId: string, chapter?: ChapterId) => void
  /** The currently selected run id. */
  runId: string
}

export const PlCtx = createContext<PlSystem>({
  announce: () => {},
  inspectDigest: () => {},
  openRun: () => {},
  runId: '',
})

export const usePl = () => useContext(PlCtx)

// ── Formatters (mono readouts everywhere) ───────────────────────────────────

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

export const trunc = (s: string, n = 8): string =>
  s.length > n ? `${s.slice(0, n)}…` : s

export const prefersReducedMotion = (): boolean =>
  typeof window !== 'undefined' &&
  window.matchMedia('(prefers-reduced-motion: reduce)').matches

/** Verification state word for a run — honest fallbacks when no bundle exists. */
export const verificationOf = (run: {
  bundle?: { verification: { state: string } }
  status: string
}): string => {
  if (run.bundle) return run.bundle.verification.state
  if (run.status === 'blocked') return 'BLOCKED'
  if (run.status === 'unknown') return 'UNKNOWN_OUTCOME'
  if (run.status === 'recovered') return 'ROLLED_BACK'
  return '— no bundle —'
}

// ── State vocabulary — WORDS first, accent second ───────────────────────────

export type Accent = 'ink' | 'lav' | 'coral' | 'amber'

/** The five dial positions, in sweep order (committed → unknown). */
export const DIAL_STATES: RunScenarioStatus[] = [
  'committed',
  'blocked',
  'recovered',
  'incomplete',
  'unknown',
]

/**
 * Accent discipline: lavender = mediated (T2) states, coral = denied/attention,
 * amber = the honest "not proven" states (incomplete / UNKNOWN_OUTCOME),
 * ink = settled. Text always uses the darkened ink variants (see tokens).
 */
export const stateAccent = (status: RunScenarioStatus): Accent => {
  switch (status) {
    case 'blocked':
      return 'coral'
    case 'recovered':
      return 'lav'
    case 'incomplete':
    case 'unknown':
      return 'amber'
    default:
      return 'ink'
  }
}

export const severityAccent = (sev: 'info' | 'warning' | 'critical'): Accent =>
  sev === 'critical' ? 'coral' : sev === 'warning' ? 'amber' : 'ink'

/** SVG stroke/fill hex per accent (markers only — text uses -ink variants). */
export const ACCENT_HEX: Record<Accent, string> = {
  ink: '#3b3733',
  lav: '#8e7cc3',
  coral: '#e5836b',
  amber: '#c9971e',
}

// ── Settle hook — 600ms dial ease-out; instant under reduced motion ─────────

/**
 * Returns the angle to render. On mount (or target change) the needle starts
 * at rest (0°) and eases to the target over 600ms via a CSS transition.
 * With prefers-reduced-motion the needle renders directly at the target.
 */
export function useSettle(target: number): number {
  const [angle, setAngle] = useState(() =>
    prefersReducedMotion() ? target : 0,
  )
  useEffect(() => {
    if (prefersReducedMotion()) {
      setAngle(target)
      return
    }
    setAngle(0)
    const raf = requestAnimationFrame(() => setAngle(target))
    return () => cancelAnimationFrame(raf)
  }, [target])
  return angle
}

// ── Engraved kicker + section head ──────────────────────────────────────────

export function Kicker({ children }: { children: ReactNode }) {
  return <p className="pl-kicker">{children}</p>
}

export function SectionHead({
  num,
  title,
  note,
  right,
  id,
}: {
  num?: string
  title: string
  note?: ReactNode
  right?: ReactNode
  id?: string
}) {
  return (
    <div className="pl-sec-head" id={id}>
      <div className="pl-sec-head-main">
        {num != null && <span className="pl-sec-num">{num}</span>}
        <h2 className="pl-sec-title">{title}</h2>
        {note != null && <p className="pl-sec-note">{note}</p>}
      </div>
      {right != null && <div className="pl-sec-right">{right}</div>}
    </div>
  )
}

/** Chapter heading — one h1 per area. */
export function ChapterHead({
  area,
  title,
  lead,
}: {
  area: string
  title: string
  lead: ReactNode
}) {
  return (
    <header className="pl-chapthead">
      <p className="pl-kicker">{area}</p>
      <h1 className="pl-h1">{title}</h1>
      <p className="pl-lead">{lead}</p>
    </header>
  )
}

// ── Word chips — the honesty floor made physical ────────────────────────────

/** State word chip (committed / blocked / …) — engraved, accent in text. */
export function StateChip({ status }: { status: RunScenarioStatus }) {
  return (
    <span className={`pl-chip pl-chip--${stateAccent(status)}`}>
      {status}
    </span>
  )
}

/** Tier chip — exact wording, engraved pit, darkened accent text. */
export function TierChip({
  tier,
}: {
  tier: 'T1' | 'T2' | 'asserted'
}) {
  if (tier === 'T2')
    return <span className="pl-chip pl-chip--lav">Mediated (T2)</span>
  if (tier === 'T1')
    return <span className="pl-chip pl-chip--coral">Observed (T1)</span>
  return <span className="pl-chip pl-chip--ink">Asserted</span>
}

/** Severity word chip for the attention slot. */
export function SeverityChip({ sev }: { sev: 'info' | 'warning' | 'critical' }) {
  return (
    <span className={`pl-chip pl-chip--${severityAccent(sev)}`}>{sev}</span>
  )
}

/** Outcome word chip for tool calls: allowed / denied / ask. */
export function OutcomeChip({ outcome }: { outcome: 'allow' | 'deny' | 'ask' }) {
  const word = outcome === 'allow' ? 'allowed' : outcome === 'deny' ? 'denied' : 'ask (pending)'
  const accent: Accent = outcome === 'deny' ? 'coral' : outcome === 'ask' ? 'amber' : 'ink'
  return <span className={`pl-chip pl-chip--${accent}`}>{word}</span>
}

/** Decision word chip: approved / blocked. */
export function DecisionChip({ decision }: { decision: string }) {
  const blocked = decision === 'STATUS_BLOCKED'
  return (
    <span className={`pl-chip pl-chip--${blocked ? 'coral' : 'ink'}`}>
      {blocked ? 'blocked' : 'approved'}
    </span>
  )
}

// ── Focusable scroll region ─────────────────────────────────────────────────

export function Scroll({
  label,
  className,
  children,
}: {
  label: string
  className?: string
  children: ReactNode
}) {
  return (
    <div
      className={className ? `pl-scroll ${className}` : 'pl-scroll'}
      tabIndex={0}
      role="region"
      aria-label={label}
    >
      {children}
    </div>
  )
}

// ── Digest button + inspect dialog ──────────────────────────────────────────

export function DigestButton({
  hash,
  label,
  chars = 8,
}: {
  hash: string
  label: string
  chars?: number
}) {
  const { inspectDigest } = usePl()
  return (
    <button
      type="button"
      className="pl-digest"
      onClick={() => inspectDigest(hash, label)}
      title={`Inspect full digest — ${label}`}
    >
      {hash.slice(0, chars)}…
    </button>
  )
}

export interface DigestDialogState {
  hash: string
  label: string
}

export function DigestDialog({
  state,
  onClose,
}: {
  state: DigestDialogState | null
  onClose: () => void
}) {
  const { announce } = usePl()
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
    <div className="pl-overlay" onClick={onClose} role="presentation">
      <div
        ref={dialogRef}
        className="pl-dialog"
        role="dialog"
        aria-modal="true"
        aria-label={state.label}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <p className="pl-kicker">{state.label}</p>
        <p className="pl-dialog-title">sha256 · 64 hex · recorded digest</p>
        <pre className="pl-dialog-hash">{state.hash}</pre>
        <div className="pl-dialog-actions">
          <button type="button" className="pl-btn pl-btn--solid" onClick={copy}>
            {copied ? 'Copied' : 'Copy digest'}
          </button>
          <button type="button" className="pl-btn" onClick={onClose}>
            Close
          </button>
        </div>
        <p className="pl-dialog-note">
          Digests are shown truncated to 8 hex elsewhere. Mock data — no runtime
          connected.
        </p>
      </div>
    </div>
  )
}

// ── SVG helpers ─────────────────────────────────────────────────────────────

const polar = (cx: number, cy: number, r: number, deg: number) => {
  const rad = (deg * Math.PI) / 180
  return { x: cx + r * Math.cos(rad), y: cy - r * Math.sin(rad) }
}

/** Arc path from startDeg to endDeg (math convention, CCW positive). */
const arcPath = (
  cx: number,
  cy: number,
  r: number,
  startDeg: number,
  endDeg: number,
): string => {
  const s = polar(cx, cy, r, startDeg)
  const e = polar(cx, cy, r, endDeg)
  const large = Math.abs(endDeg - startDeg) > 180 ? 1 : 0
  const sweep = endDeg > startDeg ? 0 : 1 // CCW in math = sweep-flag 0 in SVG
  return `M ${s.x.toFixed(2)} ${s.y.toFixed(2)} A ${r} ${r} 0 ${large} ${sweep} ${e.x.toFixed(2)} ${e.y.toFixed(2)}`
}

// ── The run dial — an embossed instrument, one needle per run ───────────────

/** Dial sweep: committed at 200° … unknown at −20° (220° gauge). */
export const dialAngle = (status: RunScenarioStatus): number =>
  200 - DIAL_STATES.indexOf(status) * 55

const DIAL_W = 196
const DIAL_H = 158
const DIAL_CX = 98
const DIAL_CY = 86
const DIAL_R = 52

export function RunDialSvg({
  run,
  size,
  settling = true,
}: {
  run: Run
  size?: number
  settling?: boolean
}) {
  const target = dialAngle(run.status)
  const angle = useSettle(target)
  const accent = stateAccent(run.status)
  const needleRot = settling ? angle : target

  // Tick words at the five labelled positions.
  const ticks = DIAL_STATES.map((s) => {
    const a = dialAngle(s)
    const inner = polar(DIAL_CX, DIAL_CY, DIAL_R - 9, a)
    const outer = polar(DIAL_CX, DIAL_CY, DIAL_R + 2, a)
    const word = polar(DIAL_CX, DIAL_CY, DIAL_R + 15, a)
    return { s, a, inner, outer, word, active: s === run.status }
  })

  return (
    <svg
      className="pl-dial-svg"
      viewBox={`0 0 ${DIAL_W} ${DIAL_H}`}
      width={size}
      role="img"
      aria-label={`Dial for ${run.id} — state ${run.status} of committed, blocked, recovered, incomplete, unknown. ${run.label}.`}
    >
      {/* base sweep — an engraved track pressed into the dial face */}
      <path
        className="pl-dial-track"
        d={arcPath(DIAL_CX, DIAL_CY, DIAL_R, 200, -20)}
      />
      {/* the active ring segment, in the state accent */}
      <path
        className={`pl-dial-seg pl-dial-seg--${accent}`}
        d={arcPath(DIAL_CX, DIAL_CY, DIAL_R, target + 14, target - 14)}
      />
      {/* five engraved ticks + their words */}
      {ticks.map((t) => (
        <g key={t.s}>
          <line
            className={t.active ? 'pl-dial-tick pl-dial-tick--on' : 'pl-dial-tick'}
            x1={t.inner.x}
            y1={t.inner.y}
            x2={t.outer.x}
            y2={t.outer.y}
          />
          <text
            className={t.active ? 'pl-dial-word pl-dial-word--on' : 'pl-dial-word'}
            x={t.word.x}
            y={t.word.y}
            textAnchor="middle"
            dominantBaseline="middle"
          >
            {t.s}
          </text>
        </g>
      ))}
      {/* needle — settles with a 600ms ease-out; instant under reduced motion */}
      <g
        className="pl-dial-needle"
        style={{ transform: `rotate(${needleRot - 90}deg)` }}
      >
        <line x1={DIAL_CX} y1={DIAL_CY} x2={DIAL_CX} y2={DIAL_CY - DIAL_R + 16} />
      </g>
      <circle className="pl-dial-hub" cx={DIAL_CX} cy={DIAL_CY} r={5.5} />
      {/* centre readout — the run id, always mono */}
      <text
        className="pl-dial-id"
        x={DIAL_CX}
        y={DIAL_CY + 34}
        textAnchor="middle"
      >
        {run.id}
      </text>
    </svg>
  )
}

// ── Budget gauge — inset track + raised thumb ───────────────────────────────

export function GaugeTrack({
  label,
  value,
  max,
  readout,
  accent = 'ink',
}: {
  label: string
  value: number
  max: number
  readout: string
  accent?: Accent
}) {
  const pct = max > 0 ? Math.max(0, Math.min(100, (value / max) * 100)) : 0
  const p = Math.max(pct, 4)
  return (
    <div className="pl-gauge">
      <div className="pl-gauge-top">
        <span className="pl-gauge-label">{label}</span>
        <span className="pl-gauge-readout">{readout}</span>
      </div>
      <div
        className="pl-gauge-track"
        role="img"
        aria-label={`${label} — ${readout}, position ${Math.round(pct)} percent of scale`}
      >
        <span
          className={`pl-gauge-fill pl-gauge-fill--${accent}`}
          style={{ width: `calc(${p}% - 8px)` }}
        />
        <span
          className="pl-gauge-thumb pl-gauge-thumb--${accent}"
          style={{ left: `calc(${p}% - 9px)` }}
        />
      </div>
    </div>
  )
}

// ── Risk knob — read-only, rotates to the recorded value ────────────────────

const KNOB_SWEEP = 120 // degrees each side of vertical

export function riskToRotation(score: number): number {
  const clamped = Math.max(0, Math.min(1, score))
  return -KNOB_SWEEP + clamped * 2 * KNOB_SWEEP
}

export function RiskKnob({
  score,
  label,
}: {
  score: number
  label: string
}) {
  const rot = useSettle(riskToRotation(score))
  const reduce = prefersReducedMotion()
  const W = 76
  const H = 76
  const cx = 38
  const cy = 40
  const r = 26
  return (
    <div className="pl-knob-face">
      <svg
        className="pl-knob-svg"
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={`${label} — recorded risk ${score.toFixed(2)} on a 0 to 1 scale. Read-only.`}
      >
        <path className="pl-knob-track" d={arcPath(cx, cy, r, 90 + KNOB_SWEEP, 90 - KNOB_SWEEP)} />
        <path className="pl-knob-seg" d={arcPath(cx, cy, r, 90 + KNOB_SWEEP, 90 + KNOB_SWEEP - 2 * KNOB_SWEEP * Math.max(0, Math.min(1, score)))} />
        <text className="pl-knob-min" x={cx - r - 4} y={cy + r + 2} textAnchor="middle">0</text>
        <text className="pl-knob-min" x={cx + r + 4} y={cy + r + 2} textAnchor="middle">1</text>
        <g
          className="pl-knob-needle"
          style={{ transform: `rotate(${(reduce ? riskToRotation(score) : rot)}deg)` }}
        >
          <line x1={cx} y1={cy} x2={cx} y2={cy - r + 8} />
        </g>
        <circle className="pl-knob-hub" cx={cx} cy={cy} r={4.5} />
      </svg>
    </div>
  )
}

// ── Capability pit — a read-only engraved toggle ────────────────────────────

export function PitToggle({
  name,
  on,
  word,
  note,
}: {
  name: string
  on: boolean
  word: string
  note?: string
}) {
  return (
    <div className="pl-pit">
      <div className="pl-pit-rail" aria-hidden="true">
        <span className={`pl-pit-knob${on ? ' is-on' : ''}`} />
      </div>
      <div className="pl-pit-body">
        <p className="pl-pit-name">{name}</p>
        <p className={`pl-pit-word pl-pit-word--${on ? 'on' : 'off'}`}>{word}</p>
        {note != null && <p className="pl-pit-note">{note}</p>}
      </div>
    </div>
  )
}

// ── Small mono stat readout ─────────────────────────────────────────────────

export function Stat({
  label,
  value,
  title,
}: {
  label: string
  value: ReactNode
  title?: string
}) {
  return (
    <p className="pl-stat" title={title}>
      <span className="pl-stat-label">{label}</span>
      <span className="pl-stat-value">{value}</span>
    </p>
  )
}

// ── Run selector — a row of raised toggle pills (active = pressed) ──────────

export function RunPills({
  runId,
  onSelect,
  label = 'Run selector',
}: {
  runId: string
  onSelect: (id: string) => void
  label?: string
}) {
  return (
    <div className="pl-pills" role="group" aria-label={label}>
      {RUNS.map((r) => {
        const on = r.id === runId
        return (
          <button
            key={r.id}
            type="button"
            className={`pl-pill${on ? ' is-on' : ''}`}
            aria-pressed={on}
            onClick={() => onSelect(r.id)}
            title={`${r.id} — ${r.label} (${r.status})`}
          >
            <span className="pl-pill-id">{r.id}</span>
            <span className={`pl-pill-state pl-pill-state--${stateAccent(r.status)}`}>
              {r.status}
            </span>
          </button>
        )
      })}
    </div>
  )
}

// ── Embossed tab rail item (shared vocabulary with the tile) ────────────────

export const AREAS: { id: ChapterId; num: string; label: string; hint: string }[] = [
  { id: 'cluster', num: '01', label: 'Instrument Cluster', hint: 'all five runs at a glance' },
  { id: 'recorder', num: '02', label: 'Flight Recorder', hint: 'per-run execution console' },
  { id: 'assay', num: '03', label: 'Assay Desk', hint: 'the evidence bundle under the loupe' },
  { id: 'hatch', num: '04', label: 'Service Hatch', hint: 'the repair console' },
  { id: 'console', num: '05', label: 'Control Console', hint: 'authority, mandates, doctrine' },
]
