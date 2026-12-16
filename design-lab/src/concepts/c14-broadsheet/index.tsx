// ─────────────────────────────────────────────────────────────────────────────
// Concept 14 · Morning Broadsheet — The Ledger Gazette
// The agent files its work as the morning paper: broadsheet journalism for
// evidence — masthead, columns, rules of ink. Read it with coffee, keep the
// receipt.
//
// Sections: Front Page · Runs · Exhibits · Corrections · Classifieds
// ─────────────────────────────────────────────────────────────────────────────

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import '@fontsource/playfair-display/400.css'
import '@fontsource/playfair-display/700.css'
import '@fontsource/playfair-display/900.css'
import '@fontsource/newsreader/400.css'
import '@fontsource/newsreader/400-italic.css'
import '@fontsource/newsreader/500.css'
import '@fontsource/newsreader/600.css'
import '@fontsource/ibm-plex-mono/400.css'
import '@fontsource/ibm-plex-mono/500.css'

import './tokens.css'
import './styles.css'

import { DESIGN_LAB, PRODUCT, RUNS, TRUST_NOTES } from '../../data/scenario'
import {
  BsCtx,
  HashDialog,
  RecordDrawer,
  type HashDialogState,
  type SectionId,
} from './ui'
import { FrontSection } from './section-front'
import { RunsSection } from './section-runs'
import { ExhibitsSection } from './section-exhibits'
import { CorrectionsSection } from './section-corrections'
import { ClassifiedsSection } from './section-classifieds'

const SECTIONS: { id: SectionId; label: string }[] = [
  { id: 'front', label: 'Front Page' },
  { id: 'runs', label: 'Runs' },
  { id: 'exhibits', label: 'Exhibits' },
  { id: 'corrections', label: 'Corrections' },
  { id: 'classifieds', label: 'Classifieds' },
]

export default function Concept() {
  const [section, setSection] = useState<SectionId>('front')
  const [drawerRun, setDrawerRun] = useState<string | null>(null)
  const [hashState, setHashState] = useState<HashDialogState | null>(null)
  const [live, setLive] = useState('')
  const [fold, setFold] = useState(0)
  const mainRef = useRef<HTMLElement>(null)

  const announce = useCallback((msg: string) => setLive(msg), [])
  const inspectHash = useCallback((hash: string, label: string) => {
    setHashState({ hash, label })
  }, [])
  const openRecord = useCallback((runId: string) => setDrawerRun(runId), [])
  const goto = useCallback((s: SectionId) => {
    setSection(s)
    setFold((f) => f + 1)
  }, [])
  // Stable close handlers keep the drawer/dialog focus effects from re-running
  // on every parent render (focus must only move on open/close transitions).
  const closeDrawer = useCallback(() => setDrawerRun(null), [])
  const closeHash = useCallback(() => setHashState(null), [])

  const sys = useMemo(
    () => ({ announce, inspectHash, openRecord, goto }),
    [announce, inspectHash, openRecord, goto],
  )

  // Keep keyboard users oriented at the top of each freshly folded page.
  useEffect(() => {
    mainRef.current?.focus({ preventScroll: true })
  }, [section, fold])

  return (
    <div className="bs-root" lang="en">
      <BsCtx.Provider value={sys}>
        {/* ── Sticky slim top bar: section strip + honest marker ─────────── */}
        <div className="bs-topbar">
          <div className="bs-topbar-in">
            <a className="bs-back" href="/design-lab">
              ← Design Lab
            </a>
            <nav className="bs-topnav" aria-label="Sections of the paper">
              <ul className="bs-topnav-list">
                {SECTIONS.map((s) => {
                  const active = section === s.id
                  return (
                    <li key={s.id}>
                      <button
                        type="button"
                        className={`bs-topnav-btn${active ? ' is-active' : ''}`}
                        aria-current={active ? 'page' : undefined}
                        onClick={() => goto(s.id)}
                      >
                        {s.label}
                      </button>
                    </li>
                  )
                })}
              </ul>
            </nav>
            <p className="bs-topbar-mark">
              The Ledger Gazette · seeded edition — mock data, no runtime connected
            </p>
          </div>
        </div>

        {/* ── The paper ─────────────────────────────────────────────────── */}
        <main
          ref={mainRef}
          tabIndex={-1}
          className="bs-main"
          aria-label="The Ledger Gazette — concept 14"
        >
          <div className="bs-foldstage">
            <div key={`${section}-${fold}`} className="bs-foldpage">
              {section === 'front' && <FrontSection />}
              {section === 'runs' && <RunsSection />}
              {section === 'exhibits' && <ExhibitsSection />}
              {section === 'corrections' && <CorrectionsSection />}
              {section === 'classifieds' && <ClassifiedsSection />}
            </div>
          </div>
        </main>

        {/* ── Footer — on every section ─────────────────────────────────── */}
        <footer className="bs-foot">
          <div className="bs-foot-in">
            <p>
              Design concept 14 — mock data, no runtime connected · The Ledger Gazette
              · Morning Broadsheet
            </p>
            <p>
              {PRODUCT.name} {PRODUCT.version} · {DESIGN_LAB.note} · {RUNS.length}{' '}
              runs · {TRUST_NOTES.length} trust notes
            </p>
          </div>
        </footer>

        {/* Polite announcements: decisions, copies, sections */}
        <p className="bs-sr" aria-live="polite">
          {live}
        </p>

        {/* The drawer and dialog sit inside the provider so their own hash
            buttons reach the real system context. */}
        <RecordDrawer runId={drawerRun} onClose={closeDrawer} />
        <HashDialog state={hashState} onClose={closeHash} />
      </BsCtx.Provider>
    </div>
  )
}

