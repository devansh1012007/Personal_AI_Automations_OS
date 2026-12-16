// ─────────────────────────────────────────────────────────────────────────────
// CONCEPT 06 — NEO-BRUTALIST ENGINEERING · shared primitives
//
// The brutal kit: stamps, stickers, big buttons, square switches, hash chips
// with COPIED flashes, risk bars, the event ticker. Everything is flat,
// bordered (3px), shadowed (6px hard offset), and snaps at 100ms.
// ─────────────────────────────────────────────────────────────────────────────

import {
  useCallback, useEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode,
} from 'react'
import type { BlockColor } from './derive'
import { eventTone, fmtTime, sha8, type FeedItem } from './derive'

// ── hooks ────────────────────────────────────────────────────────────────────

export function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState<boolean>(
    () => typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia('(prefers-reduced-motion: reduce)').matches
      : false,
  )
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)')
    const onChange = () => setReduced(mq.matches)
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [])
  return reduced
}

/** Clipboard write with a legacy fallback. Resolves false when unavailable. */
export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch {
    /* fall through to the legacy path */
  }
  try {
    const ta = document.createElement('textarea')
    ta.value = text
    ta.setAttribute('readonly', '')
    ta.style.position = 'fixed'
    ta.style.opacity = '0'
    document.body.appendChild(ta)
    ta.select()
    const ok = document.execCommand('copy')
    document.body.removeChild(ta)
    return ok
  } catch {
    return false
  }
}

// ── class helpers ────────────────────────────────────────────────────────────

export const cx = (...parts: Array<string | false | null | undefined>): string =>
  parts.filter(Boolean).join(' ')

/** Filled block: color background, black text (cobalt/black get bone text). */
export const fill = (tone: BlockColor): string => `nb-b-${tone}`
/** Outlined block: bone background, 3px border in the tone, black text. */
export const outline = (tone: BlockColor): string => `nb-o-${tone}`

// ── sr-only live region ──────────────────────────────────────────────────────

export function Live({ children }: { children: ReactNode }) {
  return <span className="nb-sr" role="status" aria-live="polite">{children}</span>
}

// ── stamp: big bordered uppercase word ───────────────────────────────────────

export function Stamp({
  word, tone = 'bone', size = 'md', outlineVariant = false, className,
}: {
  word: string
  tone?: BlockColor
  size?: 'md' | 'lg' | 'xl'
  outlineVariant?: boolean
  className?: string
}) {
  return (
    <span
      className={cx(
        'nb-stamp',
        `nb-stamp--${size}`,
        outlineVariant ? outline(tone) : fill(tone),
        className,
      )}
    >
      {word}
    </span>
  )
}

// ── sticker: small rotated label plate with tape corners ─────────────────────

export function Sticker({
  children, tone = 'bone', outlineVariant = false, rot = -2, revealKey, title, className,
}: {
  children: ReactNode
  tone?: BlockColor
  outlineVariant?: boolean
  rot?: number
  /** change to re-trigger the 120ms reveal (scale 1.1 → 1) */
  revealKey?: string | number
  title?: string
  className?: string
}) {
  return (
    <span
      key={revealKey}
      title={title}
      className={cx('nb-sticker', 'nb-reveal', outlineVariant ? outline(tone) : fill(tone), className)}
      style={{ '--nb-rot': `${rot}deg` } as React.CSSProperties}
    >
      {children}
    </span>
  )
}

// ── tag: small flat label (tier / source / outcome) ──────────────────────────

export function Tag({
  children, tone = 'bone', outlineVariant = false, mono = false, className, title,
}: {
  children: ReactNode
  tone?: BlockColor
  outlineVariant?: boolean
  mono?: boolean
  className?: string
  title?: string
}) {
  return (
    <span
      title={title}
      className={cx(
        'nb-tag',
        mono && 'nb-tag--mono',
        outlineVariant ? outline(tone) : fill(tone),
        className,
      )}
    >
      {children}
    </span>
  )
}

// ── big button: ≥48px, uppercase, 3px border, hard shadow, hover grows ───────

export function BigButton({
  children, tone = 'bone', outlineVariant = false, className, ...rest
}: {
  children: ReactNode
  tone?: BlockColor
  outlineVariant?: boolean
} & ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      {...rest}
      className={cx('nb-btn', outlineVariant ? `nb-btn--outline nb-o-${tone}` : `nb-btn--fill nb-b-${tone}`, className)}
    >
      {children}
    </button>
  )
}

// ── square switch: the knob ROTATES 90° on state change (90ms) ───────────────

export function SquareSwitch({
  on, onToggle, label, id, className,
}: {
  on: boolean
  onToggle: () => void
  label: string
  id?: string
  className?: string
}) {
  return (
    <button type="button" role="switch" id={id} aria-checked={on} onClick={onToggle} className={cx('nb-switch', className)}>
      <span className="nb-switch__track" aria-hidden="true">
        <span className={cx('nb-switch__knob', on && 'nb-switch__knob--on')} />
      </span>
      <span className="nb-switch__label">{label}</span>
    </button>
  )
}

// ── hash chip: mono 8-char digest + COPY + COPIED sticker flash ──────────────

