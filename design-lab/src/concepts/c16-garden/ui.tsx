// ─────────────────────────────────────────────────────────────────────────────
// Concept 16 · Cultivated Runtime — shared UI primitives
// The greenhouse system object: announcements, digest inspection, run routing.
// Hand-authored SVG plants for the five seeded scenarios — deterministic,
// no randomness. Amber appears only for attention and the unopened bud.
// ─────────────────────────────────────────────────────────────────────────────

import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from 'react'
import type { Run, TaskPhase } from '../../data/types'

// ── System context ──────────────────────────────────────────────────────────

export type AreaId = 'greenhouse' | 'beds' | 'harvest' | 'grafting' | 'trellis'

export interface GhSystem {
  /** Queue a polite screen-reader announcement. */
  announce: (msg: string) => void
  /** Open the digest-inspect dialog for a full 64-hex sha256. */
  inspectDigest: (hash: string, label: string) => void
  /** Walk to a planting (optionally in a specific bed). */
  openRun: (runId: string, area?: AreaId) => void
}

export const GhCtx = createContext<GhSystem>({
  announce: () => {},
  inspectDigest: () => {},
  openRun: () => {},
})

export const useGh = () => useContext(GhCtx)

// ── Formatters ──────────────────────────────────────────────────────────────

/** `2026-12-11T09:41:07Z` → `2026-12-11 09:41:07Z` */
export const fmtTime = (iso: string): string => `${iso.slice(0, 10)} ${iso.slice(11, 19)}Z`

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

/** True once the bed has been viewed — stems draw in, petals open. */
export function useGrown(): boolean {
  const [grown, setGrown] = useState(() => prefersReducedMotion())
  useEffect(() => {
    if (prefersReducedMotion()) {
      setGrown(true)
      return
    }
    const raf = requestAnimationFrame(() => setGrown(true))
    return () => cancelAnimationFrame(raf)
  }, [])
  return grown
}

// ── Vocabulary helpers (honesty floor) ──────────────────────────────────────

export const tierWord = (tier: 'T1' | 'T2'): string =>
  tier === 'T1' ? 'Observed (T1)' : 'Mediated (T2)'

/** committed/recovered → green, blocked → clay, incomplete → wilt, unknown → amber. */
export const statusToneFine = (
  status: Run['status'],
): 'green' | 'clay' | 'amber' | 'wilt' => {
  if (status === 'committed' || status === 'recovered') return 'green'
  if (status === 'blocked') return 'clay'
  if (status === 'incomplete') return 'wilt'
  return 'amber'
}

export const statusWord = (status: Run['status']): string =>
  ({ committed: 'committed', blocked: 'blocked', recovered: 'recovered', incomplete: 'incomplete', unknown: 'unknown' })[status]

/** Verification state for a run, or an honest fallback word. */
export const verificationOf = (run: Run): string => {
  if (run.bundle) return run.bundle.verification.state
  if (run.status === 'blocked') return 'BLOCKED'
  if (run.status === 'unknown') return 'UNKNOWN_OUTCOME'
  if (run.status === 'recovered') return 'ROLLED_BACK'
  return '—'
}

/** Growth-stage gloss for a lifecycle phase — the garden word beside the real one. */
export const PHASE_GLOSS: Record<TaskPhase, string> = {
  CREATED: 'seed cracked',
  QUEUED: 'chitting',
  HYDRATING: 'rooting',
  PLANNING: 'first leaves',
  POLICY_REVIEW: 'trellis check',
  EXECUTING: 'stem growth',
  VALIDATING: 'pinching back',
  AWAITING_HUMAN: 'parked in the shed',
  COMMITTED: 'flowering',
  FAILED: 'wilt point',
  BLOCKED: 'pruned at the gate',
  ROLLED_BACK: 'transplanted',
  ABANDONED: 'composted',
}

/** Growth stage of the whole planting, for the greenhouse bench. */
export const STAGE_WORD: Record<Run['scenario'], string> = {
  primary: 'in flower — full growth',
  denied: 'pruned at the gate',
  interrupted: 'transplanted (new lineage)',
  incomplete: 'wilting — gaps in the foliage',
  unknown: 'unopened bud — parked',
}

// ── Small pieces ────────────────────────────────────────────────────────────

export function Tag({
  children,
  tone = 'loam',
}: {
  children: ReactNode
  tone?: 'loam' | 'green' | 'clay' | 'amber'
}) {
  return <span className={`gh-tag gh-tag--${tone}`}>{children}</span>
}

export function TierChip({ tier }: { tier: 'T1' | 'T2' }) {
  return (
    <span className={`gh-chip gh-chip--${tier === 'T1' ? 't1' : 't2'}`}>
      {tierWord(tier)}
    </span>
  )
}

export function AssertChip() {
  return <span className="gh-chip gh-chip--assert">Asserted</span>
}

