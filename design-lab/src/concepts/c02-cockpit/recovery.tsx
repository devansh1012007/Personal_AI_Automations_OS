// ─────────────────────────────────────────────────────────────────────────────
// Concept 02 — Recovery
// Two consoles: run-c447a1 (resource_killed → reconciled → ROLLED_BACK, with
// checkpoints, reconciliation timeline and compensation rows) and run-5b6f30 —
// an ACTIVE DECISION module: UNKNOWN_OUTCOME is amber (never red — unknown ≠
// failure) and Inspect / Discard / Escalate record a mock decision locally.
// ─────────────────────────────────────────────────────────────────────────────
import { useState } from 'react'
import { getRun } from '../../data/scenario'
import type { RecoveryRecord, Run } from '../../data/types'
import {
  Chip, Icon, KV, Led, Panel, ShaChip, UnknownBadge,
  fmtDayTime, fmtTime, useCk,
} from './ui'

export function Recovery() {
  const ck = useCk()
  const rolled = getRun('run-c447a1')
  const parked = getRun('run-5b6f30')
  if (!rolled || !parked) return null

  return (
    <>
      {/* ── Rolled back console — run-c447a1 ───────────────────────────────── */}
      <Panel
        label="Recovery console — run-c447a1"
        span={12}
        right={<span className="ck-panel-right"><Chip tone="cyan">outcome ROLLED_BACK</Chip></span>}
      >
        <div className="ck-recovery-head">
          <p className="ck-recovery-goal">{rolled.task.goal}</p>
          <p className="ck-caveat"><Icon n="alert" size={12} /> {rolled.caveat}</p>
        </div>
      </Panel>

      <Panel label="Crash" span={4} right={<span className="ck-panel-right ck-mono">{rolled.id}</span>}>
        <div className="ck-crash">
          <p className="ck-crash-state">
            <Led tone="red" pulse={false} />
            <span className="ck-mono ck-crash-name">{rolled.recovery!.crash.state}</span>
            {rolled.recovery!.crash.killed_reason ? (
              <span className="ck-crash-reason ck-mono">killed_reason: {rolled.recovery!.crash.killed_reason}</span>
            ) : null}
          </p>
          <KV k="at">{fmtDayTime(rolled.recovery!.crash.at)}</KV>
          <KV k="interruption">
            <span className="ck-mono">{rolled.recovery!.interruption}</span>
          </KV>
          <p className="ck-note">{rolled.recovery!.crash.note}</p>
          <p className="ck-note">
            Interruption state <b className="ck-mono">unknown</b> means the journal holds the proposal and
            the pre-digest, but no completion row — it is recorded as unknown, never guessed.
          </p>
        </div>
      </Panel>

      <Panel label="Workspace drift" span={4}>
        <ul className="ck-drift">
          {rolled.recovery!.workspace_drift.map((d, i) => (
            <li key={i}>
              <Led tone="amber" size={7} />
              <span className="ck-mono">{d}</span>
            </li>
          ))}
        </ul>
      </Panel>

      <Panel label="Checkpoints" span={4} right={<span className="ck-panel-right ck-mono">{rolled.recovery!.checkpoints.length} recorded</span>}>
        <ul className="ck-ckpts">
          {rolled.recovery!.checkpoints.map((c) => (
            <li key={c.id}>
              <span className="ck-ckpt-id ck-mono">{c.id}</span>
              <span className="ck-mono ck-dim">{fmtTime(c.at)}</span>
              <span className="ck-mono ck-dim">{c.files} files</span>
              <span className="ck-ckpt-note">{c.note}</span>
              <ShaChip sha={c.manifest_hash} toast={ck.toast} prefix="manifest" />
            </li>
          ))}
        </ul>
      </Panel>

      <Panel label="Reconciliation" span={6}>
        <ol className="ck-steps">
          {rolled.recovery!.reconciliation.map((s, i) => (
            <li key={i} className="ck-step">
              <span className="ck-step-n ck-mono">{String(i + 1).padStart(2, '0')}</span>
              <span className="ck-step-line" aria-hidden="true" />
              <span className="ck-step-t">{s}</span>
            </li>
          ))}
          <li className="ck-step ck-step--outcome">
            <span className="ck-step-n ck-mono">→</span>
            <span className="ck-step-t">Outcome: <b className="ck-mono">ROLLED_BACK</b>. {rolled.recovery!.decision_note}</span>
          </li>
        </ol>
      </Panel>

      <Panel label="Compensation" span={6} right={<span className="ck-panel-right">new lineage — never an undo</span>}>
        {rolled.recovery!.compensation ? (
          <>
            <ul className="ck-comp">
              {rolled.recovery!.compensation.actions.map((a, i) => {
                const st = rolled.recovery!.compensation!.statuses[i] ?? ''
                return (
                  <li key={i}>
                    <span className={`ck-comp-st ck-comp-st--${st}`}>
                      <Led tone={compTone(st)} pulse={false} size={7} />
                      {st}
                    </span>
                    <span className="ck-comp-a ck-mono">{a}</span>
                  </li>
                )
              })}
            </ul>
            <p className="ck-note">
              Cancelling execution never undoes external effects — compensation is a new, separately
              authorized action. Irreversible effects are reported, not “fixed”.
            </p>
          </>
        ) : null}
      </Panel>

      {/* ── Active decision — run-5b6f30 ───────────────────────────────────── */}
      <ActiveDecision run={parked} recovery={parked.recovery!} />
    </>
  )
}

