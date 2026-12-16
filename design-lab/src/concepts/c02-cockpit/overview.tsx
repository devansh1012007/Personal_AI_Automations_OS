// ─────────────────────────────────────────────────────────────────────────────
// Concept 02 — Overview: the fleet console
// Runs (LED fleet rows), attention queue, workspaces, mediation coverage
// (T2/T1 split), and telemetry sparklines. The right zone carries the stream.
// ─────────────────────────────────────────────────────────────────────────────
import { useMemo, useState } from 'react'
import { ATTENTION, RUNS, WORKSPACES } from '../../data/scenario'
import type { Run, RunScenarioStatus } from '../../data/types'
import {
  Chip, Icon, KV, Led, Panel, ScrollX, Sparkline, Th, UnknownBadge, VerifyChip,
  fmtBytes, fmtDayTime, fmtDur, fmtNum, runStatusLabel, runStatusTone, severityTone, useCk,
} from './ui'

type StatusFilter = 'all' | RunScenarioStatus

export function Overview() {
  const ck = useCk()
  const [status, setStatus] = useState<StatusFilter>('all')
  const [q, setQ] = useState('')
  const [expanded, setExpanded] = useState<string | null>(null)

  const counts = useMemo(() => {
    const c: Record<string, number> = { all: RUNS.length }
    for (const r of RUNS) c[r.status] = (c[r.status] ?? 0) + 1
    return c
  }, [])

  const query = q.trim().toLowerCase()
  const filtered = RUNS.filter((r) => {
    if (status !== 'all' && r.status !== status) return false
    if (!query) return true
    return (
      r.id.includes(query) ||
      r.label.toLowerCase().includes(query) ||
      r.task.goal.toLowerCase().includes(query) ||
      r.mandate.id.toLowerCase().includes(query)
    )
  })

  const t2 = RUNS.reduce((n, r) => n + r.toolCalls.filter((c) => c.tier === 'T2').length, 0)
  const t1 = RUNS.reduce((n, r) => n + r.toolCalls.filter((c) => c.tier === 'T1').length, 0)
  const totalEvents = RUNS.reduce((n, r) => n + r.events.length, 0)

  const chips: { id: StatusFilter; label: string; tone?: 'green' | 'red' | 'cyan' | 'amber' }[] = [
    { id: 'all', label: 'ALL' },
    { id: 'committed', label: 'COMMITTED', tone: 'green' },
    { id: 'blocked', label: 'BLOCKED', tone: 'red' },
    { id: 'recovered', label: 'RECOVERED', tone: 'cyan' },
    { id: 'incomplete', label: 'INCOMPLETE', tone: 'amber' },
    { id: 'unknown', label: 'UNKNOWN', tone: 'amber' },
  ]

  return (
    <>
      {/* ── Runs — fleet ───────────────────────────────────────────────────── */}
      <Panel
        label="Runs — fleet"
        span={12}
        right={
          <span className="ck-panel-right">
            <span className="ck-search">
              <Icon n="search" size={12} />
              <input
                type="text"
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="Filter runs…"
                aria-label="Filter runs by id, label, goal"
                spellCheck={false}
              />
            </span>
          </span>
        }
      >
        <div className="ck-chips" role="group" aria-label="Filter runs by status">
          {chips.map((c) => (
            <button
              key={c.id}
              type="button"
              className={`ck-fchip${status === c.id ? ' is-on' : ''}`}
              onClick={() => setStatus(c.id)}
              aria-pressed={status === c.id}
            >
              {c.tone ? <Led tone={c.tone as 'green' | 'red' | 'cyan' | 'amber'} size={6} pulse={false} /> : null}
              {c.label}
              <span className="ck-fchip-n ck-mono">{counts[c.id] ?? 0}</span>
            </button>
          ))}
        </div>

        <ScrollX label="Fleet runs table">
          <div className="ck-table ck-table--runs" aria-label="Fleet runs">
            <Th cols={['', 'run', 'label', 'status', 'verification', 'duration', '']} />
            {filtered.map((r) => {
              const isOpen = expanded === r.id
              return (
                <div key={r.id} className={`ck-trow-g${isOpen ? ' is-open' : ''}`}>
                  <div className="ck-trow">
                    <span className="ck-td ck-td--led">
                      <Led
                        tone={runStatusTone(r.status)}
                        pulse={r.status === 'unknown' || r.status === 'incomplete'}
                      />
                    </span>
                    <button
                      type="button"
                      className="ck-td ck-td--id ck-mono ck-link"
                      onClick={() => ck.selectRun(r.id, 'inspector')}
                      title={`Open ${r.id} in the run inspector`}
                    >
                      {r.id}
                    </button>
                    <span className="ck-td ck-td--label">{r.label}</span>
                    <span className="ck-td ck-td--status">
                      {r.status === 'unknown' ? <UnknownBadge size={12} /> : null}
                      <span className={`ck-stat ck-stat--${runStatusTone(r.status)}`}>
                        {runStatusLabel(r.status)}
                      </span>
                    </span>
                    <span className="ck-td ck-td--ver">
                      {r.bundle ? <VerifyChip state={r.bundle.verification.state} /> : (
                        <span className="ck-dim ck-mono">no bundle</span>
                      )}
                    </span>
                    <span className="ck-td ck-td--dur ck-mono">{fmtDur(r.duration_ms)}</span>
                    <button
                      type="button"
                      className="ck-td ck-td--x"
                      onClick={() => setExpanded(isOpen ? null : r.id)}
                      aria-expanded={isOpen}
                      aria-label={`${isOpen ? 'Collapse' : 'Expand'} ${r.id}`}
                    >
                      <Icon n="chev-d" size={13} className={isOpen ? 'is-flipped' : ''} />
                    </button>
                  </div>
                  {isOpen ? <RunDetail run={r} /> : null}
                </div>
              )
            })}
            {filtered.length === 0 ? <p className="ck-pin-empty">No runs match the filter.</p> : null}
          </div>
        </ScrollX>
      </Panel>

      {/* ── Attention queue ────────────────────────────────────────────────── */}
      <Panel label="Attention queue" span={5} right={<span className="ck-panel-right ck-mono">{ATTENTION.length} open</span>}>
        <ul className="ck-att">
          {ATTENTION.map((a) => (
            <li key={a.id} className={`ck-att-row ck-att--${a.severity}`}>
              <span className="ck-att-led">
                <Led tone={severityTone(a.severity)} />
              </span>
              <div className="ck-att-body">
                <p className="ck-att-title">
                  {a.severity === 'critical' ? <Icon n="alert" size={12} /> : null} {a.title}
                </p>
                <p className="ck-att-detail">{a.detail}</p>
                <p className="ck-att-meta ck-mono">
                  <span>{fmtDayTime(a.at)}</span>
                  {a.run_id ? (
                    <button type="button" className="ck-link ck-mono" onClick={() => ck.selectRun(a.run_id!, 'inspector')}>
                      {a.run_id} →
                    </button>
                  ) : null}
                </p>
              </div>
            </li>
          ))}
        </ul>
      </Panel>

      {/* ── Mediation coverage ─────────────────────────────────────────────── */}
      <Panel label="Mediation coverage" span={4} right={<span className="ck-panel-right ck-mono">{t2 + t1} calls</span>}>
        <div className="ck-med">
          <div
            className="ck-med-bar"
            role="img"
            aria-label={`Mediation split across all runs: ${t2} Mediated (T2) calls, ${t1} Observed (T1) sweeps`}
          >
            <span className="ck-med-t2" style={{ flexGrow: t2 }} />
            <span className="ck-med-t1" style={{ flexGrow: t1 }} />
          </div>
          <div className="ck-med-legend">
            <span className="ck-med-li"><Led tone="cyan" pulse={false} size={7} /> Mediated (T2) <b className="ck-mono">{t2}</b></span>
            <span className="ck-med-li"><Led tone="violet" pulse={false} size={7} /> Observed (T1) <b className="ck-mono">{t1}</b></span>
          </div>
          <ul className="ck-med-rows">
            {RUNS.map((r) => {
              const a = r.toolCalls.filter((c) => c.tier === 'T2').length
              const b = r.toolCalls.filter((c) => c.tier === 'T1').length
              return (
                <li key={r.id}>
                  <span className="ck-mono ck-dim">{r.id.replace('run-', '')}</span>
                  <span className="ck-med-mini">
                    <i style={{ flexGrow: a }} className="t2" />
                    <i style={{ flexGrow: b }} className="t1" />
                  </span>
                  <span className="ck-mono ck-dim">{a}/{b}</span>
                </li>
              )
            })}
          </ul>
          <p className="ck-note">T2 proves a call crossed a PAA boundary; T1 discovers what changed from outside. A file delta is never upgraded to a tool call.</p>
        </div>
      </Panel>

      {/* ── Telemetry ──────────────────────────────────────────────────────── */}
      <Panel label="Telemetry" span={3} right={<span className="ck-panel-right ck-mono">{fmtNum(totalEvents)} events</span>}>
        <div className="ck-tel">
          <div className="ck-tel-row">
            <span className="ck-tel-k">run duration</span>
            <Sparkline values={RUNS.map((r) => r.duration_ms)} w={120} h={30} />
            <span className="ck-mono ck-dim">{fmtDur(RUNS[RUNS.length - 1].duration_ms)} last</span>
          </div>
          <div className="ck-tel-row">
            <span className="ck-tel-k">token budget</span>
            <Sparkline values={RUNS.map((r) => r.mandate.scope.budget.tokens)} w={120} h={30} tone="violet" />
            <span className="ck-mono ck-dim">{fmtNum(RUNS[RUNS.length - 1].mandate.scope.budget.tokens)} last</span>
          </div>
          <KV k="ledger events"><span>{fmtNum(totalEvents)}</span></KV>
          <KV k="attested bundles"><span>{RUNS.filter((r) => r.bundle).length} of {RUNS.length}</span></KV>
        </div>
      </Panel>

      {/* ── Workspaces ─────────────────────────────────────────────────────── */}
      <Panel label="Workspaces" span={12}>
        <div className="ck-ws">
          {WORKSPACES.map((w) => (
            <div key={w.path} className="ck-ws-row">
              <span className="ck-ws-label ck-mono">{w.label}</span>
              <span className="ck-ws-path ck-mono">{w.path}</span>
              <span className="ck-ws-runs ck-mono">{w.runs} runs</span>
              <span className={`ck-ws-att${w.open_attention ? ' has-att' : ''}`}>
                <Led tone={w.open_attention ? 'amber' : 'green'} pulse={false} size={6} />
                <span className="ck-mono">{w.open_attention} attention</span>
              </span>
              <span className="ck-ws-last ck-mono ck-dim">{fmtDayTime(w.last_activity)}</span>
            </div>
          ))}
        </div>
      </Panel>
    </>
  )
}

