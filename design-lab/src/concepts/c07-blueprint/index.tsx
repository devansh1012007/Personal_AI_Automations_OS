// ─────────────────────────────────────────────────────────────────────────────
// Concept 07 · Blueprint Engineering World — Drafting Room 4
//
// The run as a drawing. A full-bleed blueprint sheet below a thin drafting
// toolbar: five run sheets, pan/zoom/trace, a minimap, node detail sheets,
// the events ledger, the diff sheet, and a text view so the drawing is never
// the only path to the data.
// ─────────────────────────────────────────────────────────────────────────────

import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react'

import '@fontsource/roboto-mono/400.css'
import '@fontsource/roboto-mono/500.css'
import '@fontsource/caveat/400.css'
import '@fontsource/caveat/600.css'

import './tokens.css'
import './styles.css'

import { RUNS, primaryRun } from '../../data/scenario'
import {
  SECTION_TARGETS, SHEETS, WORLD,
  type ClusterId, type DecisionChoice, type GNode,
} from './layout'
import { DECISION_LABELS, MiniMap, SheetDrawing, type View } from './graph'
import { Inspector } from './inspector'
import { DiffSheet, EventsLedger, IndexPanel, LegendPanel, TextView } from './overlays'

// ── Hooks ────────────────────────────────────────────────────────────────────

function useMediaFlag(query: string): boolean {
  const [on, setOn] = useState(() => (typeof window !== 'undefined' ? window.matchMedia(query).matches : false))
  useEffect(() => {
    const mq = window.matchMedia(query)
    const fn = () => setOn(mq.matches)
    mq.addEventListener('change', fn)
    return () => mq.removeEventListener('change', fn)
  }, [query])
  return on
}

function usePrefersReducedMotion(): boolean {
  return useMediaFlag('(prefers-reduced-motion: reduce)')
}

// ── Geometry helpers ─────────────────────────────────────────────────────────

interface Size {
  w: number
  h: number
}

function fitView(stage: Size): View {
  const k = Math.min(stage.w / WORLD.w, stage.h / WORLD.h) * 0.96
  return { x: (stage.w - WORLD.w * k) / 2, y: (stage.h - WORLD.h * k) / 2, k }
}

function viewForRect(r: { x: number; y: number; w: number; h: number }, stage: Size): View {
  const k = Math.min(stage.w / (r.w + 220), stage.h / (r.h + 220), 1.5)
  return {
    x: stage.w / 2 - (r.x + r.w / 2) * k,
    y: stage.h / 2 - (r.y + r.h / 2) * k,
    k,
  }
}

function clampK(k: number): number {
  return Math.min(3, Math.max(0.1, k))
}

function zoomAt(v: View, px: number, py: number, factor: number): View {
  const k = clampK(v.k * factor)
  const f = k / v.k
  return { k, x: px - (px - v.x) * f, y: py - (py - v.y) * f }
}

// ── Concept root ─────────────────────────────────────────────────────────────

type PanelId = 'index' | 'legend' | 'text' | null

const SECTIONS: ClusterId[] = ['overview', 'execution', 'evidence', 'recovery', 'authority']
const SECTION_LABELS: Record<ClusterId, string> = {
  overview: 'OVERVIEW',
  execution: 'EXECUTION',
  evidence: 'EVIDENCE',
  recovery: 'RECOVERY',
  authority: 'AUTHORITY',
}

