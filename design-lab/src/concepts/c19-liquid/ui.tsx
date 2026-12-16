// ─────────────────────────────────────────────────────────────────────────────
// Concept 19 · Liquid States — shared UI primitives
//
// The runtime is liquid metal: mercury blobs on a deep slate field, molten
// copper reserved for attention / the unknown / human decisions. Every label
// sits on a solid plate. Blobs are deterministic SVG paths — no per-render
// randomness: the same seed always pours the same blob.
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
import type { Run } from '../../data/types'

// ── System context ──────────────────────────────────────────────────────────

export type AreaId = 'pool' | 'stream' | 'assay' | 'settle' | 'vessel'

export interface LqSystem {
  /** Queue a polite screen-reader announcement. */
  announce: (msg: string) => void
  /** Open the digest-inspect dialog (full 64-hex + copy). */
  inspectDigest: (hash: string, label: string) => void
  /** Select a run and (optionally) travel to an area. */
  openRun: (runId: string, area?: AreaId) => void
  /** The currently selected run id (shared by Stream / Assay / Settle). */
  selectedRunId: string
}

export const LqCtx = createContext<LqSystem>({
  announce: () => {},
  inspectDigest: () => {},
  openRun: () => {},
  selectedRunId: '',
})

export const useLq = () => useContext(LqCtx)

// ── Formatters (tabular, honest) ────────────────────────────────────────────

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

// ── Material states — every physical state has its word ─────────────────────

export interface MaterialState {
  /** The material word — what the metal did. */
  material: string
  /** The ledger word — what the runtime recorded. */
  word: string
  /** Short key phrase composed from the run's caveat (full caveat on the lens). */
  key: string
}

export const materialStateOf = (run: Run): MaterialState => {
  switch (run.scenario) {
    case 'primary':
      return {
        material: 'SETTLED',
        word: 'committed · verified',
        key: 'verified is not trusted',
      }
    case 'interrupted':
      return {
        material: 'SETTLED · STRATA',
        word: 'recovered · rolled back',
        key: 'compensation, not undo',
      }
    case 'denied':
      return {
        material: 'HARDENED',
        word: 'denied by rule',
        key: 'the proxy said no',
      }
    case 'incomplete':
      return {
        material: 'SHORT POUR',
        word: 'incomplete evidence',
        key: 'missing items are named',
      }
    case 'unknown':
      return {
        material: 'SUSPENDED',
        word: 'unknown outcome',
        key: 'neither passed nor failed',
      }
  }
}

/** Verification state, honest fallback when no bundle exists. */
export const verificationOf = (run: Run): string => {
  if (run.bundle) return run.bundle.verification.state
  if (run.status === 'blocked') return 'BLOCKED'
  if (run.status === 'unknown') return 'UNKNOWN_OUTCOME'
  return '— no bundle —'
}

// ── Deterministic blob geometry ─────────────────────────────────────────────
//
// Seeded PRNG + closed Catmull-Rom → cubic Bézier. Same seed, same blob,
// every render. No Math.random anywhere in this concept.

export function hashStr(s: string): number {
  let h = 2166136261
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  return h >>> 0
}