export function HashChip({
  sha, label, full = false,
}: {
  sha: string
  label?: string
  full?: boolean
}) {
  const [copied, setCopied] = useState(false)
  const [flashKey, setFlashKey] = useState(0)
  const timer = useRef<number | null>(null)
  useEffect(() => () => { if (timer.current) window.clearTimeout(timer.current) }, [])

  const onCopy = useCallback(async () => {
    const ok = await copyText(sha)
    if (!ok) return
    setCopied(true)
    setFlashKey((k) => k + 1)
    if (timer.current) window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setCopied(false), 1100)
  }, [sha])

  return (
    <span className="nb-hashchip">
      {label && <span className="nb-hashchip__label">{label}</span>}
      <code className="nb-hashchip__value">{full ? sha : sha8(sha)}</code>
      <button type="button" className="nb-hashchip__btn" onClick={onCopy} aria-label={`Copy ${label ? `${label} ` : ''}sha256 ${sha8(sha)}`}>
        COPY
      </button>
      {copied && (
        <Sticker tone="acid" rot={-4} revealKey={flashKey} className="nb-hashchip__flash">
          COPIED
        </Sticker>
      )}
    </span>
  )
}

// ── risk bar: flat block, 3px border, value labeled IN the bar ───────────────

export function RiskBar({
  value, tone = 'red', label = 'RISK',
}: {
  value: number // 0..1
  tone?: BlockColor
  label?: string
}) {
  const pct = Math.max(4, Math.min(100, Math.round(value * 100)))
  return (
    <div
      className={cx('nb-riskbar', `nb-riskbar--${tone}`)}
      role="img"
      aria-label={`${label} ${value.toFixed(2)} of 1.00`}
    >
      <span className="nb-riskbar__fill" style={{ width: `${pct}%` }} />
      <span className="nb-riskbar__label">{label} {value.toFixed(2)}</span>
      <span className="nb-riskbar__max" aria-hidden="true">1.00</span>
    </div>
  )
}

// ── tally: oversized numeral + label (the primary data-viz instrument) ───────

export function Numeral({
  value, label, tone = 'bone', outlineVariant = false, sub,
}: {
  value: ReactNode
  label: string
  tone?: BlockColor
  outlineVariant?: boolean
  sub?: ReactNode
}) {
  return (
    <span className={cx('nb-numeral', outlineVariant ? outline(tone) : fill(tone))}>
      <span className="nb-numeral__value">{value}</span>
      <span className="nb-numeral__label">{label}</span>
      {sub && <span className="nb-numeral__sub">{sub}</span>}
    </span>
  )
}

// ── section title: poster-scale heading with a number plate ──────────────────

export function SectionTitle({
  n, children, note,
}: {
  n: string
  children: ReactNode
  note?: ReactNode
}) {
  return (
    <div className="nb-sect">
      <h2 className="nb-sect__title">
        <span className="nb-sect__n" aria-hidden="true">{n}</span>
        {children}
      </h2>
      {note && <div className="nb-sect__note">{note}</div>}
    </div>
  )
}

// ── fact line: label / value ─────────────────────────────────────────────────

export function Fact({ k, v, mono = false }: { k: string; v: ReactNode; mono?: boolean }) {
  return (
    <span className={cx('nb-fact', mono && 'nb-fact--mono')}>
      <span className="nb-fact__k">{k}</span>
      <span className="nb-fact__v">{v}</span>
    </span>
  )
}

// ── the event ticker (marquee) ───────────────────────────────────────────────

function TickerList({ items, hidden = false }: { items: FeedItem[]; hidden?: boolean }) {
  return (
    <ul className="nb-marquee__list" aria-hidden={hidden || undefined}>
      {items.map((item) => (
        <li key={`${item.runId}-${item.event.seq}-${item.event.event_id}`} className="nb-marquee__item">
          <span className={cx('nb-marquee__time', `nb-tone-${eventTone(item.event.event_type)}`)}>
            {item.runId} · {item.event.event_type} · {fmtTime(item.event.recorded_at)}
          </span>
          <span className="nb-marquee__summary">{item.event.summary}</span>
        </li>
      ))}
    </ul>
  )
}

export function Marquee({ items }: { items: FeedItem[] }) {
  const reduced = useReducedMotion()
  const [paused, setPaused] = useState(false)

  if (reduced) {
    return (
      <div className="nb-marquee nb-marquee--static">
        <div className="nb-marquee__head">
          <span className="nb-marquee__title">EVENT TICKER</span>
          <span className="nb-marquee__hint">REDUCED MOTION — STATIC LIST</span>
        </div>
        <ol className="nb-marquee__static">
          {items.slice(0, 10).map((item) => (
            <li key={`${item.runId}-${item.event.seq}-${item.event.event_id}`}>
              <span className={cx('nb-marquee__time', `nb-tone-${eventTone(item.event.event_type)}`)}>
                {item.runId} · {item.event.event_type} · {fmtTime(item.event.recorded_at)}
              </span>
              <span className="nb-marquee__summary">{item.event.summary}</span>
            </li>
          ))}
        </ol>
      </div>
    )
  }

  return (
    <div className="nb-marquee">
      <div className="nb-marquee__head">
        <span className="nb-marquee__title">EVENT TICKER</span>
        <SquareSwitch
          on={paused}
          onToggle={() => setPaused((p) => !p)}
          label={paused ? 'PAUSED' : 'RUNNING'}
        />
      </div>
      <div
        className={cx('nb-marquee__viewport', paused && 'nb-marquee__viewport--paused')}
        tabIndex={0}
        role="region"
        aria-label={`Recent ledger events — scrolling ticker. ${items.length} most recent events. Hover or focus to pause.`}
      >
        <div className="nb-marquee__track">
          <TickerList items={items} />
          <TickerList items={items} hidden />
        </div>
      </div>
    </div>
  )
}

// ── scrollable table region (focusable, bordered) ────────────────────────────

export function TableScroll({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="nb-tablescroll" tabIndex={0} role="region" aria-label={label}>
      {children}
    </div>
  )
}
