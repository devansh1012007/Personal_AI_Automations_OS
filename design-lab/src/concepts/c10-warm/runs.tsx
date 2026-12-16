// ─────────────────────────────────────────────────────────────────────────────
// Warm Workspace · Runs — the selected run's workbook
// Mandate, terms of confinement, the paper timeline, tool-calls ledger,
// policy decisions, and the grouped events ledger (sortable, inspectable).
// ─────────────────────────────────────────────────────────────────────────────

import { useMemo, useState } from 'react'
import { RUNS, getRun } from '../../data/scenario'
import type { LedgerEvent, Run, TaskPhase } from '../../data/types'
import {
  Badge, Card, Dot, GlyphChevron, GlyphPadlock, HonestyLine, Label, Meter,
  Quote, TierBadge, cx, fmtDur, fmtNum, fmtStamp, fmtTime, fmtTokens,
  MOCK_TOKENS_USED, runTone, stagger, useWw, verificationLabel,
} from './ui'

// ── Mandate card ─────────────────────────────────────────────────────────────

function MandateCard({ run }: { run: Run }) {
  const m = run.mandate
  const used = MOCK_TOKENS_USED[run.id] ?? Math.round(m.scope.budget.tokens * 0.3)
  const frac = used / m.scope.budget.tokens
  const tone = frac > 0.9 ? 'clay' : frac > 0.7 ? 'amber' : 'sage'
  const wallUsedMin = run.duration_ms / 60_000
  return (
    <Card title="Mandate" meta={`Recorded ${fmtStamp(run.started_at)}`} rot="a">
      <div className="ww-facts">
        <div className="ww-fact">
          <Label>Mandate</Label>
          <p className="ww-fact-v ww-mono">{m.id}</p>
        </div>
        <div className="ww-fact">
          <Label>Basis</Label>
          <p className="ww-fact-v">
            <Badge tone={m.basis === 'explicit' ? 'sage' : 'amber'}>{m.basis.toUpperCase()}</Badge>
          </p>
        </div>
        <div className="ww-fact">
          <Label>Requester</Label>
          <p className="ww-fact-v">{m.requester_asserted.id}</p>
          <p className="ww-fact-sub">identity ASSERTED</p>
        </div>
        <div className="ww-fact">
          <Label>Policy profile</Label>
          <p className="ww-fact-v ww-mono">{m.policy.profile}</p>
          <p className="ww-fact-sub">{m.policy.label}</p>
        </div>
      </div>
      <HonestyLine>asserted, not authenticated — the requester's identity is recorded as claimed, never proven.</HonestyLine>

      <div className="ww-scope">
        <div className="ww-scope-row">
          <Label>Scope</Label>
          <p className="ww-fact-v ww-mono">{m.scope.workspace}</p>
          <p className="ww-fact-sub">mode {m.scope.permission_mode} · harness {run.task.harness} {run.task.harness_version} · modality {run.task.modality}</p>
        </div>
        <div className="ww-scope-row">
          <Label>Token budget</Label>
          <div className="ww-meter-row">
            <Meter value={frac} tone={tone} />
            <span className="ww-meter-text"><span className="ww-num">{fmtTokens(used)}</span> / {fmtTokens(m.scope.budget.tokens)} tokens <span className="ww-mock">mock</span></span>
          </div>
        </div>
        <div className="ww-scope-row">
          <Label>Wall clock</Label>
          <p className="ww-fact-v">
            <span className="ww-num">{fmtDur(run.duration_ms)}</span>
            <span className="ww-fact-sub"> of {m.scope.budget.wall_clock_minutes} min budget</span>
          </p>
          <p className="ww-fact-sub">{wallUsedMin <= m.scope.budget.wall_clock_minutes ? 'within budget' : 'over budget'}</p>
        </div>
      </div>
    </Card>
  )
}

// ── Sandbox card ─────────────────────────────────────────────────────────────

