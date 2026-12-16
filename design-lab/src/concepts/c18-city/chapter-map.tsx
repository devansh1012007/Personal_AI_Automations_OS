// ─────────────────────────────────────────────────────────────────────────────
// Concept 18 · Agent Metropolis — District 1: THE MAP
// A hand-authored isometric city. Runs are buildings (height ∝ duration_ms,
// footprint = scope, lit windows = phases done), the sandbox is a dashed
// fence, the ledger is the tram line, City Hall is the policy engine.
// Camera: drag to pan, ctrl+scroll or buttons to zoom (250 ms eased), arrows.
// ─────────────────────────────────────────────────────────────────────────────

import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { AGENTS, ATTENTION, RUNS, WORKSPACES, primaryRun } from '../../data/scenario'
import type { Run } from '../../data/types'
import {
  ChapterHead,
  FLOOR_SCALE_NOTE,
  floorsOf,
  fmtClock,
  fmtTime,
  useMt,
  useReducedMotion,
  verifyStateOf,
} from './ui'

// ── Isometric projection — 30° iso, deterministic, no randomness ────────────

const CS = 34 // grid cell in user units
const KX = 0.866
const KY = 0.5
const TX = 430 // origin offset into the viewBox
const TY = 250
const FLOOR_H = 26 // one floor ≈ 120 s of duration_ms
const VB = { w: 1200, h: 860 }

