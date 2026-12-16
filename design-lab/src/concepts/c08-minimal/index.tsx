// ─────────────────────────────────────────────────────────────────────────────
// Concept 08 · Modernist Minimalism — Stille
//
// Almost nothing, exactly right. Hierarchy by whitespace and weight — the quiet
// evidence room. A 680px column, hairlines, one blue, Instrument Sans, and one
// serif-italic human note per view. ⌘K is the real navigation.
//
// Areas: Overview · Runs · Evidence · Recovery · Authority
// ─────────────────────────────────────────────────────────────────────────────
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import '@fontsource/instrument-sans/400.css'
import '@fontsource/instrument-sans/500.css'
import '@fontsource/instrument-sans/600.css'
import '@fontsource/instrument-serif/400-italic.css'

import './tokens.css'
import './styles.css'

import { RUNS, primaryRun } from '../../data/scenario'
import { AREAS, MnCtx, type MnArea, type MnSys } from './ui'
import { Palette } from './palette'
import { Overview } from './overview'
import { RunsView } from './executions'
import { EvidenceView } from './evidence'
import { RecoveryView } from './recovery'
import { AuthorityView } from './authority'

function legacyCopy(text: string): void {
  const ta = document.createElement('textarea')
  ta.value = text
  ta.setAttribute('readonly', 'true')
  ta.style.position = 'fixed'
  ta.style.opacity = '0'
  document.body.appendChild(ta)
  ta.select()
  try {
    document.execCommand('copy')
  } catch {
    /* copying is unavailable; the toast still says what happened */
  }
  ta.remove()
}

export default function Concept() {
  const [area, setArea] = useState<MnArea>('overview')
  const [runId, setRunId] = useState(primaryRun.id)
  const [paletteOpen, setPaletteOpen] = useState(false)
  const [live, setLive] = useState('')
  const [toast, setToast] = useState<{ key: number; msg: string } | null>(null)
  const [toastOut, setToastOut] = useState(false)
  const [verifyTick, setVerifyTick] = useState(0)
  const mainRef = useRef<HTMLElement>(null)

  const announce = useCallback((msg: string) => setLive(msg), [])

  const copy = useCallback((text: string) => {
    const show = () => {
      setToastOut(false)
      setToast({ key: Date.now(), msg: 'Copied' })
    }
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      navigator.clipboard.writeText(text).then(show, () => {
        legacyCopy(text)
        show()
      })
    } else {
      legacyCopy(text)
      show()
    }
  }, [])

  // The toast: appears, rests, fades.
  useEffect(() => {
    if (!toast) return
    const t1 = window.setTimeout(() => setToastOut(true), 1500)
    const t2 = window.setTimeout(() => setToast(null), 1720)
    return () => {
      window.clearTimeout(t1)
      window.clearTimeout(t2)
    }
  }, [toast])

  const run = useMemo(() => RUNS.find((r) => r.id === runId) ?? primaryRun, [runId])

  const sys: MnSys = useMemo(
    () => ({
      area,
      goArea: (a) => setArea(a),
      runId,
      openRun: (id, a) => {
        setRunId(id)
        if (a) setArea(a)
      },
      stepRun: (dir) =>
        setRunId((cur) => {
          const i = RUNS.findIndex((r) => r.id === cur)
          const n = Math.min(Math.max(i + dir, 0), RUNS.length - 1)
          return RUNS[n].id
        }),
      announce,
      copy,
      openPalette: () => setPaletteOpen(true),
      verifyTick,
      requestVerify: () => setVerifyTick((t) => t + 1),
    }),
    [area, runId, announce, copy, verifyTick],
  )

  // ⌘K / Ctrl-K — the real navigation.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setPaletteOpen((o) => !o)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  // A verify request is consumed by the Evidence view; clear it when leaving,
  // so revisiting Evidence does not spontaneously re-run the mock.
  useEffect(() => {
    if (area !== 'evidence') setVerifyTick(0)
  }, [area])

  // Keyboard users land on the content heading area after every navigation.
  useEffect(() => {
    mainRef.current?.focus({ preventScroll: true })
  }, [area])

  return (
    <MnCtx.Provider value={sys}>
      <div className="mn-root">
        <a className="mn-skip" href="#mn-main">Skip to content</a>

        {/* ── The tiny header ──────────────────────────────────────────── */}
        <header className="mn-header">
          <div className="mn-col mn-header-in">
            <div className="mn-top">
              <div className="mn-brand">
                <a className="mn-back" href="/design-lab">← Design Lab</a>
                <span className="mn-wordmark">PAA</span>
              </div>
              <nav className="mn-nav" aria-label="Primary">
                <ul className="mn-navlist">
                  {AREAS.map((a) => (
                    <li key={a.id}>
                      <button
                        type="button"
                        className={`mn-navlink${area === a.id ? ' is-active' : ''}`}
                        aria-current={area === a.id ? 'page' : undefined}
                        onClick={() => setArea(a.id)}
                      >
                        {a.label}
                      </button>
                    </li>
                  ))}
                </ul>
              </nav>
              <button
                type="button"
                className="mn-cmdk mn-noprint"
                onClick={() => setPaletteOpen(true)}
                aria-label="Open command palette (Command K)"
                title="Command palette — ⌘K"
              >
                ⌘K
              </button>
            </div>
          </div>
        </header>

        {/* ── The column ───────────────────────────────────────────────── */}
        <main id="mn-main" ref={mainRef} tabIndex={-1} className="mn-col mn-main">
          {area === 'overview' && <Overview />}
          {area === 'runs' && <RunsView key={run.id} run={run} />}
          {area === 'evidence' && <EvidenceView key={run.id} run={run} />}
          {area === 'recovery' && <RecoveryView />}
          {area === 'authority' && <AuthorityView run={run} />}
        </main>

        {/* ── Footer ───────────────────────────────────────────────────── */}
        <footer className="mn-footer">
          <div className="mn-col">
            <p>Design concept 08 · Modernist Minimalism — mock data, no runtime connected</p>
          </div>
        </footer>

        {paletteOpen && <Palette onClose={() => setPaletteOpen(false)} />}

        {toast && (
          <div key={toast.key} className={`mn-toast${toastOut ? ' is-out' : ''}`} role="status">
            {toast.msg}
          </div>
        )}

        <div className="mn-vh" role="status" aria-live="polite">
          {live}
        </div>
      </div>
    </MnCtx.Provider>
  )
}

// ── The gallery card: a composition so spare it reads as a gallery card ──────
// Pure CSS/HTML, non-interactive. White field, one hairline, a huge numeral,
// one blue underline mark, one tiny dot — and generous emptiness.
export function PreviewTile() {
  return (
    <div className="mn-tile" aria-hidden="true">
      <span className="mn-tile-word">PAA</span>
      <span className="mn-tile-rule" />
      <span className="mn-tile-dot" />
      <div className="mn-tile-figure">
        <span className="mn-tile-num">08</span>
        <span className="mn-tile-mark" />
      </div>
    </div>
  )
}
