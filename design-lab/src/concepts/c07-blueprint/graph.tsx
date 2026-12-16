// ─────────────────────────────────────────────────────────────────────────────
// Concept 07 · Blueprint Engineering World — the drawing itself
//
// Pure SVG renderers for one sheet: grid + frame + registration marks, the
// timeline dimension, boundary polygons, causal edges with signal pulses,
// hand-positioned nodes, handwritten annotations, the engineering title block,
// and the minimap. No graph library — orthogonal routes are computed here.
// ─────────────────────────────────────────────────────────────────────────────

import { memo, type KeyboardEvent as ReactKeyboardEvent, type MutableRefObject } from 'react'

import type { Run } from '../../data/types'
import {
  fmtDur, tierTag,
  type DecisionChoice, type GAnnotation, type GEdge, type GNode, type GRegion,
  type Sheet, type Side, type Tone, FRAME, TIMELINE_Y, WORLD,
} from './layout'

// ── Small helpers ────────────────────────────────────────────────────────────

const cx = (...xs: Array<string | false | undefined | null>) => xs.filter(Boolean).join(' ')

export interface View {
  x: number
  y: number
  k: number
}

export const DECISION_LABELS: Record<DecisionChoice, string> = {
  inspect: 'INSPECT WORKSPACE',
  discard: 'DISCARD WORKSPACE',
  escalate: 'ESCALATE',
}

interface Pt {
  x: number
  y: number
}

const STUB = 18 // reference maximum; routes use adaptive stubs below

function anchor(n: GNode, side: Side): { p: Pt; d: Pt } {
  switch (side) {
    case 'l': return { p: { x: n.x, y: n.y + n.h / 2 }, d: { x: -1, y: 0 } }
    case 'r': return { p: { x: n.x + n.w, y: n.y + n.h / 2 }, d: { x: 1, y: 0 } }
    case 't': return { p: { x: n.x + n.w / 2, y: n.y }, d: { x: 0, y: -1 } }
    case 'b': return { p: { x: n.x + n.w / 2, y: n.y + n.h }, d: { x: 0, y: 1 } }
  }
}

/** Orthogonal circuit-style route between two node ports. */
export function routePoints(a: GNode, b: GNode, fa: Side, fb: Side): Pt[] {
  const A = anchor(a, fa)
  const B = anchor(b, fb)
  const dist = Math.hypot(B.p.x - A.p.x, B.p.y - A.p.y)
  // straight wire when the ports already face each other on one axis
  const aligned =
    (fa === 'r' && fb === 'l' && Math.abs(A.p.y - B.p.y) < 1.5 && B.p.x >= A.p.x) ||
    (fa === 'l' && fb === 'r' && Math.abs(A.p.y - B.p.y) < 1.5 && B.p.x <= A.p.x) ||
    (fa === 'b' && fb === 't' && Math.abs(A.p.x - B.p.x) < 1.5 && B.p.y >= A.p.y) ||
    (fa === 't' && fb === 'b' && Math.abs(A.p.x - B.p.x) < 1.5 && B.p.y <= A.p.y)
  if (aligned) return [{ ...A.p }, { ...B.p }]
  const stub = Math.min(18, Math.max(6, dist / 2 - 4))
  const s1 = { x: A.p.x + A.d.x * stub, y: A.p.y + A.d.y * stub }
  const s2 = { x: B.p.x + B.d.x * stub, y: B.p.y + B.d.y * stub }
  const pts: Pt[] = [{ ...A.p }, s1]
  if (A.d.x !== 0) {
    if (B.d.x !== 0) {
      const midX = (s1.x + s2.x) / 2
      pts.push({ x: midX, y: s1.y }, { x: midX, y: s2.y })
    } else {
      pts.push({ x: s2.x, y: s1.y })
    }
  } else {
    if (B.d.y !== 0) {
      const midY = (s1.y + s2.y) / 2
      pts.push({ x: s1.x, y: midY }, { x: s2.x, y: midY })
    } else {
      pts.push({ x: s1.x, y: s2.y })
    }
  }
  pts.push(s2, { ...B.p })
  return pts
}

function roundedPath(pts: Pt[], r = 10): string {
  if (pts.length < 2) return ''
  let d = `M ${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)}`
  for (let i = 1; i < pts.length - 1; i++) {
    const prev = pts[i - 1]
    const cur = pts[i]
    const next = pts[i + 1]
    const d1 = Math.hypot(cur.x - prev.x, cur.y - prev.y)
    const d2 = Math.hypot(next.x - cur.x, next.y - cur.y)
    const rr = Math.min(r, d1 / 2, d2 / 2)
    if (rr < 0.6) {
      d += ` L ${cur.x.toFixed(1)} ${cur.y.toFixed(1)}`
      continue
    }
    const pA = { x: cur.x + ((prev.x - cur.x) * rr) / d1, y: cur.y + ((prev.y - cur.y) * rr) / d1 }
    const pB = { x: cur.x + ((next.x - cur.x) * rr) / d2, y: cur.y + ((next.y - cur.y) * rr) / d2 }
    d += ` L ${pA.x.toFixed(1)} ${pA.y.toFixed(1)} Q ${cur.x.toFixed(1)} ${cur.y.toFixed(1)} ${pB.x.toFixed(1)} ${pB.y.toFixed(1)}`
  }
  const last = pts[pts.length - 1]
  d += ` L ${last.x.toFixed(1)} ${last.y.toFixed(1)}`
  return d
}

