// ─────────────────────────────────────────────────────────────────────────────
// Concept 01 · Swiss Precision — Atelier Grid
// International Typographic Style applied to an agent-evidence runtime:
// a light engineering broadsheet on a strict 12-column grid. Flush-left
// grotesque, hairline rules, one restrained red. Order in service of content.
//
// Chapters: 01 Overview · 02 Executions · 03 Evidence · 04 Recovery · 05 Authority
// ─────────────────────────────────────────────────────────────────────────────

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import '@fontsource/inter/400.css'
import '@fontsource/inter/500.css'
import '@fontsource/inter/600.css'
import '@fontsource/inter/700.css'

import './tokens.css'
import './styles.css'

import { DESIGN_LAB, PRODUCT, RUNS, TRUST_NOTES, primaryRun } from '../../data/scenario'
import { HashDialog, SwCtx, type ChapterId, type HashDialogState } from './ui'
import { OverviewChapter } from './chapter-overview'
import { ExecutionsChapter } from './chapter-executions'
import { EvidenceChapter } from './chapter-evidence'
import { RecoveryChapter } from './chapter-recovery'
import { AuthorityChapter } from './chapter-authority'

const CHAPTERS: { id: ChapterId; num: string; label: string }[] = [
  { id: 'overview', num: '01', label: 'Overview' },
  { id: 'executions', num: '02', label: 'Executions' },
  { id: 'evidence', num: '03', label: 'Evidence' },
  { id: 'recovery', num: '04', label: 'Recovery' },
  { id: 'authority', num: '05', label: 'Authority' },
]

export default function Concept() {
  const [chapter, setChapter] = useState<ChapterId>('overview')
  const [runId, setRunId] = useState<string>(primaryRun.id)
  const [hashState, setHashState] = useState<HashDialogState | null>(null)
  const [live, setLive] = useState('')
  const mainRef = useRef<HTMLElement>(null)

  const announce = useCallback((msg: string) => setLive(msg), [])
  const inspectHash = useCallback((hash: string, label: string) => {
    setHashState({ hash, label })
  }, [])

  const openRun = useCallback((id: string, ch?: ChapterId) => {
    setRunId(id)
    if (ch) setChapter(ch)
  }, [])

  const sys = useMemo(
    () => ({ announce, inspectHash, openRun }),
    [announce, inspectHash, openRun],
  )

  // Moving focus to the chapter heading area keeps keyboard users oriented.
  useEffect(() => {
    mainRef.current?.focus({ preventScroll: true })
  }, [chapter])

  return (
    <div className="sw-root">
      <SwCtx.Provider value={sys}>
        <div className="sw-page">
          <a className="sw-back" href="/design-lab">
            ← Design Lab
          </a>

          {/* ── Masthead ─────────────────────────────────────────────── */}
          <header className="sw-masthead">
            <div className="sw-mast-top">
              <div className="sw-wordmark">
                <p className="sw-wordmark-name">PAA</p>
                <p className="sw-wordmark-full">{PRODUCT.full}</p>
              </div>
              <ul className="sw-mast-meta">
                <li>
                  <span className="sw-meta-k">Version</span>
                  {PRODUCT.version}
                </li>
                <li>
                  <span className="sw-meta-k">Class</span>
                  {PRODUCT.category}
                </li>
                <li>
                  <span className="sw-meta-k">Concept</span>
                  01 · Swiss Precision
                </li>
              </ul>
            </div>
            <hr className="sw-rule-ink" />
            <div className="sw-mast-tag">
              <p className="sw-mast-tagline">“{PRODUCT.tagline}”</p>
              <p className="sw-mast-principle">{PRODUCT.principle}</p>
            </div>

            <nav className="sw-nav" aria-label="Chapters">
              <div className="sw-nav-scroll">
                <ul className="sw-nav-list">
                  {CHAPTERS.map((c) => {
                    const active = chapter === c.id
                    return (
                      <li key={c.id} className="sw-nav-item">
                        <button
                          type="button"
                          className={`sw-nav-btn${active ? ' is-active' : ''}`}
                          aria-current={active ? 'page' : undefined}
                          onClick={() => setChapter(c.id)}
                        >
                          <span className="sw-nav-num">{c.num}</span>
                          {c.label}
                        </button>
                      </li>
                    )
                  })}
                </ul>
              </div>
            </nav>
          </header>

          {/* ── Chapter content ───────────────────────────────────────── */}
          <main ref={mainRef} tabIndex={-1} className="sw-main" aria-label="Chapter content">
            {chapter === 'overview' && <OverviewChapter />}
            {chapter === 'executions' && <ExecutionsChapter runId={runId} />}
            {chapter === 'evidence' && <EvidenceChapter runId={runId} />}
            {chapter === 'recovery' && <RecoveryChapter />}
            {chapter === 'authority' && <AuthorityChapter />}
          </main>

          {/* ── Footer — on every chapter ─────────────────────────────── */}
          <footer className="sw-foot">
            <p>
              Design concept 01 · Swiss Precision — mock data, no runtime connected
            </p>
            <p>
              {PRODUCT.name} {PRODUCT.version} · {DESIGN_LAB.note} · {RUNS.length} runs ·{' '}
              {TRUST_NOTES.length} trust notes
            </p>
          </footer>
        </div>

        {/* Polite announcements: decisions, approvals, filters, hash copies */}
        <p className="sw-sr" aria-live="polite">
          {live}
        </p>

        <HashDialog state={hashState} onClose={() => setHashState(null)} />
      </SwCtx.Provider>
    </div>
  )
}

