// ─────────────────────────────────────────────────────────────────────────────
// Concept 12 · Ambient Agent — THE WALL (executions)
//
// A horizon: all five runs as quiet ridgelines across three day-lanes.
// X is time (each lane honestly scaled to its own hours), segments are
// phases in mist shades — amber marks the single moment still awaiting a
// human. Selecting a run opens a calm detail panel below the wall.
// Nothing blinks.
// ─────────────────────────────────────────────────────────────────────────────

import { useMemo, useState } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent } from 'react'
import { RUNS, getRun, primaryRun } from '../../data/scenario'
import type { Run, TaskPhase } from '../../data/types'
import {
  Field,
  Fields,
  HashBtn,
  RoomHead,
  Scroll,
  SourceMark,
  TierChip,
  fmtClock,
  fmtDayLong,
  fmtDur,
  fmtInt,
  fmtStamp,
  statusWord,
  verifyWord,
} from './ui'

// ── Horizon geometry (deterministic, hand-computed) ─────────────────────────

const W = 1120
const L = 16
const R = 16
const ROW_H = 58
const BAR_H = 20
const LANE_HEAD = 46
const LANE_FOOT = 26
const TOP_PAD = 10

interface HorSeg {
  phase: TaskPhase
  x: number
  w: number
  open: boolean
}

interface HorRun {
  run: Run
  x: number
  w: number
  y: number
  segs: HorSeg[]
  open: boolean
}

interface HorLane {
  dayLabel: string
  rangeLabel: string
  y: number
  height: number
  ticks: { x: number; label: string }[]
  runs: HorRun[]
}

function lastStamp(run: Run): string {
  return run.ended_at ?? run.events[run.events.length - 1].recorded_at
}

function buildLanes(): { lanes: HorLane[]; height: number } {
  const byDay = new Map<string, Run[]>()
  for (const run of RUNS) {
    const day = run.started_at.slice(0, 10)
    const list = byDay.get(day) ?? []
    list.push(run)
    byDay.set(day, list)
  }

  const lanes: HorLane[] = []
  let y = TOP_PAD

  for (const [day, runs] of [...byDay.entries()].sort(([a], [b]) => a.localeCompare(b))) {
    const sorted = [...runs].sort((a, b) => a.started_at.localeCompare(b.started_at))
    const t0 = Math.min(...sorted.map((r) => Date.parse(r.started_at)))
    const t1 = Math.max(...sorted.map((r) => Date.parse(lastStamp(r))))
    const span = t1 - t0
    const pad = Math.max(span * 0.05, 40_000)
    const lo = t0 - pad
    const hi = t1 + pad
    const x = (t: number) => L + ((t - lo) / (hi - lo)) * (W - L - R)

    const spanSec = span / 1000
    const stepMs = spanSec > 7200 ? 1_800_000 : spanSec > 1800 ? 300_000 : 60_000
    const ticks: { x: number; label: string }[] = []
    for (let t = Math.ceil(t0 / stepMs) * stepMs; t <= t1; t += stepMs) {
      const iso = new Date(t).toISOString()
      ticks.push({ x: x(t), label: iso.slice(11, 16) })
    }

    const laneY = y
    const hRuns: HorRun[] = sorted.map((run, i) => {
      const startT = Date.parse(run.started_at)
      const endT = Date.parse(lastStamp(run))
      const open = run.ended_at == null && run.status === 'unknown'
      const startX = x(startT)
      const endX = open ? W - R : x(endT)
      const segs: HorSeg[] = run.phases.map((p, j) => {
        const s = Date.parse(p.at)
        const isLast = j === run.phases.length - 1
        const e = isLast && open ? W - R : x(Date.parse(run.phases[j + 1]?.at ?? lastStamp(run)))
        // the terminal phase is a state cap — it persists past the run, so it
        // never renders narrower than a visible sliver
        const minW = isLast ? 6 : 1.5
        return { phase: p.phase, x: x(s), w: Math.max(minW, e - x(s)), open: isLast && open }
      })
      return {
        run,
        x: startX,
        w: Math.max(3, endX - startX),
        y: laneY + LANE_HEAD + i * ROW_H + 16,
        segs,
        open,
      }
    })

    const height = LANE_HEAD + sorted.length * ROW_H + LANE_FOOT
    const rangeLabel = `${new Date(t0).toISOString().slice(11, 16)} → ${new Date(t1)
      .toISOString()
      .slice(11, 16)} UTC`
    lanes.push({ dayLabel: fmtDayLong(`${day}T00:00:00Z`), rangeLabel, y: laneY, height, ticks, runs: hRuns })
    y += height + 22
  }

  return { lanes, height: y }
}