/** Point at half the polyline's arc length — where edge labels sit. */
function midPoint(pts: Pt[]): Pt {
  let total = 0
  const segs: number[] = []
  for (let i = 1; i < pts.length; i++) {
    const len = Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y)
    segs.push(len)
    total += len
  }
  let acc = 0
  for (let i = 0; i < segs.length; i++) {
    if (acc + segs[i] >= total / 2) {
      const t = (total / 2 - acc) / (segs[i] || 1)
      return {
        x: pts[i].x + (pts[i + 1].x - pts[i].x) * t,
        y: pts[i].y + (pts[i + 1].y - pts[i].y) * t,
      }
    }
    acc += segs[i]
  }
  return pts[Math.floor(pts.length / 2)]
}

/** Deterministic jagged perimeter for the crash symbol. */
function jaggedPoints(w: number, h: number): string {
  const corners: [Pt, Pt][] = [
    [{ x: 0, y: 0 }, { x: w, y: 0 }],
    [{ x: w, y: 0 }, { x: w, y: h }],
    [{ x: w, y: h }, { x: 0, y: h }],
    [{ x: 0, y: h }, { x: 0, y: 0 }],
  ]
  const pts: Pt[] = []
  let k = 0
  for (const [a, b] of corners) {
    const len = Math.hypot(b.x - a.x, b.y - a.y)
    const dx = (b.x - a.x) / len
    const dy = (b.y - a.y) / len
    const n = Math.max(2, Math.round(len / 26))
    for (let i = 0; i < n; i++) {
      const t = i / n
      const off = k % 2 === 0 ? 5 : -5
      pts.push({ x: a.x + (b.x - a.x) * t - dy * off, y: a.y + (b.y - a.y) * t + dx * off })
      k++
    }
  }
  return pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ')
}

// ── Node aria labels — the drawing, spoken ───────────────────────────────────

const KIND_NAMES: Record<GNode['kind'], string> = {
  mandate: 'Mandate block',
  gate: 'Policy gate',
  stage: 'Stage',
  tool: 'Tool call',
  evidence: 'Evidence',
  verify: 'Verification seal',
  proposal: 'Proposed action',
  denied: 'Denied terminal',
  crash: 'Crash',
  checkpoint: 'Checkpoint',
  unknown: 'Unknown outcome',
  recon: 'Reconciliation step',
  compensation: 'Compensation action',
  registry: 'Mandate registry',
  decision: 'Decision callout',
  'decision-opt': 'Decision option',
  flag: 'Attention flag',
}

export function nodeAria(node: GNode, run: Run): string {
  const kind = KIND_NAMES[node.kind]
  switch (node.kind) {
    case 'tool': {
      const c = run.toolCalls.find((t) => t.id === node.callId)
      return c
        ? `${kind}: ${c.label}. ${tierTag(c)}, outcome ${c.outcome}. ${c.summary}`
        : `${kind}: ${node.label}`
    }
    case 'gate':
    case 'proposal':
    case 'denied': {
      const p = run.policy.find((d) => d.id === node.policyId)
      return p
        ? `${kind}: ${node.label}. ${p.decision}, risk ${p.risk_score}. ${p.reason}`
        : `${kind}: ${node.label}. ${node.sub ?? ''}`
    }
    case 'stage':
      return `${kind}: ${node.label}${node.badge ? `, ${node.badge} folded` : ''}. ${node.sub ?? ''}`
    case 'evidence':
      return `${kind}: ${node.label}. ${node.sub ?? ''}`
    case 'verify': {
      const v = run.bundle?.verification
      return v
        ? `${kind}. State ${v.state}, ${v.checks.filter((c) => c.ok).length} of ${v.checks.length} checks passed.`
        : `${kind}.`
    }
    case 'checkpoint': {
      const c = run.recovery?.checkpoints.find((x) => x.id === node.checkpointId)
      return c ? `${kind} ${c.id} at ${c.at}. ${c.note}` : `${kind}: ${node.label}`
    }
    case 'crash': {
      const cr = run.recovery?.crash
      return cr
        ? `${kind}: ${cr.state}${cr.signal ? `, ${cr.signal}` : ''}${cr.killed_reason ? `, killed for ${cr.killed_reason}` : ''}. ${cr.note}`
        : `${kind}: ${node.label}`
    }
    case 'recon': {
      const step = run.recovery?.reconciliation[(node.number ?? 1) - 1]
      return `${kind} ${node.number}: ${step ?? node.label}`
    }
    case 'compensation': {
      const i = node.id === 'comp-2' ? 1 : 0
      const action = run.recovery?.compensation?.actions[i]
      const status = run.recovery?.compensation?.statuses[i]
      return `${kind}: ${action ?? node.sub}. Status ${status ?? 'unknown'} — a new action, not an undo.`
    }
    case 'registry':
      return `${kind}: all mandates with basis. Inferred basis is recorded as evidence that authority was NOT explicitly granted.`
    case 'flag':
      return `Attention flag: ${node.sub ?? node.label}. Opens the attention item.`
    case 'decision':
      return `${kind}: ${node.label}. ${node.sub ?? ''}`
    case 'decision-opt':
      return `Decision option: ${node.label}. Records a mock decision.`
    default:
      return `${kind}: ${node.label}. ${node.sub ?? ''}`
  }
}

