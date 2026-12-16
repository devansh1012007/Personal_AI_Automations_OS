// ─────────────────────────────────────────────────────────────────────────────
// Concept 10 · Warm Tactile Workspace — shared primitives & context
//
// The desk vocabulary: paper cards, soft meters, stitched timelines, tape.
// Every status colour is always accompanied by text (honesty + a11y).
// ─────────────────────────────────────────────────────────────────────────────

import { createContext, useId, useContext } from 'react'
import type { ReactNode, CSSProperties } from 'react'
import type {
  ApprovalRow, ChangedFile, LedgerEvent, ReportItem, Run, TestResult, ToolCall,
} from '../../data/types'

// ── Spaces & system context ──────────────────────────────────────────────────

export type SpaceId = 'desk' | 'runs' | 'evidence' | 'recovery' | 'authority'

export type DrawerState =
  | { kind: 'event'; runId: string; ev: LedgerEvent }
  | { kind: 'file'; runId: string; file: ChangedFile }
  | { kind: 'test'; runId: string; test: TestResult }
  | { kind: 'tool'; runId: string; call: ToolCall }
  | { kind: 'report'; runId: string; item: ReportItem }

export interface WwSys {
  runId: string
  /** Polite screen-reader announcement (decisions, copies, filters). */
  announce: (msg: string) => void
  /** Open the inspection drawer (paper drawer from the right). */
  openDrawer: (d: DrawerState) => void
  /** Copy a hash/string to the clipboard with a gentle toast. */
  copy: (text: string, label?: string) => void
  /** Select a run, optionally navigating to a space. */
  selectRun: (id: string, space?: SpaceId) => void
}

export const WwCtx = createContext<WwSys | null>(null)

export function useWw(): WwSys {
  const ctx = useContext(WwCtx)
  if (!ctx) throw new Error('useWw outside WwCtx')
  return ctx
}

// ── Formatting helpers ───────────────────────────────────────────────────────

export function fmtTime(iso: string): string {
  return iso.slice(11, 19) + 'Z'
}

export function fmtDay(iso: string): string {
  const d = iso.slice(0, 10)
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
  const [y, m, day] = d.split('-')
  return `${months[Number(m) - 1]} ${Number(day)}, ${y}`
}

export function fmtStamp(iso: string): string {
  return `${fmtDay(iso)} · ${fmtTime(iso)}`
}

export function fmtDur(ms: number): string {
  if (ms < 1000) return `${ms} ms`
  if (ms < 10_000) return `${(ms / 1000).toFixed(1)} s`
  if (ms < 60_000) return `${Math.round(ms / 1000)} s`
  return `${Math.floor(ms / 60_000)} min ${Math.round((ms % 60_000) / 1000)} s`
}