const LEGEND: { label: string; phase: TaskPhase }[] = [
  { label: 'executing', phase: 'EXECUTING' },
  { label: 'validating', phase: 'VALIDATING' },
  { label: 'committed', phase: 'COMMITTED' },
  { label: 'failed', phase: 'FAILED' },
  { label: 'blocked', phase: 'BLOCKED' },
  { label: 'rolled back', phase: 'ROLLED_BACK' },
  { label: 'awaiting you — amber', phase: 'AWAITING_HUMAN' },
]

// ── The horizon SVG ─────────────────────────────────────────────────────────

function Horizon({
  selectedId,
  onSelect,
}: {
  selectedId: string
  onSelect: (id: string) => void
}) {
  const { lanes, height } = useMemo(buildLanes, [])

  const onRunKey = (e: ReactKeyboardEvent<SVGGElement>, id: string) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      onSelect(id)
    }
  }

  return (
    <svg
      className="am-horizon"
      viewBox={`0 0 ${W} ${height}`}
      role="group"
      aria-label="Execution horizon — five runs across three day-lanes, December 11 to 13, each lane scaled to its own hours"
    >
      <defs>
        <pattern
          id="am-hatch"
          width="6"
          height="6"
          patternUnits="userSpaceOnUse"
          patternTransform="rotate(45)"
        >
          <rect className="am-hatch-bg" width="6" height="6" />
          <line className="am-hatch-line" x1="0" y1="0" x2="0" y2="6" strokeWidth="1.4" />
        </pattern>
      </defs>

      {lanes.map((lane) => (
        <g key={lane.dayLabel} className="am-hlane">
          <text className="am-h-day" x={L} y={lane.y + 18}>
            {lane.dayLabel}
            <tspan className="am-h-range" dx="12">
              {lane.rangeLabel}
            </tspan>
          </text>
          <line
            className="am-h-lanerail"
            x1={L}
            y1={lane.y + lane.height - LANE_FOOT + 12}
            x2={W - R}
            y2={lane.y + lane.height - LANE_FOOT + 12}
          />
          {lane.ticks.map((tick) => (
            <g key={`${lane.dayLabel}-${tick.label}`} className="am-h-tick">
              <line
                x1={tick.x}
                y1={lane.y + LANE_HEAD - 8}
                x2={tick.x}
                y2={lane.y + lane.height - LANE_FOOT + 12}
              />
              <text x={tick.x} y={lane.y + lane.height - 6} textAnchor="middle">
                {tick.label}
              </text>
            </g>
          ))}
          {lane.runs.map((hr) => {
            const sel = hr.run.id === selectedId
            const label = `${hr.run.id} · ${statusWord(hr.run)} · ${fmtDur(hr.run.duration_ms)}${
              hr.open ? ' · open' : ''
            }`
            // A run that starts on the right half of the wall gets its label
            // on the left of its bar, so nothing is ever clipped.
            const labelRight = hr.x > W * 0.6
            const labelX = labelRight ? hr.x - 10 : hr.x
            const anchor = labelRight ? 'end' : 'start'
            const boxX = labelRight ? Math.max(L, hr.x - 254) : hr.x - 9
            const boxW = labelRight
              ? hr.x + hr.w - boxX + 12
              : Math.max(hr.w + 18, 240)
            return (
              <g
                key={hr.run.id}
                className={`am-hrun${sel ? ' is-sel' : ''}`}
                role="button"
                tabIndex={0}
                aria-pressed={sel}
                aria-label={`${label} — ${hr.run.label}`}
                onClick={() => onSelect(hr.run.id)}
                onKeyDown={(e) => onRunKey(e, hr.run.id)}
              >
                <rect
                  className="am-h-ring"
                  x={boxX}
                  y={hr.y - 24}
                  width={boxW}
                  height={BAR_H + 30}
                  rx={9}
                />
                <text
                  className="am-h-label"
                  x={labelX}
                  y={hr.y - 8}
                  textAnchor={anchor}
                >
                  {label}
                </text>
                <clipPath id={`am-clip-${hr.run.id}`}>
                  <rect x={hr.x} y={hr.y} width={hr.w} height={BAR_H} rx={BAR_H / 2.6} />
                </clipPath>
                <g clipPath={`url(#am-clip-${hr.run.id})`}>
                  <rect className="am-h-under" x={hr.x} y={hr.y} width={hr.w} height={BAR_H} />
                  {hr.segs.map((seg, i) => (
                    <rect
                      key={`${hr.run.id}-${i}-${seg.phase}`}
                      className={`am-seg am-seg--${seg.phase}${seg.open ? ' am-seg--open' : ''}`}
                      x={seg.x}
                      y={hr.y}
                      width={seg.w}
                      height={BAR_H}
                    />
                  ))}
                </g>
                {hr.open && (
                  <text className="am-h-open" x={W - R} y={hr.y - 8} textAnchor="end">
                    still awaiting you
                  </text>
                )}
                {/* generous click target: label + bar */}
                <rect
                  className="am-h-hit"
                  x={boxX}
                  y={hr.y - 24}
                  width={boxW}
                  height={BAR_H + 30}
                  fill="transparent"
                />
              </g>
            )
          })}
        </g>
      ))}
    </svg>
  )
}