function RunDetail({ run }: { run: Run }) {
  const ck = useCk()
  const t2 = run.toolCalls.filter((c) => c.tier === 'T2').length
  const t1 = run.toolCalls.filter((c) => c.tier === 'T1').length
  return (
    <div className="ck-run-detail">
      <div className="ck-run-detail-grid">
        <div>
          <p className="ck-k">goal</p>
          <p className="ck-v">{run.task.goal}</p>
          <p className="ck-k">summary</p>
          <p className="ck-v">{run.summary}</p>
          <p className="ck-k">caveat</p>
          <p className="ck-v ck-v--caveat">{run.caveat}</p>
        </div>
        <div>
          <KV k="mandate">{run.mandate.id} · {run.mandate.basis}</KV>
          <KV k="harness">{run.task.harness} {run.task.harness_version}</KV>
          <KV k="window">{fmtDayTime(run.started_at)} → {run.ended_at ? fmtDayTime(run.ended_at) : 'open'}</KV>
          <KV k="tool calls">Mediated (T2) {t2} · Observed (T1) {t1}</KV>
          {run.workspace.files.length ? (
            <KV k="workspace">{run.workspace.files.length} files · {fmtBytes(run.workspace.files.reduce((n, f) => n + f.size_bytes, 0))}</KV>
          ) : (
            <KV k="workspace">no changes</KV>
          )}
        </div>
      </div>
      <div className="ck-run-detail-actions">
        <button type="button" className="ck-btn" onClick={() => ck.selectRun(run.id, 'inspector')}>
          <Icon n="focus" size={13} /> Open in inspector
        </button>
        <button type="button" className="ck-btn" onClick={() => ck.selectRun(run.id, 'evidence')} disabled={!run.bundle && run.workspace.files.length === 0}>
          <Icon n="file" size={13} /> Evidence
        </button>
        {run.recovery ? (
          <button type="button" className="ck-btn" onClick={() => ck.selectRun(run.id, 'recovery')}>
            <Icon n="rotate" size={13} /> Recovery
          </button>
        ) : null}
        <Chip tone={run.mandate.basis === 'explicit' ? 'cyan' : 'amber'}>
          {run.mandate.basis} basis
        </Chip>
      </div>
    </div>
  )
}