export function OutcomeChip({ outcome }: { outcome: 'allow' | 'deny' | 'ask' }) {
  const word = { allow: 'allowed', deny: 'denied before execution', ask: 'interrupted — unknown' }[outcome]
  return (
    <span className={`gh-chip gh-chip--${outcome === 'allow' ? 'allow' : outcome === 'deny' ? 'deny' : 'ask'}`}>
      {word}
    </span>
  )
}

/** Focusable, labelled scroll region for wide tables at small widths. */
export function Scroll({
  label,
  children,
  className,
}: {
  label: string
  children: ReactNode
  className?: string
}) {
  return (
    <div className={`gh-scroll${className ? ` ${className}` : ''}`} tabIndex={0} role="region" aria-label={label}>
      {children}
    </div>
  )
}

/** A digest that opens the inspect dialog on click. */
export function DigestButton({
  hash,
  label,
  chars = 8,
}: {
  hash: string
  label: string
  chars?: number
}) {
  const { inspectDigest } = useGh()
  return (
    <button
      type="button"
      className="gh-tag"
      style={{ cursor: 'pointer' }}
      onClick={() => inspectDigest(hash, label)}
      title={`Inspect full digest — ${label}`}
    >
      {trunc(hash, chars)}
    </button>
  )
}

// ── Digest inspect dialog (focus moves in, Esc closes, focus returns) ───────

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
  const { announce } = useGh()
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
      announce('Full digest copied to the clipboard')
    } catch {
      setCopied(false)
      announce('Copy failed — the full digest is selectable as text')
    }
  }

  return (
    <div className="gh-overlay" onClick={onClose} role="presentation">
      <div
        ref={dialogRef}
        className="gh-dialog"
        role="dialog"
        aria-modal="true"
        aria-label={state.label}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <p className="gh-kicker">Plant tag · full digest</p>
        <h2 className="gh-dialog-title">{state.label}</h2>
        <pre className="gh-dialog-hash">{state.hash}</pre>
        <div className="gh-dialog-actions">
          <button type="button" className="gh-btn gh-btn--solid" onClick={copy}>
            {copied ? 'Copied to the potting bench' : 'Copy digest'}
          </button>
          <button type="button" className="gh-btn" onClick={onClose}>
            Close
          </button>
        </div>
        <p className="gh-note">
          sha256 · 64 hex characters. Digests are shown as 8 characters elsewhere in the
          greenhouse. Mock data — no runtime connected.
        </p>
      </div>
    </div>
  )
}

// ── Hand-authored SVG plants ────────────────────────────────────────────────
// Deterministic, no randomness. viewBox 0 0 120 150.

const MONO = 'var(--gh-font-mono)'

function Leaf({
  x,
  y,
  dir,
  scale = 1,
  droop = 0,
  wilt = false,
  dashed = false,
}: {
  x: number
  y: number
  dir: 1 | -1
  scale?: number
  droop?: number
  wilt?: boolean
  dashed?: boolean
}) {
  const d = `M0,0 C${8 * dir},${-8 + droop} ${22 * dir},${-10 + droop * 1.6} ${30 * dir},${-2 + droop * 2.2}
    C${22 * dir},${8 + droop * 0.4} ${8 * dir},${8} 0,2 Z`
  return (
    <g transform={`translate(${x},${y}) scale(${scale})`}>
      <path
        d={d}
        fill={dashed ? 'none' : wilt ? 'var(--gh-wilt)' : 'var(--gh-leaf)'}
        stroke={dashed ? 'var(--gh-loam-3)' : wilt ? 'var(--gh-soil-ink)' : 'var(--gh-leaf-deep)'}
        strokeWidth={dashed ? 1.4 : 1.6}
        strokeDasharray={dashed ? '4 4' : undefined}
      />
      <path
        d={`M0,1 Q${16 * dir},${droop * 0.8} ${27 * dir},${-1 + droop * 2}`}
        fill="none"
        stroke={wilt ? 'var(--gh-soil-ink)' : 'var(--gh-leaf-deep)'}
        strokeWidth={1}
        strokeDasharray={dashed ? '3 4' : undefined}
      />
    </g>
  )
}

function Soil() {
  return (
    <g>
      <ellipse cx="60" cy="136" rx="48" ry="9" fill="var(--gh-soil-2)" />
      <ellipse cx="60" cy="134" rx="40" ry="7" fill="var(--gh-soil-1)" opacity="0.7" />
    </g>
  )
}

