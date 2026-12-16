// ─────────────────────────────────────────────────────────────────────────────
// Concept 15 · Station 04 — ENGINEERING (recovery)
// Damage report & repair order. The interrupted lineage is the incident board;
// checkpoints are bulkhead seals; compensation is a numbered repair order
// authored as a NEW lineage. The parked run gets the decision console —
// Inspect / Discard / Escalate — recording a mock decision with aria-live.
// ─────────────────────────────────────────────────────────────────────────────

import { useState } from 'react'
import type { Run } from '../../data/types'
import { getRun } from '../../data/scenario'
import {
  ClipButton,
  Fact,
  HashButton,
  Panel,
  fmtClock,
  fmtDur,
  fmtTime,
  useBridge,
} from './ui'

type Decision = 'inspect' | 'discard' | 'escalate'

const DECISION_WORD: Record<Decision, string> = {
  inspect: 'INSPECT WORKSPACE',
  discard: 'DISCARD WORKSPACE',
  escalate: 'ESCALATE',
}

export function EngineeringStation({ run }: { run: Run }) {
  return (
    <>
      <header className="hb-station-head">
        <p className="hb-station-kicker">Station 04 · Recovery</p>
        <h1 className="hb-h1">Engineering — damage control</h1>
        <p className="hb-station-lead">
          When a run dies mid-flight, the sweep reconciles the workspace against the
          checkpoint manifest and reports — it resumes nothing. A crash must not silently
          become consent.
        </p>
      </header>

      {run.recovery ? (
        <IncidentBoard run={run} />
      ) : (
        <NoIncident run={run} />
      )}

      <HumanCommandNotice />

      <DecisionConsole />
    </>
  )
}

// ── Incident board — the targeted run's recovery record ─────────────────────

function IncidentBoard({ run }: { run: Run }) {
  const rec = run.recovery!
  return (
    <Panel
      title="Damage report"
      kicker={`Incident board — ${run.id}`}
      right={`OUTCOME ${rec.outcome}`}
      tone="amber"
    >
      <div className="hb-incident-grid">
        <div className="hb-incident-cell hb-incident-cell--amber">
          <p className="hb-incident-k">Crash state</p>
          <p className="hb-incident-v hb-incident-v--amber">{rec.crash.state}</p>
          <p className="hb-tray-meta">
            {rec.crash.signal != null ? `signal ${rec.crash.signal} · ` : ''}
            {rec.crash.killed_reason != null ? `killed: ${rec.crash.killed_reason} · ` : ''}
            {fmtClock(rec.crash.at)}
          </p>
        </div>
        <div className="hb-incident-cell">
          <p className="hb-incident-k">Interrupted effect</p>
          <p className="hb-incident-v hb-incident-v--amber">{rec.interruption}</p>
          <p className="hb-tray-meta">applied / not_applied / unknown</p>
        </div>
        <div className="hb-incident-cell">
          <p className="hb-incident-k">Run duration</p>
          <p className="hb-incident-v">{fmtDur(run.duration_ms)}</p>
          <p className="hb-tray-meta">{fmtTime(run.started_at)}</p>
        </div>
      </div>

      <p className="hb-incident-k" style={{ marginTop: 14 }}>Crash note</p>
      <p className="hb-defl-reason" style={{ marginTop: 0 }}>{rec.crash.note}</p>

      <h3 className="hb-h3 hb-h3--amber" style={{ marginTop: 16 }}>Workspace drift</h3>
      <ul className="hb-drift">
        {rec.workspace_drift.map((d, i) => (
          <li key={i}>{d}</li>
        ))}
      </ul>

      <h3 className="hb-h3" style={{ marginTop: 18 }}>Reconciliation sweep</h3>
      <ol className="hb-steps">
        {rec.reconciliation.map((step, i) => (
          <li key={i}>{step}</li>
        ))}
      </ol>

      <h3 className="hb-h3" style={{ marginTop: 18 }}>Bulkhead seals — checkpoints</h3>
      <div className="hb-seals">
        {rec.checkpoints.map((c) => (
          <div className="hb-seal" key={c.id}>
            <p className="hb-seal-id">{c.id}</p>
            <p className="hb-seal-meta">
              {fmtClock(c.at)} · {c.files} files sealed
            </p>
            <p className="hb-seal-note">{c.note}</p>
            <p className="hb-seal-meta" style={{ marginTop: 6 }}>
              manifest{' '}
              <HashButton hash={c.manifest_hash} label={`Checkpoint manifest — ${c.id}`} />
            </p>
          </div>
        ))}
      </div>

      {rec.compensation && (
        <>
          <h3 className="hb-h3" style={{ marginTop: 18 }}>Repair order</h3>
          <p className="hb-lineage-flag">Compensation — authored as a new lineage</p>
          <ol className="hb-repair">
            {rec.compensation.actions.map((action, i) => (
              <li key={i}>
                <span className="hb-repair-action">{action}</span>
                <span className="hb-repair-status">{rec.compensation!.statuses[i] ?? 'recorded'}</span>
              </li>
            ))}
          </ol>
        </>
      )}

      <blockquote className="hb-insp-quote" style={{ marginTop: 14 }}>
        <span className="hb-insp-qk">Sweep decision note</span>
        {rec.decision_note}
      </blockquote>
    </Panel>
  )
}

