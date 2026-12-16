// ─────────────────────────────────────────────────────────────────────────────
// Concept 18 · Agent Metropolis — root
// The runtime as a city you survey. District navigation is transit signage;
// the footer is honest on every district. Runs are buildings, policy is
// zoning, evidence is the Records Hall.
//
// Districts: D1 The Map · D2 Automation Quarter · D3 Records Hall
//            · D4 Repair Works · D5 Permit Desk
// ─────────────────────────────────────────────────────────────────────────────

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import '@fontsource/chakra-petch/400.css'
import '@fontsource/chakra-petch/500.css'
import '@fontsource/chakra-petch/600.css'
import '@fontsource/chakra-petch/700.css'
import '@fontsource/martian-mono/400.css'
import '@fontsource/martian-mono/500.css'

import './tokens.css'
import './styles.css'

import { DESIGN_LAB, PRODUCT, RUNS, TRUST_NOTES, primaryRun } from '../../data/scenario'
import {
  DigestDialog,
  MtCtx,
  NoticeDialog,
  PermitDrawer,
  type DigestState,
  type DistrictId,
  type PermitState,
} from './ui'
import { MapChapter } from './chapter-map'
import { QuarterChapter } from './chapter-quarter'
import { RecordsChapter } from './chapter-records'
import { RepairChapter } from './chapter-repair'
import { PermitChapter } from './chapter-permit'

const DISTRICTS: { id: DistrictId; code: string; label: string; hint: string }[] = [
  { id: 'map', code: 'M', label: 'The Map', hint: 'overview' },
  { id: 'quarter', code: 'Q', label: 'Automation Quarter', hint: 'executions' },
  { id: 'records', code: 'R', label: 'Records Hall', hint: 'evidence' },
  { id: 'repair', code: 'W', label: 'Repair Works', hint: 'recovery' },
  { id: 'permit', code: 'P', label: 'Permit Desk', hint: 'authority' },
]

export default function Concept() {
  const [district, setDistrict] = useState<DistrictId>('map')
  const [runId, setRunId] = useState<string>(primaryRun.id)
  const [permit, setPermit] = useState<PermitState | null>(null)
  const [digest, setDigest] = useState<DigestState | null>(null)
  const [notice, setNotice] = useState(false)
  const [live, setLive] = useState('')
  const mainRef = useRef<HTMLElement>(null)

  const announce = useCallback((msg: string) => setLive(msg), [])
  const inspectHash = useCallback((hash: string, label: string) => setDigest({ hash, label }), [])
  const openPermit = useCallback((id: string, eventId?: string) => setPermit({ runId: id, eventId }), [])
  const openRun = useCallback((id: string, d?: DistrictId) => {
    setRunId(id)
    if (d) setDistrict(d)
  }, [])
  const openNotice = useCallback(() => setNotice(true), [])

  const sys = useMemo(
    () => ({ announce, inspectHash, openPermit, openRun, openNotice }),
    [announce, inspectHash, openPermit, openRun, openNotice],
  )

  useEffect(() => {
    mainRef.current?.focus({ preventScroll: true })
  }, [district])

  return (
    <div className="mt-root">
      <MtCtx.Provider value={sys}>
        <div className="mt-page">
          <a className="mt-back" href="/design-lab">
            ← Design Lab
          </a>

          {/* ── Masthead ─────────────────────────────────────────────── */}
          <header className="mt-mast">
            <div className="mt-mast-row">
              <div className="mt-wordmark">
                <p className="mt-wordmark-name">AGENT METROPOLIS</p>
                <p className="mt-wordmark-sub">a city you survey — runs are buildings, policy is zoning</p>
              </div>
              <ul className="mt-mast-meta">
                <li>
                  <span className="mt-meta-k">Runtime</span>
                  <span className="mt-mono">
                    {PRODUCT.name} {PRODUCT.version}
                  </span>
                </li>
                <li>
                  <span className="mt-meta-k">Studio</span>
                  Bureau of Blocks
                </li>
                <li>
                  <span className="mt-meta-k">Concept</span>
                  <span className="mt-mono">18</span>
                </li>
              </ul>
            </div>

            {/* district nav — transit signage */}
            <nav className="mt-nav" aria-label="Districts">
              <div className="mt-nav-scroll">
                <div className="mt-nav-line" aria-hidden="true" />
                <ul className="mt-nav-list">
                  {DISTRICTS.map((d) => {
                    const active = district === d.id
                    return (
                      <li key={d.id} className="mt-nav-item">
                        <button
                          type="button"
                          className={`mt-nav-btn${active ? ' is-active' : ''}`}
                          aria-current={active ? 'page' : undefined}
                          onClick={() => setDistrict(d.id)}
                        >
                          <span className="mt-nav-dot" aria-hidden="true" />
                          <span className="mt-nav-plate">
                            <span className="mt-nav-code mt-mono">{d.code}</span>
                            <span className="mt-nav-label">{d.label}</span>
                            <span className="mt-nav-hint">{d.hint}</span>
                          </span>
                        </button>
                      </li>
                    )
                  })}
                </ul>
              </div>
            </nav>
          </header>

          {/* ── District content ─────────────────────────────────────── */}
          <main ref={mainRef} tabIndex={-1} className="mt-main" aria-label="District content">
            {district === 'map' && <MapChapter />}
            {district === 'quarter' && <QuarterChapter runId={runId} />}
            {district === 'records' && <RecordsChapter runId={runId} />}
            {district === 'repair' && <RepairChapter />}
            {district === 'permit' && <PermitChapter />}
          </main>

          {/* ── Footer — on every district ───────────────────────────── */}
          <footer className="mt-foot">
            <p className="mt-foot-line">
              Design concept 18 · Agent Metropolis — mock data, no runtime connected
            </p>
            <p className="mt-foot-meta mt-mono">
              {PRODUCT.name} {PRODUCT.version} · {DESIGN_LAB.note} · {RUNS.length} runs · {TRUST_NOTES.length} trust
              notes
            </p>
          </footer>
        </div>

        {/* polite announcements: decisions, zoom, filters, copies */}
        <p className="mt-sr" aria-live="polite">
          {live}
        </p>

        <PermitDrawer state={permit} onClose={() => setPermit(null)} />
        <DigestDialog state={digest} onClose={() => setDigest(null)} />
        {notice && <NoticeDialog onClose={() => setNotice(false)} />}
      </MtCtx.Provider>
    </div>
  )
}