/** Primary run — full growth with flowers. */
export function PlantFlowering({ className, style }: PlantProps) {
  const petals = [0, 60, 120, 180, 240, 300]
  return (
    <svg viewBox="0 0 120 150" className={className} style={style} aria-hidden="true" focusable="false">
      <Soil />
      {/* the seed, underground */}
      <ellipse cx="60" cy="142" rx="8" ry="5.5" fill="#8a5a2c" transform="rotate(-14 60 142)" />
      <path d="M60,144 q-6,4 -9,4 M60,144 q6,4 9,3" stroke="#8a5a2c" strokeWidth="1.2" fill="none" />
      {/* the stem */}
      <path
        d="M60,136 C56,112 64,94 60,74 C57,58 62,44 60,30"
        fill="none"
        stroke="var(--gh-sprout-deep)"
        strokeWidth="4.5"
        strokeLinecap="round"
      />
      <Leaf x={60} y={112} dir={-1} />
      <Leaf x={60} y={94} dir={1} />
      <Leaf x={60} y={76} dir={-1} scale={0.9} />
      {/* side bud on its own stalk */}
      <path d="M61,58 C70,54 74,48 76,42" fill="none" stroke="var(--gh-sprout-deep)" strokeWidth="2.4" strokeLinecap="round" />
      <ellipse cx="77" cy="39" rx="4.5" ry="7" fill="var(--gh-sprout-wash)" stroke="var(--gh-sprout-deep)" strokeWidth="1.4" />
      {/* the flower */}
      <g transform="translate(60,26)">
        {petals.map((a) => (
          <g key={a} transform={`rotate(${a})`}>
            <ellipse
              className="gh-petal"
              cx="0"
              cy="-11"
              rx="6.5"
              ry="11.5"
              fill="var(--gh-clay)"
              stroke="var(--gh-clay-deep)"
              strokeWidth="1"
            />
          </g>
        ))}
        <circle r="5.5" fill="var(--gh-clay-deep)" />
        <circle r="2" fill="var(--gh-kraft)" />
      </g>
    </svg>
  )
}

/** Denied run — a pruned branch, clean cut, tag on the shears. */
export function PlantPruned({ className, style }: PlantProps) {
  return (
    <svg viewBox="0 0 120 150" className={className} style={style} aria-hidden="true" focusable="false">
      <Soil />
      <path
        d="M60,136 C58,120 62,108 60,96"
        fill="none"
        stroke="var(--gh-sprout-deep)"
        strokeWidth="4.5"
        strokeLinecap="round"
      />
      <Leaf x={60} y={116} dir={-1} scale={0.85} />
      <Leaf x={60} y={108} dir={1} scale={0.7} />
      {/* the clean cut */}
      <ellipse cx="60" cy="95" rx="5" ry="2.6" fill="var(--gh-paper)" stroke="var(--gh-clay-deep)" strokeWidth="1.4" transform="rotate(-18 60 95)" />
      {/* the shears */}
      <path d="M48,80 L63,65 M63,80 L48,65" stroke="var(--gh-loam-2)" strokeWidth="2.6" strokeLinecap="round" />
      <circle cx="45" cy="83" r="3.4" fill="none" stroke="var(--gh-clay-deep)" strokeWidth="2" />
      <circle cx="66" cy="83" r="3.4" fill="none" stroke="var(--gh-clay-deep)" strokeWidth="2" />
      {/* the tag tied to the shears */}
      <path d="M56,76 C62,74 66,72 70,66" fill="none" stroke="var(--gh-loam-3)" strokeWidth="1.2" />
      <g transform="rotate(-8 88 56)">
        <rect x="68" y="44" width="44" height="22" rx="6" fill="var(--gh-kraft)" stroke="var(--gh-kraft-2)" strokeWidth="1.2" />
        <circle cx="74" cy="50" r="2" fill="none" stroke="var(--gh-loam-3)" strokeWidth="1" />
        <text x="90" y="59" textAnchor="middle" fontSize="10" fill="var(--gh-soil-ink)" style={{ fontFamily: MONO }}>
          pruned
        </text>
      </g>
    </svg>
  )
}

/** Interrupted run — a transplant on the grafting bench, new lineage tag. */
export function PlantTransplant({ className, style }: PlantProps) {
  return (
    <svg viewBox="0 0 120 150" className={className} style={style} aria-hidden="true" focusable="false">
      {/* the clay pot */}
      <path d="M40,110 L82,110 L75,146 L47,146 Z" fill="var(--gh-clay)" />
      <path d="M47,146 L75,146 L74,140 L48,140 Z" fill="var(--gh-clay-deep)" opacity="0.35" />
      <rect x="35" y="102" width="52" height="12" rx="6" fill="#cf9a68" />
      <ellipse cx="61" cy="110" rx="19" ry="4" fill="var(--gh-soil-2)" />
      {/* the plant, slightly tilted from the move */}
      <path
        d="M60,108 C60,94 66,82 63,68 C61,60 65,54 63,48"
        fill="none"
        stroke="var(--gh-sprout-deep)"
        strokeWidth="4"
        strokeLinecap="round"
      />
      <Leaf x={61} y={94} dir={-1} scale={0.85} />
      <Leaf x={64} y={74} dir={1} scale={0.8} />
      <ellipse cx="63" cy="43" rx="4.5" ry="7" fill="var(--gh-sprout-wash)" stroke="var(--gh-sprout-deep)" strokeWidth="1.4" />
      {/* new-lineage tag tied to the pot */}
      <path d="M84,116 C90,118 94,118 98,114" fill="none" stroke="var(--gh-loam-3)" strokeWidth="1.2" />
      <g transform="rotate(10 100 108)">
        <rect x="88" y="96" width="30" height="20" rx="6" fill="var(--gh-kraft)" stroke="var(--gh-kraft-2)" strokeWidth="1.2" />
        <path d="M96,110 q4,-7 8,-1 q4,-6 8,1" fill="none" stroke="var(--gh-sprout-deep)" strokeWidth="1.6" strokeLinecap="round" />
      </g>
    </svg>
  )
}

