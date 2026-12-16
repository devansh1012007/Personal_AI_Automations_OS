// ─────────────────────────────────────────────────────────────────────────────
// Concept 12 · Ambient Agent — shared system primitives
//
// The room is a calm-computing surface: almost everything here exists to keep
// the room quiet. Amber appears ONLY where a human is needed. Motion is only
// the 6-second breath of the presence orb and the 240ms approach brightening
// of periphery objects; everything else changes state instantly.
// ─────────────────────────────────────────────────────────────────────────────

import {
  createContext,
  useContext,
  useEffect,
  useRef,
  type CSSProperties,
  type ReactNode,
} from 'react'
import { RUNS } from '../../data/scenario'
import type { AttentionItem, Run } from '../../data/types'

// ── Rooms & system context ──────────────────────────────────────────────────

export type RoomId = 'room' | 'wall' | 'shelf' | 'bench' | 'rules'

export interface AmSys {
  /** Queue a polite screen-reader announcement. */
  announce: (msg: string) => void
  /** Open the digest inspector for a full 64-hex value. */
  inspectHash: (hash: string, label: string) => void
  /** Select a run — optionally carrying the visitor into another room. */
  openRun: (runId: string, room?: RoomId) => void
  /** Walk to another room. */
  goRoom: (room: RoomId) => void
}

export const AmCtx = createContext<AmSys>({
  announce: () => {},
  inspectHash: () => {},
  openRun: () => {},
  goRoom: () => {},
})

export const useAm = () => useContext(AmCtx)

// ── The paused clock ────────────────────────────────────────────────────────

/**
 * The room renders a seeded "now": the latest event in the ledger. It is a
 * paused clock, honestly labeled — never a live one.
 */
export const NOW_ISO: string = RUNS.reduce((latest, r) => {
  const last = r.events[r.events.length - 1]?.recorded_at ?? r.started_at
  return last > latest ? last : latest
}, RUNS[0].started_at)

export const NOW_DATE = new Date(NOW_ISO)

// ── Formatters (tabular, honest) ────────────────────────────────────────────

/** `2026-12-13T16:26:12Z` → `16:26` */
export const fmtClock = (iso: string): string => iso.slice(11, 16)

/** `2026-12-13T16:26:12Z` → `2026-12-13 16:26:12Z` */
export const fmtStamp = (iso: string): string =>
  `${iso.slice(0, 10)} ${iso.slice(11, 19)}Z`

/** `2026-12-13T16:26:12Z` → `Dec 13` */
export const fmtDay = (iso: string): string =>
  new Date(iso).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  })

/** `2026-12-13T16:26:12Z` → `December 13` */
export const fmtDayLong = (iso: string): string =>
  new Date(iso).toLocaleDateString('en-US', {
    month: 'long',
    day: 'numeric',
    timeZone: 'UTC',
  })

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

export const trunc = (s: string, n = 8): string =>
  s.length > n ? `${s.slice(0, n)}…` : s

export const cssVar = (name: string, value: string): CSSProperties =>
  ({ [name]: value } as unknown as CSSProperties)

// ── Honest status words ─────────────────────────────────────────────────────

/** The one-word state of a run — never a color, never a euphemism. */
export function statusWord(run: Run): string {
  switch (run.status) {
    case 'committed':
      return 'committed'
    case 'blocked':
      return 'blocked'
    case 'recovered':
      return 'rolled back'
    case 'incomplete':
      return 'incomplete evidence'
    case 'unknown':
      return 'parked · unknown'
    default:
      return run.status
  }
}

/** Verification word for a run: from the bundle, or an honest fallback. */
export function verifyWord(run: Run): string {
  if (run.bundle) return run.bundle.verification.state
  if (run.status === 'unknown') return 'UNKNOWN_OUTCOME'
  if (run.status === 'blocked') return 'no bundle — blocked'
  return 'no bundle'
}

// ── Attention ranking ───────────────────────────────────────────────────────

const SEV_RANK: Record<AttentionItem['severity'], number> = {
  critical: 0,
  warning: 1,
  info: 2,
}