// ── Tool calls (with the room's one filter/search) ──────────────────────────

function ToolCalls({ run }: { run: Run }) {
  const [q, setQ] = useState('')
  const [tier, setTier] = useState<'all' | 'T2' | 'T1'>('all')

  const needle = q.trim().toLowerCase()
  const calls = run.toolCalls.filter((c) => {
    if (tier !== 'all' && c.tier !== tier) return false
    if (needle === '') return true
    return `${c.tool} ${c.argv_or_target} ${c.summary} ${c.outcome}`.toLowerCase().includes(needle)
  })

  return (
    <div className="am-sec">
      <h3 className="am-sec-title">
        tool calls
        <span className="am-sec-sub am-mono">
          {calls.length} of {run.toolCalls.length} shown
        </span>
      </h3>
      <div className="am-filter">
        <label className="am-searchwrap">
          <span className="am-sr">Filter tool calls</span>
          <input
            className="am-search"
            type="search"
            value={q}
            placeholder="filter by tool, target, outcome…"
            onChange={(e) => setQ(e.target.value)}
          />
        </label>
        <div className="am-tierbtns" role="group" aria-label="Filter by mediation tier">
          {(
            [
              ['all', 'all tiers'],
              ['T2', 'Mediated (T2)'],
              ['T1', 'Observed (T1)'],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              className={`am-tierbtn${tier === key ? ' is-sel' : ''}`}
              aria-pressed={tier === key}
              onClick={() => setTier(key)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {run.toolCalls.length === 0 ? (
        <p className="am-empty">No tool calls recorded for this run.</p>
      ) : calls.length === 0 ? (
        <p className="am-empty">No calls match this filter — the wall holds {run.toolCalls.length}.</p>
      ) : (
        <Scroll label="Tool calls — scrollable table">
          <table className="am-tctable">
            <thead>
              <tr>
                <th scope="col">time</th>
                <th scope="col">tool</th>
                <th scope="col">target</th>
                <th scope="col">tier</th>
                <th scope="col">outcome</th>
                <th scope="col">duration</th>
                <th scope="col">digests</th>
                <th scope="col">what happened</th>
              </tr>
            </thead>
            <tbody>
              {calls.map((c) => (
                <tr key={c.id}>
                  <td className="am-mono am-td-time">{fmtClock(c.at)}</td>
                  <td className="am-mono">{c.tool}</td>
                  <td className="am-mono am-td-target">{c.argv_or_target}</td>
                  <td>
                    <TierChip tier={c.tier} />
                  </td>
                  <td>
                    <span className={`am-out am-out--${c.outcome}`}>{c.outcome}</span>
                  </td>
                  <td className="am-mono">{c.duration_ms != null ? fmtDur(c.duration_ms) : '—'}</td>
                  <td>
                    {c.pre_sha256 || c.post_sha256 ? (
                      <span className="am-dig">
                        {c.pre_sha256 && (
                          <HashBtn hash={c.pre_sha256} label={`pre_sha256 — ${c.id}`} chars={6} />
                        )}
                        {c.pre_sha256 && c.post_sha256 && <span className="am-dig-arrow">→</span>}
                        {c.post_sha256 && (
                          <HashBtn hash={c.post_sha256} label={`post_sha256 — ${c.id}`} chars={6} />
                        )}
                      </span>
                    ) : (
                      <span className="am-td-dim">—</span>
                    )}
                  </td>
                  <td className="am-td-sum">{c.summary}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Scroll>
      )}
      <p className="am-sec-note">
        Every mediated call was journalled before its decision — the ledger saw
        each proposal first. Observed rows record what an outside watcher saw,
        never what the harness claims.
      </p>
    </div>
  )
}

// ── The calm detail panel ───────────────────────────────────────────────────

function RunDetail({ run }: { run: Run }) {
  const m = run.mandate
  const sb = run.sandbox

  return (
    <article className="am-detail" aria-label={`Run detail — ${run.id}`}>
      <header className="am-detail-head">
        <p className="am-kicker">
          run detail · <span className="am-mono">{run.id}</span>
        </p>
        <h2 className="am-detail-title">{run.label}</h2>
        <p className="am-detail-words">
          <span
            className={
              run.status === 'unknown'
                ? 'am-word am-word--await'
                : run.status === 'incomplete'
                  ? 'am-word am-word--incomplete'
                  : 'am-word'
            }
          >
            {statusWord(run)}
          </span>
          <span className="am-word-sep">·</span>
          <span
            className={
              run.bundle && run.bundle.verification.state !== 'VERIFIED'
                ? 'am-word am-word--incomplete'
                : run.status === 'unknown'
                  ? 'am-word am-word--await'
                  : 'am-word'
            }
          >
            {verifyWord(run)}
          </span>
        </p>
        <p className="am-detail-summary">{run.summary}</p>
        <p className="am-detail-caveat">{run.caveat}</p>
        <Fields>
          <Field k="started">{fmtStamp(run.started_at)}</Field>
          <Field k={run.ended_at ? 'ended' : 'open at'}>
            {run.ended_at ? fmtStamp(run.ended_at) : 'no end recorded — parked, not resumable'}
          </Field>
          <Field k="duration">{fmtDur(run.duration_ms)}</Field>
          <Field k="workspace">
            <span className="am-mono">{run.workspace.path}</span>
          </Field>
          <Field k="harness">
            {run.task.harness} <span className="am-mono">{run.task.harness_version}</span> ·{' '}
            {run.task.modality}
          </Field>
        </Fields>
      </header>

      <div className="am-detail-body">
        <section className="am-sec">
          <h3 className="am-sec-title">the task</h3>
          <p className="am-goal">{run.task.goal}</p>
        </section>

        <section className="am-sec">
          <h3 className="am-sec-title">the mandate</h3>
          <Fields>
            <Field k="mandate">
              <span className="am-mono">{m.id}</span> · basis {m.basis}
            </Field>
            <Field k="requester">
              {m.requester_asserted.id} <span className="am-td-dim">({m.requester_asserted.kind})</span>
            </Field>
            <Field k="identity assurance">{m.identity_assurance} — never authenticated</Field>
            <Field k="policy">
              {m.policy.label} · <HashBtn hash={m.policy.sha256} label={`policy sha256 — ${m.id}`} />
            </Field>
            <Field k="scope">
              <span className="am-mono">{m.scope.workspace}</span> · {m.scope.permission_mode}
            </Field>
            <Field k="budget">
              {fmtInt(m.scope.budget.tokens)} tokens · {m.scope.budget.wall_clock_minutes} min wall
              clock
            </Field>
          </Fields>
        </section>

        <section className="am-sec">
          <h3 className="am-sec-title">phases</h3>
          <ol className="am-phases">
            {run.phases.map((p, i) => (
              <li
                key={`${p.phase}-${i}`}
                className={p.phase === 'AWAITING_HUMAN' ? 'am-phase am-phase--await' : 'am-phase'}
              >
                <span className="am-mono am-phase-at">{fmtClock(p.at)}</span>
                <span className="am-phase-name">{p.phase}</span>
                {p.note && <span className="am-phase-note">{p.note}</span>}
              </li>
            ))}
          </ol>
        </section>

        <ToolCalls run={run} />

        <section className="am-sec">
          <h3 className="am-sec-title">the sandbox</h3>
          <p className="am-sandbox">
            {sb.backend} · {sb.isolation} isolation · {fmtInt(sb.memory_mb)} MB · {sb.cpu_cores}{' '}
            {sb.cpu_cores === 1 ? 'core' : 'cores'} · timeout {fmtInt(sb.timeout_seconds)}s ·
            network {sb.network ? 'allowed' : 'denied'} · jail{' '}
            <span className="am-mono">{sb.workspace_jail}</span>
          </p>
          <p className="am-sec-note">
            The jail is the boundary of the world: writes resolve inside it or
            they do not happen.
          </p>
        </section>

        <section className="am-sec">
          <h3 className="am-sec-title">
            policy decisions
            <span className="am-sec-sub">deterministic — no model was consulted</span>
          </h3>
          {run.policy.length === 0 ? (
            <p className="am-empty">No policy decisions recorded for this run.</p>
          ) : (
            run.policy.map((p) => (
              <article
                key={p.id}
                className={
                  p.decision === 'STATUS_BLOCKED' ? 'am-pol am-pol--blocked' : 'am-pol'
                }
              >
                <p className="am-pol-verdict">
                  {p.decision === 'STATUS_BLOCKED' ? 'blocked' : 'approved'}
                </p>
                <p className="am-pol-meta am-mono">
                  {p.permission} · risk {p.risk_score.toFixed(2)} ·{' '}
                  {p.requires_human_gate ? 'human gate required' : 'no human gate'}
                </p>
                {p.anti_goal_match != null && (
                  <p className="am-pol-antigoal">anti-goal match: {p.anti_goal_match}</p>
                )}
                <p className="am-pol-proposed">
                  proposed: <span className="am-mono">{p.proposed}</span>
                </p>
                <p className="am-pol-reason">{p.reason}</p>
                <p className="am-pol-journal">
                  journalled before the decision — the ledger saw the proposal first
                </p>
              </article>
            ))
          )}
        </section>
      </div>
    </article>
  )
}

// ── THE WALL ────────────────────────────────────────────────────────────────

export function RoomWall({
  runId,
  onSelect,
}: {
  runId: string
  onSelect: (id: string) => void
}) {
  const run = getRun(runId) ?? primaryRun

  return (
    <div className="am-wallroom">
      <RoomHead
        kicker="the wall · executions"
        title="Five runs, three days, one horizon"
        lead="Every execution is a ridge on this wall — time across, phases within. Select a run to read it quietly below."
      />

      <div
        className="am-hwrap"
        tabIndex={0}
        role="region"
        aria-label="Execution horizon timeline — scrolls horizontally on narrow screens"
      >
        <Horizon selectedId={run.id} onSelect={onSelect} />
      </div>

      <div className="am-hlegend" aria-hidden="true">
        <span className="am-hlegend-title">phases</span>
        {LEGEND.map((l) => (
          <span key={l.phase} className="am-hlegend-item">
            <span className={`am-hlegend-swatch am-seg--${l.phase}`} />
            {l.label}
          </span>
        ))}
        <span className="am-hlegend-note">
          each lane is one day, scaled to its own hours — read durations within a lane, not across lanes
        </span>
      </div>

      <div className="am-runrow" role="group" aria-label="Select a run">
        {RUNS.map((r) => (
          <button
            key={r.id}
            type="button"
            className={`am-runchip${r.id === run.id ? ' is-sel' : ''}`}
            aria-pressed={r.id === run.id}
            onClick={() => onSelect(r.id)}
          >
            <span className="am-mono">{r.id}</span>
            <span className="am-runchip-status">{statusWord(r)}</span>
          </button>
        ))}
      </div>

      <RunDetail run={run} />
    </div>
  )
}