function compTone(s: string): 'green' | 'amber' | 'red' {
  if (s === 'compensated' || s === 'already_compensated') return 'green'
  if (s === 'irreversible') return 'amber'
  return 'red'
}

// ── The parked run: UNKNOWN_OUTCOME, amber, awaiting a human ─────────────────

function ActiveDecision({ run, recovery }: { run: Run; recovery: RecoveryRecord }) {
  const ck = useCk()
  const [decision, setDecision] = useState<{ action: string; at: string } | null>(null)

  const act = (action: string, label: string) => {
    const at = new Date().toISOString()
    setDecision({ action: label, at: at })
    ck.announce(`Decision recorded (mock): ${label} — ${run.id}. Local state only; no runtime connected.`)
    ck.toast(`Decision recorded (mock): ${label}`)
    if (action === 'inspect') ck.selectRun(run.id, 'evidence')
  }

  return (
    <Panel
      label="Active decision — run-5b6f30"
      span={12}
      className="ck-decision"
      right={
        <span className="ck-panel-right">
          {decision ? (
            <span className="ck-decided"><Led tone="cyan" /> DECIDED (mock)</span>
          ) : (
            <span className="ck-unknown-tag">
              <UnknownBadge size={13} /> UNKNOWN_OUTCOME
            </span>
          )}
        </span>
      }
    >
      <div className={`ck-decision-body${decision ? ' is-decided' : ''}`}>
        <div className="ck-decision-main">
          <p className="ck-recovery-goal">{run.task.goal}</p>
          <p className="ck-decision-note">{recovery.decision_note}</p>
          <ul className="ck-drift">
            {recovery.workspace_drift.map((d, i) => (
              <li key={i}>
                <Led tone={decision ? 'cyan' : 'amber'} size={7} />
                <span className="ck-mono">{d}</span>
              </li>
            ))}
          </ul>
          <p className="ck-note">
            Unknown is not failure. Nothing re-runs; AWAITING_HUMAN tasks are never auto-resumed —
            a crash must not silently become consent. The human decides.
          </p>
        </div>
        <div className="ck-decision-side">
          <div className="ck-decision-state">
            {decision ? (
              <>
                <span className="ck-decided-big"><Led tone="cyan" pulse={false} /> DECIDED (mock)</span>
                <KV k="action">{decision.action}</KV>
                <KV k="recorded at">{fmtDayTime(decision.at)}</KV>
                <p className="ck-note">Recorded in this console's local state only — no runtime is connected.</p>
                <button type="button" className="ck-btn" onClick={() => setDecision(null)}>
                  <Icon n="rotate" size={13} /> Reset decision (mock)
                </button>
              </>
            ) : (
              <>
                <span className="ck-unknown-big">
                  <UnknownBadge size={20} />
                  UNKNOWN_OUTCOME
                </span>
                <p className="ck-unknown-sub">amber, not red — the outcome is unknown, which is not failure</p>
                <div className="ck-decision-actions">
                  <button type="button" className="ck-btn" onClick={() => act('inspect', 'Inspect workspace')}>
                    <Icon n="inspect" size={13} /> Inspect workspace
                  </button>
                  <button type="button" className="ck-btn ck-btn--danger" onClick={() => act('discard', 'Discard workspace')}>
                    <Icon n="close" size={13} /> Discard workspace
                  </button>
                  <button type="button" className="ck-btn" onClick={() => act('escalate', 'Escalate')}>
                    <Icon n="escalate" size={13} /> Escalate
                  </button>
                </div>
              </>
            )}
          </div>
        </div>
      </div>
    </Panel>
  )
}
