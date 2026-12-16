// ─────────────────────────────────────────────────────────────────────────────
// Concept 15 · Starship Bridge — Bridge Station K-7
// A diegetic sci-fi bridge for the evidence runtime. Five stations around one
// situation table: Helm (executions), Tactical (policy), Science (evidence),
// Engineering (recovery), Ops (authority). Targeting a run retargets every
// station — selection is navigation.
//
// Stations: 01 HELM · 02 TACTICAL · 03 SCIENCE · 04 ENGINEERING · 05 OPS
// ─────────────────────────────────────────────────────────────────────────────

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import '@fontsource/rajdhani/400.css'
import '@fontsource/rajdhani/500.css'
import '@fontsource/rajdhani/600.css'
import '@fontsource/rajdhani/700.css'
import '@fontsource/share-tech-mono/400.css'

import './tokens.css'
import './styles.css'

import { DESIGN_LAB, PRODUCT, RUNS, getRun } from '../../data/scenario'
import { BridgeCtx, HashDialog, type HashDialogState, type StationId } from './ui'
import {
  SituationTable,
  defaultNode,
  nodesOf,
  type NodeId,
} from './orbit-map'
import { HelmStation } from './chapter-helm'
import { TacticalStation } from './chapter-tactical'
import { ScienceStation } from './chapter-science'
import { EngineeringStation } from './chapter-engineering'
import { OpsStation } from './chapter-ops'
import { fmtClock, fmtDur, isAmberRun, maxRiskOf, stardateOf, useReducedMotion } from './ui'

const STATIONS: { id: StationId; num: string; label: string }[] = [
  { id: 'helm', num: '01', label: 'Helm' },
  { id: 'tactical', num: '02', label: 'Tactical' },
  { id: 'science', num: '03', label: 'Science' },
  { id: 'engineering', num: '04', label: 'Engineering' },
  { id: 'ops', num: '05', label: 'Ops' },
]

export default function Concept() {
  const [station, setStation] = useState<StationId>('helm')
  const [runId, setRunId] = useState<string>(RUNS[0].id)
  const [node, setNode] = useState<NodeId>(defaultNode(RUNS[0]))
  const [hashState, setHashState] = useState<HashDialogState | null>(null)
  const [live, setLive] = useState('')
  const mainRef = useRef<HTMLElement>(null)

  const run = getRun(runId) ?? RUNS[0]

  const announce = useCallback((msg: string) => setLive(msg), [])
  const inspectHash = useCallback((hash: string, label: string) => {
    setHashState({ hash, label })
  }, [])
  const targetRun = useCallback(
    (id: string) => {
      const next = getRun(id)
      setRunId(id)
      if (next) {
        setNode(defaultNode(next))
        announce(`Targeting ${id} — ${next.label}. All stations retargeted.`)
      }
    },
    [announce],
  )

  const sys = useMemo(
    () => ({ announce, inspectHash, targetRun, runId, station }),
    [announce, inspectHash, targetRun, runId, station],
  )

  // Keep keyboard users oriented when the station changes.
  useEffect(() => {
    mainRef.current?.focus({ preventScroll: true })
  }, [station])

  // A node selected on one run may not exist on the next — fall back honestly.
  const activeNode: NodeId = nodesOf(run).includes(node) ? node : defaultNode(run)

  const stationProps = { run }

  return (
    <div className="hb-root">
      <BridgeCtx.Provider value={sys}>
        <div className="hb-bridge">
          {/* ── Station bar ─────────────────────────────────────────── */}
          <header className="hb-topbar">
            <div className="hb-topbar-left">
              <a className="hb-back" href="/design-lab">
                ← Design Lab
              </a>
              <div className="hb-ship">
                <p className="hb-ship-name">PAA · Bridge Station K-7</p>
                <p className="hb-ship-sub">{PRODUCT.full} — “{PRODUCT.tagline}”</p>
              </div>
            </div>

            <nav className="hb-stations" aria-label="Bridge stations">
              <div className="hb-stations-scroll">
                {STATIONS.map((s) => {
                  const active = station === s.id
                  return (
                    <button
                      key={s.id}
                      type="button"
                      className={`hb-tab${active ? ' is-active' : ''}`}
                      aria-current={active ? 'page' : undefined}
                      onClick={() => {
                        setStation(s.id)
                        announce(`${s.label} station online`)
                      }}
                    >
                      <span className="hb-tab-num">{s.num}</span>
                      {s.label}
                    </button>
                  )
                })}
              </div>
            </nav>

            <div className="hb-corner">
              <div className="hb-clock">
                <p className="hb-clock-sd">STARDATE {stardateOf(run.started_at)}</p>
                <p className="hb-clock-t">
                  T+{fmtDur(run.duration_ms)} · {fmtClock(run.started_at)}
                </p>
              </div>
              <RadarWidget currentId={runId} onTarget={targetRun} />
            </div>
          </header>

          {/* ── Run selector — selection is navigation ──────────────── */}
          <div className="hb-runbar" role="group" aria-label="Target lock — run selector">
            <p className="hb-runbar-label">Target lock</p>
            <div className="hb-reticles">
              {RUNS.map((r) => {
                const current = r.id === runId
                const amber = isAmberRun(r)
                return (
                  <button
                    key={r.id}
                    type="button"
                    className={`hb-reticle${current ? ' is-current' : ''}${amber ? ' hb-reticle--amber' : ''}`}
                    aria-pressed={current}
                    onClick={() => targetRun(r.id)}
                  >
                    <span className="hb-reticle-edge">
                      <span className="hb-reticle-in">
                        <span className="hb-reticle-id">{r.id}</span>
                        <span className="hb-reticle-meta">
                          <i
                            className={`hb-pip${amber ? ' hb-pip--amber' : current ? '' : ' hb-pip--dim'}`}
                            aria-hidden="true"
                          />
                          {r.status}
                        </span>
                      </span>
                    </span>
                  </button>
                )
              })}
            </div>
            <p className="hb-runbar-goal">
              <b>{run.label}</b>
              <span className="hb-runbar-goal-id">
                {run.id} · {run.task.goal}
              </span>
            </p>
          </div>

          {/* ── Deck — situation table + active station ─────────────── */}
          <main
            ref={mainRef}
            tabIndex={-1}
            className={`hb-deck ${station === 'helm' ? 'hb-deck--full' : 'hb-deck--mini'}`}
            aria-label="Bridge deck"
          >
            <div className="hb-col-table">
              <SituationTable
                run={run}
                mini={station !== 'helm'}
                selected={activeNode}
                onSelect={setNode}
              />
            </div>

            <div className="hb-col-station">
              {station === 'helm' && <HelmStation {...stationProps} />}
              {station === 'tactical' && <TacticalStation {...stationProps} />}
              {station === 'science' && <ScienceStation {...stationProps} />}
              {station === 'engineering' && <EngineeringStation {...stationProps} />}
              {station === 'ops' && <OpsStation {...stationProps} />}
            </div>
          </main>

          {/* ── Subspace ticker ─────────────────────────────────────── */}
          <SubspaceTicker runId={runId} />

          {/* ── Footer — on every station ───────────────────────────── */}
          <footer className="hb-foot">
            <p>
              Design concept 15 — mock data, no runtime connected
            </p>
            <p>
              <span className="hb-foot-mark">PAA {PRODUCT.version}</span> · Starship Bridge
              · Bridge Station K-7 · {DESIGN_LAB.note}
            </p>
          </footer>
        </div>

        {/* Polite announcements: targeting, decisions, filters, copies */}
        <p className="hb-sr" aria-live="polite">
          {live}
        </p>

        <HashDialog state={hashState} onClose={() => setHashState(null)} />
      </BridgeCtx.Provider>
    </div>
  )
}

