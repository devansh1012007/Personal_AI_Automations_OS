// ─────────────────────────────────────────────────────────────────────────────
// Concept 02 — Dark Observability Cockpit · shared primitives
// Inline-SVG icons, state LEDs, chips, panels, formatting helpers, context.
// Everything is hand-built: no icon fonts, no component libraries.
// ─────────────────────────────────────────────────────────────────────────────
import { createContext, useContext } from 'react'
import type { ReactNode } from 'react'
import type { Run } from '../../data/types'

// ── Console sections ─────────────────────────────────────────────────────────

export type Section = 'overview' | 'inspector' | 'evidence' | 'recovery' | 'authority'

export const SECTIONS: { id: Section; label: string; icon: IconName; hint: string }[] = [
  { id: 'overview', label: 'Overview', icon: 'grid', hint: 'Fleet overview' },
  { id: 'inspector', label: 'Run inspector', icon: 'focus', hint: 'Mandate, sandbox, calls, policy' },
  { id: 'evidence', label: 'Evidence', icon: 'file', hint: 'Diff, tests, bundle, verification' },
  { id: 'recovery', label: 'Recovery', icon: 'rotate', hint: 'Crash reconciliation and decisions' },
  { id: 'authority', label: 'Authority', icon: 'shield', hint: 'Mandates, grants, denials, approvals' },
]

// ── Cross-component API (provided by the Concept root) ──────────────────────

export interface CkApi {
  reduced: boolean
  run: Run
  runId: string
  selectRun: (id: string, section?: Section) => void
  goto: (s: Section) => void
  toast: (msg: string) => void
  announce: (msg: string) => void
  /** increments a counter; the Evidence section re-runs verification (mock) */
  triggerVerify: () => void
  /** increments when "Verify bundle (mock)" fires (palette or button) */
  verifyTrigger: number
  activeEventIdx: number
  setActiveEventIdx: (i: number) => void
}

export const CkCtx = createContext<CkApi | null>(null)

export function useCk(): CkApi {
  const ctx = useContext(CkCtx)
  if (!ctx) throw new Error('useCk outside cockpit root')
  return ctx
}

// ── Formatting helpers (mono data, tabular numerals in CSS) ─────────────────

export function fmtTime(iso: string): string {
  return iso.slice(11, 19) // 09:41:07
}

export function fmtDay(iso: string): string {
  const m = iso.slice(5, 7)
  const d = iso.slice(8, 10)
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
  return `${months[Number(m) - 1] ?? m} ${d}`
}

export function fmtDayTime(iso: string): string {
  return `${fmtDay(iso)} ${fmtTime(iso)}`
}

export function fmtDur(ms: number): string {
  if (ms < 1000) return `${ms}ms`
  const s = ms / 1000
  if (s < 10) return `${s.toFixed(1)}s`
  if (s < 60) return `${Math.round(s)}s`
  const m = Math.floor(s / 60)
  const r = Math.round(s % 60)
  return r ? `${m}m ${r}s` : `${m}m`
}