function nodeTooltip(node: GNode, run: Run): string {
  if (node.kind === 'tool') {
    const c = run.toolCalls.find((t) => t.id === node.callId)
    if (c) return `${c.tool} — ${tierTag(c)}\n${c.argv_or_target}`
  }
  return nodeAria(node, run)
}

// ── Sheet chrome: grid, frame, registration marks ────────────────────────────

const TONES: Tone[] = ['default', 'dim', 'deny', 'warn', 'ok']

function SheetDefs() {
  return (
    <defs>
      <pattern id="bp-grid" width={40} height={40} patternUnits="userSpaceOnUse">
        <path
          d="M 8 0 V 40 M 16 0 V 40 M 24 0 V 40 M 32 0 V 40 M 0 8 H 40 M 0 16 H 40 M 0 24 H 40 M 0 32 H 40"
          className="bp-grid-minor"
        />
        <path d="M 0 0 H 40 M 0 0 V 40" className="bp-grid-major" />
      </pattern>
      {TONES.map((t) => (
        <marker
          key={t}
          id={`bp-arw-${t}`}
          markerWidth={9}
          markerHeight={9}
          refX={7}
          refY={3.5}
          orient="auto"
          markerUnits="userSpaceOnUse"
        >
          <path d="M0,0 L8,3.5 L0,7 Z" className={`bp-arw bp-arw--${t}`} />
        </marker>
      ))}
      {TONES.map((t) => (
        <marker
          key={`on-${t}`}
          id={`bp-arw-on-${t}`}
          markerWidth={11}
          markerHeight={11}
          refX={8.5}
          refY={4}
          orient="auto"
          markerUnits="userSpaceOnUse"
        >
          <path d="M0,0 L9,4 L0,8 Z" className={`bp-arw bp-arw--${t} is-on`} />
        </marker>
      ))}
    </defs>
  )
}

function RegistrationMark({ x, y }: { x: number; y: number }) {
  return (
    <g className="bp-regmark">
      <circle cx={x} cy={y} r={7} />
      <path d={`M ${x - 13} ${y} H ${x + 13} M ${x} ${y - 13} V ${y + 13}`} />
    </g>
  )
}

function SheetChrome() {
  return (
    <g aria-hidden="true">
      {/* the paper */}
      <rect x={0} y={0} width={WORLD.w} height={WORLD.h} className="bp-sheet-paper" />
      <rect x={0} y={0} width={WORLD.w} height={WORLD.h} fill="url(#bp-grid)" />
      {/* sheet frame */}
      <rect x={FRAME} y={FRAME} width={WORLD.w - FRAME * 2} height={WORLD.h - FRAME * 2} className="bp-frame-outer" />
      <rect x={FRAME + 14} y={FRAME + 14} width={WORLD.w - (FRAME + 14) * 2} height={WORLD.h - (FRAME + 14) * 2} className="bp-frame-inner" />
      <RegistrationMark x={FRAME} y={FRAME} />
      <RegistrationMark x={WORLD.w - FRAME} y={FRAME} />
      <RegistrationMark x={FRAME} y={WORLD.h - FRAME} />
      <RegistrationMark x={WORLD.w - FRAME} y={WORLD.h - FRAME} />
    </g>
  )
}

// ── The timeline dimension along the top edge ────────────────────────────────

function TimelineView({ tl }: { tl: Sheet['timeline'] }) {
  const y = TIMELINE_Y
  const span = Math.max(1, tl.end - tl.start)
  const x = (t: number) => tl.x0 + ((t - tl.start) / span) * (tl.x1 - tl.x0)
  const ticks = tl.ticks
  let lastLabeled = -Infinity
  return (
    <g className="bp-timeline" aria-hidden="true">
      {/* the dimension line, arrowed at both ends */}
      <line x1={tl.x0 - 34} y1={y} x2={tl.x1 + 34} y2={y} className="bp-dimline" markerStart="url(#bp-dim-start)" markerEnd="url(#bp-dim-end)" />
      <text x={tl.x0 - 40} y={y - 12} className="bp-tl-cap" textAnchor="end">T — RUN TIMELINE</text>
      <text x={tl.x1 + 40} y={y - 12} className="bp-tl-cap" textAnchor="start">{fmtDur(tl.end - tl.start)} TOTAL</text>
      {ticks.map((tk, i) => {
        const tx = x(tk.t)
        const label = tx - lastLabeled >= 52
        if (label) lastLabeled = tx
        const prev = i > 0 ? ticks[i - 1] : null
        const durOk = prev ? tx - x(prev.t) >= 72 : false
        return (
          <g key={`${tk.label}-${tk.t}`}>
            <line x1={tx} y1={y - 7} x2={tx} y2={y + 18} className={cx('bp-tl-ext', tk.kind === 'checkpoint' && 'is-ckpt')} />
            {label && (
              <text x={tx} y={y - 13} className={cx('bp-tl-tick', tk.kind === 'checkpoint' && 'is-ckpt')} textAnchor="middle">
                {tk.label}
              </text>
            )}
            {prev && durOk && (
              <text x={(tx + x(prev.t)) / 2} y={y + 32} className="bp-tl-dur" textAnchor="middle">
                {fmtDur(tk.t - prev.t)}
              </text>
            )}
          </g>
        )
      })}
    </g>
  )
}

