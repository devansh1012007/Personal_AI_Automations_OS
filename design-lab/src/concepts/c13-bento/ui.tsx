// ─────────────────────────────────────────────────────────────────────────────
// Concept 13 · Bento Grid OS — shared UI primitives
// Box & Crumb: one fact per tile, soft depth, bottom sheets for depth.
// Everything prefixed bt-. No bounce, no float — pop-and-settle only.
// ─────────────────────────────────────────────────────────────────────────────

import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import type { LedgerEvent, Run, TaskPhase } from '../../data/types'

// ── System context ──────────────────────────────────────────────────────────

export type AreaId = 'bento' | 'trays' | 'proof' | 'recovery' | 'rules'

export interface BtSystem {
  /** Queue a polite screen-reader announcement. */
  announce: (msg: string) => void
  /** Open the bottom sheet with a typeset full record. */
  openSheet: (payload: SheetPayload) => void
  /** Jump to a run (optionally in a specific area). */
  openRun: (runId: string, area?: AreaId) => void
}

export const BtCtx = createContext<BtSystem>({
  announce: () => {},
  openSheet: () => {},
  openRun: () => {},
})

export const useBt = () => useContext(BtCtx)

// ── Formatters (tabular, honest) ────────────────────────────────────────────

/** `2026-12-11T09:41:07Z` → `09:41:07Z` */
export const fmtClock = (iso: string): string => `${iso.slice(11, 19)}Z`

/** `2026-12-11T09:41:07Z` → `2026-12-11 09:41:07Z` */
export const fmtTime = (iso: string): string => `${iso.slice(0, 10)} ${iso.slice(11, 19)}Z`

/** `2026-12-11T09:41:07Z` → `Dec 11, 09:41` */
export const fmtShort = (iso: string): string => {
  const M = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
  return `${M[Number(iso.slice(5, 7)) - 1]} ${iso.slice(8, 10)}, ${iso.slice(11, 16)}`
}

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

/** Verification state for run chips: from the bundle, or an honest fallback. */
export const verificationOf = (run: {
  bundle?: { verification: { state: string } }
  status: string
}): string => {
  if (run.bundle) return run.bundle.verification.state
  if (run.status === 'blocked') return 'BLOCKED'
  if (run.status === 'unknown') return 'UNKNOWN_OUTCOME'
  if (run.status === 'recovered') return 'ROLLED_BACK'
  return '—'
}

// ── Status words ────────────────────────────────────────────────────────────

export type Tone = 'green' | 'red' | 'amber' | 'blue' | 'neutral'

/** Status → tone. UNKNOWN_OUTCOME keeps its own amber state, never red. */
export function statusTone(word: string): Tone {
  switch (word) {
    case 'committed':
    case 'recovered':
    case 'VERIFIED':
    case 'pass':
    case 'approved':
    case 'compensated':
    case 'already_compensated':
    case 'allow':
      return 'green'
    case 'blocked':
    case 'BLOCKED':
    case 'fail':
    case 'failed':
    case 'STATUS_BLOCKED':
    case 'deny':
      return 'red'
    case 'incomplete':
    case 'INCOMPLETE':
    case 'unknown':
    case 'UNKNOWN_OUTCOME':
    case 'warning':
    case 'critical':
    case 'irreversible':
    case 'ask':
      return 'amber'
    case 'ROLLED_BACK':
    case 'PARKED_HUMAN':
      return 'blue'
    default:
      return 'neutral'
  }
}

export function StatusWord({ word, big = false }: { word: string; big?: boolean }) {
  return (
    <span className={`bt-word bt-word--${statusTone(word)}${big ? ' bt-word--big' : ''}`}>
      {word}
    </span>
  )
}

// ── Tier chips — exact wording, never color alone ───────────────────────────