export function fmtBytes(b: number): string {
  if (b < 1024) return `${b} B`
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} kB`
  return `${(b / (1024 * 1024)).toFixed(1)} MB`
}

export function fmtNum(n: number): string {
  return n.toLocaleString('en-US')
}

export function sha8(sha: string): string {
  return sha.slice(0, 8)
}

/** copy text with a graceful fallback, then toast */
export async function copyText(text: string, toast: (m: string) => void, label = 'Copied'): Promise<void> {
  let ok = false
  try {
    await navigator.clipboard.writeText(text)
    ok = true
  } catch {
    try {
      const ta = document.createElement('textarea')
      ta.value = text
      ta.style.position = 'fixed'
      ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.select()
      document.execCommand('copy')
      document.body.removeChild(ta)
      ok = true
    } catch {
      ok = false
    }
  }
  toast(ok ? `${label} — ${text.slice(0, 8)} copied to clipboard` : `Copy blocked by browser — ${text.slice(0, 8)}`)
}

// ── Icons — inline SVG, 1.5px strokes, currentColor ──────────────────────────

export type IconName =
  | 'back' | 'grid' | 'focus' | 'file' | 'rotate' | 'shield' | 'command' | 'activity'
  | 'pin' | 'copy' | 'lock' | 'chev-r' | 'chev-d' | 'search' | 'play' | 'pause'
  | 'close' | 'check' | 'alert' | 'clock' | 'jump' | 'unknown' | 'inspect' | 'discard' | 'escalate'

const PATHS: Record<IconName, ReactNode> = {
  back: <path d="M15 18l-6-6 6-6" />,
  grid: (
    <>
      <rect x="4" y="4" width="6.5" height="6.5" rx="1" />
      <rect x="13.5" y="4" width="6.5" height="6.5" rx="1" />
      <rect x="4" y="13.5" width="6.5" height="6.5" rx="1" />
      <rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1" />
    </>
  ),
  focus: (
    <>
      <circle cx="12" cy="12" r="6.5" />
      <path d="M12 2.5v4M12 17.5v4M2.5 12h4M17.5 12h4" />
      <circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none" />
    </>
  ),
  file: (
    <>
      <path d="M7 3h7l4 4v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z" />
      <path d="M14 3v4h4" />
      <path d="M9.5 14.5l2 2 3.5-3.5" />
    </>
  ),
  rotate: (
    <>
      <path d="M3 4v6h6" />
      <path d="M3.8 10a8.5 8.5 0 1 1 2 7.4" />
    </>
  ),
  shield: (
    <>
      <path d="M12 3l7 3v5.5c0 4.6-3 7.7-7 9.5-4-1.8-7-4.9-7-9.5V6z" />
      <path d="M9 12l2 2 4-4" />
    </>
  ),
  command: (
    <path d="M9 9V6a3 3 0 1 0-3 3h3zm0 0v6m0-6h6m-6 6H6a3 3 0 1 0 3 3v-3zm6-6V6a3 3 0 1 1 3 3h-3zm0 0v6m0 0h3a3 3 0 1 1-3 3v-3z" />
  ),
  activity: <path d="M3 12h4l3-8 4 16 3-8h4" />,
  pin: (
    <>
      <path d="M12 21s-6-5.3-6-10a6 6 0 1 1 12 0c0 4.7-6 10-6 10z" />
      <circle cx="12" cy="10.5" r="2" />
    </>
  ),
  copy: (
    <>
      <rect x="9" y="9" width="11" height="11" rx="2" />
      <path d="M5 15V5a2 2 0 0 1 2-2h10" />
    </>
  ),
  lock: (
    <>
      <rect x="5.5" y="10.5" width="13" height="9.5" rx="2" />
      <path d="M8.5 10.5V8a3.5 3.5 0 0 1 7 0v2.5" />
      <circle cx="12" cy="15.2" r="1" fill="currentColor" stroke="none" />
    </>
  ),
  'chev-r': <path d="M9 6l6 6-6 6" />,
  'chev-d': <path d="M6 9l6 6 6-6" />,
  search: (
    <>
      <circle cx="11" cy="11" r="6.5" />
      <path d="M21 21l-4.4-4.4" />
    </>
  ),
  play: <path d="M8 5.5l10.5 6.5L8 18.5z" fill="currentColor" stroke="none" />,
  pause: <path d="M7.5 5.5h3v13h-3zM13.5 5.5h3v13h-3z" fill="currentColor" stroke="none" />,
  close: <path d="M6 6l12 12M18 6L6 18" />,
  check: <path d="M4.5 12.5l5 5L19.5 7" />,
  alert: (
    <>
      <path d="M12 3.5l9.5 17h-19z" />
      <path d="M12 10v4.5" />
      <circle cx="12" cy="17.3" r="0.9" fill="currentColor" stroke="none" />
    </>
  ),
  clock: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <path d="M12 7v5.5l3.5 2" />
    </>
  ),
  jump: (
    <>
      <path d="M7 17L17 7" />
      <path d="M9.5 7H17v7.5" />
    </>
  ),
  unknown: (
    <>
      <path d="M12 3.2l7.6 4.4v8.8L12 20.8 4.4 16.4V7.6z" />
      <path d="M9.9 9.6a2.2 2.2 0 1 1 3 2c-.7.4-.9.9-.9 1.6" />
      <circle cx="12" cy="15.6" r="0.9" fill="currentColor" stroke="none" />
    </>
  ),
  inspect: (
    <>
      <rect x="4" y="4" width="16" height="16" rx="2" />
      <path d="M8 12h8M12 8v8" />
    </>
  ),
  discard: (
    <>
      <path d="M5 5l14 14" />
      <path d="M14.5 5.5L18.5 9.5" stroke="none" />
    </>
  ),
  escalate: (
    <>
      <path d="M12 20V6" />
      <path d="M6.5 11.5L12 6l5.5 5.5" />
    </>
  ),
}

export function Icon({ n, size = 18, className = '' }: { n: IconName; size?: number; className?: string }) {
  return (
    <svg
      className={`ck-icon ${className}`}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {PATHS[n]}
    </svg>
  )
}

// ── State LEDs — 8px dots, 3s breathing pulse (steady under reduced motion) ──

export type LedTone = 'cyan' | 'green' | 'amber' | 'red' | 'violet' | 'slate'

export function Led({
  tone,
  pulse = true,
  size = 8,
}: {
  tone: LedTone
  pulse?: boolean
  size?: number
}) {
  // decorative: every LED is accompanied by a text label in its context
  return (
    <span
      className={`ck-led ck-led--${tone}${pulse ? ' ck-led--pulse' : ''}`}
      style={{ width: size, height: size }}
      aria-hidden="true"
    />
  )
}

// ── Chips — mono, coloured border + text, never colour alone ─────────────────

export type ChipTone = 'cyan' | 'green' | 'amber' | 'red' | 'violet' | 'neutral'

export function Chip({
  tone = 'neutral',
  children,
  title,
}: {
  tone?: ChipTone
  children: ReactNode
  title?: string
}) {
  return (
    <span className={`ck-chip ck-chip--${tone}`} title={title}>
      {children}
    </span>
  )
}

/** Evidence tier — always text + colour: Mediated (T2) cyan / Observed (T1) violet */
export function TierChip({ tier }: { tier: 'T1' | 'T2' }) {
  return tier === 'T2'
    ? <Chip tone="cyan" title="Crossed a PAA-controlled boundary — recorded by the record proxy">Mediated (T2)</Chip>
    : <Chip tone="violet" title="Discovered from outside the harness by an observe sweep">Observed (T1)</Chip>
}

/** Provenance of a row: observed by a bundle, or asserted by an operator */
export function SourceChip({ source }: { source: 'observed' | 'asserted' }) {
  return source === 'observed'
    ? <Chip tone="cyan" title="Witnessed by an observe bundle">observed</Chip>
    : <Chip tone="amber" title="Typed by an operator — recorded, not proven">asserted</Chip>
}

/** Verification states in caps, exactly as `paa verify` prints them */
export function VerifyChip({ state }: { state: string }) {
  const tone: ChipTone =
    state === 'VERIFIED' ? 'green'
    : state === 'INCOMPLETE' ? 'amber'
    : state === 'UNKNOWN_OUTCOME' ? 'amber'
    : state === 'POLICY_REJECTED' || state === 'INVALID' ? 'red'
    : 'neutral'
  return <Chip tone={tone}>{state}</Chip>
}

/** UNKNOWN_OUTCOME gets its own iconography — a diamond question mark, amber, never red */
export function UnknownBadge({ size = 14 }: { size?: number }) {
  return <Icon n="unknown" size={size} className="ck-unknown-badge" />
}

// ── Panels (modules) — dark panel, 1px lit top edge, mono label ──────────────

export function Panel({
  label,
  right,
  children,
  span,
  className = '',
  pad = true,
  id,
}: {
  label: string
  right?: ReactNode
  children: ReactNode
  span?: 3 | 4 | 5 | 6 | 7 | 12
  className?: string
  pad?: boolean
  id?: string
}) {
  return (
    <section className={`ck-panel${pad ? '' : ' ck-panel--nopad'}${span ? ` ck-s${span}` : ''} ${className}`} id={id}>
      <header className="ck-panel-h">
        <span className="ck-panel-label">{label}</span>
        {right ? <span className="ck-panel-right">{right}</span> : null}
      </header>
      {children}
    </section>
  )
}

// ── Small data-viz pieces ────────────────────────────────────────────────────

/** Tiny risk bar 0..1 — fill colour follows risk bands, value always printed */
export function RiskBar({ value, w = 44 }: { value: number; w?: number }) {
  const v = Math.max(0, Math.min(1, value))
  const tone = v > 0.7 ? 'red' : v >= 0.35 ? 'amber' : 'cyan'
  return (
    <span className="ck-risk" title={`risk ${value.toFixed(2)} of 1.0`}>
      <span className="ck-risk-track" style={{ width: w }}>
        <span className={`ck-risk-fill ck-risk-fill--${tone}`} style={{ width: `${Math.round(v * 100)}%` }} />
      </span>
      <span className="ck-risk-val ck-mono">{value.toFixed(2)}</span>
    </span>
  )
}

/** Hand-built SVG sparkline — 1.5px cyan stroke, last point dot */
export function Sparkline({
  values,
  w = 150,
  h = 34,
  tone = 'cyan',
}: {
  values: number[]
  w?: number
  h?: number
  tone?: 'cyan' | 'violet'
}) {
  if (values.length < 2) return null
  const min = Math.min(...values)
  const max = Math.max(...values)
  const span = max - min || 1
  const pad = 3
  const pts = values.map((v, i) => {
    const x = pad + (i / (values.length - 1)) * (w - pad * 2)
    const y = h - pad - ((v - min) / span) * (h - pad * 2)
    return [x, y] as const
  })
  const d = pts.map((p, i) => `${i ? 'L' : 'M'}${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(' ')
  const last = pts[pts.length - 1]
  return (
    <svg className={`ck-spark ck-spark--${tone}`} width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden="true" focusable="false">
      <path d={d} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx={last[0]} cy={last[1]} r="2.1" fill="currentColor" />
    </svg>
  )
}

