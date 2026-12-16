// ─────────────────────────────────────────────────────────────────────────────
// Concept 20 · Trust Arcade — shared UI primitives
// The system object (announce / inspect digest / open run), pixel icons,
// the cursor hand, state plates, tier tags, HP/XP meters, the typewriter
// dialogue box and the digest inspector dialog.
// ─────────────────────────────────────────────────────────────────────────────

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import type { Run } from '../../data/types'
import { RUNS } from '../../data/scenario'

// ── System context ──────────────────────────────────────────────────────────

export type ChapterId = 'questlog' | 'battlelog' | 'inventory' | 'continue' | 'rulebook'

export interface PcSystem {
  /** Queue a polite screen-reader announcement. */
  announce: (msg: string) => void
  /** Open the digest inspector for a full 64-char sha256. */
  inspectDigest: (hash: string, label: string) => void
  /** Select a run (optionally jumping to a chapter). */
  openRun: (runId: string, chapter?: ChapterId) => void
  /** Fire the one-shot 8-bit flash (skipped under reduced motion). */
  flash: () => void
}

export const PcCtx = createContext<PcSystem>({
  announce: () => {},
  inspectDigest: () => {},
  openRun: () => {},
  flash: () => {},
})

export const usePc = () => useContext(PcCtx)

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

export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(prefersReducedMotion)
  useEffect(() => {
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)')
    const on = () => setReduced(mq.matches)
    mq.addEventListener('change', on)
    return () => mq.removeEventListener('change', on)
  }, [])
  return reduced
}

// ── Quest grammar (runs as quests) ──────────────────────────────────────────

export type QuestState = 'cleared' | 'refused' | 'paused' | 'incomplete' | 'glitched'

export const QUEST_LABEL: Record<QuestState, string> = {
  cleared: 'CLEARED',
  refused: 'REFUSED',
  paused: 'PAUSED',
  incomplete: 'INCOMPLETE',
  glitched: 'GLITCHED',
}

export function questStateOf(run: Run): QuestState {
  switch (run.status) {
    case 'committed':
      return 'cleared'
    case 'blocked':
      return 'refused'
    case 'recovered':
      return 'paused'
    case 'incomplete':
      return 'incomplete'
    case 'unknown':
      return 'glitched'
  }
}

/** World-level chip for a run: 1-1 … 1-5 (index in the seeded RUNS list). */
export function levelOf(runId: string): string {
  const i = RUNS.findIndex((r) => r.id === runId)
  return i < 0 ? '1-?' : `1-${i + 1}`
}

/** XP is earned from evidence only — verified checks, mediated calls, observed
 *  passes. Nothing is scored for effort, proposals or asserted rows. */
export interface QuestXP {
  xp: number
  parts: string[]
}

export function questXP(run: Run): QuestXP {
  const parts: string[] = []
  let xp = 0
  const okChecks = run.bundle
    ? run.bundle.verification.checks.filter((c) => c.ok).length
    : 0
  if (okChecks > 0) {
    xp += okChecks
    parts.push(`${okChecks} verification checks OK`)
  }
  const t2 = run.toolCalls.filter(
    (t) => t.mediation === 'mediated' && t.outcome === 'allow',
  ).length
  if (t2 > 0) {
    xp += t2
    parts.push(`${t2} allowed Mediated (T2) calls`)
  }
  const obs = run.bundle
    ? run.bundle.observed_tests
    : run.tests.filter((t) => t.source === 'observed' && t.state === 'pass').length
  if (obs > 0) {
    xp += obs
    parts.push(`${obs} observed test passes`)
  }
  return { xp, parts }
}

/** Honest verification label for a run (or why there is none). */
export function verifyLabelOf(run: Run): string {
  if (run.bundle) return run.bundle.verification.state
  if (run.status === 'blocked') return 'BLOCKED'
  if (run.status === 'unknown') return 'UNKNOWN_OUTCOME'
  return 'NO BUNDLE'
}

