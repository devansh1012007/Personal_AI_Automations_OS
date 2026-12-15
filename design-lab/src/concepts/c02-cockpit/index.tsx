// ─────────────────────────────────────────────────────────────────────────────
// Concept 02 — Dark Observability Cockpit · Night Console Works
//
// Operational control at 03:00: a slim left icon rail, a dense main telemetry
// grid of dark modules, and a pinned right event stream that keeps ticking.
// Status colour is the only saturation; dark-mode elevation replaces
// whitespace; every event is one glance away. Watch, pin, decide.
//
// All data is the shared seeded mock scenario — no PAA runtime is connected.
// ─────────────────────────────────────────────────────────────────────────────
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

// fonts — IBM Plex Sans for UI, IBM Plex Mono for all data
import '@fontsource/ibm-plex-sans/400.css'
import '@fontsource/ibm-plex-sans/500.css'
import '@fontsource/ibm-plex-sans/600.css'
import '@fontsource/ibm-plex-mono/400.css'
import '@fontsource/ibm-plex-mono/500.css'

import './tokens.css'
import './styles.css'

import { PRODUCT, RUNS, primaryRun, getRun } from '../../data/scenario'
import type { LedgerEvent } from '../../data/types'
import { Overview } from './overview'
import { Inspector } from './inspector'
import { Evidence } from './evidence'
import { Recovery } from './recovery'
import { Authority } from './authority'
import { StreamPanel, type StreamRow } from './stream'
import { Palette, type Cmd } from './palette'
import {
  CkCtx, Icon, SECTIONS,
  type CkApi, type Section,
} from './ui'

const TICK_MS = 2200
const MAX_ROWS = 80
const ANNOUNCE_EVERY = 4

