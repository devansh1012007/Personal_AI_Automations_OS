// ─────────────────────────────────────────────────────────────────────────────
// Concept 20 · Trust Arcade — a 16-bit game OS for the evidence runtime
// Runs are quests, evidence is loot, policy is the rulebook. Chunky pixels on
// an 8px grid; a strict six-color palette; game grammar that never lies.
//
// Areas: 01 QUEST LOG (overview) · 02 BATTLE LOG (executions) ·
//        03 INVENTORY (evidence) · 04 CONTINUE (recovery) · 05 RULEBOOK (authority)
// ─────────────────────────────────────────────────────────────────────────────

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import '@fontsource/press-start-2p/400.css'
import '@fontsource/pixelify-sans/400.css'
import '@fontsource/pixelify-sans/500.css'
import '@fontsource/pixelify-sans/600.css'
import '@fontsource/pixelify-sans/700.css'

import './tokens.css'
import './styles.css'

import { ATTENTION, DESIGN_LAB, PRODUCT, RUNS, TRUST_NOTES, primaryRun } from '../../data/scenario'
import { PcCtx, DigestDialog, prefersReducedMotion, type ChapterId, type DigestDialogState } from './ui'
import { QuestLogChapter } from './chapter-questlog'
import { BattleLogChapter } from './chapter-battlelog'
import { InventoryChapter } from './chapter-inventory'
import { ContinueChapter } from './chapter-continue'
import { RulebookChapter } from './chapter-rulebook'

const MENUS: { id: ChapterId; label: string; key: string }[] = [
  { id: 'questlog', label: 'QUEST LOG', key: '1' },
  { id: 'battlelog', label: 'BATTLE LOG', key: '2' },
  { id: 'inventory', label: 'INVENTORY', key: '3' },
  { id: 'continue', label: 'CONTINUE', key: '4' },
  { id: 'rulebook', label: 'RULEBOOK', key: '5' },
]