/** sha256 8-char chip with copy button (toasts the copy) */
export function ShaChip({ sha, toast, prefix = 'sha256' }: { sha: string; toast: (m: string) => void; prefix?: string }) {
  return (
    <button
      type="button"
      className="ck-sha ck-mono"
      title={`Copy ${prefix} ${sha}`}
      onClick={() => void copyText(sha, toast, `${prefix} ${sha.slice(0, 8)}`)}
    >
      <span className="ck-sha-v">{sha8(sha)}</span>
      <Icon n="copy" size={11} />
    </button>
  )
}

/** key/value line inside a module */
export function KV({ k, children, mono = true }: { k: string; children: ReactNode; mono?: boolean }) {
  return (
    <div className="ck-kv">
      <span className="ck-kv-k">{k}</span>
      <span className={`ck-kv-v${mono ? ' ck-mono' : ''}`}>{children}</span>
    </div>
  )
}

/** horizontal scroll wrapper for tables — focusable region */
export function ScrollX({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="ck-scrollx" tabIndex={0} role="region" aria-label={label}>
      {children}
    </div>
  )
}

/** table header row for the shared .ck-table grid (visual header; the
 *  scroll wrapper carries the accessible label) */
export function Th({ cols, className = '' }: { cols: string[]; className?: string }) {
  return (
    <div className={`ck-th ${className}`}>
      {cols.map((c, i) => (
        <span key={i}>{c}</span>
      ))}
    </div>
  )
}