// ── Boundary regions (sandbox, new lineage, decision box) ────────────────────

function RegionView({ r }: { r: GRegion }) {
  return (
    <g className={cx('bp-region', r.tone === 'newlineage' && 'is-newlineage')} aria-hidden="true">
      <rect x={r.x} y={r.y} width={r.w} height={r.h} rx={16} className="bp-region-box" />
      {/* corner ticks — drafting flavor */}
      <path
        d={`M ${r.x + 10} ${r.y + 26} h -12 M ${r.x - 2} ${r.y + 26} v -12`}
        className="bp-region-tick"
      />
      <text x={r.x + 16} y={r.y - 10} className="bp-region-label">
        {r.label}
      </text>
      <text x={r.x + 16} y={r.y + 26} className="bp-region-sub">
        {r.sub}
      </text>
    </g>
  )
}

// ── Stamps ───────────────────────────────────────────────────────────────────

function Stamp({ text, cxp, cyp, w = 128, tone = 'deny' }: { text: string; cxp: number; cyp: number; w?: number; tone?: Tone }) {
  return (
    <g className={cx('bp-stamp', `bp-stamp--${tone}`)} transform={`rotate(-7 ${cxp} ${cyp})`} aria-hidden="true">
      <rect x={cxp - w / 2} y={cyp - 16} width={w} height={32} rx={3} />
      <text x={cxp} y={cyp} textAnchor="middle" dominantBaseline="middle">
        {text}
      </text>
    </g>
  )
}

// ── Node shapes ──────────────────────────────────────────────────────────────