export function fmtBytes(b: number): string {
  if (b < 1024) return `${b} B`
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KiB`
  return `${(b / (1024 * 1024)).toFixed(1)} MiB`
}

export function fmtNum(n: number): string {
  return n.toLocaleString('en-US')
}

export function fmtTokens(n: number): string {
  return n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n)
}

export function shortHash(sha: string, head = 8): string {
  return sha.slice(0, head) + '…'
}

/** Mock token consumption per run — the desk shows a warm meter, marked mock. */
export const MOCK_TOKENS_USED: Record<string, number> = {
  'run-7f3a2c': 61_400,
  'run-91bd0e': 9_850,
  'run-c447a1': 23_600,
  'run-e8d92b': 14_200,
  'run-5b6f30': 31_900,
}

// ── Tone mapping (always paired with text) ───────────────────────────────────

export type Tone = 'sage' | 'clay' | 'amber' | 'walnut' | 'neutral'

export function runTone(run: Run): Tone {
  switch (run.status) {
    case 'committed': return 'sage'
    case 'blocked': return 'clay'
    case 'recovered': return 'sage'
    case 'incomplete': return 'amber'
    case 'unknown': return 'amber'
    default: return 'neutral'
  }
}

export function severityTone(s: string): Tone {
  if (s === 'critical') return 'clay'
  if (s === 'warning') return 'amber'
  return 'sage'
}

/** The space an attention note should deep-link to, per run scenario. */
export function spaceForRun(run: Run): SpaceId {
  switch (run.scenario) {
    case 'primary': return 'runs'
    case 'denied': return 'authority'
    case 'interrupted': return 'recovery'
    case 'incomplete': return 'evidence'
    case 'unknown': return 'recovery'
    default: return 'runs'
  }
}

export function verificationLabel(run: Run): { text: string; tone: Tone } {
  if (run.bundle) return { text: run.bundle.verification.state, tone: run.bundle.verification.state === 'VERIFIED' ? 'sage' : 'amber' }
  return { text: 'no bundle', tone: 'neutral' }
}

// ── Diff parsing (shared by the printout card and the file drawer) ───────────

export type DiffLineKind = 'meta' | 'hunk' | 'add' | 'del' | 'ctx'
export interface DiffLine { kind: DiffLineKind; text: string }

/** Full unified diff → classified lines. */
export function parseDiff(diff: string): DiffLine[] {
  return diff.split('\n').map((text) => {
    if (text.startsWith('@@')) return { kind: 'hunk', text }
    if (text.startsWith('+')) return { kind: 'add', text }
    if (text.startsWith('-')) return { kind: 'del', text }
    if (text.startsWith('diff --git') || text.startsWith('index ') || text.startsWith('---') || text.startsWith('+++')) return { kind: 'meta', text }
    return { kind: 'ctx', text }
  })
}

/** The lines of one file's hunk(s), for the changed-file drawer. */
export function diffForFile(diff: string, path: string): DiffLine[] {
  const lines = diff.split('\n')
  const out: DiffLine[] = []
  let inFile = false
  for (const text of lines) {
    if (text.startsWith('diff --git')) {
      inFile = text.includes(`b/${path}`)
      if (inFile) out.push({ kind: 'meta', text })
      continue
    }
    if (!inFile) continue
    if (text.startsWith('@@')) out.push({ kind: 'hunk', text })
    else if (text.startsWith('+')) out.push({ kind: 'add', text })
    else if (text.startsWith('-')) out.push({ kind: 'del', text })
    else if (text.startsWith('index ') || text.startsWith('---') || text.startsWith('+++')) out.push({ kind: 'meta', text })
    else out.push({ kind: 'ctx', text })
  }
  return out
}

// ── Tiny inline SVG glyphs (no icon libs — warm 1.5px rounded strokes) ──────

export function GlyphPadlock({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 16 16" width="13" height="13" aria-hidden="true" focusable="false">
      <rect x="3.25" y="7.25" width="9.5" height="7" rx="1.75" fill="none" stroke="currentColor" strokeWidth="1.5" />
      <path d="M5.5 7.25V5.5a2.5 2.5 0 0 1 5 0v1.75" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
      <circle cx="8" cy="10.75" r="1" fill="currentColor" />
    </svg>
  )
}

export function GlyphPin({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 16 16" width="13" height="13" aria-hidden="true" focusable="false">
      <path d="M9.75 2.25 13.75 6.25 12 8l-.5 2.75-4.25-4.25L2.75 8 2.25 6l3.5-1.75z"
        fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" transform="rotate(45 8 8) translate(0 -1.2)" />
      <path d="M5.6 10.4 2.8 13.2" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
  )
}

export function GlyphChevron({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 12 12" width="10" height="10" aria-hidden="true" focusable="false">
      <path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

export function GlyphArrow({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 14 14" width="12" height="12" aria-hidden="true" focusable="false">
      <path d="M2.5 7h9M8 3.5 11.5 7 8 10.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

// ── Paper primitives ─────────────────────────────────────────────────────────

export function cx(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(' ')
}

/** A paper card. rot places it at a very slight rotation (off under reduced motion). */
export function Card({
  title, meta, children, rot, lift, className, labelled,
}: {
  title?: ReactNode
  meta?: ReactNode
  children: ReactNode
  rot?: 'a' | 'b' | 'c'
  lift?: boolean
  className?: string
  labelled?: string
}) {
  const uid = useId()
  const headingId = `ww-card-${uid}`
  return (
    <section
      className={cx('ww-card', rot && `ww-rot-${rot}`, lift && 'ww-lift', className)}
      aria-labelledby={title ? headingId : undefined}
      aria-label={title ? undefined : labelled}
    >
      {(title || meta) && (
        <header className="ww-card-head">
          {title && <h3 className="ww-card-title" id={headingId}>{title}</h3>}
          {meta && <p className="ww-card-meta">{meta}</p>}
        </header>
      )}
      {children}
    </section>
  )
}

/** Small letterspaced label (Nunito 12px, walnut-soft). */
export function Label({ children, className }: { children: ReactNode; className?: string }) {
  return <p className={cx('ww-label', className)}>{children}</p>
}

/** Coloured status dot — always rendered next to text. */
export function Dot({ tone, className }: { tone: Tone; className?: string }) {
  return <span className={cx('ww-dot', `ww-dot-${tone}`, className)} aria-hidden="true" />
}

/**
 * Hand-feel progress meter: rounded 8px bar with a soft fill.
 * Always labelled with text elsewhere; the bar itself is aria-hidden.
 */
export function Meter({
  value, tone = 'sage', thin, className,
}: { value: number; tone?: Tone; thin?: boolean; className?: string }) {
  const pct = Math.max(0, Math.min(1, value)) * 100
  return (
    <span className={cx('ww-meter', thin && 'ww-meter-thin', className)} aria-hidden="true">
      <span className={`ww-meter-fill ww-fill-${tone}`} style={{ width: `${pct}%` }} />
    </span>
  )
}

/** Soft badge (small, always with text). variant: fill | outline. */
export function Badge({
  tone = 'neutral', outline, children, className, mono,
}: {
  tone?: Tone
  outline?: boolean
  children: ReactNode
  className?: string
  mono?: boolean
}) {
  return (
    <span
      className={cx(
        'ww-badge', `ww-badge-${tone}`, outline && 'ww-badge-outline',
        mono && 'ww-badge-mono', className,
      )}
    >
      {children}
    </span>
  )
}

/** Evidence-tier badge — the exact PAA vocabulary. */
export function TierBadge({ tier }: { tier: 'T1' | 'T2' | null }) {
  if (tier === 'T2') return <Badge tone="sage" className="ww-tier">Mediated (T2)</Badge>
  if (tier === 'T1') return <Badge tone="neutral" outline className="ww-tier">Observed (T1)</Badge>
  return <Badge tone="neutral" className="ww-tier">Asserted</Badge>
}

/** Row-source badge: observed (filled) vs asserted (outlined). */
export function SourceBadge({ source }: { source: 'observed' | 'asserted' }) {
  if (source === 'observed') return <Badge tone="sage" className="ww-tier">observed</Badge>
  return <Badge tone="neutral" outline className="ww-tier">asserted</Badge>
}

/** Mono digest chip with copy-on-click. */
export function HashChip({
  value, label, head = 12,
}: { value: string; label?: string; head?: number }) {
  const sys = useWw()
  return (
    <button
      type="button"
      className="ww-hash"
      title={`Copy ${label ?? 'digest'}`}
      onClick={() => sys.copy(value, `${label ?? 'digest'} ${shortHash(value)}`)}
    >
      <span className="ww-hash-k">{label ? `${label}: ` : ''}</span>
      <span className="ww-hash-v">{value.slice(0, head)}…</span>
    </button>
  )
}

/** Soft quote block for proposed commands / ledger quotes. */
export function Quote({ children, className }: { children: ReactNode; className?: string }) {
  return <blockquote className={cx('ww-quote', className)}>{children}</blockquote>
}

/** The honesty line — italic serif, quiet, never decorative-only. */
export function HonestyLine({ children }: { children: ReactNode }) {
  return <p className="ww-honesty">{children}</p>
}

/** Soft toggle chip (filters). role=checkbox semantics. */
export function Chip({
  active, children, onClick, className,
}: { active: boolean; children: ReactNode; onClick: () => void; className?: string }) {
  return (
    <button
      type="button"
      className={cx('ww-chip', active && 'is-on', className)}
      role="checkbox"
      aria-checked={active}
      onClick={onClick}
    >
      {children}
    </button>
  )
}

/** Soft pill button (actions: re-verify, decisions, revise, endorse). */
export function SoftButton({
  tone = 'walnut', children, onClick, className, type = 'button', disabled, ariaLabel,
}: {
  tone?: Tone
  children: ReactNode
  onClick?: () => void
  className?: string
  type?: 'button' | 'submit'
  disabled?: boolean
  ariaLabel?: string
}) {
  return (
    <button
      type={type}
      className={cx('ww-btn', `ww-btn-${tone}`, className)}
      onClick={onClick}
      disabled={disabled}
      aria-label={ariaLabel}
    >
      {children}
    </button>
  )
}

/** Warm donut for mediation coverage (T2 filled / T1 outlined / asserted grey). */
export function CoverageDonut({
  t2, t1, asserted, size = 132,
}: { t2: number; t1: number; asserted: number; size?: number }) {
  const total = Math.max(1, t2 + t1 + asserted)
  const r = 46
  const c = 2 * Math.PI * r
  const gap = total > 1 ? 2.5 : 0
  const segs: { n: number; kind: 't2' | 't1' | 'asserted' }[] = [
    { n: t2, kind: 't2' },
    { n: t1, kind: 't1' },
    { n: asserted, kind: 'asserted' },
  ]
  let offset = 0
  return (
    <div className="ww-donut">
      <svg width={size} height={size} viewBox="0 0 120 120" role="img"
        aria-label={`Mediation coverage: ${t2} Mediated (T2), ${t1} Observed (T1), ${asserted} asserted rows`}>
        <circle cx="60" cy="60" r={r} fill="none" stroke="var(--ww-paper-3)" strokeWidth="13" />
        {segs.map((s, i) => {
          if (s.n <= 0) return null
          const len = Math.max(0, (s.n / total) * c - gap)
          const dash = `${len} ${c - len}`
          const off = -offset
          offset += (s.n / total) * c
          return (
            <g key={i}>
              <circle
                cx="60" cy="60" r={r} fill="none"
                className={`ww-arc-${s.kind}`} strokeWidth="13" strokeDasharray={dash}
                strokeDashoffset={off} strokeLinecap="butt"
              />
              {s.kind === 't1' && (
                /* "outlined" arc: a paper-coloured core leaves a 2px sage ring */
                <circle
                  cx="60" cy="60" r={r} fill="none"
                  className="ww-arc-paper" strokeWidth="9" strokeDasharray={dash}
                  strokeDashoffset={off} strokeLinecap="butt"
                />
              )}
            </g>
          )
        })}
        <text x="60" y="57" textAnchor="middle" className="ww-donut-num">{t2 + t1}</text>
        <text x="60" y="72" textAnchor="middle" className="ww-donut-cap">calls</text>
      </svg>
      <ul className="ww-donut-legend">
        <li><span className="ww-donut-key ww-key-t2" aria-hidden="true" /><span className="ww-num">{t2}</span> Mediated (T2)</li>
        <li><span className="ww-donut-key ww-key-t1" aria-hidden="true" /><span className="ww-num">{t1}</span> Observed (T1)</li>
        <li><span className="ww-donut-key ww-key-asserted" aria-hidden="true" /><span className="ww-num">{asserted}</span> asserted rows</li>
      </ul>
    </div>
  )
}

/** Visually hidden, programmatically readable text. */
export function Sr({ children }: { children: ReactNode }) {
  return <span className="ww-sr">{children}</span>
}

/** Build a CSS var style for stagger indices (cast helper). */
export function stagger(i: number): CSSProperties {
  return { ['--ww-i' as keyof CSSProperties]: Math.min(i, 6) } as CSSProperties
}

export type { ApprovalRow }
