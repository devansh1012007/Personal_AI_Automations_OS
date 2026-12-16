// ─────────────────────────────────────────────────────────────────────────────
// Concept 16 · Cultivated Runtime — Greenhouse 9
// Agent work is a garden, not a factory. Runs grow from mandate seeds, evidence
// is the harvest, policy is the trellis. Five beds under one glass roof:
// Greenhouse (overview) · Beds (executions) · Harvest (evidence) ·
// Grafting (recovery) · Trellis (authority).
// ─────────────────────────────────────────────────────────────────────────────

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import '@fontsource/quicksand/400.css'
import '@fontsource/quicksand/500.css'
import '@fontsource/quicksand/600.css'
import '@fontsource/quicksand/700.css'
import '@fontsource/karla/400.css'
import '@fontsource/karla/500.css'
import '@fontsource/karla/700.css'
import '@fontsource/fira-mono/400.css'
import '@fontsource/fira-mono/500.css'

import './tokens.css'
import './styles.css'

import { DESIGN_LAB, PRODUCT, RUNS, TRUST_NOTES, primaryRun } from '../../data/scenario'
import { DigestDialog, GhCtx, PlantBud, PlantFlowering, PlantPruned, type AreaId, type DigestDialogState } from './ui'
import { GreenhouseArea } from './chapter-greenhouse'
import { BedsArea } from './chapter-beds'
import { HarvestArea } from './chapter-harvest'
import { GraftingArea } from './chapter-grafting'
import { TrellisArea } from './chapter-trellis'

const BEDS: { id: AreaId; num: string; label: string; hint: string }[] = [
  { id: 'greenhouse', num: '01', label: 'Greenhouse', hint: 'the whole bench' },
  { id: 'beds', num: '02', label: 'Beds', hint: 'executions' },
  { id: 'harvest', num: '03', label: 'Harvest', hint: 'evidence' },
  { id: 'grafting', num: '04', label: 'Grafting', hint: 'recovery' },
  { id: 'trellis', num: '05', label: 'Trellis', hint: 'authority' },
]

