// ─────────────────────────────────────────────────────────────────────────────
// Concept 16 · Beds — the executions area
// One planting per bed. Select a run, then read its growth: the mandate is the
// seed underground, the stem is time, growth stages are phases, tool calls are
// leaves labelled with their tier, policy gates sit on the trellis, and the
// soil strata are the sandbox spec. Leaves open on hover/focus into a tooltip
// panel with argv, duration and digests.
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useMemo, useState } from 'react'
import type { Run, TaskPhase, ToolCall } from '../../data/types'
import { RUNS, getRun } from '../../data/scenario'
import {
  DigestButton,
  OutcomeChip,
  PHASE_GLOSS,
  Scroll,
  Tag,
  TierChip,
  fmtClock,
  fmtDur,
  fmtInt,
  statusToneFine,
  statusWord,
  tierWord,
  useGh,
  useGrown,
  verificationOf,
} from './ui'

// ── layout helper: spread items along the stem so labels never collide ──────

interface YItem<T> {
  item: T
  y: number
}

function layOut<T>(entries: YItem<T>[], minGap: number, minY: number, maxY: number): YItem<T>[] {
  // clamp, then keep every item inside [minY, maxY] with readable gaps:
  const sorted = entries
    .map((e) => ({ item: e.item, y: Math.max(minY, Math.min(maxY, e.y)) }))
    .sort((a, b) => b.y - a.y) // bottom first
  // pass 1 — push up (never below the previous item's label zone)
  for (let i = 1; i < sorted.length; i++) {
    sorted[i].y = Math.max(minY, Math.min(sorted[i].y, sorted[i - 1].y - minGap))
  }
  // pass 2 — where clamping squeezed items together, push the lower one down
  for (let pass = 0; pass < 2; pass++) {
    for (let i = sorted.length - 2; i >= 0; i--) {
      if (sorted[i].y - sorted[i + 1].y < minGap - 4) {
        sorted[i].y = Math.min(maxY, sorted[i + 1].y + minGap - 4)
      }
    }
  }
  return sorted
}

// ── diagram geometry ────────────────────────────────────────────────────────

const W = 760
const H = 640
const SOIL_TOP = 540
const BASE = 532 // the ground line
const TOP_TARGET = 150 // proportional top of the stem
const STEM_X = 380

const xAt = (y: number): number => STEM_X + 9 * Math.sin((BASE - y) / 62)

const MONO = 'var(--gh-font-mono)'
const HEAD = 'var(--gh-font-head)'

/** grass tufts along the ground, deterministic */
const GRASS_X = [70, 148, 226, 300, 452, 524, 596, 668]

function stemPath(fromY: number, toY: number): string {
  const pts: string[] = []
  const step = 8
  for (let y = fromY; y >= toY; y -= step) pts.push(`${xAt(y).toFixed(1)},${y.toFixed(1)}`)
  pts.push(`${xAt(toY).toFixed(1)},${toY.toFixed(1)}`)
  return `M ${pts.join(' L ')}`
}

// ── terminal glyphs (the crown of the planting) ─────────────────────────────

function FlowerCrown({ x, y, tired }: { x: number; y: number; tired?: boolean }) {
  const fill = tired ? 'var(--gh-wilt)' : 'var(--gh-clay)'
  const stroke = tired ? 'var(--gh-soil-ink)' : 'var(--gh-clay-deep)'
  const angles = tired ? [-38, 0, 38] : [0, 60, 120, 180, 240, 300]
  return (
    <g transform={`translate(${x},${y})`}>
      {angles.map((a) => (
        <g key={a} transform={`rotate(${a})`}>
          <ellipse className="gh-petal" cx="0" cy="-13" rx="7" ry="13" fill={fill} stroke={stroke} strokeWidth="1.2" />
        </g>
      ))}
      {tired && (
        <ellipse cx="0" cy="0" rx="4" ry="6" fill="none" stroke={stroke} strokeWidth="1.3" strokeDasharray="3 3" />
      )}
      <circle r="6" fill={stroke} />
      <circle r="2.2" fill="var(--gh-kraft)" />
    </g>
  )
}

function PrunedCrown({ x, y }: { x: number; y: number }) {
  return (
    <g transform={`translate(${x},${y})`}>
      <ellipse cx="0" cy="0" rx="6.5" ry="3.4" fill="var(--gh-paper)" stroke="var(--gh-clay-deep)" strokeWidth="2" transform="rotate(-18)" />
      <path d="M-16,-18 L0,-3 M0,-18 L-16,-3" stroke="var(--gh-loam-2)" strokeWidth="3" strokeLinecap="round" />
      <circle cx="-19" cy="-14" r="3.2" fill="none" stroke="var(--gh-clay-deep)" strokeWidth="2" />
      <circle cx="3" cy="-14" r="3.2" fill="none" stroke="var(--gh-clay-deep)" strokeWidth="2" />
    </g>
  )
}