/** Incomplete run — partially wilted, one leaf missing (a named gap). */
export function PlantWilted({ className, style }: PlantProps) {
  return (
    <svg viewBox="0 0 120 150" className={className} style={style} aria-hidden="true" focusable="false">
      <Soil />
      <path
        d="M60,136 C62,118 56,102 60,86 C62,74 58,66 60,56"
        fill="none"
        stroke="var(--gh-sprout-deep)"
        strokeWidth="4.5"
        strokeLinecap="round"
      />
      <Leaf x={60} y={112} dir={-1} droop={3} />
      <Leaf x={60} y={94} dir={1} droop={5} wilt />
      {/* the gap — a leaf that was never observed */}
      <Leaf x={60} y={74} dir={-1} dashed droop={2} />
      {/* fallen foliage */}
      <path d="M30,132 q5,-6 10,-1 q5,-5 9,1" fill="var(--gh-wilt)" stroke="var(--gh-soil-ink)" strokeWidth="1" />
      <path d="M82,131 q4,-5 8,-1 q4,-4 7,1" fill="var(--gh-wilt)" stroke="var(--gh-soil-ink)" strokeWidth="1" />
      {/* a small, tired flower */}
      <g transform="translate(60,50)">
        <ellipse cx="-8" cy="-4" rx="4.5" ry="8" fill="var(--gh-wilt)" stroke="var(--gh-soil-ink)" strokeWidth="1" transform="rotate(-38 -8 -4)" />
        <ellipse cx="8" cy="-4" rx="4.5" ry="8" fill="var(--gh-wilt)" stroke="var(--gh-soil-ink)" strokeWidth="1" transform="rotate(38 8 -4)" />
        <ellipse cx="0" cy="0" rx="4" ry="6" fill="none" stroke="var(--gh-wilt)" strokeWidth="1.4" strokeDasharray="3 3" />
        <circle r="3" fill="var(--gh-soil-ink)" opacity="0.6" />
      </g>
    </svg>
  )
}

/** Unknown run — an unopened bud. Amber: parked, watered, waiting. */
export function PlantBud({ className, style }: PlantProps) {
  return (
    <svg viewBox="0 0 120 150" className={className} style={style} aria-hidden="true" focusable="false">
      <Soil />
      <path
        d="M60,136 C58,120 62,106 60,92 C59,84 61,78 60,70"
        fill="none"
        stroke="var(--gh-sprout-deep)"
        strokeWidth="4.5"
        strokeLinecap="round"
      />
      <Leaf x={60} y={112} dir={-1} scale={0.8} />
      <Leaf x={60} y={96} dir={1} scale={0.75} />
      {/* the closed bud */}
      <g transform="translate(60,56)">
        <ellipse cx="0" cy="0" rx="9" ry="13" fill="var(--gh-amber-wash-2)" stroke="var(--gh-amber)" strokeWidth="2" />
        <path d="M0,-12 L0,10 M-5,-11 Q-7,0 -5,10 M5,-11 Q7,0 5,10" fill="none" stroke="var(--gh-amber)" strokeWidth="1.1" />
        <path d="M-9,4 Q0,12 9,4 L7,9 Q0,15 -7,9 Z" fill="var(--gh-sprout)" stroke="var(--gh-sprout-deep)" strokeWidth="1" />
      </g>
    </svg>
  )
}

interface PlantProps {
  className?: string
  style?: CSSProperties
}

export function PlantGlyph({
  scenario,
  className,
}: {
  scenario: Run['scenario']
  className?: string
}) {
  switch (scenario) {
    case 'primary':
      return <PlantFlowering className={className} />
    case 'denied':
      return <PlantPruned className={className} />
    case 'interrupted':
      return <PlantTransplant className={className} />
    case 'incomplete':
      return <PlantWilted className={className} />
    default:
      return <PlantBud className={className} />
  }
}