// ── Preview tile — a miniature broadsheet for the gallery ───────────────────
// Pure CSS/HTML, non-interactive, no text below 10px.

export function PreviewTile() {
  return (
    <div className="bs-tile" aria-hidden="true">
      <div className="bs-tile-folio">
        <span>Vol. IV · No. 42</span>
        <span>Seeded Edition</span>
        <span>Price: one mandate</span>
      </div>
      <p className="bs-tile-mast">The Ledger Gazette</p>
      <p className="bs-tile-motto">“Trust the work, not the summary.”</p>
      <div className="bs-tile-rule" />
      <p className="bs-tile-kicker">Lead story · the primary run</p>
      <p className="bs-tile-hl">Async Migration Clears All Seven Checks</p>
      <p className="bs-tile-byline">By The Rule Table — no model was consulted</p>
      <div className="bs-tile-cols">
        <div className="bs-tile-plate" />
        <div className="bs-tile-text">
          <span className="bs-tile-dropcap">L</span>
          <span className="bs-tile-line" />
          <span className="bs-tile-line" />
          <span className="bs-tile-line" />
          <span className="bs-tile-line" />
          <span className="bs-tile-line" />
          <span className="bs-tile-line" />
        </div>
      </div>
      <div className="bs-tile-fold">
        <span>The Fold</span>
      </div>
      <div className="bs-tile-btf">
        <div className="bs-tile-brief">
          <span className="bs-tile-brief-h">Proposal Jailed at the Proxy</span>
          <span className="bs-tile-line bs-tile-line--dim" />
          <span className="bs-tile-line bs-tile-line--dim" />
        </div>
        <div className="bs-tile-stampbox">
          <span className="bs-tile-stamp">Denied by Rule</span>
          <span className="bs-tile-ochre">Awaiting the Editor</span>
        </div>
      </div>
      <div className="bs-tile-agate">
        run-7f3a2c VERIFIED · run-e8d92b INCOMPLETE · run-5b6f30 UNKNOWN
      </div>
    </div>
  )
}