function SandboxCard({ run }: { run: Run }) {
  const s = run.sandbox
  return (
    <Card title="Terms of confinement" meta="The sandbox envelope" rot="b">
      <div className="ww-facts">
        <div className="ww-fact">
          <Label>Backend</Label>
          <p className="ww-fact-v ww-mono">{s.backend}</p>
          <p className="ww-fact-sub">isolation {s.isolation}</p>
        </div>
        <div className="ww-fact">
          <Label>Network</Label>
          <p className="ww-fact-v">
            <Badge tone="clay" className="ww-lockbadge">
              <GlyphPadlock /> network: denied
            </Badge>
          </p>
          <p className="ww-fact-sub">no egress path exists</p>
        </div>
        <div className="ww-fact">
          <Label>Limits</Label>
          <p className="ww-fact-v"><span className="ww-num">{fmtNum(s.memory_mb)}</span> MiB · <span className="ww-num">{s.cpu_cores}</span> cores</p>
          <p className="ww-fact-sub">timeout {fmtNum(s.timeout_seconds)} s</p>
        </div>
        <div className="ww-fact">
          <Label>Workspace jail</Label>
          <p className="ww-fact-v ww-mono">{s.workspace_jail}</p>
          <p className="ww-fact-sub">writes resolve inside this path</p>
        </div>
      </div>
    </Card>
  )
}

// ── Paper timeline ───────────────────────────────────────────────────────────

function PaperTimeline({ run }: { run: Run }) {
  // Unique phases in order of first appearance; repeats get a count chip.
  const order: TaskPhase[] = []
  const counts = new Map<TaskPhase, number>()
  for (const p of run.phases) {
    if (!order.includes(p.phase)) order.push(p.phase)
    counts.set(p.phase, (counts.get(p.phase) ?? 0) + 1)
  }
  const terminal = run.phases[run.phases.length - 1].phase
  const firstAt = new Map<TaskPhase, string>()
  for (const p of run.phases) if (!firstAt.has(p.phase)) firstAt.set(p.phase, p.at)
  return (
    <Card
      title="Lifecycle" meta={`${run.phases.length} stations · terminal: ${terminal}`} rot="a"
    >
      <div className="ww-tl-scroll" tabIndex={0} role="group" aria-label="Lifecycle timeline — scrollable">
        <ol className="ww-timeline">
          {order.map((phase, i) => {
            const isTerminal = phase === terminal
            const n = counts.get(phase) ?? 1
            return (
              <li key={phase} className={cx('ww-tl-station', isTerminal && 'is-terminal')}>
                <span className="ww-tl-dot" aria-hidden="true">{i + 1}</span>
                <span className="ww-tl-name">{phase}</span>
                {n > 1 && <span className="ww-tl-count">×{n}</span>}
                <span className="ww-tl-time">{fmtTime(firstAt.get(phase) ?? '')}</span>
              </li>
            )
          })}
        </ol>
      </div>
      <p className="ww-tl-note">
        Station {order.indexOf(terminal) + 1} is the terminal phase. Repeated stations are retried
        attempts — the ledger keeps every pass, it never rewrites one.
      </p>
    </Card>
  )
}

// ── Tool-calls ledger ────────────────────────────────────────────────────────