// ── Radar sweep — all five runs as blips, by duration and risk ──────────────

function RadarWidget({
  currentId,
  onTarget,
}: {
  currentId: string
  onTarget: (id: string) => void
}) {
  const durations = RUNS.map((r) => r.duration_ms)
  const risks = RUNS.map((r) => maxRiskOf(r))
  const dMin = Math.log(Math.min(...durations))
  const dMax = Math.log(Math.max(...durations))
  const rMin = Math.min(...risks)
  const rMax = Math.max(...risks)

  return (
    <div className="hb-radar">
      <div
        className="hb-radar-scope"
        role="group"
        aria-label="Radar — all five runs plotted by duration (horizontal) and risk (vertical)"
      >
        <div className="hb-radar-rings" aria-hidden="true" />
        <div className="hb-radar-cross" aria-hidden="true" />
        <div className="hb-radar-sweep" aria-hidden="true" />
        {RUNS.map((r, i) => {
          const nd = (Math.log(r.duration_ms) - dMin) / (dMax - dMin || 1)
          const nr = (maxRiskOf(r) - rMin) / (rMax - rMin || 1)
          const left = 14 + 72 * nd
          const top = 72 - 54 * nr
          const amber = isAmberRun(r)
          return (
            <button
              key={r.id}
              type="button"
              className={`hb-radar-blip${amber ? ' hb-radar-blip--amber' : ''}${
                r.id === currentId ? ' hb-radar-blip--current' : ''
              }`}
              style={{ left: `${left}%`, top: `${top}%` }}
              onClick={() => onTarget(r.id)}
              title={`Target ${r.id} — ${r.status}, ${fmtDur(r.duration_ms)}, risk ${maxRiskOf(r).toFixed(2)}`}
              aria-label={`Target ${r.id} — ${r.status}, duration ${fmtDur(r.duration_ms)}, max risk ${maxRiskOf(r).toFixed(2)}`}
            >
              <span className="hb-sr">
                {r.id} — {r.status}
              </span>
            </button>
          )
        })}
      </div>
      <p className="hb-radar-label">Radar</p>
    </div>
  )
}

// ── Subspace ticker — last events of the targeted run, advancing by state ───

