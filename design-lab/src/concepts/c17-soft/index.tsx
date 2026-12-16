// ─────────────────────────────────────────────────────────────────────────────
// Concept 17 · Soft Instrument — Atelier Plié
// The runtime as a soft instrument panel: extruded controls on a single matte
// field. Neumorphism with discipline — one light source, real states, honest
// data. Every surface is raised, pressed or flat; every state carries a word.
//
// Areas: 01 Instrument Cluster · 02 Flight Recorder · 03 Assay Desk
//        04 Service Hatch · 05 Control Console
// ─────────────────────────────────────────────────────────────────────────────

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import '@fontsource/poppins/400.css'
import '@fontsource/poppins/500.css'
import '@fontsource/poppins/600.css'
import '@fontsource/poppins/700.css'
import '@fontsource/ubuntu-mono/400.css'
import '@fontsource/ubuntu-mono/700.css'

import './tokens.css'
import './styles.css'

import { DESIGN_LAB, PRODUCT, RUNS, TRUST_NOTES, primaryRun } from '../../data/scenario'
import {
  AREAS,
  DigestDialog,
  PlCtx,
  RunDialSvg,
  type ChapterId,
  type DigestDialogState,
} from './ui'
import { ClusterChapter } from './chapter-cluster'
import { RecorderChapter } from './chapter-recorder'
import { AssayChapter } from './chapter-assay'
import { HatchChapter } from './chapter-hatch'
import { ConsoleChapter } from './chapter-console'

export default function Concept() {
  const [chapter, setChapter] = useState<ChapterId>('cluster')
  const [runId, setRunId] = useState<string>(primaryRun.id)
  const [digest, setDigest] = useState<DigestDialogState | null>(null)
  const [live, setLive] = useState('')
  // Bumped when a dial/attention item sends the user to a run's console,
  // so the recorder can scroll its well into view.
  const [consoleNonce, setConsoleNonce] = useState(0)
  const mainRef = useRef<HTMLElement>(null)

  const announce = useCallback((msg: string) => setLive(msg), [])

  const inspectDigest = useCallback((hash: string, label: string) => {
    setDigest({ hash, label })
  }, [])

  const openRun = useCallback(
    (id: string, ch?: ChapterId) => {
      setRunId(id)
      if (ch) {
        setChapter(ch)
        if (ch === 'recorder') setConsoleNonce((n) => n + 1)
      }
      const run = RUNS.find((r) => r.id === id)
      if (run) announce(`${id} console open — state ${run.status}`)
    },
    [announce],
  )

  const selectRun = useCallback(
    (id: string) => {
      setRunId(id)
      const run = RUNS.find((r) => r.id === id)
      if (run) announce(`Flight record shown for ${id} — state ${run.status}`)
    },
    [announce],
  )

  const sys = useMemo(
    () => ({ announce, inspectDigest, openRun, runId }),
    [announce, inspectDigest, openRun, runId],
  )

  // Keep keyboard users oriented when the instrument area changes.
  useEffect(() => {
    mainRef.current?.focus({ preventScroll: true })
  }, [chapter])

  return (
    <div className="pl-root">
      <PlCtx.Provider value={sys}>
        <div className="pl-page">
          <a className="pl-back" href="/design-lab">
            ← Design Lab
          </a>

          {/* ── Nameplate header ─────────────────────────────────────────── */}
          <header className="pl-mast">
            <div className="pl-mast-top">
              <div className="pl-brand">
                <p className="pl-brand-name">PAA</p>
                <p className="pl-brand-sub">
                  Soft Instrument · <span className="pl-brand-studio">Atelier Plié</span>
                </p>
              </div>
              <ul className="pl-mast-meta">
                <li>
                  <span className="pl-meta-k">Version</span>
                  <span className="pl-meta-v">{PRODUCT.version}</span>
                </li>
                <li>
                  <span className="pl-meta-k">Concept</span>
                  <span className="pl-meta-v">17 of 20</span>
                </li>
                <li>
                  <span className="pl-meta-k">Field</span>
                  <span className="pl-meta-v">mock data — no runtime</span>
                </li>
              </ul>
            </div>
            <p className="pl-mast-tag">
              One matte field. One light source. Every state carries a word —{' '}
              <strong>{PRODUCT.tagline}</strong>
            </p>

            {/* ── Embossed tab rail — raised pills; the active one is pressed ── */}
            <nav className="pl-rail" aria-label="Instrument areas">
              <div className="pl-rail-scroll">
                <ul className="pl-rail-list">
                  {AREAS.map((a) => {
                    const active = chapter === a.id
                    return (
                      <li key={a.id}>
                        <button
                          type="button"
                          className={`pl-tab${active ? ' is-on' : ''}`}
                          aria-current={active ? 'page' : undefined}
                          onClick={() => setChapter(a.id)}
                        >
                          <span className="pl-tab-num">{a.num}</span>
                          <span className="pl-tab-label">{a.label}</span>
                          <span className="pl-tab-hint">{a.hint}</span>
                        </button>
                      </li>
                    )
                  })}
                </ul>
              </div>
            </nav>
          </header>

          {/* ── Instrument area ──────────────────────────────────────────── */}
          <main
            ref={mainRef}
            tabIndex={-1}
            className="pl-main"
            aria-label="Instrument area"
          >
            {chapter === 'cluster' && <ClusterChapter />}
            {chapter === 'recorder' && (
              <RecorderChapter runId={runId} onSelectRun={selectRun} nonce={consoleNonce} />
            )}
            {chapter === 'assay' && (
              <AssayChapter runId={runId} onSelectRun={selectRun} />
            )}
            {chapter === 'hatch' && <HatchChapter />}
            {chapter === 'console' && <ConsoleChapter />}
          </main>

          {/* ── Persistent base plate — on every area ─────────────────────── */}
          <footer className="pl-foot">
            <p className="pl-foot-line">
              Design concept 17 — mock data, no runtime connected
            </p>
            <p className="pl-foot-meta">
              {PRODUCT.name} {PRODUCT.version} · {DESIGN_LAB.note} · {RUNS.length} runs ·{' '}
              {TRUST_NOTES.length} trust notes
            </p>
          </footer>
        </div>

        {/* Polite announcements: decisions, filters, digest copies */}
        <p className="pl-sr" aria-live="polite">
          {live}
        </p>

        <DigestDialog state={digest} onClose={() => setDigest(null)} />
      </PlCtx.Provider>
    </div>
  )
}