export default function Concept() {
  const [chapter, setChapter] = useState<ChapterId>('questlog')
  const [runId, setRunId] = useState<string>(primaryRun.id)
  const [digest, setDigest] = useState<DigestDialogState | null>(null)
  const [live, setLive] = useState('')
  const [flashKey, setFlashKey] = useState(0)
  const mainRef = useRef<HTMLElement>(null)

  const announce = useCallback((msg: string) => setLive(msg), [])

  const flash = useCallback(() => {
    if (prefersReducedMotion()) return
    setFlashKey((k) => k + 1)
  }, [])

  const openRun = useCallback((id: string, ch?: ChapterId) => {
    setRunId(id)
    if (ch) setChapter(ch)
  }, [])

  const sys = useMemo(
    () => ({
      announce,
      inspectDigest: (hash: string, label: string) => setDigest({ hash, label }),
      openRun,
      flash,
    }),
    [announce, openRun, flash],
  )

  const selectRun = useCallback((id: string) => {
    setRunId(id)
  }, [])

  // Keep keyboard users oriented when the area changes.
  useEffect(() => {
    mainRef.current?.focus({ preventScroll: true })
  }, [chapter])

  // Arcade hotkeys: 1–5 switch areas (ignored while typing in an input).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.altKey || e.ctrlKey || e.metaKey) return
      const target = e.target as HTMLElement | null
      if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)) return
      const menu = MENUS.find((m) => m.key === e.key)
      if (menu) setChapter(menu.id)
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])

  // HUD facts (data-derived): the primary run's verification checks + queue.
  const primaryChecks = primaryRun.bundle?.verification.checks ?? []
  const checksOk = primaryChecks.filter((c) => c.ok).length

  const selectChapter = (id: ChapterId) => {
    setChapter(id)
    announce(`${MENUS.find((m) => m.id === id)?.label} opened`)
  }

  return (
    <div className="pc-root">
      <PcCtx.Provider value={sys}>
        <div className="pc-stagewrap">
          <div className="pc-backrow">
            <a className="pc-back" href="/design-lab">
              ← DESIGN LAB
            </a>
            <p className="pc-cartlabel">
              CART 20 · <b>TRUST ARCADE</b> · {PRODUCT.tagline.toUpperCase()}
            </p>
          </div>

          <div className="pc-cabinet">
            <div className="pc-bezel">
              <div className="pc-screen">
                <div className="pc-screen-in">
                  {/* ── Top HUD strip ──────────────────────────────────── */}
                  <div className="pc-hudtop" role="status" aria-label="Game HUD">
                    <p className="pc-huditem pc-hudtitle">PAA {PRODUCT.version}</p>
                    <span className="pc-hudsep" aria-hidden="true">
                      ◆
                    </span>
                    <p className="pc-huditem">TRUST ARCADE OS</p>
                    <span className="pc-hudsep" aria-hidden="true">
                      ◆
                    </span>
                    <p className="pc-huditem">
                      <span style={{ color: 'var(--pc-gold)', display: 'inline-flex' }}>
                        <svg width="14" height="14" viewBox="0 0 8 8" shapeRendering="crispEdges" aria-hidden="true">
                          <rect x="2" y="0" width="4" height="1" fill="currentColor" />
                          <rect x="1" y="1" width="6" height="1" fill="currentColor" />
                          <rect x="0" y="2" width="8" height="4" fill="currentColor" />
                          <rect x="1" y="6" width="6" height="1" fill="currentColor" />
                          <rect x="2" y="7" width="4" height="1" fill="currentColor" />
                          <rect x="3" y="2" width="2" height="4" fill="#1a1c2c" />
                        </svg>
                      </span>
                      {checksOk}/{primaryChecks.length} CHECKS
                    </p>
                    <span className="pc-hudsep" aria-hidden="true">
                      ◆
                    </span>
                    <p className="pc-huditem">
                      <span style={{ color: 'var(--pc-gold)', display: 'inline-flex' }}>
                        <svg width="12" height="12" viewBox="0 0 8 8" shapeRendering="crispEdges" aria-hidden="true">
                          <rect x="3" y="0" width="2" height="5" fill="currentColor" />
                          <rect x="3" y="6" width="2" height="2" fill="currentColor" />
                        </svg>
                      </span>
                      {ATTENTION.length} OPEN
                    </p>
                    <p className="pc-huditem pc-hudsp">1P · START</p>
                  </div>

                  {/* ── Menu bar — the game HUD tabs ───────────────────── */}
                  <nav className="pc-menubar" aria-label="Game areas">
                    {MENUS.map((m) => {
                      const active = chapter === m.id
                      return (
                        <button
                          key={m.id}
                          type="button"
                          className="pc-menu"
                          aria-current={active ? 'page' : undefined}
                          onClick={() => selectChapter(m.id)}
                        >
                          <span className="pc-menu-key" aria-hidden="true">
                            {m.key}
                          </span>
                          {m.label}
                        </button>
                      )
                    })}
                  </nav>

                  {/* ── Screen content ─────────────────────────────────── */}
                  <main
                    ref={mainRef}
                    tabIndex={-1}
                    aria-live="off"
                    className="pc-main"
                    aria-label="Game screen"
                  >
                    {chapter === 'questlog' && (
                      <QuestLogChapter runId={runId} onSelectRun={selectRun} />
                    )}
                    {chapter === 'battlelog' && (
                      <BattleLogChapter runId={runId} onSelectRun={selectRun} />
                    )}
                    {chapter === 'inventory' && (
                      <InventoryChapter runId={runId} onSelectRun={selectRun} />
                    )}
                    {chapter === 'continue' && (
                      <ContinueChapter runId={runId} onSelectRun={selectRun} />
                    )}
                    {chapter === 'rulebook' && (
                      <RulebookChapter runId={runId} onSelectRun={selectRun} />
                    )}
                  </main>

                  {/* ── Footer — on every area ─────────────────────────── */}
                  <footer className="pc-foot">
                    <p>
                      Design concept <b>20</b> — mock data, no runtime connected
                    </p>
                    <p>
                      PAA {PRODUCT.version} · {DESIGN_LAB.note} · {RUNS.length} runs ·{' '}
                      {TRUST_NOTES.length} trust notes
                    </p>
                  </footer>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Polite announcements: decisions, checkpoints, filters, copies */}
        <p className="pc-sr" aria-live="polite">
          {live}
        </p>

        {/* One-shot 8-bit flash when a decision records */}
        {flashKey > 0 && <div key={flashKey} className="pc-flash" aria-hidden="true" />}

        <DigestDialog state={digest} onClose={() => setDigest(null)} />
      </PcCtx.Provider>
    </div>
  )
}

// ── Preview tile — a miniature Trust Arcade cabinet for the gallery ─────────
// Pure HTML/CSS, non-interactive, no text below 10px.

export function PreviewTile() {
  return (
    <div className="pc-tile-card" aria-hidden="true">
      <div className="pc-tile-hud">
        <span>PAA 4.2.0</span>
        <span>7/7 CHECKS</span>
      </div>

      <div className="pc-tile-menu">
        <span>QUEST</span>
        <span>BATTLE</span>
        <span>ITEMS</span>
        <span>CONT</span>
        <span>RULES</span>
      </div>

      <div className="pc-tile-quest">
        <span>run-7f3a2c · ledger async</span>
        <span className="pc-tile-badge pc-tile-badge--cleared">CLEARED</span>
      </div>
      <div className="pc-tile-quest">
        <span>run-91bd0e · credentials</span>
        <span className="pc-tile-badge pc-tile-badge--refused">REFUSED</span>
      </div>
      <div className="pc-tile-quest">
        <span>run-c447a1 · docs regen</span>
        <span className="pc-tile-badge pc-tile-badge--paused">PAUSED</span>
      </div>
      <div className="pc-tile-quest">
        <span>run-e8d92b · deps pin</span>
        <span className="pc-tile-badge pc-tile-badge--incomplete">INCOMPLETE</span>
      </div>
      <div className="pc-tile-quest">
        <span>run-5b6f30 · dry-run 003</span>
        <span className="pc-tile-badge pc-tile-badge--glitched">GLITCHED</span>
      </div>

      <div className="pc-tile-meters">
        <div className="pc-tile-meter">
          <i className="pc-t-hp" />
        </div>
        <div className="pc-tile-meter">
          <i className="pc-t-xp" />
        </div>
      </div>

      <p className="pc-tile-foot">XP FOR EVIDENCE, NOT FOR EFFORT</p>
    </div>
  )
}