/** Severity order first, newest first within a severity. */
export function rankAttention(items: AttentionItem[]): AttentionItem[] {
  return [...items].sort((a, b) => {
    const d = SEV_RANK[a.severity] - SEV_RANK[b.severity]
    if (d !== 0) return d
    return b.at.localeCompare(a.at)
  })
}

// ── Small typographic pieces ────────────────────────────────────────────────

export function Kicker({ children }: { children: ReactNode }) {
  return <p className="am-kicker">{children}</p>
}

export function RoomHead({
  kicker,
  title,
  lead,
  h1AsSentence = false,
}: {
  kicker: string
  title: ReactNode
  lead: ReactNode
  h1AsSentence?: boolean
}) {
  return (
    <header className={h1AsSentence ? 'am-roomhead am-roomhead--sentence' : 'am-roomhead'}>
      <Kicker>{kicker}</Kicker>
      <h1 className={h1AsSentence ? 'am-h1 am-h1--light' : 'am-h1'}>{title}</h1>
      <p className="am-lead">{lead}</p>
    </header>
  )
}

/** Mediation chip — the exact words, never a color alone. */
export function TierChip({ tier }: { tier: 'T1' | 'T2' }) {
  return (
    <span className={tier === 'T2' ? 'am-chip am-chip--t2' : 'am-chip am-chip--t1'}>
      {tier === 'T2' ? 'Mediated (T2)' : 'Observed (T1)'}
    </span>
  )
}

/** Provenance marker for command/test rows. */
export function SourceMark({ source }: { source: 'observed' | 'asserted' }) {
  return (
    <span
      className={
        source === 'observed' ? 'am-chip am-chip--obs' : 'am-chip am-chip--assert'
      }
    >
      {source === 'observed' ? 'Observed' : 'Asserted'}
    </span>
  )
}

// ── Digest inspector ────────────────────────────────────────────────────────

export function HashBtn({
  hash,
  label,
  chars = 8,
}: {
  hash: string
  label: string
  chars?: number
}) {
  const { inspectHash } = useAm()
  return (
    <button
      type="button"
      className="am-hash"
      title={`Inspect full digest — ${label}`}
      onClick={() => inspectHash(hash, label)}
    >
      {hash.slice(0, chars)}…
    </button>
  )
}

// ── Focusable scroll region (tables at narrow widths) ───────────────────────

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
    <div
      className={className ? `am-scroll ${className}` : 'am-scroll'}
      tabIndex={0}
      role="region"
      aria-label={label}
    >
      {children}
    </div>
  )
}

// ── Dialog behavior — top-of-stack Esc, focus trap, focus return ────────────

const dialogStack: symbol[] = []

/**
 * Mount-time dialog behavior for the reading overlay and the digest dialog:
 * pushes onto a stack so Escape only closes the topmost dialog, traps Tab
 * inside, moves focus in, restores focus + body scroll on close.
 */
