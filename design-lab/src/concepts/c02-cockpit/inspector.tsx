// ─────────────────────────────────────────────────────────────────────────────
// Concept 02 — Run inspector
// Mandate header, sandbox spec (locked network), lifecycle phase strip, tool
// calls with tier + mediation + outcome, policy decisions with risk bars, the
// timeline scrubber, and the ledger event list synced to the playhead.
// ─────────────────────────────────────────────────────────────────────────────
import { useEffect, useRef, useState } from 'react'
import { RUNS } from '../../data/scenario'
import { Timeline } from './timeline'
import {
  Chip, Icon, KV, Led, Panel, RiskBar, ScrollX, ShaChip, Th, TierChip,
  fmtDayTime, fmtDur, fmtTime, outcomeTone, runStatusLabel, runStatusTone, useCk,
} from './ui'

export function Inspector() {
  const ck = useCk()
  const run = ck.run
  const [openTool, setOpenTool] = useState<string | null>(null)
  const [openPolicy, setOpenPolicy] = useState<string | null>(null)
  const activeRowRef = useRef<HTMLButtonElement | null>(null)

  // keep the active event visible when the scrubber moves
  useEffect(() => {
    activeRowRef.current?.scrollIntoView({ block: 'nearest' })
  }, [ck.activeEventIdx])

  const currentPhase = run.phases[run.phases.length - 1]

  return (
    <>
      {/* ── Run selector + header ──────────────────────────────────────────── */}
      <Panel label="Run" span={12}>
        <div className="ck-runsel" role="group" aria-label="Select run">
          {RUNS.map((r) => (
            <button
              key={r.id}
              type="button"
              className={`ck-runsel-b ck-mono${r.id === ck.runId ? ' is-on' : ''}`}
              onClick={() => ck.selectRun(r.id)}
              aria-pressed={r.id === ck.runId}
              title={r.label}
            >
              <Led tone={runStatusTone(r.status)} pulse={false} size={6} />
              {r.id}
            </button>
          ))}
        </div>
        <div className="ck-runhead">
          <div className="ck-runhead-l">
            <span className={`ck-runstat ck-runstat--${runStatusTone(run.status)}`}>
              <Led tone={runStatusTone(run.status)} pulse={run.status === 'unknown' || run.status === 'incomplete'} />
              {runStatusLabel(run.status)}
            </span>
            <h2 className="ck-runtitle">{run.label}</h2>
            <p className="ck-rungoal">{run.task.goal}</p>
          </div>
          <div className="ck-runhead-r">
            <KV k="window">{fmtDayTime(run.started_at)} → {run.ended_at ? fmtTime(run.ended_at) : 'open'}</KV>
            <KV k="duration">{fmtDur(run.duration_ms)}</KV>
            <KV k="harness">{run.task.harness} · {run.task.harness_version} · {run.task.modality}</KV>
          </div>
        </div>
        <p className="ck-caveat"><Icon n="alert" size={12} /> {run.caveat}</p>
      </Panel>

      {/* ── Mandate ────────────────────────────────────────────────────────── */}
      <Panel label="Mandate" span={6} right={<span className="ck-panel-right ck-mono">{run.mandate.id}</span>}>
        <div className="ck-mandate">
          <p className="ck-mandate-line">
            <span className="ck-mono ck-mandate-id">{run.mandate.id}</span>
            <Chip tone={run.mandate.basis === 'explicit' ? 'cyan' : 'amber'}>{run.mandate.basis} basis</Chip>
            <Chip tone="neutral">identity: {run.mandate.identity_assurance}</Chip>
            <Chip tone={run.mandate.policy.profile === 'workspace_write' ? 'cyan' : 'amber'}>
              {run.mandate.policy.profile}
            </Chip>
          </p>
          <div className="ck-mandate-grid">
            <KV k="requester (asserted)">{run.mandate.requester_asserted.kind} · {run.mandate.requester_asserted.id}</KV>
            <KV k="policy profile">{run.mandate.policy.label}</KV>
            <div className="ck-kv">
              <span className="ck-kv-k">policy sha256</span>
              <span className="ck-kv-v"><ShaChip sha={run.mandate.policy.sha256} toast={ck.toast} /></span>
            </div>
            <KV k="workspace">{run.mandate.scope.workspace}</KV>
            <KV k="permission mode">{run.mandate.scope.permission_mode}</KV>
            <KV k="budget">{run.mandate.scope.budget.tokens.toLocaleString('en-US')} tokens · {run.mandate.scope.budget.wall_clock_minutes} min</KV>
          </div>
          {run.mandate.basis !== 'explicit' ? (
            <p className="ck-note">Inferred basis is recorded as evidence that no authority was explicitly granted.</p>
          ) : null}
        </div>
      </Panel>

      {/* ── Sandbox spec ───────────────────────────────────────────────────── */}
      <Panel label="Sandbox spec" span={6}>
        <div className="ck-sandbox">
          <KV k="backend">{run.sandbox.backend}</KV>
          <KV k="isolation">{run.sandbox.isolation}</KV>
          <KV k="memory / cpu">{run.sandbox.memory_mb} MB · {run.sandbox.cpu_cores} cores</KV>
          <KV k="timeout">{run.sandbox.timeout_seconds}s</KV>
          <KV k="workspace jail">{run.sandbox.workspace_jail}</KV>
          <div className="ck-kv ck-kv--net">
            <span className="ck-kv-k">network</span>
            <span className="ck-kv-v ck-netlock">
              <Icon n="lock" size={13} />
              <span className="ck-mono">false</span>
              <span className="ck-netlock-note">egress denied — no PERM_NET_EGRESS granted</span>
            </span>
          </div>
        </div>
      </Panel>

      {/* ── Lifecycle phases ───────────────────────────────────────────────── */}
      <Panel
        label="Lifecycle phases"
        span={12}
        right={<span className="ck-panel-right">current: <b className={`ck-stat ck-stat--${phaseTone(currentPhase.phase)}`}>{currentPhase.phase}</b></span>}
      >
        <ol className="ck-phases">
          {run.phases.map((p, i) => {
            const isCurrent = i === run.phases.length - 1
            return (
              <li
                key={`${p.phase}-${p.at}`}
                className={`ck-phase ck-phase--${phaseTone(p.phase)}${isCurrent ? ' is-current' : ''}`}
                title={`${p.phase} at ${fmtTime(p.at)}${p.note ? ` — ${p.note}` : ''}`}
              >
                <span className="ck-phase-led">
                  <Led tone={phaseTone(p.phase)} pulse={isCurrent} size={7} />
                </span>
                <span className="ck-phase-name ck-mono">{p.phase}</span>
                <span className="ck-phase-at ck-mono">{fmtTime(p.at)}</span>
                {p.note ? <span className="ck-phase-note">{p.note}</span> : null}
              </li>
            )
          })}
        </ol>
      </Panel>

      {/* ── Timeline scrubber ──────────────────────────────────────────────── */}
      <div className="ck-panel ck-s12 ck-tl-panel">
        <Timeline
          run={run}
          events={run.events}
          activeIdx={ck.activeEventIdx}
          onSelect={ck.setActiveEventIdx}
        />
      </div>

      {/* ── Tool calls ─────────────────────────────────────────────────────── */}
      <Panel
        label="Tool calls"
        span={7}
        right={
          <span className="ck-panel-right ck-mono">
            {run.toolCalls.filter((c) => c.tier === 'T2').length} Mediated (T2) · {run.toolCalls.filter((c) => c.tier === 'T1').length} Observed (T1)
          </span>
        }
      >
        <ScrollX label="Tool calls table">
          <div className="ck-table ck-table--tools" aria-label="Tool calls">
            <Th cols={['at', 'tool', 'target / argv', 'tier', 'outcome', 'dur', '']} />
            {run.toolCalls.map((c) => {
              const open = openTool === c.id
              return (
                <div key={c.id} className={`ck-trow-g${open ? ' is-open' : ''}`}>
                  <div className="ck-trow">
                    <span className="ck-td ck-mono">{fmtTime(c.at)}</span>
                    <span className="ck-td ck-td--tool ck-mono">{c.tool}</span>
                    <span className="ck-td ck-td--target ck-mono" title={c.argv_or_target}>{c.argv_or_target}</span>
                    <span className="ck-td"><TierChip tier={c.tier} /></span>
                    <span className="ck-td">
                      <span className={`ck-outcome ck-outcome--${c.outcome}`}>
                        <Led tone={outcomeTone(c.outcome)} pulse={false} size={6} />
                        {c.outcome}
                      </span>
                    </span>
                    <span className="ck-td ck-mono ck-dim">{c.duration_ms != null ? fmtDur(c.duration_ms) : '—'}</span>
                    <button
                      type="button"
                      className="ck-td ck-td--x"
                      onClick={() => setOpenTool(open ? null : c.id)}
                      aria-expanded={open}
                      aria-label={`${open ? 'Collapse' : 'Expand'} tool call ${c.label}`}
                    >
                      <Icon n="chev-d" size={13} className={open ? 'is-flipped' : ''} />
                    </button>
                  </div>
                  {open ? (
                    <div className="ck-xrow">
                      <p className="ck-xrow-l">{c.label} — {c.summary}</p>
                      {c.pre_sha256 ? (
                        <p className="ck-xrow-k">pre <ShaChip sha={c.pre_sha256} toast={ck.toast} /></p>
                      ) : null}
                      {c.post_sha256 ? (
                        <p className="ck-xrow-k">post <ShaChip sha={c.post_sha256} toast={ck.toast} /></p>
                      ) : null}
                      <p className="ck-xrow-k">mediation: <span className="ck-mono">{c.mediation === 'mediated' ? 'Mediated (T2) — crossed the record proxy' : 'Observed (T1) — discovered from outside'}</span></p>
                    </div>
                  ) : null}
                </div>
              )
            })}
          </div>
        </ScrollX>
      </Panel>

      {/* ── Policy decisions ───────────────────────────────────────────────── */}
      <Panel
        label="Policy decisions"
        span={5}
        right={<span className="ck-panel-right ck-mono">{run.policy.length} evaluated · rule table, no model</span>}
      >
        <ul className="ck-policy">
          {run.policy.map((p) => {
            const open = openPolicy === p.id
            return (
              <li key={p.id} className={`ck-policy-row${open ? ' is-open' : ''}`}>
                <button type="button" className="ck-policy-main" onClick={() => setOpenPolicy(open ? null : p.id)} aria-expanded={open}>
                  <span className="ck-policy-perm ck-mono">{p.permission}</span>
                  <Chip tone={p.decision === 'STATUS_APPROVED' ? 'green' : 'red'}>
                    {p.decision === 'STATUS_APPROVED' ? 'APPROVED' : 'BLOCKED'}
                  </Chip>
                  <RiskBar value={p.risk_score} />
                </button>
                {open ? (
                  <div className="ck-policy-detail">
                    <p className="ck-xrow-k">proposed: <span className="ck-mono">{p.proposed}</span></p>
                    <p className="ck-xrow-k">at <span className="ck-mono">{fmtDayTime(p.at)}</span>
                      {p.requires_human_gate ? ' · human gate required' : ' · no human gate'}</p>
                    {p.anti_goal_match ? (
                      <p className="ck-xrow-k">anti-goal: <span className="ck-mono">{p.anti_goal_match}</span></p>
                    ) : null}
                    <p className="ck-policy-reason">{p.reason}</p>
                    <p><Chip tone="amber">journaled before decision</Chip></p>
                  </div>
                ) : null}
              </li>
            )
          })}
        </ul>
      </Panel>

      {/* ── Ledger events, synced to the scrubber ──────────────────────────── */}
      <Panel
        label="Ledger events"
        span={12}
        right={<span className="ck-panel-right ck-mono">{run.events.length} rows · synced to playhead</span>}
      >
        <div className="ck-events" aria-label="Ledger events — select a row to move the playhead">
          {run.events.map((e, i) => {
            const active = i === ck.activeEventIdx
            return (
              <button
                key={`${e.event_id}-${i}`}
                ref={active ? activeRowRef : undefined}
                type="button"
               
                className={`ck-ev${active ? ' is-active' : ''}`}
                onClick={() => ck.setActiveEventIdx(i)}
                aria-current={active}
                title={`${e.event_type} — ${e.summary}`}
              >
                <span className="ck-ev-seq ck-mono">{String(e.seq).padStart(2, '0')}</span>
                <span className="ck-ev-time ck-mono">{fmtTime(e.recorded_at)}</span>
                <span className="ck-ev-type ck-mono">{e.event_type}</span>
                <span className="ck-ev-sum">{e.summary}</span>
                <span className="ck-ev-hash ck-mono" title={`event_hash ${e.event_hash}`}>{e.event_hash.slice(0, 8)}</span>
              </button>
            )
          })}
        </div>
      </Panel>
    </>
  )
}

function phaseTone(p: string): 'green' | 'red' | 'amber' | 'cyan' | 'slate' {
  if (p === 'COMMITTED') return 'green'
  if (p === 'FAILED') return 'red'
  if (p === 'BLOCKED') return 'red'
  if (p === 'ROLLED_BACK') return 'amber'
  if (p === 'AWAITING_HUMAN') return 'amber'
  if (p === 'EXECUTING' || p === 'VALIDATING') return 'cyan'
  return 'slate'
}