export function TierChip({ tier }: { tier: 'T1' | 'T2' }) {
  return (
    <span className={`bt-tier bt-tier--${tier}`}>
      {tier === 'T2' ? 'Mediated (T2)' : 'Observed (T1)'}
    </span>
  )
}

export function AssertedChip() {
  return <span className="bt-tier bt-tier--as">Asserted</span>
}

export function KindChip({ kind }: { kind: 'model' | 'deterministic' | 'observer' }) {
  return <span className={`bt-kind bt-kind--${kind}`}>{kind}</span>
}

// ── Tile — the one-fact box ─────────────────────────────────────────────────

export interface TileProps {
  label: string
  span: 2 | 3 | 4 | 6
  rows?: 1 | 2
  children: ReactNode
  /** "More" affordance — opens the bottom sheet in the chapter. */
  onMore?: () => void
  moreLabel?: string
  /** Focus mode: run ids this tile belongs to (undefined = belongs to none). */
  focusRuns?: string[]
  dim?: boolean
  muted?: boolean
  badge?: ReactNode
  className?: string
  id?: string
}

export function Tile({
  label,
  span,
  rows,
  children,
  onMore,
  moreLabel,
  dim,
  muted,
  badge,
  className,
  id,
}: TileProps) {
  const cls = [
    'bt-tile',
    `bt-c${span}`,
    rows === 2 ? 'bt-r2' : '',
    dim ? 'is-dim' : '',
    muted ? 'is-muted' : '',
    className ?? '',
  ]
    .filter(Boolean)
    .join(' ')
  return (
    <section id={id} className={cls}>
      <header className="bt-tile-head">
        <h2 className="bt-tile-label">{label}</h2>
        {badge}
        {onMore != null && (
          <button
            type="button"
            className="bt-more"
            onClick={onMore}
            aria-label={moreLabel ?? `Open the full record — ${label}`}
          >
            More
          </button>
        )}
      </header>
      <div className="bt-tile-body">{children}</div>
    </section>
  )
}

/** Small labelled row inside a tile — one fact, two ends. */
export function Row({
  k,
  children,
  mono = false,
}: {
  k: string
  children: ReactNode
  mono?: boolean
}) {
  return (
    <div className="bt-row">
      <span className="bt-k">{k}</span>
      <span className={`bt-v${mono ? ' bt-mono' : ''}`}>{children}</span>
    </div>
  )
}

// ── Chips ───────────────────────────────────────────────────────────────────

export function Chip({
  on,
  onClick,
  children,
  label,
}: {
  on: boolean
  onClick: () => void
  children: ReactNode
  label?: string
}) {
  return (
    <button
      type="button"
      className={`bt-chip${on ? ' is-on' : ''}`}
      aria-pressed={on}
      aria-label={label}
      onClick={onClick}
    >
      {children}
    </button>
  )
}

// ── Phase ring — SVG donut, progression by index of last phase ──────────────

const FORWARD_PHASES: TaskPhase[] = [
  'CREATED', 'QUEUED', 'HYDRATING', 'PLANNING', 'POLICY_REVIEW',
  'EXECUTING', 'VALIDATING', 'AWAITING_HUMAN', 'COMMITTED',
]

export function phaseProgress(phases: { phase: TaskPhase }[]): {
  fill: number
  reached: number
  last: TaskPhase
} {
  let reached = 0
  for (const p of phases) {
    const i = FORWARD_PHASES.indexOf(p.phase)
    if (i > reached) reached = i
  }
  const last = phases.length > 0 ? phases[phases.length - 1].phase : 'CREATED'
  return { fill: (reached + 1) / FORWARD_PHASES.length, reached: reached + 1, last }
}