// ── Runs without an incident — honest, with a course to the incidents ───────

function NoIncident({ run }: { run: Run }) {
  const { targetRun } = useBridge()
  const incidentRuns = ['run-c447a1', 'run-5b6f30']
    .map((id) => getRun(id))
    .filter((r): r is Run => r != null)

  return (
    <Panel title="Damage report" kicker={`No incident on record — ${run.id}`}>
      <p className="hb-empty">
        This lineage carries no recovery record — it {run.status === 'committed' ? 'ran to COMMITTED without a crash' : 'was halted by policy, not by a fault'}. The bridge holds two incident boards:
      </p>
      <div className="hb-console-btns" style={{ marginTop: 12 }}>
        {incidentRuns.map((r) => (
          <ClipButton key={r.id} onClick={() => targetRun(r.id)}>
            Target {r.id} — {r.label}
          </ClipButton>
        ))}
      </div>
    </Panel>
  )
}

// ── The standing notice (typo fixed from the source brief) ──────────────────

function HumanCommandNotice() {
  return (
    <div className="hb-notice">
      <div className="hb-notice-in">
        <span className="hb-notice-mark" aria-hidden="true" />
        <p className="hb-notice-body" style={{ margin: 0 }}>
          NOTHING RE-RUNS WITHOUT HUMAN COMMAND
          <span>
            Compensation is a new, separately authorized action — never an undo, never
            history editing. Cancelling execution does not reverse external effects.
          </span>
        </p>
      </div>
    </div>
  )
}

// ── Decision console — run-5b6f30's parked options, mock decision ───────────

function DecisionConsole() {
  const { announce } = useBridge()
  const [decision, setDecision] = useState<Decision | null>(null)
  const parked = getRun('run-5b6f30')!

  const decide = (d: Decision) => {
    setDecision(d)
    announce(
      `Decision recorded — ${DECISION_WORD[d]} for run-5b6f30. Mock decision; no runtime connected.`,
    )
  }

  return (
    <Panel
      title="Decision console"
      kicker={`Awaiting human — ${parked.id}`}
      right="PARKED_HUMAN"
      tone="amber"
    >
      <p className="hb-station-lead" style={{ marginTop: 0 }}>
        {parked.summary}
      </p>
      <blockquote className="hb-insp-quote hb-insp-quote--amber" style={{ marginTop: 12 }}>
        <span className="hb-insp-qk">Standing order from the sweep</span>
        {parked.recovery!.decision_note}
      </blockquote>

      <div className="hb-console-btns" style={{ marginTop: 14 }}>
        <ClipButton tone="amber" onClick={() => decide('inspect')} aria-disabled={decision != null}>
          Inspect workspace
        </ClipButton>
        <ClipButton tone="amber" onClick={() => decide('discard')} aria-disabled={decision != null}>
          Discard workspace
        </ClipButton>
        <ClipButton onClick={() => decide('escalate')} aria-disabled={decision != null}>
          Escalate
        </ClipButton>
        {decision != null && (
          <ClipButton
            onClick={() => {
              setDecision(null)
              announce('Decision cleared — console reset')
            }}
          >
            Revise
          </ClipButton>
        )}
      </div>

      <p className={`hb-decision-log${decision === 'escalate' ? '' : ' hb-decision-log--amber'}`}>
        {decision == null
          ? 'AWAITING COMMAND — no decision recorded'
          : `DECISION LOGGED · ${DECISION_WORD[decision]} · T-${fmtClock(parked.recovery!.crash.at)} · mock decision, no runtime connected`}
      </p>

      <dl className="hb-facts" style={{ marginTop: 14 }}>
        <Fact k="Unknown is not failure" tone="amber">recorded as UNKNOWN_OUTCOME, parked for a human</Fact>
        <Fact k="Auto-resume">never — AWAITING_HUMAN is not resumable by design</Fact>
      </dl>
    </Panel>
  )
}