export default function Concept() {
  const [area, setArea] = useState<AreaId>('greenhouse')
  const [runId, setRunId] = useState<string>(primaryRun.id)
  const [digestState, setDigestState] = useState<DigestDialogState | null>(null)
  const [live, setLive] = useState('')
  const mainRef = useRef<HTMLElement>(null)

  const announce = useCallback((msg: string) => setLive(msg), [])
  const inspectDigest = useCallback((hash: string, label: string) => {
    setDigestState({ hash, label })
  }, [])
  const openRun = useCallback((id: string, target?: AreaId) => {
    setRunId(id)
    if (target) setArea(target)
  }, [])

  const sys = useMemo(
    () => ({ announce, inspectDigest, openRun }),
    [announce, inspectDigest, openRun],
  )

  // keep keyboard gardeners oriented when the bed changes
  useEffect(() => {
    mainRef.current?.focus({ preventScroll: true })
  }, [area])

  return (
    <div className="gh-root">
      <GhCtx.Provider value={sys}>
        <div className="gh-page">
          <a className="gh-back" href="/design-lab">
            ← Design Lab
          </a>

          {/* ── The shed header ─────────────────────────────────────── */}
          <header className="gh-head">
            <div className="gh-brand">
              <div className="gh-brand-row">
                <svg viewBox="0 0 28 28" width="26" height="26" aria-hidden="true" focusable="false">
                  <path d="M14,25 C13,18 15,12 14,6" fill="none" stroke="var(--gh-sprout-deep)" strokeWidth="2.4" strokeLinecap="round" />
                  <path d="M14,17 C9,14 5,15 3,19 C8,21 12,20 14,17 Z" fill="var(--gh-leaf)" stroke="var(--gh-leaf-deep)" strokeWidth="1.4" />
                  <path d="M14,11 C19,8 23,9 25,13 C20,15 16,14 14,11 Z" fill="var(--gh-leaf)" stroke="var(--gh-leaf-deep)" strokeWidth="1.4" />
                  <circle cx="14" cy="4.6" r="2.6" fill="var(--gh-clay)" stroke="var(--gh-clay-deep)" strokeWidth="1.2" />
                </svg>
                <p className="gh-brand-name" style={{ marginLeft: 'var(--gh-s2)' }}>
                  Cultivated Runtime
                </p>
              </div>
              <p className="gh-brand-sub">
                {PRODUCT.name} — {PRODUCT.full} · “{PRODUCT.tagline}”
              </p>
            </div>
            <ul className="gh-head-meta">
              <li>
                <b>Version</b>
                {PRODUCT.version}
              </li>
              <li>
                <b>Studio</b>
                Greenhouse 9
              </li>
              <li>
                <b>Concept</b>
                16 of 20
              </li>
              <li>
                <b>Season</b>
                {RUNS.length} plantings
              </li>
            </ul>
          </header>

          {/* ── Bed tabs — wooden labels hung on the rail ───────────── */}
          <nav aria-label="Beds — the five areas of the greenhouse">
            <div className="gh-rail" aria-hidden="true" />
            <ul className="gh-bedtabs">
              {BEDS.map((b) => {
                const active = area === b.id
                return (
                  <li key={b.id} className="gh-bedtab">
                    <button
                      type="button"
                      className={`gh-bedtab-btn${active ? ' is-active' : ''}`}
                      aria-current={active ? 'page' : undefined}
                      onClick={() => {
                        setArea(b.id)
                        announce(`Walking to the ${b.label} bed — ${b.hint}`)
                      }}
                    >
                      {b.label}
                      <small>
                        {b.num} · {b.hint}
                      </small>
                    </button>
                  </li>
                )
              })}
            </ul>
          </nav>

          {/* ── The bed itself ──────────────────────────────────────── */}
          <main ref={mainRef} tabIndex={-1} className="gh-main" aria-label="Bed content">
            {area === 'greenhouse' && <GreenhouseArea />}
            {area === 'beds' && <BedsArea runId={runId} />}
            {area === 'harvest' && <HarvestArea />}
            {area === 'grafting' && <GraftingArea />}
            {area === 'trellis' && <TrellisArea />}
          </main>

          {/* ── The potting-shed footer — on every bed ──────────────── */}
          <footer className="gh-foot">
            <p>
              <b>Design concept 16 — mock data, no runtime connected</b>
            </p>
            <p>
              {PRODUCT.name} {PRODUCT.version} · {DESIGN_LAB.note} · {RUNS.length} runs ·{' '}
              {TRUST_NOTES.length} trust notes
            </p>
          </footer>
        </div>

        {/* polite announcements: decisions, searches, crate openings */}
        <p className="gh-sr" aria-live="polite">
          {live}
        </p>

        <DigestDialog state={digestState} onClose={() => setDigestState(null)} />
      </GhCtx.Provider>
    </div>
  )
}

// ── Preview tile — a miniature greenhouse for the gallery ───────────────────
// Pure HTML/CSS/SVG, non-interactive, no text below 10px.

export function PreviewTile() {
  return (
    <div className="gh-tile" aria-hidden="true">
      <div className="gh-tile-rail" />
      <div className="gh-tile-tabs">
        <span className="gh-tile-tab is-on">Greenhouse</span>
        <span className="gh-tile-tab">Beds</span>
        <span className="gh-tile-tab">Harvest</span>
        <span className="gh-tile-tab">Grafting</span>
      </div>

      <div className="gh-tile-bench">
        <PlantFlowering style={{ width: 54, height: 'auto' }} />
        <PlantPruned style={{ width: 46, height: 'auto' }} />
        <PlantBud style={{ width: 44, height: 'auto' }} />
      </div>

      <div className="gh-tile-tag">
        <span>run-7f3a2c · committed</span>
        <span>concept 16</span>
      </div>
    </div>
  )
}