export function PhaseRing({
  phases,
  size = 120,
}: {
  phases: { phase: TaskPhase; at: string; note?: string }[]
  size?: number
}) {
  const { fill, reached, last } = phaseProgress(phases)
  const total = FORWARD_PHASES.length
  const r = 50
  const C = 2 * Math.PI * r
  const [drawn, setDrawn] = useState(false)
  useEffect(() => {
    if (prefersReducedMotion()) {
      setDrawn(true)
      return
    }
    const raf = requestAnimationFrame(() => setDrawn(true))
    return () => cancelAnimationFrame(raf)
  }, [])
  const offset = drawn ? C * (1 - fill) : C
  const tone = statusTone(last === 'COMMITTED' ? 'committed' : last)
  const toneVar =
    tone === 'green' ? 'var(--bt-green-ink)' :
    tone === 'red' ? 'var(--bt-red-ink)' :
    tone === 'amber' ? 'var(--bt-amber-ink)' :
    tone === 'blue' ? 'var(--bt-blue-ink)' :
    'var(--bt-tang-600)'
  return (
    <div className="bt-ring" style={{ width: size, height: size }}>
      <svg
        viewBox="0 0 120 120"
        role="img"
        aria-label={`Phase ring — ${reached} of ${total} forward lifecycle phases reached; last phase ${last}`}
      >
        <circle className="bt-ring-track" cx="60" cy="60" r={r} fill="none" strokeWidth="11" />
        <circle
          className="bt-ring-arc"
          cx="60"
          cy="60"
          r={r}
          fill="none"
          strokeWidth="11"
          strokeLinecap="round"
          strokeDasharray={C}
          strokeDashoffset={offset}
          style={{ stroke: toneVar }}
        />
      </svg>
      <span className="bt-ring-center bt-mono" aria-hidden="true">
        {reached}/{total}
      </span>
    </div>
  )
}

// ── Sparkline — event counts bucketed by minute, deterministic ──────────────

export function minuteBuckets(events: LedgerEvent[]): number[] {
  if (events.length === 0) return []
  const key = (iso: string) => iso.slice(0, 16) // YYYY-MM-DDTHH:MM
  const first = new Date(`${key(events[0].recorded_at)}:00Z`).getTime()
  const last = new Date(`${key(events[events.length - 1].recorded_at)}:00Z`).getTime()
  const span = Math.max(0, Math.round((last - first) / 60_000))
  const counts = new Array<number>(span + 1).fill(0)
  for (const e of events) {
    const t = new Date(`${key(e.recorded_at)}:00Z`).getTime()
    const idx = Math.round((t - first) / 60_000)
    if (idx >= 0 && idx <= span) counts[idx] += 1
  }
  return counts
}

export function EventSpark({ events }: { events: LedgerEvent[] }) {
  const buckets = minuteBuckets(events)
  if (buckets.length === 0) return null
  const max = Math.max(...buckets, 1)
  const total = events.length
  const W = 132
  const H = 34
  const bw = Math.max(3, Math.min(12, (W - (buckets.length - 1) * 2) / buckets.length))
  const peak = buckets.indexOf(max)
  return (
    <svg
      className="bt-spark"
      viewBox={`0 0 ${W} ${H}`}
      preserveAspectRatio="none"
      role="img"
      aria-label={`Events per minute — ${total} events across ${buckets.length} minutes, peak ${max} in minute ${buckets.length > 0 ? peak + 1 : 0} of ${buckets.length}`}
    >
      {buckets.map((c, i) => {
        const h = Math.max(c > 0 ? 3 : 1, Math.round((c / max) * (H - 2)))
        return (
          <rect
            key={i}
            x={i * (bw + 2)}
            y={H - h}
            width={bw}
            height={h}
            rx="1.5"
            className={i === peak ? 'is-peak' : ''}
          />
        )
      })}
    </svg>
  )
}

// ── Flip tile — 3D flip on click, 200ms ─────────────────────────────────────