function PotCrown({ x, y }: { x: number; y: number }) {
  return (
    <g transform={`translate(${x},${y})`}>
      <path d="M-13,0 L13,0 L9,20 L-9,20 Z" fill="var(--gh-clay)" />
      <rect x="-15" y="-6" width="30" height="7" rx="3.5" fill="#cf9a68" />
      <ellipse cx="0" cy="1" rx="10" ry="2.4" fill="var(--gh-soil-2)" />
      <path d="M0,-6 C0,-14 3,-18 1,-24" fill="none" stroke="var(--gh-sprout-deep)" strokeWidth="2.4" strokeLinecap="round" />
      <ellipse cx="1" cy="-27" rx="3.4" ry="5" fill="var(--gh-sprout-wash)" stroke="var(--gh-sprout-deep)" strokeWidth="1.2" />
    </g>
  )
}

function BudCrown({ x, y }: { x: number; y: number }) {
  return (
    <g transform={`translate(${x},${y})`}>
      <ellipse cx="0" cy="0" rx="9" ry="13" fill="var(--gh-amber-wash-2)" stroke="var(--gh-amber)" strokeWidth="2.2" />
      <path d="M0,-11 L0,9 M-4.5,-10 Q-6.5,0 -4.5,8 M4.5,-10 Q6.5,0 4.5,8" fill="none" stroke="var(--gh-amber)" strokeWidth="1.1" />
      <path d="M-8,4 Q0,11 8,4 L6,9 Q0,14 -6,9 Z" fill="var(--gh-sprout)" stroke="var(--gh-sprout-deep)" strokeWidth="1" />
    </g>
  )
}

// ── the growth diagram ──────────────────────────────────────────────────────

