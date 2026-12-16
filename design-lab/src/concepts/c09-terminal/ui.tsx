// ─────────────────────────────────────────────────────────────────────────────
// Concept 09 · Retro-Futurist Terminal — shared TUI primitives:
// bevelled panes, keyboard-navigable rows, ASCII charts, chips.
// ─────────────────────────────────────────────────────────────────────────────

import { Fragment, useRef } from 'react'
import type { KeyboardEvent as RKEvent, ReactNode } from 'react'
import { barCells, coverageOf, spark, STATUS_GLYPH, STATUS_WORD, useRt } from './shared'
import type { Run, RunScenarioStatus } from '../../data/types'

export function cx(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(' ')
}

// ── Pane ─────────────────────────────────────────────────────────────────────

export interface PaneProps {
  id: string
  title: string
  meta?: ReactNode
  area?: string
  onKey?: (e: RKEvent<HTMLElement>) => void
  className?: string
  bodyClassName?: string
  children: ReactNode
}

export function Pane(p: PaneProps) {
  const sys = useRt()
  const ref = useRef<HTMLElement>(null)
  const active = sys.activePane === p.id
  return (
    <section
      ref={ref}
      className={cx('rt-pane', active && 'rt-pane--active', p.className)}
      style={p.area ? { gridArea: p.area } : undefined}
      tabIndex={0}
      aria-label={p.title}
      onFocus={() => sys.setActivePane(p.id)}
      onMouseDown={() => {
        if (document.activeElement !== ref.current) ref.current?.focus()
      }}
      onKeyDown={(e) => {
        if (e.target === e.currentTarget && p.onKey) p.onKey(e)
      }}
    >
      <header className="rt-pane-t">
        <span className="rt-pane-notch" aria-hidden>┤</span>
        <span className="rt-pane-title">{p.title}</span>
        <span className="rt-pane-fill" aria-hidden />
        {p.meta != null && <span className="rt-pane-meta">{p.meta}</span>}
        <span className="rt-pane-notch" aria-hidden>├</span>
      </header>
      <div className={cx('rt-pane-b', p.bodyClassName)}>{p.children}</div>
    </section>
  )
}

// ── keyboard-navigable lists ────────────────────────────────────────────────

/** j/k (+arrows) selection + Enter/O open, delegated from the pane keydown. */
export function useKbdList<T>(paneId: string, items: T[], onOpen: (item: T) => void) {
  const sys = useRt()
  const count = items.length
  const idx = sys.selOf(paneId, count)
  const onPaneKey = (e: RKEvent<HTMLElement>) => {
    if (count === 0) return
    const k = e.key
    if (k === 'j' || k === 'ArrowDown') {
      e.preventDefault()
      sys.setSelOf(paneId, (idx + 1) % count)
    } else if (k === 'k' || k === 'ArrowUp') {
      e.preventDefault()
      sys.setSelOf(paneId, (idx - 1 + count) % count)
    } else if (k === 'Enter' || k === 'o' || k === 'O') {
      e.preventDefault()
      onOpen(items[Math.min(idx, count - 1)])
    }
  }
  return { idx, onPaneKey }
}

export interface KbdRowsProps<T> {
  paneId: string
  items: T[]
  onOpen: (item: T) => void
  label: string
  keyOf: (item: T, i: number) => string
  render: (item: T, i: number, sel: boolean) => ReactNode
}

export function KbdRows<T>(props: KbdRowsProps<T>) {
  const sys = useRt()
  const idx = sys.selOf(props.paneId, props.items.length)
  return (
    <div className="rt-rows" role="listbox" aria-label={props.label}>
      {props.items.map((it, i) => (
        <div
          key={props.keyOf(it, i)}
          role="option"
          aria-selected={i === idx}
          className={i === idx ? 'rt-row rt-row--sel' : 'rt-row'}
          onClick={() => {
            sys.setSelOf(props.paneId, i)
            props.onOpen(it)
          }}
        >
          {props.render(it, i, i === idx)}
        </div>
      ))}
    </div>
  )
}

// ── display pieces ──────────────────────────────────────────────────────────

export function Readout({ n, label, tone }: { n: string; label: string; tone?: 'green' | 'red' }) {
  return (
    <div className="rt-readout">
      <span className={cx('rt-readout-n', tone === 'green' && 'rt-green', tone === 'red' && 'rt-red')}>{n}</span>
      <span className="rt-readout-l">{label}</span>
    </div>
  )
}

export function Big(props: {
  children: ReactNode
  tone?: 'green' | 'red'
  xl?: boolean
  bloom?: boolean
  className?: string
}) {
  return (
    <div
      className={cx(
        'rt-big',
        props.xl && 'rt-big--xl',
        props.tone === 'green' && 'rt-green',
        props.tone === 'red' && 'rt-red',
        props.bloom && 'rt-bloom',
        props.className,
      )}
    >
      {props.children}
    </div>
  )
}