export function FlipTile({
  label,
  span,
  rows,
  front,
  back,
  onFlip,
  dim,
  badge,
}: {
  label: string
  span: 2 | 3 | 4 | 6
  rows?: 1 | 2
  front: ReactNode
  back: ReactNode
  onFlip?: (flipped: boolean) => void
  /** Focus mode: dim this flip tile like any other non-related tile. */
  dim?: boolean
  badge?: ReactNode
}) {
  const [flipped, setFlipped] = useState(false)
  const cls = [
    'bt-tile',
    'bt-flip',
    `bt-c${span}`,
    rows === 2 ? 'bt-r2' : '',
    flipped ? 'is-flipped' : '',
    dim ? 'is-dim' : '',
  ]
    .filter(Boolean)
    .join(' ')
  return (
    <button
      type="button"
      className={cls}
      aria-expanded={flipped}
      aria-label={`${label} — flip tile to ${flipped ? 'front' : 'back'}`}
      onClick={() => {
        const next = !flipped
        setFlipped(next)
        onFlip?.(next)
      }}
    >
      {badge != null && <span className="bt-flip-badge">{badge}</span>}
      <span className="bt-flip-inner" aria-hidden={false}>
        <span className="bt-face bt-face-front">
          <span className="bt-tile-label" aria-hidden="true">
            {label}
          </span>
          {front}
        </span>
        <span className="bt-face bt-face-back">
          <span className="bt-tile-label" aria-hidden="true">
            {label} — back
          </span>
          {back}
        </span>
      </span>
    </button>
  )
}

// ── Meter — a quiet fill bar ────────────────────────────────────────────────

export function Meter({
  label,
  valueText,
  fill,
  note,
}: {
  label: string
  valueText: string
  /** 0..1, or null when usage is honestly not recorded. */
  fill: number | null
  note?: string
}) {
  const pct = fill == null ? 0 : Math.round(Math.min(1, Math.max(0, fill)) * 100)
  const meterLabel = fill == null
    ? `${label} — ${valueText} (usage not recorded)`
    : `${label} — ${valueText} (${pct}% of budget)`
  return (
    <div className="bt-meter">
      <div className="bt-meter-head">
        <span className="bt-k">{label}</span>
        <span className="bt-v bt-mono">{valueText}</span>
      </div>
      <div
        className="bt-meter-track"
        role="meter"
        aria-valuenow={fill == null ? undefined : pct}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={meterLabel}
      >
        <span
          className={`bt-meter-fill${fill == null ? ' is-empty' : ''}`}
          style={{ width: `${pct}%` }}
        />
      </div>
      {note != null && <p className="bt-meter-note">{note}</p>}
    </div>
  )
}

// ── Focusable scroll region ─────────────────────────────────────────────────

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
    <div className={`bt-scroll${className ? ` ${className}` : ''}`} tabIndex={0} role="region" aria-label={label}>
      {children}
    </div>
  )
}

// ── Diff view — Fira Code with add/del coloring ─────────────────────────────

export function DiffView({ diff }: { diff: string }) {
  const lines = diff.split('\n')
  return (
    <pre className="bt-diff">
      {lines.map((l, i) => {
        let cls = ''
        if (l.startsWith('diff --git') || l.startsWith('index ') || l.startsWith('--- ') || l.startsWith('+++ ')) cls = 'is-meta'
        else if (l.startsWith('@@')) cls = 'is-hunk'
        else if (l.startsWith('+')) cls = 'is-add'
        else if (l.startsWith('-')) cls = 'is-del'
        return (
          <span key={i} className={`bt-dl${cls ? ` ${cls}` : ''}`}>
            {l === '' ? ' ' : l}
          </span>
        )
      })}
    </pre>
  )
}

// ── Bottom sheet — full records, focus-trapped ──────────────────────────────

export type SheetBlock =
  | { kind: 'kv'; title?: string; rows: [string, ReactNode][] }
  | { kind: 'mono'; title?: string; lines: string[] }
  | { kind: 'list'; title?: string; items: ReactNode[] }
  | { kind: 'note'; text: ReactNode }

export interface SheetPayload {
  kicker: string
  title: string
  blocks: SheetBlock[]
  foot?: string
}