const P = (u: number, v: number, z = 0): [number, number] => [
  TX + (u - v) * CS * KX,
  TY + (u + v) * CS * KY - z,
]
const poly = (ps: [number, number][]) => ps.map((p) => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ')

// ── City plan ───────────────────────────────────────────────────────────────

interface Lot {
  id: string
  u: number
  v: number
  w: number
  d: number
}

const LOTS: Record<string, Lot> = {
  'run-7f3a2c': { id: 'run-7f3a2c', u: 1.6, v: 0.8, w: 3.0, d: 3.0 },
  'run-c447a1': { id: 'run-c447a1', u: 6.6, v: 0.7, w: 2.7, d: 2.7 },
  'run-91bd0e': { id: 'run-91bd0e', u: 1.7, v: 4.9, w: 2.4, d: 2.4 },
  'run-e8d92b': { id: 'run-e8d92b', u: 5.9, v: 4.9, w: 2.3, d: 2.1 },
  'run-5b6f30': { id: 'run-5b6f30', u: 9.6, v: 4.9, w: 2.5, d: 2.3 },
}

const CITY_HALL = { u: 13.6, v: 1.0, w: 3.4, d: 3.2 }
const RECORDS_B = { u: 17.9, v: 1.1, w: 2.6, d: 2.0 }
const REPAIR_B = { u: 17.7, v: 5.3, w: 2.8, d: 2.1 }
const PERMIT_B = { u: 13.6, v: 5.6, w: 1.9, d: 1.7 }

const primary = RUNS.find((r) => r.id === 'run-7f3a2c') ?? primaryRun

// ── Tram line — the primary run's ledger as a circuit, stops in order ───────

const TRAM_WP: [number, number][] = [
  [1.4, 0.1], [10.5, 0.1], [20.5, 0.1],
  [21.8, 1.4], [21.8, 5.2], [21.8, 9.0],
  [20.5, 10.3], [10.9, 10.3], [1.7, 10.3],
  [0.4, 9.0], [0.4, 5.2], [0.4, 1.4],
]

interface Pt {
  x: number
  y: number
}

const tramRing: Pt[] = TRAM_WP.map(([u, v]) => {
  const [x, y] = P(u, v)
  return { x, y }
})
const ringClosed = [...tramRing, tramRing[0]]
const cum: number[] = [0]
for (let i = 1; i < ringClosed.length; i++) {
  cum.push(cum[i - 1] + Math.hypot(ringClosed[i].x - ringClosed[i - 1].x, ringClosed[i].y - ringClosed[i - 1].y))
}
const TRAM_LEN = cum[cum.length - 1]
const TRAM_D = ringClosed.map((p, i) => `${i === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ') + ' Z'

function tramAt(t: number): { x: number; y: number; angle: number } {
  const target = (((t % 1) + 1) % 1) * TRAM_LEN
  for (let i = 1; i < ringClosed.length; i++) {
    if (target <= cum[i]) {
      const f = (target - cum[i - 1]) / (cum[i] - cum[i - 1])
      const a = ringClosed[i - 1]
      const b = ringClosed[i]
      return {
        x: a.x + (b.x - a.x) * f,
        y: a.y + (b.y - a.y) * f,
        angle: (Math.atan2(b.y - a.y, b.x - a.x) * 180) / Math.PI,
      }
    }
  }
  const last = ringClosed[ringClosed.length - 1]
  return { x: last.x, y: last.y, angle: 0 }
}

const STOPS = primary.events.map((ev, i) => ({ ev, ...tramAt(i / 30) }))

// ── Building primitives ─────────────────────────────────────────────────────

function Faces({
  u,
  v,
  w,
  d,
  z0 = 0,
  h,
  civic = false,
}: {
  u: number
  v: number
  w: number
  d: number
  z0?: number
  h: number
  civic?: boolean
}) {
  const top = z0 + h
  const T0 = P(u, v, top)
  const T1 = P(u + w, v, top)
  const T2 = P(u + w, v + d, top)
  const T3 = P(u, v + d, top)
  const B1 = P(u + w, v, z0)
  const B2 = P(u + w, v + d, z0)
  const B3 = P(u, v + d, z0)
  return (
    <g>
      <polygon className={civic ? 'mt-face-left mt-face-left--civic' : 'mt-face-left'} points={poly([T3, T2, B2, B3])} />
      <polygon className={civic ? 'mt-face-right mt-face-right--civic' : 'mt-face-right'} points={poly([T1, T2, B2, B1])} />
      <polygon className={civic ? 'mt-face-top mt-face-top--civic' : 'mt-face-top'} points={poly([T0, T1, T2, T3])} />
    </g>
  )
}

interface WinSpec {
  key: string
  points: string
  cls: string
}

function windows({
  u,
  v,
  w,
  d,
  z0,
  floors,
  cols,
  lit,
  side,
  voids = [],
}: {
  u: number
  v: number
  w: number
  d: number
  z0: number
  floors: number
  cols: number
  lit: number
  side: 'right' | 'left'
  voids?: number[]
}): WinSpec[] {
  const out: WinSpec[] = []
  const H = FLOOR_H
  for (let fl = 0; fl < floors; fl++) {
    for (let c = 0; c < cols; c++) {
      const idx = fl * cols + c
      const t = (c + 0.5) / cols
      const along = side === 'right' ? v + t * d : u + t * w
      const half = (side === 'right' ? d / cols : w / cols) * 0.26
      const zc = z0 + fl * H + H * 0.58
      const zh = 7
      const p =
        side === 'right'
          ? [P(u + w, along - half, zc + zh), P(u + w, along + half, zc + zh), P(u + w, along + half, zc - zh), P(u + w, along - half, zc - zh)]
          : [P(along - half, v + d, zc + zh), P(along + half, v + d, zc + zh), P(along + half, v + d, zc - zh), P(along - half, v + d, zc - zh)]
      const cls = voids.includes(idx) ? 'mt-win mt-win--void' : idx < lit ? 'mt-win mt-win--lit' : 'mt-win'
      out.push({ key: `${side}-${idx}`, points: poly(p), cls })
    }
  }
  return out
}

/** Brick coursing — thin horizontal lines every 6.5 units on both faces. */
function coursing(u: number, v: number, w: number, d: number, z0: number, h: number) {
  const lines: { key: string; x1: number; y1: number; x2: number; y2: number }[] = []
  for (let z = z0 + 6.5; z < z0 + h - 2; z += 6.5) {
    const a = P(u + w, v + 0.06, z)
    const b = P(u + w, v + d - 0.06, z)
    const c = P(u + 0.06, v + d, z)
    const e = P(u + w - 0.06, v + d, z)
    lines.push({ key: `r${z}`, x1: a[0], y1: a[1], x2: b[0], y2: b[1] })
    lines.push({ key: `l${z}`, x1: c[0], y1: c[1], x2: e[0], y2: e[1] })
  }
  return lines.map((l) => (
    <line key={l.key} className="mt-course" x1={l.x1} y1={l.y1} x2={l.x2} y2={l.y2} />
  ))
}

/** Sandbox containment fence — dashed polygon with posts around a footprint. */
function Fence({ lot }: { lot: Lot }) {
  const o = 0.38
  const c: [number, number][] = [
    [lot.u - o, lot.v - o],
    [lot.u + lot.w + o, lot.v - o],
    [lot.u + lot.w + o, lot.v + lot.d + o],
    [lot.u - o, lot.v + lot.d + o],
  ]
  const pts = c.map(([a, b]) => P(a, b))
  const mids: [number, number][] = [
    [(c[0][0] + c[1][0]) / 2, c[0][1]],
    [c[1][0], (c[1][1] + c[2][1]) / 2],
    [(c[2][0] + c[3][0]) / 2, c[2][1]],
    [c[3][0], (c[3][1] + c[0][1]) / 2],
  ]
  const posts = [...c, ...mids].map(([a, b]) => P(a, b))
  return (
    <g
      className="mt-fence"
      role="img"
      aria-label={`Sandbox containment fence for ${lot.id} — containment: subprocess/PROCESS · network denied`}
    >
      <title>containment: subprocess/PROCESS · network denied</title>
      <polygon points={poly(pts)} />
      {posts.map((p, i) => (
        <circle key={i} className="mt-fence-post" cx={p[0]} cy={p[1]} r={2.6} />
      ))}
    </g>
  )
}

// ── Screen-space signage plates (labels sit flat, like map tags) ────────────

interface SignLine {
  text: string
  cls: string
  mono?: boolean
}

function signWidth(lines: SignLine[]): number {
  // per-char estimates include the sign fonts' letter-spacing — measured
  // overflow of 4–6px on ~100px plates when they did not
  return Math.max(...lines.map((l) => l.text.length * (l.mono ? 7.6 : 6.1))) + 20
}

function Sign({
  x,
  y,
  lines,
  tone = 'plain',
}: {
  x: number
  y: number
  lines: SignLine[]
  tone?: 'plain' | 'teal' | 'orange'
}) {
  const w = signWidth(lines)
  const h = lines.length * 13 + 9
  return (
    <g className={`mt-sign mt-sign--${tone}`} transform={`translate(${(x - w / 2).toFixed(1)},${y.toFixed(1)})`}>
      <rect width={w} height={h} rx={2} />
      {lines.map((l, i) => (
        <text key={i} x={8} y={15 + i * 13} className={l.cls}>
          {l.text}
        </text>
      ))}
    </g>
  )
}

function Tag({ x, y, text, tone = 'teal' }: { x: number; y: number; text: string; tone?: 'teal' | 'orange' }) {
  // 6.6/char covers the tag font's 0.08em letter-spacing (measured 4–6px overflow at 5.6)
  const w = text.length * 6.6 + 14
  return (
    <g className={`mt-tag mt-tag--${tone}`} transform={`translate(${(x - w / 2).toFixed(1)},${y.toFixed(1)})`}>
      <rect width={w} height={17} rx={2} />
      <text x={w / 2} y={12.5} textAnchor="middle">
        {text}
      </text>
    </g>
  )
}

// ── Run buildings ───────────────────────────────────────────────────────────

const actKeys = (fn: () => void) => (e: React.KeyboardEvent) => {
  if (e.key === 'Enter' || e.key === ' ') {
    e.preventDefault()
    fn()
  }
}

function PrimaryTower({ run, lot, onOpen }: { run: Run; lot: Lot; onOpen: () => void }) {
  const floors = floorsOf(run)
  const h = floors * FLOOR_H
  const lit = run.phases.length
  const cx = P(lot.u + lot.w / 2, lot.v + lot.d / 2)
  const front = P(lot.u + lot.w / 2, lot.v + lot.d + 0.55)
  return (
    <g
      className="mt-bldg"
      role="button"
      tabIndex={0}
      aria-label={`${run.id} — the finished civic-brick tower. Committed and VERIFIED. Height ${floors} floors (${Math.round(run.duration_ms / 1000)} s), ${lit} windows lit (phases done). Activate to open the permit file.`}
      onClick={onOpen}
      onKeyDown={actKeys(onOpen)}
    >
      <Faces u={lot.u} v={lot.v} w={lot.w} d={lot.d} h={h} civic />
      {coursing(lot.u, lot.v, lot.w, lot.d, 0, h)}
      {windows({ u: lot.u, v: lot.v, w: lot.w, d: lot.d, z0: 0, floors, cols: 3, lit, side: 'right' }).map((wn) => (
        <polygon key={wn.key} className={wn.cls} points={wn.points} />
      ))}
      {windows({ u: lot.u, v: lot.v, w: lot.w, d: lot.d, z0: 0, floors, cols: 2, lit: Math.max(0, lit - 6), side: 'left' }).map((wn) => (
        <polygon key={wn.key} className={wn.cls} points={wn.points} />
      ))}
      {/* roof: inset outline + stair housing */}
      <polygon
        className="mt-roofline"
        points={poly([P(lot.u + 0.35, lot.v + 0.35, h), P(lot.u + lot.w - 0.35, lot.v + 0.35, h), P(lot.u + lot.w - 0.35, lot.v + lot.d - 0.35, h), P(lot.u + 0.35, lot.v + lot.d - 0.35, h)])}
      />
      <Faces u={lot.u + 1.0} v={lot.v + 1.0} w={1.1} d={0.9} z0={h} h={13} />
      <Tag x={cx[0]} y={cx[1] - h - 34} text="VERIFIED" tone="teal" />
      <Sign
        x={front[0]}
        y={front[1] + 6}
        lines={[
          { text: run.id, cls: 'mt-sign-mono', mono: true },
          { text: run.label, cls: 'mt-sign-sub' },
          { text: 'containment: subprocess/PROCESS', cls: 'mt-sign-dim' },
          { text: 'network denied', cls: 'mt-sign-dim' },
        ]}
      />
    </g>
  )
}

function InterruptedSite({ run, lot, onOpen, reduced }: { run: Run; lot: Lot; onOpen: () => void; reduced: boolean }) {
  const floors = floorsOf(run)
  const built = Math.ceil(floors / 2)
  const builtH = built * FLOOR_H
  const fullH = floors * FLOOR_H
  const lit = run.phases.length
  const cx = P(lot.u + lot.w / 2, lot.v + lot.d / 2)
  const front = P(lot.u + lot.w / 2, lot.v + lot.d + 0.55)
  // scaffolding lattice on the right face
  const scaffold: React.ReactNode[] = []
  for (let i = 0; i <= 4; i++) {
    const a = P(lot.u + lot.w, lot.v + 0.12 + (i * (lot.d - 0.24)) / 4, 0)
    const b = P(lot.u + lot.w, lot.v + 0.12 + (i * (lot.d - 0.24)) / 4, builtH)
    scaffold.push(<line key={`sv${i}`} className="mt-scaffold" x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} />)
  }
  for (let f = 0; f <= built; f++) {
    const a = P(lot.u + lot.w, lot.v + 0.12, f * FLOOR_H)
    const b = P(lot.u + lot.w, lot.v + lot.d - 0.12, f * FLOOR_H)
    scaffold.push(<line key={`sh${f}`} className="mt-scaffold" x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} />)
  }
  // wireframe of the unbuilt floors
  const wfV: [number, number][] = [
    P(lot.u, lot.v, builtH),
    P(lot.u + lot.w, lot.v, builtH),
    P(lot.u + lot.w, lot.v + lot.d, builtH),
    P(lot.u, lot.v + lot.d, builtH),
  ]
  const wfTop = wfV.map((p) => [p[0], p[1] - (fullH - builtH)] as [number, number])
  const mastBase = P(lot.u + lot.w - 0.3, lot.v + lot.d - 0.3, 0)
  const mastTop = P(lot.u + lot.w - 0.3, lot.v + lot.d - 0.3, fullH + 92)
  const armStyle: CSSProperties = reduced
    ? { transform: 'rotate(-8deg)' }
    : { transformBox: 'view-box', transformOrigin: `${mastTop[0].toFixed(1)}px ${mastTop[1].toFixed(1)}px` }
  return (
    <g
      className="mt-bldg"
      role="button"
      tabIndex={0}
      aria-label={`${run.id} — a half-built extension under scaffolding, crane on site. Interrupted (SIGKILL mid-write), recovered by authored compensation — a NEW lineage. Activate to open the permit file.`}
      onClick={onOpen}
      onKeyDown={actKeys(onOpen)}
    >
      <Faces u={lot.u} v={lot.v} w={lot.w} d={lot.d} h={builtH} />
      {windows({ u: lot.u, v: lot.v, w: lot.w, d: lot.d, z0: 0, floors: built, cols: 3, lit, side: 'right' }).map((wn) => (
        <polygon key={wn.key} className={wn.cls} points={wn.points} />
      ))}
      {scaffold}
      {/* unbuilt upper floors: dashed wireframe + one poured slab */}
      {wfV.map((p, i) => (
        <line key={`wf${i}`} className="mt-wire" x1={p[0]} y1={p[1]} x2={wfTop[i][0]} y2={wfTop[i][1]} />
      ))}
      <polygon className="mt-wire" points={poly(wfTop)} />
      <line className="mt-wire" x1={wfV[0][0]} y1={wfV[0][1]} x2={wfTop[3][0]} y2={wfTop[3][1]} />
      <polygon
        className="mt-slab"
        points={poly([P(lot.u, lot.v, builtH + FLOOR_H), P(lot.u + lot.w, lot.v, builtH + FLOOR_H), P(lot.u + lot.w, lot.v + lot.d, builtH + FLOOR_H), P(lot.u, lot.v + lot.d, builtH + FLOOR_H)])}
      />
      {/* crane */}
      <line className="mt-crane" x1={mastBase[0]} y1={mastBase[1]} x2={mastTop[0]} y2={mastTop[1]} />
      <line className="mt-crane mt-crane--thin" x1={mastBase[0] - 5} y1={mastBase[1] - 2.5} x2={mastTop[0] - 3} y2={mastTop[1]} />
      <g className={reduced ? 'mt-crane-arm' : 'mt-crane-arm mt-crane-arm--live'} style={armStyle}>
        <line className="mt-crane" x1={mastTop[0] - 38} y1={mastTop[1] + 11} x2={mastTop[0] + 92} y2={mastTop[1] + 27} />
        <line className="mt-crane mt-crane--thin" x1={mastTop[0]} y1={mastTop[1] - 12} x2={mastTop[0] + 92} y2={mastTop[1] + 27} />
        <line className="mt-crane mt-crane--thin" x1={mastTop[0]} y1={mastTop[1] - 12} x2={mastTop[0] - 38} y2={mastTop[1] + 11} />
        <line className="mt-crane mt-crane--cable" x1={mastTop[0] + 92} y1={mastTop[1] + 27} x2={mastTop[0] + 92} y2={mastTop[1] + 68} />
        <rect className="mt-crane-hook" x={mastTop[0] + 87} y={mastTop[1] + 68} width={10} height={7} />
      </g>
      <Tag x={cx[0]} y={cx[1] - fullH - 128} text="SCAFFOLDING · RECOVERY" tone="teal" />
      <Sign
        x={front[0]}
        y={front[1] + 6}
        lines={[
          { text: run.id, cls: 'mt-sign-mono', mono: true },
          { text: run.label, cls: 'mt-sign-sub' },
          { text: 'containment: subprocess/PROCESS', cls: 'mt-sign-dim' },
          { text: 'network denied', cls: 'mt-sign-dim' },
        ]}
      />
    </g>
  )
}

function StoppedExcavator({ run, lot, onOpen }: { run: Run; lot: Lot; onOpen: () => void }) {
  const cx = P(lot.u + lot.w / 2, lot.v + lot.d / 2)
  const front = P(lot.u + lot.w / 2, lot.v + lot.d + 0.55)
  const u = lot.u
  const v = lot.v
  const boomA = P(u + 1.55, v + 1.2, 24)
  const boomB: [number, number] = [boomA[0] + 40, boomA[1] - 34]
  const boomC: [number, number] = [boomB[0] + 24, boomB[1] + 30]
  return (
    <g
      className="mt-bldg"
      role="button"
      tabIndex={0}
      aria-label={`${run.id} — a stopped excavator with a zoning violation notice pinned to it. Policy refused the exfiltration-shaped proposal (risk 0.92); the effect never occurred. Activate to open the permit file, or activate the pinned notice to read the rule.`}
      onClick={onOpen}
      onKeyDown={actKeys(onOpen)}
    >
      {/* tracks */}
      <Faces u={u + 0.25} v={v + 0.5} w={1.6} d={0.3} h={6} />
      <Faces u={u + 0.25} v={v + 1.15} w={1.6} d={0.3} h={6} />
      {/* body + cab */}
      <Faces u={u + 0.4} v={v + 0.72} w={1.15} d={0.78} h={15} />
      <Faces u={u + 0.48} v={v + 0.84} w={0.5} d={0.44} z0={15} h={12} />
      <circle className="mt-beacon" cx={P(u + 0.73, v + 1.06, 32)[0]} cy={P(u + 0.73, v + 1.06, 32)[1]} r={3.2} />
      {/* boom + bucket — parked */}
      <polyline className="mt-boom" points={`${boomA[0]},${boomA[1]} ${boomB[0]},${boomB[1]} ${boomC[0]},${boomC[1]}`} />
      <polygon className="mt-bucket" points={poly([[boomC[0] - 6, boomC[1]], [boomC[0] + 7, boomC[1] + 2], [boomC[0] + 1, boomC[1] + 11]])} />
      <Tag x={cx[0]} y={cx[1] - 66} text="STOPPED" tone="orange" />
      <Sign
        x={front[0]}
        y={front[1] + 6}
        lines={[
          { text: run.id, cls: 'mt-sign-mono', mono: true },
          { text: run.label, cls: 'mt-sign-sub' },
          { text: 'containment: subprocess/PROCESS', cls: 'mt-sign-dim' },
          { text: 'network denied', cls: 'mt-sign-dim' },
        ]}
      />
    </g>
  )
}

function IncompleteBuilding({ run, lot, onOpen }: { run: Run; lot: Lot; onOpen: () => void }) {
  const floors = floorsOf(run)
  const h = floors * FLOOR_H
  const lit = run.phases.length
  const cx = P(lot.u + lot.w / 2, lot.v + lot.d / 2)
  const front = P(lot.u + lot.w / 2, lot.v + lot.d + 0.55)
  return (
    <g
      className="mt-bldg"
      role="button"
      tabIndex={0}
      aria-label={`${run.id} — committed, but the proof is incomplete: dark window sections name the missing evidence (build/ subtree unobserved, one test row asserted, transcript truncated). Activate to open the permit file.`}
      onClick={onOpen}
      onKeyDown={actKeys(onOpen)}
    >
      <Faces u={lot.u} v={lot.v} w={lot.w} d={lot.d} h={h} />
      {windows({ u: lot.u, v: lot.v, w: lot.w, d: lot.d, z0: 0, floors, cols: 3, lit, side: 'right', voids: [floors * 3 - 1, floors * 3 - 2] }).map((wn) => (
        <polygon key={wn.key} className={wn.cls} points={wn.points} />
      ))}
      {windows({ u: lot.u, v: lot.v, w: lot.w, d: lot.d, z0: 0, floors, cols: 2, lit: 0, side: 'left', voids: [1] }).map((wn) => (
        <polygon key={wn.key} className={wn.cls} points={wn.points} />
      ))}
      <Tag x={cx[0]} y={cx[1] - h - 34} text="INCOMPLETE PROOF" tone="orange" />
      <Sign
        x={front[0] - 36}
        y={front[1] + 6}
        lines={[
          { text: run.id, cls: 'mt-sign-mono', mono: true },
          { text: run.label, cls: 'mt-sign-sub' },
          { text: 'containment: subprocess/PROCESS', cls: 'mt-sign-dim' },
          { text: 'network denied', cls: 'mt-sign-dim' },
          { text: 'gap: build/ subtree — unobserved', cls: 'mt-sign-gap' },
          { text: 'gap: test row — asserted', cls: 'mt-sign-gap' },
          { text: 'gap: transcript — truncated', cls: 'mt-sign-gap' },
        ]}
      />
      {/* the named gaps live inside the building's own sign — separate plates
          kept drifting into the neighbouring lot's signage band */}
    </g>
  )
}

function FoggedBuilding({ run, lot, onOpen }: { run: Run; lot: Lot; onOpen: () => void }) {
  const floors = floorsOf(run)
  const h = floors * FLOOR_H
  const cx = P(lot.u + lot.w / 2, lot.v + lot.d / 2)
  const front = P(lot.u + lot.w / 2, lot.v + lot.d + 0.55)
  return (
    <g
      className="mt-bldg"
      role="button"
      tabIndex={0}
      aria-label={`${run.id} — a building under fog, standing and unlit. Survey pending: UNKNOWN_OUTCOME is not failure. Activate to open the permit file.`}
      onClick={onOpen}
      onKeyDown={actKeys(onOpen)}
    >
      <Faces u={lot.u} v={lot.v} w={lot.w} d={lot.d} h={h} />
      {windows({ u: lot.u, v: lot.v, w: lot.w, d: lot.d, z0: 0, floors, cols: 3, lit: 0, side: 'right' }).map((wn) => (
        <polygon key={wn.key} className={wn.cls} points={wn.points} />
      ))}
      <g className="mt-fog" aria-hidden="true">
        <ellipse cx={cx[0]} cy={cx[1] - h * 0.45} rx={86} ry={40} />
        <ellipse cx={cx[0] - 36} cy={cx[1] - h * 0.45 - 18} rx={54} ry={26} />
        <ellipse cx={cx[0] + 40} cy={cx[1] - h * 0.45 + 10} rx={60} ry={28} />
      </g>
      <Tag x={cx[0]} y={cx[1] - h - 84} text="SURVEY PENDING" tone="orange" />
      <Sign
        x={front[0]}
        y={front[1] + 2}
        lines={[
          { text: run.id, cls: 'mt-sign-mono', mono: true },
          { text: run.label, cls: 'mt-sign-sub' },
          { text: 'survey pending —', cls: 'mt-sign-dim' },
          { text: 'UNKNOWN_OUTCOME is not failure', cls: 'mt-sign-dim' },
          { text: 'containment: subprocess/PROCESS', cls: 'mt-sign-dim' },
          { text: 'network denied', cls: 'mt-sign-dim' },
        ]}
      />
    </g>
  )
}

// ── Civic landmarks ─────────────────────────────────────────────────────────

function CityHall({ onOpen }: { onOpen: () => void }) {
  const { u, v, w, d } = CITY_HALL
  const h = 3 * FLOOR_H
  const cx = P(u + w / 2, v + d / 2)
  const front = P(u + w / 2, v + d + 0.55)
  const towerX = u + w / 2 - 0.35
  const towerY = v + d / 2 - 0.35
  const clock = P(u + w / 2, v + d / 2, h + 66)
  const cols: React.ReactNode[] = []
  for (const t of [0.16, 0.3, 0.44, 0.58, 0.72, 0.86]) {
    const a = P(u + w, v + t * d, 6)
    const b = P(u + w, v + t * d, h - 9)
    cols.push(<line key={t} className="mt-column" x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} />)
  }
  return (
    <g
      className="mt-bldg"
      role="button"
      tabIndex={0}
      aria-label="City Hall — the deterministic policy engine. Rule-table verdicts; no model is ever consulted. Opens the Permit Desk district."
      onClick={onOpen}
      onKeyDown={actKeys(onOpen)}
    >
      <Faces u={u} v={v} w={w} d={d} h={h} civic />
      {cols}
      <polygon
        className="mt-door"
        points={poly([P(u + w, v + d * 0.42, 0), P(u + w, v + d * 0.62, 0), P(u + w, v + d * 0.62, 17), P(u + w, v + d * 0.42, 17)])}
      />
      <Faces u={towerX} v={towerY} w={0.7} d={0.7} z0={h} h={44} civic />
      <circle className="mt-clock" cx={clock[0]} cy={clock[1]} r={10} />
      <line className="mt-clock-hand" x1={clock[0]} y1={clock[1]} x2={clock[0]} y2={clock[1] - 6.5} />
      <line className="mt-clock-hand" x1={clock[0]} y1={clock[1]} x2={clock[0] + 5} y2={clock[1] + 1} />
      <Tag x={cx[0]} y={cx[1] - h - 128} text="POLICY ENGINE" tone="teal" />
      <Sign
        x={front[0]}
        y={front[1] + 6}
        lines={[
          { text: 'CITY HALL', cls: 'mt-sign-title' },
          { text: 'deterministic policy engine', cls: 'mt-sign-sub' },
        ]}
      />
      <Sign
        x={cx[0]}
        y={cx[1] - h - 108}
        tone="teal"
        lines={[{ text: '“a model can be argued into yes;', cls: 'mt-sign-quote' }, { text: 'the table cannot”', cls: 'mt-sign-quote' }]}
      />
    </g>
  )
}

function RecordsHall({ onOpen }: { onOpen: () => void }) {
  const { u, v, w, d } = RECORDS_B
  const h = 2 * FLOOR_H
  const front = P(u + w / 2, v + d + 0.55)
  const shelves: React.ReactNode[] = []
  for (let z = 5; z < h; z += 5.5) {
    const a = P(u + 0.08, v + d, z)
    const b = P(u + w - 0.08, v + d, z)
    shelves.push(<line key={z} className="mt-shelf" x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} />)
  }
  return (
    <g
      className="mt-bldg"
      role="button"
      tabIndex={0}
      aria-label="Records Hall — attested evidence bundles, diffs, tests and the inspection certificate. Opens the Records Hall district."
      onClick={onOpen}
      onKeyDown={actKeys(onOpen)}
    >
      <Faces u={u} v={v} w={w} d={d} h={h} />
      {shelves}
      {windows({ u, v, w, d, z0: 0, floors: 2, cols: 3, lit: 6, side: 'right' }).map((wn) => (
        <polygon key={wn.key} className={wn.cls} points={wn.points} />
      ))}
      <polygon
        className="mt-door"
        points={poly([P(u + w, v + d * 0.4, 0), P(u + w, v + d * 0.6, 0), P(u + w, v + d * 0.6, 15), P(u + w, v + d * 0.4, 15)])}
      />
      <Sign
        x={front[0]}
        y={front[1] + 6}
        lines={[
          { text: 'RECORDS HALL', cls: 'mt-sign-title' },
          { text: 'evidence bundles', cls: 'mt-sign-sub' },
        ]}
      />
    </g>
  )
}

function RepairWorks({ onOpen }: { onOpen: () => void }) {
  const { u, v, w, d } = REPAIR_B
  const h = 40
  const front = P(u + w / 2, v + d + 0.55)
  const teeth: React.ReactNode[] = []
  const seg = w / 3
  for (let i = 0; i < 3; i++) {
    teeth.push(
      <polygon
        key={i}
        className="mt-tooth"
        points={poly([P(u + i * seg, v, h), P(u + (i + 0.55) * seg, v, h + 13), P(u + (i + 1) * seg, v, h)])}
      />,
    )
  }
  return (
    <g
      className="mt-bldg"
      role="button"
      tabIndex={0}
      aria-label="Repair Works — the recovery workshop: incident reports, reconciliation checklists, repair invoices, spare-parts bins. Opens the Repair Works district."
      onClick={onOpen}
      onKeyDown={actKeys(onOpen)}
    >
      <Faces u={u} v={v} w={w} d={d} h={h} />
      {teeth}
      {windows({ u, v, w, d, z0: 0, floors: 1, cols: 4, lit: 3, side: 'right' }).map((wn) => (
        <polygon key={wn.key} className={wn.cls} points={wn.points} />
      ))}
      <Sign
        x={front[0]}
        y={front[1] + 6}
        lines={[
          { text: 'REPAIR WORKS', cls: 'mt-sign-title' },
          { text: 'recovery workshop', cls: 'mt-sign-sub' },
        ]}
      />
    </g>
  )
}

function PermitDesk({ onOpen }: { onOpen: () => void }) {
  const { u, v, w, d } = PERMIT_B
  const h = 34
  const front = P(u + w / 2, v + d + 0.55)
  const poleBase = P(u + w / 2, v + d / 2, h)
  const poleTop = P(u + w / 2, v + d / 2, h + 34)
  return (
    <g
      className="mt-bldg"
      role="button"
      tabIndex={0}
      aria-label="Permit Desk — mandates, policy profiles, capability list and trust notices. Opens the Permit Desk district."
      onClick={onOpen}
      onKeyDown={actKeys(onOpen)}
    >
      <Faces u={u} v={v} w={w} d={d} h={h} />
      <polygon
        className="mt-awning"
        points={poly([P(u - 0.05, v + d, 26), P(u + w + 0.05, v + d, 26), P(u + w + 0.05, v + d + 0.55, 21), P(u - 0.05, v + d + 0.55, 21)])}
      />
      <line className="mt-pole" x1={poleBase[0]} y1={poleBase[1]} x2={poleTop[0]} y2={poleTop[1]} />
      <polygon className="mt-flag" points={poly([poleTop, [poleTop[0] + 22, poleTop[1] + 6], [poleTop[0], poleTop[1] + 13]])} />
      <Sign
        x={front[0]}
        y={front[1] + 14}
        lines={[
          { text: 'PERMIT DESK', cls: 'mt-sign-title' },
          { text: 'mandates & authority', cls: 'mt-sign-sub' },
        ]}
      />
    </g>
  )
}

// ── The pinned zoning violation notice (its own interactive element) ────────

function ViolationNotice({ onOpen }: { onOpen: () => void }) {
  const lot = LOTS['run-91bd0e']
  // pinned low over the excavator's own pad — floating it higher (z=108) drifted
  // the paper over the primary tower's bbox center, stealing its center-clicks
  const anchor = P(lot.u - 0.1, lot.v + 0.75, 46)
  return (
    <g
      className="mt-notice"
      role="button"
      tabIndex={0}
      aria-label="Zoning violation notice — pinned to the stopped excavator of run-91bd0e. Risk 0.92, journaled before decision, no model consulted. Activate to read the exact rule text."
      onClick={onOpen}
      onKeyDown={actKeys(onOpen)}
    >
      <g transform={`translate(${anchor[0].toFixed(1)},${anchor[1].toFixed(1)}) rotate(-7)`}>
        <circle className="mt-notice-pin" cx={26} cy={-4} r={4.5} />
        <rect className="mt-notice-paper" x={0} y={0} width={54} height={64} rx={2} />
        <rect className="mt-notice-line" x={6} y={12} width={42} height={3} />
        <rect className="mt-notice-line" x={6} y={21} width={34} height={3} />
        <rect className="mt-notice-line mt-notice-line--orange" x={6} y={30} width={40} height={3} />
        <rect className="mt-notice-line" x={6} y={39} width={28} height={3} />
        <rect className="mt-notice-line" x={6} y={48} width={38} height={3} />
      </g>
    </g>
  )
}

// ── Camera ──────────────────────────────────────────────────────────────────

interface Cam {
  x: number
  y: number
  k: number
}

const clampCam = (c: Cam): Cam => {
  const k = Math.min(3.2, Math.max(0.55, c.k))
  const x = Math.min(VB.w - 160, Math.max(-(VB.w * k) + 160, c.x))
  const y = Math.min(VB.h - 120, Math.max(-(VB.h * k) + 120, c.y))
  return { x, y, k }
}

// ── The district ────────────────────────────────────────────────────────────

export function MapChapter() {
  const { openPermit, openRun, openNotice } = useMt()
  const reduced = useReducedMotion()
  const [cam, setCam] = useState<Cam>({ x: 0, y: 0, k: 1 })
  const [hoverStop, setHoverStop] = useState<number | null>(null)
  const [dragging, setDragging] = useState(false)
  const svgRef = useRef<SVGSVGElement>(null)
  const frameRef = useRef<HTMLDivElement>(null)
  const dragRef = useRef<{ sx: number; sy: number; cam: Cam; moved: number } | null>(null)
  const movedRef = useRef(0)

  const zoomAt = useCallback((sx: number, sy: number, factor: number) => {
    setCam((c) => {
      const k2 = Math.min(3.2, Math.max(0.55, c.k * factor))
      const px = (sx - c.x) / c.k
      const py = (sy - c.y) / c.k
      return clampCam({ k: k2, x: sx - k2 * px, y: sy - k2 * py })
    })
  }, [])

  // ctrl + wheel to zoom (non-passive so we can preventDefault)
  useEffect(() => {
    const svg = svgRef.current
    if (!svg) return
    const onWheel = (e: WheelEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return
      e.preventDefault()
      const ctm = svg.getScreenCTM()
      if (!ctm) return
      const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(ctm.inverse())
      zoomAt(p.x, p.y, e.deltaY < 0 ? 1.15 : 1 / 1.15)
    }
    svg.addEventListener('wheel', onWheel, { passive: false })
    return () => svg.removeEventListener('wheel', onWheel)
  }, [zoomAt])

  // drag to pan — window listeners so the pointer can leave the svg
  useEffect(() => {
    if (!dragging) return
    const onMove = (e: PointerEvent) => {
      const d = dragRef.current
      const svg = svgRef.current
      if (!d || !svg) return
      const dx = e.clientX - d.sx
      const dy = e.clientY - d.sy
      d.moved = Math.max(d.moved, Math.abs(dx) + Math.abs(dy))
      const rect = svg.getBoundingClientRect()
      const s = Math.min(rect.width / VB.w, rect.height / VB.h) || 1
      setCam((c) => clampCam({ ...c, x: d.cam.x + dx / s, y: d.cam.y + dy / s }))
    }
    const onUp = () => {
      movedRef.current = dragRef.current?.moved ?? 0
      dragRef.current = null
      setDragging(false)
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
    return () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
    }
  }, [dragging])

  const onPointerDown = (e: React.PointerEvent<SVGSVGElement>) => {
    if (e.button !== 0) return
    dragRef.current = { sx: e.clientX, sy: e.clientY, cam, moved: 0 }
    movedRef.current = 0
    setDragging(true)
  }

  const onFrameKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const step = e.shiftKey ? 180 : 60
    switch (e.key) {
      case 'ArrowLeft':
        e.preventDefault()
        setCam((c) => clampCam({ ...c, x: c.x + step }))
        break
      case 'ArrowRight':
        e.preventDefault()
        setCam((c) => clampCam({ ...c, x: c.x - step }))
        break
      case 'ArrowUp':
        e.preventDefault()
        setCam((c) => clampCam({ ...c, y: c.y + step }))
        break
      case 'ArrowDown':
        e.preventDefault()
        setCam((c) => clampCam({ ...c, y: c.y - step }))
        break
      case '+':
      case '=':
        e.preventDefault()
        zoomAt(VB.w / 2, VB.h / 2, 1.3)
        break
      case '-':
        e.preventDefault()
        zoomAt(VB.w / 2, VB.h / 2, 1 / 1.3)
        break
      case '0':
        e.preventDefault()
        setCam({ x: 0, y: 0, k: 1 })
        break
      default:
        break
    }
  }

  const camStyle: CSSProperties = {
    transform: `translate(${cam.x.toFixed(1)}px, ${cam.y.toFixed(1)}px) scale(${cam.k.toFixed(3)})`,
    transition: reduced ? 'none' : 'transform 250ms cubic-bezier(0.25, 0.8, 0.35, 1)',
  }

  const runOf = (id: string): Run => RUNS.find((r) => r.id === id) ?? primary
  const openRunPermit = (id: string) => {
    if (movedRef.current > 6) return
    openPermit(id)
  }
  const go = (district: 'records' | 'repair' | 'permit') => {
    if (movedRef.current > 6) return
    openRun(primary.id, district)
  }

  const parked = STOPS[STOPS.length - 1]
  const hovered = hoverStop != null ? STOPS[hoverStop] : null

  const caption =
    hovered != null
      ? `Stop ${hovered.ev.seq} · ${hovered.ev.event_type} · ${fmtTime(hovered.ev.recorded_at)} — ${hovered.ev.summary}`
      : 'Hover, focus or activate a stop to inspect its ledger event. Stops follow the primary run in ledger order.'

  const buildingsSr = useMemo(
    () => (
      <nav className="mt-sr" aria-label="City buildings — text navigation">
        <ul>
          {RUNS.map((r) => (
            <li key={r.id}>
              <button type="button" onClick={() => openPermit(r.id)}>
                {r.id} — {r.label} ({r.status}, {verifyStateOf(r)}). Open the permit file.
              </button>
            </li>
          ))}
          <li>
            <button type="button" onClick={openNotice}>
              Zoning violation notice — run-91bd0e, risk 0.92. Read the exact rule text.
            </button>
          </li>
          <li>
            <button type="button" onClick={() => openRun(primary.id, 'permit')}>
              City Hall — the deterministic policy engine. Go to the Permit Desk.
            </button>
          </li>
          <li>
            <button type="button" onClick={() => openRun(primary.id, 'records')}>
              Records Hall — evidence. Enter the hall.
            </button>
          </li>
          <li>
            <button type="button" onClick={() => openRun(primary.id, 'repair')}>
              Repair Works — recovery. Enter the workshop.
            </button>
          </li>
          <li>
            <button type="button" onClick={() => openRun(primary.id, 'permit')}>
              Permit Desk — mandates and authority.
            </button>
          </li>
        </ul>
      </nav>
    ),
    [openPermit, openNotice, openRun],
  )

  return (
    <div className="mt-chapter">
      <ChapterHead
        code="D1"
        title="The Map"
        lead={
          <>
            Five runs stand in the Automation Quarter — height ∝ duration_ms, footprint = scope, windows lit per completed
            phase. The tram line carries the primary run's ledger in order; City Hall decides, it cannot be argued with.
            Click a building to open its permit file.
          </>
        }
      />
      <div className="mt-map-layout">
        <div className="mt-map-col">
          <div className="mt-toolbar">
            <div className="mt-toolbar-btns">
              <button
                type="button"
                className="mt-tool-btn"
                aria-label="Zoom out"
                onClick={() => zoomAt(VB.w / 2, VB.h / 2, 1 / 1.3)}
              >
                −
              </button>
              <button
                type="button"
                className="mt-tool-btn"
                aria-label="Zoom in"
                onClick={() => zoomAt(VB.w / 2, VB.h / 2, 1.3)}
              >
                +
              </button>
              <button
                type="button"
                className="mt-tool-btn mt-tool-btn--wide"
                onClick={() => setCam({ x: 0, y: 0, k: 1 })}
              >
                Reset view
              </button>
            </div>
            <span className="mt-mono mt-zoom">{Math.round(cam.k * 100)}%</span>
            <span className="mt-toolbar-hint">drag to pan · ctrl + scroll to zoom · arrow keys pan · 0 resets</span>
          </div>

          <div
            ref={frameRef}
            className={`mt-map-frame${dragging ? ' is-dragging' : ''}`}
            tabIndex={0}
            role="region"
            aria-label="Isometric city map. Arrow keys pan, plus and minus zoom, zero resets. Buildings and tram stops are reachable with Tab."
            onKeyDown={onFrameKeyDown}
          >
            <svg
              ref={svgRef}
              className="mt-map"
              viewBox={`0 0 ${VB.w} ${VB.h}`}
              onPointerDown={onPointerDown}
              role="group"
              aria-label="Agent Metropolis — isometric city of the five seeded runs"
            >
              <g className="mt-cam" style={camStyle}>
                {/* ground + streets */}
                <polygon className="mt-ground" points={poly([P(0.3, 0.05), P(21.9, 0.05), P(21.9, 10.4), P(0.3, 10.4)])} />
                <polygon className="mt-street" points={poly([P(12.4, 0.05), P(12.9, 0.05), P(12.9, 10.4), P(12.4, 10.4)])} />
                <polygon className="mt-street" points={poly([P(0.3, 4.1), P(21.9, 4.1), P(21.9, 4.5), P(0.3, 4.5)])} />
                <polygon className="mt-street" points={poly([P(0.3, 7.9), P(21.9, 7.9), P(21.9, 8.35), P(0.3, 8.35)])} />
                <line className="mt-dash" x1={P(12.65, 0.2)[0]} y1={P(12.65, 0.2)[1]} x2={P(12.65, 10.3)[0]} y2={P(12.65, 10.3)[1]} />
                <line className="mt-dash" x1={P(0.5, 4.3)[0]} y1={P(0.5, 4.3)[1]} x2={P(21.7, 4.3)[0]} y2={P(21.7, 4.3)[1]} />
                <line className="mt-dash" x1={P(0.5, 8.12)[0]} y1={P(0.5, 8.12)[1]} x2={P(21.7, 8.12)[0]} y2={P(21.7, 8.12)[1]} />

                {/* district ground labels */}
                <text className="mt-gnd-label" transform={`translate(${P(5.0, 4.31)[0].toFixed(1)},${P(5.0, 4.31)[1].toFixed(1)}) rotate(30)`}>
                  AUTOMATION QUARTER
                </text>
                <text className="mt-gnd-label" transform={`translate(${P(12.67, 6.6)[0].toFixed(1)},${P(12.67, 6.6)[1].toFixed(1)}) rotate(-30)`}>
                  CIVIC CENTER
                </text>

                {/* tram line — the primary run's ledger */}
                <path id="mt-tram-path" className="mt-tram-line" d={TRAM_D} />

                {/* construction pads + fences */}
                {Object.values(LOTS).map((lot) => (
                  <polygon
                    key={`pad-${lot.id}`}
                    className="mt-pad"
                    points={poly([P(lot.u - 0.22, lot.v - 0.22), P(lot.u + lot.w + 0.22, lot.v - 0.22), P(lot.u + lot.w + 0.22, lot.v + lot.d + 0.22), P(lot.u - 0.22, lot.v + lot.d + 0.22)])}
                  />
                ))}
                {Object.values(LOTS).map((lot) => (
                  <Fence key={`fence-${lot.id}`} lot={lot} />
                ))}

                {/* buildings — painter's order, far to near */}
                <PrimaryTower run={runOf('run-7f3a2c')} lot={LOTS['run-7f3a2c']} onOpen={() => openRunPermit('run-7f3a2c')} />
                <StoppedExcavator run={runOf('run-91bd0e')} lot={LOTS['run-91bd0e']} onOpen={() => openRunPermit('run-91bd0e')} />
                <InterruptedSite run={runOf('run-c447a1')} lot={LOTS['run-c447a1']} onOpen={() => openRunPermit('run-c447a1')} reduced={reduced} />
                <IncompleteBuilding run={runOf('run-e8d92b')} lot={LOTS['run-e8d92b']} onOpen={() => openRunPermit('run-e8d92b')} />
                <FoggedBuilding run={runOf('run-5b6f30')} lot={LOTS['run-5b6f30']} onOpen={() => openRunPermit('run-5b6f30')} />
                <CityHall onOpen={() => go('permit')} />
                <PermitDesk onOpen={() => go('permit')} />
                <RecordsHall onOpen={() => go('records')} />
                <RepairWorks onOpen={() => go('repair')} />

                {/* the pinned violation notice */}
                <ViolationNotice onOpen={() => { if (movedRef.current <= 6) openNotice() }} />

                {/* tram stops 1..30 — ledger order */}
                {STOPS.map((s, i) => {
                  const major = s.ev.seq === 1 || s.ev.seq % 5 === 0
                  const dx = s.x - VB.w / 2
                  const dy = s.y - VB.h / 2
                  const len = Math.hypot(dx, dy) || 1
                  const ox = (dx / len) * (major ? 21 : 0)
                  const oy = (dy / len) * (major ? 21 : 0)
                  return (
                    <g
                      key={s.ev.event_id}
                      className={`mt-stop${hoverStop === i ? ' is-hover' : ''}`}
                      role="button"
                      tabIndex={0}
                      aria-label={`Tram stop ${s.ev.seq} of 30 — ${s.ev.event_type} at ${fmtTime(s.ev.recorded_at)}. Activate to open the event in the permit drawer.`}
                      onClick={() => {
                        if (movedRef.current > 6) return
                        openPermit(primary.id, s.ev.event_id)
                      }}
                      onKeyDown={actKeys(() => openPermit(primary.id, s.ev.event_id))}
                      onMouseEnter={() => setHoverStop(i)}
                      onMouseLeave={() => setHoverStop((h) => (h === i ? null : h))}
                      onFocus={() => setHoverStop(i)}
                      onBlur={() => setHoverStop((h) => (h === i ? null : h))}
                    >
                      <circle className="mt-stop-hit" cx={s.x} cy={s.y} r={15} />
                      <circle className="mt-stop-dot" cx={s.x} cy={s.y} r={major ? 8 : 6.5} />
                      {major && (
                        <text className="mt-stop-num" x={s.x + ox} y={s.y + oy + 3.5} textAnchor="middle">
                          {s.ev.seq}
                        </text>
                      )}
                    </g>
                  )
                })}

                {/* the tram itself — glides the circuit in 24 s; parked when reduced */}
                {reduced ? (
                  <g transform={`translate(${parked.x.toFixed(1)},${parked.y.toFixed(1)}) rotate(${parked.angle.toFixed(1)})`}>
                    <TramBody />
                  </g>
                ) : (
                  <g className="mt-tram" aria-hidden="true">
                    <TramBody />
                    <animateMotion dur="24s" repeatCount="indefinite" rotate="auto">
                      <mpath href="#mt-tram-path" />
                    </animateMotion>
                  </g>
                )}

                {/* hover tooltip for the focused stop */}
                {hovered != null && (
                  <g
                    className="mt-tip"
                    transform={`translate(${Math.min(1105, Math.max(95, hovered.x - 115)).toFixed(1)},${(hovered.y < 240 ? hovered.y + 30 : hovered.y - 74).toFixed(1)})`}
                  >
                    <rect width={230} height={56} rx={3} />
                    <text x={10} y={19} className="mt-tip-title">
                      STOP {hovered.ev.seq} · {hovered.ev.event_type}
                    </text>
                    <text x={10} y={36} className="mt-tip-time">
                      {fmtTime(hovered.ev.recorded_at)}
                    </text>
                    <text x={10} y={50} className="mt-tip-hint">
                      click to open in the permit drawer
                    </text>
                  </g>
                )}
              </g>
            </svg>
          </div>

          {/* tram strip — same ledger, text-first */}
          <div className="mt-tram-strip-wrap">
            <p className="mt-tram-strip-label">
              Tram line — the {primary.id} ledger, stops 1–30 in ledger order
              <span className="mt-tram-strip-note"> {FLOOR_SCALE_NOTE} · lit windows = phases done</span>
            </p>
            <div className="mt-scroll mt-tram-scroll" tabIndex={0} role="region" aria-label="Tram stops 1 to 30, ledger order">
              <div className="mt-tram-strip" role="group" aria-label="Tram stops">
                {STOPS.map((s, i) => (
                  <button
                    key={s.ev.event_id}
                    type="button"
                    className={`mt-tram-chip${hoverStop === i ? ' is-hover' : ''}`}
                    aria-label={`Stop ${s.ev.seq} — ${s.ev.event_type} at ${fmtTime(s.ev.recorded_at)}`}
                    onMouseEnter={() => setHoverStop(i)}
                    onMouseLeave={() => setHoverStop((h) => (h === i ? null : h))}
                    onFocus={() => setHoverStop(i)}
                    onBlur={() => setHoverStop((h) => (h === i ? null : h))}
                    onClick={() => openPermit(primary.id, s.ev.event_id)}
                  >
                    {s.ev.seq}
                  </button>
                ))}
              </div>
            </div>
            <p className="mt-tram-caption" aria-live="polite">
              {caption}
            </p>
          </div>

          {buildingsSr}
        </div>

        {/* ── Legend / directory ──────────────────────────────────────── */}
        <aside className="mt-legend" aria-label="City legend and directory">
          <section className="mt-leg-sec">
            <h2 className="mt-leg-h">Reading the city</h2>
            <ul className="mt-leg-list">
              <li>
                <span className="mt-leg-k">Height</span> {FLOOR_SCALE_NOTE}
              </li>
              <li>
                <span className="mt-leg-k">Windows</span> lit count = phases completed
              </li>
              <li>
                <span className="mt-leg-k">Footprint</span> sandbox scope — memory, cores, jail
              </li>
              <li>
                <span className="mt-leg-k">Fence</span> containment: subprocess/PROCESS · network denied
              </li>
              <li>
                <span className="mt-leg-k">Tram</span> teal line = {primary.id} ledger, stops 1–30
              </li>
              <li>
                <span className="mt-leg-k">Fog</span> survey pending — UNKNOWN_OUTCOME is not failure
              </li>
            </ul>
          </section>

          <section className="mt-leg-sec">
            <h2 className="mt-leg-h">District directory</h2>
            <ul className="mt-dir">
              <li>
                <div className="mt-dir-row">
                  <span className="mt-dir-name">City Hall</span>
                  <span className="mt-chip mt-chip--teal">deterministic</span>
                </div>
                <p className="mt-dir-note">The policy engine: “a model can be argued into yes; the table cannot.”</p>
              </li>
              <li>
                <button type="button" className="mt-dir-btn" onClick={() => openRun(primary.id, 'records')}>
                  Records Hall <span className="mt-dir-arrow">→</span>
                </button>
                <p className="mt-dir-note">Evidence bundles, blueprints, filing rows, inspection certificates.</p>
              </li>
              <li>
                <button type="button" className="mt-dir-btn" onClick={() => openRun(primary.id, 'repair')}>
                  Repair Works <span className="mt-dir-arrow">→</span>
                </button>
                <p className="mt-dir-note">Incident reports, reconciliation, repair invoices, spare-parts bins.</p>
              </li>
              <li>
                <button type="button" className="mt-dir-btn" onClick={() => openRun(primary.id, 'permit')}>
                  Permit Desk <span className="mt-dir-arrow">→</span>
                </button>
                <p className="mt-dir-note">Mandates, policy profiles, capability list, trust notices.</p>
              </li>
            </ul>
          </section>

          <section className="mt-leg-sec">
            <h2 className="mt-leg-h">Attention queue</h2>
            <ul className="mt-att-list">
              {ATTENTION.map((a) => (
                <li key={a.id}>
                  <button type="button" className="mt-att" onClick={() => a.run_id && openPermit(a.run_id)}>
                    <span className={`mt-att-sev mt-att-sev--${a.severity}`}>{a.severity}</span>
                    <span className="mt-att-title">{a.title}</span>
                    <span className="mt-mono mt-att-time">{fmtClock(a.at)}Z</span>
                  </button>
                </li>
              ))}
            </ul>
          </section>

          <section className="mt-leg-sec">
            <h2 className="mt-leg-h">Workspaces</h2>
            <ul className="mt-ws-list">
              {WORKSPACES.map((w) => (
                <li key={w.path} className="mt-ws">
                  <span className="mt-ws-label">{w.label}</span>
                  <span className="mt-mono mt-ws-path">{w.path}</span>
                  <span className="mt-ws-meta">
                    {w.runs} runs · {w.open_attention} open attention
                  </span>
                </li>
              ))}
            </ul>
          </section>

          <section className="mt-leg-sec">
            <h2 className="mt-leg-h">City staff</h2>
            <ul className="mt-agent-list">
              {AGENTS.map((a) => (
                <li key={a.role} className="mt-agent">
                  <span className="mt-agent-role">{a.role}</span>
                  <span className={`mt-chip mt-chip--${a.kind === 'deterministic' ? 'teal' : a.kind === 'observer' ? 'ink' : 'dim'}`}>
                    {a.kind}
                  </span>
                  <span className="mt-agent-desc">{a.description}</span>
                </li>
              ))}
            </ul>
          </section>
        </aside>
      </div>
    </div>
  )
}

function TramBody() {
  return (
    <g>
      <rect className="mt-tram-body" x={-14} y={-7} width={28} height={14} rx={3.5} />
      <rect className="mt-tram-win" x={-10} y={-3.5} width={5} height={4.5} />
      <rect className="mt-tram-win" x={-2.5} y={-3.5} width={5} height={4.5} />
      <rect className="mt-tram-win" x={5} y={-3.5} width={5} height={4.5} />
      <line className="mt-tram-stripe" x1={-14} y1={4.5} x2={14} y2={4.5} />
    </g>
  )
}