function NodeShape({ node, run, decision }: { node: GNode; run: Run; decision: DecisionChoice | null }) {
  const { w, h } = node
  switch (node.kind) {
    case 'mandate':
    case 'registry': {
      const rowH = node.kind === 'mandate' ? (h - 34) / 4 : (h - 34) / 5
      return (
        <g>
          <rect width={w} height={h} className="bp-shape bp-fill" rx={2} />
          <line x1={0} y1={34} x2={w} y2={34} className="bp-rule" />
          <text x={14} y={23} className="bp-nt-label">{node.label}</text>
          {node.rows?.map(([k, v], i) => {
            const ry = 34 + rowH * i
            const isBasis = k === 'BASIS'
            return (
              <g key={k + i}>
                {i > 0 && <line x1={0} y1={ry} x2={w} y2={ry} className="bp-rule-dim" />}
                <text x={14} y={ry + rowH / 2 + 4} className="bp-nt-key">{k}</text>
                <text
                  x={96}
                  y={ry + rowH / 2 + 4}
                  className={cx('bp-nt-val', isBasis && v === 'INFERRED' && 'is-warn')}
                >
                  {v}
                </text>
              </g>
            )
          })}
        </g>
      )
    }
    case 'gate':
      return (
        <g>
          <polygon points={`${w / 2},0 ${w},${h / 2} ${w / 2},${h} 0,${h / 2}`} className="bp-shape bp-fill" />
          <polygon points={`${w / 2},14 ${w - 14},${h / 2} ${w / 2},${h - 14} 14,${h / 2}`} className="bp-gate-inner" />
          <text x={w / 2} y={h / 2 - 16} textAnchor="middle" className="bp-nt-label">{node.label}</text>
          {/* split the sub on its separator so neither line outruns the diamond's inscribed width */}
          {(() => {
            const parts = (node.sub ?? '').split('·').map((s) => s.trim()).filter(Boolean)
            const l1 = parts[0] ?? ''
            const l2 = parts.slice(1).join(' · ')
            return (
              <>
                <text x={w / 2} y={h / 2 + 6} textAnchor="middle" className="bp-nt-sub">{l1}</text>
                {l2 ? <text x={w / 2} y={h / 2 + 22} textAnchor="middle" className="bp-nt-sub">{l2}</text> : null}
              </>
            )
          })()}
        </g>
      )
    case 'stage':
      return (
        <g>
          <rect width={w} height={h} rx={12} className={cx('bp-shape bp-fill', node.tone && `bp-tone-${node.tone}`)} />
          <text x={w / 2} y={node.sub ? h / 2 - 4 : h / 2 + 4} textAnchor="middle" dominantBaseline="middle" className="bp-nt-label">{node.label}</text>
          {node.sub && <text x={w / 2} y={h / 2 + 18} textAnchor="middle" className="bp-nt-sub">{node.sub}</text>}
          {node.badge && (
            <g>
              <rect x={w - 66} y={6} width={60} height={18} rx={2} className="bp-badge" />
              <text x={w - 36} y={15} textAnchor="middle" dominantBaseline="middle" className="bp-badge-t">{node.badge}</text>
            </g>
          )}
        </g>
      )
    case 'tool': {
      if (w < 100) {
        // small square call node
        return (
          <g>
            <rect width={w} height={h} className={cx('bp-shape bp-fill', node.tone && `bp-tone-${node.tone}`)} rx={4} />
            <text x={w / 2} y={h / 2 + 1} textAnchor="middle" dominantBaseline="middle" className="bp-nt-tag">{node.toolTag}</text>
            {node.tone === 'deny' && <line x1={5} y1={h - 6} x2={w - 5} y2={6} className="bp-tool-x" />}
          </g>
        )
      }
      // wide observe node
      return (
        <g>
          <rect width={w} height={h} className={cx('bp-shape bp-fill', node.tone && `bp-tone-${node.tone}`)} rx={4} />
          <text x={w / 2} y={h / 2 - 7} textAnchor="middle" className="bp-nt-label">{node.label}</text>
          <text x={w / 2} y={h / 2 + 15} textAnchor="middle" className="bp-nt-sub">{node.sub}</text>
        </g>
      )
    }
    case 'evidence':
      return (
        <g>
          <rect width={w} height={h} className="bp-shape bp-fill" rx={2} />
          <rect x={5} y={5} width={w - 10} height={h - 10} className="bp-ev-inner" rx={2} />
          <text x={w / 2} y={h / 2 - 8} textAnchor="middle" className="bp-nt-label">{`EVIDENCE · ${node.label}`}</text>
          <text x={w / 2} y={h / 2 + 14} textAnchor="middle" className="bp-nt-sub">{node.sub}</text>
        </g>
      )
    case 'verify': {
      const mx = w / 2
      const my = h / 2
      const r = w / 2
      const hh = h / 2
      return (
        <g>
          <polygon
            points={`${mx - r},${my} ${mx - r * 0.55},${my - hh} ${mx + r * 0.55},${my - hh} ${mx + r},${my} ${mx + r * 0.55},${my + hh} ${mx - r * 0.55},${my + hh}`}
            className={cx('bp-shape bp-fill', node.tone && `bp-tone-${node.tone}`)}
          />
          <text x={mx} y={my - 34} textAnchor="middle" className="bp-nt-label">{node.label}</text>
          {node.stamp && <Stamp text={node.stamp} cxp={mx} cyp={my - 2} w={Math.max(110, node.stamp.length * 11)} tone={node.tone ?? 'default'} />}
          <text x={mx} y={my + hh - 20} textAnchor="middle" className="bp-nt-sub">{node.sub}</text>
        </g>
      )
    }
    case 'proposal':
      return (
        <g>
          <rect width={w} height={h} className="bp-shape bp-fill is-dashed" rx={2} />
          <text x={14} y={26} className="bp-nt-label">{node.label}</text>
          <text x={14} y={50} className="bp-nt-sub">{node.sub}</text>
          <text x={14} y={h - 14} className="bp-nt-key">JOURNALLED BEFORE DECISION</text>
        </g>
      )
    case 'denied':
      return (
        <g>
          <rect width={w} height={h} className={cx('bp-shape', 'bp-tone-deny')} rx={2} />
          <text x={14} y={26} className="bp-nt-label is-deny">{node.label}</text>
          <text x={14} y={46} className="bp-nt-sub is-deny">{node.sub}</text>
          {node.stamp && <Stamp text={node.stamp} cxp={w / 2} cyp={h - 44} tone="deny" />}
        </g>
      )
    case 'crash':
      return (
        <g>
          <polygon points={jaggedPoints(w, h)} className={cx('bp-shape', 'bp-tone-deny')} />
          <text x={w / 2} y={h / 2 - 8} textAnchor="middle" className="bp-nt-label is-deny">{node.label}</text>
          <text x={w / 2} y={h / 2 + 14} textAnchor="middle" className="bp-nt-sub is-deny">{node.sub}</text>
        </g>
      )
    case 'checkpoint':
      return (
        <g>
          <line x1={w / 2} y1={-16} x2={w / 2} y2={0} className="bp-ckpt-drop" />
          <polygon points={`${w / 2},0 ${w},${h / 2} ${w / 2},${h} 0,${h / 2}`} className={cx('bp-shape', 'bp-tone-warn')} />
          <text x={w / 2} y={h + 16} textAnchor="middle" className="bp-nt-sub is-warn">{node.label}</text>
        </g>
      )
    case 'unknown':
      return (
        <g>
          <rect width={w} height={h} className={cx('bp-shape', 'bp-tone-warn')} rx={4} />
          <text x={w / 2} y={30} textAnchor="middle" className="bp-nt-label is-warn">OUTCOME UNRECORDED</text>
          <Stamp text={node.stamp ?? 'UNKNOWN'} cxp={w / 2} cyp={h / 2 + 4} w={Math.max(110, (node.stamp?.length ?? 7) * 12)} tone="warn" />
          <text x={w / 2} y={h - 16} textAnchor="middle" className="bp-nt-sub is-warn">
            {decision ? `DECIDED (MOCK) — ${DECISION_LABELS[decision]}` : node.sub}
          </text>
        </g>
      )
    case 'recon':
      return (
        <g>
          <circle cx={w / 2} cy={h / 2} r={Math.min(w, h) / 2} className="bp-shape bp-fill" />
          <text x={w / 2} y={h / 2 + 1} textAnchor="middle" dominantBaseline="middle" className="bp-nt-num">{node.number}</text>
          {node.caption && <text x={w / 2} y={h + 18} textAnchor="middle" className="bp-nt-sub">{node.caption}</text>}
        </g>
      )
    case 'compensation':
      return (
        <g>
          <rect width={w} height={h} className={cx('bp-shape bp-fill', 'bp-tone-ok')} rx={4} />
          <text x={14} y={24} className="bp-nt-label is-ok">{node.label}</text>
          <text x={14} y={46} className="bp-nt-sub">{node.sub}</text>
          {node.badge && (
            <g>
              <rect x={w - 128} y={h - 30} width={116} height={20} rx={2} className="bp-badge is-ok" />
              <text x={w - 70} y={h - 20} textAnchor="middle" dominantBaseline="middle" className="bp-badge-t is-ok">{node.badge}</text>
            </g>
          )}
        </g>
      )
    case 'decision':
      return (
        <g>
          <rect width={w} height={h} className={cx('bp-shape bp-fill', 'bp-tone-warn')} rx={2} />
          <text x={14} y={26} className="bp-nt-label is-warn">{node.label}</text>
          <text x={14} y={48} className="bp-nt-sub is-warn">
            {decision ? `DECIDED (MOCK) — ${DECISION_LABELS[decision]}` : node.sub}
          </text>
        </g>
      )
    case 'decision-opt': {
      const chosen = decision === node.decision
      return (
        <g>
          <rect width={w} height={h} className={cx('bp-shape bp-fill', chosen ? 'bp-tone-warn is-solid' : 'is-dashed')} rx={3} />
          <text x={w / 2} y={h / 2 + 1} textAnchor="middle" dominantBaseline="middle" className={cx('bp-nt-label', chosen && 'is-warn')}>
            {node.label}
          </text>
          {chosen && (
            <text x={w - 14} y={h - 12} textAnchor="end" className="bp-nt-sub is-warn">DECIDED (MOCK)</text>
          )}
        </g>
      )
    }
    case 'flag': {
      const tone = node.tone ?? 'warn'
      return (
        <g className={`bp-flag--${tone}`}>
          <line x1={2} y1={0} x2={2} y2={h - 8} className="bp-flag-pole" />
          <polygon points="2,0 30,9 2,18" className="bp-flag-pennant" />
          <text x={36} y={12} className="bp-nt-key">{node.label}</text>
        </g>
      )
    }
    default:
      return null
  }
}

