// ─────────────────────────────────────────────────────────────────────────────
// Concept 19 · Liquid States — Mercury Studio
//
// Evidence has states, and states should flow. A liquid-chrome interface where
// runs are blobs of mercury that merge, settle and harden — physics as
// hierarchy. Areas: The Pool · The Stream · The Assay · The Settle · The Vessel.
// ─────────────────────────────────────────────────────────────────────────────

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import '@fontsource/sora/300.css'
import '@fontsource/sora/400.css'
import '@fontsource/sora/600.css'
import '@fontsource/sora/700.css'
import '@fontsource/space-mono/400.css'
import '@fontsource/space-mono/700.css'

import './tokens.css'
import './styles.css'

import { DESIGN_LAB, PRODUCT, RUNS, primaryRun } from '../../data/scenario'
import {
  DROPLET_PATH,
  DigestDialog,
  LqCtx,
  blobPath,
  shardPoints,
  type AreaId,
  type DigestDialogState,
} from './ui'
import { PoolChapter } from './chapter-pool'
import { StreamChapter } from './chapter-stream'
import { AssayChapter } from './chapter-assay'
import { SettleChapter } from './chapter-settle'
import { VesselChapter } from './chapter-vessel'

const AREAS: { id: AreaId; num: string; label: string; glyph: string }[] = [
  { id: 'pool', num: '01', label: 'THE POOL', glyph: 'disc' },
  { id: 'stream', num: '02', label: 'THE STREAM', glyph: 'beads' },
  { id: 'assay', num: '03', label: 'THE ASSAY', glyph: 'cuvette' },
  { id: 'settle', num: '04', label: 'THE SETTLE', glyph: 'strata' },
  { id: 'vessel', num: '05', label: 'THE VESSEL', glyph: 'vessel' },
]

export default function Concept() {
  const [area, setArea] = useState<AreaId>('pool')
  const [runId, setRunId] = useState<string>(primaryRun.id)
  const [digest, setDigest] = useState<DigestDialogState | null>(null)
  const [live, setLive] = useState('')
  const mainRef = useRef<HTMLElement>(null)

  const announce = useCallback((msg: string) => setLive(msg), [])
  const inspectDigest = useCallback((hash: string, label: string) => {
    setDigest({ hash, label })
  }, [])
  const openRun = useCallback((id: string, target?: AreaId) => {
    setRunId(id)
    if (target) setArea(target)
  }, [])

  const sys = useMemo(
    () => ({ announce, inspectDigest, openRun, selectedRunId: runId }),
    [announce, inspectDigest, openRun, runId],
  )

  // Keep keyboard users oriented when the area changes.
  useEffect(() => {
    mainRef.current?.focus({ preventScroll: true })
  }, [area])

  return (
    <div className="lq-root">
      <LqCtx.Provider value={sys}>
        <div className="lq-page">
          <a className="lq-back" href="/design-lab">
            ← Design Lab
          </a>

          {/* ── Masthead — quiet, the material speaks ─────────────────── */}
          <header className="lq-masthead">
            <div className="lq-mast-top">
              <div className="lq-wordmark">
                <p className="lq-wordmark-name">PAA</p>
                <p className="lq-wordmark-full">{PRODUCT.full}</p>
              </div>
              <div className="lq-mast-meta">
                <p className="lq-mast-tagline">“{PRODUCT.tagline}”</p>
                <p className="lq-mast-run lq-mono">
                  concept 19 · Liquid States · lens {runId}
                </p>
              </div>
            </div>

            {/* the material-state selector — quiet nav */}
            <nav className="lq-nav" aria-label="Areas">
              <ul className="lq-nav-list">
                {AREAS.map((a) => {
                  const active = area === a.id
                  return (
                    <li key={a.id}>
                      <button
                        type="button"
                        className={`lq-navbtn${active ? ' is-active' : ''}`}
                        aria-current={active ? 'page' : undefined}
                        onClick={() => setArea(a.id)}
                      >
                        <span className={`lq-navglyph lq-navglyph--${a.glyph}`} aria-hidden="true">
                          <i />
                          <i />
                          <i />
                        </span>
                        <span className="lq-navtext">
                          <span className="lq-navnum">{a.num}</span>
                          {a.label}
                        </span>
                      </button>
                    </li>
                  )
                })}
              </ul>
            </nav>
          </header>

          {/* ── Area content ──────────────────────────────────────────── */}
          <main ref={mainRef} tabIndex={-1} className="lq-main" aria-label="Area content">
            {area === 'pool' && <PoolChapter />}
            {area === 'stream' && <StreamChapter />}
            {area === 'assay' && <AssayChapter />}
            {area === 'settle' && <SettleChapter />}
            {area === 'vessel' && <VesselChapter />}
          </main>

          {/* ── Footer — persistent on every area ─────────────────────── */}
          <footer className="lq-foot">
            <p className="lq-mono">
              Design concept 19 — mock data, no runtime connected
            </p>
            <p>
              PAA {PRODUCT.version} · {DESIGN_LAB.note} · {RUNS.length} runs in the pool
            </p>
          </footer>
        </div>

        {/* polite announcements: decisions, inspections, filters */}
        <p className="lq-sr" aria-live="polite">
          {live}
        </p>

        <DigestDialog state={digest} onClose={() => setDigest(null)} />
      </LqCtx.Provider>
    </div>
  )
}