// ── Pixel icons (deterministic, hand-authored rects) ────────────────────────

export function CursorHand({ size = 14 }: { size?: number }) {
  return (
    <span className="pc-hand" aria-hidden="true">
      <svg width={size} height={(size * 10) / 8} viewBox="0 0 8 10" shapeRendering="crispEdges">
        <rect x="2" y="0" width="3" height="1" fill="currentColor" />
        <rect x="2" y="1" width="4" height="1" fill="currentColor" />
        <rect x="2" y="2" width="5" height="1" fill="currentColor" />
        <rect x="2" y="3" width="6" height="1" fill="currentColor" />
        <rect x="0" y="4" width="8" height="1" fill="currentColor" />
        <rect x="1" y="5" width="7" height="1" fill="currentColor" />
        <rect x="1" y="6" width="7" height="1" fill="currentColor" />
        <rect x="2" y="7" width="5" height="1" fill="currentColor" />
        <rect x="2" y="8" width="5" height="1" fill="currentColor" />
        <rect x="3" y="9" width="3" height="1" fill="currentColor" />
      </svg>
    </span>
  )
}

export function PixelCoin({ size = 14 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 8 8" shapeRendering="crispEdges" aria-hidden="true">
      <rect x="2" y="0" width="4" height="1" fill="currentColor" />
      <rect x="1" y="1" width="6" height="1" fill="currentColor" />
      <rect x="0" y="2" width="8" height="4" fill="currentColor" />
      <rect x="1" y="6" width="6" height="1" fill="currentColor" />
      <rect x="2" y="7" width="4" height="1" fill="currentColor" />
      <rect x="3" y="2" width="2" height="4" fill="#1a1c2c" />
    </svg>
  )
}

export function PixelAlert({ size = 14 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 8 8" shapeRendering="crispEdges" aria-hidden="true">
      <rect x="3" y="0" width="2" height="5" fill="currentColor" />
      <rect x="3" y="6" width="2" height="2" fill="currentColor" />
    </svg>
  )
}

export function PixelStar({ ok, size = 14 }: { ok: boolean; size?: number }) {
  const fill = ok ? 'currentColor' : 'none'
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 9 9"
      shapeRendering="crispEdges"
      aria-hidden="true"
      style={{ color: ok ? undefined : '#5a5e74' }}
    >
      <g fill={fill} stroke="currentColor" strokeWidth={ok ? 0 : 1}>
        <rect x="4" y="0" width="1" height="1" />
        <rect x="3" y="1" width="3" height="1" />
        <rect x="1" y="2" width="7" height="1" />
        <rect x="0" y="3" width="9" height="2" />
        <rect x="1" y="5" width="7" height="1" />
        <rect x="2" y="6" width="2" height="1" />
        <rect x="5" y="6" width="2" height="1" />
        <rect x="2" y="7" width="1" height="1" />
        <rect x="6" y="7" width="1" height="1" />
      </g>
    </svg>
  )
}

export type ItemIcon =
  | 'scroll' | 'deck' | 'crest' | 'chest' | 'screen' | 'signet' | 'gap' | 'orb'