// ── Preview tile — a miniature Swiss composition for the gallery ─────────────
// Pure CSS/HTML, non-interactive, no text below 10px.

export function PreviewTile() {
  return (
    <div className="sw-tile" aria-hidden="true">
      <div className="sw-tile-top">
        <span className="sw-tile-brand">PAA · Evidence Run</span>
        <span className="sw-tile-meta">Run 7F3A2C</span>
      </div>

      <div className="sw-tile-hero">
        <span className="sw-tile-num">01</span>
        <div className="sw-tile-title">
          <span className="sw-tile-h">Swiss Precision</span>
          <span className="sw-tile-sub">Trust the work, not the summary.</span>
        </div>
      </div>

      <div className="sw-tile-rows">
        <div className="sw-tile-row">
          <span>Run</span>
          <span>Status</span>
          <span>Verification</span>
        </div>
        <div className="sw-tile-row">
          <span className="sw-tile-6">run-7f3a2c</span>
          <span className="sw-tile-6">committed</span>
          <span className="sw-tile-6">VERIFIED</span>
        </div>
        <div className="sw-tile-row">
          <span className="sw-tile-dim">run-91bd0e</span>
          <span className="sw-tile-dim">blocked</span>
          <span className="sw-tile-red">BLOCKED</span>
        </div>
        <div className="sw-tile-row">
          <span className="sw-tile-dim">run-c447a1</span>
          <span className="sw-tile-dim">recovered</span>
          <span className="sw-tile-dim">—</span>
        </div>
        <div className="sw-tile-row">
          <span className="sw-tile-dim">run-e8d92b</span>
          <span className="sw-tile-dim">incomplete</span>
          <span className="sw-tile-6">INCOMPLETE</span>
        </div>
        <div className="sw-tile-row">
          <span className="sw-tile-dim">run-5b6f30</span>
          <span className="sw-tile-dim">unknown</span>
          <span className="sw-tile-red">UNKNOWN</span>
        </div>
      </div>

      <div className="sw-tile-phase">
        <span>CREATED</span>
        <span>QUEUED</span>
        <span>PLANNING</span>
        <span>EXECUTING</span>
        <span>VALIDATING</span>
        <span className="sw-tile-phase-end">COMMITTED</span>
      </div>
    </div>
  )
}