export function BottomSheet({
  state,
  onClose,
}: {
  state: SheetPayload | null
  onClose: () => void
}) {
  const sheetRef = useRef<HTMLDivElement>(null)
  const lastFocus = useRef<Element | null>(null)

  useEffect(() => {
    if (!state) return
    lastFocus.current = document.activeElement
    const t = window.setTimeout(() => sheetRef.current?.focus(), 0)
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose()
        return
      }
      if (e.key === 'Tab' && sheetRef.current) {
        const focusables = sheetRef.current.querySelectorAll<HTMLElement>(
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
      document.body.style.overflow = prevOverflow
      if (lastFocus.current instanceof HTMLElement) lastFocus.current.focus()
    }
  }, [state, onClose])

  if (!state) return null

  return (
    <div className="bt-sheet-overlay" role="presentation" onClick={onClose}>
      <div
        ref={sheetRef}
        className="bt-sheet"
        role="dialog"
        aria-modal="true"
        aria-label={`${state.kicker} — ${state.title}`}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="bt-sheet-handle" aria-hidden="true" />
        <header className="bt-sheet-head">
          <div>
            <p className="bt-sheet-kicker">{state.kicker}</p>
            <h2 className="bt-sheet-title bt-mono">{state.title}</h2>
          </div>
          <button type="button" className="bt-sheet-close" onClick={onClose}>
            Close
          </button>
        </header>
        <div className="bt-sheet-body">
          {state.blocks.map((b, i) => {
            if (b.kind === 'kv') {
              return (
                <section className="bt-sheet-sec" key={i}>
                  {b.title != null && <h3 className="bt-sheet-sub">{b.title}</h3>}
                  <dl className="bt-sheet-kv">
                    {b.rows.map(([k, v], j) => (
                      <div className="bt-sheet-kvrow" key={j}>
                        <dt>{k}</dt>
                        <dd>{v}</dd>
                      </div>
                    ))}
                  </dl>
                </section>
              )
            }
            if (b.kind === 'mono') {
              return (
                <section className="bt-sheet-sec" key={i}>
                  {b.title != null && <h3 className="bt-sheet-sub">{b.title}</h3>}
                  <pre className="bt-sheet-pre bt-mono">{b.lines.join('\n')}</pre>
                </section>
              )
            }
            if (b.kind === 'list') {
              return (
                <section className="bt-sheet-sec" key={i}>
                  {b.title != null && <h3 className="bt-sheet-sub">{b.title}</h3>}
                  <ul className="bt-sheet-list">
                    {b.items.map((it, j) => (
                      <li key={j}>{it}</li>
                    ))}
                  </ul>
                </section>
              )
            }
            return (
              <p className="bt-sheet-note" key={i}>
                {b.text}
              </p>
            )
          })}
        </div>
        <footer className="bt-sheet-foot">
          <p>{state.foot ?? 'Mock data — no runtime connected.'}</p>
        </footer>
      </div>
    </div>
  )
}

// ── Shared sheet builder: the full run record, typeset ──────────────────────

