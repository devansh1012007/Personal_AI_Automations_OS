// ─────────────────────────────────────────────────────────────────────────────
// CONCEPT 06 — NEO-BRUTALIST ENGINEERING (studio: HAUPTPUNKT)
//
// Raw honesty as style: hard edges, loud type, oversized states. A denial is
// a WALL; a verified bundle is a yellow slab; unknown is a pink hazard you
// cannot unsee. Under the noise the bones are honest — clear hierarchy, real
// tabular data, zero decoration that does not encode meaning.
//
// Five chunky tabs (OVERVIEW / RUNS / EVIDENCE / RECOVERY / AUTHORITY) sit on
// a thick black rule with a marker that SLAMS between sections. Everything
// snaps at 100ms; hover grows the 6px hard shadow to 8px.
// ─────────────────────────────────────────────────────────────────────────────

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import '@fontsource/archivo-black/400.css'
import '@fontsource/space-grotesk/400.css'
import '@fontsource/space-grotesk/500.css'
import '@fontsource/space-grotesk/700.css'
import './tokens.css'
import './styles.css'

import { PRODUCT, RUNS } from '../../data/scenario'
import { mockStampNow } from './derive'
import { Fact, Sticker, cx } from './ui'
import type { DecisionEntry, Endorsement } from './types'
import { ViewOverview } from './view-overview'
import { ViewRuns } from './view-runs'
import { ViewEvidence } from './view-evidence'
import { ViewRecovery } from './view-recovery'
import { ViewAuthority } from './view-authority'

const TABS = [
  { id: 'OVERVIEW', label: 'OVERVIEW' },
  { id: 'RUNS', label: 'RUNS' },
  { id: 'EVIDENCE', label: 'EVIDENCE' },
  { id: 'RECOVERY', label: 'RECOVERY' },
  { id: 'AUTHORITY', label: 'AUTHORITY' },
] as const

type TabId = (typeof TABS)[number]['id']