// ── Preview tile — a miniature pool, pure HTML/CSS/SVG, non-interactive ─────

export function PreviewTile() {
  return (
    <div className="lq-tile" aria-hidden="true">
      <div className="lq-tile-top">
        <span className="lq-tile-brand">PAA · LIQUID STATES</span>
        <span className="lq-tile-num">19</span>
      </div>

      <div className="lq-tile-pool">
        <svg className="lq-tile-svg" viewBox="0 0 320 120">
          <defs>
            <filter id="lq-tile-goo" x="-30%" y="-30%" width="160%" height="160%">
              <feGaussianBlur in="SourceGraphic" stdDeviation="4" result="b" />
              <feColorMatrix
                in="b"
                type="matrix"
                mode="matrix"
                values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 22 -11"
                result="g"
              />
              <feComposite in="SourceGraphic" in2="g" operator="atop" />
            </filter>
            <radialGradient id="lq-tile-merc" cx="38%" cy="30%" r="85%">
              <stop offset="0%" stopColor="#f4f8fb" />
              <stop offset="45%" stopColor="#c9d3dc" />
              <stop offset="100%" stopColor="#8b99a7" />
            </radialGradient>
            <radialGradient id="lq-tile-copper" cx="38%" cy="30%" r="85%">
              <stop offset="0%" stopColor="#f4c9a8" />
              <stop offset="48%" stopColor="#e08d5a" />
              <stop offset="100%" stopColor="#a95f34" />
            </radialGradient>
          </defs>
          <g filter="url(#lq-tile-goo)">
            <ellipse cx={120} cy={86} rx={96} ry={16} fill="url(#lq-tile-merc)" opacity={0.55} />
            <path d={blobPath('tile-disc', 26, { points: 10, jitter: 0.05 })} transform="translate(56,66)" fill="url(#lq-tile-merc)" />
            <path d={blobPath('tile-strata', 17, { points: 9, jitter: 0.06 })} transform="translate(126,74)" fill="url(#lq-tile-merc)" />
            <path d={blobPath('tile-notch', 21, { points: 9, jitter: 0.11, dent: 0.62, dentAt: 1 })} transform="translate(192,70)" fill="url(#lq-tile-merc)" />
            <path d={DROPLET_PATH} transform="translate(258,38) scale(0.5)" fill="url(#lq-tile-copper)" />
          </g>
          <ellipse cx={258} cy={92} rx={17} ry={3} fill="#0d1013" opacity={0.8} />
          <circle cx={56} cy={66} r={31} fill="none" stroke="#f4f8fb" strokeWidth={1.4} opacity={0.8} />
          <polygon points={shardPoints('tile-shard', 20, 7)} transform="translate(258,86)" fill="#a9b6c2" />
        </svg>

        <div className="lq-tile-plate lq-tile-plate--a">
          <span className="lq-mono">run-7f3a2c</span>
          <span>SETTLED · verified</span>
        </div>
        <div className="lq-tile-plate lq-tile-plate--b">
          <span className="lq-mono">run-5b6f30</span>
          <span className="lq-tile-copper">SUSPENDED · unknown</span>
        </div>
        <div className="lq-tile-plate lq-tile-plate--c">
          <span className="lq-mono">run-91bd0e</span>
          <span>HARDENED · denied</span>
        </div>
      </div>

      <div className="lq-tile-areas">
        <span>POOL</span>
        <span>STREAM</span>
        <span>ASSAY</span>
        <span>SETTLE</span>
        <span>VESSEL</span>
      </div>
    </div>
  )
}