export function mulberry32(seed: number): () => number {
  let a = seed
  return () => {
    a |= 0
    a = (a + 0x6d2b79f5) | 0
    let t = Math.imul(a ^ (a >>> 15), 1 | a)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

export interface BlobOpts {
  /** Sample points around the circle. */
  points?: number
  /** Radius jitter — 0 is a perfect disc, 0.2 is an organic blob. */
  jitter?: number
  /** Depth of a notch (0..0.8) — the missing-volume cut. */
  dent?: number
  /** First of the two dented sample indices. */
  dentAt?: number
}

/** A smooth closed mercury-blob path centered on (0,0). */
export function blobPath(seed: string, r: number, opts: BlobOpts = {}): string {
  const { points = 8, jitter = 0.14, dent = 0, dentAt = 0 } = opts
  const rand = mulberry32(hashStr(seed))
  const n = points
  const pts: Array<[number, number]> = []
  for (let i = 0; i < n; i++) {
    const ang = (i / n) * Math.PI * 2 - Math.PI / 2
    let rr = r * (1 - jitter + rand() * jitter * 2)
    if (dent > 0 && (i === dentAt || i === (dentAt + 1) % n)) {
      rr = r * (1 - dent)
    }
    pts.push([Math.cos(ang) * rr, Math.sin(ang) * rr])
  }
  let d = `M ${pts[0][0].toFixed(1)} ${pts[0][1].toFixed(1)}`
  for (let i = 0; i < n; i++) {
    const p0 = pts[(i - 1 + n) % n]
    const p1 = pts[i]
    const p2 = pts[(i + 1) % n]
    const p3 = pts[(i + 2) % n]
    const c1x = p1[0] + (p2[0] - p0[0]) / 6
    const c1y = p1[1] + (p2[1] - p0[1]) / 6
    const c2x = p2[0] - (p3[0] - p1[0]) / 6
    const c2y = p2[1] - (p3[1] - p1[1]) / 6
    d += ` C ${c1x.toFixed(1)} ${c1y.toFixed(1)}, ${c2x.toFixed(1)} ${c2y.toFixed(1)}, ${p2[0].toFixed(1)} ${p2[1].toFixed(1)}`
  }
  return `${d} Z`
}

/** A sharply-faceted polygon — a denial is a hard boundary. */
export function shardPoints(seed: string, r: number, verts = 7): string {
  const rand = mulberry32(hashStr(seed))
  const pts: string[] = []
  for (let i = 0; i < verts; i++) {
    const ang = (i / verts) * Math.PI * 2 - Math.PI / 2
    const rr = r * (0.55 + rand() * 0.75)
    pts.push(`${(Math.cos(ang) * rr).toFixed(1)},${(Math.sin(ang) * rr).toFixed(1)}`)
  }
  return pts.join(' ')
}

/** The suspended droplet — motionless, hovering above the pool plane. */
export const DROPLET_PATH =
  'M 0 -54 C 15 -27 37 -8 37 15 C 37 40 20 56 0 56 C -20 56 -37 40 -37 15 C -37 -8 -15 -27 0 -54 Z'

// ── The goo filter — blur + alpha contrast, blobs merge and split ───────────

export function GooDefs({ uid }: { uid: string }) {
  return (
    <defs>
      <filter id={`lq-goo-${uid}`} x="-25%" y="-25%" width="150%" height="150%">
        <feGaussianBlur in="SourceGraphic" stdDeviation="10" result="lq-blur" />
        <feColorMatrix
          in="lq-blur"
          type="matrix"
          mode="matrix"
          values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 26 -13"
          result="lq-goo"
        />
        <feComposite in="SourceGraphic" in2="lq-goo" operator="atop" />
      </filter>
      <radialGradient id={`lq-merc-${uid}`} cx="38%" cy="30%" r="85%">
        <stop offset="0%" stopColor="#f4f8fb" />
        <stop offset="45%" stopColor="#c9d3dc" />
        <stop offset="100%" stopColor="#8b99a7" />
      </radialGradient>
      <radialGradient id={`lq-mercdeep-${uid}`} cx="42%" cy="34%" r="90%">
        <stop offset="0%" stopColor="#c9d3dc" />
        <stop offset="60%" stopColor="#9aa8b5" />
        <stop offset="100%" stopColor="#6f7d8b" />
      </radialGradient>
      <radialGradient id={`lq-copper-${uid}`} cx="38%" cy="30%" r="85%">
        <stop offset="0%" stopColor="#f4c9a8" />
        <stop offset="48%" stopColor="#e08d5a" />
        <stop offset="100%" stopColor="#a95f34" />
      </radialGradient>
    </defs>
  )
}

// ── Small typographic pieces ────────────────────────────────────────────────

export function Kicker({ children }: { children: ReactNode }) {
  return <p className="lq-kicker">{children}</p>
}

export function AreaHead({
  num,
  title,
  lead,
  stateWord,
}: {
  num: string
  title: string
  lead: ReactNode
  stateWord?: ReactNode
}) {
  return (
    <header className="lq-areahead">
      <p className="lq-kicker">
        <span className="lq-copper">Area {num}</span> · Liquid States
      </p>
      <h1 className="lq-h1">{title}</h1>
      <p className="lq-lead">{lead}</p>
      {stateWord != null && <p className="lq-stateword">{stateWord}</p>}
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
    <div className="lq-sec-head">
      {num != null && <span className="lq-sec-num">{num}</span>}
      <h2 className="lq-sec-title" id={id}>
        {title}
      </h2>
      {right != null && <div className="lq-sec-right">{right}</div>}
    </div>
  )
}

/** Tier chips — always the exact wording, never color alone. */
export function TierChip({ tier }: { tier: 'T1' | 'T2' | 'asserted' | 'none' }) {
  if (tier === 'T2') return <span className="lq-tier lq-tier--t2">Mediated (T2)</span>
  if (tier === 'T1') return <span className="lq-tier lq-tier--t1">Observed (T1)</span>
  if (tier === 'asserted') return <span className="lq-tier lq-tier--as">Asserted</span>
  return <span className="lq-tier lq-tier--none">no tier claim</span>
}

/** Small labelled fact rows used on plates. */
export function Fact({
  k,
  children,
  mono = false,
}: {
  k: string
  children: ReactNode
  mono?: boolean
}) {
  return (
    <p className={`lq-fact${mono ? ' lq-mono' : ''}`}>
      <span className="lq-fact-k">{k}</span>
      <span className="lq-fact-v">{children}</span>
    </p>
  )
}

/** Focusable labelled scroll region (tables, diffs, rule text). */
export function Scroll({
  label,
  children,
  className = '',
}: {
  label: string
  children: ReactNode
  className?: string
}) {
  return (
    <div className={`lq-scroll ${className}`.trim()} tabIndex={0} role="region" aria-label={label}>
      {children}
    </div>
  )
}

/** Digest button — truncated hex, opens the inspect dialog. */
export function DigestButton({
  hash,
  label,
  chars = 8,
}: {
  hash: string
  label: string
  chars?: number
}) {
  const { inspectDigest } = useLq()
  return (
    <button
      type="button"
      className="lq-digest"
      onClick={() => inspectDigest(hash, label)}
      title={`Inspect full digest — ${label}`}
    >
      {hash.slice(0, chars)}…
    </button>
  )
}

/** Custom-property helper for blob transforms. */
export const cssVars = (vars: Record<string, string>): CSSProperties =>
  vars as unknown as CSSProperties

// ── Digest inspect dialog — full 64-hex + copy, focus managed ───────────────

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
  const { announce } = useLq()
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
    <div className="lq-overlay" onClick={onClose} role="presentation">
      <div
        ref={dialogRef}
        className="lq-dialog"
        role="dialog"
        aria-modal="true"
        aria-label={state.label}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <p className="lq-kicker">{state.label}</p>
        <p className="lq-dialog-title">sha256 · 64 hex · digest</p>
        <pre className="lq-dialog-hash lq-mono">{state.hash}</pre>
        <div className="lq-dialog-actions">
          <button type="button" className="lq-btn lq-btn--chrome" onClick={copy}>
            {copied ? 'Copied' : 'Copy digest'}
          </button>
          <button type="button" className="lq-btn" onClick={onClose}>
            Close
          </button>
        </div>
        <p className="lq-dialog-note">
          Truncated digests show 8 hex characters elsewhere. Mock data — no runtime connected.
        </p>
      </div>
    </div>
  )
}