// ── Preview tile — a miniature soft instrument for the gallery ───────────────
// Pure HTML/CSS/SVG, non-interactive, aria-hidden, no text below 10px.

export function PreviewTile() {
  return (
    <div className="pl-tile" aria-hidden="true">
      <div className="pl-tile-top">
        <span className="pl-tile-brand">PAA · Soft Instrument</span>
        <span className="pl-tile-chip">17</span>
      </div>

      <div className="pl-tile-body">
        <div className="pl-tile-dialwell">
          <RunDialSvg run={primaryRun} size={118} settling={false} />
        </div>
        <div className="pl-tile-side">
          <div className="pl-tile-gauge">
            <span className="pl-tile-gauge-k">tokens</span>
            <span className="pl-tile-gauge-track">
              <span className="pl-tile-gauge-fill" />
              <span className="pl-tile-gauge-thumb" />
            </span>
            <span className="pl-tile-gauge-v">180,000</span>
          </div>
          <div className="pl-tile-gauge">
            <span className="pl-tile-gauge-k">wall</span>
            <span className="pl-tile-gauge-track">
              <span className="pl-tile-gauge-fill" />
              <span className="pl-tile-gauge-thumb" />
            </span>
            <span className="pl-tile-gauge-v">45 min</span>
          </div>
          <div className="pl-tile-row">
            <span className="pl-tile-mono">bash · pytest tests/ -q</span>
            <span className="pl-tile-tier">Mediated (T2)</span>
          </div>
          <div className="pl-tile-row pl-tile-row--deny">
            <span className="pl-tile-mono">curl … --data-binary @.env</span>
            <span className="pl-tile-tier pl-tile-tier--coral">denied</span>
          </div>
        </div>
      </div>

      <div className="pl-tile-rail">
        <span className="pl-tile-tab is-on">Cluster</span>
        <span className="pl-tile-tab">Recorder</span>
        <span className="pl-tile-tab">Hatch</span>
        <span className="pl-tile-tab">Console</span>
      </div>
    </div>
  )
}