/** 16×16 pixel item icons for inventory slots. */
export function PixelItem({ icon, size = 28 }: { icon: ItemIcon; size?: number }) {
  const f = 'currentColor'
  const n = '#1a1c2c'
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" shapeRendering="crispEdges" aria-hidden="true">
      {icon === 'scroll' && (
        <g fill={f}>
          <rect x="3" y="1" width="10" height="14" />
          <rect x="1" y="2" width="2" height="12" />
          <rect x="13" y="2" width="2" height="12" />
          <g fill={n}>
            <rect x="5" y="4" width="6" height="1" />
            <rect x="5" y="6" width="6" height="1" />
            <rect x="5" y="8" width="6" height="1" />
            <rect x="5" y="10" width="4" height="1" />
          </g>
        </g>
      )}
      {icon === 'deck' && (
        <g fill={f}>
          <rect x="1" y="4" width="10" height="10" />
          <rect x="11" y="3" width="3" height="11" />
          <g fill={n}>
            <rect x="3" y="6" width="6" height="1" />
            <rect x="3" y="8" width="6" height="1" />
            <rect x="3" y="10" width="4" height="1" />
          </g>
        </g>
      )}
      {icon === 'crest' && (
        <g fill={f}>
          <rect x="2" y="1" width="12" height="7" />
          <rect x="3" y="8" width="10" height="2" />
          <rect x="5" y="10" width="6" height="2" />
          <rect x="7" y="12" width="2" height="2" />
          <g fill={n}>
            <rect x="7" y="3" width="2" height="4" />
            <rect x="6" y="4" width="4" height="2" />
          </g>
        </g>
      )}
      {icon === 'chest' && (
        <g fill={f}>
          <rect x="1" y="3" width="14" height="4" />
          <rect x="1" y="7" width="14" height="7" />
          <g fill={n}>
            <rect x="6" y="6" width="4" height="4" />
            <rect x="7" y="8" width="2" height="2" />
          </g>
        </g>
      )}
      {icon === 'screen' && (
        <g fill={f}>
          <rect x="1" y="1" width="14" height="10" />
          <rect x="5" y="12" width="6" height="2" />
          <rect x="3" y="14" width="10" height="1" />
          <g fill={n}>
            <rect x="3" y="3" width="4" height="1" />
            <rect x="3" y="5" width="8" height="1" />
            <rect x="3" y="7" width="6" height="1" />
          </g>
        </g>
      )}
      {icon === 'signet' && (
        <g fill={f}>
          <rect x="1" y="1" width="6" height="6" />
          <rect x="7" y="6" width="2" height="2" />
          <rect x="9" y="8" width="4" height="2" />
          <rect x="11" y="10" width="2" height="5" />
          <rect x="13" y="11" width="2" height="2" />
          <g fill={n}>
            <rect x="3" y="3" width="2" height="2" />
          </g>
        </g>
      )}
      {icon === 'gap' && (
        <g fill={f}>
          <rect x="2" y="2" width="3" height="3" />
          <rect x="8" y="2" width="3" height="3" />
          <rect x="5" y="6" width="2" height="2" />
          <rect x="2" y="10" width="3" height="3" />
          <rect x="8" y="10" width="3" height="3" />
        </g>
      )}
      {icon === 'orb' && (
        <g fill={f}>
          <rect x="5" y="1" width="6" height="1" />
          <rect x="3" y="2" width="10" height="2" />
          <rect x="2" y="4" width="12" height="8" />
          <rect x="3" y="12" width="10" height="2" />
          <rect x="5" y="14" width="6" height="1" />
          <g fill={n}>
            <rect x="6" y="5" width="2" height="2" />
          </g>
        </g>
      )}
    </svg>
  )
}

// ── State plate (quest badge) ───────────────────────────────────────────────

export function StatePlate({
  state,
  bounce = false,
  label,
}: {
  state: QuestState
  bounce?: boolean
  label?: string
}) {
  return (
    <span className={`pc-plate pc-plate--${state}${bounce ? ' pc-bounce' : ''}`}>
      {label ?? QUEST_LABEL[state]}
    </span>
  )
}

// ── Tier tags — the honesty floor, exact words, never color alone ───────────

export type TierTagKind = 'T2' | 'T1' | 'asserted' | 'plain'

export function TierTag({ kind, text }: { kind: TierTagKind; text?: string }) {
  const label =
    text ??
    (kind === 'T2'
      ? 'Mediated (T2)'
      : kind === 'T1'
        ? 'Observed (T1)'
        : kind === 'asserted'
          ? 'Asserted'
          : 'no tier claim')
  const cls =
    kind === 'T2' ? 'pc-tier' : kind === 'T1' ? 'pc-tier pc-tier--t1' : kind === 'asserted' ? 'pc-tier pc-tier--asserted' : 'pc-tier pc-tier--plain'
  return <span className={cls}>{label}</span>
}

