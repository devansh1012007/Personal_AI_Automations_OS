// ─────────────────────────────────────────────────────────────────────────────
// Concept 02 — right zone: pinned events + live event stream
// The stream replays the primary run's ledger: a new event every ~2.2s, newest
// on top (cyan edge), oldest fading to 40%. Hover holds it; LIVE/PAUSED toggles
// it; it starts PAUSED under prefers-reduced-motion. Rows are pinnable.
// ─────────────────────────────────────────────────────────────────────────────
import { useMemo } from 'react'
import type { LedgerEvent } from '../../data/types'
import { Icon, Led, eventTone, fmtTime } from './ui'

export interface StreamRow {
  key: string
  ev: LedgerEvent
}

interface StreamPanelProps {
  rows: StreamRow[]
  live: boolean
  hovering: boolean
  onToggleLive: () => void
  filter: string
  onFilter: (s: string) => void
  pinned: LedgerEvent[]
  onPinToggle: (ev: LedgerEvent) => void
  onHoverChange: (h: boolean) => void
  onClose: () => void
  onJump: (ev: LedgerEvent) => void
  isPinned: (eventId: string) => boolean
}

export function StreamPanel({
  rows,
  live,
  hovering,
  onToggleLive,
  filter,
  onFilter,
  pinned,
  onPinToggle,
  onHoverChange,
  onClose,
  onJump,
  isPinned,
}: StreamPanelProps) {
  const q = filter.trim().toLowerCase()
  const shown = useMemo(
    () =>
      rows.filter(
        (r) =>
          !q ||
          r.ev.event_type.toLowerCase().includes(q) ||
          r.ev.summary.toLowerCase().includes(q) ||
          r.ev.recorded_at.includes(q),
      ),
    [rows, q],
  )

  return (
    <div className="ck-aside-inner">
      {/* ── Pinned ─────────────────────────────────────────────────────────── */}
      <section className="ck-panel ck-pin" aria-label="Pinned events">
        <header className="ck-panel-h">
          <span className="ck-panel-label">Pinned</span>
          <span className="ck-panel-right ck-mono">{pinned.length} held</span>
        </header>
        {pinned.length === 0 ? (
          <p className="ck-pin-empty">
            Pin events from the stream — they collect here for the decision.
          </p>
        ) : (
          <ul className="ck-pin-list">
            {pinned.map((ev) => (
              <li key={ev.event_id}>
                <div className="ck-pin-row">
                  <button
                    type="button"
                    className="ck-pin-main"
                    onClick={() => onJump(ev)}
                    title="Jump to this event in the inspector timeline"
                  >
                    <span className="ck-stream-time ck-mono">{fmtTime(ev.recorded_at)}</span>
                    <span className={`ck-stream-type ck-mono ck-stream-type--${eventTone(ev)}`}>
                      <Led tone={eventTone(ev)} size={6} pulse={false} />
                      {ev.event_type}
                    </span>
                    <span className="ck-pin-sum">{ev.summary}</span>
                  </button>
                  <button
                    type="button"
                    className="ck-pinbtn is-on"
                    onClick={() => onPinToggle(ev)}
                    aria-label={`Unpin event ${ev.event_type}`}
                    title="Unpin"
                  >
                    <Icon n="pin" size={12} />
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* ── Event stream ───────────────────────────────────────────────────── */}
      <section className="ck-panel ck-stream" aria-label="Live event stream">
        <header className="ck-panel-h">
          <span className="ck-panel-label">Event stream</span>
          <span className="ck-stream-tools">
            {live && hovering ? (
              <span className="ck-hold ck-mono" title="Stream holds while the cursor is over it">
                <Icon n="clock" size={11} /> hold
              </span>
            ) : null}
            <button
              type="button"
              className={`ck-live-btn${live ? ' is-live' : ''}`}
              onClick={onToggleLive}
              aria-pressed={live}
              title={live ? 'Pause the stream' : 'Resume the stream'}
            >
              {live ? <Icon n="pause" size={11} /> : <Icon n="play" size={11} />}
              {live ? 'LIVE' : 'PAUSED'}
            </button>
            <button
              type="button"
              className="ck-iconbtn ck-stream-close"
              onClick={onClose}
              aria-label="Hide event stream panel"
              title="Hide event stream"
            >
              <Icon n="close" size={13} />
            </button>
          </span>
        </header>

        <div className="ck-stream-filter">
          <Icon n="search" size={12} />
          <input
            type="text"
            value={filter}
            onChange={(e) => onFilter(e.target.value)}
            placeholder="Filter as you type…"
            aria-label="Filter event stream"
            spellCheck={false}
          />
          {filter ? (
            <button type="button" onClick={() => onFilter('')} aria-label="Clear filter">
              <Icon n="close" size={11} />
            </button>
          ) : null}
        </div>

        <div
          className="ck-stream-logwrap"
          onMouseEnter={() => onHoverChange(true)}
          onMouseLeave={() => onHoverChange(false)}
        >
          <div className="ck-stream-log" role="log" aria-label="Live ledger event stream">
            {shown.length === 0 ? (
              <p className="ck-pin-empty">{q ? 'No events match the filter.' : 'Waiting for the ledger…'}</p>
            ) : (
              shown.map((r, i) => {
                const pinnedRow = isPinned(r.ev.event_id)
                return (
                  <div
                    key={r.key}
                    className={`ck-stream-row${pinnedRow ? ' is-pinned' : ''}`}
                    style={{ opacity: i < 5 ? 1 : Math.max(0.4, 1 - (i - 4) * 0.12) }}
                  >
                    <span className="ck-stream-time ck-mono">{fmtTime(r.ev.recorded_at)}</span>
                    <span className={`ck-stream-type ck-mono ck-stream-type--${eventTone(r.ev)}`}>
                      <Led tone={eventTone(r.ev)} size={6} pulse={false} />
                      {r.ev.event_type}
                    </span>
                    <span className="ck-stream-sum">{r.ev.summary}</span>
                    <button
                      type="button"
                      className={`ck-pinbtn${pinnedRow ? ' is-on' : ''}`}
                      onClick={() => onPinToggle(r.ev)}
                      aria-pressed={pinnedRow}
                      aria-label={pinnedRow ? `Unpin event ${r.ev.event_type}` : `Pin event ${r.ev.event_type}`}
                      title={pinnedRow ? 'Unpin' : 'Pin'}
                    >
                      <Icon n="pin" size={12} />
                    </button>
                  </div>
                )
              })
            )}
          </div>
        </div>
        <p className="ck-stream-foot ck-mono">
          replay · {rows.length} appended · cycle 2.2s · ledger is truth
        </p>
      </section>
    </div>
  )
}