function GrowthDiagram({
  run,
  activeId,
  onActive,
}: {
  run: Run
  activeId: string | null
  onActive: (id: string | null) => void
}) {
  const grown = useGrown()

  const geo = useMemo(() => {
    const t0 = Date.parse(run.started_at)
    const lastAt = run.ended_at ?? run.phases[run.phases.length - 1].at
    const t1 = Date.parse(lastAt)
    const span = Math.max(t1 - t0, 1)
    const yOf = (iso: string) => BASE - ((Date.parse(iso) - t0) / span) * (BASE - TOP_TARGET)

    const seen = new Set<TaskPhase>()
    const firsts = run.phases.filter((p) => {
      if (seen.has(p.phase)) return false
      seen.add(p.phase)
      return true
    })
    const repeats = run.phases.filter(
      (p, i) => run.phases.findIndex((q) => q.phase === p.phase) !== i,
    )

    const stations = layOut(
      firsts.map((p) => ({ item: p, y: yOf(p.at) })),
      38,
      TOP_TARGET,
      500,
    )
    const stationMin = stations.length > 0 ? Math.min(...stations.map((s) => s.y)) : TOP_TARGET
    const leaves = layOut(
      run.toolCalls.map((c) => ({ item: c, y: yOf(c.at) })),
      30,
      stationMin + 36,
      500,
    )
    const gates = layOut(
      run.policy.map((d) => ({ item: d, y: yOf(d.at) })),
      60,
      170,
      500,
    )
    const repeatMarks = repeats.map((p) => ({
      item: p,
      y: Math.max(TOP_TARGET, Math.min(500, yOf(p.at))),
    }))
    const stemTop = Math.min(stationMin, ...(leaves.length > 0 ? leaves.map((l) => l.y) : [stationMin]))
    const failed = stations.find((s) => s.item.phase === 'FAILED')
    return { stations, repeatMarks, leaves, gates, stemTop, failedAt: failed ? failed.y : null }
  }, [run])

  const { stations, repeatMarks, leaves, gates, stemTop, failedAt } = geo
  const solidEnd = failedAt ?? stemTop
  const terminalX = xAt(stemTop)

  const sb = run.sandbox
  const latId = `gh-lat-${run.id}`

  const terminal =
    run.scenario === 'primary' ? (
      <FlowerCrown x={terminalX} y={stemTop - 46} />
    ) : run.scenario === 'incomplete' ? (
      <FlowerCrown x={terminalX} y={stemTop - 46} tired />
    ) : run.scenario === 'denied' ? (
      <PrunedCrown x={terminalX} y={stemTop} />
    ) : run.scenario === 'interrupted' ? (
      <PotCrown x={terminalX} y={stemTop - 30} />
    ) : (
      <BudCrown x={terminalX} y={stemTop - 30} />
    )

  const terminalText =
    run.scenario === 'primary'
      ? { gloss: 'flowering', word: `COMMITTED · ${fmtClock(run.phases[run.phases.length - 1].at)}`, tone: 'var(--gh-sprout-deep)' }
      : run.scenario === 'incomplete'
        ? { gloss: 'flowering, wilting at the edges', word: 'COMMITTED — bundle INCOMPLETE', tone: 'var(--gh-clay-deep)' }
        : run.scenario === 'denied'
          ? { gloss: 'pruned at the gate', word: `BLOCKED · ${fmtClock(run.phases[run.phases.length - 1].at)}`, tone: 'var(--gh-clay-deep)' }
          : run.scenario === 'interrupted'
            ? { gloss: 'transplanted — a new lineage', word: 'ROLLED_BACK · 08:20:09', tone: 'var(--gh-loam-2)' }
            : { gloss: 'unopened bud — parked', word: 'AWAITING_HUMAN · 16:26:12', tone: 'var(--gh-amber-ink)' }

  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      className={`gh-diagram-svg${grown ? ' gh-grown' : ''}`}
      role="group"
      aria-label={`Growth diagram for ${run.id}: ${stations.length} growth stages on the stem, ${leaves.length} tool-call leaves, ${gates.length} policy gates on the trellis. Exact times and details are in the ledgers beside this diagram.`}
    >
      <defs>
        <pattern id={latId} width="13" height="13" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <path d="M0 0 H13 M0 6.5 H13" stroke="var(--gh-sprout)" strokeOpacity="0.6" strokeWidth="1.7" />
        </pattern>
        <clipPath id={`gh-soil-${run.id}`}>
          <rect x="28" y={SOIL_TOP} width="704" height={H - SOIL_TOP} rx="26" />
        </clipPath>
      </defs>

      {/* the trellis column — policy everything grows on */}
      <g>
        <rect x="596" y="132" width="76" height={BASE - 132} fill={`url(#${latId})`} opacity="0.45" rx="12" />
        <line x1="596" y1="130" x2="596" y2={BASE + 4} stroke="var(--gh-sprout-deep)" strokeWidth="3" strokeLinecap="round" />
        <line x1="672" y1="130" x2="672" y2={BASE + 4} stroke="var(--gh-sprout-deep)" strokeWidth="3" strokeLinecap="round" />
        <text x="634" y="100" textAnchor="middle" fontSize="12" fontWeight="600" fill="var(--gh-sprout-deep)" style={{ fontFamily: HEAD }}>
          the trellis
        </text>
        <text x="634" y="114" textAnchor="middle" fontSize="10.5" fill="var(--gh-loam-2)" style={{ fontFamily: MONO }}>
          policy gates
        </text>
      </g>

      {/* the soil strata — the sandbox spec */}
      <g clipPath={`url(#gh-soil-${run.id})`}>
        <rect x="28" y={SOIL_TOP} width="704" height="34" fill="var(--gh-soil-1)" />
        <rect x="28" y={SOIL_TOP + 34} width="704" height="34" fill="var(--gh-soil-2)" />
        <rect x="28" y={SOIL_TOP + 68} width="704" height={H - SOIL_TOP - 68} fill="var(--gh-soil-3)" />
      </g>
      <text x="48" y={SOIL_TOP + 21} fontSize="11.5" fill="var(--gh-soil-ink)" style={{ fontFamily: MONO }}>
        soil · sandbox — {sb.backend} / {sb.isolation}
      </text>
      <text x="48" y={SOIL_TOP + 55} fontSize="11.5" fill="var(--gh-soil-ink)" style={{ fontFamily: MONO }}>
        {fmtInt(sb.memory_mb)} MB · {sb.cpu_cores} cores · {fmtInt(sb.timeout_seconds)} s timeout
      </text>
      <text x="48" y={SOIL_TOP + 89} fontSize="11.5" fill="var(--gh-soil-ink)" style={{ fontFamily: MONO }}>
        network {sb.network ? 'granted' : 'denied'} · jail {sb.workspace_jail}
      </text>

      {/* the seed — the mandate, underground */}
      <g>
        <path d={`M${STEM_X},552 q-8,6 -13,7 M${STEM_X},552 q8,6 13,6`} stroke="#8a5a2c" strokeWidth="1.6" fill="none" strokeLinecap="round" />
        <ellipse cx={STEM_X} cy="550" rx="10" ry="6.5" fill="#8a5a2c" transform={`rotate(-14 ${STEM_X} 550)`} />
        <ellipse cx={STEM_X - 2} cy="548" rx="3" ry="1.6" fill="var(--gh-kraft)" opacity="0.7" />
        <text x={STEM_X + 18} y={SOIL_TOP + 22} fontSize="11.5" fill="var(--gh-soil-ink)" style={{ fontFamily: MONO }}>
          seed · mandate {run.mandate.id}
        </text>
      </g>

      {/* the ground line and grass */}
      <line x1="34" y1={BASE} x2="726" y2={BASE} stroke="var(--gh-loam)" strokeOpacity="0.22" strokeWidth="2" />
      {GRASS_X.map((gx) => (
        <path key={gx} d={`M${gx},${BASE} q2.5,-9 5,0 q2.5,-9 5,0`} fill="none" stroke="var(--gh-sprout)" strokeOpacity="0.75" strokeWidth="1.5" strokeLinecap="round" />
      ))}

      {/* the stem — time itself */}
      <path className="gh-stemdraw" d={stemPath(548, solidEnd)} fill="none" stroke="var(--gh-sprout-deep)" strokeWidth="7" strokeLinecap="round" strokeLinejoin="round" />
      {failedAt != null && (
        <path className="gh-stemlate" d={stemPath(failedAt, stemTop)} fill="none" stroke="var(--gh-loam-3)" strokeWidth="4.5" strokeLinecap="round" strokeDasharray="2 10" />
      )}

      {/* growth stations — lifecycle phases */}
      {stations.map((s) => {
        const sx = xAt(s.y)
        const tone =
          s.item.phase === 'BLOCKED' || s.item.phase === 'FAILED'
            ? 'var(--gh-clay-deep)'
            : s.item.phase === 'AWAITING_HUMAN'
              ? 'var(--gh-amber)'
              : 'var(--gh-sprout-deep)'
        return (
          <g key={`${s.item.phase}-${s.item.at}`}>
            <circle cx={sx} cy={s.y} r="5.5" fill="var(--gh-paper)" stroke={tone} strokeWidth="3" />
            <text x="12" y={s.y - 2} fontSize="11.5" fontWeight="500" fill="var(--gh-loam)" style={{ fontFamily: MONO }}>
              {s.item.phase}
            </text>
            <text x="12" y={s.y + 12} fontSize="10.5" fill="var(--gh-loam-3)" style={{ fontFamily: HEAD }}>
              {PHASE_GLOSS[s.item.phase]}
            </text>
          </g>
        )
      })}

      {/* repeat entries — attempts 2 and later, marked without labels */}
      {repeatMarks.map((m) => (
        <circle
          key={`${m.item.phase}-${m.item.at}`}
          cx={xAt(m.y)}
          cy={m.y}
          r="4"
          fill="none"
          stroke="var(--gh-loam-3)"
          strokeWidth="2"
          strokeDasharray="2 2.5"
        >
          <title>{`${m.item.phase} again — ${fmtClock(m.item.at)}${m.item.note ? ` · ${m.item.note}` : ''}`}</title>
        </circle>
      ))}

      {/* the trellis knots — one per policy decision */}
      {gates.map((g, i) => {
        const blocked = g.item.decision === 'STATUS_BLOCKED'
        const knotX = 634
        return (
          <g key={g.item.id}>
            <line x1={xAt(g.y) + 10} y1={g.y} x2={knotX - 10} y2={g.y} stroke="var(--gh-loam-3)" strokeWidth="1.4" strokeDasharray="3 5" />
            <circle cx={xAt(g.y)} cy={g.y} r="7" fill="none" stroke={blocked ? 'var(--gh-clay-deep)' : 'var(--gh-sprout-deep)'} strokeWidth="2.6" />
            <circle cx={knotX} cy={g.y} r="12" fill="var(--gh-paper)" />
            <circle cx={knotX} cy={g.y} r="8" fill="var(--gh-kraft)" stroke={blocked ? 'var(--gh-clay-deep)' : 'var(--gh-sprout-deep)'} strokeWidth="2.2" />
            <circle cx={knotX} cy={g.y} r="2" fill="var(--gh-soil-ink)" />
            <text x="580" y={g.y - 2} textAnchor="end" fontSize="10.5" fontWeight="500" fill={blocked ? 'var(--gh-clay-deep)' : 'var(--gh-loam-2)'} style={{ fontFamily: MONO }}>
              g{i + 1}
            </text>
            <text x="580" y={g.y + 11} textAnchor="end" fontSize="10.5" fill="var(--gh-loam-3)" style={{ fontFamily: MONO }}>
              risk {g.item.risk_score.toFixed(2)}
            </text>
          </g>
        )
      })}

      {/* the leaves — tool calls, labelled with their tier */}
      {leaves.map((l, i) => {
        const c = l.item
        const right = i % 2 === 1
        const sx = xAt(l.y)
        const shape = right
          ? `M${sx},${l.y} C${sx + 12},${l.y - 10} ${sx + 28},${l.y - 12} ${sx + 42},${l.y - 4} C${sx + 32},${l.y + 8} ${sx + 14},${l.y + 9} ${sx},${l.y + 4} Z`
          : `M${sx},${l.y} C${sx - 12},${l.y - 10} ${sx - 28},${l.y - 12} ${sx - 42},${l.y - 4} C${sx - 32},${l.y + 8} ${sx - 14},${l.y + 9} ${sx},${l.y + 4} Z`
        const rib = right
          ? `M${sx + 2},${l.y + 1} Q${sx + 22},${l.y - 1} ${sx + 38},${l.y - 3}`
          : `M${sx - 2},${l.y + 1} Q${sx - 22},${l.y - 1} ${sx - 38},${l.y - 3}`
        const fill =
          c.outcome === 'deny' ? 'var(--gh-clay-wash)' : c.outcome === 'ask' ? 'none' : 'var(--gh-leaf)'
        const stroke =
          c.outcome === 'deny' ? 'var(--gh-clay-deep)' : c.outcome === 'ask' ? 'var(--gh-wilt)' : 'var(--gh-leaf-deep)'
        const labelX = right ? sx + 52 : sx - 52
        const anchor = right ? 'start' : 'end'
        const active = activeId === c.id
        return (
          <g
            key={c.id}
            className={`gh-leafg${right ? ' gh-right' : ''}${active ? ' is-active' : ''}`}
            tabIndex={0}
            role="button"
            aria-label={`Leaf ${c.id} — ${c.tool}, ${tierWord(c.tier)}, ${
              c.outcome === 'allow' ? 'allowed' : c.outcome === 'deny' ? 'denied before execution' : 'interrupted — unknown'
            }${c.duration_ms != null ? `, ${fmtDur(c.duration_ms)}` : ''}. Target: ${c.argv_or_target}.`}
            onMouseEnter={() => onActive(c.id)}
            onMouseLeave={() => onActive(null)}
            onFocus={() => onActive(c.id)}
            onBlur={() => onActive(null)}
            onClick={() => onActive(c.id)}
          >
            <path className="gh-leafshape" d={shape} fill={fill} stroke={stroke} strokeWidth="2" strokeDasharray={c.outcome === 'ask' ? '4 3' : undefined} />
            <path d={rib} fill="none" stroke={stroke} strokeWidth="1.1" />
            <text x={labelX} y={l.y - 2} textAnchor={anchor} fontSize="11.5" fontWeight="500" fill="var(--gh-loam)" className="gh-leaflabel" style={{ fontFamily: MONO }}>
              {c.tool}
            </text>
            <text x={labelX} y={l.y + 12} textAnchor={anchor} fontSize="10.5" fill={active ? 'var(--gh-sprout-deep)' : 'var(--gh-loam-3)'} style={{ fontFamily: MONO }}>
              {tierWord(c.tier)}
            </text>
            {/* a generous hit area over shape and label */}
            <rect
              x={right ? sx : sx - 178}
              y={l.y - 15}
              width="178"
              height="32"
              fill="transparent"
            />
            <title>{`${c.tool} · ${tierWord(c.tier)} · ${c.label}`}</title>
            {active && <circle cx={sx} cy={l.y} r="9" fill="none" stroke="var(--gh-sprout-deep)" strokeWidth="2.5" opacity="0.8" />}
          </g>
        )
      })}

      {/* the terminal crown */}
      {terminal}
      <text x={terminalX + 30} y={stemTop - 54} fontSize="12" fontWeight="600" fill={terminalText.tone} style={{ fontFamily: HEAD }}>
        {terminalText.gloss}
      </text>
      <text x={terminalX + 30} y={stemTop - 40} fontSize="11" fill="var(--gh-loam-2)" style={{ fontFamily: MONO }}>
        {terminalText.word}
      </text>
    </svg>
  )
}