// ── Preview tile — a miniature of the map for the gallery ───────────────────
// Pure markup, non-interactive, no text below 10px.

export function PreviewTile() {
  return (
    <div className="mt-tile" aria-hidden="true">
      <div className="mt-tile-head">
        <span className="mt-tile-brand">AGENT METROPOLIS</span>
        <span className="mt-tile-meta mt-mono">PAA 4.2.0</span>
      </div>

      <div className="mt-tile-map">
        <svg viewBox="0 0 320 168" className="mt-tile-svg">
          {/* ground */}
          <polygon points="160,10 305,90 160,168 15,90" className="mt-tile-ground" />
          {/* tram circuit */}
          <polygon points="160,22 290,95 160,150 32,95" className="mt-tile-tram" />
          {[0, 1, 2, 3, 4].map((i) => (
            <circle key={i} cx={160 + 128 * Math.cos((i * 2 * Math.PI) / 5 + 0.6)} cy={95 + 55 * Math.sin((i * 2 * Math.PI) / 5 + 0.6)} r={3} className="mt-tile-stop" />
          ))}
          {/* civic tower (verified) */}
          <polygon points="60,88 92,70 92,102 60,120" className="mt-tile-face-l" />
          <polygon points="92,70 124,88 124,120 92,102" className="mt-tile-face-r" />
          <polygon points="60,88 92,70 124,88 92,106" className="mt-tile-face-t" />
          <rect x={70} y={92} width={5} height={5} className="mt-tile-win" />
          <rect x={80} y={86} width={5} height={5} className="mt-tile-win is-lit" />
          <rect x={90} y={92} width={5} height={5} className="mt-tile-win is-lit" />
          <rect x={100} y={98} width={5} height={5} className="mt-tile-win is-lit" />
          {/* half-built block with scaffolding */}
          <polygon points="150,102 170,91 170,112 150,123" className="mt-tile-face-l" />
          <polygon points="170,91 190,102 190,123 170,112" className="mt-tile-face-r" />
          <line x1={170} y1={78} x2={170} y2={91} className="mt-tile-scaffold" />
          <line x1={178} y1={74} x2={178} y2={97} className="mt-tile-scaffold" />
          <line x1={186} y1={78} x2={186} y2={108} className="mt-tile-scaffold" />
          {/* fogged block */}
          <polygon points="212,108 228,99 228,114 212,123" className="mt-tile-face-l" />
          <polygon points="228,99 244,108 244,123 228,114" className="mt-tile-face-r" />
          <ellipse cx={228} cy={106} rx={26} ry={12} className="mt-tile-fog" />
          {/* excavator lot */}
          <polygon points="118,116 130,110 130,118 118,124" className="mt-tile-face-r" />
          <circle cx={124} cy={117} r={2.6} className="mt-tile-beacon" />
          {/* fence dashes */}
          <polygon points="52,82 132,58 138,96 58,126" className="mt-tile-fence" />
        </svg>
      </div>

      <div className="mt-tile-foot">
        <span className="mt-tile-run mt-mono">run-7f3a2c</span>
        <span className="mt-tile-chip">VERIFIED</span>
        <span className="mt-tile-note">tram = ledger order</span>
      </div>
    </div>
  )
}