export function StatusGlyph({ status }: { status: RunScenarioStatus }) {
  return (
    <span className="rt-glyph" title={STATUS_WORD[status]}>
      {STATUS_GLYPH[status]}
    </span>
  )
}

export function Tag({ children, tone }: { children: ReactNode; tone?: 'green' | 'red' | 'bright' }) {
  return (
    <span
      className={cx(
        'rt-tag',
        tone === 'green' && 'rt-tag--green',
        tone === 'red' && 'rt-tag--red',
        tone === 'bright' && 'rt-tag--bright',
      )}
    >
      {children}
    </span>
  )
}

export function KV(props: { k: string; v: ReactNode; tone?: 'green' | 'red' | 'bright' | 'dim' }) {
  return (
    <>
      <span className="rt-k">{props.k}</span>
      <span
        className={cx(
          'rt-v',
          props.tone === 'green' && 'rt-green',
          props.tone === 'red' && 'rt-red',
          props.tone === 'bright' && 'rt-bright',
          props.tone === 'dim' && 'rt-dim',
        )}
      >
        {props.v}
      </span>
    </>
  )
}

export function Note({ children }: { children: ReactNode }) {
  return <p className="rt-note">{children}</p>
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="rt-empty">{children}</p>
}

export function ShaChip({ sha, k }: { sha: string; k?: string }) {
  const sys = useRt()
  return (
    <button
      type="button"
      className="rt-sha"
      title={`COPY ${k ?? 'SHA-256'} · ${sha}`}
      onClick={() => sys.copySha(sha)}
    >
      {sha.slice(0, 8)}…
    </button>
  )
}

// ── charts ──────────────────────────────────────────────────────────────────

/** Horizontal block bar — `██████░░░░`. */
export function Bar({ n, w }: { n: number; w: number }) {
  return (
    <span className="rt-bar" aria-hidden>
      <i className="rt-b1">{'█'.repeat(n)}</i>
      <i className="rt-b3">{'░'.repeat(Math.max(0, w - n))}</i>
    </span>
  )
}

/** Risk readout — `0.92 █████████░`. */
export function Risk({ v }: { v: number }) {
  const [n, r] = barCells(v, 10)
  return (
    <span className="rt-risk">
      <b>{v.toFixed(2)}</b>
      <Bar n={n} w={n + r} />
    </span>
  )
}

/** Sparkline — `▁▂▃▅▃▂`. */
export function Spark({ vals, label }: { vals: number[]; label?: string }) {
  return (
    <span className="rt-spark" title={label} aria-hidden>
      {spark(vals)}
    </span>
  )
}

/** Mediation coverage bar — T2 `█` vs T1 `▓` vs asserted `░`, with legend. */
export function Coverage({ run }: { run: Run }) {
  const { t2, t1, asserted } = coverageOf(run)
  const total = t2 + t1 + asserted
  const w = 26
  const a = Math.min(w, Math.round((t2 / Math.max(1, total)) * w))
  const b = Math.min(w - a, Math.round((t1 / Math.max(1, total)) * w))
  const c = Math.max(asserted > 0 ? 1 : 0, w - a - b)
  return (
    <div>
      <div className="rt-cov-bar">
        <span className="rt-bar rt-bar--lg" aria-hidden>
          <i className="rt-b1">{'█'.repeat(a)}</i>
          <i className="rt-b2">{'▓'.repeat(b)}</i>
          <i className="rt-b3">{'░'.repeat(c)}</i>
        </span>
        {total === 0 && <span className="rt-dim"> NO CAPTURE ROWS</span>}
      </div>
      <div className="rt-cov-legend">
        <span>
          <i className="rt-b1">█</i>MEDIATED (T2) {t2}
        </span>
        <span>
          <i className="rt-b2">▓</i>OBSERVED (T1) {t1}
        </span>
        <span>
          <i className="rt-b3">░</i>ASSERTED {asserted}
        </span>
      </div>
    </div>
  )
}

/** Phase bracket chain — `[CREATED]→[QUEUED]→…` with the current bracket inverted. */
export function PhaseChain({ run }: { run: Run }) {
  const chain: string[] = []
  for (const p of run.phases) {
    if (!chain.includes(p.phase)) chain.push(p.phase)
  }
  const cur = run.phases[run.phases.length - 1]?.phase
  return (
    <div className="rt-chain" aria-label={`Phase chain, current phase ${cur}`}>
      {chain.map((ph, i) => (
        <Fragment key={ph}>
          {i > 0 && (
            <span className="rt-chain-arrow" aria-hidden>
              →
            </span>
          )}
          <span className={ph === cur ? 'rt-chain-step rt-chain-step--cur' : 'rt-chain-step'}>{ph}</span>
        </Fragment>
      ))}
    </div>
  )
}