// ── HP / XP meters ──────────────────────────────────────────────────────────

export function Meter({
  label,
  value,
  max,
  tone = 'green',
  valueText,
}: {
  label: string
  value: number
  max: number
  tone?: 'green' | 'gold' | 'red' | 'grey'
  valueText: string
}) {
  const pct = max > 0 ? Math.max(0, Math.min(100, Math.round((value / max) * 100))) : 0
  return (
    <div className="pc-meter-row">
      <p className="pc-meter-label">{label}</p>
      <div
        className="pc-meter"
        role="meter"
        aria-valuemin={0}
        aria-valuemax={max}
        aria-valuenow={value}
        aria-label={label}
      >
        <div
          className={`pc-meter-fill pc-meter-fill--${tone}`}
          style={{ width: `${pct}%` }}
        />
      </div>
      <p className="pc-meter-val">{valueText}</p>
    </div>
  )
}

// ── Typewriter dialogue ─────────────────────────────────────────────────────

/**
 * Reveals text character by character (~18ms/char). Click or Enter skips to
 * the end. Instant under prefers-reduced-motion. The full text is always
 * exposed to assistive tech via aria-label.
 */
export function Typewriter({ text, speed = 18 }: { text: string; speed?: number }) {
  const reduced = usePrefersReducedMotion()
  const [n, setN] = useState(reduced ? text.length : 0)

  useEffect(() => {
    setN(reduced ? text.length : 0)
  }, [text, reduced])

  useEffect(() => {
    if (reduced || n >= text.length) return
    const t = window.setInterval(() => {
      setN((v) => (v + 1 >= text.length ? text.length : v + 1))
    }, speed)
    return () => window.clearInterval(t)
  }, [reduced, n, text.length, speed])

  const skip = useCallback(() => setN(text.length), [text.length])

  useEffect(() => {
    if (reduced || n >= text.length) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Enter') skip()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [reduced, n, text.length, skip])

  const done = n >= text.length
  return (
    <p className="pc-type" aria-label={text} onClick={skip} title={done ? undefined : 'Click or press Enter to skip'}>
      <span aria-hidden="true">
        {text.slice(0, n)}
        {!done && <span className="pc-type-cursor" />}
      </span>
    </p>
  )
}

// ── Digest chip + inspector dialog ──────────────────────────────────────────

export function HashChip({
  hash,
  label,
  chars = 8,
}: {
  hash: string
  label: string
  chars?: number
}) {
  const { inspectDigest } = usePc()
  return (
    <button
      type="button"
      className="pc-hash"
      onClick={() => inspectDigest(hash, label)}
      title={`Inspect full digest — ${label}`}
    >
      {trunc(hash, chars)}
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
  const { announce } = usePc()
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
    <div className="pc-overlay" role="presentation" onClick={onClose}>
      <div
        ref={dialogRef}
        className="pc-dialog"
        role="dialog"
        aria-modal="true"
        aria-label={state.label}
        tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
      >
        <p className="pc-dialog-title">DIGEST INSPECTOR</p>
        <p className="pc-kicker">{state.label}</p>
        <pre className="pc-dialog-hash">{state.hash}</pre>
        <div className="pc-dialog-actions">
          <button type="button" className="pc-btn pc-btn--gold" onClick={copy}>
            {copied ? 'COPIED' : 'COPY DIGEST'}
          </button>
          <button type="button" className="pc-btn" onClick={onClose}>
            CLOSE [ESC]
          </button>
        </div>
        <p className="pc-dialog-note">
          sha256 · 64 hex chars · shown truncated (8 chars) elsewhere in the cabinet.
          Mock data — no runtime connected.
        </p>
      </div>
    </div>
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
    <div className={className} tabIndex={0} role="region" aria-label={label}>
      {children}
    </div>
  )
}
