// ─────────────────────────────────────────────────────────────────────────────
// Concept 13 · Bento Grid OS — Box & Crumb
// Everything is a tile you can rearrange in your head: a bento mosaic of
// rounded cells where each tile holds exactly one fact or one action. Soft
// depth, honest words, bottom sheets for depth. Playfulness with a spine.
//
// Areas: 01 The Bento · 02 Run Trays · 03 Proof Box · 04 Recovery Bay · 05 House Rules
// ─────────────────────────────────────────────────────────────────────────────

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import '@fontsource/plus-jakarta-sans/400.css'
import '@fontsource/plus-jakarta-sans/500.css'
import '@fontsource/plus-jakarta-sans/600.css'
import '@fontsource/plus-jakarta-sans/700.css'
import '@fontsource/plus-jakarta-sans/800.css'
import '@fontsource/fira-code/400.css'
import '@fontsource/fira-code/500.css'

import './tokens.css'
import './styles.css'

import { DESIGN_LAB, PRODUCT, RUNS, TRUST_NOTES } from '../../data/scenario'
import { BtCtx, BottomSheet, type AreaId, type SheetPayload } from './ui'
import { OverviewArea } from './chapter-overview'
import { ExecutionsArea } from './chapter-executions'
import { EvidenceArea } from './chapter-evidence'
import { RecoveryArea } from './chapter-recovery'
import { AuthorityArea } from './chapter-authority'

const AREAS: { id: AreaId; num: string; label: string; hint: string }[] = [
  { id: 'bento', num: '01', label: 'The Bento', hint: 'Overview — the full mosaic' },
  { id: 'trays', num: '02', label: 'Run Trays', hint: 'Executions — per-run facts' },
  { id: 'proof', num: '03', label: 'Proof Box', hint: 'Evidence — the bundle' },
  { id: 'recovery', num: '04', label: 'Recovery Bay', hint: 'Recovery — interruptions' },
  { id: 'rules', num: '05', label: 'House Rules', hint: 'Authority — mandates & rules' },
]

export default function Concept() {
  const [area, setArea] = useState<AreaId>('bento')
  const [runId, setRunId] = useState<string>(RUNS[0].id)
  const [sheet, setSheet] = useState<SheetPayload | null>(null)
  const [live, setLive] = useState('')
  const mainRef = useRef<HTMLElement>(null)

  // The ledger tick-in animation plays once, when the concept first loads.
  const introRef = useRef(true)
  useEffect(() => {
    introRef.current = false
  }, [])

  const announce = useCallback((msg: string) => setLive(msg), [])
  const openSheet = useCallback((payload: SheetPayload) => setSheet(payload), [])
  const openRun = useCallback((id: string, next?: AreaId) => {
    setRunId(id)
    if (next != null) setArea(next)
  }, [])

  const sys = useMemo(
    () => ({ announce, openSheet, openRun }),
    [announce, openSheet, openRun],
  )

  // Moving focus to the area heading keeps keyboard users oriented.
  useEffect(() => {
    mainRef.current?.focus({ preventScroll: true })
  }, [area])

  return (
    <div className="bt-root">
      <BtCtx.Provider value={sys}>
        <a className="bt-back" href="/design-lab">
          ← Design Lab
        </a>

        <div className="bt-page">
          {/* ── Brand bar ─────────────────────────────────────────────── */}
          <header className="bt-header">
            <div className="bt-brand">
              <p className="bt-brand-mark">PAA</p>
              <div className="bt-brand-text">
                <p className="bt-brand-name">Bento Grid OS</p>
                <p className="bt-brand-sub">
                  Box &amp; Crumb · {PRODUCT.tagline}
                </p>
              </div>
            </div>
            <ul className="bt-topmeta">
              <li>
                <span className="bt-topmeta-k">Concept</span> 13 / 20
              </li>
              <li>
                <span className="bt-topmeta-k">Version</span> {PRODUCT.version}
              </li>
            </ul>
          </header>

          {/* ── Area navigation — chips, because tiles are the map ─────── */}
          <nav className="bt-areanav" aria-label="Areas">
            <div className="bt-areanav-scroll">
              <ul className="bt-areanav-list">
                {AREAS.map((a) => {
                  const active = area === a.id
                  return (
                    <li key={a.id}>
                      <button
                        type="button"
                        className={`bt-areachip${active ? ' is-active' : ''}`}
                        aria-current={active ? 'page' : undefined}
                        onClick={() => setArea(a.id)}
                        title={a.hint}
                      >
                        <span className="bt-areachip-num">{a.num}</span>
                        {a.label}
                      </button>
                    </li>
                  )
                })}
              </ul>
            </div>
          </nav>

          {/* ── Area content ──────────────────────────────────────────── */}
          <main ref={mainRef} tabIndex={-1} className="bt-main" aria-label="Concept content">
            {area === 'bento' && <OverviewArea intro={introRef.current} />}
            {area === 'trays' && <ExecutionsArea runId={runId} />}
            {area === 'proof' && <EvidenceArea runId={runId} />}
            {area === 'recovery' && <RecoveryArea />}
            {area === 'rules' && <AuthorityArea />}
          </main>

          {/* ── Footer — on every area ────────────────────────────────── */}
          <footer className="bt-foot">
            <p className="bt-foot-line">
              Design concept 13 — mock data, no runtime connected
            </p>
            <p className="bt-foot-meta">
              {PRODUCT.name} {PRODUCT.version} · {DESIGN_LAB.note} · {RUNS.length} runs ·{' '}
              {TRUST_NOTES.length} trust notes · one fact per tile
            </p>
          </footer>
        </div>

        {/* Polite announcements: filters, flips, focus, decisions */}
        <p className="bt-sr" aria-live="polite">
          {live}
        </p>

        <BottomSheet state={sheet} onClose={() => setSheet(null)} />
      </BtCtx.Provider>
    </div>
  )
}