export function runSheet(run: Run): SheetPayload {
  const t2 = run.toolCalls.filter((c) => c.tier === 'T2').length
  const t1 = run.toolCalls.filter((c) => c.tier === 'T1').length
  const blocks: SheetBlock[] = [
    {
      kind: 'kv',
      title: 'Run',
      rows: [
        ['Run id', <span className="bt-mono">{run.id}</span>],
        ['Label', run.label],
        ['Scenario', run.scenario],
        ['Status', <StatusWord word={run.status} />],
        ['Verification', verificationOf(run)],
        ['Started', fmtTime(run.started_at)],
        ['Ended', run.ended_at != null ? fmtTime(run.ended_at) : '— not ended'],
        ['Duration', fmtDur(run.duration_ms)],
      ],
    },
    {
      kind: 'kv',
      title: 'Task',
      rows: [
        ['Goal', run.task.goal],
        ['Harness', `${run.task.harness} ${run.task.harness_version}`],
        ['Modality', run.task.modality],
      ],
    },
    {
      kind: 'kv',
      title: 'Mandate',
      rows: [
        ['Mandate id', <span className="bt-mono">{run.mandate.id}</span>],
        ['Requester (asserted)', `${run.mandate.requester_asserted.kind} · ${run.mandate.requester_asserted.id}`],
        ['Basis', run.mandate.basis],
        ['Identity assurance', run.mandate.identity_assurance],
        ['Policy profile', run.mandate.policy.label],
        ['Policy sha256', <span className="bt-mono">{run.mandate.policy.sha256}</span>],
        ['Workspace', run.mandate.scope.workspace],
        ['Permission mode', run.mandate.scope.permission_mode],
        ['Budget', `${fmtInt(run.mandate.scope.budget.tokens)} tokens · ${run.mandate.scope.budget.wall_clock_minutes} min wall clock`],
      ],
    },
    {
      kind: 'list',
      title: `Phases (${run.phases.length} entries)`,
      items: run.phases.map((p, i) => (
        <span key={i} className="bt-mono">
          {p.phase} — {fmtClock(p.at)}
          {p.note != null ? ` · ${p.note}` : ''}
        </span>
      )),
    },
    {
      kind: 'kv',
      title: 'Capture',
      rows: [
        ['Ledger events', `${run.events.length}`],
        ['Mediated (T2) calls', `${t2}`],
        ['Observed (T1) calls', `${t1}`],
        ['Sandbox', `${run.sandbox.backend} · ${run.sandbox.isolation} · network ${run.sandbox.network ? 'allowed' : 'denied'}`],
      ],
    },
    {
      kind: 'kv',
      title: 'Evidence bundle',
      rows: run.bundle
        ? [
            ['Bundle id', <span className="bt-mono">{run.bundle.bundle_id}</span>],
            ['Verification state', run.bundle.verification.state],
            ['Signature', `${run.bundle.signature.algorithm} · ${run.bundle.signature.key_id} · self-asserted (no pin)`],
            ['Location', run.bundle.location],
          ]
        : [['Bundle', '— none produced (no attested bundle for this lineage)']],
    },
    { kind: 'note', text: run.caveat },
  ]
  return {
    kicker: 'Full run record',
    title: run.id,
    blocks,
    foot: 'Mock data — no runtime connected. Records are typeset from the seeded ledger.',
  }
}

/** Full event stream sheet — used by the ledger tile. */
export function eventsSheet(run: Run): SheetPayload {
  return {
    kicker: `Ledger stream — ${run.id}`,
    title: `${run.events.length} events`,
    blocks: [
      {
        kind: 'list',
        title: 'Hash-chained events (append-only)',
        items: run.events.map((e) => (
          <span key={e.event_id} className="bt-mono">
            {String(e.seq).padStart(2, '0')} · {fmtClock(e.recorded_at)} · {e.event_type} — {e.summary}
          </span>
        )),
      },
      {
        kind: 'note',
        text: 'sequence_id restarts per lineage. Every row is hash-anchored: prev_hash → event_hash.',
      },
    ],
    foot: 'Mock data — no runtime connected.',
  }
}

// ── Area head — one per area, one h1 ────────────────────────────────────────

export function AreaHead({
  num,
  kicker,
  title,
  lead,
  meta,
}: {
  num: string
  kicker: string
  title: string
  lead: ReactNode
  meta?: ReactNode
}) {
  return (
    <header className="bt-area-head">
      <p className="bt-kicker">
        <span className="bt-kicker-num">{num}</span> {kicker}
      </p>
      <h1 className="bt-h1">{title}</h1>
      <p className="bt-lead">{lead}</p>
      {meta != null && <div className="bt-area-meta">{meta}</div>}
    </header>
  )
}