export default function Concept() {
  const [runId, setRunId] = useState(primaryRun.id)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [hoverId, setHoverId] = useState<string | null>(null)
  const [traceMode, setTraceMode] = useState(false)
  const [panel, setPanel] = useState<PanelId>(null)
  const [ledgerOpen, setLedgerOpen] = useState(false)
  const [diffFile, setDiffFile] = useState<string | null>(null)
  const [decision, setDecision] = useState<DecisionChoice | null>(null)
  const [live, setLive] = useState('')
  const [view, setView] = useState<View>({ x: 40, y: 40, k: 0.55 })
  const [animate, setAnimate] = useState(false)
  const [stageSize, setStageSize] = useState<Size>({ w: 1200, h: 700 })

  const reducedMotion = usePrefersReducedMotion()
  const isNarrow = useMediaFlag('(max-width: 767px)')

  const stageRef = useRef<HTMLDivElement>(null)
  const suppressClickRef = useRef(false)
  const pointers = useRef(new Map<number, { x: number; y: number }>())
  const panStart = useRef<{ x: number; y: number; vx: number; vy: number; moved: boolean } | null>(null)
  const pinchStart = useRef<{ d: number; k: number; mx: number; my: number; x: number; y: number } | null>(null)
  const animTimer = useRef<number>(0)

  const run = useMemo(() => RUNS.find((r) => r.id === runId) ?? primaryRun, [runId])
  const sheet = SHEETS[runId]
  const selectedNode: GNode | null = useMemo(
    () => sheet.nodes.find((n) => n.id === selectedId) ?? null,
    [sheet, selectedId],
  )

  const announce = useCallback((msg: string) => setLive(msg), [])

  // ── view motion ──
  const animateTo = useCallback(
    (target: View) => {
      if (reducedMotion) {
        setView(target)
        return
      }
      setAnimate(true)
      setView(target)
      window.clearTimeout(animTimer.current)
      animTimer.current = window.setTimeout(() => setAnimate(false), 280)
    },
    [reducedMotion],
  )

  // ── stage size + initial fit ──
  useEffect(() => {
    const el = stageRef.current
    if (!el) return
    const ro = new ResizeObserver(() => {
      setStageSize({ w: el.clientWidth, h: el.clientHeight })
    })
    ro.observe(el)
    setStageSize({ w: el.clientWidth, h: el.clientHeight })
    return () => ro.disconnect()
  }, [])

  const fitted = useRef(false)
  useEffect(() => {
    if (fitted.current || stageSize.w < 50) return
    fitted.current = true
    setView(fitView(stageSize))
  }, [stageSize])

  // ── wheel zoom (non-passive) ──
  useEffect(() => {
    const el = stageRef.current
    if (!el) return
    const onWheel = (e: WheelEvent) => {
      e.preventDefault()
      const rect = el.getBoundingClientRect()
      setView((v) => zoomAt(v, e.clientX - rect.left, e.clientY - rect.top, e.deltaY < 0 ? 1.16 : 1 / 1.16))
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [])

  // ── pointer pan + pinch ──
  const onPointerDown = (e: React.PointerEvent) => {
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY })
    if (pointers.current.size === 1) {
      panStart.current = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y, moved: false }
      pinchStart.current = null
    } else if (pointers.current.size === 2) {
      const [a, b] = [...pointers.current.values()]
      pinchStart.current = {
        d: Math.hypot(a.x - b.x, a.y - b.y) || 1,
        k: view.k,
        mx: (a.x + b.x) / 2,
        my: (a.y + b.y) / 2,
        x: view.x,
        y: view.y,
      }
      panStart.current = null
    }
  }

  const onPointerMove = (e: React.PointerEvent) => {
    if (!pointers.current.has(e.pointerId)) return
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY })
    if (pointers.current.size === 1 && panStart.current) {
      const ps = panStart.current
      const dx = e.clientX - ps.x
      const dy = e.clientY - ps.y
      if (!ps.moved && Math.hypot(dx, dy) > 4) {
        ps.moved = true
        suppressClickRef.current = true
      }
      if (ps.moved) {
        setView((v) => ({ ...v, x: ps.vx + dx, y: ps.vy + dy }))
      }
    } else if (pointers.current.size === 2 && pinchStart.current) {
      const ps = pinchStart.current
      const [a, b] = [...pointers.current.values()]
      const d = Math.hypot(a.x - b.x, a.y - b.y) || 1
      const k = clampK((ps.k * d) / ps.d)
      const rect = stageRef.current?.getBoundingClientRect()
      const mx0 = ps.mx - (rect?.left ?? 0)
      const my0 = ps.my - (rect?.top ?? 0)
      const wx = (mx0 - ps.x) / ps.k
      const wy = (my0 - ps.y) / ps.k
      const mx = (a.x + b.x) / 2 - (rect?.left ?? 0)
      const my = (a.y + b.y) / 2 - (rect?.top ?? 0)
      suppressClickRef.current = true
      setView({ k, x: mx - wx * k, y: my - wy * k })
    }
  }

  const endPointer = (e: React.PointerEvent) => {
    pointers.current.delete(e.pointerId)
    if (pointers.current.size < 2) pinchStart.current = null
    if (pointers.current.size === 0) {
      panStart.current = null
      window.setTimeout(() => {
        suppressClickRef.current = false
      }, 0)
    }
  }

  // ── canvas keyboard: arrows pan, +/- zoom ──
  const onCanvasKey = (e: ReactKeyboardEvent<SVGSVGElement>) => {
    const step = 90
    const map: Record<string, [number, number]> = {
      ArrowLeft: [step, 0],
      ArrowRight: [-step, 0],
      ArrowUp: [0, step],
      ArrowDown: [0, -step],
    }
    if (map[e.key]) {
      e.preventDefault()
      const [dx, dy] = map[e.key]
      setView((v) => ({ ...v, x: v.x + dx, y: v.y + dy }))
    } else if (e.key === '+' || e.key === '=') {
      e.preventDefault()
      setView((v) => zoomAt(v, stageSize.w / 2, stageSize.h / 2, 1.25))
    } else if (e.key === '-') {
      e.preventDefault()
      setView((v) => zoomAt(v, stageSize.w / 2, stageSize.h / 2, 1 / 1.25))
    }
  }

  // ── selection ──
  const selectNode = useCallback(
    (id: string) => {
      setSelectedId(id)
      const n = SHEETS[runId].nodes.find((x) => x.id === id)
      if (!n) return
      announce(`Selected ${n.kind.replace('-', ' ')}: ${n.label}`)
      // attention flags jump to the node they concern
      if (n.kind === 'flag' && n.linkNodeId) {
        const t = SHEETS[runId].nodes.find((x) => x.id === n.linkNodeId)
        if (t) animateTo(viewForRect({ x: t.x, y: t.y, w: t.w, h: t.h }, stageSize))
      }
    },
    [runId, announce, stageSize, animateTo],
  )

  const showNode = useCallback(
    (id: string) => {
      const n = SHEETS[runId].nodes.find((x) => x.id === id)
      if (!n) return
      setSelectedId(id)
      animateTo(viewForRect({ x: n.x, y: n.y, w: n.w, h: n.h }, stageSize))
    },
    [runId, stageSize, animateTo],
  )

  // ── decisions (unknown run, mock) ──
  const decide = useCallback(
    (choice: DecisionChoice) => {
      if (runId !== 'run-5b6f30') return
      if (decision) {
        announce(`A decision is already recorded (mock): ${DECISION_LABELS[decision]}.`)
        return
      }
      setDecision(choice)
      announce(
        `Decision recorded (mock): ${DECISION_LABELS[choice]}. Revision B added to the title block. Unknown is not failure — the outcome stays recorded as unknown.`,
      )
    },
    [runId, decision, announce],
  )

  const revisions = useMemo(() => {
    const revs = ['REV A — INITIAL ISSUE']
    if (decision) {
      revs.push(`REV B — DECIDED (MOCK) · ${DECISION_LABELS[decision]} · ${new Date().toISOString().slice(11, 19)}Z`)
    }
    return revs
  }, [decision])

  // ── sheet switching ──
  const switchSheet = useCallback(
    (id: string, msg?: string) => {
      if (id === runId) return
      setRunId(id)
      setSelectedId(null)
      setDecision(null)
      setLedgerOpen(false)
      setDiffFile(null)
      animateTo(fitView(stageSize))
      const r = RUNS.find((x) => x.id === id)
      announce(msg ?? `Sheet loaded: ${id} — ${r?.label ?? ''} (${r?.status ?? ''}).`)
    },
    [runId, stageSize, animateTo, announce],
  )

  const gotoSection = useCallback(
    (id: ClusterId) => {
      if (id === 'overview') {
        animateTo(fitView(stageSize))
        announce('Overview: whole sheet in view.')
        return
      }
      const target = SECTION_TARGETS[id]
      const cluster = SHEETS[target.runId].clusters.find((c) => c.id === id)
      if (runId !== target.runId) {
        setRunId(target.runId)
        setSelectedId(null)
        setDecision(null)
        setLedgerOpen(false)
        setDiffFile(null)
      }
      if (cluster) animateTo(viewForRect(cluster, stageSize))
      announce(`Section ${SECTION_LABELS[id]} — sheet ${target.runId}.`)
    },
    [runId, stageSize, animateTo, announce],
  )

  // ── global keyboard: Esc stack ──
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      if (diffFile) setDiffFile(null)
      else if (ledgerOpen) setLedgerOpen(false)
      else if (panel) setPanel(null)
      else if (selectedId) {
        const id = selectedId
        setSelectedId(null)
        window.setTimeout(() => {
          document.querySelector<SVGElement>(`[data-node-id="${id}"]`)?.focus()
        }, 0)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [diffFile, ledgerOpen, panel, selectedId])

  // ── derived labels ──
  const roundedK = Math.round(view.k * 10) / 10
  const scaleLabel = useMemo(() => `1 : ${(1 / roundedK).toFixed(1)}`, [roundedK])

  const zoomBy = (f: number) => animateTo(zoomAt(view, stageSize.w / 2, stageSize.h / 2, f))

  const tabs = RUNS.map((r, i) => ({
    run: r,
    n: i + 1,
    short: r.id.slice(4, 10).toUpperCase(),
    tone:
      r.status === 'committed'
        ? 'is-ok'
        : r.status === 'blocked'
          ? 'is-deny'
          : 'is-warn',
  }))

  return (
    <div className="bp-root">
      {/* ── Toolbar ─────────────────────────────────────────────────────── */}
      <header className="bp-toolbar">
        <div className="bp-toolbar-track">
          <a className="bp-back" href="/design-lab">← DESIGN LAB</a>
          <span className="bp-mark" aria-hidden="true">PAA · BLUEPRINT WORLD · DRAFTING ROOM 4</span>

          <nav className="bp-tabs" aria-label="Run sheets">
            {tabs.map((t) => (
              <button
                key={t.run.id}
                type="button"
                className={`bp-tab${runId === t.run.id ? ' is-on' : ''}`}
                aria-current={runId === t.run.id ? 'true' : undefined}
                onClick={() => switchSheet(t.run.id)}
                title={`${t.run.id} — ${t.run.label} (${t.run.status})`}
              >
                <span className="bp-tab-n">S{t.n}</span>
                <span className="bp-tab-id">{t.short}</span>
                <span className={`bp-tab-dot ${t.tone}`} aria-hidden="true" />
                <span className="bp-sr">{`Sheet ${t.n}: ${t.run.id}, ${t.run.label}, status ${t.run.status}`}</span>
              </button>
            ))}
          </nav>

          <div className="bp-tools" role="group" aria-label="View tools">
            <button type="button" className="bp-tool" onClick={() => animateTo(fitView(stageSize))}>FIT</button>
            <button type="button" className="bp-tool" onClick={() => zoomBy(1.3)} aria-label="Zoom in">ZOOM +</button>
            <button type="button" className="bp-tool" onClick={() => zoomBy(1 / 1.3)} aria-label="Zoom out">ZOOM −</button>
            <button
              type="button"
              className={`bp-tool${traceMode ? ' is-on' : ''}`}
              aria-pressed={traceMode}
              onClick={() => {
                setTraceMode((t) => !t)
                announce(traceMode ? 'Trace mode off.' : 'Trace mode on — the mandate-to-verification chain is lit.')
              }}
            >
              TRACE
            </button>
          </div>

          <nav className="bp-sections" aria-label="Sections">
            {SECTIONS.map((s) => (
              <button key={s} type="button" className="bp-section" onClick={() => gotoSection(s)}>
                {SECTION_LABELS[s]}
              </button>
            ))}
          </nav>

          <div className="bp-panelbtns" role="group" aria-label="Panels">
            <button
              type="button"
              className={`bp-tool${panel === 'index' ? ' is-on' : ''}`}
              aria-pressed={panel === 'index'}
              onClick={() => setPanel((p) => (p === 'index' ? null : 'index'))}
            >
              INDEX
            </button>
            <button
              type="button"
              className={`bp-tool${panel === 'legend' ? ' is-on' : ''}`}
              aria-pressed={panel === 'legend'}
              onClick={() => setPanel((p) => (p === 'legend' ? null : 'legend'))}
            >
              LEGEND
            </button>
            <button
              type="button"
              className={`bp-tool${panel === 'text' ? ' is-on' : ''}`}
              aria-pressed={panel === 'text'}
              onClick={() => setPanel((p) => (p === 'text' ? null : 'text'))}
            >
              TEXT VIEW
            </button>
          </div>
        </div>
      </header>

      {/* ── The sheet (full-bleed canvas) ───────────────────────────────── */}
      <div
        className="bp-stage"
        ref={stageRef}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={endPointer}
        onPointerCancel={endPointer}
      >
        <svg
          className="bp-canvas"
          tabIndex={0}
          role="group"
          aria-label={`Blueprint sheet for ${run.id}. Drag to pan, use controls to zoom. Nodes are buttons — the text view lists everything.`}
          onKeyDown={onCanvasKey}
          onClick={(e) => {
            const t = e.target as Element
            if (!t.closest('.bp-node')) setSelectedId(null)
          }}
        >
          <g
            key={runId}
            className={`bp-world${animate ? ' is-anim' : ''}${reducedMotion ? ' is-reduced' : ''}`}
            style={{ transform: `translate(${view.x}px, ${view.y}px) scale(${view.k})` }}
          >
            <SheetDrawing
              sheet={sheet}
              run={run}
              selectedId={selectedId}
              hoverId={hoverId}
              traceMode={traceMode}
              reducedMotion={reducedMotion}
              decision={decision}
              scaleLabel={scaleLabel}
              revisions={revisions}
              suppressClickRef={suppressClickRef}
              onSelect={selectNode}
              onHover={setHoverId}
              onDecide={decide}
            />
          </g>
        </svg>

        {/* minimap */}
        {!isNarrow && (
          <div className="bp-minimap-wrap">
            <MiniMap
              sheet={sheet}
              view={view}
              stage={stageSize}
              onJump={(wx, wy) => {
                animateTo({ ...view, x: stageSize.w / 2 - wx * view.k, y: stageSize.h / 2 - wy * view.k })
              }}
            />
            <p className="bp-minimap-cap">MINIMAP · CLICK TO JUMP</p>
          </div>
        )}

        {/* inspector drawer / bottom sheet */}
        {selectedNode && (
          <Inspector
            run={run}
            node={selectedNode}
            decision={decision}
            reducedMotion={reducedMotion}
            onClose={() => {
              setSelectedId(null)
              document.querySelector<SVGElement>(`[data-node-id="${selectedNode.id}"]`)?.focus()
            }}
            onOpenLedger={() => setLedgerOpen(true)}
            onOpenDiffFile={(p) => setDiffFile(p)}
            onDecide={decide}
            onShowNode={showNode}
            announce={announce}
          />
        )}

        {/* panels */}
        {panel === 'index' && (
          <IndexPanel
            currentRunId={runId}
            onPick={(id) => switchSheet(id)}
            onClose={() => setPanel(null)}
          />
        )}
        {panel === 'legend' && <LegendPanel onClose={() => setPanel(null)} />}
        {panel === 'text' && (
          <TextView run={run} sheet={sheet} onClose={() => setPanel(null)} onSelectNode={showNode} />
        )}

        {/* events ledger bottom sheet */}
        {ledgerOpen && <EventsLedger run={run} onClose={() => setLedgerOpen(false)} />}

        {/* diff sheet */}
        {diffFile !== null && (
          <DiffSheet run={run} focusPath={diffFile} onClose={() => setDiffFile(null)} />
        )}
      </div>

      {/* polite announcements */}
      <p className="bp-sr" aria-live="polite">
        {live}
      </p>
    </div>
  )
}