// ── The sheet drawing ────────────────────────────────────────────────────────

export interface SheetDrawingProps {
  sheet: Sheet
  run: Run
  selectedId: string | null
  hoverId: string | null
  traceMode: boolean
  reducedMotion: boolean
  decision: DecisionChoice | null
  scaleLabel: string
  revisions: string[]
  suppressClickRef: MutableRefObject<boolean>
  onSelect: (id: string) => void
  onHover: (id: string | null) => void
  onDecide: (choice: DecisionChoice) => void
}

const DIRS: Record<string, [number, number]> = {
  ArrowRight: [1, 0],
  ArrowLeft: [-1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
}

function SheetDrawingImpl(props: SheetDrawingProps) {
  const { sheet, run, selectedId, hoverId, traceMode, reducedMotion, decision } = props
  const byId = new Map(sheet.nodes.map((n) => [n.id, n]))

  const focusTargets = (node: GNode): string[] =>
    sheet.edges.flatMap((e) => (e.from === node.id ? [e.to] : e.to === node.id ? [e.from] : []))

  const handleNodeKey = (node: GNode) => (e: ReactKeyboardEvent<SVGGElement>) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      e.stopPropagation()
      if (node.kind === 'decision-opt' && node.decision) props.onDecide(node.decision)
      else props.onSelect(node.id)
      return
    }
    const dir = DIRS[e.key]
    if (!dir) return
    e.preventDefault()
    e.stopPropagation()
    const cx0 = node.x + node.w / 2
    const cy0 = node.y + node.h / 2
    let best: GNode | null = null
    let bestScore = 0.15
    for (const id of focusTargets(node)) {
      const n = byId.get(id)
      if (!n) continue
      const dx = n.x + n.w / 2 - cx0
      const dy = n.y + n.h / 2 - cy0
      const len = Math.hypot(dx, dy) || 1
      const score = (dx / len) * dir[0] + (dy / len) * dir[1]
      if (score > bestScore) {
        bestScore = score
        best = n
      }
    }
    if (best) {
      const el = document.querySelector<SVGElement>(`[data-node-id="${best.id}"]`)
      el?.focus()
    }
  }

  let traceIndex = 0

  return (
    <g>
      <SheetDefs />
      <SheetChrome />
      <TimelineView tl={sheet.timeline} />
      {/* marker defs for the dimension line */}
      <defs>
        <marker id="bp-dim-start" markerWidth={10} markerHeight={10} refX={2} refY={3} orient="auto" markerUnits="userSpaceOnUse">
          <path d="M8,0 L0,3 L8,6 Z" className="bp-arw bp-arw--dim" />
        </marker>
        <marker id="bp-dim-end" markerWidth={10} markerHeight={10} refX={8} refY={3} orient="auto" markerUnits="userSpaceOnUse">
          <path d="M0,0 L8,3 L0,6 Z" className="bp-arw bp-arw--dim" />
        </marker>
      </defs>

      {sheet.regions.map((r) => (
        <RegionView key={r.id} r={r} />
      ))}

      {/* causal edges */}
      {sheet.edges.map((edge: GEdge) => {
        const a = byId.get(edge.from)
        const b = byId.get(edge.to)
        if (!a || !b) return null
        const pts = routePoints(a, b, edge.fromSide ?? 'r', edge.toSide ?? 'l')
        const d = roundedPath(pts)
        const tone = edge.tone ?? 'default'
        const active = !!selectedId && (edge.from === selectedId || edge.to === selectedId)
        const hovered = !!hoverId && (edge.from === hoverId || edge.to === hoverId)
        const lit = active || hovered
        const traceOn = traceMode && edge.trace
        const marker = `url(#bp-arw-${lit ? 'on-' : ''}${tone})`
        const mid = midPoint(pts)
        const idx = edge.trace ? traceIndex++ : -1
        return (
          <g key={edge.id} className={cx('bp-edge-g', lit && 'is-lit')}>
            <path
              id={`bp-edge-${edge.id}`}
              d={d}
              className={cx(
                'bp-edge',
                `bp-edge--${tone}`,
                edge.dashed && 'is-dashed',
                traceOn && 'is-trace',
                lit && 'is-active',
              )}
              markerEnd={marker}
              style={traceOn && !reducedMotion ? { animationDelay: `${idx * 0.3}s` } : undefined}
            />
            {edge.label && (
              <text
                x={mid.x}
                y={mid.y - 6}
                textAnchor="middle"
                className={cx('bp-edge-label', `bp-edge-label--${tone}`, lit && 'is-active')}
              >
                {edge.label}
              </text>
            )}
          </g>
        )
      })}

      {/* signal pulses along every edge — staggered 900 ms loops */}
      {!reducedMotion &&
        sheet.edges.map((edge, i) => (
          <circle key={`pulse-${edge.id}`} r={3.4} className={cx('bp-pulse', `bp-pulse--${edge.tone ?? 'default'}`)} aria-hidden="true">
            <animateMotion dur="3.6s" begin={`${(i * 0.9).toFixed(2)}s`} repeatCount="indefinite">
              <mpath href={`#bp-edge-${edge.id}`} />
            </animateMotion>
          </circle>
        ))}

      {/* mono captions under tool rows */}
      {sheet.captions.map((c) => (
        <text key={c.text} x={c.x} y={c.y} className="bp-caption" aria-hidden="true">
          {c.text}
        </text>
      ))}

      {/* nodes */}
      {sheet.nodes.map((node) => {
        const selected = selectedId === node.id
        const hovered = hoverId === node.id
        return (
          <g
            key={node.id}
            className={cx(
              'bp-node',
              `bp-node--${node.kind}`,
              node.tone && `bp-tone-${node.tone}`,
              selected && 'is-selected',
              hovered && 'is-hover',
              node.kind === 'decision-opt' && decision && !selected && 'is-spent',
            )}
            data-node-id={node.id}
            transform={`translate(${node.x} ${node.y})`}
            tabIndex={0}
            role="button"
            aria-label={nodeAria(node, run)}
            onClick={(e) => {
              e.stopPropagation()
              if (props.suppressClickRef.current) return
              if (node.kind === 'decision-opt' && node.decision) props.onDecide(node.decision)
              else props.onSelect(node.id)
            }}
            onKeyDown={handleNodeKey(node)}
            onMouseEnter={() => props.onHover(node.id)}
            onMouseLeave={() => props.onHover(null)}
            onFocus={() => props.onHover(node.id)}
            onBlur={() => props.onHover(null)}
          >
            <title>{nodeTooltip(node, run)}</title>
            <NodeShape node={node} run={run} decision={decision} />
            <rect className="bp-node-hit" x={0} y={0} width={node.w} height={node.h} />
            <rect className="bp-node-focusrect" x={-7} y={-7} width={node.w + 14} height={node.h + 14} rx={9} />
          </g>
        )
      })}

      {/* handwritten margin notes */}
      {sheet.annotations.map((a: GAnnotation) => (
        <text
          key={a.id}
          className="bp-hand"
          x={a.x}
          y={a.y}
          transform={`rotate(${a.rotate ?? 0} ${a.x} ${a.y})`}
          aria-hidden="true"
        >
          {a.text}
        </text>
      ))}

      <TitleBlock run={run} scaleLabel={props.scaleLabel} revisions={props.revisions} />
    </g>
  )
}