// ── Preview tile — a miniature bento for the gallery ────────────────────────
// Pure HTML/CSS/SVG, non-interactive, no text below 10px.

export function PreviewTile() {
  return (
    <div className="bt-pt" aria-hidden="true">
      <div className="bt-pt-head">
        <span className="bt-pt-brand">PAA · Bento Grid OS</span>
        <span className="bt-pt-meta">c13</span>
      </div>
      <div className="bt-pt-grid">
        <div className="bt-pt-t bt-pt-hero">
          <div className="bt-pt-ring">
            <svg viewBox="0 0 44 44" className="bt-pt-ring-svg">
              <circle cx="22" cy="22" r="17" fill="none" strokeWidth="5" className="bt-pt-ring-track" />
              <circle
                cx="22"
                cy="22"
                r="17"
                fill="none"
                strokeWidth="5"
                strokeLinecap="round"
                strokeDasharray="106.8"
                strokeDashoffset="0"
                className="bt-pt-ring-arc"
              />
            </svg>
            <span className="bt-pt-ring-num">9/9</span>
          </div>
          <div className="bt-pt-hero-facts">
            <span className="bt-pt-id">run-7f3a2c</span>
            <span className="bt-pt-word bt-pt-word--green">committed</span>
          </div>
        </div>

        <div className="bt-pt-t bt-pt-run">
          <span className="bt-pt-id">run-5b6f30</span>
          <span className="bt-pt-word bt-pt-word--amber">unknown</span>
          <svg viewBox="0 0 100 22" className="bt-pt-spark" preserveAspectRatio="none">
            <rect x="2" y="12" width="7" height="8" rx="1.5" />
            <rect x="14" y="6" width="7" height="14" rx="1.5" />
            <rect x="26" y="10" width="7" height="10" rx="1.5" />
            <rect x="38" y="2" width="7" height="18" rx="1.5" className="is-peak" />
            <rect x="50" y="8" width="7" height="12" rx="1.5" />
            <rect x="62" y="13" width="7" height="7" rx="1.5" />
            <rect x="74" y="6" width="7" height="14" rx="1.5" />
            <rect x="86" y="10" width="7" height="10" rx="1.5" />
          </svg>
        </div>

        <div className="bt-pt-t bt-pt-policy">
          <span className="bt-pt-label">policy · risk 0.11</span>
          <span className="bt-pt-flip">flip ↻</span>
        </div>

        <div className="bt-pt-t bt-pt-ledger">
          <span className="bt-pt-lrow">27 MUTATION_COMMITTED</span>
          <span className="bt-pt-lrow">28 PIPELINE…BUNDLE</span>
          <span className="bt-pt-lrow">29 VERIFIED exit 0</span>
        </div>

        <div className="bt-pt-t bt-pt-att">
          <span className="bt-pt-att-num">4</span>
          <span className="bt-pt-label">attention</span>
        </div>

        <div className="bt-pt-t bt-pt-verify">
          <span className="bt-pt-word bt-pt-word--green">VERIFIED</span>
          <span className="bt-pt-label">self-asserted</span>
        </div>
      </div>
      <div className="bt-pt-foot">
        <span className="bt-pt-chips">All · Runs · Evidence · Recovery · Rules</span>
        <span className="bt-pt-motto">one fact per tile</span>
      </div>
    </div>
  )
}