/** classification of ledger events for tick/LED colouring */
export function eventTone(e: { event_type: string }): LedTone {
  const t = e.event_type
  if (t.includes('DENIED') || t.includes('VIOLATION') || t === 'POLICY_BLOCKED') return 'red'
  if (
    t.includes('FAILED') ||
    t.includes('ROLLBACK') ||
    t.startsWith('AWAITING') ||
    t.includes('BLOCKED')
  ) return 'amber'
  if (t === 'MUTATION_COMMITTED' || t === 'EXTENSION_INSTALLED') return 'green'
  if (t === 'MANDATE_GRANTED' || t === 'POLICY_CLEARED' || t === 'EXECUTION_STARTED') return 'cyan'
  return 'slate'
}

/** run status → LED tone (unknown is amber, never red — unknown ≠ failure) */
export function runStatusTone(status: string): LedTone {
  switch (status) {
    case 'committed': return 'green'
    case 'blocked': return 'red'
    case 'recovered': return 'cyan'
    case 'incomplete': return 'amber'
    case 'unknown': return 'amber'
    default: return 'slate'
  }
}

export function runStatusLabel(status: string): string {
  return status.toUpperCase()
}

export function outcomeTone(o: 'allow' | 'deny' | 'ask'): LedTone {
  return o === 'allow' ? 'green' : o === 'deny' ? 'red' : 'amber'
}

export function severityTone(s: 'info' | 'warning' | 'critical'): LedTone {
  return s === 'critical' ? 'red' : s === 'warning' ? 'amber' : 'cyan'
}