// ── Preview tile — a miniature blueprint sheet for the gallery ───────────────
// Non-interactive pure SVG/CSS. No text below 10px at the smallest card (340px:
// 20 viewBox units ≈ 10.6px rendered).

export function PreviewTile() {
  return (
    <svg
      className="bp-tile"
      viewBox="0 0 640 400"
      preserveAspectRatio="xMidYMid slice"
      aria-hidden="true"
    >
      <defs>
        <pattern id="bp-tile-grid" width={80} height={80} patternUnits="userSpaceOnUse">
          <path
            d="M 16 0 V 80 M 32 0 V 80 M 48 0 V 80 M 64 0 V 80 M 0 16 H 80 M 0 32 H 80 M 0 48 H 80 M 0 64 H 80"
            stroke="rgba(220,232,247,0.06)"
            strokeWidth={1}
          />
          <path d="M 0 0 H 80 M 0 0 V 80" stroke="rgba(220,232,247,0.12)" strokeWidth={1} />
        </pattern>
        <marker id="bp-tile-arw" markerWidth={9} markerHeight={9} refX={7} refY={3.5} orient="auto" markerUnits="userSpaceOnUse">
          <path d="M0,0 L8,3.5 L0,7 Z" fill="#DCE8F7" />
        </marker>
        <marker id="bp-tile-arw-red" markerWidth={9} markerHeight={9} refX={7} refY={3.5} orient="auto" markerUnits="userSpaceOnUse">
          <path d="M0,0 L8,3.5 L0,7 Z" fill="#FF6B6B" />
        </marker>
      </defs>

      {/* ground + grid + frame */}
      <rect width={640} height={400} fill="#0F2A52" />
      <rect width={640} height={400} fill="url(#bp-tile-grid)" />
      <rect x={14} y={14} width={612} height={372} fill="none" stroke="rgba(220,232,247,0.55)" strokeWidth={1.5} />
      <rect x={22} y={22} width={596} height={356} fill="none" stroke="rgba(220,232,247,0.22)" strokeWidth={1} />
      {/* registration mark */}
      <g stroke="rgba(220,232,247,0.6)" strokeWidth={1} fill="none">
        <circle cx={40} cy={40} r={5} />
        <path d="M 28 40 H 52 M 40 28 V 52" />
      </g>

      {/* sandbox enclosure */}
      <rect
        x={218}
        y={120}
        width={270}
        height={170}
        rx={12}
        fill="none"
        stroke="rgba(220,232,247,0.55)"
        strokeWidth={1.5}
        strokeDasharray="9 6"
      />
      <text x={230} y={112} fill="rgba(220,232,247,0.75)" fontSize={19} fontFamily="'Roboto Mono', monospace" letterSpacing={1.4}>
        SANDBOX · PROCESS · NET DENIED
      </text>

      {/* nodes */}
      <g fontFamily="'Roboto Mono', monospace">
        {/* mandate */}
        <rect x={48} y={64} width={128} height={64} fill="rgba(30,75,142,0.85)" stroke="#DCE8F7" strokeWidth={1.5} />
        <line x1={48} y1={86} x2={176} y2={86} stroke="rgba(220,232,247,0.4)" />
        <text x={58} y={80} fill="#DCE8F7" fontSize={19} letterSpacing={1}>MANDATE</text>
        <text x={58} y={108} fill="rgba(220,232,247,0.62)" fontSize={17}>M-0421 · EXPLICIT</text>

        {/* gate */}
        <polygon points="112,180 150,218 112,256 74,218" fill="rgba(30,75,142,0.85)" stroke="#DCE8F7" strokeWidth={1.5} />
        <text x={92} y={224} fill="#DCE8F7" fontSize={17}>GATE</text>

        {/* stages inside sandbox */}
        <rect x={244} y={150} width={104} height={44} rx={10} fill="rgba(30,75,142,0.85)" stroke="#DCE8F7" strokeWidth={1.5} />
        <text x={258} y={178} fill="#DCE8F7" fontSize={17}>EXEC</text>
        <rect x={366} y={150} width={104} height={44} rx={10} fill="rgba(30,75,142,0.85)" stroke="#DCE8F7" strokeWidth={1.5} />
        <text x={380} y={178} fill="#DCE8F7" fontSize={17}>VALID</text>

        {/* tool squares */}
        <rect x={248} y={218} width={36} height={36} fill="rgba(30,75,142,0.85)" stroke="#DCE8F7" strokeWidth={1.2} />
        <rect x={294} y={218} width={36} height={36} fill="rgba(30,75,142,0.85)" stroke="#DCE8F7" strokeWidth={1.2} />
        <rect x={340} y={218} width={36} height={36} fill="rgba(30,75,142,0.85)" stroke="#DCE8F7" strokeWidth={1.2} />

        {/* observe node outside the boundary */}
        <rect x={76} y={296} width={168} height={48} fill="none" stroke="rgba(220,232,247,0.75)" strokeWidth={1.5} />
        <text x={88} y={326} fill="rgba(220,232,247,0.85)" fontSize={17}>OBSERVE (T1)</text>

        {/* verify hexagon */}
        <polygon
          points="522,196 578,168 634,196 634,250 578,278 522,250"
          fill="rgba(30,75,142,0.85)"
          stroke="#8CE99A"
          strokeWidth={2}
        />
        <text x={578} y={222} fill="#8CE99A" fontSize={16} textAnchor="middle" letterSpacing={0.5}>VERIFIED</text>
        <text x={578} y={244} fill="rgba(140,233,154,0.8)" fontSize={13} textAnchor="middle">EXIT 0</text>

        {/* denied junction */}
        <g stroke="#FF6B6B" strokeWidth={2.5}>
          <line x1={396} y1={302} x2={430} y2={336} />
          <line x1={430} y1={302} x2={396} y2={336} />
        </g>
        <rect x={442} y={298} width={112} height={44} fill="none" stroke="#FF6B6B" strokeWidth={1.5} strokeDasharray="6 4" />
        <text x={458} y={327} fill="#FF6B6B" fontSize={19} letterSpacing={1.6}>DENIED</text>

        {/* edges */}
        <line x1={112} y1={128} x2={112} y2={176} stroke="#DCE8F7" strokeWidth={1.5} markerEnd="url(#bp-tile-arw)" />
        <path d="M 150 218 H 196 V 172 H 240" fill="none" stroke="#DCE8F7" strokeWidth={1.5} markerEnd="url(#bp-tile-arw)" />
        <line x1={348} y1={172} x2={362} y2={172} stroke="#DCE8F7" strokeWidth={1.5} markerEnd="url(#bp-tile-arw)" />
        <path d="M 296 254 V 292 H 250" fill="none" stroke="rgba(220,232,247,0.75)" strokeWidth={1.5} markerEnd="url(#bp-tile-arw)" />
        <path d="M 470 172 H 508 V 220 H 544" fill="none" stroke="#DCE8F7" strokeWidth={1.5} markerEnd="url(#bp-tile-arw)" />
        <path d="M 376 262 V 318 H 392" fill="none" stroke="#FF6B6B" strokeWidth={1.5} markerEnd="url(#bp-tile-arw-red)" />

        {/* pulse dot mid-edge */}
        <circle cx={508} cy={196} r={4.5} fill="#FFFFFF" className="bp-tile-pulse" />

        {/* handwritten annotation + squiggle */}
        <path
          d="M 250 330 q 14 -8 28 0 t 28 0"
          fill="none"
          stroke="rgba(240,246,255,0.7)"
          strokeWidth={1.6}
          transform="rotate(-2 292 330)"
        />
        <text
          x={64}
          y={372}
          fill="rgba(240,246,255,0.78)"
          fontSize={27}
          fontFamily="'Caveat', cursive"
          transform="rotate(-2 64 372)"
        >
          observed ≠ mediated
        </text>

        {/* tiny title block */}
        <g>
          <rect x={430} y={352} width={192} height={36} fill="#0F2A52" stroke="rgba(220,232,247,0.55)" strokeWidth={1} />
          <line x1={430} y1={370} x2={622} y2={370} stroke="rgba(220,232,247,0.3)" />
          <text x={438} y={366} fill="rgba(220,232,247,0.85)" fontSize={16.5} fontFamily="'Roboto Mono', monospace">
            PAA · RUN 7F3A2C
          </text>
          <text x={438} y={383} fill="rgba(220,232,247,0.6)" fontSize={16} fontFamily="'Roboto Mono', monospace">
            SHEET 1 OF 1 · SCALE 1:1
          </text>
        </g>
      </g>
    </svg>
  )
}