export const SheetDrawing = memo(SheetDrawingImpl)

// ── The engineering title block (bottom-right) ───────────────────────────────

const TB_X = 1430
const TB_W = 566
const TB_Y = 902

function TitleBlock({ run, scaleLabel, revisions }: { run: Run; scaleLabel: string; revisions: string[] }) {
  const rows: { h: number; cells: { label: string; value: string; span?: boolean }[] }[] = [
    { h: 36, cells: [{ label: 'PAA · EVIDENCE RUN', value: '', span: true }] },
    { h: 48, cells: [{ label: 'TITLE', value: run.label, span: true }] },
    {
      h: 30,
      cells: [
        { label: 'RUN', value: run.id },
        { label: 'DATE', value: run.started_at.slice(0, 10) },
      ],
    },
    {
      h: 30,
      cells: [
        { label: 'WORKSPACE', value: run.mandate.scope.workspace },
        { label: 'SCALE', value: scaleLabel },
      ],
    },
    {
      h: 30,
      cells: [
        { label: 'HARNESS', value: `${run.task.harness} ${run.task.harness_version}` },
        { label: 'MODALITY', value: run.task.modality },
      ],
    },
    {
      h: 32,
      cells: [
        { label: 'DRAWN BY', value: 'PAA RUNTIME' },
        { label: 'CHECKED BY', value: 'DETERMINISTIC POLICY' },
      ],
    },
  ]
  let y = TB_Y
  const totalH = 36 + 48 + 30 * 3 + 32 + 44 + 34
  return (
    <g className="bp-titleblock" aria-hidden="true">
      <rect x={TB_X} y={TB_Y} width={TB_W} height={totalH} className="bp-tb-box" />
      {rows.map((row, ri) => {
        const rowY = y
        y += row.h
        const half = TB_W / 2
        return (
          <g key={ri}>
            <line x1={TB_X} y1={y} x2={TB_X + TB_W} y2={y} className="bp-tb-rule" />
            {row.cells.map((cell, ci) => {
              const cx0 = cell.span ? TB_X + 14 : TB_X + (ci === 0 ? 14 : half + 14)
              return (
                <g key={ci}>
                  {!cell.span && ci === 1 && <line x1={TB_X + half} y1={rowY} x2={TB_X + half} y2={y} className="bp-tb-rule" />}
                  <text x={cx0} y={rowY + 13} className="bp-tb-key">{cell.label}</text>
                  {cell.value && (
                    <text
                      x={cell.span ? cx0 : TB_X + (ci === 0 ? 96 : half + 84)}
                      y={rowY + 13}
                      className={cx('bp-tb-val', cell.span && ri === 1 && 'bp-tb-title')}
                    >
                      {cell.value}
                    </text>
                  )}
                  {cell.span && cell.label === 'PAA · EVIDENCE RUN' && (
                    <text x={TB_X + TB_W - 14} y={rowY + 24} textAnchor="end" className="bp-tb-val">
                      SHEET 1 OF 1
                    </text>
                  )}
                </g>
              )
            })}
          </g>
        )
      })}
      {/* revisions */}
      <g>
        <text x={TB_X + 14} y={y + 13} className="bp-tb-key">REVISIONS</text>
        {revisions.slice(0, 2).map((rev, i) => (
          <text key={rev} x={TB_X + 110} y={y + 13 + i * 17} className="bp-tb-val">
            {rev}
          </text>
        ))}
      </g>
      <line x1={TB_X} y1={TB_Y + totalH - 34} x2={TB_X + TB_W} y2={TB_Y + totalH - 34} className="bp-tb-rule" />
      <text x={TB_X + TB_W / 2} y={TB_Y + totalH - 12} textAnchor="middle" className="bp-tb-foot">
        DESIGN CONCEPT 07 · BLUEPRINT WORLD — MOCK DATA · NO RUNTIME CONNECTED
      </text>
    </g>
  )
}