export default function Concept() {
  // ── console state ──────────────────────────────────────────────────────────
  const [section, setSection] = useState<Section>('overview')
  const [runId, setRunId] = useState<string>(primaryRun.id)
  const [activeEventIdx, setActiveEventIdx] = useState<number>(primaryRun.events.length - 1)
  const [reduced, setReduced] = useState<boolean>(
    () => typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches,
  )
  const [verifyTrigger, setVerifyTrigger] = useState(0)
  const [toast, setToast] = useState<string | null>(null)
  const [liveMsg, setLiveMsg] = useState('')
  const liveMsgK = useRef(0)

  // ── right zone: pinned + live stream ───────────────────────────────────────
  const [streamOpen, setStreamOpen] = useState<boolean>(
    () => typeof window === 'undefined' || window.innerWidth >= 1024,
  )
  const [live, setLive] = useState<boolean>(() =>
    !(typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches),
  )
  const [hovering, setHovering] = useState(false)
  const [filter, setFilter] = useState('')
  const [rows, setRows] = useState<StreamRow[]>(() =>
    primaryRun.events.slice(0, 6).map((ev, i) => ({ key: `s${i}`, ev })),
  )
  const [pinned, setPinned] = useState<LedgerEvent[]>([])
  const cursor = useRef(6)
  const newSinceAnnounce = useRef(0)
  const hoverRef = useRef(false)
  hoverRef.current = hovering

  // ── palette ────────────────────────────────────────────────────────────────
  const [paletteOpen, setPaletteOpen] = useState(false)

  // ── reduced-motion listener ────────────────────────────────────────────────
  useEffect(() => {
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)')
    const fn = () => setReduced(mq.matches)
    mq.addEventListener?.('change', fn)
    return () => mq.removeEventListener?.('change', fn)
  }, [])

  // ── toast timer ────────────────────────────────────────────────────────────
  const toastTimer = useRef<number | null>(null)
  const showToast = useCallback((msg: string) => {
    setToast(msg)
    if (toastTimer.current) window.clearTimeout(toastTimer.current)
    toastTimer.current = window.setTimeout(() => setToast(null), 2600)
  }, [])

  const announce = useCallback((msg: string) => {
    liveMsgK.current += 1
    // a trailing zero-width space keeps repeated announcements distinct for AT
    setLiveMsg(msg + '\u200b'.repeat(1 + (liveMsgK.current % 2)))
  }, [])

  // ── the live stream: one ledger event every 2.2s, newest on top ────────────
  useEffect(() => {
    if (!live) return
    const id = window.setInterval(() => {
      if (hoverRef.current) return // hover holds the stream
      const evs = primaryRun.events
      const ev = evs[cursor.current % evs.length]
      cursor.current += 1
      const key = `s${cursor.current}`
      newSinceAnnounce.current += 1
      if (newSinceAnnounce.current >= ANNOUNCE_EVERY) {
        announce(`${newSinceAnnounce.current} new events in the stream`)
        newSinceAnnounce.current = 0
      }
      setRows((rs) => [{ key, ev }, ...rs].slice(0, MAX_ROWS))
    }, TICK_MS)
    return () => window.clearInterval(id)
  }, [live, announce])

  // ── run selection ──────────────────────────────────────────────────────────
  const run = getRun(runId) ?? primaryRun

  const selectRun = useCallback(
    (id: string, target?: Section) => {
      const r = getRun(id)
      setRunId(id)
      setActiveEventIdx(r ? r.events.length - 1 : 0)
      if (target) setSection(target)
    },
    [],
  )

  const goto = useCallback((s: Section) => setSection(s), [])

  const togglePin = useCallback((ev: LedgerEvent) => {
    setPinned((ps) => {
      const i = ps.findIndex((p) => p.event_id === ev.event_id)
      if (i >= 0) return ps.filter((_, j) => j !== i)
      return [ev, ...ps]
    })
  }, [])

  const isPinned = useCallback((eventId: string) => pinned.some((p) => p.event_id === eventId), [pinned])

  const jumpToEvent = useCallback(
    (ev: LedgerEvent) => {
      const r = getRun(ev.correlation_id)
      if (!r) return
      setRunId(r.id)
      setSection('inspector')
      const idx = r.events.findIndex((e) => e.event_id === ev.event_id)
      setActiveEventIdx(idx >= 0 ? idx : r.events.length - 1)
      announce(`${ev.event_type} — event ${idx >= 0 ? idx + 1 : r.events.length} of ${r.events.length} in ${r.id}`)
    },
    [announce],
  )

  const triggerVerify = useCallback(() => setVerifyTrigger((n) => n + 1), [])

  const toggleLive = useCallback(() => {
    setLive((l) => {
      announce(l ? 'Event stream paused' : 'Event stream live')
      return !l
    })
  }, [announce])

  // ⌘K / Ctrl-K anywhere
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && (e.key === 'k' || e.key === 'K')) {
        e.preventDefault()
        setPaletteOpen((o) => !o)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  // ── context API for section modules ────────────────────────────────────────
  const api: CkApi = useMemo(
    () => ({
      reduced,
      run,
      runId: run.id,
      selectRun,
      goto,
      toast: showToast,
      announce,
      triggerVerify,
      verifyTrigger,
      activeEventIdx,
      setActiveEventIdx,
    }),
    [reduced, run, selectRun, goto, showToast, announce, triggerVerify, verifyTrigger, activeEventIdx],
  )

  // ── palette commands ───────────────────────────────────────────────────────
  const cmds: Cmd[] = useMemo(() => {
    const list: Cmd[] = SECTIONS.map((s) => ({
      id: `sec-${s.id}`,
      group: 'Section',
      label: `Go to ${s.label}`,
      hint: s.hint,
      icon: s.icon,
      act: () => setSection(s.id),
    }))
    for (const r of RUNS) {
      list.push({
        id: `run-${r.id}`,
        group: 'Run',
        label: `Open ${r.id} — ${r.label}`,
        hint: r.status,
        icon: 'focus',
        act: () => selectRun(r.id, 'inspector'),
      })
    }
    list.push(
      {
        id: 'act-verify',
        group: 'Action',
        label: 'Verify bundle (mock)',
        hint: 'run-7f3a2c',
        icon: 'rotate',
        act: () => {
          selectRun(primaryRun.id, 'evidence')
          window.setTimeout(() => setVerifyTrigger((n) => n + 1), 60)
        },
      },
      {
        id: 'act-live',
        group: 'Action',
        label: 'Toggle event stream live / paused',
        icon: 'activity',
        act: () => toggleLive(),
      },
      {
        id: 'act-stream',
        group: 'Action',
        label: 'Show / hide the event stream panel',
        icon: 'activity',
        act: () => setStreamOpen((o) => !o),
      },
      {
        id: 'act-chain',
        group: 'Action',
        label: 'Copy chain root — bundle-2e91ab7c',
        hint: primaryRun.bundle!.chain_root.slice(0, 8),
        icon: 'copy',
        act: () => {
          void navigator.clipboard?.writeText(primaryRun.bundle!.chain_root).catch(() => undefined)
          showToast(`chain_root ${primaryRun.bundle!.chain_root.slice(0, 8)} copied to clipboard`)
        },
      },
      {
        id: 'act-decision',
        group: 'Action',
        label: 'Open the active decision — run-5b6f30',
        hint: 'UNKNOWN_OUTCOME',
        icon: 'unknown',
        act: () => setSection('recovery'),
      },
    )
    return list
  }, [selectRun, toggleLive, showToast])

  // ── tabs: roving tabindex + arrow keys ─────────────────────────────────────
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([])
  const onTabKey = (e: React.KeyboardEvent) => {
    const i = SECTIONS.findIndex((s) => s.id === section)
    let next = -1
    if (e.key === 'ArrowRight') next = (i + 1) % SECTIONS.length
    else if (e.key === 'ArrowLeft') next = (i - 1 + SECTIONS.length) % SECTIONS.length
    else if (e.key === 'Home') next = 0
    else if (e.key === 'End') next = SECTIONS.length - 1
    if (next >= 0) {
      e.preventDefault()
      setSection(SECTIONS[next].id)
      tabRefs.current[next]?.focus()
    }
  }

  const ctxLabel = sectionContext(section, run.id, run.bundle?.bundle_id)

  return (
    <CkCtx.Provider value={api}>
      <div className={`ck-root${reduced ? ' is-reduced' : ''}`}>
        {/* ── top bar ─────────────────────────────────────────────────────── */}
        <header className="ck-top">
          <a className="ck-back" href="/design-lab">
            <Icon n="back" size={14} />
            <span>Design Lab</span>
          </a>
          <span className="ck-top-sep" aria-hidden="true" />
          <p className="ck-brand ck-mono">
            PAA · OBSERVABILITY COCKPIT
            <span className="ck-brand-sub">concept 02 · v{PRODUCT.version} · mock telemetry</span>
          </p>
          <div className="ck-top-right">
            <span className="ck-clock ck-mono" aria-hidden="true">
              <Icon n="clock" size={12} /> <Clock />
            </span>
            <button type="button" className="ck-btn ck-btn--ghost" onClick={() => setPaletteOpen(true)}>
              <Icon n="command" size={13} />
              <span className="ck-btn-t">⌘K</span>
            </button>
            <button
              type="button"
              className={`ck-btn ck-btn--ghost${streamOpen ? ' is-on' : ''}`}
              onClick={() => setStreamOpen((o) => !o)}
              aria-expanded={streamOpen}
              aria-controls="ck-aside"
              title="Show / hide the event stream"
            >
              <Icon n="activity" size={13} />
              <span className="ck-btn-t">Stream</span>
            </button>
          </div>
        </header>

        {/* ── three-zone console ──────────────────────────────────────────── */}
        <div className={`ck-shell${streamOpen ? ' ck-stream-on' : ''}`}>
          {/* left rail — the only concept with one */}
          <nav className="ck-rail" aria-label="Console sections">
            {SECTIONS.map((s) => (
              <button
                key={s.id}
                type="button"
                className={`ck-railbtn${section === s.id ? ' is-on' : ''}`}
                onClick={() => setSection(s.id)}
                aria-current={section === s.id ? 'page' : undefined}
                aria-label={s.label}
                data-tip={`${s.label} — ${s.hint}`}
              >
                <Icon n={s.icon} size={19} />
              </button>
            ))}
            <span className="ck-rail-spacer" aria-hidden="true" />
            <button
              type="button"
              className="ck-railbtn"
              onClick={() => setPaletteOpen(true)}
              aria-label="Command palette (⌘K / Ctrl-K)"
              data-tip="Command palette · ⌘K"
            >
              <Icon n="command" size={19} />
            </button>
          </nav>

          {/* main telemetry grid */}
          <main className="ck-main" id="ck-main">
            <div className="ck-tabs" role="tablist" aria-label="Console sections" onKeyDown={onTabKey}>
              {SECTIONS.map((s, i) => (
                <button
                  key={s.id}
                  type="button"
                  role="tab"
                  ref={(el) => { tabRefs.current[i] = el }}
                  id={`ck-tab-${s.id}`}
                  aria-selected={section === s.id}
                  aria-controls="ck-panel"
                  tabIndex={section === s.id ? 0 : -1}
                  className={`ck-tab${section === s.id ? ' is-on' : ''}`}
                  onClick={() => setSection(s.id)}
                >
                  {s.label}
                </button>
              ))}
              <span className="ck-tabctx ck-mono" aria-hidden="true">{ctxLabel}</span>
            </div>

            <div className="ck-grid" id="ck-panel" role="tabpanel" aria-labelledby={`ck-tab-${section}`}>
              {section === 'overview' ? <Overview /> : null}
              {section === 'inspector' ? <Inspector /> : null}
              {section === 'evidence' ? <Evidence /> : null}
              {section === 'recovery' ? <Recovery /> : null}
              {section === 'authority' ? <Authority /> : null}
            </div>
          </main>

          {/* right pinned stream */}
          <aside
            className={`ck-aside${streamOpen ? ' is-open' : ''}`}
            id="ck-aside"
            aria-label="Pinned events and live event stream"
          >
            <StreamPanel
              rows={rows}
              live={live}
              hovering={hovering}
              onToggleLive={toggleLive}
              filter={filter}
              onFilter={setFilter}
              pinned={pinned}
              onPinToggle={togglePin}
              onHoverChange={setHovering}
              onClose={() => setStreamOpen(false)}
              onJump={jumpToEvent}
              isPinned={isPinned}
            />
          </aside>
          <div
            className={`ck-backdrop${streamOpen ? ' is-on' : ''}`}
            onClick={() => setStreamOpen(false)}
            aria-hidden="true"
          />
        </div>

        {/* ── persistent footer ───────────────────────────────────────────── */}
        <footer className="ck-foot ck-mono">
          <span>Design concept 02 · Observability Cockpit — mock data, no runtime connected</span>
          <span className="ck-foot-r" aria-hidden="true">
            {PRODUCT.tagline}
          </span>
        </footer>

        {/* ── overlays ────────────────────────────────────────────────────── */}
        {paletteOpen ? <Palette cmds={cmds} onClose={() => setPaletteOpen(false)} /> : null}
        <div className="ck-toast-host" role="status" aria-live="polite">
          {toast ? <div className="ck-toast ck-mono">{toast}</div> : null}
        </div>
        <div className="ck-sr" role="status" aria-live="polite">
          {liveMsg}
        </div>
      </div>
    </CkCtx.Provider>
  )
}

