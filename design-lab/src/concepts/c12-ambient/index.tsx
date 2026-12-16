// ─────────────────────────────────────────────────────────────────────────────
// Concept 12 · Ambient Agent — Periphery Works
//
// Calm computing for agent authority. The interface is a room, not a
// dashboard: a paused clock, a breathing presence orb, one sentence of
// state — then dim periphery tiles that brighten as you approach, and a
// single loud element, the amber attention queue. The design argues: a
// trustworthy agent is mostly boring, and the interface should be honest
// about that.
//
// Rooms: the Room (overview) · the Wall (executions) · the Shelf (evidence)
//        the Bench (recovery) · the House Rules (authority)
// ─────────────────────────────────────────────────────────────────────────────

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import '@fontsource/figtree/300.css'
import '@fontsource/figtree/400.css'
import '@fontsource/figtree/500.css'
import '@fontsource/figtree/600.css'
import '@fontsource/spline-sans-mono/400.css'
import '@fontsource/spline-sans-mono/500.css'

import './tokens.css'
import './styles.css'

import { DESIGN_LAB, PRODUCT, RUNS, primaryRun } from '../../data/scenario'
import { AmCtx, HashDialog, NOW_ISO, fmtClock, type HashState, type RoomId } from './ui'
import { RoomOverview } from './room-overview'
import { RoomWall } from './room-wall'
import { RoomShelf } from './room-shelf'
import { RoomBench } from './room-bench'
import type { BenchChoice } from './room-bench'
import { RoomRules } from './room-rules'

const ROOMS: { id: RoomId; label: string }[] = [
  { id: 'room', label: 'the room' },
  { id: 'wall', label: 'the wall' },
  { id: 'shelf', label: 'the shelf' },
  { id: 'bench', label: 'the bench' },
  { id: 'rules', label: 'house rules' },
]

export default function Concept() {
  const [room, setRoom] = useState<RoomId>('room')
  const [runId, setRunId] = useState<string>(primaryRun.id)
  const [hashState, setHashState] = useState<HashState | null>(null)
  const [live, setLive] = useState('')
  const [decision, setDecision] = useState<{ choice: BenchChoice; at: string } | null>(null)
  const mainRef = useRef<HTMLElement>(null)

  const announce = useCallback((msg: string) => setLive(msg), [])
  const inspectHash = useCallback((hash: string, label: string) => {
    setHashState({ hash, label })
  }, [])

  const goRoom = useCallback((next: RoomId) => setRoom(next), [])

  const openRun = useCallback(
    (id: string, target?: RoomId) => {
      setRunId(id)
      if (target) setRoom(target)
      const label = ROOMS.find((r) => r.id === (target ?? room))?.label ?? 'the room'
      announce(`${id} — opened in ${label}`)
    },
    [announce, room],
  )

  const selectRun = useCallback(
    (id: string) => {
      setRunId(id)
      announce(`${id} selected on the wall`)
    },
    [announce],
  )

  const decideBench = useCallback((choice: BenchChoice) => {
    setDecision({ choice, at: NOW_ISO })
  }, [])

  const clearBench = useCallback(() => {
    setDecision(null)
  }, [])

  const sys = useMemo(
    () => ({ announce, inspectHash, openRun, goRoom }),
    [announce, inspectHash, openRun, goRoom],
  )

  // Keep keyboard visitors oriented when the room changes.
  useEffect(() => {
    mainRef.current?.focus({ preventScroll: true })
  }, [room])

  return (
    <div className="am-root">
      <AmCtx.Provider value={sys}>
        <div className="am-page">
          <div className="am-toprow">
            <a className="am-back" href="/design-lab">
              ← Design Lab
            </a>
            <p className="am-mark">
              PAA · concept 12 · ambient agent
            </p>
          </div>

          {/* ── The room switcher — quiet, small caps ────────────────────── */}
          <nav className="am-rooms" aria-label="Rooms">
            <ul className="am-rooms-list">
              {ROOMS.map((r) => {
                const active = room === r.id
                return (
                  <li key={r.id}>
                    <button
                      type="button"
                      className={`am-roombtn${active ? ' is-active' : ''}`}
                      aria-current={active ? 'page' : undefined}
                      onClick={() => setRoom(r.id)}
                    >
                      {r.label}
                    </button>
                  </li>
                )
              })}
            </ul>
          </nav>

          {/* ── Room content ─────────────────────────────────────────────── */}
          <main ref={mainRef} tabIndex={-1} className="am-main" aria-label="Room content">
            {room === 'room' && <RoomOverview />}
            {room === 'wall' && <RoomWall runId={runId} onSelect={selectRun} />}
            {room === 'shelf' && <RoomShelf />}
            {room === 'bench' && (
              <RoomBench decision={decision} onDecide={decideBench} onClear={clearBench} />
            )}
            {room === 'rules' && <RoomRules />}
          </main>

          {/* ── Footer — on every room ───────────────────────────────────── */}
          <footer className="am-foot">
            <p className="am-foot-line">
              Design concept 12 · Ambient Agent — mock data, no runtime connected
            </p>
            <p className="am-foot-soft">
              {PRODUCT.name} {PRODUCT.version} · {DESIGN_LAB.note} · {RUNS.length} runs ·{' '}
              paused clock {fmtClock(NOW_ISO)} UTC
            </p>
          </footer>
        </div>

        {/* Polite announcements: decisions, selections, rooms */}
        <p className="am-sr" aria-live="polite">
          {live}
        </p>

        {hashState && <HashDialog state={hashState} onClose={() => setHashState(null)} />}
      </AmCtx.Provider>
    </div>
  )
}

// ── Preview tile — a miniature room for the gallery ─────────────────────────
// Pure CSS/HTML, non-interactive, no text below 10px. A paused clock, a
// breathing orb, dim tiles in the periphery, and the one amber strip.

export function PreviewTile() {
  return (
    <div className="am-preview" aria-hidden="true">
      <div className="am-pv-top">
        <span className="am-pv-brand">PAA · ambient agent</span>
        <span className="am-pv-meta">concept 12</span>
      </div>

      <div className="am-pv-clockrow">
        <div className="am-pv-dial">
          <span className="am-pv-dial-hand am-pv-dial-hand--h" />
          <span className="am-pv-dial-hand" />
          <span className="am-pv-dial-pin" />
        </div>
        <div className="am-pv-timebox">
          <span className="am-pv-time">16:26</span>
          <span className="am-pv-date">2026-12-13 · UTC</span>
          <span className="am-pv-honest">paused clock · seeded scenario</span>
        </div>
        <div className="am-pv-presence">
          <span className="am-pv-orbwrap">
            <span className="am-pv-orb-halo" />
            <span className="am-pv-orb" />
          </span>
          <span className="am-pv-word">awaiting you</span>
        </div>
      </div>

      <div className="am-pv-tiles">
        <span className="am-pv-tile" />
        <span className="am-pv-tile" />
        <span className="am-pv-tile" />
        <span className="am-pv-tile" />
      </div>

      <div className="am-pv-queue">
        <span className="am-pv-q-label">needs a human — 3 of 4</span>
        <span className="am-pv-q-line" />
        <span className="am-pv-q-line am-pv-q-line--dim" />
      </div>

      <div className="am-pv-rooms">room · wall · shelf · bench · rules</div>
    </div>
  )
}