function SubspaceTicker({ runId }: { runId: string }) {
  const reduced = useReducedMotion()
  const [tick, setTick] = useState(0)
  const run = getRun(runId) ?? RUNS[0]
  const evs = run.events.slice(-5)

  useEffect(() => {
    if (reduced) return
    const t = window.setInterval(() => setTick((i) => i + 1), 3000)
    return () => window.clearInterval(t)
  }, [reduced, runId])

  const visible = useMemo(() => {
    if (reduced || evs.length <= 3) return evs.slice(-3)
    const start = tick % evs.length
    const out = []
    for (let i = 0; i < 3; i++) out.push(evs[(start + i) % evs.length])
    return out
  }, [reduced, tick, evs])

  return (
    <div
      className="hb-ticker"
      role="group"
      aria-label={`Subspace feed — last events of ${run.id}${
        reduced ? '' : ', advancing every three seconds'
      }`}
    >
      <p className="hb-ticker-label">Subspace feed</p>
      <ul className="hb-ticker-list">
        {visible.map((e, i) => (
          <li key={`${e.event_id}-${i}`} className="hb-ticker-line">
            <span className="hb-ticker-t">{fmtClock(e.recorded_at)}</span>
            <b>{e.event_type}</b> — {e.summary}
          </li>
        ))}
      </ul>
    </div>
  )
}

// ── Preview tile — a miniature bridge for the gallery card ──────────────────
// Pure HTML/CSS/SVG, non-interactive, no text below 10px.

export function PreviewTile() {
  return (
    <div className="hb-tile" aria-hidden="true">
      <div className="hb-tile-bar">
        <span className="hb-tile-ship">PAA · K-7 Bridge</span>
        <span className="hb-tile-tabs">
          <b>HELM</b> TACTICAL SCI ENG OPS
        </span>
      </div>

      <div className="hb-tile-main">
        <svg className="hb-tile-map" viewBox="0 0 150 132">
          {/* mandate planet */}
          <circle cx="36" cy="76" r="15" fill="#16233c" stroke="#38e1ff" strokeWidth="1.4" />
          <ellipse cx="36" cy="76" rx="15" ry="5" fill="none" stroke="rgba(56,225,255,.35)" strokeWidth="0.8" />
          <ellipse cx="36" cy="76" rx="6" ry="15" fill="none" stroke="rgba(56,225,255,.35)" strokeWidth="0.8" />
          {/* policy gate ring + marker */}
          <circle cx="36" cy="76" r="31" fill="none" stroke="rgba(56,225,255,.55)" strokeWidth="1" strokeDasharray="3 6" />
          <path d="M 57 58 L 61 62 L 57 66 L 53 62 Z" fill="#0e1626" stroke="#38e1ff" strokeWidth="1.2" />
          {/* execution trajectory */}
          <path
            d="M 46 65 L 57 60 C 74 30 100 26 116 40"
            fill="none"
            stroke="#38e1ff"
            strokeWidth="1.6"
            strokeDasharray="4 5"
          />
          {/* retry loop */}
          <circle cx="86" cy="34" r="5" fill="none" stroke="#38e1ff" strokeWidth="1.2" />
          {/* evidence belt */}
          <path d="M 112 26 A 20 34 0 0 1 112 98" fill="none" stroke="rgba(56,225,255,.55)" strokeWidth="1.2" strokeDasharray="5 6" />
          <path d="M 117 32 A 14 28 0 0 1 117 92" fill="none" stroke="rgba(56,225,255,.3)" strokeWidth="0.9" strokeDasharray="1 5" />
          {/* verification beacon */}
          <circle cx="116" cy="40" r="6.5" fill="none" stroke="#38e1ff" strokeWidth="1" opacity="0.6" />
          <circle cx="116" cy="40" r="3" fill="#38e1ff" />
          {/* stars */}
          <circle cx="12" cy="18" r="1" fill="rgba(215,232,242,.35)" />
          <circle cx="70" cy="112" r="1" fill="rgba(215,232,242,.3)" />
          <circle cx="138" cy="112" r="1" fill="rgba(215,232,242,.3)" />
          <circle cx="100" cy="118" r="0.8" fill="rgba(215,232,242,.3)" />
        </svg>

        <div className="hb-tile-reads">
          <span className="hb-tile-mono">TARGET run-7f3a2c · committed</span>
          <span className="hb-tile-mono hb-tile-mono--ion">VERIFIED · 7/7 CHECKS</span>
          <span className="hb-tile-mono">POLICY CLEARED · RISK 0.11</span>
          <span className="hb-tile-mono hb-tile-mono--amber">DEFLECTED · RISK 0.92 — run-91bd0e</span>
          <div className="hb-tile-chiprow">
            <span className="hb-tile-chip">Mediated (T2)</span>
            <span className="hb-tile-chip">Observed (T1)</span>
            <span className="hb-tile-chip hb-tile-chip--amber">Asserted</span>
          </div>
        </div>
      </div>

      <div className="hb-tile-bottom">
        <div className="hb-tile-bargfx">
          <i />
        </div>
        <div className="hb-tile-radar">
          <i />
          <span className="hb-tile-blip" />
          <span className="hb-tile-blip hb-tile-blip--ion" style={{ left: '30%', top: '60%' }} />
        </div>
      </div>
    </div>
  )
}