function sectionContext(section: Section, runId: string, bundleId?: string): string {
  switch (section) {
    case 'overview': return 'fleet · 5 runs · 1 awaiting decision'
    case 'inspector': return `inspecting ${runId}`
    case 'evidence': return bundleId ? `${bundleId} · ${runId}` : `${runId} · no attested bundle`
    case 'recovery': return 'run-c447a1 · run-5b6f30'
    case 'authority': return 'M-0421 … M-0425 · rule table decides'
  }
}

/** isolated 1s clock — only this leaf re-renders per tick */
function Clock() {
  const [now, setNow] = useState<string>(() => new Date().toISOString().slice(11, 19))
  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date().toISOString().slice(11, 19)), 1000)
    return () => window.clearInterval(id)
  }, [])
  return <>{now} UTC</>
}

// ─────────────────────────────────────────────────────────────────────────────
// PreviewTile — a miniature cockpit for the gallery card (16:10, non-interactive)
// Dark field, left rail marks, glowing panels, a thin event stream with state
// dots, a tiny sparkline. Reads instantly "mission console".
// ─────────────────────────────────────────────────────────────────────────────
export function PreviewTile() {
  return (
    <div
      className="ck-tile"
      role="img"
      aria-label="Concept 02 — Dark Observability Cockpit: a miniature mission console with a left icon rail, dark telemetry panels with lit top edges, state LEDs, a sparkline and a live event stream"
    >
      <div className="ckt-rail" aria-hidden="true">
        <i /><i /><i /><i /><i />
      </div>
      <div className="ckt-main" aria-hidden="true">
        <div className="ckt-panel ckt-runs">
          <b className="ckt-lbl">RUNS</b>
          <ul>
            <li><s className="ok" /><span className="ckt-id">RUN-7F3A2C</span><em className="ok">COMMITTED</em></li>
            <li><s className="bad" /><span className="ckt-id">RUN-91BD0E</span><em className="bad">BLOCKED</em></li>
            <li><s className="warn" /><span className="ckt-id">RUN-5B6F30</span><em className="warn">UNKNOWN</em></li>
          </ul>
        </div>
        <div className="ckt-panel ckt-cov">
          <b className="ckt-lbl">MEDIATION</b>
          <div className="ckt-stack"><i className="t2" /><i className="t1" /></div>
          <svg className="ckt-spark" viewBox="0 0 130 22" preserveAspectRatio="none" aria-hidden="true">
            <path d="M2 17 L20 15 L38 18 L56 12 L74 14 L92 8 L110 10 L128 4" fill="none" stroke="#22d3ee" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
          </svg>
        </div>
      </div>
      <div className="ckt-side" aria-hidden="true">
        <div className="ckt-panel ckt-stream">
          <b className="ckt-lbl">STREAM</b>
          <ul>
            <li className="new"><s className="t2" /><span>TOOL_CALL_COMPLETED</span></li>
            <li><s className="ok" /><span>MUTATION_COMMITTED</span></li>
            <li><s className="t1" /><span>PIPELINE_CALL</span></li>
            <li><s className="warn" /><span>AWAITING_HUMAN</span></li>
            <li><s className="bad" /><span>TOOL_CALL_DENIED</span></li>
          </ul>
        </div>
      </div>
      <span className="ckt-glow" aria-hidden="true" />
    </div>
  )
}