// ── the leaf inspector panel ────────────────────────────────────────────────

function LeafPanel({ call }: { call: ToolCall | null }) {
  if (!call) {
    return (
      <div className="gh-leafpanel" aria-live="polite">
        <p className="gh-leafpanel-hint">
          Hover, focus, or select a leaf on the stem — or a row in the leaf ledger below —
          and its argv, duration and digests open here. Every leaf is one tool call.
        </p>
      </div>
    )
  }
  return (
    <div className="gh-leafpanel" aria-live="polite">
      <div className="gh-leafpanel-head">
        <p className="gh-leafpanel-title">
          {call.id} · {call.tool} — {call.label}
        </p>
        <TierChip tier={call.tier} />
        <OutcomeChip outcome={call.outcome} />
        <Tag>{fmtClock(call.at)}</Tag>
        {call.duration_ms != null && <Tag tone="green">{fmtDur(call.duration_ms)}</Tag>}
      </div>
      <p className="gh-leafpanel-argv">$ {call.argv_or_target}</p>
      <p>
        {call.summary}
        {call.pre_sha256 && (
          <>
            {' '}
            pre-digest <DigestButton hash={call.pre_sha256} label={`${call.id} pre_sha256`} />{' '}
            post-digest <DigestButton hash={call.post_sha256 ?? call.pre_sha256} label={`${call.id} post_sha256`} />
          </>
        )}
      </p>
    </div>
  )
}

