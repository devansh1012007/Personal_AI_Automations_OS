// ─────────────────────────────────────────────────────────────────────────────
// Concept 15 · Starship Bridge — shared bridge systems
// The system object every station reads from: announcements, hash inspection,
// run targeting (selection is navigation). Formatters are mono-honest:
// timestamps, durations, digests, stardates.
// ─────────────────────────────────────────────────────────────────────────────

import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import type { EvidenceTier, Run } from '../../data/types'

// ── Bridge system context ───────────────────────────────────────────────────

export type StationId = 'helm' | 'tactical' | 'science' | 'engineering' | 'ops'

export interface BridgeSystem {
  /** Queue a polite screen-reader announcement. */
  announce: (msg: string) => void
  /** Open the digest-inspect dialog with the full hash. */
  inspectHash: (hash: string, label: string) => void
  /** Target a run — retargets every station on the bridge. */
  targetRun: (runId: string) => void
  /** The currently targeted run id. */
  runId: string
  /** The active station. */
  station: StationId
}

export const BridgeCtx = createContext<BridgeSystem>({
  announce: () => {},
  inspectHash: () => {},
  targetRun: () => {},
  runId: '',
  station: 'helm',
})

export const useBridge = (): BridgeSystem => useContext(BridgeCtx)

// ── Formatters (Share Tech Mono readouts) ───────────────────────────────────

/** `2026-12-11T09:41:07Z` → `09:41:07Z` */
export const fmtClock = (iso: string): string => `${iso.slice(11, 19)}Z`

/** `2026-12-11T09:41:07Z` → `2026-12-11 09:41:07Z` */
export const fmtTime = (iso: string): string => `${iso.slice(0, 10)} ${iso.slice(11, 19)}Z`

/** 504000 → `8m 24s`; 240 → `0.24s` */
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

/** Truncated digest form: first 8 hex chars + ellipsis. */
export const trunc = (s: string, n = 8): string => (s.length > n ? `${s.slice(0, n)}…` : s)

/** Stardate derived deterministically from the seeded date: `2026.345`. */
export const stardateOf = (iso: string): string => {
  const y = Number(iso.slice(0, 4))
  const m = Number(iso.slice(5, 7))
  const d = Number(iso.slice(8, 10))
  const cum = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
  const doy = cum.slice(0, m - 1).reduce((a, b) => a + b, 0) + d
  return `${y}.${String(doy).padStart(3, '0')}`
}

/** Honest tier wording — exact strings, never colour alone. */
export const tierWord = (tier: EvidenceTier): string =>
  tier === 'T2' ? 'Mediated (T2)' : 'Observed (T1)'

/** Verification state, or an honest fallback when no bundle exists. */
export const verificationOf = (run: Run): string => {
  if (run.bundle) return run.bundle.verification.state
  if (run.status === 'blocked') return 'BLOCKED'
  if (run.status === 'unknown') return 'UNKNOWN_OUTCOME'
  if (run.status === 'recovered') return 'ROLLED_BACK'
  return '—'
}

/** Tone bucket for a run status: amber is reserved for alerts. */
export const isAmberRun = (run: Run): boolean =>
  run.status === 'blocked' || run.status === 'incomplete' || run.status === 'unknown'

/** Highest policy risk recorded on the lineage (0 when none). */
export const maxRiskOf = (run: Run): number =>
  run.policy.reduce((m, p) => Math.max(m, p.risk_score), 0)

// ── Reduced motion ──────────────────────────────────────────────────────────

export function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState<boolean>(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return false
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches
  })

  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)')
    const onChange = () => setReduced(mq.matches)
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [])

  return reduced
}

// ── Angular panel — clipped corners, 1px ion frame, restrained glow ─────────

export function Panel({
  title,
  kicker,
  right,
  tone,
  children,
  id,
}: {
  title: string
  kicker?: string
  right?: ReactNode
  tone?: 'amber'
  children: ReactNode
  id?: string
}) {
  return (
    <section className={`hb-panel${tone === 'amber' ? ' hb-panel--amber' : ''}`} id={id}>
      <div className="hb-panel-edge">
        <div className="hb-panel-body">
          <header className="hb-panel-head">
            <div>
              {kicker != null && (
                <p className={`hb-kicker${tone === 'amber' ? ' hb-kicker--amber' : ''}`}>{kicker}</p>
              )}
              <h2 className="hb-panel-title">{title}</h2>
            </div>
            {right != null && <div className="hb-panel-right">{right}</div>}
          </header>
          <div className="hb-panel-content">{children}</div>
        </div>
      </div>
    </section>
  )
}