export default function Concept() {
  const [tab, setTab] = useState<TabId>('OVERVIEW')
  const [selectedRunId, setSelectedRunId] = useState(RUNS[0].id)

  // mock interaction state — hoisted so it survives tab switches
  const [decided, setDecided] = useState<Record<string, boolean>>({})
  const [decisions, setDecisions] = useState<DecisionEntry[]>([])
  const [endorsements, setEndorsements] = useState<Endorsement[]>([])
  const idRef = useRef(0)
  const nextId = () => ++idRef.current

  // ── tab marker that SLAMS (100ms) between sections ──
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([])
  const [marker, setMarker] = useState({ x: 0, w: 0, ready: false })

  const measure = useCallback(() => {
    const idx = TABS.findIndex((t) => t.id === tab)
    const el = tabRefs.current[idx]
    if (el) setMarker({ x: el.offsetLeft, w: el.offsetWidth, ready: true })
  }, [tab])

  useLayoutEffect(measure, [measure])
  useEffect(() => {
    window.addEventListener('resize', measure)
    document.fonts?.ready.then(measure).catch(() => undefined)
    return () => window.removeEventListener('resize', measure)
  }, [measure])

  // ── navigation handlers ──
  const mainRef = useRef<HTMLElement>(null)
  const firstRender = useRef(true)
  useEffect(() => {
    if (firstRender.current) {
      firstRender.current = false
      return
    }
    mainRef.current?.scrollIntoView({ block: 'start' })
  }, [tab])

  const openRun = useCallback((id: string) => {
    setSelectedRunId(id)
    setTab('RUNS')
  }, [])

  const handleDecide = useCallback((key: string) => {
    setDecided((d) => ({ ...d, [key]: true }))
    setDecisions((l) => [{ id: nextId(), at: mockStampNow(), action: key, runId: 'run-5b6f30' }, ...l])
  }, [])

  const handleEndorse = useCallback((decision: 'approved' | 'changes_requested', note: string) => {
    setEndorsements((l) => [{ id: nextId(), decision, note, at: mockStampNow() }, ...l])
  }, [])

  return (
    <div className="nb-root">
      <a className="nb-skip" href="#nb-main">SKIP TO CONTENT</a>

      {/* ── masthead ── */}
      <header className="nb-head">
        <div className="nb-head__bar nb-onblack">
          <a className="nb-back" href="/design-lab">← DESIGN LAB</a>
          <span className="nb-head__crumb">CONCEPT 06 · NEO-BRUTALIST ENGINEERING · HAUPTPUNKT</span>
          <Sticker tone="acid" rot={2} className="nb-head__mock">MOCK DATA</Sticker>
        </div>
        <div className="nb-head__mast">
          <div className="nb-head__logo">
            <span className="nb-head__paa">PAA</span>
            <span className="nb-head__tagline">
              TRUST THE WORK,<br />NOT THE SUMMARY.
            </span>
          </div>
          <div className="nb-head__meta">
            <Fact k="RUNTIME" v={PRODUCT.full} />
            <Fact k="VERSION" v={PRODUCT.version} />
            <Fact k="CATEGORY" v={PRODUCT.category} />
            <Fact k="RUNS IN LEDGER" v={RUNS.length} />
          </div>
        </div>
      </header>

      {/* ── chunky top tabs on a thick black rule ── */}
      <nav className="nb-tabs" aria-label="Sections">
        <div className="nb-tabs__inner">
          {TABS.map((t, i) => (
            <button
              key={t.id}
              type="button"
              ref={(el) => { tabRefs.current[i] = el }}
              className={cx('nb-tab', tab === t.id && 'nb-tab--active')}
              aria-current={tab === t.id ? 'page' : undefined}
              onClick={() => setTab(t.id)}
            >
              {t.label}
            </button>
          ))}
          <span
            className="nb-tabs__marker"
            aria-hidden="true"
            style={marker.ready ? { transform: `translateX(${marker.x}px)`, width: `${marker.w}px` } : undefined}
          />
        </div>
      </nav>

      {/* ── views ── */}
      <main id="nb-main" ref={mainRef} className="nb-main" aria-live="off">
        {tab === 'OVERVIEW' && (
          <ViewOverview onOpenRun={openRun} onOpenRecovery={() => setTab('RECOVERY')} />
        )}
        {tab === 'RUNS' && (
          <ViewRuns selectedRunId={selectedRunId} onSelectRun={setSelectedRunId} />
        )}
        {tab === 'EVIDENCE' && (
          <ViewEvidence selectedRunId={selectedRunId} onSelectRun={setSelectedRunId} />
        )}
        {tab === 'RECOVERY' && (
          <ViewRecovery decided={decided} log={decisions} onDecide={handleDecide} />
        )}
        {tab === 'AUTHORITY' && (
          <ViewAuthority endorsements={endorsements} onEndorse={handleEndorse} />
        )}
      </main>

      {/* ── persistent footer strip ── */}
      <footer className="nb-foot nb-onblack">
        <p>DESIGN CONCEPT 06 · NEO-BRUTALIST ENGINEERING — MOCK DATA · NO RUNTIME CONNECTED</p>
      </footer>
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// PreviewTile — non-interactive pure CSS/HTML artwork for the gallery card.
// A bone field, 3px black borders, a huge acid VERIFIED slab, a pink UNKNOWN
// block, hard offset shadows, a mini brutal table strip and a black marquee
// bar. Reads instantly as a neo-brutalist poster. No text below 10px.
// ─────────────────────────────────────────────────────────────────────────────

export function PreviewTile() {
  return (
    <div className="nb-tile" aria-label="Concept 06 preview — Neo-Brutalist Engineering">
      <div className="nb-tile__bar">
        <span className="nb-tile__paa">PAA</span>
        <span className="nb-tile__crumb">06 · BRUTALIST</span>
      </div>

      <div className="nb-tile__stage">
        <div className="nb-tile__verified">
          <span className="nb-tile__verifiedword">VERIFIED</span>
          <span className="nb-tile__verifiedsub">39 TESTS · EXIT 0</span>
        </div>

        <div className="nb-tile__side">
          <div className="nb-tile__unknown">
            <span className="nb-tile__unknownword">UNKNOWN</span>
          </div>
          <div className="nb-tile__denied">
            <span>DENIED</span>
            <span className="nb-tile__deniedsub">RISK 0.92</span>
          </div>
          <div className="nb-tile__cobalt">
            <span>T2 MEDIATED</span>
          </div>
        </div>

        <div className="nb-tile__table" aria-hidden="true">
          <div className="nb-tile__row"><span>ledger_client.py</span><span className="nb-tile__pos">+96</span><span className="nb-tile__neg">−41</span></div>
          <div className="nb-tile__row"><span>reconcile.py</span><span className="nb-tile__pos">+34</span><span className="nb-tile__neg">−19</span></div>
          <div className="nb-tile__row"><span>test_async.py</span><span className="nb-tile__pos">+148</span><span className="nb-tile__neg">−0</span></div>
        </div>

        <span className="nb-tile__sticker">SELF-ASSERTED — NO PIN</span>
      </div>

      <div className="nb-tile__marquee">
        <div className="nb-tile__track">
          <span>MOCK DATA · NO RUNTIME CONNECTED · TRUST THE WORK, NOT THE SUMMARY ·&nbsp;</span>
          <span aria-hidden="true">MOCK DATA · NO RUNTIME CONNECTED · TRUST THE WORK, NOT THE SUMMARY ·&nbsp;</span>
        </div>
      </div>
    </div>
  )
}