// ── the beds area ───────────────────────────────────────────────────────────

export function BedsArea({ runId }: { runId: string }) {
  const run = getRun(runId) ?? RUNS[0]
  const [activeId, setActiveId] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const { announce, openRun } = useGh()

  useEffect(() => {
    setActiveId(null)
    setQuery('')
  }, [runId])

  const q = query.trim().toLowerCase()
  const filtered = q
    ? run.toolCalls.filter((c) =>
        [c.tool, c.argv_or_target, c.label, c.summary, tierWord(c.tier), c.id]
          .join(' ')
          .toLowerCase()
          .includes(q),
      )
    : run.toolCalls

  const active = run.toolCalls.find((c) => c.id === activeId) ?? null
  const tone = statusToneFine(run.status)

  const srDiagram = useMemo(
    () =>
      [
        `Growth stages: ${run.phases.map((p) => `${p.phase} ${fmtClock(p.at)}`).join(', ')}.`,
        `Tool-call leaves: ${run.toolCalls.map((c) => `${c.id} ${c.tool} (${tierWord(c.tier)})`).join(', ')}.`,
        `Policy gates: ${run.policy.map((d) => `${d.permission} ${d.decision === 'STATUS_APPROVED' ? 'approved' : 'blocked'} risk ${d.risk_score}`).join(', ')}.`,
      ].join(' '),
    [run],
  )

  return (
    <div>
      <header style={{ marginBottom: 'var(--gh-s4)' }}>
        <p className="gh-kicker">Bed 02 · one planting, up close</p>
        <h1 className="gh-h1">The Beds</h1>
        <p className="gh-lead">
          Choose a planting, then read how it grew. The seed underground is the mandate; the
          stem is time; the leaves are tool calls, each labelled with its tier — <b>Mediated
          (T2)</b> crossed a PAA boundary, <b>Observed (T1)</b> was seen from outside. The
          trellis carries the policy gates; the soil strata are the sandbox.
        </p>
      </header>

      {/* plant selector */}
      <ul className="gh-selector" aria-label="Choose a planting">
        {RUNS.map((r) => {
          const t = statusToneFine(r.status)
          return (
            <li key={r.id}>
              <button
                type="button"
                className={`gh-selchip${r.id === run.id ? ' is-active' : ''}`}
                aria-pressed={r.id === run.id}
                onClick={() => {
                  openRun(r.id)
                  announce(`Walking to the bed for ${r.id} — ${statusWord(r.status)}`)
                }}
              >
                <span className={`gh-dot gh-dot--${t === 'wilt' ? 'clay' : t}`} aria-hidden="true" />
                {r.id}
                <small>{statusWord(r.status)}</small>
              </button>
            </li>
          )
        })}
      </ul>

      {/* bed header */}
      <section className="gh-panel" aria-label="Bed header">
        <div className="gh-panel-head">
          <h2 className="gh-h2">{run.label}</h2>
          <span className={`gh-statusword gh-statusword--${tone === 'wilt' ? 'clay' : tone}`}>
            {statusWord(run.status)}
          </span>
        </div>
        <p style={{ margin: '0 0 var(--gh-s3)' }}>{run.task.goal}</p>
        <ul className="gh-kv">
          <li>
            <span className="k">plant tag</span>
            <span className="v v--mono">{run.id}</span>
          </li>
          <li>
            <span className="k">seed (mandate)</span>
            <span className="v v--mono">
              {run.mandate.id} · {run.mandate.basis} · {run.mandate.policy.label}
            </span>
          </li>
          <li>
            <span className="k">harness</span>
            <span className="v">
              {run.task.harness} {run.task.harness_version} · modality {run.task.modality}
            </span>
          </li>
          <li>
            <span className="k">tended</span>
            <span className="v v--mono">
              {run.started_at.slice(0, 16).replace('T', ' ')}Z →{' '}
              {run.ended_at ? `${run.ended_at.slice(0, 16).replace('T', ' ')}Z` : 'no end — parked'} ·{' '}
              {fmtDur(run.duration_ms)}
            </span>
          </li>
          <li>
            <span className="k">verification</span>
            <span className="v v--mono">{verificationOf(run)}</span>
          </li>
        </ul>
        <p className="gh-note" style={{ marginTop: 'var(--gh-s3)' }}>
          {run.caveat}
        </p>
      </section>

      <div className="gh-bed-grid" style={{ marginTop: 'var(--gh-s4)' }}>
        {/* left column — the growth diagram and the gates */}
        <div>
          <section className="gh-panel gh-diagram-card" aria-label="Growth diagram">
            <div className="gh-panel-head">
              <h2 className="gh-h2">The growth diagram</h2>
              <p className="gh-panel-sub">
                stem = time · stations and leaves are spaced for reading; exact times in the
                ledgers
              </p>
            </div>
            <GrowthDiagram key={run.id} run={run} activeId={activeId} onActive={setActiveId} />
            <p className="gh-sr">{srDiagram}</p>
            <LeafPanel call={active} />
          </section>

          <section className="gh-panel" aria-label="Trellis gates — policy decisions">
            <div className="gh-panel-head">
              <h2 className="gh-h2">Trellis gates</h2>
              <p className="gh-panel-sub">
                deterministic policy · journalled before the decision, always
              </p>
            </div>
            <div className="gh-gates">
              {run.policy.map((d, i) => {
                const blocked = d.decision === 'STATUS_BLOCKED'
                return (
                  <article key={d.id} className={`gh-gate${blocked ? ' gh-gate--held' : ''}`}>
                    <div className="gh-gate-head">
                      <Tag tone={blocked ? 'clay' : 'green'}>g{i + 1}</Tag>
                      <span className="gh-gate-perm">{d.permission}</span>
                      <span className={`gh-chip gh-chip--${blocked ? 'deny' : 'allow'}`}>
                        {blocked ? 'blocked' : 'approved'}
                      </span>
                      <span className="gh-gate-meta">risk {d.risk_score.toFixed(2)}</span>
                      {d.requires_human_gate && (
                        <span className="gh-chip gh-chip--amber">human gate required</span>
                      )}
                    </div>
                    <blockquote className="gh-quote">
                      “{d.reason}”
                      <cite>
                        {d.at.slice(0, 16).replace('T', ' ')}Z · rule table, no model consulted
                      </cite>
                    </blockquote>
                    {d.anti_goal_match && (
                      <p className="gh-gate-proposed">anti-goal match: {d.anti_goal_match}</p>
                    )}
                    <p className="gh-gate-proposed">proposed: {d.proposed}</p>
                  </article>
                )
              })}
            </div>
          </section>
        </div>

        {/* right column — the ledgers */}
        <div>
          <section className="gh-panel" aria-label="Growth ledger — phases">
            <div className="gh-panel-head">
              <h2 className="gh-h2">Growth ledger</h2>
              <p className="gh-panel-sub">{run.phases.length} entries</p>
            </div>
            <ol className="gh-phase-list">
              {run.phases.map((p, i) => {
                const knot =
                  p.phase === 'BLOCKED' || p.phase === 'FAILED'
                    ? 'gh-phase-knot--cut'
                    : p.phase === 'AWAITING_HUMAN'
                      ? 'gh-phase-knot--amber'
                      : ''
                return (
                  <li key={`${p.phase}-${p.at}-${i}`} className="gh-phase-row">
                    <span className={`gh-phase-knot ${knot}`} aria-hidden="true" />
                    <div>
                      <span className="gh-phase-name">{p.phase}</span>{' '}
                      <span className="gh-phase-gloss">— {PHASE_GLOSS[p.phase]}</span>
                      {p.note && <p className="gh-phase-note">{p.note}</p>}
                    </div>
                    <span className="gh-phase-at">{fmtClock(p.at)}</span>
                  </li>
                )
              })}
            </ol>
          </section>

          <section className="gh-panel" aria-label="Leaf ledger — tool calls">
            <div className="gh-panel-head">
              <h2 className="gh-h2">Leaf ledger</h2>
              <p className="gh-panel-sub">
                {filtered.length} of {run.toolCalls.length} tool calls
              </p>
            </div>
            <div className="gh-search">
              <label className="gh-tag" htmlFor={`gh-leaf-search-${run.id}`}>
                search leaves
              </label>
              <input
                id={`gh-leaf-search-${run.id}`}
                type="search"
                placeholder="tool, target, digest word, tier…"
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value)
                  announce(
                    e.target.value
                      ? `${run.toolCalls.filter((c) =>
                          [c.tool, c.argv_or_target, c.label, c.summary, tierWord(c.tier), c.id]
                            .join(' ')
                            .toLowerCase()
                            .includes(e.target.value.trim().toLowerCase()),
                        ).length} leaves match “${e.target.value}”`
                      : 'Search cleared — all leaves shown',
                  )
                }}
              />
            </div>
            {filtered.length === 0 ? (
              <p className="gh-note" role="status">
                No leaves match — this bed looks empty for that search. Nothing is hidden:
                clear the search to see all {run.toolCalls.length} tool calls.
              </p>
            ) : (
              <>
                <Scroll label={`Tool calls for ${run.id} — ${filtered.length} rows`}>
                <table className="gh-table">
                  <thead>
                    <tr>
                      <th scope="col">time</th>
                      <th scope="col">leaf</th>
                      <th scope="col">target</th>
                      <th scope="col">tier</th>
                      <th scope="col">outcome</th>
                      <th scope="col">took</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filtered.map((c) => (
                      <tr key={c.id} className={c.id === activeId ? 'is-active' : ''}>
                        <td className="gh-mono">{fmtClock(c.at)}</td>
                        <td>
                          <button
                            type="button"
                            className="gh-tag"
                            style={{ cursor: 'pointer' }}
                            onClick={() => setActiveId(c.id)}
                          >
                            {c.tool}
                          </button>
                        </td>
                        <td className="gh-mono">
                          <span className="gh-trunc" title={c.argv_or_target}>
                            {c.argv_or_target}
                          </span>
                        </td>
                        <td>
                          <TierChip tier={c.tier} />
                        </td>
                        <td>
                          <span
                            className={`gh-chip gh-chip--${c.outcome === 'allow' ? 'allow' : c.outcome === 'deny' ? 'deny' : 'ask'}`}
                            title={c.outcome === 'ask' ? 'interrupted — unknown' : c.outcome === 'deny' ? 'denied before execution' : 'allowed'}
                          >
                            {c.outcome === 'allow' ? 'allowed' : c.outcome === 'deny' ? 'denied' : 'interrupted'}
                          </span>
                        </td>
                        <td className="gh-mono">{c.duration_ms != null ? fmtDur(c.duration_ms) : '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                </Scroll>
                <p className="gh-note">Wide table — it scrolls sideways inside its own region.</p>
              </>
            )}
          </section>

          <section className="gh-panel" aria-label="Soil report — sandbox">
            <div className="gh-panel-head">
              <h2 className="gh-h2">Soil report</h2>
              <p className="gh-panel-sub">the sandbox the roots live in</p>
            </div>
            <ul className="gh-kv">
              <li>
                <span className="k">backend</span>
                <span className="v v--mono">{run.sandbox.backend}</span>
              </li>
              <li>
                <span className="k">isolation</span>
                <span className="v v--mono">{run.sandbox.isolation}</span>
              </li>
              <li>
                <span className="k">memory</span>
                <span className="v v--mono">{fmtInt(run.sandbox.memory_mb)} MB</span>
              </li>
              <li>
                <span className="k">cpu</span>
                <span className="v v--mono">{run.sandbox.cpu_cores} cores</span>
              </li>
              <li>
                <span className="k">timeout</span>
                <span className="v v--mono">{fmtInt(run.sandbox.timeout_seconds)} s</span>
              </li>
              <li>
                <span className="k">network</span>
                <span className="v v--mono">
                  {run.sandbox.network ? 'granted' : 'denied — no egress'}
                </span>
              </li>
              <li>
                <span className="k">workspace jail</span>
                <span className="v v--mono">{run.sandbox.workspace_jail}</span>
              </li>
            </ul>
          </section>
        </div>
      </div>
    </div>
  )
}