export function useTopDialog(onClose: () => void) {
  const ref = useRef<HTMLDivElement>(null)
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose

  useEffect(() => {
    const id = Symbol('am-dialog')
    dialogStack.push(id)
    const previousFocus = document.activeElement
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'

    const timer = window.setTimeout(() => ref.current?.focus(), 0)
    const onKey = (e: KeyboardEvent) => {
      const onTop = dialogStack[dialogStack.length - 1] === id
      if (!onTop) return
      if (e.key === 'Escape') {
        e.preventDefault()
        e.stopImmediatePropagation()
        onCloseRef.current()
        return
      }
      if (e.key === 'Tab' && ref.current) {
        const focusables = ref.current.querySelectorAll<HTMLElement>(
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
    document.addEventListener('keydown', onKey, true)

    return () => {
      window.clearTimeout(timer)
      document.removeEventListener('keydown', onKey, true)
      const i = dialogStack.indexOf(id)
      if (i >= 0) dialogStack.splice(i, 1)
      document.body.style.overflow = prevOverflow
      if (previousFocus instanceof HTMLElement && document.contains(previousFocus)) {
        previousFocus.focus()
      }
    }
  }, [])

  return ref
}

// ── Digest inspector dialog (small, centered, honest) ───────────────────────

export interface HashState {
  hash: string
  label: string
}

export function HashDialog({
  state,
  onClose,
}: {
  state: HashState
  onClose: () => void
}) {
  const { announce } = useAm()
  const ref = useTopDialog(onClose)

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(state.hash)
      announce('Full digest copied to the clipboard')
    } catch {
      announce('Copy failed — the full value is shown for direct selection')
    }
  }

  return (
    <div className="am-veil" role="presentation">
      <div
        ref={ref}
        className="am-hashdlg"
        role="dialog"
        aria-modal="true"
        aria-label={`Digest inspector — ${state.label}`}
        tabIndex={-1}
      >
        <p className="am-kicker">{state.label}</p>
        <p className="am-hashdlg-sub">sha256 · 64 hex · seeded mock value</p>
        <pre className="am-hashdlg-value">{state.hash}</pre>
        <div className="am-hashdlg-actions">
          <button type="button" className="am-btn" onClick={copy}>
            copy digest
          </button>
          <button type="button" className="am-btn am-btn--quiet" onClick={onClose}>
            close · esc
          </button>
        </div>
        <p className="am-hashdlg-note">
          Truncated digests appear as 8 hex characters throughout the room.
          Mock data — no runtime connected.
        </p>
      </div>
    </div>
  )
}

// ── The clock face — a paused analog dial ───────────────────────────────────

export function ClockDial({ date, size = 96 }: { date: Date; size?: number }) {
  const hours = date.getUTCHours() + date.getUTCMinutes() / 60
  const hourAngle = ((hours % 12) / 12) * 360
  const minuteAngle = (date.getUTCMinutes() / 60) * 360

  const hand = (angle: number, length: number) => {
    const rad = ((angle - 90) * Math.PI) / 180
    return {
      x2: +(50 + Math.cos(rad) * length).toFixed(2),
      y2: +(50 + Math.sin(rad) * length).toFixed(2),
    }
  }
  const hourHand = hand(hourAngle, 23)
  const minuteHand = hand(minuteAngle, 35)

  return (
    <svg
      className="am-dial"
      width={size}
      height={size}
      viewBox="0 0 100 100"
      aria-hidden="true"
      focusable="false"
    >
      <circle className="am-dial-face" cx="50" cy="50" r="47" />
      {Array.from({ length: 12 }, (_, i) => {
        const a = ((i * 30 - 90) * Math.PI) / 180
        const major = i % 3 === 0
        const r1 = major ? 39.5 : 42.5
        return (
          <line
            key={i}
            className={major ? 'am-dial-tick am-dial-tick--major' : 'am-dial-tick'}
            x1={+(50 + Math.cos(a) * r1).toFixed(2)}
            y1={+(50 + Math.sin(a) * r1).toFixed(2)}
            x2={+(50 + Math.cos(a) * 45.5).toFixed(2)}
            y2={+(50 + Math.sin(a) * 45.5).toFixed(2)}
          />
        )
      })}
      <line
        className="am-dial-hand am-dial-hand--hour"
        x1="50"
        y1="50"
        x2={hourHand.x2}
        y2={hourHand.y2}
      />
      <line
        className="am-dial-hand"
        x1="50"
        y1="50"
        x2={minuteHand.x2}
        y2={minuteHand.y2}
      />
      <circle className="am-dial-pin" cx="50" cy="50" r="2.6" />
    </svg>
  )
}

// ── A quiet definition row (label → value) ──────────────────────────────────

export function Field({
  k,
  children,
}: {
  k: string
  children: ReactNode
}) {
  return (
    <div className="am-field">
      <dt className="am-field-k">{k}</dt>
      <dd className="am-field-v">{children}</dd>
    </div>
  )
}

export function Fields({ children }: { children: ReactNode }) {
  return <dl className="am-fields">{children}</dl>
}