// ── Minimap (bottom-left) ────────────────────────────────────────────────────

export function MiniMap({
  sheet,
  view,
  stage,
  onJump,
}: {
  sheet: Sheet
  view: View
  stage: { w: number; h: number }
  onJump: (wx: number, wy: number) => void
}) {
  const W = 192
  const H = Math.round((W * WORLD.h) / WORLD.w)
  const s = W / WORLD.w
  const byId = new Map(sheet.nodes.map((n) => [n.id, n]))
  const vx = -view.x / view.k
  const vy = -view.y / view.k
  const vw = stage.w / view.k
  const vh = stage.h / view.k
  return (
    <svg
      className="bp-minimap"
      width={W}
      height={H}
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label="Sheet minimap — click to move the viewport"
      onClick={(e) => {
        const r = e.currentTarget.getBoundingClientRect()
        onJump((e.clientX - r.left) / s, (e.clientY - r.top) / s)
      }}
    >
      <rect x={0.5} y={0.5} width={W - 1} height={H - 1} className="bp-mm-sheet" />
      {sheet.edges.map((e) => {
        const a = byId.get(e.from)
        const b = byId.get(e.to)
        if (!a || !b) return null
        return (
          <line
            key={e.id}
            x1={(a.x + a.w / 2) * s}
            y1={(a.y + a.h / 2) * s}
            x2={(b.x + b.w / 2) * s}
            y2={(b.y + b.h / 2) * s}
            className={cx('bp-mm-edge', e.tone === 'deny' && 'is-deny', e.tone === 'warn' && 'is-warn')}
          />
        )
      })}
      {sheet.nodes.map((n) => (
        <rect
          key={n.id}
          x={n.x * s}
          y={n.y * s}
          width={Math.max(2.5, n.w * s)}
          height={Math.max(2.5, n.h * s)}
          className={cx('bp-mm-node', n.tone === 'deny' && 'is-deny', n.tone === 'warn' && 'is-warn', n.tone === 'ok' && 'is-ok')}
        />
      ))}
      <rect
        x={vx * s}
        y={vy * s}
        width={vw * s}
        height={vh * s}
        className="bp-mm-viewport"
      />
    </svg>
  )
}
