// ─────────────────────────────────────────────────────────────────────────────
// Concept 02 — Timeline scrubber
// Horizontal lifecycle axis for one run: event ticks, playhead, drag + click
// scrubbing, keyboard arrows, tooltip with the event summary.
// Hand-built SVG/CSS — no charting library.
// ─────────────────────────────────────────────────────────────────────────────
import { useRef, useState } from 'react'
import type { ReactNode } from 'react'
import type { LedgerEvent, Run } from '../../data/types'
import { Icon, eventTone, fmtDay, fmtTime } from './ui'

interface TimelineProps {
  run: Run
  events: LedgerEvent[]
  activeIdx: number
  onSelect: (idx: number) => void
  /** extra header content on the right of the module label */
  headerRight?: ReactNode
}

export function Timeline({ run, events, activeIdx, onSelect, headerRight }: TimelineProps) {
  const trackRef = useRef<HTMLDivElement>(null)
  const [dragging, setDragging] = useState(false)
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)
  const [focused, setFocused] = useState(false)

  const n = events.length
  const start = Date.parse(run.started_at)
  const end = Math.max(Date.parse(run.ended_at ?? events[n - 1].recorded_at), start + 1)
  const span = end - start

  const posOf = (i: number) => (Date.parse(events[i].recorded_at) - start) / span
  const posOfMs = (ms: number) => (ms - start) / span
  const nearest = (p: number) => {
    let best = 0
    let bestD = Infinity
    for (let i = 0; i < n; i++) {
      const d = Math.abs(posOf(i) - p)
      if (d < bestD - 1e-9) {
        bestD = d
        best = i
      }
    }
    return best
  }
  const pointerP = (clientX: number) => {
    const el = trackRef.current
    if (!el) return 0
    const r = el.getBoundingClientRect()
    return Math.max(0, Math.min(1, (clientX - r.left) / r.width))
  }

  const showIdx = hoverIdx ?? activeIdx
  const ev = events[showIdx]
  const headP = posOf(activeIdx)
  const tipP = Math.max(7, Math.min(93, posOf(showIdx) * 100))
  const tipVisible = dragging || hoverIdx !== null || focused

  const onKeyDown = (e: React.KeyboardEvent) => {
    let handled = true
    if (e.key === 'ArrowRight' || e.key === 'ArrowUp') {
      onSelect(Math.min(n - 1, activeIdx + 1))
    } else if (e.key === 'ArrowLeft' || e.key === 'ArrowDown') {
      onSelect(Math.max(0, activeIdx - 1))
    } else if (e.key === 'Home') {
      onSelect(0)
    } else if (e.key === 'End') {
      onSelect(n - 1)
    } else {
      handled = false
    }
    if (handled) e.preventDefault()
  }

  return (
    <div className="ck-tl">
      <div className="ck-tl-head">
        <span className="ck-panel-label">Timeline — {run.id}</span>
        <span className="ck-tl-meta ck-mono">
          <span>{fmtDay(run.started_at)} {fmtTime(run.started_at)}</span>
          <span className="ck-tl-dash">→</span>
          <span>{run.ended_at ? `${fmtDay(run.ended_at)} ${fmtTime(run.ended_at)}` : 'open'}</span>
          <span className="ck-tl-count">{n} events</span>
        </span>
        {headerRight}
      </div>

      <div
        ref={trackRef}
        className={`ck-tl-track${dragging ? ' is-dragging' : ''}${focused ? ' is-focused' : ''}`}
        role="slider"
        tabIndex={0}
        aria-label={`Lifecycle timeline for ${run.id} — arrow keys move between ${n} events`}
        aria-orientation="horizontal"
        aria-valuemin={0}
        aria-valuemax={n - 1}
        aria-valuenow={activeIdx}
        aria-valuetext={`Event ${activeIdx + 1} of ${n}: ${events[activeIdx].event_type} at ${fmtTime(events[activeIdx].recorded_at)}`}
        onKeyDown={onKeyDown}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
        onPointerDown={(e) => {
          e.preventDefault()
          e.currentTarget.setPointerCapture?.(e.pointerId)
          setDragging(true)
          onSelect(nearest(pointerP(e.clientX)))
        }}
        onPointerMove={(e) => {
          const idx = nearest(pointerP(e.clientX))
          setHoverIdx(idx)
          if (dragging) onSelect(idx)
        }}
        onPointerUp={() => setDragging(false)}
        onPointerCancel={() => setDragging(false)}
        onPointerLeave={() => setHoverIdx(null)}
      >
        {/* axis */}
        <span className="ck-tl-axis" aria-hidden="true" />
        <span className="ck-tl-axis ck-tl-axis--mid" aria-hidden="true" />

        {/* event ticks */}
        {events.map((e2, i) => (
          <span
            key={`${e2.event_id}-${i}`}
            className={`ck-tick ck-tick--${eventTone(e2)}${i === activeIdx ? ' is-active' : ''}`}
            style={{ left: `${posOf(i) * 100}%` }}
            title={`${fmtTime(e2.recorded_at)} · ${e2.event_type}`}
            aria-hidden="true"
          />
        ))}

        {/* playhead */}
        <span className="ck-tl-head-line" style={{ left: `${headP * 100}%` }} aria-hidden="true" />
        <span className="ck-tl-head-dot" style={{ left: `${headP * 100}%` }} aria-hidden="true" />
      </div>

      <div className="ck-tl-scale ck-mono" aria-hidden="true">
        <span>{fmtTime(run.started_at)}</span>
        <span>{fmtTime(new Date(start + span / 2).toISOString())}</span>
        <span>{run.ended_at ? fmtTime(run.ended_at) : fmtTime(events[n - 1].recorded_at)}</span>
      </div>

      {ev ? (
        <div
          className={`ck-tl-tip${tipVisible ? ' is-on' : ''}`}
          style={{ left: `${tipP}%` }}
          aria-hidden="true"
        >
          <span className="ck-tl-tip-t ck-mono">
            {fmtDay(ev.recorded_at)} {fmtTime(ev.recorded_at)} · seq {ev.seq}
          </span>
          <span className="ck-tl-tip-type ck-mono">{ev.event_type}</span>
          <span className="ck-tl-tip-sum">{ev.summary}</span>
          {tipVisible ? null : <span className="ck-tl-tip-hint"><Icon n="focus" size={10} /> drag to scrub</span>}
        </div>
      ) : null}
    </div>
  )
}