function ToolCallsCard({ run }: { run: Run }) {
  const sys = useWw()
  return (
    <Card title="Tool calls" meta={`${run.toolCalls.length} rows — every call crossed a recorded boundary, or was seen from outside`} rot="b">
      <ul className="ww-ledger">
        {run.toolCalls.map((t) => (
          <li key={t.id}>
            <button
              type="button" className="ww-row"
              onClick={() => sys.openDrawer({ kind: 'tool', runId: run.id, call: t })}
              aria-label={`Inspect tool call: ${t.label}`}
            >
              <span className="ww-row-lead">
                <span className="ww-row-time">{fmtTime(t.at)}</span>
                <Badge tone={t.outcome === 'deny' ? 'clay' : t.outcome === 'ask' ? 'amber' : 'sage'}>{t.outcome}</Badge>
              </span>
              <span className="ww-row-main">
                <span className="ww-row-title">{t.label}</span>
                <span className="ww-row-sub ww-mono">{t.tool} · {t.argv_or_target}</span>
              </span>
              <span className="ww-row-tail">
                <TierBadge tier={t.tier} />
                {t.duration_ms != null && <span className="ww-row-dur">{fmtDur(t.duration_ms)}</span>}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </Card>
  )
}

// ── Policy decisions ─────────────────────────────────────────────────────────

function PolicyCard({ run }: { run: Run }) {
  return (
    <Card title="Policy decisions" meta={`${run.policy.length} deterministic verdicts — no model consulted`} rot="a">
      <ul className="ww-policy-list">
        {run.policy.map((p) => {
          const blocked = p.decision === 'STATUS_BLOCKED'
          const riskTone = p.risk_score >= 0.6 ? 'clay' : p.risk_score >= 0.3 ? 'amber' : 'sage'
          return (
            <li key={p.id} className="ww-policy-item">
              <div className="ww-policy-head">
                <Badge tone={blocked ? 'clay' : 'sage'}>{p.decision}</Badge>
                <span className="ww-policy-perm ww-mono">{p.permission}</span>
                <span className="ww-journal-tag"><Dot tone="sage" />journaled before decision</span>
              </div>
              <div className="ww-meter-row">
                <Meter value={p.risk_score} tone={riskTone} thin />
                <span className="ww-meter-text">risk <span className="ww-num">{p.risk_score.toFixed(2)}</span></span>
              </div>
              <Quote className="ww-mono">{p.proposed}</Quote>
              <p className="ww-policy-reason">{p.reason}</p>
              {p.anti_goal_match && (
                <p className="ww-policy-antigoal"><Dot tone="clay" />anti-goal match: {p.anti_goal_match}</p>
              )}
            </li>
          )
        })}
      </ul>
    </Card>
  )
}

// ── Events ledger ────────────────────────────────────────────────────────────

interface EventGroup { key: string; phase: TaskPhase | 'UNFOLDED'; events: LedgerEvent[] }

function groupEvents(run: Run): EventGroup[] {
  const groups: EventGroup[] = []
  for (const ev of run.events) {
    const phase = ev.phase_after ?? groups[groups.length - 1]?.phase ?? 'UNFOLDED'
    const last = groups[groups.length - 1]
    if (last && last.phase === phase) last.events.push(ev)
    else groups.push({ key: `g${groups.length}`, phase, events: [ev] })
  }
  return groups
}

function EventsCard({ run, sort, onSort }: { run: Run; sort: 'oldest' | 'newest'; onSort: (s: 'oldest' | 'newest') => void }) {
  const sys = useWw()
  const [expanded, setExpanded] = useState<Record<string, boolean>>({ g0: true })

  const groups = useMemo(() => {
    const g = groupEvents(run)
    if (sort === 'newest') {
      return g.map((x) => ({ ...x, events: [...x.events].reverse() })).reverse()
    }
    return g
  }, [run, sort])

  return (
    <Card
      title="Events ledger" rot="b"
      meta={<>{run.events.length} events · hash-chained, append-only — {sort === 'newest' ? 'newest first' : 'oldest first'}</>}
      className="ww-events-card"
    >
      <div className="ww-sort" role="group" aria-label="Sort events">
        <button
          type="button" className={cx('ww-chip', sort === 'oldest' && 'is-on')}
          role="checkbox" aria-checked={sort === 'oldest'}
          aria-label="Sort events oldest first"
          onClick={() => { onSort('oldest'); sys.announce('Events sorted oldest first') }}
        >Oldest first</button>
        <button
          type="button" className={cx('ww-chip', sort === 'newest' && 'is-on')}
          role="checkbox" aria-checked={sort === 'newest'}
          aria-label="Sort events newest first"
          onClick={() => { onSort('newest'); sys.announce('Events sorted newest first') }}
        >Newest first</button>
      </div>
      <ul className="ww-groups">
        {groups.map((g) => {
          const open = expanded[g.key] ?? false
          const first = g.events[0]
          const last = g.events[g.events.length - 1]
          return (
            <li key={g.key} className={cx('ww-group', open && 'is-open')}>
              <button
                type="button" className="ww-group-head"
                aria-expanded={open}
                aria-controls={`ww-grp-${run.id}-${g.key}`}
                onClick={() => setExpanded((s) => ({ ...s, [g.key]: !open }))}
              >
                <GlyphChevron className="ww-chevron" />
                <span className="ww-group-phase">{g.phase}</span>
                <span className="ww-group-meta">
                  {g.events.length} events · {fmtTime(first.recorded_at)}–{fmtTime(last.recorded_at)}
                </span>
              </button>
              {open && (
                <ul className="ww-group-events" id={`ww-grp-${run.id}-${g.key}`}>
                  {g.events.map((ev) => (
                    <li key={ev.event_id}>
                      <button
                        type="button" className="ww-row"
                        onClick={() => sys.openDrawer({ kind: 'event', runId: run.id, ev })}
                        aria-label={`Inspect event ${ev.seq}: ${ev.event_type}`}
                      >
                        <span className="ww-row-lead">
                          <span className="ww-row-time">{fmtTime(ev.recorded_at)}</span>
                          <span className="ww-row-seq ww-num">#{ev.seq}</span>
                        </span>
                        <span className="ww-row-main">
                          <span className="ww-row-type ww-mono">{ev.event_type}</span>
                          <span className="ww-row-sub">{ev.summary}</span>
                        </span>
                        <span className="ww-row-tail">
                          {ev.agent_role && <Badge tone="neutral" outline>{ev.agent_role}</Badge>}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </li>
          )
        })}
      </ul>
    </Card>
  )
}

// ── Runs space ───────────────────────────────────────────────────────────────

export function RunsSpace({ eventsSort, onSort }: { eventsSort: 'oldest' | 'newest'; onSort: (s: 'oldest' | 'newest') => void }) {
  const sys = useWw()
  const run = getRun(sys.runId) ?? RUNS[0]
  const idx = RUNS.findIndex((r) => r.id === run.id)
  const prev = RUNS[(idx - 1 + RUNS.length) % RUNS.length]
  const next = RUNS[(idx + 1) % RUNS.length]
  const tone = runTone(run)
  const v = verificationLabel(run)

  return (
    <div className="ww-space ww-stagger" key={`runs-${run.id}`}>
      <section className="ww-runhead" aria-labelledby="ww-runhead-h" style={stagger(0)}>
        <div className="ww-runhead-nav">
          <button
            type="button" className="ww-runnav"
            onClick={() => { sys.selectRun(prev.id); sys.announce(`Run workbook: ${prev.id} — ${prev.label}`) }}
            aria-label={`Previous run: ${prev.id} (${prev.status})`}
          >← {prev.id}</button>
          <button
            type="button" className="ww-runnav"
            onClick={() => { sys.selectRun(next.id); sys.announce(`Run workbook: ${next.id} — ${next.label}`) }}
            aria-label={`Next run: ${next.id} (${next.status})`}
          >{next.id} →</button>
        </div>
        <div className="ww-runhead-main">
          <p className="ww-kicker">Run workbook</p>
          <h2 className="ww-runhead-title" id="ww-runhead-h">{run.label}</h2>
          <p className="ww-runhead-goal">{run.task.goal}</p>
          <p className="ww-runhead-facts">
            <span className="ww-mono">{run.id}</span>
            <span className="ww-runhead-sep" aria-hidden="true">·</span>
            <Badge tone={tone}><Dot tone={tone} />{run.status}</Badge>
            <Badge tone={v.tone} outline={v.tone === 'neutral'}>{v.text}</Badge>
            <span className="ww-runhead-sep" aria-hidden="true">·</span>
            <span>{fmtStamp(run.started_at)}</span>
          </p>
        </div>
        <HonestyLine>{run.caveat}</HonestyLine>
      </section>

      <div className="ww-run-grid-1 ww-stagger">
        <MandateCard run={run} />
        <SandboxCard run={run} />
      </div>
      <PaperTimeline run={run} />
      <div className="ww-run-grid-2 ww-stagger">
        <ToolCallsCard run={run} />
        <PolicyCard run={run} />
      </div>
      <EventsCard run={run} sort={eventsSort} onSort={onSort} />
    </div>
  )
}