// ── Clipped console button (edge wrapper keeps the focus ring whole) ────────

export function ClipButton({
  children,
  tone,
  block,
  ...rest
}: {
  children: ReactNode
  tone?: 'amber'
  block?: boolean
} & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  const cls = [
    'hb-cbtn',
    tone === 'amber' ? 'hb-cbtn--amber' : '',
    block ? 'hb-cbtn--block' : '',
    rest.className ?? '',
  ]
    .filter(Boolean)
    .join(' ')
  return (
    <button type="button" {...rest} className={cls}>
      <span className="hb-cbtn-edge" aria-hidden="true">
        <span className="hb-cbtn-in">{children}</span>
      </span>
    </button>
  )
}

// ── Tier chips — exact wording, always ──────────────────────────────────────

export function TierChip({ tier }: { tier: EvidenceTier }) {
  return (
    <span className={`hb-chip ${tier === 'T2' ? 'hb-chip--t2' : 'hb-chip--t1'}`}>
      {tierWord(tier)}
    </span>
  )
}

export function AssertedChip() {
  return <span className="hb-chip hb-chip--asserted">Asserted</span>
}

// ── Digest inspect button ───────────────────────────────────────────────────

export function HashButton({
  hash,
  chars = 8,
  label,
}: {
  hash: string
  chars?: number
  label: string
}) {
  const { inspectHash } = useBridge()
  return (
    <button
      type="button"
      className="hb-hash"
      onClick={() => inspectHash(hash, label)}
      title={`Inspect full digest — ${label}`}
    >
      {trunc(hash, chars)}
    </button>
  )
}

// ── Focusable horizontal scroll region for wide tables ──────────────────────

export function Scroll({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="hb-scroll" tabIndex={0} role="region" aria-label={label}>
      {children}
    </div>
  )
}

// ── Key/value fact pair ─────────────────────────────────────────────────────

export function Fact({
  k,
  tone,
  children,
}: {
  k: string
  tone?: 'amber' | 'ion'
  children: ReactNode
}) {
  return (
    <div>
      <dt className="hb-fact-k">{k}</dt>
      <dd className={`hb-fact-v${tone ? ` hb-fact-v--${tone}` : ''}`}>{children}</dd>
    </div>
  )
}

// ── Risk meter — 0..1 readout with tick marks and a word ────────────────────

export function RiskMeter({ risk, label }: { risk: number; label?: string }) {
  const pct = Math.round(Math.min(1, Math.max(0, risk)) * 100)
  const amber = risk >= 0.5
  return (
    <div className="hb-meter" role="img" aria-label={`Risk ${risk.toFixed(2)} of 1.00${label ? ` — ${label}` : ''}`}>
      <span className={`hb-meter-label${amber ? ' hb-meter-label--amber' : ''}`}>
        RISK {risk.toFixed(2)}
      </span>
      <span className="hb-meter-track">
        <span
          className={`hb-meter-fill${amber ? ' hb-meter-fill--amber' : ''}`}
          style={{ width: `${Math.max(pct, 2)}%` }}
        />
        <span className="hb-meter-ticks" />
      </span>
    </div>
  )
}

// ── Hash inspect dialog — focus moves in, Esc closes, focus returns ─────────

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
  const { announce } = useBridge()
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
    <div className="hb-overlay" onClick={onClose} role="presentation">
      <div
        ref={dialogRef}
        className="hb-dialog"
        role="dialog"
        aria-modal="true"
        aria-label={state.label}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="hb-dialog-edge">
          <div className="hb-dialog-in">
            <p className="hb-kicker">{state.label}</p>
            <p className="hb-dialog-title">sha256 · 64 hex</p>
            <pre className="hb-dialog-hash">{state.hash}</pre>
            <div className="hb-dialog-actions">
              <ClipButton onClick={copy}>{copied ? 'Copied' : 'Copy digest'}</ClipButton>
              <ClipButton onClick={onClose}>Close · ESC</ClipButton>
            </div>
            <p className="hb-dialog-note">
              Digests are truncated to 8 hex characters across the bridge. Mock data — no
              runtime connected.
            </p>
          </div>
        </div>
      </div>
    </div>
  )
}
